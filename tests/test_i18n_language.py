"""A language added with one file and no code (docs/i18n.md#adding-a-language): "qz", made up here from the English texts, never in
i18n/. The real desk, its server texts, the modules and the recommendation rules follow it; what it lacks is read in English.
The screen part needs Chromium (test_i18n_ui.Base).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_i18n_language"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_i18n_ui as ui  # noqa: E402
import test_layout as tl  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "modules" / "speak"))
import i18n_check  # noqa: E402

EN = json.loads((ROOT / "i18n" / "en.json").read_text(encoding="utf-8"))
LACKS = ("ui.en_cours", "html.joindre", "core.tache_inconnue", "m_run.unknown")  # left out of the file
SHEET = {"lang.locale": "de-DE", "lang.decimal": ",", "lang.quote": "„{0}“", "ui.pourcent": "{0} %", "ui.cout_usd": "{0} $",
         "lang.rec_mark": "[Gg]eraten", "lang.rec_end": "[Gg]eraten", "lang.rec_ref": r"[Ii]ch rate zu\s+", "lang.rec_tail": r"[Ii]ch rate zu\s+",
         "lang.rec_line": r"Rat\s*:\s*", "lang.rec_sentence": r"Rat\s*:\s*"}


def language(folder):
    """Folder of catalogues: those of the engine, and the made-up language."""
    for p in (ROOT / "i18n").glob("*.json"):
        shutil.copy(p, folder)
    texts = {k: "qz " + v for k, v in EN.items() if k not in LACKS and not k.startswith("lang.")}
    Path(folder, "qz.json").write_text(json.dumps({**texts, **SHEET}, ensure_ascii=False), encoding="utf-8")
    return {"MAESTRO_I18N": str(folder), "MAESTRO_LANG": "qz"}


class Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory(prefix="i18n-qz-")
        cls.env = language(cls.folder.name)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()


class OneFile(Case):
    def python(self, code, **env):
        r = subprocess.run([sys.executable, "-c", "import sys, json; sys.path.insert(0, sys.argv[1])\n" + code, str(ROOT / "dispatch")],
                           env={**os.environ, **self.env, **env}, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_never_offered(self):
        self.assertFalse((ROOT / "i18n" / "qz.json").exists())
        for folder in ("dispatch", "web", "modules", "tools", "prompts", "i18n"):
            for p in (ROOT / folder).rglob("*"):
                if p.suffix in (".py", ".js", ".json", ".md", ".html"):
                    self.assertNotRegex(p.read_text(encoding="utf-8"), r"['\"]qz['\"]", str(p))

    def test_the_check_reads_it(self):
        errors, missing, total = i18n_check.check(self.folder.name)
        self.assertEqual(errors, [])
        self.assertEqual(sorted(k for k in missing["qz"] if not k.startswith("lang.")), sorted(LACKS))

    def test_server_texts(self):
        got = self.python("import i18n, quota_guard\nprint(json.dumps([i18n.lang(), i18n.locale(), i18n.t('core.compte_rendu_vide'), "
                          "i18n.t('core.tache_inconnue', 'x'), i18n.usd(1.2), quota_guard._pct(71.4), quota_guard._rate(1.5), i18n.t('lang.quote', 'a'), "
                          "i18n.marker('file')]))")
        self.assertEqual(got, ["qz", "de-DE", "qz empty report", "Unknown task: x", "1,20 $", "71 %", "+1,5 %/min", "„a“", "FILE:"])

    def test_recommendation(self):
        ask = ["Was?\\nA : Rot\\nB : Blau\\nRat: B, billiger", "Was? Ich rate zu B.\\nA : Rot\\nB : Blau", "Which?\\nA : Red\\nB : Blue\\nRecommendation: B",
               "Lequel ?\\nA : Rouge\\nB : Bleu\\nRecommandation : B"]
        code = "import decision_card as d\nprint(json.dumps([d.rec_sources(), [d.parse_question(q)[1] for q in %s], d._read('A', 'Rot (geraten)')['rec']]))"
        src, keys, marked = self.python(code % json.dumps(ask).replace("\\\\", "\\"))
        self.assertEqual((keys, marked), (["B"] * 4, True))
        self.assertEqual(self.python(code % json.dumps(ask).replace("\\\\", "\\"), MAESTRO_LANG="en")[1], [None, None, "B", "B"])  # a file put there changes nothing elsewhere
        if shutil.which("node"):
            import test_decision_page as page
            js = page.PARSE.replace(page.REC, f"const REC = {json.dumps(src)};")
            self.assertEqual(page.node("".join(f"out.push(parseQuestion({json.dumps(q)}).opts.map((o) => o.rec));" for q in ask).replace("\\\\n", "\\n"), js),
                             [[False, True]] * 4)


class SpokenAnswers(unittest.TestCase):
    """modules/speak/understand.py: a word list that is missing, incomplete or wrong keeps the microphone closed."""

    def test_word_lists(self):
        import understand
        good = json.loads((ROOT / "modules/speak/answer_en.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(understand, "HERE", Path(d)), mock.patch("sys.stderr"):
            def langs(raw, voice=True):
                (Path(d) / "speak_qz.py").write_text("") if voice else (Path(d) / "speak_qz.py").unlink()
                (Path(d) / "answer_qz.json").write_text(raw if isinstance(raw, str) else json.dumps(raw), encoding="utf-8")
                return list(understand._lexicons())
            self.assertEqual(langs(good), ["qz"])
            for bad in ("{", "[]", {**good, "no": []}, {**good, "click": []}, {**good, "click": ["("]}, {**good, "yes": "yes"}, {**good, "rank": good["rank"][:2]},
                        {k: v for k, v in good.items() if k != "not"}):
                self.assertEqual(langs(bad), [], str(bad)[:60])
            self.assertEqual(langs(good, voice=False), [])  # cannot be read aloud
        self.assertEqual(sorted(understand.WORDS), ["en", "fr"])


@unittest.skipUnless(tl.VENV_PY.exists(), "dispatch venv missing")
class Served(Case):
    """web/app.py, unchanged, with the made-up language: what the browser receives."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.w = tl.WebServer(extra_env={**cls.env, "MAESTRO_MODULES": "power,run", "MAESTRO_RUN_TEST_LOCAL": "1"})

    @classmethod
    def tearDownClass(cls):
        cls.w.close()
        super().tearDownClass()

    def get(self, path):
        with urllib.request.urlopen(self.w.base + path, timeout=10) as r:
            return r.read().decode("utf-8")

    def test_page(self):
        html = self.get("/")
        self.assertRegex(html, r'<html[^>]* lang="qz"')
        self.assertNotIn("{{", html)
        self.assertIn(ui.shown("qz " + EN["html.ecrire_au_producer"]), html)
        manifest = json.loads(self.get("/manifest.webmanifest"))
        self.assertEqual(manifest["lang"], "qz")
        self.assertTrue(manifest["name"].startswith("qz "))

    def test_data_of_the_page(self):
        data = json.loads(re.search(r"const DATA = (\{.*\}) \|\| \{ lang:", self.get("/i18n.js")).group(1))
        self.assertEqual((data["lang"], data["locale"]), ("qz", "de-DE"))
        self.assertEqual(data["texts"]["ui.power_label"], "qz Shut down")  # modules too
        self.assertEqual(data["texts"]["ui.run_title"], "qz Run on {0}?")
        self.assertEqual(data["texts"]["html.joindre"], EN["html.joindre"])  # missing: English, not French
        self.assertIn("[Gg]eraten", data["rec"]["MARK"])
        self.assertEqual([k for k in EN if k.startswith(("ui.", "html.")) and k not in data["texts"]], [])

    def test_refusals_of_the_modules(self):
        for path, said in (("/api/m/run/status?id=x", EN["m_run.unknown"]), ("/api/tasks/0101-000000-abcd", None)):
            with self.assertRaises(urllib.error.HTTPError) as e:
                self.get(path)
            error = json.loads(e.exception.read())["error"]
            self.assertNotRegex(error, r"[éèàç]|inconnue", path)
            if said:
                self.assertEqual(error, said)
        self.assertEqual(self.w.call("/api/m/power/cancel", {"id": "x"})[1]["error"][:3], "qz ")


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium or dispatch venv missing")
class Screen(ui.Base):
    """The desk and the phone in the made-up language: no error, no French."""
    LANG = "qz"

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix="i18n-qz-")
        self.addCleanup(self.folder.cleanup)
        with mock.patch.dict(os.environ, language(self.folder.name)):
            super().setUp()

    def check(self):
        ui.English.assert_english(self, re.sub(r"[„“]", "", self.texts()))
        self.assertEqual(self.errs(), [])

    def test_desk(self):
        b = self.b
        self.load()
        self.assertEqual(b.js("[document.documentElement.lang, i18n.lang, i18n.locale]"), ["qz", "qz", "de-DE"])
        self.assertEqual(b.js("document.getElementById('msg').placeholder"), ui.shown("qz " + EN["html.ecrire_au_producer"]))
        b.wait("!!document.querySelector('.adwin')", 15)
        self.open_all()
        time.sleep(0.5)
        self.shot("desk")
        self.check()

    def test_phone(self):
        self.load(390, 844, mobile=True)
        self.b.js("document.getElementById('ph-menu-btn').click()")
        self.b.wait("!!document.querySelector('[data-ph=\"hist\"]')")
        self.shot("phone")
        self.check()


if __name__ == "__main__":
    unittest.main()
