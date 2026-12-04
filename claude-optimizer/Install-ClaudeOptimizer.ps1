<#
.SYNOPSIS
  Optimizes Claude Code on Windows for lower token use and adds a free local-AI mode.
  Every change is confirmed first; everything is backed up and reversible (ccrestore).
  Nothing here needs administrator rights - run it from a normal PowerShell window.
.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-ClaudeOptimizer.ps1
  ... -ConfigOnly            # only settings/CLAUDE.md/skills/agents/launchers, no tool installs
  ... -Model qwen3:14b       # force the local model
#>
param([switch]$Yes, [switch]$ConfigOnly, [switch]$SkipOllama, [switch]$SkipRtk, [switch]$SkipRouter, [string]$Model)
$scripts = Join-Path $PSScriptRoot 'scripts'
. (Join-Path $scripts 'lib\Common.ps1')

if ($env:OS -ne 'Windows_NT') { Write-Err2 'This installer is for Windows.'; exit 1 }
$log = New-Object System.Collections.Generic.List[string]
function Add-Log([string]$t) { $log.Add($t) | Out-Null }

Write-Host 'Claude Code Optimizer' -ForegroundColor Magenta
if (Test-IsAdmin) {
    Write-Warn2 'Running as Administrator is not needed and puts files under the admin profile.'
    if (-not (Confirm-Action 'Continue anyway?' -AssumeYes:$Yes)) { exit 1 }
}

# 1. Analysis ---------------------------------------------------------------
$report = & (Join-Path $scripts 'Get-SystemReport.ps1') -PassThru
if (-not $report.Tools.claude) {
    Write-Warn2 'Claude Code not found. Official install (no admin): irm https://claude.ai/install.ps1 | iex'
    if (-not (Confirm-Action 'Continue configuring anyway?' -AssumeYes:$Yes)) { exit 1 }
}
if ($report.Claude.SettingsError) { Write-Err2 'Fix ~/.claude/settings.json (invalid JSON) before running this.'; exit 1 }

# 2. Backup -----------------------------------------------------------------
Write-Step 'Backup'
$backup = & (Join-Path $scripts 'Backup-ClaudeConfig.ps1') -Label 'pre-install'
Add-Log "Backup: $backup"

# 3. Global configuration ---------------------------------------------------
Write-Step 'Global Claude Code configuration'
$cfg = Join-Path $PSScriptRoot 'config'
$settingsPath = Join-Path $script:ClaudeHome 'settings.json'
if (Confirm-Action "Merge token-saving settings into $settingsPath (deny rules for build/vendor/secret files, Sonnet default, medium effort, output caps)?" -AssumeYes:$Yes) {
    $current = Read-JsonFile $settingsPath
    $overlay = Read-JsonFile (Join-Path $cfg 'settings.optimized.json')
    if ($current -and $current.PSObject.Properties['model'] -and $current.model -ne $overlay.model) {
        if (-not (Confirm-Action "Your default model is '$($current.model)'. Change it to '$($overlay.model)'?" -AssumeYes:$Yes)) { $overlay.PSObject.Properties.Remove('model') }
    }
    if ($current -and $current.PSObject.Properties['effortLevel']) { $overlay.PSObject.Properties.Remove('effortLevel') }
    if ($current -and $current.PSObject.Properties['$schema']) { $overlay.PSObject.Properties.Remove('$schema') }
    Write-JsonFile $settingsPath (Merge-Json $current $overlay)
    Write-Ok 'settings.json updated'; Add-Log 'settings.json: merged token-saving settings'
}

$mdPath = Join-Path $script:ClaudeHome 'CLAUDE.md'
if (Confirm-Action "Install concise global rules into $mdPath (existing content kept)?" -AssumeYes:$Yes) {
    $block = "$($script:MarkerStart)`n" + [IO.File]::ReadAllText((Join-Path $cfg 'CLAUDE.md')).Trim() + "`n$($script:MarkerEnd)`n"
    $existing = if (Test-Path $mdPath) { [IO.File]::ReadAllText($mdPath) } else { '' }
    $pattern = '(?s)' + [regex]::Escape($script:MarkerStart) + '.*?' + [regex]::Escape($script:MarkerEnd) + '\r?\n?'
    if ($existing -match $pattern) { $new = [regex]::Replace($existing, $pattern, $block.Replace('$', '$$')) }
    elseif ($existing.Trim()) { $new = $existing.TrimEnd() + "`n`n" + $block }
    else { $new = $block }
    Write-Utf8NoBom $mdPath $new
    Write-Ok 'CLAUDE.md updated'; Add-Log 'CLAUDE.md: optimizer block installed'
    if ($existing.Length -gt 6000) { Write-Warn2 "Your existing CLAUDE.md is ~$([math]::Round($existing.Length/4)) tokens; it is sent every turn - consider trimming it." }
}

if (Confirm-Action 'Install 8 skills and 7 subagents into ~/.claude (same-named files are asked about individually)?' -AssumeYes:$Yes) {
    foreach ($s in Get-ChildItem (Join-Path $PSScriptRoot 'skills') -Directory) {
        $dest = Join-Path $script:ClaudeHome "skills\$($s.Name)"
        if ((Test-Path $dest) -and -not (Confirm-Action "Skill '$($s.Name)' exists. Overwrite?" -AssumeYes:$Yes)) { continue }
        New-Item -ItemType Directory -Path $dest -Force | Out-Null
        Copy-Item (Join-Path $s.FullName '*') $dest -Recurse -Force
    }
    $agentsDir = Join-Path $script:ClaudeHome 'agents'
    New-Item -ItemType Directory -Path $agentsDir -Force | Out-Null
    foreach ($a in Get-ChildItem (Join-Path $PSScriptRoot 'agents') -Filter *.md) {
        $dest = Join-Path $agentsDir $a.Name
        if ((Test-Path $dest) -and -not (Confirm-Action "Agent '$($a.BaseName)' exists. Overwrite?" -AssumeYes:$Yes)) { continue }
        Copy-Item $a.FullName $dest -Force
    }
    Write-Ok 'Skills and agents installed'; Add-Log 'Skills: token-saver, context-manager, lean-debug, lean-review, project-map, security-audit, lean-codegen, usage-monitor'
    Add-Log 'Agents: scout (haiku), test-runner (haiku), project-analyst (haiku), debugger (sonnet), reviewer (sonnet), security-auditor (sonnet), architect (opus)'
}

# 4. Ollama + local model ---------------------------------------------------
$hasWinget = [bool]$report.Tools.winget
function Install-WithWinget([string]$Id, [string]$Name) {
    if (-not $hasWinget) { Write-Warn2 "winget not available; install $Name manually."; return $false }
    if (-not (Confirm-Action "Install $Name with winget (per-user, free)?" -AssumeYes:$Yes)) { return $false }
    & winget install --id $Id -e --accept-source-agreements --accept-package-agreements | Out-Host
    $ok = ($LASTEXITCODE -eq 0)
    # Make the new tool visible in this session.
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
    return $ok
}

if (-not $ConfigOnly -and -not $SkipOllama) {
    Write-Step 'Free local AI (Ollama)'
    if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
        $ollamaDir = Join-Path $env:LOCALAPPDATA 'Programs\Ollama'
        if (Install-WithWinget 'Ollama.Ollama' 'Ollama') {
            if (Test-Path $ollamaDir) { $env:Path += ";$ollamaDir" }
            Add-Log 'Installed: Ollama'
        } else { Write-Info 'Manual download: https://ollama.com/download/windows' }
    }
    if (Get-Command ollama -ErrorAction SilentlyContinue) {
        if (Start-OllamaIfNeeded) {
            $ver = Test-OllamaRunning
            if (-not (Test-OllamaVersionOk $ver)) {
                Write-Warn2 "Ollama $ver is older than 0.14.0 (no Anthropic API)."
                if ($hasWinget -and (Confirm-Action 'Upgrade Ollama now?' -AssumeYes:$Yes)) { & winget upgrade --id Ollama.Ollama -e --accept-source-agreements --accept-package-agreements }
            }
            $m = & (Join-Path $scripts 'Install-LocalModel.ps1') -Model $Model -Yes:$Yes -Report $report
            if ($m) {
                Add-Log "Local model: $m (base $(Get-StateValue 'localBaseModel'), context $(Get-StateValue 'contextLength'))"
                & (Join-Path $scripts 'Test-LocalModel.ps1') -Model $m
                Add-Log "Local speed: $(Get-StateValue 'localTokensPerSec') tokens/s"
            }
        } else { Write-Err2 'Ollama installed but its server did not start; open the Ollama app and re-run.' }
    }
}

# 5. RTK --------------------------------------------------------------------
if (-not $ConfigOnly -and -not $SkipRtk) {
    Write-Step 'RTK (compresses command output before it reaches Claude)'
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Write-Warn2 'RTK hooks run through Git Bash; install Git for Windows first. Skipping RTK.' }
    else {
        if (-not (Get-Command rtk -ErrorAction SilentlyContinue)) { if (Install-WithWinget 'rtk-ai.rtk' 'RTK') { Add-Log 'Installed: RTK' } }
        if (Get-Command rtk -ErrorAction SilentlyContinue) {
            & rtk gain *> $null
            if ($LASTEXITCODE -ne 0) { Write-Warn2 "The 'rtk' on PATH is not rtk-ai/rtk (name clash with another tool). Skipping." }
            elseif (Confirm-Action "Run 'rtk init -g' (adds RTK hook/instructions to ~/.claude; already backed up)?" -AssumeYes:$Yes) {
                & rtk init -g
                $s = if (Test-Path $settingsPath) { [IO.File]::ReadAllText($settingsPath) } else { '' }
                if ($s -match 'rtk') { Write-Ok 'RTK hook registered'; Add-Log 'RTK: hook registered (rtk init -g)' }
                else {
                    Write-Warn2 'rtk init -g did not register a hook in settings.json (known Windows issue rtk-ai/rtk#671).'
                    Write-Info 'RTK still works when commands are prefixed with rtk; see claude-optimizer/README.md.'
                    Add-Log 'RTK: installed, hook not registered (Windows limitation)'
                }
            }
        }
    }
}

# 6. Claude Code Router (optional) ------------------------------------------
if (-not $ConfigOnly -and -not $SkipRouter) {
    Write-Step 'Claude Code Router (optional)'
    Write-Info 'Not required: Claude Code talks to Ollama directly (ccl). CCR adds a UI and per-route provider choice.'
    Write-Info 'CCR may edit ~/.claude/settings.json when you launch its Claude Code profile (backed up already).'
    if (-not (Get-Command ccr -ErrorAction SilentlyContinue)) {
        $nodeMajor = 0
        if ($report.Tools.node) { $nodeMajor = [int](($report.Tools.node.Version -replace '^v', '') -split '\.')[0] }
        if ($nodeMajor -lt 22) { Write-Warn2 "CCR needs Node.js 22+ (found: $(if ($nodeMajor) { $nodeMajor } else { 'none' })). Skipping." }
        elseif (Confirm-Action 'Install Claude Code Router (npm -g, free)?' -AssumeYes:$false) {
            & npm install -g '@musistudio/claude-code-router@latest'
            if ($LASTEXITCODE -eq 0) { Add-Log 'Installed: Claude Code Router (configure with: ccrouter -Ui)' }
        }
    } else { Write-Ok 'Already installed (configure with: ccrouter -Ui)' }
}

# 7. Launchers ----------------------------------------------------------------
Write-Step 'Launch commands'
$app = Join-Path $script:OptHome 'app'
$bin = Join-Path $script:OptHome 'bin'
if (Confirm-Action "Install launch commands (cco, ccl, ccm, ccu, ccask, ccupdate, ccrestore, ccrouter, ccreport, cctest) into $bin and add it to your user PATH?" -AssumeYes:$Yes) {
    if (Test-Path $app) { Remove-Item $app -Recurse -Force }
    New-Item -ItemType Directory -Path $app, $bin -Force | Out-Null
    foreach ($d in 'scripts', 'config', 'skills', 'agents') { Copy-Item (Join-Path $PSScriptRoot $d) (Join-Path $app $d) -Recurse -Force }

    $ps = (Get-Command pwsh -ErrorAction SilentlyContinue | Select-Object -First 1)
    if (-not $ps) { $ps = Get-Command powershell | Select-Object -First 1 }
    $map = [ordered]@{
        cco = 'Start-ClaudeOptimized.ps1'; ccl = 'Start-ClaudeLocal.ps1'; ccm = 'Switch-ClaudeModel.ps1'
        ccu = 'Get-ClaudeUsage.ps1'; ccask = 'Invoke-LocalAsk.ps1'; ccupdate = 'Update-ClaudeTools.ps1'
        ccrestore = 'Restore-ClaudeConfig.ps1'; ccrouter = 'Start-ClaudeRouter.ps1'; ccreport = 'Get-SystemReport.ps1'
        cctest = 'Test-LocalModel.ps1'
    }
    foreach ($k in $map.Keys) {
        $target = Join-Path $app "scripts\$($map[$k])"
        # -ExecutionPolicy Bypass applies to this one process only; the machine policy is not changed.
        $cmd = "@echo off`r`n`"$($ps.Source)`" -NoProfile -ExecutionPolicy Bypass -File `"$target`" %*`r`n"
        [IO.File]::WriteAllText((Join-Path $bin "$k.cmd"), $cmd, (New-Object Text.ASCIIEncoding))
    }
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if (-not $userPath) { $userPath = '' }
    if (($userPath -split ';') -notcontains $bin) {
        [Environment]::SetEnvironmentVariable('Path', ($userPath.TrimEnd(';') + ";$bin").TrimStart(';'), 'User')
        Write-Ok "Added $bin to user PATH (open a new terminal)"
    }
    $env:Path += ";$bin"
    Add-Log "Launchers: $bin (" + ($map.Keys -join ', ') + ')'
}

# 8. Report -------------------------------------------------------------------
$reportPath = Join-Path $script:OptHome ("reports\install-{0}.md" -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
$md = @('# Claude Optimizer install report', '', "Date: $(Get-Date -Format s)", "PC: $($report.Cpu) | $($report.RamGB) GB RAM | GPU: $(if ($report.BestGpu) { "$($report.BestGpu.Name) $($report.BestGpu.VramGB) GB" } else { 'none suitable' })", '', '## Changes') + ($log | ForEach-Object { "- $_" }) + @('', '## Commands', '- cco: Claude (subscription), optimized', '- ccl: Claude Code on the free local model', '- ccm: show/switch model and effort', '- ccu: usage summary', '- ccask: one-off question to the local model', '- ccupdate: update tools', '- ccrestore: restore original settings', '- ccrouter: Claude Code Router mode')
Write-Utf8NoBom $reportPath (($md -join "`n") + "`n")

Write-Step 'Done'
$log | ForEach-Object { Write-Ok $_ }
Write-Info "Report: $reportPath"
Write-Info 'Open a NEW terminal, then: cco (official, optimized) | ccl (free local) | ccm (switch) | ccu (usage)'
