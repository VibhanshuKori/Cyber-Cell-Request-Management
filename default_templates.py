"""Default print / mail templates. Admin can customise every one of these in the UI (Admin > Print Templates).

Placeholders are written {{name}}. Values are HTML-escaped automatically, except the "HTML placeholders"
(rows_table, tsp_summary_table, details_table, amend_banner, period_row, period_line) which are generated tables/blocks.
NOTE: the legal wording of the notice templates must be vetted by your legal section before use.
"""

HTML_KEYS = {"rows_table", "tsp_summary_table", "details_table", "amend_banner", "period_row", "period_line", "records_table", "identifiers_table", "brief", "platform_address", "sm_summary_table", "sm_details_table"}

REQ_KEYS = {
    "office_name": "Cyber Cell / office name (Settings)", "district": "District (Settings / police station)",
    "ps_name": "Police station name", "ps_address": "Police station address", "ps_phone": "Police station phone",
    "ps_email": "Police station e-mail", "letter_no": "PS letter number", "letter_date": "PS letter date",
    "crime_no": "Crime / complaint number", "case_type": "FIR / Complaint / Other", "sections": "Sections of law (FIR only), e.g. u/s 303(2) BNS - blank if none", "io_name": "Investigating Officer name", "req_no": "System request number",
    "types_text": "Selected request types, e.g. CDR, SDR", "tsp_names": "All active TSP names separated by /",
    "sp_designation": "SP designation (Settings)", "rows_table": "[table] numbers / IDs with period",
    "remarks": "Request remarks", "submitted_by": "Name of user who submitted", "submitted_ip": "IP address of submission",
    "submitted_at": "Date and time of submission", "n_rows": "Number of numbers / IDs",
    "period": "Duration, stated once (e.g. 01-10-2026 to 31-10-2026)", "period_phrase": "Sentence part: ' for the period from ... to ...'",
    "period_line": "[block] paragraph 'Period / duration: ...' (empty when no duration)",
}
NOTE_KEYS = {
    "office_name": "Office name", "district": "District", "date": "Notesheet date", "sp_designation": "SP designation",
    "n_requests": "Number of requests", "total_emails": "E-mails sent that day", "total_items": "Numbers / IDs covered",
    "tsp_summary_table": "[table] TSP-wise consolidated e-mails", "details_table": "[table] request-wise and TSP-wise details",
    "prepared_by": "Name of the user printing",
}
MAIL_KEYS = {
    "tsp_name": "TSP name", "req_no": "System request number", "crime_no": "Crime / complaint number", "case_type": "FIR / Complaint", "sections": "Sections of law (FIR only) - blank if none", "io_name": "Investigating Officer name",
    "ps_name": "Police station", "district": "District", "letter_no": "PS letter number", "letter_date": "PS letter date",
    "types_text": "Request types in this mail", "rows_table": "[table] numbers / IDs", "amend_banner": "[block] shown only on amended mails",
    "sender_name": "Sender full name", "sender_username": "Sender username", "sender_ip": "Sender IP address",
    "sent_at": "Date and time of sending", "sender_line": "Complete 'Sent by ... from IP ... on ...' line",
    "office_name": "Office name", "remarks": "Request remarks", "n_rows": "Number of numbers / IDs in this mail",
    "period": "Duration, stated once (e.g. 01-10-2026 to 31-10-2026)", "period_phrase": "Sentence part: ' for the period from ... to ...'",
    "period_row": "[block] table row 'Period / duration' (empty for SDR / CAF mails)",
}

CERT_KEYS = {
    "office_name": "Office name (Settings)", "district": "District", "ps_name": "Police station name", "ps_address": "Police station address",
    "ps_phone": "Police station phone", "ps_email": "Police station e-mail", "letter_no": "PS letter number", "letter_date": "PS letter date",
    "crime_no": "Crime / complaint number", "case_type": "FIR / Complaint / Other", "sections": "Sections of law (FIR only), e.g. u/s 303(2) BNS - blank if none", "io_name": "Investigating Officer name", "req_no": "System request number",
    "types_text": "Request types, e.g. Mobile CDR, Mobile SDR", "tsp_names": "TSP(s) that supplied the records",
    "tsp_emails": "Nodal e-mail address(es) of those TSP(s)", "supply_mode": "Mode of supply of the information (E-mail)",
    "notice_dates": "Date(s) on which the e-mail notice(s) were sent", "reply_dates": "Date(s) on which the TSP reply / records were received",
    "records_table": "[table] TSP, record type, number / ID, period, notice sent, reply received, mode of supply",
    "n_rows": "Number of numbers / IDs", "generated_by": "Name of the user generating the certificate", "generated_at": "Date and time of generation",
    "sp_designation": "SP designation (Settings)", "remarks": "Request remarks",
}

_LETTERHEAD = """<div style="text-align:center;border-bottom:2px solid #000;padding-bottom:6px;margin-bottom:10px">
<div style="font-size:18px;font-weight:bold;text-transform:uppercase">Police Station {{ps_name}}</div>
<div style="font-size:14px">District {{district}}</div>
<div style="font-size:12px">{{ps_address}} &nbsp; {{ps_phone}} &nbsp; {{ps_email}}</div></div>"""

REQUISITION = _LETTERHEAD + """
<table style="width:100%;border:none;border-collapse:collapse"><tr>
<td style="border:none;padding:0">No.: <b>{{letter_no}}</b></td><td style="border:none;padding:0;text-align:right">Date: <b>{{letter_date}}</b></td></tr></table>
<p>To,<br>The Nodal Officer,<br><b>{{tsp_names}}</b></p>
<p style="margin-left:36px">Through: The {{sp_designation}}, {{district}}</p>
<p><b>Subject: Requisition for {{types_text}} in respect of Crime / Complaint No. {{crime_no}} ({{case_type}}){{sections}}, Police Station {{ps_name}}, District {{district}}.</b></p>
<p>Sir / Madam,</p>
<p style="text-align:justify">It is submitted that the above-mentioned case is under investigation at Police Station {{ps_name}} (Investigating Officer: {{io_name}}). For the purpose of the investigation, the <b>{{types_text}}</b> of the following number(s) / ID(s) is required. It is therefore requested that the information may kindly be provided at the earliest, in electronic form, as per the notice to be issued by the Cyber Cell under Section 94 / 95 of the Bharatiya Nagarik Suraksha Sanhita, 2023, together with the certificate under Section 63 of the Bharatiya Sakshya Adhiniyam, 2023.</p>
{{rows_table}}
<p>Remarks: {{remarks}}</p>
<div style="margin-top:50px;text-align:right">Station House Officer<br>Police Station {{ps_name}}<br>District {{district}}</div>
<div style="margin-top:22px;border-top:1px solid #000;padding-top:6px;font-size:11px">Online request No. <b>{{req_no}}</b> submitted by <b>{{submitted_by}}</b> from IP address <b>{{submitted_ip}}</b> on <b>{{submitted_at}}</b>.</div>
<div style="margin-top:30px">Forwarded to the Nodal Officer for necessary action, through the {{sp_designation}}, {{district}}.</div>"""

NOTESHEET = """<div style="text-align:center;font-size:16px;font-weight:bold;text-transform:uppercase">{{office_name}}</div>
<div style="text-align:center">District {{district}}</div>
<div style="text-align:center;font-weight:bold;margin-top:4px">NOTESHEET</div>
<div style="text-align:center;margin-bottom:12px">Date: {{date}}</div>
<p><b>Subject:</b> Approval to issue e-mail notices to Telecom Service Providers (TSPs) for seeking information (CDR / IPDR / SDR / CAF) - {{date}}.</p>
<p style="text-align:justify">It is submitted that, for the investigation of the cases mentioned below, information is required from the Telecom Service Providers (TSPs). The approval of the <b>{{sp_designation}}</b> is requested to issue <b>{{total_emails}}</b> e-mail notice(s) to the TSPs, seeking the requested information in respect of <b>{{total_items}}</b> number(s) / ID(s) relating to <b>{{n_requests}}</b> request(s), as per the details below.</p>
<p><b>A. TSP-wise consolidated statement</b></p>
{{tsp_summary_table}}
<p><b>B. Request-wise and TSP-wise details</b></p>
{{details_table}}
<p>Submitted for kind approval to issue the above e-mail notices to the TSPs, please.</p>
<table style="width:100%;border:none;border-collapse:collapse;margin-top:50px"><tr>
<td style="border:none;text-align:left;width:33%">Prepared by<br>{{prepared_by}}<br>(Cyber Cell)</td>
<td style="border:none;text-align:center;width:34%">Cyber Cell In-charge</td>
<td style="border:none;text-align:right;width:33%">{{sp_designation}}<br>(Approval)</td></tr></table>"""

_ROW = '<tr><td style="border:1px solid #444;padding:4px 8px;width:6%;text-align:center">{n}</td><td style="border:1px solid #444;padding:4px 8px;width:38%">{k}</td><td style="border:1px solid #444;padding:4px 8px">{v}</td></tr>'
def _prof(items):
    return '<table style="border-collapse:collapse;font-size:13px;width:100%">' + "".join(_ROW.format(n=i + 1, k=k, v=v) for i, (k, v) in enumerate(items)) + "</table>"

_MAIL_HEAD = """<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#111">
<p style="text-align:center;margin:0"><b>ANNEXURE - IX</b></p>
<p style="text-align:center;margin:2px 0 8px"><b>PROFORMA FOR SEEKING {{types_text}}</b><br>(Notice under Section 94 / 95 of the Bharatiya Nagarik Suraksha Sanhita, 2023 (BNSS) and Section 63 of the Bharatiya Sakshya Adhiniyam, 2023 (BSA))</p>
{{amend_banner}}
<p>To,<br>The Nodal Officer,<br><b>{{tsp_name}}</b></p>
"""
_MAIL_TAIL = """<p><b>Declaration:</b> I hereby declare that this request is made in the course of a lawful investigation of the above-mentioned case; that the particulars given above are true to the best of my knowledge and belief; and that the information sought shall be used only for the purpose of investigation, inquiry or trial and shall be kept confidential.</p>
<p>The electronic records furnished shall be accompanied by the certificate required under Section 63 of the Bharatiya Sakshya Adhiniyam, 2023, in the prescribed format, duly signed. Kindly send the reply to this e-mail address.</p>
<p>Signature of the requesting officer<br>{{sender_name}}<br>{{office_name}}</p>
<p style="font-size:12px;color:#444;border-top:1px solid #999;padding-top:6px">{{sender_line}}<br>This is a computer-generated request sent through the CDR Request Management System.</p></div>"""
_PARTS = [("Request No.", "{{req_no}}"), ("Police Station / District", "{{ps_name}}, {{district}}"),
          ("Crime / Complaint No. and type", "{{crime_no}} ({{case_type}}){{sections}}"), ("Investigating Officer", "{{io_name}}"), ("PS letter No. and date", "{{letter_no}} dated {{letter_date}}"),
          ("Name and designation of the requesting officer", "{{sender_name}}, {{office_name}}"),
          ("Details sought", "<b>{{types_text}}</b>")]

EMAIL_DUR = _MAIL_HEAD + _prof(_PARTS + [("Number(s) / ID(s) and period", "as per the table below (date and time from / to stated against each)")]) + """
<p><b>Particulars of the number(s) / ID(s) for which {{types_text}} is required:</b></p>
{{rows_table}}
""" + _MAIL_TAIL

EMAIL_NODUR = _MAIL_HEAD + _prof(_PARTS + [("Number(s)", "as per the table below")]) + """
<p><b>Particulars of the number(s) for which {{types_text}} is required:</b></p>
{{rows_table}}
""" + _MAIL_TAIL

CERT63 = """<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#111">
<p style="text-align:center;margin:0"><b>CERTIFICATE UNDER SECTION 63(4)(c)</b></p>
<p style="text-align:center;margin:2px 0 10px"><b>OF THE BHARATIYA SAKSHYA ADHINIYAM, 2023</b></p>
<table style="width:100%;border-collapse:collapse;font-size:13px">
<tr><td style="border:1px solid #444;padding:4px 8px;width:34%">Crime / Complaint No. and type</td><td style="border:1px solid #444;padding:4px 8px"><b>{{crime_no}}</b> ({{case_type}}){{sections}}</td></tr>
<tr><td style="border:1px solid #444;padding:4px 8px">Police Station / District</td><td style="border:1px solid #444;padding:4px 8px">{{ps_name}}, {{district}}</td></tr>
<tr><td style="border:1px solid #444;padding:4px 8px">Investigating Officer</td><td style="border:1px solid #444;padding:4px 8px">{{io_name}}</td></tr>
<tr><td style="border:1px solid #444;padding:4px 8px">PS letter No. and date</td><td style="border:1px solid #444;padding:4px 8px">{{letter_no}} dated {{letter_date}}</td></tr>
<tr><td style="border:1px solid #444;padding:4px 8px">Request No.</td><td style="border:1px solid #444;padding:4px 8px">{{req_no}}</td></tr>
<tr><td style="border:1px solid #444;padding:4px 8px">Electronic record(s)</td><td style="border:1px solid #444;padding:4px 8px"><b>{{types_text}}</b> supplied by {{tsp_names}}</td></tr>
<tr><td style="border:1px solid #444;padding:4px 8px">Mode of supply of the information</td><td style="border:1px solid #444;padding:4px 8px"><b>{{supply_mode}}</b></td></tr></table>
<p style="text-align:justify;margin-top:12px">I, ______________________________, ______________________________ (designation), {{office_name}} / Police Station {{ps_name}}, District {{district}}, occupying a responsible official position in relation to the receipt, custody and production of the electronic record(s) described below, do hereby certify as follows:</p>
<p style="text-align:justify"><b>1. Identification of the electronic record(s).</b> The electronic record(s) relate to Crime / Complaint No. {{crime_no}} ({{case_type}}){{sections}}, Police Station {{ps_name}}, and are the {{types_text}} of the following number(s) / ID(s):</p>
{{records_table}}
<p style="text-align:justify"><b>2. Manner in which the record(s) were produced.</b> The information was requisitioned from {{tsp_names}} by <b>e-mail</b> notice(s) under Section 94 / 95 of the Bharatiya Nagarik Suraksha Sanhita, 2023, sent on {{notice_dates}} to the nodal e-mail address(es) {{tsp_emails}}. The telecom service provider(s) supplied the information in electronic (soft copy) form by <b>{{supply_mode}}</b>, received on {{reply_dates}}, and the same has been saved / printed without any alteration.</p>
<p style="text-align:justify"><b>3. Particulars of the device.</b> The e-mail(s) and attachment(s) were received, saved and printed using the following device: ____________________________________________ (make / model / serial no.) of {{office_name}}. Name of the file(s): ____________________________________________. Hash value(s) of the file(s): ____________________________________________ (algorithm: SHA-256 / other: ________).</p>
<p style="text-align:justify"><b>4. Conditions under Section 63(2).</b> (a) The computer / communication device was used regularly to store or process information for the purposes of the activities carried on by the person having lawful control over its use; (b) during the said period, information of the kind contained in the electronic record was regularly fed into the device in the ordinary course of those activities; (c) throughout the material part of the said period the device was operating properly, and if not, any period of improper operation did not affect the electronic record or the accuracy of its contents; and (d) the information contained in the electronic record reproduces or is derived from the information fed into the device in the ordinary course of those activities.</p>
<p style="text-align:justify">The statement above is true to the best of my knowledge and belief.</p>
<table style="width:100%;border:none;border-collapse:collapse;margin-top:40px"><tr>
<td style="border:none;width:50%;vertical-align:top">Place: {{district}}<br>Date: ______________</td>
<td style="border:none;text-align:right;vertical-align:top">Signature of the certifying officer<br><br>Name: ________________________<br>Designation: _________________<br>{{office_name}}</td></tr>
<tr><td style="border:none;padding-top:34px" colspan="2"><b>Expert (if required):</b> Signature ______________ &nbsp; Name ____________________ &nbsp; Designation ____________________</td></tr></table>
<p style="font-size:11px;color:#444;border-top:1px solid #999;padding-top:6px;margin-top:24px">Generated from request {{req_no}} by {{generated_by}} on {{generated_at}}. The wording of this certificate must be vetted by the legal section before use.</p></div>"""


_SP_LETTERHEAD = """<div style="text-align:center;border-bottom:2px solid #000;padding-bottom:6px;margin-bottom:10px">
<div style="font-size:18px;font-weight:bold;text-transform:uppercase">Office of the {{sp_designation}}</div>
<div style="font-size:14px">District {{district}}</div>
<div style="font-size:12px">{{office_name}}</div></div>"""

SM_KEYS = {
    "office_name": "Cyber Cell / office name (Settings)", "district": "District", "ps_name": "Police station name", "ps_address": "Police station address",
    "ps_phone": "Police station phone", "ps_email": "Police station e-mail", "letter_no": "Cyber Cell letter number (automatic)", "letter_date": "Letter date",
    "crime_no": "FIR / complaint number", "case_type": "FIR / Complaint / Other", "sections": "Sections of law (FIR only) - blank if none",
    "io_name": "Investigating Officer name", "sm_no": "System notice number", "platform_name": "Social media platform name",
    "platform_address": "[block] Platform address", "period": "Period of information sought", "brief": "[block] Brief description of the request",
    "period_from": "Start of the period (or the date of creation of the account when no period is given)", "period_to": "End of the period (or the date of this notice when no period is given)",
    "identifier_types": "Kinds of identifiers, e.g. Email ID, Mobile Number", "identifiers_table": "[table] identifiers (continues in the next column block when long)",
    "n_identifiers": "Number of identifiers", "remarks": "Remarks", "sp_designation": "SP designation (Settings)",
    "issuer": "Signatory chosen when printing: SP designation or Incharge, Cyber Cell (Settings) - the letterhead is always the SP office", "letter_no": "Cyber Cell letter number (automatic)",
    "submitted_by": "Name of the user who submitted", "submitted_ip": "IP address of the submission", "submitted_at": "Date and time of the submission",
}

SM_NOTICE = _SP_LETTERHEAD + """
<table style="width:100%;border:none;border-collapse:collapse"><tr>
<td style="border:none;padding:0">No.: <b>{{letter_no}}</b></td><td style="border:none;padding:0;text-align:right">Date: <b>{{letter_date}}</b></td></tr></table>
<p style="text-align:center;font-size:18px;margin:12px 0 10px"><b>Notice u/s 94 of the Bharatiya Nagarik Suraksha Sanhita (BNSS), 2023</b></p>
<p>To,<br>The Nodal / Grievance Officer,<br><b>{{platform_name}}</b><br>{{platform_address}}</p>
<p><b>Subject: Notice under Section 94 of the Bharatiya Nagarik Suraksha Sanhita (BNSS), 2023 for production of information in respect of Crime / Complaint No. {{crime_no}} ({{case_type}}){{sections}}, Police Station {{ps_name}}, District {{district}}.</b></p>
<p>Sir / Madam,</p>
<p style="text-align:justify">It is submitted that the above-mentioned case is under investigation at Police Station {{ps_name}} (Investigating Officer: <b>{{io_name}}</b>). For the purpose of the investigation, you are directed under Section 94 BNSS, 2023 to produce the information / documents described below, relating to the account(s) / identifier(s) listed in this notice.</p>
<p><b>Period of information sought:</b> {{period}}</p>
<p><b>Brief description:</b><br>{{brief}}</p>
<p><b>Identifiers ({{n_identifiers}}):</b> {{identifier_types}}</p>
{{identifiers_table}}
<p style="margin-top:10px"><b>Information Required:</b><br>To facilitate the ongoing investigation in respect of the above-mentioned case, you are requested to kindly provide the following basic subscriber information and log details associated with the above-mentioned account(s):</p>
<ul style="margin-top:0"><li>Basic Subscriber Information (Name, registered email address, registered mobile number, and date/time of account creation).</li>
<li>IP address logs (including login and registration IP addresses with timestamps and port numbers) for the period from <b>{{period_from}}</b> to <b>{{period_to}}</b>.</li></ul>
<p style="text-align:justify;margin-top:10px">You are requested to furnish the information at the earliest, in electronic form, to the Investigating Officer, Police Station {{ps_name}}, and to preserve the data until further orders.</p>
<p>Remarks: {{remarks}}</p>
<div style="margin-top:50px;text-align:right">{{issuer}}<br>{{district}}</div>
<div style="margin-top:22px;border-top:1px solid #000;padding-top:6px;font-size:11px">Online notice No. <b>{{sm_no}}</b> submitted by <b>{{submitted_by}}</b> from IP address <b>{{submitted_ip}}</b> on <b>{{submitted_at}}</b>.</div>
"""


SMNS_KEYS = {
    "office_name": "Office name", "district": "District", "date": "Notesheet date", "sp_designation": "SP designation",
    "n_notices": "Number of social media notices", "n_platforms": "Number of platforms", "total_identifiers": "Identifiers covered",
    "sm_summary_table": "[table] platform-wise consolidated statement", "sm_details_table": "[table] notice-wise details",
    "prepared_by": "Name of the user printing the notesheet",
}

SM_NOTESHEET = """<div style="text-align:center;font-size:16px;font-weight:bold;text-transform:uppercase">{{office_name}}</div>
<div style="text-align:center">District {{district}}</div>
<div style="text-align:center;font-weight:bold;margin-top:4px">NOTESHEET</div>
<div style="text-align:center;margin-bottom:12px">Date: {{date}}</div>
<p><b>Subject:</b> Approval to issue notices under Section 94 of the Bharatiya Nagarik Suraksha Sanhita (BNSS), 2023 to social media platforms for seeking information - {{date}}.</p>
<p style="text-align:justify">It is submitted that, for the investigation of the cases mentioned below, information is required from social media platforms. The approval of the <b>{{sp_designation}}</b> is requested to issue <b>{{n_notices}}</b> notice(s) under Section 94 BNSS to <b>{{n_platforms}}</b> social media platform(s), seeking the requested information in respect of <b>{{total_identifiers}}</b> identifier(s) (profile URL / e-mail / mobile number / IMEI / device ID), as per the details below.</p>
<p><b>A. Platform-wise consolidated statement</b></p>
{{sm_summary_table}}
<p><b>B. Notice-wise details (with identifiers)</b></p>
{{sm_details_table}}
<p>Submitted for kind approval to issue the above notices to the social media platforms, please.</p>
<table style="width:100%;border:none;border-collapse:collapse;margin-top:50px"><tr>
<td style="border:none;text-align:left;width:33%">Prepared by<br>{{prepared_by}}<br>(Cyber Cell)</td>
<td style="border:none;text-align:center;width:34%">Cyber Cell In-charge</td>
<td style="border:none;text-align:right;width:33%">{{sp_designation}}<br>(Approval)</td></tr></table>"""

DEFAULTS = {
    "requisition": {"name": "Requisition letter (PS to Nodal Officer, through SP)", "subject": "", "body": REQUISITION,
                    "keys": REQ_KEYS, "required": ["rows_table"], "print": True},
    "notesheet": {"name": "Daily notesheet (for SP approval)", "subject": "", "body": NOTESHEET,
                  "keys": NOTE_KEYS, "required": ["tsp_summary_table", "details_table"], "print": True},
    "email_dur": {"name": "E-mail - Annexure IX proforma, with duration (CDR / IPDR)",
                  "subject": "{{req_no}}, Crime No. {{crime_no}} of {{ps_name}} - reg.",
                  "body": EMAIL_DUR, "keys": MAIL_KEYS, "required": ["rows_table", "sender_line"], "print": False},
    "email_nodur": {"name": "E-mail - Annexure IX proforma, without duration (SDR / CAF)",
                    "subject": "{{req_no}}, Crime No. {{crime_no}} of {{ps_name}} - reg.",
                    "body": EMAIL_NODUR, "keys": MAIL_KEYS, "required": ["rows_table", "sender_line"], "print": False},
    "cert63": {"name": "Certificate under Section 63(4)(c) BSA (record received from TSP by e-mail)", "subject": "", "body": CERT63,
               "keys": CERT_KEYS, "required": ["records_table"], "print": True},
    "sm_notice": {"name": "Social media platform notice u/s 94 BNSS (PS to platform, through SP)", "subject": "", "body": SM_NOTICE,
                  "keys": SM_KEYS, "required": ["identifiers_table"], "print": True},
    "sm_notesheet": {"name": "Notesheet - social media notices u/s 94 BNSS (for SP approval)", "subject": "", "body": SM_NOTESHEET,
                     "keys": SMNS_KEYS, "required": ["sm_summary_table", "sm_details_table"], "print": True},
}
