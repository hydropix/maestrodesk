"""FILE: / FICHIER: lines of a decision card in a report (docs/decision-card.md#lines-of-a-report): dispatch/filepaths.py,
web/files.py extract, core.question_of; the plain lines are read as before.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_decision_lines"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "web"), str(HERE.parent / "dispatch")]
import lang_fr  # noqa: E402,F401
import filepaths  # noqa: E402

try:
    import core  # noqa: E402  (fcntl: Linux)
    import files  # noqa: E402
except ImportError:
    core = files = None


class Lines(unittest.TestCase):
    def read(self, text):
        return [(x.role, x.letters, x.raw, x.caption) for x in filepaths.lines(text)]

    def test_forms(self):
        for word, board, before, after in (("FICHIER", "planche", "avant", "après"), ("FILE", "board", "before", "after"), ("FICHIER", "Planche", "Avant", "apres")):
            self.assertEqual(self.read(f"{word} A: C:\\out\\a one.png | day\n- **{word} B:** /b.mp4\n{word} {board} CAB : /p.png\n{word} {before}: out/x.png\n"
                                       f"{word} {after}: `/y.png`\n{word}: /z.pdf | the plan\n{word}: /w.png"),
                             [("option", "A", "C:\\out\\a one.png", "day"), ("option", "B", "/b.mp4", ""), ("board", "CAB", "/p.png", ""),
                              ("before", "", "out/x.png", ""), ("after", "", "`/y.png`", ""), ("file", "", "/z.pdf", "the plan"), ("file", "", "/w.png", "")])

    def test_capitals_only_and_no_example(self):
        self.assertEqual(self.read("Fichier A: /a.png\nfile A: /a.png\nFILE a: /a.png\nFILE Z: /a.png\nFILES A: /a.png"), [])
        self.assertEqual(self.read("```\nFILE A: /a.png\n```\nFILE B: /b.png"), [("option", "B", "/b.png", "")])
        self.assertEqual(self.read("Fichier : /a.png"), [("file", "", "/a.png", "")])  # as always

    def test_rewrite(self):
        text = "FILE A: out/a.png | day\r\nFILE: out/b.png\nFILE: out/c.png | plan"
        self.assertEqual(filepaths.rewrite(text, {"out/a.png": "/p/out/a.png", "out/c.png": "/p/c.png"}),
                         "FILE A: /p/out/a.png | day\r\nFILE: out/b.png\nFILE: /p/c.png | plan")

    def test_question_with_files_between_the_options(self):
        if not core:
            self.skipTest("not Linux")
        want = "Which?\nA : x\nB : y"
        self.assertEqual(core.question_of("QUESTION: Which?\nA : x\nFILE A: /a.png\nB : y\nFILE B: /b.png\nSubagents: none"), want)
        self.assertEqual(core.question_of("QUESTION: Which?\nA : x\nB : y\nFILE: /a.png\nC : no"), want)
        self.assertTrue(core.TRAILER.match("FICHIER planche ABC: /a.png"))
        self.assertTrue(core.TRAILER.match("FILE A: /a.png"))
        self.assertFalse(core.TRAILER.match("File of the day: x"))


@unittest.skipUnless(files, "not Linux")
class Extract(unittest.TestCase):
    def paths(self, *a, **k):
        return [x["path"] for x in files.extract(*a, **k)]

    def test_older_reports_unchanged(self):
        """Frozen: the index of a file is its address (copies, boxes)."""
        text = "Seen `C:\\s\\shot.png`.\nFILE: C:\\b.pdf\nFICHIER : out\\c.png\n- **FICHIER:** `D:\\d e.md` (2 Mo)\nOPEN: /o.md"
        self.assertEqual(files.extract(text, opens=True, fixed={"out\\c.png": "C:\\p\\out\\c.png"}), [
            {"n": 0, "path": "C:\\b.pdf", "name": "b.pdf", "ext": "pdf", "kind": "pdf"},
            {"n": 1, "path": "D:\\d e.md", "name": "d e.md", "ext": "md", "kind": "other"},
            {"n": 2, "path": "/o.md", "name": "o.md", "ext": "md", "kind": "other", "open": True},
            {"n": 3, "path": "C:\\s\\shot.png", "name": "shot.png", "ext": "png", "kind": "image"},
            {"n": 4, "path": "C:\\p\\out\\c.png", "name": "c.png", "ext": "png", "kind": "image"}])

    def test_new_lines_after_the_plain_ones(self):
        text = "FILE A: /a.png | day\nFILE: /z.pdf\nFILE B: out/b.png\nFILE: /p.md | plan\nFILE board AB: /a.png"
        self.assertEqual(self.paths(text), ["/z.pdf", "/a.png", "/p.md"])
        self.assertEqual(self.paths(text, fixed={"out/b.png": "/w/out/b.png"}), ["/z.pdf", "/a.png", "/p.md", "/w/out/b.png"])


if __name__ == "__main__":
    unittest.main()
