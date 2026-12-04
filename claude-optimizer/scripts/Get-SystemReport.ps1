<#
.SYNOPSIS
  Read-only analysis of hardware, tools and Claude Code configuration. Changes nothing.
.EXAMPLE
  .\Get-SystemReport.ps1            # print report and save JSON copy
  .\Get-SystemReport.ps1 -PassThru  # also return the object (used by the installer)
#>
[CmdletBinding()]
param([switch]$PassThru, [switch]$Quiet)
. (Join-Path $PSScriptRoot 'lib\Common.ps1')

function Get-GpuInfo {
    $gpus = @()
    # nvidia-smi gives exact VRAM; Win32_VideoController.AdapterRAM caps at 4 GB.
    $smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
    if ($smi) {
        try {
            & $smi.Source --query-gpu=name,memory.total --format=csv,noheader,nounits 2>$null | ForEach-Object {
                $parts = $_ -split ','
                $gpus += [pscustomobject]@{ Name = $parts[0].Trim(); VramGB = [math]::Round([double]$parts[1].Trim() / 1024, 1); Vendor = 'NVIDIA'; Source = 'nvidia-smi' }
            }
        } catch { }
    }
    if ($gpus.Count -eq 0) {
        # Registry qwMemorySize is 64-bit and accurate for AMD/Intel/NVIDIA without nvidia-smi.
        $regBase = 'HKLM:\SYSTEM\ControlSet001\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
        Get-ChildItem $regBase -ErrorAction SilentlyContinue | Where-Object { $_.PSChildName -match '^\d{4}$' } | ForEach-Object {
            $p = Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue
            if ($p -and $p.PSObject.Properties['DriverDesc']) {
                $bytes = 0
                if ($p.PSObject.Properties['HardwareInformation.qwMemorySize']) { $bytes = [double]$p.'HardwareInformation.qwMemorySize' }
                $vendor = 'Other'
                if ($p.DriverDesc -match 'NVIDIA') { $vendor = 'NVIDIA' } elseif ($p.DriverDesc -match 'AMD|Radeon') { $vendor = 'AMD' } elseif ($p.DriverDesc -match 'Intel') { $vendor = 'Intel' }
                $gpus += [pscustomobject]@{ Name = $p.DriverDesc; VramGB = [math]::Round($bytes / 1GB, 1); Vendor = $vendor; Source = 'registry' }
            }
        }
    }
    if ($gpus.Count -eq 0) {
        Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | ForEach-Object {
            $gpus += [pscustomobject]@{ Name = $_.Name; VramGB = [math]::Round([double]$_.AdapterRAM / 1GB, 1); Vendor = 'Unknown'; Source = 'WMI (max 4 GB shown)' }
        }
    }
    return $gpus
}

function Get-ClaudeConfigSummary {
    $settingsPath = Join-Path $script:ClaudeHome 'settings.json'
    $claudeMd     = Join-Path $script:ClaudeHome 'CLAUDE.md'
    $skillsDir    = Join-Path $script:ClaudeHome 'skills'
    $agentsDir    = Join-Path $script:ClaudeHome 'agents'
    $projectsDir  = Join-Path $script:ClaudeHome 'projects'
    $globalJson   = Join-Path $env:USERPROFILE '.claude.json'

    $settings = $null; $settingsError = $null
    try { $settings = Read-JsonFile $settingsPath } catch { $settingsError = $_.Exception.Message }

    $mcpCount = 0
    try {
        $g = Read-JsonFile $globalJson
        if ($g -and $g.PSObject.Properties['mcpServers']) { $mcpCount = @($g.mcpServers.PSObject.Properties).Count }
    } catch { }

    $mdChars = 0
    if (Test-Path $claudeMd) { $mdChars = ([IO.File]::ReadAllText($claudeMd)).Length }

    $transcriptMB = 0
    if (Test-Path $projectsDir) {
        $sum = (Get-ChildItem $projectsDir -Recurse -File -Filter *.jsonl -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
        if ($sum) { $transcriptMB = [math]::Round($sum / 1MB, 1) }
    }

    [pscustomobject]@{
        ConfigDir          = $script:ClaudeHome
        SettingsExists     = (Test-Path $settingsPath)
        SettingsError      = $settingsError
        SettingsKeys       = if ($settings) { @($settings.PSObject.Properties.Name) } else { @() }
        DefaultModel       = if ($settings -and $settings.PSObject.Properties['model']) { $settings.model } else { '(Claude Code default)' }
        ClaudeMdChars      = $mdChars
        ClaudeMdTokensEst  = [math]::Round($mdChars / 4)
        Skills             = if (Test-Path $skillsDir) { @(Get-ChildItem $skillsDir -Directory | ForEach-Object Name) } else { @() }
        Agents             = if (Test-Path $agentsDir) { @(Get-ChildItem $agentsDir -Filter *.md | ForEach-Object BaseName) } else { @() }
        UserMcpServers     = $mcpCount
        TranscriptsMB      = $transcriptMB
        Env_ANTHROPIC_API_KEY    = Mask-Secret $env:ANTHROPIC_API_KEY
        Env_ANTHROPIC_AUTH_TOKEN = Mask-Secret $env:ANTHROPIC_AUTH_TOKEN
        Env_ANTHROPIC_BASE_URL   = if ($env:ANTHROPIC_BASE_URL) { $env:ANTHROPIC_BASE_URL } else { 'not set' }
    }
}

$os   = Get-CimInstance Win32_OperatingSystem
$cpu  = Get-CimInstance Win32_Processor | Select-Object -First 1
$ramGB = [math]::Round($os.TotalVisibleMemorySize / 1MB, 1)
$freeRamGB = [math]::Round($os.FreePhysicalMemory / 1MB, 1)
$disks = Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | ForEach-Object {
    [pscustomobject]@{ Drive = $_.DeviceID; SizeGB = [math]::Round($_.Size / 1GB); FreeGB = [math]::Round($_.FreeSpace / 1GB, 1) }
}
$gpus = @(Get-GpuInfo)

$tools = [ordered]@{
    claude     = Get-ToolVersion 'claude'
    node       = Get-ToolVersion 'node'
    npm        = Get-ToolVersion 'npm'
    git        = Get-ToolVersion 'git'
    python     = Get-ToolVersion 'python'
    pwsh       = Get-ToolVersion 'pwsh' @('-NoProfile', '-Command', '$PSVersionTable.PSVersion.ToString()')
    winget     = Get-ToolVersion 'winget'
    ollama     = Get-ToolVersion 'ollama'
    rtk        = Get-ToolVersion 'rtk'
    ccr        = Get-ToolVersion 'ccr' @('--help')
}
# The Microsoft Store "python" alias is a stub that opens the Store; flag it.
if ($tools.python -and $tools.python.Path -match 'WindowsApps') { $tools.python.Version = "$($tools.python.Version) (Store alias - may not be a real install)" }

# Best GPU for local models (discrete with most VRAM).
$bestGpu = $gpus | Where-Object { $_.Vendor -in @('NVIDIA', 'AMD') } | Sort-Object VramGB -Descending | Select-Object -First 1

$report = [pscustomobject]@{
    GeneratedAt   = (Get-Date).ToString('s')
    Windows       = "$($os.Caption) $($os.Version) (build $($os.BuildNumber)), $($os.OSArchitecture)"
    PowerShell    = $PSVersionTable.PSVersion.ToString()
    IsAdmin       = (Test-IsAdmin)
    Cpu           = "$($cpu.Name.Trim()) - $($cpu.NumberOfCores) cores / $($cpu.NumberOfLogicalProcessors) threads"
    RamGB         = $ramGB
    FreeRamGB     = $freeRamGB
    Gpus          = $gpus
    BestGpu       = $bestGpu
    Disks         = @($disks)
    Tools         = $tools
    Claude        = Get-ClaudeConfigSummary
    OllamaApi     = (Test-OllamaRunning)
}

if (-not $Quiet) {
    Write-Step 'System'
    Write-Info "Windows    : $($report.Windows)"
    Write-Info "PowerShell : $($report.PowerShell)  (running as admin: $($report.IsAdmin))"
    Write-Info "CPU        : $($report.Cpu)"
    Write-Info "RAM        : $ramGB GB total, $freeRamGB GB free"
    foreach ($g in $gpus) { Write-Info "GPU        : $($g.Name) - $($g.VramGB) GB VRAM [$($g.Source)]" }
    foreach ($d in $disks) { Write-Info "Disk $($d.Drive)    : $($d.FreeGB) GB free of $($d.SizeGB) GB" }

    Write-Step 'Tools'
    foreach ($k in $tools.Keys) {
        if ($tools[$k]) { Write-Ok ("{0,-8} {1}" -f $k, $tools[$k].Version) } else { Write-Warn2 ("{0,-8} not found" -f $k) }
    }
    if ($report.OllamaApi) { Write-Ok "Ollama API answering, version $($report.OllamaApi)" }

    Write-Step 'Claude Code configuration'
    $c = $report.Claude
    Write-Info "Config dir      : $($c.ConfigDir)"
    Write-Info "settings.json   : $(if ($c.SettingsExists) { 'present, keys: ' + ($c.SettingsKeys -join ', ') } else { 'none' })"
    if ($c.SettingsError) { Write-Err2 "settings.json does not parse: $($c.SettingsError)" }
    Write-Info "Default model   : $($c.DefaultModel)"
    Write-Info "Global CLAUDE.md: ~$($c.ClaudeMdTokensEst) tokens (sent with every request)"
    Write-Info "Skills          : $(if ($c.Skills.Count) { $c.Skills -join ', ' } else { 'none' })"
    Write-Info "Agents          : $(if ($c.Agents.Count) { $c.Agents -join ', ' } else { 'none' })"
    Write-Info "User MCP servers: $($c.UserMcpServers)  (each server's tool list costs context every turn)"
    Write-Info "Transcripts     : $($c.TranscriptsMB) MB"
    Write-Info "ANTHROPIC_API_KEY: $($c.Env_ANTHROPIC_API_KEY) | ANTHROPIC_AUTH_TOKEN: $($c.Env_ANTHROPIC_AUTH_TOKEN) | ANTHROPIC_BASE_URL: $($c.Env_ANTHROPIC_BASE_URL)"
    if ($env:ANTHROPIC_API_KEY) { Write-Warn2 'ANTHROPIC_API_KEY is set globally: Claude Code may bill the API key instead of your subscription.' }
    if ($c.ClaudeMdTokensEst -gt 1500) { Write-Warn2 'Global CLAUDE.md is large; trim it - it is paid for on every turn.' }
    if ($c.UserMcpServers -gt 3) { Write-Warn2 'Many MCP servers: disable the ones you rarely use (/mcp) to save context.' }
}

$reportDir = Join-Path $script:OptHome 'reports'
New-Item -ItemType Directory -Path $reportDir -Force | Out-Null
$out = Join-Path $reportDir ("system-{0}.json" -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
Write-JsonFile $out $report
if (-not $Quiet) { Write-Info "`nSaved: $out" }
if ($PassThru) { return $report }
