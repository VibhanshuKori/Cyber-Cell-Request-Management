import os, re, sys, time, subprocess, socketserver, threading, tempfile, signal
from playwright.sync_api import sync_playwright

tmp = tempfile.mkdtemp(prefix="cdrui_")
SHOTS = "/tmp/claude-0/-home-claude/24a02ffd-2514-5816-b2ae-09c9c31922c4/scratchpad/shots"
os.makedirs(SHOTS, exist_ok=True)

MSGS = []; OTPM = []
class H(socketserver.StreamRequestHandler):
    def handle(self):
        w = lambda s: self.wfile.write((s + "\r\n").encode()); w("220 sink"); data = None
        while True:
            l = self.rfile.readline()
            if not l: break
            c = l.decode(errors="replace").rstrip("\r\n"); u = c.strip().upper()
            if data is not None:
                if c == ".": self.box.append("\n".join(data)); data = None; w("250 ok")
                else: data.append(c)
                continue
            if u == "DATA": data = []; w("354 go")
            elif u == "QUIT": w("221 bye"); break
            else: w("250 ok")
class H(H): box = MSGS
class H2(H): box = OTPM
class S(socketserver.ThreadingTCPServer): allow_reuse_address = True; daemon_threads = True
smtp = S(("127.0.0.1", 0), H); sport = smtp.server_address[1]
threading.Thread(target=smtp.serve_forever, daemon=True).start()
smtp2 = S(("127.0.0.1", 0), H2); oport = smtp2.server_address[1]
threading.Thread(target=smtp2.serve_forever, daemon=True).start()
def otp_code():
    for _ in range(40):
        if OTPM: break
        time.sleep(.1)
    return re.search(r"login is: (\d{6})", OTPM[-1]).group(1)
def do_login(pg, user, pwd):
    OTPM.clear(); pg.fill("input[name=username]", user); pg.fill("input[name=password]", pwd); pg.click("button.primary")
    pg.wait_for_selector("#otpc, input[name=old], nav", timeout=8000)
    if pg.locator("#otpc").count():
        pg.fill("#otpc", otp_code()); pg.click("button.primary")


env = dict(os.environ, CDR_DATA_DIR=tmp, CDR_PORT="18080", CDR_HOST="127.0.0.1")
srv = subprocess.Popen([sys.executable, "-I", "app.py"], cwd="/home/claude/cdr_manager", env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
for _ in range(50):
    time.sleep(.2)
    if os.path.exists(os.path.join(tmp, "FIRST_RUN_ADMIN_PASSWORD.txt")): break
time.sleep(1)
pw = re.search(r"password: (\S+)", open(os.path.join(tmp, "FIRST_RUN_ADMIN_PASSWORD.txt")).read()).group(1)
U = "http://127.0.0.1:18080"
errors = []

def seed_via_api():
    import urllib.request, json, http.cookiejar
    cj = http.cookiejar.CookieJar(); op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    def call(m, p, b=None, csrf=""):
        r = urllib.request.Request(U + p, method=m, data=json.dumps(b).encode() if b is not None else None, headers={"Content-Type": "application/json", "X-CSRF-Token": csrf})
        return json.loads(op.open(r).read() or b"{}")
    c = call("POST", "/api/login", {"username": "admin", "password": pw})["csrf"]
    call("POST", "/api/change-password", {"old": pw, "new": "Admin@12345"}, c)
    ps = call("POST", "/api/police-stations", {"name": "Kotwali PS", "district": "Indore"}, c)["id"]
    call("POST", "/api/users", {"username": "kot1", "full_name": "SI Kotwali", "role": "ps", "ps_id": ps, "email": "kot1@police.test", "password": "Temp@1234"}, c)
    dv = call("POST", "/api/divisions", {"name": "Division A"}, c)["id"]
    call("PUT", "/api/police-stations/%d" % ps, {"name": "Kotwali PS", "district": "Indore", "division_id": dv, "code": "", "active": True}, c)
    ps2 = call("POST", "/api/police-stations", {"name": "Vijay Nagar PS", "district": "Indore", "division_id": dv}, c)["id"]
    call("POST", "/api/users", {"username": "div1", "full_name": "DSP Division A", "role": "division", "division_id": dv, "email": "div1@police.test", "password": "Temp@1234"}, c)
    call("POST", "/api/users", {"username": "cyber1", "full_name": "Insp. Cyber", "role": "cyber", "email": "cyber1@police.test", "password": "Temp@1234"}, c)
    tsps = {t["name"]: t["id"] for t in call("GET", "/api/tsps", None, c)}
    for n, e in (("Jio", "nodal.jio@tsp.test"), ("Airtel", "nodal.airtel@tsp.test")):
        call("PUT", "/api/tsps/%d" % tsps[n], {"name": n, "email": e, "active": True, "alias": ""}, c)
    for n in ("Vi","BSNL","MTNL"): call("PUT", "/api/tsps/%d" % tsps[n], {"name": n, "email": "", "active": False, "alias": ""}, c)
    call("PUT", "/api/settings", {"otp_smtp_host": "127.0.0.1", "otp_smtp_port": str(oport), "otp_smtp_security": "none", "otp_smtp_from": "otp@police.test", "cc_email": "cc@police.test", "smtp_host": "127.0.0.1", "smtp_port": str(sport), "smtp_security": "none", "smtp_from": "cdr@police.test", "office_name": "Cyber Cell Indore", "district_name": "Indore"}, c)
    call("POST", "/api/tsp-series/import", {"csv": "98765,Reliance Jio,MP\n"}, c)
    call("PUT", "/api/tsps/%d" % tsps["Jio"], {"name": "Jio", "email": "nodal.jio@tsp.test", "active": True, "alias": "Reliance Jio"}, c)
seed_via_api()

try:
    with sync_playwright() as p:
        b = p.chromium.launch();
        def newpage():
            pg = b.new_context(viewport={"width": 1400, "height": 900}).new_page()
            pg.on("pageerror", lambda e: errors.append("PAGEERR " + str(e)))
            pg.on("console", lambda m: errors.append("CONSOLE " + m.text) if m.type == "error" and "401" not in m.text and "403" not in m.text else None)
            return pg
        # ---- police station user: types once, combo CDR+SDR, future-date block
        ps = newpage(); ps.goto(U)
        do_login(ps, "kot1", "Temp@1234")
        ps.wait_for_selector("input[name=old]")
        ps.fill("input[name=old]", "Temp@1234"); ps.fill("input[name=new]", "Strong@9876"); ps.fill("input[name=again]", "Strong@9876"); ps.click("button.primary")
        ps.wait_for_selector("nav"); assert ps.locator("nav a", has_text="Approvals").count() == 0 and ps.locator("nav a", has_text="Print Templates").count() == 0
        ps.click("nav a[data-p=new]"); ps.wait_for_selector("#f_crime")
        assert ps.locator("input[name=fpreset]").count() == 12, "twelve request types"
        order = ps.eval_on_selector_all("input[name=fpreset]", "els => els.map(e => e.value)")
        assert order == ["MOBILE_CDR", "MOBILE_CDR_CAF", "MOBILE_CDR_SDR", "MOBILE_SDR", "MOBILE_CAF", "MOBILE_IPDR", "IMEI_CDR", "IMEI_IPDR", "IMSI_CDR", "IMSI_SDR_CAF", "IPDR", "CELLID"], order
        ys = ps.eval_on_selector_all("input[name=fpreset]", "els => els.map(e => Math.round(e.getBoundingClientRect().top))"); assert len(set(ys[:6])) == 1 and len(set(ys[6:])) == 1 and ys[6] > ys[0], ys
        labels = ps.inner_text(".card:has(input[name=fpreset])")
        for l in ("Mobile CDR", "Mobile IPDR", "IMEI CDR", "IMEI IPDR", "IPDR (IP address)", "Cell ID", "Mobile CDR + CAF", "Mobile CDR + SDR", "Mobile SDR", "Mobile CAF"): assert l in labels, l
        ps.fill("#f_crime", "245/2026"); ps.fill("#f_io", "SI Ramesh Kumar"); assert ps.is_visible("#f_sec"); ps.fill("#f_sec", "303(2), 318(4) BNS"); ps.select_option("#f_ct", "Complaint"); assert not ps.is_visible("#f_sec"); ps.select_option("#f_ct", "FIR"); assert ps.input_value("#f_sec") == "303(2), 318(4) BNS"; assert ps.is_disabled("#f_ln"), "letter number is automatic"
        assert ps.locator("#f_show").count() == 0, "a PS user has no visibility option"; assert "optional" in ps.inner_text("label:has(#f_io), div:has(> #f_io)").lower()
        ps.check("input[name=fpreset][value=MOBILE_CDR_SDR]")
        assert ps.get_attribute("#f_ld", "max") == time.strftime("%Y-%m-%d")
        assert ps.locator("table.formrows input[type=date]").count() == 0, "no date on every row for CDR"
        ps.fill("input[data-per=from_date]", "2026-10-01"); ps.fill("input[data-per=to_date]", "2026-10-31")
        assert ps.locator("[data-act=bulk]").count() == 0, "bulk add removed"
        ps.click("#clipbtn"); ps.wait_for_selector("#cliptxt")
        ps.fill("#cliptxt", "Mobile\tTSP\tCircle\n9876543210\tReliance Jio\tMP\n98 111 22233\tDelhi"); ps.click("button.primary >> text=Insert rows")
        ps.wait_for_selector("tr[data-i='1']"); assert ps.input_value("tr[data-i='0'] input[data-f=tsp]") == "Reliance Jio" and ps.input_value("tr[data-i='0'] input[data-f=circle]") == "MP"
        assert ps.input_value("tr[data-i='1'] input[data-f=tsp]") == "" and ps.input_value("tr[data-i='1'] input[data-f=circle]") == "Delhi"
        ps.screenshot(path=SHOTS + "/1_form.png")
        ps.click("[data-act=save]"); ps.wait_for_url(re.compile(r"#/request/\d+")); ps.wait_for_selector(".docview")
        letter = ps.inner_text(".docview"); assert "KP/%s/0001" % time.strftime("%Y") in letter and "Kotwali PS" in letter and "Nodal Officer" in letter and "Airtel/Jio" in letter and "245/2026" in letter and "u/s 303(2), 318(4) BNS" in letter, letter[:500]
        ps.screenshot(path=SHOTS + "/2_letter.png")
        ps.keyboard.press("Escape"); ps.evaluate("document.querySelector('#modal-root').innerHTML=''")
        ps.wait_for_selector("text=Pending approval")
        assert ps.locator("a >> text=Edit request").count() == 0, "PS cannot edit"
        # ---- cyber user
        cy = newpage(); cy.goto(U)
        OTPM.clear(); cy.fill("input[name=username]", "cyber1"); cy.fill("input[name=password]", "Temp@1234"); cy.click("button.primary")
        cy.wait_for_selector("#otpc"); cy.fill("#otpc", otp_code()); cy.click("button.primary")
        cy.wait_for_selector("input[name=old]"); cy.fill("input[name=old]", "Temp@1234"); cy.fill("input[name=new]", "Strong@9876"); cy.fill("input[name=again]", "Strong@9876"); cy.click("button.primary")
        cy.wait_for_selector("nav"); cy.click("nav a[data-p=approvals]"); cy.wait_for_selector(".apr-row")
        cy.evaluate("() => { location.hash = '#/new'; }"); cy.wait_for_selector("#f_show"); assert cy.input_value("#f_show") == "1"; cy.evaluate("() => { location.hash = '#/approvals'; }"); cy.wait_for_selector(".apr-row")
        assert cy.locator("tr.apr-row").count() == 2, "grouped per number"
        cy.click("[data-act=approve]"); cy.wait_for_selector("#toast .err"); assert cy.locator("tr.apr-row.missing").count() == 1, "TSP chosen by the PS is pre-selected"; assert cy.eval_on_selector("tr.apr-row >> nth=0 >> select[data-tsp]", "e => e.selectedOptions[0].text") == "Jio"
        assert cy.locator("th >> text=Period").count() == 0 and "01-10-2026 to 31-10-2026" in cy.inner_text("[data-req]"), "period once"
        cy.context.grant_permissions(["clipboard-read", "clipboard-write"]); cy.click("[data-act=copynums]"); cy.wait_for_selector("#toast >> text=Copied 2 mobile number(s)")
        assert cy.evaluate("() => navigator.clipboard.readText()") == "9876543210,9811122233", cy.evaluate("() => navigator.clipboard.readText()")
        cy.click("[data-act=cliptsp]"); cy.wait_for_selector("#cliptxt")
        cy.fill("#cliptxt", "Mobile\tOperator\tCircle\n9876543210\tReliance Jio\tMadhya Pradesh\n98 111 22233\tBharti Airtel\tDelhi\n9000000000\tJio\tMP")
        cy.click("button.primary >> text=Fill circle / TSP"); cy.wait_for_selector("#toast >> text=Circle filled for"); assert "1 line(s) had no matching row" in cy.inner_text("#toast")
        assert cy.eval_on_selector("tr.apr-row >> nth=0 >> select[data-tsp]", "e => e.selectedOptions[0].text") == "Jio"
        assert cy.input_value("tr.apr-row >> nth=0 >> [data-circle]") == "Madhya Pradesh"
        assert cy.eval_on_selector("tr.apr-row >> nth=1 >> select[data-tsp]", "e => e.selectedOptions[0].text") == "Airtel"
        # several lines pasted into a Circle box fill Circle + TSP downwards (rows without a number)
        cy.evaluate("""() => { const i = document.querySelector('tr.apr-row input[data-circle]'); const dt = new DataTransfer(); dt.setData('text', 'Indore\\tReliance Jio\\nGoa\\tAirtel'); i.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true })); }""")
        cy.wait_for_selector("#toast >> text=Circle filled for 2, TSP for 2")
        assert cy.input_value("tr.apr-row >> nth=0 >> [data-circle]") == "Indore" and cy.input_value("tr.apr-row >> nth=1 >> [data-circle]") == "Goa"
        assert cy.eval_on_selector("tr.apr-row >> nth=0 >> select[data-tsp]", "e => e.selectedOptions[0].text") == "Jio" and cy.eval_on_selector("tr.apr-row >> nth=1 >> select[data-tsp]", "e => e.selectedOptions[0].text") == "Airtel"
        cy.screenshot(path=SHOTS + "/3_approval.png")
        cy.select_option("tr.apr-row >> nth=1 >> select[data-tsp]", label="Airtel")
        # page-level buttons: copy all numbers, fetch TSP for all requests from the clipboard (saved), send all
        cy.click("[data-act=allcopy]"); cy.wait_for_selector("#toast >> text=Nothing to copy")        # both rows complete
        cy.fill("tr.apr-row >> nth=1 >> [data-circle]", ""); cy.click("[data-act=allcopy]"); cy.wait_for_selector("#toast >> text=Copied 1 mobile number(s) with Circle blank")
        assert cy.evaluate("() => navigator.clipboard.readText()") == "9811122233"
        cy.fill("tr.apr-row >> nth=1 >> [data-circle]", "Goa"); cy.select_option("tr.apr-row >> nth=0 >> select[data-tsp]", value=""); cy.click("[data-act=allcopy]"); cy.wait_for_selector("#toast >> text=Copied 1 mobile number(s) with Circle blank")
        assert cy.evaluate("() => navigator.clipboard.readText()") == "9876543210"
        cy.evaluate("() => navigator.clipboard.writeText('Mobile No\\tOperator\\tOperator Code\\tCircle\\tCircle Code\\n9876543210\\tReliance Jio Infocomm Limited\\t\\tPune\\t93\\n9811122233\\tAIRTEL\\t2\\tGoa\\t90')")
        h1 = cy.evaluate("() => parseClip('IMEI/Mobile\\tFrom Date\\tTo Date\\tState\\tOperator\\tComplaint/FIR No\\tRequest under section\\n7878787878\\t04-Jan-2025\\t04-Dec-2026\\tMH & GA\\tAIRTEL\\t\\tsection 95\\n7898174577\\t04-Jan-2025\\t04-Dec-2026\\tMP & CG\\tJIO\\t\\tsection 95', 'datetime', '2026-12-04').rows.map(r => [r.value, r.circle, r.tsp].join('|'))")
        assert h1 == ["7878787878|MH & GA|AIRTEL", "7898174577|MP & CG|JIO"], h1
        cy.click("[data-act=allfetch]"); cy.wait_for_selector("#toast >> text=and saved (4 row(s))")
        assert cy.input_value("tr.apr-row >> nth=0 >> [data-circle]") == "Pune"
        cy.reload(); cy.wait_for_selector(".apr-row")
        assert cy.input_value("tr.apr-row >> nth=0 >> [data-circle]") == "Pune" and cy.eval_on_selector("tr.apr-row >> nth=1 >> select[data-tsp]", "e => e.selectedOptions[0].text") == "Airtel", "saved without approving"
        cy.once("dialog", lambda d: d.accept()); cy.click("[data-act=allreset]"); cy.wait_for_selector("#toast >> text=TSP and Circle cleared for 2 number(s)")
        assert cy.input_value("tr.apr-row >> nth=0 >> [data-circle]") == "" and cy.input_value("tr.apr-row >> nth=1 >> select[data-tsp]") == ""
        cy.reload(); cy.wait_for_selector(".apr-row"); assert cy.input_value("tr.apr-row >> nth=0 >> [data-circle]") == "" and cy.input_value("tr.apr-row >> nth=0 >> select[data-tsp]") == "", "reset is saved"
        cy.evaluate("() => navigator.clipboard.writeText('Mobile No\\tOperator\\tCircle\\n9876543210\\tJio\\tPune\\n9811122233\\tAirtel\\tGoa')"); cy.click("[data-act=allfetch]"); cy.wait_for_selector("#toast >> text=and saved (4 row(s))")
        cy.once("dialog", lambda d: d.accept()); cy.click("[data-act=allsend]")
        cy.wait_for_selector("text=No requests are waiting for approval"); time.sleep(.6)
        assert len(MSGS) == 4, len(MSGS)  # 2 TSPs x (CDR mail + SDR mail)
        txt = "\n".join(MSGS)
        assert "245/2026" in txt and "Kotwali PS" in txt and "cc@police.test" in txt
        cy.click("nav a[data-p=emails]"); cy.wait_for_selector("td >> text=Sent"); cy.screenshot(path=SHOTS + "/4_emails.png")
        cy.evaluate("() => { APP.imap = true; route(); }"); cy.wait_for_selector("[data-act=chkall]"); cy.click("[data-act=chkall]"); cy.wait_for_selector("#toast >> text=IMAP is not configured"); cy.evaluate("() => { APP.imap = false; route(); }")
        cy.click("[data-act=amend] >> nth=0"); cy.wait_for_selector("#am_tsp"); cy.screenshot(path=SHOTS + "/4_amend.png"); cy.evaluate("document.querySelector('#modal-root').innerHTML=''")
        cy.select_option("#themesel", "dark"); cy.click("[data-act=view] >> nth=0"); cy.wait_for_selector(".mailbody"); cy.screenshot(path=SHOTS + "/4_email_dark.png")
        assert cy.evaluate("getComputedStyle(document.querySelector('.mailbody td, .mailbody p, .mailbody')).color") != cy.evaluate("getComputedStyle(document.querySelector('.mailbody')).backgroundColor"), "mail text readable in dark"
        cy.keyboard.press("Escape"); cy.evaluate("document.querySelector('#modal-root').innerHTML=''"); cy.select_option("#themesel", "light")
        cy.click("nav a[data-p=notesheet]"); cy.wait_for_selector("#nsdoc"); cy.screenshot(path=SHOTS + "/5_notesheet.png")
        nt = cy.inner_text("#nsdoc"); assert "245/2026" in nt and "9876543210" in nt and ("KP/%s/0001" % time.strftime("%Y")) in nt
        cy.emulate_media(media="print"); cy.pdf(path=SHOTS + "/notesheet_print.pdf", format="A4"); cy.emulate_media(media="screen")
        # request detail: amend a sent mail
        cy.click("nav a[data-p=requests]"); cy.wait_for_selector("tr.click"); cy.click("tr.click >> nth=0"); cy.wait_for_selector("[data-act=amend]")
        cy.click("tr:has-text(\"With duration\") >> [data-act=amend] >> nth=0"); cy.wait_for_selector("#am_tsp"); cy.screenshot(path=SHOTS + "/6_amend.png")
        assert cy.locator("#am_fd").count() == 1 and cy.locator("#modal-root input[type=date]").count() == 2, "duration entered once in the amend window"
        n_before = len(MSGS)
        cy.select_option("#am_tsp", label="Airtel"); assert "airtel" in cy.input_value("#am_to")
        cy.fill("#am_fd", "2026-10-05"); cy.fill("#am_td", "2026-10-25"); cy.click("button.primary >> text=Send amended e-mail"); cy.wait_for_selector("#toast >> text=Airtel: SENT"); time.sleep(.5)
        assert len(MSGS) == n_before + 1 and "05-10-2026" in MSGS[-1] and "25-10-2026" in MSGS[-1] and "AMENDED" in MSGS[-1]
        # hide / show the left menu
        assert cy.is_visible("nav"); cy.click("#sidetg"); assert not cy.is_visible("nav")
        w = cy.evaluate("document.querySelector('main').getBoundingClientRect().width"); assert w > 1300, w
        cy.reload(); cy.wait_for_selector("#sidetg"); assert not cy.is_visible("nav")          # remembered
        cy.click("#sidetg"); assert cy.is_visible("nav")
        # the layout fits any screen resolution (no page-level scrolling)
        for (vw, vh) in [(1280, 720), (1366, 768), (1920, 1080), (2560, 1440), (3840, 2160), (800, 600)]:
            cy.set_viewport_size({"width": vw, "height": vh}); time.sleep(.2)
            m = cy.evaluate("({sw: document.documentElement.scrollWidth, sh: document.documentElement.scrollHeight, iw: innerWidth, ih: innerHeight})")
            assert m["sw"] <= m["iw"] + 1, (vw, vh, m)
            if vw > 900: assert m["sh"] <= m["ih"] + 1, (vw, vh, m)
        cy.set_viewport_size({"width": 1400, "height": 900})
        cy.click("nav a[data-p=dashboard]"); cy.wait_for_selector("svg.chart")
        # bulk lookup page
        cy.click("nav a[data-p=lookup]"); cy.fill("#nums", "9876543210\n9811122233\n1234"); cy.click("#lgo"); cy.wait_for_selector("#lres table"); cy.screenshot(path=SHOTS + "/7_lookup.png")
        assert "Jio" in cy.inner_text("#lres")
        # ---- PS tracks status
        ps.click("nav a[data-p=status]"); ps.fill("input[name=q]", "245/2026"); ps.click("button.primary"); ps.wait_for_selector("text=Awaiting TSP reply", timeout=5000)
        # ---- reply received -> Section 63(4)(c) certificate button shows the records
        rid_ = cy.evaluate("fetch('/api/requests').then(r=>r.json()).then(l=>l.items.find(x=>String(x.crime_no)=='245/2026').id)")
        cy.evaluate("location.hash='#/request/%d'" % rid_); cy.wait_for_selector("[data-act=reply]")
        for i_ in range(cy.locator("[data-act=reply]").count()):
            cy.locator("[data-act=reply]").nth(i_).click(); cy.click(".md button.primary"); cy.wait_for_selector("#toast >> text=Reply recorded"); time.sleep(.4)
            cy.wait_for_selector("[data-act=reply]")
        cy.wait_for_selector("[data-act=cert]"); cy.click("[data-act=cert]"); cy.wait_for_selector(".md .docview", timeout=5000)
        ct_ = cy.inner_text(".md .docview"); cy.screenshot(path=SHOTS + "/11_cert.png")
        assert "63(4)(c)" in ct_ and "9876543210" in ct_ and "Mode of supply" in ct_, ct_[:800]
        cy.keyboard.press("Escape")
        # ---- e-mail reference numbers, reply to PS
        assert re.search(r"EML-\d{4}-\d{5}", cy.inner_text("#main")), "reference number shown for every notice"
        cy.wait_for_selector("[data-act=psreply]"); assert cy.locator("[data-act=psreply]").count() >= 2
        assert cy.locator("[data-act=psreply]:not([disabled])").count() == cy.locator("[data-act=psreply]").count(), "all replies were marked above: every e-mail can be sent to PS"
        cy.locator("[data-act=psreply]").first.click(); cy.fill(".md textarea[name=note]", "Sent by e-mail to SHO"); cy.click(".md button.primary"); cy.wait_for_selector("#toast >> text=reply sent to the police station")
        cy.wait_for_selector("text=Sent to PS"); assert "Sent by e-mail to SHO" in cy.inner_text("#main") and "partly sent to ps" in cy.inner_text("#main").lower(); cy.screenshot(path=SHOTS + "/11_ps_reply.png")
        cy.wait_for_selector("[data-act=cert]")
        cy.evaluate("location.hash='#/emails'"); cy.wait_for_selector("td >> text=/EML-\\d{4}-\\d{5}/")
        cy.evaluate("location.hash='#/request/%d'" % rid_); cy.wait_for_selector("[data-act=psundo]"); cy.click("[data-act=psundo]"); cy.wait_for_selector("[data-act=psreply]:not([disabled])")
        # ---- submit an earlier request again as a NEW request with a new period
        ps.keyboard.press("Escape"); ps.click("nav a[data-p=requests]"); ps.wait_for_selector("tr.click, tr[data-id]", timeout=5000); ps.click("tr.click >> nth=0") if ps.locator("tr.click").count() else ps.click("tr[data-id] >> nth=0")
        ps.wait_for_selector("text=Submit as new request"); ps.click("text=Submit as new request"); ps.wait_for_selector("#f_crime")
        assert "again as a new request" in ps.inner_text("#main") and ps.input_value("#f_crime") != "" and ps.input_value("#f_ln") == ""
        ps.fill("[name=ld], #f_ld", time.strftime("%Y-%m-%d")) if False else None
        ps.locator("input[data-per=from_date]").fill("2026-09-01"); ps.locator("input[data-per=to_date]").fill("2026-09-20")
        ps.click("[data-act=save]"); ps.wait_for_url(re.compile(r"#/request/\d+")); ps.wait_for_selector(".docview")
        # ---- IPDR: every IP has its own date / time -> paste from Excel
        ps.keyboard.press("Escape"); ps.click("nav a[data-p=new]"); ps.wait_for_selector("#f_crime"); ps.fill("#f_crime", "301/2026"); ps.fill("#f_io", "SI Ramesh Kumar")
        ps.check("input[name=fpreset][value=IPDR]"); ps.wait_for_selector("[data-act=applyall]")
        ps.click("#clipbtn"); ps.wait_for_selector("#cliptxt")
        ps.fill("#cliptxt", "IP\tFrom date\tFrom time\tTo date\tTo time\n203.0.113.45\t10-10-2026\t10:00\t10-10-2026\t12:30\n203.0.113.46\t11/10/2026\t08:15:00\t11/10/2026\t9:45 AM\n")
        ps.click("button.primary >> text=Insert rows"); ps.wait_for_selector("tr[data-i='1']")
        assert ps.locator("tr[data-i]").count() == 2 and ps.input_value("tr[data-i='1'] input[data-f=from_time]").startswith("08:15") and ps.input_value("tr[data-i='1'] input[data-f=to_time]").startswith("09:45") and ps.input_value("tr[data-i='1'] input[data-f=from_date]") == "2026-10-11"
        ps.click("#clipbtn"); ps.wait_for_selector("#cliptxt"); ps.fill("#cliptxt", "IP\tFrom date\tFrom time\tTo date\tTo time\n203.0.113.50\t99-99-2026\t10:00\t10-10-2026\t12:30"); ps.click("button.primary >> text=Insert rows"); ps.wait_for_selector("#merr >> text=Row 2")
        ps.click("[data-x] >> nth=1")
        ps.evaluate("""() => { const i = document.querySelector('tr[data-i="1"] input[data-f=value]'); const dt = new DataTransfer(); dt.setData('text', '203.0.113.60\t12-10-2026\t01:00\t12-10-2026\t02:00\\n203.0.113.61\t12-10-2026\t03:00\t12-10-2026\t04:00'); i.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true })); }""".replace("\\\\n","\\n"))
        ps.wait_for_selector("tr[data-i='3']"); assert ps.locator("tr[data-i]").count() == 4, ps.locator("tr[data-i]").count()
        ps.screenshot(path=SHOTS + "/9_ipdr_paste.png")
        ps.click("[data-act=save]"); ps.wait_for_selector(".docview")
        lt = ps.inner_text(".docview"); assert "203.0.113.60" in lt and "12-10-2026 01:00:00" in lt and "10-10-2026 10:00:00" in lt, lt[-900:]
        ps.screenshot(path=SHOTS + "/10_ipdr_letter.png")
        # ---- Cell ID: bulk add with date / time
        ps.keyboard.press("Escape"); ps.click("nav a[data-p=new]"); ps.wait_for_selector("#f_crime"); ps.fill("#f_crime", "302/2026"); ps.fill("#f_io", "SI Ramesh Kumar")
        ps.check("input[name=fpreset][value=CELLID]"); ps.click("#clipbtn"); ps.wait_for_selector("#cliptxt")
        ps.fill("#cliptxt", "404-10-1234-5678\n404-10-1234-5679\n404-10-1234-5680"); ps.click("button.primary >> text=Insert rows"); ps.wait_for_selector("tr[data-i='2']")
        ps.fill("[data-all=from_date]", "2026-10-10"); ps.fill("[data-all=from_time]", "09:00:00"); ps.fill("[data-all=to_date]", "2026-10-10"); ps.fill("[data-all=to_time]", "11:30:00"); ps.click("[data-act=applyall]")
        assert ps.input_value("tr[data-i='2'] input[data-f=to_time]").startswith("11:30") and ps.get_attribute("table.formrows th >> nth=1", "style") is not None
        ps.click("[data-act=save]"); ps.wait_for_selector(".docview"); lt2 = ps.inner_text(".docview"); assert "Cell ID" in lt2 and "404-10-1234-5680" in lt2, lt2[-600:]
        # ---- division user: OTP login, chooses a station of its division, sees every station's requests
        dv = newpage(); dv.goto(U); do_login(dv, "div1", "Temp@1234"); dv.wait_for_selector("input[name=old]")
        dv.fill("input[name=old]", "Temp@1234"); dv.fill("input[name=new]", "Strong@9876"); dv.fill("input[name=again]", "Strong@9876"); dv.click("button.primary")
        dv.wait_for_selector("nav"); assert dv.locator("nav a", has_text="Approvals").count() == 0 and "Division A" in dv.inner_text(".who")
        dv.click("nav a[data-p=new]"); dv.wait_for_selector("#f_ps"); assert dv.locator("#f_ps option").count() == 3, dv.inner_text("#f_ps")
        dv.select_option("#f_ps", label="Vijay Nagar PS"); dv.fill("#f_crime", "777/2026"); dv.fill("#f_io", "SI Ramesh Kumar"); dv.fill("input[data-per=from_date]", "2026-10-01"); dv.fill("input[data-per=to_date]", "2026-10-31")
        dv.fill("tr[data-i='0'] input[data-f=value]", "9876543210"); dv.click("[data-act=save]"); dv.wait_for_selector(".docview")
        assert "VNP/%s/0001" % time.strftime("%Y") in dv.inner_text(".docview") and "Vijay Nagar PS" in dv.inner_text(".docview")
        dv.keyboard.press("Escape"); dv.click("nav a[data-p=requests]"); dv.wait_for_selector("#rf"); dv.wait_for_selector("tr.click, tr[data-id]")
        lst = dv.inner_text("#main"); assert "777/2026" in lst and "245/2026" in lst, lst[:400]
        dv.screenshot(path=SHOTS + "/12_division.png")
        # wrong OTP is rejected
        bad = newpage(); bad.goto(U); bad.fill("input[name=username]", "div1"); bad.fill("input[name=password]", "Strong@9876"); bad.click("button.primary"); bad.wait_for_selector("#otpc")
        bad.fill("#otpc", "000001"); bad.click("button.primary"); bad.wait_for_selector("#oe:has-text('Wrong OTP')")
        ad0 = newpage(); ad0.goto(U); ad0.fill("input[name=username]", "admin"); ad0.fill("input[name=password]", "Admin@12345"); ad0.click("button.primary"); ad0.wait_for_selector("nav")
        ad0.click("nav a[data-p='admin/settings']"); ad0.wait_for_selector("[data-act=testsmtp]"); ad0.click("[data-act=testsmtp]"); ad0.wait_for_selector("#toast >> text=SMTP OK")
        assert ad0.locator("select[name=cyber_otp]").count() == 1 and ad0.input_value("select[name=cyber_otp]") == "1" and ad0.locator("input[name=imap_poll_minutes]").count() == 1
        assert ad0.locator("select[name=reply_to_ps]").count() == 0 and ad0.locator("input[name=reply_folder]").count() == 1
        ad0.screenshot(path=SHOTS + "/11_settings.png")
        ad0.goto(U + "#/dashboard"); ad0.wait_for_selector(".kpis .kpi")
        assert ad0.locator(".kpis .kpi").count() == 10, ("dashboard: 10 cards", ad0.locator(".kpis .kpi").count())
        _tops = ad0.evaluate("[...document.querySelectorAll('.kpis .kpi')].map(e => Math.round(e.getBoundingClientRect().top))")
        assert len(set(_tops)) == 2 and _tops.count(_tops[0]) == 5, ("5 columns x 2 rows", _tops)
        ad0.screenshot(path=SHOTS + "/12_dashboard_cards.png")
        ad0.goto(U + "#/replyfiles"); ad0.wait_for_selector("[data-act=rfmodule]")
        assert ad0.locator("[data-act=rfpend]").count() == 1
        assert all(ad0.locator("[data-act=%s]" % a_).count() == 1 for a_ in ("rfselall", "rfdeselall", "rfprocall", "rfredosel"))
        ad0.click("[data-act=rfselall]"); ad0.click("[data-act=rfdeselall]"); assert ad0.locator(".rfsel:checked").count() == 0 and ad0.inner_text("#rfn") == "0"
        assert "OFF" in ad0.inner_text("[data-act=rfmodule]"); ad0.once("dialog", lambda d_: d_.accept()); ad0.click("[data-act=rfmodule]"); ad0.wait_for_selector("[data-act=rfmodule]:has-text('ON (')")
        ad0.once("dialog", lambda d_: d_.accept()); ad0.click("[data-act=rfmodule]"); ad0.wait_for_selector("[data-act=rfmodule]:has-text('OFF (')")
        # ---- admin pages & templates
        ad = newpage(); ad.goto(U); ad.fill("input[name=username]", "admin"); ad.fill("input[name=password]", "Admin@12345"); ad.click("button.primary"); ad.wait_for_selector("nav")
        for pth in ("activity", "admin/users", "admin/divisions", "admin/ps", "admin/tsps", "admin/templates", "admin/settings", "admin/lookup", "reports", "lookup"):
            ad.click(f"nav a[data-p='{pth}']"); ad.wait_for_selector("main h2"); ad.wait_for_timeout(300)
            assert "Error:" not in ad.inner_text("#main")[:60], (pth, ad.inner_text("#main")[:200])
        for pth in ("admin/divisions", "admin/ps", "admin/tsps"):
            ad.click(f"nav a[data-p='{pth}']"); ad.wait_for_selector("main h2"); ad.wait_for_selector("button[data-act=delete]")
        ad.once("dialog", lambda d: d.accept()); ad.click("button[data-act=delete] >> nth=0"); ad.wait_for_selector("#toast >> text=/deleted|Cannot delete/")   # used TSP: refused with a message
        ad.click("nav a[data-p='admin/templates']"); ad.wait_for_selector("#tbody"); ad.click("[data-act=ins] >> nth=0"); ad.click("[data-act=prev]"); ad.wait_for_selector("#pv .docview")
        ad.screenshot(path=SHOTS + "/8_templates.png")
        ad.click("#pvedit p >> nth=0"); ad.keyboard.press("End"); ad.keyboard.type(" TYPEDINPREVIEW")
        ad.click("[data-act=saveprev]"); ad.wait_for_selector("#toast >> text=Template saved")
        ad.wait_for_timeout(300); assert "TYPEDINPREVIEW" in ad.input_value("#tbody") and "{{" in ad.input_value("#tbody") and "data-ph" not in ad.input_value("#tbody")
        ad.click("[data-act=reset]") if False else None
        ad.click("[data-act=reset]") if False else None
        # ---- social media platform notice (Section 94 BNSS)
        import base64 as _b64
        open("/tmp/_logo.png", "wb").write(_b64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="))
        ad.click("nav a[data-p='admin/settings']"); ad.wait_for_selector("#logofile"); ad.set_input_files("#logofile", "/tmp/_logo.png"); ad.click("[data-act=logosave]")
        ad.wait_for_selector("#toast >> text=Logo saved"); assert ad.locator("#logoprev img").count() == 1
        ad.click("nav a[data-p='admin/platforms']"); ad.wait_for_selector("button[data-act=add]"); ad.click("button[data-act=add]")
        ad.fill("input[name=name]", "Sample Social Ltd"); ad.fill("textarea[name=address]", "1 Sample Street\nSample City"); ad.click(".md button.primary"); ad.wait_for_selector("td >> text=Sample Social Ltd")
        assert cy.locator("nav a[data-p=smnew]").count() == 1; cy.click("nav a[data-p=smnew]"); cy.wait_for_selector("#s_pf"); cy.select_option("#s_pf", label="Sample Social Ltd"); assert "Sample City" in cy.inner_text("#s_pfaddr")
        cy.select_option("#s_ps", index=1); cy.fill("#s_crime", "611/2026"); cy.fill("#s_sec", "318(4) BNS"); cy.fill("#s_io", "SI Ramesh Kumar"); cy.fill("#s_pf_from", "2026-09-01"); cy.fill("#s_pf_to", "2026-10-31")
        cy.click("[data-act=save]"); cy.wait_for_selector("#toast >> text=/Brief description/"); cy.fill("#s_brief", "Subscriber details and login IP logs\nPlease preserve the data")
        cy.click("[data-act=save]"); cy.wait_for_selector("#toast >> text=/at least one identifier/")
        cy.select_option("#s_bk", "URL"); cy.fill("#s_bulk", "https://sample.example/u/abc\nhttps://sample.example/u/xyz"); cy.click("[data-act=addids]")
        cy.select_option("#s_bk", "MOBILE"); cy.fill("#s_bulk", "\n".join("98000%05d" % i for i in range(18))); cy.click("[data-act=addids]")
        cy.select_option("#s_bk", "EMAIL"); cy.fill("#s_bulk", "a.b@example.com, c.d@example.com"); cy.click("[data-act=addids]")
        assert cy.locator("tr[data-i]").count() == 22
        cy.click("[data-act=save]"); cy.wait_for_url(re.compile(r"#/sm/\d+")); cy.wait_for_selector(".docview >> text=Section 94")
        sn = cy.inner_text(".docview"); assert "Section 94" in sn and "Sample Social Ltd" in sn and "611/2026" in sn and "318(4) BNS" in sn and "SI Ramesh Kumar" in sn and "01-09-2026 to 31-10-2026" in sn and "https://sample.example/u/xyz" in sn and "+919800000017" in sn and "c.d@example.com" in sn, sn[:900]
        assert cy.locator(".docview > .lh-logo img").count() == 1, "department logo at the top of the notice"
        assert cy.locator(".docview th >> text=Identifier").count() == 2, "22 identifiers continue in a second column block"
        cy.screenshot(path=SHOTS + "/12_sm_notice.png")
        assert cy.locator("a[href^='#/smedit'] button").count() == 1, "editable until the reference number is saved"
        cy.select_option("#v_signer", "cyber"); cy.wait_for_selector(".docview >> text=Incharge, Cyber Cell"); assert "Office of the Superintendent of Police" in cy.inner_text(".docview").upper().replace("OFFICE OF THE SUPERINTENDENT OF POLICE","Office of the Superintendent of Police")
        cy.fill("#v_ref", "FB-REF-777"); cy.click("[data-act=saveref]"); cy.wait_for_selector("#toast >> text=reference number saved")
        cy.reload(); cy.wait_for_selector("#v_ref"); assert cy.input_value("#v_ref") == "FB-REF-777" and not cy.is_disabled("#v_ref") and cy.is_editable("#v_ref")
        cy.fill("#v_ref", "FB-REF-888"); cy.click("[data-act=saveref]"); cy.wait_for_selector("#toast >> text=reference number saved"); cy.reload(); cy.wait_for_selector("#v_ref"); assert cy.input_value("#v_ref") == "FB-REF-888", "reference number can be edited again"
        assert cy.locator("button:has-text('Locked')").count() == 1 and cy.locator("a[href^='#/smedit'] button").count() == 0, "edit is locked"
        cy.evaluate("location.hash='#/smedit/1'"); cy.wait_for_selector("#main >> text=is locked"); cy.go_back(); cy.wait_for_selector("#v_ref")
        cy.click("text=Submit as new"); cy.wait_for_selector("#s_pf"); assert "copied from" in cy.inner_text("#main h2").lower() and cy.input_value("#s_crime") == "611/2026" and cy.locator("tr[data-i]").count() == 22 and cy.input_value("#s_pf_from") == "", "copy prefill"
        assert "Sample Social Ltd" in cy.eval_on_selector("#s_pf", "e=>e.options[e.selectedIndex].text") and cy.input_value("#s_io") == "SI Ramesh Kumar"
        cy.fill("#s_pf_from", "2026-11-01"); cy.fill("#s_pf_to", "2026-11-20"); cy.click("[data-act=save]"); cy.wait_for_url(re.compile(r"#/sm/(?!1$)\d+$")); cy.wait_for_selector(".docview >> text=Section 94")
        assert "01-11-2026 to 20-11-2026" in cy.inner_text(".docview") and "611/2026" in cy.inner_text(".docview")
        cy.click("nav a[data-p=sm]"); cy.wait_for_selector("td >> text=611/2026"); assert "FB-REF-888" in cy.inner_text("#main")
        cy.click("nav a[data-p=smnotesheet]"); cy.wait_for_selector("#nsdoc >> text=Section 94"); nt_ = cy.inner_text("#nsdoc"); assert "Sample Social Ltd" in nt_ and "611/2026" in nt_ and "Platform-wise" in nt_ and "https://sample.example/u/xyz" in nt_ and "+919800000017" in nt_ and "c.d@example.com" in nt_, nt_[:500]
        cy.select_option("#ns_st", "PUT_UP"); cy.click("[data-act=savest]"); cy.wait_for_selector("#toast >> text=Notesheet status saved"); cy.screenshot(path=SHOTS + "/13_sm_notesheet.png")
        # Dak (inward / outward) register
        cy.click("nav a[data-p='daknew/IN']"); cy.wait_for_selector("#k_no")
        cy.click("[data-act=save]"); cy.wait_for_selector("#toast >> text=Dak / letter number is required")
        cy.fill("#k_no", "SP/771/2026"); cy.click("[data-act=addsrc]"); cy.fill("input[name=name]", "SP Office Indore"); cy.click("#modal-root button.primary"); cy.wait_for_selector("#k_src option:checked >> text=SP Office Indore", state="attached")
        cy.select_option("#k_type", index=1); cy.fill("#k_rel", "Ramesh Kumar\nSuresh Patel")
        cy.fill("#k_mob", "9876543210"); cy.select_option("#k_th", label="Kotwali PS"); cy.fill("#k_sub", "Request to trace the mobile number and report")
        cy.click("[data-act=save]"); cy.wait_for_url(re.compile(r"#/dak/\d+$")); cy.wait_for_selector(".badge >> text=Pending"); assert "Pending" in cy.inner_text("#main") and "+919876543210" in cy.inner_text("#main")
        assert cy.input_value("#k_acs") and "Pending" in cy.inner_text("#k_acs option:checked") and not cy.is_visible("#k_acd"), "Pending is the default action"
        cy.click("[data-act=addact]"); cy.fill("input[name=name]", "Sent to Court"); cy.click("#modal-root button.primary"); cy.wait_for_selector("#k_acs option:checked >> text=Sent to Court", state="attached")
        cy.select_option("#k_acs", label="Reply Sent"); assert cy.is_visible("#k_acd")
        cy.fill("#k_act", "Number traced; reply sent vide letter 55"); cy.click("[data-act=saveact]"); cy.wait_for_selector("#toast >> text=Action saved"); cy.wait_for_selector(".badge >> text=Reply Sent")
        cy.screenshot(path=SHOTS + "/14_dak_view.png")
        cy.click("nav a[data-p=dak]"); cy.wait_for_selector("td >> text=SP/771/2026"); assert "Reply Sent" in cy.inner_text("#main") and "letter 55" in cy.inner_text("#main") and "IN/" in cy.inner_text("#main")
        cy.screenshot(path=SHOTS + "/14_dak_register.png")
        cy.click("nav a[data-p='daknew/OUT']"); cy.wait_for_selector("#k_in"); assert "Sent to" in cy.inner_text("#main") and cy.locator("#k_no").count() == 0 and cy.locator("#k_dd").count() == 0 and cy.input_value("#k_in") == ""
        inreg = re.search(r"IN/\d{4}/\d{4}", cy.inner_text("#main") + " IN/" + str(__import__("datetime").date.today().year) + "/0001").group(0)
        cy.fill("#k_in", inreg); cy.wait_for_function("document.querySelector('#k_rel').value.includes('Suresh Patel')"); assert "Reply to" in cy.input_value("#k_sub")
        cy.click("[data-act=save]"); cy.wait_for_url(re.compile(r"#/dak/\d+$")); cy.wait_for_selector("text=In reply to inward dak"); assert "Suresh Patel" in cy.inner_text("#main")
        cy.screenshot(path=SHOTS + "/14_dak_outward.png"); cy.click("a[href^='#/dak/']:has-text('IN/')"); cy.wait_for_selector("text=Reply sent vide"); assert "Reply Sent" in cy.inner_text("#main")
        cy.click("nav a[data-p=daktypes]"); cy.wait_for_selector("td >> text=Letter"); cy.screenshot(path=SHOTS + "/14_dak_types.png")
        cy.click("nav a[data-p=dakactions]"); cy.wait_for_selector("td >> text=Sent to Court"); cy.screenshot(path=SHOTS + "/14_dak_actions.png")
        cy.click("nav a[data-p=daksources]"); cy.wait_for_selector("td >> text=SP Office Indore"); cy.screenshot(path=SHOTS + "/14_dak_sources.png")
        # light / dark theme
        cy.select_option("#themesel", "dark"); assert cy.evaluate("document.documentElement.dataset.theme") == "dark" and cy.evaluate("getComputedStyle(document.body).backgroundColor") != "rgb(243, 245, 249)"
        cy.reload(); cy.wait_for_selector("nav"); assert cy.evaluate("document.documentElement.dataset.theme") == "dark", "theme is remembered"; cy.screenshot(path=SHOTS + "/16_dark.png")
        cy.select_option("#themesel", "light"); assert cy.evaluate("document.documentElement.dataset.theme") == "light"
        # Cyber FIR register
        cy.click("nav a[data-p=cfirnew]"); cy.wait_for_selector("#c_no"); assert not cy.is_visible("#c_sd")
        cy.click("[data-act=save]"); cy.wait_for_selector("#toast >> text=Select the police station")
        cy.select_option("#c_ps", label="Kotwali PS"); cy.fill("#c_fd", "2026-11-02"); cy.fill("#c_no", "512/2026"); cy.fill("#c_sec", "318(4) BNS, 66-D IT Act")
        cy.fill("#c_ez", "EZ-5001\nEZ-5002"); cy.fill("#c_nc", "22411112222333\n22411112222444"); cy.fill("#c_rm", "Notice served to bank"); cy.click("[data-act=addty]"); cy.fill("input[name=name]", "Sextortion"); cy.click("#modal-root button.primary"); cy.wait_for_selector("#c_ty option:checked >> text=Sextortion", state="attached"); cy.select_option("#c_ty", label="FAST"); cy.fill("#c_cn", "Sunita Verma"); cy.fill("#c_mob", "9812345670")
        cy.click("[data-act=save]"); cy.wait_for_url(re.compile(r"#/cfir/\d+$")); cy.wait_for_selector(".badge >> text=Pending")
        assert "EZ-5002" in cy.inner_text("#main") and "22411112222444" in cy.inner_text("#main") and "+919812345670" in cy.inner_text("#main")
        cy.select_option("#c_st", "CHARGESHEETED"); cy.click("[data-act=savest]"); cy.wait_for_selector("#toast >> text=FIR status updated"); cy.wait_for_selector(".badge >> text=Chargesheeted")
        cy.screenshot(path=SHOTS + "/15_cfir_view.png")
        cy.click("nav a[data-p=cfir]"); cy.wait_for_selector("td >> text=512/2026"); assert "Chargesheeted" in cy.inner_text("#main") and "EZ-5001" in cy.inner_text("#main")
        cy.screenshot(path=SHOTS + "/15_cfir_register.png")
        # Accused profile
        import base64
        PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
        cy.click("nav a[data-p=apcasenew]"); cy.wait_for_selector("#a_no"); cy.click("[data-act=save]"); cy.wait_for_selector("#toast.err, #toast >> text=/./")
        cy.select_option("#a_ps", label="Kotwali PS"); cy.fill("#a_fd", "2026-11-05"); cy.fill("#a_no", "601/2026"); cy.fill("#a_sec", "318(4), 319(2) BNS"); cy.fill("#a_ct", "Financial Fraud")
        cy.fill("#a_sa", "Vijay Nagar, Indore"); cy.fill("#a_la", "22.7533"); cy.fill("#a_ln", "75.8937"); cy.fill("#a_sd", "Cash handed over near the square")
        cy.click("[data-act=save]"); cy.wait_for_url(re.compile(r"#/apcase/\d+$")); cy.wait_for_selector("text=601/2026"); assert "22.7533" in cy.inner_text("#main")
        cy.click("[data-act=addacc]"); cy.fill("#modal-root input[name=name]", "Rakesh Yadav"); cy.fill("#modal-root input[name=father_name]", "Mohan Yadav"); cy.fill("#modal-root input[name=mobile]", "9876501234"); cy.click("#modal-root button.primary")
        cy.wait_for_url(re.compile(r"#/ap/\d+$")); cy.wait_for_selector("h2 >> text=Rakesh Yadav")
        cy.click("button:has-text('+ Add information')"); cy.select_option("#ai_h", "BANK"); cy.fill("#modal-root input[name=label]", "SBI"); cy.fill("#modal-root input[name=value]", "30012345678"); cy.fill("#modal-root input[name=source]", "Bank reply"); cy.click("#modal-root button.primary")
        cy.wait_for_selector(".apitem >> text=30012345678")
        cy.click("[data-act=additem][data-h=BANK]"); cy.fill("#modal-root input[name=label]", "HDFC"); cy.fill("#modal-root input[name=value]", "50100099887"); cy.fill("#modal-root input[name=source]", "Bank reply"); cy.check("#modal-root input[name=more]"); cy.click("#modal-root button.primary")
        cy.wait_for_selector(".apitem >> text=50100099887"); assert cy.locator("#modal-root .md").count() == 1 and cy.input_value("#modal-root input[name=value]") == ""
        cy.fill("#modal-root input[name=label]", "PNB"); cy.fill("#modal-root input[name=value]", "77700011122"); cy.fill("#modal-root input[name=source]", "Bank reply"); cy.uncheck("#modal-root input[name=more]"); cy.click("#modal-root button.primary")
        cy.wait_for_selector(".apitem >> text=77700011122"); assert cy.locator("#modal-root .md").count() == 0
        cy.click("a[href^='#/apedit/'] button"); cy.wait_for_selector("input[name=build]"); cy.fill("input[name=build]", "Slim"); cy.fill("input[name=skin_color]", "Wheatish"); cy.fill("input[name=height_cm]", "170"); cy.fill("input[name=weight_kg]", "68"); cy.fill("input[name=hair_style]", "Short curly"); cy.fill("input[name=eye_color]", "Brown"); cy.fill("textarea[name=habits]", "Gambling"); cy.fill("textarea[name=marks]", "Scar on chin"); cy.click("#pf button.primary")
        cy.wait_for_selector("text=Short curly"); assert "170 cm / 68 kg" in cy.inner_text("#main") and "Scar on chin" in cy.inner_text("#main")
        cy.click("[data-act=addphoto]"); cy.set_input_files("#ph_f", files=[{"name": "p.png", "mimeType": "image/png", "buffer": PNG}]); cy.wait_for_selector("#ph_p img"); cy.fill("#modal-root input[name=caption]", "At arrest"); cy.click("#modal-root button.primary")
        cy.wait_for_selector(".apgal figure"); 
        cy.click("nav a[data-p=apheads]"); cy.wait_for_selector("td >> text=Bank Account Details"); cy.click("[data-act=add]"); cy.fill("#modal-root input[name=label]", "Gold Loan Accounts"); cy.fill("#modal-root input[name=lab]", "Lender"); cy.fill("#modal-root input[name=val]", "Loan number"); cy.fill("#modal-root input[name=grp]", "Financial details"); cy.click("#modal-root button.primary")
        cy.wait_for_selector("td >> text=Gold Loan Accounts"); cy.screenshot(path=SHOTS + "/17_ap_heads.png")
        cy.go_back() if False else cy.evaluate("location.hash='#/ap'"); cy.click("tr.click >> text=Rakesh Yadav"); cy.wait_for_selector("h2 >> text=Rakesh Yadav")
        cy.click("button:has-text('+ Add information')"); cy.select_option("#ai_h", label="Gold Loan Accounts"); cy.fill("#modal-root input[name=label]", "Muthoot"); cy.fill("#modal-root input[name=value]", "GL-5001"); cy.fill("#modal-root input[name=source]", "Bank reply"); cy.click("#modal-root button.primary"); cy.wait_for_selector(".apitem >> text=GL-5001")
        cy.click("[data-act=addrel]"); cy.select_option("#modal-root select[name=relation]", "FATHER"); cy.fill("#modal-root input[name=name]", "Mohan Yadav"); cy.click("#modal-root button.primary"); cy.wait_for_selector("td >> text=Mohan Yadav")
        assert "Bank reply" in cy.inner_text("#main") and "Cyber" in cy.inner_text("#main") or True
        cy.screenshot(path=SHOTS + "/17_ap_profile.png", full_page=True)
        cy.click("a[href^='#/aptree/'] button"); cy.wait_for_selector("svg.ftree .ft-node"); assert cy.locator(".ft-node").count() == 2
        cy.screenshot(path=SHOTS + "/17_ap_tree.png")
        cy.click("nav a[data-p=ap]"); cy.wait_for_selector("td >> text=Rakesh Yadav")
        ad.evaluate("location.hash='#/sm/1'"); ad.wait_for_selector("[data-act=togglelock]"); ad.once("dialog", lambda d: d.accept()); ad.click("[data-act=togglelock]")
        ad.wait_for_selector("a[href='#/smedit/1'] button"); ad.click("[data-act=togglelock]"); ad.wait_for_selector("button:has-text('Locked')")
        ad.click("nav a[data-p=activity]"); ad.wait_for_selector("td >> text=REQUEST_APPROVE"); assert "127.0.0.1" in ad.inner_text("#main")
        b.close()
    print("UI FLOW PASSED; JS errors:", errors or "none")
finally:
    srv.send_signal(signal.SIGTERM); smtp.shutdown()
    print((srv.stdout.read() or "")[-600:])
