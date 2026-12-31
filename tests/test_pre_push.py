"""Hook tools/git-hooks/pre-push (CONTRIBUTING.md, "Before every push"): a branch leaves only when the quick suite is green
on the exact commit. Throwaway repositories whose tests/run.sh is a fake. Run: python3 -m unittest tests.test_pre_push"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "tools/git-hooks/pre-push"
FAKE = """[ "$1" = rapide ] || exit 2
echo run >>"$COUNT"
if [ -f red ]; then echo "FAIL: test_x (tests.test_x)"; echo "FAILED: test_x"; exit 1; fi
echo "Total: 1 module(s)"
"""


class PrePush(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="pre-push-")
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.repo, self.count = self.d / "repo", self.d / "count"
        (self.d / "t").mkdir()
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "COUNT": str(self.count),
                    "TMPDIR": str(self.d / "t"), "HOME": str(self.d), "GIT_CONFIG_NOSYSTEM": "1"}
        subprocess.run(["git", "init", "-q", "--bare", str(self.d / "far")], check=True, env=self.env)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True, env=self.env)
        self.git("remote", "add", "origin", str(self.d / "far"))
        (self.repo / ".git/hooks").mkdir(exist_ok=True)
        shutil.copy(HOOK, self.repo / ".git/hooks/pre-push")
        (self.repo / ".git/hooks/pre-push").chmod(0o755)
        (self.repo / "tests").mkdir()
        (self.repo / "tests/run.sh").write_text(FAKE, encoding="utf-8")
        self.commit("one")

    def git(self, *a, ok=True, cwd=None):
        r = subprocess.run(["git", "-c", "user.name=alice", "-c", "user.email=alice@example.com", *a], cwd=cwd or self.repo,
                           env=self.env, capture_output=True, text=True)
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", msg)

    def runs(self):
        return len(self.count.read_text().splitlines()) if self.count.exists() else 0

    def far(self):
        return self.git("ls-remote", "origin").stdout

    def test_green_goes_and_is_tested_once(self):
        self.git("push", "origin", "HEAD:topic")
        self.assertIn("refs/heads/topic", self.far())
        self.git("push", "origin", "HEAD:main")  # same files
        self.commit("same files, other commit")
        self.git("push", "origin", "HEAD:main")
        self.assertEqual(self.runs(), 1)
        self.assertEqual(list((self.d / "t").iterdir()), [])

    def test_red_is_refused(self):
        (self.repo / "red").touch()
        self.commit("red")
        r = self.git("push", "origin", "HEAD:topic", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("FAILED: test_x", r.stderr)
        self.assertIn("REFUSED", r.stderr)
        self.assertEqual((self.far(), list((self.d / "t").iterdir())), ("", []))
        self.git("push", "origin", "HEAD:topic", ok=False)
        self.assertEqual(self.runs(), 2)  # a red is never remembered

    def test_the_commit_is_tested_not_the_folder(self):
        (self.repo / "red").touch()
        self.commit("red")
        (self.repo / "red").unlink()  # repaired on disk, not committed
        self.assertNotEqual(self.git("push", "origin", "HEAD:topic", ok=False).returncode, 0)

    def test_from_a_worktree(self):
        wt = self.d / "wt"
        self.git("worktree", "add", "-q", "-b", "topic", str(wt))
        (wt / "red").touch()
        self.git("add", "-A", cwd=wt)
        self.git("commit", "-qm", "red", cwd=wt)
        self.assertNotEqual(self.git("push", "origin", "HEAD", ok=False, cwd=wt).returncode, 0)
        self.git("rm", "-q", "red", cwd=wt)
        self.git("commit", "-qm", "green", cwd=wt)
        self.git("push", "origin", "HEAD", cwd=wt)
        self.assertIn("refs/heads/topic", self.far())

    def test_deletion_and_tag_are_not_tested(self):
        self.git("push", "origin", "HEAD:topic")
        (self.repo / "red").touch()
        self.commit("red")
        self.git("tag", "v1")
        self.git("push", "origin", "v1")
        self.git("push", "origin", "--delete", "topic")
        self.assertEqual(self.runs(), 1)


if __name__ == "__main__":
    unittest.main()
