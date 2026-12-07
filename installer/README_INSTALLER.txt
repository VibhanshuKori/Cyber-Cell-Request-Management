CDR Manager - one click installer
==================================

A. Make the setup exe (once, on any Windows PC; needs no extra software)
   1. (Optional, for PCs WITHOUT internet) double-click  Prepare_Offline_Bundle.bat
      on a PC that has internet. It downloads the Python installer and all packages.
   2. Double-click  Build_Setup_EXE.bat
      -> creates  CDR_Manager_Setup.exe  in this folder.

B. Install on a new PC
   Copy CDR_Manager_Setup.exe to the new PC and double-click it (click Yes on the admin prompt).
   It will: install Python if missing, create a private environment, install flask/openpyxl/
   waitress/pystray/pillow, open firewall port 8080, create desktop + Start menu shortcuts,
   enable start-with-Windows, start the program and open the browser.
   The setup asks you to BROWSE for the install folder (default C:\CDR_Manager; a CDR_Manager
   sub-folder is created inside the folder you pick). Data is in <install folder>\data.
   - Running the setup again = upgrade. Data is kept and also copied to <install folder>_backup.
   - To move to a new PC: copy the old data folder into <install folder>\data afterwards
     (stop the program first).
   - Log of the setup: %TEMP%\cdr_manager_setup.log
   - Uninstall: Start menu > CDR Manager > Uninstall CDR Manager (asks before deleting data).
