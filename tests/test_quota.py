"""Quota prudence rule (docs/quota.md): levels relative to the pace target (dispatch/quota_guard.py),
warning, rerouting to a twin or queue of run_task and follow_up (core.quota_route, dequeue), Director override
(`quota_override`), Web Push alert of maestro-events (events.quota_alerts). Replays the burst of 2026-12-08 17:13-17:27.
Run: python3 -m unittest tests.test_quota (no network, no tmux)."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path
from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="quota-test-")
os.environ["DISPATCH_HOME"] = TMP.name + "/dispatch"
os.environ["MAESTRO_OPEN_LOOPS"] = TMP.name + "/open-loops.json"
os.environ["MAESTRO_EVENTS_BUREAU"] = ""
os.environ["MAESTRO_TRANSCRIPTS"] = TMP.name + "/transcripts"
(Path(TMP.name) / "dispatch" / "tasks").mkdir(parents=True)
sys.path.insert(0, str(ROOT / "dispatch"))
for m in ("core", "open_loops", "events", "quota_guard"):
    sys.modules.pop(m, None)
qg = importlib.import_module("quota_guard")
events = importlib.import_module("events")
core = events.core
follow_parts(core)
HOME = Path(os.environ["DISPATCH_HOME"])
LOOPS = Path(os.environ["MAESTRO_OPEN_LOOPS"])

CFG = {
    "maestro_account": "Personal",  # Producer account (neutral engine default since lot 1)
    "machines": {
        "homelab": {"host": "local", "shell": "posix", "claude": "claude", "transport": "local"},
        "maison": {"host": "maison", "shell": "cmd", "claude": "claude", "account": "Personal"},
        "studio": {"host": "studio", "shell": "cmd", "claude": "claude", "account": "Work"},
    },
    "projects": {
        "maestro-homelab": {"machine": "homelab", "path": "/home/x/maestro", "notes": ""},
        "beta": {"machine": "maison", "path": r"C:\Users\alice\GitHub\beta", "notes": ""},
        "beta-studio": {"machine": "studio", "path": r"C:\Users\Alice\GitHub\beta", "notes": ""},
    },
}
NOW = time.time()
RESET = NOW + 4 * 3600 + 43 * 60  # 17:27 → reset 22:10


def pt(at, u5, r5=RESET, u7=0.5, r7=NOW + 3 * 86400):
    return {"at": at, "five_hour": (u5, r5), "seven_day": (u7, r7)}


def write_quota(accounts: dict, history: list[tuple] = ()):
    """accounts: {account: (u5, u7, age s)}; history: (account, age s, u5)."""
    data = {acc: {"five_hour": {"used": u5, "resets": RESET}, "seven_day": {"used": u7, "resets": NOW + 3 * 86400},
                  "at": time.time() - age, "via": "x"} for acc, (u5, u7, age) in accounts.items()}
    (HOME / "quota.json").write_text(json.dumps({"accounts": data}), encoding="utf-8")
    lines = [json.dumps({"at": time.time() - age, "account": acc, "five_hour": {"used": u5, "resetsAt": RESET},
                         "seven_day": {"used": 0.5, "resetsAt": NOW + 3 * 86400}}) for acc, age, u5 in history]
    (HOME / "quota-history.jsonl").write_text("\n".join(lines) + "\n" if lines else "", encoding="utf-8")


PROD = qg.policy("Personal", {}, "Personal")   # prioritaire
SEC = qg.policy("Work", {}, "Personal")       # secondaire


class Levels(unittest.TestCase):
    """Target = elapsed share of the window (point of the desk gauge). RESET: 17 min elapsed out of 5 h ->
    5h target ~ 6 %; 7 d: reset in 3 d -> target ~ 57 %."""

    def level(self, points, win="5h", pol=PROD, now=NOW):
        return qg.window_state(points, win, pol[win], now)

    def test_cas_studio_9_decembre(self):
        """09/12 around 12:15: Work 5h 51 % (reset 13:10, target ~ 82 %), 7d 35 % (reset 12/12 01:00, target
        ~ 64 %), +1 %/min over 10 min with 4 Opus tasks: green (was "tight" by projection)."""
        r5, r7 = NOW + 55 * 60, NOW + 60.75 * 3600
        pts = [pt(NOW - 14 * 60, 0.42, r5, 0.34, r7), pt(NOW - 3 * 60, 0.49, r5, 0.35, r7), pt(NOW, 0.51, r5, 0.35, r7)]
        st = qg.account_state("Work", pts, SEC, NOW)
        self.assertEqual(st["level"], "vert", qg.state_text(st))
        w5, w7 = st["windows"]["5h"], st["windows"]["7d"]
        self.assertAlmostEqual(w5["goal"], 81.7, delta=0.5)
        self.assertAlmostEqual(w7["goal"], 63.8, delta=0.5)
        self.assertLess(w5["ahead"], 0)
        # same reading on the Producer's account: under the target too, only the near ceiling counts
        self.assertEqual(qg.account_state("Personal", pts, PROD, NOW)["level"], "vert")

    def test_rafale_du_8_decembre(self):
        """17:13 1 % -> 17:27 22 % (Producer, 17 min elapsed): 16 points ahead of the target -> prudence
        (no more "tight" on a slope projection)."""
        s = self.level([pt(NOW - 14 * 60, 0.01), pt(NOW, 0.22)])
        self.assertEqual(s["level"], "prudence")
        self.assertAlmostEqual(s["rate"], 1.5, places=1)
        self.assertIn("objectif 6 %", s["why"])

    def test_prioritaire_5h(self):
        for u, want in ((0.15, "vert"), (0.17, "prudence"), (0.27, "tendu"), (0.75, "tendu"), (0.85, "plafond")):
            self.assertEqual(self.level([pt(NOW, u)])["level"], want, u)
        late = NOW + 4 * 3600                                    # 4 h 17 elapsed: target ~ 86 %
        for u, want in ((0.74, "vert"), (0.75, "tendu"), (0.85, "plafond")):
            self.assertEqual(self.level([pt(late, u)], now=late)["level"], want, u)

    def test_secondaire_5h_jusqu_au_bout(self):
        """Secondary account: neither lead on the target nor slope count over 5 h; only full (98 %)."""
        for u, want in ((0.30, "vert"), (0.90, "vert"), (0.97, "vert"), (0.98, "plafond")):
            self.assertEqual(self.level([pt(NOW, u)], pol=SEC)["level"], want, u)
        s = self.level([pt(NOW - 600, 0.40), pt(NOW, 0.90)], pol=SEC)  # 5 %/min
        self.assertEqual(s["level"], "vert")

    def test_sept_jours(self):
        for u7, pol, want in ((0.66, PROD, "vert"), (0.68, PROD, "prudence"), (0.78, PROD, "tendu"),
                              (0.92, PROD, "plafond"), (0.66, SEC, "vert"), (0.68, SEC, "prudence"),
                              (0.78, SEC, "tendu"), (0.97, SEC, "tendu"), (0.98, SEC, "plafond")):
            self.assertEqual(self.level([pt(NOW, 0.1, u7=u7)], "7d", pol)["level"], want, (u7, pol["role"]))

    def test_points_autre_fenetre_ignores(self):
        s = self.level([pt(NOW - 1200, 0.90, RESET - 5 * 3600), pt(NOW, 0.05)])
        self.assertIsNone(s["rate"])
        self.assertEqual(s["level"], "vert")

    def test_perime_inconnu(self):
        s = self.level([pt(NOW - 3600, 0.99)])
        self.assertFalse(s["known"])
        self.assertEqual(s["level"], "vert")

    def test_reset_passe(self):
        s = self.level([pt(NOW - 600, 0.99, NOW - 60)])
        self.assertTrue(s["known"])
        self.assertEqual((s["level"], s["used"]), ("vert", 0.0))

    def test_vieux_releve_redate_ne_cache_pas_le_plus_haut(self):
        """A task stream that keeps writing dates its old reading "now": the highest usage of the window wins."""
        s = self.level([pt(NOW - 300, 0.96), pt(NOW, 0.20)])
        self.assertEqual((s["level"], round(s["used"])), ("plafond", 96))
        s = self.level([pt(NOW - 300, 0.1, u7=0.93), pt(NOW, 0.1, u7=0.40)], "7d")
        self.assertEqual((s["level"], round(s["used"])), ("plafond", 93))

    def test_fenetre_en_cours_avant_la_fenetre_finie(self):
        s = self.level([pt(NOW - 300, 0.96), pt(NOW, 0.50, NOW - 60)])
        self.assertEqual((s["level"], round(s["used"])), ("plafond", 96))
        s = self.level([pt(NOW - 300, 0.05), pt(NOW, 0.97, RESET - 5 * 3600)])
        self.assertEqual((s["level"], round(s["used"])), ("vert", 5), "la fenêtre finie ne compte plus")
        s = self.level([pt(NOW - 3600, 0.96), pt(NOW, 0.50, NOW - 60)])
        self.assertFalse(s["known"], "fenêtre en cours connue par un relevé trop vieux : inconnu, pas 0 %")

    def test_remise_a_zero_anticipee(self):
        """Usage lowered before the reset: the old maximum only counts while it is recent (45 min)."""
        s = self.level([pt(NOW - 3600, 0.96), pt(NOW - 60, 0.05)])
        self.assertEqual(round(s["used"]), 5)
        s = self.level([pt(NOW - 300, 0.1, u7=0.95), pt(NOW - 60, 0.1, u7=0.02, r7=NOW + 7 * 86400)], "7d")
        self.assertEqual(round(s["used"]), 2, "nouvelle fenêtre : le reset le plus tardif")

    def test_politique(self):
        self.assertEqual(PROD["role"], "prioritaire")
        self.assertEqual(PROD["5h"], {"cap": 85, "prudence": 10, "tendu": 20, "near": 10})
        self.assertEqual(SEC["role"], "secondaire")
        self.assertEqual(SEC["5h"]["cap"], 98)
        self.assertIsNone(SEC["5h"]["tendu"])
        cfg = {"quota_accounts": {"work": {"5h": {"cap": 90, "tendu": 30}}, "Personal": {"role": "secondaire"}}}
        st = qg.policy("Work", cfg, "Personal")
        self.assertEqual((st["role"], st["5h"]["cap"], st["5h"]["tendu"], st["5h"]["prudence"]), ("secondaire", 90, 30, None))
        self.assertEqual(qg.policy("Personal", cfg, "Personal")["5h"]["cap"], 98)
        cfg = {"quota_accounts": {"Work": {"role": "prioritaire", "7d": {"near": None}}}}
        st = qg.policy("Work", cfg, "Personal")
        self.assertEqual((st["role"], st["5h"]["cap"], st["7d"]["near"]), ("prioritaire", 85, None))

    def test_texte(self):
        st = qg.account_state("Personal", [pt(NOW - 14 * 60, 0.01), pt(NOW, 0.22)], PROD, NOW)
        t = qg.state_text(st)
        self.assertTrue(t.startswith("Personal : prudence — 5h 22 % (objectif 6 %, +1,5 %/min), reset "), t)


class Sources(unittest.TestCase):
    def tearDown(self):
        for d in (HOME / "tasks").iterdir():
            for f in d.iterdir():
                f.unlink()
            d.rmdir()

    def test_historique_quota_json_et_flux(self):
        write_quota({"Personal": (0.30, 0.6, 60)}, [("Personal", 20 * 60, 0.10), ("Work", 20 * 60, 0.5)])
        d = HOME / "tasks" / "1208-170000-live"
        d.mkdir()
        (d / "meta.json").write_text(json.dumps({"task_id": d.name, "machine": "maison"}))
        ev = {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {
            "five_hour": {"utilization": 0.41, "resetsAt": RESET}, "seven_day": {"utilization": 0.61, "resetsAt": NOW + 3 * 86400}}}}
        (d / "out.json").write_text('{"type":"system"}\n' + json.dumps(ev) + '\n{"type":"assistant"}\n')
        sts = qg.states(CFG, "Personal")
        w = sts["Personal"]["windows"]["5h"]
        self.assertAlmostEqual(w["used"], 41)            # task stream, more recent than quota.json
        self.assertAlmostEqual(w["rate"], 31 / 20, places=1)  # 10 % il y a 20 min → 41 % maintenant
        self.assertEqual(sts["Personal"]["level"], "tendu")
        st = sts["Work"]                               # historique seul (20 min < 45 min : frais)
        self.assertEqual((st["known"], st["level"], st["windows"]["5h"]["used"]), (True, "vert", 50))

    def test_flux_ancien_encore_ecrit(self):
        """Long task whose only quota event is old, still writing: the probe's higher reading decides."""
        write_quota({"Personal": (0.96, 0.6, 300)})
        d = HOME / "tasks" / "1208-170000-long"
        d.mkdir()
        (d / "meta.json").write_text(json.dumps({"task_id": d.name, "machine": "maison"}))
        for reset in (RESET, NOW - 60):
            ev = {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {
                "five_hour": {"utilization": 0.20, "resetsAt": reset}}}}
            (d / "out.json").write_text(json.dumps(ev) + '\n{"type":"assistant"}\n')
            st = qg.states(CFG, "Personal")["Personal"]
            self.assertEqual((st["level"], round(st["windows"]["5h"]["used"])), ("plafond", 96))


class Dispatch(unittest.TestCase):
    def setUp(self):
        os.environ.update(MAESTRO_OPEN_LOOPS=str(LOOPS), DISPATCH_HOME=str(HOME))
        core.save_config(json.loads(json.dumps(CFG)))
        self.launched = []
        self.orig = core.launch
        self.orig_resume = core.resume
        self.orig_reach = core.reach_check
        core.reach_check = lambda cfg, project: None

        def fake_launch(project, prompt, **kw):
            self.launched.append((project, prompt, kw))
            return {"task_id": kw.get("task_id") or "0000-000000-test", "machine": CFG["projects"][project]["machine"]}

        def fake_resume(task_id, message, **kw):
            self.launched.append((task_id, message, kw))
            return {"task_id": kw.get("new_id") or "0000-000001-test", "machine": "maison"}
        core.launch, core.resume = fake_launch, fake_resume

    def tearDown(self):
        core.launch, core.resume, core.reach_check = self.orig, self.orig_resume, self.orig_reach
        LOOPS.unlink(missing_ok=True)
        for d in (HOME / "tasks").iterdir():
            for f in d.iterdir():
                f.unlink()
            d.rmdir()

    def task(self, name, machine, running=False):
        d = HOME / "tasks" / name
        d.mkdir()
        (d / "meta.json").write_text(json.dumps({"task_id": name, "project": "beta", "machine": machine,
                                                 "session_id": "s-" + name, "started": "2026-12-08 17:00:00",
                                                 "prompt_preview": "x"}))
        (d / "out.json").write_text("")
        if not running:
            (d / "exit").write_text("0")
        return name

    def twins(self, *groups):
        cfg = core.load_config()
        cfg["twins"] = [list(g) for g in groups]
        core.save_config(cfg)

    def queued_id(self, res):
        return res.split()[1]

    def test_vert_rien(self):
        write_quota({"Personal": (0.10, 0.5, 60), "Work": (0.1, 0.2, 60)})
        self.assertEqual(core.run_task("beta", "x").splitlines(), ["Tâche 0000-000000-test lancée sur maison (beta)."])

    def test_inconnu_rien(self):
        write_quota({"Personal": (0.99, 0.5, 3 * 3600)})
        self.assertNotIn("quota", core.run_task("beta", "x"))

    def test_prudence_avertit_puis_met_en_file(self):
        write_quota({"Personal": (0.18, 0.5, 60), "Work": (0.1, 0.2, 60)})   # 12 points au-dessus de l'objectif
        res = core.run_task("maestro-homelab", "x")
        self.assertIn("⚠ quota Personal : prudence", res)
        self.assertIn("Sonnet par défaut", res)
        self.task("1208-170001-a", "homelab", running=True)
        self.task("1208-170002-b", "maison", running=True)
        self.task("1208-170003-c", "studio", running=True)   # other account: does not count
        res = core.run_task("beta", "# Titre\nfaire")       # no twin declared: queued
        self.assertIn("EN ATTENTE DE QUOTA", res)
        self.assertIn("déjà 2 tâches en cours", res)
        qid = self.queued_id(res)
        d = HOME / "tasks" / qid
        self.assertEqual(core.state_of(d), "queued")
        self.assertIn(f"- {qid} | beta @ maison | queued [en attente de quota", core.tasks())
        self.assertIn("en file d'attente", core.task_result(qid))
        res2 = core.run_task("beta", "y")
        self.assertIn("premier arrivé premier servi", res2)
        self.assertIn("2e de la file", res2)
        self.assertEqual([p for p, *_ in self.launched], ["maestro-homelab"])
        self.assertIn("lancée", core.run_task("beta-studio", "x"))  # Work: nothing to do with the personal queue

    def test_reroute_vers_un_jumeau(self):
        write_quota({"Personal": (0.72, 0.5, 60), "Work": (0.1, 0.2, 60)})
        self.twins(("beta", "beta-studio"))
        res = core.run_task("beta", "# T\nfaire", model="sonnet")
        self.assertIn("lancée sur studio (beta-studio, compte Work) AU LIEU DE maison (beta, compte Personal", res)
        project, prompt, kw = self.launched[0]
        self.assertEqual(project, "beta-studio")
        self.assertTrue(prompt.startswith("Note de dispatch : cette tâche était prévue pour le projet beta"))
        self.assertIn("git fetch", prompt)
        self.assertTrue(prompt.endswith("# T\nfaire"))
        self.assertEqual(kw["extra"]["rerouted_from"], "beta")
        self.assertEqual(kw["model"], "sonnet")

    def test_jumeau_sans_marge_ou_hors_ligne_file(self):
        self.twins(("beta", "beta-studio"))
        write_quota({"Personal": (0.72, 0.5, 60), "Work": (0.98, 0.2, 60)})   # Work plein aussi
        self.assertIn("EN ATTENTE DE QUOTA", core.run_task("beta", "x"))
        write_quota({"Personal": (0.72, 0.5, 60), "Work": (0.1, 0.2, 60)})
        core.reach_check = lambda cfg, p: (_ for _ in ()).throw(ValueError("éteint"))
        self.assertIn("EN ATTENTE DE QUOTA", core.run_task("beta", "y"))
        self.assertEqual(self.launched, [])

    def test_secondaire_lance_sous_l_objectif(self):
        """Case of 09/12: Work 5h 51 % with 4 running tasks -> launched, without a warning line (was queued)."""
        write_quota({"Personal": (0.10, 0.5, 60), "Work": (0.51, 0.35, 60)})
        for i in range(4):
            self.task(f"1209-1200{i}0-s", "studio", running=True)
        res = core.run_task("beta-studio", "x")
        self.assertIn("lancée sur studio", res)
        self.assertNotIn("quota", res)
        write_quota({"Personal": (0.10, 0.5, 60), "Work": (0.98, 0.35, 60)})   # really full: queued
        self.assertIn("EN ATTENTE DE QUOTA", core.run_task("beta-studio", "y"))

    def test_defaut_jumeaux_recherche(self):
        projects = {"projects": {"research-gpu": {}, "research-home": {}}}
        self.assertEqual(core.twins_of(projects, "research-home"), [])  # neutral engine default: no twins
        self.assertIn("aucun (défaut)", core.twins())
        with mock.patch.dict(os.environ, {"MAESTRO_TWINS": '[["research-gpu", "research-home"]]'}):
            self.assertEqual(core.twins_of(projects, "research-home"), ["research-gpu"])  # set by the instance
            self.assertIn("(défaut)", core.twins())
        self.assertIn("beta = beta-studio", core.twins([["beta", "beta-studio"]]))
        with self.assertRaises(ValueError):
            core.twins([["beta", "inconnu"]])

    def test_tendu_suite_acceptee_plafond_suite_en_file(self):
        write_quota({"Personal": (0.72, 0.5, 60)})
        res = core.follow_up(self.task("1208-170004-d", "maison"), "suite")
        self.assertIn("Suite acceptée", res)
        write_quota({"Personal": (0.86, 0.5, 60)})
        res = core.follow_up(self.task("1208-170005-e", "maison"), "suite 2")
        self.assertIn("EN ATTENTE DE QUOTA", res)
        self.assertIn("réserve du Producer", res)
        q = core.queued_tasks()[0]
        self.assertEqual((q["kind"], q["meta"]["parent"], q["meta"]["session_id"]), ("follow", "1208-170005-e", "s-1208-170005-e"))
        self.assertEqual(len(self.launched), 1)

    def test_annuler_une_tache_en_file(self):
        write_quota({"Personal": (0.86, 0.5, 60)})
        qid = self.queued_id(core.run_task("beta", "x"))
        self.assertIn("retirée de la file", core.cancel_task(qid))
        self.assertEqual(core.state_of(HOME / "tasks" / qid), "cancelled")
        self.assertEqual(core.queued_tasks(), [])

    def test_depart_dans_l_ordre(self):
        write_quota({"Personal": (0.86, 0.5, 60), "Work": (0.1, 0.2, 60)})
        a = self.queued_id(core.run_task("beta", "a"))
        time.sleep(0.01)
        b = self.queued_id(core.run_task("maestro-homelab", "b"))
        started = []
        self.assertEqual(core.dequeue(start=started.append), [])            # toujours au plafond
        write_quota({"Personal": (0.10, 0.5, 60), "Work": (0.1, 0.2, 60)})   # reset
        self.assertEqual(core.dequeue(start=started.append), [a])           # one per account and per pass, the oldest
        self.assertEqual(core.dequeue(start=started.append), [])            # a is "starting": b waits behind
        core.start_queued(a)
        project, prompt, kw = self.launched[-1]
        self.assertEqual((project, kw["task_id"]), ("beta", a))
        self.assertIn("from_queue", kw["extra"])

    def test_gel_retient_la_file(self):
        write_quota({"Personal": (0.86, 0.5, 60)})
        a = self.queued_id(core.run_task("beta", "a"))
        write_quota({"Personal": (0.10, 0.5, 60)})
        LOOPS.write_text(json.dumps({"items": [{"id": "g", "status": "todo", "freeze": "perso"}]}))
        self.assertEqual(core.dequeue(start=lambda i: None), [])
        LOOPS.unlink()
        self.assertEqual(core.dequeue(start=lambda i: None), [a])

    def test_jumeau_gele_ecarte(self):
        """No task goes to a twin whose account is frozen, at the launch nor out of the queue, even with a pass-through."""
        self.twins(("beta", "beta-studio"))
        write_quota({"Personal": (0.86, 0.5, 60), "Work": (0.1, 0.2, 60)})
        items = [{"id": "g", "status": "todo", "freeze": "work"},
                 {"id": "p", "status": "todo", "quota_override": {"account": "work", "until": "2099-01-01 00:00"}}]
        LOOPS.write_text(json.dumps({"items": items}))
        a = self.queued_id(core.run_task("beta", "a"))
        self.assertEqual(core.dequeue(start=core.start_queued), [])
        self.assertEqual(self.launched, [])
        LOOPS.unlink()
        self.assertEqual(core.dequeue(start=core.start_queued), [a])
        self.assertEqual(self.launched[0][0], "beta-studio")

    def test_depart_reroute_a_la_sortie_de_file(self):
        write_quota({"Personal": (0.86, 0.5, 60), "Work": (0.98, 0.2, 60)})
        self.twins(("beta", "beta-studio"))
        a = self.queued_id(core.run_task("beta", "a"))
        write_quota({"Personal": (0.86, 0.5, 60), "Work": (0.1, 0.2, 60)})
        core.dequeue(start=core.start_queued)
        project, prompt, kw = self.launched[-1]
        self.assertEqual((project, kw["task_id"], kw["extra"]["rerouted_from"]), ("beta-studio", a, "beta"))
        self.assertTrue(prompt.startswith("Note de dispatch"))

    def test_suite_en_file_part_par_resume(self):
        write_quota({"Personal": (0.86, 0.5, 60)})
        qid = self.queued_id(core.follow_up(self.task("1208-170006-f", "maison"), "suite"))
        write_quota({"Personal": (0.10, 0.5, 60)})
        core.dequeue(start=core.start_queued)
        parent, message, kw = self.launched[-1]
        self.assertEqual((parent, message, kw["new_id"]), ("1208-170006-f", "suite", qid))

    def test_depart_impossible_echec(self):
        write_quota({"Personal": (0.86, 0.5, 60)})
        qid = self.queued_id(core.run_task("beta", "x"))
        core.launch = lambda *a, **k: (_ for _ in ()).throw(ValueError("maison injoignable"))
        self.assertIn("départ impossible", core.start_queued(qid))
        d = HOME / "tasks" / qid
        self.assertEqual(core.state_of(d), "failed")
        self.assertIn("maison injoignable", (d / "err.log").read_text())

    def test_vrai_launch_dans_le_dossier_de_la_file(self):
        write_quota({"Personal": (0.86, 0.5, 60)})
        qid = self.queued_id(core.run_task("maestro-homelab", "# Titre\nfaire"))
        core.launch = self.orig
        orig_local, orig_dir = core.launch_local, core.check_dir
        core.launch_local = lambda d, tid, cmd, cwd, wenv=None: {"pid": 1, "unit": "u"}
        core.check_dir = lambda m, p, create=False: ("ok", "")
        try:
            self.assertIn("partie sur homelab", core.start_queued(qid))
        finally:
            core.launch_local, core.check_dir = orig_local, orig_dir
        d = HOME / "tasks" / qid
        meta = json.loads((d / "meta.json").read_text())
        self.assertNotIn("queued", meta)
        self.assertIn("waited_s", meta["from_queue"])
        self.assertTrue((d / "prompt.txt").read_text().endswith("# Titre\nfaire"))
        self.assertIn("Tâche :", (d / "prompt.txt").read_text())

    def test_passe_droit_du_director(self):
        write_quota({"Personal": (0.86, 0.5, 60)})
        LOOPS.write_text(json.dumps({"items": [{"id": "ok-quota", "status": "todo", "question": "go",
                                                "quota_override": {"account": "perso"}}]}), encoding="utf-8")
        res = core.run_task("beta", "x")
        self.assertIn("passe-droit du Director [ok-quota]", res)
        self.assertIn("lancée sur maison", res)

    def test_gel_avant_quota(self):
        write_quota({"Personal": (0.86, 0.5, 60)})
        LOOPS.write_text(json.dumps({"items": [{"id": "g", "status": "todo", "freeze": "perso"}]}))
        with self.assertRaises(ValueError) as e:
            core.run_task("beta", "x")
        self.assertIn("gelé", str(e.exception))

    def test_erreur_interne_lance_quand_meme(self):
        write_quota({"Personal": (0.86, 0.5, 60)})
        orig = core._quota_guard
        core._quota_guard = lambda: (_ for _ in ()).throw(RuntimeError("cassé"))
        try:
            res = core.run_task("beta", "x")
        finally:
            core._quota_guard = orig
        self.assertIn("quota non vérifié (RuntimeError: cassé)", res)

    def test_maestro_events_passe_la_file(self):
        write_quota({"Personal": (0.86, 0.5, 60)})
        qid = self.queued_id(core.run_task("beta", "x"))
        self.assertEqual(events.World({}).task_state(qid), "running")   # `when task ... ended`: not finished
        write_quota({"Personal": (0.10, 0.5, 60)})
        seen = []
        orig = events.QUEUE_START
        events.QUEUE_START = seen.append
        try:
            self.assertEqual(events.queue_pass({}, time.time()), [qid])
        finally:
            events.QUEUE_START = orig
        self.assertEqual(seen, [qid])


class Alerts(unittest.TestCase):
    def setUp(self):
        core.save_config(json.loads(json.dumps(CFG)))
        self.pushed = []
        self.orig_quiet = events.quiet_hour
        events.quiet_hour = lambda h, spec=None: False

    def tearDown(self):
        events.quiet_hour = self.orig_quiet

    def push(self, msg):
        self.pushed.append(msg)
        return 1, []

    def test_une_fois_par_niveau(self):
        state = {}
        write_quota({"Personal": (0.18, 0.5, 60), "Work": (0.1, 0.2, 60)})
        self.assertEqual(events.quota_alerts(state, time.time(), self.push), [])  # prudence: no push
        write_quota({"Personal": (0.72, 0.5, 60), "Work": (0.1, 0.2, 60)})
        sent = events.quota_alerts(state, time.time() + 61, self.push)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["title"], "Producer · quota Personal : tendu")
        self.assertIn("5h 72 %", sent[0]["body"])
        self.assertIn("nouvelles tâches reroutées ou mises en file", sent[0]["body"])
        self.assertEqual(events.quota_alerts(state, time.time() + 30, self.push), [])   # < 60 s: not recomputed
        self.assertEqual(events.quota_alerts(state, time.time() + 122, self.push), [])  # already said
        write_quota({"Personal": (0.86, 0.5, 60)})
        sent = events.quota_alerts(state, time.time() + 183, self.push)
        self.assertIn("réserve du Producer", sent[0]["body"])
        self.assertEqual(len(self.pushed), 2)

    def test_heures_calmes_repousse(self):
        state = {}
        write_quota({"Personal": (0.72, 0.5, 60)})
        events.quiet_hour = lambda h, spec=None: True
        self.assertEqual(events.quota_alerts(state, time.time(), self.push), [])
        events.quiet_hour = lambda h, spec=None: False
        self.assertEqual(len(events.quota_alerts(state, time.time() + 61, self.push)), 1)

    def test_tick_ne_tombe_pas(self):
        state = {}
        (HOME / "config.json").write_text("{")
        try:
            events.tick(state, time.time(), send=lambda t: None, push=self.push)
        finally:
            core.save_config(json.loads(json.dumps(CFG)))
        self.assertEqual(self.pushed, [])


class Killed(BaseException):
    """The process is killed: no `except Exception` of the code may catch it."""


class Survie(Dispatch):
    """Hard limit 95 % of the Producer's account (survival mode, Director 2026-12-08): quota_guard.survival,
    quota_route (even with override), core.survival_sweep (cut + re-queue), refusal outside the queue, push."""
    def setUp(self):
        super().setUp()
        self.stopped = []
        self.orig_stop = (core.stop_worker, core.stop_remote)
        core.stop_worker = lambda meta: self.stopped.append(meta["task_id"]) or True
        self.remote = []  # stops on the PC

        def stop_remote(d, meta):
            self.remote.append(d.name)
            meta["remote_stop"] = {"found": 1, "left": 0}
            return True, "arrêt vérifié"
        core.stop_remote = stop_remote

    def tearDown(self):
        core.stop_worker, core.stop_remote = self.orig_stop
        super().tearDown()

    def test_seuil_fraicheur_reset(self):
        write_quota({"Personal": (0.96, 0.5, 60)})
        sv = qg.survival(CFG, "Personal")
        self.assertTrue(sv["active"])
        self.assertIn("≥ limite dure 95 %", sv["why"])
        write_quota({"Personal": (0.94, 0.5, 60)})
        self.assertFalse(qg.survival(CFG, "Personal")["active"])
        write_quota({"Personal": (0.99, 0.5, 30 * 60)})               # 30 min reading: stale
        self.assertFalse(qg.survival(CFG, "Personal")["active"])
        (HOME / "quota.json").unlink()
        self.assertFalse(qg.survival(CFG, "Personal")["active"])       # absent
        (HOME / "quota.json").write_text("{")
        self.assertFalse(qg.survival(CFG, "Personal")["active"])       # illisible
        write_quota({"Personal": (0.99, 0.5, 60)})
        self.assertFalse(qg.survival(CFG, "Personal", now=RESET + 10)["active"])  # window finished
        self.assertTrue(qg.survival({**CFG, "quota_survival": 90}, "Personal")["active"])
        self.assertFalse(qg.survival({**CFG, "quota_survival": 0}, "Personal")["active"])
        write_quota({"Work": (0.99, 0.5, 60)})                        # autre compte : jamais
        self.assertFalse(qg.survival(CFG, "Personal")["active"])

    def override(self):
        LOOPS.write_text(json.dumps({"items": [{"id": "ok-quota", "status": "todo", "question": "go",
                                                "quota_override": {"account": "perso"}}]}), encoding="utf-8")

    def test_file_meme_avec_passe_droit(self):
        self.override()
        write_quota({"Personal": (0.96, 0.5, 60)})
        res = core.run_task("beta", "x")
        self.assertIn("EN ATTENTE DE QUOTA", res)
        self.assertIn("limite dure 95 %", res)
        self.assertEqual(self.launched, [])
        self.assertIn("lancée sur studio", core.run_task("beta-studio", "x"))  # autre compte : libre
        write_quota({"Personal": (0.88, 0.5, 60)})
        self.assertIn("passe-droit", core.run_task("maestro-homelab", "x"))     # sous 90 % : passe-droit

    def test_90_pour_cent_plus_de_depart_sans_coupure(self):
        self.override()
        write_quota({"Personal": (0.92, 0.5, 60), "Work": (0.1, 0.2, 60)})
        sv = qg.survival(CFG, "Personal")
        self.assertEqual((sv["blocked"], sv["active"]), (True, False))
        self.assertIn("plus aucun départ", sv["why"])
        res = core.run_task("beta", "x")                       # queued, even with override
        self.assertIn("EN ATTENTE DE QUOTA", res)
        self.assertIn("limite dure 90 %", res)
        self.assertEqual(self.launched, [])
        tid = self.task("1208-170000-run90", "maison", running=True)
        self.assertEqual(core.survival_sweep()["cut"], [])       # running: not cut before 95 %
        self.assertEqual(self.stopped, [])
        with self.assertRaises(ValueError) as e:                 # direct message, new meeting
            self.orig_resume(self.task("1208-170000-fini90", "maison"), "direct", extra={"direct": True})
        self.assertIn("REFUSÉ — limite dure", str(e.exception))
        with self.assertRaises(ValueError):
            core.meeting_open("beta", "sujet")
        self.assertEqual(core.dequeue(start=lambda i: None), [])  # the queue does not go out
        write_quota({"Personal": (0.89, 0.5, 60)})              # back under 90 %
        self.assertFalse(qg.survival(CFG, "Personal")["blocked"])
        self.assertEqual(len(core.dequeue(start=lambda i: None)), 1)
        write_quota({"Personal": (0.92, 0.5, 30 * 60)})         # stale reading: nothing blocked
        self.assertFalse(qg.survival(CFG, "Personal")["blocked"])
        self.assertEqual(core.state_of(core.task_dir(tid)), "running")

    def test_seuil_depart_configurable(self):
        write_quota({"Personal": (0.82, 0.5, 60)})
        self.assertTrue(qg.survival({**CFG, "quota_survival_start": 80}, "Personal")["blocked"])
        self.assertFalse(qg.survival({**CFG, "quota_survival_start": 0}, "Personal")["blocked"])
        self.assertFalse(qg.survival(CFG, "Personal")["blocked"])
        write_quota({"Personal": (0.96, 0.5, 60)})              # start never above the cut
        self.assertTrue(qg.survival({**CFG, "quota_survival_start": 99}, "Personal")["blocked"])

    def test_jumeau_declare(self):
        self.twins(("beta", "beta-studio"))
        write_quota({"Personal": (0.96, 0.5, 60), "Work": (0.1, 0.2, 60)})
        self.assertIn("AU LIEU DE", core.run_task("beta", "x"))

    def test_coupe_et_remet_en_file(self):
        write_quota({"Personal": (0.96, 0.5, 60), "Work": (0.1, 0.2, 60)})
        old = self.queued_id(core.run_task("beta", "plus récente"))  # already queued, arrived after the start
        cut = self.task("1208-170000-cut1", "maison", running=True)
        other = self.task("1208-170000-stud", "studio", running=True)
        self.task("1208-170000-fini", "maison")
        res = core.survival_sweep()
        self.assertEqual([c["task"] for c in res["cut"]], [cut])
        self.assertEqual(self.stopped, [cut])
        meta = core.read_meta(core.task_dir(cut))
        new = meta["survival_cut"]["requeued"]
        self.assertTrue(meta["cancelled"])
        self.assertEqual(core.state_of(core.task_dir(other)), "running")
        q = json.loads((core.task_dir(new) / "queue.json").read_text())
        self.assertEqual((q["kind"], q["parent"], q["prompt"]), ("follow", cut, core.SURVIVAL_RESUME))
        self.assertIn("interrompu par la limite de quota", q["prompt"])
        self.assertEqual([x["id"] for x in core.queued_tasks()], [new, old])  # reprise d'abord
        self.assertIn("coupée par la limite dure", core.tasks(only_active=False))
        self.assertIn("COUPÉE par la limite dure", core.task_result(cut))
        self.assertEqual(core.survival_sweep()["cut"], [])                   # nothing to redo
        self.assertEqual(core.dequeue(start=lambda i: None), [])             # rien ne part
        write_quota({"Personal": (0.02, 0.5, 60)})                          # after the reset
        started = []
        self.assertEqual(core.dequeue(start=started.append), [new])

    # ---------- service killed in the middle of a cut (docs/quota.md#alerts-and-hard-limit) ----------
    def cut_task(self, name="1208-170000-cut1"):
        """Running task with one injected message it has not read."""
        tid = self.task(name, "maison", running=True)
        d = core.task_dir(tid)
        (d / "inbox.jsonl").write_text("{}\n")
        (d / "slips.jsonl").write_text(json.dumps({"id": "m1", "at": 1.0, "by": "x", "text": "unread M9", "via": "inbox",
                                                   "n": 1}) + "\n")
        return tid, d

    def killed_before(self, n, tid):
        """survival_cut killed just before its n-th write (file, folder, rename or stop); True: it went to its end."""
        left = [n]

        def dies(real):
            def step(*a, **kw):
                left[0] -= 1
                if left[0] < 0:
                    raise Killed
                return real(*a, **kw)
            return step

        with mock.patch.object(core, "stop_worker", dies(core.stop_worker)), \
                mock.patch.object(core, "stop_remote", dies(core.stop_remote)), \
                mock.patch.object(os, "replace", dies(os.replace)), \
                mock.patch.object(Path, "write_text", dies(Path.write_text)), \
                mock.patch.object(Path, "touch", dies(Path.touch)), \
                mock.patch.object(Path, "mkdir", dies(Path.mkdir)), \
                mock.patch.object(Path, "unlink", dies(Path.unlink)):
            try:
                core.survival_sweep(surv={"active": True, "account": "Personal", "why": "95 %"})
            except Killed:
                return False
        return True

    def test_service_tue_a_chaque_etape_une_seule_reprise(self):
        link_lost = sys.modules["lost_workers"].link_lost
        n, ended, cuts = 0, False, 0
        while not ended:
            with self.subTest(killed_before_write=n):
                tid, d = self.cut_task(f"1208-170000-{n:04x}")
                self.stopped.clear()
                self.assertEqual(core.queued_tasks(), [])
                ended = self.killed_before(n, tid)
                core.survival_sweep(surv={"active": False})  # next start of the service, the limit is over
                if core.state_of(d) == "running":  # killed before the cut was recorded: nothing happened
                    self.assertEqual((core.queued_tasks(), self.stopped), ([], []))
                    core.survival_sweep(surv={"active": True, "account": "Personal", "why": "95 %"})
                else:
                    cuts += 1
                self.assertEqual(set(self.stopped), {tid})  # twice when killed right after the stop: no effect
                (q,) = core.queued_tasks()
                meta = core.read_meta(d)
                self.assertEqual((meta["survival_cut"]["requeued"], q["meta"]["survival_resume"]), (q["id"], tid))
                self.assertEqual((core.state_of(d), (d / "exit").read_text(), (d / "notified").exists()),
                                 ("cancelled", "143", True))
                self.assertEqual(q["at"], time.mktime(time.strptime("2026-12-08 17:00:00", "%Y-%m-%d %H:%M:%S")))
                spec = json.loads((core.TASKS / q["id"] / "queue.json").read_text())
                self.assertEqual((spec["parent"], spec["prompt"].count("unread M9")), (tid, 1))
                self.assertEqual([(s["state"], s["sent_to"]) for s in core.slips_of(d)], [("sent", q["id"])])
                self.assertIn(tid, self.remote)  # the worker is stopped on its PC now, not when the limit is over
                self.assertEqual((meta["remote_stop"]["left"], link_lost(d, meta)), (0, False))
                self.assertFalse((d / "survival_due").exists())
                before = sorted(p.name for p in core.TASKS.iterdir())
                again = core.survival_sweep(surv={"active": False})
                self.assertEqual((again["cut"], again["late"]), ([], []))
                self.assertEqual(sorted(p.name for p in core.TASKS.iterdir()), before)
                (core.TASKS / q["id"] / "exit").write_text("0")  # out of the queue for the next round
            n += 1
            self.assertLess(n, 60)
        self.assertGreater(cuts, 8)

    def test_reprise_impossible_retentee(self):
        """An error while the resumption is written (disk full…): tried again, even once the limit is over."""
        tid, d = self.cut_task()
        surv = {"active": True, "account": "Personal", "why": "95 %"}
        with mock.patch.object(core, "enqueue", side_effect=OSError("disk full")):
            self.assertIn("disk full", core.survival_sweep(surv=surv)["cut"][0]["error"])
            self.assertIn("disk full", core.survival_sweep(surv={"active": False})["late"][0]["error"])
        res = core.survival_sweep(surv={"active": False})
        (q,) = core.queued_tasks()
        self.assertEqual(res["late"], [{"task": tid, "requeued": q["id"]}])
        self.assertEqual((self.stopped, self.remote), ([tid], [tid]))  # stopped at once in spite of the error, and once

    def test_arret_sur_le_pc_impossible_au_rattrapage(self):
        """PC out of reach: tried once here; the start of the resumption does it again."""
        tid, d = self.cut_task()

        def off(d, meta):
            self.remote.append(d.name)
            meta["remote_stop"] = {"error": "timed out"}
            return False, "timed out"
        surv = {"active": True, "account": "Personal", "why": "95 %"}
        with mock.patch.object(core, "stop_remote", side_effect=Killed), self.assertRaises(Killed):
            core.survival_sweep(surv=surv)
        with mock.patch.object(core, "stop_remote", off):
            for _ in range(2):
                core.survival_sweep(surv={"active": False})
        self.assertEqual((self.remote, len(core.queued_tasks())), ([tid], 1))
        self.assertTrue(sys.modules["lost_workers"].link_lost(d, core.read_meta(d)))

    def test_arret_demande_entre_deux_taches(self):
        a, b = (self.cut_task(f"1208-170000-{x}")[0] for x in ("aaaa", "bbbb"))
        surv = {"active": True, "account": "Personal", "why": "95 %"}
        res = core.survival_sweep(surv=surv, stop=lambda: bool(self.stopped))
        self.assertEqual((len(res["cut"]), len(self.stopped), len(core.queued_tasks())), (1, 1, 1))
        core.survival_sweep(surv=surv)  # next start
        self.assertEqual(sorted(self.stopped), [a, b])
        self.assertEqual(sorted(q["meta"]["survival_resume"] for q in core.queued_tasks()), [a, b])

    def test_events_reprise_rattrapee_hors_mode_survie(self):
        write_quota({"Personal": (0.10, 0.5, 60)})
        self.cut_task()
        with mock.patch.object(core, "enqueue", side_effect=OSError("disk full")):
            core.survival_sweep(surv={"active": True, "account": "Personal", "why": "95 %"})
        logs, state = [], {}
        with mock.patch.object(events, "log", logs.append):
            with mock.patch.object(core, "enqueue", side_effect=OSError("disk full")):
                for i in range(3):  # same error: said once
                    events.survival_pass(state, 1000 + 31 * i)
            self.assertEqual(len(logs), 1)
            events.survival_pass(state, 2000)
            events.survival_pass(state, 2031)
        self.assertEqual(logs[1]["survival_late"][0]["requeued"], core.queued_tasks()[0]["id"])
        self.assertEqual(len(logs), 2)

    def test_pas_de_coupure_sur_donnee_perimee(self):
        write_quota({"Personal": (0.99, 0.5, 30 * 60)})
        self.task("1208-170000-cut2", "maison", running=True)
        self.assertEqual(core.survival_sweep()["cut"], [])
        self.assertEqual(self.stopped, [])

    def test_message_direct_et_reunion_refuses(self):
        write_quota({"Personal": (0.96, 0.5, 60)})
        tid = self.task("1208-170000-dir", "maison")
        with self.assertRaises(ValueError) as e:
            self.orig_resume(tid, "message direct", extra={"direct": True})
        self.assertIn("REFUSÉ — limite dure", str(e.exception))
        with self.assertRaises(ValueError) as e:
            core.meeting_open("beta", "sujet")
        self.assertIn("limite dure", str(e.exception))
        core.survival_block(core.load_config(), "beta-studio")  # autre compte : rien

    def test_tour_de_reunion_arrete(self):
        import shutil
        write_quota({"Personal": (0.96, 0.5, 60)})
        mids = []
        for mid, machine in (("r1208-170000-aaaa", "maison"), ("r1208-170000-bbbb", "studio")):
            d = core.MEETINGS / mid
            (d / "t01").mkdir(parents=True)
            core.write_meeting(d, {"id": mid, "project": "beta", "machine": machine, "state": "open",
                                   "turns": [{"n": 1, "kind": "open"}]})
            (d / "t01" / "meta.json").write_text(json.dumps({"task_id": mid + "-t01", "machine": machine}))
            (d / "t01" / "out.json").write_text("")
            mids.append(mid)
        try:
            res = core.survival_sweep()
            self.assertEqual(res["meetings"], [mids[0]])
            self.assertEqual(core.turn_state(core.MEETINGS / mids[0] / "t01"), "cancelled")
            self.assertEqual(core.turn_state(core.MEETINGS / mids[1] / "t01"), "running")
        finally:
            shutil.rmtree(core.MEETINGS)

    def test_events_coupe_et_push_une_fois(self):
        write_quota({"Personal": (0.96, 0.5, 60)})
        self.task("1208-170000-cut3", "maison", running=True)
        pushed = []
        orig = events.quiet_hour
        events.quiet_hour = lambda h, spec=None: False
        try:
            state = {}
            events.survival_pass(state, time.time(), lambda m: pushed.append(m) or (1, []))
            events.survival_pass(state, time.time() + 31, lambda m: pushed.append(m) or (1, []))
        finally:
            events.quiet_hour = orig
        self.assertEqual(len(pushed), 1)
        self.assertEqual(pushed[0]["title"], "Producer · limite dure quota Personal")
        self.assertIn("5h 96 % ≥ 95 % : 1 tâche coupée et remise en file ; plus rien ne part", pushed[0]["body"])
        self.assertNotIn("\n", pushed[0]["body"])

    def test_heures_calmes_coupe_quand_meme(self):
        write_quota({"Personal": (0.96, 0.5, 60)})
        self.task("1208-170000-cut4", "maison", running=True)
        pushed = []
        orig = events.quiet_hour
        events.quiet_hour = lambda h, spec=None: True
        try:
            state = {}
            res = events.survival_pass(state, time.time(), lambda m: pushed.append(m) or (1, []))
            self.assertEqual(len(res["cut"]), 1)
            self.assertEqual(pushed, [])
            events.quiet_hour = lambda h, spec=None: False
            events.survival_pass(state, time.time() + 31, lambda m: pushed.append(m) or (1, []))
        finally:
            events.quiet_hour = orig
        self.assertIn("1 tâche coupée", pushed[0]["body"])


class SurvieHebdo(Survie):
    """Hard limit on the 7 d window of the Producer's account too (lot 2 of the budget plan, 2026-12-15): same
    mechanics as the 5 h (queue even with an override, cut + requeue, refusal outside the queue, push), message
    naming the window; settings quota_survival_7d / quota_survival_start_7d."""

    def test_hebdo_90_bloque_sans_couper(self):
        self.override()
        write_quota({"Personal": (0.0, 0.90, 60), "Work": (0.1, 0.2, 60)})   # 5 h empty, weekly 90 %
        sv = qg.survival(CFG, "Personal")
        self.assertEqual((sv["blocked"], sv["active"], sv["win"]), (True, False, "7d"))
        self.assertIn("Personal : 7d 90 % ≥ 90 % : plus aucun départ", sv["why"])
        self.assertEqual(sv["resets"], NOW + 3 * 86400)
        res = core.run_task("beta", "x")                                     # queued, even with override
        self.assertIn("EN ATTENTE DE QUOTA", res)
        self.assertIn("7d 90 %", res)
        self.assertEqual(self.launched, [])
        self.assertIn("lancée sur studio", core.run_task("beta-studio", "x"))  # other account: free
        tid = self.task("1215-170000-run7", "maison", running=True)
        self.assertEqual(core.survival_sweep()["cut"], [])                    # not cut before 95 %
        with self.assertRaises(ValueError) as e:
            self.orig_resume(self.task("1215-170000-fin7", "maison"), "direct", extra={"direct": True})
        self.assertIn("REFUSÉ — limite dure", str(e.exception))
        self.assertIn("7d", str(e.exception))
        with self.assertRaises(ValueError):
            core.meeting_open("beta", "sujet")
        self.assertEqual(core.dequeue(start=lambda i: None), [])
        write_quota({"Personal": (0.0, 0.02, 60)})                             # after the weekly reset
        self.assertFalse(qg.survival(CFG, "Personal")["blocked"])
        self.assertEqual(len(core.dequeue(start=lambda i: None)), 1)
        self.assertEqual(core.state_of(core.task_dir(tid)), "running")

    def test_hebdo_95_coupe_et_remet_en_file(self):
        write_quota({"Personal": (0.1, 0.96, 60), "Work": (0.1, 0.2, 60)})
        cut = self.task("1215-170000-cut7", "maison", running=True)
        other = self.task("1215-170000-stu7", "studio", running=True)
        res = core.survival_sweep()
        self.assertEqual([c["task"] for c in res["cut"]], [cut])
        self.assertEqual(res["surv"]["win"], "7d")
        self.assertIn("7d 96 % ≥ limite dure 95 %", res["surv"]["why"])
        meta = core.read_meta(core.task_dir(cut))
        new = meta["survival_cut"]["requeued"]
        self.assertEqual(meta["survival_cut"]["resets"], NOW + 3 * 86400)
        self.assertEqual(core.state_of(core.task_dir(other)), "running")
        self.assertEqual(core.dequeue(start=lambda i: None), [])
        write_quota({"Personal": (0.1, 0.01, 60)})                            # weekly reset
        started = []
        self.assertEqual(core.dequeue(start=started.append), [new])

    def test_deux_fenetres_la_coupe_puis_la_plus_longue(self):
        write_quota({"Personal": (0.96, 0.92, 60)})                          # cut (5 h) wins over block (7 d)
        sv = qg.survival(CFG, "Personal")
        self.assertEqual((sv["active"], sv["win"], sv["threshold"]), (True, "5h", 95))
        write_quota({"Personal": (0.92, 0.92, 60)})                          # both blocked: latest reset
        sv = qg.survival(CFG, "Personal")
        self.assertEqual((sv["blocked"], sv["active"], sv["win"]), (True, False, "7d"))
        write_quota({"Personal": (0.5, 0.6, 60)})                            # nothing: 5 h fields, both named
        sv = qg.survival(CFG, "Personal")
        self.assertEqual((sv["blocked"], sv["win"], sv["used"]), (False, "5h", 50))
        self.assertIn("5h 50 % < 90 %", sv["why"])
        self.assertIn("7d 60 % < 90 %", sv["why"])

    def test_reglages_hebdo(self):
        write_quota({"Personal": (0.1, 0.96, 60)})
        self.assertFalse(qg.survival({**CFG, "quota_survival_7d": 0, "quota_survival_start_7d": 0}, "Personal")["blocked"])
        sv = qg.survival({**CFG, "quota_survival_7d": 99}, "Personal")      # 7 d cut moved, start stays 90
        self.assertEqual((sv["blocked"], sv["active"]), (True, False))
        off5 = {"quota_survival": 0, "quota_survival_start": 0}                 # 7 d follows the 5 h settings...
        self.assertFalse(qg.survival({**CFG, **off5}, "Personal")["blocked"])
        sv = qg.survival({**CFG, **off5, "quota_survival_7d": 95, "quota_survival_start_7d": 90}, "Personal")
        self.assertEqual((sv["active"], sv["win"]), (True, "7d"))              # ...unless set on its own
        self.assertFalse(qg.survival({**CFG, "quota_survival": 0, "quota_survival_start": 0, "quota_survival_7d": 0,
                                      "quota_survival_start_7d": 0}, "Personal")["blocked"])
        write_quota({"Personal": (0.1, 0.92, 60)})
        self.assertFalse(qg.survival({**CFG, "quota_survival_start_7d": 93}, "Personal")["blocked"])
        write_quota({"Personal": (0.1, 0.99, 30 * 60)})                     # stale reading: nothing
        self.assertFalse(qg.survival(CFG, "Personal")["blocked"])

    def test_events_push_nomme_la_fenetre(self):
        write_quota({"Personal": (0.1, 0.96, 60)})
        self.task("1215-170000-cut8", "maison", running=True)
        pushed = []
        orig = events.quiet_hour
        events.quiet_hour = lambda h, spec=None: False
        try:
            events.survival_pass({}, time.time(), lambda m: pushed.append(m) or (1, []))
        finally:
            events.quiet_hour = orig
        self.assertIn("7d 96 % ≥ 95 % : 1 tâche coupée et remise en file", pushed[0]["body"])


class BudgetMode(Dispatch):
    """Quota budget in dispatch (docs/quota-budget.md): tool `budget` (extra), budget line in the notes, setting
    quota_mode = "budget" (estimated cost must fit; Sonnet suggested; committed load; twins; queue; hard limit and
    override unchanged). Default costs: opus/unknown 8 pts, sonnet 3 pts; priority account: 90 − 5 reserve = 85."""

    def setUp(self):
        super().setUp()
        (HOME / "quota-learn.json").unlink(missing_ok=True)

    def budget_mode(self):
        cfg = core.load_config()
        cfg["quota_mode"] = "budget"
        core.save_config(cfg)

    def test_outil_budget(self):
        write_quota({"Personal": (0.30, 0.5, 60), "Work": (0.1, 0.2, 60)})
        self.assertIs(core.TOOLS["budget"], core.budget)
        t = core.budget()
        self.assertIn("Personal : tu peux dépenser 55 pts de 5 h d'ici", t)
        self.assertIn("Work : tu peux dépenser 88 pts de 5 h", t)
        self.assertIn("Mode de la règle : levels", t)
        t = core.budget(project="beta", model="opus")
        self.assertNotIn("Work", t)
        self.assertIn("Tâche opus/medium ≈ 8 pts de 5 h (P80, valeur par défaut", t)
        self.assertIn("elle passe maintenant", t)
        self.assertIn("Aucun compte", core.budget(account="nobody"))
        with self.assertRaises(ValueError):
            core.budget(project="inconnu")

    def test_niveaux_affichent_le_budget(self):
        write_quota({"Personal": (0.10, 0.5, 60)})                 # green: no line
        self.assertNotIn("Budget", core.run_task("beta", "x"))
        cfg = core.load_config()
        cfg["quota_accounts"] = {"Personal": {"5h": {"prudence": 1, "tendu": None, "near": None}}}
        core.save_config(cfg)
        res = core.run_task("beta", "x")                           # caution: launched, budget line added
        self.assertIn("prudence", res)
        self.assertIn("Budget Personal : 75 pts de 5 h", res)

    def test_budget_remplace_les_niveaux(self):
        write_quota({"Personal": (0.76, 0.5, 60)})                 # levels: tight → queued
        self.assertIn("EN ATTENTE DE QUOTA", core.run_task("beta", "x"))
        for d in (HOME / "tasks").iterdir():
            core.cancel_task(d.name)
        self.budget_mode()
        res = core.run_task("beta", "x")                           # budget: 85 − 76 = 9 ≥ 8 → launched
        self.assertIn("lancée sur maison", res)
        self.assertIn("Budget Personal : 9 pts de 5 h", res)

    def test_ne_passe_pas_sonnet_propose(self):
        self.budget_mode()
        write_quota({"Personal": (0.80, 0.5, 60)})                 # 5 pts left
        res = core.run_task("beta", "x", model="opus")
        self.assertIn("EN ATTENTE DE QUOTA", res)
        self.assertIn("budget insuffisant : Tâche opus/medium ≈ 8 pts de 5 h", res)
        self.assertIn("disponible 5 pts", res)
        self.assertIn('Avec model="sonnet" (≈ 3 pts)', res)
        qid = self.queued_id(res)
        core.cancel_task(qid)
        self.assertIn("lancée sur maison", core.run_task("beta", "x", model="sonnet"))

    def test_charge_engagee_et_file(self):
        self.budget_mode()
        write_quota({"Personal": (0.70, 0.5, 60)})                 # 15 pts, 2 running × 4 committed → 7
        self.task("1216-100000-run1", "maison", running=True)
        self.task("1216-100000-run2", "maison", running=True)
        res = core.run_task("beta", "x")
        self.assertIn("EN ATTENTE DE QUOTA", res)
        self.assertIn("disponible 7 pts", res)
        self.assertEqual(core.dequeue(start=lambda i: None), [])
        write_quota({"Personal": (0.02, 0.5, 60)})                 # after the reset
        self.assertEqual(len(core.dequeue(start=lambda i: None)), 1)

    def test_jumeau_et_passe_droit(self):
        self.budget_mode()
        self.twins(("beta", "beta-studio"))
        write_quota({"Personal": (0.84, 0.5, 60), "Work": (0.5, 0.2, 60)})
        self.assertIn("AU LIEU DE", core.run_task("beta", "x"))
        self.launched.clear()
        self.twins()
        LOOPS.write_text(json.dumps({"items": [{"id": "ok-quota", "status": "todo", "question": "go",
                                                "quota_override": {"account": "perso"}}]}), encoding="utf-8")
        self.assertIn("lancée sur maison", core.run_task("beta", "x"))  # override: launched anyway
        write_quota({"Personal": (0.92, 0.5, 60)})                 # hard limit: override does not lift it
        self.assertIn("EN ATTENTE DE QUOTA", core.run_task("beta", "x"))

    def test_suite_meme_regle(self):
        self.budget_mode()
        write_quota({"Personal": (0.83, 0.5, 60)})                 # 2 pts left: even a follow-up waits
        tid = self.task("1216-100000-fin", "maison")
        res = core.follow_up(tid, "suite")
        self.assertIn("EN ATTENTE DE QUOTA", res)

    def alerts(self, fn, at):
        pushed = []
        orig = events.quiet_hour
        events.quiet_hour = lambda h, spec=None: False
        try:
            fn(self.state, at, lambda m: pushed.append(m) or (1, []))
        finally:
            events.quiet_hour = orig
        return pushed

    def test_alertes_de_projection(self):
        self.state = {}
        write_quota({"Personal": (0.60, 0.88, 60)}, [("Personal", 30 * 60, 0.40)])  # +20 pts in 29 min
        pushed = self.alerts(events.budget_alerts, time.time())
        self.assertEqual(len(pushed), 2)
        self.assertEqual(pushed[0]["title"], "Producer · quota Personal : projection au-delà de la limite")
        self.assertIn("la fenêtre de 5 h atteindrait 100 % avant son reset", pushed[0]["body"])
        self.assertIn("(limite 90 %, maintenant 60 %)", pushed[0]["body"])
        self.assertIn("l'hebdo atteindrait 92 % d'ici la fin de cette fenêtre de 5 h", pushed[1]["body"])
        self.assertEqual(self.alerts(events.budget_alerts, time.time() + 61), [])     # once per window
        self.state = {}
        write_quota({"Personal": (0.60, 0.5, 60)})                 # no velocity: nothing
        self.assertEqual(self.alerts(events.budget_alerts, time.time()), [])

    def test_alertes_de_niveau_remplacees(self):
        write_quota({"Personal": (0.60, 0.5, 60)})                 # tight
        self.state = {}
        self.assertEqual(len(self.alerts(events.quota_alerts, time.time())), 1)
        self.budget_mode()
        self.state = {}
        self.assertEqual(self.alerts(events.quota_alerts, time.time()), [])

    def test_tache_plus_grosse_qu_une_fenetre_ne_bloque_pas(self):
        self.budget_mode()
        cfg = core.load_config()
        cfg["quota_task_points"] = {"opus": 120}
        core.save_config(cfg)
        write_quota({"Personal": (0.30, 0.5, 60)})
        qid = self.queued_id(core.run_task("beta", "x", model="opus"))  # 120 > 55 left
        self.assertEqual(core.dequeue(start=lambda i: None), [])
        write_quota({"Personal": (0.0, 0.5, 60)})                  # after the 5 h reset, nothing running
        self.assertEqual(core.dequeue(start=lambda i: None), [qid])

    def test_budget_inconnu_niveaux(self):
        self.budget_mode()
        write_quota({"Personal": (0.10, 0.5, 30 * 60)})            # stale: unknown → levels → launch
        self.assertIn("lancée sur maison", core.run_task("beta", "x"))


class AdaptiveReserveRoute(Dispatch):
    """quota_reserve_mode = "adaptive" in levels mode (docs/quota-budget.md#adaptive-reserve): the 5 h ceiling and
    near-ceiling of the Producer's account give way to the adaptive reserve; the hard limit does not."""

    def setUp(self):
        super().setUp()
        (HOME / "quota-learn.json").unlink(missing_ok=True)

    def quota(self, u5, minutes_left):
        (HOME / "quota.json").write_text(json.dumps({"accounts": {"Personal": {
            "five_hour": {"used": u5, "resets": time.time() + minutes_left * 60},
            "seven_day": {"used": 0.5, "resets": NOW + 3 * 86400}, "at": time.time() - 60, "via": "x"}}}),
            encoding="utf-8")
        (HOME / "quota-history.jsonl").write_text("", encoding="utf-8")

    def adaptive(self):
        cfg = core.load_config()
        cfg["quota_reserve_mode"] = "adaptive"
        core.save_config(cfg)

    def cancel_all(self):
        for d in (HOME / "tasks").iterdir():
            core.cancel_task(d.name)

    def test_cas_du_20_12(self):
        """77 %, reset in 15 min: fixed → queued (tight); adaptive → launched (reserve 4 pts)."""
        self.quota(0.77, 15)
        self.assertIn("EN ATTENTE DE QUOTA", core.run_task("beta", "x"))
        self.cancel_all()
        self.adaptive()
        res = core.run_task("beta", "x")
        self.assertIn("lancée sur maison", res)
        self.assertIn("Réserve adaptative du", res)
        self.assertIn("4 pts gardés", res)

    def test_loin_du_reset_en_file(self):
        """82 %, reset in 3 h: reserve 11, room 89 − 82 = 7 < 8 → queued, the reason names the reserve."""
        self.adaptive()
        self.quota(0.82, 180)
        res = core.run_task("beta", "x")
        self.assertIn("EN ATTENTE DE QUOTA", res)
        self.assertIn("réserve adaptative du", res)

    def test_limite_dure_inchangee(self):
        """92 % ≥ 90 %: nothing starts, even 5 min before the reset."""
        self.adaptive()
        self.quota(0.92, 5)
        res = core.run_task("beta", "x")
        self.assertIn("EN ATTENTE DE QUOTA", res)
        self.assertNotIn("lancée", res)

    def test_avance_garde_sous_le_plafond(self):
        """76 % with 4 h left and a reserve forced to 4: the reserve test passes, but the lead over the goal (76 − 20
        = 56 ≥ 20) keeps the 5 h window tight → queued."""
        self.adaptive()
        cfg = core.load_config()
        cfg["quota_reserve_max"] = 4
        core.save_config(cfg)
        self.quota(0.76, 240)
        self.assertIn("EN ATTENTE DE QUOTA", core.run_task("beta", "x"))
        self.cancel_all()
        self.quota(0.76, 10)                                       # 10 min left: goal ≈ 97, no lead → starts
        self.assertIn("lancée sur maison", core.run_task("beta", "x"))

    def test_regle_d_avance_inchangee(self):
        """Tight by lead over the goal (not by the ceiling): the adaptive reserve does not apply."""
        self.adaptive()
        self.quota(0.40, 290)                                      # goal ≈ 3 %, ahead ≈ 37 ≥ 20
        self.assertIn("EN ATTENTE DE QUOTA", core.run_task("beta", "x"))


for _n in [n for n in vars(Dispatch) if n.startswith("test_")]:
    setattr(Survie, _n, None)  # Survival inherits the Dispatch tools, not its tests
    setattr(BudgetMode, _n, None)
    setattr(AdaptiveReserveRoute, _n, None)
for _n in [n for n in vars(Survie) if n.startswith("test_")]:
    setattr(SurvieHebdo, _n, None)  # the 7 d class keeps only its own tests

if __name__ == "__main__":
    unittest.main()
