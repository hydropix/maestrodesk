"""Memory of the desk service: growing files read one line at a time (web/lines.py: journal, conversation, quotas), and the
record web-memory.jsonl (web/memlog.py). Made-up data in a temporary folder, no browser.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_web_memory"""
import importlib.util
import json
import os
import sys
import tempfile
import tracemalloc
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))
import lines  # noqa: E402
import memlog  # noqa: E402

TMP = tempfile.TemporaryDirectory(prefix="web-memory-")
T = Path(TMP.name)
os.environ.update(DISPATCH_HOME=str(T / "dispatch"), DISPATCH_CODE=str(ROOT / "dispatch"), MAESTRO_TRANSCRIPTS=str(T / "transcripts"),
                  MAESTRO_OPEN_LOOPS=str(T / "open-loops.json"), MAESTRO_DEPLOY_ROOT=str(T / "root"), MAESTRO_JOURNALD="off")
try:
    spec = importlib.util.spec_from_file_location("app_web_memory_test", ROOT / "web" / "app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
except ImportError as e:  # mcp absent outside the dispatch venv
    app, SKIP = None, str(e)
else:
    SKIP = ""
STATUS = "Name:\tpython\nRssAnon:\t  4096 kB\nRssFile:\t  1024 kB\nThreads:\t7\n"
AT = "2026-01-05T10:00:00.000Z"


class TestLines(unittest.TestCase):
    def test_line_being_written_waits(self):
        p = T / "a.jsonl"
        p.write_bytes(b"one\ntwo\nthr")
        r = lines.Lines(p)
        self.assertEqual((list(r), r.offset), ([b"one", b"two"], 8))
        with p.open("ab") as f:
            f.write(b"ee\n\nfour")
        r = lines.Lines(p, r.offset)
        self.assertEqual((list(r), r.offset), ([b"three", b""], 15))
        self.assertEqual(list(lines.Lines(p, 15)), [])

    def test_offset_right_after_each_line(self):
        p = T / "b.jsonl"
        p.write_bytes(b"a\nbb\nccc\n")
        r = lines.Lines(p)
        self.assertEqual([r.offset for _ in r], [2, 5, 9])


@unittest.skipIf(app is None, SKIP)
class TestPeak(unittest.TestCase):
    """What a reading holds at its highest must not depend on the size of the file (it was 2 to 3 times that size)."""
    SIZE = 24 << 20
    MAX = 4 << 20

    @classmethod
    def setUpClass(cls):
        cls.dir = T / "transcripts"
        cls.dir.mkdir(exist_ok=True)
        cls.file = cls.dir / "s1.jsonl"
        noise = json.dumps({"type": "user", "timestamp": AT, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t", "content": "x" * 4000}]}}, separators=(",", ":")) + "\n"
        with cls.file.open("w") as f:
            f.write(json.dumps({"type": "user", "uuid": "u1", "timestamp": AT, "message": {"role": "user", "content": "first"}}) + "\n")
            for _ in range(cls.SIZE // len(noise)):
                f.write(noise)
            f.write(json.dumps({"type": "user", "uuid": "u2", "timestamp": AT, "message": {"role": "user", "content": "last"}}) + "\n")

    def peak(self, fn):
        tracemalloc.start()
        try:
            res = fn()
            return res, tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()

    def test_journal(self):
        j = app.journal.Journal(app.dispatch, app.task_title, app.journal_director, T / "none.json", self.dir, journald=False)
        ev, peak = self.peak(j.messages)
        self.assertEqual([e["t"] for e in ev], ["first", "last"])
        self.assertLess(peak, self.MAX)

    def test_conversation(self):
        t = app.Transcript()
        end, peak = self.peak(lambda: t._ingest(self.file))
        self.assertEqual(end, self.file.stat().st_size)
        self.assertEqual([i["text"] for i in t.items if i["k"] == "user"], ["first", "last"])
        self.assertLess(peak, self.MAX)

    def test_quota(self):
        d = app.dispatch.TASKS / "0105-100000-aaaa"
        d.mkdir(parents=True, exist_ok=True)
        (d / "out.json").write_bytes(self.file.read_bytes() + b'{"type":"rate_limit_event"')  # last line being written
        scan = app.QuotaScan()
        _, peak = self.peak(lambda: scan.latest([{"id": d.name, "machine": "pc1"}]))
        self.assertEqual(scan.seen[d.name][0], self.file.stat().st_size)
        self.assertLess(peak, self.MAX)

    def test_probes_read_without_building(self):
        before = app._JOURNAL["obj"]
        got = {k: fn() for k, fn in app.memory_probes().items()}
        self.assertTrue(all(isinstance(v, int) for v in got.values()), got)
        self.assertIs(app._JOURNAL["obj"], before)
        app.journal_obj().get()
        self.assertEqual(app.memory_probes()["journal_messages"](), 2)


class TestRecord(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="memlog-")
        self.addCleanup(tmp.cleanup)
        self.t = Path(tmp.name)
        self.status = self.t / "status"
        self.status.write_text(STATUS)

    def make(self, probes=None, keep=5):
        return memlog.Recorder.beside([self.t / "web" / "layout.json", self.t / "files" / "layout.json"], probes or {},
                                      status_path=self.status, keep=keep)

    def rows(self, folder="web"):
        return [json.loads(x) for x in (self.t / folder / memlog.NAME).read_text().splitlines()]

    def test_line(self):
        def broken():
            raise RuntimeError("dictionary changed size during iteration")
        self.assertTrue(self.make({"a": lambda: 3, "b": broken}).record())
        row = self.rows()[0]
        self.assertEqual((row["anon_kb"], row["file_kb"], row["threads"], row["caches"]), (4096, 1024, 7, {"a": 3, "b": None}))
        self.assertGreater(row["blocks"], 0)

    def test_bounded_and_kept_across_restarts(self):
        for i in range(4):
            self.make({"i": lambda i=i: i}).record()
        r = self.make({"i": lambda: 9})
        for _ in range(3):
            r.record()
        self.assertEqual([x["caches"]["i"] for x in self.rows()], [2, 3, 9, 9, 9])
        self.assertEqual([p.name for p in (self.t / "web").iterdir()], [memlog.NAME])  # no temporary file left

    def test_fallback_folder(self):
        (self.t / "web").write_text("not a folder")
        self.assertTrue(self.make().record())
        self.assertEqual(len(self.rows("files")), 1)

    def test_nothing_outside_linux(self):
        for text in (None, "Name:\tpython\n"):
            self.status.unlink(missing_ok=True)
            if text:
                self.status.write_text(text)
            r = self.make()
            self.assertIsNone(r.start())
            self.assertFalse(r.record())
        self.assertFalse((self.t / "web").exists())


if __name__ == "__main__":
    unittest.main()
