"""Dictation corrections (voice/corrections.py): comparison rules, no cap on entries,
cost independent of the list size.
Run: python3 -m unittest discover tests
"""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "voice"))
import corrections  # noqa: E402

DATA = {"corrections": [
    {"de": ["Cloud Code"], "vers": "Claude Code"}, {"de": ["home lab", "Home-Lab"], "vers": "homelab"},
    {"de": ["point net"], "vers": ".NET"}, {"de": ["#hash tag"], "vers": "hashtag"}, {"de": ["c sharp"], "vers": "C#"},
    {"de": ["l'apie"], "vers": "l'API"}, {"de": ["home"], "vers": "maison"}, {"de": "Maestrue", "vers": "Maestro"},
    {"de": 3, "vers": "x"}]}


class Rules(unittest.TestCase):
    def setUp(self):
        self.rules = corrections.compile_rules(DATA)

    def fix(self, text):
        return corrections.apply(text, self.rules)[0]

    def test_cases(self):
        cases = {
            "je lance cloud code": "je lance Claude Code",
            "Cloud Codex reste": "Cloud Codex reste",
            "Home Lab est prêt.": "Homelab est prêt.",
            "sur le home-lab, puis home": "sur le homelab, puis maison",
            "en point net et point  net": "en .NET et .NET",
            "un #Hash-Tag ici, #hash tagué": "un hashtag ici, #hash tagué",
            "c sharp ou C SHARP": "C# ou C#",
            "L'apie et l'apie": "L'API et l'API",
            "Maestrue!": "Maestro!",
            "homes": "homes",
            "": "",
        }
        for src, want in cases.items():
            self.assertEqual(self.fix(src), want, src)

    def test_hits(self):
        self.assertEqual(corrections.apply("cloud code, Cloud-Code et home lab", self.rules)[1],
                         {"Claude Code": 2, "homelab": 1})


class NoCap(unittest.TestCase):
    def test_many_entries(self):
        n = 5000
        data = {"corrections": [{"de": [f"variante{i} mot{i}"], "vers": f"Mot{i}"} for i in range(n)]}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.json"
            p.write_text(json.dumps(data), encoding="utf-8")
            c = corrections.Corrections(p)
            out, hits = c("début variante0 mot0 et variante4999 mot4999 fin")
            self.assertEqual(out, "début Mot0 et Mot4999 fin")   # the last entry applies too
            self.assertEqual(hits, {"Mot0": 1, "Mot4999": 1})
            text = "une phrase ordinaire de dictée avec variante4999 mot4999 au milieu " * 3
            t = time.perf_counter()
            for _ in range(200):
                c(text)
            self.assertLess((time.perf_counter() - t) / 200, 0.005)   # measure: ~20 µs

    def test_size_limit(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "c.json"
            p.write_text(json.dumps(DATA), encoding="utf-8")
            old, corrections.MAX_BYTES = corrections.MAX_BYTES, 10
            try:
                self.assertEqual(corrections.Corrections(p)("cloud code"), ("cloud code", {}))
            finally:
                corrections.MAX_BYTES = old


if __name__ == "__main__":
    unittest.main()
