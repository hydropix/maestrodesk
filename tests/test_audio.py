"""Sounds in the desk: audio types served inline by /api/file (Range -> 206, same route as the videos); in the
browser a chip with one shared player (play / pause, time, seek bar) that survives a re-render of the thread, the
name opening a window with the native player, the viewer for a link, the reason when the file is missing, phone width.
The test sound is a WAV written by the `wave` module. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_audio"""
import base64
import io
import json
import math
import os
import struct
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "web"))
import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402,F401  (fixture modules imported by test_boites)
import test_boites as tb  # noqa: E402
import test_suggestion as ts  # noqa: E402
import test_video as tv  # noqa: E402
import files as F  # noqa: E402

SHOTS = os.environ.get("MAESTRO_SHOTS")


def wav_bytes(seconds=2.5, rate=8000):
    """Mono 16-bit sine at 440 Hz."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate)))
                               for i in range(int(seconds * rate))))
    return buf.getvalue()


class TestTypes(unittest.TestCase):
    def test_inline(self):
        want = {"wav": "audio/wav", "mp3": "audio/mpeg", "ogg": "audio/ogg", "oga": "audio/ogg", "opus": "audio/ogg",
                "flac": "audio/flac", "m4a": "audio/mp4"}
        self.assertEqual(F.AUDIOS, set(want))
        for ext, ctype in want.items():
            self.assertEqual(F.headers_for({"name": "son." + ext, "ext": ext}), (ctype, f'inline; filename="son.{ext}"; filename*=UTF-8\'\'son.{ext}'))
        # sounds written by the Producer under ~/.dispatch/files: served like the other documents
        self.assertEqual(F.home_rel("/h/files/sons/clic.wav", "/h/files"), "h:sons/clic.wav")
        self.assertEqual(F.home_rel("/h/files/sons/clic.mp3", "/h/files"), "h:sons/clic.mp3")

    def test_app_js_mirror(self):
        """app.js AUDIO_EXT lists the same extensions as files.AUDIOS."""
        js = (Path(__file__).resolve().parent.parent / "web" / "static" / "app.js").read_text(encoding="utf-8")
        line = next(x for x in js.splitlines() if x.startswith("const AUDIO_EXT = new Set(["))
        exts = set(line.split("[", 1)[1].split("]", 1)[0].replace("'", "").replace(" ", "").split(","))
        self.assertEqual(exts, F.AUDIOS)


class TestRoutes(unittest.TestCase):
    def setUp(self):
        self.f = tb.Fixture()
        self.data = wav_bytes()
        (self.f.out / "bip.wav").write_bytes(self.data)
        (self.f.out / "bip.mp3").write_bytes(b"ID3" + b"\0" * 500)
        self.tid = self.f.task("Sons du alpha", f"Fait.\n\nFICHIER: {self.f.out / 'bip.wav'}\nFICHIER: {self.f.out / 'bip.mp3'}")
        self.f.s.start()

    def tearDown(self):
        self.f.s.close()

    def test_wav(self):
        url = f"{self.f.s.base}/api/file?task={self.tid}&n=0"
        size = len(self.data)
        st, h, body = tv.get(url)
        self.assertEqual((st, h["Content-Type"], h["Accept-Ranges"], body), (200, "audio/wav", "bytes", self.data))
        self.assertTrue(h["Content-Disposition"].startswith("inline"))
        self.assertEqual(h["X-Content-Type-Options"], "nosniff")
        self.assertIn("media-src 'self'", h["Content-Security-Policy"])
        # iOS asks for the first 2 bytes before playing
        st, h, body = tv.get(url, "bytes=0-1")
        self.assertEqual((st, h["Content-Range"], body), (206, f"bytes 0-1/{size}", b"RI"))
        st, h, body = tv.get(url, "bytes=44-")
        self.assertEqual((st, body), (206, self.data[44:]))
        st, h, _ = tv.get(url, f"bytes={size}-")
        self.assertEqual(st, 416)

    def test_mp3(self):
        st, h, _ = tv.get(f"{self.f.s.base}/api/file?task={self.tid}&n=1")
        self.assertEqual((st, h["Content-Type"]), (200, "audio/mpeg"))
        self.assertTrue(h["Content-Disposition"].startswith("inline"))


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestNavigateur(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.prof = tempfile.TemporaryDirectory(prefix="audio-cdp-")
        cls.b = tl.Cdp(cls.prof.name, ("--autoplay-policy=no-user-gesture-required",))

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.prof.cleanup()

    def setUp(self):
        self.f = tb.Fixture()
        out, s = self.f.out, self.f.s
        (out / "alpha.wav").write_bytes(wav_bytes())
        self.tid = self.f.task("Sons du alpha", f"Fait.\n\nFICHIER: {out / 'alpha.wav'}\nFICHIER: {out / 'absent.wav'}")
        tr = Path(s.env["MAESTRO_TRANSCRIPTS"]) / "sess.jsonl"
        ts_ = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 60))
        with tr.open("w", encoding="utf-8") as fh:
            fh.write(json.dumps(ts.line("user", "u1", "Fais-moi écouter le son", ts_)) + "\n")
            fh.write(json.dumps(ts.line("maestro", "u2", f"Voici le son.\n\nFICHIER: {out / 'alpha.wav'}", ts_)) + "\n")
        s.start()

    def tearDown(self):
        self.f.s.close()

    def shot(self, name):
        if SHOTS:
            time.sleep(0.5)
            Path(SHOTS, name).write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

    C = "document.querySelector('#chat .b-mae ~ .atts .att-aud')"

    def test_lecture(self):
        b, C = self.b, self.C
        b.screen(1500, 950)
        b.goto(self.f.s.base + "/")
        b.wait(f"typeof MaestroLayout === 'object' && !!{C}", 20)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")
        b.js("document.getElementById('msg').focus()")
        self.assertEqual(b.js("document.querySelectorAll('#chat audio').length"), 0)  # shared player, never in the thread
        # duration read before any playback, focus never taken
        b.wait(f"{C}.querySelector('.aud-time').textContent === '0:02'", 30)
        self.assertEqual(b.js("document.activeElement.id"), "msg")
        r = b.js(f"(() => {{ const c = {C}; return {{ name: c.querySelector('.att-name').textContent, lbl: c.querySelector('.aud-play').getAttribute('aria-label') }}; }})()")
        self.assertEqual(r, {"name": "alpha.wav", "lbl": "Écouter alpha.wav"})
        # ▶ -> plays, chip marked, label "pause"
        b.js(f"{C}.querySelector('.aud-play').click()")
        b.wait("!aud.el.paused && aud.el.currentTime > 0.1", 15)
        self.assertIn(f"/api/file?task={self.tid}&n=0", b.js("aud.el.getAttribute('src')"))
        r = b.js(f"(() => {{ const c = {C}; return {{ on: c.classList.contains('playing'), lbl: c.querySelector('.aud-play').getAttribute('aria-label') }}; }})()")
        self.assertEqual(r, {"on": True, "lbl": "Mettre alpha.wav en pause"})
        self.shot("audio-fil.png")
        # the thread is rewritten (new message, running task): playback goes on, the new chip shows it
        b.js("renderChat(true)")
        self.assertFalse(b.js("aud.el.paused"))
        self.assertTrue(b.js(f"{C}.classList.contains('playing')"))
        b.wait(f"{C}.querySelector('.aud-time').textContent.includes(' / 0:02')", 5)
        # ❚❚ -> paused
        b.js(f"{C}.querySelector('.aud-play').click()")
        b.wait(f"aud.el.paused && !{C}.classList.contains('playing')", 5)
        # the name opens a window on the map with the native player; playing it pauses the shared one
        b.js(f"{C}.querySelector('.aud-play').click()")
        b.wait("!aud.el.paused", 10)
        b.js(f"{C}.querySelector('.att-aname').click()")
        A = f"document.querySelector('[data-obj=\"f:{self.tid}:0\"] audio.win-audio')"
        b.wait(f"!!{A} && {A}.readyState >= 1", 20)
        self.assertAlmostEqual(b.js(f"{A}.duration"), 2.5, places=1)
        b.js(f"{A}.play()")
        b.wait("aud.el.paused", 10)
        b.js(f"{A}.pause()")
        # task window: missing file -> reason under the chip
        b.js(f"openTaskWin('{self.tid}')")
        W = f"document.querySelector('[data-obj=\"t:{self.tid}\"]')"
        b.wait(f"!!{W} && {W}.querySelectorAll('.att-aud').length === 2", 15)
        b.js(f"{W}.querySelectorAll('.att-aud')[1].querySelector('.aud-play').click()")
        b.wait(f"!{W}.querySelectorAll('.att-aud')[1].querySelector('.aud-msg').hidden", 30)
        msg = b.js(f"{W}.querySelectorAll('.att-aud')[1].querySelector('.aud-msg').textContent").lower()
        self.assertIn("fichier non récupéré", msg)
        self.assertIn("introuvable", msg)
        self.assertEqual(b.js("window.__errs"), [])

    def test_visionneuse(self):
        """Link to a sound (viewer): native player started by the click."""
        b = self.b
        b.screen(1500, 950)
        b.goto(self.f.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && typeof lbOpen === 'function' && typeof lb === 'object'", 20)
        b.js(f"lbOpen([{{ task: '{self.tid}', n: 0, name: 'alpha.wav', ext: 'wav', kind: 'other', machine: 'labo' }}], 0)")
        b.wait("!lb.el.hidden && !!lb.doc.querySelector('audio.win-audio') && !lb.doc.querySelector('audio.win-audio').paused", 20)
        b.js("lbClose()")
        self.assertTrue(b.js("lb.el.hidden"))

    def test_telephone(self):
        b, C = self.b, self.C
        b.screen(390, 844, True)
        b.goto(self.f.s.base + "/")
        b.wait(f"typeof MaestroLayout === 'object' && !!{C}", 30)
        r = b.js(f"(() => {{ const r = {C}.getBoundingClientRect(), p = {C}.querySelector('.aud-play').getBoundingClientRect();"
                 f" return {{ l: r.left, r: r.right, vw: innerWidth, pw: p.width }}; }})()")
        self.assertGreaterEqual(r["l"], 0, r)
        self.assertLessEqual(r["r"], r["vw"], r)
        self.assertGreaterEqual(r["pw"], 34, r)
        b.js(f"{C}.querySelector('.aud-play').click()")
        b.wait("!aud.el.paused", 15)
        self.shot("audio-telephone.png")


if __name__ == "__main__":
    unittest.main()
