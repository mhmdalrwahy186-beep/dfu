# Shared helpers for Claude Optimizer. Compatible with Windows PowerShell 5.1 and PowerShell 7+.
# Windows PowerShell 5.1 bug: arrays serialize as {"value":[..],"Count":n} unless this type data is removed.
if ($PSVersionTable.PSVersion.Major -lt 6) { Remove-TypeData System.Array -ErrorAction SilentlyContinue }

$script:OptHome    = Join-Path $env:USERPROFILE '.claude-optimizer'
$script:ClaudeHome = if ($env:CLAUDE_CONFIG_DIR) { $env:CLAUDE_CONFIG_DIR } else { Join-Path $env:USERPROFILE '.claude' }
$script:StateFile  = Join-Path $script:OptHome 'state.json'
$script:OllamaUrl  = 'http://localhost:11434'
$script:MarkerStart = '<!-- claude-optimizer:start -->'
$script:MarkerEnd   = '<!-- claude-optimizer:end -->'

function Write-Step([string]$Text) { Write-Host "`n==> $Text" -ForegroundColor Cyan }
function Write-Ok([string]$Text)   { Write-Host "  [ok]   $Text" -ForegroundColor Green }
function Write-Warn2([string]$Text){ Write-Host "  [warn] $Text" -ForegroundColor Yellow }
function Write-Err2([string]$Text) { Write-Host "  [fail] $Text" -ForegroundColor Red }
function Write-Info([string]$Text) { Write-Host "         $Text" }

# Asks the user before any change. -Yes on the calling script skips the prompt.
function Confirm-Action([string]$Question, [switch]$AssumeYes) {
    if ($AssumeYes) { return $true }
    $answer = Read-Host "  ?  $Question [y/N]"
    return ($answer -match '^(y|yes)$')
}

function Test-IsAdmin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    return (New-Object Security.Principal.WindowsPrincipal $id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Get-ToolVersion([string]$Name, [string[]]$VersionArgs = @('--version')) {
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $cmd) { return $null }
    try {
        $out = & $cmd.Source @VersionArgs 2>&1 | Select-Object -First 1
        return [pscustomobject]@{ Path = $cmd.Source; Version = ("$out").Trim() }
    } catch {
        return [pscustomobject]@{ Path = $cmd.Source; Version = 'unknown' }
    }
}

# UTF-8 without BOM: Claude Code's JSON parser rejects a BOM.
function Write-Utf8NoBom([string]$Path, [string]$Content) {
    $dir = Split-Path -Parent $Path
    if ($dir -and -not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
    [IO.File]::WriteAllText($Path, $Content, (New-Object Text.UTF8Encoding $false))
}

function Read-JsonFile([string]$Path) {
    if (-not (Test-Path $Path)) { return $null }
    $raw = [IO.File]::ReadAllText($Path)
    if (-not $raw.Trim()) { return $null }
    return ($raw | ConvertFrom-Json)
}

function Write-JsonFile([string]$Path, $Object) {
    Write-Utf8NoBom $Path (($Object | ConvertTo-Json -Depth 32) + "`n")
}

# Deep-merges $Overlay into $Base (PSCustomObjects). Arrays are unioned, scalars from $Overlay win.
function Merge-Json($Base, $Overlay) {
    if ($null -eq $Base) { return $Overlay }
    foreach ($p in $Overlay.PSObject.Properties) {
        $existing = $Base.PSObject.Properties[$p.Name]
        if ($null -eq $existing) {
            $Base | Add-Member -NotePropertyName $p.Name -NotePropertyValue $p.Value
        } elseif ($p.Value -is [System.Management.Automation.PSCustomObject] -and $existing.Value -is [System.Management.Automation.PSCustomObject]) {
            $existing.Value = Merge-Json $existing.Value $p.Value
        } elseif ($p.Value -is [array] -and $existing.Value -is [array]) {
            $existing.Value = @(@($existing.Value) + @($p.Value) | Select-Object -Unique)
        } else {
            $existing.Value = $p.Value
        }
    }
    return $Base
}

function Get-State {
    $s = Read-JsonFile $script:StateFile
    if ($null -eq $s) { $s = [pscustomobject]@{} }
    return $s
}

function Set-StateValue([string]$Key, $Value) {
    $s = Get-State
    if ($s.PSObject.Properties[$Key]) { $s.$Key = $Value } else { $s | Add-Member -NotePropertyName $Key -NotePropertyValue $Value }
    Write-JsonFile $script:StateFile $s
}

function Get-StateValue([string]$Key, $Default = $null) {
    $s = Get-State
    if ($s.PSObject.Properties[$Key]) { return $s.$Key }
    return $Default
}

function Test-OllamaRunning {
    try {
        $v = Invoke-RestMethod -Uri "$script:OllamaUrl/api/version" -TimeoutSec 3
        return $v.version
    } catch { return $null }
}

# Ollama >= 0.14.0 speaks the Anthropic Messages API that Claude Code needs.
function Test-OllamaVersionOk([string]$Version) {
    if (-not $Version) { return $false }
    $clean = ($Version -replace '[^0-9\.].*$', '')
    try { return ([version]$clean -ge [version]'0.14.0') } catch { return $false }
}

function Get-InstalledOllamaModels {
    try {
        $r = Invoke-RestMethod -Uri "$script:OllamaUrl/api/tags" -TimeoutSec 5
        return @($r.models | ForEach-Object { $_.name })
    } catch { return @() }
}

# Starts `ollama serve` in the background if no server answers. Returns $true when the API is up.
function Start-OllamaIfNeeded([int]$ContextLength = 0) {
    if (Test-OllamaRunning) { return $true }
    $exe = Get-Command ollama -ErrorAction SilentlyContinue
    if (-not $exe) { Write-Err2 'Ollama is not installed. Run Install-ClaudeOptimizer.ps1 first.'; return $false }
    if ($ContextLength -gt 0) { $env:OLLAMA_CONTEXT_LENGTH = "$ContextLength" }
    Start-Process -FilePath $exe.Source -ArgumentList 'serve' -WindowStyle Hidden | Out-Null
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Milliseconds 500
        if (Test-OllamaRunning) { return $true }
    }
    return $false
}

function Mask-Secret([string]$Value) {
    if (-not $Value) { return 'not set' }
    return 'set (hidden)'
}
