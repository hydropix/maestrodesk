"""Scrollbars easier to grab: grab zone widened to the left of the native
bar (sbHit, app.js), slightly thicker thumb on hover (.sb-near), drag = scroll, no window
move, content width unchanged; phone: nothing. Headless Chromium (CDP) on a test desk.
Screenshots: MAESTRO_SHOTS=<folder>. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_ascenseur"""
import tempfile
import time
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dictee_trace as dt  # noqa: E402
import test_layout as tl  # noqa: E402
from test_saisie_audio import Base, FAKE_MIC  # noqa: E402

FILL = """(() => { const c = document.getElementById('chat'); const d = document.createElement('div'); d.id = 'sb-fill';
  d.style.cssText = 'height:4000px;min-height:4000px;flex:none'; d.textContent = 'x'; c.appendChild(d); c.scrollTop = 0;
  const r = c.getBoundingClientRect(), k = r.width / c.offsetWidth, bw = c.offsetWidth - c.clientWidth - c.clientLeft * 2;
  return { right: r.right - c.clientLeft * k, top: r.top, bottom: r.bottom, k, bw, cw: c.clientWidth }; })()"""


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Ascenseur(Base):
    def setUp(self):
        self.w = dt.Web()
        self.prof = tempfile.TemporaryDirectory(prefix="ascenseur-cdp-")
        self.b = tl.Cdp(self.prof.name, FAKE_MIC)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def ev(self, ty, x, y, buttons=0):
        kw = {"button": "left", "clickCount": 1} if ty != "mouseMoved" else ({"button": "left"} if buttons else {})
        self.b.page("Input.dispatchMouseEvent", type=ty, x=x, y=y, buttons=buttons, **kw)

    def test_pc(self):
        b = self.b
        self.open(self.w.base, 1280, 800, False)
        g = b.js(FILL)
        self.assertGreater(g["bw"], 0, "barre native visible")
        bar = g["bw"] * g["k"]
        zone = max(18, bar + 8)
        x_in, x_out = g["right"] - zone + 2, g["right"] - zone - 4
        y = g["top"] + 40
        hit = lambda x: b.js(f"(() => {{ const h = sbHit(document.elementFromPoint({x}, {y}), {x}, {y}); return h ? h.el.id : null; }})()")
        self.assertEqual(hit(x_in), "chat", f"zone de saisie ≥ {zone:.1f} px d'écran (barre {bar:.1f} px)")
        self.assertIsNone(hit(x_out), "hors de la zone : contenu normal")
        # hover -> thicker thumb, content width unchanged
        self.ev("mouseMoved", x_in, y)
        b.wait("document.getElementById('chat').classList.contains('sb-near')", 5)
        self.assertEqual(b.js("document.getElementById('chat').clientWidth"), g["cw"], "largeur du contenu inchangée")
        self.shot("ascenseur-survol.png")
        con = b.js("JSON.stringify(document.getElementById('chat').closest('[data-obj]')?.getBoundingClientRect())")
        # drag from the thumb (top of the track): 120 px down
        y0 = g["top"] + (10 + 4) * g["k"]
        self.ev("mousePressed", x_in, y0, 1)
        for i in range(1, 11):
            self.ev("mouseMoved", x_in, y0 + 12 * i, 1)
            time.sleep(0.02)
        self.ev("mouseReleased", x_in, y0 + 120)
        time.sleep(0.2)
        st = b.js("document.getElementById('chat').scrollTop")
        ch, sh = b.js("[document.getElementById('chat').clientHeight, document.getElementById('chat').scrollHeight]")
        track = ch - 20
        expect = 120 / g["k"] * (sh - ch) / (track - max(16, track * ch / sh))
        self.assertGreater(st, expect * 0.8, f"le glisser fait défiler ({st} px, attendu ≈ {expect:.0f})")
        self.assertLess(st, expect * 1.2 + 2)
        self.assertEqual(b.js("JSON.stringify(document.getElementById('chat').closest('[data-obj]')?.getBoundingClientRect())"), con, "la fenêtre ne bouge pas")
        self.assertFalse(b.js("document.getElementById('chat').classList.contains('sb-drag')"))
        # press below the thumb: it centers under the pointer (scrolls down)
        self.ev("mousePressed", x_in, g["bottom"] - 30, 1)
        self.ev("mouseReleased", x_in, g["bottom"] - 30)
        self.assertGreater(b.js("document.getElementById('chat').scrollTop"), st + 100, "appui hors du curseur : saut")
        self.assertEqual(b.js("window.__errs"), [])

    def test_telephone(self):
        b = self.b
        self.open(self.w.base, 390, 844, True)
        g = b.js(FILL)
        y = g["top"] + 40
        for x in (g["right"] - 3, g["right"] - 12):
            self.assertIsNone(b.js(f"(isPhone() || !sbHit(document.elementFromPoint({x}, {y}), {x}, {y})) ? null : 1"))
        self.assertFalse(b.js("document.querySelector('.sb-near') !== null"))


if __name__ == "__main__":
    unittest.main()
