"""Quota dial (web/static/pc-gauges.js, .dial of app.css): pale margin between the used share and the pace marker, nothing
once the marker is reached, passed or unknown. No Node on the host: headless Chromium (temporary profile), skipped without.
Run: python3 -m unittest tests.test_quota_dial
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "web" / "static"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_layout import CHROMIUM  # noqa: E402  (same source for all, quick mode)

# name -> (used %, elapsed % or None = no reset time) of the 5 h, then of the week; end of the margin expected on each ring
CASES = {
    "before": ((12, 70), (20, 75), 70, 75),
    "at": ((55, 55), (48, 48), 55, 48),
    "past": ((62, 45), (66, 50), 62, 66),
    "no marker": ((30, None), (40, None), 30, 40),
    "red before": ((88, 97), (30, 66), 97, 66),
    "one of each": ((62, 45), (20, 75), 62, 75),
}

SCRIPT = """
const esc = String, tm = String, clamp = (v, a, b) => Math.min(b, Math.max(a, v)), i18n = { locale: 'en-GB', t: (k) => k };
"""
RUN = """
const W = ([u, p], len) => ({ used: u / 100, resets: p == null ? null : Date.now() / 1000 + len * (1 - p / 100) });
const out = {}, box = document.getElementById('box');
for (const theme of ['dark', 'light']) for (const size of ['', 'sm']) for (const [name, [five, week]] of Object.entries(CASES)) {
  document.documentElement.setAttribute('data-theme', theme);
  box.innerHTML = dialHtml(quotaParts({ at: Date.now() / 1000, five_hour: W(five, WIN.five_hour), seven_day: W(week, WIN.seven_day) }, ''), false, '', size);
  const d = box.firstElementChild, v = (n) => d.style.getPropertyValue(n).trim(), pale = {};
  for (const c of ['--o', '--v', '--r']) {
    const s = box.appendChild(document.createElement('i'));
    s.style.backgroundImage = `linear-gradient(color-mix(in srgb,var(${c}) var(--margin),var(--track)),red)`;
    pale[c] = getComputedStyle(s).backgroundImage.slice('linear-gradient('.length).replace(/, rgb\\(255, 0, 0\\)\\)$/, '');
  }
  out[[theme, size, name]] = { v: ['--p5', '--m5', '--p7', '--m7'].map(v), c5: v('--c5'), pale, marks: d.querySelectorAll('.pace').length,
    ring5: getComputedStyle(d).backgroundImage, ring7: getComputedStyle(d.querySelector('.dial-wk')).backgroundImage };
}
document.getElementById('r').textContent = JSON.stringify(out);
"""


def page(tmp):
    """Page that draws every case and writes what it reads into #r."""
    f = Path(tmp) / "dial.html"
    f.write_text(f"""<!doctype html><meta charset="utf-8"><style>{(STATIC / "app.css").read_text(encoding="utf-8")}</style>
<div id="box"></div><pre id="r"></pre><script>{SCRIPT}{(STATIC / "pc-gauges.js").read_text(encoding="utf-8")}
const CASES = {json.dumps(CASES)};{RUN}</script>""", encoding="utf-8")
    return f


@unittest.skipUnless(CHROMIUM, "Chromium absent")
class TestQuotaDial(unittest.TestCase):
    def test_margin(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([CHROMIUM, "--headless", "--no-sandbox", "--disable-gpu", f"--user-data-dir={tmp}/p",
                                "--dump-dom", page(tmp).as_uri()], capture_output=True, text=True, timeout=60)
        dom = r.stdout
        a = dom.index('<pre id="r">') + 12
        self.check(json.loads(dom[a:dom.index("</pre>", a)].replace("&amp;", "&")))

    def check(self, got):
        self.assertEqual(len(got), 4 * len(CASES))
        for key, g in got.items():
            name = key.split(",")[-1]
            (u5, e5), (u7, e7), m5, m7 = CASES[name]
            with self.subTest(case=key):
                self.assertEqual(g["v"], [f"{u5}%", f"{m5}%", f"{u7}%", f"{m7}%"])
                self.assertEqual(g["marks"], sum(e is not None for e in (e5, e7)))
                self.assertEqual(g["c5"], "var(--r)" if u5 >= 85 else "var(--o)")
                for ring, color, used, end in (("ring5", "--o", u5, m5), ("ring7", "--v", u7, m7)):
                    pale = g["pale"][color]
                    self.assertIn(f"{pale} {used}%, {pale} {end}%", g[ring])  # used = end: nothing drawn
                    self.assertNotIn(g["pale"]["--r"], g[ring])


if __name__ == "__main__":
    unittest.main()
