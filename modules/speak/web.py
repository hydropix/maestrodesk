"""Module speak, desk side: "Listen" on the Producer's replies and short announcements (announce.py), read by the local
voice service (maestro-speak).

To read, the page only names a message and a sentence number (the only text it sends is the words heard, `hear`, which may
be read back): the text comes from the Producer's transcript, prepared here
(speak_text.py) and sent to a loopback address, nowhere else. It is never written nor logged: errors carry no text.
  POST /api/m/speak/plan {item}          -> {n, first, cut}: number of sentences, those of the first paragraph
  POST /api/m/speak/say {item, n, play}  -> WAV of sentence n; play = id of the reading, chosen by the page
  POST /api/m/speak/stop {play}          -> ends the reading: the voice service stops computing at once
  POST /api/m/speak/announce {id, screen, play} -> WAV of an announcement, given once; 410: not (or no longer) for this screen.
                                          Header X-Maestro-Reply when it is a question to answer out loud (reply.md)
  POST /api/m/speak/hear {talk, text, fixes} -> words heard, "" = none understood: {step, act: ask|send|end, lines, text}
  POST /api/m/speak/talk {talk, step, n, play} -> WAV of sentence n of that step
  POST /api/m/speak/answer {talk, step}  -> acknowledgement heard to its end: {sent: true}, or the step that says why nothing left
  POST /api/m/speak/leave {screen}       -> page closed: the next announcement does not wait for it
  POST /api/m/speak/seen {id}            -> announcement looked at or closed: no longer shown on any screen
  /api/state `speak`: {id, screen} of the announcement to say now and the only screen that may ask for it, else null
  /api/state `speak_said`: [{id, at, text, refs: [{kind, id}]}], announcements said and not looked at yet (screen.md)
"""
import collections
import datetime as dt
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
import time
import urllib.parse
import wave

import announce
import converse
import speak_text
import understand
import voice_lang
import watch
_DISPATCH = os.environ.get("DISPATCH_CODE") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "dispatch")
if _DISPATCH not in sys.path:
    sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402
import loops_reminder  # noqa: E402  (quiet hours of the notifications)
import voice_cards  # noqa: E402

app = None  # web/app.py (live view of its globals), set by register()
URL = os.environ.get("MAESTRO_SPEAK_URL") or "http://127.0.0.1:8742"
LOOPBACK = ("127.0.0.1", "localhost", "::1")
TIMEOUT = 20           # s without a byte from the voice service
MAX_SECONDS = 60       # sound kept for one sentence (160 characters: about 12 s)
SLOTS = threading.BoundedSemaphore(2)  # sentences asked at the same time, all browsers together (the service does one at a time)
SLOT_WAIT = 2          # s: a reading just stopped frees its place
QUIET_HOURS = os.environ.get("MAESTRO_QUIET_HOURS", "22-8")  # same variable as the notifications
SAID = 160             # characters said for one announcement
EVERY = float(os.environ.get("MAESTRO_SPEAK_EVERY", "5"))            # s between two looks at the tasks, the registry and the PCs
HOLD = float(os.environ.get("MAESTRO_SPEAK_HOLD", str(watch.HOLD)))  # tests
TASKS = 80             # most recent tasks looked at, plus the older ones still under way
METRICS_FRESH = 180    # s: older readings of the PCs say nothing
RECENT = 30            # messages of the thread looked at for an announcement
REPLY = "X-Maestro-Reply"  # "<wait>;<pause>;<talk>": to answer out loud, seconds the microphone waits for a voice, then for its end, dialogue
HEAR_MAX = 60_000     # bytes of the words heard and their fixes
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
    return prepare(row.get("text") or "")


def words_for(lang):
    """Pronunciations of a language (setting speak_words)."""
    try:
        return speak_text.words_of(app.dispatch.settings.get("speak_words"), lang)
    except ValueError:  # not a JSON object: read without it
        return {}


def prepare(text):
    lang = voice_lang.language()
    if voice_lang.missing(lang):  # the voice of another language would read it
        raise SpeakError(503, i18n.t("m_speak.langue"))
    try:
        return _plan(text, lang, tuple(words_for(lang).items()))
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


def body_of(handler):
    length = int(handler.headers.get("Content-Length", "0"))
    return json.loads(handler.rfile.read(length)) if 0 < length <= 1000 else None


def _say(handler):
    try:
        data = body_of(handler)
        item, n, play = data["item"], data["n"], data["play"]
        if not (isinstance(item, str) and type(n) is int and n >= 0 and isinstance(play, str) and PLAY.fullmatch(play)):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise SpeakError(400, i18n.t("m_speak.demande")) from None
    said = plan_of(item)["sentences"]
    if n >= len(said):
        raise SpeakError(404, i18n.t("m_speak.message_introuvable"))
    return in_turn(said[n], play, handler)


def in_turn(text, play, handler):
    if not SLOTS.acquire(timeout=SLOT_WAIT):
        raise SpeakError(429, i18n.t("m_speak.occupe"))
    try:
        return synthesise(text, play, handler.connection)
    finally:
        SLOTS.release()


def chosen():
    """Announcements written by the Producer: `<!-- say: … -->` in its last messages (web/app.py `split_say`)."""
    out = []
    for x in app.TRANSCRIPT.snapshot()["items"][-RECENT:]:
        said = x.get("say") if x.get("k") == "maestro" else None
        try:
            out.append({"id": x["id"], "at": dt.datetime.fromisoformat(said["at"].replace("Z", "+00:00")).timestamp(), "text": said["text"], "about": said.get("about") or [], "ask": said.get("ask") is True})
        except (TypeError, KeyError, AttributeError, ValueError):  # no sentence, or no date
            continue
    return out


def quiet(now):
    try:
        return loops_reminder.quiet(time.localtime(now).tm_hour, QUIET_HOURS)
    except ValueError:  # unreadable setting: as for the notifications, no quiet hours
        return False


def text_of(key, *args):
    """Text said by the desk: in the language of the voice, not of the page."""
    return i18n.t_in(voice_lang.language(), key, *args)


WATCH = watch.Watch(HOLD)
ANNOUNCER = announce.Announcer([chosen], quiet, desk=WATCH, compose=lambda events: watch.compose(events, text_of))


# ---------- what the desk sees by itself (watch.py) ----------
class Reader:
    """Snapshot for watch.Watch. Reads only; what cannot be read keeps its previous value (a file being written must not look like
    a change). A finished task is read again only when its files change."""
    CHAIN = re.compile(r"\s*(?:task|loop|all\s+idle|hours|days|session)\b", re.I)
    ONLINE = re.compile(r"\s*online\s+(\S+)\s*", re.I)

    def __init__(self):
        self.rows, self.items, self.subs, self.online = {}, [], {}, {}

    def row(self, d):
        core = app.dispatch
        sig = app._sig(d)
        old = self.rows.get(d.name)
        if old and old[0] == sig and old[1]["state"] not in ("running", "queued"):
            return old[1]
        meta, st = core.read_meta(d), core.state_of(d)
        began = time.mktime(time.strptime(meta["started"], "%Y-%m-%d %H:%M:%S"))
        try:
            ended = (d / "exit").stat().st_mtime
        except OSError:
            ended = None
        q, gone = meta.get("from_queue"), meta.get("unreachable")
        gone = gone if isinstance(gone, dict) else {}
        row = {"id": meta["task_id"], "state": st, "title": app.task_title(d, meta), "project": meta["project"], "machine": meta["machine"],
               "ended": ended, "started": began, "duration": (ended or time.time()) - began, "parent": meta.get("parent"),
               "session": meta.get("session_id"), "order": f"{meta['started']} {d.name}",  # never the name alone: no year
               "dismissed": bool(meta.get("dismissed")), "resumed": gone.get("resumed"),
               "lost": st in ("failed", "interrupted") and bool(gone) and not gone.get("back") and not gone.get("resumed"),
               "blocked": ((core.blocked_of(d, st) or {}).get("since") if st == "running" else None),
               "queue": {"wait": q.get("wait"), "waited": q.get("waited_s")} if isinstance(q, dict) else None,
               "unread": not meta.get("seen"),
               "question": core.question_of((core.read_output(d) or {}).get("result")) if st == "needs_input" else ""}
        self.rows[d.name] = (sig, row)
        return row

    def tasks(self):
        dirs = app.task_dirs()
        active = {n for n, (_, r) in self.rows.items() if r["state"] in ("running", "queued")}
        kept, rows = {}, []
        for i, d in enumerate(dirs):
            if i >= TASKS and d.name not in active:
                continue
            try:
                rows.append(self.row(d))
            except (OSError, ValueError, KeyError, TypeError):  # being written
                if d.name in self.rows:
                    rows.append(self.rows[d.name][1])
            if d.name in self.rows:
                kept[d.name] = self.rows[d.name]
        self.rows = kept
        return rows

    def atoms(self, cond):
        """Texts of the atoms of a `when`, those under `not` left out."""
        if isinstance(cond, str):
            return [cond]
        if isinstance(cond, list):
            return [a for c in cond for a in self.atoms(c)]
        return [a for k in ("all", "any") for a in self.atoms(cond.get(k) or [])] if isinstance(cond, dict) else []

    def registry(self):
        items = app.open_loops.load_items()
        if items is not None:
            self.items = items
        subs = app.read_json(app.dispatch.HOME / "events" / "state.json").get("subs")
        if isinstance(subs, dict):
            self.subs = subs
        ready, wanted = [], set()
        for it in self.items:
            if it.get("status") not in app.open_loops.LIVE or not it.get("when") or not it.get("id"):
                continue
            atoms = self.atoms(it["when"])
            machines = [m[1] for m in map(self.ONLINE.fullmatch, atoms) if m]
            fired = (self.subs.get(it["id"]) or {}).get("fired_at")
            if fired:
                ready.append({"id": it["id"], "label": it.get("label"), "project": it.get("project"), "at": fired, "routine": bool(it.get("repeat")),
                              "chain": all(map(self.CHAIN.match, atoms)), "machines": machines})
            else:
                wanted.update(machines)
        return ready, wanted

    def machines(self):
        path = app.dispatch.HOME / "metrics.json"
        try:
            fresh = time.time() - path.stat().st_mtime <= METRICS_FRESH
        except OSError:
            fresh = False
        rows = app.read_json(path).get("machines") if fresh else None
        for name, m in (rows or {}).items():
            if isinstance(m, dict):
                self.online[name] = not m.get("offline")
        return dict(self.online)

    def snapshot(self):
        tasks = self.tasks()
        ready, wanted = self.registry()
        lists = {None: [], "action": []}
        for x in self.pending():
            when = app.ANSWERED.status("l:" + str(x["id"]), app.answered.loop_sig(x))[0]
            lists["action" if x.get("kind") else None].append(
                {"id": x["id"], "label": x.get("label"), "project": x.get("project"), "task": x.get("task_id"), "answered": (when or 0) / 1000})
        online = app.tmux_alive()  # nobody to file a question: it is not waited for
        rows = [{**t, "unread": online and t["unread"],
                 "answered": (app.ANSWERED.status("t:" + t["id"], app.answered.task_sig(t))[0] or 0) / 1000 if t["state"] == "needs_input" else 0} for t in tasks]
        machines = app.dispatch.load_config().get("machines") or {}
        return {"tasks": rows, "asks": lists[None], "todos": lists["action"], "busy": online and bool(app.TRANSCRIPT.snapshot()["busy"]), "ready": ready, "online": self.machines(), "expected": wanted | {t["machine"] for t in tasks if t["lost"]},
                "places": {n: m.get("place") or n for n, m in machines.items() if isinstance(m, dict)}}

    def pending(self):
        """Open decisions and things to do of the registry, as the desk lists them; the last good list while it is unreadable."""
        if app.open_loops.load_items() is not None:
            self.open = [x for x in app.open_loops.open_items() if x.get("id")]
        return self.open

    open = ()


READER, READING = Reader(), threading.Lock()


def task_rows():
    with READING:
        return READER.tasks()


class Port:
    """The cards, once the desk is known (register)."""
    def __getattr__(self, name):
        return getattr(CARDS, name)


CARDS = None
TALKS = converse.Talks(Port(), lang=voice_lang.language)


def scan():
    with READING:
        WATCH.scan(READER.snapshot(), time.time())


def look():
    bad = None
    while not app.STOPPING.is_set():
        try:
            scan()
            bad = None
        except Exception as e:  # noqa: BLE001  (the loop must never die; no text of a task in the journal)
            if bad != type(e).__name__:
                bad = type(e).__name__
                print(f"module speak: tasks not read ({bad})", file=sys.stderr, flush=True)
        app.STOPPING.wait(EVERY)


def short(text, room=SAID):
    """Whole sentences up to `room` characters; a first sentence that is too long is cut (speak_text.cut_long)."""
    out = ""
    for s in prepare(text)["sentences"]:
        if out and len(out) + 1 + len(s) > room:
            break
        out = f"{out} {s}".strip()
    return out


def lines_of(text):
    """Sentences of a text of the dialogue, none left out nor shortened: what is confirmed must have been heard."""
    lang = voice_lang.language()
    said = speak_text.language(lang).normalise(speak_text.pronounce(text, words_for(lang)))
    return [speak_text.ended(s) for s in speak_text.sentences(speak_text.tidy(said))]


def waits():
    """(seconds without a voice, seconds of silence) of the microphone, or None: it stays closed."""
    get = app.dispatch.settings.get
    try:
        wait, pause = float(get("speak_reply_wait")), float(get("speak_reply_pause"))
    except (TypeError, ValueError):  # unreadable setting: the sentence is said, the microphone stays closed
        return None
    return (min(max(wait, 1), 30), min(max(pause, 0.5), 10)) if wait > 0 else None


def question_of(due):
    """(text to say, headers) of an announcement. Only a sentence that its author marked as a question to answer out loud
    (`say?`), about one open card, said whole, opens the microphone; the card that needs the screen is said to need it."""
    text = short(due["text"])
    if not text or not due.get("a", {}).get("ask") or not waits():
        return text, ()
    key = CARDS.find(due["a"].get("about") or [])
    if not key:  # closed since, or no id: a sentence like any other
        print("module speak: `say?` without one open question, microphone not opened", file=sys.stderr, flush=True)
        return text, ()
    whole = text == " ".join(prepare(due["text"])["sentences"])
    card = CARDS.card(key)
    may = whole and card and not CARDS.answered(key, card.sig) and not understand.needs_click(due["text"], lang=voice_lang.language())
    talk = TALKS.open(card, text) if may else None
    if not talk:
        end = text_of("m_speak.rep_ecran")
        return f"{short(due['text'], SAID - len(end))} {end}", ()
    wait, pause = waits()
    return text, ((REPLY, f"{wait:g};{pause:g};{talk}"),)


def _announce(handler):
    try:
        data = body_of(handler)
        aid, screen, play = data["id"], data["screen"], data["play"]
        if not (isinstance(aid, str) and isinstance(screen, str) and isinstance(play, str) and PLAY.fullmatch(play)):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise SpeakError(400, i18n.t("m_speak.demande")) from None
    try:
        scan()  # as things are when the voice speaks: answered or filed elsewhere since the offer, it is not said
    except Exception:  # noqa: BLE001  (`look` reports it; the last good look stands)
        pass
    due = ANNOUNCER.take_due(aid, screen)
    text, extra = question_of(due) if due else ("", ())
    if not text:
        raise Stopped
    ANNOUNCER.show(due)  # before the sound: still there when the voice fails
    return in_turn(text, play, handler), extra


def talked(fn):
    """Route of the dialogue: 410 when it is over or the page is late."""
    def route(data, handler):
        try:
            return fn(data, handler)
        except converse.Refused:
            raise SpeakError(410, i18n.t("m_speak.arretee")) from None
    return route


@talked
def hear(data, handler):
    text, fixes = data.get("text"), data.get("fixes")
    if not isinstance(text, str):
        raise SpeakError(400, i18n.t("m_speak.demande"))
    # what the dictation replaced, for the Producer; not the text received: nothing is learnt from the wording of the desk
    fixes = [f for f in fixes if isinstance(f, dict) and "said" not in f] if isinstance(fixes, list) else []
    return TALKS.hear(str(data.get("talk")), text, fixes)


@talked
def answer(data, handler):
    return TALKS.send(str(data.get("talk")), data.get("step"), handler)


def _talk(handler):
    try:
        data = body_of(handler)
        talk, step, n, play = data["talk"], data["step"], data["n"], data["play"]
        if not (isinstance(talk, str) and type(step) is int and type(n) is int and isinstance(play, str) and PLAY.fullmatch(play)):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise SpeakError(400, i18n.t("m_speak.demande")) from None
    try:
        text = TALKS.line(talk, step, n)
    except converse.Refused:
        text = None
    if not text:
        raise Stopped
    return in_turn(text, play, handler)


def leave(data, handler):
    ANNOUNCER.leave(str(data.get("screen") or ""))
    return {"ok": True}


def seen(data, handler):
    ANNOUNCER.looked(str(data.get("id") or ""))
    return {"ok": True}


def sound(make, handler):
    """make(handler) -> WAV, or (WAV, headers to add)."""
    try:
        try:
            body = make(handler)
            body, extra = body if isinstance(body, tuple) else (body, ())
        except SpeakError as e:
            return handler._json(e.code, {"error": str(e)})
        except Stopped:
            return handler._json(410, {"error": i18n.t("m_speak.arretee")})
        handler._headers(200, "audio/wav", len(body), extra=extra)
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
    global app, CARDS
    app = api.app
    CARDS = voice_cards.Cards(app, task_rows, text_of, lines_of)
    api.route("POST", "/api/m/speak/plan", plan, max_body=1000)
    api.route("POST", "/api/m/speak/say", functools.partial(sound, _say), raw=True)
    api.route("POST", "/api/m/speak/announce", functools.partial(sound, _announce), raw=True)
    api.route("POST", "/api/m/speak/hear", hear, max_body=HEAR_MAX)
    api.route("POST", "/api/m/speak/talk", functools.partial(sound, _talk), raw=True)
    api.route("POST", "/api/m/speak/answer", answer, max_body=1000)
    api.route("POST", "/api/m/speak/leave", leave, max_body=1000)
    api.route("POST", "/api/m/speak/seen", seen, max_body=1000)
    api.on_poll(lambda handler: ANNOUNCER.report(handler.headers.get(announce.HEADER)))
    api.state("speak", ANNOUNCER.offer)
    api.state("speak_said", ANNOUNCER.shown)
    api.thread(look)
    api.route("POST", "/api/m/speak/stop", stop, max_body=1000)
