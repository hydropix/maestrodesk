"""The Director is no longer named (2026-12-08): task titles and direct messages, old ("Alice", "le directeur") and
new ("le Director") wordings. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_director"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_nettoyage as tn  # noqa: E402  (load_app: fake paths)


class Titres(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        saved = os.environ.get("MAESTRO_USER_ALIASES")
        os.environ["MAESTRO_USER_ALIASES"] = "Alice,directeur"  # older wordings: a first name, the French title
        try:
            cls.app = tn.load_app(Path(cls.tmp.name))
        finally:
            if saved is None:
                os.environ.pop("MAESTRO_USER_ALIASES", None)
            else:
                os.environ["MAESTRO_USER_ALIASES"] = saved

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_etiquette(self):
        for p in ("Demande de Alice : corriger le flou des ombres portées", "Demande du directeur : corriger le flou des ombres portées",
                  "Demande du Director : corriger le flou des ombres portées"):
            self.assertEqual(self.app.guess_title(p), "Corriger le flou des ombres portées", p)

    def test_citation(self):
        for p in ("Alice demande : « ajoute un bouton pour exporter la scène »",
                  "Le directeur demande : « ajoute un bouton pour exporter la scène »",
                  "Le Director demande : « ajoute un bouton pour exporter la scène »"):
            self.assertEqual(self.app.guess_title(p), "Ajoute un bouton pour exporter la scène", p)

    def test_en_anglais(self):
        want = "Add a button to export the scene"
        for p in (f"The Director asks: « {want} »", f"The Director asks, on the phone: « {want}. Then test it. »", f"Request of the Director: {want}."):
            self.assertTrue(self.app.guess_title(p).startswith(want) and "«" not in self.app.guess_title(p), self.app.guess_title(p))
        self.assertEqual(self.app.guess_title("The Director asks: « Fix it »"), "Fix it")

    def test_sous_titres(self):
        """A heading of the prompt is not a sentence of the work; `#` glued to a word is not a heading."""
        self.assertEqual(self.app.guess_title("## Fichiers concernés\n\nCorriger le flou des ombres portées"), "Corriger le flou des ombres portées")
        self.assertEqual(self.app.guess_title("### Work to be done\n« ajoute un bouton pour exporter la scène »"), "Ajoute un bouton pour exporter la scène")
        self.assertEqual(self.app.guess_title("#42 corriger le flou"), "#42 corriger le flou")

    def test_message_direct(self):
        for i, suffix in enumerate((" (message direct de Alice)", " (message direct du directeur)", " (message direct du Director)")):
            d = Path(self.tmp.name) / f"t{i}"
            d.mkdir()
            (d / "prompt.txt").write_text(f"# Ombres portées{suffix}\n\ntu peux regarder ?", encoding="utf-8")
            self.assertEqual(self.app.task_title(d, {"task_id": f"t{i}"}), "Ombres portées", suffix)

    def test_suffixe_actuel(self):
        self.assertEqual(self.app.DIRECT_SUFFIX, " (message direct du Director)")


if __name__ == "__main__":
    unittest.main()
