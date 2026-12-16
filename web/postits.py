"""Post-its (« pense-bêtes ») of the desk: short Markdown notes written by the Director or the Producer — docs/postits.md.

Like the boxes (boxes.py): kept apart from the layout (the layout only holds the open window `n:<id>` and its place)
and modified by **operations** applied one by one under a lock: two PCs never overwrite each other. The Producer goes
through the same API (dispatch `postit` tool, `bureau_call`), never through the file.

Operations (POST /api/postits {ops: [...]}):
- new {title, body, by}: the server makes the id (`n` + 8 hex) and returns it in `ids`;
- edit {id, title?, body?, mt, by}: refused (409) when `mt` (last change the editor started from) is no longer the
  note's: the change made elsewhere is kept, the caller keeps its text;
- del {id}: marked `gone` (restored by "Undo" = undel), removed from the file after GONE_KEEP, its id kept in `dead`;
- undel {id}.

File: postits.json next to layout.json (= {"version": 1, "rev", "at", "notes": [...], "dead": [...]}), atomic write
into the first writable folder; read: the file with the highest "rev" (an invalid one is copied to
<name>.illisible-<date> first, like boxes.json). Note: {id, title, body, by, at, mt, mby, gone?}
(`at`, `mt`, `gone`: epoch milliseconds; `mt` strictly increases at each change of the note; `by` / `mby`: who created
it / changed it last, "director" or "producer"). Each change increments `rev`, published in /api/state (`postits_rev`)."""
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "dispatch")  # dispatch/i18n.py: texts of the engine
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

MAX_NOTES = 300       # live notes
MAX_OPS = 20          # operations per send
TITLE_MAX = 120
BODY_MAX = 20000
GONE_KEEP = 7 * 86400  # deleted note kept 7 days (Undo, « Supprimés » of the list, other PC offline), then removed
MAX_DEAD = 5000
ID_RE = re.compile(r"^n[0-9a-f]{8}$")
WHO = ("director", "producer")


class PostitError(Exception):
    def __init__(self, code, msg, **extra):
        super().__init__(msg)
        self.code = code
        self.extra = extra  # added to the JSON response (409: the current note)


def _title(v):
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()


def _body(v):
    return str(v if v is not None else "").replace("\r\n", "\n").replace("\r", "\n")


def _who(v):
    return v if v in WHO else "director"


def _ms():
    return int(time.time() * 1000)


class Store:
    def __init__(self, paths, clock=_ms):
        self.paths = [Path(p) for p in paths]
        self.lock = threading.Lock()
        self.clock = clock  # epoch ms
        self.data = None
        self.doubt = None  # an existing file was invalid at load: set aside (<name>.illisible-<date>)

    @classmethod
    def beside(cls, layout_paths, **kw):
        return cls([Path(p).with_name("postits.json") for p in layout_paths], **kw)

    def _load(self):
        if self.data is not None:
            return self.data
        best = None
        for path in self.paths:
            try:
                raw = path.read_text(encoding="utf-8")
            except (OSError, ValueError):
                continue  # absent or unreadable: the other copy, else empty
            try:
                d = json.loads(raw)
            except ValueError:
                d = None
            if not (isinstance(d, dict) and isinstance(d.get("notes"), list)):
                self.doubt = i18n.t("srv.invalide_copie_gardee", path, self._aside(path, raw))  # before the next write replaces it
                continue
            if best is None or int(d.get("rev") or 0) > best["rev"]:
                best = {"rev": int(d.get("rev") or 0), "at": d.get("at"),
                        "notes": [n for n in d["notes"] if isinstance(n, dict) and ID_RE.match(str(n.get("id", "")))],
                        "dead": [x for x in d.get("dead") or [] if isinstance(x, str)]}
        self.data = best or {"rev": 0, "at": None, "notes": [], "dead": []}
        return self.data

    @staticmethod
    def _aside(path, raw):
        """Invalid file set aside before being rewritten (manual recovery) -> path or failure reason."""
        dest = path.with_name(f"{path.name}.illisible-{time.strftime('%Y%m%d-%H%M%S')}")
        try:
            dest.write_text(raw, encoding="utf-8")
            return str(dest)
        except OSError as e:
            return i18n.t("srv.impossible", e.strerror or e)

    def _write(self):
        body = json.dumps({"version": 1, **self.data}, ensure_ascii=False, separators=(",", ":"))
        errors = []
        for path in self.paths:
            tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(body, encoding="utf-8")
                tmp.replace(path)
                return
            except OSError as e:
                errors.append(f"{path.parent}: {e.strerror or e}")
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
        raise PostitError(503, i18n.t("srv.pi_non_enregistres", "; ".join(errors)))

    def _note(self, nid, alive=True):
        for n in self.data["notes"]:
            if n["id"] == nid and (not alive or not n.get("gone")):
                return n
        return None

    def _check(self, title, body):
        if len(title) > TITLE_MAX:
            raise PostitError(413, i18n.t("srv.pi_titre_trop_long", TITLE_MAX))
        if len(body) > BODY_MAX:
            raise PostitError(413, i18n.t("srv.pi_texte_trop_long", BODY_MAX))

    def _apply(self, op, now, ids):
        """One operation -> True if it changed something. Invalid: PostitError (400, 404, 409, 413)."""
        if not isinstance(op, dict):
            raise PostitError(400, i18n.t("srv.operation_invalide"))
        kind, d = op.get("op"), self.data
        if kind == "new":
            title, body = _title(op.get("title")), _body(op.get("body"))
            self._check(title, body)
            if not title.strip() and not body.strip():
                raise PostitError(400, i18n.t("srv.pi_vide"))
            if sum(1 for n in d["notes"] if not n.get("gone")) >= MAX_NOTES:
                raise PostitError(413, i18n.t("srv.pi_au_plus", MAX_NOTES))
            while True:
                nid = "n" + secrets.token_hex(4)
                if nid not in d["dead"] and not self._note(nid, alive=False):
                    break
            who = _who(op.get("by"))
            d["notes"].append({"id": nid, "title": title, "body": body, "by": who, "at": now, "mt": now, "mby": who})
            ids.append(nid)
            return True
        nid = str(op.get("id", ""))
        if not ID_RE.match(nid):
            raise PostitError(400, i18n.t("srv.pi_id_invalide"))
        if kind == "undel":
            n = self._note(nid, alive=False)
            if not n or not n.get("gone"):
                return False  # already restored, or removed for good (id in dead)
            n.pop("gone", None)
            return True
        n = self._note(nid)
        if kind == "del":
            if not n:
                return False  # already deleted (other PC, resend)
            n["gone"] = now
            return True
        if kind == "edit":
            if not n:
                raise PostitError(404, i18n.t("srv.pi_introuvable", nid))
            if op.get("mt") != n["mt"]:
                raise PostitError(409, i18n.t("srv.pi_modifie_ailleurs"), note=json.loads(json.dumps(n)))
            title = _title(op["title"]) if "title" in op else n["title"]
            body = _body(op["body"]) if "body" in op else n["body"]
            self._check(title, body)
            if not title.strip() and not body.strip():
                raise PostitError(400, i18n.t("srv.pi_vide"))
            if (title, body) == (n["title"], n["body"]):
                return False
            n["title"], n["body"] = title, body
            n["mt"] = max(now, n["mt"] + 1)  # strictly increasing: a stale editor is always refused
            n["mby"] = _who(op.get("by"))
            return True
        raise PostitError(400, i18n.t("srv.operation_inconnue"))

    def _purge(self, now):
        """Notes deleted for more than GONE_KEEP: removed, id kept in dead."""
        d, keep = self.data, []
        for n in d["notes"]:
            g = n.get("gone")
            if g and (not isinstance(g, (int, float)) or now - g > GONE_KEEP * 1000):
                d["dead"] = (d["dead"] + [n["id"]])[-MAX_DEAD:]
            else:
                keep.append(n)
        if len(keep) != len(d["notes"]):
            d["notes"] = keep
            return True
        return False

    def rev(self):
        with self.lock:
            return self._load()["rev"]

    def live(self, nid):
        """The note nid if it exists and is not deleted, else None."""
        with self.lock:
            self._load()
            n = self._note(str(nid or ""))
            return json.loads(json.dumps(n)) if n else None

    def _public(self):
        d = self.data
        return {"rev": d["rev"], "at": d["at"], "notes": json.loads(json.dumps(d["notes"]))}

    def get(self):
        """{rev, at, notes}: live notes and those deleted less than GONE_KEEP ago (`gone` set: Undo)."""
        with self.lock:
            self._load()
            if self._purge(self.clock()):
                self.data["rev"] += 1
                self.data["at"] = self.clock()
                try:
                    self._write()
                except PostitError:
                    pass
            return self._public()

    def change(self, ops):
        """Applies the operations in order; -> {"ok", "rev", "at", "notes", "ids"} (ids: of the created notes).
        One invalid: nothing applied."""
        if not isinstance(ops, list) or not ops or len(ops) > MAX_OPS:
            raise PostitError(400, i18n.t("srv.operations_invalides"))
        with self.lock:
            self._load()
            before = json.loads(json.dumps(self.data))
            now, ids = self.clock(), []
            try:
                changed = False
                for op in ops:
                    changed = self._apply(op, now, ids) or changed
                changed = self._purge(now) or changed
                if changed:
                    self.data["rev"] += 1
                    self.data["at"] = now
                    self._write()
            except PostitError:
                self.data = before
                raise
            return {"ok": True, "ids": ids, **self._public()}
