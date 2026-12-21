"""Desk layout kept on the host (open windows, positions, z-order, map view...),
one per screen class: 'desktop' (shared between all PCs) and 'phone'. The browser sends it
in full with `base` (the "at" of the layout it starts from): a write coming from an outdated
layout (tab left open on the other PC) is refused (409) instead of overwriting; the browser re-reads
then the up-to-date layout, or forces the send if the Director is using it right now.

File: ~/.dispatch/web/layout.json = {"version": 1, "layouts": {class: {"at", "layout"}}},
written atomically (temporary file then rename). Fallback: as long as the installed unit does not allow
~/.dispatch/web, ~/.dispatch/files/layout.json (root of the PC files cache, never purged).
On read, for each class, the most recent entry ("at") of the files present.
Backups (docs/desk-layout.md): before a write replaces the file, a copy goes to <file>.bak1 (older ones shift to
.bak2 ... .bak<BACKUPS>, the oldest dropped), at most once every BACKUP_EVERY seconds: a burst of writes (a tab that
moves windows, a test browser on the real desk) uses one slot, so the layout from before the burst stays."""
import datetime as dt
import json
import os
import shutil
import threading
import time
from pathlib import Path
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

CLASSES = ("desktop", "phone")
MAX_BYTES = 256 * 1024  # serialized layout, per class
BACKUPS = 5  # layout.json.bak1 (newest) ... .bak5
BACKUP_EVERY = 600  # s: a new backup only if .bak1 is older than this


class LayoutError(Exception):
    def __init__(self, code, msg, **extra):
        super().__init__(msg)
        self.code = code
        self.extra = extra  # added to the JSON response (409: "at" of the kept layout)


def _read_one(path):
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}  # absent or unreadable: treated as empty (the next send replaces it)
    layouts = data.get("layouts") if isinstance(data, dict) else None
    if not isinstance(layouts, dict):
        return {}
    return {c: e for c, e in layouts.items() if c in CLASSES and isinstance(e, dict)}


AUTO_KEYS = {"rep": 400, "doc": 400, "meet": 200}
READ_MAX = 300  # `read` key: tasks read (History, archives), union like `auto`


def _union(a, b, cap):
    """Kept list a + received list b, without duplicates, arrival order (oldest first), cap latest."""
    seen = set(b)
    return ([x for x in a if x not in seen and not seen.add(x)] + b)[-cap:]


def merge_auto(prev, layout):
    """Union of the `auto` lists (merge_lists) and `read`."""
    layout = merge_lists(prev, layout)
    old = prev.get("read") if isinstance(prev, dict) else None
    new = layout.get("read") if isinstance(layout, dict) else None
    if isinstance(old, list):
        layout = {**layout, "read": _union(old, new if isinstance(new, list) else [], READ_MAX)}
    return layout


def merge_lists(prev, layout):
    """"Already opened on their own" lists (`auto` key: reports, documents, meetings): union of what is
    recorded and of what arrives, so that a browser left open on an old layout does not erase what
    another PC handled (a closed report does not come back). The rest of the layout: last write wins."""
    old = prev.get("auto") if isinstance(prev, dict) else None
    new = layout.get("auto") if isinstance(layout, dict) else None
    if not isinstance(old, dict):
        return layout
    if not isinstance(new, dict):  # tab left on the old code (no auto key): the kept list stays
        return {**layout, "auto": old}
    out = dict(new)
    for k, cap in AUTO_KEYS.items():
        a, b = old.get(k), new.get(k)
        if not isinstance(a, list):
            continue
        if not isinstance(b, list):  # null = "never" on the browser side: does not replace a known list
            out[k] = a[-cap:]
            continue
        out[k] = _union(a, b, cap)
    return {**layout, "auto": out}


def backup_path(path, i):
    return path.with_name(f"{path.name}.bak{i}")


def rotate_backups(path, keep=BACKUPS, every=BACKUP_EVERY, clock=None):
    """Copy of `path` to <path>.bak1 before it is replaced, older copies shifted, `keep` at most. Skipped if the file
    is absent or .bak1 is younger than `every` seconds. Never raises: a failed backup does not block the save.
    -> True if a copy was made."""
    try:
        if not path.is_file():
            return False
        first = backup_path(path, 1)
        now = time.time() if clock is None else clock()
        try:
            if now - first.stat().st_mtime < every:
                return False
        except OSError:
            pass  # no backup yet
        backup_path(path, keep).unlink(missing_ok=True)
        for i in range(keep - 1, 0, -1):
            src = backup_path(path, i)
            if src.exists():
                src.replace(backup_path(path, i + 1))
        tmp = first.with_name(f"{first.name}.{os.getpid()}.tmp")
        shutil.copyfile(path, tmp)
        os.utime(tmp, (now, now))  # age of the backup = moment it was taken
        tmp.replace(first)
        return True
    except OSError:
        return False


class Store:
    def __init__(self, paths, fix=None, clock=None):
        """paths: a path, a list, or a "main:fallback" string (MAESTRO_LAYOUT_FILE).
        Written to the first writable path; all of them are read.
        fix(layout) → number of changes: cards put back on their canonical key, at the
        load, on write (tab left on the old code) and once at startup (migrate)."""
        if isinstance(paths, (str, os.PathLike)):
            paths = str(paths).split(":")
        self.paths = [Path(p) for p in paths if str(p)]
        self.path = self.paths[0]
        self.lock = threading.Lock()
        self._ats = (None, {})  # (file signature, {class: at}): ats() re-read only if a file changed
        self.fix = fix
        self.clock = clock  # time.time by default (tests: injected, for the backup interval)

    def _fix(self, layout):
        if not self.fix or not isinstance(layout, dict):
            return 0
        try:
            return self.fix(layout)
        except Exception:  # noqa: BLE001  (documents index unreadable: layout as it is)
            return 0

    def _read(self):
        """Merge of the files present: per class, the entry with the most recent "at" (ISO UTC,
        comparable as text; on a tie, the first path)."""
        layouts = {}
        for path in self.paths:
            for cls, entry in _read_one(path).items():
                if cls not in layouts or str(entry.get("at") or "") > str(layouts[cls].get("at") or ""):
                    layouts[cls] = entry
        return layouts

    @staticmethod
    def _cls(cls):
        if cls not in CLASSES:
            raise LayoutError(400, i18n.t("srv.classe_d_ecran_inconnue", repr(cls)))
        return cls

    def get(self, cls):
        """→ {"layout": dict | None, "at": iso | None}"""
        entry = self._read().get(self._cls(cls)) or {}
        layout = entry.get("layout")
        self._fix(layout)
        return {"layout": layout if isinstance(layout, dict) else None, "at": entry.get("at")}

    def migrate(self):
        """Reformatting of the recorded layouts (backup <file>.avant-identite beforehand); "at" kept
        (an open tab is not taken for stale); -> number of changes."""
        with self.lock:
            layouts = self._read()
            n = sum(self._fix(e.get("layout")) for e in layouts.values())
            if n:
                for path in self.paths:
                    dest = path.with_name(path.name + ".avant-identite")
                    if path.is_file() and not dest.exists():
                        try:
                            shutil.copy2(path, dest)
                        except OSError:
                            pass
                self._write(layouts)
            return n

    def _write(self, layouts):
        body = json.dumps({"version": 1, "layouts": layouts}, ensure_ascii=False)
        errors = []
        for path in self.paths:
            tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(body)
                rotate_backups(path, clock=self.clock)
                tmp.replace(path)
                return
            except OSError as e:
                errors.append(f"{path.parent} : {e.strerror or e}")
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
        raise LayoutError(503, i18n.t("srv.disposition_non_enregistree") + " ; ".join(errors) + ")")

    def ats(self):
        """-> {class: at} of the kept layouts (for /api/state: a tab sees that another one wrote)."""
        sig = []
        for path in self.paths:
            try:
                st = path.stat()
                sig.append((str(path), st.st_mtime_ns, st.st_size))
            except OSError:
                sig.append((str(path), None, None))
        sig = tuple(sig)
        if self._ats[0] != sig:
            self._ats = (sig, {c: e.get("at") for c, e in self._read().items()})
        return dict(self._ats[1])

    def put(self, cls, layout, base=None, force=False):
        """Replaces the class's layout; -> {"ok": True, "at": iso}. `base`: "at" of the layout
        the browser starts from; different from the kept one (another tab has written since) -> 409, unless `force`.
        Without base (new browser, migration, offline fallback, old code): last write wins."""
        self._cls(cls)
        if not isinstance(layout, dict):
            raise LayoutError(400, i18n.t("srv.disposition_invalide"))
        if len(json.dumps(layout, ensure_ascii=False).encode()) > MAX_BYTES:
            raise LayoutError(413, i18n.t("srv.disposition_trop_grosse"))
        with self.lock:
            layouts = self._read()
            cur = str((layouts.get(cls) or {}).get("at") or "")
            if base and not force and cur and str(base) != cur:
                raise LayoutError(409, i18n.t("srv.disposition_changee_par_un_autre_onglet"), at=cur)
            at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="microseconds")
            if at <= cur:  # clock went back, same microsecond: "at" stays strictly increasing
                at = (dt.datetime.fromisoformat(cur) + dt.timedelta(microseconds=1)).isoformat(timespec="microseconds")
            prev = (layouts.get(cls) or {}).get("layout")
            layout = merge_auto(prev if isinstance(prev, dict) else None, layout)
            self._fix(layout)
            layouts[cls] = {"at": at, "layout": layout}
            self._write(layouts)
            return {"ok": True, "at": at}
