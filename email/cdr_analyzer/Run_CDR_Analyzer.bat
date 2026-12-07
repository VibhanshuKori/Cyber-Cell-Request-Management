@echo off
cd /d "%~dp0"
title Advanced CDR Analyzer

set PY=
where python >nul 2>nul && set PY=python
if not defined PY ( where py >nul 2>nul && set PY=py )
if not defined PY (
  echo Python was not found. Install Python 3.11+ from https://www.python.org/downloads/
  echo  ^(tick "Add python.exe to PATH" during installation^) and run this file again.
  pause
  exit /b
)

%PY% -c "import pandas, openpyxl, xlsxwriter" 2>nul
if errorlevel 1 (
  echo Installing required packages: pandas, openpyxl, xlsxwriter, xlrd ...
  %PY% -m pip install --upgrade pandas openpyxl xlsxwriter xlrd
)

%PY% -c "import tkinterdnd2" 2>nul
if errorlevel 1 (
  echo Installing drag ^& drop support: tkinterdnd2 ...
  %PY% -m pip install tkinterdnd2
)
%PY% -c "import pyzipper, py7zr, pyxlsb" 2>nul
if errorlevel 1 (
  echo Installing optional packages for password zip ^(AES^) 7z and xlsb files: pyzipper, py7zr, pyxlsb ...
  %PY% -m pip install pyzipper py7zr pyxlsb
)

%PY% cdr_analyzer.py %*
if errorlevel 1 pause
