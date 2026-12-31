"""Mixed zoom and pan: a single view state is authoritative, the target; pan and zoom modify it,
the animation only brings the display to it. View trajectory sampled frame by frame (requestAnimationFrame) in
headless Chromium, real mouse events (CDP):
- middle-button pan + wheel notches, pan + trackpad pinch burst (Ctrl + wheel): the map point
  grabbed stays under the pointer at each frame, the level never goes back;
- mouse wheel notches while moving, trackpad burst while moving: level and position monotonic
  (no step back at the start of each animation);
- "See all", then a pan during its animation, and F (floor then console): monotonic trajectory to the target.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_zoom_trajectoire"""
import json
import math
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_reunions as tr  # noqa: E402

# Sampling, at each frame, of the displayed view and of the last pointer point: [t, x, y, z, px, py]
REC = """((cx, cy) => {
  const S = window.__rec = { on: true, tr: [], cur: [cx, cy] };
  const at = (e) => { S.cur = [e.clientX, e.clientY]; };
  addEventListener('pointermove', at, true); addEventListener('wheel', at, true);
  const loop = (t) => { if (!S.on) return; S.tr.push([t, V.x, V.y, V.z, S.cur[0], S.cur[1]]); requestAnimationFrame(loop); };
  requestAnimationFrame(loop);
})"""
EPS = 1e-6


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestZoomTrajectoire(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = tr.Web()

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def setUp(self):
        self.prof = tempfile.TemporaryDirectory(prefix="zoomtraj-cdp-")
        self.b = b = tl.Cdp(self.prof.name)
        self.W, self.H = 1600, 1000
        b.screen(self.W, self.H)
        b.page("Emulation.setFocusEmulationEnabled", enabled=True)
        b.goto(self.w.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== '' && objs.has('pcs')", 20)  # pcs: created by the first /api/state
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)));"
             "for (const id of Object.keys(wins)) closeWin(id);")

    def tearDown(self):
        self.assertEqual(self.b.js("window.__errs"), [])
        self.b.close()
        self.prof.cleanup()

    # ---------- outils ----------
    def mouse(self, kind, x, y, **kw):
        self.b.page("Input.dispatchMouseEvent", type=kind, x=x, y=y, **kw)

    def start(self, z=0.3, at=(0, 0)):
        """View set (map origin at top left, pointer to the right and below), sampling started."""
        self.b.js(f"stopAnim(); goView(0, 0, {z}, true)")
        time.sleep(0.1)
        self.b.js(f"{REC}({at[0]}, {at[1]})")
        time.sleep(0.05)

    def finish(self):
        self.b.wait("!T", 5)
        time.sleep(0.1)
        return self.b.js("(() => { __rec.on = false; return __rec.tr; })()")

    def assert_monotone(self, trj, col, sign, what):
        """Each frame advances in direction `sign` (+1 increasing, -1 decreasing), never backwards."""
        back = [(round(a[0]), a[col], b[col]) for a, b in zip(trj, trj[1:]) if (b[col] - a[col]) * sign < -EPS * max(1, abs(a[col]))]
        self.assertEqual(back, [], f"{what} : retour en arrière ({len(back)} images)")

    def assert_held(self, trj, what):
        """The map point under the pointer at the start stays there at each frame (offset in screen px)."""
        f0 = trj[0]
        gx, gy = (f0[4] - f0[1]) / f0[3], (f0[5] - f0[2]) / f0[3]
        drift = max(math.hypot(gx * f[3] + f[1] - f[4], gy * f[3] + f[2] - f[5]) for f in trj)
        self.assertLess(drift, 1.0, f"{what} : le point saisi glisse sous le pointeur ({drift:.1f} px)")

    def pan_with(self, wheel):
        x0, y0 = 600, 400
        self.mouse("mouseMoved", x0, y0)
        self.start(at=(x0, y0))
        self.mouse("mousePressed", x0, y0, button="middle", buttons=4, clickCount=1)
        x = y = 0
        for i in range(50):
            x, y = x0 + 6 * i, y0 + 3 * i
            self.mouse("mouseMoved", x, y, button="middle", buttons=4)
            wheel(i, x, y)
            time.sleep(0.012)
        self.mouse("mouseReleased", x, y, button="middle", buttons=0, clickCount=1)
        return self.finish()

    # ---------- wheel and pad mixed with the pan ----------
    def test_pan_et_crans(self):
        """Middle button held (background drag) and wheel notches during the drag."""
        def wheel(i, x, y):
            if i % 4 == 1:
                self.mouse("mouseWheel", x, y, deltaX=0, deltaY=-100, buttons=4)
        trj = self.pan_with(wheel)
        self.assertGreater(trj[-1][3], 0.3 * 1.12 ** 10)  # 13 notches: the zoom did happen
        self.assert_monotone(trj, 3, +1, "niveau")
        self.assert_held(trj, "pan + molette")

    def test_pan_et_pincement_pave(self):
        """Background drag and trackpad pinch burst (Ctrl + wheel, small deltas)."""
        def wheel(i, x, y):
            self.mouse("mouseWheel", x, y, deltaX=0, deltaY=-3.5, modifiers=2, buttons=4)
        trj = self.pan_with(wheel)
        self.assertGreater(trj[-1][3], 1.0)
        self.assert_monotone(trj, 3, +1, "niveau")
        self.assert_held(trj, "pan + pincement")

    # ---------- wheel with the mouse moving ----------
    def test_crans_souris_en_mouvement(self):
        self.mouse("mouseMoved", 500, 400)
        self.start()
        for i in range(40):
            x, y = 500 + 10 * i, 400 + 4 * i
            self.mouse("mouseMoved", x, y)
            if i % 4 == 0:
                self.mouse("mouseWheel", x, y, deltaX=0, deltaY=-100)
            time.sleep(0.016)
        trj = self.finish()
        self.assertGreater(trj[-1][3], 0.3 * 1.12 ** 9)
        self.assert_monotone(trj, 3, +1, "niveau")
        # Zoom in, pointer always to the right and below the map origin: it only moves away (top left)
        self.assert_monotone(trj, 1, -1, "x")
        self.assert_monotone(trj, 2, -1, "y")

    def test_pave_souris_en_mouvement(self):
        """Two-finger trackpad scroll (continuous deltas, every 8 ms) while the pointer moves."""
        self.mouse("mouseMoved", 500, 400)
        self.start()
        for i in range(80):
            x, y = 500 + 5 * i, 400 + 2 * i
            self.mouse("mouseMoved", x, y)
            self.mouse("mouseWheel", x, y, deltaX=0, deltaY=-4)
            time.sleep(0.008 + 0.02 * (i % 5 == 0))  # irregular burst: some animations finish, others restart
        trj = self.finish()
        self.assertGreater(trj[-1][3], 0.3 * math.exp(80 * 4 * 0.002) * 0.99)
        self.assert_monotone(trj, 3, +1, "niveau")
        self.assert_monotone(trj, 1, -1, "x")
        self.assert_monotone(trj, 2, -1, "y")

    # ---------- animated framings ----------
    def test_tout_voir_et_pan(self):
        """"See all" (same animation as the recentrings): monotonic toward its target; a pan during the animation
        shifts the target by as much, without jerk or return."""
        b = self.b
        b.js("pos.console = [3000, 2000]; placeObj('console')")
        self.mouse("mouseMoved", 800, 500)
        self.start(1.5)
        b.js("document.getElementById('z-fit').click()")
        trj = self.finish()
        z1, x1, y1 = trj[-1][3], trj[-1][1], trj[-1][2]
        self.assertLess(z1, 1.0)
        self.assert_monotone(trj, 3, -1, "niveau (tout voir)")
        for col, name in ((1, "x"), (2, "y")):
            sign = 1 if trj[-1][col] > trj[0][col] else -1
            self.assert_monotone(trj, col, sign, f"{name} (tout voir)")

        # Same framing, with a drag to the right during the animation: arrival = target + drag
        self.mouse("mouseMoved", 800, 500)
        self.start(1.5)
        b.js("document.getElementById('z-fit').click()")
        self.mouse("mousePressed", 800, 500, button="middle", buttons=4, clickCount=1)
        for i in range(1, 11):
            self.mouse("mouseMoved", 800 + 10 * i, 500, button="middle", buttons=4)
            time.sleep(0.012)
        self.mouse("mouseReleased", 900, 500, button="middle", buttons=0, clickCount=1)
        trj = self.finish()
        self.assertAlmostEqual(trj[-1][3], z1, delta=1e-6)
        self.assertAlmostEqual(trj[-1][1], x1 + 100, delta=0.6)
        self.assertAlmostEqual(trj[-1][2], y1, delta=0.6)
        self.assert_monotone(trj, 3, -1, "niveau (tout voir + pan)")

    def test_cadrer_f(self):
        """F with the pointer on the floor (see all) then on the console (reading): level and position monotonic."""
        b = self.b
        b.js("pos.console = [2500, 1500]; placeObj('console'); pos.pcs = [100, 900]; placeObj('pcs')")  # the pointer below is on the floor
        f = dict(key="f", code="KeyF", windowsVirtualKeyCode=70)
        self.mouse("mouseMoved", 5, self.H / 2, button="none")
        self.start(1.2)
        b.page("Input.dispatchKeyEvent", type="rawKeyDown", **f)
        b.page("Input.dispatchKeyEvent", type="keyUp", **f)
        trj = self.finish()
        self.assertLess(trj[-1][3], 1.0)
        for col in (1, 2, 3):
            self.assert_monotone(trj, col, 1 if trj[-1][col] > trj[0][col] else -1, f"colonne {col} (F + sol)")
        r = b.js("(() => { const r = document.getElementById('o-console').getBoundingClientRect(); return [r.left + 40, r.top + 15]; })()")
        self.mouse("mouseMoved", r[0], r[1], button="none")
        b.js(f"{REC}(0, 0)")
        b.page("Input.dispatchKeyEvent", type="rawKeyDown", **f)
        b.page("Input.dispatchKeyEvent", type="keyUp", **f)
        trj = self.finish()
        self.assertGreater(trj[-1][3], trj[0][3])
        for col in (1, 2, 3):
            self.assert_monotone(trj, col, 1 if trj[-1][col] > trj[0][col] else -1, f"colonne {col} (F + console)")


if __name__ == "__main__":
    unittest.main()
