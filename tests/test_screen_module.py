"""Module `screen` (modules/screen/README.md): "Screen" on the first line of the card of the PCs that have an address
in the setting screen_urls. Pure part (addresses) anywhere; server part and Chromium part on Linux, fake data only.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_screen_module"""
import base64
import contextlib
import http.server
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
spec = importlib.util.spec_from_file_location("screen_web", ROOT / "modules" / "screen" / "web.py")
screen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(screen)
spec = importlib.util.spec_from_file_location("still_install", ROOT / "modules" / "screen" / "still_install.py")
still_install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(still_install)
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "font-src 'self'; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; "
       "base-uri 'none'; form-action 'none'")  # policy of the desk, copied: any change of it is seen here

try:
    import fcntl  # noqa: F401
    import test_decisions as td
    import test_layout as tl
    from pc_cards import own_cards  # noqa: E402
except ImportError:  # Windows: pure part only
    td = tl = None

URL_A = 'https://screen.example.com/view?host=1&q="4k"#full'
URLS = {"pc-a": URL_A, "pc-bad": "javascript:alert(1)", "pc-unknown": "http://192.0.2.1:8080/"}
RELAY = "https://screen.example.com"  # origin of URL_A
BTN = "[data-card-btn=\"screen:window\"]"


class Addresses(unittest.TestCase):
    def test_accepted(self):
        for u in (URL_A, "http://192.0.2.1:8080/", "http://[2001:db8::1]:8080/x", "HTTPS://pc.example", "https://pc.example/@me"):
            self.assertTrue(screen.valid_url(u), u)

    def test_refused(self):
        for u in ("", None, 5, ["https://a.example"], "javascript:alert(1)", "data:text/html,x", "file:///c:/x", "ftp://a.example",
                  "//a.example", "/local", "a.example", "https://", "https:///x", "https:a.example", " https://a.example",
                  "https://a.example/a b", "java\nscript:alert(1)", "https://a.example\n", "https://a.example/\x00",
                  "https:\\\\a.example", "https://a.example:99999/", "https://a.example:x/", "https://user:pass@a.example/",
                  "https://user@a.example/", "https://[bad/"):
            self.assertFalse(screen.valid_url(u), repr(u))

    def test_bad_entry_logged_once_without_address(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            for _ in range(3):
                self.assertEqual(screen.urls({"pc-a": URL_A, "pc-b": "https://me:s3cret@b.example/"}), {"pc-a": URL_A})
        self.assertEqual(err.getvalue().count("\n"), 1)
        self.assertIn("pc-b", err.getvalue())
        self.assertNotIn("s3cret", err.getvalue())

    def test_no_tool_named(self):
        for p in (ROOT / "modules" / "screen").rglob("*.*"):
            if p.suffix in (".py", ".js", ".json", ".md"):
                self.assertNotRegex(p.read_text(encoding="utf-8").lower(), r"sunshine|moonlight|meshcentral|parsec", p.name)


class StillInstall(unittest.TestCase):
    """still_install.py: script added to the page of the tool."""
    PAGE = b'<!DOCTYPE html>\r\n<html><head><meta charset="UTF-8"><script src="./config.js"></script></head><body>\xc3\xa9</body></html>'
    DESK = "https://desk.example.com"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="screen-still-")
        self.addCleanup(tmp.cleanup)
        self.page = Path(tmp.name) / "view.html"
        self.page.write_bytes(self.PAGE)
        self.script = self.page.parent / "desk-still.js"

    def run_it(self, *a, desk=DESK):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return still_install.main(["--page", str(self.page), *(["--desk", desk] if desk else []), *a])

    def test_install_check_remove(self):
        self.assertEqual(self.run_it("--check"), 1)
        self.assertEqual((self.page.read_bytes(), self.script.exists()), (self.PAGE, False), "--check writes nothing")
        self.assertEqual(self.run_it(), 0)
        self.assertEqual(self.script.read_bytes(), b"\n".join((ROOT / "modules" / "screen" / n).read_bytes() for n in ("still.js", "clip.js")))
        page = self.page.read_bytes()
        self.assertRegex(page, rb'<script src="desk-still\.js\?v=[0-9a-f]{12}" data-desk="https://desk\.example\.com"></script></head>')
        self.assertEqual((self.run_it(), self.run_it("--check"), self.page.read_bytes()), (0, 0, page), "again: nothing changes")
        self.assertEqual(self.run_it("--check", desk="https://other.example.com"), 1)
        self.assertEqual(self.run_it(desk="https://other.example.com"), 0)
        self.assertEqual(self.page.read_bytes().count(b"desk-still.js"), 1, "address of the desk changed: one tag")
        self.assertEqual(sorted(p.name for p in self.page.parent.iterdir()), ["desk-still.js", "view.html"], "no draft left")
        self.assertEqual(self.run_it("--remove", desk=None), 0)
        self.assertEqual((self.page.read_bytes(), self.script.exists()), (self.PAGE, False), "as before, to the byte")

    def test_after_an_update_of_the_tool(self):
        self.run_it()
        self.page.write_bytes(self.PAGE)
        self.assertEqual(self.run_it("--check"), 1)
        self.run_it()
        self.script.write_text("old")
        self.assertEqual((self.run_it("--check"), self.run_it(), self.run_it("--check")), (1, 0, 0))

    def test_refused(self):
        for d in (None, "*", "https://*", "https://desk.example.com/", "https://desk.example.com:443", "http://desk.example.com", "https://Desk.example.com",
                  'https://a"onload="x', "https://desk.example.com\n"):
            self.assertEqual(self.run_it(desk=d), 2, d)
        self.page.write_bytes(b"<p>no head")
        self.assertEqual(self.run_it(), 2)
        self.assertEqual((self.page.read_bytes(), self.script.exists()), (b"<p>no head", False))
        self.page.unlink()
        self.assertEqual(self.run_it(), 2)


class Here(unittest.TestCase):
    """PC of the browser: certain, or "" (nothing blocked)."""
    ANGLE = "ANGLE (NVIDIA, NVIDIA GeForce RTX {} (0x00002684) Direct3D11 vs_5_0 ps_5_0, D3D11)"
    CF = {"via": "cloudflare", "lieu": "studio", "machine": None, "appareil": "pc"}

    def here(self, renderer=ANGLE.format(4070), where=CF, places=None, **cards):
        metrics = {n: {} if c is None else {"gpus": [{"name": x} for x in c]} for n, c in cards.items()}
        return screen.machine_here(where, renderer, dict.fromkeys(cards, {}), (dict.fromkeys(cards, "studio") if places is None else places).get, metrics)

    def test_model(self):
        for text, want in ((self.ANGLE.format(4070), "geforce rtx 4070"), ("NVIDIA GeForce RTX 4070", "geforce rtx 4070"), ("GeForce RTX 4070", "geforce rtx 4070"),
                           ("ANGLE (NVIDIA GeForce RTX 4070 Direct3D11 vs_5_0 ps_5_0)", "geforce rtx 4070"),
                           ("ANGLE (NVIDIA, NVIDIA GeForce RTX 4070 Ti SUPER (0x1) Direct3D11 vs_5_0 ps_5_0, D3D11)", "geforce rtx 4070 ti super"),
                           ("ANGLE (NVIDIA Corporation, NVIDIA GeForce RTX 4070/PCIe/SSE2, OpenGL 4.5.0)", "geforce rtx 4070"),
                           ("ANGLE (NVIDIA, Vulkan 1.3.0 (NVIDIA NVIDIA GeForce RTX 4070 (0x00002786)), NVIDIA)", "geforce rtx 4070"),
                           ("NVIDIA RTX A6000", "rtx a6000"),
                           ("ANGLE (NVIDIA, NVIDIA GeForce GTX 980 Direct3D11 vs_5_0 ps_5_0), or similar", ""), ("ANGLE (AMD, AMD Radeon(TM) Graphics (0x1) Direct3D11)", ""),
                           ("ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)", ""), ("", ""), (None, ""), ("NVIDIA", "")):
            self.assertEqual(screen.gpu_model(text), want, text)

    def test_by_address(self):
        w = {"via": "tailscale", "lieu": "exterieur", "machine": "pc-a", "appareil": "pc"}
        self.assertEqual(self.here("", w, **{"pc-a": None, "pc-b": None}), "pc-a")
        self.assertEqual(self.here("", {**w, "machine": "laptop"}, **{"pc-a": None}), "")

    def test_by_place_and_card(self):
        self.assertEqual(self.here(**{"pc-a": ["NVIDIA GeForce RTX 4070"], "pc-b": ["NVIDIA GeForce RTX 4070 Ti"], "pc-c": []}), "pc-a")
        same = {"pc-a": ["NVIDIA GeForce RTX 4070"], "pc-b": ["NVIDIA GeForce RTX 4070"]}
        self.assertEqual(self.here(**same), "", "two PCs of the place have it")
        self.assertEqual(self.here(places={"pc-a": "maison", "pc-b": "studio"}, **same), "pc-b", "the other one is elsewhere")
        self.assertEqual(self.here(places={"pc-b": "studio"}, **same), "", "a PC without a known place may be this one")

    def test_not_certain(self):
        a = {"pc-a": ["NVIDIA GeForce RTX 4070"]}
        self.assertEqual(self.here(**a), "pc-a")
        self.assertEqual(self.here(**a, **{"pc-b": None}), "", "cards of a PC of the place never read")
        self.assertEqual(self.here(places={}, **a), "")
        self.assertEqual(self.here(self.ANGLE.format(4080), **a), "")
        self.assertEqual(self.here("", **a), "")
        for where in (None, {**self.CF, "appareil": "telephone"}, {**self.CF, "lieu": "exterieur"}):
            self.assertEqual(self.here(where=where, **a), "", where)


class Windows(unittest.TestCase):
    """Which addresses may be framed, and what the desk page's policy becomes."""

    def test_origin(self):
        for u, want in ((URL_A, RELAY), ("HTTPS://Screen.Example.com:443/x", RELAY), ("https://a.example:8443/", "https://a.example:8443"),
                        ("http://127.0.0.1:8080/x", "http://127.0.0.1:8080"), ("http://localhost/", "http://localhost")):
            self.assertEqual(screen.origin(u), want)

    def test_origin_refused(self):
        for u in (None, "", "http://a.example/", "http://192.0.2.1:8080/", "https://*.example.com/", "https://*/", "https://a.example;script-src/",
                  "https://a.example,b.example/", "https://a.example'/", "https://[2001:db8::1]/", "https://é.example/", "https://me:x@a.example/",
                  "javascript:alert(1)", "data:text/html,x"):
            self.assertIsNone(screen.origin(u), repr(u))

    def windows(self, *a):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            return *screen.windows(*a), err.getvalue()

    def test_windows(self):
        ok = screen.urls({"pc-a": URL_A, "pc-b": "http://192.0.2.1/", "pc-desk": "https://desk.example.com/screen"})
        got, refused, log = self.windows(ok, "https://desk.example.com")
        self.assertEqual((got, refused), ({"pc-a": RELAY}, {"pc-b": "address", "pc-desk": "address"}))
        for name in ("pc-b", "pc-desk"):
            self.assertIn(name, log)
        self.assertNotIn("192.0.2.1", log)

    def test_without_public_url(self):
        for home in ("", None, "http://desk.example.com", "nope"):
            self.assertEqual(self.windows({"pc-a": URL_A}, home)[:2], ({}, {"pc-a": "public_url"}))
        self.assertEqual(self.windows({}, ""), ({}, {}, ""), "nothing set, nothing logged")

    def test_no_tab_nor_window(self):
        js = (ROOT / "modules" / "screen" / "static" / "screen.js").read_text(encoding="utf-8")
        self.assertNotRegex(js, r"window\.open|_blank|cardLink|location\.(assign|href)")

    def test_box_key(self):
        sys.path.insert(0, str(ROOT / "web"))
        import boxes
        import fiches
        for k, ok in (("screen:pc-a", True), ("screen:PC_1.b", True), ("screen:", False), ("screen:../x", False), ("screen:a b", False),
                      ("bx:alpha", False), ("nd:x", False), ("x:y", False), ("screen:" + "a" * 65, False)):
            self.assertEqual(bool(boxes.KEY_RE.match(k)), ok, k)
        self.assertEqual(fiches.item_key({"k": "mod", "type": "screen", "id": "screen:pc-a"}), "screen:pc-a")

    def test_policy(self):
        sys.path.insert(0, str(ROOT / "web"))
        import modhost
        host = modhost.Host(types.SimpleNamespace())
        self.assertEqual(host.csp("base"), "base")
        host.frames = [("a", lambda: [])]
        self.assertEqual(host.csp("base"), "base")
        host.frames.append(("b", lambda: [RELAY, "https://a.example:8443", RELAY]))
        self.assertEqual(host.csp("base"), f"base; frame-src 'self' https://a.example:8443 {RELAY}")
        bad = ["https://a.example; script-src *", "https://*", "*", "https://a.example/x", "https:", "'unsafe-inline'", "https://a.example\n", None,
               "https://a.example b", "data:"]
        with contextlib.redirect_stderr(io.StringIO()):
            for b in bad:
                host.frames = [("a", lambda b=b: [b]), ("c", lambda: 1 / 0), ("d", lambda: [RELAY])]
                self.assertEqual(host.csp("base"), f"base; frame-src 'self' {RELAY}", repr(b))


def desk(modules, urls=URLS, public=None, env=None, windows=(), **conf):
    """test_decisions.Server with two PCs and the setting in the instance file."""
    s = td.Server()
    s.home.mkdir(parents=True, exist_ok=True)
    (s.home / "config.json").write_text(json.dumps({"projects": {}, "machines": {
        m: {"host": m, "shell": "cmd", "claude": "true", "place": p} if m in windows else {"host": "local", "shell": "posix", "claude": "true", "transport": "local", "place": p}
        for m, p in (("pc-a", "Atelier"), ("pc-b", "Salon"), ("pc-bad", "Grenier"))}}), encoding="utf-8")
    inst = Path(s.tmp.name) / "instance"
    inst.mkdir()
    s.instance = inst / "config.json"
    s.instance.write_text(json.dumps({"screen_urls": urls, "public_url": s.base if public is None else public, **conf}), encoding="utf-8")
    s.env.update(MAESTRO_INSTANCE=str(inst), MAESTRO_MODULES=modules)
    for k in ("MAESTRO_SCREEN_URLS", "MAESTRO_PUBLIC_URL"):
        s.env.pop(k, None)
    s.env.update(env(s) if env else {})
    s.start()
    return s


def two_pcs(s):
    """pc-a and pc-b at the same place, with different graphics cards; the requests of the tests come from a tunnel."""
    t = Path(s.tmp.name)
    (t / "ts.json").write_text("{}", encoding="utf-8")
    (t / "lieux.json").write_text(json.dumps({"ips": {"198.51.100.7": "studio"}, "machines": {"pc-a": "studio", "pc-b": "studio", "pc-bad": "maison"}}), encoding="utf-8")
    (s.home / "metrics.json").write_text(json.dumps({"machines": {n: {"at": time.time(), "cpu": 5, "hist": [], "disks": [], "ram": {"used": 2 ** 33, "total": 2 ** 35},
        "gpus": [{"name": f"NVIDIA GeForce RTX {g}", "util": 1, "mem_used": 1, "mem_total": 9, "temp": 40}]} for n, g in (("pc-a", 4070), ("pc-b", 4080))}}), encoding="utf-8")
    return {"MAESTRO_CF_PROXY": "127.0.0.0/8", "MAESTRO_TAILSCALE_STATUS": str(t / "ts.json"), "MAESTRO_LIEUX_FILE": str(t / "lieux.json"),
            "MAESTRO_PRESENCE_FILE": str(t / "web" / "presence.json")}


@unittest.skipUnless(tl and tl.VENV_PY.exists(), "venv de dispatch absent")
class Server(unittest.TestCase):
    def here(self, s, card, ip="198.51.100.7", ua="Windows"):
        import urllib.parse
        import urllib.request
        q = urllib.parse.quote(Here.ANGLE.format(card))
        r = urllib.request.Request(f"{s.base}/api/m/screen/here?gpu={q}", headers={"CF-Connecting-IP": ip, "User-Agent": ua})
        with urllib.request.urlopen(r, timeout=10) as a:
            return json.loads(a.read())["machine"]

    def test_pc_of_each_browser(self):
        s = self.serve("screen,presence", env=two_pcs)
        self.assertEqual([self.here(s, c) for c in (4070, 4080, 4090)], ["pc-a", "pc-b", ""])
        self.assertEqual(self.here(s, 4070, ip="203.0.113.9"), "", "another place")
        self.assertEqual(self.here(s, 4070, ua="Android Mobile"), "")

    def test_pc_unknown_without_presence(self):
        self.assertEqual(self.here(self.serve("screen", env=two_pcs), 4070), "")

    def state(self, s):
        import urllib.request
        with urllib.request.urlopen(s.base + "/api/state", timeout=10) as r:
            return json.loads(r.read())

    def serve(self, *a, **kw):
        s = desk(*a, **kw)
        self.addCleanup(s.close)
        return s

    def test_valid_addresses_then_change_without_restart(self):
        s = self.serve("screen")
        self.assertEqual(self.state(s)["screen_urls"], {"pc-a": URL_A, "pc-unknown": URLS["pc-unknown"]})
        s.instance.write_text(json.dumps({"screen_urls": {"pc-b": "https://b.example/"}}), encoding="utf-8")
        self.assertEqual(self.state(s)["screen_urls"], {"pc-b": "https://b.example/"})

    def test_setting_not_an_object(self):
        self.assertEqual(self.state(self.serve("screen", urls=["x"]))["screen_urls"], {})

    def test_module_off(self):
        s = self.serve("none")
        self.assertNotIn("screen_urls", self.state(s))
        self.assertEqual(self.csp(s), CSP)

    def csp(self, s, path="/"):
        import urllib.request
        with urllib.request.urlopen(s.base + path, timeout=10) as r:
            return r.headers["Content-Security-Policy"]

    def test_policy(self):
        s = self.serve("screen", urls={})
        self.assertEqual(self.csp(s), CSP)
        # set while the desk runs: next load of the page, and the page only
        s.instance.write_text(json.dumps({"screen_urls": URLS, "public_url": s.base}), encoding="utf-8")
        self.assertEqual(self.csp(s), f"{CSP}; frame-src 'self' {RELAY}")
        self.assertEqual(self.csp(s, "/app.js"), CSP)
        self.assertEqual(self.csp(s, "/api/state"), CSP)
        self.assertEqual(self.state(s)["screen_refused"], {"pc-unknown": "address"})

    def test_policy_unchanged_without_public_url(self):
        s = self.serve("screen", urls={"pc-a": URL_A}, public="")
        self.assertEqual((self.csp(s), self.state(s)["screen_refused"]), (CSP, {"pc-a": "public_url"}))


@unittest.skipUnless(td and tl.VENV_PY.exists(), "Linux and the venv of dispatch needed")
class ClipServer(unittest.TestCase):
    """POST /api/m/screen/clip, with a fake ssh: no real PC nor clipboard."""
    MARK = "s3cret-é€-marker"

    def serve(self, local="1", **conf):
        self.relay = FakeRelay()
        self.addCleanup(self.relay.close)
        self.log = tempfile.NamedTemporaryFile(prefix="screen-log-")
        self.addCleanup(self.log.close)
        real = subprocess.Popen
        with mock.patch.object(td.subprocess, "Popen", lambda *a, **k: real(*a, **{**k, "stdout": self.log, "stderr": self.log})):
            self.s = desk("screen", env=with_ssh(self, self.relay, local), windows=("pc-a", "pc-b"), **{"screen_clipboard": ["pc-a", "pc-bad", "nope", 5], **conf})
        self.addCleanup(self.s.close)
        self.session = str(uuid.uuid4())

    def call(self, op, text=None, headers=None, **more):
        body = {"machine": "pc-a", "session": self.session, "op": op, **({} if text is None else {"text": text}), **more}
        h = {"Content-Type": "application/json", "X-Maestro": "1", "Origin": self.s.base, "Sec-Fetch-Site": "same-origin", **(headers or {})}
        req = urllib.request.Request(self.s.base + "/api/m/screen/clip", json.dumps(body).encode(), {k: v for k, v in h.items() if v})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_both_ways(self):
        self.serve()
        with urllib.request.urlopen(self.s.base + "/api/state", timeout=10) as r:
            self.assertEqual(json.loads(r.read())["screen_clipboard"], ["pc-a"], "known, Windows, over SSH")
        pc = self.relay.pc
        pc.put("already there")
        self.assertEqual(self.call("arm")[0], 410, "not opened")
        self.assertEqual(self.call("open"), (200, {"state": "ok"}))
        self.assertEqual(self.call("paste", self.MARK), (200, {"state": "set"}))
        self.assertEqual(pc.text, self.MARK)
        self.assertEqual(self.call("arm"), (200, {"state": "ok"}))
        pc.put(self.MARK + "\n2")
        self.assertEqual(self.call("copy"), (200, {"state": "text", "text": self.MARK + "\n2"}))
        pc.put(self.MARK, "secret")
        self.call("arm")
        pc.put(self.MARK, "secret")
        self.assertEqual(self.call("copy"), (200, {"state": "secret"}))
        self.assertEqual(self.call("paste", self.MARK), (200, {"state": "kept"}))
        pc.put("x")
        self.call("mark")
        big = "é" * 1_000_000
        self.assertEqual((self.call("paste", big), pc.text == big), ((200, {"state": "set"}), True))
        self.assertEqual(self.call("paste", "x" * 1_000_001)[0], 400)
        # helper lost: said once, closed, opened again
        pc.there = False
        code, out = self.call("paste", self.MARK)
        self.assertEqual(code, 503)
        self.assertNotIn("s3cret", str(out))
        self.assertEqual(self.call("ping")[0], 410)
        self.assertEqual(self.call("open")[0], 503)
        pc.there = True
        self.assertEqual(self.call("open")[0], 200)
        self.assertEqual((self.call("close")[0], self.call("ping")[0]), (200, 410))
        # failures in the journal: PC and reason
        said = [x for x in Path(self.log.name).read_text(encoding="utf-8").splitlines() if x.startswith("module screen: clipboard")]
        gone = "module screen: clipboard of pc-a, ping failed: connection closed"
        self.assertEqual(said, [gone.replace("ping", "arm"), "module screen: clipboard of pc-a, paste failed: request not understood",
                                "module screen: clipboard of pc-a, paste failed: connection to the PC lost (code 0)", gone,
                                "module screen: clipboard of pc-a, open failed: nobody signed in on the PC, or helper task missing (code 3)", gone])
        # nothing of it in the log nor in the files of the desk
        self.assertIn(b"/api/m/screen/clip", Path(self.log.name).read_bytes())
        for f in [Path(self.log.name), *(x for x in Path(self.s.tmp.name).rglob("*") if x.is_file())]:
            data = f.read_bytes()
            self.assertFalse(b"s3cret" in data or base64.b64encode(self.MARK.encode())[:10] in data, f)

    def test_refused(self):
        self.serve()
        for h in ({"Sec-Fetch-Site": None}, {"Sec-Fetch-Site": "same-site"}, {"Authorization": "Bearer x"}):
            self.assertEqual(self.call("open", headers=h)[0], 403, h)
        self.assertGreaterEqual(self.call("open", headers={"Origin": "https://evil.example.com"})[0], 400)
        for more, code in (({"machine": "pc-b"}, 404), ({"machine": "pc-bad"}, 404), ({"machine": ["pc-a"]}, 404), ({"session": "x"}, 400), ({"op": "read"}, 400),
                           ({"text": "x"}, 400)):
            self.assertEqual(self.call(**{"op": "open", **more})[0], code, more)
        self.call("open")
        for bad in ({"text": ""}, {"text": 5}, {}):
            self.assertEqual(self.call(**{"op": "paste", **bad})[0], 400, bad)
        self.assertEqual(set(self.relay.pc.ops), {"ping", "mark"}, "nothing reached the PC")
        self.relay.pc.state = "busy"
        self.call("arm")
        self.relay.pc.put("x", "busy")
        self.assertEqual(self.call("copy"), (200, {"state": "busy"}))
        said = Path(self.log.name).read_text(encoding="utf-8")
        self.assertIn("clipboard of an unknown PC, open failed: not set for this machine", said)
        self.assertIn("clipboard of pc-a, copy failed: clipboard of the PC used by another program", said)
        self.assertNotIn("pc-b", said, "a name of the request is not repeated")

    def test_silent_pc_in_the_journal(self):
        self.serve()
        self.call("open")
        self.relay.pc.lag = 8
        self.assertEqual(self.call("paste", self.MARK)[0], 503)
        said = Path(self.log.name).read_text(encoding="utf-8")
        self.assertIn("clipboard of pc-a, paste failed: no answer from the PC in time", said)
        self.assertNotIn("s3cret", said)

    def test_only_through_cloudflare_access(self):
        self.serve(local="")
        self.assertEqual(self.call("open")[0], 403)
        self.assertEqual(self.relay.pc.ops, [])

    def test_off_by_default(self):
        self.serve(screen_clipboard=[])
        self.assertEqual(self.call("open")[0], 404)


class ClipRules(unittest.TestCase):
    """screen_clip.py without a server."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("screen_clip_t", ROOT / "modules" / "screen" / "screen_clip.py")
        cls.clip = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.clip)

    def test_caller(self):
        good = {"Origin": "https://desk.example.com", "Sec-Fetch-Site": "same-origin"}

        def ask(who, ip="203.0.113.5", **h):
            app = types.SimpleNamespace(BINDS=["198.51.100.2"], AUTH=types.SimpleNamespace(identify=lambda i, x: who))
            return self.clip.caller(app, types.SimpleNamespace(headers={**good, **h}, client_address=(ip, 1)))
        self.assertEqual(ask("cloudflare:a@example.com"), "cloudflare:a@example.com")
        for who, ip, h in (("tailscale:a@example.com", "203.0.113.5", {}), ("token", "203.0.113.5", {}), ("none", "203.0.113.5", {}), (None, "203.0.113.5", {}),
                           ("cloudflare:a", "127.0.0.1", {}), ("cloudflare:a", "::ffff:127.0.0.1", {}), ("cloudflare:a", "198.51.100.2", {}), ("cloudflare:a", "", {}),
                           ("cloudflare:a", "203.0.113.5", {"Authorization": "Bearer x"}), ("cloudflare:a", "203.0.113.5", {"Origin": None}),
                           ("cloudflare:a", "203.0.113.5", {"Sec-Fetch-Site": "same-site"})):
            with self.assertRaises(self.clip.Refused, msg=(who, ip, h)):
                ask(who, ip, **h)

    def test_machines(self):
        reg = {"a": {"host": "a", "shell": "cmd"}, "b": {"host": "b", "shell": "powershell"}, "c": {"host": "c", "shell": "posix"},
               "d": {"host": "d", "shell": "cmd", "transport": "local"}, "e": {"shell": "cmd"}}
        self.assertEqual(self.clip.machines(["b", "a", "a", "c", "d", "e", "f", None, []], reg), ["b", "a"])

    def test_same_limits(self):
        js, cs = (ROOT / "modules/screen/static/screen.js").read_text(encoding="utf-8"), (ROOT / "tools/desk-clip/desk-clip.cs").read_text(encoding="utf-8")
        self.assertEqual({int(re.search(r"CLIP_MAX = (\d+)", js)[1]), int(re.search(r"TextMax = (\d+)", cs)[1])}, {self.clip.TEXT_MAX})

    def test_page_script_says_nothing(self):
        self.assertNotRegex((ROOT / "modules/screen/clip.js").read_text(encoding="utf-8"), r"console\.|localStorage|sessionStorage|fetch\(|clipboard\.read")


class FakePC:
    """PC displayed: its clipboard, its helper (same answers as tools/desk-clip/desk-clip.cs), what its programs do of the keys."""

    def __init__(self):
        self.text, self.seq, self.state = "", 1, "text"
        self.mark = self.armed = None
        self.keys, self.pasted, self.ops, self.got = [], [], [], []
        self.copies = "from the PC"  # what Ctrl+C copies there; None = nothing selected
        self.lag = 0     # seconds before each answer
        self.there = True
        self.ctrl = False
        self.lock = threading.RLock()

    def put(self, text, state="text"):
        with self.lock:
            self.text, self.state, self.seq = text, state, self.seq + 1

    def key(self, k):
        with self.lock:
            self.keys.append(k)
            if k.endswith("ControlLeft"):
                self.ctrl = k[0] == "+"
            elif k in ("+KeyC", "+KeyX") and self.ctrl and self.copies is not None:
                self.put(self.copies, self.state)
            elif k == "+KeyV":
                self.pasted.append(self.text if self.ctrl else "(letter v)")
        return "ok"

    def line(self, body):
        if not self.there:
            return ""
        out = self.do(*body.split())
        time.sleep(self.lag)
        return out

    def do(self, n, op, *more):
        self.ops.append(op)
        if op == "copy":
            end = time.time() + 1
            while self.seq == self.armed and time.time() < end:
                time.sleep(0.02)
        with self.lock:
            if op == "mark":
                self.mark = self.seq
            elif op == "arm":
                self.armed = self.seq
            elif op == "copy":
                if self.seq == self.armed:
                    return n + " none"
                if self.state != "text":
                    return f"{n} {self.state}"
                self.mark = self.seq
                return f"{n} text " + base64.b64encode(self.text.encode()).decode()
            elif op == "paste":
                if self.seq != self.mark:
                    return n + " kept"
                self.got.append(base64.b64decode(more[0]).decode())
                self.put(self.got[-1])
                self.mark = self.seq
                return n + " set"
        return n + " ok"


FAKE_SSH = """#!%s
import sys, urllib.request
if not sys.argv[-1].endswith("desk-clip.exe relay"):
    sys.exit(255)
def ask(line):
    return urllib.request.urlopen("%s/pc", line, timeout=20).read()
print("Welcome to this PC", flush=True)
if not ask(b"0 ping"):
    sys.exit(3)
print("0 ready 1", flush=True)
for line in sys.stdin.buffer:
    out = ask(line)
    if not out:
        break
    print(out.decode(), flush=True)
"""


def with_ssh(case, relay, local="1"):
    """env of desk(): fake ssh in front of the others."""
    d = tempfile.TemporaryDirectory(prefix="screen-ssh-")
    case.addCleanup(d.cleanup)
    f = Path(d.name) / "ssh"
    f.write_text(FAKE_SSH % (sys.executable, relay.origin))
    f.chmod(0o755)
    return lambda s: {"PATH": d.name + os.pathsep + os.environ.get("PATH", ""), "MAESTRO_CLIP_TEST_LOCAL": local}


class FakeRelay:
    """Page of a remote-screen tool: tells the server when it loads and when it is left, asks the parent for the keyboard on
    each click of its « full screen » version (same message, sent like a real relay after its own request)."""
    PAGE = b"""<!doctype html><title>fake</title><body style="margin:0;height:100vh"><script>
      fetch('/hit/load', {method: 'POST'});
      addEventListener('beforeunload', () => navigator.sendBeacon('/hit/stop'));
      for (const n of ['pointerdown', 'pointerup', 'mousedown', 'mouseup', 'click', 'touchstart']) addEventListener(n, () => fetch('/ev/' + n, {method: 'POST'}));
      if (location.search.includes('full')) addEventListener('click', async () => { // button of the page itself
        try { await document.body.requestFullscreen(); } catch (e) { fetch('/ev/refused', {method: 'POST'}); }
        parent.postMessage({type: 'REQUEST_KEYBOARD_LOCK', requestId: 'r1', keys: undefined}, '*'); });
      </script></body>"""

    # `?pic=`: a picture, red on the left and blue on the right (16:9), drawn in every way a tool may draw it, and still.js
    # as installed. late: first picture on /go; blank: nothing ever drawn; silent: says it is there, never answers.
    PIC = """<!doctype html><title>pic</title><script src="/still.js" data-desk="%s"></script><body style="margin:0;background:#000"><script>
      fetch('/hit/load', {method: 'POST'});
      addEventListener('beforeunload', () => navigator.sendBeacon('/hit/stop'));
      const kind = '%s', W = 640, H = 360, c = document.createElement('canvas'); c.width = W; c.height = H; c.style.cssText = 'width:100%%;height:100vh;object-fit:contain';
      const two = (x) => { x.fillStyle = '#f00'; x.fillRect(0, 0, W / 2, H); x.fillStyle = '#00f'; x.fillRect(W / 2, 0, W / 2, H); };
      const loop = (fn) => { const go = () => { fn(); requestAnimationFrame(go); }; go(); };
      if (kind === 'webgl') {
        document.body.append(c); const g = c.getContext('webgl'); g.enable(g.SCISSOR_TEST);
        loop(() => { g.scissor(0, 0, W / 2, H); g.clearColor(1, 0, 0, 1); g.clear(g.COLOR_BUFFER_BIT); g.scissor(W / 2, 0, W / 2, H); g.clearColor(0, 0, 1, 1); g.clear(g.COLOR_BUFFER_BIT); });
      } else if (kind === 'worker') {
        document.body.append(c); const o = c.transferControlToOffscreen();
        new Worker(URL.createObjectURL(new Blob(['onmessage = (e) => { const x = e.data.getContext("2d"), W = 640, H = 360, two = ' + two + '; setInterval(() => two(x), 30); }']))).postMessage(o, [o]);
      } else if (kind === 'video') {
        const x = c.getContext('2d'); loop(() => two(x));
        const v = document.createElement('video'); v.muted = v.autoplay = true; v.style.cssText = c.style.cssText; v.srcObject = c.captureStream(30); document.body.append(v); v.play();
      } else if (kind === 'late') {
        document.body.append(c);
        (async () => { while (!(await (await fetch('/go')).json())) await new Promise((r) => setTimeout(r, 100)); two(c.getContext('2d')); })();
      } else if (kind !== 'none') { document.body.append(c); if (kind !== 'blank') two(c.getContext('2d')); }
      if (kind === 'big') { c.width = 5000; c.height = 4000; const x = c.getContext('2d'); x.scale(5000 / W, 4000 / H); two(x); }
      </script></body>"""

    # `?pic=keys`: listens like a real tool (on the document, keys down only once, own paste handler), one request at a time
    KEYS = """<!doctype html><title>keys</title><script src="/still.js" data-desk="%s"></script><body style="margin:0;height:100vh"><input id="own"><script>
      const tell = (k) => { const x = new XMLHttpRequest(); x.open('POST', '/key', false); x.send(k); }, down = new Set();
      fetch('/hit/load', {method: 'POST'});
      document.addEventListener('keydown', (e) => { if (e.target.id === 'own') return; e.preventDefault(); if (!down.has(e.code)) { down.add(e.code); tell('+' + e.code); } });
      document.addEventListener('keyup', (e) => { if (e.target.id === 'own') return; e.preventDefault(); if (down.delete(e.code)) tell('-' + e.code); });
      document.addEventListener('paste', (e) => { if (e.target.id !== 'own') tell('typed'); });
      addEventListener('blur', () => { for (const k of down) tell('-' + k); down.clear(); });
      </script></body>"""

    def __init__(self):
        self.pc = FakePC()
        self.desk = ""  # origin given to still.js
        self.go = True  # kind `late`: draws
        self.silent = False
        self.expired = False  # True: the page sends to the sign-in of another site (`login`), whose /renew signs in and comes back
        self.delay = 0  # seconds before the page is sent
        relay = self
        self.hits = hits = []
        self.events = events = []  # pointer events received by the page

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                page = FakeRelay.PAGE
                time.sleep(relay.delay)
                if self.path == "/renew":
                    relay.expired = False
                    return self.go(relay.origin + "/?host=1")
                kind = "text/html"
                if self.path == "/go":
                    page, kind = json.dumps(relay.go).encode(), "application/json"
                elif self.path == "/still.js":
                    kind = "text/javascript"
                    page = b"\n".join(p.read_bytes() for p in still_install.SOURCES)
                    if relay.silent:
                        page = page.replace(b"grab(e.data.requestId,", b"void (e.data.requestId,")
                elif "pic=keys" in self.path:
                    page = (FakeRelay.KEYS % relay.desk).encode()
                elif "pic=" in self.path:
                    page = (FakeRelay.PIC % (relay.desk, self.path.split("pic=")[1])).encode()
                if self.path == "/login":
                    page = b"<!doctype html><title>login</title>"
                elif relay.expired:
                    return self.go(relay.login + "/login")
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(page)))
                self.end_headers()
                self.wfile.write(page)

            def go(self, url):
                self.send_response(302)
                self.send_header("Location", url)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                if self.path in ("/pc", "/key"):  # helper of the PC, through the fake ssh; key received by the page of the tool
                    out = (relay.pc.line(body) if self.path == "/pc" else relay.pc.key(body)).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(out)))
                    self.end_headers()
                    self.wfile.write(out)
                    return
                (events if self.path.startswith("/ev/") else hits).append(self.path.rsplit("/", 1)[1])
                self.send_response(204)
                self.end_headers()

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        self.origin = f"http://127.0.0.1:{self.srv.server_port}"
        self.login = f"http://localhost:{self.srv.server_port}"  # other site
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()

    def wait(self, want, timeout=10):
        end = time.time() + timeout
        while self.hits != want and time.time() < end:
            time.sleep(0.1)
        return list(self.hits)


@unittest.skipUnless(tl and tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Desk(unittest.TestCase):
    def open(self, modules, w=1600, h=1000, mobile=False):
        self.s = desk(modules)
        self.addCleanup(self.s.close)
        prof = tempfile.TemporaryDirectory(prefix="screen-cdp-")
        self.addCleanup(prof.cleanup)
        self.b = tl.Cdp(prof.name)
        self.addCleanup(self.b.close)
        self.b.screen(w, h, mobile)
        self.b.goto(self.s.base + "/")
        self.b.wait("!!window.Maestro?.modules?.ready && document.querySelectorAll('.pcs-ln').length === 3", 30)
        if not self.b.js("isPhone()"):
            own_cards(self.b, 3)

    def actions(self, sel=BTN):
        return self.b.js(f"[...document.querySelectorAll('{sel}')].map((a) => [a.closest('[data-obj]').dataset.obj, a.tagName])")

    def test_action_on_the_configured_pc_only(self):
        self.open("screen")
        self.assertEqual(self.actions(".hact"), [["m:pc-a", "BUTTON"]])
        self.assertIn("Atelier", self.b.js(f"document.querySelector('{BTN}').title"))
        # card rewritten (place renamed): the button stays
        self.b.js("D.machines.find((m) => m.name === 'pc-a').place = 'Bureau'; delete sigs.machines; renderMachines()")
        self.assertEqual(self.actions(), [["m:pc-a", "BUTTON"]])
        # address changed in the instance: the card follows without a reload
        self.s.instance.write_text(json.dumps({"screen_urls": {"pc-b": "https://b.example/"}, "public_url": self.s.base}), encoding="utf-8")
        self.b.wait(f"document.querySelector('{BTN}')?.closest('[data-obj]').dataset.obj === 'm:pc-b'", 20)
        self.assertEqual(self.actions(), [["m:pc-b", "BUTTON"]])

    def test_link_of_another_module(self):
        """desk.cardLink (a real outside site): native link, no other click handler of the desk takes it over."""
        self.open("screen")
        self.b.js("""Maestro.modules.define('other', (desk) => { desk.cardLink({id: 'site', place: 'state', icon: 'screen', label: 'Site', title: () => 'Site', href: (m) => (m.name === 'pc-b' ? 'https://site.example/' : '')}); desk.cardsChanged(); }); 1""")
        self.b.wait("document.querySelectorAll('[data-card-link=\"other:site\"]').length === 1", 5)
        self.b.js("""window.__clicked = null; document.addEventListener('click', (e) => { const a = e.target.closest('a'); window.__clicked = [a?.getAttribute('href'), a?.target, a?.rel, e.defaultPrevented]; e.preventDefault(); });
          document.querySelector('[data-card-link="other:site"]').click()""")
        self.assertEqual(self.b.js("window.__clicked"), ["https://site.example/", "_blank", "noopener noreferrer", False])

    def test_module_off(self):
        self.open("none")
        self.assertEqual(self.b.js("document.querySelectorAll('[data-card-link], .m-links, .hact').length"), 0)
        self.assertEqual(self.b.js("document.querySelectorAll('.machine .hero .h1 > .st').length"), 3)


@unittest.skipUnless(tl and tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Window(unittest.TestCase):
    """Window of the desk, with a fake relay on another port (no real video)."""
    BTN = "[data-card-btn=\"screen:window\"][data-machine=\"pc-a\"]"
    WIN = "[data-obj=\"screen:pc-a\"]"
    X = "Maestro.modules.get('screen')"

    def open(self, w=1600, h=1000, mobile=False, public=None, urls=None, full_page=False, modules="screen", pic="", **conf):
        self.relay = FakeRelay()
        self.addCleanup(self.relay.close)
        urls = urls or {"pc-a": self.relay.origin + ("/?pic=" + pic if pic else "/?full=1" if full_page else "/?host=1"), "pc-b": self.relay.origin + "/?host=2"}
        self.s = desk(modules, urls=urls, public=public, **conf)
        self.relay.desk = self.s.base
        self.addCleanup(self.s.close)
        prof = tempfile.TemporaryDirectory(prefix="screen-win-")
        self.addCleanup(prof.cleanup)
        self.b = tl.Cdp(prof.name)
        self.addCleanup(self.b.close)
        self.b.screen(w, h, mobile)
        self.load()

    def load(self):
        self.b.goto(self.s.base + "/")
        self.b.wait("!!window.Maestro?.modules?.ready && document.querySelectorAll('.pcs-ln').length === 3", 30)
        if not self.b.js("isPhone()"):
            own_cards(self.b, 3)
        # keyboard capture recorded, never real
        self.b.js("""window.__kb = []; Object.defineProperty(navigator, 'keyboard', {configurable: true, value: {
          lock: (k) => { window.__kb.push(['lock', k ?? null]); return Promise.resolve(); }, unlock: () => { window.__kb.push(['unlock']); }}}); 1""")

    def show(self):
        self.b.js(f"document.querySelector('{self.BTN}').click()")
        self.assertEqual(self.relay.wait(["load"]), ["load"])

    def frames(self):
        return self.b.js("[...document.querySelectorAll('.scr-win iframe')].map((f) => [f.getAttribute('src'), f.getAttribute('sandbox'), f.getAttribute('allow')])")

    def center(self, sel):
        return self.b.js(f"(() => {{ const r = document.querySelector('{sel}').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")

    def click(self, x, y):
        for ty, n in (("mouseMoved", 0), ("mousePressed", 1), ("mouseReleased", 0)):
            self.b.page("Input.dispatchMouseEvent", type=ty, x=x, y=y, button="left" if ty != "mouseMoved" else "none", clickCount=1, buttons=n)

    def test_open_then_close(self):
        self.open()
        self.assertEqual(sorted(self.actions()), [["m:pc-a", "BUTTON"], ["m:pc-b", "BUTTON"]])
        self.assertEqual(self.b.js(f"document.querySelector('{self.BTN}').textContent === i18n.t('ui.ecran_titre')"), True)
        self.show()
        self.assertEqual(self.frames(), [[self.relay.origin + "/?host=1", "allow-scripts allow-same-origin allow-forms allow-pointer-lock",
                                          "local-network; autoplay"]])
        self.assertEqual(self.b.js(f"document.querySelectorAll('{self.WIN} a').length"), 0, "no link out of the app")
        self.assertEqual(self.b.js(f"[laySafe(), document.querySelector('{self.WIN} .scr-off').hidden]"), [False, True], "no page reload meanwhile")
        self.b.js(f"document.querySelector('{self.BTN}').click()")  # again: the same window
        self.assertEqual(len(self.frames()), 1)
        n = self.b.js("history.length")
        self.b.js(f"document.querySelector('{self.WIN} .win-x').click()")
        self.assertEqual(self.b.js("[!!wins['screen:pc-a'], objs.has('screen:pc-a')]"), [False, False])
        self.assertEqual(self.relay.wait(["load", "stop"]), ["load", "stop"], "the page is left cleanly")
        self.b.wait("!document.querySelector('.scr-win') && !document.querySelector('.scr-win iframe')", 5)
        self.assertEqual(self.b.js("[history.length, laySafe()]"), [n, True])

    def at(self, card, delay=0):
        """Browser on the PC that has this graphics card, behind the tunnel; `delay`: ms before the desk knows it."""
        self.b.page("Network.enable")
        self.b.page("Network.setExtraHTTPHeaders", headers={"CF-Connecting-IP": "198.51.100.7"})
        self.b.page("Page.enable")
        self.b.page("Page.addScriptToEvaluateOnNewDocument", source=f"""HTMLCanvasElement.prototype.getContext = ((real) => function (kind, ...a) {{
            return kind !== 'webgl' ? real.call(this, kind, ...a) : {{ getExtension: (n) => (n === 'WEBGL_debug_renderer_info' ? {{ UNMASKED_RENDERER_WEBGL: 1 }} : null), getParameter: () => {json.dumps(Here.ANGLE.format(card))} }}; }})(HTMLCanvasElement.prototype.getContext);
          window.fetch = ((real) => async (u, ...a) => {{ if (String(u).includes('/screen/here')) await new Promise((r) => setTimeout(r, {delay})); return real(u, ...a); }})(window.fetch);""")
        self.load()

    ACTS = "[...document.querySelectorAll('.hact')].map((e) => [e.closest('[data-obj]').dataset.obj, e.tagName, !!e.disabled, e.title === i18n.t('ui.ecran_ce_pc'), e.querySelectorAll('svg path').length]).sort()"

    def test_never_on_itself(self):
        self.open(modules="screen,presence", env=two_pcs)
        self.show()  # PC not known: as before; the card is kept in the layout
        self.b.wait("!saveTimer", 10)
        time.sleep(2)  # layout sent
        self.relay.hits.clear()
        self.at(4070, delay=1500)
        self.b.wait(f"!!document.querySelector('{self.WIN}')", 10)
        self.b.js("MOD.types.screen.box.open('screen:pc-a')")  # before the answer: waits
        self.b.wait(f"document.querySelector('{self.BTN}').disabled", 10)
        self.assertEqual(self.b.js(self.ACTS), [["m:pc-a", "BUTTON", True, True, 1], ["m:pc-b", "BUTTON", False, False, 1]], "disabled, not struck through")
        # card already there: the sentence, no stream, whatever asks for it
        self.b.js(f"{self.X}.open('pc-a'); MOD.types.screen.box.open('screen:pc-a'); winMin('screen:pc-a', true); winMin('screen:pc-a', false); document.querySelector('{self.WIN} [data-scr=show]').click()")
        self.assertEqual(self.b.js(f"(() => {{ const q = (s) => document.querySelector('{self.WIN} ' + s); return [q('.scr-txt').textContent === i18n.t('ui.ecran_ce_pc'), q('.scr-off').hidden, q('[data-scr=show]').hidden]; }})()"), [True, False, True])
        # filed in a box, then taken out
        self.b.js("boxStore('screen:pc-a')")
        self.b.js("MOD.types.screen.box.open('screen:pc-a')")
        time.sleep(2)
        self.assertEqual((self.frames(), [h for h in self.relay.hits if h == "load"]), ([], []))
        # no card: a sentence
        self.b.js(f"document.querySelector('{self.WIN} .win-x').click()")
        self.b.js(f"{self.X}.open('pc-a')")
        self.assertEqual(self.b.js("[objs.has('screen:pc-a'), document.querySelector('#toast').textContent.startsWith(i18n.t('ui.ecran_ce_pc')), !!document.querySelector('#toast button')]"), [False, True, False])

    def test_other_pc_of_the_same_place(self):
        self.open(modules="screen,presence", env=two_pcs)
        self.at(4080)
        self.b.wait("[...document.querySelectorAll('.hact')].some((e) => e.disabled)", 10)
        self.assertEqual(self.b.js(self.ACTS), [["m:pc-a", "BUTTON", False, False, 1], ["m:pc-b", "BUTTON", True, True, 1]], "its own action is disabled")
        self.show()

    def test_answer_that_never_comes(self):
        """The desk does not know the PC in time: the screen opens; known later: the stream stops."""
        self.open(modules="screen,presence", env=two_pcs)
        self.at(4070, delay=6000)
        self.show()
        self.assertEqual(self.relay.wait(["load", "stop"]), ["load", "stop"])
        self.b.wait(f"!document.querySelector('{self.WIN} iframe')", 5)

    def test_fold(self):
        self.open()
        self.show()
        # unfolded in time: same stream
        self.b.js(f"{self.X}.opts.foldMs = 1500; winMin('screen:pc-a', true); winMin('screen:pc-a', false)")
        time.sleep(2)
        self.assertEqual(self.relay.hits, ["load"])
        self.b.js("winMin('screen:pc-a', true)")
        self.assertEqual(self.relay.wait(["load", "stop"]), ["load", "stop"])
        self.b.wait("!document.querySelector('.scr-win iframe')", 5)
        self.b.js("winMin('screen:pc-a', false)")
        self.assertEqual(self.relay.wait(["load", "stop", "load"]), ["load", "stop", "load"])
        self.assertEqual(self.b.js(f"{self.X}.opts.foldMs"), 1500)

    def cut_then_back(self, away, back):
        """Out of sight for less than the delay: same stream; longer: cut; back: started again by itself."""
        self.relay.hits.clear()
        self.b.js(f"{self.X}.opts.foldMs = 3000; 1")
        self.b.js(away)
        time.sleep(1.2)
        self.b.js(back)
        time.sleep(3.5)
        self.assertEqual(self.relay.hits, [], "short absence")
        self.b.js(away)
        self.assertEqual(self.relay.wait(["stop"]), ["stop"])
        self.b.wait("!document.querySelector('.scr-win iframe')", 5)
        self.assertEqual(self.b.js("laySafe()"), False, "no page reload: the screen must come back by itself")
        time.sleep(1.5)
        self.assertEqual(self.relay.hits, ["stop"], "nothing while out of sight")
        self.b.js(back)
        self.assertEqual(self.relay.wait(["stop", "load"]), ["stop", "load"])

    HIDE = "Object.defineProperty(document, 'hidden', {configurable: true, get: () => %s}); document.dispatchEvent(new Event('visibilitychange')); 1"

    def test_out_of_sight(self):
        self.open()
        self.show()
        self.b.settle()
        self.b.js("stopAnim(); window.__v = {...V}; 1")
        back = "stopAnim(); Object.assign(V, window.__v); applyView(); 1"
        self.cut_then_back("stopAnim(); V.x += 20000; applyView(); 1", back)
        self.cut_then_back("stopAnim(); V.z = 0.15; { const p = pos['screen:pc-a']; V.x = 200 - p[0] * V.z; V.y = 200 - p[1] * V.z; } applyView(); 1", back)
        self.cut_then_back(self.HIDE % "true", self.HIDE % "false")

    def test_view_passing_over(self):
        """Partly in view: goes on. Cut, then seen for an instant only: not started again."""
        self.open()
        self.show()
        self.b.settle()
        self.b.js(f"{self.X}.opts.foldMs = 500; stopAnim(); window.__x = V.x; {{ const r = document.querySelector('{self.WIN}').getBoundingClientRect(); V.x += innerWidth - r.left - 60; }} applyView(); 1")
        time.sleep(2)
        self.assertEqual(self.relay.hits, ["load"])
        self.b.js("V.x += 20000; applyView(); 1")
        self.assertEqual(self.relay.wait(["load", "stop"]), ["load", "stop"])
        self.b.js("V.x -= 20000; applyView(); setTimeout(() => { V.x += 20000; applyView(); }, 150); 1")
        time.sleep(1.5)
        self.assertEqual(self.relay.hits, ["load", "stop"])

    def test_full_screen_is_never_cut(self):
        self.open()
        self.show()
        self.b.js(f"{self.X}.opts.foldMs = 500; 1")
        self.full()
        self.b.wait("!!document.fullscreenElement", 10)
        self.b.js("stopAnim(); window.__x = V.x; V.x += 20000; applyView(); 1")  # the card behind is out of the view
        time.sleep(2)
        self.assertEqual(self.relay.hits, ["load"])
        self.b.js("V.x = window.__x; applyView(); 1")
        self.b.js(self.HIDE % "true")
        self.assertEqual(self.relay.wait(["load", "stop"]), ["load", "stop"], "tab hidden: cut in full screen too")
        self.b.wait("!document.fullscreenElement", 5)
        self.b.js(self.HIDE % "false")
        self.assertEqual(self.relay.wait(["load", "stop", "load"]), ["load", "stop", "load"])

    def test_default_delay(self):
        self.open()
        self.assertEqual(self.b.js(f"{self.X}.opts.foldMs"), 30000)

    def test_reload_does_not_start_the_stream(self):
        self.open()
        self.show()
        self.b.wait("!saveTimer", 10)
        time.sleep(2)  # layout sent
        self.load()
        self.b.wait(f"!!document.querySelector('{self.WIN}')", 10)
        time.sleep(3)  # a poll
        self.assertEqual(self.frames(), [])
        self.assertEqual(self.b.js(f"[document.querySelector('{self.WIN} .win-name').textContent === i18n.t('ui.ecran_de_0', 'Atelier'), phTitle('screen:pc-a', true) === i18n.t('ui.ecran_de_0', 'Atelier')]"),
                         [True, True], "place of the PC, not its registry name")
        self.assertEqual(self.relay.hits.count("load"), 1)
        self.b.js("winMin('screen:pc-a', true); winMin('screen:pc-a', false)")  # folded by hand: not a cut stream
        self.assertEqual(self.frames(), [])
        self.b.js(f"document.querySelector('{self.WIN} [data-scr=show]').click()")
        self.b.wait("document.querySelectorAll('.scr-win iframe').length === 1", 5)

    def test_click_in_the_image_brings_to_front(self):
        self.open()
        self.show()
        self.b.js("Maestro.modules.get('screen').open('pc-b')")
        # side by side, whole in view
        self.b.js("""for (const [i, n] of ['pc-a', 'pc-b'].entries()) { const id = 'screen:' + n, el = objs.get(id); el.style.width = '600px'; el.style.height = '400px'; pos[id] = [i * 640, 0]; placeObj(id); }
          stopAnim(); V.z = 1; V.x = 100; V.y = 100; applyView(); toFront('screen:pc-b'); 1""")
        self.b.settle()
        self.click(*self.center(self.WIN + " iframe"))
        self.b.wait("order.at(-1) === 'screen:pc-a'", 5)
        self.click(*self.center('[data-obj="screen:pc-b"] iframe'))  # from one frame to the other
        self.b.wait("order.at(-1) === 'screen:pc-b'", 5)
        self.click(*self.center('[data-obj="screen:pc-a"] .win-name'))  # desk: the frame gives the focus back
        self.assertNotEqual(self.b.js("document.activeElement.tagName"), "IFRAME")

    def test_full_screen_and_keyboard(self):
        self.open()
        self.show()
        self.b.page("Runtime.evaluate", expression=f"document.querySelector('{self.WIN} [data-scr=full]').click()", userGesture=True)
        self.b.wait("document.fullscreenElement?.closest('.scr-win') && window.__kb.length", 10)
        self.assertEqual(self.b.js("[window.__kb, document.activeElement === document.fullscreenElement.querySelector('iframe')]"), [[["lock", None]], True])
        self.b.js("document.exitFullscreen()")
        self.b.wait("window.__kb.length === 2", 5)
        self.assertEqual(self.b.js("window.__kb[1]"), ["unlock"])

    EXIT = ".scr-exit"

    def leave_full_screen(self, enter, press):
        """Full screen entered with enter(), left with press(x, y) on the tab: same card, same frame, nothing sent to the page."""
        geo = f"JSON.stringify([document.querySelector('{self.WIN}').getBoundingClientRect(), document.querySelector('{self.WIN} iframe').getBoundingClientRect(), pos['screen:pc-a']])"
        self.b.settle()
        self.b.js(f"{self.X}.opts.exitMs = 1000; window.__f = document.querySelector('{self.WIN} iframe'); 1")
        before = self.b.js(geo)
        self.b.page("Input.dispatchMouseEvent", type="mouseMoved", x=5, y=900)  # not left over the tab by the previous exit
        enter()
        self.b.wait(f"document.fullscreenElement === window.__f.parentElement && document.querySelector('{self.EXIT}').classList.contains('on')", 10)
        text = f"[...document.querySelectorAll('{self.EXIT} span')].map((s) => s.getClientRects().length > 0)"
        self.assertEqual(self.b.js(text), [True, True], "with its text on entry")
        self.assertEqual(self.b.js("(() => { const r = window.__f.getBoundingClientRect(); return [r.x, r.y, r.width === innerWidth, r.height === innerHeight, getComputedStyle(window.__f).borderRadius]; })()"),
                         [0, 0, True, True, "0px"], "the picture fills the screen")
        self.b.wait(f"!document.querySelector('{self.EXIT}').classList.contains('on')", 5)
        self.assertEqual(self.b.js(text), [False, False], "small once the text is gone")
        x, y = self.center(self.EXIT)
        self.assertEqual(self.b.js(f"[document.elementFromPoint({x}, {y}).closest('{self.EXIT}') !== null, document.elementFromPoint({x}, 0).closest('{self.EXIT}') !== null]"),
                         [True, True], "above the frame, up to the edge")
        self.assertEqual(self.b.js("document.elementFromPoint(5, 0) === window.__f"), True, "the rest of the edge is the PC's")
        time.sleep(0.5)
        self.relay.events.clear()
        press(x, y)
        self.b.wait(f"!document.fullscreenElement && document.querySelector('{self.EXIT}').getClientRects().length === 0", 10)
        self.b.settle()
        time.sleep(0.5)
        self.assertEqual(self.relay.events, [], "nothing goes to the PC")
        self.assertEqual(self.relay.hits, ["load"], "same stream")
        self.assertEqual(self.b.js(f"document.querySelector('{self.WIN} iframe') === window.__f"), True)
        self.assertEqual(self.b.js(geo), before)
        self.assertEqual(self.b.js("document.activeElement.dataset.scr"), "full", "the keyboard is back on the card")

    def full(self):
        self.b.page("Runtime.evaluate", expression=f"document.querySelector('{self.WIN} [data-scr=full]').click()", userGesture=True)

    def test_exit_button(self):
        self.open()
        self.show()
        self.leave_full_screen(self.full, self.click)

    def test_exit_button_touch(self):
        self.open()
        self.b.page("Emulation.setTouchEmulationEnabled", enabled=True)
        self.show()

        def tap(x, y):
            self.b.page("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
            time.sleep(0.05)
            self.b.page("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        self.leave_full_screen(self.full, tap)

    def test_exit_button_keyboard(self):
        self.open()
        self.show()

        def enter_key(x, y):
            self.b.js(f"document.querySelector('{self.EXIT}').focus()")
            for ty in ("keyDown", "keyUp"):
                self.b.page("Input.dispatchKeyEvent", type=ty, key="Enter", code="Enter", windowsVirtualKeyCode=13, **({"text": "\r"} if ty == "keyDown" else {}))
        self.leave_full_screen(self.full, enter_key)

    def test_closed_in_full_screen(self):
        self.open()
        self.show()
        self.full()
        self.b.wait(f"document.fullscreenElement && document.querySelector('{self.EXIT}').getClientRects().length > 0", 10)
        self.b.js(f"document.querySelector('{self.WIN} .win-x').click()")
        self.b.wait(f"!document.fullscreenElement && !document.querySelector('{self.EXIT}')", 10)

    def test_exit_button_when_the_page_asked(self):
        self.open(full_page=True)
        self.show()
        self.leave_full_screen(lambda: self.click(*self.center(self.WIN + " iframe")), self.click)

    def test_messages(self):
        self.open()
        self.show()
        # asked without a click nor a key of the user, outside full screen: remembered, nothing captured, no full screen
        self.b.js(f"dispatchEvent(new MessageEvent('message', {{origin: '{self.relay.origin}', source: document.querySelector('.scr-win iframe').contentWindow, data: {{type: 'REQUEST_KEYBOARD_LOCK'}}}})); 1")
        time.sleep(1)
        self.assertEqual(self.b.js("[window.__kb, !!document.fullscreenElement]"), [[], False])
        self.b.page("Runtime.evaluate", expression=f"document.querySelector('{self.WIN} [data-scr=full]').click()", userGesture=True)
        self.b.wait("window.__kb.length === 1", 10)
        send = """((origin, source, data) => { window.__kb = []; dispatchEvent(new MessageEvent('message', {origin, source, data})); return window.__kb; })"""
        win, good = "document.querySelector('.scr-win iframe').contentWindow", "{type: 'REQUEST_KEYBOARD_LOCK', requestId: 'x', keys: ['Escape']}"
        me = f"'{self.relay.origin}'"
        self.assertEqual(self.b.js(f"{send}({me}, {win}, {good})"), [["lock", ["Escape"]]])
        for origin, source, data in (("'https://evil.example.com'", win, good), ("location.origin", "window", good), (me, "window", good), (me, "null", good),
                                     (me, win, "{type: 'OTHER'}"), (me, win, "null"), (me, win, "'REQUEST_KEYBOARD_LOCK'"),
                                     (me, win, "{type: 'REQUEST_KEYBOARD_LOCK', keys: [1]}"), (me, win, "{type: 'REQUEST_KEYBOARD_LOCK', keys: 'Escape'}")):
            self.assertEqual(self.b.js(f"{send}({origin}, {source}, {data})"), [], (origin, source, data))

    def test_address_not_in_the_policy(self):
        self.open()
        other = FakeRelay()
        self.addCleanup(other.close)
        self.b.js(f"D.screen_urls = {{'pc-a': '{other.origin}/'}}; Maestro.modules.get('screen').open('pc-a')")
        self.b.wait(f"!document.querySelector('{self.WIN} iframe') && !document.querySelector('{self.WIN} .scr-off').hidden", 5)
        self.assertEqual(other.hits, [])

    # ---------- pause ----------
    HOLD = WIN + ' [data-scr="hold"]'

    def hold(self, times=1):
        self.b.js(f"for (let i = 0; i < {times}; i++) document.querySelector('{self.HOLD}').click()")

    def paused(self):
        """[paused, frames in the page, resume shown on the button, text of the pause with the place of the PC]"""
        return self.b.js(f"[!!keptOf('screen:pc-a', 'paused'), document.querySelectorAll('.scr-win iframe').length, document.querySelector('{self.HOLD}').title === i18n.t('ui.ecran_reprise'), "
                         f"document.querySelector('{self.WIN} .scr-txt').textContent === i18n.t('ui.ecran_en_pause_0', 'Atelier') && !document.querySelector('{self.WIN} .scr-off').hidden]")

    PAUSED = [True, 0, True, True]
    PLACE = "JSON.stringify([pos['screen:pc-a'], wins['screen:pc-a'].w, wins['screen:pc-a'].h, order])"

    def pause(self, hits):
        self.hold()
        self.assertEqual(self.relay.wait(hits), hits, "the page is left: its session ends")
        self.b.wait("!document.querySelector('.scr-win iframe')", 5)
        self.assertEqual(self.paused(), self.PAUSED)

    def test_pause_then_resume(self):
        self.open()
        self.show()
        self.b.js(f"{self.X}.opts.foldMs = 500; 1")
        place = self.b.js(self.PLACE)
        self.assertEqual(self.b.js(f"(() => {{ const a = document.querySelector('{self.HOLD}'), b = document.querySelector('{self.WIN} .win-min'), r = a.getBoundingClientRect(), s = b.getBoundingClientRect(); "
                                   "return [a.tagName, a.title === i18n.t('ui.ecran_pause'), a.getAttribute('aria-label') === a.title, Math.abs(r.width - s.width) < 1, Math.abs(r.height - s.height) < 1, "
                                   "getComputedStyle(a).backgroundColor === getComputedStyle(b).backgroundColor, getComputedStyle(a).color === getComputedStyle(b).color]; })()"), ["BUTTON"] + [True] * 6)
        self.pause(["load", "stop"])
        self.assertEqual(self.b.js(self.PLACE), place)
        self.assertEqual(self.b.js("laySafe()"), True)
        # back in sight, unfolded, brought back by the card of the PC: still paused
        self.b.js(self.HIDE % "true")
        time.sleep(1.5)
        self.b.js(self.HIDE % "false")
        self.b.js("winMin('screen:pc-a', true)")
        time.sleep(1.5)
        self.b.js("winMin('screen:pc-a', false)")
        self.b.js(f"document.querySelector('{self.BTN}').click()")
        time.sleep(1.5)
        self.assertEqual((self.relay.hits, self.paused()), (["load", "stop"], self.PAUSED))
        # with the keyboard
        self.b.js(f"document.querySelector('{self.HOLD}').focus()")
        for ty in ("keyDown", "keyUp"):
            self.b.page("Input.dispatchKeyEvent", type=ty, key="Enter", code="Enter", windowsVirtualKeyCode=13, **({"text": "\r"} if ty == "keyDown" else {}))
        self.assertEqual(self.relay.wait(["load", "stop", "load"]), ["load", "stop", "load"])
        self.assertEqual(self.paused(), [False, 1, False, False])

    def test_pause_and_resume_at_the_same_place(self):
        """Real mouse: the button does not move when it changes, nor the view on quick clicks."""
        self.open()
        self.show()
        self.b.settle()
        state = "JSON.stringify([V, pos['screen:pc-a'], fullId])"
        at, view = self.center(self.HOLD), self.b.js(state)
        self.click(*at)
        self.assertEqual(self.relay.wait(["load", "stop"]), ["load", "stop"])
        self.b.wait("!document.querySelector('.scr-win iframe')", 5)
        self.assertEqual((self.paused(), self.center(self.HOLD)), (self.PAUSED, at))
        self.click(*at)
        self.assertEqual(self.relay.wait(["load", "stop", "load"]), ["load", "stop", "load"])
        for n in (1, 2):  # double click: paused, then resumed
            for ty in ("mousePressed", "mouseReleased"):
                self.b.page("Input.dispatchMouseEvent", type=ty, x=at[0], y=at[1], button="left", clickCount=n, buttons=int(ty == "mousePressed"))
        self.assertEqual(self.relay.wait(["load", "stop"] * 2 + ["load"]), ["load", "stop"] * 2 + ["load"])
        self.b.settle()
        self.assertEqual((self.center(self.HOLD), self.b.js(state)), (at, view))

    def test_pause_survives_a_reload(self):
        self.open()
        self.show()
        self.pause(["load", "stop"])
        self.b.wait("!saveTimer", 10)
        time.sleep(2)  # layout sent
        self.load()
        self.b.wait(f"!!document.querySelector('{self.WIN}') && !document.querySelector('{self.HOLD}').hidden", 10)
        time.sleep(3)
        self.assertEqual((self.relay.hits, self.paused()), (["load", "stop"], self.PAUSED))
        self.b.js(f"document.querySelector('{self.WIN} [data-scr=\"show\"]').click()")  # « Resume » of the body
        self.assertEqual(self.relay.wait(["load", "stop", "load"]), ["load", "stop", "load"])
        self.assertEqual(self.paused(), [False, 1, False, False])

    def test_pause_quick_clicks(self):
        """Never two connections: the page before has left when the next one loads."""
        self.open()
        self.show()
        self.hold(2)
        self.assertEqual(self.relay.wait(["load", "stop", "load"]), ["load", "stop", "load"])
        self.hold(5)
        self.assertEqual(self.relay.wait(["load", "stop", "load", "stop"]), ["load", "stop", "load", "stop"])
        time.sleep(2)
        self.assertEqual((self.relay.hits, self.paused()), (["load", "stop", "load", "stop"], self.PAUSED))

    def test_pause_while_connecting(self):
        self.open()
        self.relay.delay = 1.5
        self.b.js(f"document.querySelector('{self.BTN}').click()")
        self.b.wait("!!document.querySelector('.scr-win iframe')", 5)
        self.hold()
        time.sleep(3.5)
        self.assertEqual((self.relay.hits, self.paused()), ([], self.PAUSED))

    def test_pause_in_full_screen(self):
        self.open()
        self.show()
        self.full()
        self.b.wait("!!document.fullscreenElement", 10)
        self.hold()
        self.b.wait("!document.fullscreenElement", 5)
        self.assertEqual(self.relay.wait(["load", "stop"]), ["load", "stop"])
        self.b.wait("!document.querySelector('.scr-win iframe')", 5)
        self.assertEqual(self.paused(), self.PAUSED)

    def test_pause_of_each_screen(self):
        self.open()
        self.show()
        self.b.js(f"{self.X}.open('pc-b')")
        self.assertEqual(self.relay.wait(["load", "load"]), ["load", "load"])
        self.hold()
        self.assertEqual(self.relay.wait(["load", "load", "stop"]), ["load", "load", "stop"])
        time.sleep(2)
        self.assertEqual(self.b.js(f"['pc-a', 'pc-b'].map((m) => [!!keptOf('screen:' + m, 'paused'), !!{self.X}.recs.get('screen:' + m).frame])"), [[True, False], [False, True]])
        # closed: the button of the PC opens a new one, not paused
        self.b.js(f"document.querySelector('{self.WIN} .win-x').click(); document.querySelector('{self.BTN}').click()")
        self.assertEqual(self.relay.wait(["load", "load", "stop", "load"]), ["load", "load", "stop", "load"])

    def test_pause_kept_in_a_box(self):
        self.open()
        self.b.wait("mbLoaded", 10)
        self.show()
        self.pause(["load", "stop"])
        self.b.js("boxStore('screen:pc-a')")
        self.assertEqual(self.b.js("[boxHas('screen:pc-a'), objs.has('screen:pc-a')]"), [True, False])
        self.b.js("boxTake('screen:pc-a', [100, 100])")
        self.assertEqual(self.paused(), self.PAUSED)
        # box of the user: preview, which does not close by itself, then resumed in it
        self.b.js("mbOp({op: 'new', id: 'alpha', name: 'Alpha', x: 0, y: 0}); 1")
        self.b.wait("objs.has('bx:alpha')", 5)
        self.b.js("boxStore('screen:pc-a', 'bx:alpha', 0)")
        self.b.wait("mbSrv.boxes[0]?.items[0]?.key === 'screen:pc-a' && !wins['screen:pc-a']", 10)
        self.b.js("mbOpen('bx:alpha', 'screen:pc-a', true); peekGone()")
        time.sleep(1)
        self.assertEqual((self.b.js("peekId"), self.paused(), self.relay.hits), ("screen:pc-a", self.PAUSED, ["load", "stop"]))
        self.hold()
        self.assertEqual(self.relay.wait(["load", "stop", "load"]), ["load", "stop", "load"])

    def test_resume_of_a_folded_card(self):
        self.open()
        self.show()
        self.pause(["load", "stop"])
        self.b.js("winMin('screen:pc-a', true)")
        self.hold()
        time.sleep(1.5)
        self.assertEqual(self.relay.hits, ["load", "stop"], "nothing to see yet")
        self.b.js("winMin('screen:pc-a', false)")
        self.assertEqual(self.relay.wait(["load", "stop", "load"]), ["load", "stop", "load"])

    def test_resume_with_the_sign_in_expired(self):
        self.open()
        self.show()
        self.pause(["load", "stop"])
        self.relay.expired = True
        self.hold()
        self.b.wait(f"document.querySelector('{self.SIGN}').hidden === false", 10)
        self.assertEqual(self.b.js(f"document.querySelector('{self.WIN} .scr-txt').textContent === i18n.t('ui.ecran_refusee')"), True)

    # ---------- last picture ----------
    STILL = WIN + " .scr-still"
    HELPER = "Maestro.modules.get('screen').recs.get('screen:pc-a')"

    def still_on(self, kind="2d", **kw):
        """Stream shown, its page has given its first picture to the script."""
        self.open(pic=kind, **kw)
        self.b.js("""window.__m = []; addEventListener('message', (e) => __m.push([e.data?.type, e.origin])); 1""")
        self.show()
        self.b.wait(f"{self.HELPER}.helper", 10)
        if kind not in ("none", "blank", "late"):
            self.b.wait("__m.some((m) => m[0] === 'DESK_STILL_LIVE')", 10)

    def colors(self):
        """[width, height, left pixel, right pixel] of the still, None without one."""
        return self.b.js(f"""(() => {{ const c = document.querySelector('{self.STILL}'); if (!c) return null;
          const x = new OffscreenCanvas(c.width, c.height).getContext('2d'); x.drawImage(c, 0, 0);
          return [c.width, c.height, ...[.25, .75].map((k) => [...x.getImageData(c.width * k | 0, c.height / 2 | 0, 1, 1).data].map((v) => v > 200 ? 1 : v < 60 ? 0 : v))]; }})()""")

    RED_BLUE = [[1, 0, 0, 1], [0, 0, 1, 1]]

    def frozen(self, hits=("load", "stop")):
        self.assertEqual(self.relay.wait(list(hits)), list(hits), "the stream is really closed")
        self.b.wait("!document.querySelector('.scr-win iframe')", 5)

    def test_still_of_every_source(self):
        for kind in ("2d", "webgl", "worker", "video"):
            with self.subTest(kind):
                self.still_on(kind)
                self.hold()
                self.frozen()
                self.assertEqual((self.colors(), self.paused()), ([640, 360] + self.RED_BLUE, self.PAUSED))
                self.doCleanups()

    def test_still_from_another_site(self):
        """Page in another process of the browser (localhost / 127.0.0.1): the picture goes through."""
        real = FakeRelay.__init__

        def init(relay):
            real(relay)
            relay.origin = relay.origin.replace("127.0.0.1", "localhost")
        FakeRelay.__init__ = init
        self.addCleanup(setattr, FakeRelay, "__init__", real)
        self.still_on()
        self.hold()
        self.frozen()
        self.assertEqual(self.colors(), [640, 360] + self.RED_BLUE)

    def test_still_large_picture_is_reduced(self):
        self.still_on("big")
        self.hold()
        self.frozen()
        w, h, *c = self.colors()
        self.assertEqual(c, self.RED_BLUE)
        self.assertTrue(w <= 3840 and w * h <= 3840 * 2400 and abs(w / h - 1.25) < 0.01, (w, h))

    def test_still_follows_the_card(self):
        self.still_on()
        self.b.settle()
        rect = "(() => { const r = document.querySelector('%s').getBoundingClientRect(); return [r.x, r.y, r.width, r.height].map(Math.round); })()"
        at = self.b.js(rect % (self.WIN + " iframe"))
        self.hold()
        self.frozen()
        self.assertEqual(self.b.js(rect % self.STILL), at, "same place as the stream")
        self.assertEqual(self.b.js(f"getComputedStyle(document.querySelector('{self.STILL}')).objectFit"), "contain")
        # small line at the bottom, with Resume, above the picture
        x, y = self.center(self.WIN + " [data-scr=show]")
        self.assertTrue(self.b.js(f"document.elementFromPoint({x}, {y}).dataset.scr === 'show'"))
        self.assertLess(self.b.js(f"document.querySelector('{self.WIN} .scr-off').getBoundingClientRect().height"), at[3] / 4)
        self.b.js(f"document.querySelector('{self.WIN}').style.width = '700px'; 1")
        self.assertEqual(self.b.js(rect % self.STILL), self.b.js(rect % (self.WIN + " .win-body")))
        # full screen while paused, resumed in it
        self.full()
        self.b.wait("document.fullscreenElement?.classList.contains('scr-frozen')", 10)
        self.b.wait(f"document.querySelector('{self.STILL}').getBoundingClientRect().width === innerWidth", 5)
        self.assertEqual(self.b.js("window.__kb"), [], "no key captured for a still picture")
        self.b.js(f"document.querySelector('{self.WIN} [data-scr=show]').click()")
        self.b.wait(f"!document.querySelector('{self.STILL}') && !!{self.HELPER}.frame", 10)
        self.assertEqual(self.b.js("[!!document.fullscreenElement, window.__kb[0][0]]"), [True, "lock"])

    def test_still_until_the_first_picture(self):
        self.still_on("late")
        self.b.wait("__m.some((m) => m[0] === 'DESK_STILL_LIVE')", 10)
        self.hold()
        self.frozen()
        self.relay.go = False
        self.b.js(f"window.__c = document.querySelector('{self.STILL}'); 1")
        self.hold()
        self.assertEqual(self.relay.wait(["load", "stop", "load"]), ["load", "stop", "load"])
        time.sleep(1.5)
        self.assertEqual(self.b.js(f"[document.querySelector('{self.STILL}') === __c, document.querySelector('{self.WIN} .scr-txt').textContent === i18n.t('ui.ecran_reprise_cours'), "
                                   f"document.querySelector('{self.WIN} [data-scr=show]').hidden]"), [True, True, True], "still there while nothing is drawn")
        # paused again before any picture: the same one stays
        self.hold()
        self.frozen(["load", "stop"] * 2)
        self.assertEqual((self.b.js(f"document.querySelector('{self.STILL}') === __c"), self.paused()), (True, self.PAUSED))
        self.relay.go = True
        self.hold()
        self.b.wait(f"!document.querySelector('{self.STILL}') && !!document.querySelector('{self.WIN} iframe')", 10)
        self.assertEqual(self.b.js(f"[__c.width, {self.HELPER}.still, document.querySelector('{self.WIN} .scr-off').hidden]"), [0, None, True], "freed")

    def test_still_never_hides_the_page_for_long(self):
        """No picture comes back: a message of the tool must be seen. After liveMs, or at once on a click."""
        self.still_on("late")
        self.b.wait("__m.some((m) => m[0] === 'DESK_STILL_LIVE')", 10)
        self.b.js(f"{self.X}.opts.liveMs = 2000; 1")
        self.hold()
        self.frozen()
        self.relay.go = False
        self.hold()
        self.b.wait(f"!!{self.HELPER}.frame && !document.querySelector('{self.STILL}')", 10)
        self.relay.go = True
        self.b.wait("__m.filter((m) => m[0] === 'DESK_STILL_LIVE').length === 2", 10)
        self.b.js(f"{self.X}.opts.liveMs = 60000; 1")
        self.hold()
        self.frozen(["load", "stop"] * 2)
        self.relay.go = False
        self.hold()
        self.b.wait(f"!!{self.HELPER}.frame", 10)
        self.assertIsNotNone(self.colors())
        self.b.js(f"document.querySelector('{self.STILL}').click()")
        self.assertIsNone(self.colors())

    def test_still_when_out_of_sight(self):
        """Cut by itself: same picture on the way back."""
        for away, back in (("winMin('screen:pc-a', true)", "winMin('screen:pc-a', false)"), (self.HIDE % "true", self.HIDE % "false"),
                           ("stopAnim(); window.__x = V.x; V.x += 20000; applyView(); 1", "V.x = window.__x; applyView(); 1")):
            with self.subTest(away):
                self.still_on()
                self.b.settle()
                self.b.js(f"{self.X}.opts.foldMs = 500; 1")
                self.b.js(away)
                self.frozen()
                self.assertEqual(self.colors(), [640, 360] + self.RED_BLUE)
                self.b.js(back)
                self.assertEqual(self.relay.wait(["load", "stop", "load"]), ["load", "stop", "load"])
                self.b.wait(f"!document.querySelector('{self.STILL}')", 10)
                self.doCleanups()

    def test_no_still(self):
        """Nothing to copy, no answer, script set for another desk: today's pause, without a long wait."""
        for kind in ("none", "blank"):
            with self.subTest(kind):
                self.still_on(kind)
                self.pause(["load", "stop"])
                self.assertIsNone(self.colors())
                self.doCleanups()
        with self.subTest("silent"):
            self.open(pic="2d")
            self.relay.silent = True
            self.show()
            self.b.wait(f"{self.HELPER}.helper", 10)
            t = time.time()
            self.pause(["load", "stop"])
            self.assertLess(time.time() - t, 3)
            self.assertIsNone(self.colors())
            self.doCleanups()
        with self.subTest("other desk"):
            self.open(pic="2d")
            self.relay.desk = "https://desk.example.com"
            self.show()
            time.sleep(1.5)
            self.assertEqual(self.b.js(f"{self.HELPER}.helper"), False)
            self.pause(["load", "stop"])
            self.assertIsNone(self.colors())

    def test_still_quick_clicks_and_closing(self):
        self.still_on()
        self.hold(5)
        self.frozen()
        time.sleep(1.5)
        self.assertEqual((self.relay.hits, self.paused(), self.colors()), (["load", "stop"], self.PAUSED, [640, 360] + self.RED_BLUE))
        self.b.js(f"window.__r = {self.HELPER}; window.__c = __r.still; document.querySelector('{self.WIN} .win-x').click()")
        self.b.wait("!document.querySelector('.scr-win')", 5)
        self.assertEqual(self.b.js("[__r.still, __c.width]"), [None, 0], "freed")
        # closed while the picture is on its way: nothing kept
        self.b.js(f"document.querySelector('{self.BTN}').click()")
        self.b.wait(f"{self.HELPER}?.helper", 10)
        self.b.js(f"window.__r = {self.HELPER}; document.querySelector('{self.HOLD}').click(); document.querySelector('{self.WIN} .win-x').click()")
        self.b.wait("!document.querySelector('.scr-win')", 5)
        time.sleep(1)
        self.assertIsNone(self.b.js("__r.still"))

    def test_still_messages_refused(self):
        """Only the page asked, at its origin, with the number of the request, and a picture of a sane size."""
        self.open(pic="2d")
        self.relay.silent = True
        self.show()
        self.b.wait(f"{self.HELPER}.helper", 10)
        me, win = f"'{self.relay.origin}'", "window.__w"
        # number of the request read on its way out: only the test can
        self.b.js(f"{self.X}.opts.stillMs = 60000; window.__w = document.querySelector('{self.WIN} iframe').contentWindow; "
                  "crypto.randomUUID = () => 'key-1'; window.__img = async (w, h) => createImageBitmap(new ImageData(w, h)); 1")
        self.hold()
        send = ("(async () => { const image = %s; dispatchEvent(new MessageEvent('message', {origin: %s, source: %s, data: {type: 'DESK_STILL_IMAGE', requestId: %s, image}}));"
                f" return [!!document.querySelector('{self.STILL}'), document.querySelectorAll('.scr-win iframe').length, image instanceof ImageBitmap && image.width]; }})()")
        good = "await __img(20, 10)"
        for origin, source, key in (("'https://evil.example.com'", win, "'key-1'"), (me, "window", "'key-1'"), (me, "null", "'key-1'"), (me, win, "'key-2'"), (me, win, "undefined")):
            self.assertEqual(self.b.js(send % (good, origin, source, key)), [False, 1, 0], (origin, source, key))
        self.assertEqual(self.relay.hits, ["load"], "still waiting for the right answer")
        self.b.js(send % ("await __img(4000, 10)", me, win, "'key-1'"))
        self.frozen()
        self.assertIsNone(self.colors(), "too large: refused, and the stream is closed")
        for bad in ("'data:image/png;base64,AA'", "{width: 10, height: 10}", "new Blob(['x'], {type: 'image/png'})"):
            self.hold()
            self.b.wait(f"{self.HELPER}.helper && !!{self.HELPER}.frame", 10)
            self.b.js(f"window.__w = document.querySelector('{self.WIN} iframe').contentWindow; 1")
            self.hold()
            self.b.js(send % (bad, me, win, "'key-1'"))
            self.b.wait("!document.querySelector('.scr-win iframe')", 5)
            self.assertEqual((self.colors(), self.paused()), (None, self.PAUSED), bad)

    def test_still_with_the_sign_in_expired(self):
        self.still_on()
        self.hold()
        self.frozen()
        self.relay.expired = True
        self.hold()
        self.b.wait(f"document.querySelector('{self.SIGN}').hidden === false", 10)
        self.assertIsNone(self.colors(), "the message must be read")

    # ---------- clipboard ----------
    def clip(self, ready=True, before=None):
        """Card shown on a PC with the helper, focus in its frame, viewer's clipboard = "mine"."""
        relay = FakeRelay()  # closed by open()
        if before:
            before(relay.pc)
        with mock.patch(f"{__name__}.FakeRelay", lambda: relay):
            self.open(pic="keys", env=with_ssh(self, relay), windows=("pc-a",), screen_clipboard=["pc-a"])
        self.pc = relay.pc
        self.b.page("Emulation.setFocusEmulationEnabled", enabled=True)
        self.b.js("const x = document.createElement('textarea'); x.id = 'probe'; x.style.cssText = 'position:fixed;left:0;top:0;z-index:99999'; document.body.append(x); 1")
        self.show()
        if ready:
            self.b.wait(f"{self.HELPER}.clip?.on", 15)
        self.mine("mine")
        self.enter()

    def enter(self):
        self.b.js(f"document.querySelector('{self.WIN} iframe').focus(); 1")
        time.sleep(0.4)

    def press(self, letter, up=True, ctrl_up=True, command=None):
        """Ctrl + letter with a real key; `command`: what the browser does of it (headless has no menu to do it)."""
        def ev(ty, key, code, vk, mod, **kw):
            self.b.page("Input.dispatchKeyEvent", type=ty, key=key, code=code, windowsVirtualKeyCode=vk, modifiers=mod, **kw)
        ev("rawKeyDown", "Control", "ControlLeft", 17, 2)
        ev("rawKeyDown", letter, "Key" + letter.upper(), ord(letter.upper()), 2, **({"commands": [command]} if command else {}))
        if ctrl_up:
            ev("keyUp", "Control", "ControlLeft", 17, 0)
        if up:
            ev("keyUp", letter, "Key" + letter.upper(), ord(letter.upper()), 0)

    def mine(self, text=None):
        """Clipboard of the viewer, through a field of the desk and its keys: no permission asked. Read, or set to `text`."""
        self.b.js(f"(() => {{ const p = document.getElementById('probe'); p.value = {json.dumps(text or '')}; p.focus(); p.select(); }})()")
        self.press("v" if text is None else "c", command="paste" if text is None else "copy")
        time.sleep(0.2)
        return self.b.js("document.getElementById('probe').value")

    def until(self, fn, want, timeout=8):
        end = time.time() + timeout
        while fn() != want and time.time() < end:
            time.sleep(0.05)
        self.assertEqual(fn(), want, self.pc.keys)

    def note(self):
        return self.b.js(f"document.querySelector('{self.WIN} .scr-note').textContent")

    def said(self, key):
        self.b.wait(f"document.querySelector('{self.WIN} .scr-note').textContent === i18n.t('{key}')", 8)

    def test_clipboard_to_the_pc(self):
        self.clip()
        self.pc.put("old")
        self.enter()
        self.mine("é à € \"q\"\nline 2")
        self.enter()
        self.press("v", command="paste")  # Ctrl released before the answer of the PC
        self.until(lambda: self.pc.pasted, ["é à € \"q\"\nline 2"])
        self.until(lambda: self.pc.keys, ["+ControlLeft", "+KeyV", "-ControlLeft", "-KeyV"])
        self.assertEqual(self.note(), "")
        # again: nothing goes, same paste; then something copied on the PC with its mouse is not lost
        self.press("v", command="paste")
        self.until(lambda: len(self.pc.pasted), 2)
        self.assertEqual(len(self.pc.got), 1)
        self.pc.put("right click")
        self.press("v", command="paste")
        self.until(lambda: self.pc.pasted[-1], "right click")

    def test_clipboard_keys_stay_in_order(self):
        self.clip()
        self.pc.lag = 0.3
        self.press("v", command="paste")
        for ty in ("rawKeyDown", "keyUp"):
            self.b.page("Input.dispatchKeyEvent", type=ty, key="Enter", code="Enter", windowsVirtualKeyCode=13)
        self.until(lambda: self.pc.keys, ["+ControlLeft", "+KeyV", "-ControlLeft", "-KeyV", "+Enter", "-Enter"])
        self.assertEqual(self.pc.pasted, ["mine"])

    def test_clipboard_from_the_pc(self):
        self.clip()
        self.pc.copies = "é € from the PC\r\n2"
        for k in ("c", "x"):
            self.press(k)
            self.until(lambda: self.pc.ops[-1:], ["copy"])
            self.assertEqual(self.pc.keys[-4:], ["+ControlLeft", "+Key" + k.upper(), "-ControlLeft", "-Key" + k.upper()])
            time.sleep(0.5)
            self.assertEqual((self.mine(), self.note()), ("é € from the PC\n2", ""))
            self.mine("mine")
            self.enter()
        # pasted at once on the same PC: the new copy, not what the viewer had
        self.pc.copies = "newest"
        self.press("c")
        self.press("v", command="paste")
        self.until(lambda: self.pc.pasted, ["newest"])
        self.assertEqual(self.pc.got, [])

    def test_clipboard_left_right_after_the_copy(self):
        self.clip()
        self.pc.lag = 0.3
        self.press("c")
        time.sleep(0.15)  # the PC has not answered yet: the key is still held
        self.b.js("document.getElementById('probe').focus(); 1")
        self.until(lambda: self.pc.ops[-1:], ["copy"])
        self.assertIn("+KeyC", self.pc.keys)
        time.sleep(1)
        self.assertEqual(self.mine(), "from the PC")

    def test_clipboard_nothing_or_confidential(self):
        self.clip()
        self.pc.copies = None
        self.press("c")
        time.sleep(2)
        self.assertEqual((self.mine(), self.note()), ("mine", ""), "nothing selected: clipboard not touched")
        self.enter()
        self.pc.copies, self.pc.state = "pass word", "secret"
        self.press("c")
        self.said("ui.ecran_clip_secret")
        self.press("v", command="paste")  # still pasted on its own PC
        self.until(lambda: self.pc.pasted, ["pass word"])
        self.assertEqual(self.mine(), "mine")
        self.enter()
        self.pc.copies, self.pc.state = "", "other"
        self.press("c")
        self.said("ui.ecran_clip_texte")
        self.assertEqual(self.mine(), "mine")

    def test_clipboard_only_on_these_keys(self):
        """Nothing is read nor sent by moving around, typing, or with other keys; fields of the tool keep their keys."""
        self.clip()
        for _ in range(2):
            self.b.js("document.getElementById('probe').focus(); 1")
            self.enter()
        for ty in ("rawKeyDown", "keyUp"):
            self.b.page("Input.dispatchKeyEvent", type=ty, key="a", code="KeyA", windowsVirtualKeyCode=65)
        self.pc.put("copied on the PC")
        for mod in (3, 10):  # AltGr, Ctrl+Shift
            for ty in ("rawKeyDown", "keyUp"):
                self.b.page("Input.dispatchKeyEvent", type=ty, key="c", code="KeyC", windowsVirtualKeyCode=67, modifiers=mod)
        time.sleep(1)
        self.assertEqual(set(self.pc.ops), {"ping", "mark"})
        self.assertEqual(self.mine(), "mine")

    def test_clipboard_without_the_helper(self):
        """No helper: the page of the tool gets its keys as before."""
        self.clip(ready=False, before=lambda pc: setattr(pc, "there", False))
        time.sleep(1.5)
        self.assertFalse(self.b.js(f"!!{self.HELPER}.clip?.on"))
        self.press("c")
        self.press("v", command="paste")
        self.until(lambda: self.pc.keys, ["+ControlLeft", "+KeyC", "-ControlLeft", "-KeyC", "+ControlLeft", "+KeyV", "-ControlLeft", "-KeyV"])
        self.assertEqual(self.note(), "")

    def test_clipboard_helper_lost(self):
        self.clip()
        self.pc.put("old")
        self.enter()
        self.pc.there = False
        self.press("v", command="paste")
        self.said("ui.ecran_clip_echec")
        self.assertEqual(self.pc.pasted, [], "an older copy is not pasted instead")
        self.assertFalse(self.b.js(f"!!{self.HELPER}.clip?.on"))
        self.press("v", command="paste")
        self.until(lambda: self.pc.pasted, ["old"])  # as without the helper

    def test_clipboard_copy_not_seen(self):
        self.clip()
        self.pc.there = False
        self.press("c")
        self.said("ui.ecran_clip_restee")
        self.assertEqual(self.pc.keys, ["+ControlLeft", "+KeyC", "-ControlLeft", "-KeyC"], "still copied on the PC")
        self.assertEqual(self.mine(), "mine")

    def test_clipboard_messages_refused(self):
        self.clip()
        self.pc.ops.clear()
        ask = ("(() => { const f = document.querySelector('%s iframe').contentWindow; dispatchEvent(new MessageEvent('message', {origin: %s, source: %s, "
               "data: {type: 'DESK_CLIP_ASK', requestId: %s, op: %s, text: %s}})); return 1; })()")
        me = f"'{self.relay.origin}'"
        for origin, source, rid, op, text in (("'https://evil.example.com'", "f", "'1'", "'paste'", "'x'"), (me, "window", "'1'", "'paste'", "'x'"), (me, "f", "5", "'paste'", "'x'"),
                                              (me, "f", "'1'", "'open'", "'x'"), (me, "f", "'1'", "'paste'", "{}"), (me, "f", "'1'", "'paste'", "''"), (me, "f", "'1'", "'copy'", "''")):
            self.b.js(ask % (self.WIN, origin, source, rid, op, text))
        self.b.js("document.getElementById('probe').focus(); 1")  # frame without the focus
        self.b.js(ask % (self.WIN, me, "f", "'1'", "'paste'", "'x'"))
        self.b.js(ask % (self.WIN, me, "f", "'1'", "'arm'", "''"))
        time.sleep(1)
        self.assertEqual(self.pc.ops, [])

    def test_clipboard_closed_with_the_stream(self):
        self.clip()
        self.hold()
        self.b.wait("!document.querySelector('.scr-win iframe')", 5)
        self.assertIsNone(self.b.js(f"{self.HELPER}.clip"))
        self.hold()
        self.b.wait(f"{self.HELPER}.clip?.on", 15)

    # ---------- sign-in on another site ----------
    SIGN = WIN + ' [data-scr="sign"]'

    def expired(self):
        """Card whose page asks for a sign-in on another site: refused by the frame, the button is offered."""
        self.open()
        self.b.js("openHistWin(); pos.hist = [-900, 340]; placeObj('hist'); save()")
        self.relay.expired = True
        self.assertTrue(self.b.js(f"document.querySelector('{self.SIGN}') === null"))
        self.b.js(f"document.querySelector('{self.BTN}').click()")
        self.b.wait(f"document.querySelector('{self.SIGN}')?.hidden === false", 10)
        self.assertEqual(self.b.js(f"[document.querySelector('{self.WIN} .scr-txt').textContent === i18n.t('ui.ecran_refusee'), "
                                   f"!!document.querySelector('{self.WIN} iframe'), document.querySelector('{self.SIGN}').textContent]"), [True, False, "Se reconnecter"])
        self.assertEqual(self.relay.hits, [])

    def sign(self):
        self.b.page("Runtime.evaluate", expression=f"document.querySelector('{self.SIGN}').click()", userGesture=True)

    def back(self):
        """Back to the desk, by reload or with the page the browser kept alive."""
        e = [x for x in self.b.page("Page.getNavigationHistory")["entries"] if x["url"] == self.s.base + "/"]
        self.assertEqual(len(e), 1)
        self.b.page("Page.navigateToHistoryEntry", entryId=e[0]["id"])
        self.b.wait(f"location.origin === '{self.s.base}' && !!window.Maestro?.modules?.ready && !!D && objs.has('screen:pc-a')", 30)

    def left_and_back(self, renew):
        self.expired()
        # nothing at risk: no question (a question answered "no" would keep the desk there)
        self.b.js("window.confirm = () => false; msgEl.value = 'Message en cours'; 1")
        tabs = len(self.b.send("Target.getTargets")["targetInfos"])
        self.sign()
        self.b.wait(f"location.href === '{self.relay.login}/login' && document.title === 'login'", 15)
        self.assertEqual(len(self.b.send("Target.getTargets")["targetInfos"]), tabs, "same window")
        if renew:
            self.b.page("Runtime.evaluate", expression="location.href = '/renew'", userGesture=True)
            self.b.wait(f"location.origin === '{self.relay.origin}' && document.title === 'fake'", 15)
        self.back()
        self.assertEqual(self.b.js("[msgEl.value, pos.hist, objs.has('hist')]"), ["Message en cours", [-900, 340], True])
        self.assertIsNone(self.b.js("localStorage.getItem('maestro.cf-drafts')"), "must not come back at a later load")

    def test_sign_in_then_back(self):
        self.left_and_back(True)
        self.b.wait(f"!!document.querySelector('{self.WIN} iframe') && document.querySelector('{self.WIN} .scr-off').hidden", 15)
        self.assertIsNone(self.b.js("sessionStorage.getItem('maestro.screen-back')"), "started again once only")

    def test_back_without_signing_in(self):
        """The card says it again; the desk never leaves by itself."""
        self.left_and_back(False)
        self.b.wait(f"document.querySelector('{self.SIGN}')?.hidden === false && !document.querySelector('{self.WIN} iframe')", 15)
        time.sleep(1)
        self.assertEqual(self.b.js("location.origin"), self.s.base)

    def test_sign_in_leaves_the_other_screens(self):
        """The browser names the other site, not the frame: only the card that was sent there is refused."""
        self.open()
        state = "['pc-a', 'pc-b'].map((m) => { const r = Maestro.modules.get('screen').recs.get('screen:' + m); return [!!r?.frame, !!r?.blocked]; })"
        self.b.js(f"{self.X}.open('pc-b')")
        self.assertEqual(self.relay.wait(["load"]), ["load"])
        self.b.wait(f"{self.X}.recs.get('screen:pc-b').loaded", 5)
        self.relay.expired = True
        self.b.js(f"{self.X}.open('pc-a')")
        self.b.wait(f"{self.X}.recs.get('screen:pc-a').blocked", 10)
        time.sleep(2)
        self.assertEqual(self.b.js(state), [[False, True], [True, False]])
        # session ended under a screen already shown, whose page loads again
        self.b.js(f"{{ const f = {self.X}.recs.get('screen:pc-b').frame; f.src = f.src; }} 1")
        self.b.wait(f"{self.X}.recs.get('screen:pc-b').blocked", 10)
        self.assertEqual(self.b.js(state), [[False, True], [False, True]])

    def test_sign_in_names_what_would_be_lost(self):
        self.expired()
        self.b.js("window.__asked = []; window.confirm = (m) => { window.__asked.push(m); return false; };"
                  "msgEl.value = 'Message en cours'; addPieces([new File(['x'], 'note.txt', {type: 'text/plain'})]); 1")
        self.sign()
        self.assertEqual(self.b.js("window.__asked"), [self.b.js("i18n.t('ui.quitter_perd_0', i18n.t('ui.quitter_perd_pieces'))")])
        self.assertEqual(self.b.js("[location.origin, pieces.length, msgEl.value, localStorage.getItem('maestro.cf-drafts'), sessionStorage.getItem('maestro.screen-back')]"),
                         [self.s.base, 1, "Message en cours", None, None])
        # page kept alive by the browser: the copy of the drafts is dropped
        self.b.js("cfSaveDrafts('leave'); dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true})); 1")
        self.assertEqual(self.b.js("[localStorage.getItem('maestro.cf-drafts'), msgEl.value]"), [None, "Message en cours"])

    def test_leave_only_to_a_web_page(self):
        self.open()
        self.assertEqual(self.b.js("['javascript:window.__x = 1', 'data:text/html,x', '', null].map((u) => leaveTo(u))"), [False] * 4)
        self.assertEqual(self.b.js("[location.origin, window.__x ?? null]"), [self.s.base, None])

    def explained(self, key):
        """Click on the button of the card: a sentence, nothing else: no tab, no window, no card."""
        self.b.js(f"window.__opened = []; window.open = (...a) => {{ window.__opened.push(a); return null; }}; document.querySelector('{self.BTN}').click()")
        self.assertEqual(self.b.js(f"[window.__opened.length, objs.has('screen:pc-a'), document.querySelector('#toast').hidden, "
                                   f"document.querySelector('#toast').textContent === i18n.t('ui.ecran_{key}', new URL(D.public_url || location.origin).host), "
                                   "!!document.querySelector('#toast button')]"), [0, False, False, True, False])

    def test_other_address_of_the_desk(self):
        self.open(public="https://desk.example.com", urls={"pc-a": URL_A})
        self.assertEqual(self.actions(), [["m:pc-a", "BUTTON"]])
        self.explained("autre_adresse")
        self.assertIn("desk.example.com", self.b.js("document.querySelector('#toast').textContent"))
        # card that comes back here from a box: it opens and says why, no stream
        self.b.js("MOD.types.screen.box.open('screen:pc-a')")
        self.assertEqual(self.frames(), [])
        self.assertEqual(self.b.js(f"[document.querySelector('{self.WIN} [data-scr=show]').hidden, document.querySelectorAll('{self.WIN} a').length]"), [True, 0])

    def test_no_public_url(self):
        self.open(public="")
        self.assertEqual(self.b.js("D.screen_refused"), {"pc-a": "public_url", "pc-b": "public_url"})
        self.explained("sans_public_url")

    def test_phone(self):
        self.open(390, 844, mobile=True)
        self.assertEqual(self.b.js("isPhone()"), True)
        self.assertEqual(sorted(self.actions()), [["m:pc-a", "BUTTON"], ["m:pc-b", "BUTTON"]])
        self.explained("telephone")
        self.assertEqual(self.frames(), [])

    def actions(self):
        return self.b.js("[...document.querySelectorAll('.machine :is(.hero .h1, .pcs-l1) > .hact')].map((x) => [x.closest('[data-obj]').dataset.obj, x.tagName])")

    def is_open(self, want):
        """State of the button: icon filled, title. Drawn again right after the change, without a refresh of the desk."""
        self.b.wait(f"document.querySelector('{self.BTN}').classList.contains('on') === {json.dumps(want)}", 2)
        key = "deja_ouvert_0" if want else "voir_de_0"
        self.assertEqual(self.b.js(f"(() => {{ const e = document.querySelector('{self.BTN}'), t = i18n.t('ui.ecran_{key}', 'Atelier'); return [e.title === t, e.getAttribute('aria-label') === t, getComputedStyle(e.querySelector('rect')).fill !== 'none']; }})()"), [True, True, want])

    def test_button_follows_the_card(self):
        self.open()
        self.b.wait("mbLoaded", 10)
        self.is_open(False)
        self.show()
        self.is_open(True)
        # folded: still open; a click brings the same card back, unfolded
        self.b.js("winMin('screen:pc-a', true)")
        self.is_open(True)
        self.b.js(f"document.querySelector('{self.BTN}').click()")
        self.assertEqual(self.b.js("[document.querySelectorAll('.scr-win').length, !!wins['screen:pc-a'].min, order.at(-1)]"), [1, False, "screen:pc-a"])
        self.assertEqual(self.relay.hits, ["load"], "same stream")
        # page loaded again: the card is there, the button says so
        self.b.wait("!saveTimer", 10)
        time.sleep(2)  # layout sent
        self.load()
        self.b.wait(f"!!document.querySelector('{self.WIN}')", 10)
        self.is_open(True)
        # filed in a box: no longer open; opened again from the button: one card
        self.b.js("boxStore('screen:pc-a')")
        self.is_open(False)
        self.b.js(f"document.querySelector('{self.BTN}').click()")
        self.is_open(True)
        self.assertEqual(self.b.js("[document.querySelectorAll('[data-obj=\"screen:pc-a\"]').length, boxHas('screen:pc-a')]"), [1, False])
        self.b.js(f"document.querySelector('{self.WIN} .win-x').click()")
        self.is_open(False)

    def test_pc_off(self):
        """Disabled, icon struck through; back when the PC is."""
        self.open()
        def metrics(age, off):
            m = {"at": time.time() - age, "cpu": 20, "hist": [], "ram": {"used": 2 ** 33, "total": 2 ** 35}, "disk": None, "gpus": []}
            m.update({"offline": True} if off else {})
            (self.s.home / "metrics.json").write_text(json.dumps({"machines": {"pc-a": m, "pc-b": m}}), encoding="utf-8")
        metrics(4 * 3600, True)
        self.b.wait("document.querySelectorAll('.machine.is-off').length === 2", 20)
        self.assertEqual(self.b.js("[...document.querySelectorAll('.hact')].map((e) => [e.tagName, e.disabled, e.querySelectorAll('svg path').length, e.hasAttribute('href'), e.title === i18n.t('ui.ecran_hors_ligne_0', placeOf(e.dataset.machine))])"),
                         [["BUTTON", True, 2, False, True]] * 2)
        self.b.js(f"document.querySelector('{self.BTN}').click()")
        self.assertEqual(self.b.js("objs.has('screen:pc-a')"), False)
        # its card open meanwhile: still disabled, icon not filled (the strike would not show)
        self.b.js("Maestro.modules.get('screen').open('pc-a')")
        self.b.wait(f"document.querySelector('{self.BTN}').classList.contains('on')", 2)
        self.assertEqual(self.b.js(f"(() => {{ const e = document.querySelector('{self.BTN}'); return [e.disabled, getComputedStyle(e.querySelector('rect')).fill]; }})()"), [True, "none"])
        metrics(0, False)
        self.b.wait("!document.querySelector('.machine.is-off')", 20)
        self.assertEqual(sorted(self.actions()), [["m:pc-a", "BUTTON"], ["m:pc-b", "BUTTON"]])

    def test_other_modules_keep_their_place(self):
        self.open()
        self.b.js("""Maestro.modules.define('other', (desk) => { desk.cardButton({id: 'x', label: 'Other', click: () => { window.__x = 1; }}); desk.cardsChanged(); }); 1""")
        self.b.wait("document.querySelectorAll('.m-id > .m-links > [data-card-btn=\"other:x\"]').length === 3", 2)
        self.b.js("document.querySelector('[data-card-btn=\"other:x\"]').click()")
        self.assertEqual(self.b.js("[window.__x, document.querySelectorAll('.m-links > *').length, document.querySelectorAll('.hact').length]"), [1, 3, 2])

    # First line of the card: heights with and without the action, right edge of the content minus that of the action,
    # word shown, state cut, overlap of the state and the action, lines of the state
    LINE = """(() => { const c = document.querySelector('[data-obj="m:pc-a"]'), h = c.querySelector('.h1'), st = h.querySelector('.st'), a = h.querySelector('.hact'), w = a.querySelector('.w');
      const R = (e) => e.getBoundingClientRect(), g = (e, p) => getComputedStyle(e, p), H = R(h).height, box = R(c.querySelector('.m-id'));
      const rng = document.createRange(); rng.selectNodeContents(st);
      const out = {right: Math.round(box.right - R(a).right), word: w.offsetWidth, cut: st.scrollWidth > st.clientWidth, apart: R(st).right <= R(a).left && (g(st).overflowX !== 'visible' || R(rng).right <= R(a).left + 1),
        lines: Math.round(R(st).height / parseFloat(g(h).lineHeight) || 1), touch: R(a).height - parseFloat(g(a, '::after').top) - parseFloat(g(a, '::after').bottom), svg: g(a.querySelector('svg')).display !== 'none'};
      a.style.display = 'none'; out.same = Math.abs(R(h).height - H) < 0.5; a.style.display = ''; return out; })()"""
    LONG = "document.querySelector('[data-obj=\"m:pc-a\"] .st').textContent = 'Off or unreachable since the last daily check of this PC, a long state'; 1"

    def test_first_line(self):
        self.open()
        self.b.js("stopAnim(); V.z = 1; { const p = pos['m:pc-a']; V.x = 80 - p[0]; V.y = 80 - p[1]; } applyView(); 1")
        self.b.page("Input.dispatchMouseEvent", type="mouseMoved", x=5, y=5)
        self.b.settle()
        x = self.b.js(self.LINE)
        self.assertEqual({k: x[k] for k in ("right", "word", "cut", "apart", "same", "svg")}, {"right": 0, "word": 0, "cut": False, "apart": True, "same": True, "svg": True})
        # word on hover, to the left of the icon, which does not move
        cx, cy = self.center(self.BTN + " svg")
        self.b.page("Input.dispatchMouseEvent", type="mouseMoved", x=cx, y=cy)
        self.b.wait(f"document.querySelector('{self.BTN} .w').offsetWidth > 25", 5)
        self.b.settle()
        self.assertAlmostEqual(self.center(self.BTN + " svg")[0], cx, delta=1)
        self.assertEqual(self.b.js(f"(() => {{ const w = document.querySelector('{self.BTN} .w'); return [w.scrollWidth <= w.clientWidth, w.getBoundingClientRect().right <= w.parentNode.querySelector('svg').getBoundingClientRect().left]; }})()"), [True, True], "whole word, before the icon")
        self.b.js(self.LONG)
        x = self.b.js(self.LINE)
        self.assertEqual([x["right"], x["cut"], x["apart"], x["same"]], [0, True, True, True])
        self.b.page("Input.dispatchMouseEvent", type="mouseMoved", x=5, y=5)
        self.b.wait(f"document.querySelector('{self.BTN} .w').offsetWidth === 0", 5)
        # keyboard focus
        self.b.js("document.querySelector('[data-obj=\"m:pc-a\"] [data-pcs-back]').focus(); 1")  # the button before the header
        for ty in ("keyDown", "keyUp"):
            self.b.page("Input.dispatchKeyEvent", type=ty, key="Tab", code="Tab", windowsVirtualKeyCode=9)
        self.assertEqual(self.b.js(f"document.activeElement === document.querySelector('{self.BTN}')"), True)
        self.b.wait(f"document.querySelector('{self.BTN} .w').offsetWidth > 25", 5)
        self.b.page("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
        self.assertEqual(self.b.js(f"getComputedStyle(document.querySelector('{self.BTN} .w')).transitionProperty"), "none")

    def test_first_line_on_a_phone(self):
        """Panel of a PC: icon alone at the right edge, 44 px to touch, the state never under it nor cut."""
        self.open(390, 844, mobile=True)
        self.b.js("phOpen('m:pc-a'); 1")
        for width in (390, 340):
            self.b.screen(width, 844, True)
            self.b.wait("!!document.querySelector('.ph-body [data-obj=\"m:pc-a\"] .hact')", 5)
            self.b.settle()
            for text in ("", "Off or not reachable now"):
                x = self.b.js("""((text) => { const c = document.querySelector('[data-obj="m:pc-a"]'), st = c.querySelector('.pcs-l1 .st'), a = c.querySelector('.hact'), R = (e) => e.getBoundingClientRect(), g = getComputedStyle(a, '::after');
                  if (text) st.textContent = text;
                  return {right: Math.round(R(c.querySelector('.pcs-id')).right - R(a).right), cut: st.scrollWidth > st.clientWidth, apart: R(st).right <= R(a).left, touch: R(a).height - parseFloat(g.top) - parseFloat(g.bottom) >= 44}; })(%s)""" % json.dumps(text))
                self.assertEqual(x, {"right": 0, "cut": False, "apart": True, "touch": True}, (width, text))

    def test_filed_in_a_box_like_any_card(self):
        self.open()
        self.b.wait("mbLoaded", 10)
        self.show()
        self.b.js("""mbOp({op: 'new', id: 'alpha', name: 'Alpha', x: 0, y: 0}); objs.get('screen:pc-a').style.width = '800px'; wins['screen:pc-a'].w = 800; 1""")
        self.b.wait("objs.has('bx:alpha')", 5)
        self.assertEqual(self.b.js("boxStorable('screen:pc-a')"), True)
        self.b.js("boxStore('screen:pc-a', 'bx:alpha', 0)")
        self.assertEqual(self.relay.wait(["load", "stop"]), ["load", "stop"])
        self.b.wait("mbSrv.boxes[0]?.items[0]?.key === 'screen:pc-a' && !wins['screen:pc-a']", 10)  # kept by the server
        self.assertEqual(self.b.js("[mbSrv.boxes[0].items[0].it.k, mbSrv.boxes[0].items[0].it.t === i18n.t('ui.ecran_de_0', 'Atelier')]"), ["mod", True])
        # still there after a reload; a click opens a preview, with its stream, at the size it had
        self.load()
        self.b.wait("mbLoaded && !!document.querySelector('.fcard[data-box=\"screen:pc-a\"]')", 10)
        self.b.js("mbOpen('bx:alpha', 'screen:pc-a', true)")
        self.assertEqual(self.relay.wait(["load", "stop", "load"]), ["load", "stop", "load"])
        self.assertEqual(self.b.js("[peekId, wins['screen:pc-a'].w]"), ["screen:pc-a", 800])
        self.b.js("peekGone()")  # pointer gone (or in the image, which hides it): a live screen is not closed for that
        self.assertEqual(self.b.js("objs.has('screen:pc-a')"), True)
        self.b.js("document.querySelector('.peek-pin').click()")  # pinned: out of the box
        self.b.wait("!mbWhere('screen:pc-a') && objs.has('screen:pc-a') && !peekId", 10)
        self.assertEqual(self.relay.hits, ["load", "stop", "load"], "pinned without a new stream")
        # automatic box, then taken out
        self.b.js("boxStore('screen:pc-a')")
        self.assertEqual(self.b.js("[boxHas('screen:pc-a'), objs.has('screen:pc-a')]"), [True, False])
        self.b.js("boxTake('screen:pc-a', [100, 100])")
        self.assertEqual(self.b.js("[boxHas('screen:pc-a'), objs.has('screen:pc-a'), pos['screen:pc-a']]"), [False, True, [100, 100]])

    def test_dragged_by_its_bar_onto_a_box(self):
        """The gesture itself, over a live frame: moved, then dropped on a box."""
        self.open()
        self.b.wait("mbLoaded", 10)
        self.show()
        self.b.js("""mbOp({op: 'new', id: 'alpha', name: 'Alpha', x: 900, y: 0}); 1""")
        self.b.wait("objs.has('bx:alpha')", 5)
        self.b.js("""(() => { const id = 'screen:pc-a', el = objs.get(id); el.style.width = '700px'; el.style.height = '400px'; pos[id] = [0, 0]; placeObj(id);
          stopAnim(); V.z = 1; V.x = 60; V.y = 120; applyView(); toFront(id); })()""")
        self.b.settle()

        def drag(x0, y0, x1, y1):
            self.b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0, y=y0)
            self.b.page("Input.dispatchMouseEvent", type="mousePressed", x=x0, y=y0, button="left", clickCount=1, buttons=1)
            for k in range(1, 15):
                self.b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0 + (x1 - x0) * k / 14, y=y0 + (y1 - y0) * k / 14, button="left", buttons=1)
                time.sleep(0.02)
            self.b.page("Input.dispatchMouseEvent", type="mouseReleased", x=x1, y=y1, button="left", clickCount=1, buttons=0)
        x, y = self.center(self.WIN + " .win-name")
        drag(x, y, x + 40, y + 200)
        self.b.wait("pos['screen:pc-a'][0] === 40 && pos['screen:pc-a'][1] === 200", 5)
        self.assertEqual(self.relay.hits, ["load"], "moved without a new stream")
        drag(*self.center(self.WIN + " .win-name"), *self.center('[data-obj="bx:alpha"] .fbox-well'))
        self.b.wait("!objs.has('screen:pc-a') && mbSrv.boxes[0]?.items[0]?.key === 'screen:pc-a'", 10)
        self.assertEqual(self.relay.wait(["load", "stop"]), ["load", "stop"])

    def test_filed_card_with_the_module_off(self):
        self.open()
        self.b.wait("mbLoaded", 10)
        self.b.js("""mbOp({op: 'new', id: 'alpha', name: 'Alpha', x: 0, y: 0},
          {op: 'put', id: 'alpha', key: 'screen:pc-a', o: 0, it: {k: 'mod', type: 'screen', id: 'screen:pc-a', t: 'Screen', at: 1}}); delete MOD.types.screen; mbCompose()""")
        self.b.js("mbTake('bx:alpha', 'screen:pc-a', [0, 0])")
        self.assertEqual(self.b.js("[!!mbWhere('screen:pc-a'), objs.has('screen:pc-a'), !!wins['screen:pc-a'], document.querySelector('#toast').hidden]"), [True, False, False, False])


if __name__ == "__main__":
    unittest.main()
