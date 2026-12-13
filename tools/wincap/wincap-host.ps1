<#
  wincap host: runs in the logged-in user's desktop session (scheduled task "WinCap-Host", interactive token,
  started through conhost --headless so no window appears). It picks up jobs\*.job.json written by wincap.ps1
  (which runs over SSH in session 0 and cannot see the desktop), runs ffmpeg there, and writes jobs\<id>.result.json.
  Never touches, focuses or moves any window. Exits after a few idle seconds.
#>
$ErrorActionPreference = 'Stop'
$toolDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$jobsDir = Join-Path $toolDir 'jobs'
$ffmpeg = Join-Path $toolDir 'ffmpeg\ffmpeg.exe'
if (-not (Test-Path -LiteralPath $ffmpeg)) { $ffmpeg = (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue).Source }   # fallback: PATH (needs >= 8.1)
$hostLog = Join-Path $jobsDir 'host.log'
New-Item -ItemType Directory -Force $jobsDir | Out-Null
if ((Test-Path -LiteralPath $hostLog) -and (Get-Item -LiteralPath $hostLog).Length -gt 1MB) { Remove-Item -LiteralPath $hostLog -Force }

function Write-HostLog([string]$m) {
    try { Add-Content -LiteralPath $hostLog -Value ("{0:yyyy-MM-dd HH:mm:ss} [{1}] {2}" -f (Get-Date), $PID, $m) -Encoding utf8 } catch { }
}

function Write-JsonFile([string]$Path, $Object) {
    $tmp = "$Path.tmp"
    [IO.File]::WriteAllText($tmp, ($Object | ConvertTo-Json -Depth 6), (New-Object Text.UTF8Encoding $false))
    Move-Item -LiteralPath $tmp -Destination $Path -Force
}

Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
public static class WcNative {
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    public struct MONITORINFOEX { public int cbSize; public RECT rcMonitor; public RECT rcWork; public uint dwFlags;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string szDevice; }
    public delegate bool EnumWindowsProc(IntPtr h, IntPtr l);
    public delegate bool MonitorEnumProc(IntPtr m, IntPtr dc, IntPtr r, IntPtr l);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc cb, IntPtr l);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern IntPtr GetWindow(IntPtr h, uint cmd);
    [DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr h, int idx);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    [DllImport("user32.dll")] public static extern IntPtr MonitorFromWindow(IntPtr h, uint flags);
    [DllImport("user32.dll")] public static extern bool EnumDisplayMonitors(IntPtr dc, IntPtr clip, MonitorEnumProc cb, IntPtr l);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern bool GetMonitorInfo(IntPtr m, ref MONITORINFOEX mi);
    [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr ctx);
    [DllImport("dwmapi.dll")] public static extern int DwmGetWindowAttribute(IntPtr h, int attr, out RECT r, int size);
    [DllImport("dwmapi.dll")] public static extern int DwmGetWindowAttribute(IntPtr h, int attr, out int v, int size);

    public static List<IntPtr> TopWindows() {
        var list = new List<IntPtr>();
        EnumWindows((h, l) => {
            if (!IsWindowVisible(h)) return true;
            if (GetWindow(h, 4) != IntPtr.Zero) return true;                  // owned window (dialog, popup)
            if ((GetWindowLong(h, -20) & 0x80) != 0) return true;            // WS_EX_TOOLWINDOW
            int cloaked; DwmGetWindowAttribute(h, 14, out cloaked, 4);       // DWMWA_CLOAKED (other virtual desktop, UWP shell)
            if (cloaked != 0) return true;
            list.Add(h); return true; }, IntPtr.Zero);
        return list;
    }
    public static string Title(IntPtr h) { var sb = new StringBuilder(512); GetWindowText(h, sb, 512); return sb.ToString(); }
    public static uint Pid(IntPtr h) { uint p; GetWindowThreadProcessId(h, out p); return p; }
    public static RECT Bounds(IntPtr h) { RECT r; DwmGetWindowAttribute(h, 9, out r, 16); return r; }   // DWMWA_EXTENDED_FRAME_BOUNDS
    public static List<IntPtr> Monitors() {
        var list = new List<IntPtr>();
        EnumDisplayMonitors(IntPtr.Zero, IntPtr.Zero, (m, dc, r, l) => { list.Add(m); return true; }, IntPtr.Zero);
        return list;
    }
    public static MONITORINFOEX Info(IntPtr m) { var mi = new MONITORINFOEX(); mi.cbSize = Marshal.SizeOf(mi); GetMonitorInfo(m, ref mi); return mi; }
}
'@
try { [void][WcNative]::SetProcessDpiAwarenessContext([IntPtr](-4)) } catch { }   # per-monitor v2: physical pixels

function Get-Monitors {
    $i = 0
    foreach ($m in [WcNative]::Monitors()) {
        $mi = [WcNative]::Info($m)
        [ordered]@{ index = $i; handle = $m.ToInt64(); device = $mi.szDevice; primary = (($mi.dwFlags -band 1) -ne 0)
            x = $mi.rcMonitor.Left; y = $mi.rcMonitor.Top
            width = $mi.rcMonitor.Right - $mi.rcMonitor.Left; height = $mi.rcMonitor.Bottom - $mi.rcMonitor.Top }
        $i++
    }
}

function Get-Windows {
    $procs = @{}
    foreach ($p in Get-Process) { $procs[[int]$p.Id] = $p.ProcessName }
    foreach ($h in [WcNative]::TopWindows()) {
        $title = [WcNative]::Title($h)
        if (-not $title) { continue }
        $r = [WcNative]::Bounds($h)
        $wpid = [int][WcNative]::Pid($h)
        [ordered]@{ hwnd = $h.ToInt64(); title = $title; process = $procs[$wpid]; pid = $wpid
            minimized = [WcNative]::IsIconic($h)
            x = $r.Left; y = $r.Top; width = $r.Right - $r.Left; height = $r.Bottom - $r.Top }
    }
}

function Test-Locked {
    $s = (Get-Process -Id $PID).SessionId
    return [bool](Get-Process LogonUI -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $s })
}

# Resolve the capture source into a gfxcapture option string (+ description). Throws "4|message" if not found.
function Resolve-Source($job) {
    $t = $job.target
    $crop = ''
    if ($t.window -or $t.process) {
        $all = @(Get-Windows)
        $hits = @($all | Where-Object {
            (-not $t.window -or $_.title -match $t.window) -and
            (-not $t.process -or $_.process -ieq ($t.process -replace '\.exe$', '') -or [string]$_.pid -eq [string]$t.process) })
        if ($hits.Count -eq 0) { throw "4|No visible window matches (window='$($t.window)', process='$($t.process)'). Run 'wincap windows' for the list." }
        $usable = @($hits | Where-Object { -not $_.minimized })
        if ($usable.Count -eq 0) { throw "4|The matching window '$($hits[0].title)' is minimized: it cannot be captured (wincap never restores windows)." }
        $w = $usable | Sort-Object { $_.width * $_.height } -Descending | Select-Object -First 1
        return @{ opts = "hwnd=$($w.hwnd)"; desc = [ordered]@{ kind = 'window'; title = $w.title; process = $w.process; pid = $w.pid; hwnd = $w.hwnd; width = $w.width; height = $w.height; matches = $hits.Count } }
    }
    $mons = @(Get-Monitors)
    if ($t.region) {
        $r = @($t.region -split '[,x ]+' | ForEach-Object { [int]$_ })
        if ($r.Count -ne 4 -or $r[2] -le 0 -or $r[3] -le 0) { throw "2|Bad region '$($t.region)': expected x,y,width,height (desktop pixels)." }
        $m = $mons | Where-Object { $r[0] -ge $_.x -and $r[1] -ge $_.y -and ($r[0] + $r[2]) -le ($_.x + $_.width) -and ($r[1] + $r[3]) -le ($_.y + $_.height) } | Select-Object -First 1
        if (-not $m) { throw "2|Region $($t.region) is not inside a single monitor. Monitors: " + (($mons | ForEach-Object { "#$($_.index) $($_.x),$($_.y) $($_.width)x$($_.height)" }) -join '; ') }
        $l = $r[0] - $m.x; $tp = $r[1] - $m.y
        $crop = ":crop_left=${l}:crop_top=${tp}:crop_right=$($m.width - $l - $r[2]):crop_bottom=$($m.height - $tp - $r[3])"
        return @{ opts = "hmonitor=$($m.handle)$crop"; desc = [ordered]@{ kind = 'region'; monitor = $m.index; device = $m.device; x = $r[0]; y = $r[1]; width = $r[2]; height = $r[3] } }
    }
    if ($null -ne $t.monitor -and [int]$t.monitor -ge 0) {
        $m = $mons | Where-Object { $_.index -eq [int]$t.monitor } | Select-Object -First 1
        if (-not $m) { throw "4|No monitor #$($t.monitor). Monitors: " + (($mons | ForEach-Object { "#$($_.index) $($_.device) $($_.width)x$($_.height)" }) -join '; ') }
    } else { $m = $mons | Where-Object { $_.primary } | Select-Object -First 1 }
    return @{ opts = "hmonitor=$($m.handle)"; desc = [ordered]@{ kind = 'monitor'; monitor = $m.index; device = $m.device; x = $m.x; y = $m.y; width = $m.width; height = $m.height } }
}

function Get-EncoderArgs([string]$enc, [int]$q) {
    switch ($enc) {
        'h264_nvenc' { "-c:v h264_nvenc -preset p4 -tune ll -zerolatency 1 -delay 0 -rc vbr -cq $q -b:v 0" }
        'h264_amf'   { "-c:v h264_amf -quality speed -rc cqp -qp_i $q -qp_p $q" }
        'h264_qsv'   { "-c:v h264_qsv -preset veryfast -global_quality $q" }
        default      { "-c:v libx264 -preset veryfast -tune zerolatency -crf $q" }
    }
}

# a video is first written as MPEG-TS next to the requested file (kill-safe); wincap.ps1 remuxes it to MP4
function Get-OutPath($job) { if ($job.kind -eq 'shot') { $job.out } else { $job.out + '.part.ts' } }

function Start-Capture($job, $src, [string]$encoder) {
    $cursor = if ($job.cursor) { 1 } else { 0 }
    $fps = [int]$job.fps
    $vf = "gfxcapture=$($src.opts):capture_cursor=${cursor}:max_framerate=$fps,hwdownload,format=bgra"
    if ($job.kind -eq 'shot') {
        $vf += ",format=rgb24"
        $outArgs = "-frames:v 1 -update 1"
    } else {
        $mw = [int]$job.maxWidth
        $vf += ",scale='trunc(min(iw,$mw)/2)*2':-2:flags=bicubic,format=yuv420p"
        # Windows.Graphics.Capture only delivers a frame when the content changes and gfxcapture never repeats one,
        # so: no fps filter (it would wait forever on a static window); frames keep their real capture time
        # (variable frame rate); -t ends a moving capture on time, and for a static one the host sends 'q' then
        # kills ffmpeg (which ignores 'q' while it waits for a frame). Zero-latency encoder + MPEG-TS + flush per
        # packet: every frame is on disk at once, so a killed ffmpeg still leaves a valid file. wincap.ps1 then
        # remuxes it to MP4 and pads a static tail.
        $limit = if ($job.seconds -gt 0) { [double]$job.seconds } else { [double]$job.maxSeconds }
        $outArgs = "-t $limit -fps_mode passthrough $(Get-EncoderArgs $encoder ([int]$job.quality)) -flush_packets 1 -f mpegts"
    }
    $logEsc = ($job.log -replace '\\', '/') -replace ':', '\:'
    $psi = New-Object Diagnostics.ProcessStartInfo
    $psi.FileName = $ffmpeg
    $psi.Arguments = "-hide_banner -stats_period 1 -y -filter_complex `"$vf`" $outArgs `"$(Get-OutPath $job)`""
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.CreateNoWindow = $true
    $psi.EnvironmentVariables['FFREPORT'] = "file=${logEsc}:level=32"
    Write-HostLog "job $($job.id): ffmpeg $($psi.Arguments)"
    return [Diagnostics.Process]::Start($psi)
}

function Complete-Job($state, [int]$code, [string]$message) {
    $job = $state.job
    $res = [ordered]@{ id = $job.id; kind = $job.kind; exitCode = $code; ok = ($code -eq 0); message = $message
        out = $job.out; raw = (Get-OutPath $job); log = $job.log; source = $state.src.desc; encoder = $state.encoder; locked = (Test-Locked)
        startedAt = if ($state.started) { $state.started.ToString('o') } else { $null }; endedAt = (Get-Date).ToString('o')
        stoppedByRequest = ($state.stopReason -eq 'request'); stopAt = if ($state.stopAt) { $state.stopAt.ToString('o') } else { $null }; ffmpegExit = $state.ffExit }
    Write-JsonFile (Join-Path $jobsDir "$($job.id).result.json") $res
    Remove-Item -LiteralPath (Join-Path $jobsDir "$($job.id).running.json"), (Join-Path $jobsDir "$($job.id).stop") -ErrorAction SilentlyContinue
    Write-HostLog "job $($job.id): done code=$code $message"
}

$active = @{}
$idleSince = Get-Date
Write-HostLog 'host start'
while ($true) {
    foreach ($f in @(Get-ChildItem -LiteralPath $jobsDir -Filter '*.job.json' -ErrorAction SilentlyContinue)) {
        $running = $f.FullName -replace '\.job\.json$', '.running.json'
        try { Move-Item -LiteralPath $f.FullName -Destination $running -ErrorAction Stop } catch { continue }   # claim
        try { $job = Get-Content -LiteralPath $running -Raw | ConvertFrom-Json } catch { Write-HostLog "bad job file $($f.Name)"; continue }
        $state = @{ job = $job; src = $null; encoder = $null; encoders = @(); proc = $null; started = $null; stopRequested = $false; stopReason = $null; stopAt = $null; ffExit = $null }
        try {
            if ($job.kind -eq 'windows') {
                Write-JsonFile (Join-Path $jobsDir "$($job.id).result.json") ([ordered]@{ id = $job.id; kind = 'windows'; exitCode = 0; ok = $true
                    locked = (Test-Locked); foreground = [WcNative]::Title([WcNative]::GetForegroundWindow()); monitors = @(Get-Monitors); windows = @(Get-Windows) })
                Remove-Item -LiteralPath $running -ErrorAction SilentlyContinue
                continue
            }
            $state.src = Resolve-Source $job
            $state.encoders = [string[]]$(if ($job.kind -eq 'shot') { 'png' } elseif ($job.encoder -and $job.encoder -ne 'auto') { [string]$job.encoder } else { 'h264_nvenc', 'h264_amf', 'h264_qsv', 'libx264' })
            $state.encoder = $state.encoders[0]
            $state.proc = Start-Capture $job $state.src $state.encoder
            $state.started = Get-Date
            $active[$job.id] = $state
        } catch {
            $msg = $_.Exception.Message; $code = 7
            if ($msg -match '^(\d)\|(.*)$') { $code = [int]$Matches[1]; $msg = $Matches[2] }
            Complete-Job $state $code $msg
        }
    }

    foreach ($id in @($active.Keys)) {
        $s = $active[$id]
        $reason = $null
        if (Test-Path -LiteralPath (Join-Path $jobsDir "$id.stop")) { $reason = 'request' }
        elseif ($s.job.kind -eq 'shot') {
            # one frame written: ffmpeg may still wait on the capture source, so end it
            if ((Test-Path -LiteralPath $s.job.out) -and (Get-Item -LiteralPath $s.job.out).Length -gt 0 -and ((Get-Date) - (Get-Item -LiteralPath $s.job.out).LastWriteTime).TotalSeconds -gt 0.5) { $reason = 'done' }
            elseif (((Get-Date) - $s.started).TotalSeconds -gt 20) { $reason = 'deadline' }
        } else {
            $limit = if ($s.job.seconds -gt 0) { [double]$s.job.seconds } else { [double]$s.job.maxSeconds }
            if (((Get-Date) - $s.started).TotalSeconds -ge $limit + 1) { $reason = 'deadline' }   # ffmpeg's own -t normally ends it first
        }
        if ($reason -and -not $s.stopRequested) {
            $s.stopRequested = $true; $s.stopReason = $reason; $s.stopAt = Get-Date
            try { $s.proc.StandardInput.Write('q'); $s.proc.StandardInput.Flush() } catch { }
        }
        if ($s.stopRequested -and -not $s.proc.HasExited -and ((Get-Date) - $s.stopAt).TotalSeconds -gt 3) { try { $s.proc.Kill(); Write-HostLog "job ${id}: ffmpeg killed 3 s after 'q' (static source)" } catch { } }
        if (-not $s.proc.HasExited) { continue }
        $s.ffExit = $s.proc.ExitCode
        $ran = ((Get-Date) - $s.started).TotalSeconds
        $outPath = Get-OutPath $s.job
        $hasFile = (Test-Path -LiteralPath $outPath) -and ((Get-Item -LiteralPath $outPath).Length -gt 0)
        $idx = [array]::IndexOf($s.encoders, $s.encoder)
        if (-not $hasFile -and $ran -lt 8 -and $idx -lt $s.encoders.Count - 1 -and $s.stopReason -ne 'request') {
            # encoder not available on this GPU: retry with the next one
            $s.encoder = $s.encoders[$idx + 1]
            Write-HostLog "job ${id}: retry with $($s.encoder)"
            $s.proc = Start-Capture $s.job $s.src $s.encoder
            $s.started = Get-Date; $s.stopRequested = $false; $s.stopReason = $null
            continue
        }
        $active.Remove($id)
        if ($hasFile) { Complete-Job $s 0 '' }
        elseif ($s.stopReason) { Complete-Job $s 7 "No frame received from the capture source (window on another virtual desktop, protected content, or desktop locked?)." }
        else { Complete-Job $s 7 "ffmpeg exited with code $($s.ffExit) and wrote no file (see log)." }
    }

    if ($active.Count -gt 0 -or @(Get-ChildItem -LiteralPath $jobsDir -Filter '*.job.json' -ErrorAction SilentlyContinue).Count -gt 0) { $idleSince = Get-Date }
    elseif (((Get-Date) - $idleSince).TotalSeconds -gt 6) { break }
    Start-Sleep -Milliseconds 200
}
Write-HostLog 'host exit'
