"""Desk without any module (MAESTRO_MODULES=none, docs/modules.md#desk-side): no console error, no failed request,
no orphan button (tickets, dictation, aside); a module window kept in the saved layout is forgotten. Control run
with the test modules on (presence, voice, aside by default): the same controls show up. Plus a static check:
app.js carries no OpenProject code (it lives in the private module since lot 3).
Headless Chromium through CDP (test_layout.Cdp), real web/app.py (test_decisions.Server).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_sans_module"""
import json
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_decisions as td  # noqa: E402
import test_layout as tl  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
# Installed before any script of the page: errors, rejections, console.error and failed fetches are all kept
WATCH = """window.__errs = [];
addEventListener('error', (e) => window.__errs.push('error: ' + (e.message || e.target?.src || e.target?.href || '?')), true);
addEventListener('unhandledrejection', (e) => window.__errs.push('rejection: ' + String(e.reason)));
const ce = console.error; console.error = (...a) => { window.__errs.push('console: ' + a.map(String).join(' ')); ce.apply(console, a); };
const f0 = window.fetch; window.fetch = (u, o) => f0(u, o).then((r) => {
  if (r.status === 404 || r.status === 405) window.__errs.push('fetch ' + r.status + ': ' + u); return r; });"""
CORE_BUTTONS = {"hist-btn", "mem-btn", "jr-btn", "dl-btn", "pi-btn"}


class AppJs(unittest.TestCase):
    def test_no_openproject_code_in_core(self):
        src = (ROOT / "web" / "static").glob("*.*")
        pat = re.compile(r"openproject|opnew|op-btn|tnWin|OP_ID|op_rev|tickets_doc|\bD\??\.tickets\b|'tn:|/api/m/tickets",
                         re.I)
        hits = [f"{p.name}:{i}" for p in src if p.suffix in (".js", ".css", ".html")
                for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if pat.search(line)]
        self.assertEqual(hits, [])


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Base(unittest.TestCase):
    MODULES = "none"

    def setUp(self):
        self.s = td.Server()
        self.s.env["MAESTRO_MODULES"] = self.MODULES
        self.s.set_loops([td.loop("l1", "On publie la version 2 ?", recommendation="oui")])
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="sans-module-cdp-")
        self.b = tl.Cdp(self.prof.name)
        self.b.page("Page.enable")
        self.b.page("Page.addScriptToEvaluateOnNewDocument", source=WATCH)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def load(self, w=1600, h=1000, mobile=False):
        b = self.b
        b.screen(w, h, mobile)
        b.goto(self.s.base + "/")
        b.wait("!!window.Maestro?.modules?.ready && document.getElementById('net-led').className.includes('led-t')", 30)
        time.sleep(1.5)  # a few polls: renders, decision windows

    def buttons(self):
        return set(self.b.js("[...document.querySelectorAll('.con-tools button')].filter((x) => !x.hidden).map((x) => x.id)"))

    def select_in(self, sel):
        """Select the text of an element the aside button listens to; True if "Demander..." shows up."""
        b = self.b
        b.js(f"getSelection().selectAllChildren(document.querySelector({json.dumps(sel)}))")
        time.sleep(0.6)
        return b.js("[...document.querySelectorAll('.aside-btn')].some((x) => !x.hidden)")

    def field_mics(self):
        # the dictation field of a decision is folded (« Autre… »): count the microphones that would show
        return self.b.js("[...document.querySelectorAll('[data-dict] .mic')].filter((x) => !x.hidden && getComputedStyle(x).display !== 'none').length")


class SansModule(Base):
    def test_bureau(self):
        b = self.b
        # A Tickets window kept in the shared layout (module on before): forgotten, no broken window, no error
        code, _ = tl_call(self.s, "/api/layout", {"c": "desktop", "force": True, "layout": {
            "pos": {"op": [100, 100], "tn:n1": [200, 200]}, "order": ["op", "tn:n1"],
            "wins": {"op": {"type": "op", "w": 900, "h": 600}, "tn:n1": {"type": "opnew", "draft": "n1", "w": 500, "h": 600}}}})
        self.assertEqual(code, 200)
        self.load()
        self.assertEqual(b.js("Maestro.modules.list().filter((m) => m.enabled).map((m) => m.id)"), [])
        self.assertFalse(b.js("'op' in wins || 'tn:n1' in wins || !!document.querySelector('[data-obj=op]')"))
        self.assertTrue(b.js("document.documentElement.classList.contains('no-voice')"))
        self.assertEqual(self.buttons() - CORE_BUTTONS, set(), "no module button")
        self.assertIsNone(b.js("document.getElementById('op-btn')"))
        self.assertTrue(b.js("document.getElementById('mic').hidden"), "no microphone")
        # decision window (field with dictation): no microphone in the fields
        b.wait("!!document.querySelector('.adwin [data-dict]')", 15)
        self.assertEqual(self.field_mics(), 0)
        # Memory window: no "Dictée" tab
        b.js("document.getElementById('mem-btn').click()")
        b.wait("!!document.querySelector('.mem-tab')")
        self.assertNotIn("dictee", b.js("[...document.querySelectorAll('.mem-tab')].map((x) => x.dataset.memTab)"))
        # selection: no « Demander… » (aside module off)
        self.assertFalse(self.select_in(".adwin .q-text"))
        self.assertEqual(b.js("window.__errs"), [])

    def test_telephone(self):
        b = self.b
        self.load(390, 844, mobile=True)
        # keyboard composer straight away, no audio button nor « dictation unavailable » message
        self.assertTrue(b.js("document.getElementById('composer').classList.contains('typing')"))
        self.assertTrue(b.js("!document.getElementById('kb-btn').offsetParent && !document.getElementById('mic').offsetParent"))
        self.assertTrue(b.js("document.getElementById('voice-msg').hidden"))
        self.assertTrue(b.js("!!document.getElementById('msg').offsetParent"), "text field shown")
        b.js("document.getElementById('ph-menu-btn').click()")
        b.wait("!!document.querySelector('[data-ph=\"hist\"]')")
        self.assertEqual(b.js("[...document.querySelectorAll('[data-ph^=\"mod:\"]')].length"), 0)
        self.assertEqual(b.js("window.__errs"), [])


class AvecModules(Base):
    """Control: with the test modules (presence, voice; aside on by default) the controls are there."""
    MODULES = "presence,voice"

    def test_bureau(self):
        b = self.b
        self.load()
        self.assertEqual(sorted(b.js("Maestro.modules.list().filter((m) => m.enabled).map((m) => m.id)")),
                         ["aside", "presence", "voice"])
        self.assertFalse(b.js("document.documentElement.classList.contains('no-voice')"))
        b.wait("!!document.querySelector('.adwin [data-dict]')", 15)
        self.assertGreater(self.field_mics(), 0)
        b.js("document.getElementById('mem-btn').click()")
        b.wait("!!document.querySelector('.mem-tab')")
        self.assertIn("dictee", b.js("[...document.querySelectorAll('.mem-tab')].map((x) => x.dataset.memTab)"))
        self.assertTrue(self.select_in(".adwin .q-text"))
        self.assertEqual(b.js("window.__errs"), [])


def tl_call(server, path, body):
    """POST to the test desk (same headers as the page)."""
    import urllib.request
    import urllib.error
    req = urllib.request.Request(server.base + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "X-Maestro": "1"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


if __name__ == "__main__":
    unittest.main()
