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
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
from tests.producer_prompt import needs_instance, producer_text  # noqa: E402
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

    def test_explications_que_le_bureau_ne_montre_pas(self):
        def item(explanations):
            return {"items": [{"id": "a", "status": "open", "explanations": explanations}]}
        with mock.patch.dict(os.environ, {"MAESTRO_DISPATCH_DIR": str(ROOT / "dispatch")}):
            self.assertEqual(self.run_hook("open-loops.json", item([{"question": "Q", "answer": "R", "at": "2026-01-01 10:00"}]))[0], 0)
            for bad, why in (("texte", "must be a list"), ([{"question": "Q"}], "explanation 1 has no `answer`"), ([{"answer": "x" * 4001}], "4001 characters")):
                code, err = self.run_hook("open-loops.json", item(bad))
                self.assertEqual(code, 2)
                self.assertIn(why, err)
                self.assertNotIn("INVALID", err)

    def test_etapes_que_le_bureau_ne_montre_pas(self):
        """Step too long or too many steps in an open thing to do: said at once; the registry itself is valid."""
        def item(steps, **kw):
            return {"items": [{"id": "a", "status": "open", "kind": "action", "steps": steps, **kw}]}
        with mock.patch.dict(os.environ, {"MAESTRO_DISPATCH_DIR": str(ROOT / "dispatch")}):
            code, err = self.run_hook("open-loops.json", item(["ok", "x" * 4001]))
            self.assertEqual(code, 2)
            self.assertIn('item "a": step 2 has 4001 characters (4000 max)', err)
            self.assertNotIn("INVALID", err)
            code, err = self.run_hook("open-loops.json", item(["x"] * 31))
            self.assertEqual(code, 2)
            self.assertIn("31 steps (30 max)", err)
            for fine in (item(["x" * 4000] * 30), item(["x" * 4001], status="done"), item(["x" * 4001], kind=None), item("texte")):
                self.assertEqual(self.run_hook("open-loops.json", fine), (0, ""))
        with mock.patch.dict(os.environ, {"MAESTRO_DISPATCH_DIR": str(self.d / "absent"), "HOME": str(self.d)}):
            self.assertEqual(self.run_hook("open-loops.json", item(["x" * 4001])), (0, ""))  # no dispatch: not blocked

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


class BashGuard(unittest.TestCase):
    """PreToolUse hook bash-guard.sh (frictions 2026-12-08, 2026-12-18): wait-any.sh started with a shell `&` or under
    timeout / nohup / setsid is refused; quoted text (except `-c`) and echo / printf arguments do not count."""
    def run_hook(self, command, raw=None):
        r = subprocess.run(["sh", str(HOOKS / "bash-guard.sh")], capture_output=True, text=True, timeout=30,
                           input=raw if raw is not None else json.dumps(
                               {"tool_name": "Bash", "tool_input": {"command": command, "run_in_background": True}}))
        return r.returncode, r.stderr

    def test_refuse_esperluette(self):
        for cmd in ("~/dispatch/wait-any.sh &", "~/dispatch/wait-any.sh 30 &", "~/dispatch/wait-any.sh&",
                    "nohup ~/dispatch/wait-any.sh > /dev/null 2>&1 &", "(~/dispatch/wait-any.sh &)",
                    "cd ~ && ~/dispatch/wait-any.sh & echo started", "sh ~/dispatch/wait-any.sh 2>&1 &"):
            code, err = self.run_hook(cmd)
            self.assertEqual(code, 2, cmd)
            self.assertIn("REFUSED", err)
            self.assertIn("run_in_background", err)
            # frictions 2026-12-17: the registry update before `&&` was lost without saying so
            self.assertIn("WHOLE command was cancelled", err)
            self.assertIn("nothing in it ran", err)

    def test_refuse_sous_timeout_nohup_setsid(self):
        """Frictions 2026-12-18: `timeout 5 … wait-any` was killed (exit 124) and the wake-up lost; same without `&`."""
        for cmd, word in (("timeout 5 ~/dispatch/wait-any.sh", "timeout"), ("timeout 300 ~/dispatch/wait-any.sh 30", "timeout"),
                          ("cd ~ && timeout -k 1 5 ~/dispatch/wait-any.sh", "timeout"),
                          ("/usr/bin/timeout 5 ~/dispatch/wait-any.sh", "timeout"),
                          ("timeout 5 bash -c '~/dispatch/wait-any.sh'", "timeout"),
                          ("(timeout 5 ~/dispatch/wait-any.sh)", "timeout"),
                          ("nohup ~/dispatch/wait-any.sh", "nohup"), ("setsid ~/dispatch/wait-any.sh", "setsid")):
            code, err = self.run_hook(cmd)
            self.assertEqual(code, 2, cmd)
            self.assertIn(f"under `{word}`", err)
            self.assertIn("WHOLE command was cancelled", err)
            self.assertIn("run_in_background", err)
            self.assertIn("without a time limit", err)

    def test_refuse_dans_sh_c(self):
        """The argument of `-c` is run by the shell: quoted, it still counts."""
        for cmd in ("bash -c '~/dispatch/wait-any.sh &'", 'sh -c "~/dispatch/wait-any.sh 30 &"',
                    "bash -lc '~/dispatch/wait-any.sh & echo ok'"):
            code, err = self.run_hook(cmd)
            self.assertEqual(code, 2, cmd)
            self.assertIn("started with `&`", err)

    def test_citation_et_echo_autorises(self):
        """Frictions 2026-12-18: a mere mention of wait-any in echo or a quoted string was refused."""
        for cmd in ('echo "wait-any.sh &"', "echo wait-any.sh &", "echo 'run wait-any.sh &' && ls",
                    "printf '%s\\n' 'timeout 5 wait-any.sh'", 'git commit -m "guard: refuse wait-any.sh & and timeout"',
                    "ls && echo use timeout 5 wait-any.sh; pwd", "grep -n 'wait-any.sh &' docs/*.md",
                    "timeout 5 ls; ~/dispatch/wait-any.sh", 'echo "unterminated wait-any &',
                    # `&&` / `||` end the command of timeout; `-c` of grep is not a shell's
                    "timeout 5 ls && ~/dispatch/wait-any.sh", "timeout 5 ls || ~/dispatch/wait-any.sh",
                    "grep -c 'wait-any.sh &' log.txt"):
            self.assertEqual(self.run_hook(cmd)[0], 0, cmd)
        # the guard still sees what follows the quoted text
        self.assertEqual(self.run_hook('echo "x"; ~/dispatch/wait-any.sh &')[0], 2)
        self.assertEqual(self.run_hook('git add -A && git commit -m "wip" && ~/dispatch/wait-any.sh &')[0], 2)

    def test_autorise(self):
        for cmd in ("~/dispatch/wait-any.sh", "~/dispatch/wait-any.sh 30", "~/dispatch/wait-any.sh 2>&1",
                    "~/dispatch/wait-any.sh &> /tmp/x", "~/dispatch/wait-any.sh && echo done",
                    "sleep 1 & wait; ls", "cat ~/dispatch/wait-any.sh | head", "grep -n '&' wait-any.sh.bak; ls"):
            self.assertEqual(self.run_hook(cmd)[0], 0, cmd)
        self.assertEqual(self.run_hook("", raw="not json")[0], 0)
        self.assertEqual(self.run_hook("", raw="{}")[0], 0)

    def test_declare_dans_settings(self):
        settings = json.loads((ROOT / "maestro" / ".claude" / "settings.json").read_text())
        pre = settings["hooks"]["PreToolUse"]
        self.assertIn({"type": "command", "command": "$HOME/maestro/.claude/hooks/bash-guard.sh"},
                      [h for g in pre if g["matcher"] == "Bash" for h in g["hooks"]])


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

    @needs_instance
    def test_prefixes_cites_dans_le_prompt(self):
        """Every message the code sends to the Producer must be explained in its prompt."""
        prompt = producer_text()
        for p in ("[ticket <ref>]", "[ticket <ref> · analyse]", "[ticket <ref> · correctif]", "[réunion conclue]",
                  "[événement]", "[nettoyage de session]", "Décision en attente", "Réponse à la question de la tâche",
                  "QUESTION:", "FICHIER:"):
            self.assertIn(p, prompt)


if __name__ == "__main__":
    unittest.main()
