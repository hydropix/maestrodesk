"""Decisions answered by the Director, kept on the host: the same mark for every browser (PC and phone).

A "To decide" card (registry item `l:<id>` or worker question `t:<task>`) answered from one device is
answered on all of them, with no time limit, until the Producer closes the item (it leaves the list) or
rewrites it: the mark carries the fingerprint (`sig`) of the question answered; a different fingerprint
= new question, the card comes back ("reasked").

A free answer ("Other…": `free` = its text) is marked too, but the card stays, with this text, until the item is closed or
the task goes on: words may well decide nothing.

File: answered.json next to layout.json (same folders: ~/.dispatch/web, fall back to ~/.dispatch/files)
= {"version": 1, "items": {key: {"at": ms, "sig": str, "free"?: str}}}; atomic write into the first writable folder.
Pruning at each mark: keys of registry items no longer open (registry readable only), marks older
than MAX_AGE_DAYS, at most MAX_ITEMS (oldest out)."""
import hashlib
import json
import re
import threading
import time
from pathlib import Path

import store_file

KEY_RE = re.compile(r"^[lt]:[A-Za-z0-9._#-]{1,120}$")
SIG_RE = re.compile(r"^[0-9a-f]{8,64}$")
MAX_ITEMS = 500
MAX_AGE_DAYS = 60
MAX_FREE = 4000


class AnsweredError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def sig_of(*parts) -> str:
    """Fingerprint of a question (text, recommendation, options): changes when the Producer rewrites it."""
    return hashlib.sha1(json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:16]


def loop_sig(it: dict) -> str:
    """Fingerprint of a registry item, from the fields of open_loops.open_items (not last_reminded, not the age, not the
    explanations). `asked_again` (core.decision): the same words asked again after an answer are a new question."""
    opts = [(o.get("label"), o.get("description")) for o in it.get("options") or []]
    return sig_of(it.get("question"), it.get("recommendation"), opts, it.get("recommended"), *filter(None, [it.get("asked_again")]))


def task_sig(t: dict) -> str:
    return sig_of(t.get("question"))


class Store:
    def __init__(self, paths, clock=time.time):
        self.paths = [Path(p) for p in paths]
        self.lock = threading.Lock()
        self.clock = clock
        self.items = None

    @classmethod
    def beside(cls, layout_paths, **kw):
        return cls([Path(p).with_name("answered.json") for p in layout_paths], **kw)

    def _load(self):
        if self.items is None:
            self.items = store_file.read_items(self.paths, lambda k, v: KEY_RE.match(str(k)) and isinstance(v, dict)
                                                and isinstance(v.get("at"), (int, float)) and SIG_RE.match(str(v.get("sig", ""))))
        return self.items

    def _write(self):
        body = json.dumps({"version": 1, "items": self.items}, ensure_ascii=False)
        errors = store_file.write(self.paths, body)
        if errors is not None:
            raise AnsweredError(503, "answered.json: " + "; ".join(f"{path}: {e}" for path, e in errors))

    def mark(self, key, sig, open_loop_ids=None, free=None):
        """Answer sent for `key` (question of fingerprint `sig`). open_loop_ids: ids of the open registry
        items (None = registry unreadable: no pruning of `l:` keys). free: text of a free answer."""
        key, sig = str(key or ""), str(sig or "")
        if not KEY_RE.match(key) or not SIG_RE.match(sig):
            raise AnsweredError(400, "invalid key or sig")
        now = self.clock() * 1000
        with self.lock:
            items = dict(self._load())
            items[key] = {"at": now, "sig": sig, **({} if free is None else {"free": str(free)[:MAX_FREE]})}
            old = now - MAX_AGE_DAYS * 86400e3
            items = {k: v for k, v in items.items() if v["at"] >= old
                     and (k == key or open_loop_ids is None or not k.startswith("l:") or k[2:] in open_loop_ids)}
            if len(items) > MAX_ITEMS:
                items = dict(sorted(items.items(), key=lambda kv: kv[1]["at"])[-MAX_ITEMS:])
            prev, self.items = self.items, items
            try:
                self._write()
            except AnsweredError:
                self.items = prev
                raise
            return {"ok": True, "key": key, "at": now}

    def status(self, key, sig):
        """(answered_at ms or None, reasked): answered = mark with this fingerprint; reasked = mark
        with another fingerprint (the Producer rewrote the question after the answer)."""
        with self.lock:
            m = self._load().get(key)
        if not m:
            return None, False
        return (m["at"], False) if m["sig"] == sig else (None, True)

    def free(self, key, sig):
        """Text of the free answer given to this question, None if there is none."""
        with self.lock:
            m = self._load().get(key) or {}
        return m.get("free") if m.get("sig") == sig else None

    def annotate(self, loops, tasks):
        """Adds `dsig` (fingerprint the browser sends back with its answer), `answered_at`, `free` and `reasked` to the
        open registry items and to the worker questions still waiting (in place)."""
        for prefix, rows, fn in (("l:", loops, loop_sig), ("t:", tasks, task_sig)):
            for r in rows:
                if prefix == "t:" and (r.get("state") != "needs_input" or r.get("answered")):
                    continue
                r["dsig"] = fn(r)
                key = prefix + str(r.get("id"))
                r["answered_at"], r["reasked"] = self.status(key, r["dsig"])
                r["free"] = self.free(key, r["dsig"])
        return loops, tasks
