"""Phone: "audio only" input.
Headless Chromium by CDP, real mouse clicks, fake microphone (--use-fake-device-for-media-stream), fake
dictation service and send to Maestro captured (test_dictee_trace.Web); layout and registry in temporary folders,
never the real ~/.dispatch. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_saisie_audio"""
import base64
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dictee_trace as dt  # noqa: E402
import test_decisions as td  # noqa: E402
import test_layout as tl  # noqa: E402

SHOTS = os.environ.get("MAESTRO_SHOTS")
FAKE_MIC = ("--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "--autoplay-policy=no-user-gesture-required")


def maestro_line(text):
    ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 60))
    return json.dumps({"type": "assistant", "uuid": "a1", "timestamp": ts, "message": {
        "role": "assistant", "model": "claude-test", "stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}}) + "\n"


class Base(unittest.TestCase):
    def open(self, base, w, h, mobile):
        b = self.b
        b.screen(w, h, mobile)
        if mobile:
            b.page("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
        b.goto(base + "/")
        b.wait("typeof MaestroLayout === 'object' && document.getElementById('net-led').className !== 'led'", 20)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")

    def click(self, sel):
        r = self.b.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}); const r = e.getBoundingClientRect(); "
                      f"return r.width ? [r.left + r.width / 2, r.top + r.height / 2] : null; }})()")
        self.assertTrue(r, f"{sel} invisible")
        for ty, bt in (("mousePressed", 1), ("mouseReleased", 0)):
            self.b.page("Input.dispatchMouseEvent", type=ty, x=r[0], y=r[1], button="left", clickCount=1, buttons=bt)

    def shown(self, sel):
        return self.b.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}); return !!e && !!e.getClientRects().length && getComputedStyle(e).display !== 'none'; }})()")

    def shot(self, name):
        if SHOTS:
            time.sleep(0.4)
            Path(SHOTS, name).write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class AvecDictee(Base):
    def setUp(self):
        self.w = dt.Web()
        self.w.transcript.write_text(maestro_line("Je lance la publication ?\n\n<!-- suggestion: oui, vas-y -->"))
        self.prof = tempfile.TemporaryDirectory(prefix="saisie-audio-cdp-")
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
        self.fail(f"envoyés : {self.w.sent_texts()}")

    def test_telephone(self):
        b = self.b
        self.open(self.w.base, 390, 844, True)
        b.wait("document.documentElement.classList.contains('phone') && !document.getElementById('mic').hidden")
        # No text field, no paperclip, no Send; one big "Talk to Maestro" button
        for sel in ("#msg", "#send", "#pj-add"):
            self.assertFalse(self.shown(sel), sel)
        self.assertEqual(b.js("document.querySelector('#mic .mic-l').textContent"), "Parler au Producer")
        r = b.js("(() => { const r = document.getElementById('mic').getBoundingClientRect(); return [r.width, r.height]; })()")
        self.assertGreater(r[0], 300)
        self.assertLessEqual(b.js("innerHeight - document.getElementById('composer').getBoundingClientRect().top"), 60)
        self.assertFalse(self.shown("#voice-msg"))
        # Suggestion chip: touched -> sent as is
        b.wait("!document.getElementById('sugg').hidden")
        self.shot("saisie-audio-telephone.png")
        self.click("#sugg")
        self.assertEqual(self.wait_sent(1), ["oui, vas-y"])
        # Dictation: press -> listening (fake microphone) -> press -> review pop-up
        self.click("#mic")
        b.wait("document.getElementById('mic').dataset.state === 'rec'", 15)
        self.assertEqual(b.js("document.querySelector('#mic .mic-l').textContent"), "Terminer")
        self.assertTrue(self.shown("#mic-cancel"))
        # Open mic visible even without a voice: "Finish" inverted (background = text colour) + "Listening" and duration
        st = b.js("(() => { const m = getComputedStyle(document.getElementById('mic')); return [m.backgroundColor, m.animationName]; })()")
        self.assertEqual(st, [b.js("getComputedStyle(document.body).getPropertyValue('--txt-h').trim() && getComputedStyle(document.querySelector('#o-console h1')).color"), "mic-onde"])
        self.assertTrue(self.shown("#mic-hint"))
        self.assertEqual(b.js("document.querySelector('#mic-hint .mh-t').textContent"), "Je t’écoute")
        self.assertRegex(b.js("document.querySelector('#mic-hint .mh-c').textContent"), r"^0:0\d$")
        r = b.js("(() => { const h = document.getElementById('mic-hint').getBoundingClientRect(), m = document.getElementById('mic').getBoundingClientRect(), c = document.getElementById('mic-cancel').getBoundingClientRect(); return [h.left >= c.right, h.right <= m.left]; })()")
        self.assertEqual(r, [True, True], "listening text between Cancel and Finish")
        self.shot("saisie-audio-telephone-ecoute.png")
        time.sleep(0.8)
        self.click("#mic")
        b.wait("!document.getElementById('dict-pop').hidden && !document.getElementById('dp-ok').disabled", 15)
        self.assertEqual(b.js("document.getElementById('dp-in').value"), "Claude Code, et beta sur le homelab")
        self.assertEqual(len(self.w.sent_texts()), 1, "nothing sent before Send")
        # Text editable in place (no input area, no "To the input box"), then Send
        self.assertFalse(self.shown("#dp-edit"))
        self.assertTrue(self.shown("#dp-in"))
        self.assertEqual(b.js("document.getElementById('dp-ok').textContent"), "Envoyer")
        self.click("#dp-in")
        b.js("(() => { const t = document.getElementById('dp-in'); t.value = t.value.replace('beta', 'Beta'); t.dispatchEvent(new Event('input')); })()")
        self.shot("saisie-audio-telephone-edition.png")
        self.click("#dp-ok")
        sent = self.wait_sent(2)
        self.assertTrue(sent[1].startswith("[voice] Claude Code, et Beta sur le homelab"), sent[1])
        self.assertIn("[corrections :", sent[1])  # corrections transmises (Claude Code, homelab)
        b.wait("document.getElementById('dict-pop').hidden && document.getElementById('mic').dataset.state === 'idle'")
        self.assertFalse(self.shown("#mic-hint"))
        self.assertEqual(b.js("document.getElementById('msg').value"), "")
        # Microphone refused: clear message in the bar in place of the button; touched = new attempt
        b.js("navigator.mediaDevices.getUserMedia = () => Promise.reject(Object.assign(new Error('Permission denied'), {name: 'NotAllowedError'}))")
        self.click("#mic")
        b.wait("!document.getElementById('voice-msg').hidden")
        self.assertIn("Micro refusé", b.js("document.getElementById('voice-msg').textContent"))
        self.assertFalse(self.shown("#mic"))
        self.shot("saisie-audio-telephone-micro-refuse.png")
        self.click("#voice-msg")
        b.wait("!document.getElementById('voice-msg').hidden")
        self.assertEqual(b.js("window.__errs"), [])

    def test_bouton_clavier(self):
        b = self.b
        self.open(self.w.base, 390, 844, True)
        b.wait("document.documentElement.classList.contains('phone') && !document.getElementById('mic').hidden")
        self.assertTrue(self.shown("#kb-btn"))
        self.shot("clavier-avant.png")
        self.click("#kb-btn")
        self.assertTrue(self.shown("#msg"))
        self.assertTrue(self.shown("#send"))
        self.assertFalse(self.shown("#mic"))
        b.js("(() => { const m = document.getElementById('msg'); m.value = 'bonjour au clavier'; m.dispatchEvent(new Event('input')); })()")
        self.shot("clavier-apres.png")
        self.click("#send")
        self.assertIn("bonjour au clavier", self.wait_sent(1)[-1])
        self.click("#kb-btn")
        self.assertFalse(self.shown("#msg"))
        self.assertTrue(self.shown("#mic"))

    def test_panne_du_service(self):
        b = self.b
        self.open(self.w.base, 390, 844, True)
        b.wait("!document.getElementById('mic').hidden")
        self.w.stt.shutdown(); self.w.stt.server_close()  # dictation service unreachable
        self.click("#mic")
        b.wait("document.getElementById('mic').dataset.state === 'rec'", 15)
        time.sleep(0.6)
        self.click("#mic")
        b.wait("!document.getElementById('voice-msg').hidden", 20)
        self.assertIn("Dictée en panne", b.js("document.getElementById('voice-msg').textContent"))
        self.assertTrue(b.js("document.getElementById('dict-pop').hidden"))
        self.assertEqual(self.w.sent_texts(), [])

    def test_ordinateur_inchange(self):
        b = self.b
        self.open(self.w.base, 1400, 900, False)
        b.wait("!document.getElementById('mic').hidden")
        for sel in ("#msg", "#send", "#pj-add", "#mic"):
            self.assertTrue(self.shown(sel), sel)
        self.assertFalse(self.shown("#kb-btn"))
        self.assertFalse(self.shown("#mic .mic-l"))
        self.assertFalse(self.shown("#voice-msg"))
        self.assertEqual(b.js("getComputedStyle(document.getElementById('mic')).width"), "48px")
        b.js("document.getElementById('mic-hint').hidden = false")
        self.assertFalse(self.shown("#mic-hint"), "never on a computer")
        b.js("document.getElementById('mic-hint').hidden = true")
        # "To the input box" (former Edit): text in the input area, nothing is sent
        b.js("dpOpen(); dpFill('bonjour', '[voice] ', [])")
        self.click("#dp-edit")
        b.wait("document.getElementById('dict-pop').hidden")
        self.assertEqual(b.js("document.getElementById('msg').value"), "bonjour")


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class SansDictee(Base):
    def setUp(self):
        self.s = td.Server()  # no MAESTRO_STT_URL: dictation not configured
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="saisie-audio-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def test_message(self):
        b = self.b
        self.open(self.s.base, 390, 844, True)
        b.wait("!document.getElementById('voice-msg').hidden")
        self.assertIn("Dictée indisponible", b.js("document.getElementById('voice-msg').textContent"))
        self.assertFalse(self.shown("#mic"))
        self.assertFalse(self.shown("#msg"))
        self.shot("saisie-audio-telephone-indisponible.png")
