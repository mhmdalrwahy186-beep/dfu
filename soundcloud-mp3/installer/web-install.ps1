<#
  One-line web installer. In PowerShell run:
    irm https://raw.githubusercontent.com/mhmdalrwahy186-beep/dfu/claude/soundcloud-mp3-downloader-b4ov1l/soundcloud-mp3/installer/web-install.ps1 | iex
  Downloads the source files to a temporary folder and runs the normal installer.
#>
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch {}
$branch = 'claude/soundcloud-mp3-downloader-b4ov1l'
$zipUrl = "https://github.com/mhmdalrwahy186-beep/dfu/archive/refs/heads/$branch.zip"
$tmp = Join-Path $env:TEMP ('scmp3-setup-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
Write-Host 'Downloading SoundCloud MP3 source files...'
Invoke-WebRequest -Uri $zipUrl -OutFile (Join-Path $tmp 'src.zip') -UseBasicParsing
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::ExtractToDirectory((Join-Path $tmp 'src.zip'), (Join-Path $tmp 'src'))
$installer = Get-ChildItem -Path (Join-Path $tmp 'src') -Recurse -Filter 'install.ps1' |
    Where-Object { $_.DirectoryName -like '*soundcloud-mp3*installer' } | Select-Object -First 1
if (-not $installer) { throw 'Installer not found in the downloaded files.' }
& powershell -NoProfile -ExecutionPolicy Bypass -File $installer.FullName
