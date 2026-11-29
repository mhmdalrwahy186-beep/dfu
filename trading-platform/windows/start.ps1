# Starts the VX Trading server, dashboard and MT5 bridge in three windows, then opens the dashboard.
#   start.bat        -> this computer only
#   start-phone.bat  -> also reachable from phones on the same (home) Wi-Fi
#Requires -Version 5.1
param([switch]$Phone)
$ErrorActionPreference = 'Stop'
$Root     = Split-Path -Parent $PSScriptRoot
$Backend  = Join-Path $Root 'backend'
$Frontend = Join-Path $Root 'frontend'
$Bridge   = Join-Path $Root 'mt5-bridge'
$VenvPy   = Join-Path $Backend '.venv\Scripts\python.exe'
$BindHost = if ($Phone) { '0.0.0.0' } else { '127.0.0.1' }

function Fail($m) { Write-Host "ERROR: $m" -ForegroundColor Red; Read-Host 'Press Enter to close'; exit 1 }
function Wait-Url([string]$Url, [int]$Seconds) {
    for ($i = 0; $i -lt $Seconds; $i++) {
        try { Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 2 | Out-Null; return $true } catch { Start-Sleep -Seconds 1 }
    }
    return $false
}

if (-not (Test-Path $VenvPy)) { Fail 'Not installed yet - run install.bat first.' }
if (-not (Test-Path (Join-Path $Bridge 'aegis_bridge.ini'))) { Fail 'Bridge settings missing - run install.bat first.' }

Write-Host 'Starting the VX Trading server...' -ForegroundColor Cyan
Start-Process -FilePath $VenvPy -WorkingDirectory $Backend `
    -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--host', $BindHost, '--port', '8000')
if (-not (Wait-Url 'http://127.0.0.1:8000/api/health' 90)) { Fail 'The server did not start. Check the server window for errors.' }

Write-Host 'Starting the dashboard...' -ForegroundColor Cyan
Start-Process -FilePath 'cmd.exe' -WorkingDirectory $Frontend `
    -ArgumentList @('/k', "set BACKEND_URL=http://127.0.0.1:8000&& npx next start -p 3000 -H $BindHost")

Write-Host 'Starting the MT5 bridge (MT5 must be open, DEMO account, Algo Trading ON)...' -ForegroundColor Cyan
Start-Process -FilePath $VenvPy -WorkingDirectory $Bridge -ArgumentList @('aegis_mt5_bridge.py')

if (Wait-Url 'http://127.0.0.1:3000/login' 90) {
    Start-Process 'http://127.0.0.1:3000/signals'
    Write-Host "`nVX Trading is running on this computer: http://127.0.0.1:3000" -ForegroundColor Green
} else {
    Write-Host 'The dashboard is still starting; open http://127.0.0.1:3000 in a minute.' -ForegroundColor Yellow
}

if ($Phone) {
    $ips = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -match '^(192\.168\.|10\.|172\.(1[6-9]|2[0-9]|3[01])\.)' } |
        Select-Object -ExpandProperty IPAddress
    Write-Host "`n=========================================================" -ForegroundColor Yellow
    Write-Host '  OPEN ON YOUR PHONE (same Wi-Fi as this computer):' -ForegroundColor Yellow
    foreach ($ip in $ips) { Write-Host "      http://$($ip):3000" -ForegroundColor White }
    Write-Host '  If Windows asks to allow Python / Node.js: allow PRIVATE networks only.' -ForegroundColor Yellow
    Write-Host '  Use this only on your own home Wi-Fi (not public or shared networks).' -ForegroundColor Yellow
    Write-Host '=========================================================' -ForegroundColor Yellow
    Read-Host 'Press Enter to close this window (VX Trading keeps running)'
} else {
    Write-Host 'To stop: close the server, dashboard and bridge windows.'
    Start-Sleep -Seconds 8
}
