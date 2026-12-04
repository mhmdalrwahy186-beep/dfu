# Shows or changes the default model/effort, and the local model.
# Usage:  ccm                       show current settings
#         ccm sonnet | opus | haiku | opusplan | default | <full model id>
#         ccm -Effort low|medium|high|xhigh
#         ccm -Local qwen3-coder:30b   (switch the local model used by ccl; pulled if missing)
# Inside a running session the same is done with /model and /effort.
param([string]$Model, [string]$Effort, [string]$Local)
. (Join-Path $PSScriptRoot 'lib\Common.ps1')

$settingsPath = Join-Path $script:ClaudeHome 'settings.json'
$settings = Read-JsonFile $settingsPath
if ($null -eq $settings) { $settings = [pscustomobject]@{} }

function Set-Prop($obj, [string]$name, $value) {
    if ($obj.PSObject.Properties[$name]) { $obj.$name = $value } else { $obj | Add-Member -NotePropertyName $name -NotePropertyValue $value }
}

$changed = $false
if ($Model) {
    if ($Model -eq 'default') { $settings.PSObject.Properties.Remove('model') } else { Set-Prop $settings 'model' $Model }
    $changed = $true
}
if ($Effort) {
    if ($Effort -notin @('low', 'medium', 'high', 'xhigh')) { Write-Err2 'Effort must be low, medium, high or xhigh.'; exit 1 }
    Set-Prop $settings 'effortLevel' $Effort
    $changed = $true
}
if ($changed) {
    if (Test-Path $settingsPath) { Copy-Item $settingsPath "$settingsPath.ccm.bak" -Force }
    Write-JsonFile $settingsPath $settings
    Write-Ok 'Saved. Applies to new sessions (or use /model and /effort inside a session).'
}

if ($Local) {
    $ctx = [int](Get-StateValue 'contextLength' 32768)
    & (Join-Path $PSScriptRoot 'Install-LocalModel.ps1') -Model $Local -ContextLength $ctx | Out-Null
}

Write-Step 'Current'
$m = if ($settings.PSObject.Properties['model']) { $settings.model } else { '(Claude Code default)' }
$e = if ($settings.PSObject.Properties['effortLevel']) { $settings.effortLevel } else { '(default)' }
Write-Info "Official model : $m   effort: $e     -> launch with: cco"
Write-Info "Local model    : $(Get-StateValue 'localModel' '(none)')     -> launch with: ccl"
Write-Info ''
Write-Info 'Guide: haiku = lookups, renames, boilerplate | sonnet = everyday development'
Write-Info '       opus  = hard design/debugging only    | opusplan = Opus plans, Sonnet executes'
Write-Info '       local = free, offline, simple tasks (quality below Claude)'
