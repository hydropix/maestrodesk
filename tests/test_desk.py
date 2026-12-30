"""Producer desk tools, part 1 (docs/desk-tools.md): end_meeting (inactivity guard, force, archiving, journal),
box_arrange (against a fake desk serving the real web/boxes.py), desk_view, tool registration. No browser, no network:
temporary folders, local fake HTTP server.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_desk"""
import importlib.util
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="desk-test-")
HOME = Path(TMP.name) / "dispatch"
HOME.mkdir()
(HOME / "config.json").write_text(json.dumps({"machines": {}, "projects": {}}), encoding="utf-8")
os.environ["DISPATCH_HOME"] = str(HOME)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


core = load("core_desk", ROOT / "dispatch" / "core.py")
sys.path.append(str(ROOT / "web"))  # boxes.py imports store_file.py
boxes = load("boxes_desk", ROOT / "web" / "boxes.py")
STORE = boxes.Store([Path(TMP.name) / "boxes.json"])
SEEN = []  # (method, path, useful headers)
LAYOUT = {"layout": {"wins": {"mt:r1": {"type": "meeting"}, "t:x": {"type": "task", "min": True}}, "order": ["t:x", "mt:r1"]},
          "at": "2026-12-13T10:00:00Z"}


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        SEEN.append(("GET", self.path, self.headers.get("X-Maestro")))
        path = self.path.split("?")[0]
        if path == "/api/boxes":
            return self._send(200, STORE.get())
        if path == "/api/layout":
            return self._send(200, LAYOUT)
        if path == "/api/presence":
            return self._send(200, {"typing_age": 3.0, "where": {"lieu": "studio", "appareil": "pc", "age": 12.0}})
        self._send(404, {"error": "inconnu"})

    def do_POST(self):
        SEEN.append(("POST", self.path, self.headers.get("X-Maestro")))
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        try:
            return self._send(200, STORE.change(data.get("ops")))
        except boxes.BoxError as e:
            return self._send(e.code, {"error": str(e)})


SRV = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=SRV.serve_forever, daemon=True).start()
os.environ["MAESTRO_DESK_URL"] = f"http://127.0.0.1:{SRV.server_address[1]}"


def make_meeting(mid, by="bureau", state="open", ago=0, turns=None):
    d = core.MEETINGS / mid
    d.mkdir(parents=True, exist_ok=True)
    at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - ago))
    m = {"id": mid, "project": "p", "machine": "labo", "subject": "sujet " + mid, "context": "", "state": state, "by": by,
         "test": False, "session_id": "s-" + mid, "created": at, "turns": turns or [], "plan": None, "notify": None,
         "extra_projects": []}
    core.write_meeting(d, m)
    return mid


def journal():
    return [json.loads(x) for x in core.DESK_LOG.read_text(encoding="utf-8").splitlines()] if core.DESK_LOG.exists() else []


class EndMeeting(unittest.TestCase):
    def test_director_meeting_recent_refused_then_force(self):
        mid = make_meeting("r1213-100000-aaaa", by="bureau", ago=3600)
        with self.assertRaises(ValueError) as c:
            core.end_meeting(mid)
        self.assertIn("REFUSED", str(c.exception))
        self.assertEqual(core.read_meeting(core.meeting_dir(mid))["state"], "open")
        self.assertEqual(journal()[-1]["status"], "refused")
        self.assertIn("force override", core.end_meeting(mid, force=True))
        self.assertEqual(core.read_meeting(core.meeting_dir(mid))["state"], "ended")
        self.assertTrue(journal()[-1]["force"])

    def test_director_meeting_idle_over_24h_ends_and_archives(self):
        mid = make_meeting("r1207-140757-d41d", by="bureau", ago=6 * 86400)
        msg = core.end_meeting(mid, archive=True)
        m = core.read_meeting(core.meeting_dir(mid))
        self.assertEqual((m["state"], bool(m.get("archived"))), ("ended", True))
        self.assertIn("archives", msg)

    def test_activity_is_last_director_message(self):
        old = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 60))
        mid = make_meeting("r1213-100000-bbbb", by="bureau", ago=3 * 86400, turns=[{"n": 1, "kind": "say", "text": "x", "at": old}])
        with self.assertRaises(ValueError):
            core.end_meeting(mid)

    def test_producer_meeting_30_min_threshold(self):
        with self.assertRaises(ValueError):
            core.end_meeting(make_meeting("r1213-100000-cccc", by="maestro", ago=600))
        core.end_meeting(make_meeting("r1213-100000-dddd", by="maestro", ago=3600))

    def test_concluding_refused_and_done_states_idempotent(self):
        with self.assertRaises(ValueError):
            core.end_meeting(make_meeting("r1213-100000-eeee", by="maestro", state="concluding", ago=7 * 86400))
        mid = make_meeting("r1213-100000-ffff", state="ended", ago=86400 * 9)
        self.assertIn("already ended", core.end_meeting(mid))

    def test_unknown_meeting(self):
        with self.assertRaises(ValueError):
            core.end_meeting("r0000-000000-0000")


class Boxes(unittest.TestCase):
    def test_cycle(self):
        mid = make_meeting("r1213-110000-1111")
        say = core.box_arrange("new", name="Meetings to close")
        bid = re.search(r"Box (\w+)", say).group(1)
        self.assertIn(bid, core.box_arrange("list"))
        core.box_arrange("put", box=bid, items=[{"kind": "meeting", "id": mid}])
        b = next(x for x in STORE.get()["boxes"] if x["id"] == bid)
        self.assertEqual([x["key"] for x in b["items"]], ["mt:" + mid])
        self.assertEqual(b["items"][0]["it"]["k"], "meet")
        core.box_arrange("rename", box=bid, name="Other")
        core.box_arrange("out", box=bid, items=[{"kind": "meeting", "id": mid}])
        self.assertEqual(next(x for x in STORE.get()["boxes"] if x["id"] == bid)["items"], [])
        core.box_arrange("delete", box=bid)
        self.assertTrue(next(x for x in STORE.get()["boxes"] if x["id"] == bid).get("gone"))
        self.assertTrue(all(h[2] == "1" for h in SEEN))  # X-Maestro header always sent
        self.assertTrue({"box_new", "box_put", "box_rename", "box_out", "box_delete"} <= {j["action"] for j in journal()})

    def test_errors(self):
        with self.assertRaises(ValueError):
            core.box_arrange("put", box="nope", items=[{"kind": "meeting", "id": "x"}])
        bid = re.search(r"Box (\w+)", core.box_arrange("new")).group(1)
        with self.assertRaises(ValueError):
            core.box_arrange("put", box=bid, items=[{"kind": "meeting", "id": "r9999-000000-0000"}])
        with self.assertRaises(ValueError):
            core.box_arrange("put", box=bid, items=[{"kind": "file", "id": "x"}])
        with self.assertRaises(ValueError):
            core.box_arrange("jongler", box=bid)

    def test_bureau_unreachable(self):
        old = os.environ["MAESTRO_DESK_URL"]
        os.environ["MAESTRO_DESK_URL"] = "http://127.0.0.1:9"
        try:
            with self.assertRaises(ValueError) as c:
                core.box_arrange("list")
            self.assertIn("unreachable", str(c.exception))
            self.assertIn("unavailable", core.desk_view())  # read-only: degraded, never crashes
        finally:
            os.environ["MAESTRO_DESK_URL"] = old


class View(unittest.TestCase):
    def test_desk_view(self):
        make_meeting("r1207-140757-d41d", ago=6 * 86400)
        os.utime(core.MEETINGS / "r1207-140757-d41d" / "meeting.json", None)
        txt = core.desk_view()
        self.assertIn("typing", txt)
        self.assertIn("t:x (task, collapsed)", txt)
        self.assertIn("mt:r1", txt)
        self.assertIn("boxes", txt)


class Registered(unittest.TestCase):
    def test_tools_and_permissions(self):
        for n in ("end_meeting", "desk_view", "box_arrange"):
            self.assertIn(n, core.TOOLS)
            self.assertIn(f"def {n}(", (ROOT / "dispatch" / "server.py").read_text(encoding="utf-8"))
            self.assertIn(f"mcp__dispatch__{n}", (ROOT / "maestro" / ".claude" / "settings.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
