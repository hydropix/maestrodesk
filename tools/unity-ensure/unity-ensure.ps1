<#
.SYNOPSIS
  Makes sure the Unity Editor is open and ready on a project of projects.json, optionally closing other clean editors.

.DESCRIPTION
  Workers arrive over SSH (Windows session 0, no desktop). The Editor must live in the interactive user session,
  so it is opened through the scheduled task "Unity-Ensure-Open" (created with /IT), which runs open-project.ps1
  in that session. This script never kills anything:
    - an editor is closed only if it is clean (Play stopped, no dirty scene/prefab, not compiling/importing)
      and no other session is using its folder (the calling session is recognized and ignored); the close is a graceful EditorApplication.Exit requested through the
      Unity CLI pipeline, with the clean check and the quit done in the same editor-thread call.
    - From 60 s after the editor started, while it is not ready, unity-dialog.ps1 is asked every 60 s whether a
      modal dialog blocks it. With -DialogAct neutral (default) it closes every blocking dialog (neutral
      button, else WM_CLOSE, else Escape) and the wait goes on (exit 8 at the end instead of 0); a dialog that will not
      close stops the script (exit 3) with title, text, buttons and PNG capture.
  The Hub access token that Unity puts in its command line is never printed.

.PARAMETER Project
  A project name of projects.json (ProjectA, ProjectB...) or the folder of one of them.
.PARAMETER CloseOthers
  Also close the other Unity editors, only the clean and unused ones.
.PARAMETER Close
  Close this project's own editor (graceful, only if clean and unused). Nothing is opened. Exit 4 if it was kept.
.PARAMETER StatusOnly
  Read-only: say at once whether the editor is open and ready. Nothing is opened, closed or answered, whatever
  -DialogAct says; a blocking dialog is only reported. Refused with -Close or -CloseOthers.
.PARAMETER Json
  Machine-readable result on stdout.
.PARAMETER TimeoutSec
  Max wait for the editor to be ready (default 600).
.PARAMETER MinFreeGB
  Refuse to open a second editor under this much free RAM (default 12, same as unity_gate.py).
.PARAMETER MinCommitGB
  Refuse to open any editor when Windows can reserve (commit: RAM + page file) less than this (default 24: what an open
  editor and its two import workers hold; README.md). 0 = no check. Memory that cannot be read never refuses.
  Both accept 0.5 and 0,5 whatever the language of Windows.
.PARAMETER BusyMinutes
  A Claude session with a transcript written in this window counts as "somebody uses the folder" (default 10).
  The calling session itself does not count (session-guard.ps1).
.PARAMETER OutDir
  Folder for the PNG captures of a blocking dialog (default: requests\captures next to unity-dialog.ps1).
.PARAMETER DialogAfterSec
  Seconds after the editor start before unity-dialog.ps1 is first asked, then the interval between asks (default 60).
.PARAMETER DialogAct
  neutral (default): unity-dialog.ps1 closes every blocking dialog (neutral button, else WM_CLOSE, else Escape; never a
  neverClick button) and the wait goes on. none: read-only, any dialog gives exit 3.

.NOTES
  With -StatusOnly: 0 ready | 3 a dialog blocks it (dialogs[]) | 5 open, not ready yet | 6 not open.
  Exit codes: 0 ready | 2 bad usage | 3 a dialog will not close (or suspected) | 4 ready, but some
  other editor was kept (dirty/busy/refused to close) | 5 timeout | 6 editor unreachable or failure | 7 refused
  (lock held, low memory: memory gives the figures, relaunch the clean and unused editors to propose) | 8 ready, after unity-dialog closed dialogs (dialogsClosed[]:
  report them).
#>
param(
    [string]$Project,
    [switch]$CloseOthers,
    [switch]$StatusOnly,
    [switch]$Close,
    [switch]$Json,
    [int]$TimeoutSec = 600,
    [string]$MinFreeGB = '12',     # text: as [double], Windows PowerShell binds "0,58" to 58
    [string]$MinCommitGB = '24',
    [int]$BusyMinutes = 10,
    [string]$OutDir,
    [int]$DialogAfterSec = 60,
    [ValidateSet('neutral', 'none')][string]$DialogAct = 'neutral'
)

$ErrorActionPreference = 'Stop'
$toolDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projects = @{}
. (Join-Path $toolDir 'projects.ps1')
. (Join-Path $toolDir 'session-guard.ps1')
$taskName = 'Unity-Ensure-Open'
$requestFile = Join-Path $toolDir 'requests\open.json'
$resultFile = Join-Path $toolDir 'requests\open.result.txt'
$lockFile = Join-Path $toolDir 'requests\unity-ensure.lock'
$unityCli = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Unity\bin\unity.exe'

$result = [ordered]@{
    project = $Project; ready = $false; action = 'none'; pid = $null; session = $null
    state = $null; memory = $null; relaunch = @(); closed = @(); kept = @(); dialogs = @(); dialogsClosed = @(); messages = @(); exitCode = 0
}
$script:lockStream = $null
$script:caller = $null      # calling Claude session (Get-BusyReason)
$script:busyKept = $false   # an editor was kept because another session uses its folder

function Write-Note([string]$Message) {
    $result.messages += $Message
    if (-not $Json) { Write-Host $Message }
}

function Exit-Ensure([int]$Code, [string]$Message) {
    if ($Message) { Write-Note $Message }
    # Success after unity-dialog closed a dialog: 8, so the caller reports it.
    if ($Code -eq 0 -and $result.dialogsClosed.Count -gt 0) {
        $Code = 8
        Write-Note ("Dialogs closed: {0}. Report them." -f (($result.dialogsClosed | ForEach-Object { "'$($_.title)' -> $($_.answer)" }) -join ', '))
    }
    $result.exitCode = $Code
    if ($script:lockStream) { $script:lockStream.Dispose(); $script:lockStream = $null }
    if ($Json) { $result | ConvertTo-Json -Depth 7 -Compress }
    else { Write-Host ("RESULT exit={0} ready={1} action={2}" -f $Code, $result.ready, $result.action) }
    exit $Code
}

# "0.5" or "0,5" -> 0.5, $null when it is not a number. Neither the reading nor Format-GB depends on the language of Windows.
function ConvertTo-GB([string]$Text) {
    if ($Text -notmatch '^\d+([.,]\d+)?$') { return $null }
    return [double]::Parse($Text.Replace(',', '.'), [Globalization.CultureInfo]::InvariantCulture)
}

function Format-GB([double]$Value) { return $Value.ToString('0.0', [Globalization.CultureInfo]::InvariantCulture) }

# Memory of this PC in GB, also in the report: what can still be reserved (commit), its limit, free RAM. $null = unknown.
function Read-Memory {
    $result.memory = [ordered]@{ commitFreeGB = $null; commitLimitGB = $null; ramFreeGB = $null }
    try {
        $os = Get-CimInstance Win32_OperatingSystem
        foreach ($pair in (('commitFreeGB', $os.FreeVirtualMemory), ('commitLimitGB', $os.TotalVirtualMemorySize), ('ramFreeGB', $os.FreePhysicalMemory))) {
            if ($null -ne $pair[1]) { $result.memory[$pair[0]] = [Math]::Round([double]$pair[1] / 1MB, 1) }   # KB
        }
    }
    catch { }
}

# Why an editor must not be opened now, or $null. An unknown figure never refuses.
function Get-Shortage([bool]$OtherEditors) {
    Read-Memory
    $commit = $result.memory.commitFreeGB; $ram = $result.memory.ramFreeGB
    if ($null -ne $commit -and $commit -lt $minCommit) {
        return "Windows can only reserve $(Format-GB $commit) GB more (commit: RAM + page file, whatever the free RAM says), $(Format-GB $minCommit) GB needed to open an editor. Unity and the programs already open could crash."
    }
    if ($null -eq $commit -and $minCommit -gt 0) { Write-Note 'Reservable memory (commit) unknown: not checked.' }
    if ($OtherEditors -and $null -ne $ram -and $ram -lt $minFree) {
        return "$(Format-GB $ram) GB RAM free, $(Format-GB $minFree) GB needed to open a second editor (a second Unity can crash the first)."
    }
    return $null
}

function Normalize-Path([string]$Path) {
    return ([IO.Path]::GetFullPath($Path)).TrimEnd('\').ToLowerInvariant()
}

# Unity.exe editors: pid, session, project, start, memory reserved with their import workers. The workers
# (AssetImportWorker, same -projectPath) are not editors. Command lines are parsed but never output (Hub token).
function Get-Editors {
    $editors = @(); $held = @{}
    foreach ($process in (Get-CimInstance Win32_Process -Filter "Name='Unity.exe'")) {
        $match = [regex]::Match([string]$process.CommandLine, '(?i)-projectpath\s+(?:"([^"]+)"|(\S+))')
        $path = $match.Groups[1].Value
        if (-not $path) { $path = $match.Groups[2].Value }
        if (-not $path) { continue }
        $path = Normalize-Path $path
        $held[$path] = [double]$held[$path] + [double]$process.PrivatePageCount
        if ([string]$process.CommandLine -match '(?i)-name\s+"?AssetImportWorker') { continue }
        $editors += [pscustomobject]@{
            Pid = [int]$process.ProcessId; Session = [int]$process.SessionId
            Path = $path; Start = $process.CreationDate; HeldGB = 0
        }
    }
    foreach ($editor in $editors) { $editor.HeldGB = [Math]::Round($held[$editor.Path] / 1GB, 1) }
    return $editors
}

function Invoke-UnityCli([string[]]$CliArgs, [int]$Seconds) {
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $unityCli
    $info.Arguments = (($CliArgs | ForEach-Object { if ($_ -match '[\s"]') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ } }) -join ' ')
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = [Text.Encoding]::UTF8
    $process = [System.Diagnostics.Process]::Start($info)
    $stdout = $process.StandardOutput.ReadToEndAsync()
    $stderr = $process.StandardError.ReadToEndAsync()
    if (-not $process.WaitForExit($Seconds * 1000)) {
        try { $process.Kill() } catch { }   # only the short-lived CLI client, never an editor
        return [pscustomobject]@{ Ok = $false; Text = "CLI timed out after ${Seconds}s"; Result = $null }
    }
    $text = $stdout.Result.Trim()
    if ($text -notmatch '^\s*\{') {
        $index = $text.IndexOf('{')
        if ($index -ge 0) { $text = $text.Substring($index) }
    }
    try { $payload = $text | ConvertFrom-Json } catch { $payload = $null }
    if (-not $payload) {
        $raw = ($stdout.Result + ' ' + $stderr.Result).Trim()
        return [pscustomobject]@{ Ok = $false; Text = $raw.Substring(0, [Math]::Min(300, $raw.Length)); Result = $null }
    }
    if (-not $payload.PSObject.Properties['success']) {
        # Commands handled natively by the CLI ("editor status") print the bare result object.
        return [pscustomobject]@{ Ok = $true; Text = ''; Result = $payload }
    }
    if (-not $payload.success) {
        $message = ($payload.errors | ForEach-Object { $_.message }) -join ' | '
        return [pscustomobject]@{ Ok = $false; Text = $message; Result = $null }
    }
    $value = $payload.data.result
    if ($value -is [string]) { try { $value = $value | ConvertFrom-Json } catch { } }
    return [pscustomobject]@{ Ok = $true; Text = ''; Result = $value }
}

# Pipeline command names differ per project package version: "editor status"/"script eval" (new) vs "editor_status"/"eval" (older, e.g. ProjectB).
$commandNames = @{
    status = @('editor status', 'editor_status')
    eval   = @('script eval', 'eval')
}
function Invoke-EditorCommand([string]$ProjectPath, [string]$Key, [string[]]$Extra, [int]$Seconds) {
    $reply = $null
    foreach ($name in $commandNames[$Key]) {
        $cli = @('--format', 'json', '--no-banner', 'command', $name, '--project-path', ($ProjectPath -replace '\\', '/'), '--timeout', "$Seconds") + $Extra
        $reply = Invoke-UnityCli $cli ($Seconds + 15)
        if ($reply.Ok -or $reply.Text -notmatch 'No command named|COMMAND_NOT_FOUND') { return $reply }
    }
    return $reply
}

# "unity status" lists the connected editors as TSV: port state project version pid.
function Get-ConnectedState([string]$ProjectPath) {
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = $unityCli
    $info.Arguments = '--no-banner status'
    $info.UseShellExecute = $false; $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true; $info.RedirectStandardError = $true
    $process = [System.Diagnostics.Process]::Start($info)
    $stdout = $process.StandardOutput.ReadToEndAsync()
    [void]$process.StandardError.ReadToEndAsync()
    if (-not $process.WaitForExit(20000)) { try { $process.Kill() } catch { }; return $null }
    foreach ($line in ($stdout.Result -split "`r?`n")) {
        $cells = $line -split "`t"
        if ($cells.Count -ge 3 -and $cells[0] -match '^\d+$' -and (Normalize-Path $cells[2]) -eq $ProjectPath) { return $cells[1] }
    }
    return $null
}

# Why another session would be using this folder, or $null (session-guard.ps1). Only the calling session is ignored.
function Get-BusyReason([string]$ProjectPath) {
    $homes = @((Join-Path $env:USERPROFILE '.claude'))
    $claudeHome = $homes[0]
    if ($env:CLAUDE_CONFIG_DIR) { $claudeHome = $env:CLAUDE_CONFIG_DIR; $homes += $claudeHome }
    $processes = @(Get-CimInstance Win32_Process)
    $script:caller = Get-CallerSession $processes $PID (Join-Path $claudeHome 'sessions') $env:CLAUDE_CODE_SESSION_ID
    $roots = @($homes | ForEach-Object { Join-Path $_ 'projects' } | Select-Object -Unique)
    return Get-FolderBusyReason $ProjectPath $processes $script:caller $roots $BusyMinutes
}

# Asks unity-dialog.ps1 whether a modal dialog blocks this editor (-Act $Act: with neutral, dialogs are answered
# there); returns its exit code: 3 = blocked, a human must answer (dialogs copied to $result.dialogs, message in
# $script:dialogMessage); 0 = no dialog left (busy, not blocked; dialogs answered by unity-dialog are appended to
# $result.dialogsClosed); 6 = probe impossible (nobody logged in, task missing...), noted once, the log-silence
# rule stays the fallback; -1 = unity-dialog.ps1 not installed. Never exits itself.
function Test-DialogBlocked([string]$ProjectPath, [string]$Act) {
    $ErrorActionPreference = 'Continue'   # local: stderr of a native command must not throw (Windows PowerShell 5.1)
    $dialogScript = Join-Path $toolDir 'unity-dialog.ps1'
    if (-not (Test-Path -LiteralPath $dialogScript)) { return -1 }
    $probeArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $dialogScript, '-Json', '-Project', $ProjectPath, '-Act', $Act)
    if ($OutDir) { $probeArgs += @('-OutDir', $OutDir) }
    $text = (& powershell.exe @probeArgs 2>$null | Out-String).Trim()
    $code = $LASTEXITCODE
    $report = $null
    try { $report = ($text -split "`r?`n" | Select-Object -Last 1) | ConvertFrom-Json } catch { }
    if ($report) {
        foreach ($acted in @($report.acted)) {
            if (-not $acted -or -not $acted.closed) { continue }
            $result.dialogsClosed += [ordered]@{ title = $acted.title; message = $acted.message; action = $acted.action; button = $acted.button; answer = $acted.answer; rule = $acted.rule; png = $acted.png }
            Write-Note ("unity-dialog answered '{0}': {1} ({2})" -f $acted.title, $acted.answer, $acted.rule)
        }
    }
    if ($code -eq 8) { return 0 }   # answered, nothing blocks any more: keep waiting
    if ($code -eq 3 -and $report) {
        foreach ($editor in @($report.editors)) {
            foreach ($dialog in @($editor.dialogs)) {
                if ($dialog.kind -eq 'progress') { continue }
                $result.dialogs += [ordered]@{ title = $dialog.title; message = $dialog.message; buttons = @($dialog.buttons); png = $dialog.png }
            }
        }
        $titles = ($result.dialogs | ForEach-Object { "'$($_.title)'" }) -join ', '
        if (-not $titles) { $titles = '(main window disabled, no dialog read)' }
        $why = if ($Act -eq 'neutral') { 'It does not close: only a human may answer it' } else { 'Read-only: nothing touched' }
        $script:dialogMessage = "The editor is blocked by a dialog: $titles. $why (see dialogs[])."
        return 3
    }
    if ($code -eq 3) { $code = 6 }   # blocked but unreadable report: handled as a probe failure
    if ($code -ne 0 -and -not $script:dialogProbeNoted) {
        $script:dialogProbeNoted = $true
        $why = if ($report -and $report.messages) { @($report.messages)[-1] } else { "exit $code" }
        Write-Note "unity-dialog could not probe: $why"
    }
    return $code
}

# One look at the editor: 'ready', 'dialog' (it says so itself, message in $script:dialogMessage) or 'busy'. Never exits.
function Get-Readiness([string]$ProjectPath) {
    $state = Get-ConnectedState $ProjectPath
    $result.state = $state
    if ($state -match 'dialog|blocked') { $script:dialogMessage = "Editor reports state '$state': a dialog waits for a human. Not touching it."; return 'dialog' }
    if ($state -ne 'ready') { return 'busy' }
    $status = Invoke-EditorCommand $ProjectPath 'status' @() 20
    if ($status.Ok -and $status.Result) {
        $text = [string]$status.Result.status
        if ($text -match 'dialog|blocked') { $script:dialogMessage = "Editor status '$text': a dialog waits for a human. Not touching it."; return 'dialog' }
        # An editor in Play mode answers "playing": it is up and responsive, the caller reads play= in state.
        if ($text -in @('ready', 'playing') -and -not $status.Result.compiling -and -not $status.Result.domainReloadInProgress) {
            $result.state = "ready;play=$($status.Result.playMode)"
            return 'ready'
        }
    }
    return 'busy'
}

# -StatusOnly: one look, then exit. The probe is asked with -Act none, always.
function Show-Status([string]$ProjectPath) {
    $editor = Get-Editors | Where-Object { $_.Path -eq $ProjectPath } | Select-Object -First 1
    if (-not $editor) { Exit-Ensure 6 "$Project editor is not open." }
    $result.pid = $editor.Pid; $result.session = $editor.Session
    $look = Get-Readiness $ProjectPath
    if ($look -eq 'ready') { $result.ready = $true; Exit-Ensure 0 "$Project is ready (pid $($result.pid), state $($result.state))." }
    $code = Test-DialogBlocked $ProjectPath 'none'
    if ($code -eq 3 -or $look -eq 'dialog') { Exit-Ensure 3 $script:dialogMessage }
    $why = if ($code -eq 0) { 'no dialog, it is busy' } else { 'whether a dialog blocks it is unknown' }
    Exit-Ensure 5 "$Project editor is open but not ready (state '$($result.state)'): $why."
}

# Exit 3 needs a human; used for a reported dialog state, a dialog seen by unity-dialog.ps1 and a silent, not-ready editor.
function Wait-EditorReady([string]$ProjectPath, [int]$Seconds) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    $logFile = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Unity\Editor\Editor.log'
    $nextDialogProbe = $null
    $lastDialogCode = $null   # last unity-dialog.ps1 exit code (0 = no dialog at that time)
    while ((Get-Date) -lt $deadline) {
        $editor = Get-Editors | Where-Object { $_.Path -eq $ProjectPath } | Select-Object -First 1
        if (-not $editor) { Exit-Ensure 6 'The editor process exited while waiting.' }
        $result.pid = $editor.Pid; $result.session = $editor.Session
        $look = Get-Readiness $ProjectPath
        if ($look -eq 'dialog') { Exit-Ensure 3 $script:dialogMessage }
        if ($look -eq 'ready') { return }
        $state = $result.state
        if ($state -ne 'ready' -and (Test-Path $logFile) -and ((Get-Date) - (Get-Item $logFile).LastWriteTime).TotalSeconds -gt 180 -and ((Get-Date) - $editor.Start).TotalSeconds -gt 180) {
            # Silent log: a dialog is likely. unity-dialog.ps1 decides when it can (0 = busy, keep waiting).
            if ($lastDialogCode -ne 0) { $lastDialogCode = Test-DialogBlocked $ProjectPath $DialogAct; $nextDialogProbe = (Get-Date).AddSeconds($DialogAfterSec) }
            if ($lastDialogCode -eq 3) { Exit-Ensure 3 $script:dialogMessage }
            if ($lastDialogCode -ne 0) {
                Exit-Ensure 3 "Editor is not ready (state '$state') and its log has been silent for 3 minutes: a dialog probably waits for a human. Not touching it."
            }
        }
        if (-not $nextDialogProbe) { $nextDialogProbe = ([datetime]$editor.Start).AddSeconds($DialogAfterSec) }
        if ($DialogAfterSec -gt 0 -and (Get-Date) -ge $nextDialogProbe) {
            $lastDialogCode = Test-DialogBlocked $ProjectPath $DialogAct
            if ($lastDialogCode -eq 3) { Exit-Ensure 3 $script:dialogMessage }
            $nextDialogProbe = (Get-Date).AddSeconds($DialogAfterSec)
        }
        Start-Sleep -Seconds 3
    }
    Exit-Ensure 5 "Timeout after ${Seconds}s waiting for the editor (last state '$($result.state)')."
}

function Open-InInteractiveSession([string]$Name) {
    $explorer = Get-CimInstance Win32_Process -Filter "Name='explorer.exe'" | Where-Object { $_.SessionId -gt 0 } | Select-Object -First 1
    if (-not $explorer) { Exit-Ensure 6 'No interactive desktop session (no explorer.exe in session >= 1): nobody is logged in.' }
    schtasks /query /tn $taskName 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) { Exit-Ensure 6 "Scheduled task '$taskName' is missing (see README.md)." }
    New-Item -ItemType Directory -Force (Split-Path $requestFile) | Out-Null
    @{ project = $Name } | ConvertTo-Json -Compress | Set-Content -LiteralPath $requestFile -Encoding ascii
    Remove-Item -LiteralPath $resultFile -ErrorAction SilentlyContinue
    schtasks /run /tn $taskName | Out-Null
    if ($LASTEXITCODE -ne 0) { Exit-Ensure 6 "schtasks /run failed (exit $LASTEXITCODE)." }
    $deadline = (Get-Date).AddSeconds(60)
    while (-not (Test-Path $resultFile) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 1 }
    if (-not (Test-Path $resultFile)) { Exit-Ensure 6 'The scheduled task did not report back within 60 s.' }
    $report = (Get-Content -LiteralPath $resultFile -Raw).Trim()
    if ($report -notmatch '^started') { Exit-Ensure 6 "Launcher failed: $report" }
    Write-Note "Launcher: $report"
}

function Close-Others([string]$KeepPath, [switch]$OnlyThis) {
    foreach ($other in (Get-Editors | Where-Object { if ($OnlyThis) { $_.Path -eq $KeepPath } else { $_.Path -ne $KeepPath } })) {
        $label = Split-Path $other.Path -Leaf
        $busy = Get-BusyReason $other.Path
        if ($busy) { $result.kept += "${label}: $busy"; $script:busyKept = $true; continue }
        if ((Get-ConnectedState $other.Path) -ne 'ready') { $result.kept += "${label}: editor not in ready state (starting, busy or dialog)"; continue }
        $code = Get-Content -LiteralPath (Join-Path $toolDir 'eval-close.cs') -Raw
        $probe = Invoke-EditorCommand $other.Path 'eval' @('--code', $code) 30
        if (-not $probe.Ok) {
            # The connection can drop because the editor is already quitting: judge by the process, not by the reply.
            $quitting = $false
            for ($i = 0; $i -lt 10; $i++) { if (-not (Get-Process -Id $other.Pid -ErrorAction SilentlyContinue)) { $quitting = $true; break }; Start-Sleep -Seconds 2 }
            if (-not $quitting) { $result.kept += "${label}: close request failed ($($probe.Text))"; continue }
        }
        else {
            $answer = $probe.Result
            if ($answer -and $answer.PSObject.Properties['result']) { $answer = $answer.result }   # older pipeline wraps the value
            if ([string]$answer -notmatch '^closing') { $result.kept += "${label}: not clean ($answer)"; continue }
        }
        $deadline = (Get-Date).AddSeconds(90)
        while ((Get-Date) -lt $deadline -and (Get-Process -Id $other.Pid -ErrorAction SilentlyContinue)) { Start-Sleep -Seconds 2 }
        if (Get-Process -Id $other.Pid -ErrorAction SilentlyContinue) {
            $result.kept += "${label}: still running 90 s after the close request (a window may wait for a human); not forcing"
        }
        else { $result.closed += $label }
    }
}

# After a refusal for lack of memory: the open editors that could be relaunched to give memory back, only those that
# are unused and clean (eval-clean.cs, read-only). Proposed to the user, never done here.
function Add-RelaunchAdvice {
    foreach ($other in (Get-Editors)) {
        $label = Resolve-UnityProject $projects $other.Path
        if (-not $label) { $label = Split-Path $other.Path -Leaf }
        $why = Get-BusyReason $other.Path
        if (-not $why -and (Get-ConnectedState $other.Path) -ne 'ready') { $why = 'not in ready state (starting, busy or dialog)' }
        if (-not $why) {
            $probe = Invoke-EditorCommand $other.Path 'eval' @('--code', (Get-Content -LiteralPath (Join-Path $toolDir 'eval-clean.cs') -Raw)) 30
            $answer = $probe.Result
            if ($answer -and $answer.PSObject.Properties['result']) { $answer = $answer.result }   # older pipeline wraps the value
            if (-not $probe.Ok) { $why = "it did not answer ($($probe.Text))" }
            elseif ([string]$answer -ne 'clean') { $why = "not clean ($answer)" }
        }
        if ($why) { Write-Note "Unity on ${label}: relaunch not proposed, $why"; continue }
        $result.relaunch += [ordered]@{ project = $label; pid = $other.Pid; heldGB = $other.HeldGB }
        Write-Note "Unity on $label is clean and unused, and holds $(Format-GB $other.HeldGB) GB: propose to the user to relaunch it (-Project `"$label`" -Close, then open it again)."
    }
}

# ---- main ----
$minFree = ConvertTo-GB $MinFreeGB
$minCommit = ConvertTo-GB $MinCommitGB
if ($null -eq $minFree -or $null -eq $minCommit) { Exit-Ensure 2 '-MinFreeGB and -MinCommitGB expect a number of GB (24, 0.5 or 0,5).' }
try { $projects = Read-UnityProjects $toolDir } catch { Exit-Ensure 6 $_.Exception.Message }
$name = Resolve-UnityProject $projects $Project
if (-not $name) {
    Exit-Ensure 2 ('Usage: unity-ensure.ps1 -Project {0}|<folder of one of them> [-CloseOthers] [-StatusOnly] [-Close] [-Json] [-TimeoutSec N] [-MinFreeGB N] [-MinCommitGB N] [-BusyMinutes N] [-OutDir D] [-DialogAfterSec N] [-DialogAct neutral|none]' -f (($projects.Keys | Sort-Object) -join '|'))
}
$Project = $name
$result.project = $Project
$projectPath = Normalize-Path $projects[$Project]
if ($StatusOnly -and ($Close -or $CloseOthers)) { Exit-Ensure 2 '-StatusOnly is read-only: not with -Close or -CloseOthers.' }
if (-not (Test-Path $unityCli)) { Exit-Ensure 6 "Unity CLI not found: $unityCli" }
if ($StatusOnly) { Read-Memory; Show-Status $projectPath }   # exits; before the lock: it changes nothing

# Global lock: two simultaneous calls must not both open or close editors.
New-Item -ItemType Directory -Force (Split-Path $lockFile) | Out-Null
$lockDeadline = (Get-Date).AddSeconds(120)
while (-not $script:lockStream) {
    try { $script:lockStream = [IO.File]::Open($lockFile, 'OpenOrCreate', 'ReadWrite', 'None') }
    catch {
        if ((Get-Date) -gt $lockDeadline) { Exit-Ensure 7 'Another unity-ensure call has held the lock for 120 s.' }
        Start-Sleep -Seconds 2
    }
}

if ($Close) {
    # Close this project's own editor, only if clean and unused. Nothing is opened.
    if (-not (Get-Editors | Where-Object { $_.Path -eq $projectPath })) { Exit-Ensure 0 "$Project editor is not open: nothing to close." }
    Close-Others $projectPath -OnlyThis
    if ($result.kept.Count -gt 0) {
        foreach ($entry in $result.kept) { Write-Note "Kept: $entry" }
        if ($script:busyKept) { Write-Note (Get-BusyAdvice $script:caller $BusyMinutes) }
        Exit-Ensure 4 "$Project editor was NOT closed."
    }
    Exit-Ensure 0 "$Project editor closed."
}

$running = Get-Editors | Where-Object { $_.Path -eq $projectPath } | Select-Object -First 1
if (-not $running) {
    $versionLine = Select-String -Path (Join-Path $projects[$Project] 'ProjectSettings\ProjectVersion.txt') -Pattern 'm_EditorVersion:\s*(\S+)' | Select-Object -First 1
    $version = $versionLine.Matches[0].Groups[1].Value
    if (-not (Test-Path "C:\Program Files\Unity\Hub\Editor\$version\Editor\Unity.exe")) { Exit-Ensure 6 "Editor $version required by $Project is not installed." }
    $others = @(Get-Editors)
    $shortage = Get-Shortage ($others.Count -gt 0)
    if ($shortage -and $CloseOthers -and $others.Count -gt 0) {
        Close-Others $projectPath
        $shortage = Get-Shortage (@(Get-Editors).Count -gt 0)
    }
    if ($shortage) {
        foreach ($entry in $result.kept) { Write-Note "Kept: $entry" }
        if (-not $CloseOthers) { Add-RelaunchAdvice }
        Exit-Ensure 7 "Refused: $shortage"
    }
    Open-InInteractiveSession $Project
    $result.action = 'opened'
    $appear = (Get-Date).AddSeconds(90)
    while (-not (Get-Editors | Where-Object { $_.Path -eq $projectPath }) -and (Get-Date) -lt $appear) { Start-Sleep -Seconds 2 }
    if (-not (Get-Editors | Where-Object { $_.Path -eq $projectPath })) { Exit-Ensure 6 'Unity.exe did not appear within 90 s of the launch.' }
}

Wait-EditorReady $projectPath $TimeoutSec
$result.ready = $true
if ($result.session -eq 0) { Write-Note 'Warning: the editor runs in session 0 (not visible on the desktop).' }

if ($CloseOthers) {
    Close-Others $projectPath
    if ($result.kept.Count -gt 0) {
        foreach ($entry in $result.kept) { Write-Note "Kept: $entry" }
        if ($script:busyKept) { Write-Note (Get-BusyAdvice $script:caller $BusyMinutes) }
        Exit-Ensure 4 "$Project is ready; some other editors were kept."
    }
}
Exit-Ensure 0 "$Project is ready (pid $($result.pid), session $($result.session), state $($result.state))."
