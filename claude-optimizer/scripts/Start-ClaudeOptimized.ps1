# Starts Claude Code on your normal subscription/login with token-saving settings for this session only.
# Usage:  cco                      (default model from settings, Sonnet after install)
#         cco -Model opus          (hard task)      cco -Model haiku   (simple task)
#         cco -Effort low          (cheaper reasoning)
#         cco -c   /  cco -p "question"   (any other arguments go straight to claude)
# Note: no [CmdletBinding()] on purpose, so unknown arguments reach claude via $args.
param([string]$Model, [string]$Effort)
. (Join-Path $PSScriptRoot 'lib\Common.ps1')

if (-not (Get-Command claude -ErrorAction SilentlyContinue)) { Write-Err2 'claude not found on PATH. Install: irm https://claude.ai/install.ps1 | iex'; exit 1 }

$saved = @{}
foreach ($n in 'ANTHROPIC_BASE_URL', 'ANTHROPIC_AUTH_TOKEN', 'CLAUDE_AUTOCOMPACT_PCT_OVERRIDE', 'CLAUDE_CODE_EFFORT_LEVEL') { $saved[$n] = [Environment]::GetEnvironmentVariable($n, 'Process') }
try {
    # A leftover local/router endpoint would send this session away from your subscription.
    if ($env:ANTHROPIC_BASE_URL -match 'localhost|127\.0\.0\.1') {
        Write-Warn2 "Ignoring ANTHROPIC_BASE_URL=$env:ANTHROPIC_BASE_URL for this session (official mode)."
        Remove-Item Env:ANTHROPIC_BASE_URL -ErrorAction SilentlyContinue
        if ($env:ANTHROPIC_AUTH_TOKEN -eq 'ollama') { Remove-Item Env:ANTHROPIC_AUTH_TOKEN -ErrorAction SilentlyContinue }
    }
    if ($env:ANTHROPIC_API_KEY) { Write-Warn2 'ANTHROPIC_API_KEY is set: Claude Code may bill that API key instead of your subscription.' }

    # Exported here as well as in settings.json, because the env block is reported not to drive auto-compact in some versions.
    $env:CLAUDE_AUTOCOMPACT_PCT_OVERRIDE = [string](Get-StateValue 'autoCompactPct' 80)
    if ($Effort) { $env:CLAUDE_CODE_EFFORT_LEVEL = $Effort }

    $claudeArgs = @()
    if ($Model) { $claudeArgs += @('--model', $Model) }
    $claudeArgs += $args
    & claude @claudeArgs
} finally {
    foreach ($n in $saved.Keys) { [Environment]::SetEnvironmentVariable($n, $saved[$n], 'Process') }
}
