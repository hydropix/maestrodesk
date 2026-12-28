"""Visuals of a decision in the "To decide" description (docs/registry-desk.md#visuals-of-a-decision): files cited by
the linked task and by the task ids quoted in the question, one compact row, click = viewer; HTML boards previewed in a
sandbox (GET /api/file?...&view=1, web/files.py HTML_VIEW_CSP).
1) server on a test port (dispatch venv, no browser): /api/file view=1 headers; 2) static wiring (app.js, app.css,
i18n); 3) headless Chromium (CDP, tools of test_layout.py): strip in the window and on the phone, viewer.
Screenshots: MAESTRO_SHOTS=<folder> records visuels-*.png.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_decision_visuels"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr)
import base64
import json
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server, loop, make_task, FAKE_SEND)
from test_chantiers import PNG  # noqa: E402  (1 x 1 picture)

HERE = Path(__file__).resolve().parent
SHOTS = os.environ.get("MAESTRO_SHOTS")
BOARD = "<!doctype html><title>Planche</title><style>body{background:#fd0}</style><h1>Planche A / B</h1><script>parent.__pwn = 1</script>"


def setup_home(s):
    """Fake PC folder (local machine pc1) with 2 + 1 pictures, an HTML board and a text file; two tasks citing them."""
    out = Path(s.tmp.name) / "pc"
    out.mkdir()
    for n in ("a.png", "b.png", "c.png"):
        (out / n).write_bytes(PNG)
    (out / "planche.html").write_text(BOARD, encoding="utf-8")
    (out / "notes.txt").write_text("notes", encoding="utf-8")
    s.home.mkdir(parents=True, exist_ok=True)
    (s.home / "config.json").write_text(json.dumps({
        "machines": {"pc1": {"host": "local", "shell": "posix", "claude": "true", "transport": "local", "place": "Labo"}},
        "projects": {"site-web": {"machine": "pc1", "path": str(s.home), "notes": "", "permission_mode": "auto"}}}), encoding="utf-8")
    t1 = td.make_task(s.home, 1, "Fait.\n\n" + "\n".join(f"FICHIER: {out / n}" for n in ("notes.txt", "planche.html", "a.png", "b.png")))
    t2 = td.make_task(s.home, 2, f"Autre rendu.\n\nFICHIER: {out / 'c.png'}")
    for t in (t1, t2):
        (s.home / "tasks" / t / "prompt.txt").write_text("# Tâche\n", encoding="utf-8")  # read by /api/task/<id>
    return t1, t2


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not tl.VENV_PY.exists():
            raise unittest.SkipTest("venv de dispatch absent")
        cls.srv = s = td.Server()
        cls.t1, _ = setup_home(s)
        s.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def get(self, path, headers=None):
        req = urllib.request.Request(self.srv.base + path, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def test_html_downloaded_by_default(self):
        code, h, body = self.get(f"/api/file?task={self.t1}&n=1")
        self.assertEqual(code, 200)
        self.assertEqual(h["Content-Type"], "application/octet-stream")
        self.assertTrue(h["Content-Disposition"].startswith("attachment"))

    def test_html_view_sandboxed(self):
        code, h, body = self.get(f"/api/file?task={self.t1}&n=1&view=1")
        self.assertEqual((code, body.decode()), (200, BOARD))
        self.assertEqual(h["Content-Type"], "text/html; charset=utf-8")
        self.assertTrue(h["Content-Disposition"].startswith("inline"))
        csp = h["Content-Security-Policy"]
        self.assertTrue(csp.startswith("sandbox;"), csp)  # opaque origin: no script, no cookie of the desk
        self.assertNotIn("allow-", csp)
        self.assertNotIn("script-src", csp)
        self.assertIn("frame-ancestors 'self'", csp)
        self.assertEqual(h["X-Content-Type-Options"], "nosniff")

    def test_view_ignored_for_other_types(self):
        code, h, body = self.get(f"/api/file?task={self.t1}&n=0&view=1")  # notes.txt: as usual
        self.assertEqual((code, h["Content-Type"]), (200, "text/plain; charset=utf-8"))
        self.assertFalse(h["Content-Security-Policy"].startswith("sandbox"))
        code, h, body = self.get(f"/api/file?task={self.t1}&n=2&view=1")
        self.assertEqual((code, h["Content-Type"], body), (200, "image/png", PNG))

    def test_view_other_site_refused(self):
        self.assertEqual(self.get(f"/api/file?task={self.t1}&n=1&view=1", {"Sec-Fetch-Site": "cross-site"})[0], 403)

    def test_task_files_listed(self):  # what the desk reads for a task outside the survey
        code, _, body = self.get(f"/api/task/{self.t1}")
        self.assertEqual(code, 200)
        self.assertEqual([f["name"] for f in json.loads(body)["files"]], ["notes.txt", "planche.html", "a.png", "b.png"])


class WiringTest(unittest.TestCase):
    """Without a browser: strip wired into the description of a card and of a chantier block, bounds, texts."""
    APP = (HERE.parent / "web" / "static" / "app.js").read_text(encoding="utf-8")
    CSS = (HERE.parent / "web" / "static" / "app.css").read_text(encoding="utf-8")

    def test_wired(self):
        app = self.APP
        self.assertEqual(app.count("dvHtml(...s.dv)"), 2)  # secHtml (several questions) + adBlockHtml (chantier); card alone: decision-view.js
        self.assertIn("dv: [l.task_id || ''", app)
        self.assertIn("secs[0].dv = [t.id, '']", app)
        self.assertIn("DV_MAX = 8", app)
        self.assertIn("sandbox=\"\" loading=\"lazy\"", app)
        self.assertIn("url + '&view=1'", app)  # viewer: sandboxed board

    def test_compact_css(self):
        self.assertIn(".atts.dv-strip{flex:0 1 auto;flex-wrap:nowrap", self.CSS)
        self.assertIn(".dv-strip .att-img img{height:52px", self.CSS)

    def test_texts(self):
        for lang in ("fr", "en"):
            cat = json.loads((HERE.parent / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
            for k in ("ui.dv_visuels", "ui.dv_tout_voir", "ui.dv_ouvrir_planche"):
                self.assertIn(k, cat, (lang, k))
            self.assertIn("{0}", cat["ui.dv_ouvrir_planche"])


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestVisuels(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        self.t1, self.t2 = setup_home(self.s)
        self.s.set_loops([td.loop("rendu", f"Quel rendu garder ? (voir aussi la tâche {self.t2})", task_id=self.t1, project="site-web",
                                  options=[{"label": "A"}, {"label": "B"}], recommended=0)])
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="visuels-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def load(self, w=1600, h=1000, mobile=False):
        b = self.b
        b.screen(w, h, mobile)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''", 20)
        b.wait("document.getElementById('net-led').className.includes('led-t')", 20)
        b.js(td.FAKE_SEND)
        b.js("window.__errs = window.__errs || []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")

    def shot(self, name):
        if SHOTS:
            time.sleep(0.6)
            Path(SHOTS, name).write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

    def test_fenetre(self):
        b = self.b
        self.load()
        b.wait("!!document.querySelector(\"[data-obj='ad'] .ad-pane .dv .atts\")", 25)
        tiles = b.js("[...document.querySelectorAll('.ad-pane .dv-strip > *')].map((e) => (e.matches('[data-att-name]') ? e : e.querySelector('[data-att-name]')).dataset.attName)")
        self.assertEqual(tiles, ["a.png", "b.png", "c.png", "planche.html", "notes.txt"])  # pictures first, task cited in the text too
        # inside the description, under the question, above the options; one row, compact
        self.assertTrue(b.js("(() => { const q = document.querySelector('.ad-pane .q-text'), d = document.querySelector('.ad-pane .dv'),"
                             " o = document.querySelector('.ad-pane .bv-opts'); return !!(q.compareDocumentPosition(d) & 4) && !!(d.compareDocumentPosition(o) & 4); })()"))
        self.assertLessEqual(b.js("document.querySelector('.ad-pane .dv').getBoundingClientRect().height"), 72)
        fr = b.js("(() => { const f = document.querySelector('.ad-pane .dv-frame'); return [f.getAttribute('sandbox'), f.getAttribute('src').includes('&view=1')]; })()")
        self.assertEqual(fr, ["", True])
        b.wait("document.querySelector('.ad-pane .att-img img').complete && document.querySelector('.ad-pane .att-img img').naturalWidth > 0", 10)
        self.shot("visuels-fenetre.png")
        # picture → full-screen viewer with ‹ › over the 3 pictures
        b.js("document.querySelectorAll('.ad-pane .att-img')[1].click()")
        b.wait("!document.getElementById('lb').hidden")
        self.assertEqual(b.js("document.getElementById('lb-count').textContent"), "2 / 3")
        b.js("lbClose()")
        # board → viewer, sandboxed frame; its script never reaches the desk
        b.js("document.querySelector('.ad-pane .dv-cover').click()")
        b.wait("!!document.querySelector('#lb .lb-html')")
        self.assertEqual(b.js("document.querySelector('#lb .lb-html').getAttribute('sandbox')"), "")
        time.sleep(1)
        self.shot("visuels-planche.png")
        self.assertFalse(b.js("!!window.__pwn"))
        b.js("lbClose()")
        self.assertEqual(b.js("window.__errs"), [])

    def test_telephone(self):
        b = self.b
        self.load(390, 844, mobile=True)
        b.wait("document.getElementById('ph-q').hidden === false", 20)
        b.js("document.getElementById('ph-q').click()")
        b.wait("!document.getElementById('ph-sheet').hidden")
        b.wait("document.querySelectorAll('#ph-body .dv-strip > *').length === 5", 10)
        self.assertLessEqual(b.js("document.querySelector('#ph-body .dv').getBoundingClientRect().height"), 72)
        self.assertEqual(b.js("document.documentElement.scrollWidth <= 390"), True)
        self.shot("visuels-telephone.png")
        b.js("document.querySelector('#ph-body .att-img').click()")
        b.wait("!document.getElementById('lb').hidden")
        self.assertEqual(b.js("document.getElementById('lb-count').textContent"), "1 / 3")
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
