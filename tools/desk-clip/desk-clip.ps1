# Installs, checks or removes the clipboard helper of a displayed PC (README.md). Run it on that PC, with the account that is
# signed in on its screen; no administrator rights needed. Nothing runs until the desk shows this screen.
#   desk-clip.ps1            install or bring up to date
#   desk-clip.ps1 -Check     writes nothing: 0 = in place and up to date, 1 = missing or different
#   desk-clip.ps1 -Remove    stops it, deletes the task and the folder
#   desk-clip.ps1 -CompileOnly <folder>   only compiles there (tests)
# Exit code: 0 done, 1 -Check found a difference, 2 failure, 3 another account is signed in on the screen.
param([switch]$Check, [switch]$Remove, [string]$CompileOnly)
$ErrorActionPreference = 'Stop'
$taskName = 'Desk-Clip'
$source = Join-Path $PSScriptRoot 'desk-clip.cs'
$dest = Join-Path $env:USERPROFILE 'Tools\desk-clip'
$exe = Join-Path $dest 'desk-clip.exe'
$wexe = Join-Path $dest 'desk-clipw.exe'
$stamp = Join-Path $dest 'source.sha256'

function Build-Helper([string]$folder) {
    $csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    if (-not (Test-Path $csc)) { throw "compiler of the .NET Framework 4 not found: $csc" }
    foreach ($kind in @(@('exe', 'desk-clip.exe'), @('winexe', 'desk-clipw.exe'))) {
        $out = & $csc /nologo /optimize+ /warnaserror+ "/target:$($kind[0])" "/out:$(Join-Path $folder $kind[1])" $source
        if ($LASTEXITCODE -ne 0) { throw "compilation failed: $out" }
    }
}
function Get-HelperTask { try { Get-ScheduledTask -TaskName $taskName -TaskPath '\' -ErrorAction Stop } catch { $null } }
function Stop-Helper {
    Get-Process -Name 'desk-clip', 'desk-clipw' -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe -or $_.Path -eq $wexe } |
        ForEach-Object { $_ | Stop-Process -Force -Confirm:$false; $null = $_.WaitForExit(5000) }
}

try {
    if ($CompileOnly) { Build-Helper (Resolve-Path $CompileOnly).Path; exit 0 }
    $task = Get-HelperTask
    if ($Remove) {
        Stop-Helper
        if ($task) { Unregister-ScheduledTask -TaskName $taskName -TaskPath '\' -Confirm:$false }
        foreach ($f in $exe, $wexe, $stamp) { if (Test-Path $f) { Remove-Item $f -Force } }
        if ((Test-Path $dest) -and -not (Get-ChildItem $dest -Force)) { Remove-Item $dest }
        'removed'; exit 0
    }
    $hash = (Get-FileHash $source -Algorithm SHA256).Hash
    $files = (Test-Path $exe) -and (Test-Path $wexe) -and (Test-Path $stamp) -and ((Get-Content $stamp -Raw).Trim() -eq $hash)
    $taskOk = $task -and $task.State -ne 'Disabled' -and @($task.Actions).Count -eq 1 -and $task.Actions[0].Execute -eq $wexe -and $task.Actions[0].Arguments -eq 'serve'
    if ($Check) {
        if ($files -and $taskOk) { 'in place'; exit 0 }
        "to install again (programs $(if ($files) { 'ok' } else { 'missing or old' }), task $(if ($taskOk) { 'ok' } else { 'missing or different' }))"; exit 1
    }
    $me = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $screen = (Get-CimInstance Win32_ComputerSystem).UserName
    if ($screen -and $screen -ne $me) { [Console]::Error.WriteLine("Refused: $screen is signed in on the screen, this is $me"); exit 3 }
    if (-not $files) {
        Stop-Helper
        $null = New-Item -ItemType Directory -Force $dest
        Build-Helper $dest
        Set-Content -Path $stamp -Value $hash -Encoding ascii
    }
    if (-not $taskOk) {
        # No trigger: started by desk-clip.exe when the desk shows this screen, in the session of the user, ordinary rights
        $action = New-ScheduledTaskAction -Execute $wexe -Argument 'serve'
        $principal = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive -RunLevel Limited
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero)
        $null = Register-ScheduledTask -TaskName $taskName -Action $action -Principal $principal -Settings $settings -Force
    }
    'installed'; exit 0
} catch {
    [Console]::Error.WriteLine("Failed: $($_.Exception.Message)"); exit 2
}
