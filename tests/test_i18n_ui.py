"""Desk texts in the browser (lot 10b, docs/i18n.md#desk): with MAESTRO_LANG=en the desk and the phone
show no French (French function words searched in the visible text and in title / placeholder / aria-label / alt of
every element, after opening the main windows), no console error or warning (unknown key: console.error in strict
mode), a few English labels of en.json; with MAESTRO_LANG=fr the current French labels. Data of the test (tasks,
decisions) is written in English, so that only the interface is checked.
Headless Chromium through CDP (test_layout.Cdp), real web/app.py (test_decisions.Server).
Screenshots: MAESTRO_SHOTS=<folder> saves the desk and the phone (i18n-<lang>-desk.png, i18n-<lang>-phone.png).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_i18n_ui"""
import base64
import json
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_decisions as td  # noqa: E402
import test_layout as tl  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
# English texts as the page shows them with the default titles (lot 12a: {user} / {assistant} filled on the server)
PERSONA = {"{user}": "Director", "{assistant}": "Producer", "{USER}": "DIRECTOR", "{ASSISTANT}": "PRODUCER"}


def shown(v):
    for a, b in PERSONA.items():
        v = v.replace(a, b)
    return v


EN = {k: shown(v) for k, v in json.loads((ROOT / "i18n" / "en.json").read_text(encoding="utf-8")).items()}
FR = json.loads((ROOT / "i18n" / "fr.json").read_text(encoding="utf-8"))
# Installed before any script of the page: errors, rejections, console.error / console.warn
WATCH = """window.__errs = [];
addEventListener('error', (e) => window.__errs.push('error: ' + (e.message || e.target?.src || '?')), true);
addEventListener('unhandledrejection', (e) => window.__errs.push('rejection: ' + String(e.reason)));
for (const lv of ['error', 'warn']) { const f = console[lv]; console[lv] = (...a) => { window.__errs.push(lv + ': ' + a.map(String).join(' ')); f.apply(console, a); }; }"""
# Every text a user can read: visible text, plus the tooltips / placeholders / labels of all elements
TEXTS = """(() => { const out = [document.body.innerText];
  for (const el of document.querySelectorAll('[title],[placeholder],[aria-label],[alt]'))
    for (const a of ['title', 'placeholder', 'aria-label', 'alt']) if (el.getAttribute(a)) out.push(el.getAttribute(a));
  return out.join('\\n'); })()"""
# French words that never occur in English UI text (accented letters are checked apart)
FRENCH = re.compile(r"\b(le|la|les|des|du|une|un|pour|est|dans|avec|pas|sur|aucun|aucune|et|au|aux|ce|cette|ces|sans|"
                    r"vers|tout|tous|fermer|ouvrir|annuler|envoyer|tâche|tâches|réunion|boîte|fiche|fiches|décider|"
                    r"en cours|attente|rien|depuis|jamais|écrire|joindre|historique|mémoire|plan du bureau)\b", re.I)
ACCENTS = re.compile("[àâçéèêëîïôûùüœÀÂÇÉÈÊËÎÏÔÛÙÜŒ«»]")
# Plus every word of 4 letters or more found in the French texts of the desk and never in the English ones
# (catches the unaccented words a list misses: « contexte », « Suivante »…)
WORD = re.compile(r"[A-Za-zÀ-ÿ]{4,}")
FR_ONLY = ({w.lower() for k, v in FR.items() if k.startswith(("ui.", "html.")) for w in WORD.findall(v)}
           - {w.lower() for v in EN.values() for w in WORD.findall(v)})


def english_data(s):
    """Tasks and decisions written in English: what is left in French can only come from the interface."""
    h = s.home
    q1 = td.make_task(h, 1, "Two options.\n\nQUESTION: Which database for the site?\nA: SQLite — simple\nB: Postgres — robust\n"
                            "Recommendation: A", project="website")
    td.make_task(h, 2, "Build done, all green.", project="mobile-app", machine="pc2")
    for tid in (q1,):
        meta = h / "tasks" / tid / "meta.json"
        m = json.loads(meta.read_text(encoding="utf-8"))
        m.update(title="Pick the database", prompt_preview="Pick the database")
        meta.write_text(json.dumps(m), encoding="utf-8")
    s.set_loops([td.loop("backup", "Keep backups 30 or 90 days?", recommendation="B", project="website")])


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Base(unittest.TestCase):
    LANG = "en"

    def setUp(self):
        self.s = td.Server()
        self.s.env["MAESTRO_LANG"] = self.LANG
        english_data(self.s)
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="i18n-ui-cdp-")
        self.b = tl.Cdp(self.prof.name)
        self.b.page("Page.enable")
        self.b.page("Page.addScriptToEvaluateOnNewDocument", source=WATCH)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def load(self, w=1600, h=1000, mobile=False):
        b = self.b
        b.screen(w, h, mobile)
        b.goto(self.s.base + "/")
        b.wait("!!window.Maestro?.modules?.ready && document.getElementById('net-led').className.includes('led-t')", 30)
        time.sleep(1.5)  # a few polls: PC cards, decision windows

    def shot(self, name):
        if td.SHOTS:
            Path(td.SHOTS).mkdir(parents=True, exist_ok=True)
            Path(td.SHOTS, f"i18n-{self.LANG}-{name}.png").write_bytes(
                base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

    def open_all(self):
        """Opens the main windows of the desk: history, memory, journal, a task."""
        b = self.b
        for sel, ready in (("#hist-btn", ".hist-row, .win"), ("#mem-btn", ".mem-tab"), ("#jr-btn", ".jr-main, .win")):
            if b.js(f"!!document.querySelector('{sel}') && !document.querySelector('{sel}').hidden"):
                b.js(f"document.querySelector('{sel}').click()")
                b.wait(f"!!document.querySelector('{ready}')", 10)
                time.sleep(0.4)
        for tab in b.js("[...document.querySelectorAll('.mem-tab')].map((x) => x.dataset.memTab)") or []:
            b.js(f"document.querySelector('.mem-tab[data-mem-tab=\"{tab}\"]').click()")
            time.sleep(0.3)

    def texts(self):
        return self.b.js(TEXTS)

    def errs(self):
        return self.b.js("window.__errs")


class English(Base):
    def assert_english(self, text):
        bad = sorted({m.group(0).lower() for m in FRENCH.finditer(text)} | {w.lower() for w in WORD.findall(text) if w.lower() in FR_ONLY})
        acc = sorted(set(ACCENTS.findall(text)))
        ctx = [line for line in text.splitlines() if FRENCH.search(line) or ACCENTS.search(line)][:15]
        self.assertEqual((bad, acc), ([], []), "French in the English desk:\n" + "\n".join(ctx))

    def test_bureau(self):
        b = self.b
        self.load()
        self.assertEqual(b.js("document.documentElement.lang"), "en")
        self.assertEqual(b.js("i18n.lang + ' ' + i18n.locale"), "en en-GB")
        self.assertEqual(b.js("document.getElementById('msg').placeholder"), EN["html.ecrire_au_producer"])
        self.assertEqual(b.js("document.getElementById('lb-plan').textContent"), "On the map")
        self.assertEqual(b.js("Maestro.modules.get ? typeof i18n.t : ''"), "function")
        self.assertIn("Producer memory", b.js("document.getElementById('mem-btn').title"))
        b.wait("!!document.querySelector('.adwin')", 15)
        self.shot("desk")
        self.assert_english(self.texts())
        self.open_all()
        self.assert_english(self.texts())
        self.assertEqual(self.errs(), [])

    def test_telephone(self):
        b = self.b
        self.load(390, 844, mobile=True)
        self.shot("phone")
        self.assert_english(self.texts())
        b.js("document.getElementById('ph-menu-btn').click()")
        b.wait("!!document.querySelector('[data-ph=\"hist\"]')")
        self.assert_english(self.texts())
        self.shot("phone-menu")
        self.assertEqual(self.errs(), [])

    def test_module_t(self):
        # desk.t is the same function as i18n.t (Maestro.modules registry)
        b = self.b
        self.load()
        got = b.js("""(() => { let r; Maestro.modules.define('i18n-probe', (desk) => { r = [desk.t('html.joindre'), desk.lang, desk.locale]; });
                     return r; })()""")
        self.assertEqual(got, [EN["html.joindre"], "en", "en-GB"])


class French(Base):
    LANG = "fr"

    def test_bureau(self):
        b = self.b
        self.load()
        self.assertEqual(b.js("document.documentElement.lang"), "fr")
        self.assertEqual(b.js("document.getElementById('msg').placeholder"), "Écrire au Producer…")
        self.assertEqual(b.js("document.getElementById('lb-plan').textContent"), "Sur le plan")
        self.assertEqual(b.js("document.getElementById('hist-btn').title"), "Historique des tâches, terminées comprises")
        self.assertIn("en cours", b.js("document.getElementById('c-run').textContent"))
        # multi-line tooltip of index.html (&#10;) kept
        self.assertIn("\n", b.js("document.querySelector('[title^=\"Raccourcis\"]')?.title || ''"))
        self.open_all()
        self.assertEqual(self.errs(), [])


if __name__ == "__main__":
    unittest.main()
