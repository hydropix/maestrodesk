"""Slate tray of "To decide" (docs/registry-desk.md#slate-tray) can be grabbed: the tray is drawn with box-shadow rings,
which take no pointer, so a transparent .ad-rim block covers the same area; a press on the tray (engraved name on top)
moves the window instead of falling on the floor.
1) static wiring (app.js, app.css); 2) headless Chromium (CDP, tools of test_layout.py): hit test on the tray, drag.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_a_decider_plateau"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr)
import re
import tempfile
import time
import unittest
from pathlib import Path

import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server, loop, FAKE_SEND)

HERE = Path(__file__).resolve().parent


class WiringTest(unittest.TestCase):
    """Without a browser: hit block in the window, sized on the tray, under the content, never inert."""
    APP = (HERE.parent / "web" / "static" / "app.js").read_text(encoding="utf-8")
    CSS = (HERE.parent / "web" / "static" / "app.css").read_text(encoding="utf-8")

    def test_rim_in_window(self):
        self.assertIn('el.innerHTML = `<div class="ad-rim" aria-hidden="true"></div><div class="win-bar ad-band">', self.APP)
        self.assertIn("const AD_RIM = [14, 42];", self.APP)  # same sizes as --ad-t / --ad-top

    def test_rim_css(self):
        rule = re.search(r"\.adwin\.ad-tray>\.ad-rim\{([^}]*)\}", self.CSS)
        self.assertIsNotNone(rule)
        r = rule.group(1)
        for part in ("display:block", "position:absolute", "z-index:-1", "top:calc(-1 * var(--ad-top)", "bottom:calc(-1 * var(--ad-t)"):
            self.assertIn(part, r)
        self.assertNotIn("pointer-events:none", r)
        self.assertIn("--ad-t:14px;--ad-top:42px;", self.CSS)
        self.assertIn(".adwin.ad-tray{", self.CSS)  # the tray stays overflow:visible (the rim sticks out of the window)
        self.assertIn("overflow:visible;border-radius:22px;box-shadow:var(--ad-hl),var(--ad-ring)", self.CSS)


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestPlateau(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        self.s.set_loops([td.loop("rendu", "Quel rendu garder ?", options=[{"label": "A"}, {"label": "B"}], recommended=0)])
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="plateau-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def mouse(self, x0, y0, x1, y1, steps=8):
        b = self.b
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0, y=y0)
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=x0, y=y0, button="left", clickCount=1, buttons=1)
        for k in range(1, steps + 1):
            b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0 + (x1 - x0) * k / steps, y=y0 + (y1 - y0) * k / steps, button="left", buttons=1)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=x1, y=y1, button="left", clickCount=1, buttons=0)

    def test_tray_grabbed(self):
        b = self.b
        b.screen(1600, 1000, False)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''", 20)
        b.js(td.FAKE_SEND)
        b.wait("!!document.querySelector(\"[data-obj='ad'].ad-tray .ad-rim\")", 25)
        # whole window and tray in the middle of the screen, view set at once (no animation)
        b.js("fit({ x: pos.ad[0] - 80, y: pos.ad[1] - 120, w: objs.get('ad').offsetWidth + 160, h: objs.get('ad').offsetHeight + 200 }, 0.6, true)")
        time.sleep(0.5)
        hit = ("((x, y) => { const e = document.elementFromPoint(x, y);"
               " return e ? (e.closest('[data-obj]')?.dataset.obj || e.tagName + '.' + e.className + '#' + e.id) : 'none'; })")
        geo = b.js("(() => { const w = document.querySelector(\"[data-obj='ad']\").getBoundingClientRect(),"
                   " r = document.querySelector(\"[data-obj='ad'] .ad-rim\").getBoundingClientRect();"
                   " return { w: [w.left, w.top, w.right, w.bottom], r: [r.left, r.top, r.right, r.bottom], vw: innerWidth, vh: innerHeight }; })()")
        w, r = geo["w"], geo["r"]
        self.assertTrue(r[1] < w[1] - 5 and r[0] < w[0] - 3 and r[3] > w[3] + 3, geo)  # the rim sticks out of the window: tray area
        x, y = (w[0] + w[2]) / 2, (r[1] + w[1]) / 2  # thick top of the tray (engraved name), outside the window box
        self.assertTrue(0 < y < geo["vh"] and 0 < x < geo["vw"], geo)
        self.assertEqual(b.js(f"{hit}({x}, {y})"), "ad", geo)
        self.assertEqual(b.js(f"{hit}({(r[0] + w[0]) / 2}, {(w[1] + w[3]) / 2})"), "ad", geo)  # left rim
        # the band and the close button stay on top of the rim
        self.assertEqual(b.js("(() => { const r = document.querySelector(\"[data-obj='ad'] .win-x\").getBoundingClientRect();"
                              " return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2).closest('.win-x') !== null; })()"), True)
        before = b.js("pos.ad.slice()")
        self.mouse(x, y, x + 140, y + 100)
        after = b.js("pos.ad.slice()")
        self.assertNotEqual(before, after)
        self.assertGreater(after[0], before[0])
        self.assertGreater(after[1], before[1])


if __name__ == "__main__":
    unittest.main()
