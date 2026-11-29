# Starts the Aegis server, dashboard and MT5 bridge in three windows, then opens the dashboard.
#Requires -Version 5.1
$ErrorActionPreference = 'Stop'
$Root     = Split-Path -Parent $PSScriptRoot
$Backend  = Join-Path $Root 'backend'
$Frontend = Join-Path $Root 'frontend'
$Bridge   = Join-Path $Root 'mt5-bridge'
$VenvPy   = Join-Path $Backend '.venv\Scripts\python.exe'

function Fail($m) { Write-Host "ERROR: $m" -ForegroundColor Red; Read-Host 'Press Enter to close'; exit 1 }
function Wait-Url([string]$Url, [int]$Seconds) {
    for ($i = 0; $i -lt $Seconds; $i++) {
        try { Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 2 | Out-Null; return $true } catch { Start-Sleep -Seconds 1 }
    }
    return $false
}

if (-not (Test-Path $VenvPy)) { Fail 'Not installed yet - run install.bat first.' }
if (-not (Test-Path (Join-Path $Bridge 'aegis_bridge.ini'))) { Fail 'Bridge settings missing - run install.bat first.' }

Write-Host 'Starting the Aegis server...' -ForegroundColor Cyan
Start-Process -FilePath $VenvPy -WorkingDirectory $Backend `
    -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000')
if (-not (Wait-Url 'http://127.0.0.1:8000/api/health' 90)) { Fail 'The server did not start. Check the server window for errors.' }

Write-Host 'Starting the dashboard...' -ForegroundColor Cyan
Start-Process -FilePath 'cmd.exe' -WorkingDirectory $Frontend `
    -ArgumentList @('/k', 'set BACKEND_URL=http://127.0.0.1:8000&& npx next start -p 3000 -H 127.0.0.1')

Write-Host 'Starting the MT5 bridge (MT5 must be open, DEMO account, Algo Trading ON)...' -ForegroundColor Cyan
Start-Process -FilePath $VenvPy -WorkingDirectory $Bridge -ArgumentList @('aegis_mt5_bridge.py')

if (Wait-Url 'http://127.0.0.1:3000/login' 90) {
    Start-Process 'http://127.0.0.1:3000/signals'
    Write-Host "`nAegis is running: http://127.0.0.1:3000  (keep the three windows open)" -ForegroundColor Green
} else {
    Write-Host 'The dashboard is still starting; open http://127.0.0.1:3000 in a minute.' -ForegroundColor Yellow
}
Write-Host 'To stop: close the server, dashboard and bridge windows.'
Start-Sleep -Seconds 8
