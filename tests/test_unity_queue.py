"""One task at a time per Unity project (docs/tasks.md#unity-projects, friction 2026-12-18): run_task and follow_up on a
project `"unity": true` whose folder is held by a running (or earlier queued) task are queued behind it, whatever the
registry name; git projects are not concerned; a task waiting for its Unity project does not hold its account's quota
queue; maestro-events (core.dequeue) starts it when the project is free, in order of arrival.
Run: python3 -m unittest tests.test_unity_queue (Linux: fcntl)."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import steady_clock  # noqa: E402,F401  (order of arrival = time.time() of each task)
import importlib
import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="unity-queue-test-")
os.environ["DISPATCH_HOME"] = TMP.name + "/dispatch"
os.environ["MAESTRO_OPEN_LOOPS"] = TMP.name + "/open-loops.json"
os.environ["MAESTRO_EVENTS_BUREAU"] = ""
os.environ["MAESTRO_TRANSCRIPTS"] = TMP.name + "/transcripts"
(Path(TMP.name) / "dispatch" / "tasks").mkdir(parents=True)
sys.path.insert(0, str(ROOT / "dispatch"))
for m in ("core", "open_loops", "events", "quota_guard"):
    sys.modules.pop(m, None)
core = importlib.import_module("core")
follow_parts(core)
HOME = Path(os.environ["DISPATCH_HOME"])
LOOPS = Path(os.environ["MAESTRO_OPEN_LOOPS"])
NOW = time.time()
CFG = {
    "maestro_account": "Personal",
    "machines": {
        "pc": {"host": "pc", "shell": "cmd", "claude": "claude", "account": "Personal"},
        "pc2": {"host": "pc2", "shell": "cmd", "claude": "claude", "account": "Personal"},
    },
    "projects": {
        "game": {"machine": "pc", "path": r"C:\Users\alice\work\Game", "notes": "", "unity": True},
        "game-art": {"machine": "pc", "path": "c:/users/alice/work/game/", "notes": "", "unity": True},  # same folder
        "game-pc2": {"machine": "pc2", "path": r"C:\Users\alice\work\Game", "notes": "", "unity": True},
        "other": {"machine": "pc", "path": r"C:\Users\alice\work\Other", "notes": "", "unity": True},
        "repo": {"machine": "pc", "path": r"C:\Users\alice\GitHub\repo", "notes": ""},  # git: parallel allowed
    },
}


def write_quota(u5: float):
    data = {"Personal": {"five_hour": {"used": u5, "resets": NOW + 4 * 3600},
                         "seven_day": {"used": 0.3, "resets": NOW + 3 * 86400}, "at": time.time() - 60, "via": "x"}}
    (HOME / "quota.json").write_text(json.dumps({"accounts": data}), encoding="utf-8")
    (HOME / "quota-history.jsonl").write_text("", encoding="utf-8")


class UnityQueue(unittest.TestCase):
    def setUp(self):
        core.save_config(json.loads(json.dumps(CFG)))
        write_quota(0.05)
        self.launched = []
        self.orig = core.launch, core.resume, core.reach_check
        core.reach_check = lambda cfg, project: None

        def fake_launch(project, prompt, **kw):
            self.launched.append((project, prompt, kw))
            return {"task_id": kw.get("task_id") or "0000-000000-test", "machine": CFG["projects"][project]["machine"]}

        def fake_resume(task_id, message, **kw):
            self.launched.append((task_id, message, kw))
            return {"task_id": kw.get("new_id") or "0000-000001-test", "machine": "pc"}
        core.launch, core.resume = fake_launch, fake_resume

    def tearDown(self):
        core.launch, core.resume, core.reach_check = self.orig
        LOOPS.unlink(missing_ok=True)
        for d in (HOME / "tasks").iterdir():
            shutil.rmtree(d)

    def task(self, name, project, running=True):
        d = HOME / "tasks" / name
        d.mkdir()
        (d / "meta.json").write_text(json.dumps({"task_id": name, "project": project, "session_id": "s-" + name,
                                                 "machine": CFG["projects"][project]["machine"],
                                                 "started": "2026-12-18 10:00:00", "prompt_preview": "x"}))
        (d / "out.json").write_text("")
        if not running:
            (d / "exit").write_text("0")
        return name

    def end(self, name):
        (HOME / "tasks" / name / "exit").write_text("0")

    def test_seconde_tache_en_file(self):
        first = self.task("1218-100000-a", "game")
        res = core.run_task("game", "# Deux\nfaire")
        qid = res.split()[1]
        self.assertEqual(self.launched, [])
        self.assertIn("EN ATTENTE", res)
        self.assertIn(f"occupé par la tâche {first}", res)
        self.assertNotIn("QUOTA", res)
        self.assertEqual([q["id"] for q in core.queued_tasks()], [qid])
        meta = core.read_meta(core.task_dir(qid))
        self.assertEqual((meta["queued"]["wait"], meta["queued"]["blocker"]), ("unity", first))
        self.assertIn(f"[en attente du projet Unity : tâche {first}]", core.tasks())
        self.assertIn("projet Unity occupé", core.task_result(qid))

    def test_meme_dossier_autre_nom(self):
        self.task("1218-100000-a", "game")
        core.run_task("game-art", "x")  # same machine, same folder (case, slashes, trailing separator)
        self.assertEqual(self.launched, [])
        self.assertEqual(len(core.queued_tasks()), 1)

    def test_libres(self):
        self.task("1218-100000-a", "game")
        self.task("1218-100001-b", "repo")
        for project in ("other", "game-pc2", "repo"):  # other Unity project, same path on another PC, git project
            core.run_task(project, "x")
        self.assertEqual([p for p, _, _ in self.launched], ["other", "game-pc2", "repo"])
        self.assertEqual(core.queued_tasks(), [])
        self.task("1218-100002-c", "game", running=False)  # ended: not a holder
        cfg = core.load_config()
        self.assertIsNotNone(core.unity_blocker(cfg, "game"))  # a still runs
        self.end("1218-100000-a")
        self.assertIsNone(core.unity_blocker(cfg, "game"))
        core.run_task("game", "x")
        self.assertEqual(self.launched[-1][0], "game")

    def test_depart_quand_le_projet_se_libere_dans_l_ordre(self):
        first = self.task("1218-100000-a", "game")
        a = core.run_task("game", "a").split()[1]
        time.sleep(0.01)
        b = core.run_task("game-art", "b").split()[1]
        started = []
        self.assertEqual(core.dequeue(start=started.append), [])
        self.end(first)
        self.assertEqual(core.dequeue(start=started.append), [a])
        self.assertEqual(core.dequeue(start=started.append), [])  # a is starting: b stays behind it
        core.start_queued(a)
        project, prompt, kw = self.launched[-1]
        self.assertEqual((project, kw["task_id"]), ("game", a))
        self.assertEqual(kw["extra"]["from_queue"]["wait"], "unity")
        self.assertIn(b, [q["id"] for q in core.queued_tasks()])

    def test_n_arrete_pas_le_reste_du_compte(self):
        """A task waiting for its Unity project does not hold the account's quota queue (first come, first served)."""
        self.task("1218-100000-a", "game")
        q = core.run_task("game", "a").split()[1]
        core.run_task("repo", "x")  # same account, green: launched at once, not "1 task already queued"
        self.assertEqual(self.launched[-1][0], "repo")
        write_quota(0.86)  # ceiling: a quota task is queued behind nobody
        r = core.run_task("other", "y").split()[1]
        write_quota(0.05)
        started = []
        self.assertEqual(core.dequeue(start=started.append), [r])  # the Unity-waiting one is skipped, not blocking
        self.assertIn(q, [x["id"] for x in core.queued_tasks()])

    def test_projet_libre_mais_quota_tient(self):
        first = self.task("1218-100000-a", "game")
        q = core.run_task("game", "a").split()[1]
        write_quota(0.86)
        self.end(first)
        self.assertEqual(core.dequeue(start=lambda i: None), [])
        meta = core.read_meta(core.task_dir(q))
        self.assertNotIn("wait", meta["queued"])
        self.assertNotIn("Unity", meta["queued"]["why"])
        self.assertIn("en attente de quota", core.tasks())

    def test_suite_en_file(self):
        self.task("1218-100000-a", "game")
        done = self.task("1218-090000-z", "game", running=False)
        qid = core.follow_up(done, "suite").split()[1]
        self.assertEqual(self.launched, [])
        self.end("1218-100000-a")
        core.dequeue(start=core.start_queued)
        parent, message, kw = self.launched[-1]
        self.assertEqual((parent, message, kw["new_id"]), (done, "suite", qid))

    def test_annulation_libere(self):
        self.task("1218-100000-a", "game")
        a = core.run_task("game", "a").split()[1]
        core.cancel_task(a)
        self.end("1218-100000-a")
        core.run_task("game", "b")
        self.assertEqual(self.launched[-1][0], "game")


if __name__ == "__main__":
    unittest.main()
