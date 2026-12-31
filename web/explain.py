"""Explanations asked on a "To decide" card (docs/decision-explain.md), kept on the host: the same mark for every browser.

A request is not an answer: the card stays, its choices too. It waits until the Producer adds an entry to `explanations` of the
registry item (open_loops.explanations_of), and the new entry is flagged until somebody has had it in front of them.

File: explain.json next to layout.json (same folders as answered.json) = {"version": 1, "items": {key: {"at": ms, "asks":
[{"q", "at": ms, "after": fingerprint of the last explanation at that moment, "" = none}], "seen": fingerprint}}}.
key = l:<registry item> or t:<task> (question not filed yet: its requests follow it into the item that takes it up).
Pruning at each write: items no longer open (registry readable only), entries older than MAX_AGE_DAYS, at most MAX_ITEMS."""
import json
import sys
import threading
import time
from pathlib import Path

import answered
import store_file

MAX_ASKS = 10
MAX_Q = 2000


def sig(e):
    """Fingerprint of one explanation."""
    return answered.sig_of(e["question"], e["answer"], e["at"])


def _same(a, b):
    return " ".join(str(a).split()).lower() == " ".join(str(b).split()).lower()


def waiting(asks, explanations):
    """Requests that no explanation has answered yet. An explanation added since a request answers it when it repeats its question,
    the question of a later one, or no known question at all (the Producer may reword it); only the question of an earlier one
    leaves it waiting."""
    sigs, res = [sig(e) for e in explanations], []
    for n, a in enumerate(asks):
        new = explanations[sigs.index(a["after"]) + 1 if a["after"] in sigs else 0:]
        if all(any(_same(e["question"], x["q"]) for x in asks[:n]) and not any(_same(e["question"], x["q"]) for x in asks[n:]) for e in new):
            res.append(a)
    return res


def _valid(key, v):
    return bool(answered.KEY_RE.match(str(key))) and isinstance(v, dict) and isinstance(v.get("at"), (int, float)) \
        and isinstance(v.get("asks"), list) and all(isinstance(a, dict) and {"q", "at", "after"} <= a.keys() for a in v["asks"])


class Store:
    def __init__(self, paths, clock=time.time):
        self.paths = [Path(p) for p in paths]
        self.lock = threading.Lock()
        self.clock = clock
        self.items = None

    @classmethod
    def beside(cls, layout_paths, **kw):
        return cls([Path(p).with_name("explain.json") for p in layout_paths], **kw)

    def _load(self):
        if self.items is None:
            self.items = store_file.read_items(self.paths, _valid)
        return self.items

    def _put(self, key, entry, open_ids):
        """Under self.lock. AnsweredError(503) = nothing changed."""
        now = self.clock() * 1000
        items = {**self._load(), key: {**entry, "at": now}}
        old = now - answered.MAX_AGE_DAYS * 86400e3
        items = {k: v for k, v in items.items() if k == key or (v["at"] >= old and (open_ids is None or k[0] != "l" or k[2:] in open_ids))}
        items = dict(sorted(items.items(), key=lambda kv: kv[1]["at"])[-answered.MAX_ITEMS:])
        errors = store_file.write(self.paths, json.dumps({"version": 1, "items": items}, ensure_ascii=False))
        if errors is not None:
            raise answered.AnsweredError(503, "explain.json: " + "; ".join(f"{path}: {e}" for path, e in errors))
        self.items = items

    def ask(self, key, q, explanations=(), open_ids=None):
        """Request sent. The same question still waiting = the same request."""
        with self.lock:
            entry = self._load().get(key) or {"asks": []}
            left = waiting(entry["asks"], list(explanations))
            if any(_same(a["q"], q) for a in left):
                return
            after = sig(explanations[-1]) if explanations else ""
            self._put(key, {**entry, "asks": [*left, {"q": str(q)[:MAX_Q], "at": self.clock() * 1000, "after": after}][-MAX_ASKS:]}, open_ids)

    def see(self, key, fingerprint, open_ids=None):
        """The explanation of this fingerprint was in front of the user."""
        if not answered.KEY_RE.match(str(key or "")) or not answered.SIG_RE.match(str(fingerprint or "")):
            raise answered.AnsweredError(400, "invalid key or sig")
        with self.lock:
            entry = self._load().get(key) or {"asks": []}
            if entry.get("seen") != fingerprint:
                self._put(key, {**entry, "seen": fingerprint}, open_ids)
        return {"ok": True}

    def annotate(self, loops, tasks):
        """Adds `asks` ([{q, at}] still waiting) to the open decisions and to the worker questions, `explained` (fingerprint of the
        last explanation while nobody has seen it, else None) to the decisions (in place)."""
        with self.lock:
            items = dict(self._load())
        show = lambda asks: [{"q": a["q"], "at": a["at"]} for a in asks]  # noqa: E731
        for r in loops:
            if r.get("kind"):
                continue
            own, done = items.get("l:" + str(r.get("id"))) or {}, r.get("explanations") or []
            asks = [*(items.get("t:" + str(r.get("task_id"))) or {}).get("asks", ()), *own.get("asks", ())]
            r["asks"] = show(waiting(sorted(asks, key=lambda a: a["at"]), done))
            last = sig(done[-1]) if done else None
            r["explained"] = last if last != own.get("seen") else None
        for r in tasks:
            if r.get("state") == "needs_input" and not r.get("answered"):
                r["asks"] = show((items.get("t:" + str(r.get("id"))) or {}).get("asks", ()))


def log(text):
    print(f"explain: {text}", file=sys.stderr, flush=True)
