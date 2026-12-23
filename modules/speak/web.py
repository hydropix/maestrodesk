"""Module speak, desk side: "Listen" on the Producer's replies, read by the local voice service (maestro-speak).

The page only names a message and a sentence number: the text is read from the Producer's transcript, prepared here
(speak_text.py) and sent to a loopback address, nowhere else. It is never written nor logged: errors carry no text.
  POST /api/m/speak/plan {item}          -> {n, first, cut}: number of sentences, those of the first paragraph
  POST /api/m/speak/say {item, n, play}  -> WAV of sentence n; play = id of the reading, chosen by the page
  POST /api/m/speak/stop {play}          -> ends the reading: the voice service stops computing at once
"""
import collections
import functools
import http.client
import io
import json
import os
import re
import select
import socket
import struct
import sys
import threading
import urllib.parse
import wave

import speak_text
_DISPATCH = os.environ.get("DISPATCH_CODE") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "dispatch")
if _DISPATCH not in sys.path:
    sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

app = None  # web/app.py (live view of its globals), set by register()
URL = os.environ.get("MAESTRO_SPEAK_URL") or "http://127.0.0.1:8742"
LOOPBACK = ("127.0.0.1", "localhost", "::1")
TIMEOUT = 20           # s without a byte from the voice service
MAX_SECONDS = 60       # sound kept for one sentence (160 characters: about 12 s)
SLOTS = threading.BoundedSemaphore(2)  # sentences asked at the same time, all browsers together (the service does one at a time)
SLOT_WAIT = 2          # s: a reading just stopped frees its place
PLAY = re.compile(r"[\w-]{8,40}", re.ASCII)

LOCK = threading.Lock()
RUNNING = {}           # play -> socket to the voice service (None before the connection)
STOPPED = collections.deque(maxlen=100)  # plays stopped: a sentence that arrives late is refused


class SpeakError(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


class Stopped(Exception):
    pass


def stopped(play):
    with LOCK:
        return play in STOPPED


def service():
    """(host, port) of the voice service: loopback only, the text must not leave the machine."""
    try:
        u = urllib.parse.urlsplit(URL)
        host, port = u.hostname, u.port or 80
    except ValueError:
        host = port = None
    if host not in LOOPBACK or u.scheme != "http":
        raise SpeakError(503, i18n.t("m_speak.adresse"))
    return host, port


@functools.lru_cache(maxsize=4)  # in memory only: the sentences of a reading come one request after the other
def _plan(text, lang, words):
    return speak_text.plan(text, lang, dict(words))


def plan_of(item):
    """Sentences of a Producer message of the transcript."""
    row = next((x for x in app.TRANSCRIPT.snapshot()["items"] if x.get("id") == item and x.get("k") == "maestro"), None)
    if row is None:
        raise SpeakError(404, i18n.t("m_speak.message_introuvable"))
    get = app.dispatch.settings.get
    try:
        words = speak_text.words_of(get("speak_words"))
    except ValueError:  # not a JSON object: read without it
        words = {}
    try:
        return _plan(row.get("text") or "", str(get("speak_lang")).lower(), tuple(words.items()))
    except ValueError:
        raise SpeakError(503, i18n.t("m_speak.langue")) from None


def plan(data, handler):
    p = plan_of(str(data.get("item") or ""))
    return {"n": len(p["sentences"]), "first": p["first"], "cut": p["cut"]}


def gone(sock):
    """True when the browser closed its request."""
    try:
        return bool(select.select([sock], [], [], 0)[0]) and sock.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True


def pcm_of(data):
    """(rate, samples s16le mono) of the start of a WAV whose header does not know its length; None: header not whole."""
    at, rate = 12, 0
    while len(data) >= at + 8:
        name, size = data[at:at + 4], struct.unpack_from("<I", data, at + 4)[0]
        if name == b"data":
            return rate, data[at + 8:]
        if name == b"fmt " and len(data) >= at + 24:
            kind, channels, rate, _, _, bits = struct.unpack_from("<HHIIHH", data, at + 8)
            if (kind, channels, bits) != (1, 1, 16) or not 8000 <= rate <= 96000:
                raise SpeakError(503, i18n.t("m_speak.erreur"))
        at += 8 + size
    return None


def synthesise(text, play, client):
    """WAV of a sentence. Stops the service (connection closed) when the reading is stopped or the browser is gone."""
    host, port = service()
    conn = http.client.HTTPConnection(host, port, timeout=TIMEOUT)
    try:
        conn.connect()
        sock = conn.sock  # http.client forgets it once the answer starts
        with LOCK:
            if play in STOPPED:
                raise Stopped
            RUNNING[play] = sock
        conn.request("POST", "/tts", urllib.parse.urlencode({"text": text}),
                     {"Content-Type": "application/x-www-form-urlencoded", "Connection": "close"})
        res = conn.getresponse()
        try:
            if res.status != 200:
                raise SpeakError(503, i18n.t("m_speak.erreur"))
            data, limit = bytearray(), None
            while limit is None or len(data) < limit:
                chunk = res.read1(16384)
                if not chunk:
                    break
                data += chunk
                if stopped(play) or gone(client):
                    raise Stopped
                if limit is None and (head := pcm_of(data)):
                    limit = MAX_SECONDS * head[0] * 2
        finally:
            res.close()
    except (OSError, http.client.HTTPException) as e:
        if stopped(play):
            raise Stopped from None
        raise SpeakError(503, i18n.t("m_speak.arrete") if isinstance(e, ConnectionRefusedError) else i18n.t("m_speak.erreur")) from None
    finally:
        with LOCK:
            RUNNING.pop(play, None)
        conn.close()
    if stopped(play):  # the read may end quietly when the connection is cut
        raise Stopped
    rate, pcm = pcm_of(data) or (0, b"")
    pcm = bytes(pcm[:len(pcm) & ~1])
    if not pcm:
        raise SpeakError(503, i18n.t("m_speak.erreur"))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return out.getvalue()


def _say(handler):
    try:
        length = int(handler.headers.get("Content-Length", "0"))
        data = json.loads(handler.rfile.read(length)) if 0 < length <= 1000 else None
        item, n, play = data["item"], data["n"], data["play"]
        if not (isinstance(item, str) and type(n) is int and n >= 0 and isinstance(play, str) and PLAY.fullmatch(play)):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise SpeakError(400, i18n.t("m_speak.demande")) from None
    said = plan_of(item)["sentences"]
    if n >= len(said):
        raise SpeakError(404, i18n.t("m_speak.message_introuvable"))
    if not SLOTS.acquire(timeout=SLOT_WAIT):
        raise SpeakError(429, i18n.t("m_speak.occupe"))
    try:
        return synthesise(said[n], play, handler.connection)
    finally:
        SLOTS.release()


def say(handler):
    try:
        try:
            body = _say(handler)
        except SpeakError as e:
            return handler._json(e.code, {"error": str(e)})
        except Stopped:
            return handler._json(410, {"error": i18n.t("m_speak.arretee")})
        handler._headers(200, "audio/wav", len(body))
        handler.wfile.write(body)
    except ConnectionError:  # the browser left
        handler.close_connection = True


def stop(data, handler):
    play = data.get("play")
    if not isinstance(play, str) or not PLAY.fullmatch(play):
        raise SpeakError(400, i18n.t("m_speak.demande"))
    with LOCK:
        STOPPED.append(play)
        sock = RUNNING.get(play)
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)  # wakes the thread that reads it; the service sees its client leave
            except OSError:
                pass
    return {"ok": True}


def register(api):
    global app
    app = api.app
    api.route("POST", "/api/m/speak/plan", plan, max_body=1000)
    api.route("POST", "/api/m/speak/say", say, raw=True)
    api.route("POST", "/api/m/speak/stop", stop, max_body=1000)
