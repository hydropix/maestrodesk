"""Permission refusals of a worker (mode `auto` classifier, `dontAsk`, `deny` rules) shown to the Producer:
`permission_denials` of the `result` events + first sentence of the refused tool_result, in task_result and in
the `tasks` row (frictions 2026-12-19, lot D: refused slipped instructions on a project, cause unseen).
Event shapes copied from a real `claude -p --output-format stream-json` run (2026-12-20), fake data
(temporary DISPATCH_HOME). Run: python3 -m unittest tests.test_refus_permission"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="refus-permission-test-")
os.environ["DISPATCH_HOME"] = TMP.name
spec = importlib.util.spec_from_file_location("core_refus_permission", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)

REASON = ("Permission to use Bash has been denied because Claude Code is running in don't ask mode. IMPORTANT: "
          "You *may* attempt to accomplish this action using other tools.")


def ev(**kw):
    return json.dumps(kw, ensure_ascii=False, separators=(",", ":")) + "\n"


def tool_use(tid, name, inp):
    return ev(type="assistant", message={"role": "assistant", "content": [
        {"type": "tool_use", "id": tid, "name": name, "input": inp}]})


def refused(tid, text=REASON, as_list=False):
    content = [{"type": "text", "text": text}] if as_list else text
    return ev(type="user", message={"role": "user", "content": [
        {"type": "tool_result", "content": content, "is_error": True, "tool_use_id": tid}]})


def result(text, denials=()):
    return ev(type="result", subtype="success", is_error=False, num_turns=3, duration_ms=60000, result=text,
              session_id="s", permission_denials=list(denials))


def denial(tid, name, inp):
    return {"tool_name": name, "tool_use_id": tid, "tool_input": inp}


class Refus(unittest.TestCase):
    n = 0

    def task(self, stream, seen=False):
        Refus.n += 1
        tid = f"1220-1000{Refus.n:02d}-abcd"
        d = core.TASKS / tid
        d.mkdir(parents=True)
        core.write_meta(d, {"task_id": tid, "project": "proj", "machine": "pc", "session_id": "s",
                            "started": "x", "prompt_preview": "x", "seen": seen})
        (d / "out.json").write_text(stream, encoding="utf-8")
        (d / "exit").write_text("0")
        return tid, d

    def row(self, tid):
        return next(r for r in core.tasks(only_active=False).splitlines() if tid in r)

    def test_refus_dans_le_rapport_et_la_liste(self):
        cmd = {"command": "echo hello > x.txt", "description": "Write hello"}
        tid, d = self.task(tool_use("t1", "Bash", cmd) + refused("t1") + result("Fait.", [denial("t1", "Bash", cmd)]))
        self.assertEqual(core.permission_denials(d), [{
            "tool": "Bash", "target": "echo hello > x.txt · Write hello",
            "reason": "Permission to use Bash has been denied because Claude Code is running in don't ask mode."}])
        self.assertEqual(core.permission_denials(d)[0]["target"], "echo hello > x.txt · Write hello")  # cached
        self.assertIn("[1 refus de permission : Bash]", self.row(tid))
        out = core.task_result(tid)
        self.assertIn("\n- Bash (echo hello > x.txt · Write hello) — Permission to use "
                      "Bash has been denied because Claude Code is running in don't ask mode.\n", out)
        self.assertRegex(out, r'Refus de permission \(1\) :\n<external-text id="\w+" source="refusals">\n- Bash')
        self.assertNotIn("IMPORTANT", out)
        self.assertRegex(out, r'<external-text id="(\w+)" source="report of task [\w-]+">\nFait\.\n</external-text id="\1">$')

    def test_plusieurs_tours_dedoublonnes(self):
        """A slipped message makes a second turn, so a second `result`: both turns count, once each."""
        a = denial("t1", "WebFetch", {"url": "https://example.org/doc", "prompt": "lire"})
        b = denial("t2", "Agent", {"subagent_type": "execution", "description": "lot 1", "prompt": "…"})
        tid, d = self.task(refused("t1", "Refusé par le classifieur : action non demandée par l'utilisateur.",
                                   as_list=True) + result("Tour 1", [a])
                           + refused("t2") + result("Tour 2", [a, b]))
        dn = core.permission_denials(d)
        self.assertEqual([x["tool"] for x in dn], ["WebFetch", "Agent"])
        self.assertEqual(dn[0]["target"], "https://example.org/doc · lire")
        self.assertEqual(dn[0]["reason"], "Refusé par le classifieur : action non demandée par l'utilisateur.")
        self.assertEqual(dn[1]["target"], "subagent_type=execution · lot 1")
        self.assertIn("[2 refus de permission : WebFetch, Agent]", self.row(tid))

    def test_sans_refus(self):
        tid, d = self.task(refused("t9", "Exit code 1: no such file.") + result("Fait."))
        self.assertEqual(core.permission_denials(d), [])
        self.assertNotIn("refus de permission", self.row(tid))
        self.assertNotIn("Refus de permission", core.task_result(tid))

    def test_tache_lue_pas_relue_dans_la_liste(self):
        """Like the sub-agents flag: a read finished task is not rescanned by `tasks`."""
        tid, _ = self.task(result("Fait.", [denial("t1", "Bash", {"command": "ls"})]), seen=True)
        self.assertNotIn("refus de permission", self.row(tid))
        self.assertIn("Refus de permission (1)", core.task_result(tid))

    def test_au_dela_de_cinq(self):
        dn = [denial(f"t{i}", "Edit", {"file_path": f"/w/f{i}.py"}) for i in range(7)]
        tid, _ = self.task(result("Fait.", dn))
        out = core.task_result(tid)
        self.assertIn("Refus de permission (7) :", out)
        self.assertIn("- Edit (/w/f4.py)\n- … et 2 autre(s)\n", out)
        self.assertNotIn("/w/f5.py", out)

    def test_cache_suit_le_fichier(self):
        tid, d = self.task(result("Tour 1"))
        self.assertEqual(core.permission_denials(d), [])
        with (d / "out.json").open("a", encoding="utf-8") as f:
            f.write(result("Tour 2", [denial("t1", "Write", {"file_path": "/w/a.txt", "content": "x" * 500})]))
        self.assertEqual(core.permission_denials(d), [{"tool": "Write", "target": "/w/a.txt", "reason": ""}])

    def test_motif_long_garde_apres_la_premiere_phrase(self):
        """A classifier refusal may open with a generic sentence: its reason comes after, kept up to 300 chars."""
        text = ("Permission for this action has been denied. Reason: the user did not ask to push to the remote. "
                "IMPORTANT: You *may* attempt to accomplish this action using other tools.")
        tid, d = self.task(refused("t1", text) + result("Fait.", [denial("t1", "Bash", {"command": "git push"})]))
        self.assertEqual(core.permission_denials(d)[0]["reason"], "Permission for this action has been denied. "
                         "Reason: the user did not ask to push to the remote.")
        tid, d = self.task(refused("t2", "x" * 400) + result("Fait.", [denial("t2", "Bash", {"command": "ls"})]))
        self.assertEqual(core.permission_denials(d)[0]["reason"], "x" * 300 + "…")

    def test_commande_recopiee_retiree(self):
        """Claude Code copies the whole command in the refusal: a long one hid the end (friction 2026-12-27)."""
        def one(cmd, tail=" has been denied.", tool="Bash"):
            tid, d = self.task(refused("t1", f"Permission to use {tool} with command {cmd}{tail}")
                               + result("Fait.", [denial("t1", tool, {"command": cmd})]))
            reason = core.permission_denials(d)[0]["reason"]
            self.assertIn(reason, core.task_result(tid))
            return reason
        long = "cat > a.py <<'E'\n" + "print('x has been denied')\n" * 100
        long += "#" * (5000 - len(long))
        self.assertEqual(one(long), "Permission to use Bash has been denied. [commande de 5000 caractères]")
        self.assertEqual(one(long[:-10] + "\nrm -rf b"),
                         "Permission to use Bash has been denied. [commande de 4999 caractères, contient une suppression]")
        self.assertEqual(one("ls", " has been denied by rule X. IMPORTANT: You *may* try."),
                         "Permission to use Bash has been denied by rule X. [commande de 2 caractères]")
        self.assertIn("contient une suppression", one("Remove-Item a.txt", tool="PowerShell"))
        for cmd in ("git status --rm-x", "python alarm.py", "docker run --rm x", "python -c 'del x'"):
            self.assertNotIn("suppression", one(cmd), cmd)

    def test_ligne_finale_incomplete(self):
        """A running task: the last line still being written is read again once complete."""
        line = result("Fait.", [denial("t1", "Bash", {"command": "ls"})])
        tid, d = self.task(line[:40])
        self.assertEqual(core.permission_denials(d), [])
        with (d / "out.json").open("a", encoding="utf-8") as f:
            f.write(line[40:])
        self.assertEqual([x["tool"] for x in core.permission_denials(d)], ["Bash"])

    def test_cible_longue_coupee(self):
        self.assertEqual(len(core._denial_target({"command": "x" * 300})), 101)
        self.assertEqual(core._denial_target(None), "")


if __name__ == "__main__":
    unittest.main()
