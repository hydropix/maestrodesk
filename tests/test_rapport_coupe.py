"""task_result without full=True: a long report is cut in its body, never in its QUESTION: block (frictions
2026-12-08: the options A–E were cut off, the Producer relayed the wrong label). Fake data (temporary DISPATCH_HOME).
Run: python3 -m unittest tests.test_rapport_coupe"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="rapport-coupe-test-")
os.environ["DISPATCH_HOME"] = TMP.name
spec = importlib.util.spec_from_file_location("core_rapport_coupe", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)

BODY = "".join(f"Ligne {i} du compte rendu : proposition {i % 5 + 1}, détail.\n" for i in range(200))
QUESTION = ("QUESTION: Quel bord pour la boîte ?\n"
            "A : Bord fin — 1 px\nB : Bord épais — 3 px (recommandé)\nC : Ombre seule\nD : Rien\nE : Double trait")
NOTE = "[… tronqué, full=True pour tout lire]"


class CutReport(unittest.TestCase):
    def test_court_inchange(self):
        text = "Fait.\n\n" + QUESTION
        self.assertEqual(core.cut_report(text), text)

    def test_question_gardee_entiere(self):
        text = BODY + "\n" + QUESTION + "\n\nFICHIER: C:\\out\\bords.png\n"
        self.assertGreater(len(text), core.RESULT_MAX)
        cut = core.cut_report(text)
        self.assertLessEqual(len(cut), core.RESULT_MAX + len(NOTE) + 4)
        self.assertTrue(cut.startswith("Ligne 0 du compte rendu"), cut[:40])
        self.assertTrue(cut.endswith("E : Double trait\n\nFICHIER: C:\\out\\bords.png"), cut[-80:])
        self.assertIn(NOTE, cut)
        self.assertLess(cut.index(NOTE), cut.index("QUESTION:"))
        self.assertEqual(core.question_of(cut), core.question_of(text))  # what the desk and the Producer read

    def test_sans_question(self):
        cut = core.cut_report(BODY)
        self.assertEqual(cut, BODY[:core.RESULT_MAX] + "\n" + NOTE)

    def test_question_dans_un_bloc_de_code_ignoree(self):
        text = BODY + "\n```\nQUESTION: exemple\n```\n" + BODY
        cut = core.cut_report(text)
        self.assertEqual(cut, text[:core.RESULT_MAX] + "\n" + NOTE)

    def test_fin_trop_longue(self):
        """The end after the question is itself huge: only the question and its options."""
        text = BODY + "\n" + QUESTION + "\n\n" + BODY
        cut = core.cut_report(text)
        self.assertIn(QUESTION, cut)
        self.assertLessEqual(len(cut), core.RESULT_MAX + len(NOTE) + 4)
        self.assertEqual(core.question_of(cut), core.question_of(QUESTION))

    def test_task_result(self):
        tid = "1213-190000-abcd"
        d = core.TASKS / tid
        d.mkdir(parents=True)
        core.write_meta(d, {"task_id": tid, "project": "p", "machine": "pc", "session_id": "s", "started": "x",
                            "prompt_preview": "x"})
        text = BODY + "\n" + QUESTION
        (d / "out.json").write_text(json.dumps({"type": "result", "is_error": False, "result": text,
                                                "session_id": "s"}) + "\n", encoding="utf-8")
        (d / "exit").write_text("0")
        out = core.task_result(tid)
        self.assertIn(QUESTION, out)
        self.assertIn(NOTE, out)
        self.assertIn(text, core.task_result(tid, full=True))


if __name__ == "__main__":
    unittest.main()
