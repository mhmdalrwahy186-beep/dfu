# Updates an existing VX Trading installation after you copied in new files.
# Keeps your settings (backend\.env), database (backend\aegis.db), login and bridge token.
#Requires -Version 5.1
$ErrorActionPreference = 'Stop'
$Root     = Split-Path -Parent $PSScriptRoot
$Backend  = Join-Path $Root 'backend'
$Frontend = Join-Path $Root 'frontend'
$Bridge   = Join-Path $Root 'mt5-bridge'
$VenvPy   = Join-Path $Backend '.venv\Scripts\python.exe'
function Fail($m) { Write-Host "`nERROR: $m" -ForegroundColor Red; Read-Host 'Press Enter to close'; exit 1 }
function Run([string]$Exe, [string[]]$ArgList, [string]$What) {
    & $Exe @ArgList
    if ($LASTEXITCODE -ne 0) { Fail "$What failed (exit code $LASTEXITCODE). Send this window's text to Claude." }
}
if (-not (Test-Path $VenvPy)) { Fail 'No installation found - run install.bat first.' }
Write-Host 'Close the server, dashboard and bridge windows before updating.' -ForegroundColor Yellow
Read-Host 'Press Enter when they are closed'

Write-Host "`n==> Updating packages" -ForegroundColor Cyan
Run $VenvPy @('-m', 'pip', 'install', '--disable-pip-version-check', '-q', '-r', (Join-Path $Backend 'requirements.txt')) 'Updating server packages'
Run $VenvPy @('-m', 'pip', 'install', '--disable-pip-version-check', '-q', '-r', (Join-Path $Bridge 'requirements.txt')) 'Updating bridge packages'

Write-Host "`n==> Rebuilding the dashboard" -ForegroundColor Cyan
Push-Location $Frontend
try {
    $env:NEXT_TELEMETRY_DISABLED = '1'
    $env:BACKEND_URL = 'http://127.0.0.1:8000'
    Remove-Item Env:NEXT_PUBLIC_WS_URL -ErrorAction SilentlyContinue
    Run 'npm.cmd' @('ci', '--no-audit', '--no-fund', '--loglevel=error') 'Installing dashboard packages'
    Run 'npm.cmd' @('run', 'build') 'Building the dashboard'
} finally { Pop-Location }

Write-Host "`nUpdate complete. Start again with start.bat (or start-phone.bat for your phone)." -ForegroundColor Green
Read-Host 'Press Enter to close'
