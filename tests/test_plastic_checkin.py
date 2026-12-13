"""tools/plastic-checkin/plastic-checkin.ps1: check-in of a merge by listed paths, never `--all`; files identical
to the loaded changeset are left out. Runs the real script (pwsh, or powershell on Windows) against a fake `cm`
(PLASTIC_CM); skipped without PowerShell. docs/tasks.md#unity-projects."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "plastic-checkin" / "plastic-checkin.ps1"
PS = shutil.which("pwsh") or shutil.which("powershell")

FAKE_CM = r'''
$d = $env:FAKE_CM_DIR
"$($args -join ' ')" | Add-Content -LiteralPath (Join-Path $d 'calls.log')
switch ($args[0]) {
  'status' {
    if ($args -contains '--header') { '/main@repo@server (cs:42 - head)'; exit 0 }
    Get-Content -LiteralPath (Join-Path $d 'pending.txt'); exit 0
  }
  'cat' {
    $name = ($args[1] -replace '#cs:\d+$', '')
    $base = Join-Path $d ('base\' + [IO.Path]::GetFileName($name))
    if (-not (Test-Path -LiteralPath $base)) { Write-Error 'not found'; exit 1 }
    $out = ($args | Where-Object { $_ -like '--file=*' }) -replace '^--file=', ''
    Copy-Item -LiteralPath $base -Destination $out -Force; exit 0
  }
  'undo' { exit 0 }
  'checkin' { 'Created changeset cs:43'; Set-Content -LiteralPath (Join-Path $d 'pending.txt') -Value @(); exit 0 }
}
exit 1
'''


@unittest.skipUnless(PS, "PowerShell is not available")
class PlasticCheckin(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="plastic-test-")
        self.d = Path(self.tmp.name)
        (self.d / "base").mkdir()
        self.ws = self.d / "ws"
        self.ws.mkdir()
        (self.d / "cm.ps1").write_text(FAKE_CM, encoding="utf-8")
        self.same = self.ws / "same.asset"
        self.diff = self.ws / "diff.cs"
        self.new = self.ws / "new.txt"
        self.same.write_bytes(b"\x00same\xff")
        (self.d / "base" / "same.asset").write_bytes(b"\x00same\xff")
        self.diff.write_bytes(b"new")
        (self.d / "base" / "diff.cs").write_bytes(b"old")
        self.new.write_bytes(b"added")  # absent from the changeset: kept
        self.gone = self.ws / "gone.txt"  # deleted on disk: kept
        (self.d / "pending.txt").write_text("\n".join(map(str, [self.same, self.diff, self.new, self.gone])), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_ps(self, *args):
        env = dict(os.environ, PLASTIC_CM=str(self.d / "cm.ps1"), FAKE_CM_DIR=str(self.d))
        cmd = [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), "-Workspace", str(self.ws), "-Json", *args]
        p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)
        out = p.stdout.strip()
        return p.returncode, (json.loads(out[out.index("{"):]) if "{" in out else {}), p.stderr

    def calls(self):
        f = self.d / "calls.log"
        return f.read_text(encoding="utf-8").splitlines() if f.exists() else []

    def test_all_refused(self):
        code, data, _ = self.run_ps("-All", "-Comment", "x")
        self.assertEqual(code, 3)
        self.assertEqual(self.calls(), [])  # refused before any cm call

    def test_comment_required(self):
        code, _, _ = self.run_ps()
        self.assertEqual(code, 2)

    def test_dry_run_lists_without_checkin(self):
        code, data, err = self.run_ps("-DryRun")
        self.assertEqual(code, 0, err)
        self.assertEqual(data["changeset"], "42")
        self.assertEqual([Path(p).name for p in data["identical"]], ["same.asset"])
        self.assertEqual(sorted(Path(p).name for p in data["toCheckin"]), ["diff.cs", "gone.txt", "new.txt"])
        self.assertFalse(any(c.startswith("checkin") for c in self.calls()))

    def test_checkin_by_paths_never_all(self):
        code, data, err = self.run_ps("-Comment", "Merge main")
        self.assertEqual(code, 0, err)
        ci = [c for c in self.calls() if c.startswith("checkin")]
        self.assertEqual(len(ci), 1)  # one changeset
        self.assertNotIn("--all", ci[0].split())
        self.assertNotIn("-a", ci[0].split())
        self.assertIn("diff.cs", ci[0])
        self.assertNotIn("same.asset", ci[0])
        self.assertIn("-c=Merge main", ci[0])
        self.assertEqual(data["stillPending"], 0)
        self.assertFalse(any(c.startswith("undo") for c in self.calls()))

    def test_undo_identical_on_request(self):
        code, data, err = self.run_ps("-Comment", "m", "-UndoIdentical")
        self.assertEqual(code, 0, err)
        undo = [c for c in self.calls() if c.startswith("undo")]
        self.assertEqual(len(undo), 1)
        self.assertIn("same.asset", undo[0])

    def test_too_many_paths(self):
        code, data, _ = self.run_ps("-Comment", "m", "-MaxCommandChars", "50")
        self.assertEqual(code, 7)
        self.assertFalse(any(c.startswith("checkin") for c in self.calls()))


class Static(unittest.TestCase):
    def test_script_never_passes_all_to_cm(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"'--all'|'-a'|\"--all\"")


if __name__ == "__main__":
    unittest.main()
