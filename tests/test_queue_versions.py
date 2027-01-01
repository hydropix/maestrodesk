"""Quota queue and survival cut between two versions of the engine: while an update is put in place, the old
maestro-events and the new core.py (or the reverse) read and write the same task folders. tests/queue_written.json holds
the task folders written by the code from before dispatch/quota_routing.py (2026-12-30): this version starts every waiting
or cut task once (none lost, none started twice), and writes the very same bytes, which the old version therefore reads too.
After a wanted change of format, write them again and read the diff:
MAESTRO_TEST_WRITE=1 python3 -m unittest tests.test_queue_versions"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib.util
import json
import shutil
import tempfile
import time
import types
import unittest
import uuid
from pathlib import Path
from unittest import mock

from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
WRITTEN = ROOT / "tests" / "queue_written.json"
TMP = tempfile.TemporaryDirectory(prefix="queue-versions-")
HOME = Path(TMP.name).resolve()
os.environ.update(DISPATCH_HOME=str(HOME / "dispatch"), MAESTRO_OPEN_LOOPS=str(HOME / "loops.json"),
                  MAESTRO_INSTANCE=str(HOME / "none"), MAESTRO_LANG="en", MAESTRO_TRANSCRIPTS=str(HOME / "transcripts"),
                  TZ="UTC")
time.tzset()
spec = importlib.util.spec_from_file_location("core_queue_versions", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
follow_parts(core)
AT = 1_800_000_000.5  # the clock does not move; a pass of the queue is given its own time
STRFTIME, LOCALTIME = time.strftime, time.localtime
CFG = {"maestro_account": "Main",
       "machines": {"pc": {"host": "pc", "shell": "posix", "account": "Main"},
                    "pc2": {"host": "pc2", "shell": "posix", "account": "Second"}},
       "projects": {"p": {"machine": "pc", "path": "/p"}, "twin": {"machine": "pc2", "path": "/p"},
                    "game": {"machine": "pc", "path": "/game", "unity": True}}}
FREE, FULL, CUT = 0.05, 0.87, 0.96  # 5 h window of the account Main
UPLOAD = core.UPLOADS / "2027-01-15" / "a.txt"
OVER = '{"type":"result","is_error":false,"duration_api_ms":1,"num_turns":1,"result":"Done."}\n'


class Versions(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.n, self.started, self.stopped = 0, [], []
        UPLOAD.parent.mkdir(parents=True, exist_ok=True)
        UPLOAD.write_text("a", encoding="utf-8")
        for obj, name, fake in (
                (time, "time", lambda: AT), (time, "strftime", lambda fmt, t=None: STRFTIME(fmt, t or time.gmtime(AT))),
                (time, "localtime", lambda t=None: LOCALTIME(AT if t is None else t)),  # "today", in the texts that leave it out
                (uuid, "uuid4", self.uuid), (core, "new_task_id", self.new_id),
                # texts by their key: rewording a catalogue does not touch the files frozen here
                (sys.modules["i18n"], "t", lambda key, *a: f"<{key}>" + "".join(f" {x}" for x in a)),
                (sys.modules["i18n"], "percent", lambda x: f"{x} %"),
                (core, "SURVIVAL_RESUME", "<survival_resume>"), (core, "SLIP_LATE", "<late>\n\n"),
                (core, "SLIP_WRAP", "[{by}, {at}] {text}"), (core, "SLIP_WRAP_USER", "[user, {by}, {at}] {text}"),
                (core, "reach_check", lambda *a: None), (core, "check_dir", lambda *a, **k: ("ok", "")),
                (core, "attach_to", lambda machine, files, prompt: (prompt, [], [{"name": Path(f).name} for f in files])),
                (core, "launch_remote", self.launch_remote), (core, "stop_worker", lambda meta: None),
                (core, "stop_remote", self.stop_remote)):
            p = mock.patch.object(obj, name, fake)
            p.start()
            self.addCleanup(p.stop)
        self.world()

    def world(self):
        """Empty dispatch folder."""
        shutil.rmtree(core.TASKS)
        core.TASKS.mkdir()
        core.save_config(json.loads(json.dumps(CFG)))
        self.started.clear()
        self.stopped.clear()
        self.quota(FREE)

    def uuid(self):
        self.n += 1
        return types.SimpleNamespace(hex=f"{self.n:08x}" + "0" * 24)

    def new_id(self):
        self.n += 1
        return f"1230-{self.n:06d}-abcd"

    def launch_remote(self, d, task_id, *a):
        self.started.append(task_id)
        return {"pid": os.getpid()}

    def stop_remote(self, d, meta):
        self.stopped.append(meta["task_id"])
        return True, ""

    def quota(self, used, second=0.99):
        acc = lambda u: {"five_hour": {"used": u, "resets": AT + 4 * 3600},  # noqa: E731
                         "seven_day": {"used": 0.3, "resets": AT + 3 * 86400}, "at": AT - 60, "via": "x"}
        (core.HOME / "quota.json").write_text(json.dumps({"accounts": {"Main": acc(used), "Second": acc(second)}}),
                                              encoding="utf-8")
        (core.HOME / "quota-history.jsonl").write_text("", encoding="utf-8")

    def task(self, name, project="p", over=True, session=None):
        """Folder of a task already started; over = finished."""
        d = core.TASKS / f"1229-{name}"
        d.mkdir()
        (d / "out.json").write_text('{"type":"system","subtype":"init"}\n', encoding="utf-8")
        core.write_meta(d, {"task_id": d.name, "project": project, "machine": CFG["projects"][project]["machine"],
                            "session_id": session or f"s-{name}", "parent": None, "pid": os.getpid(),
                            "started": "2027-01-15 07:00:00", "prompt_preview": "x", "seen": False, "model": "sonnet",
                            "effort": "low"})
        if over:
            self.finish(d)
        return d.name

    def finish(self, d):
        (d / "out.json").write_text(OVER, encoding="utf-8")
        (d / "exit").write_text("0", encoding="utf-8")

    # ---------- the cases: each one leaves the folder as maestro-events or the Producer's server would ----------

    def case_run(self):
        """Two tasks in the queue, every field of a request."""
        self.quota(FULL)
        core.run_task("p", "# Title é\nwork", model="sonnet", effort="medium",
                      attachments=[str(UPLOAD)], loads_model=True)
        core.run_task("p", "second")

    def case_follow(self):
        self.quota(FULL)
        core.follow_up(self.task("000001-aaaa"), "go on", loads_model=True)

    def case_starting(self):
        """A pass has asked for the start, the unit that starts it has not run yet."""
        self.case_run()
        self.quota(FREE)
        core.dequeue(start=lambda task_id: None, now=AT)

    def case_reroute(self):
        """Same, towards the twin project."""
        cfg = core.load_config()
        core.save_config({**cfg, "twins": [["p", "twin"]]})
        self.quota(FULL)
        core.run_task("p", "for the twin")
        self.quota(FULL, second=FREE)
        core.dequeue(start=lambda task_id: None, now=AT)

    def case_unity(self):
        self.task("000001-aaaa", "game", over=False)
        core.run_task("game", "behind")

    def case_session(self):
        """The session of a waiting follow-up has been resumed by somebody else."""
        self.case_follow()
        self.quota(FREE)
        self.task("000002-bbbb", over=False, session="s-000001-aaaa")
        core.dequeue(start=lambda task_id: None, now=AT)

    def case_survival(self):
        """Running task cut, with a message it had not read; another one was already waiting."""
        self.quota(FULL)
        core.run_task("p", "already waiting")
        d = core.TASKS / self.task("000001-aaaa", over=False)
        (d / "inbox.jsonl").write_text(core._inbox_line("the task"), encoding="utf-8")
        core.slip(d.name, "never read é")
        self.quota(CUT)
        res = core.survival_sweep()
        self.assertEqual([c.get("task") for c in res["cut"]], [d.name], res)

    CASES = {"run": 2, "follow": 1, "starting": 2, "reroute": 1, "unity": 1, "session": 1, "survival": 2}  # tasks waiting

    def files(self):
        """{path under tasks/: text}, without what depends on the run."""
        pid, home = f'"pid": {os.getpid()}', str(core.HOME)
        return {p.relative_to(core.TASKS).as_posix(): p.read_text(encoding="utf-8").replace(pid, '"pid": "<PID>"')
                .replace(home, "<HOME>") for p in sorted(core.TASKS.rglob("*"))
                if p.is_file() and p.parent.name not in ("locks", "tasks") and p.name != "verdict.json"}  # cache

    def write(self, name):
        self.world()
        self.n = 0
        getattr(self, f"case_{name}")()
        return self.files()

    def restore(self, name):
        """The folder of a case as the old version left it; ids of its waiting tasks, in the order they must start."""
        self.world()
        self.n = 500
        if name == "reroute":
            core.save_config({**core.load_config(), "twins": [["p", "twin"]]})
        for path, text in json.loads(WRITTEN.read_text(encoding="utf-8"))[name].items():
            p = core.TASKS / path
            p.parent.mkdir(exist_ok=True)
            p.write_text(text.replace('"pid": "<PID>"', f'"pid": {os.getpid()}').replace("<HOME>", str(core.HOME)),
                         encoding="utf-8")
        ids = [q["id"] for q in core.queued_tasks()]
        self.assertEqual(len(ids), self.CASES[name], name)
        return ids

    def drain(self):
        """Passes of maestro-events, far enough apart for a start to be asked again; what runs ends between two."""
        for k in range(1, 7):
            core.dequeue(now=AT + k * (core.QUEUE_RETRY + 1))
            for d in core.TASKS.iterdir():
                if d.name != "locks" and core.state_of(d) == "running":
                    self.finish(d)

    def test_1_same_files(self):
        """Same calls as the version before: same bytes in every file of every task."""
        got = {name: self.write(name) for name in self.CASES}
        if os.environ.get("MAESTRO_TEST_WRITE"):
            WRITTEN.write_text(json.dumps(got, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        self.assertEqual(got, json.loads(WRITTEN.read_text(encoding="utf-8")))

    def test_2_written_by_the_old_version(self):
        """Every waiting task starts, once, in the order of the queue, in its own folder."""
        for name in self.CASES:
            with self.subTest(name):
                ids = self.restore(name)
                self.quota(FULL, second=FREE) if name == "reroute" else self.quota(FREE)
                self.drain()
                self.assertEqual(self.started, ids)
                self.assertEqual(core.queued_tasks(), [])
                for task_id in ids:  # asked again by the other version: nothing more
                    core.start_queued(task_id)
                    meta = core.read_meta(core.task_dir(task_id))
                    self.assertNotIn("queued", meta)
                    self.assertEqual(meta["from_queue"]["waited_s"], round(AT - meta["from_queue"]["at"]))
                self.assertEqual(self.started, ids)
                if name == "reroute":
                    self.assertEqual((meta["project"], meta["rerouted_from"]), ("twin", "p"))
                if name == "run":
                    meta = core.read_meta(core.task_dir(ids[0]))
                    self.assertEqual((meta["model"], meta["effort"], meta["loads_model"], meta["attachments"]),
                                     ("sonnet", "medium", True, [{"name": "a.txt"}]))

    def test_3_start_already_asked(self):
        """The unit started by the old version is on its way: not asked again before QUEUE_RETRY."""
        first, second = self.restore("starting")
        self.assertEqual(core.dequeue(now=AT + core.QUEUE_RETRY - 1), [])
        self.assertEqual(self.started, [])
        core.start_queued(first)  # that unit, which may load the new version
        self.assertEqual(self.started, [first])
        self.assertEqual(core.dequeue(now=AT + 1), [second])
        self.assertEqual(self.started, [first, second])

    def test_4_cut_by_the_old_version(self):
        """Neither cut nor queued a second time; it goes first, with the message it had not read."""
        cut, waiting = self.restore("survival")
        before = self.files()
        self.quota(CUT)
        self.assertEqual(core.survival_sweep()["cut"], [])
        self.assertEqual(core.dequeue(now=AT), [])
        self.assertEqual((self.files(), self.stopped, self.started), (before, [], []))
        self.assertIsNone(core.slip_flush("1229-000001-aaaa"))  # the message left with the resumption
        self.assertEqual(self.started, [])
        self.quota(FREE)
        self.drain()
        self.assertEqual(self.started, [cut, waiting])
        meta = core.read_meta(core.task_dir(cut))
        self.assertEqual((meta["session_id"], meta["parent"], meta["survival_resume"]),
                         ("s-000001-aaaa", "1229-000001-aaaa", "1229-000001-aaaa"))
        self.assertEqual((core.task_dir(cut) / "prompt.txt").read_text(encoding="utf-8").count("never read é"), 1)


if __name__ == "__main__":
    unittest.main()
