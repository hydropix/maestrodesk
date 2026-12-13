"""Color of the resource gauges (web/static/seuils.js): level '' (green), 'warn' (orange), 'alert' (red).
No Node on the host: the script is run in headless Chromium (temporary profile), skipped without Chromium.
Run: python3 -m unittest discover tests
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEUILS = ROOT / "web" / "static" / "seuils.js"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_layout import CHROMIUM  # noqa: E402  (source commune, mode rapide)

# JS expressions evaluated after seuils.js -> expected value
CASES = {
    "SEUILS.cpu.warn": 75, "SEUILS.cpu.alert": 90, "SEUILS.disk.warn": 85, "SEUILS.disk.alert": 95,
    "niveau(74.9, SEUILS.cpu)": "", "niveau(75, SEUILS.cpu)": "warn", "niveau(89, SEUILS.cpu)": "warn",
    "niveau(90, SEUILS.cpu)": "alert", "niveau(100, SEUILS.ram)": "alert", "niveau(80, SEUILS.vram)": "warn",
    "niveau(null, SEUILS.cpu)": "", "niveau(undefined, SEUILS.cpu)": "", "niveau(NaN, SEUILS.cpu)": "",
    "niveau(82, SEUILS.gpuTemp)": "", "niveau(83, SEUILS.gpuTemp)": "warn", "niveau(88, SEUILS.gpuTemp)": "alert",
    "pire('', 'warn')": "warn", "pire('alert', 'warn')": "alert", "pire('', '')": "", "pire()": "",
    # disk: 1 TB; % used or free GB
    "niveauDisque(84, 160 * 2 ** 30)": "", "niveauDisque(85, 150 * 2 ** 30)": "warn",
    "niveauDisque(95, 50 * 2 ** 30)": "alert", "niveauDisque(50, 20 * 2 ** 30)": "warn",
    "niveauDisque(50, 5 * 2 ** 30)": "alert", "niveauDisque(50, null)": "",
    # CPU smoothing: average of the last 3 readings [at, cpu, ...]; an isolated spike stays green
    "moyenneRecente([], 1)": None,
    "niveau(moyenneRecente([[0, 10], [1, 20], [2, 100]], 1), SEUILS.cpu)": "",
    "niveau(moyenneRecente([[0, 60], [1, 80], [2, 90]], 1), SEUILS.cpu)": "warn",
    "niveau(moyenneRecente([[0, 0], [1, 92], [2, 95], [3, 99]], 1), SEUILS.cpu)": "alert",
    "moyenneRecente([[0, 30], [1, 60]], 1)": 45,
}


@unittest.skipUnless(CHROMIUM, "Chromium absent")
class TestSeuils(unittest.TestCase):
    def test_niveaux(self):
        with tempfile.TemporaryDirectory() as tmp:
            exprs = json.dumps(list(CASES))
            html = Path(tmp) / "t.html"
            html.write_text(f"""<!doctype html><meta charset="utf-8"><script>{SEUILS.read_text()}</script>
<script>const out = {{}}; for (const e of {exprs}) {{ try {{ out[e] = eval(e) ?? null; }} catch (x) {{ out[e] = 'ERREUR ' + x; }} }}
document.write('<pre id="r">' + JSON.stringify(out).replace(/</g, '\\\\u003c') + '</pre>');</script>""")
            r = subprocess.run([CHROMIUM, "--headless", "--no-sandbox", "--disable-gpu", f"--user-data-dir={tmp}/p",
                                "--dump-dom", html.as_uri()], capture_output=True, text=True, timeout=60)
        dom = r.stdout  # the last <pre id="r">: the first is in the script text
        got = json.loads(dom[dom.rindex('<pre id="r">') + 12:dom.rindex("</pre>")].replace("&amp;", "&"))
        for expr, want in CASES.items():
            with self.subTest(expr=expr):
                self.assertEqual(got[expr], want)


if __name__ == "__main__":
    unittest.main()
