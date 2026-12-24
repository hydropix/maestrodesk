# Runs INSIDE the interactive desktop session (started by the scheduled task "Unity-Dialog-Probe").
# Lists the windows of every Unity.exe of this session, finds modal dialogs, reads their title, text and buttons
# (Win32 controls, UI Automation, then OCR of the capture for Unity's UI Toolkit windows) and captures them to PNG.
# act = "none" (default): read-only, never clicks, types, focuses or closes anything.
# act = "neutral": closes every blocking dialog (neutral button, else WM_CLOSE, else Escape; never a neverClick
#                  button); then probes again (chained dialogs), at most 4 rounds.
#                  Only on the editors listed in pids (those of the asked project): without a list, read-only.
# Input : requests\dialog.json        {"id":"...","outDir":"C:\\...","act":"none|neutral","rules":"C:\\...json","pids":[123]}
#         pids: the only processes looked at (an empty list = none); key absent = every editor, never acted on.
# Output: requests\dialog.result.json (written atomically, carries the same id)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$requestFile = Join-Path $root 'requests\dialog.json'
$resultFile = Join-Path $root 'requests\dialog.result.json'
$result = [ordered]@{ id = $null; ok = $false; session = (Get-Process -Id $PID).SessionId; locked = $null; idleSeconds = $null; act = 'none'; acted = @(); editors = @(); error = $null }

Add-Type -ReferencedAssemblies System.Drawing -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Text;

public static class UnityDialogProbe
{
    public delegate bool EnumProc(IntPtr hwnd, IntPtr lParam);
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)] struct LASTINPUTINFO { public uint cbSize; public uint dwTime; }

    [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr value);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc cb, IntPtr lParam);
    [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr parent, EnumProc cb, IntPtr lParam);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern bool IsWindowEnabled(IntPtr hwnd);
    [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr hwnd, uint cmd);
    [DllImport("user32.dll")] public static extern int GetDlgCtrlID(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hwnd, uint msg, IntPtr wParam, IntPtr lParam);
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

    // Per-monitor DPI aware: without it, window rectangles are scaled down and captures come out cropped.
    public static void DpiAware() { try { SetProcessDpiAwarenessContext((IntPtr)(-4)); } catch { } }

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

    // Button of a dialog: WM_COMMAND/BN_CLICKED posted to the dialog, as the button itself would. No focus, no mouse.
    public static bool ClickButton(IntPtr dialog, IntPtr button)
    {
        int id = GetDlgCtrlID(button);
        return PostMessage(dialog, 0x0111, (IntPtr)(id & 0xFFFF), button);   // WM_COMMAND, BN_CLICKED = 0
    }

    // Same as the title-bar X: Unity answers it with the dialog's cancel choice.
    public static bool Close(IntPtr hwnd) { return PostMessage(hwnd, 0x0010, IntPtr.Zero, IntPtr.Zero); }   // WM_CLOSE

    // Escape: IDCANCEL command (what a dialog box does on Esc) plus the key messages, for dialogs that read the key.
    public static bool Escape(IntPtr hwnd)
    {
        bool a = PostMessage(hwnd, 0x0111, (IntPtr)2, IntPtr.Zero);   // WM_COMMAND, IDCANCEL
        PostMessage(hwnd, 0x0100, (IntPtr)0x1B, IntPtr.Zero);          // WM_KEYDOWN VK_ESCAPE
        PostMessage(hwnd, 0x0101, (IntPtr)0x1B, IntPtr.Zero);          // WM_KEYUP
        return a;
    }

    static bool IsBlank(Bitmap bmp)
    {
        int step = Math.Max(1, Math.Min(bmp.Width, bmp.Height) / 40);
        int first = bmp.GetPixel(0, 0).ToArgb();
        for (int y = 0; y < bmp.Height; y += step)
            for (int x = 0; x < bmp.Width; x += step)
                if (bmp.GetPixel(x, y).ToArgb() != first) return false;
        return true;
    }

    // PrintWindow first (works behind other windows and on a locked screen); screen copy when it comes back blank.
    public static string Capture(IntPtr hwnd, string path)
    {
        RECT r;
        if (!GetWindowRect(hwnd, out r)) return null;
        int w = r.Right - r.Left, h = r.Bottom - r.Top;
        if (w <= 0 || h <= 0 || w > 10000 || h > 10000) return null;
        using (var bmp = new Bitmap(w, h, PixelFormat.Format32bppArgb))
        {
            bool ok;
            using (var g = Graphics.FromImage(bmp))
            {
                IntPtr hdc = g.GetHdc();
                try { ok = PrintWindow(hwnd, hdc, 2); }   // PW_RENDERFULLCONTENT
                finally { g.ReleaseHdc(hdc); }
            }
            if (ok && !IsBlank(bmp)) { bmp.Save(path, ImageFormat.Png); return "printwindow"; }
        }
        try
        {
            using (var bmp = new Bitmap(w, h, PixelFormat.Format32bppArgb))
            {
                using (var g = Graphics.FromImage(bmp)) { g.CopyFromScreen(r.Left, r.Top, 0, 0, new Size(w, h)); }
                if (IsBlank(bmp)) return null;
                bmp.Save(path, ImageFormat.Png);
                return "screen";
            }
        }
        catch { return null; }
    }

    // OCR reads small UI text better at 2x: writes an upscaled copy next to the capture.
    public static void Upscale(string source, string target)
    {
        using (var src = new Bitmap(source))
        using (var dst = new Bitmap(src.Width * 2, src.Height * 2, PixelFormat.Format32bppArgb))
        {
            using (var g = Graphics.FromImage(dst)) { g.InterpolationMode = InterpolationMode.HighQualityBicubic; g.DrawImage(src, 0, 0, dst.Width, dst.Height); }
            dst.Save(target, ImageFormat.Png);
        }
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
[UnityDialogProbe]::DpiAware()

function Get-UiaTexts([IntPtr]$Hwnd) {
    # Fallback for dialogs drawn without native child controls: names exposed to UI Automation.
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

# Windows OCR (Windows.Media.Ocr, built in, nothing to install) on a capture: one string per text line, $null if unavailable.
function Get-OcrLines([string]$Png) {
    $scaled = [IO.Path]::ChangeExtension($Png, '.ocr.png')
    try {
        Add-Type -AssemblyName System.Runtime.WindowsRuntime
        $null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
        $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
        $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
        $null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
        $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
            $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
        $await = { param($op, [Type]$type) $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); [void]$task.Wait(10000); $task.Result }
        [UnityDialogProbe]::Upscale($Png, $scaled)
        $file = & $await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($scaled)) ([Windows.Storage.StorageFile])
        $stream = & $await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        try {
            $decoder = & $await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
            $bitmap = & $await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
            $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('en-US'))
            if (-not $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
            $ocr = & $await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
            return @($ocr.Lines | ForEach-Object { $_.Text.Trim() } | Where-Object { $_ })
        }
        finally { $stream.Dispose() }
    }
    catch { $script:ocrError = $_.Exception.Message; return $null }
    finally { Remove-Item -LiteralPath $scaled -ErrorAction SilentlyContinue }
}

function Read-Rules([string]$Path) {
    if (-not $Path -or -not (Test-Path -LiteralPath $Path)) { $Path = Join-Path $root 'dialog-rules.json' }
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    return Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json
}

# Labels the OCR may report as buttons: every label a rule or the neutral list knows about.
function Get-KnownButtons($Rules) {
    $known = @('OK', 'Yes', 'No', 'Cancel', 'Close')
    if ($Rules) {
        $known += @($Rules.neutralButtons)
        foreach ($rule in @($Rules.rules)) { $known += @($rule.button); $known += @($rule.otherButtons) }
    }
    return @($known | Where-Object { $_ } | Select-Object -Unique)
}

# Splits OCR lines into message text and known button labels.
function Split-OcrLines($Lines, $KnownButtons) {
    $texts = @(); $buttons = @()
    foreach ($line in $Lines) {
        $exact = @($KnownButtons | Where-Object { $line -ieq $_ })
        if ($exact.Count -gt 0) { $buttons += $exact[0]; continue }
        # Buttons laid out side by side come back as one OCR line: "Open Package Manager Close".
        $rest = $line; $hits = @()
        foreach ($label in ($KnownButtons | Sort-Object Length -Descending)) {
            $pattern = '(?i)(^|\s)' + [regex]::Escape($label) + '(?=$|\s)'
            if ($rest -match $pattern) { $hits += $label; $rest = $rest -replace $pattern, ' ' }
        }
        if ($hits.Count -gt 0 -and -not $rest.Trim()) { $buttons += $hits } else { $texts += $line }
    }
    return @{ texts = $texts; buttons = $buttons }
}

# Lists the visible dialogs of one Unity process. Each dialog keeps its window and button handles for Invoke-Decision.
function Get-EditorDialogs($Process, [string]$OutDir, [string]$Stamp, $KnownButtons, [hashtable]$Captured) {
    $windows = @()
    foreach ($h in [UnityDialogProbe]::TopWindows([uint32]$Process.Id)) {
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
        $texts = @(); $buttons = @(); $buttonHandles = @{}; $hasProgress = $false
        foreach ($c in [UnityDialogProbe]::Children($w.Hwnd)) {
            if (-not [UnityDialogProbe]::IsWindowVisible($c)) { continue }
            $class = [UnityDialogProbe]::ClassOf($c)
            if ($class -eq 'msctls_progress32') { $hasProgress = $true; continue }
            $text = [UnityDialogProbe]::ControlText($c)
            if (-not $text) { continue }
            $text = $text.Trim()
            if (-not $text) { continue }
            if ($class -eq 'Button') { $label = $text -replace '&', ''; $buttons += $label; $buttonHandles[$label] = $c }
            # A Unity view child (UI Toolkit window) only carries its C# class name: not dialog text.
            elseif ($text -notmatch '^UnityEditor\.[\w.]+$') { $texts += $text }
        }
        $source = 'win32'
        if ($texts.Count -eq 0 -and $buttons.Count -eq 0) {
            $uia = Get-UiaTexts $w.Hwnd
            $texts = @($uia.texts | Where-Object { $_ -notmatch '^UnityEditor\.[\w.]+$' }); $buttons = @($uia.buttons); $source = 'uia'
        }
        $kind = 'dialog'
        if ($hasProgress -or ($buttons.Count -le 1 -and $w.Title -match '(?i)hold on|importing|compiling|reloading|progress|busy')) { $kind = 'progress' }
        # One capture per window and per call: a dialog that survives a round keeps its first capture.
        $key = $w.Hwnd.ToInt64()
        if ($Captured.ContainsKey($key)) { $png = $Captured[$key].png; $how = $Captured[$key].how }
        else {
            $png = Join-Path $OutDir ("unity-dialog-{0}-{1}-{2}.png" -f $Stamp, $Process.Id, $key)
            $how = $null
            try { $how = [UnityDialogProbe]::Capture($w.Hwnd, $png) } catch { }
            if (-not $how) { $png = $null }
            $Captured[$key] = @{ png = $png; how = $how }
        }
        # UI Toolkit modal (Package Manager "Missing Signature"...): one bare window, nothing readable but its pixels.
        if ($texts.Count -eq 0 -and $buttons.Count -eq 0 -and $png -and $kind -eq 'dialog') {
            $script:ocrError = $null
            $lines = Get-OcrLines $png
            if ($script:ocrError) { $source = "ocr failed: $script:ocrError" }
            elseif ($null -ne $lines) {
                # Drop the title bar: the caption (already in title) and the X glyph.
                $lines = @($lines | Where-Object { $_.Length -gt 1 -and $_ -ne $w.Title })
                $split = Split-OcrLines $lines $KnownButtons
                $texts = @($split.texts); $buttons = @($split.buttons); $source = 'ocr'
            }
        }
        $dialogs += [pscustomobject]@{
            Hwnd = $w.Hwnd; ButtonHandles = $buttonHandles; Native = $isNative
            Report = [ordered]@{
                title = $w.Title; class = $w.Class; kind = $kind; message = ($texts -join "`n"); buttons = @($buttons | Select-Object -Unique)
                textSource = $source; enabled = $w.Enabled; width = $w.Width; height = $w.Height; png = $png; capture = $how; decision = $null
            }
        }
    }
    return [pscustomobject]@{
        Main = $main; MainDisabled = $mainDisabled; Dialogs = $dialogs
        Windows = @($windows | ForEach-Object { [ordered]@{ class = $_.Class; title = $_.Title; enabled = [bool]$_.Enabled; owned = ($_.Owner -ne [IntPtr]::Zero); width = $_.Width; height = $_.Height } })
    }
}

# Decides what to do with one dialog: @{ action = click|close|ask; button; rule; why }.
# Policy "close everything": an explicit rule of dialog-rules.json first; then a neutral button (first of
# neutralButtons present, a lone OK); otherwise close (WM_CLOSE, then Escape). A button listed in neverClick
# (it writes a versioned file, e.g. "Dismiss Forever") is never clicked: close instead. "ask" only for a rule
# that says so, or without rules file; unity-dialog then reports exit 3 only if the window does not close.
function Get-Decision($Dialog, $Rules) {
    $report = $Dialog.Report
    $buttons = @($report.buttons)
    if (-not $Rules) { return @{ action = 'ask'; why = 'dialog-rules.json missing' } }
    $never = @($Rules.neverClick)
    foreach ($rule in @($Rules.rules)) {
        if ($report.title -notmatch $rule.title) { continue }
        if ($rule.message -and $report.message -notmatch $rule.message) { continue }
        $decision = @{ action = [string]$rule.action; button = [string]$rule.button; rule = [string]$rule.name; why = [string]$rule.why }
        if ($decision.action -eq 'click' -and ($never -icontains $decision.button)) { $decision.action = 'close'; $decision.why = "'$($decision.button)' is in neverClick" }
        elseif ($decision.action -eq 'click' -and -not $Dialog.ButtonHandles.ContainsKey($decision.button)) { $decision.action = 'close' }   # UI Toolkit window: the X
        return $decision
    }
    foreach ($label in @($Rules.neutralButtons)) {
        if ($buttons -icontains $label -and $Dialog.ButtonHandles.ContainsKey($label) -and -not ($never -icontains $label)) {
            return @{ action = 'click'; button = $label; rule = 'fallback:neutral-button'; why = 'neutral button' }
        }
    }
    if ($buttons.Count -eq 1 -and $buttons[0] -ieq 'OK' -and $Dialog.ButtonHandles.ContainsKey('OK')) {
        return @{ action = 'click'; button = 'OK'; rule = 'fallback:ok-only'; why = 'notice with a single OK button' }
    }
    return @{ action = 'close'; rule = 'fallback:close'; why = 'no neutral button: same as the title-bar X, then Escape' }
}

function Test-DialogGone($Dialog, [int]$Seconds) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 250
        if (-not [UnityDialogProbe]::IsWindow($Dialog.Hwnd) -or -not [UnityDialogProbe]::IsWindowVisible($Dialog.Hwnd)) { return $true }
    }
    return $false
}

function Invoke-Decision($Dialog, $Decision) {
    $sent = $false; $gone = $false; $answer = $null
    if ($Decision.action -eq 'click') {
        $sent = [UnityDialogProbe]::ClickButton($Dialog.Hwnd, $Dialog.ButtonHandles[$Decision.button])
        $answer = "button $($Decision.button)"
        $gone = $sent -and (Test-DialogGone $Dialog 5)
        if (-not $gone) { $Decision.action = 'close' }   # the click did nothing: close it
    }
    if ($Decision.action -eq 'close' -and -not $gone) {
        $sent = [UnityDialogProbe]::Close($Dialog.Hwnd)
        $answer = 'WM_CLOSE'
        $gone = $sent -and (Test-DialogGone $Dialog 3)
        if (-not $gone) {
            $sent = [UnityDialogProbe]::Escape($Dialog.Hwnd) -or $sent
            $answer = 'Escape'
            $gone = Test-DialogGone $Dialog 3
        }
    }
    return [ordered]@{
        title = $Dialog.Report.title; message = $Dialog.Report.message; buttons = $Dialog.Report.buttons
        action = $Decision.action; button = $Decision.button; answer = $answer; rule = $Decision.rule; why = $Decision.why
        sent = $sent; closed = $gone; png = $Dialog.Report.png; pid = $null
    }
}
try {
    $request = Get-Content -LiteralPath $requestFile -Raw | ConvertFrom-Json
    $result.id = [string]$request.id
    $act = [string]$request.act
    if ($act -ne 'neutral') { $act = 'none' }
    $targeted = [bool]($request.PSObject.Properties['pids'] -and $null -ne $request.pids)
    $targets = @($request.pids | Where-Object { $_ } | ForEach-Object { [int]$_ })
    if (-not $targeted) { $act = 'none' }   # an unnamed editor may belong to another project: look, never touch
    $result.act = $act
    $outDir = [string]$request.outDir
    if (-not $outDir -or -not [IO.Path]::IsPathRooted($outDir)) { $outDir = Join-Path $root 'requests\captures' }
    New-Item -ItemType Directory -Force $outDir | Out-Null
    $rules = Read-Rules ([string]$request.rules)
    $knownButtons = Get-KnownButtons $rules
    $mySession = (Get-Process -Id $PID).SessionId
    # LogonUI.exe runs in the session only while the lock screen is up; the input-desktop check misses that case.
    $result.locked = [bool](Get-Process -Name LogonUI -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $mySession }) -or [UnityDialogProbe]::IsLocked()
    $result.idleSeconds = [Math]::Round([UnityDialogProbe]::IdleSeconds(), 1)
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $captured = @{}

    foreach ($process in (Get-Process -Name Unity -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $mySession -and (-not $targeted -or $targets -contains [int]$_.Id) })) {
        $round = 0
        while ($true) {
            $round++
            $scan = Get-EditorDialogs $process $outDir $stamp $knownButtons $captured
            $did = $false
            foreach ($dialog in @($scan.Dialogs)) {
                if ($dialog.Report.kind -ne 'dialog') { continue }
                $decision = Get-Decision $dialog $rules
                $dialog.Report.decision = $(if ($decision.action -eq 'ask') { "ask: $($decision.why)" } else { "$($decision.action) $($decision.button) ($($decision.rule))".Trim() })
                if ($act -ne 'neutral' -or $decision.action -eq 'ask' -or $round -ge 5) { continue }
                $acted = Invoke-Decision $dialog $decision
                $acted.pid = $process.Id
                $result.acted += $acted
                if ($acted.closed) { $did = $true }
            }
            # Rescan after an action (chained dialogs such as FMOD "Try Again"); 4 action rounds, the 5th only reads.
            if (-not $did) { break }
            Start-Sleep -Milliseconds 1000
        }
        $dialogs = @($scan.Dialogs | ForEach-Object { $_.Report })
        $result.editors += [ordered]@{
            pid = $process.Id
            mainTitle = $(if ($scan.Main) { $scan.Main.Title } else { $null })
            mainEnabled = $(if ($scan.Main) { [bool]$scan.Main.Enabled } else { $null })
            # A progress bar also disables the main window: that is busy, not blocked.
            blocked = [bool](($dialogs | Where-Object { $_.kind -eq 'dialog' }) -or ($scan.MainDisabled -and -not ($dialogs | Where-Object { $_.kind -eq 'progress' })))
            dialogs = $dialogs
            windows = $scan.Windows
        }
    }
    $result.ok = $true
}
catch { $result.error = $_.Exception.Message }

$temp = "$resultFile.tmp"
$result | ConvertTo-Json -Depth 7 | Set-Content -LiteralPath $temp -Encoding UTF8
Move-Item -LiteralPath $temp -Destination $resultFile -Force
