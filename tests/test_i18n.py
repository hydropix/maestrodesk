"""dispatch/i18n.py (batch 10a-py): t(key, *args), language of the `lang` setting, fallback to en then fr, unknown key,
catalogs; Python wiring: every `i18n.t("key", ...)` of the engine names a key of the catalog and gives it its
parameters.
Pure part (no fcntl); the rendering of a core.py message in English runs in a subprocess (Linux).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_i18n"""
import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DISPATCH = ROOT / "dispatch"


def load_i18n():
    """dispatch/i18n.py loaded by its path (from the root, `import i18n` would see the i18n/ folder of the catalogs)."""
    sys.path.insert(0, str(DISPATCH))
    spec = importlib.util.spec_from_file_location("i18n_under_test", DISPATCH / "i18n.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


I18N = load_i18n()
FR = json.loads((ROOT / "i18n" / "fr.json").read_text(encoding="utf-8"))
EN = json.loads((ROOT / "i18n" / "en.json").read_text(encoding="utf-8"))
PARAM = re.compile(r"\{(\d+)\}")


class Env:
    """Environment variables set for a test, restored afterwards."""
    def __init__(self, **kw):
        self.kw, self.old = kw, {}

    def __enter__(self):
        for k, v in self.kw.items():
            self.old[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return self

    def __exit__(self, *a):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class Langues(unittest.TestCase):
    def test_defaut_anglais(self):
        # lot 12a: the engine's default language is en (no MAESTRO_LANG, no instance config)
        with Env(MAESTRO_LANG=None, MAESTRO_INSTANCE=tempfile.gettempdir() + "/inexistant-i18n"):
            self.assertEqual(I18N.lang(), "en")
            self.assertEqual(I18N.t("core.tache_inconnue", "abc-1"), "Unknown task: abc-1")

    def test_francais_identique_aux_textes_actuels(self):
        # lot 12a: French pinned explicitly (it was the default before); assertions unchanged
        with Env(MAESTRO_LANG="fr", MAESTRO_INSTANCE=tempfile.gettempdir() + "/inexistant-i18n"):
            self.assertEqual(I18N.t("core.tache_inconnue", "abc-1"), "Tâche inconnue : abc-1")
            self.assertEqual(I18N.t("core.compte_rendu_vide"), "compte rendu vide")
            self.assertEqual(I18N.t("core.effort_low_refuse_regle_du_director"),
                             "effort « low » refusé : règle du Director, jamais low, pour aucun modèle. "
                             "Utiliser medium (ou rien : medium par défaut).")
            self.assertEqual(I18N.t("evt.fais_l_action_ou_pose_la").startswith("Fais l'action"), True)

    def test_anglais(self):
        with Env(MAESTRO_LANG="en"):
            self.assertEqual(I18N.lang(), "en")
            self.assertEqual(I18N.t("core.tache_inconnue", "abc-1"), "Unknown task: abc-1")
            self.assertEqual(I18N.t("core.compte_rendu_vide"), "empty report")

    def test_parametres(self):
        with Env(MAESTRO_LANG="fr"):
            # a parameter repeats, the order is free, an argument that contains "{1}" is not re-substituted
            self.assertEqual(I18N.t("core.tache_inconnue", "{1}"), "Tâche inconnue : {1}")
            self.assertEqual(I18N.t("core.compte", "a", "b"), "a (compte b)")
            self.assertEqual(I18N.t("core.compte", 3, None), "3 (compte None)")

    def test_accolades_laissees(self):
        # only {0}, {1}... are replaced (no str.format): the text of server.py keeps its "{...}"
        with Env(MAESTRO_LANG="fr"):
            self.assertIn("arguments={…}", I18N.t("srv2.fonctions_extra_name_arguments"))

    def test_cle_inconnue(self):
        with Env(MAESTRO_I18N_STRICT="1"):
            with self.assertRaises(KeyError) as cm:
                I18N.t("core.cle_qui_n_existe_pas")
            self.assertIn("core.cle_qui_n_existe_pas", str(cm.exception))
        with Env(MAESTRO_I18N_STRICT=None):
            self.assertEqual(I18N.t("core.cle_qui_n_existe_pas"), "core.cle_qui_n_existe_pas")

    def test_argument_manquant_strict(self):
        with Env(MAESTRO_LANG="fr", MAESTRO_I18N_STRICT="1"):
            with self.assertRaises(IndexError):
                I18N.t("core.compte", "a")
        with Env(MAESTRO_LANG="fr", MAESTRO_I18N_STRICT=None):
            self.assertEqual(I18N.t("core.compte", "a"), "a (compte {1})")

    def test_repli_et_catalogue_a_cote(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "fr.json").write_text(json.dumps({"x.a": "A fr {0}", "x.b": "B fr"}), encoding="utf-8")
            (d / "en.json").write_text(json.dumps({"x.a": "A en {0}"}), encoding="utf-8")
            with Env(MAESTRO_I18N=str(d), MAESTRO_LANG="en"):
                self.assertEqual(I18N.t("x.a", 1), "A en 1")
                self.assertEqual(I18N.t("x.b"), "B fr")  # key absent from en: fr, the last one asked
                self.assertEqual(sorted(I18N.variants("x.a")), ["A en {0}", "A fr {0}"])
            for unknown in ("de", "xx-YY", "../fr", " "):  # language without catalog: English, and said to be English
                with Env(MAESTRO_I18N=str(d), MAESTRO_LANG=unknown):
                    self.assertEqual((I18N.t("x.a", 2), I18N.lang(), I18N.locale()), ("A en 2", "en", "en"), unknown)
            for near in ("fr-FR", "fr_CA", "FR"):  # the main language when its region has no file
                with Env(MAESTRO_I18N=str(d), MAESTRO_LANG=near):
                    self.assertEqual((I18N.t("x.a", 2), I18N.lang()), ("A fr 2", "fr"), near)
            (d / "de.json").write_text(json.dumps({"x.b": "B de", "lang.locale": "de-AT"}), encoding="utf-8")
            with Env(MAESTRO_I18N=str(d), MAESTRO_LANG="de"):  # a file is enough; what it lacks is read in English first
                self.assertEqual([I18N.t("x.a", 2), I18N.t("x.b"), I18N.lang(), I18N.locale()], ["A en 2", "B de", "de", "de-AT"])
            (d / "de.json").unlink()
            (d / "en.json").write_text(json.dumps({"x.a": "A en bis {0}"}), encoding="utf-8")
            os.utime(d / "en.json", (1, 1))  # read again when the file changes
            with Env(MAESTRO_I18N=str(d), MAESTRO_LANG="en"):
                self.assertEqual(I18N.t("x.a", 3), "A en bis 3")

    def test_catalogues_trouves_a_cote_du_moteur(self):
        with Env(MAESTRO_I18N=None):
            self.assertEqual(I18N.catalogue_dir().resolve(), (ROOT / "i18n").resolve())


FRENCH = re.compile(r"[àâçéèêëîïôûùüœÀÂÇÉÈÊËÎÏÔÛÙÜŒ’«»]|\b(le|la|les|des|du|une|pour|est|dans|avec|pas|aucun|aucune|"
                    r"sans|plus|ou|et|au|aux|cette|ces|déjà|tâche|réunion|erreur|compte rendu)\b")
MARKERS = ("[réunion conclue]", "FICHIER:", "[événement]", "ATTENTE:", "REPRISE:", "QUESTION:")  # protocole : jamais traduit


class AnglaisSansFrancais(unittest.TestCase):
    def test_valeurs_core_evt_srv(self):
        bad = {}
        for k, v in EN.items():
            if k.split(".")[0] not in ("core", "evt", "srv", "srv2", "quota", "loops", "health", "push"):
                continue
            w = v
            for m in MARKERS:
                w = w.replace(m, " ")
            m = FRENCH.search(w)
            if m:
                bad[k] = (m.group(0), v[:80])
        self.assertEqual(bad, {})


def t_calls():
    """[(file, line, key, number of arguments | None if starred)] for each `i18n.t("<constant>", ...)` of the engine
    (also `i18n.tp`, the Producer's language, and `i18n.variants`)."""
    out = []
    files = sorted([*(ROOT / "dispatch").glob("*.py"), *(ROOT / "web").glob("*.py"), *(ROOT / "modules").glob("*/*.py")])
    for f in files:
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except SyntaxError:  # web/app.py requires Python 3.12 (nested f-strings)
            continue
        for n in ast.walk(tree):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("t", "tp", "variants")
                    and isinstance(n.func.value, ast.Name) and n.func.value.id == "i18n"):
                a = n.args
                if a and isinstance(a[0], ast.Constant) and isinstance(a[0].value, str):
                    out.append((f.relative_to(ROOT).as_posix(), n.lineno, a[0].value,
                                None if any(isinstance(x, ast.Starred) for x in a) else len(a) - 1))
    return out


@unittest.skipIf(sys.version_info < (3, 12), "web/app.py demande Python 3.12 pour être lu par ast")
class Cablage(unittest.TestCase):
    def test_chaque_appel_nomme_une_cle_et_ses_parametres(self):
        calls = t_calls()
        self.assertGreater(len(calls), 400)
        errors = []
        for f, line, key, nargs in calls:
            if key not in FR:
                errors.append(f"{f}:{line} clé inconnue {key}")
                continue
            need = max([int(x) + 1 for x in PARAM.findall(FR[key])] or [0])
            if nargs is not None and nargs < need:
                errors.append(f"{f}:{line} {key} attend {need} argument(s), {nargs} donné(s)")
        self.assertEqual(errors, [])

    def test_cles_du_moteur_toutes_utilisees(self):
        used = {k for _, _, k, _ in t_calls()}
        # keys kept whole in a table of a module (modules/speak/watch.py TEXTS)
        used |= {k for f in (ROOT / "modules").glob("*/*.py") for k in re.findall(r'"(m_\w+\.\w+)"', f.read_text(encoding="utf-8"))}
        used |= set(re.findall(r'"(card\.\w+)"', (ROOT / "dispatch" / "decision_card.py").read_text(encoding="utf-8")))  # its table TEXTS
        # sheet of the language: dispatch/i18n.py, and decision_card.py for the forms of a recommendation
        used |= set(re.findall(r'"(lang\.\w+)"', (ROOT / "dispatch" / "i18n.py").read_text(encoding="utf-8")))
        used |= {"lang." + k for k in re.findall(r"\{(rec_\w+)\}", (ROOT / "dispatch" / "decision_card.py").read_text(encoding="utf-8"))}
        used |= set(re.findall(r"i18n\.t\('(lang\.\w+)'\)", (ROOT / "web" / "static" / "win-boxes.js").read_text(encoding="utf-8")))
        # ui.* and html.*: browser texts (batch 10b); the other namespaces are read by Python only
        dead = [k for k in FR if k.split(".")[0] not in ("ui", "html") and k not in used]
        self.assertEqual(dead, [])

    def test_aucun_i18n_t_sans_import(self):
        for f in sorted([*(ROOT / "dispatch").glob("*.py"), *(ROOT / "web").glob("*.py"), *(ROOT / "modules").glob("*/*.py")]):
            text = f.read_text(encoding="utf-8")
            if "i18n.t(" in text and f.name != "i18n.py":
                self.assertTrue("import i18n" in text or '_Live("i18n")' in text, f.name)


@unittest.skipUnless(sys.platform != "win32", "core.py demande fcntl (Linux)")
class CoreEnAnglais(unittest.TestCase):
    """Rendering of a core.py message with MAESTRO_LANG=en, in a fresh process (core reads its language at call)."""

    def run_core(self, lang):
        with tempfile.TemporaryDirectory() as home:
            env = {**os.environ, "DISPATCH_HOME": home, "MAESTRO_INSTANCE": home + "/inst", "MAESTRO_I18N_STRICT": "1",
                   "HOME": home}
            env.pop("MAESTRO_LANG", None)
            if lang:
                env["MAESTRO_LANG"] = lang
            code = ("import sys; sys.path.insert(0, %r); import core\n"
                    "for f in (lambda: core.task_dir('zzz'), lambda: core.check_effort('low')):\n"
                    "    try: f()\n    except ValueError as e: print(e)\n") % str(DISPATCH)
            r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout.splitlines()

    def test_core_en_par_defaut_et_fr(self):
        # lot 12a: default en (was fr), French asked explicitly
        fr = self.run_core("fr")
        self.assertEqual(fr[0], "Tâche inconnue : zzz")
        self.assertTrue(fr[1].startswith("effort « low » refusé"))
        for lang in (None, "en"):
            en = self.run_core(lang)
            self.assertEqual(en[0], "Unknown task: zzz")
            self.assertTrue(en[1].startswith('effort "low" refused'), en[1])


if __name__ == "__main__":
    unittest.main()
