"""FICHIER: lines of a report (frictions 2026-12-20, lot L4: relative paths written by a worker, images not served and
nobody warned). 1) filepaths.check: completion from the project's folder, reasons of refusal; 2) task_result: a relative
path whose file exists on the PC is completed (report and desk), every line the desk cannot serve is reported with its
reason, one probe per report, machine unreachable = "not verified" without failing. Fake ssh (core._probe_run), fake
config and tasks (temporary DISPATCH_HOME), never a real PC.
Run: python3 -m unittest tests.test_fichier_chemins"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util  # noqa: E402
import json  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="fichier-chemins-test-")
os.environ["DISPATCH_HOME"] = TMP.name
spec = importlib.util.spec_from_file_location("core_fichier_chemins", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
sys.path.insert(0, str(ROOT / "web"))
import files  # noqa: E402
import filepaths  # noqa: E402

PROJ_WIN = "C:\\Users\\dev\\projet"
PROJ_LIN = Path(TMP.name) / "projet-local"
CFG = {"machines": {"pc": {"host": "pc.example", "shell": "powershell"}, "lin": {"host": "lin.example"},
                    "here": {"transport": "local"}},
       "projects": {"rech": {"machine": "pc", "path": PROJ_WIN}, "web": {"machine": "lin", "path": "/home/dev/web"},
                    "loc": {"machine": "here", "path": str(PROJ_LIN)}}}
core.CONFIG.write_text(json.dumps(CFG), encoding="utf-8")


class Check(unittest.TestCase):
    def test_relatif_complete(self):
        self.assertEqual(filepaths.check("docs\\bench\\outputs\\a.png", PROJ_WIN, "powershell"),
                         (PROJ_WIN + "\\docs\\bench\\outputs\\a.png", None, True))
        self.assertEqual(filepaths.check("`./out/b.png` (2 Mo)", PROJ_WIN, "cmd"), (PROJ_WIN + "\\out\\b.png", None, True))
        self.assertEqual(filepaths.check("out\\c.md", "/home/dev/web/", "posix"), ("/home/dev/web/out/c.md", None, True))

    def test_absolu_inchange(self):
        self.assertEqual(filepaths.check("C:/x/y.pdf", PROJ_WIN, "powershell"), ("C:\\x\\y.pdf", None, False))
        self.assertEqual(filepaths.check("/tmp/a.png", "/home", "posix"), ("/tmp/a.png", None, False))

    def test_refus(self):
        self.assertEqual(filepaths.check("../dehors.png", PROJ_WIN, "powershell")[1:], ("invalid", False))
        self.assertEqual(filepaths.check("a<b>.png", PROJ_WIN, "powershell")[:2], (None, "invalid"))
        self.assertEqual(filepaths.check("\\\\serveur\\partage\\a.png", PROJ_WIN, "powershell")[:2], (None, "invalid"))
        self.assertEqual(filepaths.check("%USERPROFILE%\\x.png", PROJ_WIN, "powershell")[:2], (None, "variable"))
        self.assertEqual(filepaths.check("~/x.png", "/home", "posix")[:2], (None, "variable"))
        self.assertEqual(filepaths.check("out/x.png", None, "posix")[:2], (None, "relative"))
        self.assertEqual(filepaths.check("/tmp/x.png", PROJ_WIN, "powershell"), ("/tmp/x.png", "os", False))
        self.assertEqual(filepaths.check("C:\\x.png", "/home", "posix"), ("C:\\x.png", "os", False))

    def test_extract_sans_completion_inchange(self):
        """The desk alone never completes a relative path (no access to the PC): only what dispatch verified."""
        self.assertEqual(files.extract("FICHIER: out\\a.png"), [])
        e = files.extract("FICHIER: out\\a.png\nFICHIER: C:\\b.pdf", fixed={"out\\a.png": "C:\\p\\out\\a.png"})
        self.assertEqual([(x["n"], x["path"]) for x in e], [(0, "C:\\b.pdf"), (1, "C:\\p\\out\\a.png")])


class FakeSsh:
    def __init__(self, states=None, code=0):
        self.states, self.code, self.calls = states or {}, code, []

    def __call__(self, cmd, timeout):
        self.calls.append(cmd)
        out = "".join(f"{i} {s}\n" for i, s in enumerate(self.states.get(len(self.calls), [])))
        return subprocess.CompletedProcess(cmd, self.code, out, "")


def task(tid, project, machine, text):
    d = core.TASKS / tid
    d.mkdir(parents=True)
    core.write_meta(d, {"task_id": tid, "project": project, "machine": machine, "session_id": "s", "started": "x",
                        "prompt_preview": "x"})
    (d / "out.json").write_text(json.dumps({"type": "result", "is_error": False, "result": text,
                                            "session_id": "s"}) + "\n", encoding="utf-8")
    (d / "exit").write_text("0")
    return d


class TaskResult(unittest.TestCase):
    def setUp(self):
        self.old = core._probe_run

    def tearDown(self):
        core._probe_run = self.old

    def test_relatif_complete_et_servi(self):
        """Relative FICHIER: line, file present in the project's folder on the PC."""
        rel = "docs\\bench\\outputs\\curve.png"
        d = task("1221-100000-aaaa", "rech", "pc", f"Fait.\n\nFICHIER: {rel}\nFICHIER: C:\\abs\\b.pdf\n")
        core._probe_run = fake = FakeSsh({1: ["SIZE 1200", "SIZE 50"]})
        out = core.task_result("1221-100000-aaaa")
        full = PROJ_WIN + "\\" + rel
        self.assertIn(f"FICHIER: {full}\n", out)  # the Producer copies an absolute path: the desk attaches it
        self.assertIn("Lignes FICHIER: complétées (1)", out)
        self.assertIn(f"- {rel} → {full}", out)
        self.assertNotIn("ne pourra pas servir", out)
        self.assertEqual(len(fake.calls), 1)  # one ssh for every line
        self.assertEqual(fake.calls[0][:3], ["ssh", "-o", "BatchMode=yes"])
        meta = core.read_meta(d)
        self.assertEqual(meta["file_check"]["fixed"], {rel: full})
        e = files.task_extract(core.read_output(d), meta)
        self.assertEqual([(x["n"], x["path"]) for x in e], [(0, "C:\\abs\\b.pdf"), (1, full)])  # indexes kept
        core.task_result("1221-100000-aaaa")
        self.assertEqual(len(fake.calls), 1)  # report already checked: no second probe

    def test_refus_signales(self):
        text = ("Compte rendu.\n"
                "FICHIER: out\\absent.png\n"           # relative, not in the project's folder
                "FICHIER: /tmp/linux.png\n"             # Linux path for a Windows PC
                "FICHIER: %USERPROFILE%\\x.png\n"       # variable
                "FICHIER: ..\\dehors.png\n"             # upward path
                "FICHIER: C:\\abs\\parti.png\n"         # absolute, missing
                "FICHIER: C:\\abs\\dossier\n"           # a folder
                "FICHIER: C:\\abs\\gros.mp4\n")         # too large
        task("1221-100000-bbbb", "rech", "pc", text)
        core._probe_run = FakeSsh({1: ["MISSING", "MISSING", "DIR", f"SIZE {filepaths.MAX_SIZE + 1}"]})
        out = core.task_result("1221-100000-bbbb")
        self.assertIn("⚠ Lignes FICHIER: que le bureau ne pourra pas servir (7)", out)
        for line in (f"- out\\absent.png — chemin relatif introuvable dans le dossier du projet ({PROJ_WIN}) sur pc",
                     "- /tmp/linux.png — chemin Linux alors que pc est une machine Windows",
                     "- %USERPROFILE%\\x.png — variable non développée",
                     "- ..\\dehors.png — chemin refusé",
                     "- C:\\abs\\parti.png — introuvable sur pc",
                     "- C:\\abs\\dossier — c'est un dossier, pas un fichier",
                     "- C:\\abs\\gros.mp4 — trop gros (500 Mo, max 500 Mo)"):
            self.assertIn(line, out)
        self.assertIn("FICHIER: out\\absent.png\n", out)  # not completed: left as written

    def test_injoignable_non_verifie(self):
        task("1221-100000-cccc", "web", "lin", "FICHIER: out/a.png\nFICHIER: /srv/b.png\n")
        core._probe_run = FakeSsh(code=255)
        out = core.task_result("1221-100000-cccc")
        self.assertIn("Lignes FICHIER: non vérifiées : lin injoignable.", out)
        self.assertIn("- out/a.png — chemin relatif, non complété : machine injoignable (serait /home/dev/web/out/a.png)", out)
        self.assertNotIn("/srv/b.png —", out)  # absolute and not verified: not reported as refused
        core._probe_run = FakeSsh({1: ["SIZE 3", "SIZE 4"]})  # machine back: checked again, completed
        out = core.task_result("1221-100000-cccc")
        self.assertIn("FICHIER: /home/dev/web/out/a.png\n", out)
        self.assertNotIn("non vérifiées", out)

    def test_sonde_decoupee(self):
        """Many long paths: several ssh calls (an encoded PowerShell command stays under cmd.exe's limit)."""
        paths = [f"C:\\abs\\{'x' * 300}{i}.png" for i in range(12)]
        task("1221-100000-ffff", "rech", "pc", "".join(f"FICHIER: {p}\n" for p in paths))
        core._probe_run = fake = FakeSsh({n: ["SIZE 1"] * 6 for n in (1, 2)})
        out = core.task_result("1221-100000-ffff")
        self.assertEqual(len(fake.calls), 2)
        self.assertTrue(all(len(c[-1]) < 8000 for c in fake.calls))
        self.assertNotIn("ne pourra pas servir", out)

    def test_machine_locale(self):
        (PROJ_LIN / "out").mkdir(parents=True)
        (PROJ_LIN / "out" / "a.png").write_bytes(b"png")
        core._probe_run = fake = FakeSsh()
        out = core.task_result(task("1221-100000-dddd", "loc", "here", "FICHIER: out/a.png\nFICHIER: out/b.png").name)
        self.assertIn(f"FICHIER: {PROJ_LIN}/out/a.png", out)
        self.assertIn("- out/b.png — chemin relatif introuvable", out)
        self.assertEqual(fake.calls, [])  # local machine: read in place, no ssh

    def test_sans_ligne_fichier(self):
        core._probe_run = fake = FakeSsh()
        out = core.task_result(task("1221-100000-eeee", "rech", "pc", "Rien à livrer.").name)
        self.assertNotIn("FICHIER:", out)
        self.assertEqual(fake.calls, [])


if __name__ == "__main__":
    unittest.main()
