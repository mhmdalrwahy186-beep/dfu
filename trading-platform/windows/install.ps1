# VX Trading one-click installer for Windows (platform + MT5 bridge on this computer).
# Run via install.bat (double-click). Safe to run again: existing settings are kept.
#Requires -Version 5.1
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$Root     = Split-Path -Parent $PSScriptRoot
$Backend  = Join-Path $Root 'backend'
$Frontend = Join-Path $Root 'frontend'
$Bridge   = Join-Path $Root 'mt5-bridge'
$VenvPy   = Join-Path $Backend '.venv\Scripts\python.exe'
$Utf8     = New-Object System.Text.UTF8Encoding $false   # write files WITHOUT BOM

function Step($m) { Write-Host "`n==> $m" -ForegroundColor Cyan }
function Ok($m)   { Write-Host "    OK: $m" -ForegroundColor Green }
function Warn($m) { Write-Host "    WARNING: $m" -ForegroundColor Yellow }
function Fail($m) { Write-Host "`n    ERROR: $m" -ForegroundColor Red; Read-Host 'Press Enter to close'; exit 1 }
function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}
function Run([string]$Exe, [string[]]$ArgList, [string]$What) {
    & $Exe @ArgList
    if ($LASTEXITCODE -ne 0) { Fail "$What failed (exit code $LASTEXITCODE). Send this window's text to Claude." }
}
function Has-Winget { return [bool](Get-Command winget -ErrorAction SilentlyContinue) }
function Write-NoBom([string]$Path, [string]$Text) { [System.IO.File]::WriteAllText($Path, $Text, $Utf8) }

Write-Host '=========================================================' -ForegroundColor Cyan
Write-Host '  VX Trading installer - multi-agent trading + MT5 (DEMO only)' -ForegroundColor Cyan
Write-Host '=========================================================' -ForegroundColor Cyan
if (-not (Test-Path (Join-Path $Backend 'requirements.txt'))) { Fail "Run this from the trading-platform\windows folder (backend not found at $Backend)." }

# Windows limits file paths to 260 characters unless Long Paths is enabled, and OneDrive
# locks/syncs the thousands of package files. Both break the install, so check first.
$longPaths = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name LongPathsEnabled -ErrorAction SilentlyContinue).LongPathsEnabled -eq 1
if ($Root -match 'OneDrive') {
    Fail ("The project is inside OneDrive ($Root).`n    OneDrive syncs and locks package files, which breaks the install.`n" +
          "    Fix: extract the ZIP again directly into C:\ and rename the folder to 'aegis',`n" +
          "    so this file is at C:\aegis\trading-platform\windows\install.bat - then run it from there.")
}
if (-not $longPaths -and $Root.Length -gt 80) {
    Fail ("The folder path is too long for Windows ($($Root.Length) characters): $Root`n" +
          "    Fix: move the project to a short path, e.g. C:\aegis\trading-platform, and run install.bat from there.")
}

# ---------------------------------------------------------------- 1. Python 3.12
Step 'Checking Python 3.12'
$PyCmd = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3.12 -c "import sys" 2>$null
    if ($LASTEXITCODE -eq 0) { $PyCmd = 'py' }
}
if (-not $PyCmd) {
    if (-not (Has-Winget)) { Fail 'Python 3.12 is missing and winget is not available. Install Python 3.12 from python.org (tick "Add to PATH"), then run install.bat again.' }
    Write-Host '    Installing Python 3.12 (a Windows prompt may ask for permission)...'
    winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements | Out-Host
    Refresh-Path
    & py -3.12 -c "import sys" 2>$null
    if ($LASTEXITCODE -ne 0) { Fail 'Python installed but not found yet. Close this window and run install.bat again.' }
    $PyCmd = 'py'
}
Ok (& py -3.12 --version)

# ---------------------------------------------------------------- 2. Node.js
Step 'Checking Node.js (for the dashboard)'
$nodeOk = $false
if (Get-Command node -ErrorAction SilentlyContinue) {
    $major = [int]((& node --version).TrimStart('v').Split('.')[0])
    $nodeOk = $major -ge 20
}
if (-not $nodeOk) {
    if (-not (Has-Winget)) { Fail 'Node.js 20+ is missing and winget is not available. Install Node.js LTS from nodejs.org, then run install.bat again.' }
    Write-Host '    Installing Node.js LTS...'
    winget install -e --id OpenJS.NodeJS.LTS --silent --accept-package-agreements --accept-source-agreements | Out-Host
    Refresh-Path
    if (-not (Get-Command node -ErrorAction SilentlyContinue)) { Fail 'Node.js installed but not found yet. Close this window and run install.bat again.' }
}
Ok ("Node " + (& node --version))

# ---------------------------------------------------------------- 3. Python packages
Step 'Installing server and bridge packages (a few minutes the first time)'
if (-not (Test-Path $VenvPy)) { Run 'py' @('-3.12', '-m', 'venv', (Join-Path $Backend '.venv')) 'Creating the Python environment' }
Run $VenvPy @('-m', 'pip', 'install', '--disable-pip-version-check', '-q', '--upgrade', 'pip') 'Upgrading pip'
Run $VenvPy @('-m', 'pip', 'install', '--disable-pip-version-check', '-q', '-r', (Join-Path $Backend 'requirements.txt')) 'Installing server packages'
Run $VenvPy @('-m', 'pip', 'install', '--disable-pip-version-check', '-q', '-r', (Join-Path $Bridge 'requirements.txt')) 'Installing the MetaTrader5 package'
Ok 'packages installed'

# ---------------------------------------------------------------- 4. Check MetaTrader 5
Step 'Checking MetaTrader 5 (it must be open and logged in to your DEMO account)'
$info = $null
for ($i = 0; $i -lt 3 -and -not ($info -and $info.ok); $i++) {
    $json = & $VenvPy (Join-Path $PSScriptRoot 'detect_mt5.py')
    $info = $json | ConvertFrom-Json
    if (-not $info.ok) {
        Warn $info.error
        Read-Host '    Open MetaTrader 5, log in to your DEMO account, then press Enter to retry'
    }
}
if (-not $info.ok) { Fail 'Could not read MetaTrader 5. Make sure it is installed, open and logged in.' }
Ok ("Account: {0} | {1} | balance {2} {3}" -f $info.account_mode, $info.server, $info.balance, $info.currency)
if ($info.account_mode -ne 'DEMO') { Warn 'This is NOT a demo account. Aegis will stream data but REFUSE every order. Log in to a DEMO account to trade.' }
if ($info.currency -ne 'USD') { Warn "Account currency is $($info.currency). XAUUSD profits are in USD; Aegis refuses orders on non-USD accounts." }
if ($info.balance -lt 10000) { Warn 'Balance below ~10,000: with the 0.5% risk rule even 0.01 lot of gold is usually too large, so orders will be refused.' }
if (-not $info.algo_trading) { Warn 'Algo Trading is OFF in MT5. Click the "Algo Trading" button in MT5 before starting.' }

$gold = @($info.gold_symbols)
if ($gold.Count -eq 0) { Fail 'No gold symbol (XAU/GOLD) found at your broker. Show it in MT5 Market Watch and run install.bat again.' }
$brokerGold = $gold[0]
Write-Host "    Gold symbols at your broker: $($gold -join ', ')"
$answer = Read-Host "    Use '$brokerGold' for gold? Press Enter to accept or type another name"
if ($answer.Trim()) { $brokerGold = $answer.Trim() }
Ok "gold symbol: $brokerGold"

# ---------------------------------------------------------------- 5. Server settings (.env)
Step 'Writing server settings'
$envFile = Join-Path $Backend '.env'
if (Test-Path $envFile) {
    Ok 'backend\.env already exists - kept as is'
} else {
    $bytes = New-Object byte[] 48
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $secret = [Convert]::ToBase64String($bytes)
    $fernet = (& $VenvPy -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())").Trim()
    $envText = @"
# Generated by install.ps1 - local installation on this computer
ENVIRONMENT=development
DATABASE_URL=sqlite:///./aegis.db
SECRET_KEY=$secret
CREDENTIALS_ENCRYPTION_KEY=$fernet
CORS_ORIGINS=http://127.0.0.1:3000,http://localhost:3000
COOKIE_SECURE=false
MARKET_DATA_PROVIDER=mt5
WATCHLIST=XAUUSD
TRADING_MODE=paper
LIVE_TRADING_ENABLED=false
APPROVAL_TTL_SECONDS=600
SCAN_INTERVAL_SECONDS=300
"@
    Write-NoBom $envFile $envText
    Ok 'backend\.env created (secrets generated on this computer)'
}

# ---------------------------------------------------------------- 6. Admin account, execution mode, bridge token
Push-Location $Backend
try {
    Step 'Creating your administrator login for the dashboard'
    do {
        $email = Read-Host '    Email'
        $sec = Read-Host '    Password (12+ characters, letters and digits)' -AsSecureString
        $env:AEGIS_ADMIN_PW = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
        & $VenvPy -m app.cli create-admin $email --password-env AEGIS_ADMIN_PW
        $adminOk = ($LASTEXITCODE -eq 0)
        Remove-Item Env:AEGIS_ADMIN_PW -ErrorAction SilentlyContinue
    } until ($adminOk)

    Step 'Setting execution: MetaTrader 5 DEMO, MANUAL mode (change it later on the Signals page)'
    Run $VenvPy @('-m', 'app.cli', 'set-execution', '--venue', 'mt5', '--mode', 'manual') 'Setting execution mode'

    Step 'Connecting the bridge (creating a new bridge token)'
    $token = (& $VenvPy -m app.cli bridge-token | Select-Object -Last 1).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $token.StartsWith('aegis_')) { Fail 'Could not create the bridge token.' }
} finally { Pop-Location }

$iniText = @"
[bridge]
AEGIS_URL = http://127.0.0.1:8000
AEGIS_BRIDGE_TOKEN = $token
SYMBOLS = XAUUSD=$brokerGold
MT5_PATH =
UTC_OFFSET_HOURS =
SNAPSHOT_SECONDS = 5
CANDLE_SECONDS = 60
POLL_SECONDS = 2
HISTORY_BARS = 5000
"@
Write-NoBom (Join-Path $Bridge 'aegis_bridge.ini') $iniText
Ok 'mt5-bridge\aegis_bridge.ini written'

# ---------------------------------------------------------------- 7. Dashboard build
Step 'Building the dashboard (a few minutes the first time)'
Push-Location $Frontend
try {
    $env:NEXT_TELEMETRY_DISABLED = '1'
    $env:BACKEND_URL = 'http://127.0.0.1:8000'
    Remove-Item Env:NEXT_PUBLIC_WS_URL -ErrorAction SilentlyContinue   # resolved in the browser (works from a phone too)
    Run 'npm.cmd' @('ci', '--no-audit', '--no-fund', '--loglevel=error') 'Installing dashboard packages'
    Run 'npm.cmd' @('run', 'build') 'Building the dashboard'
} finally { Pop-Location }
Ok 'dashboard built'

Write-Host "`n=========================================================" -ForegroundColor Green
Write-Host '  Installation complete.' -ForegroundColor Green
Write-Host '  Next: keep MT5 open (DEMO, Algo Trading ON) and double-click start.bat' -ForegroundColor Green
Write-Host '  To use it from your phone on the same Wi-Fi: start-phone.bat' -ForegroundColor Green
Write-Host '=========================================================' -ForegroundColor Green
Read-Host 'Press Enter to close'
