"""tools/changelog.py: the files of changelog.d/ assembled into CHANGELOG.md (changelog.d/README.md).
Temporary folders only, except the check of the real changelog.d/: a bad entry fails on its branch, not at a release.
Run: python3 -m unittest tests.test_changelog
"""
import difflib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent
SCRIPT = SRC / "tools" / "changelog.py"

BASE = """# Changelog

Intro, with an accent: é.

## [Unreleased]

### Added

- Old addition,
  on two lines.

### Fixed

- Old fix.

### Added

- Second section of the same name.

## [0.1.0] - 2026-01-01

### Changed

- Released change.
"""


class Changelog(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="test-changelog-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.pending = self.root / "changelog.d"
        self.pending.mkdir()
        (self.pending / "README.md").write_text("# Not an entry\n", encoding="utf-8")
        self.log = self.root / "CHANGELOG.md"
        self.log.write_bytes(BASE.encode("utf-8"))

    def add(self, name, text):
        (self.pending / name).write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))

    def run_script(self, *args, code=0):
        r = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root), *args], capture_output=True,
                           text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def names(self):
        return sorted(p.name for p in self.pending.iterdir())

    def text(self):
        return self.log.read_bytes().decode("utf-8")

    def only_inserted(self):
        """The assembled file is the old one with lines inserted: nothing removed nor changed."""
        ops = difflib.SequenceMatcher(None, BASE.split("\n"), self.text().split("\n"), autojunk=False).get_opcodes()
        self.assertEqual({o[0] for o in ops} - {"equal", "insert"}, set(), self.text())

    def test_empty_folder(self):
        for _ in range(2):
            self.assertIn("nothing to assemble", self.run_script())
            self.assertEqual(self.text(), BASE)
        self.assertEqual(self.names(), ["README.md"])
        shutil.rmtree(self.pending)  # no folder at all: the same
        self.assertIn("nothing to assemble", self.run_script())

    def test_several_entries(self):
        # written in another order than their names: the name decides, never the date of the file
        self.add("20260302-1000-newer.added.md", "- Newer addition,\n  continued.\n- Its second entry.\n")
        self.add("20260301-0900-older.added.md", "- Older addition.\r\n")
        self.add("20260303-0900-b.security.md", "- A security note.\n")
        self.add("20260303-0900-a.changed.md", "- A change.")
        self.assertIn("5 entries added, 4 file(s) deleted", self.run_script())
        self.assertEqual(self.names(), ["README.md"])
        self.only_inserted()
        expected = BASE.replace(
            "## [Unreleased]\n\n",
            "## [Unreleased]\n\n### Changed\n\n- A change.\n\n### Security\n\n- A security note.\n\n").replace(
            "### Added\n\n- Old addition,",
            "### Added\n\n- Newer addition,\n  continued.\n- Its second entry.\n- Older addition.\n- Old addition,")
        self.assertEqual(self.text(), expected)

    def test_empty_section_and_unreleased(self):
        for before, after in (
                ("## [Unreleased]\n\n## [0.1.0]\n", "## [Unreleased]\n\n### Fixed\n\n- A fix.\n\n## [0.1.0]\n"),
                ("## [Unreleased]\n\n### Fixed\n\n## [0.1.0]\n", "## [Unreleased]\n\n### Fixed\n\n- A fix.\n\n## [0.1.0]\n"),
                ("## [Unreleased]\n", "## [Unreleased]\n\n### Fixed\n\n- A fix.\n")):
            self.log.write_bytes(before.encode("utf-8"))
            self.add("20260301-0900-x.fixed.md", "- A fix.\n")
            self.run_script()
            self.assertEqual(self.text(), after)

    def test_run_again_does_not_duplicate(self):
        files = {"20260301-0900-a.added.md": "- Addition,\n  continued.\n", "20260301-0900-b.removed.md": "- Removal.\n"}
        for name, text in files.items():
            self.add(name, text)
        self.run_script()
        done = self.text()
        self.assertIn("nothing to assemble", self.run_script())
        self.assertEqual(self.text(), done)
        # a run cut after the write and before the deletions: the files are still there
        for name, text in files.items():
            self.add(name, text)
        self.assertIn("0 entries added, 2 file(s) deleted", self.run_script())
        self.assertEqual(self.text(), done)
        self.assertEqual(self.names(), ["README.md"])
        # the start of an entry already there is another entry
        self.add("20260302-0900-c.added.md", "- Addition,\n")
        self.assertIn("1 entry added", self.run_script())

    def test_malformed_changes_nothing(self):
        cases = {
            "notes.md": "- Text.\n",
            "20260301-0900-x.md": "- No category.\n",
            "20260301-0900-x.improved.md": "- Unknown category.\n",
            "20260301-0900-Upper.added.md": "- Upper case.\n",
            "20260301-0900-x.added.txt": "- Not markdown.\n",
            "20260301-0900-empty.added.md": "",
            "20260301-0900-prose.added.md": "Text without a dash.\n",
            "20260301-0900-heading.added.md": "- Text.\n### Added\n",
            "20260301-0900-blank.added.md": "- One.\n\n- Two.\n",
            "20260301-0900-dash.added.md": "- \n",
            "20260301-0900-bom.added.md": "\ufeff- Text.\n",
            "20260301-0900-latin.added.md": "- é\n".encode("latin-1"),
        }
        self.add("20260101-0000-good.added.md", "- A good one.\n")
        for name, text in cases.items():
            with self.subTest(name):
                self.add(name, text)
                before = self.names()
                for args in ((), ("--check",)):
                    out = self.run_script(*args, code=1)
                    self.assertIn(name, out)
                    self.assertIn("nothing changed", out)
                self.assertEqual(self.names(), before)
                self.assertEqual(self.text(), BASE)
                (self.pending / name).unlink()
        self.assertIn("1 pending file(s), all valid", self.run_script("--check"))
        self.assertEqual(self.text(), BASE)

    def test_no_unreleased_section(self):
        self.log.write_bytes(b"# Changelog\n")
        self.add("20260301-0900-x.added.md", "- Text.\n")
        self.assertIn("[Unreleased]", self.run_script(code=1))
        self.assertEqual(self.text(), "# Changelog\n")
        self.assertEqual(len(self.names()), 2)


class Repository(unittest.TestCase):
    def test_pending_entries_are_valid(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((SRC / "changelog.d" / "README.md").is_file())


if __name__ == "__main__":
    unittest.main()
