"""Order of tasks and meetings when the year changes: ids (MMDD-HHMMSS-xxxx) have no year, January sorts before December by
name. Lists of the desk (web/task_view.py), of dispatch (`tasks`, meetings, sessions, send-backs, lost workers), of the
session start hook and of the announcements. Confirmation of "Shut down": tests/test_power_module.py. Fake data in a
temporary folder, no worker.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_year_rollover"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="year-rollover-")
HOME = Path(TMP.name) / ".dispatch"
os.environ.update(DISPATCH_HOME=str(HOME), DISPATCH_CODE=str(ROOT / "dispatch"), MAESTRO_LANG="en",
                  MAESTRO_TRANSCRIPTS=TMP.name + "/transcripts", MAESTRO_INSTANCE=TMP.name + "/none")
sys.path[:0] = [str(ROOT / "web"), str(ROOT / "modules" / "speak")]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


try:
    app = load("app_under_test", ROOT / "web" / "app.py")
    speak = load("speak_web", ROOT / "modules" / "speak" / "web.py")
    speak.app = app
except ImportError as e:  # mcp or fcntl absent outside the dispatch venv
    app, SKIP = None, str(e)
else:
    SKIP = ""
    core = app.dispatch
    import task_view
DEC, JAN = "1231-235000-00aa", "0101-001000-00bb"
DEC_AT, JAN_AT = "2026-12-31 23:50:00", "2027-01-01 00:10:00"


@unittest.skipIf(app is None, SKIP)
class Base(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(core.TASKS)
        core.TASKS.mkdir()
        task_view._STARTED.clear()
        task_view._DIR_INFO.clear()
        core.save_config({"machines": {"pc": {"host": "pc-alias", "shell": "cmd"}, "other": {"host": "other-alias", "shell": "cmd"}},
                          "projects": {"p": {"machine": "pc", "path": "C:\\p"}, "q": {"machine": "other", "path": "C:\\q"}}})

    def task(self, tid, started, code="0", project="p", mtime=None, **meta):
        """code=None: running. started=None: no date."""
        d = core.TASKS / tid
        d.mkdir(exist_ok=True)
        m = {"task_id": tid, "project": project, "machine": "pc" if project == "p" else "other", "title": "T " + tid, "prompt_preview": tid, **meta}
        if started is not None:
            m["started"] = started
        (d / "meta.json").write_text(json.dumps(m), encoding="utf-8")
        if mtime:
            at = time.mktime(time.strptime(mtime, "%Y-%m-%d %H:%M:%S"))
            os.utime(d / "meta.json", (at, at))
        if code is not None:
            (d / "out.json").write_text(json.dumps({"type": "result", "result": "Done.", "is_error": code != "0"}), encoding="utf-8")
            (d / "exit").write_text(code)
        return tid

    def december(self, n=320, project="p"):
        return [self.task(f"12{10 + i // 60:02d}-{i % 60:02d}0000-{i:04x}", f"2026-12-{10 + i // 60:02d} {i % 24:02d}:{i % 60:02d}:00", project=project)
                for i in range(n)]

    def names(self):
        return [d.name for d in app.task_dirs()]

    def listed(self):
        """Ids of the lines of the `tasks` tool, in order."""
        return [ln.split(" | ")[0][2:] for ln in core.tasks(only_active=False).splitlines() if ln.startswith("- ")]


class Tasks(Base):
    def test_january_before_300_december(self):
        self.december()
        self.task(JAN, JAN_AT, code=None)
        self.assertEqual(self.names()[0], JAN)
        rows = app.list_tasks(dirs=app.task_dirs())
        self.assertEqual((len(rows), rows[0]["id"], rows[0]["state"]), (40, JAN, "running"))
        pc = next(m for m in app.machines(rows)[0] if m["name"] == "pc")
        self.assertEqual((pc["running"], pc["last"]["state"], pc["projects"]), (1, "running", [{"name": "p", "state": "running"}]))
        self.assertEqual(self.listed()[0], JAN)

    def test_history_of_a_machine(self):
        """Another PC has the 40 recent ones: the row of January comes first in the history of this one."""
        for i in range(40):
            self.task(f"0102-0000{i:02d}-{i:04x}", f"2027-01-02 00:00:{i:02d}", project="q")
        self.december(30)
        self.task(JAN, JAN_AT)
        dirs = app.task_dirs()
        older = app.older_tasks(app.list_tasks(dirs=dirs), dirs)
        self.assertEqual((older[0]["id"], len(older)), (JAN, 20))

    def test_same_second_by_name(self):
        ids = [self.task(f"0101-001000-{x}", JAN_AT) for x in ("00b2", "00a1", "00c3")]
        want = sorted(ids, reverse=True)
        self.assertEqual((self.names(), self.listed()), (want, want))

    def test_date_missing_or_unreadable(self):
        """Dated by meta.json: between the two others, never lost nor an error."""
        for bad in (None, "", "yesterday", 20270101):
            with self.subTest(started=bad):
                self.setUp()
                self.task(DEC, DEC_AT)
                self.task(JAN, JAN_AT)
                mid = self.task("0601-000000-00cc", bad, mtime="2027-01-01 00:00:00")
                self.assertEqual((self.names(), self.listed()), ([JAN, mid, DEC],) * 2)

    def test_queued_dated_again_at_launch(self):
        self.task(JAN, JAN_AT)
        q = self.task(DEC, DEC_AT, code=None, queued={"at": 1, "why": "quota"})
        self.assertEqual((self.names(), self.listed()), ([JAN, q],) * 2)
        self.task(q, "2027-01-01 00:30:00", code=None)
        self.assertEqual((self.names(), self.listed()), ([q, JAN],) * 2)


class Others(Base):
    def meeting(self, mid, created, **kw):
        d = core.MEETINGS / mid
        d.mkdir(parents=True)
        (d / "meeting.json").write_text(json.dumps({"id": mid, "project": "p", "machine": "pc", "subject": "S", "state": "open", "turns": [],
                                                    "session_id": "x", "created": created, **kw}), encoding="utf-8")
        return mid

    def test_meetings(self):
        for i in range(60):
            self.meeting(f"r1230-0000{i:02d}-{i:04x}", f"2026-12-30 00:00:{i:02d}")
        a, b = (self.meeting(f"r0101-001000-00{x}", JAN_AT) for x in ("a1", "b2"))
        undated = self.meeting("r0601-000000-00cc", "yesterday")  # date of its file: now
        os.utime(core.MEETINGS / undated / "meeting.json", (time.mktime((2026, 12, 31, 12, 0, 0, 0, 0, -1)),) * 2)
        (core.MEETINGS / "r0102-000000-dead").mkdir()  # no meeting.json
        got = [m["id"] for m in core.meeting_list(40)]
        self.assertEqual((got[:4], len(got)), ([b, a, undated, "r1230-000059-003b"], 40))

    def test_session_and_send_back(self):
        """Most recent task of a session, most recent send-back of a question."""
        self.task("1230-000000-0001", "2026-12-30 00:00:00")
        for tid, at in ((DEC, DEC_AT), (JAN, JAN_AT)):
            self.task(tid, at, code=None, session_id="s", card_return="1230-000000-0001")
        self.assertEqual((core.session_task("s"), core.session_last("s"), core.card_latest("1230-000000-0001")), (JAN,) * 3)
        self.assertEqual(core.session_task("s", JAN), DEC)
        self.assertIsNone(core.session_task(None))

    def test_lost_workers_oldest_first(self):
        for tid, at in ((JAN, JAN_AT), (DEC, DEC_AT)):
            self.task(tid, at, code="255", session_id="s" + tid)
            (core.TASKS / tid / "ssh_lost").touch()
        self.assertEqual([d.name for d in core.lost_workers(["p"])], [DEC, JAN])

    def test_announcements(self):
        """A failure of December started again in January is not announced; the one of January is."""
        import watch
        for tid, at in ((DEC, DEC_AT), (JAN, JAN_AT)):
            self.task(tid, at, code="1", session_id="s", title="Same title")
        got = speak.Reader().tasks()
        self.assertEqual([r["id"] for r in got], [JAN, DEC])
        found = watch.Watch()._now_true({"tasks": got, "asks": [], "ready": [], "online": {}, "expected": set(), "places": {}}, time.time())
        self.assertEqual([k for k in found if k[0] == "failed"], [("failed", JAN)])

    def test_session_start_hook(self):
        """Eight running tasks are named, the most recent ones."""
        for i in range(10):
            self.task(f"1231-2300{i:02d}-{i:04x}", f"2026-12-31 23:00:{i:02d}", code=None)
        self.task(JAN, JAN_AT, code=None)
        undated = self.task("0601-000000-00cc", None, code=None, mtime="2026-12-31 23:30:00")
        home = Path(tempfile.mkdtemp(dir=TMP.name))
        (home / "open-loops.json").write_text('{"items": []}')
        r = subprocess.run(["sh", str(ROOT / "maestro/.claude/hooks/open-loops.sh")], input='{"source": "startup"}', capture_output=True, text=True,
                           env={**os.environ, "CLAUDE_PROJECT_DIR": str(home), "HOME": TMP.name, "MAESTRO_DISPATCH_DIR": str(ROOT / "dispatch")}, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = [ln.split()[2] for ln in r.stdout.splitlines() if ln.startswith("- running: ")]
        self.assertEqual((got[:3], len(got)), ([JAN, undated, "1231-230009-0009"], 8))


if __name__ == "__main__":
    unittest.main()
