CDR ANALYSIS SERVICE - integration in the Police CDR Request Management App (Flask + Waitress)
=============================================================================================
Developed by : Vibhanshu Kori, Mobile : +919407146888

WHAT IT DOES
  Operator replies (CDR / IPDR / IMEI / tower dump / zip with password / CGNAT / DNS files) attached to a CDR
  request are analysed in the background by the CDR Analyzer engine. The result (consolidated + individual
  Excel workbooks, 140+ reports, VoIP detection, summary) is linked to the request through request_id.
  * every job runs in its own Python process -> Waitress stays responsive, cases never mix
  * jobs are queued (max_workers at a time)
  * uploaded files get SHA-256 hashes (evidence integrity); zip passwords are deleted after use
  * your own permission rules (Division / Police Station) decide who can start / see an analysis
  * its own small database (analysis_jobs.db) - nothing to change in your app's database

FOLDERS
  CDR_Analyzer\                       the engine (cdr_analyzer.py, telecom_*.py, app_intelligence.csv,
                                      ip2asn-combined.tsv.gz, cell_db_profile.json)
  CDR_Analyzer\cdr_analysis_service\  this Flask service (__init__.py, jobs.py, runner.py, example_app.py)
  base_dir (e.g. D:\CDR_Analysis_Data) created automatically:
      analysis_jobs.db
      jobs\<job id>\input\     uploaded files (as received) + _extracted\ (zip contents)
      jobs\<job id>\output\    consolidated + individual .xlsx
      jobs\<job id>\reports\   every non-empty report as CSV (used by the API)
      jobs\<job id>\summary.json, reports.json, log.txt

INSTALL (on the server, same Python as the web app)
  pip install flask waitress pandas openpyxl xlsxwriter xlrd pyzipper py7zr pyxlsb

TRY IT ALONE
  python "CDR_Analyzer\cdr_analysis_service\example_app.py"   ->  http://127.0.0.1:8085/

ADD TO YOUR APP  (app.py / create_app())
  import sys
  sys.path.insert(0, r"D:\Software Developement Tools\My Projects\CDR_Analyzer")
  from cdr_analysis_service import init_analysis
  from flask import session

  def can_see(job):                       # your Division / Police Station rule
      return user_can_view_request(session.get("user_id"), job["request_id"])

  def can_start(request_id):
      return user_can_edit_request(session.get("user_id"), request_id)

  def finished(job):                      # runs in the background (no request / session here)
      with app.app_context():
          mark_request_analysis(job["request_id"], job["id"], job["status"])   # e.g. update your table / notify

  init_analysis(app,
      base_dir=r"D:\CDR_Analysis_Data",
      engine_dir=r"D:\Software Developement Tools\My Projects\CDR_Analyzer",
      celldb=r"D:\CDR Pro - December 2026\CDR Pro - December 2026\Cell ID Database",
      max_workers=1,                      # 1-2 on a normal PC; each job can use 1-3 GB RAM for big IPDR
      get_user=lambda: session.get("username", ""),
      can_access=can_see, can_submit=can_start, on_complete=finished)

  app.config["MAX_CONTENT_LENGTH"] = 2 * 1024**3    # allow large uploads (2 GB)
  # Waitress: serve(app, host="0.0.0.0", port=8080, threads=8)
  # Protect /analysis/* with the same login as the rest of the app (before_request / your decorator).

START A JOB FROM YOUR OWN CODE  (e.g. when the operator's reply is saved / received by e-mail)
  from flask import current_app
  job_id = current_app.extensions["cdr_analysis"].submit(
      [r"D:\Uploads\REQ-101\reply.zip", r"D:\Uploads\REQ-101\IPDR.csv"],
      {"case": "738/2026", "ps": "Kuthla", "district": "Katni", "suspect": "9303265485"},
      request_id="REQ-101", created_by="si_sharma", passwords=["ZipPass123"], individual=True)
  # store job_id with the request in your table

API  (prefix /analysis)
  POST /analysis/jobs                       form-data: files (many), request_id, case, ps, district, suspect,
                                            zip_password (one per line), individual (1/0), meta_* (kept with job)
                                            -> 202 {"job_id": "...", "status": "queued"}
  GET  /analysis/jobs?request_id=REQ-101    jobs of a request
  GET  /analysis/jobs/<id>                  status (queued/running/completed/error/interrupted), progress %, stage,
                                            files [{name, size, sha256}], workbook, individual_workbooks, skipped_files
  GET  /analysis/jobs/<id>/summary          targets, period, record counts, VoIP candidates (Verified / Probable /
                                            Suspected), internet call links, inter-calling pairs, conference calls,
                                            top rows of key reports
  GET  /analysis/jobs/<id>/reports          list of all reports with row counts
  GET  /analysis/jobs/<id>/reports/<sheet>?offset=0&limit=500[&format=csv]   rows of one report
                                            (sheet = e.g. VoIP_Call_Candidates, Inter_Calling_Numbers, Cell_ID)
  GET  /analysis/jobs/<id>/download/<workbook file name>    .xlsx download
  GET  /analysis/jobs/<id>/log              processing log

ON THE REQUEST PAGE (suggested)
  Button "Analyse reply" -> POST /analysis/jobs (or submit() from your code), save job_id with the request.
  Poll GET /analysis/jobs/<id> every 2-3 s to show the progress bar; when "completed" show the summary
  figures and the workbook download links. example_app.py has a ready HTML + JavaScript example.

NOTES
  * VoIP / internet-call findings are technical indicators, not confirmed calls (see Detection_Methodology).
  * If the server restarts during a job, the job is marked "interrupted" - start it again.
  * Old jobs are not deleted automatically: archive / delete base_dir\jobs\<id> folders as per your policy.
