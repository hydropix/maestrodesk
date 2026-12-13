"""Map and zoom (#nav): tools in the bottom pill (- + See all, Clear the drawing,
? shortcuts), map alone above. End to end in headless Chromium (CDP) on a test desk (Web of
test_reunions), at the sizes of the home PC (1080p at 150 % -> 1280 x 620 CSS px, dpr 1.5) and of the studio
(2560 x 1351, dpr 1):
nothing under the map but the pill, tools only unfolded, on one line, active buttons, eraser depending on the drawing;
bell and theme (.theme, top right): same pill, same buttons and icons as the map, in place.
Screenshot: MAESTRO_SHOTS=<folder>. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_plan"""
import base64
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_reunions as tr  # noqa: E402

SIZES = {"maison": (1280, 620, 1.5), "studio": (2560, 1351, 1)}
GEOM = """(() => { const r = (s) => { const b = document.querySelector(s).getBoundingClientRect(); return {l: b.left, t: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height}; };
  const vis = (s) => !!document.querySelector(s).offsetParent;
  return {mini: r('#mini'), panel: r('#nav-panel'), bar: r('.nav-bar'), nav: r('#nav'), dpr: devicePixelRatio,
          tools: vis('#nav-tools'), clr: vis('#ink-clear'), help: document.getElementById('nav-help').title,
          tops: [...document.querySelectorAll('#nav-tools > *, #nav-btn')].filter((e) => e.offsetParent).map((e) => Math.round(e.getBoundingClientRect().top + e.getBoundingClientRect().height / 2)),
          old: ['z-pct', 'ink-row'].filter((i) => document.getElementById(i)).length}; })()"""
INK = """(() => { const c = document.getElementById('o-console'), x = c.offsetLeft, y = c.offsetTop + c.offsetHeight + 60, p = [];
  for (let t = 0; t <= 40; t++) p.push(Math.round(x + t * 14), Math.round(y + Math.sin(t / 4) * 30));
  ink.push({i: 'plan1', p}); inkChanged(); })()"""
PCT = "document.getElementById('nav-pct').textContent"
CORNER = """(() => { const r = (e) => e.getBoundingClientRect(), q = (s) => document.querySelector(s);
  const box = (e) => [Math.round(r(e).width * 100) / 100, Math.round(r(e).height * 100) / 100];
  return {bar: box(q('.nav-bar')), theme: box(q('.hud.theme')), tool: box(q('#z-in')), ico: box(q('#z-fit svg')),
          btns: ['#box-new', '#push-btn', '#theme-btn'].map((s) => box(q(s))),
          icos: [...document.querySelectorAll('.hud.theme svg')].filter((e) => e.getBoundingClientRect().width).map(box),
          right: innerWidth - r(q('.hud.theme')).right, top: r(q('.hud.theme')).top,
          k: +getComputedStyle(document.documentElement).getPropertyValue('--ui-k')}; })()"""


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestPlan(unittest.TestCase):
    def setUp(self):
        self.w = tr.Web()
        self.prof = tempfile.TemporaryDirectory(prefix="plan-cdp-")
        self.b = tl.Cdp(self.prof.name)
        self.b.page("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "dark"}])

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def load(self, w, h, dpr):
        self.b.page("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=dpr, mobile=False)
        self.b.goto(self.w.base + "/")
        self.b.wait("typeof MaestroLayout === 'object' && document.getElementById('net-led').className.includes('led-t')", 20)

    def nav(self, on):
        if self.b.js("document.getElementById('nav-panel').hidden") == on:
            self.b.js("document.getElementById('nav-btn').click()")
        time.sleep(0.3)
        return self.b.js(GEOM)

    def shot(self, name, w, h, g):
        if tr.SHOTS:
            cw, ch = g["nav"]["w"] + 240, g["nav"]["h"] + 120
            clip = {"x": w - cw, "y": h - ch, "width": cw, "height": ch, "scale": 1}
            Path(tr.SHOTS, name).write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png", clip=clip)["data"]))

    def test_pastille(self):
        for name, (w, h, dpr) in SIZES.items():
            with self.subTest(name):
                self.load(w, h, dpr)
                g = self.nav(False)  # folded: the pill alone, without tools
                self.assertFalse(g["tools"])
                self.assertAlmostEqual(g["bar"]["h"] * dpr / self.b.js("+getComputedStyle(document.documentElement).getPropertyValue('--ui-k')"), 34 * dpr, delta=1)
                self.shot(f"plan-replie-{name}.png", w, h, g)
                g = self.nav(True)
                self.assertTrue(g["tools"])
                self.assertEqual(g["old"], 0)  # no more % nor "Drawing" line in the panel
                self.assertFalse(g["clr"])  # no drawing: no eraser
                self.assertIn("Ctrl 0 = 100 %", g["help"])
                self.assertLess(abs(g["panel"]["b"] - g["mini"]["b"]) * dpr, 8 * dpr)  # nothing under the map in the panel
                below = (g["nav"]["b"] - g["mini"]["b"]) * dpr  # map -> bottom of the HUD, physical px
                self.assertLess(below, 50 * dpr, g)  # avant : ~145 px physiques
                self.assertLessEqual(max(g["tops"]) - min(g["tops"]), 1, g["tops"])  # a single line
                self.assertLessEqual(g["bar"]["w"], g["panel"]["w"] + 1)  # no wider than the map
                # boutons actifs
                z0 = self.b.js(PCT)
                self.b.js("document.getElementById('z-in').click()")
                self.b.wait(f"{PCT} !== {z0!r}", 5)
                z1 = self.b.js(PCT)
                self.b.js("document.getElementById('z-out').click()")
                self.b.wait(f"{PCT} !== {z1!r}", 5)
                self.b.js("document.getElementById('z-in').click(); document.getElementById('z-in').click()")
                time.sleep(0.6)
                z2 = self.b.js(PCT)
                self.b.js("document.getElementById('z-fit').click()")
                self.b.wait(f"{PCT} !== {z2!r}", 5)
                # drawing: the eraser appears, erases, disappears
                self.b.js(INK)
                g = self.b.js(GEOM)
                self.assertTrue(g["clr"])
                self.assertLessEqual(max(g["tops"]) - min(g["tops"]), 1, g["tops"])
                self.assertLessEqual(g["bar"]["w"], g["panel"]["w"] + 1)
                self.shot(f"plan-deplie-{name}.png", w, h, g)
                self.b.js("document.getElementById('ink-clear').click()")
                self.assertEqual(self.b.js("ink.length"), 0)
                self.assertFalse(self.b.js(GEOM)["clr"])
                self.assertFalse(self.nav(False)["tools"])

    def test_coin_cloche_theme(self):
        for name, (w, h, dpr) in SIZES.items():
            with self.subTest(name):
                self.load(w, h, dpr)
                self.nav(True)
                c = self.b.js(CORNER)
                self.assertEqual(c["theme"][1], c["bar"][1], c)  # same pill height
                for b in c["btns"]:
                    self.assertEqual(b, c["tool"], c)  # same buttons
                self.assertEqual(len(c["icos"]), 3, c)  # new box + bell + sun or moon
                for i in c["icos"]:
                    self.assertEqual(i, c["ico"], c)  # same icons
                self.assertAlmostEqual(c["right"], 24 * c["k"], delta=0.5)  # same place, scaled
                self.assertAlmostEqual(c["top"], 24 * c["k"], delta=0.5)
                if tr.SHOTS:
                    cw, ch = 420, 160
                    clip = {"x": w - cw, "y": 0, "width": cw, "height": ch, "scale": 1}
                    Path(tr.SHOTS, f"coin-haut-{name}.png").write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png", clip=clip)["data"]))

    def test_telephone_cache(self):
        self.b.page("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=3, mobile=True)
        self.b.goto(self.w.base + "/")
        self.b.wait("typeof MaestroLayout === 'object'", 20)
        time.sleep(0.5)
        self.assertFalse(self.b.js("!!document.getElementById('nav').offsetParent || getComputedStyle(document.getElementById('nav')).display !== 'none'"))


if __name__ == "__main__":
    unittest.main()
