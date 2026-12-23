"""tools/app-launch/app-launch.ps1: path checks of the launcher that opens an application on the logged-in user's
screen. Only an .exe, or a shortcut (.lnk, no arguments) to an .exe, under a project folder; paths resolved (`..`,
links, junctions, the item itself included) before the check. Runs the real script with -DryRun (nothing is
launched) on a copy whose project folder is a test folder; skipped without PowerShell. Shortcut and junction cases:
Windows only. The launch itself (scheduled task on the desktop) is not tested here. tools/app-launch/README.md."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "app-launch" / "app-launch.ps1"
PS = shutil.which("pwsh") or shutil.which("powershell")
WIN = sys.platform == "win32"


@unittest.skipUnless(PS, "PowerShell is not available")
class AppLaunch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="app-launch-test-")
        self.d = Path(self.tmp.name).resolve()
        self.proj = self.d / "proj"                # the only project folder of the test copy
        self.out = self.d / "outside"
        for f in (self.proj / "Build", self.out, self.d / "proj-evil"):
            f.mkdir(parents=True)
        self.exe = self.proj / "Build" / "Game.exe"
        self.exe.write_bytes(b"MZ")
        src = SCRIPT.read_text(encoding="utf-8")
        for old, new in (("$DefaultRoots = $true", "$DefaultRoots = $false"),
                         ("$ExtraRoots = @()", f"$ExtraRoots = @('{self.proj}')")):
            self.assertIn(old, src)
            src = src.replace(old, new, 1)
        self.copy = self.d / "app-launch.ps1"
        self.copy.write_text(src, encoding="utf-8-sig")

    def tearDown(self):
        for p in sorted(self.d.rglob("*"), key=lambda p: -len(p.parts)):  # junctions first: never followed
            if os.path.islink(p) or (WIN and _is_junction(p)):
                os.rmdir(p) if p.is_dir() else os.unlink(p)
        self.tmp.cleanup()

    def run_ps(self, *args, dry=True):
        cmd = [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self.copy), "-Json",
               *(["-DryRun"] if dry else []), *map(str, args)]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        out = p.stdout.strip()
        return p.returncode, (json.loads(out[out.index("{"):]) if "{" in out else {}), p.stderr

    def refused(self, *args, reason=""):
        code, res, err = self.run_ps(*args)
        self.assertEqual(code, 3, (res, err))
        self.assertIn(reason, res.get("refused", ""))
        self.assertNotIn("target", res)
        return res

    def ps(self, command: str):
        r = subprocess.run([PS, "-NoProfile", "-Command", command], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def shortcut(self, lnk: Path, target: Path, arguments: str = ""):
        self.ps(f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}'); $s.TargetPath = '{target}'; "
                f"$s.Arguments = '{arguments}'; $s.Save()")
        self.assertTrue(lnk.exists())

    def junction(self, link: Path, target: Path):
        self.ps(f"New-Item -ItemType Junction -Path '{link}' -Target '{target}' | Out-Null")
        self.assertTrue(link.exists())

    # --- accepted ---
    def test_exe_inside_project(self):
        code, res, err = self.run_ps(self.exe)
        self.assertEqual(code, 0, (res, err))
        self.assertEqual(Path(res["target"]), self.exe)
        self.assertTrue(res["dryRun"])

    def test_forward_slashes(self):
        code, res, _ = self.run_ps(self.exe.as_posix())
        self.assertEqual(code, 0, res)
        self.assertEqual(Path(res["target"]), self.exe)

    def test_dotdot_staying_inside(self):
        code, res, _ = self.run_ps(self.proj / "Build" / ".." / "Build" / "Game.exe")
        self.assertEqual(code, 0, res)
        self.assertEqual(Path(res["target"]), self.exe)

    @unittest.skipUnless(WIN, "shortcuts: Windows only")
    def test_shortcut_to_exe_inside(self):
        lnk = self.proj / "Game.lnk"
        self.shortcut(lnk, self.exe)
        code, res, err = self.run_ps(lnk)
        self.assertEqual(code, 0, (res, err))
        self.assertEqual(Path(res["target"]), self.exe)   # the target is launched, not the .lnk
        self.assertEqual(Path(res["shortcut"]), lnk)

    # --- refused: place ---
    def test_exe_outside(self):
        exe = self.out / "Other.exe"
        exe.write_bytes(b"MZ")
        self.refused(exe, reason="outside the project folders")

    def test_dotdot_escape(self):
        exe = self.out / "Other.exe"
        exe.write_bytes(b"MZ")
        self.refused(self.proj / ".." / "outside" / "Other.exe", reason="outside the project folders")

    def test_sibling_prefix(self):
        exe = self.d / "proj-evil" / "Game.exe"
        exe.write_bytes(b"MZ")
        self.refused(exe, reason="outside the project folders")

    def test_project_folder_itself_and_folders(self):
        self.refused(self.proj, reason="outside the project folders")
        self.refused(self.proj / "Build", reason="not an existing file")

    def test_missing_file(self):
        self.refused(self.proj / "Build" / "Nope.exe", reason="not an existing file")

    def test_system_exe(self):
        # an absolute path of the system the test runs on: `C:/...` is a relative path on Linux
        system = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32" / "cmd.exe" if WIN else Path("/bin/sh")
        self.refused(system, reason="outside the project folders")

    @unittest.skipUnless(WIN, "junctions: Windows only")
    def test_junction_pointing_out(self):
        exe = self.out / "Other.exe"
        exe.write_bytes(b"MZ")
        self.junction(self.proj / "link", self.out)
        self.refused(self.proj / "link" / "Other.exe", reason="outside the project folders")

    @unittest.skipUnless(WIN, "junctions: Windows only")
    def test_junction_pointing_in(self):
        self.junction(self.out / "link", self.proj / "Build")
        code, res, _ = self.run_ps(self.out / "link" / "Game.exe")
        self.assertEqual(code, 0, res)
        self.assertEqual(Path(res["target"]), self.exe)

    # --- refused: kind ---
    def test_not_an_application(self):
        for name in ("run.bat", "run.cmd", "run.ps1", "site.url", "doc.txt", "Game.exe.txt"):
            f = self.proj / "Build" / name
            f.write_text("x", encoding="utf-8")
            self.refused(f, reason="not an application")

    @unittest.skipUnless(WIN, "shortcuts: Windows only")
    def test_shortcut_with_arguments(self):
        lnk = self.proj / "Game.lnk"
        self.shortcut(lnk, self.exe, "-batch evil")
        self.refused(lnk, reason="arguments")

    @unittest.skipUnless(WIN, "shortcuts: Windows only")
    def test_shortcut_to_outside(self):
        lnk = self.proj / "Shell.lnk"
        self.shortcut(lnk, Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32" / "cmd.exe")
        self.refused(lnk, reason="shortcut target: outside the project folders")

    @unittest.skipUnless(WIN, "shortcuts: Windows only")
    def test_shortcut_to_script_inside(self):
        bat = self.proj / "Build" / "run.bat"
        bat.write_text("x", encoding="utf-8")
        lnk = self.proj / "Run.lnk"
        self.shortcut(lnk, bat)
        self.refused(lnk, reason="not an application")

    # --- refused: spelling and arguments ---
    def test_spellings(self):
        self.refused(self.proj / "Build" / "*.exe", reason="wildcards")
        self.refused("//server/share/Game.exe", reason="UNC")
        self.refused("Build/Game.exe", reason="relative path")
        self.refused(f"{self.exe},/root", reason="commas")
        d = self.proj / "a,b"
        d.mkdir()
        (d / "Game.exe").write_bytes(b"MZ")
        self.refused(d / "Game.exe", reason="commas")
        if WIN:
            self.refused(f"{self.exe}:stream", reason="alternate data streams")
            self.refused(self.exe.drive + "Game.exe", reason="drive-relative")

    def test_no_arguments_no_options(self):
        self.refused(self.exe, "--fullscreen", reason="unknown option")
        self.refused(self.exe, "level1", reason="one path only")
        self.refused("-Command", "calc", reason="unknown option")

    def test_no_path(self):
        code, res, _ = self.run_ps()
        self.assertEqual(code, 2, res)

    def test_roots_only_from_projects_json(self):
        """The real script (no test copy) reads its folders from projects.json next to it: absent = exit 6."""
        alone = self.d / "alone"
        alone.mkdir()
        shutil.copy(SCRIPT, alone / "app-launch.ps1")
        p = subprocess.run([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(alone / "app-launch.ps1"),
                            "-Json", "-DryRun", str(self.exe)], capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 6, p.stdout)
        self.assertIn("projects.json", p.stdout)
        (alone / "projects.json").write_text(json.dumps({"P": str(self.proj)}), encoding="utf-8")
        p = subprocess.run([PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(alone / "app-launch.ps1"),
                            "-Json", "-DryRun", str(self.exe)], capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout)


def _is_junction(p: Path) -> bool:
    try:
        return bool(os.lstat(p).st_file_attributes & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT
    except (OSError, AttributeError):
        return False


if __name__ == "__main__":
    unittest.main()
