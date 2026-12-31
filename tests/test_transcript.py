"""Reading of the Producer's conversation (`Transcript` and the functions on its texts): an invented conversation that goes
through every branch, malformed lines included. tests/transcript_read.json holds the state after each line; it was written by
the code from before the reading left web/app.py (2026-12-30). After a wanted change, write it again and read the diff:
MAESTRO_TEST_WRITE=1 python3 -m unittest tests.test_transcript
The same conversation read at once, line by line or cut anywhere (inside a line, inside a character) gives the same result."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import contextlib
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_nettoyage as tn  # noqa: E402  (load_app: fake paths)

TABLE = Path(__file__).resolve().with_name("transcript_read.json")
RUN, FOLLOW = "mcp__dispatch__run_task", "mcp__dispatch__follow_up"
RC = "https://claude.ai/code/session_Abc123"


def user(content, **kw):
    return {"type": "user", "message": {"role": "user", "content": content}, **kw}


def result(tool_id, content, *more):
    return user([{"type": "tool_result", "tool_use_id": tool_id, "content": content}, *more])


def text(t):
    return {"type": "text", "text": t}


def use(tool_id, name, **inp):
    return {"type": "tool_use", "id": tool_id, "name": name, "input": inp}


def reply(*blocks, ctx=None, mid=None, stop="end_turn", model="claude-opus-5-5", **kw):
    msg = {"role": "assistant", "model": model, "content": list(blocks), "stop_reason": stop}
    if ctx is not None:
        msg["usage"] = {"input_tokens": 10, "cache_read_input_tokens": ctx - 10, "cache_creation_input_tokens": None}
    return {"type": "assistant", "message": {**msg, **({"id": mid} if mid else {})}, **kw}


def absorbed(prompt, **kw):
    """Message absorbed during a turn."""
    return {"type": "attachment", "attachment": {"type": "queued_command", "commandMode": "prompt", "prompt": prompt, **kw}}


def queue(op):
    return {"type": "queue-operation", "operation": op}


# One line of the transcript each: a dict (uuid and timestamp added), or a string written as it is
TALK = [
    {"type": "summary", "summary": "Old title"},
    {"type": "system", "subtype": "bridge_status", "url": RC},
    {"type": "system", "subtype": "bridge_status", "url": "https://example.com/elsewhere"},
    {"type": "system", "subtype": "bridge_status"},
    {"type": "system", "subtype": "local_command", "content": "<local-command-stdout>Set model to \x1b[1mOpus 5.6\x1b[22m for this session only</local-command-stdout>"},
    user("<local-command-stdout>Set model to claude-sonnet-5-20260101 (default)</local-command-stdout>"),
    user("<local-command-stdout>Set model to something unknown</local-command-stdout>"),
    user("Bonjour, où en est le site ? é€😀", origin={"kind": "human"}),
    reply(text("Je regarde."), ctx=46_000, mid="m1", stop="tool_use"),
    reply(use("bash", "Bash", command="ls"), ctx=46_000, mid="m1", stop="tool_use"),
    result("bash", "a file"),
    reply(use("t1", RUN, project="site", prompt="# Menu\n" + "x" * 500), ctx=47_000, mid="m2", stop="tool_use"),
    result("t1", [text("Tâche 0105-100000-aaaa lancée sur pc1")]),
    reply(use("t2", RUN, project="site", prompt="Later"), use("t3", FOLLOW, task_id="0105-100000-aaaa", message="Keep\r\nthe logo \r\n"),
          use("t4", FOLLOW, task_id="0105-100000-aaaa", message="Again"), use("t5", RUN, project="game"),
          use("t6", FOLLOW, task_id="0105-100000-bbbb", message="Third"), {"type": "tool_use", "id": "t7", "name": RUN}, stop="tool_use"),
    result("t2", "Task 0105-100100-bbbb accepted, waiting for the quota"),
    result("t3", [text("Message injected into running task 0105-100000-aaaa (same session)")]),
    result("t4", "Task 0105-100000-aaaa is running, launched before injected messages"),
    result("t5", "<tool_use_error>\nError: Error executing tool run_task: Unknown project: game\nmore</tool_use_error>"),
    result("t6", "Task 0105-100200-cccc started on pc1"),
    result("t7", None),
    result("never-seen", "Task 0105-100300-dddd started"),
    reply(text("Deux tâches lancées.\n<!-- say 0105-100000-aaaa, menu: The menu is on its way -->\n<!-- suggestion:  Yes,\n go on -->"),
          ctx=48_000, mid="m3"),
    {"type": "system", "subtype": "turn_duration"},
    reply(text("<!-- suggestion: hidden alone -->"), text("  "), text("Second block"), text("<!-- say: One more -->")),
    reply(text("Wrong key"), model="<synthetic>"),
    reply(text("Sub-agent"), model="claude-haiku-5-5", ctx=9_000, isSidechain=True),
    user("Résumé ? \n\n[corrections : « a » → « b »]\n\n(depuis : PC studio)", origin={"kind": "human"}),
    user([text('<pasted_content id="1">\nlong\npaste\n</pasted_content id="1">\nVoilà'), text(""), {"type": "image", "source": {}},
          text("Second text (from: phone)")]),
    user("Meta", isMeta=True),
    user("<task-notification>done</task-notification>"),
    user("Any text", origin={"kind": "task-notification"}),
    user("<system-reminder>hidden</system-reminder>"),
    user("<12;40;7M"),
    user("From a schedule " + "y" * 500, origin={"kind": "scheduled"}),
    user([text("[Request interrupted by user for tool use]")]),
    user("[event] task finished", origin={"kind": "human"}),
    user("[événement] tâche finie"),
    user("[réunion conclue] r0105-101010-abcd Plan"),
    user("[meeting concluded] without an id"),
    queue("enqueue"), queue("enqueue"), queue("dequeue"), queue("popAll"), queue("remove"), queue("remove"),
    absorbed("Pendant le tour (from: PC a)"),
    absorbed([text("In"), text("blocks")], origin={"kind": "human"}),
    absorbed("[event] absorbed"),
    absorbed("[meeting concluded] r0105-101010-abcd absorbed"),
    absorbed("<task-notification>absorbed</task-notification>", origin={"kind": "task-notification"}),
    absorbed("<system-reminder>absorbed</system-reminder>"),
    absorbed("Not a prompt", commandMode="bash"),
    {"type": "attachment", "attachment": {"type": "file"}},
    {"type": "attachment", "attachment": "text"},
    absorbed("[session cleanup] absorbed instruction"),
    reply(text("silenced"), use("t8", RUN, project="site", prompt="Still a card"), ctx=60_000, mid="m4", stop="tool_use"),
    user("Me again"),
    reply(text("Heard"), ctx=61_000, mid="m5"),
    user("[nettoyage de session] Écris la note"),
    reply(text("prêt"), ctx=62_000, mid="m6"),
    user("This session is being continued from a previous conversation that ran out"),
    user([text("Summary")], isCompactSummary=True),
    reply(text("After the compaction"), ctx=20_000, mid="m7"),
    reply(text("Next"), ctx=21_000, mid="m8"),
    reply(text("No tokens"), ctx=0, mid="m9"),
    # malformed: skipped, what was read before the fault stays
    "", "not json", "[1, 2]", "3", '{"type": "user", "cut',
    user(None), user(["text"]), {"type": "user", "message": "text"}, {"type": "user"}, {"type": "assistant", "message": None},
    user([text("first"), text(None)]),
    reply(use("t9", RUN, project="site", prompt="Refused below"), use("t11", RUN, project="site", prompt="Unanswered")),
    {**result("t9", "Permission denied", text("lost")), "origin": "text"},
    reply(text("Between")),
    result("t9", "Task 0105-100400-eeee started", {"type": "tool_result", "tool_use_id": "t11", "content": [text(None)]}),
    reply(text("kept"), "text", text("lost"), ctx=22_000, mid="m10"),
    {"type": "assistant", "message": {"role": "assistant", "model": "claude-opus-5-6", "content": "text", "stop_reason": "end_turn"}},
    {"type": "assistant", "message": {"content": None}, "timestamp": None},
    reply(use("t10", RUN, prompt=["list"]), stop="end_turn"),
    user("Last word"),
]


def raw(entries, day=5):
    out = []
    for i, d in enumerate(entries):
        if not isinstance(d, str):
            stamp = {"uuid": f"u{day}-{i}", "timestamp": f"2026-01-{day:02}T10:{i // 60:02}:{i % 60:02}.000Z"}
            d = json.dumps({**stamp, **d}, ensure_ascii=False)
        out.append(d.encode("utf-8") + b"\n")
    return out


def state(t):
    """Everything the reader holds, except its lock and its files."""
    d = {k: v for k, v in vars(t).items() if k not in ("lock", "path", "known", "offset", "items", "tasks_by_tool")}
    at = {id(x): i for i, x in enumerate(t.items)}
    return {**d, "tools": {k: at.get(id(v)) for k, v in t.tasks_by_tool.items()}, "items": t.items}


class Base(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(prefix="transcript-test-")
        cls.addClassCleanup(tmp.cleanup)
        cls.dir = Path(tmp.name) / "transcripts"
        cls.dir.mkdir()
        try:
            cls.app = tn.load_app(Path(tmp.name))
        except Exception as e:  # noqa: BLE001
            raise unittest.SkipTest(f"web/app.py cannot be imported: {e}")

    def setUp(self):
        for p in self.dir.glob("*.jsonl"):
            p.unlink()
        self.err = io.StringIO()  # line printed at each new B
        quiet = contextlib.redirect_stderr(self.err)
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def put(self, name, data, at=None):
        with (self.dir / name).open("ab") as f:
            f.write(data)
        if at:
            os.utime(self.dir / name, (at, at))

    def read(self, pieces, name="s1.jsonl"):
        """The file written piece by piece, read after each one."""
        t = self.app.Transcript()
        for p in pieces:
            self.put(name, p)
            t.refresh()
        (self.dir / name).unlink()
        return state(t)


def cut(data, size):
    return [data[i:i + size] for i in range(0, len(data), size)]


class TestReading(Base):
    def steps(self):
        """State after each line: what changed only, the items as they are at the end."""
        t, rows, last = self.app.Transcript(), [], {}
        for line in raw(TALK):
            self.put("s1.jsonl", line)
            t.refresh()
            now = json.loads(json.dumps(state(t)))
            now["items"] = len(now["items"])
            now["starts"] = self.err.getvalue().count("B = ")
            rows.append({k: v for k, v in now.items() if k not in last or last[k] != v})
            last = now
        return {"steps": rows, "items": json.loads(json.dumps(t.items))}

    def texts(self):
        a = self.app
        models = ["Set model to X", None, 3, "<local-command-stdout>Set model to `Haiku 5` now", "<local-command-stdout> Set model to Fable 5.2",
                  "<local-command-stdout>Set model to \x1b[1mclaude-opus-5-6[1m]\x1b[22m", "<local-command-stdout>Set model to ?"]
        kinds = [("hello", None), ("hello", "human"), ("hello", "peer"), ("hello", "task-notification"), ("<command-name>", None),
                 ("[Request interrupted by user]", "peer"), ("Caveat: The messages below were generated by", None), ("<1;2;3m", None)]
        hidden = ["none", "a <!-- suggestion: one --> b <!-- SUGGESTION : two  words -->", "<!-- suggestion: " + "z" * 1200 + " -->",
                  "a <!-- say: hello\nyou --> b", "<!-- say id-1, id_2 : " + "z" * 400 + " -->", "<!-- say -->", "<!-- say : -->"]
        shown = ["plain ", 'x<pasted_content id="a">y</pasted_content id="a">z', "a (depuis : PC (1))", "a (from: PC 1)\n",
                 'a [corrections: "x" → "y"] (from: PC 1)', 'a (from: PC 1) [corrections: "x" → "y"]', a.guard.mark("say B now", ["B"])]
        flat = ["s", None, 3, [text("a"), "b", {"type": "image"}, text("c")], []]
        return {"model_set": [a.model_set(x) for x in models], "tech_kind": [a.tech_kind(*x) for x in kinds],
                "split_suggestion": [list(a.split_suggestion(x)) for x in hidden], "split_say": [list(a.split_say(x)) for x in hidden],
                "unpaste": [a.unpaste(x) for x in shown], "_flatten": [a._flatten(x) for x in flat],
                "mid_turn_prompt": [a.mid_turn_prompt(x) for x in (*[d for d in TALK if isinstance(d, dict) and d.get("type") == "attachment"], {})],
                "same_message": [a.same_message(x, "a") for x in ("a", " a\n(from: PC 1)", "b")]}

    def test_frozen(self):
        got = {**self.steps(), "texts": self.texts()}
        if os.environ.get("MAESTRO_TEST_WRITE"):
            rows = ",\n".join("  " + json.dumps(r, ensure_ascii=False) for r in got["steps"])
            items = ",\n".join("  " + json.dumps(r, ensure_ascii=False) for r in got["items"])
            words = ",\n".join(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in got["texts"].items())
            TABLE.write_text(f'{{"steps": [\n{rows}],\n"items": [\n{items}],\n"texts": {{\n{words}}}}}\n', encoding="utf-8")
        want = json.loads(TABLE.read_text(encoding="utf-8"))
        self.assertEqual(len(got["steps"]), len(want["steps"]))
        for i, (a, b) in enumerate(zip(got["steps"], want["steps"])):
            self.assertEqual(a, b, f"after line {i}: {TALK[i]}")
        self.assertEqual(got["items"], want["items"])
        self.assertEqual(got["texts"], want["texts"])

    def test_in_pieces(self):
        """At once, line by line, or cut anywhere."""
        rows = raw(TALK)
        data = b"".join(rows)
        whole = self.read([data])
        self.assertEqual(whole["items"], json.loads(TABLE.read_text(encoding="utf-8"))["items"])
        self.assertEqual(self.read(rows), whole)
        face = data.index("😀".encode())
        self.assertEqual(self.read([data[:face + 2], data[face + 2:]]), whole)
        for size in (1, 7, 100, 4096):
            self.assertEqual(self.read(cut(data, size)), whole, f"pieces of {size} bytes")

    def test_long_conversation(self):
        """More lines than the desk keeps: the same ones are shown."""
        data = b"".join(raw([user(f"message {i}") for i in range(700)]))
        got = []
        for pieces in ([data], cut(data, 5000)):
            t = self.app.Transcript()
            for p in pieces:
                self.put("s1.jsonl", p)
                t.refresh()
            got.append(t.snapshot()["items"])
            self.assertLessEqual(len(t.items), 240)
            (self.dir / "s1.jsonl").unlink()
        self.assertEqual([x["text"] for x in got[0]], [f"message {i}" for i in range(580, 700)])
        self.assertEqual(got[0], got[1])

    def test_file_shortened(self):
        """A file shorter than what was read is read again from its start."""
        t = self.app.Transcript()
        self.put("s1.jsonl", b"".join(raw(TALK)))
        t.refresh()
        (self.dir / "s1.jsonl").write_bytes(raw([user("only one")])[0])
        t.refresh()
        self.assertEqual([x["text"] for x in t.items], ["only one"])
        self.assertIsNone(t.base)


BAD = b'{"type": "user", "message": {"content": "cut \xff\xfe"}}\n'


class TestDamaged(Base):
    """Bytes that are not UTF-8 in the file (power cut, disk): the line is skipped and reported, the rest is read."""

    def words(self, t):
        return [x.get("text", x["k"]) for x in t.items]

    def test_line_between_two_good_ones(self):
        good = raw([user("before"), user("after"), user("later")])
        t = self.app.Transcript()
        self.put("s1.jsonl", good[0] + BAD + b"\0" * 64 + b"\n" + good[1])
        for _ in range(3):
            t.refresh()
        self.assertEqual(self.words(t), ["before", "after"])
        log = self.err.getvalue()
        self.assertEqual(log.count("s1.jsonl"), 1, "reported once")
        self.assertIn(str(len(good[0])), log)
        self.assertNotIn("cut", log, "never the content")
        self.put("s1.jsonl", good[2])
        t.refresh()
        self.assertEqual(self.words(t), ["before", "after", "later"])
        again = self.app.Transcript()  # desk restarted
        self.assertEqual([x["text"] for x in again.snapshot()["items"]], ["before", "after", "later"])

    def test_value_that_is_not_a_number(self):
        odd = reply(text("odd"), ctx=1000)
        for bad in ("many", float("inf")):
            odd["message"]["usage"]["input_tokens"] = bad
            self.assertEqual([x["text"] for x in self.read([b"".join(raw([user("before"), odd, user("after")]))])["items"]],
                             ["before", "after"])

    def test_previous_session(self):
        self.put("session-0.jsonl", raw([user("old")])[0] + BAD, 1_700_000_000)
        self.put("session-1.jsonl", b'{"type": "derived-from", "sessions": "\xff"}\n' + raw([user("new")])[0], 1_700_000_001)
        self.assertIsNone(self.app.derived_from(self.dir / "session-1.jsonl"))
        t = self.app.Transcript()
        t.refresh()
        self.assertEqual(self.words(t), ["new"])
        (self.dir / "session-1.jsonl").write_bytes(b"".join(raw([TestSessions.born(None, "session-0")[0], user("new")])))
        t = self.app.Transcript()
        t.refresh()
        self.assertEqual(self.words(t), ["old", "session", "new"])

    def test_message_seen_to_arrive(self):
        self.put("s1.jsonl", BAD + raw([user("hello")])[0])
        path = self.dir / "s1.jsonl"
        self.assertTrue(self.app.received(path, 0, "hello"))
        self.assertFalse(self.app.received(path, 0, "other"))

    def test_quota_of_a_task(self):
        """Same fault in the output of a task: the card of the PC keeps its quota."""
        scan, d = self.app.QuotaScan(), self.app.dispatch
        folder = d.TASKS / "0105-100000-aaaa"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "out.json").write_bytes(b'{"type": "rate_limit_event", "x": "\xff"}\n{"type": "rate_limit_event"}\n')
        with mock.patch.object(d, "quota_of", lambda e: {"five_hour": 1}):
            got = scan.latest([{"id": folder.name, "machine": "pc-a"}])
        self.assertEqual(got["pc-a"]["five_hour"], 1)


class TestSessions(Base):
    """/clear: one file per session, each names the one it leaves."""

    def born(self, old):
        return [json.dumps({"type": "derived-from", "sessions": [{"id": "other-000", "via": "fork"}, {"id": old, "via": "clear"}]})]

    def files(self, n):
        out, old = [], None
        for i in range(n):
            name = f"session-{i}"
            out.append((name + ".jsonl", b"".join(raw([*(self.born(old) if old else []), user(f"hello {i}"),
                                                       reply(text(f"answer {i}"), ctx=40_000 + i)], day=i + 1))))
            old = name
        return out

    def plain(self, t):
        """The line between two sessions carries the time of the switch: the file's at startup, now when followed live."""
        got = state(t)
        got["items"] = [{"k": "session"} if x["k"] == "session" else x for x in got["items"]]
        return got

    def test_started_after_or_followed_live(self):
        files, base = self.files(4), time.time() - 1000
        live = self.app.Transcript()
        for i, (name, data) in enumerate(files):
            for piece in cut(data, 50):
                self.put(name, piece, base + i)
                live.refresh()
        started = self.app.Transcript()
        started.refresh()
        self.assertEqual(self.plain(started), self.plain(live))
        self.assertEqual([x.get("text", x["k"]) for x in started.items],
                         ["hello 0", "answer 0", "session", "hello 1", "answer 1", "session", "hello 2", "answer 2", "session",
                          "hello 3", "answer 3"])
        self.assertEqual((started.base, started.calls, started.path.name), (40_003, 1, "session-3.jsonl"))

    def test_history_stops_at_three_sessions(self):
        for i, (name, data) in enumerate(self.files(6)):
            self.put(name, data, 1_700_000_000 + i)
        t = self.app.Transcript()
        t.refresh()
        self.assertEqual(t.items[0]["text"], "hello 2")
        self.assertEqual([x["ts"] for x in t.items if x["k"] == "session"], [f"2023-11-14T22:13:{22 + i}+00:00" for i in range(3)])

    def test_empty_session_leaves_one_line(self):
        t = self.app.Transcript()
        self.assertIsNone(t.refresh())
        self.assertEqual((t.path, t.items), (None, []))
        for i, data in enumerate((raw([user("a")])[0], b"\n", raw([user("b")])[0])):
            self.put(f"s{i}.jsonl", data, 1_700_000_000 + i)
            t.refresh()
        self.assertEqual([x.get("text", x["k"]) for x in t.items], ["a", "session", "b"])

    def test_derived_from(self):
        (name, first), (_, second) = self.files(2)
        self.put("new.jsonl", second)
        new = self.dir / "new.jsonl"
        self.assertIsNone(self.app.derived_from(new), "the session it leaves has no file")
        self.put(name, first)
        self.assertEqual(self.app.derived_from(new), self.dir / name)
        self.assertIsNone(self.app.derived_from(self.dir / name))
        self.assertIsNone(self.app.derived_from(self.dir / "absent.jsonl"))
        self.put("bad.jsonl", b'{"derived-from"\n')
        self.assertIsNone(self.app.derived_from(self.dir / "bad.jsonl"))
        self.put("late.jsonl", b"\n" * 40 + second)
        self.assertIsNone(self.app.derived_from(self.dir / "late.jsonl"), "looked for in the first 40 lines only")


class TestSnapshot(Base):
    def test_busy_and_queue(self):
        """What depends on the clock: a turn without a line for 10 min, a count of the queue older than 10 min."""
        self.put("s1.jsonl", b"".join(raw([user("hello"), queue("enqueue"), {**queue("enqueue"), "timestamp": tn.iso(5)}])))
        t = self.app.Transcript()
        got = t.snapshot()
        self.assertEqual((got["busy"], got["queued"]), (True, 2))
        old = time.time() - 700
        os.utime(self.dir / "s1.jsonl", (old, old))
        self.assertFalse(t.snapshot()["busy"])
        self.put("s1.jsonl", raw([{**queue("enqueue"), "timestamp": tn.iso(700)}])[0])
        got = t.snapshot()
        self.assertEqual((got["busy"], got["queued"], t.queued), (True, 0, 3))
        self.assertEqual(sorted(got), ["base", "busy", "calls", "context", "handoff_at", "items", "last_human", "last_prompt", "last_user",
                                       "model", "model_ts", "queued", "rc_url", "turn_end"])

    def test_iso_age(self):
        self.assertAlmostEqual(self.app.iso_age(tn.iso(100)), 100, delta=5)
        self.assertEqual([self.app.iso_age(x) for x in (None, "", "yesterday")], [None] * 3)


if __name__ == "__main__":
    unittest.main()
