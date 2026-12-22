"""Identity of the desk cards.

A card = one key, set by the server at creation, the same everywhere (window, automatic box,
Director's box, layout, other PC): r:<task>, t:<task>, mt:<meeting>, d:t:<task> / d:l:<id>, g:<message> (gallery),
u:<date>/<name>, and for a document delivered by a task (FICHIER: line) f:<task>:<n> of its **first
delivery**. The same document delivered again = the same card, in several versions:
  - same machine and same path (another task, or the Producer, cites the same file);
  - or same file name in the same task lineage (follow-up by follow_up: meta.parent), for example
    outputs\\<task>\\x.md then Documents\\x.md, or x.md redone by the follow-up of a task.
The key never changes: it only depends on older tasks (task folders are not purged).

Docs: index of the documents read from ~/.dispatch/tasks (re-read only for the changed tasks).
fix_layout / fix_boxes: put the keys of a layout or of boxes back to the canonical form and merge
duplicates (migration of existing cards, tab left on the old code)."""
import json
import os
import re
import threading
import time
from pathlib import Path

import files

FILE_KEY = re.compile(r"^f:([\w-]{1,64}):(\d{1,3})$")
MAX_VERS = 20  # versions sent to the browser per document (the most recent)


class Docs:
    def __init__(self, root, read_meta, read_output, every=2.0):
        self.root = Path(root)
        self.read_meta, self.read_output = read_meta, read_output
        self.every = every
        self.lock = threading.Lock()
        self.cache = {}     # dossier -> (signature, {id, started, machine, parent, files})
        self.checked = 0.0
        self.doc_of = {}    # f:<task>:<n> -> canonical key
        self.vers = {}      # canonical key -> [{task, n, name, path, at}] (oldest first)
        self.gen = 0        # increments when the index changes (copies of the filed cards to review)

    @staticmethod
    def _sig(d):
        sig = []
        for name in ("meta.json", "out.json", "exit"):
            try:
                st = (d / name).stat()
                sig.append((st.st_mtime_ns, st.st_size))
            except OSError:
                sig.append(None)
        return tuple(sig)

    def _entry(self, d):
        meta = self.read_meta(d)
        try:
            out = self.read_output(d) if (d / "exit").exists() or meta.get("cancelled") else None
        except (OSError, ValueError):
            out = None
        found = files.task_extract(out, meta) if out else []
        return {"id": str(meta.get("task_id") or d.name), "started": str(meta.get("started") or ""),
                "machine": str(meta.get("machine") or ""), "parent": meta.get("parent") if isinstance(meta.get("parent"), str) else None,
                "files": [(f["n"], f["path"], f["name"]) for f in found]}

    def refresh(self, force=False):
        with self.lock:
            now = time.monotonic()
            if not force and now - self.checked < self.every and self.checked:
                return
            self.checked = now
            try:
                dirs = [d for d in self.root.iterdir() if (d / "meta.json").exists()]
            except OSError:
                dirs = []
            changed = set(self.cache) - set(dirs)
            for d in changed:
                del self.cache[d]
            for d in dirs:
                sig = self._sig(d)
                old = self.cache.get(d)
                if old and old[0] == sig:
                    continue
                try:
                    self.cache[d] = (sig, self._entry(d))
                except (OSError, ValueError):
                    continue
                if not old or old[1]["files"] != self.cache[d][1]["files"]:
                    changed.add(d)
            if changed:
                self._index()

    def _index(self):
        ents = {e["id"]: e for _, e in self.cache.values()}

        def root(e):
            seen = set()
            while e["parent"] and e["parent"] in ents and e["id"] not in seen:
                seen.add(e["id"])
                e = ents[e["parent"]]
            return e["id"]

        by_path, by_name, doc_of, vers = {}, {}, {}, {}
        for e in sorted(ents.values(), key=lambda e: (e["started"], e["id"])):
            r = root(e) if e["files"] else None
            for n, path, name in e["files"]:
                key = f"f:{e['id']}:{n}"
                pk, nk = (e["machine"], path.lower()), (e["machine"], r, name.lower())
                doc = by_path.get(pk) or by_name.get(nk) or key
                by_path.setdefault(pk, doc)
                by_name.setdefault(nk, doc)
                doc_of[key] = doc
                vers.setdefault(doc, []).append({"task": e["id"], "n": n, "name": name, "path": path, "at": e["started"]})
        if doc_of != self.doc_of:
            self.gen += 1
        self.doc_of, self.vers = doc_of, vers

    def canon(self, key):
        """Canonical key of a card (unchanged if it is not a task document, or if it is unknown)."""
        if not isinstance(key, str) or not FILE_KEY.match(key):
            return key
        self.refresh()
        return self.doc_of.get(key, key)

    def versions(self, doc):
        self.refresh()
        return list(self.vers.get(doc, []))

    def annotate(self, task_id, entries):
        """Files of a task (files.public): + doc (canonical key) and vers (versions, if there are several)."""
        self.refresh()
        out = []
        for f in entries:
            f = dict(f)
            doc = self.doc_of.get(f"f:{f.get('task') or task_id}:{f['n']}")
            if doc:
                f["doc"] = doc
                v = self.vers.get(doc, [])
                if len(v) > 1:
                    f["vers"] = [{"task": x["task"], "n": x["n"], "at": x["at"], "path": x["path"]} for x in v[-MAX_VERS:]]
            out.append(f)
        return out

    def kept_keys(self, key):
        """Copies to keep for a filed document card: all its versions (nothing is lost if the PC is
        off when a new version arrives)."""
        if not key.startswith("f:"):
            return [key]
        vs = self.versions(self.canon(key))
        return [f"f:{v['task']}:{v['n']}" for v in vs[-MAX_VERS:]] or [key]


# ---------- back to canonical form (migration, tab left on the old code) ----------

def _file_key(f):
    if not isinstance(f, dict) or f.get("rel"):
        return None
    try:
        return f"f:{f['task']}:{int(f['n'])}"
    except (KeyError, TypeError, ValueError):
        return None


def item_key(it):
    """Card key of an automatic-box header (like boxWin on the browser side)."""
    if not isinstance(it, dict):
        return None
    k = it.get("k")
    if k in ("report", "task", "meet", "dec", "gal", "note", "mindmap"):
        return {"report": "r:", "task": "t:", "meet": "mt:", "dec": "d:", "gal": "g:", "note": "n:", "mindmap": "m:"}[k] + str(it.get("id"))
    if k == "mod":  # window of a module: its id is the key
        return str(it.get("id"))
    f = it.get("f")
    if isinstance(f, dict) and f.get("rel"):
        return "u:" + str(f["rel"])
    return (f or {}).get("doc") if isinstance(f, dict) and f.get("doc") else _file_key(f)


def fix_header(it, canon):
    """Document card header: f.doc = canonical key. -> True if changed."""
    f = it.get("f") if isinstance(it, dict) else None
    k = _file_key(f)
    if not k:
        return False
    c = canon(k)
    if f.get("doc") == c:
        return False
    f["doc"] = c
    return True


def fix_layout(lay, canon):
    """Layout: windows f:<task>:<n> renamed to the canonical key (duplicates merged: the foreground window
    wins), wins[..].doc set, automatic-box cards deduplicated, and removed if their window is
    open (a single place). -> number of changes (the layout is modified in place)."""
    if not isinstance(lay, dict) or not isinstance(lay.get("wins"), dict):
        return 0
    wins, pos = lay["wins"], lay.get("pos") if isinstance(lay.get("pos"), dict) else {}
    order = lay.get("order") if isinstance(lay.get("order"), list) else []
    n = 0
    rank = {k: i for i, k in enumerate(order)}
    groups = {}
    for k in [k for k in wins if k.startswith("f:") and isinstance(wins[k], dict)]:
        groups.setdefault(canon(k), []).append(k)
    for c, ks in groups.items():
        win = max(ks, key=lambda k: rank.get(k, -1))  # duplicates: the foreground window wins
        if ks != [c]:
            n += len(ks) - (c in ks and win == c)
            entry, at = wins[win], pos.get(win)
            for k in ks:
                wins.pop(k, None)
                pos.pop(k, None)
            wins[c] = entry
            if at is not None:
                pos[c] = at
        if wins[c].get("doc") != c:
            wins[c]["doc"] = c
            n += 1
    if order:
        new, seen = [], set()
        for k in reversed(order):  # foreground (end of the list) kept
            c = canon(k) if isinstance(k, str) and k.startswith("f:") else k
            if c in seen:
                continue
            seen.add(c)
            new.append(c)
        new.reverse()
        if new != order:
            lay["order"] = new
            n += 1
    box = wins.get("box")
    if isinstance(box, dict) and isinstance(box.get("items"), list):
        keep, seen = [], set()
        for it in box["items"]:
            if fix_header(it, canon):
                n += 1
            key = item_key(it)
            if key and (key in seen or key in wins):
                n += 1
                continue
            if key:
                seen.add(key)
            keep.append(it)
        box["items"] = keep
    return n


def fix_boxes(data, canon):
    """Director's boxes: canonical keys, f.doc headers, duplicates merged (within a box: the highest
    place; between two boxes: the last filing wins). -> number of changes (modified in place)."""
    n = 0
    last = {}  # key -> (filing date, box)
    for b in data.get("boxes") or []:
        items = []
        for x in sorted(b.get("items") or [], key=lambda x: x.get("o", 0)):
            k = x.get("key")
            c = canon(k)
            if c != k:
                x["key"] = c
                n += 1
            if isinstance(x.get("it"), dict) and fix_header(x["it"], canon):
                n += 1
            if any(y["key"] == c for y in items):
                n += 1
                continue
            items.append(x)
        if len(items) != len(b.get("items") or []):
            b["items"] = items
        for x in items:
            at = (not b.get("gone"), str(x.get("at") or ""))
            if x["key"] not in last or at > last[x["key"]][0]:
                last[x["key"]] = (at, b["id"])
    for b in data.get("boxes") or []:
        keep = [x for x in b["items"] if last.get(x["key"], (None, b["id"]))[1] == b["id"]]
        if len(keep) != len(b["items"]):
            n += len(b["items"]) - len(keep)
            b["items"] = keep
    return n


if __name__ == "__main__":  # index state: python3 web/fiches.py [~/.dispatch/tasks]
    import sys
    sys.path.insert(0, str(Path.home() / "dispatch"))
    import core  # noqa: E402
    docs = Docs(sys.argv[1] if len(sys.argv) > 1 else core.TASKS, core.read_meta, core.read_output)
    docs.refresh(force=True)
    multi = {k: v for k, v in docs.vers.items() if len(v) > 1}
    print(json.dumps({"files": len(docs.doc_of), "documents": len(docs.vers), "with_several_versions": multi},
                     ensure_ascii=False, indent=1))
    os._exit(0)
