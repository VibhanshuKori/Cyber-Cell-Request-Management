"""
APPLICATION INTELLIGENCE DATABASE (updatable)
=============================================
Which internet-calling / messaging application a destination IP / port / domain belongs to.

* Stored in  app_intelligence.csv  next to the program. It is created from the built-in list on first run;
  edit it (Excel / Notepad) to add or correct entries - the program reads it on every run.
  List values inside one cell are separated by ";".
* Built-in values were compiled from public provider documentation and Internet registry (ASN / prefix)
  information. IP ranges change: check "Valid Until" and refresh the entries from the provider's
  published lists / RIR WHOIS before relying on them in a report.

IMPORTANT - interpretation:
* A match only shows that the phone exchanged data with that provider's servers (a technical indicator).
  It does NOT show that a call took place, nor (for apps that share infrastructure, e.g. WhatsApp /
  Instagram / Messenger on Meta servers) which of the provider's apps was used.
"""
import csv
import datetime as dt
import ipaddress
import os
import re
import sys

APP_DIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.path.join(APP_DIR, "app_intelligence.csv")
FIELDS = ["Application Name", "Provider / Organization", "Category", "Known ASN", "Known IP Prefixes", "Known Domains",
          "Known Service Endpoints", "STUN/TURN Indicators", "Call Media Ports", "Protocol Indicators",
          "Shares Infrastructure With", "Last Updated Date", "Intelligence Source", "Confidence / Reliability",
          "Valid Until", "Notes"]
TODAY = "2026-12-06"
VALID = "2027-06-06"
SRC_PUB = "Built-in: provider public documentation + RIR / ASN registry data (verify before use)"

META_NETS = ("31.13.24.0/21;31.13.64.0/18;57.144.0.0/14;66.220.144.0/20;69.63.176.0/20;69.171.224.0/19;"
             "74.119.76.0/22;102.132.96.0/20;103.4.96.0/22;129.134.0.0/16;157.240.0.0/16;163.70.128.0/17;"
             "173.252.64.0/18;179.60.192.0/22;185.60.216.0/22;204.15.20.0/22;2a03:2880::/32;2620:0:1c00::/40")
META_NOTE = ("WhatsApp, Instagram and Facebook Messenger run on the same Meta servers: an IP / ASN match cannot tell "
             "which of these apps was used - only a domain (DNS) match or the provider's records can.")

BUILTIN = [
    {"Application Name": "WhatsApp", "Provider / Organization": "Meta Platforms Inc. (WhatsApp LLC)",
     "Category": "Messaging + Voice/Video calling", "Known ASN": "32934", "Known IP Prefixes": META_NETS,
     "Known Domains": "whatsapp.net;whatsapp.com;wa.me;whatsapp.biz",
     "Known Service Endpoints": "g.whatsapp.net:5222/443 (chat);mmg.whatsapp.net:443 (media);*.whatsapp.net",
     "STUN/TURN Indicators": "UDP 3478 (Meta relay / STUN)", "Call Media Ports": "UDP 3478;UDP 45395",
     "Protocol Indicators": "Chat: TCP 443/5222 (Noise protocol); Calls: UDP SRTP via relay or peer-to-peer",
     "Shares Infrastructure With": "Instagram;Facebook Messenger", "Confidence / Reliability": "Medium",
     "Notes": META_NOTE},
    {"Application Name": "Instagram", "Provider / Organization": "Meta Platforms Inc.",
     "Category": "Social + Voice/Video calling", "Known ASN": "32934", "Known IP Prefixes": META_NETS,
     "Known Domains": "instagram.com;cdninstagram.com;ig.me",
     "Known Service Endpoints": "i.instagram.com:443;edge-chat.instagram.com:443",
     "STUN/TURN Indicators": "UDP 3478 (Meta relay)", "Call Media Ports": "UDP 3478",
     "Protocol Indicators": "TCP 443 (HTTPS/MQTT); calls UDP SRTP",
     "Shares Infrastructure With": "WhatsApp;Facebook Messenger", "Confidence / Reliability": "Low",
     "Notes": META_NOTE},
    {"Application Name": "Facebook Messenger", "Provider / Organization": "Meta Platforms Inc.",
     "Category": "Messaging + Voice/Video calling", "Known ASN": "32934", "Known IP Prefixes": META_NETS,
     "Known Domains": "messenger.com;facebook.com;fbcdn.net;m.me;edge-mqtt.facebook.com",
     "Known Service Endpoints": "edge-mqtt.facebook.com:443;edge-chat.messenger.com:443",
     "STUN/TURN Indicators": "UDP 3478 (Meta relay)", "Call Media Ports": "UDP 3478",
     "Protocol Indicators": "MQTT over TCP 443; calls UDP SRTP",
     "Shares Infrastructure With": "WhatsApp;Instagram", "Confidence / Reliability": "Low", "Notes": META_NOTE},
    {"Application Name": "Telegram", "Provider / Organization": "Telegram Messenger Inc.",
     "Category": "Messaging + Voice/Video calling", "Known ASN": "62041;59930;62014;44907;211157",
     "Known IP Prefixes": "91.105.192.0/23;91.108.4.0/22;91.108.8.0/21;91.108.16.0/21;91.108.56.0/22;"
                          "95.161.64.0/20;149.154.160.0/20;185.76.151.0/24;2001:67c:4e8::/48;2001:b28:f23c::/46",
     "Known Domains": "telegram.org;t.me;telegram.me;tdesktop.com",
     "Known Service Endpoints": "MTProto data centres DC1-DC5 (149.154.160.0/20, 91.108.x.x) TCP 443/80/5222",
     "STUN/TURN Indicators": "Telegram reflectors UDP 596-599 / 1400", "Call Media Ports": "UDP 596-599;UDP 1400",
     "Protocol Indicators": "MTProto over TCP 443; calls UDP (own reflectors) or peer-to-peer",
     "Shares Infrastructure With": "", "Confidence / Reliability": "High",
     "Notes": "Own address space - an IP match is a reliable sign of Telegram use (not of a call)."},
    {"Application Name": "Signal", "Provider / Organization": "Signal Messenger LLC",
     "Category": "Messaging + Voice/Video calling", "Known ASN": "",
     "Known IP Prefixes": "",
     "Known Domains": "signal.org;whispersystems.org;chat.signal.org;sfu.voip.signal.org;voip.signal.org;signal.group",
     "Known Service Endpoints": "chat.signal.org:443;turn*.voip.signal.org (TURN);sfu.voip.signal.org (group calls)",
     "STUN/TURN Indicators": "TURN servers turn*.voip.signal.org UDP 3478 / TCP 443", "Call Media Ports": "UDP 3478",
     "Protocol Indicators": "TLS 443; calls WebRTC (UDP SRTP)",
     "Shares Infrastructure With": "Cloud hosting (AWS / Google / Cloudflare)", "Confidence / Reliability": "Low",
     "Notes": "Runs on shared cloud servers: identify only by domain (DNS data) - an IP alone is not enough."},
    {"Application Name": "Skype", "Provider / Organization": "Microsoft Corporation",
     "Category": "Voice/Video calling", "Known ASN": "8075",
     "Known IP Prefixes": "13.107.0.0/16;52.112.0.0/14;52.120.0.0/14;40.126.0.0/18",
     "Known Domains": "skype.com;skype.net;skypeassets.com;trouter.skype.com",
     "Known Service Endpoints": "*.skype.com:443;transport relays UDP 3478-3481",
     "STUN/TURN Indicators": "UDP 3478-3481 (Microsoft transport relay)", "Call Media Ports": "UDP 3478-3481;UDP 50000-60000",
     "Protocol Indicators": "TLS 443; media UDP SRTP", "Shares Infrastructure With": "Microsoft Teams",
     "Confidence / Reliability": "Medium",
     "Notes": "Skype consumer service was retired by Microsoft in May 2025; traffic now normally means Teams."},
    {"Application Name": "Google Meet / Duo", "Provider / Organization": "Google LLC",
     "Category": "Voice/Video calling", "Known ASN": "15169",
     "Known IP Prefixes": "74.125.250.0/24;142.250.82.0/24;2001:4860:4864:5::/64",
     "Known Domains": "meet.google.com;meetings.googleapis.com;duo.google.com;stun.l.google.com",
     "Known Service Endpoints": "Meet media 74.125.250.0/24 UDP 19302-19309;stun.l.google.com:19302",
     "STUN/TURN Indicators": "UDP 19302-19309 (Google STUN/TURN)", "Call Media Ports": "UDP 19302-19309;UDP 3478",
     "Protocol Indicators": "WebRTC: UDP SRTP, fallback TCP 443", "Shares Infrastructure With": "All Google services (Search, YouTube, Gmail, Android)",
     "Confidence / Reliability": "Medium",
     "Notes": "Google STUN port 19302 is also used by many other WebRTC apps."},
    {"Application Name": "Zoom", "Provider / Organization": "Zoom Communications Inc.",
     "Category": "Voice/Video meeting", "Known ASN": "30103",
     "Known IP Prefixes": "170.114.0.0/16;206.247.0.0/16;144.195.0.0/16;3.7.35.0/25",
     "Known Domains": "zoom.us;zoom.com;zoomgov.com",
     "Known Service Endpoints": "*.zoom.us:443;meeting connectors UDP/TCP 8801-8810",
     "STUN/TURN Indicators": "", "Call Media Ports": "UDP 8801-8810;TCP 8801-8802",
     "Protocol Indicators": "Media UDP 8801-8810; signalling TLS 443", "Shares Infrastructure With": "Partly AWS / Oracle",
     "Confidence / Reliability": "High", "Notes": "UDP 8801-8810 to Zoom ranges is a strong meeting-media indicator."},
    {"Application Name": "Microsoft Teams", "Provider / Organization": "Microsoft Corporation",
     "Category": "Voice/Video calling + meeting", "Known ASN": "8075",
     "Known IP Prefixes": "52.112.0.0/14;52.122.0.0/15;13.107.64.0/18;2603:1063::/38",
     "Known Domains": "teams.microsoft.com;teams.live.com;teams.cloud.microsoft;skype.com",
     "Known Service Endpoints": "Transport relays 52.112.0.0/14 UDP 3478-3481",
     "STUN/TURN Indicators": "UDP 3478-3481 (Teams transport relay)", "Call Media Ports": "UDP 3478-3481;UDP 50000-50059",
     "Protocol Indicators": "Media UDP SRTP 3478-3481; signalling TLS 443", "Shares Infrastructure With": "Skype;Microsoft 365",
     "Confidence / Reliability": "High", "Notes": "UDP 3478-3481 to 52.112.0.0/14 is Microsoft's documented Teams media."},
    {"Application Name": "FaceTime", "Provider / Organization": "Apple Inc.",
     "Category": "Voice/Video calling (iPhone only)", "Known ASN": "714;6185",
     "Known IP Prefixes": "17.0.0.0/8;2620:149::/32;2a01:b740::/32",
     "Known Domains": "facetime.apple.com;push.apple.com;ess.apple.com",
     "Known Service Endpoints": "APNs TCP 5223;FaceTime relays UDP 3478-3497",
     "STUN/TURN Indicators": "UDP 3478-3497", "Call Media Ports": "UDP 3478-3497;UDP 16384-16387;UDP 16393-16402",
     "Protocol Indicators": "Media UDP SRTP; APNs TCP 5223/443", "Shares Infrastructure With": "All Apple services (iCloud, iMessage)",
     "Confidence / Reliability": "Medium",
     "Notes": "Apple address space carries all Apple services - only the call ports point to FaceTime."},
    {"Application Name": "Viber", "Provider / Organization": "Rakuten Viber",
     "Category": "Messaging + Voice/Video calling", "Known ASN": "",
     "Known IP Prefixes": "",
     "Known Domains": "viber.com;cdn.viber.com;dl-media.viber.com",
     "Known Service Endpoints": "*.viber.com TCP 4244/5242/5243/9785",
     "STUN/TURN Indicators": "", "Call Media Ports": "UDP 5243;UDP 9785;UDP 7985;UDP 7987",
     "Protocol Indicators": "TCP 4244, 5242, 5243, 9785; calls UDP", "Shares Infrastructure With": "Cloud hosting",
     "Confidence / Reliability": "Low", "Notes": "Identify by domain or the Viber ports; IP ranges not reliable."},
    {"Application Name": "Discord", "Provider / Organization": "Discord Inc.",
     "Category": "Voice/Video chat", "Known ASN": "",
     "Known IP Prefixes": "",
     "Known Domains": "discord.com;discord.gg;discord.media;discordapp.com;discordapp.net",
     "Known Service Endpoints": "*.discord.media (voice servers)",
     "STUN/TURN Indicators": "", "Call Media Ports": "UDP 50000-65535",
     "Protocol Indicators": "Voice UDP (RTP) to *.discord.media; signalling TLS 443",
     "Shares Infrastructure With": "Cloudflare / Google Cloud", "Confidence / Reliability": "Low",
     "Notes": "Voice servers sit on shared cloud ranges - identify by domain (DNS data)."},
    {"Application Name": "IMO", "Provider / Organization": "PageBites Inc.",
     "Category": "Messaging + Voice/Video calling", "Known ASN": "",
     "Known IP Prefixes": "", "Known Domains": "imo.im;imoim.net;imo.app",
     "Known Service Endpoints": "*.imo.im", "STUN/TURN Indicators": "", "Call Media Ports": "",
     "Protocol Indicators": "TLS 443; calls UDP", "Shares Infrastructure With": "Cloud hosting",
     "Confidence / Reliability": "Low", "Notes": "Identify by domain (DNS data)."},
    {"Application Name": "WeChat", "Provider / Organization": "Tencent", "Category": "Messaging + calling",
     "Known ASN": "45090;132203", "Known IP Prefixes": "", "Known Domains": "wechat.com;weixin.qq.com;qq.com",
     "Known Service Endpoints": "*.weixin.qq.com", "STUN/TURN Indicators": "", "Call Media Ports": "",
     "Protocol Indicators": "TCP 443/8080; calls UDP", "Shares Infrastructure With": "All Tencent services",
     "Confidence / Reliability": "Low", "Notes": "Banned in India since 2020 - any match is notable."},
    {"Application Name": "Generic SIP / VoIP", "Provider / Organization": "Any SIP provider / softphone",
     "Category": "VoIP (SIP)", "Known ASN": "", "Known IP Prefixes": "", "Known Domains": "",
     "Known Service Endpoints": "SIP servers TCP/UDP 5060, TLS 5061",
     "STUN/TURN Indicators": "UDP 3478 / 19302 (STUN)", "Call Media Ports": "UDP 5060;TCP 5060;TCP 5061;UDP 3478",
     "Protocol Indicators": "SIP signalling + RTP media (UDP 10000-20000 typical)", "Shares Infrastructure With": "",
     "Confidence / Reliability": "Low",
     "Notes": "Port only - many VPN / gaming / app flows use the same ports. Needs other evidence."},
]
for e in BUILTIN:
    e.setdefault("Last Updated Date", TODAY)
    e.setdefault("Intelligence Source", SRC_PUB)
    e.setdefault("Valid Until", VALID)


def _split(v):
    return [x.strip() for x in str(v or "").split(";") if x.strip()]


def _ports(spec):
    """'UDP 3478-3481;TCP 5060' -> list of (proto or '', lo, hi)"""
    out = []
    for p in _split(spec):
        m = re.match(r"(?i)\s*(UDP|TCP)?\s*(\d+)(?:\s*-\s*(\d+))?", p)
        if m:
            lo = int(m.group(2))
            out.append(((m.group(1) or "").upper(), lo, int(m.group(3) or lo)))
    return out


class AppIntel:
    def __init__(self, log=None):
        self.source = "built-in list"
        rows = None
        try:
            if not os.path.exists(DB_FILE):
                with open(DB_FILE, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.DictWriter(f, fieldnames=FIELDS)
                    w.writeheader()
                    for e in BUILTIN:
                        w.writerow({k: e.get(k, "") for k in FIELDS})
            with open(DB_FILE, encoding="utf-8-sig", newline="") as f:
                rows = [r for r in csv.DictReader(f) if (r.get("Application Name") or "").strip()]
            self.source = os.path.basename(DB_FILE)
        except Exception as e:
            if log:
                log(f"  App intelligence file could not be used ({e}) - built-in list used")
        self.rows = rows if rows else [dict(e) for e in BUILTIN]
        self.apps = []
        for r in self.rows:
            nets = []
            for p in _split(r.get("Known IP Prefixes")):
                try:
                    nets.append(ipaddress.ip_network(p, strict=False))
                except ValueError:
                    pass
            shares = (r.get("Shares Infrastructure With") or "").strip()
            self.apps.append({"name": r.get("Application Name", "").strip(), "row": r, "nets": nets,
                              "provider": (r.get("Provider / Organization") or "").split("(")[0].strip(),
                              "general": shares.lower().startswith("all "),
                              "asn": {a.strip().upper().replace("AS", "") for a in _split(r.get("Known ASN"))},
                              "domains": [d.lower().lstrip("*.") for d in _split(r.get("Known Domains"))],
                              "ports": _ports(r.get("Call Media Ports")) + _ports(r.get("STUN/TURN Indicators")),
                              "rel": (r.get("Confidence / Reliability") or "Low").strip(),
                              "valid": (r.get("Valid Until") or "").strip()})
        self.cache = {}
        if log:
            log(f"  App intelligence: {len(self.apps)} applications ({self.source})")

    def expired(self):
        today = dt.date.today().isoformat()
        return [a["name"] for a in self.apps if a["valid"] and a["valid"] < today]

    def match(self, ip, port="", proto="", asn=None, domain=""):
        """-> list of (app name, basis list, reliability) sorted best first"""
        key = (ip, port, proto, asn, domain)
        if key in self.cache:
            return self.cache[key]
        res = []
        try:
            ipo = ipaddress.ip_address(str(ip).strip("[]")) if ip else None
        except ValueError:
            ipo = None
        try:
            pn = int(float(port)) if str(port).strip() else None
        except ValueError:
            pn = None
        pr = str(proto or "").upper()
        dom = str(domain or "").lower().strip(".")
        for a in self.apps:
            basis = []
            if ipo is not None and any(ipo in n for n in a["nets"] if n.version == ipo.version):
                basis.append("IP prefix")
            if asn and str(asn) in a["asn"]:
                basis.append(f"ASN AS{asn}")
            if dom and any(dom == d or dom.endswith("." + d) for d in a["domains"]):
                basis.append(f"Domain {dom}")
            infra = bool(basis)
            if pn is not None and any(lo <= pn <= hi and (not p or not pr or p == pr) for p, lo, hi in a["ports"]):
                # a port alone only counts for the generic SIP entry, or together with the app's own servers
                if infra or a["name"].startswith("Generic"):
                    basis.append(f"Call/STUN port {pn}")
            if basis:
                specific = any(x.startswith(("Domain", "Call/STUN")) for x in basis) or \
                    (a["name"].startswith("Google Meet") and "IP prefix" in basis)
                if not a["name"].startswith("Generic") and not specific and (a["general"] or basis == [f"ASN AS{asn}"]):
                    # only the company's general network: do not name a calling app
                    res.append((f"{a['provider']} network (general services - app not identifiable)", basis, "Low"))
                else:
                    res.append((a["name"], basis, a["rel"]))
        rank = {"High": 0, "Medium": 1, "Low": 2}
        res.sort(key=lambda x: (-sum(b.startswith("Domain") for b in x[1]) * 3 - len(x[1]), rank.get(x[2], 3)))
        self.cache[key] = res
        return res

    def is_call_port(self, app, port, proto=""):
        try:
            pn = int(float(port))
        except (TypeError, ValueError):
            return False
        pr = str(proto or "").upper()
        for a in self.apps:
            if a["name"] == app:
                return any(lo <= pn <= hi and (not p or not pr or p == pr) for p, lo, hi in a["ports"])
        return False

    def table(self):
        return [{k: r.get(k, "") for k in FIELDS} for r in self.rows]
