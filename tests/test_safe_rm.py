"""tools/safe-rm/safe-rm.ps1: deletion on a worker PC only inside the allowed folders (dispatch outputs, user temp,
task worktrees), never in or above a Plastic workspace or a Unity project; paths resolved (`..`, links, junctions)
before the check; one refused path = nothing deleted. Runs the real script (pwsh, or powershell on Windows) on a
copy whose allowed folders are a test folder; skipped without PowerShell. Junction cases: Windows only.
tools/safe-rm/README.md."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "safe-rm" / "safe-rm.ps1"
PS = shutil.which("pwsh") or shutil.which("powershell")
WIN = sys.platform == "win32"


@unittest.skipUnless(PS, "PowerShell is not available")
class SafeRm(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="safe-rm-test-")
        self.d = Path(self.tmp.name).resolve()
        self.ok = self.d / "allowed"           # the only allowed folder of the test copy
        self.out = self.d / "outside"
        self.ok.mkdir()
        self.out.mkdir()
        (self.out / "keep.txt").write_text("keep", encoding="utf-8")
        src = SCRIPT.read_text(encoding="utf-8")
        for old, new in (("$DefaultRoots = $true", "$DefaultRoots = $false"),
                         ("$ExtraRoots = @()", f"$ExtraRoots = @('{self.ok}')")):
            self.assertIn(old, src)
            src = src.replace(old, new, 1)
        self.copy = self.d / "safe-rm.ps1"
        self.copy.write_text(src, encoding="utf-8-sig")

    def tearDown(self):
        for p in sorted(self.d.rglob("*"), key=lambda p: -len(p.parts)):  # junctions first: never followed
            if os.path.islink(p) or (WIN and _is_junction(p)):
                os.rmdir(p) if p.is_dir() else os.unlink(p)
        self.tmp.cleanup()

    def run_ps(self, *args, script=None):
        cmd = [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script or self.copy), "-Json", *map(str, args)]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        out = p.stdout.strip()
        return p.returncode, (json.loads(out[out.index("{"):]) if "{" in out else {}), p.stderr

    def junction(self, link: Path, target: Path):
        r = subprocess.run([PS, "-NoProfile", "-Command",
                            f"New-Item -ItemType Junction -Path '{link}' -Target '{target}' | Out-Null"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(link.exists())

    # --- allowed ---
    def test_file_inside_allowed_is_deleted(self):
        f = self.ok / "a.txt"
        f.write_text("x", encoding="utf-8")
        code, res, err = self.run_ps(f)
        self.assertEqual(code, 0, (res, err))
        self.assertFalse(f.exists())

    def test_folder_needs_recurse_then_deleted_read_only_included(self):
        sub = self.ok / "tmp" / "deep"
        sub.mkdir(parents=True)
        ro = sub / "ro.txt"
        ro.write_text("x", encoding="utf-8")
        os.chmod(ro, 0o444)
        code, res, _ = self.run_ps(self.ok / "tmp")
        self.assertEqual(code, 3)
        self.assertIn("-Recurse", res["refused"][0]["reason"])
        self.assertTrue(ro.exists())
        code, res, err = self.run_ps("-Recurse", self.ok / "tmp")
        self.assertEqual(code, 0, (res, err))
        self.assertFalse((self.ok / "tmp").exists())

    def test_missing_path_is_not_an_error(self):
        code, res, _ = self.run_ps(self.ok / "nope.txt")
        self.assertEqual(code, 0)
        self.assertEqual(len(res["missing"]), 1)

    def test_dry_run_deletes_nothing(self):
        f = self.ok / "a.txt"
        f.write_text("x", encoding="utf-8")
        code, res, _ = self.run_ps("-DryRun", f)
        self.assertEqual(code, 0)
        self.assertTrue(res["dryRun"])
        self.assertTrue(f.exists())

    def test_task_worktree_allowed_without_root(self):
        wt = self.out / "repo" / ".claude" / "worktrees" / "t1"
        wt.mkdir(parents=True)
        (wt / ".git").write_text("gitdir: ../../../.git/worktrees/t1\n", encoding="utf-8")
        (wt / "f.txt").write_text("x", encoding="utf-8")
        code, res, err = self.run_ps("-Recurse", wt)
        self.assertEqual(code, 0, (res, err))
        self.assertFalse(wt.exists())

    # --- refused ---
    def assertRefused(self, *args, reason=None):
        code, res, err = self.run_ps(*args)
        self.assertEqual(code, 3, (res, err))
        self.assertEqual(res["deleted"], [])
        if reason:
            self.assertTrue(any(reason in r["reason"] for r in res["refused"]), res["refused"])
        self.assertTrue((self.out / "keep.txt").exists())
        return res

    def test_outside_refused(self):
        self.assertRefused(self.out / "keep.txt", reason="outside the allowed folders")

    def test_dotdot_escape_refused(self):
        self.assertRefused(str(self.ok) + os.sep + ".." + os.sep + "outside" + os.sep + "keep.txt", reason="outside")

    def test_allowed_folder_itself_refused(self):
        self.assertRefused("-Recurse", self.ok, reason="outside")
        self.assertTrue(self.ok.exists())

    def test_sibling_prefix_refused(self):
        evil = self.d / "allowed-evil"
        evil.mkdir()
        (evil / "f.txt").write_text("x", encoding="utf-8")
        self.assertRefused(evil / "f.txt", reason="outside")
        self.assertTrue((evil / "f.txt").exists())

    def test_one_refused_path_deletes_nothing(self):
        f = self.ok / "a.txt"
        f.write_text("x", encoding="utf-8")
        self.assertRefused(f, self.out / "keep.txt")
        self.assertTrue(f.exists())

    def test_wildcard_refused(self):
        self.assertRefused(str(self.ok / "*"), reason="wildcards")

    def test_unc_refused(self):
        self.assertRefused(r"\\server\share\f.txt", reason="UNC")

    def test_plastic_workspace_inside_allowed_refused(self):
        ws = self.ok / "ws"
        (ws / ".plastic").mkdir(parents=True)
        (ws / "a.asset").write_text("x", encoding="utf-8")
        self.assertRefused(ws / "a.asset", reason="Plastic workspace")
        self.assertRefused("-Recurse", ws, reason="Plastic workspace")
        res = self.assertRefused("-Recurse", self.ok / "ws", reason="Plastic")
        self.assertTrue((ws / "a.asset").exists(), res)

    def test_unity_project_below_refused(self):
        proj = self.ok / "box" / "proj"
        (proj / "ProjectSettings").mkdir(parents=True)
        (proj / "ProjectSettings" / "ProjectVersion.txt").write_text("m_EditorVersion: 6000", encoding="utf-8")
        self.assertRefused("-Recurse", self.ok / "box", reason="contains a protected folder: Unity project")
        self.assertRefused(proj / "ProjectSettings" / "ProjectVersion.txt", reason="Unity project")
        self.assertTrue(proj.exists())

    def test_worktree_without_git_file_refused(self):
        wt = self.out / "repo" / ".claude" / "worktrees" / "t2"
        wt.mkdir(parents=True)
        (wt / "f.txt").write_text("x", encoding="utf-8")
        self.assertRefused(wt / "f.txt", reason="outside")
        self.assertRefused("-Recurse", self.out / "repo" / ".claude" / "worktrees", reason="outside")

    def test_worktree_inside_plastic_workspace_refused(self):
        ws = self.out / "ws"
        (ws / ".plastic").mkdir(parents=True)
        wt = ws / ".claude" / "worktrees" / "t1"
        wt.mkdir(parents=True)
        (wt / ".git").write_text("gitdir: x\n", encoding="utf-8")
        self.assertRefused("-Recurse", wt, reason="Plastic workspace")

    def test_no_path_is_usage_error(self):
        code, res, _ = self.run_ps()
        self.assertEqual(code, 2)

    def test_default_roots_refuse_repo_file(self):
        """The shipped script (known folders, no test roots) refuses a file of this repository."""
        code, res, _ = self.run_ps("-DryRun", ROOT / "README.md", script=SCRIPT)
        self.assertEqual(code, 3, res)
        self.assertIn("outside the allowed folders", res["refused"][0]["reason"])

    # --- junctions (Windows) ---
    @unittest.skipUnless(WIN, "junctions: Windows only")
    def test_path_through_junction_resolved_and_refused(self):
        self.junction(self.ok / "link", self.out)
        self.assertRefused(self.ok / "link" / "keep.txt", reason="outside")

    @unittest.skipUnless(WIN, "junctions: Windows only")
    def test_junction_itself_deleted_target_kept(self):
        link = self.ok / "link"
        self.junction(link, self.out)
        code, res, err = self.run_ps("-Recurse", link)
        self.assertEqual(code, 0, (res, err))
        self.assertFalse(os.path.lexists(link))
        self.assertTrue((self.out / "keep.txt").exists())

    @unittest.skipUnless(WIN, "junctions: Windows only")
    def test_junction_inside_deleted_folder_not_followed(self):
        box = self.ok / "box"
        box.mkdir()
        (box / "f.txt").write_text("x", encoding="utf-8")
        self.junction(box / "link", self.out)
        code, res, err = self.run_ps("-Recurse", box)
        self.assertEqual(code, 0, (res, err))
        self.assertFalse(box.exists())
        self.assertTrue((self.out / "keep.txt").exists())

    @unittest.skipUnless(WIN, "junctions: Windows only")
    def test_junction_to_plastic_workspace_inside_allowed_refused(self):
        ws = self.out / "ws"
        (ws / ".plastic").mkdir(parents=True)
        (ws / "a.asset").write_text("x", encoding="utf-8")
        self.junction(self.ok / "ws", ws)
        self.assertRefused(self.ok / "ws" / "a.asset", reason="outside")
        self.assertTrue((ws / "a.asset").exists())

    @unittest.skipUnless(WIN, "junctions: Windows only")
    def test_allowed_root_reached_through_junction(self):
        """An allowed folder named through a junction is the same folder: its content is allowed."""
        self.junction(self.d / "alias", self.ok)
        f = self.ok / "a.txt"
        f.write_text("x", encoding="utf-8")
        code, res, err = self.run_ps(self.d / "alias" / "a.txt")
        self.assertEqual(code, 0, (res, err))
        self.assertFalse(f.exists())


def _is_junction(p: Path) -> bool:
    try:
        return bool(os.lstat(p).st_file_attributes & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT
    except (OSError, AttributeError):
        return False


if __name__ == "__main__":
    unittest.main()
