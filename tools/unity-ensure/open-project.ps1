# Runs INSIDE the interactive desktop session (started by the scheduled task "Unity-Ensure-Open").
# Reads requests\open.json ({"project":"<name>"}), then starts the Unity Editor on that project.
# Only the projects of projects.json can be opened; the request file carries a name, never a path.
# -ignorecompilererrors: no "Enter Safe Mode?" dialog when the project has compile errors (the pipeline stays reachable).
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$requestFile = Join-Path $root 'requests\open.json'
$resultFile = Join-Path $root 'requests\open.result.txt'
try {
    . (Join-Path $root 'projects.ps1')
    $projects = Read-UnityProjects $root
    $request = Get-Content -LiteralPath $requestFile -Raw | ConvertFrom-Json
    $name = Resolve-UnityProject $projects ([string]$request.project)
    $path = if ($name) { $projects[$name] } else { $null }
    if (-not $path) { throw "Unknown project '$($request.project)'" }
    $versionLine = Select-String -Path (Join-Path $path 'ProjectSettings\ProjectVersion.txt') -Pattern 'm_EditorVersion:\s*(\S+)' | Select-Object -First 1
    $version = $versionLine.Matches[0].Groups[1].Value
    $exe = "C:\Program Files\Unity\Hub\Editor\$version\Editor\Unity.exe"
    if (-not (Test-Path -LiteralPath $exe)) { throw "Editor $version is not installed" }
    $process = Start-Process -FilePath $exe -ArgumentList @('-projectPath', "`"$path`"", '-ignorecompilererrors') -PassThru
    "started pid=$($process.Id) session=$((Get-Process -Id $PID).SessionId) project=$($request.project)" | Set-Content -LiteralPath $resultFile -Encoding ascii
}
catch {
    "error: $($_.Exception.Message)" | Set-Content -LiteralPath $resultFile -Encoding ascii
    exit 1
}
