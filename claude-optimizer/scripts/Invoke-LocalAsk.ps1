# Asks the local model a one-off question for free, without starting Claude Code.
# Usage:  ccask "regex that matches ISO dates"
#         type error.log | ccask "what is causing this?"
param()
. (Join-Path $PSScriptRoot 'lib\Common.ps1')

$model = Get-StateValue 'localModel'
if (-not $model) { Write-Err2 'No local model configured. Run Install-LocalModel.ps1.'; exit 1 }
$prompt = ($args -join ' ').Trim()
if ([Console]::IsInputRedirected) {
    $piped = [Console]::In.ReadToEnd()
    if ($piped.Trim()) { $prompt = "$prompt`n`n---`n$piped" }
}
if (-not $prompt) { Write-Info 'Usage: ccask "your question"   (or pipe text into it)'; exit 1 }
if (-not (Start-OllamaIfNeeded)) { Write-Err2 'Ollama server not reachable.'; exit 1 }

$body = @{
    model  = $model
    stream = $false
    system = 'You are a concise senior software engineer. Answer briefly; code only when needed.'
    prompt = $prompt
} | ConvertTo-Json -Depth 5
try {
    $r = Invoke-RestMethod -Uri "$script:OllamaUrl/api/generate" -Method Post -Body ([Text.Encoding]::UTF8.GetBytes($body)) -ContentType 'application/json; charset=utf-8' -TimeoutSec 900
    Write-Output $r.response.Trim()
} catch { Write-Err2 $_.Exception.Message; exit 1 }
