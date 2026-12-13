"""Dictation: "Graphite" spectrum of the microphone.
Headless Chromium (CDP) on a test desk (test_dictee_trace.Web), synthetic microphone plugged into the real
AnalyserNode (harmonic oscillators, gain set by the test: silence / weak voice / strong voice). Checks the drawing
(dark PC, light PC, phone, reduced field), the theme difference, the height that follows the volume, the cost of a
frame, the absence of JS errors.
Screenshots: MAESTRO_SHOTS=<folder>. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_spectre"""
import base64
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dictee_trace as dt  # noqa: E402
import test_layout as tl  # noqa: E402
from test_saisie_audio import Base, FAKE_MIC  # noqa: E402

SHOTS = os.environ.get("MAESTRO_SHOTS")
SYNTH = """(() => {
  navigator.mediaDevices.getUserMedia = async () => {
    const c = new AudioContext(), d = c.createMediaStreamDestination(), g = c.createGain(); g.gain.value = 0; g.connect(d);
    [[140, 1], [280, .8], [420, .7], [700, .55], [1100, .5], [1700, .4], [2600, .3], [3800, .25], [5200, .15]].forEach(([f, a], i) => {
      const o = c.createOscillator(), og = c.createGain(); o.type = 'sine'; o.frequency.value = f; og.gain.value = a / 5; o.connect(og).connect(g); o.start();
      const l = c.createOscillator(), lg = c.createGain(); l.frequency.value = 4 + i * .7; lg.gain.value = f * .02; l.connect(lg).connect(o.frequency); l.start();
    });
    window.__g = g; return d.stream;
  };
})()"""
# height of the highest non-transparent pixel / brightness of the lightest, in the free area of the canvas
STATS = """(() => { const c = document.querySelector('%s'), x = c.getContext('2d'), w = c.width, h = c.height;
  const d = x.getImageData(0, 0, w, h).data; let top = h, n = 0, faint = 0, lum = 0, dark = 255;
  for (let i = 0; i < d.length; i += 4) { if (d[i + 3] > 6) faint++; if (d[i + 3] > 40) { n++; const y = Math.floor(i / 4 / w); if (y < top) top = y; const l = (d[i] + d[i + 1] + d[i + 2]) / 3; if (l > lum) lum = l; if (l < dark) dark = l; } }
  return {n, faint, top, h, lum, dark, w}; })()"""


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Spectre(Base):
    def setUp(self):
        self.w = dt.Web()
        self.prof = tempfile.TemporaryDirectory(prefix="spectre-cdp-")
        self.b = tl.Cdp(self.prof.name, FAKE_MIC)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def level(self, g):
        self.b.js(f"window.__g.gain.value = {g}")
        time.sleep(1.1)

    def run_case(self, w, h, mobile, theme, sel, tag):
        b = self.b
        self.open(self.w.base, w, h, mobile)
        b.js(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        b.wait("!document.getElementById('mic').hidden")
        b.js(SYNTH)
        self.click("#mic")
        b.wait("document.getElementById('mic').dataset.state === 'rec'", 15)
        out = {}
        for name, g in (("silence", 0), ("faible", 0.012), ("forte", 0.2)):
            self.level(g)
            out[name] = b.js(STATS % sel)
            self.shot(f"spectre-{tag}-{name}.png")
        # cost of a frame (vizDraw alone, 200 drawings)
        ms = b.js("(() => { const v = CX.viz, c = v.getContext('2d'), bd = new Float32Array(26).fill(.6); const t = performance.now();"
                  "for (let i = 0; i < 200; i++) vizDraw(c, bd, .8, false, i * 16); return (performance.now() - t) / 200; })()")
        self.assertLess(ms, 3, f"{ms:.2f} ms par image")
        self.assertEqual(b.js("window.__errs"), [])
        return out

    def check(self, o, light):
        # bottom faded over 25 % (2026-12-11, Director's choice): at silence the very low strokes are almost erased;
        # we only require that they are not absent by a bug (a few pixels, even pale), and that speech is clearly
        # visible
        self.assertGreater(o["silence"]["faint"], 20, "silence : la visu ne doit pas être absente (bug), même très pâle")
        self.assertGreater(o["forte"]["n"], 400, "parole forte : la visu est bien visible")
        self.assertGreater(o["faible"]["n"], 50, "parole faible : la visu est visible")
        self.assertLess(o["faible"]["top"], o["silence"]["top"] - 3 * 2, "la voix faible monte")
        self.assertLess(o["forte"]["top"], o["faible"]["top"] - 3 * 2, "la voix forte monte plus haut")
        if light:
            self.assertLess(o["forte"]["dark"], 90, "thème clair : contour ardoise foncée")
        else:
            self.assertGreater(o["forte"]["lum"], 215, "thème sombre : la voix est la cloche la plus claire")

    def test_pc_sombre(self):
        self.check(self.run_case(1280, 800, False, "dark", "#mic-viz", "pc-sombre"), False)

    def test_pc_clair(self):
        self.check(self.run_case(1280, 800, False, "light", "#mic-viz", "pc-clair"), True)

    def test_telephone(self):
        o = self.run_case(390, 844, True, "dark", "#mic-viz", "telephone")
        self.check(o, False)
        # no accent color: no orange / purple / teal pixel (R >> B)
        self.assertEqual(self.b.js("(() => { const c = document.querySelector('#mic-viz'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let k = 0;"
                                   "for (let i = 0; i < d.length; i += 4) if (d[i + 3] > 40 && d[i] > d[i + 2] + 25) k++; return k; })()"), 0)


if __name__ == "__main__":
    unittest.main()
