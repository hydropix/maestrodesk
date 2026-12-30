"""Real stop of a task on its machine (incident of 2026-12-08, 1208-131759-298b: cancel_task said
"stopped" but claude.exe was still running on the Windows PC). Run: python3 -m unittest tests.test_arret_distant
No network by default; real trial on a Windows PC (fake ping command, never claude):
MAESTRO_TEST_WIN=pc-office python3 -m unittest tests.test_arret_distant.PcWindows"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="dispatch-arret-")
os.environ["DISPATCH_HOME"] = TMP.name
spec = importlib.util.spec_from_file_location("core_arret", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
follow_parts(core)

SID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def save_cfg(machines, projects=None):
    core.save_config({"machines": machines, "projects": projects or {}})


def running_task(task_id, machine="pc", **extra):
    d = core.TASKS / task_id
    d.mkdir()
    (d / "out.json").write_text("")
    core.write_meta(d, {"task_id": task_id, "project": "p", "machine": machine, "session_id": SID,
                        "pid": None, "started": "2026-12-08 13:17:59", "prompt_preview": "x", **extra})
    return d


class Commande(unittest.TestCase):
    def test_marques(self):
        self.assertEqual(core.stop_marks("1208-131759-298b", SID), ["MAESTRO_TASK=1208-131759-298b", SID])
        self.assertEqual(core.stop_marks("r1208-101010-abcd-t02", None), ["MAESTRO_TASK=r1208-101010-abcd-t02"])
        for bad in ("x' ; rm -rf ~", "a b c d e f g h", "abc"):
            with self.assertRaises(ValueError):
                core.stop_marks(bad, None)

    def test_windows_encode_et_court(self):
        remote, stdin = core.stop_command({"shell": "cmd"}, core.stop_marks("1208-131759-298b", SID))
        self.assertIsNone(stdin)
        self.assertTrue(remote.startswith("powershell "))
        self.assertNotIn("MAESTRO_TASK", remote)  # encoded marks: never in its own command line
        self.assertNotIn(SID, remote)
        self.assertLess(len(remote), 8000)  # cmd.exe limit: 8191

    def test_posix_par_entree_standard(self):
        remote, stdin = core.stop_command({"shell": "posix"}, ["MAESTRO_TASK=1208-131759-298b"])
        self.assertEqual(remote, "sh -s")
        self.assertIn("MAESTRO_TASK=1208-131759-298b", stdin)

    def test_parse(self):
        self.assertEqual(core.parse_stop("bruit\nMSTOP found=3 left=0 names=claude.exe,cmd.exe leftnames=\n"),
                         {"found": 3, "left": 0, "names": ["claude.exe", "cmd.exe"], "left_names": []})
        self.assertIsNone(core.parse_stop("#< CLIXML\n"))

    def test_marque_dans_la_commande_lancee(self):
        save_cfg({"pc": {"host": "pc", "shell": "cmd", "claude": "claude"}},
                 {"p": {"machine": "pc", "path": r"C:\p"}})
        seen = []

        class FakeProc:
            pid = 0

        saved = core.reach_check, core.check_dir, core.subprocess.Popen
        core.reach_check = lambda *a: None
        core.check_dir = lambda *a, **k: ("ok", "")
        core.subprocess.Popen = lambda cmd, **kw: seen.append(cmd) or FakeProc()
        try:
            meta = core.launch("p", "bonjour")
        finally:
            core.reach_check, core.check_dir, core.subprocess.Popen = saved
        remote = seen[0][-1]
        self.assertIn(f'set "MAESTRO_TASK={meta["task_id"]}" && ', remote)
        self.assertIn('set "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1" && ', remote)
        self.assertIn('set "CLAUDE_CODE_SUBAGENT_MODEL=sonnet" && claude', remote)


class ArretLocalPosix(unittest.TestCase):
    """The posix script (STOP_SH) really executed on this machine, on a tree marked as fake."""

    def test_arbre_marque_tue_et_verifie(self):
        mark = f"MAESTRO_TASK=test-{os.getpid()}-{int(time.time())}"
        root = subprocess.Popen(["sh", "-c", f": {mark}; sleep 300 & sleep 301; wait"], start_new_session=True)
        try:
            time.sleep(0.5)
            kids = subprocess.run(["pgrep", "-P", str(root.pid)], capture_output=True, text=True).stdout.split()
            self.assertEqual(len(kids), 2)
            remote, stdin = core.stop_command({"shell": "posix"}, [mark])
            r = subprocess.run(["sh", "-s"], input=stdin, capture_output=True, text=True, timeout=30)
            res = core.parse_stop(r.stdout)
            self.assertIsNotNone(res, r.stdout + r.stderr)
            self.assertEqual(res["found"], 3)
            self.assertEqual(res["left"], 0)
            self.assertIn("sleep", res["names"])
            root.wait(timeout=5)
            for k in kids:
                self.assertFalse(Path(f"/proc/{k}").exists() and "sleep" in Path(f"/proc/{k}/cmdline").read_text())
            # Nothing left: 2nd call = nothing found
            res = core.parse_stop(subprocess.run(["sh", "-s"], input=stdin, capture_output=True, text=True).stdout)
            self.assertEqual((res["found"], res["left"]), (0, 0))
        finally:
            if root.poll() is None:
                os.killpg(root.pid, 9)
                root.wait()


class Annuler(unittest.TestCase):
    def setUp(self):
        save_cfg({"pc": {"host": "pc", "shell": "cmd", "claude": "claude"},
                  "homelab": {"host": "local", "shell": "posix", "transport": "local"}})
        self.calls = []
        self.saved = core.remote_stop

    def tearDown(self):
        core.remote_stop = self.saved

    def stub(self, res):
        core.remote_stop = lambda machine, marks: self.calls.append((machine["host"], marks)) or res

    def test_verifie(self):
        self.stub({"found": 4, "left": 0, "names": ["claude.exe", "cmd.exe"], "left_names": []})
        d = running_task("1208-000001-aaaa")
        msg = core.cancel_task("1208-000001-aaaa")
        self.assertTrue(msg.startswith("Tâche 1208-000001-aaaa arrêtée : 4 processus arrêtés sur pc"), msg)
        self.assertIn("vérifié", msg)
        self.assertEqual(self.calls, [("pc", ["MAESTRO_TASK=1208-000001-aaaa", SID])])
        meta = json.loads((d / "meta.json").read_text())
        self.assertTrue(meta["cancelled"])
        self.assertEqual(meta["remote_stop"]["found"], 4)
        self.assertFalse((d / "leftover").exists())
        self.assertEqual(core.state_of(d), "cancelled")

    def test_rien_a_arreter(self):
        self.stub({"found": 0, "left": 0, "names": [], "left_names": []})
        running_task("1208-000002-aaaa")
        msg = core.cancel_task("1208-000002-aaaa")
        self.assertIn("arrêtée", msg)
        self.assertIn("vérifié sur pc", msg)

    def test_injoignable_dit_non_verifie(self):
        self.stub({"error": "ssh: connect to host pc port 22: Connection timed out"})
        d = running_task("1208-000003-aaaa")
        msg = core.cancel_task("1208-000003-aaaa")
        self.assertTrue(msg.startswith("ATTENTION"), msg)
        self.assertIn("NON vérifié", msg)
        self.assertNotIn("arrêtée", msg)
        self.assertTrue((d / "leftover").exists())  # the resume will have the worker stop the leftovers
        self.assertEqual(core.state_of(d), "cancelled")
        self.assertIn("error", json.loads((d / "meta.json").read_text())["remote_stop"])

    def test_restants(self):
        self.stub({"found": 2, "left": 1, "names": ["claude.exe"], "left_names": ["claude.exe"]})
        d = running_task("1208-000004-aaaa")
        msg = core.cancel_task("1208-000004-aaaa")
        self.assertIn("ENCORE", msg)
        self.assertIn("claude.exe", msg)
        self.assertTrue((d / "leftover").exists())

    def test_local_sans_connexion(self):
        self.stub({"error": "ne doit pas être appelé"})
        running_task("1208-000005-aaaa", machine="homelab", unit="maestro-task-x.service")
        saved = core.stop_worker
        core.stop_worker = lambda meta: True
        try:
            msg = core.cancel_task("1208-000005-aaaa")
        finally:
            core.stop_worker = saved
        self.assertEqual(msg, "Tâche 1208-000005-aaaa arrêtée.")
        self.assertEqual(self.calls, [])

    def test_deja_finie(self):
        self.stub({"error": "ne doit pas être appelé"})
        d = running_task("1208-000006-aaaa")
        (d / "exit").write_text("0")
        self.assertIn("déjà terminée", core.cancel_task("1208-000006-aaaa"))
        self.assertEqual(self.calls, [])


@unittest.skipUnless(os.environ.get("MAESTRO_TEST_WIN"), "MAESTRO_TEST_WIN=<alias ssh d'un PC Windows>")
class PcWindows(unittest.TestCase):
    """End to end on a real PC: launch() with a fake claude (PowerShell -> ping 300 s), cancel_task,
    then independent check that no process of the task remains."""

    def test_annulation_tue_l_arbre(self):
        host = os.environ["MAESTRO_TEST_WIN"]
        user = subprocess.run(["ssh", "-o", "BatchMode=yes", host, "echo %USERPROFILE%"], capture_output=True,
                              text=True, timeout=30).stdout.strip()
        save_cfg({"win": {"host": host, "shell": "cmd",
                          "claude": "powershell -NoProfile -Command ping -n 300 127.0.0.1; #"}},
                 {"w": {"machine": "win", "path": user}})
        meta = core.launch("w", "test d'arrêt")
        tid, d = meta["task_id"], core.TASKS / meta["task_id"]
        try:
            for _ in range(30):
                time.sleep(1)
                if (d / "out.json").exists() and "127.0.0.1" in (d / "out.json").read_text(errors="replace"):
                    break
            self.assertEqual(core.state_of(d), "running")
            msg = core.cancel_task(tid)
            self.assertTrue(msg.startswith(f"Tâche {tid} arrêtée : "), msg)
            names = [n.lower() for n in json.loads((d / "meta.json").read_text())["remote_stop"]["names"]]
            for n in ("cmd.exe", "powershell.exe", "ping.exe"):
                self.assertIn(n, names)
        finally:
            # Independent check (and cleanup if the test failed): same script, new connection
            res = core.remote_stop({"host": host, "shell": "cmd"}, core.stop_marks(tid, meta["session_id"]))
            self.assertEqual((res.get("found"), res.get("left")), (0, 0), res)


if __name__ == "__main__":
    unittest.main()
