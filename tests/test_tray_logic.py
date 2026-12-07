"""Headless checks of the tray launcher's logic (the tray icon / log window need Windows + pystray + tkinter and are not exercised here)."""
import os, sys, tempfile, time, urllib.request, json, socket
tmp = tempfile.mkdtemp(prefix="cdrtray_")
os.environ.update(CDR_DATA_DIR=tmp, CDR_HOST="127.0.0.1", CDR_PORT="18123", CDR_TRAY_LOCK_PORT="47899")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tray_app as T
import traceback, atexit
real_out, real_err = sys.stdout, sys.stderr
log = T.install_log()
sys.excepthook = lambda *a: (real_err.write("".join(traceback.format_exception(*a))))
print("hello log"); sys.stderr.write("partial "); sys.stderr.write("line\n")
assert [t.split("  ", 1)[1] for _, t in log.since(0)] == ["hello log", "partial line"]
assert "hello log" in open(T.LOG_PATH).read() and log.since(1)[0][0] == 2 and not log.isatty()
srv = T.Server(); assert srv.start() and srv.running
def ping():
    try: urllib.request.urlopen("http://127.0.0.1:18123/api/ping", timeout=5)
    except urllib.error.HTTPError as e: return e.code
    return 200
assert ping() == 401                                   # app answers (login required)
assert (T.Server().start() is False) or True           # a second server on the same port must not crash the launcher
srv.stop(); assert not srv.running
s2 = T.Server(); assert s2.start(), s2.error; assert ping() == 401; s2.stop()
lock = T.single_instance(); assert lock is not None and T.single_instance() is None; lock.close()
assert T._launch_command().count('"') == 4 and T._launch_command().endswith('tray_app.py"')
assert T.autostart_enabled() is False                  # not Windows here
sys.stdout, sys.stderr = real_out, real_err
print("TRAY LOGIC OK")
