"""Mind maps of the desk: trees of ideas edited by the Director, proposed to by the Producer — docs/mindmap.md.

Like the post-its (postits.py): kept apart from the layout (the layout only holds the window `m:<id>` and its place),
changed by **operations** applied one by one under a lock, atomic write. A map is saved **whole** (`save`, with the
`mt` the editor started from, else 409). The Producer never changes an existing map: it creates maps (`new`) and
sends **proposals** (`propose`: a batch of operations and a sentence), kept in the map's `pending`, apart from its
`mt`; the Director accepts (`accept`, minus removed nodes) or refuses (`refuse`) them.

File: mindmaps.json next to layout.json = {"version": 1, "rev", "at", "maps": [Map], "dead": [id]}.
Map  = {id: "m" + 8 hex, rootId, nodes: {id: Node}, by, mby, at, mt, pmt, gone?, pending: [Prop]}
Node = {id, parentId | null, children: [id], text, side?: "left" | "right", color?, collapsed?, by?, at, mt}
Prop = {pid: "p" + 6 hex, by, at, note, ops: [Op]}
Op   = {op: "add", ref, parent, text, index?} | {op: "rename", id, text} | {op: "move", id, parent, index?} | {op: "del", id}
Times in epoch ms; `mt` (nodes) and `pmt` (pending) strictly increase at each change of the map; `rev` + 1 at each
change of the file, published in /api/state (`mindmaps_rev`)."""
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

MAX_MAPS = 300          # live maps
MAX_NODES = 2000        # nodes per map, root included
TEXT_MAX = 500          # characters of a node (blanks folded: one line)
MAX_PENDING = 20        # proposals waiting in a map
MAX_PROP_OPS = 100      # operations per proposal
NOTE_MAX = 300          # sentence of a proposal
MAX_OPS = 20            # operations per request
MAX_MAP_BYTES = 900_000  # serialized {rootId, nodes} (UTF-8): below MAX_BODY, so a map can always be saved
MAX_BODY = 1024 * 1024  # body of POST /api/mindmaps (app.py)
GONE_KEEP = 7 * 86400   # deleted map kept 7 days (Undo, other PC offline), then removed, id kept in dead
MAX_DEAD = 5000
ID_RE = re.compile(r"^m[0-9a-f]{8}$")
NODE_RE = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
PID_RE = re.compile(r"^p[0-9a-f]{6}$")
COLOR_RE = re.compile(r"^(?:#[0-9a-fA-F]{6}|[a-z][a-z0-9-]{0,19})$")  # palette token of the page, or #rrggbb
SIDES = ("left", "right")
WHO = ("director", "producer")
REASONS = ("gone", "dep", "root", "cycle", "limit", "removed")  # why an operation of a proposal was not applied


class MindmapError(Exception):
    def __init__(self, code, msg, **extra):
        super().__init__(msg)
        self.code = code
        self.extra = extra  # added to the JSON answer (409: the current map)


def _text(v):
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()


def _who(v, default="director"):
    return v if v in WHO else default


def _ms():
    return int(time.time() * 1000)


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _copy(x):
    return json.loads(json.dumps(x))


def _size(root, nodes):
    return len(json.dumps({"rootId": root, "nodes": nodes}, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _new_id(prefix, n, taken):
    while True:
        x = prefix + secrets.token_hex(n)
        if x not in taken:
            return x


def parse_outline(text):
    """Indented list -> [(depth, text)]. Blank lines skipped; tab = 4 columns; a leading "- ", "* ", "+ ", "1. " or
    "1) " is dropped; a line deeper than the previous one is its child whatever the jump; a shallower one goes back to the
    last line indented as much or less (docs/mindmap.md « Indented list »)."""
    out, stack = [], []  # stack: widths of the open ancestors
    for raw in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.expandtabs(4)
        body = line.lstrip(" ")
        if not body.strip():
            continue
        width = len(line) - len(body)
        body = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", body)
        while stack and stack[-1] >= width:
            stack.pop()
        out.append((len(stack), _text(body)))
        stack.append(width)
    return out


class Store:
    def __init__(self, paths, clock=_ms):
        self.paths = [Path(p) for p in paths]
        self.lock = threading.Lock()
        self.clock = clock  # epoch ms
        self.data = None
        self.doubt = None  # an existing file was invalid at load: set aside (<name>.illisible-<date>)

    @classmethod
    def beside(cls, layout_paths, **kw):
        return cls([Path(p).with_name("mindmaps.json") for p in layout_paths], **kw)

    # ---- file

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
            if not (isinstance(d, dict) and isinstance(d.get("maps"), list)):
                self.doubt = i18n.t("srv.invalide_copie_gardee", path, self._aside(path, raw))
                continue
            if best is None or int(d.get("rev") or 0) > best["rev"]:
                best = {"rev": int(d.get("rev") or 0), "at": d.get("at"),
                        "maps": [m for m in d["maps"] if isinstance(m, dict) and ID_RE.fullmatch(str(m.get("id", "")))
                                 and isinstance(m.get("nodes"), dict) and m.get("rootId") in m["nodes"]],
                        "dead": [x for x in d.get("dead") or [] if isinstance(x, str)]}
        self.data = best or {"rev": 0, "at": None, "maps": [], "dead": []}
        for m in self.data["maps"]:
            m.setdefault("pending", [])
            m.setdefault("pmt", m.get("mt", 0))
        return self.data

    @staticmethod
    def _aside(path, raw):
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
        raise MindmapError(503, i18n.t("srv.mm_non_enregistrees", "; ".join(errors)))

    # ---- maps

    def _find(self, mid, alive=True):
        for i, m in enumerate(self.data["maps"]):
            if m["id"] == mid and (not alive or not m.get("gone")):
                return i, m
        return None, None

    def _mid(self, op):
        mid = str(op.get("id", ""))
        if not ID_RE.fullmatch(mid):
            raise MindmapError(400, i18n.t("srv.mm_id_invalide"))
        return mid

    def _alive(self, mid):
        i, m = self._find(mid)
        if m is None:
            raise MindmapError(404, i18n.t("srv.mm_introuvable", mid))
        return i, _copy(m)  # changed on a copy, put back by index: the batch can be rolled back

    def _bump(self, m, key, now):
        m[key] = max(now, int(m.get(key) or 0) + 1)

    @staticmethod
    def _not_producer(op):
        if op.get("by") == "producer":
            raise MindmapError(403, i18n.t("srv.mm_producteur_propose"))

    def _check_size(self, root, nodes):
        if len(nodes) > MAX_NODES:
            raise MindmapError(413, i18n.t("srv.mm_trop_de_noeuds", MAX_NODES))
        if _size(root, nodes) > MAX_MAP_BYTES:
            raise MindmapError(413, i18n.t("srv.mm_trop_grande", MAX_MAP_BYTES // 1000))

    def _check_text(self, t, empty_ok=True):
        if len(t) > TEXT_MAX:
            raise MindmapError(413, i18n.t("srv.mm_texte_trop_long", TEXT_MAX))
        if not t and not empty_ok:
            raise MindmapError(400, i18n.t("srv.mm_texte_vide"))
        return t

    def _clean_nodes(self, root, nodes, now):
        """Nodes of a `save`: fields whitelisted, tree checked (one root, parent <-> children agree, all reachable)."""
        bad = MindmapError(400, i18n.t("srv.mm_arbre_invalide"))
        if not isinstance(nodes, dict) or not isinstance(root, str) or root not in nodes:
            raise bad
        if len(nodes) > MAX_NODES:
            raise MindmapError(413, i18n.t("srv.mm_trop_de_noeuds", MAX_NODES))
        out = {}
        for key, n in nodes.items():
            if not (isinstance(n, dict) and NODE_RE.fullmatch(str(key)) and n.get("id") == key):
                raise bad
            par, kids = n.get("parentId"), n.get("children", [])
            if not (par is None or (isinstance(par, str) and NODE_RE.fullmatch(par))):
                raise bad
            if not (isinstance(kids, list) and all(isinstance(c, str) for c in kids) and len(set(kids)) == len(kids)):
                raise bad
            node = {"id": key, "parentId": par, "children": list(kids), "text": self._check_text(_text(n.get("text")))}
            if n.get("side") is not None:
                if n["side"] not in SIDES:
                    raise bad
                node["side"] = n["side"]
            if n.get("color") not in (None, ""):
                if not (isinstance(n["color"], str) and COLOR_RE.fullmatch(n["color"])):
                    raise bad
                node["color"] = n["color"]
            if n.get("collapsed") is True:
                node["collapsed"] = True
            if n.get("by") in WHO:
                node["by"] = n["by"]
            node["at"] = n["at"] if _int(n.get("at")) and n["at"] > 0 else now
            node["mt"] = n["mt"] if _int(n.get("mt")) and n["mt"] > 0 else now
            out[key] = node
        for key, n in out.items():
            if key == root:
                if n["parentId"] is not None:
                    raise bad
            elif n["parentId"] not in out or key not in out[n["parentId"]]["children"]:
                raise bad
            for c in n["children"]:
                if c not in out or out[c]["parentId"] != key:
                    raise bad
        seen, todo = {root}, [root]
        while todo:
            for c in out[todo.pop()]["children"]:
                if c in seen:
                    raise bad
                seen.add(c)
                todo.append(c)
        if len(seen) != len(out):
            raise bad  # orphans (a cycle apart from the root)
        self._check_size(root, out)
        return out

    def _outline_nodes(self, title, text, now, who):
        rows = parse_outline(text)
        title = self._check_text(_text(title))
        for _, t in rows:
            self._check_text(t)
        if not title:
            if not rows:
                raise MindmapError(400, i18n.t("srv.mm_racine"))
            if sum(1 for d, _ in rows if d == 0) == 1:
                title, rows = rows[0][1], [(d - 1, t) for d, t in rows[1:]]  # the single top-level line is the root
            # several top-level lines: under a root without text (the page shows its placeholder)
        if len(rows) + 1 > MAX_NODES:
            raise MindmapError(413, i18n.t("srv.mm_trop_de_noeuds", MAX_NODES))
        nodes = {}

        def make(par, t):
            nid = _new_id("k", 4, nodes)
            nodes[nid] = {"id": nid, "parentId": par, "children": [], "text": t, "by": who, "at": now, "mt": now}
            if par:
                nodes[par]["children"].append(nid)
            return nid

        root = make(None, title)
        stack = [root]  # stack[d] = last node of depth d - 1 (stack[0] = root)
        for d, t in rows:
            del stack[d + 1:]
            stack.append(make(stack[-1], t))
        self._check_size(root, nodes)
        return root, nodes

    # ---- proposals

    def _shape(self, ops, nodes):
        """Operations of a proposal checked for form -> normalised copies. Invalid: 400 / 413."""
        if not isinstance(ops, list) or not ops:
            raise MindmapError(400, i18n.t("srv.mm_prop_vide"))
        if len(ops) > MAX_PROP_OPS:
            raise MindmapError(413, i18n.t("srv.mm_prop_trop_longue", MAX_PROP_OPS))
        out, refs = [], set()

        def node_ref(v):
            if not (isinstance(v, str) and NODE_RE.fullmatch(v)):
                raise MindmapError(400, i18n.t("srv.mm_op_invalide", len(out) + 1))
            return v

        def index(o, op):
            if "index" in o and o["index"] is not None:
                if not (_int(o["index"]) and o["index"] >= 0):
                    raise MindmapError(400, i18n.t("srv.mm_op_invalide", len(out) + 1))
                op["index"] = o["index"]
            return op

        for o in ops:
            kind = o.get("op") if isinstance(o, dict) else None
            if kind == "add":
                ref = node_ref(o.get("ref"))
                if ref in refs or ref in nodes:
                    raise MindmapError(400, i18n.t("srv.mm_ref_deja", ref))
                refs.add(ref)
                out.append(index(o, {"op": "add", "ref": ref, "parent": node_ref(o.get("parent")),
                                     "text": self._check_text(_text(o.get("text")), empty_ok=False)}))
            elif kind == "rename":
                out.append({"op": "rename", "id": node_ref(o.get("id")), "text": self._check_text(_text(o.get("text")), empty_ok=False)})
            elif kind == "move":
                out.append(index(o, {"op": "move", "id": node_ref(o.get("id")), "parent": node_ref(o.get("parent"))}))
            elif kind == "del":
                out.append({"op": "del", "id": node_ref(o.get("id"))})
            else:
                raise MindmapError(400, i18n.t("srv.mm_op_invalide", len(out) + 1))
        return out

    @staticmethod
    def _run(m, ops, now, drop=()):
        """Applies the operations of a proposal to m (changed in place), skipping those that became impossible.
        -> (applied, skipped [{i, op, reason}], refs {ref: node id})."""
        nodes, root = m["nodes"], m["rootId"]
        refs, lost, applied, skipped = {}, {}, 0, []  # lost: ref -> reason it does not exist (removed, dep...)
        drop = set(drop)

        def res(x):
            """-> (node id, None) or (None, reason)."""
            if x in lost:
                return None, ("removed" if lost[x] == "removed" else "dep")
            x = refs.get(x, x)
            return (x, None) if x in nodes else (None, "gone")

        def under(a, b):
            """a is b or one of its descendants."""
            while a is not None:
                if a == b:
                    return True
                a = nodes[a]["parentId"]
            return False

        def insert(par, nid, idx):
            kids = nodes[par]["children"]
            kids.insert(len(kids) if idx is None else min(idx, len(kids)), nid)

        for i, op in enumerate(ops):
            kind, why = op["op"], None
            if (kind == "add" and op["ref"] in drop) or (kind != "add" and op["id"] in drop and op["id"] not in refs):
                why = "removed"
            else:
                for f in ("parent", "id"):
                    if f in op:
                        _, why = res(op[f])
                        if why:
                            break
            if not why:
                if kind == "add":
                    if len(nodes) >= MAX_NODES:
                        why = "limit"
                    else:
                        par = res(op["parent"])[0]
                        nid = _new_id("k", 4, nodes)
                        nodes[nid] = {"id": nid, "parentId": par, "children": [], "text": op["text"], "by": "producer", "at": now, "mt": now}
                        insert(par, nid, op.get("index"))
                        refs[op["ref"]] = nid
                elif kind == "rename":
                    n = nodes[res(op["id"])[0]]
                    n["text"], n["mt"] = op["text"], now
                elif kind == "move":
                    nid, par = res(op["id"])[0], res(op["parent"])[0]
                    if nid == root:
                        why = "root"
                    elif under(par, nid):
                        why = "cycle"
                    else:
                        nodes[nodes[nid]["parentId"]]["children"].remove(nid)
                        nodes[nid]["parentId"], nodes[nid]["mt"] = par, now
                        insert(par, nid, op.get("index"))
                elif kind == "del":
                    nid = res(op["id"])[0]
                    if nid == root:
                        why = "root"
                    else:
                        nodes[nodes[nid]["parentId"]]["children"].remove(nid)
                        todo = [nid]
                        while todo:
                            todo.extend(nodes.pop(todo.pop())["children"])
            if why:
                if kind == "add":
                    lost[op["ref"]] = why
                skipped.append({"i": i, "op": op, "reason": why})
            else:
                applied += 1
        return applied, skipped, refs

    # ---- operations

    def _apply(self, op, now, out):
        """One operation -> True if it changed something. Invalid: MindmapError (400, 403, 404, 409, 413)."""
        if not isinstance(op, dict):
            raise MindmapError(400, i18n.t("srv.operation_invalide"))
        kind, d = op.get("op"), self.data
        if kind == "new":
            if sum(1 for m in d["maps"] if not m.get("gone")) >= MAX_MAPS:
                raise MindmapError(413, i18n.t("srv.mm_au_plus", MAX_MAPS))
            who = _who(op.get("by"))
            root, nodes = self._outline_nodes(op.get("title"), op.get("text"), now, who)
            taken = set(d["dead"]) | {m["id"] for m in d["maps"]}
            mid = _new_id("m", 4, taken)
            d["maps"].append({"id": mid, "rootId": root, "nodes": nodes, "by": who, "mby": who, "at": now, "mt": now,
                              "pmt": now, "pending": []})
            out["ids"].append(mid)
            out["last"] = mid
            return True
        mid = self._mid(op)
        out["last"] = mid
        if kind == "undel":
            self._not_producer(op)
            i, m = self._find(mid, alive=False)
            if m is None or not m.get("gone"):
                return False  # already restored, or removed for good (id in dead)
            if sum(1 for x in d["maps"] if not x.get("gone")) >= MAX_MAPS:
                raise MindmapError(413, i18n.t("srv.mm_au_plus", MAX_MAPS))
            m = _copy(m)
            m.pop("gone", None)
            d["maps"][i] = m
            return True
        if kind == "del":
            self._not_producer(op)
            i, m = self._find(mid)
            if m is None:
                return False  # already deleted (other PC, resend)
            m = _copy(m)
            m["gone"] = now
            d["maps"][i] = m
            return True
        if kind == "save":
            self._not_producer(op)
            i, m = self._alive(mid)
            if op.get("mt") != m["mt"]:
                raise MindmapError(409, i18n.t("srv.mm_modifiee_ailleurs"), map=m)
            root, nodes = op.get("rootId"), self._clean_nodes(op.get("rootId"), op.get("nodes"), now)
            if (root, nodes) == (m["rootId"], m["nodes"]):
                return False
            m["rootId"], m["nodes"] = root, nodes
            self._bump(m, "mt", now)  # strictly increasing: a stale editor is always refused
            m["mby"] = "director"
            d["maps"][i] = m
            return True
        if kind == "propose":
            i, m = self._alive(mid)
            note = _text(op.get("note"))
            if not note:
                raise MindmapError(400, i18n.t("srv.mm_prop_sans_note"))
            if len(note) > NOTE_MAX:
                raise MindmapError(413, i18n.t("srv.mm_note_trop_longue", NOTE_MAX))
            if len(m["pending"]) >= MAX_PENDING:
                raise MindmapError(413, i18n.t("srv.mm_trop_de_props", MAX_PENDING))
            ops = self._shape(op.get("ops"), m["nodes"])
            trial = _copy(m)
            _, skipped, _ = self._run(trial, ops, now)
            if skipped:
                s = skipped[0]
                raise MindmapError(413 if s["reason"] == "limit" else 400,
                                   i18n.t("srv.mm_op_impossible", s["i"] + 1, s["reason"]), skipped=skipped)
            self._check_size(trial["rootId"], trial["nodes"])
            pid = _new_id("p", 3, {p["pid"] for p in m["pending"]})
            m["pending"].append({"pid": pid, "by": _who(op.get("by"), "producer"), "at": now, "note": note, "ops": ops})
            self._bump(m, "pmt", now)
            d["maps"][i] = m
            out["pids"].append(pid)
            return True
        if kind == "withdraw":
            pid = str(op.get("pid", ""))
            if not PID_RE.fullmatch(pid):
                raise MindmapError(400, i18n.t("srv.mm_pid_invalide"))
            i, m = self._find(mid)
            if m is None:
                return False
            prop = next((p for p in m["pending"] if p["pid"] == pid), None)
            if prop is None:
                return False  # already accepted, refused or withdrawn
            if op.get("by") != "producer" or prop.get("by") != "producer":
                raise MindmapError(403, i18n.t("srv.mm_retrait_siennes"))
            m = _copy(m)
            m["pending"] = [p for p in m["pending"] if p["pid"] != pid]
            self._bump(m, "pmt", now)
            d["maps"][i] = m
            return True
        if kind in ("accept", "refuse"):
            self._not_producer(op)
            pid = str(op.get("pid", ""))
            if not PID_RE.fullmatch(pid):
                raise MindmapError(400, i18n.t("srv.mm_pid_invalide"))
            drop = op.get("drop") or []
            if not (isinstance(drop, list) and len(drop) <= MAX_PROP_OPS and all(isinstance(x, str) for x in drop)):
                raise MindmapError(400, i18n.t("srv.mm_drop_invalide"))
            i, m = self._find(mid)
            if m is None:
                if kind == "refuse":
                    return False
                raise MindmapError(404, i18n.t("srv.mm_introuvable", mid))
            m = _copy(m)
            prop = next((p for p in m["pending"] if p["pid"] == pid), None)
            if prop is None:
                if kind == "refuse":
                    return False  # already refused or accepted (other PC, resend)
                raise MindmapError(404, i18n.t("srv.mm_prop_introuvable", pid))
            m["pending"] = [p for p in m["pending"] if p["pid"] != pid]
            self._bump(m, "pmt", now)
            if kind == "accept":
                applied, skipped, refs = self._run(m, prop["ops"], now, drop)
                if applied:
                    self._check_size(m["rootId"], m["nodes"])
                    self._bump(m, "mt", now)
                    m["mby"] = "director"
                out["accepted"].append({"id": mid, "pid": pid, "applied": applied, "skipped": skipped, "refs": refs})
            d["maps"][i] = m
            return True
        raise MindmapError(400, i18n.t("srv.operation_inconnue"))

    def _purge(self, now):
        d, keep = self.data, []
        for m in d["maps"]:
            g = m.get("gone")
            if g and (not _int(g) or now - g > GONE_KEEP * 1000):
                d["dead"] = (d["dead"] + [m["id"]])[-MAX_DEAD:]
            else:
                keep.append(m)
        if len(keep) != len(d["maps"]):
            d["maps"] = keep
            return True
        return False

    # ---- public

    @staticmethod
    def summary(m):
        s = {"id": m["id"], "title": m["nodes"][m["rootId"]]["text"], "count": len(m["nodes"]),
             "pending": len(m["pending"]), "by": m["by"], "mby": m["mby"], "at": m["at"], "mt": m["mt"], "pmt": m["pmt"]}
        if m.get("gone"):
            s["gone"] = m["gone"]
        return s

    def _maps(self):
        return [self.summary(m) for m in self.data["maps"]]

    def _get_purged(self):
        self._load()
        if self._purge(self.clock()):
            self.data["rev"] += 1
            self.data["at"] = self.clock()
            try:
                self._write()
            except MindmapError:
                pass

    def rev(self):
        with self.lock:
            return self._load()["rev"]

    def live(self, mid):
        """Summary of the map mid if it exists and is not deleted, else None."""
        with self.lock:
            self._load()
            _, m = self._find(str(mid or ""))
            return self.summary(m) if m else None

    def get(self, mid=None):
        """{rev, at, maps: [summary]}; with mid: {rev, at, map} (whole, also when deleted less than GONE_KEEP ago),
        404 if unknown or purged."""
        with self.lock:
            self._get_purged()
            d = self.data
            if mid is None:
                return {"rev": d["rev"], "at": d["at"], "maps": self._maps()}
            _, m = self._find(str(mid), alive=False)
            if m is None:
                raise MindmapError(404, i18n.t("srv.mm_introuvable", mid))
            return {"rev": d["rev"], "at": d["at"], "map": _copy(m)}

    def change(self, ops):
        """Applies the operations in order; one invalid: nothing applied.
        -> {ok, rev, at, maps: [summary], ids, pids, accepted, map} (map: whole map named by the last operation)."""
        if not isinstance(ops, list) or not ops or len(ops) > MAX_OPS:
            raise MindmapError(400, i18n.t("srv.operations_invalides"))
        with self.lock:
            self._load()
            d = self.data
            before = {**d, "maps": list(d["maps"]), "dead": list(d["dead"])}  # maps are replaced, never changed in place
            now, out = self.clock(), {"ids": [], "pids": [], "accepted": [], "last": None}
            try:
                changed = False
                for op in ops:
                    changed = self._apply(op, now, out) or changed
                changed = self._purge(now) or changed
                if changed:
                    d["rev"] += 1
                    d["at"] = now
                    self._write()
            except MindmapError:
                self.data = before
                raise
            _, m = self._find(out["last"], alive=False) if out["last"] else (None, None)
            return {"ok": True, "rev": d["rev"], "at": d["at"], "maps": self._maps(), "ids": out["ids"],
                    "pids": out["pids"], "accepted": out["accepted"], "map": _copy(m) if m else None}
