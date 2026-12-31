"""Model and effort per task (run_task / follow_up model, effort): validation, arguments passed to claude,
inheritance by follow_up, model read from the init event, declared MCP tools, desk label.
Fake data (temporary DISPATCH_HOME), simulated ssh. Run: python3 -m unittest discover tests."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import ast
import importlib.util
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from tests.core_names import follow_parts

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent
from tests.producer_prompt import HAS_INSTANCE, mark_instance_skip, producer_text  # noqa: E402
from desk_src import desk_js  # noqa: E402
TMP = tempfile.TemporaryDirectory(prefix="model-effort-test-")
os.environ["DISPATCH_HOME"] = TMP.name
spec = importlib.util.spec_from_file_location("core_model_effort", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
follow_parts(core)


class FakePopen:
    calls = []

    def __init__(self, cmd, **kw):
        FakePopen.calls.append(cmd)
        self.pid = 999999


class Launch(unittest.TestCase):
    def setUp(self):
        core.save_config({"machines": {"pc": {"host": "pc", "shell": "cmd", "claude": "claude"}},
                          "projects": {"p": {"machine": "pc", "path": r"C:\p", "notes": "",
                                             "permission_mode": "auto", "allowed_tools": [], "model": None}}})
        self._orig = core.check_dir, core.subprocess.Popen, core.reach_check
        core.check_dir = lambda *a, **kw: ("ok", "")
        core.reach_check = lambda *a, **kw: None  # machine joignable : tests/test_joignable.py
        core.subprocess.Popen = FakePopen
        FakePopen.calls.clear()

    def tearDown(self):
        core.check_dir, core.subprocess.Popen, core.reach_check = self._orig

    def remote(self):
        return FakePopen.calls[-1][-1].replace('"', "")  # remote command passed to ssh (cmd: arguments in quotes)

    def test_identifiant_deja_pris(self):
        """An id already taken is drawn again: the launch does not fail on the folder of another task."""
        g = core.new_task_id.__globals__
        class Drawn:
            def __init__(self, h):
                self.hex = h
        draws = iter(["aaaa1111", "aaaa2222", "bbbb3333"])
        orig = g["uuid"], g["time"]
        g["uuid"] = type("U", (), {"uuid4": staticmethod(lambda: Drawn(next(draws)))})
        g["time"] = type("T", (), {"strftime": staticmethod(lambda f: "1230-101112-")})
        try:
            (core.TASKS / "1230-101112-aaaa").mkdir(parents=True)
            self.assertEqual(core.new_task_id(), "1230-101112-bbbb")
        finally:
            g["uuid"], g["time"] = orig

    def test_defaut_inchange(self):
        out = core.run_task("p", "lis le code")
        self.assertNotIn("--model", self.remote())
        self.assertIn("--effort medium", self.remote())  # default: medium
        tid = out.split()[1]
        meta = core.read_meta(core.task_dir(tid))
        self.assertIsNone(meta["model"])
        self.assertEqual(meta["effort"], "medium")

    def test_modele_et_effort_transmis(self):
        out = core.run_task("p", "explique", model="Sonnet", effort="MEDIUM")
        self.assertIn("--model sonnet", self.remote())
        self.assertIn("--effort medium", self.remote())
        self.assertIn("[sonnet · effort medium]", out)
        meta = core.read_meta(core.task_dir(out.split()[1]))
        self.assertEqual((meta["model"], meta["effort"]), ("sonnet", "medium"))
        self.assertIn("[sonnet · effort medium]", core.tasks(only_active=False))

    def test_nom_complet_et_modele_du_projet(self):
        core.run_task("p", "x", model="claude-opus-5-5[1m]")
        self.assertIn("claude-opus-5-5[1m]", self.remote())
        cfg = core.load_config()
        cfg["projects"]["p"]["model"] = "haiku"
        core.save_config(cfg)
        core.run_task("p", "x")
        self.assertIn("--model haiku", self.remote())
        core.run_task("p", "x", model="opus")  # the task comes before the project
        self.assertIn("--model opus", self.remote())
        self.assertNotIn("--model haiku", self.remote())  # haiku stays in --agents (collecte)

    def test_valeurs_refusees_sans_rien_lancer(self):
        before = set(core.TASKS.iterdir())
        for kw in ({"model": "gpt-5"}, {"model": "opus; rm -rf"}, {"effort": "extreme"}, {"effort": "low"}):
            with self.assertRaises(ValueError) as e:
                core.run_task("p", "x", **kw)
            self.assertTrue("non reconnu" in str(e.exception) or "refusé" in str(e.exception))
        self.assertEqual(set(core.TASKS.iterdir()), before)
        self.assertEqual(FakePopen.calls, [])
        with self.assertRaises(ValueError):
            core.register_project("q", "pc", r"C:\q", model="gpt")

    def finish(self, tid):
        d = core.task_dir(tid)
        (d / "out.json").write_text(json.dumps({"type": "result", "is_error": False, "result": "Fait.",
                                                "session_id": core.read_meta(d)["session_id"]}) + "\n")
        (d / "exit").write_text("0")

    def test_follow_up_herite_ou_change(self):
        first = core.run_task("p", "x", model="haiku", effort="medium").split()[1]
        self.finish(first)
        second = core.follow_up(first, "suite").split()[1]
        cmd = self.remote()
        self.assertIn("--resume", cmd)
        self.assertIn("--model haiku", cmd)
        self.assertIn("--effort medium", cmd)
        self.finish(second)
        third = core.follow_up(second, "plus fort", model="opus", effort="high", allow_high=True).split()[1]
        self.assertIn("--model opus", self.remote())
        self.assertIn("--effort high", self.remote())
        meta = core.read_meta(core.task_dir(third))
        self.assertEqual((meta["model"], meta["effort"], meta["parent"]), ("opus", "high", second))
        self.finish(third)
        with self.assertRaises(ValueError):
            core.follow_up(third, "x", effort="turbo")

    def finish_big(self, tid, model=None, ctx=180_000):
        """Realistic end: init event (real model), last main call with its usage, result. model: by default the
        one the task asked for, claude-opus-5-5[1m] when it asked for none."""
        d = core.task_dir(tid)
        asked = core.read_meta(d).get("model")
        model = model or core.MODEL_CURRENT.get(asked, asked) or "claude-opus-5-5[1m]"
        sid = core.read_meta(d)["session_id"]
        usage = {"input_tokens": 2, "cache_read_input_tokens": ctx - 1002, "cache_creation_input_tokens": 1000}
        lines = [{"type": "system", "subtype": "init", "model": model, "session_id": sid},
                 {"type": "assistant", "parent_tool_use_id": None, "message": {"model": model, "usage": usage}},
                 {"type": "assistant", "parent_tool_use_id": "toolu_x",  # sub-agent: ignored
                  "message": {"usage": {"input_tokens": 5, "cache_read_input_tokens": 0}}},
                 {"type": "result", "is_error": False, "result": "Fait.", "session_id": sid}]
        (d / "out.json").write_text("".join(json.dumps(x) + "\n" for x in lines))
        (d / "exit").write_text("0")

    def test_avertit_changement_de_modele(self):
        first = core.run_task("p", "x").split()[1]
        self.finish_big(first)
        self.assertEqual(core.last_context(core.task_dir(first)), 180_000)
        out = core.follow_up(first, "suite", model="sonnet", confirm_cost=True)  # ≥ follow_cost_guard: confirmed
        self.assertTrue(out.startswith("Tâche "), out)  # usual answer first: launched
        self.assertIn("--model sonnet", self.remote())
        self.assertIn("⚠ cache : changement de modèle (claude-opus-5-5 → sonnet) sur un contexte de 180k", out)
        self.assertIn("≈ 0,72 $", out)   # 180k x 2 x $2/M (cold write on Sonnet)
        self.assertIn("≈ 0,04 $", out)   # 180k × 0,05 × 4 $/M (relecture en cache en Opus)
        second = out.split()[1]
        # No warning: same model (alias or full name), inherited model, small context, more than an hour
        old = "claude-opus-5-5[1m]"
        for kw, run, ctx, age in (({"model": "opus"}, "claude-opus-5-6", 180_000, 0),
                                  ({"model": "claude-opus-5-5"}, old, 180_000, 0), ({}, old, 180_000, 0),
                                  ({"model": "sonnet"}, old, 30_000, 0), ({"model": "sonnet"}, old, 180_000, 3700)):
            self.finish_big(second, model=run, ctx=ctx)
            if age:
                t = core.time.time() - age
                for f in ("out.json", "exit"):
                    os.utime(core.task_dir(second) / f, (t, t))
            out = core.follow_up(second, "encore", confirm_cost=True, **kw)
            self.assertNotIn("⚠ cache", out, (kw, ctx, age))
            second = out.split()[1]
        # Old task without usable stream: nothing (no error)
        self.finish(second)
        self.assertNotIn("⚠ cache", core.follow_up(second, "x", model="haiku"))

    def test_avertit_contexte_lourd(self):
        """A follow-up on a heavy session re-reads it every turn: warning (the refusals: test_garde_cout_*)."""
        first = core.run_task("p", "x").split()[1]
        self.finish_big(first, ctx=300_000)
        out = core.follow_up(first, "petite retouche", confirm_cost=True)
        self.assertTrue(out.startswith("Tâche "), out)
        self.assertIn("⚠ contexte lourd : cette session relit 300k tokens à chaque tour", out)
        self.assertIn("puis ≈ 0,06 $ par tour", out)  # 300k × 0,05 × 4 $/M (cache read, Opus)
        self.assertIn("≈ 1,20 $ de relecture seule pour une retouche de 20 tours", out)
        self.assertIn("tâche neuve", out)
        self.assertNotIn("⚠ cache", out)
        second = out.split()[1]
        # Cache expired: the first turn rewrites the context cold (300k × 2 × 4 $/M)
        self.finish_big(second, ctx=300_000)
        t = core.time.time() - 3700
        for f in ("out.json", "exit"):
            os.utime(core.task_dir(second) / f, (t, t))
        out = core.follow_up(second, "encore", confirm_cost=True)
        self.assertIn("1er tour ≈ 2,40 $", out)
        third = out.split()[1]
        # Model change: only the cache warning (one warning); small context: nothing
        self.finish_big(third, ctx=300_000)
        out = core.follow_up(third, "x", model="sonnet", confirm_cost=True)
        self.assertIn("⚠ cache", out)
        self.assertNotIn("contexte lourd", out)
        fourth = out.split()[1]
        self.finish_big(fourth, ctx=100_000)
        self.assertNotIn("contexte lourd", core.follow_up(fourth, "x"))

    def age(self, tid, seconds):
        t = core.time.time() - seconds
        for f in ("out.json", "exit"):
            os.utime(core.task_dir(tid) / f, (t, t))

    def refused(self, tid, **kw):
        n = len(FakePopen.calls)
        before = set(core.TASKS.iterdir())
        with self.assertRaises(ValueError) as e:
            core.follow_up(tid, "retouche", **kw)
        self.assertEqual(len(FakePopen.calls), n, "nothing launched")
        self.assertEqual(set(core.TASKS.iterdir()), before, "no task created")
        return str(e.exception)

    def test_garde_cout_cache_expire(self):
        first = core.run_task("p", "x").split()[1]
        self.finish_big(first, ctx=200_000)
        self.age(first, 3700)
        msg = self.refused(first)
        self.assertIn("REFUSÉ — follow_up non lancé (garde-fou coût)", msg)
        self.assertIn("contexte de 200k tokens", msg)
        self.assertIn("le cache de prompt a expiré (dernier appel il y a 61 min, cache de 60 min)", msg)
        self.assertIn("≈ 1,60 $", msg)   # 200k × 2 × 4 $/M (cold write, Opus)
        self.assertIn("confirm_cost=true", msg)
        self.assertIn("run_task", msg)
        # Same model as before (alias) does not save it: the cache is expired anyway
        self.assertIn("a expiré", self.refused(first, model="opus"))
        self.assertIn("setting follow_cost_guard" if False else "follow_cost_guard", msg)

    def test_garde_cout_plafond_et_changement_recent(self):
        first = core.run_task("p", "x").split()[1]
        # Rule 3: another model within the hour on 75k (below follow_cost_guard)
        self.finish_big(first, ctx=75_000)
        msg = self.refused(first, model="sonnet")
        self.assertIn("le modèle change", msg)
        self.assertIn("follow_cost_switch", msg)
        self.assertIn("confirm_cost=true", msg)
        # Same model, below 50k, older than the cache: launched
        self.finish_big(first, ctx=40_000)
        tid = core.follow_up(first, "x", model="sonnet").split()[1]
        self.finish_big(tid, ctx=75_000)
        self.age(tid, 3700)
        tid = core.follow_up(tid, "x", model="haiku").split()[1]
        # Rule 2: > 250k even with a warm cache and the same model
        self.finish_big(tid, ctx=319_000)
        msg = self.refused(tid)
        self.assertIn("plafond de 250k", msg)
        self.assertIn("follow_cost_max", msg)
        self.assertIn("run_task", msg)
        self.assertIn("confirm_cost=true", msg)
        self.assertIn("319k", msg)
        out = core.follow_up(tid, "x", confirm_cost=True)
        self.assertTrue(out.startswith("Tâche "), out)
        tid = out.split()[1]
        # Exactly the ceiling passes; settings: raised, 0 = off
        self.finish_big(tid, ctx=250_000)
        tid = core.follow_up(tid, "x").split()[1]
        for env in ({"MAESTRO_FOLLOW_COST_MAX": "400000"}, {"MAESTRO_FOLLOW_COST_MAX": "0"}):
            self.finish_big(tid, ctx=319_000)
            with mock.patch.dict(os.environ, env):
                tid = core.follow_up(tid, "x").split()[1]
        self.finish_big(tid, ctx=75_000)
        with mock.patch.dict(os.environ, {"MAESTRO_FOLLOW_COST_SWITCH": "0"}):
            tid = core.follow_up(tid, "x", model="sonnet").split()[1]
        self.finish_big(tid, ctx=75_000)
        with mock.patch.dict(os.environ, {"MAESTRO_FOLLOW_COST_SWITCH": "100000"}):
            tid = core.follow_up(tid, "x", model="haiku").split()[1]

    def test_garde_cout_changement_de_modele(self):
        first = core.run_task("p", "x").split()[1]
        self.finish_big(first, ctx=180_000)  # recent: only the model change loses the cache
        msg = self.refused(first, model="sonnet")
        self.assertIn("le modèle change (claude-opus-5-5 → sonnet)", msg)
        self.assertNotIn("a expiré", msg)
        self.assertIn("≈ 0,72 $", msg)   # 180k × 2 × 2 $/M (cold write, Sonnet)
        # Both reasons together
        self.age(first, 4000)
        msg = self.refused(first, model="haiku")
        self.assertIn("a expiré", msg)
        self.assertIn("le modèle change", msg)

    def test_garde_cout_changement_de_version(self):
        """The cache is per exact model: a 5.5 session resumed with an alias that now gives 5.6 loses it."""
        first = core.run_task("p", "x", model="opus").split()[1]
        why = "le modèle change (claude-opus-5-5 → claude-opus-5-6)"
        for run in ("claude-opus-5-5", "claude-opus-5-5[1m]"):
            self.finish_big(first, model=run, ctx=75_000)
            for kw in ({}, {"model": "opus"}):  # alias inherited from the previous task, or asked again
                msg = self.refused(first, **kw)
                self.assertIn(why, msg)
                self.assertIn("follow_cost_switch", msg)
        self.finish_big(first, model="claude-opus-5-5", ctx=180_000)
        self.assertIn(why, self.refused(first))
        out = core.follow_up(first, "x", confirm_cost=True)
        self.assertIn("⚠ cache : changement de modèle (claude-opus-5-5 → claude-opus-5-6)", out)
        tid = out.split()[1]
        # Session's exact model asked, or a last run newer than MODEL_CURRENT (late table): cache kept, launched
        for run, kw in (("claude-opus-5-5", {"model": "claude-opus-5-5"}), ("claude-opus-5-7", {"model": "opus"}),
                        ("claude-opus-5-6", {})):
            self.finish_big(tid, model=run, ctx=75_000)
            out = core.follow_up(tid, "x", **kw)
            self.assertNotIn("⚠ cache", out)
            tid = out.split()[1]
        self.finish_big(tid, model="claude-opus-5-6", ctx=75_000)
        self.assertIn("(claude-opus-5-6 → claude-opus-5-5)", self.refused(tid, model="claude-opus-5-5"))

    def test_garde_cout_sans_modele_demande(self):
        """No model in the call, the task or the project: claude keeps the session's exact model, no switch. The
        project's default model counts (launch applies it)."""
        first = core.run_task("p", "x").split()[1]
        self.finish_big(first, model="claude-opus-5-5", ctx=75_000)
        cfg = core.load_config()
        cfg["projects"]["p"]["model"] = "opus"
        core.save_config(cfg)
        self.assertIn("(claude-opus-5-5 → claude-opus-5-6)", self.refused(first))
        cfg["projects"]["p"]["model"] = None
        core.save_config(cfg)
        self.assertNotIn("⚠ cache", core.follow_up(first, "x"))
        self.assertNotIn("--model", self.remote())

    def test_version_et_fenetre(self):
        for name, v, window in (("claude-opus-5-6", (5, 6), 1_000_000), ("claude-opus-5-5[1m]", (5, 5), 1_000_000),
                                ("claude-haiku-5-5", (5, 5), 1_000_000), ("claude-sonnet-4-5[1m]", (4, 5), 1_000_000),
                                ("claude-haiku-4-5-20251001", (4, 5), None), ("claude-sonnet-4-20250514", (4, 0), None),
                                ("opus", None, None), ("", None, None), (None, None, None)):
            self.assertEqual((core.model_version(name), core.context_window(name)), (v, window), name)
        for alias in core.MODEL_ALIASES:
            self.assertIsNotNone(core.model_version(core.MODEL_CURRENT[alias]))

    def test_garde_cout_ancien_module_settings(self):
        """MCP server: core.py recompiled after a deploy, settings module still the old one (keys unknown)."""
        first = core.run_task("p", "x").split()[1]
        self.finish_big(first, ctx=200_000)
        self.age(first, 3700)
        keys = {k: core.settings.BY_KEY[k] for k in ("follow_cost_guard", "follow_cost_switch", "follow_cost_max",
                                                     "prompt_cache_ttl")}
        try:
            for k in keys:
                del core.settings.BY_KEY[k]
            self.assertIn("a expiré", self.refused(first))  # defaults: 150k, 50k, 250k, 1 h
        finally:
            core.settings.BY_KEY.update(keys)

    def test_garde_cout_confirm_cost(self):
        first = core.run_task("p", "x").split()[1]
        self.finish_big(first, ctx=300_000)
        self.age(first, 3700)
        out = core.follow_up(first, "retouche", confirm_cost=True)
        self.assertTrue(out.startswith("Tâche "), out)
        self.assertIn("--resume", self.remote())
        self.assertIn("⚠ contexte lourd", out)  # the warning stays

    def test_garde_cout_sans_refus(self):
        first = core.run_task("p", "x").split()[1]
        # Under the threshold, cache expired and model changed: launched (warnings only)
        self.finish_big(first, ctx=140_000)
        self.age(first, 3700)
        tid = core.follow_up(first, "x", model="sonnet").split()[1]
        # Above the threshold, warm cache, same model (inherited or alias): launched
        self.finish_big(tid, ctx=240_000)
        tid = core.follow_up(tid, "x").split()[1]
        self.finish_big(tid, ctx=240_000)
        tid = core.follow_up(tid, "x", model="sonnet").split()[1]
        # Settings (instance or environment): threshold raised, 0 = off, longer cache lifetime
        for env in ({"MAESTRO_FOLLOW_COST_GUARD": "400000"}, {"MAESTRO_FOLLOW_COST_GUARD": "0"},
                    {"MAESTRO_PROMPT_CACHE_TTL": "7200"}):
            self.finish_big(tid, ctx=240_000)
            self.age(tid, 3700)
            with mock.patch.dict(os.environ, env):
                tid = core.follow_up(tid, "x").split()[1]
        self.assertTrue(core.read_meta(core.task_dir(tid))["parent"])

    def test_garde_cout_pas_pour_les_relances_automatiques(self):
        first = core.run_task("p", "x").split()[1]
        self.finish_big(first, ctx=300_000)
        self.age(first, 3700)
        # Unread injected messages relaunched by dispatch (slip_flush, called by maestro-events)
        late = [{"id": "s1", "by": "le Producer", "at": core.time.time(), "text": "jamais lu"}]
        with mock.patch.object(core, "late_slips", lambda d: late), mock.patch.object(core, "_mark_sent", lambda *a: None):
            text = core.slip_flush(first)
        self.assertTrue(text.startswith("Tâche "), text)
        self.assertIn("--resume", self.remote())
        # Follow-up started from the quota queue (also the resumption after a hard-limit cut), model changed
        other = core.run_task("p", "y").split()[1]
        self.finish_big(other, ctx=300_000)
        self.age(other, 3700)
        cfg = core.load_config()
        sid = core.read_meta(core.task_dir(other))["session_id"]
        qid = core.enqueue(cfg, "follow", "p", "suite", {"account": "main", "why": "test"}, model="sonnet",
                           parent=other, session_id=sid, extra={"survival_resume": other})
        n = len(FakePopen.calls)
        out = core.start_queued(qid)
        self.assertEqual(len(FakePopen.calls), n + 1, out)
        self.assertIn("--resume", self.remote())

    def test_machine_nommee(self):
        """Frictions 2026-12-08: a dictated "linuxchan" was read as another machine. machine= is checked."""
        cfg = core.load_config()
        cfg["machines"]["chantal"] = {"host": "pc-chantal", "shell": "cmd", "claude": "claude"}
        core.save_config(cfg)
        for name in ("pc", "PC", " pc "):
            core.run_task("p", "x", machine=name)
        n = len(FakePopen.calls)
        before = set(core.TASKS.iterdir())
        with self.assertRaises(ValueError) as e:
            core.run_task("p", "x", machine="linuxchan")
        self.assertIn("REFUSÉ — machine « linuxchan » inconnue du registre (machines : chantal, pc)", str(e.exception))
        self.assertIn("ne devine pas", str(e.exception))
        for other in ("chantal", "pc-chantal"):
            with self.assertRaises(ValueError) as e:
                core.run_task("p", "x", machine=other)
            self.assertIn("le projet p tourne sur la machine pc", str(e.exception))
        self.assertEqual((len(FakePopen.calls), set(core.TASKS.iterdir())), (n, before))  # nothing launched
        src = (ROOT / "dispatch" / "server.py").read_text(encoding="utf-8")
        self.assertIn("machine=machine", src)
        self.assertIn("never guess a mangled or dictated name", src)

    def test_regle_effort(self):
        for kw in ({"effort": "low"}, {"model": "haiku", "effort": "low"}, {"effort": "high"},
                   {"model": "sonnet", "effort": "xhigh"}, {"model": "haiku", "effort": "max"}):
            with self.assertRaises(ValueError) as e:
                core.run_task("p", "x", **kw)
            self.assertTrue("refusé" in str(e.exception), kw)
        # the rule (not a sentence of the prompt): low refused for all models, even with the allow_high waiver
        for model in (None, "opus", "sonnet", "haiku", "fable"):
            for allow in (False, True):
                with self.assertRaises(ValueError, msg=f"low accepté : {model}, allow_high={allow}") as e:
                    core.run_task("p", "x", model=model, effort="low", allow_high=allow)
                self.assertIn("low", str(e.exception))
        self.assertEqual(FakePopen.calls, [])
        core.run_task("p", "x", model="haiku", effort="high")  # haiku: high allowed
        self.assertIn("--effort high", self.remote())
        core.run_task("p", "x", model="opus", effort="high", allow_high=True)  # explicit waiver
        self.assertIn("--effort high", self.remote())
        core.run_task("p", "x", model="opus")
        self.assertIn("--effort medium", self.remote())

    def test_suite_regle_et_ancien_low(self):
        first = core.run_task("p", "x", model="opus").split()[1]
        self.finish(first)
        with self.assertRaises(ValueError):
            core.follow_up(first, "s", effort="high")
        d = core.task_dir(first)
        m = core.read_meta(d)
        m["effort"] = "low"  # old task
        core.write_meta(d, m)
        core.follow_up(first, "suite")
        self.assertIn("--effort medium", self.remote())

    def test_consigne_workers(self):
        self.assertIn("low", core.SUBAGENT_RULE)
        self.assertIn("medium", core.SUBAGENT_RULE)


class RunModel(unittest.TestCase):
    def test_init(self):
        d = Path(TMP.name) / "rm"
        d.mkdir()
        self.assertEqual(core.run_model(d), "")
        (d / "out.json").write_text('{"type":"system","subtype":"init","model":"claude-opus-5-5[1m]"}\n'
                                    '{"type":"result","result":"ok"}\n')
        self.assertEqual(core.run_model(d), "claude-opus-5-5[1m]")


class Declarations(unittest.TestCase):
    def test_outils_mcp(self):
        tree = ast.parse((ROOT / "dispatch" / "server.py").read_text(encoding="utf-8"))
        funcs = {f.name: f for f in tree.body if isinstance(f, ast.FunctionDef)}
        for name in ("run_task", "follow_up"):
            args = [a.arg for a in funcs[name].args.args]
            i = args.index("model")
            self.assertEqual(args[i:i + 3], ["model", "effort", "allow_high"], name)
            src = ast.get_source_segment((ROOT / "dispatch" / "server.py").read_text(encoding="utf-8"), funcs[name])
            self.assertIn("model=model, effort=effort, allow_high=allow_high", src)
        self.assertIn("haiku", core.run_task.__doc__)
        self.assertEqual([a.arg for a in funcs["follow_up"].args.args][-4:],
                         ["confirm_cost", "relay", "attachments", "loads_model"])
        src = ast.get_source_segment((ROOT / "dispatch" / "server.py").read_text(encoding="utf-8"), funcs["follow_up"])
        self.assertIn("confirm_cost=confirm_cost", src)
        self.assertIn("relay=relay", src)
        self.assertIn("attachments=attachments", src)  # docs/attachments.md#from-the-producer
        self.assertIn("loads_model=loads_model", src)  # docs/memory.md
        self.assertIn("confirm_cost=True", ast.get_docstring(funcs["follow_up"]))


class Consignes(unittest.TestCase):
    """Director's rule (2026-12-07): Haiku never for code, Sonnet only for simple, very well defined code,
    Opus for the rest; sub-agent instruction in the preamble of workers and meetings."""
    def test_regle_modele(self):
        r = core.MODEL_RULE
        self.assertIn("jamais de code", r)
        self.assertIn("Sonnet medium : tâches de pure exécution de code", r)
        self.assertIn("Opus medium : tout le reste", r)
        self.assertIn("Jamais l'effort low", r)
        # Director, 2026-12-13: collecting counts as research (Haiku)
        self.assertIn("Haiku : uniquement documentation simple ou recherche (collecter et extraire des faits compte "
                      "comme de la recherche)", r)
        for text in (core.run_task.__doc__, (ROOT / "dispatch" / "server.py").read_text(encoding="utf-8")):
            self.assertIn("never for code", text)  # tool descriptions, in English
            self.assertIn("allow_high=true", text)
            self.assertNotIn("sonnet or haiku", text)
        # the Producer prompt mentions it: `low` cited with a refusal, in the paragraph on model and effort
        if HAS_INSTANCE:  # Producer prompt = prompts/producer.md + the Director's overlay
            claude_md = producer_text()
            para = next((b for b in claude_md.split("\n\n") if "`effort`" in b and "`low`" in b), "")
            self.assertRegex(para, r"(?is)(refuse|never|jamais).{0,40}`low`|`low`.{0,40}(refus|never|jamais)",
                             "prompt du Producer : la règle « low refusé » doit rester dite")
        else:
            mark_instance_skip("Consignes.test_regle_modele (Producer prompt part)")

    def test_sous_agents(self):
        brief = core.WORKER_BRIEF
        self.assertIn(core.SUBAGENT_RULE, brief)
        self.assertIn(core.MODEL_RULE, brief)
        for words in ("indépendantes et volumineuses", "pas ce que tu finis toi-même", "ni pour vérifier",
                      "sans refaire le travail", "étapes, fichiers, critère de fin",
                      # frictions 2026-12-13: delegate reading and collecting, measurable report
                      "lire ou collecter",
                      # opens with the use; judgement stays with the lead; collecte before a long reading
                      "pour une collecte volumineuse ou un gros travail indépendant", "jugement reste chez toi",
                      "seulement pour un gros travail indépendant", "plus de 5 gros fichiers", "ne relis pas",
                      "Garde pour toi le raisonnement", "'Sous-agents :'",
                      # audit of 2026-12-18: agents given by dispatch, routing, condensed return
                      "`collecte`", "`execution`", "Opus", "2 000 tokens", "réellement lancé"):
            self.assertIn(words, core.SUBAGENT_RULE)
        for words in ("protège ton contexte", "cadrage reste flou",
                      "en parallèle quand c'est possible", "Vérifie toujours"):  # official audit of 2026-12-10
            self.assertNotIn(words, core.SUBAGENT_RULE)
        self.assertLess(brief.index(core.SUBAGENT_RULE), brief.index("Tâche :"))
        meeting = core.MEETING_BRIEF.format(project="p")
        self.assertIn(core.MODEL_RULE, meeting)
        self.assertIn("modèle conseillé", meeting)
        self.assertIn(core.SUBAGENT_WHEN, meeting)
        self.assertNotIn("résultat toujours vérifié", meeting)
        self.assertLess(len(core.SUBAGENT_RULE), 1900)  # a short paragraph

    def test_non_verifie(self):
        rule = core.prompts.render("unverified_rule", lg="fr")
        self.assertIn(rule, core.WORKER_BRIEF)
        for words in ("comportement non testé comme fait", "pas regardé une capture", "première phrase",
                      "« non vérifié »", "pourrait changer la décision"):
            self.assertIn(words, rule)
        en = core.prompts.render("unverified_rule", lg="en")
        for words in ("not looked at a capture", "first sentence", "'not verified'", "decision"):
            self.assertIn(words, en)

    def test_depot_propre_apres_checkin(self):
        """Hygiene rule 5: phantom changes undone after check-in / commit, byte for byte, without cm diff."""
        for local in (True, False):
            rule = core.hygiene_rule("t", local)
            self.assertIn(core.WORKSPACE_RULE, rule)
        r = core.WORKSPACE_RULE
        for words in ("check-in", "identique à l'octet", "cm undo", "git checkout --", "git diff --quiet",
                      "jamais `cm diff`", "n'annule jamais", "compte rendu"):
            self.assertIn(words, r)
        self.assertNotIn("check-in", core.MEETING_BRIEF)  # read-only meeting: nothing to undo
        self.assertLess(len(r), 700)

    def test_pas_de_git_stash(self):
        """Frictions 2026-12-08: the stash is shared by all worktrees of a repository."""
        for local in (True, False):
            rule = core.hygiene_rule("t", local)
            self.assertIn("6) jamais de `git stash`", rule)
            self.assertIn("commune à tous les worktrees", rule)
        self.assertIn("never `git stash`", (ROOT / "prompts" / "worker" / "en.md").read_text(encoding="utf-8"))

    def test_temp_dans_outputs_tmp(self):
        """Lot W 2026-12-16: temp files only in outputs/<task_id>/tmp/, never a root, no deletion workaround."""
        self.assertIn("/t/tmp/", core.hygiene_rule("t", True))
        self.assertIn("\\t\\tmp\\", core.hygiene_rule("t", False))
        for local in (True, False):
            rule = core.hygiene_rule("t", local)
            self.assertIn("7) les fichiers et dossiers temporaires vont uniquement dans", rule)
            self.assertIn("ne contourne jamais un refus de suppression", rule)
        self.assertIn("never work around a refused deletion",
                      (ROOT / "prompts" / "worker" / "en.md").read_text(encoding="utf-8"))

    def test_brouillons_sans_contradiction(self):
        """Rule 1 deletes only outside the tmp folder that rule 7 leaves to the purge; rule 8: how to delete, a refusal stands."""
        for local, tmp in ((True, "/t/tmp/"), (False, "\\t\\tmp\\")):
            rule = core.hygiene_rule("t", local)
            first, seventh = rule[rule.index("1) "):rule.index("2) ")], rule[rule.index("7) "):rule.index("8) ")]
            self.assertIn("que tu as créés hors de", first)
            for part in (first, seventh):
                self.assertIn(tmp, part)
            self.assertIn("n'y supprime rien", seventh)
            for words in ("chemin complet et littéral (ni variable, ni joker, ni `~`, ni `..`)", "jamais un dossier qui sert à plusieurs tâches",
                          "si c'est refusé, laisse le fichier et cite-le dans le compte rendu", "signale-le sans l'afficher"):
                self.assertIn(words, rule[rule.index("8) "):])
            self.assertNotIn("{{", rule)
        en = (ROOT / "prompts" / "worker" / "en.md").read_text(encoding="utf-8")
        for words in ("you created outside {{tmp}}", "delete nothing there", "full literal path", "leave the file and name it in the report"):
            self.assertIn(words, en)

    def test_memes_reperes_question_et_rapport(self):
        """Frictions 2026-12-08: report said 1/2/2b/3/4, the QUESTION: said A–E."""
        self.assertIn("mêmes lettres que la question", core.WORKER_BRIEF)


try:
    import test_layout as tl
except ImportError:
    tl = None


@unittest.skipUnless(tl and tl.CHROMIUM, "Chromium absent")
class LabelJs(unittest.TestCase):
    def test_libelle(self):
        js = desk_js()
        fn = re.search(r"^function modelLabel\(d\) \{.*?^\}", js, re.S | re.M).group(0)
        # i18n.js stand-in (lot 10b): the function alone, with the French texts of the catalogue
        fr = json.loads((ROOT / "i18n" / "fr.json").read_text(encoding="utf-8"))
        fn = ("const i18n = { t: (k, ...a) => (" + json.dumps({k: fr[k] for k in ("ui.modele_effort", "ui.modele_du_pc", "ui.du_pc")}, ensure_ascii=False)
              + r")[k].replace(/\{(\d+)\}/g, (m, i) => a[i]) };" + "\n" + fn)
        cases = """const out = [modelLabel({model_used: 'claude-opus-5-5[1m]'}), modelLabel({model_used: 'claude-opus-5-6'}), modelLabel({model: 'sonnet', effort: 'low'}),
          modelLabel({}), modelLabel({model_used: 'claude-haiku-5-5', model: 'haiku', effort: 'max'})];
        document.body.insertAdjacentHTML('beforeend', '<pre id="r">' + JSON.stringify(out) + '</pre>');"""
        with tempfile.TemporaryDirectory(prefix="label-js-") as tmp:
            got = tl.chromium_eval(tmp, f'<!doctype html><meta charset="utf-8"><body><script>{fn}\n{cases}</script>')
        self.assertEqual(got, ["opus 5.5 · effort du PC", "opus 5.6 · effort du PC", "sonnet · effort low", "", "haiku 5.5 · effort max"])


if __name__ == "__main__":
    unittest.main()
