"""Pen drawing on the desk background, shared by all PCs.

Kept apart from the layout (which is rewritten in full by each browser) and merged stroke
by stroke: a browser only sends its operations (strokes added, ids erased), never
the whole; an erased stroke leaves a mark ("gone") that prevents any older copy from
bringing it back. Each change increments "rev", published in /api/state: the other tabs
re-read the drawing without reloading the page.

File: ink.json next to layout.json (same folders: ~/.dispatch/web, fall back to ~/.dispatch/files)
= {"version": 1, "rev", "at", "strokes": [{"i", "p": [x0, y0, ...]}], "gone": [id...]}; atomic
write into the first writable folder; read: the file with the highest "rev"."""
import datetime as dt
import json
import os
import re
import threading
from pathlib import Path
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

MAX_POINTS = 15000  # same ceiling as INK_MAX in app.js
MAX_GONE = 20000    # erase marks kept (the oldest fall off)
MAX_OPS = 2000      # strokes or erasures per send
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
COORD = 10_000_000


class InkError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def _stroke(s):
    """Trait valide → {"i", "p"} (entiers), sinon None."""
    if not isinstance(s, dict) or not isinstance(s.get("i"), str) or not ID_RE.match(s["i"]):
        return None
    p = s.get("p")
    if not isinstance(p, list) or len(p) < 2 or len(p) % 2:
        return None
    out = []
    for v in p:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or abs(v) > COORD:
            return None
        out.append(int(round(v)))
    return {"i": s["i"], "p": out}


def _points(strokes):
    return sum(len(s["p"]) // 2 for s in strokes)


class Store:
    def __init__(self, paths, seed=None):
        """paths: paths of ink.json (first = main). seed() -> list of strokes, read only once
        if no file exists yet (taking over the drawing filed in the layout)."""
        self.paths = [Path(p) for p in paths]
        self.seed = seed
        self.lock = threading.Lock()
        self.data = None

    @classmethod
    def beside(cls, layout_paths, seed=None):
        return cls([Path(p).with_name("ink.json") for p in layout_paths], seed)

    def _load(self):
        if self.data is not None:
            return self.data
        best = None
        for path in self.paths:
            try:
                d = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(d, dict) and isinstance(d.get("strokes"), list) and (best is None or int(d.get("rev") or 0) > best["rev"]):
                best = {"rev": int(d.get("rev") or 0), "at": d.get("at"),
                        "strokes": [s for s in map(_stroke, d["strokes"]) if s],
                        "gone": [g for g in d.get("gone") or [] if isinstance(g, str)]}
        if best is None:
            best = {"rev": 0, "at": None, "strokes": [], "gone": []}
            seeded = []
            try:
                seeded = [s for s in map(_stroke, (self.seed() if self.seed else None) or []) if s]
            except Exception:  # layout unreadable: nothing to take over
                pass
            if seeded:
                self.data = best
                self._apply(seeded, [])
                try:
                    self._write()
                except InkError:
                    pass  # kept in memory; written at the next successful change
        self.data = best
        return best

    def _write(self):
        body = json.dumps({"version": 1, **self.data}, ensure_ascii=False, separators=(",", ":"))
        errors = []
        for path in self.paths:
            tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(body)
                tmp.replace(path)
                return
            except OSError as e:
                errors.append(f"{path.parent} : {e.strerror or e}")
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
        raise InkError(503, i18n.t("srv.dessin_non_enregistre") + " ; ".join(errors) + ")")

    def _apply(self, add, dels):
        """-> True if something changed. Add: ignored if the id is already there or erased."""
        d = self.data
        gone = set(d["gone"])
        have = {s["i"] for s in d["strokes"]}
        changed = False
        dels = [i for i in dels if isinstance(i, str) and ID_RE.match(i) and i not in gone]
        if dels:
            drop = set(dels)
            d["strokes"] = [s for s in d["strokes"] if s["i"] not in drop]
            d["gone"] = (d["gone"] + dels)[-MAX_GONE:]
            gone |= drop
            changed = True
        new = [s for s in add if s["i"] not in have and s["i"] not in gone]
        seen = set()
        new = [s for s in new if not (s["i"] in seen or seen.add(s["i"]))]
        if new:
            if _points(d["strokes"]) + _points(new) > MAX_POINTS:
                raise InkError(413, i18n.t("srv.dessin_plein"))
            d["strokes"] = d["strokes"] + new
            changed = True
        if changed:
            d["rev"] += 1
            d["at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        return changed

    def rev(self):
        with self.lock:
            return self._load()["rev"]

    def get(self):
        """→ {"rev", "at", "strokes"}"""
        with self.lock:
            d = self._load()
            return {"rev": d["rev"], "at": d["at"], "strokes": d["strokes"]}

    def change(self, add=None, dels=None):
        """Applies operations ({add: [stroke], del: [id]}); -> {"ok", "rev", "at", "strokes"}."""
        if add is None:
            add = []
        if dels is None:
            dels = []
        if not isinstance(add, list) or not isinstance(dels, list) or len(add) + len(dels) > MAX_OPS:
            raise InkError(400, i18n.t("srv.operations_invalides"))
        strokes = [_stroke(s) for s in add]
        if any(s is None for s in strokes):
            raise InkError(400, i18n.t("srv.trait_invalide"))
        with self.lock:
            self._load()
            before = json.loads(json.dumps(self.data))
            try:
                if self._apply(strokes, dels):
                    self._write()
            except InkError:
                self.data = before
                raise
            d = self.data
            return {"ok": True, "rev": d["rev"], "at": d["at"], "strokes": d["strokes"]}

    def merge_legacy(self, strokes):
        """Drawing sent in a layout by a tab left on the old code: its unknown strokes
        are added (erased ones do not come back); full or invalid: ignored."""
        if not isinstance(strokes, list):
            return
        try:
            self.change(add=[s for s in map(_stroke, strokes) if s][:MAX_OPS])
        except InkError:
            pass
