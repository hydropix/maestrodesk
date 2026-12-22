"""Desk: drawing load of the plane (docs/desk-scale.md#drawing-load). will-change only lasts while
the view moves and is dropped for a frame when the zoom falls well under the scale drawn; ?rendu=a / b / c variants.
Headless Chromium (test_layout.py), test app.py of test_decisions.py. The graphics memory itself is measured by
tests/bench_dessin.py.
Run: python3 -m unittest tests.test_charge_dessin"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tempfile
import unittest

import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server)

WC = "getComputedStyle(world).willChange"
VIEW = "(() => { stopAnim(); V.z = %s; applyView(); return " + WC + "; })()"


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestChargeDessin(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="dessin-cdp-")
        self.b = tl.Cdp(self.prof.name)
        self.b.screen(1600, 1000)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def open(self, q=""):
        self.b.goto(self.s.base + "/?readonly=1" + q)
        self.b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''")

    def test_will_change_pendant_le_geste(self):
        b = self.b
        self.open()
        b.js(VIEW % 1)
        b.wait(WC + " === 'auto'", 5)  # at rest: free to be drawn at the scale shown
        self.assertIn("translateZ(0", b.js("world.style.transform"), "le plan reste une couche à part")
        self.assertEqual(b.js(VIEW % 0.9), "transform", "petit mouvement : dessin gardé")
        self.assertEqual(b.js(VIEW % 0.5), "auto", "dézoom : redessiné à la nouvelle échelle")
        self.assertEqual(b.js(VIEW % 0.45), "transform")
        self.assertEqual(b.js(VIEW % 0.2), "auto", "deuxième palier")
        self.assertEqual(b.js(VIEW % 0.19), "transform")
        b.wait(WC + " === 'auto'", 5)

    def test_variantes(self):
        b = self.b
        self.open("&rendu=a")  # as before
        self.assertEqual([b.js(VIEW % 1), b.js(VIEW % 0.2)], ["transform", "transform"])
        self.assertNotIn("translateZ", b.js("world.style.transform"))
        self.open("&rendu=b")  # no blur, no animation
        self.assertEqual(b.js("getComputedStyle(document.querySelector('.theme')).backdropFilter"), "none")
        self.assertEqual(b.js("document.getAnimations().filter((a) => world.contains(a.effect.target)).length"), 0)
        self.open("&rendu=c")  # no layer
        self.assertEqual([b.js(VIEW % 1), b.js(VIEW % 0.9)], ["auto", "auto"])
        self.assertNotIn("translateZ", b.js("world.style.transform"))
        self.open("&rendu=x")  # unknown: normal desk
        self.assertFalse(b.js("'rendu' in document.documentElement.dataset"))


if __name__ == "__main__":
    unittest.main()
