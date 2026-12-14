"""Steps ticked by the Director on the things to do ("To do" window), kept on the host: the same on every browser.

A registry item `kind: "action"` carries `steps` (written by the Producer, read-only for the desk). Ticking a step
is not an answer to the Producer: it is the Director's own checklist, shared between PC and phone. The mark carries
the fingerprint of the steps (`sig`): when the Producer rewrites them, the ticks start again from zero.

File: todo.json next to layout.json (same folders as answered.json) = {"version": 1, "items": {id: {"sig", "done": [i],
"at": ms}}}; atomic write into the first writable folder. Pruning at each change: ids that are no longer open
action items (registry readable only), at most MAX_ITEMS."""
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

ID_RE = re.compile(r"^[A-Za-z0-9._#-]{1,120}$")
SIG_RE = re.compile(r"^[0-9a-f]{8,64}$")
MAX_ITEMS = 300
MAX_STEPS = 100


class TodoError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def steps_sig(steps) -> str:
    return hashlib.sha1(json.dumps(list(steps or []), ensure_ascii=False).encode()).hexdigest()[:16]


class Store:
    def __init__(self, paths, clock=time.time):
        self.paths = [Path(p) for p in paths]
        self.lock = threading.Lock()
        self.clock = clock
        self.items = None

    @classmethod
    def beside(cls, layout_paths, **kw):
        return cls([Path(p).with_name("todo.json") for p in layout_paths], **kw)

    def _load(self):
        if self.items is not None:
            return self.items
        self.items = {}
        for path in self.paths:
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            items = d.get("items") if isinstance(d, dict) else None
            if isinstance(items, dict):
                self.items = {k: v for k, v in items.items() if ID_RE.match(str(k)) and isinstance(v, dict)
                              and SIG_RE.match(str(v.get("sig", ""))) and isinstance(v.get("done"), list)}
                break
        return self.items

    def _write(self):
        body = json.dumps({"version": 1, "items": self.items}, ensure_ascii=False)
        errors = []
        for path in self.paths:
            tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(body, encoding="utf-8")
                tmp.replace(path)
                return
            except OSError as e:
                errors.append(f"{path}: {e}")
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
        raise TodoError(503, "todo.json: " + "; ".join(errors))

    def done_of(self, iid, steps):
        """Indices ticked for this item, [] when the steps changed since."""
        with self.lock:
            m = self._load().get(str(iid))
        if not m or m["sig"] != steps_sig(steps):
            return []
        n = len(steps or [])
        return sorted({i for i in m["done"] if isinstance(i, int) and not isinstance(i, bool) and 0 <= i < n})

    def tick(self, iid, i, done, steps, open_ids=None):
        """Step i of item iid ticked (done=True) or unticked. steps = current steps of the item (the caller checked that
        it is an open action item). open_ids: ids of the open action items (None = registry unreadable: no pruning)."""
        iid = str(iid or "")
        if not ID_RE.match(iid):
            raise TodoError(400, "invalid id")
        if not isinstance(i, int) or isinstance(i, bool) or not steps or not 0 <= i < min(len(steps), MAX_STEPS):
            raise TodoError(400, "invalid step")
        sig = steps_sig(steps)
        with self.lock:
            items = dict(self._load())
            cur = items.get(iid)
            got = set(cur["done"]) if cur and cur["sig"] == sig else set()
            got.add(i) if done else got.discard(i)
            items[iid] = {"sig": sig, "done": sorted(x for x in got if isinstance(x, int) and 0 <= x < len(steps)),
                          "at": self.clock() * 1000}
            items = {k: v for k, v in items.items() if k == iid or open_ids is None or k in open_ids}
            if len(items) > MAX_ITEMS:
                items = dict(sorted(items.items(), key=lambda kv: kv[1].get("at", 0))[-MAX_ITEMS:])
            prev, self.items = self.items, items
            try:
                self._write()
            except TodoError:
                self.items = prev
                raise
            return {"ok": True, "id": iid, "steps_done": items[iid]["done"]}

    def annotate(self, loops):
        """Adds `steps_done` to the open action items carrying steps (in place)."""
        for r in loops:
            if r.get("kind") and r.get("steps"):
                r["steps_done"] = self.done_of(r.get("id"), r["steps"])
        return loops
