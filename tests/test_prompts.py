"""Prompt templates (dispatch/prompts.py): slots, instance overrides, worker.d fragments, persona, Producer overlay.

Pure tests import prompts.py and settings.py only (no fcntl), so they also run on Windows. The equivalence tests
(rendering with the Director's instance = the texts hard-coded before lot 4, byte for byte) need the private
Director's instance folder (`$MAESTRO_TEST_INSTANCE`, else `../maestrodesk-instance` next to the engine) and are skipped without it; the worker one also needs Linux (core.py imports fcntl).
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dispatch"))
SPEC = importlib.util.spec_from_file_location("prompts_under_test", ROOT / "dispatch" / "prompts.py")
prompts = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(prompts)
settings = prompts.settings

sys.path.insert(0, str(ROOT))
from tests.producer_prompt import PRIVATE_INSTANCE as PREP, needs_instance  # noqa: E402
ENV_NAMES = [n for s in settings.SETTINGS for n in s.env] + ["MAESTRO_INSTANCE", "MAESTRO_PROMPTS"]
FRENCH = re.compile(r"\b(?:le|la|les|des|une|est|pour|avec|tâche|sans|dans|quand)\b", re.I)
TOKENS = re.compile(r"FICHIER:|\[c'est fait\]")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="prompts-test-")
        self.addCleanup(self.tmp.cleanup)
        self.inst = Path(self.tmp.name) / "inst"
        self.inst.mkdir()
        self.env(MAESTRO_INSTANCE=str(self.inst))

    def env(self, **kw):
        clean = {k: v for k, v in os.environ.items() if k not in ENV_NAMES}
        clean.update(kw)
        p = mock.patch.dict(os.environ, clean, clear=True)
        p.start()
        self.addCleanup(p.stop)
        settings._cache.update(path=None)

    def config(self, data):
        (self.inst / "config.json").write_text(json.dumps(data), encoding="utf-8")
        settings._cache.update(path=None)

    def put(self, rel, text):
        f = self.inst / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")


class Slots(Base):
    def test_same_slots_in_every_language(self):
        names = {lg: list(prompts.parse_slots((ROOT / "prompts/worker" / f"{lg}.md").read_text(encoding="utf-8")))
                 for lg in ("fr", "en")}
        self.assertEqual(names["fr"], names["en"])
        self.assertIn("worker_brief", names["fr"])

    def test_placeholders_match_between_languages(self):
        fr = prompts.slots("worker", "fr")
        en = prompts.slots("worker", "en")
        for k in fr:
            for rx in (r"\{\{\w+\}\}", r"(?<!\{)\{\w+\}(?!\})"):
                self.assertEqual(sorted(re.findall(rx, fr[k])), sorted(re.findall(rx, en[k])), k)

    def test_english_render_has_no_french(self):
        self.config({"lang": "en"})
        brief = prompts.render("worker_brief")
        self.assertNotIn("{{", brief)
        self.assertIn("Director", prompts.render("hygiene_rule", out="O", out_note="", tmp="T", keep_days=3))
        for k in prompts.slots("worker"):
            text = TOKENS.sub("", prompts.render(k, out="X", out_note="", tmp="T", keep_days=14, probe="P", ensure="E", checkin="K",
                                                 now="N", pct="P", pct7="P", account="A", task_id="T", why="W", cause="C",
                                                 foreground_rule_lc="f", project="X", notes="X", repo="X", launch="L", free="3.0"))
            self.assertIsNone(FRENCH.search(text), f"{k}: {FRENCH.search(text)}")

    def test_brief_keeps_board_letters_rule(self):
        for lg, want in (("en", ("a single board, 'FILE board ABC: <path>', with the letters of the options", "never moved to A")),
                         ("fr", ("une seule planche, 'FICHIER planche ABC: <chemin>', avec les lettres des options", "jamais déplacée en A"))):
            for w in want:
                self.assertIn(w, prompts.render("worker_brief", lg=lg))

    def test_ci_watch_every_30_s(self):
        for lg in ("en", "fr"):
            self.assertIn("`gh run watch <id> -i 30 --exit-status`", prompts.render("foreground_rule", lg=lg))

    def test_worker_lang_overrides_lang(self):
        self.config({"lang": "fr", "worker_lang": "en"})
        self.assertEqual(prompts.lang(), "en")
        self.assertEqual(prompts.render("task_label"), "Task:")

    def test_unknown_language_falls_back_to_english(self):
        self.config({"lang": "xx"})
        self.assertEqual(prompts.render("task_label"), "Task:")

    def test_persona(self):
        self.config({"lang": "fr", "user_title": "Alice", "assistant_title": "Chef"})
        self.assertIn("(le Alice veut", prompts.render("hygiene_rule", out="O", out_note="", tmp="T", keep_days=3))
        self.assertEqual(prompts.render("slip_by_default"), "le Chef")

    def test_instance_slot_override_reaches_composites(self):
        self.put("prompts/worker/fr.md", "<!-- slot: model_rule -->\nRÈGLE MAISON.\n\n")
        self.assertEqual(prompts.render("model_rule", lg="fr"), "RÈGLE MAISON.")
        self.assertIn("RÈGLE MAISON.", prompts.render("subagent_rule", lg="fr"))
        self.assertIn("RÈGLE MAISON.", prompts.render("worker_brief", lg="fr"))

    def test_fragments(self):
        self.assertEqual(prompts.fragments(), "")
        self.put("prompts/worker.d/20-b.md", "Second.\n")
        self.put("prompts/worker.d/10-a.md", "First line.\nmore\n\n")
        self.assertEqual(prompts.fragments(), "\n\nFirst line.\nmore\n\nSecond.")

    def test_unknown_variable_is_an_error(self):
        with self.assertRaises(KeyError):
            prompts.fill("{{nope}}", {}, {}, {})


class Producer(Base):
    ENGINE = "# T {{assistant}}\nintro {{user}}\n## A\nengine a\n## B\nengine b\n"

    def setUp(self):
        super().setUp()
        d = Path(self.tmp.name) / "engine"
        d.mkdir()
        (d / "producer.md").write_text(self.ENGINE, encoding="utf-8")
        self.env(MAESTRO_INSTANCE=str(self.inst), MAESTRO_PROMPTS=str(d))

    def test_engine_alone(self):
        self.assertEqual(prompts.producer(), "# T Producer\nintro Director\n## A\nengine a\n## B\nengine b\n")

    def test_overlay_replaces_and_appends(self):
        self.put("producer.md", "## B\nmine b\n## C\nmine c\n")
        self.assertEqual(prompts.producer(), "# T Producer\nintro Director\n## A\nengine a\n## B\nmine b\n## C\nmine c\n")

    def test_overlay_head(self):
        self.put("producer.md", "# Mine\n")
        self.assertTrue(prompts.producer().startswith("# Mine\n## A\n"))

    def test_sections_lossless(self):
        for text in ("", "x", "## a\n", "head\n## a\nb\n## c", "\n## a"):
            self.assertEqual("".join(t for _, t in prompts.sections(text)), text)

    def test_engine_template_shape(self):
        self.env(MAESTRO_INSTANCE=str(self.inst))
        text = prompts.producer()
        self.assertNotIn("{{", text)
        self.assertIn("Director", text)
        engine = (ROOT / "prompts" / "producer.md").read_text(encoding="utf-8")
        for rule in ("is not a yes", "confirm which one in one line", "has confirmed it on their own screen"):
            self.assertIn(rule, engine)
        if (PREP / "producer.md").exists():
            heads = re.findall(r"^## .*$", (PREP / "producer.md").read_text(encoding="utf-8"), re.M)
            self.assertEqual(re.findall(r"^## .*$", text, re.M), heads)


@needs_instance
class DirectorEquivalence(Base):
    def setUp(self):
        super().setUp()
        self.env(MAESTRO_INSTANCE=str(PREP))

    def test_producer_byte_identical(self):
        import hashlib
        want = (PREP / "expected/producer.sha256").read_text(encoding="utf-8").split()[0]
        self.assertEqual(hashlib.sha256(prompts.producer().encode()).hexdigest(), want)

    @unittest.skipUnless(sys.platform.startswith("linux"), "core.py needs fcntl")
    def test_worker_prompts_byte_identical(self):
        with tempfile.TemporaryDirectory() as t:
            out = Path(t) / "dump.json"
            env = {k: v for k, v in os.environ.items() if k not in ENV_NAMES}
            subprocess.run([sys.executable, str(PREP / "expected/dump_prompts.py"), str(ROOT), str(out), str(PREP)],
                           check=True, env=env, capture_output=True)
            got = json.loads(out.read_text(encoding="utf-8"))
        want = json.loads((PREP / "expected/worker-prompts.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(got), sorted(want))
        for k in want:
            self.assertEqual(got[k], want[k], k)


if __name__ == "__main__":
    unittest.main()
