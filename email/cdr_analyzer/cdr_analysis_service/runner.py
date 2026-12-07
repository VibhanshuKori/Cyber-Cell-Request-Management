"""
Runs ONE analysis job in its own process (started by the job manager):

    python runner.py <job folder>

Reads  <job>/job.json, writes  <job>/progress.json, <job>/log.txt, <job>/output/*.xlsx,
<job>/reports/*.csv, <job>/reports.json, <job>/summary.json and finally <job>/result.json.
A separate process per job keeps the web server responsive and keeps cases apart.
"""
import datetime as dt
import json
import os
import sys
import traceback


def _write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, default=str, indent=1)
    os.replace(tmp, path)


def main(job_dir):
    job_dir = os.path.abspath(job_dir)
    with open(os.path.join(job_dir, "job.json"), encoding="utf-8") as f:
        job = json.load(f)
    engine = job["engine_dir"]
    sys.path.insert(0, engine)
    os.chdir(engine)                                  # engine files (app_intelligence.csv ...) live here
    logf = open(os.path.join(job_dir, "log.txt"), "a", encoding="utf-8")

    def log(m):
        logf.write(f"{dt.datetime.now():%H:%M:%S}  {m}\n")
        logf.flush()

    def prog(p, text=""):
        _write_json(os.path.join(job_dir, "progress.json"),
                    {"progress": round(float(p), 1), "stage": text, "time": dt.datetime.now().isoformat()})

    try:
        prog(0, "Starting")
        import pandas as pd
        import cdr_analyzer as A
        import telecom_archive as TA

        in_dir = os.path.join(job_dir, "input")
        out_dir = os.path.join(job_dir, "output")
        os.makedirs(out_dir, exist_ok=True)
        passwords = [p for p in job.get("passwords", []) if p]
        files, skipped = [], []
        for name in job["files"]:
            p = os.path.join(in_dir, name)
            if not TA.is_archive(p):
                files.append(p)
                continue
            dest = os.path.join(in_dir, "_extracted", os.path.basename(p))
            os.makedirs(dest, exist_ok=True)
            got, last = None, ""
            for pw in [None] + passwords:
                try:
                    got = TA.extract(p, dest, pw)
                    log(f"Opened {name}: {len(got)} data file(s)" + (" (password)" if pw else ""))
                    break
                except TA.PasswordNeeded:
                    last = "password needed"
                except TA.WrongPassword:
                    last = "wrong password"
                except TA.ArchiveError as e:
                    last = str(e)
                    break
            if got is None:
                skipped.append({"file": name, "reason": f"Archive not opened: {last}"})
                log(f"Archive not opened: {name}: {last}")
            else:
                files += [f for f, _ in got]
        # passwords are not kept after use
        job.pop("passwords", None)
        _write_json(os.path.join(job_dir, "job.json"), job)
        if not files:
            raise RuntimeError("No usable file (" + "; ".join(s["reason"] for s in skipped) + ")")

        store = {}
        case = dict(job.get("case", {}))
        A.process(in_dir, case, out_dir=out_dir, log=log, files=files, prog=prog, store=store)

        # ---- every non-empty report as CSV + index (for the web app / API) ----
        rep_dir = os.path.join(job_dir, "reports")
        os.makedirs(rep_dir, exist_ok=True)
        index = []
        for r in store.get("results", []):
            df = r["df"]
            item = {"no": r["no"], "sheet": r["sheet"], "title": r["title"], "category": r["category"],
                    "rows": int(len(df)), "status": r["status"], "file": ""}
            if len(df):
                fn = f"{r['no']:03d}_{r['sheet']}.csv"
                df.to_csv(os.path.join(rep_dir, fn), index=False, encoding="utf-8-sig", date_format="%Y-%m-%d %H:%M:%S")
                item["file"] = fn
            index.append(item)
        _write_json(os.path.join(job_dir, "reports.json"), index)
        _write_json(os.path.join(job_dir, "summary.json"), make_summary(store, skipped))
        rel = lambda p: os.path.relpath(p, out_dir) if p else ""
        _write_json(os.path.join(job_dir, "result.json"),
                    {"status": "completed", "workbook": rel(store.get("workbook")),
                     "individual": [rel(p) for p in store.get("individual", [])],
                     "skipped": skipped + [{"file": a, "reason": b} for a, b in store.get("skipped", [])],
                     "finished": dt.datetime.now().isoformat()})
        prog(100, "Completed")
        log("Completed")
        return 0
    except Exception as e:
        log("ERROR: " + str(e) + "\n" + traceback.format_exc())
        _write_json(os.path.join(job_dir, "result.json"),
                    {"status": "error", "error": str(e)[:500], "finished": dt.datetime.now().isoformat()})
        return 1
    finally:
        logf.close()


def _records(df, n=20):
    import pandas as pd
    if df is None or not len(df):
        return []
    d = df.head(n).copy()
    for c in d.columns:
        if pd.api.types.is_datetime64_any_dtype(d[c]):
            d[c] = d[c].dt.strftime("%Y-%m-%d %H:%M:%S")
    return json.loads(d.to_json(orient="records", date_format="iso", default_handler=str))


def make_summary(store, skipped):
    """Key figures for the web app's dashboard / request page."""
    cd = store.get("cd")
    res = {r["sheet"]: r["df"] for r in store.get("results", [])}
    count = lambda s, col=None, val=None: int(len(res[s])) if s in res and col is None else \
        (int((res[s][col] == val).sum()) if s in res and col in res[s] else 0)
    s = {"generated": dt.datetime.now().isoformat(),
         "targets": sorted({lab for _, kind, lab, _ in getattr(cd, "sources", []) if kind not in ("CGNAT", "DNS")}),
         "period": cd.period() if cd else "",
         "records": {"cdr": int(len(cd.cdr)) if cd else 0, "ipdr": int(len(cd.ipdr)) if cd else 0,
                     "tower_dump": int(len(cd.dump)) if cd else 0},
         "skipped_files": skipped + [{"file": a, "reason": b} for a, b in store.get("skipped", [])],
         "voip_candidates": {c: count("VoIP_Call_Candidates", "Classification", c)
                             for c in ("Independently Verified", "Probable", "Suspected")},
         "internet_call_links": {c: count("Internet_Call_Links", "Classification", c)
                                 for c in ("Independently Verified", "Probable", "Suspected")},
         "inter_calling_pairs": count("Inter_Calling_Numbers"),
         "conference_calls": count("Conference_Calls"),
         "ip_allotments": count("IP_Allotment_Summary"),
         "a_b_relations": {c: count("A_B_Relationship_Summary", "Best Classification", c)
                           for c in ("Independently Verified", "Probable", "Suspected")},
         "common_numbers": count("Common_Numbers"),
         "reports_with_data": sum(1 for r in store.get("results", []) if len(r["df"])),
         "reports_total": len(store.get("results", [])),
         "note": "VoIP / internet-call findings are technical indicators, not confirmed calls."}
    s["top"] = {"voip_candidates": _records(res.get("VoIP_Call_Candidates"), 20),
                "inter_calling_numbers": _records(res.get("Inter_Calling_Numbers"), 20),
                "common_numbers": _records(res.get("Common_Numbers"), 20),
                "app_detection": _records(res.get("App_Detection_Summary"), 30),
                "data_quality": _records(res.get("Data_Quality_Report"), 50),
                "ip_allotment": _records(res.get("IP_Allotment_Summary"), 50),
                "a_b_relationships": _records(res.get("A_B_Relationship_Summary"), 50),
                "target_summary": _records(res.get("Target_Summary"), 50)}
    return s


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
