"""F alone frames what is under the pointer (frameAt / frameObj / frameAll in web/static/app.js):
on a card -> centered, text at the console's size at 100 % (or whole card with a margin); on the floor or
pointer outside -> see everything (folded and out-of-view cards included); nothing in a field nor with Ctrl / Alt.
Double-click: same framing on the bar / handle, selection of a word without
framing, button without framing; on the floor -> see everything.
End to end in headless Chromium (CDP, test desk of test_reunions), real keyboard / mouse events.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_cadrer"""
import json
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_reunions as tr  # noqa: E402

MD = "# Rapport\n\n" + "\n\n".join(f"Paragraphe {i} : du texte." for i in range(60))
# On-screen rectangle of an object (or of an element inside it)
RECT = "((s) => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })"


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestCadrer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = tr.Web()
        (cls.w.home / "uploads").mkdir(mode=0o700, exist_ok=True)
        Path(cls.w.env["MAESTRO_OPEN_LOOPS"]).write_text(json.dumps({"items": [
            {"id": f"q{i}", "project": "proj", "question": f"Question {i} ?", "status": "open", "asked_at": "2026-12-07T10:00:00"} for i in range(2)]}))
        req = urllib.request.Request(cls.w.base + "/api/upload", data=MD.encode(), headers={
            "X-Maestro": "1", "X-Filename": "rapport.md", "Content-Type": "application/octet-stream"})
        with urllib.request.urlopen(req, timeout=10) as r:
            cls.md = {**json.loads(r.read()), "kind": "md"}

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def setUp(self):
        # Each test starts from the same layout (none): otherwise the view kept by the previous test decides where
        # the cards below open (placement on opening), and the result depends on the test order.
        Path(self.w.env["MAESTRO_LAYOUT_FILE"]).unlink(missing_ok=True)
        self.prof = tempfile.TemporaryDirectory(prefix="cadrer-cdp-")
        self.b = b = tl.Cdp(self.prof.name)
        self.W, self.H = 1600, 1000
        b.screen(self.W, self.H)
        b.page("Emulation.setFocusEmulationEnabled", enabled=True)
        b.goto(self.w.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''", 60)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)));"
             "for (const id of Object.keys(wins)) closeWin(id);")
        # A tall Markdown window, the "To decide" window, History folded far out of view
        b.js(f"openWin({json.dumps(self.md)})")
        self.mid = b.js(f"winId({json.dumps(self.md)})")
        b.js("openDecWin('l:q0'); openHistWin()")
        b.wait("objs.has('ad') && objs.has('hist')")
        b.js("pos.hist = [6000, 4000]; placeObj('hist'); winMin('hist', true)")
        b.js("fit(rectOf('console'), 0.5, true)")
        self.settle()

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()

    def settle(self):
        # Real end of the view animation (T = null), without a fixed delay: loaded machine -> sparse frames, dt capped
        # at 50 ms per frame, a large framing can take more than 10 s (measured under 16 processes at 100 %).
        self.b.wait("!T", 60)
        time.sleep(0.15)

    def key(self, kind, text=None):
        p = dict(type=kind, key="f", code="KeyF", windowsVirtualKeyCode=70)
        if text:
            p["text"] = text
        self.b.page("Input.dispatchKeyEvent", **p)

    def click(self, x, y):
        for t in ("mousePressed", "mouseReleased"):
            self.b.page("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", buttons=1 if t == "mousePressed" else 0, clickCount=1)

    def floor(self):
        """A point of the floor on screen (neither object nor HUD): the server layout is shared between the tests"""
        return self.b.js("""(() => { for (let x = 5; x < innerWidth; x += 40) for (let y = 120; y < innerHeight - 120; y += 40) {
            const t = document.elementFromPoint(x, y); if (t && vp.contains(t) && !t.closest('[data-obj],.hud,.toast')) return [x, y]; } })()""")

    def dblclick(self, x, y):
        for n in (1, 2):
            for t in ("mousePressed", "mouseReleased"):
                self.b.page("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", buttons=1 if t == "mousePressed" else 0, clickCount=n)

    def center_of(self, sel):
        l, t, r, bt = self.b.js(f"{RECT}({json.dumps(sel)})")
        return (l + r) / 2, (t + bt) / 2

    def center_on(self, oid, z):
        """Object at the center of the screen at level z. A level alone (goView(V.x, V.y, z)) zooms around the origin of the
        map: how far the object slides depends on where it opened, sometimes out of the screen."""
        self.b.js(f"(() => {{ const r = rectOf({json.dumps(oid)}); goView(vp.clientWidth / 2 - (r.x + r.w / 2) * {z}, vp.clientHeight / 2 - (r.y + r.h / 2) * {z}, {z}, true); }})()")

    def on_screen(self, oid, margin=0):
        l, t, r, bt = self.b.js(f"{RECT}('[data-obj=\"{oid}\"]')")
        return l >= margin - 1 and t >= margin - 1 and r <= self.W - margin + 1 and bt <= self.H - margin + 1

    def move(self, x, y):
        self.b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y, button="none")

    def press_f(self, modifiers=0):
        self.b.page("Input.dispatchKeyEvent", type="rawKeyDown", key="f", code="KeyF", windowsVirtualKeyCode=70, modifiers=modifiers)
        self.b.page("Input.dispatchKeyEvent", type="keyUp", key="f", code="KeyF", windowsVirtualKeyCode=70, modifiers=modifiers)

    def all_on_screen(self):
        for oid in ("console", self.mid, "ad", "hist"):
            self.assertTrue(self.on_screen(oid), oid)
        self.assertTrue(self.b.js("wins.hist.min"))

    def test_f_seul(self):
        b = self.b
        # Card (To decide) under the pointer (on its "x"): F alone -> centered, reading zoom (capped to fit), nothing is closed
        b.js("goView(V.x, V.y, 0.3, true)")
        cx, cy = self.center_of('[data-obj="ad"] .win-x, [data-obj="ad"] [aria-label=Fermer]')
        self.assertTrue(0 < cx < self.W and 0 < cy < self.H)
        self.move(cx, cy)
        self.press_f()
        self.settle()
        self.assertTrue(b.js("objs.has('ad') && !wins['ad'].min"))
        # The two-pane "To decide" window (1060 x 700, mockup) does not fit at reading size on 1600 x 1000: F gives the
        # reading zoom capped by "whole card with a margin" (fit), the documented fallback; the former 560 px ticket fitted
        want = b.js("Math.min(READ_PX / textPx(objs.get('ad')), (vp.clientWidth - 80) / rectOf('ad').w, (vp.clientHeight - 150) / rectOf('ad').h)")
        self.assertAlmostEqual(b.js("V.z"), want, delta=0.02)
        x, y = self.center_of('[data-obj="ad"]')
        self.assertAlmostEqual(x, self.W / 2, delta=3)
        self.assertTrue(self.on_screen("ad", 30))
        # Key held (repeats): no new framing
        b.js("goView(V.x + 50, V.y, V.z, true)")
        v = b.js("[V.x, V.y, V.z]")
        b.page("Input.dispatchKeyEvent", type="rawKeyDown", key="f", code="KeyF", windowsVirtualKeyCode=70, autoRepeat=True)
        time.sleep(0.4)
        self.assertEqual(b.js("[V.x, V.y, V.z]"), v)
        b.page("Input.dispatchKeyEvent", type="keyUp", key="f", code="KeyF", windowsVirtualKeyCode=70)

        # Large card (Markdown 900 px tall): fits whole with a margin; same view as frameObj; focus not taken
        b.js(f"toFront({json.dumps(self.mid)}); fit(bounds(), 1, true)")
        mx, my = self.center_of(f'[data-obj="{self.mid}"]')
        self.assertEqual(b.js(f"document.elementFromPoint({mx}, {my}).closest('[data-obj]').dataset.obj"), self.mid)
        self.move(mx, my)
        self.press_f()
        self.settle()
        self.assertTrue(self.on_screen(self.mid, 30))
        self.assertGreater(b.js(f"rectOf({json.dumps(self.mid)}).h * V.z"), self.H * 0.75)  # no smaller than necessary
        self.assertFalse(b.js("isField(document.activeElement)"))

        # Pointer in the void: see everything -> console, folded card and distant card in the frame
        self.move(*self.floor())
        self.press_f()
        self.settle()
        self.all_on_screen()

        # Pointer outside the window: see everything too
        b.js(f"frameObj({json.dumps(self.mid)})"); self.settle()
        b.js("document.dispatchEvent(new MouseEvent('mouseout', { relatedTarget: null }))")
        self.assertIsNone(b.js("ptrAt"))
        self.press_f()
        self.settle()
        self.all_on_screen()
        self.assertEqual(b.js("window.__errs"), [])

    def test_pas_pendant_la_saisie(self):
        b = self.b
        mx, my = self.center_of('[data-obj="ad"]')
        self.move(mx, my)
        v0 = b.js("[V.x, V.y, V.z]")
        # Ctrl / Alt + F: nothing
        for mod in (1, 2):
            self.press_f(mod)
        time.sleep(0.4)
        self.assertEqual(b.js("[V.x, V.y, V.z]"), v0)
        # Input field focused: the letter is typed, the view does not move
        b.js("msgEl.focus()")
        self.key("keyDown", "f")
        self.key("keyUp")
        time.sleep(0.4)
        self.assertEqual(b.js("msgEl.value"), "f")
        self.assertEqual(b.js("[V.x, V.y, V.z]"), v0)
        b.js("msgEl.value = ''; msgEl.blur()")
        # contenteditable zone focused: nothing either
        b.js("const d = document.createElement('div'); d.id = 'ce'; d.contentEditable = 'true'; document.body.appendChild(d); d.focus()")
        self.key("keyDown", "f")
        self.key("keyUp")
        time.sleep(0.4)
        self.assertEqual(b.js("[V.x, V.y, V.z]"), v0)
        b.js("document.getElementById('ce').remove()")
        self.assertEqual(b.js("window.__errs"), [])

    def test_double_clic(self):
        b = self.b
        mid = json.dumps(self.mid)
        sel = f'[data-obj={json.dumps(self.mid)}]'
        # Expected target: the same view as F (frameObj), computed then undone
        self.center_on(self.mid, 0.4)  # zoomed out: the bar is drawn and hit
        b.js(f"toFront({mid})")
        v0 = b.js("[V.x, V.y, V.z]")
        b.js(f"frameObj({mid})"); self.settle()
        want = b.js("[V.x, V.y, V.z]")
        b.js(f"goView({v0[0]}, {v0[1]}, {v0[2]}, true)")

        # 1. Double-click on the bar (empty zone between the title and the buttons) -> F framing
        l, t, r, bt = b.js(f"{RECT}({json.dumps(sel + ' .win-bar')})")
        nl = b.js(f"{RECT}({json.dumps(sel + ' .win-t')})")[2]
        x, y = (nl + (b.js(f"{RECT}({json.dumps(sel + ' .win-bar a')})")[0])) / 2, (t + bt) / 2
        self.assertEqual(b.js(f"document.elementFromPoint({x}, {y}).className"), "win-bar")
        self.dblclick(x, y)
        self.settle()
        got = b.js("[V.x, V.y, V.z]")
        for a, w in zip(got, want):
            self.assertAlmostEqual(a, w, delta=1)

        # 2. Double-click on a word of the text -> word selected, view unchanged
        self.center_on(self.mid, b.js("V.z * 0.7"))
        v1 = b.js("[V.x, V.y, V.z]")
        wx, wy = b.js(f"""(() => {{ const p = [...document.querySelectorAll({json.dumps(sel + ' .win-md p')})].find((p) => {{
            const r = p.getBoundingClientRect(); return r.top > 150 && r.bottom < innerHeight - 150; }});
            const rg = document.createRange(); rg.setStart(p.firstChild, 0); rg.setEnd(p.firstChild, 5);
            const q = rg.getBoundingClientRect(); return [(q.left + q.right) / 2, (q.top + q.bottom) / 2]; }})()""")
        under = ""
        for _ in range(25):  # something passing over the text (toast...): waited for, then named
            under = b.js(f"""(() => {{ const e = document.elementFromPoint({wx}, {wy}); return e?.closest({json.dumps(sel + ' .win-md p')}) ? ''
              : e ? e.outerHTML.slice(0, 300) : 'nothing'; }})()""")
            if not under:
                break
            time.sleep(0.2)
        self.assertEqual(under, "", "another element is over the word")
        self.dblclick(wx, wy)
        time.sleep(0.5)
        self.assertEqual(b.js("getSelection().toString().trim()"), "Paragraphe")
        self.assertEqual(b.js("[V.x, V.y, V.z]"), v1)

        # 2 bis. Margin of the selectable content (right of the text) -> framing
        md = b.js(f"{RECT}({json.dumps(sel + ' .win-md')})")
        self.dblclick(md[2] - 12, wy)
        self.settle()
        self.assertNotEqual(b.js("[V.x, V.y, V.z]"), v1)
        self.assertEqual(b.js("getSelection().toString()"), "")

        # 3. Double-click on a button (fold) -> two normal clicks, no framing
        b.js(f"frameObj({mid})"); self.settle()
        b.js("goView(V.x + 40, V.y + 60, V.z * 0.9, true)")  # bar on screen, view != framing
        v2 = b.js("[V.x, V.y, V.z]")
        bx, by = self.center_of(sel + " .win-bar .win-min")
        self.assertTrue(b.js(f"!!document.elementFromPoint({bx}, {by}).closest('button')"))
        self.dblclick(bx, by)
        time.sleep(0.5)
        self.assertEqual(b.js("[V.x, V.y, V.z]"), v2)
        self.assertTrue(b.js(f"objs.has({mid}) && !wins[{mid}].min"))  # folded then unfolded

        # 4. Console handle and decision -> same framing as F
        b.js("fit(bounds(), 1, true)")
        b.js("frameObj('console')"); self.settle(); want = b.js("[V.x, V.y, V.z]")
        b.js("fit(bounds(), 1, true)")
        self.dblclick(*self.center_of('[data-obj="console"] .grip'))
        self.settle()
        for a, w in zip(b.js("[V.x, V.y, V.z]"), want):
            self.assertAlmostEqual(a, w, delta=1)

        # 5. Double-click on the floor -> see everything, like F in the void
        b.js(f"frameObj({json.dumps(self.mid)})"); self.settle()
        self.dblclick(*self.floor())
        self.settle()
        self.all_on_screen()
        got = b.js("[V.x, V.y, V.z]")
        b.js("goView(V.x + 300, V.y, V.z * 2, true); frameAll()"); self.settle()
        for a, w in zip(got, b.js("[V.x, V.y, V.z]")):
            self.assertAlmostEqual(a, w, delta=1)
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
