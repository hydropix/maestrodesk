"""Sub-agents and delegation signals (docs/subagents.md): worker_env / worker_agents / --agents through the three
shells and the Windows job launcher, stream_usage counters (turns, compactions, sub_models), nudge_of / nudge_sweep
(live mailbox only, marks in nudges.json), auto slips dropped, chain_note, subagent_flag in `tasks`, prompts,
events.nudge_pass. Run: python3 -m unittest tests.test_subagents (Linux: fcntl)."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import base64
import gzip
import importlib
import importlib.util
import json
import re
import shlex
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="subagents-test-")
os.environ["DISPATCH_HOME"] = TMP.name + "/dispatch"
os.environ["MAESTRO_OPEN_LOOPS"] = TMP.name + "/open-loops.json"
os.environ["MAESTRO_EVENTS_BUREAU"] = ""
os.environ["MAESTRO_TRANSCRIPTS"] = TMP.name + "/transcripts"
os.environ.pop("MAESTRO_SUBAGENT_MODEL", None)
os.environ.pop("MAESTRO_NUDGE_TURNS", None)
(Path(TMP.name) / "dispatch" / "tasks").mkdir(parents=True)
spec = importlib.util.spec_from_file_location("core_subagents", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
sys.path.insert(0, str(ROOT / "dispatch"))
for _m in ("core", "open_loops", "events"):
    sys.modules.pop(_m, None)
events = importlib.import_module("events")

HAIKU, SONNET, OPUS = "claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5[1m]"
SID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"


def ln(**kw):
    return json.dumps(kw, separators=(",", ":"))


def usage():
    return {"input_tokens": 10, "output_tokens": 20, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 100}


def init():
    return ln(type="system", subtype="init", model=OPUS, session_id=SID)


def main(i):
    return ln(type="assistant", parent_tool_use_id=None, session_id=SID,
              message={"id": f"m{i}", "model": OPUS, "content": [{"type": "text", "text": "x"}], "usage": usage()})


def sub_msg(tool_id, model, i=0):
    return ln(type="assistant", parent_tool_use_id=tool_id, session_id=SID,
              message={"id": f"s{tool_id}{i}", "model": model, "content": [{"type": "text", "text": "y"}], "usage": usage()})


def started(tool_id, kind="collecte"):
    return ln(type="system", subtype="task_started", task_type="local_agent", tool_use_id=tool_id, subagent_type=kind)


def compact():
    return ln(type="system", subtype="compact_boundary")


def result():
    return ln(type="result", subtype="success", is_error=False, num_turns=5, result="ok", session_id=SID)


_n = 0


def make_task(lines, exit_code=None, inbox=True, **meta):
    global _n
    _n += 1
    tid = f"1218-000000-{_n:04d}"
    d = core.TASKS / tid
    d.mkdir()
    (d / "out.json").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if exit_code is not None:
        (d / "exit").write_text(exit_code)
    if inbox:
        (d / "inbox.jsonl").write_text(json.dumps({"type": "user", "message": {"role": "user", "content": "go"}}) + "\n")
    core.write_meta(d, {"task_id": tid, "project": "p", "machine": "m", "session_id": SID, "parent": None, "pid": None,
                        "started": "2026-12-18 10:00:00", "prompt_preview": "x", "seen": False, **meta})
    return d


def append(d, lines):
    with (d / "out.json").open("a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def n_lines(p):
    return len([x for x in p.read_text(encoding="utf-8").splitlines() if x.strip()])


def msvcrt_arg(s):
    """Reverse of win_arg for one quoted argument starting at s[0] == '"'; returns (value, rest)."""
    assert s[0] == '"'
    out, i, bs = "", 1, 0
    while i < len(s):
        c = s[i]
        if c == "\\":
            bs += 1
        elif c == '"':
            out += "\\" * (bs // 2)
            if bs % 2:
                out += '"'
            else:
                return out, s[i + 1:]
            bs = 0
        else:
            out += "\\" * bs + c
            bs = 0
        i += 1
    raise AssertionError("unterminated argument")


class Base(unittest.TestCase):
    def setUp(self):
        core._USAGE_CACHE.clear()
        for p in core.TASKS.iterdir():
            shutil.rmtree(p, ignore_errors=True)


class Config(Base):
    def test_worker_env_default_and_empty(self):
        e = core.worker_env()
        self.assertEqual(e["CLAUDE_CODE_SUBAGENT_MODEL"], "sonnet")
        self.assertEqual(e["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"], "1")
        # an empty env variable counts as unset (settings.source): the empty value comes from the registry/instance
        off = {"subagent_model": ""}
        self.assertNotIn("CLAUDE_CODE_SUBAGENT_MODEL", core.worker_env(off))
        self.assertNotIn("model", core.worker_agents(off)["Explore"])
        with mock.patch.dict(os.environ, {"MAESTRO_SUBAGENT_MODEL": "haiku"}):
            self.assertEqual(core.worker_env()["CLAUDE_CODE_SUBAGENT_MODEL"], "haiku")

    def test_worker_agents_definitions(self):
        a = core.worker_agents()
        self.assertEqual(set(a), {"collecte", "execution", "Explore"})
        self.assertEqual((a["collecte"]["model"], a["collecte"]["effort"]), ("haiku", "medium"))
        self.assertEqual(a["collecte"]["disallowedTools"], core.READ_ONLY_DENIED)
        self.assertEqual((a["execution"]["model"], a["execution"]["effort"]), ("sonnet", "medium"))
        self.assertEqual(a["Explore"]["model"], "sonnet")
        self.assertEqual(a["Explore"]["disallowedTools"], core.READ_ONLY_DENIED)

    def test_agents_arg_is_safe_json(self):
        j = core.agents_arg()
        j.encode("ascii")
        self.assertEqual(json.loads(j), core.worker_agents())
        self.assertFalse(set(j) & set("&|<>^%!"), set(j) & set("&|<>^%!"))


class Shells(Base):
    def test_agents_round_trip(self):
        j = core.agents_arg()
        args = ["-p", "--agents", j]
        cmd = core.remote_command({"shell": "cmd"}, r"C:\proj", args, {})
        rest = cmd.split('"--agents" ', 1)[1]
        val, tail = msvcrt_arg(rest)
        self.assertEqual(tail, "")
        self.assertEqual(json.loads(val), core.worker_agents())
        px = core.remote_command({"shell": "posix"}, "/p", args, {})
        parts = shlex.split(px)
        self.assertEqual(json.loads(parts[parts.index("--agents") + 1]), core.worker_agents())
        ps = core.remote_command({"shell": "powershell"}, r"C:\proj", args, {})
        want = "'" + core.win_arg(j)[1:-1].replace("'", "''") + "'"
        self.assertTrue(ps.endswith("'--agents' " + want))

    def test_kill_tree_launcher(self):
        args = ["-p", "--allowedTools", "Bash(cargo build:*),Bash(git log:*)", "--model", OPUS,
                "--agents", core.agents_arg()]
        env = {**core.worker_env(), "MAESTRO_TASK": "1218-000000-0001"}
        cmd = core.remote_command({"shell": "cmd", "kill_tree": True}, r"C:\Users\alice\Documents\GitHub\beta-project",
                                  args, env)
        self.assertLess(len(cmd), 7000)
        b64 = cmd.split("-EncodedCommand ", 1)[1]
        boot = base64.b64decode(b64).decode("utf-16-le")
        z = re.search(r"FromBase64String\('([^']+)'\)", boot).group(1)
        script = gzip.decompress(base64.b64decode(z)).decode("utf-8")
        for s in ("--agents", "CLAUDE_CODE_SUBAGENT_MODEL", "Add-Type"):
            self.assertIn(s, script)


def usage_stream():
    return [init(), main(1), main(2), main(3), started("toolu_A"), sub_msg("toolu_A", HAIKU),
            started("toolu_B", "execution"), sub_msg("toolu_B", SONNET), main(4), main(5), compact()]


class Stream(Base):
    def test_stream_usage_counters(self):
        d = make_task(usage_stream(), exit_code="0")
        u = core.stream_usage(d)
        self.assertEqual((u["turns"], u["turns_since_sub"], u["compactions"], u["sub_started"]), (5, 2, 1, 2))
        self.assertEqual(u["sub_models"], {"haiku": 1, "sonnet": 1})
        append(d, [main(6), compact(), started("toolu_C")])
        u = core.stream_usage(d)
        self.assertEqual((u["turns"], u["turns_since_sub"], u["compactions"], u["sub_started"]), (6, 0, 2, 3))
        self.assertEqual(u["sub_models"], {"haiku": 1, "sonnet": 1})

    def test_subagent_flag(self):
        d = make_task(usage_stream(), exit_code="0")
        f = core.subagent_flag(d)
        for s in ("2", "haiku 1", "sonnet 1", "1"):
            self.assertIn(s, f)
        d2 = make_task([], inbox=False)
        (d2 / "out.json").unlink()
        self.assertEqual(core.subagent_flag(d2), "")

    def test_tasks_row_has_flag(self):
        d = make_task(usage_stream() + [result()], exit_code="0")
        flag = core.subagent_flag(d)
        self.assertTrue(flag)
        row = next(r for r in core.tasks(only_active=False).splitlines() if d.name in r)
        self.assertIn(flag, row)
        meta = core.read_meta(d)
        core.write_meta(d, {**meta, "seen": True})  # finished and read: no whole out.json read for its row
        row = next(r for r in core.tasks(only_active=False).splitlines() if d.name in r)
        self.assertNotIn(flag, row)


class Nudges(Base):
    def test_turns_nudge(self):
        d = make_task([init()] + [main(i) for i in range(80)])
        r = core.nudge_sweep()
        self.assertEqual([(x["task"], x["kind"], x["via"]) for x in r], [(d.name, "turns", "inbox")])
        lines = d.joinpath("inbox.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("80", lines[1])
        self.assertEqual(json.loads((d / "nudges.json").read_text())["turns_at"], 80)
        self.assertEqual(core.nudge_sweep(), [])
        append(d, [main(i) for i in range(80, 159)])
        self.assertEqual(core.nudge_sweep(), [])
        append(d, [main(159)])
        r = core.nudge_sweep()
        self.assertEqual([x["kind"] for x in r], ["turns"])
        self.assertEqual(n_lines(d / "inbox.jsonl"), 3)

    def test_compaction_wins(self):
        d = make_task([init()] + [main(i) for i in range(80)] + [compact()])
        r = core.nudge_sweep()
        self.assertEqual([x["kind"] for x in r], ["compact"])
        self.assertEqual(json.loads((d / "nudges.json").read_text())["compact"], 1)
        self.assertEqual(core.nudge_sweep(), [])
        self.assertEqual(n_lines(d / "inbox.jsonl"), 2)

    def test_no_injection(self):
        many = [init()] + [main(i) for i in range(90)]
        a = make_task(many, exit_code="0")
        b = make_task(many)
        (b / "inbox.closed").write_text("")
        c = make_task(many + [result()])
        before = {p: (p / "inbox.jsonl").read_text() for p in (a, b, c)}
        self.assertEqual(core.nudge_sweep(), [])
        for p, t in before.items():
            self.assertEqual((p / "inbox.jsonl").read_text(), t)
            self.assertFalse((p / "after.jsonl").exists())
            self.assertFalse((p / "nudges.json").exists())

    def test_auto_slip_dropped_when_task_ends(self):
        d = make_task([init(), main(1)])
        r = core.slip(d.name, "rappel", by="dispatch", live_only=True)
        self.assertEqual(r["via"], "inbox")
        (d / "exit").write_text("0")
        self.assertEqual([s["state"] for s in core.slips_of(d)], ["dropped"])
        self.assertEqual(core.late_slips(d), [])

    def test_live_only_closed_mailbox(self):
        d = make_task([init(), main(1)])
        (d / "inbox.closed").write_text("")
        r = core.slip(d.name, "rappel", by="dispatch", live_only=True)
        self.assertIsNone(r["via"])
        self.assertFalse((d / "slips.jsonl").exists())
        self.assertFalse((d / "after.jsonl").exists())


class Chains(Base):
    def chain(self, n, compactions=0):
        prev, last = None, None
        for i in range(n):
            lines = [init(), main(i)] + ([compact()] if i < compactions else [])
            last = make_task(lines, exit_code="0", parent=prev)
            prev = last.name
        return last.name

    def test_chain_note(self):
        self.assertIn("10", core.chain_note(self.chain(11)))
        self.assertEqual(core.chain_note(self.chain(3)), "")
        note = core.chain_note(self.chain(3, compactions=2))
        self.assertIn("compactions : 2", note)
        self.assertIn("suites : 2", note)


class Prompts(Base):
    def test_prompts_mention_delegates(self):
        for s in ("collecte", "execution"):
            self.assertIn(s, core.SUBAGENT_RULE)
        self.assertIn("collecte", core.FOLLOW_UP_BRIEF)
        self.assertIn("collecte", core.WORKER_BRIEF)


class Events(Base):
    def test_nudge_pass_interval(self):
        calls = []
        with mock.patch.object(events.core, "nudge_sweep", lambda *a, **k: calls.append(1) or []):
            st = {}
            self.assertEqual(events.nudge_pass(st, 1000), [])
            self.assertEqual(len(calls), 1)
            self.assertEqual(events.nudge_pass(st, 1000 + events.NUDGE_EVERY - 1), [])
            self.assertEqual(len(calls), 1)
            events.nudge_pass(st, 1000 + events.NUDGE_EVERY)
            self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
