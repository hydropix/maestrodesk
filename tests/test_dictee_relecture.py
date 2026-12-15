"""Dictation review pop-up (#dict-pop): text editable in place, Send (button, Enter; Shift+Enter = new line), Esc
guarded when the text was edited, adjustable size kept (grip, Enlarge), phone (Enter = new line, only the button sends).
Headless Chromium by CDP, real clicks and keys, fake microphone, fake dictation service and send to Maestro captured
(test_dictee_trace.Web: temporary folders, never the real ~/.dispatch).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_dictee_relecture"""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dictee_trace as dt  # noqa: E402
import test_layout as tl  # noqa: E402
from test_saisie_audio import Base, FAKE_MIC  # noqa: E402

SAID = "Claude Code, et beta sur le homelab"  # text of the fake service, corrections applied
OPEN = "!document.getElementById('dict-pop').hidden && !document.getElementById('dp-ok').disabled"
CLOSED = "document.getElementById('dict-pop').hidden"


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Relecture(Base):
    def setUp(self):
        self.w = dt.Web()
        self.prof = tempfile.TemporaryDirectory(prefix="dictee-relecture-cdp-")
        self.b = tl.Cdp(self.prof.name, FAKE_MIC)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def wait_sent(self, n):
        for _ in range(100):
            if len(self.w.sent_texts()) >= n:
                return self.w.sent_texts()
            time.sleep(0.1)
        self.fail(f"sent: {self.w.sent_texts()}")

    def key(self, k, code, vk, mods=0, text=None):
        p = dict(key=k, code=code, windowsVirtualKeyCode=vk, modifiers=mods)
        self.b.page("Input.dispatchKeyEvent", type="keyDown" if text else "rawKeyDown", **p, **({"text": text} if text else {}))
        self.b.page("Input.dispatchKeyEvent", type="keyUp", **p)

    def enter(self, shift=False):
        self.key("Enter", "Enter", 13, 8 if shift else 0, "\r")

    def esc(self):
        self.key("Escape", "Escape", 27)

    def dictate(self):
        b = self.b
        self.click("#mic")
        b.wait("document.getElementById('mic').dataset.state === 'rec'", 15)
        time.sleep(0.6)
        self.click("#mic")
        b.wait(OPEN, 15)

    def rect(self):
        return self.b.js("(() => { const e = document.getElementById('dp-box'); return [e.offsetWidth, e.offsetHeight]; })()")  # without the .97 scale of the opening

    def test_ordinateur(self):
        b = self.b
        self.open(self.w.base, 1400, 900, False)
        b.wait("!document.getElementById('mic').hidden")
        b.js("localStorage.removeItem('maestro-dict-pop-size')")
        # Text already typed in the input box: grey above, joined on send
        b.js("(() => { const m = document.getElementById('msg'); m.value = 'Note :'; m.dispatchEvent(new Event('input')); })()")
        self.dictate()
        self.assertEqual(b.js("document.getElementById('dp-in').value"), SAID)
        self.assertEqual(b.js("document.activeElement.id"), "dp-in", "focus in the text, ready to edit")
        self.assertEqual(b.js("document.getElementById('dp-typed').textContent"), "Note :")
        self.assertEqual(b.js("document.getElementById('dp-ok').textContent"), "Envoyer")
        self.assertEqual(b.js("document.getElementById('dp-edit').textContent"), "Dans la zone")
        for sel in ("#dp-in", "#dp-grip", "#dp-big", "#dp-edit"):
            self.assertTrue(self.shown(sel), sel)
        self.shot("relecture-pc.png")
        # Keyboard edit: Shift+Enter = new line (nothing sent), text added, Enter = send
        self.enter(shift=True)
        b.page("Input.insertText", text="merci")
        b.js("(() => { const t = document.getElementById('dp-in'); t.value = t.value.replace('Claude Code, et', 'Claude, et'); t.dispatchEvent(new Event('input')); })()")
        self.assertIn("\n", b.js("document.getElementById('dp-in').value"))
        self.assertEqual(self.w.sent_texts(), [], "Shift+Enter does not send")
        self.assertFalse(b.js(CLOSED))
        self.shot("relecture-pc-retouche.png")
        self.enter()
        sent = self.wait_sent(1)[0]
        self.assertTrue(sent.startswith("[voice] Note : Claude, et beta sur le homelab\nmerci"), sent)
        self.assertIn("[corrections :", sent)
        self.assertIn("« homelab »", sent)
        self.assertNotIn("Claude Code", sent, "correction edited away in the pop-up: no longer in the note")
        b.wait(CLOSED)
        self.assertEqual(b.js("document.getElementById('msg').value"), "")

        # Text emptied: Send greyed out, Enter sends nothing
        b.js("dpOpen(); dpFill('bonjour', '[voice] ', [])")
        b.js("(() => { const t = document.getElementById('dp-in'); t.value = '  '; t.dispatchEvent(new Event('input')); })()")
        self.assertTrue(b.js("document.getElementById('dp-ok').disabled"))
        self.enter()
        time.sleep(0.3)
        self.assertEqual(len(self.w.sent_texts()), 1)
        self.click("#dp-reject")
        b.wait(CLOSED)
        # Esc: unedited text → closed at once; edited → 2nd Esc
        b.js("dpOpen(); dpFill('bonjour', '[voice] ', [])")
        self.esc()
        b.wait(CLOSED)
        b.js("dpOpen(); dpFill('bonjour', '[voice] ', [])")
        b.page("Input.insertText", text=" encore")
        self.esc()
        time.sleep(0.2)
        self.assertFalse(b.js(CLOSED), "a single Esc does not discard an edited text")
        self.assertIn("Échap encore", b.js("document.getElementById('dp-keys').textContent"))
        self.esc()
        b.wait(CLOSED)
        self.assertEqual(len(self.w.sent_texts()), 1, "nothing was sent")

        # "To the input box": the edited text goes to the input box, not sent
        b.js("dpOpen(); dpFill('bonjour', '[voice] ', [])")
        b.page("Input.insertText", text=" à tous")
        self.click("#dp-edit")
        b.wait(CLOSED)
        self.assertEqual(b.js("document.getElementById('msg').value"), "bonjour à tous")
        self.assertEqual(b.js("dictPrefix"), "[voice] ")
        b.js("(() => { const m = document.getElementById('msg'); m.value = ''; m.dispatchEvent(new Event('input')); })()")

        # Size: grip (centred window → 2 × the move), kept after a reload
        b.js("dpOpen(); dpFill(" + json.dumps("Un long texte. " * 40) + ", '[voice] ', [])")
        w0, h0 = self.rect()
        k = b.js("uiK()")  # interface scale (--ui-k): sizes in unzoomed px, pointer moves in screen px
        g = b.js("(() => { const r = document.getElementById('dp-grip').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()")
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=g[0], y=g[1], button="left", clickCount=1, buttons=1)
        for i in range(1, 6):
            b.page("Input.dispatchMouseEvent", type="mouseMoved", x=g[0] + 20 * i, y=g[1] + 16 * i, button="left", buttons=1)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=g[0] + 100, y=g[1] + 80, button="left", clickCount=1, buttons=0)
        w1, h1 = self.rect()
        self.assertAlmostEqual(w1, w0 + 200 / k, delta=6)
        self.assertGreater(h1, h0 + 40)
        saved = json.loads(b.js("localStorage.getItem('maestro-dict-pop-size')"))
        self.assertAlmostEqual(saved["w"], w1, delta=2)
        # the text area fills the enlarged window
        self.assertGreater(b.js("document.getElementById('dp-in').offsetHeight"), h1 - 220)
        self.shot("relecture-pc-poignee.png")
        self.esc()
        b.wait(CLOSED)
        b.goto(self.w.base + "/")
        b.wait("typeof MaestroLayout === 'object' && document.getElementById('net-led').className !== 'led'", 20)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")
        b.js("dpOpen(); dpFill('après rechargement', '[voice] ', [])")
        w2, h2 = self.rect()
        self.assertAlmostEqual(w2, w1, delta=2)
        self.assertAlmostEqual(h2, h1, delta=2)
        # Enlarge: ~80 % of the screen; 2nd click = normal size (forgotten)
        self.click("#dp-big")
        self.assertEqual(b.js("document.getElementById('dp-big').getAttribute('aria-pressed')"), "true")
        w3, h3 = self.rect()
        self.assertGreaterEqual(w3, 990)
        self.assertAlmostEqual(h3, b.js("innerHeight / uiK() * 0.8"), delta=4)
        self.assertEqual(b.js("document.activeElement.id"), "dp-in")
        self.shot("relecture-pc-agrandie.png")
        self.click("#dp-big")
        self.assertIsNone(b.js("localStorage.getItem('maestro-dict-pop-size')"))
        self.assertFalse(b.js("document.getElementById('dp-box').classList.contains('sized')"))
        self.esc()
        self.assertEqual(b.js("window.__errs"), [])

    def test_telephone(self):
        b = self.b
        self.open(self.w.base, 390, 844, True)
        b.wait("document.documentElement.classList.contains('phone') && !document.getElementById('mic').hidden")
        b.js("localStorage.setItem('maestro-dict-pop-size', JSON.stringify({w: 900, h: 700}))")  # PC size ignored
        self.dictate()
        kb = b.js("touchKb.matches")  # touch keyboard (emulation): Enter = new line, no focus in the text
        if kb:
            self.assertNotEqual(b.js("document.activeElement.id"), "dp-in", "no keyboard over the pop-up")
        for sel in ("#dp-edit", "#dp-grip", "#dp-big"):
            self.assertFalse(self.shown(sel), sel)
        self.assertTrue(self.shown("#dp-in"))
        w, h = self.rect()
        self.assertLessEqual(w, 390 - 16)
        r = b.js("(() => { const r = document.getElementById('dp-ok').getBoundingClientRect(); return r.bottom <= innerHeight && r.right <= innerWidth; })()")
        self.assertTrue(r, "Send visible")
        self.shot("relecture-telephone.png")
        # Touch the text → edit it; Enter = new line (touch keyboard), nothing sent
        self.click("#dp-in")
        self.assertEqual(b.js("document.activeElement.id"), "dp-in")
        if kb:
            self.enter()
            time.sleep(0.3)
            self.assertFalse(b.js(CLOSED), "Enter = new line on the phone")
            self.assertIn("\n", b.js("document.getElementById('dp-in').value"))
        b.page("Input.insertText", text="Beta aussi")
        self.shot("relecture-telephone-retouche.png")
        self.click("#dp-ok")
        sent = self.wait_sent(1)[0]
        self.assertTrue(sent.startswith("[voice] " + SAID), sent)
        self.assertIn("Beta aussi", sent)
        self.assertIn("[corrections :", sent)
        b.wait(CLOSED)
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
