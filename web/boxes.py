"""Card boxes created by the Director, shared by all PCs.

Kept apart from the layout (rewritten in full by each
browser) and modified by **operations** (create, name, place, delete / restore, file a
card at a spot, take it out), applied one by one under a lock: two PCs never overwrite each other.
Each card carries its order key `o` (number): reordering = changing the key of a single card.
A card is in a single box only: filing it elsewhere removes it from the other. Deleted box:
marked `gone` (restored by "Undo"), removed from the file after GONE_KEEP; its identifier stays
in `dead`: no older operation brings it back. Each change increments `rev`,
published in /api/state (`boxes_rev`).

File: boxes.json next to layout.json (= {"version": 1, "rev", "at", "boxes": [...], "dead": [...]}),
atomic write into the first writable folder; read: the file with the highest "rev".

Keep: copy on the host of the files filed in a box (task files, attachments),
which escapes the purges (14 d on the PCs, 30 d for attachments, 7 d of cache); deleted when
no box contains the file any more. The copies older than this cleanup are first set aside, once
(<root>/aside, never purged: docs/architecture.md#box-copies-set-aside)."""
import datetime as dt
import json
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

MAX_BOXES = 100
MAX_ITEMS = 500       # cards per box
MAX_OPS = 200         # operations per send
MAX_ITEM_BYTES = 4000  # header of a card (JSON)
NAME_MAX = 60
GONE_KEEP = 86400     # deleted box kept 1 day (Undo, other PC offline), then removed
MAX_DEAD = 5000
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
# Key of a card = id of its window: r:<task>, t:<task>, mt:<meeting>, d:t:<task> / d:l:<id> (decision: opens "To decide"),
# g:<message> (gallery of images of a Producer message), f:<task>:<n>, u:<date>/<name>, n:<id> (post-it, web/postits.py),
# m:<id> (mind map, web/mindmaps.py), <prefix>:<name> with a prefix of 3 letters or more = window of a module
# (desk.window `box`, docs/modules.md)
KEY_RE = re.compile(r"^(?:r|t|mt):[\w-]{1,64}$|^[nm]:[\w-]{1,40}$|^d:[tl]:[\w.-]{1,80}$|^g:[\w-]{1,80}$|^f:[\w-]{1,64}:\d{1,3}$|^u:\d{4}-\d{2}-\d{2}/[\w][\w.-]{0,100}$"
                    r"|^[a-z][a-z0-9-]{2,39}:[\w][\w.-]{0,63}$"
                    r"|^u:h:(?!.*\.\.)[\w][\w./-]{0,200}$")  # u:h:... = file of the host under ~/.dispatch/files
COORD = 10_000_000


class BoxError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def _num(v, lim=COORD):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) <= lim


def _name(v):
    s = re.sub(r"\s+", " ", str(v or "")).strip()[:NAME_MAX]
    return s or i18n.t("html.nouvelle_boite")


def _item(it):
    """Card header coming from the browser: short JSON dict, otherwise None (shown as is, escaped on the client side)."""
    if not isinstance(it, dict):
        return None
    try:
        body = json.dumps(it, ensure_ascii=False)
    except (TypeError, ValueError):
        return None
    return json.loads(body) if len(body) <= MAX_ITEM_BYTES else None


def backup_once(path, tag="avant-identite"):
    """Copy of the file before its first reformatting (<name>.<tag>), never overwritten."""
    dest = Path(path).with_name(f"{Path(path).name}.{tag}")
    if not dest.exists():
        try:
            shutil.copy2(path, dest)
        except OSError:
            pass
    return dest


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, paths, on_change=None, canon=None, fix=None):
        self.paths = [Path(p) for p in paths]
        self.lock = threading.Lock()
        self.data = None
        self.doubt = None  # file present but unreadable at load: copies never deleted (trusted)
        self.on_change = on_change  # called (outside the lock) with the file cards still filed
        # Card identity: canon(key) → canonical key; fix(data) → number of keys put back
        # reformatted (migration at load, backup <file>.avant-identite before the first write)
        self.canon = canon or (lambda k: k)
        self.fix = fix

    @classmethod
    def beside(cls, layout_paths, on_change=None, canon=None, fix=None):
        return cls([Path(p).with_name("boxes.json") for p in layout_paths], on_change, canon, fix)

    def _load(self):
        if self.data is not None:
            return self.data
        best = None
        for path in self.paths:
            try:
                raw = path.read_text()
            except FileNotFoundError:
                continue
            except OSError as e:
                self.doubt = i18n.t("srv.illisible_raison", path, e.strerror or e)
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                d = None
            if not (isinstance(d, dict) and isinstance(d.get("boxes"), list)):
                self.doubt = i18n.t("srv.invalide_copie_gardee", path, self._aside(path, raw))
                continue
            if best is None or int(d.get("rev") or 0) > best["rev"]:
                best = {"rev": int(d.get("rev") or 0), "at": d.get("at"),
                        "boxes": [b for b in d["boxes"] if isinstance(b, dict) and ID_RE.match(str(b.get("id", "")))],
                        "dead": [x for x in d.get("dead") or [] if isinstance(x, str)]}
        self.data = best or {"rev": 0, "at": None, "boxes": [], "dead": []}
        if self.fix and best:
            try:
                changed = self.fix(self.data)
            except Exception:  # noqa: BLE001  (documents index unreadable: boxes as they are)
                changed = 0
            if changed:
                for path in self.paths:
                    if path.is_file():
                        backup_once(path)
                self.data["rev"] += 1
                self.data["at"] = _now()
                try:
                    self._write()
                except BoxError:
                    pass
        return self.data

    @staticmethod
    def _aside(path, raw):
        """Invalid file set aside before being rewritten (manual recovery) -> path or failure reason."""
        dest = path.with_name(f"{path.name}.illisible-{time.strftime('%Y%m%d-%H%M%S')}")
        try:
            dest.write_text(raw)
            return str(dest)
        except OSError as e:
            return i18n.t("srv.impossible", e.strerror or e)

    def trusted(self):
        """False if an existing boxes.json could not be read: the list of filed cards may be incomplete."""
        with self.lock:
            self._load()
            return self.doubt is None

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
        raise BoxError(503, i18n.t("srv.boites_non_enregistrees") + " ; ".join(errors) + ")")

    def _box(self, bid, alive=True):
        for b in self.data["boxes"]:
            if b["id"] == bid and (not alive or not b.get("gone")):
                return b
        return None

    def _apply(self, op, now):
        """One operation -> True if it changed something. Invalid: BoxError(400)."""
        if not isinstance(op, dict):
            raise BoxError(400, i18n.t("srv.operation_invalide"))
        kind, bid = op.get("op"), str(op.get("id", ""))
        if not ID_RE.match(bid):
            raise BoxError(400, i18n.t("srv.identifiant_de_boite_invalide"))
        d = self.data
        if kind == "new":
            if bid in d["dead"] or self._box(bid, alive=False):
                return False  # already created (resend) or deleted for good
            if sum(1 for b in d["boxes"] if not b.get("gone")) >= MAX_BOXES:
                raise BoxError(413, i18n.t("srv.boites_au_plus", MAX_BOXES))
            x, y = op.get("x", 0), op.get("y", 0)
            if not (_num(x) and _num(y)):
                raise BoxError(400, i18n.t("srv.position_invalide"))
            d["boxes"].append({"id": bid, "name": _name(op.get("name")), "x": round(x), "y": round(y), "at": now, "items": []})
            return True
        b = self._box(bid)
        if kind == "undel":
            b = self._box(bid, alive=False)
            if not b or not b.get("gone"):
                return False
            b.pop("gone", None)
            return True
        if not b:
            return False  # box deleted or unknown: operation without effect (other PC lagging)
        if kind == "name":
            name = _name(op.get("name"))
            if b["name"] == name:
                return False
            b["name"] = name
            return True
        if kind == "at":
            x, y = op.get("x"), op.get("y")
            if not (_num(x) and _num(y)):
                raise BoxError(400, i18n.t("srv.position_invalide"))
            if [b["x"], b["y"]] == [round(x), round(y)]:
                return False
            b["x"], b["y"] = round(x), round(y)
            return True
        if kind == "del":
            b["gone"] = now
            return True
        key = str(op.get("key", ""))
        if not KEY_RE.match(key):
            raise BoxError(400, i18n.t("srv.fiche_invalide"))
        key = self.canon(key)  # document delivered several times: a single card (tab left on the old code)
        if kind == "out":
            n = len(b["items"])
            b["items"] = [x for x in b["items"] if x["key"] != key]
            return len(b["items"]) != n
        if kind == "put":
            o = op.get("o")
            if not _num(o, 1e15):
                raise BoxError(400, i18n.t("srv.ordre_invalide"))
            mine = next((x for x in b["items"] if x["key"] == key), None)
            it = _item(op.get("it")) if op.get("it") is not None else None
            if op.get("it") is not None and it is None:
                raise BoxError(400, i18n.t("srv.en_tete_de_fiche_invalide"))
            if key.startswith("f:") and isinstance(it, dict) and isinstance(it.get("f"), dict):
                it["f"]["doc"] = key
            if not mine and it is None:
                return False  # filing of a card the box does not have, without a header: nothing to file
            changed = False
            for other in d["boxes"]:  # a single box per card
                if other is not b and any(x["key"] == key for x in other["items"]):
                    other["items"] = [x for x in other["items"] if x["key"] != key]
                    changed = True
            if mine:
                if mine["o"] != o or (it is not None and it != mine.get("it")):
                    mine["o"] = o
                    if it is not None:
                        mine["it"] = it
                    changed = True
                return changed
            if len(b["items"]) >= MAX_ITEMS:
                raise BoxError(413, i18n.t("srv.fiches_par_boite_au_plus", MAX_ITEMS))
            b["items"].append({"key": key, "o": o, "it": it, "at": now})
            return True
        raise BoxError(400, i18n.t("srv.operation_inconnue"))

    def _purge(self, now_ts):
        """Boxes deleted for more than GONE_KEEP: removed, identifier kept in dead."""
        d, keep = self.data, []
        for b in d["boxes"]:
            g = b.get("gone")
            try:
                old = g and now_ts - dt.datetime.fromisoformat(g).timestamp() > GONE_KEEP
            except ValueError:
                old = True
            if old:
                d["dead"] = (d["dead"] + [b["id"]])[-MAX_DEAD:]
            else:
                keep.append(b)
        if len(keep) != len(d["boxes"]):
            d["boxes"] = keep
            return True
        return False

    def files(self):
        """File cards still filed (restorable boxes included): {key: header}."""
        with self.lock:
            return self._files()

    def _files(self):
        out = {}
        for b in self._load()["boxes"]:
            for x in b["items"]:
                if x["key"][:2] in ("f:", "u:"):
                    out[x["key"]] = x.get("it") or {}
        return out

    def rev(self):
        with self.lock:
            return self._load()["rev"]

    def _public(self):
        d = self.data
        return {"rev": d["rev"], "at": d["at"], "boxes": d["boxes"]}

    def get(self):
        with self.lock:
            self._load()
            if self._purge(time.time()):
                d = self.data
                d["rev"] += 1
                d["at"] = _now()
                try:
                    self._write()
                except BoxError:
                    pass
            return json.loads(json.dumps(self._public()))

    def change(self, ops):
        """Applies the operations in order; -> {"ok", "rev", "at", "boxes"}. One invalid: nothing applied."""
        if not isinstance(ops, list) or not ops or len(ops) > MAX_OPS:
            raise BoxError(400, i18n.t("srv.operations_invalides"))
        with self.lock:
            self._load()
            before = json.loads(json.dumps(self.data))
            now = _now()
            try:
                changed = False
                for op in ops:
                    changed = self._apply(op, now) or changed
                changed = self._purge(time.time()) or changed
                if changed:
                    self.data["rev"] += 1
                    self.data["at"] = now
                    self._write()
            except BoxError:
                self.data = before
                raise
            res = {"ok": True, **json.loads(json.dumps(self._public()))}
            kept = self._files() if changed else None
        if kept is not None and self.on_change:
            self.on_change(kept)
        return res


class Keep:
    """Copies of the filed files: <root>/t/<task>/<n>-<name> and <root>/u/<date>/<name>. sync(cards) copies what
    is missing (fetch_task(task, n) / fetch_upload(rel) -> local path) and deletes what is no longer filed;
    beyond QUOTA, no new copy. Several roots (like the layout: ~/.dispatch/web, fall back to
    ~/.dispatch/files as long as the installed unit does not allow web/): copy into the first writable one,
    read and clean up in all of them."""
    ASIDE = "aside"            # <root>/aside/t|u/...: copies found by the first cleanup, never deleted by the desk
    ASIDE_DONE = "aside.json"  # <root>/aside.json: written once they are all there; without it, no deletion in this root
    QUOTA = 2 * 1024 * 1024 * 1024

    def __init__(self, roots, fetch_task=None, fetch_upload=None):
        self.roots = [Path(r) for r in ([roots] if isinstance(roots, (str, os.PathLike)) else roots)]
        self.fetch_task, self.fetch_upload = fetch_task, fetch_upload
        self.lock = threading.Lock()
        self.errors = {}  # key -> message (last failed attempt)

    def _root(self):
        """Root to copy to: the first writable one."""
        for root in self.roots:
            try:
                root.mkdir(parents=True, exist_ok=True)
                probe = root / f".w{os.getpid()}"
                probe.write_bytes(b"")
                probe.unlink()
                return root
            except OSError:
                continue
        raise OSError(i18n.t("srv.aucun_dossier_inscriptible_pour_les_copi") + ", ".join(map(str, self.roots)) + ")")

    def _path(self, key, root=None):
        """-> (existing copy or None, copy folder in root, otherwise in the 1st root)."""
        for r in ([root] if root else self.roots):
            if key.startswith("f:"):
                _, task, n = key.split(":")
                d = r / "t" / task
                hits = sorted(f for f in d.glob(f"{int(n)}-*") if not f.name.endswith(".part")) if d.is_dir() else []
                if hits:
                    return hits[0], d
            else:
                p = r / "u" / key[2:]
                if p.is_file():
                    return p, p.parent
        r = root or self.roots[0]
        return None, (r / "t" / key.split(":")[1] if key.startswith("f:") else (r / "u" / key[2:]).parent)

    def task_file(self, task, n):
        p, _ = self._path(f"f:{task}:{int(n)}")
        return p

    def upload(self, rel):
        p, _ = self._path("u:" + rel)
        return p

    def size(self):
        return sum(f.stat().st_size for r in self.roots for top in ("t", "u") for f in (r / top).rglob("*") if f.is_file())

    def _set_aside(self, root):
        """Before the first cleanup of a root: hard link of every copy under aside/ (no space used, nothing moved; the
        content outlives the deletion of the copy). -> number of copies set aside, None if already done.
        Raises OSError if a single one is missing: the caller then deletes nothing in this root."""
        if (root / self.ASIDE_DONE).is_file():
            return None

        def stop(e):
            raise e  # unreadable folder: incomplete list
        n = 0
        for top in ("t", "u"):
            if not (root / top).exists():
                continue
            for folder, _, names in os.walk(root / top, onerror=stop):
                for name in names:
                    src = Path(folder) / name
                    dest = root / self.ASIDE / src.relative_to(root)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if not dest.exists():
                        os.link(src, dest)
                    if not os.path.samefile(src, dest):
                        raise FileExistsError(f"{dest}: another file")
                    n += 1
        return n

    def _clean(self, root, want, prune):
        """Deletes the copies that are no longer filed (prune), leftover copies and duplicates from another root."""
        filed = {self._path(key)[0] for key in want}
        for f in list(root.glob("t/*/*")) + list((root / "u").rglob("*")):
            try:
                if not f.is_file():
                    continue
                key = (f"f:{f.parent.name}:{f.name.split('-', 1)[0]}" if f.is_relative_to(root / "t")
                       else "u:" + f.relative_to(root / "u").as_posix())
                if (prune and f not in filed) or f.name.endswith(".part") or self._path(key)[0] != f:
                    f.unlink(missing_ok=True)
            except (OSError, ValueError):
                continue  # this one stays, the others are still cleaned
        for d in sorted((d for top in ("t", "u") for d in (root / top).rglob("*") if d.is_dir()), reverse=True):
            try:
                d.rmdir()  # refused by the system when not empty; deepest first
            except OSError:
                continue

    def _refused(self, root, e):
        print(i18n.t("srv.boites_mise_de_cote_en_echec", root, repr(e)), file=sys.stderr, flush=True)

    def sync(self, kept, prune=True):
        """kept: {key: header} of the filed file cards. -> {key: "ok" | error message}.
        prune=False (boxes.json unreadable: list possibly incomplete): no copy removed for not being filed."""
        res = {}
        with self.lock:
            ready = {}  # root -> copies just set aside (None: done before); absent = no deletion there
            for r in self.roots:
                try:
                    ready[r] = self._set_aside(r)
                except OSError as e:
                    self._refused(r, e)
            want = set()
            for key in kept:
                if not KEY_RE.match(key) or key[:2] not in ("f:", "u:"):
                    continue
                want.add(key)
                have, _ = self._path(key)
                if have:
                    res[key] = "ok"
                    continue
                try:
                    root = self._root()
                    folder = self._path(key, root)[1]
                    if self.size() > self.QUOTA:
                        raise OSError(i18n.t("srv.quota_des_copies_atteint"))
                    if key.startswith("f:"):
                        _, task, n = key.split(":")
                        src = self.fetch_task(task, int(n)) if self.fetch_task else None
                        name = re.sub(r"[^\w.-]", "_", Path(str(src)).name)[-120:] if src else ""
                        dest = folder / f"{int(n)}-{re.sub(r'^[0-9]+-', '', name) or 'file'}"
                    else:
                        src = self.fetch_upload(key[2:]) if self.fetch_upload else None
                        dest = root / "u" / key[2:]
                    if not src:
                        raise OSError(i18n.t("srv.fichier_introuvable"))
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    tmp = dest.with_name(dest.name + ".part")
                    shutil.copyfile(src, tmp)
                    tmp.replace(dest)
                    res[key] = "ok"
                    self.errors.pop(key, None)
                except Exception as e:  # PC off, file purged...: retried at the next change
                    res[key] = self.errors[key] = str(e) or e.__class__.__name__
            for r, n in ready.items():
                try:
                    if not r.is_dir():
                        continue
                    if n is not None:
                        done = r / self.ASIDE_DONE
                        tmp = done.with_name(done.name + ".tmp")
                        tmp.write_text(json.dumps({"at": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "copies": n}))
                        tmp.replace(done)
                        if n:
                            print(i18n.t("srv.boites_mises_de_cote", n, r / self.ASIDE), file=sys.stderr, flush=True)
                    self._clean(r, want, prune)
                except OSError as e:
                    self._refused(r, e)
        return res
