"""Injected messages between two versions of the engine: while an update is put in place, the old maestro-events and the
new core.py (or the reverse) write the same task folders. tests/slips_written.json holds the files written by the code
from before dispatch/slips.py (2026-12-30): this version reads them and relaunches every unread message once (none lost,
none sent twice), and writes the very same bytes, which the old version therefore reads too.
After a wanted change of format, write them again and read the diff:
MAESTRO_TEST_WRITE=1 python3 -m unittest tests.test_slips_versions"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib.util
import json
import tempfile
import time
import types
import unittest
import uuid
from pathlib import Path
from unittest import mock

from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
WRITTEN = ROOT / "tests" / "slips_written.json"
TMP = tempfile.TemporaryDirectory(prefix="slips-versions-")
HOME = Path(TMP.name).resolve()
os.environ.update(DISPATCH_HOME=str(HOME / "dispatch"), MAESTRO_OPEN_LOOPS=str(HOME / "loops.json"),
                  MAESTRO_INSTANCE=str(HOME / "none"), MAESTRO_LANG="en", TZ="UTC")
time.tzset()
spec = importlib.util.spec_from_file_location("core_slips_versions", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
follow_parts(core)
AT = 1_800_000_000.5  # every message, every relaunch
FILES = ("inbox.jsonl", "after.jsonl", "slips.jsonl", "slips_sent.json")
OVER = '{"type":"result","is_error":false,"duration_api_ms":1,"num_turns":1,"result":"Done."}\n'
# task: (mailbox open, messages, lines read by claude, messages already relaunched)
CASES = {
    "mailbox": (True, [("read in time", {}), ("never read é", {"relay": True}), ("nor this\none", {"desk": True, "by": "desk"})], 2, 0),
    "older_task": (False, [("for later", {"relay": True}), ("and this", {})], 0, 0),
    "partly_sent": (True, [("sent before", {}), ("still to send", {})], 1, 1),
    "all_sent": (False, [("sent before", {})], 0, 1),
    "reminder": (True, [("dispatch's own", {"live_only": True, "by": "dispatch"})], 1, 0),
}
STATES = {"mailbox": ["read", "late", "late"], "older_task": ["late", "late"], "partly_sent": ["sent", "late"],
          "all_sent": ["sent"], "reminder": ["dropped"]}


class Versions(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        core.CONFIG.write_text(json.dumps({"machines": {"pc": {"host": "pc-alias", "shell": "posix"}},
                                           "projects": {"p": {"machine": "pc", "path": "/p"}}}), encoding="utf-8")
        self.launched, self.n, self.id = [], 0, 0
        for obj, name, fake in (
                (time, "time", lambda: AT), (uuid, "uuid4", lambda: types.SimpleNamespace(hex=f"{self.id:08x}" + "0" * 24)),
                (core, "launch", self.launch),
                # short texts: rewording prompts/worker/ does not touch the files frozen here
                (core, "_P", lambda name, **kw: f"<{name}>"), (core, "SLIP_LATE", "<late>\n\n"),
                (core, "SLIP_WRAP", "[{by}, {at}] {text}"), (core, "SLIP_WRAP_USER", "[user, {by}, {at}] {text}")):
            p = mock.patch.object(obj, name, fake)
            p.start()
            self.addCleanup(p.stop)

    def launch(self, project, prompt, **kw):
        self.launched.append((kw["resume_session"], prompt))
        return {"task_id": f"1230-000000-{len(self.launched):04x}", "machine": "pc"}

    def task(self, name):
        """Folder of a running task that has received no message yet."""
        self.n += 1
        d = core.TASKS / f"1230-{self.n:06d}-{self._testMethodName[-4:]}"
        d.mkdir(parents=True)
        (d / "out.json").write_text('{"type":"system","subtype":"init"}\n', encoding="utf-8")
        core.write_meta(d, {"task_id": d.name, "project": "p", "machine": "pc", "session_id": f"s-{d.name}", "parent": None,
                            "pid": os.getpid(), "started": "2027-01-15 08:00:00", "prompt_preview": "x", "seen": False})
        if CASES[name][0]:
            (d / "inbox.jsonl").write_text(core._inbox_line("the task"), encoding="utf-8")
        return d

    def finish(self, d, name):
        n_read = CASES[name][2]
        if n_read:
            (d / "inbox.read").write_text(f"{int(AT)}\n" * n_read, encoding="utf-8")
        (d / "out.json").write_text(OVER, encoding="utf-8")
        (d / "exit").write_text("0", encoding="utf-8")

    def files(self, d):
        return {f: (d / f).read_text(encoding="utf-8").replace(d.name, "<ID>") for f in FILES if (d / f).exists()}

    def write(self, name):
        """The messages of a case, written by this version: (folder, files)."""
        d = self.task(name)
        for text, kw in CASES[name][1]:
            self.id += 1
            core.slip(d.name, text, **kw)
        sent = [json.loads(x)["id"] for x in (d / "slips.jsonl").read_text(encoding="utf-8").splitlines()][:CASES[name][3]]
        if sent:
            core._mark_sent(d, sent, "1229-000000-aaaa")
        return d, self.files(d)

    def flush(self, d, name):
        """End of the task, then its relaunch: (prompts sent, slips_sent.json)."""
        self.finish(d, name)
        self.launched.clear()
        core.slip_flush(d.name)
        self.assertLessEqual({s for s, _ in self.launched}, {f"s-{d.name}"})
        return {"prompts": [p for _, p in self.launched], "sent": self.files(d).get("slips_sent.json")}

    @classmethod
    def expected(cls):
        return json.loads(WRITTEN.read_text(encoding="utf-8"))

    def test_1_same_files_same_relaunch(self):
        """Same calls as the version before: same bytes in each file, same relaunch prompt, same marks."""
        got = {}
        for name in CASES:
            d, files = self.write(name)
            got[name] = {"files": files, "relaunch": self.flush(d, name)}
        if os.environ.get("MAESTRO_TEST_WRITE"):
            WRITTEN.write_text(json.dumps(got, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        self.assertEqual(got, self.expected())

    def test_2_written_by_the_old_version(self):
        """Nothing lost, nothing sent twice, even when the pass comes back."""
        for name, want in self.expected().items():
            with self.subTest(name):
                d = self.task(name)
                for f, text in want["files"].items():
                    (d / f).write_text(text.replace("<ID>", d.name), encoding="utf-8")
                self.finish(d, name)
                slips = core.slips_of(d)
                self.assertEqual([s["state"] for s in slips], STATES[name])
                late = [s["text"] for s in slips if s["state"] == "late"]
                self.assertEqual([s["text"] for s in core.late_slips(d)], late)
                self.assertEqual(self.flush(d, name), want["relaunch"])
                self.assertEqual(len(self.launched), 1 if late else 0)
                sent = "".join(p for _, p in self.launched)
                for text, _ in CASES[name][1]:
                    self.assertEqual(sent.count(text), 1 if text in late else 0, text)
                self.assertEqual(core.late_slips(d), [])
                self.assertIsNone(core.slip_flush(d.name))
                self.assertEqual(len(self.launched), 1 if late else 0)

    def test_3_old_version_starts_new_version_goes_on(self):
        """Mailbox opened by the old version, one more message from this one: numbered after the others, none lost."""
        d = self.task("mailbox")
        for f, text in self.expected()["mailbox"]["files"].items():
            (d / f).write_text(text.replace("<ID>", d.name), encoding="utf-8")
        self.id = 99
        core.slip(d.name, "from the new version")
        self.assertEqual([s["n"] for s in core.slips_of(d)], [2, 3, 4, 5])
        self.assertEqual(len((d / "inbox.jsonl").read_text(encoding="utf-8").splitlines()), 5)
        (prompt,) = self.flush(d, "mailbox")["prompts"]
        self.assertEqual([prompt.count(t) for t in ("read in time", "never read é", "nor this\none", "from the new version")],
                         [0, 1, 1, 1])

    def test_4_read_noted_only_in_the_output(self):
        """Launcher killed before it noted the read: out.json says that claude read the message, it is not sent again."""
        d, _ = self.write("mailbox")
        self.finish(d, "mailbox")
        with (d / "out.json").open("a", encoding="utf-8") as f:
            f.write('{"type":"user","isReplay":true}\n' * 4)
        self.assertEqual([s["state"] for s in core.slips_of(d)], ["read"] * 3)
        self.assertIsNone(core.slip_flush(d.name))
        self.assertEqual(self.launched, [])

    def test_5_session_already_running_again(self):
        """The unread messages go into the mailbox of the follow-up already running, once; nothing is launched."""
        d, _ = self.write("partly_sent")
        self.finish(d, "partly_sent")
        new = self.task("mailbox")
        core.write_meta(new, {**core.read_meta(new), "session_id": f"s-{d.name}", "parent": d.name})
        self.id = 50
        self.assertTrue(core.slip_flush(d.name))
        self.assertIsNone(core.slip_flush(d.name))
        self.assertEqual(self.launched, [])
        _, line = (new / "inbox.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual((line.count("still to send"), line.count("sent before")), (1, 0))
        self.assertEqual([s.get("sent_to") for s in core.slips_of(d)], ["1229-000000-aaaa", new.name])


if __name__ == "__main__":
    unittest.main()
