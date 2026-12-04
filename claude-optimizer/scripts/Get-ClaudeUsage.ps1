<#
.SYNOPSIS
  Summarizes token usage from Claude Code's local transcripts (~/.claude/projects/**/*.jsonl).
  Read-only, offline. Plan limits and reset times are only shown by `/usage` inside Claude Code.
.EXAMPLE
  ccu                 # last 7 days by day and model
  ccu -Days 30 -ByProject
  ccu -Ccusage        # also run the community `ccusage` report via npx (downloads it from npm)
#>
param([int]$Days = 7, [switch]$ByProject, [switch]$Ccusage)
. (Join-Path $PSScriptRoot 'lib\Common.ps1')

$projects = Join-Path $script:ClaudeHome 'projects'
if (-not (Test-Path $projects)) { Write-Err2 "No transcripts in $projects"; exit 1 }
$since = (Get-Date).Date.AddDays(-($Days - 1))

$seen = New-Object 'System.Collections.Generic.HashSet[string]'
$rows = New-Object System.Collections.Generic.List[object]
$files = Get-ChildItem $projects -Recurse -File -Filter *.jsonl | Where-Object { $_.LastWriteTime -ge $since }
foreach ($f in $files) {
    $project = ($f.FullName.Substring($projects.Length + 1) -split '[\\/]')[0]
    foreach ($line in [IO.File]::ReadLines($f.FullName)) {
        if ($line.IndexOf('"usage"') -lt 0) { continue }
        try { $o = $line | ConvertFrom-Json } catch { continue }
        if (-not $o.PSObject.Properties['message'] -or -not $o.message -or -not $o.message.PSObject.Properties['usage']) { continue }
        $ts = [datetime]$o.timestamp
        if ($ts -lt $since) { continue }
        $msgId = if ($o.message.PSObject.Properties['id']) { $o.message.id } else { '' }
        $reqId = if ($o.PSObject.Properties['requestId']) { $o.requestId } else { '' }
        # Streaming writes the same response several times; count each message once.
        if ($msgId -and -not $seen.Add("$msgId|$reqId")) { continue }
        $u = $o.message.usage
        $model = "$($o.message.model)"
        if ($model -eq '<synthetic>' -or -not $model) { continue }
        $rows.Add([pscustomobject]@{
            Day = $ts.ToLocalTime().ToString('yyyy-MM-dd'); Model = $model; Project = $project
            In = [long]$u.input_tokens; Out = [long]$u.output_tokens
            CacheW = if ($u.PSObject.Properties['cache_creation_input_tokens']) { [long]$u.cache_creation_input_tokens } else { 0 }
            CacheR = if ($u.PSObject.Properties['cache_read_input_tokens']) { [long]$u.cache_read_input_tokens } else { 0 }
        })
    }
}
if ($rows.Count -eq 0) { Write-Info "No usage recorded in the last $Days days."; exit 0 }

function Sum-Group($groups) {
    $groups | ForEach-Object {
        [pscustomobject]@{
            Key      = $_.Name
            Requests = $_.Count
            Input    = ($_.Group | Measure-Object In -Sum).Sum
            Output   = ($_.Group | Measure-Object Out -Sum).Sum
            CacheWrite = ($_.Group | Measure-Object CacheW -Sum).Sum
            CacheRead  = ($_.Group | Measure-Object CacheR -Sum).Sum
        }
    }
}

Write-Step "Usage, last $Days days (local transcripts; local Ollama models are free)"
Sum-Group ($rows | Group-Object Day, Model | Sort-Object Name) | Format-Table -AutoSize
Write-Step 'By model'
Sum-Group ($rows | Group-Object Model | Sort-Object Count -Descending) | Format-Table -AutoSize
if ($ByProject) {
    Write-Step 'By project (folder name is the encoded project path)'
    Sum-Group ($rows | Group-Object Project | Sort-Object Count -Descending | Select-Object -First 15) | Format-Table -AutoSize
}

$opus = @($rows | Where-Object { $_.Model -match 'opus' }).Count
$share = [math]::Round(100 * $opus / $rows.Count)
if ($share -gt 30) { Write-Warn2 "$share% of requests used Opus. Default to Sonnet (ccm sonnet) and switch to Opus only for hard problems." }
$avgIn = ($rows | ForEach-Object { $_.In + $_.CacheR + $_.CacheW } | Measure-Object -Average).Average
if ($avgIn -gt 80000) { Write-Warn2 'Average context per request is above 80k tokens: use /clear between tasks and /compact more often.' }
Write-Info 'Plan limits and reset times: run /usage inside Claude Code.'

if ($Ccusage) {
    if (Get-Command npx -ErrorAction SilentlyContinue) { & npx --yes ccusage@latest daily --since $since.ToString('yyyyMMdd') }
    else { Write-Warn2 'npx not found (install Node.js).' }
}
