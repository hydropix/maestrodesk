"""HUD scale (map and #nav zoom, bell / .theme theme) according to the window: uiScale (web/static/layout.js),
CSS zoom --ui-k. End to end in headless Chromium (CDP) on a test desk
(Web of test_reunions): same physical 1920x1080 screen at dpr 1 / 1.5 and zoom 175 % -> HUD of the same physical size;
click on the map always right under the CSS zoom; phone unchanged.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_hud"""
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_reunions as tr  # noqa: E402

SIZE = """(() => { const r = (s) => document.querySelector(s).getBoundingClientRect();
  return {k: +getComputedStyle(document.documentElement).getPropertyValue('--ui-k'), dpr: devicePixelRatio,
          mini: r('#mini').width, theme: r('.hud.theme').width, navRight: innerWidth - r('#nav').right}; })()"""
CLICK = """(() => { const m = document.getElementById('mini'), r = m.getBoundingClientRect(), x = r.left + r.width * 0.7, y = r.top + r.height * 0.5;
  const ev = (t) => m.dispatchEvent(new PointerEvent(t, {bubbles: true, clientX: x, clientY: y, pointerId: 1, button: 0, pointerType: 'mouse'}));
  ev('pointerdown'); ev('pointerup');
  const v = [...m.children].find((d) => d.className === 'mm-view').getBoundingClientRect();
  return [v.left + v.width / 2 - x, v.top + v.height / 2 - y]; })()"""


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestHud(unittest.TestCase):
    def setUp(self):
        self.w = tr.Web()
        self.prof = tempfile.TemporaryDirectory(prefix="hud-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def load(self, w, h, dpr, mobile=False):
        self.b.page("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=dpr, mobile=mobile)
        self.b.goto(self.w.base + "/")
        self.b.wait("typeof MaestroLayout === 'object' && document.getElementById('net-led').className.includes('led-t')", 20)
        if not mobile and self.b.js("document.getElementById('nav-panel').hidden"):
            self.b.js("document.getElementById('nav-btn').click()")
        time.sleep(0.3)
        return self.b.js(SIZE)

    def test_meme_taille_physique(self):
        ref = self.load(1920, 955, 1)
        self.assertEqual(ref["k"], 1)
        self.assertAlmostEqual(ref["mini"], 232, delta=1)
        for w, h, dpr in [(1280, 620, 1.5), (1097, 530, 1.75)]:  # Windows 150 %, browser zoom 175 %
            got = self.load(w, h, dpr)
            self.assertLess(got["k"], 1)
            self.assertAlmostEqual(got["mini"] * dpr, ref["mini"], delta=ref["mini"] * 0.05, msg=(w, h, dpr, got))
            self.assertAlmostEqual(got["theme"] * dpr, ref["theme"], delta=ref["theme"] * 0.05, msg=(w, h, dpr, got))
            self.assertAlmostEqual(got["navRight"], 24 * got["k"], delta=1)  # edge margin included in the scale
            dx, dy = self.b.js(CLICK)  # click on the map: the view centers under the pointer
            self.assertLess(abs(dx) + abs(dy), 3, (w, h, dpr))
        # browser zoom changed without reloading: redone on resize
        self.b.page("Emulation.setDeviceMetricsOverride", width=1920, height=955, deviceScaleFactor=1, mobile=False)
        self.b.wait("+getComputedStyle(document.documentElement).getPropertyValue('--ui-k') === 1", 5)

    def test_petite_fenetre_plancher_et_telephone(self):
        self.assertEqual(self.load(800, 500, 1)["k"], 0.85)  # dpr 1 : jamais sous 0,85
        self.assertEqual(self.load(390, 844, 3, mobile=True)["k"], 1)


if __name__ == "__main__":
    unittest.main()
