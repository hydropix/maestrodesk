"""Unreachable machine (docs/tasks.md#unreachable-machine): maestro-events fails a running task whose PC has not
answered for the limit (metrics.json offline + SSH port closed), never on a short cut, a fresh output or an open
port; the PC coming back is marked and wakes wait-any.sh again. No network: core.tcp_reachable is replaced.
Run: python3 -m unittest tests.test_pc_injoignable"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib
import json
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="injoignable-test-")
os.environ["DISPATCH_HOME"] = TMP.name + "/dispatch"
os.environ["MAESTRO_OPEN_LOOPS"] = TMP.name + "/open-loops.json"
os.environ["MAESTRO_EVENTS_BUREAU"] = ""
os.environ["MAESTRO_TRANSCRIPTS"] = TMP.name + "/transcripts"
os.environ["MAESTRO_INSTANCE"] = TMP.name + "/instance"
os.environ.pop("MAESTRO_UNREACHABLE_FAIL_MINUTES", None)
(Path(TMP.name) / "dispatch" / "tasks").mkdir(parents=True)
sys.path.insert(0, str(ROOT / "dispatch"))
for m in ("core", "open_loops", "events"):
    sys.modules.pop(m, None)
core = importlib.import_module("core")
events = importlib.import_module("events")
HOME = Path(os.environ["DISPATCH_HOME"])
MIN = 60


def text_ev(text):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def config(**machine):
    (HOME / "config.json").write_text(json.dumps({
        "machines": {"pc": {"host": "pc-alias", "shell": "cmd", **machine},
                     "srv": {"host": "local", "shell": "posix", "transport": "local"}},
        "projects": {"alpha": {"machine": "pc", "path": "C:\\alpha"}}}), encoding="utf-8")


def metrics(now, **machines):
    p = HOME / "metrics.json"
    p.write_text(json.dumps({"machines": machines}), encoding="utf-8")
    os.utime(p, (now, now))  # file freshness (STALE) is read on its mtime


class Unreachable(unittest.TestCase):
    n = 0

    def setUp(self):
        shutil.rmtree(HOME / "tasks")
        (HOME / "tasks").mkdir()
        config()
        self.tcp = []
        core.tcp_reachable = lambda host, timeout=None: self.tcp.append(host) or self.port_open
        self.port_open = False

    def task(self, machine="pc", age=3600, out_age=3000, inbox=False, pid=None):
        Unreachable.n += 1
        tid = f"1216-{230000 + Unreachable.n:06d}-{Unreachable.n:04x}"
        d = HOME / "tasks" / tid
        d.mkdir(parents=True)
        meta = {"task_id": tid, "project": "alpha", "machine": machine, "session_id": f"s{Unreachable.n}",
                "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - age)),
                "prompt_preview": "bake", "title": "bake"}
        if pid:
            meta["pid"] = pid
        (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        (d / "out.json").write_text(json.dumps(text_ev("Je lance le bake.")) + "\n", encoding="utf-8")
        os.utime(d / "out.json", (time.time() - out_age,) * 2)
        if inbox:
            (d / "inbox.jsonl").write_text(core._inbox_line("consigne"), encoding="utf-8")
        (d / "notified").unlink(missing_ok=True)
        return tid, d

    def run_pass(self, state, now):
        return events.unreachable_pass(state, now, events.World(state, now))

    def test_seuil_atteint_echec(self):
        now = time.time()
        tid, d = self.task(inbox=True)
        metrics(now, pc={"at": now - 11 * MIN, "offline": True})
        state = {}
        self.assertEqual(self.run_pass(state, now), [tid])
        self.assertEqual(self.tcp, ["pc-alias"], "port SSH confirmé avant d'agir")
        self.assertEqual(core.state_of(d), "failed")
        self.assertTrue((d / "inbox.closed").exists())
        u = core.read_meta(d)["unreachable"]
        self.assertEqual((u["machine"], u["minutes"]), ("pc", 11))
        self.assertIn("injoignable", core.tasks(only_active=False))
        res = core.task_result(tid)
        self.assertIn("PC pc injoignable depuis", res)
        self.assertEqual(self.run_pass(state, now + MIN), [], "une seule fois")

    def test_coupure_breve_rien(self):
        now = time.time()
        tid, d = self.task()
        metrics(now, pc={"at": now - 4 * MIN, "offline": True})
        self.assertEqual(self.run_pass({}, now), [])
        self.assertEqual(self.tcp, [], "pas de réseau sous le seuil")
        self.assertEqual(core.state_of(d), "running")
        metrics(now + MIN, pc={"at": now + MIN})  # back online: the clock starts over at the next cut
        self.assertEqual(self.run_pass({}, now + MIN), [])
        self.assertFalse((d / "exit").exists())

    def test_sortie_recente_rien(self):
        now = time.time()
        tid, d = self.task(out_age=2 * MIN)  # out.json still written: the session talks through SSH
        metrics(now, pc={"at": now - 30 * MIN, "offline": True})
        self.assertEqual(self.run_pass({}, now), [])
        self.assertEqual(core.state_of(d), "running")

    def test_port_ouvert_rien(self):
        now = time.time()
        tid, d = self.task()
        metrics(now, pc={"at": now - 30 * MIN, "offline": True})
        self.port_open = True  # probe timed out (busy PC) but sshd answers
        self.assertEqual(self.run_pass({}, now), [])
        self.assertEqual(core.state_of(d), "running")

    def test_releve_perime_ou_local_rien(self):
        now = time.time()
        tid, d = self.task()
        metrics(now - 10 * MIN, pc={"at": now - 30 * MIN, "offline": True})  # maestro-metrics stopped
        self.assertEqual(self.run_pass({}, now), [])
        tid2, d2 = self.task(machine="srv")
        metrics(now, srv={"at": now - 30 * MIN, "offline": True})
        self.assertEqual(self.run_pass({}, now), [])
        self.assertFalse((d / "exit").exists() or (d2 / "exit").exists())

    def test_reglage_par_machine_et_arret(self):
        now = time.time()
        config(unreachable_minutes=30)
        tid, d = self.task()
        metrics(now, pc={"at": now - 20 * MIN, "offline": True})
        self.assertEqual(self.run_pass({}, now), [], "30 min pour cette machine")
        config(unreachable_minutes=0)
        metrics(now, pc={"at": now - 60 * MIN, "offline": True})
        self.assertEqual(self.run_pass({}, now), [], "0 = désactivé")
        config()
        os.environ["MAESTRO_UNREACHABLE_FAIL_MINUTES"] = "5"
        try:
            metrics(now, pc={"at": now - 6 * MIN, "offline": True})
            self.assertEqual(self.run_pass({}, now), [tid], "réglage global")
        finally:
            os.environ.pop("MAESTRO_UNREACHABLE_FAIL_MINUTES")

    def test_wrapper_arrete_exit_garde(self):
        """The wrapper (hung on `wait`) is stopped before `exit` is written: it can no longer overwrite it."""
        now = time.time()
        wrapper = subprocess.Popen(["sh", "-c", f"sleep 30; echo 0 > '{HOME}/never'"], start_new_session=True)
        try:
            tid, d = self.task(pid=wrapper.pid)
            metrics(now, pc={"at": now - 15 * MIN, "offline": True})
            self.assertEqual(self.run_pass({}, now), [tid])
            with self.assertRaises(ProcessLookupError):  # stopped and reaped by the pass
                os.kill(wrapper.pid, 0)
            self.assertFalse((HOME / "never").exists())
            self.assertEqual((d / "exit").read_text(), "255")
        finally:
            if wrapper.poll() is None:
                wrapper.kill()

    def test_resultat_final_garde(self):
        """PC lost right after the final `result`: the hung wrapper is stopped, then the result closes the task."""
        now = time.time()
        wrapper = subprocess.Popen(["sleep", "30"], start_new_session=True)
        try:
            tid, d = self.task(inbox=True, pid=wrapper.pid, out_age=15 * MIN)
            with (d / "out.json").open("a", encoding="utf-8") as f:
                f.write(json.dumps({"type": "result", "subtype": "success", "is_error": False, "duration_api_ms": 1,
                                    "num_turns": 3, "result": "Bake terminé."}) + "\n")
            os.utime(d / "out.json", (now - 15 * MIN,) * 2)
            self.assertEqual(core.state_of(d), "running", "wrapper vivant : settle attend")
            metrics(now, pc={"at": now - 15 * MIN, "offline": True})
            self.assertEqual(self.run_pass({}, now), [])
            self.assertEqual(core.state_of(d), "done")
            self.assertEqual((d / "exit").read_text(), "0")
            self.assertNotIn("unreachable", core.read_meta(d))
        finally:
            if wrapper.poll() is None:
                wrapper.kill()

    def test_retour_du_pc(self):
        now = time.time()
        tid, d = self.task()
        metrics(now, pc={"at": now - 12 * MIN, "offline": True})
        state = {}
        self.assertEqual(self.run_pass(state, now), [tid])
        (d / "notified").touch()  # wait-any.sh already reported the failure
        metrics(now + 5 * MIN, pc={"at": now - 12 * MIN, "offline": True})
        self.run_pass(state, now + 5 * MIN)
        self.assertNotIn("back", core.read_meta(d)["unreachable"], "toujours éteint")
        back = now + 40 * MIN
        metrics(back, pc={"at": back})
        self.run_pass(state, back)
        u = core.read_meta(d)["unreachable"]
        self.assertEqual(u["back"], round(back))
        self.assertFalse((d / "notified").exists(), "wait-any.sh réveille le Producer de nouveau")
        self.assertEqual((d / "exit").read_text(), "255", "l'échec n'est pas réécrit")
        self.assertNotIn(tid, state["unreachable_watch"])
        self.assertIn(tid, core.tasks(only_active=True), "réaffichée comme nouvelle")
        res = core.task_result(tid)
        self.assertIn("PC revenu", res)
        self.assertIn(f"follow_up({tid})", res)


if __name__ == "__main__":
    unittest.main()
