"""Module `screen` (modules/screen/README.md): "View screen" link on the card of the PCs that have an address in the
setting screen_urls. Pure part (addresses) anywhere; server part and Chromium part on Linux, fake data only.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_screen_module"""
import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
spec = importlib.util.spec_from_file_location("screen_web", ROOT / "modules" / "screen" / "web.py")
screen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(screen)

try:
    import fcntl  # noqa: F401
    import test_decisions as td
    import test_layout as tl
except ImportError:  # Windows: pure part only
    td = tl = None

URL_A = 'https://screen.example.com/view?host=1&q="4k"#full'
URLS = {"pc-a": URL_A, "pc-bad": "javascript:alert(1)", "pc-unknown": "http://192.0.2.1:8080/"}
LINK = "[data-card-link=\"screen:screen\"]"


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


def desk(modules, urls=URLS):
    """test_decisions.Server with two PCs and the setting in the instance file."""
    s = td.Server()
    s.home.mkdir(parents=True, exist_ok=True)
    (s.home / "config.json").write_text(json.dumps({"projects": {}, "machines": {
        m: {"host": "local", "shell": "posix", "claude": "true", "transport": "local", "place": p}
        for m, p in (("pc-a", "Atelier"), ("pc-b", "Salon"), ("pc-bad", "Grenier"))}}), encoding="utf-8")
    inst = Path(s.tmp.name) / "instance"
    inst.mkdir()
    s.instance = inst / "config.json"
    s.instance.write_text(json.dumps({"screen_urls": urls}), encoding="utf-8")
    s.env.update(MAESTRO_INSTANCE=str(inst), MAESTRO_MODULES=modules)
    s.env.pop("MAESTRO_SCREEN_URLS", None)
    s.start()
    return s


@unittest.skipUnless(tl and tl.VENV_PY.exists(), "venv de dispatch absent")
class Server(unittest.TestCase):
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
        self.assertNotIn("screen_urls", self.state(self.serve("none")))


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
        self.b.wait("!!window.Maestro?.modules?.ready && document.querySelectorAll('.machine').length === 3", 30)

    def links(self):
        return self.b.js(f"[...document.querySelectorAll('{LINK}')].map((a) => [a.closest('[data-obj]').dataset.obj, a.getAttribute('href'), a.target, a.rel])")

    def test_link_on_the_configured_pc_only(self):
        self.open("screen")
        want = [["m:pc-a", URL_A, "_blank", "noopener noreferrer"]]
        self.assertEqual(self.links(), want)
        self.assertIn("Atelier", self.b.js(f"document.querySelector('{LINK}').title"))
        self.assertEqual(self.b.js(f"document.querySelector('{LINK}').getClientRects().length > 0"), True)
        # card rewritten (place renamed): the link stays; one line of text, inside the card
        self.b.js("D.machines.find((m) => m.name === 'pc-a').place = 'Bureau'; delete sigs.machines; renderMachines()")
        self.assertEqual(self.links(), want)
        time.sleep(5)  # a few polls
        self.assertEqual(self.links(), want)
        box = self.b.js(f"(() => {{ const a = document.querySelector('{LINK}'), c = a.closest('.machine'); return [a.offsetHeight, a.scrollHeight, a.offsetLeft + a.offsetWidth <= c.offsetLeft + c.offsetWidth]; }})()")
        self.assertLessEqual(box[1], box[0])
        self.assertTrue(box[2])
        # address changed in the instance: the card follows without a reload
        self.s.instance.write_text(json.dumps({"screen_urls": {"pc-b": "https://b.example/"}}), encoding="utf-8")
        self.b.wait(f"document.querySelector('{LINK}')?.closest('[data-obj]').dataset.obj === 'm:pc-b'", 20)
        self.assertEqual(self.links(), [["m:pc-b", "https://b.example/", "_blank", "noopener noreferrer"]])

    def test_click_keeps_the_native_link(self):
        self.open("screen")
        # no other click handler of the desk takes the link over; the tab itself is not opened here
        self.b.js("""D.screen_urls = {'pc-a': location.origin + '/?screen-tab'}; renderMachines();
          window.__clicked = null; document.addEventListener('click', (e) => { const a = e.target.closest('a'); window.__clicked = [a?.target, a?.rel, e.defaultPrevented]; e.preventDefault(); });""")
        self.b.js(f"document.querySelector('{LINK}').click()")
        self.assertEqual(self.b.js("window.__clicked"), ["_blank", "noopener noreferrer", False], "native behaviour of the link kept")

    def test_module_off(self):
        self.open("none")
        self.assertEqual(self.b.js("document.querySelectorAll('[data-card-link], .m-links').length"), 0)


if __name__ == "__main__":
    unittest.main()
