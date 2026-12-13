# Dot-sourced by unity-ensure.ps1, open-project.ps1 and unity-dialog.ps1.
# The whitelisted Unity projects of THIS PC live in projects.json next to the scripts (not in the scripts):
#   { "ProjectA": "C:\\Plastic\\ProjectA\\ProjectA", "ProjectB": "C:\\Plastic\\ProjectB\\ProjectB" }
# Paths = the project folders registered in Maestro's dispatch registry for this machine.

function Read-UnityProjects([string]$Dir) {
    $file = Join-Path $Dir 'projects.json'
    if (-not (Test-Path -LiteralPath $file)) { throw "projects.json is missing in $Dir (see projects.example.json)" }
    $map = @{}
    $data = Get-Content -LiteralPath $file -Raw | ConvertFrom-Json
    foreach ($entry in $data.PSObject.Properties) { $map[[string]$entry.Name] = [string]$entry.Value }
    if ($map.Count -eq 0) { throw "projects.json in $Dir lists no project" }
    return $map
}

# A name (case-insensitive) or a folder path of a whitelisted project -> its name, or $null.
function Resolve-UnityProject([hashtable]$Map, [string]$NameOrPath) {
    if (-not $NameOrPath) { return $null }
    $key = $Map.Keys | Where-Object { $_ -ieq $NameOrPath } | Select-Object -First 1
    if ($key) { return $key }
    try { $wanted = ([IO.Path]::GetFullPath($NameOrPath)).TrimEnd('\').ToLowerInvariant() } catch { return $null }
    foreach ($name in $Map.Keys) {
        if (([IO.Path]::GetFullPath($Map[$name])).TrimEnd('\').ToLowerInvariant() -eq $wanted) { return $name }
    }
    return $null
}
