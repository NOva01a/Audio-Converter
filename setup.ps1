# Audio Converter - setup
# Installs a private Python, PySide6 and FFmpeg into the chosen folder.
# Nothing is written outside that folder (except an optional desktop shortcut).
# Run via Setup.bat. "-Repair" only recreates the shortcuts (used after copying the folder).

param(
    [string]$InstallDir,
    [switch]$Repair
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'      # makes Invoke-WebRequest much faster
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.IO.Compression.FileSystem

$AppName   = 'Audio Converter'
$FolderName = 'AudioConverter'
$PyUrls = @(
    'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip',
    'https://www.python.org/ftp/python/3.12.9/python-3.12.9-embed-amd64.zip'
)
$GetPipUrl = 'https://bootstrap.pypa.io/get-pip.py'
$FfUrls = @(
    'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip',
    'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip'
)

function Step($msg) { Write-Host ""; Write-Host "==> $msg" -ForegroundColor Cyan }

function Get-File($urls, $out) {
    foreach ($u in $urls) {
        try {
            Write-Host "    downloading $u"
            Invoke-WebRequest -Uri $u -OutFile $out -UseBasicParsing
            return
        } catch {
            Write-Host "    failed: $($_.Exception.Message)" -ForegroundColor Yellow
        }
    }
    throw "Could not download from any of: $($urls -join ', ')"
}

function New-AppShortcut($lnkPath, $root) {
    $ws = New-Object -ComObject WScript.Shell
    $s = $ws.CreateShortcut($lnkPath)
    $s.TargetPath = Join-Path $root 'python\pythonw.exe'
    $s.Arguments = '"' + (Join-Path $root 'app\audio_converter.py') + '"'
    $s.WorkingDirectory = $root
    $s.IconLocation = (Join-Path $root 'app\icon.ico') + ',0'
    $s.Description = 'Convert audio files to MP3'
    $s.Save()
}

function Ask-YesNo($text) {
    $owner = New-Object System.Windows.Forms.Form -Property @{ TopMost = $true }
    $r = [System.Windows.Forms.MessageBox]::Show($owner, $text, $AppName, 'YesNo', 'Question')
    $owner.Dispose()
    return ($r -eq 'Yes')
}

function Make-Shortcuts($root) {
    New-AppShortcut (Join-Path $root "$AppName.lnk") $root
    Write-Host "    shortcut created in $root"
    if (Ask-YesNo 'Create a shortcut on the desktop?') {
        $desk = [Environment]::GetFolderPath('Desktop')
        New-AppShortcut (Join-Path $desk "$AppName.lnk") $root
        Write-Host "    desktop shortcut created"
    }
}

try {
    # ------------------------------------------------------------- repair mode
    if ($Repair) {
        $root = Split-Path $PSScriptRoot -Parent       # this script lives in <install>\app
        Step "Recreating shortcuts for $root"
        Make-Shortcuts $root
        Write-Host ""; Write-Host "Done." -ForegroundColor Green
        exit 0
    }

    if (-not [Environment]::Is64BitOperatingSystem) { throw 'A 64-bit version of Windows is required.' }
    $Src = $PSScriptRoot
    if (-not (Test-Path (Join-Path $Src 'app\audio_converter.py'))) {
        throw "Can't find app\audio_converter.py next to setup. Extract the whole zip first."
    }

    # ------------------------------------------------------------ pick folder
    if (-not $InstallDir) {
        $owner = New-Object System.Windows.Forms.Form -Property @{ TopMost = $true }
        $dlg = New-Object System.Windows.Forms.FolderBrowserDialog
        $dlg.Description = "Choose where to install $AppName. A '$FolderName' folder will be created inside it."
        $dlg.ShowNewFolderButton = $true
        if ($dlg.ShowDialog($owner) -ne 'OK') { $owner.Dispose(); Write-Host 'Cancelled.'; exit 1 }
        $owner.Dispose()
        $InstallDir = $dlg.SelectedPath
        if ((Split-Path $InstallDir -Leaf) -ne $FolderName) { $InstallDir = Join-Path $InstallDir $FolderName }
    }
    $InstallDir = [IO.Path]::GetFullPath($InstallDir)
    Write-Host "Installing to: $InstallDir" -ForegroundColor Green
    New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null

    $tmp = Join-Path $env:TEMP ("AudioConverterSetup_" + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Force -Path $tmp | Out-Null

    $py  = Join-Path $InstallDir 'python'
    $pyExe = Join-Path $py 'python.exe'

    # ---------------------------------------------------------------- python
    if (-not (Test-Path $pyExe)) {
        Step 'Downloading Python (embedded, private to this app)'
        $zip = Join-Path $tmp 'python.zip'
        Get-File $PyUrls $zip
        [IO.Compression.ZipFile]::ExtractToDirectory($zip, $py)
    } else {
        Step 'Python already present - skipping download'
    }

    # enable site-packages and let python find the app folder (relative paths = portable)
    $pth = Get-ChildItem $py -Filter 'python3*._pth' | Select-Object -First 1
    $stdZip = (Get-ChildItem $py -Filter 'python3*.zip' | Select-Object -First 1).Name
    Set-Content -Path $pth.FullName -Encoding ASCII -Value @($stdZip, '.', '..\app', 'import site')

    # ----------------------------------------------------------- pip + PySide6
    if (-not (Test-Path (Join-Path $py 'Scripts\pip.exe'))) {
        Step 'Installing pip'
        $gp = Join-Path $tmp 'get-pip.py'
        Get-File @($GetPipUrl) $gp
        & $pyExe $gp --no-warn-script-location
        if ($LASTEXITCODE -ne 0) { throw 'pip installation failed.' }
    }
    Step 'Installing PySide6 (user interface library)'
    $req = Join-Path $Src 'requirements.txt'
    if (-not (Test-Path $req)) { throw "Can't find requirements.txt next to setup. Extract the whole zip first." }
    & $pyExe -m pip install --upgrade --no-warn-script-location --disable-pip-version-check -r $req
    if ($LASTEXITCODE -ne 0) { throw 'PySide6 installation failed.' }

    # ---------------------------------------------------------------- ffmpeg
    $ff = Join-Path $InstallDir 'ffmpeg'
    if (-not ((Test-Path (Join-Path $ff 'ffmpeg.exe')) -and (Test-Path (Join-Path $ff 'ffprobe.exe')))) {
        Step 'Downloading FFmpeg (audio engine, ~100 MB)'
        New-Item -ItemType Directory -Force -Path $ff | Out-Null
        $fz = Join-Path $tmp 'ffmpeg.zip'
        Get-File $FfUrls $fz
        $z = [IO.Compression.ZipFile]::OpenRead($fz)
        try {
            foreach ($e in $z.Entries) {
                if ($e.Name -in @('ffmpeg.exe', 'ffprobe.exe', 'LICENSE', 'LICENSE.txt')) {
                    [IO.Compression.ZipFileExtensions]::ExtractToFile($e, (Join-Path $ff $e.Name), $true)
                }
            }
        } finally { $z.Dispose() }
        if (-not (Test-Path (Join-Path $ff 'ffmpeg.exe'))) { throw 'ffmpeg.exe not found in the download.' }
    } else {
        Step 'FFmpeg already present - skipping download'
    }

    # ------------------------------------------------------------- app files
    Step 'Copying app files'
    $appDst = Join-Path $InstallDir 'app'
    New-Item -ItemType Directory -Force -Path $appDst | Out-Null
    # the whole app folder, including the updater and build_info.json from the GitHub build
    Get-ChildItem (Join-Path $Src 'app') -File | Copy-Item -Destination $appDst -Force
    Copy-Item (Join-Path $Src 'setup.ps1') (Join-Path $appDst 'setup.ps1') -Force
    $readme = Join-Path $Src 'README.txt'
    if (Test-Path $readme) { Copy-Item $readme (Join-Path $InstallDir 'README.txt') -Force }
    $repairBat = "@echo off`r`npowershell -NoProfile -ExecutionPolicy Bypass -File `"%~dp0app\setup.ps1`" -Repair`r`npause`r`n"
    [IO.File]::WriteAllText((Join-Path $InstallDir 'Repair Shortcuts.bat'), $repairBat)

    # quick self-test
    & $pyExe -c "import PySide6.QtWidgets; print('    PySide6 OK')"
    if ($LASTEXITCODE -ne 0) { throw 'PySide6 does not load - try running Setup again.' }

    # ------------------------------------------------------------- shortcuts
    Step 'Shortcuts'
    Make-Shortcuts $InstallDir

    Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host ""
    Write-Host "Installed to $InstallDir" -ForegroundColor Green
    if (Ask-YesNo "$AppName is installed.`n`nStart it now?") {
        Start-Process -FilePath (Join-Path $py 'pythonw.exe') `
            -ArgumentList ('"' + (Join-Path $appDst 'audio_converter.py') + '"') -WorkingDirectory $InstallDir
    }
    exit 0
}
catch {
    Write-Host ""
    Write-Host "SETUP FAILED: $($_.Exception.Message)" -ForegroundColor Red
    if ($tmp) { Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue }
    exit 1
}
