"""Start of a task (core.launch), case by case: refusals and their order, what a refusal leaves on the disk, files written,
arguments of claude, instruction given to the worker, state checked again under the lock. tests/launch_table.json was
written by the code from before the split of launch (2026-12-30). After a wanted change, write it again and read the diff:
MAESTRO_TEST_WRITE=1 python3 -m unittest tests.test_launch_table
No worker, no PC: the checks, the copy and the start are fakes that note their calls. The command lines around these
arguments: tests/test_launch_remote.py."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fcntl
import importlib.util
import json
import shutil
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "tests" / "launch_table.json"
TMP = tempfile.TemporaryDirectory(prefix="launch-table-")
HOME = Path(TMP.name).resolve()
os.environ.update(DISPATCH_HOME=str(HOME / "dispatch"), MAESTRO_OPEN_LOOPS=str(HOME / "loops.json"),
                  MAESTRO_INSTANCE=str(HOME / "none"), MAESTRO_LANG="en", MAESTRO_TRANSCRIPTS=str(HOME / "transcripts"),
                  TZ="UTC")
time.tzset()
spec = importlib.util.spec_from_file_location("core_launch_table", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
follow_parts(core)
AT = 1_800_000_000.5  # 2027-01-15 08:00 UTC, the clock does not move
STRFTIME, LOCALTIME = time.strftime, time.localtime
NEW, TALK = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"), "11111111-2222-3333-4444-555555555555"
ID, WAITING, PAST = "0115-080000-abcd", "0115-070000-wait", "0115-060000-past"
CFG = {"maestro_account": "Main",
       "machines": {"host": {"host": "local", "shell": "posix", "transport": "local", "claude": "/opt/claude"},
                    "host-bare": {"host": "local", "shell": "posix", "transport": "local"},
                    "linux": {"host": "linux", "shell": "posix", "account": "Second"},
                    "win": {"host": "win", "shell": "cmd", "account": "Main"}},
       "projects": {"p": {"machine": "linux", "path": "/srv/p"},
                    "w": {"machine": "win", "path": "C:\\work\\p"},
                    "h": {"machine": "host", "path": "/srv/h"}, "hb": {"machine": "host-bare", "path": "/srv/h"},
                    "full": {"machine": "win", "path": "C:\\work\\game", "unity": True, "model": "sonnet",
                             "permission_mode": "acceptEdits", "allowed_tools": ["Bash(git commit:*)", "Edit"],
                             "notes": "Read the plan first.", "repo": "example/game"},
                    "host-unity": {"machine": "host", "path": "/srv/u", "unity": True, "notes": "On the host."},
                    "old": {"machine": "win", "path": "C:\\old", "obsolete": "replaced by p"}}}
LOW = {"state": "low", "free": 5 * core.GIB, "warn": 8 * core.GIB, "model": 4 * core.GIB}
UNKNOWN, FILES = {"state": "unknown"}, ["/up/a.png"]
FOLLOW = {"resume_session": TALK, "parent": PAST}


def C(project="p", world=None, **kw):
    """One call: launch(project, "# Work…", **kw) in a world (what the fakes answer, what happens meanwhile)."""
    return project, kw, world or {}


CASES = {
    # ---------- starts ----------
    "linux": C(), "windows": C("w"), "host": C("h"), "host, claude by default": C("hb"),
    "every option of a project": C("full"), "unity on the host": C("host-unity"),
    "model and effort asked": C("full", model="Opus", effort="high"),
    "permission mode of the installation": C(world={"cfg": {"default_permission_mode": "plan"}}),
    "no injected messages": C(world={"cfg": {"glisser": False}}),
    "folder just created": C(world={"dir": ("created", "")}), "folder check slow": C(world={"dir": ("slow", "40 s")}),
    "folder check failed on a PC": C(world={"dir": ("error", "denied")}),
    "marks of the caller": C(extra={"rerouted_from": "w", "direct": True}),
    "hard limit off": C("h", world={"cfg": {"quota_survival": 0}}),
    # ---------- attachments ----------
    "attachments": C("w", attachments=FILES, extra={"direct": True}),
    "attachments, nothing left to copy": C("w", attachments=FILES, world={"attach": "nothing"}),
    "attachments on the host": C("h", attachments=FILES),
    # ---------- memory ----------
    "memory low": C("w", world={"memory": LOW}), "memory low, model declared": C("w", loads_model=True, world={"memory": LOW}),
    "model declared": C("w", loads_model=True), "model declared, memory unknown": C("w", loads_model=True, world={"memory": UNKNOWN}),
    "memory unknown": C("w", world={"memory": UNKNOWN}),
    "everything at once": C("full", loads_model=True, attachments=FILES, extra={"direct": True}, model="haiku",
                            world={"memory": LOW}),
    # ---------- follow-ups ----------
    "follow-up": C(**FOLLOW), "follow-up, windows, unity": C("full", **FOLLOW), "follow-up, host": C("h", **FOLLOW),
    "follow-up after a cut": C(recovery="\n\n<recovery>", **FOLLOW),
    "follow-up of a task that knows the cards": C(world={"past": {"card_format": True}}, **FOLLOW),
    "follow-up, card sent back": C(extra={"card_return": "x"}, world={"past": {"card_format": True}}, **FOLLOW),
    "follow-up of a card sent back": C(world={"past": {"card_format": True, "card_return": "y"}}, **FOLLOW),
    "follow-up of a task gone": C(resume_session=TALK, parent="0115-050000-gone"),
    "follow-up without parent": C(resume_session=TALK), "parent without session": C(parent=PAST),
    "recovery on a first launch": C(recovery="\n\n<recovery>"),
    # ---------- from the queue ----------
    "from the queue": C(task_id=WAITING, extra={"from_queue": {"at": 1}}),
    "from the queue, follow-up": C(task_id=WAITING, **FOLLOW),
    # ---------- refusals before anything is written ----------
    "unknown model": C(model="gpt"), "effort low": C(effort="low"), "unknown effort": C(effort="huge"),
    "unknown project": C("nope"), "no project at all": C("nope", world={"cfg": {"projects": {}}}), "obsolete": C("old"),
    "unreachable": C(world={"reach": False}), "model refused by the memory": C(loads_model=True, world={"memory": "refused"}),
    "ssh does not connect": C(world={"dir": ("unreachable", "no route")}), "no folder": C(world={"dir": ("missing", "")}),
    "folder refused on the host": C("h", world={"dir": ("error", "denied")}),
    "copy failed": C(attachments=FILES, world={"attach": "failed"}),
    "from the queue, no folder": C(task_id=WAITING, world={"dir": ("missing", "")}),
    # which refusal comes first
    "unknown model and project": C("nope", model="gpt"), "effort before project": C("nope", effort="low"),
    "obsolete and unreachable": C("old", world={"reach": False}),
    "unreachable and memory": C(loads_model=True, world={"reach": False, "memory": "refused"}),
    "memory and folder": C(loads_model=True, world={"memory": "refused", "dir": ("missing", "")}),
    "folder and copy": C(attachments=FILES, world={"dir": ("missing", ""), "attach": "failed"}),
    # ---------- changed during the slow steps ----------
    "cancelled during the check": C(task_id=WAITING, world={"during": ("dir", "cancel")}),
    "cancelled during the copy": C(task_id=WAITING, attachments=FILES, world={"during": ("attach", "cancel")}),
    "started by someone else": C(task_id=WAITING, world={"during": ("dir", "started")}),
    "cancelled, host": C("h", task_id=WAITING, world={"during": ("dir", "cancel")}),
    "session taken during the check": C(world={"during": ("dir", "busy")}, **FOLLOW),
    "session taken during the copy": C(attachments=FILES, world={"during": ("attach", "busy")}, **FOLLOW),
    "session taken, no parent": C(resume_session=TALK, world={"during": ("dir", "busy")}),
    "session taken, from the queue": C(task_id=WAITING, world={"during": ("dir", "busy")}, **FOLLOW),
    "session taken, host": C("h", world={"during": ("dir", "busy")}, **FOLLOW),
    "cancelled and session taken": C(task_id=WAITING, world={"during": ("dir", "cancel busy")}, **FOLLOW),
    "session of another task": C(world={"during": ("dir", "busy")}),
    # ---------- the start itself fails ----------
    "start failed": C(world={"start": "failed"}), "start failed, host": C("h", world={"start": "failed"}),
    "start failed, from the queue": C(task_id=WAITING, world={"start": "failed"}),
    "id already taken": C(world={"during": ("dir", "taken")}),
}


class Launch(unittest.TestCase):
    maxDiff = None
    TEXTS = "keys"  # "real": the instructions as they are (comparison of two versions of the engine by hand)

    def setUp(self):
        guard = sys.modules["guard"]
        fakes = [(time, "time", lambda: AT), (time, "localtime", lambda t=None: LOCALTIME(AT if t is None else t)),
                 (time, "strftime", lambda fmt, t=None: STRFTIME(fmt, t or LOCALTIME(AT))),
                 (uuid, "uuid4", lambda: NEW), (core, "new_task_id", lambda: ID),
                 (core, "reach_check", self.reach_check), (core, "memory_check", self.memory_check),
                 (core, "check_dir", self.check_dir), (core, "attach_to", self.attach_to),
                 (core, "launch_remote", self.launch_remote), (core, "launch_local", self.launch_local)]
        if self.TEXTS == "keys":  # rewording an instruction or a rule does not touch the table
            fakes += [(core, "_P", self.text), (core, "WORKER_BRIEF", f"<worker_brief>\n\n{core.TASK_LABEL}\n"),
                      (core, "FOLLOW_UP_BRIEF", f"<follow_up_brief>\n\n{core.TASK_LABEL}\n"),
                      (core, "agents_arg", lambda cfg=None: "<agents>"), (core, "TASK_DENIED", ["Monitor", "Cron X"]),
                      (guard, "PILOT_DENIED", ["mcp__x"]), (guard, "PILOT_SETTINGS", "<no pilot>"),
                      (guard, "read_rules", lambda m, cfg=None: [f"Read({m['host']})"])]
        for obj, name, fake in fakes:
            p = mock.patch.object(obj, name, fake)
            p.start()
            self.addCleanup(p.stop)

    @staticmethod
    def text(key, *a, **kw):
        return f"<{key}{''.join(f' {k}={v}' for k, v in kw.items())}>"

    # ---------- the world ----------

    def task(self, name, session=None, over=True, **fields):
        d = core.TASKS / name
        d.mkdir()
        core.write_meta(d, {"task_id": name, "project": "p", "machine": "linux", "session_id": session, "parent": None,
                            "started": "2027-01-15 06:00:00", "prompt_preview": "x", "seen": True, "pid": os.getpid(), **fields})
        (d / "out.json").write_text('{"type":"result","is_error":false,"duration_api_ms":1,"num_turns":1,"result":"Done."}\n'
                                    if over else '{"type":"system","subtype":"init"}\n', encoding="utf-8")
        os.utime(d / "out.json", (AT - 60, AT - 60))
        if over:
            (d / "exit").write_text("0", encoding="utf-8")

    def meanwhile(self, step):
        """What another process does during a slow step of the launch."""
        when, what = self.world.get("during", ("", ""))
        if step != when:
            return
        d = core.TASKS / WAITING
        if "cancel" in what:
            core.write_meta(d, {**core.read_meta(d), "cancelled": True})
        if "started" in what:
            core.write_meta(d, {k: v for k, v in core.read_meta(d).items() if k != "queued"})
        if "busy" in what:
            self.task("0115-075900-else", TALK, over=False)
        if "taken" in what:
            self.task(ID)

    def reach_check(self, cfg, project):
        self.order.append(f"reach {project}")
        if not self.world.get("reach", True):
            raise ValueError("<unreachable>")

    def memory_check(self, cfg, project, loads_model):
        self.order.append(f"memory {project} {loads_model}")
        mem = self.world.get("memory", {"state": "ok", "free": 32 * core.GIB})
        if mem == "refused":
            raise ValueError("<memory refused>")
        return dict(mem)

    def check_dir(self, machine, path, create=False):
        self.order.append(f"folder {machine['host']} {path} {create}")
        self.meanwhile("dir")
        return self.world.get("dir", ("ok", ""))

    def attach_to(self, machine, attachments, prompt):
        self.order.append(f"copy {machine['host']} {attachments}")
        self.meanwhile("attach")
        what = self.world.get("attach")
        if what == "failed":
            raise ValueError("<copy failed>")
        if what == "nothing":
            return prompt, [], []
        return prompt + "\n[attachment: /pc/a.png]", ["/pc/one", "/pc/two"], [{"host": FILES[0], "pc": "/pc/a.png"}]

    def start(self, d, task_id, **given):
        with open(core.TASKS / "locks" / "launch.lock") as f:
            self.assertRaises(BlockingIOError, fcntl.flock, f, fcntl.LOCK_EX | fcntl.LOCK_NB)  # held by launch
        self.order.append(f"start {task_id}, already written: {sorted(p.name for p in d.iterdir())}")
        self.started = given
        if self.world.get("start") == "failed":
            raise OSError("<start failed>")
        return {"pid": 4242, "pid_start": 1}

    def launch_remote(self, d, task_id, machine, path, args, wenv=None):
        return self.start(d, task_id, machine=machine["host"], path=path, args=args, env=wenv)

    def launch_local(self, d, task_id, cmd, cwd, wenv=None):
        return self.start(d, task_id, cmd=cmd, cwd=cwd, env=wenv)

    def files(self):
        """{path: text} of the dispatch folder, folders without files included."""
        res = {}
        for p in sorted(core.HOME.rglob("*")):
            name = p.relative_to(core.HOME).as_posix()
            if p.is_file():
                res[name] = p.read_text(encoding="utf-8").replace(f'"pid": {os.getpid()}', '"pid": "<test>"')
            elif not any(p.iterdir()):
                res[name + "/"] = ""
        return res

    def run_case(self, project, kw, world):
        self.world, self.order, self.started = world, [], None
        shutil.rmtree(core.HOME)
        core.TASKS.mkdir(parents=True)
        core.save_config({**json.loads(json.dumps(CFG)), **world.get("cfg", {})})
        (core.HOME / "quota.json").write_text(json.dumps({"accounts": {"Main": {
            "five_hour": {"used": .05, "resets": AT + 4 * 3600}, "seven_day": {"used": .3, "resets": AT + 3 * 86400},
            "at": AT - 60, "via": "x"}}}), encoding="utf-8")
        self.task(PAST, TALK, **world.get("past", {}))
        (core.TASKS / WAITING).mkdir()
        core.write_meta(core.TASKS / WAITING, {
            "task_id": WAITING, "project": project, "session_id": kw.get("resume_session"), "queued": {"at": AT - 60, "kind": "run"}})
        (core.TASKS / WAITING / "prompt.txt").write_text("title", encoding="utf-8")
        before, given = self.files(), json.dumps(kw)
        res = {}
        try:
            meta = core.launch(project, "# Work é\n" + "x" * 250, **kw)
            tid = kw.get("task_id") or ID
            self.assertEqual(json.dumps(core.read_meta(core.TASKS / tid)), json.dumps(meta))  # same fields, same order
            res["preview"] = meta["prompt_preview"]
        except Exception as e:  # noqa: BLE001
            res["error"] = f"{type(e).__name__}: {e}"
        self.assertEqual(json.dumps(kw), given)  # the caller's `extra` is not changed
        with core._LaunchLock():  # free again
            pass
        after = self.files()
        self.assertEqual([p for p in before if p not in after], [])
        written = {p: t for p, t in after.items() if before.get(p) != t and p != "tasks/locks/launch.lock"}
        for path, text in written.items():  # the whole text once
            if path.endswith("/inbox.jsonl") and text == core._inbox_line(written[path.replace("inbox.jsonl", "prompt.txt")]):
                written[path] = "<prompt.txt>"
        return {**res, "order": self.order, "start": self.started, "written": written}

    def test_table(self):
        got = {name: self.run_case(*case) for name, case in CASES.items()}
        got = json.loads(json.dumps(got).replace(str(HOME), "<HOME>").replace("x" * 250, "<250 x>").replace("x" * 191, "<191 x>"))
        if os.environ.get("MAESTRO_TEST_WRITE"):
            TABLE.write_text(json.dumps(got, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        want = json.loads(TABLE.read_text(encoding="utf-8"))
        self.assertEqual(list(got), list(want))
        for name, row in got.items():
            with self.subTest(name):
                self.assertEqual(row, want[name])


if __name__ == "__main__":
    unittest.main()
