"""Speaking speed of the module `speak` (modules/speak/speak_serve.py): duration, pitch, no click, same sound whatever the
pieces; program in front of a fake engine (stop, sentence cut, engine gone, start). No real voice, no model.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_speak_speed"""
import http.client
import json
import math
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse
from array import array
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "modules/speak"))
import speak_serve  # noqa: E402

RATE = 24000
SERVE = str(ROOT / "modules/speak/speak_serve.py")


def voice(seconds, pitch=110, level=6000):
    """A vowel: harmonics of one pitch."""
    return array("h", (int(level * sum(math.sin(2 * math.pi * pitch * k * i / RATE) / k for k in range(1, 9))) for i in range(int(seconds * RATE))))


def header(channels=1):
    size = 2_000_000_000
    return (b"RIFF" + struct.pack("<I", 36 + size) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, channels, RATE, RATE * 2 * channels, 2 * channels, 16)
            + b"data" + struct.pack("<I", size))


def played(speed, sound, piece=3840):
    s = speak_serve.Stretch(RATE, speed)
    raw = sound.tobytes()
    return array("h", b"".join(s.feed(raw[i:i + piece]) for i in range(0, len(raw), piece)) + s.flush())


def power(x, hz):
    return math.hypot(sum(v * math.cos(2 * math.pi * hz * i / RATE) for i, v in enumerate(x)),
                      sum(v * math.sin(2 * math.pi * hz * i / RATE) for i, v in enumerate(x))) / len(x)


class Setting(unittest.TestCase):
    def test_values(self):
        for value, speed in ((None, 1), ("", 1), ("1.0", 1), ("1", 1), (" 1.07 ", 1.07), ("0.8", .8), ("1.5", 1.5)):
            self.assertEqual(speak_serve.speed_of(value), (speed, None), value)
        for value in ("1,05", "fast", "nan", "inf", "-1", "0", "0.79", "1.51", "107%"):
            speed, warning = speak_serve.speed_of(value)
            self.assertEqual(speed, 1, value)
            self.assertIn(value, warning)

    def test_normal_speed_is_the_engine_alone(self):
        """1.0, nothing or a wrong value: this program becomes the engine, command unchanged."""
        for value, warned in (("1.0", 0), ("", 0), ("quick", 1)):
            with mock.patch.dict(os.environ, SPEAK_SPEED=value), mock.patch.object(speak_serve, "warn") as warn, \
                    mock.patch.object(os, "execv", side_effect=SystemExit) as execv, self.assertRaises(SystemExit):
                speak_serve.main(["/x/engine", "serve", "--port", "8742"])
            execv.assert_called_once_with("/x/engine", ["/x/engine", "serve", "--port", "8742"])
            self.assertEqual(warn.call_count, warned, value)

    @unittest.skipIf(os.name == "nt", "Linux only")
    def test_warning_goes_to_the_journal(self):
        import syslog
        with mock.patch.object(syslog, "syslog") as said:
            speak_serve.warn("text")
        said.assert_called_once_with(syslog.LOG_WARNING, "text")


class Sound(unittest.TestCase):
    def test_duration_and_pitch(self):
        x = voice(2)
        for speed in (.8, .9, 1.05, 1.1, 1.25, 1.5):
            y = played(speed, x)
            self.assertAlmostEqual(len(y) / RATE, 2 / speed, delta=.03, msg=speed)
            part = y[RATE // 4:RATE // 4 + RATE // 2]
            at = {hz: power(part, hz) for hz in (99, 110, 110 * speed)}
            self.assertGreater(at[110], 2500, speed)  # same pitch, same level (3000)
            self.assertLess(at[110 * speed], at[110] / 5, speed)

    def test_no_click(self):
        x = voice(1)
        most = max(abs(a - b) for a, b in zip(x, x[1:]))
        for speed in (.9, 1.07, 1.3):
            y = played(speed, x)
            self.assertLessEqual(max(abs(a - b) for a, b in zip(y, y[1:])), most * 1.1, speed)

    def test_pieces_do_not_matter(self):
        x = voice(.5)
        for speed in (.9, 1.1):
            whole = played(speed, x, 10 ** 9)
            for piece in (777, 4096):  # odd: a sample cut in two
                self.assertEqual(played(speed, x, piece), whole)

    def test_short_silent_empty(self):
        self.assertEqual(played(1.1, voice(.005)), voice(.005))
        self.assertEqual(len(played(1.1, array("h"))), 0)
        silence = played(1.1, array("h", bytes(RATE * 2)))
        self.assertFalse(any(silence))
        self.assertAlmostEqual(len(silence) / RATE, 1 / 1.1, delta=.03)

    def test_header(self):
        raw, x = header(), voice(.3)
        s = speak_serve.Sound(1.1)
        out = b"".join(s.feed(bytes([b])) for b in raw + x.tobytes()) + s.flush()
        self.assertEqual((out[:44], out[44:]), (raw, played(1.1, x).tobytes()))
        stereo = header(2) + b"abcdefgh"  # not understood: left as it is
        s = speak_serve.Sound(1.1)
        self.assertEqual(s.feed(stereo[:30]) + s.feed(stereo[30:]) + s.feed(b"ij") + s.flush(), stereo + b"ij")


# Fake engine: says what it was asked and how it ended in the file $SEEN
ENGINE = f"""#!{sys.executable}
import http.server, json, os, sys, time
sys.path[:0] = {[str(ROOT / "tests"), str(ROOT / "modules/speak")]!r}
from test_speak_speed import header, voice
def seen(**kw):
    with open(os.environ["SEEN"], "a") as f:
        f.write(json.dumps(kw) + "\\n")
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def do_POST(self):
        self.close_connection = True
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        seen(body=body, kind=self.headers["Content-Type"])
        if "die" in body:
            os._exit(3)
        if "refused" in body:
            self.send_response(422); self.send_header("Content-Length", "0"); self.end_headers()
            return
        self.send_response(200); self.send_header("Transfer-Encoding", "chunked"); self.end_headers()
        piece = lambda b: self.wfile.write(b"%x\\r\\n%s\\r\\n" % (len(b), b))
        x, n = voice(.1).tobytes(), 0
        try:
            piece(header())
            for n in range(200 if "long" in body else 10):
                piece(x)
                if "long" in body: time.sleep(.05)
                if "cut" in body and n == 5: return
            piece(b"")
        except OSError:
            seen(left=n)
print("Phrasesentinelle", flush=True); print("Phrasesentinelle", file=sys.stderr, flush=True)
seen(args=sys.argv[1:], pid=os.getpid())
time.sleep(.5)
http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), H).serve_forever()
"""


@unittest.skipIf(os.name == "nt", "Linux only")
class Program(unittest.TestCase):
    def start(self, speed="1.1"):
        tmp = tempfile.TemporaryDirectory(prefix="speak-speed-")
        self.addCleanup(tmp.cleanup)
        self.seen, engine = Path(tmp.name, "seen"), Path(tmp.name, "engine")
        engine.write_text(ENGINE)
        engine.chmod(0o755)
        self.port = speak_serve.free_port()
        self.p = subprocess.Popen([sys.executable, SERVE, str(engine), "serve", "--port", str(self.port), "--quantize"],
                                  env={**os.environ, "SPEAK_SPEED": speed, "SEEN": str(self.seen)}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(self.p.stdout.close)
        self.addCleanup(self.p.wait)
        self.addCleanup(self.p.terminate)
        self.wait(self.opened)

    def opened(self):
        try:
            socket.create_connection(("127.0.0.1", self.port), 1).close()
            return True
        except OSError:
            return False

    def wait(self, cond, secs=15):
        end = time.time() + secs
        while not cond():
            self.assertLess(time.time(), end, "not reached")
            time.sleep(.03)

    def lines(self):
        return [json.loads(x) for x in self.seen.read_text().splitlines()]

    def ask(self, text, path="/tts"):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        self.addCleanup(c.close)
        c.request("POST", path, urllib.parse.urlencode({"text": text}), {"Content-Type": "application/x-www-form-urlencoded"})
        return c.getresponse()

    def test_sentence(self):
        self.start()
        first = self.lines()[0]["args"]
        self.assertEqual((first[:2], first[3:]), (["serve", "--port"], ["--quantize"]))
        self.assertNotEqual(first[2], str(self.port))
        r = self.ask("Une phrase.")
        data = r.read()
        self.assertEqual((r.status, data[:44]), (200, header()))
        self.assertAlmostEqual((len(data) - 44) / 2 / RATE, 1 / 1.1, delta=.03)
        self.assertEqual(self.lines()[1], {"body": "text=Une+phrase.", "kind": "application/x-www-form-urlencoded"})
        self.assertEqual(self.ask("refused").status, 422)
        self.assertEqual(self.ask("x", "/other").status, 404)
        self.p.terminate()
        self.assertEqual((self.p.wait(10), self.p.stdout.read()), (0, b""))  # nothing of what the engine writes
        pid = self.lines()[0]["pid"]
        self.wait(lambda: not Path(f"/proc/{pid}").exists() or ") Z " in Path(f"/proc/{pid}/stat").read_text())

    def test_client_gone_stops_the_engine(self):
        self.start()
        r = self.ask("long")
        self.assertTrue(r.read1(16384))  # sound before the end of the sentence
        r.close()
        self.wait(lambda: "left" in self.lines()[-1], 5)

    def test_sentence_cut_is_an_error(self):
        self.start()
        with self.assertRaises(http.client.HTTPException):
            self.ask("cut").read()

    def test_engine_gone(self):
        """The unit starts everything again (Restart=always)."""
        self.start()
        try:
            self.assertEqual(self.ask("die").status, 502)
        except http.client.RemoteDisconnected:  # this program was quicker to end than to answer
            pass
        self.assertEqual(self.p.wait(10), 1)

    def test_normal_speed(self):
        self.start("1.0")
        self.assertEqual(self.lines()[0], {"args": ["serve", "--port", str(self.port), "--quantize"], "pid": self.p.pid})
        self.assertEqual(len(self.ask("Une phrase.").read()), 44 + 2 * RATE)

    def test_through_the_desk_side(self):
        """web.synthesise unchanged: whole sentence, sentence cut, reading stopped."""
        self.start()
        code = f"""
import io, socket, sys, threading, time, wave
sys.path[:0] = [{str(ROOT / "modules/speak")!r}]
import web
a, b = socket.socketpair()
with wave.open(io.BytesIO(web.synthesise("Une phrase.", "lecture-0001", a))) as w:
    print(round(w.getnframes() / w.getframerate(), 1), w.getframerate())
try:
    web.synthesise("cut", "lecture-0002", a)
except web.SpeakError as e:
    print(e.code)
threading.Timer(.5, b.close).start()
try:
    web.synthesise("long", "lecture-0003", a)
except web.Stopped:
    print("stopped")
"""
        r = subprocess.run([sys.executable, "-c", code], env={**os.environ, "MAESTRO_SPEAK_URL": f"http://127.0.0.1:{self.port}"},
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.split(), ["0.9", str(RATE), "503", "stopped"], r.stderr)
        self.wait(lambda: "left" in self.lines()[-1], 5)


if __name__ == "__main__":
    unittest.main()
