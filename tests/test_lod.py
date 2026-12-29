"""Level of detail of the desk windows by zoom (web/static/lod.js, docs/desk-scale.md).
- Static (always run): thresholds with a gap (enter below < leave above, tile below frame), lod.js served by the
  desk and loaded before app.js (layout.js), CSS rules present.
- lodLevel run in headless Chromium (no Node on the host), skipped without Chromium: levels, hysteresis around
  each threshold, invalid scale.
Run: python3 -m unittest tests.test_lod
"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "web" / "static"
LOD_JS = STATIC / "lod.js"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_layout import CHROMIUM  # noqa: E402  (common source, rapide mode)
from desk_src import desk_js  # noqa: E402

# Walk of the scale: each value starts from the level reached by the previous one
WALK = [(1, 0), (0.4, 0), (0.34, 0), (0.33, 0), (0.32, 1), (0.36, 1), (0.369, 1), (0.37, 0), (0.3, 1), (0.2, 1),
        (0.19, 1), (0.189, 2), (0.21, 2), (0.219, 2), (0.22, 1), (0.15, 2), (0.36, 1), (2, 0)]
# JS expressions evaluated after lod.js -> expected value
CASES = {"lodLevel(0.5)": 0, "lodLevel(0.3)": 1, "lodLevel(0.1)": 2, "lodLevel(0.2, 2)": 2, "lodLevel(0.2, 1)": 1,
         "lodLevel(0.2, 0)": 1, "lodLevel(0.35, 0)": 0, "lodLevel(0.35, 1)": 1, "lodLevel(NaN, 1)": 1, "lodLevel(0, 0)": 0,
         "lodLevel(undefined)": 0}


class TestLodStatique(unittest.TestCase):
    def test_seuils_avec_ecart(self):
        src = LOD_JS.read_text(encoding="utf-8")
        m = re.search(r"const LOD = \{ frame: \[([\d.]+), ([\d.]+)\], tile: \[([\d.]+), ([\d.]+)\] \}", src)
        self.assertIsNotNone(m, "LOD = { frame: [a, b], tile: [c, d] } introuvable")
        fa, fb, ta, tb = map(float, m.groups())
        self.assertLess(fa, fb)
        self.assertLess(ta, tb)
        self.assertLess(tb, fa, "la tuile doit rester sous le cadre")
        self.assertTrue(0.15 <= ta and fb <= 0.5, "seuils hors de la plage du zoom (ZMIN 0.15)")

    def test_charge_et_servi(self):
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertIn('<script src="/lod.js"></script>', html)
        self.assertLess(html.index("/lod.js"), html.index("/layout.js"), "lod.js avant layout.js (qui charge app.js)")
        self.assertRegex((ROOT / "web" / "app.py").read_text(encoding="utf-8"), r'"/lod\.js": \("lod\.js"')
        css = (STATIC / "app.css").read_text(encoding="utf-8")
        self.assertIn("#world.lod-2 .floor{opacity:0;visibility:hidden;", css)
        # Windows keep their real content at every zoom (Director 2026-12-18): no face, no tile, nothing hidden
        self.assertNotIn("lod-face", css)
        self.assertNotRegex(css, r"\.lod-[12][^{]*\.win")
        app = desk_js()
        self.assertIn("lodLevel(V.z, lod)", app)


@unittest.skipUnless(CHROMIUM, "Chromium absent")
class TestLodNiveaux(unittest.TestCase):
    def test_niveaux(self):
        walk = json.dumps([z for z, _ in WALK])
        exprs = json.dumps(list(CASES))
        with tempfile.TemporaryDirectory() as tmp:
            html = Path(tmp) / "t.html"
            html.write_text(f"""<!doctype html><meta charset="utf-8"><script>{LOD_JS.read_text()}</script>
<script>const out = {{}}; for (const e of {exprs}) {{ try {{ out[e] = eval(e) ?? null; }} catch (x) {{ out[e] = 'ERREUR ' + x; }} }}
let l = 0; out.walk = {walk}.map((z) => (l = lodLevel(z, l)));
document.write('<pre id="r">' + JSON.stringify(out).replace(/</g, '\\\\u003c') + '</pre>');</script>""")
            r = subprocess.run([CHROMIUM, "--headless", "--no-sandbox", "--disable-gpu", f"--user-data-dir={tmp}/p",
                                "--dump-dom", html.as_uri()], capture_output=True, text=True, timeout=60)
        dom = r.stdout  # the last <pre id="r">: the first is in the script text
        got = json.loads(dom[dom.rindex('<pre id="r">') + 12:dom.rindex("</pre>")].replace("&amp;", "&"))
        for expr, want in CASES.items():
            with self.subTest(expr=expr):
                self.assertEqual(got[expr], want)
        self.assertEqual(got["walk"], [lv for _, lv in WALK])


if __name__ == "__main__":
    unittest.main()
