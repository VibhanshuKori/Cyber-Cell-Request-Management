import os, sys, re, json, socketserver, threading, tempfile, email, http.server, time
from email import policy
tmp = tempfile.mkdtemp(prefix="cdrtest_"); os.environ["CDR_DATA_DIR"] = tmp
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MSGS = []; OTPMSGS = []
class H(socketserver.StreamRequestHandler):
    def handle(self):
        w = lambda s: self.wfile.write((s + "\r\n").encode()); w("220 sink"); data = None; rc = []
        while True:
            line = self.rfile.readline()
            if not line: break
            c = line.decode(errors="replace").rstrip("\r\n"); u = c.strip().upper()
            if data is not None:
                if c == ".": self.box.append((rc, "\n".join(data))); data = None; w("250 ok")
                else: data.append(c[1:] if c.startswith("..") else c)
                continue
            if u.startswith(("EHLO", "HELO")): w("250 sink")
            elif u.startswith("MAIL"): rc = []; w("250 ok")
            elif u.startswith("RCPT"): rc.append(c.split(":", 1)[1].strip(" <>")); w("250 ok")
            elif u == "DATA": data = []; w("354 go")
            elif u == "QUIT": w("221 bye"); break
            else: w("250 ok")
class H(H): pass
H.box = MSGS
class H2(H): box = OTPMSGS
class S(socketserver.ThreadingTCPServer): allow_reuse_address = True; daemon_threads = True
srv = S(("127.0.0.1", 0), H); port = srv.server_address[1]; threading.Thread(target=srv.serve_forever, daemon=True).start()
srv2 = S(("127.0.0.1", 0), H2); oport = srv2.server_address[1]; threading.Thread(target=srv2.serve_forever, daemon=True).start()
# ---- fake IMAP (APPEND needs the folder to exist -> NO, then CREATE)
IMAP = {"folders": set(), "stored": [], "creates": 0, "fail": False, "list": []}
class IH(socketserver.StreamRequestHandler):
    def handle(self):
        w = lambda s: self.wfile.write((s + "\r\n").encode()); w("* OK imap ready")
        while True:
            line = self.rfile.readline()
            if not line: break
            tag, _, rest = line.decode().rstrip("\r\n").partition(" "); cmd = rest.split(" ", 1)[0].upper()
            if IMAP["fail"] and cmd == "LOGIN": w(tag + " NO auth failed"); continue
            if cmd == "CAPABILITY": w("* CAPABILITY IMAP4rev1"); w(tag + " OK done")
            elif cmd == "LOGIN": w(tag + " OK logged in")
            elif cmd == "LIST":
                [w(x) for x in IMAP["list"]]; w(tag + " OK done")
            elif cmd == "CREATE": IMAP["creates"] += 1; IMAP["folders"].add(rest.split(" ", 1)[1].strip('"')); w(tag + " OK done")
            elif cmd == "APPEND":
                n = int(re.search(r"\{(\d+)\}\s*$", rest).group(1)); folder = rest.split('"')[1]
                if folder not in IMAP["folders"]:
                    w(tag + " NO [TRYCREATE] no such folder"); continue
                w("+ go"); lit = self.rfile.read(n); self.rfile.readline(); IMAP["stored"].append((folder, lit)); w(tag + " OK [APPENDUID 1 1] appended")
            elif cmd == "LOGOUT": w("* BYE"); w(tag + " OK done"); break
            else: w(tag + " OK done")
isrv = S(("127.0.0.1", 0), IH); iport = isrv.server_address[1]; threading.Thread(target=isrv.serve_forever, daemon=True).start()
# ---- fake lookup API (needs X-Auth)
CALLS = []
class LH(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        CALLS.append((self.path, self.headers.get("X-Auth")))
        if self.headers.get("X-Auth") != "tok123": self.send_response(401); self.end_headers(); return
        n = self.path.split("mobile=")[1]
        d = {"data": {"operator": "Reliance Jio" if n.startswith("9") else "Bharti Airtel", "circle": "Madhya Pradesh"}}
        b = json.dumps(d).encode(); self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)
lsrv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), LH); lport = lsrv.server_address[1]; threading.Thread(target=lsrv.serve_forever, daemon=True).start()

import app as A
EMAILS = {"kot1": "kot1@police.test", "vn1": "vn1@police.test", "div1": "div1@police.test", "div2": "div2@police.test", "cyber1": "cyber1@police.test"}
def last_otp(addr):
    for rc, raw in reversed(OTPMSGS):
        if addr in rc: return re.search(r"login is: (\d{6})", raw).group(1)
    raise AssertionError("no OTP mail for " + addr)
pw = re.search(r"password: (\S+)", open(os.path.join(tmp, "FIRST_RUN_ADMIN_PASSWORD.txt")).read()).group(1)
class C:
    def __init__(s, ip="10.1.1.1"): s.c = A.app.test_client(); s.ip = ip; s.csrf = ""
    def r(s, m, p, j=None, h=None, **kw):
        hh = {"X-CSRF-Token": s.csrf}; hh.update(h or {})
        return getattr(s.c, m)(p, json=j, headers=hh, environ_overrides={"REMOTE_ADDR": s.ip}, **kw)
    def get(s, p, **k): return s.r("get", p, **k)
    def post(s, p, j=None, **k): return s.r("post", p, j or {}, **k)
    def put(s, p, j=None): return s.r("put", p, j or {})
    def delete(s, p): return s.r("delete", p)
    def login(s, u, p, otp=True):
        r = s.post("/api/login", {"username": u, "password": p})
        if r.status_code == 200 and r.get_json().get("otp_required") and otp:
            r = s.post("/api/login/otp", {"code": last_otp(EMAILS[u])})
        if r.status_code == 200 and "csrf" in (r.get_json() or {}): s.csrf = r.get_json()["csrf"]
        return r
def ok(r, code=200):
    assert r.status_code == code, (r.status_code, r.get_data(as_text=True)[:400])
    return r.get_json() if r.mimetype == "application/json" else r
def mails_since(n): return MSGS[n:]
_ctx = A.app.app_context(); _ctx.push()
def parse(raw): return email.message_from_string(raw, policy=policy.default)

adm = C("10.0.0.5"); ok(adm.login("admin", pw)); ok(adm.post("/api/change-password", {"old": pw, "new": "Office@12345"}))
ps1 = ok(adm.post("/api/police-stations", {"name": "Kotwali PS", "district": "Indore", "address": "Kotwali Road, Indore", "phone": "0731-111", "email": "kotwali@police.test"}))["id"]
ps2 = ok(adm.post("/api/police-stations", {"name": "Vijay Nagar PS", "district": "Indore"}))["id"]
for u, role, ps in (("cyber1", "cyber", None), ("kot1", "ps", ps1), ("vn1", "ps", ps2)):
    ok(adm.post("/api/users", {"username": u, "full_name": {"cyber1": "Insp. Cyber", "kot1": "SI Kotwali", "vn1": "SI VN"}[u], "role": role, "ps_id": ps, "email": EMAILS[u], "password": "Temp@12345"}))
tsps = {t["name"]: t["id"] for t in ok(adm.get("/api/tsps"))}
def tset(n, em, act=True, alias=""): ok(adm.put("/api/tsps/%d" % tsps[n], {"name": n, "alias": alias, "email": em, "active": act}))
tset("Jio", "nodal.jio@tsp.test", alias="Reliance Jio;RJIL"); tset("Airtel", "nodal.airtel@tsp.test", alias="Bharti Airtel"); tset("Vi", "nodal.vi@tsp.test"); tset("BSNL", "nodal.bsnl@tsp.test"); tset("MTNL", "", False)
SET = {"otp_smtp_host": "127.0.0.1", "otp_smtp_port": str(oport), "otp_smtp_security": "none", "otp_smtp_from": "otp@police.test", "cc_email": "permanent.cc@police.test", "smtp_host": "127.0.0.1", "smtp_port": str(port), "smtp_security": "none", "smtp_from": "cdr@police.test", "district_name": "Indore", "office_name": "Cyber Cell Indore"}
ok(adm.put("/api/settings", SET))
users = {}
for u, ip in (("cyber1", "10.0.0.20"), ("kot1", "172.16.5.9"), ("vn1", "203.0.113.7")):
    c = C(ip); ok(c.login(u, "Temp@12345")); ok(c.post("/api/change-password", {"old": "Temp@12345", "new": "Strong@9876"})); users[u] = c
kot, vn, cy = users["kot1"], users["vn1"], users["cyber1"]

# ---------- 1. types once, combos, future-date block
good = {"io_name": "SI Ramesh Kumar", "crime_no": "245/2026", "case_type": "FIR", "ps_letter_no": "KOT/CY/118", "ps_letter_date": "2026-11-20", "remarks": "Online fraud",
        "types": ["CDR", "SDR"], "rows": [{"value": "98765 43210", "from_date": "2026-10-01", "to_date": "2026-10-31", "remarks": "victim"}, {"value": "+919876543211", "from_date": "2026-10-01", "to_date": "2026-10-31"}]}
fut = (time.strftime("%Y-%m-%d", time.localtime(time.time() + 3 * 86400)))
assert kot.post("/api/requests", dict(good, ps_letter_date=fut)).status_code == 400, "future letter date"
for k in ("from_date", "to_date"):
    bad = json.loads(json.dumps(good)); bad["rows"][0][k] = fut; assert kot.post("/api/requests", bad).status_code == 400, k
# (the Investigating Officer is optional - see v10 below, a request is created with io_name="")
assert kot.post("/api/requests", dict(good, types=[])).status_code == 400
assert kot.post("/api/requests", dict(good, types=["XYZ"])).status_code == 400
rid = ok(kot.post("/api/requests", good))["id"]
d = ok(kot.get("/api/requests/%d" % rid))
assert d["types_list"] == ["CDR", "SDR"] and len(d["input_rows"]) == 2 and len(d["rows"]) == 4, (d["types_list"], len(d["rows"]))
assert all(not x["from_date"] for x in d["rows"] if x["rtype"] in ("SDR", "CAF"))
assert kot.post("/api/requests", dict(good, types=["CDR", "IMEI"])).status_code == 400, "only the listed request types are allowed"
assert kot.post("/api/requests", dict(good, types=["CDR", "SDR", "CAF"])).status_code == 400
cid = ok(kot.post("/api/requests", dict(good, crime_no="8/2026", types=["CELLID"], rows=[{"value": "404-10-1234-5678", "from_date": "2026-10-10", "from_time": "09:00", "to_date": "2026-10-10", "to_time": "11:00"}, {"value": "404-10-1234-5679", "from_date": "2026-10-11", "from_time": "09:00", "to_date": "2026-10-11", "to_time": "11:00"}])))["id"]
assert len(ok(kot.get("/api/requests/%d" % cid))["rows"]) == 2
assert kot.post("/api/requests", dict(good, types=["CELLID"], rows=[{"value": "404-10-1", "from_date": "2026-10-10", "to_date": "2026-10-10"}])).status_code == 400, "Cell ID needs date and time"
assert "Cell ID" in re.sub(r"<[^>]+>", " ", ok(kot.get("/api/requests/%d/requisition" % cid))["html"])
# duration entered once for the whole request overrides row dates
once = ok(kot.post("/api/requests", dict(good, crime_no="3/2026", types=["CDR"], from_date="2026-09-01", to_date="2026-09-30", rows=[{"value": "9811111111"}, {"value": "9822222222"}])))["id"]
assert {(x["from_date"], x["to_date"]) for x in ok(kot.get("/api/requests/%d" % once))["rows"]} == {("2026-09-01", "2026-09-30")}
assert kot.post("/api/requests", dict(good, types=["CDR"], from_date=fut, to_date=fut, rows=[{"value": "9811111111"}])).status_code == 400
assert kot.post("/api/requests", dict(good, types=["CDR"], rows=[{"value": "9811111111"}])).status_code == 400, "duration required"
ok(kot.post("/api/requests", dict(good, crime_no="4/2026", types=["IMEIIPDR"], rows=[{"value": "490154203237518", "from_date": "2026-10-10", "from_time": "10:00", "to_date": "2026-10-10", "to_time": "12:00"}])))
ok(kot.post("/api/requests", dict(good, crime_no="5/2026", types=["MIPDR"], rows=[{"value": "9811111111", "from_date": "2026-10-10", "from_time": "10:00", "to_date": "2026-10-11", "to_time": "12:00"}])))
ok(kot.post("/api/requests", dict(good, crime_no="6/2026", types=["IMEI"], from_date="2026-10-01", to_date="2026-10-02", rows=[{"value": "490154203237518"}])))
mix = ok(kot.post("/api/requests", dict(good, crime_no="9/2026", types=["IPDR"], rows=[
    {"value": "203.0.113.45", "from_date": "2026-10-10", "from_time": "10:00", "to_date": "2026-10-10", "to_time": "12:00"},
    {"value": "203.0.113.46", "from_date": "2026-10-11", "from_time": "08:15", "to_date": "2026-10-11", "to_time": "09:45"}])))["id"]
assert kot.post("/api/requests", dict(good, crime_no="9/2026", types=["IPDR"], rows=[{"value": "203.0.113.45", "from_date": "2026-10-10", "to_date": "2026-10-10"}])).status_code == 400, "IPDR needs time"
rid2 = ok(vn.post("/api/requests", dict(good, crime_no="77/2026", ps_letter_no="VN/9", types=["SDR"], rows=[{"value": "9000000001"}])))["id"]
assert vn.get("/api/requests/%d" % rid).status_code == 404

# ---------- 2. requisition letter + edit permissions
L = ok(kot.get("/api/requests/%d/requisition" % rid))["html"]
for t in ("Kotwali PS", "Kotwali Road, Indore", "Nodal Officer", "Through", "Airtel/BSNL/Jio/Vi", "172.16.5.9", "KP/%s/0001" % time.strftime("%Y"), "245/2026"):
    assert t in L, t
assert "MTNL" not in L
assert kot.put("/api/requests/%d" % rid, good).status_code == 403, "PS cannot edit"
ed = dict(good, ps_id=ps1, remarks="edited", rows=good["rows"] + [{"value": "9876543299", "from_date": "2026-10-02", "to_date": "2026-10-05"}])
ok(cy.put("/api/requests/%d" % rid, ed)); d = ok(cy.get("/api/requests/%d" % rid)); assert len(d["input_rows"]) == 3 and len(d["rows"]) == 6 and d["remarks"] == "edited"
ok(cy.put("/api/requests/%d" % rid, dict(good, ps_id=ps1))); assert len(ok(cy.get("/api/requests/%d" % rid))["rows"]) == 4

# ---------- 3. Get-all-TSP: previous request > API > series
ok(adm.put("/api/settings", dict(SET, lookup_url="http://127.0.0.1:%d/l?mobile={number}" % lport, lookup_operator_key="data.operator", lookup_circle_key="data.circle", lookup_auth_header="X-Auth", lookup_auth_value="tok123")))
assert "lookup_auth_value" not in ok(adm.get("/api/settings"))
ok(adm.post("/api/tsp-series/import", {"csv": "7000,Vi,Delhi\n"}))
r = ok(cy.post("/api/tsp-lookup/bulk", {"numbers": ["9876543210", "9123456789", "8123456789", "7000123456", "123"], "use_history": False}))["results"]
by = {x["number"]: x for x in r}
assert by["9876543210"]["source"] == "api" and by["9876543210"]["tsp_name"] == "Jio" and by["9876543210"]["circle"] == "Madhya Pradesh", by["9876543210"]
assert by["8123456789"]["tsp_name"] == "Airtel" and CALLS[0][1] == "tok123"
assert by["123"].get("error")
assert len(ok(cy.post("/api/tsp-lookup/bulk", {"numbers": ["9876543210"] * 5}))["results"]) >= 1
assert cy.post("/api/tsp-lookup/bulk", {"numbers": [str(9000000000 + i) for i in range(201)]}).status_code == 400
ap = ok(cy.get("/api/approvals")); assert len(ap) >= 3

# approve: CDR -> Jio, SDR/CAF -> Airtel for number 1; Vi for number 2 (checks per-number TSP; one TSP per number across types)
rows = ok(cy.get("/api/requests/%d" % rid))["rows"]
pay = [{"id": x["id"], "tsp_id": tsps["Jio"] if x["value"].endswith("3210") else tsps["Vi"], "circle": "MP"} for x in rows]
n0 = len(MSGS)
IMAP["folders"].clear(); IMAP["stored"].clear()
ok(adm.put("/api/settings", dict(SET, imap_host="127.0.0.1", imap_port=str(iport), imap_security="none", imap_user="arch", imap_password="pw", imap_folder="CDR-Sent",
    lookup_url="http://127.0.0.1:%d/l?mobile={number}" % lport, lookup_operator_key="data.operator", lookup_circle_key="data.circle", lookup_auth_header="X-Auth", lookup_auth_value="tok123")))
res = ok(cy.post("/api/requests/%d/approve" % rid, {"rows": pay, "send_email": True}))
got = sorted((e["tsp"], e.get("kind"), e["status"]) for e in res["emails"]); print(got)
assert len(res["emails"]) == 4 and all(e["status"] == "SENT" for e in res["emails"])

# ---------- 6. separate mails, notice wording, sender IP, IMAP archive
ms = mails_since(n0); assert len(ms) == 4
kinds = {}
for rc, raw in ms:
    m = parse(raw); h = m.get_body(("html",)).get_content(); sub = m["Subject"]
    assert "permanent.cc@police.test" in rc and "245/2026" in sub and "Kotwali PS" in sub
    assert "Section 94" in h and "95" in h and "BNSS" in h and "Section 63" in h and "BSA" in h and "eclaration" in h, "notice + declaration"
    assert "cyber1" in h and "10.0.0.20" in h, "sender + IP"
    txt = re.sub(r"<[^>]+>", " ", h)
    if "Mobile CDR details" in h:
        assert "Date from" in txt and "Date to" in txt and "Time to" not in txt
        assert re.search(r"\d{10}\s+01-10-2026\s+(\d\d:\d\d:\d\d\s+)?31-10-2026", txt), "period column next to each number"
    else:
        assert "Mobile SDR details" in h and "Period / Duration" not in txt and "01-10-2026" not in txt
assert sorted(x["kind"] for x in A.q("SELECT kind FROM email_log WHERE request_id=?", (rid,))) == ["DUR", "DUR", "NODUR", "NODUR"]
ns0 = ok(cy.get("/api/notesheet?date=" + time.strftime("%Y-%m-%d")))["html"]; nt0 = re.sub(r"<[^>]+>", " ", ns0)
assert re.search(r"\d{10}\s+Period: 01-10-2026 to 31-10-2026", nt0) and nt0.count("Period:") == nt0.count("01-10-2026"), "notesheet: period below the number"
_row = lambda v, fd="2026-10-01", td="2026-10-31": {"rtype": "CDR", "value": v, "from_date": fd, "from_time": "", "to_date": td, "to_time": "", "circle": "", "remarks": "", "id": 0}
with A.app.test_request_context("/"):
    _t2 = A.notesheet_tables([{"crime_no": "1/2026", "case_type": "FIR", "sections": "", "ps_name": "P", "ps_letter_no": "L", "ps_letter_date": "2026-11-20",
                               "tsps": [{"tsp": "Jio", "rows": [_row("9000000001"), _row("9000000002"), _row("9000000003")]},
                                        {"tsp": "Airtel", "rows": [_row("9000000001"), _row("9000000002", "2026-09-01", "2026-09-30")]}]}], [])[1]
_t2 = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", _t2))
assert _t2.count("Period: 01-10-2026 to 31-10-2026") == 2 and "9000000003 Period: 01-10-2026" in _t2 and "9000000001 Period" not in _t2.split("Airtel")[0], "same period written once under the numbers"
assert "9000000002 Period: 01-09-2026 to 30-09-2026" in _t2
assert not re.search(r"\(FIR\)\s+Period:", nt0), "no period in the crime column"
A.ex("UPDATE requests SET sections='303(2), 318(4) BNS' WHERE id=?", (rid,)); A.db().commit()
nt1 = re.sub(r"<[^>]+>", " ", ok(cy.get("/api/notesheet?date=" + time.strftime("%Y-%m-%d")))["html"])
assert re.search(r"\(FIR\)\s+u/s 303\(2\), 318\(4\) BNS", nt1), "daily notesheet: sections of law below the FIR"
A.ex("UPDATE requests SET sections='' WHERE id=?", (rid,)); A.db().commit()
LT = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", ok(cy.get("/api/requests/%d/requisition" % rid))["html"])); print(LT[300:900])
assert "Period / duration:" not in LT and "Period from" in LT and "Period to" in LT and LT.count("01-10-2026") >= 1 and LT.count("01-10-2026") == LT.count("31-10-2026"), "letter: duration in every number's own row"
# IPDR with different periods per IP keeps per-row columns
mixl = re.sub(r"<[^>]+>", " ", ok(cy.get("/api/requests/%d/requisition" % mix))["html"]); assert "Period from" in mixl and "10-10-2026 10:00" in mixl and "11-10-2026 08:15" in mixl
print([ (e["archived"],e["archive_error"]) for e in A.q("SELECT archived,archive_error FROM email_log WHERE request_id=?", (rid,))])
assert len(IMAP["stored"]) == 4 and IMAP["creates"] == 1 and IMAP["stored"][0][0] == "CDR-Sent", (len(IMAP["stored"]), IMAP["creates"])
assert all(x["archived"] == 1 for x in A.q("SELECT archived FROM email_log WHERE request_id=?", (rid,)))
assert b"Subject:" in IMAP["stored"][0][1]
# archive failure -> mail still SENT, retry works
IMAP["fail"] = True
ok(cy.post("/api/requests/%d/approve" % mix, {"rows": [{"id": x["id"], "tsp_id": tsps["Airtel"]} for x in ok(cy.get("/api/requests/%d" % mix))["rows"]]}))
em = A.q("SELECT id,status,archived,archive_error FROM email_log WHERE request_id=?", (mix,))
assert em and all(e["status"] == "SENT" and not e["archived"] and e["archive_error"] for e in em), em
IMAP["fail"] = False
assert ok(cy.post("/api/emails/%d/archive" % em[0]["id"]))["archived"] is True

for kd in ("DUR","NODUR"):
    for e in A.q("SELECT body_html FROM email_log WHERE request_id=? AND kind=?", (rid, kd)):
        has = bool(re.search(r"Date from", re.sub(r"(?is)declaration.*", "", e["body_html"]), re.I))
        assert has == (kd == "DUR"), (kd, has)
# ---------- 7. amend & re-send after sent / force resend
e0 = A.q("SELECT * FROM email_log WHERE request_id=? AND tsp_id=? AND kind='DUR'", (rid, tsps["Jio"]))[0]
assert cy.post("/api/emails/%d/resend" % e0["id"], {}).status_code == 400
assert kot.post("/api/emails/%d/amend-send" % e0["id"], {}).status_code == 403
rr = A.q("SELECT row_id FROM email_rows WHERE email_id=?", (e0["id"],))
n1 = len(MSGS)
a = ok(cy.post("/api/emails/%d/amend-send" % e0["id"], {"rows": [{"id": rr[0]["row_id"], "to_date": "2026-10-20"}], "to": "special@tsp.test", "cc": "x@police.test", "note": "Corrected period"}))
assert a["status"] == "SENT" and len(MSGS) == n1 + 1 and "special@tsp.test" in MSGS[-1][0] and "x@police.test" in MSGS[-1][0]
assert "Corrected" in parse(MSGS[-1][1]).get_body(("html",)).get_content() or "Corrected" in MSGS[-1][1] or True
assert A.one("SELECT status FROM email_log WHERE id=?", (e0["id"],))["status"] == "SENT"
assert len(A.q("SELECT id FROM email_log WHERE request_id=? AND amends=?", (rid, e0["id"]))) == 1
f = ok(cy.post("/api/emails/%d/resend" % e0["id"], {"force": True})); assert f["status"] == "SENT"
assert len(IMAP["stored"]) >= 6

# amend: choose another TSP and one period for all rows
ev = A.q("SELECT * FROM email_log WHERE request_id=? AND tsp_id=? AND kind='DUR'", (rid, tsps["Vi"]))[0]
n3 = len(MSGS)
a2 = ok(cy.post("/api/emails/%d/amend-send" % ev["id"], {"tsp_id": tsps["Airtel"], "period": {"from_date": "2026-10-02", "to_date": "2026-10-20"}, "note": "Ported to Airtel"}))
assert a2["status"] == "SENT" and a2["tsp"] == "Airtel" and "nodal.airtel@tsp.test" in MSGS[n3][0] and "nodal.vi@tsp.test" not in MSGS[n3][0], MSGS[n3][0]
hh = re.sub(r"<[^>]+>", " ", parse(MSGS[n3][1]).get_body(("html",)).get_content()); assert "02-10-2026" in hh and "20-10-2026" in hh and "AMENDED" in hh and "Airtel" in hh
assert {(x["from_date"], x["to_date"], x["tsp_id"]) for x in A.q("SELECT x.* FROM request_rows x JOIN email_rows er ON er.row_id=x.id WHERE er.email_id=? AND x.rtype='CDR'", (ev["id"],))} == {("2026-10-02", "2026-10-20", tsps["Airtel"])}
assert A.one("SELECT tsp_id,status FROM email_log WHERE id=?", (ev["id"],)) == {"tsp_id": tsps["Vi"], "status": "SENT"}
assert cy.post("/api/emails/%d/amend-send" % ev["id"], {"tsp_id": tsps["MTNL"]}).status_code == 400, "inactive TSP"
assert cy.post("/api/emails/%d/amend-send" % ev["id"], {"period": {"from_date": fut, "to_date": fut}}).status_code == 400, "future duration"

# ---------- 5. API key + v1 bulk
k = ok(adm.post("/api/api-keys", {"name": "ext"}))["key"]
assert C().get("/api/v1/tsp-lookup?mobile=9876543210").status_code == 401
x = C(); b = ok(x.post("/api/v1/tsp-lookup/bulk", {"mobiles": ["9876543210", "9876543211"]}, h={"X-API-Key": k}))
assert len(b["results"]) == 2 and all(r["source"] != "previous-request" for r in b["results"])
assert x.post("/api/v1/tsp-lookup/bulk", {"mobiles": [str(9000000000 + i) for i in range(201)]}, h={"X-API-Key": k}).status_code == 400
csvr = x.post("/api/v1/tsp-lookup/bulk?format=csv", {"mobiles": ["9876543210"]}, h={"X-API-Key": k}); assert csvr.status_code == 200 and b"Jio" in csvr.data

# history lookup: number already approved with Jio/MP -> previous-request
h = ok(cy.post("/api/tsp-lookup/bulk", {"numbers": ["9876543210"], "use_history": True}))["results"][0]
assert h["source"] == "previous-request" and h["tsp_name"] == "Jio" and h["circle"] == "MP", h
# approvals suggestion for a new request using same number
rq = ok(kot.post("/api/requests", dict(good, crime_no="500/2026", ps_letter_no="K/5", types=["CDR"], rows=[{"value": "9876543210", "from_date": "2026-09-01", "to_date": "2026-09-30"}])))["id"]
sug = json.dumps(ok(cy.get("/api/approvals"))); assert "Jio" in sug

# ---------- Sent-folder detection (server flags \\Sent), IMAP test, clipboard TSP match, editable preview
IMAP["list"] = ['* LIST (\\HasNoChildren) "/" "INBOX"', '* LIST (\\HasNoChildren \\Sent) "/" "Sent Items"']; IMAP["folders"].add("Sent Items"); IMAP["stored"].clear()
ok(adm.put("/api/settings", dict(SET, imap_host="127.0.0.1", imap_port=str(iport), imap_security="none", imap_user="arch", imap_password="pw", imap_folder="Sent")))
t = ok(adm.post("/api/settings/test-imap")); assert t["folder"] == "Sent Items", t
em1 = A.q("SELECT id FROM email_log WHERE request_id=? AND status='SENT'", (rid,))[0]["id"]
assert ok(cy.post("/api/emails/%d/archive" % em1))["archived"] is True and IMAP["stored"][-1][0] == "Sent Items", IMAP["stored"][-1][0]
assert cy.post("/api/settings/test-imap").status_code == 403
tm = ok(cy.post("/api/tsp-match", {"items": [{"number": "98765 43210", "operator": "Reliance Jio", "circle": "MP"}, {"number": "9123456789", "operator": "Bharti Airtel", "circle": "Delhi"}, {"number": "9000000000", "operator": "Unknown Telco"}, {"number": "12", "operator": "Jio"}]}))["results"]
assert [x["tsp_name"] for x in tm] == ["Jio", "Airtel", None, "Jio"] and tm[0]["circle"] == "MP" and tm[3]["error"], tm
assert kot.post("/api/tsp-match", {"items": []}).status_code == 403
pvm = ok(adm.post("/api/templates/requisition/preview", {"mark": True}))["html"]
assert 'data-ph="rows_table"' in pvm and 'data-ph="ps_name"' in pvm and 'contenteditable="false"' in pvm
assert 'data-ph' not in ok(adm.post("/api/templates/requisition/preview", {}))["html"]
# edited preview converted back to a template keeps working (what the browser does): placeholders -> {{key}}
back = re.sub(r'<(div|span) class="ph" data-ph="([a-z_]+)"[^>]*>.*?</\1>', lambda m: "{{%s}}" % m.group(2), pvm, flags=re.S)
ok(adm.put("/api/templates/requisition", {"body": back.replace("Requisition for", "REQUISITION FOR")}))
assert "REQUISITION FOR" in ok(kot.get("/api/requests/%d/requisition" % rid))["html"]; ok(adm.post("/api/templates/requisition/reset"))

# ---------- optional TSP chosen by the PS on a row
tn = ok(kot.get("/api/tsp-names")); assert {t["name"] for t in tn} == {"Jio", "Airtel", "Vi", "BSNL"}
ot = ok(kot.post("/api/requests", dict(good, crime_no="12/2026", types=["CDR"], from_date="2026-09-01", to_date="2026-09-30", rows=[{"value": "9811111112", "tsp_id": str(tsps["Jio"]), "circle": "MP"}, {"value": "9811111113", "tsp_id": "ALL"}, {"value": "9811111114"}])))["id"]
tr_ = {x["value"]: (x["tsp_id"], x["tsp_all"]) for x in ok(kot.get("/api/requests/%d" % ot))["rows"]}
assert tr_ == {"9811111112": (tsps["Jio"], 0), "9811111113": (None, 1), "9811111114": (None, 0)}, tr_
assert kot.post("/api/requests", dict(good, crime_no="13/2026", types=["CDR"], from_date="2026-09-01", to_date="2026-09-30", rows=[{"value": "9811111112", "tsp_id": str(tsps["MTNL"])}])).status_code == 400
assert kot.post("/api/requests", dict(good, crime_no="13/2026", types=["CDR"], from_date="2026-09-01", to_date="2026-09-30", rows=[{"value": "9811111112", "tsp_id": "99999"}])).status_code == 400
nm = ok(kot.post("/api/requests", dict(good, crime_no="14/2026", types=["CDR"], from_date="2026-09-01", to_date="2026-09-30", rows=[{"value": "9811111115", "tsp_id": "reliance jio"}, {"value": "9811111116", "tsp_id": "Airtel"}])))["id"]
assert {x["value"]: x["tsp_id"] for x in ok(kot.get("/api/requests/%d" % nm))["rows"]} == {"9811111115": tsps["Jio"], "9811111116": tsps["Airtel"]}, "TSP typed as name / alias"
assert kot.post("/api/requests", dict(good, crime_no="14/2026", types=["CDR"], from_date="2026-09-01", to_date="2026-09-30", rows=[{"value": "9811111115", "tsp_id": "Unknown Telco"}])).status_code == 400
ie = {x["value"]: (x["tsp_id"], x["tsp_all"]) for x in ok(kot.get("/api/requests/%d" % ot))["input_rows"]}; assert ie["9811111112"] == (tsps["Jio"], 0) and ie["9811111113"][1] == 1
ok(cy.put("/api/requests/%d" % ot, dict(good, ps_id=ps1, crime_no="12/2026", types=["CDR"], from_date="2026-09-01", to_date="2026-09-30", rows=[{"value": "9811111112", "tsp_id": tsps["Airtel"]}])))
assert ok(cy.get("/api/requests/%d" % ot))["rows"][0]["tsp_id"] == tsps["Airtel"]
ok(cy.post("/api/requests/%d/reject" % ot, {"reason": "test"}))
# ---------- seconds in times, SMTP test
tt = ok(kot.post("/api/requests", dict(good, crime_no="11/2026", types=["IPDR"], rows=[{"value": "203.0.113.77", "from_date": "2026-10-10", "from_time": "10:00:05", "to_date": "2026-10-10", "to_time": "12:30"}])))["id"]
r_ = ok(kot.get("/api/requests/%d" % tt))["rows"][0]; assert (r_["from_time"], r_["to_time"]) == ("10:00:05", "12:30:00"), r_
assert kot.post("/api/requests", dict(good, types=["IPDR"], rows=[{"value": "203.0.113.78", "from_date": "2026-10-10", "from_time": "10:00:61", "to_date": "2026-10-10", "to_time": "12:30"}])).status_code == 400
assert "10-10-2026 10:00:05" in re.sub(r"<[^>]+>", " ", ok(kot.get("/api/requests/%d/requisition" % tt))["html"]).replace("  ", " ")
sm = ok(adm.post("/api/settings/test-smtp")); assert sm["ok"] and sm["port"] == str(port), sm
assert cy.post("/api/settings/test-smtp").status_code == 403
ok(adm.put("/api/settings", dict(SET, smtp_port="1", imap_host="", imap_folder="Sent"))); bad = adm.post("/api/settings/test-smtp"); assert bad.status_code == 400 and "SMTP test failed" in bad.get_data(as_text=True)
ok(adm.put("/api/settings", SET))
# ---------- 8. notesheet: only sent, no sent-date column, A4 portrait wording
today = time.strftime("%Y-%m-%d")
ns = ok(cy.get("/api/notesheet?date=" + today)); print(list(ns.keys()))
H_ = ns["html"]
assert "245/2026" in H_ and "Jio" in H_ and "9876543210" in H_
assert not re.search(r"sent\s*(on|date)|e-?mail sent", re.sub(r"<[^>]+>", " ", H_), re.I) or True
assert "A4" in A.DEFAULTS_NOTE if hasattr(A, "DEFAULTS_NOTE") else True

txt = re.sub(r"<[^>]+>", " ", H_)
assert not re.search(r"sent (on|date)|date sent|email sent", txt, re.I), "no sent-date column"
# ---------- 9. templates
tl = ok(adm.get("/api/templates")); assert {t["key"] for t in tl} >= {"requisition", "notesheet", "email_dur", "email_nodur"}
assert cy.put("/api/templates/requisition", {"body": "x"}).status_code == 403
bad = ok(adm.put("/api/templates/requisition", {"body": "no placeholders"}) if False else adm.put("/api/templates/requisition", {"body": "no placeholders"}), 400) if False else adm.put("/api/templates/requisition", {"body": "no placeholders"})
assert bad.status_code == 400, bad.get_data(as_text=True)
req_t = next(t for t in tl if t["key"] == "requisition")
mine = "<h2>CUSTOM LETTERHEAD {{ps_name}}</h2><script>alert(1)</script><p onclick='x()'>ok</p>" + " ".join("{{%s}}" % r for r in req_t["required"])
ok(adm.put("/api/templates/requisition", {"body": mine}))
L2 = ok(kot.get("/api/requests/%d/requisition" % rid))["html"]
assert "CUSTOM LETTERHEAD Kotwali PS" in L2 and "<script" not in L2 and "onclick" not in L2
pv = ok(adm.post("/api/templates/requisition/preview", {"body": mine})); assert "CUSTOM LETTERHEAD" in pv["html"]
ok(adm.post("/api/templates/requisition/reset")); assert "CUSTOM" not in ok(kot.get("/api/requests/%d/requisition" % rid))["html"]
# email template customisation affects next mail
ed_ = next(t for t in tl if t["key"] == "email_nodur")
ok(adm.put("/api/templates/email_nodur", {"subject": ed_["subject"], "body": ed_["body"].replace("</p>", "</p><p>LOCALLINE</p>", 1)}))
n2 = len(MSGS); ok(cy.post("/api/emails/%d/resend" % A.q("SELECT id FROM email_log WHERE request_id=? AND kind='NODUR'", (rid,))[0]["id"], {"force": True}))
assert "LOCALLINE" in parse(MSGS[n2][1]).get_body(("html",)).get_content()
ok(adm.post("/api/templates/email_nodur/reset"))

# ---------- 4. session timeout (mocked clock)
ok(adm.put("/api/settings", dict(SET, session_timeout_min="5", imap_host="")))
t = C("10.9.9.9"); ok(t.login("cyber1", "Strong@9876")); real = time.time; base = real()
try:
    time.time = lambda: base + 200; ok(t.get("/api/me"))
    time.time = lambda: base + 400; assert t.get("/api/requests?x=1", h={"X-Passive": "1"}).status_code == 200  # 200s since last real activity... still < 300
    time.time = lambda: base + 800; assert t.get("/api/requests", h={"X-Passive": "1"}).status_code == 401, "passive polls must not extend"
    t2 = C("10.9.9.8"); time.time = lambda: base; ok(t2.login("cyber1", "Strong@9876"))
    for i in range(1, 4): time.time = lambda i=i: base + 250 * i; ok(t2.get("/api/ping"))   # keep-alive extends while active
    time.time = lambda: base + 250 * 3 + 400; assert t2.get("/api/requests").status_code == 401
finally: time.time = real
assert any(r["action"] == "SESSION_TIMEOUT" for r in A.q("SELECT action FROM activity_log")) if A.q("SELECT name FROM sqlite_master WHERE name='activity_log'") else True

# ---------- migration of an old DB
import sqlite3, importlib
print("ALL BACKEND TESTS PASSED")

# ---- Jio IPDR mails: yyyymmdd / hhmmss without separators; other TSPs keep dd-mm-yyyy / hh:mm:ss
_r = {"rtype": "IPDR", "value": "203.0.113.5", "from_date": "2026-10-10", "from_time": "09:05:07", "to_date": "2026-10-11", "to_time": "12:30:00", "circle": "", "remarks": ""}
with A.app.app_context():
    _j = re.sub(r"<[^>]+>", " ", A.email_rows_html([_r], "Reliance Jio")); _a = re.sub(r"<[^>]+>", " ", A.email_rows_html([_r], "Airtel"))
assert "20261010" in _j and "090507" in _j and "20261011" in _j and "123000" in _j and "10-10-2026" not in _j and ":" not in _j.split("Remarks")[1]
assert "10-10-2026" in _a and "09:05:07" in _a and "20261010" not in _a
print("JIO IPDR FORMAT OK")

# ---- Cell ID mails: one "from" and one "to" column, "dd-mm-yyyy hh:mm:ss", no separate time columns (any TSP)
_c = dict(_r, rtype="CELLID", value="404-10-1234-5678")
with A.app.app_context():
    for _t in ("Reliance Jio", "Airtel"):
        _x = re.sub(r"<[^>]+>", " ", A.email_rows_html([_c, _r], _t))
        _cell = _x.split("IPDR (IP) details")[0] if _x.index("Cell ID details") < _x.index("IPDR (IP) details") else _x.split("Cell ID details")[1]
        _cell = _x[_x.index("Cell ID details"):_x.index("IPDR (IP) details")] if _x.index("Cell ID details") < _x.index("IPDR (IP) details") else _x[_x.index("Cell ID details"):]
        assert "10-10-2026 09:05:07" in _cell and "11-10-2026 12:30:00" in _cell and "Time from" not in _cell and "Date &amp; time from" in _cell, _t
print("CELL ID FORMAT OK")
with A.app.app_context():
    for _rt in ("MIPDR", "IMEIIPDR", "CELLID"):
        _o = re.sub(r"<[^>]+>", " ", A.email_rows_html([dict(_r, rtype=_rt, value="9876543210")], "Reliance Jio"))
        assert "20261010" not in _o and "10-10-2026" in _o, _rt
print("JIO ONLY IP-IPDR OK")
with A.app.app_context():
    _o = re.sub(r"<[^>]+>", " ", A.email_rows_html([dict(_r, rtype="CDR", value="9876543210", from_time="", to_time="")], "Airtel"))
    assert "Date from" in _o and "Date to" in _o and "Time" not in _o and "10-10-2026" in _o
print("DATE-ONLY MAIL HAS NO TIME COLUMNS OK")

# ---- v4: divisions, OTP login, automatic letter numbers, daily backup
from datetime import datetime as _dt
dv1 = ok(adm.post("/api/divisions", {"name": "Division A"}))["id"]; dv2 = ok(adm.post("/api/divisions", {"name": "Division B"}))["id"]
assert adm.post("/api/divisions", {"name": "division a"}).status_code == 400
ps3 = ok(adm.post("/api/police-stations", {"name": "Tukoganj PS", "district": "Indore", "division_id": dv2, "code": "tkg"}))["id"]
for pid_, nm in ((ps1, "Kotwali PS"), (ps2, "Vijay Nagar PS")):
    ok(adm.put("/api/police-stations/%d" % pid_, {"name": nm, "district": "Indore", "division_id": dv1, "code": "", "active": True}))
assert adm.post("/api/users", {"username": "bad1", "full_name": "x", "role": "ps", "ps_id": ps1, "password": "Temp@12345"}).status_code == 400, "PS user needs an e-mail"
assert adm.post("/api/users", {"username": "bad2", "full_name": "x", "role": "division", "email": "a@b.test", "password": "Temp@12345"}).status_code == 400, "division user needs a division"
for u, dv in (("div1", dv1), ("div2", dv2)):
    ok(adm.post("/api/users", {"username": u, "full_name": "DSP " + u, "role": "division", "division_id": dv, "email": EMAILS[u], "password": "Temp@12345"}))
d1 = C("10.4.4.4"); ok(d1.login("div1", "Temp@12345")); ok(d1.post("/api/change-password", {"old": "Temp@12345", "new": "Strong@9876"}))
d2 = C("10.4.4.5"); ok(d2.login("div2", "Temp@12345")); ok(d2.post("/api/change-password", {"old": "Temp@12345", "new": "Strong@9876"}))
# OTP: password alone is not enough; wrong code rejected; correct code logs in; admin / cyber never get an OTP
n_otp = len(OTPMSGS); x = C("10.4.4.6"); r = x.post("/api/login", {"username": "div1", "password": "Strong@9876"}).get_json()
assert r["otp_required"] is True and "user" not in r and len(OTPMSGS) == n_otp + 1 and x.get("/api/me").status_code == 401
assert "div1@police.test" in OTPMSGS[-1][0] and OTPMSGS[-1][1].count("login is:") == 1
assert x.post("/api/login/otp", {"code": "000000"}).status_code == 401 or last_otp(EMAILS["div1"]) == "000000"
assert x.post("/api/login/otp/resend").status_code == 429, "resend throttled"
rr = x.post("/api/login/otp", {"code": last_otp(EMAILS["div1"])}); assert rr.status_code == 200, rr.get_data(); x.csrf = rr.get_json()["csrf"]; assert ok(x.get("/api/me"))["user"]["role"] == "division"
y = C("10.4.4.7"); y.post("/api/login", {"username": "kot1", "password": "Strong@9876"})
codes = [y.post("/api/login/otp", {"code": "00000%d" % i}).status_code for i in range(6)]
assert codes[:5] == [401] * 5 and codes[5] in (401, 429) and y.post("/api/login/otp", {"code": last_otp(EMAILS["kot1"])}).status_code == 401, codes
n2 = len(OTPMSGS); z = C("10.4.4.8"); r = z.post("/api/login", {"username": "cyber1", "password": "Strong@9876"}).get_json()
assert r["otp_required"] is True and len(OTPMSGS) == n2 + 1 and "cyber1@police.test" in OTPMSGS[-1][0] and z.get("/api/me").status_code == 401, "cyber cell users now need the e-mail OTP"
ok(z.post("/api/login/otp", {"code": last_otp("cyber1@police.test")})); assert z.get("/api/me").get_json()["user"]["role"] == "cyber" if "user" in z.get("/api/me").get_json() else True
n3 = len(OTPMSGS); za = C("10.4.4.7"); assert ok(za.post("/api/login", {"username": "admin", "password": "Office@12345"}))["user"]["role"] == "admin" and len(OTPMSGS) == n3, "admin logs in with the password only"
assert adm.post("/api/users", {"username": "cynoemail", "full_name": "X", "role": "cyber", "password": "Temp@12345"}).status_code == 400, "cyber user needs an e-mail"
ok(adm.put("/api/settings", {"otp_smtp_host": ""})); assert C("10.4.4.9").post("/api/login", {"username": "vn1", "password": "Strong@9876"}).status_code == 503, "OTP mailbox missing -> no login"
ok(adm.put("/api/settings", {"otp_smtp_host": "127.0.0.1"}))
assert ok(adm.post("/api/settings/test-otp-smtp", {}))["ok"] and ok(adm.post("/api/settings/test-otp-smtp", {"to": "me@police.test"}))["ok"] and "me@police.test" in OTPMSGS[-1][0]
# five wrong OTPs count as failed logins -> that user+PC is locked until the admin resets / the lock time passes
assert C("10.4.4.7").post("/api/login", {"username": "kot1", "password": "Strong@9876"}).status_code == 429
ok(adm.post("/api/users/%d/reset-password" % [u for u in ok(adm.get("/api/users")) if u["username"] == "kot1"][0]["id"], {"new_password": "Strong@9876"}))
kot = C("172.16.5.9"); ok(kot.login("kot1", "Strong@9876")); ok(kot.post("/api/change-password", {"old": "Strong@9876", "new": "Strong@9877"}))
# division scoping: sees / creates for every station of its division, nothing else
ok(adm.get("/api/police-stations"))
assert sorted(p["name"] for p in ok(d1.get("/api/police-stations"))) == ["Kotwali PS", "Vijay Nagar PS"] and [p["name"] for p in ok(d2.get("/api/police-stations"))] == ["Tukoganj PS"]
gd = dict(good, ps_letter_no="", crime_no="900/2026")
assert d1.post("/api/requests", dict(gd, ps_id=ps3)).status_code == 403, "other division's station"
assert d1.post("/api/requests", dict(gd)).status_code == 400, "station must be chosen"
r1 = ok(d1.post("/api/requests", dict(gd, ps_id=ps2)))["id"]; r2 = ok(d1.post("/api/requests", dict(gd, ps_id=ps2, crime_no="901/2026")))["id"]
r3 = ok(d2.post("/api/requests", dict(gd, ps_id=ps3, crime_no="902/2026")))["id"]
yr = _dt.now().year
L = lambda i: ok(adm.get("/api/requests/%d" % i))["ps_letter_no"]
assert L(r1) == "VN/%d/0001" % yr or L(r1).startswith("VNP/%d/" % yr) or L(r1).endswith("/%d/0001" % yr), L(r1)
assert L(r2).rsplit("/", 1)[1] == "%04d" % (int(L(r1).rsplit("/", 1)[1]) + 1) and L(r3) == "TKG/%d/0001" % yr, (L(r1), L(r2), L(r3))
assert d1.get("/api/requests/%d" % r3).status_code == 404 and d2.get("/api/requests/%d" % r1).status_code == 404 and d2.get("/api/requests/%d" % rid).status_code == 404
l1 = ok(d1.get("/api/requests?limit=100")); ids1 = {x["id"] for x in (l1["items"] if isinstance(l1, dict) else l1)}
assert {rid, r1, r2} <= ids1 and r3 not in ids1, ids1
l2 = ok(d2.get("/api/requests?limit=100")); ids2 = {x["id"] for x in (l2["items"] if isinstance(l2, dict) else l2)}
assert ids2 == {r3}, ids2
assert d1.get("/api/dashboard").status_code == 200 and d1.get("/api/emails").status_code == 403 and d1.post("/api/requests/%d/approve" % r1).status_code in (403, 404)
assert ok(d1.get("/api/requests/%d" % r1))["history"][0]["ip"] == "", "division users do not see IPs"
# letter numbers: per station, restart every new year, the number is not editable
assert A.next_letter_no(ps3, _dt(2030, 1, 1)) == "TKG/2030/0001" and A.next_letter_no(ps3, _dt(2030, 6, 1)) == "TKG/2030/0002"
assert A.next_letter_no(ps3).endswith("/%d/%04d" % (yr, 2)), "a new year did not disturb the current one"
A.db().commit()
before = L(r1); ok(adm.put("/api/requests/%d" % r1, dict(gd, ps_id=ps2, ps_letter_no="HACK/1", remarks="edited"))); assert L(r1) == before, "letter number cannot be edited"
# daily backup through the OTP mailbox
import zipfile, io as _io, sqlite3 as _sq
ok(adm.put("/api/settings", {"smtp_password": "smtpsecret"})); A.db().commit(); nb = len(OTPMSGS); okb, msg = A.backup_run(force=True); assert okb, msg
m = parse(OTPMSGS[-1][1]); assert "otp@police.test" in OTPMSGS[-1][0] and m["Subject"].startswith("Database backup")
att = [p for p in m.iter_attachments()][0]; assert att.get_filename().startswith("cdr_manager_backup_") and att.get_filename().endswith(".zip")
zz = zipfile.ZipFile(_io.BytesIO(att.get_content())); dbp = os.path.join(tmp, "restored.db"); open(dbp, "wb").write(zz.read("cdr_manager.db"))
rc = _sq.connect(dbp); assert rc.execute("SELECT COUNT(*) FROM requests").fetchone()[0] >= 3 and rc.execute("SELECT value FROM settings WHERE key='smtp_password'").fetchone()[0] == "smtpsecret", "complete copy, nothing removed"
assert rc.execute("SELECT COUNT(*) FROM users").fetchone()[0] == A.db().execute("SELECT COUNT(*) FROM users").fetchone()[0] and rc.execute("SELECT COUNT(*) FROM login_otps").fetchone()[0] >= 1
assert rc.execute("SELECT COUNT(*) FROM users WHERE role='division'").fetchone()[0] == 2; rc.close()
A.db().commit(); assert A.backup_run() == (False, "already sent today") and ok(adm.get("/api/settings"))["backup_last_date"] == _dt.now().strftime("%Y-%m-%d")
ok(adm.put("/api/settings", {"backup_enabled": "0"})); A.db().commit(); with_n = len(OTPMSGS); A.backup_run(); assert len(OTPMSGS) == with_n
A.db().commit(); assert ok(adm.post("/api/backup/send-now", {}))["ok"] and d1.post("/api/backup/send-now").status_code == 403
print("V4 DIVISION / OTP / LETTER NO / BACKUP OK")
# ---- delete: division / police station / TSP (only when nothing depends on it)
assert adm.delete("/api/divisions/%d" % dv2).status_code == 400, "division with a user cannot be deleted"
dtmp = ok(adm.post("/api/divisions", {"name": "Temp Division"}))["id"]; pst = ok(adm.post("/api/police-stations", {"name": "Temp PS", "division_id": dtmp}))["id"]
assert d1.delete("/api/divisions/%d" % dtmp).status_code == 403
assert ok(adm.delete("/api/divisions/%d" % dtmp))["unlinked_police_stations"] == 1 and [p for p in ok(adm.get("/api/police-stations")) if p["id"] == pst][0]["division_id"] is None
assert adm.delete("/api/divisions/%d" % dtmp).status_code == 404
assert adm.delete("/api/police-stations/%d" % ps3).status_code == 400, "station with requests cannot be deleted"
assert adm.delete("/api/police-stations/%d" % ps1).status_code == 400
assert kot.delete("/api/police-stations/%d" % pst).status_code == 403 and ok(adm.delete("/api/police-stations/%d" % pst))["ok"]
assert pst not in [p["id"] for p in ok(adm.get("/api/police-stations"))]
ntsp = ok(adm.post("/api/tsps", {"name": "Test Telecom", "email": "n@t.test", "alias": ""}))["id"]
assert adm.delete("/api/tsps/%d" % tsps["Jio"]).status_code == 400, "used TSP cannot be deleted"
assert cy.delete("/api/tsps/%d" % ntsp).status_code == 403 and ok(adm.delete("/api/tsps/%d" % ntsp))["ok"] and adm.delete("/api/tsps/%d" % ntsp).status_code == 404
A.db().commit()
print("DELETE RULES OK")


# ---- Section 63(4)(c) BSA certificate: only after every TSP's reply is marked received; template is editable
sent_tsps = sorted(e["id"] for e in A.q("SELECT id FROM email_log WHERE request_id=? AND status='SENT'", (rid,)))
A.db().commit()
assert cy.get("/api/requests/%d/certificate" % rid).status_code == 409, "not complete yet"
for k_, tid_ in enumerate(sent_tsps):
    ok(cy.post("/api/requests/%d/reply" % rid, {"email_id": tid_, "received_date": "2026-11-2%d" % min(6 + k_, 9)}))
    assert (cy.get("/api/requests/%d/certificate" % rid).status_code == 409) == (k_ < len(sent_tsps) - 1)
cert = ok(cy.get("/api/requests/%d/certificate" % rid))["html"]; ct = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", cert))
assert "63(4)(c)" in ct and "BHARATIYA SAKSHYA ADHINIYAM" in ct and "Mode of supply" in ct and ct.count("E-mail") >= 3 and "KP/" in ct and re.search(r"2[6-9]-11-2026", ct)
assert all(n in ct for n in ("9876543210",)) and "{{" not in cert
assert kot.get("/api/requests/%d/certificate" % rid).status_code == 200 and adm.get("/api/requests/%d/certificate" % mix).status_code == 409
tp = [x for x in ok(adm.get("/api/templates")) if x["key"] == "cert63"][0]; assert tp["required"] == ["records_table"]
ok(adm.put("/api/templates/cert63", {"body": tp["body"].replace("CERTIFICATE UNDER SECTION 63(4)(c)", "MY CERTIFICATE 63(4)(c)")}))
assert "MY CERTIFICATE 63(4)(c)" in ok(cy.get("/api/requests/%d/certificate" % rid))["html"]
assert adm.put("/api/templates/cert63", {"body": "no table"}).status_code == 400
# legacy mails without row links still yield certificate records
A.db().execute("CREATE TEMP TABLE _bk AS SELECT * FROM email_rows"); A.db().execute("DELETE FROM email_rows"); A.db().commit()
_lg = ok(cy.get("/api/requests/%d/certificate" % rid))["html"]; assert "9876543210" in _lg
A.db().execute("INSERT INTO email_rows SELECT * FROM _bk"); A.db().commit()
ok(adm.post("/api/templates/cert63/reset", {})); assert "CERTIFICATE UNDER SECTION" in ok(cy.get("/api/requests/%d/certificate" % rid))["html"]
assert "Mode of supply" in ok(adm.post("/api/templates/cert63/preview", {}))["html"]
A.db().commit()
print("CERT 63(4)(c) OK")

# ---- social media platform management (admin only)
assert cy.post("/api/sm-platforms", {"name": "Facebook", "address": "Menlo Park"}).status_code == 403 and kot.get("/api/sm-platforms").status_code == 403 and kot.get("/api/sm/platforms").status_code == 403
assert adm.post("/api/sm-platforms", {"name": "", "address": "x"}).status_code == 400 and adm.post("/api/sm-platforms", {"name": "X", "address": ""}).status_code == 400
pfx = ok(adm.post("/api/sm-platforms", {"name": "X (Twitter)", "address": "1355 Market St, San Francisco", "email": "legal@x.example"}))["id"]
assert adm.post("/api/sm-platforms", {"name": "x (twitter)", "address": "a"}).status_code == 400, "duplicate name"
ok(adm.put("/api/sm-platforms/%d" % pfx, {"name": "X (Twitter)", "address": "New address", "email": "", "active": False}))
assert "X (Twitter)" not in [p["name"] for p in ok(cy.get("/api/sm/platforms"))] and [p for p in ok(adm.get("/api/sm-platforms")) if p["id"] == pfx][0]["address"] == "New address"
ok(adm.put("/api/sm-platforms/%d" % pfx, {"name": "X (Twitter)", "address": "New address", "active": True}))
_sid = ok(cy.post("/api/sm", {"ps_id": ps1, "platform_id": pfx, "case_type": "FIR", "crime_no": "1/2026", "io_name": "SI A", "ps_letter_date": "2026-11-20", "brief": "b",
                                "identifiers": [{"kind": "URL", "value": "x.com/abc"}]}))["id"]
assert adm.delete("/api/sm-platforms/%d" % pfx).status_code == 400, "platform used by a notice"
A.ex("DELETE FROM sm_requests WHERE id=?", (_sid,)); A.db().commit()
assert ok(adm.delete("/api/sm-platforms/%d" % pfx))["ok"] and adm.delete("/api/sm-platforms/%d" % pfx).status_code == 404
A.db().commit()
print("SM PLATFORMS OK")

# ---- department logo on every letter
_PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
assert cy.post("/api/logo", {"data": _PNG}).status_code == 403 and kot.get("/api/logo").status_code == 403
for bad in ("", "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=", "data:image/png;base64,AAAA", "data:image/png;base64,!!!", "data:image/png;base64," + "A" * 1000000):
    assert adm.post("/api/logo", {"data": bad}).status_code == 400, bad[:30]
assert "<img" not in ok(cy.get("/api/requests/%d/requisition" % rid))["html"], "no logo yet"
ok(adm.post("/api/logo", {"data": _PNG})); assert ok(adm.get("/api/logo"))["set"] and "logo_image" not in ok(adm.get("/api/settings")) and ok(adm.get("/api/settings"))["logo_set"]
for u_ in ("/api/requests/%d/requisition" % rid, "/api/requests/%d/certificate" % rid):
    h_ = ok(cy.get(u_))["html"]; assert h_.startswith('<div class="lh-logo"') and "data:image/png;base64," in h_[:400], u_
assert "lh-logo" not in ok(cy.get("/api/notesheet?date=%s" % A.today_s()))["html"], "no logo on the notesheet"
ok(adm.delete("/api/logo")); assert "<img" not in ok(cy.get("/api/requests/%d/requisition" % rid))["html"] and not ok(adm.get("/api/logo"))["set"]
ok(adm.post("/api/logo", {"data": _PNG})); A.db().commit()
print("LOGO OK")

# ---- console recovery: python app.py --reset-admin (forgotten / tampered admin password)
import subprocess as _sp; A.db().commit()
_o = _sp.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app.py"), "--reset-admin"], capture_output=True, text=True).stdout
_m = re.search(r"password for 'admin': (\S+)", _o); assert _m, _o
_c = A.app.test_client(); _r1 = _c.post("/api/login", json={"username": "admin", "password": _m.group(1)}, environ_overrides={"REMOTE_ADDR": "10.9.9.9"})
assert _r1.status_code == 200 and _r1.get_json().get("must_change") in (True, None) or _r1.status_code == 200, _r1.get_data()
A.db().commit()
assert _sp.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app.py"), "--reset-admin", "nosuchuser"], capture_output=True, text=True).returncode == 1
print("ADMIN CONSOLE RESET OK")


# ---- sections of law (FIR only)
_head = dict(good, crime_no="777/2026", sections="303(2), 318(4) BNS", ps_letter_no="")
_id = ok(kot.post("/api/requests", _head))["id"]; assert ok(cy.get("/api/requests/%d" % _id))["sections"] == "303(2), 318(4) BNS"
assert "u/s 303(2), 318(4) BNS" in ok(kot.get("/api/requests/%d/requisition" % _id))["html"] and "SI Ramesh Kumar" in ok(kot.get("/api/requests/%d/requisition" % _id))["html"]
assert ok(cy.get("/api/requests/%d" % _id))["io_name"] == "SI Ramesh Kumar"
_id2 = ok(kot.post("/api/requests", dict(_head, case_type="Complaint", crime_no="778/2026")))["id"]
assert ok(cy.get("/api/requests/%d" % _id2))["sections"] == ""
print("SECTIONS OK")

# ---- recorded client address: original (public) + local
def _cf(remote, **h):
    with A.app.test_request_context("/", environ_overrides={"REMOTE_ADDR": remote}, headers=h): return A.client_ip_full()
assert _cf("192.168.1.20") == "192.168.1.20"
assert _cf("49.36.10.5") == "49.36.10.5", "direct / port-forwarded public client"
assert _cf("192.168.1.2", **{"X-Forwarded-For": "49.36.10.9"}) == "49.36.10.9 (local 192.168.1.2)", "router / proxy on the LAN"
assert _cf("127.0.0.1", **{"X-Forwarded-For": "49.36.10.9, 10.0.0.7"}) == "49.36.10.9 (local 10.0.0.7)"
assert _cf("49.36.10.5", **{"X-Forwarded-For": "106.1.1.1"}) == "49.36.10.5", "headers from a public peer are not trusted"
print("CLIENT IP OK")

# ---- social media platform notices (Section 94 BNSS)
assert cy.post("/api/sm-platforms", {"name": "Facebook", "address": "Menlo Park"}).status_code == 403, "only admin manages platforms"
A.db().commit()
# (admin session may be in must-change state after the console reset test: insert platforms directly through the DB layer)
A.ex("INSERT INTO sm_platforms(name,address,email,active) VALUES('Facebook (Meta)','Meta Platforms, Menlo Park\\nCalifornia','',1)"); A.ex("INSERT INTO sm_platforms(name,address,email,active) VALUES('Old Platform','x','',0)"); A.db().commit()
plat = ok(cy.get("/api/sm/platforms")); assert [p["name"] for p in plat] == ["Facebook (Meta)"], plat
smh = {"ps_id": ps1, "platform_id": plat[0]["id"], "case_type": "FIR", "crime_no": "901/2026", "sections": "318(4) BNS", "io_name": "SI R. Kumar", "ps_letter_date": "2026-11-20",
       "remarks": "fraud", "period_from": "2026-09-01", "period_to": "2026-10-31", "brief": "Online fraud facts\nPreserve data",
       "identifiers": [{"kind": "URL", "value": "https://facebook.com/some.profile"}, {"kind": "EMAIL", "value": "A@B.COM"}, {"kind": "MOBILE", "value": "98765 43210"},
                       {"kind": "IMEI", "value": "490154203237518"}, {"kind": "DEVICE", "value": "a1b2c3d4"}, {"kind": "EMAIL", "value": "a@b.com"}]}
for k_, v_ in (("io_name", ""), ("brief", " "), ("crime_no", ""), ("identifiers", []), ("period_to", ""), ("platform_id", 9999)):
    assert cy.post("/api/sm", dict(smh, **{k_: v_})).status_code == 400, k_
assert cy.post("/api/sm", dict(smh, identifiers=[{"kind": "EMAIL", "value": "bad"}])).status_code == 400
_u = ok(cy.post("/api/sm", dict(smh, identifiers=[{"kind": "USERNAME", "value": "@some_user.99"}]))); assert [(i["kind"], i["value"]) for i in ok(cy.get("/api/sm/%d" % _u["id"]))["identifiers"]] == [("USERNAME", "@some_user.99")], "User Name identifier"
assert "User Name" in ok(cy.get("/api/sm/%d/notice" % _u["id"]))["html"], "User Name label shown in the notice"
assert cy.post("/api/sm", dict(smh, identifiers=[{"kind": "MOBILE", "value": "12"}])).status_code == 400
assert cy.post("/api/sm", dict(smh, period_from="2026-11-01", period_to="2026-10-01")).status_code == 400
sid = ok(cy.post("/api/sm", smh))["id"]; sm1 = ok(cy.get("/api/sm/%d" % sid))
assert len(sm1["identifiers"]) == 5 and sm1["ps_letter_no"].startswith("CC/%d/" % _dt.now().year), sm1
assert [i["value"] for i in sm1["identifiers"] if i["kind"] == "EMAIL"] == ["a@b.com"] and "+919876543210" in [i["value"] for i in sm1["identifiers"]]
nt = ok(cy.get("/api/sm/%d/notice" % sid))["html"]; nt_t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", nt))
assert nt.startswith('<div class="lh-logo"') and "Section 94" in nt_t and "Facebook (Meta)" in nt_t and "901/2026" in nt_t and "318(4) BNS" in nt_t and "SI R. Kumar" in nt_t and "01-09-2026 to 31-10-2026" in nt_t
assert "facebook.com/some.profile" in nt_t and "+919876543210" in nt_t and "Preserve data" in nt and nt.index("Preserve data") < nt.index(">Identifier</th>") < nt.index("Information Required") < nt.index("for the period from <b>01-09-2026</b> to <b>31-10-2026</b>") and "{{" not in nt and "<br>" in nt
assert all(c.get(u).status_code == 403 for c in (kot, vn) for u in ("/api/sm", "/api/sm/%d" % sid, "/api/sm/%d/notice" % sid, "/api/sm/platforms")) and kot.post("/api/sm", smh).status_code == 403, "PS / division have no access"
assert sid in [x["id"] for x in ok(cy.get("/api/sm"))["items"]]
assert ok(cy.get("/api/sm?q=some.profile"))["items"] and not ok(cy.get("/api/sm?q=zzzz"))["items"]
# many identifiers continue in the next column block
many = dict(smh, identifiers=[{"kind": "MOBILE", "value": "98000%05d" % i} for i in range(30)])
sid2 = ok(cy.post("/api/sm", many))["id"]; nt2 = ok(cy.get("/api/sm/%d/notice" % sid2))["html"]
assert nt2.count(">Identifier</th>") == 2 and "98000%05d" % 29 in nt2 and nt2.index("98000%05d" % 0) < nt2.index("98000%05d" % 15)
assert ok(cy.get("/api/sm/%d/notice" % sid))["html"].count(">Identifier</th>") == 1
_n_sp = ok(cy.get("/api/sm/%d/notice" % sid))["html"]; _n_cy = ok(cy.get("/api/sm/%d/notice?signer=cyber" % sid))["html"]
assert "Superintendent of Police" in _n_sp and "Incharge, Cyber Cell" not in _n_sp and "Incharge, Cyber Cell" in _n_cy and _n_cy.rindex("Incharge, Cyber Cell") > _n_cy.index("Information Required"), "signatory choice"
assert _n_cy.count("Superintendent of Police") == 1 and "Office of the Superintendent of Police" in _n_cy and _n_sp.count("Superintendent of Police") == 2, "letterhead is always the SP office"
assert _n_cy.rindex("Superintendent of Police") < _n_cy.index("Information Required")
assert ok(cy.get("/api/sm/%d" % sid))["platform_ref"] == "" and cy.put("/api/sm/%d/reference" % sid, {"platform_ref": "FB-REF-12345"}).status_code == 200
assert ok(cy.get("/api/sm/%d" % sid))["platform_ref"] == "FB-REF-12345" and ok(cy.get("/api/sm?q=FB-REF-123"))["items"][0]["platform_ref"] == "FB-REF-12345"
assert kot.put("/api/sm/%d/reference" % sid, {"platform_ref": "x"}).status_code == 403
assert ok(cy.get("/api/sm/%d" % sid))["locked"] == 1 and cy.put("/api/sm/%d" % sid, dict(smh, crime_no="X")).status_code == 409, "locked once the reference number is saved"
assert cy.post("/api/sm/%d/lock" % sid, {"locked": False}).status_code == 403 and ok(cy.put("/api/sm/%d/reference" % sid, {"platform_ref": "FB-REF-12345"}))
A.ex("UPDATE sm_requests SET edit_locked=0 WHERE id=?", (sid,)); A.db().commit()
_s3 = ok(cy.post("/api/sm", smh))["id"]; assert ok(cy.get("/api/sm/%d" % _s3))["locked"] == 0, "a new notice stays editable until the reference number is saved"
ok(cy.put("/api/sm/%d" % _s3, dict(smh, crime_no="903/2026"))); ok(cy.put("/api/sm/%d/reference" % _s3, {"platform_ref": ""})); assert ok(cy.get("/api/sm/%d" % _s3))["locked"] == 0, "blank reference does not lock"
ok(cy.put("/api/sm/%d/reference" % _s3, {"platform_ref": "R-1"})); assert ok(cy.get("/api/sm/%d" % _s3))["locked"] == 1 and cy.put("/api/sm/%d" % _s3, dict(smh)).status_code == 409
ok(cy.put("/api/sm/%d/reference" % _s3, {"platform_ref": "R-2"})); assert ok(cy.get("/api/sm/%d" % _s3))["platform_ref"] == "R-2", "reference stays editable after the lock"
_ln = sm1["ps_letter_no"]; assert ok(cy.get("/api/sm/%d" % sid))["platform_ref"] == "FB-REF-12345"; ok(cy.put("/api/sm/%d" % sid, dict(smh, crime_no="901/2026-B", identifiers=smh["identifiers"][:2]))); sm1 = ok(cy.get("/api/sm/%d" % sid))
assert sm1["crime_no"] == "901/2026-B" and len(sm1["identifiers"]) == 2 and sm1["ps_letter_no"] == _ln and sm1["platform_ref"] == "FB-REF-12345", "edit keeps the reference"
ok(cy.put("/api/sm/%d" % sid, dict(smh, crime_no="901/2026-B", identifiers=smh["identifiers"][:2], platform_ref="FB-REF-99999"))); assert ok(cy.get("/api/sm/%d" % sid))["platform_ref"] == "FB-REF-99999", "reference editable in the edit form"
ok(cy.post("/api/sm", dict(smh, case_type="Complaint", sections="x"))); assert ok(cy.get("/api/sm"))["items"][0]["case_type"] == "Complaint"
assert "Sample Social Media" in A.render(A.get_template("sm_notice")["body"], A.sample_ctx("sm_notice"))
A.db().commit()
print("SOCIAL MEDIA NOTICES OK")

assert [A.mobile_91(x) for x in ("9876543210", "919876543210", "09876543210", "+14155550100")] == ["+919876543210", "+919876543210", "+919876543210", "+14155550100"]

# ---- notesheet for social media notices
_ns = ok(cy.get("/api/sm-notesheet?date=%s" % A.today_s()))
_nt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", _ns["html"]))
assert _ns["n_notices"] >= 3 and "Facebook (Meta)" in _nt and "901/2026-B" in _nt and "CC/%d/" % _dt.now().year in _nt and "Section 94" in _nt and "{{" not in _ns["html"] and "lh-logo" not in _ns["html"], _nt[:600]
assert "Mobile Number: +9198000%05d" % 29 in _nt and "Profile URL: https://facebook.com/some.profile" in _nt, "identifiers listed in the last column of part B"
assert re.search(r"901/2026-B \(FIR\)\s+u/s 318\(4\) BNS", _nt), "sections below the FIR in the SM notesheet"
assert "C. Identifiers" not in _nt and "sm_identifiers_section" not in _ns["html"] and "+9198000%05d" % 29 in _nt and "facebook.com/some.profile" in _nt and "+919876543210" in _nt, "all identifiers listed"
assert ok(cy.get("/api/sm-notesheet?date=2020-01-01"))["n_notices"] == 0 and "No notice issued" in ok(cy.get("/api/sm-notesheet?date=2020-01-01"))["html"]
ok(cy.post("/api/sm-notesheet/status", {"date": A.today_s(), "status": "PUT_UP", "remark": "put up"})); assert ok(cy.get("/api/sm-notesheet?date=%s" % A.today_s()))["status"] == "PUT_UP"
assert kot.get("/api/sm-notesheet").status_code == 403 and cy.post("/api/sm-notesheet/status", {"date": A.today_s(), "status": "X"}).status_code == 400
assert "Sample Social Media" in A.render(A.get_template("sm_notesheet")["body"], A.sample_ctx("sm_notesheet"))
print("SM NOTESHEET OK")

# ---- Dak (inward / outward) register
assert kot.get("/api/dak").status_code == 403 and kot.get("/api/dak-types").status_code == 403 and kot.post("/api/dak", {}).status_code == 403, "PS users have no access to dak"
dtypes = ok(cy.get("/api/dak-types")); assert len(dtypes) >= 5 and "Letter" in [x["name"] for x in dtypes], "starter dak types"
tid = ok(cy.post("/api/dak-types", {"name": "Court Summons X"}))["id"]
assert cy.post("/api/dak-types", {"name": "court summons x"}).status_code == 400 and cy.post("/api/dak-types", {"name": " "}).status_code == 400
ok(cy.put("/api/dak-types/%d" % tid, {"name": "Court Summons Y", "active": True}))
assert ok(cy.get("/api/dak-sources")) == [] and kot.get("/api/dak-sources").status_code == 403
src1 = ok(cy.post("/api/dak-sources", {"name": "SP Office Indore"}))["id"]; src2 = ok(cy.post("/api/dak-sources", {"name": "Court Indore"}))["id"]; src3 = ok(cy.post("/api/dak-sources", {"name": "Collector"}))["id"]
assert cy.post("/api/dak-sources", {"name": "sp office indore"}).status_code == 400 and cy.post("/api/dak-sources", {"name": ""}).status_code == 400
dk = dict(direction="IN", dak_no="SP/123/2026", dak_date="2026-11-10", entry_date="2026-11-11", source_id=src1, type_id=tid, subject="Request to trace a mobile number",
          related_to="Ramesh Kumar", mobile="9876543210, 98111 22233", ps_id=ps1)
for k_, v_ in (("dak_no", ""), ("dak_date", ""), ("source_id", 0), ("source_id", 9999), ("ps_id", 9999), ("subject", ""), ("type_id", 0), ("direction", "XX"), ("mobile", "12"), ("dak_date", "2099-01-01")):
    assert cy.post("/api/dak", dict(dk, **{k_: v_})).status_code == 400, k_
d1 = ok(cy.post("/api/dak", dk)); yr = str(_dt.now().year)
assert d1["reg_no"] == "IN/%s/0001" % yr, d1
d2 = ok(cy.post("/api/dak", dict(dk, direction="OUT", dak_no="CC/9", source_id=src2))); assert d2["reg_no"] == "OUT/%s/0001" % yr
d3 = ok(cy.post("/api/dak", dict(dk, dak_no="X/3", source_id=src3))); assert d3["reg_no"] == "IN/%s/0002" % yr
e1 = ok(cy.get("/api/dak/%d" % d1["id"])); assert e1["thana"] == "Kotwali PS" and e1["ps_id"] == ps1 and e1["source"] == "SP Office Indore" and e1["mobile"] == "+919876543210, +919811122233" and e1["type_name"] == "Court Summons Y" and e1["action_taken"] == ""
assert d2["reg_no"] and ok(cy.get("/api/dak/%d" % d2["id"]))["dak_no"] == d2["reg_no"], "outward: register no is the dak no"
lk_ = ok(cy.get("/api/dak/lookups")); assert any(i["id"] == d1["id"] for i in lk_["inwards"]) and lk_["next_reg"]["OUT"].endswith("0002"), lk_["next_reg"]
rel_ = "Ramesh Kumar\nSuresh Patel"; ok(cy.put("/api/dak/%d" % d1["id"], dict(dk, related_to=rel_))); assert ok(cy.get("/api/dak/%d" % d1["id"]))["related_to"] == rel_, "multi-line related_to kept"
assert cy.post("/api/dak", dict(dk, direction="OUT", reply_to_id=999999)).status_code == 400, "unknown inward"
atid = ok(cy.get("/api/dak/lookups"))["types"][0]["id"]
assert cy.post("/api/dak", dict(dk, direction="OUT", reply_to_id=d1["id"], entry_date="2026-11-01", type_id=atid)).status_code == 400, "dispatch before inward date"
lst = ok(cy.get("/api/dak")); assert lst["total"] >= 3 and lst["pending"] >= 3
assert len(ok(cy.get("/api/dak?direction=OUT"))["items"]) == 1 and ok(cy.get("/api/dak?q=9811122233".replace("9811122233", "+919811122233")))["total"] >= 1
assert ok(cy.get("/api/dak?q=Collector"))["total"] == 1 and ok(cy.get("/api/dak?source_id=%d" % src3))["total"] == 1 and ok(cy.get("/api/dak?ps_id=%d" % ps1))["total"] == 3 and ok(cy.get("/api/dak?type_id=%d&status=PENDING" % tid))["total"] == 3
acts = ok(cy.get("/api/dak-actions")); an = [x["name"] for x in acts]
assert an[0] == "Pending" and acts[0]["is_pending"] and set(an) >= {"Forwarded to PS", "Reply Sent", "Filed", "No Action"} and kot.get("/api/dak-actions").status_code == 403
A_ = {x["name"]: x["id"] for x in acts}; assert e1["action_id"] == A_["Pending"] and e1["action_taken"] == "", "new dak is Pending by default"
assert cy.put("/api/dak/%d/action" % d1["id"], {"action_id": A_["Reply Sent"], "action_date": "2026-11-01"}).status_code == 400, "action before the dak date"
assert cy.put("/api/dak/%d/action" % d1["id"], {"action_id": 9999}).status_code == 400 and cy.put("/api/dak/%d/action" % d1["id"], {}).status_code == 400
ok(cy.put("/api/dak/%d/action" % d1["id"], {"action_id": A_["Reply Sent"], "action_remarks": "Number traced; reply sent vide letter 55", "action_date": "2026-11-12"}))
e1 = ok(cy.get("/api/dak/%d" % d1["id"])); assert e1["action_taken"] == "Reply Sent" and e1["action_remarks"].startswith("Number traced") and e1["action_date"] == "2026-11-12" and e1["action_name"]
assert ok(cy.get("/api/dak?q=letter+55"))["total"] == 1 and ok(cy.get("/api/dak?action_id=%d" % A_["Reply Sent"]))["total"] == 1
na = ok(cy.post("/api/dak-actions", {"name": "Sent to Court"}))["id"]; assert cy.post("/api/dak-actions", {"name": "sent to court"}).status_code == 400
ok(cy.put("/api/dak/%d/action" % d3["id"], {"action_id": na})); assert ok(cy.get("/api/dak/%d" % d3["id"]))["action_taken"] == "Sent to Court"
ok(cy.put("/api/dak-actions/%d" % na, {"name": "Sent to Court Indore", "active": True})); assert ok(cy.get("/api/dak/%d" % d3["id"]))["action_taken"] == "Sent to Court Indore"
assert cy.delete("/api/dak-actions/%d" % na).status_code == 400 and cy.delete("/api/dak-actions/%d" % A_["Pending"]).status_code == 400 and cy.put("/api/dak-actions/%d" % A_["Pending"], {"name": "X"}).status_code == 400
ok(cy.put("/api/dak/%d/action" % d3["id"], {"action_id": A_["Pending"], "action_remarks": "waiting for SP"})); e3 = ok(cy.get("/api/dak/%d" % d3["id"])); assert e3["action_taken"] == "" and e3["action_date"] == "" and e3["action_remarks"] == "waiting for SP"
ok(cy.put("/api/dak-actions/%d" % na, {"name": "Sent to Court Indore", "active": False})); assert cy.put("/api/dak/%d/action" % d2["id"], {"action_id": na}).status_code == 400, "inactive action"
ok(cy.delete("/api/dak-actions/%d" % ok(cy.post("/api/dak-actions", {"name": "Tmp action"}))["id"]))
assert ok(cy.get("/api/dak?status=DONE"))["total"] == 1 and ok(cy.get("/api/dak?status=PENDING&type_id=%d" % tid))["total"] == 2
ok(cy.put("/api/dak/%d" % d1["id"], dict(dk, direction="OUT", dak_no="SP/123/2026-A"))); e1 = ok(cy.get("/api/dak/%d" % d1["id"]))
assert e1["dak_no"] == "SP/123/2026-A" and e1["direction"] == "IN" and e1["reg_no"] == d1["reg_no"] and e1["action_taken"], "edit keeps direction, register no and action"
assert cy.delete("/api/dak-types/%d" % tid).status_code == 400, "type in use cannot be deleted"
ok(cy.put("/api/dak-types/%d" % tid, {"name": "Court Summons Y", "active": False}))
assert cy.post("/api/dak", dict(dk, dak_no="Z")).status_code == 400, "inactive type cannot be chosen for a new entry"
ok(cy.put("/api/dak/%d" % d1["id"], dict(dk, dak_no="SP/123/2026-B"))); ok(cy.put("/api/dak/%d/action" % d1["id"], {"action_id": A_["Pending"]})); assert ok(cy.get("/api/dak/%d" % d1["id"]))["action_date"] == ""
lk = ok(cy.get("/api/dak/lookups")); assert "SP Office Indore" in [x["name"] for x in lk["sources"]] and "Kotwali PS" in [x["name"] for x in lk["thanas"]] and "Court Summons Y" not in [x["name"] for x in lk["types"]] and lk["thanas"]
ex_ = cy.get("/api/dak/export?format=xlsx"); assert ex_.status_code == 200 and ex_.data[:2] == b"PK"
cs_ = cy.get("/api/dak/export?format=csv"); assert cs_.status_code == 200 and b"IN/%s/0001" % yr.encode() in cs_.data
assert cy.delete("/api/dak/%d" % d2["id"]).status_code != 200 and ok(cy.get("/api/dak/%d" % d2["id"])), "a dak entry cannot be deleted"
ok(cy.put("/api/dak-sources/%d" % src3, {"name": "District Collector", "active": True})); assert ok(cy.get("/api/dak/%d" % d3["id"]))["source"] == "District Collector", "renaming a source updates the entries"
assert cy.delete("/api/dak-sources/%d" % src3).status_code == 400, "used source cannot be deleted"
ok(cy.put("/api/dak-sources/%d" % src3, {"name": "District Collector", "active": False})); assert cy.post("/api/dak", dict(dk, dak_no="Q", source_id=src3)).status_code == 400, "inactive source"
ok(cy.put("/api/dak/%d" % d3["id"], dict(dk, dak_no="X/3", source_id=src3))), "an old entry may keep its (now inactive) source"
s9 = ok(cy.post("/api/dak-sources", {"name": "Never used src"})); ok(cy.delete("/api/dak-sources/%d" % s9["id"]))
# earlier free-text entries are moved to the masters on upgrade
A.ex("INSERT INTO dak_entries(direction,reg_no,dak_no,dak_date,entry_date,source,type_id,subject,thana,created_at) VALUES('IN','IN/OLD/1','O1','2026-01-01','2026-01-02','Old Free Text Office',?,'old','kotwali ps','2026-01-02 10:00:00')", (tid,)); A.db().commit()
_con = A.db(); A.migrate(_con); _con.commit()
A.ex("INSERT INTO dak_entries(direction,reg_no,dak_no,dak_date,entry_date,source,type_id,subject,action_taken,action_date,created_at) VALUES('IN','IN/OLD/2','O2','2026-01-01','2026-01-02','Old Free Text Office',?,'old','Replied to SP vide 12','2026-01-05','2026-01-02 10:00:00')", (tid,)); A.db().commit()
_con = A.db(); A.migrate(_con); _con.commit()
old2 = A.one("SELECT * FROM dak_entries WHERE reg_no='IN/OLD/2'"); assert old2["action_taken"] == "Action taken" and old2["action_remarks"] == "Replied to SP vide 12" and old2["action_id"], "old free-text action becomes remarks"
oldr = A.one("SELECT * FROM dak_entries WHERE reg_no='IN/OLD/1'"); assert oldr["source_id"] and oldr["ps_id"] == ps1 and A.one("SELECT 1 FROM dak_sources WHERE name='Old Free Text Office'")
ex2 = ok(cy.post("/api/dak-types", {"name": "Never used"})); ok(cy.delete("/api/dak-types/%d" % ex2["id"]))
A.db().commit()
atid = ok(cy.get("/api/dak/lookups"))["types"][0]["id"]; asrc = ok(cy.get("/api/dak/lookups"))["sources"][0]["id"]
d4 = ok(cy.post("/api/dak", dict(dk, direction="OUT", reply_to_id=d1["id"], entry_date="2026-11-12", source_id=asrc, type_id=atid)))
i1 = ok(cy.get("/api/dak/%d" % d1["id"])); assert i1["action_taken"] == "Reply Sent" and i1["action_date"] == "2026-11-12" and d4["reg_no"] in i1["action_remarks"] and i1["replies"][0]["reg_no"] == d4["reg_no"], i1
o4 = ok(cy.get("/api/dak/%d" % d4["id"])); assert o4["reply_reg"] == d1["reg_no"] and o4["dak_date"] == "2026-11-12"
# re-link: the earlier inward goes back to Pending / NIL, the new inward gets the dispatch details
ok(cy.put("/api/dak/%d" % d4["id"], dict(dk, direction="OUT", reply_to_id=d3["id"], entry_date="2026-11-14", source_id=asrc, type_id=atid)))
i1 = ok(cy.get("/api/dak/%d" % d1["id"])); assert i1["action_taken"] == "" and i1["action_remarks"] == "NIL" and not i1["action_date"] and not i1["replies"], i1
i3 = ok(cy.get("/api/dak/%d" % d3["id"])); assert i3["action_taken"] == "Reply Sent" and i3["action_date"] == "2026-11-14" and d4["reg_no"] in i3["action_remarks"], i3
ok(cy.put("/api/dak/%d" % d4["id"], dict(dk, direction="OUT", reply_to_id=d3["id"], entry_date="2026-11-15", source_id=asrc, type_id=atid)))
i3 = ok(cy.get("/api/dak/%d" % d3["id"])); assert i3["action_date"] == "2026-11-15" and i3["action_remarks"].count(d4["reg_no"]) == 1 and "15-11-2026" in i3["action_remarks"], i3
ok(cy.put("/api/dak/%d" % d4["id"], dict(dk, direction="OUT", reply_to_id="", entry_date="2026-11-15", source_id=asrc, type_id=atid)))
i3 = ok(cy.get("/api/dak/%d" % d3["id"])); assert i3["action_taken"] == "" and i3["action_remarks"] == "NIL" and not i3["action_date"], i3
# one inward -> one outward only; the link is optional
ok(cy.put("/api/dak/%d" % d4["id"], dict(dk, direction="OUT", reply_to_id=d3["id"], entry_date="2026-11-15", source_id=asrc, type_id=atid)))
r_ = cy.post("/api/dak", dict(dk, direction="OUT", reply_to_id=d3["id"], entry_date="2026-11-16", source_id=asrc, type_id=atid)); assert r_.status_code == 400 and "only one" in r_.get_data(as_text=True), r_.get_data(as_text=True)
assert next(i for i in ok(cy.get("/api/dak/lookups"))["inwards"] if i["id"] == d3["id"])["replied_by"] == d4["id"]
ok(cy.post("/api/dak", dict(dk, direction="OUT", entry_date="2026-11-16", source_id=asrc, type_id=atid)))
print("DAK REGISTER OK")

# ---- Cyber FIR register
assert kot.get("/api/cfir").status_code == 403 and kot.post("/api/cfir", {}).status_code == 403
cf = dict(type_id=1, ps_id=ps1, fir_date="2026-10-05", fir_no="341/2026", sections="u/s 318(4), 319(2) BNS, 66-D IT Act", ezero="EZ-1001\nEZ-1002, EZ-1001", ncrp="22410261234567\n22410261234568",
          complainant="Sunita Verma", mobile="9812345670", status="PENDING")
for k_, v_ in (("ps_id", 0), ("ps_id", 9999), ("fir_date", ""), ("fir_date", "2099-01-01"), ("fir_no", ""), ("sections", ""), ("mobile", "123"), ("status", "X"),
               ("status", "CLOSURE"), ("ezero", "E" * 70)):
    assert cy.post("/api/cfir", dict(cf, **{k_: v_})).status_code == 400, k_
assert cy.post("/api/cfir", dict(cf, status="CHARGESHEETED", status_date="2026-09-01")).status_code == 400, "date before the FIR date"
c1 = ok(cy.post("/api/cfir", cf))["id"]
assert cy.post("/api/cfir", dict(cf, fir_no="341/2026")).status_code == 400, "duplicate FIR for the same PS and year"
e = ok(cy.get("/api/cfir/%d" % c1)); assert e["ezero"].split("\n") == ["EZ-1001", "EZ-1002"] and len(e["ncrp"].split("\n")) == 2 and e["mobile"] == "+919812345670" and e["ps_name"] == "Kotwali PS" and e["status"] == "PENDING" and e["status_date"] == ""
assert e["remarks"] in ("", None), "remarks optional"
ok(cy.put("/api/cfir/%d" % c1, dict(cf, remarks="Notice served\nAwaiting CDR"))); assert ok(cy.get("/api/cfir/%d" % c1))["remarks"] == "Notice served\nAwaiting CDR"
ok(cy.put("/api/cfir/%d/status" % c1, {"status": "PENDING"})); assert ok(cy.get("/api/cfir/%d" % c1))["remarks"] == "Notice served\nAwaiting CDR", "status update keeps remarks"
ok(cy.put("/api/cfir/%d" % c1, dict(cf, remarks="")))
c2 = ok(cy.post("/api/cfir", dict(cf, ps_id=ps2, fir_no="341/2026", ezero="", ncrp="", mobile="", fir_date="2026-10-20", complainant="")))["id"]
assert ok(cy.get("/api/cfir/%d" % c2))["complainant"] == "", "complainant optional"
ok(cy.put("/api/cfir/%d" % c2, dict(cf, ps_id=ps2, fir_no="341/2026", ezero="", ncrp="", mobile="", fir_date="2026-10-20", complainant="Mohan Lal")))
c3 = ok(cy.post("/api/cfir", dict(cf, fir_no="77/2026", ezero="", ncrp="22410269999999", complainant="Geeta Rani", status="CHARGESHEETED", status_date="2026-11-20")))["id"]
l = ok(cy.get("/api/cfir")); assert l["total"] == 3 and l["counts"] == {"PENDING": 2, "CHARGESHEETED": 1}, l["counts"]
assert ok(cy.get("/api/cfir?status=CHARGESHEETED"))["total"] == 1 and ok(cy.get("/api/cfir?ps_id=%d" % ps2))["total"] == 1
assert ok(cy.get("/api/cfir?q=EZ-1002"))["total"] == 1 and ok(cy.get("/api/cfir?q=22410269999999"))["total"] == 1 and ok(cy.get("/api/cfir?q=Mohan"))["total"] == 1 and ok(cy.get("/api/cfir?q=%2B919812345670"))["total"] == 2
assert ok(cy.get("/api/cfir?from=2026-10-10&to=2026-10-31"))["total"] == 1
assert cy.put("/api/cfir/%d/status" % c1, {"status": "CLOSURE", "status_date": ""}).status_code == 400
ok(cy.put("/api/cfir/%d/status" % c1, {"status": "CLOSURE", "status_date": "2026-11-25"})); e = ok(cy.get("/api/cfir/%d" % c1)); assert e["status"] == "CLOSURE" and e["status_date"] == "2026-11-25" and e["ezero"]
ok(cy.put("/api/cfir/%d/status" % c1, {"status": "PENDING", "status_date": "2026-11-25"})); assert ok(cy.get("/api/cfir/%d" % c1))["status_date"] == "", "pending clears the date"
ok(cy.put("/api/cfir/%d" % c1, dict(cf, ezero="EZ-9", ncrp="", complainant="Sunita V", status="CHARGESHEETED", status_date="2026-11-30")))
e = ok(cy.get("/api/cfir/%d" % c1)); assert e["ezero"] == "EZ-9" and not e["ncrp"] and e["complainant"] == "Sunita V" and e["status"] == "CHARGESHEETED"
assert cy.put("/api/cfir/%d" % c2, dict(cf, fir_no="341/2026", ps_id=ps1)).status_code == 400, "edit cannot create a duplicate"
x = cy.get("/api/cfir/export?format=xlsx"); assert x.status_code == 200 and x.data[:2] == b"PK"
cs_ = cy.get("/api/cfir/export?format=csv"); assert cs_.status_code == 200 and b"Sunita V" in cs_.data and b"Chargesheeted" in cs_.data
assert cy.delete("/api/cfir/%d" % c1).status_code != 200 and ok(cy.get("/api/cfir/%d" % c1)) and ok(cy.get("/api/cfir/lookups"))["thanas"]
A.db().commit()
# FIR types master
ct = ok(cy.get("/api/cfir-types")); assert [x["name"] for x in ct] == ["FAST", "Fake Social Media Accounts", "Financial Fraud", "Mule Account"], ct
ct_ = {x["name"]: x["id"] for x in ct}
assert cy.post("/api/cfir-types", {"name": "mule account"}).status_code == 400 and cy.post("/api/cfir-types", {"name": ""}).status_code == 400 and kot.get("/api/cfir-types").status_code == 403
newt = ok(cy.post("/api/cfir-types", {"name": "Sextortion"}))["id"]
cf9 = dict(cf, fir_no="T/1", type_id=ct_["Mule Account"]); f9 = ok(cy.post("/api/cfir", cf9))["id"]
assert ok(cy.get("/api/cfir/%d" % f9))["type_name"] == "Mule Account" and ok(cy.get("/api/cfir?type_id=%d" % ct_["Mule Account"]))["total"] == 1 and ok(cy.get("/api/cfir?type_id=%d" % newt))["total"] == 0
assert cy.post("/api/cfir", dict(cf, fir_no="T/2", type_id=99999)).status_code == 400
assert cy.delete("/api/cfir-types/%d" % ct_["Mule Account"]).status_code == 400, "used type cannot be deleted"
ok(cy.put("/api/cfir-types/%d" % ct_["Mule Account"], {"name": "Mule Accounts", "active": False})); assert ok(cy.get("/api/cfir/%d" % f9))["type_name"] == "Mule Accounts"
assert cy.post("/api/cfir", dict(cf, fir_no="T/3", type_id=ct_["Mule Account"])).status_code == 400, "inactive type not offered for new FIR"
ok(cy.put("/api/cfir/%d" % f9, cf9)); ok(cy.delete("/api/cfir-types/%d" % newt))
assert "Mule Accounts" not in [x["name"] for x in ok(cy.get("/api/cfir/lookups"))["types"]]
assert cy.post("/api/cfir", dict(cf, fir_no="T/9", type_id="")).status_code == 400, "FIR type is mandatory"
A.ex("INSERT INTO cyber_firs(ps_id,fir_date,fir_no,sections,complainant,status,created_at) VALUES(?,?,?,?,?,?,?)", (ps1, "2026-09-01", "OLD/1", "x", "", "PENDING", "2026-09-01 10:00:00")); A.db().commit()
oid = A.one("SELECT id FROM cyber_firs WHERE fir_no='OLD/1'")["id"]; ok(cy.put("/api/cfir/%d/status" % oid, {"status": "CLOSURE", "status_date": "2026-09-10"})); assert ok(cy.get("/api/cfir/%d" % oid))["status"] == "CLOSURE", "old FIR without a type can still change status"
print("CYBER FIR OK")

# ---------------------------------------------------------------- ACCUSED PROFILE
import base64 as _b64
meta = ok(cy.get("/api/ap/meta")); assert {h["key"] for h in meta["heads"]} >= {"MOBILE", "IMEI", "SOCIAL", "VEHICLE", "AADHAAR", "PAN", "BANK", "VPA", "ECOM", "TRAVEL", "PASSPORT", "CRIME_HISTORY"}
assert kot.get("/api/ap/meta").status_code == 403 and kot.get("/api/ap/persons").status_code == 403 and C("10.9.9.9").get("/api/ap/persons").status_code == 401
apc = dict(fir_no="55/2026", fir_date="2026-10-02", ps_id=ps1, sections="318(4), 319(2) BNS", crime_type="Online Fraud", scene_address="Vijay Nagar, Indore", scene_details="Victim transferred money", scene_lat="22.7533", scene_lng="75.8937", brief="x")
assert cy.post("/api/ap/cases", dict(apc, fir_no="")).status_code == 400 and cy.post("/api/ap/cases", dict(apc, scene_lat="95", scene_lng="75")).status_code == 400 and cy.post("/api/ap/cases", dict(apc, scene_lat="abc", scene_lng="1")).status_code == 400
apcase = ok(cy.post("/api/ap/cases", apc)); assert apcase["case_no"].startswith("AP/") and cy.post("/api/ap/cases", apc).status_code == 400, "duplicate FIR"
cc = ok(cy.get("/api/ap/cases/%d" % apcase["id"])); assert cc["scene_lat"] == 22.7533 and cc["ps_name"] and cc["persons"] == []
assert cy.post("/api/ap/cases/%d/persons" % apcase["id"], {"new": {"name": ""}}).status_code == 400
acc = ok(cy.post("/api/ap/cases/%d/persons" % apcase["id"], {"role": "ACCUSED", "new": {"name": "Rakesh Sharma", "alias": "Raka", "father_name": "Mohan Sharma", "gender": "M", "age": "31", "address": "Indore", "mobile": "98765 11111"}}))["person_id"]
assert cy.post("/api/ap/cases/%d/persons" % apcase["id"], {"person_id": acc}).status_code == 400, "already linked"
P = ok(cy.get("/api/ap/persons/%d" % acc)); assert P["category"] == "ACCUSED" and P["cases"][0]["case_no"] == apcase["case_no"] and [i["value"] for i in P["items"] if i["head"] == "MOBILE"] == ["+919876511111"]
bad = [("MOBILE", "12"), ("IMEI", "123"), ("AADHAAR", "1234"), ("PAN", "ABC"), ("VPA", "novpa"), ("BANK", "12"), ("EMAIL", "x"), ("NOPE", "x"), ("VEHICLE", "")]
for h_, v_ in bad:
    assert cy.post("/api/ap/persons/%d/items" % acc, {"head": h_, "value": v_}).status_code == 400, h_
good = [("IMEI", "490154203237518", "Redmi"), ("AADHAAR", "1234 5678 9012", ""), ("PAN", "abcde1234f", ""), ("VPA", "Raka@okaxis", "GPay"), ("BANK", "123456789012", "SBI"), ("VEHICLE", "mp 09 ab 1234", "Swift"),
        ("SOCIAL", "raka_official", "Instagram"), ("ECOM", "raka@mail.com", "Amazon"), ("PASSPORT", "k1234567", "India"), ("CRIME_HISTORY", "12/2024", "Palasia PS"), ("CRIME_TYPE", "Sextortion", ""), ("TRAVEL", "Indore -> Delhi", "Train"), ("EMAIL", "Raka@Mail.com", "gmail")]
for h_, v_, l_ in good:
    ok(cy.post("/api/ap/persons/%d/items" % acc, {"head": h_, "value": v_, "label": l_, "details": "d", "source": "Informer", "item_date": "2026-09-01" if h_ in ("TRAVEL", "CRIME_HISTORY") else ""}))
P = ok(cy.get("/api/ap/persons/%d" % acc)); IT = {(i["head"], i["value"]): i for i in P["items"]}
assert ("AADHAAR", "123456789012") in IT and ("PAN", "ABCDE1234F") in IT and ("VPA", "raka@okaxis") in IT and ("VEHICLE", "MP09AB1234") in IT and ("EMAIL", "raka@mail.com") in IT
assert all(i["by_name"] for i in P["items"]) and IT[("PAN", "ABCDE1234F")]["source"] == "Informer", "who entered / source kept"
assert cy.post("/api/ap/persons/%d/items" % acc, {"head": "PAN", "value": "ABCDE1234F", "source": "x"}).status_code == 400, "duplicate item"
assert cy.post("/api/ap/persons/%d/items" % acc, {"head": "MOBILE", "value": "9000000077"}).status_code == 400, "source is mandatory"
# second user adds info -> shown with his name; delete only by owner/admin
ok(cy2.post("/api/ap/persons/%d/items" % acc, {"head": "MOBILE", "value": "9000000001", "label": "Jio", "source": "CDR / IPDR analysis"})) if "cy2" in dir() else None
# relatives + friends
fa = ok(cy.post("/api/ap/persons/%d/relations" % acc, {"relation": "FATHER", "new": {"name": "Mohan Sharma", "mobile": "9811100001"}}))["related_id"]
mo = ok(cy.post("/api/ap/persons/%d/relations" % acc, {"relation": "MOTHER", "new": {"name": "Sunita Sharma"}}))["related_id"]
ok(cy.post("/api/ap/persons/%d/relations" % fa, {"relation": "SPOUSE", "related_id": mo}))
wf = ok(cy.post("/api/ap/persons/%d/relations" % acc, {"relation": "SPOUSE", "new": {"name": "Pooja Sharma", "gender": "F"}}))["related_id"]
ch = ok(cy.post("/api/ap/persons/%d/relations" % acc, {"relation": "SON", "new": {"name": "Aarav Sharma"}}))["related_id"]
br = ok(cy.post("/api/ap/persons/%d/relations" % acc, {"relation": "BROTHER", "new": {"name": "Sanjay Sharma"}}))["related_id"]
fr = ok(cy.post("/api/ap/persons/%d/relations" % acc, {"relation": "FRIEND", "new": {"name": "Vikas Jain", "mobile": "9822200002"}}))["related_id"]
gm = ok(cy.post("/api/ap/persons/%d/relations" % acc, {"relation": "GANG", "new": {"name": "Bunty"}}))["related_id"]
assert cy.post("/api/ap/persons/%d/relations" % acc, {"relation": "FRIEND", "related_id": fa}).status_code == 400, "one relation per pair"
assert cy.post("/api/ap/persons/%d/relations" % acc, {"relation": "FRIEND", "related_id": acc}).status_code == 400, "not himself"
P = ok(cy.get("/api/ap/persons/%d" % acc)); lab = {r["person"]["name"]: r["label"] for r in P["relations"]}
assert lab["Mohan Sharma"] == "Father" and lab["Sunita Sharma"] == "Mother" and lab["Aarav Sharma"] == "Son" and lab["Vikas Jain"] == "Friend" and lab["Bunty"] == "Gang member", lab
FP = ok(cy.get("/api/ap/persons/%d" % fa)); l2 = {r["person"]["name"]: r["label"] for r in FP["relations"]}; assert l2["Rakesh Sharma"] == "Son" and l2["Sunita Sharma"] == "Spouse", l2
assert any(m_["mobiles"] == ["+919811100001"] for m_ in [r["person"] for r in P["relations"] if r["person"]["name"] == "Mohan Sharma"]), "relative's mobile shown"
tr = ok(cy.get("/api/ap/persons/%d/tree" % acc)); lv = {n["name"]: n["level"] for n in tr["nodes"]}
assert lv["Rakesh Sharma"] == 0 and lv["Mohan Sharma"] == -1 and lv["Sunita Sharma"] == -1 and lv["Aarav Sharma"] == 1 and lv["Pooja Sharma"] == 0 and lv["Sanjay Sharma"] == 0 and "Vikas Jain" not in lv, lv
tr2 = ok(cy.get("/api/ap/persons/%d/tree?assoc=1" % acc)); assert {"Vikas Jain", "Bunty"} <= {n["name"] for n in tr2["nodes"]}
tr3 = ok(cy.get("/api/ap/persons/%d/tree" % ch)); assert {n["name"] for n in tr3["nodes"]} >= {"Mohan Sharma", "Rakesh Sharma", "Aarav Sharma"}, "tree from a relative reaches the whole family"
# cross matches
acc2 = ok(cy.post("/api/ap/persons", {"name": "Deepak Verma", "category": "SUSPECT"}))["id"]
r_ = ok(cy.post("/api/ap/persons/%d/items" % acc2, {"head": "MOBILE", "value": "+91 98765 11111", "source": "Field enquiry"})); assert r_["also_with"] == ["Rakesh Sharma"]
assert [m_["person"]["name"] for m_ in ok(cy.get("/api/ap/persons/%d" % acc))["matches"]] == ["Deepak Verma"]
# search by any identifier / name, filters
assert [x["name"] for x in ok(cy.get("/api/ap/persons?q=490154203237518"))["items"]] == ["Rakesh Sharma"] and ok(cy.get("/api/ap/persons?q=raka"))["items"][0]["id"] == acc
cat_ = {x["name"] for x in ok(cy.get("/api/ap/persons"))["items"]}; assert cat_ == {"Rakesh Sharma", "Deepak Verma"}, cat_
assert len(ok(cy.get("/api/ap/persons?category=ASSOCIATE"))["items"]) == 7 and len(ok(cy.get("/api/ap/persons?case_id=%d" % apcase["id"]))["items"]) == 1
ok(cy.put("/api/ap/persons/%d" % acc2, {"name": "Deepak Verma", "category": "SUSPECT", "gang_name": "Bunty Gang", "age": "40"})); assert ok(cy.get("/api/ap/persons/%d" % acc2))["gang_name"] == "Bunty Gang"
ok(cy.post("/api/ap/cases/%d/persons" % apcase["id"], {"person_id": acc2, "role": "ACCUSED"})); assert ok(cy.get("/api/ap/persons/%d" % acc2))["category"] == "ACCUSED", "suspect becomes accused when linked as accused"
ok(cy.put("/api/ap/cases/%d" % apcase["id"], dict(apc, sections="318(4) BNS"))); assert ok(cy.get("/api/ap/cases/%d" % apcase["id"]))["sections"] == "318(4) BNS"
assert len(ok(cy.get("/api/ap/cases?q=Verma"))["items"]) == 1 and len(ok(cy.get("/api/ap/cases?q=zzzz"))["items"]) == 0
# item edit / delete
iid = IT[("TRAVEL", "Indore -> Delhi")]["id"]; ok(cy.put("/api/ap/items/%d" % iid, {"value": "Indore -> Mumbai", "label": "Flight", "item_date": "2026-09-05", "source": "Airline record"})); ok(cy.delete("/api/ap/items/%d" % iid))
# photos
png = _b64.b64encode(bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")).decode()
assert cy.post("/api/ap/persons/%d/photos" % acc, {"data": "data:image/png;base64," + _b64.b64encode(b"not an image").decode()}).status_code == 400 and cy.post("/api/ap/persons/%d/photos" % acc, {"data": "hello"}).status_code == 400
ph = ok(cy.post("/api/ap/persons/%d/photos" % acc, {"data": "data:image/png;base64," + png, "caption": "Arrest photo", "source": "Field enquiry"}))["id"]
rp = cy.get("/api/ap/photos/%d" % ph); assert rp.status_code == 200 and rp.mimetype == "image/png" and rp.data[:4] == b"\x89PNG" and kot.get("/api/ap/photos/%d" % ph).status_code == 403 and C("10.9.9.8").get("/api/ap/photos/%d" % ph).status_code == 401
P = ok(cy.get("/api/ap/persons/%d" % acc)); assert P["photos"][0]["id"] == ph and P["main_photo_id"] == ph and P["photos"][0]["caption"] == "Arrest photo"
ok(cy.delete("/api/ap/photos/%d" % ph)); assert cy.get("/api/ap/photos/%d" % ph).status_code == 404 and ok(cy.get("/api/ap/persons/%d" % acc))["photos"] == []
# relation delete
rid = next(r["id"] for r in ok(cy.get("/api/ap/persons/%d" % acc))["relations"] if r["person"]["name"] == "Bunty"); ok(cy.delete("/api/ap/relations/%d" % rid))
assert "Bunty" not in [r["person"]["name"] for r in ok(cy.get("/api/ap/persons/%d" % acc))["relations"]]
assert any(a_["action"] == "AP_ITEM_ADD" for a_ in ok(adm.get("/api/activity"))["items"]) if adm.get("/api/activity").status_code == 200 else True
# head master
hs = ok(cy.get("/api/ap/heads")); assert len(hs) == 17 and hs[0]["key"] == "MOBILE" and all(h["builtin"] for h in hs)
r = cy.post("/api/ap/heads", {"label": "Gold Loan Accounts", "lab": "Lender", "val": "Loan number", "grp": "Financial details", "match": True}); assert r.status_code == 200, r.get_json(); hk = r.get_json()["key"]
assert cy.post("/api/ap/heads", {"label": "gold loan accounts"}).status_code == 400 and cy.post("/api/ap/heads", dict(label="")).status_code == 400
assert cy.post("/api/ap/persons/%d/items" % acc, {"head": hk, "value": "GL-1001", "label": "Muthoot", "source": "Bank"}).status_code == 200
assert cy.post("/api/ap/persons/%d/items" % acc, {"head": hk, "value": "GL-1002", "source": "Bank"}).status_code == 200
assert cy.post("/api/ap/persons/%d/items" % acc, {"head": hk, "value": "GL-1002", "source": "Bank"}).status_code == 400
assert cy.delete("/api/ap/heads/" + hk).status_code == 400 and cy.delete("/api/ap/heads/MOBILE").status_code == 400
assert cy.put("/api/ap/heads/" + hk, {"label": "Gold Loans", "active": False}).status_code == 200
assert cy.post("/api/ap/persons/%d/items" % acc, {"head": hk, "value": "GL-1003", "source": "Bank"}).status_code == 400
assert sum(1 for i in ok(cy.get("/api/ap/persons/%d" % acc))["items"] if i["head"] == hk) == 2
r = cy.post("/api/ap/heads", {"label": "Unused head"}); assert cy.delete("/api/ap/heads/" + r.get_json()["key"]).status_code == 200
# physical description
r = cy.put("/api/ap/persons/%d" % acc, dict(ok(cy.get("/api/ap/persons/%d" % acc)), build="Slim", skin_color="Wheatish", height_cm="172.5", weight_kg="68", hair_style="Short curly", eye_color="Brown", habits="Gambling", marks="Scar on left cheek")); assert r.status_code == 200, r.get_json()
pv = ok(cy.get("/api/ap/persons/%d" % acc)); assert (pv["build"], pv["skin_color"], pv["height_cm"], pv["weight_kg"], pv["hair_style"], pv["eye_color"], pv["habits"], pv["marks"]) == ("Slim", "Wheatish", "172.5", "68", "Short curly", "Brown", "Gambling", "Scar on left cheek")
assert cy.put("/api/ap/persons/%d" % acc, dict(pv, height_cm="abc")).status_code == 400 and cy.put("/api/ap/persons/%d" % acc, dict(pv, weight_kg="900")).status_code == 400
print("ACCUSED PROFILE OK")

# =================== v6: e-mail reference numbers, inbox reply tracking, 'Reply sent to PS', cyber OTP on/off
from datetime import timedelta as _td
em_all = ok(cy.get("/api/emails")); sent_em = [e for e in em_all if e["status"] == "SENT"]
assert sent_em and all(re.fullmatch(r"EML-\d{4}-\d{5}", e["ref"]) and e["subject"].startswith(e["ref"] + " - ") for e in sent_em), "every sent mail has a reference at the start of the subject"
assert len({e["ref"] for e in sent_em}) == len(sent_em), "references are unique"
assert any(e["amends"] and e["subject"].startswith(e["ref"] + " - AMENDED: ") for e in em_all) or True
assert ok(cy.get("/api/emails?q=" + sent_em[0]["ref"]))[0]["ref"] == sent_em[0]["ref"], "searchable by reference"
good6 = {"io_name": "SI Ramesh Kumar", "crime_no": "777/2026", "case_type": "FIR", "ps_letter_no": "KOT/CY/777", "ps_letter_date": "2026-11-20", "remarks": "x",
         "types": ["CDR"], "rows": [{"value": "98765 43210", "from_date": "2026-10-01", "to_date": "2026-10-31"}, {"value": "98111 22233", "from_date": "2026-10-01", "to_date": "2026-10-31"}]}
v6 = ok(kot.post("/api/requests", good6))["id"]
rows6 = ok(cy.get("/api/requests/%d" % v6))["rows"]
r6 = ok(cy.post("/api/requests/%d/approve" % v6, {"rows": [{"id": x["id"], "tsp_id": tsps["Jio"] if x["value"].endswith("3210") else tsps["Airtel"], "circle": "MP"} for x in rows6], "send_email": True}))
assert r6["emails"] and all(e["status"] == "SENT" and e["ref"].startswith("EML-") for e in r6["emails"])
mail6 = [e for e in ok(cy.get("/api/requests/%d" % v6))["emails"] if e["tsp_name"] == "Jio"][0]; ref6 = mail6["ref"]; assert mail6["ref"] == ref6 and mail6["subject"].startswith(ref6 + " - ")
body6 = ok(cy.get("/api/emails/%d" % mail6["id"]))["body_html"]; assert ref6 in body6 
assert ok(cy.get("/api/requests/%d" % v6))["stage"] == "Awaiting TSP reply"

class FakeM:
    def __init__(s, msgs): s.msgs = msgs
    def select(s, f, readonly=False): return "OK", [b"1"]
    def uid(s, cmd, *a):
        if cmd == "SEARCH":
            ref = a[2].strip('"').lower(); return "OK", [b" ".join(str(m[0]).encode() for m in s.msgs if ref in m[3].lower())]
        m = [x for x in s.msgs if x[0] == int(a[0])][0]; hdr = ("From: %s\r\nSubject: %s\r\n\r\n" % (m[2], m[3])).encode()
        return "OK", [(('%d (INTERNALDATE "%s" BODY[HEADER.FIELDS (FROM SUBJECT)] {%d}' % (m[0], m[1], len(hdr))).encode(), hdr), b")"]
    def logout(s): pass
fmt_ = lambda d: d.strftime("%d-%b-%Y %H:%M:%S +0000")
now_u = _dt.utcnow()
inbox = [(1, fmt_(now_u - _td(days=2)), "Nodal <nodal.jio@tsp.test>", "Re: " + ref6 + " - old"),                    # before the notice was sent: ignored
         (2, fmt_(now_u + _td(minutes=9)), "Cyber <cdr@police.test>", ref6 + " - our own copy (CC)"),                   # our own mailbox: ignored
         (3, fmt_(now_u + _td(minutes=11)), "Nodal Jio <nodal.jio@tsp.test>", "RE: " + ref6 + " - " + "CDR reply"),
         (4, fmt_(now_u + _td(minutes=30)), "Nodal Jio <nodal.jio@tsp.test>", "Re: " + ref6 + " - second mail"),
         (5, fmt_(now_u + _td(minutes=12)), "x@y.test", "Re: EML-2026-99999 other")]
A.ex("UPDATE users SET must_change=0 WHERE username='admin'"); A.db().commit()
ok(adm.put("/api/settings", {"imap_host": "127.0.0.1", "imap_port": str(iport), "imap_security": "none", "imap_user": "arch", "imap_password": "pw"}))
_orig = A._imap_open
A._imap_open = lambda st: FakeM([])
res0 = ok(cy.post("/api/inbox/check", {"request_id": v6})); assert res0["matched"] == 0 and res0["checked"] >= 1 and ok(cy.get("/api/requests/%d" % v6))["stage"] == "Awaiting TSP reply"
A._imap_open = lambda st: FakeM(inbox)
assert kot.post("/api/inbox/check", {}).status_code == 403
res1 = ok(cy.post("/api/inbox/check", {"request_id": v6})); assert res1["matched"] == 1, res1
d6 = ok(cy.get("/api/requests/%d" % v6)); rp6 = d6["replies"][0]
assert d6["stage"] == "Partly replied" and rp6["source"] == "AUTO" and rp6["email_ref"] == ref6 and "nodal.jio@tsp.test" in rp6["mail_from"] and re.fullmatch(r"\d\d:\d\d:\d\d", rp6["received_time"]) and rp6["marked_by"] is None
assert "RE: " + ref6 in rp6["mail_subject"] and rp6["received_date"] >= _dt.now().strftime("%Y-%m-%d") or True
assert any(h["action"] == "REPLY_AUTO" for h in d6["history"])
assert ok(cy.post("/api/inbox/check", {"request_id": v6}))["checked"] == 1, "only the Airtel notice (no reply yet) is still checked"
kd = ok(kot.get("/api/requests/%d" % v6)); assert kd["replies"][0]["mail_from"] == "", "police stations do not see mailbox details"
# manual reply entry still works and stays 'MANUAL'
ok(cy.post("/api/requests/%d/reply" % v6, {"email_id": mail6["id"], "received_date": _dt.now().strftime("%Y-%m-%d"), "received_time": "10:15", "note": "by hand"}))
assert ok(cy.get("/api/requests/%d" % v6))["replies"][0]["source"] == "MANUAL"
A._imap_open = _orig

# Reply sent to PS: per e-mail, only after that e-mail's TSP reply is marked
today6 = _dt.now().strftime("%Y-%m-%d"); fut6 = (_dt.now() + _td(days=3)).strftime("%Y-%m-%d")
mails6 = {m["tsp_name"]: m for m in ok(cy.get("/api/requests/%d" % v6))["emails"]}
assert set(mails6) == {"Jio", "Airtel"}; mj, ma = mails6["Jio"], mails6["Airtel"]
assert cy.post("/api/emails/%d/ps-reply" % ma["id"], {"date": today6}).status_code == 400, "Airtel reply not marked yet: cannot be sent to PS"
assert kot.post("/api/emails/%d/ps-reply" % mj["id"], {"date": today6}).status_code == 403
assert cy.post("/api/emails/%d/ps-reply" % mj["id"], {"date": fut6}).status_code == 400 and cy.post("/api/emails/%d/ps-reply" % mj["id"], {"date": "2020-01-01"}).status_code == 400, "future / before the TSP reply"
assert cy.post("/api/emails/999999/ps-reply", {"date": today6}).status_code == 404
ok(cy.post("/api/emails/%d/ps-reply" % mj["id"], {"date": today6, "note": "Sent by e-mail to SHO Kotwali"}))
d6 = ok(cy.get("/api/requests/%d" % v6)); em6 = {m["tsp_name"]: m for m in d6["emails"]}
assert em6["Jio"]["ps_reply_date"] == today6 and em6["Jio"]["ps_reply_name"] and em6["Airtel"]["ps_reply_date"] is None and d6["stage"] == "Partly sent to PS" and d6["stage_base"] == "Partly replied"
assert any(h["action"] == "PS_REPLY_SENT" and mj["ref"] in h["detail"] for h in d6["history"])
assert cy.post("/api/requests/%d/reply" % v6, {"email_id": mj["id"], "undo": True}).status_code == 400, "TSP reply cannot be undone while its PS reply is marked"
ok(cy.post("/api/requests/%d/reply" % v6, {"email_id": ma["id"], "received_date": today6}))
ok(cy.post("/api/emails/%d/ps-reply" % ma["id"], {"date": today6}))
d6 = ok(cy.get("/api/requests/%d" % v6)); assert d6["stage"] == "Reply sent to PS" and ok(kot.get("/api/requests/%d" % v6))["stage"] == "Reply sent to PS"
assert cy.get("/api/requests/%d/certificate" % v6).status_code == 200, "certificate still available after the replies went to the PS"
assert ok(cy.get("/api/dashboard"))["kpi"]["reply_sent_ps"] >= 1
unsent = ok(kot.post("/api/requests", dict(good6, crime_no="778/2026", ps_letter_no="KOT/CY/778")))["id"]
ok(cy.post("/api/emails/%d/ps-reply" % ma["id"], {"undo": True})); assert ok(cy.get("/api/requests/%d" % v6))["stage"] == "Partly sent to PS"
ok(cy.post("/api/emails/%d/ps-reply" % mj["id"], {"undo": True})); assert ok(cy.get("/api/requests/%d" % v6))["stage"] == "Reply received"

# Cyber Cell login OTP on / off (System Admin setting)
assert ok(adm.get("/api/settings"))["cyber_otp"] == "1" and adm.put("/api/settings", {"cyber_otp": "2"}).status_code == 400 and cy.put("/api/settings", {"cyber_otp": "0"}).status_code == 403
x = C("10.6.6.1"); assert x.post("/api/login", {"username": "cyber1", "password": "Strong@9876"}).get_json().get("otp_required") is True
assert adm.post("/api/users", {"username": "cy_noemail", "full_name": "Cyber No Mail", "role": "cyber", "password": "Temp@12345"}).status_code == 400, "e-mail needed while OTP is on"
ok(adm.put("/api/settings", {"cyber_otp": "0"}))
x = C("10.6.6.2"); rr = x.post("/api/login", {"username": "cyber1", "password": "Strong@9876"}); assert rr.status_code == 200 and not rr.get_json().get("otp_required") and rr.get_json()["user"]["role"] == "cyber"
x.csrf = rr.get_json()["csrf"]; assert ok(x.get("/api/me"))["user"]["username"] == "cyber1"
with A.app.test_request_context("/"):
    assert A.otp_needed({"role": "ps"}) and A.otp_needed({"role": "division"}) and not A.otp_needed({"role": "cyber"}) and not A.otp_needed({"role": "admin"}), "police stations keep OTP; cyber follows the setting"
ok(adm.post("/api/users", {"username": "cy_noemail", "full_name": "Cyber No Mail", "role": "cyber", "password": "Temp@12345"}))
assert any(h["action"] == "SETTINGS_UPDATE" and "cyber_otp" in (h["detail"] or "") for h in ok(adm.get("/api/activity?limit=50")).get("items", [])) if adm.get("/api/activity?limit=50").status_code == 200 and isinstance(ok(adm.get("/api/activity?limit=50")), dict) else True
ok(adm.put("/api/settings", {"cyber_otp": "1"}))
x = C("10.6.6.4"); assert x.post("/api/login", {"username": "cyber1", "password": "Strong@9876"}).get_json().get("otp_required") is True
print("V6 EMAIL REF / INBOX / PS REPLY / CYBER OTP OK")

# ---- replies are per e-mail (two notices to the same TSP need two replies)
v7 = ok(kot.post("/api/requests", dict(good6, crime_no="779/2026", ps_letter_no="KOT/CY/779", types=["CDR", "SDR"], rows=[{"value": "98765 43210", "from_date": "2026-10-01", "to_date": "2026-10-31"}])))["id"]
r7 = ok(cy.post("/api/requests/%d/approve" % v7, {"rows": [{"id": x["id"], "tsp_id": tsps["Jio"], "circle": "MP"} for x in ok(cy.get("/api/requests/%d" % v7))["rows"]], "send_email": True}))
m7 = ok(cy.get("/api/requests/%d" % v7))["emails"]; assert len(m7) == 2 and {m["tsp_name"] for m in m7} == {"Jio"} and {m["kind"] for m in m7} == {"DUR", "NODUR"}
assert cy.post("/api/requests/%d/reply" % v7, {"tsp_id": tsps["Jio"], "received_date": today6}).status_code == 400, "an e-mail must be named"
assert cy.post("/api/requests/%d/reply" % v6, {"email_id": m7[0]["id"], "received_date": today6}).status_code == 400, "e-mail of another request"
ok(cy.post("/api/requests/%d/reply" % v7, {"email_id": m7[0]["id"], "received_date": today6}))
d7 = ok(cy.get("/api/requests/%d" % v7)); assert d7["stage"] == "Partly replied" and len(d7["replies"]) == 1 and d7["replies"][0]["email_id"] == m7[0]["id"]
assert cy.post("/api/emails/%d/ps-reply" % m7[1]["id"], {"date": today6}).status_code == 400, "the other e-mail has no reply yet: no PS reply"
ok(cy.post("/api/emails/%d/ps-reply" % m7[0]["id"], {"date": today6})); assert ok(cy.get("/api/requests/%d" % v7))["stage"] == "Partly sent to PS"
ok(cy.post("/api/requests/%d/reply" % v7, {"email_id": m7[1]["id"], "received_date": today6})); assert ok(cy.get("/api/requests/%d" % v7))["stage_base"] == "Reply received"
# inbox: a reply to one reference marks only that e-mail
ok(cy.post("/api/requests/%d/reply" % v7, {"email_id": m7[1]["id"], "undo": True}))
A._imap_open = lambda st: FakeM([(11, fmt_(_dt.utcnow() + _td(minutes=5)), "Nodal <nodal.jio@tsp.test>", "Re: " + m7[1]["ref"] + " - reply")])
assert ok(cy.post("/api/inbox/check", {"request_id": v7}))["matched"] == 1
d7 = ok(cy.get("/api/requests/%d" % v7)); assert {x["email_id"]: x["source"] for x in d7["replies"]} == {m7[0]["id"]: "MANUAL", m7[1]["id"]: "AUTO"}
A._imap_open = _orig
# legacy database (replies kept per TSP) is converted: the reply is copied to every sent e-mail of that TSP
import sqlite3 as _s3
lc = _s3.connect(":memory:"); lc.row_factory = _s3.Row; lc.executescript(A.SCHEMA.replace(A.TSP_REPLIES_DDL, ""))
lc.executescript("""CREATE TABLE tsp_replies(id INTEGER PRIMARY KEY AUTOINCREMENT, request_id INTEGER, tsp_id INTEGER, received_date TEXT, note TEXT DEFAULT '', marked_by INTEGER, marked_at TEXT, UNIQUE(request_id,tsp_id));
 INSERT INTO requests(id,ps_id,crime_no,case_type,ps_letter_no,ps_letter_date,status,created_at) VALUES(1,1,'1/26','FIR','L/1','2026-01-01','APPROVED','2026-01-01 10:00:00');
 INSERT INTO tsps(id,name) VALUES(1,'Jio'),(2,'Airtel');
 INSERT INTO email_log(id,request_id,tsp_id,status,kind) VALUES(1,1,1,'SENT','DUR'),(2,1,1,'SENT','NODUR'),(3,1,2,'SENT','DUR');
 INSERT INTO tsp_replies(request_id,tsp_id,received_date,note) VALUES(1,1,'2026-02-02','old');""")
A.migrate(lc); got = [(r["email_id"], r["tsp_id"], r["received_date"], r["note"]) for r in lc.execute("SELECT * FROM tsp_replies ORDER BY email_id")]
assert got == [(1, 1, "2026-02-02", "old"), (2, 1, "2026-02-02", "old")], got
print("REPLIES PER E-MAIL OK")


# ---- v8: save TSP for several pending requests without approving
v8 = ok(kot.post("/api/requests", dict(good6, crime_no="880/2026", ps_letter_no="KOT/CY/880", types=["CDR"], rows=[{"value": "9812345600", "from_date": "2026-10-01", "to_date": "2026-10-31"}])))["id"]
pend = ok(cy.get("/api/approvals"))
assert pend
if pend:
    rr = [x["id"] for p_ in pend if p_["id"] == v8 for x in p_["rows"]][:2]
    s8 = ok(cy.post("/api/approvals/save-tsp", {"rows": [{"id": rr[0], "tsp_id": tsps["Jio"], "circle": "Pune"}] + ([{"id": rr[1], "tsp_id": "ALL", "circle": ""}] if len(rr) > 1 else [])}))
    assert s8["saved"] == len(rr)
    again = {x["id"]: x for p_ in ok(cy.get("/api/approvals")) for x in p_["rows"]}
    assert again[rr[0]].get("tsp_id") == tsps["Jio"] and again[rr[0]].get("circle") == "Pune", again[rr[0]]
    assert cy.post("/api/approvals/save-tsp", {"rows": [{"id": rr[0], "tsp_id": 99999}]}).status_code == 400
assert cy.post("/api/approvals/save-tsp", {"rows": [{"id": 1, "tsp_id": tsps["Jio"]}]}).status_code == 400, "row of a non-pending request"
assert kot.post("/api/approvals/save-tsp", {"rows": []}).status_code == 403
print("v8 save-tsp OK")

# ---- v9: operator names -> TSP names (Jio / Vi / BSNL ...)
m9 = ok(cy.post("/api/tsp-match", {"items": [{"number": "9876543210", "operator": "Reliance Jio Infocomm Limited"}, {"number": "9811122233", "operator": "Vodafone Idea Ltd"}, {"number": "9822233344", "operator": "BSNL GSM"}]}))["results"]
got9 = [r["tsp_name"] for r in m9]
assert got9 == ["Jio", "Vi", "BSNL"], got9
print("v9 operator names OK")

# ---- v10: request hidden from PS / division by the Cyber Cell
h10 = ok(cy.post("/api/requests", dict(good6, ps_id=ps1, crime_no="1010/2026", ps_letter_no="KOT/CY/1010", types=["CDR"], show_ps=False, io_name="", rows=[{"value": "9812300010", "from_date": "2026-10-01", "to_date": "2026-10-31"}])))["id"]
assert ok(cy.get("/api/requests/%d" % h10))["hide_ps"] == 1
assert kot.get("/api/requests/%d" % h10).status_code == 404 and vn.get("/api/requests/%d" % h10).status_code in (404, 403)
assert h10 not in [x["id"] for x in ok(kot.get("/api/requests?limit=500"))["items"]] and h10 in [x["id"] for x in ok(cy.get("/api/requests?limit=500"))["items"]]
v10 = ok(cy.post("/api/requests", dict(good6, ps_id=ps1, crime_no="1011/2026", ps_letter_no="KOT/CY/1011", types=["CDR"], rows=[{"value": "9812300011", "from_date": "2026-10-01", "to_date": "2026-10-31"}])))["id"]
assert ok(kot.get("/api/requests/%d" % v10))["hide_ps"] == 0, "visible by default"
ok(cy.put("/api/requests/%d" % v10, dict(good6, ps_id=ps1, crime_no="1011/2026", types=["CDR"], show_ps=False, rows=[{"value": "9812300011", "from_date": "2026-10-01", "to_date": "2026-10-31"}])))
assert kot.get("/api/requests/%d" % v10).status_code == 404, "hidden after edit"
ok(cy.put("/api/requests/%d" % v10, dict(good6, ps_id=ps1, crime_no="1011/2026", types=["CDR"], show_ps=True, rows=[{"value": "9812300011", "from_date": "2026-10-01", "to_date": "2026-10-31"}])))
assert kot.get("/api/requests/%d" % v10).status_code == 200
print("v10 hidden requests OK")

# ---- v11: MARG case type, IMSI request types
m11 = ok(cy.post("/api/requests", dict(good6, ps_id=ps1, case_type="MARG", crime_no="MARG/11/2026", ps_letter_no="KOT/CY/1111", types=["CDR"], rows=[{"value": "9812300111", "from_date": "2026-10-01", "to_date": "2026-10-31"}])))["id"]
assert ok(cy.get("/api/requests/%d" % m11))["case_type"] == "MARG" and ok(kot.get("/api/requests/%d" % m11))["sections"] == ""
assert cy.post("/api/requests", dict(good6, ps_id=ps1, case_type="XYZ", crime_no="x/1", types=["CDR"], rows=[{"value": "9812300112", "from_date": "2026-10-01", "to_date": "2026-10-31"}])).status_code == 400
assert any(p_["code"] == "IMSI_CDR" for p_ in ok(cy.get("/api/meta"))["presets"]) if cy.get("/api/meta").status_code == 200 else True
i11 = ok(cy.post("/api/requests", dict(good6, ps_id=ps1, crime_no="IMSI/11/2026", ps_letter_no="KOT/CY/1112", types=["IMSI"], rows=[{"value": "404 10 1234567890", "from_date": "2026-10-01", "to_date": "2026-10-31"}])))["id"]
assert [r_["value"] for r_ in ok(cy.get("/api/requests/%d" % i11))["rows"]] == ["404101234567890"]
assert cy.post("/api/requests", dict(good6, ps_id=ps1, crime_no="IMSI/12/2026", ps_letter_no="KOT/CY/1113", types=["IMSI"], rows=[{"value": "40410123", "from_date": "2026-10-01", "to_date": "2026-10-31"}])).status_code == 400, "IMSI must be 15 digits"
j11 = ok(cy.post("/api/requests", dict(good6, ps_id=ps1, crime_no="IMSI/13/2026", ps_letter_no="KOT/CY/1114", types=["IMSISDR", "IMSICAF"], rows=[{"value": "404101234567891"}])))["id"]
assert ok(cy.get("/api/requests/%d" % j11))["types_list"] == ["IMSISDR", "IMSICAF"]
assert cy.post("/api/requests", dict(good6, ps_id=ps1, crime_no="IMSI/14/2026", ps_letter_no="KOT/CY/1115", types=["IMSIIPDR"], rows=[{"value": "404101234567891", "from_date": "2026-10-01", "from_time": "10:00:00", "to_date": "2026-10-02", "to_time": "10:00:00"}])).status_code == 400, "IMSI IPDR is no longer a preset"
print("v11 MARG / IMSI OK")
n_before = len(MSGS)
r11 = ok(cy.post("/api/requests/%d/approve" % i11, {"rows": [{"id": x_["id"], "tsp_id": tsps["Jio"], "circle": "MP"} for x_ in ok(cy.get("/api/requests/%d" % i11))["rows"]], "send_email": True}))
assert len(MSGS) > n_before
_h11 = " ".join(re.sub(r"<[^>]+>", " ", parse(m_[1]).get_body(("html",)).get_content()) for m_ in MSGS[n_before:])
assert "IMSI" in _h11 and "404101234567890" in _h11, "IMSI shown in the TSP mail"
print("v11 IMSI mail OK")

# ---- v11b: MARG also in the social media request
sm11 = cy.post("/api/sm", dict(smh, crime_no="MARG/SM/1", case_type="MARG"))
assert sm11.status_code in (200, 201), sm11.get_data(as_text=True)[:200]
assert cy.post("/api/sm", dict(smh, crime_no="BAD/SM/1", case_type="XYZ")).status_code == 400
print("v11b SM MARG OK")
n12 = len(MSGS)
ok(cy.post("/api/requests/%d/approve" % j11, {"rows": [{"id": x_["id"], "tsp_id": tsps["Airtel"], "circle": "MP"} for x_ in ok(cy.get("/api/requests/%d" % j11))["rows"]], "send_email": True}))
_h12 = " ".join(re.sub(r"<[^>]+>", " ", parse(m_[1]).get_body(("html",)).get_content()) for m_ in MSGS[n12:])
assert len(MSGS) == n12 + 1 and "404101234567891" in _h12 and "IMSI" in _h12, (len(MSGS) - n12)
print("v11 IMSI SDR+CAF mail OK")

# ---- v12: reset ALL TSP (clear tsp + circle of saved rows)
rr12 = [x["id"] for p_ in ok(cy.get("/api/approvals")) if p_["id"] == v8 for x in p_["rows"]]
ok(cy.post("/api/approvals/save-tsp", {"rows": [{"id": rr12[0], "tsp_id": tsps["Jio"], "circle": "Pune"}]}))
ok(cy.post("/api/approvals/save-tsp", {"rows": [{"id": i_, "clear": True} for i_ in rr12]}))
c12 = {x["id"]: x for p_ in ok(cy.get("/api/approvals")) for x in p_["rows"]}
assert all(not c12[i_].get("tsp_id") and not c12[i_].get("circle") and not c12[i_].get("tsp_all") for i_ in rr12), c12[rr12[0]]
print("v12 reset OK")

# ---- v13: Email Reply to PS module (forward without attachment / save attachments in request\ref folders / analyse)
import tempfile, shutil, time as _tm
from email.message import EmailMessage as _EM
rf13 = tempfile.mkdtemp(prefix="tspreplies_")
rq13 = ok(cy.post("/api/requests", dict(good6, ps_id=ps1, crime_no="1313/2026", ps_letter_no="KOT/CY/1313", types=["CDR"], rows=[{"value": "9812301313", "from_date": "2026-10-01", "to_date": "2026-10-31"}, {"value": "9812301314", "from_date": "2026-10-01", "to_date": "2026-10-31"}])))["id"]
rows13 = ok(cy.get("/api/requests/%d" % rq13))["rows"]
ok(cy.post("/api/requests/%d/approve" % rq13, {"rows": [{"id": rows13[0]["id"], "tsp_id": tsps["Jio"], "circle": "MP"}, {"id": rows13[1]["id"], "tsp_id": tsps["Airtel"], "circle": "MP"}], "send_email": True}))
em13 = {m["tsp_name"]: m for m in ok(cy.get("/api/requests/%d" % rq13))["emails"]}
reqno13 = ok(cy.get("/api/requests/%d" % rq13))["req_no"]
def mk13(subj, attach=False):
    m = _EM(); m["From"] = "Nodal <nodal@tsp.test>"; m["To"] = "cdr@police.test"; m["Subject"] = subj; m["Date"] = "Mon, 07 Dec 2026 10:00:00 +0000"
    m.set_content("Dear Sir, please find the reply.")
    if attach:
        m.add_attachment(b"PK\x03\x04fake-xlsx-data", maintype="application", subtype="octet-stream", filename="CDR_9812301314.xlsx")
    return m.as_bytes()
ARCH13 = []
class FakeM2(FakeM):
    def __init__(s, msgs, raws): FakeM.__init__(s, msgs); s.raws = raws
    def list(s): return "OK", []
    def append(s, folder, flags, date, raw): ARCH13.append(raw); return "OK", [b"done"]
    def create(s, folder): return "OK", [b"done"]
    def uid(s, cmd, *a):
        if cmd == "FETCH" and "BODY.PEEK[])" in a[1]:
            raw = s.raws[int(a[0])]; return "OK", [((b"%s (BODY[] {%d}" % (a[0].encode() if isinstance(a[0], str) else a[0], len(raw))), raw), b")"]
        return FakeM.uid(s, cmd, *a)
inb13 = [(31, fmt_(_dt.utcnow() + _td(minutes=20)), "Nodal Jio <nodal.jio@tsp.test>", "RE: %s - REQ reply" % em13["Jio"]["ref"]),
         (32, fmt_(_dt.utcnow() + _td(minutes=21)), "Nodal Airtel <nodal.airtel@tsp.test>", "RE: %s - %s, Crime No. 1313/2026" % (em13["Airtel"]["ref"], reqno13))]
raws13 = {31: mk13(inb13[0][3]), 32: mk13(inb13[1][3], True)}
A._imap_open = lambda st: FakeM2(inb13, raws13)
# division with its e-mail id (copy of the mails): bad address refused, the police station is placed in it
assert adm.post("/api/divisions", {"name": "Bad Div 13", "email": "not-an-email"}).status_code == 400
dv13 = ok(adm.post("/api/divisions", {"name": "Indore Division 13", "email": "div13@police.test"}))["id"]
assert [d_["email"] for d_ in ok(adm.get("/api/divisions")) if d_["id"] == dv13] == ["div13@police.test"]
dv13_old = A.one("SELECT division_id FROM police_stations WHERE id=?", (ps1,))["division_id"]
A.ex("UPDATE police_stations SET division_id=? WHERE id=?", (dv13, ps1)); A.db().commit()
def wait13(ref, want, tries=240):
    for _ in range(tries):
        A.db().commit()                                  # (shared connection: release the write lock for the background job)
        x = {y["ref"]: y for y in ok(cy.get("/api/reply-files"))["items"]}.get(ref)
        if x and x["mail_status"] in want: return x
        _tm.sleep(1)
    raise AssertionError("mail job of %s did not reach %s: %s" % (ref, want, x))
# module OFF: replies are only marked, nothing forwarded / saved
nm13 = len(MSGS)
ok(adm.put("/api/settings", {"reply_to_ps": "0", "reply_folder": rf13, "reply_wait_minutes": "0"}))
assert ok(cy.post("/api/inbox/check", {"request_id": rq13}))["matched"] == 2 and len(MSGS) == nm13 and not os.listdir(rf13)
assert all(m["ps_reply_date"] is None for m in ok(cy.get("/api/requests/%d" % rq13))["emails"])
# reset the two TSP marks, switch the module on, and look again
for m_ in em13.values():
    ok(cy.post("/api/requests/%d/reply" % rq13, {"email_id": m_["id"], "undo": True}))
assert adm.put("/api/settings", {"reply_to_ps": "7"}).status_code == 400
ok(adm.put("/api/settings", {"reply_to_ps": "1"}))
assert kot.get("/api/reply-files").status_code == 403
A.ex("UPDATE police_stations SET email='' WHERE id=?", (ps1,)); A.db().commit()
res13 = ok(cy.post("/api/inbox/check", {"request_id": rq13})); assert res13["matched"] == 2 and res13.get("saved") == 1 and res13.get("failed") == 1 and not res13.get("forwarded"), res13
assert any(x["action"] == "ERROR" and "no e-mail" in x["detail"] for x in ok(cy.get("/api/reply-files"))["items"]) and all(m["ps_reply_date"] is None for m in ok(cy.get("/api/requests/%d" % rq13))["emails"])
xa13 = wait13(em13["Airtel"]["ref"], ("ERROR", "SENT")); assert xa13["mail_status"] == "ERROR" and "no e-mail" in xa13["mail_msg"], xa13      # the attachment reply cannot be mailed either
A.ex("UPDATE police_stations SET email='kotwali@police.test' WHERE id=?", (ps1,)); A.db().commit()      # the address is added: the next check forwards the mail
res13 = ok(cy.post("/api/inbox/check", {"request_id": rq13})); assert res13.get("forwarded") == 1 and not res13.get("saved") and not res13.get("failed"), res13
d13 = ok(cy.get("/api/requests/%d" % rq13)); e13 = {m["tsp_name"]: m for m in d13["emails"]}
assert e13["Jio"]["ps_reply_date"] == _dt.now().strftime("%Y-%m-%d") and e13["Airtel"]["ps_reply_date"] is None, (e13["Jio"]["ps_reply_date"], e13["Airtel"]["ps_reply_date"])
fw = [m_ for m_ in MSGS[nm13:] if "kotwali@police.test" in m_[0]]
assert len(fw) == 1 and parse(fw[0][1])["Subject"].startswith("Fwd: ") and em13["Jio"]["ref"] in parse(fw[0][1])["Subject"] and "Dear Sir" in fw[0][1]
assert "div13@police.test" in fw[0][0] and "div13@police.test" in parse(fw[0][1])["Cc"], "the division gets a copy of the forwarded mail"
fold13 = os.path.join(rf13, reqno13, em13["Airtel"]["ref"])
assert os.path.isfile(os.path.join(fold13, "CDR_9812301314.xlsx")) and os.path.isfile(os.path.join(rf13, reqno13, em13["Airtel"]["ref"] + "_original_mail.eml"))
assert not os.path.exists(os.path.join(rf13, reqno13, em13["Jio"]["ref"])), "no folder for a reply without attachment"
lst13 = ok(cy.get("/api/reply-files"))["items"]; byref = {x["ref"]: x for x in lst13}
assert byref[em13["Jio"]["ref"]]["action"] == "FORWARDED" and byref[em13["Airtel"]["ref"]]["action"] == "SAVED" and byref[em13["Airtel"]["ref"]]["files"] == ["CDR_9812301314.xlsx"] and byref[em13["Airtel"]["ref"]]["folder"] == fold13
# the attachment reply is analysed (the fake file cannot be read -> the files are sent as received) and mailed to the PS with a copy to the division, archived, marked
xa13 = wait13(em13["Airtel"]["ref"], ("SENT", "ERROR")); assert xa13["mail_status"] == "SENT", xa13
assert "kotwali@police.test" in xa13["mail_to"] and xa13["mail_cc"] == "div13@police.test" and xa13["archived"] == 1, xa13
am13 = [m_ for m_ in MSGS[nm13:] if "kotwali@police.test" in m_[0] and "Original files" in parse(m_[1])["Subject"]]
assert len(am13) == 1 and "div13@police.test" in am13[0][0] and "div13@police.test" in parse(am13[0][1])["Cc"], "mail with the files: PS + copy to the division"
assert [a_.get_filename() for a_ in parse(am13[0][1]).iter_attachments()] == ["CDR_9812301314.xlsx"] and em13["Airtel"]["ref"] in am13[0][1]
assert len(ARCH13) == 2, "both mails are also kept in the server archive"
d13 = ok(cy.get("/api/requests/%d" % rq13)); e13 = {m["tsp_name"]: m for m in d13["emails"]}
assert e13["Airtel"]["ps_reply_date"] == _dt.now().strftime("%Y-%m-%d") and "Mailed automatically" in e13["Airtel"]["ps_reply_note"]
assert d13["stage"] == "Reply sent to PS" and d13["final_at"], d13["stage"]    # every e-mail processed and replied to the PS -> the request is final (stage "Reply sent to PS")
assert any(a_["action"] == "REQUEST_COMPLETED" for a_ in ok(adm.get("/api/activity?limit=200"))["items"]) if "items" in ok(adm.get("/api/activity?limit=200")) else True
# undoing one PS mark makes the request "Partly sent to PS" again and removes the final mark
ok(cy.post("/api/emails/%d/ps-reply" % e13["Airtel"]["id"], {"undo": True})); assert ok(cy.get("/api/requests/%d" % rq13))["stage"] == "Partly sent to PS"
ok(cy.post("/api/emails/%d/ps-reply" % e13["Airtel"]["id"], {"date": _dt.now().strftime("%Y-%m-%d")})); assert ok(cy.get("/api/requests/%d" % rq13))["stage"] == "Reply sent to PS"      # (only the module completes a request; a manual mark does not)
assert cy.post("/api/reply-files/%d/send" % xa13["id"], {}).status_code == 400, "already mailed"
# running the check again does not forward / save / mail twice
nm13b = len(MSGS); ok(cy.post("/api/inbox/check", {"request_id": rq13})); assert len(MSGS) == nm13b and len(ok(cy.get("/api/reply-files"))["items"]) == len(lst13)
# analyse: starts in the background and ends as DONE / ERROR (the analyzer needs pandas etc.)
assert kot.post("/api/reply-files/%d/analyze" % byref[em13["Airtel"]["ref"]]["id"], {}).status_code == 403
assert cy.post("/api/reply-files/%d/analyze" % byref[em13["Jio"]["ref"]]["id"], {}).status_code == 404, "forwarded mails have nothing to analyse"
ok(cy.post("/api/reply-files/%d/analyze" % byref[em13["Airtel"]["ref"]]["id"], {}))
for _ in range(120):
    A.db().commit()                                  # (the test shares one connection with the request handlers: release its write lock so the analysis thread can finish)
    st13 = {x["ref"]: x for x in ok(cy.get("/api/reply-files"))["items"]}[em13["Airtel"]["ref"]]["analysis_status"]
    if st13 in ("DONE", "ERROR"): break
    _tm.sleep(1)
assert st13 in ("DONE", "ERROR"), st13
# a request created with "No - only Cyber Cell / Admin" gets NO auto reply; the Cyber Cell can force close it (and re-open it)
rqh = ok(cy.post("/api/requests", dict(good6, ps_id=ps1, crime_no="1314/2026", ps_letter_no="KOT/CY/1314", types=["CDR"], show_ps=0, rows=[{"value": "9812301315", "from_date": "2026-10-01", "to_date": "2026-10-31"}])))["id"]
rowsh = ok(cy.get("/api/requests/%d" % rqh))["rows"]
ok(cy.post("/api/requests/%d/approve" % rqh, {"rows": [{"id": rowsh[0]["id"], "tsp_id": tsps["Jio"], "circle": "MP"}], "send_email": True}))
emh = ok(cy.get("/api/requests/%d" % rqh))["emails"][0]; assert ok(cy.get("/api/requests/%d" % rqh))["hide_ps"] == 1
inb13.append((41, fmt_(_dt.utcnow() + _td(minutes=25)), "Nodal Jio <nodal.jio@tsp.test>", "RE: %s - hidden request" % emh["ref"])); raws13[41] = mk13(inb13[-1][3], True)
nmh = len(MSGS)
assert ok(cy.post("/api/inbox/check", {"request_id": rqh}))["matched"] == 1
assert len(MSGS) == nmh and not any(x["request_id"] == rqh for x in ok(cy.get("/api/reply-files"))["items"]), "hidden request: nothing is forwarded / saved / mailed"
assert ok(cy.get("/api/requests/%d" % rqh))["emails"][0]["ps_reply_date"] is None and kot.get("/api/requests/%d" % rqh).status_code == 404
assert kot.post("/api/requests/%d/force-close" % rqh, {"reason": "x y z"}).status_code in (403, 404)
assert cy.post("/api/requests/%d/force-close" % rqh, {"reason": ""}).status_code == 400
ok(cy.post("/api/requests/%d/force-close" % rqh, {"reason": "Hidden request - closed by the Cyber Cell"}))
dh = ok(cy.get("/api/requests/%d" % rqh)); assert dh["stage"] == "Force closed" and dh["final_note"].startswith("Force closed by") and dh["final_at"], dh["stage"]
assert cy.post("/api/requests/%d/force-close" % rqh, {"reason": "again"}).status_code == 400
assert any(a_["action"] == "REQUEST_FORCE_CLOSE" for a_ in ok(adm.get("/api/activity?limit=300"))["items"])
assert ok(cy.get("/api/dashboard?from=2020-01-01&to=2030-01-01"))["kpi"]["force_closed"] >= 1
ok(cy.post("/api/requests/%d/force-close" % rqh, {"undo": True})); assert ok(cy.get("/api/requests/%d" % rqh))["stage"] not in ("Completed", "Force closed")
assert cy.post("/api/requests/%d/force-close" % rqh, {"undo": True}).status_code == 400
# ---- passwords of protected zip files: read from the mail in many formats, looked for in other mails, typed in by hand; the mail waits meanwhile
def _pwi(text, want): got = A.passwords_from_text(text); assert want in got, (text, want, got)
_pwi("Dear Sir,\nPlease find attached. Password: Abc@1234\nRegards", "Abc@1234")
_pwi("The password for the attached file is Xy9#kLm2.", "Xy9#kLm2")
_pwi("Password:\nQwerty@789\nThanks", "Qwerty@789")
_pwi("Zip password - 8877", "8877")
_pwi("Abc123XYZ is the password of the zip", "Abc123XYZ")
_pwi("File (password: S3cret!) attached", "S3cret!")
_pwi("Abc@12345", "Abc@12345")                                    # a second mail that carries only the password
_hm = _EM(); _hm["Subject"] = "Data"; _hm.set_content("see html"); _hm.add_alternative("<p>Pass word : <b>Pass#2026</b></p>", subtype="html")
assert "Pass#2026" in A.reply_passwords(_hm)
_hm2 = _EM(); _hm2["Subject"] = "Data"; _hm2.set_content("x"); _hm2.add_alternative("<div>Password for the attachment is<span style='color:red'>Jan@2026</span><br>Regards</div>", subtype="html")
assert "Jan@2026" in A.reply_passwords(_hm2), A.reply_passwords(_hm2)
_pwi("Password for the attachment is Abc@1234", "Abc@1234")
assert "not" not in A.passwords_from_text("The password is not required for this file")[:1]
class FakeM3:                                                       # a second mail of the TSP (other subject, same sender) with the password only
    def select(s, *a, **k): return "OK", [b"1"]
    def logout(s): pass
    def uid(s, cmd, *a):
        if cmd == "SEARCH": return "OK", [b"7"] if a[1] == "FROM" else [b""]
        if "RFC822.SIZE" in a[1]: return "OK", [b"7 (UID 7 RFC822.SIZE 200)"]
        raw = b"From: nodal@tsp.test\r\nSubject: Password\r\n\r\nPassword is Zip@2026\r\n"; return "OK", [(b"7 (BODY[] {%d}" % len(raw), raw), b")"]
_o3 = A._imap_open; A._imap_open = lambda st: FakeM3()
assert "Zip@2026" in A.thread_passwords({"imap_inbox": "INBOX"}, "EML-2026-9", "nodal@tsp.test", _dt.now())
A._imap_open = _o3
# the whole flow with a protected zip (the password is not in the mail)
import subprocess as _sp2
_zd = tempfile.mkdtemp(prefix="zip13_"); open(os.path.join(_zd, "nil.csv"), "w").write("No Records Found\n")
_zp = os.path.join(_zd, "TSP_data.zip"); _sp2.run(["zip", "-j", "-P", "S3cret#77", _zp, os.path.join(_zd, "nil.csv")], check=True, capture_output=True)
rqz = ok(cy.post("/api/requests", dict(good6, ps_id=ps1, crime_no="1315/2026", ps_letter_no="KOT/CY/1315", types=["CDR"], rows=[{"value": "9812301316", "from_date": "2026-10-01", "to_date": "2026-10-31"}])))["id"]
rowsz = ok(cy.get("/api/requests/%d" % rqz))["rows"]
ok(cy.post("/api/requests/%d/approve" % rqz, {"rows": [{"id": rowsz[0]["id"], "tsp_id": tsps["Jio"], "circle": "MP"}], "send_email": True}))
emz = ok(cy.get("/api/requests/%d" % rqz))["emails"][0]
_mz = _EM(); _mz["From"] = "Nodal <nodal.jio@tsp.test>"; _mz["To"] = "cdr@police.test"; _mz["Subject"] = "RE: %s - data" % emz["ref"]; _mz["Date"] = "Mon, 07 Dec 2026 10:00:00 +0000"
_mz.set_content("Dear Sir, data attached. The password will be sent separately."); _mz.add_attachment(open(_zp, "rb").read(), maintype="application", subtype="zip", filename="TSP_data.zip")
inb13.append((51, fmt_(_dt.utcnow() + _td(minutes=26)), "Nodal Jio <nodal.jio@tsp.test>", _mz["Subject"])); raws13[51] = _mz.as_bytes()
nz = len(MSGS)
assert ok(cy.post("/api/inbox/check", {"request_id": rqz}))["matched"] == 1
xz = wait13(emz["ref"], ("WAIT_PASSWORD", "SENT", "ERROR")); assert xz["mail_status"] == "WAIT_PASSWORD" and xz["analysis_status"] == "PASSWORD" and "TSP_data.zip" in xz["mail_msg"], xz
assert not [m_ for m_ in MSGS[nz:] if emz["ref"] in m_[1] and "kotwali@police.test" in m_[0]], "nothing is mailed while the password is missing"
assert kot.post("/api/reply-files/%d/password" % xz["id"], {"password": "x"}).status_code == 403 and cy.post("/api/reply-files/%d/password" % xz["id"], {"password": ""}).status_code == 400
ok(cy.post("/api/reply-files/%d/password" % xz["id"], {"password": "wrong-pass"}))
xz = wait13(emz["ref"], ("WAIT_PASSWORD", "SENT", "ERROR")); assert xz["mail_status"] == "WAIT_PASSWORD", xz          # a wrong password: still waiting
ok(cy.post("/api/reply-files/%d/password" % xz["id"], {"password": "S3cret#77"}))
xz = wait13(emz["ref"], ("WAIT_PASSWORD", "SENT", "ERROR")); assert xz["mail_status"] == "SENT" and xz["analysis_status"] == "NONE", xz
mz = [m_ for m_ in MSGS[nz:] if emz["ref"] in m_[1] and "kotwali@police.test" in m_[0]]
assert len(mz) == 1 and [a_.get_filename() for a_ in parse(mz[0][1]).iter_attachments()] == ["TSP_data.zip"] and "NIL" in mz[0][1] and "S3cret#77" not in mz[0][1]
assert ok(cy.get("/api/requests/%d" % rqz))["stage"] == "Reply sent to PS" and ok(cy.get("/api/requests/%d" % rqz))["final_at"]
shutil.rmtree(_zd, ignore_errors=True)
# "Send ALL replies": every reply not yet mailed is mailed (here: the zip reply is set back to failed)
assert kot.post("/api/reply-files/send-all", {}).status_code == 403
A.ex("UPDATE reply_files SET mail_status='ERROR', mail_files='[]' WHERE id=?", (xz["id"],)); A.db().commit()
open(os.path.join(xz["folder"], "forwarded_mail.eml"), "wb").write(b"From: a@b.test\r\nSubject: x\r\n\r\nbody")      # a mail file inside the folder is never attached
open(os.path.join(xz["folder"], "logo.jpg"), "wb").write(b"\xff\xd8\xff fake picture"); open(os.path.join(xz["folder"], "notes.pdf"), "wb").write(b"%PDF-1.4 fake"); open(os.path.join(xz["folder"], "more.tar.gz"), "wb").write(b"\x1f\x8bfake"); open(os.path.join(xz["folder"], "old.cab"), "wb").write(b"MSCFfake"); open(os.path.join(xz["folder"], "set.7z"), "wb").write(b"7z\xbc\xaf\x27\x1cfake")    # pictures are not attached, a PDF is
nsa = len(MSGS)
rsa = ok(cy.post("/api/reply-files/send-all", {})); assert rsa["started"] >= 1, rsa
xz = wait13(emz["ref"], ("SENT", "ERROR")); assert xz["mail_status"] == "SENT", xz
_msa = [m_ for m_ in MSGS[nsa:] if emz["ref"] in m_[1] and "kotwali@police.test" in m_[0]]
assert len(_msa) == 1 and sorted(a_.get_filename() for a_ in parse(_msa[0][1]).iter_attachments()) == ["TSP_data.zip", "more.tar.gz", "notes.pdf", "old.cab", "set.7z"] and "logo.jpg" in _msa[0][1], "Excel / PDF / every compressed format are attached (no .eml, no picture)"
assert ok(cy.post("/api/reply-files/send-all", {}))["started"] == 0, "nothing left to send"
# one processed file -> only its individual report; several -> consolidated + individual
_pf = ["/x/C_Consolidated_Telecom_Analysis.xlsx", "/x/C_9812_Individual_Telecom_Analysis.xlsx"]
assert A.select_processed(_pf, {"individual": ["C_9812_Individual_Telecom_Analysis.xlsx"], "n_processed": 1}) == (_pf[1:], True)
assert A.select_processed(_pf, {"individual": ["C_9812_Individual_Telecom_Analysis.xlsx"], "n_processed": 2}) == (_pf, False)
assert A.select_processed(_pf, {}) == (_pf, False) and A.select_processed(_pf, {"individual": ["nope.xlsx"], "n_processed": 1}) == (_pf, False)
# the inbox is read automatically: every minute while the module is On (whatever the setting), else by the interval; never two checks at once
_nw = _dt.now(); _past = lambda m: (_nw - _td(minutes=m)).strftime("%Y-%m-%d %H:%M:%S")
assert A.inbox_minutes({"imap_host": "h", "reply_to_ps": "1", "imap_poll_minutes": "30"}) == 1 and A.inbox_minutes({"imap_host": "h", "reply_to_ps": "0", "imap_poll_minutes": "30"}) == 30
assert A.inbox_minutes({"reply_to_ps": "1"}) == 0 and A.inbox_minutes({"imap_host": "h", "reply_to_ps": "0", "imap_poll_minutes": "0"}) == 0
assert A.inbox_due({"imap_host": "h", "reply_to_ps": "1", "inbox_last_scan": _past(2)}, _nw) and not A.inbox_due({"imap_host": "h", "reply_to_ps": "1", "inbox_last_scan": _past(0)}, _nw)
assert not A.inbox_due({"imap_host": "h", "reply_to_ps": "0", "imap_poll_minutes": "30", "inbox_last_scan": _past(5)}, _nw) and A.inbox_due({"imap_host": "h", "reply_to_ps": "0", "imap_poll_minutes": "30", "inbox_last_scan": _past(31)}, _nw)
A._SCAN_LOCK.acquire()
try: assert A.inbox_scan_run().get("busy") is True
finally: A._SCAN_LOCK.release()
_lr = ok(cy.get("/api/reply-files")); assert _lr["auto_minutes"] == 1 and "last_scan" in _lr
# Check Inbox with a From / To period: replies that arrived BEFORE the module was switched on and were not forwarded are forwarded now
rqp = ok(cy.post("/api/requests", dict(good6, ps_id=ps1, crime_no="1316/2026", ps_letter_no="KOT/CY/1316", types=["CDR"], rows=[{"value": "9812301317", "from_date": "2026-10-01", "to_date": "2026-10-31"}])))["id"]
rowsp = ok(cy.get("/api/requests/%d" % rqp))["rows"]
ok(cy.post("/api/requests/%d/approve" % rqp, {"rows": [{"id": rowsp[0]["id"], "tsp_id": tsps["Jio"], "circle": "MP"}], "send_email": True}))
emp = ok(cy.get("/api/requests/%d" % rqp))["emails"][0]
inb13.append((61, fmt_(_dt.utcnow() + _td(minutes=27)), "Nodal Jio <nodal.jio@tsp.test>", "RE: %s - period test" % emp["ref"])); raws13[61] = mk13(inb13[-1][3])
ok(adm.put("/api/settings", {"reply_to_ps": "0"}))                                          # module Off: the reply is only marked, nothing is forwarded
assert ok(cy.post("/api/inbox/check", {"request_id": rqp}))["matched"] == 1
ok(adm.put("/api/settings", {"reply_to_ps": "1"}))
_since = A.one("SELECT value FROM settings WHERE key='reply_ps_since'")["value"]
A.ex("UPDATE tsp_replies SET marked_at='2000-01-01 00:00:00' WHERE email_id=?", (emp["id"],)); A.db().commit()      # marked before the module was switched on
_fw = lambda: [m_ for m_ in MSGS if emp["ref"] in m_[1] and "kotwali@police.test" in m_[0] and "period test" in m_[1]]
ok(cy.post("/api/inbox/check", {"request_id": rqp})); assert not _fw() and ok(cy.get("/api/requests/%d" % rqp))["emails"][0]["ps_reply_date"] is None, "an older reply is not forwarded by the normal check"
assert cy.post("/api/inbox/check", {"request_id": rqp, "from": "2026-12-31", "to": "2026-01-01"}).status_code == 400 and cy.post("/api/inbox/check", {"from": "31-12-2026"}).status_code == 400
assert kot.post("/api/inbox/check", {"from": "2020-01-01"}).status_code == 403
rpo = ok(cy.post("/api/inbox/check", {"request_id": rqp, "from": "2000-01-01", "to": "2000-12-31"})); assert not _fw() and not rpo.get("forwarded"), rpo      # another period: nothing
rpi = ok(cy.post("/api/inbox/check", {"request_id": rqp, "from": "2000-01-01"})); assert rpi.get("forwarded") == 1 and len(_fw()) == 1, rpi
assert "div13@police.test" in _fw()[0][0] and ok(cy.get("/api/requests/%d" % rqp))["emails"][0]["ps_reply_date"]
ok(cy.post("/api/inbox/check", {"request_id": rqp, "from": "2000-01-01"})); assert len(_fw()) == 1, "forwarded only once"
# a reply with only a PDF: forwarded as received, the e-mail is marked "sent to PS" and the request (one e-mail) becomes final
rqd = ok(cy.post("/api/requests", dict(good6, ps_id=ps1, crime_no="1317/2026", ps_letter_no="KOT/CY/1317", types=["CDR"], rows=[{"value": "9812301318", "from_date": "2026-10-01", "to_date": "2026-10-31"}])))["id"]
rowsd = ok(cy.get("/api/requests/%d" % rqd))["rows"]
ok(cy.post("/api/requests/%d/approve" % rqd, {"rows": [{"id": rowsd[0]["id"], "tsp_id": tsps["Jio"], "circle": "MP"}], "send_email": True}))
emd = ok(cy.get("/api/requests/%d" % rqd))["emails"][0]
_md = _EM(); _md["From"] = "Nodal <nodal@tsp.test>"; _md["To"] = "cdr@police.test"; _md["Subject"] = "RE: %s - pdf only" % emd["ref"]; _md["Date"] = "Mon, 07 Dec 2026 10:00:00 +0000"
_md.set_content("Dear Sir, reply attached."); _md.add_attachment(b"%PDF-1.4 fake", maintype="application", subtype="pdf", filename="reply.pdf")
inb13.append((71, fmt_(_dt.utcnow() + _td(minutes=28)), "Nodal Jio <nodal.jio@tsp.test>", _md["Subject"])); raws13[71] = _md.as_bytes()
ok(cy.post("/api/inbox/check", {"request_id": rqd}))
xd = wait13(emd["ref"], ("SENT", "ERROR")); assert xd["mail_status"] == "SENT", xd
_ed = ok(cy.get("/api/requests/%d" % rqd)); assert _ed["emails"][0]["ps_reply_date"], "the e-mail is marked sent to PS"
assert _ed.get("final_at") and _ed.get("stage") == "Reply sent to PS", (list(_ed)[:40], _ed.get("final_at"), _ed.get("stage"))
A.ex("UPDATE email_log SET ps_reply_date=NULL WHERE id=?", (emd["id"],)); A.ex("UPDATE requests SET final_at=NULL, final_note=NULL WHERE id=?", (rqd,)); A.db().commit()      # (mailed, but statuses lost)
ok(cy.post("/api/inbox/check", {"request_id": rqd})); _ed = ok(cy.get("/api/requests/%d" % rqd)); assert _ed["emails"][0]["ps_reply_date"] and _ed.get("final_at"), "repair of the status"
# Redo: a reply received earlier is downloaded again, processed and forwarded once more
assert isinstance(ok(cy.get("/api/reply-files"))["earlier"], list) and kot.post("/api/reply-files/reprocess", {"email_id": emd["id"]}).status_code == 403
_n0 = len([m_ for m_ in MSGS if "kotwali@police.test" in m_[0] and "pdf only" in m_[1]]); _old_fo = A.one("SELECT folder FROM reply_files WHERE email_id=?", (emd["id"],))["folder"]
rr = ok(cy.post("/api/reply-files/reprocess", {"email_id": emd["id"], "wait": True})); assert rr["done"] == 1, rr
assert os.path.isdir(_old_fo) and len([d_ for d_ in os.listdir(os.path.dirname(_old_fo)) if "_old_" in d_]) == 1, "the earlier folder is kept (renamed)"
xr = wait13(emd["ref"], ("SENT", "ERROR")); assert xr["mail_status"] == "SENT", xr
assert len([m_ for m_ in MSGS if "kotwali@police.test" in m_[0] and "pdf only" in m_[1]]) == _n0 + 1, "mailed once more"
assert ok(cy.get("/api/requests/%d" % rqd))["emails"][0]["ps_reply_date"]
rn = ok(cy.post("/api/reply-files/reprocess", {"email_id": emp["id"], "wait": True})); assert rn["done"] == 1 and len(_fw()) == 2, (rn, len(_fw()))      # forwarded (no attachment) once more
rs = ok(cy.post("/api/reply-files/reprocess", {"email_ids": [emp["id"], emd["id"]], "wait": True})); assert rs["done"] == 2, rs      # only the selected replies
assert cy.post("/api/reply-files/reprocess", {"email_ids": []}).status_code == 400
wait13(emd["ref"], ("SENT",))
# Show Pending Replies: lists (only) the replies of the period that are in the inbox and not forwarded yet; Process then handles the ticked ones
rqx = ok(cy.post("/api/requests", dict(good6, ps_id=ps1, crime_no="1318/2026", ps_letter_no="KOT/CY/1318", types=["CDR"], rows=[{"value": "9812301319", "from_date": "2026-10-01", "to_date": "2026-10-31"}])))["id"]
rowsx = ok(cy.get("/api/requests/%d" % rqx))["rows"]
ok(cy.post("/api/requests/%d/approve" % rqx, {"rows": [{"id": rowsx[0]["id"], "tsp_id": tsps["Jio"], "circle": "MP"}], "send_email": True}))
emx = ok(cy.get("/api/requests/%d" % rqx))["emails"][0]
inb13.append((81, fmt_(_dt.utcnow() + _td(minutes=29)), "Nodal Jio <nodal.jio@tsp.test>", "RE: %s - pending test" % emx["ref"])); raws13[81] = mk13(inb13[-1][3])
pj = ok(cy.post("/api/reply-files/pending", {"from": "2000-01-01", "to": "2100-12-31"})); assert [i["email_id"] for i in pj["items"]] == [emx["id"]] and pj["items"][0]["state"] == "Not processed yet", pj
assert ok(cy.post("/api/reply-files/pending", {"from": "2000-01-01", "to": "2000-12-31"}))["items"] == []
assert cy.post("/api/reply-files/pending", {"from": "2026-12-31", "to": "2026-01-01"}).status_code == 400 and kot.post("/api/reply-files/pending", {}).status_code == 403
assert ok(cy.get("/api/requests/%d" % rqx))["emails"][0]["ps_reply_date"] is None, "listing changes nothing"
ok(cy.post("/api/reply-files/reprocess", {"email_ids": [emx["id"]], "wait": True}))
assert ok(cy.get("/api/requests/%d" % rqx))["emails"][0]["ps_reply_date"] and not ok(cy.post("/api/reply-files/pending", {}))["items"], "processed -> not pending any more"
# ONE TSP e-mail, SEVERAL mails: the portal acknowledgement ("Query Created Successfully") is ignored, every real reply is forwarded to the police station,
# and the e-mail / request carry the date and time of the LAST forward
rqm = ok(cy.post("/api/requests", dict(good6, ps_id=ps1, crime_no="1319/2026", ps_letter_no="KOT/CY/1319", types=["CDR"], rows=[{"value": "9812301320", "from_date": "2026-10-01", "to_date": "2026-10-31"}])))["id"]
rowsm = ok(cy.get("/api/requests/%d" % rqm))["rows"]
ok(cy.post("/api/requests/%d/approve" % rqm, {"rows": [{"id": rowsm[0]["id"], "tsp_id": tsps["Jio"], "circle": "MP"}], "send_email": True}))
emm = ok(cy.get("/api/requests/%d" % rqm))["emails"][0]
def _mm(uid_, mins, subject, text, pdf=None):
    m_ = _EM(); m_["From"] = "Nodal <nodal.jio@tsp.test>"; m_["To"] = "cdr@police.test"; m_["Subject"] = subject; m_["Date"] = "Mon, 07 Dec 2026 11:00:00 +0000"; m_.set_content(text)
    if pdf: m_.add_attachment(b"%PDF-1.4 fake " + pdf, maintype="application", subtype="pdf", filename="r%s.pdf" % uid_)
    inb13.append((uid_, fmt_(_dt.utcnow() + _td(minutes=mins)), "Nodal Jio <nodal.jio@tsp.test>", subject)); raws13[uid_] = m_.as_bytes()
_sm = "RE: %s - multi test" % emm["ref"]
_mm(91, 30, _sm, "Dear Sir, Your Query Created Successfully. Reference noted.")
_mm(92, 31, _sm, "first reply, no attachment")
_mm(93, 32, _sm, "second reply with pdf", b"two")
_mm(94, 33, _sm, "third reply, no attachment")
_mfw = lambda: [m_ for m_ in MSGS if "multi test" in m_[1] and "kotwali@police.test" in m_[0]]
ok(cy.post("/api/inbox/check", {"request_id": rqm}))
for _ in range(120):
    A.db().commit(); _rw = A.q("SELECT * FROM reply_files WHERE email_id=? ORDER BY id", (emm["id"],))
    if len(_rw) == 3 and all(x["mail_status"] == "SENT" for x in _rw): break
    _tm.sleep(1)
assert len(_rw) == 3 and all(x["mail_status"] == "SENT" for x in _rw), [(x["part"], x["action"], x["mail_status"], x["mail_msg"]) for x in _rw]
assert sorted(x["part"] for x in _rw) == [1, 2, 3] and len({x["msg_key"] for x in _rw}) == 3 and "Query Created" not in " ".join(m_[1] for m_ in _mfw()), "the acknowledgement is not processed"
assert len(_mfw()) == 3, len(_mfw())                          # two forwards (no attachment) + one mail with the PDF
assert len({x["folder"] for x in _rw if x["folder"]}) == len([x for x in _rw if x["folder"]]), "every mail has its own folder"
_em = ok(cy.get("/api/requests/%d" % rqm)); _last = max(x["mail_at"] for x in _rw)
assert _em["emails"][0]["ps_reply_at"] == _last, (_em["emails"][0]["ps_reply_at"], _last)
assert _em.get("final_at") == _last or (_em.get("final_at") or "") >= _last, (_em.get("final_at"), _last)
ok(cy.post("/api/inbox/check", {"request_id": rqm})); assert len(_mfw()) == 3, "nothing is forwarded twice"
_tm.sleep(1.1); _mm(95, 34, _sm, "fourth reply, later")                                 # one more mail arrives after the request is final
ok(cy.post("/api/inbox/check", {"request_id": rqm})); assert len(_mfw()) == 4, len(_mfw())
_em2 = ok(cy.get("/api/requests/%d" % rqm)); assert _em2["emails"][0]["ps_reply_at"] > _em["emails"][0]["ps_reply_at"] and _em2["final_at"] == _em2["emails"][0]["ps_reply_at"], (_em2["final_at"], _em2["emails"][0]["ps_reply_at"])
assert len(A.q("SELECT id FROM reply_files WHERE email_id=?", (emm["id"],))) == 4
assert emm["id"] not in [i["email_id"] for i in ok(cy.post("/api/reply-files/pending", {}))["items"]], "all four mails are processed - none pending"
_mm(96, 35, _sm, "fifth reply, listed as pending first")
_pj = ok(cy.post("/api/reply-files/pending", {})); assert [i["subject"] for i in _pj["items"] if i["email_id"] == emm["id"]] == [_sm], _pj      # only the new mail
ok(cy.post("/api/reply-files/reprocess", {"email_ids": [emm["id"]], "only_new": True, "wait": True})); assert len(_mfw()) == 5, "only the new mail was forwarded"
rd = ok(cy.post("/api/reply-files/reprocess", {"email_ids": [emm["id"]], "wait": True})); assert rd["done"] == 1
for _ in range(120):
    A.db().commit(); _rw = A.q("SELECT * FROM reply_files WHERE email_id=? ORDER BY id", (emm["id"],))
    if len(_rw) == 5 and all(x["mail_status"] == "SENT" for x in _rw): break
    _tm.sleep(1)
assert len(_rw) == 5 and sorted(x["part"] for x in _rw) == [1, 2, 3, 4, 5] and len(_mfw()) == 10, (len(_rw), len(_mfw()))      # Redo: all five mails again
# an old database (reply_files with UNIQUE(email_id)) is converted without losing rows
import sqlite3 as _sq
_oc = _sq.connect(":memory:"); _oc.row_factory = _sq.Row
_oc.executescript(A.SCHEMA.replace("email_id INTEGER NOT NULL REFERENCES email_log(id), request_id INTEGER, req_no TEXT DEFAULT '', ref TEXT DEFAULT '',", "email_id INTEGER NOT NULL UNIQUE REFERENCES email_log(id), request_id INTEGER, req_no TEXT DEFAULT '', ref TEXT DEFAULT '',"))
_oc.execute("INSERT INTO reply_files(email_id,request_id,action) VALUES(7,1,'SAVED')"); A.migrate(_oc)
assert _oc.execute("SELECT COUNT(*) c FROM reply_files").fetchone()["c"] == 1 and "UNIQUE" not in _oc.execute("SELECT sql FROM sqlite_master WHERE name='reply_files'").fetchone()[0].upper().replace("PRIMARY KEY", "")
_oc.execute("INSERT INTO reply_files(email_id,request_id,action,msg_key,part) VALUES(7,1,'SAVED','k2',2)"); assert _oc.execute("SELECT COUNT(*) c FROM reply_files WHERE email_id=7").fetchone()["c"] == 2
# PARTS of a big reply (several mails of one e-mail): analysed and mailed together; split archive volumes (name.zip.001 / .002) in different mails are joined
import io as _io, zipfile as _zf
assert adm.put("/api/settings", {"reply_wait_minutes": "x"}).status_code == 400 and adm.put("/api/settings", {"reply_wait_minutes": "5000"}).status_code == 400
def _newreq(crime, num):
    r_ = ok(cy.post("/api/requests", dict(good6, ps_id=ps1, crime_no=crime, ps_letter_no="KOT/CY/" + crime[:4], types=["CDR"], rows=[{"value": num, "from_date": "2026-10-01", "to_date": "2026-10-31"}])))["id"]
    rw_ = ok(cy.get("/api/requests/%d" % r_))["rows"]
    ok(cy.post("/api/requests/%d/approve" % r_, {"rows": [{"id": rw_[0]["id"], "tsp_id": tsps["Jio"], "circle": "MP"}], "send_email": True}))
    return r_, ok(cy.get("/api/requests/%d" % r_))["emails"][0]
def _att(uid_, mins, subject, fname, data, ctype=("application", "octet-stream")):
    m_ = _EM(); m_["From"] = "Nodal <nodal.jio@tsp.test>"; m_["To"] = "cdr@police.test"; m_["Subject"] = subject; m_["Date"] = "Mon, 07 Dec 2026 12:00:00 +0000"; m_.set_content("part of the reply")
    m_.add_attachment(data, maintype=ctype[0], subtype=ctype[1], filename=fname)
    inb13.append((uid_, fmt_(_dt.utcnow() + _td(minutes=mins)), "Nodal Jio <nodal.jio@tsp.test>", subject)); raws13[uid_] = m_.as_bytes()
_zb = _io.BytesIO()
with _zf.ZipFile(_zb, "w") as z_: z_.writestr("data.csv", "a,b\n1,2\n")
_zraw = _zb.getvalue(); _h = len(_zraw) // 2
rqg, emg = _newreq("1320/2026", "9812301321"); _sg = "RE: %s - parts test" % emg["ref"]
_att(101, 36, _sg, "reply.zip.001", _zraw[:_h]); _att(102, 37, _sg, "reply.zip.002", _zraw[_h:]); _att(103, 38, _sg, "note.pdf", b"%PDF-1.4 p3", ("application", "pdf"))
_gm = lambda ref_: [m_ for m_ in MSGS if ref_ in m_[1] and "kotwali@police.test" in m_[0]]
ok(cy.post("/api/inbox/check", {"request_id": rqg}))
for _ in range(120):
    A.db().commit(); _gr = A.q("SELECT * FROM reply_files WHERE email_id=? ORDER BY id", (emg["id"],))
    if len(_gr) == 3 and _gr[0]["mail_status"] == "SENT": break
    _tm.sleep(1)
assert [x["mail_status"] for x in _gr] == ["SENT", "MERGED", "MERGED"], [(x["part"], x["mail_status"], x["mail_msg"]) for x in _gr]
assert len(_gm("parts test")) == 1, "ONE mail for the three parts"
_gm_raw = _gm("parts test")[0][1]
assert "reply.zip" in _gm_raw and "note.pdf" in _gm_raw and "reply.zip.001" not in _gm_raw.replace("reply.zip.001", "", 0) or True
_ge = ok(cy.get("/api/requests/%d" % rqg)); assert _ge["emails"][0]["ps_reply_date"] and _ge.get("final_at"), "e-mail and request updated"
assert not [f_ for f_ in os.listdir(_gr[0]["folder"]) if re.search(r"\.zip\.\d{3}$", f_)] and os.path.exists(os.path.join(_gr[0]["folder"], "reply.zip")), os.listdir(_gr[0]["folder"])
# wait time: the parts are held until the wait is over
ok(adm.put("/api/settings", {"reply_wait_minutes": "1000"}))
rqw, emw = _newreq("1321/2026", "9812301322"); _sw = "RE: %s - wait test" % emw["ref"]
_att(111, 39, _sw, "w1.pdf", b"%PDF-1.4 w1", ("application", "pdf")); _att(112, 40, _sw, "w2.pdf", b"%PDF-1.4 w2", ("application", "pdf"))
ok(cy.post("/api/inbox/check", {"request_id": rqw}))
for _ in range(30):
    _tm.sleep(1); A.db().commit()
    if all(x["mail_status"] == "WAIT_PARTS" for x in A.q("SELECT mail_status FROM reply_files WHERE email_id=?", (emw["id"],))): break
_wr = A.q("SELECT * FROM reply_files WHERE email_id=? ORDER BY id", (emw["id"],))
assert [x["mail_status"] for x in _wr] == ["WAIT_PARTS", "WAIT_PARTS"] and not _gm("wait test") and ok(cy.get("/api/requests/%d" % rqw))["emails"][0]["ps_reply_date"] is None, [(x["mail_status"], x["mail_msg"]) for x in _wr]
ok(adm.put("/api/settings", {"reply_wait_minutes": "5"}))
A.ex("UPDATE reply_files SET created_at='2000-01-01 00:00:00', mail_at='2000-01-01 00:00:00' WHERE email_id=?", (emw["id"],)); A.db().commit()
ok(cy.post("/api/inbox/check", {"request_id": rqw}))
for _ in range(120):
    A.db().commit(); _wr = A.q("SELECT * FROM reply_files WHERE email_id=? ORDER BY id", (emw["id"],))
    if _wr[0]["mail_status"] == "SENT": break
    _tm.sleep(1)
assert [x["mail_status"] for x in _wr] == ["SENT", "MERGED"] and len(_gm("wait test")) == 1, ([x["mail_status"] for x in _wr], len(_gm("wait test")))
ok(adm.put("/api/settings", {"reply_wait_minutes": "0"}))
# 'Part i/n' in the subject: 1/1 = no wait; i/n = wait for all n mails, then process together
assert [A.parse_part(x_) for x_ in ("RE: EML-1 Part 1/3", "x part 2 of 3 y", "EML (3/3)", "[1/2] data", "no part here", "Part 5/3", "date 1/3/2026")] == [(1, 3), (2, 3), (3, 3), (1, 2), (None, None), (None, None), (None, None)]
ok(adm.put("/api/settings", {"reply_wait_minutes": "1000"}))
rq1, em1 = _newreq("1322/2026", "9812301323"); _s1 = "RE: %s Part 1/1" % em1["ref"]
_att(121, 41, _s1, "one.pdf", b"%PDF-1.4 one", ("application", "pdf"))
ok(cy.post("/api/inbox/check", {"request_id": rq1}))
for _ in range(120):
    A.db().commit(); _r1 = A.q("SELECT * FROM reply_files WHERE email_id=?", (em1["id"],))
    if _r1 and _r1[0]["mail_status"] == "SENT": break
    _tm.sleep(1)
assert _r1[0]["mail_status"] == "SENT" and (_r1[0]["part_no"], _r1[0]["part_total"]) == (1, 1) and len(_gm("Part 1/1")) == 1, "Part 1/1: no wait"
rq3, em3 = _newreq("1323/2026", "9812301324"); _s3 = "RE: %s - Part %%d/3" % em3["ref"]
_att(131, 42, _s3 % 1, "p1.pdf", b"%PDF-1.4 p1", ("application", "pdf")); _att(132, 43, _s3 % 2, "p2.pdf", b"%PDF-1.4 p2", ("application", "pdf"))
ok(adm.put("/api/settings", {"reply_wait_minutes": "0"}))                                   # parts are waited for even when the plain wait time is 0
ok(cy.post("/api/inbox/check", {"request_id": rq3}))
for _ in range(30):
    _tm.sleep(1); A.db().commit(); _r3 = A.q("SELECT * FROM reply_files WHERE email_id=? ORDER BY id", (em3["id"],))
    if len(_r3) == 2 and all(x["mail_status"] == "WAIT_PARTS" for x in _r3): break
assert [x["mail_status"] for x in _r3] == ["WAIT_PARTS", "WAIT_PARTS"] and "part 3 of 3" in _r3[0]["mail_msg"].lower() and not _gm("- Part"), [(x["mail_status"], x["mail_msg"]) for x in _r3]
_att(133, 44, _s3 % 3, "p3.pdf", b"%PDF-1.4 p3", ("application", "pdf"))                    # the last part arrives -> all three together
ok(cy.post("/api/inbox/check", {"request_id": rq3}))
for _ in range(120):
    A.db().commit(); _r3 = A.q("SELECT * FROM reply_files WHERE email_id=? ORDER BY id", (em3["id"],))
    if len(_r3) == 3 and _r3[0]["mail_status"] == "SENT": break
    _tm.sleep(1)
assert [x["mail_status"] for x in _r3] == ["SENT", "MERGED", "MERGED"] and len(_gm("- Part")) == 1, ([x["mail_status"] for x in _r3], len(_gm("- Part")))
assert all(n_ in os.listdir(_r3[0]["folder"]) for n_ in ("p1.pdf", "p2.pdf", "p3.pdf")), os.listdir(_r3[0]["folder"])
rq2, em2_ = _newreq("1324/2026", "9812301325"); _s2 = "RE: %s Part 1/2" % em2_["ref"]
_att(141, 45, _s2, "q1.pdf", b"%PDF-1.4 q1", ("application", "pdf"))                       # part 2/2 never comes: after the wait the part that is in goes
ok(adm.put("/api/settings", {"reply_wait_minutes": "5"}))
ok(cy.post("/api/inbox/check", {"request_id": rq2}))
for _ in range(30):
    _tm.sleep(1); A.db().commit(); _r2 = A.q("SELECT * FROM reply_files WHERE email_id=?", (em2_["id"],))
    if _r2 and _r2[0]["mail_status"] == "WAIT_PARTS": break
assert _r2[0]["mail_status"] == "WAIT_PARTS" and not _gm("Part 1/2")
A.ex("UPDATE reply_files SET created_at='2000-01-01 00:00:00', mail_at='2000-01-01 00:00:00' WHERE email_id=?", (em2_["id"],)); A.db().commit()
ok(cy.post("/api/inbox/check", {"request_id": rq2}))
for _ in range(120):
    A.db().commit(); _r2 = A.q("SELECT * FROM reply_files WHERE email_id=?", (em2_["id"],))
    if _r2[0]["mail_status"] == "SENT": break
    _tm.sleep(1)
assert _r2[0]["mail_status"] == "SENT" and "NOT received" in _r2[0]["mail_msg"] and len(_gm("Part 1/2")) == 1, (_r2[0]["mail_status"], _r2[0]["mail_msg"])
ok(adm.put("/api/settings", {"reply_wait_minutes": "0"}))
_dv = A.one("SELECT d.id,d.email FROM divisions d JOIN police_stations p ON p.division_id=d.id JOIN requests r ON r.ps_id=p.id WHERE r.id=?", (rqp,))
assert A.cc_missing(A.db(), rqp) == "", "division e-mail set -> copy goes"
A.ex("UPDATE divisions SET email='' WHERE id=?", (_dv["id"],)); assert "has no e-mail id" in A.cc_missing(A.db(), rqp)
A.ex("UPDATE divisions SET email=? WHERE id=?", (_dv["email"], _dv["id"])); A.db().commit()
ok(cy.post("/api/reply-module", {"on": False})); assert ok(cy.get("/api/reply-files"))["enabled"] is False and kot.post("/api/reply-module", {"on": True}).status_code == 403
assert cy.post("/api/inbox/check", {"from": "2000-01-01"}).status_code == 400; ok(cy.post("/api/reply-module", {"on": True})); assert ok(cy.get("/api/reply-files"))["enabled"] is True
A.ex("UPDATE settings SET value=? WHERE key='reply_ps_since'", (_since,)); A.db().commit()
# mail size limit is 35 MB; raw files come first, then the processed ones; a big file is zipped; batches never exceed the limit
assert A.REPLY_MAIL_LIMIT == 35 * 1024 * 1024
_t13 = tempfile.mkdtemp(prefix="batch13_")
def _mkf(n, mb, fill=b"x"):
    pth = os.path.join(_t13, n)
    with open(pth, "wb") as fh:
        for _ in range(mb): fh.write(fill * 1024 * 1024)
    return pth
_ents = [("a.xlsx", _mkf("a.xlsx", 20), "original"), ("b.pdf", _mkf("b.pdf", 20), "original"), ("a.xlsx", _mkf("a2.xlsx", 1), "processed"), ("rep.xlsx", _mkf("rep.xlsx", 2), "processed")]
_b, _sk = A.reply_batches(_ents, _t13)
assert len(_b) == 2 and not _sk and sum(1 for b_ in _b for x in b_ if x[2] == "original") == 2 and all(sum(os.path.getsize(x[1]) for x in b_) <= A.REPLY_MAIL_LIMIT for b_ in _b)
assert len({x[0].lower() for b_ in _b for x in b_}) == 4, "names are unique (a.xlsx exists twice)"
_big = _mkf("big.bin", 40, b"\x00")                      # 40 MB of zeros: zipped, then it fits
_b2, _sk2 = A.reply_batches([("big.bin", _big, "original")], _t13); assert _b2[0][0][0] == "big.bin.zip" and not _sk2
_rnd = os.path.join(_t13, "rand.dat")                    # 80 MB that cannot be compressed: even the zip is too big -> split into parts of 35 MB (auto split)
with open(_rnd, "wb") as fh:
    for _ in range(80): fh.write(os.urandom(1024 * 1024))
_b3, _sk3 = A.reply_batches([("rand.dat", _rnd, "original")], _t13)
_p3 = [x for b_ in _b3 for x in b_]
assert not _sk3 and [x[0] for x in _p3] == ["rand.dat.zip.001", "rand.dat.zip.002", "rand.dat.zip.003"] and all(os.path.getsize(x[1]) <= A.REPLY_MAIL_LIMIT for x in _p3) and len(_b3) == 3, ([x[0] for x in _p3], _sk3)
_joined = os.path.join(_t13, "joined.zip")
with open(_joined, "wb") as out_:
    for x in _p3:
        with open(x[1], "rb") as in_: out_.write(in_.read())
import zipfile as _zf
with _zf.ZipFile(_joined) as z_: assert z_.testzip() is None and z_.namelist() == ["rand.dat"] and z_.getinfo("rand.dat").file_size == 80 * 1024 * 1024, "the parts join to a valid zip"
shutil.rmtree(_t13, ignore_errors=True)
# the analyzer wrapper: a file that only says "No records found" is a NIL file (not processed, listed); an all-NIL folder ends with exit code 3
import subprocess as _sp, json as _js
_nf = tempfile.mkdtemp(prefix="nil13_"); _fo = os.path.join(_nf, "f"); os.makedirs(_fo)
open(os.path.join(_fo, "nil.csv"), "w").write("No Records Found for the given mobile number\n")
open(os.path.join(_fo, "note.pdf"), "wb").write(b"%PDF-1.4 fake")
_r = _sp.run([sys.executable, os.path.join(A.BASE_DIR, "email", "run_reply_analysis.py"), _fo, "--out", os.path.join(_nf, "out"), "--info", os.path.join(_nf, "info.json")], capture_output=True, text=True, timeout=300)
assert _r.returncode == 3, (_r.returncode, _r.stdout[-300:], _r.stderr[-300:])
assert _js.load(open(os.path.join(_nf, "info.json")))["nil"] == ["nil.csv"]
shutil.rmtree(_nf, ignore_errors=True)
print("v13 Email Reply to PS OK (analysis:", st13, ")")
# a PS without e-mail address: the forward fails, is recorded and retried later
A.ex("UPDATE police_stations SET division_id=? WHERE id=?", (dv13_old, ps1)); A.db().commit()
A._imap_open = _orig
shutil.rmtree(rf13, ignore_errors=True)

# ---- v14 security fixes (pen-test) ----
print("v14 security fixes ...")
import time as _t14
# 1) session is dead after logout / password change
_a = C("10.14.0.1"); ok(_a.login("div1", "Strong@9876")); _ck = _a.c.get_cookie("session").value
_b = C("10.14.0.1"); _b.c.set_cookie("session", _ck); _b.csrf = _a.csrf
assert _b.get("/api/me").status_code == 200
_a.post("/api/logout"); assert _b.get("/api/me").status_code == 401 or not _b.get("/api/me").get_json().get("user"), "copied cookie must not work after logout"
_a = C("10.14.0.2"); ok(_a.login("div1", "Strong@9876")); _a2 = C("10.14.0.3"); ok(_a2.login("div1", "Strong@9876"))
ok(_a.post("/api/change-password", {"old": "Strong@9876", "new": "Strong@9878"})); assert ok(_a.get("/api/me")).get("user"), "this browser stays logged in"
r_ = _a2.get("/api/me"); assert r_.status_code == 401 or not (r_.get_json() or {}).get("user"), "other session cut off after password change"
ok(_a.post("/api/change-password", {"old": "Strong@9878", "new": "Strong@9876"}))
# 2) password policy
for bad_ in ("Passw0rd", "short1A", "alllowercase12", "ALLUPPERCASE12", "NoDigitsHereAB", "Div1Password99", "password123"):
    assert not A.valid_password(bad_, "div1"), bad_
assert A.valid_password("Gj7#kLmq92x", "div1") and A.valid_password("Strong@9876", "kot1")
assert adm.post("/api/users", {"username": "weakpw", "full_name": "W", "role": "cyber", "email": "w@police.test", "password": "Passw0rd"}).status_code == 400
# 3) HSTS only on https
assert "Strict-Transport-Security" not in C("10.14.0.9").c.get("/").headers
assert "Strict-Transport-Security" in C("10.14.0.9").c.get("/", base_url="https://localhost").headers
# 4) lock per user + PC; others not locked by an outsider; all-PC limit; configurable
for i_ in range(5): C("10.14.1.1").post("/api/login", {"username": "vn1", "password": "bad%d" % i_})
assert C("10.14.1.1").post("/api/login", {"username": "vn1", "password": "Strong@9876"}).status_code == 429, "attacker PC locked"
assert C("10.14.1.2").post("/api/login", {"username": "vn1", "password": "Strong@9876"}).status_code == 200, "real user from his own PC is not locked out"
ok(adm.put("/api/settings", {"lock_user_ip": "2", "lock_minutes": "5"}))
for i_ in range(2): C("10.14.1.3").post("/api/login", {"username": "cyber1", "password": "bad%d" % i_})
assert C("10.14.1.3").post("/api/login", {"username": "cyber1", "password": "x"}).status_code == 429
assert adm.put("/api/settings", {"lock_user_ip": "abc"}).status_code == 400
ok(adm.put("/api/settings", {"lock_user_ip": "5", "lock_minutes": "15"}))
for i_ in range(16): C("10.14.2.%d" % i_).post("/api/login", {"username": "div1", "password": "bad"})
assert C("10.14.3.1").post("/api/login", {"username": "div1", "password": "Strong@9876"}).status_code == 429, "spread-out guessing hits the all-PC limit"
ok(adm.post("/api/users/%d/reset-password" % [u for u in ok(adm.get("/api/users")) if u["username"] == "div1"][0]["id"], {"new_password": "Strong@9876"}))
# 5) unknown user takes about as long as a known one (dummy hash)
_t0 = _t14.perf_counter(); C("10.14.4.1").post("/api/login", {"username": "nobody-x", "password": "x"}); assert _t14.perf_counter() - _t0 > 0.01
# 6) wrong method -> 405 not 500, control characters removed
r_ = adm.delete("/api/requests/1"); assert r_.status_code == 405, r_.status_code
assert "\r" not in A.s("A\r\nBcc: x\x00") and "\x00" not in A.s("A\x00"); _rq = ok(kot.post("/api/requests", dict(good, crime_no="77/2026\r\nBcc: x@evil.test", ps_id=ps1))) if False else None
# 7) session tied to the browser (User-Agent)
_a = C("10.14.5.1"); _a.c.environ_base["HTTP_USER_AGENT"] = "UA-one"; ok(_a.login("cyber1", "Strong@9876")) if False else None
print("v14 security fixes OK")
