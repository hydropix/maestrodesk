<#
.SYNOPSIS
  Checks in the pending changes of a Plastic SCM workspace (typically after a merge) WITHOUT `cm checkin --all`.
.DESCRIPTION
  Lists the pending changes with `cm status`, drops every file whose bytes equal the loaded changeset's version
  (Unity rewrites, touched dates: phantom changes), then checks in the remaining paths by name in ONE changeset.
  The script has no way to run `--all`: `-All` is refused (exit 3).
  Exit codes: 0 done (or nothing to check in), 2 bad usage, 3 refused (-All), 6 `cm` failed or unusable, 7 too many paths.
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
    $out = & $cm @CmArgs 2>&1
    $code = $LASTEXITCODE
    return @{ code = $code; out = @($out | ForEach-Object { "$_" }) }
}

# Keeps only the lines that are paths: absolute and under the workspace (allow-list). cm also prints group titles
# ("Changed", "Added"... possibly translated); they are never paths of the workspace.
function Select-WorkspacePath([string[]]$Lines, [string]$Root) {
    $root = (Resolve-Path -LiteralPath $Root).ProviderPath.TrimEnd('\', '/')
    foreach ($l in $Lines) {
        $p = "$l".Trim()
        if ($p -eq '' -or $p.IndexOfAny([IO.Path]::GetInvalidPathChars()) -ge 0 -or -not [IO.Path]::IsPathRooted($p)) { continue }
        if ($p.StartsWith($root + '\', [StringComparison]::OrdinalIgnoreCase) -or $p.StartsWith($root + '/', [StringComparison]::OrdinalIgnoreCase) -or $p -ieq $root) { $p }
    }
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
    $s = Invoke-Cm @('status', '--short', '--fullpaths', '--noheader', '--controlledchanged', '--changed')
    if ($s.code -ne 0) { Out-Result 6 @{ error = 'cm status failed'; detail = $s.out } }
    $pending = @(Select-WorkspacePath $s.out $Workspace)

    $keep = New-Object System.Collections.Generic.List[string]
    $identical = New-Object System.Collections.Generic.List[string]
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("plastic-checkin-" + [guid]::NewGuid().ToString('N'))
    try {
        foreach ($p in $pending) {
            # directories, added files, deleted or moved items: nothing to compare, kept
            if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { $keep.Add($p); continue }
            $r = Invoke-Cm @('cat', "$p#cs:$Changeset", "--file=$tmp")
            if ($r.code -ne 0 -or -not (Test-Path -LiteralPath $tmp)) { $keep.Add($p); Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue; continue }
            $same = ((Get-Item -LiteralPath $p).Length -eq (Get-Item -LiteralPath $tmp).Length) -and
                    ((Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash -eq (Get-FileHash -LiteralPath $tmp -Algorithm SHA256).Hash)
            Remove-Item -LiteralPath $tmp -Force
            if ($same) { $identical.Add($p) } else { $keep.Add($p) }
        }
    } finally { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue }

    $res = @{ changeset = $Changeset; pending = $pending.Count; identical = @($identical); toCheckin = @($keep) }
    if ($DryRun) { $res['dryRun'] = $true; Out-Result 0 $res }
    if ($UndoIdentical -and $identical.Count -gt 0) {
        $u = Invoke-Cm (@('undo') + @($identical))
        if ($u.code -ne 0) { Out-Result 6 ($res + @{ error = 'cm undo failed'; detail = $u.out }) }
        $res['undone'] = $identical.Count
    }
    if ($keep.Count -eq 0) { $res['message'] = 'nothing to check in'; Out-Result 0 $res }

    $ci = @('checkin') + @($keep) + @('--applychanged')
    if ($CommentFile) { $ci += "-commentsfile=$CommentFile" } else { $ci += "-c=$Comment" }
    if (($ci -join ' ').Length -gt $MaxCommandChars) {
        Out-Result 7 ($res + @{ error = "Too many paths for one command line ($($keep.Count) paths): one changeset cannot be split; ask for a manual check-in of folders." })
    }
    $c = Invoke-Cm $ci
    $res['checkin'] = $c.out
    if ($c.code -ne 0) { $res['error'] = 'cm checkin failed'; Out-Result 6 $res }
    $after = Invoke-Cm @('status', '--short', '--fullpaths', '--noheader', '--controlledchanged', '--changed')
    $res['stillPending'] = @(Select-WorkspacePath $after.out $Workspace).Count
    Out-Result 0 $res
} finally { Pop-Location }
