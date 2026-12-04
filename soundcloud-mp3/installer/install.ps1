<#
  SoundCloud MP3 - one-time setup.

  Builds "SoundCloud MP3.exe" on this PC and puts a "SoundCloud MP3" shortcut
  on the desktop. Safe to run again (updates the app).

  Steps: check Windows -> find or install Python -> create a private build
  environment -> download FFmpeg (checksum verified) -> build the EXE with
  PyInstaller -> install it -> self-test -> desktop + Start menu shortcuts.

  Options (all optional):
    -Quiet            no pop-up at the end (used by automated tests)
    -NoLaunch         do not open the app at the end
    -FreshPython      ignore any installed Python and install a private one
    -InstallDir PATH  where the EXE goes (default: %LOCALAPPDATA%\Programs\SoundCloud MP3)
#>
param(
    [switch]$Quiet,
    [switch]$NoLaunch,
    [switch]$FreshPython,
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\SoundCloud MP3')
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch {}

$AppName    = 'SoundCloud MP3'
$SourceRoot = Split-Path -Parent $PSScriptRoot          # ...\soundcloud-mp3
$AppSrc     = Join-Path $SourceRoot 'app'
$BuildRoot  = Join-Path $env:LOCALAPPDATA 'SoundCloudMP3-build'
$LogFile    = Join-Path $BuildRoot 'install-log.txt'
$PyVersionForDownload = '3.12.10'

New-Item -ItemType Directory -Force -Path $BuildRoot | Out-Null
try { Start-Transcript -Path $LogFile -Force | Out-Null } catch {}

function Step($text)  { Write-Host ''; Write-Host "==> $text" -ForegroundColor Cyan }
function Info($text)  { Write-Host "    $text" }
function Good($text)  { Write-Host "    $text" -ForegroundColor Green }

function Show-Message($text, $title, $icon) {
    if ($Quiet) { return }
    try {
        Add-Type -AssemblyName System.Windows.Forms
        [void][System.Windows.Forms.MessageBox]::Show($text, $title, 'OK', $icon)
    } catch {}
}

function Get-File($url, $outFile) {
    for ($i = 1; $i -le 4; $i++) {
        try {
            Invoke-WebRequest -Uri $url -OutFile $outFile -UseBasicParsing -TimeoutSec 600
            if ((Get-Item $outFile).Length -gt 0) { return }
        } catch {
            if ($i -eq 4) { throw "Download failed: $url`n$($_.Exception.Message)" }
            Info "Download failed, retrying ($i/3)..."
            Start-Sleep -Seconds (3 * $i)
        }
    }
}

function Invoke-Checked($exe, [string[]]$arguments, $what) {
    # Windows PowerShell 5.1 turns a tool's stderr output into errors; log it as plain text instead.
    $saved = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $exe @arguments 2>&1 | ForEach-Object { "    $_" } | Out-Host
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $saved }
    if ($code -ne 0) { throw "$what failed (exit code $code). See $LogFile" }
}

trap {
    Write-Host ''
    Write-Host "SETUP FAILED: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Details are in $LogFile" -ForegroundColor Red
    try { Stop-Transcript | Out-Null } catch {}
    Show-Message ("Setup could not finish:`n`n" + $_.Exception.Message + "`n`nDetails: $LogFile") 'SoundCloud MP3 Setup' 'Error'
    exit 1
}

# ---------------------------------------------------------------------------
Step 'Checking Windows'
$os = [Environment]::OSVersion.Version
if ($os.Major -lt 10) { throw 'SoundCloud MP3 needs Windows 10 or Windows 11.' }
if (-not [Environment]::Is64BitOperatingSystem) { throw 'SoundCloud MP3 needs 64-bit Windows.' }
$winName = if ($os.Build -ge 22000) { 'Windows 11' } else { 'Windows 10' }
Good "$winName (build $($os.Build)), 64-bit"
if (-not (Test-Path (Join-Path $AppSrc 'soundcloud_mp3.py'))) {
    throw "App source files not found in $AppSrc. Keep the installer inside the soundcloud-mp3 folder."
}
$freeGB = [math]::Round((Get-PSDrive -Name ($env:LOCALAPPDATA.Substring(0,1))).Free / 1GB, 1)
Info "Free disk space: $freeGB GB"
if ($freeGB -lt 1.5) { throw 'At least 1.5 GB of free disk space is needed to build the app.' }

# ---------------------------------------------------------------------------
Step 'Finding Python (only used to build the app)'

function Test-Python($exe, [string[]]$prefix) {
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $exe @prefix -c "import sys, tkinter, venv, ssl; print('%d.%d|%s' % (sys.version_info[0], sys.version_info[1], sys.executable))" 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $out) { return $null }
        $parts = ($out | Select-Object -Last 1).Trim().Split('|')
        $ver = [version]$parts[0]
        if ($ver -lt [version]'3.10' -or $ver -gt [version]'3.14') { return $null }
        if ($parts[1] -like '*\WindowsApps\*') { return $null }
        return [pscustomobject]@{ Version = $ver; Exe = $parts[1] }
    } catch { return $null }
}

function Find-Python {
    $found = @()
    foreach ($v in '3.13', '3.12', '3.11', '3.10', '3.14') {
        if (Get-Command py -ErrorAction SilentlyContinue) {
            $p = Test-Python 'py' @("-$v"); if ($p) { $found += $p }
        }
    }
    foreach ($cmd in 'python', 'python3') {
        $c = Get-Command $cmd -ErrorAction SilentlyContinue
        if ($c) { $p = Test-Python $c.Source @(); if ($p) { $found += $p } }
    }
    $private = Join-Path $BuildRoot 'Python\python.exe'
    if (Test-Path $private) { $p = Test-Python $private @(); if ($p) { $found += $p } }
    $dirs = @("$env:LOCALAPPDATA\Programs\Python", "$env:ProgramFiles", "${env:ProgramFiles(x86)}")
    foreach ($d in $dirs) {
        if ($d -and (Test-Path $d)) {
            Get-ChildItem -Path $d -Filter 'Python3*' -Directory -ErrorAction SilentlyContinue | ForEach-Object {
                $exe = Join-Path $_.FullName 'python.exe'
                if (Test-Path $exe) { $p = Test-Python $exe @(); if ($p) { $found += $p } }
            }
        }
    }
    # Prefer 3.12/3.13 (best tested), then anything else that works
    $ranked = $found | Sort-Object @{Expression = { if ($_.Version -eq [version]'3.12' -or $_.Version -eq [version]'3.13') { 0 } else { 1 } }}, @{Expression = { $_.Version }; Descending = $true}
    return $ranked | Select-Object -First 1
}

function Get-PythonDownload {
    # Newest final Python 3.13 release on python.org; 3.12.10 if that cannot be determined.
    try {
        $html = (Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/' -UseBasicParsing -TimeoutSec 60).Content
        $versions = [regex]::Matches($html, 'href="(3\.13\.\d+)/"') | ForEach-Object { [version]$_.Groups[1].Value } |
            Sort-Object -Descending -Unique
        foreach ($v in ($versions | Select-Object -First 4)) {
            $url = "https://www.python.org/ftp/python/$v/python-$v-amd64.exe"
            try {
                Invoke-WebRequest -Uri $url -Method Head -UseBasicParsing -TimeoutSec 30 | Out-Null
                return [pscustomobject]@{ Version = "$v"; Url = $url }
            } catch {}
        }
    } catch {}
    return [pscustomobject]@{ Version = $PyVersionForDownload;
        Url = "https://www.python.org/ftp/python/$PyVersionForDownload/python-$PyVersionForDownload-amd64.exe" }
}

function Install-PrivatePython {
    $target = Join-Path $BuildRoot 'Python'
    $exe = Join-Path $target 'python.exe'
    if (Test-Path $exe) { $p = Test-Python $exe @(); if ($p) { return $p } }
    $dl = Get-PythonDownload
    $installer = Join-Path $BuildRoot "python-$($dl.Version)-amd64.exe"
    Info "Downloading Python $($dl.Version) from python.org ..."
    Get-File $dl.Url $installer
    $sig = Get-AuthenticodeSignature $installer
    if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Python Software Foundation') {
        throw 'The downloaded Python installer is not signed by the Python Software Foundation. Aborting.'
    }
    Info 'Installing Python for this user only (no admin rights needed) ...'
    $setupArgs = @('/quiet', 'InstallAllUsers=0', "TargetDir=`"$target`"", 'PrependPath=0', 'Include_launcher=0',
              'Include_test=0', 'Include_doc=0', 'Include_tcltk=1', 'Include_pip=1', 'Shortcuts=0',
              'AssociateFiles=0', 'CompileAll=0')
    $proc = Start-Process -FilePath $installer -ArgumentList $setupArgs -Wait -PassThru
    if ($proc.ExitCode -ne 0) { throw "Python installer failed (exit code $($proc.ExitCode))." }
    Remove-Item $installer -Force -ErrorAction SilentlyContinue
    $p = Test-Python $exe @()
    if (-not $p) { throw 'Python was installed but could not be started.' }
    return $p
}

$python = $null
if (-not $FreshPython) { $python = Find-Python }
if ($python) {
    Good "Using Python $($python.Version): $($python.Exe)"
} else {
    Info 'No suitable Python found - installing a private copy for building.'
    $python = Install-PrivatePython
    Good "Installed Python $($python.Version): $($python.Exe)"
}

# ---------------------------------------------------------------------------
Step 'Preparing the build environment'
$venv = Join-Path $BuildRoot 'venv'
$vpy  = Join-Path $venv 'Scripts\python.exe'
if (Test-Path $vpy) {
    $ok = Test-Python $vpy @()
    if (-not $ok -or $ok.Version -ne $python.Version) { Remove-Item -Recurse -Force $venv }
}
if (-not (Test-Path $vpy)) {
    Invoke-Checked $python.Exe @('-m', 'venv', $venv) 'Creating the Python environment'
}
Invoke-Checked $vpy @('-m', 'pip', 'install', '--disable-pip-version-check', '--upgrade', 'pip', '-q') 'Updating pip'
Info 'Installing yt-dlp, PyInstaller and Pillow ...'
Invoke-Checked $vpy @('-m', 'pip', 'install', '--disable-pip-version-check', '--upgrade', '-q', '-r', (Join-Path $AppSrc 'requirements.txt')) 'Installing Python packages'
$ytv = (& $vpy -c "import yt_dlp; print(yt_dlp.version.__version__)" | Select-Object -Last 1)
Good "yt-dlp $ytv ready"

# ---------------------------------------------------------------------------
Step 'Getting FFmpeg'
$ffDir = Join-Path $BuildRoot 'ffmpeg'

function Test-FFmpeg($dir) {
    $ff = Join-Path $dir 'ffmpeg.exe'; $fp = Join-Path $dir 'ffprobe.exe'
    if (-not ((Test-Path $ff) -and (Test-Path $fp))) { return $false }
    $ErrorActionPreference = 'Continue'
    try {
        $enc = & $ff -hide_banner -encoders 2>$null | Out-String
        & $fp -version *> $null
        return ($LASTEXITCODE -eq 0 -and $enc -match 'libmp3lame')
    } catch { return $false }
}

function Get-FFmpeg {
    $sources = @(
        @{ Name = 'yt-dlp FFmpeg build (LGPL)';
           Zip  = 'https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-lgpl-shared.zip';
           Sums = 'https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/checksums.sha256' },
        @{ Name = 'BtbN FFmpeg build (LGPL)';
           Zip  = 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-lgpl-shared.zip';
           Sums = 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/checksums.sha256' },
        @{ Name = 'yt-dlp FFmpeg build (GPL)';
           Zip  = 'https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl-shared.zip';
           Sums = 'https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/checksums.sha256' },
        @{ Name = 'gyan.dev FFmpeg essentials build';
           Zip  = 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip';
           Sums = 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip.sha256' }
    )
    $tmp = Join-Path $BuildRoot 'ffmpeg-download'
    foreach ($s in $sources) {
        try {
            Info "Downloading $($s.Name) ..."
            if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
            New-Item -ItemType Directory -Force -Path $tmp | Out-Null
            $zip = Join-Path $tmp 'ffmpeg.zip'; $sums = Join-Path $tmp 'sums.txt'
            Get-File $s.Sums $sums
            Get-File $s.Zip $zip
            $zipName = [IO.Path]::GetFileName(([uri]$s.Zip).AbsolutePath)
            $expected = $null
            foreach ($line in Get-Content $sums) {
                $parts = $line.Trim() -split '\s+'
                if ($parts.Count -eq 1 -and $parts[0] -match '^[0-9a-fA-F]{64}$') { $expected = $parts[0] }
                elseif ($parts.Count -ge 2 -and $parts[-1].TrimStart('*') -eq $zipName) { $expected = $parts[0] }
            }
            if (-not $expected) { throw 'Checksum not listed' }
            $actual = (Get-FileHash -Algorithm SHA256 $zip).Hash
            if ($actual -ne $expected.ToUpper()) { throw 'Checksum mismatch - download corrupted' }
            Good 'Checksum verified'
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            $ex = Join-Path $tmp 'x'
            [IO.Compression.ZipFile]::ExtractToDirectory($zip, $ex)
            $bin = Get-ChildItem -Path $ex -Recurse -Filter 'ffmpeg.exe' | Select-Object -First 1
            if (-not $bin) { throw 'ffmpeg.exe not in archive' }
            if (Test-Path $ffDir) { Remove-Item -Recurse -Force $ffDir }
            New-Item -ItemType Directory -Force -Path $ffDir | Out-Null
            Get-ChildItem -Path $bin.DirectoryName -File | Where-Object { $_.Name -ne 'ffplay.exe' -and ($_.Extension -in '.exe', '.dll') } |
                Copy-Item -Destination $ffDir
            Remove-Item -Recurse -Force $tmp
            if (Test-FFmpeg $ffDir) { return }
            throw 'FFmpeg does not run or has no MP3 encoder'
        } catch {
            Info "  $($s.Name) failed: $($_.Exception.Message)"
        }
    }
    throw 'Could not download FFmpeg. Check your internet connection and run the installer again.'
}

if (Test-FFmpeg $ffDir) { Good 'FFmpeg already downloaded' } else { Get-FFmpeg; Good 'FFmpeg ready (MP3 encoder: libmp3lame)' }

# ---------------------------------------------------------------------------
Step 'Building SoundCloud MP3.exe'
$work = Join-Path $BuildRoot 'work'
$dist = Join-Path $BuildRoot 'dist'
$src  = Join-Path $BuildRoot 'src'
foreach ($d in $work, $dist, $src) { if (Test-Path $d) { Remove-Item -Recurse -Force $d } }
New-Item -ItemType Directory -Force -Path $src, $work | Out-Null
Copy-Item -Path (Join-Path $AppSrc '*') -Destination $src -Recurse
Invoke-Checked $vpy @((Join-Path $src 'make_icon.py'), $src) 'Creating the icon'
# FFmpeg goes into the EXE as one compressed zip; the app unpacks it once on first use.
$packFF = "import hashlib, os, sys, zipfile`n" +
    "src, out = sys.argv[1], sys.argv[2]`n" +
    "h = hashlib.sha256()`n" +
    "with zipfile.ZipFile(os.path.join(out, 'ffmpeg.zip'), 'w', zipfile.ZIP_LZMA) as z:`n" +
    "    for n in sorted(os.listdir(src)):`n" +
    "        p = os.path.join(src, n); z.write(p, n); h.update(n.encode()); h.update(open(p, 'rb').read())`n" +
    "open(os.path.join(out, 'ffmpeg.id'), 'w').write(h.hexdigest()[:16])`n"
Set-Content -Path (Join-Path $work 'pack_ffmpeg.py') -Value $packFF -Encoding ASCII
Invoke-Checked $vpy @((Join-Path $work 'pack_ffmpeg.py'), $ffDir, $src) 'Packing FFmpeg'
$ffSize = (Get-ChildItem $ffDir | Measure-Object -Sum Length).Sum / 1MB
$zipSize = (Get-Item (Join-Path $src 'ffmpeg.zip')).Length / 1MB
Info ("FFmpeg: {0:N0} MB, packed to {1:N0} MB" -f $ffSize, $zipSize)

$pyiArgs = @('-m', 'PyInstaller', '--noconfirm', '--clean', '--log-level', 'WARN',
    '--onefile', '--windowed', '--name', $AppName,
    '--icon', (Join-Path $src 'icon.ico'),
    '--version-file', (Join-Path $src 'version_info.txt'),
    '--add-data', ((Join-Path $src 'icon.ico') + ';.'),
    '--add-data', ((Join-Path $src 'icon.png') + ';.'),
    '--add-data', ((Join-Path $src 'ffmpeg.zip') + ';.'),
    '--add-data', ((Join-Path $src 'ffmpeg.id') + ';.'),
    '--exclude-module', 'PIL', '--exclude-module', 'numpy',
    '--distpath', $dist, '--workpath', $work, '--specpath', $work,
    (Join-Path $src 'soundcloud_mp3.py'))
Invoke-Checked $vpy $pyiArgs 'Building the EXE with PyInstaller'
$builtExe = Join-Path $dist "$AppName.exe"
if (-not (Test-Path $builtExe)) { throw 'PyInstaller finished but the EXE is missing.' }
Good ("Built {0} ({1:N0} MB)" -f $builtExe, ((Get-Item $builtExe).Length / 1MB))

# ---------------------------------------------------------------------------
Step 'Installing'
Get-Process -Name $AppName -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 500
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
$exe = Join-Path $InstallDir "$AppName.exe"
Copy-Item -Path $builtExe -Destination $exe -Force
Copy-Item -Path (Join-Path $PSScriptRoot 'uninstall.ps1') -Destination (Join-Path $InstallDir 'uninstall.ps1') -Force
Good "Installed to $exe"

# ---------------------------------------------------------------------------
Step 'Testing the app'
$report = Join-Path $BuildRoot 'selftest.json'
if (Test-Path $report) { Remove-Item $report -Force }
$sw = [Diagnostics.Stopwatch]::StartNew()
$proc = Start-Process -FilePath $exe -ArgumentList @('--selftest', "`"$report`"") -Wait -PassThru
$sw.Stop()
if (-not (Test-Path $report)) { throw "Self-test did not run (exit code $($proc.ExitCode))." }
$result = Get-Content -Raw -Encoding UTF8 $report | ConvertFrom-Json
if (-not $result.ok) { throw "Self-test failed: $($result.error)" }
Good ("Self-test passed in {0:N1} s: yt-dlp {1}, Tk {2}, FFmpeg with MP3 encoder" -f $sw.Elapsed.TotalSeconds, $result.checks.yt_dlp, $result.checks.tk)
Info "  $($result.checks.ffmpeg)"

# ---------------------------------------------------------------------------
Step 'Creating shortcuts'
$shell = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath('Desktop')
$programs = [Environment]::GetFolderPath('Programs')
foreach ($dir in $desktop, $programs) {
    $lnkPath = Join-Path $dir "$AppName.lnk"
    $lnk = $shell.CreateShortcut($lnkPath)
    $lnk.TargetPath = $exe
    $lnk.WorkingDirectory = $InstallDir
    $lnk.IconLocation = "$exe,0"
    $lnk.Description = 'Download SoundCloud tracks and playlists as MP3'
    $lnk.Save()
    Good "Shortcut: $lnkPath"
}

Step 'Done'
Good "SoundCloud MP3 is installed. Double-click 'SoundCloud MP3' on your desktop to use it."
Info "Setup log: $LogFile"
try { Stop-Transcript | Out-Null } catch {}

Show-Message "SoundCloud MP3 is ready!`n`nDouble-click the 'SoundCloud MP3' icon on your desktop to start." 'SoundCloud MP3 Setup' 'Information'
if (-not $NoLaunch -and -not $Quiet) { Start-Process -FilePath $exe }
exit 0
