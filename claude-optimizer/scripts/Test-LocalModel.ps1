<#
.SYNOPSIS
  Measures local model speed and checks tool calling through Ollama's Anthropic-compatible API
  (the path Claude Code uses). Runs entirely on this PC.
#>
param([string]$Model)
. (Join-Path $PSScriptRoot 'lib\Common.ps1')

if (-not $Model) { $Model = Get-StateValue 'localModel' }
if (-not $Model) { Write-Err2 'No local model configured. Run Install-LocalModel.ps1.'; return }
if (-not (Start-OllamaIfNeeded)) { Write-Err2 'Ollama server not reachable.'; return }

$ver = Test-OllamaRunning
Write-Step "Testing $Model on Ollama $ver"
if (-not (Test-OllamaVersionOk $ver)) { Write-Err2 'Ollama older than 0.14.0: no Anthropic API. Run ccupdate.' }

# 1) Speed via native API.
$body = @{ model = $Model; prompt = 'Write a Python function is_prime(n) with a docstring. Code only.'; stream = $false; options = @{ num_predict = 200 } } | ConvertTo-Json -Depth 5
try {
    $r = Invoke-RestMethod -Uri "$script:OllamaUrl/api/generate" -Method Post -Body $body -ContentType 'application/json' -TimeoutSec 600
    $tps  = if ($r.eval_duration) { [math]::Round($r.eval_count / ($r.eval_duration / 1e9), 1) } else { 0 }
    $pps  = if ($r.prompt_eval_duration) { [math]::Round($r.prompt_eval_count / ($r.prompt_eval_duration / 1e9), 1) } else { 0 }
    $load = [math]::Round($r.load_duration / 1e9, 1)
    Write-Ok "Generation: $tps tokens/s | prompt processing: $pps tokens/s | load: $load s"
    if ($tps -ge 20) { Write-Ok 'Speed: good for interactive use.' }
    elseif ($tps -ge 8) { Write-Warn2 'Speed: usable for simple tasks; expect waits on long answers.' }
    else { Write-Warn2 'Speed: slow. Prefer a smaller model (Install-LocalModel.ps1 -Model <smaller>) or use ccask for short questions only.' }
    Set-StateValue 'localTokensPerSec' $tps
} catch { Write-Err2 "Generation failed: $($_.Exception.Message)" }

# 2) Tool calling via the Anthropic Messages API (what Claude Code sends).
$msg = @{
    model = $Model; max_tokens = 300
    tools = @(@{ name = 'read_file'; description = 'Read a file from the project'; input_schema = @{ type = 'object'; properties = @{ path = @{ type = 'string' } }; required = @('path') } })
    messages = @(@{ role = 'user'; content = 'Open the file src/app.ts using the read_file tool.' })
} | ConvertTo-Json -Depth 10
try {
    $headers = @{ 'x-api-key' = 'ollama'; 'anthropic-version' = '2023-06-01' }
    $a = Invoke-RestMethod -Uri "$script:OllamaUrl/v1/messages" -Method Post -Headers $headers -Body $msg -ContentType 'application/json' -TimeoutSec 600
    $tool = @($a.content | Where-Object { $_.type -eq 'tool_use' }) | Select-Object -First 1
    if ($tool) { Write-Ok "Anthropic API + tool calling work (called $($tool.name) with $($tool.input | ConvertTo-Json -Compress))." }
    else { Write-Warn2 'Anthropic API answered but the model did not call the tool: Claude Code agent features will be unreliable with this model.' }
} catch { Write-Err2 "Anthropic-compatible endpoint failed: $($_.Exception.Message)" }
