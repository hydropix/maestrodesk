"""Tool windows (Memory, Tickets, History): position and size kept on close (memo in the layout,
memoPlace / closeWin in web/static/app.js); no echo (wave) on opening nor on focus (removed at the Director's request).
Headless Chromium on the test_reunions test desk.
Screenshot: MAESTRO_SHOTS=<folder>. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_fenetres_memo"""
import base64
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_reunions as tr  # noqa: E402

OPEN = {"mem": "openMemWin()", "hist": "openHistWin()"}  # tool windows of modules: tested with their module


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestFenetresMemo(unittest.TestCase):
    def setUp(self):
        self.w = tr.Web()
        self.prof = tempfile.TemporaryDirectory(prefix="memo-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def load(self, w=1600, h=1000):
        self.b.screen(w, h, False)
        self.b.goto(self.w.base + "/")
        self.b.wait("typeof MaestroLayout === 'object' && !!document.querySelector('[data-meet-new]') && document.getElementById('net-led').className.includes('led-t')", 20)

    def rect(self, i):  # map rectangle, rounded
        return self.b.js(f"(() => {{ const r = rectOf({json.dumps(i)}); return [r.x, r.y, r.w, r.h].map(Math.round); }})()")

    def drag(self, i, dx, dy):
        """Real drag of the title bar (the window is framed first)."""
        b = self.b
        b.js(f"toFront({json.dumps(i)}); fit(rectOf({json.dumps(i)}), 1, true)")
        time.sleep(0.4)
        x, y = b.js(f"(() => {{ const r = document.querySelector(\"[data-obj='{i}'] .win-t\").getBoundingClientRect(); return [r.x + 20, r.y + r.height / 2]; }})()")
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", buttons=1, clickCount=1)
        for k in range(1, 9):
            b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x + dx * k / 8, y=y + dy * k / 8, button="left", buttons=1)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=x + dx, y=y + dy, button="left", buttons=0, clickCount=1)
        time.sleep(0.3)

    def close(self, i):
        self.b.js(f"document.querySelector(\"[data-obj='{i}'] .win-x\").click()")
        self.b.wait(f"!document.querySelector(\"[data-obj='{i}']\")", 5)

    def test_position_gardee_et_echo(self):
        b = self.b
        self.load()
        for i, call in OPEN.items():
            b.js("document.querySelectorAll('.wave').forEach((e) => e.remove())")
            b.js(call)
            b.wait(f"!!document.querySelector(\"[data-obj='{i}']\")", 5)
            time.sleep(0.2)
            self.assertFalse(b.js("document.querySelectorAll('.wave').length > 0 || !!document.querySelector('.win.arrive')"), f"{i} : écho à l'ouverture")
            b.js(call)  # already open: focus without echo
            time.sleep(0.2)
            self.assertFalse(b.js("document.querySelectorAll('.wave').length > 0"), f"{i} : écho au focus")
            self.drag(i, 140, 90)
            b.js(f"wins[{json.dumps(i)}].w = 700; wins[{json.dumps(i)}].h = 600; el = objs.get({json.dumps(i)}); el.style.width = '700px'; el.style.height = '600px'")
            before = self.rect(i)
            self.close(i)
            b.js(call)
            b.wait(f"!!document.querySelector(\"[data-obj='{i}']\")", 5)
            self.assertEqual(self.rect(i), before, f"{i} : position / taille non rétablies")
            if i == "mem":
                time.sleep(0.4)
                if tr.SHOTS:
                    Path(tr.SHOTS, "fenetres-memo.png").write_bytes(base64.b64decode(b.page("Page.captureScreenshot", format="png")["data"]))
            self.close(i)
        # the memory is in the layout sent to the server
        for _ in range(60):
            memo = (self.w.call("/api/layout?c=desktop")[1].get("layout") or {}).get("memo") or {}
            if set(memo) == set(OPEN):
                break
            time.sleep(0.2)
        self.assertEqual(set(memo), set(OPEN))
        # reload: still there
        self.load()
        b.js("openHistWin()")
        b.wait("!!document.querySelector(\"[data-obj='hist']\")", 5)
        self.assertEqual(self.rect("hist")[2:], [700, 600])

    def test_hors_ecran_ramene(self):
        b = self.b
        self.load(1600, 1000)
        b.js("openHistWin()")
        b.wait("!!document.querySelector(\"[data-obj='hist']\")", 5)
        self.close("hist")
        # position kept on a large screen (distant map), then smaller screen: brought back into the visible area
        b.js("memo.hist = { x: 6000, y: 5000, w: 640, h: 760, s: [3000, 2000] }")
        b.screen(900, 700, False)
        time.sleep(0.5)
        b.js("openHistWin()")
        b.wait("!!document.querySelector(\"[data-obj='hist']\")", 5)
        time.sleep(0.8)
        x, y, w, h = self.rect("hist")
        vx, vy, vw, vh = b.js("[-V.x / V.z, -V.y / V.z, vp.clientWidth / V.z, vp.clientHeight / V.z].map(Math.round)")
        self.assertTrue(vx <= x and x <= vx + vw and vy <= y and y <= vy + vh, f"hors zone : {[x, y]} dans {[vx, vy, vw, vh]}")


if __name__ == "__main__":
    unittest.main()
