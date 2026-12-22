"""Quota budget calculator (docs/quota-budget.md, dispatch/quota_budget.py): ratio weekly / 5 h learnt per account,
budget combining both windows, velocity and projection, cost of tasks ($ → 5 h points regression, P80 per class),
cache quota-learn.json, texts. Run: python3 -m unittest tests.test_quota_budget (no network)."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr)
import importlib
import json
import math
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="budget-test-")
os.environ["DISPATCH_HOME"] = TMP.name + "/dispatch"
(Path(TMP.name) / "dispatch" / "tasks").mkdir(parents=True)
sys.path.insert(0, str(ROOT / "dispatch"))
for m in ("quota_guard", "quota_budget"):
    sys.modules.pop(m, None)
qb = importlib.import_module("quota_budget")
qg = qb.qg
HOME = Path(os.environ["DISPATCH_HOME"])
NOW = time.time()
H = 3600

CFG = {
    "maestro_account": "Prio",
    "machines": {"hub": {"host": "local", "transport": "local"}, "pc2": {"host": "pc2", "account": "Sec"}},
    "projects": {"alpha": {"machine": "hub", "path": "/x"}, "beta": {"machine": "pc2", "path": "/y"}},
}


def pt(at, u5, r5, u7, r7):
    return {"at": at, "five_hour": (u5, r5), "seven_day": (u7, r7)}


def windows_history(n, d5=0.5, d7=0.055, start=NOW - 20 * 86400, account="Prio", step=H):
    """n 5 h windows, one every 6 h: 5 probes each, 5 h usage from 0.1 to 0.1 + d5, weekly + d7 per window."""
    rows, u7 = [], 0.1
    for i in range(n):
        t0 = start + i * 6 * H
        r5 = t0 + 5 * H
        for k in range(5):
            rows.append({"at": t0 + k * step, "account": account,
                         "five_hour": {"used": 0.1 + d5 * k / 4, "resetsAt": r5},
                         "seven_day": {"used": u7 + d7 * k / 4, "resetsAt": NOW + 30 * 86400}})
        u7 += d7
    return rows


def write_history(rows):
    (HOME / "quota-history.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


class Ratio(unittest.TestCase):
    def test_appris_sur_les_fenetres(self):
        write_history(windows_history(4))
        rows = qb.history_rows(HOME)["Prio"]
        self.assertEqual(len(qb.windows(rows)), 4)
        got = qb.learn_ratio(rows, None)
        self.assertAlmostEqual(got["r"], 0.11, places=3)
        self.assertEqual(got["n"], 4)
        self.assertGreaterEqual(got["high"], got["r"])

    def test_changement_de_forfait_plan_since(self):
        old = windows_history(4, d7=0.03, start=NOW - 20 * 86400)
        new = windows_history(3, d7=0.06, start=NOW - 5 * 86400)
        write_history(old + new)
        rows = qb.history_rows(HOME)["Prio"]
        self.assertAlmostEqual(qb.learn_ratio(rows, NOW - 6 * 86400)["r"], 0.12, places=3)
        self.assertLess(qb.learn_ratio(rows, None)["r"], 0.10)              # mixed without plan_since

    def test_fenetres_ignorees(self):
        rows = windows_history(2, d5=0.1)                                  # moved < 20 points
        bad = windows_history(1, start=NOW - 10 * 86400)
        bad[-1]["seven_day"]["resetsAt"] = NOW + 2 * 86400                  # weekly reset inside the window
        write_history(rows + bad)
        self.assertEqual(qb.windows(qb.history_rows(HOME)["Prio"]), [])

    def test_source_reglage_appris_defaut(self):
        learnt = {"ratios": {"Prio": {"r": 0.1, "high": 0.12, "n": 5}, "Sec": {"n": 1}}}
        self.assertEqual(qb.ratio("Prio", CFG, learnt)["source"], "learnt")
        d = qb.ratio("Sec", CFG, learnt)
        self.assertEqual((d["source"], d["r"], d["n"]), ("default", 0.11, 1))
        self.assertAlmostEqual(d["high"], 0.121)
        cfg = {**CFG, "quota_week_ratio": 0.2, "quota_accounts": {"prio": {"week_ratio": 0.09}}}
        self.assertEqual(qb.ratio("Prio", cfg, learnt)["r"], 0.09)          # fragment, case-insensitive
        self.assertEqual(qb.ratio("Sec", cfg, learnt)["r"], 0.2)


class Budget(unittest.TestCase):
    LEARNT = {"ratios": {"Prio": {"r": 0.11, "high": 0.11, "n": 6}}}

    def test_cas_du_15_12_hebdo_limitant(self):
        """5 h empty, weekly 80 %, 5 h reset in 5 h, weekly reset in 6 h: one more 5 h window before the weekly
        reset; the weekly room (10 points / 0.11 ≈ 91 pts of 5 h) limits, not the 5 h (90 − 5 = 85)... here 85 < 91."""
        pts = [pt(NOW - 60, 0.0, NOW + 5 * H, 0.80, NOW + 6 * H)]
        b = qb.account_budget("Prio", CFG, "Prio", pts, self.LEARNT, NOW)
        self.assertTrue(b["known"])
        self.assertEqual((b["cap5"], b["cap7"], b["reserve"], b["windows_left"]), (90, 90, 5, 1))
        self.assertAlmostEqual(b["room5"], 85)
        self.assertAlmostEqual(b["room7"], 10 / 0.11, places=3)
        self.assertEqual(b["limit_now"], "5h")
        self.assertEqual(b["limit_total"], "7d")                            # 85 + 85 > 91
        self.assertAlmostEqual(b["total"], 10 / 0.11, places=3)
        pts = [pt(NOW - 60, 0.0, NOW + 5 * H, 0.86, NOW + 6 * H)]           # weekly 86 %: 4 / 0.11 ≈ 36 pts
        b = qb.account_budget("Prio", CFG, "Prio", pts, self.LEARNT, NOW)
        self.assertEqual(b["limit_now"], "7d")
        self.assertAlmostEqual(b["now"], 4 / 0.11, places=3)

    def test_secondaire_jusqu_au_bout(self):
        pts = [pt(NOW - 60, 0.5, NOW + 2 * H, 0.2, NOW + 3 * 86400)]
        b = qb.account_budget("Sec", CFG, "Prio", pts, {}, NOW)
        self.assertEqual((b["role"], b["cap5"], b["reserve"]), ("secondaire", 98, 0))
        self.assertAlmostEqual(b["now"], 48)
        self.assertEqual(b["windows_left"], math.ceil((3 * 86400 - 2 * H) / (5 * H)))

    def test_inconnu_si_perime(self):
        b = qb.account_budget("Prio", CFG, "Prio", [pt(NOW - 3 * H, 0.5, NOW + H, 0.2, NOW + 86400)], {}, NOW)
        self.assertFalse(b["known"])
        self.assertIsNone(qb.fits(b, 1))
        self.assertIn("budget inconnu", qb.short_text(b))

    def test_vitesse_sans_vieux_releve_redate(self):
        """Old readings (20 %) of task streams still writing, dated too late: neither the last point nor a slope."""
        r5, r7 = NOW + 2 * H, NOW + 3 * 86400
        good = [pt(NOW - 25 * 60, 0.60, r5, 0.5, r7), pt(NOW - 5 * 60, 0.70, r5, 0.5, r7)]
        for late in (0, 15 * 60):
            v = qb.velocity(good + [pt(NOW - late, 0.20, r5, 0.5, r7)], NOW)
            self.assertAlmostEqual(v, 10 / 20, places=3)

    def test_vitesse_et_projection(self):
        r5, r7 = NOW + 2 * H, NOW + 86400
        pts = [pt(NOW - 30 * 60, 0.20, r5, 0.50, r7), pt(NOW - 60, 0.35, r5, 0.51, r7)]
        b = qb.account_budget("Prio", CFG, "Prio", pts, self.LEARNT, NOW)
        self.assertAlmostEqual(b["velocity"], 15 / 29, places=2)            # 15 points in 29 min
        self.assertAlmostEqual(b["proj5"], min(100, 35 + b["velocity"] * 120), places=1)
        self.assertEqual(b["proj7"], min(100.0, 51 + 0.11 * min(b["velocity"] * 24 * 60, 65 + 5 * 100)))

    def test_charge_engagee(self):
        pts = [pt(NOW - 60, 0.5, NOW + 2 * H, 0.2, NOW + 3 * 86400)]
        b = qb.account_budget("Prio", CFG, "Prio", pts, {}, NOW, running=[("opus", "medium", "alpha")] * 2)
        self.assertAlmostEqual(b["committed"], 8.0)                         # 2 × ½ × 8 default points
        self.assertAlmostEqual(b["available"], 35 - 8)
        self.assertTrue(qb.fits(b, 27))
        self.assertFalse(qb.fits(b, 28))
        pts = [pt(NOW - 60, 0.0, NOW + 5 * H, 0.2, NOW + 3 * 86400)]      # empty window: a 200-pt task fits
        b = qb.account_budget("Prio", CFG, "Prio", pts, {}, NOW)
        self.assertTrue(qb.fits(b, 200))
        pts = [pt(NOW - 60, 0.0, NOW + 5 * H, 0.85, NOW + 3 * 86400)]     # weekly room 5 / 0.121 ≈ 41: strict
        b = qb.account_budget("Prio", CFG, "Prio", pts, {}, NOW)
        self.assertTrue(qb.fits(b, 41))
        self.assertFalse(qb.fits(b, 42))

    def test_seuils_de_la_limite_dure(self):
        pts = [pt(NOW - 60, 0.5, NOW + 2 * H, 0.2, NOW + 3 * 86400)]
        cfg = {**CFG, "quota_survival_start": 0, "quota_survival": 0, "quota_producer_reserve": 0}
        b = qb.account_budget("Prio", cfg, "Prio", pts, {}, NOW)
        self.assertEqual((b["cap5"], b["reserve"]), (100, 0))
        self.assertAlmostEqual(b["now"], 50)

    def test_texte(self):
        pts = [pt(NOW - 60, 0.0, NOW + 5 * H, 0.86, NOW + 6 * H)]
        b = qb.account_budget("Prio", CFG, "Prio", pts, self.LEARNT, NOW)
        est = qb.estimate({}, "Prio", CFG, "opus", "medium")
        t = qb.text(b, est, qb.estimate({}, "Prio", CFG, "sonnet"))
        self.assertIn("Prio : tu peux dépenser 36 pts de 5 h", t)
        self.assertIn("facteur limitant : hebdo", t)
        self.assertIn("r = 0,11 (appris sur 6 fenêtres de 5 h)", t)
        self.assertIn("Tâche opus/medium ≈ 8 pts de 5 h (P80, valeur par défaut", t)
        self.assertIn("elle passe maintenant", t)
        self.assertNotIn("{", t)


class Couts(unittest.TestCase):
    def tearDown(self):
        for d in (HOME / "tasks").iterdir():
            for f in d.iterdir():
                f.unlink()
            d.rmdir()

    def task(self, tid, usd, start, end, machine="hub", model="claude-opus-5-5", effort="high", parent=None,
             session="s1", project="alpha"):
        d = HOME / "tasks" / tid
        d.mkdir()
        meta = {"task_id": tid, "machine": machine, "project": project, "effort": effort, "session_id": session,
                "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(start)), "parent": parent}
        (d / "meta.json").write_text(json.dumps(meta))
        (d / "out.json").write_text(json.dumps({"type": "system", "subtype": "init", "model": model}) + "\n"
                                    + json.dumps({"type": "result", "total_cost_usd": usd, "session_id": session}) + "\n")
        (d / "exit").write_text("0")
        os.utime(d / "exit", (end, end))

    def test_suite_de_session_deduite(self):
        self.task("t1", 2.0, NOW - 3 * H, NOW - 2 * H)
        self.task("t2", 3.5, NOW - H, NOW - 0.5 * H, parent="t1")
        self.task("t3", 1.0, NOW - H, NOW - 0.5 * H, machine="pc2", model="claude-sonnet-5-5", session="s2")
        rows = {t["id"]: t for t in qb.task_rows(HOME, CFG, "Prio", NOW)}
        self.assertEqual((rows["t2"]["usd"], rows["t2"]["family"], rows["t2"]["account"]), (1.5, "opus", "Prio"))
        self.assertEqual((rows["t3"]["family"], rows["t3"]["account"]), ("sonnet", "Sec"))

    def test_regression_points_par_dollar(self):
        """Δ5h = 2 pts/$ · $ + 3 pts/h outside tasks, probes every 15 min."""
        tasks, rows = [], []
        r5, u = NOW + 10 * H, 0.0
        for i in range(24):
            t0 = NOW - 6 * H + i * 900
            usd = (i % 4) * 0.5
            if usd:
                tasks.append({"usd": usd, "start": t0, "end": t0 + 900})
            rows.append((t0, u, r5, 0.5, NOW + 86400))
            u += (2 * usd + 3 * 0.25) / 100
        c = qb.conversion(rows, tasks)
        self.assertEqual(c["source"], "learnt")
        self.assertAlmostEqual(c["a"], 2, places=3)
        self.assertAlmostEqual(c["b"], 3, places=3)
        rough = qb.conversion(rows[:6], tasks)                              # too few intervals: upper bound
        self.assertEqual(rough["source"], "rough")
        self.assertGreater(rough["a"], 2)
        self.assertEqual(qb.conversion(rows, []), {})

    def test_estimation_p80_et_cache(self):
        for i in range(6):
            self.task(f"o{i}", 1.0 + i, NOW - 2 * H, NOW - H)
        learnt = qb.learn(CFG, "Prio", NOW, HOME, force=True)
        self.assertTrue((HOME / qb.LEARN_FILE).exists())
        learnt["conv"]["Prio"] = {"a": 2.0, "source": "learnt"}
        est = qb.estimate(learnt, "Prio", CFG, "opus", "high", "alpha")
        self.assertEqual((est["source"], est["n"]), ("learnt", 6))
        self.assertAlmostEqual(est["points"], qb.quantile([1, 2, 3, 4, 5, 6], 0.8) * 2)
        self.assertEqual(qb.estimate(learnt, "Prio", CFG, "sonnet")["source"], "default")
        learnt["conv"]["Prio"] = {"a": 5.0, "source": "rough"}              # upper bound: not used
        self.assertEqual(qb.estimate(learnt, "Prio", CFG, "opus", "high", "alpha")["source"], "default")
        self.assertEqual(qb.estimate(learnt, "Prio", {**CFG, "quota_task_points": {"sonnet": 4}}, "sonnet")["points"], 4)
        (HOME / "tasks" / "o0" / "exit").unlink()
        again = qb.learn(CFG, "Prio", NOW + 60, HOME)                       # < 15 min: cache
        self.assertEqual(len(again["usd"]["opus"]), 6)
        self.assertEqual(len(qb.learn(CFG, "Prio", NOW + 16 * 60, HOME)["usd"]["opus"]), 5)


def outside_rows(days=2, rate=3.0, start=None):
    """Probes every 15 min over `days`, 5 h windows back to back, 5 h usage rising by `rate` pts/h outside tasks."""
    start = (NOW - days * 86400) if start is None else start
    rows = []
    for k in range(int(days * 96)):
        at = start + k * 900
        w0 = start + ((at - start) // (5 * H)) * 5 * H
        rows.append((at, rate * (at - w0) / H / 100, w0 + 5 * H, 0.5, NOW + 30 * 86400))
    return rows


class AdaptiveReserve(unittest.TestCase):
    """Adaptive reserve of the Producer (docs/quota-budget.md#adaptive-reserve): consumption outside tasks per span,
    curve with defaults, floor and max, budget in adaptive mode, share of a task before the 5 h reset."""

    def test_mesure_hors_taches(self):
        sp = qb.producer_spans(outside_rows(), [], None, None, 0.9)
        self.assertAlmostEqual(sp["15"]["p"], 0.75, places=2)              # 3 pts/h
        self.assertAlmostEqual(sp["60"]["p"], 3.0, places=2)
        self.assertGreaterEqual(sp["60"]["n"], qb.RESERVE_MIN_SPANS)
        self.assertAlmostEqual(sp["240"]["p"], 12.0, places=2)

    def test_taches_retranchees(self):
        """A task of 1 $ over 30 min at 2 pts/$: with the learnt conversion it is subtracted; without it, the spans
        it overlaps are dropped."""
        rows = outside_rows()
        t0 = rows[40][0]
        rows = [(at, u + (2.0 / 100) * min(1.0, max(0.0, (at - t0) / 1800)) if r5 == rows[40][2] else u, r5, u7, r7)
                for at, u, r5, u7, r7 in rows]
        tasks = [{"usd": 1.0, "start": t0, "end": t0 + 1800}]
        sp = qb.producer_spans(rows, tasks, 2.0, None, 0.99)
        self.assertAlmostEqual(sp["15"]["p"], 0.75, places=2)
        sp = qb.producer_spans(rows, tasks, None, None, 0.99)
        self.assertAlmostEqual(sp["15"]["p"], 0.75, places=2)
        self.assertLess(sp["15"]["n"], qb.producer_spans(rows, tasks, 2.0, None, 0.99)["15"]["n"])
        since = rows[-20][0]
        self.assertLessEqual(qb.producer_spans(rows, [], None, since, 0.9)["15"]["n"], 19)

    def test_courbe_plancher_et_max(self):
        r = lambda m, learnt={}: qb.producer_reserve(learnt, "Prio", CFG, m)  # noqa: E731
        self.assertEqual(r(15)["points"], 4)                               # 0.75 + 2 < floor 4
        self.assertEqual(r(15)["source"], "default")
        self.assertAlmostEqual(r(120)["points"], 0.05 * 120 + 2)           # 8
        self.assertEqual(r(300)["points"], 15)                             # 0.05 × 300 + 2 = 17 > max 15
        # 240 learnt at 4 but 120 by default at 6: non-decreasing → 6, then proportional beyond 240: 6 × 270 / 240
        self.assertAlmostEqual(r(270, {"reserve": {"Prio": {"240": {"p": 4.0, "n": 30}}}})["need"], 6.75)
        self.assertEqual(r(10000)["points"], 15)
        learnt = {"reserve": {"Prio": {"15": {"p": 3.0, "n": 30}, "30": {"p": 2.0, "n": 30}}}}
        got = r(30, learnt)
        self.assertEqual(got["source"], "mixed")
        self.assertEqual(dict(got["curve"])[30], 3.0)                      # made non-decreasing
        self.assertAlmostEqual(got["points"], 5.0)
        self.assertAlmostEqual(r(7.5, learnt)["need"], 1.5)                # proportional under 15 min
        cfg = dict(CFG, quota_reserve_floor=1, quota_reserve_max=6)
        self.assertEqual(qb.producer_reserve({}, "Prio", cfg, 300)["points"], 6)
        self.assertEqual(qb.producer_reserve({}, "Prio", cfg, 0)["points"], 2)  # margin alone

    def test_cas_du_20_12(self):
        """77 %, reset in 15 min, Opus 8 pts over 45 min. Fixed: room 90 − 5 − 77 = 8. Adaptive: reserve 4 (floor),
        room min(90, 96) − 77 = 13, 8 × 15 / 45 ≈ 2.7 before the reset → fits."""
        learnt = {"ratios": {"Prio": {"r": 0.11, "high": 0.11, "n": 6}}}
        pts = [pt(NOW - 60, 0.77, NOW + 15 * 60, 0.5, NOW + 3 * 86400)]
        b = qb.account_budget("Prio", CFG, "Prio", pts, learnt, NOW)
        self.assertEqual((b["reserve_mode"], b["reserve"]), ("fixed", 5))
        self.assertAlmostEqual(b["room5"], 8)
        self.assertEqual(b["reserve_adaptive"]["points"], 4)               # computed and shown while off
        self.assertIn("Réserve adaptative du", qb.text(b))
        self.assertIn("désactivée", qb.text(b))
        self.assertAlmostEqual(qb.cost_before_reset(b, 8, 45), 8)
        cfg = dict(CFG, quota_reserve_mode="adaptive")
        b = qb.account_budget("Prio", cfg, "Prio", pts, learnt, NOW)
        self.assertEqual((b["reserve_mode"], b["reserve"]), ("adaptive", 4))
        self.assertAlmostEqual(b["room5"], 13)
        self.assertAlmostEqual(qb.cost_before_reset(b, 8, 45), 8 / 3, places=1)
        self.assertTrue(qb.fits(b, 8, 45))
        self.assertTrue(qb.fits(b, 13, None))
        self.assertFalse(qb.fits(b, 14, None))
        pts = [pt(NOW - 60, 0.82, NOW + 3 * H, 0.5, NOW + 3 * 86400)]      # 3 h left: reserve 11, room 89 − 82 = 7
        b = qb.account_budget("Prio", cfg, "Prio", pts, learnt, NOW)
        self.assertAlmostEqual(b["reserve"], 11)
        self.assertFalse(qb.fits(b, 8, 45))
        sec = qb.account_budget("Sec", cfg, "Prio", pts, learnt, NOW)      # secondary account: no reserve
        self.assertEqual((sec["reserve_mode"], sec["reserve"], sec["reserve_adaptive"]), ("fixed", 0, None))

    def test_appris_et_duree(self):
        (HOME / "quota-learn.json").unlink(missing_ok=True)
        rows = [{"at": at, "account": acc, "five_hour": {"used": u, "resetsAt": r5},
                 "seven_day": {"used": u7, "resetsAt": r7}}
                for acc in ("Prio", "Sec") for at, u, r5, u7, r7 in outside_rows()]
        write_history(rows)
        got = qb.learn(CFG, "Prio", NOW, HOME, force=True)
        self.assertIn("Prio", got["reserve"])
        self.assertNotIn("Sec", got["reserve"])                            # secondary: no reserve learnt
        self.assertAlmostEqual(got["reserve"]["Prio"]["60"]["p"], 3.0, places=2)
        self.assertEqual(qb.estimate(got, "Prio", CFG, "opus")["minutes"], qb.DEFAULT_TASK_MINUTES)
        self.assertEqual(qb.estimate({"minutes": {"opus": 20}}, "Prio", CFG, "opus")["minutes"], 20)
        (HOME / "quota-learn.json").unlink(missing_ok=True)


class Budgets(unittest.TestCase):
    def test_tous_les_comptes(self):
        r5 = NOW + 2 * H
        data = {"Prio": {"five_hour": {"used": 0.4, "resets": r5}, "seven_day": {"used": 0.3, "resets": NOW + 86400},
                         "at": NOW - 60}}
        (HOME / "quota.json").write_text(json.dumps({"accounts": data}))
        write_history([])
        res = qb.budgets(CFG, "Prio", NOW, HOME, learnt={})
        self.assertEqual(set(res), {"Prio", "Sec"})
        self.assertTrue(res["Prio"]["known"])
        self.assertFalse(res["Sec"]["known"])
        self.assertIn("Budget Prio : 45 pts de 5 h", qb.short_text(res["Prio"]))


if __name__ == "__main__":
    unittest.main()
