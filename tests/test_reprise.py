"""Reliable resume after /clear (incident of 2026-12-08: SessionStart hook output of 15.5 KB shown truncated,
account freeze ignored): hook output under Claude Code's display limit, constraints first, full text
in session-context.md; account freeze declared in the registry (open_loops.freeze_of) and refusal of run_task /
follow_up by dispatch. Run: python3 -m unittest tests.test_reprise (no network, no tmux)."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "maestro/.claude/hooks/open-loops.sh"
TMP = tempfile.TemporaryDirectory(prefix="reprise-test-")
os.environ["DISPATCH_HOME"] = TMP.name + "/dispatch"
os.environ["MAESTRO_OPEN_LOOPS"] = TMP.name + "/open-loops.json"
sys.path.insert(0, str(ROOT / "dispatch"))
sys.modules.pop("open_loops", None)
import open_loops  # noqa: E402

spec = importlib.util.spec_from_file_location("core_reprise", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
LOOPS = Path(os.environ["MAESTRO_OPEN_LOOPS"])

# Claude Code limit: beyond 10,000 characters, the model only sees a 2 KB preview. Target: < 8 KB.
LIMIT_BYTES = 8000
CLAUDE_LIMIT_CHARS = 10000
LONG = ("Texte volontairement long, avec des accents (é, è, à, ç) et des détails qui débordent. " * 60).strip()


def hm(t):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def item(iid, status="todo", **kw):
    return {"id": iid, "project": "p", "question": f"faire {iid}", "status": status, "date": "2026-12-08", **kw}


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


class Hook(unittest.TestCase):
    """Hook output bounded, constraints first, nothing lost (session-context.md)."""

    def run_hook(self, items, source="startup", handoff=None, messages=(), raw=None):
        d = Path(tempfile.mkdtemp(dir=TMP.name))
        (d / "open-loops.json").write_text(raw if raw is not None else json.dumps({"items": items}), encoding="utf-8")
        if handoff is not None:
            (d / "handoff.md").write_text(handoff, encoding="utf-8")
        hook = {"source": source}
        if messages:
            tr = d / "transcripts"
            tr.mkdir()
            old = tr / "ancien.jsonl"
            old.write_text("\n".join(json.dumps({"type": "user", "timestamp": f"2026-12-08T10:{k:02d}:00Z",
                                                 "message": {"role": "user", "content": m}})
                                     for k, m in enumerate(messages)) + "\n", encoding="utf-8")
            (tr / "nouveau.jsonl").write_text("", encoding="utf-8")
            hook.update(session_id="nouveau", transcript_path=str(tr / "nouveau.jsonl"))
        dh = d / "dispatch-home"
        dh.mkdir()
        (dh / "config.json").write_text(json.dumps(CFG), encoding="utf-8")
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(d), "HOME": str(d), "DISPATCH_HOME": str(dh),
               "MAESTRO_DISPATCH_DIR": str(ROOT / "dispatch")}
        r = subprocess.run(["sh", str(HOOK)], input=json.dumps(hook), capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        return r.stdout, d

    def test_promises_without_trigger(self):
        """One bounded line, before the other items, even with a big registry; the whole list in session-context.md."""
        old = [item(f"forgotten-promise-{k:03d}", status="todo", asked_at="2026-01-05", question="x") for k in range(150)]
        for source in ("startup", "clear"):
            out, d = self.run_hook(self.big_registry() + old, source=source)
            self.assertLessEqual(len(out.encode()), 7700)
            line = next(x for x in out.splitlines() if x.startswith("Promises without a trigger: "))
            self.assertLessEqual(len(line.encode()), 600)
            self.assertRegex(line, r"forgotten-promise-000 \(\d+ d\).* … \+ \d+ more$")
            self.assertLess(out.index("ACTIVE CONSTRAINTS"), out.index(line))
            self.assertLess(out.index(line), out.index("## Other registry items"))
            self.assertIn("forgotten-promise-149", (d / "session-context.md").read_text(encoding="utf-8"))
        out, _ = self.run_hook([item("armed", status="todo", asked_at="2026-01-05", when="all idle")])
        self.assertNotIn("Promises without a trigger", out)

    def big_registry(self):
        now = time.time()
        items = [item("gel", freeze={"account": "perso", "until": "reset 5h", "since": hm(now - 600)}, question=LONG),
                 item("interdit", status="open", constraint=True, question=LONG)]
        for k in range(200):
            kw = {"question": f"élément {k} : {LONG}", "recommendation": LONG, "note": LONG}
            if k % 3 == 0:
                kw["when"] = {"all": [f"task 1208-0000{k}-abcd ended", "quota 'Personal' 5h < 80%"], "for": "5m"}
            if k % 17 == 0:
                kw["when"] = "session start"
            items.append(item(f"e{k:03d}", status="open" if k % 2 else "todo", **kw))
        items.append(item("fini", status="done", question=LONG))
        return items

    def check_size(self, out):
        self.assertLess(len(out.encode()), LIMIT_BYTES, f"sortie du hook trop longue : {len(out.encode())} octets")
        self.assertLess(len(out), CLAUDE_LIMIT_CHARS)

    def test_sous_la_limite_toutes_sources(self):
        """Fails if the output exceeds the limit (huge registry, long note and messages)."""
        items = self.big_registry()
        handoff = "# Passation\n\n## Contraintes actives\n- Gel perso.\n- " + LONG + "\n\n## Sujet\n" + LONG * 4 + \
            "\n\n## Ensuite\n1. " + LONG
        for source in ("startup", "resume", "compact", "clear"):
            with self.subTest(source=source):
                out, d = self.run_hook(items, source, handoff=handoff, messages=[f"message {k} {LONG}" for k in range(14)])
                self.check_size(out)
                full = (d / "session-context.md").read_text(encoding="utf-8")
                for i in items:
                    if i["status"] != "done":
                        self.assertIn(f"[{i['id']}]", full)  # rien de perdu
                self.assertNotIn("[fini]", full)
                self.assertIn(str(d / "session-context.md"), out)
                if source == "clear":
                    self.assertIn("message 13", out)  # the most recent is there
                    self.assertIn(LONG, full)

    def test_contraintes_en_tete(self):
        now = time.time()
        out, _ = self.run_hook([item("autre", status="open", question=LONG),
                                item("gel", freeze={"account": "perso", "until": "reset 5h", "since": hm(now - 600)}),
                                item("regle", status="open", constraint=True, question="Pas de checkin sans accord"),
                                item("s1", when="session start"), item("arme", when="at 2099-01-01")])
        lines = out.splitlines()
        head = "\n".join(lines[:6])
        self.assertIn("## ACTIVE CONSTRAINTS", head)
        self.assertIn('FREEZE [gel] account "perso" (homelab, maison), ends', out)  # homelab: Maestro's default account
        self.assertIn("FORBIDDEN [regle] Pas de checkin sans accord", out)
        order = [out.index(s) for s in ("FREEZE [gel]", "FORBIDDEN [regle]", "TO DO NOW", "[s1]",
                                        "Armed promises", "[arme] at 2099-01-01", "Other registry items", "[autre] open")]
        self.assertEqual(order, sorted(order), out)

    def test_gel_leve_signale(self):
        out, _ = self.run_hook([item("gel", freeze={"account": "perso", "until": "2020-01-01 10:00"})])
        self.assertIn('Freeze [gel] "perso" levé', out)
        self.assertNotIn("FREEZE [gel]", out)

    def test_gel_mal_declare(self):
        out, _ = self.run_hook([item("gel", freeze={"account": "perso", "until": "reset 5h"})])
        self.assertIn("FREEZE [gel]", out)  # active anyway (prudence)
        self.assertIn("freeze.since manquant", out)

    def test_sans_contrainte(self):
        out, _ = self.run_hook([item("autre", status="open")])
        self.assertIn("## Active constraints: none", out)
        self.assertIn("[autre] open", out)

    def test_registre_illisible(self):
        out, _ = self.run_hook([], raw="{pas du json")
        self.assertIn("UNREADABLE", out)
        self.check_size(out)

    def test_note_passation_en_tete(self):
        handoff = "# Passation\n\n## Aquarium\nétape 5\n\n## Contraintes actives\n- Gel quota perso jusqu'à 17:18\n\n## Ensuite\n1. lancer X"
        out, _ = self.run_hook([item("autre", status="open")], "clear", handoff=handoff, messages=["bonjour"])
        self.assertLess(out.index("Gel quota perso jusqu'à 17:18"), out.index("Other registry items"))
        self.assertLess(out.index("1. lancer X"), out.index("Other registry items"))
        self.assertEqual(out.count("Gel quota perso jusqu'à 17:18"), 1)  # not repeated in the note
        self.assertIn("étape 5", out)
        self.assertIn("bonjour", out)

    def test_ancien_fichier_retire(self):
        d = Path(tempfile.mkdtemp(dir=TMP.name))
        (d / "handoff-context.md").write_text("vieux")
        (d / "open-loops.json").write_text(json.dumps({"items": []}))
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(d), "HOME": str(d), "MAESTRO_DISPATCH_DIR": str(ROOT / "dispatch")}
        subprocess.run(["sh", str(HOOK)], input="{}", capture_output=True, text=True, env=env, timeout=60, check=True)
        self.assertFalse((d / "handoff-context.md").exists())
        self.assertTrue((d / "session-context.md").exists())


class FreezeOf(unittest.TestCase):
    """Evaluation of a freeze: lifted at the reset, at the time, by hand."""

    def fz(self, freeze, quota=None, now=None, status="todo"):
        return open_loops.freeze_of({"id": "g", "status": status, "freeze": freeze}, quota or {}, now)

    def test_reset(self):
        now = time.time()
        since = hm(now - 3600)
        spec = {"account": "perso", "until": "reset 5h", "since": since}
        q = lambda r: {"Personal": {"five_hour": {"resets": r}}, "Work": {"five_hour": {"resets": now - 10}}}
        self.assertTrue(self.fz(spec, q(now + 1800), now)["active"])                 # freeze window in progress
        self.assertFalse(self.fz(spec, q(now - 60), now)["active"])                  # reset passed (old reading)
        self.assertFalse(self.fz(spec, q(now + 5 * 3600 - 120), now)["active"])      # new window started
        self.assertTrue(self.fz(spec, q(now + 5 * 3600 - 3600 + 300), now)["active"])  # start ~ since: API rounding
        self.assertTrue(self.fz(spec, {}, now)["active"])                             # no reading
        self.assertFalse(self.fz(spec, {}, now + 5 * 3600)["active"])                 # 5 h elapsed since the freeze
        self.assertIn("prévu", self.fz(spec, q(now + 1800), now)["until"])

    def test_heure_et_main(self):
        now = time.time()
        self.assertTrue(self.fz({"account": "perso", "until": hm(now + 600)}, now=now)["active"])
        self.assertFalse(self.fz({"account": "perso", "until": hm(now - 60)}, now=now)["active"])
        self.assertTrue(self.fz("perso", now=now)["active"])                          # without until: by hand
        self.assertIsNone(self.fz("perso", status="done"))                             # lifted by hand
        self.assertIsNone(self.fz("perso", status="dropped"))
        self.assertIsNone(open_loops.freeze_of({"id": "x", "status": "todo"}))
        bad = self.fz({"account": "perso", "until": "demain"}, now=now)
        self.assertTrue(bad["active"] and bad["problem"])
        self.assertFalse(self.fz({"until": "reset 5h"}, now=now)["active"])           # without account: no effect

    def test_compte(self):
        self.assertTrue(open_loops.account_matches("perso", "Personal"))
        self.assertTrue(open_loops.account_matches("PERSONAL", "Personal"))
        self.assertFalse(open_loops.account_matches("perso", "Work"))
        self.assertFalse(open_loops.account_matches("perso", None))
        self.assertFalse(open_loops.account_matches("", "Work"))


class Dispatch(unittest.TestCase):
    """run_task / follow_up refused on a frozen account, before any effect."""

    def setUp(self):
        # open_loops is reread at each call (core._open_loops): paths read from the environment at that moment,
        # which another test module loaded in the same process may have changed
        os.environ.update(MAESTRO_OPEN_LOOPS=str(LOOPS), DISPATCH_HOME=str(core.HOME))
        core.save_config(json.loads(json.dumps(CFG)))
        self.launched = []
        self.orig = core.launch
        core.launch = lambda project, prompt, **kw: self.launched.append(project) or {
            "task_id": "0000-000000-test", "machine": CFG["projects"][project]["machine"]}

    def tearDown(self):
        core.launch = self.orig
        LOOPS.unlink(missing_ok=True)

    def registry(self, *items):
        LOOPS.write_text(json.dumps({"items": list(items)}), encoding="utf-8")

    def task(self, project):
        d = core.TASKS / f"1208-000000-{project[:4]}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "meta.json").write_text(json.dumps({"task_id": d.name, "project": project, "session_id": "s"}))
        return d.name

    def test_run_task_refuse(self):
        self.registry(item("gel-quota-perso", freeze={"account": "perso"}, question="Gel demandé par le Director"))
        for project in ("maestro-homelab", "beta"):  # homelab: Maestro's default account
            with self.assertRaises(ValueError) as e:
                core.run_task(project, "x")
            msg = str(e.exception)
            self.assertIn("REFUSÉ", msg)
            self.assertIn("[gel-quota-perso]", msg)
            self.assertIn("Gel demandé par le Director", msg)
            self.assertIn("rien n'a été lancé", msg)
        self.assertIn("beta-studio (compte Work)", msg)  # same repository on a free account
        self.assertEqual(self.launched, [])
        self.assertIn("lancée", core.run_task("beta-studio", "x"))
        self.assertEqual(self.launched, ["beta-studio"])

    def test_follow_up_refuse(self):
        self.registry(item("g", freeze={"account": "Personal", "until": "reset 5h", "since": hm(time.time() - 60)}))
        with self.assertRaises(ValueError) as e:
            core.follow_up(self.task("beta"), "suite")
        self.assertIn("when\": \"reset 'Personal' 5h\"", str(e.exception))
        self.assertEqual(self.launched, [])

    def test_extra_refuse(self):
        self.registry(item("g", freeze="perso"))
        with self.assertRaises(ValueError):
            core.TOOLS["run_task"](project="beta", prompt="x")

    def test_gel_leve(self):
        self.registry(item("g", status="done", freeze="perso"), item("h", freeze={"account": "perso", "until": "2020-01-01"}))
        self.assertIn("lancée", core.run_task("beta", "x"))

    def test_registre_illisible_avertit(self):
        LOOPS.write_text("{", encoding="utf-8")
        res = core.run_task("beta", "x")
        self.assertIn("illisible", res)
        self.assertIn("lancée", res)

    def test_registre_absent(self):
        self.assertEqual(core.run_task("beta", "x").splitlines()[0][:5], "Tâche")


if __name__ == "__main__":
    unittest.main()
