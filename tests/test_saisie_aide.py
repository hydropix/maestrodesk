"""Help text of the input areas (Producer, meeting) on a single line, "..." if too long.
Headless Chromium by CDP on a test desk (Web of test_reunions: fake HOME, free port); the number of
lines is counted on a screenshot: area with and without help text, differing pixel rows grouped.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_saisie_aide"""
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

LONG = "Oui, lance la tâche de refonte de l’import sur le PC du studio et préviens-moi quand le plan est prêt à relire"


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestSaisieAide(unittest.TestCase):
    def setUp(self):
        self.w = tr.Web()
        self.prof = tempfile.TemporaryDirectory(prefix="saisie-cdp-")
        self.b = tl.Cdp(self.prof.name)
        self.mid = self.w.call("/api/meeting/open", {"project": "proj", "subject": "Refonte de l’import"})[1]["meeting"]["id"]
        tr.wait_for(lambda: self.w.turn_done(self.mid), 30)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def load(self, w, h, mobile=False):
        self.b.screen(w, h, mobile)
        self.b.goto(self.w.base + "/")
        self.b.wait("typeof MaestroLayout === 'object' && !!document.querySelector('[data-meet-new]') && document.getElementById('net-led').className.includes('led-t')", 20)

    def lines(self, sel):
        """Help text lines displayed in the area `sel`, right edge of the ink and useful limit
        (screen px, map zoom included)."""
        b = self.b
        b.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}), o = e.closest('[data-obj]'); if (!isPhone() && o && o.id !== 'o-console') fit(rectOf(o.dataset.obj), 1, true); else e.scrollIntoView({{block: 'center'}}); }})()")
        time.sleep(0.8)
        r = b.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}), r = e.getBoundingClientRect(), s = getComputedStyle(e); const k = r.width / e.offsetWidth; return [r.x, r.y, r.width, r.height, parseFloat(s.paddingLeft) * k, parseFloat(s.paddingRight) * k]; }})()")
        clip = {"x": r[0], "y": r[1], "width": r[2], "height": r[3], "scale": 2}
        shot = lambda: b.page("Page.captureScreenshot", format="png", clip=clip)["data"]
        on = shot()
        b.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}); e.dataset.saved = e.placeholder; e.placeholder = ''; }})()")
        time.sleep(0.1)
        off = shot()
        b.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}); e.placeholder = e.dataset.saved; }})()")
        n, x0, x1 = b.js(f"""(async () => {{
          const load = (d) => new Promise((ok) => {{ const i = new Image(); i.onload = () => ok(i); i.src = 'data:image/png;base64,' + d; }});
          const [a, z] = await Promise.all([load('{on}'), load('{off}')]);
          const px = (im) => {{ const c = document.createElement('canvas'); c.width = im.width; c.height = im.height;
            const g = c.getContext('2d'); g.drawImage(im, 0, 0); return g.getImageData(0, 0, im.width, im.height).data; }};
          const A = px(a), Z = px(z), W = a.width, H = a.height;
          let n = 0, last = -99, x0 = W, x1 = -1;  // encre à moins de 8 px (4 px CSS) : même ligne (accents)
          for (let y = 0; y < H; y++) {{
            let ink = false;
            for (let x = 0; x < W; x++) {{ const k = (y * W + x) * 4;
              if (Math.abs(A[k] - Z[k]) + Math.abs(A[k + 1] - Z[k + 1]) + Math.abs(A[k + 2] - Z[k + 2]) > 30) {{ ink = true; x0 = Math.min(x0, x); x1 = Math.max(x1, x); }} }}
            if (ink) {{ if (y - last > 8) n++; last = y; }}
          }}
          return [n, x0 / 2, (x1 + 1) / 2];
        }})()""")
        return n, x1, r[2] - r[5]

    def shot(self, name, sel):
        if not tr.SHOTS:
            return
        r = self.b.js(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).closest('form').getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }})()")
        clip = {"x": max(0, r[0] - 8), "y": max(0, r[1] - 8), "width": r[2] + 16, "height": r[3] + 16, "scale": 2}
        Path(tr.SHOTS, name).write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png", clip=clip)["data"]))

    def check(self, sel, ph=None, what=""):
        b = self.b
        if ph is not None:
            b.js(f"setPh(document.querySelector({json.dumps(sel)}), {json.dumps(ph)})")
        for _ in range(3):  # window that just arrived (animation, view): redo
            n, right, limit = self.lines(sel)
            if n:
                break
        ph = b.js(f"document.querySelector({json.dumps(sel)}).placeholder")
        full = b.js(f"document.querySelector({json.dumps(sel)}).dataset.ph")
        self.assertTrue(ph == full or (ph.endswith("…") and full.startswith(ph[:-1].rstrip())), (what, ph, full))
        self.assertEqual(n, 1, (what, sel, b.js(f"document.querySelector({json.dumps(sel)}).placeholder")))
        self.assertLessEqual(right, limit + 0.5, (what, right, limit))  # truncated in the area, not overflowing

    def test_pc(self):
        b = self.b
        self.load(1400, 900)
        self.assertEqual(b.js("document.getElementById('msg').placeholder"), "Écrire au Producer…")
        tip = b.js("document.getElementById('msg').title")
        for k in ("Entrée", "Maj+Entrée", "Ctrl+V", "Tab"):
            self.assertIn(k, tip)
        self.check("#msg", what="Producer, 1060 px")
        self.shot("aide-producer.png", "#msg")
        # Ghost of a long suggested answer: one line, truncated
        # suggestion frozen (otherwise the periodic reading puts the normal help back during the measurement)
        b.js("window.__rs = renderSugg; renderSugg = () => {}; document.getElementById('msg').classList.add('ghost')")
        self.check("#msg", f"{LONG}   ⇥ Tab", "suggestion longue")
        self.assertTrue(b.js("document.getElementById('msg').placeholder.endsWith('…')"))
        b.js("document.getElementById('msg').classList.remove('ghost'); renderSugg = window.__rs; renderSugg()")
        b.wait("document.getElementById('msg').placeholder === 'Écrire au Producer…'")
        # Meeting: usual then minimal width (300 px), normal then long help
        b.js(f"openMeetWin({json.dumps(self.mid)})")
        b.wait("document.querySelector('.mwin .mt-in').placeholder === 'Écrire à la réunion · proj…'", 15)
        self.check(".mwin .mt-in", what="réunion 680 px")
        b.js("document.querySelector('.mwin').style.width = '300px'")
        self.assertEqual(b.js("document.querySelector('.mwin').offsetWidth"), 300)
        self.check(".mwin .mt-in", what="réunion 300 px")
        self.shot("aide-reunion-300.png", ".mwin .mt-in")
        self.check(".mwin .mt-in", "Écrire à la réunion · un-projet-au-nom-vraiment-très-long-pour-voir…", "réunion 300 px, projet long")
        self.assertTrue(b.js("document.querySelector('.mwin .mt-in').placeholder.endsWith('…')"))
        # Widened window: the full text comes back
        b.js("document.querySelector('.mwin').style.width = '1200px'")
        b.wait("document.querySelector('.mwin .mt-in').placeholder === document.querySelector('.mwin .mt-in').dataset.ph")

    def test_telephone(self):
        b = self.b
        for w in (390, 320):
            self.load(w, 800, True)
            # audio-only input: the Producer's text area is hidden
            self.assertEqual(b.js("document.getElementById('msg').offsetWidth"), 0)
            b.js(f"openMeetWin({json.dumps(self.mid)}); phOpen('mt:{self.mid}')")
            b.wait("!!document.querySelector('#ph-body .mwin .mt-in') && document.querySelector('#ph-body .mt-in').dataset.ph.endsWith('proj…')", 15)
            self.check("#ph-body .mt-in", what=f"réunion téléphone {w}")
            self.shot(f"aide-reunion-telephone-{w}.png", "#ph-body .mt-in")
            b.page("Page.navigate", url="about:blank")
            time.sleep(0.3)


if __name__ == "__main__":
    unittest.main()
