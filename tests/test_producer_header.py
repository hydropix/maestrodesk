"""Producer's window without the management of its context (docs/session-cleanup.md, "What the desk shows"): nothing in the page
nor in the texts, `session` of /api/state reduced to what still has a reader; in a browser, header, price of an aside, menu banner."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401
import json
import re
import tempfile
import unittest
import urllib.request

import test_decisions as td  # noqa: E402  (Server)
import test_layout as tl  # noqa: E402

ROOT = tl.ROOT


@unittest.skipUnless(tl.VENV_PY.exists(), "venv de dispatch absent")
class TestState(unittest.TestCase):
    def test_session(self):
        s = td.Server()
        try:
            s.start()
            with urllib.request.urlopen(s.base + "/api/state", timeout=10) as r:
                got = json.loads(r.read())["session"]
        finally:
            s.close()
        # context: price of an aside; step, mode: deploy.sh; wait, last: why a cleanup waits or failed
        self.assertEqual(set(got), {"context", "mode", "step", "wait", "last"})


class TestPage(unittest.TestCase):
    def test_nothing_left(self):
        for name in ("index.html", "app.js", "app.css"):
            text = (ROOT / "web" / "static" / name).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"c-ctx|con-ctx|ctx-tip|ctxAsk|api/session/reset", text), name)


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestDesk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = td.Server()
        cls.addClassCleanup(cls.s.close)
        cls.s.start()
        prof = tempfile.TemporaryDirectory(prefix="header-cdp-")
        cls.addClassCleanup(prof.cleanup)
        cls.b = tl.Cdp(prof.name)
        cls.addClassCleanup(cls.b.close)
        cls.b.screen(1600, 1000, False)
        cls.b.goto(cls.s.base + "/")
        cls.b.wait("typeof D !== 'undefined' && !!D")

    def test_header(self):
        self.assertEqual(self.b.js("[...document.querySelector('.con-head').children].map((e) => e.id || e.classList[0] || e.tagName).join(' ')"),
                         "logo DIV grow c-quota scr ph-only")

    def test_price_of_an_aside(self):
        self.assertIn("165k", self.b.js("(() => { const s = D.session; D.session = {...s, context: 165000}; const t = asideFullCost(); D.session = s; return t; })()"))

    def test_button_of_the_menu_banner(self):
        self.assertEqual(self.b.js("""(() => { const d = document.createElement('div'); d.className = 'b-menu';
          d.innerHTML = '<button type="button" class="ctx-btn">x</button>'; document.body.append(d);
          const c = getComputedStyle(d.firstChild), r = [Math.round(parseFloat(c.height)), Math.round(parseFloat(c.borderTopWidth)), c.cursor].join(' '); d.remove(); return r; })()"""), "34 1 pointer")  # rounded: the page may be scaled


if __name__ == "__main__":
    unittest.main()
