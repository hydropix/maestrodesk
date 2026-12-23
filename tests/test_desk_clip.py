"""tools/desk-clip (clipboard helper of a displayed PC): compiled, then run on a clipboard of its own (private window
station), never the one of the user; pipe of the tests, no scheduled task, nothing installed. Windows only."""
import base64
import ctypes
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "desk-clip"
PS = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(TOOL / "desk-clip.ps1")]
WIN = sys.platform == "win32"


def private_station():
    """In a child process only: its programs get a window station, hence a clipboard, that no one else uses."""
    u = ctypes.WinDLL("user32", use_last_error=True)
    for f in (u.CreateWindowStationW, u.CreateDesktopW, u.GetProcessWindowStation):
        f.restype = ctypes.c_void_p
    u.CreateWindowStationW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]
    u.SetProcessWindowStation.argtypes = u.SetThreadDesktop.argtypes = [ctypes.c_void_p]
    u.CreateDesktopW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]
    class Inherit(ctypes.Structure):  # both handles go to the programs started from here (close_fds=False): it is how they get them
        _fields_ = [("size", ctypes.c_uint), ("descriptor", ctypes.c_void_p), ("inherit", ctypes.c_int)]
    sa = Inherit(ctypes.sizeof(Inherit), None, 1)
    before = u.GetProcessWindowStation()
    ws = u.CreateWindowStationW(f"desk-clip-test-{os.getpid()}", 0, 0x37F, ctypes.byref(sa))
    if not ws or not u.SetProcessWindowStation(ws) or u.GetProcessWindowStation() in (None, before):
        raise unittest.SkipTest(f"no private window station ({ctypes.get_last_error()})")
    d = u.CreateDesktopW("default", None, None, 0, 0x1FF, ctypes.byref(sa))
    if not d or not u.SetThreadDesktop(d):
        raise unittest.SkipTest(f"no private desktop ({ctypes.get_last_error()})")
    return u


class Clip:
    """Clipboard of this process, as another program would use it."""

    def __init__(self, u):
        self.u, self.k = u, ctypes.WinDLL("kernel32")
        self.k.GlobalAlloc.restype = self.k.GlobalLock.restype = u.GetClipboardData.restype = u.SetClipboardData.restype = u.CreateWindowExW.restype = ctypes.c_void_p
        self.k.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        self.k.GlobalLock.argtypes = self.k.GlobalUnlock.argtypes = u.OpenClipboard.argtypes = u.DestroyWindow.argtypes = [ctypes.c_void_p]
        u.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        u.CreateWindowExW.argtypes = [ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint] + [ctypes.c_int] * 4 + [ctypes.c_void_p] * 4

    def put(self, text=None, **formats):
        """formats: name of a registered format -> bytes"""
        w = self.u.CreateWindowExW(0, "STATIC", "", 0, 0, 0, 0, 0, ctypes.c_void_p(-3), None, None, None)
        assert self.u.OpenClipboard(w)
        self.u.EmptyClipboard()
        items = [(self.u.RegisterClipboardFormatW(n.replace("_", " ")), b) for n, b in formats.items()]
        if text is not None:
            items.append((13, (text + "\0").encode("utf-16-le")))
        for f, b in items:
            h = self.k.GlobalAlloc(0x42, len(b))
            ctypes.memmove(self.k.GlobalLock(h), b, len(b))
            self.k.GlobalUnlock(h)
            assert self.u.SetClipboardData(f, h)
        self.u.CloseClipboard()
        self.u.DestroyWindow(w)

    def text(self):
        assert self.u.OpenClipboard(None)
        try:
            h = self.u.GetClipboardData(13)
            return ctypes.wstring_at(self.k.GlobalLock(h)) if h else None
        finally:
            self.u.CloseClipboard()

    def has(self, name):
        return bool(self.u.IsClipboardFormatAvailable(self.u.RegisterClipboardFormatW(name)))


class Relay:
    def __init__(self, argv):
        self.p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, close_fds=False)
        self.q, self.n = queue.Queue(), 0
        threading.Thread(target=lambda: [self.q.put(x) for x in self.p.stdout] + [self.q.put(None)], daemon=True).start()
        self.ready = self.q.get(timeout=20)

    def send(self, op, text=None):
        self.n += 1
        self.p.stdin.write(f"{self.n} {op}{'' if text is None else ' ' + base64.b64encode(text.encode()).decode()}\n".encode())
        self.p.stdin.flush()

    def answer(self):
        got = self.q.get(timeout=10).decode().split()
        assert int(got[0]) == self.n, got
        return (got[1], base64.b64decode(got[2]).decode()) if len(got) > 2 else got[1]

    def ask(self, op, text=None):
        self.send(op, text)
        return self.answer()

    def close(self):
        self.p.stdin.close()
        self.p.wait(10)
        self.p.stdout.close()


@unittest.skipUnless(WIN, "Windows only (compiler of the .NET Framework, clipboard)")
class DeskClip(unittest.TestCase):
    def test_check_writes_nothing(self):
        p = subprocess.run([*PS, "-Check"], capture_output=True, text=True, timeout=120)
        self.assertIn(p.returncode, (0, 1), p.stderr)

    def test_helper(self):
        """In a child process: the window station of the tests must stay as it is."""
        with tempfile.TemporaryDirectory(prefix="desk-clip-") as d:
            p = subprocess.run([*PS, "-CompileOnly", d], capture_output=True, text=True, timeout=180)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            p = subprocess.run([sys.executable, __file__, "--child", d], capture_output=True, text=True, encoding="utf-8", timeout=180,
                               env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            if "SkipTest" in p.stderr:
                self.skipTest(p.stderr.splitlines()[-1])
            self.assertEqual((p.returncode, p.stdout.split()[-1:]), (0, ["DONE"]), p.stdout + p.stderr)


def child(folder):
    u = private_station()
    c, eq = Clip(u), unittest.TestCase().assertEqual
    name = f"test{os.getpid()}"
    relay = [str(Path(folder) / "desk-clip.exe"), "relay", name]
    eq(subprocess.run([*relay], stdin=subprocess.DEVNULL, timeout=30).returncode, 3, "nobody at the other end")
    serve = subprocess.Popen([str(Path(folder) / "desk-clipw.exe"), "serve", name], close_fds=False)
    r = None
    try:
        c.put("old secret")
        r = Relay(relay)
        eq(r.ready, b"0 ready 1\n")
        eq(subprocess.run([str(Path(folder) / "desk-clipw.exe"), "serve", name], timeout=30).returncode, 0, "one only")
        # copy: only after arm, only what is new. This part also proves that the helper is on the private clipboard: it stops
        # the test before anything is written (`paste`) otherwise
        eq(r.ask("copy"), "bad")
        eq((r.ask("arm"), r.ask("copy")), ("ok", "none"))
        nasty = "é à ç € œ \U0001f600 \"'\\ %PATH% $x\r\n\tline 2\r\n"
        eq(r.ask("arm"), "ok")
        c.put(nasty)
        eq(r.ask("copy"), ("text", nasty))
        eq(r.ask("copy"), "bad", "once per arm")
        eq(r.ask("arm"), "ok")
        r.send("copy")
        time.sleep(0.4)  # slow program
        c.put("later")
        eq(r.answer(), ("text", "later"))
        # copies marked as confidential, and what is not text
        one, zero = (1).to_bytes(4, "little"), bytes(4)
        for want, formats in (("secret", {"ExcludeClipboardContentFromMonitorProcessing": zero}), ("secret", {"Clipboard_Viewer_Ignore": zero}),
                              ("secret", {"CanIncludeInClipboardHistory": zero}), ("secret", {"CanUploadToCloudClipboard": zero}),
                              (("text", "pw"), {"CanIncludeInClipboardHistory": one, "CanUploadToCloudClipboard": one})):
            r.ask("arm")
            c.put("pw", **formats)
            eq(r.ask("copy"), want, formats)
        r.ask("arm")
        c.put(None, PNG=b"x")
        eq(r.ask("copy"), "other")
        r.ask("arm")
        c.put("x" * 1_000_001)
        eq(r.ask("copy"), "long")
        # paste: marked, line ends of Windows; not over something newer copied here
        eq(r.ask("paste", "too late"), "kept")
        eq((r.ask("mark"), r.ask("paste", "é€\nb\r\nc")), ("ok", "set"))
        eq(c.text(), "é€\r\nb\r\nc")
        eq([c.has(f) for f in ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory", "CanUploadToCloudClipboard")], [True] * 3)
        big = "é" * 1_000_000
        eq((r.ask("paste", big), c.text() == big), ("set", True))
        c.put("newer")
        eq((r.ask("paste", "older"), c.text()), ("kept", "newer"))
        r.ask("mark")
        eq((r.ask("paste", ""), r.ask("nope"), r.ask("ping")), ("bad", "bad", "ok"))
        # a second screen card, then the shells an SSH server may use
        r2 = Relay(relay)
        eq(r2.ask("mark"), "ok")
        r2.close()
        for shell in (["cmd", "/c"], ["powershell", "-NoProfile", "-c"]):
            r3 = Relay([*shell, " ".join(relay)])
            eq((r3.ready.strip(), r3.ask("ping")), (b"0 ready 1", "ok"), shell)
            r3.ask("arm")
            c.put("by " + shell[0])
            eq(r3.ask("copy"), ("text", "by " + shell[0]))
            r3.close()
        # helper gone: the relay ends, the desk sees it
        serve.kill()
        eq(r.p.wait(10), 0)
    finally:
        serve.kill()
        serve.wait(10)
        if r:
            r.p.kill()
    print("DONE")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(sys.argv[2])
    else:
        unittest.main()
