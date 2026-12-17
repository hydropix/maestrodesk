"""Backfill of the dictation corrections from the Producer's sessions (voice/backfill.py).
Fake Claude Code transcripts in a temporary folder: dictated messages, replies of the Producer, tool lines,
a resumed session that repeats its history. Never the real ~/.dispatch nor real sessions.
Run: python3 -m unittest tests.test_dictee_rattrapage
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "voice"))
import backfill  # noqa: E402
import corrections  # noqa: E402

LIST = {"version": 1, "corrections": [{"de": ["Cloud Code"], "vers": "Claude Code", "ajoute": "2026-12-06"}]}


def user(text):
    return {"type": "user", "message": {"role": "user", "content": text}}


def assistant(text):
    return {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "thinking", "thinking": "Maïstro Maïstro"}, {"type": "text", "text": text}]}}


def tool():
    return [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "x", "name": "Bash", "input": {}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "x", "content": "ok"}]}}]


SESSION_A = [
    user("[voice] relance Maïstro sur le homelab\n\n[corrections : « home lab » → « homelab »]\n\n(depuis : PC bureau)"),
    *tool(),
    assistant("Je relance Maestro sur le homelab."),
    user("[voice] le ticket Kalvor est dans data hub"),
    assistant("Le ticket Kalvort est dans DataHub, je le lis."),
    user("[voice] les tâche du jour"),
    assistant("Voici les tâches du jour."),
    user("[voice] regarde open-loops et Kalvor demain"),
    assistant("Je regarde open loops, et Kalvort demain."),
    user("message tapé : Maïstro"),               # not dictated
    assistant("Maestro, oui."),
    {"type": "user", "isSidechain": True, "message": {"content": "[voice] Maïstro sidechain"}},
]
SESSION_B = [
    user("[dictée] est-ce que Maïstro a fini ?"),
    assistant("Oui, Maestro a fini. La tâche DataHub aussi."),
    user("[voice] et pour data hub, le son ?"),
    assistant("Pour DataHub, le son est bon."),
    user("[voice] et le Soneto"),           # seen once only: not learnt
    assistant("Et le Sonnet."),
]


class Rattrapage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="dictee-rattrapage-")
        d = Path(self.tmp.name)
        self.sessions = d / "sessions"
        self.sessions.mkdir()
        for name, lines in (("a.jsonl", SESSION_A), ("b.jsonl", SESSION_B),
                            ("a-resumed.jsonl", SESSION_A[:5])):      # a resumed session repeats its history
            (self.sessions / name).write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines)
                                              + "\nnot json\n", encoding="utf-8")
        self.p = d / "files" / "dictee-corrections.json"
        self.p.parent.mkdir()
        self.p.write_text(json.dumps(LIST, ensure_ascii=False), encoding="utf-8")
        self.orig = self.p.read_bytes()
        self.old_dicts = corrections.SYSTEM_DICTS
        corrections.SYSTEM_DICTS = ()
        self.env = dict(os.environ, MAESTRO_DICTEE_CORRECTIONS=str(self.p))
        for k in ("MAESTRO_DICTEE_REFUS", "MAESTRO_DICTEE_CANDIDATS", "MAESTRO_DICTEE_COMMUNS"):
            self.env.pop(k, None)
            os.environ.pop(k, None)

    def tearDown(self):
        corrections.SYSTEM_DICTS = self.old_dicts
        self.tmp.cleanup()

    def test_lecture_des_sessions(self):
        got = backfill.dictations(self.sessions)
        texts = [d for d, _ in got]
        self.assertEqual(len(texts), 7)  # duplicates of the resumed session counted once, sidechain and typed skipped
        self.assertIn("relance Maïstro sur le homelab", texts)  # note and place removed
        self.assertEqual(dict(got)["relance Maïstro sur le homelab"], "Je relance Maestro sur le homelab.")

    def test_paires(self):
        common = corrections.common_words(self.p)
        self.assertEqual(backfill.pairs("le ticket Kalvor est dans data hub",
                                        "Le ticket Kalvort est dans DataHub.", common),
                         {("Kalvor", "Kalvort"), ("data hub", "DataHub")})
        self.assertEqual(backfill.pairs("les tâche du jour", "Voici les tâches du jour.", common), set())
        self.assertEqual(backfill.pairs("regarde open-loops", "Je regarde open loops.", common), set())
        self.assertEqual(backfill.pairs("Maestro tourne", "MaestroDesk tourne.", common), set())
        common = common | {"maestro"}   # in some host dictionaries: a capitalised target still counts
        self.assertEqual(backfill.pairs("relance Maïstro", "Je relance Maestro.", common), {("Maïstro", "Maestro")})

    def test_candidats(self):
        got = {(c["de"], c["vers"]): (c["n"], c["why"]) for c in backfill.candidates(self.sessions, self.p)}
        self.assertEqual(got, {("Maïstro", "Maestro"): (2, None), ("Kalvor", "Kalvort"): (2, None),
                               ("data hub", "DataHub"): (2, None)})

    def test_refus_et_mots_courants(self):
        corrections.add_refus([("Kalvor", "Kalvort")], "suppression", self.p)
        (self.p.parent / "dictee-mots-courants.txt").write_text("maïstro\n", encoding="utf-8")
        got = {c["de"]: c["why"] for c in backfill.candidates(self.sessions, self.p)}
        self.assertIn("refus", got["Kalvor"])
        self.assertIn("common word", got["Maïstro"])
        self.assertIsNone(got["data hub"])

    def test_deja_dans_la_liste(self):
        """Lot 0 on the host: the backfill proposed variants the list already had."""
        data = json.loads(self.p.read_text(encoding="utf-8"))
        data["corrections"].append({"de": ["Kalvor"], "vers": "Kalvort"})
        data["corrections"].append({"de": ["data hub"], "vers": "Data Hub Inc"})
        self.p.write_text(json.dumps(data), encoding="utf-8")
        got = {c["de"]: c["why"] for c in backfill.candidates(self.sessions, self.p)}
        self.assertEqual(got["Kalvor"], "already in the list")
        self.assertIn("the list corrects it", got["data hub"])
        self.assertIsNone(got["Maïstro"])

    def test_noms_a_point_et_termes(self):
        common = corrections.common_words(self.p)
        self.assertEqual(backfill.pairs("relance le cloud MD", "Je relance le CLAUDE.md.", common),
                         {("cloud MD", "CLAUDE.md")})
        self.assertEqual(backfill.pairs("le coûts a pi monte", "Le coût API monte.", common),
                         {("coûts a pi", "coût API")})   # a term with one capitalised word is a target

    def test_nuit(self):
        out = self.run_cli("--new")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("added: 3", out.stdout)
        state = json.loads((self.p.parent / "dictee-backfill.json").read_text(encoding="utf-8"))
        self.assertEqual(len(state["files"]), len(list(self.sessions.rglob("*.jsonl"))))
        out = self.run_cli("--new")   # nothing changed since
        self.assertIn("0 session file(s) changed", out.stdout)
        sub = self.sessions / "autre-projet"
        sub.mkdir()
        lines = [user("[voice] le Zorbak est prêt"), assistant("Le Zorbac est prêt."),
                 user("[voice] relance Maïstro"), assistant("Je relance Maestro.")]
        (sub / "s.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
        out = self.run_cli("--new")   # one new file, in a sub-folder: read; its pair counted once
        self.assertIn("1 session file(s) changed, 2 dictation(s) read", out.stdout)
        self.assertIn("counted: 1", out.stdout)
        self.assertIn("skipped: 1", out.stdout)   # Maïstro: already in the list
        cands = json.loads((self.p.parent / "dictee-candidats.json").read_text(encoding="utf-8"))["candidats"]
        self.assertEqual([(c["de"], c["n"]) for c in cands], [("Soneto", 1), ("Zorbak", 1)])   # seen once: pending

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "voice" / "backfill.py"), "--sessions", str(self.sessions), *args],
                              capture_output=True, text=True, timeout=60, env=self.env)

    def test_dry_run_puis_reel(self):
        out = self.run_cli("--dry-run")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("7 dictations read", out.stdout)
        self.assertIn('"Maïstro" → "Maestro": would be added', out.stdout)
        self.assertIn("would add: 3", out.stdout)
        self.assertEqual(self.p.read_bytes(), self.orig)
        self.assertFalse((self.p.parent / "dictee-candidats.json").exists())
        out = self.run_cli()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("added: 3", out.stdout)
        data = json.loads(self.p.read_text(encoding="utf-8"))["corrections"]
        self.assertEqual({e["vers"]: e["de"] for e in data},
                         {"Claude Code": ["Cloud Code"], "Maestro": ["Maïstro"], "Kalvort": ["Kalvor"],
                          "DataHub": ["data hub"]})
        self.assertTrue(all(e.get("auto") for e in data[1:]))
        bak = json.loads(self.p.with_name(self.p.name + ".bak").read_text(encoding="utf-8"))
        self.assertEqual(len(bak["corrections"]), 3)  # state before the last addition (one .bak per write)
        out = self.run_cli()   # run again: nothing new
        self.assertIn("added: 0", out.stdout)
        self.assertIn("skipped (already in the list)", out.stdout)
        self.assertEqual(self.run_cli("--sessions", "/nonexistent").returncode, 1)


if __name__ == "__main__":
    unittest.main()
