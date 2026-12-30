"""One launch at a time (docs/tasks.md#simultaneous-launches-and-cancellations): a queued task cancelled while it starts
never starts; one worker at a time on a session, whatever the process that resumes it; a second follow-up queued on a
session waits for the first one to end, without holding its account. No network: fake `ssh` that records its launches.
Run: python3 -m unittest tests.test_lancement_unique (Linux: fcntl)."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib
import json
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="lancement-test-")
HOME = Path(TMP.name) / "dispatch"
TASKS = HOME / "tasks"
os.environ["DISPATCH_HOME"] = str(HOME)
os.environ["MAESTRO_OPEN_LOOPS"] = TMP.name + "/open-loops.json"
os.environ["MAESTRO_EVENTS_BUREAU"] = ""
os.environ["MAESTRO_TRANSCRIPTS"] = TMP.name + "/transcripts"
os.environ["MAESTRO_INSTANCE"] = TMP.name + "/instance"
TASKS.mkdir(parents=True)
sys.path.insert(0, str(ROOT / "dispatch"))
for m in ("core", "open_loops", "events", "quota_guard"):
    sys.modules.pop(m, None)
core = importlib.import_module("core")
follow_parts(core)
BIN, SSH_LOG = Path(TMP.name) / "bin", Path(TMP.name) / "ssh.log"
OLD_PATH = os.environ["PATH"]
RESULT = {"type": "result", "is_error": False, "duration_api_ms": 1, "num_turns": 1, "result": "Fini."}
CFG = {"maestro_account": "Personal",
       "machines": {"pc": {"host": "pc-alias", "shell": "posix", "claude": "claude", "account": "Personal"}},
       "projects": {"p": {"machine": "pc", "path": "/p"}, "q": {"machine": "pc", "path": "/q"}}}
# One process that resumes task argv[1]; its folder check ends only once both processes have passed the first checks.
RESUMER = """
import os, sys, time
sys.path.insert(0, sys.argv[2])
import core
def check_dir(*a, **k):
    open(f"{sys.argv[3]}.{os.getpid()}", "w").close()
    t0 = time.time()
    folder, name = os.path.split(sys.argv[3])
    while len([f for f in os.listdir(folder) if f.startswith(name + ".")]) < 2 and time.time() - t0 < 10:
        time.sleep(0.02)
    return "ok", ""
core.check_dir, core.reach_check = check_dir, lambda *a: None
try:
    print("LANCEE", core.resume(sys.argv[1], "suite")["task_id"])
except ValueError as e:
    print("REFUS", e)
"""


def setUpModule():
    BIN.mkdir()
    (BIN / "ssh").write_text(f"#!/bin/sh\necho x >> '{SSH_LOG}'\nexec sleep 60\n")
    (BIN / "ssh").chmod(0o755)
    os.environ["PATH"] = f"{BIN}:{OLD_PATH}"


def tearDownModule():
    os.environ["PATH"] = OLD_PATH


class Base(unittest.TestCase):
    def setUp(self):
        core.save_config(json.loads(json.dumps(CFG)))
        now = time.time()
        (HOME / "quota.json").write_text(json.dumps({"accounts": {"Personal": {
            "five_hour": {"used": 0.05, "resets": now + 4 * 3600}, "seven_day": {"used": 0.3, "resets": now + 3 * 86400},
            "at": now - 60, "via": "x"}}}), encoding="utf-8")
        SSH_LOG.write_text("")
        self.orig = {k: getattr(core, k) for k in ("check_dir", "reach_check", "launch", "resume", "stop_remote")}
        core.check_dir, core.reach_check = lambda *a, **k: ("ok", ""), lambda *a: None
        core.stop_remote = lambda d, meta: (True, "")
        self.done = self.task("1222-000000-base")

    def tearDown(self):
        for k, v in self.orig.items():
            setattr(core, k, v)
        for d in TASKS.iterdir():
            pid = json.loads((d / "meta.json").read_text()).get("pid") if (d / "meta.json").exists() else None
            if pid:
                try:
                    os.killpg(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            shutil.rmtree(d)

    def task(self, tid, session="s1"):
        """Finished task."""
        d = TASKS / tid
        d.mkdir()
        core.write_meta(d, {"task_id": tid, "project": "p", "machine": "pc", "session_id": session, "parent": None,
                            "started": "2026-12-22 10:00:00", "prompt_preview": "x", "seen": True})
        self.end(tid)
        return tid

    def end(self, tid):
        d = TASKS / tid
        (d / "out.json").write_text(json.dumps(RESULT, separators=(",", ":")) + "\n", encoding="utf-8")
        (d / "exit").write_text("0")

    def queue(self, prompt="suite", kind="follow", project="p", at=None):
        extra = {"parent": self.done, "session_id": "s1"} if kind == "follow" else {}
        return core.enqueue(core.load_config(), kind, project, prompt, {"why": "plafond"}, at=at, **extra)

    def meta(self, tid):
        return json.loads((TASKS / tid / "meta.json").read_text(encoding="utf-8"))

    def launches(self, n):
        """Exactly n workers started (a late one would show within the delay)."""
        t0 = time.time()
        while time.time() - t0 < 5 and len(SSH_LOG.read_text().split()) < n:
            time.sleep(0.05)
        time.sleep(0.4)
        self.assertEqual(len(SSH_LOG.read_text().split()), n, "workers lancés")

    def during_check(self, action):
        """`action` runs once, during the slow steps of the next launch."""
        todo = [action]

        def check_dir(*a, **k):
            if todo:
                todo.pop()()
            return "ok", ""
        core.check_dir = check_dir


class Annulation(Base):
    def cancelled(self, tid):
        self.assertEqual(core.state_of(TASKS / tid), "cancelled")
        self.assertEqual((TASKS / tid / "exit").read_text(), "143")

    def test_annulee_pendant_le_depart(self):
        for kind in ("run", "follow"):
            with self.subTest(kind):
                tid = self.queue(kind=kind)
                answers = []
                self.during_check(lambda: answers.append(core.cancel_task(tid)))
                self.assertIn("plus en file", core.start_queued(tid))
                self.assertIn("retirée de la file", answers[0])
                self.launches(0)
                self.cancelled(tid)

    def test_annulee_puis_depart_en_echec(self):
        tid = self.queue(kind="run")

        def check_dir(*a, **k):
            core.cancel_task(tid)
            return "missing", ""
        core.check_dir = check_dir
        core.start_queued(tid)
        self.cancelled(tid)
        self.assertFalse((TASKS / tid / "err.log").exists())

    def test_annulee_juste_apres_le_depart(self):
        """The start wins while cancel_task waits for the lock: the running worker is stopped."""
        tid = self.queue(kind="run")
        state, first = core.state_of, []

        def state_of(d):
            st = state(d)
            if d.name == tid and not first:
                first.append(st)
                core.start_queued(tid)
            return st
        core.state_of = state_of
        try:
            answer = core.cancel_task(tid)
        finally:
            core.state_of = state
        self.assertEqual(first, ["queued"])
        self.assertIn("arrêtée", answer)
        self.cancelled(tid)
        self.assertFalse(self.meta(tid).get("queued"))
        pid = self.meta(tid)["pid"]
        t0 = time.time()
        while core._alive(pid) and time.time() - t0 < 5:
            time.sleep(0.05)
        self.assertFalse(core._alive(pid), "worker arrêté")

    def test_annulee_pendant_le_passage_de_la_file(self):
        tid = self.queue(kind="run")
        route = core.quota_route

        def quota_route(*a, **k):
            r = route(*a, **k)
            core.cancel_task(tid)
            return r
        core.quota_route = quota_route
        try:
            self.assertEqual(core.dequeue(), [])
        finally:
            core.quota_route = route
        self.cancelled(tid)

    def test_deux_departs_de_la_meme_tache(self):
        tid = self.queue(kind="run")
        self.during_check(lambda: core.start_queued(tid))
        self.assertIn("plus en file", core.start_queued(tid))
        self.launches(1)
        self.assertFalse((TASKS / tid / "exit").exists())
        self.assertEqual(core.state_of(TASKS / tid), "running")


class MemeSession(Base):
    def test_deux_processus_reprennent_la_session(self):
        barrier = TMP.name + "/barriere"
        procs = [subprocess.Popen([sys.executable, "-c", RESUMER, self.done, str(ROOT / "dispatch"), barrier],
                                  stdout=subprocess.PIPE, text=True) for _ in range(2)]
        outs = sorted(p.communicate(timeout=30)[0].split()[0] for p in procs)
        self.launches(1)
        self.assertEqual(outs, ["LANCEE", "REFUS"])
        self.assertEqual(len([d for d in TASKS.iterdir() if (d / "meta.json").exists()]), 2, "aucun dossier orphelin")

    def test_follow_up_devance_est_glisse(self):
        """Resumed by the desk while the Producer's follow_up starts: its message goes into the running session."""
        other = []
        self.during_check(lambda: other.append(core.resume(self.done, "du bureau")["task_id"]))
        answer = core.follow_up(self.done, "du Producer")
        self.launches(1)
        self.assertIn(other[0], answer)
        self.assertIn("du Producer", (TASKS / other[0] / "inbox.jsonl").read_text(encoding="utf-8"))

    def test_verrou_entre_fils(self):
        order = []

        def worker():
            with core._LaunchLock():
                order.append("autre")
        t = threading.Thread(target=worker)
        with core._LaunchLock():
            t.start()
            time.sleep(0.2)
            order.append("premier")
        t.join(5)
        self.assertEqual(order, ["premier", "autre"])


class DeuxSuitesEnFile(Base):
    def test_la_seconde_attend_puis_part(self):
        now = time.time()
        a, b = self.queue("un", at=now - 20), self.queue("deux", at=now - 10)
        self.assertEqual(core.dequeue(), [a])
        self.assertEqual(core.dequeue(), [])
        self.launches(1)
        self.assertEqual(core.state_of(TASKS / b), "queued")
        q = self.meta(b)["queued"]
        self.assertEqual((q["wait"], q["blocker"]), ("session", a))
        self.assertIn(f"[en attente de la fin de la tâche {a}, même session]", core.tasks())
        self.assertIn("même session", core.task_result(b))
        self.end(a)
        self.assertEqual(core.dequeue(), [b])
        self.launches(2)
        self.assertEqual(core.state_of(TASKS / b), "running")
        self.assertIn("deux", (TASKS / b / "prompt.txt").read_text(encoding="utf-8"))

    def test_premiere_suite_coupee(self):
        """The first follow-up lost its connection (its worker may live on): the second resumes from it."""
        now = time.time()
        a, b = self.queue("un", at=now - 20), self.queue("deux", at=now - 10)
        core.dequeue()
        self.launches(1)
        (TASKS / a / "out.json").write_text('{"type":"system","subtype":"init"}\n', encoding="utf-8")
        (TASKS / a / "leftover").touch()
        (TASKS / a / "exit").write_text("255")
        self.assertEqual(core.dequeue(), [b])
        self.assertEqual(self.meta(b)["parent"], a)
        rule = core.recovery_rule({"task_id": a}, "").strip()
        self.assertIn(rule, (TASKS / b / "prompt.txt").read_text(encoding="utf-8"))

    def test_reprise_sans_ligne_de_commande(self):
        """Processes are identified by name and PID: a list of command lines once copied a token into a journal."""
        for lang, by, never in (("fr", "par leur nom et leur PID", "n'affiche jamais les lignes de commande complètes"),
                                ("en", "by their name and PID", "never print full command lines")):
            text = (ROOT / "prompts/worker" / f"{lang}.md").read_text(encoding="utf-8")
            rule = text.split("<!-- slot: recovery_rule -->")[1].split("<!-- slot:")[0]
            self.assertIn(by, rule)
            self.assertIn(never, rule)

    def test_tache_illisible_ignoree(self):
        self.queue()
        state = core.state_of

        def state_of(d):
            if d.name == "1222-000001-casse":
                raise ValueError("illisible")
            return state(d)
        self.task("1222-000001-casse")
        (TASKS / "1222-000001-casse" / "exit").unlink()
        core.state_of = state_of
        try:
            self.assertIsNone(core.session_task("s1"))
        finally:
            core.state_of = state

    def test_ne_retient_pas_le_compte(self):
        now = time.time()
        a, b = self.queue("un", at=now - 20), self.queue("deux", at=now - 10)
        core.dequeue()
        c = self.queue("autre", kind="run", project="q", at=now)
        self.assertEqual(core.dequeue(), [c])
        self.assertEqual(core.quota_route(core.load_config(), "q")["action"], "launch")
        self.assertEqual([q["id"] for q in core.queued_tasks()], [b])
        self.assertEqual(core.state_of(TASKS / a), "running")

    def test_reprise_ailleurs_pendant_le_depart(self):
        """The session is resumed between the check of the queue and the start: still queued, retried at once."""
        tid = self.queue("suite")
        other = []
        self.during_check(lambda: other.append(core.resume(self.done, "du bureau")["task_id"]))
        core.dequeue()
        self.launches(1)
        self.assertEqual(core.state_of(TASKS / tid), "queued")
        self.assertNotIn("starting", self.meta(tid)["queued"])
        self.end(other[0])
        self.assertEqual(core.dequeue(), [tid])
        self.launches(2)


if __name__ == "__main__":
    unittest.main()
