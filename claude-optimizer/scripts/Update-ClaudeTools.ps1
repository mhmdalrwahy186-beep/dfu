# Updates Claude Code, Ollama, RTK, Claude Code Router and the local model - each only after you confirm.
# Usage:  ccupdate        ccupdate -Yes  (no prompts)
param([switch]$Yes)
. (Join-Path $PSScriptRoot 'lib\Common.ps1')

$hasWinget = [bool](Get-Command winget -ErrorAction SilentlyContinue)
$hasNpm    = [bool](Get-Command npm -ErrorAction SilentlyContinue)

function Show-Version([string]$name, [string[]]$a = @('--version')) {
    $v = Get-ToolVersion $name $a
    if ($v) { Write-Info "$name : $($v.Version)" } else { Write-Info "$name : not installed" }
    return [bool]$v
}

Write-Step 'Claude Code'
if (Show-Version 'claude') {
    if (Confirm-Action 'Update Claude Code?' -AssumeYes:$Yes) {
        $src = (Get-Command claude).Source
        if ($src -match 'npm|node_modules') { & npm install -g '@anthropic-ai/claude-code@latest' } else { & claude update }
        Show-Version 'claude' | Out-Null
    }
}

Write-Step 'Ollama'
if (Show-Version 'ollama') {
    if ($hasWinget -and (Confirm-Action 'Update Ollama (winget)?' -AssumeYes:$Yes)) {
        & winget upgrade --id Ollama.Ollama -e --accept-source-agreements --accept-package-agreements
        Show-Version 'ollama' | Out-Null
    } elseif (-not $hasWinget) { Write-Info 'Download the latest installer from https://ollama.com/download/windows' }

    $base = Get-StateValue 'localBaseModel'
    if ($base -and (Confirm-Action "Re-pull $base for model updates?" -AssumeYes:$Yes)) {
        if (Start-OllamaIfNeeded) { & ollama pull $base | Out-Host }
    }
}

Write-Step 'RTK'
if (Show-Version 'rtk') {
    if ($hasWinget -and (Confirm-Action 'Update RTK (winget)?' -AssumeYes:$Yes)) {
        & winget upgrade --id rtk-ai.rtk -e --accept-source-agreements --accept-package-agreements
        Show-Version 'rtk' | Out-Null
    }
}

Write-Step 'Claude Code Router'
if (Get-Command ccr -ErrorAction SilentlyContinue) {
    if ($hasNpm -and (Confirm-Action 'Update Claude Code Router (npm)?' -AssumeYes:$Yes)) {
        & npm install -g '@musistudio/claude-code-router@latest'
    }
} else { Write-Info 'not installed' }

Write-Ok 'Done.'
