"""Producer safeguards (audit of 2026-12-08): registry check after each change (PostToolUse hook check-loops.sh),
wait-any wake-up relaunched after a restart (SessionStart hook), permissions aligned with the dispatch tools,
prefixes emitted by the code and cited in the prompt (maestro/CLAUDE.md). Temporary folders only.
Run: python3 -m unittest tests.test_garde_fous"""
import ast
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
from tests.producer_prompt import HAS_INSTANCE, SKIP_REASON, producer_text  # noqa: E402
HOOKS = ROOT / "maestro" / ".claude" / "hooks"


class CheckLoops(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="garde-fous-")
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_hook(self, name, content):
        f = self.d / name
        f.write_text(content if isinstance(content, str) else json.dumps(content))
        r = subprocess.run(["sh", str(HOOKS / "check-loops.sh")], capture_output=True, text=True, timeout=30,
                           input=json.dumps({"tool_name": "Edit", "tool_input": {"file_path": str(f)}}))
        return r.returncode, r.stderr

    def test_registre_valide(self):
        self.assertEqual(self.run_hook("open-loops.json", {"items": [{"id": "a", "status": "open"},
                                                                     {"id": "b", "status": "done"}]})[0], 0)

    def test_registre_invalide(self):
        for content, why in ((' {"items": [ {"id": "a", "status": "open"}, ] }', "invalid JSON"),
                             ({"items": [{"id": "a", "status": "open"}, {"id": "a", "status": "todo"}]}, "duplicated"),
                             ({"items": [{"id": "a", "status": "ouvert"}]}, "status"),
                             ({"items": [{"status": "open"}]}, "id"),
                             ([], '"items" list')):
            code, err = self.run_hook("open-loops.json", content)
            self.assertEqual(code, 2, content)
            self.assertIn(why, err)
            self.assertIn("Fix it immediately", err)

    def test_corrections_de_dictee(self):
        self.assertEqual(self.run_hook("dictee-corrections.json", {"version": 1, "corrections": []})[0], 0)
        self.assertEqual(self.run_hook("dictee-corrections.json", "{")[0], 2)

    def test_autre_fichier_ignore(self):
        self.assertEqual(self.run_hook("handoff.md", "{ pas du JSON")[0], 0)
        r = subprocess.run(["sh", str(HOOKS / "check-loops.sh")], input="pas du json", capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0)


class Reveil(unittest.TestCase):
    """After a restart (startup / resume), the hook lists running or unread tasks and asks for a wait-any."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="garde-fous-hook-")
        self.d = Path(self.tmp.name)
        (self.d / "open-loops.json").write_text(json.dumps({"items": []}))
        tasks = self.d / ".dispatch" / "tasks"
        for tid, files in (("1208-100000-aaaa", {}), ("1208-100001-bbbb", {"exit": "0"}),
                           ("1208-100002-cccc", {"exit": "0", "notified": ""}), ("1208-100003-dddd", {"exit": "0"})):
            (tasks / tid).mkdir(parents=True)
            meta = {"task_id": tid, "project": "proj", "seen": tid.endswith("dddd")}
            (tasks / tid / "meta.json").write_text(json.dumps(meta))
            for k, v in files.items():
                (tasks / tid / k).write_text(v)

    def tearDown(self):
        self.tmp.cleanup()

    def hook(self, source):
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(self.d), "HOME": str(self.d),
               "DISPATCH_HOME": str(self.d / ".dispatch"), "MAESTRO_DISPATCH_DIR": str(ROOT / "dispatch")}
        r = subprocess.run(["sh", str(HOOKS / "open-loops.sh")], input=json.dumps({"source": source}),
                           capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_redemarrage(self):
        for source in ("startup", "resume"):
            out = self.hook(source)
            self.assertIn("## DISPATCH TASKS: 1 running, 1 finished unread", out)
            self.assertIn("wait-any.sh", out)
            self.assertIn("running: 1208-100000-aaaa (proj)", out)
            self.assertIn("unread: 1208-100001-bbbb (proj)", out)
            self.assertNotIn("cccc", out)  # already notified
            self.assertNotIn("dddd", out)  # already read (task_result)
            self.assertIn("DISPATCH TASKS", (self.d / "session-context.md").read_text())

    def test_meme_processus(self):
        for source in ("compact", "clear"):  # the old wait-any is still alive: do not ask for a second one
            self.assertNotIn("DISPATCH TASKS", self.hook(source))

    def test_avis_de_reunion_pas_du_director(self):
        self.assertIn('"[réunion conclue]"', (HOOKS / "open-loops.sh").read_text())


class Alignement(unittest.TestCase):
    def test_permissions_de_tous_les_outils(self):
        tree = ast.parse((ROOT / "dispatch" / "server.py").read_text())
        tools = [f.name for f in tree.body if isinstance(f, ast.FunctionDef)
                 and any("tool" in ast.unparse(dec) for dec in f.decorator_list)]
        self.assertIn("dismiss_question", tools)
        allow = json.loads((ROOT / "maestro" / ".claude" / "settings.json").read_text())["permissions"]["allow"]
        self.assertEqual([t for t in tools if f"mcp__dispatch__{t}" not in allow], [])

    def test_hooks_declares_existent(self):
        settings = json.loads((ROOT / "maestro" / ".claude" / "settings.json").read_text())
        for ev, groups in settings["hooks"].items():
            for g in groups:
                for h in g["hooks"]:
                    f = ROOT / "maestro" / h["command"].replace("$HOME/maestro/", "")
                    self.assertTrue(f.is_file() and os.access(f, os.X_OK), (ev, f))

    @unittest.skipUnless(HAS_INSTANCE, SKIP_REASON)
    def test_prefixes_cites_dans_le_prompt(self):
        """Every message the code sends to the Producer must be explained in its prompt."""
        prompt = producer_text()
        for p in ("[ticket <ref>]", "[ticket <ref> · analyse]", "[ticket <ref> · correctif]", "[réunion conclue]",
                  "[événement]", "[nettoyage de session]", "Décision en attente", "Réponse à la question de la tâche",
                  "QUESTION:", "FICHIER:"):
            self.assertIn(p, prompt)


if __name__ == "__main__":
    unittest.main()
