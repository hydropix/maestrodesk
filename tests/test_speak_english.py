"""Module `speak` in English: numbers in full letters (speak_en.py), language of the voice (voice_lang.py), voice sheets,
start of the service, pronunciations by language, desk. No real voice, no model.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_speak_english"""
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
MODULE = ROOT / "modules/speak"
for p in ("dispatch", "modules/speak", "tests"):
    sys.path.insert(0, str(ROOT / p))
import speak_en as en  # noqa: E402
import speak_serve  # noqa: E402
import speak_text as st  # noqa: E402
import voice_lang  # noqa: E402

try:
    import fcntl  # noqa: F401
    import test_speak_module as sm
except ImportError:  # Windows: the pure part only
    sm = None

MESSAGE = """## State of the batch

It is **merged**: 38% of the quota, reset at 18:20. <!-- suggestion: Go on -->

```sh
rm -rf SECRETCODE
```

- 2 files changed in C:\\Users\\x\\project\\a.py;
- `main` is up to date.

FILE: /home/x/report.md
"""


class Numbers(unittest.TestCase):
    def check(self, table):
        for src, want in table.items():
            with self.subTest(src):
                self.assertEqual(en.normalise(src), want)

    def test_cardinals_and_ordinals(self):
        for n, want in {0: "zero", 13: "thirteen", 20: "twenty", 42: "forty-two", 100: "one hundred", 101: "one hundred one", 1000: "one thousand",
                        12500: "twelve thousand five hundred", 1000000: "one million", 3000000001: "three billion one"}.items():
            self.assertEqual(en.cardinal(n), want)
        for n in range(3000):
            self.assertNotRegex(en.cardinal(n), r"\d|  |^ | $")
        self.check({"1st, 2nd, 3rd": "first, second, third", "the 12th": "the twelfth", "21st": "twenty-first", "30th": "thirtieth", "100th": "one hundredth"})

    def test_times(self):
        self.check({"at 18:20": "at six twenty PM", "at 14:00": "at two PM", "at 8:05": "at eight oh five AM", "8:05 pm": "eight oh five PM", "3pm": "three PM",
                    "at 4 p.m. sharp": "at four PM sharp", "00:00": "midnight", "12:00": "noon", "12:30": "twelve thirty PM", "00:15": "twelve fifteen AM",
                    "14:30:05": "two thirty PM and five seconds", "1h30": "one hour thirty", "16:9": "sixteen : nine", "5h 38 %": "five hours thirty-eight percent"})

    def test_dates(self):
        self.check({"on 2026-12-31": "on December thirty-first, twenty twenty-six", "12/31/2026": "December thirty-first, twenty twenty-six",
                    "31/12/2026": "December thirty-first, twenty twenty-six", "2026-12-23 14:05": "December twenty-third, twenty twenty-six at two oh five PM",
                    "on 10/12": "on December tenth", "10/12 tests": "ten out of twelve tests", "Dec 31, 2026": "December thirty-first, twenty twenty-six",
                    "31 December 2026": "thirty-first of December, twenty twenty-six", "June 2026": "June twenty twenty-six", "in 2005": "in two thousand five",
                    "1905": "nineteen oh five", "the 1990s": "the nineteen nineties", "24/7": "twenty-four seven", "3/4": "three quarters"})

    def test_units_and_money(self):
        self.check({"38%": "thirty-eight percent", "0.6 %/min": "zero point six percent per minute", "219 MB": "two hundred nineteen megabytes",
                    "1 GB": "one gigabyte", "1.5 GB": "one point five gigabytes", "21.5/24 GB": "twenty-one point five out of twenty-four gigabytes",
                    "1 s": "one second", "250 ms": "two hundred fifty milliseconds", "90 km/h": "ninety kilometers per hour", "20 °C": "twenty degrees",
                    "$12.50": "twelve dollars fifty", "$1": "one dollar", "$3M": "three million dollars", "$5-10": "five to ten dollars", "80 €": "eighty euros",
                    "150k": "one hundred fifty thousand", "60 fps": "sixty frames per second"})

    def test_others(self):
        self.check({"12,500 lines": "twelve thousand five hundred lines", "1,234.56": "one thousand two hundred thirty-four point five six", "3.14": "three point one four",
                    "v4.0.1": "version four point zero point one", "Opus 5.6": "Opus five point six", "PR #124": "PR number one hundred twenty-four",
                    "5-10 min": "five to ten minutes", "-5 degrees": "minus five degrees", "GPT-4": "GPT four", "2x faster": "two times faster",
                    "1920x1080": "one thousand nine hundred twenty by one thousand eighty", "≈ 30": "about thirty", "< 10": "less than ten",
                    "a 5-minute test": "a five minute test", "007": "zero zero seven", "app.js": "app dot js", "A & B": "A and B",
                    "e.g. here, etc.": "for example here, et cetera.", "Don’t": "Don't"})

    def test_no_digit_left(self):
        odd = ("²", "½ cup", "①", "1.2.3.4:8080", "12345678901234567", "1e9", "3D", "2,", "a1b2c3", "٣", "10:75", "99/99/99", "0.0", "1/0", "5 -", "4.", "1 234,56",
               "0001-1", "24:00", "13pm", "0 am", "Dec 99", "--9", "x9y", "5%5", "$9$9", "1,000,000,000,000", "12h75", "$1.234", "x" * 500 + "1")
        for s in (*odd, MESSAGE):
            out = en.normalise(s)
            self.assertFalse(any(c.isnumeric() for c in out), (s, out))
            self.assertNotIn("  ", out)

    def test_message(self):
        p = st.plan(MESSAGE, "en")
        self.assertEqual(p["sentences"][:p["first"]], ["State of the batch.", "It is merged: thirty-eight percent of the quota, reset at six twenty PM."])
        text = " ".join(p["sentences"])
        self.assertIn("two files changed in.", text)
        for gone in ("SECRETCODE", "suggestion", "Users", "report", "FILE", "`"):
            self.assertNotIn(gone, text)

    def test_fast_on_hostile_text(self):
        import time
        for s in ("1 " * 30000, "1," * 30000, "a.b" * 20000, "1" * 60000, "$" * 60000, "1-" * 30000, "Dec " * 15000, "1:" * 30000, " " * 60000 + "x"):
            t1 = time.time()
            st.plan(s, "en")
            self.assertLess(time.time() - t1, 3, s[:6])


class Words(unittest.TestCase):
    def test_by_language(self):
        raw = {"homelab": "home lab", "GitHub": "Git hub", "fr": {"GitHub": "guite hub"}, "en": {"MaestroDesk": "Maestro desk"}}
        self.assertEqual(st.words_of(raw, "fr"), {"homelab": "home lab", "GitHub": "guite hub"})
        self.assertEqual(st.words_of(raw, "en"), {"homelab": "home lab", "GitHub": "Git hub", "MaestroDesk": "Maestro desk"})
        self.assertEqual(st.words_of({"en": "in"}, "en"), {"en": "in"})  # a word, not a language
        self.assertEqual(st.words_of(["x"], "en"), {})


class Language(unittest.TestCase):
    """What an existing or a new installation gets."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="speak-lang-")
        self.addCleanup(tmp.cleanup)
        self.t = Path(tmp.name)
        self.inst(None)
        env = mock.patch.dict(os.environ, {"MAESTRO_INSTANCE": str(self.t), "SPEAK_HOME": str(self.t / "voice")})
        env.start()
        self.addCleanup(env.stop)
        for k in ("MAESTRO_LANG", "MAESTRO_SPEAK_LANG", "SPEAK_VOICE"):
            os.environ.pop(k, None)

    def inst(self, cfg):
        p = self.t / "config.json"
        p.write_text(json.dumps(cfg or {}), encoding="utf-8")
        self.stamp = getattr(self, "stamp", 1_700_000_000) + 10
        os.utime(p, (self.stamp, self.stamp))  # settings.py reads it again when its date changes

    def have(self, *models):
        for m in models:
            (self.t / "voice" / m).mkdir(parents=True)
            (self.t / "voice" / m / "config.yaml").write_text("")

    def got(self, cfg):
        self.inst(cfg)
        return voice_lang.language()

    def test_new_installation_follows_the_desk(self):
        self.assertEqual([self.got(c) for c in ({}, {"lang": "en"}, {"lang": "fr"}, {"lang": "es"})], ["en", "en", "fr", "en"])

    def test_existing_french_voice_is_kept(self):
        self.have("french")
        self.assertEqual([self.got(c) for c in ({}, {"lang": "en"}, {"lang": "fr"}, {"lang": "en", "speak_lang": "fr"})], ["fr"] * 4)

    def test_choice_wins(self):
        self.have("french")
        self.assertEqual(self.got({"lang": "fr", "speak_lang": "EN"}), "en")
        self.assertTrue(voice_lang.missing("en"))  # chosen, its model not downloaded yet
        self.have("english")
        self.assertFalse(voice_lang.missing("en"))
        self.assertEqual([self.got(c) for c in ({"lang": "en"}, {"lang": "fr"})], ["en", "fr"])

    def test_nothing_installed_is_not_a_wrong_voice(self):
        self.assertFalse(voice_lang.missing("en"))

    def test_start(self):
        self.inst({"lang": "fr"})
        self.assertEqual(voice_lang.start(), ("french/config.yaml", "french/paul.safetensors"))  # as before
        self.inst({"lang": "en"})
        self.assertEqual(voice_lang.start()[0], "english/config.yaml")
        with mock.patch.dict(os.environ, SPEAK_VOICE="vera"):
            self.assertEqual(voice_lang.start()[1], "english/vera.safetensors")
            engine = ["/x/engine", "serve", "--config", "auto", "--port", "1", "--default-voice", "auto", "--quantize"]
            self.assertEqual(speak_serve.chosen(engine), ["/x/engine", "serve", "--config", "english/config.yaml", "--port", "1",
                                                          "--default-voice", "english/vera.safetensors", "--quantize"])
        old = ["/x/engine", "serve", "--config", "french/config.yaml", "--default-voice", "french/paul.safetensors"]
        self.assertEqual(speak_serve.chosen(old), old)  # unit of an older engine

    def test_check(self):
        def check():
            r = subprocess.run([sys.executable, str(MODULE / "voice_lang.py"), "--check"], capture_output=True, text=True, env=dict(os.environ))
            return r.returncode, r.stdout.strip()
        self.have("english")
        code, said = check()
        self.assertEqual(code, 1)
        self.assertIn("missing: pocket-tts, english/", said)
        (self.t / "voice/pocket-tts").write_text("")
        (self.t / "voice/english" / f"{voice_lang.sheet('en')['default']}.safetensors").write_text("")
        self.assertEqual(check()[0], 0)
        self.inst({"speak_lang": "xx"})
        self.assertEqual(check(), (1, "no voice for speak_lang = xx (one of: en, fr)"))


class Sheets(unittest.TestCase):
    def test_complete(self):
        self.assertEqual(voice_lang.sheets(), ["en", "fr"])
        for lang in voice_lang.sheets():
            s, rows = voice_lang.sheet(lang), (MODULE / f"voice_{lang}.txt").read_text(encoding="utf-8").splitlines()
            self.assertRegex(s["revision"], r"^[0-9a-f]{40}$")
            self.assertIn(s["default"], s["voices"])
            self.assertTrue({"tokenizer.json", "model.safetensors"} <= {r.split()[-1] for r in rows if r.startswith("file ")})
            for row in rows:
                self.assertRegex(row, r"^(#|(model|revision|default) \S+$|(file|voice) [0-9a-f]{64} \d+ [\w.]+$)")
            yaml = (MODULE / f"{s['model']}.yaml").read_text(encoding="utf-8")
            self.assertNotRegex(re.sub(r"(?m)^#.*$", "", yaml), r"hf://|https?://")  # nothing downloaded at start
            self.assertIn(f"weights_path: {s['model']}/model.safetensors\n", yaml)
            self.assertIn(f"tokenizer_path: {s['model']}/tokenizer.json\n", yaml)
            self.assertTrue(callable(st.language(lang).normalise))
        self.assertEqual(voice_lang.sheet("fr")["default"], "paul")
        self.assertEqual(voice_lang.sheet("en")["default"], "michael")
        self.assertEqual(voice_lang.sheet("fr")["voices"], voice_lang.sheet("en")["voices"])  # SPEAK_VOICE is valid in both


@unittest.skipUnless(sm and sm.tl, "Linux only")
class Install(unittest.TestCase):
    """install.sh takes the files of the language. Nothing is right in this local source: it stops at the first file."""

    def run_it(self, cfg, speak_env="", have=()):
        tmp = tempfile.TemporaryDirectory(prefix="speak-install-en-")
        self.addCleanup(tmp.cleanup)
        t = Path(tmp.name)
        (t / "inst/env").mkdir(parents=True)
        (t / "inst/config.json").write_text(json.dumps(cfg))
        (t / "inst/env/speak.env").write_text(speak_env)
        for m in have:
            (t / "dest" / m).mkdir(parents=True)
            (t / "dest" / m / "config.yaml").write_text("")
        env = {k: v for k, v in os.environ.items() if k not in ("MAESTRO_LANG", "MAESTRO_SPEAK_LANG")}
        r = subprocess.run(["sh", str(MODULE / "install.sh")], capture_output=True, text=True, timeout=60,
                           env={**env, "SPEAK_HOME": str(t / "dest"), "MAESTRO_INSTANCE": str(t / "inst"), "SPEAK_RELEASE_URL": (t / "none").as_uri()})
        return r, sorted(p.name for p in (t / "dest").iterdir() if p.is_dir()) if (t / "dest").exists() else []

    def test_language(self):
        if os.uname().machine == "x86_64" and "avx2" not in Path("/proc/cpuinfo").read_text():
            self.skipTest("no AVX2")
        self.assertEqual(self.run_it({"lang": "en"})[1], ["english"])
        self.assertEqual(self.run_it({"lang": "fr"})[1], ["french"])
        self.assertEqual(self.run_it({"lang": "en"}, have=["french"])[1], ["french"])  # existing installation
        self.assertEqual(self.run_it({"speak_lang": "en"}, have=["french"])[1], ["english", "french"])
        self.assertEqual(self.run_it({}, "MAESTRO_LANG=fr\n")[1], ["french"])

    def test_unknown_language(self):
        r, folders = self.run_it({"speak_lang": "xx"})
        self.assertEqual((r.returncode, folders), (2, []))
        self.assertIn("no voice for speak_lang = xx (one of: en fr)", r.stderr)


@unittest.skipUnless(sm and sm.tl and sm.tl.VENV_PY.exists(), "dispatch venv missing")
class Desk(unittest.TestCase):
    def serve(self, settings, **env):
        v = sm.Voice()
        self.addCleanup(v.close)
        d = sm.Desk(v.url, settings=settings, messages=[("user", "u1", "Hello"), ("maestro", "m1", "The GitHub build used 38% of the quota.")],
                    env={"MAESTRO_LANG": "", "SPEAK_HOME": "/nonexistent", **env})
        self.addCleanup(d.close)
        return v, d

    def test_read_in_english(self):
        v, d = self.serve({"speak_words": {"en": {"GitHub": "Git hub"}, "fr": {"GitHub": "guite hub"}}})
        self.assertEqual(d.say("m1-0", 0)[0], 200)
        self.assertEqual(v.texts, ["The Git hub build used thirty-eight percent of the quota."])

    def test_language_without_its_voice(self):
        """French voice installed, English chosen: an error rather than English read by the French voice."""
        with tempfile.TemporaryDirectory() as t:
            Path(t, "french").mkdir()
            Path(t, "french/config.yaml").write_text("")
            v, d = self.serve({"speak_lang": "en"}, SPEAK_HOME=t)
            self.assertEqual(d.say("m1-0", 0), (503, json.loads((ROOT / "i18n/en.json").read_text(encoding="utf-8"))["m_speak.langue"]))
            self.assertEqual(v.texts, [])


if __name__ == "__main__":
    unittest.main()
