<#
.SYNOPSIS
  Opens an application on the screen of the logged-in user, from a worker that arrived over SSH (Windows session 0,
  no desktop). Only an .exe, or a shortcut (.lnk) to an .exe, located under a project folder listed in projects.json
  next to this script. No command, no arguments.
.DESCRIPTION
  Checks, on the path with `..` removed and every link / junction followed (the item itself included):
  inside a project folder (never the folder itself), an existing file, extension .exe or .lnk; a shortcut must
  point to an .exe that passes the same checks, and carry no arguments. Wildcards, UNC / device paths, alternate data
  streams and drive-relative paths are refused.
  Launch: a one-time scheduled task "MaestroDesk-Launch-<id>" (interactive token of the current user) whose action is
  `explorer.exe "<exe>"` (like a double-click), started, then deleted whatever happens.
  The project folders come from projects.json next to the script, never from a parameter or an environment
  variable: a caller cannot widen them. tools/app-launch/README.md.
.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File C:/Users/<user>/Tools/app-launch/app-launch.ps1 C:/Projects/Game/Build/Game.exe
#>
param(
    [switch]$DryRun,             # checks and prints the resolved target, launches nothing
    [switch]$Json,               # one JSON object on stdout
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Path
)

# --- project folders (tests replace these two lines in a copy of the script; never configured otherwise) ---
$DefaultRoots = $true
$ExtraRoots = @()
# --- end ---

$ErrorActionPreference = 'Stop'
trap { Out-Result 6 @{ error = "$($_.Exception.Message)" } }

$StartWaitSec = 15               # how long to look for the started process

function Out-Result([int]$code, [hashtable]$data) {
    $data['exit'] = $code
    if ($Json) { $data | ConvertTo-Json -Depth 5 -Compress }
    else {
        if ($data['refused']) { "REFUSED: $($data['path']): $($data['refused'])" }
        if ($data['target']) { $(if ($DryRun) { "would launch: $($data['target'])" } else { "launch: $($data['target'])" }) }
        if ($data.ContainsKey('started')) { "started: $($data['started'])" }
        if ($data['error']) { "ERROR: $($data['error'])" }
    }
    exit $code
}

$sep = [IO.Path]::DirectorySeparatorChar
$isWin = $sep -eq '\'
$cmp = if ($isWin) { [StringComparison]::OrdinalIgnoreCase } else { [StringComparison]::Ordinal }

function Test-Link([string]$p) {
    try { $i = Get-Item -LiteralPath $p -Force -ErrorAction Stop } catch { return $false }
    return [bool]($i.Attributes -band [IO.FileAttributes]::ReparsePoint)
}

function Get-LinkTarget([string]$p) {
    $i = Get-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue
    if (-not $i) { return $null }
    $t = @($i.Target) | Where-Object { $_ } | Select-Object -First 1
    if (-not $t -and $i.PSObject.Properties['LinkTarget']) { $t = $i.LinkTarget }
    if (-not $t) { return $null }
    $t = "$t" -replace '^\\\\\?\\(?!UNC\\)', '' -replace '^\\\?\?\\', ''
    if (-not [IO.Path]::IsPathRooted($t)) { $t = Join-Path ([IO.Path]::GetDirectoryName($p)) $t }
    return [IO.Path]::GetFullPath($t)
}

# Real path: every component that is a link or a junction (the last one included) replaced by its target.
# (GetDirectoryName, not Split-Path -Parent: the latter returns an empty string for /tmp, whose parent is /)
function Resolve-Real([string]$d, [int]$depth = 0) {
    if ($depth -gt 40) { throw "too many links" }
    $d = [IO.Path]::GetFullPath($d)
    $root = [IO.Path]::GetPathRoot($d)
    if ($d.TrimEnd($sep).Length -le $root.TrimEnd($sep).Length) { return $root }
    $d = $d.TrimEnd($sep)
    $parent = Resolve-Real ([IO.Path]::GetDirectoryName($d)) ($depth + 1)
    $here = Join-Path $parent (Split-Path -Leaf $d)
    if (Test-Link $here) {
        $t = Get-LinkTarget $here
        if (-not $t) { throw "unreadable link: $here" }
        return Resolve-Real $t ($depth + 1)
    }
    return $here
}

function Test-Under([string]$p, [string]$root) {
    $r = $root.TrimEnd($sep) + $sep
    return $p.StartsWith($r, $cmp) -and $p.Length -gt $r.Length
}

# Refusal of a path as written (before resolving), or $null
function Test-Spelling([string]$raw) {
    if ($raw.IndexOfAny([char[]]'*?') -ge 0) { return 'wildcards are refused: name the file' }
    if ($raw.StartsWith('\\') -or $raw.StartsWith('//')) { return 'UNC and device paths are refused' }
    if ($isWin -and $raw -match '^[A-Za-z]:(?![\\/])') { return 'drive-relative path refused: give a full path' }
    if ($isWin -and $raw.Substring([Math]::Min(2, $raw.Length)).Contains(':')) { return 'alternate data streams are refused' }
    if (-not [IO.Path]::IsPathRooted($raw)) { return 'relative path refused: give a full path' }
    if ($raw.IndexOfAny([char[]]'",') -ge 0) { return 'quotes and commas in the path are refused' }
    return $null
}

# Checked real path of an .exe under a project folder, or a refusal: @{ path = ...; refused = ... }
function Get-CheckedExe([string]$raw, [string[]]$roots) {
    $why = Test-Spelling $raw
    if ($why) { return @{ refused = $why } }
    try { $p = Resolve-Real $raw } catch { return @{ refused = "path not resolvable: $($_.Exception.Message)" } }
    if ($p.Contains(',')) { return @{ refused = "commas in the path are refused ($p)" } }   # explorer.exe parses them
    $inRoot = $false
    foreach ($r in $roots) { if (Test-Under $p $r) { $inRoot = $true; break } }
    if (-not $inRoot) { return @{ refused = "outside the project folders ($p)" } }
    if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { return @{ refused = "not an existing file ($p)" } }
    return @{ path = $p }
}

# --- project folders ---
$roots = New-Object System.Collections.Generic.List[string]
if ($DefaultRoots) {
    $file = Join-Path $PSScriptRoot 'projects.json'
    if (-not (Test-Path -LiteralPath $file)) { Out-Result 6 @{ error = "projects.json is missing next to the script (see projects.example.json)" } }
    $data = Get-Content -LiteralPath $file -Raw | ConvertFrom-Json
    foreach ($entry in $data.PSObject.Properties) { if ("$($entry.Value)".Trim()) { $roots.Add([string]$entry.Value) } }
}
foreach ($r in $ExtraRoots) { $roots.Add($r) }
$real = New-Object System.Collections.Generic.List[string]
foreach ($r in $roots) {
    if (-not [IO.Path]::IsPathRooted($r)) { continue }
    try { $real.Add((Resolve-Real $r)) } catch { }
}
if ($real.Count -eq 0) { Out-Result 6 @{ error = 'no project folder in projects.json' } }

# --- the argument: exactly one path, no option ---
$given = @($Path | Where-Object { $_ -and $_.Trim() })
if ($given.Count -eq 0) { Out-Result 2 @{ error = 'No path given. Usage: app-launch.ps1 [-DryRun] [-Json] <path of an .exe or .lnk>' } }
$raw = $given[0]
if (@($given | Where-Object { $_ -like '-*' }).Count) { Out-Result 3 @{ path = $raw; refused = 'unknown option: only -DryRun and -Json' } }
if ($given.Count -gt 1) { Out-Result 3 @{ path = $raw; refused = 'one path only, no arguments for the application' } }

$c = Get-CheckedExe $raw $real
if ($c.refused) { Out-Result 3 @{ path = $raw; refused = $c.refused } }
$item = $c.path
$ext = [IO.Path]::GetExtension($item).ToLowerInvariant()
$shortcut = $null
if ($ext -eq '.lnk') {
    if (-not $isWin) { Out-Result 3 @{ path = $raw; refused = 'shortcuts are read on Windows only' } }
    $lnk = (New-Object -ComObject WScript.Shell).CreateShortcut($item)
    $target = "$($lnk.TargetPath)"
    if ("$($lnk.Arguments)".Trim()) { Out-Result 3 @{ path = $raw; refused = "the shortcut passes arguments ($($lnk.Arguments)): refused" } }
    if (-not $target) { Out-Result 3 @{ path = $raw; refused = 'the shortcut has no file target' } }
    $t = Get-CheckedExe $target $real
    if ($t.refused) { Out-Result 3 @{ path = $raw; refused = "shortcut target: $($t.refused)" } }
    $shortcut = $item
    $item = $t.path
    $ext = [IO.Path]::GetExtension($item).ToLowerInvariant()
}
if ($ext -ne '.exe') { Out-Result 3 @{ path = $raw; refused = "not an application: only .exe, or a .lnk shortcut to an .exe ($ext)" } }

$res = @{ path = $raw; target = $item }
if ($shortcut) { $res['shortcut'] = $shortcut }
if ($DryRun) { $res['dryRun'] = $true; Out-Result 0 $res }

# --- launch in the interactive session ---
if (-not $isWin) { Out-Result 6 @{ path = $raw; target = $item; error = 'launching needs Windows' } }
$explorer = Get-CimInstance Win32_Process -Filter "Name='explorer.exe'" | Where-Object { $_.SessionId -gt 0 } | Select-Object -First 1
if (-not $explorer) { Out-Result 6 @{ path = $raw; target = $item; error = 'No interactive desktop session (no explorer.exe in session >= 1): nobody is logged in.' } }

$taskName = 'MaestroDesk-Launch-' + [guid]::NewGuid().ToString('N').Substring(0, 12)
$me = [Security.Principal.WindowsIdentity]::GetCurrent().Name   # $env:USERDOMAIN is WORKGROUP over SSH
$started = $false
$pid_ = $null
try {
    # explorer.exe "<exe>": opened by the desktop shell like a double-click; the task ends at once
    $action = New-ScheduledTaskAction -Execute 'explorer.exe' -Argument "`"$item`"" -WorkingDirectory (Split-Path -Parent $item)
    $principal = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 2)
    Register-ScheduledTask -TaskName $taskName -Action $action -Principal $principal -Settings $settings -Force | Out-Null
    Start-ScheduledTask -TaskName $taskName
    $deadline = (Get-Date).AddSeconds($StartWaitSec)
    while ((Get-Date) -lt $deadline -and -not $started) {
        Start-Sleep -Milliseconds 500
        $proc = Get-CimInstance Win32_Process -Filter "Name='$([IO.Path]::GetFileName($item).Replace("'", "''"))'" -ErrorAction SilentlyContinue |
            Where-Object { $_.SessionId -gt 0 -and $_.ExecutablePath -and ([string]::Equals($_.ExecutablePath, $item, $cmp)) } |
            Sort-Object CreationDate -Descending | Select-Object -First 1
        if ($proc) { $started = $true; $pid_ = [int]$proc.ProcessId }
    }
} finally {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
}
$res['started'] = $started
if ($pid_) { $res['pid'] = $pid_ }
if (-not $started) { $res['error'] = "no process of $item in the desktop session after $StartWaitSec s (already open as a single instance, a Windows prompt on screen, or failed to start)"; Out-Result 5 $res }
Out-Result 0 $res
