"""Producer desk tools, part 2 (docs/desk-tools.md): command queue (web/desk.py: TTL, duplicate, rate, single claim), real
app.py /api/desk/* routes (push restricted to the host, ack, /api/state), dispatch/core.py tools desk_show / desk_close /
desk_status, "producer" source of the journal. No browser (the page side, deskTick, is checked in Chromium on the host).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_desk_bureau"""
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
import desk  # noqa: E402

TMP = tempfile.TemporaryDirectory(prefix="desk2-test-")
HOME = Path(TMP.name) / "dispatch"
HOME.mkdir()
(HOME / "config.json").write_text(json.dumps({"machines": {}, "projects": {}}), encoding="utf-8")
os.environ["DISPATCH_HOME"] = str(HOME)
spec = importlib.util.spec_from_file_location("core_desk2", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = Clock()
        self.path = Path(self.tmp.name) / "web" / "desk.json"
        self.s = desk.Store([self.path], self.clock)

    def tearDown(self):
        self.tmp.cleanup()

    def cmd(self, target="r1213-100000-aaaa", **kw):
        return {"action": "show", "kind": "meeting", "target": target, **kw}

    def test_push_pending_ack_once(self):
        r = self.s.push(self.cmd(urgent=True, note="  look   at this "))
        pend = self.s.public()["pending"]
        self.assertEqual([c["id"] for c in pend], [r["id"]])
        self.assertEqual((pend[0]["urgent"], pend[0]["note"]), (True, "look at this"))
        self.assertEqual(self.s.ack(r["id"], "applied", "PC")["won"], True)
        self.assertEqual(self.s.ack(r["id"], "applied", "phone"), {"won": False, "status": "applied"})
        self.assertEqual(self.s.public()["pending"], [])
        self.assertEqual(self.s.public()["done"][0]["by"], "PC")
        self.assertEqual(desk.Store([self.path], self.clock).log()[0]["status"], "applied")  # relu du fichier

    def test_duplicate_and_rate(self):
        a = self.s.push(self.cmd())
        self.assertTrue(self.s.push(self.cmd())["dup"] and self.s.push(self.cmd())["id"] == a["id"])
        for i in range(9):
            self.s.push(self.cmd(f"r1213-1000{i:02d}-bbbb"))
        with self.assertRaises(desk.DeskError) as c:
            self.s.push(self.cmd("r1213-200000-cccc"))
        self.assertEqual(c.exception.code, 429)
        self.clock.t += 601  # window elapsed
        self.s.push(self.cmd("r1213-200000-cccc"))

    def test_ttl_expires(self):
        r = self.s.push(self.cmd())
        self.clock.t += desk.TTL + 1
        self.assertEqual(self.s.public()["pending"], [])
        self.assertEqual(self.s.ack(r["id"], "applied"), {"won": False, "status": "expired"})
        self.assertEqual(self.s.log()[0]["status"], "expired")

    def test_validation(self):
        for bad in ({"action": "move", "kind": "meeting", "target": "x"}, {"action": "show", "kind": "box", "target": "x"},
                    {"action": "show", "kind": "meeting", "target": "../x"}, {"action": "show", "kind": "file", "target": "h:../etc/passwd"},
                    {"action": "show", "kind": "file", "target": "/etc/passwd"}, {"action": "show", "kind": "task", "target": ""}):
            with self.assertRaises(desk.DeskError, msg=bad):
                self.s.push(bad)
        self.s.push({"action": "show", "kind": "file", "target": "h:docs/plan v2.md"})
        self.s.push({"action": "close", "kind": "file", "target": "2026-12-13/capture.png"})

    def test_fallback_path(self):
        ro = Path(self.tmp.name) / "ro"
        ro.write_text("fichier, pas dossier")
        s = desk.Store([ro / "desk.json", self.path], self.clock)  # premier chemin impossible : repli
        s.push(self.cmd())
        self.assertTrue(self.path.exists())


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = tl.WebServer()
        cls.mid = "r1213-100000-abcd"
        d = Path(cls.ws.tmp.name) / "dispatch" / "tasks" / "meetings" / cls.mid
        d.mkdir(parents=True)
        (d / "meeting.json").write_text(json.dumps({
            "id": cls.mid, "project": "p", "machine": "labo", "subject": "Sujet", "context": "", "state": "open", "by": "bureau",
            "test": False, "session_id": "s", "created": "2026-12-13 10:00:00", "turns": [], "plan": None, "notify": None,
            "extra_projects": []}), encoding="utf-8")
        os.environ["MAESTRO_DESK_URL"] = cls.ws.base

    @classmethod
    def tearDownClass(cls):
        cls.ws.close()

    def test_flow(self):
        out = core.desk_show("meeting", self.mid, urgent=True)
        cid = out.split()[1]
        self.assertIn("queued", out)
        st, state = self.ws.call("/api/state")
        self.assertEqual([c["id"] for c in state["desk"]["pending"]], [cid])
        self.assertEqual(state["desk"]["pending"][0]["urgent"], True)
        self.assertIn("already waiting", core.desk_show("meeting", self.mid, urgent=True))
        self.assertIn("WAITING", core.desk_status())
        code, res = self.ws.call("/api/desk/ack", {"id": cid, "status": "applied", "client": "PC"})
        self.assertEqual((code, res["won"]), (200, True))
        self.assertEqual(self.ws.call("/api/desk/ack", {"id": cid, "status": "applied", "client": "phone"})[1]["won"], False)
        self.assertIn("applied (PC)", core.desk_status())
        self.assertIn(cid, "".join(x["id"] for x in self.ws.call("/api/state")[1]["desk"]["done"]))
        log = [json.loads(x) for x in core.DESK_LOG.read_text(encoding="utf-8").splitlines()]
        self.assertTrue(any(j["action"] == "desk_show" and j["status"] == "queued" and j["id"] == cid for j in log))

    def test_unknown_target_and_close(self):
        with self.assertRaises(ValueError) as c:
            core.desk_show("meeting", "r0101-000000-0000")
        self.assertIn("nknown", str(c.exception))
        with self.assertRaises(ValueError):
            core.desk_show("task", "0101-000000-zzzz")
        self.assertIn("closing", core.desk_close("meeting", self.mid))
        self.assertTrue(any(j["status"] == "refused" for j in
                            (json.loads(x) for x in core.DESK_LOG.read_text(encoding="utf-8").splitlines())))

    def test_push_refused_from_a_page_or_remote(self):
        # a browser page sends Origin: never accepted to queue a command
        code, res = self.ws.call("/api/desk/push", {"action": "show", "kind": "meeting", "target": self.mid},
                                 headers={"Origin": self.ws.base})
        self.assertEqual(code, 403, res)
        self.assertEqual(self.ws.call("/api/desk/push", {"action": "x"})[0], 400)  # local mais invalide

    def test_journal_source(self):
        code, j = self.ws.call("/api/journal")
        self.assertEqual(code, 200)
        self.assertIn("producer", j["sources"])
        self.assertNotIn("error", j["sources"]["producer"])


class Wiring(unittest.TestCase):
    def test_client_and_tools_are_wired(self):
        js = (ROOT / "web" / "static" / "app.js").read_text(encoding="utf-8")
        for needle in ("pollStep(deskTick)", "/api/desk/ack", "D?.desk?.pending", "'desk'])"):
            self.assertIn(needle, js)
        for n in ("desk_show", "desk_close", "desk_status"):
            self.assertIn(n, core.TOOLS)
            self.assertIn(f"def {n}(", (ROOT / "dispatch" / "server.py").read_text(encoding="utf-8"))
            self.assertIn(f"mcp__dispatch__{n}", (ROOT / "maestro" / ".claude" / "settings.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
