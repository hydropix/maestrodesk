// Clipboard of a displayed PC for the module screen of the desk (README.md; modules/screen/clip.md). C# 5: compiled on the
// PC by the compiler of the .NET Framework (desk-clip.ps1).
//   desk-clip.exe relay    started over SSH: joins its standard input and output to the pipe of the other one, which it
//                          starts first when needed (scheduled task, in the session of the user: SSH has no access to it);
//                          ends with its input, or after 3 min without a request
//   desk-clipw.exe serve   same source without a window: holds the clipboard side, leaves 60 s after the last connection
// The pipe refuses other computers and other users. The content is read only on `copy`, and only if the clipboard has
// changed since `arm`. Nothing is written to disk nor logged: errors carry no text.
// Line = "<id> <operation> [base64 of UTF-8]", answer = "<id> <state> [base64]".
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Threading;
using Microsoft.Win32.SafeHandles;

static class DeskClip
{
    const string Version = "1";
    const string TaskName = "Desk-Clip";
    const int TextMax = 1000000;            // characters, same limit in screen_clip.py and screen.js
    const int LineMax = TextMax * 4 + 100;  // UTF-8 (3 bytes at most per UTF-16 unit) in base64
    const int IdleMs = 60000, ArmMs = 5000, CopyMs = 1000;
    const int QuietMs = 180000;             // relay: the desk asks something every minute, and gives up after IDLE_S of screen_clip.py (150 s)

    static int Main(string[] args)
    {
        string mode = args.Length > 0 ? args[0] : "", test = args.Length > 1 ? "-" + args[1] : ""; // second word: pipe of the tests
        try
        {
            if (mode == "serve") return Serve(PipeName(test));
            if (mode == "relay") return Relay(PipeName(test), test == "", test != "" && args.Length > 2 ? int.Parse(args[2]) : QuietMs); // third word: tests too
        }
        catch (Exception) { return 1; }
        Console.Error.WriteLine("desk-clip relay | serve");
        return 2;
    }

    static SecurityIdentifier Me() { using (WindowsIdentity w = WindowsIdentity.GetCurrent()) return w.User; }
    static string PipeName(string test) { return "desk-clip-" + Me().Value + test; }

    // ---------- relay ----------

    static int heard;           // Environment.TickCount of the last bytes of the desk
    static Timer watch;         // static: a local one could be collected

    static int Relay(string name, bool start, int quiet)
    {
        NamedPipeClientStream pipe = Connect(name, 300);
        if (pipe == null && start)
        {
            ProcessStartInfo i = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "schtasks.exe"), "/run /tn " + TaskName);
            i.UseShellExecute = false; i.CreateNoWindow = true;
            i.RedirectStandardInput = i.RedirectStandardOutput = i.RedirectStandardError = true;
            using (Process p = Process.Start(i)) { p.StandardInput.Close(); if (!p.WaitForExit(5000)) return 3; if (p.ExitCode != 0) return 3; }
        }
        for (int n = 0; pipe == null && n < 20; n++) pipe = Connect(name, 300);
        if (pipe == null) return 3; // nobody signed in on this PC, or task not installed
        // Pipe opened by someone else under this name: nothing is sent to it
        if (!Me().Equals(pipe.GetAccessControl().GetOwner(typeof(SecurityIdentifier)))) return 4;
        Stream input = StdPipe.Open(-10) ?? Console.OpenStandardInput(), output = StdPipe.Open(-11) ?? Console.OpenStandardOutput();
        heard = Environment.TickCount;
        // Desk gone without a word (network cut): no end of input ever comes, and the pipe takes 16 connections only
        watch = new Timer(delegate { if (unchecked(Environment.TickCount - Thread.VolatileRead(ref heard)) > quiet) Environment.Exit(5); }, null, 1000, 1000);
        Thread t = new Thread(delegate() { Pump(input, pipe, true); Environment.Exit(0); });
        t.IsBackground = true; t.Start();
        Pump(pipe, output, false);
        return 0;
    }

    static NamedPipeClientStream Connect(string name, int ms)
    {
        NamedPipeClientStream p = new NamedPipeClientStream(".", name, PipeDirection.InOut, PipeOptions.Asynchronous, TokenImpersonationLevel.Identification);
        try { p.Connect(ms); return p; }
        catch (TimeoutException) { }
        catch (IOException) { Thread.Sleep(50); }
        p.Dispose();
        return null;
    }

    static void Pump(Stream from, Stream to, bool desk)
    {
        byte[] b = new byte[65536];
        try { for (int n; (n = from.Read(b, 0, b.Length)) > 0; ) { if (desk) Thread.VolatileWrite(ref heard, Environment.TickCount); to.Write(b, 0, n); to.Flush(); } }
        catch (IOException) { }
        catch (ObjectDisposedException) { }
        Array.Clear(b, 0, b.Length);
    }

    // ---------- resident side ----------

    static int clients;

    static int Serve(string name)
    {
        Stopwatch idle = Stopwatch.StartNew();
        for (bool first = true; ; first = false)
        {
            NamedPipeServerStream pipe = NewPipe(name, first);
            if (pipe == null) return 0; // already running
            IAsyncResult w = pipe.BeginWaitForConnection(null, null);
            while (!w.AsyncWaitHandle.WaitOne(1000))
            {
                if (Thread.VolatileRead(ref clients) > 0) idle.Restart();
                else if (idle.ElapsedMilliseconds > IdleMs) return 0;
            }
            try { pipe.EndWaitForConnection(w); } catch (IOException) { pipe.Dispose(); continue; }
            Interlocked.Increment(ref clients);
            Thread t = new Thread(delegate()
            {
                try { using (pipe) Talk(pipe); }
                catch (Exception) { }
                finally { Interlocked.Decrement(ref clients); }
            });
            t.IsBackground = true; t.Start();
        }
    }

    static NamedPipeServerStream NewPipe(string name, bool first)
    {
        string me = Me().Value;
        RawSecurityDescriptor d = new RawSecurityDescriptor("O:" + me + "D:P(A;;GA;;;" + me + ")"); // this user only
        byte[] raw = new byte[d.BinaryLength]; d.GetBinaryForm(raw, 0);
        GCHandle pin = GCHandle.Alloc(raw, GCHandleType.Pinned);
        try
        {
            SECURITY_ATTRIBUTES sa = new SECURITY_ATTRIBUTES();
            sa.nLength = Marshal.SizeOf(typeof(SECURITY_ATTRIBUTES)); sa.lpSecurityDescriptor = pin.AddrOfPinnedObject();
            const uint Duplex = 3, Overlapped = 0x40000000, FirstInstance = 0x00080000, RejectRemote = 8;
            SafePipeHandle h = CreateNamedPipe(@"\\.\pipe\" + name, Duplex | Overlapped | (first ? FirstInstance : 0), RejectRemote, 16, 65536, 65536, 0, ref sa);
            if (h.IsInvalid) { if (first) return null; throw new Win32Exception(); }
            return new NamedPipeServerStream(PipeDirection.InOut, true, false, h);
        }
        finally { pin.Free(); }
    }

    static void Talk(Stream pipe)
    {
        BufferedStream input = new BufferedStream(pipe, 65536);
        Answer(pipe, "0", "ready", Version);
        uint mark = GetClipboardSequenceNumber(), armed = 0;
        Stopwatch since = null;
        for (string line; (line = ReadLine(input)) != null; )
        {
            string[] p = line.Split(' ');
            if (p.Length < 2) return;
            string state = "bad", text = null;
            switch (p[1])
            {
                case "ping": state = "ok"; break;
                case "mark": mark = GetClipboardSequenceNumber(); state = "ok"; break;     // the user comes to this screen
                case "arm": armed = GetClipboardSequenceNumber(); since = Stopwatch.StartNew(); state = "ok"; break;
                case "copy":
                    if (since == null || since.ElapsedMilliseconds > ArmMs) break;
                    since = null;
                    uint seen;
                    state = Copied(armed, out text, out seen);
                    if (state == "text") mark = seen;
                    break;
                case "paste":
                    if (p.Length != 3) break;
                    if (GetClipboardSequenceNumber() != mark) { state = "kept"; break; }   // something newer was copied here
                    string given;
                    try { given = Encoding.UTF8.GetString(Convert.FromBase64String(p[2])); } catch (FormatException) { break; }
                    if (given.Length == 0 || given.Length > TextMax) break;
                    state = Put(given) ? "set" : "busy";
                    if (state == "set") mark = GetClipboardSequenceNumber();
                    break;
            }
            Answer(pipe, p[0], state, text == null ? null : Convert.ToBase64String(Encoding.UTF8.GetBytes(text)));
        }
    }

    static string ReadLine(Stream s)
    {
        MemoryStream m = new MemoryStream();
        for (int c; (c = s.ReadByte()) >= 0; )
        {
            if (c == '\n') return Encoding.ASCII.GetString(m.GetBuffer(), 0, (int)m.Length).TrimEnd('\r');
            if (m.Length >= LineMax) return null;
            m.WriteByte((byte)c);
        }
        return null;
    }

    static void Answer(Stream s, string id, string state, string more)
    {
        byte[] b = Encoding.ASCII.GetBytes(id + " " + state + (more == null ? "" : " " + more) + "\n");
        s.Write(b, 0, b.Length); s.Flush();
    }

    // ---------- clipboard ----------

    static readonly uint
        Exclude = RegisterClipboardFormat("ExcludeClipboardContentFromMonitorProcessing"),
        Ignore = RegisterClipboardFormat("Clipboard Viewer Ignore"),
        History = RegisterClipboardFormat("CanIncludeInClipboardHistory"),
        Cloud = RegisterClipboardFormat("CanUploadToCloudClipboard");
    const uint UnicodeText = 13;

    // Waits for the copy asked by the key: text | none (nothing new) | secret | other (image, file...) | long | busy
    static string Copied(uint armed, out string text, out uint seen)
    {
        text = null; seen = armed;
        Stopwatch t = Stopwatch.StartNew();
        while ((seen = GetClipboardSequenceNumber()) == armed) { if (t.ElapsedMilliseconds > CopyMs) return "none"; Thread.Sleep(10); }
        for (uint now; t.ElapsedMilliseconds < CopyMs + 300; seen = now) { Thread.Sleep(30); if ((now = GetClipboardSequenceNumber()) == seen) break; } // programs that write in several goes
        if (!Open(IntPtr.Zero)) return "busy";
        try
        {
            seen = GetClipboardSequenceNumber();
            if (IsClipboardFormatAvailable(Exclude) || IsClipboardFormatAvailable(Ignore) || Zero(History) || Zero(Cloud)) return "secret";
            if (!IsClipboardFormatAvailable(UnicodeText)) return CountClipboardFormats() == 0 ? "none" : "other";
            IntPtr h = GetClipboardData(UnicodeText), p = h == IntPtr.Zero ? IntPtr.Zero : GlobalLock(h);
            if (p == IntPtr.Zero) return "busy";
            try
            {
                long max = (long)GlobalSize(h) / 2; int n = 0;
                while (n < max && Marshal.ReadInt16(p, n * 2) != 0) if (++n > TextMax) return "long";
                if (n == 0) return "none";
                text = Marshal.PtrToStringUni(p, n);
                return "text";
            }
            finally { GlobalUnlock(h); }
        }
        finally { CloseClipboard(); }
    }

    static bool Zero(uint format) // number 0 in this format: the program asks not to keep nor spread its copy
    {
        if (!IsClipboardFormatAvailable(format)) return false;
        IntPtr h = GetClipboardData(format), p = h == IntPtr.Zero ? IntPtr.Zero : GlobalLock(h);
        if (p == IntPtr.Zero) return true;
        try { return (long)GlobalSize(h) < 4 || Marshal.ReadInt32(p) == 0; } finally { GlobalUnlock(h); }
    }

    // Marked like the copies of a password manager: kept out of the clipboard history (Win+V) and of its synchronization
    static bool Put(string text)
    {
        text = text.Replace("\r\n", "\n").Replace('\r', '\n').Replace("\n", "\r\n");
        IntPtr owner = CreateWindowEx(0, "STATIC", "", 0, 0, 0, 0, 0, new IntPtr(-3), IntPtr.Zero, IntPtr.Zero, IntPtr.Zero); // an owner is needed to write
        if (owner == IntPtr.Zero) return false;
        try
        {
            if (!Open(owner)) return false;
            try
            {
                return EmptyClipboard() && Set(Exclude, new byte[4]) && Set(History, new byte[4]) && Set(Cloud, new byte[4])
                    && Set(UnicodeText, Encoding.Unicode.GetBytes(text + "\0"));
            }
            finally { CloseClipboard(); }
        }
        finally { DestroyWindow(owner); } // no window left without a message loop: other programs would wait for it
    }

    static bool Set(uint format, byte[] data)
    {
        IntPtr h = GlobalAlloc(0x42, new UIntPtr((uint)data.Length));
        if (h == IntPtr.Zero) return false;
        Marshal.Copy(data, 0, GlobalLock(h), data.Length); GlobalUnlock(h);
        if (SetClipboardData(format, h) != IntPtr.Zero) return true;
        GlobalFree(h);
        return false;
    }

    static bool Open(IntPtr owner)
    {
        for (int n = 0; n < 25; n++) { if (OpenClipboard(owner)) return true; Thread.Sleep(20); }
        return false;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct SECURITY_ATTRIBUTES { public int nLength; public IntPtr lpSecurityDescriptor; public int bInheritHandle; }
    [DllImport("kernel32", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern SafePipeHandle CreateNamedPipe(string name, uint open, uint mode, uint max, uint outSize, uint inSize, uint timeout, ref SECURITY_ATTRIBUTES sa);
    [DllImport("kernel32")] static extern IntPtr GlobalAlloc(uint flags, UIntPtr size);
    [DllImport("kernel32")] static extern IntPtr GlobalFree(IntPtr h);
    [DllImport("kernel32")] static extern IntPtr GlobalLock(IntPtr h);
    [DllImport("kernel32")] static extern bool GlobalUnlock(IntPtr h);
    [DllImport("kernel32")] static extern UIntPtr GlobalSize(IntPtr h);
    [DllImport("user32")] static extern uint GetClipboardSequenceNumber();
    [DllImport("user32")] static extern bool OpenClipboard(IntPtr owner);
    [DllImport("user32")] static extern bool CloseClipboard();
    [DllImport("user32")] static extern bool EmptyClipboard();
    [DllImport("user32")] static extern int CountClipboardFormats();
    [DllImport("user32")] static extern bool IsClipboardFormatAvailable(uint format);
    [DllImport("user32")] static extern IntPtr GetClipboardData(uint format);
    [DllImport("user32")] static extern IntPtr SetClipboardData(uint format, IntPtr h);
    [DllImport("user32", CharSet = CharSet.Unicode)] static extern uint RegisterClipboardFormat(string name);
    [DllImport("user32", CharSet = CharSet.Unicode)]
    static extern IntPtr CreateWindowEx(uint ex, string cls, string name, uint style, int x, int y, int w, int h, IntPtr parent, IntPtr menu, IntPtr inst, IntPtr param);
    [DllImport("user32")] static extern bool DestroyWindow(IntPtr w);
}

// Standard input or output that is a pipe. The SSH server of Windows gives overlapped ones: the streams of Console wait on
// them for ever. An OVERLAPPED with its own event at each call suits both kinds.
sealed class StdPipe : Stream
{
    readonly IntPtr handle;
    readonly ManualResetEvent done = new ManualResetEvent(false);
    StdPipe(IntPtr h) { handle = h; }

    // null when it is something else (console, file, NUL)
    public static StdPipe Open(int which)
    {
        const uint Pipe = 3;
        IntPtr h = GetStdHandle(which);
        return GetFileType(h) == Pipe ? new StdPipe(h) : null;
    }

    int Io(bool read, byte[] b, int offset, int count)
    {
        const int Pending = 997;
        GCHandle pin = GCHandle.Alloc(b, GCHandleType.Pinned);
        IntPtr o = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(NativeOverlapped)));
        try
        {
            NativeOverlapped v = new NativeOverlapped();
            v.EventHandle = done.SafeWaitHandle.DangerousGetHandle();
            Marshal.StructureToPtr(v, o, false);
            done.Reset();
            IntPtr at = Marshal.UnsafeAddrOfPinnedArrayElement(b, offset);
            int n;
            if (!(read ? ReadFile(handle, at, count, IntPtr.Zero, o) : WriteFile(handle, at, count, IntPtr.Zero, o)) && Marshal.GetLastWin32Error() != Pending
                || !GetOverlappedResult(handle, o, out n, true)) throw new IOException("standard stream closed"); // the other end is gone
            return n;
        }
        finally { Marshal.FreeHGlobal(o); pin.Free(); }
    }

    public override int Read(byte[] b, int offset, int count) { return Io(true, b, offset, count); }
    public override void Write(byte[] b, int offset, int count) { for (int n; count > 0; offset += n, count -= n) n = Io(false, b, offset, count); }
    public override void Flush() { }
    public override bool CanRead { get { return true; } }
    public override bool CanWrite { get { return true; } }
    public override bool CanSeek { get { return false; } }
    public override long Length { get { throw new NotSupportedException(); } }
    public override long Position { get { throw new NotSupportedException(); } set { throw new NotSupportedException(); } }
    public override long Seek(long offset, SeekOrigin origin) { throw new NotSupportedException(); }
    public override void SetLength(long value) { throw new NotSupportedException(); }

    [DllImport("kernel32")] static extern IntPtr GetStdHandle(int which);
    [DllImport("kernel32")] static extern uint GetFileType(IntPtr h);
    [DllImport("kernel32", SetLastError = true)] static extern bool ReadFile(IntPtr h, IntPtr b, int count, IntPtr read, IntPtr overlapped);
    [DllImport("kernel32", SetLastError = true)] static extern bool WriteFile(IntPtr h, IntPtr b, int count, IntPtr written, IntPtr overlapped);
    [DllImport("kernel32", SetLastError = true)] static extern bool GetOverlappedResult(IntPtr h, IntPtr overlapped, out int n, bool wait);
}
