# Dot-sourced by unity-ensure.ps1: does somebody else work in this project folder?
# Pure functions: the process list and the folders are parameters, so the tests use fake ones.
# Only the calling Claude session is ignored, and only when it is proven by three facts that agree:
#   1. the session id Claude Code gives to its commands;
#   2. a parent process of this script that is recorded as a Claude session (sessions\<pid>.json, same process start);
#   3. that record carries the same session id, and no other live process does.
# Anything else = identity unknown = nothing is ignored.

# Process start as a FILETIME (100 ns ticks, UTC), or $null.
function Get-StartTicks($Process) {
    if (-not $Process -or -not $Process.CreationDate) { return $null }
    try { return ([datetime]$Process.CreationDate).ToFileTimeUtc() } catch { return $null }
}

# Id of the Claude session recorded for this very process, or $null. The start time guards against a reused pid
# (10 ms of tolerance: WMI truncates the time).
function Get-RecordedSession($Process, [string]$SessionsDir) {
    $file = Join-Path $SessionsDir "$([int]$Process.ProcessId).json"
    if (-not (Test-Path -LiteralPath $file)) { return $null }
    try { $record = Get-Content -LiteralPath $file -Raw | ConvertFrom-Json } catch { return $null }
    $start = Get-StartTicks $Process
    $recorded = 0L
    if ($null -eq $start -or -not [long]::TryParse([string]$record.procStart, [ref]$recorded)) { return $null }
    if ([int]$record.pid -ne [int]$Process.ProcessId -or [Math]::Abs($start - $recorded) -gt 100000) { return $null }
    return [string]$record.sessionId
}

# An agent of its own (never counted as part of the session that started it).
function Test-AgentProcess($Process, [string]$SessionsDir) {
    if ($Process.Name -match '^(claude|codex)(\.exe)?$') { return $true }
    if ($Process.Name -match '^node(\.exe)?$' -and [string]$Process.CommandLine -match '(?i)claude-code|[\\/]codex') { return $true }
    return [bool](Get-RecordedSession $Process $SessionsDir)
}

# The calling session: Id and Pids (its process and the commands it runs), or Id = $null and Why.
function Get-CallerSession([object[]]$Processes, [int]$StartPid, [string]$SessionsDir, [string]$SessionId) {
    $unknown = { param($why) [pscustomobject]@{ Id = $null; Pids = @(); Why = $why } }
    $guid = [guid]::Empty
    if (-not $SessionId) { return & $unknown 'the caller gives no session id' }
    if (-not [guid]::TryParse($SessionId, [ref]$guid)) { return & $unknown 'the session id of the caller is not valid' }
    $byPid = @{}
    foreach ($process in $Processes) { $byPid[[int]$process.ProcessId] = $process }

    # Nearest agent among the parents. A parent started after its child is a reused pid: the chain stops there.
    $current = $byPid[$StartPid]; $agent = $null
    for ($depth = 0; $current -and $depth -lt 64; $depth++) {
        if (Test-AgentProcess $current $SessionsDir) { $agent = $current; break }
        $parent = $byPid[[int]$current.ParentProcessId]
        $childStart = Get-StartTicks $current; $parentStart = Get-StartTicks $parent
        if ($null -eq $childStart -or $null -eq $parentStart -or $parentStart -gt $childStart) { break }
        $current = $parent
    }
    if (-not $agent) { return & $unknown 'no Claude session among the parent processes' }
    if ((Get-RecordedSession $agent $SessionsDir) -ne $SessionId) { return & $unknown 'the parent process and the session id do not match' }
    foreach ($process in $Processes) {
        if ([int]$process.ProcessId -ne [int]$agent.ProcessId -and (Get-RecordedSession $process $SessionsDir) -eq $SessionId) {
            return & $unknown 'the same session is open in two processes'
        }
    }

    # Its own commands: descendants, except another agent and what that agent runs.
    $children = @{}
    foreach ($process in $Processes) {
        $key = [int]$process.ParentProcessId
        if (-not $children.ContainsKey($key)) { $children[$key] = @() }
        $children[$key] += $process
    }
    $own = @{ [int]$agent.ProcessId = $true }
    $queue = New-Object System.Collections.Queue
    $queue.Enqueue($agent)
    while ($queue.Count -gt 0) {
        $parent = $queue.Dequeue()
        foreach ($child in @($children[[int]$parent.ProcessId])) {
            if (-not $child -or $own.ContainsKey([int]$child.ProcessId)) { continue }
            $childStart = Get-StartTicks $child
            if ($null -eq $childStart -or $childStart -lt (Get-StartTicks $parent)) { continue }   # reused pid
            if (Test-AgentProcess $child $SessionsDir) { continue }
            $own[[int]$child.ProcessId] = $true
            $queue.Enqueue($child)
        }
    }
    return [pscustomobject]@{ Id = $SessionId; Pids = @($own.Keys); Why = $null }
}

# Why somebody else would be using this folder, or $null. Two signals: a transcript written lately (sub-agents
# included: <session>\subagents\*.jsonl), and an agent, node or python process whose command line names the folder.
function Get-FolderBusyReason([string]$ProjectPath, [object[]]$Processes, $Caller, [string[]]$TranscriptRoots, [int]$BusyMinutes) {
    $encoded = $ProjectPath -replace '[^A-Za-z0-9]', '-'
    $limit = (Get-Date).AddMinutes(-$BusyMinutes)
    foreach ($root in $TranscriptRoots) {
        foreach ($dir in @(Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue | Where-Object { $_.Name -ieq $encoded })) {
            $recent = @(Get-ChildItem -LiteralPath $dir.FullName -Filter *.jsonl -Recurse -File -ErrorAction SilentlyContinue |
                Where-Object { $_.LastWriteTime -gt $limit } | Sort-Object LastWriteTime -Descending)
            foreach ($file in $recent) {
                $session = ($file.FullName.Substring($dir.FullName.Length).TrimStart('\', '/') -split '[\\/]')[0] -replace '\.jsonl$', ''
                if ($Caller.Id -and $session -ieq $Caller.Id) { continue }
                return "Claude session $session wrote in this folder at $($file.LastWriteTime.ToString('HH:mm:ss'))"
            }
        }
    }
    foreach ($process in $Processes) {
        if ($process.Name -notmatch '^(claude|codex|node|python|py)(\.exe)?$' -or -not $process.CommandLine) { continue }
        if ($Caller.Id -and $Caller.Pids -contains [int]$process.ProcessId) { continue }
        if ($process.CommandLine.IndexOf($ProjectPath, [StringComparison]::OrdinalIgnoreCase) -ge 0) {
            return "process $($process.Name) pid=$($process.ProcessId) references this folder"
        }
    }
    return $null
}

# What the caller should do about a refusal.
function Get-BusyAdvice($Caller, [int]$BusyMinutes) {
    $end = 'Do not close the editor another way: this check protects the work of the other session.'
    if ($Caller.Id) {
        return "Another session is at work there (yours was recognized and ignored). Wait until it has finished and $BusyMinutes min have passed without activity, then run the same command again; if you cannot wait, stop and ask the user. $end"
    }
    return "Your own session could not be recognized ($($Caller.Why)), so nothing was ignored and the activity above may be yours. Waiting may not help: stop and ask the user to confirm that nobody works there and to close the editor. $end"
}
