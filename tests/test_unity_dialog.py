"""tools/unity-ensure: the probe looks at and acts on the editor of the asked project only, says everything it closed, and
`unity-ensure -StatusOnly` never acts; no editor is opened when little memory can still be reserved. The real scripts run on Windows with fake processes, a fake scheduled task, a fake
Unity CLI and fake windows: no real editor, window or task is reached. docs/tasks.md#unity-projects."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools" / "unity-ensure"

# Functions named like the cmdlets win over them, in the scripts called from here too (dynamic scope).
# Editors: 901 = Alpha (accented folder), 902 = Beta; 903 and 904 = their import workers.
COMMON = r"""
param([string]$Dir, [string]$Script, [string]$ArgsFile)
$env:USERPROFILE = Join-Path $Dir 'home'; $env:CLAUDE_CONFIG_DIR = $null
if (Test-Path -LiteralPath (Join-Path $Dir 'culture')) {
    [Threading.Thread]::CurrentThread.CurrentCulture = (Get-Content -LiteralPath (Join-Path $Dir 'culture') -Raw).Trim()
    '{0:N1}' -f 1.5 | Set-Content -LiteralPath (Join-Path $Dir 'number.log')
}
$start = (Get-Date).AddSeconds(-60)
$alpha = (Get-Content -LiteralPath (Join-Path $Dir 'tool\projects.json') -Raw -Encoding UTF8 | ConvertFrom-Json).Alpha
$beta = Join-Path $Dir 'beta'
function New-Fake($Id, $Path, $Worker) {
    [pscustomobject]@{ Name = 'Unity.exe'; ProcessId = $Id; ParentProcessId = 1; SessionId = 1; CreationDate = $start; PrivatePageCount = 6GB
        CommandLine = "Unity.exe $Worker -projectPath `"$Path`"" } }
function Get-CimInstance { param($ClassName, $Filter)
    if ($Filter -match 'explorer') { return [pscustomobject]@{ Name = 'explorer.exe'; SessionId = 1 } }
    if ($ClassName -eq 'Win32_OperatingSystem') { return Get-Content -LiteralPath (Join-Path $Dir 'memory.json') -Raw | ConvertFrom-Json }
    if ($Filter -and $Filter -notmatch 'Unity' -or (Test-Path -LiteralPath (Join-Path $Dir 'no-editor'))) { return }
    New-Fake 902 $beta; New-Fake 904 $beta '-batchMode -name AssetImportWorker0'
    if (Test-Path -LiteralPath (Join-Path $Dir 'only-beta')) { return }
    New-Fake 901 $alpha; New-Fake 903 $alpha '-batchMode -name AssetImportWorker0'
}
function Get-Process { param($Name, $Id, $ErrorAction)
    if ($Name -eq 'Unity') { 901, 902, 903, 904 | ForEach-Object { [pscustomobject]@{ Id = $_; SessionId = 1 } } }
    elseif ($Id) { [pscustomobject]@{ Id = $Id; SessionId = 1 } }
}
function schtasks { 'schtasks' | Add-Content -LiteralPath (Join-Path $Dir 'tasks.log'); $global:LASTEXITCODE = 1 }
function Get-ScheduledTask { [pscustomobject]@{ TaskName = 'fake' } }
function Start-ScheduledTask { 'probe' | Add-Content -LiteralPath (Join-Path $Dir 'tasks.log'); & (Join-Path $Dir 'tool\dialog-probe.ps1') }
$named = @{}
foreach ($entry in (Get-Content -LiteralPath $ArgsFile -Raw -Encoding UTF8 | ConvertFrom-Json).PSObject.Properties) { $named[$entry.Name] = $entry.Value }
& (Join-Path $Dir "tool\$Script") @named
exit $LASTEXITCODE
"""

# In the copy of the probe: one blocking window per editor, closed by the first answer (or never: file `stuck`).
FAKE_WINDOWS = r"""
$script:fakeClosed = @()
$fakeDir = Split-Path -Parent $root
function Get-EditorDialogs($Process, $OutDir, $Stamp, $KnownButtons, $Captured) {
    $open = $script:fakeClosed -notcontains $Process.Id
    $report = [ordered]@{ title = "Window of $($Process.Id)"; class = '#32770'; kind = 'dialog'; message = 'text'; buttons = @('No', 'Yes'); png = $null; decision = $null }
    [pscustomobject]@{ Main = $null; MainDisabled = $open; Windows = @()
        Dialogs = @(if ($open) { [pscustomobject]@{ Hwnd = [IntPtr]::Zero; ButtonHandles = @{ No = 1 }; Report = $report } }) }
}
function Invoke-Decision($Dialog, $Decision) {
    $Dialog.Report.title | Add-Content -LiteralPath (Join-Path $fakeDir 'touched.log')
    $stuck = Test-Path -LiteralPath (Join-Path $fakeDir 'stuck')
    if (-not $stuck) { $script:fakeClosed += [int]($Dialog.Report.title -replace '\D') }
    [ordered]@{ title = $Dialog.Report.title; message = 'text'; buttons = @('No', 'Yes'); action = $Decision.action; button = $Decision.button
        answer = "button $($Decision.button)"; rule = $Decision.rule; closed = -not $stuck; png = $null; pid = $null }
}
"""

# Stands for unity-dialog.ps1 when unity-ensure.ps1 is under test (a child process: the fakes above do not reach it).
STUB_DIALOG = r"""
$dir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
"$args" | Add-Content -LiteralPath (Join-Path $dir 'dialog.log')
Get-Content -LiteralPath (Join-Path $dir 'dialog.json') -Raw
exit [int](Get-Content -LiteralPath (Join-Path $dir 'dialog.code') -Raw)
"""

FAKE_CLI = r"""@echo off
echo %1 %2 %3 %4 %5 >>"{dir}\cli.log"
if "%2"=="status" (type "{dir}\status.tsv") else (if "%~5"=="script eval" (type "{dir}\eval.json") else (type "{dir}\editor.json"))
"""


@unittest.skipUnless(os.name == "nt", "Windows paths and processes")
class Tool(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="unity-dialog-")
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name).resolve()
        shutil.copytree(TOOLS, self.d / "tool")
        self.alpha = self.d / "alphé"
        self.alpha.mkdir()
        (self.d / "beta").mkdir()
        # ASCII JSON (\u escapes), as Windows PowerShell reads projects.json
        (self.d / "tool" / "projects.json").write_text(json.dumps({"Alpha": str(self.alpha), "Beta": str(self.d / "beta")}))
        (self.d / "run.ps1").write_text(COMMON, encoding="utf-8-sig")

    def flag(self, name, text="x"):
        (self.d / name).write_text(text, encoding="utf-8")

    def log(self, name):
        f = self.d / name
        return f.read_text(encoding="utf-8-sig", errors="replace").splitlines() if f.exists() else []

    def patch(self, name, pattern, repl):
        f = self.d / "tool" / name
        text, n = re.subn(pattern, lambda m: repl, f.read_text(encoding="utf-8"), flags=re.M)
        self.assertEqual(n, 1, pattern)
        f.write_text(text, encoding="utf-8")

    def run_tool(self, script, **args):
        """Exit code, JSON report."""
        (self.d / "args.json").write_text(json.dumps({"Json": True, **args}))
        p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self.d / "run.ps1"), "-Dir", str(self.d),
                            "-Script", script, "-ArgsFile", str(self.d / "args.json")], capture_output=True, text=True, timeout=60)
        self.assertTrue(p.stdout.strip(), p.stderr)
        return p.returncode, json.loads(p.stdout.strip().splitlines()[-1])


class Sonde(Tool):
    """unity-dialog.ps1 and dialog-probe.ps1 together."""
    def setUp(self):
        super().setUp()
        self.patch("dialog-probe.ps1", r"^try \{\n(?=    \$request = )", FAKE_WINDOWS + "try {\n")

    def probe(self, **args):
        return self.run_tool("unity-dialog.ps1", **args)

    def test_ne_ferme_que_les_fenetres_du_projet(self):
        for who in ("Alpha", str(self.alpha)):  # name, or folder (accented: the request file is ASCII)
            with self.subTest(who):
                (self.d / "touched.log").unlink(missing_ok=True)
                code, report = self.probe(Project=who, Act="neutral")
                self.assertEqual(code, 8, report)
                self.assertEqual(self.log("touched.log"), ["Window of 901", "Window of 903"])
                self.assertEqual([a["title"] for a in report["acted"]], ["Window of 901", "Window of 903"])
                self.assertEqual({e["pid"] for e in report["editors"]}, {901, 903})
                self.assertIn("'Window of 901' -> button No", report["messages"][-1])

    def test_un_autre_editeur_bloque_ne_compte_pas(self):
        self.flag("only-beta")
        code, report = self.probe(Project="Alpha", Act="neutral")
        self.assertEqual((code, report["editors"]), (0, []), report)
        self.assertEqual((self.log("tasks.log"), self.log("touched.log")), ([], []))  # the probe is not even started

    def test_neutral_exige_un_projet(self):
        code, report = self.probe(Act="neutral")
        self.assertEqual((code, self.log("tasks.log")), (2, []), report)

    def test_sans_projet_lecture_seule(self):
        code, report = self.probe()
        self.assertEqual((code, len(report["editors"])), (3, 4), report)
        self.assertEqual((report["acted"], self.log("touched.log")), ([], []))

    def test_sonde_sans_cible_n_agit_pas(self):
        """A request without `pids` (older caller) never closes anything, even with act = neutral."""
        requests = self.d / "tool" / "requests"
        requests.mkdir()
        for extra, seen in (({}, 4), ({"pids": None}, 4), ({"pids": []}, 0)):
            with self.subTest(extra):
                (requests / "dialog.json").write_text(json.dumps({"id": "a", "act": "neutral", **extra}))
                (self.d / "args.json").write_text("{}")
                subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self.d / "run.ps1"), "-Dir", str(self.d),
                                "-Script", "dialog-probe.ps1", "-ArgsFile", str(self.d / "args.json")], timeout=60, capture_output=True)
                report = json.loads((requests / "dialog.result.json").read_text(encoding="utf-8-sig"))
                self.assertTrue(report["ok"], report)
                self.assertEqual((len(report["editors"]), report["acted"], self.log("touched.log")), (seen, [], []))

    def test_fenetre_qui_ne_se_ferme_pas(self):
        self.flag("stuck")
        code, report = self.probe(Project="Alpha", Act="neutral")
        self.assertEqual(code, 3, report)
        self.assertIn("only a human", report["messages"][-1])


class Ensure(Tool):
    """unity-ensure.ps1, with a stub instead of unity-dialog.ps1."""
    def setUp(self):
        super().setUp()
        self.patch("unity-ensure.ps1", r"^\$unityCli = .*$", f"$unityCli = '{self.d / 'unity.cmd'}'")
        (self.d / "tool" / "unity-dialog.ps1").write_text(STUB_DIALOG, encoding="ascii")
        (self.d / "unity.cmd").write_text(FAKE_CLI.format(dir=self.d), encoding="ascii")
        self.state("starting")
        self.flag("editor.json", '{"status":"ready","compiling":false,"domainReloadInProgress":false,"playMode":"stopped"}')
        self.dialog(0)
        self.memory()
        # Up to the scheduled task (fake, answers "missing": exit 6), an opening goes through the installed version check
        self.patch("unity-ensure.ps1", re.escape(r"C:\Program Files\Unity\Hub\Editor"), str(self.d / "hub"))
        (self.d / "hub" / "6000.3" / "Editor").mkdir(parents=True)
        self.flag("hub/6000.3/Editor/Unity.exe")
        (self.alpha / "ProjectSettings").mkdir()
        (self.alpha / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 6000.3\n")

    def memory(self, commit=40.0, ram=30.0, **over):
        """Free memory in GB, given in KB as Win32_OperatingSystem does; None = not readable."""
        kb = {"FreeVirtualMemory": commit, "FreePhysicalMemory": ram, "TotalVirtualMemorySize": 90.0, **over}
        self.flag("memory.json", json.dumps({k: v if v is None else round(v * 2 ** 20) for k, v in kb.items()}))

    def state(self, word):
        self.flag("status.tsv", f"7800\t{word}\t{self.d / 'beta'}\t6000.3\t902\n")

    def dialog(self, code, acted=()):
        dialogs = [{"kind": "dialog", "title": "Popup", "message": "m", "buttons": ["No"], "png": None}] if code == 3 else []
        self.flag("dialog.json", json.dumps({"acted": list(acted), "editors": [{"dialogs": dialogs}], "messages": []}))
        self.flag("dialog.code", str(code))

    def ensure(self, **args):
        return self.run_tool("unity-ensure.ps1", Project="Beta", **args)

    def test_status_only_constate(self):
        for state, dialog, want in (("ready", 0, 0), ("starting", 3, 3), ("starting", 0, 5), ("starting", 6, 5), ("blocked", 0, 3)):
            with self.subTest(state=state, dialog=dialog):
                self.state(state)
                self.dialog(dialog)
                (self.d / "dialog.log").unlink(missing_ok=True)
                t = time.time()
                code, report = self.ensure(StatusOnly=True, DialogAct="neutral")
                self.assertLess(time.time() - t, 25)  # one look, no wait
                self.assertEqual((code, report["ready"], report["dialogsClosed"], report["closed"]), (want, want == 0, [], []), report)
                self.assertEqual(len(report["dialogs"]), 1 if dialog == 3 else 0)
                for call in self.log("dialog.log"):
                    self.assertIn("-Act none", call)  # whatever -DialogAct says
            self.assertEqual(report["memory"], {"commitFreeGB": 40, "commitLimitGB": 90, "ramFreeGB": 30})
        self.assertFalse((self.d / "tool" / "requests").exists())  # no lock, no request

    def test_status_only_editeur_ferme(self):
        self.flag("no-editor")
        code, report = self.ensure(StatusOnly=True)
        self.assertEqual((code, report["action"]), (6, "none"), report)
        self.assertEqual((self.log("tasks.log"), self.log("dialog.log")), ([], []))

    def test_status_only_refuse_les_fermetures(self):
        for option in ("Close", "CloseOthers"):
            code, report = self.ensure(StatusOnly=True, **{option: True})
            self.assertEqual((code, self.log("cli.log")), (2, []), report)

    def test_l_attente_ferme_et_le_dit(self):
        self.dialog(8, [{"title": "Popup", "message": "m", "action": "click", "button": "No", "answer": "button No", "rule": "r", "closed": True}])
        code, report = self.ensure(DialogAfterSec=1, TimeoutSec=4)
        self.assertEqual(code, 5, report)  # never ready here
        self.assertEqual(report["dialogsClosed"][0]["title"], "Popup")
        self.assertTrue(self.log("dialog.log"))
        for call in self.log("dialog.log"):
            self.assertRegex(call, r"(?i)-Project .*beta -Act neutral")

    # Opening Alpha while Beta is open. Exit 6 with schtasks called = the memory check let it through.
    def open_alpha(self, **args):
        self.flag("only-beta")
        self.state("ready")
        (self.d / "tasks.log").unlink(missing_ok=True)
        code, report = self.run_tool("unity-ensure.ps1", Project="Alpha", **args)
        opened = "schtasks" in self.log("tasks.log")
        self.assertEqual(code, 6 if opened else code, report)
        return "opened" if opened else code, report

    def test_memoire_reservable(self):
        self.flag("eval.json", '{"success":true,"data":{"result":"clean"}}')
        self.memory(commit=2.9)  # plenty of free RAM: the case of the incident
        code, report = self.open_alpha()
        self.assertEqual((code, report["action"]), (7, "none"), report)
        self.assertIn("can only reserve 2.9 GB more", report["messages"][-1])
        self.assertIn("24.0 GB needed", report["messages"][-1])
        self.assertEqual(report["relaunch"], [{"project": "Beta", "pid": 902, "heldGB": 12}])  # with its import worker
        self.assertTrue(any("propose to the user to relaunch it" in m for m in report["messages"]), report)
        self.assertEqual(report["closed"], [])  # proposed, not done
        for commit, args in ((24.1, {}), (2.9, {"MinCommitGB": "0"}), (2.9, {"MinCommitGB": "2,5"}), (None, {})):
            with self.subTest(commit=commit, **args):
                self.memory(commit=commit)
                code, report = self.open_alpha(**args)
                self.assertEqual(code, "opened", report)
                self.assertEqual(any("unknown: not checked" in m for m in report["messages"]), commit is None)

    def test_memoire_meme_sans_autre_editeur(self):
        self.memory(commit=5)
        self.flag("no-editor")
        code, report = self.run_tool("unity-ensure.ps1", Project="Alpha")
        self.assertEqual((code, report["relaunch"], self.log("tasks.log")), (7, [], []), report)

    def test_ram_libre(self):
        self.flag("eval.json", '{"success":true,"data":{"result":"clean"}}')
        self.memory(ram=11.5)
        code, report = self.open_alpha()
        self.assertEqual(code, 7, report)
        self.assertIn("11.5 GB RAM free, 12.0 GB needed", report["messages"][-1])

    def test_relance_proposee_seulement_si_propre_et_inutilise(self):
        self.memory(commit=3)
        self.flag("eval.json", '{"success":true,"data":{"result":"play=False;busy=False;dirtyScene=True;dirtyPrefab=False"}}')
        code, report = self.open_alpha()
        self.assertEqual((code, report["relaunch"]), (7, []), report)
        self.assertIn("not clean", report["messages"][0])
        self.flag("eval.json", '{"success":true,"data":{"result":"clean"}}')
        folder = self.d / "home" / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.d / "beta"))
        folder.mkdir(parents=True)
        (folder / "22222222-2222-4222-8222-222222222222.jsonl").write_text("{}\n")
        (self.d / "cli.log").unlink()
        code, report = self.open_alpha()
        self.assertEqual((code, report["relaunch"], self.log("cli.log")), (7, [], []), report)  # the editor in use is not even asked

    def test_nombres_quelle_que_soit_la_langue(self):
        self.memory(commit=0.58, ram=30.5)
        self.flag("no-editor")
        for culture, shown in (("fr-FR", "1,5"), ("en-US", "1.5")):
            with self.subTest(culture):
                self.flag("culture", culture)
                for floor, refused in (("0,57", False), ("0.57", False), ("0,65", True), ("0.65", True)):
                    (self.d / "tasks.log").unlink(missing_ok=True)
                    code, report = self.run_tool("unity-ensure.ps1", Project="Alpha", MinCommitGB=floor)
                    self.assertEqual(code == 7, refused, (floor, report))
                    self.assertEqual(report["memory"]["commitFreeGB"], 0.6)
                    self.assertEqual("schtasks" in self.log("tasks.log"), not refused)
                self.assertEqual(self.log("number.log"), [shown])  # the culture was really in force
        for bad in ("1.234,5", "x", "-1"):
            self.assertEqual(self.run_tool("unity-ensure.ps1", Project="Alpha", MinCommitGB=bad)[0], 2)


if __name__ == "__main__":
    unittest.main()
