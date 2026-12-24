"""tools/unity-ensure/session-guard.ps1: closing an editor is refused while another session works in the project; only
the calling session is ignored, and only when proven. Fake processes, records and transcripts, never the real ones.
`Ferme` runs unity-ensure.ps1 -Close whole, on Windows, with a fake Unity CLI and a fake process list."""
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
PS = shutil.which("pwsh") or shutil.which("powershell")
ME, OTHER = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
PROJECT = "c:\\work\\alpha\\alpha"
ENCODED = "C--work-alpha-alpha"
T0 = 134424868188329329  # FILETIME of the calling claude.exe
SEC = 10_000_000

# Reads the scenarios (JSON), prints one result per scenario: one PowerShell start for the whole module.
RUNNER = r"""
param([string]$Guard, [string]$Cases)
$ErrorActionPreference = 'Stop'
. $Guard
$out = @(foreach ($case in (Get-Content -LiteralPath $Cases -Raw -Encoding UTF8 | ConvertFrom-Json)) {
    $processes = @($case.processes | ForEach-Object {
        [pscustomobject]@{ ProcessId = $_.pid; ParentProcessId = $_.parent; Name = $_.name; CommandLine = $_.cmd
            CreationDate = $(if ($_.start) { [datetime]::FromFileTimeUtc([long]$_.start).ToLocalTime() } else { $null }) } })
    $caller = Get-CallerSession $processes 100 (Join-Path $case.home 'sessions') $case.session
    $busy = Get-FolderBusyReason $case.project $processes $caller @((Join-Path $case.home 'projects')) 10
    [pscustomobject]@{ name = $case.name; id = $caller.Id; why = $caller.Why; pids = @($caller.Pids | Sort-Object); busy = $busy; advice = (Get-BusyAdvice $caller 10) }
})
ConvertTo-Json -InputObject $out -Depth 4 -Compress
"""


def proc(pid, parent, name, start=0, cmd=""):
    """start: seconds after the calling claude.exe; None = unknown."""
    return {"pid": pid, "parent": parent, "name": name, "cmd": cmd, "start": None if start is None else str(T0 + start * SEC)}


# ssh > cmd > claude (50) > bash > powershell (100, the script)
BASE = [proc(10, 1, "sshd.exe", -2), proc(20, 10, "cmd.exe", -1), proc(50, 20, "claude.exe", 0, f'claude --add-dir "{PROJECT}"'),
        proc(60, 50, "bash.exe", 5), proc(100, 60, "powershell.exe", 6)]


def record(pid, session, start=0):
    return {"pid": pid, "sessionId": session, "procStart": str(T0 + start * SEC)}


CASES = {
    "seule": {},
    "autre_session": {"transcripts": {f"{ME}.jsonl": 0, f"{OTHER}.jsonl": 3}},  # the caller wrote last
    "autre_ancienne": {"transcripts": {f"{ME}.jsonl": 0, f"{OTHER}.jsonl": 30}},
    "sous_agent_autre": {"transcripts": {f"{ME}.jsonl": 0, f"{OTHER}.jsonl": 30, f"{OTHER}/subagents/a.jsonl": 1}},
    "sous_agent_appelant": {"transcripts": {f"{ME}/subagents/a.jsonl": 0}},
    "sans_id": {"session": ""},
    "id_invalide": {"session": "x"},
    "id_d_une_autre": {"session": OTHER, "transcripts": {f"{OTHER}.jsonl": 0}},
    "fiche_absente": {"records": []},
    "fiche_d_un_ancien_pid": {"records": [record(50, ME, -900)]},
    "sans_claude_parent": {"processes": [proc(60, 1, "bash.exe", 5), proc(100, 60, "powershell.exe", 6)]},
    "pid_parent_reutilise": {"processes": BASE[:3] + [proc(60, 50, "bash.exe", -5), proc(100, 60, "powershell.exe", 6)]},
    "session_ouverte_deux_fois": {"processes": BASE + [proc(70, 1, "claude.exe", 3)],
                                  "records": [record(50, ME), record(70, ME, 3)]},
    "commande_de_l_appelant": {"processes": BASE + [proc(61, 60, "python.exe", 7, f"python {PROJECT}\\t.py")]},
    "commande_d_un_autre": {"processes": BASE + [proc(61, 1, "python.exe", 7, f"python {PROJECT.upper()}\\t.py")]},
    "claude_lance_par_l_appelant": {"processes": BASE + [proc(80, 60, "claude.exe", 7), proc(81, 80, "node.exe", 8, f"node {PROJECT}")],
                                    "records": [record(50, ME), record(80, OTHER, 7)]},
    "codex_lance_par_l_appelant": {"processes": BASE + [proc(80, 60, "codex.exe", 7, f"codex -C {PROJECT}")]},
    # the script is run by a nested agent without a record: its parent session is not the caller
    "agent_sans_fiche": {"processes": BASE[:3] + [proc(55, 50, "claude.exe", 2), proc(60, 55, "bash.exe", 5), BASE[4]]},
    "claude_sous_node": {"processes": BASE[:2] + [proc(50, 20, "node.exe", 0, f"node cli.js {PROJECT}")] + BASE[3:]},
}


@unittest.skipUnless(PS, "PowerShell is not available")
class Garde(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="unity-guard-")
        root, cases = Path(cls.tmp.name), []
        for name, case in CASES.items():
            home = root / name
            (home / "sessions").mkdir(parents=True)
            for r in case.get("records", [record(50, ME)]):
                (home / "sessions" / f"{r['pid']}.json").write_text(json.dumps(r), encoding="utf-8")
            for rel, minutes in case.get("transcripts", {f"{ME}.jsonl": 0}).items():
                f = home / "projects" / ENCODED / rel
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text("{}\n", encoding="utf-8")
                os.utime(f, (time.time() - 60 * minutes,) * 2)
            cases.append({"name": name, "home": str(home), "project": PROJECT, "session": case.get("session", ME),
                          "processes": case.get("processes", BASE)})
        (root / "cases.json").write_text(json.dumps(cases), encoding="utf-8")
        (root / "run.ps1").write_text(RUNNER, encoding="utf-8-sig")
        p = subprocess.run([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(root / "run.ps1"),
                            "-Guard", str(TOOLS / "session-guard.ps1"), "-Cases", str(root / "cases.json")],
                           capture_output=True, text=True, timeout=60)
        assert p.returncode == 0, p.stderr
        cls.got = {r["name"]: r for r in json.loads(p.stdout)}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def libre(self, name):
        r = self.got[name]
        self.assertEqual((r["id"], r["busy"]), (ME, None), r)
        return r

    def refus(self, name, busy, connu=False):
        r = self.got[name]
        self.assertEqual(r["id"], ME if connu else None, r)
        self.assertRegex(r["busy"] or "", busy)
        self.assertIn("ask the user", r["advice"])
        self.assertIn("Do not close the editor another way", r["advice"])
        self.assertNotRegex(r["advice"], r"(?i)eval-close|BusyMinutes|CLAUDE_CODE|kill")  # no recipe to get around it
        self.assertIn("Another session is at work" if connu else "could not be recognized", r["advice"])
        return r

    def test_appelant_seul(self):
        self.assertEqual(self.libre("seule")["pids"], [50, 60, 100])
        self.libre("autre_ancienne")
        self.libre("sous_agent_appelant")
        self.libre("commande_de_l_appelant")
        self.libre("claude_sous_node")

    def test_autre_session(self):
        for name in ("autre_session", "sous_agent_autre"):
            self.refus(name, f"session {OTHER} wrote", connu=True)
        self.refus("commande_d_un_autre", "python.exe pid=61", connu=True)

    def test_agent_lance_par_l_appelant(self):
        self.refus("claude_lance_par_l_appelant", "node.exe pid=81", connu=True)
        self.refus("codex_lance_par_l_appelant", "codex.exe pid=80", connu=True)

    def test_identite_incertaine(self):
        """Nothing is ignored: the caller's own transcript refuses, and the reason is given."""
        for name, why in (("sans_id", "no session id"), ("id_invalide", "not valid"), ("id_d_une_autre", "do not match"),
                          ("fiche_absente", "do not match"), ("fiche_d_un_ancien_pid", "do not match"),
                          ("sans_claude_parent", "no Claude session"), ("pid_parent_reutilise", "no Claude session"),
                          ("session_ouverte_deux_fois", "two processes"), ("agent_sans_fiche", "do not match")):
            with self.subTest(name):
                self.assertIn(why, self.refus(name, "wrote in this folder")["why"])


# Same names as the cmdlets: PowerShell calls a function before a cmdlet, in the scripts called from here too.
LAUNCHER = r"""
param([string]$Dir)
$env:USERPROFILE = Join-Path $Dir 'home'; $env:CLAUDE_CONFIG_DIR = $null
$start = (Get-Date).AddSeconds(-60)
$fake = @(
    [pscustomobject]@{ Name = 'Unity.exe'; ProcessId = 999999; ParentProcessId = 1; SessionId = 1; CreationDate = $start
        CommandLine = 'Unity.exe -projectPath "' + (Join-Path $Dir 'proj') + '"' }
    [pscustomobject]@{ Name = 'Unity.exe'; ProcessId = 999997; ParentProcessId = 999999; SessionId = 1; CreationDate = $start
        CommandLine = 'Unity.exe -batchMode -name AssetImportWorker0 -projectPath "' + (Join-Path $Dir 'proj') + '"' }   # not an editor
    [pscustomobject]@{ Name = 'claude.exe'; ProcessId = 999998; ParentProcessId = 1; SessionId = 0; CreationDate = $start; CommandLine = 'claude' }
    [pscustomobject]@{ Name = 'powershell.exe'; ProcessId = $PID; ParentProcessId = 999998; SessionId = 0; CreationDate = $start.AddSeconds(1); CommandLine = '' })
function Get-CimInstance { param($ClassName, $Filter) if ($Filter) { $fake[0, 1] } else { $fake } }
function Get-Process { }
@{ pid = 999998; sessionId = $env:CLAUDE_CODE_SESSION_ID; procStart = [string]$start.ToFileTimeUtc() } | ConvertTo-Json |
    Set-Content -LiteralPath (Join-Path $env:USERPROFILE '.claude\sessions\999998.json') -Encoding ascii
& (Join-Path $Dir 'tool\unity-ensure.ps1') -Project Alpha -Close -Json
exit $LASTEXITCODE
"""
FAKE_CLI = r"""@echo off
echo %1 %2 %3 %4 %5 >>"{dir}\cli.log"
if "%2"=="status" (echo 7800	ready	{dir}\proj	6000.3	999999) else (echo {{"success":true,"data":{{"result":"closing"}}}})
"""


@unittest.skipUnless(os.name == "nt", "Windows paths and processes")
class Ferme(unittest.TestCase):
    def close(self, transcripts):
        """Exit code, report and calls of the fake Unity CLI."""
        with tempfile.TemporaryDirectory(prefix="unity-close-") as tmp:
            d = Path(tmp).resolve()
            shutil.copytree(TOOLS, d / "tool")
            script = d / "tool" / "unity-ensure.ps1"
            text, n = re.subn(r"(?m)^\$unityCli = .*$", lambda m: f"$unityCli = '{d / 'unity.cmd'}'", script.read_text(encoding="utf-8"))
            self.assertEqual(n, 1)
            script.write_text(text, encoding="utf-8")
            (d / "tool" / "projects.json").write_text(json.dumps({"Alpha": str(d / "proj")}), encoding="utf-8")
            (d / "unity.cmd").write_text(FAKE_CLI.format(dir=d), encoding="ascii")
            (d / "run.ps1").write_text(LAUNCHER, encoding="utf-8-sig")
            (d / "home" / ".claude" / "sessions").mkdir(parents=True)
            folder = d / "home" / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(d / "proj"))
            folder.mkdir(parents=True)
            for session in transcripts:
                (folder / f"{session}.jsonl").write_text("{}\n", encoding="utf-8")
            p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(d / "run.ps1"), "-Dir", str(d)],
                               capture_output=True, text=True, timeout=60, env={**os.environ, "CLAUDE_CODE_SESSION_ID": ME})
            log = d / "cli.log"
            self.assertTrue(p.stdout.strip(), p.stderr)
            return p.returncode, json.loads(p.stdout.strip().splitlines()[-1]), log.read_text() if log.exists() else ""

    def test_ferme_depuis_sa_propre_session(self):
        code, report, cli = self.close([ME])
        self.assertEqual((code, report["closed"], report["kept"]), (0, ["proj"], []), report)
        self.assertIn("command", cli)

    def test_refuse_si_une_autre_session_travaille(self):
        code, report, cli = self.close([ME, OTHER])
        self.assertEqual((code, report["closed"]), (4, []), report)
        self.assertIn(OTHER, report["kept"][0])
        self.assertTrue(any("ask the user" in m for m in report["messages"]), report)
        self.assertEqual(cli, "")  # the editor was not even asked


if __name__ == "__main__":
    unittest.main()
