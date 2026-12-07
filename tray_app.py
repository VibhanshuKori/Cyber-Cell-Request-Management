"""CDR Request Management - background launcher with a system-tray icon (Windows; also runs elsewhere).

* No console window: start it with  pythonw tray_app.py  (or start_tray.bat).  The server keeps running in the background.
* Tray icon menu: Open in browser / Show console (live log window) / Open data folder / Start with Windows / Restart server / Exit.
* Closing or minimising the console window only hides it to the tray; the server is stopped only by "Exit" (asks to confirm).
* "Start with Windows" adds a per-user startup entry (HKCU ...\\Run), so the app is started again after every restart / log-on.
* Needs:  pip install pystray pillow   (tkinter ships with the python.org Windows installer).

Command line:  --install-autostart | --remove-autostart | --console (plain console server, no tray)
"""
import os, sys, threading, collections, socket, time, webbrowser, traceback

BASE = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE)
if BASE not in sys.path:
    sys.path.insert(0, BASE)
DATA_DIR = os.environ.get("CDR_DATA_DIR", os.path.join(BASE, "data"))
LOG_PATH = os.path.join(DATA_DIR, "cdr_manager.log")
APP_NAME = "CDRManager"
HOST = os.environ.get("CDR_HOST", "0.0.0.0")
PORT = int(os.environ.get("CDR_PORT", "8080"))
LOCK_PORT = int(os.environ.get("CDR_TRAY_LOCK_PORT", "47831"))


# ------------------------------------------------------------------ log capture (pythonw has no stdout / stderr)
class LogBuffer:
    """File-like object that keeps the last lines in memory (for the console window) and appends them to data/cdr_manager.log."""
    def __init__(self, path, keep=3000):
        self.lines = collections.deque(maxlen=keep)
        self.seq = 0
        self._lock = threading.Lock()
        self._part = ""
        self._f = None
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if os.path.exists(path) and os.path.getsize(path) > 5 * 1024 * 1024:
                os.replace(path, path + ".1")
            self._f = open(path, "a", encoding="utf-8", buffering=1)
        except OSError:
            self._f = None

    encoding = "utf-8"

    def isatty(self):
        return False

    def flush(self):
        pass

    def write(self, text):
        if not text:
            return 0
        with self._lock:
            self._part += str(text)
            while "\n" in self._part:
                line, self._part = self._part.split("\n", 1)
                line = line.rstrip("\r")
                self.seq += 1
                stamp = time.strftime("%Y-%m-%d %H:%M:%S")
                self.lines.append((self.seq, "%s  %s" % (stamp, line)))
                if self._f:
                    try:
                        self._f.write("%s  %s\n" % (stamp, line))
                    except OSError:
                        pass
        return len(text)

    def since(self, seq):
        with self._lock:
            return [(n, t) for n, t in self.lines if n > seq]


LOG = None


def install_log():
    global LOG
    if LOG is None:
        LOG = LogBuffer(LOG_PATH)
        sys.stdout = LOG                  # pythonw has no console: send print() / tracebacks to the log window and data/cdr_manager.log
        sys.stderr = LOG
    return LOG


# ------------------------------------------------------------------ the web server in a background thread
class Server:
    def __init__(self):
        self.srv, self.thread, self.stop_evt, self.error = None, None, None, ""

    @property
    def running(self):
        return bool(self.thread and self.thread.is_alive())

    def start(self):
        import app as A                      # creates / migrates the database on first import
        self.error = ""
        try:
            try:
                from waitress import create_server
                self.srv = create_server(A.app, host=HOST, port=PORT, threads=8)
                self._run = self.srv.run
                self._close = self.srv.close
                kind = "waitress"
            except ImportError:
                from werkzeug.serving import make_server
                self.srv = make_server(HOST, PORT, A.app, threaded=True)
                self._run = self.srv.serve_forever
                self._close = lambda: (self.srv.shutdown(), self.srv.server_close())
                kind = "werkzeug (install waitress for production use)"
        except (OSError, SystemExit) as e:        # werkzeug calls sys.exit() when the port is taken
            self.error = "Cannot start the server on port %d (is another copy already running?): %s" % (PORT, e)
            print(self.error)
            return False
        self.stop_evt = threading.Event()
        A.start_background(self.stop_evt)
        self.thread = threading.Thread(target=self._serve, name="web-server", daemon=True)
        self.thread.start()
        print("CDR Manager started on http://%s:%d  [%s]" % (HOST, PORT, kind))
        return True

    def _serve(self):
        try:
            self._run()
        except Exception:
            self.error = traceback.format_exc()
            print(self.error)

    def stop(self):
        try:
            if self.stop_evt:
                self.stop_evt.set()
            self._close()
        except Exception as e:
            print("stop:", e)
        if self.thread:
            self.thread.join(timeout=8)
        print("CDR Manager stopped")


def app_url():
    return "http://127.0.0.1:%d/" % PORT


# ------------------------------------------------------------------ start with Windows (per-user, no admin rights)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _launch_command():
    exe = sys.executable
    if os.name == "nt":
        w = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(w):
            exe = w
    return '"%s" "%s"' % (exe, os.path.join(BASE, "tray_app.py"))


def autostart_enabled():
    if os.name != "nt":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return bool(winreg.QueryValueEx(k, APP_NAME)[0])
    except OSError:
        return False


def set_autostart(on):
    if os.name != "nt":
        raise RuntimeError("Start with Windows is available on Windows only")
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, _launch_command())
        else:
            try:
                winreg.DeleteValue(k, APP_NAME)
            except OSError:
                pass


# ------------------------------------------------------------------ only one copy at a time
def single_instance():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR), 1) if os.name == "nt" else None
        s.bind(("127.0.0.1", LOCK_PORT))
        s.listen(1)
        return s
    except OSError:
        return None


# ------------------------------------------------------------------ icon image
def make_icon():
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((2, 2, 61, 61), 12, fill=(23, 64, 139, 255))
    d.polygon([(32, 10), (50, 18), (50, 34), (32, 54), (14, 34), (14, 18)], fill=(255, 255, 255, 255))
    d.polygon([(32, 17), (44, 22), (44, 33), (32, 47), (20, 33), (20, 22)], fill=(23, 64, 139, 255))
    return im


# ------------------------------------------------------------------ GUI (tkinter console window + pystray icon)
def run_gui():
    import queue
    import tkinter as tk
    from tkinter import messagebox, scrolledtext

    install_log()
    lock = single_instance()
    if lock is None:                                   # already running -> just open the browser
        webbrowser.open(app_url())
        return 0
    server = Server()
    server.start()

    root = tk.Tk()
    root.withdraw()
    calls = queue.Queue()
    ui = {"win": None, "txt": None, "seq": 0}

    def post(fn):
        calls.put(fn)

    def pump():
        while True:
            try:
                calls.get_nowait()()
            except queue.Empty:
                break
            except Exception:
                print(traceback.format_exc())
        refresh_log()
        root.after(300, pump)

    def hide_log():
        if ui["win"]:
            ui["win"].withdraw()

    def refresh_log():
        w, t = ui["win"], ui["txt"]
        if not w or w.state() == "withdrawn":
            return
        new = LOG.since(ui["seq"])
        if new:
            t.configure(state="normal")
            for n, line in new:
                t.insert("end", line + "\n")
                ui["seq"] = n
            if int(t.index("end-1c").split(".")[0]) > 4000:
                t.delete("1.0", "1000.0")
            t.see("end")
            t.configure(state="disabled")

    def show_log():
        if ui["win"] is None:
            w = tk.Toplevel(root)
            w.title("CDR Manager - console (closing / minimising hides it to the system tray)")
            w.geometry("980x520")
            t = scrolledtext.ScrolledText(w, state="disabled", font=("Consolas", 10), wrap="none", bg="#101418", fg="#d6e2f0")
            t.pack(fill="both", expand=True)
            bar = tk.Frame(w)
            bar.pack(fill="x")
            tk.Button(bar, text="Open in browser", command=open_browser).pack(side="left", padx=4, pady=4)
            tk.Button(bar, text="Hide to tray", command=hide_log).pack(side="left", padx=4, pady=4)
            tk.Label(bar, text="Log file: " + LOG_PATH, fg="#555").pack(side="left", padx=10)
            w.protocol("WM_DELETE_WINDOW", hide_log)
            w.bind("<Unmap>", lambda e: hide_log() if e.widget is w and w.state() == "iconic" else None)
            ui["win"], ui["txt"], ui["seq"] = w, t, 0
        w = ui["win"]
        w.deiconify()
        w.lift()
        ui["seq"] = 0
        ui["txt"].configure(state="normal")
        ui["txt"].delete("1.0", "end")
        ui["txt"].configure(state="disabled")
        refresh_log()

    def open_browser():
        webbrowser.open(app_url())

    def open_data():
        try:
            os.startfile(DATA_DIR)           # Windows
        except AttributeError:
            webbrowser.open("file://" + DATA_DIR)

    def restart():
        def work():
            print("Restarting the server ...")
            server.stop()
            server.start()
            if icon:
                icon.notify("CDR Manager restarted" if server.running else "Restart failed - see the console", "CDR Manager")
        threading.Thread(target=work, daemon=True).start()

    def do_exit():
        if messagebox.askyesno("Exit CDR Manager", "Stop the CDR Manager server?\nAll logged-in users will be disconnected and nobody can use it until it is started again.", parent=ui["win"] or root):
            server.stop()
            if icon:
                icon.stop()
            root.quit()

    def toggle_autostart():
        try:
            set_autostart(not autostart_enabled())
            if icon:
                icon.notify("Will start automatically with Windows" if autostart_enabled() else "Automatic start switched off", "CDR Manager")
        except Exception as e:
            messagebox.showerror("Start with Windows", str(e))

    icon = None
    try:
        import pystray
        from pystray import MenuItem as Item
        menu = pystray.Menu(
            Item("Open CDR Manager in browser", lambda: post(open_browser), default=True),
            Item("Show console / log", lambda: post(show_log)),
            Item("Open data folder", lambda: post(open_data)),
            pystray.Menu.SEPARATOR,
            Item("Start with Windows", lambda: post(toggle_autostart), checked=lambda it: autostart_enabled(), visible=os.name == "nt"),
            Item("Restart server", lambda: post(restart)),
            pystray.Menu.SEPARATOR,
            Item("Exit", lambda: post(do_exit)),
        )
        icon = pystray.Icon(APP_NAME, make_icon(), "CDR Manager (running)", menu)
        icon.run_detached()
        if os.name == "nt" and not autostart_enabled():
            print("Tip: tray icon > 'Start with Windows' makes the app start again after every restart.")
        try:
            icon.notify("Running in the background. Use this icon to open it, view the console or exit.", "CDR Manager")
        except Exception:
            pass
    except ImportError:
        print("pystray / pillow are not installed (pip install pystray pillow) - showing the console window instead of a tray icon.")
        show_log()
    if not server.running:
        post(show_log)
    root.after(300, pump)
    root.mainloop()
    return 0


def main(argv):
    if "--install-autostart" in argv:
        set_autostart(True)
        print("Installed: CDR Manager will start automatically when you log on to Windows.\n  " + _launch_command())
        return 0
    if "--remove-autostart" in argv:
        set_autostart(False)
        print("Removed the automatic start entry.")
        return 0
    if "--console" in argv:
        import app as A
        A.main()
        return 0
    return run_gui()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
