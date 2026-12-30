"""Refusal of a task on an unreachable machine (incident of 2026-12-08): check before run_task,
follow_up, extra and meeting turns. Fake metrics.json, simulated ssh, real local sockets
(port open / closed on 127.0.0.1). Run: python3 -m unittest tests.test_joignable."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util
import json
import os
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path
from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="joignable-test-")
os.environ["DISPATCH_HOME"] = TMP.name
spec = importlib.util.spec_from_file_location("core_joignable", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
follow_parts(core)

CFG = {
    "machines": {
        "maison": {"host": "maison", "shell": "cmd", "claude": "claude"},
        "studio": {"host": "studio", "shell": "cmd", "claude": "claude"},
        "4090": {"host": "4090", "shell": "cmd", "claude": "claude"},
        "homelab": {"host": "local", "shell": "posix", "claude": "claude", "transport": "local"},
    },
    "projects": {
        "beta": {"machine": "maison", "path": r"C:\Users\alice\GitHub\beta", "notes": ""},
        "beta-studio": {"machine": "studio", "path": r"C:\Users\Alice\GitHub\beta", "notes": "copie"},
        "beta-4090": {"machine": "4090", "path": r"C:\Users\alice\GitHub\Beta\\", "notes": "copie"},
        "alpha-studio": {"machine": "studio", "path": r"C:\Plastic\Alpha", "notes": ""},
        "maestro-homelab": {"machine": "homelab", "path": "/home/x/maestro", "notes": ""},
    },
}


class FakePopen:
    calls = []

    def __init__(self, cmd, **kw):
        FakePopen.calls.append(cmd)
        self.pid = 999999


def write_metrics(**machines):
    core.METRICS.write_text(json.dumps({"machines": machines}), encoding="utf-8")


class Joignable(unittest.TestCase):
    def setUp(self):
        core.save_config(json.loads(json.dumps(CFG)))
        self.orig = core.check_dir, core.subprocess.Popen, core.ssh_target
        core.check_dir = lambda *a, **kw: ("ok", "")
        core.subprocess.Popen = FakePopen
        FakePopen.calls.clear()
        # Open port (reachable machine) and closed port (immediate refusal) on 127.0.0.1
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen()
        tmp = socket.socket()
        tmp.bind(("127.0.0.1", 0))
        closed = tmp.getsockname()[1]
        tmp.close()
        self.up = {"studio", "4090"}
        self.probed = []

        def target(host):
            self.probed.append(host)
            return "127.0.0.1", self.srv.getsockname()[1] if host in self.up else closed
        core.ssh_target = target
        now = time.time()
        write_metrics(maison={"at": now - 4 * 3600, "offline": True}, studio={"at": now - 20},
                      **{"4090": {"at": now - 30}}, homelab={"at": now - 10})

    def tearDown(self):
        core.check_dir, core.subprocess.Popen, core.ssh_target = self.orig
        self.srv.close()

    def tasks_count(self):
        return sum(1 for p in core.TASKS.iterdir() if p.name != "meetings")

    def test_hors_ligne_refus_immediat(self):
        before = self.tasks_count()
        t0 = time.monotonic()
        with self.assertRaises(ValueError) as e:
            core.run_task("beta", "corrige le bug")
        self.assertLess(time.monotonic() - t0, 1.5)
        msg = str(e.exception)
        at = time.strftime("%H:%M", time.localtime(time.time() - 4 * 3600))
        self.assertIn("maison injoignable depuis", msg)
        self.assertIn(at, msg)
        self.assertIn("beta-studio (sur studio, en ligne)", msg)
        self.assertIn("beta-4090 (sur 4090, en ligne)", msg)
        self.assertNotIn("alpha", msg)
        self.assertIn('"when": "online maison"', msg)
        self.assertEqual(self.probed, ["maison"])
        self.assertEqual(FakePopen.calls, [])
        self.assertEqual(self.tasks_count(), before)

    def test_extra_et_follow_up_refuses(self):
        with self.assertRaises(ValueError):
            core.TOOLS["run_task"](project="beta", prompt="x")  # extra(name="run_task") passe par TOOLS
        self.up.add("maison")
        tid = core.run_task("beta", "x").split()[1]  # PC powered back on (reading still "offline"): launched
        (core.task_dir(tid) / "exit").write_text("0")
        self.up.discard("maison")
        with self.assertRaises(ValueError) as e:
            core.follow_up(tid, "suite")
        self.assertIn("maison injoignable", str(e.exception))
        self.assertEqual(len(FakePopen.calls), 1)

    def test_releve_perime_mais_joignable(self):
        write_metrics(studio={"at": time.time() - 3600})
        out = core.run_task("beta-studio", "x")
        self.assertIn("lancée sur studio", out)
        self.assertEqual(self.probed, ["studio"])
        self.assertEqual(len(FakePopen.calls), 1)

    def test_releve_perime_et_injoignable(self):
        write_metrics(studio={"at": time.time() - 3600})
        self.up.discard("studio")
        with self.assertRaises(ValueError) as e:
            core.run_task("beta-studio", "x")
        self.assertIn("studio injoignable depuis", str(e.exception))
        self.assertIn("beta-4090", str(e.exception))
        self.assertIn("beta (sur maison, hors ligne aussi)", str(e.exception))

    def test_aucun_releve(self):
        core.METRICS.unlink()
        self.up.discard("studio")
        with self.assertRaises(ValueError) as e:
            core.run_task("alpha-studio", "x")
        self.assertIn("studio injoignable (aucun relevé)", str(e.exception))

    def test_en_ligne_aucun_test_reseau(self):
        orig = core.tcp_reachable
        core.tcp_reachable = lambda *a, **kw: self.fail("test réseau alors que le relevé est frais")
        try:
            core.run_task("beta-4090", "x")
        finally:
            core.tcp_reachable = orig
        self.assertEqual(self.probed, [])
        self.assertEqual(len(FakePopen.calls), 1)

    def test_homelab_jamais_teste(self):
        write_metrics(homelab={"at": 0, "offline": True})
        core.reach_check(core.load_config(), "maestro-homelab")  # does not raise
        self.assertEqual(self.probed, [])

    def test_ssh_echoue_apres_releve_frais(self):
        core.check_dir = lambda *a, **kw: ("unreachable", "ssh: connect to host studio port 22: Connection timed out")
        with self.assertRaises(ValueError) as e:
            core.run_task("beta-studio", "x")
        self.assertIn("Connection timed out", str(e.exception))
        core.check_dir = lambda *a, **kw: ("slow", "timed out after 40 seconds")
        core.run_task("beta-studio", "x")  # connected but slow: launch as before
        self.assertEqual(len(FakePopen.calls), 1)

    def test_reunion_refusee(self):
        meetings = core.MEETINGS
        before = set(meetings.iterdir()) if meetings.exists() else set()
        with self.assertRaises(ValueError) as e:
            core.meeting_open("beta", "plan")
        self.assertIn("maison injoignable", str(e.exception))
        self.assertEqual(set(meetings.iterdir()) if meetings.exists() else set(), before)

    def test_meme_depot(self):
        cfg = core.load_config()
        self.assertEqual(sorted(core.same_repo(cfg, "beta")), ["beta-4090", "beta-studio"])
        self.assertEqual(sorted(core.same_repo(cfg, "beta-studio")), ["beta", "beta-4090"])
        self.assertEqual(core.same_repo(cfg, "alpha-studio"), [])


if __name__ == "__main__":
    unittest.main()
