"""i18n catalogs (batch 10a-cat): every i18n/<lang>.json passes tools/i18n_check.py; fr.json and en.json have the same keys in the same order,
non-empty values, {n} parameters of the English all present in the French (the French may have more:
-s / -e agreements, meaningless in English), validated English vocabulary,
catalogs up to date with the extractor.
The catalogs are read by dispatch/i18n.py (tests/test_i18n.py).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_i18n_catalogues"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from desk_src import desk_files  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import i18n_check  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "i18n"
EXTRACT = ROOT / "tools" / "i18n-extract" / "extract.py"  # maintainer tool, not published: tests skip without it
PARAM = re.compile(r"\{\d+\}")


STATIC = ROOT / "web" / "static"
DESK_JS = (*desk_files(), "mindmap-ui.js")  # mindmap.js: no text of its own
MODULES_JS = sorted((ROOT / "modules").glob("*/static/*.js"))
LANGS = sorted(p.stem for p in DIR.glob("*.json"))
JS_CALL = re.compile(r"""\b(?:i18n|desk)\.t\(\s*'([\w.]+)'""")
HTML_SLOT = re.compile(r"\{\{([\w.]+)\}\}")


def used_by_desk():
    """Keys named by the desk: i18n.t('…') / desk.t('…') in its JS files, {{key}} in index.html."""
    keys = {k for f in DESK_JS for k in JS_CALL.findall((STATIC / f).read_text(encoding="utf-8"))}
    return keys | {k for f in ("index.html", "manifest.webmanifest")
                   for k in HTML_SLOT.findall((STATIC / f).read_text(encoding="utf-8")) if k != "lang"}


def load(name):
    return json.loads((DIR / f"{name}.json").read_text(encoding="utf-8"))


class Catalogues(unittest.TestCase):
    def test_json_valide_et_plat(self):
        self.assertLessEqual({"fr", "en"}, set(LANGS))
        for n in LANGS:
            d = load(n)
            self.assertIsInstance(d, dict, n)
            self.assertTrue(d, n)
            for k, v in d.items():
                self.assertIsInstance(k, str)
                self.assertIsInstance(v, str, f"{n}:{k}")
                self.assertTrue(v.strip(), f"{n}:{k} vide")

    def test_memes_cles(self):
        fr, en = load("fr"), load("en")
        self.assertEqual(sorted(set(fr) - set(en)), [], "clés absentes de en.json")
        self.assertEqual(sorted(set(en) - set(fr)), [], "clés absentes de fr.json")
        self.assertEqual(list(fr), list(en), "ordre des clés différent")

    def test_parametres(self):
        fr, en = load("fr"), load("en")
        for k in fr:
            self.assertLessEqual(set(PARAM.findall(en[k])), set(PARAM.findall(fr[k])), k)

    def test_pas_de_francais_oublie_en_anglais(self):
        # an English value strictly equal to the French is only tolerated for proper nouns / common words
        fr, en = load("fr"), load("en")
        same = [k for k in fr if fr[k] == en[k] and re.search("[àâçéèêëîïôûùü]", fr[k])]
        self.assertEqual(same, [])

    def test_typographie_anglaise(self):
        # every text in English: "46%", “ ” quotes, no space before : ; ! ?
        en = {k: v for k, v in load("en").items() if not k.startswith("lang.rec_")}  # regular expressions
        self.assertEqual({k: v for k, v in en.items() if re.search(r"[\d}] %|[«»]|\w [:;!?](\s|$)", v)}, {})
        # and no percentage, amount or French quote is written straight into the scripts of the desk
        for f in (*(STATIC / f for f in DESK_JS), *MODULES_JS):
            src = re.sub(r"(^|\s)//.*|/\*.*?\*/", "", f.read_text(encoding="utf-8"), flags=re.M)
            self.assertEqual(re.findall(r"' %'|\} %[<`'\"]|' \$'|« \$\{|`Du \$\{|\} du \$\{", src), [], f.name)
        # nor into the engine, which has i18n.number, percent and usd (quota_probe.py: console of the operator)
        for f in (p for g in ("dispatch/*.py", "web/*.py", "modules/*/*.py") for p in ROOT.glob(g) if p.name != "quota_probe.py"):
            src = re.sub(r"(^|\s)#.*", "", f.read_text(encoding="utf-8"), flags=re.M)
            self.assertEqual(re.findall(r"""\} %(?!\w*%)|["'] \$["']|replace\("\.", ","\)""", src), [], f.name)

    def test_vocabulaire_anglais(self):
        # vocabulary: ranger = file (not stow), glisser = inject (not slip), ABANDONNÉ = ABANDONED
        bad = {k: v for k, v in load("en").items() if re.search(r"stow|slip|dropped", v, re.I)}
        self.assertEqual(bad, {})
        en = load("en")
        self.assertEqual(en["ui.classee"], "FILED")
        self.assertEqual(en["html.sur_le_plan"], "On the map")
        self.assertTrue(en["ui.glisser_au_lead"].startswith("Inject"))
        self.assertTrue(en["html.ranger"].startswith("File"))

    def test_every_language_file(self):
        errors, missing, total = i18n_check.check(DIR)
        self.assertEqual(errors, [])
        self.assertGreater(total, 2400)
        self.assertEqual((missing["fr"], missing["en"]), ([], []))

    def test_no_text_in_the_code(self):
        self.assertEqual(i18n_check.texts_in_code(ROOT), [])

    def test_what_the_check_refuses(self):
        fr, en = {"a.x": "Un {0}", "a.y": "{0} {1}", "a.z": "Trois"}, {"a.x": "One {0}", "a.y": "{0}", "a.z": "Three"}

        def errors(**files):
            with tempfile.TemporaryDirectory() as d:
                for lg, v in {"fr": fr, "en": en, **files}.items():
                    Path(d, lg.replace("_", "-") + ".json").write_text(v if isinstance(v, str) else json.dumps(v), encoding="utf-8")
                e, missing, total = i18n_check.check(d)
                return e, {lg: k for lg, k in missing.items() if k}
        self.assertEqual(errors(), ([], {}))
        self.assertEqual(errors(de={"a.x": "Ein {0}"}), ([], {"de": ["a.y", "a.z"]}))  # partial: listed, not refused
        self.assertEqual(errors(pt_br={"a.y": "{0} {1} {user}"})[0], [])
        for files, said in (({"en": {"a.x": "One {0}", "a.y": "{0}"}}, "en.json: a.z: missing"), ({"fr": {"a.x": "{0}", "a.y": "{0}"}}, "fr.json: a.z: missing"),
                            ({"de": {"a.w": "?"}}, "de.json: a.w: unknown key"), ({"de": {"a.x": "{0} {1}"}}, "de.json: a.x: unknown parameter {1}"),
                            ({"de": {"a.x": "Ein {o}"}}, "de.json: a.x: unknown parameter {o}"), ({"de": {"a.x": "Ein"}}, "de.json: a.x: parameter {0} forgotten"),
                            ({"de": {"a.z": " "}}, "de.json: a.z: empty, or not a text"), ({"de": '{"a.z": "1", "a.z": "2"}'}, "de.json: a.z written twice"),
                            ({"de": "{"}, "de.json: "), ({"German": {}}, "German.json: name it")):
            self.assertIn(said, "\n".join(errors(**files)[0]), files)
        sheet = {"lang.locale": "de_DE", "lang.box_day": "month", "lang.rec_ref": "(Rat)", "lang.rec_line": "Rat["}
        self.assertEqual(len(i18n_check.sheet_errors("de.json", sheet)), 4)

    def test_what_the_check_refuses_in_the_code(self):
        with tempfile.TemporaryDirectory() as d:
            m = Path(d, "modules", "x", "static")
            m.mkdir(parents=True)
            (m.parent / "web.py").write_text('T = {"fr": {"a": "b"}, "en": {"a": "c"}}\nif i18n.lang() == "fr":\n    pass\nok = {"en": n}\n', encoding="utf-8")
            (m / "x.js").write_text("const T = {\n  fr: {\n a: 'b' },\n  en: { a: 'c' } };\nconst s = desk.lang === 'fr' ? 1 : 2;\n", encoding="utf-8")
            got = [x.split(":")[:2] for x in i18n_check.texts_in_code(d)]
        self.assertEqual(got, [["modules/x/web.py", "1"], ["modules/x/static/x.js", "2"], ["modules/x/static/x.js", "4"],
                               ["modules/x/web.py", "2"], ["modules/x/static/x.js", "5"]])

    def test_cles_du_bureau_existent(self):
        # lot 10b: every key the desk names (JS i18n.t / desk.t, {{key}} of index.html) is in both catalogues
        fr, en = load("fr"), load("en")
        keys = used_by_desk()
        self.assertGreater(len(keys), 700)
        self.assertEqual(sorted(k for k in keys if k not in fr or k not in en), [])
        # and the desk never builds a key at run time: i18n.t( / desk.t( always take a literal key
        for f in DESK_JS:
            src = (STATIC / f).read_text(encoding="utf-8")
            self.assertEqual(len(re.findall(r"\b(?:i18n|desk)\.t\(", src)), len(JS_CALL.findall(src)), f)

    def test_keys_of_the_module_scripts(self):
        fr = load("fr")
        for f in MODULES_JS:
            src = f.read_text(encoding="utf-8")
            keys = {k for k in JS_CALL.findall(src) if not k.endswith("_")}  # 'ui.speak_k_' + kind
            prefix = re.search(r"const t = \(k, \.\.\.a\) => desk\.t\('([\w.]+)' \+ k, \.\.\.a\);", src)  # power.js, run.js: t('label')
            if prefix:
                keys = {k for k in keys if k != prefix[1]} | {prefix[1] + k for k in re.findall(r"(?<![\w.])t\('(\w+)'[,)]", src)}
                self.assertGreater(len(keys), 15, f.name)
            self.assertEqual(sorted(k for k in keys if k not in fr), [], f.name)

    def test_pas_de_protocole_dans_les_catalogues(self):
        # texts that the code reads back: MARKERS table of dispatch/i18n.py, never in the catalogs (docs/i18n.md)
        for k, v in load("fr").items():
            self.assertNotIn(v.strip(), ("Tâche :", "[pièce jointe :"), k)  # "Free discussion": title also filed on the Python side (fixed), label on the browser side

    @unittest.skipUnless(EXTRACT.is_file() and sys.version_info >= (3, 12),
                         "extracteur absent (outil de maintenance non publié) ou Python < 3.12")
    def test_a_jour_par_rapport_a_l_extracteur(self):
        # no French string still present in the code (JS, HTML, unwired Python) is missing from the catalogs
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "ex.json"
            r = subprocess.run([sys.executable, str(EXTRACT), str(ROOT), str(out)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            ex = json.loads(out.read_text(encoding="utf-8"))
        norm = lambda s: re.sub(r"\s+", " ", s).strip()
        cat = {norm(v) for v in load("fr").values()}
        self.assertEqual([k for k, e in ex.items() if norm(e["fr"]) not in cat], [], "chaînes extraites absentes de fr.json")
        # lot 10b: the desk (JS, index.html) holds no French text any more: everything goes through i18n.t / {{key}}
        self.assertEqual({k: e["fr"] for k, e in ex.items() if k.split(".")[0] in ("ui", "html")}, {},
                         "texte français encore écrit dans web/static")
        # and every ui.* / html.* key is used by the desk (i18n.t / desk.t in its JS, {{key}} in index.html) or by Python
        # (lot 10b: the texts left the code, so a key is alive when it is called, not when its French is found)
        pat = re.compile(r"""i18n\.(?:t|variants)\(["']([\w.]+)["']""")
        used_by_python = {m for g in ("dispatch/*.py", "web/*.py", "modules/*/*.py") for p in ROOT.glob(g)
                          for m in pat.findall(p.read_text(encoding="utf-8"))}
        dead = [k for k in load("fr") if k.split(".")[0] in ("ui", "html")
                and k not in used_by_desk() and k not in used_by_python]
        self.assertEqual(dead, [], "clés ui/html que plus aucun code n'appelle")


if __name__ == "__main__":
    unittest.main()
