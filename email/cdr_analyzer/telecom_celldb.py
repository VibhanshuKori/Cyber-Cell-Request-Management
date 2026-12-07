# -*- coding: utf-8 -*-
"""telecom_celldb - looks up Cell IDs in the CDR Pro "Cell ID Database" folder (SQLite .db files, read-only).

For each Cell ID found in the CDR / IPDR it returns: tower address, latitude, longitude, azimuth,
operator (from the MCC-MNC inside the Cell ID) and circle (from the matched database).
The database files are opened read-only (immutable) and are never changed.
"""
import glob
import json
import os
import re
import sqlite3
import statistics
import time
from collections import Counter, defaultdict

DEFAULT_DB = r"D:\CDR Pro - December 2026\CDR Pro - December 2026\Cell ID Database"

# ---------------------------------------------------------------- operator from MCC-MNC
_AIRTEL = {"40402", "40403", "40410", "40416", "40431", "40440", "40445", "40449", "40470", "40490", "40492", "40493",
           "40494", "40495", "40496", "40497", "40498", "40551", "40552", "40553", "40554", "40555", "40556"}
_VI = {"40401", "40404", "40405", "40407", "40411", "40412", "40413", "40414", "40415", "40419", "40420", "40422",
       "40424", "40427", "40430", "40443", "40444", "40446", "40456", "40460", "40478", "40482", "40484", "40486",
       "40487", "40488", "40489", "40566", "40567", "40570", "405750", "405751", "405752", "405753", "405754",
       "405755", "405756", "405799", "405845", "405846", "405848", "405849", "405850", "405852", "405853"}
_BSNL = {"40434", "40438", "40451", "40453", "40454", "40455", "40457", "40458", "40459", "40462", "40464", "40466",
         "40471", "40472", "40473", "40474", "40475", "40476", "40477", "40479", "40480", "40481"}
_MTNL = {"40468", "40469"}


def operator_of(mccmnc):
    m = str(mccmnc)
    if m.startswith("405") and len(m) == 6 and (m == "405840" or "405854" <= m <= "405874"):
        return "Reliance Jio"
    for s, n in ((_AIRTEL, "Bharti Airtel"), (_VI, "Vodafone Idea"), (_BSNL, "BSNL"), (_MTNL, "MTNL")):
        if m in s:
            return n
    return ""


# ---------------------------------------------------------------- parse a Cell ID into (mcc-mnc, lac, cid) candidates
def candidates(cell):
    c = str(cell).strip().upper().replace("'", "")
    out = []
    m = re.fullmatch(r"(\d{3})-(\d{2,3})-([0-9A-F]+)-([0-9A-F]+)", c)
    if m:
        mcc, mnc, lac, cid = m.groups()
        if lac.isdigit() and cid.isdigit():
            out.append((mcc + mnc, int(lac), int(cid), True))
        try:
            out.append((mcc + mnc, int(lac, 16), int(cid, 16), True))
        except ValueError:
            pass
        return out
    m = re.fullmatch(r"(40[45])([0-9A-F]{5,})", c)
    if not m:
        return out
    mcc, s = m.group(1), m.group(2)
    for ml in (2, 3):
        mnc, rest = s[:ml], s[ml:]
        if not mnc.isdigit() or not rest:
            continue
        jio = mcc == "405" and ml == 3 and operator_of(mcc + mnc) == "Reliance Jio"
        if re.search("[A-F]", rest) or jio:
            try:
                out.append((mcc + mnc, None, int(rest, 16), False))
            except ValueError:
                pass
        if rest.isdigit():
            for k in range(1, min(6, len(rest) - 1)):
                out.append((mcc + mnc, int(rest[:k]), int(rest[k:]), True))
            out.append((mcc + mnc, None, int(rest), False))
    return out


# ---------------------------------------------------------------- circle of a database (from its own addresses)
_STATES = [("Andhra Pradesh", "Andhra Pradesh & Telangana"), ("Telangana", "Andhra Pradesh & Telangana"),
           ("Hyderabad", "Andhra Pradesh & Telangana"), ("Assam", "Assam"), ("Bihar", "Bihar & Jharkhand"),
           ("Jharkhand", "Bihar & Jharkhand"), ("Delhi", "Delhi"), ("Gujarat", "Gujarat"), ("Haryana", "Haryana"),
           ("Himachal", "Himachal Pradesh"), ("Jammu", "Jammu & Kashmir"), ("Kashmir", "Jammu & Kashmir"),
           ("Karnataka", "Karnataka"), ("Bangalore", "Karnataka"), ("Kerala", "Kerala"), ("Kolkata", "Kolkata"),
           ("Madhya Pradesh", "Madhya Pradesh & Chhattisgarh"), ("Chhattisgarh", "Madhya Pradesh & Chhattisgarh"),
           ("Maharashtra", "Maharashtra & Goa"), ("Goa", "Maharashtra & Goa"), ("Mumbai", "Mumbai"),
           ("Odisha", "Odisha"), ("Orissa", "Odisha"), ("Punjab", "Punjab"), ("Chandigarh", "Punjab"),
           ("Rajasthan", "Rajasthan"), ("Tamil Nadu", "Tamil Nadu"), ("Chennai", "Tamil Nadu"),
           ("Uttar Pradesh", "Uttar Pradesh"), ("Uttarakhand", "Uttar Pradesh (West)"), ("West Bengal", "West Bengal"),
           ("Meghalaya", "North East"), ("Manipur", "North East"), ("Tripura", "North East"),
           ("Nagaland", "North East"), ("Mizoram", "North East"), ("Arunachal", "North East")]


def _circle(addresses, lats, lons):
    cnt = Counter()
    for a in addresses:
        al = a.lower()
        for k, v in _STATES:
            if k.lower() in al:
                cnt[v] += 1
    la = statistics.median(lats) if lats else None
    lo = statistics.median(lons) if lons else None
    if la is not None:
        if 22.3 < la < 22.75 and 88.2 < lo < 88.5:
            return "Kolkata"
        if 18.85 < la < 19.35 and 72.75 < lo < 73.1:
            return "Mumbai"
        if 28.3 < la < 28.9 and 76.8 < lo < 77.5:
            return "Delhi"
    if cnt:
        c = cnt.most_common(1)[0][0]
        if c == "Uttar Pradesh" and lo is not None:
            return "Uttar Pradesh (East)" if lo > 79.8 else "Uttar Pradesh (West)"
        return c
    return ""


class CellDB:
    def __init__(self, folder=None, cache_dir=None, log=print):
        self.folder = folder or DEFAULT_DB
        self.log = log or (lambda m: None)
        self.ok = os.path.isdir(self.folder)
        self.dbs = sorted(glob.glob(os.path.join(self.folder, "*.db"))) if self.ok else []
        self.cache_path = os.path.join(cache_dir or os.path.dirname(os.path.abspath(__file__)), "cell_db_profile.json")
        self.profile = {}

    def _con(self, db):
        return sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True)

    def load_profile(self):
        try:
            cache = json.load(open(self.cache_path, encoding="utf-8"))
        except Exception:
            cache = {}
        changed = False
        for i, db in enumerate(self.dbs, 1):
            name = os.path.basename(db)
            st = os.stat(db)
            key = f"{st.st_size}-{int(st.st_mtime)}"
            if cache.get(name, {}).get("key") == key:
                self.profile[name] = cache[name]
                continue
            if not changed:
                self.log("  Indexing Cell ID Database (first time only, about 1-2 minutes)...")
            changed = True
            p = {"key": key, "circle": "", "mccmnc": []}
            try:
                con = self._con(db)
                n = con.execute("select max(rowid) from Data").fetchone()[0] or 0
                step = max(1, n // 1200)
                ids = list(range(1, n + 1, step))[:1200]
                rows = []
                for j in range(0, len(ids), 500):
                    ch = ids[j:j + 500]
                    rows += con.execute('select Address, Lat, Long, "Lookup 2", Lookup from Data where rowid in (%s)'
                                        % ",".join("?" * len(ch)), ch).fetchall()
                con.close()
                lats = [r[1] for r in rows if r[1] and 6 < r[1] < 38]
                lons = [r[2] for r in rows if r[2] and 68 < r[2] < 98]
                p["circle"] = _circle([r[0] or "" for r in rows], lats, lons)
                mm = Counter()
                for r in rows:
                    for lk in (r[3], r[4]):
                        lk = str(lk or "")
                        if re.match(r"40[45]\d{9,}", lk):
                            mm[lk[:6] if lk.startswith("4058") else lk[:5]] += 1
                p["mccmnc"] = [k for k, _ in mm.most_common(3)]
                p["records"] = n
            except Exception as e:
                p["error"] = str(e)[:100]
            self.profile[name] = p
            if changed and i % 10 == 0:
                self._save()
        if changed:
            self._save()

    def _save(self):
        try:
            json.dump(self.profile, open(self.cache_path, "w", encoding="utf-8"), indent=0)
        except Exception:
            pass

    def lookup(self, cells):
        """cells: iterable of Cell ID strings -> dict cell -> info dict"""
        cells = sorted({str(c).strip().upper() for c in cells if c})
        if not self.ok or not self.dbs or not cells:
            return {}
        t0 = time.time()
        self.load_profile()
        cand = {c: candidates(c) for c in cells}
        cids = sorted({x[2] for v in cand.values() for x in v if x[2] > 0})
        hits = defaultdict(list)            # cid -> [(db, lac, cid, cid2, addr, lat, lon, az)]
        for db in self.dbs:
            name = os.path.basename(db)
            if self.profile.get(name, {}).get("error"):
                continue
            try:
                con = self._con(db)
                for i in range(0, len(cids), 900):
                    ch = cids[i:i + 900]
                    q = (f'select Lac, Cid, Address, Lat, Long, Azimuth from Data where Cid in ({",".join("?" * len(ch))})')
                    for r in con.execute(q, ch):
                        hits[r[1]].append((name,) + tuple(r))
                con.close()
            except Exception:
                continue
        # vote: which database fits each MCC-MNC best (strict LAC matches count double)
        vote = defaultdict(Counter)
        for c, cl in cand.items():
            seen = set()
            for mm, lac, cid, strict in cl:
                for h in hits.get(cid, []):
                    if lac is not None and h[1] != lac:
                        continue
                    if (mm, h[0]) in seen:
                        continue
                    seen.add((mm, h[0]))
                    w = 2 if lac is not None else 1
                    if mm in self.profile.get(h[0], {}).get("mccmnc", []):
                        w += 5
                    vote[mm][h[0]] += w
        out = {}
        for c, cl in cand.items():
            best = None
            for mm, lac, cid, strict in cl:
                rank = {db: -v for db, v in vote[mm].items()}
                for h in hits.get(cid, []):
                    if lac is not None and h[1] != lac:
                        continue
                    if lac is None and h[0] in rank and vote[mm][h[0]] < 3:
                        continue                        # weak, isolated match - skip
                    score = (rank.get(h[0], 0), 0 if lac is not None else 1)
                    if best is None or score < best[0]:
                        best = (score, mm, lac, h)
            if best:
                _, mm, lac, h = best
                db = h[0]
                out[c] = {"Tower Address": h[3] or "", "Tower Latitude": h[4], "Tower Longitude": h[5],
                          "Azimuth": h[6] if h[6] not in (None, -1) else "",
                          "Operator": operator_of(mm), "Circle": self.profile.get(db, {}).get("circle", ""),
                          "MCC-MNC": mm, "LAC": h[1], "CID": h[2], "Cell DB File": db,
                          "Match": "LAC + CID" if lac is not None else "CID"}
            else:
                mm = cl[0][0] if cl else ""
                out[c] = {"Operator": operator_of(mm), "MCC-MNC": mm, "Match": "Not found in Cell ID Database"}
        self.log(f"  Cell ID Database: {sum(1 for v in out.values() if 'Cell DB File' in v)} of {len(out)} cell IDs matched "
                 f"({round(time.time() - t0)} s)")
        return out
