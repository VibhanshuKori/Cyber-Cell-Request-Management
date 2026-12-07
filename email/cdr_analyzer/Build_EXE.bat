@echo off
cd /d "%~dp0"
title Advanced CDR Analyzer - Build EXE

set PY=
where python >nul 2>nul && set PY=python
if not defined PY ( where py >nul 2>nul && set PY=py )
if not defined PY (
  echo Python was not found. Please install Python 3.11+ first.
  pause
  exit /b
)

echo Installing packages needed to build the EXE...
%PY% -m pip install --upgrade pyinstaller pandas openpyxl xlsxwriter xlrd pyzipper py7zr pyxlsb tkinterdnd2
echo.
echo Building the EXE (2-5 minutes)...
%PY% -m PyInstaller --noconfirm --onefile --windowed --collect-all tkinterdnd2 --name "CDR_Analyzer" cdr_analyzer.py
echo.
if exist "dist\CDR_Analyzer.exe" (
  copy /y "dist\CDR_Analyzer.exe" "CDR_Analyzer.exe" >nul
  echo Ready: %~dp0CDR_Analyzer.exe
) else (
  echo The EXE was not created. Please check the error above.
)
pause
