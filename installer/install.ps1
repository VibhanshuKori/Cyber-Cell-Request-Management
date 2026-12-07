# CDR Manager - installer. Installs Python (if needed), a private virtual environment,
# all required packages, firewall rule, shortcuts and autostart. Safe to re-run (upgrade keeps data).
param([string]$InstallDir = "", [int]$Port = 8080)
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$PyVersion = "3.12.8"
$PyUrl = "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-amd64.exe"
Start-Transcript -Path (Join-Path $env:TEMP "cdr_manager_setup.log") -Force | Out-Null

function Say($m) { Write-Host ("[CDR Manager] " + $m) -ForegroundColor Cyan }
function Test-Py($exe) {
    $ErrorActionPreference = 'Continue'
    try {
        $v = & $exe -c "import sys, tkinter; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and $v -and ([version]$v -ge [version]'3.9')) { return $true }
    } catch { }
    return $false
}
function Find-Python {
    $ErrorActionPreference = 'Continue'
    $cands = @()
    try { $p = & py -3 -c "import sys; print(sys.executable)" 2>$null; if ($p) { $cands += $p } } catch { }
    foreach ($root in @("$env:ProgramFiles", "$env:LOCALAPPDATA\Programs\Python")) {
        if (Test-Path $root) {
            foreach ($d in (Get-ChildItem $root -Directory -Filter "Python3*" -ErrorAction SilentlyContinue | Sort-Object Name -Descending)) {
                $cands += (Join-Path $d.FullName "python.exe")
            }
        }
    }
    foreach ($c in $cands) { if ($c -and (Test-Path $c) -and (Test-Py $c)) { return $c } }
    return $null
}

function Select-InstallDir {
    $default = "C:\CDR_Manager"
    try { $prev = (Get-ItemProperty -Path "HKLM:\SOFTWARE\CDR Manager" -ErrorAction Stop).InstallDir; if ($prev) { $default = $prev } } catch { }
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.Application]::EnableVisualStyles()
    $dlg = New-Object System.Windows.Forms.FolderBrowserDialog
    $dlg.Description = "Select the folder where CDR Manager should be installed (a 'CDR_Manager' sub-folder is created inside it). Cancel = use $default"
    $dlg.ShowNewFolderButton = $true
    $parent = Split-Path -Parent $default
    if ($parent -and (Test-Path $parent)) { $dlg.SelectedPath = $parent }
    $top = New-Object System.Windows.Forms.Form
    $top.TopMost = $true
    $r = $dlg.ShowDialog($top)
    if ($r -ne [System.Windows.Forms.DialogResult]::OK -or -not $dlg.SelectedPath) { return $default }
    $sel = $dlg.SelectedPath.TrimEnd('\')
    if ((Split-Path -Leaf $sel) -eq "CDR_Manager" -or (Test-Path (Join-Path $sel "tray_app.py"))) { return $sel }
    return (Join-Path $sel "CDR_Manager")
}
function Stop-Running {
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.ProcessId -ne $PID -and (
            ($_.CommandLine -and $_.CommandLine -like "*tray_app.py*") -or
            ($_.ExecutablePath -and $_.ExecutablePath -like "$InstallDir\venv\*"))
    } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 2
}
function New-Shortcut($path, $target, $arguments, $workdir, $desc) {
    $ws = New-Object -ComObject WScript.Shell
    $s = $ws.CreateShortcut($path)
    $s.TargetPath = $target; $s.Arguments = $arguments; $s.WorkingDirectory = $workdir
    $s.Description = $desc; $s.IconLocation = "$target,0"
    $s.Save()
}

$ok = $false
try {
    Write-Host ""
    Write-Host "=============================================" -ForegroundColor Yellow
    Write-Host "   CDR Manager - One Click Setup" -ForegroundColor Yellow
    Write-Host "=============================================" -ForegroundColor Yellow
    Write-Host ""
    if (-not $InstallDir) {
        $InstallDir = Select-InstallDir
        $c = Read-Host "Install CDR Manager in '$InstallDir'. Press Enter to continue (or type N to cancel)"
        if ($c -match '^[nN]') { throw "Cancelled by user." }
    }
    Say "Install folder: $InstallDir"
    $appZip = Join-Path $Here "app.zip"
    if (-not (Test-Path $appZip)) { throw "app.zip not found next to the installer." }

    # ---- optional offline bundle (python installer + wheels)
    $off = $null
    $offZip = Join-Path $Here "offline.zip"
    if (Test-Path $offZip) {
        $off = Join-Path $env:TEMP "cdr_offline"
        if (Test-Path $off) { Remove-Item $off -Recurse -Force }
        Say "Unpacking offline bundle..."
        Expand-Archive -Path $offZip -DestinationPath $off -Force
    }

    # ---- 1. Python
    Say "Step 1/6: checking Python..."
    $py = Find-Python
    if (-not $py) {
        $inst = Join-Path $env:TEMP "python-installer.exe"
        if ($off -and (Test-Path (Join-Path $off "python-installer.exe"))) {
            Copy-Item (Join-Path $off "python-installer.exe") $inst -Force
        } else {
            Say "Python not found - downloading Python $PyVersion (needs internet)..."
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            try { Invoke-WebRequest -Uri $PyUrl -OutFile $inst -UseBasicParsing } catch {
                Say "Download failed: $_"
                if (Get-Command winget -ErrorAction SilentlyContinue) {
                    Say "Trying winget..."
                    winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements
                    $inst = $null
                } else { throw "Could not download Python. Connect to the internet or use an offline setup built with prepare_offline.bat." }
            }
        }
        if ($inst) {
            Say "Installing Python (silent, a minute or two)..."
            $pr = Start-Process -FilePath $inst -ArgumentList "/quiet InstallAllUsers=1 PrependPath=1 Include_launcher=1 Include_tcltk=1 Include_test=0" -Wait -PassThru
            if ($pr.ExitCode -ne 0 -and $pr.ExitCode -ne 3010) { throw "Python installer failed (exit code $($pr.ExitCode))." }
        }
        $py = Find-Python
        if (-not $py) { throw "Python was installed but could not be located. Restart the PC and run the setup again." }
    }
    Say ("Using Python: " + $py)

    # ---- 2. copy application (data folder is never touched)
    Say "Step 2/6: copying application to $InstallDir ..."
    Stop-Running
    $dataDir = Join-Path $InstallDir "data"
    if (Test-Path $dataDir) {
        $bk = ($InstallDir.TrimEnd('\') + "_backup\data_") + (Get-Date -Format "yyyyMMdd_HHmmss")
        Say "Existing data found - backing up to $bk"
        New-Item -ItemType Directory -Path $bk -Force | Out-Null
        Copy-Item (Join-Path $dataDir "*") $bk -Recurse -Force
    }
    New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
    Expand-Archive -Path $appZip -DestinationPath $InstallDir -Force
    Copy-Item (Join-Path $Here "uninstall.ps1") (Join-Path $InstallDir "uninstall.ps1") -Force

    # ---- 3. virtual environment + packages
    Say "Step 3/6: creating Python environment and installing packages..."
    $venvPy = Join-Path $InstallDir "venv\Scripts\python.exe"
    if (-not (Test-Path $venvPy)) {
        & $py -m venv (Join-Path $InstallDir "venv")
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPy)) { throw "Could not create the virtual environment." }
    }
    $req = Join-Path $InstallDir "requirements.txt"
    $done = $false
    $wheels = $null
    if ($off) { $wheels = Join-Path $off "wheels" }
    if ($wheels -and (Test-Path $wheels)) {
        Say "Installing packages from the offline bundle..."
        & $venvPy -m pip install --no-index --find-links $wheels -r $req
        if ($LASTEXITCODE -eq 0) { $done = $true } else { Say "Offline install failed - trying online." }
    }
    if (-not $done) {
        Say "Installing packages from the internet..."
        & $venvPy -m pip install --disable-pip-version-check -r $req
        if ($LASTEXITCODE -ne 0) { throw "Package installation failed. Check the internet connection and run the setup again." }
    }
    & $venvPy -c "import flask, openpyxl, waitress, pystray, PIL; print('packages OK')"
    if ($LASTEXITCODE -ne 0) { throw "Package check failed." }

    # ---- 4. firewall
    Say "Step 4/6: opening TCP port $Port in Windows Firewall (for LAN / police-station access)..."
    try {
        Get-NetFirewallRule -DisplayName "CDR Manager" -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction SilentlyContinue
        New-NetFirewallRule -DisplayName "CDR Manager" -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Any | Out-Null
    } catch { Say "Firewall rule could not be created: $_" }

    try {
        New-Item -Path "HKLM:\SOFTWARE\CDR Manager" -Force | Out-Null
        Set-ItemProperty -Path "HKLM:\SOFTWARE\CDR Manager" -Name InstallDir -Value $InstallDir
    } catch { }
    # ---- 5. shortcuts + autostart
    Say "Step 5/6: shortcuts and automatic start..."
    $pyw = Join-Path $InstallDir "venv\Scripts\pythonw.exe"
    $desk = [Environment]::GetFolderPath('CommonDesktopDirectory')
    $menu = Join-Path ([Environment]::GetFolderPath('CommonPrograms')) "CDR Manager"
    New-Item -ItemType Directory -Path $menu -Force | Out-Null
    New-Shortcut (Join-Path $desk "CDR Manager.lnk") $pyw "tray_app.py" $InstallDir "Start CDR Manager"
    New-Shortcut (Join-Path $menu "CDR Manager.lnk") $pyw "tray_app.py" $InstallDir "Start CDR Manager"
    New-Shortcut (Join-Path $menu "Uninstall CDR Manager.lnk") "powershell.exe" ("-NoProfile -ExecutionPolicy Bypass -File `"" + (Join-Path $InstallDir "uninstall.ps1") + "`"") $InstallDir "Uninstall CDR Manager"
    Push-Location $InstallDir
    & $venvPy tray_app.py --install-autostart
    Pop-Location

    # ---- 6. start
    Say "Step 6/6: starting CDR Manager..."
    Start-Process -FilePath $pyw -ArgumentList "tray_app.py" -WorkingDirectory $InstallDir
    Start-Sleep -Seconds 6
    $ips = @()
    try { $ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } | ForEach-Object { $_.IPAddress } } catch { }
    Write-Host ""
    Write-Host "=============================================" -ForegroundColor Green
    Write-Host "   Installation complete" -ForegroundColor Green
    Write-Host "=============================================" -ForegroundColor Green
    Write-Host "  This PC : http://127.0.0.1:$Port/"
    foreach ($ip in $ips) { Write-Host "  LAN     : http://${ip}:$Port/" }
    Write-Host "  Folder  : $InstallDir   (data is in $InstallDir\data)"
    Write-Host "  The program starts automatically when you log on to Windows."
    $ok = $true
    Start-Process "http://127.0.0.1:$Port/"
} catch {
    Write-Host ""
    Write-Host ("ERROR: " + $_) -ForegroundColor Red
    Write-Host ("Details are in: " + (Join-Path $env:TEMP "cdr_manager_setup.log"))
}
try { Stop-Transcript | Out-Null } catch { }
Write-Host ""
Read-Host "Press Enter to close"
