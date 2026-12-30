"""Announcements of the module speak (README.md#announcements): which sentence may be said now, and by which screen.

Pure logic, in memory: no text is kept beyond ECHO. Two sources: the sentences of the Producer, {id, at (epoch), text, about}
(functions giving those of the last minutes; the newest one still fresh is the only candidate, the older ones are given up),
and what the desk sees by itself (`watch.Watch`), grouped in one sentence. Blocks, failures and questions first, then the
Producer, then the rest; never the same thing twice. Each screen whose voice is on reports itself with its polls (header
X-Maestro-Speak: "<screen>;<seconds since last use>;<0|1 busy|- off>[;all]").
"""
import collections
import re
import threading
import time

import watch

TTL = 90          # s: later, the sentence is out of date and never said
URGENT_TTL = 600  # s: same for a block, a failure or a question, dropped anyway as soon as it no longer holds
ECHO = 1800       # s during which the desk does not repeat a sentence of the Producer
REPEAT = 300      # s during which a sentence of the Producer that repeats the desk is dropped
GAP = 180         # s between two announcements
JOIN = 20         # s an announcement of the desk waits when another change is about to be due: one sentence for a burst
AWAY = 7200       # s without using the desk: nobody to talk to
LIVE = 75         # s without a poll: screen gone (a hidden page is slowed down to one poll a minute)
MAX_SCREENS = 32
SHOWN = 1800      # s an announcement stays on the screens after it was said (README.md), unless it is looked at before
HEADER = "X-Maestro-Speak"
DESK = "desk-"    # start of the id of an announcement of the desk
REPORT = re.compile(r"([\w-]{8,40});(\d{1,9}(?:\.\d{1,3})?);([01-])(;all)?", re.ASCII)


class Announcer:
    def __init__(self, sources, quiet, clock=time.time, desk=None, compose=None):
        """desk: watch.Watch, or None; compose(events) -> (text, events told)."""
        self.sources, self.quiet, self.clock = sources, quiet, clock
        self.desk, self.compose = desk, compose
        self.lock = threading.Lock()
        self.screens = {}      # id -> {seen, used, since, busy}
        self.floor = clock()   # announcements up to this time are over: said, given up, or before the start of the desk
        self.last = None       # time of the last one said
        self.by_desk = False   # the last one came from the desk
        self.heard = collections.deque(maxlen=30)  # sentences of the Producer said
        self.told = collections.deque(maxlen=200)  # (time, event) said by the desk
        self.log = collections.deque(maxlen=6)     # announcements shown on the screens: {id, at, text, refs: [{kind, id}]}

    def report(self, value):
        """Header of a poll. A screen that was unknown, gone or away starts now: it is given nothing older."""
        m = REPORT.fullmatch(value or "")
        if not m:
            return
        sid, idle, flag = m[1], float(m[2]), m[3]
        with self.lock:
            now = self.clock()
            self.screens = {k: s for k, s in self.screens.items() if now - s["seen"] <= LIVE}
            old = self.screens.pop(sid, None)
            if flag == "-":
                return
            back = old is None or now - old["used"] > AWAY >= idle
            if len(self.screens) < MAX_SCREENS:
                self.screens[sid] = {"seen": now, "used": now - idle, "since": now if back else old["since"], "busy": flag == "1", "all": bool(m[4])}

    def leave(self, sid):
        with self.lock:
            self.screens.pop(sid, None)

    def _echo(self, a, now):
        """The desk has just said what this sentence tells, or what it names was answered since. A sentence that asks
        something, or that tells a newer change of the same task, is never an echo."""
        if self.desk and self.desk.answered_since(a):
            return True
        return not a.get("ask") and "?" not in a["text"] and any(now - at <= REPEAT and watch.covers(a, e) for at, e in self.told) \
            and not any(watch.covers(a, e) for e in self.desk.pending())

    def _due(self):
        """{id, screen, text, and a (Producer) or events (desk)} to say now, otherwise None. Lock held."""
        now = self.clock()
        if self.last is not None and now - self.last < GAP or self.quiet(now):
            return None
        live = {k: s for k, s in self.screens.items() if now - s["seen"] <= LIVE}
        if not live:
            return None
        sid = max(live, key=lambda k: live[k]["used"])  # the last one used, even busy: the others stay silent meanwhile
        s = live[sid]
        if s["busy"] or now - s["used"] > AWAY:
            return None
        free = self.last + GAP if self.last is not None else 0  # the time spent waiting for the gap does not make it older
        own = free if self.by_desk else 0
        fresh = [a for source in self.sources for a in source() if a["at"] > self.floor and now - max(a["at"], own) <= TTL and not self._echo(a, now)]
        a = max(fresh, key=lambda x: x["at"], default=None)
        a = a if a and a["at"] >= s["since"] else None
        told = [x for x in self.heard if now - x["at"] <= ECHO] + ([a] if a else [])
        seen = [e for e in (self.desk.pending() if self.desk else []) if e["at"] >= s["since"] and (s["all"] or not e["minor"])]
        events = [e for e in seen if e["at"] <= now and now - max(e["at"], free) <= (URGENT_TTL if e["kind"] in watch.URGENT else TTL) and not any(watch.covers(x, e) for x in told)]
        if a and not any(e["kind"] in watch.URGENT for e in events):
            return {"id": a["id"], "screen": sid, "text": a["text"], "a": a}
        if not events or now - min(e["at"] for e in events) < JOIN and any(now < e["at"] <= now + JOIN for e in seen):
            return None
        text, events = self.compose(events)
        return {"id": f"{DESK}{abs(hash(tuple(e['key'] for e in events))):x}", "screen": sid, "text": text, "events": events}

    def offer(self):
        """For /api/state: {id, screen} or None."""
        with self.lock:
            due = self._due()
        return {"id": due["id"], "screen": due["screen"]} if due else None

    def take(self, aid, sid):
        """Text of the announcement for this screen, given once; None when it is not (or no longer) its turn."""
        due = self.take_due(aid, sid)
        return due and due["text"]

    def show(self, due):
        """Said now: the screens show the sentence and what it is about, under the kind known now."""
        if "events" in due:
            refs = [{"kind": e["kind"], "id": e["ref"]} for e in due["events"]]
        else:  # ids given by the Producer, then its message itself
            refs = [{"kind": "", "id": i} for i in due["a"].get("about") or []] + [{"kind": "message", "id": due["id"]}]
        with self.lock:
            self.log.append({"id": due["id"], "at": self.clock(), "text": due["text"], "refs": refs})

    def shown(self):
        """For /api/state: announcements still on the screens, oldest first."""
        with self.lock:
            now = self.clock()
            return [dict(x) for x in self.log if now - x["at"] <= SHOWN]

    def looked(self, aid):
        """Looked at or closed on one screen: gone from all."""
        with self.lock:
            self.log = collections.deque((x for x in self.log if x["id"] != aid), self.log.maxlen)

    def take_due(self, aid, sid):
        """The announcement {id, text, a or events} for this screen, given once, or None. An offer of the desk is taken as it is
        now: an event may have been added or lifted since."""
        with self.lock:
            due = self._due()
            if not due or due["screen"] != sid or not (due["id"] == aid or "events" in due and aid.startswith(DESK)):
                return None
            self.last, self.by_desk = self.clock(), "events" in due
            if self.by_desk:
                self.desk.take(due["events"], self.last)
                self.told.extend((self.last, e) for e in due["events"])
            else:
                self.floor = due["a"]["at"]
                self.heard.append(due["a"])
            return due
