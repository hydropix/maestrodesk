<#
.SYNOPSIS
  Checks in the pending changes of a Plastic SCM workspace (typically after a merge) WITHOUT `cm checkin --all`.
.DESCRIPTION
  Lists the pending changes with `cm status`, drops every file whose bytes equal the loaded changeset's version
  (Unity rewrites, touched dates: phantom changes), then checks in the remaining paths by name in ONE changeset.
  The script has no way to run `--all`: `-All` is refused (exit 3).
  Items deleted or moved on disk only (not recorded in Plastic) are listed in `notSent`, never checked in.
  Exit codes: 0 done (or nothing to check in), 2 bad usage, 3 refused (-All), 6 `cm` failed or its output is not
  understood (never reported as "nothing to check in"), 7 too many paths.
.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File plastic-checkin.ps1 -Workspace C:\Plastic\Proj -Comment "Merge main" -DryRun -Json
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Workspace,
    [string]$Comment,
    [string]$CommentFile,
    [string]$Changeset,          # loaded changeset number; default: read from `cm status --header`
    [switch]$DryRun,             # list and compare, check nothing in
    [switch]$UndoIdentical,      # also `cm undo` the identical files (default: only leave them out of the check-in)
    [switch]$Json,
    [switch]$All,                # refused on purpose
    [int]$MaxCommandChars = 28000
)
$ErrorActionPreference = 'Stop'
$cm = if ($env:PLASTIC_CM) { $env:PLASTIC_CM } else { 'cm' }

function Out-Result([int]$code, [hashtable]$data) {
    $data['exit'] = $code
    if ($Json) { $data | ConvertTo-Json -Depth 5 -Compress } else { foreach ($k in $data.Keys) { "{0}: {1}" -f $k, ($data[$k] -join '; ') } }
    exit $code
}

if ($All) {
    Out-Result 3 @{ refused = 'checkin --all is refused: it also takes locally deleted/moved items and every changed file. This script checks in the listed paths only.' }
}
if (-not (Test-Path -LiteralPath $Workspace -PathType Container)) { Out-Result 2 @{ error = "Workspace not found: $Workspace" } }
if (-not $DryRun -and -not $Comment -and -not $CommentFile) { Out-Result 2 @{ error = 'A -Comment or -CommentFile is required (except with -DryRun).' } }
if ($CommentFile -and -not (Test-Path -LiteralPath $CommentFile)) { Out-Result 2 @{ error = "Comment file not found: $CommentFile" } }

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
        $paths = $null
        if ($f[0] -cmatch '^[A-Z]{2}(\+[A-Z]{2})*$') {
            if ($f.Count -ge 3 -and $f[2] -match '^(True|False)$') { $paths = @($f[1]) }
            elseif ($f.Count -ge 5 -and $f[1] -match '^\d+([.,]\d+)?%$' -and $f[4] -match '^(True|False)$') { $paths = @($f[2], $f[3]) }
        }
        # U+FFFD: bytes that are not UTF-8, the path would name another file
        if (-not $paths -or @($paths | Where-Object { $_.IndexOf([char]0xFFFD) -ge 0 -or -not [IO.Path]::IsPathRooted($_) }).Count) { $bad.Add($line); continue }
        $under = $true
        foreach ($p in $paths) {
            if (-not ($p -ieq $root -or $p.StartsWith($root + '\', [StringComparison]::OrdinalIgnoreCase) -or $p.StartsWith($root + '/', [StringComparison]::OrdinalIgnoreCase))) { $under = $false }
        }
        if (-not $under) { $outside.Add($paths[-1]); continue }
        $codes = $f[0].Split('+')
        $items.Add(@{ paths = $paths; path = $paths[-1]; local = [bool]($codes -contains 'LD' -or $codes -contains 'LM') })
    }
    if ($bad.Count) { $r.problem = "cm status output not understood ($($bad.Count) line(s)): the pending changes are unknown"; $r.detail = @($bad | Select-Object -First 5); return $r }
    if ($items.Count + $outside.Count -eq 0 -and $s.err.Count) { $r.problem = 'cm status listed nothing but wrote to its error output: the pending changes are unknown'; $r.detail = $s.err; return $r }
    $r.items = $items.ToArray(); $r.outside = $outside.ToArray()
    return $r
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
    $pending = @($st.items | Where-Object { -not $_.local })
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

    $res = @{ changeset = $Changeset; pending = $pending.Count; identical = @($identical); toCheckin = @($keep); notSent = $notSent; outside = @($st.outside) }
    if ($DryRun) { $res['dryRun'] = $true; Out-Result 0 $res }
    if ($UndoIdentical -and $identical.Count -gt 0) {
        $u = Invoke-Cm (@('undo') + @($identical))
        if ($u.code -ne 0) { Out-Result 6 ($res + @{ error = 'cm undo failed'; detail = $u.out }) }
        $res['undone'] = $identical.Count
    }
    if ($keep.Count -eq 0) {
        $why = @()
        if ($notSent.Count) { $why += "$($notSent.Count) item(s) deleted or moved on disk only, not recorded in Plastic (notSent: 'cm remove' / 'cm move' them first)" }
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
