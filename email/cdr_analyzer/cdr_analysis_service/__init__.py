"""
CDR ANALYSIS SERVICE - Flask Blueprint for the Police CDR Request Management App (Flask + Waitress)
==================================================================================================
Developed by : Vibhanshu Kori, Mobile : +919407146888

Plugs the CDR Analyzer engine (CDR / IPDR / IMEI / tower dump / zip -> consolidated + individual Excel
workbooks, 140+ reports, VoIP detection) into a Flask application as a background service.

    from cdr_analysis_service import init_analysis
    init_analysis(app,
                  base_dir=r"D:\\CDR_Analysis_Data",                                   # jobs + uploads + results
                  engine_dir=r"D:\\Software Developement Tools\\My Projects\\CDR_Analyzer",
                  celldb=r"D:\\CDR Pro - December 2026\\CDR Pro - December 2026\\Cell ID Database",
                  max_workers=1,
                  get_user=lambda: session.get("username", ""),
                  can_access=lambda job: user_can_see_request(job["request_id"]),
                  can_submit=lambda request_id: user_can_edit_request(request_id),
                  on_complete=lambda job: mark_request_analysed(job["request_id"], job["id"], job["status"]))

Endpoints (prefix /analysis by default) - all JSON except downloads:
    POST /analysis/jobs                      multipart: files (many), request_id, case, ps, district, suspect,
                                             zip_password (one per line), individual (0/1)   -> 202 {job_id}
    GET  /analysis/jobs?request_id=..        jobs of a request (only those the user can access)
    GET  /analysis/jobs/<id>                 status, progress %, stage, files (with SHA-256), workbooks
    GET  /analysis/jobs/<id>/summary         key figures for the request page / dashboard
    GET  /analysis/jobs/<id>/reports         list of reports (sheet, title, category, rows)
    GET  /analysis/jobs/<id>/reports/<sheet>?offset=0&limit=500   rows of one report
    GET  /analysis/jobs/<id>/download/<file> consolidated / individual workbook (.xlsx)
    GET  /analysis/jobs/<id>/log             processing log (text)

From Python (e.g. after the operator's reply was saved by your own code):
    job_id = current_app.extensions["cdr_analysis"].submit([path1, path2], {"case": "738/2026", "ps": "..."},
                                                           request_id=req.id, created_by=user)
"""
import csv
import io
import os

from flask import Blueprint, abort, current_app, jsonify, request, send_file

from .jobs import JobManager

__all__ = ["init_analysis", "JobManager"]
__version__ = "1.0"


def _mgr():
    return current_app.extensions["cdr_analysis"]


def _hooks():
    return current_app.extensions["cdr_analysis_hooks"]


def _check(job):
    if job is None:
        abort(404)
    if not _hooks()["can_access"](job):
        abort(403)
    return job


def create_blueprint():
    bp = Blueprint("cdr_analysis", __name__)

    @bp.route("/jobs", methods=["POST"])
    def submit():
        h = _hooks()
        rid = request.form.get("request_id", "")
        if not h["can_submit"](rid):
            abort(403)
        uploads = request.files.getlist("files") or request.files.getlist("files[]")
        if not uploads:
            return jsonify(error="No file uploaded (field name: files)"), 400
        case = {k: request.form.get(k, "") for k in ("case", "ps", "district", "suspect")}
        pw = [p.strip() for p in request.form.get("zip_password", "").splitlines() if p.strip()]
        meta = {k[5:]: v for k, v in request.form.items() if k.startswith("meta_")}
        try:
            jid = _mgr().submit_uploads(uploads, case, request_id=rid, created_by=h["get_user"](), passwords=pw,
                                        individual=request.form.get("individual", "1") not in ("0", "false", "no", ""),
                                        meta=meta)
        except ValueError as e:
            return jsonify(error=str(e)), 400
        return jsonify(job_id=jid, status="queued"), 202

    @bp.route("/jobs", methods=["GET"])
    def jobs():
        rid = request.args.get("request_id")
        return jsonify([j for j in _mgr().list(rid) if _hooks()["can_access"](j)])

    @bp.route("/jobs/<job_id>")
    def status(job_id):
        return jsonify(_check(_mgr().get(job_id)))

    @bp.route("/jobs/<job_id>/summary")
    def summary(job_id):
        j = _check(_mgr().get(job_id))
        s = _mgr().summary(job_id)
        if s is None:
            return jsonify(error=f"Summary not ready (status: {j['status']})"), 409
        return jsonify(s)

    @bp.route("/jobs/<job_id>/reports")
    def reports(job_id):
        _check(_mgr().get(job_id))
        return jsonify(_mgr().reports(job_id))

    @bp.route("/jobs/<job_id>/reports/<sheet>")
    def report(job_id, sheet):
        _check(_mgr().get(job_id))
        p = _mgr().report_path(job_id, sheet)
        if not p:
            return jsonify(columns=[], rows=[], total=0)
        off = max(0, request.args.get("offset", 0, type=int))
        lim = min(5000, max(1, request.args.get("limit", 500, type=int)))
        with open(p, encoding="utf-8-sig", newline="") as f:
            rd = csv.reader(f)
            cols = next(rd, [])
            rows, total = [], 0
            for i, r in enumerate(rd):
                total += 1
                if off <= i < off + lim:
                    rows.append(dict(zip(cols, r)))
        if request.args.get("format") == "csv":
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
            return current_app.response_class(buf.getvalue(), mimetype="text/csv")
        return jsonify(columns=cols, rows=rows, total=total, offset=off, limit=lim)

    @bp.route("/jobs/<job_id>/download/<path:name>")
    def download(job_id, name):
        _check(_mgr().get(job_id))
        p = _mgr().output_path(job_id, name)
        if not p:
            abort(404)
        return send_file(p, as_attachment=True, download_name=os.path.basename(p))

    @bp.route("/jobs/<job_id>/log")
    def log(job_id):
        _check(_mgr().get(job_id))
        return current_app.response_class(_mgr().log_text(job_id), mimetype="text/plain")

    return bp


def init_analysis(app, base_dir, engine_dir=None, celldb="", max_workers=1, url_prefix="/analysis",
                  get_user=None, can_access=None, can_submit=None, on_complete=None, python=None):
    """Registers the service on a Flask app.
    get_user()            -> name / id of the logged-in user (stored with the job)
    can_access(job_dict)  -> True if the current user may see this job (e.g. Division / Police Station rules)
    can_submit(request_id)-> True if the current user may start an analysis for this request
    on_complete(job_dict) -> called in the background when a job ends (no request context)"""
    engine_dir = engine_dir or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if can_access is None or can_submit is None:
        app.logger.warning("cdr_analysis_service: can_access / can_submit not given - every logged-in user can "
                           "see and start every analysis. Pass your own Division / Police Station checks.")
    mgr = JobManager(base_dir, engine_dir, celldb=celldb, max_workers=max_workers, python=python,
                     on_complete=on_complete, logger=app.logger)
    app.extensions["cdr_analysis"] = mgr
    app.extensions["cdr_analysis_hooks"] = {"get_user": get_user or (lambda: ""),
                                            "can_access": can_access or (lambda job: True),
                                            "can_submit": can_submit or (lambda rid: True)}
    app.register_blueprint(create_blueprint(), url_prefix=url_prefix)
    return mgr
