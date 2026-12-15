"""Instructions reviewed after the official audits (prompt-audit / harness-audit of the claude-api skill, 2026-12-10):
quota and cutoff shown to the Producer account's worker, current time in `tasks`, Producer instructions
without outdated facts, MCP tool descriptions. Fake data (temporary DISPATCH_HOME). Run:
python3 -m unittest discover tests."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util
import os
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="consignes-audit-test-")
os.environ["DISPATCH_HOME"] = TMP.name
spec = importlib.util.spec_from_file_location("core_consignes_audit", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)


class FakeQG:
    @staticmethod
    def states(cfg, producer):
        return {producer: {"account": producer}}

    @staticmethod
    def state_text(st):
        return f"{st['account']} : prudence — 5h 71 %, reset 19:10"

    @staticmethod
    def survival_threshold(cfg, win="5h"):
        v = cfg.get("quota_survival", 95)
        return v if win == "5h" else cfg.get("quota_survival_7d", v)

    @staticmethod
    def _pct(x):
        return f"{round(x)} %"


class QuotaRule(unittest.TestCase):
    CFG = {"maestro_account": "Personal",
           "machines": {"homelab": {"transport": "local"}, "studio": {"account": "Work"}}}

    def setUp(self):
        self._qg = core._quota_guard
        core._quota_guard = lambda: FakeQG

    def tearDown(self):
        core._quota_guard = self._qg

    def test_compte_du_producer(self):
        r = core.quota_rule(self.CFG, "homelab")
        self.assertIn("compte prioritaire du Director (Personal : prudence — 5h 71 %, reset 19:10, au lancement)", r)
        self.assertIn("atteint 95 % ou sa fenêtre de 7 jours 95 %, dispatch coupe la tâche et la relance d'elle-même après le reset", r)

    def test_autre_compte_ou_survie_desactivee(self):
        self.assertEqual(core.quota_rule(self.CFG, "studio"), "")
        self.assertEqual(core.quota_rule({**self.CFG, "quota_survival": 0}, "homelab"), "")

    def test_erreur_jamais_bloquante(self):
        core._quota_guard = lambda: (_ for _ in ()).throw(OSError("illisible"))
        self.assertEqual(core.quota_rule(self.CFG, "homelab"), "")


class Horloge(unittest.TestCase):
    def test_tasks_commence_par_l_heure(self):
        out = core.tasks(only_active=False)
        self.assertRegex(out.splitlines()[0], r"^Maintenant : \d{4}-\d{2}-\d{2} \d{2}:\d{2} \(heure du homelab\)$")


from tests.producer_prompt import HAS_INSTANCE, SKIP_REASON, producer_text  # noqa: E402


@unittest.skipUnless(HAS_INSTANCE, SKIP_REASON)
class InstructionsProducer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.TEXT = producer_text()

    def test_faits_perimes_retires(self):
        for words in ("Reconnect", "Think the strategy through", "Put it in prompts that\nstart servers",
                      "without exception", "(mandatory", "Previously:", "[dictated]"):
            self.assertNotIn(words, self.TEXT)

    def test_atomes_director(self):
        self.assertIsNone(re.search(r"`alice (at|on)\b", self.TEXT))
        self.assertIn("`director at maison|studio|exterieur`", self.TEXT)

    def test_contrat_quota_dans_l_outil(self):
        server = (ROOT / "dispatch" / "server.py").read_text(encoding="utf-8")
        for words in ("INSTEAD OF", "WAITING FOR QUOTA", "REFUSED", "NOT verified", "Now:"):  # i18n/en.json texts
            self.assertIn(words, server)


class PromptsBureau(unittest.TestCase):
    def test_discussions_sans_prenom(self):
        """Desk prompts (prompts/desk/<lang>.md): no first name, no personal detail of an installation."""
        for f in (ROOT / "prompts" / "desk").glob("*.md"):
            text = f.read_text(encoding="utf-8")
            for word in ("Alice", "studio", "jeux vidéo", "video game"):
                self.assertNotIn(word, text, f.name)

    def test_prompts_du_bureau_dans_les_deux_langues(self):
        sys.path.insert(0, str(ROOT / "dispatch"))
        import prompts
        names = ("chat_brief", "ask_system", "ask_default", "aside_system", "aside_full_frame", "aside_default")
        for lg, words in (("en", "English"), ("fr", "français")):
            table = prompts.slots("desk", lg)
            for n in names:
                self.assertTrue(prompts.render(n, "desk", lg).strip(), (lg, n))
            for n in ("chat_brief", "ask_system", "aside_system", "aside_full_frame"):
                self.assertIn(words, table[n], (lg, n))  # answer language follows `lang`


if __name__ == "__main__":
    unittest.main()
