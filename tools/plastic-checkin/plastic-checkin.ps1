<#
.SYNOPSIS
  Checks in the pending changes of a Plastic SCM workspace (typically after a merge) WITHOUT `cm checkin --all`.
.DESCRIPTION
  Lists the pending changes with `cm status`, drops every file whose bytes equal the loaded changeset's version
  (Unity rewrites, touched dates: phantom changes), then checks in the remaining paths by name in ONE changeset.
  Two calls: -DryRun prints the list and its fingerprint; the check-in requires this -Fingerprint and refuses (exit 8)
  if the list or the content of a file has changed since. Outside a merge the paths to send must be named.
  The script has no way to run `--all`: `-All` is refused (exit 3).
  Items deleted or moved on disk only (not recorded in Plastic) are listed in `notSent`, never checked in.
  Private files (never added to Plastic) are listed in `private`, never checked in: `cm add` them first.
  `changeset` is the loaded changeset, and after a check-in the one it created (`loadedChangeset`: always the loaded one).
  Exit codes: 0 done (or nothing to check in), 2 bad usage (a path that is not pending
  included), 3 refused (-All, no paths outside a merge, no -Fingerprint, a folder that would carry other changes), 6 `cm` failed or its output is not
  understood (never reported as "nothing to check in"), 7 too many paths, 8 the list has changed since the -DryRun.
.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File plastic-checkin.ps1 -Workspace C:\Plastic\Proj -DryRun "Assets\A.cs" "Assets\B.cs"
  powershell -NoProfile -ExecutionPolicy Bypass -File plastic-checkin.ps1 -Workspace C:\Plastic\Proj -Comment "Fix" -Fingerprint 0123456789abcdef "Assets\A.cs" "Assets\B.cs"
#>
[CmdletBinding(PositionalBinding = $false)]
param(
    [Parameter(Mandatory = $true)][string]$Workspace,
    [string]$Comment,
    [string]$CommentFile,
    [string]$Changeset,          # loaded changeset number; default: read from `cm status --header`
    [switch]$DryRun,             # list and compare, check nothing in; gives the fingerprint
    [string]$Fingerprint,        # the one printed by -DryRun for the same paths: required to check in
    [string]$PathsFile,          # UTF-8 text, one path per line (added to -Path)
    [switch]$UndoIdentical,      # also `cm undo` the identical files (default: only leave them out of the check-in)
    [switch]$Json,
    [switch]$All,                # refused on purpose
    [int]$MaxCommandChars = 28000,
    # What to send: files or folders, absolute or relative to -Workspace. Bare arguments, at the end of the command.
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Path
)
$ErrorActionPreference = 'Stop'
$cm = if ($env:PLASTIC_CM) { $env:PLASTIC_CM } else { 'cm' }

function Out-Result([int]$code, [hashtable]$data) {
    $data['exit'] = $code
    if ($Json) { $data | ConvertTo-Json -Depth 5 -Compress } else { foreach ($k in $data.Keys) { "{0}: {1}" -f $k, ($data[$k] -join '; ') } }
    exit $code
}

# $p is $folder or something below it.
function Test-Under([string]$p, [string]$folder) {
    return $p -ieq $folder -or $p.StartsWith($folder + '\', [StringComparison]::OrdinalIgnoreCase) -or $p.StartsWith($folder + '/', [StringComparison]::OrdinalIgnoreCase)
}

if ($All) {
    Out-Result 3 @{ refused = 'checkin --all is refused: it also takes locally deleted/moved items and every changed file. This script checks in the listed paths only.' }
}
if (-not (Test-Path -LiteralPath $Workspace -PathType Container)) { Out-Result 2 @{ error = "Workspace not found: $Workspace" } }
if (-not $DryRun -and -not $Comment -and -not $CommentFile) { Out-Result 2 @{ error = 'A -Comment or -CommentFile is required (except with -DryRun).' } }
if ($CommentFile -and -not (Test-Path -LiteralPath $CommentFile)) { Out-Result 2 @{ error = "Comment file not found: $CommentFile" } }

if ($PathsFile -and -not (Test-Path -LiteralPath $PathsFile -PathType Leaf)) { Out-Result 2 @{ error = "Paths file not found: $PathsFile" } }

# Requested paths -> absolute, or exit 2. The workspace itself is not a choice: it would mean "everything".
$rootPath = (Resolve-Path -LiteralPath $Workspace).ProviderPath.TrimEnd('\', '/')
$requested = New-Object System.Collections.Generic.List[string]
$given = @($Path | Where-Object { $_ })
if ($PathsFile) { $given += @([IO.File]::ReadAllLines((Resolve-Path -LiteralPath $PathsFile).ProviderPath) | ForEach-Object { $_.Trim() } | Where-Object { $_ }) }
foreach ($g in $given) {
    if ($g.StartsWith('-') -or $g -match '[*?]') { Out-Result 2 @{ error = "Not a path (unknown option or wildcard): $g" } }
    try { $full = [IO.Path]::GetFullPath([IO.Path]::Combine($rootPath, $g)).TrimEnd('\', '/') } catch { Out-Result 2 @{ error = "Not a path: $g" } }
    if ($rootPath -ieq $full -or -not (Test-Under $full $rootPath)) { Out-Result 2 @{ error = "Name files or folders inside the workspace, not the workspace itself nor a path outside it: $g" } }
    $requested.Add($full)
}

# UTF-8 everywhere: cm output is read as UTF-8 (accented paths), not in the console's OEM code page, and the
# script's own output (paths in the report) is written as UTF-8 too.
$utf8 = New-Object System.Text.UTF8Encoding($false)
try { [Console]::OutputEncoding = $utf8 } catch { }
$OutputEncoding = $utf8

function Invoke-Cm([string[]]$CmArgs) {
    $ErrorActionPreference = 'Continue'   # a failing cm writes to stderr: judge by the exit code only
    $all = @(& $cm @CmArgs 2>&1)
    $code = $LASTEXITCODE
    $err = @($all | Where-Object { $_ -is [Management.Automation.ErrorRecord] } | ForEach-Object { "$_" })
    $std = @($all | Where-Object { $_ -isnot [Management.Automation.ErrorRecord] } | ForEach-Object { "$_" })
    return @{ code = $code; std = $std; err = $err; out = @($std + $err) }
}

# Field separator: `*` cannot be in a Windows file name, and (unlike `|`) cmd.exe does not interpret it.
$FieldSep = '*'
$MaxPrivate = 200   # private items listed at most; `privateCount` is the full number
$StatusArgs = @('status', '--machinereadable', "--fieldseparator=$FieldSep", '--fullpaths', '--noheader',
                '--controlledchanged', '--changed', '--localdeleted', '--localmoved')

# Pending changes. One line per item, fields separated by $FieldSep (written as spaces here):
#   <codes> <path> <True|False: folder> <merge info>                      codes: CH, CO, AD, DE... joined with `+`
#   <codes> <similarity>% <old path> <new path> <True|False> <merge info>  moved items (MV, LM)
# Every line must be understood: one that is not makes the whole list unusable (`problem`), never a shorter list.
function Get-Pending([string]$Root) {
    $r = @{ items = @(); outside = @(); problem = $null; detail = @() }
    $s = Invoke-Cm $StatusArgs
    if ($s.code -ne 0) { $r.problem = "cm status failed (exit $($s.code))"; $r.detail = $s.out; return $r }
    $root = (Resolve-Path -LiteralPath $Root).ProviderPath.TrimEnd('\', '/')
    $items = New-Object System.Collections.Generic.List[object]
    $outside = New-Object System.Collections.Generic.List[string]
    $bad = New-Object System.Collections.Generic.List[string]
    foreach ($line in $s.std) {
        if ($line.Trim() -eq '') { continue }
        $f = $line.Split([char]$FieldSep)
        $paths = $null; $merge = ''
        if ($f[0] -cmatch '^[A-Z]{2}(\+[A-Z]{2})*$') {
            if ($f.Count -ge 3 -and $f[2] -match '^(True|False)$') { $paths = @($f[1]); $merge = [string]$f[3] }
            elseif ($f.Count -ge 5 -and $f[1] -match '^\d+([.,]\d+)?%$' -and $f[4] -match '^(True|False)$') { $paths = @($f[2], $f[3]); $merge = [string]$f[5] }
        }
        # U+FFFD: bytes that are not UTF-8, the path would name another file
        if (-not $paths -or @($paths | Where-Object { $_.IndexOf([char]0xFFFD) -ge 0 -or -not [IO.Path]::IsPathRooted($_) }).Count) { $bad.Add($line); continue }
        $under = $true
        foreach ($p in $paths) { if (-not (Test-Under $p $root)) { $under = $false } }
        if (-not $under) { $outside.Add($paths[-1]); continue }
        $codes = $f[0].Split('+')
        if ($merge.Trim() -ieq 'NO_MERGES') { $merge = '' }
        $items.Add(@{ paths = $paths; path = $paths[-1]; codes = $f[0]; merge = $merge.Trim(); local = [bool]($codes -contains 'LD' -or $codes -contains 'LM') })
    }
    if ($bad.Count) { $r.problem = "cm status output not understood ($($bad.Count) line(s)): the pending changes are unknown"; $r.detail = @($bad | Select-Object -First 5); return $r }
    if ($items.Count + $outside.Count -eq 0 -and $s.err.Count) { $r.problem = 'cm status listed nothing but wrote to its error output: the pending changes are unknown'; $r.detail = $s.err; return $r }
    $r.items = $items.ToArray(); $r.outside = $outside.ToArray()
    return $r
}

# Private items (never added to Plastic, ignored ones left out) under $Root, by a status of their own: they never enter
# the pending list, what is sent nor the fingerprint. $null: unknown (cm failed, or a line is not understood).
function Get-Private([string]$Root) {
    $s = Invoke-Cm @('status', '--machinereadable', "--fieldseparator=$FieldSep", '--fullpaths', '--noheader', '--private')
    if ($s.code -ne 0 -or ($s.err.Count -and -not $s.std.Count)) { return $null }
    $found = New-Object System.Collections.Generic.List[string]
    foreach ($line in $s.std) {
        if ($line.Trim() -eq '') { continue }
        $f = $line.Split([char]$FieldSep)
        if ($f[0] -cnotmatch '^[A-Z]{2}(\+[A-Z]{2})*$' -or $f.Count -lt 3) { return $null }
        if ($f[0] -cne 'PR') { continue }
        if (-not [IO.Path]::IsPathRooted($f[1])) { return $null }
        if (Test-Under $f[1] $Root) { $found.Add($f[1]) }
    }
    return ,$found.ToArray()
}

# Number of the changeset a check-in created, from cm's "... cs:<n>@br:/<branch>@<repo>@<server> (mount:'/')", whatever
# the language of the sentence. $null: not found, or several numbers.
function Get-Created([string[]]$Lines) {
    $hits = @($Lines | Where-Object { $_ -match '\bcs:\d+@(br:)?/' })
    $main = @($hits | Where-Object { $_ -match "\(mount:'/'\)" })     # not those of the mounted repositories
    if ($main.Count) { $hits = $main }
    $n = @($hits | ForEach-Object { [regex]::Match($_, '\bcs:(\d+)@(?:br:)?/').Groups[1].Value } | Select-Object -Unique)
    if ($n.Count -eq 1) { return $n[0] }
    return $null
}

Push-Location -LiteralPath $Workspace
try {
    if (-not $Changeset) {
        $h = Invoke-Cm @('status', '--header')
        if ($h.code -ne 0) { Out-Result 6 @{ error = 'cm status --header failed'; detail = $h.out } }
        $m = [regex]::Match(($h.out -join "`n"), 'cs:(\d+)')
        if (-not $m.Success) { Out-Result 6 @{ error = 'loaded changeset not found in the header (use -Changeset)'; detail = $h.out } }
        $Changeset = $m.Groups[1].Value
    }
    $st = Get-Pending $Workspace
    if ($st.problem) { Out-Result 6 @{ changeset = $Changeset; error = $st.problem; detail = $st.detail } }
    $private = Get-Private $rootPath
    $allPending = @($st.items | Where-Object { -not $_.local })
    # A merge is under way when `cm` says so on at least one item, never on the caller's word.
    $merging = @($allPending | Where-Object { $_.merge }).Count -gt 0
    $pending = $allPending
    if ($requested.Count) {
        $wanted = { param($item) foreach ($r in $requested) { foreach ($p in $item.paths) { if (Test-Under $p $r) { return $true } } }; return $false }
        $pending = @($allPending | Where-Object { & $wanted $_ })
        $unknown = @($requested | Where-Object { $r = $_; -not @($st.items | Where-Object { @($_.paths | Where-Object { Test-Under $_ $r }).Count }).Count })
        if ($unknown.Count) {
            $bad = @{ changeset = $Changeset; error = 'No pending change at these paths: nothing checked in'; detail = $unknown }
            $new = @($unknown | Where-Object { $r = $_; @($private | Where-Object { $_ -and ((Test-Under $_ $r) -or (Test-Under $r $_)) }).Count })
            if ($new.Count) { $bad['privateRequested'] = $new; $bad['error'] += ". Private files, never added to Plastic (privateRequested): 'cm add' them first" }
            Out-Result 2 $bad
        }
    }
    $sentPaths = @($pending | ForEach-Object { $_.paths })
    $notRequested = @($allPending | Where-Object { $sentPaths -inotcontains $_.path } | ForEach-Object { $_.path } | Select-Object -Unique)
    $notSent = @($st.items | Where-Object { $_.local } | ForEach-Object { $_.path } | Select-Object -Unique)

    $keep = New-Object System.Collections.Generic.List[string]
    $identical = New-Object System.Collections.Generic.List[string]
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("plastic-checkin-" + [guid]::NewGuid().ToString('N'))
    try {
        foreach ($item in $pending) {
            $p = $item.path
            if ($keep.Contains($p) -or $identical.Contains($p)) { continue }   # one item can be on two lines
            # moved items: both paths, kept
            if ($item.paths.Count -gt 1) { foreach ($q in $item.paths) { if (-not $keep.Contains($q)) { $keep.Add($q) } }; continue }
            # directories, added files, deleted items: nothing to compare, kept
            if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { $keep.Add($p); continue }
            $r = Invoke-Cm @('cat', "$p#cs:$Changeset", "--file=$tmp")
            if ($r.code -ne 0 -or -not (Test-Path -LiteralPath $tmp)) { $keep.Add($p); Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue; continue }
            $same = ((Get-Item -LiteralPath $p).Length -eq (Get-Item -LiteralPath $tmp).Length) -and
                    ((Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash -eq (Get-FileHash -LiteralPath $tmp -Algorithm SHA256).Hash)
            Remove-Item -LiteralPath $tmp -Force
            if ($same) { $identical.Add($p) } else { $keep.Add($p) }
        }
    } finally { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue }

    # Fingerprint of what would be sent: loaded changeset, then state, paths and content of each item.
    $lines = New-Object System.Collections.Generic.List[string]
    foreach ($item in $pending) {
        if (-not $keep.Contains($item.path)) { continue }
        $content = if (Test-Path -LiteralPath $item.path -PathType Leaf) { (Get-FileHash -LiteralPath $item.path -Algorithm SHA256).Hash }
                   elseif (Test-Path -LiteralPath $item.path) { 'folder' } else { 'absent' }
        $lines.Add((@($item.codes) + $item.paths + @($item.merge, $content)) -join $FieldSep)
    }
    $sorted = $lines.ToArray(); [Array]::Sort($sorted, [StringComparer]::Ordinal)
    $sha = [Security.Cryptography.SHA256]::Create()
    $print = ([BitConverter]::ToString($sha.ComputeHash($utf8.GetBytes((@("cs:$Changeset") + $sorted) -join "`n"))) -replace '-').ToLowerInvariant().Substring(0, 16)

    $res = @{ changeset = $Changeset; loadedChangeset = $Changeset; merge = $merging; pending = $pending.Count; identical = @($identical); toCheckin = @($keep); notSent = $notSent; outside = @($st.outside); notRequested = $notRequested }
    if ($null -eq $private) { $res['privateError'] = 'the private files are unknown (cm status --private failed or is not understood)' }
    else { $res['private'] = @($private | Select-Object -First $MaxPrivate); $res['privateCount'] = $private.Count }
    # In a merge: changes `cm` does not tie to it (another session's work?), to read before sending.
    if ($merging) { $res['outsideMerge'] = @($pending | Where-Object { -not $_.merge -and $keep.Contains($_.path) } | ForEach-Object { $_.path } | Select-Object -Unique) }

    $needPaths = -not $merging -and -not $requested.Count -and $allPending.Count -gt 0
    if ($needPaths) {
        $why = 'not a merge: name the files to send, at the end of the command. Only yours: another session may be working in this workspace'
        if ($DryRun) { $res['dryRun'] = $true; $res['message'] = "No fingerprint, $why."; Out-Result 0 $res }
        Out-Result 3 ($res + @{ refused = "Nothing checked in, $why." })
    }
    # `cm checkin <folder>` also takes what is below: refuse when that is more than the list.
    $folders = @($keep | Where-Object { Test-Path -LiteralPath $_ -PathType Container })
    $carried = @($notRequested | Where-Object { $n = $_; @($folders | Where-Object { Test-Under $n $_ }).Count })
    if ($carried.Count) { Out-Result 3 ($res + @{ refused = 'Nothing checked in: a folder of the list contains pending changes that were not requested, and cm would send them too (detail). Ask the user.'; detail = $carried }) }
    if ($DryRun) { $res['dryRun'] = $true; if ($keep.Count) { $res['fingerprint'] = $print }; Out-Result 0 $res }
    if ($Fingerprint -and $Fingerprint -ine $print) {
        Out-Result 8 ($res + @{ refused = 'Nothing checked in: the list or the content of a file is no longer that of the -DryRun (or the paths differ). Run -DryRun again and read the new list before sending.' })
    }
    if (-not $Fingerprint -and ($keep.Count -or ($UndoIdentical -and $identical.Count))) {
        Out-Result 3 ($res + @{ refused = 'Nothing checked in: run -DryRun with the same paths, read the list, then pass its -Fingerprint.' })
    }
    if ($UndoIdentical -and $identical.Count -gt 0) {
        $u = Invoke-Cm (@('undo') + @($identical))
        if ($u.code -ne 0) { Out-Result 6 ($res + @{ error = 'cm undo failed'; detail = $u.out }) }
        $res['undone'] = $identical.Count
    }
    if ($keep.Count -eq 0) {
        $why = @()
        if ($notSent.Count) { $why += "$($notSent.Count) item(s) deleted or moved on disk only, not recorded in Plastic (notSent: 'cm remove' / 'cm move' them first)" }
        if ($notRequested.Count) { $why += "$($notRequested.Count) pending item(s) not requested (notRequested)" }
        if ($private.Count) { $why += "$($private.Count) private item(s), never added to Plastic (private: 'cm add' them first if they are yours to send)" }
        if ($st.outside.Count) { $why += "$($st.outside.Count) pending item(s) outside -Workspace (outside)" }
        $res['message'] = if ($why.Count) { 'nothing checked in, but changes remain: ' + ($why -join '; ') } else { 'nothing to check in' }
        Out-Result 0 $res
    }

    $ci = @('checkin') + @($keep) + @('--applychanged')
    if ($CommentFile) { $ci += "-commentsfile=$CommentFile" } else { $ci += "-c=$Comment" }
    if (($ci -join ' ').Length -gt $MaxCommandChars) {
        Out-Result 7 ($res + @{ error = "Too many paths for one command line ($($keep.Count) paths): one changeset cannot be split; ask for a manual check-in of folders." })
    }
    $c = Invoke-Cm $ci
    $res['checkin'] = $c.out
    # From here `changeset` is the created one, never the loaded one passed off as the result.
    $created = Get-Created $c.out
    if ($c.code -eq 0 -or $created) { $res['changeset'] = $created }
    if ($c.code -eq 0 -and -not $created) { $res['changesetError'] = 'checked in, but the number of the new changeset was not found in the output of cm (checkin)' }
    if ($c.code -ne 0) { $res['error'] = 'cm checkin failed'; Out-Result 6 $res }
    $after = Get-Pending $Workspace
    if ($after.problem) {
        $res['error'] = "the check-in WAS DONE (do not run it again), but the status read after it is unusable: $($after.problem)"
        $res['detail'] = $after.detail
        Out-Result 6 $res
    }
    $res['stillPending'] = @($after.items | Where-Object { -not $_.local }).Count
    Out-Result 0 $res
} finally { Pop-Location }
