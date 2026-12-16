"""Obsolete projects and the project note (docs/tasks.md#obsolete-projects): a project marked obsolete (field
`obsolete`, or notes starting with OBSOLÈTE / OBSOLETE) gets no task, follow-up, queued start, reroute nor meeting;
the note goes into the preamble of a new session; `repo` adds the push-target check.
Fake data (temporary DISPATCH_HOME), simulated ssh, generic names."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="obsolete-test-")
os.environ["DISPATCH_HOME"] = TMP.name
spec = importlib.util.spec_from_file_location("core_obsolete", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)


class FakePopen:
    def __init__(self, cmd, **kw):
        self.pid = 999999


def project(path, notes="", **kw):
    return {"machine": "pc", "path": path, "notes": notes, "permission_mode": "auto", "allowed_tools": [],
            "model": None, **kw}


class Obsolete(unittest.TestCase):
    def setUp(self):
        core.save_config({
            "machines": {"pc": {"host": "pc", "shell": "cmd", "claude": "claude"}},
            "projects": {"alpha": project(r"C:\alpha", notes="Dépôt owner/alpha ; tests : {x} et {{y}}",
                                          repo="owner/alpha"),
                         "old-alpha": project(r"C:\old", obsolete="remplacé par alpha"),
                         "old-beta": project(r"C:\oldb", notes="Obsolète : ancien dépôt, utiliser alpha"),
                         "beta": project(r"C:\beta", notes="OBSOLETE projects are listed elsewhere")}})
        self._orig = core.check_dir, core.subprocess.Popen, core.reach_check
        core.check_dir = lambda *a, **kw: ("ok", "")
        core.reach_check = lambda *a, **kw: None
        core.subprocess.Popen = FakePopen
        self.calls = []

    def tearDown(self):
        core.check_dir, core.subprocess.Popen, core.reach_check = self._orig

    def tasks_count(self):
        return len(list(core.TASKS.iterdir())) if core.TASKS.exists() else 0

    def test_marque(self):
        cfg = core.load_config()["projects"]
        self.assertEqual(core.obsolete_of(cfg["old-alpha"]), "remplacé par alpha")
        self.assertEqual(core.obsolete_of(cfg["old-beta"]), "Obsolète : ancien dépôt, utiliser alpha")
        self.assertIsNone(core.obsolete_of(cfg["alpha"]))
        self.assertEqual(core.obsolete_of({"obsolete": True}), "")
        self.assertIsNotNone(core.obsolete_of(cfg["beta"]))  # notes starting with the word: obsolete
        self.assertIsNone(core.obsolete_of({"notes": "remplace l'ancien projet obsolète"}))

    def test_refus_partout(self):
        before = self.tasks_count()
        for name in ("old-alpha", "old-beta"):
            with self.assertRaises(ValueError) as e:
                core.run_task(name, "travail")
            self.assertIn(f"REFUSÉ — le projet {name} est marqué obsolète", str(e.exception))
            with self.assertRaises(ValueError):
                core.launch(name, "travail")
            with self.assertRaises(ValueError):  # follow-up of an older session: resume goes through launch
                core.launch(name, "suite", resume_session="0000-session")
            with self.assertRaises(ValueError):
                core.meeting_open(name, "sujet")
        self.assertIn("(remplacé par alpha)", self._msg(lambda: core.run_task("old-alpha", "x")))
        with self.assertRaises(ValueError):  # associated project of a meeting
            core.check_extra(core.load_config(), "alpha", ["old-alpha"])
        self.assertEqual(self.tasks_count(), before)  # nothing created
        self.assertFalse(list(core.MEETINGS.iterdir()) if core.MEETINGS.exists() else [])

    def test_suite_refusee(self):
        """follow_up of a finished task whose project became obsolete: refused before the quota queue."""
        tid = core.launch("alpha", "travail")["task_id"]
        (core.task_dir(tid) / "exit").write_text("0")
        cfg = core.load_config()
        cfg["projects"]["alpha"]["obsolete"] = "remplacé par alpha2"
        core.save_config(cfg)
        before = self.tasks_count()
        self.assertIn("(remplacé par alpha2)", self._msg(lambda: core.follow_up(tid, "suite")))
        self.assertEqual(self.tasks_count(), before)

    def _msg(self, fn):
        try:
            fn()
        except ValueError as e:
            return str(e)
        self.fail("not refused")

    def test_jumeau_obsolete_jamais_choisi(self):
        cfg = core.load_config()
        cfg["twins"] = [["alpha", "old-alpha", "beta-live"]]
        cfg["projects"]["beta-live"] = project(r"C:\bl")
        self.assertEqual(core.twins_of(cfg, "alpha"), ["beta-live"])

    def test_note_dans_le_preambule(self):
        tid = core.launch("alpha", "fais la tâche")["task_id"]
        text = (core.task_dir(tid) / "prompt.txt").read_text(encoding="utf-8")
        head, _, task = text.rpartition("\n\nTâche :\n")
        self.assertEqual(task, "fais la tâche")
        self.assertIn("Note du projet alpha (registre de dispatch) : Dépôt owner/alpha ; tests : {x} et {{y}}", head)
        self.assertIn("`git remote get-url --push <remote>` désigne bien owner/alpha", head)
        self.assertIn("arrête-toi sur une 'QUESTION:'", head)
        self.assertLess(head.index("Note du projet"), head.index("Hygiène des fichiers"))
        # follow-up: already in the session, not repeated
        tid = core.launch("alpha", "suite", resume_session="0000-session")["task_id"]
        text = (core.task_dir(tid) / "prompt.txt").read_text(encoding="utf-8")
        self.assertNotIn("Note du projet", text)

    def test_sans_note_ni_depot(self):
        cfg = core.load_config()
        cfg["projects"]["gamma"] = project(r"C:\gamma")
        core.save_config(cfg)
        tid = core.launch("gamma", "x")["task_id"]
        text = (core.task_dir(tid) / "prompt.txt").read_text(encoding="utf-8")
        self.assertNotIn("Note du projet", text)
        self.assertNotIn("Dépôt cible", text)

    def test_register_et_liste(self):
        core.register_project("old-alpha", "pc", r"C:\old", notes="n")  # obsolete=None: mark kept
        p = core.load_config()["projects"]["old-alpha"]
        self.assertEqual(p["obsolete"], "remplacé par alpha")
        core.register_project("alpha", "pc", r"C:\alpha", notes="n2")  # repo=None: kept
        self.assertEqual(core.load_config()["projects"]["alpha"]["repo"], "owner/alpha")
        out = core.list_projects()
        self.assertIn("old-alpha → pc : C:\\old · OBSOLÈTE — n (remplacé par alpha)", out)
        self.assertIn("alpha → pc : C:\\alpha · dépôt owner/alpha — n2", out)
        core.register_project("old-alpha", "pc", r"C:\old", obsolete="")  # active again
        self.assertNotIn("obsolete", core.load_config()["projects"]["old-alpha"])
        core.run_task("old-alpha", "travail")  # no refusal any more
        core.register_project("alpha", "pc", r"C:\alpha", repo=" ")
        self.assertNotIn("repo", core.load_config()["projects"]["alpha"])
        core.register_project("delta", "pc", r"C:\delta", obsolete="fusionné dans alpha")
        with self.assertRaises(ValueError):
            core.run_task("delta", "x")


if __name__ == "__main__":
    unittest.main()
