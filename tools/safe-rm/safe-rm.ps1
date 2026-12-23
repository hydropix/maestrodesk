<#
.SYNOPSIS
  Deletes files and folders on a worker PC, only inside the allowed folders: the dispatch deliverables
  (<profile>\.dispatch\outputs), the user's temporary folder (<LocalAppData>\Temp) and task worktrees
  (<repo>\.claude\worktrees\<name>, a git linked worktree). Never a Plastic workspace or a Unity project.
.DESCRIPTION
  Every path is checked before anything is deleted; one refused path = nothing deleted (exit 3).
  Checks, on the path with `..` removed and every link / junction of its parent folders followed:
  inside an allowed folder (never the folder itself); not in, and (folder) not containing, a Plastic workspace
  (`.plastic`) or a Unity project (`ProjectSettings\ProjectVersion.txt`). Wildcards, UNC / device paths,
  alternate data streams and drive-relative paths are refused.
  Deletion never follows a link: a link or junction (the target, or met inside a folder) is removed itself,
  never its content. Read-only files are deleted (like `rm -f`).
  The allowed folders come from the Windows known folders, never from environment variables: a caller cannot
  widen them. Tools/safe-rm/README.md.
.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File C:/Users/<user>/Tools/safe-rm/safe-rm.ps1 -Recurse C:/Users/<user>/.dispatch/outputs/<task>/tmp
#>
param(
    [switch]$Recurse,            # needed for a non-empty folder
    [switch]$DryRun,             # checks and lists, deletes nothing
    [switch]$Json,               # one JSON object on stdout
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Path
)

# --- allowed folders (tests replace these two lines in a copy of the script; never configured otherwise) ---
$DefaultRoots = $true
$ExtraRoots = @()
# --- end ---

$ErrorActionPreference = 'Stop'
# Any unexpected error: stop, exit 6 (during the checks, nothing has been deleted yet)
trap { "ERROR: $($_.Exception.Message)"; exit 6 }

function Out-Result([int]$code, [hashtable]$data) {
    $data['exit'] = $code
    if ($Json) { $data | ConvertTo-Json -Depth 5 -Compress }
    else {
        foreach ($r in @($data['refused'])) { if ($r) { "REFUSED: $($r.path): $($r.reason)" } }
        foreach ($d in @($data['deleted'])) { if ($d) { $(if ($DryRun) { "would delete: $d" } else { "deleted: $d" }) } }
        foreach ($m in @($data['missing'])) { if ($m) { "absent: $m" } }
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

# Real path of a folder: every component that is a link or a junction replaced by its target (depth cap: loops).
# (GetDirectoryName, not Split-Path -Parent: the latter returns an empty string for /tmp, whose parent is /)
function Resolve-Dir([string]$d, [int]$depth = 0) {
    if ($depth -gt 40) { throw "too many links" }
    $d = [IO.Path]::GetFullPath($d)
    $root = [IO.Path]::GetPathRoot($d)
    if ($d.TrimEnd($sep).Length -le $root.TrimEnd($sep).Length) { return $root }
    $parent = Resolve-Dir ([IO.Path]::GetDirectoryName($d)) ($depth + 1)
    $here = Join-Path $parent (Split-Path -Leaf $d)
    if (Test-Link $here) {
        $t = Get-LinkTarget $here
        if ($t) { return Resolve-Dir $t ($depth + 1) }
    }
    return $here
}

# Real path of the item to delete: its parent folders resolved, the item itself kept (a link is deleted, not followed).
function Resolve-Item([string]$p) {
    $full = [IO.Path]::GetFullPath($p)
    $root = [IO.Path]::GetPathRoot($full)
    if ($full.TrimEnd($sep).Length -le $root.TrimEnd($sep).Length) { return $root }
    $full = $full.TrimEnd($sep)
    return Join-Path (Resolve-Dir ([IO.Path]::GetDirectoryName($full))) (Split-Path -Leaf $full)
}

function Test-Under([string]$p, [string]$root) {
    $r = $root.TrimEnd($sep) + $sep
    return $p.StartsWith($r, $cmp) -and $p.Length -gt $r.Length
}

function Test-Protected([string]$dir) {
    # A Plastic workspace or a Unity project at this folder
    if (Test-Path -LiteralPath (Join-Path $dir '.plastic')) { return 'Plastic workspace' }
    if (Test-Path -LiteralPath (Join-Path $dir 'ProjectSettings\ProjectVersion.txt')) { return 'Unity project' }
    if (-not $isWin -and (Test-Path -LiteralPath (Join-Path $dir 'ProjectSettings/ProjectVersion.txt'))) { return 'Unity project' }
    return $null
}

# Protected folder at or above the item (stops at the drive root)
function Find-ProtectedAbove([string]$p) {
    $d = $p
    while ($d) {
        if (Test-Path -LiteralPath $d -PathType Container) { $k = Test-Protected $d; if ($k) { return "$k at $d" } }
        $parent = [IO.Path]::GetDirectoryName($d)
        if (-not $parent -or $parent -eq $d) { break }
        $d = $parent
    }
    return $null
}

# Protected folder inside a folder to delete (links not followed)
function Find-ProtectedBelow([string]$dir) {
    $stack = New-Object System.Collections.Stack
    $stack.Push($dir)
    while ($stack.Count) {
        $d = $stack.Pop()
        foreach ($c in @(Get-ChildItem -LiteralPath $d -Force -Directory -ErrorAction SilentlyContinue)) {
            if ($c.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
            $k = Test-Protected $c.FullName
            if ($k) { return "$k at $($c.FullName)" }
            $stack.Push($c.FullName)
        }
    }
    return $null
}

# Task worktree: <repo>\.claude\worktrees\<name> holding a `.git` FILE (git linked worktree). Returns its folder.
function Get-WorktreeRoot([string]$p) {
    $parts = $p.Split($sep)
    for ($i = 0; $i -le $parts.Count - 3; $i++) {
        if ($parts[$i] -eq '.claude' -and $parts[$i + 1] -eq 'worktrees' -and $parts[$i + 2]) {
            $wt = ($parts[0..($i + 2)] -join $sep)
            if (Test-Path -LiteralPath (Join-Path $wt '.git') -PathType Leaf) { return $wt }
        }
    }
    return $null
}

$roots = New-Object System.Collections.Generic.List[string]
if ($DefaultRoots) {
    $prof = [Environment]::GetFolderPath('UserProfile')
    $local = [Environment]::GetFolderPath('LocalApplicationData')
    if ($prof) { $roots.Add((Join-Path (Join-Path $prof '.dispatch') 'outputs')) }
    if ($local) { $roots.Add((Join-Path $local 'Temp')) }
}
foreach ($r in $ExtraRoots) { $roots.Add($r) }
$real = New-Object System.Collections.Generic.List[string]
foreach ($r in $roots) { try { $real.Add((Resolve-Dir $r)) } catch { } }

if (-not $Path -or @($Path | Where-Object { $_ -and $_.Trim() }).Count -eq 0) {
    Out-Result 2 @{ error = 'No path given. Usage: safe-rm.ps1 [-Recurse] [-DryRun] [-Json] <path> [<path> ...]' }
}

$refused = New-Object System.Collections.Generic.List[object]
$todo = New-Object System.Collections.Generic.List[string]
$missing = New-Object System.Collections.Generic.List[string]
foreach ($raw in $Path) {
    if ($raw -like '-*') { $refused.Add(@{ path = $raw; reason = 'unknown option' }); continue }
    $why = $null
    if (-not $raw -or -not $raw.Trim()) { continue }
    if ($raw.IndexOfAny([char[]]'*?') -ge 0) { $why = 'wildcards are refused: name each path' }
    elseif ($raw.StartsWith('\\') -or $raw.StartsWith('//')) { $why = 'UNC and device paths are refused' }
    elseif ($isWin -and $raw -match '^[A-Za-z]:(?![\\/])') { $why = 'drive-relative path refused: give a full path' }
    elseif ($isWin -and $raw.Substring([Math]::Min(2, $raw.Length)).Contains(':')) { $why = 'alternate data streams are refused' }
    if ($why) { $refused.Add(@{ path = $raw; reason = $why }); continue }
    try { $p = Resolve-Item $raw } catch { $refused.Add(@{ path = $raw; reason = "path not resolvable: $($_.Exception.Message)" }); continue }

    $inRoot = $false
    foreach ($r in $real) { if (Test-Under $p $r) { $inRoot = $true; break } }
    $wt = Get-WorktreeRoot $p
    if (-not $inRoot -and -not $wt) {
        $refused.Add(@{ path = $raw; reason = "outside the allowed folders ($p)" }); continue
    }
    $k = Find-ProtectedAbove $p
    if ($k) { $refused.Add(@{ path = $raw; reason = "inside a protected folder: $k" }); continue }
    if (-not (Test-Path -LiteralPath $p)) {
        if (Test-Link $p) { $todo.Add($p) } else { $missing.Add($p) }
        continue
    }
    $isLink = Test-Link $p
    if (-not $isLink -and (Test-Path -LiteralPath $p -PathType Container)) {
        $k = Find-ProtectedBelow $p
        if ($k) { $refused.Add(@{ path = $raw; reason = "contains a protected folder: $k" }); continue }
        if (-not $Recurse -and @(Get-ChildItem -LiteralPath $p -Force -ErrorAction SilentlyContinue).Count -gt 0) {
            $refused.Add(@{ path = $raw; reason = 'non-empty folder: add -Recurse' }); continue
        }
    }
    $todo.Add($p)
}

$res = @{ deleted = $todo.ToArray(); missing = $missing.ToArray(); refused = $refused.ToArray() }
if ($refused.Count) { $res['deleted'] = @(); $res['wouldDelete'] = $todo.ToArray(); Out-Result 3 $res }
if ($DryRun) { $res['dryRun'] = $true; Out-Result 0 $res }

function Remove-Entry([string]$p) {
    $i = Get-Item -LiteralPath $p -Force -ErrorAction Stop
    if ($i.Attributes -band [IO.FileAttributes]::ReadOnly) { $i.Attributes = $i.Attributes -band (-bnot [IO.FileAttributes]::ReadOnly) }
    if ($i.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        # the link itself, never its target
        if ($i.PSIsContainer) { [IO.Directory]::Delete($p, $false) } else { [IO.File]::Delete($p) }
        return
    }
    if ($i.PSIsContainer) {
        foreach ($c in @(Get-ChildItem -LiteralPath $p -Force -ErrorAction Stop)) { Remove-Entry $c.FullName }
        [IO.Directory]::Delete($p, $false)
    } else { [IO.File]::Delete($p) }
}

$done = New-Object System.Collections.Generic.List[string]
foreach ($p in $todo) {
    try { Remove-Entry $p; $done.Add($p) }
    catch { $res['deleted'] = $done.ToArray(); $res['error'] = "deletion failed on ${p}: $($_.Exception.Message)"; Out-Result 6 $res }
}
$res['deleted'] = $done.ToArray()
Out-Result 0 $res
