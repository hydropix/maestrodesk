"""Placement of windows that open (winPlace / decPlace / spotNear in web/static/app.js):
at the center of the view in a cascade, overlaps kept, but never on an
input field; an automatic opening never takes control: no focus, no view (winEnter); it still goes above everything.
End to end in headless Chromium (CDP, test desk of test_reunions), at several screen sizes.
Screenshots: MAESTRO_SHOTS=<folder>. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_placement"""
import base64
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

SIZES = [(1920, 1080), (1600, 1000), (1366, 768), (1024, 700)]
MD = "# Rapport\n\n" + "\n\n".join(f"Paragraphe {i} : du texte." for i in range(30))

# Visible input areas (screen) outside the window `skip`, and overlap of the window `id` with them
COVER_JS = """((id) => {
  const FS = 'textarea, input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]):not([type=button]):not([type=submit]):not([type=range])';
  const me = document.querySelector(`[data-obj="${id}"]`), m = me.getBoundingClientRect(), hits = [];
  for (const o of document.querySelectorAll('[data-obj]')) {
    if (o === me || o.classList.contains('min')) continue;
    for (const f of o.querySelectorAll(FS)) {
      if (!f.getClientRects().length || f.disabled) continue;
      const z = f.closest('form, .composer'), r = (z && o.contains(z) ? z : f).getBoundingClientRect();
      if (!r.width || !r.height) continue;
      const ox = Math.min(m.right, r.right) - Math.max(m.left, r.left), oy = Math.min(m.bottom, r.bottom) - Math.max(m.top, r.top);
      if (ox > 0 && oy > 0) hits.push([o.dataset.obj, f.className || f.id, Math.round(ox), Math.round(oy)]);
    }
  }
  return hits;
})"""


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestPlacement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = tr.Web()
        (cls.w.home / "uploads").mkdir(mode=0o700, exist_ok=True)
        Path(cls.w.env["MAESTRO_OPEN_LOOPS"]).write_text(json.dumps({"items": [
            {"id": f"q{i}", "project": "proj", "question": f"Question {i} ?", "status": "open", "asked_at": "2026-12-07T10:00:00"} for i in range(3)]}))
        req = urllib.request.Request(cls.w.base + "/api/upload", data=MD.encode(), headers={
            "X-Maestro": "1", "X-Filename": "rapport.md", "Content-Type": "application/octet-stream"})
        with urllib.request.urlopen(req, timeout=10) as r:
            cls.md = {**json.loads(r.read()), "kind": "md"}

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def setUp(self):
        self.prof = tempfile.TemporaryDirectory(prefix="placement-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()

    def load(self, w, h):
        b = self.b
        b.screen(w, h)
        b.page("Emulation.setFocusEmulationEnabled", enabled=True)
        b.goto(self.w.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== '' && !first", 20)  # first: the first /api/state frames the whole map, a view set before it is lost
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)));"
             "for (const id of Object.keys(wins)) closeWin(id);")

    def settle(self):
        self.b.wait("!T", 5)
        time.sleep(0.15)

    def steady(self, wid, timeout=10):
        """Waits until window wid exists, no view animation runs and its rectangle is the same on two reads."""
        rect = f"(() => objs.has({json.dumps(wid)}) && !T ? JSON.stringify(rectOf({json.dumps(wid)})) : '')()"
        end, last = time.time() + timeout, None
        while time.time() < end:
            cur = self.b.js(rect)
            if cur and cur == last:
                return
            last = cur
            time.sleep(0.15)
        self.fail(f"fenêtre {wid} pas stable en {timeout} s")

    def shot(self, name):
        if tr.SHOTS:
            time.sleep(0.5)
            Path(tr.SHOTS, name).write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

    def covers(self, wid):
        return self.b.js(f"{COVER_JS}({json.dumps(wid)})")

    def put_center(self, wid, dy=0):
        """Puts the window at the center of the view (where the cascade will open the next one)."""
        self.b.js(f"""(() => {{ const r = rectOf({json.dumps(wid)}), c = worldAt(...center());
            pos[{json.dumps(wid)}] = [Math.round(c[0] - r.w / 2), Math.round(c[1] - r.h / 2 + {dy})]; placeObj({json.dumps(wid)}); }})()""")

    def test_frappe_jamais_recouverte(self):
        """The Director types in the "Quick question" of a task at the center of the screen; four windows open
        by themselves: none on a field, focus and text kept, the view does not move, typing continues."""
        b, md = self.b, self.md
        for W, H in SIZES:
            with self.subTest(taille=f"{W}x{H}"):
                self.load(W, H)
                b.js("fit(rectOf('console'), 1, true); goView(V.x - (rectOf('console').w + 200) * V.z, V.y, V.z, true)")  # console on the left, out of view
                b.js("openTaskWin('1207-120000-aaaa')"); self.settle()
                self.put_center("t:1207-120000-aaaa", dy=-120)
                b.js("const q = document.querySelector('[data-obj=\"t:1207-120000-aaaa\"] .twin-qin'); q.focus();")
                b.page("Input.insertText", text="bonjour")
                v0 = b.js("[V.x, V.y, V.z]")
                opened = []
                for call, wid in ((f"openWin({json.dumps(md)}, false, true)", f"winId({json.dumps(md)})"),
                                  ("openReportWin('1207-120000-bbbb', false, true)", "'r:1207-120000-bbbb'"),
                                  ("openTaskWin('1207-120000-cccc', false, true)", "'t:1207-120000-cccc'"),
                                  ("openDecWin('l:q0', false, true)", "'ad'")):
                    b.js(call); time.sleep(0.3)
                    i = b.js(wid); opened.append(i)
                    self.assertEqual(b.js("document.activeElement.className"), "twin-qin", (W, H, i))
                    self.assertEqual(b.js("[V.x, V.y, V.z]"), v0, (W, H, i, "vue déplacée pendant la frappe"))
                for i in opened:  # all fields, including those of windows opened afterwards
                    self.assertEqual([h for h in self.covers(i) if h[0] not in opened[opened.index(i) + 1:]], [], (W, H, i))
                b.page("Input.insertText", text=" encore")
                self.assertEqual(b.js("document.querySelector('[data-obj=\"t:1207-120000-aaaa\"] .twin-qin').value"), "bonjour encore")
                self.assertEqual(b.js("window.__errs"), [])
                self.shot(f"placement-frappe-{W}x{H}.png")

    def test_console_pleine_vue(self):
        """The console fills the screen (tight view): the window never goes on the Producer's writing area."""
        b, md = self.b, self.md
        for W, H in SIZES:
            with self.subTest(taille=f"{W}x{H}"):
                self.load(W, H)
                b.js("fit(rectOf('console'), 2, true)")
                b.js("msgEl.focus()")
                b.page("Input.insertText", text="Je suis en train d’écrire au Producer")
                b.js("pos['t:1207-120000-dddd'] = undefined; openTaskWin('1207-120000-dddd', false, true)"); time.sleep(0.3)
                self.assertEqual(self.covers("t:1207-120000-dddd"), [], (W, H))
                self.assertEqual(b.js("document.activeElement === msgEl"), True)
                # Without typing in progress (empty field, no focus): automatic opening = still view anyway
                b.js("msgEl.value = ''; msgEl.blur()")
                v0 = b.js("[V.x, V.y, V.z]")
                b.js(f"openWin({json.dumps(md)}, false, true)"); self.settle()
                wid = b.js(f"winId({json.dumps(md)})")
                self.assertEqual(self.covers(wid), [], (W, H))
                self.assertEqual(b.js("[V.x, V.y, V.z]"), v0, (W, H))
                self.assertEqual(b.js("window.__errs"), [])
                if W == 1366:
                    self.shot(f"placement-console-{W}x{H}.png")

    def test_chevauchement_garde(self):
        """Principle kept: nothing writable at the center -> the window opens at the center of the view, over what
        is there (a document), without being moved to a free spot."""
        b, md = self.b, self.md
        for W, H in SIZES[:2]:
            with self.subTest(taille=f"{W}x{H}"):
                self.load(W, H)
                b.js("fit(rectOf('console'), 1, true); goView(V.x - (rectOf('console').w + 200) * V.z, V.y, V.z, true)")
                b.js("openHistWin()"); self.settle()
                self.put_center("hist")
                b.js(f"openWin({json.dumps(md)}, false, true)")
                wid = b.js(f"winId({json.dumps(md)})")
                self.steady(wid)  # under load a fixed pause ended before the placement (homelab, tests in parallel)
                o = b.js(f"""(() => {{ const a = rectOf({json.dumps(wid)}), h = rectOf('hist'), c = worldAt(...center());
                    return [Math.min(a.x + a.w, h.x + h.w) - Math.max(a.x, h.x) > 0 && Math.min(a.y + a.h, h.y + h.h) - Math.max(a.y, h.y) > 0,
                            Math.abs(a.x + a.w / 2 - c[0]), Math.abs(a.y + a.h / 2 - c[1])]; }})()""")
                self.assertTrue(o[0], "chevauchement attendu")
                self.assertLess(o[1], 260); self.assertLess(o[2], 260)
                self.shot(f"placement-chevauchement-{W}x{H}.png")

    def test_decision_sous_la_console(self):
        """"To decide": the row under the console skips a spot that would cover the input of a meeting placed there."""
        b = self.b
        self.load(1600, 1000)
        mid = self.w.call("/api/meeting/open", {"project": "proj", "subject": "Placement"})[1]["meeting"]["id"]
        b.js(f"openMeetWin({json.dumps(mid)})"); self.settle()
        wid = b.js("Object.keys(wins).find((k) => wins[k].type === 'meeting')")
        # Meeting placed in the "To decide" row (under the console, spot 0): its input lands there
        b.js(f"""(() => {{ const c = rectOf('console'), id = {json.dumps(wid)}, el = objs.get(id);
            el.style.height = '340px'; wins[id].h = 340; pos[id] = [c.x - 120, c.y + c.h + 50]; placeObj(id); }})()""")
        b.js("fit(bounds(), 1, true); document.querySelector('.mt-in').focus({preventScroll: true})")
        b.page("Input.insertText", text="notes")
        for k in range(3):
            b.js(f"openDecWin('l:q{k}', false, true)"); time.sleep(0.4)
        self.assertEqual(self.covers("ad"), [])  # one "To decide" window for the three
        self.assertEqual(b.js("document.activeElement.classList.contains('mt-in')"), True)
        b.js(f"fit(bounds(), 1, true)")
        self.shot("placement-decisions-1600x1000.png")
        self.assertEqual(b.js("window.__errs"), [])

    def test_ouverture_auto_sans_main(self):
        """Director's rule (2026-12-08): a window that opens by itself (cited .md document, report, task,
        meeting, To decide, video, card box) comes to the front (highest z-index, above the PC cards), does not
        move the view, does not take the focus, even without typing in progress; a focus given to it without a Director
        gesture is given back; a click on it, or an opening by the Director, puts it in front."""
        b, md = self.b, self.md
        self.load(1600, 1000)
        mid = self.w.call("/api/meeting/open", {"project": "proj", "subject": "Focus"})[1]["meeting"]["id"]
        vid = {**md, "name": "clip.mp4", "ext": "mp4", "kind": "video", "rel": "clip.mp4", "path": "clip.mp4"}
        b.js("openHistWin()"); self.settle()  # window opened by the Director: front
        self.assertEqual(b.js("order.at(-1)"), "hist")
        b.js("msgEl.focus({preventScroll: true})")
        cases = ((f"openWin({json.dumps(md)}, false, true)", f"winId({json.dumps(md)})"),
                 (f"openWin({json.dumps(vid)}, false, true)", f"winId({json.dumps(vid)})"),
                 ("openReportWin('1207-120000-eeee', false, true)", "'r:1207-120000-eeee'"),
                 ("openTaskWin('1207-120000-ffff', false, true)", "'t:1207-120000-ffff'"),
                 (f"openMeetWin({json.dumps(mid)}, false, true)", f"'mt:' + {json.dumps(mid)}"),
                 ("openDecWin('l:q1', false, true)", "'ad'"),
                 ("boxAdd(boxItem('report', '1207-120000-gggg'), true)", "BOX_ID"))
        for call, wid in cases:
            with self.subTest(ouverture=call):
                v0 = b.js("[V.x, V.y, V.z]")
                b.js(call); time.sleep(0.4)
                i = b.js(wid)
                self.assertTrue(b.js(f"objs.has({json.dumps(i)})"), i)
                # Above everything (PC card, last touched window): highest z-index, without the focus
                self.assertEqual(b.js("order.at(-1)"), i, (i, "pas au premier plan"))
                self.assertEqual(b.js(f"(() => {{ const z = +objs.get({json.dumps(i)}).style.zIndex; return [...objs.values()].filter((o) => o !== objs.get({json.dumps(i)}) && +o.style.zIndex >= z).length; }})()"), 0, (i, "recouverte"))
                self.assertEqual(b.js("[V.x, V.y, V.z]"), v0, (i, "vue déplacée"))
                self.assertEqual(b.js("document.activeElement === msgEl"), True, (i, "focus pris"))
        # Focus given without a gesture (content loaded afterwards...): given back to the Director's field
        t = "'t:1207-120000-ffff'"
        b.js(f"objs.get({t}).querySelector('.twin-qin').focus()"); time.sleep(0.1)
        self.assertEqual(b.js("document.activeElement === msgEl"), True, "focus volé gardé")
        # Director's click in the window: in front, and its field takes the focus
        b.js(f"(() => {{ const el = objs.get({t}); el.dispatchEvent(new PointerEvent('pointerdown', {{bubbles: true}})); toFront({t}); el.querySelector('.twin-qin').focus(); }})()")
        self.assertEqual(b.js("order.at(-1)"), "t:1207-120000-ffff")
        self.assertEqual(b.js("document.activeElement.className"), "twin-qin")
        # Reopening by the Director (click on the task, History...): front
        b.js("openReportWin('1207-120000-eeee')"); time.sleep(0.3)
        self.assertEqual(b.js("order.at(-1)"), "r:1207-120000-eeee")
        self.assertEqual(b.js("window.__errs"), [])
        self.shot("placement-auto-sans-main-1600x1000.png")


if __name__ == "__main__":
    unittest.main()
