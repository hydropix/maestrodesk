"""Announcements of the module speak (README.md#announcements): which sentence may be said now, and by which screen.

Pure logic, in memory: no text is kept here. An announcement is {id, at (epoch), text}. The sources give those of the last
minutes; the newest one still fresh is the only candidate, the older ones are given up. Each screen whose voice is on
reports itself with its polls (header X-Maestro-Speak: "<screen>;<seconds since last use>;<0|1 busy|- off>").
"""
import re
import threading
import time

TTL = 90          # s: later, the sentence is out of date and never said
GAP = 180         # s between two announcements
AWAY = 1800       # s without using the desk: nobody to talk to
LIVE = 75         # s without a poll: screen gone (a hidden page is slowed down to one poll a minute)
MAX_SCREENS = 32
HEADER = "X-Maestro-Speak"
REPORT = re.compile(r"([\w-]{8,40});(\d{1,9}(?:\.\d{1,3})?);([01-])", re.ASCII)


class Announcer:
    def __init__(self, sources, quiet, clock=time.time):
        self.sources, self.quiet, self.clock = sources, quiet, clock
        self.lock = threading.Lock()
        self.screens = {}      # id -> {seen, used, since, busy}
        self.floor = clock()   # announcements up to this time are over: said, given up, or before the start of the desk
        self.last = None       # time of the last one said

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
                self.screens[sid] = {"seen": now, "used": now - idle, "since": now if back else old["since"], "busy": flag == "1"}

    def leave(self, sid):
        with self.lock:
            self.screens.pop(sid, None)

    def _due(self):
        """(announcement, screen) to say now, otherwise None. Lock held."""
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
        fresh = [a for source in self.sources for a in source() if a["at"] > self.floor and now - a["at"] <= TTL]
        a = max(fresh, key=lambda x: x["at"], default=None)
        return (a, sid) if a and a["at"] >= s["since"] else None

    def offer(self):
        """For /api/state: {id, screen} or None."""
        with self.lock:
            due = self._due()
        return {"id": due[0]["id"], "screen": due[1]} if due else None

    def take(self, aid, sid):
        """Text of the announcement for this screen, given once; None when it is not (or no longer) its turn."""
        with self.lock:
            due = self._due()
            if not due or (due[0]["id"], due[1]) != (aid, sid):
                return None
            self.floor, self.last = due[0]["at"], self.clock()
            return due[0]["text"]
