"""Unity projects (registry "unity": true): modal-window probe instruction injected by dispatch
(new session, follow-up, never in a meeting nor on the homelab), field kept by register_project, displayed by
list_projects; versioned probe tools/unity-ensure/ without a hard-coded project path, 60 s check.
Fake data (temporary DISPATCH_HOME), simulated ssh. docs/tasks.md."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools" / "unity-ensure"
TMP = tempfile.TemporaryDirectory(prefix="unity-test-")
os.environ["DISPATCH_HOME"] = TMP.name
spec = importlib.util.spec_from_file_location("core_unity", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
follow_parts(core)

PATH_4090 = r"C:\Users\alice\wkspaces\Alpha\Alpha"


class FakePopen:
    def __init__(self, cmd, **kw):
        self.pid = 999999


def project(machine="pc", unity=True, path=PATH_4090):
    p = {"machine": machine, "path": path, "notes": "", "permission_mode": "auto", "allowed_tools": [], "model": None}
    if unity:
        p["unity"] = True
    return p


class Brief(unittest.TestCase):
    def setUp(self):
        core.save_config({
            "machines": {"pc": {"host": "pc", "shell": "cmd", "claude": "claude"},
                         "homelab": {"host": "localhost", "shell": "posix", "transport": "local", "claude": "claude"}},
            "projects": {"alpha": project(), "web": project(unity=False, path=r"C:\web"),
                         "local": project(machine="homelab", path="/tmp")}})
        self._orig = core.check_dir, core.subprocess.Popen, core.reach_check, core.launch_local
        core.check_dir = lambda *a, **kw: ("ok", "")
        core.reach_check = lambda *a, **kw: None
        core.subprocess.Popen = FakePopen
        core.launch_local = lambda *a, **kw: {"pid": 999999}

    def tearDown(self):
        core.check_dir, core.subprocess.Popen, core.reach_check, core.launch_local = self._orig

    def prompt(self, proj, **kw):
        tid = core.launch(proj, "ouvre la scène", **kw)["task_id"]
        return tid, (core.task_dir(tid) / "prompt.txt").read_text(encoding="utf-8")

    def test_nouvelle_session(self):
        tid, text = self.prompt("alpha")
        head, _, task = text.rpartition("\n\nTâche :\n")
        self.assertEqual(task, "ouvre la scène")
        self.assertIn("Projet Unity : l'éditeur", head)
        out = f"%USERPROFILE%\\.dispatch\\outputs\\{tid}"
        self.assertIn(f'unity-ensure.ps1 -Project "{PATH_4090}" -Json -OutDir "{out}"', head)
        self.assertIn(f'unity-dialog.ps1 -Project "{PATH_4090}" -Act neutral -Json -OutDir "{out}"', head)
        for words in ("60 s", "code 8", "continue sans demander", "signale chacune dans le compte rendu", "'FICHIER:' par capture",
                      "code 3", "ne clique rien", "ne réessaie pas", "code 0", "code 6", "7 = refus (mémoire", "`relaunch`", "`dialogsClosed`, à signaler",
                      "jamais avec un bouton qui écrirait des fichiers versionnés", "ne tue jamais Unity"):
            self.assertIn(words, head)
        self.assertNotIn("ne ferme rien", head)  # the worker no longer asks before a blocking window is closed
        self.assertIn(f'plastic-checkin.ps1 -Workspace "{PATH_4090}"', head)  # merge check-in: the script, never --all
        for words in ("jamais `cm checkin --all`", "-DryRun", "-Fingerprint <empreinte rendue>", "Hors fusion, nomme chaque fichier, seulement les tiens",
                      "Code 8 = la liste a changé"):
            self.assertIn(words, head)
        self.assertLess(head.index("Projet Unity"), head.index("Hygiène des fichiers"))

    def test_suite_de_session(self):
        _, text = self.prompt("alpha", resume_session="0000-session")
        head = text.rpartition("\n\nTâche :\n")[0]
        self.assertIn("Projet Unity (rappel)", head)
        self.assertNotIn("Projet Unity : l'éditeur", head)
        self.assertIn(f'unity-dialog.ps1 -Project "{PATH_4090}" -Act neutral', head)
        self.assertIn("continue sans demander", head)

    def test_meme_regle_en_anglais(self):
        text = (ROOT / "prompts" / "worker" / "en.md").read_text(encoding="utf-8")
        for words in ("carry on without asking", "never with a button that would write versioned files", "never kill Unity"):
            self.assertIn(words, text)
        self.assertNotIn("close nothing", text)

    def test_absente_hors_unity(self):
        for proj in ("web", "local"):  # ordinary project; homelab: no Windows probe
            _, text = self.prompt(proj)
            self.assertNotIn("unity-dialog", text)
            self.assertNotIn("Projet Unity", text)

    def test_pas_en_reunion(self):
        self.assertNotIn("unity", core.MEETING_BRIEF.lower())

    def test_longueur(self):
        self.assertLess(len(core.unity_rule(PATH_4090, "1210-000000-abcd", False)), 2850)
        self.assertLess(len(core.unity_rule(PATH_4090, "1210-000000-abcd", True)), 700)


class Registre(unittest.TestCase):
    def setUp(self):
        core.save_config({"machines": {"pc": {"host": "pc", "shell": "cmd", "claude": "claude"}},
                          "projects": {"alpha": project(), "web": project(unity=False, path=r"C:\web")}})
        self._orig = core.check_dir
        core.check_dir = lambda *a, **kw: ("ok", "")

    def tearDown(self):
        core.check_dir = self._orig

    def test_register_garde_unity(self):
        core.register_project("alpha", "pc", PATH_4090, notes="nouvelle note")
        p = core.load_config()["projects"]["alpha"]
        self.assertTrue(p["unity"])
        self.assertEqual(p["notes"], "nouvelle note")
        core.register_project("neuf", "pc", r"C:\neuf")
        self.assertNotIn("unity", core.load_config()["projects"]["neuf"])

    def test_list_projects(self):
        out = core.list_projects()
        self.assertIn(f"alpha → pc : {PATH_4090} · Unity", out)
        self.assertNotIn("web → pc : C:\\web · Unity", out)


class Sonde(unittest.TestCase):
    FILES = ("unity-ensure.ps1", "unity-dialog.ps1", "dialog-probe.ps1", "open-project.ps1", "projects.ps1",
             "eval-close.cs", "eval-clean.cs", "README.md", "projects.example.json", "session-guard.ps1", "dialog-rules.json")

    def read(self, name):
        return (TOOLS / name).read_text(encoding="utf-8")

    def test_fichiers(self):
        for name in self.FILES:
            self.assertTrue((TOOLS / name).is_file(), name)
        self.assertFalse((TOOLS / "projects.json").exists())  # specific to each PC, never versioned

    def test_pas_de_chemin_en_dur(self):
        """Project paths come from projects.json (registry folders), never from the scripts."""
        for name in ("unity-ensure.ps1", "unity-dialog.ps1", "open-project.ps1"):
            text = self.read(name)
            self.assertNotRegex(text, r"(?i)C:\\\\?(Plastic|Users)\\", name)
            self.assertIn("projects.ps1", text, name)
            self.assertIn("Resolve-UnityProject", text, name)
        self.assertIn("Read-UnityProjects", self.read("projects.ps1"))

    def test_controle_a_60_s(self):
        text = self.read("unity-ensure.ps1")
        self.assertIn("[int]$DialogAfterSec = 60", text)
        self.assertIn("[string]$OutDir", text)
        self.assertIn("unity-dialog.ps1", text)
        fn = re.search(r"function Test-DialogBlocked.*?\n}\n", text, re.S).group(0)
        self.assertNotIn("Exit-Ensure", fn)  # output assigned by the caller: an exit there would lose the JSON
        self.assertIn("$ErrorActionPreference = 'Continue'", fn)  # stderr natif sous Stop (PowerShell 5.1)
        self.assertEqual(text.count("Exit-Ensure 3 $script:dialogMessage"), 4)  # wait: editor, silent log, every 60 s; -StatusOnly

    def test_lecture_seule_par_defaut(self):
        """The probe closes a window only with -Act neutral, never kills the editor nor moves mouse or focus."""
        self.assertIn("[ValidateSet('none', 'neutral')][string]$Act = 'none'", self.read("unity-dialog.ps1"))
        probe = self.read("dialog-probe.ps1")
        self.assertIn("if ($act -ne 'neutral') { $act = 'none' }", probe)
        self.assertEqual(probe.count("Invoke-Decision $dialog"), 1)
        guard = probe.index("if ($act -ne 'neutral' -or $decision.action -eq 'ask'")
        self.assertLess(guard, probe.index("Invoke-Decision $dialog"))
        for name in ("dialog-probe.ps1", "unity-dialog.ps1"):
            for api in ("SendInput", "keybd_event", "mouse_event", "SetForegroundWindow", "Stop-Process", "TerminateProcess"):
                self.assertNotIn(api, self.read(name), name)

    def test_controle_de_proprete_en_lecture_seule(self):
        """eval-clean.cs makes the checks of eval-close.cs without quitting."""
        clean, close = self.read("eval-clean.cs"), self.read("eval-close.cs")
        self.assertNotIn("Exit(", clean)
        checks = close[close.index("bool dirtyScene"):close.index("{\n    return")]
        self.assertIn(checks, clean)

    def test_regles(self):
        """Every rule is a cancel-type answer: no button that writes a versioned file is ever clicked."""
        rules = json.loads(self.read("dialog-rules.json"))
        self.assertIn("Dismiss Forever", rules["neverClick"])
        self.assertFalse(set(rules["neverClick"]) & set(rules["neutralButtons"]))
        for rule in rules["rules"]:
            re.compile(rule["title"])
            self.assertIn(rule["action"], ("click", "close", "ask"), rule["name"])
            if rule["action"] == "click":
                self.assertIn(rule["button"], rules["neutralButtons"], rule["name"])

    def test_code_8(self):
        """Ready after closed windows: exit 8, so that the caller reports them."""
        text = self.read("unity-ensure.ps1")
        self.assertIn("if ($Code -eq 0 -and $result.dialogsClosed.Count -gt 0) {", text)
        self.assertIn("[ValidateSet('neutral', 'none')][string]$DialogAct = 'neutral'", text)


if __name__ == "__main__":
    unittest.main()
