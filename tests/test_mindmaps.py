"""Mind maps of the desk (docs/mindmap.md): store web/mindmaps.py (new with an indented list, whole save + 409, tree
checks, limits, delete / undo / expiry, atomic batch, proposals: propose / accept with removals and skipped
operations / refuse, the Producer never changes a map), card key m: (boxes.KEY_RE, fiches.item_key), desk command
kind `mindmap`, real app.py routes (/api/mindmaps, ?id=, /api/state mindmaps_rev, 403 without X-Maestro, body up to
MAX_BODY, /api/desk/push target). No browser. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_mindmaps"""
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "web"))
import test_layout as tl  # noqa: E402  (WebServer)
import mindmaps  # noqa: E402
import boxes  # noqa: E402
import fiches  # noqa: E402
import desk  # noqa: E402

E = mindmaps.MindmapError

TMP = tempfile.TemporaryDirectory(prefix="mindmaps-test-")
HOME = Path(TMP.name) / "dispatch"
HOME.mkdir()
(HOME / "config.json").write_text(json.dumps({"machines": {}, "projects": {}}), encoding="utf-8")
os.environ["DISPATCH_HOME"] = str(HOME)
spec = importlib.util.spec_from_file_location("core_mindmaps", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)


class Clock:
    def __init__(self):
        self.t = 1_800_000_000_000

    def __call__(self):
        return self.t


def kids(m, nid):
    return [m["nodes"][c]["text"] for c in m["nodes"][nid]["children"]]


def by_text(m, text):
    return next(n["id"] for n in m["nodes"].values() if n["text"] == text)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = Clock()
        self.path = Path(self.tmp.name) / "web" / "mindmaps.json"
        self.s = mindmaps.Store([self.path], clock=self.clock)

    def tearDown(self):
        self.tmp.cleanup()

    def new(self, title="Idées", text="", by="director"):
        return self.s.change([{"op": "new", "title": title, "text": text, "by": by}])["ids"][0]

    def map(self, mid):
        return self.s.get(mid)["map"]

    def code(self, ops):
        with self.assertRaises(E) as c:
            self.s.change(ops)
        return c.exception.code

    def save(self, m, **kw):
        return self.s.change([{"op": "save", "id": m["id"], "mt": m["mt"], "rootId": m["rootId"], "nodes": m["nodes"], **kw}])


class Outline(unittest.TestCase):
    def test_parse(self):
        rows = mindmaps.parse_outline("a\n  - b\n\n\tc\n      d\n  1. e\n 2) f\ng\r\n* h")
        self.assertEqual(rows, [(0, "a"), (1, "b"), (2, "c"), (3, "d"), (1, "e"), (1, "f"), (0, "g"), (0, "h")])  # tab = 4 columns
        self.assertEqual(mindmaps.parse_outline("a\n        b"), [(0, "a"), (1, "b")])  # a jump is one level
        self.assertEqual(mindmaps.parse_outline("  \n"), [])


class StoreTests(Base):
    def test_new_with_outline_and_reload(self):
        mid = self.new("Projet", "Visuel\n  Couleurs\n  Logo\nSon", by="producer")
        self.assertRegex(mid, r"^m[0-9a-f]{8}$")
        m = self.map(mid)
        self.assertEqual(m["nodes"][m["rootId"]]["text"], "Projet")
        self.assertIsNone(m["nodes"][m["rootId"]]["parentId"])
        self.assertEqual(kids(m, m["rootId"]), ["Visuel", "Son"])
        self.assertEqual(kids(m, by_text(m, "Visuel")), ["Couleurs", "Logo"])
        self.assertEqual((m["by"], m["mby"], m["pending"], m["at"], m["mt"]), ("producer", "producer", [], self.clock.t, self.clock.t))
        s = self.s.get()["maps"][0]
        self.assertEqual((s["title"], s["count"], s["pending"]), ("Projet", 5, 0))
        self.assertNotIn("nodes", s)
        again = mindmaps.Store([self.path], clock=self.clock)
        self.assertEqual(again.get(mid)["map"], m)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["version"], 1)
        # no title: the single top-level line is the root (export of the page read back)
        m2 = self.map(self.new("", "Racine\n  A\n    B"))
        self.assertEqual((m2["nodes"][m2["rootId"]]["text"], kids(m2, m2["rootId"]), len(m2["nodes"])), ("Racine", ["A"], 3))
        m3 = self.map(self.new("", "a\nb"))  # several top-level lines: under a root without text
        self.assertEqual((m3["nodes"][m3["rootId"]]["text"], kids(m3, m3["rootId"])), ("", ["a", "b"]))
        for title, text in (("", ""), (" ", "  ")):
            self.assertEqual(self.code([{"op": "new", "title": title, "text": text}]), 400, (title, text))
        self.assertEqual(self.code([{"op": "new", "title": "x" * (mindmaps.TEXT_MAX + 1)}]), 413)

    def test_save_and_stale(self):
        mid = self.new("R", "a")
        m = self.map(mid)
        a = by_text(m, "a")
        m["nodes"]["n1"] = {"id": "n1", "parentId": a, "children": [], "text": "  nouvelle   idée ", "side": None, "x": 3}
        m["nodes"][a]["children"].append("n1")
        m["nodes"][a]["side"], m["nodes"][a]["color"], m["nodes"][a]["collapsed"] = "left", "#ff8800", True
        rev = self.s.rev()
        res = self.save(m)
        m2 = res["map"]
        self.assertEqual(res["rev"], rev + 1)
        self.assertEqual(m2["nodes"]["n1"]["text"], "nouvelle idée")
        self.assertNotIn("x", m2["nodes"]["n1"])  # unknown fields dropped
        self.assertNotIn("side", m2["nodes"]["n1"])
        self.assertEqual((m2["nodes"][a]["side"], m2["nodes"][a]["color"], m2["nodes"][a]["collapsed"]), ("left", "#ff8800", True))
        self.assertGreater(m2["mt"], m["mt"])  # same ms: mt still moves on
        self.assertEqual(self.save(m2)["rev"], rev + 1)  # nothing changed: no new revision
        m2["nodes"]["n1"]["text"] = "autre PC"
        self.save(m2)
        with self.assertRaises(E) as c:
            self.save(m)  # stale mt
        self.assertEqual(c.exception.code, 409)
        self.assertEqual(c.exception.extra["map"]["nodes"]["n1"]["text"], "autre PC")
        self.assertEqual(self.code([{"op": "save", "id": mid, "rootId": m["rootId"], "nodes": m["nodes"]}]), 409)  # no mt
        self.assertEqual(self.code([{"op": "save", "id": "m00000000", "mt": 1, "rootId": "r", "nodes": {}}]), 404)

    def test_tree_checks(self):
        mid = self.new("R", "a\nb")
        m = self.map(mid)
        r, a, b = m["rootId"], by_text(m, "a"), by_text(m, "b")

        def bad(change, code=400):
            mm = json.loads(json.dumps(self.map(mid)))
            change(mm["nodes"])
            self.assertEqual(self.code([{"op": "save", "id": mid, "mt": mm["mt"], "rootId": mm["rootId"], "nodes": mm["nodes"]}]), code)

        bad(lambda n: n[a].update(parentId=b))                       # parent does not list it
        bad(lambda n: n[r]["children"].append(a))                    # listed twice
        bad(lambda n: n[r].update(parentId=a))                       # root with a parent
        bad(lambda n: n.pop(a))                                      # child missing
        bad(lambda n: n.update(z={"id": "z", "parentId": "z", "children": ["z"], "text": ""}))  # orphan cycle
        bad(lambda n: n.update(y={"id": "y", "parentId": None, "children": [], "text": ""}))     # second root
        bad(lambda n: n[a].update(side="up"))
        bad(lambda n: n[a].update(color="red;background:url(x)"))
        bad(lambda n: n.update({"../x": {"id": "../x", "parentId": r, "children": [], "text": ""}}))
        bad(lambda n: n[a].update(id="other"))
        bad(lambda n: n.update({"q\n": {"id": "q\n", "parentId": r, "children": [], "text": ""}}))  # fullmatch
        bad(lambda n: n[a].update(color="c1\n"))
        bad(lambda n: n[a].update(text="x" * (mindmaps.TEXT_MAX + 1)), 413)
        self.assertEqual(self.code([{"op": "save", "id": mid, "mt": m["mt"], "rootId": "nope", "nodes": m["nodes"]}]), 400)
        self.assertEqual(self.code([{"op": "save", "id": mid, "mt": m["mt"], "rootId": r, "nodes": []}]), 400)
        self.assertEqual(self.map(mid)["nodes"], m["nodes"])

    def test_limits(self):
        old = mindmaps.MAX_NODES
        mindmaps.MAX_NODES = 5
        try:
            self.assertEqual(self.code([{"op": "new", "title": "R", "text": "a\nb\nc\nd\ne"}]), 413)
            m = self.map(self.new("R", "a\nb\nc\nd"))
            m["nodes"]["x"] = {"id": "x", "parentId": m["rootId"], "children": [], "text": "x"}
            m["nodes"][m["rootId"]]["children"].append("x")
            with self.assertRaises(E) as c:
                self.save(m)
            self.assertEqual(c.exception.code, 413)
        finally:
            mindmaps.MAX_NODES = old
        old = mindmaps.MAX_MAP_BYTES
        mindmaps.MAX_MAP_BYTES = 2000
        try:
            self.assertEqual(self.code([{"op": "new", "title": "R", "text": "\n".join("é" * 100 for _ in range(10))}]), 413)
        finally:
            mindmaps.MAX_MAP_BYTES = old
        for ops in ([], None, [{"op": "del", "id": "m00000000"}] * (mindmaps.MAX_OPS + 1)):
            with self.assertRaises(E):
                self.s.change(ops)
        self.assertEqual(self.code(["x"]), 400)
        self.assertEqual(self.code([{"op": "burn", "id": "m00000000"}]), 400)
        self.assertEqual(self.code([{"op": "del", "id": "../m"}]), 400)

    def test_max_maps(self):
        self.s.change([{"op": "new", "title": f"t{i}"} for i in range(3)])
        old = mindmaps.MAX_MAPS
        mindmaps.MAX_MAPS = 3
        try:
            self.assertEqual(self.code([{"op": "new", "title": "x"}]), 413)
        finally:
            mindmaps.MAX_MAPS = old

    def test_batch_is_atomic(self):
        mid = self.new()
        rev = self.s.rev()
        self.assertEqual(self.code([{"op": "del", "id": mid}, {"op": "new", "title": "x" * 900}]), 413)
        self.assertEqual(self.s.rev(), rev)
        self.assertNotIn("gone", self.s.get()["maps"][0])
        self.assertEqual(len(self.s.get()["maps"]), 1)

    def test_delete_undo_expiry(self):
        mid = self.new()
        self.s.change([{"op": "del", "id": mid}])
        self.assertTrue(self.s.get()["maps"][0]["gone"])
        self.assertTrue(self.map(mid)["gone"])  # still readable: Undo
        self.assertFalse(self.s.live(mid))
        m = self.map(mid)
        self.assertEqual(self.code([{"op": "save", "id": mid, "mt": m["mt"], "rootId": m["rootId"], "nodes": m["nodes"]}]), 404)
        self.s.change([{"op": "undel", "id": mid}])
        self.assertTrue(self.s.live(mid))
        self.s.change([{"op": "del", "id": mid}])
        self.clock.t += mindmaps.GONE_KEEP * 1000 + 1
        self.assertEqual(self.s.get()["maps"], [])
        self.assertIn(mid, json.loads(self.path.read_text(encoding="utf-8"))["dead"])
        with self.assertRaises(E) as c:
            self.s.get(mid)
        self.assertEqual(c.exception.code, 404)
        self.assertEqual(self.s.change([{"op": "undel", "id": mid}])["maps"], [])

    def test_producer_never_changes_a_map(self):
        mid = self.new(by="producer")  # creating is direct
        m = self.map(mid)
        for op in ({"op": "save", "id": mid, "mt": m["mt"], "rootId": m["rootId"], "nodes": m["nodes"]},
                   {"op": "del", "id": mid}, {"op": "undel", "id": mid},
                   {"op": "accept", "id": mid, "pid": "p000000"}, {"op": "refuse", "id": mid, "pid": "p000000"}):
            self.assertEqual(self.code([{**op, "by": "producer"}]), 403, op)

    def test_invalid_file_set_aside_and_fallback(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{pas du json", encoding="utf-8")
        s = mindmaps.Store([self.path], clock=self.clock)
        s.change([{"op": "new", "title": "t"}])
        kept = list(self.path.parent.glob("mindmaps.json.illisible-*"))
        self.assertEqual([k.read_text(encoding="utf-8") for k in kept], ["{pas du json"])
        self.assertTrue(s.doubt)
        ro = Path(self.tmp.name) / "ro"
        ro.write_text("fichier, pas dossier")
        other = Path(self.tmp.name) / "b" / "mindmaps.json"
        s = mindmaps.Store([ro / "mindmaps.json", other], clock=self.clock)
        s.change([{"op": "new", "title": "t"}])
        self.assertTrue(other.exists())
        self.assertEqual(mindmaps.Store.beside([Path("/x/web/layout.json")]).paths, [Path("/x/web/mindmaps.json")])

    def test_write_time(self):
        # realistic desk: 50 maps of 200 ideas; one save rewrites the whole file (docs/mindmap.md « Storage »)
        text = "\n".join(f"idée numéro {i} un peu longue" if i % 5 == 0 else f"  détail {i} de la branche" for i in range(199))
        for _ in range(5):
            self.s.change([{"op": "new", "title": "Carte", "text": text} for _ in range(10)])
        m = self.map(self.s.get()["maps"][0]["id"])
        m["nodes"][m["rootId"]]["text"] = "Carte modifiée"
        t0 = time.perf_counter()
        self.save(m)
        dt = time.perf_counter() - t0
        self.assertLess(dt, 2.0, f"save {dt:.3f} s for {self.path.stat().st_size} bytes")


class Proposals(Base):
    def setUp(self):
        super().setUp()
        self.mid = self.new("R", "a\n  a1\nb")
        m = self.map(self.mid)
        self.r, self.a, self.a1, self.b = m["rootId"], by_text(m, "a"), by_text(m, "a1"), by_text(m, "b")

    def propose(self, ops, note="Je propose", **kw):
        return self.s.change([{"op": "propose", "id": self.mid, "note": note, "ops": ops, "by": "producer", **kw}])["pids"][0]

    def accept(self, pid, **kw):
        return self.s.change([{"op": "accept", "id": self.mid, "pid": pid, **kw}])

    def test_propose_keeps_mt_and_accept_applies(self):
        m0 = self.map(self.mid)
        rev = self.s.rev()
        pid = self.propose([{"op": "add", "ref": "x", "parent": self.b, "text": "nouvelle"},
                            {"op": "add", "ref": "y", "parent": "x", "text": "sous-idée"},
                            {"op": "rename", "id": self.a1, "text": "a1 renommé"},
                            {"op": "move", "id": self.a1, "parent": self.b, "index": 0},
                            {"op": "add", "ref": "z", "parent": self.r, "text": "en tête", "index": 0}])
        self.assertRegex(pid, r"^p[0-9a-f]{6}$")
        m = self.map(self.mid)
        self.assertEqual(m["mt"], m0["mt"])  # the Director's editor is not refused (no 409 while typing)
        self.assertEqual(m["nodes"], m0["nodes"])
        self.assertGreater(m["pmt"], m0["pmt"])
        self.assertEqual(self.s.rev(), rev + 1)
        self.assertEqual(m["pending"][0]["note"], "Je propose")
        self.assertEqual(m["pending"][0]["by"], "producer")
        self.assertEqual(self.s.get()["maps"][0]["pending"], 1)
        self.save(m0 | {"nodes": {**m0["nodes"], self.a: {**m0["nodes"][self.a], "text": "a tapé"}}})  # saved meanwhile
        res = self.accept(pid)
        acc = res["accepted"][0]
        self.assertEqual((acc["applied"], acc["skipped"], sorted(acc["refs"])), (5, [], ["x", "y", "z"]))
        m = res["map"]
        self.assertEqual(m["pending"], [])
        self.assertEqual(kids(m, self.r), ["en tête", "a tapé", "b"])
        self.assertEqual(kids(m, self.b), ["a1 renommé", "nouvelle"])
        self.assertEqual(kids(m, acc["refs"]["x"]), ["sous-idée"])
        self.assertEqual(m["nodes"][acc["refs"]["x"]]["by"], "producer")
        self.assertGreater(m["mt"], m0["mt"])  # accepting changes the map: a stale save is refused
        with self.assertRaises(E) as c:
            self.save(m0)
        self.assertEqual(c.exception.code, 409)

    def test_propose_refused_at_reception(self):
        m0 = self.map(self.mid)
        for ops, code in (([], 400), ("x", 400), ([{"op": "add", "ref": "x", "parent": "nope", "text": "t"}], 400),
                          ([{"op": "add", "ref": "x", "parent": self.r, "text": " "}], 400),
                          ([{"op": "add", "ref": self.a, "parent": self.r, "text": "t"}], 400),  # ref = an idea's id
                          ([{"op": "add", "ref": "x", "parent": self.r, "text": "t"}] * 2, 400),
                          ([{"op": "rename", "id": "y", "text": "t"}, {"op": "add", "ref": "y", "parent": self.r, "text": "t"}], 400),
                          ([{"op": "del", "id": self.r}], 400), ([{"op": "move", "id": self.r, "parent": self.a}], 400),
                          ([{"op": "move", "id": self.a, "parent": self.a1}], 400),
                          ([{"op": "move", "id": self.a, "parent": self.b, "index": -1}], 400),
                          ([{"op": "fly", "id": self.a}], 400),
                          ([{"op": "add", "ref": "x", "parent": self.r, "text": "x" * 501}], 413),
                          ([{"op": "del", "id": self.b}] * (mindmaps.MAX_PROP_OPS + 1), 413)):
            self.assertEqual(self.code([{"op": "propose", "id": self.mid, "note": "n", "ops": ops}]), code, ops)
        self.assertEqual(self.code([{"op": "propose", "id": self.mid, "note": " ", "ops": [{"op": "del", "id": self.b}]}]), 400)
        self.assertEqual(self.code([{"op": "propose", "id": self.mid, "note": "x" * 301, "ops": [{"op": "del", "id": self.b}]}]), 413)
        self.assertEqual(self.code([{"op": "propose", "id": "m00000000", "note": "n", "ops": [{"op": "del", "id": self.b}]}]), 404)
        with self.assertRaises(E) as c:
            self.s.change([{"op": "propose", "id": self.mid, "note": "n", "ops": [{"op": "del", "id": self.b}, {"op": "del", "id": "gone1"}]}])
        self.assertEqual(c.exception.extra["skipped"][0]["reason"], "gone")
        self.assertEqual(self.map(self.mid), m0)
        old = mindmaps.MAX_NODES
        mindmaps.MAX_NODES = 5
        try:
            self.assertEqual(self.code([{"op": "propose", "id": self.mid, "note": "n", "ops": [
                {"op": "add", "ref": "x", "parent": self.r, "text": "t"}, {"op": "add", "ref": "y", "parent": self.r, "text": "t"}]}]), 413)
        finally:
            mindmaps.MAX_NODES = old
        for _ in range(mindmaps.MAX_PENDING):
            self.propose([{"op": "rename", "id": self.b, "text": "b2"}])
        self.assertEqual(self.code([{"op": "propose", "id": self.mid, "note": "n", "ops": [{"op": "del", "id": self.b}]}]), 413)

    def test_accept_skips_what_became_impossible(self):
        pid = self.propose([{"op": "add", "ref": "x", "parent": self.a1, "text": "sous a1"},
                            {"op": "add", "ref": "y", "parent": "x", "text": "sous x"},
                            {"op": "rename", "id": self.b, "text": "b renommé"},
                            {"op": "move", "id": self.b, "parent": self.a},
                            {"op": "del", "id": self.a}])
        m = self.map(self.mid)  # the Director deletes a1 and puts a under b meanwhile
        n = m["nodes"]
        del n[self.a1]
        n[self.a]["children"] = []
        n[self.r]["children"] = [self.b]
        n[self.b]["children"] = [self.a]
        n[self.a]["parentId"] = self.b
        self.save(m)
        acc = self.accept(pid)["accepted"][0]
        self.assertEqual([(s["i"], s["reason"]) for s in acc["skipped"]], [(0, "gone"), (1, "dep"), (3, "cycle")])
        self.assertEqual(acc["skipped"][0]["op"]["text"], "sous a1")
        self.assertEqual(acc["applied"], 2)
        m = self.map(self.mid)
        self.assertEqual(kids(m, self.r), ["b renommé"])
        self.assertEqual(kids(m, self.b), [])  # a and its subtree deleted

    def test_accept_with_removals(self):
        pid = self.propose([{"op": "add", "ref": "x", "parent": self.r, "text": "garde"},
                            {"op": "add", "ref": "y", "parent": self.r, "text": "retire"},
                            {"op": "add", "ref": "z", "parent": "y", "text": "sous retire"},
                            {"op": "rename", "id": "y", "text": "retire 2"},
                            {"op": "move", "id": self.a1, "parent": "z"},
                            {"op": "del", "id": self.b}])
        acc = self.accept(pid, drop=["y", self.b, "inconnu"])["accepted"][0]
        self.assertEqual([(s["i"], s["reason"]) for s in acc["skipped"]],
                         [(1, "removed"), (2, "removed"), (3, "removed"), (4, "removed"), (5, "removed")])
        self.assertEqual(acc["applied"], 1)
        m = self.map(self.mid)
        self.assertEqual(kids(m, self.r), ["a", "b", "garde"])
        self.assertEqual(kids(m, self.a), ["a1"])
        self.assertEqual(self.code([{"op": "accept", "id": self.mid, "pid": pid}]), 404)  # already accepted
        self.assertEqual(self.code([{"op": "accept", "id": self.mid, "pid": "p000000", "drop": "y"}]), 400)

    def test_deleted_map(self):
        pid = self.propose([{"op": "del", "id": self.b}])
        self.s.change([{"op": "del", "id": self.mid}])
        self.assertEqual(self.code([{"op": "accept", "id": self.mid, "pid": pid}]), 404)
        self.assertEqual(self.code([{"op": "propose", "id": self.mid, "note": "n", "ops": [{"op": "del", "id": self.b}]}]), 404)
        rev = self.s.rev()
        self.assertEqual(self.s.change([{"op": "refuse", "id": self.mid, "pid": pid}])["rev"], rev)  # no effect
        self.s.change([{"op": "undel", "id": self.mid}])
        self.assertEqual([p["pid"] for p in self.map(self.mid)["pending"]], [pid])  # still waiting after Undo

    def test_nothing_applied_keeps_mt(self):
        pid = self.propose([{"op": "add", "ref": "x", "parent": self.r, "text": "t"}])
        mt = self.map(self.mid)["mt"]
        acc = self.accept(pid, drop=["x"])["accepted"][0]
        self.assertEqual(acc["applied"], 0)
        self.assertEqual(self.map(self.mid)["mt"], mt)

    def test_refuse(self):
        pid = self.propose([{"op": "del", "id": self.b}])
        m0 = self.map(self.mid)
        rev = self.s.rev()
        res = self.s.change([{"op": "refuse", "id": self.mid, "pid": pid}])
        self.assertEqual(res["rev"], rev + 1)
        m = res["map"]
        self.assertEqual((m["pending"], m["mt"], m["nodes"]), ([], m0["mt"], m0["nodes"]))
        self.assertEqual(self.s.change([{"op": "refuse", "id": self.mid, "pid": pid}])["rev"], rev + 1)  # resend: no effect
        self.assertEqual(self.code([{"op": "refuse", "id": self.mid, "pid": "x"}]), 400)

    def test_root_and_limit_at_accept(self):
        pid = self.propose([{"op": "add", "ref": "x", "parent": self.a1, "text": "t"},
                            {"op": "add", "ref": "y", "parent": self.r, "text": "t2"}])
        old = mindmaps.MAX_NODES
        mindmaps.MAX_NODES = 5
        try:
            acc = self.accept(pid)["accepted"][0]
        finally:
            mindmaps.MAX_NODES = old
        self.assertEqual([(s["i"], s["reason"]) for s in acc["skipped"]], [(1, "limit")])

    def test_withdraw(self):
        mid, root = self.mid, self.r
        add = [{"op": "add", "ref": "x1", "parent": root, "text": "n"}]
        pid = self.propose(add)
        pid2 = self.propose(add, by="director")
        mt, pmt = self.map(mid)["mt"], self.map(mid)["pmt"]
        for bad in ({"by": "director"}, {}):  # only the Producer withdraws
            with self.assertRaises(E) as c:
                self.s.change([{"op": "withdraw", "id": mid, "pid": pid, **bad}])
            self.assertEqual(c.exception.code, 403)
        with self.assertRaises(E) as c:  # a proposal that is not its own
            self.s.change([{"op": "withdraw", "id": mid, "pid": pid2, "by": "producer"}])
        self.assertEqual(c.exception.code, 403)
        self.assertEqual(len(self.map(mid)["pending"]), 2)
        with self.assertRaises(E) as c:
            self.s.change([{"op": "withdraw", "id": mid, "pid": "../x", "by": "producer"}])
        self.assertEqual(c.exception.code, 400)
        self.clock.t += 5
        self.s.change([{"op": "withdraw", "id": mid, "pid": pid, "by": "producer"}])
        m = self.map(mid)
        self.assertEqual([p["pid"] for p in m["pending"]], [pid2])
        self.assertEqual(m["mt"], mt)
        self.assertGreater(m["pmt"], pmt)
        rev = self.s.rev()
        self.s.change([{"op": "withdraw", "id": mid, "pid": pid, "by": "producer"}])  # already gone: no effect
        self.s.change([{"op": "withdraw", "id": "m00000000", "pid": pid, "by": "producer"}])
        self.assertEqual(self.s.rev(), rev)


class Keys(unittest.TestCase):
    def test_card_key(self):
        for k in ("m:m1a2b3c4d", "n:n1a2b3c4d", "mt:r0101-000000-abcd"):
            self.assertTrue(boxes.KEY_RE.match(k), k)
        for k in ("m:", "m:../x", "m:" + "a" * 41):
            self.assertFalse(boxes.KEY_RE.match(k), k)
        self.assertEqual(fiches.item_key({"k": "mindmap", "id": "m1a2b3c4d", "at": 1}), "m:m1a2b3c4d")
        with tempfile.TemporaryDirectory() as d:
            st = boxes.Store([Path(d) / "boxes.json"])
            st.change([{"op": "new", "id": "p1", "name": "Cartes"},
                       {"op": "put", "id": "p1", "key": "m:m1a2b3c4d", "o": 0, "it": {"k": "mindmap", "id": "m1a2b3c4d", "at": 1}}])
            self.assertEqual([x["key"] for x in st.get()["boxes"][0]["items"]], ["m:m1a2b3c4d"])
            self.assertEqual(st.files(), {})

    def test_desk_kind(self):
        self.assertIn("mindmap", desk.KINDS)
        with tempfile.TemporaryDirectory() as d:
            s = desk.Store([Path(d) / "desk.json"])
            self.assertEqual(s.push({"action": "show", "kind": "mindmap", "target": "m1a2b3c4d"})["status"], "queued")


@unittest.skipUnless(tl.VENV_PY.exists(), "venv de dispatch absent")
class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = tl.WebServer()
        os.environ["MAESTRO_DESK_URL"] = cls.ws.base

    @classmethod
    def tearDownClass(cls):
        cls.ws.close()

    def full(self, mid):
        return self.ws.call(f"/api/mindmaps?id={mid}")[1]["map"]

    def test_tool(self):
        out = core.mindmap("new", title="Projet", text="- Idée A\n  - Sous A\n- Idée B")
        mid = out.split()[1]
        self.assertRegex(mid, r"^m[0-9a-f]{8}$")
        m = self.full(mid)
        self.assertEqual((m["by"], m["mby"]), ("producer", "producer"))
        self.assertEqual(len(m["nodes"]), 4)
        self.assertIn(mid, core.mindmap("list"))
        txt = core.mindmap("read", mid)
        self.assertIn("- Projet [", txt)
        self.assertIn("  - Idée A [", txt)
        self.assertIn("    - Sous A [", txt)
        a = by_text(m, "Idée A")
        self.assertIn(f"[{a}]", txt)
        ops = json.dumps([{"op": "add", "ref": "r1", "parent": a, "text": "Neuve"}, {"op": "rename", "id": a, "text": "A2"}])
        res = core.mindmap("propose", mid, note="Deux retouches", ops=ops)
        pid = res.split()[1]
        m2 = self.full(mid)
        self.assertEqual(m2["mt"], m["mt"])  # the map itself is untouched
        self.assertEqual(m2["nodes"], m["nodes"])
        self.assertEqual([(p["pid"], p["by"]) for p in m2["pending"]], [(pid, "producer")])
        self.assertIn(pid, core.mindmap("read", mid))
        self.assertIn("1", next(x for x in core.mindmap("list").splitlines() if mid in x).split("|")[3])
        # the server refuses an impossible proposal, the tool surfaces it
        with self.assertRaises(ValueError):
            core.mindmap("propose", mid, note="x", ops=json.dumps([{"op": "del", "id": m["rootId"]}]))
        for bad in ("pas du json", "{}"):
            with self.assertRaises(ValueError):
                core.mindmap("propose", mid, note="x", ops=bad)
        with self.assertRaises(ValueError):
            core.mindmap("propose", mid, ops="[]")  # no note
        # withdraw: its own proposals only, and the Director's proposal is out of reach
        dpid = self.ws.call("/api/mindmaps", {"ops": [{"op": "propose", "id": mid, "note": "d", "by": "director",
                                                       "ops": [{"op": "del", "id": a}]}]})[1]["pids"][0]
        with self.assertRaises(ValueError):
            core.mindmap("withdraw", mid, pid=dpid)
        self.assertIn(pid, core.mindmap("withdraw", mid, pid=pid))
        self.assertEqual([p["pid"] for p in self.full(mid)["pending"]], [dpid])
        core.mindmap("withdraw", mid, pid=pid)  # again: nothing to withdraw, no error
        # an existing map is never changed through the tool: the server answers 403 to the Producer's save / del
        code, _ = self.ws.call("/api/mindmaps", {"ops": [{"op": "del", "id": mid, "by": "producer"}]})
        self.assertEqual(code, 403)
        for args in (("read", "m00000000"), ("propose", "m00000000"), ("withdraw", "m00000000"), ("burn", mid)):
            with self.assertRaises(ValueError):
                core.mindmap(args[0], args[1], note="x", ops="[]", pid="p000000")
        with self.assertRaises(ValueError):
            core.mindmap("new")  # nothing to create
        self.ws.call("/api/mindmaps", {"ops": [{"op": "del", "id": mid}]})
        self.assertNotIn(mid, core.mindmap("list"))
        with self.assertRaises(ValueError):
            core.mindmap("read", mid)
        log = [json.loads(x) for x in core.DESK_LOG.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([j["action"] for j in log if j.get("target") == mid],
                         ["mindmap_new", "mindmap_propose", "mindmap_withdraw", "mindmap_withdraw"][:3] + ["mindmap_withdraw"])

    def test_tool_desk_show(self):
        mid = core.mindmap("new", title="Montre-moi").split()[1]
        self.assertIn("queued", core.desk_show("mindmap", mid))
        self.assertIn(mid, [c["target"] for c in self.ws.call("/api/state")[1]["desk"]["pending"] if c["kind"] == "mindmap"])
        self.assertTrue(core.desk_close("mindmap", mid))
        with self.assertRaises(ValueError):
            core.desk_show("mindmap", "m00000000")

    def test_tool_desk_unreachable(self):
        old = os.environ["MAESTRO_DESK_URL"]
        os.environ["MAESTRO_DESK_URL"] = f"http://127.0.0.1:{tl.free_port()}"
        try:
            with self.assertRaises(ValueError) as c:
                core.mindmap("list")
            self.assertIn("127.0.0.1", str(c.exception))
        finally:
            os.environ["MAESTRO_DESK_URL"] = old

    def test_routes(self):
        ws = self.ws
        rev0 = ws.call("/api/state")[1]["mindmaps_rev"]
        code, res = ws.call("/api/mindmaps", {"ops": [{"op": "new", "title": "Route", "text": "a\n  b", "by": "director"}]})
        self.assertEqual(code, 200, res)
        mid = res["ids"][0]
        self.assertEqual(res["map"]["id"], mid)
        self.assertGreater(ws.call("/api/state")[1]["mindmaps_rev"], rev0)
        s = next(x for x in ws.call("/api/mindmaps")[1]["maps"] if x["id"] == mid)
        self.assertEqual((s["title"], s["count"]), ("Route", 3))
        code, got = ws.call(f"/api/mindmaps?id={mid}")
        self.assertEqual(code, 200, got)
        m = got["map"]
        self.assertEqual(ws.call("/api/mindmaps?id=m00000000")[0], 404)
        save = {"op": "save", "id": mid, "mt": m["mt"], "rootId": m["rootId"], "nodes": m["nodes"]}
        m["nodes"][m["rootId"]]["text"] = "v2"
        code, ok = ws.call("/api/mindmaps", {"ops": [save]})
        self.assertEqual(code, 200, ok)
        code, err = ws.call("/api/mindmaps", {"ops": [save]})
        self.assertEqual(code, 409, err)
        self.assertEqual(err["map"]["nodes"][m["rootId"]]["text"], "v2")
        code, err = ws.call("/api/mindmaps", {"ops": [{"op": "propose", "id": mid, "note": "n", "ops": [{"op": "del", "id": m["rootId"]}]}]})
        self.assertEqual(code, 400, err)
        self.assertEqual(err["skipped"][0]["reason"], "root")
        code, _ = ws.call("/api/mindmaps", {"ops": [{"op": "del", "id": mid}]}, headers={"X-Maestro": "0"})
        self.assertEqual(code, 403)
        # big map (~480 KB, above the post-its' 256 KB) is saved
        text = "\n".join("a" * 150 for _ in range(1900))
        code, res = ws.call("/api/mindmaps", {"ops": [{"op": "new", "title": "grande", "text": text}]})
        self.assertEqual(code, 200, res)
        big = res["map"]
        code, res = ws.call("/api/mindmaps", {"ops": [{"op": "save", "id": big["id"], "mt": big["mt"], "rootId": big["rootId"],
                                                       "nodes": {**big["nodes"], big["rootId"]: {**big["nodes"][big["rootId"]], "text": "g2"}}}]})
        self.assertEqual(code, 200, res)

    def test_desk_push_target(self):
        ws = self.ws
        mid = ws.call("/api/mindmaps", {"ops": [{"op": "new", "title": "Montre"}]})[1]["ids"][0]
        code, res = ws.call("/api/desk/push", {"action": "show", "kind": "mindmap", "target": mid})
        self.assertEqual(code, 200, res)
        self.assertIn(mid, [c["target"] for c in ws.call("/api/state")[1]["desk"]["pending"] if c["kind"] == "mindmap"])
        self.assertEqual(ws.call("/api/desk/push", {"action": "show", "kind": "mindmap", "target": "m00000000"})[0], 404)
        ws.call("/api/mindmaps", {"ops": [{"op": "del", "id": mid}]})
        self.assertEqual(ws.call("/api/desk/push", {"action": "show", "kind": "mindmap", "target": mid})[0], 404)


class Wiring(unittest.TestCase):
    def test_registered(self):
        self.assertIn("mindmap", core.TOOLS)
        self.assertIn("def mindmap(", (ROOT / "dispatch" / "server.py").read_text(encoding="utf-8"))
        self.assertIn("mcp__dispatch__mindmap", (ROOT / "maestro" / ".claude" / "settings.json").read_text(encoding="utf-8"))
        prompt = (ROOT / "prompts" / "producer.md").read_text(encoding="utf-8")
        self.assertIn("mindmap(action", prompt)
        self.assertIn("propose, never impose", prompt)
        self.assertIn("mindmap", desk.KINDS)

    def test_journal_labels(self):
        src = (ROOT / "web" / "journal.py").read_text(encoding="utf-8")
        for a in ("mindmap_new", "mindmap_propose", "mindmap_withdraw"):
            self.assertIn(f'"srv.desk_j_{a}"', src)
            for lang in ("fr", "en"):
                self.assertIn(f'"srv.desk_j_{a}"', (ROOT / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))

    def test_i18n_core_keys(self):
        fr, en = (json.loads((ROOT / "i18n" / f"{x}.json").read_text(encoding="utf-8")) for x in ("fr", "en"))
        keys = [k for k in en if k.startswith("core.mindmap_") or k == "srv.mm_retrait_siennes"]
        self.assertGreaterEqual(len(keys), 10)
        for k in keys:
            self.assertIn(k, fr)


if __name__ == "__main__":
    unittest.main()
