"""Post-its of the desk (docs/postits.md): store web/postits.py (operations, limits, stale edit 409, delete / undo / expiry,
atomic batch, fallback folder), card key n: (boxes.KEY_RE, fiches.item_key), desk command kind `postit`, real app.py routes
(/api/postits, /api/state postits_rev, /api/desk/push target check), the Producer's `postit` tool (dispatch/core.py)
against the real desk, registration (TOOLS, server.py, settings.json), journal label, page wiring. No browser (the page:
tests/test_postits_ui.py). Run: ~/dispatch/.venv/bin/python -m unittest tests.test_postits"""
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "web"))
import test_layout as tl  # noqa: E402  (WebServer)
import postits  # noqa: E402
import boxes  # noqa: E402
import fiches  # noqa: E402
import desk  # noqa: E402

TMP = tempfile.TemporaryDirectory(prefix="postits-test-")
HOME = Path(TMP.name) / "dispatch"
HOME.mkdir()
(HOME / "config.json").write_text(json.dumps({"machines": {}, "projects": {}}), encoding="utf-8")
os.environ["DISPATCH_HOME"] = str(HOME)
spec = importlib.util.spec_from_file_location("core_postits", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)


class Clock:
    def __init__(self):
        self.t = 1_800_000_000_000

    def __call__(self):
        return self.t


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = Clock()
        self.path = Path(self.tmp.name) / "web" / "postits.json"
        self.s = postits.Store([self.path], clock=self.clock)

    def tearDown(self):
        self.tmp.cleanup()

    def new(self, title="Reconnect", body="```\n/mcp\n```", by="director"):
        return self.s.change([{"op": "new", "title": title, "body": body, "by": by}])["ids"][0]

    def note(self, nid):
        return next(n for n in self.s.get()["notes"] if n["id"] == nid)

    def test_new_edit_and_reload(self):
        nid = self.new(title="  Reconnecter   le MCP ", by="producer")
        self.assertRegex(nid, r"^n[0-9a-f]{8}$")
        n = self.note(nid)
        self.assertEqual((n["title"], n["by"], n["mby"], n["at"], n["mt"]), ("Reconnecter le MCP", "producer", "producer", self.clock.t, self.clock.t))
        rev = self.s.rev()
        res = self.s.change([{"op": "edit", "id": nid, "body": "texte", "mt": n["mt"]}])  # same ms: mt still moves on
        n2 = next(x for x in res["notes"] if x["id"] == nid)
        self.assertEqual((n2["title"], n2["body"], n2["mby"]), ("Reconnecter le MCP", "texte", "director"))
        self.assertGreater(n2["mt"], n["mt"])
        self.assertEqual(res["rev"], rev + 1)
        again = postits.Store([self.path], clock=self.clock)  # read back from the file
        self.assertEqual(next(x for x in again.get()["notes"] if x["id"] == nid)["body"], "texte")
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["version"], 1)

    def test_stale_edit_refused(self):
        nid = self.new()
        mt = self.note(nid)["mt"]
        self.clock.t += 5
        self.s.change([{"op": "edit", "id": nid, "title": "Autre PC", "mt": mt}])
        with self.assertRaises(postits.PostitError) as c:
            self.s.change([{"op": "edit", "id": nid, "title": "Moi", "mt": mt}])
        self.assertEqual(c.exception.code, 409)
        self.assertEqual(c.exception.extra["note"]["title"], "Autre PC")  # the current note comes back
        self.assertEqual(self.note(nid)["title"], "Autre PC")
        with self.assertRaises(postits.PostitError) as c:
            self.s.change([{"op": "edit", "id": nid, "title": "x"}])  # no mt: refused too
        self.assertEqual(c.exception.code, 409)

    def test_limits(self):
        for op, code in (({"op": "new", "title": "x" * (postits.TITLE_MAX + 1)}, 413),
                         ({"op": "new", "title": "t", "body": "x" * (postits.BODY_MAX + 1)}, 413),
                         ({"op": "new", "title": " ", "body": "\n"}, 400),
                         ({"op": "edit", "id": "../x", "mt": 1}, 400),
                         ({"op": "edit", "id": "n00000000", "mt": 1}, 404),
                         ({"op": "move", "id": "n00000000"}, 400), ("x", 400)):
            with self.assertRaises(postits.PostitError, msg=op) as c:
                self.s.change([op])
            self.assertEqual(c.exception.code, code, op)
        self.new(title="t", body="x" * postits.BODY_MAX)  # exactly at the limit
        for ops in ([], None, [{"op": "del", "id": "n00000000"}] * (postits.MAX_OPS + 1)):
            with self.assertRaises(postits.PostitError):
                self.s.change(ops)

    def test_max_notes(self):
        self.s.change([{"op": "new", "title": f"t{i}"} for i in range(postits.MAX_OPS)])
        old = postits.MAX_NOTES
        postits.MAX_NOTES = postits.MAX_OPS
        try:
            with self.assertRaises(postits.PostitError) as c:
                self.new()
            self.assertEqual(c.exception.code, 413)
        finally:
            postits.MAX_NOTES = old

    def test_batch_is_atomic_and_by_whitelisted(self):
        with self.assertRaises(postits.PostitError):
            self.s.change([{"op": "new", "title": "a"}, {"op": "new", "title": "x" * 500}])
        self.assertEqual(self.s.get()["notes"], [])
        self.assertEqual(self.s.rev(), 0)
        nid = self.new(by="root")
        self.assertEqual(self.note(nid)["by"], "director")

    def test_delete_undo_expiry(self):
        nid = self.new()
        self.s.change([{"op": "del", "id": nid}])
        self.assertTrue(self.note(nid)["gone"])  # still listed, flagged: Undo
        self.assertFalse(self.s.live(nid))
        with self.assertRaises(postits.PostitError) as c:
            self.s.change([{"op": "edit", "id": nid, "title": "x", "mt": self.note(nid)["mt"]}])
        self.assertEqual(c.exception.code, 404)
        self.s.change([{"op": "undel", "id": nid}])
        self.assertNotIn("gone", self.note(nid))
        self.assertTrue(self.s.live(nid))
        self.s.change([{"op": "del", "id": nid}])
        self.clock.t += postits.GONE_KEEP * 1000 + 1
        self.assertEqual(self.s.get()["notes"], [])  # purged at read time
        self.assertIn(nid, json.loads(self.path.read_text(encoding="utf-8"))["dead"])
        self.assertEqual(self.s.change([{"op": "undel", "id": nid}])["notes"], [])  # removed for good

    def test_invalid_file_set_aside(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{pas du json", encoding="utf-8")
        s = postits.Store([self.path], clock=self.clock)
        s.change([{"op": "new", "title": "t"}])
        kept = list(self.path.parent.glob("postits.json.illisible-*"))
        self.assertEqual([k.read_text(encoding="utf-8") for k in kept], ["{pas du json"])
        self.assertTrue(s.doubt)

    def test_fallback_path(self):
        ro = Path(self.tmp.name) / "ro"
        ro.write_text("fichier, pas dossier")
        s = postits.Store([ro / "postits.json", self.path], clock=self.clock)
        s.change([{"op": "new", "title": "t"}])
        self.assertTrue(self.path.exists())
        self.assertEqual(postits.Store.beside([Path("/x/web/layout.json")]).paths, [Path("/x/web/postits.json")])


class Keys(unittest.TestCase):
    def test_card_key(self):
        for k in ("n:n1a2b3c4d", "n:n0000ffff"):
            self.assertTrue(boxes.KEY_RE.match(k), k)
        for k in ("n:", "n:../x", "n:" + "a" * 41):
            self.assertFalse(boxes.KEY_RE.match(k), k)
        self.assertEqual(fiches.item_key({"k": "note", "id": "n1a2b3c4d", "at": 1}), "n:n1a2b3c4d")
        with tempfile.TemporaryDirectory() as d:
            st = boxes.Store([Path(d) / "boxes.json"])
            st.change([{"op": "new", "id": "p1", "name": "Notes"},
                       {"op": "put", "id": "p1", "key": "n:n1a2b3c4d", "o": 0, "it": {"k": "note", "id": "n1a2b3c4d", "at": 1}}])
            self.assertEqual([x["key"] for x in st.get()["boxes"][0]["items"]], ["n:n1a2b3c4d"])
            self.assertEqual(st.files(), {})  # not a file card: nothing copied

    def test_desk_kind(self):
        with tempfile.TemporaryDirectory() as d:
            s = desk.Store([Path(d) / "desk.json"])
            self.assertEqual(s.push({"action": "show", "kind": "postit", "target": "n1a2b3c4d"})["status"], "queued")
            with self.assertRaises(desk.DeskError):
                s.push({"action": "show", "kind": "postit", "target": "../n1"})


@unittest.skipUnless(tl.VENV_PY.exists(), "venv de dispatch absent")
class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = tl.WebServer()
        os.environ["MAESTRO_DESK_URL"] = cls.ws.base

    @classmethod
    def tearDownClass(cls):
        cls.ws.close()

    def test_routes(self):
        ws = self.ws
        code, st = ws.call("/api/state")
        rev0 = st["postits_rev"]
        code, res = ws.call("/api/postits", {"ops": [{"op": "new", "title": "Route", "body": "corps", "by": "director"}]})
        self.assertEqual(code, 200, res)
        nid = res["ids"][0]
        self.assertGreater(ws.call("/api/state")[1]["postits_rev"], rev0)
        notes = ws.call("/api/postits")[1]["notes"]
        n = next(x for x in notes if x["id"] == nid)
        self.assertEqual((n["title"], n["body"]), ("Route", "corps"))
        code, ok = ws.call("/api/postits", {"ops": [{"op": "edit", "id": nid, "body": "v2", "mt": n["mt"]}]})
        self.assertEqual(code, 200, ok)
        code, err = ws.call("/api/postits", {"ops": [{"op": "edit", "id": nid, "body": "v3", "mt": n["mt"]}]})
        self.assertEqual(code, 409, err)
        self.assertEqual(err["note"]["body"], "v2")
        self.assertEqual(ws.call("/api/postits", {"ops": [{"op": "new", "title": "x" * 200}]})[0], 413)
        # another page cannot write (no X-Maestro)
        code, _ = ws.call("/api/postits", {"ops": [{"op": "del", "id": nid}]}, headers={"X-Maestro": "0"})
        self.assertEqual(code, 403)
        # long body in French (escaped JSON larger than MAX_MESSAGE * 4 bytes) still accepted
        code, res = ws.call("/api/postits", {"ops": [{"op": "new", "title": "long", "body": "é" * postits.BODY_MAX}]})
        self.assertEqual(code, 200, res)

    def test_desk_push_target(self):
        nid = core.postit("new", title="Montre-moi", body="x").split()[1]
        self.assertIn("queued", core.desk_show("postit", nid))
        self.assertIn(nid, [c["target"] for c in self.ws.call("/api/state")[1]["desk"]["pending"] if c["kind"] == "postit"])
        with self.assertRaises(ValueError):
            core.desk_show("postit", "n00000000")
        core.postit("delete", nid)
        with self.assertRaises(ValueError):  # deleted: refused
            core.desk_show("postit", nid)

    def test_tool(self):
        out = core.postit("new", title="Reconnecter le MCP", body="Dans tmux :\n\n```\n/mcp\n```")
        nid = out.split()[1]
        self.assertRegex(nid, r"^n[0-9a-f]{8}$")
        n = next(x for x in self.ws.call("/api/postits")[1]["notes"] if x["id"] == nid)
        self.assertEqual((n["by"], n["mby"]), ("producer", "producer"))
        self.assertIn(nid, core.postit("list"))
        self.assertIn("/mcp", core.postit("read", nid))
        self.assertIn(nid, core.postit("edit", nid, body="Nouveau"))
        n = next(x for x in self.ws.call("/api/postits")[1]["notes"] if x["id"] == nid)
        self.assertEqual((n["title"], n["body"]), ("Reconnecter le MCP", "Nouveau"))  # empty title = unchanged
        with self.assertRaises(ValueError):
            core.postit("edit", nid)  # nothing to change
        with self.assertRaises(ValueError):
            core.postit("read", "n00000000")
        with self.assertRaises(ValueError):
            core.postit("burn", nid)
        core.postit("delete", nid)
        self.assertNotIn(nid, core.postit("list"))
        self.assertTrue(next(x for x in self.ws.call("/api/postits")[1]["notes"] if x["id"] == nid)["gone"])
        log = [json.loads(x) for x in core.DESK_LOG.read_text(encoding="utf-8").splitlines()]
        acts = [j["action"] for j in log if j.get("target") == nid]
        self.assertEqual(acts, ["postit_new", "postit_edit", "postit_delete"])

    def test_tool_desk_unreachable(self):
        old = os.environ["MAESTRO_DESK_URL"]
        os.environ["MAESTRO_DESK_URL"] = f"http://127.0.0.1:{tl.free_port()}"
        try:
            with self.assertRaises(ValueError) as c:
                core.postit("list")
            self.assertIn("127.0.0.1", str(c.exception))
        finally:
            os.environ["MAESTRO_DESK_URL"] = old


class Wiring(unittest.TestCase):
    def test_registered(self):
        self.assertIn("postit", core.TOOLS)
        self.assertIn("def postit(", (ROOT / "dispatch" / "server.py").read_text(encoding="utf-8"))
        self.assertIn("mcp__dispatch__postit", (ROOT / "maestro" / ".claude" / "settings.json").read_text(encoding="utf-8"))
        self.assertIn("postit(action", (ROOT / "prompts" / "producer.md").read_text(encoding="utf-8"))
        self.assertIn("postit", desk.KINDS)

    def test_journal_labels(self):
        src = (ROOT / "web" / "journal.py").read_text(encoding="utf-8")
        for a in ("postit_new", "postit_edit", "postit_delete"):
            self.assertIn(f'"srv.desk_j_{a}"', src)

    def test_page(self):
        js = (ROOT / "web" / "static" / "app.js").read_text(encoding="utf-8")
        for needle in ("'/api/postits'", "D.postits_rev", "'note'", "data-fm=\"note\"", "PI_PFX", ".pi-body", "postit"):
            self.assertIn(needle, js)
        # Never deleted or lost without a confirmation (docs/postits.md « Delete »): × routed to piClose, ask before
        # del and before discarding unsaved text, « Supprimés » with « Restaurer », toolbar button
        for needle in ("if (wins[id]?.type === 'note') piClose(id); else closeWin(id);", "piAsk(id, 'del', () => piDelete(id))",
                       "piAsk(id, 'discard'", "data-pi-undel", "op: 'undel'", "$('#pi-btn')", "talkList.ask = d.dataset.dlDel", "data-dl-yes"):
            self.assertIn(needle, js)
        self.assertNotIn("piDelete(id); }", js)  # the ⋯ menu never deletes directly
        html = (ROOT / "web" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="pi-btn"', html)
        self.assertEqual(postits.GONE_KEEP, 7 * 86400)
        css = (ROOT / "web" / "static" / "app.css").read_text(encoding="utf-8")
        for needle in ("--tape:rgba(210,210,215,.2)", "--tape:rgba(150,138,118,.18)", ".pi-tape", ".pi-body"):
            self.assertIn(needle, css)


if __name__ == "__main__":
    unittest.main()
