"""Desk: suggested answer validated by Tab.
Unit: `split_suggestion` of web/app.py. End to end: test app.py on a free port, fake transcript and
~/.dispatch in a temporary folder (never the real one), headless Chromium driven by CDP
(tools of test_layout.py), PC and phone; /api/send intercepted in the page.
Screenshots: MAESTRO_SHOTS=<folder>.
Run: python3 -m unittest tests.test_suggestion (or discover tests)."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import base64
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server, FAKE_SEND)

ROOT = tl.ROOT
SHOTS = os.environ.get("MAESTRO_SHOTS")


def load_app():
    """web/app.py imported with fake paths (nothing is read or written in the real ~/.dispatch)."""
    TestSplit.tmp = tempfile.TemporaryDirectory(prefix="suggestion-app-")
    fake = {"DISPATCH_HOME": TestSplit.tmp.name, "MAESTRO_TRANSCRIPTS": TestSplit.tmp.name, "DISPATCH_CODE": str(ROOT / "dispatch")}
    saved = {k: os.environ.get(k) for k in fake}
    os.environ.update(fake)
    try:
        spec = importlib.util.spec_from_file_location("maestro_web_app_sugg", ROOT / "web" / "app.py")
        mod = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(ROOT / "web"))
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class TestSplit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.app = load_app()
        except Exception as e:  # noqa: BLE001  (venv dependencies missing)
            raise unittest.SkipTest(f"web/app.py non importable : {e}")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_cas(self):
        s = self.app.split_suggestion
        self.assertEqual(s("On lance ?\n\n<!-- suggestion: ok go -->"), ("On lance ?", "ok go"))
        self.assertEqual(s("Rien à proposer."), ("Rien à proposer.", ""))
        self.assertEqual(s("A\n<!--suggestion:oui-->"), ("A", "oui"))
        self.assertEqual(s("A <!-- Suggestion :  oui,\n  vas-y  -->"), ("A", "oui, vas-y"))
        # two: the last wins, none stays in the text
        self.assertEqual(s("<!-- suggestion: a --> B <!-- suggestion: c -->"), ("B", "c"))
        self.assertEqual(s("<!-- suggestion: seul -->"), ("", "seul"))
        # other HTML comment: left as is
        self.assertEqual(s("x <!-- note -->"), ("x <!-- note -->", ""))

    def test_say(self):
        s = self.app.split_say
        self.assertEqual(s("Fini.\n\n<!-- say: Le module\n  est prêt. -->"), ("Fini.", "Le module est prêt.", []))
        self.assertEqual(s("A <!--SAY:un--> B <!-- say: deux -->"), ("A  B", "deux", []))
        self.assertEqual(s("Rien. <!-- essay: x -->"), ("Rien. <!-- essay: x -->", "", []))
        self.assertEqual(s("Fini. <!-- say? cadre: On garde ? -->"), ("Fini.", "On garde ?", ["cadre"]))
        for text, want in (("<!-- say? cadre: On garde ? -->", True), ("<!--SAY ? cadre: Oui ? -->", True), ("<!-- say cadre: On garde ? -->", False),
                           ("<!-- say? a: Un ? --> <!-- say: deux -->", False), ("<!-- say: un --> <!-- say? a: deux ? -->", True), ("rien", False)):
            self.assertEqual(self.app.say_asks(text), want, text)
        self.assertEqual(s("Fini. <!-- say 1227-101112-ab12, build-demo: Le module est prêt. -->"), ("Fini.", "Le module est prêt.", ["1227-101112-ab12", "build-demo"]))
        self.assertEqual(len(s("<!-- say: " + "x" * 900 + " -->")[1]), 300)


def line(kind, uuid, text, ts):
    if kind == "user":
        return {"type": "user", "uuid": uuid, "timestamp": ts, "message": {"role": "user", "content": text}}
    return {"type": "assistant", "uuid": uuid, "timestamp": ts,
            "message": {"role": "assistant", "model": "claude-test", "stop_reason": "end_turn",
                        "content": [{"type": "text", "text": t} for t in (text if isinstance(text, list) else [text])]}}


EVIL = '<img src=x onerror="window.__xss=1"> & "q"'


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestSuggestionNavigateur(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        self.tr = Path(self.s.env["MAESTRO_TRANSCRIPTS"]) / "sess.jsonl"
        self.n = 0
        self.add("user", "On publie la version 2 ?")
        self.add("maestro", "Tout est prêt : tests verts, notes écrites.\n\nJe lance la publication ?\n\n<!-- suggestion: ok go -->")
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="suggestion-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def add(self, kind, text):
        self.n += 1
        ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 600 + self.n))
        with self.tr.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line(kind, f"u{self.n}", text, ts)) + "\n")

    def load(self, w=1400, h=900, mobile=False):
        b = self.b
        b.screen(w, h, mobile)
        if mobile:
            b.page("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.querySelectorAll('#chat .b-mae').length > 0")
        b.js(td.FAKE_SEND)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")

    def shot(self, name):
        if SHOTS:
            time.sleep(0.4)
            Path(SHOTS, name).write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

    def tab(self):
        """Tab in the input area -> default prevented? (listener set after app.js's)"""
        b = self.b
        b.js("window.__tabPrevented = null; document.getElementById('msg').addEventListener('keydown', (e) => { if (e.key === 'Tab') window.__tabPrevented = e.defaultPrevented; }, { once: true })")
        b.page("Input.dispatchKeyEvent", type="rawKeyDown", key="Tab", code="Tab", windowsVirtualKeyCode=9)
        b.page("Input.dispatchKeyEvent", type="keyUp", key="Tab", code="Tab", windowsVirtualKeyCode=9)
        return b.js("window.__tabPrevented")

    def clear(self):
        self.b.js("(() => { const m = document.getElementById('msg'); m.value = ''; m.dispatchEvent(new Event('input')); })()")

    def focus(self):
        self.b.js("document.getElementById('msg').focus()")

    def ph(self):
        return self.b.js("document.getElementById('msg').placeholder")

    def test_pc(self):
        b = self.b
        self.load()
        # Rendering: the comment appears nowhere (text, HTML, copied selection)
        chat = b.js("document.getElementById('chat').innerHTML")
        self.assertNotIn("suggestion", chat)
        self.assertNotIn("<!--", b.js("document.getElementById('chat').textContent"))
        self.assertNotIn("&lt;!--", chat)
        self.assertTrue(b.js("document.querySelector('#chat .b-mae:last-of-type').textContent.includes('Je lance la publication ?')"))
        b.js("getSelection().selectAllChildren(document.getElementById('chat'))")
        self.assertNotIn("suggestion", b.js("getSelection().toString()"))
        b.js("getSelection().removeAllRanges()")
        # Ghost in the empty area (placeholder), no chip on PC
        b.wait("document.getElementById('msg').placeholder.startsWith('ok go')")
        self.assertTrue(b.js("document.getElementById('msg').classList.contains('ghost')"))
        self.assertTrue(b.js("document.getElementById('sugg').hidden"))
        self.focus()
        self.shot("suggestion-pc.png")
        # Tab: the suggestion in the area, cursor at the end, nothing sent
        self.assertTrue(self.tab())
        self.assertEqual(b.js("document.getElementById('msg').value"), "ok go")
        self.assertEqual(b.js("[document.getElementById('msg').selectionStart, document.getElementById('msg').selectionEnd]"), [5, 5])
        self.assertEqual(b.js("window.__sent"), [])
        self.assertFalse(b.js("document.getElementById('msg').classList.contains('ghost')"))
        # Saisie non vide : Tab garde son comportement normal
        self.assertFalse(self.tab())
        self.assertEqual(b.js("document.getElementById('msg').value"), "ok go")
        # Area emptied then typing: the ghost comes back, then disappears as soon as one types
        self.focus()
        self.clear()
        b.wait("document.getElementById('msg').placeholder.startsWith('ok go')")
        b.page("Input.insertText", text="n")
        b.wait("!document.getElementById('msg').placeholder.startsWith('ok go')")
        self.assertIn("Écrire au Producer", self.ph())
        # Collage : idem
        self.clear()
        b.wait("document.getElementById('msg').placeholder.startsWith('ok go')")
        b.page("Input.insertText", text="texte collé")
        b.wait("!document.getElementById('msg').placeholder.startsWith('ok go')")
        # Dictation in progress (microphone): no ghost
        self.clear()
        b.wait("document.getElementById('msg').placeholder.startsWith('ok go')")
        b.js("dpOpen()")
        b.wait("!document.getElementById('msg').placeholder.startsWith('ok go')")
        b.js("dpClose()")
        b.wait("document.getElementById('msg').placeholder.startsWith('ok go')")
        # Tab then Enter: sent as is; the ghost disappears on send
        self.focus()
        self.assertTrue(self.tab())
        b.page("Input.dispatchKeyEvent", type="rawKeyDown", key="Enter", code="Enter", windowsVirtualKeyCode=13)
        b.page("Input.dispatchKeyEvent", type="keyUp", key="Enter", code="Enter", windowsVirtualKeyCode=13)
        b.wait("window.__sent.length === 1", 5)
        self.assertEqual(b.js("window.__sent"), ["ok go"])
        self.assertEqual(b.js("document.getElementById('msg').value"), "")
        self.assertNotIn("ok go", self.ph())
        # The Director's message arrives, then a Maestro answer without a suggestion: nothing
        self.add("user", "ok go")
        b.wait("!document.querySelector('#chat .b-user.pending')", 10)
        self.add("maestro", "C'est publié.")
        b.wait("document.querySelector('#chat .b-mae:last-of-type').textContent.includes('publié')", 10)
        time.sleep(0.5)
        self.assertNotIn("ok go", self.ph())
        self.assertFalse(self.tab(), "sans suggestion : Tab normal")
        self.assertEqual(b.js("document.getElementById('msg').value"), "")
        # New suggestion with HTML: inserted as is, nothing injected
        self.add("maestro", ["Je supprime l'ancienne branche ?", f"<!-- suggestion: {EVIL} -->"])
        b.wait("document.getElementById('msg').classList.contains('ghost')", 10)
        self.focus()
        self.assertTrue(self.tab())
        self.assertEqual(b.js("document.getElementById('msg').value"), EVIL)
        self.assertNotIn("suggestion", b.js("document.getElementById('chat').innerHTML"))
        self.assertIsNone(b.js("window.__xss || null"))
        self.assertEqual(b.js("window.__errs"), [])

    def test_telephone(self):
        b = self.b
        self.load(390, 844, mobile=True)
        b.wait("!document.getElementById('sugg').hidden")
        self.assertEqual(b.js("document.getElementById('sugg').textContent.trim()"), "↳ ok go")
        self.assertNotIn("ok go", self.ph(), "téléphone : puce, pas de fantôme")
        r = b.js("(() => { const s = document.getElementById('sugg').getBoundingClientRect(), c = document.getElementById('composer').getBoundingClientRect(); return [s.bottom, c.top, s.width, s.right]; })()")
        self.assertLessEqual(r[0], r[1] + 1, "puce au-dessus de la saisie")
        self.assertLessEqual(r[3], 390)
        self.assertEqual(b.js("document.documentElement.scrollWidth <= 390"), True)
        self.shot("suggestion-telephone.png")
        # Touch: sent as is (phone without text field), chip hidden
        b.js("document.getElementById('sugg').click()")
        b.wait("window.__sent.length === 1", 5)
        self.assertEqual(b.js("window.__sent"), ["ok go"])
        self.assertEqual(b.js("document.getElementById('msg').value"), "")
        self.assertTrue(b.js("document.getElementById('sugg').hidden"))
        # The message arrives, Maestro answers with a suggestion in HTML: chip back, displayed as text
        self.add("user", "ok go")
        self.add("maestro", f"Autre chose ?\n<!-- suggestion: {EVIL} -->")
        b.wait(f"document.getElementById('sugg').textContent.includes({json.dumps(EVIL)})", 10)
        self.assertIsNone(b.js("document.querySelector('#sugg img')"))
        # New message without a suggestion: the chip disappears
        self.add("maestro", "Fini.")
        b.wait("document.getElementById('sugg').hidden", 10)
        self.assertIsNone(b.js("window.__xss || null"))
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
