# -*- coding: utf-8 -*-
"""telecom_reports - modular report engine.

Every report is a small function registered with @report(category, sheet, title, description).
It receives the CaseData object and returns a pandas DataFrame (empty = "No Matching Records Found").
Add a new report by writing one more decorated function - the index and workbook pick it up automatically.
"""
import math
import re
from collections import defaultdict, Counter

import pandas as pd

NIGHT_START, NIGHT_END = 22, 6
GAP_HOURS = 6
COLOC_MINUTES = 30
LONG_CALL_SEC = 600
SHORT_CALL_SEC = 10
BURST_WINDOW_MIN, BURST_MIN_EVENTS = 10, 5

CATEGORIES = ["CDR Analysis", "IPDR Analysis", "IMEI Analysis", "Cell ID Analysis", "Tower Analysis",
              "Multi-CDR Link Analysis", "VoIP Analysis", "Internet Calling Analysis", "Tower Dump Analysis",
              "Location Intelligence", "Timeline Analysis", "AI Investigation Reports"]

REGISTRY = []


def report(category, sheet, title, desc=""):
    def deco(fn):
        REGISTRY.append({"category": category, "sheet": sheet, "title": title, "desc": desc, "fn": fn})
        return fn
    return deco


# ======================================================================================
# Case data
# ======================================================================================
class CaseData:
    def __init__(self, items, case, cellinfo=None):
        """items: list of (label, kind, df, source name, original rows); cellinfo: Cell ID -> tower info"""
        self.case = case
        self.cellinfo = cellinfo or {}
        self.own_addr = set()            # cells whose address already comes in the operator file
        cdr, ipdr, dump, cgnat, dns = [], [], [], [], []
        self.sources = []
        for lab, kind, df, src, rows in items:
            if kind in ("CGNAT", "DNS"):              # optional intelligence inputs (not subscriber records)
                self.sources.append((src, kind, lab, rows))
                (cgnat if kind == "CGNAT" else dns).append(df)
                continue
            d = df.rename(columns={"Target": "Mobile"}).copy()
            d.insert(0, "Target", lab)
            d.insert(1, "Dataset", kind)
            self.sources.append((src, kind, lab, rows))
            if "IPDR" in kind:
                ipdr.append(d)
            elif kind == "TOWER DUMP":
                dump.append(d)
            else:
                cdr.append(d)
        self.cdr = self._enrich(self._finish(cdr))
        self.ipdr = self._enrich(self._finish(ipdr))
        self.dump = self._enrich(self._finish(dump))
        self.cgnat = pd.concat(cgnat, ignore_index=True) if cgnat else pd.DataFrame()
        self.dns = pd.concat(dns, ignore_index=True) if dns else pd.DataFrame()
        self.targets = sorted(set(self.cdr["Target"])) if len(self.cdr) else []
        self.target_numbers = {t for t in self.targets if re.fullmatch(r"\d{10}", str(t))}
        if len(self.cdr):
            self.target_numbers |= {m for m in self.cdr["Mobile"] if re.fullmatch(r"\d{10}", str(m))}
        self.loc = loc_label(pd.concat([x for x in (self.cdr, self.ipdr, self.dump) if len(x)]) if
                             any(len(x) for x in (self.cdr, self.ipdr, self.dump)) else pd.DataFrame())
        self.cache = {}

    def _enrich(self, d):
        """adds tower details from the Cell ID Database; fills missing address / lat-long"""
        if not len(d) or "Cell ID" not in d:
            return d
        info = self.cellinfo
        get = lambda c, k: (info.get(c) or {}).get(k, "")
        cells = d["Cell ID"]
        # operator already gave a real cell / tower address (site codes like 'MP_T4MP28JBJB...' do not count)
        own = [bool(str(a).strip()) and not ("_" in str(a) and " " not in str(a).strip()) for a in d["Address"]]
        self.own_addr |= {c for c, o in zip(cells, own) if o and c}
        LOC = ("Tower Address", "Tower Latitude", "Tower Longitude", "Azimuth")
        for col in TOWER_COLS:
            d[col] = [("" if (o and col in LOC) else get(c, col)) for c, o in zip(cells, own)]
        d["Cell DB Match"] = [("Address from operator file" if o else get(c, "Match")) if c else ""
                              for c, o in zip(cells, own)]
        lat, lon = d["Tower Latitude"], d["Tower Longitude"]
        dbll = [f"{a}/{b}" if a not in ("", None) and b not in ("", None) else "" for a, b in zip(lat, lon)]
        src = [("Operator file" if (ll or o) else ("Cell ID Database" if x else ""))
               for ll, x, o in zip(d["Lat/Long"], dbll, own)]
        d["Lat/Long"] = [ll or x for ll, x in zip(d["Lat/Long"], dbll)]
        d["Address"] = [a or t for a, t in zip(d["Address"], d["Tower Address"])]
        d["Location Source"] = src
        return d

    @staticmethod
    def _finish(parts):
        if not parts:
            return pd.DataFrame()
        d = pd.concat(parts, ignore_index=True)
        d = d.sort_values(["DateTime", "Source File", "Source Row"], kind="stable").reset_index(drop=True)
        d.insert(0, "Record ID", [f"R{i + 1:07d}" for i in range(len(d))])
        d["Date"] = d["DateTime"].dt.date
        d["Hour"] = d["DateTime"].dt.hour
        d["Night"] = ((d["Hour"] >= NIGHT_START) | (d["Hour"] < NIGHT_END)).fillna(False)
        return d

    def period(self):
        alls = [x["DateTime"] for x in (self.cdr, self.ipdr, self.dump) if len(x)]
        if not alls:
            return ""
        s = pd.concat(alls)
        return f"{fmt(s.min())} to {fmt(s.max())}"


def fmt(x):
    return "" if pd.isna(x) else pd.Timestamp(x).strftime("%d-%m-%Y %H:%M:%S")


def loc_label(df):
    m = {}
    if df is None or not len(df) or "Cell ID" not in df:
        return m
    sub = df[df["Cell ID"] != ""]
    for c, grp in sub.groupby("Cell ID"):
        a = grp["Address"][grp["Address"] != ""]
        ll = grp["Lat/Long"][grp["Lat/Long"] != ""]
        m[c] = (a.mode().iat[0] if len(a) else "", ll.mode().iat[0] if len(ll) else "")
    return m


LL_RE = re.compile(r"(-?\d+\.\d+)\D+(-?\d+\.\d+)")


def parse_ll(v):
    if not isinstance(v, str) or not v:
        return None
    m = LL_RE.search(v)
    if not m:
        return None
    try:
        return float(m.group(1)), float(m.group(2))
    except ValueError:
        return None


def ll_key(v):
    p = parse_ll(v)
    return f"{round(p[0], 3)}/{round(p[1], 3)}" if p else ""


def gmap(v):
    p = parse_ll(v)
    return f"https://maps.google.com/?q={p[0]},{p[1]}" if p else ""


def haversine(a, b):
    r = 6371.0
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1, h)))


def ref_cols(df):
    return [c for c in ("Record ID", "Source File", "Source Row") if c in df]


def with_addr(df, cd, col="Cell ID"):
    df = df.copy()
    df["Address"] = df[col].map(lambda c: cd.loc.get(c, ("", ""))[0])
    df["Lat/Long"] = df[col].map(lambda c: cd.loc.get(c, ("", ""))[1])
    loc_cols = ("Tower Address", "Tower Latitude", "Tower Longitude", "Azimuth")
    for k in TOWER_COLS:
        df[k] = df[col].map(lambda c: "" if (k in loc_cols and c in cd.own_addr)
                            else (cd.cellinfo.get(c) or {}).get(k, ""))
    df["Google Maps"] = df["Lat/Long"].map(gmap)
    return df


TOWER_COLS = ["Tower Address", "Tower Latitude", "Tower Longitude", "Azimuth", "Operator", "Circle"]
CDR_VIEW = ["Record ID", "Target", "Mobile", "B Party", "DateTime", "Call Type", "Direction", "Kind", "Media",
            "Duration (sec)", "Cell ID", "Last Cell ID", "Lat/Long", "Address"] + TOWER_COLS + [
            "IMEI", "IMSI", "Roaming", "LRN Operator", "Call Fwd", "Source File", "Source Row"]


def view(df, extra=()):
    cols = [c for c in CDR_VIEW if c in df] + [c for c in extra if c in df and c not in CDR_VIEW]
    return df[cols]


def contact_table(d):
    if d is None or d.empty or "B Party" not in d:
        return pd.DataFrame()
    x = d[d["B Party"] != ""].copy()
    if x.empty:
        return pd.DataFrame()
    x["_co"] = ((x["Kind"] == "CALL") & (x["Direction"] == "OUT")).astype(int)
    x["_ci"] = ((x["Kind"] == "CALL") & (x["Direction"] == "IN")).astype(int)
    x["_so"] = ((x["Kind"] == "SMS") & (x["Direction"] == "OUT")).astype(int)
    x["_si"] = ((x["Kind"] == "SMS") & (x["Direction"] == "IN")).astype(int)
    x["_dur"] = x["Duration (sec)"].where(x["Kind"] == "CALL", 0)
    x["_n"] = x["Night"].astype(int)
    g = x.groupby(["Target", "B Party"])
    t = pd.DataFrame({
        "Total": g.size(), "Calls Out": g["_co"].sum(), "Calls In": g["_ci"].sum(),
        "SMS Out": g["_so"].sum(), "SMS In": g["_si"].sum(),
        "Total Duration (sec)": g["_dur"].sum(), "Night Contacts": g["_n"].sum(),
        "Active Days": g["Date"].nunique(), "First Contact": g["DateTime"].min(), "Last Contact": g["DateTime"].max(),
        "LRN Operator": g["LRN Operator"].agg(lambda s: s[s != ""].mode().iat[0] if (s != "").any() else ""),
    })
    t["Total Duration (min)"] = (t["Total Duration (sec)"] / 60).round(1)
    return t.reset_index().sort_values(["Total", "Total Duration (sec)"], ascending=False)


def contacts(cd):
    if "contacts" not in cd.cache:
        cd.cache["contacts"] = contact_table(cd.cdr)
    return cd.cache["contacts"]


def is_mobile(s):
    return s.astype(str).str.fullmatch(r"\d{10}").fillna(False).astype(bool)


def calls(cd):
    return cd.cdr[cd.cdr["Kind"] == "CALL"] if len(cd.cdr) else pd.DataFrame()


def sms(cd):
    return cd.cdr[cd.cdr["Kind"] == "SMS"] if len(cd.cdr) else pd.DataFrame()


def empty():
    return pd.DataFrame()


def need(df, *cols):
    return df is not None and len(df) > 0 and all(c in df for c in cols)


BANK_RE = r"BK|BANK|HDFC|SBI|ICICI|AXIS|KOTAK|PNB|BOB|IDFC|INDUS|YES|CANARA|UNION|PAYTM|PHONPE|PHONEPE|GPAY|UPI|CRED|BHIM|AIRBNK|IPPB|AUBANK|FEDBNK|RBL"
ECOM_RE = r"AMAZON|AMZN|FLPKRT|FLIPKART|MEESHO|MYNTRA|SWIGGY|ZOMATO|OLA|UBER|RAPIDO|DREAM11|MPL|JUPITER|NYKAA|AJIO|OTP"

# ======================================================================================
# 1. CDR ANALYSIS
# ======================================================================================
C = "CDR Analysis"


@report(C, "CDR_Complete", "Complete CDR (all targets, all records)", "Every CDR record of every target with record ID and source reference.")
def r_cdr_complete(cd):
    return view(cd.cdr, ("Dataset", "LRN", "Connection", "VoWiFi IP")) if len(cd.cdr) else empty()


@report(C, "Incoming_Calls", "Incoming Calls")
def r_in_calls(cd):
    c = calls(cd)
    return view(c[c["Direction"] == "IN"]) if len(c) else empty()


@report(C, "Outgoing_Calls", "Outgoing Calls")
def r_out_calls(cd):
    c = calls(cd)
    return view(c[c["Direction"] == "OUT"]) if len(c) else empty()


@report(C, "Incoming_SMS", "Incoming SMS")
def r_in_sms(cd):
    s = sms(cd)
    return view(s[s["Direction"] == "IN"]) if len(s) else empty()


@report(C, "Outgoing_SMS", "Outgoing SMS")
def r_out_sms(cd):
    s = sms(cd)
    return view(s[s["Direction"] == "OUT"]) if len(s) else empty()


@report(C, "Top_Contacts", "Top Contacts (by number of records)")
def r_top(cd):
    return contacts(cd)


@report(C, "Call_Duration", "Call Duration Ranking (by total talk time)")
def r_dur(cd):
    t = contacts(cd)
    return t[t["Total Duration (sec)"] > 0].sort_values("Total Duration (sec)", ascending=False) if len(t) else empty()


@report(C, "BParty_Profile", "B-Party Profile (all targets together)")
def r_bprofile(cd):
    if not need(cd.cdr, "B Party"):
        return empty()
    x = cd.cdr[cd.cdr["B Party"] != ""]
    g = x.groupby("B Party")
    t = pd.DataFrame({"Total Records": g.size(), "Linked Targets": g["Target"].nunique(),
                      "Targets": g["Target"].agg(lambda s: ", ".join(sorted(set(s)))),
                      "Calls": g["Kind"].apply(lambda s: (s == "CALL").sum()),
                      "SMS": g["Kind"].apply(lambda s: (s == "SMS").sum()),
                      "Talk Time (min)": (g["Duration (sec)"].sum() / 60).round(1),
                      "Night Records": g["Night"].sum(), "Active Days": g["Date"].nunique(),
                      "First Seen": g["DateTime"].min(), "Last Seen": g["DateTime"].max(),
                      "LRN Operator": g["LRN Operator"].agg(lambda s: s[s != ""].mode().iat[0] if (s != "").any() else ""),
                      }).reset_index()
    t["Number Type"] = ["Mobile" if re.fullmatch(r"\d{10}", b) else "Service / Other" for b in t["B Party"]]
    t["Is Target"] = ["Yes" if b in cd.target_numbers else "" for b in t["B Party"]]
    return t.sort_values(["Linked Targets", "Total Records"], ascending=False)


@report(C, "Frequent_Daily_Contacts", "Contacts Active on the Most Days")
def r_freq_days(cd):
    t = contacts(cd)
    return t.sort_values(["Active Days", "Total"], ascending=False).head(500) if len(t) else empty()


@report(C, "Night_Calls", f"Night Records ({NIGHT_START}:00 - {NIGHT_END:02d}:00)")
def r_night(cd):
    return view(cd.cdr[cd.cdr["Night"]]) if len(cd.cdr) else empty()


@report(C, "Night_Contacts", "Contacts at Night")
def r_night_contacts(cd):
    t = contacts(cd)
    return t[t["Night Contacts"] > 0].sort_values("Night Contacts", ascending=False) if len(t) else empty()


@report(C, "Early_Morning_Activity", "Early Morning Activity (04:00 - 07:00)")
def r_early(cd):
    return view(cd.cdr[cd.cdr["Hour"].between(4, 6)]) if len(cd.cdr) else empty()


@report(C, "Long_Calls", f"Long Calls (more than {LONG_CALL_SEC // 60} minutes)")
def r_long(cd):
    c = calls(cd)
    return view(c[c["Duration (sec)"] > LONG_CALL_SEC]).sort_values("Duration (sec)", ascending=False) if len(c) else empty()


@report(C, "Short_Calls", f"Very Short Calls (1 - {SHORT_CALL_SEC} seconds)")
def r_short(cd):
    c = calls(cd)
    return view(c[c["Duration (sec)"].between(1, SHORT_CALL_SEC)]) if len(c) else empty()


@report(C, "Zero_Duration_Calls", "Zero-Duration / Unanswered Calls")
def r_zero(cd):
    c = calls(cd)
    return view(c[c["Duration (sec)"] == 0]) if len(c) else empty()


@report(C, "One_Way_Incoming", "One-way Contacts - Incoming Only")
def r_ow_in(cd):
    t = contacts(cd)
    return t[(t["Calls Out"] + t["SMS Out"] == 0) & is_mobile(t["B Party"])] if len(t) else empty()


@report(C, "One_Way_Outgoing", "One-way Contacts - Outgoing Only")
def r_ow_out(cd):
    t = contacts(cd)
    return t[(t["Calls In"] + t["SMS In"] == 0) & is_mobile(t["B Party"])] if len(t) else empty()


@report(C, "Sender_IDs", "SMS Sender IDs (alphanumeric)")
def r_senders(cd):
    t = contacts(cd)
    return t[t["B Party"].str.contains(r"[A-Z]", regex=True)] if len(t) else empty()


@report(C, "Bank_Financial_SMS", "Bank / Payment / Financial SMS")
def r_bank(cd):
    s = sms(cd)
    return view(s[s["B Party"].str.upper().str.contains(BANK_RE, regex=True)]) if len(s) else empty()


@report(C, "Ecommerce_OTP_SMS", "E-commerce / App / OTP SMS")
def r_ecom(cd):
    s = sms(cd)
    return view(s[s["B Party"].str.upper().str.contains(ECOM_RE, regex=True)]) if len(s) else empty()


@report(C, "International_Numbers", "International Numbers")
def r_intl(cd):
    if not len(cd.cdr):
        return empty()
    b = cd.cdr["B Party"]
    m = b.str.match(r"^(00|\+)\d+") | (b.str.fullmatch(r"\d{11,15}") & ~b.str.startswith("91"))
    return view(cd.cdr[m.fillna(False)])


@report(C, "Short_Codes", "Short Codes / Service Numbers (numeric, less than 10 digits)")
def r_short_codes(cd):
    t = contacts(cd)
    return t[t["B Party"].str.fullmatch(r"\d{2,9}").fillna(False)] if len(t) else empty()


@report(C, "Call_Forwarding", "Call Forwarding Records")
def r_fwd(cd):
    return view(cd.cdr[cd.cdr["Call Fwd"] != ""]) if need(cd.cdr, "Call Fwd") else empty()


@report(C, "Roaming_Records", "Roaming / Circle Summary")
def r_roam(cd):
    if not need(cd.cdr, "Roaming"):
        return empty()
    x = cd.cdr[cd.cdr["Roaming"] != ""]
    g = x.groupby(["Target", "Roaming"])
    return pd.DataFrame({"Records": g.size(), "First Seen": g["DateTime"].min(),
                         "Last Seen": g["DateTime"].max()}).reset_index().sort_values("Records", ascending=False)


@report(C, "Call_Type_Summary", "Call Type Summary")
def r_ctype(cd):
    if not len(cd.cdr):
        return empty()
    return (cd.cdr.groupby(["Target", "Call Type", "Kind", "Direction"]).agg(
        Records=("Record ID", "size"), Duration_sec=("Duration (sec)", "sum")).reset_index()
        .rename(columns={"Duration_sec": "Duration (sec)"}).sort_values(["Target", "Records"], ascending=[True, False]))


@report(C, "Daily_Activity", "Day-wise Activity")
def r_daily(cd):
    if not len(cd.cdr):
        return empty()
    x = cd.cdr[cd.cdr["DateTime"].notna()]
    g = x.groupby(["Target", "Date"])
    return pd.DataFrame({"Records": g.size(), "Calls": g["Kind"].apply(lambda s: (s == "CALL").sum()),
                         "SMS": g["Kind"].apply(lambda s: (s == "SMS").sum()),
                         "Talk Time (min)": (g["Duration (sec)"].sum() / 60).round(1),
                         "Unique Contacts": g["B Party"].nunique(), "Unique Towers": g["Cell ID"].nunique()}).reset_index()


@report(C, "Hourly_Activity", "Hour-wise Activity")
def r_hourly(cd):
    if not len(cd.cdr):
        return empty()
    t = cd.cdr.dropna(subset=["Hour"]).pivot_table(index="Hour", columns="Target", values="Record ID",
                                                   aggfunc="count", fill_value=0)
    t["All Targets"] = t.sum(axis=1)
    return t.reset_index()


@report(C, "Weekday_Activity", "Weekday-wise Activity")
def r_weekday(cd):
    if not len(cd.cdr):
        return empty()
    x = cd.cdr[cd.cdr["DateTime"].notna()].copy()
    x["Weekday"] = x["DateTime"].dt.day_name()
    t = x.pivot_table(index="Weekday", columns="Target", values="Record ID", aggfunc="count", fill_value=0)
    order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    return t.reindex([d for d in order if d in t.index]).reset_index()


@report(C, "Monthly_Activity", "Month-wise Activity")
def r_monthly(cd):
    if not len(cd.cdr):
        return empty()
    x = cd.cdr[cd.cdr["DateTime"].notna()].copy()
    x["Month"] = x["DateTime"].dt.strftime("%Y-%m")
    g = x.groupby(["Target", "Month"])
    return pd.DataFrame({"Records": g.size(), "Calls": g["Kind"].apply(lambda s: (s == "CALL").sum()),
                         "SMS": g["Kind"].apply(lambda s: (s == "SMS").sum()),
                         "Unique Contacts": g["B Party"].nunique()}).reset_index()


@report(C, "First_Last_Activity_Day", "First and Last Activity of Every Day")
def r_firstlast(cd):
    if not len(cd.cdr):
        return empty()
    x = cd.cdr[cd.cdr["DateTime"].notna()]
    g = x.groupby(["Target", "Date"])
    f, l = g.head(1).set_index(["Target", "Date"]), g.tail(1).set_index(["Target", "Date"])
    t = pd.DataFrame({"First Record": f["DateTime"], "First Contact": f["B Party"], "First Tower": f["Cell ID"],
                      "Last Record": l["DateTime"], "Last Contact": l["B Party"], "Last Tower": l["Cell ID"],
                      "First Record ID": f["Record ID"], "Last Record ID": l["Record ID"]}).reset_index()
    t["First Tower Address"] = t["First Tower"].map(lambda c: cd.loc.get(c, ("", ""))[0] or cd.loc.get(c, ("", ""))[1])
    t["Last Tower Address"] = t["Last Tower"].map(lambda c: cd.loc.get(c, ("", ""))[0] or cd.loc.get(c, ("", ""))[1])
    return t


@report(C, "Activity_Gaps", f"Silent Periods (no record for {GAP_HOURS}+ hours)")
def r_gaps(cd):
    if not len(cd.cdr):
        return empty()
    rows = []
    for t, x in cd.cdr[cd.cdr["DateTime"].notna()].groupby("Target"):
        ts = x["DateTime"].sort_values().reset_index(drop=True)
        ids = x.sort_values("DateTime")["Record ID"].reset_index(drop=True)
        gp = ts.diff()
        for i in gp[gp > pd.Timedelta(hours=GAP_HOURS)].index:
            rows.append({"Target": t, "Last Record Before Gap": ts[i - 1], "First Record After Gap": ts[i],
                         "Gap (hours)": round(gp[i].total_seconds() / 3600, 1),
                         "Record Before": ids[i - 1], "Record After": ids[i]})
    return pd.DataFrame(rows).sort_values("Gap (hours)", ascending=False) if rows else empty()


@report(C, "Duplicate_Records", "Duplicate Records (kept, only flagged)")
def r_dups(cd):
    if not len(cd.cdr):
        return empty()
    key = ["Target", "B Party", "DateTime", "Call Type", "Duration (sec)"]
    m = cd.cdr.duplicated(key, keep=False)
    x = cd.cdr[m].copy()
    if not len(x):
        return empty()
    x["Duplicate Group"] = x.groupby(key, dropna=False).ngroup() + 1
    return view(x, ("Duplicate Group",)).sort_values(["Duplicate Group", "Record ID"])


@report(C, "Invalid_Records", "Invalid / Incomplete Records (kept, only flagged)")
def r_invalid(cd):
    if not len(cd.cdr):
        return empty()
    x = cd.cdr.copy()
    issue = pd.Series("", index=x.index)
    issue[x["DateTime"].isna()] += "Date/Time not readable; "
    issue[x["B Party"] == ""] += "B-Party missing; "
    issue[(x["Kind"] == "CALL") & (x["Duration (sec)"] < 0)] += "Negative duration; "
    x["Issue"] = issue
    return view(x[issue != ""], ("Issue",))


@report(C, "BParty_Operator_Summary", "B-Party Operator / Circle (from LRN)")
def r_lrn(cd):
    if not need(cd.cdr, "LRN Operator"):
        return empty()
    x = cd.cdr[(cd.cdr["LRN Operator"] != "") & is_mobile(cd.cdr["B Party"])]
    g = x.groupby(["Target", "LRN Operator"])
    return pd.DataFrame({"Records": g.size(), "Unique Numbers": g["B Party"].nunique()}).reset_index() \
        .sort_values(["Target", "Records"], ascending=[True, False])


@report(C, "New_Contacts_Last_7_Days", "New Contacts in the Last 7 Days of the Period")
def r_new7(cd):
    t = contacts(cd)
    if not len(t):
        return empty()
    end = cd.cdr.groupby("Target")["DateTime"].max()
    return t[t.apply(lambda r: r["First Contact"] >= end.get(r["Target"]) - pd.Timedelta(days=7), axis=1)]


@report(C, "Stopped_Contacts", "Contacts That Stopped (no contact in the last 7 days)")
def r_stopped(cd):
    t = contacts(cd)
    if not len(t):
        return empty()
    end = cd.cdr.groupby("Target")["DateTime"].max()
    t = t[is_mobile(t["B Party"]) & (t["Total"] >= 3)]
    return t[t.apply(lambda r: r["Last Contact"] < end.get(r["Target"]) - pd.Timedelta(days=7), axis=1)]


@report(C, "Burst_Activity", f"Burst Activity ({BURST_MIN_EVENTS}+ records within {BURST_WINDOW_MIN} minutes)")
def r_burst(cd):
    if not len(cd.cdr):
        return empty()
    rows = []
    w = pd.Timedelta(minutes=BURST_WINDOW_MIN)
    for t, x in cd.cdr[cd.cdr["DateTime"].notna() & (cd.cdr["Kind"] == "CALL")].groupby("Target"):
        ts = list(x["DateTime"])
        ids = list(x["Record ID"])
        j = 0
        i = 0
        while i < len(ts):
            j = i
            while j + 1 < len(ts) and ts[j + 1] - ts[i] <= w:
                j += 1
            if j - i + 1 >= BURST_MIN_EVENTS:
                rows.append({"Target": t, "Start": ts[i], "End": ts[j], "Calls": j - i + 1,
                             "Unique Contacts": x.iloc[i:j + 1]["B Party"].nunique(),
                             "First Record ID": ids[i], "Last Record ID": ids[j]})
                i = j + 1
            else:
                i += 1
    return pd.DataFrame(rows) if rows else empty()


@report(C, "Back_to_Back_Calls", "Back-to-Back Calls (next call to another number within 2 minutes)")
def r_b2b(cd):
    c = calls(cd)
    if not len(c):
        return empty()
    rows = []
    for t, x in c[c["DateTime"].notna()].groupby("Target"):
        x = x.sort_values("DateTime")
        end = x["DateTime"] + pd.to_timedelta(x["Duration (sec)"], unit="s")
        nxt = x.shift(-1)
        gap = (nxt["DateTime"] - end).dt.total_seconds()
        m = (gap >= 0) & (gap <= 120) & (nxt["B Party"] != x["B Party"])
        for (_, a), (_, b), gsec in zip(x[m].iterrows(), nxt[m].iterrows(), gap[m]):
            rows.append({"Target": t, "Call 1 Time": a["DateTime"], "Call 1 Party": a["B Party"],
                         "Call 1 Dir": a["Direction"], "Call 2 Time": b["DateTime"], "Call 2 Party": b["B Party"],
                         "Call 2 Dir": b["Direction"], "Gap (sec)": int(gsec),
                         "Record 1": a["Record ID"], "Record 2": b["Record ID"]})
    return pd.DataFrame(rows) if rows else empty()


@report(C, "Weekend_Activity", "Weekend Activity (Saturday / Sunday)")
def r_weekend(cd):
    if not len(cd.cdr):
        return empty()
    return view(cd.cdr[cd.cdr["DateTime"].dt.dayofweek.isin([5, 6]).fillna(False)])


@report(C, "Target_Summary", "Summary per Target")
def r_tsummary(cd):
    if not len(cd.cdr):
        return empty()
    rows = []
    for t, x in cd.cdr.groupby("Target"):
        c, s = x[x["Kind"] == "CALL"], x[x["Kind"] == "SMS"]
        rows.append({"Target": t, "Dataset": x["Dataset"].iat[0], "Records": len(x),
                     "First Record": x["DateTime"].min(), "Last Record": x["DateTime"].max(),
                     "Calls Out": int((c["Direction"] == "OUT").sum()), "Calls In": int((c["Direction"] == "IN").sum()),
                     "SMS Out": int((s["Direction"] == "OUT").sum()), "SMS In": int((s["Direction"] == "IN").sum()),
                     "Talk Time (min)": round(c["Duration (sec)"].sum() / 60, 1),
                     "Unique Contacts": x.loc[x["B Party"] != "", "B Party"].nunique(),
                     "Unique Towers": x.loc[x["Cell ID"] != "", "Cell ID"].nunique(),
                     "Unique IMEI": x.loc[x["IMEI"] != "", "IMEI"].nunique(),
                     "Unique IMSI": x.loc[x["IMSI"] != "", "IMSI"].nunique(),
                     "Source Files": ", ".join(sorted(set(x["Source File"])))})
    return pd.DataFrame(rows)


# ======================================================================================
# 2. IPDR ANALYSIS
# ======================================================================================
I = "IPDR Analysis"


def ipdr(cd):
    if "ipdr" not in cd.cache:
        d = cd.ipdr.copy()
        if len(d):
            skey = d["Charging ID"].astype(str) + "|" + d["Session Start"].astype(str) + "|" + d["Public IP"].astype(str)
            first = ~skey.duplicated()
            sv = d.assign(_k=skey).groupby("_k")[["Uplink", "Downlink"]].max().sum(axis=1)
            d["Session Volume (bytes)"] = 0.0
            d.loc[first, "Session Volume (bytes)"] = skey[first].map(sv).values
            d["_skey"] = skey
        cd.cache["ipdr"] = d
    return cd.cache["ipdr"]


IPDR_VIEW = ["Record ID", "Target", "Mobile", "DateTime", "End DateTime", "Public IP", "Public Port", "Private IP", "Source Port",
             "Dest IP", "Dest Port", "Uplink", "Downlink", "Cell ID", "Lat/Long"] + TOWER_COLS + [
             "IMEI", "IMSI", "APN", "RAT", "Roaming", "Roaming Indicator", "Home Circle", "Session Duration (sec)",
             "Transaction Time", "Allocated IP", "PDP IPv4", "PDP IPv6", "Gateway IP (PGW/GGSN)", "IP Allocation Type",
             "PDP Type", "eSIM", "SIM Type", "Hotspot / Tethering", "MAC ID", "ICR Operator", "User ID", "User Type",
             "Subscriber Name", "Subscriber Address", "Contact No", "Email", "Connection Type", "Queried IP",
             "Query Window", "Source File", "Source Row"]


def iview(df, extra=()):
    return df[[c for c in IPDR_VIEW if c in df] + [c for c in extra if c in df]]


@report(I, "IPDR_Analysis", "IPDR Summary per Target")
def r_ipdr_sum(cd):
    d = ipdr(cd)
    if not len(d):
        return empty()
    g = d.groupby("Target")
    return pd.DataFrame({"Records": g.size(), "Sessions": g["_skey"].nunique(),
                         "First Record": g["DateTime"].min(), "Last Record": g["DateTime"].max(),
                         "Unique Public IPs": g["Public IP"].nunique(), "Unique Dest IPs": g["Dest IP"].nunique(),
                         "Data (MB)": (g["Session Volume (bytes)"].sum() / 1048576).round(2),
                         "Unique IMEI": g["IMEI"].nunique(), "Unique Towers": g["Cell ID"].nunique()}).reset_index()


@report(I, "IPDR_Complete", "Complete IPDR (all records)")
def r_ipdr_all(cd):
    d = ipdr(cd)
    return iview(d) if len(d) else empty()


@report(I, "Source_IP", "Source / Public IP Address Analysis")
def r_srcip(cd):
    d = ipdr(cd)
    if not len(d):
        return empty()
    x = d[d["Public IP"] != ""]
    g = x.groupby(["Target", "Public IP"])
    return pd.DataFrame({"Records": g.size(), "First Seen": g["DateTime"].min(), "Last Seen": g["DateTime"].max(),
                         "Data (MB)": (g["Session Volume (bytes)"].sum() / 1048576).round(3),
                         "Ports": g["Public Port"].agg(lambda s: ", ".join(list(dict.fromkeys(s[s != ""]))[:15]))}
                        ).reset_index().sort_values("Records", ascending=False)


@report(I, "Destination_IP", "Destination IP Address Analysis")
def r_dstip(cd):
    d = ipdr(cd)
    if not len(d):
        return empty()
    x = d[d["Dest IP"] != ""]
    g = x.groupby(["Target", "Dest IP"])
    t = pd.DataFrame({"Records": g.size(), "First Seen": g["DateTime"].min(), "Last Seen": g["DateTime"].max(),
                      "Ports": g["Dest Port"].agg(lambda s: ", ".join(list(dict.fromkeys(s[s != ""]))[:15]))}).reset_index()
    t["Likely Service"] = t["Dest IP"].map(app_of)
    return t.sort_values("Records", ascending=False)


@report(I, "Destination_Port", "Destination Port Analysis")
def r_dport(cd):
    d = ipdr(cd)
    if not len(d):
        return empty()
    x = d[d["Dest Port"] != ""]
    t = x.groupby(["Target", "Dest Port"]).size().rename("Records").reset_index()
    t["Port Meaning"] = t["Dest Port"].map(lambda p: PORTS.get(str(p), ""))
    return t.sort_values("Records", ascending=False)


@report(I, "Private_IP", "Private IP Allocation")
def r_privip(cd):
    d = ipdr(cd)
    if not len(d):
        return empty()
    x = d[d["Private IP"] != ""]
    g = x.groupby(["Target", "Private IP"])
    return pd.DataFrame({"Records": g.size(), "First Seen": g["DateTime"].min(),
                         "Last Seen": g["DateTime"].max()}).reset_index().sort_values("Records", ascending=False)


@report(I, "IPDR_Daily_Usage", "Day-wise Internet Usage")
def r_ip_daily(cd):
    d = ipdr(cd)
    if not len(d):
        return empty()
    g = d[d["DateTime"].notna()].groupby(["Target", "Date"])
    return pd.DataFrame({"Records": g.size(), "Sessions": g["_skey"].nunique(),
                         "Data (MB)": (g["Session Volume (bytes)"].sum() / 1048576).round(2),
                         "Unique Public IPs": g["Public IP"].nunique(),
                         "First": g["DateTime"].min(), "Last": g["DateTime"].max()}).reset_index()


@report(I, "IPDR_Hourly_Usage", "Hour-wise Internet Usage")
def r_ip_hour(cd):
    d = ipdr(cd)
    if not len(d):
        return empty()
    t = d.dropna(subset=["Hour"]).pivot_table(index="Hour", columns="Target", values="Record ID", aggfunc="count", fill_value=0)
    return t.reset_index()


@report(I, "IPDR_Sessions", "IPDR Sessions (one row per session)")
def r_ip_sessions(cd):
    d = ipdr(cd)
    if not len(d):
        return empty()
    g = d.groupby(["Target", "_skey"])
    t = pd.DataFrame({"Session Start": g["Session Start"].min(), "Last Record": g["DateTime"].max(),
                      "Public IP": g["Public IP"].first(), "Records": g.size(),
                      "Data (MB)": (g["Session Volume (bytes)"].sum() / 1048576).round(3),
                      "Cell ID": g["Cell ID"].first(), "First Record ID": g["Record ID"].first()}).reset_index()
    t["Duration (min)"] = ((t["Last Record"] - t["Session Start"]).dt.total_seconds() / 60).round(1)
    return t.drop(columns="_skey").sort_values("Session Start")


@report(I, "IPDR_Long_Sessions", "Long Internet Sessions (more than 60 minutes)")
def r_ip_long(cd):
    t = r_ip_sessions(cd)
    return t[t["Duration (min)"] > 60].sort_values("Duration (min)", ascending=False) if len(t) else empty()


@report(I, "IPDR_Night_Usage", "Night Internet Usage")
def r_ip_night(cd):
    d = ipdr(cd)
    return iview(d[d["Night"]]) if len(d) else empty()


@report(I, "IP_Version_Summary", "IPv4 / IPv6 Summary")
def r_ipver(cd):
    d = ipdr(cd)
    if not len(d):
        return empty()
    x = d.copy()
    x["IP Version"] = x["Public IP"].map(lambda v: "IPv6" if ":" in str(v) else ("IPv4" if v else "Not given"))
    return x.groupby(["Target", "IP Version"]).size().rename("Records").reset_index()


@report(I, "APN_Network_Summary", "APN / Network Type Summary")
def r_apn(cd):
    d = ipdr(cd)
    if not len(d):
        return empty()
    return d.groupby(["Target", "APN", "RAT"]).size().rename("Records").reset_index().sort_values("Records", ascending=False)


@report(I, "Common_Public_IP", "Public IP Shared by Multiple Targets")
def r_common_ip(cd):
    d = ipdr(cd)
    if not len(d):
        return empty()
    x = d[d["Public IP"] != ""].groupby("Public IP")["Target"].agg(lambda s: sorted(set(s)))
    rows = [{"Public IP": ip, "Linked Targets": len(t), "Targets": ", ".join(t)} for ip, t in x.items() if len(t) >= 2]
    return pd.DataFrame(rows) if rows else empty()


@report(I, "Common_Destination_IP", "Destination IP Used by Multiple Targets")
def r_common_dip(cd):
    d = ipdr(cd)
    if not len(d):
        return empty()
    x = d[d["Dest IP"] != ""].groupby("Dest IP")["Target"].agg(lambda s: sorted(set(s)))
    rows = [{"Dest IP": ip, "Linked Targets": len(t), "Targets": ", ".join(t), "Likely Service": app_of(ip)}
            for ip, t in x.items() if len(t) >= 2]
    return pd.DataFrame(rows) if rows else empty()


# ======================================================================================
# 3. IMEI ANALYSIS
# ======================================================================================
M = "IMEI Analysis"


def all_records(cd):
    parts = [x for x in (cd.cdr, cd.ipdr, cd.dump) if len(x)]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


@report(M, "IMEI_Mapping", "IMEI to Mobile Number Mapping")
def r_imei_map(cd):
    a = all_records(cd)
    if not need(a, "IMEI"):
        return empty()
    x = a[a["IMEI"] != ""]
    g = x.groupby(["IMEI", "Mobile"])
    t = pd.DataFrame({"Records": g.size(), "First Seen": g["DateTime"].min(), "Last Seen": g["DateTime"].max(),
                      "Targets": g["Target"].agg(lambda s: ", ".join(sorted(set(s)))),
                      "Datasets": g["Dataset"].agg(lambda s: ", ".join(sorted(set(s))))}).reset_index()
    t["TAC (model code)"] = t["IMEI"].str[:8]
    return t.sort_values(["IMEI", "First Seen"])


@report(M, "Common_IMEI", "IMEI Used by Multiple Targets")
def r_common_imei(cd):
    a = all_records(cd)
    if not need(a, "IMEI"):
        return empty()
    x = a[a["IMEI"] != ""].groupby("IMEI")["Target"].agg(lambda s: sorted(set(s)))
    rows = [{"IMEI": i, "Linked Targets": len(t), "Targets": ", ".join(t)} for i, t in x.items() if len(t) >= 2]
    return pd.DataFrame(rows) if rows else empty()


@report(M, "IMEI_Change_Timeline", "Handset (IMEI) Change Timeline")
def r_imei_change(cd):
    a = all_records(cd)
    if not need(a, "IMEI"):
        return empty()
    rows = []
    for (t, m), x in a[(a["IMEI"] != "") & a["DateTime"].notna()].sort_values("DateTime").groupby(["Target", "Mobile"]):
        prev = x["IMEI"].shift()
        ch = x[(x["IMEI"] != prev) & prev.notna()]
        for (_, r), p in zip(ch.iterrows(), prev[ch.index]):
            rows.append({"Target": t, "Mobile": m, "Changed At": r["DateTime"], "Old IMEI": p, "New IMEI": r["IMEI"],
                         "Record ID": r["Record ID"], "Source File": r["Source File"], "Source Row": r["Source Row"]})
    return pd.DataFrame(rows) if rows else empty()


@report(M, "Multi_SIM_Handsets", "Handsets Used with More Than One Number")
def r_multisim(cd):
    a = all_records(cd)
    if not need(a, "IMEI"):
        return empty()
    x = a[(a["IMEI"] != "") & (a["Mobile"] != "")].groupby("IMEI")["Mobile"].agg(lambda s: sorted(set(s)))
    rows = [{"IMEI": i, "Numbers Used": len(n), "Mobile Numbers": ", ".join(n)} for i, n in x.items() if len(n) >= 2]
    return pd.DataFrame(rows) if rows else empty()


@report(M, "Multi_Handset_Numbers", "Numbers Used in More Than One Handset")
def r_multihandset(cd):
    a = all_records(cd)
    if not need(a, "IMEI"):
        return empty()
    x = a[(a["IMEI"] != "") & (a["Mobile"] != "")].groupby("Mobile")["IMEI"].agg(lambda s: sorted(set(s)))
    rows = [{"Mobile": m, "Handsets": len(i), "IMEIs": ", ".join(i)} for m, i in x.items() if len(i) >= 2]
    return pd.DataFrame(rows) if rows else empty()


@report(M, "IMSI_Mapping", "IMSI (SIM) to Mobile Number Mapping")
def r_imsi(cd):
    a = all_records(cd)
    if not need(a, "IMSI"):
        return empty()
    x = a[a["IMSI"] != ""]
    g = x.groupby(["IMSI", "Mobile"])
    t = pd.DataFrame({"Records": g.size(), "First Seen": g["DateTime"].min(), "Last Seen": g["DateTime"].max(),
                      "IMEIs": g["IMEI"].agg(lambda s: ", ".join(sorted(set(s) - {""})))}).reset_index()
    t["MCC-MNC"] = t["IMSI"].str[:5]
    return t


@report(M, "IMSI_Change", "SIM (IMSI) Change for the Same Number")
def r_imsi_change(cd):
    a = all_records(cd)
    if not need(a, "IMSI"):
        return empty()
    x = a[(a["IMSI"] != "") & (a["Mobile"] != "")].groupby("Mobile")["IMSI"].agg(lambda s: sorted(set(s)))
    rows = [{"Mobile": m, "SIMs (IMSI)": len(i), "IMSIs": ", ".join(i)} for m, i in x.items() if len(i) >= 2]
    return pd.DataFrame(rows) if rows else empty()


@report(M, "Handset_Model_TAC", "Handset Model Codes (TAC)")
def r_tac(cd):
    a = all_records(cd)
    if not need(a, "IMEI"):
        return empty()
    x = a[a["IMEI"].str.len() >= 8].copy()
    x["TAC"] = x["IMEI"].str[:8]
    g = x.groupby("TAC")
    return pd.DataFrame({"Records": g.size(), "IMEIs": g["IMEI"].nunique(),
                         "Mobile Numbers": g["Mobile"].agg(lambda s: ", ".join(sorted(set(s) - {""})[:20]))}).reset_index()


def luhn_ok(imei):
    s = re.sub(r"\D", "", str(imei))[:15]
    if len(s) < 15:
        return None
    tot = 0
    for i, ch in enumerate(s[:14]):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            d = d - 9 if d > 9 else d
        tot += d
    return (10 - tot % 10) % 10 == int(s[14])


@report(M, "IMEI_Validity_Check", "IMEI Check-Digit (Luhn) Validity")
def r_luhn(cd):
    a = all_records(cd)
    if not need(a, "IMEI"):
        return empty()
    u = sorted(set(a.loc[a["IMEI"] != "", "IMEI"]))
    rows = []
    for i in u:
        ok = luhn_ok(i)
        rows.append({"IMEI": i, "Length": len(i), "Check Digit Valid": "Yes" if ok else ("No" if ok is False else "Not 15 digits"),
                     "Note": "Operators often send 14 digits + '0'; a 'No' may only mean the last digit was replaced" if ok is False else ""})
    return pd.DataFrame(rows)


# ======================================================================================
# 4. CELL ID ANALYSIS
# ======================================================================================
CI = "Cell ID Analysis"


@report(CI, "Cell_ID", "Cell ID Summary (Max Location)")
def r_cell(cd):
    if not need(cd.cdr, "Cell ID"):
        return empty()
    x = cd.cdr[cd.cdr["Cell ID"] != ""].copy()
    med = _media(x)
    d = x["Direction"].astype(str).str.upper()
    o, i = d == "OUT", d == "IN"
    cats = {"Voice Out": (med == "Voice") & o, "Voice In": (med == "Voice") & i,
            "Video Out": (med == "Video") & o, "Video In": (med == "Video") & i,
            "SMS Out": (med == "SMS") & o, "SMS In": (med == "SMS") & i}
    for k, m in cats.items():
        x["_" + k] = m.astype(int)
    known = pd.concat(list(cats.values()), axis=1).any(axis=1)
    x["_other"] = (~known).astype(int)
    x["_min"] = x["Duration (sec)"].where(med.isin(["Voice", "Video"]), 0) / 60
    x["_ct"] = x["Call Type"].astype(str).str.strip().replace("", "(blank)")
    g = x.groupby(["Target", "Cell ID"])
    t = pd.DataFrame({"Records": g.size(), **{k: g["_" + k].sum() for k in cats},
                      "Data / Other": g["_other"].sum(), "Call Minutes": g["_min"].sum().round(1),
                      "Call Types (operator code: count)": g["_ct"].agg(
                          lambda s: ", ".join(f"{k}: {v}" for k, v in s.value_counts().items())),
                      "Night Records": g["Night"].sum(), "Active Days": g["Date"].nunique(),
                      "First Seen": g["DateTime"].min(), "Last Seen": g["DateTime"].max()}).reset_index()
    return with_addr(t, cd).sort_values(["Target", "Records"], ascending=[True, False])


@report(CI, "Cell_ID_Daywise", "Cell ID Day-wise")
def r_cell_day(cd):
    if not need(cd.cdr, "Cell ID"):
        return empty()
    x = cd.cdr[(cd.cdr["Cell ID"] != "") & cd.cdr["DateTime"].notna()]
    g = x.groupby(["Target", "Date", "Cell ID"])
    t = pd.DataFrame({"Records": g.size(), "First": g["DateTime"].min(), "Last": g["DateTime"].max()}).reset_index()
    return with_addr(t, cd)


@report(CI, "Night_Cell_ID", "Night Cell IDs (probable residence)")
def r_cell_night(cd):
    if not need(cd.cdr, "Cell ID"):
        return empty()
    x = cd.cdr[(cd.cdr["Cell ID"] != "") & cd.cdr["Night"]]
    g = x.groupby(["Target", "Cell ID"])
    t = pd.DataFrame({"Night Records": g.size(), "Nights": g["Date"].nunique(),
                      "First": g["DateTime"].min(), "Last": g["DateTime"].max()}).reset_index()
    return with_addr(t, cd).sort_values(["Target", "Night Records"], ascending=[True, False])


@report(CI, "Cell_Change_Count", "Tower Changes per Day")
def r_cell_changes(cd):
    if not need(cd.cdr, "Cell ID"):
        return empty()
    rows = []
    for (t, d), x in cd.cdr[(cd.cdr["Cell ID"] != "") & cd.cdr["DateTime"].notna()].groupby(["Target", "Date"]):
        s = x["Cell ID"]
        rows.append({"Target": t, "Date": d, "Records": len(x), "Unique Towers": s.nunique(),
                     "Tower Changes": int((s != s.shift()).sum() - 1)})
    return pd.DataFrame(rows).sort_values("Tower Changes", ascending=False) if rows else empty()


@report(CI, "Rare_Cell_IDs", "Rarely Used Cell IDs (seen on only one day)")
def r_rare(cd):
    t = r_cell(cd)
    return t[t["Active Days"] == 1] if len(t) else empty()


@report(CI, "Cell_ID_Database_Match", "Cell ID Database Match (tower address, lat/long, operator, circle)",
        "Every Cell ID in this case looked up in the CDR Pro Cell ID Database.")
def r_celldb(cd):
    a = all_records(cd)
    if not need(a, "Cell ID"):
        return empty()
    x = a[a["Cell ID"] != ""]
    g = x.groupby("Cell ID")
    t = pd.DataFrame({"Records": g.size(), "Targets": g["Target"].agg(lambda s: ", ".join(sorted(set(s)))),
                      "First Seen": g["DateTime"].min(), "Last Seen": g["DateTime"].max()}).reset_index()
    t["Operator File Address"] = t["Cell ID"].map(lambda c: cd.loc.get(c, ("", ""))[0] if c in cd.own_addr else "")
    loc_cols = ("Tower Address", "Tower Latitude", "Tower Longitude", "Azimuth", "Cell DB File")
    for k in ["MCC-MNC", "LAC", "CID"] + TOWER_COLS + ["Match", "Cell DB File"]:
        t[k] = t["Cell ID"].map(lambda c: "" if (k in loc_cols and c in cd.own_addr)
                                else (cd.cellinfo.get(c) or {}).get(k, ""))
    t.loc[t["Cell ID"].isin(cd.own_addr), "Match"] = "Not applied - address given in operator file"
    t["Google Maps"] = [gmap(f"{a}/{b}") if a not in ("", None) else "" for a, b in zip(t["Tower Latitude"], t["Tower Longitude"])]
    return t.sort_values("Records", ascending=False)


@report(CI, "Unmatched_Cell_IDs", "Cell IDs Not Found in the Cell ID Database")
def r_cell_unmatched(cd):
    t = r_celldb(cd)
    return t[t["Match"].astype(str).str.startswith("Not found")] if len(t) else empty()


@report(CI, "First_Last_Cell_Mismatch", "Calls Where the Tower Changed During the Call")
def r_cellmove(cd):
    c = calls(cd)
    if not need(c, "Last Cell ID"):
        return empty()
    return view(c[(c["Last Cell ID"] != "") & (c["Cell ID"] != "") & (c["Cell ID"] != c["Last Cell ID"])])


# ======================================================================================
# 5. TOWER ANALYSIS (by tower location; works across operators)
# ======================================================================================
T = "Tower Analysis"


def with_llkey(df):
    x = df[df["Lat/Long"] != ""].copy()
    x["Location Key (~100 m)"] = x["Lat/Long"].map(ll_key)
    return x[x["Location Key (~100 m)"] != ""]


@report(T, "Tower_Analysis", "Tower Location Analysis (~100 m grid)")
def r_tower(cd):
    if not need(cd.cdr, "Lat/Long"):
        return empty()
    x = with_llkey(cd.cdr)
    if not len(x):
        return empty()
    g = x.groupby(["Target", "Location Key (~100 m)"])
    t = pd.DataFrame({"Records": g.size(), "Cell IDs": g["Cell ID"].nunique(), "Night Records": g["Night"].sum(),
                      "Active Days": g["Date"].nunique(), "First Seen": g["DateTime"].min(),
                      "Last Seen": g["DateTime"].max(),
                      "Address": g["Address"].agg(lambda s: s[s != ""].mode().iat[0] if (s != "").any() else "")}).reset_index()
    t["Google Maps"] = t["Location Key (~100 m)"].map(lambda k: gmap(k))
    return t.sort_values(["Target", "Records"], ascending=[True, False])


@report(T, "Common_Tower", "Tower (Cell ID) Used by Multiple Targets")
def r_common_tower(cd):
    a = all_records(cd)
    if not need(a, "Cell ID"):
        return empty()
    x = a[a["Cell ID"] != ""].groupby("Cell ID")["Target"].agg(lambda s: dict(Counter(s)))
    rows = [{"Cell ID": c, "Linked Targets": len(m), "Total Records": sum(m.values()),
             "Targets (records)": "; ".join(f"{k} ({v})" for k, v in sorted(m.items(), key=lambda z: -z[1]))}
            for c, m in x.items() if len(m) >= 2]
    return with_addr(pd.DataFrame(rows), cd).sort_values("Linked Targets", ascending=False) if rows else empty()


@report(T, "Home_Location", "Probable Home Location (most used night tower)")
def r_home(cd):
    t = r_cell_night(cd)
    return t.groupby("Target").head(3) if len(t) else empty()


@report(T, "Work_Location", "Probable Work / Day Location (weekday 10:00-18:00)")
def r_work(cd):
    if not need(cd.cdr, "Cell ID"):
        return empty()
    x = cd.cdr[(cd.cdr["Cell ID"] != "") & cd.cdr["Hour"].between(10, 17) & (cd.cdr["DateTime"].dt.dayofweek < 5)]
    g = x.groupby(["Target", "Cell ID"])
    t = pd.DataFrame({"Day Records": g.size(), "Days": g["Date"].nunique()}).reset_index()
    t = with_addr(t, cd).sort_values(["Target", "Day Records"], ascending=[True, False])
    return t.groupby("Target").head(3)


@report(T, "Tower_Transitions", "Tower-to-Tower Movements (most frequent)")
def r_transitions(cd):
    if not need(cd.cdr, "Cell ID"):
        return empty()
    rows = Counter()
    for t, x in cd.cdr[(cd.cdr["Cell ID"] != "") & cd.cdr["DateTime"].notna()].groupby("Target"):
        s = list(x["Cell ID"])
        for a, b in zip(s, s[1:]):
            if a != b:
                rows[(t, a, b)] += 1
    if not rows:
        return empty()
    t = pd.DataFrame([{"Target": k[0], "From Cell": k[1], "To Cell": k[2], "Times": v} for k, v in rows.items()])
    t["From Address"] = t["From Cell"].map(lambda c: cd.loc.get(c, ("", ""))[0] or cd.loc.get(c, ("", ""))[1])
    t["To Address"] = t["To Cell"].map(lambda c: cd.loc.get(c, ("", ""))[0] or cd.loc.get(c, ("", ""))[1])
    return t.sort_values("Times", ascending=False)


@report(T, "Tower_Hourly_Presence", "Most Used Tower for Each Hour of the Day")
def r_tower_hour(cd):
    if not need(cd.cdr, "Cell ID"):
        return empty()
    x = cd.cdr[(cd.cdr["Cell ID"] != "") & cd.cdr["Hour"].notna()]
    g = x.groupby(["Target", "Hour", "Cell ID"]).size().rename("Records").reset_index()
    g = g.sort_values("Records", ascending=False).groupby(["Target", "Hour"]).head(1).sort_values(["Target", "Hour"])
    return with_addr(g, cd)


# ======================================================================================
# 6. MULTI-CDR LINK ANALYSIS
# ======================================================================================
L = "Multi-CDR Link Analysis"


@report(L, "Common_Numbers", "Common Numbers (contacted by 2 or more targets)")
def r_common_numbers(cd):
    t = r_bprofile(cd)
    if not len(t):
        return empty()
    t = t[t["Linked Targets"] >= 2].copy()
    t["_m"] = t["Number Type"] == "Mobile"
    return t.sort_values(["_m", "Linked Targets", "Total Records"], ascending=False).drop(columns="_m")


@report(L, "Target_to_Target", "Direct Contact Between Targets")
def r_t2t(cd):
    if not len(cd.cdr):
        return empty()
    x = cd.cdr[cd.cdr["B Party"].isin(cd.target_numbers) & (cd.cdr["B Party"] != cd.cdr["Mobile"])]
    return view(x) if len(x) else empty()


@report(L, "Link_Analysis", "Link Analysis (Target - Contact edges with weight)")
def r_links(cd):
    t = contacts(cd)
    if not len(t):
        return empty()
    t = t[is_mobile(t["B Party"])].copy()
    lt = t.groupby("B Party")["Target"].nunique()
    t["Contact Linked Targets"] = t["B Party"].map(lt)
    t["Link Weight"] = (t["Total"] + t["Total Duration (min)"] / 2 + t["Night Contacts"] * 2 +
                        (t["Contact Linked Targets"] - 1) * 10).round(1)
    t["Contact Is Target"] = ["Yes" if b in cd.target_numbers else "" for b in t["B Party"]]
    return t[["Target", "B Party", "Total", "Total Duration (min)", "Night Contacts", "Active Days",
              "Contact Linked Targets", "Contact Is Target", "Link Weight", "First Contact", "Last Contact"]] \
        .sort_values("Link Weight", ascending=False)


@report(L, "Communication_Clusters", "Communication Clusters (targets connected directly or via common contacts)")
def r_clusters(cd):
    t = contacts(cd)
    if not len(t):
        return empty()
    t = t[is_mobile(t["B Party"])]
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        parent[find(a)] = find(b)

    link_numbers = defaultdict(set)
    for b, grp in t.groupby("B Party"):
        tg = sorted(set(grp["Target"]))
        if b in cd.target_numbers:
            tg = sorted(set(tg) | {b})
        if len(tg) >= 2:
            for o in tg[1:]:
                union(tg[0], o)
            link_numbers[frozenset(tg)].add(b)
    for tt in cd.targets:
        find(tt)
    groups = defaultdict(list)
    for tt in list(parent):
        groups[find(tt)].append(tt)
    rows = []
    for i, (root, mem) in enumerate(sorted(groups.items(), key=lambda z: -len(z[1])), 1):
        links = sorted({n for k, v in link_numbers.items() if k & set(mem) for n in v})
        rows.append({"Cluster": i, "Members": len(mem), "Targets / Numbers": ", ".join(sorted(mem)),
                     "Linking Numbers": ", ".join(links[:50]), "Linking Numbers Count": len(links)})
    return pd.DataFrame(rows)


@report(L, "Common_Contacts_Matrix", "Shared Contacts Matrix (target x target)")
def r_matrix(cd):
    t = contacts(cd)
    if not len(t) or len(cd.targets) < 2:
        return empty()
    sets = {k: set(v[is_mobile(v["B Party"])]["B Party"]) for k, v in t.groupby("Target")}
    tg = sorted(sets)
    return pd.DataFrame([{"Target": a, **{b: (len(sets[a] & sets[b]) if a != b else len(sets[a])) for b in tg}} for a in tg])


@report(L, "Bridge_Numbers", "Bridge Numbers (linked to 3 or more targets)")
def r_bridge(cd):
    t = r_common_numbers(cd)
    return t[t["Linked Targets"] >= 3] if len(t) else empty()


@report(L, "Same_Time_Contact", "Same Contact Called by Different Targets within 10 Minutes")
def r_sametime(cd):
    if not len(cd.cdr) or len(cd.targets) < 2:
        return empty()
    x = cd.cdr[is_mobile(cd.cdr["B Party"]) & cd.cdr["DateTime"].notna()].sort_values("DateTime")
    rows = []
    w = pd.Timedelta(minutes=10)
    for b, grp in x.groupby("B Party"):
        if grp["Target"].nunique() < 2:
            continue
        lst = list(zip(grp["DateTime"], grp["Target"], grp["Record ID"]))
        for i in range(len(lst)):
            for j in range(i + 1, len(lst)):
                if lst[j][0] - lst[i][0] > w:
                    break
                if lst[j][1] != lst[i][1]:
                    rows.append({"Common Contact": b, "Target 1": lst[i][1], "Time 1": lst[i][0], "Record 1": lst[i][2],
                                 "Target 2": lst[j][1], "Time 2": lst[j][0], "Record 2": lst[j][2],
                                 "Difference (min)": round((lst[j][0] - lst[i][0]).total_seconds() / 60, 1)})
    return pd.DataFrame(rows) if rows else empty()


@report(L, "Call_Chain", "Call Chains (target A contacts target B, B then contacts others within 15 min)")
def r_chain(cd):
    if not len(cd.cdr):
        return empty()
    x = cd.cdr[cd.cdr["DateTime"].notna()]
    t2t = x[x["B Party"].isin(cd.target_numbers) & (x["B Party"] != x["Mobile"])]
    rows = []
    for _, r in t2t.iterrows():
        nxt = x[(x["Mobile"] == r["B Party"]) & (x["DateTime"] > r["DateTime"]) &
                (x["DateTime"] <= r["DateTime"] + pd.Timedelta(minutes=15)) & (x["B Party"] != r["Mobile"])]
        for _, n in nxt.head(5).iterrows():
            rows.append({"Step 1 From": r["Mobile"], "Step 1 To": r["B Party"], "Step 1 Time": r["DateTime"],
                         "Step 2 To": n["B Party"], "Step 2 Time": n["DateTime"], "Step 2 Kind": n["Kind"],
                         "Record 1": r["Record ID"], "Record 2": n["Record ID"]})
    return pd.DataFrame(rows).drop_duplicates() if rows else empty()


# ======================================================================================
# 7. VOIP ANALYSIS   8. INTERNET CALLING ANALYSIS   (heuristic, based on IPDR ports / IP ranges)
# ======================================================================================
V = "VoIP Analysis"
N = "Internet Calling Analysis"
PORTS = {"5060": "SIP (VoIP)", "5061": "SIP-TLS (VoIP)", "3478": "STUN/TURN (WhatsApp / app calls)",
         "3479": "STUN/TURN", "3480": "STUN/TURN", "3481": "STUN/TURN", "19302": "Google STUN (Meet/Duo)",
         "19303": "Google STUN", "19305": "Google STUN", "19307": "Google STUN", "19309": "Google STUN",
         "4500": "IPsec NAT-T (VoWiFi / VPN)", "500": "IKE (VoWiFi / VPN)", "1194": "OpenVPN", "51820": "WireGuard VPN",
         "443": "HTTPS", "80": "HTTP", "5222": "XMPP / WhatsApp chat", "5223": "Apple push / chat", "53": "DNS",
         "853": "DNS over TLS", "993": "IMAP mail", "587": "SMTP mail", "8801": "Zoom", "8802": "Zoom"}
VOIP_PORTS = {"5060", "5061", "3478", "3479", "3480", "3481", "19302", "19303", "19305", "19307", "19309", "8801", "8802"}
APP_PREFIX = [("157.240.", "Meta (WhatsApp/Facebook/Instagram)"), ("31.13.", "Meta (WhatsApp/Facebook/Instagram)"),
              ("179.60.", "Meta (WhatsApp/Facebook/Instagram)"), ("57.144.", "Meta (WhatsApp/Facebook/Instagram)"),
              ("57.145.", "Meta (WhatsApp/Facebook/Instagram)"), ("102.132.", "Meta (WhatsApp/Facebook/Instagram)"),
              ("163.70.", "Meta (WhatsApp/Facebook/Instagram)"), ("129.134.", "Meta (WhatsApp/Facebook/Instagram)"), ("2a03:2880:", "Meta (WhatsApp/Facebook/Instagram)"),
              ("149.154.", "Telegram"), ("91.108.", "Telegram"), ("2001:67c:4e8:", "Telegram"), ("2001:b28:f23", "Telegram"),
              ("142.250.", "Google"), ("142.251.", "Google"), ("172.217.", "Google"), ("216.58.", "Google"),
              ("74.125.", "Google"), ("2404:6800:", "Google"), ("2001:4860:", "Google"), ("2607:f8b0:", "Google"),
              ("13.107.", "Microsoft (Teams/Skype)"), ("52.112.", "Microsoft (Teams/Skype)"),
              ("17.", "Apple (FaceTime/iMessage)"), ("2620:149:", "Apple"), ("170.114.", "Zoom"), ("3.7.35.", "Zoom")]


def app_of(ip):
    s = str(ip).lower()
    if ":face:b00c:" in s:
        return "Meta (WhatsApp/Facebook/Instagram)"
    for p, n in APP_PREFIX:
        if s.startswith(p):
            return n
    return ""


@report(V, "VoIP_Analysis", "VoIP / Real-time Call Sessions (SIP, STUN/TURN ports)")
def r_voip(cd):
    d = ipdr(cd)
    if not len(d):
        return empty()
    x = d[d["Dest Port"].astype(str).isin(VOIP_PORTS)].copy()
    x["Port Meaning"] = x["Dest Port"].map(lambda p: PORTS.get(str(p), ""))
    x["Likely Service"] = x["Dest IP"].map(app_of)
    return iview(x, ("Port Meaning", "Likely Service"))


@report(V, "VoIP_Daily_Summary", "VoIP Sessions Day-wise")
def r_voip_day(cd):
    x = r_voip(cd)
    if not len(x):
        return empty()
    g = x.groupby(["Target", x["DateTime"].dt.date])
    return pd.DataFrame({"Records": g.size(), "First": g["DateTime"].min(), "Last": g["DateTime"].max()}).reset_index() \
        .rename(columns={"DateTime": "Date"})


@report(V, "VoWiFi_Calls", "VoWiFi Calls (calls made over Wi-Fi, from CDR)")
def r_vowifi(cd):
    if not need(cd.cdr, "VoWiFi IP"):
        return empty()
    x = cd.cdr[cd.cdr["VoWiFi IP"] != ""]
    return view(x, ("VoWiFi IP", "VoWiFi Port"))


@report(V, "VoWiFi_IP_Summary", "VoWiFi IP Addresses")
def r_vowifi_ip(cd):
    x = r_vowifi(cd)
    if not len(x):
        return empty()
    g = x.groupby(["Target", "VoWiFi IP"])
    return pd.DataFrame({"Calls": g.size(), "First": g["DateTime"].min(), "Last": g["DateTime"].max()}).reset_index()


@report(V, "VPN_Usage", "Possible VPN / Tunnel Usage (IPDR ports 500, 4500, 1194, 51820)")
def r_vpn(cd):
    d = ipdr(cd)
    if not len(d):
        return empty()
    x = d[d["Dest Port"].astype(str).isin({"500", "4500", "1194", "51820"})].copy()
    x["Port Meaning"] = x["Dest Port"].map(lambda p: PORTS.get(str(p), ""))
    return iview(x, ("Port Meaning",))


@report(N, "Internet_Calling", "Internet Calling / Messaging App Sessions (by destination IP range)")
def r_netcall(cd):
    d = ipdr(cd)
    if not len(d):
        return empty()
    x = d.copy()
    x["Likely Service"] = x["Dest IP"].map(app_of)
    x = x[x["Likely Service"] != ""]
    x["Port Meaning"] = x["Dest Port"].map(lambda p: PORTS.get(str(p), ""))
    return iview(x, ("Likely Service", "Port Meaning"))


@report(N, "App_Wise_Usage", "App / Service-wise Internet Usage")
def r_appwise(cd):
    x = r_netcall(cd)
    if not len(x):
        return empty()
    g = x.groupby(["Target", "Likely Service"])
    return pd.DataFrame({"Records": g.size(), "First": g["DateTime"].min(), "Last": g["DateTime"].max(),
                         "Active Days": g["DateTime"].apply(lambda s: s.dt.date.nunique())}).reset_index() \
        .sort_values("Records", ascending=False)


@report(N, "Messaging_App_Timeline", "Messaging App Activity Timeline (hour-wise)")
def r_apptime(cd):
    x = r_netcall(cd)
    if not len(x):
        return empty()
    x = x[x["DateTime"].notna()]
    t = x.pivot_table(index=[x["Target"], x["DateTime"].dt.date.rename("Date"), x["DateTime"].dt.hour.rename("Hour")],
                      columns="Likely Service", values="Record ID", aggfunc="count", fill_value=0)
    return t.reset_index()


@report(N, "App_Calls_Night", "App Activity at Night")
def r_appnight(cd):
    x = r_netcall(cd)
    return x[x["DateTime"].dt.hour.isin(list(range(NIGHT_START, 24)) + list(range(0, NIGHT_END)))] if len(x) else empty()


# ======================================================================================
# 9. TOWER DUMP ANALYSIS
# ======================================================================================
D = "Tower Dump Analysis"


@report(D, "Tower_Dump", "Tower Dump - All Records")
def r_dump(cd):
    return view(cd.dump, ("Dataset",)) if len(cd.dump) else empty()


@report(D, "Tower_Dump_Numbers", "Tower Dump - Numbers by Frequency")
def r_dump_nums(cd):
    if not len(cd.dump):
        return empty()
    g = cd.dump[cd.dump["Mobile"] != ""].groupby("Mobile")
    t = pd.DataFrame({"Records": g.size(), "Dumps": g["Target"].nunique(), "First": g["DateTime"].min(),
                      "Last": g["DateTime"].max(), "IMEIs": g["IMEI"].agg(lambda s: ", ".join(sorted(set(s) - {""})[:5])),
                      "Roaming": g["Roaming"].agg(lambda s: ", ".join(sorted(set(s) - {""})[:5]))}).reset_index()
    return t.sort_values(["Dumps", "Records"], ascending=False)


@report(D, "Tower_Dump_Common", "Numbers Present in More Than One Tower Dump")
def r_dump_common(cd):
    t = r_dump_nums(cd)
    return t[t["Dumps"] >= 2] if len(t) else empty()


@report(D, "Tower_Dump_Target_Hits", "Targets / Their Contacts Found in Tower Dumps")
def r_dump_hits(cd):
    if not len(cd.dump):
        return empty()
    contacts_set = set(contacts(cd)["B Party"]) if len(contacts(cd)) else set()
    x = cd.dump[cd.dump["Mobile"].isin(cd.target_numbers | contacts_set)].copy()
    x["Match"] = ["Target" if m in cd.target_numbers else "Contact of a target" for m in x["Mobile"]]
    return view(x, ("Match",))


@report(D, "Tower_Dump_Outsiders", "Tower Dump - Out-of-Circle / Roaming Numbers")
def r_dump_out(cd):
    if not len(cd.dump):
        return empty()
    r = cd.dump["Roaming"]
    common = r[r != ""].mode()
    home = common.iat[0] if len(common) else ""
    return view(cd.dump[(r != "") & (r != home)])


# ======================================================================================
# 10. LOCATION INTELLIGENCE
# ======================================================================================
LI = "Location Intelligence"


@report(LI, "Location_Timeline", "Location Timeline (every tower change)")
def r_loc_timeline(cd):
    if not need(cd.cdr, "Cell ID"):
        return empty()
    out = []
    for t, x in cd.cdr[(cd.cdr["Cell ID"] != "") & cd.cdr["DateTime"].notna()].groupby("Target"):
        out.append(x[x["Cell ID"] != x["Cell ID"].shift()][["Record ID", "Target", "DateTime", "Cell ID", "B Party",
                                                             "Kind", "Direction", "Source File", "Source Row"]])
    return with_addr(pd.concat(out), cd) if out else empty()


@report(LI, "Movement_Path", "Movement Path with Distance (km)")
def r_path(cd):
    t = r_loc_timeline(cd)
    if not len(t):
        return empty()
    rows = []
    for tg, x in t.groupby("Target"):
        prev = None
        for _, r in x.iterrows():
            p = parse_ll(r["Lat/Long"])
            dist = round(haversine(prev[0], p), 2) if (p and prev and prev[0]) else ""
            mins = round((r["DateTime"] - prev[1]).total_seconds() / 60, 1) if prev else ""
            speed = round(dist / (mins / 60), 1) if (dist != "" and mins not in ("", 0) and mins > 0) else ""
            rows.append({"Target": tg, "DateTime": r["DateTime"], "Cell ID": r["Cell ID"], "Address": r["Address"],
                         "Lat/Long": r["Lat/Long"], "Distance from Previous (km)": dist,
                         "Minutes from Previous": mins, "Implied Speed (km/h)": speed,
                         "Google Maps": r["Google Maps"], "Record ID": r["Record ID"]})
            if p:
                prev = (p, r["DateTime"])
            elif prev:
                prev = (prev[0], r["DateTime"])
    return pd.DataFrame(rows)


@report(LI, "Daily_Travel_Distance", "Approximate Distance Travelled per Day (km)")
def r_travel(cd):
    p = r_path(cd)
    if not len(p):
        return empty()
    p = p[p["Distance from Previous (km)"] != ""].copy()
    if not len(p):
        return empty()
    p["Date"] = p["DateTime"].dt.date
    p["d"] = p["Distance from Previous (km)"].astype(float)
    g = p.groupby(["Target", "Date"])
    return pd.DataFrame({"Distance (km)": g["d"].sum().round(1), "Moves": g.size()}).reset_index() \
        .sort_values("Distance (km)", ascending=False)


@report(LI, "Impossible_Travel", "Unusual Jumps (implied speed above 150 km/h)")
def r_jumps(cd):
    p = r_path(cd)
    if not len(p):
        return empty()
    p = p[p["Implied Speed (km/h)"] != ""]
    return p[p["Implied Speed (km/h)"].astype(float) > 150]


@report(LI, "Co_location", f"Co-location (two targets at the same place within {COLOC_MINUTES} minutes)")
def r_coloc(cd):
    if not len(cd.cdr) or len(cd.targets) < 2:
        return empty()
    x = cd.cdr[cd.cdr["DateTime"].notna()].copy()
    x["_k"] = [ll_key(l) or ("CELL " + c if c else "") for l, c in zip(x["Lat/Long"], x["Cell ID"])]
    x = x[x["_k"] != ""]
    cnt = x.groupby("_k")["Target"].nunique()
    x = x[x["_k"].isin(cnt[cnt >= 2].index)].sort_values("DateTime")
    rows, seen = [], set()
    w = pd.Timedelta(minutes=COLOC_MINUTES)
    for k, grp in x.groupby("_k"):
        lst = list(zip(grp["DateTime"], grp["Target"], grp["Record ID"], grp["Cell ID"]))
        j0 = 0
        for i in range(len(lst)):
            while lst[j0][0] < lst[i][0] - w:
                j0 += 1
            for j in range(j0, i):
                if lst[j][1] != lst[i][1]:
                    key = (k, lst[i][0].floor("15min"), tuple(sorted((lst[i][1], lst[j][1]))))
                    if key in seen:
                        continue
                    seen.add(key)
                    rows.append({"Place": k, "Target 1": lst[j][1], "Time 1": lst[j][0], "Cell 1": lst[j][3],
                                 "Record 1": lst[j][2], "Target 2": lst[i][1], "Time 2": lst[i][0], "Cell 2": lst[i][3],
                                 "Record 2": lst[i][2], "Difference (min)": round((lst[i][0] - lst[j][0]).total_seconds() / 60, 1)})
    if not rows:
        return empty()
    t = pd.DataFrame(rows).sort_values("Time 2")
    t["Address"] = t["Cell 2"].map(lambda c: cd.loc.get(c, ("", ""))[0])
    t["Google Maps"] = t["Place"].map(lambda k: gmap(k) if not str(k).startswith("CELL") else "")
    return t


@report(LI, "Common_Location", "Common Location (Lat/Long ~100 m, across operators)")
def r_common_loc(cd):
    if not need(cd.cdr, "Lat/Long"):
        return empty()
    x = with_llkey(cd.cdr)
    if not len(x):
        return empty()
    g = x.groupby("Location Key (~100 m)")["Target"].agg(lambda s: dict(Counter(s)))
    rows = [{"Location (~100 m)": k, "Linked Targets": len(m), "Total Records": sum(m.values()),
             "Targets (records)": "; ".join(f"{a} ({c})" for a, c in sorted(m.items(), key=lambda z: -z[1])),
             "Google Maps": gmap(k)} for k, m in g.items() if len(m) >= 2]
    return pd.DataFrame(rows).sort_values("Linked Targets", ascending=False) if rows else empty()


@report(LI, "Location_Clusters", "Location Clusters (~1 km areas)")
def r_loc_clusters(cd):
    if not need(cd.cdr, "Lat/Long"):
        return empty()
    x = cd.cdr[cd.cdr["Lat/Long"] != ""].copy()
    pp = x["Lat/Long"].map(parse_ll)
    x = x[pp.notna()]
    if not len(x):
        return empty()
    x["Area (~1 km)"] = [f"{round(p[0], 2)}/{round(p[1], 2)}" for p in pp[pp.notna()]]
    g = x.groupby(["Target", "Area (~1 km)"])
    t = pd.DataFrame({"Records": g.size(), "Towers": g["Cell ID"].nunique(), "Days": g["Date"].nunique(),
                      "Night Records": g["Night"].sum()}).reset_index()
    t["Google Maps"] = t["Area (~1 km)"].map(gmap)
    return t.sort_values(["Target", "Records"], ascending=[True, False])


@report(LI, "Roaming_Movement", "Movement Across Circles / States")
def r_roam_move(cd):
    if not need(cd.cdr, "Roaming"):
        return empty()
    out = []
    for t, x in cd.cdr[(cd.cdr["Roaming"] != "") & cd.cdr["DateTime"].notna()].groupby("Target"):
        out.append(x[x["Roaming"] != x["Roaming"].shift()][["Record ID", "Target", "DateTime", "Roaming", "Cell ID"]])
    return pd.concat(out) if out else empty()


# ======================================================================================
# 11. TIMELINE ANALYSIS
# ======================================================================================
TL = "Timeline Analysis"


@report(TL, "Master_Timeline", "Master Timeline (all targets, all datasets, chronological)")
def r_master(cd):
    a = all_records(cd)
    if not len(a):
        return empty()
    cols = ["Record ID", "DateTime", "Dataset", "Target", "Mobile", "B Party", "Kind", "Direction", "Duration (sec)",
            "Public IP", "Dest IP", "Cell ID", "Lat/Long", "IMEI", "Source File", "Source Row"]
    return a.sort_values("DateTime", kind="stable")[[c for c in cols if c in a]]


@report(TL, "Target_Contact_Timeline", "Timeline of Contacts Between Targets")
def r_t2t_tl(cd):
    t = r_t2t(cd)
    return t.sort_values("DateTime") if len(t) else empty()


@report(TL, "Daily_Summary_Timeline", "Daily Summary - all targets side by side")
def r_daily_tl(cd):
    if not len(cd.cdr):
        return empty()
    return cd.cdr[cd.cdr["DateTime"].notna()].pivot_table(index="Date", columns="Target", values="Record ID",
                                                         aggfunc="count", fill_value=0).reset_index()


@report(TL, "Handset_SIM_Timeline", "Handset and SIM Timeline")
def r_hs_tl(cd):
    a = all_records(cd)
    if not need(a, "IMEI"):
        return empty()
    x = a[(a["IMEI"] != "") | (a["IMSI"] != "")]
    g = x.groupby(["Target", "Mobile", "IMEI", "IMSI"])
    return pd.DataFrame({"Records": g.size(), "From": g["DateTime"].min(), "To": g["DateTime"].max()}).reset_index() \
        .sort_values(["Target", "From"])


@report(TL, "First_Last_Contact_Timeline", "First and Last Contact with Each Number")
def r_flc(cd):
    t = contacts(cd)
    return t[["Target", "B Party", "First Contact", "Last Contact", "Total", "Active Days"]].sort_values("First Contact") if len(t) else empty()


@report(TL, "Event_Window_Activity", "Activity Around Key Events (first/last record of each day, +/- 30 min)")
def r_event(cd):
    if not len(cd.cdr):
        return empty()
    x = cd.cdr[cd.cdr["DateTime"].notna()]
    out = []
    for t, grp in x.groupby("Target"):
        grp = grp.sort_values("DateTime")
        start = grp.groupby("Date")["DateTime"].min()
        for d, s in start.items():
            w = grp[(grp["DateTime"] >= s) & (grp["DateTime"] <= s + pd.Timedelta(minutes=30))]
            out.append(w.assign(**{"Event": "Day start", "Event Day": d}))
    t = pd.concat(out) if out else pd.DataFrame()
    return view(t, ("Event", "Event Day")) if len(t) else empty()


# ======================================================================================
# 12. AI INVESTIGATION REPORTS (rule-based automated insights, no external AI service)
# ======================================================================================
A = "AI Investigation Reports"


def target_features(cd):
    if "features" in cd.cache:
        return cd.cache["features"]
    rows = []
    ct = contacts(cd)
    cimei = r_common_imei(cd)
    coloc = r_coloc(cd) if len(cd.targets) >= 2 else pd.DataFrame()
    t2t = r_t2t(cd)
    for t, x in (cd.cdr.groupby("Target") if len(cd.cdr) else []):
        span = (x["DateTime"].max() - x["DateTime"].min()).days if x["DateTime"].notna().any() else 0
        c = ct[ct["Target"] == t] if len(ct) else pd.DataFrame()
        mob = c[is_mobile(c["B Party"])] if len(c) else c
        f = {"Target": t, "Records": len(x), "Active Span (days)": span,
             "Night Share %": round(100 * x["Night"].mean(), 1),
             "Unique IMEI": x.loc[x["IMEI"] != "", "IMEI"].nunique(),
             "Unique IMSI": x.loc[x["IMSI"] != "", "IMSI"].nunique(),
             "Mobile Contacts": len(mob),
             "One-way Contacts": int(((mob["Calls Out"] + mob["SMS Out"] == 0) | (mob["Calls In"] + mob["SMS In"] == 0)).sum()) if len(mob) else 0,
             "International Records": int((x["B Party"].str.match(r"^(00|\+)").fillna(False)).sum()),
             "Shared IMEI": int(cimei["Targets"].str.contains(str(t), regex=False).sum()) if len(cimei) else 0,
             "Contacts with Targets": int(((t2t["Target"] == t) | (t2t["B Party"] == t)).sum()) if len(t2t) else 0,
             "Co-location Events": int(((coloc["Target 1"] == t) | (coloc["Target 2"] == t)).sum()) if len(coloc) else 0,
             "Calls": int((x["Kind"] == "CALL").sum()), "SMS": int((x["Kind"] == "SMS").sum())}
        rows.append(f)
    cd.cache["features"] = pd.DataFrame(rows)
    return cd.cache["features"]


@report(A, "Risk_Score_Targets", "Target Risk Score (rule-based)")
def r_risk(cd):
    f = target_features(cd)
    if not len(f):
        return empty()
    f = f.copy()
    score, reasons = [], []
    for _, r in f.iterrows():
        s, why = 0, []
        if r["Active Span (days)"] <= 15 and r["Records"] > 50:
            s += 15; why.append("short-lived but busy number")
        if r["Night Share %"] >= 25:
            s += 15; why.append("high night activity")
        if r["Unique IMEI"] >= 2:
            s += 15; why.append("multiple handsets")
        if r["Unique IMSI"] >= 2:
            s += 10; why.append("SIM changed")
        if r["Shared IMEI"] > 0:
            s += 15; why.append("handset shared with another target")
        if r["Contacts with Targets"] > 0:
            s += 15; why.append("direct contact with other targets")
        if r["Co-location Events"] > 0:
            s += 10; why.append("co-located with other targets")
        if r["International Records"] > 0:
            s += 5; why.append("international contacts")
        if r["Mobile Contacts"] and r["One-way Contacts"] / max(1, r["Mobile Contacts"]) > 0.6:
            s += 5; why.append("mostly one-way contacts")
        score.append(min(100, s))
        reasons.append("; ".join(why))
    f.insert(1, "Risk Score (0-100)", score)
    f.insert(2, "Reasons", reasons)
    return f.sort_values("Risk Score (0-100)", ascending=False)


@report(A, "Key_Persons_Ranking", "Key Persons Ranking (most important contacts)")
def r_keypersons(cd):
    t = r_links(cd)
    if not len(t):
        return empty()
    g = t.groupby("B Party").agg(Targets=("Target", lambda s: ", ".join(sorted(set(s)))),
                                 Linked_Targets=("Target", "nunique"), Records=("Total", "sum"),
                                 Talk_Min=("Total Duration (min)", "sum"), Night=("Night Contacts", "sum"),
                                 Days=("Active Days", "max"), Score=("Link Weight", "sum")).reset_index()
    g.columns = ["Number", "Targets", "Linked Targets", "Records", "Talk Time (min)", "Night Contacts", "Max Active Days",
                 "Importance Score"]
    g["Is Target"] = ["Yes" if n in cd.target_numbers else "" for n in g["Number"]]
    return g.sort_values("Importance Score", ascending=False).head(300)


@report(A, "Suspicious_Patterns", "Suspicious Pattern Alerts")
def r_alerts(cd):
    rows = []

    def add(t, alert, detail, sheet):
        rows.append({"Target": t, "Alert": alert, "Detail": detail, "See Report": sheet})
    for _, r in (r_risk(cd).iterrows() if len(target_features(cd)) else []):
        if r["Unique IMEI"] >= 2:
            add(r["Target"], "Multiple handsets", f"{r['Unique IMEI']} IMEIs used", "Multi_Handset_Numbers")
        if r["Night Share %"] >= 25:
            add(r["Target"], "High night activity", f"{r['Night Share %']}% records at night", "Night_Calls")
        if r["Shared IMEI"]:
            add(r["Target"], "Shared handset", "Same IMEI used by another target", "Common_IMEI")
        if r["Contacts with Targets"]:
            add(r["Target"], "Linked target", f"{r['Contacts with Targets']} direct records with other targets", "Target_to_Target")
    b = r_burst(cd)
    for _, r in (b.head(50).iterrows() if len(b) else []):
        add(r["Target"], "Burst of calls", f"{r['Calls']} calls between {fmt(r['Start'])} and {fmt(r['End'])}", "Burst_Activity")
    j = r_jumps(cd)
    for _, r in (j.head(50).iterrows() if len(j) else []):
        add(r["Target"], "Unusual location jump", f"{r['Implied Speed (km/h)']} km/h at {fmt(r['DateTime'])}", "Impossible_Travel")
    g = r_gaps(cd)
    for _, r in (g[g["Gap (hours)"] >= 24].head(50).iterrows() if len(g) else []):
        add(r["Target"], "Phone silent 24h+", f"{r['Gap (hours)']} h from {fmt(r['Last Record Before Gap'])}", "Activity_Gaps")
    return pd.DataFrame(rows) if rows else empty()


@report(A, "Investigation_Summary", "Automated Investigation Summary (key findings)")
def r_summary(cd):
    rows = []

    def add(area, finding):
        rows.append({"Area": area, "Finding": finding})
    add("Case", f"{len(cd.targets)} CDR target(s); IPDR records: {len(cd.ipdr)}; tower-dump records: {len(cd.dump)}")
    add("Period", cd.period())
    ts = r_tsummary(cd)
    for _, r in (ts.iterrows() if len(ts) else []):
        add("Target " + str(r["Target"]), f"{r['Records']} records, {r['Unique Contacts']} contacts, "
                                         f"{r['Unique Towers']} towers, {r['Unique IMEI']} handset(s), "
                                         f"{fmt(r['First Record'])} to {fmt(r['Last Record'])}")
    h = r_home(cd)
    for t, x in (h.groupby("Target") if len(h) else []):
        r = x.iloc[0]
        add("Probable residence", f"{t}: {r['Cell ID']} {r['Address'] or r['Lat/Long']} ({r['Night Records']} night records)")
    cn = r_common_numbers(cd)
    if len(cn):
        m = cn[cn["Number Type"] == "Mobile"].head(10)
        if len(m):
            add("Common numbers", "; ".join(f"{a} ({b} targets)" for a, b in zip(m["B Party"], m["Linked Targets"])))
    t2 = r_t2t(cd)
    if len(t2):
        add("Direct links", f"{len(t2)} records between targets")
    co = r_coloc(cd) if len(cd.targets) >= 2 else pd.DataFrame()
    if len(co):
        add("Co-location", f"{len(co)} co-location events (see Co_location)")
    kp = r_keypersons(cd)
    if len(kp):
        add("Key persons", ", ".join(kp["Number"].head(10)))
    rk = r_risk(cd)
    if len(rk):
        add("Highest risk", f"{rk.iloc[0]['Target']} (score {rk.iloc[0]['Risk Score (0-100)']}): {rk.iloc[0]['Reasons']}")
    return pd.DataFrame(rows)


@report(A, "Recommended_Next_Steps", "Recommended Next Steps (automated)")
def r_next(cd):
    rows = []

    def add(p, step, why):
        rows.append({"Priority": p, "Action": step, "Reason": why})
    kp = r_keypersons(cd)
    if len(kp):
        top = [n for n in kp["Number"] if re.fullmatch(r"\d{10}", str(n)) and n not in cd.target_numbers][:10]
        if top:
            add("High", "Obtain CAF / subscriber details for: " + ", ".join(top), "Most important non-target contacts")
    im = r_multihandset(cd)
    if len(im):
        add("High", "Request IMEI-based CDR for: " + ", ".join(sorted({i for s in im["IMEIs"] for i in s.split(', ')})[:10]),
            "Numbers used in more than one handset")
    if len(cd.ipdr) == 0 and len(cd.targets):
        add("Medium", "Request IPDR for the targets", "No IPDR data in this case - needed for app / VoIP analysis")
    h = r_home(cd)
    if len(h):
        add("Medium", "Verify probable residence towers on the ground: " + ", ".join(h.groupby("Target").head(1)["Cell ID"]),
            "Most used night tower")
    if len(r_coloc(cd) if len(cd.targets) >= 2 else []):
        add("Medium", "Obtain tower dump for co-location towers / times", "Targets found together")
    add("Routine", "Verify every finding with the original operator records (Original Records sheets)", "Evidence integrity")
    return pd.DataFrame(rows)


@report(A, "Contact_Network_Roles", "Contact Network Roles (hub / bridge / leaf)")
def r_roles(cd):
    t = r_bprofile(cd)
    if not len(t):
        return empty()
    t = t[t["Number Type"] == "Mobile"].copy()
    t["Role"] = ["Bridge (links targets)" if l >= 2 else ("Hub (heavy contact)" if r >= 50 else "Leaf")
                 for l, r in zip(t["Linked Targets"], t["Total Records"])]
    return t[["B Party", "Role", "Linked Targets", "Total Records", "Talk Time (min)", "Night Records", "Targets"]] \
        .sort_values(["Linked Targets", "Total Records"], ascending=False)


# ======================================================================================
# INTERNET / APP CALLING BETWEEN TARGETS (from IPDR)
#   App calls are encrypted, so a call between two targets is inferred from:
#   Strong  - peer-to-peer: A's destination IP = B's public IP, or both reach the same relay/STUN IP
#             at the same time
#   Medium  - both in a call session (VoIP / STUN ports) of the same app at the same time
#   Weak    - only the time of the call sessions matches
# ======================================================================================
APP_CALL_GAP_SEC = 120          # records closer than this belong to the same call session
APP_CALL_MATCH_SEC = 90         # two targets' call sessions starting within this = same call


def _op_of_imsi(imsi):
    try:
        from telecom_celldb import operator_of
    except Exception:
        return ""
    s = str(imsi)
    return operator_of(s[:6] if s.startswith("4058") else s[:5]) if len(s) >= 5 else ""


def target_network(cd):
    """target -> (operator, MCC-MNC) from its IMSI"""
    if "tnet" in cd.cache:
        return cd.cache["tnet"]
    out = {}
    a = all_records(cd)
    if need(a, "IMSI"):
        for t, s in a[a["IMSI"] != ""].groupby("Target")["IMSI"]:
            imsi = s.mode().iat[0]
            mm = imsi[:6] if imsi.startswith("4058") else imsi[:5]
            out[t] = (_op_of_imsi(imsi), mm)
    cd.cache["tnet"] = out
    return out


def number_network(cd):
    """mobile number -> (operator, MCC-MNC) from IMSI of its own records; else operator from LRN"""
    if "nnet" in cd.cache:
        return cd.cache["nnet"]
    out = {}
    for df in (cd.cdr, cd.ipdr):
        if need(df, "Mobile", "IMSI"):
            x = df[(df["IMSI"] != "") & (df["Mobile"] != "")]
            for m, sr in x.groupby("Mobile")["IMSI"]:
                if m not in out:
                    imsi = sr.mode().iat[0]
                    out[m] = (_op_of_imsi(imsi), imsi[:6] if imsi.startswith("4058") else imsi[:5])
    if need(cd.cdr, "B Party", "LRN Operator"):
        x = cd.cdr[cd.cdr["LRN Operator"] != ""]
        for m, sr in x.groupby("B Party")["LRN Operator"]:
            if m not in out:
                out[m] = (str(sr.mode().iat[0]), "")
    cd.cache["nnet"] = out
    return out


def relation(cd, a, b):
    n = target_network(cd)
    nn = number_network(cd)
    oa, ma = n.get(a) or nn.get(a) or ("", "")
    ob, mb = n.get(b) or nn.get(b) or ("", "")
    op = "" if not (oa and ob) else ("Intra-operator" if oa == ob else "Inter-operator") + f" ({oa} - {ob})"
    ci = "" if not (ma and mb) else ("Intra-circle" if ma == mb else "Inter-circle") + f" ({ma} - {mb})"
    return op, ci


def app_call_events(cd):
    if "app_events" in cd.cache:
        return cd.cache["app_events"]
    d = ipdr(cd)
    ev = []
    if len(d):
        x = d[d["Dest Port"].astype(str).isin(VOIP_PORTS) & d["DateTime"].notna()].sort_values(["Target", "DateTime"])
        for t, g in x.groupby("Target"):
            cur = None
            for r in g.to_dict("records"):
                st = r["DateTime"]
                en = r.get("End DateTime") if pd.notna(r.get("End DateTime", pd.NaT)) else st
                if cur and (st - cur["_last"]).total_seconds() <= APP_CALL_GAP_SEC:
                    cur["_last"] = max(cur["_last"], st)
                    cur["End"] = max(cur["End"], en)
                    cur["Records"] += 1
                    cur["_dst"].add(r["Dest IP"])
                    cur["_pub"].add(r["Public IP"])
                    cur["_ports"].add(str(r["Dest Port"]))
                    cur["Last Record ID"] = r["Record ID"]
                else:
                    if cur:
                        ev.append(cur)
                    cur = {"Target": t, "Start": st, "End": en, "_last": st, "Records": 1,
                           "_dst": {r["Dest IP"]}, "_pub": {r["Public IP"]}, "_ports": {str(r["Dest Port"])},
                           "Cell ID": r["Cell ID"], "First Record ID": r["Record ID"], "Last Record ID": r["Record ID"]}
            if cur:
                ev.append(cur)
    for e in ev:
        c = Counter(x for x in (app_of(i) for i in e["_dst"]) if x)
        e["Service"] = c.most_common(1)[0][0] if c else "Unknown"
    cd.cache["app_events"] = ev
    return ev


def _ev_df(ev):
    rows = []
    for e in ev:
        rows.append({"Target": e["Target"], "Call Start": e["Start"], "Call End": e["End"],
                     "Duration (min)": round(max(0, (e["End"] - e["Start"]).total_seconds()) / 60, 1),
                     "Likely App / Service": e["Service"], "IPDR Records": e["Records"],
                     "Relay / Peer IPs": ", ".join(sorted(i for i in e["_dst"] if i))[:500],
                     "Own Public IPs": ", ".join(sorted(i for i in e["_pub"] if i))[:300],
                     "Ports": ", ".join(sorted(e["_ports"])), "Cell ID": e["Cell ID"],
                     "First Record ID": e["First Record ID"], "Last Record ID": e["Last Record ID"]})
    return pd.DataFrame(rows)


@report(V, "App_Call_Sessions", "Probable App / Internet Call Sessions (VoIP & STUN ports grouped into calls)",
        f"IPDR records on call ports (SIP / STUN / TURN) less than {APP_CALL_GAP_SEC} s apart are grouped into one call session.")
def r_app_sessions(cd):
    ev = app_call_events(cd)
    return _ev_df(ev).sort_values("Call Start") if ev else empty()


FLOW_TOL_SEC = 120


def flow_matches(cd):
    """one target's Destination IP:Port = another target's Source (public) IP:Port at the same time"""
    if "flows" in cd.cache:
        return cd.cache["flows"]
    d = ipdr(cd)
    res = pd.DataFrame()
    if len(d) and d["Target"].nunique() >= 2:
        d = d[d["DateTime"].notna()]
        end = d["End DateTime"].where(d["End DateTime"].notna(), d["DateTime"])
        sp = d["Public Port"].where(d["Public Port"] != "",
                                    d["Source Port"].where(d["Private IP"] == d["Public IP"], ""))
        src = pd.DataFrame({"B Record": d["Record ID"], "Target B": d["Target"], "B Start": d["DateTime"], "B End": end,
                            "B Cell ID": d["Cell ID"], "B Source File": d["Source File"], "B Source Row": d["Source Row"],
                            "_k": d["Public IP"].astype(str) + "|" + sp.astype(str)})
        src = src[(d["Public IP"] != "") & (sp != "")]
        dst = pd.DataFrame({"A Record": d["Record ID"], "Target A": d["Target"], "A Start": d["DateTime"], "A End": end,
                            "A Public IP:Port": [(f"[{i}]:{p}" if ":" in str(i) else f"{i}:{p}")
                                                 for i, p in zip(d["Public IP"], d["Public Port"])],
                            "A Cell ID": d["Cell ID"], "A Source File": d["Source File"], "A Source Row": d["Source Row"],
                            "_k": d["Dest IP"].astype(str) + "|" + d["Dest Port"].astype(str)})
        dst["_sk"] = (d["Public IP"].astype(str) + "|" + sp.astype(str)).where((d["Public IP"] != "") & (sp != ""), "")
        dst = dst[(d["Dest IP"] != "") & (d["Dest Port"] != "")]
        rev = {}
        for k, g in dst.groupby(["Target A", "_k"]):
            rev[k] = g["A Start"].values
        dst = dst[dst["_k"].isin(set(src["_k"]))]
        if len(dst):
            m = dst.merge(src, on="_k")
            tol = pd.Timedelta(seconds=FLOW_TOL_SEC)
            m = m[m["Target A"] != m["Target B"]].copy()
            m["Time Difference (sec)"] = (m["A Start"] - m["B Start"]).abs().dt.total_seconds().astype(int)
            m = m[(m["A Start"].dt.date == m["B Start"].dt.date) & (m["Time Difference (sec)"] <= FLOW_TOL_SEC)]
            if len(m):
                m = m.copy()
                m["Date Match"] = "Yes"
                m["A Date"] = m["A Start"].dt.strftime("%d-%m-%Y")

                def _rev(tb, ska, ta):
                    arr = rev.get((tb, ska)) if ska else None
                    if arr is None:
                        return "No"
                    return "Yes" if (abs((arr - ta.to_datetime64()) / pd.Timedelta(seconds=1)) <= FLOW_TOL_SEC).any() else "No"
                m["Reverse Flow (B destination = A source)"] = [_rev(tb, ska, ta) for tb, ska, ta in
                                                                zip(m["Target B"], m["_sk"], m["A Start"])]
                m["Matched IP:Port (A destination = B source)"] = [
                    (f"[{ip}]:{pt}" if ":" in ip else f"{ip}:{pt}") for ip, pt in (k.split("|", 1) for k in m["_k"])]
                rel = [relation(cd, a, b) for a, b in zip(m["Target A"], m["Target B"])]
                m["Operator Relation"] = [r[0] for r in rel]
                m["Circle Relation"] = [r[1] for r in rel]
                m["Evidence"] = ["Very Strong - both directions" if r == "Yes" else "Very Strong"
                                 for r in m["Reverse Flow (B destination = A source)"]]
                res = m.drop(columns=["_k", "_sk"]).sort_values("A Start")
    cd.cache["flows"] = res
    return res


@report(N, "IP_Port_Flow_Match", "Direct Flow: Destination IP:Port of one target = Source IP:Port of another target",
        f"IP:Port match AND same date AND event time within {FLOW_TOL_SEC} s; 'both directions' = B's destination is also A's source = the two phones exchanged data directly "
        "(peer-to-peer app voice / video call). Strongest internet-call evidence.")
def r_flow(cd):
    m = flow_matches(cd)
    if not len(m):
        return empty()
    cols = ["Evidence", "Target A", "A Date", "A Start", "B Start", "Time Difference (sec)", "Date Match",
            "Reverse Flow (B destination = A source)", "A End", "A Public IP:Port", "Matched IP:Port (A destination = B source)",
            "Target B", "B End", "Operator Relation", "Circle Relation", "A Cell ID", "B Cell ID",
            "A Record", "B Record", "A Source File", "A Source Row", "B Source File", "B Source Row"]
    return m[cols]


@report(N, "Internet_Call_Links", "Internet / App Calls Between Targets (inter / intra)",
        "Strong = peer-to-peer IP match or same relay server at the same time; Medium = same app call at the same time; "
        "Weak = only the time matches. App calls are encrypted - treat these as leads.")
def r_net_links(cd):
    ev = app_call_events(cd)
    if len({e["Target"] for e in ev}) < 2 and not len(flow_matches(cd)):
        return empty()
    ev = sorted(ev, key=lambda e: e["Start"])
    rows = []
    w = pd.Timedelta(seconds=APP_CALL_MATCH_SEC)
    j0 = 0
    for i, a in enumerate(ev):
        while ev[j0]["Start"] < a["Start"] - w:
            j0 += 1
        for j in range(j0, i):
            b = ev[j]
            if b["Target"] == a["Target"]:
                continue
            p2p = bool((a["_dst"] & b["_pub"]) | (b["_dst"] & a["_pub"]))
            relay = bool(a["_dst"] & b["_dst"])
            same_app = a["Service"] == b["Service"] and a["Service"] != "Unknown"
            level = "Strong" if (p2p or relay) else ("Medium" if same_app else "Weak")
            why = "; ".join(x for x in [
                "peer-to-peer IP match" if p2p else "", "same relay/STUN server" if relay else "",
                f"same app ({a['Service']})" if same_app else "",
                f"start difference {abs(int((a['Start'] - b['Start']).total_seconds()))} s"] if x)
            op, ci = relation(cd, b["Target"], a["Target"])
            ov = (min(a["End"], b["End"]) - max(a["Start"], b["Start"])).total_seconds()
            rows.append({"Evidence": level, "Target 1": b["Target"], "Target 2": a["Target"],
                         "Call Start 1": b["Start"], "Call Start 2": a["Start"],
                         "Overlap (min)": round(max(0, ov) / 60, 1), "App / Service": a["Service"] if same_app else
                         f"{b['Service']} / {a['Service']}", "Operator Relation": op, "Circle Relation": ci,
                         "Reason": why, "Common IPs": ", ".join(sorted((a["_dst"] & b["_dst"]) |
                                                                      (a["_dst"] & b["_pub"]) | (b["_dst"] & a["_pub"])))[:300],
                         "Record 1": b["First Record ID"], "Record 2": a["First Record ID"]})
    fm = flow_matches(cd)
    if len(fm):
        fm = fm.assign(_w=fm["A Start"].dt.floor("10min"),
                       _p=[tuple(sorted(x)) for x in zip(fm["Target A"], fm["Target B"])])
        for (_, _), g in fm.groupby(["_p", "_w"]):
            r0 = g.iloc[0]
            rows.append({"Evidence": "Very Strong", "Target 1": r0["Target A"], "Target 2": r0["Target B"],
                         "Call Start 1": g["A Start"].min(), "Call Start 2": g["B Start"].min(),
                         "Overlap (min)": round(max(0, (min(g["A End"].max(), g["B End"].max()) -
                                                       max(g["A Start"].min(), g["B Start"].min())).total_seconds()) / 60, 1),
                         "App / Service": "Peer-to-peer (direct)", "Operator Relation": r0["Operator Relation"],
                         "Circle Relation": r0["Circle Relation"],
                         "Reason": f"destination IP:port = source IP:port of the other target, same date, time within "
                                   f"{int(g['Time Difference (sec)'].max())} s ({len(g)} records"
                                   f"{', ' + str((g['Reverse Flow (B destination = A source)'] == 'Yes').sum()) + ' both directions' if (g['Reverse Flow (B destination = A source)'] == 'Yes').any() else ''})",
                         "Common IPs": ", ".join(g["Matched IP:Port (A destination = B source)"].unique()[:5]),
                         "Record 1": r0["A Record"], "Record 2": r0["B Record"]})
    if not rows:
        return empty()
    t = pd.DataFrame(rows)
    both = t["Reason"].str.contains("both directions", regex=False)
    t.insert(1, "Classification", ["Independently Verified" if (e == "Very Strong" and b) else
                                   ("Probable" if e in ("Very Strong", "Strong") else "Suspected")
                                   for e, b in zip(t["Evidence"], both)])
    t.insert(2, "Confidence %", [95 if (e == "Very Strong" and b) else {"Very Strong": 80, "Strong": 65, "Medium": 45,
                                                                        "Weak": 25}.get(e, 0)
                                 for e, b in zip(t["Evidence"], both)])
    t["Call Confirmation"] = [("Data exchange seen in both subscribers' IPDR - app / content not confirmed"
                               if c == "Independently Verified" else CALL_NOTE) for c in t["Classification"]]
    t["_o"] = t["Evidence"].map({"Very Strong": -1, "Strong": 0, "Medium": 1, "Weak": 2})
    return t.sort_values(["_o", "Call Start 2"]).drop(columns="_o")


@report(N, "Internet_Call_Matrix", "Internet / App Call Matrix (target x target, by evidence)")
def r_net_matrix(cd):
    t = r_net_links(cd)
    if not len(t):
        return empty()
    t = t.copy()
    t["Pair"] = [" <-> ".join(sorted((a, b))) for a, b in zip(t["Target 1"], t["Target 2"])]
    m = t.pivot_table(index="Pair", columns="Evidence", values="Record 1", aggfunc="count", fill_value=0)
    for c in ("Very Strong", "Strong", "Medium", "Weak"):
        if c not in m:
            m[c] = 0
    m = m[["Very Strong", "Strong", "Medium", "Weak"]].reset_index()
    first = t.groupby("Pair")["Call Start 2"].min()
    last = t.groupby("Pair")["Call Start 2"].max()
    rel = t.groupby("Pair")[["Operator Relation", "Circle Relation"]].first()
    m["First"] = m["Pair"].map(first)
    m["Last"] = m["Pair"].map(last)
    m = m.join(rel, on="Pair")
    return m.sort_values(["Very Strong", "Strong", "Medium", "Weak"], ascending=False)


@report(N, "P2P_IP_Match", "Peer-to-Peer IP Match (one target's destination IP = another target's public IP)")
def r_p2p(cd):
    d = ipdr(cd)
    if not len(d) or d["Target"].nunique() < 2:
        return empty()
    pub = d[d["Public IP"] != ""].groupby("Public IP").agg(Owner=("Target", lambda s: ", ".join(sorted(set(s)))),
                                                            OwnerFirst=("DateTime", "min"), OwnerLast=("DateTime", "max"))
    x = d[d["Dest IP"].isin(pub.index)].copy()
    if not len(x):
        return empty()
    x["IP Owner (target)"] = x["Dest IP"].map(pub["Owner"])
    x = x[[o != t and t not in o.split(", ") for o, t in zip(x["IP Owner (target)"], x["Target"])]]
    if not len(x):
        return empty()
    x["Owner Used IP From"] = x["Dest IP"].map(pub["OwnerFirst"])
    x["Owner Used IP To"] = x["Dest IP"].map(pub["OwnerLast"])
    return iview(x, ("IP Owner (target)", "Owner Used IP From", "Owner Used IP To"))


@report(N, "Same_Public_IP_Same_Time", "Targets on the Same Public IP at the Same Time (same network / Wi-Fi / NAT)",
        "Mobile operators share public IPs between many users (CGNAT); a match on a home / office Wi-Fi IP is stronger.")
def r_same_pub(cd):
    d = ipdr(cd)
    if not len(d) or d["Target"].nunique() < 2:
        return empty()
    x = d[(d["Public IP"] != "") & d["DateTime"].notna()]
    multi = x.groupby("Public IP")["Target"].nunique()
    x = x[x["Public IP"].isin(multi[multi >= 2].index)].sort_values("DateTime")
    rows, seen = [], set()
    w = pd.Timedelta(minutes=5)
    for ip, g in x.groupby("Public IP"):
        lst = list(zip(g["DateTime"], g["Target"], g["Record ID"]))
        j0 = 0
        for i in range(len(lst)):
            while lst[j0][0] < lst[i][0] - w:
                j0 += 1
            for j in range(j0, i):
                if lst[j][1] != lst[i][1]:
                    key = (ip, lst[i][0].floor("30min"), tuple(sorted((lst[i][1], lst[j][1]))))
                    if key in seen:
                        continue
                    seen.add(key)
                    op, ci = relation(cd, lst[j][1], lst[i][1])
                    rows.append({"Public IP": ip, "Target 1": lst[j][1], "Time 1": lst[j][0], "Record 1": lst[j][2],
                                 "Target 2": lst[i][1], "Time 2": lst[i][0], "Record 2": lst[i][2],
                                 "Operator Relation": op, "Circle Relation": ci})
    return pd.DataFrame(rows) if rows else empty()


@report(L, "Call_Matrix", "Call Matrix Between Targets (calls / SMS / minutes, with inter / intra operator & circle)")
def r_call_matrix(cd):
    t = r_t2t(cd)
    if not len(t):
        return empty()
    g = t.groupby(["Mobile", "B Party"])
    m = pd.DataFrame({"Calls": g["Kind"].apply(lambda s: (s == "CALL").sum()),
                      "SMS": g["Kind"].apply(lambda s: (s == "SMS").sum()),
                      "Minutes": (g["Duration (sec)"].sum() / 60).round(1),
                      "First": g["DateTime"].min(), "Last": g["DateTime"].max()}).reset_index() \
        .rename(columns={"Mobile": "From (target)", "B Party": "To (target)"})
    rel = [relation(cd, a, b) for a, b in zip(m["From (target)"], m["To (target)"])]
    m["Operator Relation"] = [r[0] for r in rel]
    m["Circle Relation"] = [r[1] for r in rel]
    return m.sort_values("Calls", ascending=False)


# ======================================================================================
# INTER-CALLING NUMBERS (a number of one CDR calls / SMS / video-calls the number of another CDR)
# ======================================================================================
def _media(df):
    return df["Media"] if "Media" in df else df["Kind"].map({"CALL": "Voice", "SMS": "SMS"}).fillna("")


@report(L, "Inter_Calling_Numbers", "Inter-calling Numbers (target number <-> other CDR's number): calls / SMS / video, "
        "inter / intra operator & circle",
        "One row per direction A -> B as seen in A's CDR. 'Seen in both CDRs' = the other target's CDR also shows contact.")
def r_intercalling(cd):
    if not len(cd.cdr):
        return empty()
    x = cd.cdr[cd.cdr["B Party"].isin(cd.target_numbers) & (cd.cdr["B Party"] != cd.cdr["Mobile"])].copy()
    if not len(x):
        return empty()
    x["_m"] = _media(x)
    o, i = x["Direction"] == "OUT", x["Direction"] == "IN"
    x["_vo"] = ((x["_m"] == "Voice") & o).astype(int)
    x["_vi"] = ((x["_m"] == "Voice") & i).astype(int)
    x["_so"] = ((x["_m"] == "SMS") & o).astype(int)
    x["_si"] = ((x["_m"] == "SMS") & i).astype(int)
    x["_vd"] = (x["_m"] == "Video").astype(int)
    x["_vmin"] = x["Duration (sec)"].where(x["_m"] == "Voice", 0) / 60
    x["_dmin"] = x["Duration (sec)"].where(x["_m"] == "Video", 0) / 60
    x["_n"] = x["Night"].astype(int) if "Night" in x else 0
    g = x.groupby(["Mobile", "B Party"])
    t = pd.DataFrame({"Target File": g["Target"].first(), "Voice Calls Out": g["_vo"].sum(), "Voice Calls In": g["_vi"].sum(),
                      "Video Calls": g["_vd"].sum(), "SMS Out": g["_so"].sum(), "SMS In": g["_si"].sum(),
                      "Voice Minutes": g["_vmin"].sum().round(1), "Video Minutes": g["_dmin"].sum().round(1),
                      "Night Contacts": g["_n"].sum(), "Active Days": g["Date"].nunique() if "Date" in x else 0,
                      "First Contact": g["DateTime"].min(), "Last Contact": g["DateTime"].max(),
                      "First Record ID": g["Record ID"].first()}).reset_index()
    t.insert(0, "Total", t[["Voice Calls Out", "Voice Calls In", "Video Calls", "SMS Out", "SMS In"]].sum(axis=1))
    t = t.rename(columns={"Mobile": "Number A (CDR)", "B Party": "Number B (other CDR)"})
    pairs = set(zip(t["Number A (CDR)"], t["Number B (other CDR)"]))
    have_cdr = set(cd.cdr["Mobile"])
    t["Seen in Both CDRs"] = ["Yes" if (b, a) in pairs else ("No - B's CDR has no record of A" if b in have_cdr else
                              "B's CDR not in case") for a, b in zip(t["Number A (CDR)"], t["Number B (other CDR)"])]
    rel = [relation(cd, a, b) for a, b in zip(t["Number A (CDR)"], t["Number B (other CDR)"])]
    t["Operator Relation"] = [r[0] for r in rel]
    t["Circle Relation"] = [r[1] for r in rel]
    cols = ["Number A (CDR)", "Number B (other CDR)", "Total", "Voice Calls Out", "Voice Calls In", "Video Calls", "SMS Out",
            "SMS In", "Voice Minutes", "Video Minutes", "Night Contacts", "Active Days", "Operator Relation",
            "Circle Relation", "Seen in Both CDRs", "First Contact", "Last Contact", "Target File", "First Record ID"]
    return t[cols].sort_values("Total", ascending=False)


@report(L, "Inter_Calling_Records", "Inter-calling Records (every call / SMS / video call between case numbers)")
def r_intercalling_rec(cd):
    if not len(cd.cdr):
        return empty()
    x = cd.cdr[cd.cdr["B Party"].isin(cd.target_numbers) & (cd.cdr["B Party"] != cd.cdr["Mobile"])].copy()
    if not len(x):
        return empty()
    rel = {k: relation(cd, *k) for k in set(zip(x["Mobile"], x["B Party"]))}
    x["Operator Relation"] = [rel[k][0] for k in zip(x["Mobile"], x["B Party"])]
    x["Circle Relation"] = [rel[k][1] for k in zip(x["Mobile"], x["B Party"])]
    return view(x.sort_values("DateTime"), ("Media", "Operator Relation", "Circle Relation"))


# ======================================================================================
# CONFERENCE CALLS
#   1. Network flag in Call Type / service (CONF, MPTY, MULTIPARTY)
#   2. Two or more answered calls of the same number overlapping in time with different B parties
#      (conference / call merge - can also be call waiting / hold)
#   3. Confirmed when a participant's own CDR (if in the case) shows the call at the same time
# ======================================================================================
CONF_MIN_OVERLAP_SEC = 10
CONF_RE = r"CONF|MPTY|MULTI ?PARTY|MULTIPARTY|3PTY|THREE ?PARTY"


def conference_events(cd):
    if "conf" in cd.cache:
        return cd.cache["conf"]
    out = []
    c = calls(cd)
    if len(c):
        c = c[c["DateTime"].notna()].copy()
        txt = c["Call Type"].astype(str) + " " + (c["Service Type"].astype(str) if "Service Type" in c else "")
        c["_flag"] = txt.str.upper().str.contains(CONF_RE)
        c["_end"] = c["DateTime"] + pd.to_timedelta(c["Duration (sec)"].clip(lower=0), unit="s")
        c = c[(c["Duration (sec)"] > 0) | c["_flag"]].sort_values(["Mobile", "DateTime"])
        for mob, g in c.groupby("Mobile"):
            cl = []
            for r in g.to_dict("records"):
                if cl and (min(r["_end"], max(z["_end"] for z in cl)) - r["DateTime"]).total_seconds() >= CONF_MIN_OVERLAP_SEC:
                    cl.append(r)
                    continue
                if cl:
                    out.append((mob, cl))
                cl = [r]
            if cl:
                out.append((mob, cl))
        out = [(m, cl) for m, cl in out if len({z["B Party"] for z in cl}) >= 2 or any(z["_flag"] for z in cl)]
    # index of every call by (number, other party) to confirm in participants' CDRs
    idx = {}
    if len(cd.cdr):
        y = cd.cdr[(cd.cdr["Kind"] == "CALL") & cd.cdr["DateTime"].notna()]
        for k, s in y.groupby(["Mobile", "B Party"])["DateTime"]:
            idx[k] = s.values
    ev = []
    for n, (mob, cl) in enumerate(out, 1):
        st = min(z["DateTime"] for z in cl)
        en = max(z["_end"] for z in cl)
        legs = sorted(cl, key=lambda z: z["DateTime"])
        ov = 0
        for i in range(len(legs)):
            for j in range(i + 1, len(legs)):
                ov = max(ov, (min(legs[i]["_end"], legs[j]["_end"]) - legs[j]["DateTime"]).total_seconds())
        conf = []
        for z in legs:
            arr = idx.get((z["B Party"], mob))
            if arr is not None:
                d = abs((arr - z["DateTime"].to_datetime64()) / pd.Timedelta(seconds=1))
                if (d <= 120).any():
                    conf.append(z["B Party"])
        ev.append({"Conference ID": f"CF{n:04d}", "Target": legs[0]["Target"], "Host Number": mob, "Start": st, "End": en,
                   "Duration (min)": round((en - st).total_seconds() / 60, 1), "Legs": len(legs),
                   "Participants": ", ".join(dict.fromkeys(z["B Party"] for z in legs)),
                   "Directions": ", ".join(f"{z['Direction']}:{z['B Party']}" for z in legs),
                   "Max Overlap (sec)": int(ov),
                   "Evidence": "Network conference flag" if any(z["_flag"] for z in legs) else
                               "Overlapping answered calls (conference / call merge / call waiting)",
                   "Confirmed in Participant CDR": ", ".join(dict.fromkeys(conf)),
                   "Participants Who Are Targets": ", ".join(dict.fromkeys(z["B Party"] for z in legs
                                                                           if z["B Party"] in cd.target_numbers)),
                   "Cell ID": legs[0]["Cell ID"], "Record IDs": ", ".join(z["Record ID"] for z in legs),
                   "_legs": legs})
    cd.cache["conf"] = ev
    return ev


@report(C, "Conference_Calls", "Conference Call Report (multi-party / overlapping calls)",
        f"Calls of one number overlapping by >= {CONF_MIN_OVERLAP_SEC} s with different parties, or flagged as conference "
        "by the operator. Overlap can also mean call waiting / hold - check 'Confirmed in Participant CDR'.")
def r_conference(cd):
    ev = conference_events(cd)
    if not ev:
        return empty()
    return pd.DataFrame([{k: v for k, v in e.items() if k != "_legs"} for e in ev])


@report(C, "Conference_Call_Legs", "Conference Call Legs (every call record inside each conference)")
def r_conference_legs(cd):
    ev = conference_events(cd)
    if not ev:
        return empty()
    rows = []
    for e in ev:
        for z in e["_legs"]:
            r = {k: z.get(k, "") for k in CDR_VIEW if k in z}
            r = {"Conference ID": e["Conference ID"], "Leg End": z["_end"], **r}
            rows.append(r)
    t = pd.DataFrame(rows)
    first = ["Conference ID", "Record ID", "Target", "Mobile", "B Party", "DateTime", "Leg End"]
    return t[first + [c for c in t.columns if c not in first]]


@report(C, "Conference_Participants", "Conference Call Participants (numbers that joined conferences)")
def r_conference_parts(cd):
    ev = conference_events(cd)
    if not ev:
        return empty()
    rows = []
    for e in ev:
        for z in e["_legs"]:
            rows.append({"Participant": z["B Party"], "Host": e["Host Number"], "Conf": e["Conference ID"], "Start": e["Start"]})
    t = pd.DataFrame(rows)
    g = t.groupby("Participant")
    r = pd.DataFrame({"Conferences": g["Conf"].nunique(), "Hosts": g["Host"].agg(lambda s: ", ".join(sorted(set(s)))),
                      "Conference IDs": g["Conf"].agg(lambda s: ", ".join(dict.fromkeys(s))[:300]),
                      "First": g["Start"].min(), "Last": g["Start"].max()}).reset_index()
    r["Is Target"] = ["Yes" if p in cd.target_numbers else "" for p in r["Participant"]]
    return r.sort_values("Conferences", ascending=False)


# ======================================================================================
# DATA QUALITY & NORMALISATION
# ======================================================================================
Q = "Data Quality & Normalization"
IPDR_STD_FIELDS = [("Mobile Number / MSISDN", "Mobile"), ("IMSI", "IMSI"), ("IMEI", "IMEI"),
                   ("Start Date / Time", "DateTime"), ("End Date / Time", "End DateTime"),
                   ("Source IP (private)", "Private IP"), ("Public IP", "Public IP"), ("Source Port", "Source Port"),
                   ("Public (NAT) Port", "Public Port"), ("Destination IP", "Dest IP"), ("Destination Port", "Dest Port"),
                   ("Protocol", "Protocol"), ("Upload Bytes", "Uplink"), ("Download Bytes", "Downlink"),
                   ("Total Bytes", "Total Bytes"), ("Duration", "Session Duration (sec)"), ("Cell ID", "Cell ID"),
                   ("APN", "APN"), ("Original Filename", "Source File"), ("Original Row Number", "Source Row")]
CDR_STD_FIELDS = [("Target / A Party", "Mobile"), ("B Party", "B Party"), ("Date / Time", "DateTime"),
                  ("Call Type", "Call Type"), ("Duration", "Duration (sec)"), ("First Cell ID", "Cell ID"),
                  ("Last Cell ID", "Last Cell ID"), ("IMEI", "IMEI"), ("IMSI", "IMSI"), ("Roaming", "Roaming"),
                  ("LRN", "LRN"), ("Original Filename", "Source File"), ("Original Row Number", "Source Row")]
PRIVATE_RE = r"^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.|f[cd]|fe80|127\.)"


def _filled(s):
    if s.dtype.kind == "M":
        return s.notna()
    if s.dtype.kind in "iuf":
        return s.notna()
    return s.astype(str).str.strip().ne("") & s.notna()


def _ipver(s):
    s = s.astype(str)
    v6 = s.str.contains(":", regex=False)
    v4 = s.str.match(r"^\d{1,3}(\.\d{1,3}){3}$")
    return v4, v6


@report(Q, "Column_Mapping", "Column Mapping (original column -> standard field) for every file",
        "'Not recognised' columns are kept in the ORIG_ sheet. To map one, add a row to custom_column_mapping.csv "
        "(Original Column Name, Standard Field) next to the program and run again.")
def r_colmap(cd):
    try:
        import telecom_parser as TP
    except Exception:
        return empty()
    rows = []
    for src, kind, lab, _ in cd.sources:
        m = TP.MAPLOG.get(src)
        if not m:
            continue
        for j, (h, k, how) in enumerate(m["columns"], 1):
            rows.append({"Source File": src, "Dataset": kind, "Header Row (line no.)": m["header_row"], "Column No.": j,
                         "Original Column Name": h, "Standard Field": k, "Mapping Method": how})
    return pd.DataFrame(rows) if rows else empty()


@report(Q, "Data_Quality_Report", "Data Quality Report (per file) - no record is discarded silently",
        "Lines in file = every line / row of the operator file. Lines not used as records are counted with the reason. "
        "Duplicates and invalid records are kept in the analysis and only flagged.")
def r_dq(cd):
    try:
        import telecom_parser as TP
    except Exception:
        TP = None
    rows = []
    frames = {"CDR": cd.cdr, "IPDR": cd.ipdr, "DUMP": cd.dump}
    for src, kind, lab, orig in cd.sources:
        m = (TP.MAPLOG.get(src) if TP else None) or {}
        r = {"Source File": src, "Dataset": kind, "Target / Label": lab, "Lines in File": len(orig) if orig else "",
             "Header Row": m.get("header_row", ""), "Preamble Lines (before header)": m.get("preamble", ""),
             "Data Records Read": m.get("data_rows", "")}
        sk = m.get("skipped") or {}
        r["Lines Not Used (reason: count)"] = "; ".join(f"{k}: {v}" for k, v in sk.items()) or "None"
        r["Columns Not Recognised"] = sum(1 for c in m.get("columns", []) if not c[1])
        if kind in ("CGNAT", "DNS"):
            d = cd.cgnat if kind == "CGNAT" else cd.dns
            d = d[d["Source File"] == src] if len(d) else d
            r["Records in Analysis"] = len(d)
            rows.append(r)
            continue
        fr = cd.ipdr if "IPDR" in kind else (cd.dump if kind == "TOWER DUMP" else cd.cdr)
        d = fr[fr["Source File"] == src] if len(fr) else fr
        n = len(d)
        r["Records in Analysis"] = n
        if n:
            r["Date/Time Not Readable"] = int(d["DateTime"].isna().sum())
            r["Mobile Missing"] = int((~_filled(d["Mobile"])).sum()) if "Mobile" in d else ""
            r["IMEI Missing"] = int((~_filled(d["IMEI"])).sum()) if "IMEI" in d else ""
            r["IMSI Missing"] = int((~_filled(d["IMSI"])).sum()) if "IMSI" in d else ""
            r["Cell ID Missing"] = int((~_filled(d["Cell ID"])).sum()) if "Cell ID" in d else ""
            keycols = [c for c in d.columns if c not in ("Record ID", "Source Row", "Date", "Hour", "Night")]
            r["Exact Duplicates (flagged, kept)"] = int(d.duplicated(keycols, keep="first").sum())
            if "Dest IP" in d:
                v4, v6 = _ipver(d["Dest IP"])
                r["Destination IPv4"] = int(v4.sum())
                r["Destination IPv6"] = int(v6.sum())
                r["Destination IP Missing / Invalid"] = int((~(v4 | v6)).sum())
                pub = d["Public IP"].astype(str)
                r["Public IP Records"] = int((pub != "").sum())
                r["Private / CGNAT Source IPs"] = int(d["Private IP"].astype(str).str.match(PRIVATE_RE, case=False).sum())
                pr = d["Protocol"].astype(str) if "Protocol" in d else pd.Series(dtype=str)
                r["Protocols"] = ", ".join(f"{k}: {v}" for k, v in pr[pr != ""].value_counts().items()) or "Not in file"
            r["First Record"] = d["DateTime"].min()
            r["Last Record"] = d["DateTime"].max()
        r["Timezone"] = (TP.TZ_NOTES.get(src) if TP else "") or "As in file (assumed IST)"
        issues = []
        if r.get("Date/Time Not Readable"):
            issues.append("unreadable date/time")
        if r.get("Exact Duplicates (flagged, kept)"):
            issues.append("duplicates")
        if r.get("Destination IP Missing / Invalid"):
            issues.append("missing / invalid destination IP")
        if r["Columns Not Recognised"]:
            issues.append(f"{r['Columns Not Recognised']} column(s) not recognised")
        r["Quality Status"] = "OK" if not issues else "Check: " + ", ".join(issues)
        rows.append(r)
    return pd.DataFrame(rows) if rows else empty()


@report(Q, "Normalized_Field_Coverage", "Normalized Field Coverage (% of records that have each standard field)",
        "100 = field present in every record, 0 = not supplied by the operator for this file.")
def r_coverage(cd):
    rows = []
    for name, fr, fields in (("IPDR", cd.ipdr, IPDR_STD_FIELDS), ("CDR", cd.cdr, CDR_STD_FIELDS)):
        if not len(fr):
            continue
        for src, d in fr.groupby("Source File"):
            r = {"Source File": src, "Dataset": name, "Records": len(d)}
            for lab, col in fields:
                r[lab] = round(100 * _filled(d[col]).mean(), 1) if col in d else 0.0
            rows.append(r)
    return pd.DataFrame(rows) if rows else empty()


@report(Q, "IPDR_Data_Issues", "IPDR Records with Data Issues (kept in the analysis, only flagged)")
def r_ipdr_issues(cd):
    d = ipdr(cd)
    if not len(d):
        return empty()
    v4, v6 = _ipver(d["Dest IP"])
    issue = pd.Series("", index=d.index)
    issue[d["DateTime"].isna()] += "Date/Time not readable; "
    issue[d["Dest IP"].astype(str) == ""] += "Destination IP missing; "
    issue[(d["Dest IP"].astype(str) != "") & ~(v4 | v6)] += "Destination IP not valid; "
    issue[(d["Public IP"].astype(str) == "") & (d["Private IP"].astype(str) == "")] += "Source IP missing; "
    if "End DateTime" in d:
        issue[d["End DateTime"].notna() & d["DateTime"].notna() & (d["End DateTime"] < d["Session Start"])] += \
            "End time before start; "
    x = d[issue != ""].copy()
    x["Issue"] = issue[issue != ""]
    return iview(x, ("Issue",)) if len(x) else empty()


# ======================================================================================
# INTERNET CALLING & VoIP DETECTION ENGINE
#   Findings are TECHNICAL INDICATORS. Classification:
#     Suspected             - call-like traffic pattern; weak / single indicator
#     Probable              - several independent indicators (app servers + call ports + duration / volume)
#     Independently Verified- the same flow is seen in the IPDR of BOTH subscribers (two separate operator
#                             records, destination IP:port of one = source IP:port of the other, both directions)
#   Even "Independently Verified" proves a data exchange between the two phones at that time, not the
#   content, the app or that a person spoke - confirm with the app provider's records.
# ======================================================================================
E = "Internet Calling & VoIP Detection Engine"
CALL_NOTE = "Technical indicator only - not a confirmed call. Confirm with the app provider's records."


def appintel(cd):
    if "appintel" not in cd.cache:
        try:
            import telecom_appintel
            cd.cache["appintel"] = telecom_appintel.AppIntel()
        except Exception:
            cd.cache["appintel"] = None
    return cd.cache["appintel"]


def dns_map(cd):
    """resolved IP -> most frequent domain (from optional DNS data)"""
    if "dnsmap" not in cd.cache:
        m = {}
        if len(getattr(cd, "dns", [])):
            x = cd.dns[(cd.dns["Resolved IP"] != "") & (cd.dns["Domain"] != "")]
            for ip, s in x.groupby("Resolved IP")["Domain"]:
                m[ip] = s.value_counts().index[0]
        cd.cache["dnsmap"] = m
    return cd.cache["dnsmap"]


def app_label(cd, ip, port="", proto=""):
    """-> (label, basis text, reliability, call_port bool, domain)"""
    ai = appintel(cd)
    if ai is None or not ip:
        return "", "", "", False, ""
    key = ("al", ip, port, proto)
    c = cd.cache.setdefault("applabel", {})
    if key in c:
        return c[key]
    ipi = cd.cache.get("ipinfo")
    asn = ipi.asn(ip) if ipi is not None else None
    dom = dns_map(cd).get(ip, "")
    m = ai.match(ip, port, proto, asn, dom)
    infra = [x for x in m if not x[0].startswith("Generic")]
    if infra:
        best = infra[0]
        same = [x for x in infra if x[1] == best[1] and "network (general" not in x[0]]
        if "network (general" in best[0]:
            label = best[0]
        elif len(same) > 1:
            label = " / ".join(x[0] for x in same) + " (same servers - app not distinguishable)"
        else:
            label = best[0]
        basis, rel = best[1], best[2]
        callp = any(b.startswith("Call/STUN") for b in basis)
    elif m:
        label, basis, rel = "Possible VoIP (port only)", m[0][1], "Low"
        callp = True
    else:
        label, basis, rel, callp = "", [], "", False
    res = (label, "; ".join(basis), rel, callp, dom)
    c[key] = res
    return res


def ipdr_apps(cd):
    """IPDR with app columns (computed once on unique destination IP / port / protocol)"""
    if "ipdr_apps" in cd.cache:
        return cd.cache["ipdr_apps"]
    d = ipdr(cd)
    if not len(d):
        cd.cache["ipdr_apps"] = d
        return d
    d = d.copy()
    pr = d["Protocol"].astype(str) if "Protocol" in d else pd.Series("", index=d.index)
    keys = list(zip(d["Dest IP"].astype(str), d["Dest Port"].astype(str), pr))
    look = {k: app_label(cd, *k) for k in set(keys)}
    d["Detected App"] = [look[k][0] for k in keys]
    d["App Match Basis"] = [look[k][1] for k in keys]
    d["App Reliability"] = [look[k][2] for k in keys]
    d["Call/STUN Port"] = [look[k][3] for k in keys]
    d["Domain (DNS)"] = [look[k][4] for k in keys]
    cd.cache["ipdr_apps"] = d
    return d


@report(E, "App_Intelligence_DB", "Application Intelligence Database (updatable: app_intelligence.csv)",
        "Edit app_intelligence.csv next to the program to add / correct apps, ASNs, prefixes, domains, ports. "
        "Entries past 'Valid Until' should be refreshed from the provider's published lists / WHOIS.")
def r_appdb(cd):
    ai = appintel(cd)
    if ai is None:
        return empty()
    t = pd.DataFrame(ai.table())
    today = pd.Timestamp.today().strftime("%Y-%m-%d")
    t.insert(1, "Status", ["Expired - refresh" if v and v < today else "Valid" for v in t["Valid Until"]])
    t.insert(2, "Loaded From", ai.source)
    return t


@report(E, "App_Endpoint_Matches", "App Endpoints Contacted (destination IP : port -> application, basis, reliability)")
def r_app_endpoints(cd):
    d = ipdr_apps(cd)
    if not len(d):
        return empty()
    x = d[d["Detected App"] != ""]
    if not len(x):
        return empty()
    g = x.groupby(["Dest IP", "Dest Port", "Detected App"])
    t = pd.DataFrame({"Records": g.size(), "Targets": g["Target"].agg(lambda s: ", ".join(sorted(set(s)))),
                      "Match Basis": g["App Match Basis"].first(), "Reliability": g["App Reliability"].first(),
                      "Call/STUN Port": g["Call/STUN Port"].first().map({True: "Yes", False: ""}),
                      "Domain (DNS)": g["Domain (DNS)"].first(),
                      "First Seen": g["DateTime"].min(), "Last Seen": g["DateTime"].max()}).reset_index()
    return t.sort_values("Records", ascending=False)


@report(E, "App_Detection_Summary", "Application Detection Summary (target x application)",
        "Shows contact with the application's servers - usage of the app, NOT proof of a call.")
def r_app_summary(cd):
    d = ipdr_apps(cd)
    if not len(d):
        return empty()
    x = d[d["Detected App"] != ""]
    if not len(x):
        return empty()
    g = x.groupby(["Target", "Detected App"])
    t = pd.DataFrame({"Records": g.size(), "Sessions": g["_skey"].nunique(),
                      "Call/STUN Port Records": g["Call/STUN Port"].sum(),
                      "Data (MB)": (g["Session Volume (bytes)"].sum() / 1048576).round(2),
                      "Active Days": g["Date"].nunique(), "Night Records": g["Night"].sum(),
                      "Match Basis": g["App Match Basis"].agg(lambda s: "; ".join(sorted(set("; ".join(s).split("; ")) - {""}))[:200]),
                      "Reliability": g["App Reliability"].first(),
                      "First Seen": g["DateTime"].min(), "Last Seen": g["DateTime"].max()}).reset_index()
    t["Interpretation"] = ["App servers contacted on call / STUN ports - see VoIP_Call_Candidates" if c else
                           "App servers contacted (data / messaging) - no call indicator" for c in t["Call/STUN Port Records"]]
    return t.sort_values(["Target", "Records"], ascending=[True, False])


def _corroboration(cd):
    """(target, minute) -> (other target, both directions?) from IP:port flow matches"""
    if "corr" in cd.cache:
        return cd.cache["corr"]
    out = {}
    fm = flow_matches(cd)
    if len(fm):
        for r in fm.to_dict("records"):
            both = r.get("Reverse Flow (B destination = A source)", "No") == "Yes"
            for t, o, ts in ((r["Target A"], r["Target B"], r["A Start"]), (r["Target B"], r["Target A"], r["B Start"])):
                k = (t, pd.Timestamp(ts).floor("min"))
                prev = out.get(k)
                out[k] = (o, both or (prev[1] if prev else False))
    cd.cache["corr"] = out
    return out


def voip_candidates(cd):
    if "voipc" in cd.cache:
        return cd.cache["voipc"]
    d = ipdr_apps(cd)
    res = []
    if len(d):
        dur = d["Session Duration (sec)"] if "Session Duration (sec)" in d else pd.Series(float("nan"), index=d.index)
        pr = d["Protocol"].astype(str).str.upper() if "Protocol" in d else pd.Series("", index=d.index)
        app_srv = (d["Detected App"] != "") & ~d["Detected App"].str.startswith("Possible VoIP") & \
            ~d["Detected App"].str.contains("network (general", regex=False)
        cand = d[d["DateTime"].notna() & (d["Call/STUN Port"] | (app_srv & (pr == "UDP") & (dur.fillna(0) >= 60)))]
        corr = _corroboration(cd)
        # tower index for co-location (other targets on the same cell within 30 min)
        allr = pd.concat([x[["Target", "DateTime", "Cell ID"]] for x in (cd.cdr, cd.ipdr) if len(x)], ignore_index=True)
        allr = allr[(allr["Cell ID"] != "") & allr["DateTime"].notna()]
        cellidx = {c: g.sort_values("DateTime") for c, g in allr.groupby("Cell ID")}
        n = 0
        for (tgt, app), g in cand.sort_values("DateTime").groupby(["Target", "Detected App"]):
            sess, cur, cur_end = [], None, None
            for r in g.to_dict("records"):
                r_end = r.get("End DateTime") if pd.notna(r.get("End DateTime")) else r["DateTime"]
                if cur and (r["DateTime"] - cur_end).total_seconds() <= APP_CALL_GAP_SEC:
                    cur.append(r)
                    cur_end = max(cur_end, r_end)
                else:
                    if cur:
                        sess.append(cur)
                    cur, cur_end = [r], max(r["DateTime"], r_end)
            if cur:
                sess.append(cur)
            for s in sess:
                st = min(r["DateTime"] for r in s)
                en = max((r.get("End DateTime") if pd.notna(r.get("End DateTime")) else r["DateTime"]) for r in s)
                secs = max(0.0, (en - st).total_seconds())
                up = max(float(r.get("Uplink") or 0) for r in s)
                dn = max(float(r.get("Downlink") or 0) for r in s)
                protos = sorted({str(r.get("Protocol") or "") for r in s} - {""})
                basis = sorted(set("; ".join(r["App Match Basis"] for r in s).split("; ")) - {""})
                score, ev = 0, []
                if any(r["Call/STUN Port"] for r in s):
                    score += 30
                    ev.append("call / STUN / TURN port of the app")
                if not app.startswith("Possible VoIP") and "network (general" not in app:
                    score += 20
                    ev.append("destination is the app's own servers (" + ", ".join(b for b in basis if not b.startswith("Call")) + ")")
                if any(b.startswith("Domain") for b in basis):
                    score += 10
                    ev.append("domain confirmed by DNS data")
                if "UDP" in protos and score:
                    score += 10
                    ev.append("UDP media protocol")
                if secs >= 60:
                    score += 10
                    ev.append(f"sustained {secs / 60:.1f} min")
                if up > 0 and dn > 0 and 0.2 <= up / dn <= 5:
                    score += 10
                    ev.append("two-way traffic (balanced up / down volume)")
                partner, both = "", False
                for r in s:
                    k = (tgt, pd.Timestamp(r["DateTime"]).floor("min"))
                    if k in corr:
                        partner, both = corr[k][0], corr[k][1] or both
                if partner:
                    score += 15
                    ev.append(f"flow matches IPDR of target {partner}" + (" in both directions" if both else ""))
                score = min(score, 100)
                if both:
                    cls = "Independently Verified"
                elif score >= 60:
                    cls = "Probable"
                elif score >= 30:
                    cls = "Suspected"
                else:
                    continue                      # ordinary traffic - not reported as a call
                cell = s[0].get("Cell ID", "")
                near = ""
                if cell and cell in cellidx:
                    cg = cellidx[cell]
                    w = cg[(cg["DateTime"] >= st - pd.Timedelta(minutes=30)) & (cg["DateTime"] <= en + pd.Timedelta(minutes=30))]
                    near = ", ".join(sorted(set(w["Target"]) - {tgt}))
                n += 1
                res.append({"Candidate ID": f"VC{n:05d}", "Classification": cls, "Confidence %": score, "Target": tgt,
                            "Mobile": s[0].get("Mobile", ""), "IMEI": s[0].get("IMEI", ""), "Start": st, "End": en,
                            "Duration (min)": round(secs / 60, 1), "Likely App": app,
                            "Match Basis": "; ".join(basis),
                            "Remote IP:Port": ", ".join(sorted({(f"[{r['Dest IP']}]:{r['Dest Port']}" if ":" in str(r['Dest IP'])
                                                                 else f"{r['Dest IP']}:{r['Dest Port']}") for r in s}))[:400],
                            "Protocol": ", ".join(protos), "IPDR Records": len(s),
                            "Upload (KB)": round(up / 1024, 1), "Download (KB)": round(dn / 1024, 1),
                            "Cell ID": cell, "Other Targets on Same Cell (+-30 min)": near,
                            "Corroborating Subscriber (IPDR flow)": partner,
                            "Evidence": "; ".join(ev), "Call Confirmation": CALL_NOTE if cls != "Independently Verified" else
                            "Data exchange seen in both subscribers' IPDR - app / content not confirmed",
                            "First Record ID": s[0]["Record ID"], "Last Record ID": s[-1]["Record ID"]})
    t = pd.DataFrame(res)
    if len(t):
        t["_o"] = t["Classification"].map({"Independently Verified": 0, "Probable": 1, "Suspected": 2})
        t = t.sort_values(["_o", "Confidence %", "Start"], ascending=[True, False, True]).drop(columns="_o")
    cd.cache["voipc"] = t
    return t


@report(E, "VoIP_Call_Candidates", "VoIP / App Call Candidates (Suspected / Probable / Independently Verified)",
        "Ordinary UDP or simultaneous internet use is NOT reported. Confidence = sum of independent indicators "
        "(see Detection_Methodology). Every row is a technical indicator, not a confirmed call.")
def r_voip_candidates(cd):
    t = voip_candidates(cd)
    return t if len(t) else empty()


@report(E, "VoIP_Candidate_Summary", "VoIP / App Call Candidates - Summary per Target and Application")
def r_voip_cand_sum(cd):
    t = voip_candidates(cd)
    if not len(t):
        return empty()
    p = t.pivot_table(index=["Target", "Likely App"], columns="Classification", values="Candidate ID",
                      aggfunc="count", fill_value=0)
    for c in ("Independently Verified", "Probable", "Suspected"):
        if c not in p:
            p[c] = 0
    p = p[["Independently Verified", "Probable", "Suspected"]].reset_index()
    g = t.groupby(["Target", "Likely App"])
    p["Total Minutes"] = p.set_index(["Target", "Likely App"]).index.map(g["Duration (min)"].sum().round(1))
    p["Max Confidence %"] = p.set_index(["Target", "Likely App"]).index.map(g["Confidence %"].max())
    p["First"] = p.set_index(["Target", "Likely App"]).index.map(g["Start"].min())
    p["Last"] = p.set_index(["Target", "Likely App"]).index.map(g["Start"].max())
    return p.sort_values(["Independently Verified", "Probable", "Suspected"], ascending=False)


@report(E, "CGNAT_Resolution", "CGNAT Resolution (public IP : port at a time -> subscriber, from CGNAT mapping records)",
        "Needs a CGNAT / NAT translation file from the operator (public IP, port range, private IP / MSISDN, time). "
        "'Peer identified' = a target talked to this IP:port - the CGNAT record shows whose phone it was.")
def r_cgnat(cd):
    n = getattr(cd, "cgnat", pd.DataFrame())
    d = ipdr(cd)
    if not len(n) or not len(d):
        return empty()
    nat = n.copy()
    nat["_pf"] = pd.to_numeric(nat["Port From"], errors="coerce")
    nat["_pt"] = pd.to_numeric(nat["Port To"], errors="coerce").fillna(nat["_pf"])
    byip = {ip: g for ip, g in nat.groupby("Public IP")}
    rows = []
    tol = pd.Timedelta(minutes=2)
    for kind, ipc, portc in (("Peer identified (target's destination)", "Dest IP", "Dest Port"),
                             ("Target's own public IP confirmed", "Public IP", "Public Port")):
        x = d[d[ipc].isin(byip.keys()) & d["DateTime"].notna()]
        for r in x.to_dict("records"):
            g = byip[r[ipc]]
            p = pd.to_numeric(r.get(portc), errors="coerce")
            m = g
            if pd.notna(p):
                m = m[(m["_pf"].isna()) | ((m["_pf"] <= p) & (m["_pt"] >= p))]
            m = m[(m["Start"].isna() | (m["Start"] <= r["DateTime"] + tol)) &
                  (m["End"].isna() | (m["End"] >= r["DateTime"] - tol))]
            for q in m.to_dict("records"):
                rows.append({"Resolution Type": kind, "Target": r["Target"], "Time": r["DateTime"],
                             "IP": r[ipc], "Port": r.get(portc, ""), "Subscriber Mobile (CGNAT)": q["Mobile"],
                             "Private IP (CGNAT)": q["Private IP"], "IMSI (CGNAT)": q["IMSI"], "IMEI (CGNAT)": q["IMEI"],
                             "NAT Port Range": f"{q['Port From']}-{q['Port To']}", "NAT From": q["Start"], "NAT To": q["End"],
                             "Is Case Target": "Yes" if q["Mobile"] in cd.target_numbers else "",
                             "IPDR Record": r["Record ID"], "CGNAT File": q["Source File"], "CGNAT Row": q["Source Row"]})
    return pd.DataFrame(rows).drop_duplicates() if rows else empty()


@report(E, "DNS_Domain_Match", "DNS / Domain Intelligence Match (destination IP -> domain -> application)",
        "Needs a DNS / network-intelligence file (domain + resolved IP). A domain match is the most specific "
        "app indicator (e.g. separates WhatsApp from Instagram on shared Meta servers).")
def r_dns(cd):
    dm = dns_map(cd)
    d = ipdr(cd)
    if not dm or not len(d):
        return empty()
    x = d[d["Dest IP"].isin(dm.keys())]
    if not len(x):
        return empty()
    ai = appintel(cd)
    g = x.groupby(["Target", "Dest IP"])
    t = pd.DataFrame({"Records": g.size(), "Ports": g["Dest Port"].agg(lambda s: ", ".join(sorted(set(map(str, s))))[:100]),
                      "First": g["DateTime"].min(), "Last": g["DateTime"].max()}).reset_index()
    t.insert(2, "Domain", t["Dest IP"].map(dm))
    t.insert(3, "Application (by domain)", [(ai.match("", "", "", None, dom) or [("", [], "")])[0][0] if ai else ""
                                            for dom in t["Domain"]])
    if "Mobile" in cd.dns and (cd.dns["Mobile"] != "").any():
        q = cd.dns[cd.dns["Mobile"] != ""].groupby("Resolved IP")["Mobile"].agg(lambda s: ", ".join(sorted(set(s)))[:200])
        t["Queried By (DNS file)"] = t["Dest IP"].map(q).fillna("")
    return t.sort_values("Records", ascending=False)


@report(E, "Detection_Methodology", "Detection Methodology, Confidence Scoring and Limitations")
def r_method(cd):
    ai = appintel(cd)
    rows = [
        ("Classification", "Suspected", "Confidence 30-59: call-like pattern with one or two indicators (e.g. app call port, "
                                        "or app servers + UDP). Treat as a lead only."),
        ("Classification", "Probable", "Confidence 60-100: several independent indicators together (app's own servers + "
                                       "call/STUN port + sustained duration / two-way volume / DNS domain)."),
        ("Classification", "Independently Verified", "The same data flow is recorded in the IPDR of BOTH subscribers by "
                                                     "their operators (destination IP:port of one = source IP:port of the other, "
                                                     "in both directions, same date and time within 2 min). Shows the two phones "
                                                     "exchanged data directly - not the app, the content or who spoke."),
        ("Not reported", "Ordinary traffic", "UDP traffic, streaming, browsing or two people being online at the same time "
                                             "is NOT classified as a call (score below 30 is dropped)."),
        ("Score", "+30", "Destination port is a call / STUN / TURN port of the matched app (app_intelligence.csv)."),
        ("Score", "+20", "Destination IP belongs to the app's own servers (IP prefix or ASN)."),
        ("Score", "+10", "Destination domain matched from DNS data."),
        ("Score", "+10", "Protocol UDP (only counted together with another indicator)."),
        ("Score", "+10", "Session lasts 60 seconds or more."),
        ("Score", "+10", "Two-way traffic with balanced upload / download (ratio 0.2 - 5)."),
        ("Score", "+15", "Flow matches the IPDR of another case target (see IP_Port_Flow_Match)."),
        ("Limitation", "Encryption", "App calls are end-to-end encrypted: IPDR never shows who was called."),
        ("Limitation", "Shared servers", "WhatsApp, Instagram and Messenger use the same Meta servers; Signal, Discord, IMO "
                                         "use shared cloud servers - only DNS data or provider records separate them."),
        ("Limitation", "CGNAT", "Mobile public IPs are shared by many users; a public IP alone does not identify a "
                                "person - use CGNAT records (port + time)."),
        ("Limitation", "Time granularity", "Some operators (e.g. Jio) give 30-minute IPDR windows - timing is approximate."),
        ("Limitation", "Intelligence age", f"App ranges change. Database: {ai.source if ai else '-'}; "
                                           f"expired entries: {', '.join(ai.expired()) if ai and ai.expired() else 'none'}."),
        ("Confirmation", "Next step", "Send a legal request to the app provider (e.g. Meta / WhatsApp LE portal) with the "
                                      "subscriber, IP, port and time window to confirm a call."),
    ]
    return pd.DataFrame(rows, columns=["Topic", "Item", "Explanation"])


# ======================================================================================
# IP ALLOCATION (IP-based IPDR requests): whom was the IP allotted to, on what kind of connection
# ======================================================================================
def _ip_match(q, ips):
    """q = queried IP (v4, v6 or v6 prefix 'x::/64'); ips = IPs of a record -> 'Exact' / 'Same /64 prefix' / ''"""
    import ipaddress
    try:
        if "/" in q:
            net = ipaddress.ip_network(q, strict=False)
            for x in ips:
                try:
                    if ipaddress.ip_address(str(x).strip("[]")) in net:
                        return f"In queried prefix {q}"
                except ValueError:
                    pass
            return ""
        qa = ipaddress.ip_address(q)
    except ValueError:
        return ""
    best = ""
    for x in ips:
        try:
            a = ipaddress.ip_address(str(x).strip("[]"))
        except ValueError:
            continue
        if a == qa:
            return "Exact IP"
        if a.version == 6 and qa.version == 6 and \
                ipaddress.ip_network(f"{a}/64", strict=False) == ipaddress.ip_network(f"{qa}/64", strict=False):
            best = "Same /64 prefix (IPv6 block allotted to the phone)"
    return best


def _first(s):
    s = [str(x) for x in s if str(x) not in ("", "nan", "None", "NaT")]
    return s[0] if s else ""


def _uniq(s, n=10):
    out = []
    for x in s:
        x = str(x)
        if x not in ("", "nan", "None", "NaT") and x not in out:
            out.append(x)
    return ", ".join(out[:n]) + (" ..." if len(out) > n else "")


def ip_allocation(cd):
    if "ipalloc" in cd.cache:
        return cd.cache["ipalloc"]
    d = ipdr(cd)
    rows = []
    if len(d) and "Queried IP" in d:
        x = d[d["Queried IP"].astype(str) != ""]
        ipcols = [c for c in ("Public IP", "Allocated IP", "PDP IPv6", "PDP IPv4", "Private IP") if c in x]
        ipi = cd.cache.get("ipinfo")
        for (src, q), g in x.groupby(["Source File", "Queried IP"], sort=False):
            g = g.copy()
            g["_m"] = [_ip_match(q, ips) for ips in zip(*[g[c] for c in ipcols])]
            for who, h in g.groupby("Target", sort=False):
                hm = h[h["_m"] != ""]
                use = hm if len(hm) else h
                imsi = _first(use["IMSI"]) if "IMSI" in use else ""
                op = _op_of_imsi(imsi) if imsi else ""
                if not op and ipi is not None:
                    op = ipi.lookup(q.split("/")[0].rstrip(":") + ("::" if q.endswith("::/64") else "")) or ""
                mob = str(who) if re.fullmatch(r"\d{10}", str(who)) else ""
                end = use["End DateTime"] if "End DateTime" in use else use["DateTime"]
                rows.append({
                    "Queried IP": q, "Query Window": _first(use.get("Query Window", [])),
                    "Allotted To (Mobile No.)": mob,
                    "Allotted To (DSL / Broadband User ID)": "" if mob else _first(use["User ID"]) if "User ID" in use else str(who),
                    "Connection Type": _uniq(use["Connection Type"]) if "Connection Type" in use else "",
                    "Operator": op, "Match": _uniq(hm["_m"]) if len(hm) else "IP not seen in records - check the file",
                    "Allotted IP(s) in Records": _uniq(use["Public IP"], 5),
                    "Allocation From": use["DateTime"].min(), "Allocation To": end.max(),
                    "IMEI": _uniq(use["IMEI"], 3) if "IMEI" in use else "", "IMSI": imsi,
                    "Hotspot / Tethering": _uniq(use["Hotspot / Tethering"]) if "Hotspot / Tethering" in use else "",
                    "MAC ID": _uniq(use["MAC ID"], 3) if "MAC ID" in use else "",
                    "Cell ID(s)": _uniq(use["Cell ID"], 5) if "Cell ID" in use else "",
                    "Tower / Location": _first(use["Tower Address"]) if "Tower Address" in use and _first(use["Tower Address"])
                    else (_first(use["Address"]) if "Address" in use else ""),
                    "Lat/Long": _first(use["Lat/Long"]) if "Lat/Long" in use else "",
                    "Roaming": _uniq(use["Roaming"], 3) if "Roaming" in use else "",
                    "Subscriber Name": _first(use["Subscriber Name"]) if "Subscriber Name" in use else "",
                    "Subscriber Address": _first(use["Subscriber Address"]) if "Subscriber Address" in use else "",
                    "Contact No": _first(use["Contact No"]) if "Contact No" in use else "",
                    "Records": len(use), "Source File": src,
                    "First Record ID": use["Record ID"].iloc[0]})
    t = pd.DataFrame(rows)
    if len(t):
        n = t.groupby("Queried IP")["Records"].transform("size")
        t.insert(1, "Subscribers on this IP", n)
        t.insert(2, "Note", ["Shared IP (CGNAT) - identify the user with port + exact time" if k > 1 else
                             "Single subscriber" for k in n])
    cd.cache["ipalloc"] = t
    return t


@report(I, "IP_Allocation_Report", "IP Allocation Report - queried IP -> allotted mobile / DSL user, connection type",
        "For IP-based IPDR requests. Connection Type: Mobile Data (2G/4G/5G), Hotspot / Tethering, Wi-Fi (operator Wi-Fi / "
        "Wi-Fi calling) or Broadband / DSL / FTTH (fixed line - home / office Wi-Fi router). One row per IP x subscriber.")
def r_ip_alloc(cd):
    t = ip_allocation(cd)
    return t if len(t) else empty()


@report(I, "IP_Allotment_Summary", "IP Allotment Summary (one row per queried IP)")
def r_ip_alloc_sum(cd):
    t = ip_allocation(cd)
    if not len(t):
        return empty()
    g = t.groupby("Queried IP", sort=False)
    who = lambda r: r["Allotted To (Mobile No.)"] or r["Allotted To (DSL / Broadband User ID)"]
    t = t.assign(_who=[who(r) for _, r in t.iterrows()])
    g = t.groupby("Queried IP", sort=False)
    return pd.DataFrame({"Query Window": g["Query Window"].first(), "Subscribers": g["_who"].nunique(),
                         "Allotted To": g["_who"].agg(lambda s: ", ".join(dict.fromkeys(s))),
                         "Connection Type": g["Connection Type"].agg(lambda s: ", ".join(dict.fromkeys(s))),
                         "Operator": g["Operator"].first(), "IMEI": g["IMEI"].agg(lambda s: ", ".join(dict.fromkeys(x for x in s if x))),
                         "From": g["Allocation From"].min(), "To": g["Allocation To"].max(),
                         "Source File": g["Source File"].first()}).reset_index()


@report(I, "Subscriber_IP_Allotment", "IP Addresses Allotted to each Subscriber (mobile / DSL), with connection type",
        "Every public IP / IPv6 block a target used, with first / last time, connection type and device.")
def r_sub_ips(cd):
    d = ipdr(cd)
    if not len(d) or "Public IP" not in d:
        return empty()
    x = d[d["Public IP"].astype(str) != ""].copy()
    if not len(x):
        return empty()
    import ipaddress

    def block(ip):
        try:
            a = ipaddress.ip_address(str(ip))
            return str(ipaddress.ip_network(f"{a}/64", strict=False)) if a.version == 6 else str(a)
        except ValueError:
            return str(ip)
    x["IP / IPv6 Block"] = x["Public IP"].map(block)
    end = x["End DateTime"] if "End DateTime" in x else x["DateTime"]
    x["_end"] = end
    g = x.groupby(["Target", "IP / IPv6 Block"], sort=False)
    t = pd.DataFrame({"First": g["DateTime"].min(), "Last": g["_end"].max(), "Records": g.size(),
                      "Connection Type": g["Connection Type"].agg(_uniq) if "Connection Type" in x else "",
                      "IMEI": g["IMEI"].agg(lambda s: _uniq(s, 3)) if "IMEI" in x else "",
                      "Cell ID(s)": g["Cell ID"].agg(lambda s: _uniq(s, 5)) if "Cell ID" in x else "",
                      "Queried IP": g["Queried IP"].agg(_uniq) if "Queried IP" in x else "",
                      "Source File": g["Source File"].agg(lambda s: _uniq(s, 3))}).reset_index()
    return t.sort_values(["Target", "First"])


# ======================================================================================
# A -> destination IP -> (IP-based IPDR) -> B :  relation between A and B
#   A's IPDR shows a destination IP (and port) at time T. The IPDR of that IP shows it was allotted to B at T.
#   => A's phone exchanged data with B's phone / connection (peer-to-peer: app call, file transfer, ...).
# ======================================================================================
AB_TOL_SEC = 120


def _v6block(ip):
    import ipaddress
    try:
        a = ipaddress.ip_address(str(ip).strip("[]"))
    except ValueError:
        return ""
    return str(ipaddress.ip_network(f"{a}/64", strict=False)) if a.version == 6 else ""


def ab_links(cd):
    if "ablinks" in cd.cache:
        return cd.cache["ablinks"]
    d = ipdr(cd)
    res = pd.DataFrame()
    if len(d) and d["Target"].nunique() >= 2:
        d = d[d["DateTime"].notna()]
        end = d["End DateTime"].where(d["End DateTime"].notna(), d["DateTime"]) if "End DateTime" in d else d["DateTime"]
        start = d["Session Start"].where(d["Session Start"].notna(), d["DateTime"]) if "Session Start" in d else d["DateTime"]
        # ---- B side: IP allotment windows (who had which IP when) ----
        bcols = {"Target": d["Target"], "B Start": start.where(start <= d["DateTime"], d["DateTime"]), "B End": end,
                 "B Port": d["Public Port"].astype(str), "B Record": d["Record ID"], "B Source File": d["Source File"],
                 "B Connection": d["Connection Type"] if "Connection Type" in d else "",
                 "B Queried IP": d["Queried IP"] if "Queried IP" in d else "",
                 "B IMEI": d["IMEI"] if "IMEI" in d else "", "B Cell": d["Cell ID"] if "Cell ID" in d else ""}
        parts = []
        for c in [c for c in ("Public IP", "Allocated IP", "PDP IPv6") if c in d]:
            p = pd.DataFrame({**bcols, "B IP": d[c].astype(str)})
            parts.append(p[p["B IP"] != ""])
        B = pd.concat(parts, ignore_index=True).drop_duplicates(["Target", "B IP", "B Port", "B Start", "B End"])
        B["_blk"] = B["B IP"].map(_v6block)
        # ---- A side: destination IPs ----
        A = pd.DataFrame({"A": d["Target"], "A Time": d["DateTime"], "A Public IP": d["Public IP"].astype(str),
                          "A Public Port": d["Public Port"].astype(str), "Dest IP": d["Dest IP"].astype(str),
                          "Dest Port": d["Dest Port"].astype(str), "A Record": d["Record ID"],
                          "A Source File": d["Source File"], "A Cell": d["Cell ID"] if "Cell ID" in d else ""})
        A = A[A["Dest IP"] != ""]
        bset = set(B["B IP"])
        blks = set(B["_blk"]) - {""}
        A["_blk"] = ""
        v6 = A["Dest IP"].str.contains(":", regex=False)
        ublk = {ip: _v6block(ip) for ip in A.loc[v6, "Dest IP"].unique()}
        A.loc[v6, "_blk"] = A.loc[v6, "Dest IP"].map(ublk)
        A = A[A["Dest IP"].isin(bset) | A["_blk"].isin(blks)]
        if len(A):
            m1 = A.merge(B, left_on="Dest IP", right_on="B IP", suffixes=("", "_b"))
            m1["Match"] = "IP"
            A6 = A[A["_blk"] != ""]
            m2 = A6.merge(B[B["_blk"] != ""], on="_blk", suffixes=("", "_b"))
            m2 = m2[m2["Dest IP"] != m2["B IP"]]
            m2["Match"] = "IPv6 /64 block"
            m = pd.concat([m1, m2], ignore_index=True)
            m = m[m["A"] != m["Target"]]
            tol = pd.Timedelta(seconds=AB_TOL_SEC)
            m = m[(m["A Time"] >= m["B Start"] - tol) & (m["A Time"] <= m["B End"] + tol)]
            if len(m):
                m = m.copy()
                port_ok = (m["B Port"] != "") & (m["B Port"] == m["Dest Port"])
                m["Match Level"] = [("IP + Port + Time" if po else f"{mt} + Time") for po, mt in zip(port_ok, m["Match"])]
                m["_port_ok"] = port_ok
                # one row per A record and B: keep the best match only
                m["_r"] = m["Match Level"].map({"IP + Port + Time": 0, "IP + Time": 1}).fillna(2)
                m = m.sort_values(["_r", "B Start"]).drop_duplicates(["A Record", "Target"], keep="first")
                port_ok = m["_port_ok"]
                # reverse direction: B's IPDR shows B sending to A's public IP at the same time
                rv = d[["Target", "DateTime", "Dest IP"]].dropna()
                rv = rv[rv["Dest IP"].astype(str) != ""]
                rset = {}
                for t, g in rv.groupby("Target"):
                    rset[t] = g
                def reverse(a_pub, b, ts):
                    g = rset.get(b)
                    if g is None or not a_pub:
                        return "No"
                    h = g[(g["Dest IP"] == a_pub) & ((g["DateTime"] - ts).abs() <= tol)]
                    return "Yes" if len(h) else "No"
                m["Reverse (B -> A) Seen"] = [reverse(a, b, ts) for a, b, ts in zip(m["A Public IP"], m["Target"], m["A Time"])]
                m["Classification"] = ["Independently Verified" if r == "Yes" else
                                       ("Probable" if lv.startswith("IP + Port") else
                                        ("Probable" if lv.startswith("IP +") else "Suspected"))
                                       for r, lv in zip(m["Reverse (B -> A) Seen"], m["Match Level"])]
                m["Confidence %"] = [95 if c == "Independently Verified" else (85 if lv.startswith("IP + Port") else
                                                                               (65 if lv.startswith("IP +") else 40))
                                     for c, lv in zip(m["Classification"], m["Match Level"])]
                rel = {k: relation(cd, *k) for k in set(zip(m["A"], m["Target"]))}
                m["Operator Relation"] = [rel[k][0] for k in zip(m["A"], m["Target"])]
                m["Circle Relation"] = [rel[k][1] for k in zip(m["A"], m["Target"])]
                m["Note"] = ["Mobile IPv4 can be shared (CGNAT) - port did not match; verify with CGNAT records"
                             if (":" not in ip and not po and "Broadband" not in str(ct)) else
                             ("IPv6 /64 block allotted to B; exact device address differs" if lv.startswith("IPv6") else "")
                             for ip, po, ct, lv in zip(m["Dest IP"], port_ok, m["B Connection"], m["Match Level"])]
                res = m.drop(columns=["_r", "_port_ok"]).rename(columns={"Target": "B"}).sort_values(["A", "B", "A Time"])
    cd.cache["ablinks"] = res
    return res


@report(N, "A_to_B_via_Destination_IP", "A -> Destination IP -> B (IP allotted to B at that time) - record level",
        f"A's IPDR destination IP (and port) = the IP allotted to B in B's / the IP-based IPDR, A's time inside B's "
        f"allotment window (+-{AB_TOL_SEC} s). IP + Port + Time is strongest; IPv4 without port can be shared (CGNAT). "
        "Technical indicator of a direct data exchange - not proof of a call.")
def r_ab_links(cd):
    m = ab_links(cd)
    if not len(m):
        return empty()
    cols = ["Classification", "Confidence %", "Match Level", "A", "A Time", "A Public IP", "A Public Port", "Dest IP",
            "Dest Port", "B", "B IP", "B Port", "B Start", "B End", "B Connection", "B IMEI", "B Cell", "A Cell",
            "Reverse (B -> A) Seen", "Operator Relation", "Circle Relation", "Note", "A Record", "B Record",
            "A Source File", "B Source File", "B Queried IP"]
    return m[[c for c in cols if c in m]].rename(columns={"A": "A Number", "B": "B Number (IP allotted to)"})


@report(N, "A_B_Relationship_Summary", "A <-> B Relationship Summary (via destination IP) with CDR / tower / contact links",
        "One row per A-B pair: IP links + whether A and B also called / SMSed each other, share contacts or were on the "
        "same tower at the same time (from the CDRs / IPDRs in this case).")
def r_ab_summary(cd):
    m = ab_links(cd)
    if not len(m):
        return empty()
    rank = {"Independently Verified": 0, "Probable": 1, "Suspected": 2}
    rows = []
    # helpers from CDR data
    c = cd.cdr if len(cd.cdr) else pd.DataFrame(columns=["Mobile", "B Party", "Kind", "DateTime", "Cell ID"])
    ct = contacts(cd) if len(cd.cdr) else pd.DataFrame()
    allr = pd.concat([x[["Target", "Mobile", "DateTime", "Cell ID"]] for x in (cd.cdr, cd.ipdr) if len(x)], ignore_index=True)
    allr = allr[(allr["Cell ID"] != "") & allr["DateTime"].notna()]
    for (a, b), g in m.groupby(["A", "B"]):
        best = min(g["Classification"], key=lambda x: rank.get(x, 9))
        num = lambda t: str(t) if re.fullmatch(r"\d{10}", str(t)) else ""
        an, bn = num(a), num(b)
        calls = c[((c["Mobile"] == an) & (c["B Party"] == bn)) | ((c["Mobile"] == bn) & (c["B Party"] == an))] if an and bn else c.iloc[0:0]
        common = ""
        if len(ct) and an and bn:
            sa = set(ct.loc[ct["Target"] == an, "B Party"])
            sb = set(ct.loc[ct["Target"] == bn, "B Party"])
            common = len((sa & sb) - {an, bn}) if sa and sb else ""
        same_tower = 0
        if len(allr):
            ra = allr[allr["Target"] == a]
            rb = allr[allr["Target"] == b]
            if len(ra) and len(rb):
                j = ra.merge(rb, on="Cell ID", suffixes=("_a", "_b"))
                same_tower = int(((j["DateTime_a"] - j["DateTime_b"]).abs() <= pd.Timedelta(minutes=30)).sum())
        rows.append({"A Number": a, "B Number (IP allotted to)": b, "Best Classification": best,
                     "Max Confidence %": int(g["Confidence %"].max()),
                     "IP Links (A records)": len(g), "IP + Port + Time Links": int((g["Match Level"] == "IP + Port + Time").sum()),
                     "Reverse (B -> A) Seen": "Yes" if (g["Reverse (B -> A) Seen"] == "Yes").any() else "No",
                     "B Connection Type": _uniq(g["B Connection"], 3), "First Link": g["A Time"].min(),
                     "Last Link": g["A Time"].max(), "Destination IP(s)": _uniq(g["Dest IP"], 5),
                     "CDR Calls / SMS between A and B": len(calls), "Common Contacts (CDR)": common,
                     "Same Tower within 30 min": same_tower,
                     "Operator Relation": g["Operator Relation"].iloc[0], "Circle Relation": g["Circle Relation"].iloc[0],
                     "Interpretation": ("A's phone exchanged data directly with B's " +
                                        ("broadband connection" if "Broadband" in _uniq(g["B Connection"]) else "phone") +
                                        " at that time" + (" - also in CDR contact" if len(calls) else "") +
                                        ". App / content not known - confirm with the app provider.")})
    t = pd.DataFrame(rows)
    t["_o"] = t["Best Classification"].map(rank)
    return t.sort_values(["_o", "Max Confidence %", "IP Links (A records)"], ascending=[True, False, False]).drop(columns="_o")
