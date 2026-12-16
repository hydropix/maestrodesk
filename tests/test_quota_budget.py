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
