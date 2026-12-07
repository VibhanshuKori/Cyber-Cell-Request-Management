# Run once on a PC WITH internet to build an OFFLINE setup (python installer + all packages bundled).
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = Split-Path -Parent $Here
$PyVersion = "3.12.8"
$off = Join-Path $Here "offline"
New-Item -ItemType Directory -Path (Join-Path $off "wheels") -Force | Out-Null
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
Write-Host "Downloading Python $PyVersion installer..."
Invoke-WebRequest -Uri "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-amd64.exe" -OutFile (Join-Path $off "python-installer.exe") -UseBasicParsing
Write-Host "Downloading packages..."
$pip = $null
if (Get-Command py -ErrorAction SilentlyContinue) { $pip = @("py", "-3", "-m", "pip") } elseif (Get-Command python -ErrorAction SilentlyContinue) { $pip = @("python", "-m", "pip") }
if (-not $pip) { Write-Host "Python/pip is needed on this PC only to download packages. Install Python first." -ForegroundColor Red; Read-Host "Enter"; exit 1 }
$exe = $pip[0]; $rest = @(); if ($pip.Count -gt 1) { $rest = $pip[1..($pip.Count - 1)] }
& $exe @rest download --only-binary=:all: --platform win_amd64 --python-version 3.12 --implementation cp -r (Join-Path $Root "requirements.txt") -d (Join-Path $off "wheels")
if ($LASTEXITCODE -ne 0) { Write-Host "Package download failed." -ForegroundColor Red; Read-Host "Enter"; exit 1 }
Write-Host "Offline bundle ready in $off - now run build_setup_exe.bat" -ForegroundColor Green
Read-Host "Press Enter to close"
