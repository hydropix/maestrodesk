"""Old worker stopped before a relaunch (docs/tasks.md#old-worker-stopped-before-a-relaunch): which tasks are concerned,
refusal when the stop is not verified, one stop only, never the worker of another task. No network: the stop script is
replaced; real ssh and a simulated cut in tests/test_network_cut.py.
Run: python3 -m unittest tests.test_lost_workers (Linux: fcntl)."""
import importlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="lost-workers-")
HOME = Path(TMP.name) / "dispatch"
TASKS = HOME / "tasks"
os.environ.update(DISPATCH_HOME=str(HOME), MAESTRO_OPEN_LOOPS=TMP.name + "/loops.json", MAESTRO_LANG="en",
                  MAESTRO_INSTANCE=TMP.name + "/none", MAESTRO_EVENTS_BUREAU="", MAESTRO_TRANSCRIPTS=TMP.name + "/tr")
TASKS.mkdir(parents=True)
sys.path.insert(0, str(ROOT / "dispatch"))
for m in ("core", "open_loops", "events", "quota_guard"):
    sys.modules.pop(m, None)
core = importlib.import_module("core")
follow_parts(core)
events = importlib.import_module("events")
CFG = {"machines": {"pc": {"host": "pc-alias", "shell": "cmd"}, "pc2": {"host": "pc2-alias", "shell": "cmd"},
                    "nix": {"host": "nix-alias", "shell": "posix"},
                    "srv": {"host": "local", "shell": "posix", "transport": "local"}},
       "projects": {"p": {"machine": "pc", "path": "C:\\p"}, "same": {"machine": "pc", "path": "c:/P/"},
                    "q": {"machine": "pc", "path": "C:\\q"}, "twin": {"machine": "pc2", "path": "C:\\p"},
                    "n": {"machine": "nix", "path": "/p"}, "N": {"machine": "nix", "path": "/P"},
                    "s": {"machine": "srv", "path": "/p"}}}
STOPPED = {"found": 3, "left": 0, "names": ["claude.exe"], "left_names": []}
OUT = json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "x"}]}})


class Base(unittest.TestCase):
    n = 0

    def setUp(self):
        shutil.rmtree(TASKS)
        TASKS.mkdir()
        core.save_config(json.loads(json.dumps(CFG)))
        self.stops, self.starts, self.answer = [], [], dict(STOPPED)
        for obj, name, fake in ((core, "remote_stop", self.remote_stop), (core, "launch_remote", self.launch_remote),
                                (core, "check_dir", lambda *a, **k: ("ok", "")), (core, "reach_check", lambda *a: None)):
            p = mock.patch.object(obj, name, fake)
            p.start()
            self.addCleanup(p.stop)

    def remote_stop(self, machine, marks):
        self.stops.append((machine["host"], marks[0].split("=")[1]))
        return dict(self.answer)

    def launch_remote(self, d, *a):
        self.starts.append((d.name, len(self.stops)))
        return {"pid": None}

    def task(self, project="p", session=None, how="ssh_lost", ago=60, **meta):
        Base.n += 1
        tid = f"1230-{100000 + Base.n:06d}-{Base.n:04x}"
        d = TASKS / tid
        d.mkdir()
        at = time.time() - ago
        core.write_meta(d, {"task_id": tid, "project": project, "machine": CFG["projects"][project]["machine"],
                            "session_id": session or f"session-{Base.n:04d}", "prompt_preview": "x",
                            "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at - 60 + Base.n / 1000)), **meta})
        (d / "out.json").write_text(OUT + "\n")
        (d / "exit").write_text("255")
        if how:
            for f in ("leftover", how):
                (d / f).touch()
        for f in d.iterdir():
            os.utime(f, (at, at))
        return tid

    def stopped(self):
        return [t for _, t in self.stops]


class Which(Base):
    def test_run_task_stops_it_first_and_says_so(self):
        t = self.task()
        text = core.run_task("p", "again")
        self.assertEqual(self.stopped(), [t])
        self.assertEqual([n for _, n in self.starts], [1], "started after the stop")
        self.assertIn(f"The old worker of {t}, whose link had been lost, was stopped first on pc (3 processes, verified).", text)
        core.run_task("p", "another one")
        self.assertEqual(self.stopped(), [t], "once")

    def test_follow_up_stops_it_first(self):
        t, other = self.task(), self.task()
        self.answer = {**STOPPED, "found": 0}
        text = core.follow_up(t, "go on")
        self.assertEqual(self.stopped(), [t], "never the other task of the project")
        self.assertIn(f"Link lost with the old worker of {t}: checked on pc, it is no longer running.", text)
        core.run_task("p", "new")
        self.assertEqual(self.stopped(), [t, other])

    def test_other_ways_to_lose_the_link(self):
        for meta in ({"unreachable": {"machine": "pc", "at": 1}}, {"launcher_lost": {"at": 1}},
                     {"cancelled": True, "remote_stop": {"error": "timed out"}},
                     {"cancelled": True, "remote_stop": {**STOPPED, "left": 1}},
                     {"cancelled": True, "survival_cut": {"at": 1}, "remote_stop": {"error": "timed out"}},
                     {"cancelled": True, "survival_cut": {"at": 1}}):  # service killed before the stop on the PC
            with self.subTest(meta=meta):
                self.stops.clear()
                t = self.task(how=None, **meta)
                core.run_task("p", "again")
                self.assertEqual(self.stopped(), [t])

    def test_not_concerned(self):
        self.task(how="leftover")  # processes left after a normal report
        self.task(how=None)  # plain failure
        self.task(how=None, cancelled=True, remote_stop=STOPPED)
        self.task(ago=8 * 86400)
        self.task(project="q")
        self.task(project="twin")
        core.run_task("p", "x")
        self.task(project="n")
        core.run_task("N", "x")  # posix: another folder
        self.task(project="s")
        self.assertEqual(core.lost_workers(["s"]), [])
        self.assertEqual(self.stops, [])
        running = self.task()
        (TASKS / running / "exit").unlink()
        self.assertEqual(core.lost_workers(["p"]), [])

    def test_same_folder_under_another_name(self):
        t = self.task(project="same")
        core.run_task("p", "x")
        self.assertEqual(self.stopped(), [t])

    def test_session_started_again_since(self):
        """The marks of the old task hold the session id: stopping it would stop its continuation."""
        t = self.task(session="session-shared", ago=600)
        new = self.task(session="session-shared", how=None)
        (TASKS / new / "exit").unlink()
        core.run_task("p", "x")
        self.assertEqual(self.stops, [])
        (TASKS / new / "exit").write_text("255")
        (TASKS / new / "ssh_lost").touch()
        core.follow_up(t, "go on")
        self.assertEqual(self.stopped(), [new])

    def test_twin(self):
        t = self.task()
        route = {"action": "reroute", "project": "twin", "why": "w", "note": "", "account": "a", "twin_account": "b"}
        with mock.patch.object(core, "quota_route", lambda *a, **k: route):
            text = core.run_task("p", "x")
        self.assertEqual(self.stops, [("pc-alias", t)])
        self.assertIn("was stopped first on pc (3", text, "the PC of the old worker, not the one of the new task")


class Refused(Base):
    def test_not_verified_nothing_launched(self):
        t = self.task()
        for self.answer in ({"error": "Connection timed out"}, {**STOPPED, "left": 1, "left_names": ["claude.exe"]}):
            for relaunch in (lambda: core.run_task("p", "x"), lambda: core.follow_up(t, "x")):
                with self.assertRaisesRegex(ValueError, f"REFUSED, nothing launched: .*{t}"):
                    relaunch()
        self.assertEqual(len(self.stops), 4, "tried again each time")
        self.assertEqual((self.starts, len(list(TASKS.glob("*/meta.json")))), ([], 1))
        self.answer = STOPPED
        core.follow_up(t, "x")
        self.assertEqual(len(self.starts), 1)

    def test_queue_says_it(self):
        t = self.task(session="session-q")
        self.answer = {"error": "Connection timed out"}
        q = core.enqueue(core.load_config(), "follow", "p", "go on", {"why": "x"}, parent=t, session_id="session-q")
        self.assertIn(t, core.start_queued(q))
        self.assertEqual(core.state_of(TASKS / q), "failed")
        self.assertIn("REFUSED", (TASKS / q / "err.log").read_text())
        self.assertEqual(self.starts, [])

    def test_meeting_turn(self):
        m = core.meeting_open("p", "subject")
        td = core.turn_dir(core.meeting_dir(m["id"]), 1)
        (td / "out.json").write_text(OUT + "\n")
        (td / "ssh_lost").touch()
        (td / "exit").write_text("255")
        self.answer = {"error": "Connection timed out"}
        with self.assertRaisesRegex(ValueError, "REFUSED"):
            core.meeting_say(m["id"], "hello")
        self.answer = STOPPED
        self.assertEqual(len(core.meeting_say(m["id"], "hello")["turns"]), 2)
        self.assertEqual(self.stopped(), [f"{m['id']}-t01"] * 2)


class Together(Base):
    def test_two_relaunches_one_stop(self):
        """The second one waits, then must not stop again: the first continuation runs on the same session."""
        t = self.task()
        real = self.remote_stop

        def slow(machine, marks):
            time.sleep(0.5)
            return real(machine, marks)
        core.remote_stop = slow
        res = []
        ths = [threading.Thread(target=lambda: res.append(core.release(TASKS / t))) for _ in range(3)]
        [x.start() for x in ths]
        [x.join() for x in ths]
        self.assertEqual(self.stopped(), [t])
        self.assertEqual([r for r in res if r], [{"task": t, "machine": "pc", "stopped": 3}])


class Return(Base):
    def test_no_wake_once_stopped_for_a_relaunch(self):
        now = time.time()
        t, other = self.task(), self.task(project="q")
        core.run_task("p", "again")
        for x in (t, other):
            (TASKS / x / "notified").touch()
        (HOME / "metrics.json").write_text(json.dumps({"machines": {"pc": {"at": now}}}))
        events.unreachable_pass({}, now, events.World({}, now))
        self.assertTrue((TASKS / t / "notified").exists())
        self.assertFalse((TASKS / other / "notified").exists())


class Delay(unittest.TestCase):
    def test_longer_than_five_minutes_shorter_than_events(self):
        v = {k: int(n) for k, n in (x.split("=") for x in core.SSH_ALIVE if "=" in x)}
        silence = v["ServerAliveInterval"] * v["ServerAliveCountMax"]
        self.assertGreaterEqual(silence, (5 + 2) * 60, "a cut of 5 min, then up to 2 min before TCP sends again")
        self.assertLess(silence + v["ServerAliveInterval"], core.settings.get("unreachable_fail_minutes", {}) * 60)


if __name__ == "__main__":
    unittest.main()
