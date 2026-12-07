# CDR / IPDR / IMEI / Cell ID / SDR / CAF Request Management

A single-server web application for a Cyber Cell. Police stations raise requests, Cyber Cell / Admin
approve them (assigning the TSP per number), and the system e-mails each TSP a grouped table.

## Run (first time and every time)

```bash
pip install flask waitress openpyxl      # waitress is optional but recommended for production
python app.py
```

* The **database, tables, default TSPs and the first admin are created automatically** if they do not exist
  (`data/cdr_manager.db`).
* The first admin password is printed in the console and saved in `data/FIRST_RUN_ADMIN_PASSWORD.txt`.
  Login as `admin`, you must change it immediately. Delete that file afterwards.
* Open `http://<server-ip>:8080` from any LAN PC. Change port/host with `CDR_PORT` / `CDR_HOST`.

## Remote police stations on different networks

Do **not** expose the plain HTTP port to the internet. Put the app behind HTTPS (nginx / IIS / Caddy reverse proxy, or
a VPN / NIC-VPN / SDWAN link) and set:

```
COOKIE_SECURE=1          # cookies only over HTTPS
TRUST_PROXY_HOPS=1       # number of reverse proxies in front; makes the log record the real client IP
```

Without `TRUST_PROXY_HOPS` the activity log records the address the connection came from (correct on a flat LAN, but it
would be the proxy's address behind a proxy). Do not set it when clients connect directly, or the header could be forged.

## Version 3 changes
00. Each number in a new request has an **optional TSP** (after Circle). If the police station selects one, it is pre-selected on the approval page; Cyber Cell can change it.
0. Times are stored and shown as **HH:MM:SS** (HH:MM is accepted and gets :00). Approval page shows **Circle before TSP**. Admin > Mail & settings has **Test SMTP connection** (connect + TLS + login, no mail sent) next to *Test IMAP connection*.
1. **Request types** (choose one): Mobile CDR, Mobile IPDR, IMEI CDR, IMEI IPDR, IPDR (IP address), Cell ID, Mobile CDR + CAF, Mobile CDR + SDR, Mobile SDR, Mobile CAF. **Cell ID** is also available (date and time per row; bulk add with a common date / time, or paste Cell ID | from date | from time | to date | to time from Excel).
2. **Duration once**: for CDR types the from / to date is entered once for the whole request. In the requisition letter, the notices, the approval page, the request page and the notesheet the duration is printed once with the case / PS-letter details instead of against every number. If the rows really have different periods (IPDR), the per-row period is shown.
3. **IPDR from Excel**: every IP can have its own from date / time and to date / time. Use *Paste from Excel* (or paste several lines straight into the first cell of a row) with the columns *IP | from date | from time | to date | to time*. Dates may be dd-mm-yyyy, dd/mm/yyyy or yyyy-mm-dd; the whole paste is rejected with row-wise messages if something is wrong or in the future.
4. **Get TSP from clipboard** (approval page): paste Excel columns *Mobile | TSP / operator | Circle*; the operator is matched with TSP names / aliases (set the aliases in Admin > TSP, e.g. "Reliance Jio", "Bharti Airtel") and the TSP and circle are filled against the respective numbers.
5. **Edit & send** (also after sending): choose the TSP the notice goes to (its e-mail address is filled automatically, the numbers move to that TSP for future "previous request" lookups), and set the duration once for all rows.
6. **Mail server Sent folder**: the copy of every sent notice is appended with IMAP to the mailbox's **Sent** folder (the folder flagged \Sent by the server is detected automatically, so it shows under *Sent items* in your mail client). Admin > Mail & settings has *Test IMAP connection*; configure the IMAP host / user / password there (a mail sent through SMTP is not stored in Sent by most servers on its own).
7. **Templates**: the preview is directly editable (bold / italic / alignment, typing); placeholder fields are protected and are converted back to {{placeholders}} when you press *Save template from preview*. Existing customised templates keep working; to get the new {{period_line}} / {{period_row}} blocks into a customised template, insert them from the placeholder list or reset it to default.

## Version 2 changes (requisition letter, notices, archive, templates)
1. **Request type chosen once** (CDR / IMEI / IPDR / Cell ID / SDR / CAF, combinations such as CDR+SDR or CDR+CAF allowed). PS letter date and from/to dates cannot be in the future (checked in the form and on the server).
2. **Requisition letter** is generated after submission (SHO of the concerned police station -> Nodal Officer through SP, all active TSP names joined by "/", submission IP and date/time) and can be printed any time (A4). Only **Cyber Cell / Admin** can edit a pending request; police-station users can no longer edit.
3. **Get all TSP** on the approval page: earlier request (TSP/circle of a previous CDR) first, then the lookup API, then the numbering series.
4. **Session time-out**: Admin > Mail & settings > idle time-out (default 30 min). A warning appears one minute before expiry.
5. **Bulk TSP lookup** (TSP lookup page, and `POST /api/v1/tsp-lookup/bulk` with `X-API-Key`, max 200 numbers per call, optional `?format=csv`). External API-key calls never use case history.
6. **Notices**: CDR/IMEI/IPDR/Cell ID go in one mail (with duration), SDR/CAF in a separate mail (no duration), each as a notice under Section 94/95 BNSS 2023 and Section 63 BSA 2023 with a declaration and "sent by ... from IP ... on ...". A copy of every sent mail is appended to an IMAP folder (Admin > Mail & settings > Server archive; a failed archive can be retried from the request page).
7. **Edit & send** is available even after a mail has been sent (a new amended notice is recorded; the old one stays in history).
8. **Notesheet** is A4 portrait, without the "mail sent date" column.
9. **Print templates**: Admin > Print Templates lets you edit the requisition letter, notesheet and both e-mail notices (placeholders, preview, reset to default). **The default legal wording must be vetted by your legal section.**

Configure after upgrading: IMAP archive, lookup API URL / auth header, session time-out. Old databases are upgraded automatically on start.

## Roles

| Role | Can do |
|---|---|
| System Admin | Everything: users, password reset, police stations, TSPs, settings, lookup data/API keys, activity log, requests, approvals |
| Cyber Cell | Create / approve / reject requests, send & resend e-mails, mark TSP replies, notesheet, reports, TSP lookup |
| Police Station | Create & edit own *pending* requests, track status of own requests only |

## Request flow

1. A request has crime/complaint no., **PS letter number and date**, and many rows (CDR, IMEI, IPDR, Cell ID, SDR, CAF).
   * CDR / IMEI: from-date and to-date. IPDR / Cell ID: date **and** time. SDR / CAF: no dates.
   * Mobiles are normalised (+91 / 0 stripped) and validated; IMEI is checked for 15 digits + Luhn checksum.
2. On the **Approvals** page, Cyber Cell / Admin picks the TSP (or **ALL**) against every row. Approval is blocked until
   every row has a TSP. "Apply suggestions" fills TSPs from the numbering-series table (verify for ported numbers).
3. On approval, rows are grouped request-wise and TSP-wise and one e-mail goes to each TSP:
   * Subject: `Crime/Complaint No. <no> - <Police Station> - <types> request`
   * To: TSP nodal e-mail(s). CC: the permanent CC from *Mail & Settings*.
   * Body: tabular rows; CDR/IMEI table shows dates, IPDR/Cell ID table shows date and time in separate columns,
     SDR/CAF table has none; always Circle, TSP, Remarks; sender's name and username in every mail.
   * **ALL** = every *active* TSP receives that row. A TSP with no e-mail address shows as a failed mail (visible, not silently skipped).
4. Failed mails can be **resent** from the request page or Email History. Successful TSPs are never re-mailed by a retry.
5. Cyber Cell marks each TSP's reply received; the police station sees stage: Pending approval, Rejected, Mail failed,
   Awaiting TSP reply, Partly replied, Reply received.

## Other features

* **Notesheet** (per date): TSP-wise consolidated e-mail count, then request-wise / TSP-wise detail including mobile numbers,
  PS letter no/date, and an SP approval block. Print button (A4 landscape) and SP-approval status tracking.
* **Dashboard**: KPIs, requests per day, by police station / TSP / type; every card and bar drills into the filtered list.
* **Status check**: by crime/complaint no., PS letter no., request no., or mobile / IMEI / IP.
* **Activity log** (admin): every login, create / edit / approve / reject / e-mail / resend / reply / export with user, **client IP**, date and time.
* **Email history**: full body stored, status, attempts, errors.
* **Export**: requests, e-mail history, user-wise summary, activity log to Excel/CSV for any period (spreadsheet formula injection is neutralised).
* **User-wise periodic summary**: raised / approved / rejected / e-mails sent / replies marked.
* **District-level centralisation**: one server, any number of police stations, each user locked to their own station's data.
* **TSP lookup API**: `GET /api/v1/tsp-lookup?mobile=98765xxxxx,...` with header `X-API-Key` (keys created by admin; calls logged).

## Things to configure after first login (Admin)

1. *Mail & Settings*: SMTP host/port/security/user, From address, **permanent CC e-mail**, office name, district, SP designation.
   Prefer `CDR_SMTP_PASSWORD` as an environment variable over storing the password in the database.
2. *TSPs*: set each TSP's nodal e-mail(s); deactivate TSPs you do not use (they are excluded from "ALL").
3. *Police Stations* and *Users*.
4. *Lookup Data & API*: import an authoritative numbering-series CSV (`prefix,operator,circle`) if you want TSP suggestions.
   The app ships with **no** series data; operator from a series can be wrong for ported numbers (MNP).

## Security notes

* Passwords hashed (PBKDF2), forced change on first login/reset, lockout after 5 failed attempts per user / 20 per IP (15 min).
* CSRF token on all changes, HttpOnly SameSite cookies, security headers, parameterised SQL, output escaping.
* Data in `data/` (database, secret key) is sensitive: restrict OS permissions, back it up regularly (`cdr_manager.db` + WAL files, or use SQLite `.backup`), and keep the server in a controlled network.
* Keep the activity log; it is append-only in the application (no delete function exists).

## Tests

Backend and browser flows were exercised with a local SMTP sink (see the delivery notes); to re-run, start the app on a
scratch `CDR_DATA_DIR` and use a test SMTP server such as `python -m aiosmtpd -n -l 127.0.0.1:1025`.

## Forgotten or tampered System Admin password

* **Another System Admin exists:** log in with that account -> Admin > Users > *Reset password* for the locked account (a temporary password is shown once; the user must change it at the next login).
* **No admin can log in:** on the server PC, open a command prompt in the app folder and run
  `python app.py --reset-admin` (or `python app.py --reset-admin <username>`). It prints a new temporary password, re-activates the account, clears the login lock and records `ADMIN_PASSWORD_RESET_CONSOLE` in the activity log. No restart is needed; the password must be changed at the next login.
* Only someone with access to the server PC / `data` folder can do this, so keep that PC and `data\` physically and Windows-account protected.
* If someone changed the password without authority: reset it as above, then check Admin > Activity log (`PASSWORD_CHANGE`, `PASSWORD_RESET`, `LOGIN`, with user and IP), review Admin > Users for unknown admin accounts or changed roles, and restrict access to the server.

## v4: divisions, e-mail OTP login, automatic letter numbers, daily backup, tray app

**Divisions / circles.** Admin > Divisions: create a division, then assign police stations to it (Admin > Police Stations > Division). Create a *Division / Circle User* (Admin > Users) linked to the division. A division user has the same access as a police-station user (create and manage requests, status check, letters, dashboard) but for **every station of the division**; when raising a request they choose the station. Police-station users still see only their own station. Cyber Cell / Admin are unchanged.

**Login OTP (police station, division and cyber cell users; only the System Admin logs in with the password alone).** After the password, a 6-digit OTP is e-mailed to the user's e-mail address (Admin > Users > E-mail, required for these roles; an existing cyber cell user without an e-mail must be given one first). Valid 5 minutes (setting), 5 wrong tries lock the attempt, resend after 30 s. The System Admin logs in with the password only (so a mail problem can never lock everybody out). The OTP mailbox is **separate** from the notice mailbox and uses SMTP only (Admin > Mail & Settings > "Login OTP e-mail"; `CDR_OTP_SMTP_PASSWORD` is supported). **If it is not configured, police-station / division / cyber cell users cannot log in** (fail-closed) - configure and test it first.

**Automatic PS letter number.** Generated by the server when a request is submitted: `<station code>/<year>/<serial>` (e.g. `KOT/2026/0001`), a separate serial for each station that restarts at 0001 every 1 January. The station code is set in Police Stations > Letter code (blank = initials of the name). The number is shown on the request, letter, notesheet and mails and cannot be edited; "Submit as new request" gets a fresh number.

**Daily database backup.** When the date changes (and at start-up if today's copy has not been sent) a consistent copy of the database is zipped and mailed through the OTP mailbox **to that mailbox's own address**. The mailed copy is the **complete** database - nothing is removed (user passwords are hashed in it; the stored SMTP / IMAP / API passwords are not, so the mailbox must be protected). To restore: stop the app, replace `data\cdr_manager.db` with the unzipped file, start the app. Status and "Send backup now" are in Mail & Settings; every send / failure is in the activity log. Keep that mailbox protected - the copy contains police data. Large databases may exceed the mailbox's attachment limit.

**Running in the background (system tray, Windows).**
1. Once: `install_requirements.bat` (installs pystray + pillow with the other packages).
2. Start: `start_tray.bat` (no console window; a shield icon appears in the system tray).
3. Tray icon (double-click = open the app in the browser): *Show console / log* (live log window - closing or minimising it only hides it to the tray; the log is also in `data\cdr_manager.log`), *Open data folder*, *Start with Windows* (tick = starts again after every restart / log-on; same as `install_autostart.bat`), *Restart server*, *Exit* (asks for confirmation).
4. Start a second copy by mistake and it just opens the browser. `python tray_app.py --console` runs the plain console server; `python app.py` still works as before. Because it is a tray program it starts when the Windows user logs on (use auto-logon on an unattended PC).

## Section 63(4)(c) BSA certificate, and duration in the requisition letter

* **Certificate:** once the reply of **every** TSP of a request is marked received (stage "Reply received"), the request page shows **Section 63(4)(c) certificate**. It opens a printable certificate that lists each TSP, record type, number / ID, period, the date the notice was e-mailed, the date the reply was received and the **mode of supply: E-mail**, with the Section 63(2) conditions, device / hash blanks and signature blocks for the certifying officer and expert. Available to the PS / division user of the request, Cyber Cell and Admin. Its text is a template (Admin > Print Templates > "Certificate under Section 63(4)(c) BSA"); `{{records_table}}` is required. The wording is a draft - have your legal section vet it.
* **Requisition letter:** every number / ID that has a duration shows it in its own row ("Period from" / "Period to", with the time for IPDR / Cell ID); SDR / CAF-only rows show "-". The separate "Period / duration" line was removed from the default letter (a customised letter keeps its own text until reset).

## Social media platform notices (Section 94 BNSS)
* **Administration > SM Platforms** (admin): add the social media platforms (name, address, optional e-mail). A platform that has notices can only be marked Inactive.
* **New SM Notice** (Cyber Cell / admin only - raised on behalf of the SP; police stations and divisions have no access; mobile numbers are stored with +91): platform -> type (FIR / Complaint / Other) -> FIR / complaint no., sections of law, police station, PS letter (number is automatic, per PS per year), letter date, Investigating Officer, remarks -> period of information sought -> brief description -> identifiers (Profile URL, Email ID, Mobile Number, IMEI, Android / Device ID, Other) added in bulk (one per line / pasted from Excel).
* After submission the printable notice (A4) is generated; with many identifiers the list continues in the next column block (2 blocks above 12 identifiers, 3 above 40). The wording is a customisable template (Administration > Print Templates > "Social media platform notice").
* **Department logo**: Administration > Settings > Department logo - saved once, printed at the top centre of every letter.
* **SM Notices** lists / searches the notices (a police station sees its own, a division its stations, Cyber Cell / admin all); a notice can be edited and re-printed.
* SM notices carry the Cyber Cell's own automatic letter number (`CC/YEAR/NNNN`, code in Settings, restarts every year) instead of a PS number. The letterhead is always the SP office; while viewing / printing choose **Superintendent of Police** or **Incharge, Cyber Cell** (designation text in Settings). After the platform acknowledges, save its **reference number** on the same page; it is shown in the notice list and is searchable.
* **SM Notesheet** (Cyber Cell / admin): date-wise notesheet of the social media notices issued that day (platform-wise statement + notice-wise details) for SP approval, with Draft / Put up / Approved status; the wording is a customisable template.
* An SM notice stays editable until its **platform reference number is saved**; saving a (non-blank) reference number locks the notice for editing (the reference number itself can still be changed). Use "Submit as new" for a correction; only an administrator can unlock / re-lock a notice (recorded in the activity log).

## One-click Windows installer
See installer\README_INSTALLER.txt - run installer\Build_Setup_EXE.bat to create CDR_Manager_Setup.exe (installs Python, packages, firewall rule, shortcuts, autostart).

## Dak (inward / outward) register
Menu "Dak (Inward / Outward)" (admin and cyber only): New Inward Dak, New Outward Dak, Dak Register, Dak Types.
- Each entry gets an automatic register number (IN/2026/0001, OUT/2026/0001) plus the dak/letter number, dak date, received/dispatched date, source/office, dak type, description, related to, mobile number(s) (+91 added), thana.
- "Action taken" is entered later from the dak page (marks it Action taken; clearing it makes it Pending again).
- Dak types are managed in Dak Types (a used type can only be made Inactive). Register can be filtered and exported to Excel / CSV.

Dak sources / offices are a master too (menu: Dak Sources / Offices; can also be added from the dak form with "+ New"). The thana is chosen from the Police Stations master. Earlier free-text entries are converted into the masters automatically on upgrade.

## Cyber FIR register
Menu "Cyber FIR" (admin and cyber only): New Cyber FIR, Cyber FIR Register. Fields: police station (from the Police Stations master), FIR date, FIR number, sections of law, E-Zero FIR number(s) and NCRP acknowledgement number(s) (several, one per line), complainant name, mobile (+91 added), FIR status (Pending / Chargesheeted / Closure) with the chargesheet / closure date. Status can be updated from the FIR page; the register can be filtered and exported to Excel / CSV. A FIR cannot be entered twice (same police station, number and year) and cannot be deleted. Form order: police station, FIR date, FIR number, sections of law, complainant, mobile, E-Zero / NCRP numbers, then an optional Remarks box above the FIR status (Remarks is also in the Excel / CSV export). FIR type is a dropdown (Financial Fraud, Mule Account, Fake Social Media Accounts, FAST to start with; more can be added with "+ New" on the form or from Cyber FIR > FIR Types; a used type can only be made Inactive). The register can be filtered by FIR type and the export has a FIR Type column.

Dak "Action taken" is now a dropdown from the Dak Actions list (Pending [default], Forwarded to PS, Reply Sent, Filed, No Action; more can be added from Dak Actions or the "+ New" button on the dak page) plus free-text Action remarks. Earlier free-text actions are kept as remarks with the action "Action taken".

Inward / outward linking: "Related to" is multi-line. The outward form starts with the auto outward number, then an optional "In reply to inward dak" field (type the IN/.. request number; blank by default). Choosing one fills source, type, related to, mobile, thana and description from the inward dak; on save the inward dak's action becomes "Reply Sent" with the outward dispatch date as the action date (and a remark with the outward number). The outward form has no letter number / letter date fields (the outward number is used). If the outward dak is edited and linked to a different inward number (or the link is cleared), the earlier inward dak goes back to Pending (remarks NIL, action date cleared) and the new inward dak gets the dispatch details. One inward dak can have only one outward dak (already replied inwards are not offered); the link itself is optional. If Sent to or Dak type is changed after linking, the inward request number is cleared (the link is dropped).

## Light / dark theme
A "Light / Dark / System" selector is in the top bar (and on the login page). The choice is remembered in the browser (per computer / browser) and applies to the whole application; "System" follows the operating system setting. Letters, notesheets and printouts always stay white.

## Accused Profile module (admin + Cyber Cell only)

Left menu → **Accused Profile**: *Accused Profiles*, *New Case*, *Cases*, *New Person*.

* **Case** (auto number `AP/<year>/<nnnn>`): FIR number, FIR date, police station, sections of law, type of crime, date of offence, crime-scene address, **latitude/longitude** (map link), crime-scene details, brief facts.
* **Person profile** (accused / suspect / family-associate): name, alias, father/husband, gender, age/DOB, occupation, address, gang, remarks, photographs (resized in the browser, max 4 MB stored).
* **Information heads** (any number of entries, each with source, date and *who entered it*): Mobile, IMEI, E-mail, Social media, Aadhaar, PAN, Passport, Other ID, Bank account, VPA/UPI, E-commerce, Vehicle, Address, Type of crime, Crime history, Travel, Other.
* **Information Heads (master):** menu *Accused Profile → Information Heads*. New heads (e.g. Gold Loan Accounts, Wallet IDs) can be added at any time with their own field labels, profile section, optional date and cross-match warning. Standard heads can be renamed / made inactive; a head with entries can only be made Inactive.
* Opening a profile compiles everything head-wise, with cases, photographs, family / friends / gang members (their mobile, IMEI, address) and a warning when the same identifier exists in another profile. **Print profile** is available.
* **Family tree**: parents / grandparents above, spouse & siblings alongside, children below; optional dashed links for friends, gang and associates. Click a person to open him, use **+** on any person to add his relatives. Printable.
* Entries can be deleted only by the person who entered them or the System Admin. Persons and cases are never deleted (a person can be removed from a case).
* **Backup:** photographs are stored in `data/ap_photos/` — include this folder together with the database in every backup.
* Physical description of a person: physical complexion / build, skin colour, height (cm), weight (kg), hair style, eye colour, habits, identification marks (plus occupation) - entered in *Edit basic details* and shown on the profile and its print.

## E-mail reference number, reply tracking and "Reply sent to PS"

* **Reference number:** every e-mail sent to a TSP gets a unique number `EML-<year>-<serial>` (restarts every year), printed at the **start of the subject** (`EML-2026-00012 - REQ-..., Crime No. ...`) and in the mail's "Sent by" line. A retry of a failed mail keeps its number; "Send again" / "Edit & send" create a new mail with a new number. Shown in the request page and in *Email History* (also searchable there).
* **Inbox tracking (needs the IMAP settings):** *Admin > Mail & Settings > Server archive & reply tracking*. The inbox folder (default `INBOX`) of the same mailbox is checked every N minutes (default 5, `0` = off) and by the buttons *Check inbox for replies* (request page) / *Check inbox for TSP replies now* (settings). A message whose subject carries a reference number, that arrived after the notice was sent and was not sent from our own mailbox, marks the reply **of that e-mail** as received with its date and time ("Auto-marked from inbox"; sender shown to Cyber Cell / admin). Replies can still be marked or corrected by hand. If a reply that was found automatically is removed by hand with *Undo*, the next inbox check marks it again while that mail is still in the inbox.
* **Reply sent to PS (per e-mail):** every notice has its own *Reply sent to PS* button (date, note). It is enabled only after the TSP's reply to that e-mail is marked received (by hand or from the inbox), and the date cannot be earlier than that reply. The request stage becomes **Partly sent to PS** while only some notices are done and **Reply sent to PS** when all are. *Undo PS* removes a mark; a TSP reply cannot be undone while its PS mark exists. The Section 63(4)(c) certificate stays available.
* **Cyber Cell login through OTP:** *Admin > Mail & Settings > Login OTP...* has a switch **Cyber Cell login through OTP** (default On). On: password + e-mail OTP is mandatory for Cyber Cell users. Off: password alone is enough for them (police station / division users always use the OTP; the System Admin never). While it is Off, a Cyber Cell user can be created without an e-mail address.

* **Replies are per e-mail:** every notice (TSP + with/without duration, amended mails included) has its own *Mark reply* and its own *Reply sent to PS*. If a TSP got two notices for a request, both must be answered before the stage becomes *Reply received*. Databases from the earlier per-TSP version are converted automatically: the old reply is copied to each sent e-mail of that TSP.

## Approvals page - all-request buttons
At the top of **Approvals** (when requests are waiting):
- **Copy ALL mobile numbers** - unique numbers of every listed request whose Circle is blank or TSP is not selected (i.e. still pending), comma separated, to the clipboard.
- **Fetch ALL Request TSP** - reads the clipboard (`Mobile | Circle | TSP`, e.g. copied from Excel; a paste box opens if the browser blocks clipboard reading), fills Circle/TSP of every matching number in every request and **saves** it (without approving; it is still there after a refresh).
- **Reset ALL TSP** - after a confirmation clears the TSP and the Circle of every number in every listed request (also what was saved earlier or chosen by the police station), so the list can be filled again.
- **Send ALL EMAIL** - after a confirmation, approves every request whose numbers all have a TSP and sends its e-mails, request by request. Requests with a missing TSP are skipped and stay highlighted; failures are listed (use Resend later).

### Clipboard sheets with a header row
Wherever data is pasted / fetched from the clipboard (new request form "Paste from Excel", Approvals "Get circle / TSP from clipboard", "Fetch ALL Request TSP"), a sheet whose first row is a header is read by column name: only the **number** (IMEI/Mobile/Number/MSISDN/Cell ID/IP), the **State or Circle** and the **Operator/TSP** columns are used, in any position. Dates, "... Code" columns, FIR/complaint no., section etc. are ignored (in the request form the period is set with "Apply to all rows"). Sheets without a header keep the earlier Number | Circle | TSP reading.

### Email history - "Check ALL TSP replies now"
Shown to admin/cyber when IMAP is configured. One click scans the inbox immediately for replies to every e-mail still awaiting a TSP reply (same matching as the background check), marks them with the reply date/time and refreshes the list.

### Operator names
Operator names from the API, numbering series or a pasted sheet are reduced to the TSP of the master: "Reliance Jio Infocomm Limited" -> Jio, "Vodafone / Idea / Vodafone Idea" -> Vi, "BSNL GSM" -> BSNL (also Bharti Airtel -> Airtel, Mahanagar -> MTNL). Aliases in the TSP master still work in addition. The built-in list is `TSP_SYNONYMS` in app.py.

### CDR request: optional Investigating Officer, visibility to PS / Division
The Investigating Officer is no longer mandatory. Cyber Cell / Admin see "Show this request's data to Division / Police station user?" on the request form (Yes by default). **No** hides the request (list, details, certificate, dashboard counts) from police station and division users - it stays visible to Cyber Cell / Admin, who see a "Hidden from PS" badge. It can be changed later with Edit while the request is pending. Requests raised by a PS user are always visible to that PS.

### MARG case type and IMSI request types
- The case **Type** list of a CDR request is now FIR / Complaint / MARG / Other (the Sections box still appears for FIR only).
- New request types **IMSI CDR** (date to date) and **IMSI SDR + CAF** (no duration), next to the IMEI ones. IMSI must be 15 digits (spaces are removed); it is shown as "IMSI" in the TSP mail. TSP lookup by history / API works for mobile numbers only, so the TSP of an IMSI is chosen by hand (as for IMEI). The request-type buttons are now laid out 6 per row.
- MARG is also available in the case Type of the social media request form.

## Resetting the database
`python reset_database.py` (stop the server first) empties every table except Settings after a typed `RESET` confirmation and a backup copy in data/backups. `--keep-masters` also keeps users, divisions, police stations, TSPs/series, templates, dak masters, platforms, cyber FIR types, information heads and API keys, wiping only the working data. See the top of the file for all options. After a full reset a new `admin` login is created at the next start.

## Email Reply to PS (module, on / off in Settings)
Admin > Settings > "Email Reply to PS (module)". When **On** (and the IMAP inbox check is configured), every TSP reply that the inbox check finds - only replies that arrive after switching it on - is handled automatically:
- **Recipients**: To = e-mail of the police station of the request (Police Stations master); **Cc = the division's e-mail id** (Admin > Divisions; if blank, the e-mail ids of the active division users). Every mail sent by the module is also kept in the server archive (IMAP Sent folder, same as the TSP notices).
- **Reply without attachment**: forwarded ("Fwd: ...") to the police station (copy to the division); the e-mail is marked **Reply sent to PS** with the forward date and time (shown as "Forwarded automatically").
- **Reply with attachment(s)**: Request number (REQ-yyyy-nnnnn) and E-mail number (EML-yyyy-n) are read from the subject; `<reply folder>\<request number>\<e-mail number>\` is created if missing and the attachments are saved there (original mail beside it as `<e-mail number>_original_mail.eml`; signature pictures are ignored). In the background the **CDR analyzer** (`email\cdr_analyzer`, driven by `email\run_reply_analysis.py`) analyses every Excel / CSV / text file and every zip / 7z / rar / tar file (also archives inside archives; passwords written in the TSP mail text are tried) and writes the reports to `<e-mail number>_CDR_Reports`. The mail to the police station (copy to the division) carries **all raw files as received first, then the processed files (consolidated and individual reports)**; files that cannot be processed (e.g. PDF) are forwarded as received and listed in the mail as "Not processed"; **NIL files** (a short csv / txt / Excel that only says "No records found" / "NIL") are not processed either, they go as received and are listed as "NIL / no data" (when every file is NIL no analysis is run), and nothing is analysed when the reply has no analysable file. A mail holds up to **35 MB** of attachments (the mail server must accept about 47 MB); a bigger set is split into several mails (part 1/2 ...), a single file above 35 MB is zipped. If the analyzer cannot read the files, only the raw files go (with a note). After sending, the e-mail is marked **Reply sent to PS** (date and time) and a failure is retried at the next inbox check (up to 5 times) or with the **Mail to PS** button.
- **Protected zip / 7z / rar files**: the password is looked for in the subject and the text (plain and HTML) of the TSP mail - after the words password / pwd / passcode (also on the next line, or the word before "... is the password") - and, when the file stays closed, in the other mails of the TSP (same e-mail reference in the subject, or the same sender since two days before; small mails only). While no password works the mail to the police station is **held** (status *Waiting for password*, looked at again every 10 minutes); the Cyber Cell can type the password with the **Password** button of TSP Reply Files (kept in `<e-mail number>_mail_passwords.json` beside the e-mail folder, not in the database; the files are then analysed and mailed at once). After 24 hours the files are mailed as received, with a note.
- **What is attached to the mail**: only data files - Excel (xlsx / xls / xlsm / xlsb), csv / txt, PDF and every compressed format (zip, zipx, 7z, rar, tar, tgz, gz, bz2, xz, cab, arj, lzh, iso, split parts ...); the analyzer opens zip / 7z / rar / tar, the other formats go as received. Mail files (.eml / .msg), pictures, html and other files are **not** attached (they stay in the e-mail folder and are named in the mail). The **Send ALL replies** button of TSP Reply Files mails every reply that has not reached the police station yet (failed forwards are tried again).
- **One processed file**: when only ONE file of the TSP was processed, only its individual report is attached (no consolidated workbook; the raw files still go first); with two or more processed files the consolidated and the individual reports are attached. **Check Inbox Now** (TSP Reply Files) reads the inbox at once instead of waiting for the next automatic check. The module is switched **On / Off with the Module button on the TSP Reply Files page** (no longer in Settings). **Redo / Process** (TSP Reply Files): a reply that was received earlier (also one already forwarded, or marked by hand / before the module was On) is downloaded again from the inbox, saved, analysed / processed and mailed to the police station with a copy to the division. The folder and report folder of the earlier run are kept (renamed `_old_<time>`). **"Part i/n" in the subject** (also `Part 2 of 3`, `(2/3)`, `[2/3]`): `Part 1/1` is processed and forwarded at once (no wait); `Part i/n` waits until all n mails of that e-mail are in and then processes them together (status "Waiting for part 3 of 3"). If a part never comes, the parts that are in are processed after the wait time of the setting below (30 minutes when it is 0) and the mail says which part was not received. **Parts of a big reply:** a TSP often sends a big reply in several mails (attachments, or a split archive `name.zip.001`, `.002` in different mails). After the LAST mail the module waits the time set in Settings (**Wait for more parts**, minutes, default 30, 0 = do not wait; the Mail to PS / Send ALL / Password buttons do not wait), then the files of all those mails are collected in one folder, split volumes are joined, everything is analysed once and ONE reply is mailed to the police station (copy to the division); the other mails show "Combined". Mails that arrive after that go as a separate reply. **Large files (auto split):** attachments are packed into mails of at most 35 MB; a bigger file is zipped, and when even the zip is bigger than 35 MB it is split into parts `name.zip.001`, `.002` ... (one part per mail, up to 60 parts); the mail text explains how to join them (7-Zip: open the first part; Windows: `copy /b name.zip.001+name.zip.002 name.zip`). **Several mails for one e-mail reference:** the automatic acknowledgement of the TSP portal (body with "Query Created Successfully" / "Request submitted successfully") is not a reply and is ignored. Every real reply mail of the same e-mail reference is forwarded / processed on its own (each in its own folder: `<EML-ref>`, `<EML-ref>_m2`, `_m3` ...; the page shows "reply mail 2" ...) and a mail that arrives later is forwarded too (looked for every 5 minutes for 15 days after the last reply). The e-mail and the request carry the date and time of the LAST forward. **Show Pending Replies** (next to the date pickers) looks in the inbox for the TSP replies of the period that are not processed / forwarded yet and lists them (nothing is changed); tick them and **Process selected / Process All**. Optional **From / To** date pickers next to it: with a period the button checks the inbox for the replies of those dates and forwards (to the police station, copy to the division) every reply of the period that has not been forwarded yet - also the ones that arrived before the module was switched on. A reply is forwarded only once; the module must be On.
- **Runs continuously**: while the module is On (and IMAP is configured) the server reads the inbox **automatically every minute** (a background thread of the server / tray program, whatever "check the inbox every ... minutes" says; that setting is used while the module is Off). Nothing is read from the mail server when no notice is waiting for a reply. A reply is forwarded / saved and mailed to the police station (copy to the division) as soon as it is found, and a failed forward or mail is tried again at the next check. Two inbox checks never run together. TSP Reply Files shows the check interval, the time and result of the last check.
- **Hidden requests**: a request created with "Show this request's data to Division / Police station user? **No - only Cyber Cell / Admin**" gets **no auto reply at all** (nothing is forwarded, saved or mailed to the police station / division; the TSP reply is only marked). The Cyber Cell / Admin closes such a request with **Force close** on the request page (a reason is required; stage becomes Force closed, note `Force closed by ...`, activity log REQUEST_FORCE_CLOSE); **Re-open** withdraws it. Force close works for any approved request.
- **Request status**: when the latest e-mail of every TSP notice of the request is sent and marked "Reply sent to PS" (by the module or by hand), the module closes the request (`requests.final_at`, activity log REQUEST_COMPLETED) and its stage is **Reply sent to PS**; undoing a PS mark takes the final mark away. A request closed by hand with Force close shows the stage **Force closed**.
- **TSP Reply Files** (Cyber Cell menu): list of everything the module handled, with Mail to PS / Mail originals / Analyse / Open folder / Copy path and the mail status (to, copy, archive). **Analyse** runs the CDR analyzer that is kept in the project folder `email\cdr_analyzer\` (copy of the CDR_Analyzer tool; needs `pip install pandas openpyxl xlsxwriter xlrd`, optional `pyzipper py7zr pyxlsb`) on the saved files (it also runs by itself before mailing); the reports are written beside the e-mail folder as `<e-mail number>_CDR_Reports` and a log as `<e-mail number>_analysis_log.txt`.


## Security hardening (v7n)
- Logout, password change/reset and a copied session cookie: every login carries a per-user session version; logout or a password change cuts off all other sessions of that user. A cookie is also tied to the browser (User-Agent) and, optionally, the IP (Settings > Office & security).
- Password rule: at least 10 characters with upper-case, lower-case and a digit; common passwords and passwords containing the username are refused.
- Lock-out (Settings, all limits adjustable): wrong passwords are counted per user + PC (default 5), per user from any PC (15), per PC (20); lock time default 15 minutes. An outsider can therefore no longer lock the real user out of his own PC.
- Unknown usernames take the same time as real ones; a wrong HTTP method returns 405; control characters are removed from text fields; the Activity-log filters are escaped.
- HTTPS: run the app behind an HTTPS reverse proxy (or with a certificate), set `COOKIE_SECURE=1` and `TRUST_PROXY_HOPS=1` (when a proxy is used). The `Strict-Transport-Security` header is sent automatically on HTTPS connections.
