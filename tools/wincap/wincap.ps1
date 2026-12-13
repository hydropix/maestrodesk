<#
.SYNOPSIS
  wincap: fast screen / window / region video capture for agents, usable over SSH. See README.md.

.DESCRIPTION
  Over SSH (session 0) the desktop is invisible. wincap writes a job file and starts the scheduled task "WinCap-Host"
  (interactive token, created once with 'install'), which runs ffmpeg (gfxcapture = Windows.Graphics.Capture, NVENC)
  in the logged-in user's session. Frame extraction ('frames', -Keyframes) runs locally.

  wincap install
  wincap status
  wincap windows
  wincap record [-Window <regex> | -Process <name|pid> | -Monitor <i> | -Region x,y,w,h] -Seconds 10 [-Keyframes 6]
  wincap start  [same target options] [-MaxSeconds 600]      -> prints the job id
  wincap stop   [-Id <id>]                                   (default: every running capture)
  wincap shot   [same target options]                        -> PNG
  wincap frames -In <video> [-Count 6] [-Mode uniform|scene]

  Common: -Out <file> -Fps 30 -MaxWidth 1920 -Quality 28 -NoCursor -Encoder auto|h264_nvenc|h264_amf|h264_qsv|libx264 -Json

.NOTES
  Exit codes: 0 ok | 2 bad usage | 3 desktop locked and capture failed | 4 target not found / minimized
  | 5 timeout | 6 no interactive session or task missing (run 'install') | 7 ffmpeg failure
#>
param(
    [Parameter(Position = 0)][string]$Command = 'help',
    [string]$Window,
    [string]$Process,
    [int]$Monitor = -1,
    [string]$Region,
    [double]$Seconds = 0,
    [double]$MaxSeconds = 600,
    [int]$Fps = 30,
    [int]$MaxWidth = 1920,
    [int]$Quality = 28,
    [switch]$NoCursor,
    [string]$Encoder = 'auto',
    [string]$Out,
    [int]$Keyframes = 0,
    [string]$Id,
    [string]$In,
    [int]$Count = 6,
    [ValidateSet('uniform', 'scene')][string]$Mode = 'uniform',
    [int]$TimeoutSec = 0,
    [switch]$Json
)

$ErrorActionPreference = 'Stop'
$toolDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$jobsDir = Join-Path $toolDir 'jobs'
$capDir = Join-Path $toolDir 'captures'
$ffmpeg = Join-Path $toolDir 'ffmpeg\ffmpeg.exe'
$ffprobe = Join-Path $toolDir 'ffmpeg\ffprobe.exe'
if (-not (Test-Path -LiteralPath $ffmpeg)) {   # fallback: ffmpeg on PATH (needs >= 8.1 for gfxcapture)
    $c = Get-Command ffmpeg.exe -ErrorAction SilentlyContinue
    if ($c) { $ffmpeg = $c.Source; $ffprobe = Join-Path (Split-Path $c.Source) 'ffprobe.exe' }
}
$taskName = 'WinCap-Host'
$result = [ordered]@{ ok = $false; command = $Command; exitCode = 0; messages = @() }

function Write-Note([string]$m) { $result.messages += $m; if (-not $Json) { Write-Host $m } }
function Exit-Wincap([int]$Code, [string]$Message) {
    if ($Message) { Write-Note $Message }
    $result.exitCode = $Code
    $result.ok = ($Code -eq 0)
    if ($Json) { $result | ConvertTo-Json -Depth 6 }
    exit $Code
}
function Write-JsonFile([string]$Path, $Object) {
    $tmp = "$Path.tmp"
    [IO.File]::WriteAllText($tmp, ($Object | ConvertTo-Json -Depth 6), (New-Object Text.UTF8Encoding $false))
    Move-Item -LiteralPath $tmp -Destination $Path -Force
}
function Get-DesktopSession {
    $e = Get-CimInstance Win32_Process -Filter "Name='explorer.exe'" | Where-Object { $_.SessionId -gt 0 } | Select-Object -First 1
    if ($e) { return [int]$e.SessionId } else { return $null }
}
function Test-Locked([int]$Session) { [bool](Get-Process LogonUI -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $Session }) }

function Install-HostTask {
    $hostScript = Join-Path $toolDir 'wincap-host.ps1'
    $me = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $action = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$hostScript`""
    $principal = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 4)
    Register-ScheduledTask -TaskName $taskName -Action $action -Principal $principal -Settings $settings -Force | Out-Null
    Write-Note "Scheduled task '$taskName' installed for $me (runs $hostScript in the desktop session)."
}

function Assert-Ready {
    if (-not (Test-Path -LiteralPath $ffmpeg)) { Exit-Wincap 6 "ffmpeg missing: $ffmpeg (see README, Install)." }
    $session = Get-DesktopSession
    if ($null -eq $session) { Exit-Wincap 6 'No interactive desktop session (nobody logged in): nothing to capture.' }
    if (-not (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue)) { Exit-Wincap 6 "Scheduled task '$taskName' is missing: run 'wincap install' once." }
    return $session
}

# Writes the job, starts the host task, waits until the host claims it. Returns the job id.
function Submit-Job([hashtable]$Job) {
    New-Item -ItemType Directory -Force $jobsDir | Out-Null
    $Job.id = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + ([guid]::NewGuid().ToString('N').Substring(0, 6))
    Write-JsonFile (Join-Path $jobsDir "$($Job.id).job.json") $Job
    $jobFile = Join-Path $jobsDir "$($Job.id).job.json"
    for ($attempt = 0; $attempt -lt 3; $attempt++) {
        Start-ScheduledTask -TaskName $taskName   # ignored if the host already runs: it polls the folder
        $deadline = (Get-Date).AddSeconds(10)
        while ((Get-Date) -lt $deadline) {
            if (-not (Test-Path -LiteralPath $jobFile)) { return $Job.id }
            Start-Sleep -Milliseconds 200
        }
    }
    Remove-Item -LiteralPath $jobFile -ErrorAction SilentlyContinue
    Exit-Wincap 5 "The host task '$taskName' did not pick up the job within 30 s."
}

function Wait-Result([string]$JobId, [double]$Seconds) {
    $file = Join-Path $jobsDir "$JobId.result.json"
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-Path -LiteralPath $file) {
            try { $r = Get-Content -LiteralPath $file -Raw | ConvertFrom-Json; Remove-Item -LiteralPath $file; return $r } catch { }
        }
        Start-Sleep -Milliseconds 250
    }
    return $null
}

function Get-VideoInfo([string]$Path) {
    $j = & $ffprobe -v error -select_streams v:0 -count_packets -show_entries stream=width,height,avg_frame_rate,nb_read_packets:format=duration,size -of json $Path | Out-String | ConvertFrom-Json
    $s = $j.streams[0]
    $fr = 0; if ($s.avg_frame_rate -match '^(\d+)/(\d+)$' -and [int]$Matches[2] -gt 0) { $fr = [math]::Round([double]$Matches[1] / [double]$Matches[2], 2) }
    [ordered]@{ width = [int]$s.width; height = [int]$s.height; frames = [int]$s.nb_read_packets; fps = $fr
        durationSec = [math]::Round([double]$j.format.duration, 2); sizeBytes = [int64]$j.format.size }
}

# Extracts N frames (timestamp burnt in) + one contact sheet. Returns @{ frames; sheet }.
function Export-Keyframes([string]$Video, [int]$N, [string]$How) {
    $info = Get-VideoInfo $Video
    $dir = Join-Path (Split-Path -Parent $Video) (([IO.Path]::GetFileNameWithoutExtension($Video)) + '_frames')
    if (Test-Path -LiteralPath $dir) { Remove-Item -LiteralPath $dir -Recurse -Force }
    New-Item -ItemType Directory -Force $dir | Out-Null
    $font = (Join-Path $env:WINDIR 'Fonts\arial.ttf') -replace '\\', '/' -replace ':', '\:'
    $label = "drawtext=fontfile='$font':text='%{pts\:hms}':x=10:y=10:fontsize=h/28:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=6"
    $w = [math]::Min($info.width, 1280)
    if ($How -eq 'scene') {
        $sel = "select='eq(n\,0)+gt(scene\,0.08)'"
        $vf = "$sel,scale=$($w):-2,$label"
        & $ffmpeg -hide_banner -loglevel error -y -i $Video -vf $vf -fps_mode vfr -frames:v $N -q:v 3 (Join-Path $dir 'frame_%02d.jpg')
    } else {
        $dur = [math]::Max($info.durationSec, 0.1)
        $i = 0
        for ($k = 0; $k -lt $N; $k++) {
            $t = [math]::Round($dur * ($k + 0.5) / $N, 3)
            $i++
            & $ffmpeg -hide_banner -loglevel error -y -ss $t -i $Video -vf "scale=$($w):-2,setpts=PTS+$t/TB,$label" -frames:v 1 -q:v 3 (Join-Path $dir ('frame_{0:D2}.jpg' -f $i))
        }
    }
    $frames = @(Get-ChildItem -LiteralPath $dir -Filter 'frame_*.jpg' | Sort-Object Name | ForEach-Object { $_.FullName })
    if ($How -eq 'scene' -and $frames.Count -lt $N) { Write-Note "Scene mode: only $($frames.Count) change(s) found (mostly static video); use -Mode uniform for evenly spaced frames." }
    $sheet = $null
    if ($frames.Count -gt 1) {
        $cols = [math]::Ceiling([math]::Sqrt($frames.Count)); $rows = [math]::Ceiling($frames.Count / $cols)
        $tw = [math]::Floor(1568 / $cols)
        $sheet = Join-Path $dir 'sheet.jpg'
        & $ffmpeg -hide_banner -loglevel error -y -i (Join-Path $dir 'frame_%02d.jpg') -vf "scale=$($tw):-2,tile=$($cols)x$($rows):padding=4" -frames:v 1 -q:v 3 $sheet
    }
    return [ordered]@{ frames = $frames; sheet = $sheet }
}

function New-CaptureJob([string]$Kind, [string]$Ext) {
    if (@($Window, $Process, $Region | Where-Object { $_ }).Count -gt 1) { Exit-Wincap 2 'Choose one target: -Window, -Process or -Region (or -Monitor / nothing = primary monitor).' }
    if (-not $Out) {
        New-Item -ItemType Directory -Force $capDir | Out-Null
        # purge old captures (7 days)
        Get-ChildItem -LiteralPath $capDir -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-7) } | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        $script:Out = Join-Path $capDir ('cap-{0:yyyyMMdd-HHmmss}.{1}' -f (Get-Date), $Ext)
    }
    $full = [IO.Path]::GetFullPath($(if ([IO.Path]::IsPathRooted($Out)) { $Out } else { Join-Path (Get-Location).Path $Out }))
    New-Item -ItemType Directory -Force (Split-Path -Parent $full) | Out-Null
    if (Test-Path -LiteralPath $full) { Remove-Item -LiteralPath $full -Force }
    return @{ kind = $Kind; target = @{ window = $Window; process = $Process; monitor = $Monitor; region = $Region }
        seconds = $Seconds; maxSeconds = [math]::Min($MaxSeconds, 14000); fps = $Fps; maxWidth = $MaxWidth; quality = $Quality
        cursor = (-not $NoCursor); encoder = $Encoder; out = $full; log = ($full + '.log') }
}

function Complete-Capture($r, [switch]$Continue) {   # -Continue: do not exit (stop of several captures)
    foreach ($k in 'id', 'source', 'encoder', 'log', 'stoppedByRequest', 'locked') { $result[$k] = $r.$k }
    if ($r.exitCode -ne 0) {
        $code = [int]$r.exitCode
        if ($code -eq 7 -and $r.locked) { $code = 3; $r.message = "The desktop is locked: $($r.message)" }
        if (Test-Path -LiteralPath $r.log) { $result.logTail = @(Get-Content -LiteralPath $r.log -Tail 8) }
        if ($Continue) { Write-Note "Capture $($r.id) failed: $($r.message)"; return }
        Exit-Wincap $code $r.message
    }
    $result.file = $r.out
    $result.files = @($result.files | Where-Object { $_ }) + $r.out
    if ($r.kind -ne 'shot') {
        # the host writes MPEG-TS (kill-safe); remux it to a plain MP4 (lossless, fast)
        & $ffmpeg -hide_banner -loglevel error -y -i $r.raw -c copy -movflags +faststart $r.out
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $r.out)) { if ($Continue) { Write-Note "Remux of $($r.raw) failed."; return }; Exit-Wincap 7 "Remux of $($r.raw) to MP4 failed." }
        Remove-Item -LiteralPath $r.raw -ErrorAction SilentlyContinue
        $info = Get-VideoInfo $r.out
        $result.capturedFrames = $info.frames
        # Windows.Graphics.Capture only sends a frame when the picture changes: a static window ends early.
        # Pad the tail (repeat the last picture) so the file lasts as long as the recording did.
        $wanted = if ($Seconds -gt 0 -and -not $r.stoppedByRequest) { $Seconds }
                  elseif ($r.stopAt -and $r.startedAt) { ([datetime]$r.stopAt - [datetime]$r.startedAt).TotalSeconds } else { 0 }
        $gap = [math]::Round($wanted - $info.durationSec, 2)
        if ($gap -gt 0.5) {
            $tmp = $r.out + '.pad.mp4'
            $vf = "fps=$Fps,tpad=stop_mode=clone:stop_duration=$gap"
            $enc = if ($r.encoder -eq 'h264_nvenc') { @('-c:v', 'h264_nvenc', '-preset', 'p4', '-rc', 'vbr', '-cq', "$Quality", '-b:v', '0') } else { @('-c:v', 'libx264', '-preset', 'veryfast', '-crf', "$Quality") }
            & $ffmpeg -hide_banner -loglevel error -y -i $r.out -vf $vf @enc -movflags +faststart $tmp
            if ($LASTEXITCODE -ne 0) { & $ffmpeg -hide_banner -loglevel error -y -i $r.out -vf $vf -c:v libx264 -preset veryfast -crf $Quality -movflags +faststart $tmp }
            if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $tmp)) {
                Move-Item -LiteralPath $tmp -Destination $r.out -Force
                $info = Get-VideoInfo $r.out
                Write-Note ("Static content: {0} distinct frame(s) captured, last picture held for {1} s." -f $result.capturedFrames, $gap)
            } else { Remove-Item -LiteralPath $tmp -ErrorAction SilentlyContinue; Write-Note 'Warning: could not pad the static tail.' }
        }
        foreach ($k in $info.Keys) { $result[$k] = $info[$k] }
        if ($Keyframes -gt 0) { $kf = Export-Keyframes $r.out $Keyframes $Mode; $result.keyframes = $kf.frames; $result.sheet = $kf.sheet }
        Remove-Item -LiteralPath $r.log -ErrorAction SilentlyContinue   # keep the log only on failure
        $result.log = $null
    } else {
        $result.sizeBytes = (Get-Item -LiteralPath $r.out).Length
        Remove-Item -LiteralPath $r.log -ErrorAction SilentlyContinue; $result.log = $null
    }
    if (-not $Json) {
        Write-Host "file: $($result.file)"
        if ($result.durationSec) { Write-Host ("{0}x{1}, {2} s, {3} frames ({6} captured), {4:N1} MB, encoder {5}" -f $result.width, $result.height, $result.durationSec, $result.frames, ($result.sizeBytes / 1MB), $result.encoder, $result.capturedFrames) }
        if ($result.sheet) { Write-Host "sheet: $($result.sheet)" }
        foreach ($f in @($result.keyframes)) { if ($f) { Write-Host "frame: $f" } }
    }
    if ($Continue) { return }
    Exit-Wincap 0 $null
}

# ---- main ----
switch ($Command.ToLowerInvariant()) {
    'install' {
        Install-HostTask
        Exit-Wincap 0 $null
    }
    'status' {
        $session = Get-DesktopSession
        $result.session = $session
        $result.locked = if ($null -ne $session) { Test-Locked $session } else { $null }
        $result.taskInstalled = [bool](Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue)
        $result.ffmpeg = if (Test-Path $ffmpeg) { ((& $ffmpeg -hide_banner -version | Select-Object -First 1) -split ' ')[2] } else { $null }
        $result.running = @(Get-ChildItem -LiteralPath $jobsDir -Filter '*.running.json' -ErrorAction SilentlyContinue | ForEach-Object { $_.Name -replace '\.running\.json$', '' })
        if (-not $Json) { Write-Host ("session={0} locked={1} task={2} ffmpeg={3} running={4}" -f $session, $result.locked, $result.taskInstalled, $result.ffmpeg, ($result.running -join ',')) }
        if ($null -eq $session) { Exit-Wincap 6 'No interactive desktop session.' }
        if (-not $result.taskInstalled) { Exit-Wincap 6 "Task '$taskName' missing: run 'wincap install'." }
        Exit-Wincap 0 $null
    }
    'windows' {
        $null = Assert-Ready
        $jid = Submit-Job @{ kind = 'windows' }
        $r = Wait-Result $jid 20
        if (-not $r) { Exit-Wincap 5 'No answer from the host.' }
        $result.locked = $r.locked; $result.foreground = $r.foreground; $result.monitors = $r.monitors; $result.windows = $r.windows
        if (-not $Json) {
            foreach ($m in @($r.monitors)) { Write-Host ("monitor #{0} {1} {2},{3} {4}x{5}{6}" -f $m.index, $m.device, $m.x, $m.y, $m.width, $m.height, $(if ($m.primary) { ' (primary)' })) }
            foreach ($w in @($r.windows)) { Write-Host ("{0,-22} pid {1,-6} {2}x{3}{4}  {5}" -f $w.process, $w.pid, $w.width, $w.height, $(if ($w.minimized) { ' (minimized)' }), $w.title) }
        }
        Exit-Wincap 0 $null
    }
    { $_ -in 'record', 'shot' } {
        $session = Assert-Ready
        if ($Command -eq 'record' -and $Seconds -le 0) { Exit-Wincap 2 "record needs -Seconds (or use 'start' / 'stop')." }
        $job = New-CaptureJob $Command.ToLowerInvariant() $(if ($Command -eq 'shot') { 'png' } else { 'mp4' })
        $jid = Submit-Job $job
        $wait = if ($TimeoutSec -gt 0) { $TimeoutSec } elseif ($Command -eq 'shot') { 30 } else { $Seconds + 45 }
        $r = Wait-Result $jid $wait
        if (-not $r) {
            New-Item -ItemType File -Force (Join-Path $jobsDir "$jid.stop") | Out-Null
            $r = Wait-Result $jid 20
            if (-not $r) { Exit-Wincap 5 "Capture $jid did not finish in time." }
        }
        Complete-Capture $r
    }
    'start' {
        $null = Assert-Ready
        $Seconds = 0
        $job = New-CaptureJob 'record' 'mp4'
        $jid = Submit-Job $job
        # the host answers at once only on failure (target not found...)
        $r = Wait-Result $jid 1.5
        if ($r) { Complete-Capture $r }
        $result.id = $jid; $result.file = $job.out; $result.maxSeconds = $job.maxSeconds
        if (-not $Json) { Write-Host "recording: id $jid -> $($job.out) (stop with: wincap stop -Id $jid; auto-stop after $($job.maxSeconds) s)" }
        Exit-Wincap 0 $null
    }
    'stop' {
        $ids = if ($Id) { @($Id) } else { @(Get-ChildItem -LiteralPath $jobsDir -Filter '*.running.json' -ErrorAction SilentlyContinue | ForEach-Object { $_.Name -replace '\.running\.json$', '' }) }
        if ($ids.Count -eq 0) { Exit-Wincap 4 'No running capture.' }
        foreach ($i in $ids) { New-Item -ItemType File -Force (Join-Path $jobsDir "$i.stop") | Out-Null }
        $done = @()
        foreach ($i in $ids) {
            $r = Wait-Result $i 30
            if (-not $r) { Exit-Wincap 5 "Capture $i did not stop within 30 s." }
            $done += $r
        }
        for ($k = 0; $k -lt $done.Count - 1; $k++) { Complete-Capture $done[$k] -Continue }
        Complete-Capture $done[-1]
    }
    'frames' {
        if (-not $In -or -not (Test-Path -LiteralPath $In)) { Exit-Wincap 2 'frames needs -In <existing video file>.' }
        $kf = Export-Keyframes ([IO.Path]::GetFullPath($In)) $Count $Mode
        $result.keyframes = $kf.frames; $result.sheet = $kf.sheet
        if (-not $Json) { if ($kf.sheet) { Write-Host "sheet: $($kf.sheet)" }; $kf.frames | ForEach-Object { Write-Host "frame: $_" } }
        Exit-Wincap 0 $null
    }
    default {
        Get-Help $MyInvocation.MyCommand.Path -Full | Out-String | Write-Host
        Exit-Wincap $(if ($Command -eq 'help') { 0 } else { 2 }) $null
    }
}
