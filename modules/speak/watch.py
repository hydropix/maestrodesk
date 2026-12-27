"""What the desk announces by itself (README.md#automatic-announcements): changes of the tasks, of the registry and of the PCs.

Pure logic, in memory: web.py gives a snapshot every few seconds (`scan`), announce.py takes what is due (`due_events`) and
the sentence that groups it (`compose`). A task title or a registry label is only ever read aloud, after `spoken`.

Snapshot: {"tasks": [{id, state, title, project, ended, duration, parent, session, order, blocked (since), dismissed, resumed,
answered, started, queue: {wait, waited}}], "asks": [{id, label, project, task, answered}],
"ready": [{id, label, project, at, chain, routine, machines}], "online": {machine: bool}, "expected": {machine}, "places": {machine: name}}.
"""
import re
import threading
import unicodedata

HOLD = 45          # s before an event may be said: lifted, relaunched or told by the Producer meanwhile, it is not
LONG = 1200        # s: end of a task worth saying at the level "important"
DEFERRED = 120     # s waited in the queue: below, the task was just asked for
OFF_MIN = 120      # s offline before a return counts (a missed reading is not a return)
KEEP = 3600        # s an event stays available (announce.py gives it up much earlier)
RECENT_ASK = 3600  # s: a registry decision and the question of the same task are one thing
NAME_MAX = 55      # characters of a name said
BUDGET = 140       # characters of a grouped sentence
TEXTS = {  # in the order they are said: (no name, one name, several)
    "blocked": ("m_speak.dit_blocked_0", "m_speak.dit_blocked_1", "m_speak.dit_blocked_n"),
    "failed": ("m_speak.dit_failed_0", "m_speak.dit_failed_1", "m_speak.dit_failed_n"),
    "question": ("m_speak.dit_question_0", "m_speak.dit_question_1", "m_speak.dit_question_n"),
    "back": ("m_speak.dit_back_0", "m_speak.dit_back_1", "m_speak.dit_back_n"),
    "ready": ("m_speak.dit_ready_0", "m_speak.dit_ready_1", "m_speak.dit_ready_n"),
    "start": ("m_speak.dit_start_0", "m_speak.dit_start_1", "m_speak.dit_start_n"),
    "done": ("m_speak.dit_done_0", "m_speak.dit_done_1", "m_speak.dit_done_n"),
}
ORDER = tuple(TEXTS)
URGENT = ORDER[:3]

SAFE = re.compile(r"[^\W_]+(?:[ ,'&%+:()«»\"-]+[^\W_]+)*[)»\"%]?")
IDS = re.compile(r"\d{5,}|\d{3,}-\d{3,}|\b[A-Za-z]{2,}-\d+\b|\b(?=[a-z]*\d)(?=\d*[a-z])[a-z\d]{6,}\b", re.I)
PRIVATE = re.compile(r"\b(mots? de passe|passwords?|passphrase|jetons?|tokens?|secrets?|cl[ée]s? (?:api|priv\w+|ssh)|(?:api|private|ssh) keys?|identifiants?|credentials?)\b", re.I)
TAG = re.compile(r"^\s*\[[^\]]*\]\s*")  # "[ticket ABC-123 · analysis] ..."


def _clean(text):
    s = TAG.sub("", unicodedata.normalize("NFC", str(text or ""))).replace("’", "'")
    s = " ".join(s.split())
    if not s or len(s) > NAME_MAX or not SAFE.fullmatch(s) or IDS.search(s) or PRIVATE.search(s) or any(len(w) > 24 for w in s.split()):
        return ""
    return s


def spoken(title, project=None):
    """Name to say: the title when it is short and plain, otherwise the name of the project, otherwise "".
    Anything that looks like an identifier, a path, an address or a secret is never said."""
    return _clean(title) or _clean(re.sub(r"[-_.\s]+", " ", str(project or "")).strip())


def norm(text):
    s = "".join(c for c in unicodedata.normalize("NFKD", str(text or "").casefold()) if not unicodedata.combining(c))
    return " " + " ".join(re.findall(r"[^\W_]+", s)) + " "


def covers(said, e):
    """True when a sentence of the Producer {at, text, about} is about the event `e`. The ids it gives decide; without ids,
    the title in the sentence, or the name of the project except for a block, a failure or a question (never lost by mistake)."""
    if said["at"] < e["happened"]:
        return False
    if said.get("about"):
        return bool(set(said["about"]) & e["ids"])
    text = norm(said["text"])
    names = [e["title"]] + ([] if e["kind"] in URGENT else [e["project"]])
    return any(len(n) > 5 and n in text for n in map(norm, names))


class Watch:
    def __init__(self, hold=HOLD):
        self.hold = hold
        self.lock = threading.Lock()
        self.events = {}    # key -> event not said yet
        self.seen = None    # keys known; None: nothing scanned yet (what is true at the first scan is never said)
        self.said = {}      # key -> time
        self.asked = {}     # task -> (key, time) of its question or decision
        self.online = {}    # machine -> (online, since)
        self.back = {}      # machine -> (time, expected)

    # ---------- what is true now ----------
    def _now_true(self, snap, now):
        """{key: event} of everything that could be said in this snapshot."""
        out = {}

        def add(key, kind, happened, title=None, project=None, ids=(), minor=False, hold=True, name=None):
            out[key] = {"key": key, "kind": kind, "happened": happened, "title": title or "", "project": re.sub(r"[-_.]+", " ", project or ""),
                        "name": spoken(title, project) if name is None else name, "ids": {str(i) for i in ids if i}, "minor": minor, "hold": hold}

        tasks = snap["tasks"]
        after = {t["parent"] for t in tasks if t.get("parent")}
        latest, again = {}, {}
        for t in tasks:
            for table, k in ((latest, t.get("session")), (again, (t["project"], t["title"]))):
                if k:
                    table[k] = max(table.get(k, ""), t["order"])
        for t in tasks:
            tid, st, end = t["id"], t["state"], t.get("ended") or now
            who = dict(title=t["title"], project=t["project"], ids=(tid,))
            taken = tid in after or bool(t.get("resumed")) or latest.get(t.get("session"), "") > t["order"]
            if st == "running":
                if t.get("blocked"):
                    add(("blocked", tid, t["blocked"]), "blocked", t["blocked"], **who)
                q = t.get("queue") or {}
                deferred = bool(q) and q.get("wait") != "session" and (q.get("waited") or 0) >= DEFERRED
                add(("start", tid), "start", t.get("started") or now, minor=not deferred, hold=False, **who)
            elif st in ("failed", "interrupted"):
                if not taken and again.get((t["project"], t["title"]), "") <= t["order"]:
                    add(("failed", tid), "failed", end, **who)
            elif st == "needs_input":
                if not taken and not t.get("dismissed") and not t.get("answered"):
                    add(("question", tid), "question", end, **who)
            elif st == "done" and not taken:  # already followed up: an intermediate step
                add(("done", tid), "done", end, minor=(t.get("duration") or 0) < LONG, **who)
        for a in snap["asks"]:
            if not a.get("answered"):
                add(("ask", a["id"]), "question", now, title=a.get("label"), project=a.get("project"), ids=(a["id"], a.get("task")))
        for r in snap["ready"]:
            back = any(now - self.back[m][0] < KEEP and self.back[m][1] for m in r["machines"] if m in self.back)
            if not r["chain"] and not back:  # the return of its PC says it already
                add(("ready", r["id"], r["at"]), "ready", r["at"], title=r.get("label"), project=r.get("project"), ids=(r["id"],), minor=r["routine"])
        for m, (at, wanted) in self.back.items():
            if now - at < KEEP and self.online[m][0]:
                place = snap["places"].get(m)
                add(("back", m, at), "back", at, title=place, minor=not wanted, name=spoken(None, place))
        return out

    def _machines(self, snap, now):
        for m, on in snap["online"].items():
            was = self.online.get(m)
            if was is None or was[0] != on:
                self.online[m] = (on, now)
                if on and was and now - was[1] >= OFF_MIN:
                    self.back[m] = (now, m in snap["expected"] or m in self.expected)
        self.expected = set(snap["expected"])  # as it was before the return: the item may be consumed by the next snapshot

    expected = frozenset()

    def scan(self, snap, now):
        with self.lock:
            self._machines(snap, now)
            true = self._now_true(snap, now)
            if self.seen is None:
                self.seen = set(true)
                return
            for key in [k for k in self.events if k not in true]:  # lifted, answered, relaunched before being said
                del self.events[key]
                self.seen.discard(key)
            for key, e in true.items():
                if key in self.seen:
                    old = self.events.get(key)
                    if old:
                        old["minor"] = e["minor"]
                    continue
                self.seen.add(key)
                if e["kind"] == "question" and self._already_asked(e, now):
                    continue
                if key[0] == "ask":
                    e["happened"] = now - 30  # written a little before this reading
                self.events[key] = {**e, "at": max(now, now + self.hold if key[0] == "ask" else e["happened"] + self.hold) if e["hold"] else now}
            for key in [k for k, e in self.events.items() if now - e["at"] > KEEP]:
                del self.events[key]

    def _already_asked(self, e, now):
        """The question of a task and the decision the Producer wrote for it: only the first of the two."""
        hit = next((self.asked[i] for i in e["ids"] if i in self.asked and now - self.asked[i][1] < RECENT_ASK), None)
        if hit and hit[0] != e["key"] and (hit[0] in self.events or hit[0] in self.said):
            return True
        for i in e["ids"]:
            self.asked[i] = (e["key"], now)
        return False

    # ---------- for announce.py ----------
    def due_events(self, now):
        with self.lock:
            return [e for e in self.events.values() if e["at"] <= now]

    def pending(self):
        with self.lock:
            return list(self.events.values())

    def take(self, events, now):
        with self.lock:
            for e in events:
                self.events.pop(e["key"], None)
                self.said[e["key"]] = now


def compose(events, t):
    """(sentence, events it tells): one part per kind, blocks and failures first; names when they fit, otherwise counts. What does
    not fit is left for the next announcement. `t(key, *args)`: text in the language of the voice."""
    parts, told = [], []
    for kind in ORDER:
        rows = [e for e in events if e["kind"] == kind]
        if not rows:
            continue
        names = {e["name"] for e in rows}
        none, one, several = TEXTS[kind]
        texts = [t(several, len(rows))] if len(rows) > 1 else ([t(one, *names)] if names != {""} else []) + [t(none)]
        fit = next((x for x in texts if len(" ".join([*parts, x])) <= BUDGET), None)
        if fit is None:
            break
        parts.append(fit)
        told += rows
    return " ".join(parts), told
