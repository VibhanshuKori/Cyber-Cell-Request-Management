# Builds CDR_Manager_Setup.exe using IExpress (built into every Windows).
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = Split-Path -Parent $Here
$Stage = Join-Path $Here "_stage"
$Out = Join-Path $Here "CDR_Manager_Setup.exe"
if (Test-Path $Stage) { Remove-Item $Stage -Recurse -Force }
New-Item -ItemType Directory -Path $Stage | Out-Null
if (Test-Path $Out) { Remove-Item $Out -Force }

function New-Zip($zipPath, $items) {   # $items: list of @{src=...; entry=...}
    $fs = [IO.File]::Open($zipPath, 'Create')
    $zip = New-Object IO.Compression.ZipArchive($fs, [IO.Compression.ZipArchiveMode]::Create)
    foreach ($it in $items) {
        $e = $zip.CreateEntry($it.entry.Replace('\', '/'), [IO.Compression.CompressionLevel]::Optimal)
        $es = $e.Open(); $in = [IO.File]::OpenRead($it.src); $in.CopyTo($es); $in.Close(); $es.Close()
    }
    $zip.Dispose(); $fs.Close()
}

Write-Host "Packing application..."
$skipDirs = @('data', '__pycache__', 'tests', 'installer', '.git', 'venv', '.pytest_cache')
$items = @()
Get-ChildItem $Root -Recurse -File -Force | ForEach-Object {
    $rel = $_.FullName.Substring($Root.Length).TrimStart('\', '/')
    $parts = $rel.Split('\', '/')
    $skip = $false
    foreach ($p in $parts[0..($parts.Count - 2)]) { if ($skipDirs -contains $p) { $skip = $true } }
    if ($_.Extension -in '.pyc', '.zip', '.exe', '.db', '.sqlite', '.log') { $skip = $true }
    if (-not $skip) { $items += @{ src = $_.FullName; entry = $rel } }
}
New-Zip (Join-Path $Stage "app.zip") $items
Write-Host ("  " + $items.Count + " files")

$offDir = Join-Path $Here "offline"
$hasOff = Test-Path (Join-Path $offDir "python-installer.exe")
if ($hasOff) {
    Write-Host "Packing offline bundle (python + packages)..."
    $o = @()
    Get-ChildItem $offDir -Recurse -File | ForEach-Object { $o += @{ src = $_.FullName; entry = $_.FullName.Substring($offDir.Length).TrimStart('\', '/') } }
    New-Zip (Join-Path $Stage "offline.zip") $o
} else { Write-Host "No offline bundle found - the setup will download Python and packages from the internet." }

foreach ($f in 'setup.cmd', 'install.ps1', 'uninstall.ps1') { Copy-Item (Join-Path $Here $f) $Stage }

$files = @('setup.cmd', 'install.ps1', 'uninstall.ps1', 'app.zip'); if ($hasOff) { $files += 'offline.zip' }
$sed = @()
$sed += '[Version]', 'Class=IEXPRESS', 'SEDVersion=3', '[Options]', 'PackagePurpose=InstallApp', 'ShowInstallProgressWindow=0', 'HideExtractAnimation=1', 'UseLongFileName=1', 'InsideCompressed=0', 'CAB_FixedSize=0', 'CAB_ResvCodeSigning=0', 'RebootMode=N', 'InstallPrompt=', 'DisplayLicense=', 'FinishMessage=', 'TargetName=%TargetName%', 'FriendlyName=%FriendlyName%', 'AppLaunched=%AppLaunched%', 'PostInstallCmd=<None>', 'AdminQuietInstCmd=', 'UserQuietInstCmd=', 'SourceFiles=SourceFiles'
$sed += '[Strings]', "TargetName=$Out", 'FriendlyName=CDR Manager Setup', 'AppLaunched=cmd /c setup.cmd'
for ($i = 0; $i -lt $files.Count; $i++) { $sed += ('FILE' + $i + '="' + $files[$i] + '"') }
$sed += '[SourceFiles]', ("SourceFiles0=" + $Stage + "\"), '[SourceFiles0]'
for ($i = 0; $i -lt $files.Count; $i++) { $sed += ('%FILE' + $i + '%=') }
$sedPath = Join-Path $Here "_setup.sed"
Set-Content -Path $sedPath -Value $sed -Encoding ASCII

Write-Host "Building the exe with IExpress..."
$p = Start-Process -FilePath "iexpress.exe" -ArgumentList "/N /Q `"$sedPath`"" -Wait -PassThru
Remove-Item $sedPath -Force -ErrorAction SilentlyContinue
if (Test-Path $Out) {
    Remove-Item $Stage -Recurse -Force
    Write-Host ""
    Write-Host ("DONE: " + $Out + "  (" + [math]::Round((Get-Item $Out).Length / 1MB, 1) + " MB)") -ForegroundColor Green
} else { Write-Host "IExpress did not produce the exe (exit code $($p.ExitCode))." -ForegroundColor Red }
Read-Host "Press Enter to close"
