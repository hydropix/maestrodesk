"""Lost launcher (docs/tasks.md#lost-launcher): a task whose launcher died without `exit` nor final `result` fails
after LOST_GRACE s, with its cause; the launcher is recognized by its identity, not only its number. Relaunches of
unread injected messages in their own unit (events.slip_detached). No network: fake `systemd-run` and `ssh`.
Run: python3 -m unittest tests.test_lanceur_mort"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib
import json
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="lanceur-test-")
os.environ["DISPATCH_HOME"] = TMP.name + "/dispatch"
os.environ["MAESTRO_OPEN_LOOPS"] = TMP.name + "/open-loops.json"
os.environ["MAESTRO_EVENTS_BUREAU"] = ""
os.environ["MAESTRO_TRANSCRIPTS"] = TMP.name + "/transcripts"
os.environ["MAESTRO_INSTANCE"] = TMP.name + "/instance"
(Path(TMP.name) / "dispatch" / "tasks").mkdir(parents=True)
sys.path.insert(0, str(ROOT / "dispatch"))
for m in ("core", "open_loops", "events", "quota_guard"):
    sys.modules.pop(m, None)
events = importlib.import_module("events")
core = events.core
follow_parts(core)
BIN = Path(TMP.name) / "bin"
DEAD = 2 ** 22 + 12345  # above pid_max: no such process
INIT = {"type": "system", "subtype": "init", "session_id": "s"}
TURN = {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "Je continue."}]}}
RESULT = {"type": "result", "is_error": False, "duration_api_ms": 1, "num_turns": 1, "result": "Premier tour."}
OLD = 3 * 86400
_n = 0


def setUpModule():
    BIN.mkdir()
    core.CONFIG.write_text(json.dumps({
        "machines": {"pc": {"host": "pc-alias", "shell": "posix", "claude": "claude"},
                     "srv": {"host": "local", "shell": "posix", "transport": "local"}},
        "projects": {"p": {"machine": "pc", "path": "/p"}, "l": {"machine": "srv", "path": TMP.name}}}), encoding="utf-8")


def tool(name, script):
    (BIN / name).write_text("#!/bin/sh\n" + script)
    (BIN / name).chmod(0o755)


def fill(d, lines=(INIT, TURN), inbox=True, age=OLD, **meta):
    (d / "prompt.txt").write_text("consigne", encoding="utf-8")
    (d / "out.json").write_text("".join(json.dumps(x, separators=(",", ":")) + "\n" for x in lines), encoding="utf-8")
    os.utime(d / "out.json", (time.time() - age,) * 2)
    if inbox:
        (d / "inbox.jsonl").write_text(core._inbox_line("consigne"), encoding="utf-8")
    core.write_meta(d, {"task_id": d.name, "project": "p", "machine": "pc", "session_id": f"session-{_n}", "parent": None,
                        "pid": DEAD, "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - age)),
                        "prompt_preview": "consigne", "seen": False, **meta})


def new_task(**kw):
    global _n
    _n += 1
    d = core.TASKS / f"1222-{_n:06d}-c{_n:03d}"
    d.mkdir()
    fill(d, **kw)
    return d


def grace_over(d):
    t = time.time() - 3600
    if (d / "launcher_gone").exists():
        os.utime(d / "launcher_gone", (t, t))


def wait_for(cond, timeout=10):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        time.sleep(0.05)
    return cond()


class Base(unittest.TestCase):
    def sleeper(self):
        """Process in its own group, like a launcher (never the group of the tests)."""
        p = subprocess.Popen(["sleep", "300"], start_new_session=True)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    def lost(self, d):
        self.assertEqual(core.state_of(d), "running", "délai de grâce")
        grace_over(d)
        self.assertEqual(core.state_of(d), "failed")


class Settle(Base):
    def test_lanceur_mort_echec_apres_le_delai(self):
        d = new_task()
        self.assertEqual(core.state_of(d), "running")
        self.assertFalse((d / "exit").exists())
        self.assertEqual(core.state_of(d), "running", "toujours dans le délai")
        grace_over(d)
        self.assertEqual(core.state_of(d), "failed")
        self.assertTrue((d / "leftover").exists(), "worker peut-être encore actif sur le PC")
        self.assertTrue((d / "inbox.closed").exists())
        self.assertNotEqual((d / "exit").read_text(), "0")
        self.assertIn("lanceur", core.tasks(only_active=False))
        res = core.task_result(d.name)
        self.assertIn("le lanceur de la tâche est mort sur l'hôte", res)
        self.assertIn(f"follow_up({d.name})", res)

    def test_cause_affichee_des_la_premiere_lecture(self):
        d = new_task()
        core.state_of(d)
        grace_over(d)
        (row,) = [x for x in core.tasks().splitlines() if d.name in x]  # this very reading closes the task
        self.assertIn("lanceur", row)

    def test_nouveau_tour_apres_un_result_intermediaire(self):
        d = new_task(lines=(INIT, RESULT, INIT, TURN))
        self.lost(d)
        res = core.task_result(d.name)
        self.assertIn("lanceur", res)
        self.assertIn("Premier tour.", res)

    def test_result_final_toujours_clos_normalement(self):
        d = new_task(lines=(INIT, TURN, RESULT), result_seen=time.time() - OLD)
        self.assertEqual(core.state_of(d), "done")

    def test_result_final_recent_attend(self):
        """The worker has GRACE + 5 s after its `result` to finish by itself before the task is closed."""
        d = new_task(lines=(INIT, TURN, RESULT), age=0)
        self.assertEqual(core.state_of(d), "running")
        self.assertFalse((d / "exit").exists())
        t = time.time() - core.GRACE - 6
        os.utime(d / "out.json", (t, t))
        core.write_meta(d, {**core.read_meta(d), "result_seen": t})
        self.assertEqual(core.state_of(d), "done")

    def test_sortie_recente_attend(self):
        d = new_task(age=5)  # ssh orphaned by its launcher, still writing
        core.state_of(d)
        grace_over(d)
        self.assertEqual(core.state_of(d), "running")

    def test_lanceur_vivant_et_muet_reste_en_cours(self):
        p = self.sleeper()
        for meta in (core.launcher_id(p.pid), {"pid": p.pid}):  # with, and without (older task) its identity
            d = new_task(**meta)
            core.state_of(d)
            grace_over(d)
            self.assertEqual(core.state_of(d), "running")
            self.assertFalse((d / "launcher_gone").exists())
        self.assertIsNone(p.poll())

    def test_sans_pid_reste_en_cours(self):
        d = new_task(pid=None)
        core.state_of(d)
        grace_over(d)
        self.assertEqual(core.state_of(d), "running", "rien ne prouve la mort")

    def test_zombie_est_mort(self):
        p = self.sleeper()
        d = new_task(**core.launcher_id(p.pid))
        p.kill()
        self.assertTrue(wait_for(lambda: " Z " in Path(f"/proc/{p.pid}/stat").read_text()))
        self.lost(d)

    def test_numero_reutilise(self):
        p = self.sleeper()
        d = new_task(**{**core.launcher_id(p.pid), "pid_start": "autre-demarrage:42"})
        self.lost(d)
        time.sleep(0.2)
        self.assertIsNone(p.poll(), "le processus étranger n'est pas arrêté")
        core.stop_worker(core.read_meta(d))
        time.sleep(0.2)
        self.assertIsNone(p.poll())

    def test_annulee_pendant_le_delai(self):
        d = new_task()
        core.state_of(d)
        orig, core.stop_remote = core.stop_remote, lambda d, meta: (True, "")
        try:
            core.cancel_task(d.name)
        finally:
            core.stop_remote = orig
        grace_over(d)
        self.assertEqual(core.state_of(d), "cancelled")
        self.assertNotIn("launcher_lost", core.read_meta(d))

    def test_tache_locale(self):
        d = new_task(machine="srv", project="l", unit="maestro-task-x.service")
        self.lost(d)
        self.assertFalse((d / "leftover").exists(), "l'unité a tout arrêté")
        self.assertNotIn("follow_up", core.task_result(d.name))

    def test_unite_sans_pid(self):
        old = os.environ["PATH"]
        os.environ["PATH"] = f"{BIN}:{old}"
        try:
            d = new_task(machine="srv", project="l", unit="maestro-task-x.service", pid=None)
            tool("systemctl", "exit 1\n")  # no user manager: unknown
            core.state_of(d)
            self.assertFalse((d / "launcher_gone").exists())
            tool("systemctl", "echo active\n")
            core.state_of(d)
            self.assertFalse((d / "launcher_gone").exists())
            tool("systemctl", "echo inactive\n")
            self.lost(d)
        finally:
            os.environ["PATH"] = old
            (BIN / "systemctl").unlink()

    def test_vrai_lanceur_tue(self):
        d = new_task(age=0)
        p = subprocess.Popen(["sh", "-c", core.WRAPPER, "sh", "sleep", "300"], cwd=d, start_new_session=True,
                             env={**os.environ, **core.wrapper_env(d), "GRACE": "1", "BG_WAIT": "60"}, **core.NO_STDIO)
        self.addCleanup(p.wait)
        core.write_meta(d, {**core.read_meta(d), **core.launcher_id(p.pid)})
        self.assertEqual(core.state_of(d), "running")
        self.assertFalse((d / "launcher_gone").exists())

        def group():
            r = subprocess.run(["ps", "-eo", "pgid=,stat=,args="], capture_output=True, text=True).stdout.splitlines()
            return [x for x in r if x.split()[0] == str(p.pid) and "Z" not in x.split()[1]]
        self.assertTrue(wait_for(lambda: any("sleep 300" in x and "sh -c" not in x for x in group())), "worker démarré")
        p.kill()  # the launcher alone: its feed and its worker survive it, in its group
        wait_for(lambda: " Z " in Path(f"/proc/{p.pid}/stat").read_text())
        self.assertTrue(any("sleep 300" in x for x in group()), "le worker survit à son lanceur")
        core.state_of(d)
        os.utime(d / "out.json", (time.time() - OLD,) * 2)
        grace_over(d)
        self.assertEqual(core.state_of(d), "failed")
        self.assertTrue(wait_for(lambda: not group()), "le reste du groupe est arrêté")


class Reprises(Base):
    def test_reunion_en_conclusion_rouverte(self):
        mid = "r0101-000000-abcd"
        md = core.MEETINGS / mid
        td = md / "t01"
        td.mkdir(parents=True)
        fill(td, inbox=False)
        core.write_meeting(md, {"id": mid, "project": "p", "state": "concluding", "turns": [{"n": 1, "kind": "conclude"}]})
        core.meeting_settle(mid)
        grace_over(td)
        m = core.meeting_settle(mid)
        self.assertEqual(m["state"], "open")
        self.assertIn("conclude_error", m)

    def test_events_voient_la_fin(self):
        for kw in ({}, {"inbox": False}, {"inbox": False, "lines": (INIT, RESULT, INIT, TURN)}):
            d = new_task(**kw)
            self.assertEqual(events.World({}).task_state(d.name), "running")
            grace_over(d)
            self.assertNotIn(d.name, events.World({}).running(), kw)
            self.assertEqual(events.World({}).task_state(d.name), "failed", kw)
            self.assertTrue((d / "exit").exists(), "wait-any.sh réveille le Producer")

    def test_message_non_lu_relance_avec_la_consigne_de_reprise(self):
        d = new_task()
        core.slip(d.name, "pas lu")
        self.lost(d)
        calls = []
        orig, core.launch = core.launch, lambda *a, **kw: calls.append(kw) or {"task_id": "1222-999999-aaaa", "machine": "pc"}
        try:
            core.slip_flush(d.name)
        finally:
            core.launch = orig
        self.assertEqual(calls[0]["resume_session"], core.read_meta(d)["session_id"])
        self.assertTrue(calls[0]["recovery"], "arrêter d'abord les processus restants")


class Isolation(Base):
    """Relaunch in its own unit: `systemd-run` replaced by a script that notes its arguments, then runs the command."""

    def setUp(self):
        self.log = Path(TMP.name) / "scope.log"
        self.log.unlink(missing_ok=True)
        self.path = os.environ["PATH"]
        os.environ["PATH"] = f"{BIN}:{self.path}"
        tool("systemd-run", f'echo "$*" >> {self.log}\nwhile [ "${{1#--}}" != "$1" ]; do shift; done\nexec "$@"\n')

    def tearDown(self):
        os.environ["PATH"] = self.path
        (BIN / "systemd-run").unlink()

    def late(self, **kw):
        d = new_task(**kw)
        core.slip(d.name, "pas lu")
        self.lost(d)
        return d

    def flush(self, d, state=None):
        """slip_pass limited to d."""
        orig, core.late_slips = core.late_slips, lambda x: orig(x) if x.name == d.name else []
        try:
            return events.slip_pass({} if state is None else state, time.time())
        finally:
            core.late_slips = orig

    def test_relance_dans_sa_propre_unite_sans_attendre_la_tache(self):
        d = self.late()
        port = socket.create_server(("127.0.0.1", 0))  # stands for the PC's SSH port
        self.addCleanup(port.close)
        tool("ssh", f'case "$*" in -G*) printf "hostname 127.0.0.1\\nport {port.getsockname()[1]}\\n" ;; '
                    '*MAESTRO_TASK=*) exec sleep 8 ;; *) echo DIR_OK; '
                    'echo "MSTOP found=0 left=0 names= leftnames=" ;; esac\n')  # old worker checked before the relaunch
        self.addCleanup((BIN / "ssh").unlink)
        self.addCleanup(setattr, events, "START_TIMEOUT", events.START_TIMEOUT)
        events.START_TIMEOUT = 7  # a pipe held by the launcher ends here, not after 180 s
        t0 = time.time()
        self.assertEqual(self.flush(d), [d.name])
        self.assertLess(time.time() - t0, 7, "la sortie du lancement n'est pas tenue ouverte par le lanceur")
        cmd = self.log.read_text()
        self.assertIn("--user --scope", cmd)
        self.assertIn(f"--slip-flush {d.name}", cmd)
        (s,) = core.slips_of(d)
        self.assertEqual(s["state"], "sent")
        new = core.read_meta(core.task_dir(s["sent_to"]))
        self.assertEqual(new["slip_followup"], d.name)
        self.assertTrue(new["pid_start"])
        self.assertNotEqual(os.getpgid(new["pid"]), os.getpgid(0))
        core.stop_worker(new)

    def test_refus_reessaye_plus_tard_sans_repli(self):
        d = self.late(project="inconnu")
        seen = []
        orig, core.slip_flush = core.slip_flush, lambda t: seen.append(t)
        state = {}
        try:
            self.assertEqual(self.flush(d, state), [])
        finally:
            core.slip_flush = orig
        self.assertEqual(seen, [], "pas de seconde tentative dans maestro-events")
        self.assertIn(d.name, state["slip_retry"])
        self.assertEqual(core.slips_of(d)[0]["state"], "late")

    def test_repli_si_systemd_run_ne_demarre_pas(self):
        d = self.late()
        orig, core.slip_flush = core.slip_flush, lambda t: "relancée " + t
        try:
            tool("systemd-run", "echo 'Failed to connect to bus' >&2; exit 1\n")
            self.assertEqual(self.flush(d), [d.name])
        finally:
            core.slip_flush = orig


if __name__ == "__main__":
    unittest.main()
