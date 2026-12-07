"""
Job store (SQLite, its own small database file) + job manager (background worker processes).
Independent of the host application's database - link a job to your CDR request through request_id.
"""
import datetime as dt
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

RUNNER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runner.py")
NO_WINDOW = 0x08000000 if os.name == "nt" else 0          # do not open a console window on Windows

SCHEMA = """
CREATE TABLE IF NOT EXISTS analysis_jobs (
    id TEXT PRIMARY KEY,
    request_id TEXT,
    case_no TEXT,
    police_station TEXT,
    district TEXT,
    created_by TEXT,
    created_at TEXT,
    started_at TEXT,
    finished_at TEXT,
    status TEXT,            -- queued / running / completed / error / interrupted
    error TEXT,
    files_json TEXT,        -- [{name, size, sha256}]
    meta_json TEXT          -- anything the host app wants to keep (division, ps code, ...)
);
CREATE INDEX IF NOT EXISTS ix_analysis_jobs_request ON analysis_jobs(request_id);
"""


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class JobManager:
    def __init__(self, base_dir, engine_dir, celldb="", max_workers=1, python=None, on_complete=None, logger=None):
        self.base_dir = os.path.abspath(base_dir)
        self.jobs_dir = os.path.join(self.base_dir, "jobs")
        os.makedirs(self.jobs_dir, exist_ok=True)
        self.db_path = os.path.join(self.base_dir, "analysis_jobs.db")
        self.engine_dir = os.path.abspath(engine_dir)
        self.celldb = celldb
        self.python = python or sys.executable
        self.on_complete = on_complete
        self.logger = logger
        self.pool = ThreadPoolExecutor(max_workers=max(1, int(max_workers)), thread_name_prefix="cdr-analysis")
        self.lock = threading.Lock()
        with self._db() as c:
            c.executescript(SCHEMA)
            # jobs that were running when the server stopped
            c.execute("UPDATE analysis_jobs SET status='interrupted', error='Server restarted during the analysis' "
                      "WHERE status IN ('queued','running')")

    # ------------------------------------------------------------------ database
    def _db(self):
        c = sqlite3.connect(self.db_path, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    def _set(self, job_id, **kw):
        with self.lock, self._db() as c:
            c.execute(f"UPDATE analysis_jobs SET {', '.join(k + '=?' for k in kw)} WHERE id=?", [*kw.values(), job_id])

    def job_dir(self, job_id):
        return os.path.join(self.jobs_dir, job_id)

    # ------------------------------------------------------------------ submit
    def submit(self, files, case, request_id="", created_by="", passwords=(), individual=False, meta=None,
               move=False):
        """files: list of file paths already on disk (they are copied - or moved if move=True).
        case: {"case", "ps", "district", "suspect"}. Returns job id."""
        job_id = dt.datetime.now().strftime("%Y%m%d%H%M%S") + "_" + uuid.uuid4().hex[:8]
        jd = self.job_dir(job_id)
        ind = os.path.join(jd, "input")
        os.makedirs(ind, exist_ok=True)
        names, info = [], []
        for p in files:
            base = os.path.basename(p)
            name, k = base, 1
            while os.path.exists(os.path.join(ind, name)):
                stem, ext = os.path.splitext(base)
                name, k = f"{stem}_{k}{ext}", k + 1
            dst = os.path.join(ind, name)
            (shutil.move if move else shutil.copy2)(p, dst)
            names.append(name)
            info.append({"name": name, "size": os.path.getsize(dst), "sha256": sha256(dst)})
        self._start(job_id, names, info, case, request_id, created_by, passwords, individual, meta)
        return job_id

    def submit_uploads(self, uploads, case, request_id="", created_by="", passwords=(), individual=False, meta=None):
        """uploads: werkzeug FileStorage objects (request.files.getlist('files'))."""
        from werkzeug.utils import secure_filename
        job_id = dt.datetime.now().strftime("%Y%m%d%H%M%S") + "_" + uuid.uuid4().hex[:8]
        jd = self.job_dir(job_id)
        ind = os.path.join(jd, "input")
        os.makedirs(ind, exist_ok=True)
        names, info = [], []
        for i, u in enumerate(uploads, 1):
            if not u or not u.filename:
                continue
            name = secure_filename(u.filename) or f"file_{i}"
            base, k = name, 1
            while os.path.exists(os.path.join(ind, name)):
                stem, ext = os.path.splitext(base)
                name, k = f"{stem}_{k}{ext}", k + 1
            dst = os.path.join(ind, name)
            u.save(dst)
            names.append(name)
            info.append({"name": name, "original_name": u.filename, "size": os.path.getsize(dst), "sha256": sha256(dst)})
        if not names:
            shutil.rmtree(jd, ignore_errors=True)
            raise ValueError("No file uploaded")
        self._start(job_id, names, info, case, request_id, created_by, passwords, individual, meta)
        return job_id

    def _start(self, job_id, names, info, case, request_id, created_by, passwords, individual, meta):
        jd = self.job_dir(job_id)
        case = {k: str(v or "") for k, v in (case or {}).items()}
        case["individual"] = bool(individual)
        if self.celldb and not case.get("celldb"):
            case["celldb"] = self.celldb
        with open(os.path.join(jd, "job.json"), "w", encoding="utf-8") as f:
            json.dump({"id": job_id, "engine_dir": self.engine_dir, "files": names, "case": case,
                       "passwords": [p for p in passwords if p]}, f, ensure_ascii=False, indent=1)
        with self.lock, self._db() as c:
            c.execute("INSERT INTO analysis_jobs (id, request_id, case_no, police_station, district, created_by, "
                      "created_at, status, files_json, meta_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (job_id, str(request_id or ""), case.get("case", ""), case.get("ps", ""), case.get("district", ""),
                       str(created_by or ""), dt.datetime.now().isoformat(timespec="seconds"), "queued",
                       json.dumps(info, ensure_ascii=False), json.dumps(meta or {}, ensure_ascii=False)))
        self.pool.submit(self._run, job_id)

    # ------------------------------------------------------------------ worker
    def _run(self, job_id):
        jd = self.job_dir(job_id)
        self._set(job_id, status="running", started_at=dt.datetime.now().isoformat(timespec="seconds"))
        try:
            with open(os.path.join(jd, "runner_console.txt"), "w", encoding="utf-8") as out:
                rc = subprocess.call([self.python, RUNNER, jd], cwd=self.engine_dir, stdout=out, stderr=subprocess.STDOUT,
                                     creationflags=NO_WINDOW)
            res = self._read(jd, "result.json") or {}
            if res.get("status") == "completed" and rc == 0:
                self._set(job_id, status="completed", finished_at=dt.datetime.now().isoformat(timespec="seconds"))
            else:
                self._set(job_id, status="error", error=(res.get("error") or f"Runner exit code {rc}")[:500],
                          finished_at=dt.datetime.now().isoformat(timespec="seconds"))
        except Exception as e:
            self._set(job_id, status="error", error=str(e)[:500], finished_at=dt.datetime.now().isoformat(timespec="seconds"))
        if self.on_complete:
            try:
                self.on_complete(self.get(job_id))
            except Exception as e:
                if self.logger:
                    self.logger.exception("on_complete failed: %s", e)

    # ------------------------------------------------------------------ read
    @staticmethod
    def _read(jd, name):
        p = os.path.join(jd, name)
        if not os.path.exists(p):
            return None
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None

    def get(self, job_id):
        with self._db() as c:
            r = c.execute("SELECT * FROM analysis_jobs WHERE id=?", (job_id,)).fetchone()
        if not r:
            return None
        j = dict(r)
        j["files"] = json.loads(j.pop("files_json") or "[]")
        j["meta"] = json.loads(j.pop("meta_json") or "{}")
        jd = self.job_dir(job_id)
        pr = self._read(jd, "progress.json") or {}
        j["progress"] = 100.0 if j["status"] == "completed" else pr.get("progress", 0)
        j["stage"] = pr.get("stage", j["status"])
        res = self._read(jd, "result.json") or {}
        j["workbook"] = res.get("workbook", "")
        j["individual_workbooks"] = res.get("individual", [])
        j["skipped_files"] = res.get("skipped", [])
        return j

    def list(self, request_id=None, limit=200):
        q, a = "SELECT id FROM analysis_jobs", []
        if request_id is not None:
            q, a = q + " WHERE request_id=?", [str(request_id)]
        with self._db() as c:
            ids = [r["id"] for r in c.execute(q + " ORDER BY created_at DESC LIMIT ?", a + [int(limit)])]
        return [self.get(i) for i in ids]

    def summary(self, job_id):
        return self._read(self.job_dir(job_id), "summary.json")

    def reports(self, job_id):
        return self._read(self.job_dir(job_id), "reports.json") or []

    def report_path(self, job_id, sheet):
        for r in self.reports(job_id):
            if r["sheet"] == sheet and r["file"]:
                return os.path.join(self.job_dir(job_id), "reports", r["file"])
        return None

    def output_path(self, job_id, name):
        """safe path of an output workbook (no ../)"""
        out = os.path.realpath(os.path.join(self.job_dir(job_id), "output"))
        p = os.path.realpath(os.path.join(out, name))
        return p if p.startswith(out + os.sep) and os.path.isfile(p) else None

    def log_text(self, job_id):
        p = os.path.join(self.job_dir(job_id), "log.txt")
        return open(p, encoding="utf-8").read() if os.path.exists(p) else ""
