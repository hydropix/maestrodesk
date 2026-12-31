""""Thread" clock and pulsing gauge.
- agenda.py: short labels, earliest time of a `when` condition, simple OnCalendar, merged sources;
- /api/agenda on a test desk;
- Headless Chromium (CDP): clock under #world without capturing gestures, readable labels, nothing on phone,
  gauge > 95 % that pulses (still if animations are reduced). Screenshots: MAESTRO_SHOTS=<folder>.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_horloge"""
import base64
import datetime as dt
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "dispatch"))
sys.path.insert(0, str(ROOT / "web"))
import test_layout as tl  # noqa: E402
import test_reunions as tr  # noqa: E402
import agenda  # noqa: E402
import events  # noqa: E402

NOW = dt.datetime(2026, 12, 8, 17, 30).timestamp()  # mardi
QUOTA = {"Personal": {"five_hour": {"used": .3, "resets": NOW + 4 * 3600}, "seven_day": {"used": .7, "resets": NOW + 6.5 * 3600}},
         "Work": {"five_hour": {"used": .1, "resets": NOW - 60}, "seven_day": {"used": .2, "resets": NOW + 20 * 86400}}}


def t_of(when, now=NOW):
    return agenda.cond_time(events.parse(when), QUOTA, now)


class TestAgenda(unittest.TestCase):
    def test_libelle(self):
        self.assertEqual(agenda.label_of({"label": "Bilan Vecto", "question": "autre"}), "Bilan Vecto")
        self.assertEqual(agenda.label_of({"question": "(action promise) Bilan qualité du choix de modèle : à la consolidation"}),
                         "Bilan qualité du choix de modèle")
        self.assertEqual(agenda.label_of({"question": "Supprimer les restes de Stalwart 0.16 (66 Mo)."}), "Supprimer les restes de Stalwart 0.16")
        long = agenda.label_of({"question": "relancer la vérification complète de toutes les machines du parc et des comptes"})
        self.assertTrue(long.startswith("Relancer la vérification") and long.endswith("…") and len(long) <= agenda.LABEL_MAX + 1, long)
        self.assertEqual(agenda.label_of({"id": "stalwart-purge-v016"}), "stalwart purge v016")

    def test_heure_de_la_condition(self):
        at = dt.datetime(2026, 12, 15, 21, 45).timestamp()
        self.assertEqual(t_of("at 2026-12-15 21:45"), (at, False))
        self.assertEqual(t_of({"all": ["task x ended", "at 2026-12-15 21:45"]}), (at, True))  # earliest, conditional
        self.assertEqual(t_of({"any": ["at 2026-12-15 21:45", "at 2026-12-10"]})[0], dt.datetime(2026, 12, 10).timestamp())
        self.assertEqual(t_of("reset 'perso' 5h"), (NOW + 4 * 3600, False))  # account fragment
        self.assertEqual(t_of("reset Work 7d")[0], NOW + 20 * 86400)
        self.assertEqual(t_of("hours 0-6")[0], dt.datetime(2026, 12, 9, 0, 0).timestamp())
        self.assertEqual(t_of("hours 17-23")[0], NOW)  # already in the window
        self.assertEqual(t_of("days sam")[0], dt.datetime(2026, 12, 12).timestamp())
        self.assertEqual(t_of({"not": "at 2026-12-15"})[0], None)
        self.assertEqual(t_of("task x ended"), (None, True))
        self.assertEqual(t_of({"all": ["quota perso 5h < 60%", "reset perso 5h"]}), (NOW + 4 * 3600, True))

    def test_oncalendar(self):
        self.assertEqual(agenda.next_calendar("Sun *-*-* 10:00", NOW), dt.datetime(2026, 12, 13, 10, 0).timestamp())
        self.assertEqual(agenda.next_calendar("Mon..Fri *-*-* 08:30", NOW), dt.datetime(2026, 12, 9, 8, 30).timestamp())
        self.assertEqual(agenda.next_calendar("Tue,Thu *-*-* 18:00:00", NOW), dt.datetime(2026, 12, 8, 18, 0).timestamp())
        self.assertEqual(agenda.next_calendar("daily", NOW), dt.datetime(2026, 12, 9).timestamp())
        self.assertIsNone(agenda.next_calendar("hourly", NOW))
        self.assertIsNone(agenda.next_calendar("*-*-01 04:00", NOW))

    def test_sources_reunies(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "maestro-hygiene.timer").write_text("[Unit]\nDescription=Hygiène chaque semaine\n[Timer]\nOnCalendar=Sun *-*-* 10:00\n")
            Path(d, "maestro-autre.timer").write_text("[Unit]\nDescription=Relevé\n[Timer]\nOnCalendar=hourly\n")  # forme non lue
            Path(d, "autre.timer").write_text("[Timer]\nOnCalendar=daily\n")  # not Maestro
            items = [
                {"id": "a", "status": "todo", "label": "Bilan", "when": "at 2026-12-15 21:45"},
                {"id": "b", "status": "todo", "question": "(action promise) Contrôle hors ligne. Détails",
                 "when": {"all": ["all idle", "hours 0-6"], "for": "15m"}},
                {"id": "c", "status": "done", "when": "at 2026-12-10"},
                {"id": "d", "status": "todo", "when": "at 2026-12-01"},              # past: already due
                {"id": "e", "status": "todo", "when": "at 2027-02-01"},              # beyond the horizon
                {"id": "f", "status": "open", "when": "condition illisible"},
                {"id": "g", "status": "todo", "when": "task t ended"},               # aucune heure
            ]
            r = agenda.agenda(QUOTA, items, NOW, Path(d))
        ev = [(e["kind"], e.get("id") or e.get("account"), e.get("win"), e.get("label"), e.get("cond"), e["t"]) for e in r["events"]]
        self.assertEqual(ev, [
            ("quota", "Personal", "5 h", None, None, round(NOW + 4 * 3600)),
            ("quota", "Personal", "7 j", None, None, round(NOW + 6.5 * 3600)),
            ("producer", "b", None, "Contrôle hors ligne", True, round(dt.datetime(2026, 12, 9, 0, 15).timestamp())),
            ("cron", "maestro-hygiene.timer", None, "Hygiène hebdo", None, round(dt.datetime(2026, 12, 13, 10).timestamp())),
            ("producer", "a", None, "Bilan", False, round(dt.datetime(2026, 12, 15, 21, 45).timestamp())),
        ])  # Work 5 h reset passed, 7 d beyond 15 days: absent
        self.assertEqual(r["horizon"], agenda.HORIZON)


def write_data(w, crit=True, used=None, hours="0-6"):
    now = time.time()
    (w.home / "quota.json").write_text(json.dumps({"accounts": {"labo": {
        "five_hour": {"used": used if used is not None else .97 if crit else .4, "resets": now + 3 * 3600 + 600},
        "seven_day": {"used": .5, "resets": now + 3 * 86400}, "at": now + 600, "via": "labo"}}}))
    loops = {"items": [
        {"id": "bilan", "status": "todo", "label": "Bilan qualité", "when": f"at {dt.date.fromtimestamp(now + 7 * 86400)} 21:45"},
        {"id": "multi", "status": "todo", "label": "Reprise audit", "when": "reset labo 5h"},
        {"id": "multi2", "status": "todo", "label": "Écarts d'installation", "when": "reset labo 5h"},
        {"id": "nuit", "status": "todo", "question": "(action promise) Contrôle machine injoignable. Suite", "when": {"all": ["all idle", f"hours {hours}"]}},
    ]}
    Path(w.env["MAESTRO_OPEN_LOOPS"]).write_text(json.dumps(loops))


class Web(tr.Web):
    def __init__(self):
        self.timers = tempfile.TemporaryDirectory(prefix="horloge-timers-")
        day = "Mon Tue Wed Thu Fri Sat Sun".split()[(dt.date.today().weekday() + 4) % 7]  # never close to now: its label takes room
        Path(self.timers.name, "maestro-hygiene.timer").write_text(f"[Timer]\nOnCalendar={day} *-*-* 10:00\n")
        import os
        os.environ["MAESTRO_TIMERS_DIR"] = self.timers.name  # inherited by app.py (tr.Web copies os.environ)
        try:
            super().__init__()
        finally:
            os.environ.pop("MAESTRO_TIMERS_DIR", None)

    def close(self):
        super().close()
        self.timers.cleanup()


@unittest.skipUnless(tl.VENV_PY.exists(), "venv de dispatch absent")
class TestApi(unittest.TestCase):
    def test_route(self):
        w = Web()
        try:
            write_data(w)
            code, d = w.call("/api/agenda")
            self.assertEqual(code, 200)
            kinds = [(e["kind"], e.get("label") or e.get("win")) for e in d["events"]]
            for k in [("quota", "5 h"), ("quota", "7 j"), ("producer", "Bilan qualité"), ("producer", "Contrôle machine injoignable"), ("cron", "Hygiène hebdo")]:
                self.assertIn(k, kinds)
        finally:
            w.close()


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestNavigateur(unittest.TestCase):
    def setUp(self):
        self.w = Web()
        write_data(self.w)
        self.prof = tempfile.TemporaryDirectory(prefix="horloge-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def load(self, w=1600, h=1000, mobile=False, motion="no-preference"):
        b = self.b
        b.screen(w, h, mobile)
        b.page("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": motion}])
        b.goto(self.w.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!document.querySelector('.dial')", 20)

    def shot(self, name):
        if tr.SHOTS:
            Path(tr.SHOTS, name).write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

    def test_horloge_et_libelles(self):
        b = self.b
        self.load()
        b.wait("document.querySelectorAll('#clk .clk-ev').length >= 4", 10)
        r = b.js("""(() => { const c = document.getElementById('clk'), vp = document.getElementById('vp'), r = c.getBoundingClientRect();
          const hit = document.elementFromPoint(r.x + r.width / 2, r.y + 20);
          const labs = [...c.querySelectorAll('.clk-l')];
          return { first: vp.firstElementChild === c, pe: getComputedStyle(c).pointerEvents, hit: !!hit && c.contains(hit),
            time: c.querySelector('.clk-t').textContent, date: c.querySelector('.clk-d').textContent,
            labs: labs.map((l) => l.textContent), size: labs.map((l) => parseFloat(getComputedStyle(l).fontSize)),
            em: labs.map((l) => parseFloat(getComputedStyle(l.querySelector('em')).fontSize)),
            inside: labs.every((l) => { const a = l.getBoundingClientRect(); return a.left >= r.left - 1 && a.right <= r.right + 1; }),
            overlap: labs.some((l, i) => labs.some((m, j) => { if (i >= j) return false; const a = l.getBoundingClientRect(), b = m.getBoundingClientRect();
              return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom; })),
            top: r.top, z: getComputedStyle(c).zIndex }; })()""")
        self.assertTrue(r["first"], "horloge = premier enfant de #vp (sous #world)")
        self.assertEqual(r["pe"], "none")
        self.assertFalse(r["hit"], "l'horloge ne capte aucun geste")
        self.assertRegex(r["time"], r"^\d\d:\d\d$")
        self.assertRegex(r["date"], r"^\w+ \d+ \w+ \d{4}$")
        txt = " | ".join(r["labs"])
        self.assertIn("↻ 5 h · labo", txt)
        self.assertIn("Contrôle machine injoignable", txt)
        self.assertIn("dès ", txt)  # extra undated condition: earliest time
        self.assertTrue(all(s >= 12 for s in r["size"]) and all(s >= 11 for s in r["em"]), r)
        self.assertTrue(r["inside"], "étiquettes dans la largeur du fil")
        self.assertFalse(r["overlap"], "étiquettes sans chevauchement")
        # Readable labels: contrast >= 4.5:1 on the floor, in both themes
        for th in ("dark", "light"):
            b.js(f"document.documentElement.setAttribute('data-theme', '{th}')")
            time.sleep(0.2)
            c = b.js("""(() => { const L = (c) => { const m = c.match(/[\\d.]+/g).map(Number); const f = (v) => (v /= 255) <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4;
                return .2126 * f(m[0]) + .7152 * f(m[1]) + .0722 * f(m[2]); };
              const bg = getComputedStyle(document.documentElement).getPropertyValue('--bg').trim(), p = document.createElement('i');
              p.style.color = bg; document.body.appendChild(p); const lb = L(getComputedStyle(p).color); p.remove();
              const l = document.querySelector('#clk .clk-l'); const ratio = (x) => (Math.max(x, lb) + .05) / (Math.min(x, lb) + .05);
              return [ratio(L(getComputedStyle(l).color)), ratio(L(getComputedStyle(l.querySelector('em')).color))]; })()""")
            self.assertGreaterEqual(min(c), 4.5, (th, c))
            self.shot(f"horloge-{th}.png")

    def test_promesse_dans_sa_plage(self):
        """A promise whose time window is open now stays on the clock, at its left edge (the server dates it "now", so in the past
        as soon as it is read)."""
        h = time.localtime().tm_hour
        write_data(self.w, hours=f"{h}-{(h + 2) % 24}")
        b = self.b
        self.load()
        b.wait("document.querySelectorAll('#clk .clk-ev').length >= 3", 10)
        time.sleep(1.2)  # past the rounding to the second
        b.js("dispatchEvent(new Event('resize'))")  # drawn again
        time.sleep(0.5)
        left = b.js("[...document.querySelectorAll('#clk .clk-ev.producer.cond')].map((e) => parseFloat(e.style.left))")
        self.assertEqual(left, [0])  # the only conditional promise; the mark, not its label, which needs room

    def test_jauge_pulse(self):
        b = self.b
        self.load()
        b.wait("!!document.querySelector('.dial.crit')", 10)
        r = b.js("""(() => { const d = document.querySelector('.dial.crit'), c = document.querySelector('.q-chip.crit');
          return [getComputedStyle(d).animationName, getComputedStyle(d).animationDuration, c && getComputedStyle(c).animationName,
                  document.querySelectorAll('.q-chip.crit').length, d.style.getPropertyValue('--pc')]; })()""")
        self.assertEqual(r[:3], ["crit-breathe", "3.2s", "crit-chip"])
        self.assertGreaterEqual(r[3], 1)
        self.assertRegex(r[4], r"^-\d+ms$")  # phase aligned: no jump at each reading
        # Reduce animations: fixed halo
        self.load(motion="reduce")
        b.wait("!!document.querySelector('.dial.crit')", 10)
        r = b.js("""(() => { const d = document.querySelector('.dial.crit'); return [getComputedStyle(d).animationName, getComputedStyle(d).boxShadow]; })()""")
        self.assertEqual(r[0], "none")
        self.assertIn("rgba(255, 107, 107", r[1])

    def test_sous_95_pas_de_pulsation(self):
        write_data(self.w, crit=False)
        self.load()
        b = self.b
        b.wait("!!document.querySelector('.pcs-ln .dial:not(.dim)')", 10)
        self.assertEqual(b.js("document.querySelectorAll('.dial.crit, .q-chip.crit').length"), 0)

    def test_95_pile_pas_de_pulsation(self):
        write_data(self.w, used=.95)  # the threshold is strict: beyond 95 %
        self.load()
        self.b.wait("!!document.querySelector('.pcs-ln .dial:not(.dim)')", 10)
        self.assertEqual(self.b.js("document.querySelectorAll('.dial.crit, .q-chip.crit').length"), 0)

    def test_toute_la_largeur(self):
        """Thread over almost the full width (24 px margin), large and in a narrow window (--ui-k < 1),
        without touching the corner buttons (above it); recomputed on resize."""
        b = self.b
        for w, h in ((1600, 1000), (1100, 700)):
            self.load(w, h)
            b.wait("document.querySelectorAll('#clk .clk-ev').length >= 4", 10)
            time.sleep(0.3)
            r = b.js("""(() => { const c = document.getElementById('clk').getBoundingClientRect(), vw = innerWidth;
              const hud = [...document.querySelectorAll('#theme-btn, #push-btn, #box-new')].filter((e) => e.offsetParent).map((e) => e.getBoundingClientRect());
              const parts = [...document.querySelectorAll('#clk .clk-l, #clk .clk-axis, #clk .clk-t, #clk .clk-tick b')].map((e) => e.getBoundingClientRect());
              const hit = parts.some((a) => hud.some((b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom));
              return { left: c.left, right: vw - c.right, hit, n: hud.length }; })()""")
            self.assertAlmostEqual(r["left"], 24, delta=2, msg=(w, r))
            self.assertAlmostEqual(r["right"], 24, delta=2, msg=(w, r))
            self.assertFalse(r["hit"], (w, r))
            self.assertGreater(r["n"], 0)
            self.shot(f"horloge-large-{w}.png")
        b.screen(1400, 900, False)
        time.sleep(0.6)
        self.assertAlmostEqual(b.js("innerWidth - document.getElementById('clk').getBoundingClientRect().right"), 24, delta=2)

    def test_echelle_posee_apres_la_reponse(self):
        """/api/agenda answers before layout.js sets the interface scale (slow script): the thread is measured again."""
        b = self.b
        b.page("Page.enable")
        b.page("Page.addScriptToEvaluateOnNewDocument", source="""(() => { const real = window.fetch;
          window.fetch = (u, o) => { if (u !== '/api/agenda' || document.querySelector('script[src="/layout.js"]')) return real(u, o);
            const x = new XMLHttpRequest(); x.open('GET', u, false); x.send(); window.__early = true;  // answer read before the next script tag
            return Promise.resolve({ ok: true, json: async () => JSON.parse(x.responseText) }); }; })()""")
        self.load(1600, 1000)
        b.wait("document.querySelectorAll('#clk .clk-ev').length >= 4", 10)
        self.assertTrue(b.js("window.__early"))
        self.assertLess(b.js("MaestroLayout.uiK()"), 1)
        r = b.js("(() => { const c = document.getElementById('clk').getBoundingClientRect(); return [c.left, innerWidth - c.right]; })()")
        self.assertAlmostEqual(r[0], 24, delta=2, msg=r)
        self.assertAlmostEqual(r[1], 24, delta=2, msg=r)

    def test_telephone(self):
        self.load(390, 800, True)
        self.assertEqual(self.b.js("getComputedStyle(document.getElementById('clk')).display"), "none")


if __name__ == "__main__":
    unittest.main()
