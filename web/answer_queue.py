"""Answers to decision cards waiting for the Producer (docs/answer-queue.md): handed over one at a time, in the order
they were given, each once the turn before it is over. The messages of the chat never come through here.

File: answer-queue.json next to layout.json (same folders) = {"version": 1, "saved": s, "items": [{"id", "at" (s),
"text" (as sent), "shown" (as displayed), "try"?}]}. `try` = {"first", "at" (s), "path", "offset", "n"} is saved BEFORE the
keys of a delivery: after a restart or an unclear failure, it tells where to look for the answer before sending it again.
An entry leaves the file only once seen in the transcript.

`port` (web/app.py, AnswerPort) is everything outside this file: hold(), busy(), arrived(), withdraw(), send()."""
import datetime as dt
import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path

QUIET = 3       # s without a turn in progress before an answer goes out
LIMIT = 1800    # s at the head of the queue without the end of a turn being seen: sent anyway, that answer only
GRACE = 20      # s for the trace of a delivery that may have gone, before trying again…
TRIES = 2       # …that many times; then LIMIT between two attempts (taken, but no longer recognised in the transcript?)


class NotNow(Exception):
    """Refused at the last check, under the lock of the terminal: nothing was typed."""


class Arrived(Exception):
    """Same check: an earlier delivery did get there."""


def log(text):
    print(f"answer queue: {text}", file=sys.stderr, flush=True)


class Queue:
    def __init__(self, paths, clock=time.time, mono=time.monotonic):
        self.paths = [Path(p) for p in paths]
        self.lock = threading.Lock()
        self.clock, self.mono = clock, mono
        self.items = None
        self.head = self.since = self.quiet = None  # entry at the head, since when (mono), calm since (mono)
        self.cleaned = None  # attempt whose leftover was looked at

    @classmethod
    def beside(cls, layout_paths, **kw):
        return cls([Path(p).with_name("answer-queue.json") for p in layout_paths], **kw)

    # ---------- file (under self.lock) ----------

    def _load(self):
        if self.items is not None:
            return self.items
        best = None
        for path in self.paths:
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
                items = [x for x in d["items"] if x["id"] and x["text"] and x["at"]]
                if best is None or d["saved"] > best[0]:  # a copy left in the other folder may be older
                    best = d["saved"], items
            except FileNotFoundError:
                continue
            except OSError as e:
                log(f"{path}: {e}")
            except (ValueError, KeyError, TypeError) as e:
                log(f"{path} unreadable, set aside: {e!r}")
                try:
                    path.replace(path.with_name(f"{path.name}.bad-{int(self.clock())}"))
                except OSError:
                    pass
        self.items = best[1] if best else []
        return self.items

    def _write(self, items):
        """Writes, then only takes `items` as the queue: OSError = nothing changed."""
        body = json.dumps({"version": 1, "saved": self.clock(), "items": items}, ensure_ascii=False)
        errors = []
        for i, path in enumerate(self.paths):
            tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(body, encoding="utf-8")
                tmp.replace(path)
            except OSError as e:
                errors.append(f"{path}: {e}")
                continue
            for other in self.paths[:i] + self.paths[i + 1:]:
                try:
                    other.unlink(missing_ok=True)
                except OSError:
                    pass
            self.items = items
            return
        raise OSError("; ".join(errors))

    # ---------- desk ----------

    def add(self, text, shown):
        """Kept on disk when this returns (OSError otherwise). The same text still waiting = the same answer, sent again
        by a page that did not get the reply."""
        with self.lock:
            items = self._load()
            if not any(x["text"] == text for x in items):
                self._write([*items, {"id": uuid.uuid4().hex[:12], "at": self.clock(), "text": text, "shown": shown}])

    def waiting(self):
        with self.lock:
            return len(self._load())

    def holds(self, same):
        """Is an answer for which same(text) is true still waiting?"""
        with self.lock:
            return any(same(x["text"]) for x in self._load())

    def chat(self, items):
        """Conversation `items` with the waiting answers after them, as messages of the user marked `queued`."""
        with self.lock:
            rows = [dict(x) for x in self._load()]
        last = [x.get("text") for x in items[-4:] if x.get("k") == "user"]  # delivered, about to leave the queue
        return [*items, *({"id": "answer-" + x["id"], "k": "user", "text": x["shown"], "queued": True,
                           "ts": dt.datetime.fromtimestamp(x["at"], dt.timezone.utc).isoformat()}
                          for x in rows if not (x.get("try") and x["shown"] in last))]

    # ---------- delivery (one thread) ----------

    def _mark(self, eid, path, offset):
        """The keys are about to go: first attempt kept, a late trace of any attempt is found from there."""
        with self.lock:
            now, items = self.clock(), []
            for x in self._load():
                if x["id"] == eid:
                    old = x.get("try") or {"first": now, "path": str(path or ""), "offset": offset, "n": 0}
                    x = {**x, "try": {**old, "at": now, "n": old["n"] + 1}}
                items.append(x)
            self._write(items)

    def _done(self, eid):
        self.head = None
        with self.lock:
            self._write([x for x in self._load() if x["id"] != eid])

    def tick(self, port):
        """One pass: at most one answer sent."""
        with self.lock:
            entry = dict(self._load()[0]) if self._load() else None
        if not entry:
            self.head = None
            return
        now = self.mono()
        if entry["id"] != self.head:
            self.head, self.since, self.quiet = entry["id"], now, None
        attempt = entry.get("try")
        if attempt and port.arrived(attempt, entry["text"]):
            self._done(entry["id"])
            return
        if port.hold():  # Producer stopped, menu open, cleanup at work: no limit, nothing can or must be typed
            self.since, self.quiet = now, None
            return
        if attempt:
            if self.clock() - attempt["at"] < (GRACE if attempt["n"] < TRIES else LIMIT):
                return
            if self.cleaned != attempt["at"] and port.withdraw(entry["text"]):  # our paste left without its Enter
                self.cleaned = attempt["at"]  # once: a paste seen later is somebody else's
        late = now - self.since > LIMIT
        if not late:
            if port.busy():
                self.quiet = None
                return
            self.quiet = now if self.quiet is None else self.quiet
            if now - self.quiet < QUIET:
                return
        self._deliver(port, entry, late)

    def _deliver(self, port, entry, late):
        text = entry["text"]

        def before(path, offset):
            if entry.get("try") and port.arrived(entry["try"], text):
                raise Arrived
            if port.hold() or (not late and port.busy()):
                raise NotNow
            self._mark(entry["id"], path, offset)

        self.quiet = None
        try:
            port.send(text, before, force=late)
        except NotNow:
            return
        except Arrived:
            pass
        except Exception as e:  # noqa: BLE001  (kept: looked for, then sent again)
            log(f"not delivered, kept: {e!r}")
            self.since = self.mono()  # a forced send that fails is not repeated before the next limit
            return
        if late:
            log(f"no end of turn seen for {LIMIT} s: answer sent anyway")
        self._done(entry["id"])
