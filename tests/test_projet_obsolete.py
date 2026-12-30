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
from desk_src import desk_js  # noqa: E402
from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="obsolete-test-")
os.environ["DISPATCH_HOME"] = TMP.name
spec = importlib.util.spec_from_file_location("core_obsolete", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
follow_parts(core)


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

    def test_remplacant(self):
        cfg = core.load_config()
        self.assertEqual(core.obsolete_successor(cfg, "old-alpha", "remplacé par alpha"), "alpha")
        self.assertEqual(core.obsolete_successor(cfg, "old-beta", "Obsolète : ancien dépôt, utiliser alpha"), "alpha")
        self.assertIsNone(core.obsolete_successor(cfg, "x", "remplacé par alpha2"))  # not registered
        self.assertIsNone(core.obsolete_successor(cfg, "x", "voir old-alpha"))  # obsolete itself: never proposed
        self.assertIsNone(core.obsolete_successor(cfg, "alpha", "alpha est fini"))  # never itself
        self.assertIsNone(core.obsolete_successor(cfg, "x", ""))
        cfg["projects"]["alpha-two"] = project(r"C:\a2")
        self.assertEqual(core.obsolete_successor(cfg, "x", "remplacé par alpha-two"), "alpha-two")  # longest name

    def test_textes_du_bureau(self):
        """Producer: REFUSÉ text + the replacement; desk (by="bureau"): a text for the Director, same replacement."""
        self.assertTrue(self._msg(lambda: core.run_task("old-alpha", "x")).endswith(" Projet qui le remplace : alpha."))
        self.assertEqual(self._msg(lambda: core.meeting_open("old-alpha", "sujet", by="bureau")),
                         "Le projet old-alpha est marqué obsolète (remplacé par alpha) : rien n'est ouvert. "
                         "Projet qui le remplace : alpha.")
        self.assertIn("REFUSÉ", self._msg(lambda: core.meeting_open("old-alpha", "sujet")))
        cfg = core.load_config()
        self.assertTrue(self._msg(lambda: core.check_extra(cfg, "alpha", ["old-beta"], desk=True))
                        .startswith("Le projet old-beta est marqué obsolète"))
        cfg["projects"]["delta"] = project(r"C:\d", obsolete=True)
        self.assertEqual(self._msg(lambda: core.obsolete_check(cfg, "delta", desk=True)),
                         "Le projet delta est marqué obsolète (—) : rien n'est ouvert.")


class DeskStatic(unittest.TestCase):
    """Desk, without a browser (the browser checks are in tests/test_reunions.py, Navigateur)."""

    def test_toast_hors_de_vp(self):
        """#toast and #cf-exp out of #vp (position:fixed = a stacking context that kept them under the forms' scrim)."""
        import html.parser
        import re

        class P(html.parser.HTMLParser):
            def __init__(self):
                super().__init__()
                self.stack, self.inside = [], {}

            def handle_starttag(self, tag, attrs):
                a = dict(attrs)
                if a.get("id") in ("toast", "cf-exp"):
                    self.inside[a["id"]] = "vp" in self.stack
                if tag not in ("br", "img", "input", "meta", "link", "source", "path", "circle", "rect"):
                    self.stack.append(a.get("id") or tag)

            def handle_endtag(self, tag):
                if self.stack:
                    self.stack.pop()

        p = P()
        p.feed((ROOT / "web" / "static" / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(p.inside, {"toast": False, "cf-exp": False})
        css = (ROOT / "web" / "static" / "app.css").read_text(encoding="utf-8")

        def z(sel):
            return int(re.search(r"(?m)^" + re.escape(sel) + r"\{[^}]*?z-index:(\d+)", css).group(1))
        self.assertGreater(z(".toast"), max(z(".dict-back"), z("#dict-pop"), z(".lb")))
        self.assertIn(".toast{position:fixed;", css)

    def test_choix_sans_projet_obsolete(self):
        js = desk_js()
        self.assertIn("const liveProjects = (m) => (m?.projects || []).filter((p) => !p.obsolete);", js)
        self.assertIn("liveProjects((D?.machines || []).find((x) => x.name === machine))", js)  # machineProjects
        self.assertIn("flatMap((x) => liveProjects(x).map(", js)  # meeting form
        self.assertIn("const others = liveProjects(mach)", js)  # associated projects
        self.assertEqual(js.count("<p class=\"mn-err\" role=\"alert\" hidden></p>"), 2)
        self.assertIn("formErr(form, i18n.t('ui.reunion_non_ouverte_0', err.message))", js)
        self.assertIn("formErr(form, i18n.t('ui.projet_non_ajoute_0', err.message))", js)


if __name__ == "__main__":
    unittest.main()
