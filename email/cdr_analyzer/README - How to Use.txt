ADVANCED CDR ANALYZER  v3.4  -  CONSOLIDATED TELECOM ANALYSIS
=============================================================
Developed by : Vibhanshu Kori, Mobile : +919407146888


OUTPUT
For every investigation case ONE Excel workbook is created:
    <CaseNumber>_Consolidated_Telecom_Analysis.xlsx   (in "Telecom_Analysis_Output" next to the input)
It contains:
  - REPORT INDEX (first sheet): Report No., Category, Report Name (clickable link), Worksheet Name,
    Total Records, Processing Status.
  - 132 report sheets (01_CDR_Complete, 02_Incoming_Calls ... ) in 12 categories:
    CDR, IPDR, IMEI, Cell ID, Tower, Multi-CDR Link, VoIP, Internet Calling, Tower Dump,
    Location Intelligence, Timeline, AI Investigation Reports (rule-based).
  - ORIG_ sheets: every operator file copied exactly as received, with its original row number.
  - Skipped_Files sheet when a file could not be used (with the reason).
ONLY ONE FILE processed (CGNAT / DNS files not counted): only the individual workbook is created
  (<CaseNumber>_<Target>_Individual_Telecom_Analysis.xlsx), no consolidated workbook.
Individual workbooks: one more workbook for every target / file, with the same report structure,
saved in the SAME folder as the consolidated workbook, no sub-folder:
    <CaseNumber>_<Target>_Individual_Telecom_Analysis.xlsx   (untick the option in the window or use --no-individual to skip).

WINDOW (how to run)
  1. Fill the case details.  2. Add files with "+ Add Files", "+ Add Folder" or drag & drop (files,
  folders, zip). Every file is listed with a tick box - untick any file you do not want
  (Select All / Deselect All); "Clear List" empties the list.  3. "Generate Workbook".
  The progress bar shows the stage and percentage. "Clear Output" clears the message box and progress bar
  (no file is deleted).

INTERNET CALLING & VoIP DETECTION ENGINE   (category "Internet Calling & VoIP Detection Engine")
  Findings are TECHNICAL INDICATORS with a classification and a confidence %:
    Suspected (30-59)  - call-like pattern, one or two indicators. Lead only.
    Probable (60-100)  - app's own servers + call / STUN port + duration / two-way volume / DNS domain.
    Independently Verified - the same flow is in BOTH subscribers' IPDR (destination IP:port of one =
                         source IP:port of the other, both directions, same date, time within 2 min).
  Ordinary UDP or two people being online at the same time is NOT reported as a call.
  Even "Independently Verified" shows a data exchange, not the app, content or who spoke - confirm with the
  app provider (e.g. Meta / WhatsApp LE request).
  Sheets: App_Intelligence_DB, App_Endpoint_Matches, App_Detection_Summary, VoIP_Call_Candidates,
  VoIP_Candidate_Summary, CGNAT_Resolution, DNS_Domain_Match, Detection_Methodology.
  Internet_Call_Links also shows Classification + Confidence %.
  - app_intelligence.csv (created next to the program on first run) = the APPLICATION INTELLIGENCE
    DATABASE: WhatsApp, Telegram, Instagram, Facebook Messenger, Signal, Skype, Google Meet, Zoom, Teams,
    FaceTime, Viber, Discord, IMO, WeChat, generic SIP - provider, ASN, IP prefixes, domains, endpoints,
    STUN/TURN and call ports, protocol indicators, last updated, source, reliability, valid until.
    Edit it in Excel to update; entries past "Valid Until" are marked Expired.
  - WhatsApp, Instagram and Messenger use the same Meta servers: without DNS data they are shown together
    ("app not distinguishable"). Google / Microsoft / Apple general traffic is shown as "network (general
    services - app not identifiable)", not as a calling app.
  - OPTIONAL INPUTS (add like any other file):
      CGNAT / NAT mapping file (public IP, start/end port, private IP, MSISDN, start/end time; file name with
      "CGNAT" or "NAT" helps) -> CGNAT_Resolution: who was behind a public IP:port at that time.
      DNS / network-intelligence file (domain / query name + resolved IP, optional MSISDN and time)
      -> DNS_Domain_Match, and domain-based app detection.

DATA QUALITY & NORMALIZATION   (category "Data Quality & Normalization")
  Column_Mapping (every original column -> standard field, Automatic / Manual / Not recognised),
  Data_Quality_Report (per file: lines, header row, lines not used with reason, unreadable dates, missing
  mobile / IMEI / IMSI / cell, duplicates, IPv4 / IPv6, private / public IPs, protocols, timezone),
  Normalized_Field_Coverage (% of records having each standard IPDR / CDR field), IPDR_Data_Issues.
  No record is dropped: duplicates and invalid records stay in the analysis and are only flagged.
  - MANUAL COLUMN MAPPING: if a column is "Not recognised", add a row to custom_column_mapping.csv (next to
    the program): Original Column Name, Standard Field (the allowed field names are listed in the file).
  - Times with a timezone (e.g. ...Z, +00:00, UTC) are converted to IST; others are taken as IST.
  - Formats: CSV, TXT, XLSX, XLS, XLSM, XLSB (needs pyxlsb), GZ, ZIP / 7z / RAR / TAR.
  - IPDR formats recognised: Airtel Dynamic IPDR (mobile / public IPv4 / IPv6 / DSL), Jio DoT IPDR and IPDR-NAT
    (IPv4 / IPv6, KYC fields, Tethering / Hotspot, HOME / ROAM, destination transaction time), Vi DOT Report
    (Translated IP / Port, PDP IPv4 / IPv6, PGW, CGI, eSIM, IP type), Vi GPRS Report (IP address based),
    Jio IMEI IPDR. Extra fields appear in IPDR_Complete: Roaming Indicator, Home Circle, Session Duration,
    Transaction Time, Allocated IP, PDP IPv4 / IPv6, Gateway IP (PGW/GGSN), IP Allocation Type, PDP Type,
    eSIM, SIM Type, Hotspot / Tethering, MAC ID, ICR Operator, User ID, Subscriber Name / Address / Contact.

IP-BASED IPDR (who had this IP?)
  The queried IP is read from the operator's heading (e.g. "Dynamic IPDR OF PUBLIC IP6 : ...", "IP : - ...",
  "DSL IPDR OF PUBLIC IP4: ...") or from the file name (Jio "..._IPDR_2409-4089-ae9a-d3ed-_<from>_<to>",
  Vi "VI_2402_8100_..."). Every IPDR record also gets a Connection Type:
    Mobile Data (2G/4G/5G) | Mobile Data + Hotspot / Tethering ON | Wi-Fi (operator Wi-Fi / Wi-Fi calling) |
    Broadband / DSL / FTTH (fixed line - home / office Wi-Fi router; target = DSL user id)
  Reports: IP_Allotment_Summary (one row per queried IP), IP_Allocation_Report (queried IP -> allotted
  mobile no. / DSL user id, connection type, operator, exact / same IPv6 /64 match, allocation time, IMEI,
  IMSI, cell / tower, roaming, KYC if given; "Shared IP (CGNAT)" when several subscribers had the IP),
  Subscriber_IP_Allotment (every IP / IPv6 block each target used). IPDR_Complete shows Connection Type,
  Queried IP and Query Window for every record.

A -> DESTINATION IP -> B  (relation between A and B)
  Put A's IPDR (mobile-number based) and the IPDR of the destination IP (IP based - shows B) in one case.
  A_to_B_via_Destination_IP: every A record whose destination IP is the IP allotted to B at that time:
    IP + Port + Time (Probable 85%) > IP + Time (Probable 65%) > IPv6 /64 block + Time (Suspected 40%);
    Independently Verified (95%) when B's IPDR also shows B sending to A's public IP at the same time.
    Time = A's time inside B's allotment window (+-2 min). Mobile IPv4 without a port match can be shared
    (CGNAT) - see Note.
  A_B_Relationship_Summary: one row per A-B pair - best classification, links, B's connection type (mobile /
    hotspot / Wi-Fi / broadband), CDR calls / SMS between A and B, common contacts, same tower within 30 min,
    inter / intra operator and circle. A link shows a direct data exchange, not the app or the content.

ZIP / COMPRESSED FILES
  zip, 7z, rar, tar, tar.gz / tgz files can be added like any other file (+ Add Files, + Add Folder
  or drag & drop). Every CSV / TXT / Excel file inside is listed separately with a tick box
  (also files inside a zip inside the zip). If the archive has a password, a password box opens at once;
  after the correct password the files are added (wrong password: it asks again, Cancel = skip the file).
  The archive is never changed: its files are opened in a temporary folder that is removed when the window
  is closed. Reports are saved next to the archive (Telecom_Analysis_Output).
  - Normal zip passwords work without anything extra. AES-encrypted zip needs "pyzipper", 7z needs
    "py7zr" (Run_CDR_Analyzer.bat installs both), rar needs "rarfile" + WinRAR.

SHEET LAYOUT
  Row 1 = report title. Click it to go back to the REPORT INDEX. Row 2 = column headings, data from row 3.
  Case details (case no., PS, district, period, source files) are on the REPORT INDEX sheet and in the
  printed page header.

CELL ID DATABASE (CDR Pro)
Every Cell ID is looked up in the CDR Pro "Cell ID Database" folder (read-only), default:
  D:\CDR Pro - December 2026\CDR Pro - December 2026\Cell ID Database   (change it in the window)
Added columns: Tower Address, Tower Latitude, Tower Longitude, Azimuth, Operator, Circle.
Missing CDR address / lat-long is filled from the database ("Location Source" column shows which).
Report "Cell_ID_Database_Match" lists every Cell ID with MCC-MNC, LAC, CID, match type and database file;
"Unmatched_Cell_IDs" lists the ones not found. Operator comes from the MCC-MNC inside the Cell ID;
circle comes from the matched database. The first run indexes the database (1-2 minutes) and saves
"cell_db_profile.json" next to the program; later runs are fast.
Every report sheet shows: Report Title, Case Number, Police Station, District, Suspect / Mobile,
Data Source, Analysis Period, Generated On, Total Records, Source File(s), and the result table with
Record ID + Source File + Source Row (original record reference). Empty reports show
"No Matching Records Found" with Total Records 0.

HOW TO RUN
1. Double-click "Run_CDR_Analyzer.bat" (first run installs pandas, openpyxl, xlsxwriter, xlrd).
2. Fill Case Number, Police Station, District, Suspect Name / Mobile.
3. "+ Add Files" / "+ Add Folder" (sub-folders included) or drag & drop files, folders or zip files.
4. "Generate Workbook".
Command line:
  python cdr_analyzer.py "D:\CDR Processing\CDR" --case 738/2026 --ps Kuthla --district Katni --suspect "Name"

SUPPORTED FILES
Airtel / Vodafone Idea / Jio / BSNL CDR, IMEI-based CDR, IPDR (Airtel, Jio), tower dumps
(CSV / TXT / XLSX / XLS / GZ / ZIP without password).

DATA INTEGRITY
- Original files are only read, never changed.
- Duplicate and invalid records are kept and only flagged (Duplicate_Records, Invalid_Records).
- Tables bigger than Excel's limit continue on extra sheets (_p2, _p3) - nothing is cut.
- Numbers normalised to 10 digits; date/time shown as dd-mm-yyyy hh:mm:ss.

PRINT LAYOUT
Report sheets: Portrait, A4, all columns on one page width, header = sheet name + case / mobile,
footer = "Page 1 of N", table heading repeated on every page.

CALLS BETWEEN TARGETS (inter / intra)
  - Call_Matrix: normal calls / SMS between targets (from CDR), with Operator Relation
    (Intra-operator / Inter-operator) and Circle Relation (Intra-circle / Inter-circle).
  - App_Call_Sessions: IPDR records on call ports (SIP 5060, STUN/TURN 3478 etc.) grouped into
    probable app call sessions (WhatsApp / Telegram / Google / Teams ... from known IP ranges).
  - IP_Port_Flow_Match: Destination IP:Port of one target = Source (public) IP:Port of another target
    AND same date AND event time within 2 minutes = the two phones exchanged data directly
    (peer-to-peer voice / video call). Columns show the time difference (sec), Date Match and
    Reverse Flow (B destination = A source). Both directions = "Very Strong - both directions".
  - Internet_Call_Links: two targets in an app call at the same time, with evidence level:
      Very Strong = destination IP:Port of one = source IP:Port of the other (direct flow)
      Strong = peer-to-peer IP match or both on the same relay / STUN server at the same time
      Medium = same app call at the same time      Weak = only the time matches
  - Internet_Call_Matrix: target x target count of Strong / Medium / Weak links.
  - P2P_IP_Match: one target's destination IP = another target's public IP.
  - Same_Public_IP_Same_Time: targets on the same public IP within 5 minutes (same Wi-Fi / NAT).
  - Inter_Calling_Numbers: a number of one CDR in contact with the number of another CDR in the case:
    voice calls out / in, video calls, SMS out / in, minutes, night contacts, inter / intra operator
    and circle, and whether the other CDR also shows the contact ("Seen in Both CDRs").
  - Inter_Calling_Records: every such call / SMS / video call record.
  Operator and circle come from the IMSI (MCC-MNC) in the records (LRN operator if no IMSI).
  Video calls are read from the call type (e.g. Jio v_in / v_out) or service type.

IP ADDRESS OWNER (SERVER / TSP)
  Every report column that contains IP addresses gets a column next to it: "<column> - Server / TSP"
  (e.g. Meta (WhatsApp / Facebook / Instagram), Google, Telegram, Bharti Airtel (Indian TSP), Reliance Jio,
  Private IP, Carrier-grade NAT, "Meta ... cache server inside Bharti Airtel").
  - Built-in list (offline): main app / cloud servers and the main Airtel / Jio / Vi / BSNL / MTNL ranges.
    IPs outside it show "Unknown (not in built-in list)".
  - Exact owner + ASN for EVERY IP: download the free file "ip2asn-combined.tsv.gz" from https://iptoasn.com
    and put it in this CDR_Analyzer folder (next to CDR_Analyzer.exe if you use the exe). Do not unzip it.
    Then the column shows e.g. "Reliance Jio (Indian TSP) - RELIANCEJIO-IN Reliance Jio Infocomm Limited [AS55836, IN]".
    Download a fresh copy every few months (IP ranges change).

CONFERENCE CALLS
  - Conference_Calls: calls of one number overlapping by 10 s or more with different parties, or
    flagged as conference by the operator; "Confirmed in Participant CDR" when the participant's own
    CDR (if in the case) shows the call at the same time.
  - Conference_Call_Legs: every call record inside each conference.
  - Conference_Participants: numbers that joined conferences, how often and with which host.
  Overlapping calls can also be call waiting / hold - verify before treating as a conference.

NOTES
- App calls are encrypted: the IPDR never shows "A called B". These links are leads; confirm them
  with the app provider (e.g. WhatsApp / Meta LE request) and with CDR / tower data.
- Jio IPDR gives 30-minute allocation windows, so timing matches on Jio data are approximate.
- Mobile operators share public IPs between many users (CGNAT): a shared mobile public IP alone is
  weak evidence; a shared home / office Wi-Fi IP is stronger.
- VoIP / internet-calling / app reports are indications from IPDR ports and known IP ranges.
- "AI Investigation Reports" are automated rule-based findings (no internet / AI service is used).
- Verify findings with the original records before using them as evidence.

FILES
cdr_analyzer.py (window + command line), telecom_parser.py (reading), telecom_ipinfo.py (IP owner lookup), telecom_archive.py (zip / 7z / rar), telecom_appintel.py (application intelligence), telecom_reports.py (report engine -
add a report by adding one @report function), telecom_export.py (Excel writer), telecom_celldb.py (Cell ID Database lookup).
