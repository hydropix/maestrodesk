"""Desk: update indicator « Mise à jour (n) » and its window (docs/update-check.md). End to end in headless Chromium
driven by CDP (tools of test_layout.py): test app.py on a free port, engine.json in its fake ~/.dispatch, GitHub
replaced by the fake server of test_update_check (MAESTRO_UPDATE_API). Never opens by itself; hide until the next
version; phone menu entry.
Screenshots: MAESTRO_SHOTS=<folder> records update-*.png.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_update_ui"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr)
import base64
import json
import tempfile
import time
import unittest
from pathlib import Path

import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server, make_task)
from test_update_check import C1, C2, FakeGitHub, compare, sha, write_engine  # noqa: E402

SHOTS = os.environ.get("MAESTRO_SHOTS")
BTN = "document.getElementById('c-upd')"


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestUpdateUi(unittest.TestCase):
    def setUp(self):
        self.gh = FakeGitHub()
        self.gh.answer = (200, compare(3))
        self.s = td.Server()
        self.s.env["MAESTRO_UPDATE_API"] = self.gh.base
        write_engine(self.s.home / "engine.json")
        tr = Path(self.s.env["MAESTRO_TRANSCRIPTS"]) / "sess.jsonl"
        ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 60))
        tr.write_text(json.dumps({"type": "user", "uuid": "u1", "timestamp": ts, "message": {"role": "user", "content": "Bonjour"}}) + "\n",
                      encoding="utf-8")
        td.make_task(self.s.home, 1, "Fait.")
        self.prof = tempfile.TemporaryDirectory(prefix="update-cdp-")
        self.b = None

    def tearDown(self):
        if self.b:
            self.b.close()
        self.prof.cleanup()
        self.s.close()
        self.gh.close()

    def load(self, w=1600, h=1000, mobile=False):
        if not self.b:
            self.s.start()
            self.b = tl.Cdp(self.prof.name)
        b = self.b
        b.screen(w, h, mobile)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''", 20)
        b.wait("document.getElementById('net-led').className.includes('led-t')", 20)
        b.js("window.__errs = window.__errs || []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")

    def shot(self, name):
        if not SHOTS:
            return
        time.sleep(0.5)
        data = self.b.page("Page.captureScreenshot", format="png")["data"]
        Path(SHOTS, name).write_bytes(base64.b64decode(data))

    def test_indicateur_et_fenetre(self):
        self.load()
        b = self.b
        b.wait(f"!{BTN}.hidden", 20)
        self.assertEqual(b.js(f"[{BTN}.textContent.trim(), {BTN}.getAttribute('aria-label')]"), ["3", "Mise à jour · 3 nouveaux commits"])
        time.sleep(2.5)
        self.assertFalse(b.js("!!document.querySelector(\"[data-obj='upd']\")"), "jamais ouverte toute seule")
        b.js(f"{BTN}.click()")
        b.wait("!!document.querySelector(\"[data-obj='upd'] .upd-list\")", 10)
        self.assertEqual(b.js("document.querySelector('.updwin .upd-ver').textContent"), "v0.1.0-3-g1111111")
        self.assertEqual(b.js("document.querySelector('.updwin .upd-state').textContent"), "3 nouveaux commits")
        self.assertEqual(b.js("[...document.querySelectorAll('.updwin .upd-c code')].map((e) => e.textContent)"),
                         [sha(102)[:7], sha(101)[:7], sha(100)[:7]])
        self.assertEqual(b.js("document.querySelector('.updwin .upd-c span').textContent"), "Change 2")
        self.assertEqual(b.js("document.querySelector('.updwin .upd-link').href"),
                         f"https://github.com/owner/maestrodesk/compare/{C1}...main")
        self.assertEqual(b.js("document.querySelector('.updwin .upd-link').textContent"), "Les changements sur GitHub ↗")
        self.assertEqual(b.js("document.querySelector('.updwin pre').textContent"), "maestro update")
        self.assertTrue(b.js("!!document.querySelector('.updwin .cb-copy')"))
        self.shot("update-fenetre.png")
        # "Check now": forced refresh is rate-limited on the server (just checked): still one request to GitHub
        b.js("document.querySelector('.updwin [data-upd-check]').click()")
        time.sleep(1)
        self.assertEqual(len(self.gh.hits), 1)
        # hide until the next version: window closed, indicator gone, sha kept by this browser
        b.js("document.querySelector('.updwin [data-upd-hide]').click()")
        b.wait("!document.querySelector(\"[data-obj='upd']\")", 5)
        b.wait(f"{BTN}.hidden", 5)
        self.assertEqual(b.js("localStorage.getItem('maestro.updHide')"), sha(102))
        self.load()
        time.sleep(2.5)
        self.assertTrue(b.js(f"{BTN}.hidden"), "masqué après rechargement")
        # a newer commit upstream (here: another installed commit, then GitHub lists a new newest one): back again
        self.gh.answer = (200, compare(4))
        write_engine(self.s.home / "engine.json", commit=C2)
        self.load()
        b.wait(f"!{BTN}.hidden", 20)
        self.assertEqual(b.js(f"[{BTN}.textContent.trim(), {BTN}.getAttribute('aria-label')]"), ["4", "Mise à jour · 4 nouveaux commits"])
        self.assertEqual(b.js("window.__errs"), [])
        self.assertEqual(b.js("window.__pollErrs"), [])

    def test_a_jour_rien_ne_s_affiche(self):
        self.gh.answer = (200, compare(0))
        self.load()
        b = self.b
        b.wait("document.querySelector('#chat') && window.__pollErrs !== undefined", 10)
        time.sleep(3)
        self.assertTrue(b.js(f"{BTN}.hidden"))
        self.assertEqual(len(self.gh.hits), 1)
        self.assertEqual(b.js("window.__errs"), [])

    def test_erreur_github_rien_ne_s_affiche(self):
        self.gh.answer = (404, {"message": "Not Found"})
        self.load()
        b = self.b
        time.sleep(3)
        self.assertTrue(b.js(f"{BTN}.hidden"))
        self.assertEqual(b.js("window.__errs"), [])

    def test_fenetre_restauree_au_rechargement(self):
        self.load()
        b = self.b
        b.wait(f"!{BTN}.hidden", 20)
        b.js(f"{BTN}.click()")
        b.wait("!!document.querySelector(\"[data-obj='upd'] .upd-list\")", 10)
        for _ in range(30):  # the layout reaches the server a moment after the window opens
            if "upd" in (td.Server.layout_of(self.s) or {}).get("wins", {}):  # None = nothing saved yet
                break
            time.sleep(0.3)
        self.load()
        b.wait("!!document.querySelector(\"[data-obj='upd'] .upd-list\")", 20)
        self.assertEqual(b.js("document.querySelectorAll('.updwin').length"), 1)
        b.js("document.querySelector(\"[data-obj='upd'] .win-x\").click()")
        b.wait("!document.querySelector(\"[data-obj='upd']\")", 5)
        self.assertFalse(b.js(f"{BTN}.hidden"), "toujours disponible : le bouton reste")
        self.assertEqual(b.js("window.__errs"), [])

    def test_telephone(self):
        self.load(390, 844, mobile=True)
        b = self.b
        b.wait("!!window.__pollErrs", 10)
        time.sleep(2)
        b.js("document.getElementById('ph-menu-btn').click()")
        b.wait("!!document.querySelector(\"#ph-menu [data-ph='upd']\")", 10)
        self.assertIn("3", b.js("document.querySelector(\"#ph-menu [data-ph='upd'] .ph-n\").textContent"))
        self.assertIn("3 nouveaux commits", b.js("document.querySelector(\"#ph-menu [data-ph='upd']\").textContent"))
        b.js("document.querySelector(\"#ph-menu [data-ph='upd']\").click()")
        b.wait("!document.getElementById('ph-sheet').hidden && !!document.querySelector('#ph-body .updwin .upd-list')", 10)
        self.assertEqual(b.js("document.documentElement.scrollWidth <= 390"), True)
        self.shot("update-telephone.png")
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
