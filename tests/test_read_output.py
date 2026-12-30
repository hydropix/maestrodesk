"""core.read_output on large streams: a running task (out.json of several MB, no `result` yet) must
not be read in full at each call (maestro-events calls it every 15 s; before 2026-12-10, > 120 MB of RAM
per pass). Result identical to the full read. Run: python3 -m unittest tests.test_read_output"""
import importlib.util
import json
import os
import sys
import tempfile
import tracemalloc
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="read-output-test-")
os.environ["DISPATCH_HOME"] = TMP.name
spec = importlib.util.spec_from_file_location("core_read_output", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
stream_out = sys.modules["stream_out"]  # the part of core.py that reads out.json

MB = 1024 * 1024


def ev(**kw):
    return json.dumps(kw, ensure_ascii=False, separators=(",", ":")) + "\n"


def bulk(n_mb):
    """~ n_mb MB of tool lines (accented text: decoded, it would weigh several times its size)."""
    line = ev(type="user", message={"content": [{"type": "tool_result", "content": "é" * 20000}]})
    return line * (n_mb * MB // len(line.encode()))


def result(text):
    return ev(type="result", subtype="success", is_error=False, result=text, session_id="s")


class ReadOutput(unittest.TestCase):
    def setUp(self):
        core._OUT_CACHE.clear()
        self.d = Path(tempfile.mkdtemp(dir=TMP.name))
        self.out = self.d / "out.json"

    def append(self, s):
        with self.out.open("a", encoding="utf-8") as f:
            f.write(s)

    def reads(self):
        """Bytes read by read_output during the next call (_lines_back blocks + fingerprints)."""
        seen = []
        real = stream_out._lines_back

        def spy(f, lo, hi):
            seen.append(hi - lo)
            yield from real(f, lo, hi)
        stream_out._lines_back = spy
        try:
            res = core.read_output(self.d)
        finally:
            stream_out._lines_back = real
        return res, sum(seen)

    def test_big_stream_without_result_not_reread(self):
        self.append(ev(type="system", subtype="init") + bulk(8))
        tracemalloc.start()
        try:
            self.assertIsNone(core.read_output(self.d))  # 1re lecture : tout, mais par blocs
            first_peak = tracemalloc.get_traced_memory()[1]
            tracemalloc.reset_peak()
            for _ in range(5):  # following passes without writes: nothing to reread
                res, n = self.reads()
                self.assertIsNone(res)
                self.assertEqual(n, 0)
            self.append(bulk(1))
            res, n = self.reads()  # only the appended part
            self.assertIsNone(res)
            self.assertLess(n, 1.1 * MB)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(first_peak, 2 * MB)
        self.assertLess(peak, 2 * MB)

    def test_result_then_more_lines_keeps_result(self):
        self.append(bulk(2) + result("premier"))
        self.assertEqual(core.read_output(self.d)["result"], "premier")
        self.append(ev(type="system", subtype="task_started") + bulk(1))  # new turn, no `result` yet
        res, n = self.reads()
        self.assertEqual(res["result"], "premier")
        self.assertLess(n, 1.1 * MB)
        self.append(result("second"))
        self.assertEqual(core.read_output(self.d)["result"], "second")

    def test_unfinished_last_line(self):
        self.append(result("a"))
        line = result("b")
        self.append(line[:20])  # line being written: ignored
        self.assertEqual(core.read_output(self.d)["result"], "a")
        self.append(line[20:].rstrip("\n"))  # complete, without final newline: taken
        self.assertEqual(core.read_output(self.d)["result"], "b")
        self.append("\n" + ev(type="system", subtype="ui_status"))
        self.assertEqual(core.read_output(self.d)["result"], "b")

    def test_rewritten_file_same_inode(self):
        self.append(bulk(1) + result("ancien"))
        self.assertEqual(core.read_output(self.d)["result"], "ancien")
        with self.out.open("r+", encoding="utf-8") as f:  # rewritten in place, longer
            f.truncate(0)
            f.write(ev(type="system", subtype="init") + bulk(2))
        self.assertIsNone(core.read_output(self.d))
        self.out.write_text("")
        self.assertIsNone(core.read_output(self.d))
        self.out.unlink()
        self.assertIsNone(core.read_output(self.d))

    def test_old_single_object_and_fresh_dict(self):
        self.out.write_text(json.dumps({"type": "result", "result": "vieux", "is_error": False}))
        a = core.read_output(self.d)
        a["result"] = "modifié par l'appelant"
        self.assertEqual(core.read_output(self.d)["result"], "vieux")

    def test_matches_full_read(self):
        """Same answer as "last valid `result` line of the file", at each step of an irregular growth."""
        lines = [ev(type="system", subtype="init"), result("r1"), "pas du json\n", bulk(1),
                 '{"type": "result", "result": "espacé"}\n', ev(type="assistant", message={"text": '"type":"result"'}),
                 result("r2"), ev(type="system", subtype="ui_status")]
        data = "".join(lines).encode()

        def expected(b):
            for raw in reversed(b.split(b"\n")):
                try:
                    o = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(o, dict) and o.get("type") == "result":
                    return o
            return None
        cuts = list(range(0, len(data), 997)) + [len(data)]
        with self.out.open("wb") as f:
            prev = 0
            for c in cuts:
                f.write(data[prev:c])
                f.flush()
                prev = c
                self.assertEqual(core.read_output(self.d), expected(data[:c]), c)


if __name__ == "__main__":
    unittest.main()
