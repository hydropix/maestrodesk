"""Pen drawing shared by all PCs (web/ink.py, /api/ink, app.js).
- Store: stroke-by-stroke merge, erased ones that do not come back, revision, ceiling, resume from the layout, fallback.
- End to end: two headless Chromium (two profiles = two PCs) on the same test server: written on
  one, visible on the other without reloading; eraser propagated; two simultaneous strokes both kept;
  an older layout (other PC, tab left on the old code) erases nothing; resume of the drawing
  kept in the browser.
Run: python3 -m unittest tests.test_stylo_partage
"""
import importlib.util
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_layout import CHROMIUM, VENV_PY, Cdp, WebServer  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("ink_under_test", ROOT / "web" / "ink.py")
ink = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ink)

A = {"i": "a1", "p": [0, 0, 10, 10]}
B = {"i": "b1", "p": [5, 5, 20, 20, 30, 5]}


class TestStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ink-test-")
        t = Path(self.tmp.name)
        self.paths = [t / "web" / "ink.json", t / "files" / "ink.json"]
        self.store = ink.Store(self.paths)

    def tearDown(self):
        self.tmp.cleanup()

    def test_fusion(self):
        self.assertEqual(self.store.get(), {"rev": 0, "at": None, "strokes": []})
        r = self.store.change(add=[A])
        self.assertEqual((r["rev"], r["strokes"]), (1, [A]))
        # Another PC adds its own: both stay; sending A again changes nothing
        r = self.store.change(add=[B, A])
        self.assertEqual((r["rev"], [s["i"] for s in r["strokes"]]), (2, ["a1", "b1"]))
        # Erased: does not come back, even sent again later (older copy)
        r = self.store.change(dels=["a1"])
        self.assertEqual((r["rev"], r["strokes"]), (3, [B]))
        r = self.store.change(add=[A])
        self.assertEqual((r["rev"], r["strokes"]), (3, [B]))
        self.store.merge_legacy([A, B, {"i": "c1", "p": [1, 2]}])
        self.assertEqual([s["i"] for s in self.store.get()["strokes"]], ["b1", "c1"])
        # Read from a new process: same state
        again = ink.Store(self.paths).get()
        self.assertEqual((again["rev"], [s["i"] for s in again["strokes"]]), (4, ["b1", "c1"]))
        self.assertEqual(json.loads(self.paths[0].read_text())["gone"], ["a1"])

    def test_validation_et_plafond(self):
        for bad in ({"i": "x y", "p": [0, 0]}, {"i": "x", "p": [0]}, {"i": "x", "p": ["a", 1]}, {"i": "x", "p": [True, 1]}, "x"):
            with self.assertRaises(ink.InkError) as e:
                self.store.change(add=[bad])
            self.assertEqual(e.exception.code, 400)
        self.assertEqual(self.store.change(add=[{"i": "f", "p": [1.6, 2.2]}])["strokes"], [{"i": "f", "p": [2, 2]}])
        big = {"i": "big", "p": [0, 0] * ink.MAX_POINTS}
        with self.assertRaises(ink.InkError) as e:
            self.store.change(add=[big])
        self.assertEqual(e.exception.code, 413)
        self.assertEqual(self.store.get()["rev"], 1)  # nothing changed

    def test_reprise_de_la_disposition(self):
        s = ink.Store(self.paths, seed=lambda: [A, {"bad": 1}])
        self.assertEqual(s.get()["strokes"], [A])
        self.assertTrue(self.paths[0].exists())
        # The file exists: never read again (an emptied drawing does not come back from the layout)
        s.change(dels=["a1"])
        self.assertEqual(ink.Store(self.paths, seed=lambda: [A]).get()["strokes"], [])

    def test_repli(self):
        self.paths[0].parent.mkdir()
        self.paths[0].parent.chmod(0o500)
        try:
            self.store.change(add=[A])
            self.assertFalse(self.paths[0].exists())
            self.assertTrue(self.paths[1].exists())
        finally:
            self.paths[0].parent.chmod(0o700)
        # web/ writable again: written there, the revision continues
        s = ink.Store(self.paths)
        self.assertEqual(s.change(add=[B])["rev"], 2)
        self.assertEqual(ink.Store(self.paths).get()["rev"], 2)


@unittest.skipUnless(CHROMIUM and VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestDeuxPC(unittest.TestCase):
    def setUp(self):
        self.web = WebServer()
        lay = {"pos": {"console": [600, 100]}, "order": ["console"], "view": {"x": 0, "y": 0, "z": 0.5},
               "wins": {}, "sizes": {}, "nav": True, "screen": {"w": 1400, "h": 900}}
        self.web.call("/api/layout", {"c": "desktop", "layout": lay})
        self.profs, self.pcs = [], []
        for _ in range(2):
            p = tempfile.TemporaryDirectory(prefix="stylo-partage-")
            b = Cdp(p.name)
            b.screen(1400, 900)
            self.profs.append(p)
            self.pcs.append(b)
        self.a, self.b = self.pcs
        for b in self.pcs:
            self.open(b)

    def tearDown(self):
        for b in self.pcs:
            b.close()
        for p in self.profs:
            p.cleanup()
        self.web.close()

    def open(self, b):
        b.goto(self.web.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''")
        b.wait("document.getElementById('net-led').className.includes('led-t')")
        b.wait("inkRev >= 0")

    @staticmethod
    def drag(b, pts, mods=0):
        x, y = pts[0]
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y, modifiers=mods)
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="right", buttons=2, clickCount=1, modifiers=mods)
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            for k in range(1, 9):
                b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0 + (x1 - x0) * k / 8, y=y0 + (y1 - y0) * k / 8,
                       button="right", buttons=2, modifiers=mods)
        x, y = pts[-1]
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="right", buttons=0, clickCount=1, modifiers=mods)

    @staticmethod
    def n_ink(b):
        return b.js("document.querySelectorAll('#ink .ink-main path').length")

    def wait_n(self, b, n, timeout=8):
        b.wait(f"document.querySelectorAll('#ink .ink-main path').length === {n}", timeout)

    def server(self):
        return self.web.call("/api/ink")[1]["strokes"]

    def test_ecrit_ici_visible_la_bas(self):
        a, b = self.a, self.b
        # PC A writes: PC B sees it without reloading (read at the next ink_rev of /api/state, <= 2 s)
        self.drag(a, [(80, 200), (160, 260), (240, 220)])
        self.assertEqual(self.n_ink(a), 1)
        t0 = time.time()
        self.wait_n(b, 1)
        self.assertLess(time.time() - t0, 6)
        self.assertEqual(b.js("ink[0].p"), a.js("ink[0].p"))
        self.assertEqual(len(self.server()), 1)

        # PC B, opened before the stroke, moves its view: its layout goes to the server without erasing the drawing
        b.js("V.x += 40; applyView(); save()")
        time.sleep(2.5)
        self.assertNotIn("ink", self.web.call("/api/layout?c=desktop")[1]["layout"])
        self.assertEqual(len(self.server()), 1)
        # Tab left on the old code (full layout with an empty drawing): nothing erased
        lay = self.web.call("/api/layout?c=desktop")[1]["layout"]
        self.web.call("/api/layout", {"c": "desktop", "layout": {**lay, "ink": []}})
        self.assertEqual(len(self.server()), 1)

        # Two strokes almost at the same time, one on each PC: both stay, everywhere
        self.drag(a, [(60, 500), (200, 520)])
        self.drag(b, [(60, 650), (200, 700)])
        self.wait_n(a, 3)
        self.wait_n(b, 3)
        self.assertEqual(len(self.server()), 3)

        # Eraser on B: erased on A; Ctrl Z on B: it comes back everywhere (under a new identifier)
        gone = b.js("ink[0].i")
        self.drag(b, [(160, 150), (160, 300)], mods=8)
        self.wait_n(b, 2)
        self.wait_n(a, 2)
        self.assertNotIn(gone, [s["i"] for s in self.server()])
        # An old copy of the drawing (layout of a tab left on the old code) does not bring it back
        lay = self.web.call("/api/layout?c=desktop")[1]["layout"]
        self.web.call("/api/layout", {"c": "desktop", "layout": {**lay, "ink": [{"i": gone, "p": [1, 1, 50, 50]}]}})
        self.assertEqual(len(self.server()), 2)
        for t in ("rawKeyDown", "keyUp"):
            b.page("Input.dispatchKeyEvent", type=t, key="z", code="KeyZ", windowsVirtualKeyCode=90, modifiers=2)
        self.wait_n(b, 3)
        self.wait_n(a, 3)

        # Clear all on A: empty everywhere; reload of B: still empty
        a.js("document.getElementById('ink-clear').click()")
        self.wait_n(a, 0)
        self.wait_n(b, 0)
        self.open(b)
        self.assertEqual(self.n_ink(b), 0)
        self.assertEqual(self.server(), [])

    def test_hors_ligne_puis_retour(self):
        a, b = self.a, self.b
        # Send refused (network cut): the stroke stays displayed, goes out on return
        a.page("Network.enable")
        a.page("Network.emulateNetworkConditions", offline=True, latency=0, downloadThroughput=-1, uploadThroughput=-1)
        self.drag(a, [(80, 200), (240, 220)])
        self.assertEqual(self.n_ink(a), 1)
        time.sleep(1)
        self.assertEqual(self.server(), [])
        a.page("Network.emulateNetworkConditions", offline=False, latency=0, downloadThroughput=-1, uploadThroughput=-1)
        self.wait_n(b, 1, timeout=15)
        self.assertEqual(self.n_ink(a), 1)

    def test_reprise_du_navigateur(self):
        # A PC whose browser kept a drawing in its local layout (before sharing): taken over once
        a, b = self.a, self.b
        old = [{"i": "vieux1", "p": [100, 300, 300, 400, 500, 300]}]
        a.js(f"localStorage.removeItem('maestro-ink-migrated'); localStorage.setItem(LS, JSON.stringify({{ink: {json.dumps(old)}}}))")
        self.open(a)
        self.wait_n(a, 1)
        self.wait_n(b, 1)
        self.assertEqual(self.server(), old)
        self.assertEqual(a.js("localStorage.getItem('maestro-ink-migrated')"), "1")
        # Erased elsewhere: the local copy does not bring it back at the next reload
        b.js("document.getElementById('ink-clear').click()")
        self.wait_n(a, 0)
        a.js(f"localStorage.setItem(LS, JSON.stringify({{ink: {json.dumps(old)}}}))")
        self.open(a)
        time.sleep(1.5)
        self.assertEqual((self.n_ink(a), self.server()), (0, []))


if __name__ == "__main__":
    unittest.main()
