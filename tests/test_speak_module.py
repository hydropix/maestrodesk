"""Module `speak` (modules/speak/README.md): "Listen" on the Producer's replies. A fake voice service stands for the real one
(streamed WAV of unknown length, stops when its client leaves): routes, stop, limits, errors, nothing of the text in the
desk's output; install script (checksums); button and sound in Chromium. No real voice, no model.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_speak_module"""
import base64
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
import steady_clock  # noqa: E402  (a sentence is dated, then compared with the opening of the screen)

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


def stamp(ago):
    t = time.time() - ago
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{int(t % 1 * 1000):03d}Z"


def line(kind, uuid, text, when):
    """when: minute of a past day, or a timestamp."""
    ts = when if isinstance(when, str) else f"2026-12-20T10:{when:02d}:00.000Z"
    if kind == "user":
        return json.dumps({"type": "user", "uuid": uuid, "timestamp": ts, "message": {"role": "user", "content": text}})
    return json.dumps({"type": "assistant", "uuid": uuid, "timestamp": ts,
                       "message": {"role": "assistant", "content": [{"type": "text", "text": text}], "stop_reason": "end_turn"}})


class Desk:
    """app.py with the module, a transcript and an instance folder, on the clock of the test; its output is kept."""

    def __init__(self, url, modules="speak", settings=None, messages=(), quiet="0-0", env=None):
        self.tmp = tempfile.TemporaryDirectory(prefix="speak-inst-")
        (Path(self.tmp.name) / "config.json").write_text(json.dumps(settings or {}), encoding="utf-8")
        self.log = open(Path(self.tmp.name) / "desk.log", "w+", encoding="utf-8")
        popen, log = subprocess.Popen, self.log

        def kept(cmd, **kw):
            return popen([cmd[0], steady_clock.__file__, *cmd[1:]], **{**kw, "stdout": log, "stderr": log})
        tl.subprocess.Popen = kept
        try:
            self.w = tl.WebServer(extra_env={"MAESTRO_MODULES": modules, "MAESTRO_SPEAK_URL": url, "MAESTRO_INSTANCE": self.tmp.name, "MAESTRO_QUIET_HOURS": quiet, **(env or {})})
        finally:
            tl.subprocess.Popen = popen
        self.base, self.call = self.w.base, self.w.call
        self.transcript = Path(self.w.tmp.name) / "transcripts" / "s.jsonl"
        self.write(messages or [("user", "u1", "Bonjour"), ("maestro", "m1", LONG), ("maestro", "m2", "```\ncode\n```"),
                                ("maestro", "m3", "Autre réponse du Producer.")])

    def write(self, messages):
        self.transcript.write_text("\n".join(line(k, i, t, n) for n, (k, i, t) in enumerate(messages)) + "\n", encoding="utf-8")

    def add(self, uuid, text, ago=0):
        """The Producer writes a message now (or `ago` s ago)."""
        with self.transcript.open("a", encoding="utf-8") as f:
            f.write(line("maestro", uuid, text, stamp(ago)) + "\n")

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

    def test_desk_on_the_clock_of_the_test(self):
        """Not on the one of the machine, which may step back (tests/steady_clock.py)."""
        d = self.serve(env={steady_clock.ENV: repr(time.time() - time.monotonic() + 1000)})
        self.assertAlmostEqual(d.call("/api/state")[1]["now"], time.time() + 1000, delta=60)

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


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


class Rules(unittest.TestCase):
    """announce.py alone: who may say what, and when."""

    def setUp(self):
        sys.path.insert(0, str(ROOT / "modules" / "speak"))
        import announce
        self.m, self.t, self.list, self.night = announce, Clock(), [], False
        self.a = announce.Announcer([lambda: self.list], lambda now: self.night, self.t)
        self.t.t += 1
        self.one, self.two = "screen-one", "screen-two"

    def poll(self, sid, idle=0, flag="0"):
        self.a.report(f"{sid};{idle:.1f};{flag}")

    def new(self, aid):
        self.list.append({"id": aid, "at": self.t.t, "text": "text " + aid})

    def turn(self):
        o = self.a.offer()
        return o and (o["id"], o["screen"])

    def test_last_used_screen_once(self):
        self.poll(self.one, 5)
        self.poll(self.two, 60)
        self.t.t += 1
        self.new("a")
        self.assertEqual(self.turn(), ("a", self.one))
        self.assertIsNone(self.a.take("a", self.two))
        self.assertEqual(self.a.take("a", self.one), "text a")
        self.assertIsNone(self.a.take("a", self.one))
        self.t.t += self.m.GAP + 1
        self.poll(self.one)
        self.assertIsNone(self.turn())

    def test_other_screen_when_the_first_leaves(self):
        self.poll(self.two, 60)
        self.poll(self.one, 5)
        self.t.t += 1
        self.new("a")
        self.a.leave(self.one)
        self.assertEqual(self.turn(), ("a", self.two))
        self.poll(self.one, 0)  # back: nothing older than its return, and it is the last one used
        self.t.t += 1
        self.assertEqual(self.a.screens[self.one]["since"], self.t.t - 1)
        self.poll(self.one, 0, "-")  # muted
        self.assertEqual(self.turn(), ("a", self.two))

    def test_busy_waits_then_drops(self):
        self.poll(self.two, 60)
        self.poll(self.one, 0, "1")
        self.new("a")
        self.assertIsNone(self.turn())  # the other screen does not speak meanwhile
        self.t.t += 60
        self.poll(self.one, 60, "0")
        self.assertEqual(self.turn(), ("a", self.one))
        self.t.t += 31
        self.poll(self.one, 0)
        self.assertIsNone(self.turn())

    def test_gap_and_newest(self):
        self.poll(self.one)
        self.new("a")
        self.assertEqual(self.a.take("a", self.one), "text a")
        for _ in range(3):
            self.t.t += 40
            self.poll(self.one)
        self.new("b")
        self.t.t += 10
        self.new("c")
        self.t.t += 49
        self.poll(self.one)
        self.assertIsNone(self.turn())  # 179 s
        self.t.t += 1
        self.assertEqual(self.turn(), ("c", self.one))
        self.assertEqual(self.a.take("c", self.one), "text c")
        self.t.t += 1
        self.a.last = None
        self.assertIsNone(self.turn())  # b, older, is given up

    def test_quiet_away_gone_reload(self):
        self.poll(self.one)
        self.new("a")
        self.night = True
        self.assertIsNone(self.turn())
        self.night = False
        self.poll(self.one, self.m.AWAY + 1)
        self.assertIsNone(self.turn())
        self.t.t += 5
        self.poll(self.one, 0)  # back at the desk: nothing older is said
        self.assertIsNone(self.turn())
        self.new("b")
        self.assertEqual(self.turn(), ("b", self.one))
        self.t.t += self.m.LIVE + 1
        self.assertIsNone(self.turn())  # no poll any more
        self.poll("screen-new", 0)  # page loaded after the announcement
        self.assertIsNone(self.turn())

    def test_quiet_hours_none_with_0_0(self):
        """`MAESTRO_QUIET_HOURS=0-0` in env/web.env: announcements at any hour (README.md#announcements)."""
        sys.path.insert(0, str(ROOT / "dispatch"))
        import loops_reminder
        self.assertEqual([h for h in range(24) if loops_reminder.quiet(h, "0-0")], [])
        self.assertEqual([h for h in range(24) if loops_reminder.quiet(h, "22-8")], [*range(8), 22, 23])

    def test_away_after_two_hours(self):
        self.poll(self.one)
        self.new("a")
        self.poll(self.one, 7200)
        self.assertEqual(self.turn(), ("a", self.one))
        self.poll(self.one, 7201)
        self.assertIsNone(self.turn())

    def test_before_the_start_and_bad_header(self):
        self.list.append({"id": "old", "at": self.t.t - 1, "text": "x"})
        for bad in (None, "", "x", "screen-one;0;2", "screen-one;-1;0", "screen-one;nan;0", "a b c d e f;0;0", "screen-one;0;0\n"):
            self.a.report(bad)
        self.assertEqual(self.a.screens, {})
        self.poll(self.one)
        self.a.screens[self.one]["since"] = 0
        self.assertIsNone(self.turn())
        for i in range(100):
            self.poll(f"screen-{i:04d}")
        self.assertLessEqual(len(self.a.screens), self.m.MAX_SCREENS)


@unittest.skipUnless(tl and tl.VENV_PY.exists(), "venv de dispatch absent")
class Announce(unittest.TestCase):
    """Hidden sentence of a message, up to the sound given to one screen."""
    S1, S2 = "screen-one", "screen-two"

    def serve(self, voice=None, **kw):
        self.v = voice or Voice()
        self.addCleanup(self.v.close)
        self.d = Desk(self.v.url, **kw)
        self.addCleanup(self.d.close)
        return self.d

    def state(self, *polls):
        for sid, idle, flag in polls:
            req = urllib.request.Request(self.d.base + "/api/state", headers={"X-Maestro-Speak": f"{sid};{idle};{flag}"})
            with urllib.request.urlopen(req, timeout=10) as r:
                st = json.loads(r.read())
        return st

    def take(self, aid, screen, play="annonce-0001"):
        req = urllib.request.Request(self.d.base + "/api/m/speak/announce", data=json.dumps({"id": aid, "screen": screen, "play": play}).encode(),
                                     headers={"Content-Type": "application/json", "X-Maestro": "1"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.read()[:4]
        except urllib.error.HTTPError as e:
            return e.code, None

    def offered(self, aid, *polls):
        """Waits until the desk offers this announcement: taken before, it answers 410."""
        end = time.time() + 10
        while (o := self.state(*polls)["speak"]) is None or o["id"] != aid:
            self.assertLess(time.time(), end, f"{aid} not offered: {o}")
            time.sleep(0.1)

    def test_given_once(self):
        d = self.serve()
        self.assertIsNone(self.state((self.S1, 0, 0), (self.S2, 9, 0))["speak"])
        d.add("n1", "Le détail reste écrit.\n\n<!-- say: Le module 12 est prêt. -->\n<!-- suggestion: ok go -->")
        st = self.state((self.S1, 0, 0), (self.S2, 9, 0))
        self.assertEqual(st["speak"], {"id": "n1-0", "screen": self.S1})
        it = st["chat"][-1]
        self.assertEqual((it["text"], it["suggest"], it["say"]["text"]), ("Le détail reste écrit.", "ok go", "Le module 12 est prêt."))
        self.assertEqual(self.take("n1-0", self.S2)[0], 410)
        got = []
        ts = [threading.Thread(target=lambda i=i: got.append(self.take("n1-0", self.S1, f"annonce-000{i}")[0])) for i in range(5)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(30)
        self.assertEqual(sorted(got), [200, 410, 410, 410, 410])
        self.assertEqual(self.v.texts, ["Le module douze est prêt."])
        self.assertIsNone(self.state((self.S1, 0, 0))["speak"])

    def test_comment_alone_and_long(self):
        d = self.serve()
        self.state((self.S1, 0, 0))
        d.add("n1", "<!-- say: " + "Cette phrase est vraiment beaucoup trop longue pour une annonce et elle continue encore un bon moment, " * 6 + "-->")
        st = self.state((self.S1, 0, 0))
        self.assertEqual(st["speak"], {"id": "m3-0", "screen": self.S1})  # carried by the message before, dated now
        self.assertEqual(st["chat"][-1]["text"], "Autre réponse du Producer.")
        self.assertEqual(self.take("m3-0", self.S1)[0], 200)
        self.assertLessEqual(len(self.v.texts[0]), 160)

    def test_old_quiet_and_nothing_to_say(self):
        d = self.serve()
        self.state((self.S1, 0, 0))
        d.add("n1", "Ancien. <!-- say: Trop tard. -->", ago=95)
        self.assertIsNone(self.state((self.S1, 0, 0))["speak"])
        d.add("n2", "Rien. <!-- say: `--x` -->")
        self.assertEqual(self.take("n2-0", self.S1)[0], 410)
        h = time.localtime().tm_hour
        d2 = self.serve(quiet=f"{h}-{(h + 2) % 24}")
        self.state((self.S1, 0, 0))
        d2.add("n1", "Nuit. <!-- say: Chut. -->")
        self.assertIsNone(self.state((self.S1, 0, 0))["speak"])
        self.assertEqual(self.take("n1-0", self.S1)[0], 410)
        self.assertEqual(self.v.texts, [])

    def test_refusals_and_silence_of_the_log(self):
        d = self.serve()
        for body in ({}, {"id": 1, "screen": self.S1, "play": "annonce-0001"}, {"id": "n1-0", "screen": self.S1, "play": "x"}):
            self.assertEqual(d.call("/api/m/speak/announce", body)[0], 400, body)
        self.assertEqual(d.call("/api/m/speak/announce", {"id": "n1-0"}, {"X-Maestro": "0"})[0], 403)
        self.state((self.S1, 0, 0))
        d.add("n1", f"Texte. <!-- say: {SECRET} dite. -->")
        self.offered("n1-0", (self.S1, 0, 0))
        self.assertEqual(self.take("n1-0", self.S1)[0], 200)
        self.assertEqual(d.call("/api/m/speak/leave", {"screen": self.S1})[0], 200)
        self.assertNotIn(SECRET, d.output())

    def test_comment_removed_with_the_module_off(self):
        d = self.serve(modules="none")
        d.add("n1", "Texte. <!-- say: Phrase. -->")
        st = self.state((self.S1, 0, 0))
        self.assertEqual((st["chat"][-1]["text"], st.get("speak")), ("Texte.", None))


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
  P.start = function (...a) { if (this.buffer.length > 100 && !(this.context instanceof OfflineAudioContext)) { __on++; __n++; __max = Math.max(__max, __on); const end = () => { if (!this.__e) { this.__e = 1; __on--; } }; this.addEventListener('ended', end); this.__end = end; } return start.apply(this, a); };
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

    # ---------- announcements ----------
    SB = "document.getElementById('speak-voice')"
    SP = "Maestro.modules.get('speak')"

    def click(self, sel):
        """Real click of the mouse (a user gesture for the browser)."""
        x, y = self.b.js(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
        for kind in ("mousePressed", "mouseReleased"):
            self.b.page("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)

    def shot(self, name):
        if os.environ.get("MAESTRO_SHOTS"):
            time.sleep(0.4)
            Path(os.environ["MAESTRO_SHOTS"], name).write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

    def choose(self, level):
        """Button of the console, then the level in its menu: "0" mute, "1" important, "all"."""
        self.click("#speak-voice")
        self.click(f'.speak-menu [data-v="{level}"]')

    def voice_on(self, level="1", **kw):
        b = self.open(**kw)
        self.addCleanup(lambda: b.js("localStorage.removeItem('speak-voice')"))
        self.choose(level)
        b.wait(f"{self.SP}.ctx?.state === 'running' && {self.SB}.dataset.level === '{level}'", 10)
        b.js("poll()")
        return b

    def test_voice_off_by_default(self):
        b = self.open()
        self.assertEqual(b.js(f"[{self.SB}.hidden, {self.SB}.dataset.level, document.querySelector('.speak-hint').hidden, document.querySelector('.speak-menu').hidden]"), [False, "0", True, True])
        self.shot("voix-coupee.png")
        self.d.add("n1", "Texte. <!-- say: Phrase dite. -->")
        b.wait("!!document.querySelector('#chat [data-item=\"n1-0\"]')", 10)
        time.sleep(3)
        self.assertEqual((self.v.texts, b.js("__n")), ([], 0))
        self.assertNotIn("say", b.js("document.querySelector('#chat [data-item=\"n1-0\"]').textContent"))

    def test_announcement_said_alone(self):
        b = self.voice_on()
        self.shot("voix-active.png")
        self.d.add("n1", "Le détail. <!-- say: Le module est prêt. -->")
        b.wait("__n === 1 && __on === 0", 15)
        self.assertEqual(self.v.texts, ["Le module est prêt."])
        self.d.add("n2", "Autre. <!-- say: Encore une. -->")  # less than 3 min later
        time.sleep(5)
        self.assertEqual((len(self.v.texts), b.js("[__n, __errs.length]")), (1, [1, 0]))

    def test_mute_cuts(self):
        b = self.voice_on(voice=Voice(seconds=20))
        self.d.add("n1", "Texte. <!-- say: Phrase dite. -->")
        b.wait("__on === 1", 15)
        self.click("#speak-voice")  # cut at once, before any choice
        self.assertEqual(b.js(f"[__on, {self.SP}.announcing, localStorage.getItem('speak-voice')]"), [0, False, "1"])
        self.click('.speak-menu [data-v="0"]')
        self.assertEqual(b.js("[localStorage.getItem('speak-voice'), document.querySelector('.speak-menu').hidden]"), ["0", True])

    def test_menu_of_levels(self):
        b = self.open()
        self.addCleanup(lambda: b.js("localStorage.removeItem('speak-voice')"))
        MENU = "document.querySelector('.speak-menu')"
        self.click("#speak-voice")
        self.shot("voix-choix.png")
        self.assertEqual(b.js(f"[...{MENU}.children].map((x) => [x.dataset.v, x.getAttribute('aria-checked'), x === document.activeElement])"),
                         [["0", "true", True], ["1", "false", False], ["all", "false", False]])
        r = b.js(f"(() => {{ const m = {MENU}, a = m.getBoundingClientRect(); return [...m.children].every((x) => {{ const c = x.getBoundingClientRect(); return m.contains(document.elementFromPoint(c.x + c.width / 2, c.y + c.height / 2)); }}) && a.right < innerWidth; }})()")
        self.assertTrue(r, "every choice in sight, above the thread")
        key = lambda k: [b.page("Input.dispatchKeyEvent", type=t, key=k, code=k) for t in ("keyDown", "keyUp")]  # noqa: E731
        key("ArrowDown")
        key("ArrowDown")
        self.assertEqual(b.js("document.activeElement.dataset.v"), "all")
        key("Escape")
        self.assertEqual(b.js(f"[{MENU}.hidden, document.activeElement.id, localStorage.getItem('speak-voice')]"), [True, "speak-voice", None])
        self.choose("all")
        b.wait(f"{self.SP}.ctx?.state === 'running'", 10)
        b.goto(self.d.base + "/")
        b.wait(f"Maestro.modules.ready && {self.SB}?.dataset.level === 'all'", 20)  # kept after a reload
        self.click("#speak-voice")
        self.click("#con-sub")
        self.assertTrue(b.js(f"{MENU}.hidden"))

    def test_waits_for_the_microphone(self):
        b = self.voice_on(modules="speak,voice")
        b.js("CX.mic.dataset.state = 'opening'")
        self.d.add("n1", "Texte. <!-- say: Phrase dite. -->")
        time.sleep(5)
        self.assertEqual(self.v.texts, [])
        b.js("CX.mic.dataset.state = ''")
        b.wait("__n === 1", 15)

    def test_waits_for_a_reading(self):
        b = self.voice_on(voice=Voice(seconds=6))
        self.enter()
        b.wait("__on === 1", 15)
        self.d.add("n1", "Texte. <!-- say: Phrase dite. -->")
        b.wait("__n === 2", 25)
        self.assertEqual((b.js("__max"), self.v.texts[-1]), (1, "Phrase dite."))

    def test_waits_for_an_open_meeting(self):
        b = self.voice_on()
        b.js("""(() => { const f = window.fetch; window.__meet = 'open';
          window.fetch = async (u, o) => { const r = await f(u, o); if (u !== '/api/state') return r; const d = await r.json();
            d.meetings = [{ id: 'mt-test', subject: 'S', project: 'p', machine: 'm', state: __meet, turn: 'idle', started: Date.now() / 1000 }]; return new Response(JSON.stringify(d)); }; })()""")
        b.js("poll()")
        b.wait("D.meetings.length === 1", 10)
        b.js("openMeetWin('mt-test')")
        b.wait("isVisible('mt:mt-test')", 10)
        self.d.add("n1", "Texte. <!-- say: Phrase dite. -->")
        time.sleep(6)
        self.assertEqual(self.v.texts, [])
        b.js("closeWin('mt:mt-test')")
        b.wait("__n === 1", 15)

    def test_reload(self):
        """Choice kept; sound held back until a click; the sentence written before is not said."""
        prof = tempfile.TemporaryDirectory(prefix="speak-cdp2-")
        self.addCleanup(prof.cleanup)
        old, self.b = self.b, tl.Cdp(prof.name)
        self.addCleanup(lambda: (self.b.close(), setattr(self, "b", old)))
        b = self.open()
        b.js("localStorage.setItem('speak-voice', '1')")
        self.d.add("n1", "Texte. <!-- say: Avant le rechargement. -->")
        b.goto(self.d.base + "/")
        b.wait("Maestro.modules.ready && !document.querySelector('.speak-hint').hidden", 20)
        b.js(SPY)
        self.shot("voix-bloquee.png")
        self.assertIsNone(b.js("D.speak"))
        self.click(".speak-hint")
        b.wait(f"{self.SP}.ctx.state === 'running' && document.querySelector('.speak-hint').hidden", 10)
        time.sleep(4)
        self.assertEqual(self.v.texts, [])
        self.d.add("n2", "Texte. <!-- say: Après le clic. -->")
        b.wait("__n === 1", 15)
        self.assertEqual(self.v.texts, ["Après le clic."])

    def test_two_screens_one_speaks(self):
        b = self.voice_on()
        prof = tempfile.TemporaryDirectory(prefix="speak-cdp3-")
        self.addCleanup(prof.cleanup)
        c = tl.Cdp(prof.name)
        self.addCleanup(c.close)
        c.screen(1500, 950)
        c.goto(self.d.base + "/")
        c.wait("typeof MaestroLayout === 'object' && Maestro.modules.ready && !!document.querySelector('#chat .b-mae')", 20)
        c.js(SPY)
        self.b = c
        self.choose("1")
        self.b = b
        c.wait(f"{self.SP}.ctx?.state === 'running'", 10)
        c.js("lastUse = Date.now() - 60000; poll()")
        b.js("lastUse = Date.now(); poll()")
        time.sleep(2.5)
        self.d.add("n1", "Texte. <!-- say: Une seule fois. -->")
        b.wait("__n === 1 && __on === 0", 15)
        time.sleep(3)
        self.assertEqual((c.js("__n"), b.js("__n"), self.v.texts), (0, 1, ["Une seule fois."]))

    # ---------- microphone after a question (reply.js) ----------
    MIC = """(() => { window.__perm = 'granted'; window.__asked = 0; window.__sent = 0; window.__text = 'La version B.'; window.__tracks = [];
      navigator.permissions.query = async () => ({ get state() { return __perm; } });
      navigator.mediaDevices.getUserMedia = async () => { __asked++; const c = new AudioContext(), d = c.createMediaStreamDestination(), o = c.createOscillator(), g = c.createGain();
        o.type = 'sawtooth'; o.frequency.value = 140; g.gain.value = 0.0005; o.connect(g).connect(d); o.start(); await c.resume(); __tracks.push(d.stream.getTracks()[0]);
        window.__speak = (s) => { for (let t = 0; t < s; t += 0.1) g.gain.setValueAtTime(Math.round(t * 10) % 2 ? 0.3 : 0.12, c.currentTime + t); g.gain.setValueAtTime(0.0005, c.currentTime + s); };
        return d.stream; };
      const f = window.fetch;
      window.fetch = async (u, o) => { if (u === '/api/m/voice/dictate') { __sent++; if (__text === null) return f(u, o); return new Response(JSON.stringify({ text: __text, message: '[voice] ' + __text, fixes: [] })); }
        const r = await f(u, o); if (u !== '/api/state') return r; const d = await r.json(); d.voice = true; return new Response(JSON.stringify(d), { headers: r.headers }); }; })()"""
    LISTENS = "Maestro.modules.get('speak').reply.listening"
    READY = "!document.querySelector('.speak-listen').hidden && +document.querySelector('.speak-listen').style.getPropertyValue('--left') < 0.99"  # opening sound over: the wait has begun
    CLOSED = f"!{LISTENS} && !rec && mic.dataset.state === 'idle' && document.querySelector('.speak-listen').hidden && __tracks.every((t) => t.readyState === 'ended')"

    CARD = {"id": "cadre", "status": "open", "project": "demo", "label": "Cadre du menu", "question": "On garde le cadre ?", "date": "2026-12-20"}

    def asked(self, text="On garde le cadre du menu ?", env=None, card=None, voice=None, **settings):
        """Voice on, draft in the field, question about an open card said, microphone open."""
        b = self.voice_on(modules="speak,voice", settings=settings, env=env, **({"voice": voice} if voice else {}))
        self.loops = Path(self.d.w.tmp.name) / "loops.json"
        self.loops.write_text(json.dumps({"items": [{**self.CARD, **(card or {})}]}), encoding="utf-8")
        b.js(self.MIC)
        b.js("poll()")
        b.wait("D.voice === true", 10)
        b.js("msgEl.value = 'Brouillon'")
        self.d.add("n1", f"Texte. <!-- say? cadre: {text} -->")
        b.wait("__n === 1 && __on === 0", 15)
        return b

    def queued(self):
        """Texts waiting for the Producer (none runs here)."""
        f = Path(self.d.w.tmp.name) / "web" / "answer-queue.json"
        return [x["text"] for x in json.loads(f.read_text(encoding="utf-8"))["items"]] if f.exists() else []

    def speak_up(self, b, text, turn=1):
        """The microphone opens for the `turn`th time, somebody says `text`."""
        b.js(f"__text = {json.dumps(text)}")
        b.wait(f"__asked === {turn} && {self.LISTENS} && mic.dataset.state === 'rec'", 10)
        b.wait(self.READY, 5)
        b.js("__speak(1)")
        b.wait("!!document.querySelector('.speak-listen.heard')", 3)

    def test_question_opens_the_microphone_then_nobody_speaks(self):
        b = self.asked()
        b.wait(f"{self.LISTENS} && mic.dataset.state === 'rec' && !document.querySelector('.speak-listen').hidden", 5)
        t = time.time()
        b.wait(self.CLOSED, 8)
        self.assertTrue(2 < time.time() - t < 6)
        self.assertEqual(b.js("[__asked, __sent, msgEl.value, dpEl.hidden, document.getElementById('toast').textContent.includes('son'), __errs.length]"), [1, 0, "Brouillon", True, False, 0])

    def test_sign(self):
        """Both themes, listening then voice heard: inside the page, texts not cut, under the banner; reduced motion keeps the seconds."""
        for theme in ("dark", "light"):
            with self.subTest(theme):
                b = self.asked(speak_reply_wait=9)
                b.js(f"document.documentElement.dataset.theme = '{theme}'")
                b.wait(self.READY, 5)
                self.shot(f"ecoute-{theme}.png")
                box = """(() => { const r = (q) => document.querySelector(q).getBoundingClientRect(), s = r('.speak-listen'), a = r('.said'), t = document.querySelector('.speak-listen b');
                  return [s.top > 0 && s.bottom <= innerHeight, s.height > 60, a.bottom <= s.top, t.scrollWidth <= t.clientWidth, t.textContent, document.querySelector('.sl-n').offsetWidth > 0]; })()"""
                self.assertEqual(b.js(box), [True, True, True, True, "Je t'écoute", True])
                b.js("__speak(4)")
                b.wait("!!document.querySelector('.speak-listen.heard')", 3)
                self.shot(f"entendu-{theme}.png")
                self.assertEqual(b.js(box), [True, True, True, True, "Je t'entends", False])
                b.js("Maestro.modules.get('speak').reply.drop()")
                b.wait(self.CLOSED, 2)
                b.js("localStorage.removeItem('speak-voice')")
        b.page("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
        self.addCleanup(lambda: b.page("Emulation.setEmulatedMedia", features=[]))
        self.assertEqual(b.js("""(() => { const s = document.querySelector('.speak-listen'), c = (q) => getComputedStyle(s.querySelector(q)); s.hidden = false; s.classList.remove('heard');
          const r = [c('.sl-i').animationName, c('.sl-bar').display, c('.sl-n').display !== 'none']; s.hidden = true; return r; })()"""), ["none", "none", True])

    TALK = "Maestro.modules.get('speak').talk"

    def test_clear_answer_is_sent_without_a_window(self):
        b = self.asked()
        self.speak_up(b, "Oui.")
        b.wait(f"__n === 2 && !{self.TALK}.active", 10)
        self.assertEqual(self.v.texts[1:], ["Compris, c'est oui. Je transmets."])
        self.assertEqual(self.queued(), ["[voice] Décision en attente cadre (demo) : Oui\n[réponse à voix haute, note du bureau : question posée « On garde le cadre du menu ? », mots entendus « Oui. », envoyés sans relecture]"])
        self.assertEqual(b.js("[dpEl.hidden, msgEl.value, __asked, __errs.length, document.querySelector('.speak-listen').hidden]"), [True, "Brouillon", 1, 0, True])
        b.wait("(D.open_loops || []).some((l) => l.id === 'cadre' && l.answered_at) && !decItems().some((c) => !decSent(c.key))", 8)  # out of "To decide"

    def test_nuanced_answer_is_read_back_then_confirmed(self):
        b = self.asked()
        self.speak_up(b, "Oui, mais pas ce soir.")
        b.wait("__n === 3", 10)
        self.assertEqual(self.queued(), [])
        self.speak_up(b, "Oui.", 2)
        b.wait(f"__n === 4 && !{self.TALK}.active", 10)
        self.assertEqual(self.v.texts[1:], ["J'ai compris : Oui, mais pas ce soir.", "Je transmets, oui ou non ?", "Compris, je transmets."])
        self.assertIn("(demo) : Oui, mais pas ce soir.\n", self.queued()[0])

    def test_acknowledgement_cancelled(self):
        """Esc or a click while the desk says what it understood: nothing leaves."""
        for how in ("escape", "click"):
            with self.subTest(how):
                b = self.asked(voice=Voice(seconds=1.2))
                self.speak_up(b, "Oui.")
                b.wait("__n === 2 && __on === 1 && document.querySelector('.speak-listen.told b')?.textContent.startsWith('Compris')", 10)
                self.shot("accuse.png")
                if how == "escape":
                    b.page("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape")
                else:
                    self.click("#con-sub")
                b.wait(f"!{self.TALK}.active && __on === 0 && document.querySelector('.speak-listen').hidden", 2)
                time.sleep(2)
                self.assertEqual((self.queued(), b.js("__errs.length")), ([], 0))
                b.js("localStorage.removeItem('speak-voice')")

    def test_confirmation_without_an_answer_sends_nothing(self):
        b = self.asked()
        self.speak_up(b, "Demain matin.")
        b.wait(f"__asked === 2 && !{self.TALK}.active", 15)
        self.assertEqual(self.queued(), [])

    def test_send_after_a_voice_ends_the_answer(self):
        """The draft of the field stays there."""
        b = self.asked()
        self.speak_up(b, "Non.")
        b.js("document.getElementById('composer').requestSubmit()")
        b.wait(f"__n === 2 && !{self.TALK}.active", 10)
        self.assertEqual((b.js("[msgEl.value, pending.length]"), len(self.queued())), (["Brouillon", 0], 1))

    def test_noise_transcribed_to_nothing(self):
        """Real route of the module voice, behind a dictation service that hears no word: asked again once; an ordinary dictation says so."""
        class Deaf(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                body = json.dumps({"text": "[…]", "duration": 1.0, "seconds": 0.1, "applied": {}, "fixes": []}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        stt = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Deaf)
        threading.Thread(target=stt.serve_forever, daemon=True).start()
        self.addCleanup(stt.server_close)
        self.addCleanup(stt.shutdown)
        b = self.asked(env={"MAESTRO_STT_URL": f"http://127.0.0.1:{stt.server_port}"})
        b.js("""(() => { __text = null; window.__signs = []; const f = window.fetch;
          window.fetch = async (u, o) => { const r = await f(u, o); if (u === '/api/m/voice/dictate') __signs.push(r.status); return r; };
          window.toast = (t) => __signs.push(t); const b = window.beep; window.beep = (k) => { __signs.push(k); b(k); }; })()""")
        b.wait(f"{self.LISTENS} && mic.dataset.state === 'rec'", 5)
        b.wait(self.READY, 5)
        b.js("__speak(1)")
        b.wait(f"__signs.includes(422) && __asked === 2 && {self.LISTENS}", 10)
        self.assertEqual(b.js("[__signs, msgEl.value, dpEl.hidden]"), [[422], "Brouillon", True])
        self.assertEqual(self.v.texts[1:], ["Je n'ai pas compris. Peux-tu répéter ta réponse ?"])
        b.js(f"{self.TALK}.cancel(); __signs = []; micClick(consoleTarget)")
        b.wait("mic.dataset.state === 'rec'", 5)
        time.sleep(0.5)
        b.js("micClick(consoleTarget)")
        b.wait("__signs.length >= 4 && mic.dataset.state === 'idle'", 8)
        self.assertEqual(b.js("[__signs, dpEl.hidden]"), [["start", 422, "cancel", "Dictée : rien entendu"], True])

    def test_narrowed_to_the_phone_layout(self):
        """The microphone closes; the banner keeps its height, even with the sign still there."""
        for spoken in (False, True):
            with self.subTest(spoken=spoken):
                b = self.asked(speak_reply_wait=20)
                b.wait(f"{self.LISTENS} && mic.dataset.state === 'rec'", 5)
                if spoken:
                    b.wait(self.READY, 5)
                    b.js("__speak(5)")
                    b.wait("!!document.querySelector('.speak-listen.heard')", 3)
                b.screen(700, 950)
                b.wait(f"isPhone() && {self.LISTENS} === false && __tracks.every((t) => t.readyState === 'ended')", 3)
                b.wait(f"{self.CLOSED} && !{self.TALK}.active", 8)  # no voice on a phone: what was said is not sent
                self.assertEqual((b.js("[__sent, dpEl.hidden]"), self.queued()), ([int(spoken), True], []))
                b.wait("!!document.querySelector('.said:not([hidden])')", 5)
                h = b.js("(() => { const s = document.querySelector('.speak-listen'); s.hidden = false; const h = document.querySelector('.said').getBoundingClientRect().height; s.hidden = true; return h; })()")
                self.assertTrue(20 < h < 200, h)
                b.js("localStorage.removeItem('speak-voice')")

    def test_closed_by_escape_click_and_mic(self):
        for how in ("escape", "sign", "mic", "elsewhere", "typing"):
            with self.subTest(how):
                b = self.asked(speak_reply_wait=20)
                b.wait(f"{self.LISTENS} && mic.dataset.state === 'rec'", 5)
                if how in ("escape", "typing"):
                    k = "Escape" if how == "escape" else "a"
                    b.page("Input.dispatchKeyEvent", type="keyDown", key=k, code=k)
                else:
                    self.click({"sign": ".speak-listen button", "mic": "#mic", "elsewhere": "#con-sub"}[how])
                b.wait(self.CLOSED, 2)
                time.sleep(0.5)
                self.assertEqual(b.js(f"[{self.CLOSED}, __asked, __sent, msgEl.value]"), [True, 1, 0, "Brouillon"])
                b.js("localStorage.removeItem('speak-voice')")

    def test_microphone_not_opened(self):
        ask = "<!-- say? cadre: On garde le cadre ? -->"
        for why, js, text in (("information", "0", "<!-- say cadre: On garde le cadre ? -->"), ("no card", "0", "<!-- say? autre: On garde le cadre ? -->"),
                              ("permission", "__perm = 'prompt'", ask), ("off", "Maestro.modules.get('speak').reply.item.click()", ask),
                              ("typing", "setInterval(() => msgEl.dispatchEvent(new Event('input', { bubbles: true })), 500)", ask)):
            with self.subTest(why):
                b = self.voice_on(modules="speak,voice")
                self.addCleanup(lambda b=b: b.js("localStorage.removeItem('speak-reply')"))
                (Path(self.d.w.tmp.name) / "loops.json").write_text(json.dumps({"items": [self.CARD]}), encoding="utf-8")
                b.js(self.MIC)
                b.js("poll()")
                b.wait("D.voice === true", 10)
                b.js(js)
                self.d.add("n1", "Texte. " + text)
                b.wait("__n === 1 && __on === 0", 15)
                time.sleep(1.5)
                self.assertEqual(b.js(f"[__asked, {self.LISTENS}, {self.TALK}.active]"), [0, False, False])
                b.js("localStorage.removeItem('speak-voice')")

    def test_cut_announcement_opens_nothing(self):
        b = self.voice_on(modules="speak,voice", voice=Voice(seconds=20))
        (Path(self.d.w.tmp.name) / "loops.json").write_text(json.dumps({"items": [self.CARD]}), encoding="utf-8")
        b.js(self.MIC)
        b.js("poll()")
        b.wait("D.voice === true", 10)
        self.d.add("n1", "Texte. <!-- say? cadre: On garde le cadre ? -->")
        b.wait("__on === 1", 15)
        self.click("#speak-voice")
        time.sleep(1.5)
        self.assertEqual(b.js("[__on, __asked]"), [0, 0])

    def test_voice_service_down(self):
        b = self.voice_on(voice=f"http://127.0.0.1:{tl.free_port()}")
        self.d.add("n1", "Texte. <!-- say: Phrase. -->")
        time.sleep(5)
        self.assertEqual(b.js(f"[__errs.length, {self.SP}.announcing, __n]"), [0, False, 0])

    def test_no_voice_on_phone_or_read_only(self):
        b = self.open()
        self.addCleanup(lambda: b.js("localStorage.removeItem('speak-voice')"))
        b.js("localStorage.setItem('speak-voice', '1')")
        for path, w, h, mobile in (("/", 390, 844, True), ("/?readonly=1", 1500, 950, False)):
            b.screen(w, h, mobile=mobile)
            b.goto(self.d.base + path)
            b.wait(f"Maestro.modules.ready && !!{BTN}", 20)
            self.d.add("p" + str(w), "Texte. <!-- say: Phrase. -->")
            time.sleep(4)
            self.assertEqual((self.v.texts, b.js(f"[{self.SB}.hidden, document.querySelector('.speak-hint').hidden, {self.SP}.ctx]")), ([], [True, True, None]), path)

    def test_module_off(self):
        b = self.open(modules="none")
        self.assertEqual(b.js("document.querySelectorAll('.msg-act').length"), 0)


if __name__ == "__main__":
    unittest.main()
