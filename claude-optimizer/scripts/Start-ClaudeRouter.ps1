# Starts Claude Code through Claude Code Router (CCR v3) using its "Claude Code" profile.
# Usage:  ccrouter          (launch Claude Code via CCR)
#         ccrouter -Ui      (open CCR's web UI to add the Ollama provider / edit routes)
#         ccrouter -Stop
# CCR routes to providers configured in its UI. Point it at Ollama only: routing your Claude
# subscription login through a third-party proxy is not supported, and Anthropic API keys are paid.
param([switch]$Ui, [switch]$Stop, [string]$CcrProfile = 'default-claude-code')
. (Join-Path $PSScriptRoot 'lib\Common.ps1')

if (-not (Get-Command ccr -ErrorAction SilentlyContinue)) {
    Write-Err2 'Claude Code Router is not installed. Run Install-ClaudeOptimizer.ps1 and accept the router step, or: npm install -g @musistudio/claude-code-router'
    exit 1
}
if ($Stop) { & ccr stop; exit $LASTEXITCODE }
if ($Ui)   { & ccr ui; exit $LASTEXITCODE }

if (-not (Start-OllamaIfNeeded)) { Write-Warn2 'Ollama is not running; CCR routes to it will fail.' }
if ($args.Count -gt 0) { & ccr $CcrProfile cli -- @args } else { & ccr $CcrProfile cli }
