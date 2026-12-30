"""Commands and inputs of a worker's start, frozen for each kind of machine and for both callers (`launch`: a task,
`launch_turn`: a turn of a meeting): argv, folder, environment, standard streams, files already written, launch lock.
Expected values: tests/launch_commands.json, written by the code from before `launch_remote` (2026-12-30). Nothing is
started: subprocess is replaced. After a wanted change, write them again and read the diff:
MAESTRO_TEST_WRITE=1 python3 -m unittest tests.test_launch_remote"""
import base64
import contextlib
import fcntl
import gzip
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
EXPECTED = ROOT / "tests" / "launch_commands.json"
TMP = tempfile.TemporaryDirectory(prefix="launch-remote-")
HOME = Path(TMP.name).resolve()
os.environ.update(DISPATCH_HOME=str(HOME / "dispatch"), MAESTRO_OPEN_LOOPS=str(HOME / "loops.json"),
                  MAESTRO_INSTANCE=str(HOME / "none"), MAESTRO_LANG="en")
spec = importlib.util.spec_from_file_location("core_launch_remote", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
follow_parts(core)
SESSION, NEW = "11111111-2222-3333-4444-555555555555", uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")
PC = {"host": "pc-alias", "claude": "claude"}
MACHINES = {"cmd": {**PC, "shell": "cmd"}, "powershell": {**PC, "shell": "powershell"},
            "posix": {**PC, "shell": "posix", "claude": "/opt/claude"}, "no_shell": {"host": "pc-alias"},
            "kill_tree": {**PC, "shell": "cmd", "kill_tree": True},
            "kill_tree_ps": {**PC, "shell": "powershell", "kill_tree": True},
            "local": {"transport": "local", "claude": "/opt/claude"}, "local_fallback": {"transport": "local"}}
WINDOWS = ("cmd", "powershell", "kill_tree", "kill_tree_ps")
SILENT = {subprocess.DEVNULL: "devnull", None: None}


def job_script(remote):
    """Text of the PowerShell launcher of a kill_tree machine (its C# is not repeated)."""
    boot = base64.b64decode(remote.rsplit(" ", 1)[1]).decode("utf-16-le")
    text = gzip.decompress(base64.b64decode(re.search(r"FromBase64String\('([^']+)'\)", boot).group(1))).decode("utf-8")
    return remote.rsplit(" ", 1)[0] + " <" + text.replace(core.JOB_CS.replace("'", "''"), "<JOB_CS>") + ">"


def readable(x):
    if isinstance(x, dict):
        return {k: readable(v) for k, v in x.items()}
    if isinstance(x, list):
        return [readable(v) for v in x]
    if not isinstance(x, str):
        return x
    if x == core.WRAPPER:
        return "<WRAPPER>"
    if "-EncodedCommand" in x:
        x = job_script(x)
    return x.replace(str(HOME), "<TMP>").replace(core.LOCAL_PATH, "<LOCAL_PATH>")


@unittest.skipIf(os.name == "nt", "core.py needs fcntl")
class Commands(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        cfg = {"machines": MACHINES, "projects": {
            m: {"machine": m, "path": "C:\\Users\\al o\\it's" if m in WINDOWS else "/srv/al o/it's", "permission_mode": "auto",
                "allowed_tools": ["Bash(git commit:*)"], "model": "opus"} for m in MACHINES}}
        core.CONFIG.write_text(json.dumps(cfg), encoding="utf-8")
        self.calls, self.n, self.fallback = [], 0, False
        guard = sys.modules["guard"]
        for obj, name, fake in (
                (core, "check_dir", lambda *a, **k: ("ok", "")), (core, "reach_check", lambda *a: None),
                (core, "memory_check", lambda *a: {"state": "ok"}), (core, "new_task_id", self.new_id),
                (core, "agents_arg", lambda cfg=None: '{"a":{"prompt":"b c"}}'),
                # lists that change with the rules: tested elsewhere
                (core, "TASK_DENIED", ["Monitor", "Cron X"]), (core, "MEETING_DENIED", ["Edit", "Cron X"]),
                (guard, "PILOT_DENIED", ["mcp__x"]), (guard, "read_rules", lambda *a: ["Read(~/.x)"]),
                (uuid, "uuid4", lambda: NEW), (subprocess, "Popen", self.popen), (subprocess, "run", self.run_)):
            p = mock.patch.object(obj, name, fake)
            p.start()
            self.addCleanup(p.stop)

    def new_id(self):
        self.n += 1
        return f"1230-{len(self.calls):06d}-{self.n:04x}"

    def record(self, how, cmd, kw):
        env = kw.pop("env", None) or {}
        folder = Path(env.get("T") or next(a for a in cmd if a.startswith("--setenv=T="))[len("--setenv=T="):])
        locked = False
        with contextlib.suppress(FileNotFoundError), open(core.TASKS / "locks" / "launch.lock") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                locked = True
        text = (folder / "prompt.txt").read_text(encoding="utf-8")
        box = folder / "inbox.jsonl"
        if box.exists():
            self.assertEqual(box.read_text(encoding="utf-8"), core._inbox_line(text))
        self.calls.append(json.loads(json.dumps(readable({
            "how": how, "cmd": list(cmd), "env": {k: v for k, v in env.items() if os.environ.get(k) != v},
            "env_removed": sorted(k for k in os.environ if k not in env),
            **{k: str(v) if k == "cwd" else SILENT[v] if k in ("stdin", "stdout", "stderr") else v for k, v in kw.items()},
            "files": sorted(p.name for p in folder.iterdir()), "prompt_end": text[-12:], "launch_lock": locked}))
            .replace(folder.name, "<ID>").replace(folder.parent.name + "/", "<PARENT>/")))

    def popen(self, cmd, **kw):
        self.record("Popen", cmd, kw)
        return mock.Mock(pid=2 ** 22 + 7)  # no such process

    def run_(self, cmd, **kw):
        if cmd[0] == "systemd-run":
            self.record("run", cmd, kw)
            return subprocess.CompletedProcess(cmd, 1 if self.fallback else 0, "", "no bus")
        self.assertEqual(cmd[:3], ["systemctl", "--user", "show"])
        return subprocess.CompletedProcess(cmd, 0, "0\n", "")

    def test_commands(self):
        got = {}
        # as if this test ran inside a session of Claude Code: what clean_env removes
        with mock.patch.dict(os.environ, {"HOME": str(HOME), "XDG_RUNTIME_DIR": "/run/x", "DBUS_SESSION_BUS_ADDRESS": "unix:x",
                                          "PATH": "/usr/bin", "LANG": "C", "CLAUDECODE": "1", "DISPATCH_HOME": str(HOME / "dispatch")},
                             clear=True):
            for m in MACHINES:
                self.fallback = m == "local_fallback"

                def last(name, start):
                    self.calls.clear()
                    task = start().get("task_id")
                    if task:
                        (core.TASKS / task / "exit").write_text("0")  # over: its session is free
                    got[f"{m}: {name}"] = list(self.calls)
                last("new task", lambda: core.launch(m, "work, now"))
                last("follow-up", lambda: core.launch(m, "more, now", resume_session=SESSION, model="haiku", effort="high"))
                meeting = core.MEETINGS / "r1230-000000-abcd"
                meeting.mkdir(parents=True, exist_ok=True)
                for old in meeting.iterdir():
                    for f in old.iterdir():
                        f.unlink()
                    old.rmdir()
                data = {"id": meeting.name, "project": m, "machine": m, "session_id": SESSION, "turns": [], "pj_dirs": ["/pj x"]}
                last("first turn", lambda: core.launch_turn(meeting, data, "read, now", "open"))
                last("next turn", lambda: core.launch_turn(meeting, data, "say, now", "say", "say"))
        if os.environ.get("MAESTRO_TEST_WRITE"):
            EXPECTED.write_text(json.dumps(got, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        want = json.loads(EXPECTED.read_text(encoding="utf-8"))
        self.assertEqual(sorted(got), sorted(want))
        for k in want:
            with self.subTest(k):
                self.assertEqual(got[k], want[k])


if __name__ == "__main__":
    unittest.main()
