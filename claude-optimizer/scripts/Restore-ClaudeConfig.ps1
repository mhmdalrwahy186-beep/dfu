<#
.SYNOPSIS
  Restores Claude Code configuration from a backup (default: the original one taken before the first install).
  Current files are kept as *.before-restore so nothing is lost. Projects are never touched.
.EXAMPLE
  .\Restore-ClaudeConfig.ps1                 # restore original state
  .\Restore-ClaudeConfig.ps1 -Latest         # restore most recent backup
  .\Restore-ClaudeConfig.ps1 -List
#>
param([string]$BackupPath, [switch]$Latest, [switch]$List, [switch]$Yes, [switch]$RemoveLaunchers)
. (Join-Path $PSScriptRoot 'lib\Common.ps1')

$root = Join-Path $script:OptHome 'backups'
$all = @()
if (Test-Path $root) { $all = @(Get-ChildItem $root -Directory | Sort-Object Name) }
if ($List) { $all | ForEach-Object { Write-Info $_.FullName }; return }
if ($all.Count -eq 0 -and -not $BackupPath) { Write-Err2 "No backups in $root"; return }

if (-not $BackupPath) {
    if ($Latest) { $BackupPath = $all[-1].FullName } else { $BackupPath = Get-StateValue 'originalBackup' $all[0].FullName }
}
$manifest = Read-JsonFile (Join-Path $BackupPath 'manifest.json')
if (-not $manifest) { Write-Err2 "Not a valid backup: $BackupPath"; return }
$files = Join-Path $BackupPath 'files'

Write-Step "Restore from $BackupPath (taken $($manifest.createdAt))"
if (-not (Confirm-Action 'Restore Claude Code settings, CLAUDE.md, optimizer agents/skills and user PATH from this backup?' -AssumeYes:$Yes)) { return }

$home2 = $manifest.claudeHome
function Restore-File([string]$Name, [bool]$Existed) {
    $cur = Join-Path $home2 $Name
    if (Test-Path $cur) { Copy-Item $cur "$cur.before-restore" -Force }
    if ($Existed) {
        Copy-Item (Join-Path $files $Name) $cur -Force
        Write-Ok "$Name restored"
    } elseif (Test-Path $cur) {
        Remove-Item $cur -Force
        Write-Ok "$Name removed (did not exist before; copy kept as $Name.before-restore)"
    }
}
Restore-File 'settings.json' ([bool]$manifest.settingsExisted)

# CLAUDE.md: if it did not exist, only strip the optimizer block so later user edits survive.
$md = Join-Path $home2 'CLAUDE.md'
if ($manifest.claudeMdExisted) {
    Restore-File 'CLAUDE.md' $true
} elseif (Test-Path $md) {
    $text = [IO.File]::ReadAllText($md)
    $pattern = '(?s)\r?\n?' + [regex]::Escape($script:MarkerStart) + '.*?' + [regex]::Escape($script:MarkerEnd) + '\r?\n?'
    $text = [regex]::Replace($text, $pattern, '')
    Copy-Item $md "$md.before-restore" -Force
    if ($text.Trim()) { Write-Utf8NoBom $md $text; Write-Ok 'Optimizer block removed from CLAUDE.md' }
    else { Remove-Item $md -Force; Write-Ok 'CLAUDE.md removed (it only contained the optimizer block)' }
}

# Agents and skills: touch only the ones the optimizer installs.
$pkg = Split-Path -Parent $PSScriptRoot
foreach ($a in (Get-ChildItem (Join-Path $pkg 'agents') -Filter *.md)) {
    $target = Join-Path $home2 "agents\$($a.Name)"
    if ($manifest.agentsExisting -contains $a.Name) { Copy-Item (Join-Path $files "agents\$($a.Name)") $target -Force }
    elseif (Test-Path $target) { Remove-Item $target -Force }
}
foreach ($s in (Get-ChildItem (Join-Path $pkg 'skills') -Directory)) {
    $target = Join-Path $home2 "skills\$($s.Name)"
    if ($manifest.skillsExisting -contains $s.Name) {
        if (Test-Path $target) { Remove-Item $target -Recurse -Force }
        Copy-Item (Join-Path $files "skills\$($s.Name)") $target -Recurse
    } elseif (Test-Path $target) { Remove-Item $target -Recurse -Force }
}
Write-Ok 'Optimizer agents and skills reverted'

$curPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if ($curPath -ne $manifest.userPath) {
    [Environment]::SetEnvironmentVariable('Path', $manifest.userPath, 'User')
    Write-Ok 'User PATH restored (open a new terminal)'
}

if ($RemoveLaunchers) {
    $bin = Join-Path $script:OptHome 'bin'
    if (Test-Path $bin) { Remove-Item $bin -Recurse -Force; Write-Ok 'Launchers removed' }
}

Write-Step 'Tools are not uninstalled automatically. If you want them gone:'
Write-Info 'winget uninstall --id Ollama.Ollama -e'
Write-Info 'winget uninstall --id rtk-ai.rtk -e'
Write-Info 'npm uninstall -g @musistudio/claude-code-router'
