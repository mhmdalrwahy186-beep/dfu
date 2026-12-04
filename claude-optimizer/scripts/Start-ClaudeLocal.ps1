# Starts Claude Code against a FREE local Ollama model (no Anthropic usage, works offline).
# Usage:  ccl                         (configured local model)
#         ccl -Model qwen3:14b        (any installed Ollama model)
#         ccl -OllamaLaunch           (use Ollama's own `ollama launch claude` integration instead)
#         ccl -p "explain utils.ts"   (other arguments go straight to claude)
# Every model alias (haiku/sonnet/opus) and all subagents map to the local model, so nothing reaches the cloud.
param([string]$Model, [switch]$OllamaLaunch)
. (Join-Path $PSScriptRoot 'lib\Common.ps1')

if (-not $Model) { $Model = Get-StateValue 'localModel' }
if (-not $Model) { Write-Err2 'No local model configured. Run: Install-LocalModel.ps1'; exit 1 }
if (-not (Get-Command claude -ErrorAction SilentlyContinue)) { Write-Err2 'claude not found on PATH.'; exit 1 }

if (-not (Start-OllamaIfNeeded)) { Write-Err2 'Ollama server not reachable at http://localhost:11434. Start the Ollama app.'; exit 1 }
$ver = Test-OllamaRunning
if (-not (Test-OllamaVersionOk $ver)) { Write-Err2 "Ollama $ver is too old for Claude Code (needs 0.14.0+). Run: ccupdate"; exit 1 }

$installed = Get-InstalledOllamaModels
if (-not ($installed | Where-Object { $_ -eq $Model -or $_ -eq "$Model`:latest" })) {
    Write-Warn2 "$Model is not installed."
    if (Confirm-Action "Pull $Model now?") { & ollama pull $Model | Out-Host } else { exit 1 }
}

if ($OllamaLaunch) { & ollama launch claude --model $Model @args; exit $LASTEXITCODE }

$names = 'ANTHROPIC_BASE_URL', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_API_KEY', 'ANTHROPIC_MODEL',
         'ANTHROPIC_DEFAULT_HAIKU_MODEL', 'ANTHROPIC_DEFAULT_SONNET_MODEL', 'ANTHROPIC_DEFAULT_OPUS_MODEL',
         'CLAUDE_CODE_SUBAGENT_MODEL', 'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC'
$saved = @{}
foreach ($n in $names) { $saved[$n] = [Environment]::GetEnvironmentVariable($n, 'Process') }
try {
    $env:ANTHROPIC_BASE_URL   = $script:OllamaUrl
    $env:ANTHROPIC_AUTH_TOKEN = 'ollama'   # required by Claude Code, ignored by Ollama
    Remove-Item Env:ANTHROPIC_API_KEY -ErrorAction SilentlyContinue
    Remove-Item Env:ANTHROPIC_MODEL -ErrorAction SilentlyContinue
    $env:ANTHROPIC_DEFAULT_HAIKU_MODEL  = $Model
    $env:ANTHROPIC_DEFAULT_SONNET_MODEL = $Model
    $env:ANTHROPIC_DEFAULT_OPUS_MODEL   = $Model
    $env:CLAUDE_CODE_SUBAGENT_MODEL     = $Model
    $env:CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC = '1'

    Write-Ok "Local mode: $Model via Ollama $ver (free; quality below Claude - use for simple tasks)"
    & claude --model $Model @args
} finally {
    foreach ($n in $saved.Keys) { [Environment]::SetEnvironmentVariable($n, $saved[$n], 'Process') }
}
