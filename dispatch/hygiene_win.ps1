# Hygiene of a Windows PC (run weekly by dispatch/hygiene.py, over SSH + -EncodedCommand).
# hygiene.py prepends: $Days = <days> ; $Dry = $true|$false
# Purges %USERPROFILE%\.dispatch\outputs\<task_id>\ whose most recent file is older than $Days days,
# then a one-line report "HYGIENE:{json}". Nothing else is deleted.
$ErrorActionPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'
$root = Join-Path $env:USERPROFILE '.dispatch\outputs'
function Sz($p) {
  if (Test-Path -LiteralPath $p) { [int64](Get-ChildItem -LiteralPath $p -Recurse -Force -File | Measure-Object Length -Sum).Sum } else { [int64]0 }
}
$cut = (Get-Date).AddDays(-$Days)
$removed = @(); $freed = [int64]0
if (Test-Path -LiteralPath $root) {
  foreach ($d in Get-ChildItem -LiteralPath $root -Force) {
    $last = $d.LastWriteTime
    if ($d.PSIsContainer) {
      $f = Get-ChildItem -LiteralPath $d.FullName -Recurse -Force | Sort-Object LastWriteTime -Descending | Select-Object -First 1
      if ($f -and $f.LastWriteTime -gt $last) { $last = $f.LastWriteTime }
    }
    if ($last -lt $cut) {
      $s = if ($d.PSIsContainer) { Sz $d.FullName } else { [int64]$d.Length }
      if (-not $Dry) { Remove-Item -LiteralPath $d.FullName -Recurse -Force }
      if ($Dry -or -not (Test-Path -LiteralPath $d.FullName)) { $removed += $d.Name; $freed += $s }
    }
  }
}
$dirs = [ordered]@{ outputs = (Sz $root); claude_projects = (Sz (Join-Path $env:USERPROFILE '.claude\projects')) }
$res = [ordered]@{ root = $root; removed = @($removed | Select-Object -First 50); removed_count = $removed.Count; freed = $freed; dirs = $dirs; disk_free = [int64](Get-PSDrive C).Free }
'HYGIENE:' + (ConvertTo-Json $res -Compress -Depth 4)
