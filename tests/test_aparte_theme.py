"""Aside window (.aswin) in light and dark theme.
Report of 2026-12-08: the note stayed light yellow in dark mode, with the dark theme's buttons, mic and code blocks
laid over it (unreadable code); then the dark amber version was rejected ("everything is yellow, text
included"). Everything goes through --note-*: yellow in light, light grey with black text in dark, no yellow text.
Headless Chromium (CDP) on a test desk (Web from test_reunions). Screenshots: MAESTRO_SHOTS=<folder>.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_aparte_theme"""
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

ANSWER = "Réponse avec du `code` et un [lien](https://exemple.org).\n\n```\nprint('bloc')\n```"
LUM = """((c) => { const m = c.match(/[\\d.]+/g).map(Number); const f = (v) => (v /= 255) <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4;
  return .2126 * f(m[0]) + .7152 * f(m[1]) + .0722 * f(m[2]); })"""


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestAparteTheme(unittest.TestCase):
    def setUp(self):
        self.w = tr.Web()
        self.prof = tempfile.TemporaryDirectory(prefix="aparte-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def test_note_suit_le_theme(self):
        b = self.b
        b.screen(1600, 1000, False)
        b.goto(self.w.base + "/")
        b.wait("typeof MaestroLayout === 'object' && document.getElementById('net-led').className.includes('led-t')", 20)
        seen = {}
        for th in ("light", "dark"):
            b.js(f"document.documentElement.setAttribute('data-theme', '{th}')")
            b.js("document.querySelectorAll('.aswin').forEach((e) => closeWin(e.dataset.obj))")
            b.js("openAside({quote: 'Un passage cité', source: {label: 'conversation'}})")
            b.js(f"""(() => {{ const a = document.querySelector('.aswin');
              a.querySelector('.as-log').innerHTML = '<div class="as-q">Question ?</div><div class="as-a b-mae">' + md({json.dumps(ANSWER)}) + '</div>';
              a.querySelector('.cb-copy').style.opacity = 1; toFront(a.dataset.obj); fit(rectOf(a.dataset.obj), 1, true); }})()""")
            time.sleep(0.4)
            r = b.js(f"""(() => {{ const L = {LUM}, a = document.querySelector('.aswin'), cs = (s) => getComputedStyle(a.querySelector(s));
              const note = getComputedStyle(a).getPropertyValue('--note').trim(), probe = document.createElement('i');
              probe.style.color = note; a.appendChild(probe); const nc = getComputedStyle(probe).color; probe.remove(); const rgb = (c) => c.match(/[\d.]+/g).slice(0, 3).map(Number);
              return {{ note: L(nc), noteRgb: rgb(nc), txtRgb: rgb(getComputedStyle(a).color), txt: L(getComputedStyle(a).color), pre: L(cs('.as-a pre').color), preBg: cs('.as-a pre').backgroundColor,
                send: cs('.as-send').backgroundImage, sendTxt: L(cs('.as-send').color), cp: cs('.cb-copy').backgroundImage, mic: cs('.dict-mic, .mic').backgroundImage,
                o: getComputedStyle(a).getPropertyValue('--o').trim() }}; }})()""")
            seen[th] = r
            if tr.SHOTS:
                Path(tr.SHOTS, f"aparte-{th}.png").write_bytes(base64.b64decode(b.page("Page.captureScreenshot", format="png")["data"]))
        lt, dk = seen["light"], seen["dark"]
        # Light: yellow note, dark text; dark: neutral light grey note (no yellow), black text
        self.assertGreater(lt["note"], 0.6, lt)
        r, g, bl = dk["noteRgb"]
        self.assertLess(max(r, g, bl) - min(r, g, bl), 16, dk)  # grey: nearly equal channels
        self.assertTrue(0.3 < dk["note"] < 0.7, dk)
        for v in (lt, dk):
            self.assertLess(v["txt"], 0.05, v)
            self.assertLess(v["sendTxt"], 0.05, v)
            self.assertNotEqual(v["preBg"], "rgb(18, 19, 21)", v)  # plus the dark theme's code block
            self.assertLess(v["pre"], 0.05, v)
        tr_, tg, tb = dk["txtRgb"]
        self.assertLess(max(tr_, tg, tb) - min(tr_, tg, tb), 16, dk)  # text without a yellow tint
        # Note controls (Send to Producer, mic): those of the note, not those of the theme
        self.assertNotEqual(lt["send"], dk["send"])
        self.assertTrue(all("rgb(62, 65, 71)" not in r["send"] and "rgb(62, 65, 71)" not in r["mic"] and "rgb(47, 49, 54)" not in r["cp"] for r in (lt, dk)), seen)

if __name__ == "__main__":
    unittest.main()
