#!/usr/bin/env python3
"""
Police CDR / IPDR / IMEI / Cell-ID / SDR / CAF Request Management
Single-server Flask + SQLite application (LAN / remote police stations).

Run:  python app.py        (database is created / migrated automatically on first run)
"""
import threading, zipfile, shutil, tempfile, mimetypes, subprocess, sys, os, re, io, csv, json, html, ssl, time, hashlib, secrets, sqlite3, smtplib, imaplib, ipaddress, base64
import urllib.request
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from html.parser import HTMLParser
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from flask import Flask, request, jsonify, g, session, send_from_directory, Response

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from default_templates import DEFAULTS as TPL_DEFAULTS, HTML_KEYS

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("CDR_DATA_DIR", os.path.join(BASE_DIR, "data"))
DB_PATH = os.path.join(DATA_DIR, "cdr_manager.db")

RTYPES = {
    "CDR":      {"label": "Mobile CDR",  "target": "mobile", "dates": "date"},
    "MIPDR":    {"label": "Mobile IPDR", "target": "mobile", "dates": "datetime"},
    "IMEI":     {"label": "IMEI CDR",    "target": "imei",   "dates": "date"},
    "IMEIIPDR": {"label": "IMEI IPDR",   "target": "imei",   "dates": "datetime"},
    "IMSI":     {"label": "IMSI CDR",    "target": "imsi",   "dates": "date"},
    "IMSIIPDR": {"label": "IMSI IPDR",   "target": "imsi",   "dates": "datetime"},     # no longer offered for new requests (kept so earlier ones still open)
    "IMSISDR":  {"label": "IMSI SDR",    "target": "imsi",   "dates": "none"},
    "IMSICAF":  {"label": "IMSI CAF",    "target": "imsi",   "dates": "none"},
    "IPDR":     {"label": "IPDR (IP)",   "target": "ip",     "dates": "datetime"},
    "CELLID":   {"label": "Cell ID",     "target": "cellid", "dates": "datetime"},
    "SDR":      {"label": "Mobile SDR",  "target": "mobile", "dates": "none"},
    "CAF":      {"label": "Mobile CAF",  "target": "mobile", "dates": "none"},
}
RTYPE_ORDER = list(RTYPES.keys())
# The only request types offered for new requests (one choice per request).
PRESETS = [
    {"code": "MOBILE_CDR", "label": "Mobile CDR", "types": ["CDR"]},
    {"code": "MOBILE_CDR_CAF", "label": "Mobile CDR + CAF", "types": ["CDR", "CAF"]},
    {"code": "MOBILE_CDR_SDR", "label": "Mobile CDR + SDR", "types": ["CDR", "SDR"]},
    {"code": "MOBILE_SDR", "label": "Mobile SDR", "types": ["SDR"]},
    {"code": "MOBILE_CAF", "label": "Mobile CAF", "types": ["CAF"]},
    {"code": "MOBILE_IPDR", "label": "Mobile IPDR", "types": ["MIPDR"]},
    {"code": "IMEI_CDR", "label": "IMEI CDR", "types": ["IMEI"]},
    {"code": "IMEI_IPDR", "label": "IMEI IPDR", "types": ["IMEIIPDR"]},
    {"code": "IMSI_CDR", "label": "IMSI CDR", "types": ["IMSI"]},
    {"code": "IMSI_SDR_CAF", "label": "IMSI SDR + CAF", "types": ["IMSISDR", "IMSICAF"]},
    {"code": "IPDR", "label": "IPDR (IP address)", "types": ["IPDR"]},
    {"code": "CELLID", "label": "Cell ID", "types": ["CELLID"]},
]
PRESET_SETS = {tuple(p["types"]) for p in PRESETS}
KIND_OF = {k: v["target"] for k, v in RTYPES.items()}
ROLES = ("admin", "cyber", "ps", "division")


def has_dur(rt):
    return RTYPES[rt]["dates"] != "none"


SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version(v INTEGER);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS police_stations(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL,
  district TEXT DEFAULT '', active INTEGER DEFAULT 1, address TEXT DEFAULT '', phone TEXT DEFAULT '', email TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, full_name TEXT NOT NULL,
  role TEXT NOT NULL, ps_id INTEGER REFERENCES police_stations(id),
  password_hash TEXT NOT NULL, must_change INTEGER DEFAULT 1, active INTEGER DEFAULT 1,
  created_at TEXT, last_login TEXT);
CREATE TABLE IF NOT EXISTS tsps(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, alias TEXT DEFAULT '',
  email TEXT DEFAULT '', active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS tsp_series(
  id INTEGER PRIMARY KEY AUTOINCREMENT, prefix TEXT UNIQUE NOT NULL,
  operator TEXT NOT NULL, circle TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS requests(
  id INTEGER PRIMARY KEY AUTOINCREMENT, crime_no TEXT NOT NULL, case_type TEXT DEFAULT 'FIR',
  ps_id INTEGER NOT NULL REFERENCES police_stations(id),
  ps_letter_no TEXT NOT NULL, ps_letter_date TEXT NOT NULL, remarks TEXT DEFAULT '', types TEXT DEFAULT '', sections TEXT DEFAULT '', io_name TEXT DEFAULT '',
  status TEXT NOT NULL DEFAULT 'PENDING',
  created_by INTEGER REFERENCES users(id), created_at TEXT, created_ip TEXT,
  decided_by INTEGER REFERENCES users(id), decided_at TEXT, decision_reason TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_req_crime ON requests(crime_no);
CREATE TABLE IF NOT EXISTS sm_platforms(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, address TEXT DEFAULT '', email TEXT DEFAULT '', active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS sm_requests(
  id INTEGER PRIMARY KEY AUTOINCREMENT, platform_id INTEGER NOT NULL REFERENCES sm_platforms(id), case_type TEXT DEFAULT 'FIR',
  crime_no TEXT NOT NULL, sections TEXT DEFAULT '', io_name TEXT DEFAULT '', ps_id INTEGER NOT NULL REFERENCES police_stations(id),
  ps_letter_no TEXT NOT NULL, ps_letter_date TEXT NOT NULL, remarks TEXT DEFAULT '', period_from TEXT DEFAULT '', period_to TEXT DEFAULT '',
  brief TEXT DEFAULT '', platform_ref TEXT DEFAULT '', edit_locked INTEGER DEFAULT 0, created_by INTEGER REFERENCES users(id), created_at TEXT, created_ip TEXT);
CREATE TABLE IF NOT EXISTS dak_types(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS cyber_fir_types(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS cyber_firs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ps_id INTEGER NOT NULL REFERENCES police_stations(id), fir_date TEXT NOT NULL, fir_no TEXT NOT NULL,
  sections TEXT NOT NULL, complainant TEXT NOT NULL, mobile TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'PENDING', status_date TEXT DEFAULT '',
  created_by INTEGER REFERENCES users(id), created_at TEXT, created_ip TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS cyber_fir_refs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, fir_id INTEGER NOT NULL REFERENCES cyber_firs(id) ON DELETE CASCADE, kind TEXT NOT NULL, value TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_cfir_refs ON cyber_fir_refs(fir_id, kind);
CREATE TABLE IF NOT EXISTS ap_cases(
  id INTEGER PRIMARY KEY AUTOINCREMENT, case_no TEXT UNIQUE NOT NULL, fir_no TEXT NOT NULL, fir_date TEXT NOT NULL, ps_id INTEGER NOT NULL REFERENCES police_stations(id),
  sections TEXT NOT NULL, crime_type TEXT DEFAULT '', offence_date TEXT DEFAULT '', scene_address TEXT DEFAULT '', scene_details TEXT DEFAULT '',
  scene_lat REAL, scene_lng REAL, brief TEXT DEFAULT '', created_by INTEGER REFERENCES users(id), created_at TEXT, created_ip TEXT, updated_at TEXT, updated_by INTEGER);
CREATE TABLE IF NOT EXISTS ap_persons(
  id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT NOT NULL DEFAULT 'ACCUSED', name TEXT NOT NULL, alias TEXT DEFAULT '', father_name TEXT DEFAULT '', gender TEXT DEFAULT '',
  dob TEXT DEFAULT '', age INTEGER, occupation TEXT DEFAULT '', address TEXT DEFAULT '', gang_name TEXT DEFAULT '', remarks TEXT DEFAULT '', main_photo_id INTEGER,
  created_by INTEGER REFERENCES users(id), created_at TEXT, created_ip TEXT, updated_at TEXT, updated_by INTEGER);
CREATE INDEX IF NOT EXISTS ix_ap_person_name ON ap_persons(name);
CREATE TABLE IF NOT EXISTS ap_case_persons(
  case_id INTEGER NOT NULL REFERENCES ap_cases(id) ON DELETE CASCADE, person_id INTEGER NOT NULL REFERENCES ap_persons(id) ON DELETE CASCADE, role TEXT NOT NULL DEFAULT 'ACCUSED',
  created_by INTEGER, created_at TEXT, PRIMARY KEY(case_id, person_id));
CREATE TABLE IF NOT EXISTS ap_items(
  id INTEGER PRIMARY KEY AUTOINCREMENT, person_id INTEGER NOT NULL REFERENCES ap_persons(id) ON DELETE CASCADE, head TEXT NOT NULL, label TEXT DEFAULT '', value TEXT NOT NULL,
  details TEXT DEFAULT '', item_date TEXT DEFAULT '', source TEXT DEFAULT '', case_id INTEGER, created_by INTEGER REFERENCES users(id), created_at TEXT, created_ip TEXT, updated_at TEXT, updated_by INTEGER);
CREATE INDEX IF NOT EXISTS ix_ap_items ON ap_items(person_id, head);
CREATE INDEX IF NOT EXISTS ix_ap_items_val ON ap_items(head, value);
CREATE TABLE IF NOT EXISTS ap_relations(
  id INTEGER PRIMARY KEY AUTOINCREMENT, person_id INTEGER NOT NULL REFERENCES ap_persons(id) ON DELETE CASCADE, related_id INTEGER NOT NULL REFERENCES ap_persons(id) ON DELETE CASCADE,
  relation TEXT NOT NULL, remarks TEXT DEFAULT '', created_by INTEGER, created_at TEXT);
CREATE INDEX IF NOT EXISTS ix_ap_rel ON ap_relations(person_id);
CREATE INDEX IF NOT EXISTS ix_ap_rel2 ON ap_relations(related_id);
CREATE TABLE IF NOT EXISTS ap_heads(
  key TEXT PRIMARY KEY, label TEXT NOT NULL, lab TEXT DEFAULT '', val TEXT DEFAULT 'Details', grp TEXT DEFAULT 'Other', match INTEGER DEFAULT 0, has_date INTEGER DEFAULT 0,
  sort INTEGER DEFAULT 0, active INTEGER DEFAULT 1, builtin INTEGER DEFAULT 0, created_by INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS ap_photos(
  id INTEGER PRIMARY KEY AUTOINCREMENT, person_id INTEGER NOT NULL REFERENCES ap_persons(id) ON DELETE CASCADE, file TEXT NOT NULL, mime TEXT NOT NULL, caption TEXT DEFAULT '', source TEXT DEFAULT '',
  created_by INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS dak_actions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, active INTEGER DEFAULT 1, is_pending INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS dak_sources(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS dak_entries(
  id INTEGER PRIMARY KEY AUTOINCREMENT, direction TEXT NOT NULL, reg_no TEXT NOT NULL, dak_no TEXT NOT NULL, dak_date TEXT NOT NULL,
  entry_date TEXT NOT NULL, source TEXT NOT NULL, type_id INTEGER NOT NULL REFERENCES dak_types(id), subject TEXT NOT NULL,
  related_to TEXT DEFAULT '', mobile TEXT DEFAULT '', thana TEXT DEFAULT '', action_taken TEXT DEFAULT '', action_date TEXT DEFAULT '',
  action_by INTEGER REFERENCES users(id), created_by INTEGER REFERENCES users(id), created_at TEXT, created_ip TEXT, updated_at TEXT);
CREATE INDEX IF NOT EXISTS ix_dak_dir ON dak_entries(direction, entry_date);
CREATE TABLE IF NOT EXISTS sm_identifiers(
  id INTEGER PRIMARY KEY AUTOINCREMENT, sm_id INTEGER NOT NULL REFERENCES sm_requests(id) ON DELETE CASCADE, kind TEXT NOT NULL, value TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_smid_sm ON sm_identifiers(sm_id);
CREATE INDEX IF NOT EXISTS ix_req_ps ON requests(ps_id);
CREATE TABLE IF NOT EXISTS request_rows(
  id INTEGER PRIMARY KEY AUTOINCREMENT, request_id INTEGER NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
  rtype TEXT NOT NULL, value TEXT NOT NULL,
  from_date TEXT DEFAULT '', from_time TEXT DEFAULT '', to_date TEXT DEFAULT '', to_time TEXT DEFAULT '',
  circle TEXT DEFAULT '', remarks TEXT DEFAULT '', tsp_id INTEGER REFERENCES tsps(id), tsp_all INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_rows_req ON request_rows(request_id);
CREATE INDEX IF NOT EXISTS ix_rows_val ON request_rows(value);
CREATE TABLE IF NOT EXISTS email_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, request_id INTEGER NOT NULL REFERENCES requests(id),
  tsp_id INTEGER NOT NULL REFERENCES tsps(id), to_addr TEXT, cc_addr TEXT, subject TEXT, body_html TEXT,
  status TEXT NOT NULL DEFAULT 'PENDING', error TEXT DEFAULT '', attempts INTEGER DEFAULT 0,
  sent_by INTEGER REFERENCES users(id), created_at TEXT, last_attempt_at TEXT, sent_at TEXT, ip TEXT,
  kind TEXT DEFAULT 'DUR', amends INTEGER, note TEXT DEFAULT '', addr_locked INTEGER DEFAULT 0, raw BLOB,
  archived INTEGER DEFAULT 0, archive_error TEXT DEFAULT '', archived_at TEXT);
CREATE INDEX IF NOT EXISTS ix_email_req ON email_log(request_id);
CREATE TABLE IF NOT EXISTS email_rows(email_id INTEGER NOT NULL REFERENCES email_log(id) ON DELETE CASCADE,
  row_id INTEGER NOT NULL REFERENCES request_rows(id) ON DELETE CASCADE, PRIMARY KEY(email_id,row_id));
CREATE TABLE IF NOT EXISTS tsp_replies(
  id INTEGER PRIMARY KEY AUTOINCREMENT, request_id INTEGER NOT NULL REFERENCES requests(id),
  tsp_id INTEGER NOT NULL REFERENCES tsps(id), email_id INTEGER NOT NULL REFERENCES email_log(id), received_date TEXT, received_time TEXT DEFAULT '', note TEXT DEFAULT '',
  marked_by INTEGER REFERENCES users(id), marked_at TEXT, source TEXT DEFAULT 'MANUAL', mail_from TEXT DEFAULT '', mail_subject TEXT DEFAULT '', email_ref TEXT DEFAULT '',
  UNIQUE(email_id));
CREATE INDEX IF NOT EXISTS ix_reply_req ON tsp_replies(request_id);
CREATE TABLE IF NOT EXISTS activity_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, user_id INTEGER, username TEXT, ip TEXT,
  action TEXT NOT NULL, entity TEXT, entity_id INTEGER, detail TEXT);
CREATE INDEX IF NOT EXISTS ix_act_ts ON activity_log(ts);
CREATE INDEX IF NOT EXISTS ix_act_entity ON activity_log(entity, entity_id);
CREATE TABLE IF NOT EXISTS api_keys(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, key_hash TEXT UNIQUE NOT NULL,
  active INTEGER DEFAULT 1, created_by INTEGER, created_at TEXT, last_used TEXT);
CREATE TABLE IF NOT EXISTS notesheets(
  day TEXT PRIMARY KEY, status TEXT DEFAULT 'DRAFT', remark TEXT DEFAULT '', updated_by INTEGER, updated_at TEXT);
CREATE TABLE IF NOT EXISTS sm_notesheets(
  day TEXT PRIMARY KEY, status TEXT DEFAULT 'DRAFT', remark TEXT DEFAULT '', updated_by INTEGER, updated_at TEXT);
CREATE TABLE IF NOT EXISTS templates(
  key TEXT PRIMARY KEY, subject TEXT DEFAULT '', body TEXT NOT NULL, updated_by INTEGER, updated_at TEXT);
CREATE TABLE IF NOT EXISTS divisions(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS login_otps(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, code_hash TEXT NOT NULL, created_at TEXT, expires_at TEXT,
  attempts INTEGER DEFAULT 0, used INTEGER DEFAULT 0, ip TEXT);
CREATE TABLE IF NOT EXISTS reply_files(
  id INTEGER PRIMARY KEY AUTOINCREMENT, email_id INTEGER NOT NULL REFERENCES email_log(id), request_id INTEGER, req_no TEXT DEFAULT '', ref TEXT DEFAULT '',
  action TEXT NOT NULL, folder TEXT DEFAULT '', files TEXT DEFAULT '[]', detail TEXT DEFAULT '', attempts INTEGER DEFAULT 1, created_at TEXT, mail_from TEXT DEFAULT '',
  analysis_status TEXT DEFAULT '', analysis_at TEXT, analysis_msg TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS letter_counters(ps_id INTEGER NOT NULL, year INTEGER NOT NULL, last INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(ps_id, year));
CREATE TABLE IF NOT EXISTS login_attempts(id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT, ip TEXT, ts TEXT, ok INTEGER);
"""

DEFAULT_SETTINGS = {
    "office_name": "Cyber Cell", "district_name": "", "sp_designation": "Superintendent of Police", "cyber_designation": "Incharge, Cyber Cell", "cyber_letter_code": "CC",
    "cc_email": "", "session_timeout_min": "15", "lock_user_ip": "5", "lock_user_any": "15", "lock_ip": "20", "lock_minutes": "15", "bind_session_ip": "0",
    "smtp_host": "", "smtp_port": "587", "smtp_security": "starttls",
    "smtp_user": "", "smtp_password": "", "smtp_from": "", "smtp_timeout": "30",
    "imap_host": "", "imap_port": "993", "imap_security": "ssl", "imap_user": "", "imap_password": "", "imap_folder": "Sent",
    "lookup_url": "", "lookup_operator_key": "operator", "lookup_circle_key": "circle",
    "lookup_auth_header": "", "lookup_auth_value": "",
    "otp_smtp_host": "", "otp_smtp_port": "587", "otp_smtp_security": "starttls", "otp_smtp_user": "", "otp_smtp_password": "",
    "otp_smtp_from": "", "otp_minutes": "5", "backup_enabled": "1", "cyber_otp": "1",
    "imap_inbox": "INBOX", "imap_poll_minutes": "5", "reply_to_ps": "0", "reply_folder": "", "reply_ps_since": "", "reply_wait_minutes": "30",
}
SECRET_SETTINGS = {"smtp_password", "imap_password", "lookup_auth_value", "otp_smtp_password"}


def now_s():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_s():
    return datetime.now().strftime("%Y-%m-%d")


TSP_REPLIES_DDL = '''CREATE TABLE IF NOT EXISTS tsp_replies(
  id INTEGER PRIMARY KEY AUTOINCREMENT, request_id INTEGER NOT NULL REFERENCES requests(id),
  tsp_id INTEGER NOT NULL REFERENCES tsps(id), email_id INTEGER NOT NULL REFERENCES email_log(id), received_date TEXT, received_time TEXT DEFAULT '', note TEXT DEFAULT '',
  marked_by INTEGER REFERENCES users(id), marked_at TEXT, source TEXT DEFAULT 'MANUAL', mail_from TEXT DEFAULT '', mail_subject TEXT DEFAULT '', email_ref TEXT DEFAULT '',
  UNIQUE(email_id));
CREATE INDEX IF NOT EXISTS ix_reply_req ON tsp_replies(request_id);
'''
AP_PHYS = ("build", "skin_color", "height_cm", "weight_kg", "hair_style", "eye_color", "habits", "marks")


def migrate(con):
    """Bring an older database up to date (adds columns that do not exist yet)."""
    def add(table, col, ddl):
        if col not in [r[1] for r in con.execute("PRAGMA table_info(%s)" % table)]:
            con.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, col, ddl))
    add("email_log", "ref", "TEXT DEFAULT ''")
    for c_, d_ in (("received_time", "TEXT DEFAULT ''"), ("source", "TEXT DEFAULT 'MANUAL'"), ("mail_from", "TEXT DEFAULT ''"), ("mail_subject", "TEXT DEFAULT ''"), ("email_ref", "TEXT DEFAULT ''")):
        add("tsp_replies", c_, d_)
    if "email_id" not in [r[1] for r in con.execute("PRAGMA table_info(tsp_replies)")]:     # replies were kept per TSP: now one per e-mail (copied to each sent e-mail of that TSP)
        con.execute("ALTER TABLE tsp_replies RENAME TO tsp_replies_old")
        con.executescript(TSP_REPLIES_DDL)
        con.execute("INSERT OR IGNORE INTO tsp_replies(request_id,tsp_id,email_id,received_date,received_time,note,marked_by,marked_at,source,mail_from,mail_subject,email_ref) "
                    "SELECT o.request_id,o.tsp_id,e.id,o.received_date,o.received_time,o.note,o.marked_by,o.marked_at,o.source,o.mail_from,o.mail_subject,o.email_ref "
                    "FROM tsp_replies_old o JOIN email_log e ON e.request_id=o.request_id AND e.tsp_id=o.tsp_id AND e.status='SENT'")
        con.execute("DROP TABLE tsp_replies_old")
        con.execute("CREATE INDEX IF NOT EXISTS ix_reply_req ON tsp_replies(request_id)")
    for c_, d_ in (("ps_reply_date", "TEXT"), ("ps_reply_note", "TEXT DEFAULT ''"), ("ps_reply_by", "INTEGER"), ("ps_reply_at", "TEXT")):
        add("requests", c_, d_)
    for c_, d_ in (("ps_reply_date", "TEXT"), ("ps_reply_note", "TEXT DEFAULT ''"), ("ps_reply_by", "INTEGER"), ("ps_reply_at", "TEXT")):
        add("email_log", c_, d_)
    if con.execute("SELECT 1 FROM requests WHERE ps_reply_date IS NOT NULL LIMIT 1").fetchone():     # earlier version: one mark per request -> move it to its mails
        con.execute("UPDATE email_log SET ps_reply_date=(SELECT ps_reply_date FROM requests r WHERE r.id=email_log.request_id), ps_reply_note=(SELECT ps_reply_note FROM requests r WHERE r.id=email_log.request_id), "
                    "ps_reply_by=(SELECT ps_reply_by FROM requests r WHERE r.id=email_log.request_id), ps_reply_at=(SELECT ps_reply_at FROM requests r WHERE r.id=email_log.request_id) "
                    "WHERE status='SENT' AND ps_reply_date IS NULL AND request_id IN (SELECT id FROM requests WHERE ps_reply_date IS NOT NULL)")
        con.execute("UPDATE requests SET ps_reply_date=NULL, ps_reply_note='', ps_reply_by=NULL, ps_reply_at=NULL")
    add("requests", "types", "TEXT DEFAULT ''")
    add("requests", "sections", "TEXT DEFAULT ''")
    add("requests", "io_name", "TEXT DEFAULT ''")
    add("requests", "hide_ps", "INTEGER DEFAULT 0")          # 1 = not shown to police station / division users
    add("requests", "final_at", "TEXT")                      # set when every e-mail of the request was processed and replied to the police station
    add("requests", "final_note", "TEXT DEFAULT ''")
    add("divisions", "email", "TEXT DEFAULT ''")             # the division's e-mail id: copy of the TSP replies mailed to the police station
    for c_, d_ in (("mail_status", "TEXT DEFAULT ''"), ("mail_at", "TEXT"), ("mail_to", "TEXT DEFAULT ''"), ("mail_cc", "TEXT DEFAULT ''"), ("mail_msg", "TEXT DEFAULT ''"),
                   ("mail_attempts", "INTEGER DEFAULT 0"), ("archived", "INTEGER DEFAULT 0"), ("archive_error", "TEXT DEFAULT ''"), ("mail_files", "TEXT DEFAULT '[]'"), ("mail_mode", "TEXT DEFAULT ''")):
        add("reply_files", c_, d_)
    rf = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='reply_files'").fetchone()
    if rf and re.search(r"email_id\s+INTEGER\s+NOT\s+NULL\s+UNIQUE", rf[0]):          # one TSP e-mail can get several reply mails: the UNIQUE(email_id) is dropped
        ddl = re.sub(r"(email_id\s+INTEGER\s+NOT\s+NULL)\s+UNIQUE", r"\1", rf[0])
        ddl = re.sub(r"CREATE TABLE\s+(IF NOT EXISTS\s+)?\"?reply_files\"?\s*\(", "CREATE TABLE reply_files__n(", ddl, count=1)
        con.execute("DROP TABLE IF EXISTS reply_files__n")
        con.execute(ddl)
        con.execute("INSERT INTO reply_files__n SELECT * FROM reply_files")
        con.execute("DROP TABLE reply_files")
        con.execute("ALTER TABLE reply_files__n RENAME TO reply_files")
    add("reply_files", "msg_key", "TEXT DEFAULT ''")           # Message-ID of the TSP mail this row handles (one e-mail can get several reply mails)
    add("reply_files", "part_no", "INTEGER")                   # 'Part 2/3' in the subject of the TSP mail: 2
    add("reply_files", "part_total", "INTEGER")                # ... and 3
    add("reply_files", "no_wait", "INTEGER DEFAULT 0")         # 1 = mailed by hand (button): do not wait for more parts
    add("reply_files", "part", "INTEGER DEFAULT 1")            # 1 = first reply mail, 2 = second ...
    con.execute("CREATE INDEX IF NOT EXISTS ix_reply_files_email ON reply_files(email_id)")
    add("sm_requests", "platform_ref", "TEXT DEFAULT ''")
    add("dak_entries", "reply_to_id", "INTEGER")
    for c_ in AP_PHYS:
        add("ap_persons", c_, "TEXT DEFAULT ''")
    add("cyber_firs", "remarks", "TEXT DEFAULT ''")
    add("cyber_firs", "type_id", "INTEGER")
    add("dak_entries", "action_id", "INTEGER")
    add("dak_entries", "action_remarks", "TEXT DEFAULT ''")
    add("dak_entries", "source_id", "INTEGER")
    add("dak_entries", "ps_id", "INTEGER")
    if con.execute("SELECT 1 FROM dak_entries WHERE action_id IS NULL AND COALESCE(action_taken,'')<>''").fetchone():      # earlier free-text action -> remarks
        con.execute("INSERT OR IGNORE INTO dak_actions(name,active,is_pending) VALUES('Action taken',1,0)")
        con.execute("UPDATE dak_entries SET action_remarks=action_taken, action_taken='Action taken', action_id=(SELECT id FROM dak_actions WHERE name='Action taken') "
                    "WHERE action_id IS NULL AND COALESCE(action_taken,'')<>''")
    for r in con.execute("SELECT DISTINCT source FROM dak_entries WHERE source_id IS NULL").fetchall():     # earlier free-text sources -> master
        con.execute("INSERT OR IGNORE INTO dak_sources(name,active) VALUES(?,1)", (r[0],))
    con.execute("UPDATE dak_entries SET source_id=(SELECT id FROM dak_sources WHERE name=dak_entries.source) WHERE source_id IS NULL")
    con.execute("UPDATE dak_entries SET ps_id=(SELECT id FROM police_stations WHERE lower(name)=lower(dak_entries.thana)) WHERE ps_id IS NULL AND COALESCE(thana,'')<>''")
    if "edit_locked" not in [r[1] for r in con.execute("PRAGMA table_info(sm_requests)")]:    # notices are locked once the platform reference number is saved
        con.execute("ALTER TABLE sm_requests ADD COLUMN edit_locked INTEGER DEFAULT 0")
        con.execute("UPDATE sm_requests SET edit_locked=1 WHERE COALESCE(platform_ref,'')<>''")
    for c in ("address", "phone", "email"):
        add("police_stations", c, "TEXT DEFAULT ''")
    for c, d in (("kind", "TEXT DEFAULT 'DUR'"), ("amends", "INTEGER"), ("note", "TEXT DEFAULT ''"), ("addr_locked", "INTEGER DEFAULT 0"),
                 ("raw", "BLOB"), ("archived", "INTEGER DEFAULT 0"), ("archive_error", "TEXT DEFAULT ''"), ("archived_at", "TEXT")):
        add("email_log", c, d)
    con.execute("CREATE TABLE IF NOT EXISTS divisions(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, active INTEGER DEFAULT 1)")
    add("police_stations", "division_id", "INTEGER")
    add("police_stations", "code", "TEXT DEFAULT ''")
    add("users", "division_id", "INTEGER")
    add("users", "email", "TEXT DEFAULT ''")
    add("users", "sess_ver", "INTEGER DEFAULT 0")
    con.execute("UPDATE schema_version SET v=3")


def init_db():
    """Create data dir, database, tables, defaults and first admin if missing; migrate older databases."""
    os.makedirs(DATA_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=30)
    try:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)
        if not con.execute("SELECT 1 FROM schema_version").fetchone():
            con.execute("INSERT INTO schema_version VALUES(1)")
        migrate(con)
        for k, v in DEFAULT_SETTINGS.items():
            con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        if not con.execute("SELECT 1 FROM settings WHERE key='dak_actions_seeded'").fetchone():
            con.execute("INSERT OR IGNORE INTO dak_actions(name,active,is_pending) VALUES('Pending',1,1)")
            for t in ("Forwarded to PS", "Reply Sent", "Filed", "No Action"):
                con.execute("INSERT OR IGNORE INTO dak_actions(name,active,is_pending) VALUES(?,1,0)", (t,))
            con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('dak_actions_seeded','1')")
        con.execute("UPDATE dak_entries SET action_id=(SELECT id FROM dak_actions WHERE is_pending=1) WHERE action_id IS NULL")
        if not con.execute("SELECT 1 FROM settings WHERE key='dak_types_seeded'").fetchone():      # starter dak types (editable / deletable afterwards)
            for t in ("Letter", "Court order / Summons", "Complaint / Application", "Notice", "Report / Reply", "Request for information", "RTI", "Other"):
                con.execute("INSERT OR IGNORE INTO dak_types(name,active) VALUES(?,1)", (t,))
            con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('dak_types_seeded','1')")
        if not con.execute("SELECT 1 FROM settings WHERE key='cfir_types_seeded'").fetchone():     # starter cyber FIR types (editable afterwards)
            for t in ("Financial Fraud", "Mule Account", "Fake Social Media Accounts", "FAST"):
                con.execute("INSERT OR IGNORE INTO cyber_fir_types(name,active) VALUES(?,1)", (t,))
            con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('cfir_types_seeded','1')")
        if not con.execute("SELECT 1 FROM users").fetchone():
            from werkzeug.security import generate_password_hash
            pwd = "Admin@%d" % (secrets.randbelow(900000) + 100000)
            con.execute("INSERT INTO users(username,full_name,role,password_hash,must_change,active,created_at) "
                        "VALUES('admin','System Administrator','admin',?,1,1,?)",
                        (generate_password_hash(pwd), now_s()))
            for t in ("Jio", "Airtel", "Vi", "BSNL", "MTNL"):
                con.execute("INSERT OR IGNORE INTO tsps(name,alias,email,active) VALUES(?,?,?,1)", (t, "", ""))
            path = os.path.join(DATA_DIR, "FIRST_RUN_ADMIN_PASSWORD.txt")
            with open(path, "w") as f:
                f.write("username: admin\npassword: %s\n(change at first login, then delete this file)\n" % pwd)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
            print("=" * 60)
            print(" First run: database created at", DB_PATH)
            print(" Admin login ->  username: admin   password:", pwd)
            print(" (also saved in %s ; change it at first login)" % path)
            print("=" * 60)
        con.commit()
    finally:
        con.close()


def secret_key():
    p = os.path.join(DATA_DIR, "secret.key")
    if not os.path.exists(p):
        with open(p, "w") as f:
            f.write(secrets.token_hex(32))
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
    return open(p).read().strip()


os.makedirs(DATA_DIR, exist_ok=True)
app = Flask(__name__, static_folder=os.path.join(BASE_DIR, "static"), static_url_path="/static")
app.secret_key = secret_key()
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
                  PERMANENT_SESSION_LIFETIME=timedelta(hours=int(os.environ.get("SESSION_HOURS", "12"))),
                  MAX_CONTENT_LENGTH=5 * 1024 * 1024)


class Err(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.msg, self.code = msg, code


@app.errorhandler(Err)
def _err(e):
    return jsonify(error=e.msg), e.code


@app.errorhandler(404)
def _404(e):
    return jsonify(error="Not found"), 404


@app.errorhandler(413)
def _413(e):
    return jsonify(error="Payload too large"), 413


@app.errorhandler(Exception)
def _500(e):
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):                 # 405, 400 ... keep their own status code
        return jsonify(error=e.name), (e.code or 500)
    app.logger.exception("Unhandled error")
    return jsonify(error="Internal server error"), 500


# ---------------------------------------------------------------- db helpers
def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=30)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db


@app.teardown_appcontext
def _close(exc):
    d = g.pop("db", None)
    if d is not None:
        try:
            d.rollback() if exc else d.commit()
        finally:
            d.close()


def q(sql, args=()):
    return [dict(r) for r in db().execute(sql, args).fetchall()]


def one(sql, args=()):
    r = db().execute(sql, args).fetchone()
    return dict(r) if r else None


def ex(sql, args=()):
    return db().execute(sql, args)


def settings():
    return {r["key"]: r["value"] for r in q("SELECT key,value FROM settings")}


def client_ip():
    hops = int(os.environ.get("TRUST_PROXY_HOPS", "0") or 0)
    if hops > 0:
        parts = [p.strip() for p in request.headers.get("X-Forwarded-For", "").split(",") if p.strip()]
        if len(parts) >= hops:
            return parts[-hops]
    return request.remote_addr or ""


def _is_public(a):
    try:
        x = ipaddress.ip_address(a)
        return not (x.is_private or x.is_loopback or x.is_link_local or x.is_reserved or x.is_unspecified)
    except ValueError:
        return False


def client_ip_full():
    """Address(es) to record: the client's original public address plus its local (LAN) address.
    - the address of the connection itself (remote_addr) is the client's local address when it is a private one;
    - a public address is taken from the connection (port-forwarded / direct) or, when the connection comes from a
      proxy / router on the private network, from X-Forwarded-For / X-Real-IP / CF-Connecting-IP.
    Stored as e.g. '203.0.113.5 (local 192.168.1.20)'; just the one address when both are the same."""
    peer = request.remote_addr or ""
    try:
        peer_private = bool(peer) and not _is_public(peer)
    except Exception:
        peer_private = False
    pub = peer if _is_public(peer) else ""
    if not pub and peer_private:      # headers are believed only when set by a proxy sitting on the private network
        cands = [p.strip() for p in request.headers.get("X-Forwarded-For", "").split(",")]
        cands += [request.headers.get("CF-Connecting-IP", "").strip(), request.headers.get("X-Real-IP", "").strip()]
        pub = next((c for c in cands if _is_public(c)), "")
    fwd_local = ""
    if peer_private and peer.startswith(("127.", "::1")):     # a proxy on this machine: the real local address may be in the header chain
        fwd_local = next((c.strip() for c in request.headers.get("X-Forwarded-For", "").split(",") if c.strip() and not _is_public(c.strip())), "")
    local = fwd_local or (peer if peer_private else "")
    if pub and local and pub != local:
        return "%s (local %s)" % (pub, local)
    return pub or local or peer


def audit(action, entity=None, entity_id=None, detail="", username=None, user_id=None):
    u = g.get("user")
    ex("INSERT INTO activity_log(ts,user_id,username,ip,action,entity,entity_id,detail) VALUES(?,?,?,?,?,?,?,?)",
       (now_s(), user_id if user_id is not None else (u["id"] if u else None),
        username or (u["username"] if u else None), client_ip_full(), action, entity, entity_id, detail[:2000]))


def body():
    return request.get_json(force=True, silent=True) or {}


_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def s(v):
    """Text field: trimmed; control characters (CR/LF/NUL ...) are removed so they cannot reach mail headers or exports."""
    return _CTRL.sub(" ", (v if isinstance(v, str) else ("" if v is None else str(v)))).strip()


# ---------------------------------------------------------------- auth + idle timeout
def session_timeout():
    """Idle timeout in seconds (Admin > Mail & Settings)."""
    try:
        m = int(settings().get("session_timeout_min") or 15)
    except ValueError:
        m = 15
    return max(1, min(m, 480)) * 60


@app.before_request
def _before():
    g.user = None
    if not request.path.startswith("/api/"):
        return
    uid = session.get("uid")
    if uid:
        u = one("SELECT * FROM users WHERE id=? AND active=1", (uid,))
        if u and ((session.get("sv") or 0) != (u["sess_ver"] or 0) or session.get("ua") != _ua_hash()
                  or (settings().get("bind_session_ip") == "1" and session.get("ip") != client_ip())):
            u = None                                     # logged out elsewhere / password changed / cookie used from another browser
        if not u:
            session.clear()
        else:
            now, tmo = int(time.time()), session_timeout()
            if now - int(session.get("last", now)) > tmo:
                g.user = u
                audit("SESSION_TIMEOUT", "user", u["id"], "idle for more than %d minute(s)" % (tmo // 60))
                db().commit()
                g.user = None
                session.clear()
                if request.path not in ("/api/login", "/api/logout"):
                    return jsonify(error="Session timed out due to inactivity. Please login again.", timeout=True), 401
            else:
                g.user = u
                if not (request.method == "GET" and request.headers.get("X-Passive") == "1"):
                    session["last"] = now
    if request.path.startswith("/api/v1/"):
        return
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.path not in ("/api/login", "/api/login/otp", "/api/login/otp/resend"):
        tok = request.headers.get("X-CSRF-Token", "")
        if not g.user or not session.get("csrf") or not secrets.compare_digest(tok, session["csrf"]):
            return jsonify(error="Session expired or invalid request token. Please reload and login."), 403
    if g.user and g.user["must_change"] and request.path not in ("/api/me", "/api/change-password", "/api/logout", "/api/ping"):
        return jsonify(error="password_change_required"), 403


@app.after_request
def _after(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    if request.is_secure or request.headers.get("X-Forwarded-Proto", "").lower() == "https":
        resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    resp.headers["Content-Security-Policy"] = ("default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                               "img-src 'self' data:; frame-ancestors 'none'")
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    elif request.path == "/" or request.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"      # always revalidate, so updated JS/CSS load after an upgrade
    return resp


def need(*roles):
    def deco(fn):
        def wrapper(*a, **kw):
            if not g.user:
                raise Err("Login required", 401)
            if roles and g.user["role"] not in roles:
                raise Err("You are not authorised for this action", 403)
            return fn(*a, **kw)
        wrapper.__name__ = fn.__name__
        return wrapper
    return deco


COMMON_PW = {"password", "passw0rd", "password1", "password123", "admin123", "admin@123", "welcome1", "welcome123", "qwerty123", "letmein123", "india@123", "police123", "police@123", "changeme", "abcd1234", "iloveyou1"}
PW_RULE = "Password must be at least 10 characters with an upper-case letter, a lower-case letter and a digit (not a common password, not the username)"


def valid_password(p, username=""):
    if not isinstance(p, str) or len(p) < 10 or len(p) > 128:
        return False
    if not (re.search(r"[a-z]", p) and re.search(r"[A-Z]", p) and re.search(r"\d", p)):
        return False
    pl = p.lower()
    if pl in COMMON_PW or re.sub(r"[^a-z0-9]", "", pl) in COMMON_PW:
        return False
    if username and len(username) >= 3 and username.lower() in pl:
        return False
    return True


def user_public(u):
    ps = one("SELECT name FROM police_stations WHERE id=?", (u["ps_id"],)) if u.get("ps_id") else None
    dv = one("SELECT name FROM divisions WHERE id=?", (u["division_id"],)) if u.get("division_id") else None
    return {"id": u["id"], "username": u["username"], "full_name": u["full_name"], "role": u["role"],
            "ps_id": u["ps_id"], "ps_name": ps["name"] if ps else None, "division_id": u.get("division_id"),
            "division_name": dv["name"] if dv else None, "email": u.get("email") or "", "must_change": bool(u["must_change"])}


def scope_ps_ids(u=None):
    """Police stations a user may see / work on: None = all (Cyber Cell / Admin); a list for a PS user (own station) or a division user
    (every station of the division)."""
    u = u or g.user
    if u["role"] == "ps":
        return [u["ps_id"]]
    if u["role"] == "division":
        return [r["id"] for r in q("SELECT id FROM police_stations WHERE division_id=?", (u["division_id"],))]
    return None


def restricted(u=None):
    return (u or g.user)["role"] in ("ps", "division")


def ps_in_clause(col, ids):
    ids = list(ids) or [-1]
    return "%s IN (%s)" % (col, ",".join("?" * len(ids))), ids


def _ua_hash():
    return hashlib.sha256((request.headers.get("User-Agent") or "").encode("utf8", "ignore")).hexdigest()[:16]


def _login_session(u):
    session.clear()
    session.permanent = True
    session["uid"], session["csrf"], session["last"] = u["id"], secrets.token_hex(16), int(time.time())
    session["sv"], session["ua"], session["ip"] = u["sess_ver"] or 0, _ua_hash(), client_ip()
    ex("UPDATE users SET last_login=? WHERE id=?", (now_s(), u["id"]))
    g.user = u
    audit("LOGIN", "user", u["id"], "login ok")
    return jsonify(user=user_public(u), csrf=session["csrf"])


def cyber_otp_on():
    return (settings().get("cyber_otp", "1") or "1") == "1"


def otp_needed(u):
    """Police station / division users always use the e-mail OTP; Cyber Cell users only while the admin setting is On. The System Admin never."""
    if u["role"] == "cyber":
        return cyber_otp_on()
    return u["role"] in ("ps", "division")


def otp_settings(st):
    """The OTP mailbox is separate from the notice mailbox (SMTP only) - map it onto the keys _smtp_open expects."""
    return {"smtp_host": st.get("otp_smtp_host", ""), "smtp_port": st.get("otp_smtp_port") or "587",
            "smtp_security": st.get("otp_smtp_security") or "starttls", "smtp_user": st.get("otp_smtp_user", ""),
            "smtp_password": st.get("otp_smtp_password", ""), "smtp_timeout": st.get("smtp_timeout") or "30",
            "smtp_from": st.get("otp_smtp_from") or st.get("otp_smtp_user", "")}


def otp_send_mail(to, subject, body_text, st, attach=None):
    o = otp_settings(st)
    if not o["smtp_host"] or not o["smtp_from"]:
        raise RuntimeError("OTP e-mail (SMTP) is not configured in Admin > Mail & Settings")
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, o["smtp_from"], to
    msg["Date"], msg["Message-ID"] = formatdate(localtime=True), make_msgid()
    msg.set_content(body_text)
    if attach:
        msg.add_attachment(attach[1], maintype="application", subtype="zip", filename=attach[0])
    srv = _smtp_open(o, "CDR_OTP_SMTP_PASSWORD")
    try:
        srv.send_message(msg, from_addr=o["smtp_from"], to_addrs=[to])
    finally:
        try:
            srv.quit()
        except Exception:
            pass


def otp_hash(uid, code):
    return hashlib.sha256(("%d:%s:%s" % (uid, code, app.secret_key if isinstance(app.secret_key, str) else app.secret_key.decode("latin1"))).encode()).hexdigest()


def mask_email(e):
    n, _, d = (e or "").partition("@")
    return (n[:2] + "*" * max(1, len(n) - 2) + "@" + d) if d else ""


def otp_issue(u):
    """Create + mail a fresh OTP for this user. Raises Err (nothing is stored when the mail could not be sent)."""
    st = settings()
    if not otp_settings(st)["smtp_host"]:
        audit("LOGIN_OTP_UNAVAILABLE", "user", u["id"], "OTP SMTP not configured", username=u["username"], user_id=u["id"])
        db().commit()
        raise Err("Login OTP e-mail is not configured. Please contact the Cyber Cell / System Admin.", 503)
    if not EMAIL_RE.match(u.get("email") or ""):
        audit("LOGIN_OTP_UNAVAILABLE", "user", u["id"], "no e-mail on the account", username=u["username"], user_id=u["id"])
        db().commit()
        raise Err("No e-mail address is set for your account. Please contact the Cyber Cell / System Admin.", 403)
    try:
        mins = max(1, min(int(st.get("otp_minutes") or 5), 30))
    except ValueError:
        mins = 5
    code = "%06d" % secrets.randbelow(1000000)
    ex("UPDATE login_otps SET used=1 WHERE user_id=? AND used=0", (u["id"],))
    ex("INSERT INTO login_otps(user_id,code_hash,created_at,expires_at,ip) VALUES(?,?,?,?,?)",
       (u["id"], otp_hash(u["id"], code), now_s(), (datetime.now() + timedelta(minutes=mins)).strftime("%Y-%m-%d %H:%M:%S"), client_ip()))
    try:
        otp_send_mail(u["email"], "Login OTP - %s" % (st.get("office_name") or "CDR Manager"),
                      "Your one-time password for login is: %s\n\nIt is valid for %d minute(s). Requested for user '%s' from IP %s on %s.\n"
                      "If you did not try to login, ignore this mail and inform the Cyber Cell."
                      % (code, mins, u["username"], client_ip(), now_s()), st)
    except Exception as e:
        ex("UPDATE login_otps SET used=1 WHERE user_id=? AND used=0", (u["id"],))
        audit("LOGIN_OTP_SEND_FAILED", "user", u["id"], str(e)[:300], username=u["username"], user_id=u["id"])
        db().commit()
        raise Err("The OTP e-mail could not be sent. Please try again or contact the Cyber Cell.", 502)
    audit("LOGIN_OTP_SENT", "user", u["id"], "to %s" % mask_email(u["email"]), username=u["username"], user_id=u["id"])
    return mins


_DH = []


def _DUMMY_HASH():
    if not _DH:
        from werkzeug.security import generate_password_hash
        _DH.append(generate_password_hash(secrets.token_hex(8)))
    return _DH[0]


@app.post("/api/login")
def login():
    b = body()
    un, pw, ip = s(b.get("username")).lower(), b.get("password") or "", client_ip()
    st = settings()
    def _n(k, d):
        try:
            return max(1, int(st.get(k) or d))
        except ValueError:
            return d
    lmin = _n("lock_minutes", 15)
    since = (datetime.now() - timedelta(minutes=lmin)).strftime("%Y-%m-%d %H:%M:%S")
    fails_ui = one("SELECT COUNT(*) c FROM login_attempts WHERE username=? AND ip=? AND ok=0 AND ts>?", (un, ip, since))["c"]
    fails_u = one("SELECT COUNT(*) c FROM login_attempts WHERE username=? AND ok=0 AND ts>?", (un, since))["c"]
    fails_i = one("SELECT COUNT(*) c FROM login_attempts WHERE ip=? AND ok=0 AND ts>?", (ip, since))["c"]
    # lock per user+IP (an outsider cannot lock the real user out of his own PC); a high all-IP limit still stops a spread-out guessing attack
    if fails_ui >= _n("lock_user_ip", 5) or fails_u >= _n("lock_user_any", 15) or fails_i >= _n("lock_ip", 20):
        audit("LOGIN_LOCKED", "user", None, "too many failed attempts", username=un)
        raise Err("Too many failed attempts. Try again after %d minutes." % lmin, 429)
    from werkzeug.security import check_password_hash
    u = one("SELECT * FROM users WHERE lower(username)=? AND active=1", (un,))
    if u:
        ok = bool(check_password_hash(u["password_hash"], pw))
    else:
        check_password_hash(_DUMMY_HASH(), pw)                      # same time as a real user: no username guessing by timing
        ok = False
    ex("INSERT INTO login_attempts(username,ip,ts,ok) VALUES(?,?,?,?)", (un, ip, now_s(), 1 if ok else 0))
    if not ok:
        audit("LOGIN_FAILED", "user", None, "invalid credentials", username=un)
        db().commit()
        raise Err("Invalid username or password", 401)
    if u["role"] == "division" and not one("SELECT 1 FROM divisions WHERE id=? AND active=1", (u["division_id"],)):
        raise Err("Your division is inactive. Please contact the Cyber Cell.", 403)
    if otp_needed(u):                      # police station / division / cyber cell users: password + e-mail OTP
        session.clear()
        mins = otp_issue(u)
        session["pending_uid"], session["pending_until"] = u["id"], int(time.time()) + mins * 60
        return jsonify(otp_required=True, email=mask_email(u["email"]), minutes=mins)
    return _login_session(u)


def _pending_user():
    uid, until = session.get("pending_uid"), int(session.get("pending_until") or 0)
    if not uid or time.time() > until:
        session.clear()
        raise Err("The OTP has expired. Please login again.", 401)
    u = one("SELECT * FROM users WHERE id=? AND active=1", (uid,))
    if not u:
        session.clear()
        raise Err("Please login again.", 401)
    return u


@app.post("/api/login/otp")
def login_otp():
    u = _pending_user()
    code = re.sub(r"\D", "", s(body().get("code")))
    row = one("SELECT * FROM login_otps WHERE user_id=? AND used=0 ORDER BY id DESC LIMIT 1", (u["id"],))
    if not row or row["expires_at"] < now_s():
        session.clear()
        raise Err("The OTP has expired. Please login again.", 401)
    if row["attempts"] >= 5:
        ex("UPDATE login_otps SET used=1 WHERE id=?", (row["id"],))
        session.clear()
        audit("LOGIN_OTP_LOCKED", "user", u["id"], "too many wrong OTPs", username=u["username"], user_id=u["id"])
        db().commit()
        raise Err("Too many wrong OTP attempts. Please login again.", 429)
    if not code or not secrets.compare_digest(row["code_hash"], otp_hash(u["id"], code)):
        ex("UPDATE login_otps SET attempts=attempts+1 WHERE id=?", (row["id"],))
        ex("INSERT INTO login_attempts(username,ip,ts,ok) VALUES(?,?,?,0)", (u["username"].lower(), client_ip(), now_s()))
        audit("LOGIN_OTP_FAILED", "user", u["id"], "wrong OTP", username=u["username"], user_id=u["id"])
        db().commit()
        raise Err("Wrong OTP. %d attempt(s) left." % max(0, 4 - row["attempts"]), 401)
    ex("UPDATE login_otps SET used=1 WHERE id=?", (row["id"],))
    return _login_session(u)


@app.post("/api/login/otp/resend")
def login_otp_resend():
    u = _pending_user()
    last = one("SELECT created_at FROM login_otps WHERE user_id=? ORDER BY id DESC LIMIT 1", (u["id"],))
    if last and (datetime.now() - datetime.strptime(last["created_at"], "%Y-%m-%d %H:%M:%S")).total_seconds() < 30:
        raise Err("Please wait 30 seconds before asking for another OTP.", 429)
    if one("SELECT COUNT(*) c FROM login_otps WHERE user_id=? AND created_at>?", (u["id"], (datetime.now() - timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")))["c"] >= 5:
        raise Err("Too many OTP requests. Try again after 15 minutes.", 429)
    mins = otp_issue(u)
    session["pending_until"] = int(time.time()) + mins * 60
    return jsonify(otp_required=True, email=mask_email(u["email"]), minutes=mins)


@app.post("/api/logout")
def logout():
    if g.user:
        audit("LOGOUT", "user", g.user["id"])
        ex("UPDATE users SET sess_ver=COALESCE(sess_ver,0)+1 WHERE id=?", (g.user["id"],))      # a copied cookie is dead from now on
    session.clear()
    return jsonify(ok=True)


@app.get("/api/ping")
def ping():
    """Keep-alive: called by the browser only while the user is actually active."""
    if not g.user:
        raise Err("Login required", 401)
    return jsonify(ok=True)


@app.get("/api/me")
def me():
    if not g.user:
        raise Err("Login required", 401)
    st = settings()
    return jsonify(user=user_public(g.user), csrf=session.get("csrf"),
                   app={"office": st["office_name"], "district": st["district_name"], "rtypes": RTYPES, "presets": PRESETS,
                        "timeout_min": session_timeout() // 60, "imap": bool(st.get("imap_host"))})


@app.post("/api/change-password")
def change_password():
    if not g.user:
        raise Err("Login required", 401)
    from werkzeug.security import check_password_hash, generate_password_hash
    b = body()
    if not check_password_hash(g.user["password_hash"], b.get("old") or ""):
        raise Err("Current password is incorrect")
    new = b.get("new") or ""
    if not valid_password(new, g.user["username"]):
        raise Err(PW_RULE)
    if new == (b.get("old") or ""):
        raise Err("New password must differ from the current one")
    ex("UPDATE users SET password_hash=?, must_change=0, sess_ver=COALESCE(sess_ver,0)+1 WHERE id=?", (generate_password_hash(new), g.user["id"]))
    session["sv"] = (g.user["sess_ver"] or 0) + 1            # this browser stays logged in, every other session of the user is cut off
    audit("PASSWORD_CHANGE", "user", g.user["id"], "self")
    return jsonify(ok=True)


# ---------------------------------------------------------------- users / PS / TSP / settings
@app.get("/api/users")
@need("admin")
def users_list():
    return jsonify(q("SELECT u.id,u.username,u.full_name,u.role,u.ps_id,p.name ps_name,u.division_id,d.name division_name,u.email,u.active,"
                     "u.last_login,u.created_at FROM users u LEFT JOIN police_stations p ON p.id=u.ps_id "
                     "LEFT JOIN divisions d ON d.id=u.division_id ORDER BY u.role,u.username"))


def check_user_fields(b, creating):
    role, ps_id, div_id = s(b.get("role")), b.get("ps_id"), b.get("division_id")
    if role not in ROLES:
        raise Err("Invalid role")
    if not s(b.get("full_name")):
        raise Err("Full name is required")
    email = s(b.get("email"))
    if email and not EMAIL_RE.match(email):
        raise Err("Invalid e-mail address")
    if (role in ("ps", "division") or (role == "cyber" and cyber_otp_on())) and not email:
        raise Err("E-mail address is required for police station / division / cyber cell users (the login OTP is sent there)")
    if role == "ps":
        if not ps_id or not one("SELECT 1 FROM police_stations WHERE id=? AND active=1", (ps_id,)):
            raise Err("Police station user must be linked to an active police station")
        div_id = None
    elif role == "division":
        if not div_id or not one("SELECT 1 FROM divisions WHERE id=? AND active=1", (div_id,)):
            raise Err("Division user must be linked to an active division")
        ps_id = None
    else:
        ps_id = div_id = None
    return role, ps_id, div_id, email


@app.post("/api/users")
@need("admin")
def users_create():
    from werkzeug.security import generate_password_hash
    b = body()
    un = s(b.get("username")).lower()
    if not re.fullmatch(r"[a-z0-9._-]{3,32}", un):
        raise Err("Username must be 3-32 chars: letters, digits, . _ -")
    if one("SELECT 1 FROM users WHERE lower(username)=?", (un,)):
        raise Err("Username already exists")
    role, ps_id, div_id, email = check_user_fields(b, True)
    pw = b.get("password") or ""
    if not valid_password(pw):
        raise Err(PW_RULE)
    cur = ex("INSERT INTO users(username,full_name,role,ps_id,division_id,email,password_hash,must_change,active,created_at) VALUES(?,?,?,?,?,?,?,1,1,?)",
             (un, s(b["full_name"]), role, ps_id, div_id, email, generate_password_hash(pw), now_s()))
    audit("USER_CREATE", "user", cur.lastrowid, "%s role=%s" % (un, role))
    return jsonify(id=cur.lastrowid)


@app.put("/api/users/<int:uid>")
@need("admin")
def users_update(uid):
    b = body()
    u = one("SELECT * FROM users WHERE id=?", (uid,))
    if not u:
        raise Err("User not found", 404)
    role, ps_id, div_id, email = check_user_fields(b, False)
    active = 1 if b.get("active", True) else 0
    if uid == g.user["id"] and (not active or role != "admin"):
        raise Err("You cannot deactivate or demote your own account")
    if u["role"] == "admin" and (role != "admin" or not active):
        if one("SELECT COUNT(*) c FROM users WHERE role='admin' AND active=1 AND id<>?", (uid,))["c"] == 0:
            raise Err("At least one active admin is required")
    ex("UPDATE users SET full_name=?, role=?, ps_id=?, division_id=?, email=?, active=? WHERE id=?",
       (s(b["full_name"]), role, ps_id, div_id, email, active, uid))
    audit("USER_UPDATE", "user", uid, "role=%s active=%s" % (role, active))
    return jsonify(ok=True)


@app.post("/api/users/<int:uid>/reset-password")
@need("admin")
def users_reset(uid):
    from werkzeug.security import generate_password_hash
    if not one("SELECT 1 FROM users WHERE id=?", (uid,)):
        raise Err("User not found", 404)
    pw = s(body().get("new_password")) or ("Reset@%d" % (secrets.randbelow(900000) + 100000))
    if not valid_password(pw):
        raise Err(PW_RULE)
    ex("UPDATE users SET password_hash=?, must_change=1, sess_ver=COALESCE(sess_ver,0)+1 WHERE id=?", (generate_password_hash(pw), uid))
    ex("DELETE FROM login_attempts WHERE username=(SELECT lower(username) FROM users WHERE id=?)", (uid,))
    audit("PASSWORD_RESET", "user", uid, "by admin")
    return jsonify(temp_password=pw)


@app.get("/api/police-stations")
def ps_list():
    if not g.user:
        raise Err("Login required", 401)
    sc = scope_ps_ids()
    if sc is not None:
        cl, ids = ps_in_clause("p.id", sc)
        return jsonify(q("SELECT p.*, d.name division_name FROM police_stations p LEFT JOIN divisions d ON d.id=p.division_id WHERE " + cl + " ORDER BY p.name", ids))
    return jsonify(q("SELECT p.*, d.name division_name FROM police_stations p LEFT JOIN divisions d ON d.id=p.division_id ORDER BY p.name"))


def div_email(b):
    """Division e-mail id(s), comma separated - the copy of the replies mailed to the police stations goes here."""
    ids = split_emails(s(b.get("email")))
    for x in ids:
        if not EMAIL_RE.match(x):
            raise Err("Invalid division e-mail address: " + x)
    return ", ".join(ids)


@app.get("/api/divisions")
@need("admin", "cyber")
def divisions_list():
    return jsonify(q("SELECT d.*, (SELECT COUNT(*) FROM police_stations p WHERE p.division_id=d.id) n_ps, "
                     "(SELECT group_concat(p.name, ', ') FROM police_stations p WHERE p.division_id=d.id) ps_names FROM divisions d ORDER BY d.name"))


@app.post("/api/divisions")
@need("admin")
def divisions_create():
    name = s(body().get("name"))
    if not name:
        raise Err("Division / circle name is required")
    if one("SELECT 1 FROM divisions WHERE lower(name)=lower(?)", (name,)):
        raise Err("Division already exists")
    em = div_email(body())
    cur = ex("INSERT INTO divisions(name,active,email) VALUES(?,1,?)", (name, em))
    audit("DIVISION_CREATE", "division", cur.lastrowid, name)
    return jsonify(id=cur.lastrowid)


@app.put("/api/divisions/<int:did>")
@need("admin")
def divisions_update(did):
    b = body()
    name = s(b.get("name"))
    if not name:
        raise Err("Name required")
    if not one("SELECT 1 FROM divisions WHERE id=?", (did,)):
        raise Err("Division not found", 404)
    if one("SELECT 1 FROM divisions WHERE lower(name)=lower(?) AND id<>?", (name, did)):
        raise Err("Another division has this name")
    ex("UPDATE divisions SET name=?, active=?, email=? WHERE id=?", (name, 1 if b.get("active", True) else 0, div_email(b), did))
    audit("DIVISION_UPDATE", "division", did, "%s active=%s" % (name, b.get("active", True)))
    return jsonify(ok=True)


@app.delete("/api/divisions/<int:did>")
@need("admin")
def divisions_delete(did):
    """Delete a division. Refused while division users are linked to it; its police stations simply become 'no division'."""
    d = one("SELECT * FROM divisions WHERE id=?", (did,))
    if not d:
        raise Err("Division not found", 404)
    n = one("SELECT COUNT(*) c FROM users WHERE division_id=?", (did,))["c"]
    if n:
        raise Err("%d user(s) are linked to this division. Move or delete those users first (or mark the division Inactive)." % n)
    ps = one("SELECT COUNT(*) c FROM police_stations WHERE division_id=?", (did,))["c"]
    ex("UPDATE police_stations SET division_id=NULL WHERE division_id=?", (did,))
    ex("DELETE FROM divisions WHERE id=?", (did,))
    audit("DIVISION_DELETE", "division", did, "%s (%d police station(s) left without a division)" % (d["name"], ps))
    return jsonify(ok=True, unlinked_police_stations=ps)


@app.delete("/api/police-stations/<int:pid>")
@need("admin")
def ps_delete(pid):
    """Delete a police station that has no history. One with requests / users cannot be deleted (it would break the records) - mark it Inactive."""
    p = one("SELECT * FROM police_stations WHERE id=?", (pid,))
    if not p:
        raise Err("Police station not found", 404)
    nr = one("SELECT COUNT(*) c FROM requests WHERE ps_id=?", (pid,))["c"]
    nr += one("SELECT COUNT(*) c FROM sm_requests WHERE ps_id=?", (pid,))["c"]
    nu = one("SELECT COUNT(*) c FROM users WHERE ps_id=?", (pid,))["c"]
    if nr or nu:
        raise Err("Cannot delete: %d request(s) and %d user(s) belong to this police station. Mark it Inactive instead (history is kept)." % (nr, nu))
    ex("DELETE FROM letter_counters WHERE ps_id=?", (pid,))
    ex("DELETE FROM police_stations WHERE id=?", (pid,))
    audit("PS_DELETE", "police_station", pid, p["name"])
    return jsonify(ok=True)


def ps_division(b):
    d = b.get("division_id")
    if d in (None, "", 0, "0"):
        return None
    if not one("SELECT 1 FROM divisions WHERE id=?", (d,)):
        raise Err("Select a valid division")
    return int(d)


def ps_code(b):
    c = re.sub(r"[^A-Za-z0-9]", "", s(b.get("code"))).upper()[:10]
    return c


EMAIL_RE = re.compile(r"^[^\s@,;]+@[^\s@,;]+\.[^\s@,;]+$")


def split_emails(v):
    return [x.strip() for x in re.split(r"[;,\s]+", v or "") if x.strip()]


def ps_fields(b):
    em = s(b.get("email"))
    if em and not EMAIL_RE.match(em):
        raise Err("Invalid police station e-mail address")
    return s(b.get("district")), s(b.get("address"))[:200], s(b.get("phone"))[:40], em


@app.post("/api/police-stations")
@need("admin")
def ps_create():
    b = body()
    name = s(b.get("name"))
    if not name:
        raise Err("Police station name required")
    if one("SELECT 1 FROM police_stations WHERE lower(name)=lower(?)", (name,)):
        raise Err("Police station already exists")
    dist, addr, ph, em = ps_fields(b)
    cur = ex("INSERT INTO police_stations(name,district,address,phone,email,active,division_id,code) VALUES(?,?,?,?,?,1,?,?)",
             (name, dist, addr, ph, em, ps_division(b), ps_code(b)))
    audit("PS_CREATE", "police_station", cur.lastrowid, name)
    return jsonify(id=cur.lastrowid)


@app.put("/api/police-stations/<int:pid>")
@need("admin")
def ps_update(pid):
    b = body()
    name = s(b.get("name"))
    if not name:
        raise Err("Name required")
    if one("SELECT 1 FROM police_stations WHERE lower(name)=lower(?) AND id<>?", (name, pid)):
        raise Err("Another police station has this name")
    dist, addr, ph, em = ps_fields(b)
    ex("UPDATE police_stations SET name=?, district=?, address=?, phone=?, email=?, active=?, division_id=?, code=? WHERE id=?",
       (name, dist, addr, ph, em, 1 if b.get("active", True) else 0, ps_division(b), ps_code(b), pid))
    audit("PS_UPDATE", "police_station", pid, name)
    return jsonify(ok=True)


@app.get("/api/tsps")
@need("admin", "cyber")
def tsps_list():
    return jsonify(q("SELECT * FROM tsps ORDER BY name"))


@app.post("/api/tsps")
@need("admin")
def tsps_create():
    b = body()
    name = s(b.get("name"))
    if not name:
        raise Err("TSP name required")
    emails = split_emails(b.get("email"))
    bad = [e for e in emails if not EMAIL_RE.match(e)]
    if bad:
        raise Err("Invalid email: " + ", ".join(bad))
    if one("SELECT 1 FROM tsps WHERE lower(name)=lower(?)", (name,)):
        raise Err("TSP already exists")
    cur = ex("INSERT INTO tsps(name,alias,email,active) VALUES(?,?,?,1)", (name, s(b.get("alias")), "; ".join(emails)))
    audit("TSP_CREATE", "tsp", cur.lastrowid, name)
    return jsonify(id=cur.lastrowid)


@app.put("/api/tsps/<int:tid>")
@need("admin")
def tsps_update(tid):
    b = body()
    name = s(b.get("name"))
    emails = split_emails(b.get("email"))
    bad = [e for e in emails if not EMAIL_RE.match(e)]
    if not name or bad:
        raise Err("Name required" if not name else "Invalid email: " + ", ".join(bad))
    if one("SELECT 1 FROM tsps WHERE lower(name)=lower(?) AND id<>?", (name, tid)):
        raise Err("Another TSP has this name")
    ex("UPDATE tsps SET name=?, alias=?, email=?, active=? WHERE id=?",
       (name, s(b.get("alias")), "; ".join(emails), 1 if b.get("active", True) else 0, tid))
    audit("TSP_UPDATE", "tsp", tid, "%s active=%s" % (name, b.get("active", True)))
    return jsonify(ok=True)


@app.delete("/api/tsps/<int:tid>")
@need("admin")
def tsps_delete(tid):
    """Delete a TSP that was never used. One with requests / mails / replies cannot be deleted - mark it Inactive."""
    t = one("SELECT * FROM tsps WHERE id=?", (tid,))
    if not t:
        raise Err("TSP not found", 404)
    n = (one("SELECT COUNT(*) c FROM request_rows WHERE tsp_id=?", (tid,))["c"] + one("SELECT COUNT(*) c FROM email_log WHERE tsp_id=?", (tid,))["c"]
         + one("SELECT COUNT(*) c FROM tsp_replies WHERE tsp_id=?", (tid,))["c"])
    if n:
        raise Err("Cannot delete: this TSP is used in %d request row(s) / mail(s) / reply record(s). Mark it Inactive instead (history is kept)." % n)
    ex("DELETE FROM tsps WHERE id=?", (tid,))
    audit("TSP_DELETE", "tsp", tid, t["name"])
    return jsonify(ok=True)


SETTING_KEYS = set(DEFAULT_SETTINGS)


@app.get("/api/settings")
@need("admin")
def settings_get():
    st = settings()
    out = {k: v for k, v in st.items() if k not in SECRET_SETTINGS}
    out.pop("logo_image", None)
    out["logo_set"] = bool(st.get("logo_image"))
    out["smtp_password_set"] = bool(st.get("smtp_password") or os.environ.get("CDR_SMTP_PASSWORD"))
    out["imap_password_set"] = bool(st.get("imap_password") or os.environ.get("CDR_IMAP_PASSWORD"))
    out["lookup_auth_value_set"] = bool(st.get("lookup_auth_value"))
    out["otp_smtp_password_set"] = bool(st.get("otp_smtp_password") or os.environ.get("CDR_OTP_SMTP_PASSWORD"))
    for k in ("backup_last_date", "backup_last_status", "backup_last_at"):
        out[k] = st.get(k, "")
    return jsonify(out)


@app.put("/api/settings")
@need("admin")
def settings_put():
    b = body()
    changed = []
    for k, v in b.items():
        if k not in SETTING_KEYS:
            continue
        v = s(v)
        if k in SECRET_SETTINGS and not v:
            continue
        if k == "reply_ps_since":
            continue
        if k == "cc_email":
            em = split_emails(v)
            if [e for e in em if not EMAIL_RE.match(e)]:
                raise Err("Invalid CC email")
            v = "; ".join(em)
        if k == "otp_smtp_from" and v and not EMAIL_RE.match(v):
            raise Err("Invalid OTP sender e-mail address")
        if k == "otp_minutes" and (not v.isdigit() or not 1 <= int(v) <= 30):
            raise Err("OTP validity must be between 1 and 30 minutes")
        if k == "reply_to_ps" and v not in ("0", "1"):
            raise Err("Invalid Email Reply to PS setting")
        if k == "reply_wait_minutes" and (not v.isdigit() or int(v) > 1440):
            raise Err("Wait for more parts must be 0 (do not wait) to 1440 minutes")
        if k == "reply_folder" and (len(v) > 240 or any(c in v for c in '*?"<>|')):
            raise Err("Invalid folder path for the TSP reply files")
        if k in ("cyber_otp",) and v not in ("0", "1"):
            raise Err("Invalid OTP setting")
        if k == "imap_poll_minutes" and (not v.isdigit() or int(v) > 1440):
            raise Err("Inbox check interval must be 0 (off) to 1440 minutes")
        if k == "imap_inbox" and v and not re.fullmatch(r"[A-Za-z0-9 ._/-]{1,60}", v):
            raise Err("Inbox folder may contain letters, digits, space and . _ / - only")
        if k == "backup_enabled" and v not in ("0", "1"):
            raise Err("Invalid backup setting")
        if k == "otp_smtp_security" and v not in ("starttls", "ssl", "none"):
            raise Err("Security must be starttls, ssl or none")
        if k in ("smtp_port", "imap_port", "otp_smtp_port") and v and not v.isdigit():
            raise Err("Port must be a number")
        if k in ("lock_user_ip", "lock_user_any", "lock_ip", "lock_minutes") and (not v.isdigit() or not 1 <= int(v) <= 1000):
            raise Err("Lock-out limits must be numbers between 1 and 1000")
        if k == "bind_session_ip" and v not in ("0", "1"):
            raise Err("Invalid session setting")
        if k == "session_timeout_min" and (not v.isdigit() or not 5 <= int(v) <= 480):
            raise Err("Session timeout must be between 5 and 480 minutes")
        if k in ("smtp_security", "imap_security") and v not in ("starttls", "ssl", "none"):
            raise Err("Security must be starttls, ssl or none")
        if k == "imap_folder" and v and not re.fullmatch(r"[A-Za-z0-9 ._/-]{1,60}", v):
            raise Err("IMAP folder may contain letters, digits, space and . _ / - only")
        if k == "lookup_auth_header" and v and not re.fullmatch(r"[A-Za-z0-9-]{1,40}", v):
            raise Err("Auth header name may contain letters, digits and - only")
        if k == "lookup_url" and v and not re.match(r"^https?://", v):
            raise Err("Lookup URL must start with http:// or https://")
        if k == "reply_to_ps" and v == "1" and (settings().get("reply_to_ps") or "0") != "1":      # only replies that arrive after switching it on are handled
            ex("INSERT INTO settings(key,value) VALUES('reply_ps_since',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (now_s(),))
        ex("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
        changed.append(k)
    audit("SETTINGS_UPDATE", "settings", None, ", ".join(changed))
    return jsonify(ok=True)


# ---------------------------------------------------------------- validation of request rows
def normalise_mobile(v):
    d = re.sub(r"\D", "", v)
    if len(d) == 12 and d.startswith("91"):
        d = d[2:]
    if len(d) == 11 and d.startswith("0"):
        d = d[1:]
    return d


def luhn_ok(d):
    tot, alt = 0, False
    for ch in reversed(d):
        n = int(ch)
        if alt:
            n *= 2
            n -= 9 if n > 9 else 0
        tot += n
        alt = not alt
    return tot % 10 == 0


def parse_date(v, label):
    try:
        return datetime.strptime(v, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise Err(label + " must be a valid date (YYYY-MM-DD)")


def no_future(d, label):
    if d > today_s():
        raise Err(label + " cannot be a future date")
    return d


def parse_time(v, label):
    """Times are stored as HH:MM:SS (HH:MM is accepted and gets :00)."""
    for f in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(v, f).strftime("%H:%M:%S")
        except ValueError:
            pass
    raise Err(label + " must be a valid time (HH:MM:SS)")


def check_value(kind, val, pre):
    if not val:
        raise Err(pre + "number / ID is required")
    if kind == "mobile":
        val = normalise_mobile(val)
        if not re.fullmatch(r"[6-9]\d{9}", val):
            raise Err(pre + "mobile number must be a valid 10-digit number")
    elif kind == "imei":
        val = re.sub(r"\D", "", val)
        if len(val) != 15:
            raise Err(pre + "IMEI must be 15 digits")
        if not luhn_ok(val):
            raise Err(pre + "IMEI %s fails the checksum - please re-check the number" % val)
    elif kind == "imsi":
        val = re.sub(r"\D", "", val)
        if len(val) != 15:
            raise Err(pre + "IMSI must be 15 digits")
    elif kind == "ip":
        try:
            val = str(ipaddress.ip_address(val))
        except ValueError:
            raise Err(pre + "invalid IP address")
    elif kind == "cellid":
        if not re.fullmatch(r"[A-Za-z0-9:_\-/ ]{3,40}", val):
            raise Err(pre + "Cell ID may contain letters, digits and - : _ / only (3-40 chars)")
    else:
        raise Err(pre + "invalid number / ID kind")
    return val


def validate_period(dtype, r, pre):
    """dtype: 'date' | 'datetime' | 'none'. Dates / times may not be in the future."""
    out = {"from_date": "", "from_time": "", "to_date": "", "to_time": ""}
    if dtype == "none":
        return out
    out["from_date"] = no_future(parse_date(s(r.get("from_date")), pre + "from date"), pre + "from date")
    out["to_date"] = no_future(parse_date(s(r.get("to_date")), pre + "to date"), pre + "to date")
    if dtype == "datetime":
        out["from_time"] = parse_time(s(r.get("from_time")), pre + "from time")
        out["to_time"] = parse_time(s(r.get("to_time")), pre + "to time")
        now = datetime.now()
        if (out["to_date"], out["to_time"]) > (now.strftime("%Y-%m-%d"), now.strftime("%H:%M:%S")):
            raise Err(pre + "'to' date / time cannot be in the future")
    if (out["from_date"], out["from_time"]) > (out["to_date"], out["to_time"]):
        raise Err(pre + "'from' is after 'to'")
    return out


def period_type(types):
    d = [RTYPES[t]["dates"] for t in types]
    return "datetime" if "datetime" in d else ("date" if "date" in d else "none")


def sec_txt(r):
    v = (r.get("sections") or "").strip() if r.get("case_type", "FIR") == "FIR" else ""
    return (" u/s " + v) if v else ""


def clean_request(b, keep_types=None):
    crime = re.sub(r"\s+", " ", s(b.get("crime_no")))               # one line only (it goes into mail subjects)
    if not crime:
        raise Err("Crime / complaint number is required")
    io_name = re.sub(r"\s+", " ", s(b.get("io_name")))                  # optional
    case_type = s(b.get("case_type")) or "FIR"
    if case_type not in ("FIR", "Complaint", "Other", "MARG"):
        raise Err("Invalid case type")
    letter_no = s(b.get("ps_letter_no"))      # generated automatically by the server (next_letter_no) for new requests
    letter_date = no_future(parse_date(s(b.get("ps_letter_date")), "Letter date"), "Letter date")
    types = []
    for t in b.get("types") or []:
        t = s(t).upper()
        if t not in RTYPES:
            raise Err("Invalid request type")
        if t not in types:
            types.append(t)
    if not types:
        raise Err("Select at least one request type")
    types = [t for t in RTYPE_ORDER if t in types]
    if tuple(types) not in PRESET_SETS and types != keep_types:
        raise Err("Select one of the listed request types (e.g. Mobile CDR, Mobile CDR + SDR, IMEI IPDR, IPDR)")
    kinds = []
    for t in types:
        if KIND_OF[t] not in kinds:
            kinds.append(KIND_OF[t])
    rows = b.get("rows")
    if not isinstance(rows, list) or not rows:
        raise Err("Add at least one number / ID")
    if len(rows) > 500:
        raise Err("Maximum 500 rows per request")
    seen_in, seen_out, out = set(), set(), []
    for i, r in enumerate(rows, 1):
        r = r or {}
        pre = "Row %d: " % i
        kind = s(r.get("kind")).lower() or (kinds[0] if len(kinds) == 1 else "")
        if kind not in kinds:
            raise Err(pre + "choose what this number / ID is (%s)" % " / ".join(kinds))
        val = check_value(kind, s(r.get("value")), pre)
        tys = [t for t in types if KIND_OF[t] == kind]
        tv = s(r.get("tsp_id"))      # optional TSP chosen already by the police station (Cyber Cell can change it at approval)
        tsp_id, tsp_all = None, 0
        if tv.upper() == "ALL":
            tsp_all = 1
        elif tv:
            act_tsps = q("SELECT * FROM tsps WHERE active=1")
            t_ = next((t for t in act_tsps if str(t["id"]) == tv), None) if tv.isdigit() else tsp_match_in(act_tsps, tv)   # id or TSP name / alias
            if not t_:
                raise Err(pre + "TSP '%s' not found among the active TSPs (leave it blank if unknown)" % tv[:40])
            tsp_id = t_["id"]
        src = dict(r)
        if period_type(tys) == "date":   # duration is given once for the whole request
            for k in ("from_date", "to_date"):
                if s(b.get(k)):
                    src[k] = b.get(k)
        per = validate_period(period_type(tys), src, pre)
        key = (kind, val, per["from_date"], per["from_time"], per["to_date"], per["to_time"])
        if key in seen_in:
            raise Err("Row %d duplicates an earlier row" % i)
        seen_in.add(key)
        for t in tys:
            p = per if has_dur(t) else {"from_date": "", "from_time": "", "to_date": "", "to_time": ""}
            ek = (t, val, p["from_date"], p["from_time"], p["to_date"], p["to_time"])
            if ek in seen_out:
                continue
            seen_out.add(ek)
            out.append(dict(rtype=t, value=val, circle=s(r.get("circle"))[:60], remarks=s(r.get("remarks"))[:300], tsp_id=tsp_id, tsp_all=tsp_all, **p))
    return {"crime_no": crime[:80], "case_type": case_type, "sections": (s(b.get("sections"))[:200] if case_type == "FIR" else ""), "io_name": io_name[:120], "ps_letter_no": letter_no[:80], "ps_letter_date": letter_date,
            "remarks": s(b.get("remarks"))[:500], "types": ",".join(types),
            # Cyber Cell / Admin decide whether the police station / division users can see this request (None = leave as it is)
            "hide_ps": (None if restricted() else (0 if b.get("show_ps", True) in (True, 1, "1", "true", "yes", None) else 1))}, out


def insert_rows(rid, rows):
    for c in rows:
        ex("INSERT INTO request_rows(request_id,rtype,value,from_date,from_time,to_date,to_time,circle,remarks,tsp_id,tsp_all) "
           "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (rid, c["rtype"], c["value"], c["from_date"], c["from_time"], c["to_date"],
                                             c["to_time"], c["circle"], c["remarks"], c.get("tsp_id"), c.get("tsp_all") or 0))


def req_no(rid, created_at):
    return "REQ-%s-%05d" % ((created_at or "0000")[:4], rid)


def types_of(req, rows):
    t = [x for x in (req.get("types") or "").split(",") if x in RTYPES]
    return [x for x in RTYPE_ORDER if x in t] or [x for x in RTYPE_ORDER if any(r["rtype"] == x for r in rows)]


def collapse_rows(rows):
    """Expanded DB rows -> one entry per (number, period) with the list of types requested for that number."""
    groups = OrderedDict()
    for x in rows:
        groups.setdefault((KIND_OF[x["rtype"]], x["value"]), []).append(x)
    out = []
    for (kind, val), xs in groups.items():
        tys = [t for t in RTYPE_ORDER if any(x["rtype"] == t for x in xs)]
        pick, seen = [x for x in xs if has_dur(x["rtype"])] or xs[:1], set()
        for x in pick:
            k = (x["from_date"], x["from_time"], x["to_date"], x["to_time"])
            if k in seen:
                continue
            seen.add(k)
            out.append({"kind": kind, "value": val, "types": tys, "from_date": x["from_date"], "from_time": x["from_time"],
                        "to_date": x["to_date"], "to_time": x["to_time"], "circle": x["circle"], "remarks": x["remarks"],
                        "tsp_id": next((y["tsp_id"] for y in xs if y.get("tsp_id")), None), "tsp_all": int(any(y.get("tsp_all") for y in xs)),
                        "ids": [y["id"] for y in xs if y.get("id")]})
    return out


def resolve_ps(b):
    if g.user["role"] == "ps":
        return g.user["ps_id"]
    pid = b.get("ps_id")
    if not pid or not one("SELECT 1 FROM police_stations WHERE id=? AND active=1", (pid,)):
        raise Err("Select a valid police station")
    sc = scope_ps_ids()
    if sc is not None and int(pid) not in sc:
        raise Err("This police station is not in your division", 403)
    return int(pid)


def ps_letter_code(ps):
    c = (ps.get("code") or "").strip().upper()
    if c:
        return c
    words = [w for w in re.split(r"[^A-Za-z0-9]+", ps["name"]) if w]
    return ("".join(w[0] for w in words)[:6] if len(words) > 1 else (words[0][:4] if words else "PS")).upper()


def next_letter_no(ps_id, when=None):
    """Automatic PS letter number: <PS code>/<year>/<serial>; the serial restarts at 0001 every new year, per police station."""
    ps = one("SELECT * FROM police_stations WHERE id=?", (ps_id,))
    year = (when or datetime.now()).year
    ex("INSERT OR IGNORE INTO letter_counters(ps_id,year,last) VALUES(?,?,0)", (ps_id, year))
    ex("UPDATE letter_counters SET last=last+1 WHERE ps_id=? AND year=?", (ps_id, year))
    n = one("SELECT last FROM letter_counters WHERE ps_id=? AND year=?", (ps_id, year))["last"]
    return "%s/%d/%04d" % (ps_letter_code(ps), year, n)


def next_cyber_letter_no(when=None):
    """Cyber Cell's own automatic letter number for social media notices: <code>/<year>/<serial>, restarting every year (counter id 0)."""
    year = (when or datetime.now()).year
    code = re.sub(r"[^A-Za-z0-9-]", "", settings().get("cyber_letter_code") or "") or "CC"
    ex("INSERT OR IGNORE INTO letter_counters(ps_id,year,last) VALUES(0,?,0)", (year,))
    ex("UPDATE letter_counters SET last=last+1 WHERE ps_id=0 AND year=?", (year,))
    return "%s/%d/%04d" % (code, year, one("SELECT last FROM letter_counters WHERE ps_id=0 AND year=?", (year,))["last"])


@app.post("/api/requests")
@need("admin", "cyber", "ps", "division")
def req_create():
    b = body()
    head, rows = clean_request(b)
    pid = resolve_ps(b)
    head["ps_letter_no"] = next_letter_no(pid)
    when = now_s()
    cur = ex("INSERT INTO requests(crime_no,case_type,sections,io_name,ps_id,ps_letter_no,ps_letter_date,remarks,types,status,created_by,created_at,created_ip,hide_ps) "
             "VALUES(?,?,?,?,?,?,?,?,?, 'PENDING',?,?,?,?)",
             (head["crime_no"], head["case_type"], head["sections"], head["io_name"], pid, head["ps_letter_no"], head["ps_letter_date"], head["remarks"], head["types"],
              g.user["id"], when, client_ip_full(), head["hide_ps"] or 0))
    rid = cur.lastrowid
    insert_rows(rid, rows)
    audit("REQUEST_CREATE", "request", rid, "crime=%s types=%s rows=%d letter=%s" % (head["crime_no"], head["types"], len(rows), head["ps_letter_no"]))
    return jsonify(id=rid, req_no=req_no(rid, when))


def get_req(rid, check=True):
    r = one("SELECT r.*, p.name ps_name, p.district, p.address ps_address, p.phone ps_phone, p.email ps_email, "
            "cu.full_name created_name, cu.username created_user, du.full_name decided_name, du.username decided_user FROM requests r "
            "JOIN police_stations p ON p.id=r.ps_id LEFT JOIN users cu ON cu.id=r.created_by "
            "LEFT JOIN users du ON du.id=r.decided_by WHERE r.id=?", (rid,))
    if not r:
        raise Err("Request not found", 404)
    if check:
        sc = scope_ps_ids()
        if sc is not None and (r["ps_id"] not in sc or r.get("hide_ps")):      # hidden by the Cyber Cell: not visible to PS / division
            raise Err("Request not found", 404)
    r["req_no"] = req_no(r["id"], r["created_at"])
    return r


def stage_for(ids, base=False):
    """Compute human stage per request id. 'Reply sent to PS' (marked by the Cyber Cell) overrides the TSP-reply stages unless base=True."""
    if not ids:
        return {}
    ph = ",".join("?" * len(ids))
    st, fin = {}, {}
    for r in q("SELECT id,status,final_at,final_note FROM requests WHERE id IN (%s)" % ph, ids):
        st[r["id"]] = r["status"]
        if r["final_at"]:
            fin[r["id"]] = (r["final_note"] or "").startswith("Force closed")
    last, psd, eid_ = {}, {}, {}
    for e in q("SELECT id,request_id,tsp_id,kind,status,ps_reply_date FROM email_log e WHERE request_id IN (%s) AND id=(SELECT MAX(id) "
               "FROM email_log WHERE request_id=e.request_id AND tsp_id=e.tsp_id AND kind=e.kind)" % ph, ids):
        last.setdefault(e["request_id"], {})[(e["tsp_id"], e["kind"])] = e["status"]
        psd.setdefault(e["request_id"], {})[(e["tsp_id"], e["kind"])] = bool(e["ps_reply_date"])
        eid_.setdefault(e["request_id"], {})[(e["tsp_id"], e["kind"])] = e["id"]
    rep = {}
    for r in q("SELECT request_id,email_id FROM tsp_replies WHERE request_id IN (%s)" % ph, ids):
        rep.setdefault(r["request_id"], set()).add(r["email_id"])
    out = {}
    for i in ids:
        s_ = st.get(i)
        if s_ == "PENDING":
            out[i] = "Pending approval"
        elif s_ == "REJECTED":
            out[i] = "Rejected"
        else:
            em = last.get(i, {})
            if not em:
                out[i] = "Approved - mail pending"
            elif any(v != "SENT" for v in em.values()):
                out[i] = "Mail failed - resend"
            else:
                done = sum(1 for k_ in em if eid_[i][k_] in rep.get(i, set()))          # every notice (TSP + kind) needs its own reply
                out[i] = "Reply received" if done == len(em) else ("Partly replied" if done else "Awaiting TSP reply")
                n_ps = sum(1 for v in psd.get(i, {}).values() if v)
                if n_ps and not base:                 # the Cyber Cell marks, e-mail by e-mail, that the reply went to the police station
                    out[i] = "Reply sent to PS" if n_ps == len(em) else "Partly sent to PS"
            if i in fin and not base:                 # every reply went to the police station (module) - or the Cyber Cell closed the request by hand
                out[i] = "Force closed" if fin[i] else "Reply sent to PS"
    return out


def req_filters():
    a = request.args
    where, args = ["1=1"], []
    sc = scope_ps_ids()
    if sc is not None:
        cl, ids = ps_in_clause("r.ps_id", sc)
        where.append(cl); args.extend(ids); where.append("COALESCE(r.hide_ps,0)=0")
        if a.get("ps_id") and a["ps_id"].isdigit() and int(a["ps_id"]) in sc:
            where.append("r.ps_id=?"); args.append(int(a["ps_id"]))
    elif a.get("ps_id"):
        where.append("r.ps_id=?"); args.append(int(a["ps_id"]))
    if a.get("status") in ("PENDING", "APPROVED", "REJECTED"):
        where.append("r.status=?"); args.append(a["status"])
    if a.get("from"):
        where.append("date(r.created_at)>=?"); args.append(a["from"])
    if a.get("to"):
        where.append("date(r.created_at)<=?"); args.append(a["to"])
    if a.get("created_by"):
        where.append("r.created_by=?"); args.append(int(a["created_by"]))
    if a.get("q"):
        t = a["q"].strip()
        like = "%" + t.replace("%", "").replace("_", "") + "%"
        digits = re.sub(r"\D", "", t)
        where.append("(r.crime_no LIKE ? OR r.ps_letter_no LIKE ? OR EXISTS(SELECT 1 FROM request_rows x WHERE x.request_id=r.id "
                     "AND (x.value LIKE ? OR x.value=?)) OR ('REQ-'||substr(r.created_at,1,4)||'-'||printf('%05d',r.id)) LIKE ?)")
        args += [like, like, like, normalise_mobile(t) if digits else t, like]
    return " AND ".join(where), args


@app.get("/api/requests")
@need("admin", "cyber", "ps", "division")
def req_list():
    where, args = req_filters()
    limit = min(int(request.args.get("limit", 100)), 500)
    off = int(request.args.get("offset", 0))
    total = one("SELECT COUNT(*) c FROM requests r WHERE " + where, args)["c"]
    rows = q("SELECT r.id,r.crime_no,r.case_type,r.ps_letter_no,r.ps_letter_date,r.status,r.created_at,r.decided_at,r.hide_ps,"
             "p.name ps_name,cu.full_name created_name,(SELECT COUNT(DISTINCT x.value) FROM request_rows x WHERE x.request_id=r.id) n_rows,"
             "(SELECT group_concat(DISTINCT x.rtype) FROM request_rows x WHERE x.request_id=r.id) types "
             "FROM requests r JOIN police_stations p ON p.id=r.ps_id LEFT JOIN users cu ON cu.id=r.created_by "
             "WHERE " + where + " ORDER BY r.id DESC LIMIT ? OFFSET ?", args + [limit, off])
    stg = stage_for([r["id"] for r in rows])
    stage_filter = request.args.get("stage")
    for r in rows:
        r["stage"] = stg[r["id"]]
        r["req_no"] = req_no(r["id"], r["created_at"])
    if stage_filter:
        rows = [r for r in rows if r["stage"] == stage_filter]
    return jsonify(total=total, items=rows)


def rows_of(rid):
    return q("SELECT x.*, t.name tsp_name FROM request_rows x LEFT JOIN tsps t ON t.id=x.tsp_id WHERE x.request_id=? ORDER BY x.id", (rid,))


@app.get("/api/requests/<int:rid>")
@need("admin", "cyber", "ps", "division")
def req_get(rid):
    r = get_req(rid)
    r["rows"] = rows_of(rid)
    r["types_list"] = types_of(r, r["rows"])
    r["input_rows"] = collapse_rows(r["rows"])
    r["emails"] = q("SELECT e.id,e.tsp_id,t.name tsp_name,e.to_addr,e.cc_addr,e.subject,e.status,e.error,e.attempts,e.created_at,e.kind,e.amends,e.note,"
                    "e.archived,e.archive_error,e.sent_at,e.ref,e.ps_reply_date,e.ps_reply_note,e.ps_reply_at,pu.full_name ps_reply_name,u.full_name sent_by_name,(SELECT COUNT(*) FROM email_rows er WHERE er.email_id=e.id) n_rows "
                    "FROM email_log e JOIN tsps t ON t.id=e.tsp_id LEFT JOIN users u ON u.id=e.sent_by LEFT JOIN users pu ON pu.id=e.ps_reply_by "
                    "WHERE e.request_id=? ORDER BY e.id DESC", (rid,))
    r["replies"] = q("SELECT p.*, t.name tsp_name, u.full_name marked_name FROM tsp_replies p JOIN tsps t ON t.id=p.tsp_id "
                     "LEFT JOIN users u ON u.id=p.marked_by WHERE p.request_id=?", (rid,))
    r["history"] = q("SELECT ts,username,ip,action,detail FROM activity_log WHERE entity='request' AND entity_id=? ORDER BY id", (rid,))
    if restricted():  # police stations / divisions see the timeline but not other users' IPs / mail details
        for x in r["replies"]:
            x["mail_from"] = x["mail_subject"] = ""
        for h in r["history"]:
            h["ip"] = ""
            if h["action"].startswith("EMAIL"):
                h["detail"] = ""
        for e in r["emails"]:
            e["to_addr"] = e["cc_addr"] = e["error"] = e["archive_error"] = ""
        r.pop("created_ip", None)
    r["stage"] = stage_for([rid])[rid]
    r["stage_base"] = stage_for([rid], base=True)[rid]
    return jsonify(r)


@app.put("/api/requests/<int:rid>")
@need("admin", "cyber")
def req_update(rid):
    """Cyber Cell / Admin may correct a request until it is approved."""
    r = get_req(rid)
    if r["status"] != "PENDING":
        raise Err("Only pending requests can be edited")
    b = body()
    head, rows = clean_request(b, keep_types=[x for x in (r["types"] or "").split(",") if x])
    pid = resolve_ps(b)
    head["ps_letter_no"] = r["ps_letter_no"] if pid == r["ps_id"] else next_letter_no(pid)     # the number is not editable
    old = "crime=%s letter=%s/%s ps=%s types=%s rows=%d" % (r["crime_no"], r["ps_letter_no"], r["ps_letter_date"], r["ps_id"], r["types"], len(rows_of(rid)))
    ex("UPDATE requests SET crime_no=?,case_type=?,sections=?,io_name=?,ps_id=?,ps_letter_no=?,ps_letter_date=?,remarks=?,types=? WHERE id=?",
       (head["crime_no"], head["case_type"], head["sections"], head["io_name"], pid, head["ps_letter_no"], head["ps_letter_date"], head["remarks"], head["types"], rid))
    if head["hide_ps"] is not None:
        ex("UPDATE requests SET hide_ps=? WHERE id=?", (head["hide_ps"], rid))
    ex("DELETE FROM request_rows WHERE request_id=?", (rid,))
    insert_rows(rid, rows)
    audit("REQUEST_EDIT", "request", rid, "before: %s | after: crime=%s letter=%s/%s ps=%s types=%s rows=%d" %
          (old, head["crime_no"], head["ps_letter_no"], head["ps_letter_date"], pid, head["types"], len(rows)))
    return jsonify(ok=True)


# ---------------------------------------------------------------- template engine (print + mail templates)
PH = re.compile(r"\{\{\s*([a-z0-9_]+)\s*\}\}")
_ALLOWED_TAGS = {"p", "br", "b", "strong", "i", "em", "u", "table", "thead", "tbody", "tr", "th", "td", "div", "span", "h1", "h2", "h3",
                 "h4", "h5", "ul", "ol", "li", "hr", "center", "sub", "sup", "img", "small", "big"}
_VOID = {"br", "hr", "img"}
_DROP_CONTENT = {"script", "style", "iframe", "object", "embed", "svg", "math", "form", "textarea", "title"}
_ALLOWED_ATTRS = {"style", "colspan", "rowspan", "align", "width", "height", "border", "cellpadding", "cellspacing", "valign", "alt", "src"}


class _Sanitizer(HTMLParser):
    """Whitelist HTML sanitizer for admin-editable templates (no scripts, no event handlers, no external images)."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.stack, self.skip = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in _DROP_CONTENT:
            self.skip += 1
            return
        if self.skip or tag not in _ALLOWED_TAGS:
            return
        parts = []
        for k, v in attrs:
            v = v or ""
            if k not in _ALLOWED_ATTRS:
                continue
            if k == "style" and re.search(r"url\s*\(|expression|javascript|@import|behavior|position\s*:\s*fixed", v, re.I):
                continue
            if k == "src" and not re.fullmatch(r"data:image/(png|jpeg|jpg|gif|webp);base64,[A-Za-z0-9+/=]+", v):
                continue
            parts.append(' %s="%s"' % (k, html.escape(v, quote=True)))
        if tag == "img" and not any(p.startswith(" src=") for p in parts):
            return
        self.out.append("<%s%s>" % (tag, "".join(parts)))
        if tag not in _VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID and tag in self.stack:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag in _DROP_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag not in _ALLOWED_TAGS or tag in _VOID or tag not in self.stack:
            return
        while self.stack:
            t = self.stack.pop()
            self.out.append("</%s>" % t)
            if t == tag:
                break

    def handle_data(self, data):
        if not self.skip:
            self.out.append(html.escape(data, quote=False))

    def result(self):
        while self.stack:
            self.out.append("</%s>" % self.stack.pop())
        return "".join(self.out)


def sanitize_html(src):
    p = _Sanitizer()
    p.feed(src or "")
    p.close()
    return p.result()


def get_template(key):
    d = TPL_DEFAULTS[key]
    r = one("SELECT subject, body FROM templates WHERE key=?", (key,))
    return {"subject": r["subject"] if r else d["subject"], "body": r["body"] if r else d["body"], "custom": bool(r)}


def render(body_tpl, ctx, mark=False):
    """mark=True (template preview editor only): every placeholder value is wrapped in a non-editable element carrying
    data-ph=<key>, so the edited preview can be converted back into a template."""
    def rep(m):
        k = m.group(1)
        v = ctx.get(k, "")
        v = "" if v is None else str(v)
        out = v if k in HTML_KEYS else html.escape(v)
        if mark:
            tag = "div" if k in HTML_KEYS else "span"
            return '<%s class="ph" data-ph="%s" contenteditable="false" title="{{%s}}">%s</%s>' % (tag, k, k, out or "&nbsp;", tag)
        return out
    return PH.sub(rep, body_tpl)


def render_plain(tpl, ctx):
    return re.sub(r"[\r\n]+", " ", PH.sub(lambda m: "" if ctx.get(m.group(1)) is None else str(ctx.get(m.group(1), "")), tpl)).strip()


def to_text(h):
    h = re.sub(r"(?is)<(script|style).*?</\1>", "", h)
    h = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|h[1-6]|li|table)>", "\n", h)
    h = re.sub(r"(?i)</t[dh]>", " | ", h)
    h = re.sub(r"<[^>]+>", "", h)
    h = re.sub(r"[ \t]+\n", "\n", html.unescape(h))
    return re.sub(r"\n{3,}", "\n\n", h).strip() + "\n"


TBL = "border-collapse:collapse;width:100%"
CELL = "border:1px solid #000;padding:3px 6px;font-size:12px;vertical-align:top;text-align:left"
HEAD = CELL + ";background:#eee"


def _tbl(heads, rows):
    E = html.escape
    return ('<table style="%s"><tr>%s</tr>%s</table>' % (
        TBL, "".join('<th style="%s">%s</th>' % (HEAD, E(h)) for h in heads),
        "".join("<tr>" + "".join('<td style="%s">%s</td>' % (CELL, E(str(c))) for c in r) + "</tr>" for r in rows)))


def fmt_d(v):
    try:
        return datetime.strptime(v[:10], "%Y-%m-%d").strftime("%d-%m-%Y") if v else ""
    except ValueError:
        return v or ""


def fmt_dt(v):
    return (fmt_d(v) + " " + v[11:19]) if v else ""


def period_txt(d, t):
    return (fmt_d(d) + (" " + t if t else "")) if d else "-"


def label_of(rt):
    return RTYPES[rt]["label"]


def _pk(x):
    return (x.get("from_date") or "", x.get("from_time") or "", x.get("to_date") or "", x.get("to_time") or "")


def uniform_period(items):
    """The single common period of all items that have one, else None (duration is then shown per row)."""
    ks = {_pk(x) for x in items if x.get("from_date")}
    return next(iter(ks)) if len(ks) == 1 else None


def fmt_period(k):
    return "%s to %s" % (period_txt(k[0], k[1]), period_txt(k[2], k[3]))


def period_ctx(items):
    """Placeholders: period (text), period_phrase (sentence part), period_row (mail details row), period_line (letter paragraph).
    The duration is mentioned once with the case / letter details instead of on every row."""
    ks = {_pk(x) for x in items if x.get("from_date")}
    if not ks:
        return {"period": "", "period_phrase": "", "period_row": "", "period_line": ""}
    txt = fmt_period(next(iter(ks))) if len(ks) == 1 else "as stated against each number / ID in the table"
    E = html.escape
    return {"period": txt, "period_phrase": (" for the period from " + E(txt).replace(" to ", " to ", 1)) if len(ks) == 1 else " for the period stated against each number / ID",
            "period_row": '<tr><td style="padding:2px 14px 2px 0;color:#555">Period / duration</td><td><b>%s</b></td></tr>' % E(txt),
            "period_line": '<p>Period / duration: <b>%s</b></p>' % E(txt)}


def letter_rows_html(rows):
    ent = collapse_rows(rows)
    per = any(e["from_date"] for e in ent)   # every number / ID that has a duration shows it in its own row (SDR / CAF only: "-")
    heads = ["S.No", "Mobile / IMEI / IP / Cell ID", "Request type"] + (["Period from", "Period to"] if per else []) + ["Remarks"]
    return _tbl(heads, [[i, e["value"], ", ".join(label_of(t) for t in e["types"])] +
                        ([period_txt(e["from_date"], e["from_time"]) or "-", period_txt(e["to_date"], e["to_time"]) or "-"] if per else []) + [e["remarks"]]
                        for i, e in enumerate(ent, 1)])


KIND_HEAD = {"mobile": "Mobile number", "imei": "IMEI", "imsi": "IMSI", "ip": "IP address", "cellid": "Cell ID"}


IPDR_TYPES = ("IPDR",)      # only the IP-based IPDR (not Mobile IPDR / IMEI IPDR)


def jio_ipdr(tsp_name, rtype):
    return "jio" in (tsp_name or "").lower() and rtype in IPDR_TYPES


def compact_d(v):
    return re.sub(r"\D", "", (v or "")[:10])


def compact_t(v):
    t = re.sub(r"\D", "", v or "")
    return (t + "000000")[:6] if t else ""


def email_rows_html(rows, tsp_name):
    """Notice table: every number / ID that has a duration gets Date from / Time from / Date to / Time to columns (SDR / CAF have none)."""
    parts = []
    for fam in ("date", "datetime", "cellid", "none"):
        fr = [r for r in rows if (("cellid" if r["rtype"] == "CELLID" else RTYPES[r["rtype"]]["dates"]) == fam)]
        if not fr:
            continue
        title = ", ".join(label_of(t) for t in RTYPE_ORDER if any(r["rtype"] == t for r in fr)) + " details"
        idh = " / ".join(dict.fromkeys(KIND_HEAD[KIND_OF[r["rtype"]]] for r in fr))
        if fam == "none":
            heads = ["S.No", "Type", idh, "Circle", "TSP", "Remarks"]
            data = [[i, label_of(r["rtype"]), r["value"], r["circle"], tsp_name, r["remarks"]] for i, r in enumerate(fr, 1)]
        elif fam == "cellid":      # Cell ID: one 'from' and one 'to' column, each "dd-mm-yyyy hh:mm:ss"
            heads = ["S.No", "Type", idh, "Date & time from", "Date & time to", "Circle", "TSP", "Remarks"]
            data = [[i, label_of(r["rtype"]), r["value"], ((fmt_d(r.get("from_date")) + " " + (r.get("from_time") or "")).strip()),
                     ((fmt_d(r.get("to_date")) + " " + (r.get("to_time") or "")).strip()), r["circle"], tsp_name, r["remarks"]] for i, r in enumerate(fr, 1)]
        elif fam == "date":        # date-only types (Mobile CDR / IMEI CDR): no time columns
            heads = ["S.No", "Type", idh, "Date from", "Date to", "Circle", "TSP", "Remarks"]
            data = [[i, label_of(r["rtype"]), r["value"], fmt_d(r.get("from_date")), fmt_d(r.get("to_date")), r["circle"], tsp_name, r["remarks"]]
                    for i, r in enumerate(fr, 1)]
        else:
            heads = ["S.No", "Type", idh, "Date from", "Time from", "Date to", "Time to", "Circle", "TSP", "Remarks"]
            data = []
            for i, r in enumerate(fr, 1):
                if jio_ipdr(tsp_name, r["rtype"]):      # Jio IPDR: yyyymmdd / hhmmss, no separators
                    c = [compact_d(r.get("from_date")), compact_t(r.get("from_time")), compact_d(r.get("to_date")), compact_t(r.get("to_time"))]
                else:
                    c = [fmt_d(r.get("from_date")), r.get("from_time") or "", fmt_d(r.get("to_date")), r.get("to_time") or ""]
                data.append([i, label_of(r["rtype"]), r["value"], *c, r["circle"], tsp_name, r["remarks"]])
        parts.append('<p style="margin:12px 0 4px"><b>%s</b></p>%s' % (html.escape(title), _tbl(heads, data)))
    return "".join(parts)


def requisition_ctx(req, rows):
    st = settings()
    tsps = [t["name"] for t in q("SELECT name FROM tsps WHERE active=1 ORDER BY name")]
    types = types_of(req, rows)
    return {"office_name": st["office_name"], "district": req.get("district") or st["district_name"], "ps_name": req["ps_name"],
            "ps_address": req.get("ps_address") or "", "ps_phone": ("Ph: " + req["ps_phone"]) if req.get("ps_phone") else "",
            "ps_email": req.get("ps_email") or "", "letter_no": req["ps_letter_no"], "letter_date": fmt_d(req["ps_letter_date"]),
            "crime_no": req["crime_no"], "case_type": req["case_type"], "sections": sec_txt(req), "io_name": req.get("io_name") or "", "req_no": req["req_no"],
            "types_text": ", ".join(label_of(t) for t in types), "tsp_names": "/".join(tsps) or "Telecom Service Provider(s)",
            "sp_designation": st["sp_designation"], "rows_table": letter_rows_html(rows), "remarks": req["remarks"] or "-",
            "submitted_by": req.get("created_name") or "", "submitted_ip": req.get("created_ip") or "",
            "submitted_at": fmt_dt(req["created_at"]), "n_rows": len(collapse_rows(rows)), **period_ctx(rows)}


@app.get("/api/requests/<int:rid>/requisition")
@need("admin", "cyber", "ps", "division")
def requisition(rid):
    req = get_req(rid)
    rows = rows_of(rid)
    audit("REQUISITION_VIEW", "request", rid, "letter generated / printed")
    return jsonify(html=with_logo(render(get_template("requisition")["body"], requisition_ctx(req, rows))), req_no=req["req_no"])


def certificate_ctx(req, recs, user_name, st, when=None):
    """recs: one dict per number / ID: tsp, tsp_email, rtype, value, period, sent (yyyy-mm-dd), recv (yyyy-mm-dd)."""
    dates = lambda k: ", ".join(sorted({fmt_d(x[k]) for x in recs if x.get(k)}, key=lambda d: d[6:] + d[3:5] + d[:2])) or "-"
    tsps = list(dict.fromkeys(x["tsp"] for x in recs))
    mails = list(dict.fromkeys("%s (%s)" % (x["tsp"], x["tsp_email"]) if x.get("tsp_email") else x["tsp"] for x in recs))
    types = list(dict.fromkeys(label_of(x["rtype"]) for x in recs))
    table = _tbl(["S.No", "TSP", "Record", "Number / ID", "Period", "Notice sent on", "Reply received on", "Mode of supply"],
                 [[i, x["tsp"], label_of(x["rtype"]), x["value"], x.get("period") or "-", fmt_d(x.get("sent")), fmt_d(x.get("recv")), "E-mail"]
                  for i, x in enumerate(recs, 1)])
    return {"office_name": st["office_name"], "district": req.get("district") or st["district_name"], "ps_name": req["ps_name"],
            "ps_address": req.get("ps_address") or "", "ps_phone": req.get("ps_phone") or "", "ps_email": req.get("ps_email") or "",
            "letter_no": req["ps_letter_no"], "letter_date": fmt_d(req["ps_letter_date"]), "crime_no": req["crime_no"], "case_type": req["case_type"], "sections": sec_txt(req), "io_name": req.get("io_name") or "",
            "req_no": req["req_no"], "types_text": ", ".join(types), "tsp_names": ", ".join(tsps), "tsp_emails": "; ".join(mails),
            "supply_mode": "E-mail", "notice_dates": dates("sent"), "reply_dates": dates("recv"), "records_table": table, "n_rows": len(recs),
            "generated_by": user_name, "generated_at": (when or datetime.now()).strftime("%d-%m-%Y %H:%M:%S"),
            "sp_designation": st["sp_designation"], "remarks": req.get("remarks") or "-"}


@app.get("/api/requests/<int:rid>/certificate")
@need("admin", "cyber", "ps", "division")
def certificate(rid):
    """Section 63(4)(c) BSA certificate - available once every TSP's reply to the request is marked received."""
    req = get_req(rid)
    if stage_for([rid], base=True)[rid] != "Reply received":
        raise Err("The certificate can be generated only after the complete reply of every TSP is marked as received.", 409)
    recs = []
    for x in q("SELECT x.*, e.id e_id, e.tsp_id e_tsp, t.name tsp_name, t.email tsp_email, e.sent_at FROM request_rows x "
               "JOIN email_log e ON e.id=(SELECT MAX(e2.id) FROM email_rows er2 JOIN email_log e2 ON e2.id=er2.email_id "
               "WHERE er2.row_id=x.id AND e2.status='SENT') JOIN tsps t ON t.id=e.tsp_id WHERE x.request_id=? ORDER BY x.id", (rid,)):
        rp = one("SELECT received_date FROM tsp_replies WHERE email_id=?", (x["e_id"],))
        has = RTYPES[x["rtype"]]["dates"] != "none" and x["from_date"]
        recs.append({"tsp": x["tsp_name"], "tsp_email": (x["tsp_email"] or "").split(";")[0].split(",")[0].strip(), "rtype": x["rtype"],
                     "value": x["value"], "period": fmt_period(_pk(x)) if has else "", "sent": (x["sent_at"] or "")[:10],
                     "recv": rp["received_date"] if rp else ""})
    if not recs:
        # older mails may have no row links: fall back to the TSPs that were actually sent a notice for this request
        sent = q("SELECT MAX(e.id) e_id, e.tsp_id e_tsp, t.name tsp_name, t.email tsp_email, MAX(e.sent_at) sent_at FROM email_log e JOIN tsps t ON t.id=e.tsp_id "
                 "WHERE e.request_id=? AND e.status='SENT' GROUP BY e.tsp_id ORDER BY e.tsp_id", (rid,))
        for x in q("SELECT * FROM request_rows WHERE request_id=? ORDER BY id", (rid,)):
            for e in sent:
                if x["tsp_id"] and x["tsp_id"] != e["e_tsp"]:
                    continue
                rp = one("SELECT received_date FROM tsp_replies WHERE email_id=?", (e["e_id"],))
                has = RTYPES[x["rtype"]]["dates"] != "none" and x["from_date"]
                recs.append({"tsp": e["tsp_name"], "tsp_email": (e["tsp_email"] or "").split(";")[0].split(",")[0].strip(), "rtype": x["rtype"],
                             "value": x["value"], "period": fmt_period(_pk(x)) if has else "", "sent": (e["sent_at"] or "")[:10],
                             "recv": rp["received_date"] if rp else ""})
    if not recs:
        raise Err("No sent e-mail is recorded for this request.", 409)
    audit("CERTIFICATE_63_VIEW", "request", rid, "BSA 63(4)(c) certificate generated / printed")
    ctx = certificate_ctx(req, recs, g.user["full_name"], settings())
    return jsonify(html=with_logo(render(get_template("cert63")["body"], ctx)), req_no=req["req_no"])


# ---- sample data for template preview
# ---------------------------------------------------------------- social media platforms: Section 94 BNSS notices
SM_KINDS = OrderedDict([("URL", "Profile URL"), ("USERNAME", "User Name"), ("EMAIL", "Email ID"), ("MOBILE", "Mobile Number"), ("IMEI", "IMEI"),
                        ("DEVICE", "Android / Device ID"), ("OTHER", "Other")])


def sm_no(sid, created_at):
    return "SMN-%s-%05d" % ((created_at or "0000")[:4], sid)


@app.get("/api/sm/platforms")
@need("admin", "cyber")
def sm_platform_choices():
    return jsonify(q("SELECT id,name,address FROM sm_platforms WHERE active=1 ORDER BY name"))


@app.get("/api/sm-platforms")
@need("admin", "cyber")
def sm_platforms_list():
    return jsonify(q("SELECT p.*, (SELECT COUNT(*) FROM sm_requests r WHERE r.platform_id=p.id) used FROM sm_platforms p ORDER BY p.name"))


def _sm_platform_fields(b, pid=None):
    name, addr = s(b.get("name")), s(b.get("address"))
    if not name:
        raise Err("Social media platform name is required")
    if not addr:
        raise Err("Address is required")
    em = s(b.get("email"))
    if em and not EMAIL_RE.match(em):
        raise Err("Invalid email address")
    if one("SELECT 1 FROM sm_platforms WHERE lower(name)=lower(?) AND id<>?", (name, pid or 0)):
        raise Err("A platform with this name already exists")
    return name[:120], addr[:600], em[:200]


@app.post("/api/sm-platforms")
@need("admin")
def sm_platform_create():
    b = body()
    name, addr, em = _sm_platform_fields(b)
    cur = ex("INSERT INTO sm_platforms(name,address,email,active) VALUES(?,?,?,1)", (name, addr, em))
    audit("SMPLATFORM_CREATE", "sm_platform", cur.lastrowid, name)
    return jsonify(id=cur.lastrowid)


@app.put("/api/sm-platforms/<int:pid>")
@need("admin")
def sm_platform_update(pid):
    if not one("SELECT 1 FROM sm_platforms WHERE id=?", (pid,)):
        raise Err("Platform not found", 404)
    b = body()
    name, addr, em = _sm_platform_fields(b, pid)
    ex("UPDATE sm_platforms SET name=?, address=?, email=?, active=? WHERE id=?", (name, addr, em, 1 if b.get("active", True) else 0, pid))
    audit("SMPLATFORM_UPDATE", "sm_platform", pid, "%s active=%s" % (name, b.get("active", True)))
    return jsonify(ok=True)


@app.delete("/api/sm-platforms/<int:pid>")
@need("admin")
def sm_platform_delete(pid):
    p = one("SELECT * FROM sm_platforms WHERE id=?", (pid,))
    if not p:
        raise Err("Platform not found", 404)
    n = one("SELECT COUNT(*) c FROM sm_requests WHERE platform_id=?", (pid,))["c"]
    if n:
        raise Err("Cannot delete: this platform is used in %d notice(s). Mark it Inactive instead (history is kept)." % n)
    ex("DELETE FROM sm_platforms WHERE id=?", (pid,))
    audit("SMPLATFORM_DELETE", "sm_platform", pid, p["name"])
    return jsonify(ok=True)


def mobile_91(d):
    """Every mobile number is stored with the +91 country code."""
    if d.startswith("+"):
        return d
    if len(d) == 10:
        return "+91" + d
    if len(d) == 12 and d.startswith("91"):
        return "+" + d
    if len(d) == 11 and d.startswith("0"):
        return "+91" + d[1:]
    return "+91" + d


def clean_identifier(kind, v):
    v = s(v)
    if kind == "EMAIL":
        v = v.lower()
        if not EMAIL_RE.match(v):
            raise Err("Invalid Email ID: " + v[:60])
    elif kind == "MOBILE":
        d = re.sub(r"[\s\-().]", "", v)
        if not re.fullmatch(r"\+?\d{7,15}", d):
            raise Err("Invalid mobile number: " + v[:60])
        v = mobile_91(d)
    elif kind == "IMEI":
        d = re.sub(r"[\s\-]", "", v)
        if not re.fullmatch(r"\d{14,17}", d):
            raise Err("Invalid IMEI (14-17 digits): " + v[:60])
        v = d
    elif kind == "URL":
        if " " in v or "." not in v:
            raise Err("Invalid profile URL: " + v[:80])
    return v[:500]


def clean_sm(b):
    pid = int(b.get("platform_id") or 0)
    pf = one("SELECT * FROM sm_platforms WHERE id=?", (pid,))
    if not pf or not pf["active"]:
        raise Err("Select a social media platform")
    case_type = s(b.get("case_type")) or "FIR"
    if case_type not in ("FIR", "Complaint", "Other", "MARG"):
        raise Err("Invalid case type")
    crime = s(b.get("crime_no"))
    if not crime:
        raise Err("FIR / Complaint number is required")
    io = s(b.get("io_name"))
    if not io:
        raise Err("Investigating Officer name is required")
    brief = s(b.get("brief"))
    if not brief:
        raise Err("Brief description of the request is required")
    letter_date = no_future(parse_date(s(b.get("ps_letter_date")), "Letter date"), "Letter date")
    pf_, pt_ = s(b.get("period_from")), s(b.get("period_to"))
    if bool(pf_) != bool(pt_):
        raise Err("Enter both the From and To date of the period of information sought")
    if pf_:
        pf_, pt_ = no_future(parse_date(pf_, "Period from"), "Period from"), no_future(parse_date(pt_, "Period to"), "Period to")
        if pf_ > pt_:
            raise Err("Period 'from' date is after the 'to' date")
    ids, seen = [], set()
    for it in (b.get("identifiers") or []):
        k = s(it.get("kind")).upper()
        if k not in SM_KINDS:
            raise Err("Invalid identifier type")
        if not s(it.get("value")):
            continue
        v = clean_identifier(k, it.get("value"))
        if (k, v.lower()) in seen:
            continue
        seen.add((k, v.lower()))
        ids.append((k, v))
    if not ids:
        raise Err("Add at least one identifier (profile URL / user name / e-mail / mobile / IMEI / device ID)")
    if len(ids) > 2000:
        raise Err("Too many identifiers (maximum 2000 per notice)")
    return {"platform_id": pid, "case_type": case_type, "crime_no": crime[:80], "sections": s(b.get("sections"))[:200] if case_type == "FIR" else "",
            "io_name": io[:120], "ps_letter_date": letter_date, "remarks": s(b.get("remarks"))[:500], "period_from": pf_, "period_to": pt_,
            "brief": brief[:4000], "platform_ref": s(b.get("platform_ref"))[:120]}, ids


@app.post("/api/sm")
@need("admin", "cyber")
def sm_create():
    b = body()
    head, ids = clean_sm(b)
    pid = resolve_ps(b)
    letter = next_cyber_letter_no()
    when = now_s()
    cur = ex("INSERT INTO sm_requests(platform_id,case_type,crime_no,sections,io_name,ps_id,ps_letter_no,ps_letter_date,remarks,period_from,period_to,brief,platform_ref,"
             "created_by,created_at,created_ip) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
             (head["platform_id"], head["case_type"], head["crime_no"], head["sections"], head["io_name"], pid, letter, head["ps_letter_date"],
              head["remarks"], head["period_from"], head["period_to"], head["brief"], head["platform_ref"], g.user["id"], when, client_ip_full()))
    sid = cur.lastrowid
    for k, v in ids:
        ex("INSERT INTO sm_identifiers(sm_id,kind,value) VALUES(?,?,?)", (sid, k, v))
    audit("SM_CREATE", "sm", sid, "platform=%s crime=%s identifiers=%d letter=%s" % (head["platform_id"], head["crime_no"], len(ids), letter))
    return jsonify(id=sid, sm_no=sm_no(sid, when))


def get_sm(sid):
    r = one("SELECT r.*, f.name platform_name, f.address platform_address, f.email platform_email, p.name ps_name, p.district, p.address ps_address, "
            "p.phone ps_phone, p.email ps_email, cu.full_name created_name FROM sm_requests r JOIN sm_platforms f ON f.id=r.platform_id "
            "JOIN police_stations p ON p.id=r.ps_id LEFT JOIN users cu ON cu.id=r.created_by WHERE r.id=?", (sid,))
    if not r:
        raise Err("Notice not found", 404)
    sc = scope_ps_ids()
    if sc is not None and r["ps_id"] not in sc:
        raise Err("Notice not found", 404)
    r["sm_no"] = sm_no(r["id"], r["created_at"])
    r["locked"] = r["edit_locked"]
    return r


@app.get("/api/sm")
@need("admin", "cyber")
def sm_list():
    sc = scope_ps_ids()
    where, args = ["1=1"], []
    if sc is not None:
        c, a = ps_in_clause("r.ps_id", sc)
        where.append(c); args += a
    t = s(request.args.get("q"))
    if t:
        like = "%" + t.replace("%", "").replace("_", "") + "%"
        where.append("(r.crime_no LIKE ? OR f.name LIKE ? OR r.ps_letter_no LIKE ? OR r.io_name LIKE ? OR r.platform_ref LIKE ? OR EXISTS(SELECT 1 FROM sm_identifiers i WHERE i.sm_id=r.id AND i.value LIKE ?))")
        args += [like] * 6
    rows = q("SELECT r.id,r.crime_no,r.case_type,r.ps_letter_no,r.ps_letter_date,r.created_at,r.io_name,r.platform_ref,f.name platform_name,p.name ps_name,"
             "(SELECT COUNT(*) FROM sm_identifiers i WHERE i.sm_id=r.id) n_ids FROM sm_requests r JOIN sm_platforms f ON f.id=r.platform_id "
             "JOIN police_stations p ON p.id=r.ps_id WHERE " + " AND ".join(where) + " ORDER BY r.id DESC LIMIT 500", args)
    for r in rows:
        r["sm_no"] = sm_no(r["id"], r["created_at"])
    return jsonify(items=rows)


@app.get("/api/sm/<int:sid>")
@need("admin", "cyber")
def sm_get(sid):
    r = get_sm(sid)
    r["identifiers"] = q("SELECT kind,value FROM sm_identifiers WHERE sm_id=? ORDER BY id", (sid,))
    if g.user["role"] not in ("admin", "cyber"):
        r.pop("created_ip", None)
    return jsonify(r)


@app.put("/api/sm/<int:sid>")
@need("admin", "cyber")
def sm_update(sid):
    r = get_sm(sid)
    if r["edit_locked"]:
        raise Err("This notice is locked because the platform reference number has been saved, so it cannot be edited. Use 'Submit as new' to issue a corrected notice (an administrator can unlock it if a correction is unavoidable).", 409)
    b = body()
    head, ids = clean_sm(b)
    pid = resolve_ps(b)
    letter = r["ps_letter_no"]
    if "platform_ref" not in b:
        head["platform_ref"] = r.get("platform_ref") or ""
    ex("UPDATE sm_requests SET platform_id=?,case_type=?,crime_no=?,sections=?,io_name=?,ps_id=?,ps_letter_no=?,ps_letter_date=?,remarks=?,"
       "period_from=?,period_to=?,brief=?,platform_ref=? WHERE id=?",
       (head["platform_id"], head["case_type"], head["crime_no"], head["sections"], head["io_name"], pid, letter, head["ps_letter_date"],
        head["remarks"], head["period_from"], head["period_to"], head["brief"], head["platform_ref"], sid))
    ex("DELETE FROM sm_identifiers WHERE sm_id=?", (sid,))
    for k, v in ids:
        ex("INSERT INTO sm_identifiers(sm_id,kind,value) VALUES(?,?,?)", (sid, k, v))
    audit("SM_UPDATE", "sm", sid, "crime=%s identifiers=%d" % (head["crime_no"], len(ids)))
    return jsonify(ok=True)


def sm_identifiers_html(ids):
    """Identifiers table; with many identifiers they continue in the next column block (S.No | Type | Identifier) instead of a very long table."""
    n = len(ids)
    groups = 1 if n <= 12 else (2 if n <= 40 else 3)
    per = -(-n // groups) if n else 0
    cells = [(i + 1, SM_KINDS.get(x["kind"], x["kind"]), x["value"]) for i, x in enumerate(ids)]
    head = "".join('<th style="width:34px">S.No</th><th style="width:78px">Type</th><th>Identifier</th>' for _ in range(groups))
    body_ = []
    for r in range(per):
        tds = []
        for gi in range(groups):
            i = gi * per + r
            c = cells[i] if i < n else ("", "", "")
            tds.append("<td>%s</td><td>%s</td><td style=\"word-break:break-all\">%s</td>" % tuple(html.escape(str(v)) for v in c))
        body_.append("<tr>" + "".join(tds) + "</tr>")
    return '<table style="width:100%%;border-collapse:collapse;font-size:12px"><tr>%s</tr>%s</table>' % (head, "".join(body_))


def sm_ctx(r, ids, st, signer="sp"):
    kinds = list(dict.fromkeys(SM_KINDS.get(x["kind"], x["kind"]) for x in ids))
    per = ("%s to %s" % (fmt_d(r["period_from"]), fmt_d(r["period_to"]))) if r.get("period_from") else "As specified in the request"
    return {"office_name": st["office_name"], "district": r.get("district") or st["district_name"], "ps_name": r["ps_name"],
            "ps_address": r.get("ps_address") or "", "ps_phone": ("Ph: " + r["ps_phone"]) if r.get("ps_phone") else "", "ps_email": r.get("ps_email") or "",
            "letter_no": r["ps_letter_no"], "letter_date": fmt_d(r["ps_letter_date"]), "crime_no": r["crime_no"], "case_type": r["case_type"],
            "sections": sec_txt(r), "io_name": r.get("io_name") or "", "sm_no": r["sm_no"],
            "platform_name": r["platform_name"], "platform_address": html.escape(r.get("platform_address") or "").replace("\n", "<br>"),
            "period": per, "brief": html.escape(r.get("brief") or "").replace("\n", "<br>"),
            "period_from": fmt_d(r["period_from"]) if r.get("period_from") else "the date of creation of the account",
            "period_to": fmt_d(r["period_to"]) if r.get("period_to") else "the date of this notice", "identifier_types": ", ".join(kinds),
            "identifiers_table": sm_identifiers_html(ids), "n_identifiers": len(ids), "remarks": r.get("remarks") or "-",
            "sp_designation": st["sp_designation"], "issuer": st["sp_designation"] if signer != "cyber" else (st.get("cyber_designation") or "Incharge, Cyber Cell"),
            "submitted_by": r.get("created_name") or "", "submitted_ip": r.get("created_ip") or "",
            "submitted_at": fmt_dt(r["created_at"])}


@app.get("/api/sm/<int:sid>/notice")
@need("admin", "cyber")
def sm_notice(sid):
    r = get_sm(sid)
    ids = q("SELECT kind,value FROM sm_identifiers WHERE sm_id=? ORDER BY id", (sid,))
    signer = "cyber" if request.args.get("signer") == "cyber" else "sp"
    audit("SM_NOTICE_VIEW", "sm", sid, "notice generated / printed, signed by %s" % ("Incharge Cyber Cell" if signer == "cyber" else "SP"))
    return jsonify(html=with_logo(render(get_template("sm_notice")["body"], sm_ctx(r, ids, settings(), signer))), sm_no=r["sm_no"])


@app.post("/api/sm/<int:sid>/lock")
@need("admin")
def sm_lock(sid):
    get_sm(sid)
    lk = 1 if body().get("locked", True) else 0
    ex("UPDATE sm_requests SET edit_locked=? WHERE id=?", (lk, sid))
    audit("SM_LOCK" if lk else "SM_UNLOCK", "sm", sid, "notice %s" % ("locked" if lk else "unlocked for editing"))
    return jsonify(ok=True)


@app.put("/api/sm/<int:sid>/reference")
@need("admin", "cyber")
def sm_reference(sid):
    get_sm(sid)
    ref = s(body().get("platform_ref"))[:120]
    ex("UPDATE sm_requests SET platform_ref=?, edit_locked=CASE WHEN ?<>'' THEN 1 ELSE edit_locked END WHERE id=?", (ref, ref, sid))
    audit("SM_PLATFORM_REF", "sm", sid, "platform reference number = %s%s" % (ref or "(cleared)", "; notice locked for editing" if ref else ""))
    return jsonify(ok=True)


def sm_notesheet_ctx(day, notices, st, prepared_by):
    plat = OrderedDict()
    for n in notices:
        p = plat.setdefault(n["platform_name"], {"n": 0, "ids": 0})
        p["n"] += 1; p["ids"] += n["n_ids"]
    t1 = _tbl(["S.No", "Social media platform", "Notices", "Identifiers"], [(i + 1, k, v["n"], v["ids"]) for i, (k, v) in enumerate(sorted(plat.items()))] or [("", "No notice issued on this date", "", "")])
    E = html.escape
    heads = ["S.No", "Notice / letter no.", "Platform", "FIR / Complaint", "Police station", "Investigating Officer", "Period sought", "Identifiers"]
    body_ = []
    for i, n in enumerate(notices):
        ids_html = "<br>".join("%s: %s" % (E(SM_KINDS.get(x["kind"], x["kind"])), E(x["value"])) for x in n["identifiers"])
        cells = [E(str(i + 1)), E("%s / %s" % (n["sm_no"], n["ps_letter_no"])), E(n["platform_name"]), E("%s (%s)" % (n["crime_no"], n["case_type"])) + (("<br>u/s " + E(n["sections"])) if n["case_type"] == "FIR" and n.get("sections") else ""),
                 E(n["ps_name"]), E(n["io_name"] or "-"), E(("%s to %s" % (fmt_d(n["period_from"]), fmt_d(n["period_to"]))) if n["period_from"] else "-"),
                 "<b>%d</b><br>%s" % (n["n_ids"], ids_html)]
        body_.append("<tr>" + "".join('<td style="%s">%s</td>' % (CELL, c) for c in cells) + "</tr>")
    if not body_:
        body_.append('<tr><td style="%s" colspan="8">No notice issued on this date</td></tr>' % CELL)
    t2 = '<table style="%s"><tr>%s</tr>%s</table>' % (TBL, "".join('<th style="%s">%s</th>' % (HEAD, E(h)) for h in heads), "".join(body_))
    return {"office_name": st["office_name"], "district": st["district_name"], "date": fmt_d(day), "sp_designation": st["sp_designation"],
            "n_notices": len(notices), "n_platforms": len(plat), "total_identifiers": sum(n["n_ids"] for n in notices),
            "sm_summary_table": t1, "sm_details_table": t2, "prepared_by": prepared_by}


def sm_notesheet_data(day):
    parse_date(day, "Date")
    notices = q("SELECT r.*, f.name platform_name, p.name ps_name, (SELECT COUNT(*) FROM sm_identifiers i WHERE i.sm_id=r.id) n_ids FROM sm_requests r "
                "JOIN sm_platforms f ON f.id=r.platform_id JOIN police_stations p ON p.id=r.ps_id WHERE date(r.created_at)=? ORDER BY r.id", (day,))
    for n in notices:
        n["sm_no"] = sm_no(n["id"], n["created_at"])
        n["identifiers"] = q("SELECT kind,value FROM sm_identifiers WHERE sm_id=? ORDER BY id", (n["id"],))
        n["kinds"] = ", ".join("%s %d" % (SM_KINDS.get(k["kind"], k["kind"]), k["c"]) for k in
                               q("SELECT kind, COUNT(*) c FROM sm_identifiers WHERE sm_id=? GROUP BY kind ORDER BY MIN(id)", (n["id"],)))
    ns = one("SELECT * FROM sm_notesheets WHERE day=?", (day,)) or {"status": "DRAFT", "remark": ""}
    ctx = sm_notesheet_ctx(day, notices, settings(), g.user["full_name"])
    return {"day": day, "html": render(get_template("sm_notesheet")["body"], ctx), "n_notices": len(notices), "status": ns["status"], "remark": ns["remark"]}


@app.get("/api/sm-notesheet")
@need("admin", "cyber")
def sm_notesheet():
    d = s(request.args.get("date")) or today_s()
    out = sm_notesheet_data(d)
    audit("SM_NOTESHEET_VIEW", "sm_notesheet", None, d)
    return jsonify(out)


@app.post("/api/sm-notesheet/status")
@need("admin", "cyber")
def sm_notesheet_status():
    b = body()
    day = parse_date(s(b.get("date")), "Date")
    status = s(b.get("status"))
    if status not in ("DRAFT", "PUT_UP", "APPROVED", "REJECTED"):
        raise Err("Invalid status")
    ex("INSERT INTO sm_notesheets(day,status,remark,updated_by,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(day) DO UPDATE SET "
       "status=excluded.status, remark=excluded.remark, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
       (day, status, s(b.get("remark"))[:300], g.user["id"], now_s()))
    audit("SM_NOTESHEET_STATUS", "sm_notesheet", None, "%s -> %s" % (day, status))
    return jsonify(ok=True)


def _sample():
    rows = [dict(id=1, rtype="CDR", value="9876500001", from_date="2026-10-01", from_time="", to_date="2026-10-31", to_time="", circle="MP", remarks="victim contact"),
            dict(id=2, rtype="SDR", value="9876500001", from_date="", from_time="", to_date="", to_time="", circle="MP", remarks="victim contact"),
            dict(id=3, rtype="IMEI", value="490154203237518", from_date="2026-10-01", from_time="", to_date="2026-10-31", to_time="", circle="", remarks=""),
            dict(id=4, rtype="IMEI", value="490154203237526", from_date="2026-10-01", from_time="", to_date="2026-10-31", to_time="", circle="", remarks="")]
    req = {"id": 1, "req_no": "REQ-2026-00001", "crime_no": "245/2026", "case_type": "FIR", "ps_name": "Sample PS", "district": "Sample District",
           "ps_address": "Sample Road", "ps_phone": "0731-0000000", "ps_email": "ps@example.invalid", "ps_letter_no": "PS/CY/118",
           "ps_letter_date": "2026-11-20", "remarks": "Online fraud", "types": "CDR,SDR", "created_name": "SI Sample",
           "created_ip": "10.0.0.25", "created_at": "2026-11-20 11:05:00"}
    return req, rows


def sample_ctx(key, kind=None):
    st = settings()
    req, rows = _sample()
    if key == "requisition":
        return requisition_ctx(req, rows)
    if key == "notesheet":
        groups = [{"req_no": req["req_no"], "crime_no": req["crime_no"], "case_type": "FIR", "sections": "303(2), 318(4) BNS", "ps_name": req["ps_name"], "ps_letter_no": req["ps_letter_no"],
                   "ps_letter_date": req["ps_letter_date"], "tsps": [{"tsp": "Jio", "rows": rows}, {"tsp": "Airtel", "rows": rows[:2]}]}]
        summ = [{"tsp": "Airtel", "emails": 2, "items": 1}, {"tsp": "Jio", "emails": 3, "items": 3}]
        return notesheet_ctx("2026-11-24", groups, summ, 5, 4, st, "Sample User")
    if key == "sm_notesheet":
        ns_ = [{"id": 1, "sm_no": "SMN-2026-00001", "ps_letter_no": "CC/2026/0001", "platform_name": "Sample Social Media Ltd.", "crime_no": "245/2026", "case_type": "FIR",
                "sections": "318(4) BNS", "ps_name": req["ps_name"], "io_name": "SI Sample Officer", "period_from": "2026-09-01", "period_to": "2026-10-31",
                "n_ids": 5, "kinds": "Profile URL 2, Mobile Number 3",
                "identifiers": [{"kind": "URL", "value": "https://example.invalid/profile/a"}, {"kind": "MOBILE", "value": "+919876500001"}]}]
        return sm_notesheet_ctx("2026-11-24", ns_, st, "Sample User")
    if key == "sm_notice":
        smr = {"id": 1, "sm_no": "SMN-2026-00001", "platform_name": "Sample Social Media Ltd.", "platform_address": "1 Sample Street, Sample City",
               "crime_no": "245/2026", "case_type": "FIR", "sections": "303(2), 318(4) BNS", "io_name": "SI Sample Officer", "ps_name": req["ps_name"],
               "district": req["district"], "ps_address": req["ps_address"], "ps_phone": req["ps_phone"], "ps_email": req["ps_email"],
               "ps_letter_no": "PS/2026/0007", "ps_letter_date": "2026-11-20", "remarks": "Online fraud", "period_from": "2026-09-01",
               "period_to": "2026-10-31", "brief": "The accounts listed below were used to cheat the complainant through an online investment fraud.",
               "created_name": "SI Sample", "created_ip": "10.0.0.25", "created_at": "2026-11-20 11:05:00"}
        ids = [{"kind": "URL", "value": "https://example.invalid/profile/sample.user"}, {"kind": "EMAIL", "value": "sample.user@example.invalid"},
               {"kind": "MOBILE", "value": "9876500001"}, {"kind": "IMEI", "value": "490154203237518"}, {"kind": "DEVICE", "value": "a1b2c3d4e5f60718"}]
        return sm_ctx(smr, ids, st)
    if key == "cert63":
        recs = [{"tsp": "Jio", "tsp_email": "nodal@jio.example", "rtype": "CDR", "value": "9876500001", "period": "01-10-2026 to 31-10-2026", "sent": "2026-11-24", "recv": "2026-11-26"},
                {"tsp": "Airtel", "tsp_email": "nodal@airtel.example", "rtype": "SDR", "value": "9876500002", "period": "", "sent": "2026-11-24", "recv": "2026-11-27"}]
        return certificate_ctx(req, recs, "Sample User", st, datetime(2026, 11, 28, 11, 30, 0))
    nodur = key == "email_nodur"
    rr = [r for r in rows if has_dur(r["rtype"]) != nodur]
    return mail_ctx(req, {"name": "Jio"}, rr, {"full_name": "Insp. Sample", "username": "cyber1"}, st, "10.0.0.20", datetime(2026, 11, 24, 14, 50, 0), None)


# ---------------------------------------------------------------- TSP lookup (history -> API -> numbering series)
LOOKUP_NOTE = ("Operator / circle from the API or numbering series may differ for ported (MNP) numbers. "
               "Results taken from an earlier request are shown as 'previous request'. Please verify.")


# Operator names as the API / numbering series / Excel give them -> the TSP of the master (matched by the TSP's own name, so
# "Reliance Jio Infocomm Limited" -> Jio, "Vodafone Idea Ltd" -> Vi, "BSNL GSM" -> BSNL). Aliases set in the TSP master still apply.
TSP_SYNONYMS = {"jio": ["reliance jio", "jio infocomm"], "airtel": ["bharti airtel", "bharti"], "vi": ["vodafone", "idea", "vodafone idea"],
                "bsnl": ["bharat sanchar"], "mtnl": ["mahanagar"]}


def tsp_match_in(tsps, name):
    n = (name or "").strip().lower()
    if not n:
        return None
    cand = {}
    for t in tsps:
        names = [t["name"].lower()] + [a.strip().lower() for a in re.split(r"[;,]", t["alias"] or "") if a.strip()] + TSP_SYNONYMS.get(t["name"].strip().lower(), [])
        if n in names:
            return t
        if any(len(x) >= 3 and re.search(r"\b%s\b" % re.escape(x), n) for x in names):
            cand[t["id"]] = t
    return next(iter(cand.values())) if len(cand) == 1 else None


def _dig(d, path):
    for k in (path or "").split("."):
        d = d.get(k) if isinstance(d, dict) else None
    return d


def external_lookup(n, st):
    """HTTP call to the configured lookup API (runs in a worker thread: no database access here)."""
    url = st.get("lookup_url", "")
    headers = {"Accept": "application/json"}
    if st.get("lookup_auth_header") and st.get("lookup_auth_value"):
        headers[st["lookup_auth_header"]] = st["lookup_auth_value"]
    try:
        req = urllib.request.Request(url.replace("{number}", n), headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read(200000).decode("utf-8", "replace"))
        op, ci = _dig(data, st.get("lookup_operator_key") or "operator"), _dig(data, st.get("lookup_circle_key") or "circle")
        return ("ok", str(op)[:60], str(ci or "")[:60]) if op else ("none",)
    except Exception as exc:
        return ("err", type(exc).__name__)


def previous_for(n, exclude_rid):
    return one("SELECT x.tsp_id, x.circle, r.id rid, r.created_at, x.rtype FROM request_rows x JOIN requests r ON r.id=x.request_id "
               "WHERE x.value=? AND r.status='APPROVED' AND x.tsp_id IS NOT NULL AND x.tsp_all=0 AND r.id<>? "
               "AND EXISTS(SELECT 1 FROM tsps t WHERE t.id=x.tsp_id AND t.active=1) "
               "ORDER BY (x.rtype='CDR') DESC, r.id DESC LIMIT 1", (n, exclude_rid or 0))


def lookup_many(numbers, use_history=False, exclude_rid=None, use_external=True):
    """number -> {operator, circle, tsp_id, tsp_name, source, ref, note}. Priority: earlier request, lookup API, numbering series."""
    st = settings()
    tsps = q("SELECT * FROM tsps WHERE active=1")
    out, todo = OrderedDict(), []
    for raw in numbers:
        n = normalise_mobile(str(raw))
        if n in out:
            continue
        res = {"number": n, "operator": None, "circle": None, "tsp_id": None, "tsp_name": None, "source": None, "ref": None, "note": ""}
        out[n] = res
        if not re.fullmatch(r"[6-9]\d{9}", n):
            res["error"] = "invalid mobile number"
            continue
        if use_history:
            p = previous_for(n, exclude_rid)
            if p:
                t = next(t for t in tsps if t["id"] == p["tsp_id"])
                res.update(operator=t["name"], circle=p["circle"] or None, tsp_id=t["id"], tsp_name=t["name"], source="previous-request",
                           ref="%s (%s)" % (req_no(p["rid"], p["created_at"]), fmt_d(p["created_at"])))
                continue
        todo.append(n)
    ext = {}
    if use_external and todo and st.get("lookup_url") and "{number}" in st["lookup_url"]:
        with ThreadPoolExecutor(max_workers=12) as pool:
            futs = {n: pool.submit(external_lookup, n, st) for n in todo}
            ext = {n: f.result() for n, f in futs.items()}
    for n in todo:
        res, e = out[n], ext.get(n)
        if e and e[0] == "ok":
            res.update(operator=e[1], circle=e[2] or None, source="api")
        else:
            if e and e[0] == "err":
                res["note"] = "API lookup failed (%s). " % e[1]
            for ln in (7, 6, 5, 4):
                m = one("SELECT operator,circle FROM tsp_series WHERE prefix=?", (n[:ln],))
                if m:
                    res.update(operator=m["operator"], circle=m["circle"] or None, source="numbering-series")
                    break
        if res["operator"]:
            t = tsp_match_in(tsps, res["operator"])
            if t:
                res["tsp_id"], res["tsp_name"], res["operator"] = t["id"], t["name"], t["name"]      # only the TSP name (Jio / Vi / BSNL ...)
            else:
                res["note"] += "Operator not mapped to an active TSP (add an alias in the TSP master)."
        elif not res["note"]:
            res["note"] = "No operator found."
    return out


@app.get("/api/tsp-lookup")
@need("admin", "cyber")
def tsp_lookup_session():
    r = list(lookup_many([request.args.get("number", "")]).values())[0]
    if r.get("error"):
        raise Err("Provide a valid 10-digit mobile number")
    audit("TSP_LOOKUP", "lookup", None, "%s -> %s (%s)" % (r["number"], r["operator"], r["source"]))
    r["note_general"] = LOOKUP_NOTE
    return jsonify(r)


@app.post("/api/tsp-lookup/bulk")
@need("admin", "cyber")
def tsp_lookup_bulk():
    b = body()
    nums = [x for x in (b.get("numbers") or []) if x]
    if not nums:
        raise Err("Provide numbers to look up")
    if len(nums) > 200:
        raise Err("At most 200 numbers per call")
    res = lookup_many(nums, use_history=bool(b.get("use_history")), exclude_rid=b.get("exclude_request"))
    audit("TSP_LOOKUP_BULK", "lookup", None, "n=%d history=%s" % (len(res), bool(b.get("use_history"))))
    return jsonify(results=list(res.values()), note=LOOKUP_NOTE)


@app.get("/api/tsp-names")
@need("admin", "cyber", "ps", "division")
def tsp_names():
    return jsonify(q("SELECT id,name,alias FROM tsps WHERE active=1 ORDER BY name"))


@app.post("/api/settings/test-smtp")
@need("admin")
def test_smtp():
    """Connects, starts TLS and logs in with the saved SMTP settings (no mail is sent)."""
    st = settings()
    if not st.get("smtp_host"):
        raise Err("Enter and save the SMTP host first")
    try:
        srv = _smtp_open(st)
        try:
            authed = bool(st.get("smtp_user") and (os.environ.get("CDR_SMTP_PASSWORD") or st.get("smtp_password")))
        finally:
            try:
                srv.quit()
            except Exception:
                pass
    except Exception as exc:
        raise Err("SMTP test failed: %s: %s" % (type(exc).__name__, exc))
    audit("SMTP_TEST", "settings", None, "ok host=%s auth=%s" % (st["smtp_host"], authed))
    return jsonify(ok=True, host=st["smtp_host"], port=st.get("smtp_port"), security=st.get("smtp_security"), authenticated=authed, sender=st.get("smtp_from") or st.get("smtp_user") or "")


@app.post("/api/settings/test-imap")
@need("admin")
def test_imap():
    st = settings()
    if not st.get("imap_host"):
        raise Err("Enter and save the IMAP host first")
    try:
        M = _imap_open(st)
        try:
            target = imap_folder_name(M, st)
            typ, data = M.list()
            n = len(data or [])
        finally:
            try:
                M.logout()
            except Exception:
                pass
    except Exception as exc:
        raise Err("IMAP test failed: %s: %s" % (type(exc).__name__, exc))
    audit("IMAP_TEST", "settings", None, "ok folder=%s" % target)
    return jsonify(ok=True, folder=target, folders=n)


@app.post("/api/tsp-match")
@need("admin", "cyber")
def tsp_match():
    """Clipboard (Excel) data: [{number, operator, circle}] -> TSP id / circle per number, using TSP names and aliases."""
    items = (body().get("items") or [])[:500]
    tsps = q("SELECT * FROM tsps WHERE active=1")
    out = []
    for it in items:
        n = normalise_mobile(s(it.get("number")))
        t = tsp_match_in(tsps, s(it.get("operator")))
        out.append({"number": n, "operator": s(it.get("operator")), "circle": s(it.get("circle"))[:60],
                    "tsp_id": t["id"] if t else None, "tsp_name": t["name"] if t else None,
                    "error": "" if re.fullmatch(r"[6-9]\d{9}", n) else "invalid mobile number"})
    audit("TSP_CLIPBOARD", "lookup", None, "n=%d matched=%d" % (len(out), sum(1 for o in out if o["tsp_id"])))
    return jsonify(results=out)


def _api_key_ok():
    key = request.headers.get("X-API-Key", "")
    if not key:
        raise Err("API key required (X-API-Key header)", 401)
    k = one("SELECT * FROM api_keys WHERE key_hash=? AND active=1", (hashlib.sha256(key.encode()).hexdigest(),))
    if not k:
        raise Err("Invalid API key", 401)
    ex("UPDATE api_keys SET last_used=? WHERE id=?", (now_s(), k["id"]))
    return "api:" + k["name"]


def _api_result(nums, who):
    # External callers never get case-history based answers (that would reveal which numbers were investigated).
    res = lookup_many(nums, use_history=False)
    audit("API_TSP_LOOKUP", "lookup", None, "%d number(s)" % len(res), username=who)
    out = [{k: v for k, v in r.items() if k not in ("ref",)} for r in res.values()]
    if request.args.get("format") == "csv":
        sio = io.StringIO()
        w = csv.writer(sio)
        w.writerow(["number", "operator", "circle", "tsp", "source", "note"])
        for r in out:
            w.writerow([safe_cell(r["number"]), safe_cell(r.get("operator")), safe_cell(r.get("circle")), safe_cell(r.get("tsp_name")),
                        safe_cell(r.get("source")), safe_cell(r.get("error") or r.get("note"))])
        return Response(sio.getvalue(), mimetype="text/csv")
    return jsonify(results=out)


@app.get("/api/v1/tsp-lookup")
def tsp_lookup_api():
    """Separate API: authenticate with X-API-Key header. ?mobile=9876543210,9123456789 (max 200)."""
    who = _api_key_ok()
    nums = [x for x in re.split(r"[,\s;]+", request.args.get("mobile", "")) if x]
    if not nums:
        raise Err("Query parameter 'mobile' is required (comma-separated, max 200)")
    if len(nums) > 200:
        raise Err("At most 200 numbers per call")
    return _api_result(nums, who)


@app.post("/api/v1/tsp-lookup/bulk")
def tsp_lookup_api_bulk():
    """Bulk lookup: POST {"mobiles": ["98...", ...]} (max 200 per call) with X-API-Key header."""
    who = _api_key_ok()
    nums = [str(x) for x in (body().get("mobiles") or []) if x]
    if not nums:
        raise Err("JSON body must contain 'mobiles': [...]")
    if len(nums) > 200:
        raise Err("At most 200 numbers per call")
    return _api_result(nums, who)


@app.get("/api/api-keys")
@need("admin")
def keys_list():
    return jsonify(q("SELECT id,name,active,created_at,last_used FROM api_keys ORDER BY id DESC"))


@app.post("/api/api-keys")
@need("admin")
def keys_create():
    name = s(body().get("name"))
    if not name:
        raise Err("Key name required")
    key = "tsp_" + secrets.token_urlsafe(32)
    cur = ex("INSERT INTO api_keys(name,key_hash,created_by,created_at) VALUES(?,?,?,?)",
             (name, hashlib.sha256(key.encode()).hexdigest(), g.user["id"], now_s()))
    audit("APIKEY_CREATE", "api_key", cur.lastrowid, name)
    return jsonify(key=key, note="Copy this key now; it cannot be shown again.")


@app.delete("/api/api-keys/<int:kid>")
@need("admin")
def keys_revoke(kid):
    ex("UPDATE api_keys SET active=0 WHERE id=?", (kid,))
    audit("APIKEY_REVOKE", "api_key", kid)
    return jsonify(ok=True)


@app.get("/api/tsp-series")
@need("admin")
def series_list():
    qq = request.args.get("q", "").strip()
    rows = q("SELECT * FROM tsp_series WHERE prefix LIKE ? OR operator LIKE ? OR circle LIKE ? ORDER BY prefix LIMIT 300",
             ("%" + qq + "%",) * 3)
    return jsonify(total=one("SELECT COUNT(*) c FROM tsp_series")["c"], items=rows)


@app.post("/api/tsp-series/import")
@need("admin")
def series_import():
    b = body()
    text, added, bad = b.get("csv") or "", 0, []
    if b.get("replace"):
        ex("DELETE FROM tsp_series")
    for i, row in enumerate(csv.reader(io.StringIO(text)), 1):
        if not row or not "".join(row).strip():
            continue
        pre = re.sub(r"\D", "", row[0])
        if i == 1 and not pre:
            continue
        if not (4 <= len(pre) <= 7) or len(row) < 2 or not row[1].strip():
            bad.append(i)
            continue
        ex("INSERT INTO tsp_series(prefix,operator,circle) VALUES(?,?,?) ON CONFLICT(prefix) DO UPDATE SET "
           "operator=excluded.operator, circle=excluded.circle", (pre, row[1].strip()[:60], (row[2].strip()[:60] if len(row) > 2 else "")))
        added += 1
    audit("SERIES_IMPORT", "tsp_series", None, "added=%d bad=%d replace=%s" % (added, len(bad), bool(b.get("replace"))))
    return jsonify(added=added, bad_lines=bad[:50])


@app.delete("/api/tsp-series/<int:sid>")
@need("admin")
def series_delete(sid):
    ex("DELETE FROM tsp_series WHERE id=?", (sid,))
    audit("SERIES_DELETE", "tsp_series", sid)
    return jsonify(ok=True)


# ---------------------------------------------------------------- approvals
@app.post("/api/approvals/save-tsp")
@need("admin", "cyber")
def approvals_save_tsp():
    """Save the TSP / circle chosen on the approval page (several requests at once) without approving: the choice is kept on the rows of pending requests."""
    b = body()
    active = {t["id"] for t in q("SELECT id FROM tsps WHERE active=1")}
    n = 0
    for upd in b.get("rows") or []:
        x = one("SELECT x.id FROM request_rows x JOIN requests r ON r.id=x.request_id WHERE x.id=? AND r.status='PENDING'", (upd.get("id"),))
        if not x:
            raise Err("A row does not belong to a pending request")
        tv, circle = upd.get("tsp_id"), s(upd.get("circle"))[:60]
        if upd.get("clear"):                                   # Reset ALL TSP: forget the TSP and the circle of this row
            ex("UPDATE request_rows SET tsp_all=0, tsp_id=NULL, circle='' WHERE id=?", (x["id"],))
        elif tv == "ALL":
            ex("UPDATE request_rows SET tsp_all=1, tsp_id=NULL, circle=? WHERE id=?", (circle, x["id"]))
        elif isinstance(tv, int) and tv in active:
            ex("UPDATE request_rows SET tsp_all=0, tsp_id=?, circle=? WHERE id=?", (tv, circle, x["id"]))
        elif tv in (None, ""):
            ex("UPDATE request_rows SET circle=? WHERE id=?", (circle, x["id"]))
        else:
            raise Err("Select an active TSP")
        n += 1
    audit("TSP_SAVED", "request", None, "%d row(s) of pending requests" % n)
    return jsonify(ok=True, saved=n)


@app.get("/api/approvals")
@need("admin", "cyber")
def approvals():
    out = []
    for r in q("SELECT id FROM requests WHERE status='PENDING' ORDER BY id"):
        full = get_req(r["id"])
        rows = rows_of(r["id"])
        nums = list(dict.fromkeys(x["value"] for x in rows if KIND_OF[x["rtype"]] == "mobile"))
        sug = lookup_many(nums, use_history=True, exclude_rid=r["id"], use_external=False) if nums else {}
        for x in rows:
            if KIND_OF[x["rtype"]] == "mobile":
                x["suggest"] = sug.get(x["value"])
        full["rows"], full["types_list"] = rows, types_of(full, rows)
        out.append(full)
    return jsonify(out)


@app.post("/api/requests/<int:rid>/approve")
@need("admin", "cyber")
def req_approve(rid):
    r = get_req(rid)
    if r["status"] != "PENDING":
        raise Err("Request is already %s" % r["status"].lower())
    b = body()
    rows = {x["id"]: x for x in rows_of(rid)}
    active = {t["id"] for t in q("SELECT id FROM tsps WHERE active=1")}
    for upd in b.get("rows") or []:
        rid_ = upd.get("id")
        if rid_ not in rows:
            raise Err("Unknown row in approval data")
        tv = upd.get("tsp_id")
        if tv == "ALL":
            ex("UPDATE request_rows SET tsp_all=1, tsp_id=NULL, circle=? WHERE id=?", (s(upd.get("circle"))[:60], rid_))
        elif isinstance(tv, int) and tv in active:
            ex("UPDATE request_rows SET tsp_all=0, tsp_id=?, circle=? WHERE id=?", (tv, s(upd.get("circle"))[:60], rid_))
        elif tv in (None, ""):
            ex("UPDATE request_rows SET circle=? WHERE id=?", (s(upd.get("circle"))[:60], rid_))
        else:
            raise Err("Select an active TSP for every row")
    missing = [x for x in rows_of(rid) if not x["tsp_id"] and not x["tsp_all"]]
    if missing:
        raise Err("TSP not selected for %d row(s). Choose a TSP (or ALL) for every number before approving." % len(missing))
    if any(x["tsp_all"] for x in rows_of(rid)) and not active:
        raise Err("TSP = ALL needs at least one active TSP")
    ex("UPDATE requests SET status='APPROVED', decided_by=?, decided_at=?, decision_reason=? WHERE id=?",
       (g.user["id"], now_s(), s(b.get("note"))[:300], rid))
    audit("REQUEST_APPROVE", "request", rid, "crime=%s" % r["crime_no"])
    db().commit()
    results = dispatch(rid) if b.get("send_email", True) else []
    return jsonify(ok=True, emails=results)


@app.post("/api/requests/<int:rid>/reject")
@need("admin", "cyber")
def req_reject(rid):
    r = get_req(rid)
    if r["status"] != "PENDING":
        raise Err("Request is already %s" % r["status"].lower())
    reason = s(body().get("reason"))
    if not reason:
        raise Err("Rejection reason is required")
    ex("UPDATE requests SET status='REJECTED', decided_by=?, decided_at=?, decision_reason=? WHERE id=?",
       (g.user["id"], now_s(), reason[:300], rid))
    audit("REQUEST_REJECT", "request", rid, reason[:300])
    return jsonify(ok=True)


@app.post("/api/emails/<int:eid>/ps-reply")
@need("admin", "cyber")
def email_ps_reply(eid):
    """The reply to ONE TSP notice was processed and sent to the police station (by e-mail, outside this system). Allowed only after that TSP's reply is marked received."""
    e = one("SELECT * FROM email_log WHERE id=?", (eid,))
    if not e:
        raise Err("Email not found", 404)
    r = get_req(e["request_id"])
    b = body()
    if r["status"] != "APPROVED" or e["status"] != "SENT":
        raise Err("Only a sent notice of an approved request can be marked as replied to the police station")
    if b.get("undo"):
        ex("UPDATE email_log SET ps_reply_date=NULL, ps_reply_note='', ps_reply_by=NULL, ps_reply_at=NULL WHERE id=?", (eid,))
        ex("UPDATE requests SET final_at=NULL, final_note='' WHERE id=? AND COALESCE(final_note,'') NOT LIKE 'Force closed%'", (e["request_id"],))
        audit("PS_REPLY_UNDO", "request", e["request_id"], "ref=%s" % e["ref"])
        return jsonify(ok=True)
    rp = one("SELECT received_date FROM tsp_replies WHERE email_id=?", (eid,))
    if not rp:
        raise Err("The TSP's reply to this e-mail is not marked as received yet - mark it first")
    d = no_future(parse_date(s(b.get("date")) or today_s(), "Reply date"), "Reply date")
    if rp["received_date"] and d < rp["received_date"]:
        raise Err("The reply to the police station cannot be dated before the TSP's reply (%s)" % fmt_d(rp["received_date"]))
    ex("UPDATE email_log SET ps_reply_date=?, ps_reply_note=?, ps_reply_by=?, ps_reply_at=? WHERE id=?", (d, s(b.get("note"))[:300], g.user["id"], now_s(), eid))
    audit("PS_REPLY_SENT", "request", e["request_id"], "ref=%s reply sent to PS on %s%s" % (e["ref"], d, (" - " + s(b.get("note"))[:200]) if s(b.get("note")) else ""))
    return jsonify(ok=True)


@app.post("/api/requests/<int:rid>/force-close")
@need("admin", "cyber")
def req_force_close(rid):
    """The Cyber Cell closes an approved request by hand - the way to finish a request that is hidden from the police station / division (it gets no
    auto reply) or one that will never be answered. undo=true re-opens a force-closed request."""
    r = get_req(rid)
    b = body()
    if r["status"] != "APPROVED":
        raise Err("Only an approved request can be closed")
    if b.get("undo"):
        if not r["final_at"] or not (r["final_note"] or "").startswith("Force closed"):
            raise Err("This request was not force closed")
        ex("UPDATE requests SET final_at=NULL, final_note='' WHERE id=?", (rid,))
        audit("REQUEST_REOPEN", "request", rid, "force close withdrawn")
        return jsonify(ok=True)
    if r["final_at"]:
        raise Err("The request is already completed")
    why = s(b.get("reason"))
    if len(why) < 3:
        raise Err("Please give the reason for closing the request")
    ex("UPDATE requests SET final_at=?, final_note=? WHERE id=?", (now_s(), ("Force closed by %s: %s" % (g.user["full_name"], why[:250])), rid))
    audit("REQUEST_FORCE_CLOSE", "request", rid, "force closed: %s" % why[:250])
    return jsonify(ok=True)


@app.post("/api/requests/<int:rid>/reply")
@need("admin", "cyber")
def req_reply(rid):
    """Mark (or undo) the TSP's reply to ONE e-mail of the request."""
    r = get_req(rid)
    b = body()
    if r["status"] != "APPROVED":
        raise Err("Only approved requests can have a TSP reply")
    try:
        eid = int(b.get("email_id"))
    except (TypeError, ValueError):
        raise Err("Choose the e-mail whose reply is received")
    e = one("SELECT * FROM email_log WHERE id=? AND request_id=? AND status='SENT'", (eid, rid))
    if not e:
        raise Err("No sent e-mail with this number for this request")
    rd = parse_date(s(b.get("received_date")) or today_s(), "Reply date")
    if b.get("undo"):
        if e["ps_reply_date"]:
            raise Err("A reply to the police station is already marked for this e-mail - undo that first")
        ex("DELETE FROM tsp_replies WHERE email_id=?", (eid,))
        audit("REPLY_UNDO", "request", rid, "ref=%s" % e["ref"])
    else:
        ex("INSERT INTO tsp_replies(request_id,tsp_id,email_id,received_date,received_time,note,marked_by,marked_at,source) VALUES(?,?,?,?,?,?,?,?,'MANUAL') "
           "ON CONFLICT(email_id) DO UPDATE SET received_date=excluded.received_date, received_time=excluded.received_time, note=excluded.note, "
           "marked_by=excluded.marked_by, marked_at=excluded.marked_at, source='MANUAL', mail_from='', mail_subject=''",
           (rid, e["tsp_id"], eid, rd, s(b.get("received_time"))[:8], s(b.get("note"))[:300], g.user["id"], now_s()))
        audit("REPLY_RECEIVED", "request", rid, "ref=%s tsp=%s date=%s" % (e["ref"], e["tsp_id"], rd))
    return jsonify(ok=True)


# ---------------------------------------------------------------- email (BNSS / BSA notice), SMTP send, IMAP archive
def next_email_ref(when=None):
    """Unique reference number of every e-mail sent to a TSP: EML-<year>-<serial> (serial restarts every year). It is printed at the start of the subject
    and is what the inbox scan looks for in the TSP's reply."""
    year = (when or datetime.now()).year
    ex("INSERT OR IGNORE INTO letter_counters(ps_id,year,last) VALUES(-4,?,0)", (year,))
    ex("UPDATE letter_counters SET last=last+1 WHERE ps_id=-4 AND year=?", (year,))
    return "EML-%d-%05d" % (year, one("SELECT last FROM letter_counters WHERE ps_id=-4 AND year=?", (year,))["last"])


def mail_ctx(req, tsp, rows, sender, st, ip, when, amend, ref=""):
    types = [t for t in RTYPE_ORDER if any(r["rtype"] == t for r in rows)]
    sender_line = "%sSent by: %s (user: %s), %s, from IP address %s on %s" % (
        ("Reference No.: %s. " % ref) if ref else "", sender["full_name"], sender["username"], st["office_name"], ip or "unknown", when.strftime("%d-%m-%Y %H:%M:%S"))
    banner = ""
    if amend:
        banner = ('<p style="border:1px solid #b42318;padding:6px 8px;color:#b42318"><b>AMENDED NOTICE</b> - this notice amends / supersedes the notice '
                  'sent earlier%s.%s</p>' % (" on " + html.escape(amend["prev"]) if amend.get("prev") else "",
                                              " " + html.escape(amend["note"]) if amend.get("note") else ""))
    return {"tsp_name": tsp["name"], "req_no": req["req_no"], "crime_no": req["crime_no"], "case_type": req["case_type"], "sections": sec_txt(req), "io_name": req.get("io_name") or "", "ps_name": req["ps_name"],
            "district": req.get("district") or st["district_name"], "letter_no": req["ps_letter_no"], "letter_date": fmt_d(req["ps_letter_date"]),
            "types_text": ", ".join(label_of(t) for t in types), "rows_table": email_rows_html(rows, tsp["name"]), "amend_banner": banner,
            "sender_name": sender["full_name"], "sender_username": sender["username"], "sender_ip": ip or "", "sent_at": when.strftime("%d-%m-%Y %H:%M:%S"),
            "sender_line": sender_line, "email_ref": ref, "office_name": st["office_name"], "remarks": req["remarks"] or "-", "n_rows": len(rows),
            **period_ctx([r for r in rows if has_dur(r["rtype"])])}


def build_email(req, tsp, rows, sender, st, kind, amend, ip, when, ref=""):
    tpl = get_template("email_dur" if kind == "DUR" else "email_nodur")
    ctx = mail_ctx(req, tsp, rows, sender, st, ip, when, amend, ref)
    html_body = render(tpl["body"], ctx)
    subject = render_plain(tpl["subject"], ctx)
    if amend:
        subject = "AMENDED: " + subject
    if ref:
        subject = "%s - %s" % (ref, subject)
    return subject, html_body, to_text(html_body)


def make_message(subject, html_body, plain, to_list, cc_list, st):
    sender = st.get("smtp_from") or st.get("smtp_user")
    if not sender:
        raise RuntimeError("SMTP 'From' address is not configured")
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, sender, ", ".join(to_list)
    if cc_list:
        msg["Cc"] = ", ".join(cc_list)
    msg["Date"], msg["Message-ID"] = formatdate(localtime=True), make_msgid()
    msg.set_content(plain)
    msg.add_alternative(html_body, subtype="html")
    return msg, sender


def _smtp_open(st, pwd_env="CDR_SMTP_PASSWORD"):
    """Connect (+ STARTTLS) and log in. Raises on any failure."""
    host = st.get("smtp_host", "")
    if not host:
        raise RuntimeError("SMTP is not configured (Admin > Mail & Settings)")
    port, sec, tmo = int(st.get("smtp_port") or 587), st.get("smtp_security", "starttls"), int(st.get("smtp_timeout") or 30)
    pwd = os.environ.get(pwd_env) or st.get("smtp_password", "")
    srv = smtplib.SMTP_SSL(host, port, timeout=tmo, context=ssl.create_default_context()) if sec == "ssl" else smtplib.SMTP(host, port, timeout=tmo)
    try:
        srv.ehlo()
        if sec == "starttls":
            srv.starttls(context=ssl.create_default_context())
            srv.ehlo()
        if st.get("smtp_user") and pwd:
            srv.login(st["smtp_user"], pwd)
    except Exception:
        try:
            srv.close()
        except Exception:
            pass
        raise
    return srv


def smtp_send(msg, sender, rcpts, st):
    srv = _smtp_open(st)
    try:
        srv.send_message(msg, from_addr=sender, to_addrs=rcpts)
    finally:
        try:
            srv.quit()
        except Exception:
            pass


def imap_folder_name(M, st):
    """Target folder for the copy. 'Sent' / 'Sent Items' / blank / 'auto' -> the folder the server flags as \\Sent (special-use), so the
    mail shows up in the normal 'Sent' view of the mail client; any other name is used as typed."""
    want = (st.get("imap_folder") or "").strip()
    if want.lower() in ("", "auto", "sent", "sent items", "sent mail", "sent messages", "inbox.sent"):
        try:
            typ, data = M.list()
            names = []
            for line in data or []:
                line = line.decode("utf-8", "replace") if isinstance(line, bytes) else str(line)
                m = re.match(r'\((?P<fl>[^)]*)\)\s+(?:"[^"]*"|NIL)\s+(?P<nm>.+)$', line)
                if m:
                    names.append((m.group("fl"), m.group("nm").strip().strip('"')))
            for fl, nm in names:
                if "\\sent" in fl.lower():
                    return nm
            for fl, nm in names:                       # servers without special-use flags
                if nm.lower() in ("sent", "sent items", "sent mail", "sent messages", "inbox.sent"):
                    return nm
        except Exception:
            pass
        return want if want and want.lower() != "auto" else "Sent"
    return want


def _imap_open(st):
    port, sec = int(st.get("imap_port") or 993), st.get("imap_security", "ssl")
    pwd = os.environ.get("CDR_IMAP_PASSWORD") or st.get("imap_password", "")
    ctx, tmo = ssl.create_default_context(), int(st.get("smtp_timeout") or 30)
    M = imaplib.IMAP4_SSL(st["imap_host"], port, ssl_context=ctx, timeout=tmo) if sec == "ssl" else imaplib.IMAP4(st["imap_host"], port, timeout=tmo)
    try:
        if sec == "starttls":
            M.starttls(ctx)
        M.login(st.get("imap_user", ""), pwd)
    except Exception:
        try:
            M.logout()
        except Exception:
            pass
        raise
    return M


def imap_archive(raw, st):
    """Append a copy of the sent message to the IMAP archive folder. Returns False when IMAP is not configured."""
    host = st.get("imap_host", "")
    if not host:
        return False
    M = _imap_open(st)
    try:
        folder = '"%s"' % imap_folder_name(M, st)
        date = imaplib.Time2Internaldate(time.time())
        typ, dat = M.append(folder, "\\Seen", date, raw)
        if typ != "OK":
            M.create(folder)
            typ, dat = M.append(folder, "\\Seen", date, raw)
        if typ != "OK":
            raise RuntimeError("IMAP APPEND refused: %s" % (dat[0].decode() if dat and isinstance(dat[0], bytes) else dat))
        return True
    finally:
        try:
            M.logout()
        except Exception:
            pass


def do_archive(eid, raw, st):
    try:
        ok = imap_archive(raw, st)
        if ok:
            ex("UPDATE email_log SET archived=1, archive_error='', archived_at=? WHERE id=?", (now_s(), eid))
    except Exception as exc:
        ex("UPDATE email_log SET archived=0, archive_error=? WHERE id=?", (("%s: %s" % (type(exc).__name__, exc))[:300], eid))


def attempt_email(eid, user):
    """Build + send one email_log entry (commits before the network calls). A copy is appended to the IMAP archive after sending."""
    st = settings()
    e = one("SELECT * FROM email_log WHERE id=?", (eid,))
    req = get_req(e["request_id"], check=False)
    tsp = one("SELECT * FROM tsps WHERE id=?", (e["tsp_id"],))
    rows = q("SELECT x.* FROM request_rows x JOIN email_rows er ON er.row_id=x.id WHERE er.email_id=? ORDER BY x.id", (eid,))
    amend = None
    if e["amends"]:
        prev = one("SELECT COALESCE(sent_at,created_at) t FROM email_log WHERE id=?", (e["amends"],))
        amend = {"prev": fmt_dt(prev["t"]) if prev else "", "note": e["note"] or ""}
    when, ip = datetime.now(), client_ip_full()
    if e["addr_locked"]:
        to_list, cc_list = split_emails(e["to_addr"]), split_emails(e["cc_addr"])
    else:
        to_list, cc_list = split_emails(tsp["email"]), split_emails(st.get("cc_email"))
    ref = e["ref"] or ""
    if not ref:                                      # a retry of a failed mail keeps its reference number
        ref = next_email_ref(when)
        ex("UPDATE email_log SET ref=? WHERE id=?", (ref, eid))
    subject, html_body, plain = build_email(req, tsp, rows, user, st, e["kind"] or "DUR", amend, ip, when, ref)
    raw, msg, sender, build_err = None, None, None, ""
    try:
        if not to_list:
            raise RuntimeError("TSP '%s' has no email address configured" % tsp["name"])
        msg, sender = make_message(subject, html_body, plain, to_list, cc_list, st)
        raw = msg.as_bytes()
    except Exception as exc:
        build_err = ("%s: %s" % (type(exc).__name__, exc))[:500]
    ex("UPDATE email_log SET subject=?, body_html=?, to_addr=?, cc_addr=?, sent_by=?, ip=?, attempts=attempts+1, last_attempt_at=?, raw=? WHERE id=?",
       (subject, html_body, "; ".join(to_list), "; ".join(cc_list), user["id"], ip, now_s(), raw, eid))
    db().commit()
    try:
        if build_err:
            raise RuntimeError(build_err)
        smtp_send(msg, sender, to_list + cc_list, st)
        ex("UPDATE email_log SET status='SENT', error='', sent_at=? WHERE id=?", (now_s(), eid))
        audit("EMAIL_SENT", "request", e["request_id"], "ref=%s tsp=%s kind=%s to=%s%s" % (ref, tsp["name"], e["kind"], "; ".join(to_list), " (amended)" if amend else ""))
        status, err = "SENT", ""
    except Exception as exc:
        err = ("%s: %s" % (type(exc).__name__, exc))[:500]
        ex("UPDATE email_log SET status='FAILED', error=? WHERE id=?", (err, eid))
        audit("EMAIL_FAILED", "request", e["request_id"], "tsp=%s err=%s" % (tsp["name"], err))
        status = "FAILED"
    db().commit()
    archived = None
    if status == "SENT":
        do_archive(eid, raw, st)
        arch = one("SELECT archived, archive_error FROM email_log WHERE id=?", (eid,))
        archived = {"archived": bool(arch["archived"]), "error": arch["archive_error"], "configured": bool(st.get("imap_host"))}
        if arch["archive_error"]:
            audit("EMAIL_ARCHIVE_FAILED", "request", e["request_id"], "email=%d %s" % (eid, arch["archive_error"]))
        elif arch["archived"]:
            audit("EMAIL_ARCHIVED", "request", e["request_id"], "email=%d" % eid)
    db().commit()
    return {"email_id": eid, "ref": ref, "tsp": tsp["name"], "kind": e["kind"], "status": status, "error": err, "archive": archived}


def dispatch(rid):
    """Group rows request-wise, TSP-wise and by duration / no-duration; one notice per group (already-sent groups are skipped)."""
    rows = rows_of(rid)
    active = [t["id"] for t in q("SELECT id FROM tsps WHERE active=1")]
    groups = OrderedDict()
    for r in rows:
        kind = "DUR" if has_dur(r["rtype"]) else "NODUR"
        for t in (active if r["tsp_all"] else [r["tsp_id"]]):
            groups.setdefault((t, kind), []).append(r["id"])
    results = []
    for (tid, kind), row_ids in groups.items():
        if one("SELECT 1 FROM email_log WHERE request_id=? AND tsp_id=? AND kind=? AND status='SENT'", (rid, tid, kind)):
            continue
        prev = one("SELECT id FROM email_log WHERE request_id=? AND tsp_id=? AND kind=? AND status<>'SENT' AND amends IS NULL ORDER BY id DESC", (rid, tid, kind))
        if prev:
            eid = prev["id"]
            ex("DELETE FROM email_rows WHERE email_id=?", (eid,))
        else:
            eid = ex("INSERT INTO email_log(request_id,tsp_id,kind,status,sent_by,created_at,ip) VALUES(?,?,?, 'PENDING',?,?,?)",
                     (rid, tid, kind, g.user["id"], now_s(), client_ip_full())).lastrowid
        for x in row_ids:
            ex("INSERT INTO email_rows(email_id,row_id) VALUES(?,?)", (eid, x))
        results.append(attempt_email(eid, g.user))
    return results


def clone_email(e, note="", locked=0, to_addr=None, cc_addr=None, tsp_id=None):
    cur = ex("INSERT INTO email_log(request_id,tsp_id,kind,amends,note,addr_locked,to_addr,cc_addr,status,sent_by,created_at,ip) "
             "VALUES(?,?,?,?,?,?,?,?, 'PENDING',?,?,?)",
             (e["request_id"], tsp_id or e["tsp_id"], e["kind"], e["id"], note, locked, to_addr, cc_addr, g.user["id"], now_s(), client_ip_full()))
    ex("INSERT INTO email_rows(email_id,row_id) SELECT ?, row_id FROM email_rows WHERE email_id=?", (cur.lastrowid, e["id"]))
    return cur.lastrowid


@app.post("/api/requests/<int:rid>/send-emails")
@need("admin", "cyber")
def req_send(rid):
    r = get_req(rid)
    if r["status"] != "APPROVED":
        raise Err("Request is not approved")
    return jsonify(emails=dispatch(rid))


@app.post("/api/emails/<int:eid>/resend")
@need("admin", "cyber")
def email_resend(eid):
    e = one("SELECT * FROM email_log WHERE id=?", (eid,))
    if not e:
        raise Err("Email not found", 404)
    if e["status"] == "SENT":
        if not body().get("force"):
            raise Err("This email was already sent. Use 'Send again' to send another copy.")
        audit("EMAIL_RESEND", "request", e["request_id"], "email_id=%d (new copy)" % eid)
        db().commit()
        return jsonify(attempt_email(clone_email(e, e["note"] or "", e["addr_locked"], e["to_addr"], e["cc_addr"]), g.user))
    audit("EMAIL_RESEND", "request", e["request_id"], "email_id=%d (retry)" % eid)
    return jsonify(attempt_email(eid, g.user))


def clean_existing_row(x, upd):
    pre = "%s %s: " % (label_of(x["rtype"]), x["value"])
    val = check_value(KIND_OF[x["rtype"]], s(upd.get("value")) or x["value"], pre)
    per = validate_period(RTYPES[x["rtype"]]["dates"], {k: upd.get(k, x[k]) for k in ("from_date", "from_time", "to_date", "to_time")}, pre)
    return dict(value=val, circle=s(upd.get("circle", x["circle"]))[:60], remarks=s(upd.get("remarks", x["remarks"]))[:300], **per)


@app.post("/api/emails/<int:eid>/amend-send")
@need("admin", "cyber")
def email_amend(eid):
    """Edit the numbers / periods / recipients and send again (a SENT mail stays in history; a new amended notice is created)."""
    e = one("SELECT * FROM email_log WHERE id=?", (eid,))
    if not e:
        raise Err("Email not found", 404)
    req = get_req(e["request_id"], check=False)
    if req["status"] != "APPROVED":
        raise Err("Request is not approved")
    b = body()
    rows = {x["id"]: x for x in q("SELECT x.* FROM request_rows x JOIN email_rows er ON er.row_id=x.id WHERE er.email_id=?", (eid,))}
    # one period for the whole notice: applies to every row that carries a duration (explicit per-row edits win)
    per_all = b.get("period") or {}
    edits = {u.get("id"): dict(u) for u in (b.get("rows") or [])}
    if s(per_all.get("from_date")) or s(per_all.get("to_date")):
        for x in rows.values():
            if has_dur(x["rtype"]):
                u = edits.setdefault(x["id"], {"id": x["id"]})
                for k in ("from_date", "to_date", "from_time", "to_time"):
                    if k in per_all and s(per_all.get(k)) != "" and k not in u:
                        u[k] = per_all[k]
    pending = []
    for rid_, upd in edits.items():
        x = rows.get(rid_)
        if not x:
            raise Err("Unknown row in this e-mail")
        new = clean_existing_row(x, upd)
        diff = {k: "%s -> %s" % (x[k], new[k]) for k in new if x[k] != new[k]}
        if diff:
            pending.append((x["id"], new, diff))
    st = settings()
    new_tsp = None
    if s(b.get("tsp_id")) and int(b["tsp_id"]) != e["tsp_id"]:
        new_tsp = one("SELECT * FROM tsps WHERE id=? AND active=1", (int(b["tsp_id"]),))
        if not new_tsp:
            raise Err("Select an active TSP")
    tsp = new_tsp or one("SELECT * FROM tsps WHERE id=?", (e["tsp_id"],))
    to_in, cc_in = split_emails(b.get("to")), split_emails(b.get("cc"))
    bad = [a for a in to_in + cc_in if not EMAIL_RE.match(a)]
    if bad:
        raise Err("Invalid e-mail address: " + ", ".join(bad))
    locked = 0
    if b.get("to") is not None:
        if not to_in:
            raise Err("'To' address is required")
        if to_in != split_emails(tsp["email"]) or cc_in != split_emails(st.get("cc_email")):
            locked = 1
    elif new_tsp:
        to_in, cc_in = split_emails(tsp["email"]), split_emails(st.get("cc_email"))
    for rid_, new, diff in pending:
        ex("UPDATE request_rows SET value=?, circle=?, remarks=?, from_date=?, from_time=?, to_date=?, to_time=? WHERE id=?",
           (new["value"], new["circle"], new["remarks"], new["from_date"], new["from_time"], new["to_date"], new["to_time"], rid_))
        audit("ROW_EDIT", "request", e["request_id"], "row %d: %s" % (rid_, "; ".join("%s %s" % (k, v) for k, v in diff.items())))
    note = s(b.get("note"))[:500]
    if new_tsp:   # remember the corrected TSP for the numbers (used by later 'previous request' lookups)
        ex("UPDATE request_rows SET tsp_id=?, tsp_all=0 WHERE id IN (%s) AND tsp_all=0" % ",".join("?" * len(rows)), [new_tsp["id"]] + list(rows))
        audit("EMAIL_TSP_CHANGED", "request", e["request_id"], "email %d: %s -> %s" % (eid, one("SELECT name FROM tsps WHERE id=?", (e["tsp_id"],))["name"], new_tsp["name"]))
    if e["status"] == "SENT":
        new_id = clone_email(e, note, locked, "; ".join(to_in) if locked else None, "; ".join(cc_in) if locked else None, new_tsp["id"] if new_tsp else None)
    else:
        new_id = eid
        ex("UPDATE email_log SET note=?, addr_locked=?, to_addr=?, cc_addr=?, tsp_id=? WHERE id=?",
           (note, locked, "; ".join(to_in) if locked else e["to_addr"], "; ".join(cc_in) if locked else e["cc_addr"], tsp["id"], eid))
    audit("EMAIL_AMEND", "request", e["request_id"], "from email %d, %d row(s) changed, note: %s" % (eid, len(pending), note[:200]))
    db().commit()
    return jsonify(attempt_email(new_id, g.user))


@app.post("/api/emails/<int:eid>/archive")
@need("admin", "cyber")
def email_archive(eid):
    e = one("SELECT id,status,raw,request_id FROM email_log WHERE id=?", (eid,))
    if not e or e["status"] != "SENT" or not e["raw"]:
        raise Err("Only sent e-mails can be archived")
    st = settings()
    if not st.get("imap_host"):
        raise Err("IMAP archive is not configured (Admin > Mail & Settings)")
    do_archive(eid, e["raw"], st)
    a = one("SELECT archived, archive_error FROM email_log WHERE id=?", (eid,))
    audit("EMAIL_ARCHIVED" if a["archived"] else "EMAIL_ARCHIVE_FAILED", "request", e["request_id"], "email=%d %s" % (eid, a["archive_error"]))
    return jsonify(archived=bool(a["archived"]), error=a["archive_error"])


@app.get("/api/emails")
@need("admin", "cyber")
def emails_list():
    a, where, args = request.args, ["1=1"], []
    if a.get("status"):
        where.append("e.status=?"); args.append(a["status"])
    if a.get("tsp_id"):
        where.append("e.tsp_id=?"); args.append(int(a["tsp_id"]))
    if a.get("from"):
        where.append("date(COALESCE(e.sent_at,e.created_at))>=?"); args.append(a["from"])
    if a.get("to"):
        where.append("date(COALESCE(e.sent_at,e.created_at))<=?"); args.append(a["to"])
    if a.get("q"):
        like = "%" + a["q"].strip() + "%"
        where.append("(r.crime_no LIKE ? OR e.subject LIKE ? OR p.name LIKE ? OR e.ref LIKE ?)"); args += [like] * 4
    rows = q("SELECT e.id,e.request_id,e.tsp_id,t.name tsp_name,e.to_addr,e.cc_addr,e.subject,e.status,e.error,e.attempts,e.created_at,e.sent_at,e.ip,e.kind,e.amends,"
             "e.archived,e.archive_error,e.ref,u.full_name sent_by_name,r.crime_no,p.name ps_name,(SELECT COUNT(*) FROM email_rows er WHERE er.email_id=e.id) n_rows "
             "FROM email_log e JOIN requests r ON r.id=e.request_id JOIN police_stations p ON p.id=r.ps_id JOIN tsps t ON t.id=e.tsp_id "
             "LEFT JOIN users u ON u.id=e.sent_by WHERE " + " AND ".join(where) + " ORDER BY e.id DESC LIMIT 500", args)
    return jsonify(rows)


@app.get("/api/emails/<int:eid>")
@need("admin", "cyber")
def email_get(eid):
    e = one("SELECT e.id,e.request_id,e.tsp_id,e.to_addr,e.cc_addr,e.subject,e.body_html,e.status,e.kind,e.amends,e.note,e.addr_locked,e.archived,"
            "e.archive_error,e.sent_at,e.created_at,e.ref,t.name tsp_name, t.email tsp_email FROM email_log e JOIN tsps t ON t.id=e.tsp_id WHERE e.id=?", (eid,))
    if not e:
        raise Err("Not found", 404)
    e["rows"] = q("SELECT x.* FROM request_rows x JOIN email_rows er ON er.row_id=x.id WHERE er.email_id=? ORDER BY x.id", (eid,))
    e["default_to"], e["default_cc"] = "; ".join(split_emails(e.pop("tsp_email"))), settings().get("cc_email", "")
    return jsonify(e)


# ---------------------------------------------------------------- notesheet (portrait A4, template driven)
def notesheet_tables(groups, summary):
    E = html.escape
    t1 = _tbl(["S.No", "TSP", "E-mails sent", "Numbers / IDs"], [[i, t["tsp"], t["emails"], t["items"]] for i, t in enumerate(summary, 1)]) if summary else "<p>No e-mails were sent on this date.</p>"
    if not groups:
        return t1, ""
    trs = []
    for gi, rq in enumerate(groups, 1):
        n = len(rq["tsps"])
        for j, t in enumerate(rq["tsps"]):
            groups_, order = {}, []       # numbers sharing the same period are listed together and the period is written once below them
            for c in collapse_rows(t["rows"]):
                pk = ("%s to %s" % (period_txt(c["from_date"], c["from_time"]), period_txt(c["to_date"], c["to_time"]))) if c["from_date"] else ""
                if pk not in groups_:
                    groups_[pk] = []; order.append(pk)
                groups_[pk].append("%s: %s" % (E(", ".join(label_of(x) for x in c["types"])), E(c["value"])))
            det = "<br>".join("<br>".join(groups_[pk]) + (("<br><i>Period: %s</i>" % E(pk)) if pk else "") for pk in order)
            first = ""
            if j == 0:
                span = ' rowspan="%d"' % n
                first = ('<td style="%s"%s>%d</td><td style="%s"%s>%s</td><td style="%s"%s>%s</td><td style="%s"%s>%s<br>%s</td>' % (
                    CELL, span, gi, CELL, span, E(rq["crime_no"]) + "<br>(" + E(rq["case_type"]) + ")" + (("<br>u/s " + E(rq["sections"])) if rq.get("case_type") == "FIR" and rq.get("sections") else ""), CELL, span, E(rq["ps_name"]),
                    CELL, span, E(rq["ps_letter_no"]), fmt_d(rq["ps_letter_date"])))
            trs.append("<tr>%s<td style=\"%s\">%s</td><td style=\"%s\">%s</td></tr>" % (first, CELL, E(t["tsp"]), CELL, det))
    heads = ["S.No", "Crime / Complaint No.", "Police Station", "PS letter No. &amp; date", "TSP", "Mobile / IMEI / IP / Cell ID"]
    t2 = '<table style="%s"><tr>%s</tr>%s</table>' % (TBL, "".join('<th style="%s">%s</th>' % (HEAD, h) for h in heads), "".join(trs))
    return t1, t2


def notesheet_ctx(day, groups, summary, total_emails, total_items, st, prepared_by):
    t1, t2 = notesheet_tables(groups, summary)
    return {"office_name": st["office_name"], "district": st["district_name"], "date": fmt_d(day), "sp_designation": st["sp_designation"],
            "n_requests": len(groups), "total_emails": total_emails, "total_items": total_items, "tsp_summary_table": t1, "details_table": t2,
            "prepared_by": prepared_by}


def notesheet_data(day):
    parse_date(day, "Date")
    emails = q("SELECT e.id,e.request_id,e.tsp_id,t.name tsp_name FROM email_log e JOIN tsps t ON t.id=e.tsp_id "
               "WHERE e.status='SENT' AND date(e.sent_at)=? ORDER BY e.id", (day,))
    by_req = OrderedDict()
    for e in emails:
        t = by_req.setdefault(e["request_id"], OrderedDict()).setdefault(e["tsp_id"], {"tsp": e["tsp_name"], "emails": 0, "row_ids": []})
        t["emails"] += 1
        t["row_ids"] += [r["row_id"] for r in q("SELECT row_id FROM email_rows WHERE email_id=?", (e["id"],))]
    groups, summary = [], {}
    for rid, tsps in by_req.items():
        rq = get_req(rid, check=False)
        g_ = {"request_id": rid, "req_no": rq["req_no"], "crime_no": rq["crime_no"], "case_type": rq["case_type"], "sections": rq.get("sections") or "", "ps_name": rq["ps_name"],
              "ps_letter_no": rq["ps_letter_no"], "ps_letter_date": rq["ps_letter_date"], "tsps": []}
        for tid, t in tsps.items():
            ids = list(dict.fromkeys(t["row_ids"]))
            rows = q("SELECT * FROM request_rows WHERE id IN (%s) ORDER BY id" % ",".join("?" * len(ids)), ids) if ids else []
            g_["tsps"].append({"tsp": t["tsp"], "rows": rows})
            sm = summary.setdefault(t["tsp"], {"tsp": t["tsp"], "emails": 0, "items": 0})
            sm["emails"] += t["emails"]
            sm["items"] += len({(KIND_OF[r["rtype"]], r["value"]) for r in rows})
        groups.append(g_)
    summ = sorted(summary.values(), key=lambda x: x["tsp"])
    total_e, total_i = sum(x["emails"] for x in summ), sum(x["items"] for x in summ)
    st = settings()
    ns = one("SELECT * FROM notesheets WHERE day=?", (day,)) or {"status": "DRAFT", "remark": ""}
    failed = one("SELECT COUNT(*) c FROM email_log WHERE status<>'SENT' AND date(created_at)=?", (day,))["c"]
    ctx = notesheet_ctx(day, groups, summ, total_e, total_i, st, g.user["full_name"])
    return {"day": day, "html": render(get_template("notesheet")["body"], ctx), "total_emails": total_e, "total_items": total_i,
            "n_requests": len(groups), "tsp_summary": summ, "status": ns["status"], "remark": ns["remark"], "failed": failed}


@app.get("/api/notesheet")
@need("admin", "cyber")
def notesheet():
    d = s(request.args.get("date")) or today_s()
    out = notesheet_data(d)
    audit("NOTESHEET_VIEW", "notesheet", None, d)
    return jsonify(out)


@app.post("/api/notesheet/status")
@need("admin", "cyber")
def notesheet_status():
    b = body()
    day = parse_date(s(b.get("date")), "Date")
    status = s(b.get("status"))
    if status not in ("DRAFT", "PUT_UP", "APPROVED", "REJECTED"):
        raise Err("Invalid status")
    ex("INSERT INTO notesheets(day,status,remark,updated_by,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(day) DO UPDATE SET "
       "status=excluded.status, remark=excluded.remark, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
       (day, status, s(b.get("remark"))[:300], g.user["id"], now_s()))
    audit("NOTESHEET_STATUS", "notesheet", None, "%s -> %s" % (day, status))
    return jsonify(ok=True)


# ---------------------------------------------------------------- department logo (printed at the top centre of every letter)
LOGO_MAX = 700 * 1024


def logo_block():
    d = settings().get("logo_image") or ""
    if not d.startswith("data:image/"):
        return ""
    return '<div class="lh-logo" style="text-align:center;margin:0 0 6px"><img src="%s" alt="Logo" style="max-height:95px;max-width:220px"></div>' % html.escape(d, quote=True)


def with_logo(h):
    return logo_block() + h


@app.get("/api/logo")
@need("admin")
def logo_get():
    d = settings().get("logo_image") or ""
    return jsonify(set=bool(d), data=d)


@app.post("/api/logo")
@need("admin")
def logo_save():
    d = s(body().get("data"))
    m = re.fullmatch(r"data:image/(?:png|jpeg|jpg|gif|webp);base64,([A-Za-z0-9+/=\s]+)", d)
    if not m:
        raise Err("Choose a PNG, JPG, GIF or WEBP image")
    try:
        raw = base64.b64decode(re.sub(r"\s", "", m.group(1)), validate=True)
    except Exception:
        raise Err("The image could not be read")
    if len(raw) > LOGO_MAX:
        raise Err("The logo is too large (maximum 700 KB) - please use a smaller image")
    mime = ("image/png" if raw[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg" if raw[:3] == b"\xff\xd8\xff" else
            "image/gif" if raw[:6] in (b"GIF87a", b"GIF89a") else "image/webp" if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP" else "")
    if not mime:
        raise Err("The file is not a valid PNG, JPG, GIF or WEBP image")
    ex("INSERT INTO settings(key,value) VALUES('logo_image',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
       ("data:%s;base64,%s" % (mime, base64.b64encode(raw).decode()),))
    audit("LOGO_SET", "settings", None, "department logo saved (%d bytes)" % len(raw))
    return jsonify(ok=True)


@app.delete("/api/logo")
@need("admin")
def logo_delete():
    ex("DELETE FROM settings WHERE key='logo_image'")
    audit("LOGO_REMOVE", "settings", None, "department logo removed")
    return jsonify(ok=True)


# ---------------------------------------------------------------- print / mail template management (admin)
def _tpl_out(key):
    d, t = TPL_DEFAULTS[key], get_template(key)
    return {"key": key, "name": d["name"], "subject": t["subject"], "body": t["body"], "custom": t["custom"], "has_subject": key.startswith("email"),
            "keys": [{"key": k, "help": v, "html": k in HTML_KEYS} for k, v in d["keys"].items()], "required": d["required"]}


@app.get("/api/templates")
@need("admin")
def templates_list():
    return jsonify([_tpl_out(k) for k in TPL_DEFAULTS])


def _check_tpl(key, subject, body_):
    d = TPL_DEFAULTS[key]
    if not s(body_) or len(body_) > 200000:
        raise Err("Template body is empty or too large")
    used = set(PH.findall(body_)) | set(PH.findall(subject or ""))
    unknown = sorted(used - set(d["keys"]))
    if unknown:
        raise Err("Unknown placeholder(s): " + ", ".join("{{%s}}" % u for u in unknown))
    missing = [k for k in d["required"] if k not in used]
    if missing:
        raise Err("Required placeholder(s) missing: " + ", ".join("{{%s}}" % m for m in missing))


@app.put("/api/templates/<key>")
@need("admin")
def templates_save(key):
    if key not in TPL_DEFAULTS:
        raise Err("Unknown template", 404)
    b = body()
    subject, body_ = s(b.get("subject")) if key.startswith("email") else "", sanitize_html(b.get("body") or "")
    _check_tpl(key, subject, body_)
    ex("INSERT INTO templates(key,subject,body,updated_by,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
       "subject=excluded.subject, body=excluded.body, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
       (key, subject, body_, g.user["id"], now_s()))
    audit("TEMPLATE_SAVE", "template", None, key)
    return jsonify(_tpl_out(key))


@app.post("/api/templates/<key>/reset")
@need("admin")
def templates_reset(key):
    if key not in TPL_DEFAULTS:
        raise Err("Unknown template", 404)
    ex("DELETE FROM templates WHERE key=?", (key,))
    audit("TEMPLATE_RESET", "template", None, key)
    return jsonify(_tpl_out(key))


@app.post("/api/templates/<key>/preview")
@need("admin")
def templates_preview(key):
    if key not in TPL_DEFAULTS:
        raise Err("Unknown template", 404)
    b = body()
    body_ = sanitize_html(b.get("body") or get_template(key)["body"])
    subject = s(b.get("subject")) if key.startswith("email") else ""
    _check_tpl(key, subject, body_)
    ctx = sample_ctx(key)
    return jsonify(html=render(body_, ctx, mark=bool(b.get("mark"))), subject=render_plain(subject, ctx) if subject else "",
                   note="Preview uses fictional sample data.")


# ---------------------------------------------------------------- dashboard / status / reports
@app.get("/api/dashboard")
@need("admin", "cyber", "ps", "division")
def dashboard():
    a = request.args
    to = a.get("to") or today_s()
    frm = a.get("from") or (datetime.now() - timedelta(days=29)).strftime("%Y-%m-%d")
    _sc = scope_ps_ids()
    scope, sargs = ("AND " + ps_in_clause("r.ps_id", _sc)[0] + " AND COALESCE(r.hide_ps,0)=0", ps_in_clause("r.ps_id", _sc)[1]) if _sc is not None else ("", [])
    base = "date(r.created_at) BETWEEN ? AND ? " + scope
    ba = [frm, to] + sargs
    st = {r["status"]: r["n"] for r in q("SELECT r.status, COUNT(*) n FROM requests r WHERE " + base + " GROUP BY r.status", ba)}
    by_day = q("SELECT date(r.created_at) d, COUNT(*) n FROM requests r WHERE " + base + " GROUP BY d ORDER BY d", ba)
    by_ps = q("SELECT p.name name, p.id id, COUNT(*) n FROM requests r JOIN police_stations p ON p.id=r.ps_id WHERE " + base +
              " GROUP BY p.id ORDER BY n DESC LIMIT 12", ba)
    by_type = q("SELECT x.rtype name, COUNT(*) n FROM request_rows x JOIN requests r ON r.id=x.request_id WHERE " + base + " GROUP BY x.rtype ORDER BY n DESC", ba)
    by_tsp = q("SELECT t.name name, t.id id, COUNT(*) n FROM email_log e JOIN tsps t ON t.id=e.tsp_id JOIN requests r ON r.id=e.request_id "
               "WHERE e.status='SENT' AND date(e.sent_at) BETWEEN ? AND ? " + scope + " GROUP BY t.id ORDER BY n DESC", ba)
    mails = {r["status"]: r["n"] for r in q("SELECT e.status, COUNT(*) n FROM email_log e JOIN requests r ON r.id=e.request_id "
                                              "WHERE date(COALESCE(e.sent_at,e.created_at)) BETWEEN ? AND ? " + scope + " GROUP BY e.status", ba)}
    n_rows = one("SELECT COUNT(DISTINCT r.id||'-'||x.value) c FROM request_rows x JOIN requests r ON r.id=x.request_id WHERE " + base, ba)["c"]
    open_ids = [r["id"] for r in q("SELECT r.id FROM requests r WHERE r.status='APPROVED' " + scope, sargs)]
    stg = stage_for(open_ids)
    pending_all = one("SELECT COUNT(*) c FROM requests r WHERE r.status='PENDING' " + scope, sargs)["c"]
    recent = q("SELECT r.id,r.crime_no,r.created_at,r.status,p.name ps_name FROM requests r JOIN police_stations p ON p.id=r.ps_id WHERE 1=1 " + scope +
               " ORDER BY r.id DESC LIMIT 8", sargs)
    rs = stage_for([x["id"] for x in recent])
    for x in recent:
        x["stage"], x["req_no"] = rs[x["id"]], req_no(x["id"], x["created_at"])
    vals = list(stg.values())
    return jsonify(range={"from": frm, "to": to},
                   kpi={"total": sum(st.values()), "pending": st.get("PENDING", 0), "approved": st.get("APPROVED", 0),
                        "rejected": st.get("REJECTED", 0), "rows": n_rows, "mails_sent": mails.get("SENT", 0),
                        "mails_failed": mails.get("FAILED", 0), "pending_all": pending_all,
                        "awaiting_reply": sum(1 for v in vals if v in ("Awaiting TSP reply", "Partly replied")),
                        "reply_received": sum(1 for v in vals if v == "Reply received"), "reply_sent_ps": sum(1 for v in vals if v in ("Reply sent to PS", "Partly sent to PS")), "force_closed": sum(1 for v in vals if v == "Force closed"),
                        "mail_problem": sum(1 for v in vals if v in ("Mail failed - resend", "Approved - mail pending"))},
                   by_day=by_day, by_ps=by_ps, by_tsp=by_tsp, by_type=by_type, recent=recent)


@app.get("/api/status-check")
@need("admin", "cyber", "ps", "division")
def status_check():
    t = s(request.args.get("q"))
    if len(t) < 3:
        raise Err("Enter at least 3 characters (crime/complaint no., letter no., request no. or mobile/IMEI/IP)")
    where, args = req_filters()
    items = q("SELECT r.id,r.crime_no,r.case_type,r.ps_letter_no,r.ps_letter_date,r.status,r.created_at,r.decided_at,r.decision_reason,"
              "p.name ps_name FROM requests r JOIN police_stations p ON p.id=r.ps_id WHERE " + where + " ORDER BY r.id DESC LIMIT 50", args)
    stg = stage_for([i["id"] for i in items])
    for i in items:
        i["stage"], i["req_no"] = stg[i["id"]], req_no(i["id"], i["created_at"])
        i["rows"] = q("SELECT x.rtype,x.value,x.from_date,x.to_date,t.name tsp_name,x.tsp_all FROM request_rows x LEFT JOIN tsps t ON t.id=x.tsp_id "
                      "WHERE x.request_id=? ORDER BY x.id LIMIT 200", (i["id"],))
    audit("STATUS_CHECK", "search", None, t[:100])
    return jsonify(items)


def period():
    a = request.args
    to = a.get("to") or today_s()
    frm = a.get("from") or (datetime.now() - timedelta(days=29)).strftime("%Y-%m-%d")
    return parse_date(frm, "From"), parse_date(to, "To")


def user_summary_rows(frm, to):
    p = (frm, to)
    return q("SELECT u.username,u.full_name,u.role,COALESCE(ps.name,'') ps,"
             "(SELECT COUNT(*) FROM requests r WHERE r.created_by=u.id AND date(r.created_at) BETWEEN ? AND ?) raised,"
             "(SELECT COUNT(*) FROM requests r WHERE r.decided_by=u.id AND r.status='APPROVED' AND date(r.decided_at) BETWEEN ? AND ?) approved,"
             "(SELECT COUNT(*) FROM requests r WHERE r.decided_by=u.id AND r.status='REJECTED' AND date(r.decided_at) BETWEEN ? AND ?) rejected,"
             "(SELECT COUNT(*) FROM email_log e WHERE e.sent_by=u.id AND e.status='SENT' AND date(e.sent_at) BETWEEN ? AND ?) emails_sent,"
             "(SELECT COUNT(*) FROM tsp_replies t WHERE t.marked_by=u.id AND date(t.marked_at) BETWEEN ? AND ?) replies_marked "
             "FROM users u LEFT JOIN police_stations ps ON ps.id=u.ps_id ORDER BY u.role,u.username", p * 5)


@app.get("/api/reports/user-summary")
@need("admin", "cyber")
def user_summary():
    frm, to = period()
    return jsonify(range={"from": frm, "to": to}, items=user_summary_rows(frm, to))


def safe_cell(v):
    v = "" if v is None else str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


@app.get("/api/export/<what>")
@need("admin", "cyber")
def export(what):
    frm, to = period()
    fmt = request.args.get("format", "csv")
    if what == "requests":
        head = ["Request No", "Crime/Complaint No", "Case Type", "Police Station", "PS Letter No", "PS Letter Date", "Raised By", "Raised At",
                "Status", "Decided By", "Decided At", "Type", "Value", "From Date", "From Time", "To Date", "To Time", "Circle", "TSP", "Row Remarks"]
        data = []
        for r in q("SELECT r.*, p.name ps_name, cu.username cu, du.username du FROM requests r JOIN police_stations p ON p.id=r.ps_id "
                   "LEFT JOIN users cu ON cu.id=r.created_by LEFT JOIN users du ON du.id=r.decided_by "
                   "WHERE date(r.created_at) BETWEEN ? AND ? ORDER BY r.id", (frm, to)):
            for x in rows_of(r["id"]):
                data.append([req_no(r["id"], r["created_at"]), r["crime_no"], r["case_type"], r["ps_name"], r["ps_letter_no"], r["ps_letter_date"],
                             r["cu"], r["created_at"], r["status"], r["du"], r["decided_at"], x["rtype"], x["value"], x["from_date"], x["from_time"],
                             x["to_date"], x["to_time"], x["circle"], "ALL" if x["tsp_all"] else x["tsp_name"], x["remarks"]])
    elif what == "emails":
        head = ["Email ID", "Request No", "Crime/Complaint No", "Police Station", "TSP", "Mail type", "To", "CC", "Subject", "Status", "Error", "Attempts",
                "Sent By", "Sent At", "Client IP", "Archived (IMAP)", "Amends email"]
        data = [[e["id"], req_no(e["request_id"], e["rcreated"]), e["crime_no"], e["ps"], e["tsp"], "With duration" if e["kind"] == "DUR" else "SDR/CAF",
                 e["to_addr"], e["cc_addr"], e["subject"], e["status"], e["error"], e["attempts"], e["su"], e["sent_at"] or e["created_at"], e["ip"],
                 "Yes" if e["archived"] else "No", e["amends"] or ""] for e in
                q("SELECT e.id,e.request_id,e.kind,e.to_addr,e.cc_addr,e.subject,e.status,e.error,e.attempts,e.sent_at,e.created_at,e.ip,e.archived,e.amends,"
                  "r.crime_no, r.created_at rcreated, p.name ps, t.name tsp, u.username su FROM email_log e JOIN requests r ON r.id=e.request_id "
                  "JOIN police_stations p ON p.id=r.ps_id JOIN tsps t ON t.id=e.tsp_id LEFT JOIN users u ON u.id=e.sent_by "
                  "WHERE date(COALESCE(e.sent_at,e.created_at)) BETWEEN ? AND ? ORDER BY e.id", (frm, to))]
    elif what == "activity":
        if g.user["role"] != "admin":
            raise Err("Only admin can export the activity log", 403)
        head = ["Time", "User", "Client IP", "Action", "Entity", "Entity ID", "Detail"]
        data = [[a["ts"], a["username"], a["ip"], a["action"], a["entity"], a["entity_id"], a["detail"]] for a in
                q("SELECT * FROM activity_log WHERE date(ts) BETWEEN ? AND ? ORDER BY id", (frm, to))]
    elif what == "user-summary":
        head = ["Username", "Name", "Role", "Police Station", "Requests Raised", "Approved", "Rejected", "Emails Sent", "TSP Replies Marked"]
        data = [[r["username"], r["full_name"], r["role"], r["ps"], r["raised"], r["approved"], r["rejected"], r["emails_sent"], r["replies_marked"]]
                for r in user_summary_rows(frm, to)]
    else:
        raise Err("Unknown export", 404)
    audit("EXPORT", "export", None, "%s %s..%s %s rows=%d" % (what, frm, to, fmt, len(data)))
    fname = "%s_%s_to_%s" % (what, frm, to)
    data = [[safe_cell(c) for c in row] for row in data]
    if fmt == "xlsx":
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = what[:30]
        ws.append(head)
        for row in data:
            ws.append(row)
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = min(45, max(10, max(len(str(c.value or "")) for c in col[:60]) + 2))
        bio = io.BytesIO()
        wb.save(bio)
        return Response(bio.getvalue(), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": "attachment; filename=%s.xlsx" % fname})
    sio = io.StringIO()
    w = csv.writer(sio)
    w.writerow(head)
    w.writerows(data)
    return Response("﻿" + sio.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=%s.csv" % fname})


@app.get("/api/activity")
@need("admin")
def activity():
    a, where, args = request.args, ["1=1"], []
    if a.get("from"):
        where.append("date(ts)>=?"); args.append(a["from"])
    if a.get("to"):
        where.append("date(ts)<=?"); args.append(a["to"])
    if a.get("user"):
        where.append("username LIKE ?"); args.append("%" + a["user"] + "%")
    if a.get("action"):
        where.append("action=?"); args.append(a["action"])
    if a.get("q"):
        where.append("(detail LIKE ? OR ip LIKE ?)"); args += ["%" + a["q"] + "%"] * 2
    limit, off = min(int(a.get("limit", 200)), 500), int(a.get("offset", 0))
    total = one("SELECT COUNT(*) c FROM activity_log WHERE " + " AND ".join(where), args)["c"]
    items = q("SELECT * FROM activity_log WHERE " + " AND ".join(where) + " ORDER BY id DESC LIMIT ? OFFSET ?", args + [limit, off])
    actions = [r["action"] for r in q("SELECT DISTINCT action FROM activity_log ORDER BY action")]
    return jsonify(total=total, items=items, actions=actions)



# ---------------------------------------------------------------- Dak (inward / outward) register
DAK_DIRS = {"IN": "Inward", "OUT": "Outward"}


def dak_reg_no(direction):
    year = int(now_s()[:4])
    cid = -1 if direction == "IN" else -2
    ex("INSERT OR IGNORE INTO letter_counters(ps_id,year,last) VALUES(?,?,0)", (cid, year))
    ex("UPDATE letter_counters SET last=last+1 WHERE ps_id=? AND year=?", (cid, year))
    return "%s/%d/%04d" % (direction, year, one("SELECT last FROM letter_counters WHERE ps_id=? AND year=?", (cid, year))["last"])


def _dak_type_name(b, tid=None):
    name = s(b.get("name"))
    if not name:
        raise Err("Dak type name is required")
    if one("SELECT 1 FROM dak_types WHERE lower(name)=lower(?) AND id<>?", (name, tid or 0)):
        raise Err("A dak type with this name already exists")
    return name[:80]


@app.get("/api/dak-types")
@need("admin", "cyber")
def dak_types_list():
    return jsonify(q("SELECT t.*, (SELECT COUNT(*) FROM dak_entries e WHERE e.type_id=t.id) used FROM dak_types t ORDER BY t.name"))


@app.post("/api/dak-types")
@need("admin", "cyber")
def dak_type_create():
    name = _dak_type_name(body())
    cur = ex("INSERT INTO dak_types(name,active) VALUES(?,1)", (name,))
    audit("DAKTYPE_CREATE", "dak_type", cur.lastrowid, name)
    return jsonify(id=cur.lastrowid)


@app.put("/api/dak-types/<int:tid>")
@need("admin", "cyber")
def dak_type_update(tid):
    if not one("SELECT 1 FROM dak_types WHERE id=?", (tid,)):
        raise Err("Dak type not found", 404)
    b = body()
    name = _dak_type_name(b, tid)
    ex("UPDATE dak_types SET name=?, active=? WHERE id=?", (name, 1 if b.get("active", True) else 0, tid))
    audit("DAKTYPE_UPDATE", "dak_type", tid, "%s active=%s" % (name, b.get("active", True)))
    return jsonify(ok=True)


@app.delete("/api/dak-types/<int:tid>")
@need("admin", "cyber")
def dak_type_delete(tid):
    t = one("SELECT * FROM dak_types WHERE id=?", (tid,))
    if not t:
        raise Err("Dak type not found", 404)
    n = one("SELECT COUNT(*) c FROM dak_entries WHERE type_id=?", (tid,))["c"]
    if n:
        raise Err("Cannot delete: this dak type is used in %d entr%s. Mark it Inactive instead (history is kept)." % (n, "y" if n == 1 else "ies"))
    ex("DELETE FROM dak_types WHERE id=?", (tid,))
    audit("DAKTYPE_DELETE", "dak_type", tid, t["name"])
    return jsonify(ok=True)


def _dak_action_name(b, aid=None):
    name = s(b.get("name"))
    if not name:
        raise Err("Action name is required")
    if one("SELECT 1 FROM dak_actions WHERE lower(name)=lower(?) AND id<>?", (name, aid or 0)):
        raise Err("An action with this name already exists")
    return name[:80]


@app.get("/api/dak-actions")
@need("admin", "cyber")
def dak_actions_list():
    return jsonify(q("SELECT t.*, (SELECT COUNT(*) FROM dak_entries e WHERE e.action_id=t.id) used FROM dak_actions t ORDER BY t.is_pending DESC, t.id"))


@app.post("/api/dak-actions")
@need("admin", "cyber")
def dak_action_create():
    name = _dak_action_name(body())
    cur = ex("INSERT INTO dak_actions(name,active,is_pending) VALUES(?,1,0)", (name,))
    audit("DAKACTION_CREATE", "dak_action", cur.lastrowid, name)
    return jsonify(id=cur.lastrowid)


@app.put("/api/dak-actions/<int:aid>")
@need("admin", "cyber")
def dak_action_update(aid):
    t = one("SELECT * FROM dak_actions WHERE id=?", (aid,))
    if not t:
        raise Err("Action not found", 404)
    if t["is_pending"]:
        raise Err("'Pending' is the default action and cannot be changed")
    b = body()
    name = _dak_action_name(b, aid)
    ex("UPDATE dak_actions SET name=?, active=? WHERE id=?", (name, 1 if b.get("active", True) else 0, aid))
    ex("UPDATE dak_entries SET action_taken=? WHERE action_id=?", (name, aid))
    audit("DAKACTION_UPDATE", "dak_action", aid, "%s active=%s" % (name, b.get("active", True)))
    return jsonify(ok=True)


@app.delete("/api/dak-actions/<int:aid>")
@need("admin", "cyber")
def dak_action_delete(aid):
    t = one("SELECT * FROM dak_actions WHERE id=?", (aid,))
    if not t:
        raise Err("Action not found", 404)
    if t["is_pending"]:
        raise Err("'Pending' is the default action and cannot be deleted")
    n = one("SELECT COUNT(*) c FROM dak_entries WHERE action_id=?", (aid,))["c"]
    if n:
        raise Err("Cannot delete: this action is used in %d entr%s. Mark it Inactive instead (history is kept)." % (n, "y" if n == 1 else "ies"))
    ex("DELETE FROM dak_actions WHERE id=?", (aid,))
    audit("DAKACTION_DELETE", "dak_action", aid, t["name"])
    return jsonify(ok=True)


def _dak_source_name(b, sid=None):
    name = s(b.get("name"))
    if not name:
        raise Err("Source / office name is required")
    if one("SELECT 1 FROM dak_sources WHERE lower(name)=lower(?) AND id<>?", (name, sid or 0)):
        raise Err("A source with this name already exists")
    return name[:200]


@app.get("/api/dak-sources")
@need("admin", "cyber")
def dak_sources_list():
    return jsonify(q("SELECT t.*, (SELECT COUNT(*) FROM dak_entries e WHERE e.source_id=t.id) used FROM dak_sources t ORDER BY t.name"))


@app.post("/api/dak-sources")
@need("admin", "cyber")
def dak_source_create():
    name = _dak_source_name(body())
    cur = ex("INSERT INTO dak_sources(name,active) VALUES(?,1)", (name,))
    audit("DAKSOURCE_CREATE", "dak_source", cur.lastrowid, name)
    return jsonify(id=cur.lastrowid)


@app.put("/api/dak-sources/<int:sid>")
@need("admin", "cyber")
def dak_source_update(sid):
    if not one("SELECT 1 FROM dak_sources WHERE id=?", (sid,)):
        raise Err("Source not found", 404)
    b = body()
    name = _dak_source_name(b, sid)
    ex("UPDATE dak_sources SET name=?, active=? WHERE id=?", (name, 1 if b.get("active", True) else 0, sid))
    ex("UPDATE dak_entries SET source=? WHERE source_id=?", (name, sid))
    audit("DAKSOURCE_UPDATE", "dak_source", sid, "%s active=%s" % (name, b.get("active", True)))
    return jsonify(ok=True)


@app.delete("/api/dak-sources/<int:sid>")
@need("admin", "cyber")
def dak_source_delete(sid):
    t = one("SELECT * FROM dak_sources WHERE id=?", (sid,))
    if not t:
        raise Err("Source not found", 404)
    n = one("SELECT COUNT(*) c FROM dak_entries WHERE source_id=?", (sid,))["c"]
    if n:
        raise Err("Cannot delete: this source is used in %d entr%s. Mark it Inactive instead (history is kept)." % (n, "y" if n == 1 else "ies"))
    ex("DELETE FROM dak_sources WHERE id=?", (sid,))
    audit("DAKSOURCE_DELETE", "dak_source", sid, t["name"])
    return jsonify(ok=True)


def clean_dak(b, old=None):
    direction = s(b.get("direction")) or (old or {}).get("direction") or ""
    if direction not in DAK_DIRS:
        raise Err("Dak must be Inward or Outward")
    entry_date = no_future(parse_date(s(b.get("entry_date")) or today_s(), "Date received" if direction == "IN" else "Date dispatched"), "Date received" if direction == "IN" else "Date dispatched")
    reply_to = None
    if direction == "IN":
        dak_no = s(b.get("dak_no"))
        if not dak_no:
            raise Err("Dak / letter number is required")
        dak_date = no_future(parse_date(s(b.get("dak_date")), "Dak date"), "Dak date")
    else:                                   # outward: the register number is the dak number; the dispatch date is the letter date
        dak_no = (old or {}).get("dak_no") or ""
        dak_date = entry_date
        if int(b.get("reply_to_id") or 0):
            reply_to = int(b["reply_to_id"])
            ri = one("SELECT * FROM dak_entries WHERE id=? AND direction='IN'", (reply_to,))
            if not ri:
                raise Err("The inward dak (request number) selected for this reply was not found")
            ro = one("SELECT reg_no FROM dak_entries WHERE reply_to_id=? AND id<>? LIMIT 1", (reply_to, (old or {}).get("id") or 0))
            if ro:
                raise Err("%s already has a reply (%s); one inward dak can have only one outward dak" % (ri["reg_no"], ro["reg_no"]))
            if entry_date < ri["dak_date"]:
                raise Err("Dispatch date cannot be before the date of the inward dak (%s)" % ri["dak_date"])
    sid = int(b.get("source_id") or 0)
    sr = one("SELECT * FROM dak_sources WHERE id=?", (sid,))
    if not sr or (not sr["active"] and (not old or old.get("source_id") != sid)):
        raise Err("Select the office / source 'Sent to'" if direction == "OUT" else "Select the office / source 'Received from'")
    source = sr["name"]
    pid = int(b.get("ps_id") or 0)
    thana = ""
    if pid:
        p = one("SELECT * FROM police_stations WHERE id=?", (pid,))
        if not p or (not p["active"] and (not old or old.get("ps_id") != pid)):
            raise Err("Select a valid police station (thana)")
        thana = p["name"]
    tid = int(b.get("type_id") or 0)
    t = one("SELECT * FROM dak_types WHERE id=?", (tid,))
    if not t or (not t["active"] and (not old or old["type_id"] != tid)):
        raise Err("Select a dak type")
    subject = s(b.get("subject"))
    if not subject:
        raise Err("Description / subject is required")
    mobiles = []
    for part in re.split(r"[,;\n/]+", s(b.get("mobile"))):
        if s(part):
            m = clean_identifier("MOBILE", part)
            if m not in mobiles:
                mobiles.append(m)
    if len(mobiles) > 20:
        raise Err("Too many mobile numbers (maximum 20)")
    return dict(direction=direction, reply_to_id=reply_to, dak_no=dak_no[:120], dak_date=dak_date, entry_date=entry_date, source=source, source_id=sid, type_id=tid, ps_id=pid or None,
                subject=subject[:2000], related_to=s(b.get("related_to"))[:1000], mobile=", ".join(mobiles), thana=thana)


DAK_SQL = ("SELECT e.*, t.name type_name, cu.full_name created_name, au.full_name action_name, ri.reg_no reply_reg FROM dak_entries e JOIN dak_types t ON t.id=e.type_id "
           "LEFT JOIN users cu ON cu.id=e.created_by LEFT JOIN users au ON au.id=e.action_by LEFT JOIN dak_entries ri ON ri.id=e.reply_to_id")


def dak_next_reg(direction):
    yr = int(now_s()[:4])
    r = one("SELECT last FROM letter_counters WHERE ps_id=? AND year=?", (-1 if direction == "IN" else -2, yr))
    return "%s/%d/%04d" % (direction, yr, (r["last"] if r else 0) + 1)


def dak_reset_reply(inward_id, out_id):
    """The outward dak no longer replies to this inward dak: reset it to Pending (remarks NIL, no action date)."""
    if one("SELECT 1 FROM dak_entries WHERE reply_to_id=? AND id<>? LIMIT 1", (inward_id, out_id)):
        return                                          # another outward dak still replies to it
    inw = one("SELECT * FROM dak_entries WHERE id=?", (inward_id,))
    if not inw:
        return
    ex("UPDATE dak_entries SET action_id=(SELECT id FROM dak_actions WHERE is_pending=1), action_taken='', action_remarks='NIL', action_date='', action_by=NULL, updated_at=? WHERE id=?", (now_s(), inward_id))
    audit("DAK_ACTION", "dak", inward_id, "%s reset to Pending (reply link removed)" % inw["reg_no"])


def dak_apply_reply(inward_id, out_reg, out_date):
    """An outward dak was issued in reply to this inward dak: mark the inward dak 'Reply Sent' dated the dispatch date."""
    a = one("SELECT * FROM dak_actions WHERE lower(name)='reply sent'")
    aid = a["id"] if a else ex("INSERT INTO dak_actions(name,active,is_pending) VALUES('Reply Sent',1,0)").lastrowid
    inw = one("SELECT * FROM dak_entries WHERE id=?", (inward_id,))
    rem = inw["action_remarks"] or ""
    note = "Reply sent vide outward dak %s dated %s" % (out_reg, "%s-%s-%s" % (out_date[8:10], out_date[5:7], out_date[:4]))
    if out_reg in rem:                                  # same link edited again: refresh the line (dispatch date may have changed)
        rem = "\n".join(note if out_reg in ln else ln for ln in rem.split("\n"))
    else:
        rem = ("" if rem in ("", "NIL") else rem + "\n") + note
    ex("UPDATE dak_entries SET action_id=?, action_taken='Reply Sent', action_remarks=?, action_date=?, action_by=?, updated_at=? WHERE id=?",
       (aid, rem[:3000], out_date, g.user["id"], now_s(), inward_id))
    audit("DAK_ACTION", "dak", inward_id, "%s -> Reply Sent (outward %s)" % (inw["reg_no"], out_reg))


def dak_filter():
    a, where, args = request.args, ["1=1"], []
    if a.get("direction") in DAK_DIRS:
        where.append("e.direction=?"); args.append(a["direction"])
    if a.get("status") == "PENDING":
        where.append("COALESCE(e.action_taken,'')=''")
    elif a.get("status") == "DONE":
        where.append("COALESCE(e.action_taken,'')<>''")
    if a.get("type_id", "").isdigit():
        where.append("e.type_id=?"); args.append(int(a["type_id"]))
    if a.get("action_id", "").isdigit():
        where.append("e.action_id=?"); args.append(int(a["action_id"]))
    if a.get("source_id", "").isdigit():
        where.append("e.source_id=?"); args.append(int(a["source_id"]))
    if a.get("ps_id", "").isdigit():
        where.append("e.ps_id=?"); args.append(int(a["ps_id"]))
    if s(a.get("from")):
        where.append("e.entry_date>=?"); args.append(parse_date(s(a["from"]), "From date"))
    if s(a.get("to")):
        where.append("e.entry_date<=?"); args.append(parse_date(s(a["to"]), "To date"))
    t = s(a.get("q"))
    if t:
        like = "%" + t.replace("%", "").replace("_", "") + "%"
        where.append("(e.reg_no LIKE ? OR e.dak_no LIKE ? OR e.source LIKE ? OR e.subject LIKE ? OR e.related_to LIKE ? OR e.mobile LIKE ? OR e.thana LIKE ? OR e.action_taken LIKE ? OR e.action_remarks LIKE ?)")
        args += [like] * 9
    return " WHERE " + " AND ".join(where), args


@app.get("/api/dak")
@need("admin", "cyber")
def dak_list():
    w, args = dak_filter()
    items = q(DAK_SQL + w + " ORDER BY e.entry_date DESC, e.id DESC LIMIT 1000", args)
    cnt = one("SELECT COUNT(*) total, SUM(CASE WHEN COALESCE(e.action_taken,'')='' THEN 1 ELSE 0 END) pending FROM dak_entries e JOIN dak_types t ON t.id=e.type_id" + w, args)
    return jsonify(items=items, total=cnt["total"] or 0, pending=cnt["pending"] or 0)


@app.get("/api/dak/lookups")
@need("admin", "cyber")
def dak_lookups():
    return jsonify(types=q("SELECT id,name FROM dak_types WHERE active=1 ORDER BY name"),
                   sources=q("SELECT id,name FROM dak_sources WHERE active=1 ORDER BY name"),
                   actions=q("SELECT id,name,is_pending FROM dak_actions WHERE active=1 ORDER BY is_pending DESC, id"),
                   inwards=q("SELECT id,reg_no,dak_no,dak_date,source_id,type_id,related_to,mobile,ps_id,subject,source,(SELECT o.id FROM dak_entries o WHERE o.reply_to_id=dak_entries.id LIMIT 1) replied_by FROM dak_entries WHERE direction='IN' ORDER BY id DESC LIMIT 1000"),
                   next_reg=dict(IN=dak_next_reg("IN"), OUT=dak_next_reg("OUT")),
                   thanas=q("SELECT id,name FROM police_stations WHERE active=1 ORDER BY name"))


@app.get("/api/dak/export")
@need("admin", "cyber")
def dak_export():
    w, args = dak_filter()
    fmt = request.args.get("format", "xlsx")
    head = ["Register No", "Direction", "Dak / Letter No", "Dak Date", "Received / Dispatched On", "From / To (Office)", "Dak Type", "Description",
            "Related To", "Mobile Number(s)", "Thana", "Action Taken", "Action Remarks", "Action Date", "Status", "Entered By"]
    data = [[r["reg_no"], DAK_DIRS[r["direction"]], r["dak_no"], r["dak_date"], r["entry_date"], r["source"], r["type_name"], r["subject"], r["related_to"],
             r["mobile"], r["thana"], r["action_taken"] or "Pending", r["action_remarks"], r["action_date"], "Action taken" if r["action_taken"] else "Pending", r["created_name"]]
            for r in q(DAK_SQL + w + " ORDER BY e.entry_date, e.id", args)]
    audit("EXPORT", "export", None, "dak %s rows=%d" % (fmt, len(data)))
    data = [[safe_cell(c) for c in row] for row in data]
    fname = "dak_register_" + today_s()
    if fmt == "xlsx":
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Dak register"
        ws.append(head)
        for row in data:
            ws.append(row)
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = min(45, max(10, max(len(str(c.value or "")) for c in col[:60]) + 2))
        bio = io.BytesIO()
        wb.save(bio)
        return Response(bio.getvalue(), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": "attachment; filename=%s.xlsx" % fname})
    sio = io.StringIO()
    wr = csv.writer(sio)
    wr.writerow(head)
    wr.writerows(data)
    return Response("\ufeff" + sio.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=%s.csv" % fname})


def get_dak(did):
    r = one(DAK_SQL + " WHERE e.id=?", (did,))
    if not r:
        raise Err("Dak entry not found", 404)
    return r


@app.get("/api/dak/<int:did>")
@need("admin", "cyber")
def dak_get(did):
    r = get_dak(did)
    r["replies"] = q("SELECT id,reg_no,entry_date FROM dak_entries WHERE reply_to_id=? ORDER BY id", (did,)) if r["direction"] == "IN" else []
    return jsonify(r)


@app.post("/api/dak")
@need("admin", "cyber")
def dak_create():
    d = clean_dak(body())
    reg = dak_reg_no(d["direction"])
    if d["direction"] == "OUT":
        d["dak_no"] = reg
    cur = ex("INSERT INTO dak_entries(direction,reg_no,dak_no,dak_date,entry_date,source,source_id,ps_id,type_id,subject,related_to,mobile,thana,created_by,created_at,created_ip,updated_at,reply_to_id,action_id) "
             "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,(SELECT id FROM dak_actions WHERE is_pending=1))",
             (d["direction"], reg, d["dak_no"], d["dak_date"], d["entry_date"], d["source"], d["source_id"], d["ps_id"], d["type_id"], d["subject"], d["related_to"], d["mobile"], d["thana"],
              g.user["id"], now_s(), client_ip_full(), now_s(), d["reply_to_id"]))
    if d["reply_to_id"]:
        dak_apply_reply(d["reply_to_id"], reg, d["entry_date"])
    audit("DAK_CREATE", "dak", cur.lastrowid, "%s %s from/to %s" % (reg, d["dak_no"], d["source"]))
    return jsonify(id=cur.lastrowid, reg_no=reg)


@app.put("/api/dak/<int:did>")
@need("admin", "cyber")
def dak_update(did):
    old = get_dak(did)
    b = body()
    b["direction"] = old["direction"]            # inward / outward cannot be switched after the register number is issued
    d = clean_dak(b, old)
    ex("UPDATE dak_entries SET dak_no=?,dak_date=?,entry_date=?,source=?,source_id=?,ps_id=?,type_id=?,subject=?,related_to=?,mobile=?,thana=?,reply_to_id=?,updated_at=? WHERE id=?",
       (d["dak_no"], d["dak_date"], d["entry_date"], d["source"], d["source_id"], d["ps_id"], d["type_id"], d["subject"], d["related_to"], d["mobile"], d["thana"], d["reply_to_id"], now_s(), did))
    if old.get("reply_to_id") and old["reply_to_id"] != d["reply_to_id"]:
        dak_reset_reply(old["reply_to_id"], did)       # unlinked / re-linked: the earlier inward goes back to Pending
    if d["reply_to_id"]:
        dak_apply_reply(d["reply_to_id"], old["reg_no"], d["entry_date"])
    audit("DAK_UPDATE", "dak", did, old["reg_no"])
    return jsonify(ok=True)


@app.put("/api/dak/<int:did>/action")
@need("admin", "cyber")
def dak_action(did):
    old = get_dak(did)
    b = body()
    a = one("SELECT * FROM dak_actions WHERE id=?", (int(b.get("action_id") or 0),))
    if not a or (not a["active"] and old.get("action_id") != a["id"]):
        raise Err("Select the action taken")
    remarks = s(b.get("action_remarks"))[:3000]
    if a["is_pending"]:
        ex("UPDATE dak_entries SET action_id=?, action_taken='', action_remarks=?, action_date='', action_by=NULL, updated_at=? WHERE id=?", (a["id"], remarks, now_s(), did))
    else:
        ad = no_future(parse_date(s(b.get("action_date")) or today_s(), "Action date"), "Action date")
        if ad < old["dak_date"]:
            raise Err("Action date cannot be before the dak date")
        ex("UPDATE dak_entries SET action_id=?, action_taken=?, action_remarks=?, action_date=?, action_by=?, updated_at=? WHERE id=?",
           (a["id"], a["name"], remarks, ad, g.user["id"], now_s(), did))
    audit("DAK_ACTION", "dak", did, "%s -> %s" % (old["reg_no"], a["name"]))
    return jsonify(ok=True)




# ---------------------------------------------------------------- Cyber FIR register
CFIR_STATUS = {"PENDING": "Pending", "CHARGESHEETED": "Chargesheeted", "CLOSURE": "Closure"}


def cfir_refs(text, label):
    out = []
    for part in re.split(r"[,;\n]+", s(text)):
        v = s(part)
        if v:
            if len(v) > 60:
                raise Err("%s is too long: %s" % (label, v[:20] + "..."))
            if v.lower() not in [x.lower() for x in out]:
                out.append(v)
    if len(out) > 50:
        raise Err("Too many %s (maximum 50)" % label)
    return out


def clean_cfir(b, fid=None, old=None):
    pid = int(b.get("ps_id") or 0)
    p = one("SELECT * FROM police_stations WHERE id=?", (pid,))
    if not p or (not p["active"] and (not old or old["ps_id"] != pid)):
        raise Err("Select the police station")
    fir_date = no_future(parse_date(s(b.get("fir_date")), "FIR date"), "FIR date")
    ftid = int(b.get("type_id") or 0) or None
    if ftid:
        ft = one("SELECT * FROM cyber_fir_types WHERE id=?", (ftid,))
        if not ft or (not ft["active"] and (not old or old.get("type_id") != ftid)):
            raise Err("Select a valid FIR type")
    elif not b.get("_status_only"):
        raise Err("Select the FIR type")
    fir_no = s(b.get("fir_no"))
    if not fir_no:
        raise Err("FIR number is required")
    if one("SELECT 1 FROM cyber_firs WHERE ps_id=? AND lower(fir_no)=lower(?) AND substr(fir_date,1,4)=? AND id<>?", (pid, fir_no, fir_date[:4], fid or 0)):
        raise Err("This FIR (%s, %s, %s) is already entered" % (fir_no, p["name"], fir_date[:4]))
    sections = s(b.get("sections"))
    if not sections:
        raise Err("Sections of law are required")
    complainant = s(b.get("complainant"))          # optional
    mobile = s(b.get("mobile"))
    mobile = clean_identifier("MOBILE", mobile) if mobile else ""
    status = s(b.get("status")) or "PENDING"
    if status not in CFIR_STATUS:
        raise Err("FIR status must be Pending, Chargesheeted or Closure")
    sdate = ""
    if status != "PENDING":
        sdate = no_future(parse_date(s(b.get("status_date")), "Chargesheet / closure date"), "Chargesheet / closure date")
        if sdate < fir_date:
            raise Err("Chargesheet / closure date cannot be before the FIR date")
    return dict(ps_id=pid, type_id=ftid, fir_date=fir_date, fir_no=fir_no[:60], sections=sections[:300], complainant=complainant[:150], mobile=mobile, status=status, status_date=sdate, remarks=s(b.get("remarks"))[:2000],
                ezero=cfir_refs(b.get("ezero"), "E-Zero FIR number"), ncrp=cfir_refs(b.get("ncrp"), "NCRP acknowledgement number"))


def cfir_save_refs(fid, d):
    ex("DELETE FROM cyber_fir_refs WHERE fir_id=?", (fid,))
    for kind, key in (("EZERO", "ezero"), ("NCRP", "ncrp")):
        for v in d[key]:
            ex("INSERT INTO cyber_fir_refs(fir_id,kind,value) VALUES(?,?,?)", (fid, kind, v))


CFIR_SQL = ("SELECT f.*, p.name ps_name, "
            "(SELECT group_concat(value, char(10)) FROM cyber_fir_refs r WHERE r.fir_id=f.id AND r.kind='EZERO') ezero, "
            "(SELECT group_concat(value, char(10)) FROM cyber_fir_refs r WHERE r.fir_id=f.id AND r.kind='NCRP') ncrp, cu.full_name created_name, ft.name type_name "
            "FROM cyber_firs f JOIN police_stations p ON p.id=f.ps_id LEFT JOIN users cu ON cu.id=f.created_by LEFT JOIN cyber_fir_types ft ON ft.id=f.type_id")


def _cfir_type_name(b, tid=None):
    name = s(b.get("name"))
    if not name:
        raise Err("FIR type name is required")
    if one("SELECT 1 FROM cyber_fir_types WHERE lower(name)=lower(?) AND id<>?", (name, tid or 0)):
        raise Err("A FIR type with this name already exists")
    return name[:80]


@app.get("/api/cfir-types")
@need("admin", "cyber")
def cfir_types_list():
    return jsonify(q("SELECT t.*, (SELECT COUNT(*) FROM cyber_firs f WHERE f.type_id=t.id) used FROM cyber_fir_types t ORDER BY t.name"))


@app.post("/api/cfir-types")
@need("admin", "cyber")
def cfir_type_create():
    name = _cfir_type_name(body())
    cur = ex("INSERT INTO cyber_fir_types(name,active) VALUES(?,1)", (name,))
    audit("CFIRTYPE_CREATE", "cyber_fir_type", cur.lastrowid, name)
    return jsonify(id=cur.lastrowid)


@app.put("/api/cfir-types/<int:tid>")
@need("admin", "cyber")
def cfir_type_update(tid):
    if not one("SELECT 1 FROM cyber_fir_types WHERE id=?", (tid,)):
        raise Err("FIR type not found", 404)
    b = body()
    name = _cfir_type_name(b, tid)
    ex("UPDATE cyber_fir_types SET name=?, active=? WHERE id=?", (name, 1 if b.get("active", True) else 0, tid))
    audit("CFIRTYPE_UPDATE", "cyber_fir_type", tid, "%s active=%s" % (name, b.get("active", True)))
    return jsonify(ok=True)


@app.delete("/api/cfir-types/<int:tid>")
@need("admin", "cyber")
def cfir_type_delete(tid):
    t = one("SELECT * FROM cyber_fir_types WHERE id=?", (tid,))
    if not t:
        raise Err("FIR type not found", 404)
    n = one("SELECT COUNT(*) c FROM cyber_firs WHERE type_id=?", (tid,))["c"]
    if n:
        raise Err("Cannot delete: this FIR type is used in %d FIR%s. Mark it Inactive instead (history is kept)." % (n, "" if n == 1 else "s"))
    ex("DELETE FROM cyber_fir_types WHERE id=?", (tid,))
    audit("CFIRTYPE_DELETE", "cyber_fir_type", tid, t["name"])
    return jsonify(ok=True)


def cfir_filter():
    a, where, args = request.args, ["1=1"], []
    if a.get("ps_id", "").isdigit():
        where.append("f.ps_id=?"); args.append(int(a["ps_id"]))
    if a.get("status") in CFIR_STATUS:
        where.append("f.status=?"); args.append(a["status"])
    if a.get("type_id", "").isdigit():
        where.append("f.type_id=?"); args.append(int(a["type_id"]))
    if s(a.get("from")):
        where.append("f.fir_date>=?"); args.append(parse_date(s(a["from"]), "From date"))
    if s(a.get("to")):
        where.append("f.fir_date<=?"); args.append(parse_date(s(a["to"]), "To date"))
    t = s(a.get("q"))
    if t:
        like = "%" + t.replace("%", "").replace("_", "") + "%"
        where.append("(f.fir_no LIKE ? OR f.sections LIKE ? OR f.complainant LIKE ? OR f.mobile LIKE ? OR EXISTS(SELECT 1 FROM cyber_fir_refs r WHERE r.fir_id=f.id AND r.value LIKE ?))")
        args += [like] * 5
    return " WHERE " + " AND ".join(where), args


@app.get("/api/cfir")
@need("admin", "cyber")
def cfir_list():
    w, args = cfir_filter()
    items = q(CFIR_SQL + w + " ORDER BY f.fir_date DESC, f.id DESC LIMIT 1000", args)
    cnt = {r["status"]: r["c"] for r in q("SELECT f.status, COUNT(*) c FROM cyber_firs f" + w + " GROUP BY f.status", args)}
    return jsonify(items=items, total=sum(cnt.values()), counts=cnt)


@app.get("/api/cfir/lookups")
@need("admin", "cyber")
def cfir_lookups():
    return jsonify(thanas=q("SELECT id,name FROM police_stations WHERE active=1 ORDER BY name"), types=q("SELECT id,name FROM cyber_fir_types WHERE active=1 ORDER BY name"))


@app.get("/api/cfir/export")
@need("admin", "cyber")
def cfir_export():
    w, args = cfir_filter()
    fmt = request.args.get("format", "xlsx")
    head = ["Police Station", "FIR Date", "FIR Number", "FIR Type", "Sections of Law", "E-Zero FIR Number(s)", "NCRP Acknowledgement Number(s)", "Complainant Name", "Mobile Number",
            "FIR Status", "Chargesheet / Closure Date", "Remarks"]
    data = [[r["ps_name"], r["fir_date"], r["fir_no"], r["type_name"] or "", r["sections"], (r["ezero"] or "").replace("\n", ", "), (r["ncrp"] or "").replace("\n", ", "), r["complainant"], r["mobile"],
             CFIR_STATUS[r["status"]], r["status_date"], r["remarks"] or ""] for r in q(CFIR_SQL + w + " ORDER BY f.fir_date, f.id", args)]
    audit("EXPORT", "export", None, "cyber_fir %s rows=%d" % (fmt, len(data)))
    data = [[safe_cell(c) for c in row] for row in data]
    fname = "cyber_fir_register_" + today_s()
    if fmt == "xlsx":
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Cyber FIR"
        ws.append(head)
        for row in data:
            ws.append(row)
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = min(45, max(10, max(len(str(c.value or "")) for c in col[:60]) + 2))
        bio = io.BytesIO()
        wb.save(bio)
        return Response(bio.getvalue(), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": "attachment; filename=%s.xlsx" % fname})
    sio = io.StringIO()
    wr = csv.writer(sio)
    wr.writerow(head)
    wr.writerows(data)
    return Response("\ufeff" + sio.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=%s.csv" % fname})


def get_cfir(fid):
    r = one(CFIR_SQL + " WHERE f.id=?", (fid,))
    if not r:
        raise Err("Cyber FIR not found", 404)
    return r


@app.get("/api/cfir/<int:fid>")
@need("admin", "cyber")
def cfir_get(fid):
    return jsonify(get_cfir(fid))


@app.post("/api/cfir")
@need("admin", "cyber")
def cfir_create():
    d = clean_cfir(body())
    cur = ex("INSERT INTO cyber_firs(ps_id,fir_date,fir_no,sections,complainant,mobile,status,status_date,remarks,type_id,created_by,created_at,created_ip,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
             (d["ps_id"], d["fir_date"], d["fir_no"], d["sections"], d["complainant"], d["mobile"], d["status"], d["status_date"], d["remarks"], d["type_id"], g.user["id"], now_s(), client_ip_full(), now_s()))
    cfir_save_refs(cur.lastrowid, d)
    audit("CFIR_CREATE", "cyber_fir", cur.lastrowid, "FIR %s dt %s" % (d["fir_no"], d["fir_date"]))
    return jsonify(id=cur.lastrowid)


@app.put("/api/cfir/<int:fid>")
@need("admin", "cyber")
def cfir_update(fid):
    old = get_cfir(fid)
    d = clean_cfir(body(), fid, old)
    ex("UPDATE cyber_firs SET ps_id=?,fir_date=?,fir_no=?,sections=?,complainant=?,mobile=?,status=?,status_date=?,remarks=?,type_id=?,updated_at=? WHERE id=?",
       (d["ps_id"], d["fir_date"], d["fir_no"], d["sections"], d["complainant"], d["mobile"], d["status"], d["status_date"], d["remarks"], d["type_id"], now_s(), fid))
    cfir_save_refs(fid, d)
    audit("CFIR_UPDATE", "cyber_fir", fid, "FIR %s status %s" % (d["fir_no"], d["status"]))
    return jsonify(ok=True)


@app.put("/api/cfir/<int:fid>/status")
@need("admin", "cyber")
def cfir_status(fid):
    old = get_cfir(fid)
    b = body()
    b2 = dict(ps_id=old["ps_id"], fir_date=old["fir_date"], fir_no=old["fir_no"], sections=old["sections"], complainant=old["complainant"], mobile=old["mobile"],
              ezero=old["ezero"] or "", ncrp=old["ncrp"] or "", status=b.get("status"), status_date=b.get("status_date"), _status_only=True)
    d = clean_cfir(b2, fid, old)
    ex("UPDATE cyber_firs SET status=?, status_date=?, updated_at=? WHERE id=?", (d["status"], d["status_date"], now_s(), fid))
    audit("CFIR_STATUS", "cyber_fir", fid, "FIR %s %s -> %s %s" % (old["fir_no"], old["status"], d["status"], d["status_date"]))
    return jsonify(ok=True)


# ---------------------------------------------------------------- static
@app.get("/")
def index():
    html = open(os.path.join(app.static_folder, "index.html"), encoding="utf-8").read()
    for f in ("app.js", "style.css"):
        try: v = int(os.path.getmtime(os.path.join(app.static_folder, f)))
        except OSError: v = 0
        html = html.replace("/static/" + f + '"', "/static/%s?v=%d\"" % (f, v))
    return Response(html, mimetype="text/html")


init_db()


@app.post("/api/settings/test-otp-smtp")
@need("admin")
def test_otp_smtp():
    """Test the OTP mailbox: connect + TLS + login; with 'to' it also sends a short test mail."""
    st, to = settings(), s(body().get("to"))
    o = otp_settings(st)
    if not o["smtp_host"]:
        raise Err("Enter the OTP SMTP server first and save the settings")
    try:
        if to:
            if not EMAIL_RE.match(to):
                raise Err("Invalid test e-mail address")
            otp_send_mail(to, "Test mail - login OTP mailbox", "This is a test mail from the CDR Manager OTP mailbox. Login OTPs will be sent from this address.", st)
        else:
            srv = _smtp_open(o, "CDR_OTP_SMTP_PASSWORD")
            srv.quit()
    except Err:
        raise
    except Exception as e:
        audit("SETTINGS_TEST_OTP_SMTP", "settings", None, "FAILED: %s" % str(e)[:200])
        db().commit()
        raise Err("OTP SMTP test failed: %s" % str(e)[:300])
    audit("SETTINGS_TEST_OTP_SMTP", "settings", None, "ok" + (" (test mail to %s)" % to if to else ""))
    return jsonify(ok=True, message="OTP SMTP login OK" + (" - test mail sent to %s" % to if to else ""))


# ---------------------------------------------------------------- reply tracking: scan the inbox for the e-mail reference number
def _own_addrs(st):
    out = set()
    for k in ("smtp_from", "smtp_user", "imap_user", "cc_email"):
        for x in split_emails(st.get(k, "")):
            out.add(x.lower())
    return out


def _hdr(v):
    from email.header import decode_header, make_header
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:
        return v or ""


ACK_RE = re.compile(r"query\s+created\s+successfully|request\s+submitted\s+successfully", re.I)
_ACK_SEEN = set()                                   # keys of the acknowledgement mails already recognised (not read again)


def is_ack_text(text):
    """True for the automatic acknowledgement of the TSP portal ('Query Created Successfully' / 'Request submitted successfully'): not a reply."""
    return bool(ACK_RE.search(text or ""))


def inbox_find(M, ref, since, own, known=()):
    """Messages in the selected folder whose subject carries `ref`, that were not sent by our own mailbox and are not an automatic acknowledgement
    ('Query Created Successfully' / 'Request submitted successfully' in the body). Returns [{when, from, subject, uid, key}] oldest first; `key` is the
    Message-ID. Messages whose key is in `known` were handled earlier (their body is not read again)."""
    from email import message_from_bytes, policy
    from email.utils import parseaddr
    typ, data = M.uid("SEARCH", None, "SUBJECT", '"%s"' % ref)
    out = []
    if typ != "OK" or not data or not data[0]:
        return out
    pat = re.compile(r"(?<![A-Za-z0-9])%s(?![0-9])" % re.escape(ref), re.I)
    for uid in data[0].split()[:40]:
        typ, parts = M.uid("FETCH", uid, "(INTERNALDATE RFC822.SIZE BODY.PEEK[HEADER.FIELDS (FROM SUBJECT MESSAGE-ID)])")
        if typ != "OK" or not parts or not isinstance(parts[0], tuple):
            continue
        meta, raw = parts[0]
        msg = message_from_bytes(raw)
        subj, frm = _hdr(msg.get("Subject")), _hdr(msg.get("From"))
        addr = parseaddr(frm)[1].lower()
        if not pat.search(subj) or addr in own:
            continue
        tt = imaplib.Internaldate2tuple(meta if isinstance(meta, bytes) else meta.encode())
        when = datetime.fromtimestamp(time.mktime(tt)) if tt else datetime.now()
        if when < since:
            continue
        mid = (msg.get("Message-ID") or "").strip()
        key = mid[:200] if mid else "uid:%s:%s" % (ref, uid.decode() if isinstance(uid, bytes) else uid)
        if key in _ACK_SEEN:
            continue
        if key not in known:                               # an automatic acknowledgement of the TSP portal is not a reply
            sz = re.search(rb"RFC822\.SIZE (\d+)", meta if isinstance(meta, bytes) else meta.encode())
            if not sz or int(sz.group(1)) <= 250000:
                typ2, p2 = M.uid("FETCH", uid, "(BODY.PEEK[])")
                full = next((x[1] for x in (p2 or []) if isinstance(x, tuple)), None)
                if full:
                    try:
                        plain, _h = _body_text(message_from_bytes(full, policy=policy.default))
                    except Exception:
                        plain = ""
                    if is_ack_text(plain):
                        _ACK_SEEN.add(key)
                        continue
        out.append({"when": when, "from": frm[:200], "subject": subj[:300], "uid": uid, "key": key})
    out.sort(key=lambda x: x["when"])
    return out


# ---------------------------------------------------------------- Email Reply to PS (module, switched on / off in Settings)
# When on: for every TSP reply found in the inbox
#   - no attachment  -> the mail is forwarded to the e-mail address of the concerned police station and the e-mail is marked "Reply sent to PS" (forward date + time)
#   - attachment(s)  -> Request number and e-mail number are read from the subject, the files are saved in <folder>\<request no>\<e-mail ref>\ (created if missing)
#                       and the folder can be analysed with the CDR analyzer (email/cdr_analyzer) from the "TSP reply files" page.
REQ_NO_RE = re.compile(r"REQ-\d{4}-\d{5}")
EML_REF_RE = re.compile(r"EML-\d{4}-\d{1,8}")
ANALYZER_DIR = os.path.join(BASE_DIR, "email", "cdr_analyzer")


def reply_base(st):
    p = (st.get("reply_folder") or "").strip()
    return p if p else os.path.join(DATA_DIR, "TSP_Replies")


def _safe_name(n, default="file"):
    n = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", (n or "").strip()).strip(" .")
    return (n or default)[:120]


def _unique_path(folder, name):
    base, ext = os.path.splitext(name)
    p, i = os.path.join(folder, name), 1
    while os.path.exists(p):
        p = os.path.join(folder, "%s (%d)%s" % (base, i, ext)); i += 1
    return p


def mail_attachments(msg):
    """[(file name, bytes)] of the real attachments (small inline pictures of a signature are not counted)."""
    out = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        fn = part.get_filename()
        disp = (part.get_content_disposition() or "").lower()
        if not fn and disp != "attachment":
            continue
        try:
            data = part.get_payload(decode=True) or b""
        except Exception:
            continue
        if part.get_content_maintype() == "image" and disp != "attachment" and (part.get("Content-ID") or len(data) < 40000):
            continue                                              # logo / signature picture inside the text
        if not data:
            continue
        name = _hdr(fn) if fn else ("attachment_%d%s" % (len(out) + 1, mimetypes.guess_extension(part.get_content_type()) or ""))
        out.append((_safe_name(name), data))
    return out


def _body_text(msg):
    try:
        p = msg.get_body(preferencelist=("plain", "html"))
        if p is None:
            return "", ""
        t = p.get_content()
        return (t, "") if p.get_content_subtype() == "plain" else (to_text(t), t)
    except Exception:
        return "", ""


def reply_label(ref, part):
    """Name of the folder / report folder of a reply mail: the e-mail reference, with _m2, _m3 ... for the 2nd, 3rd ... reply mail of the same e-mail."""
    return _safe_name(ref or "reply") + ("_m%d" % part if (part or 1) > 1 else "")


def reply_part(con, email_id, key):
    """Number of the reply mail (1, 2, 3 ...) of an e-mail: the part of the row of this message, else the next free number."""
    row = con.execute("SELECT part FROM reply_files WHERE email_id=? AND msg_key=? AND msg_key<>''", (email_id, key or "")).fetchone()
    if row:
        return row["part"] or 1
    blank = con.execute("SELECT part FROM reply_files WHERE email_id=? AND COALESCE(msg_key,'')='' ORDER BY id LIMIT 1", (email_id,)).fetchone()
    if blank:                                                  # an older row without a message key is the first mail
        return blank["part"] or 1
    return (con.execute("SELECT COALESCE(MAX(part),0) m FROM reply_files WHERE email_id=?", (email_id,)).fetchone()["m"] or 0) + 1


def reply_record(con, e, action, folder="", files=None, detail="", mail_from="", key="", part=1):
    """Insert / update the reply_files row of ONE reply mail (matched by its Message-ID). Returns the row id."""
    old = con.execute("SELECT id,attempts FROM reply_files WHERE email_id=? AND msg_key=? AND msg_key<>''", (e["id"], key or "")).fetchone() if key else None
    if not old:
        old = con.execute("SELECT id,attempts FROM reply_files WHERE email_id=? AND COALESCE(msg_key,'')='' ORDER BY id LIMIT 1", (e["id"],)).fetchone()
    reqn = req_no(e["request_id"], (con.execute("SELECT created_at FROM requests WHERE id=?", (e["request_id"],)).fetchone() or {"created_at": ""})["created_at"])
    if old:
        con.execute("UPDATE reply_files SET action=?,folder=?,files=?,detail=?,attempts=?,created_at=?,mail_from=?,msg_key=COALESCE(NULLIF(?,''),msg_key) WHERE id=?",
                    (action, folder, json.dumps(files or []), detail[:500], (old["attempts"] or 0) + 1, now_s(), mail_from[:200], key or "", old["id"]))
        return old["id"]
    cur = con.execute("INSERT INTO reply_files(email_id,request_id,req_no,ref,action,folder,files,detail,attempts,created_at,mail_from,msg_key,part) VALUES(?,?,?,?,?,?,?,?,1,?,?,?,?)",
                      (e["id"], e["request_id"], reqn, e["ref"], action, folder, json.dumps(files or []), detail[:500], now_s(), mail_from[:200], key or "", part or 1))
    return cur.lastrowid


def reply_recipients(con, request_id):
    """(police station name, [PS e-mail ids], division name, [division e-mail ids]) of a request. The division e-mail is the one saved in
    Divisions; when that is blank the e-mail ids of the active division users are used."""
    r = con.execute("SELECT p.name ps_name,p.email ps_email,p.division_id,d.name div_name,d.email div_email FROM requests q JOIN police_stations p ON p.id=q.ps_id "
                    "LEFT JOIN divisions d ON d.id=p.division_id WHERE q.id=?", (request_id,)).fetchone()
    if not r:
        return "", [], "", []
    to = split_emails(r["ps_email"])
    cc = split_emails(r["div_email"])
    if not cc and r["division_id"]:
        for u in con.execute("SELECT email FROM users WHERE role='division' AND division_id=? AND active=1 AND COALESCE(email,'')<>''", (r["division_id"],)):
            cc += split_emails(u["email"])
    low = {x.lower() for x in to}
    out = []
    for x in cc:
        if x.lower() not in low and x.lower() not in {y.lower() for y in out}:
            out.append(x)
    return r["ps_name"] or "", to, r["div_name"] or "", out


def cc_missing(con, request_id):
    """Why no copy (Cc) goes to the division - text for the status line of the reply ('' when a copy goes)."""
    r = con.execute("SELECT p.name ps_name,p.email ps_email,p.division_id,d.name div_name,d.email div_email FROM requests q JOIN police_stations p ON p.id=q.ps_id "
                    "LEFT JOIN divisions d ON d.id=p.division_id WHERE q.id=?", (request_id,)).fetchone()
    if not r:
        return ""
    if not r["division_id"]:
        return "No copy sent: the police station %s has no Division (set it in Police Stations)." % r["ps_name"]
    if not split_emails(r["div_email"]):
        return "No copy sent: the Division %s has no e-mail id (add it in Divisions)." % r["div_name"]
    low = {x.lower() for x in split_emails(r["ps_email"])}
    if all(x.lower() in low for x in split_emails(r["div_email"])):
        return "No separate copy: the Division e-mail id is the same as the police station's."
    return ""


def reply_mail_note(con, fid, status, to, cc, msg, archived=None, arch_err=""):
    con.execute("UPDATE reply_files SET mail_status=?, mail_at=?, mail_to=?, mail_cc=?, mail_msg=?, archived=COALESCE(?,archived), archive_error=? WHERE id=?",
                (status, now_s(), ", ".join(to), ", ".join(cc), (msg or "")[:500], archived, (arch_err or "")[:300], fid))


def _send_and_archive(msg, sender, rcpts, st):
    """Send, then keep a copy in the server's archive (IMAP 'Sent' folder). Returns (archived 0/1, archive error text)."""
    smtp_send(msg, sender, rcpts, st)
    try:
        return (1 if imap_archive(msg.as_bytes(), st) else 0), ("" if st.get("imap_host") else "IMAP is not configured - no archive copy")
    except Exception as exc:
        return 0, ("%s: %s" % (type(exc).__name__, exc))[:300]


def _reply_mail(sender, to, cc, subject, text, html_body, files):
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = subject, sender, ", ".join(to)
    if cc:
        m["Cc"] = ", ".join(cc)
    m["Date"], m["Message-ID"] = formatdate(localtime=True), make_msgid()
    m.set_content(text)
    if html_body:
        m.add_alternative(html_body, subtype="html")
    for name, path in files:
        mt, _, stp = (mimetypes.guess_type(name)[0] or "application/octet-stream").partition("/")
        with open(path, "rb") as fh:
            m.add_attachment(fh.read(), maintype=mt, subtype=stp or "octet-stream", filename=name)
    return m


MAIL_SKIP_EXT = (".eml", ".msg")                 # mail files are never attached to the mail to the police station
ARCHIVE_EXT = (".zip", ".zipx", ".7z", ".rar", ".tar", ".tgz", ".gz", ".bz2", ".tbz", ".tbz2", ".xz", ".txz", ".z", ".lz", ".lzma", ".zst", ".cab", ".arj", ".lzh", ".lha", ".ace", ".iso",
               ".001", ".002", ".r00", ".r01")                                   # compressed / split-archive formats (the analyzer opens zip, 7z, rar, tar; the others go as received)
ATTACH_EXT = (".xlsx", ".xls", ".xlsm", ".xlsb", ".csv", ".txt", ".pdf") + ARCHIVE_EXT   # only these files go in the mail


def _walk_files(root):
    out = []
    for dp, _d, fs in os.walk(root):
        for fn in sorted(fs):
            if fn.startswith("~$") or fn.startswith(".") or fn.lower().endswith(MAIL_SKIP_EXT):
                continue
            out.append(os.path.join(dp, fn))
    return sorted(out)


MAX_SPLIT_PARTS = 60                        # a file needing more parts than this is not attached
REPLY_MAIL_LIMIT = 35 * 1024 * 1024        # raw bytes of attachments per mail (about 47 MB after e-mail encoding: the mail servers must allow it)
ANALYSABLE_EXT = (".csv", ".txt", ".xlsx", ".xls", ".xlsm", ".xlsb", ".gz", ".dat", ".tsv", ".zip", ".7z", ".rar", ".tar", ".tgz", ".bz2", ".tbz2", ".xz", ".txz")


def reply_batches(entries, tmp):
    """entries [(name, path, group)] -> ([[(name, path, group), ...] per mail], [names not attached]). Names are made unique. The files are packed in order into
    mails of at most REPLY_MAIL_LIMIT; a file bigger than that is zipped alone, and when even the zip is too big it is split into parts <name>.zip.001, .002 ...
    (each at most REPLY_MAIL_LIMIT, sent in separate mails; joined again with 7-Zip or 'copy /b'). Only a file needing more than MAX_SPLIT_PARTS parts is 'not attached'."""
    seen, named = set(), []
    for nm, p, grp in entries:
        base, ext = os.path.splitext(nm); k = 1
        while nm.lower() in seen:
            nm = "%s (%d)%s" % (base, k, ext); k += 1
        seen.add(nm.lower()); named.append((nm, p, grp))
    batches, cur, size, skipped = [], [], 0, []
    for nm, p, grp in named:
        sz = os.path.getsize(p)
        if sz > REPLY_MAIL_LIMIT:
            zp = os.path.join(tmp, nm + ".zip")
            with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
                z.write(p, nm)
            if os.path.getsize(zp) > REPLY_MAIL_LIMIT:
                if os.path.getsize(zp) > REPLY_MAIL_LIMIT * MAX_SPLIT_PARTS:
                    skipped.append(nm); continue
                parts, n_ = [], 0
                with open(zp, "rb") as src:
                    while True:
                        chunk = src.read(REPLY_MAIL_LIMIT)
                        if not chunk:
                            break
                        n_ += 1
                        pp = os.path.join(tmp, "%s.zip.%03d" % (nm, n_))
                        with open(pp, "wb") as dst:
                            dst.write(chunk)
                        parts.append(("%s.zip.%03d" % (nm, n_), pp))
                os.remove(zp)
                for pn, pp in parts:                                   # every part goes in a mail of its own (or with small files)
                    psz = os.path.getsize(pp)
                    if cur and size + psz > REPLY_MAIL_LIMIT:
                        batches.append(cur); cur, size = [], 0
                    cur.append((pn, pp, grp)); size += psz
                continue
            nm, p, sz = nm + ".zip", zp, os.path.getsize(zp)
        if cur and size + sz > REPLY_MAIL_LIMIT:
            batches.append(cur); cur, size = [], 0
        cur.append((nm, p, grp)); size += sz
    if cur:
        batches.append(cur)
    return batches, skipped


def _flat(p, root):
    return os.path.relpath(p, root).replace("\\", "/").replace("/", "_")


PW_LABEL = re.compile(r"(?i)\b(?:pass[\s_-]?words?|passwd|passcode|pass[\s_-]?key|pwd)\b")
PW_STOP = set("is are was the of for to and or not no a an in on at as by be being this that these those with from file files zip rar 7z archive attached attachment "
              "protected encrypted shared sent separately same below above following given mentioned provided kindly please required will you your our it its here there "
              "data details document documents excel sheet sheets reply email mail mobile number numbers cdr ipdr sdr caf imei request case pass".split())


def _pw_variants(w):
    out = []
    for v in (w, w.rstrip(".,;:"), w.strip("()[]{}"), w.strip("()[]{}").rstrip(".,;:")):
        if 3 <= len(v) <= 60 and v.lower() not in PW_STOP and v not in out:
            out.append(v)
    return out


def passwords_from_text(text):
    """Possible passwords in a mail text: the words after (and the word before) 'password' / 'pwd' / 'passcode', also over a line break, and the single word of a
    short mail that only carries the password. Wrong guesses cost nothing - they are tried one by one on the protected file."""
    out = []

    def add(w):
        for v in _pw_variants(w):
            if v not in out:
                out.append(v)
    text = text or ""
    for m in PW_LABEL.finditer(text):
        n = 0
        for t in re.findall(r"[^\s\"\u201c\u201d\u2018\u2019`<>|]+", text[m.end():m.end() + 160]):
            t = t.lstrip(":=-\u2013>")
            if not t or t.lower().strip(".,;:") in PW_STOP:
                continue
            add(t); n += 1
            if n >= 3:
                break
        bef = [t for t in re.findall(r"[^\s\"\u201c\u201d\u2018\u2019`<>|]+", text[max(0, m.start() - 80):m.start()]) if t.lower().strip(".,;:") not in PW_STOP]
        if bef:
            add(bef[-1])
    t = text.strip()
    if 0 < len(t) <= 120:                                  # a mail that only carries the password
        for ln in t.splitlines()[:3]:
            for w in ln.split():
                if 4 <= len(w) <= 40 and re.search(r"[0-9@#$%&*!]", w):
                    add(w)
    return out[:30]


def _all_text(msg):
    parts = [_hdr(msg.get("Subject"))]
    for p in msg.walk():
        try:
            if p.get_content_maintype() == "text" and not p.get_filename():
                t = p.get_content()
                parts.append(to_text(re.sub(r"(?i)</?(?:span|b|strong|i|em|u|font|a|code|mark|big|small)\b[^>]*>", " ", t)) if p.get_content_subtype() == "html" else t)
        except Exception:
            continue
    return "\n".join(parts)


def reply_passwords(msg):
    """Possible passwords of protected zip / 7z / rar files, taken from the subject and text (plain and HTML) of the TSP mail."""
    return passwords_from_text(_all_text(msg)) if msg is not None else []


def thread_passwords(st, ref, from_addr, since):
    """The password often comes in a second mail: look for the mails of the TSP in the inbox - with the e-mail reference in the subject, or from the same
    sender since `since` - and collect the passwords from their texts (small mails only). Never raises."""
    from email import message_from_bytes, policy
    out = []
    try:
        M = _imap_open(st)
    except Exception:
        return out
    try:
        M.select('"%s"' % ((st.get("imap_inbox") or "INBOX").strip() or "INBOX"), readonly=True)
        crit = [("SUBJECT", '"%s"' % ref)]
        if from_addr:
            crit.append(("FROM", '"%s"' % from_addr, "SINCE", since.strftime("%d-%b-%Y")))
        seen = set()
        for c in crit:
            typ, data = M.uid("SEARCH", None, *c)
            if typ != "OK" or not data or not data[0]:
                continue
            for uid in data[0].split()[-15:]:
                if uid in seen:
                    continue
                seen.add(uid)
                typ, parts = M.uid("FETCH", uid, "(RFC822.SIZE)")
                sz = re.search(rb"RFC822\.SIZE (\d+)", b" ".join(x if isinstance(x, bytes) else x[0] for x in (parts or []) if x))
                if typ != "OK" or not sz or int(sz.group(1)) > 300000:
                    continue
                typ, parts = M.uid("FETCH", uid, "(BODY.PEEK[])")
                raw = next((x[1] for x in (parts or []) if isinstance(x, tuple)), None)
                if typ == "OK" and raw:
                    for w in reply_passwords(message_from_bytes(raw, policy=policy.default)):
                        if w not in out:
                            out.append(w)
    except Exception:
        pass
    finally:
        try:
            M.logout()
        except Exception:
            pass
    return out[:40]


def _pw_file(f):
    return os.path.join(os.path.dirname(f["folder"]), _safe_name(f["ref"]) + "_mail_passwords.json")


def _pw_manual(f):
    try:
        with open(_pw_file(f), encoding="utf-8") as fh:
            return [x for x in json.load(fh) if isinstance(x, str)]
    except (OSError, ValueError):
        return []


def _pw_needed(f):
    """Names of the compressed files that could not be opened because of the password (from the analysis info file)."""
    try:
        with open(_info_path(f["folder"]), encoding="utf-8") as fh:
            return [x[0] for x in (json.load(fh).get("not_opened") or []) if "password" in str(x[1]).lower()]
    except (OSError, ValueError, IndexError, TypeError):
        return []


def _saved_mail(f):
    """The saved original TSP mail (<ref>_original_mail.eml next to the folder) as a message object, or None."""
    from email import message_from_bytes, policy
    try:
        d = os.path.dirname(f["folder"])
        cands = [x for x in os.listdir(d) if x.startswith(reply_label(f["ref"], f["part"]) + "_original_mail") and x.endswith(".eml")]
        if not cands:
            return None
        p = max((os.path.join(d, x) for x in cands), key=os.path.getmtime)
        with open(p, "rb") as fh:
            return message_from_bytes(fh.read(), policy=policy.default)
    except Exception:
        return None


_ANALYSIS_ACTIVE, _REPLY_INFLIGHT, _REPLY_LOCK = set(), set(), threading.Lock()
_ANALYSIS_SEM = threading.Semaphore(1)
RUN_SCRIPT = os.path.join(BASE_DIR, "email", "run_reply_analysis.py")


def _info_path(folder):
    return os.path.join(os.path.dirname(folder), os.path.basename(folder) + "_analysis_info.json")


def analysis_sync(con, fid, folder, out_dir, case, passwords):
    """Run the CDR analyzer on the folder (waits for it) and record the result in reply_files. Returns (ok, message)."""
    log = os.path.join(os.path.dirname(folder), os.path.basename(folder) + "_analysis_log.txt")
    with _ANALYSIS_SEM:
        _ANALYSIS_ACTIVE.add(fid)
        try:
            con.execute("UPDATE reply_files SET analysis_status='RUNNING', analysis_at=?, analysis_msg='' WHERE id=?", (now_s(), fid)); con.commit()
            if not os.path.exists(RUN_SCRIPT) or not os.path.exists(os.path.join(ANALYZER_DIR, "cdr_analyzer.py")):
                raise RuntimeError("the CDR analyzer is not installed in the project (email\\cdr_analyzer)")
            cmd = [_analyzer_python(), RUN_SCRIPT, folder, "--out", out_dir, "--info", _info_path(folder)]
            for k, v in case.items():
                if v:
                    cmd += ["--" + k, v]
            env = dict(os.environ, CDR_ARCHIVE_PASSWORDS=json.dumps(passwords or []), PYTHONIOENCODING="utf-8")
            with open(log, "w", encoding="utf-8", errors="replace") as lf:
                rc = subprocess.run(cmd, cwd=ANALYZER_DIR, stdout=lf, stderr=subprocess.STDOUT, timeout=3 * 3600, env=env,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
            tail = ""
            try:
                with open(log, encoding="utf-8", errors="replace") as lf:
                    tail = lf.read()[-400:]
            except OSError:
                pass
            ok_ = rc == 0 and bool(_walk_files(out_dir))
            msg = ("Reports saved in " + out_dir) if ok_ else ("exit code %s: %s" % (rc, tail.strip()[-300:]))
            if rc == 3:                                               # every file only says "no records / NIL"
                con.execute("UPDATE reply_files SET analysis_status='NONE', analysis_at=?, analysis_msg=? WHERE id=?", (now_s(), "all files have no data (NIL) - forwarded as received", fid)); con.commit()
                return False, "nil: all files have no data (NIL)"
        except Exception as exc:
            ok_, msg = False, ("%s: %s" % (type(exc).__name__, exc))[:300]
        finally:
            _ANALYSIS_ACTIVE.discard(fid)
        con.execute("UPDATE reply_files SET analysis_status=?, analysis_at=?, analysis_msg=? WHERE id=?", ("DONE" if ok_ else "ERROR", now_s(), msg, fid)); con.commit()
        return ok_, msg


def request_touch(con, rid, when):
    """A reply mail was forwarded: a request that is already final is updated with the date and time of this LAST forward (not a force closed one)."""
    con.execute("UPDATE requests SET final_at=? WHERE id=? AND final_at IS NOT NULL AND COALESCE(final_note,'') NOT LIKE 'Force closed%'", (when, rid))


def request_finalize(con, rid):
    """When every e-mail of the request has been sent, replied to by the TSP and the reply has gone to the police station, the request becomes COMPLETED."""
    r = con.execute("SELECT status,final_at FROM requests WHERE id=?", (rid,)).fetchone()
    if not r or r["status"] != "APPROVED" or r["final_at"]:
        return False
    rows = con.execute("SELECT status,ps_reply_date FROM email_log e WHERE request_id=? AND id=(SELECT MAX(id) FROM email_log WHERE request_id=e.request_id AND tsp_id=e.tsp_id AND kind=e.kind)", (rid,)).fetchall()
    if not rows or any(x["status"] != "SENT" or not x["ps_reply_date"] for x in rows):
        return False
    if con.execute("SELECT 1 FROM reply_files WHERE request_id=? AND action='SAVED' AND COALESCE(mail_status,'') NOT IN ('SENT','SKIPPED','MERGED') LIMIT 1", (rid,)).fetchone():
        return False                                             # a reply mail is still being analysed / mailed
    now = now_s()
    con.execute("UPDATE requests SET final_at=?, final_note=? WHERE id=?", (now, "All %d e-mail(s) of the request processed and the replies sent to the police station" % len(rows), rid))
    con.execute("INSERT INTO activity_log(ts,username,ip,action,entity,entity_id,detail) VALUES(?,?,?,?,?,?,?)",
                (now, "system", "server", "REQUEST_COMPLETED", "request", rid, "all %d e-mail(s) processed - request status final" % len(rows)))
    con.commit()
    return True


def select_processed(proc_files, inf):
    """Processed files to attach: when only ONE file of the TSP was processed, just its individual report (no consolidated workbook)."""
    ind = set((inf or {}).get("individual") or [])
    if proc_files and ind and (inf or {}).get("n_processed") == 1:
        sel = [x for x in proc_files if os.path.basename(x) in ind]
        if sel:
            return sel, True
    return proc_files, False


PART_RES = [re.compile(r"\bpart\s*[-:]?\s*(\d{1,3})\s*(?:/|of)\s*(\d{1,3})\b", re.I), re.compile(r"[\(\[]\s*(\d{1,3})\s*(?:/|of)\s*(\d{1,3})\s*[\)\]]", re.I)]


def parse_part(subject):
    """'Part 2/3', 'Part 2 of 3', '(2/3)' or '[2/3]' in the subject of a TSP mail -> (2, 3); (None, None) when the mail does not say."""
    for rx in PART_RES:
        m = rx.search(subject or "")
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if 1 <= a <= b <= 100:
                return a, b
    return None, None


SPLIT_VOL_RE = re.compile(r"^(.+)\.(\d{3})$")


def join_split_volumes(folder, parts_dir):
    """Split archives (name.zip.001, name.zip.002 ... - also when the TSP sent them in different mails) are joined into name.zip in the same folder; the parts are moved to
    parts_dir. Only complete sets (001 .. n without a gap) are joined. Returns the names of the joined files."""
    sets = {}
    for dp, _d, fs in os.walk(folder):
        for fn in fs:
            m = SPLIT_VOL_RE.match(fn)
            if m and m.group(1).lower().endswith(ARCHIVE_EXT) and os.path.splitext(m.group(1))[1].lower() not in (".001",):
                sets.setdefault((dp, m.group(1)), {})[int(m.group(2))] = os.path.join(dp, fn)
    joined = []
    for (dp, base), vols in sets.items():
        nums = sorted(vols)
        if len(nums) < 2 or nums != list(range(1, len(nums) + 1)):
            continue
        target = _unique_path(dp, base)
        with open(target, "wb") as out:
            for n in nums:
                with open(vols[n], "rb") as src:
                    shutil.copyfileobj(src, out, 1024 * 1024)
        os.makedirs(parts_dir, exist_ok=True)
        for n in nums:
            shutil.move(vols[n], _unique_path(parts_dir, os.path.basename(vols[n])))
        joined.append(os.path.basename(target))
    return joined


def merge_reply_group(con, grp):
    """The reply mails of ONE TSP e-mail that are waiting together (parts of a big reply): the files of the later mails are copied into the folder of the first one, so
    one analysis and one mail to the police station cover all of them. The later rows are marked MERGED. Returns the number of files copied."""
    prim, copied = grp[0], 0
    for x in grp[1:]:
        if x["folder"] and os.path.isdir(x["folder"]) and os.path.abspath(x["folder"]) != os.path.abspath(prim["folder"]):
            for dp, _d, fs in os.walk(x["folder"]):
                for fn in sorted(fs):
                    shutil.copy2(os.path.join(dp, fn), _unique_path(prim["folder"], fn))
                    copied += 1
        con.execute("UPDATE reply_files SET mail_status='MERGED', mail_at=?, mail_msg=? WHERE id=?",
                    (now_s(), "Combined with reply mail %d of this e-mail: analysed and mailed to the police station together" % (prim["part"] or 1), x["id"]))
    names = sorted(os.path.basename(p_) for p_ in _walk_files(prim["folder"]))
    con.execute("UPDATE reply_files SET files=?, detail=? WHERE id=?", (json.dumps(names), "%d reply mail(s) combined, %d file(s)" % (len(grp), len(names)), prim["id"]))
    con.commit()
    return copied


def _reply_job(fid):
    """Background job for ONE saved TSP reply with attachments: analyse the files (CDR analyzer), mail the output files to the police station with a copy
    to the division, keep a copy in the server archive, mark the e-mail 'Reply sent to PS' and complete the request when every e-mail is done."""
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        st = {r["key"]: r["value"] for r in con.execute("SELECT key,value FROM settings")}
        f = con.execute("SELECT * FROM reply_files WHERE id=?", (fid,)).fetchone()
        if not f or f["action"] != "SAVED" or f["mail_status"] == "SENT":
            return
        e = con.execute("SELECT * FROM email_log WHERE id=?", (f["email_id"],)).fetchone()
        rq = con.execute("SELECT q.*,p.name ps_name,p.district,t.name tsp_name FROM requests q JOIN police_stations p ON p.id=q.ps_id, tsps t WHERE q.id=? AND t.id=?",
                         (f["request_id"], e["tsp_id"])).fetchone()
        if rq["hide_ps"]:                                          # "Only Cyber Cell / Admin": nothing goes to the police station / division
            reply_mail_note(con, fid, "SKIPPED", [], [], "The request is hidden from the police station / division - no auto reply (the Cyber Cell can force close it)")
            con.commit()
            return
        # parts of a big TSP reply come in several mails: wait (setting 'wait for more parts') after the last one, then analyse and mail them together
        wmin = int(st.get("reply_wait_minutes") or 0) if str(st.get("reply_wait_minutes") or "0").isdigit() else 0
        grp = [dict(x) for x in con.execute("SELECT * FROM reply_files WHERE email_id=? AND action='SAVED' AND (id=? OR COALESCE(mail_status,'') IN ('','WAIT_PARTS')) ORDER BY id", (f["email_id"], fid))]
        if grp and grp[0]["id"] != fid:
            reply_job_start(grp[0]["id"])                          # the first mail of the group does the work for all (a new part may complete the set)
            return
        pre_note = ""
        if not any(x["no_wait"] for x in grp):
            try:
                last = max(datetime.strptime(x["created_at"], "%Y-%m-%d %H:%M:%S") for x in grp)
            except (TypeError, ValueError):
                last = datetime.now()
            hold, why = None, ""
            if grp and all(x["part_no"] and x["part_total"] for x in grp):          # the subject says 'Part i/n': wait until all n parts are in (1/1 = no wait)
                total = max(x["part_total"] for x in grp)
                have = {x["part_no"] for x in grp} | {x["part_no"] for x in con.execute("SELECT part_no FROM reply_files WHERE email_id=? AND part_total=? AND COALESCE(mail_status,'') IN ('SENT','MERGED')", (f["email_id"], total)) if x["part_no"]}
                missing = [i for i in range(1, total + 1) if i not in have]
                if missing:
                    fb = wmin if wmin > 0 else 30                  # a part that never comes: after this long the parts that are in are processed
                    hold = last + timedelta(minutes=fb)
                    why = "Waiting for part %s of %d (received: %s); all parts are processed together - at the latest %s" % (", ".join(map(str, missing)), total, ", ".join(map(str, sorted(have))), hold.strftime("%d-%m-%Y %H:%M"))
                    if datetime.now() >= hold:
                        pre_note = "Part %s of %d NOT received (waited %d minutes)" % (", ".join(map(str, missing)), total, fb)
                        hold = None
            elif wmin > 0:
                hold = last + timedelta(minutes=wmin)
                why = "Waiting for more parts of the TSP reply until %s (%d reply mail(s) so far)" % (hold.strftime("%d-%m-%Y %H:%M"), len(grp))
            if hold and datetime.now() < hold:
                for x in grp:
                    con.execute("UPDATE reply_files SET mail_status='WAIT_PARTS', mail_at=?, mail_msg=? WHERE id=?", (hold.strftime("%Y-%m-%d %H:%M:%S"), why + "; use Mail to PS to send now", x["id"]))
                con.commit()
                return
        try:
            if len(grp) > 1:
                merge_reply_group(con, grp)
                pre_note = ((pre_note + "; ") if pre_note else "") + "%d reply mails of the TSP combined" % len(grp)
            jn = join_split_volumes(f["folder"], os.path.join(os.path.dirname(f["folder"]), reply_label(f["ref"], f["part"]) + "_split_parts")) if os.path.isdir(f["folder"]) else []
            if jn:
                pre_note = (pre_note + "; " if pre_note else "") + "split parts joined: " + ", ".join(jn)
        except Exception as exc:
            pre_note = "combining the parts failed (%s)" % str(exc)[:100]
        f = con.execute("SELECT * FROM reply_files WHERE id=?", (fid,)).fetchone()
        con.execute("UPDATE reply_files SET mail_attempts=COALESCE(mail_attempts,0)+1 WHERE id=?", (fid,)); con.commit()
        try:
            if not os.path.isdir(f["folder"]):
                raise RuntimeError("the folder %s does not exist (moved or deleted)" % f["folder"])
            ps_name, to, div_name, cc = reply_recipients(con, f["request_id"])
            if not to:
                raise RuntimeError("the police station has no e-mail address (add it in Police Stations)")
            sender = st.get("smtp_from") or st.get("smtp_user")
            if not sender:
                raise RuntimeError("SMTP 'From' address is not configured")
            orig = _saved_mail(f)
            from_ = _hdr(orig.get("From")) if orig is not None else (f["mail_from"] or "")
            out_dir = os.path.join(os.path.dirname(f["folder"]), reply_label(f["ref"], f["part"]) + "_CDR_Reports")
            note = pre_note
            raw_all = _walk_files(f["folder"])
            raw_files = [x for x in raw_all if x.lower().endswith(ATTACH_EXT)]
            other_files = [os.path.basename(x) for x in raw_all if x not in raw_files]          # pictures, html ... stay in the folder
            if not raw_files:
                raise RuntimeError("there is no Excel / PDF / zip file to send")
            can = [x for x in raw_files if x.lower().endswith(ANALYSABLE_EXT)]
            not_proc = [os.path.basename(x) for x in raw_files if x not in can]              # e.g. PDF: forwarded as received, never processed
            proc_files = []
            if f["mail_mode"] == "ORIGINAL":
                note = (pre_note + "; " if pre_note else "") + "sent as received (original files)"
            elif not can:
                note = (pre_note + "; " if pre_note else "") + "none of the files is of a type that can be analysed - forwarded as received"
                con.execute("UPDATE reply_files SET analysis_status='NONE', analysis_at=?, analysis_msg=? WHERE id=?", (now_s(), "no file to analyse (e.g. PDF) - forwarded as received", fid)); con.commit()
            else:
                case_ = {"case": rq["crime_no"], "ps": rq["ps_name"], "district": rq["district"] or ""}
                ok_ = f["analysis_status"] == "DONE" and bool(_walk_files(out_dir))
                if not ok_:
                    pw = _pw_manual(f) + [x for x in reply_passwords(orig) if x not in _pw_manual(f)]
                    ok_, amsg = analysis_sync(con, fid, f["folder"], out_dir, case_, pw)
                    if _pw_needed(f):                                # protected file: look for the password in the other mails of the TSP
                        try:
                            since = datetime.strptime(f["created_at"], "%Y-%m-%d %H:%M:%S") - timedelta(days=2)
                        except (TypeError, ValueError):
                            since = datetime.now() - timedelta(days=3)
                        new_pw = [x for x in thread_passwords(st, f["ref"], parseaddr(from_ or "")[1], since) if x not in pw]
                        if new_pw:
                            ok_, amsg = analysis_sync(con, fid, f["folder"], out_dir, case_, pw + new_pw)
                    if not ok_:
                        note = (pre_note + "; " if pre_note else "") + ("all the files contain no data (NIL) - forwarded as received" if amsg.startswith("nil:")
                                else "automatic analysis was not possible (%s) - the files are sent as received" % amsg[:150])
                need = _pw_needed(f)
                try:
                    age_h = (datetime.now() - datetime.strptime(f["created_at"], "%Y-%m-%d %H:%M:%S")).total_seconds() / 3600
                except (TypeError, ValueError):
                    age_h = 99
                if need and age_h < 24:                              # hold the mail: the password may still come (another mail) or be typed in
                    con.execute("UPDATE reply_files SET analysis_status='PASSWORD', analysis_msg=?, mail_attempts=MAX(COALESCE(mail_attempts,1)-1,0) WHERE id=?",
                                ("Password needed for " + ", ".join(need), fid))
                    reply_mail_note(con, fid, "WAIT_PASSWORD", [], [], "Password needed for %s - looked for in the later mails of the TSP every few minutes; enter it with the Password button. "
                                    "Sent as received after 24 hours." % ", ".join(need))
                    con.commit()
                    return
                if need:
                    note = ("the password of %s was not found - sent as received" % ", ".join(need)) + ("; " + note if note else "")
                if ok_:
                    proc_files = _walk_files(out_dir)
            nil_names, unread, inf = [], [], {}
            try:
                with open(_info_path(f["folder"]), encoding="utf-8") as fh:
                    inf = json.load(fh)
                nil_names, unread = inf.get("nil") or [], [x[0] for x in (inf.get("skipped") or [])] + [x[0] for x in (inf.get("not_opened") or [])]
            except (OSError, ValueError):
                pass
            use_orig = not proc_files
            proc_files, single = select_processed([x for x in proc_files if x.lower().endswith(ATTACH_EXT)], inf)
            if single:
                note = ("only one file was processed - only its individual report is attached" + ("; " + note if note else ""))
            use_orig = not proc_files
            entries = [(_flat(x, f["folder"]), x, "original") for x in raw_files] + [(_flat(x, out_dir), x, "processed") for x in proc_files]
            files = raw_files + proc_files
            done = set(json.loads(f["mail_files"] or "[]"))                 # parts already mailed by an earlier attempt are not sent again
            tmp = tempfile.mkdtemp(prefix="reply_mail_")
            try:
                batches, skipped = reply_batches(entries, tmp)
                n = len(batches)
                subj0 = (_hdr(orig.get("Subject")) if orig is not None else "") or ("%s - %s" % (f["ref"], f["req_no"]))
                from_ = _hdr(orig.get("From")) if orig is not None else (f["mail_from"] or "")
                plain, _h = _body_text(orig) if orig is not None else ("", "")
                arch_all, arch_err = 1, ""
                for i, b in enumerate(batches, 1):
                    key = "|".join(x[0] for x in b)
                    if key in done:
                        continue
                    og, pr = [x[0] for x in b if x[2] == "original"], [x[0] for x in b if x[2] == "processed"]
                    lines = ["Reply of the TSP %s received for e-mail %s (%s), case %s, %s." % (rq["tsp_name"], f["ref"], f["req_no"], rq["crime_no"], ps_name)
                             + (" (mail %d of %d)" % (i, n) if n > 1 else ""), ""]
                    if og:
                        lines += ["Original files, as received from the TSP:"] + ["  - " + x for x in og] + [""]
                    if pr:
                        lines += ["Processed files (CDR analysis - consolidated and individual reports):"] + ["  - " + x for x in pr] + [""]
                    if i == 1 and nil_names:
                        lines += ["Files with NIL / no data (operator found no records) - forwarded as received: " + ", ".join(nil_names), ""]
                    if i == 1 and unread:
                        lines += ["Files that could not be processed - forwarded as received: " + ", ".join(unread), ""]
                    if i == 1 and not_proc:
                        lines += ["Not processed - forwarded as received: " + ", ".join(not_proc), ""]
                    if i == 1 and proc_files:
                        lines += ["The files that were skipped are also listed, with the reason, in the sheet 'Skipped_Files' of the consolidated report.", ""]
                    if i == 1 and other_files:
                        lines += ["Other files of the TSP mail (not Excel / PDF / zip) are not attached, they are kept in %s: %s" % (f["folder"], ", ".join(other_files)), ""]
                    split_names = [x[0] for x in b if re.search(r"\.zip\.\d{3}$", x[0])]
                    if split_names:
                        lines += ["A file was too large for one e-mail and has been split into parts (%s). Keep ALL the parts (.001, .002 ...) of a file in one folder, then open the FIRST part (.001) "
                                  "with 7-Zip (or on Windows: copy /b name.zip.001+name.zip.002 name.zip, then open name.zip)." % ", ".join(split_names), ""]
                    if skipped and i == n:
                        lines += ["Not attached (too large for e-mail, kept in %s): %s" % (f["folder"], ", ".join(skipped)), ""]
                    if note:
                        lines += ["Note: " + note, ""]
                    lines += ["TSP mail - From: %s | Subject: %s" % (from_, subj0), "", plain or ""]
                    text = "\n".join(lines)
                    m = _reply_mail(sender, to, cc, "%s - %s%s" % (subj0, "Original files" if use_orig else "Original files and CDR Analysis Reports", " (part %d/%d)" % (i, n) if n > 1 else ""),
                                    text, None, [(x[0], x[1]) for x in b])
                    a_, e_ = _send_and_archive(m, sender, to + cc, st)
                    arch_all, arch_err = min(arch_all, a_), (arch_err or e_)
                    done.add(key)
                    con.execute("UPDATE reply_files SET mail_files=? WHERE id=?", (json.dumps(sorted(done)), fid)); con.commit()
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            now = now_s()
            con.execute("UPDATE email_log SET ps_reply_date=?, ps_reply_note=?, ps_reply_by=NULL, ps_reply_at=? WHERE id=?",
                        (now[:10], ("Mailed automatically to %s%s" % (", ".join(to), (" (copy: %s)" % ", ".join(cc)) if cc else ""))[:300], now, e["id"]))
            request_touch(con, f["request_id"], now)
            reply_mail_note(con, fid, "SENT", to, cc, ("%d mail(s) sent with %d file(s). %s%s" % (n, len(files), note, "" if cc else " " + cc_missing(con, f["request_id"]))).strip(), arch_all, arch_err)
            con.execute("INSERT INTO activity_log(ts,username,ip,action,entity,entity_id,detail) VALUES(?,?,?,?,?,?,?)",
                        (now, "system", "server", "PS_REPLY_AUTO", "request", f["request_id"], "ref=%s %d file(s) mailed to %s, copy to %s" % (f["ref"], len(files), ", ".join(to), ", ".join(cc) or "-")))
            con.commit()
            request_finalize(con, f["request_id"])
        except Exception as exc:
            reply_mail_note(con, fid, "ERROR", [], [], ("%s: %s" % (type(exc).__name__, exc))[:300])
            con.commit()
    finally:
        with _REPLY_LOCK:
            _REPLY_INFLIGHT.discard(fid)
        try:
            con.close()
        except Exception:
            pass


def reply_job_start(fid):
    with _REPLY_LOCK:
        if fid in _REPLY_INFLIGHT:
            return False
        _REPLY_INFLIGHT.add(fid)
    threading.Thread(target=_reply_job, args=(fid,), daemon=True).start()
    return True


def reply_jobs_kick(con, st):
    """Start (or restart) the mail job of every saved reply that has not been mailed yet. A reply that waits for a password is looked at again every 10 minutes."""
    try:                                                   # repair: a reply that was mailed but whose e-mail / request status was not updated (e.g. the server stopped in between)
        for r in con.execute("SELECT f.email_id,f.request_id,f.mail_to,f.mail_cc,f.mail_at FROM reply_files f JOIN email_log e ON e.id=f.email_id WHERE f.mail_status='SENT' AND e.ps_reply_date IS NULL").fetchall():
            con.execute("UPDATE email_log SET ps_reply_date=?, ps_reply_note=?, ps_reply_by=NULL, ps_reply_at=? WHERE id=? AND ps_reply_date IS NULL",
                        ((r["mail_at"] or now_s())[:10], ("Mailed automatically to %s%s" % (r["mail_to"] or "", (" (copy: %s)" % r["mail_cc"]) if r["mail_cc"] else ""))[:300], r["mail_at"] or now_s(), r["email_id"]))
        con.commit()
        if (st.get("reply_to_ps") or "0") == "1":
            for r in con.execute("SELECT DISTINCT f.request_id FROM reply_files f JOIN requests q ON q.id=f.request_id WHERE f.mail_status='SENT' AND q.status='APPROVED' AND q.final_at IS NULL").fetchall():
                request_finalize(con, r["request_id"])
    except Exception:
        pass
    if (st.get("reply_to_ps") or "0") != "1":
        return 0
    n = 0
    cutoff = (datetime.now() - timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
    running = ",".join(str(int(x)) for x in _ANALYSIS_ACTIVE) or "0"
    sql = ("SELECT id FROM reply_files WHERE action='SAVED' AND COALESCE(mail_status,'') NOT IN ('SENT','SKIPPED','MERGED') AND COALESCE(mail_attempts,0)<5 "
           "AND request_id IN (SELECT id FROM requests WHERE COALESCE(hide_ps,0)=0) "
           "AND (COALESCE(mail_status,'')<>'WAIT_PASSWORD' OR COALESCE(mail_at,'')<=?) AND (COALESCE(mail_status,'')<>'WAIT_PARTS' OR COALESCE(mail_at,'')<=?) "
           "AND (COALESCE(analysis_status,'')<>'RUNNING' OR id NOT IN (%s)) ORDER BY id LIMIT 50" % running)
    for r in con.execute(sql, (cutoff, now_s())).fetchall():
        if r["id"] in _REPLY_INFLIGHT:
            continue
        con.execute("UPDATE reply_files SET mail_status='', mail_msg='retrying' WHERE id=?", (r["id"],)); con.commit()     # shown as "in progress" until the job ends
        n += 1 if reply_job_start(r["id"]) else 0
    return n


def reply_process(con, st, M, e, f):
    """Handle ONE TSP reply (found message f in the open inbox M) for email row e. Returns "FORWARDED" / "SAVED" / "ERROR".
    The mail is forwarded to the police station (copy to the division) - as it is when it has no attachment, with the analysed output files when it has."""
    from email import message_from_bytes, policy
    try:
        typ, parts = M.uid("FETCH", f["uid"], "(BODY.PEEK[])")
        raw = next((p[1] for p in (parts or []) if isinstance(p, tuple)), None)
        if typ != "OK" or not raw:
            raise RuntimeError("the reply could not be read from the inbox")
        msg = message_from_bytes(raw, policy=policy.default)
        atts = mail_attachments(msg)
        subj = f["subject"] or ""
        rq = con.execute("SELECT created_at,ps_id FROM requests WHERE id=?", (e["request_id"],)).fetchone()
        reqn = (REQ_NO_RE.search(subj) or [None])[0] or req_no(e["request_id"], rq["created_at"])
        ref = (EML_REF_RE.search(subj) or [None])[0] or e["ref"]
        if con.execute("SELECT COALESCE(hide_ps,0) h FROM requests WHERE id=?", (e["request_id"],)).fetchone()["h"]:
            return "SKIPPED"                                       # hidden from the police station / division: no auto reply
        key = f.get("key", "")
        part = reply_part(con, e["id"], key)
        label = reply_label(ref, part)
        if atts:
            folder = os.path.join(reply_base(st), _safe_name(reqn), label)
            os.makedirs(folder, exist_ok=True)                      # created only when it does not exist yet
            names = []
            for name, data in atts:
                p = _unique_path(folder, name)
                with open(p, "wb") as fh:
                    fh.write(data)
                names.append(os.path.basename(p))
            with open(_unique_path(os.path.dirname(folder), label + "_original_mail.eml"), "wb") as fh:
                fh.write(raw)
            fid = reply_record(con, e, "SAVED", folder, names, "%d attachment(s) saved" % len(names), f["from"], key, part)
            con.execute("INSERT INTO activity_log(ts,username,ip,action,entity,entity_id,detail) VALUES(?,?,?,?,?,?,?)",
                        (now_s(), "system", "server", "REPLY_FILES_SAVED", "request", e["request_id"], "ref=%s %d file(s) -> %s" % (ref, len(names), folder)))
            con.commit()
            pn, pt = parse_part(f.get("subject", ""))
            con.execute("UPDATE reply_files SET part_no=?, part_total=? WHERE id=?", (pn, pt, fid)); con.commit()
            if f.get("nowait"):
                con.execute("UPDATE reply_files SET no_wait=1 WHERE id=?", (fid,)); con.commit()
            if not f.get("defer"):
                reply_job_start(fid)                                 # analyse + mail to the police station / division in the background
            return "SAVED"
        ps_name, to, div_name, cc = reply_recipients(con, e["request_id"])
        if not to:
            raise RuntimeError("the police station has no e-mail address (add it in Police Stations)")
        sender = st.get("smtp_from") or st.get("smtp_user")
        if not sender:
            raise RuntimeError("SMTP 'From' address is not configured")
        plain, html_ = _body_text(msg)
        head = ("Reply of the TSP received on %s for e-mail %s (%s), forwarded to %s.\n\n---------- Forwarded message ----------\nFrom: %s\nDate: %s\nSubject: %s\n\n"
                % (f["when"].strftime("%d-%m-%Y %H:%M:%S"), ref, reqn, ps_name, _hdr(msg.get("From")), _hdr(msg.get("Date")), subj))
        out = _reply_mail(sender, to, cc, "Fwd: " + subj, head + (plain or "(no text)"),
                          ("<pre style='font-family:inherit'>%s</pre><hr>%s" % (html.escape(head), html_)) if html_ else None, [])
        arch, aerr = _send_and_archive(out, sender, to + cc, st)
        now = now_s()
        con.execute("UPDATE email_log SET ps_reply_date=?, ps_reply_note=?, ps_reply_by=NULL, ps_reply_at=? WHERE id=?",
                    (now[:10], ("Forwarded automatically to %s%s" % (", ".join(to), (" (copy: %s)" % ", ".join(cc)) if cc else ""))[:300], now, e["id"]))
        request_touch(con, e["request_id"], now)
        fid = reply_record(con, e, "FORWARDED", "", [], "Forwarded to %s%s" % (", ".join(to), (", copy to %s" % ", ".join(cc)) if cc else ""), f["from"], f.get("key", ""), part)
        reply_mail_note(con, fid, "SENT", to, cc, ("Forwarded without attachment. " + ("" if cc else cc_missing(con, e["request_id"]))).strip(), arch, aerr)
        con.execute("INSERT INTO activity_log(ts,username,ip,action,entity,entity_id,detail) VALUES(?,?,?,?,?,?,?)",
                    (now, "system", "server", "PS_REPLY_AUTO", "request", e["request_id"], "ref=%s forwarded to %s, copy to %s" % (ref, ", ".join(to), ", ".join(cc) or "-")))
        con.commit()
        request_finalize(con, e["request_id"])
        return "FORWARDED"
    except Exception as exc:
        reply_record(con, e, "ERROR", "", [], ("%s: %s" % (type(exc).__name__, exc))[:300], (f or {}).get("from", ""), (f or {}).get("key", ""),
                     reply_part(con, e["id"], (f or {}).get("key", "")))
        con.commit()
        return "ERROR"


def reply_candidates(con, st, only_request=None):
    """TSP replies marked automatically after the module was switched on whose mail has not been handled yet (or failed earlier)."""
    if (st.get("reply_to_ps") or "0") != "1":
        return []
    sql = ("SELECT e.id,e.ref,e.request_id,e.tsp_id,e.sent_at FROM tsp_replies p JOIN email_log e ON e.id=p.email_id JOIN requests r ON r.id=e.request_id "
           "WHERE p.source='AUTO' AND r.status='APPROVED' AND COALESCE(r.hide_ps,0)=0 AND p.marked_at>=? AND e.ps_reply_date IS NULL "
           "AND NOT EXISTS(SELECT 1 FROM reply_files f WHERE f.email_id=e.id AND (f.action<>'ERROR' OR f.attempts>=20))")
    args = [st.get("reply_ps_since") or "9999"]
    if only_request:
        sql += " AND e.request_id=?"; args.append(only_request)
    return [dict(x) for x in con.execute(sql + " ORDER BY e.id LIMIT 100", args)]


def reply_candidates_period(con, only_request, period):
    """Replies already received (marked automatically or by hand) whose date is in the period and that have not been forwarded to the police station
    / division yet - also the ones that arrived before the module was switched on."""
    d1, d2 = (period[0] or "0000-01-01"), (period[1] or "9999-12-31")
    sql = ("SELECT e.id,e.ref,e.request_id,e.tsp_id,e.sent_at FROM tsp_replies p JOIN email_log e ON e.id=p.email_id JOIN requests r ON r.id=e.request_id "
           "WHERE r.status='APPROVED' AND COALESCE(r.hide_ps,0)=0 AND e.ps_reply_date IS NULL AND p.received_date BETWEEN ? AND ? "
           "AND NOT EXISTS(SELECT 1 FROM reply_files f WHERE f.email_id=e.id AND (f.action<>'ERROR' OR f.attempts>=20))")
    args = [d1, d2]
    if only_request:
        sql += " AND e.request_id=?"; args.append(only_request)
    return [dict(x) for x in con.execute(sql + " ORDER BY e.id LIMIT 300", args)]


def reply_known_keys(con, email_id):
    """Message-IDs of the TSP mails of an e-mail that were handled already (a mail that failed and is still retried is not 'known')."""
    return {r["msg_key"] for r in con.execute("SELECT msg_key FROM reply_files WHERE email_id=? AND COALESCE(msg_key,'')<>'' AND NOT (action='ERROR' AND attempts<20)", (email_id,))}


def reply_process_new(con, st, M, e, found, res=None, nowait=False):
    """Handle EVERY reply mail of the e-mail that has not been handled yet (one TSP e-mail can get several reply mails; each one is forwarded to the police
    station). Oldest first. Returns the list of results ("FORWARDED" / "SAVED" / "ERROR" / "SKIPPED")."""
    rows = con.execute("SELECT id,msg_key,action FROM reply_files WHERE email_id=? ORDER BY id", (e["id"],)).fetchall()
    known = reply_known_keys(con, e["id"])
    new = [m for m in found if m["key"] not in known]
    blank = [r for r in rows if not r["msg_key"]]
    if blank and new and blank[0]["action"] != "ERROR":          # a row from before the mails were told apart: it is the oldest mail
        con.execute("UPDATE reply_files SET msg_key=? WHERE id=?", (new[0]["key"], blank[0]["id"]))
        con.commit()
        new = new[1:]
    out, keys = [], []
    for m in new:                                                # all mails are saved first, then the jobs start: the parts of one reply are analysed together
        r_ = reply_process(con, st, M, e, dict(m, defer=True, nowait=nowait))
        keys.append(m["key"])
        out.append(r_)
        if res is not None:
            res["forwarded"] = res.get("forwarded", 0) + (r_ == "FORWARDED")
            res["saved"] = res.get("saved", 0) + (r_ == "SAVED")
            res["failed"] = res.get("failed", 0) + (r_ == "ERROR")
    for r in con.execute("SELECT id FROM reply_files WHERE email_id=? AND action='SAVED' AND msg_key IN (%s) AND COALESCE(mail_status,'') NOT IN ('SENT','SKIPPED','MERGED') ORDER BY id" % ",".join("?" * len(keys)),
                         [e["id"]] + keys).fetchall() if keys else []:
        reply_job_start(r["id"])
    return out


def reply_followups(con, only_request=None):
    """E-mails whose reply was handled in the last 15 days: more reply mails of the same e-mail can still arrive and each one is forwarded."""
    cutoff = (datetime.now() - timedelta(days=15)).strftime("%Y-%m-%d %H:%M:%S")
    sql = ("SELECT DISTINCT e.id,e.ref,e.request_id,e.tsp_id,e.sent_at FROM reply_files f JOIN email_log e ON e.id=f.email_id JOIN requests r ON r.id=e.request_id "
           "WHERE r.status='APPROVED' AND COALESCE(r.hide_ps,0)=0 AND (r.final_at IS NULL OR COALESCE(r.final_note,'') NOT LIKE 'Force closed%') "
           "AND (f.action IN ('SAVED','FORWARDED') OR (f.action='ERROR' AND f.attempts<20)) AND f.created_at>=?")
    args = [cutoff]
    if only_request:
        sql += " AND e.request_id=?"; args.append(only_request)
    return [dict(x) for x in con.execute(sql + " ORDER BY e.id LIMIT 150", args)]


def inbox_scan(con, only_request=None, period=None):
    """Look in the inbox of the configured mailbox for replies to the TSP notices (matched by the e-mail reference number in the subject) and mark
    the TSP reply with the date and time of the first reply. Safe to call from a thread (uses its own connection `con`). Returns a summary dict."""
    st = {r["key"]: r["value"] for r in con.execute("SELECT key,value FROM settings")}
    res = {"checked": 0, "matched": 0, "error": ""}
    if not st.get("imap_host"):
        res["error"] = "IMAP is not configured"
        return res
    sql = ("SELECT e.id,e.ref,e.request_id,e.tsp_id,e.sent_at FROM email_log e JOIN requests r ON r.id=e.request_id "
           "WHERE e.status='SENT' AND e.ref<>'' AND r.status='APPROVED' AND e.sent_at>=date('now','-120 days') "
           "AND NOT EXISTS(SELECT 1 FROM tsp_replies p WHERE p.email_id=e.id)")
    args = []
    if only_request:
        sql += " AND e.request_id=?"; args.append(only_request)
    pend = [dict(x) for x in con.execute(sql + " ORDER BY e.id LIMIT 300", args)]
    modq = reply_candidates(con, st, only_request)
    inper = lambda w: not period or ((not period[0] or w.strftime("%Y-%m-%d") >= period[0]) and (not period[1] or w.strftime("%Y-%m-%d") <= period[1]))
    if period:                                           # forward the replies of the period that were not forwarded yet
        modq += [x for x in reply_candidates_period(con, only_request, period) if x["id"] not in [m["id"] for m in modq]]
    reply_jobs_kick(con, st)                              # saved replies whose mail to the police station is still to be sent (or failed earlier)
    follow = []
    if (st.get("reply_to_ps") or "0") == "1":             # more reply mails of an e-mail already answered (looked for every 5 minutes)
        last_f = st.get("inbox_last_follow") or ""
        if only_request or period or not last_f or last_f <= (datetime.now() - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S"):
            follow = [x for x in reply_followups(con, only_request) if x["id"] not in [m["id"] for m in modq]]
            if not only_request and not period:
                _setting_set(con, "inbox_last_follow", now_s())
                con.commit()
    if not pend and not modq and not follow:
        return res
    own = _own_addrs(st)
    folder = (st.get("imap_inbox") or "INBOX").strip() or "INBOX"
    try:
        M = _imap_open(st)
    except Exception as exc:
        res["error"] = ("%s: %s" % (type(exc).__name__, exc))[:300]
        return res
    try:
        typ, _ = M.select('"%s"' % folder, readonly=True)
        if typ != "OK":
            res["error"] = "Inbox folder '%s' could not be opened" % folder
            return res
        for e in pend:
            res["checked"] += 1
            try:
                since = datetime.strptime((e["sent_at"] or now_s())[:19], "%Y-%m-%d %H:%M:%S") - timedelta(minutes=2)
                found = [x for x in inbox_find(M, e["ref"], since, own) if inper(x["when"])]
            except Exception as exc:
                res["error"] = ("%s: %s" % (type(exc).__name__, exc))[:300]
                continue
            if not found:
                continue
            f = found[0]
            if con.execute("SELECT 1 FROM tsp_replies WHERE email_id=?", (e["id"],)).fetchone():
                continue
            con.execute("INSERT INTO tsp_replies(request_id,tsp_id,email_id,received_date,received_time,note,marked_by,marked_at,source,mail_from,mail_subject,email_ref) "
                        "VALUES(?,?,?,?,?,?,NULL,?,'AUTO',?,?,?)",
                        (e["request_id"], e["tsp_id"], e["id"], f["when"].strftime("%Y-%m-%d"), f["when"].strftime("%H:%M:%S"),
                         "Reply found in the inbox (ref %s)" % e["ref"], now_s(), f["from"], f["subject"], e["ref"]))
            con.execute("INSERT INTO activity_log(ts,username,ip,action,entity,entity_id,detail) VALUES(?,?,?,?,?,?,?)",
                        (now_s(), "system", "server", "REPLY_AUTO", "request", e["request_id"],
                         "ref=%s tsp=%s reply received %s from %s" % (e["ref"], e["tsp_id"], f["when"].strftime("%d-%m-%Y %H:%M:%S"), f["from"])))
            con.commit()
            res["matched"] += 1
            if (st.get("reply_to_ps") or "0") == "1" and e["id"] not in [m["id"] for m in modq]:
                modq.append(e)
        for e in modq + follow:                                   # Email Reply to PS: forward / save the files of ALL the replies found
            try:
                since = datetime.strptime((e["sent_at"] or now_s())[:19], "%Y-%m-%d %H:%M:%S") - timedelta(minutes=2)
                found = [x for x in inbox_find(M, e["ref"], since, own, reply_known_keys(con, e["id"])) if inper(x["when"])]
                if not found:
                    continue
                reply_process_new(con, st, M, e, found, res)
            except Exception as exc:
                res["error"] = ("%s: %s" % (type(exc).__name__, exc))[:300]
    finally:
        try:
            M.logout()
        except Exception:
            pass
    return res


_SCAN_LOCK = threading.Lock()


def inbox_minutes(st):
    """How often the inbox is read automatically (0 = never). With the module Email Reply to PS On the inbox is read every minute, so a reply is forwarded
    as soon as it arrives; otherwise the interval of the setting is used."""
    if not st.get("imap_host"):
        return 0
    if (st.get("reply_to_ps") or "0") == "1":
        return 1
    v = st.get("imap_poll_minutes") or "0"
    return int(v) if v.isdigit() else 0


def inbox_due(st, now=None):
    mins = inbox_minutes(st)
    last = st.get("inbox_last_scan") or ""
    return mins > 0 and (not last or last <= ((now or datetime.now()) - timedelta(minutes=mins)).strftime("%Y-%m-%d %H:%M:%S"))


def inbox_scan_run(only_request=None, wait=False, period=None):
    """One inbox check. Two checks never run at the same time: the automatic one skips when another is running, a manual one (wait=True) waits for it."""
    if not _SCAN_LOCK.acquire(timeout=120 if wait else 0):
        return {"checked": 0, "matched": 0, "error": "another inbox check is running", "busy": True}
    try:
        return _inbox_scan_run(only_request, period)
    finally:
        _SCAN_LOCK.release()


def _inbox_scan_run(only_request=None, period=None):
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        res = inbox_scan(con, only_request, period)
        _setting_set(con, "inbox_last_scan", now_s())
        _setting_set(con, "inbox_last_status", ("error: " + res["error"]) if res["error"] else "ok - %d checked, %d reply(ies) found%s" % (res["checked"], res["matched"], (", %d forwarded to PS, %d saved with files, %d failed" % (res.get("forwarded", 0), res.get("saved", 0), res.get("failed", 0))) if (res.get("forwarded") or res.get("saved") or res.get("failed")) else ""))
        con.commit()
        return res
    finally:
        con.close()


def inbox_loop(stop=None):
    """Background thread: every `imap_poll_minutes` look for TSP replies in the inbox (0 = off)."""
    while not (stop and stop.is_set()):
        try:
            con = sqlite3.connect(DB_PATH, timeout=30)
            con.row_factory = sqlite3.Row
            try:
                st = {r["key"]: r["value"] for r in con.execute("SELECT key,value FROM settings")}
            finally:
                con.close()
            if inbox_due(st):
                inbox_scan_run()
        except Exception as e:
            print("inbox scan error:", e)
        for _ in range(20):
            if stop and stop.is_set():
                return
            time.sleep(1)


# ---------------------------------------------------------------- TSP reply files (Email Reply to PS) and the CDR analyzer
def _analyzer_python():
    exe = sys.executable or "python"
    if os.name == "nt" and exe.lower().endswith("pythonw.exe") and os.path.exists(exe[:-5] + ".exe"):
        exe = exe[:-5] + ".exe"
    return exe


def reply_row_out(r):
    d = dict(r)
    try:
        d["files"] = json.loads(d.get("files") or "[]")
    except ValueError:
        d["files"] = []
    d["folder_exists"] = bool(d.get("folder")) and os.path.isdir(d["folder"])
    d["reports_dir"] = os.path.join(os.path.dirname(d["folder"]), reply_label(d["ref"], d.get("part")) + "_CDR_Reports") if d.get("folder") else ""
    d["analyzer_present"] = os.path.exists(os.path.join(ANALYZER_DIR, "cdr_analyzer.py"))
    return d


def reply_reprocess(email_ids, only_new=False, period=None):
    """Download the TSP reply of each e-mail AGAIN from the inbox and run the whole chain once more: save the files, analyse / process them and mail the
    result to the police station with a copy to the division. With only_new the mails that were handled already are left alone and only the reply mails
    that were not handled yet are processed. Nothing is deleted: the folder and the report folder of the earlier run are renamed
    (<name>_old_<time>) so the new run works on the freshly downloaded files only."""
    res = {"done": 0, "not_found": 0, "failed": 0, "error": ""}
    with _SCAN_LOCK:
        con = sqlite3.connect(DB_PATH, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            st = {r["key"]: r["value"] for r in con.execute("SELECT key,value FROM settings")}
            M = _imap_open(st)
            try:
                typ, _ = M.select('"%s"' % ((st.get("imap_inbox") or "INBOX").strip() or "INBOX"), readonly=True)
                if typ != "OK":
                    raise RuntimeError("Inbox folder could not be opened")
                own = _own_addrs(st)
                for eid in email_ids:
                    e = con.execute("SELECT e.id,e.ref,e.request_id,e.tsp_id,e.sent_at FROM email_log e JOIN requests r ON r.id=e.request_id "
                                    "WHERE e.id=? AND r.status='APPROVED' AND COALESCE(r.hide_ps,0)=0 AND e.ref<>''", (eid,)).fetchone()
                    if not e:
                        continue
                    e = dict(e)
                    try:
                        since = datetime.strptime((e["sent_at"] or now_s())[:19], "%Y-%m-%d %H:%M:%S") - timedelta(minutes=2)
                    except ValueError:
                        since = datetime.now() - timedelta(days=120)
                    found = inbox_find(M, e["ref"], since, own, reply_known_keys(con, eid) if only_new else ())
                    if period:
                        found = [x for x in found if (not period[0] or x["when"].strftime("%Y-%m-%d") >= period[0]) and (not period[1] or x["when"].strftime("%Y-%m-%d") <= period[1])]
                    if not found:
                        res["not_found"] += 1
                        continue
                    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    for old in ([] if only_new else con.execute("SELECT id,folder,ref,part FROM reply_files WHERE email_id=?", (eid,)).fetchall()):
                        for d_ in [old["folder"], os.path.join(os.path.dirname(old["folder"] or ""), reply_label(old["ref"] or e["ref"], old["part"]) + "_CDR_Reports") if old["folder"] else ""]:
                            if d_ and os.path.isdir(d_):
                                try:
                                    os.rename(d_, d_ + "_old_" + stamp)
                                except OSError:
                                    pass
                        con.execute("DELETE FROM reply_files WHERE id=?", (old["id"],))
                    if not con.execute("SELECT 1 FROM tsp_replies WHERE email_id=?", (eid,)).fetchone():        # a reply that was not marked yet: mark it (date and time of the mail)
                        f0 = found[0]
                        con.execute("INSERT INTO tsp_replies(request_id,tsp_id,email_id,received_date,received_time,note,marked_by,marked_at,source,mail_from,mail_subject,email_ref) "
                                    "VALUES(?,?,?,?,?,?,NULL,?,'AUTO',?,?,?)", (e["request_id"], e["tsp_id"], eid, f0["when"].strftime("%Y-%m-%d"), f0["when"].strftime("%H:%M:%S"),
                                                                                "Reply found in the inbox (ref %s)" % e["ref"], now_s(), f0["from"], f0["subject"], e["ref"]))
                    if not only_new:
                        con.execute("UPDATE email_log SET ps_reply_date=NULL, ps_reply_note='', ps_reply_by=NULL, ps_reply_at=NULL WHERE id=?", (eid,))
                        con.execute("UPDATE requests SET final_at=NULL, final_note=NULL WHERE id=? AND COALESCE(final_note,'') NOT LIKE 'Force closed%'", (e["request_id"],))
                    con.execute("INSERT INTO activity_log(ts,username,ip,action,entity,entity_id,detail) VALUES(?,?,?,?,?,?,?)",
                                (now_s(), "system", "server", "REPLY_REPROCESS", "request", e["request_id"], "ref=%s downloaded again and processed" % e["ref"]))
                    con.commit()
                    rl = reply_process_new(con, st, M, e, found, None, True)
                    res["done" if any(x in ("SAVED", "FORWARDED") for x in rl) else "failed"] += 1
            finally:
                try:
                    M.logout()
                except Exception:
                    pass
        except Exception as exc:
            res["error"] = ("%s: %s" % (type(exc).__name__, exc))[:300]
        finally:
            con.close()
    return res


@app.post("/api/reply-files/pending")
@need("admin", "cyber")
def reply_files_pending():
    """'Show Pending Replies': looks in the inbox for the TSP replies that arrived between From and To (both optional) and are not processed / forwarded to the
    police station yet. Only lists them - nothing is changed."""
    b = body()
    d1, d2 = s(b.get("from")), s(b.get("to"))
    period = (parse_date(d1, "From date") if d1 else "", parse_date(d2, "To date") if d2 else "")
    if period[0] and period[1] and period[0] > period[1]:
        raise Err("The From date is after the To date")
    st = settings()
    if not st.get("imap_host"):
        raise Err("IMAP is not configured (Admin > Mail & Settings)")
    rows = q("SELECT e.id,e.ref,e.request_id,e.sent_at,r.crime_no,p.name ps_name,t.name tsp_name FROM email_log e "
             "JOIN requests r ON r.id=e.request_id JOIN police_stations p ON p.id=r.ps_id JOIN tsps t ON t.id=e.tsp_id "
             "WHERE e.status='SENT' AND e.ref<>'' AND r.status='APPROVED' AND COALESCE(r.hide_ps,0)=0 AND e.sent_at>=date('now','-180 days') "
             "AND (r.final_at IS NULL OR COALESCE(r.final_note,'') NOT LIKE 'Force closed%') ORDER BY e.id DESC LIMIT 400")
    out, err = [], ""
    if rows:
        try:
            M = _imap_open(st)
        except Exception as exc:
            raise Err(("Inbox could not be opened: %s: %s" % (type(exc).__name__, exc))[:300])
        try:
            typ, _ = M.select('"%s"' % ((st.get("imap_inbox") or "INBOX").strip() or "INBOX"), readonly=True)
            if typ != "OK":
                raise Err("Inbox folder could not be opened")
            own = _own_addrs(st)
            for e in rows:
                try:
                    frs = q("SELECT msg_key,action,mail_status,mail_msg FROM reply_files WHERE email_id=? ORDER BY id", (e["id"],))
                    sent_keys = {x["msg_key"] for x in frs if x["msg_key"] and x["mail_status"] in ("SENT", "SKIPPED", "MERGED")}
                    legacy_sent = any(not x["msg_key"] and x["mail_status"] in ("SENT", "SKIPPED", "MERGED") for x in frs)
                    since = datetime.strptime((e["sent_at"] or now_s())[:19], "%Y-%m-%d %H:%M:%S") - timedelta(minutes=2)
                    allf = inbox_find(M, e["ref"], since, own, sent_keys)
                    if legacy_sent:                                    # a row from before the mails were told apart: the oldest mail is the one handled
                        left = [x for x in allf if x["key"] not in sent_keys]
                        if left:
                            allf = [x for x in allf if x is not left[0]]
                    found = [x for x in allf if x["key"] not in sent_keys and (not period[0] or x["when"].strftime("%Y-%m-%d") >= period[0])
                             and (not period[1] or x["when"].strftime("%Y-%m-%d") <= period[1])]
                except Exception as exc:
                    err = ("%s: %s" % (type(exc).__name__, exc))[:200]
                    continue
                for f in found:
                    r_ = next((x for x in frs if x["msg_key"] == f["key"]), None)
                    state = "Not processed yet"
                    if r_:
                        state = (("Failed: " + (r_["mail_msg"] or "")[:120]) if r_["action"] == "ERROR" or r_["mail_status"] == "ERROR" else
                                 ("Waiting for password" if r_["mail_status"] == "WAIT_PASSWORD" else ("Saved - not mailed yet" if r_["action"] == "SAVED" else "Not processed yet")))
                    out.append({"email_id": e["id"], "ref": e["ref"], "request_id": e["request_id"], "crime_no": e["crime_no"], "ps_name": e["ps_name"], "tsp_name": e["tsp_name"],
                                "received": f["when"].strftime("%Y-%m-%d %H:%M:%S"), "from": f["from"], "subject": f["subject"], "state": state})
        finally:
            try:
                M.logout()
            except Exception:
                pass
    out.sort(key=lambda x: x["received"])
    return jsonify(items=out, checked=len(rows), error=err)


@app.post("/api/reply-files/reprocess")
@need("admin", "cyber")
def reply_files_reprocess():
    """Button 'Redo' (one reply: email_id) - the replies that were received earlier are downloaded again, analysed and forwarded to the police station."""
    if (settings().get("reply_to_ps") or "0") != "1":
        raise Err("Switch the module Email Reply to PS On first (button on this page)")
    if not settings().get("imap_host"):
        raise Err("IMAP is not configured (Admin > Mail & Settings)")
    b = body()
    ids = [int(x) for x in (b.get("email_ids") or ([b["email_id"]] if b.get("email_id") else [])) if str(x).isdigit()]
    if not ids:
        raise Err("Select a reply")
    for i in ids:
        e = one("SELECT e.id FROM email_log e JOIN requests r ON r.id=e.request_id WHERE e.id=? AND r.status='APPROVED'", (i,))
        if not e:
            raise Err("Reply not found or the request is not approved")
    db().commit()
    only_new = bool(b.get("only_new"))
    d1, d2 = s(b.get("from")), s(b.get("to"))
    period = ((parse_date(d1, "From date") if d1 else ""), (parse_date(d2, "To date") if d2 else "")) if (d1 or d2) else None
    if b.get("wait"):
        res = reply_reprocess(ids, only_new, period)
    else:
        threading.Thread(target=reply_reprocess, args=(ids, only_new, period), daemon=True).start()
        res = {"started": len(ids)}
    audit("REPLY_REPROCESS", "settings", None, "email_ids=%s" % ",".join(map(str, ids)))
    return jsonify(ok=True, **res)


@app.post("/api/reply-module")
@need("admin", "cyber")
def reply_module_set():
    """Module Email Reply to PS On / Off (button on the TSP Reply Files page)."""
    on = "1" if body().get("on") in (True, 1, "1", "true") else "0"
    if on == "1" and (settings().get("reply_to_ps") or "0") != "1":          # only replies that arrive after switching it on are handled automatically
        ex("INSERT INTO settings(key,value) VALUES('reply_ps_since',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (now_s(),))
    ex("INSERT INTO settings(key,value) VALUES('reply_to_ps',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (on,))
    audit("REPLY_MODULE", "settings", None, "Email Reply to PS " + ("ON" if on == "1" else "OFF"))
    return jsonify(ok=True, enabled=on == "1")


@app.get("/api/reply-files")
@need("admin", "cyber")
def reply_files_list():
    rows = q("SELECT f.*,t.name tsp_name,e.sent_at,e.ps_reply_date,e.ps_reply_at,r.crime_no,p.name ps_name FROM reply_files f JOIN email_log e ON e.id=f.email_id "
             "JOIN tsps t ON t.id=e.tsp_id JOIN requests r ON r.id=f.request_id JOIN police_stations p ON p.id=r.ps_id ORDER BY f.id DESC LIMIT 500")
    st = settings()
    earlier = q("SELECT p.email_id,p.request_id,p.received_date,p.received_time,p.source,e.ref,e.ps_reply_date,r.crime_no,ps.name ps_name,t.name tsp_name FROM tsp_replies p "
                "JOIN email_log e ON e.id=p.email_id JOIN requests r ON r.id=p.request_id JOIN police_stations ps ON ps.id=r.ps_id JOIN tsps t ON t.id=e.tsp_id "
                "WHERE r.status='APPROVED' AND COALESCE(r.hide_ps,0)=0 AND NOT EXISTS(SELECT 1 FROM reply_files f WHERE f.email_id=p.email_id) "
                "ORDER BY p.id DESC LIMIT 300")
    return jsonify(earlier=earlier, items=[reply_row_out(r) for r in rows], enabled=(st.get("reply_to_ps") or "0") == "1", base=reply_base(st),
                   auto_minutes=inbox_minutes(st), last_scan=st.get("inbox_last_scan") or "", last_status=st.get("inbox_last_status") or "")


def _run_analysis(fid, folder, out_dir, case):
    """Manual 'Analyse' button: runs in a thread of its own."""
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        f = con.execute("SELECT * FROM reply_files WHERE id=?", (fid,)).fetchone()
        analysis_sync(con, fid, folder, out_dir, case, reply_passwords(_saved_mail(f) if f else None))
    finally:
        con.close()


@app.post("/api/reply-files/<int:fid>/analyze")
@need("admin", "cyber")
def reply_files_analyze(fid):
    r = one("SELECT f.*,r.crime_no,p.name ps_name,p.district FROM reply_files f JOIN requests r ON r.id=f.request_id JOIN police_stations p ON p.id=r.ps_id WHERE f.id=?", (fid,))
    if not r or r["action"] != "SAVED":
        raise Err("Only e-mails whose attachments were saved can be analysed", 404)
    if not os.path.isdir(r["folder"]):
        raise Err("The folder %s does not exist (moved or deleted)" % r["folder"])
    if not os.path.exists(os.path.join(ANALYZER_DIR, "cdr_analyzer.py")):
        raise Err("The CDR analyzer is not installed in the project (email\\cdr_analyzer)")
    if r["analysis_status"] == "RUNNING" and fid in _ANALYSIS_ACTIVE:
        raise Err("The analysis is already running")
    out_dir = reply_row_out(r)["reports_dir"]
    ex("UPDATE reply_files SET analysis_status='RUNNING', analysis_at=?, analysis_msg='' WHERE id=?", (now_s(), fid))
    audit("REPLY_ANALYSE", "request", r["request_id"], "ref=%s folder=%s" % (r["ref"], r["folder"]))
    db().commit()
    threading.Thread(target=_run_analysis, args=(fid, r["folder"], out_dir, {"case": r["crime_no"], "ps": r["ps_name"], "district": r["district"] or ""}), daemon=True).start()
    return jsonify(ok=True)


@app.post("/api/reply-files/<int:fid>/send")
@need("admin", "cyber")
def reply_files_send(fid):
    """Mail the files of a saved reply to the police station (copy to the division) now: with the analysed reports, or - originals=true - as received."""
    r = one("SELECT * FROM reply_files WHERE id=?", (fid,))
    if not r or r["action"] != "SAVED":
        raise Err("Only e-mails whose attachments were saved can be mailed", 404)
    if r["mail_status"] == "SENT":
        raise Err("This reply has already been mailed to the police station")
    if one("SELECT hide_ps FROM requests WHERE id=?", (r["request_id"],))["hide_ps"]:
        raise Err("This request is hidden from the police station / division (Only Cyber Cell / Admin) - nothing is mailed to them")
    if fid in _REPLY_INFLIGHT:
        raise Err("The mail is being prepared - please wait")
    orig = bool(body().get("originals"))
    ex("UPDATE reply_files SET mail_status='', mail_msg='', mail_attempts=0, no_wait=1, mail_mode=? WHERE id=?", ("ORIGINAL" if orig else "", fid))
    audit("REPLY_MAIL_PS", "request", r["request_id"], "ref=%s %s" % (r["ref"], "original files" if orig else "analysed reports"))
    db().commit()
    reply_job_start(fid)
    return jsonify(ok=True)


@app.post("/api/reply-files/send-all")
@need("admin", "cyber")
def reply_files_send_all():
    """Mail every reply that has not reached the police station yet (division in copy): saved replies whose mail is waiting / failed / waiting for a password
    (they are analysed again and mailed in the background) and forwards that failed (the inbox is read again). Hidden requests are never mailed."""
    rows = q("SELECT f.id,f.mail_status FROM reply_files f JOIN requests r ON r.id=f.request_id WHERE f.action='SAVED' AND COALESCE(f.mail_status,'') NOT IN ('SENT','SKIPPED','MERGED') "
             "AND COALESCE(r.hide_ps,0)=0 ORDER BY f.id LIMIT 200")
    ids, wait = [], 0
    for r in rows:
        if r["id"] in _REPLY_INFLIGHT:
            continue
        wait += 1 if r["mail_status"] == "WAIT_PASSWORD" else 0
        ex("UPDATE reply_files SET mail_status='', mail_msg='retrying', mail_attempts=0, no_wait=1 WHERE id=?", (r["id"],))
        ids.append(r["id"])
    n_err = one("SELECT COUNT(*) c FROM reply_files f JOIN requests r ON r.id=f.request_id WHERE f.action='ERROR' AND COALESCE(r.hide_ps,0)=0")["c"]
    audit("REPLY_SEND_ALL", "settings", None, "mails started=%d forwards to retry=%d" % (len(ids), n_err))
    db().commit()
    for i in ids:
        reply_job_start(i)
    res = None
    if n_err and settings().get("imap_host") and (settings().get("reply_to_ps") or "0") == "1":
        try:
            res = inbox_scan_run(None, wait=True)              # the forwards that failed are tried again with the inbox mails
        except Exception as exc:
            res = {"error": ("%s: %s" % (type(exc).__name__, exc))[:200]}
    return jsonify(started=len(ids), waiting_password=wait, forward_retry=n_err, inbox=res)


@app.post("/api/reply-files/<int:fid>/password")
@need("admin", "cyber")
def reply_files_password(fid):
    """The password of a protected zip / 7z / rar file of this reply was typed in: kept beside the e-mail folder (not in the database), the files are analysed
    again and mailed to the police station (a mail that was already sent as received is sent once more, now with the reports)."""
    r = one("SELECT * FROM reply_files WHERE id=?", (fid,))
    if not r or r["action"] != "SAVED":
        raise Err("Only e-mails whose attachments were saved have files to open", 404)
    pw = (body().get("password") or "").strip()
    if not (1 <= len(pw) <= 100):
        raise Err("Enter the password")
    if fid in _REPLY_INFLIGHT:
        raise Err("The mail is being prepared - please wait")
    cur = _pw_manual(r)
    if pw not in cur:
        cur.append(pw)
    with open(_pw_file(r), "w", encoding="utf-8") as fh:
        json.dump(cur[-20:], fh)
    ex("UPDATE reply_files SET analysis_status='', analysis_msg='', mail_status='', mail_msg='retrying', mail_attempts=0, no_wait=1, mail_mode='', mail_files='[]' WHERE id=?", (fid,))
    audit("REPLY_PASSWORD", "request", r["request_id"], "ref=%s a password was entered for the protected file(s)" % r["ref"])
    db().commit()
    reply_job_start(fid)
    return jsonify(ok=True)


@app.post("/api/reply-files/<int:fid>/open")
@need("admin", "cyber")
def reply_files_open(fid):
    """Open the folder in Windows Explorer (works when the server runs on the same PC)."""
    r = one("SELECT folder,action FROM reply_files WHERE id=?", (fid,))
    if not r or not r["folder"] or not os.path.isdir(r["folder"]):
        raise Err("Folder not found", 404)
    if os.name != "nt":
        raise Err("Opening a folder works only when the server runs on Windows - the folder is " + r["folder"])
    os.startfile(r["folder"])
    return jsonify(ok=True)


@app.post("/api/inbox/check")
@need("admin", "cyber")
def inbox_check():
    """Check the inbox for TSP replies now (all open requests, or just one)."""
    b = body()
    rid = b.get("request_id")
    if rid:
        get_req(int(rid))
    if not settings().get("imap_host"):
        raise Err("IMAP is not configured (Admin > Mail & Settings): replies can be marked by hand until then")
    d1, d2 = s(b.get("from")), s(b.get("to"))
    period = None
    if d1 or d2:                                       # optional period: replies of these dates that were not forwarded yet are forwarded now
        period = (parse_date(d1, "From date") if d1 else "", parse_date(d2, "To date") if d2 else "")
        if period[0] and period[1] and period[0] > period[1]:
            raise Err("The From date is after the To date")
        if (settings().get("reply_to_ps") or "0") != "1":
            raise Err("Switch the module Email Reply to PS On (Admin > Settings) to forward the replies of a period")
    db().commit()
    res = inbox_scan_run(int(rid) if rid else None, wait=True, period=period)
    audit("INBOX_CHECK", "request" if rid else "settings", int(rid) if rid else None, "checked=%d found=%d%s%s" % (res["checked"], res["matched"], (" period=%s..%s" % period) if period else "", (" error=" + res["error"]) if res["error"] else ""))
    if res["error"] and not res["matched"] and not (period and (res.get("forwarded") or res.get("saved"))):
        raise Err("Inbox check failed: " + res["error"])
    return jsonify(res)


# ---------------------------------------------------------------- daily database backup (mailed through the OTP mailbox)
def _setting_set(con, k, v):
    con.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))


def backup_run(force=False):
    """Send a copy of the database to the OTP mailbox address, once per calendar day. Returns (ok, message). Safe to call from a thread."""
    import zipfile, tempfile
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        st = {r["key"]: r["value"] for r in con.execute("SELECT key,value FROM settings")}
        today = today_s()
        if not force:
            if st.get("backup_enabled", "1") != "1":
                return False, "disabled"
            if st.get("backup_last_date") == today:
                return False, "already sent today"
            tried = st.get("backup_last_try", "")
            if tried and tried > (datetime.now() - timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S"):
                return False, "retry later"
        o = otp_settings(st)
        to = o["smtp_from"]
        if not o["smtp_host"] or not to:
            return False, "OTP mailbox not configured"
        _setting_set(con, "backup_last_try", now_s())
        con.commit()
        tmpd = tempfile.mkdtemp(prefix="cdrbak_")
        try:
            snap = os.path.join(tmpd, "cdr_manager.db")
            dst = sqlite3.connect(snap)
            with dst:
                con.backup(dst)
            dst.close()
            zp = os.path.join(tmpd, "b.zip")
            stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
            with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
                z.write(snap, "cdr_manager.db")
            data = open(zp, "rb").read()
        finally:
            import shutil
            shutil.rmtree(tmpd, ignore_errors=True)
        name = "cdr_manager_backup_%s.zip" % stamp
        try:
            otp_send_mail(to, "Database backup %s - %s" % (today, st.get("office_name") or "CDR Manager"),
                          "Daily copy of the complete CDR Manager database (%s, %.1f KB zipped).\nThis file contains everything, including stored "
                          "mail / API passwords - keep this mailbox protected." % (stamp, len(data) / 1024.0), st, attach=(name, data))
        except Exception as e:
            msg = "failed: %s" % str(e)[:200]
            _setting_set(con, "backup_last_status", msg)
            con.execute("INSERT INTO activity_log(ts,username,ip,action,entity,detail) VALUES(?,?,?,?,?,?)",
                        (now_s(), "system", "server", "BACKUP_FAILED", "backup", msg))
            con.commit()
            return False, msg
        _setting_set(con, "backup_last_date", today)
        _setting_set(con, "backup_last_at", now_s())
        _setting_set(con, "backup_last_status", "sent to %s (%.1f KB)" % (to, len(data) / 1024.0))
        con.execute("INSERT INTO activity_log(ts,username,ip,action,entity,detail) VALUES(?,?,?,?,?,?)",
                    (now_s(), "system", "server", "BACKUP_SENT", "backup", "database copy mailed to %s (%d bytes)" % (to, len(data))))
        con.commit()
        return True, "sent to %s" % to
    finally:
        con.close()


def backup_loop(stop=None):
    """Background thread: when the date changes (and at start-up if today's copy is missing) mail the database copy."""
    while not (stop and stop.is_set()):
        try:
            backup_run()
        except Exception as e:
            print("backup error:", e)
        for _ in range(60):
            if stop and stop.is_set():
                return
            time.sleep(1)


def start_background(stop=None):
    t = threading.Thread(target=backup_loop, args=(stop,), name="daily-backup", daemon=True)
    t.start()
    threading.Thread(target=inbox_loop, args=(stop,), name="inbox-scan", daemon=True).start()
    return t


@app.post("/api/backup/send-now")
@need("admin")
def backup_now():
    ok, msg = backup_run(force=True)
    audit("BACKUP_MANUAL", "backup", None, msg)
    if not ok:
        raise Err("Backup not sent: " + msg)
    return jsonify(ok=True, message="Backup " + msg)


def reset_admin_cli(username="admin"):
    """Offline recovery (run on the server PC): python app.py --reset-admin [username]
    Sets a new random password for that System Admin, forces a change at next login, re-activates the account and clears the login lock."""
    from werkzeug.security import generate_password_hash
    con = sqlite3.connect(DB_PATH)
    u = con.execute("SELECT id,username,role FROM users WHERE lower(username)=lower(?)", (username,)).fetchone()
    if not u or u[2] != "admin":
        print("No System Admin user named '%s'. Admin users: %s" % (username, ", ".join(r[0] for r in con.execute("SELECT username FROM users WHERE role='admin'")) or "none"))
        return 1
    pwd = "Admin@%d" % (secrets.randbelow(900000) + 100000)
    con.execute("UPDATE users SET password_hash=?, must_change=1, active=1 WHERE id=?", (generate_password_hash(pwd), u[0]))
    con.execute("DELETE FROM login_attempts WHERE username=lower(?)", (u[1],))
    con.execute("INSERT INTO activity_log(ts,user_id,username,ip,action,entity,entity_id,detail) VALUES(?,?,?,?,?,?,?,?)",
                (now_s(), u[0], u[1], "server-console", "ADMIN_PASSWORD_RESET_CONSOLE", "user", u[0], "password reset from the server console (--reset-admin)"))
    con.commit(); con.close()
    print("New temporary password for '%s': %s\n(must be changed at the next login; restart is not needed)" % (u[1], pwd))
    return 0


# ---------------------------------------------------------------- accused profiling (cases, persons, head-wise information, photos, family tree)
AP_HEADS_SEED = OrderedDict([
    ("MOBILE",   dict(label="Mobile Numbers", lab="Operator / name on SIM", val="Mobile number", match=True)),
    ("IMEI",     dict(label="IMEI / Handsets", lab="Handset make / model", val="IMEI (14-17 digits)", match=True)),
    ("EMAIL",    dict(label="E-mail IDs", lab="Provider / remarks", val="E-mail ID", match=True)),
    ("SOCIAL",   dict(label="Social Media Accounts", lab="Platform (Facebook, Instagram...)", val="User name / profile URL / ID", match=True)),
    ("AADHAAR",  dict(label="Aadhaar", lab="", val="Aadhaar number (12 digits)", match=True)),
    ("PAN",      dict(label="PAN", lab="", val="PAN (ABCDE1234F)", match=True)),
    ("PASSPORT", dict(label="Passport Details", lab="Country / type", val="Passport number", match=True, date=True)),
    ("OTHER_ID", dict(label="Other ID Documents", lab="Document (Driving licence, Voter ID...)", val="Document number", match=True)),
    ("BANK",     dict(label="Bank Account Details", lab="Bank name", val="Account number", match=True)),
    ("VPA",      dict(label="VPA / UPI Addresses", lab="App / bank", val="VPA (name@bank)", match=True)),
    ("ECOM",     dict(label="E-commerce Platforms Used", lab="Platform (Amazon, Flipkart...)", val="Account / user ID / registered mobile", match=True)),
    ("VEHICLE",  dict(label="Vehicles", lab="Type / make / model", val="Registration number", match=True)),
    ("ADDRESS",  dict(label="Other Addresses", lab="Kind (Present, Hideout, Native...)", val="Address", match=False)),
    ("CRIME_TYPE", dict(label="Type of Crime Committed", lab="Modus operandi (short)", val="Type of crime", match=False)),
    ("CRIME_HISTORY", dict(label="Crime History (other cases)", lab="Police station / district", val="FIR / Crime number", match=False, date=True)),
    ("TRAVEL",   dict(label="Travel Details", lab="Mode / purpose", val="Route / places visited", match=False, date=True)),
    ("OTHER",    dict(label="Other Details", lab="Subject", val="Details", match=False, date=True)),
])
AP_GRP = dict(MOBILE="Contact details", IMEI="Contact details", EMAIL="Contact details", SOCIAL="Social media", AADHAAR="Identity documents", PAN="Identity documents", PASSPORT="Identity documents",
              OTHER_ID="Identity documents", BANK="Financial details", VPA="Financial details", ECOM="E-commerce", VEHICLE="Vehicles", ADDRESS="Addresses", CRIME_TYPE="Crime", CRIME_HISTORY="Crime",
              TRAVEL="Travel", OTHER="Other")


def ap_heads(active_only=False):
    """Head master: the built-in heads are seeded once; more heads can be added at any time."""
    if not one("SELECT 1 FROM ap_heads"):
        for i, (k, v) in enumerate(AP_HEADS_SEED.items()):
            ex("INSERT OR IGNORE INTO ap_heads(key,label,lab,val,grp,match,has_date,sort,active,builtin,created_at) VALUES(?,?,?,?,?,?,?,?,1,1,?)",
               (k, v["label"], v["lab"], v["val"], AP_GRP[k], int(v["match"]), int(bool(v.get("date"))), i * 10, now_s()))
    out = OrderedDict()
    for r in q("SELECT * FROM ap_heads" + (" WHERE active=1" if active_only else "") + " ORDER BY sort, rowid"):
        out[r["key"]] = dict(key=r["key"], label=r["label"], lab=r["lab"], val=r["val"] or "Details", grp=r["grp"] or "Other", match=bool(r["match"]), date=bool(r["has_date"]),
                             active=bool(r["active"]), builtin=bool(r["builtin"]))
    return out


AP_REL = OrderedDict([("FATHER", "Father"), ("MOTHER", "Mother"), ("SPOUSE", "Spouse"), ("SON", "Son"), ("DAUGHTER", "Daughter"), ("BROTHER", "Brother"), ("SISTER", "Sister"),
                      ("RELATIVE", "Other relative"), ("FRIEND", "Friend"), ("GANG", "Gang member"), ("ASSOCIATE", "Associate")])
AP_FAMILY = ("FATHER", "MOTHER", "SPOUSE", "SON", "DAUGHTER", "BROTHER", "SISTER", "RELATIVE")
AP_UP = {"FATHER": -1, "MOTHER": -1, "SON": 1, "DAUGHTER": 1}          # level of the related person relative to the first person (-1 = one generation above)
AP_CAT = OrderedDict([("ACCUSED", "Accused"), ("SUSPECT", "Suspect"), ("ASSOCIATE", "Family / friend / associate")])
AP_SOURCES = ["Interrogation", "Informer", "Field enquiry", "CDR / IPDR analysis", "Bank reply", "Social media reply", "Court / case diary", "Open source (OSINT)", "Other police station", "Document seized"]
AP_PHOTO_MAX = 4 * 1024 * 1024


def ap_photo_dir():
    d = os.path.join(DATA_DIR, "ap_photos")
    os.makedirs(d, exist_ok=True)
    return d


def ap_inverse(rel, a_gender):
    """Label shown on the OTHER person's profile for an edge 'b is <rel> of a' (a_gender = gender of a)."""
    g_ = a_gender or ""
    if rel in ("FATHER", "MOTHER"):
        return {"M": "Son", "F": "Daughter"}.get(g_, "Child")
    if rel in ("SON", "DAUGHTER"):
        return {"M": "Father", "F": "Mother"}.get(g_, "Parent")
    if rel in ("BROTHER", "SISTER"):
        return {"M": "Brother", "F": "Sister"}.get(g_, "Sibling")
    return AP_REL[rel]


def ap_person_row(pid):
    p = one("SELECT * FROM ap_persons WHERE id=?", (pid,))
    if not p:
        raise Err("Person not found", 404)
    return p


def ap_case_row(cid):
    c = one("SELECT c.*, p.name ps_name, cu.full_name created_name FROM ap_cases c JOIN police_stations p ON p.id=c.ps_id LEFT JOIN users cu ON cu.id=c.created_by WHERE c.id=?", (cid,))
    if not c:
        raise Err("Case not found", 404)
    return c


def ap_latlng(b):
    la, ln = s(b.get("scene_lat")), s(b.get("scene_lng"))
    if not la and not ln:
        return None, None
    try:
        lat, lng = round(float(la), 6), round(float(ln), 6)
    except ValueError:
        raise Err("Latitude / longitude must be numbers (e.g. 22.719568, 75.857727)")
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise Err("Latitude must be between -90 and 90 and longitude between -180 and 180")
    return lat, lng


def ap_clean_case(b, old=None):
    pid = int(b.get("ps_id") or 0)
    if not one("SELECT 1 FROM police_stations WHERE id=?", (pid,)):
        raise Err("Select the police station")
    fir_no = s(b.get("fir_no"))
    if not fir_no:
        raise Err("FIR number is required")
    fir_date = no_future(parse_date(s(b.get("fir_date")), "FIR date"), "FIR date")
    sections = s(b.get("sections"))
    if not sections:
        raise Err("Sections of law are required")
    od = s(b.get("offence_date"))
    if od:
        od = no_future(parse_date(od, "Date of offence"), "Date of offence")
    if one("SELECT 1 FROM ap_cases WHERE ps_id=? AND lower(fir_no)=lower(?) AND substr(fir_date,1,4)=? AND id<>?", (pid, fir_no, fir_date[:4], (old or {}).get("id") or 0)):
        raise Err("A case with this FIR number, year and police station already exists")
    lat, lng = ap_latlng(b)
    return dict(ps_id=pid, fir_no=fir_no[:60], fir_date=fir_date, sections=sections[:300], crime_type=s(b.get("crime_type"))[:150], offence_date=od,
                scene_address=s(b.get("scene_address"))[:500], scene_details=s(b.get("scene_details"))[:3000], scene_lat=lat, scene_lng=lng, brief=s(b.get("brief"))[:4000])


def ap_clean_person(b):
    name = s(b.get("name"))
    if not name:
        raise Err("Name is required")
    cat = s(b.get("category")) or "ACCUSED"
    if cat not in AP_CAT:
        raise Err("Invalid category")
    gender = s(b.get("gender")).upper()[:1]
    if gender not in ("", "M", "F", "O"):
        raise Err("Invalid gender")
    dob = s(b.get("dob"))
    if dob:
        dob = no_future(parse_date(dob, "Date of birth"), "Date of birth")
    age = s(b.get("age"))
    if age:
        if not age.isdigit() or not 0 < int(age) < 125:
            raise Err("Age must be a number between 1 and 124")
        age = int(age)
    else:
        age = None
    ph = {k: s(b.get(k))[:300] for k in AP_PHYS}
    for k, lo, hi, nm in (("height_cm", 30, 260, "Height (cm)"), ("weight_kg", 2, 400, "Weight (kg)")):
        if ph[k]:
            try:
                v = float(ph[k])
            except ValueError:
                raise Err("%s must be a number" % nm)
            if not lo <= v <= hi:
                raise Err("%s must be between %d and %d" % (nm, lo, hi))
            ph[k] = ("%g" % v)
    return dict(ph, category=cat, name=name[:150], alias=s(b.get("alias"))[:200], father_name=s(b.get("father_name"))[:150], gender=gender, dob=dob, age=age,
                occupation=s(b.get("occupation"))[:150], address=s(b.get("address"))[:800], gang_name=s(b.get("gang_name"))[:150], remarks=s(b.get("remarks"))[:2000])


def ap_clean_item(head, b, need_source=False):
    h = ap_heads().get(head)
    if not h:
        raise Err("Invalid head")
    v, label = s(b.get("value")), s(b.get("label"))
    if not v:
        raise Err("%s is required" % h["val"])
    if head == "MOBILE":
        v = clean_identifier("MOBILE", v)
    elif head == "IMEI":
        v = clean_identifier("IMEI", v)
    elif head == "EMAIL":
        v = clean_identifier("EMAIL", v)
    elif head == "AADHAAR":
        v = re.sub(r"[\s\-]", "", v)
        if not re.fullmatch(r"\d{12}", v):
            raise Err("Aadhaar must be 12 digits")
    elif head == "PAN":
        v = re.sub(r"\s", "", v).upper()
        if not re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", v):
            raise Err("PAN must look like ABCDE1234F")
    elif head == "PASSPORT":
        v = re.sub(r"\s", "", v).upper()
        if not re.fullmatch(r"[A-Z0-9]{6,12}", v):
            raise Err("Invalid passport number")
    elif head == "BANK":
        v = re.sub(r"[\s\-]", "", v)
        if not re.fullmatch(r"\d{6,20}", v):
            raise Err("Bank account number must be 6-20 digits")
    elif head == "VPA":
        v = re.sub(r"\s", "", v).lower()
        if not re.fullmatch(r"[\w.\-]{2,}@[A-Za-z][\w.\-]{1,}", v):
            raise Err("Invalid VPA (expected name@bank)")
    elif head == "VEHICLE":
        v = re.sub(r"[\s\-]", "", v).upper()
    if need_source and not s(b.get("source")):
        raise Err("Source of information is required (who / where did this information come from?)")
    idate = s(b.get("item_date"))
    if idate:
        idate = parse_date(idate, "Date")
    cid = int(b.get("case_id") or 0) or None
    if cid and not one("SELECT 1 FROM ap_cases WHERE id=?", (cid,)):
        raise Err("Case not found")
    return dict(label=label[:150], value=v[:500], details=s(b.get("details"))[:2000], item_date=idate, source=s(b.get("source"))[:150], case_id=cid)


@app.get("/api/ap/meta")
@need("admin", "cyber")
def ap_meta():
    src = [r["source"] for r in q("SELECT DISTINCT source FROM ap_items WHERE source<>'' ORDER BY source")]
    return jsonify(heads=list(ap_heads().values()), relations=[dict(key=k, label=v, family=k in AP_FAMILY) for k, v in AP_REL.items()],
                   categories=[dict(key=k, label=v) for k, v in AP_CAT.items()], sources=list(dict.fromkeys(AP_SOURCES + src)),
                   crime_types=[r["crime_type"] for r in q("SELECT DISTINCT crime_type FROM ap_cases WHERE crime_type<>'' ORDER BY crime_type")] +
                               [r["value"] for r in q("SELECT DISTINCT value FROM ap_items WHERE head='CRIME_TYPE' ORDER BY value")],
                   thanas=q("SELECT id,name FROM police_stations WHERE active=1 ORDER BY name"))


# ---- head master
@app.get("/api/ap/heads")
@need("admin", "cyber")
def ap_heads_list():
    used = {r["head"]: r["n"] for r in q("SELECT head, COUNT(*) n FROM ap_items GROUP BY head")}
    return jsonify([dict(h, used=used.get(k, 0)) for k, h in ap_heads().items()])


def ap_head_fields(b, old=None):
    label = s(b.get("label"))
    if not label:
        raise Err("Head name is required")
    if one("SELECT 1 FROM ap_heads WHERE lower(label)=lower(?) AND key<>?", (label, (old or {}).get("key", ""))):
        raise Err("A head with this name already exists")
    return dict(label=label[:80], lab=s(b.get("lab"))[:80], val=(s(b.get("val")) or "Details")[:80], grp=(s(b.get("grp")) or "Other")[:60],
                match=1 if b.get("match") else 0, has_date=1 if b.get("has_date") else 0)


@app.post("/api/ap/heads")
@need("admin", "cyber")
def ap_head_add():
    ap_heads()
    d = ap_head_fields(body())
    n = one("SELECT COALESCE(MAX(rowid),0)+1 n FROM ap_heads")["n"]
    key = "C%d" % n
    ex("INSERT INTO ap_heads(key,label,lab,val,grp,match,has_date,sort,active,builtin,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,1,0,?,?)",
       (key, d["label"], d["lab"], d["val"], d["grp"], d["match"], d["has_date"], 1000 + n, g.user["id"], now_s()))
    audit("AP_HEAD_ADD", "ap_head", n, d["label"])
    return jsonify(key=key)


@app.put("/api/ap/heads/<key>")
@need("admin", "cyber")
def ap_head_edit(key):
    old = ap_heads().get(key)
    if not old:
        raise Err("Head not found", 404)
    b = body()
    d = ap_head_fields(b, old)
    if old["builtin"]:                       # built-in heads keep their validation rules; the wording can still be changed
        d["match"], d["has_date"] = int(old["match"]), int(old["date"])
    ex("UPDATE ap_heads SET label=?,lab=?,val=?,grp=?,match=?,has_date=?,active=? WHERE key=?", (d["label"], d["lab"], d["val"], d["grp"], d["match"], d["has_date"], 0 if b.get("active") is False else 1, key))
    audit("AP_HEAD_EDIT", "ap_head", 0, "%s -> %s" % (old["label"], d["label"]))
    return jsonify(ok=True)


@app.delete("/api/ap/heads/<key>")
@need("admin", "cyber")
def ap_head_del(key):
    old = ap_heads().get(key)
    if not old:
        raise Err("Head not found", 404)
    if old["builtin"]:
        raise Err("A standard head cannot be deleted - mark it Inactive instead")
    if one("SELECT 1 FROM ap_items WHERE head=?", (key,)):
        raise Err("This head already has entries - mark it Inactive instead")
    ex("DELETE FROM ap_heads WHERE key=?", (key,))
    audit("AP_HEAD_DEL", "ap_head", 0, old["label"])
    return jsonify(ok=True)


# ---- cases
def ap_case_no():
    year = int(now_s()[:4])
    ex("INSERT OR IGNORE INTO letter_counters(ps_id,year,last) VALUES(-3,?,0)", (year,))
    ex("UPDATE letter_counters SET last=last+1 WHERE ps_id=-3 AND year=?", (year,))
    return "AP/%d/%04d" % (year, one("SELECT last FROM letter_counters WHERE ps_id=-3 AND year=?", (year,))["last"])


@app.get("/api/ap/cases")
@need("admin", "cyber")
def ap_cases_list():
    a = request.args
    where, args = [], []
    if a.get("ps_id", "").isdigit():
        where.append("c.ps_id=?"); args.append(int(a["ps_id"]))
    if a.get("q"):
        like = "%" + a["q"].strip() + "%"
        where.append("(c.fir_no LIKE ? OR c.case_no LIKE ? OR c.sections LIKE ? OR c.crime_type LIKE ? OR c.scene_address LIKE ? OR EXISTS(SELECT 1 FROM ap_case_persons cp JOIN ap_persons p ON p.id=cp.person_id WHERE cp.case_id=c.id AND (p.name LIKE ? OR p.alias LIKE ?)))")
        args += [like] * 7
    rows = q("SELECT c.*, p.name ps_name, (SELECT COUNT(*) FROM ap_case_persons cp WHERE cp.case_id=c.id) n_persons FROM ap_cases c JOIN police_stations p ON p.id=c.ps_id" +
             (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY c.id DESC LIMIT 500", args)
    return jsonify(items=rows)


@app.post("/api/ap/cases")
@need("admin", "cyber")
def ap_case_create():
    d = ap_clean_case(body())
    no = ap_case_no()
    cur = ex("INSERT INTO ap_cases(case_no,fir_no,fir_date,ps_id,sections,crime_type,offence_date,scene_address,scene_details,scene_lat,scene_lng,brief,created_by,created_at,created_ip,updated_at) "
             "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (no, d["fir_no"], d["fir_date"], d["ps_id"], d["sections"], d["crime_type"], d["offence_date"], d["scene_address"], d["scene_details"],
                                                         d["scene_lat"], d["scene_lng"], d["brief"], g.user["id"], now_s(), client_ip_full(), now_s()))
    audit("AP_CASE_CREATE", "ap_case", cur.lastrowid, "%s FIR %s" % (no, d["fir_no"]))
    return jsonify(id=cur.lastrowid, case_no=no)


@app.get("/api/ap/cases/<int:cid>")
@need("admin", "cyber")
def ap_case_get(cid):
    c = ap_case_row(cid)
    c["persons"] = q("SELECT p.id,p.name,p.alias,p.category,p.father_name,p.main_photo_id, cp.role, (SELECT id FROM ap_photos WHERE person_id=p.id ORDER BY (id=p.main_photo_id) DESC, id LIMIT 1) photo_id "
                     "FROM ap_case_persons cp JOIN ap_persons p ON p.id=cp.person_id WHERE cp.case_id=? ORDER BY cp.rowid", (cid,))
    return jsonify(c)


@app.put("/api/ap/cases/<int:cid>")
@need("admin", "cyber")
def ap_case_update(cid):
    old = ap_case_row(cid)
    d = ap_clean_case(body(), old)
    ex("UPDATE ap_cases SET fir_no=?,fir_date=?,ps_id=?,sections=?,crime_type=?,offence_date=?,scene_address=?,scene_details=?,scene_lat=?,scene_lng=?,brief=?,updated_at=?,updated_by=? WHERE id=?",
       (d["fir_no"], d["fir_date"], d["ps_id"], d["sections"], d["crime_type"], d["offence_date"], d["scene_address"], d["scene_details"], d["scene_lat"], d["scene_lng"], d["brief"], now_s(), g.user["id"], cid))
    audit("AP_CASE_UPDATE", "ap_case", cid, "%s FIR %s" % (old["case_no"], d["fir_no"]))
    return jsonify(ok=True)


@app.post("/api/ap/cases/<int:cid>/persons")
@need("admin", "cyber")
def ap_case_add_person(cid):
    c = ap_case_row(cid)
    b = body()
    role = s(b.get("role")) or "ACCUSED"
    if role not in ("ACCUSED", "SUSPECT"):
        raise Err("Role must be Accused or Suspect")
    if int(b.get("person_id") or 0):
        p = ap_person_row(int(b["person_id"]))
    else:
        nb = dict(b.get("new") or {}, category=role)
        p = ap_person_row(ap_create_person(ap_clean_person(nb), nb))
    if one("SELECT 1 FROM ap_case_persons WHERE case_id=? AND person_id=?", (cid, p["id"])):
        raise Err("%s is already linked to this case" % p["name"])
    ex("INSERT INTO ap_case_persons(case_id,person_id,role,created_by,created_at) VALUES(?,?,?,?,?)", (cid, p["id"], role, g.user["id"], now_s()))
    if p["category"] == "ASSOCIATE" or (p["category"] == "SUSPECT" and role == "ACCUSED"):
        ex("UPDATE ap_persons SET category=?, updated_at=?, updated_by=? WHERE id=?", (role, now_s(), g.user["id"], p["id"]))
    audit("AP_CASE_PERSON", "ap_case", cid, "%s linked as %s to %s" % (p["name"], role, c["case_no"]))
    return jsonify(person_id=p["id"])


@app.delete("/api/ap/cases/<int:cid>/persons/<int:pid>")
@need("admin", "cyber")
def ap_case_remove_person(cid, pid):
    c, p = ap_case_row(cid), ap_person_row(pid)
    ex("DELETE FROM ap_case_persons WHERE case_id=? AND person_id=?", (cid, pid))
    audit("AP_CASE_PERSON", "ap_case", cid, "%s unlinked from %s" % (p["name"], c["case_no"]))
    return jsonify(ok=True)


# ---- persons
def ap_create_person(d, raw=None):
    cur = ex("INSERT INTO ap_persons(category,name,alias,father_name,gender,dob,age,occupation,address,gang_name,remarks,%s,created_by,created_at,created_ip,updated_at) VALUES(%s)" % (",".join(AP_PHYS), ",".join("?" * (15 + len(AP_PHYS)))),
             (d["category"], d["name"], d["alias"], d["father_name"], d["gender"], d["dob"], d["age"], d["occupation"], d["address"], d["gang_name"], d["remarks"],
              *[d[k] for k in AP_PHYS], g.user["id"], now_s(), client_ip_full(), now_s()))
    pid = cur.lastrowid
    mob = s((raw or {}).get("mobile"))
    if mob:                                                   # quick-add: a mobile number typed together with the person
        it = ap_clean_item("MOBILE", {"value": mob, "source": (raw or {}).get("source") or "Entered with the profile"})
        ap_insert_item(pid, "MOBILE", it)
    audit("AP_PERSON_CREATE", "ap_person", pid, "%s (%s)" % (d["name"], d["category"]))
    return pid


def ap_insert_item(pid, head, it):
    cur = ex("INSERT INTO ap_items(person_id,head,label,value,details,item_date,source,case_id,created_by,created_at,created_ip,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
             (pid, head, it["label"], it["value"], it["details"], it["item_date"], it["source"], it["case_id"], g.user["id"], now_s(), client_ip_full(), now_s()))
    return cur.lastrowid


@app.get("/api/ap/persons")
@need("admin", "cyber")
def ap_persons_list():
    a = request.args
    where, args = [], []
    cat = a.get("category", "")
    if cat in AP_CAT:
        where.append("p.category=?"); args.append(cat)
    elif not a.get("q"):
        where.append("p.category IN ('ACCUSED','SUSPECT')")
    if a.get("q"):
        like = "%" + a["q"].strip() + "%"
        where.append("(p.name LIKE ? OR p.alias LIKE ? OR p.father_name LIKE ? OR p.gang_name LIKE ? OR p.address LIKE ? OR EXISTS(SELECT 1 FROM ap_items i WHERE i.person_id=p.id AND (i.value LIKE ? OR i.label LIKE ?)))")
        args += [like] * 7
    if a.get("case_id", "").isdigit():
        where.append("EXISTS(SELECT 1 FROM ap_case_persons cp WHERE cp.person_id=p.id AND cp.case_id=?)"); args.append(int(a["case_id"]))
    rows = q("SELECT p.id,p.category,p.name,p.alias,p.father_name,p.gender,p.age,p.gang_name,p.created_at, "
             "(SELECT id FROM ap_photos WHERE person_id=p.id ORDER BY (id=p.main_photo_id) DESC, id LIMIT 1) photo_id, "
             "(SELECT group_concat(value, ', ') FROM (SELECT value FROM ap_items WHERE person_id=p.id AND head='MOBILE' ORDER BY id LIMIT 3)) mobiles, "
             "(SELECT COUNT(*) FROM ap_case_persons cp WHERE cp.person_id=p.id) n_cases, (SELECT COUNT(*) FROM ap_items i WHERE i.person_id=p.id) n_items "
             "FROM ap_persons p" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY p.name COLLATE NOCASE LIMIT 500", args)
    return jsonify(items=rows)


@app.post("/api/ap/persons")
@need("admin", "cyber")
def ap_person_create():
    b = body()
    pid = ap_create_person(ap_clean_person(b), b)
    cid = int(b.get("case_id") or 0)
    if cid and one("SELECT 1 FROM ap_cases WHERE id=?", (cid,)) and ap_clean_person(b)["category"] in ("ACCUSED", "SUSPECT"):
        ex("INSERT OR IGNORE INTO ap_case_persons(case_id,person_id,role,created_by,created_at) VALUES(?,?,?,?,?)", (cid, pid, ap_clean_person(b)["category"], g.user["id"], now_s()))
    return jsonify(id=pid)


@app.put("/api/ap/persons/<int:pid>")
@need("admin", "cyber")
def ap_person_update(pid):
    old = ap_person_row(pid)
    d = ap_clean_person(body())
    ex("UPDATE ap_persons SET category=?,name=?,alias=?,father_name=?,gender=?,dob=?,age=?,occupation=?,address=?,gang_name=?,remarks=?,%s,updated_at=?,updated_by=? WHERE id=?" % ",".join(k + "=?" for k in AP_PHYS),
       (d["category"], d["name"], d["alias"], d["father_name"], d["gender"], d["dob"], d["age"], d["occupation"], d["address"], d["gang_name"], d["remarks"], *[d[k] for k in AP_PHYS], now_s(), g.user["id"], pid))
    audit("AP_PERSON_UPDATE", "ap_person", pid, old["name"])
    return jsonify(ok=True)


def ap_summary(pid):
    """Short contact summary of a person (used for relatives / associates / tree)."""
    p = one("SELECT id,name,alias,category,gender,address,father_name,gang_name FROM ap_persons WHERE id=?", (pid,))
    if p:
        p["photo_id"] = (one("SELECT id FROM ap_photos WHERE person_id=? ORDER BY (id=(SELECT main_photo_id FROM ap_persons WHERE id=?)) DESC, id LIMIT 1", (pid, pid)) or {}).get("id")
        for head, key in (("MOBILE", "mobiles"), ("IMEI", "imeis")):
            p[key] = [r["value"] for r in q("SELECT value FROM ap_items WHERE person_id=? AND head=? ORDER BY id", (pid, head))]
    return p


@app.get("/api/ap/persons/<int:pid>")
@need("admin", "cyber")
def ap_person_get(pid):
    p = ap_person_row(pid)
    p["created_name"] = (one("SELECT full_name FROM users WHERE id=?", (p["created_by"],)) or {}).get("full_name", "")
    p["cases"] = q("SELECT c.id,c.case_no,c.fir_no,c.fir_date,c.sections,c.crime_type,c.scene_address,c.scene_lat,c.scene_lng,ps.name ps_name,cp.role FROM ap_case_persons cp "
                   "JOIN ap_cases c ON c.id=cp.case_id JOIN police_stations ps ON ps.id=c.ps_id WHERE cp.person_id=? ORDER BY c.fir_date DESC", (pid,))
    items = q("SELECT i.*, u.full_name by_name, u.role by_role, ps.name by_ps, c.case_no FROM ap_items i LEFT JOIN users u ON u.id=i.created_by LEFT JOIN police_stations ps ON ps.id=u.ps_id "
              "LEFT JOIN ap_cases c ON c.id=i.case_id WHERE i.person_id=? ORDER BY i.id", (pid,))
    p["items"] = items
    p["photos"] = q("SELECT ph.id,ph.caption,ph.source,ph.created_at,u.full_name by_name FROM ap_photos ph LEFT JOIN users u ON u.id=ph.created_by WHERE ph.person_id=? ORDER BY (ph.id=?) DESC, ph.id", (pid, p["main_photo_id"] or 0))
    rels = []
    for r in q("SELECT * FROM ap_relations WHERE person_id=? OR related_id=? ORDER BY id", (pid, pid)):
        out = r["person_id"] == pid
        other = ap_summary(r["related_id"] if out else r["person_id"])
        if not other:
            continue
        label = AP_REL[r["relation"]] if out else ap_inverse(r["relation"], (one("SELECT gender FROM ap_persons WHERE id=?", (r["person_id"],)) or {}).get("gender"))
        rels.append(dict(id=r["id"], label=label, relation=r["relation"], outgoing=out, family=r["relation"] in AP_FAMILY, remarks=r["remarks"], person=other))
    p["relations"] = rels
    # other persons carrying the same identifier (mobile, IMEI, bank account, VPA ...)
    m, HD = [], ap_heads()
    for it in items:
        if HD.get(it["head"], {}).get("match"):
            for o in q("SELECT DISTINCT p.id,p.name,p.category FROM ap_items i JOIN ap_persons p ON p.id=i.person_id WHERE i.head=? AND lower(i.value)=lower(?) AND i.person_id<>?", (it["head"], it["value"], pid)):
                m.append(dict(head=it["head"], value=it["value"], person=o))
    p["matches"] = m
    audit("AP_VIEW", "ap_person", pid, p["name"])
    return jsonify(p)


# ---- information items
@app.post("/api/ap/persons/<int:pid>/items")
@need("admin", "cyber")
def ap_item_add(pid):
    p = ap_person_row(pid)
    b = body()
    head = s(b.get("head"))
    it = ap_clean_item(head, b, True)
    if not ap_heads()[head]['active']:
        raise Err("This head is inactive - activate it in the Head master first")
    if one("SELECT 1 FROM ap_items WHERE person_id=? AND head=? AND lower(value)=lower(?) AND lower(label)=lower(?)", (pid, head, it["value"], it["label"])):
        raise Err("This entry is already recorded for this person")
    iid = ap_insert_item(pid, head, it)
    audit("AP_ITEM_ADD", "ap_person", pid, "%s: %s %s" % (head, it["label"], it["value"]))
    others = [o["name"] for o in q("SELECT DISTINCT p.name FROM ap_items i JOIN ap_persons p ON p.id=i.person_id WHERE i.head=? AND lower(i.value)=lower(?) AND i.person_id<>?", (head, it["value"], pid))] if ap_heads()[head]["match"] else []
    return jsonify(id=iid, also_with=others)


def ap_item_row(iid):
    it = one("SELECT * FROM ap_items WHERE id=?", (iid,))
    if not it:
        raise Err("Entry not found", 404)
    return it


@app.put("/api/ap/items/<int:iid>")
@need("admin", "cyber")
def ap_item_update(iid):
    old = ap_item_row(iid)
    it = ap_clean_item(old["head"], body(), True)
    ex("UPDATE ap_items SET label=?,value=?,details=?,item_date=?,source=?,case_id=?,updated_at=?,updated_by=? WHERE id=?",
       (it["label"], it["value"], it["details"], it["item_date"], it["source"], it["case_id"], now_s(), g.user["id"], iid))
    audit("AP_ITEM_UPDATE", "ap_person", old["person_id"], "%s: %s -> %s" % (old["head"], old["value"], it["value"]))
    return jsonify(ok=True)


@app.delete("/api/ap/items/<int:iid>")
@need("admin", "cyber")
def ap_item_delete(iid):
    old = ap_item_row(iid)
    if g.user["role"] != "admin" and old["created_by"] != g.user["id"]:
        raise Err("Only the user who entered this information (or the System Admin) can delete it", 403)
    ex("DELETE FROM ap_items WHERE id=?", (iid,))
    audit("AP_ITEM_DELETE", "ap_person", old["person_id"], "%s: %s %s" % (old["head"], old["label"], old["value"]))
    return jsonify(ok=True)


# ---- photographs
@app.post("/api/ap/persons/<int:pid>/photos")
@need("admin", "cyber")
def ap_photo_add(pid):
    ap_person_row(pid)
    b = body()
    m = re.fullmatch(r"data:image/(?:png|jpeg|jpg|gif|webp);base64,([A-Za-z0-9+/=\s]+)", s(b.get("data")))
    if not m:
        raise Err("Choose a JPG / PNG / WEBP / GIF image")
    try:
        raw = base64.b64decode(re.sub(r"\s", "", m.group(1)), validate=True)
    except Exception:
        raise Err("The image could not be read")
    if len(raw) > AP_PHOTO_MAX:
        raise Err("Photo is too large (max 4 MB)")
    if raw[:3] == b"\xff\xd8\xff":
        mime, ext = "image/jpeg", ".jpg"
    elif raw[:8] == b"\x89PNG\r\n\x1a\n":
        mime, ext = "image/png", ".png"
    elif raw[:6] in (b"GIF87a", b"GIF89a"):
        mime, ext = "image/gif", ".gif"
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        mime, ext = "image/webp", ".webp"
    else:
        raise Err("The file is not a valid image")
    fn = secrets.token_hex(16) + ext
    with open(os.path.join(ap_photo_dir(), fn), "wb") as f:
        f.write(raw)
    cur = ex("INSERT INTO ap_photos(person_id,file,mime,caption,source,created_by,created_at) VALUES(?,?,?,?,?,?,?)", (pid, fn, mime, s(b.get("caption"))[:200], s(b.get("source"))[:150], g.user["id"], now_s()))
    if not one("SELECT main_photo_id FROM ap_persons WHERE id=?", (pid,))["main_photo_id"]:
        ex("UPDATE ap_persons SET main_photo_id=? WHERE id=?", (cur.lastrowid, pid))
    audit("AP_PHOTO_ADD", "ap_person", pid, "photo %d (%d KB)" % (cur.lastrowid, len(raw) // 1024))
    return jsonify(id=cur.lastrowid)


@app.get("/api/ap/photos/<int:phid>")
@need("admin", "cyber")
def ap_photo_get(phid):
    ph = one("SELECT * FROM ap_photos WHERE id=?", (phid,))
    fp = os.path.join(ap_photo_dir(), os.path.basename(ph["file"])) if ph else ""
    if not ph or not os.path.isfile(fp):
        raise Err("Photo not found", 404)
    from flask import send_file
    return send_file(fp, mimetype=ph["mime"], max_age=0)


@app.put("/api/ap/photos/<int:phid>")
@need("admin", "cyber")
def ap_photo_update(phid):
    ph = one("SELECT * FROM ap_photos WHERE id=?", (phid,))
    if not ph:
        raise Err("Photo not found", 404)
    b = body()
    if "caption" in b:
        ex("UPDATE ap_photos SET caption=? WHERE id=?", (s(b.get("caption"))[:200], phid))
    if b.get("main"):
        ex("UPDATE ap_persons SET main_photo_id=? WHERE id=?", (phid, ph["person_id"]))
    return jsonify(ok=True)


@app.delete("/api/ap/photos/<int:phid>")
@need("admin", "cyber")
def ap_photo_delete(phid):
    ph = one("SELECT * FROM ap_photos WHERE id=?", (phid,))
    if not ph:
        raise Err("Photo not found", 404)
    if g.user["role"] != "admin" and ph["created_by"] != g.user["id"]:
        raise Err("Only the user who uploaded this photo (or the System Admin) can delete it", 403)
    ex("DELETE FROM ap_photos WHERE id=?", (phid,))
    ex("UPDATE ap_persons SET main_photo_id=NULL WHERE id=? AND main_photo_id=?", (ph["person_id"], phid))
    try:
        os.remove(os.path.join(ap_photo_dir(), os.path.basename(ph["file"])))
    except OSError:
        pass
    audit("AP_PHOTO_DELETE", "ap_person", ph["person_id"], "photo %d" % phid)
    return jsonify(ok=True)


# ---- relations / family tree
@app.post("/api/ap/persons/<int:pid>/relations")
@need("admin", "cyber")
def ap_relation_add(pid):
    p = ap_person_row(pid)
    b = body()
    rel = s(b.get("relation"))
    if rel not in AP_REL:
        raise Err("Select the relation")
    if int(b.get("related_id") or 0):
        o = ap_person_row(int(b["related_id"]))
    else:
        nb = dict(b.get("new") or {})
        nb.setdefault("category", "ASSOCIATE")
        if not s(nb.get("gender")):
            nb["gender"] = {"FATHER": "M", "SON": "M", "BROTHER": "M", "MOTHER": "F", "DAUGHTER": "F", "SISTER": "F"}.get(rel, "")
        o = ap_person_row(ap_create_person(ap_clean_person(nb), nb))
    if o["id"] == pid:
        raise Err("A person cannot be related to himself")
    ex_ = one("SELECT relation, person_id FROM ap_relations WHERE (person_id=? AND related_id=?) OR (person_id=? AND related_id=?)", (pid, o["id"], o["id"], pid))
    if ex_:
        raise Err("A relation between %s and %s already exists - remove it first to change it" % (p["name"], o["name"]))
    ex("INSERT INTO ap_relations(person_id,related_id,relation,remarks,created_by,created_at) VALUES(?,?,?,?,?,?)", (pid, o["id"], rel, s(b.get("remarks"))[:300], g.user["id"], now_s()))
    audit("AP_RELATION_ADD", "ap_person", pid, "%s is %s of %s" % (o["name"], AP_REL[rel], p["name"]))
    return jsonify(related_id=o["id"])


@app.delete("/api/ap/relations/<int:rid>")
@need("admin", "cyber")
def ap_relation_delete(rid):
    r = one("SELECT * FROM ap_relations WHERE id=?", (rid,))
    if not r:
        raise Err("Relation not found", 404)
    ex("DELETE FROM ap_relations WHERE id=?", (rid,))
    audit("AP_RELATION_DELETE", "ap_person", r["person_id"], "relation %d (%s) removed" % (rid, r["relation"]))
    return jsonify(ok=True)


@app.get("/api/ap/persons/<int:pid>/tree")
@need("admin", "cyber")
def ap_tree(pid):
    root = ap_person_row(pid)
    assoc = request.args.get("assoc") == "1"
    edges, level, queue = [], {pid: 0}, [pid]
    for cur in queue:                                           # family members reachable from the person, generation by generation
        for r in q("SELECT * FROM ap_relations WHERE person_id=? OR related_id=?", (cur, cur)):
            if r["relation"] not in AP_FAMILY:
                continue
            out = r["person_id"] == cur
            other = r["related_id"] if out else r["person_id"]
            delta = AP_UP.get(r["relation"], 0) * (1 if out else -1)
            if other not in level:
                level[other] = level[cur] + delta
                queue.append(other)
    if assoc:
        for r in q("SELECT * FROM ap_relations WHERE person_id=? OR related_id=?", (pid, pid)):
            if r["relation"] in AP_FAMILY:
                continue
            other = r["related_id"] if r["person_id"] == pid else r["person_id"]
            if other not in level:
                level[other] = 0
    ids = set(level)
    for r in q("SELECT * FROM ap_relations"):
        if r["person_id"] in ids and r["related_id"] in ids and (r["relation"] in AP_FAMILY or assoc):
            edges.append(dict(id=r["id"], a=r["person_id"], b=r["related_id"], relation=r["relation"], label=AP_REL[r["relation"]], family=r["relation"] in AP_FAMILY,
                              up=AP_UP.get(r["relation"], 0)))
    nodes = []
    for i in ids:
        sm = ap_summary(i)
        sm["level"] = level[i]
        nodes.append(sm)
    return jsonify(root=pid, nodes=nodes, edges=edges)



def main():
    if "--reset-admin" in sys.argv:
        i = sys.argv.index("--reset-admin")
        sys.exit(reset_admin_cli(sys.argv[i + 1] if len(sys.argv) > i + 1 else "admin"))
    start_background()
    host, port = os.environ.get("CDR_HOST", "0.0.0.0"), int(os.environ.get("CDR_PORT", "8080"))
    print("Serving on http://%s:%d  (LAN users: http://<this-server-ip>:%d)" % (host, port, port))
    try:
        from waitress import serve
        serve(app, host=host, port=port, threads=8)
    except ImportError:
        print("(waitress not installed - using the built-in threaded server; `pip install waitress` is recommended)")
        app.run(host=host, port=port, threaded=True)


if __name__ == "__main__":
    main()
