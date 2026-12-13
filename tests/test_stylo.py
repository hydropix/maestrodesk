"""Yellow pen on the desk background (web/static/app.js).
End to end in headless Chromium driven by CDP, on a test desk (fake HOME, free
ports: WebServer of test_layout): real mouse events (Input.dispatchMouseEvent).
Run: python3 -m unittest tests.test_stylo
"""
import json
import math
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_layout import CHROMIUM, VENV_PY, Cdp, WebServer  # noqa: E402

CTRL, SHIFT = 2, 8
SHOTS = os.environ.get("STYLO_SHOTS")  # folder where to put screenshots (optional)


@unittest.skipUnless(CHROMIUM and VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestStylo(unittest.TestCase):
    def setUp(self):
        self.web = WebServer()
        self.prof = tempfile.TemporaryDirectory(prefix="stylo-cdp-")
        self.b = Cdp(self.prof.name)
        lay = {"pos": {"console": [600, 100]}, "order": ["console"], "view": {"x": 0, "y": 0, "z": 0.5},
               "wins": {}, "sizes": {}, "nav": True, "screen": {"w": 1400, "h": 900}}
        self.web.call("/api/layout", {"c": "desktop", "layout": lay})
        self.b.screen(1400, 900)
        self.open()

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.web.close()

    def open(self):
        self.b.goto(self.web.base + "/")
        self.b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''")
        self.b.wait("document.getElementById('net-led').className.includes('led-t')")

    def server_ink(self):
        return self.web.call("/api/ink")[1]["strokes"]

    def wait_server(self, pred):
        for _ in range(60):
            v = self.server_ink()
            if pred(v):
                return v
            time.sleep(0.2)
        self.fail(f"serveur : {v!r}")

    def drag(self, pts, button="right", mods=0):
        b, bt = self.b, {"left": 1, "right": 2}[button]
        x, y = pts[0]
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y, modifiers=mods)
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button=button, buttons=bt, clickCount=1, modifiers=mods)
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            for k in range(1, 9):
                b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0 + (x1 - x0) * k / 8, y=y0 + (y1 - y0) * k / 8,
                       button=button, buttons=bt, modifiers=mods)
        x, y = pts[-1]
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button=button, buttons=0, clickCount=1, modifiers=mods)

    def key_ctrl_z(self):
        for t in ("rawKeyDown", "keyUp"):
            self.b.page("Input.dispatchKeyEvent", type=t, key="z", code="KeyZ", windowsVirtualKeyCode=90, modifiers=CTRL)

    def n_ink(self):
        return self.b.js("document.querySelectorAll('#ink .ink-main path').length")

    def test_dessin_gomme_annuler_persistance(self):
        b = self.b
        # The floor (#vp: .floor does not take the pointer) is left of the console
        # (map x < 600 at z 0.5 -> screen x < 300)
        self.assertEqual(b.js("document.elementFromPoint(150, 300).id"), "vp")
        # Right click held: a stroke; a simple right click: nothing
        self.drag([(80, 200), (160, 260), (240, 220)])
        self.assertEqual(self.n_ink(), 1)
        self.drag([(100, 500), (100, 500)])
        self.assertEqual(self.n_ink(), 1)
        # ... which opens the floor menu ("New box here"); Esc closes it
        self.assertFalse(b.js("floorMenu.hidden"))
        for t in ("rawKeyDown", "keyUp"):
            b.page("Input.dispatchKeyEvent", type=t, key="Escape", code="Escape", windowsVirtualKeyCode=27)
        self.assertTrue(b.js("floorMenu.hidden"))
        # Ctrl + left click held: a second stroke (a circle)
        circle = [(150 + 60 * math.cos(a / 10 * 6.283), 600 + 40 * math.sin(a / 10 * 6.283)) for a in range(11)]
        self.drag(circle, "left", CTRL)
        self.assertEqual(self.n_ink(), 2)
        # Under the windows, in the map (follows zoom and movement)
        self.assertEqual(b.js("document.getElementById('ink').parentElement.id"), "world")
        self.assertEqual(b.js("getComputedStyle(document.getElementById('ink')).zIndex"), "0")
        self.assertEqual(b.js("getComputedStyle(document.querySelector('#ink .ink-main path')).stroke"), {"light": "rgb(245, 189, 0)"}.get(b.js("document.documentElement.dataset.theme"), "rgb(255, 210, 58)"))
        # Starting from a window: no stroke (Ctrl + left click = move, right click = usual menu)
        cx, cy = b.js("(() => { const r = document.querySelector('#o-console .con-head').getBoundingClientRect(); return [r.left + 200, r.top + 30]; })()")
        self.drag([(cx, cy), (cx + 40, cy + 40)])
        self.drag([(cx, cy + 5), (cx + 40, cy + 45)], "left", CTRL)
        self.assertEqual(self.n_ink(), 2)
        # Browser menu: prevented on the floor, not on a window
        self.assertFalse(b.js("document.querySelector('.floor').dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: 150, clientY: 300}))"))
        time.sleep(0.5)
        self.assertTrue(b.js("document.querySelector('#o-console .con-head').dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true}))"))
        # Sent to the server (/api/ink, outside the layout), integer points in map coordinates
        srv = self.wait_server(lambda v: v and len(v) == 2)
        self.assertTrue(all(isinstance(c, int) for c in srv[0]["p"]))
        self.assertTrue(160 <= srv[0]["p"][0] <= 162 and 400 <= srv[0]["p"][1] <= 402, srv[0]["p"][:2])  # (80, 200) / 0,5
        b.js("save()")
        time.sleep(2.5)
        self.assertNotIn("ink", self.web.call("/api/layout?c=desktop")[1]["layout"])

        # Reload: the drawing comes back; zoom: it follows
        self.open()
        self.assertEqual(self.n_ink(), 2)
        if SHOTS:
            theme = b.js("document.documentElement.dataset.theme || ''")
            for t in ("dark", "light"):
                b.js(f"document.documentElement.dataset.theme = '{t}'")
                self.shot(f"stylo-{t}.png")
            b.js(f"document.documentElement.dataset.theme = '{theme}'")
        w0 = b.js("document.querySelector('#ink .ink-main path').getBoundingClientRect().width")
        b.js("document.getElementById('z-in').click()")
        time.sleep(1)
        self.assertGreater(b.js("document.querySelector('#ink .ink-main path').getBoundingClientRect().width"), w0 * 1.15)

        # Eraser (Shift + right click): erases only the touched stroke; Ctrl Z restores it
        b.js("document.getElementById('z-out').click()")
        time.sleep(1)
        self.drag([(160, 150), (160, 300)], "right", SHIFT)
        self.assertEqual(self.n_ink(), 1)
        self.wait_server(lambda v: v is not None and len(v) == 1)
        self.key_ctrl_z()
        self.assertEqual(self.n_ink(), 2)
        # Ctrl Z in a field: the field's, not the drawing's
        b.js("document.getElementById('msg').focus()")
        self.key_ctrl_z()
        self.assertEqual(self.n_ink(), 2)
        b.js("document.activeElement.blur()")

        # Clear all (map unfolded), then Ctrl Z
        self.assertFalse(b.js("document.getElementById('ink-clear').hidden"))
        b.js("document.getElementById('ink-clear').click()")
        self.assertEqual(self.n_ink(), 0)
        self.assertTrue(b.js("document.getElementById('ink-clear').hidden"))
        self.wait_server(lambda v: v == [])
        self.key_ctrl_z()
        self.assertEqual(self.n_ink(), 2)
        self.wait_server(lambda v: v and len(v) == 2)

    def click(self, x, y, mods=0, count=1):
        for c in range(1, count + 1):
            self.b.page("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", buttons=1, clickCount=c, modifiers=mods)
            self.b.page("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", buttons=0, clickCount=c, modifiers=mods)

    def test_gomme_maj_clic_gauche(self):
        b = self.b
        self.drag([(60, 300), (280, 300)])            # on the floor
        self.drag([(200, 400), (500, 400)])           # passes under the console (x >= 300)
        self.assertEqual(self.n_ink(), 2)
        # Shift + left click without dragging on a stroke: nothing erased
        self.click(160, 300, SHIFT)
        time.sleep(0.3)
        self.assertEqual(self.n_ink(), 2)
        self.assertEqual(b.js("document.querySelectorAll('#ink .ink-gone').length"), 0)
        # Shift + left click dragged on a window, above the hidden stroke: no eraser (window behavior unchanged)
        self.assertNotEqual(b.js("document.elementFromPoint(420, 400).closest('[data-obj]')"), None)
        self.drag([(420, 350), (420, 450)], "left", SHIFT)
        self.assertEqual(self.n_ink(), 2)
        # Shift + left click dragged on the floor: erases only the cut stroke
        self.drag([(160, 250), (160, 350)], "left", SHIFT)
        self.assertEqual(self.n_ink(), 1)
        self.wait_server(lambda v: v is not None and len(v) == 1)
        # Shift + Ctrl + left click: eraser too (unchanged); Ctrl Z restores
        self.key_ctrl_z()
        self.assertEqual(self.n_ink(), 2)
        self.drag([(160, 250), (160, 350)], "left", SHIFT | CTRL)
        self.assertEqual(self.n_ink(), 1)
        # Shift + double-click on the floor: see all (like a double-click alone), erases nothing
        self.key_ctrl_z()
        b.js("goView(V.x + 200, V.y, V.z * 1.6, true)")
        self.click(100, 700, SHIFT, 2)
        time.sleep(1)
        got = b.js("[V.x, V.y, V.z]")
        b.js("frameAll()")
        time.sleep(1)
        for a, w in zip(got, b.js("[V.x, V.y, V.z]")):
            self.assertAlmostEqual(a, w, delta=1)
        self.assertEqual(self.n_ink(), 2)

    def shot(self, name):
        import base64
        data = self.b.page("Page.captureScreenshot", format="png")["data"]
        with open(os.path.join(SHOTS, name), "wb") as f:
            f.write(base64.b64decode(data))

    def test_telephone_rien(self):
        b = self.b
        ink = [{"i": "a", "p": [100, 100, 300, 200, 400, 120]}]
        b.page("Page.navigate", url="about:blank")  # the desktop desk of setUp no longer rewrites anything
        time.sleep(0.5)
        lay = self.web.call("/api/layout?c=desktop")[1]["layout"]
        lay["ink"] = ink  # layout of a tab left on the old code: the stroke joins /api/ink
        self.web.call("/api/layout", {"c": "desktop", "layout": lay})
        self.assertNotIn("ink", self.web.call("/api/layout?c=desktop")[1]["layout"])
        b.screen(390, 800, mobile=True)
        self.open()
        self.assertEqual(b.js("MaestroLayout.boot.cls"), "phone")
        self.assertEqual(b.js("getComputedStyle(document.getElementById('ink')).display"), "none")
        self.assertEqual(self.n_ink(), 0)
        b.js("document.getElementById('ph-menu-btn').click()")
        b.page("Page.navigate", url="about:blank")
        time.sleep(1)
        phone = self.web.call("/api/layout?c=phone")[1]["layout"] or {}
        self.assertNotIn("ink", phone)
        self.assertEqual(self.server_ink(), ink)


if __name__ == "__main__":
    unittest.main()
