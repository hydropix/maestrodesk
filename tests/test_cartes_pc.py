"""PC card "Banner and drawer": active project in the header, card ringed in slate if a
project is waiting for the Director, recent ends in a thin line, sleepers folded in a drawer; PC off, phone, light.
Test instance (other port) + headless Chromium (temporary profile), fake data; never the real ~/.dispatch.
Screenshots: MAESTRO_SHOTS=<folder> python3 -m unittest tests.test_cartes_pc"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import base64
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
from pc_cards import own_cards  # noqa: E402
import test_decisions as td  # noqa: E402  (Server)
from test_historique_pc import mouse  # noqa: E402

SHOTS = os.environ.get("MAESTRO_SHOTS")
SLEEP = ["beta", "gamma", "delta", "epsilon"]  # beta: recent end on "active" (task 4)
SLEEP_B = ["roleplay-b", "unifi-b", "mds-b", "dev-b"]
GiB = 2 ** 30


def task(home, i, project, machine, title, result=None, running=False, age=900):
    tid = f"1209-{80000 + i:06d}-{i:04x}"
    d = home / "tasks" / tid
    d.mkdir(parents=True)
    started = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - age))
    (d / "meta.json").write_text(json.dumps({"task_id": tid, "project": project, "machine": machine, "started": started,
                                             "title": title, "prompt_preview": title}), encoding="utf-8")
    if not running:
        (d / "out.json").write_text(json.dumps({"type": "result", "result": result or "Fait.", "is_error": False}), encoding="utf-8")
        (d / "exit").write_text("0")
    return tid


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestCartesPc(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        home = self.s.home
        (home / "tasks").mkdir(parents=True)
        mach = lambda place: {"host": "local", "shell": "posix", "claude": "true", "transport": "local", "place": place}  # noqa: E731
        projs = {}
        for m, names in (("repos", ["alpha-r", "beta-r"]), ("actif", ["alpha-a", "gamma-a", "devrapport-a"] + SLEEP),
                         ("attente", ["traduction", "alpha-b", "serveur"] + SLEEP_B), ("eteint", ["bevy", "beta-e"])):
            for n in names:
                projs[n] = {"machine": m, "path": str(home), "notes": ""}
        (home / "config.json").write_text(json.dumps({
            "machines": {m: mach(m.capitalize()) for m in ("repos", "actif", "attente", "eteint")}, "projects": projs}), encoding="utf-8")
        now = time.time()
        q = {"at": now - 60, "five_hour": {"used": 0.47, "resets": now + 3600}, "seven_day": {"used": 0.58, "resets": now + 3 * 86400}}
        (home / "health.json").write_text(json.dumps({"checked": "2026-12-09", "machines": {m: {"state": "ok", "quota": q} for m in ("repos", "actif", "attente", "eteint")}}), encoding="utf-8")
        met = lambda at, off=False: {"at": at, "cpu": 20, "hist": [], "ram": {"used": 8 * GiB, "total": 32 * GiB},  # noqa: E731
                                     "disks": [{"id": "C:", "size": 1000 * GiB, "free": 500 * GiB}], **({"offline": True} if off else {})}
        (home / "metrics.json").write_text(json.dumps({"machines": {
            "repos": met(now - 20), "actif": met(now - 20), "attente": met(now - 20), "eteint": met(now - 4 * 3600, True)}}), encoding="utf-8")
        task(home, 1, "beta-r", "repos", "Export des planches v3", age=2400)
        task(home, 2, "alpha-a", "actif", "Correctif TKT-6184 · collisions du ponton", running=True, age=720)
        task(home, 3, "gamma-a", "actif", "Build Android signé", running=True, age=180)
        task(home, 4, "beta", "actif", "Export des planches v3", age=900)
        task(home, 5, "traduction", "attente", "Traduction tome 2", result="Besoin d'un choix.\nQUESTION: Quel glossaire pour le tome 2 : ancien ou révisé ?", age=400)
        task(home, 6, "alpha-b", "attente", "Correctif TKT-6184", running=True, age=1260)
        task(home, 7, "alpha-a", "actif", "Test des collisions · second lot", running=True, age=300)  # 2nd task of the same project
        md = home / "tasks" / "meetings" / "r1209-210000-aaaa"
        md.mkdir(parents=True)
        (md / "meeting.json").write_text(json.dumps({
            "id": "r1209-210000-aaaa", "project": "devrapport-a", "machine": "actif", "subject": "Plan du rapport mensuel", "context": "",
            "state": "open", "by": "bureau", "test": False, "session_id": "x", "created": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 480)),
            "turns": [], "plan": None, "notify": None, "extra_projects": []}), encoding="utf-8")
        task(home, 8, "serveur", "attente", "Mise à jour du serveur", result="Deux options.\nQUESTION: Redémarrer maintenant ou cette nuit ?", age=200)  # 2nd question: one line
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="cartes-pc-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def load(self, theme="dark"):
        b = self.b
        b.screen(1700, 1000)
        b.goto(self.s.base + "/")
        b.js(f"localStorage.setItem('maestro-theme', '{theme}')")
        b.goto(self.s.base + "/")
        own_cards(b, 4)
        b.js("""(() => { const ids = ['m:repos', 'm:actif', 'm:attente', 'm:eteint']; ids.forEach((id, i) => { pos[id] = [60 + (i % 2) * 640, -1400 + Math.floor(i / 2) * 760]; placeObj(id); });
          fit({x: 30, y: -1430, w: 1300, h: 1560}, 1, true); })()""")
        time.sleep(1)

    def card(self, m, sel=''):
        return f"[data-obj=\"m:{m}\"] .machine {sel}".strip()

    def shot(self, name):
        if SHOTS:
            Path(SHOTS, name + ".png").write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

    def text(self, sel):
        return self.b.js(f"document.querySelector({json.dumps(sel)})?.innerText || ''")

    def test_pc_sombre(self):
        b = self.b
        self.load()
        # No active: "Au repos" + last task, no project line, drawer folded with all the sleepers
        self.assertIn("Au repos", self.text(self.card("repos", ".hero")))
        self.assertIn("Export des planches", self.text(self.card("repos", ".hero .h2")))
        self.assertEqual(b.js(f"document.querySelectorAll({json.dumps(self.card('repos', '.prow:not(.recent)'))}).length"), 0)
        self.assertEqual(b.js(f"document.querySelectorAll({json.dumps(self.card('repos', '.prow.recent'))}).length"), 1, "fin récente en ligne fine")
        self.assertIn("1 en veille", self.text(self.card("repos", ".drawer > summary")))
        # Several active: the oldest first (registry order), the other in a line, "2 en cours" chip
        # Header = PC state only; all tasks and the current meeting in the "En cours" list
        self.assertIn("Au travail", self.text(self.card("actif", ".hero .h1")))
        self.assertEqual(self.text(self.card("actif", ".hero .h2")), "3 tâches en cours · 1 réunion ouverte")
        self.assertFalse(b.js(f"document.querySelector({json.dumps(self.card('actif'))}).classList.contains('c-ask')"))
        self.assertEqual(b.js(f"document.querySelectorAll({json.dumps(self.card('actif', '.runs .prow'))}).length"), 4)
        self.assertEqual(b.js("document.querySelectorAll('.machine .m-run, .machine .tiles').length"), 0)
        self.assertIn("3 en veille", self.text(self.card("actif", ".drawer > summary")))
        # Questions: no line, no header, no button on the cards; the slate frame stays; the waiting project does not
        # go to the top
        self.assertTrue(b.js(f"document.querySelector({json.dumps(self.card('attente'))}).classList.contains('c-ask')"))
        self.assertIn("Au travail", self.text(self.card("attente", ".hero .h1")))
        card = self.card("attente")
        txt = self.text(card)
        for mot in ("Quel glossaire", "Redémarrer", "attend", "Répondre", "traduction", "serveur"):
            self.assertNotIn(mot, txt, mot)
        self.assertEqual(b.js("document.querySelectorAll('.machine .reply, .machine [data-answer], .machine .prow.ask, .machine .hero.ask').length"), 0)
        self.assertEqual(b.js("document.querySelectorAll('.machine .pw').length"), 0, "plus de ✎")
        self.assertEqual(b.js(f"document.querySelectorAll({json.dumps(card + ' .runs .prow')}).length"), 1, "la seule tâche en cours a sa ligne")
        # PC off: "Éteint", greyed out, a drawer all the same
        self.assertIn("Éteint", self.text(self.card("eteint", ".hero")))
        self.assertTrue(b.js(f"document.querySelector({json.dumps(self.card('eteint'))}).classList.contains('is-off')"))
        self.assertIn("2 en veille", self.text(self.card("eteint", ".drawer > summary")))
        # Dial and bars: original colors (orange / purple rings, turquoise bars)
        for var, want in (("--c5", "var(--o)"), ("--c7", "var(--v)")):
            col = b.js(f"document.querySelector({json.dumps(self.card('actif', '.dial'))}).style.getPropertyValue('{var}')")
            self.assertEqual(col, want)
        bar = b.js(f"getComputedStyle(document.querySelector({json.dumps(self.card('actif', '.bar > i'))})).backgroundColor")
        self.assertEqual(bar, b.js("(() => { const e = document.createElement('i'); e.style.background = getComputedStyle(document.documentElement).getPropertyValue('--t'); document.body.appendChild(e); const c = getComputedStyle(e).backgroundColor; e.remove(); return c; })()"))
        # Lights from before the overhaul: running orange that pulses, question slate, finished turquoise
        for sel, cls in (('[data-obj="m:actif"] .hero .led', "on"), ('[data-obj="m:actif"] .prow.run .led', "on"),
                         ('[data-obj="m:actif"] .prow.recent .led', "led-t")):
            self.assertTrue(b.js(f"document.querySelector({json.dumps(sel)}).classList.contains('{cls}')"), sel)
        rgb = lambda var: b.js(f"(() => {{ const e = document.createElement('i'); e.style.background = getComputedStyle(document.documentElement).getPropertyValue('{var}'); document.body.appendChild(e); const c = getComputedStyle(e).backgroundColor; e.remove(); return c; }})()")  # noqa: E731
        self.assertEqual(b.js("getComputedStyle(document.querySelector('[data-obj=\"m:actif\"] .hero .led')).backgroundColor"), rgb("--o"))
        self.assertEqual(b.js("getComputedStyle(document.querySelector('[data-obj=\"m:actif\"] .prow.recent .led')).backgroundColor"), rgb("--t"))
        self.shot("cartes-pc-sombre")

    def test_tiroir(self):
        b = self.b
        self.load()
        d = self.card("actif", ".drawer")
        self.assertFalse(b.js(f"document.querySelector({json.dumps(d)}).open"))
        mouse(b, *self.at(d + " > summary"))
        b.wait(f"document.querySelector({json.dumps(d)}).open")
        self.assertEqual(b.js(f"document.querySelectorAll({json.dumps(d + ' .dchip')}).length"), 3)
        self.shot("cartes-pc-tiroir")
        time.sleep(1.5)
        # The card is rebuilt at each reading: the open drawer stays open
        b.js("delete sigs.machines; renderMachines()")
        self.assertTrue(b.js(f"document.querySelector({json.dumps(d)}).open"))
        # Click on a sleeper -> the input zone talks about the project
        mouse(b, *self.at(d + " .dchip[data-project=\"gamma\"]"))
        b.wait("document.getElementById('msg').value.startsWith('Sur gamma, ')")
        # Closed again on click
        b.js("centerOn('m:actif')")
        time.sleep(1.2)
        mouse(b, *self.at(d + " > summary"))
        b.wait(f"!document.querySelector({json.dumps(d)}).open")

    def test_nom_du_pc(self):
        """Click on the PC's engraved name = "Sur ce PC (…)," in the input zone (replaced, not stacked)."""
        b = self.b
        self.load()
        b.js("centerOn('m:actif')")
        time.sleep(1.2)
        mouse(b, *self.at('[data-obj="m:actif"] .eng-btn'))
        b.wait("document.getElementById('msg').value === 'Sur ce PC (Actif), '")
        b.js("centerOn('m:repos')")
        time.sleep(1.2)
        mouse(b, *self.at('[data-obj="m:repos"] .eng-btn'))
        b.wait("document.getElementById('msg').value === 'Sur ce PC (Repos), '")
        self.assertFalse(b.js("!!document.querySelector('.eng-in')"))

    def test_liste_en_cours(self):
        """"En cours" list (variant A): one full-width line per task, readable title first, EN COURS / RÉUNION +
            duration on the right;
        a single task also has its line; neither PC name nor pencil icon."""
        b = self.b
        self.load()
        self.assertEqual(self.text(self.card("actif", ".runs-h")).upper(), "EN COURS")
        xs = b.js("[...document.querySelectorAll('[data-obj=\"m:actif\"] .runs .prow')].map((e) => Math.round(e.getBoundingClientRect().x))")
        self.assertEqual(len(set(xs)), 1, "une seule colonne")
        r = b.js("""(() => { const e = document.querySelector('[data-obj="m:actif"] .runs .prow.run'), t = e.querySelector('.pt'), s = e.querySelector('.sub');
          const p = e.parentElement.getBoundingClientRect(), w = e.getBoundingClientRect();
          return [t.getBoundingClientRect().y < s.getBoundingClientRect().y, getComputedStyle(t).fontWeight, parseFloat(getComputedStyle(t).fontSize), Math.abs(w.width - p.width) < 2, e.querySelector('.pst').innerText]; })()""")
        self.assertTrue(r[0], "titre au-dessus du projet")
        self.assertEqual(r[1], "600")
        self.assertGreaterEqual(r[2], 15)
        self.assertTrue(r[3], "pleine largeur")
        self.assertEqual(r[4].upper(), "EN COURS")
        # Title in main text color (not grey)
        col = lambda sel: b.js(f"getComputedStyle(document.querySelector({json.dumps(sel)})).color")  # noqa: E731
        self.assertEqual(col('[data-obj="m:actif"] .runs .prow.run .pt'), col('[data-obj="m:actif"] .hero .h1'))
        meet = self.text(self.card("actif", ".runs .prow.meet"))
        self.assertIn("Plan du rapport mensuel", meet)
        self.assertIn("Réunion avec toi", meet)
        self.assertIn("RÉUNION", meet.upper())
        # Meeting: its card icon in place of the round dot; the task lines keep their light
        self.assertEqual(b.js("document.querySelectorAll('[data-obj=\"m:actif\"] .runs .prow.meet .led').length"), 0)
        self.assertEqual(b.js("document.querySelectorAll('[data-obj=\"m:actif\"] .runs .prow.meet .mico svg').length"), 1)
        self.assertEqual(b.js("document.querySelectorAll('[data-obj=\"m:actif\"] .runs .prow.run .led').length"), 3)
        self.assertEqual(b.js("document.querySelectorAll('[data-obj=\"m:actif\"] .runs .prow.run .mico').length"), 0)
        # PC with a single task: the line exists, readable title
        self.assertIn("Correctif TKT-6184", self.text(self.card("attente", ".runs .prow .pt")))
        noms = b.js("[...document.querySelectorAll('[data-obj=\"m:actif\"] :is(.runs .prow, .hero, .prow.recent)')].map((e) => e.innerText).join(' ')")
        self.assertNotIn("Actif", noms)
        self.assertEqual(b.js("document.querySelectorAll('.machine .pw').length"), 0)
        self.shot("cartes-pc-en-cours")

    def test_pas_de_reecriture_sans_changement(self):
        """A reading that shows nothing new leaves the PC cards untouched (no innerHTML: a rebuilt card is repainted
        whole, flicker during dictation on a big desk, 2026-12-14); a visible change rewrites only its own card;
        renaming (Shift + click, Escape) puts the name button back."""
        b = self.b
        self.load()
        r = b.js("""(() => {
          const mo = new MutationObserver(() => {});
          document.querySelectorAll('.mat').forEach((el) => mo.observe(el, { childList: true, subtree: true, attributes: true, characterData: true }));
          // Same data, signature forced (as when task ages in seconds move): animation phases differ, nothing else
          for (let i = 0; i < 3; i++) { delete sigs.machines; renderMachines(); }
          const same = mo.takeRecords().length;
          D.machines.find((m) => m.name === 'repos').place = 'Repos bis';
          delete sigs.machines; renderMachines();
          const hit = [...new Set(mo.takeRecords().filter((x) => x.type !== 'attributes').map((x) => (x.target.closest?.('.mat') || x.target.parentElement?.closest('.mat'))?.dataset.obj))];
          mo.disconnect();
          return { same, hit };
        })()""")
        self.assertEqual(r["same"], 0, "aucune écriture sans changement visible")
        self.assertEqual(r["hit"], ["m:repos"], "seule la fiche changée est réécrite")
        # Real readings (new D, ages a few seconds older): a card is rewritten only if its shown HTML changed
        b.js("""(() => { window.__cp = { n: 0, k: {}, w: new Set() };
          const f0 = window.fetch; window.fetch = (u, ...o) => { if (String(u).includes('/api/state')) __cp.n++; return f0(u, ...o); };
          document.querySelectorAll('.mat').forEach((el) => { __cp.k[el.dataset.obj] = el._mk; });
          __cp.mo = new MutationObserver((rs) => rs.forEach((x) => { if (x.type === 'childList' && x.target.matches?.('.mat')) __cp.w.add(x.target.dataset.obj); }));
          document.querySelectorAll('.mat').forEach((el) => __cp.mo.observe(el, { childList: true })); })()""")
        b.wait("__cp.n >= 3", 30)  # 2 readings rendered, the 3rd sent
        bad = b.js("(() => { __cp.mo.disconnect(); return [...__cp.w].filter((id) => document.querySelector(`[data-obj=\"${id}\"]`)._mk === __cp.k[id]); })()")
        self.assertEqual(bad, [], "fiche réécrite alors que son contenu affiché n'a pas changé")
        b.js("""(() => { const btn = document.querySelector('[data-obj="m:actif"] .eng-btn');
          btn.dispatchEvent(new MouseEvent('click', { bubbles: true, shiftKey: true }));
          document.querySelector('.eng-in').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })); })()""")
        b.wait("!document.querySelector('.eng-in') && !!document.querySelector('[data-obj=\"m:actif\"] .eng-btn')")

    def test_taches_cliquables(self):
        """Each running task has its line (title); a click opens the task window, the meeting its own."""
        b = self.b
        self.load()
        js = lambda e: b.js(e)  # noqa: E731
        # "Active" card: 3 running tasks (2 of the same project) + 1 meeting = 4 lines, each with its identifier
        rows = js("""[...document.querySelectorAll('[data-obj="m:actif"] .machine .runs .prow')].map((e) => [e.dataset.task || e.dataset.meet, e.querySelector('.pt')?.textContent])""")
        self.assertEqual([r[0] for r in rows], ["1209-080002-0002", "1209-080003-0003", "1209-080007-0007", "r1209-210000-aaaa"])
        self.assertIn("collisions du ponton", rows[0][1])
        self.assertIn("second lot", rows[2][1])
        self.assertIn("Plan du rapport", rows[3][1])
        # Running meeting shown only once: its tile, no 2nd line in the "Réunions" tab (Director, 2026-12-09)
        self.assertEqual(js("""document.querySelectorAll('[data-obj="m:actif"] .m-meet [data-open-meet="r1209-210000-aaaa"]').length"""), 0)
        self.assertEqual(js("""document.querySelectorAll('[data-obj="m:actif"] .m-hist [data-open-meet]').length"""), 0)  # « Tâches »: tasks only
        # "Waiting" card: only the running task (the two questions are not there)
        ids = js("""[...document.querySelectorAll('[data-obj="m:attente"] .machine .runs .prow')].map((e) => e.dataset.task)""")
        self.assertEqual(ids, ["1209-080006-0006"])
        # Click on the 1st line -> task window
        mouse(b, *self.at('[data-obj="m:actif"] .prow[data-task="1209-080002-0002"] .pt'))
        b.wait("!!document.querySelector('[data-obj=\"t:1209-080002-0002\"]')")
        b.js("closeWin('t:1209-080002-0002')")
        # Click on the 2nd task of the same project
        b.js("centerOn('m:actif')")
        time.sleep(1.2)
        mouse(b, *self.at('[data-obj="m:actif"] .prow[data-task="1209-080007-0007"] .pt'))
        b.wait("!!document.querySelector('[data-obj=\"t:1209-080007-0007\"]')")
        b.js("closeWin('t:1209-080007-0007')")
        # Click on the meeting
        b.js("centerOn('m:actif')")
        time.sleep(1.2)
        mouse(b, *self.at(self.card("actif", ".prow[data-meet] .sub")))
        b.wait("!!document.querySelector('[data-obj=\"mt:r1209-210000-aaaa\"]')")
        b.js("closeWin('mt:r1209-210000-aaaa')")
        self.shot("cartes-pc-taches")

    def at(self, sel):
        r = self.b.js(f"""(() => {{ const e = document.querySelector({json.dumps(sel)}); if (!e) return null; e.scrollIntoView?.({{block: 'nearest'}});
          const r = e.getBoundingClientRect(), x = r.x + Math.min(r.width / 2, 40), y = r.y + r.height / 2;
          const hit = document.elementFromPoint(x, y); return [x, y, !!hit && e.contains(hit)]; }})()""")
        self.assertIsNotNone(r, sel)
        self.assertTrue(r[2], f"{sel} recouvert")
        return r[0], r[1]

    def test_pc_clair(self):
        self.load("light")
        self.assertEqual(self.b.js("document.documentElement.dataset.theme"), "light")
        self.assertTrue(self.b.js("document.querySelector('[data-obj=\"m:attente\"] .machine').classList.contains('c-ask')"))
        self.shot("cartes-pc-clair")

    def test_telephone(self):
        b = self.b
        b.screen(390, 844, mobile=True)
        b.goto(self.s.base + "/")
        b.js("localStorage.setItem('maestro-theme', 'dark')")
        b.goto(self.s.base + "/")
        b.wait("document.documentElement.classList.contains('phone')")
        b.wait("document.querySelectorAll('.pcs-ln').length === 4")
        b.js("phOpen('pc')")
        time.sleep(1)
        # The list: one row per PC, nothing overflows; active and waiting readable
        over = b.js("""[...document.querySelectorAll('.ph-body .pcs-ln')].map((m) => m.scrollWidth - m.clientWidth)""")
        self.assertEqual(len(over), 4)
        self.assertTrue(all(o <= 1 for o in over), over)
        self.assertTrue(b.js("document.querySelector('.ph-body .pcs-ln[data-pc=attente]').classList.contains('nd')"))
        self.assertEqual(self.text(".ph-body .pcs-ln[data-pc=actif] .pcs-cn"), "3 tâches, 1 réunion")
        self.shot("cartes-pc-telephone")
        # A touch on a row: the panel of the PC, with its tasks and meetings; back: the list
        b.js("document.querySelector('.ph-body .pcs-ln[data-pc=actif] .pcs-av').click()")
        b.wait("phStack.at(-1) === 'm:actif' && document.querySelectorAll('.ph-body .pcs-t:not(.done)').length === 4")
        self.assertEqual(self.text("#ph-title").upper(), "ACTIF")
        self.assertLessEqual(b.js("(() => { const m = document.querySelector('.ph-body .machine'); return m.scrollWidth - m.clientWidth; })()"), 1)
        b.js("phBack()")
        b.wait("phStack.at(-1) === 'pc' && document.querySelectorAll('.ph-body .pcs-ln').length === 4")
        self.shot("cartes-pc-telephone-retour")


if __name__ == "__main__":
    unittest.main()
