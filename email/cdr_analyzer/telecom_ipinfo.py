"""
IP address -> Server / TSP owner.

1. Built-in list (works offline): major app / cloud servers (Meta-WhatsApp, Google, Telegram, Apple, Microsoft,
   Amazon, Cloudflare, Akamai, Zoom ...) and the main mobile ranges of Indian TSPs (Airtel, Jio, Vi, BSNL, MTNL).
2. Optional full database (exact owner + ASN for every IP): put the free file
       ip2asn-combined.tsv.gz      (download: https://iptoasn.com  ->  "ip2asn-combined.tsv.gz")
   in the CDR_Analyzer folder (next to this file). When it is present it is used first.
"""
import bisect
import gzip
import ipaddress
import os
import re
import sys

HERE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
DB_NAMES = ["ip2asn-combined.tsv.gz", "ip2asn-combined.tsv", "ip2asn-v4.tsv.gz", "ip2asn-v6.tsv.gz",
            "ip2asn-v4.tsv", "ip2asn-v6.tsv"]

META, GOOGLE, TG, APPLE, MS = ("Meta (WhatsApp / Facebook / Instagram)", "Google (YouTube / Meet / Gmail / Cloud)",
                               "Telegram", "Apple (iCloud / FaceTime / iMessage)", "Microsoft (Teams / Skype / Azure)")
AMZ, CF, AKA, ZOOM = "Amazon AWS / CloudFront", "Cloudflare", "Akamai CDN", "Zoom"
AIRTEL, JIO, VI, BSNL, MTNL = ("Bharti Airtel (Indian TSP)", "Reliance Jio (Indian TSP)", "Vodafone Idea - Vi (Indian TSP)",
                               "BSNL (Indian TSP)", "MTNL (Indian TSP)")

BUILTIN = {
    META: ["31.13.24.0/21", "31.13.64.0/18", "57.144.0.0/14", "66.220.144.0/20", "69.63.176.0/20", "69.171.224.0/19",
           "74.119.76.0/22", "102.132.96.0/20", "103.4.96.0/22", "129.134.0.0/16", "157.240.0.0/16", "163.70.128.0/17",
           "173.252.64.0/18", "179.60.192.0/22", "185.60.216.0/22", "204.15.20.0/22", "2a03:2880::/32",
           "2620:0:1c00::/40"],
    GOOGLE: ["8.8.4.0/24", "8.8.8.0/24", "8.34.208.0/20", "8.35.192.0/20", "34.0.0.0/8", "35.184.0.0/13", "35.192.0.0/12",
             "35.208.0.0/12", "35.224.0.0/12", "35.240.0.0/13", "64.233.160.0/19", "66.102.0.0/20", "66.249.64.0/19",
             "72.14.192.0/18", "74.125.0.0/16", "108.177.0.0/17", "142.250.0.0/15", "172.217.0.0/16", "172.253.0.0/16",
             "173.194.0.0/16", "209.85.128.0/17", "216.58.192.0/19", "216.239.32.0/19", "2001:4860::/32",
             "2404:6800::/32", "2607:f8b0::/32", "2800:3f0::/32", "2a00:1450::/32", "2c0f:fb50::/32", "2600:1900::/28"],
    TG: ["91.105.192.0/23", "91.108.4.0/22", "91.108.8.0/21", "91.108.16.0/21", "91.108.56.0/22", "95.161.64.0/20",
         "149.154.160.0/20", "185.76.151.0/24", "2001:67c:4e8::/48", "2001:b28:f23c::/46"],
    APPLE: ["17.0.0.0/8", "2620:149::/32", "2a01:b740::/32"],
    MS: ["13.64.0.0/11", "13.104.0.0/14", "20.0.0.0/8", "40.64.0.0/10", "52.96.0.0/12", "52.112.0.0/14",
         "52.120.0.0/14", "104.40.0.0/13", "2603:1000::/24", "2620:1ec::/36"],
    AMZ: ["3.0.0.0/8", "13.32.0.0/15", "13.224.0.0/14", "18.128.0.0/9", "52.0.0.0/11", "54.0.0.0/8", "99.80.0.0/12",
          "2600:1f00::/24", "2406:da00::/24", "2600:9000::/28"],
    CF: ["1.1.1.0/24", "1.0.0.0/24", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "104.16.0.0/13",
         "104.24.0.0/14", "108.162.192.0/18", "131.0.72.0/22", "141.101.64.0/18", "162.158.0.0/15", "172.64.0.0/13",
         "173.245.48.0/20", "188.114.96.0/20", "190.93.240.0/20", "197.234.240.0/22", "198.41.128.0/17",
         "2606:4700::/32", "2400:cb00::/32", "2405:b500::/32", "2405:8100::/32", "2803:f800::/32", "2a06:98c0::/29"],
    AKA: ["2.16.0.0/13", "23.0.0.0/12", "23.32.0.0/11", "23.64.0.0/14", "23.192.0.0/11", "104.64.0.0/10",
          "184.24.0.0/13", "184.50.0.0/15", "184.84.0.0/14", "2600:1400::/24", "2a02:26f0::/29"],
    ZOOM: ["170.114.0.0/16", "3.7.35.0/25", "206.247.0.0/16", "144.195.0.0/16"],
    AIRTEL: ["106.192.0.0/11", "223.176.0.0/12", "223.224.0.0/12", "27.56.0.0/13", "122.160.0.0/13", "182.64.0.0/12",
             "125.16.0.0/13", "116.119.0.0/16", "2401:4900::/32", "2404:a800::/32"],
    JIO: ["49.32.0.0/11", "157.32.0.0/12", "152.56.0.0/14", "136.232.0.0/16", "2405:200::/29", "2409:4000::/22"],
    VI: ["42.104.0.0/13", "1.38.0.0/15", "49.14.0.0/15", "2402:3a80::/32", "2402:8100::/32"],
    BSNL: ["117.192.0.0/10", "59.88.0.0/13", "59.96.0.0/14", "61.0.0.0/16", "2001:4490::/32"],
    MTNL: ["59.176.0.0/13", "117.96.0.0/14"],
}
SPECIAL = [("10.0.0.0/8", "Private IP (inside operator / Wi-Fi network)"),
           ("172.16.0.0/12", "Private IP (inside operator / Wi-Fi network)"),
           ("192.168.0.0/16", "Private IP (inside operator / Wi-Fi network)"),
           ("100.64.0.0/10", "Carrier-grade NAT (operator internal)"),
           ("127.0.0.0/8", "Loopback"), ("169.254.0.0/16", "Link-local"),
           ("fc00::/7", "Private IPv6 (unique local)"), ("fe80::/10", "Link-local IPv6")]


def _ranges(items):
    v4, v6 = [], []
    for net, name in items:
        n = ipaddress.ip_network(net, strict=False)
        (v4 if n.version == 4 else v6).append((int(n.network_address), int(n.broadcast_address), n.prefixlen, name))
    return v4, v6


_BUILT = _ranges([(n, k) for k, nets in BUILTIN.items() for n in nets] + SPECIAL)


class IPInfo:
    def __init__(self, log=print):
        self.cache = {}
        self.db = {4: None, 6: None}
        self.db_file = ""
        for nm in DB_NAMES:
            p = os.path.join(HERE, nm)
            if os.path.exists(p):
                try:
                    self._load(p)
                    self.db_file = (self.db_file + ", " if self.db_file else "") + nm
                except Exception as e:
                    if log:
                        log(f"  IP database {nm} could not be read: {e}")
            if self.db[4] and self.db[6]:
                break
        if log:
            log(f"  IP owner lookup: {'full database ' + self.db_file if self.db_file else 'built-in list'}")

    def _load(self, path):
        op = gzip.open if path.endswith(".gz") else open
        rows = {4: [], 6: []}
        with op(path, "rt", encoding="utf-8", errors="replace") as f:
            for line in f:
                p = line.rstrip("\n").split("\t")
                if len(p) < 5 or p[2] == "0":
                    continue
                try:
                    a, b = ipaddress.ip_address(p[0]), ipaddress.ip_address(p[1])
                except ValueError:
                    continue
                rows[a.version].append((int(a), int(b), p[2], p[3], p[4]))
        for v in (4, 6):
            if rows[v] and not self.db[v]:
                rows[v].sort()
                self.db[v] = ([r[0] for r in rows[v]], rows[v])

    @staticmethod
    def clean(ip):
        s = str(ip).strip()
        m = re.match(r"^\[([0-9a-fA-F:.]+)\](:\d+)?$", s)
        if m:
            return m.group(1)
        if s.count(":") == 1 and "." in s:          # 1.2.3.4:443
            return s.split(":")[0]
        return s

    def lookup(self, ip):
        """-> 'Owner name [ASxxxx, CC]' or '' """
        s = self.clean(ip)
        if s in self.cache:
            return self.cache[s]
        res = ""
        try:
            a = ipaddress.ip_address(s)
        except ValueError:
            self.cache[s] = ""
            return ""
        n = int(a)
        sp = [x for x in (_BUILT[0] if a.version == 4 else _BUILT[1]) if x[0] <= n <= x[1]]
        special = [x for x in sp if x[3].startswith(("Private", "Carrier", "Loopback", "Link"))]
        if special:
            res = special[0][3]
        else:
            db = self.db[a.version]
            if db:
                i = bisect.bisect_right(db[0], n) - 1
                if i >= 0 and db[1][i][0] <= n <= db[1][i][1]:
                    _, _, asn, cc, desc = db[1][i]
                    res = f"{_pretty(desc)} [AS{asn}, {cc}]"
            if not res and sp:
                res = max(sp, key=lambda x: x[2])[3]
            if a.version == 6 and ":face:b00c" in s.lower() and not res.startswith(META):
                res = f"{META} - cache server inside {res or 'ISP network'}"
            if not res and s:
                res = "Unknown (not in built-in list)" if not self.db[a.version] else "Unknown"
        self.cache[s] = res
        return res

    def asn(self, ip):
        """AS number (str) from the full ip2asn database, or None"""
        s = self.clean(ip)
        try:
            a = ipaddress.ip_address(s)
        except ValueError:
            return None
        db = self.db[a.version]
        if not db:
            return None
        n = int(a)
        i = bisect.bisect_right(db[0], n) - 1
        if i >= 0 and db[1][i][0] <= n <= db[1][i][1]:
            return str(db[1][i][2])
        return None

    def owners(self, value):
        """value may hold one IP or a comma separated list of IPs (with or without port)"""
        if value is None:
            return ""
        parts = [p for p in re.split(r"[,;\s]+", str(value)) if p]
        out = []
        for p in parts:
            o = self.lookup(p)
            if o and o not in out:
                out.append(o)
        return ", ".join(out)


_KNOWN = [("FACEBOOK", META), ("META", META), ("WHATSAPP", META), ("GOOGLE", GOOGLE), ("TELEGRAM", TG),
          ("APPLE", APPLE), ("MICROSOFT", MS), ("AMAZON", AMZ), ("CLOUDFLARE", CF), ("AKAMAI", AKA), ("ZOOM", ZOOM),
          ("BHARTI", AIRTEL), ("AIRTEL", AIRTEL), ("RELIANCE JIO", JIO), ("JIO", JIO), ("VODAFONE", VI), ("IDEA", VI),
          ("BHARAT SANCHAR", BSNL), ("BSNL", BSNL), ("MAHANAGAR", MTNL), ("MTNL", MTNL)]


def _pretty(desc):
    u = desc.upper()
    for k, v in _KNOWN:
        if k in u:
            return f"{v} - {desc}"
    return desc


IP_COL_RE = re.compile(r"(^|[^A-Za-z])IPs?([^A-Za-z]|$)")


def add_owner_columns(df, info):
    """inserts '<col> - Server / TSP' right after every IP column of a report"""
    if df is None or not len(df):
        return df
    cols = [c for c in df.columns if isinstance(c, str) and IP_COL_RE.search(c) and "Owner" not in c
            and "Server / TSP" not in c and "Count" not in c and "Unique" not in c]
    df = df.copy() if cols else df
    for c in cols:
        s = df[c]
        if s.dtype.kind in "iufb":
            continue
        sample = s.dropna().astype(str)
        sample = sample[sample != ""].head(50)
        if not len(sample) or not any(info.lookup(x.split(",")[0]) or _is_ip(x.split(",")[0]) for x in sample):
            continue
        uniq = {v: info.owners(v) for v in s.dropna().unique()}
        if f"{c} - Server / TSP" in df.columns:
            continue
        pos = list(df.columns).index(c) + 1
        df.insert(pos, f"{c} - Server / TSP", s.map(uniq).fillna(""))
    return df


def _is_ip(x):
    try:
        ipaddress.ip_address(IPInfo.clean(x))
        return True
    except ValueError:
        return False
