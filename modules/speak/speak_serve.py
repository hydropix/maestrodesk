"""Starts the voice engine of maestro-speak, with the speaking speed SPEAK_SPEED (README.md, "Speed").

    speak_serve.py <engine command, with --port N>

The engine has no speed setting. At 1.0 (default) this program replaces itself with the engine, given command unchanged.
At another speed the engine listens on a free loopback port, and this program listens on N: it passes POST /tts on and
shortens (or lengthens) the sound while it streams, without changing its pitch. No text is logged.

`--config auto` and `--default-voice auto` are replaced by the model and the voice of the language (voice_lang.py).
"""
import http.client
import http.server
import math
import operator
import os
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from array import array

SLOWEST, FASTEST = 0.8, 1.5
HOST = "127.0.0.1"
MAX_BODY = 65536
TIMEOUT = 60  # s without a byte from the engine


def speed_of(value):
    """(speed, warning or None). Anything but a number between SLOWEST and FASTEST: 1.0."""
    value = (value or "").strip()
    if not value:
        return 1.0, None
    try:
        speed = float(value)
    except ValueError:
        speed = math.nan
    if SLOWEST <= speed <= FASTEST:  # false for nan
        return speed, None
    return 1.0, f"SPEAK_SPEED={value[:20]!r} ignored, 1.0 used: expected a number from {SLOWEST} to {FASTEST}, such as 1.05"


def warn(text):
    """To the journal: the output of the unit is discarded, because the engine writes sentences in it."""
    import syslog  # not on Windows
    syslog.openlog("maestro-speak")
    syslog.syslog(syslog.LOG_WARNING, text)


class Stretch:
    """Speed of a voice, s16le mono, piece by piece. The sound is copied as it is; each time enough has to be skipped (or
    said again), the jump is the length after which the sound repeats itself best (a period of the voice), under a short
    crossfade. So the pitch does not move."""

    def __init__(self, rate, speed):
        self.extra = speed - 1
        self.low, self.high = rate // 400, rate // 60  # shortest and longest jump: 2.5 to 16.7 ms
        self.fade = rate * 12 // 1000
        self.step = rate // 100
        self.due = rate * 4 // 1000                    # samples owed before a jump
        self.x, self.pos, self.owed, self.half = array("h"), 0, 0.0, b""

    def feed(self, data):
        data = self.half + data
        whole = len(data) & ~1
        self.half = data[whole:]
        self.x.frombytes(data[:whole])
        out, x = array("h"), self.x
        while True:
            back = self.owed < 0
            if abs(self.owed) >= self.due and not (back and self.pos < self.high):
                if len(x) < self.pos + self.fade + (0 if back else self.high):
                    break
                lag = self.jump(-1 if back else 1)
                a, b, n = self.pos, self.pos + lag, self.fade
                out.extend((x[a + i] * (n - i) + x[b + i] * i) // n for i in range(n))
                self.pos = b + n
                self.owed += n * self.extra - lag
            else:
                if len(x) < self.pos + self.step:
                    break
                out.extend(x[self.pos:self.pos + self.step])
                self.pos += self.step
                self.owed += self.step * self.extra
        old = self.pos - self.high
        if old > 0:
            del x[:old]
            self.pos -= old
        return out.tobytes()

    def jump(self, sign):
        """Jump (samples, signed) after which the sound looks most like what comes now."""
        def best(lags, every):
            a = self.x[self.pos:self.pos + self.fade:every]

            def likeness(lag):
                b = self.x[self.pos + lag:self.pos + lag + self.fade:every]
                return sum(map(operator.mul, a, b)) / math.sqrt(sum(map(operator.mul, b, b)) or 1)
            return max(lags, key=likeness)
        near = best(range(sign * self.low, sign * self.high, sign * 4), 4)
        return best([n for n in range(near - 3, near + 4) if self.low <= n * sign <= self.high], 1)

    def flush(self):
        """What is left, unchanged: a few hundredths of a second."""
        out = self.x[self.pos:].tobytes()
        self.x, self.pos = array("h"), 0
        return out


class Sound:
    """WAV stream of the engine at another speed. Header kept (the engine does not write the real length in it)."""

    def __init__(self, speed):
        self.speed, self.head, self.stretch, self.asis = speed, b"", None, False

    def feed(self, data):
        if self.stretch:
            return self.stretch.feed(data)
        if self.asis:
            return data
        self.head += data
        at, rate = 12, 0
        while len(self.head) >= at + 8:
            name, size = self.head[at:at + 4], struct.unpack_from("<I", self.head, at + 4)[0]
            if name == b"data":
                head, rest = self.head[:at + 8], self.head[at + 8:]
                if not rate:  # not s16 mono: left as it is
                    self.asis = True
                    return head + rest
                self.stretch = Stretch(rate, self.speed)
                return head + self.stretch.feed(rest)
            if name == b"fmt ":
                if len(self.head) < at + 24:
                    break
                kind, channels, hz, _, _, bits = struct.unpack_from("<HHIIHH", self.head, at + 8)
                rate = hz if (kind, channels, bits) == (1, 1, 16) and 8000 <= hz <= 96000 else 0
            at += 8 + size
        return b""

    def flush(self):
        return self.stretch.flush() if self.stretch else b"" if self.asis else self.head


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = TIMEOUT

    def log_message(self, *a):
        pass

    def plain(self, code):
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()

    def piece(self, data):
        if data:
            self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))

    def do_POST(self):
        self.close_connection = True
        length = self.headers.get("Content-Length") or ""
        if self.path != "/tts" or not length.isdecimal() or int(length) > MAX_BODY:
            return self.plain(404 if self.path != "/tts" else 400)
        conn, res, begun = http.client.HTTPConnection(HOST, self.server.engine_port, timeout=TIMEOUT), None, False
        try:
            conn.request("POST", "/tts", self.rfile.read(int(length)),
                         {"Content-Type": self.headers.get("Content-Type") or "", "Connection": "close"})
            res = conn.getresponse()
            if res.status != 200:
                return self.plain(res.status)
            begun = True
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()
            sound = Sound(self.server.speed)
            while data := res.read1(16384):
                self.piece(sound.feed(data))
            self.piece(sound.flush())
            self.wfile.write(b"0\r\n\r\n")
        except (OSError, http.client.HTTPException):
            # Client gone, or engine cut: no last piece, so that a sentence cut short is not taken for a whole one
            if not begun:
                try:
                    self.plain(502)
                except OSError:
                    pass
        finally:  # closed at once: the engine stops computing
            if res:
                res.close()
            conn.close()


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, engine_port, speed):
        self.engine_port, self.speed = engine_port, speed
        super().__init__((HOST, port), Handler)

    def handle_error(self, request, client_address):
        pass


def free_port():
    with socket.socket() as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def chosen(command):
    """The command with the files of the language in place of "auto"."""
    if "auto" not in command:
        return command
    import voice_lang
    files = dict(zip(("--config", "--default-voice"), voice_lang.start()))
    return [files.get(before, x) if x == "auto" else x for before, x in zip(["", *command], command)]


def main(command):
    command = chosen(command)
    speed, warning = speed_of(os.environ.get("SPEAK_SPEED"))
    if warning:
        warn(warning)
    if speed == 1:
        os.execv(command[0], command)
    at = command.index("--port") + 1
    port, inner = int(command[at]), free_port()
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
    engine = subprocess.Popen([*command[:at], str(inner), *command[at + 1:]], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        while engine.poll() is None:  # port N opens once the engine is ready, as without this program
            try:
                socket.create_connection((HOST, inner), 1).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            return 1
        threading.Thread(target=Server(port, inner, speed).serve_forever, daemon=True).start()
        engine.wait()
        return 1  # restarted by systemd
    finally:
        if engine.poll() is None:
            engine.terminate()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: speak_serve.py <engine command, with --port N>")
    sys.exit(main(sys.argv[1:]))
