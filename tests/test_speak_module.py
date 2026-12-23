"""Module `speak` (modules/speak/README.md): "Listen" on the Producer's replies. A fake voice service stands for the real one
(streamed WAV of unknown length, stops when its client leaves): routes, stop, limits, errors, nothing of the text in the
desk's output; install script (checksums); button and sound in Chromium. No real voice, no model.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_speak_module"""
import http.server
import io
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import lang_fr  # noqa: E402,F401  (French texts checked)

try:
    import fcntl  # noqa: F401
    import test_layout as tl
except ImportError:  # Windows: nothing to run here (text part: test_speak_text)
    tl = None

RATE = 24000
SECRET = "Phrasesentinelle"
LONG = f"{SECRET} du premier paragraphe, dite en entier par la voix.\n\nSecond paragraphe du message, avec 2 phrases. Voici la seconde phrase du paragraphe."


class Voice:
    """Fake maestro-speak: POST /tts -> WAV header announcing a billion samples, then `seconds` of sound in 80 ms pieces."""

    def __init__(self, seconds=0.4, delay=0.0, status=200):
        self.seconds, self.delay, self.status = seconds, delay, status
        self.texts, self.done, self.left, self.now, self.most = [], 0, 0, 0, 0
        self.lock = threading.Lock()
        voice = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_POST(self):
                form = urllib.parse.parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
                with voice.lock:
                    voice.texts.append(form["text"][0])
                    voice.now += 1
                    voice.most = max(voice.most, voice.now)
                try:
                    self.answer(set(form))
                    with voice.lock:
                        voice.done += 1
                except OSError:
                    with voice.lock:
                        voice.left += 1
                finally:
                    with voice.lock:
                        voice.now -= 1
                    self.close_connection = True

            def answer(self, fields):
                if voice.status != 200 or fields != {"text"}:
                    self.send_response(500)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                size = 2_000_000_000
                self.piece(b"RIFF" + struct.pack("<I", 36 + size) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, RATE, RATE * 2, 2, 16)
                           + b"data" + struct.pack("<I", size))
                for _ in range(round(voice.seconds / 0.08)):
                    time.sleep(voice.delay)
                    self.piece(struct.pack("<h", 6000) * int(RATE * 0.08))
                self.piece(b"")

            def piece(self, b):
                self.wfile.write(b"%x\r\n%s\r\n" % (len(b), b))

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def wait(cond, secs=10, what="condition"):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return
        time.sleep(0.03)
    raise AssertionError("not reached: " + what)


def line(kind, uuid, text, minute):
    ts = f"2026-12-20T10:{minute:02d}:00.000Z"
    if kind == "user":
        return json.dumps({"type": "user", "uuid": uuid, "timestamp": ts, "message": {"role": "user", "content": text}})
    return json.dumps({"type": "assistant", "uuid": uuid, "timestamp": ts,
                       "message": {"role": "assistant", "content": [{"type": "text", "text": text}], "stop_reason": "end_turn"}})


class Desk:
    """app.py with the module, a transcript and an instance folder; its output is kept."""

    def __init__(self, url, modules="speak", settings=None, messages=()):
        self.tmp = tempfile.TemporaryDirectory(prefix="speak-inst-")
        (Path(self.tmp.name) / "config.json").write_text(json.dumps(settings or {}), encoding="utf-8")
        self.log = open(Path(self.tmp.name) / "desk.log", "w+", encoding="utf-8")
        popen, log = subprocess.Popen, self.log

        def kept(cmd, **kw):
            return popen(cmd, **{**kw, "stdout": log, "stderr": log})
        tl.subprocess.Popen = kept
        try:
            self.w = tl.WebServer(extra_env={"MAESTRO_MODULES": modules, "MAESTRO_SPEAK_URL": url, "MAESTRO_INSTANCE": self.tmp.name})
        finally:
            tl.subprocess.Popen = popen
        self.base, self.call = self.w.base, self.w.call
        self.transcript = Path(self.w.tmp.name) / "transcripts" / "s.jsonl"
        self.write(messages or [("user", "u1", "Bonjour"), ("maestro", "m1", LONG), ("maestro", "m2", "```\ncode\n```"),
                                ("maestro", "m3", "Autre réponse du Producer.")])

    def write(self, messages):
        self.transcript.write_text("\n".join(line(k, i, t, n) for n, (k, i, t) in enumerate(messages)) + "\n", encoding="utf-8")

    def say(self, item, n, play="lecture-0001", timeout=30):
        """(status, body) of say: bytes of the WAV, or the error."""
        req = urllib.request.Request(self.base + "/api/m/speak/say", data=json.dumps({"item": item, "n": n, "play": play}).encode(),
                                     headers={"Content-Type": "application/json", "X-Maestro": "1"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())["error"]

    def output(self):
        self.log.flush()
        return Path(self.log.name).read_text(encoding="utf-8")

    def close(self):
        self.w.close()
        self.log.close()
        self.tmp.cleanup()


@unittest.skipUnless(tl and tl.VENV_PY.exists(), "venv de dispatch absent")
class Server(unittest.TestCase):
    def serve(self, voice=None, **kw):
        if voice is None:
            voice = Voice()
        if isinstance(voice, Voice):
            self.addCleanup(voice.close)
        self.v = voice
        d = Desk(voice.url if isinstance(voice, Voice) else voice, **kw)
        self.addCleanup(d.close)
        return d

    def test_plan_and_sentences(self):
        d = self.serve(settings={"speak_words": {"paragraphe": "alinéa"}})
        self.assertEqual(d.call("/api/m/speak/plan", {"item": "m1-0"}), (200, {"n": 3, "first": 1, "cut": False}))
        self.assertEqual(d.call("/api/m/speak/plan", {"item": "m2-0"})[1]["n"], 0)
        st, body = d.say("m1-0", 1)
        self.assertEqual(st, 200)

        with wave.open(io.BytesIO(body)) as w:  # real length in the header
            self.assertEqual((w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()), (RATE, 1, 2, 5 * int(RATE * 0.08)))
        self.assertEqual(self.v.texts, ["Second alinéa du message, avec deux phrases."])

    def test_text_in_no_output(self):
        d = self.serve()
        self.assertEqual(d.say("m1-0", 0)[0], 200)
        self.assertIn(SECRET, self.v.texts[0])
        self.v.status = 500
        self.assertEqual(d.say("m1-0", 0), (503, "La voix ne répond pas correctement"))
        self.assertIn("/api/m/speak/say", d.output())
        self.assertNotIn(SECRET, d.output())
        for p in Path(d.w.tmp.name).rglob("*"):
            if p.is_file() and p != d.transcript:
                self.assertNotIn(SECRET.encode(), p.read_bytes(), p)

    def test_refusals(self):
        d = self.serve()
        for item, n, play, want in (("absent-0", 0, "lecture-0001", 404), ("u1", 0, "lecture-0001", 404), ("m1-0", 3, "lecture-0001", 404), ("m2-0", 0, "lecture-0001", 404),
                                    ("m1-0", -1, "lecture-0001", 400), ("m1-0", "0", "lecture-0001", 400), ("m1-0", True, "lecture-0001", 400), ("m1-0", 0, "x", 400),
                                    ("m1-0", 0, None, 400), ("m" * 2000, 0, "lecture-0001", 400)):
            self.assertEqual(d.say(item, n, play)[0], want, (item[:10], n, play))
        self.assertEqual(d.call("/api/m/speak/say", {"item": "m1-0", "n": 0, "play": "lecture-0001"}, {"X-Maestro": "0"})[0], 403)
        self.assertEqual(d.call("/api/m/speak/say", {"item": "m1-0", "n": 0, "play": "lecture-0001"}, {"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(d.call("/api/m/speak/stop", {"play": 5})[0], 400)
        self.assertEqual(self.v.texts, [])

    def test_stop_ends_the_computing(self):
        d = self.serve(Voice(seconds=40, delay=0.05))
        got = []
        t = threading.Thread(target=lambda: got.append(d.say("m1-0", 0, "lecture-stop")))
        t.start()
        wait(lambda: self.v.now == 1, what="service asked")
        time.sleep(0.2)
        t0 = time.time()
        self.assertEqual(d.call("/api/m/speak/stop", {"play": "lecture-stop"})[0], 200)
        wait(lambda: self.v.left == 1, 3, "service told")
        t.join(5)
        self.assertEqual(got, [(410, "Lecture arrêtée")])
        self.assertLess(time.time() - t0, 3)
        self.assertEqual(d.say("m1-0", 1, "lecture-stop")[0], 410)  # late request of a stopped reading
        self.assertEqual(len(self.v.texts), 1)

    def test_browser_gone_ends_the_computing(self):
        d = self.serve(Voice(seconds=40, delay=0.05))
        body = json.dumps({"item": "m1-0", "n": 0, "play": "lecture-0002"}).encode()
        s = socket.create_connection(("127.0.0.1", d.w.port))
        s.sendall(f"POST /api/m/speak/say HTTP/1.1\r\nHost: 127.0.0.1:{d.w.port}\r\nX-Maestro: 1\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
        wait(lambda: self.v.now == 1, what="service asked")
        s.close()
        wait(lambda: self.v.left == 1, 5, "service told")

    def test_two_at_a_time(self):
        d = self.serve(Voice(seconds=40, delay=0.05))
        got = []
        plays = [f"lecture-000{i}" for i in range(2)]
        ts = [threading.Thread(target=lambda p=p: got.append(d.say("m1-0", 0, p)[0])) for p in plays]
        for t in ts:
            t.start()
        wait(lambda: self.v.now == 2, what="two sentences")
        self.assertEqual(d.say("m1-0", 0, "lecture-trop"), (429, "La voix est déjà occupée, réessaie dans un instant"))
        self.assertEqual(self.v.most, 2)
        for p in plays:
            d.call("/api/m/speak/stop", {"play": p})
        for t in ts:
            t.join(5)
        self.assertEqual(got, [410, 410])
        self.v.seconds, self.v.delay = 0.4, 0
        self.assertEqual(d.say("m1-0", 0, "lecture-apres")[0], 200)  # places given back

    def test_sound_cut_at_a_minute(self):
        d = self.serve(Voice(seconds=80))
        st, body = d.say("m1-0", 0)
        self.assertEqual(st, 200)
        self.assertLess(len(body), 61 * RATE * 2)

    def test_service_down(self):
        d = self.serve(f"http://127.0.0.1:{tl.free_port()}")
        self.assertEqual(d.say("m1-0", 0), (503, "La voix est arrêtée sur l'hôte"))
        self.assertEqual(d.call("/api/state")[0], 200)
        d2 = self.serve(Voice(status=500))
        self.assertEqual(d2.say("m1-0", 0)[0], 503)
        d3 = self.serve(Voice(seconds=0))
        self.assertEqual(d3.say("m1-0", 0)[0], 503)

    def test_loopback_only(self):
        for url in ("http://192.0.2.1:8742", "https://voice.example.com", "file:///x", "http://127.0.0.1.example.com:80"):
            self.assertEqual(self.serve(url).say("m1-0", 0), (503, "Écoute mal réglée : la voix doit tourner sur cette machine"), url)

    def test_other_language_and_bad_list(self):
        d = self.serve(settings={"speak_lang": "xx"})
        self.assertEqual(d.call("/api/m/speak/plan", {"item": "m1-0"})[0], 503)
        self.assertEqual(self.serve(settings={"speak_words": ["x"]}).call("/api/m/speak/plan", {"item": "m1-0"})[0], 200)

    def test_module_off(self):
        d = self.serve(modules="none")
        self.assertEqual(d.call("/api/m/speak/plan", {"item": "m1-0"})[0], 404)
        self.assertFalse(json.loads((ROOT / "modules/speak/module.json").read_text(encoding="utf-8"))["default_enabled"])


@unittest.skipUnless(tl, "Linux only")
class Install(unittest.TestCase):
    """install.sh with a local source: nothing kept when a file is not the expected one."""

    def run_it(self, *args, **env):
        self.tmp = tempfile.TemporaryDirectory(prefix="speak-install-")
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        for p in ("src/embeddings", "inst/env"):
            (t / p).mkdir(parents=True)
        (t / "inst/env/speak.env").write_text(env.pop("speak_env", ""))
        for f in ("pocket-tts-3.3.0-x86_64-unknown-linux-gnu.tar.gz", "pocket-tts-3.3.0-aarch64-unknown-linux-gnu.tar.gz", "tokenizer.json", "model.safetensors"):
            (t / "src" / f).write_bytes(b"not the right one")
        return subprocess.run(["sh", str(ROOT / "modules/speak/install.sh"), *args], capture_output=True, text=True, timeout=60,
                              env={**os.environ, "SPEAK_HOME": str(t / "dest"), "MAESTRO_INSTANCE": str(t / "inst"),
                                   "SPEAK_RELEASE_URL": (t / "src").as_uri(), "SPEAK_MODEL_URL": (t / "src").as_uri(), **env})

    def test_wrong_file(self):
        if os.uname().machine == "x86_64" and "avx2" not in Path("/proc/cpuinfo").read_text():
            self.skipTest("no AVX2")
        r = self.run_it()
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("does not match", r.stderr)
        self.assertEqual([p for p in Path(self.tmp.name, "dest").rglob("*") if p.is_file()], [])

    def test_unknown_voice(self):
        r = self.run_it("cosette")
        self.assertEqual(r.returncode, 2)
        self.assertIn("anna", r.stderr)
        self.assertIn("unknown voice: ../x ", self.run_it(speak_env="SPEAK_VOICE=../x\n").stderr)
        self.assertFalse(Path(self.tmp.name, "dest").exists())


BTN = "document.querySelector('#chat [data-item=\"m1-0\"] [data-msg-btn=\"speak:listen\"]')"
# Sources started and stopped by the page, and what happens when the microphone is asked
SPY = """(() => { window.__on = 0; window.__max = 0; window.__n = 0; window.__log = [];
  const P = AudioBufferSourceNode.prototype, start = P.start, stop = P.stop;
  P.start = function (...a) { if (this.buffer.length > 100) { __on++; __n++; __max = Math.max(__max, __on); const end = () => { if (!this.__e) { this.__e = 1; __on--; } }; this.addEventListener('ended', end); this.__end = end; } return start.apply(this, a); };
  P.stop = function (...a) { this.__end?.(); __log.push('stop'); return stop.apply(this, a); };
  navigator.mediaDevices.getUserMedia = async () => { __log.push('mic:' + __on); throw new Error('no mic'); };
})()"""


@unittest.skipUnless(tl and tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Browser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.prof = tempfile.TemporaryDirectory(prefix="speak-cdp-")
        cls.b = tl.Cdp(cls.prof.name)

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.prof.cleanup()

    def open(self, voice=None, **kw):
        self.v = voice or Voice()
        if isinstance(self.v, Voice):
            self.addCleanup(self.v.close)
        self.d = Desk(self.v.url if isinstance(self.v, Voice) else self.v, **kw)
        self.addCleanup(self.d.close)
        self.b.screen(1500, 950)
        self.b.goto(self.d.base + "/")
        self.b.wait("typeof MaestroLayout === 'object' && Maestro.modules.ready && !!document.querySelector('#chat .b-mae')", 20)
        self.b.js(SPY)
        self.b.js("window.__errs = []; addEventListener('error', (e) => __errs.push(String(e.message))); addEventListener('unhandledrejection', (e) => __errs.push(String(e.reason)))")
        return self.b

    def label(self, want, secs=15):
        self.b.wait(f"{BTN}?.textContent === {json.dumps(want)}", secs)

    def enter(self):
        """Enter on the button, with the keyboard."""
        self.b.js(f"{BTN}.focus()")
        for kind in ("keyDown", "keyUp"):
            self.b.page("Input.dispatchKeyEvent", type=kind, key="Enter", code="Enter", windowsVirtualKeyCode=13, **({"text": "\r"} if kind == "keyDown" else {}))

    def test_listen_then_read_on(self):
        b = self.open()
        self.label("Écouter")
        self.assertEqual(b.js("document.querySelectorAll('#chat .b-user .msg-act').length"), 0)
        self.assertEqual(b.js("bubbleText(document.querySelector('#chat [data-item=\"m1-0\"]')).includes('Écouter')"), False)
        self.enter()
        self.label("Arrêter")
        self.assertTrue(b.js(f"document.activeElement === {BTN}"))  # focus kept when the thread is redrawn
        self.label("Lire la suite")
        self.assertEqual(len(self.v.texts), 1)
        self.enter()
        self.label("Arrêter")
        self.label("Écouter")
        self.assertEqual(self.v.texts[1:], ["Second paragraphe du message, avec deux phrases.", "Voici la seconde phrase du paragraphe."])
        self.assertEqual(b.js("[__n, __on, Maestro.modules.get('speak').ctx.state]"), [3, 0, "running"])
        self.assertEqual(b.js("__errs"), [])

    def test_stop_at_once(self):
        b = self.open(Voice(seconds=3))
        self.enter()
        b.wait("__on === 1", 15)
        b.js("document.getElementById('msg').value")
        self.enter()
        self.assertEqual(b.js("[__on, Maestro.modules.get('speak').playing]"), [0, None])
        self.label("Écouter")

    def test_stop_while_computing(self):
        b = self.open(Voice(seconds=40, delay=0.05))
        self.enter()
        wait(lambda: self.v.now == 1, what="service asked")
        self.enter()
        wait(lambda: self.v.left == 1, 5, "computing stopped")
        self.label("Écouter")
        self.assertEqual(b.js("[__n, document.getElementById('toast').hidden]"), [0, True])

    def test_one_reading(self):
        b = self.open(Voice(seconds=3))
        self.enter()
        b.wait("__on === 1", 15)
        b.js("document.querySelector('#chat [data-item=\"m3-0\"] .msg-act').click()")
        self.label("Écouter")
        b.wait("__n === 2 && __on === 1", 15)
        self.assertEqual(b.js("[__max, Maestro.modules.get('speak').playing]"), [1, "m3-0"])

    def test_new_message_while_reading(self):
        """The thread is redrawn: button and reading kept, no jump of the scroll."""
        filler = [("maestro", f"f{i}", "Paragraphe de remplissage.\n\n" * 6) for i in range(8)]
        msgs = [("user", "u1", "Bonjour"), ("maestro", "m1", LONG), *filler]
        b = self.open(Voice(seconds=4), messages=msgs)
        b.js("document.getElementById('chat').scrollTop = 0")
        self.enter()
        b.wait("__on === 1", 15)
        top = b.js("document.getElementById('chat').scrollTop")
        self.d.write([*msgs, ("maestro", "m9", "Nouveau message.")])
        b.wait("!!document.querySelector('#chat [data-item=\"m9-0\"] .msg-act')", 15)
        self.assertEqual(b.js(f"[{BTN}.textContent, document.getElementById('chat').scrollTop, document.activeElement === {BTN}]"), ["Arrêter", top, True])

    def test_microphone(self):
        b = self.open(Voice(seconds=5), modules="speak,voice")
        self.enter()
        b.wait("__on === 1", 15)
        b.js("startRec()")
        b.wait("__log.some((x) => x.startsWith('mic'))", 10)
        self.assertEqual(b.js("__log"), ["stop", "mic:0"])  # silent before the microphone is asked
        self.label("Écouter")
        # microphone open: no reading
        b.js("CX.mic.dataset.state = 'opening'")
        n = len(self.v.texts)
        self.enter()
        b.wait("document.getElementById('toast').textContent.includes('Micro ouvert')", 5)
        self.assertEqual((len(self.v.texts), b.js("Maestro.modules.get('speak').playing")), (n, None))

    def test_service_down(self):
        b = self.open(f"http://127.0.0.1:{tl.free_port()}")
        self.enter()
        b.wait("!document.getElementById('toast').hidden && document.getElementById('toast').textContent === \"La voix est arrêtée sur l'hôte\"", 10)
        self.label("Écouter")
        self.assertEqual(b.js("__errs"), [])

    def test_nothing_to_read(self):
        b = self.open()
        b.js("document.querySelector('#chat [data-item=\"m2-0\"] .msg-act').click()")
        b.wait("document.getElementById('toast').textContent === 'Rien à lire dans ce message'", 10)

    def test_phone(self):
        b = self.open()
        b.screen(390, 844, mobile=True)
        b.goto(self.d.base + "/")
        b.wait(f"Maestro.modules.ready && !!{BTN}", 20)
        self.assertGreaterEqual(b.js(f"{BTN}.getBoundingClientRect().height"), 40)

    def test_module_off(self):
        b = self.open(modules="none")
        self.assertEqual(b.js("document.querySelectorAll('.msg-act').length"), 0)


if __name__ == "__main__":
    unittest.main()
