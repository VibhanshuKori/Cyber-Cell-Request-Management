# -*- coding: utf-8 -*-
"""
ADVANCED CDR ANALYZER  v3.4  -  Consolidated Telecom Analysis
=============================================================
For every investigation case it produces ONE Excel workbook:
    <CaseNumber>_Consolidated_Telecom_Analysis.xlsx
containing a REPORT INDEX sheet, 115+ report sheets (CDR, IPDR, IMEI, Cell ID, Tower, Multi-CDR link,
VoIP, Internet calling, Tower dump, Location intelligence, Timeline, automated investigation reports)
and the original operator records copied unchanged.

Modules:
    telecom_parser.py   - reads Airtel / Vi / Jio / BSNL CDR, IPDR, IMEI CDR, tower dumps
    telecom_reports.py  - report engine (add a report = add one decorated function)
    telecom_export.py   - Excel workbook writer (XlsxWriter, constant memory)
    cdr_analyzer.py     - this file: window (GUI) and command line

Usage:
    python cdr_analyzer.py
    python cdr_analyzer.py <file or folder> --case 738/2026 --ps Kuthla --district Katni --suspect "Name"
                           [--out folder] [--celldb "<Cell ID Database folder>"] [--no-individual]
"""
import os
import re
import sys
import threading
import traceback
import datetime as dt

import pandas as pd

import telecom_parser as TP
import telecom_reports as TR
import telecom_export as TE
import telecom_celldb as TC
import telecom_archive as TA

VERSION = "3.4"


def collect_files(path, out_dir=None):
    if os.path.isfile(path):
        return [path]
    files = []
    for root, dirs, fs in os.walk(path):
        if out_dir and os.path.abspath(root).startswith(os.path.abspath(out_dir)):
            continue
        if "CDR_Reports" in root or "Telecom_Analysis" in root:
            continue
        for f in fs:
            fl = f.lower()
            if (fl.endswith(TP.SUPPORTED) or fl.endswith(TA.ARCH_EXT)) and "report" not in fl and "telecom_analysis" not in fl and not f.startswith("~$"):
                files.append(os.path.join(root, f))
    return sorted(files)


def safe(s):
    return re.sub(r'[\\/:*?"<>|\s]+', "_", str(s)).strip("_")[:60]


def process(path, case, out_dir=None, log=print, files=None, prog=None, store=None):
    """files: optional list of selected files (default: every file found under path).
    prog(percent, text): optional progress callback (0-100).
    store: optional dict - receives 'cd' (CaseData), 'results' (list of reports with DataFrames),
           'workbook', 'individual' (list of individual workbook paths), 'skipped' (for backend use)."""
    def P(pc, txt=""):
        if prog:
            prog(min(100.0, max(0.0, pc)), txt)

    path = os.path.abspath(path)
    base_dir = os.path.dirname(path) if os.path.isfile(path) else path
    out_dir = out_dir or os.path.join(base_dir, "Telecom_Analysis_Output")
    os.makedirs(out_dir, exist_ok=True)
    if files is None:
        files = collect_files(path, out_dir)
    if not files:
        raise RuntimeError("No file selected.")
    log(f"Files selected: {len(files)}")
    ind = case.get("individual", True)
    # progress share of each stage
    S_READ, S_CELL, S_REP, S_WRITE = (0, 25), (25, 30), (30, 55), (55, 75) if ind else (55, 100)
    items, skipped, data_files = [], [], set()
    for i, f in enumerate(files, 1):
        rel = os.path.relpath(f, base_dir)
        P(S_READ[0] + (S_READ[1] - S_READ[0]) * (i - 1) / len(files), f"Reading {i}/{len(files)}: {os.path.basename(f)}")
        try:
            its = TP.load_file(f)
            if not its:
                skipped.append((rel, TP.empty_reason(f)))
                log(f"[{i}/{len(files)}] skipped: {rel}")
                continue
            items += its
            if any(x[1] not in ("CGNAT", "DNS") for x in its):
                data_files.add(f)
            log(f"[{i}/{len(files)}] read: {rel}  ({sum(len(x[2]) for x in its)} records, {its[0][1]})")
        except Exception as e:
            skipped.append((rel, str(e)[:200]))
            log(f"[{i}/{len(files)}] error: {rel}: {e}")
    if not items:
        raise RuntimeError("No CDR / IPDR records were recognised. " + (skipped[0][1] if skipped else ""))
    cellinfo = {}
    celldb_dir = case.get("celldb") or TC.DEFAULT_DB
    if os.path.isdir(celldb_dir):
        log(f"Matching Cell IDs with: {celldb_dir}")
        P(S_CELL[0], "Matching Cell IDs with the Cell ID Database...")
        cells = set()
        for it in items:
            for col in ("Cell ID", "Last Cell ID"):
                if col in it[2]:
                    cells |= set(it[2][col])
        try:
            cellinfo = TC.CellDB(celldb_dir, log=log).lookup(cells - {""})
        except Exception as e:
            log(f"  Cell ID Database error: {e}")
    else:
        log(f"Cell ID Database folder not found ({celldb_dir}) - tower details only from the CDR")
    cd = TR.CaseData(items, case, cellinfo)
    cd.skipped = skipped
    labels = sorted({lab for lab, kind, *_ in items if kind not in ("CGNAT", "DNS")})
    log(f"Targets: {', '.join(labels) or '-'} | CDR {len(cd.cdr)} | IPDR {len(cd.ipdr)} | Tower dump {len(cd.dump)} records")
    log("Running reports...")
    results = TE.run_reports(cd, log, prog=lambda d, t: P(S_REP[0] + (S_REP[1] - S_REP[0]) * d / t,
                                                           f"Preparing reports {d}/{t}"))
    # skipped files as an extra entry in the index
    if skipped:
        results.append({"category": "Processing Log", "sheet": "Skipped_Files", "title": "Files Skipped (with reason)",
                        "desc": "Files that were not used and why.", "fn": None, "no": len(results) + 1,
                        "df": pd.DataFrame(skipped, columns=["File", "Reason"]), "status": "Completed"})
    case_no = case.get("case") or "CASE_" + dt.datetime.now().strftime("%Y%m%d_%H%M%S")

    def free_path(p):
        if os.path.exists(p):
            try:
                os.rename(p, p)            # file not open in Excel?
            except OSError:
                p = p.replace(".xlsx", dt.datetime.now().strftime("_%H%M%S.xlsx"))
        return p

    # target groups (one individual workbook each); CGNAT / DNS data is added to every group
    groups = {}
    specials = [it for it in items if it[1] in ("CGNAT", "DNS")]
    for it in items:
        if it[1] not in ("CGNAT", "DNS"):
            groups.setdefault(it[0], []).append(it)
    groups = {k: v + specials for k, v in groups.items()}
    single = len(data_files) == 1          # only ONE file processed -> only the individual workbook
    if store is not None:
        store.update({"cd": cd, "results": results, "workbook": "", "individual": [], "skipped": skipped})
    out = ""
    write_prog = lambda d, t: P(S_WRITE[0] + (S_WRITE[1] - S_WRITE[0]) * d / t, f"Writing sheet {d}/{t}")
    done = sum(1 for r in results if r["status"] == "Completed")
    log(f"Reports with data: {done} / {len(results)}")

    if single and len(groups) == 1:
        # one file, one target: the full analysis IS the individual workbook (no consolidated workbook)
        lab = next(iter(groups))
        sub = dict(case)
        sub["suspect"] = case.get("suspect") or str(lab)
        out = free_path(os.path.join(out_dir, f"{safe(case_no)}_{safe(lab)}_Individual_Telecom_Analysis.xlsx"))
        S_WRITE = (55, 100)
        log("Only one file - writing the individual workbook (no consolidated workbook)...")
        TE.export_workbook(out, cd, results, sub, log, prog=write_prog)
        log(f"Saved: {out}")
        if store is not None:
            store["workbook"] = out
            store["individual"].append(out)
        P(100, "Completed")
        return out_dir, out

    if not single:
        out = free_path(os.path.join(out_dir, f"{safe(case_no)}_Consolidated_Telecom_Analysis.xlsx"))
        log("Writing consolidated Excel workbook...")
        TE.export_workbook(out, cd, results, case, log, prog=write_prog)
        log(f"Saved: {out}")
        if store is not None:
            store["workbook"] = out
    else:
        log("Only one file (with several targets) - individual workbooks only, no consolidated workbook")

    # ---- individual workbook for every target / file ----
    if case.get("individual", True) or single:
        for k, (lab, its) in enumerate(groups.items(), 1):
            P(75 + 25 * (k - 1) / len(groups), f"Individual workbook {k}/{len(groups)}: {lab}")
            sub = dict(case)
            sub["suspect"] = (case.get("suspect") + " / " if case.get("suspect") else "") + str(lab)
            log(f"Individual report {k}/{len(groups)}: {lab}")
            cdi = TR.CaseData(its, sub, cellinfo)
            cdi.skipped = []
            res = TE.run_reports(cdi, None)
            p = free_path(os.path.join(out_dir, f"{safe(case_no)}_{safe(lab)}_Individual_Telecom_Analysis.xlsx"))
            TE.export_workbook(p, cdi, res, sub, lambda m: None)
            log(f"  Saved: {p}")
            out = out or p
            if store is not None:
                store["individual"].append(p)
                store["workbook"] = store["workbook"] or p
    P(100, "Completed")
    return out_dir, out


# ======================================================================================
# DRAG & DROP (Windows: built-in WM_DROPFILES, no extra package; else tkinterdnd2 if installed)
# ======================================================================================
def enable_drop_windows(root, callback):
    """Windows built-in WM_DROPFILES (no extra package). Returns (ok, message)."""
    if os.name != "nt":
        return False, "not Windows"
    try:
        import ctypes
        from ctypes import wintypes
        user32, shell32 = ctypes.windll.user32, ctypes.windll.shell32
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        set_proc = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
        set_proc.restype = ctypes.c_void_p
        set_proc.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        user32.CallWindowProcW.restype = LRESULT
        user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                           wintypes.LPARAM]
        user32.GetParent.restype = wintypes.HWND
        user32.GetParent.argtypes = [wintypes.HWND]
        shell32.DragQueryFileW.restype = ctypes.c_uint
        shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint]
        shell32.DragFinish.argtypes = [ctypes.c_void_p]
        shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
        # let a non-admin Explorer drop onto this window even if it runs as administrator
        try:
            user32.ChangeWindowMessageFilterEx.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.DWORD, ctypes.c_void_p]
        except Exception:
            pass
        root.update_idletasks()
        client = root.winfo_id()
        frame = user32.GetParent(client) or int(root.wm_frame(), 16)
        WM_DROPFILES, WM_COPYDATA, WM_COPYGLOBALDATA, GWL_WNDPROC = 0x0233, 0x004A, 0x0049, -4
        root._drop_keep = []
        for hwnd in {int(frame), int(client)}:
            old = {}

            def proc(h, msg, wp, lp, old=old):
                if msg == WM_DROPFILES:
                    try:
                        n = shell32.DragQueryFileW(wp, 0xFFFFFFFF, None, 0)
                        paths = []
                        for i in range(n):
                            ln = shell32.DragQueryFileW(wp, i, None, 0) + 1
                            buf = ctypes.create_unicode_buffer(ln)
                            shell32.DragQueryFileW(wp, i, buf, ln)
                            paths.append(buf.value)
                        shell32.DragFinish(wp)
                        root.after(10, callback, paths)
                    except Exception as e:
                        root.after(10, callback, [], str(e))
                    return 0
                return user32.CallWindowProcW(old["p"], h, msg, wp, lp)

            cb = WNDPROC(proc)
            root._drop_keep.append(cb)            # keep a reference (else it is garbage collected)
            old["p"] = set_proc(hwnd, GWL_WNDPROC, ctypes.cast(cb, ctypes.c_void_p))
            try:
                for m in (WM_DROPFILES, WM_COPYDATA, WM_COPYGLOBALDATA):
                    user32.ChangeWindowMessageFilterEx(hwnd, m, 1, None)
            except Exception:
                pass
            shell32.DragAcceptFiles(hwnd, True)
        return True, "Windows built-in drop"
    except Exception as e:
        return False, f"Windows drop could not start: {e}"


def dnd_register_all(widget, handler):
    """tkinterdnd2: register a widget and all its children as drop targets"""
    try:
        from tkinterdnd2 import DND_FILES
    except Exception:
        return
    stack = [widget]
    while stack:
        w = stack.pop()
        try:
            if not getattr(w, "_dnd_done", False):
                w.drop_target_register(DND_FILES)
                w.dnd_bind("<<Drop>>", handler)
                w._dnd_done = True
        except Exception:
            pass
        stack.extend(w.winfo_children())


# ======================================================================================
# GUI
# ======================================================================================
def gui():
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk

    root, dnd = None, {"mode": None, "msg": ""}
    try:
        from tkinterdnd2 import TkinterDnD
        root = TkinterDnD.Tk()
        dnd["mode"] = "tkdnd"
    except Exception as e:
        dnd["msg"] = f"tkinterdnd2 not available ({str(e)[:80]})"
        root = None
    root = root or tk.Tk()
    root.title(f"Advanced CDR Analyzer v{VERSION} - Consolidated Telecom Analysis  |  Developed by : Vibhanshu Kori, Mobile : +919407146888")
    root.geometry("920x860")              # size used when the user restores the window
    try:
        root.state("zoomed")               # open maximised (full screen with title bar + taskbar) on Windows
    except Exception:
        try:
            root.attributes("-zoomed", True)
        except Exception:
            root.geometry(f"{root.winfo_screenwidth()}x{root.winfo_screenheight()}+0+0")
    sel = {"path": None, "out": None}
    filevars = []                      # [(path, BooleanVar)]
    origin = {}                        # extracted file -> (folder of the archive, text shown in the list)
    archives_added = set()

    top = tk.Frame(root)
    top.pack(fill="x")
    tk.Label(top, text="Advanced CDR Analyzer - Consolidated Telecom Analysis", font=("Arial", 14, "bold"),
             padx=10, pady=6).pack(side="left")
    tk.Label(root, text="One Excel workbook per case: REPORT INDEX + report sheets + original records.",
             font=("Arial", 9), padx=10).pack(anchor="w")
    tk.Label(root, text="Developed by : Vibhanshu Kori, Mobile : +919407146888", font=("Arial", 10, "bold"),
             fg="#C00000", bg="#F2F2F2", pady=3).pack(side="bottom", fill="x")

    frm = tk.LabelFrame(root, text=" Case Details ", padx=8, pady=6, font=("Arial", 9, "bold"))
    frm.pack(fill="x", padx=10, pady=4)
    fields = {}
    for i, (k, lab) in enumerate([("case", "Case Number"), ("ps", "Police Station"), ("district", "District"),
                                  ("suspect", "Suspect Name / Mobile")]):
        tk.Label(frm, text=lab, font=("Arial", 9)).grid(row=i // 2, column=(i % 2) * 2, sticky="w", padx=4, pady=3)
        e = tk.Entry(frm, width=34)
        e.grid(row=i // 2, column=(i % 2) * 2 + 1, padx=4, pady=3)
        fields[k] = e

    dbf = tk.Frame(frm)
    dbf.grid(row=2, column=0, columnspan=4, sticky="we", pady=3)
    tk.Label(dbf, text="Cell ID Database", font=("Arial", 9)).pack(side="left", padx=4)
    dbvar = tk.StringVar(value=TC.DEFAULT_DB)
    tk.Entry(dbf, textvariable=dbvar, width=70).pack(side="left", padx=4)

    def pick_db():
        p = filedialog.askdirectory(title="Select the Cell ID Database folder (.db files)")
        if p:
            dbvar.set(p)
    tk.Button(dbf, text="Browse", command=pick_db).pack(side="left", padx=4)
    indvar = tk.BooleanVar(value=True)
    tk.Checkbutton(frm, text="Also create an individual workbook for every target / file",
                   variable=indvar).grid(row=3, column=0, columnspan=4, sticky="w")

    btns = tk.Frame(root, padx=10)
    btns.pack(fill="x")
    lbl = tk.Label(root, text="No file added yet - use + Add Files / + Add Folder or drag & drop", fg="#1F3864", padx=10, anchor="w", font=("Arial", 9, "bold"))
    olbl = tk.Label(root, text="Output: 'Telecom_Analysis_Output' folder next to the input", padx=10, anchor="w",
                    font=("Arial", 9))
    opn = tk.BooleanVar(value=True)

    # ---- file list with check boxes ----
    lf = tk.LabelFrame(root, text=" Files (untick a file to leave it out) ", padx=6, pady=4, font=("Arial", 9, "bold"))
    lbar = tk.Frame(lf)
    lbar.pack(fill="x")
    cnt = tk.Label(lbar, text="0 of 0 files selected", font=("Arial", 9), anchor="w")
    cnt.pack(side="left")
    holder = tk.Frame(lf)
    holder.pack(fill="both", expand=True)
    canvas = tk.Canvas(holder, height=150, highlightthickness=0, bg="white")
    vsb = tk.Scrollbar(holder, orient="vertical", command=canvas.yview)
    inner = tk.Frame(canvas, bg="white")
    inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.create_window((0, 0), window=inner, anchor="nw")
    canvas.configure(yscrollcommand=vsb.set)
    canvas.pack(side="left", fill="both", expand=True)
    vsb.pack(side="right", fill="y")
    canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(int(-e.delta / 120), "units"))

    def update_count(*_):
        n = sum(v.get() for _, v in filevars)
        cnt.config(text=f"{n} of {len(filevars)} files selected")

    def fill_list(files, base, add=False):
        if not add:
            for w in inner.winfo_children():
                w.destroy()
            filevars.clear()
        have = {os.path.normcase(os.path.abspath(f)) for f, _ in filevars}
        for f in files:
            if os.path.normcase(os.path.abspath(f)) in have:
                continue
            have.add(os.path.normcase(os.path.abspath(f)))
            v = tk.BooleanVar(value=True)
            v.trace_add("write", update_count)
            try:
                size = os.path.getsize(f) / 1024
                sz = f"{size / 1024:.1f} MB" if size > 1024 else f"{size:.0f} KB"
            except OSError:
                sz = ""
            if f in origin:
                shown = origin[f][1]
            else:
                try:
                    shown = os.path.relpath(f, base) if base and not os.path.relpath(f, base).startswith("..") else f
                except ValueError:                       # other drive
                    shown = f
            tk.Checkbutton(inner, text=f"{shown}    ({sz})", variable=v, anchor="w", bg="white",
                           font=("Arial", 9)).pack(fill="x", anchor="w")
            filevars.append((f, v))
        update_count()
        if dnd["mode"] == "tkdnd":
            dnd_register_all(inner, dnd_handler)

    def set_all(val):
        for _, v in filevars:
            v.set(val)
    def clear_list():
        fill_list([], None)
        origin.clear()
        archives_added.clear()
        sel["path"] = None
        lbl.config(text="No file added yet - use + Add Files / + Add Folder or drag & drop")
    def add_files():
        ps = filedialog.askopenfilenames(title="Add CDR / IPDR / IMEI / tower dump files (Ctrl / Shift for many)",
                                         filetypes=[("Telecom / compressed files", "*.csv *.txt *.xlsx *.xls *.gz *.zip *.7z *.rar *.tar *.tgz"),
                                                    ("All files", "*.*")])
        if ps:
            on_drop(list(ps))

    def add_folder():
        p = filedialog.askdirectory(title="Add all files of a folder")
        if p:
            on_drop([p])
    tk.Button(lbar, text=" + Add Files ", command=add_files, fg="#1F3864").pack(side="left", padx=(12, 2))
    tk.Button(lbar, text=" + Add Folder ", command=add_folder, fg="#1F3864").pack(side="left", padx=2)
    tk.Button(lbar, text="Clear List", command=clear_list).pack(side="right", padx=2)
    tk.Button(lbar, text="Deselect All", command=lambda: set_all(False)).pack(side="right", padx=2)
    tk.Button(lbar, text="Select All", command=lambda: set_all(True)).pack(side="right", padx=2)

    # ---- progress bar ----
    pf = tk.Frame(root, padx=10)
    pbar = ttk.Progressbar(pf, orient="horizontal", mode="determinate", maximum=100)
    ptxt = tk.Label(pf, text="Ready", font=("Arial", 9), anchor="w", width=50)
    pct = tk.Label(pf, text="0 %", font=("Arial", 9, "bold"), width=6)

    def set_prog(p, txt):
        pbar["value"] = p
        pct.config(text=f"{p:.0f} %")
        if txt:
            ptxt.config(text=txt)

    log = scrolledtext.ScrolledText(root, height=12, font=("Consolas", 9))

    def write(m):
        log.insert("end", m + "\n")
        log.see("end")

    def pick_out():
        p = filedialog.askdirectory(title="Where should the workbook be saved?")
        if p:
            sel["out"] = p
            olbl.config(text="Output: " + p)

    def clear_output():
        if str(go["state"]) == "disabled":
            messagebox.showinfo("Busy", "Please wait until the current run is finished.")
            return
        log.delete("1.0", "end")
        set_prog(0, "Ready")

    def run():
        if not sel["path"]:
            messagebox.showwarning("Add files", "Please add files first: + Add Files / + Add Folder or drag & drop.")
            return
        chosen = [f for f, v in filevars if v.get()]
        if not chosen:
            messagebox.showwarning("Select", "No file is ticked. Tick at least one file.")
            return
        case = {k: e.get().strip() for k, e in fields.items()}
        case["celldb"] = dbvar.get().strip()
        case["individual"] = indvar.get()
        go.config(state="disabled")
        log.delete("1.0", "end")
        set_prog(0, "Starting...")

        def work():
            try:
                od, out = process(sel["path"], case, sel["out"], log=lambda m: root.after(0, write, m), files=chosen,
                                  prog=lambda p, t: root.after(0, set_prog, p, t))
                root.after(0, write, f"\nDone.\nWorkbook: {out}")
                if opn.get() and os.name == "nt":
                    os.startfile(od)
            except Exception as e:
                root.after(0, write, "\nERROR: " + str(e) + "\n" + traceback.format_exc())
                root.after(0, set_prog, pbar["value"], "Stopped with an error - see the messages below")
            finally:
                root.after(0, lambda: go.config(state="normal"))

        threading.Thread(target=work, daemon=True).start()

    def open_archive(arc):
        """extract an archive (asking for the password if needed) -> list of extracted data files"""
        key = os.path.normcase(os.path.abspath(arc))
        if key in archives_added:
            write(f"Already in the list: {arc}")
            return []
        name = os.path.basename(arc)
        ptxt.config(text=f"Opening {name} ...")
        root.update_idletasks()
        pw, tries = None, 0
        while True:
            dest = TA.new_temp_dir(arc)
            try:
                got = TA.extract(arc, dest, pw)
                break
            except TA.PasswordNeeded:
                pw = simpledialog.askstring("Password required",
                                            f"'{name}' is password protected.\n\nEnter the password:",
                                            show="*", parent=root)
                if pw is None:
                    write(f"Skipped (no password given): {name}")
                    return []
            except TA.WrongPassword:
                tries += 1
                if tries >= 5:
                    messagebox.showerror("Wrong password", f"Wrong password for '{name}'. The file was not added.")
                    return []
                pw = simpledialog.askstring("Wrong password",
                                            f"The password for '{name}' is not correct.\n\nEnter the password again:",
                                            show="*", parent=root)
                if pw is None:
                    write(f"Skipped (no password given): {name}")
                    return []
            except TA.ArchiveError as e:
                messagebox.showerror("Cannot open", f"'{name}' could not be opened:\n{e}")
                return []
        archives_added.add(key)
        adir = os.path.dirname(os.path.abspath(arc))
        for f, inner in got:
            origin[f] = (adir, f"{name}  >  {inner}")
        write(f"Opened {name}: {len(got)} data file(s)" + (" (password accepted)" if pw else ""))
        ptxt.config(text="Ready")
        if not got:
            messagebox.showinfo("No data files", f"'{name}' has no CSV / TXT / Excel files inside.")
        return [f for f, _ in got]

    def dnd_handler(event):
        root.after(10, on_drop, list(root.tk.splitlist(event.data)))
        return event.action

    def on_drop(paths, err=None):
        if err:
            write(f"Drag & drop error: {err}")
            return
        if str(go["state"]) == "disabled":
            write("Please wait until the current run is finished, then add files.")
            return
        if paths:
            write(f"Added {len(paths)} item(s): " + ", ".join(os.path.basename(p.rstrip('/\\')) or p for p in paths[:5])
                  + (" ..." if len(paths) > 5 else ""))
        files = []
        for p in paths:
            p = p.strip().strip("{}").strip('"')
            if os.path.isdir(p):
                found = collect_files(p, sel["out"])
            elif os.path.isfile(p):
                found = [p]
            else:
                continue
            for f in found:
                if TA.is_archive(f):
                    files += open_archive(f)
                else:
                    files.append(f)
        if not files:
            if not any(TA.is_archive(p) for p in paths):
                messagebox.showinfo("No files", "No CDR / IPDR files (csv, txt, xlsx, xls, gz, zip, 7z, rar) found.")
            return
        allf = [f for f, _ in filevars] + files
        dirs = [origin[f][0] if f in origin else os.path.dirname(os.path.abspath(f)) for f in allf]
        try:
            base = os.path.commonpath(dirs)
        except ValueError:                           # files on different drives
            base = dirs[-1]
        if len(paths) == 1 and os.path.isdir(paths[0]) and len(allf) == len(files):
            base = os.path.abspath(paths[0])
        sel["path"] = base
        fill_list(files, base, add=True)
        lbl.config(text=f"{len(filevars)} file(s) in the list   |   Output under: {base}")

    tk.Button(btns, text="  Output Folder (optional)  ", command=pick_out).pack(side="left", padx=4, pady=6)
    go = tk.Button(btns, text="  Generate Workbook  ", command=run, bg="#1F3864", fg="white", font=("Arial", 10, "bold"))
    go.pack(side="right", padx=4)
    tk.Button(btns, text="  Clear Output  ", command=clear_output).pack(side="right", padx=4)
    lbl.pack(fill="x")
    olbl.pack(fill="x")
    lf.pack(fill="both", padx=10, pady=4)
    tk.Checkbutton(root, text="Open the output folder when finished", variable=opn).pack(anchor="w", padx=10)
    pf.pack(fill="x", pady=2)
    ptxt.pack(side="left")
    pct.pack(side="right")
    pbar.pack(side="right", fill="x", expand=True, padx=6)
    log.pack(fill="both", expand=True, padx=10, pady=6)
    if dnd["mode"] == "tkdnd":
        dnd_register_all(root, dnd_handler)
        ok, how = True, "tkinterdnd2"
    else:
        ok, how = enable_drop_windows(root, on_drop)
        how = how if ok else (dnd["msg"] + "; " + how)
    if ok:
        lf.config(text=" Files - drag & drop files / folders / zip anywhere on this window, or use + Add Files "
                       "(untick a file to leave it out) ")
        write(f"Drag & drop is ON ({how}). Drop files, folders or zip files anywhere on this window.")
    else:
        write(f"Drag & drop is OFF: {how}. Use + Add Files / + Add Folder.")
    def on_close():
        TA.cleanup_temp()                      # remove the temporary copies of the zip contents
        root.destroy()
    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()


def main():
    a = sys.argv[1:]
    if not a:
        return gui()
    opts = {"--case": "case", "--ps": "ps", "--district": "district", "--suspect": "suspect", "--out": "out",
            "--celldb": "celldb"}
    case, out, path = {}, None, None
    if "--no-individual" in a:
        case["individual"] = False
        a = [x for x in a if x != "--no-individual"]
    i = 0
    while i < len(a):
        if a[i] in opts and i + 1 < len(a):
            k = opts[a[i]]
            if k == "out":
                out = a[i + 1]
            else:
                case[k] = a[i + 1]
            i += 2
        else:
            path = a[i]
            i += 1
    od, wb = process(path, case, out)
    print("\nWorkbook:", wb)


if __name__ == "__main__":
    main()
