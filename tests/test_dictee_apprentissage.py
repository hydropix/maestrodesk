"""Dictation corrections learnt automatically (voice/corrections.py --propose / --refuse, refusals written by the
desk when the Director deletes an entry, modules/voice/dictee.py).
- a sighting counts once per dictation; at SEUIL distinct dictations the variant goes straight into the list
  ("auto": true), .bak, atomic write, permissions kept, JSON valid;
- never: a common word alone, a refused variant (deleted by the Director), a too long text, a conflict;
- the desk's deletion writes the refusals; concurrent writers (file lock) lose nothing.
Temporary folders only, never the real ~/.dispatch. Run: python3 -m unittest tests.test_dictee_apprentissage
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "voice"))
sys.path.insert(0, str(ROOT / "tests"))
import corrections  # noqa: E402
from test_dictee_trace import load_dictee  # noqa: E402

LIST = {"version": 1, "corrections": [
    {"de": ["Cloud Code"], "vers": "Claude Code", "ajoute": "2026-12-06", "vu": 3},
    {"de": ["home lab"], "vers": "homelab"}]}
CLI = [sys.executable, str(ROOT / "voice" / "corrections.py")]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="dictee-appr-")
        self.dir = Path(self.tmp.name)
        self.p = self.dir / "dictee-corrections.json"
        self.p.write_text(json.dumps(LIST, ensure_ascii=False, indent=2), encoding="utf-8")
        self.p.chmod(0o640)
        self.orig = self.p.read_bytes()
        self.old_dicts = corrections.SYSTEM_DICTS
        corrections.SYSTEM_DICTS = ()  # the host's word lists differ between machines
        self.env = dict(os.environ, MAESTRO_DICTEE_CORRECTIONS=str(self.p))
        for k in ("MAESTRO_DICTEE_REFUS", "MAESTRO_DICTEE_CANDIDATS", "MAESTRO_DICTEE_COMMUNS"):
            self.env.pop(k, None)
            os.environ.pop(k, None)

    def tearDown(self):
        corrections.SYSTEM_DICTS = self.old_dicts
        self.tmp.cleanup()

    def data(self):
        return json.loads(self.p.read_text(encoding="utf-8"))

    def cands(self):
        f = self.dir / "dictee-candidats.json"
        return json.loads(f.read_text(encoding="utf-8"))["candidats"] if f.exists() else []

    def propose(self, h, m, ctx):
        return corrections.propose(h, m, context=ctx, path=self.p)


class Promotion(Base):
    def test_seuil_dictees_distinctes(self):
        self.assertEqual(self.propose("Maïstro", "Maestro", "le Maïstro tourne"), ("counted", 1))
        self.assertEqual(self.propose("maïstro", "Maestro", "le Maïstro  tourne"), ("counted", 1))  # same dictation
        self.assertEqual(self.p.read_bytes(), self.orig)  # nothing written to the list yet
        c = self.cands()
        self.assertEqual((c[0]["de"], c[0]["vers"], c[0]["n"]), ("Maïstro", "Maestro", 1))
        self.assertEqual(c[0]["exemples"], ["le Maïstro tourne"])
        status, e = self.propose("Maïstro", "Maestro", "relance Maïstro ce soir")
        self.assertEqual(status, "added")
        self.assertEqual((e["de"], e["vers"], e["auto"]), (["Maïstro"], "Maestro", True))
        self.assertIn("ajoute", e)
        d = self.data()
        self.assertEqual(d["corrections"][:2], LIST["corrections"])  # the rest intact
        self.assertEqual(d["corrections"][2]["vers"], "Maestro")
        self.assertEqual(self.p.with_name(self.p.name + ".bak").read_bytes(), self.orig)
        self.assertEqual(self.p.stat().st_mode & 0o777, 0o640)
        self.assertEqual(len(self.p.read_text().splitlines()), 8)  # one entry per line
        self.assertEqual(self.cands(), [])  # promoted: no longer a candidate
        self.assertEqual([x.name for x in self.dir.iterdir() if x.name.endswith(".tmp")], [])
        # the voice service applies it right away
        self.assertEqual(corrections.Corrections(self.p)("le maïstro tourne")[0], "le Maestro tourne")
        self.assertEqual(self.propose("Maïstro", "Maestro", "x"), ("known", "Maestro"))

    def test_plusieurs_mots_et_mot_seul_rare(self):
        self.propose("Data Hub", "DataHub", "a")
        self.assertEqual(self.propose("data-hub", "DataHub", "b")[0], "added")
        self.propose("Kalvor", "Kalvort", "a")
        self.assertEqual(self.propose("Kalvor", "Kalvort", "b")[0], "added")  # rare single word: accepted

    def test_variante_ajoutee_a_l_entree_existante(self):
        self.propose("clode code", "Claude Code", "a")
        self.assertEqual(self.propose("clode code", "Claude Code", "b")[0], "added")
        d = self.data()
        self.assertEqual(len(d["corrections"]), 2)
        self.assertEqual(d["corrections"][0]["de"], ["Cloud Code", "clode code"])
        self.assertEqual(d["corrections"][0]["vu"], 3)

    def test_conflit(self):
        self.assertEqual(self.propose("home lab", "Home Lab Inc", "a"), ("conflict", "homelab"))
        self.assertEqual(self.p.read_bytes(), self.orig)
        self.assertEqual(self.cands(), [])

    def test_sans_contexte_une_fois_par_minute(self):
        self.assertEqual(self.propose("Unifaille", "UnifiHome", None), ("counted", 1))
        self.assertEqual(self.propose("Unifaille", "UnifiHome", None), ("counted", 1))

    def test_liste_absente_creee(self):
        self.p.unlink()
        self.propose("Maïstro", "Maestro", "a")
        self.assertEqual(self.propose("Maïstro", "Maestro", "b")[0], "added")
        self.assertEqual(self.data()["corrections"][0]["vers"], "Maestro")
        self.assertFalse(self.p.with_name(self.p.name + ".bak").exists())


class Refus(Base):
    def test_regles(self):
        for h, m in (("Cloud", "Claude"), ("son", "Sonnet"), ("SON", "Sonnet"), ("", "x"), ("abc", "ABC"),
                     ("un deux trois quatre cinq", "x")):
            with self.subTest(h):
                self.assertEqual(self.propose(h, m, "a")[0], "refused")
        self.assertEqual(self.p.read_bytes(), self.orig)
        self.assertEqual(self.cands(), [])

    def test_mots_courants_de_l_instance(self):
        (self.dir / "dictee-mots-courants.txt").write_text("# local\nkalvor  bidule\n", encoding="utf-8")
        self.assertEqual(self.propose("Kalvor", "Kalvort", "a")[0], "refused")
        self.assertEqual(self.propose("Kalvor Studio", "Kalvort Studio", "a")[0], "counted")

    def test_refus_jamais_reajoute(self):
        self.assertEqual(corrections.add_refus([("Kalvor", "Kalvort")], "refus", self.p), 1)
        self.assertEqual(corrections.add_refus([("KALVOR", "")], "refus", self.p), 0)  # no duplicate
        status, why = self.propose("kalvor", "Kalvort", "a")
        self.assertEqual(status, "refused")
        self.assertIn("refus", why)
        self.assertEqual(self.p.read_bytes(), self.orig)

    def test_suppression_par_le_bureau(self):
        d = load_dictee(self.p)
        d.delete(1, "homelab", ["home lab"])
        r = json.loads((self.dir / "dictee-refus.json").read_text(encoding="utf-8"))["refus"]
        self.assertEqual([(x["de"], x["vers"], x["origine"]) for x in r], [("home lab", "homelab", "suppression")])
        self.assertEqual(len(self.data()["corrections"]), 1)
        self.propose("home lab", "homelab", "a")
        self.assertEqual(self.propose("Home-Lab", "homelab", "b")[0], "refused")  # never comes back
        self.assertEqual(len(self.data()["corrections"]), 1)
        # a refusal file that cannot be read: the deletion does not happen
        (self.dir / "dictee-refus.json").write_text("{pas du json", encoding="utf-8")
        before = self.p.read_bytes()
        with self.assertRaises(ValueError):
            d.delete(0, "Claude Code", ["Cloud Code"])
        self.assertEqual(self.p.read_bytes(), before)


class Retouches(Base):
    """Lot 3: the Director's retouches before sending (corrections.edit_pairs / wrong_fixes, dictee.learn)."""

    def test_paires(self):
        ep = corrections.edit_pairs
        self.assertEqual(ep("relance Maïstro sur le serveur", "relance Maestro sur le serveur"), [("Maïstro", "Maestro")])
        self.assertEqual(ep("le ticket Kalvor dans data hub", "le ticket Kalvort dans DataHub"),
                         [("Kalvor", "Kalvort"), ("data hub", "DataHub")])
        self.assertEqual(ep("et haiku sonné", "et Haiku, Sonnet"), [("sonné", "Sonnet")])
        for a, b in (("les tâche du jour", "les tâches du jour"),       # plural
                     ("Claude Code est prêt", "claude code est prêt"),  # case only
                     ("on part demain matin", "on part ce soir"),       # rewritten passage
                     ("relance Maïstro", "relance Maïstro tout de suite"),  # insertion only
                     ("la beta est prête", "la bata est prête")):       # ... but see `applied` below
            with self.subTest(a):
                self.assertEqual(ep(a, b, ["beta"]) if "beta" in a else ep(a, b), [])

    def test_correction_defaite(self):
        fixes = [{"de": "bata", "vers": "beta"}, {"de": "cloud code", "vers": "Claude Code"}]
        self.assertEqual(corrections.wrong_fixes("la bata et Claude Code", fixes), ["bata"])
        self.assertEqual(corrections.wrong_fixes("la Beta et Claude Code", fixes), [])
        self.assertEqual(corrections.wrong_fixes("tout réécrit", fixes), [])  # heard text not back: not "faux"

    def test_learn(self):
        d = load_dictee(self.p)
        d._corrections().SYSTEM_DICTS = ()
        self.assertEqual(d.learn("relance Maestro", [{"said": "relance Maïstro"}]), [("Maïstro", "Maestro", "counted")])
        self.assertEqual(d.learn("relance Maestro", [{"said": "relance Maïstro"}]), [("Maïstro", "Maestro", "counted")])  # same message
        self.assertEqual(d.learn("Maestro, relance", [{"said": "Maïstro, relance"}])[0][2], "added")
        self.assertEqual(d.learn("sans dictée", [{"de": "a", "vers": "b"}]), [])     # no {said}: typed text
        self.assertEqual(d.learn("le son", [{"said": "le Son"}]), [])                 # case only
        self.assertEqual(d.learn("home lab ok", [{"de": "home lab", "vers": "homelab"}, {"said": "homelab ok"}]),
                         [("home lab", None, "faux")])
        self.assertEqual(self.data()["corrections"][1]["faux"], 1)
        self.assertEqual(d.learn("x", "pas une liste"), [])


class Regroupement(Base):
    """Lots 1-2: variants of one mishearing count together (corrections.core), whole names in retouches."""

    def test_noyau(self):
        c = lambda h, m: corrections.core(h, m, self.p)
        self.assertEqual(c("le cloud MD", "CLAUDE.md"), "cloud MD")
        self.assertEqual(c("de Cloud MD", "CLAUDE.md"), "Cloud MD")
        self.assertEqual(c("home lab", "homelab"), "home lab")          # the words make the name
        self.assertEqual(c("Cloud Code", "Claude Code"), "Cloud Code")  # "code" belongs to the meant text
        self.assertEqual(c("Maïstro est", "Maestro"), "Maïstro")
        self.assertEqual(c("data hub", "DataHub"), "data hub")

    def test_variantes_comptees_ensemble(self):
        self.assertEqual(self.propose("Cloud MD", "CLAUDE.md", "a"), ("counted", 1))
        self.assertEqual(self.propose("le cloud MD", "CLAUDE.md", "a"), ("counted", 1))   # same dictation
        status, e = self.propose("de Cloud MD", "CLAUDE.md", "b")
        self.assertEqual((status, e["de"], e["vers"]), ("added", ["Cloud MD"], "CLAUDE.md"))
        self.assertEqual(corrections.Corrections(self.p)("le cloud md est à jour")[0], "le CLAUDE.md est à jour")
        self.assertEqual(self.propose("le cloud", "Claude", "c")[0], "refused")   # a common word with an article

    def test_mots_ordinaires_trois_dictees(self):
        self.assertEqual(corrections.needed("coût API", self.p), corrections.SEUIL_PLAIN)
        self.assertEqual(corrections.needed("Claude Code", self.p), corrections.SEUIL)
        self.assertEqual(corrections.needed("homelab", self.p), corrections.SEUIL)
        self.assertEqual(self.propose("coûts à pays", "coût API", "a"), ("counted", 1))
        self.assertEqual(self.propose("coûts à pays", "coût API", "b"), ("counted", 2))
        self.assertEqual(self.propose("coûts à pays", "coût API", "c")[0], "added")

    def test_fusion_des_anciens_candidats(self):
        rows = [{"de": "Cloud MD", "vers": "CLAUDE.md", "n": 1, "dictees": ["a"], "premier": "2026-12-16", "exemples": ["x"]},
                {"de": "le cloud MD", "vers": "CLAUDE.md", "n": 1, "dictees": ["b"], "premier": "2026-12-15"},
                {"de": "de Cloud MD", "vers": "CLAUDE.md", "n": 1, "dictees": ["b"], "premier": "2026-12-17"},
                {"de": "Unifaille", "vers": "UnifiHome", "n": 1, "dictees": ["c"]}]
        (self.dir / "dictee-candidats.json").write_text(json.dumps({"version": 1, "candidats": rows}), encoding="utf-8")
        merged, promoted = corrections.merge_candidates(self.p)
        self.assertEqual((merged, [(e["de"], e["vers"]) for e in promoted]), (2, [(["Cloud MD"], "CLAUDE.md")]))
        self.assertEqual([r["de"] for r in self.cands()], ["Unifaille"])
        self.assertEqual(corrections.merge_candidates(self.p), (0, []))   # a second run changes nothing

    def test_fusion_sans_promotion(self):
        rows = [{"de": "le Maïstro", "vers": "Maestro", "n": 1, "dictees": ["a"]},
                {"de": "Maïstro", "vers": "Maestro", "n": 1, "dictees": ["a"]}]   # the same dictation
        (self.dir / "dictee-candidats.json").write_text(json.dumps({"version": 1, "candidats": rows}), encoding="utf-8")
        self.assertEqual(corrections.merge_candidates(self.p), (1, []))
        self.assertEqual([(r["de"], r["n"]) for r in self.cands()], [("Maïstro", 1)])
        self.assertEqual(self.propose("Maïstro", "Maestro", "b")[0], "added")

    def test_retouche_nom_entier(self):
        ep = lambda a, b: corrections.edit_pairs(a, b, path=self.p)
        self.assertEqual(ep("lance Cloud Code vite", "lance Claude Code vite"), [("Cloud Code", "Claude Code")])
        self.assertEqual(ep("le cloud code tourne", "le Claude Code tourne"), [("cloud code", "Claude Code")])
        self.assertEqual(ep("on a modifié le cloud MD hier", "on a modifié le CLAUDE.md hier"), [("cloud MD", "CLAUDE.md")])
        self.assertEqual(ep("les coûts à pays montent", "les coût API montent"), [("coûts à pays", "coût API")])
        self.assertEqual(ep("le cloud code tourne", "le Claude code tourne"), [("cloud", "Claude")])  # "code" not a name part

    def test_learn_nom_entier(self):
        d = load_dictee(self.p)
        d._corrections().SYSTEM_DICTS = ()
        self.assertEqual(d.learn("lance Claude Code", [{"said": "lance cloud code"}]), [("cloud code", "Claude Code", "known")])
        self.assertEqual(d.learn("le CLAUDE.md", [{"said": "le cloud MD"}]), [("cloud MD", "CLAUDE.md", "counted")])


class Journal(Base):
    """Lot 4: every dictated message (retouched or sent directly) is kept in the private journal, replayable."""

    def lines(self):
        f = self.dir / "dictee-retouches.jsonl"
        return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []

    def test_envoi_direct_et_retouche(self):
        d = load_dictee(self.p)
        d._corrections().SYSTEM_DICTS = ()
        self.assertEqual(d.learn("relance Maïstro", [{"said": "relance Maïstro"}]), [])   # direct send: nothing to learn
        d.learn("relance Maestro", [{"de": "home lab", "vers": "homelab"}, {"said": "relance Maïstro"}])
        d.learn("tapé à la main", [])                                                     # not dictated: no line
        got = self.lines()
        self.assertEqual([(x["said"], x["sent"], x["pairs"]) for x in got],
                         [("relance Maïstro", "relance Maïstro", []),
                          ("relance Maïstro", "relance Maestro", [["Maïstro", "Maestro", "counted"]])])
        self.assertEqual(got[1]["applied"], ["homelab"])
        self.assertEqual((self.dir / "dictee-retouches.jsonl").stat().st_mode & 0o777, 0o600)

    def test_taille_bornee(self):
        d = load_dictee(self.p)
        d.JOURNAL_MAX = 3000
        for i in range(40):
            d.journal(f"phrase {i} " + "x" * 50, "envoyé", [], [])
        f = self.dir / "dictee-retouches.jsonl"
        self.assertLessEqual(f.stat().st_size, 3000)
        got = self.lines()   # every line whole, the latest kept
        self.assertTrue(got[-1]["said"].startswith("phrase 39 "))
        self.assertGreaterEqual(len(got), 8)

    def test_rejeu(self):
        d = load_dictee(self.p)
        d._corrections().SYSTEM_DICTS = ()
        corrections.SYSTEM_DICTS = ()
        d.journal("lance cloud code", "lance Claude Code", [], [])     # known already
        d.journal("le Zorbak tourne", "le Zorbac tourne", [], [])
        d.journal("et le Zorbak", "et le Zorbac", [], [])
        d.journal("pas du json", "", [], [])
        sys.path.insert(0, str(ROOT / "voice"))
        import backfill
        n, counts = backfill.replay(self.dir / "dictee-retouches.jsonl", self.p)
        self.assertEqual((n, counts), (3, {"known": 1, "counted": 1, "added": 1}))
        self.assertEqual(backfill.replay(self.dir / "dictee-retouches.jsonl", self.p)[1], {"known": 3})  # once per message
        self.assertEqual(self.data()["corrections"][-1]["de"], ["Zorbak"])


class AVerifier(Base):
    """Lot 5: the instance's vocabulary (5b) and the list to check of the « Dictée » tab (5a)."""

    def setUp(self):
        super().setUp()
        sys.path.insert(0, str(ROOT / "voice"))
        import backfill
        self.bf = backfill
        self.sessions = self.dir / "sessions"
        self.sessions.mkdir()

    def test_vocabulaire(self):
        (self.dir / "dictee-vocabulaire.txt").write_text("# studio\nKalvort\ncoût API  # term\nKalvort\n", encoding="utf-8")
        self.assertEqual(corrections.vocabulary(self.p), ["Kalvort", "coût API"])
        self.assertEqual(corrections.needed("coût API", self.p), corrections.SEUIL)   # a term of the vocabulary is a name
        common = corrections.common_words(self.p)
        # the reply does not repeat the name: the vocabulary is the target
        self.assertEqual(self.bf.pairs("relance Kalvor ce soir", "D'accord, je relance.", common, ["Kalvort"]),
                         {("Kalvor", "Kalvort")})
        self.assertEqual(self.bf.pairs("relance Kalvort", "Je relance.", common, ["Kalvort"]), set())   # already right

    def test_suspects(self):
        self.propose("Zorbak", "Zorbac", "le Zorbak tourne")                     # pending candidate
        d = load_dictee(self.p)
        d.journal("on sort et d'or demain", "on sort dehors demain", [], [])      # refused retouche (rewritten)
        d.journal("relance Maïstro", "relance Maestro", [], [])                   # learnt: not a suspect
        (self.dir / "dictee-vocabulaire.txt").write_text("Brindaloo\n", encoding="utf-8")
        (self.dir / "dictee-mots-courants.txt").write_text("tourne\n", encoding="utf-8")   # a host word list would hold it
        lines = [{"type": "user", "message": {"content": f"[voice] le brindalou {i} tourne"}} for i in range(2)]
        (self.sessions / "s.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
        old = self.bf.OOV_MIN_DICT
        self.bf.OOV_MIN_DICT = 0   # unknown words: only with a real word list on the host
        try:
            rows = self.bf.write_suspects([self.sessions], self.p, self.dir / "dictee-retouches.jsonl")
        finally:
            self.bf.OOV_MIN_DICT = old
        got = {r["de"]: (r["vers"], r["source"], r["n"]) for r in rows}
        self.assertEqual(got["Zorbak"], ("Zorbac", "candidat", 1))
        self.assertEqual(got["et d'or"], ("dehors", "retouche", 1))
        self.assertEqual(got["brindalou"], ("Brindaloo", "inconnu", 2))
        self.assertNotIn("Maïstro", got)
        self.assertNotIn("tourne", got)   # a common word
        f = self.dir / "dictee-suspects.json"
        self.assertEqual(f.stat().st_mode & 0o777, 0o600)
        pub = {x["de"]: x for x in d.public()["suspects"]}
        self.assertEqual(pub["Zorbak"]["exemples"], ["le Zorbak tourne"])
        # Correct: joins the list, no longer shown; Ignore: refusals, no longer shown nor learnt
        e = d.add("Zorbak", "Zorbac")
        self.assertEqual((e["de"], e["vers"], "auto" in e), (["Zorbak"], "Zorbac", False))
        self.assertEqual(corrections.Corrections(self.p)("le zorbak")[0], "le Zorbac")
        d.ignore("et d'or")
        self.assertEqual(sorted(x["de"] for x in d.public()["suspects"]), ["brindalou"])
        self.assertEqual(self.propose("et d'or", "dehors", "x")[0], "refused")
        rows = self.bf.suspects([self.sessions], self.p, self.dir / "dictee-retouches.jsonl")
        self.assertEqual([r["de"] for r in rows], [])   # already listed or refused; no unknown-word source here

    def test_suspects_elisions(self):
        """Source "inconnu": elisions and hyphens are cut before the word lists (« J'ai », « Peux-tu », « n'est »)."""
        (self.dir / "dictee-vocabulaire.txt").write_text("Sonnet\n", encoding="utf-8")
        (self.dir / "dictee-mots-courants.txt").write_text("avais interface peux relance\n", encoding="utf-8")
        common = corrections.common_words(self.p)
        self.assertEqual(self.bf._unknown_parts("J'avais", common, " "), [])
        self.assertEqual(self.bf._unknown_parts("l’interface", common, " "), [])
        self.assertEqual(self.bf._unknown_parts("Peux-tu", common, " "), [])
        self.assertEqual(self.bf._unknown_parts("n'est", common, " "), [])
        self.assertEqual(self.bf._unknown_parts("va-t-il", common, " "), [])
        self.assertEqual(self.bf._unknown_parts("jusqu'au", common, " "), [])
        self.assertEqual(self.bf._unknown_parts("l'interface-Zorbix", common, " "), ["Zorbix"])
        self.assertEqual(self.bf._unknown_parts("d'Zorbix", common, " le zorbix "), [])   # repeated by the reply
        self.assertEqual(self.bf._unknown_parts("Zorbak'tal", common, " "), ["Zorbak'tal"])   # not an elision
        lines = [{"type": "user", "message": {"content": f"[voice] J'avais relance {i}, peux-tu voir l'interface "
                                                          f"et le d'Zorbix ?"}} for i in range(2)]
        (self.sessions / "s.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
        old = self.bf.OOV_MIN_DICT
        self.bf.OOV_MIN_DICT = 0
        try:
            rows = self.bf.suspects([self.sessions], self.p)
        finally:
            self.bf.OOV_MIN_DICT = old
        got = {r["de"]: (r["vers"], r["source"]) for r in rows}
        self.assertEqual(got, {"Zorbix": ("", "inconnu")})   # the part only; no false match with « Sonnet »

    def test_ajout_regles(self):
        d = load_dictee(self.p)
        with self.assertRaises(ValueError):
            d.add("Cloud Code", "Claude")          # already corrected
        for de, vers in (("", "x"), ("x", ""), ("abc", "ABC"), ("un deux trois quatre cinq", "x"), ("a" * 81, "b")):
            with self.subTest(de):
                with self.assertRaises(ValueError):
                    d.add(de, vers)
        self.assertEqual(self.p.read_bytes(), self.orig)
        d.add("clode code", "Claude Code")
        self.assertEqual(self.data()["corrections"][0]["de"], ["Cloud Code", "clode code"])
        self.assertEqual(self.p.with_name(self.p.name + ".bak").read_bytes(), self.orig)


class LigneDeCommande(Base):
    def run_cli(self, *args):
        return subprocess.run(CLI + list(args), capture_output=True, text=True, timeout=30, env=self.env)

    def test_propose_refuse(self):
        out = self.run_cli("--propose", "Maïstro", "Maestro", "--context", "le Maïstro tourne")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("1 dictation", out.stdout)
        out = self.run_cli("--propose", "Maïstro", "Maestro", "--context", "autre phrase", "--file", str(self.p))
        self.assertIn("added to the list", out.stdout)
        out = self.run_cli("--propose", "Cloud", "Claude")
        self.assertEqual(out.returncode, 2)
        self.assertIn("common word", out.stderr)
        out = self.run_cli("--refuse", "Kalvor", "Kalvort")
        self.assertEqual((out.returncode, out.stdout.strip()), (0, '"Kalvor": added to the refusals'))
        self.assertEqual(self.run_cli("--propose", "Kalvor", "Kalvort").returncode, 2)
        self.assertEqual(self.run_cli("--faux", "Maïstro").returncode, 0)
        self.assertEqual(self.data()["corrections"][2]["faux"], 1)
        self.assertNotEqual(self.run_cli("--faux", "x", "--propose", "a", "b").returncode, 0)  # one action at a time

    def test_ecrivains_concurrents(self):
        """Ten processes at once (Maestro and the desk share the file lock): nothing lost, one entry."""
        with ThreadPoolExecutor(10) as ex:
            outs = list(ex.map(lambda i: self.run_cli("--propose", "Data Hub", "DataHub", "--context", f"d{i}"),
                               range(10)))
        self.assertTrue(all(o.returncode == 0 for o in outs), [o.stderr for o in outs])
        self.assertEqual(sum("added to the list" in o.stdout for o in outs), 1)
        d = self.data()
        self.assertEqual([e["vers"] for e in d["corrections"]], ["Claude Code", "homelab", "DataHub"])
        self.assertEqual(d["corrections"][2]["de"], ["Data Hub"])


if __name__ == "__main__":
    unittest.main()
