<#
.SYNOPSIS
  Backs up Claude Code user configuration (settings.json, CLAUDE.md, agents, skills) and the user PATH.
  Credentials are not copied: Claude Code keeps them in Windows Credential Manager / .credentials.json, which this never touches.
.OUTPUTS
  The backup folder path.
#>
param([string]$Label = 'manual')
. (Join-Path $PSScriptRoot 'lib\Common.ps1')

$stamp  = Get-Date -Format 'yyyyMMdd-HHmmss'
$dest   = Join-Path $script:OptHome "backups\$stamp-$Label"
$files  = Join-Path $dest 'files'
New-Item -ItemType Directory -Path $files -Force | Out-Null

$settings = Join-Path $script:ClaudeHome 'settings.json'
$claudeMd = Join-Path $script:ClaudeHome 'CLAUDE.md'
$agents   = Join-Path $script:ClaudeHome 'agents'
$skills   = Join-Path $script:ClaudeHome 'skills'

if (Test-Path $settings) { Copy-Item $settings (Join-Path $files 'settings.json') }
if (Test-Path $claudeMd) { Copy-Item $claudeMd (Join-Path $files 'CLAUDE.md') }
if (Test-Path $agents)   { Copy-Item $agents (Join-Path $files 'agents') -Recurse }
if (Test-Path $skills)   { Copy-Item $skills (Join-Path $files 'skills') -Recurse }

$manifest = [pscustomobject]@{
    createdAt      = (Get-Date).ToString('s')
    label          = $Label
    claudeHome     = $script:ClaudeHome
    settingsExisted = (Test-Path $settings)
    claudeMdExisted = (Test-Path $claudeMd)
    agentsExisting = if (Test-Path $agents) { @(Get-ChildItem $agents -Filter *.md | ForEach-Object Name) } else { @() }
    skillsExisting = if (Test-Path $skills) { @(Get-ChildItem $skills -Directory | ForEach-Object Name) } else { @() }
    userPath       = [Environment]::GetEnvironmentVariable('Path', 'User')
}
Write-JsonFile (Join-Path $dest 'manifest.json') $manifest

# The first backup ever taken is the "original" state that Restore uses by default.
if (-not (Get-StateValue 'originalBackup')) { Set-StateValue 'originalBackup' $dest }

Write-Ok "Backup saved to $dest"
return $dest
