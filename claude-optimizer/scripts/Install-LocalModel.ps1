<#
.SYNOPSIS
  Picks the best free Ollama coding model for this PC, pulls it, and creates a "-cc" variant with a
  context window large enough for Claude Code (no global environment variable changes needed).
.EXAMPLE
  .\Install-LocalModel.ps1                    # auto-select by hardware
  .\Install-LocalModel.ps1 -Model qwen3:14b   # force a model
#>
param([string]$Model, [int]$ContextLength = 0, [switch]$Yes, $Report)
. (Join-Path $PSScriptRoot 'lib\Common.ps1')

if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) { Write-Err2 'Ollama not installed.'; return $null }
if (-not (Start-OllamaIfNeeded)) { Write-Err2 'Ollama server did not start.'; return $null }

if (-not $Report) { $Report = & (Join-Path $PSScriptRoot 'Get-SystemReport.ps1') -PassThru -Quiet }
$catalog = Read-JsonFile (Join-Path (Split-Path -Parent $PSScriptRoot) 'config\models.json')

# Effective memory: discrete GPU VRAM if >= 6 GB, else RAM minus 8 GB for Windows + Claude Code (CPU inference).
$vram = 0
if ($Report.BestGpu) { $vram = [double]$Report.BestGpu.VramGB }
if ($vram -ge 6) { $eff = $vram; $mode = "GPU ($($Report.BestGpu.Name), $vram GB VRAM)" }
else { $eff = [math]::Max(0, [double]$Report.RamGB - 8); $mode = "CPU ($($Report.RamGB) GB RAM, no suitable GPU)" }

$tier = $catalog.tiers | Where-Object { $_.minGB -le $eff } | Sort-Object minGB -Descending | Select-Object -First 1
Write-Step "Local model selection"
Write-Info "Hardware mode : $mode"
Write-Info "Effective mem : $eff GB -> tier '$($tier.name)': $($tier.note)"

$candidates = if ($Model) { @($Model) } else { @($tier.candidates) }
if ($ContextLength -le 0) { $ContextLength = [int]$tier.contextLength }

$freeGB = ($Report.Disks | Where-Object { $_.Drive -eq $env:SystemDrive } | Select-Object -First 1).FreeGB
if ($env:OLLAMA_MODELS) { Write-Info "Models folder : $env:OLLAMA_MODELS" } else { Write-Info "Models folder : $env:USERPROFILE\.ollama\models ($freeGB GB free on $env:SystemDrive)" }
if (-not $env:OLLAMA_MODELS -and $freeGB -lt 30) { Write-Warn2 'Less than 30 GB free; large models may not fit.' }

$installed = Get-InstalledOllamaModels
$chosen = $null
foreach ($c in $candidates) {
    $present = $installed | Where-Object { $_ -eq $c -or $_ -eq "$c`:latest" }
    if ($present) { Write-Ok "$c already installed"; $chosen = $c; break }
    if (-not (Confirm-Action "Download '$c' (several GB, free, from ollama.com)?" -AssumeYes:$Yes)) { continue }
    & ollama pull $c | Out-Host
    if ($LASTEXITCODE -eq 0) { $chosen = $c; break }
    Write-Warn2 "Could not pull $c; trying next candidate."
}
if (-not $chosen) { Write-Err2 'No model installed.'; return $null }

# Derived model with a fixed context window: Claude Code's system prompt + tools alone need ~20k tokens.
$derived = ($chosen -replace '[:/]', '-') + '-cc'
$modelfile = Join-Path $script:OptHome "Modelfile.$derived"
Write-Utf8NoBom $modelfile "FROM $chosen`nPARAMETER num_ctx $ContextLength`n"
& ollama create $derived -f $modelfile | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Warn2 "Could not create $derived; using $chosen with Ollama's default context."; $derived = $chosen }
else { Write-Ok "Created $derived (context $ContextLength tokens)" }

Set-StateValue 'localBaseModel' $chosen
Set-StateValue 'localModel' $derived
Set-StateValue 'contextLength' $ContextLength
Set-StateValue 'tier' $tier.name
return $derived
