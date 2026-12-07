# -*- coding: utf-8 -*-
"""telecom_export - writes ONE consolidated Excel workbook per case.

* First sheet "REPORT INDEX" with clickable links to every report sheet.
* Every report sheet: title, case details, period, generation time, total records, source files,
  then the result table (or "No Matching Records Found").
* Original operator records are copied unchanged into "ORIG_..." sheets (with original row number).
* Large tables are continued on extra sheets (..._p2) instead of being cut (Excel row limit).
* Written with XlsxWriter in constant-memory mode (fast, low memory for big IPDR files).
"""
import datetime as dt
import math
import re

import pandas as pd
import xlsxwriter

import telecom_reports as TR

EXCEL_ROWS = 1_048_576
HEADER_ROWS = 1                       # row 1 = report title (click -> REPORT INDEX); table header on row 2
TABLE_ROW = HEADER_ROWS               # 0-based row of the table header
MAX_DATA_ROWS = EXCEL_ROWS - TABLE_ROW - 2

PRIORITY = ["CDR_Complete", "Incoming_Calls", "Outgoing_Calls", "Top_Contacts", "Call_Duration", "BParty_Profile",
            "IPDR_Analysis", "IP_Allotment_Summary", "IP_Allocation_Report", "Source_IP", "Destination_IP", "IMEI_Mapping", "Common_IMEI", "Cell_ID",
            "Tower_Analysis", "Common_Tower", "Tower_Dump", "Common_Numbers", "Link_Analysis",
            "Communication_Clusters", "VoIP_Analysis", "Location_Timeline"]

HIGHLIGHT_TEXT = {"Note": "Shared IP", "Classification": "Independently Verified", "Quality Status": "Check", "Status": "Expired",
                  "Is Case Target": "Yes", "Is Target": "Yes", "Contact Is Target": "Yes", "Match": "Target", "Check Digit Valid": "No"}
HIGHLIGHT_NUM = {"Linked Targets": 2, "Contact Linked Targets": 2, "Risk Score (0-100)": 50, "Dumps": 2,
                 "Implied Speed (km/h)": 150, "Gap (hours)": 24, "Handsets": 2, "Numbers Used": 2, "SIMs (IMSI)": 2}
BAR_COLS = {"Total", "Records", "Total Records", "Total Contacts", "Importance Score", "Link Weight", "Night Records",
            "Night Contacts", "Calls", "Records ", "Times", "Data (MB)"}


def ordered_registry():
    by = {r["sheet"]: r for r in TR.REGISTRY}
    first = [by[s] for s in PRIORITY if s in by]
    rest = sorted([r for r in TR.REGISTRY if r["sheet"] not in PRIORITY],
                  key=lambda r: TR.CATEGORIES.index(r["category"]) if r["category"] in TR.CATEGORIES else 99)
    return first + rest


class SheetNamer:
    def __init__(self):
        self.used = {"report index"}

    def __call__(self, name):
        n = re.sub(r"[\[\]\*\?/\\:']", "_", name)[:31]
        base, i = n, 2
        while n.lower() in self.used:
            suf = f"~{i}"
            n = base[:31 - len(suf)] + suf
            i += 1
        self.used.add(n.lower())
        return n


def run_reports(cd, log=print, prog=None):
    """Runs every registered report. Returns list of dicts with df / status.
    prog(done, total) is called after every report (for a progress bar)."""
    results = []
    reg = ordered_registry()
    ipi = None
    if len(getattr(cd, "ipdr", [])) or len(getattr(cd, "dns", [])) or len(getattr(cd, "cgnat", [])):
        try:
            import telecom_ipinfo
            ipi = cd.cache.get("ipinfo") or telecom_ipinfo.IPInfo(log)
            cd.cache["ipinfo"] = ipi
        except Exception as e:
            if log:
                log(f"  IP owner lookup not available: {e}")
    import time as _t
    for i, r in enumerate(reg, 1):
        t0 = _t.time()
        try:
            df = r["fn"](cd)
            if df is None:
                df = pd.DataFrame()
            if ipi is not None and len(df):
                df = telecom_ipinfo.add_owner_columns(df, ipi)
            status = "Completed" if len(df) else "No Matching Records Found"
        except Exception as e:                     # one failing report never stops the workbook
            df = pd.DataFrame()
            status = f"Error: {str(e)[:150]}"
        results.append({**r, "no": i, "df": df, "status": status, "secs": round(_t.time() - t0, 1)})
        if log and _t.time() - t0 > 8:
            log(f"  ({r['sheet']}: {_t.time() - t0:.0f} s)")
        if log and i % 10 == 0:
            log(f"  {i} reports processed...")
        if prog:
            prog(i, len(reg))
    return results


def _clean_value(v):
    if v is None:
        return None
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if v is pd.NaT:
        return None
    return v


def export_workbook(path, cd, results, case, log=print, prog=None):
    wb = xlsxwriter.Workbook(path, {"constant_memory": True, "strings_to_numbers": False,
                                    "strings_to_formulas": False, "strings_to_urls": False,
                                    "nan_inf_to_errors": True})
    F = {
        "title": wb.add_format({"bold": True, "font_size": 14, "font_color": "#FFFFFF", "bg_color": "#1F3864",
                                "align": "left", "valign": "vcenter", "font_name": "Arial"}),
        "lab": wb.add_format({"bold": True, "font_color": "#1F3864", "bg_color": "#DDEBF7", "border": 1,
                              "font_name": "Arial", "font_size": 9}),
        "val": wb.add_format({"border": 1, "font_name": "Arial", "font_size": 9, "text_wrap": False}),
        "desc": wb.add_format({"italic": True, "font_color": "#595959", "font_name": "Arial", "font_size": 9}),
        "head": wb.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#2F5597", "border": 1,
                               "text_wrap": True, "valign": "vcenter", "align": "center", "font_name": "Arial", "font_size": 9}),
        "cell": wb.add_format({"border": 1, "font_name": "Arial", "font_size": 9, "valign": "top"}),
        "num": wb.add_format({"border": 1, "font_name": "Arial", "font_size": 9, "valign": "top", "num_format": "#,##0.##"}),
        "dt": wb.add_format({"border": 1, "font_name": "Arial", "font_size": 9, "valign": "top",
                             "num_format": "dd-mm-yyyy hh:mm:ss"}),
        "date": wb.add_format({"border": 1, "font_name": "Arial", "font_size": 9, "valign": "top", "num_format": "dd-mm-yyyy"}),
        "link": wb.add_format({"border": 1, "font_name": "Arial", "font_size": 9, "font_color": "#0563C1", "underline": 1}),
        "back": wb.add_format({"font_name": "Arial", "font_size": 9, "font_color": "#0563C1", "underline": 1, "bold": True}),
        "none": wb.add_format({"bold": True, "font_color": "#C00000", "font_size": 12, "font_name": "Arial"}),
        "hl": wb.add_format({"bg_color": "#FFC7CE", "font_color": "#9C0006"}),
        "status_ok": wb.add_format({"border": 1, "font_name": "Arial", "font_size": 9, "font_color": "#006100", "bg_color": "#C6EFCE"}),
        "status_no": wb.add_format({"border": 1, "font_name": "Arial", "font_size": 9, "font_color": "#7F6000", "bg_color": "#FFEB9C"}),
        "status_err": wb.add_format({"border": 1, "font_name": "Arial", "font_size": 9, "font_color": "#9C0006", "bg_color": "#FFC7CE"}),
    }
    namer = SheetNamer()
    gen = dt.datetime.now().strftime("%d-%m-%Y %H:%M:%S")
    period = cd.period()
    labels = sorted({s[2] for s in cd.sources if not str(s[2]).startswith("DUMP ")})
    suspect = case.get("suspect") or ", ".join(labels[:8]) + (" ..." if len(labels) > 8 else "")
    all_src = ", ".join(s[0] for s in cd.sources)
    data_source = ", ".join(sorted({s[1] for s in cd.sources})) or "-"

    # ---- plan sheet names (report sheets + continuation sheets + original record sheets) ----
    plan = []
    for r in results:
        n = len(r["df"])
        parts = max(1, math.ceil(n / MAX_DATA_ROWS))
        names = []
        for p in range(parts):
            base = f"{r['no']:02d}_{r['sheet']}" + (f"_p{p + 1}" if p else "")
            names.append(namer(base))
        r["sheets"] = names
        plan.append(r)
    nrep = len(results)
    originals = []
    for k, (src, kind, lab, rows) in enumerate(cd.sources, 1):
        n = len(rows)
        parts = max(1, math.ceil(n / MAX_DATA_ROWS))
        stem = re.sub(r"\.[A-Za-z0-9]+$", "", src)
        names = [namer(f"{nrep + k:02d}_ORIG_{stem}" + (f"_p{p + 1}" if p else "")) for p in range(parts)]
        originals.append({"no": nrep + k, "category": "Original Records (unmodified)", "title": f"Original Records - {src}",
                          "sheet": names[0], "sheets": names, "rows": rows, "src": src, "kind": kind, "lab": lab,
                          "status": "Completed" if rows else "No Matching Records Found"})

    # ---- REPORT INDEX ----
    ws = wb.add_worksheet("REPORT INDEX")
    ws.set_column(0, 0, 9)
    ws.set_column(1, 1, 28)
    ws.set_column(2, 2, 62)
    ws.set_column(3, 3, 34)
    ws.set_column(4, 4, 13)
    ws.set_column(5, 5, 30)
    ws.merge_range(0, 0, 0, 5, "CONSOLIDATED TELECOM ANALYSIS - REPORT INDEX", F["title"])
    ws.set_row(0, 26)
    info = [("Case Number", case.get("case", "")), ("Police Station", case.get("ps", "")),
            ("District", case.get("district", "")), ("Suspect Name / Mobile Number", suspect),
            ("Data Source", data_source), ("Analysis Period", period), ("Report Generated On", gen),
            ("Source Files", all_src)]
    for i, (a, b) in enumerate(info, 1):
        ws.write(i, 0, a, F["lab"]) if False else ws.merge_range(i, 0, i, 1, a, F["lab"])
        ws.merge_range(i, 2, i, 5, b, F["val"])
    hr = len(info) + 2
    heads = ["Report No.", "Report Category", "Report Name", "Worksheet Name", "Total Records", "Processing Status"]
    for j, h in enumerate(heads):
        ws.write(hr, j, h, F["head"])
    row = hr + 1
    for r in plan + originals:
        n = len(r["df"]) if "df" in r else max(0, len(r["rows"]))
        ws.write(row, 0, r["no"], F["cell"])
        ws.write(row, 1, r["category"], F["cell"])
        ws.write_url(row, 2, f"internal:'{r['sheets'][0]}'!A1", F["link"], string=r["title"])
        ws.write(row, 3, ", ".join(r["sheets"]), F["cell"])
        ws.write(row, 4, n, F["num"])
        st = r["status"]
        fmt_st = F["status_ok"] if st == "Completed" else (F["status_err"] if st.startswith("Error") else F["status_no"])
        if len(r["sheets"]) > 1:
            st += f" (continued on {len(r['sheets'])} sheets - Excel row limit)"
        ws.write(row, 5, st, fmt_st)
        row += 1
    ws.autofilter(hr, 0, row - 1, 5)
    ws.freeze_panes(hr + 1, 0)
    _print_setup(ws, "REPORT INDEX", case, suspect, landscape=False, repeat=hr)

    # ---- report sheets ----
    for r in plan:
        df = r["df"]
        files = ", ".join(sorted(set(df["Source File"]))) if len(df) and "Source File" in df else all_src
        for p, sn in enumerate(r["sheets"]):
            part = df.iloc[p * MAX_DATA_ROWS:(p + 1) * MAX_DATA_ROWS] if len(df) else df
            title = r["title"] + (f"  (part {p + 1} of {len(r['sheets'])})" if len(r["sheets"]) > 1 else "")
            _write_report_sheet(wb, F, sn, title, r, part, len(df), case, suspect, data_source, period, gen, files)
        if prog:
            prog(r["no"], len(plan) + len(originals))
    # ---- original records (unmodified) ----
    for o in originals:
        rows = o["rows"]
        for p, sn in enumerate(o["sheets"]):
            part = rows[p * MAX_DATA_ROWS:(p + 1) * MAX_DATA_ROWS]
            _write_original_sheet(wb, F, sn, o, part, p * MAX_DATA_ROWS, case, suspect, period, gen)
        if prog:
            prog(o["no"], len(plan) + len(originals))
    if log:
        log(f"  Writing workbook ({len(plan) + len(originals) + 1} index entries)...")
    wb.close()


def _header_block(ws, F, title, case, suspect, data_source, period, gen, total, files, category, ncols, desc=""):
    """Row 1 only: report title. Clicking it opens the REPORT INDEX sheet.
    (Case / mobile details stay in the printed page header; full details are on the REPORT INDEX.)"""
    w = max(ncols, 8) - 1
    ws.merge_range(0, 0, 0, w, "", F["title"])
    ws.write_url(0, 0, "internal:'REPORT INDEX'!A1", F["title"], string=title,
                 tip="Click to go to the REPORT INDEX")
    ws.set_row(0, 24)


def _write_report_sheet(wb, F, sn, title, r, df, total, case, suspect, data_source, period, gen, files):
    ws = wb.add_worksheet(sn)
    ncols = max(len(df.columns), 1)
    _header_block(ws, F, title, case, suspect, data_source, period, gen, total, files, r["category"], ncols,
                  r.get("desc") or ("Report: " + r["title"]))
    if not len(df):
        ws.write(TABLE_ROW, 0, "No Matching Records Found", F["none"])
        ws.write(TABLE_ROW + 1, 0, "Total Records: 0", F["desc"])
        if r["status"].startswith("Error"):
            ws.write(TABLE_ROW + 2, 0, r["status"], F["desc"])
        ws.set_column(0, 7, 16)
        _print_setup(ws, sn, case, suspect, repeat=None)
        return
    cols = list(df.columns)
    kinds = []
    for c in cols:
        s = df[c]
        if pd.api.types.is_datetime64_any_dtype(s):
            kinds.append("dt")
        elif pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
            kinds.append("num")
        elif c == "Google Maps":
            kinds.append("url")
        elif len(s) and isinstance(s.dropna().iloc[0] if s.notna().any() else None, dt.date):
            kinds.append("date")
        else:
            kinds.append("str")
    widths = []
    sample = df.head(200)
    for c, k in zip(cols, kinds):
        if k == "dt":
            w = 19
        elif k == "url":
            w = 14
        else:
            w = max([len(str(c))] + [len(str(v)) for v in sample[c].tolist()]) + 2
        widths.append(min(max(w, 8), 55))
    for j, w in enumerate(widths):
        ws.set_column(j, j, w)
    for j, c in enumerate(cols):
        ws.write(TABLE_ROW, j, str(c), F["head"])
    ws.set_row(TABLE_ROW, 30)
    row = TABLE_ROW + 1
    vals = df.itertuples(index=False, name=None)
    for rec in vals:
        for j, (v, k) in enumerate(zip(rec, kinds)):
            v = _clean_value(v)
            if v is None or v == "":
                ws.write_blank(row, j, None, F["cell"])
            elif k == "dt":
                try:
                    ws.write_datetime(row, j, pd.Timestamp(v).to_pydatetime(), F["dt"])
                except Exception:
                    ws.write_string(row, j, str(v), F["cell"])
            elif k == "date" and isinstance(v, dt.date):
                ws.write_datetime(row, j, dt.datetime(v.year, v.month, v.day), F["date"])
            elif k == "num":
                ws.write_number(row, j, float(v), F["num"])
            elif k == "url" and str(v).startswith("http"):
                ws.write_url(row, j, str(v), F["link"], string="Open Map")
            elif isinstance(v, bool):
                ws.write_string(row, j, "Yes" if v else "No", F["cell"])
            else:
                ws.write_string(row, j, str(v)[:32000], F["cell"])
        row += 1
    last = row - 1
    ws.autofilter(TABLE_ROW, 0, last, len(cols) - 1)
    ws.freeze_panes(TABLE_ROW + 1, 0)
    # conditional formatting for important matches
    for j, c in enumerate(cols):
        if c in HIGHLIGHT_TEXT:
            ws.conditional_format(TABLE_ROW + 1, j, last, j, {"type": "text", "criteria": "containing",
                                                               "value": HIGHLIGHT_TEXT[c], "format": F["hl"]})
        elif c in HIGHLIGHT_NUM and kinds[j] == "num":
            ws.conditional_format(TABLE_ROW + 1, j, last, j, {"type": "cell", "criteria": ">=",
                                                               "value": HIGHLIGHT_NUM[c], "format": F["hl"]})
        elif c in BAR_COLS and kinds[j] == "num":
            ws.conditional_format(TABLE_ROW + 1, j, last, j, {"type": "data_bar", "bar_color": "#9BC2E6",
                                                               "bar_solid": True})
    _print_setup(ws, sn, case, suspect, repeat=TABLE_ROW)


def _write_original_sheet(wb, F, sn, o, rows, offset, case, suspect, period, gen):
    ws = wb.add_worksheet(sn)
    ncols = max([len(r) for r in rows[:2000]] + [1]) + 1
    title = o["title"]
    _header_block(ws, F, title, case, suspect, o["kind"], period, gen, len(o["rows"]), o["src"],
                  o["category"], ncols,
                  "Exact copy of the operator file as received - no value changed. 'Original Row No.' = line number in the file.")
    ws.write(TABLE_ROW, 0, "Original Row No.", F["head"])
    ws.write(TABLE_ROW, 1, "Original file content (columns exactly as in the file) ->", F["head"])
    ws.set_column(0, 0, 10)
    ws.set_column(1, ncols, 16)
    if not rows:
        ws.write(TABLE_ROW + 1, 0, "No Matching Records Found", F["none"])
        return
    row = TABLE_ROW + 1
    for i, r in enumerate(rows):
        ws.write_number(row, 0, offset + i + 1)
        for j, v in enumerate(r, 1):
            if v is None or v == "":
                continue
            ws.write_string(row, j, str(v))      # strings only: no number / date / formula conversion
        row += 1
    ws.freeze_panes(TABLE_ROW + 1, 1)
    # Original sheets are left without print scaling (raw data)


def _print_setup(ws, sn, case, suspect, landscape=False, repeat=None):
    ws.set_landscape() if landscape else ws.set_portrait()
    ws.set_paper(9)                       # A4
    ws.fit_to_pages(1, 0)                 # all columns on one page width
    ws.set_margins(left=0.3, right=0.3, top=0.7, bottom=0.6)
    right = (case.get("case") and f"Case: {case.get('case')}   " or "") + f"Mobile: {suspect}"
    right = right.replace("&", "&&")[:120]
    ws.set_header(f"&L&B&A&R&B{right}", {"margin": 0.25})
    ws.set_footer("&CPage &P of &N", {"margin": 0.25})
    if repeat is not None:
        ws.repeat_rows(repeat)
