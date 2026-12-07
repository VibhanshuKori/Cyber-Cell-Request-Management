# -*- coding: utf-8 -*-
"""telecom_parser - reads operator CDR / IPDR / IMEI / Tower-dump files and converts them to one
standard table. Original files are only READ, never modified."""
import os
import re
import io
import csv
import gzip
import zipfile
from collections import Counter, defaultdict

import pandas as pd

try:
    pd.set_option("future.infer_string", False)
except Exception:
    pass
csv.field_size_limit(2 ** 31 - 1)


# ======================================================================================
# Column recognition (header names used by different operators)
# ======================================================================================
def norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


ALIASES = {
    "a_party": ["targetno", "targetapartynumber", "targetnumber", "target", "aparty", "apartyno",
                "apartynumber", "msisdn", "msisdnuserid", "targetmsisdn", "mobileno", "mobilenumber",
                "landlinemsisdnmdnleasedcircuitidforinternetaccess", "msisdnmdn", "subscribermsisdn"],
    "calling": ["callingpartytelephonenumber", "callingparty", "callingnumber", "callingno",
                "callingpartynumber", "originatingnumber", "anumber"],
    "called": ["calledpartytelephonenumber", "calledparty", "callednumber", "calledno",
               "calledpartynumber", "terminatingnumber", "bnumber"],
    "b_party": ["bpartyno", "bpartynumber", "bparty", "otherpartynumber", "otherparty", "bpartymsisdn",
                "otherpartyno", "bpartymobileno"],
    "call_type": ["calltype", "typeofcall", "calltypeinout", "calldirection", "direction", "eventtype",
                  "recordtype", "callcategory"],
    "service": ["servicetype", "service", "typeofservice", "teleservice", "servicetypevoicesms"],
    "date": ["date", "calldate", "eventdate", "startdate", "sessiondate", "dateofcall"],
    "time": ["time", "calltime", "callinitiationtime", "callinitiationtimecit", "starttime", "eventtime",
             "callstarttime", "timeofcall"],
    "datetime": ["eventstarttime", "calldatetime", "startdatetime", "eventstartdatetime", "starttimestamp",
                 "datetime", "callstartdatetime"],
    "session_start": ["sessionstarttime", "sessionstartdatetime"],
    "charging_id": ["chargingid", "chargingidentifier"],
    "end_datetime": ["sessionendtime", "enddatetime", "eventendtime", "callenddatetime", "sessionenddatetime", "sessionenddate", "eventenddatetime"],
    "duration": ["durs", "duration", "callduration", "durationsec", "durationinsec", "dursec",
                 "calldurationsec", "durationseconds", "calldurationinsec", "callduractionsec", "sessionduration", "sessiondurationseconds", "durationinseconds", "sessiondurationsec"],
    "first_cell": ["firstcgi", "firstcellglobalid", "firstcellid", "firstcgiid", "firstcell", "cgi",
                   "cellid", "startcellid", "cellglobalid", "firstcellidcgi", "firstcgicellid", "firstcellidnamelocation", "cgild", "cgiid", "ecgi", "firstcellglobalidentity"],
    "last_cell": ["lastcgi", "lastcellglobalid", "lastcellid", "lastcell", "endcellid", "lastcgicellid"],
    "first_addr": ["firstbtslocation", "firstcelldesc", "firstcelladdress", "firstcellsiteaddress",
                   "firstbtsaddress", "firstcelllocation", "firstcellidaddress", "btslocation", "celladdress",
                   "firstcellidlocation", "cellsiteaddress", "firstcgiaddress"],
    "last_addr": ["lastbtslocation", "lastcelldesc", "lastcelladdress", "lastcellsiteaddress",
                  "lastbtsaddress", "lastcelllocation", "lastcellidaddress", "lastcgiaddress"],
    "first_latlong": ["firstcgilatlong", "firstlatlong", "latlong", "firstcelllatlong"],
    "last_latlong": ["lastcgilatlong", "lastlatlong", "lastcelllatlong"],
    "lat": ["cgilatitude", "firstlat", "latitude", "lat", "firstlatitude", "celllatitude"],
    "lon": ["cgilongitude", "firstlong", "firstlon", "longitude", "long", "lon", "firstlongitude",
            "celllongitude"],
    "imei": ["imei", "imeino", "imeinumber", "handsetimei",
             "sourcemacidaddressotherdeviceidentificationnumber", "imeiimeisv", "deviceimei"],
    "imsi": ["imsi", "imsino", "imsinumber"],
    "roaming": ["roamnw", "roamingcircle", "roamingnetworkcircle", "roamingcirclename", "roaming",
                "roamingnw", "roamingnetwork"],
    "lrn": ["lrnno", "lrnbpartyno", "lrnbpartynumber", "lrncalledno", "lrn", "lrnnumber"],
    "lrn_tsp": ["lrntsplsa", "translationoflrn", "lrndescription", "lrnlsa", "lrnoperator", "lrntsp"],
    "toc": ["toc", "typeofconnec", "typeofconnection", "prepost", "connectiontype"],
    "smsc": ["smscno", "smscentrenumber", "smscenternumber", "smsc"],
    "call_fwd": ["callfowno", "callforwardingnumber", "callforwarding"],
    # IPDR
    "pub_ip": ["sourcepublicipv4", "sourcepublicipv6", "sourcepublicip", "translatedipaddress", "publicip",
               "natip", "publicipaddress", "sourcepublicipaddress"],
    "pub_port": ["sourcepublicport", "translatedport", "publicport", "natport"],
    "src_ip": ["sourceprivateipv4", "sourceipaddress", "privateip", "sourceip", "sourceprivateip",
               "sourceprivateipv6"],
    "src_port": ["sourceport", "sourcehandsetport", "privateport", "sourceprivateport", "privatesourceport", "handsetport"],
    "dst_ip": ["destinationip4", "destinationip6", "destinationipaddress", "destinationip", "dstip",
               "destinationipv4", "destinationipv6"],
    "dst_port": ["destinationport", "dstport"],
    "up_vol": ["uplinkvol", "uplinkvolume", "uplink", "datavolumeuplink", "uplinkdatavolume", "datauplinkvolume", "datavolumeup", "uplinkvolumebytes", "uplinkbytes", "uploadbytes", "upbytes"],
    "down_vol": ["downlinkvol", "downlinkvolume", "downlink", "datavolumedownlink", "downlinkdatavolume", "datadownlinkvolume", "datavolumedown", "downlinkvolumebytes", "downlinkbytes", "downloadbytes", "downbytes"],
    "apn": ["accesspointname", "apn"],
    # extra IPDR fields (Jio / Airtel / Vi DoT formats)
    "ip_addr": ["ipaddress", "allocatedip", "allocatedipaddress", "ueip", "ueipaddress", "pdpaddress", "ipaddressallocated"],
    "gateway_ip": ["pgwipaddress", "pgwip", "pacogwip", "ggsnid", "ggsnip", "ggsnipaddress", "sgsnip", "gatewayip",
                   "ggsnaddress", "pgwaddress"],
    "pdp_ipv4": ["pdpaddressipv4", "pdpipv4", "ipv4pdpaddress"],
    "pdp_ipv6": ["pdpaddressipv6", "pdpipv6", "ipv6pdpaddress", "ipv6prefix"],
    "pdp_type": ["pdptype", "pdntype", "bearertype"],
    "ip_type": ["iptype", "staticdynamicipaddressallocation", "ipallocationtype", "staticdynamic", "allocationtype"],
    "esim": ["esim", "esimflag", "isesim"],
    "sim_type": ["simtype"],
    "hotspot": ["tetheringhotspotindicator", "hotspotindicator", "tethering", "hotspot", "tetheringindicator"],
    "mac_id": ["macid", "macaddress", "sourcemacid", "sourcemacaddress"],
    "roam_ind": ["roamingcircleindicator", "roamingindicator", "roamingstatus", "homeroam", "roamingflag"],
    "home_circle": ["homecircle", "homecirclename", "homenetwork"],
    "icr_operator": ["icroperatorname", "icroperator"],
    "user_id": ["useridforinternetaccessbasedonauthentication", "userid", "dsluserid", "useridforinternetaccess"],
    "sub_name": ["nameofpersonorganization", "subscribername", "customername", "nameofsubscriber", "nameofperson"],
    "sub_addr": ["address", "subscriberaddress", "customeraddress", "addressofsubscriber"],
    "contact": ["contactno", "contactnumber", "alternatecontactno", "alternatecontactnumber"],
    "email": ["emailaddress", "email", "emailid"],
    "sr_no": ["srno", "slno", "serialno", "sno"],
    "user_type": ["usertype", "subscribertype", "customertype"],
    "protocol": ["protocol", "ipprotocol", "protocoltype", "transportprotocol", "l4protocol", "protocolid",
                 "protocolname"],
    "total_vol": ["totalvolume", "totalbytes", "totalvol", "totaldatavolume", "datavolume", "totaldata",
                  "volumetotal"],
    # optional intelligence inputs
    "domain": ["domain", "domainname", "queryname", "dnsquery", "qname", "fqdn", "hostname", "sni",
               "requesteddomain", "url"],
    "resolved_ip": ["resolvedip", "answerip", "resolvedaddress", "responseip", "dnsanswer", "answer"],
    "port_start": ["startport", "portstart", "portrangestart", "publicportstart", "fromport", "natportstart",
                   "translatedportstart"],
    "port_end": ["endport", "portend", "portrangeend", "publicportend", "toport", "natportend",
                 "translatedportend"],
    "vowifi_ip": ["vowififirstueip", "vowifiueip", "firstueip"],
    "vowifi_port": ["port1"],
    "rat": ["2g4g5g", "rat", "rattype", "networktype"],
}
PREFIX = [  # long headers (e.g. Jio IPDR)
    ("iststarttimeofpublicip", "time"),
    ("istendtimeofpublicip", "end_time"),
    ("startdateofpublicip", "date"),
    ("enddateofpublicip", "end_date"),
    ("translatedip", "pub_ip"),
    ("dateofdestinationipaddresssession", "dest_date"),       # Jio DoT: actual destination transaction date
    ("isttimeofdestinationiptransaction", "dest_time"),        # Jio DoT: actual destination transaction time
]
LOOKUP = {}
for _k, _vals in ALIASES.items():
    for _v in _vals:
        LOOKUP.setdefault(_v, _k)

# ---- manual column mapping (custom_column_mapping.csv next to the program) ----
import sys as _sys
APP_DIR = os.path.dirname(_sys.executable) if getattr(_sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
CUSTOM_MAP_FILE = os.path.join(APP_DIR, "custom_column_mapping.csv")
CUSTOM_MAP = {}


def load_custom_mapping():
    """custom_column_mapping.csv: 'Original Column Name,Standard Field' (Standard Field = a key of ALIASES).
    Rows here override the automatic recognition. A template is created on first use."""
    CUSTOM_MAP.clear()
    try:
        if not os.path.exists(CUSTOM_MAP_FILE):
            with open(CUSTOM_MAP_FILE, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["Original Column Name", "Standard Field", "Note"])
                w.writerow(["", "", "Add one row per column that was not recognised. Standard Field must be one of: "
                            + " ".join(sorted(ALIASES))])
        with open(CUSTOM_MAP_FILE, encoding="utf-8-sig", newline="") as f:
            for r in csv.reader(f):
                if len(r) >= 2 and r[0].strip() and r[1].strip() in ALIASES and r[0].strip() != "Original Column Name":
                    CUSTOM_MAP[norm(r[0])] = r[1].strip()
    except Exception:
        pass
    return CUSTOM_MAP


load_custom_mapping()
MAPLOG = {}          # source name -> mapping details (for the Column Mapping / Data Quality reports)
TZ_NOTES = {}        # source name -> timezone note


def map_header(h):
    n = norm(h)
    if not n:
        return None
    if n in CUSTOM_MAP:
        return CUSTOM_MAP[n]
    if n in LOOKUP:
        return LOOKUP[n]
    for p, k in PREFIX:
        if n.startswith(p):
            return k
    return None


EMPTY = {"", "-", "--", "---", "nan", "none", "null", "na", "n/a", "nat"}


def clean(v):
    if v is None:
        return ""
    s = str(v).strip().strip("'\"`=").strip()
    if s.lower() in EMPTY:
        return ""
    if s.endswith(".0") and s[:-2].isdigit():
        s = s[:-2]
    return s


def norm_num(s):
    """Mobile number -> 10 digits (91 / 0 removed). Alphanumeric senders (AD-HDFCBK) kept as is."""
    s = clean(s)
    if not s:
        return ""
    d = re.sub(r"\D", "", s)
    if not d or re.search(r"[A-Za-z]", s):
        return s.upper()
    if len(d) == 12 and d.startswith("91"):
        return d[2:]
    if len(d) == 11 and d.startswith("0"):
        return d[1:]
    if len(d) == 13 and d.startswith("091"):
        return d[3:]
    return d


# ======================================================================================
# Reading files
# ======================================================================================
TEXT_EXT = (".csv", ".txt", ".dat", ".tsv")
EXCEL_EXT = (".xlsx", ".xls", ".xlsm", ".xlsb")
SUPPORTED = TEXT_EXT + EXCEL_EXT + (".gz", ".zip")


def decode(b):
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            t = b.decode(enc)
            if enc == "utf-16" and "\x00" in t[:200]:
                continue
            return t
        except Exception:
            continue
    return b.decode("latin-1", errors="replace")


def rows_from_text(text):
    lines = text.splitlines()
    head = lines[:120]
    best, bestc = ",", -1
    for d in [",", "|", "\t", ";", "~"]:
        c = max((l.count(d) for l in head), default=0)
        if c > bestc:
            best, bestc = d, c
    return list(csv.reader(lines, delimiter=best))


def find_header(rows):
    best_i, best_s = -1, 0
    for i, r in enumerate(rows[:150]):
        s = sum(1 for c in r if map_header(c))
        if s > best_s:
            best_i, best_s = i, s
    return best_i if best_s >= 3 else -1


def table_from_rows(rows, source):
    hi = find_header(rows)
    if hi < 0:
        return None
    header = rows[hi]
    keys = [map_header(h) for h in header]
    ncol = len(header)
    data = []
    rownos = []
    skip = Counter()
    for ri in range(hi + 1, len(rows)):
        r = rows[ri]
        if not r or not any(str(c).strip() for c in r):
            skip["Blank line"] += 1
            continue
        if len(r) < max(3, ncol // 2):
            skip["Short line / footer text (fewer columns than the header)"] += 1
            continue
        if all(set(str(c).strip()) <= set("-=_ ") for c in r):
            skip["Separator line (----)"] += 1
            continue
        if map_header(r[0]) and sum(1 for c in r if map_header(c)) >= 3:   # repeated header
            skip["Repeated header line"] += 1
            continue
        data.append(r[:ncol] + [""] * (ncol - len(r)))
        rownos.append(ri + 1)          # 1-based line / row number in the original file
    MAPLOG[source] = {"header_row": hi + 1, "lines": len(rows), "preamble": hi, "data_rows": len(data),
                      "skipped": dict(skip),
                      "columns": [(str(h), k or "", "Manual (custom_column_mapping.csv)" if norm(h) in CUSTOM_MAP
                                   else ("Automatic" if k else "Not recognised")) for h, k in zip(header, keys)]}
    if not data:
        return pd.DataFrame()
    cols = defaultdict(list)
    for j, k in enumerate(keys):
        if k:
            cols[k].append(j)
    out = {}
    for k, idxs in cols.items():
        vals = []
        for r in data:
            v = ""
            for j in idxs:
                v = clean(r[j]) if j < len(r) else ""
                if v:
                    break
            vals.append(v)
        out[k] = vals
    df = pd.DataFrame(out)
    df["_source"] = source
    df["_row"] = rownos
    return df


def read_any(path):
    """One file -> list of (source name, parsed DataFrame, original rows)."""
    name = os.path.basename(path)
    if name.lower().endswith(".zip"):
        tables = []
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                inner = info.filename.lower()
                if not inner.endswith(SUPPORTED) or inner.endswith(".zip"):
                    continue
                try:
                    b = z.read(info)
                except RuntimeError:
                    raise RuntimeError("ZIP is password protected - please extract it first")
                tables += read_bytes(b, os.path.basename(info.filename))
        return tables
    with open(path, "rb") as f:
        b = f.read()
    return read_bytes(b, name)


def read_bytes(b, name):
    low = name.lower()
    if low.endswith(".gz"):
        b = gzip.decompress(b)
        name = name[:-3]
        low = name.lower()
    if low.endswith(EXCEL_EXT):
        out = []
        try:
            eng = "pyxlsb" if low.endswith(".xlsb") else None
            sheets = pd.read_excel(io.BytesIO(b), header=None, dtype=str, sheet_name=None, engine=eng)
        except ImportError:
            raise RuntimeError("Reading .xlsb needs: pip install pyxlsb" if low.endswith(".xlsb")
                               else "Reading .xls needs: pip install xlrd")
        for sn, sdf in sheets.items():
            rows = sdf.fillna("").astype(str).values.tolist()
            src = f"{name} [{sn}]" if len(sheets) > 1 else name
            t = table_from_rows(rows, src)
            if t is not None and len(t):
                out.append((src, t, rows))
        return out
    rows = rows_from_text(decode(b))
    t = table_from_rows(rows, name)
    return [(name, t, rows)] if t is not None else []


# ======================================================================================
# Standardising the data
# ======================================================================================
FAST_FORMATS = ["%d/%m/%Y %H:%M:%S", "%d-%m-%Y %H:%M:%S", "%d-%b-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S",
                "%d/%m/%Y %H:%M", "%d-%m-%Y %H:%M", "%d/%m/%y %H:%M:%S", "%d-%b-%y %H:%M:%S",
                "%Y%m%d %H%M%S", "%Y%m%d %H:%M:%S", "%d.%m.%Y %H:%M:%S", "%d-%m-%Y %I:%M:%S %p",
                "%d/%m/%Y %I:%M:%S %p"]


TZ_RE = r"(?:Z|[+-]\d{2}:?\d{2}|\s?(?:UTC|GMT)(?:[+-]\d{1,2}(?::?\d{2})?)?)$"
LOCAL_TZ = "Asia/Kolkata"


def to_dt(series):
    s0 = series.fillna("").astype(str).str.strip()
    ne0 = s0[s0 != ""]
    if len(ne0) and ne0.head(200).str.contains(TZ_RE, regex=True).mean() >= 0.5:
        # times carry a timezone (e.g. 2026-11-15T04:58:43Z, +00:00, UTC) -> convert to Indian time (IST)
        t = s0.str.replace(r"\s?(UTC|GMT)$", "Z", regex=True).str.replace(r"\s?(UTC|GMT)", "", regex=True)
        try:
            r = pd.to_datetime(t, utc=True, errors="coerce", format="mixed")
        except (TypeError, ValueError):
            r = pd.to_datetime(t, utc=True, errors="coerce")
        if r.notna().mean() >= 0.5:
            TZ_NOTES["_last"] = "Times had a timezone - converted to IST (UTC+05:30)"
            return r.dt.tz_convert(LOCAL_TZ).dt.tz_localize(None)
    s = s0
    s = s.str.replace(r"\.\d+$", "", regex=True).str.replace(r"\s+", " ", regex=True)
    ne = s[s != ""]
    if len(ne):
        smp = ne.head(200)
        for f in FAST_FORMATS:
            ok = pd.to_datetime(smp, format=f, errors="coerce").notna().mean()
            if ok >= 0.95:
                r = pd.to_datetime(s, format=f, errors="coerce")
                bad = r.isna() & (s != "")
                if bad.any():
                    r.loc[bad] = to_dt_slow(s[bad])
                return r
    return to_dt_slow(s)


def to_dt_slow(s):
    try:
        r = pd.to_datetime(s, dayfirst=True, errors="coerce", format="mixed")
    except (TypeError, ValueError):
        r = pd.to_datetime(s, dayfirst=True, errors="coerce")
    iso = s.str.match(r"^\d{4}-\d{2}-\d{2}").fillna(False).astype(bool)
    if iso.any():
        try:
            r2 = pd.to_datetime(s[iso], errors="coerce", format="mixed")
        except (TypeError, ValueError):
            r2 = pd.to_datetime(s[iso], errors="coerce")
        r.loc[iso] = r2
    return r


OUT_RE = re.compile(r"(OUT|\bMO\b|MOC|SMO|ORIG|_MO|MO_|\bO\b)")
IN_RE = re.compile(r"(IN|\bMT\b|MTC|SMT|TERM|_MT|MT_|\bI\b)")


def direction(ct):
    t = str(ct).upper()
    if not t:
        return ""
    if OUT_RE.search(t):
        return "OUT"
    if IN_RE.search(t):
        return "IN"
    return ""


def standardize(df, fname):
    df = df.copy()
    for c in list(df.columns):
        if c not in ("_source", "_row"):
            df[c] = df[c].fillna("").astype(str)
    n = len(df)
    E = pd.Series([""] * n, index=df.index, dtype=object)
    g = lambda k: df[k] if k in df.columns else E

    is_ipdr = any(k in df.columns for k in ("pub_ip", "dst_ip", "up_vol", "down_vol")) or \
        ("ip_addr" in df.columns and "b_party" not in df.columns and "call_type" not in df.columns)
    out = pd.DataFrame(index=df.index)

    # ---- time ----
    if "datetime" in df.columns and (df["datetime"] != "").any():
        dtm = to_dt(df["datetime"])
    elif "session_start" in df.columns:
        dtm = to_dt(df["session_start"])
    else:
        dtm = to_dt(g("date") + " " + g("time"))
    out["DateTime"] = dtm
    if "end_datetime" in df.columns:
        out["End DateTime"] = to_dt(df["end_datetime"])
    elif "end_date" in df.columns or "end_time" in df.columns:
        out["End DateTime"] = to_dt(g("end_date") + " " + g("end_time"))

    # ---- target and other party ----
    a = g("a_party").map(norm_num)
    if not (a != "").any() and "user_id" in df.columns:
        a = g("user_id").str.strip()                 # DSL / broadband IPDR: no mobile number - the DSL user id is the target
    if "calling" in df.columns and "called" in df.columns and "b_party" not in df.columns:
        cg, cd = df["calling"].map(norm_num), df["called"].map(norm_num)
        mode = Counter([x for x in list(cg) + list(cd) if x.isdigit() and len(x) >= 10]).most_common(1)
        tgt = mode[0][0] if mode else ""
        a = pd.Series([tgt] * n, index=df.index, dtype=object)
        b = pd.Series([y if x == tgt else x for x, y in zip(cg, cd)], index=df.index, dtype=object)
        dir_guess = pd.Series(["OUT" if x == tgt else "IN" for x in cg], index=df.index, dtype=object)
    else:
        b = g("b_party").map(norm_num)
        dir_guess = E
    out["Target"] = a
    if not is_ipdr:
        out["B Party"] = b
        ct = g("call_type")
        out["Call Type"] = ct
        d = ct.map(direction)
        d = d.where(d != "", dir_guess)
        out["Direction"] = d
        svc = g("service")
        sms = (svc.str.upper().str.contains("SMS") | ct.str.upper().str.contains("SMS") |
               ct.str.upper().isin(["SMT", "SMO"]) | ct.str.upper().str.match(r"^(P2P|A2P)"))   # Jio P2POUT = SMS out
        out["Kind"] = sms.map({True: "SMS", False: "CALL"})
        dur = pd.to_numeric(g("duration").str.replace(r"[^\d.]", "", regex=True), errors="coerce")
        out["Duration (sec)"] = dur.fillna(0).astype(int)
        out.loc[(out["Kind"] == "CALL") & out["Call Type"].str.upper().str.contains("DATA|GPRS"), "Kind"] = "DATA"
        ctu, svu = ct.str.upper(), svc.str.upper()
        video = (ctu.str.match(r"^V_|^VT|^VIDEO") | ctu.str.contains("VIDEO|_VT\\b|VILTE") | svu.str.contains("VIDEO|VILTE|\\bVT\\b"))
        out["Media"] = "Voice"
        out.loc[video, "Media"] = "Video"
        out.loc[out["Kind"] == "SMS", "Media"] = "SMS"
        out.loc[out["Kind"] == "DATA", "Media"] = "Data"
        out["Service Type"] = svc

    # ---- location ----
    out["Cell ID"] = g("first_cell").str.replace("'", "").str.upper()
    out["Last Cell ID"] = g("last_cell").str.replace("'", "").str.upper()
    ll = g("first_latlong")
    lat, lon = g("lat"), g("lon")
    out["Lat/Long"] = ll.where(ll != "", (lat + "/" + lon).where((lat != "") & (lon != ""), ""))
    out["Address"] = g("first_addr")
    out["IMEI"] = g("imei").str.replace(r"\D", "", regex=True)
    out["IMSI"] = g("imsi").str.replace(r"\D", "", regex=True)
    out["Roaming"] = g("roaming")
    for k, col in (("sub_name", "Subscriber Name"), ("sub_addr", "Subscriber Address"), ("contact", "Contact No"),
                   ("email", "Email")):
        if k in df.columns and (df[k] != "").any():
            out[col] = g(k)
    if not is_ipdr:
        out["LRN"] = g("lrn")
        out["LRN Operator"] = g("lrn_tsp")
        out["Call Fwd"] = g("call_fwd")
        out["Connection"] = g("toc")
    if is_ipdr:
        pub = g("pub_ip")
        src = g("src_ip")
        private = src.str.match(r"^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.|f[cd]|fe80)",
                                case=False).fillna(False).astype(bool)
        ipa = g("ip_addr")
        out["Public IP"] = pub.where(pub != "", src.where(~private & (src != ""), ipa.where(ipa != "", "")))
        out["Public Port"] = g("pub_port")
        out["Source Port"] = g("src_port")
        out["Private IP"] = src
        out["Dest IP"] = g("dst_ip")
        out["Dest Port"] = g("dst_port")
        out["Uplink"] = pd.to_numeric(g("up_vol"), errors="coerce").fillna(0)
        out["Downlink"] = pd.to_numeric(g("down_vol"), errors="coerce").fillna(0)
        out["Session Start"] = to_dt(g("session_start")) if "session_start" in df.columns else out["DateTime"]
        out["Charging ID"] = g("charging_id")
        out["APN"] = g("apn")
        out["RAT"] = g("rat")
        out["Protocol"] = g("protocol").str.upper().replace({"6": "TCP", "17": "UDP", "1": "ICMP", "58": "ICMPV6",
                                                             "50": "ESP", "47": "GRE"})
        tot = pd.to_numeric(g("total_vol"), errors="coerce")
        out["Total Bytes"] = tot.where(tot.notna(), out["Uplink"] + out["Downlink"])
        dur = pd.to_numeric(g("duration").str.replace(r"[^\d.]", "", regex=True), errors="coerce")
        if "End DateTime" in out:
            span = (out["End DateTime"] - out["Session Start"]).dt.total_seconds()
            dur = dur.where(dur.notna(), span)
        out["Session Duration (sec)"] = dur
        # no end time in the file (e.g. Vi GPRS report): start + duration
        if "End DateTime" not in out or out["End DateTime"].isna().all():
            out["End DateTime"] = out["DateTime"] + pd.to_timedelta(dur.fillna(0), unit="s")
        # Jio DoT: exact destination transaction date / time (allocation windows are 30 min)
        if "dest_time" in df.columns and (df["dest_time"] != "").any():
            tt = to_dt(g("dest_date").where(g("dest_date") != "", g("date")) + " " + g("dest_time"))
            out["Transaction Time"] = tt
            out["DateTime"] = tt.where(tt.notna(), out["DateTime"])
        extra = [("ip_addr", "Allocated IP"), ("gateway_ip", "Gateway IP (PGW/GGSN)"), ("pdp_ipv4", "PDP IPv4"),
                 ("pdp_ipv6", "PDP IPv6"), ("pdp_type", "PDP Type"), ("ip_type", "IP Allocation Type"),
                 ("esim", "eSIM"), ("sim_type", "SIM Type"), ("hotspot", "Hotspot / Tethering"), ("mac_id", "MAC ID"),
                 ("roam_ind", "Roaming Indicator"), ("home_circle", "Home Circle"), ("icr_operator", "ICR Operator"),
                 ("user_id", "User ID"), ("user_type", "User Type")]
        for k, col in extra:
            if k in df.columns and (df[k] != "").any():
                out[col] = g(k)
    else:
        out["VoWiFi IP"] = g("vowifi_ip")
        out["VoWiFi Port"] = g("vowifi_port")
    out["Source File"] = df["_source"] if "_source" in df.columns else fname
    out["Source Row"] = df["_row"] if "_row" in df.columns else range(1, n + 1)
    out = out.sort_values(["DateTime", "Source File", "Source Row"], kind="stable").reset_index(drop=True)
    return out, ("IPDR" if is_ipdr else "CDR")


def target_label(df, fname, kind):
    stem = os.path.splitext(os.path.basename(fname))[0]
    lead = re.match(r"(\d+)", stem)
    lead = lead.group(1) if lead else ""
    tg = [t for t in df["Target"] if t]
    mode = Counter(tg).most_common(1)
    mode_v = mode[0][0] if mode else ""
    distinct = len(set(tg))
    imeis = set(str(x)[:14] for x in df["IMEI"])
    if 14 <= len(lead) <= 16 and (distinct != 1 or lead[:14] in imeis):
        return "IMEI " + lead, "IMEI " + kind
    if "IMEI" in stem.upper() and distinct > 1:
        m = re.search(r"IMEI\D*(\d{14,16})", stem.upper())
        return "IMEI " + (m.group(1) if m else lead), "IMEI " + kind
    if mode_v:
        return mode_v, kind
    return stem, kind




def detect_kind(df, fname, kind):
    """Returns (target label, dataset kind). Kinds: CDR, IMEI CDR, TOWER DUMP, IPDR, IMEI IPDR."""
    label, k = target_label(df, fname, kind)
    if kind == "CDR" and not k.startswith("IMEI"):
        distinct = df.loc[df["Target"] != "", "Target"].nunique()
        stem = os.path.basename(fname).upper()
        if distinct >= 30 or "TOWER" in stem or "DUMP" in stem:
            cells = df.loc[df["Cell ID"] != "", "Cell ID"].value_counts()
            cell = cells.index[0] if len(cells) else os.path.splitext(os.path.basename(fname))[0]
            return "DUMP " + str(cell), "TOWER DUMP"
    return label, k


def special_input(raw, name):
    """Optional intelligence inputs -> (label, kind, df) or None.
    DNS  : domain + resolved IP (DNS logs / network intelligence)
    CGNAT: public IP + public port (range) + private IP / subscriber, and no destination IP (NAT translation logs)"""
    cols = set(raw.columns)
    stem = os.path.splitext(os.path.basename(name))[0]
    up = stem.upper()
    E = pd.Series([""] * len(raw), index=raw.index, dtype=object)
    g = lambda k: raw[k].astype(str) if k in cols else E

    def times():
        if "datetime" in cols:
            st = to_dt(raw["datetime"])
        elif "session_start" in cols:
            st = to_dt(raw["session_start"])
        else:
            st = to_dt(g("date") + " " + g("time"))
        if "end_datetime" in cols:
            en = to_dt(raw["end_datetime"])
        elif "end_date" in cols or "end_time" in cols:
            en = to_dt(g("end_date") + " " + g("end_time"))
        else:
            en = pd.Series(pd.NaT, index=raw.index)
        return st, en

    ipdr_like = any(k in cols for k in ("up_vol", "down_vol", "charging_id", "pub_port", "call_type", "b_party"))
    if "domain" in cols and not ipdr_like and ("resolved_ip" in cols or "dst_ip" in cols or "DNS" in up):
        st, _ = times()
        df = pd.DataFrame({"DateTime": st, "Mobile": g("a_party").map(norm_num),
                           "Domain": g("domain").str.lower().str.strip("."),
                           "Resolved IP": g("resolved_ip").where(g("resolved_ip") != "", g("dst_ip")),
                           "Source File": raw.get("_source", name), "Source Row": raw.get("_row", range(1, len(raw) + 1))})
        return "DNS " + stem, "DNS", df
    nat_name = "CGNAT" in up or "NAT" in re.split(r"[^A-Z]", up)
    if "pub_ip" in cols and "dst_ip" not in cols and ("port_start" in cols or nat_name) and \
            ("src_ip" in cols or "a_party" in cols):
        st, en = times()
        ps = g("port_start").where(g("port_start") != "", g("pub_port"))
        pe = g("port_end").where(g("port_end") != "", ps)
        df = pd.DataFrame({"Start": st, "End": en, "Public IP": g("pub_ip"), "Port From": ps, "Port To": pe,
                           "Private IP": g("src_ip"), "Mobile": g("a_party").map(norm_num),
                           "IMSI": g("imsi"), "IMEI": g("imei"),
                           "Source File": raw.get("_source", name), "Source Row": raw.get("_row", range(1, len(raw) + 1))})
        return "CGNAT " + stem, "CGNAT", df
    return None


# ======================================================================================
# IP-based IPDR requests: which IP was asked for, and what kind of connection the record is
# ======================================================================================
_V4 = r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])"
_V6 = r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{1,4}:){2,7}(?::|[0-9A-Fa-f]{1,4})?(?:[0-9A-Fa-f:]*)"
_TS = r"(\d{1,2}[-/][A-Za-z]{3}[-/]\d{4} \d{1,2}:\d{2}:\d{2}|\d{1,2}[-/]\d{1,2}[-/]\d{4} \d{1,2}:\d{2}:\d{2}|\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})"


def _valid_ip(x):
    import ipaddress
    try:
        ipaddress.ip_address(x)
        return True
    except ValueError:
        return False


def query_info(name, rows):
    """Finds the IP that was asked for (IP-based IPDR request) from the operator's heading lines or the file name.
    -> {"Queried IP", "Query Window", "Query Type"}"""
    head = " ".join(" ".join(str(c) for c in r) for r in (rows or [])[:12])
    q, how = "", ""
    m = re.search(r"(?:PUBLIC\s*IP\s*[46]?|\bIP\s*(?:ADDRESS)?)\s*[:=]\s*-?\s*(" + _V4 + "|" + _V6 + ")", head, re.I)
    if m and _valid_ip(m.group(1).strip()):
        q, how = m.group(1).strip(), "IP (operator heading)"
    stem = os.path.splitext(os.path.basename(name))[0]
    if not q:
        m = re.search(_V4, stem)
        if m and _valid_ip(m.group(0)):
            q, how = m.group(0), "IP (file name)"
    if not q:
        # IPv6 written with '-' or '_' in the file name: 2409-4089-ae9a-d3ed-  /  VI_2402_8100_2797_3c30_d832_506c_3e0a_1d18
        m = re.search(r"(?<![0-9a-f])(2[0-9a-f]{3}(?:[-_][0-9a-f]{1,4}){2,7})(?![0-9a-f])", stem, re.I)
        if m:
            parts = re.split(r"[-_]", m.group(1))
            cand = ":".join(parts) + ("" if len(parts) == 8 else "::")
            if _valid_ip(cand):
                q, how = cand if len(parts) == 8 else ":".join(parts) + "::/" + str(16 * len(parts)), "IP (file name)"
    win = ""
    t = re.findall(_TS, head)
    if len(t) >= 2:
        win = f"{t[0]} to {t[1]}"
    else:
        m = re.search(r"_(\d{14})_(\d{14})", stem)
        if m and q:
            f = lambda x: f"{x[6:8]}-{x[4:6]}-{x[:4]} {x[8:10]}:{x[10:12]}:{x[12:14]}"
            win = f"{f(m.group(1))} to {f(m.group(2))}"
    qtype = how and "IP based" or ""
    if not qtype:
        if re.search(r"IMEI", head + " " + stem, re.I):
            qtype = "IMEI based"
        elif re.search(r"MSISDN|MOBILE|PHONE[_ ]?NUMBER|\b\d{10}\b", head + " " + stem, re.I):
            qtype = "Mobile number based"
    return {"Queried IP": q, "Query Window": win, "Query Type": qtype, "Queried IP From": how}


def connection_type(df, name):
    """Mobile Data / Hotspot / Wi-Fi / Broadband (DSL) for every IPDR record."""
    n = len(df)
    up = os.path.basename(name).upper()
    col = lambda c: df[c].astype(str) if c in df else pd.Series([""] * n, index=df.index)
    mob = df["Target"].astype(str).str.fullmatch(r"\d{10}") if "Target" in df else pd.Series(False, index=df.index)
    uid = col("User ID")
    rat, apn = col("RAT").str.upper(), col("APN").str.upper()
    dsl = (~mob & (uid != "")) | ("DSL" in up) | ("BROADBAND" in up) | ("FTTH" in up) | \
        uid.str.contains(r"@|broadband|ftth|dsl", case=False)
    wifi = rat.str.contains(r"WLAN|WIFI|WI-FI|EPDG|N3IWF") | apn.str.contains(r"WLAN|WIFI")
    base = pd.Series("Mobile Data", index=df.index)
    base = base.where(rat == "", "Mobile Data (" + rat.str.replace(" DATA", "", regex=False) + ")")
    base[wifi] = "Wi-Fi (operator Wi-Fi / Wi-Fi calling)"
    base[dsl] = "Broadband / DSL / FTTH (fixed line - home / office Wi-Fi router)"
    hs = col("Hotspot / Tethering").str.upper().str.strip().isin(["Y", "YES", "1", "TRUE", "ON", "TETHERED", "HOTSPOT"])
    base[hs & ~dsl] = base[hs & ~dsl] + " + Hotspot / Tethering ON (other devices shared this IP)"
    return base


def load_file(path):
    """-> list of (label, kind, standard df, source name, original rows)"""
    out = []
    for name, raw, rows in read_any(path):
        if raw is None or raw.empty:
            continue
        special = special_input(raw, name)
        if special is not None:
            out.append(special + (name, rows))
            continue
        TZ_NOTES.pop("_last", None)
        df, kind = standardize(raw, name)
        if "_last" in TZ_NOTES:
            TZ_NOTES[name] = TZ_NOTES.pop("_last")
        if df.empty:
            continue
        label, kind2 = detect_kind(df, name, kind)
        if "IPDR" in kind2:
            df["Connection Type"] = connection_type(df, name)
            for k, v in query_info(name, rows).items():
                df[k] = v
        out.append((label, kind2, df, name, rows))
    return out


def empty_reason(path):
    try:
        if path.lower().endswith((".csv", ".txt")):
            t = open(path, "rb").read(200000).decode("latin-1").lower()
            if "no record" in t or "no data found" in t:
                return "Operator sent 'No records / No Data Found' (file has no records)"
    except Exception:
        pass
    return "CDR/IPDR columns not recognised or file is empty"
