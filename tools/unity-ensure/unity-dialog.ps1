<#
.SYNOPSIS
  Tells whether a Unity Editor is stuck on a modal dialog, and returns its title, text, buttons and a PNG capture.
  Read-only by default. With -Act neutral it closes every blocking dialog (a neutral button
  such as No/Cancel/Close/Ignore, else WM_CLOSE, else Escape) per dialog-rules.json; never clicks a neverClick button.

.DESCRIPTION
  Workers arrive over SSH (Windows session 0) and cannot see the desktop windows. This script asks the scheduled
  task "Unity-Dialog-Probe" (interactive token, runs in the logged-in user's desktop session) to run
  dialog-probe.ps1, then reads its report back. Call it when a Unity command has not answered for about 60 s,
  instead of waiting or retrying: on Unity < 6000.7 the pipeline cannot report a modal dialog itself.

.PARAMETER Project
  A project name of projects.json, or a project folder path: only the editor of that project is looked at (and acted
  on). Default: every Unity editor of the desktop session, read-only; -Act neutral requires it.
.PARAMETER OutDir
  Folder for the PNG captures (default: requests\captures next to this script).
.PARAMETER Json
  Machine-readable result on stdout.
.PARAMETER TimeoutSec
  Max wait for the probe report (default 45).
.PARAMETER Install
  Create (or update) the scheduled task, then probe. Run once per PC from the user's account.
.PARAMETER Act
  none (default): read-only. neutral: close every blocking dialog of the editor of -Project (dialog-rules.json), then
  probe again. The editors of other projects are never touched.
.PARAMETER Rules
  Rules file for -Act neutral (default: dialog-rules.json next to this script).

.NOTES
  Exit codes: 0 no modal dialog on the targeted editors | 2 bad usage | 3 at least one editor is blocked by a
  dialog that does not close (see dialogs[], each with its decision) | 6 probe impossible (nobody logged in, task
  missing, no report, probe error) | 8 (-Act neutral only) dialogs were closed (answer: button, WM_CLOSE or Escape)
  and nothing blocks any more: report acted[] (title, button, capture) to the user.
#>
param(
    [string]$Project,
    [string]$OutDir,
    [switch]$Json,
    [int]$TimeoutSec = 45,
    [switch]$Install,
    [ValidateSet('none', 'neutral')][string]$Act = 'none',
    [string]$Rules
)

$ErrorActionPreference = 'Stop'
$toolDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$taskName = 'Unity-Dialog-Probe'
$requestFile = Join-Path $toolDir 'requests\dialog.json'
$resultFile = Join-Path $toolDir 'requests\dialog.result.json'
$lockFile = Join-Path $toolDir 'requests\unity-dialog.lock'
$knownProjects = @{}
. (Join-Path $toolDir 'projects.ps1')
try { $knownProjects = Read-UnityProjects $toolDir } catch { }   # optional here: a folder path works without it
$result = [ordered]@{ ok = $false; blocked = $false; locked = $null; idleSeconds = $null; act = $Act; acted = @(); editors = @(); messages = @(); exitCode = 0 }
$script:lockStream = $null

function Write-Note([string]$Message) {
    $result.messages += $Message
    if (-not $Json) { Write-Host $Message }
}

function Exit-Probe([int]$Code, [string]$Message) {
    if ($Message) { Write-Note $Message }
    $result.exitCode = $Code
    if ($script:lockStream) { $script:lockStream.Dispose(); $script:lockStream = $null }
    if ($Json) { $result | ConvertTo-Json -Depth 7 -Compress }
    exit $Code
}

function Normalize-Path([string]$Path) {
    if (-not $Path) { return $null }
    return ([IO.Path]::GetFullPath($Path)).TrimEnd('\').ToLowerInvariant()
}

# pid -> project folder, read from the Unity command line (never printed: it carries the Hub token).
function Get-EditorProjects {
    $map = @{}
    foreach ($process in (Get-CimInstance Win32_Process -Filter "Name='Unity.exe'")) {
        $match = [regex]::Match([string]$process.CommandLine, '(?i)-projectpath\s+(?:"([^"]+)"|(\S+))')
        $path = $match.Groups[1].Value
        if (-not $path) { $path = $match.Groups[2].Value }
        if ($path) { $map[[int]$process.ProcessId] = Normalize-Path $path }
    }
    return $map
}

function Install-ProbeTask {
    $probe = Join-Path $toolDir 'dialog-probe.ps1'
    $me = [Security.Principal.WindowsIdentity]::GetCurrent().Name   # $env:USERDOMAIN is WORKGROUP over SSH
    # conhost --headless: no console window flashes on the user's desktop.
    $action = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$probe`""
    $principal = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 2)
    Register-ScheduledTask -TaskName $taskName -Action $action -Principal $principal -Settings $settings -Force | Out-Null
    Write-Note "Scheduled task '$taskName' installed for $me."
}

# ---- main ----
if ($Act -eq 'neutral' -and -not $Project) { Exit-Probe 2 '-Act neutral needs -Project: only the editor of the asked project may be touched.' }
$filter = $null
if ($Project) {
    $key = Resolve-UnityProject $knownProjects $Project
    if ($key) { $filter = Normalize-Path $knownProjects[$key] }
    elseif (Test-Path -LiteralPath $Project -PathType Container) { $filter = Normalize-Path $Project }
    else { Exit-Probe 2 "Unknown project '$Project' (a name of projects.json or an existing folder)." }
}
if (-not $OutDir) { $OutDir = Join-Path $toolDir 'requests\captures' }
$OutDir = [IO.Path]::GetFullPath($OutDir)
if ($Rules) {
    if (-not (Test-Path -LiteralPath $Rules)) { Exit-Probe 2 "Rules file not found: $Rules" }
    $Rules = [IO.Path]::GetFullPath($Rules)
}

$explorer = Get-CimInstance Win32_Process -Filter "Name='explorer.exe'" | Where-Object { $_.SessionId -gt 0 } | Select-Object -First 1
if (-not $explorer) { Exit-Probe 6 'No interactive desktop session (no explorer.exe in session >= 1): nobody is logged in, nothing to probe.' }

if ($Install) { Install-ProbeTask }
if (-not (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue)) {
    Exit-Probe 6 "Scheduled task '$taskName' is missing: run once with -Install (see README.md)."
}

New-Item -ItemType Directory -Force (Split-Path $requestFile) | Out-Null
$lockDeadline = (Get-Date).AddSeconds(60)
while (-not $script:lockStream) {
    try { $script:lockStream = [IO.File]::Open($lockFile, 'OpenOrCreate', 'ReadWrite', 'None') }
    catch {
        if ((Get-Date) -gt $lockDeadline) { Exit-Probe 6 'Another unity-dialog call has held the lock for 60 s.' }
        Start-Sleep -Seconds 1
    }
}

# Read before the probe acts: an editor that quits when its window is closed would no longer have a project.
$projects = Get-EditorProjects
$id = [guid]::NewGuid().ToString('N')
$request = @{ id = $id; outDir = $OutDir; act = $Act; rules = $Rules }
if ($filter) {
    $request.pids = @($projects.Keys | Where-Object { $projects[$_] -eq $filter } | Sort-Object)
    if ($request.pids.Count -eq 0) { $result.ok = $true; Exit-Probe 0 "No Unity editor is open on $filter`: nothing probed." }
}
$request | ConvertTo-Json -Compress | Set-Content -LiteralPath $requestFile -Encoding ascii
Remove-Item -LiteralPath $resultFile -ErrorAction SilentlyContinue
Start-ScheduledTask -TaskName $taskName

$report = $null
$deadline = (Get-Date).AddSeconds($TimeoutSec)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 500
    if (-not (Test-Path -LiteralPath $resultFile)) { continue }
    try { $candidate = Get-Content -LiteralPath $resultFile -Raw | ConvertFrom-Json } catch { continue }
    if ([string]$candidate.id -eq $id) { $report = $candidate; break }
}
if (-not $report) { Exit-Probe 6 "The probe did not report back within ${TimeoutSec}s (task '$taskName').$(if ($Act -eq 'neutral') { ' It may have closed a window without saying so: look at the captures in ' + $OutDir })" }
if (-not $report.ok) { Exit-Probe 6 "The probe failed: $($report.error)" }

$result.locked = $report.locked
$result.idleSeconds = $report.idleSeconds
foreach ($editor in @($report.editors)) {
    $path = $projects[[int]$editor.pid]
    if ($filter -and $path -ne $filter) { continue }
    if (-not $path -and @($editor.dialogs).Count -eq 0) { continue }   # helper Unity.exe (import worker...) with nothing to show
    $entry = [ordered]@{
        pid = $editor.pid; project = $path; mainTitle = $editor.mainTitle; mainEnabled = $editor.mainEnabled
        blocked = [bool]$editor.blocked; dialogs = @($editor.dialogs); windows = @($editor.windows)
    }
    $result.editors += $entry
    if ($entry.blocked) { $result.blocked = $true }
}
# Everything the probe did is reported, whatever became of the editor.
$result.acted = @($report.acted | Where-Object { $_ })
$closed = @($result.acted | Where-Object { $_.closed })
$closedText = ($closed | ForEach-Object { "'$($_.title)' -> $($_.answer)" }) -join ', '
$result.ok = $true

if (-not $Json) {
    Write-Host ("Desktop: locked={0} idle={1}s" -f $result.locked, $result.idleSeconds)
    if ($result.editors.Count -eq 0) { Write-Host 'No Unity editor found in the desktop session.' }
    foreach ($e in $result.editors) {
        Write-Host ("Editor pid {0} ({1}): blocked={2}, main window enabled={3}" -f $e.pid, $e.project, $e.blocked, $e.mainEnabled)
        foreach ($d in $e.dialogs) {
            Write-Host ("  [{0}] '{1}'  buttons: {2}  -> {3}" -f $d.kind, $d.title, (@($d.buttons) -join ' | '), $d.decision)
            if ($d.message) { Write-Host ('    ' + ($d.message -replace "`n", "`n    ")) }
            if ($d.png) { Write-Host "    capture: $($d.png)" }
        }
    }
    foreach ($a in $result.acted) {
        Write-Host ("ACTED: '{0}' -> {1} ({2}) closed={3}" -f $a.title, $a.answer, $a.rule, $a.closed)
        if ($a.png) { Write-Host "    capture: $($a.png)" }
    }
}
if ($result.blocked) {
    if ($closed.Count -gt 0) { Write-Note "Closed: $closedText. Report them." }
    if ($Act -eq 'neutral') { Exit-Probe 3 'The editor is still blocked by a dialog that does not close: only a human may answer it.' }
    Exit-Probe 3 'At least one editor is blocked by a dialog. Read-only: nothing touched.'
}
if ($closed.Count -gt 0) { Exit-Probe 8 "$($closed.Count) dialog(s) closed (see acted[]): $closedText. Report them." }
Exit-Probe 0 $null
