"""Module `speak`, text part (modules/speak/speak_text.py, speak_fr.py): what is read of a Producer message, and its
numbers in full letters. Pure, also on Windows. Run: python3 -m unittest tests.test_speak_text"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in ("dispatch", "modules/speak"):
    sys.path.insert(0, str(ROOT / p))
import speak_fr as fr  # noqa: E402
import speak_text as st  # noqa: E402

MESSAGE = """## État du lot

C'est **fusionné** : 38 % du quota, reset à 18:20. <!-- suggestion: Lance la suite -->

Les tests passent dans `tests/run.sh rapide`, voir [la PR](https://github.com/o/r/pull/7) ou https://example.com/x?a=1.

```sh
rm -rf SECRETCODE
```

| Fichier | État |
|---|---|
| CELLULE | ok |

- Le module `speak` tourne ;
- 2 fichiers modifiés dans C:\\Users\\x\\projet\\a.py et ~/web/app.py.

FICHIER: /home/x/rapport.md
OUVRIR: /home/x/image.png

Il reste 1 tâche.

---
- Dépôt : hydro
- [ ] PIEDDELISTE
"""


def said(source, words=None):
    return st.plan(source, "fr", words)


class Numbers(unittest.TestCase):
    def check(self, table):
        for src, want in table.items():
            with self.subTest(src):
                self.assertEqual(fr.normalise(src), want)

    def test_cardinals(self):
        for n, want in {0: "zéro", 1: "un", 16: "seize", 17: "dix-sept", 21: "vingt et un", 22: "vingt-deux", 70: "soixante-dix",
                        71: "soixante et onze", 77: "soixante-dix-sept", 80: "quatre-vingts", 81: "quatre-vingt-un", 90: "quatre-vingt-dix",
                        91: "quatre-vingt-onze", 99: "quatre-vingt-dix-neuf", 100: "cent", 101: "cent un", 180: "cent quatre-vingts", 200: "deux cents",
                        201: "deux cent un", 1000: "mille", 1999: "mille neuf cent quatre-vingt-dix-neuf", 2026: "deux mille vingt-six",
                        80000: "quatre-vingt mille", 200000: "deux cent mille", 1000000: "un million", 200000000: "deux cents millions",
                        3000000001: "trois milliards un"}.items():
            self.assertEqual(fr.cardinal(n), want)
        self.assertEqual([fr.cardinal(n, True) for n in (1, 21, 71, 81, 101)],
                         ["une", "vingt et une", "soixante et onze", "quatre-vingt-une", "cent une"])
        for n in range(3000):
            self.assertNotRegex(fr.cardinal(n), r"\d|  |^ | $")

    def test_ordinals(self):
        self.check({"le 1er lot": "le premier lot", "la 1re fois": "la première fois", "la 1ère page": "la première page", "les 1ers": "les premiers",
                    "2e essai": "deuxième essai", "le 4ème": "le quatrième", "le 5e": "le cinquième", "le 9e": "le neuvième", "le 21e": "le vingt et unième",
                    "le 80e": "le quatre-vingtième"})

    def test_times(self):
        self.check({"à 14h30": "à quatorze heures trente", "à 14 h 30": "à quatorze heures trente", "à 18:20": "à dix-huit heures vingt",
                    "à 8h": "à huit heures", "à 1h": "à une heure", "à 21:05": "à vingt et une heures cinq", "00:00": "zéro heure",
                    "1 h 30 min": "une heure trente", "14:30:05": "quatorze heures trente minutes cinq secondes", "36 h": "trente-six heures",
                    "5h 38 %": "cinq heures trente-huit pour cent", "13:01": "treize heures une", "16:9": "seize : neuf"})

    def test_dates(self):
        self.check({"le 23/12/2026": "le vingt-trois décembre deux mille vingt-six", "2026-12-01": "premier décembre deux mille vingt-six",
                    "reset 30/12 00:00": "reset trente décembre zéro heure", "le 10/12": "le dix décembre", "10/12 tests": "dix sur douze tests",
                    "le 1 mai 2027": "le premier mai deux mille vingt-sept", "2026-12-23 14:05": "vingt-trois décembre deux mille vingt-six à quatorze heures cinq",
                    "31/02/26": "trente et un février deux mille vingt-six", "24/7": "vingt-quatre sur sept", "3/4": "trois quarts"})

    def test_percent_and_units(self):
        self.check({"38 %": "trente-huit pour cent", "0,6 %/min": "zéro virgule six pour cent par minute", "219 Mo": "deux cent dix-neuf mégaoctets",
                    "1 Go": "un gigaoctet", "1,5 Go": "un virgule cinq gigaoctet", "2,5 Go": "deux virgule cinq gigaoctets", "3.5 GB": "trois virgule cinq gigaoctets",
                    "0,16 s": "zéro virgule seize seconde", "1 s": "une seconde", "21 min": "vingt et une minutes", "250 ms": "deux cent cinquante millisecondes",
                    "90 km/h": "quatre-vingt-dix kilomètres-heure", "20 °C": "vingt degrés", "12,50 €": "douze euros cinquante", "$20": "vingt dollars",
                    "80 €": "quatre-vingts euros", "150k": "cent cinquante mille", "1k": "mille", "3 M€": "trois millions d'euros", "12 m²": "douze mètres carrés",
                    "100 Mo/s": "cent mégaoctets par seconde", "60 fps": "soixante images par seconde", "80 k": "quatre-vingt mille"})

    def test_others(self):
        self.check({"12 500 lignes": "douze mille cinq cents lignes", "1 234 567": "un million deux cent trente-quatre mille cinq cent soixante-sept",
                    "3,14": "trois virgule quatorze", "2,05": "deux virgule zéro cinq", "v4.0.1": "version quatre point zéro point un",
                    "Opus 5.6": "Opus cinq point six", "PR #124": "PR numéro cent vingt-quatre", "n° 5": "numéro cinq", "5-10 min": "cinq à dix minutes",
                    "5,5 à 6 fois": "cinq virgule cinq à six fois", "de 2024–2026": "de deux mille vingt-quatre à deux mille vingt-six",
                    "-5 degrés": "moins cinq degrés", "RTX 4090": "RTX quatre mille quatre-vingt-dix", "Q4": "Q quatre", "GPT-4": "GPT quatre",
                    "x2": "fois deux", "2x plus": "deux fois plus", "1920x1080": "mille neuf cent vingt par mille quatre-vingts", "≈ 30": "environ trente",
                    "< 10": "moins de dix", "1 tâche": "une tâche", "21 images": "vingt et une images", "1 fichier": "un fichier", "1 question": "une question",
                    "007": "zéro zéro sept", "app.js": "app point js", "06 12 34 56 78": "zéro six, douze, trente-quatre, cinquante-six, soixante-dix-huit",
                    "A & B": "A et B", "21,5/24 Go": "vingt et un virgule cinq sur vingt-quatre gigaoctets", "(+0,6 %/min)": "( plus zéro virgule six pour cent par minute)",
                    "7/24 Go": "sept sur vingt-quatre gigaoctets", "1 + 1 = 2": "un plus un égale deux", "par ex. ici, etc.": "par exemple ici, et cetera."})

    def test_no_digit_left(self):
        odd = ("²", "½ tasse", "①", "1.2.3.4:8080", "12345678901234567", "1e9", "3D", "2,", "a1b2c3", "٣", "10:75", "99/99/99", "0,0", "1/0", "5 -", "4.", "1,234.56",
               "0001-1", "24:00", "1st", "--9", "x9y", "5%5", "9€9", "1 000 000 000 000", "12h75", "x" * 500 + "1")
        for s in (*odd, MESSAGE):
            out = fr.normalise(s)
            self.assertFalse(any(c.isnumeric() for c in out), (s, out))
            self.assertNotIn("  ", out)


class Reading(unittest.TestCase):
    def test_message(self):
        p = said(MESSAGE)
        text = " ".join(p["sentences"])
        self.assertEqual(" ".join(p["sentences"][:p["first"]]),
                         "État du lot. C'est fusionné : trente-huit pour cent du quota, reset à dix-huit heures vingt.")
        for gone in ("SECRETCODE", "CELLULE", "PIEDDELISTE", "suggestion", "Lance", "http", "github", "Users", "rapport", "image", "FICHIER", "OUVRIR",
                     "**", "`", "#", "|", "Dépôt", "run.sh", "~"):
            self.assertNotIn(gone, text)
        for kept in ("la PR", "Le module speak tourne.", "deux fichiers modifiés dans et.", "Il reste une tâche."):
            self.assertIn(kept, text)
        self.assertFalse(p["cut"])

    def test_rule_followed_by_prose_is_kept(self):
        self.assertIn("La suite compte.", " ".join(said("Un début assez long pour compter.\n\n---\n\nLa suite compte.")["sentences"]))
        self.assertEqual(said("Un début.\n\n---\n**Machines**\n- a\n- b\n\n---\n1. c")["sentences"], ["Un début."])
        self.assertIn("Fin", " ".join(said("Début.\n\n---\n- a\n\nFin de la réponse, avec une phrase.")["sentences"]))

    def test_first_paragraph(self):
        p = said("Voici les points :\n\n- le premier point de la liste\n- le second point de la liste\n\nEt voilà la fin du message.")
        self.assertEqual(p["sentences"][p["first"]:], ["Et voilà la fin du message."])
        p = said("```\ncode\n```\n\nPremier paragraphe lisible.\n\nSecond paragraphe lisible.")
        self.assertEqual((p["sentences"][0], p["first"]), ("Premier paragraphe lisible.", 1))
        self.assertEqual(said("Un seul paragraphe.")["first"], 1)

    def test_nothing_to_read(self):
        for s in ("", None, "```\nx\n```", "<!-- x -->", "| a |\n|---|", "https://example.com", "---", "FILE: /a/b.png", "✅", "...", "<!-- jamais fermé"):
            self.assertEqual(said(s), {"sentences": [], "first": 0, "cut": False}, repr(s))

    def test_inline(self):
        for src, want in {
            "Voir `a/b.py` (`/etc/x`).": "Voir.", "La branche `main` est à jour": "La branche main est à jour", "`rm -rf --no x`, puis": "puis",
            "et/ou": "et/ou", "le 12/05/2026": "le 12/05/2026", "fichier src/web/app.js modifié": "fichier modifié", "commit 12caee4 poussé": "commit poussé",
            "tâche 1223-152950-ae64 finie": "tâche finie", "Voir <https://a.example/x>.": "Voir.", "*un* **deux** _trois_ ~~quatre~~": "un deux trois quatre",
            "A → B": "A, B", "C'est prêt ✅": "C'est prêt", "20 °C": "20 °C", "\\\\srv\\part\\x fini": "fini", "matin/midi/soir": "matin/midi/soir",
            "tape /clear ici": "tape ici", "la façade": "la façade", "%USERPROFILE%\\x ok": "ok", "le prix <b>net</b>": "le prix net",
        }.items():
            with self.subTest(src):
                self.assertEqual(st.inline(src, {}), want)

    def test_table_without_bars(self):
        self.assertEqual(said("Avant le tableau, une phrase.\n\na | b\n--- | ---\n1 | 2\n\nAprès le tableau, une phrase.")["sentences"],
                         ["Avant le tableau, une phrase.", "Après le tableau, une phrase."])

    def test_pronunciations(self):
        w = st.words_of({"MaestroDesk": "Maestro desk", "homelab": "homme lab", "PR": "pé erre", "RTX 4090": "carte quarante quatre-vingt-dix",
                         "bad": 5, "": "x", "long": "y" * 300})
        self.assertEqual(sorted(w), ["MaestroDesk", "PR", "RTX 4090", "homelab"])
        self.assertEqual(st.pronounce("MaestroDesk, Homelab, PR et pr, RTX 4090, PRs", w),
                         "Maestro desk, homme lab, pé erre et pr, carte quarante quatre-vingt-dix, PRs")
        self.assertEqual(said("La `PR` est sur le homelab.", w)["sentences"], ["La pé erre est sur le homme lab."])
        self.assertEqual(st.words_of(["x"]), {})

    def test_sentences(self):
        self.assertEqual(st.sentences("Oui. C'est terminé pour aujourd'hui. La suite demain, vers midi."),
                         ["Oui. C'est terminé pour aujourd'hui.", "La suite demain, vers midi."])
        long = "un mot, " * 60 + "fin."
        parts = st.sentences(long)
        self.assertTrue(all(len(x) <= st.MAX_SENTENCE for x in parts))
        self.assertEqual(" ".join(parts), long)
        self.assertTrue(all(len(x) <= st.MAX_SENTENCE for x in st.sentences("a" * 1000)))

    def test_numbered_list(self):
        self.assertEqual(said("Deux points à trancher ce soir :\n1. Budget du mois : 1 200 €\n2. Date de la réunion du lot")["sentences"],
                         ["Deux points à trancher ce soir.", "un, Budget du mois : mille deux cents euros.", "deux, Date de la réunion du lot."])

    def test_limits(self):
        p = said("Une phrase de longueur moyenne pour remplir. " * 1000)
        self.assertTrue(p["cut"])
        self.assertLessEqual(sum(map(len, p["sentences"])), st.MAX_TEXT)
        self.assertGreater(len(p["sentences"]), 50)
        self.assertEqual(p["first"], len(p["sentences"]))

    def test_fast_on_hostile_text(self):
        import time
        for s in ("[" * 60000, "a/" * 30000, "*" * 60000, "1 " * 30000, "`" * 60000, "(" * 60000, "<!--" * 15000, "|-" * 30000, "a" * 60000, "1" * 60000,
                  "a.b" * 20000, "1," * 30000, "\n" * 60000, "- a\n" * 15000 + "---\n" * 100, "C:\\" * 20000, " " * 60000 + "x", "<a" * 30000, "[a](" * 15000):
            t1 = time.time()
            said(s)
            self.assertLess(time.time() - t1, 3, s[:6])

    def test_language(self):
        for bad in ("xx", "", "../x", None, "text"):
            with self.assertRaises(ValueError):
                st.plan("Bonjour", bad)

    def test_no_final_mark_twice(self):
        for s in said(MESSAGE)["sentences"]:
            self.assertTrue(re.search(r"[.!?…]$", s), s)
            self.assertNotRegex(s, r"[,;:]\.|\.\.|\s[.,]")


if __name__ == "__main__":
    unittest.main()
