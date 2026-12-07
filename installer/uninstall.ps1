# CDR Manager - uninstaller (data is kept unless you choose to delete it)
$InstallDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$id = [Security.Principal.WindowsIdentity]::GetCurrent()
if (-not (New-Object Security.Principal.WindowsPrincipal($id)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Start-Process powershell.exe -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$($MyInvocation.MyCommand.Path)`"" -Verb RunAs
    exit
}
Write-Host "This removes CDR Manager from $InstallDir"
$delData = Read-Host "Also DELETE all data (database, attachments)? type YES to delete, Enter to keep"
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.ProcessId -ne $PID -and (($_.CommandLine -and $_.CommandLine -like "*tray_app.py*") -or ($_.ExecutablePath -and $_.ExecutablePath -like "$InstallDir\venv\*"))
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 2
$venvPy = Join-Path $InstallDir "venv\Scripts\python.exe"
if (Test-Path $venvPy) { Push-Location $InstallDir; & $venvPy tray_app.py --remove-autostart; Pop-Location }
try { Get-NetFirewallRule -DisplayName "CDR Manager" -ErrorAction SilentlyContinue | Remove-NetFirewallRule } catch { }
Remove-Item (Join-Path ([Environment]::GetFolderPath('CommonDesktopDirectory')) "CDR Manager.lnk") -Force -ErrorAction SilentlyContinue
Remove-Item (Join-Path ([Environment]::GetFolderPath('CommonPrograms')) "CDR Manager") -Recurse -Force -ErrorAction SilentlyContinue
if ($delData -ceq "YES") {
    Start-Process cmd.exe -ArgumentList "/c timeout /t 3 >nul & rmdir /s /q `"$InstallDir`"" -WindowStyle Hidden
    Write-Host "Everything (including data) will be deleted."
} else {
    Get-ChildItem $InstallDir -Force | Where-Object { $_.Name -ne "data" -and $_.Name -ne "uninstall.ps1" } | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host "Program removed. Your data is still in $InstallDir\data"
}
try { Remove-Item "HKLM:\SOFTWARE\CDR Manager" -Recurse -Force -ErrorAction SilentlyContinue } catch { }
Read-Host "Press Enter to close"
