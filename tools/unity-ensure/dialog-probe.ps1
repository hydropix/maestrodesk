# Runs INSIDE the interactive desktop session (started by the scheduled task "Unity-Dialog-Probe").
# Read-only: lists the windows of every Unity.exe of this session, finds modal dialogs, reads their title,
# text and button labels, and captures them to PNG. It never clicks, types, focuses or closes anything.
# Input : requests\dialog.json        {"id":"...","outDir":"C:\\..."}
# Output: requests\dialog.result.json (written atomically, carries the same id)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$requestFile = Join-Path $root 'requests\dialog.json'
$resultFile = Join-Path $root 'requests\dialog.result.json'
$result = [ordered]@{ id = $null; ok = $false; session = (Get-Process -Id $PID).SessionId; locked = $null; idleSeconds = $null; editors = @(); error = $null }

Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Text;

public static class UnityDialogProbe
{
    public delegate bool EnumProc(IntPtr hwnd, IntPtr lParam);
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)] struct LASTINPUTINFO { public uint cbSize; public uint dwTime; }

    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc cb, IntPtr lParam);
    [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr parent, EnumProc cb, IntPtr lParam);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern bool IsWindowEnabled(IntPtr hwnd);
    [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr hwnd, uint cmd);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr hwnd, StringBuilder sb, int max);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr hwnd, StringBuilder sb, int max);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, EntryPoint = "SendMessageTimeoutW")]
    static extern IntPtr SendMessageTimeoutText(IntPtr hwnd, uint msg, IntPtr wParam, StringBuilder lParam, uint flags, uint timeout, out IntPtr result);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hwnd, out RECT rect);
    [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr hwnd, IntPtr hdc, uint flags);
    [DllImport("user32.dll")] static extern bool GetLastInputInfo(ref LASTINPUTINFO info);
    [DllImport("user32.dll")] static extern IntPtr OpenInputDesktop(uint flags, bool inherit, uint access);
    [DllImport("user32.dll")] static extern bool CloseDesktop(IntPtr desk);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern bool GetUserObjectInformation(IntPtr obj, int index, StringBuilder info, int length, out int needed);

    public static List<IntPtr> TopWindows(uint pid)
    {
        var list = new List<IntPtr>();
        EnumWindows((h, l) => { uint p; GetWindowThreadProcessId(h, out p); if (p == pid) list.Add(h); return true; }, IntPtr.Zero);
        return list;
    }

    public static List<IntPtr> Children(IntPtr parent)
    {
        var list = new List<IntPtr>();
        EnumChildWindows(parent, (h, l) => { list.Add(h); return true; }, IntPtr.Zero);
        return list;
    }

    public static IntPtr Owner(IntPtr hwnd) { return GetWindow(hwnd, 4); }   // GW_OWNER

    public static string ClassOf(IntPtr hwnd) { var sb = new StringBuilder(256); GetClassName(hwnd, sb, sb.Capacity); return sb.ToString(); }

    // Caption of a top-level window: read by the system without sending a message, safe on a hung thread.
    public static string Caption(IntPtr hwnd) { var sb = new StringBuilder(1024); GetWindowText(hwnd, sb, sb.Capacity); return sb.ToString(); }

    // Text of a control of another process: WM_GETTEXT with a 1.5 s timeout, abandoned if the thread is hung.
    public static string ControlText(IntPtr hwnd)
    {
        var sb = new StringBuilder(8192);
        IntPtr res;
        IntPtr ok = SendMessageTimeoutText(hwnd, 0x000D, (IntPtr)sb.Capacity, sb, 0x0002, 1500, out res);   // WM_GETTEXT, SMTO_ABORTIFHUNG
        return ok == IntPtr.Zero ? null : sb.ToString();
    }

    public static bool Capture(IntPtr hwnd, string path)
    {
        RECT r;
        if (!GetWindowRect(hwnd, out r)) return false;
        int w = r.Right - r.Left, h = r.Bottom - r.Top;
        if (w <= 0 || h <= 0 || w > 10000 || h > 10000) return false;
        using (var bmp = new Bitmap(w, h, PixelFormat.Format32bppArgb))
        {
            bool ok;
            using (var g = Graphics.FromImage(bmp))
            {
                IntPtr hdc = g.GetHdc();
                try { ok = PrintWindow(hwnd, hdc, 2); }   // PW_RENDERFULLCONTENT
                finally { g.ReleaseHdc(hdc); }
            }
            if (!ok) return false;
            bmp.Save(path, ImageFormat.Png);
        }
        return true;
    }

    public static double IdleSeconds()
    {
        var info = new LASTINPUTINFO(); info.cbSize = (uint)Marshal.SizeOf(info);
        if (!GetLastInputInfo(ref info)) return -1;
        return ((uint)Environment.TickCount - info.dwTime) / 1000.0;
    }

    // Locked when the input desktop cannot be opened or is not "Default" (Winlogon / secure desktop).
    public static bool IsLocked()
    {
        IntPtr desk = OpenInputDesktop(0, false, 0x0001);   // DESKTOP_READOBJECTS
        if (desk == IntPtr.Zero) return true;
        try
        {
            var sb = new StringBuilder(256); int needed;
            if (!GetUserObjectInformation(desk, 2, sb, sb.Capacity * 2, out needed)) return false;   // UOI_NAME
            return !string.Equals(sb.ToString(), "Default", StringComparison.OrdinalIgnoreCase);
        }
        finally { CloseDesktop(desk); }
    }
}
'@

function Get-UiaTexts([IntPtr]$Hwnd) {
    # Fallback for dialogs drawn without native child controls (Unity IMGUI modals): names exposed to UI Automation.
    $texts = @(); $buttons = @()
    try {
        Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
        $element = [System.Windows.Automation.AutomationElement]::FromHandle($Hwnd)
        foreach ($child in $element.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)) {
            $name = [string]$child.Current.Name
            if (-not $name) { continue }
            if ($child.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button) { $buttons += $name } else { $texts += $name }
        }
    }
    catch { }
    return @{ texts = $texts; buttons = $buttons }
}

try {
    $request = Get-Content -LiteralPath $requestFile -Raw | ConvertFrom-Json
    $result.id = [string]$request.id
    $outDir = [string]$request.outDir
    if (-not $outDir -or -not [IO.Path]::IsPathRooted($outDir)) { $outDir = Join-Path $root 'requests\captures' }
    New-Item -ItemType Directory -Force $outDir | Out-Null
    $mySession = (Get-Process -Id $PID).SessionId
    # LogonUI.exe runs in the session only while the lock screen is up; the input-desktop check misses that case.
    $result.locked = [bool](Get-Process -Name LogonUI -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $mySession }) -or [UnityDialogProbe]::IsLocked()
    $result.idleSeconds = [Math]::Round([UnityDialogProbe]::IdleSeconds(), 1)
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'

    foreach ($process in (Get-Process -Name Unity -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $mySession })) {
        $windows = @()
        foreach ($h in [UnityDialogProbe]::TopWindows([uint32]$process.Id)) {
            if (-not [UnityDialogProbe]::IsWindowVisible($h)) { continue }
            $rect = New-Object UnityDialogProbe+RECT
            [void][UnityDialogProbe]::GetWindowRect($h, [ref]$rect)
            $windows += [pscustomobject]@{
                Hwnd = $h; Class = [UnityDialogProbe]::ClassOf($h); Title = [UnityDialogProbe]::Caption($h)
                Enabled = [UnityDialogProbe]::IsWindowEnabled($h); Owner = [UnityDialogProbe]::Owner($h)
                Width = $rect.Right - $rect.Left; Height = $rect.Bottom - $rect.Top
            }
        }
        # Main window: the Unity container whose caption carries the project, else the largest container.
        $main = $windows | Where-Object { $_.Class -eq 'UnityContainerWndClass' -and $_.Title -match ' - Unity ' } | Select-Object -First 1
        if (-not $main) { $main = $windows | Where-Object { $_.Class -eq 'UnityContainerWndClass' } | Sort-Object { $_.Width * $_.Height } -Descending | Select-Object -First 1 }
        $mainDisabled = [bool]($main -and -not $main.Enabled)

        $dialogs = @()
        foreach ($w in $windows) {
            if ($main -and $w.Hwnd -eq $main.Hwnd) { continue }
            if ($w.Width -lt 80 -or $w.Height -lt 40) { continue }   # tooltips, drag handles
            $isNative = $w.Class -eq '#32770'
            $ownedWhileBlocked = $mainDisabled -and $w.Enabled -and $w.Owner -ne [IntPtr]::Zero
            if (-not ($isNative -or $ownedWhileBlocked)) { continue }
            $texts = @(); $buttons = @(); $hasProgress = $false
            foreach ($c in [UnityDialogProbe]::Children($w.Hwnd)) {
                if (-not [UnityDialogProbe]::IsWindowVisible($c)) { continue }
                $class = [UnityDialogProbe]::ClassOf($c)
                if ($class -eq 'msctls_progress32') { $hasProgress = $true; continue }
                $text = [UnityDialogProbe]::ControlText($c)
                if (-not $text) { continue }
                $text = $text.Trim()
                if (-not $text) { continue }
                if ($class -eq 'Button') { $buttons += ($text -replace '&', '') } else { $texts += $text }
            }
            $source = 'win32'
            if ($texts.Count -eq 0 -and $buttons.Count -eq 0) {
                $uia = Get-UiaTexts $w.Hwnd
                $texts = @($uia.texts); $buttons = @($uia.buttons); $source = 'uia'
            }
            $kind = 'dialog'
            if ($hasProgress -or ($buttons.Count -le 1 -and $w.Title -match '(?i)hold on|importing|compiling|reloading|progress|busy')) { $kind = 'progress' }
            $png = Join-Path $outDir ("unity-dialog-{0}-{1}-{2}.png" -f $stamp, $process.Id, $w.Hwnd.ToInt64())
            $captured = $false
            try { $captured = [UnityDialogProbe]::Capture($w.Hwnd, $png) } catch { }
            $dialogs += [ordered]@{
                title = $w.Title; class = $w.Class; kind = $kind; message = ($texts -join "`n"); buttons = $buttons
                textSource = $source; enabled = $w.Enabled; width = $w.Width; height = $w.Height
                png = $(if ($captured) { $png } else { $null })
            }
        }
        $result.editors += [ordered]@{
            pid = $process.Id
            mainTitle = $(if ($main) { $main.Title } else { $null })
            mainEnabled = $(if ($main) { [bool]$main.Enabled } else { $null })
            # A progress bar also disables the main window: that is busy, not blocked.
            blocked = [bool](($dialogs | Where-Object { $_.kind -eq 'dialog' }) -or ($mainDisabled -and -not ($dialogs | Where-Object { $_.kind -eq 'progress' })))
            dialogs = $dialogs
            windows = @($windows | ForEach-Object { [ordered]@{ class = $_.Class; title = $_.Title; enabled = [bool]$_.Enabled; owned = ($_.Owner -ne [IntPtr]::Zero); width = $_.Width; height = $_.Height } })
        }
    }
    $result.ok = $true
}
catch { $result.error = $_.Exception.Message }

$temp = "$resultFile.tmp"
$result | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $temp -Encoding UTF8
Move-Item -LiteralPath $temp -Destination $resultFile -Force
