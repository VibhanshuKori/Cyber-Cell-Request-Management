#!/usr/bin/env python3
"""
reset_database.py - wipe the CDR Manager database, keeping ONLY the Settings.

  python reset_database.py                 empties EVERY table except `settings` (users, police stations, divisions, TSPs,
                                           templates, requests, e-mails, dak, accused profiles, audit log ... all gone)
  python reset_database.py --keep-masters  keeps the master / configuration data as well (users, divisions, police stations,
                                           TSPs + series, templates, dak types / actions / sources, social-media platforms,
                                           cyber FIR types, information heads, API keys) and wipes only the working data
                                           (requests, e-mails, replies, notesheets, dak entries, accused profiles, logs, counters)
  python reset_database.py --yes           do not ask for the typed confirmation (for scripts)
  python reset_database.py --no-backup     do not save a copy first (NOT recommended)
  python reset_database.py --keep-files    keep the accused-profile photo files on disk

STOP the server (tray -> Exit) before running it.  A copy of the database is saved first in  data/backups/before_reset_<time>.db.
After a full reset the next start of the app creates a fresh `admin` login (the password is printed in the console and saved in
data/FIRST_RUN_ADMIN_PASSWORD.txt, change it at first login).  The other Settings (mail, backup, OTP, limits ...) stay as they are.
Letter / reference numbers start again from 1.

The data folder is  <this folder>/data  or the folder in the CDR_DATA_DIR environment variable.
"""
import os, sys, shutil, sqlite3, time

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("CDR_DATA_DIR", os.path.join(BASE, "data"))
DB = os.path.join(DATA, "cdr_manager.db")

KEEP_ALWAYS = {"settings", "schema_version", "sqlite_sequence"}
MASTERS = {"users", "divisions", "police_stations", "tsps", "tsp_series", "templates", "dak_actions", "dak_types", "dak_sources",
           "sm_platforms", "cyber_fir_types", "ap_heads", "api_keys"}


def main(argv):
    keep_masters = "--keep-masters" in argv
    yes, no_backup, keep_files = "--yes" in argv, "--no-backup" in argv, "--keep-files" in argv
    if "-h" in argv or "--help" in argv:
        print(__doc__); return 0
    if not os.path.exists(DB):
        print("No database found at", DB); return 1
    con = sqlite3.connect(DB, timeout=10)
    con.execute("PRAGMA foreign_keys=OFF")
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    wipe = [t for t in tables if t not in KEEP_ALWAYS and not (keep_masters and t in MASTERS)]
    counts = {t: con.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0] for t in wipe}
    print("Database:", DB)
    print("Mode    :", "KEEP settings + master data (wipe working data only)" if keep_masters else "KEEP ONLY settings (everything else is wiped)")
    print("Will empty %d table(s), %d row(s) in all:" % (len(wipe), sum(counts.values())))
    for t in wipe:
        if counts[t]:
            print("   %-22s %8d" % (t, counts[t]))
    if not yes:
        if input("\nThis cannot be undone (a backup copy is made first). Type RESET to continue: ").strip() != "RESET":
            print("Cancelled - nothing was changed."); return 1
    if not no_backup:
        bdir = os.path.join(DATA, "backups"); os.makedirs(bdir, exist_ok=True)
        bpath = os.path.join(bdir, "before_reset_%s.db" % time.strftime("%Y%m%d_%H%M%S"))
        dst = sqlite3.connect(bpath); con.backup(dst); dst.close()
        print("Backup saved:", bpath)
    try:
        con.execute("BEGIN")
        for t in wipe:
            con.execute('DELETE FROM "%s"' % t)
        has_seq = con.execute("SELECT 1 FROM sqlite_master WHERE name='sqlite_sequence'").fetchone()
        if has_seq:                                          # ids start from 1 again
            for t in wipe:
                con.execute("DELETE FROM sqlite_sequence WHERE name=?", (t,))
        con.execute("COMMIT")
    except Exception as e:
        con.execute("ROLLBACK"); print("FAILED, nothing changed:", e); return 2
    con.execute("VACUUM")
    con.close()
    if not keep_files:
        ph = os.path.join(DATA, "ap_photos")
        if os.path.isdir(ph):
            n = 0
            for root, _d, files in os.walk(ph):
                for f in files:
                    try: os.remove(os.path.join(root, f)); n += 1
                    except OSError: pass
            print("Removed %d accused-profile photo file(s)." % n)
    print("\nDone. Settings were kept.%s" % ("" if keep_masters else " Start the app: a new admin login is created on first start (see data/FIRST_RUN_ADMIN_PASSWORD.txt)."))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
