#!/usr/bin/env python3
"""
run_reply_analysis.py - run the CDR analyzer (email/cdr_analyzer) on the folder of one TSP reply, without a window.

  python run_reply_analysis.py <folder> --out <reports folder> [--case X] [--ps X] [--district X]

* every Excel / CSV / text file of the folder is analysed;
* compressed files (zip, 7z, rar, tar, tgz ...) are opened first (also archives inside archives); a password protected archive is tried with the
  passwords in the environment variable CDR_ARCHIVE_PASSWORDS (a JSON list - the app fills it from the text of the TSP mail);
* the reports (consolidated workbook + individual workbooks) are written to the --out folder.
Exit code 0 = reports written, 2 = nothing could be read, 1 = error.
"""
import os
import sys
import json
import shutil
import tempfile

import re

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.join(HERE, "cdr_analyzer")
sys.path.insert(0, ENGINE)


NIL_RE = re.compile(r"no records?\b|no data|\bnil\b|data not found|not available|no cdr|no ipdr")


def nil_reason(path):
    """'' or a text when the file only says that the operator has no data (a short file with 'No records found' / 'NIL' ...)."""
    low = path.lower()
    try:
        if low.endswith((".csv", ".txt", ".tsv", ".dat")):
            t = open(path, "rb").read(20000).decode("latin-1").lower()
            small = os.path.getsize(path) < 3000
        elif low.endswith((".xlsx", ".xlsm", ".xls")):
            import pandas as pd
            df = pd.read_excel(path, header=None, nrows=40, dtype=str)
            t = " ".join(str(x) for x in df.fillna("").values.ravel()).lower()
            small = df.shape[0] <= 15 and len(t) < 3000
        else:
            return ""
    except Exception:
        return ""
    if small and NIL_RE.search(t):
        return "Operator sent 'No records / NIL' (file has no data)"
    return ""


def main(argv):
    folder, out, case, info = None, None, {}, None
    opts = {"--case": "case", "--ps": "ps", "--district": "district", "--suspect": "suspect", "--celldb": "celldb"}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--out" and i + 1 < len(argv):
            out = argv[i + 1]; i += 2
        elif a == "--info" and i + 1 < len(argv):
            info = argv[i + 1]; i += 2
        elif a in opts and i + 1 < len(argv):
            case[opts[a]] = argv[i + 1]; i += 2
        else:
            folder = a; i += 1
    if not folder or not os.path.isdir(folder):
        print("Folder not found:", folder); return 1
    folder = os.path.abspath(folder)
    out = os.path.abspath(out or os.path.join(os.path.dirname(folder), "CDR_Reports"))
    try:
        pwds = [p for p in json.loads(os.environ.get("CDR_ARCHIVE_PASSWORDS") or "[]") if isinstance(p, str) and p]
    except ValueError:
        pwds = []
    os.chdir(ENGINE)
    import cdr_analyzer as A
    import telecom_archive as TA

    os.makedirs(out, exist_ok=True)
    # the archives are opened on the SAME drive as the reply folder (the analyzer works with relative paths, which fail across drives, e.g. C: temp and D: data)
    tmp = tempfile.mkdtemp(prefix="reply_unzip_", dir=os.path.dirname(folder))
    try:
        usable, notes = [], []
        for f in A.collect_files(folder, out):
            if not TA.is_archive(f):
                usable.append(f); continue
            dest = os.path.join(tmp, "%03d_%s" % (len(usable), os.path.basename(f)))
            os.makedirs(dest, exist_ok=True)
            got, last = None, ""
            for pw in [None] + pwds:
                try:
                    got = TA.extract(f, dest, pw)
                    print("Opened %s: %d data file(s)%s" % (os.path.basename(f), len(got), " (password)" if pw else ""))
                    break
                except TA.PasswordNeeded:
                    last = "password needed"
                except TA.WrongPassword:
                    last = "wrong password"
                except TA.ArchiveError as e:
                    last = str(e); break
            if got is None:
                print("Archive not opened: %s: %s" % (os.path.basename(f), last)); notes.append((os.path.basename(f), last))
            else:
                usable += [p for p, _ in got]
        nil, work = [], []
        for f in usable:
            r_ = nil_reason(f)
            if r_:
                nil.append(os.path.basename(f)); print("NIL file (no data): %s" % os.path.basename(f))
            else:
                work.append(f)

        def write_info(skipped=(), individual=(), consolidated="", n_processed=0):
            if info:
                with open(info, "w", encoding="utf-8") as fh:
                    json.dump({"nil": nil, "not_opened": [[n[0], n[1]] for n in notes], "skipped": [[os.path.basename(str(a)), str(b)] for a, b in skipped],
                               "individual": [os.path.basename(x) for x in individual], "consolidated": os.path.basename(consolidated or ""), "n_processed": n_processed}, fh)
        if not work:
            write_info()
            if nil:
                print("All files have no data (NIL)"); return 3
            print("No readable data file%s" % ("; " + "; ".join("%s (%s)" % n for n in notes) if notes else "")); return 2
        case = dict(case); case.setdefault("individual", True)
        store = {}
        od, wb = A.process(folder, case, out, files=work, store=store)
        sk = store.get("skipped") or []
        write_info(sk, store.get("individual") or [], store.get("workbook") or wb, max(len(work) - len(sk), 0))
        print("Workbook:", wb)
        return 0
    except RuntimeError as e:
        print("Nothing analysed:", e); return 2
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
