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
from tests.core_names import follow_parts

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
follow_parts(core)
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


class Base(unittest.TestCase):
    n = 0

    def setUp(self):
        shutil.rmtree(HOME / "tasks")
        (HOME / "tasks").mkdir()
        config()
        self.tcp = []
        core.tcp_reachable = lambda host, timeout=None: self.tcp.append(host) or self.port_open
        self.port_open = False

    def task(self, machine="pc", age=3600, out_age=3000, inbox=False, pid=None):
        Base.n += 1
        tid = f"1216-{230000 + Base.n:06d}-{Base.n:04x}"
        d = HOME / "tasks" / tid
        d.mkdir(parents=True)
        meta = {"task_id": tid, "project": "alpha", "machine": machine, "session_id": f"s{Base.n}",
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


class Unreachable(Base):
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


class ConnectionLost(Base):
    """ssh ended by itself (7 to 8 min of silence): the launcher wrote `exit` 255 and `ssh_lost`, the task is already
    failed. maestro-events only watches for the return of the PC."""

    def lost(self, now, ago=60, **meta):
        """Task cut `ago` s before `now`, by the real launcher."""
        tid, d = self.task(age=600)
        (d / "out.json").unlink()
        turn = json.dumps(text_ev("Je lance le bake."))
        (d / "prompt.txt").write_text("x")
        subprocess.run(["sh", "-c", core.WRAPPER, "sh", "sh", "-c", f"echo '{turn}'; exit 255"], cwd=d, timeout=20,
                       env={**os.environ, **core.wrapper_env(d)}, stdin=subprocess.DEVNULL)
        for n in ("exit", "ssh_lost"):
            if (d / n).exists():
                os.utime(d / n, (now - ago,) * 2)
        if meta:
            core.write_meta(d, {**core.read_meta(d), **meta})
        (d / "notified").touch()  # wait-any.sh already reported the failure
        self.assertEqual(core.state_of(d), "cancelled" if meta.get("cancelled") else "failed")
        return tid, d

    def woken(self, d):
        return not (d / "notified").exists()

    def test_retour_apres_releve_hors_ligne(self):
        now, state = time.time(), {}
        tid, d = self.lost(now)
        core.task_result(tid)  # already read by the Producer
        metrics(now, pc={"at": now - 3 * MIN, "offline": True})
        self.assertEqual(self.run_pass(state, now), [], "déjà en échec")
        self.assertFalse(self.woken(d))
        back = now + 5 * MIN
        metrics(back, pc={"at": back})
        self.run_pass(state, back)
        self.assertTrue(self.woken(d))
        self.assertEqual((d / "exit").read_text().strip(), "255")
        self.assertIn(tid, core.tasks(only_active=True), "réaffichée comme nouvelle")
        res = core.task_result(tid)
        self.assertIn("injoignable, connexion SSH coupée", res)
        self.assertIn("PC revenu", res)
        self.assertIn(f"follow_up({tid})", res)
        (d / "notified").touch()
        metrics(back + MIN, pc={"at": back + MIN})
        self.run_pass(state, back + MIN)
        self.run_pass({}, back + MIN)  # state of maestro-events lost
        self.assertFalse(self.woken(d), "un seul réveil")

    def test_coupure_jamais_vue_par_le_releve(self):
        now, state = time.time(), {}
        _, d = self.lost(now)
        metrics(now, pc={"at": now - 90})  # last reading older than the cut: says nothing of the return
        self.run_pass(state, now)
        self.assertFalse(self.woken(d))
        metrics(now + 30, pc={"at": now + 20})
        self.run_pass(state, now + 30)
        self.assertTrue(self.woken(d))

    def test_session_deja_reprise_pas_de_reveil(self):
        now = time.time()
        for queued in (False, True):
            with self.subTest(queued=queued):
                _, d = self.lost(now)
                _, d2 = self.task(age=10)
                m = {**core.read_meta(d2), "session_id": core.read_meta(d)["session_id"]}
                if queued:
                    m["queued"] = {"at": now, "kind": "follow"}
                    (d2 / "queue.json").write_text("{}")
                core.write_meta(d2, m)
                metrics(now, pc={"at": now})
                self.run_pass({}, now)
                self.assertFalse(self.woken(d))
                (d2 / "exit").write_text("0")
                self.run_pass({}, now)
                self.assertFalse(self.woken(d), "jamais ensuite")

    def test_tache_annulee_ou_trop_ancienne(self):
        now = time.time()
        metrics(now, pc={"at": now})
        _, d = self.lost(now, cancelled=True)
        _, d2 = self.lost(now, ago=8 * 86400)
        _, d3 = self.lost(now, survival_cut={"requeued": "x"})
        self.run_pass({}, now)
        self.assertFalse(self.woken(d) or self.woken(d2) or self.woken(d3))


if __name__ == "__main__":
    unittest.main()
