"""maestro update: pull, install.sh, restart of the desk and events, Producer prompt, CHANGELOG lines.

A copy of the engine is committed in a temporary "upstream" repository, cloned, installed in a temporary HOME
(stubs for systemctl, loginctl and claude first on PATH, as in test_install), then upstream moves on and
`maestro update` runs from the clone. Nothing touches the real user or the network.
Run: python3 -m unittest tests.test_update
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.test_install import STUB

SRC = Path(__file__).resolve().parent.parent
LINUX = sys.platform.startswith("linux") and shutil.which("bash") is not None and shutil.which("git") is not None
NEW_PROMPT_LINE = "Update test: a new paragraph of the Producer prompt."
NEW_CHANGELOG_LINE = "- Update test: a new user-visible change."


@unittest.skipUnless(LINUX, "Linux + bash + git required")
class Update(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-update-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        self.home.mkdir()
        stubs = self.tmp / "stubs"
        stubs.mkdir()
        self.log = self.tmp / "calls.log"
        for name in ("systemctl", "loginctl", "claude"):
            p = stubs / name
            p.write_text(STUB)
            p.chmod(0o755)
        venv = self.home / "dispatch/.venv/bin"
        venv.mkdir(parents=True)
        (venv / "python").symlink_to(sys.executable)
        self.env = {**os.environ, "HOME": str(self.home), "PATH": f"{stubs}:{os.environ['PATH']}",
                    "STUB_LOG": str(self.log), "STUB_DIR": str(stubs), "MAESTRO_UNIT_ETC": str(self.tmp / "etc"),
                    "GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
                    "GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
                    "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
        self.env.pop("MAESTRO_INSTANCE", None)
        self.up = self.tmp / "upstream"
        shutil.copytree(SRC, self.up, ignore=shutil.ignore_patterns(".git", "__pycache__", "tests"))
        self.git(self.up, "init", "-q", "-b", "main")
        self.git(self.up, "add", "-A")
        self.git(self.up, "commit", "-q", "-m", "v1")
        self.git(self.up, "tag", "v0.0.1")
        self.clone = self.tmp / "clone"
        self.git(self.tmp, "clone", "-q", str(self.up), str(self.clone))
        self.sh(["bash", str(self.clone / "install.sh"), "--no-venv", "--sandbox", "off"])
        self.claude_md = self.home / "maestro" / "CLAUDE.md"
        self.prompt_before = self.claude_md.read_text(encoding="utf-8")

    def git(self, cwd, *args):
        r = subprocess.run(["git", *args], cwd=cwd, env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def sh(self, cmd, code=0):
        r = subprocess.run(cmd, cwd=self.tmp, env=self.env, capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL)
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, code, out)
        return out

    def update(self, *args, code=0):
        return self.sh([sys.executable, str(self.clone / "bin" / "maestro"), "update", *args, "--", "--no-venv"],
                       code=code)

    def upstream_change(self):
        with open(self.up / "prompts" / "producer.md", "a", encoding="utf-8") as f:
            f.write(f"\n{NEW_PROMPT_LINE}\n")
        with open(self.up / "dispatch" / "server.py", "a", encoding="utf-8") as f:
            f.write("\n# update test\n")
        cl = self.up / "CHANGELOG.md"
        t = cl.read_text(encoding="utf-8")
        cl.write_text(t.replace("## [Unreleased]\n", f"## [Unreleased]\n\n{NEW_CHANGELOG_LINE}\n", 1), encoding="utf-8")
        self.git(self.up, "commit", "-q", "-am", "v2")

    def commit_up(self, msg):
        self.git(self.up, "add", "-A")
        self.git(self.up, "commit", "-q", "-m", msg)

    def release_up(self):
        r = subprocess.run([sys.executable, str(self.up / "tools" / "changelog.py")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.commit_up("release")

    def test_changelog_pending_entries(self):
        """maestro update lists the entries of changelog.d/, and a release does not list them a second time."""
        def listed():
            out = self.update("--check")
            return out.split("New in the CHANGELOG since your version:", 1)[1] if "New in the CHANGELOG" in out else ""

        pending = self.up / "changelog.d"
        (pending / "20990101-0000-seen.added.md").write_text("- Entry already installed.\n", encoding="utf-8")
        with open(pending / "README.md", "a", encoding="utf-8") as f:
            f.write("\n- Not an entry.\n")
        self.commit_up("entry")
        out = listed()
        self.assertIn("- Entry already installed.", out)
        self.assertNotIn("Not an entry", out)
        self.update("--no-restart")
        # installed before the release: only what is new since
        (pending / "20990102-0000-new.fixed.md").write_text("- Entry new in the release.\n", encoding="utf-8")
        self.commit_up("second entry")
        self.release_up()  # the second entry is added and assembled within the range
        self.assertFalse(list(pending.glob("2*.md")))
        out = listed()
        self.assertNotIn("Entry already installed", out)
        self.assertEqual(out.count("- Entry new in the release."), 1, out)

    def systemctl_calls(self):
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        return [ln for ln in lines if ln.startswith("systemctl ")]

    def engine_record(self):
        p = self.home / ".dispatch" / "engine.json"
        self.assertEqual(p.stat().st_mode & 0o777, 0o600)
        return json.loads(p.read_text(encoding="utf-8"))

    def test_engine_record(self):
        """maestro engine --install records the installed version for the desk's update indicator (docs/update-check.md)."""
        rec = self.engine_record()
        self.assertEqual(rec["commit"], self.git(self.clone, "rev-parse", "HEAD").strip())
        self.assertEqual(rec["describe"], "v0.0.1")
        self.assertEqual(rec["branch"], "main")
        self.assertNotIn("repo", rec)  # upstream is a local path, not github.com: the desk makes no request
        self.upstream_change()
        self.update()
        self.assertEqual(self.engine_record()["commit"], self.git(self.up, "rev-parse", "HEAD").strip())
        # remote on github.com: owner/name recorded (no network: only the URL is read)
        self.git(self.clone, "remote", "set-url", "origin", "git@github.com:owner/maestrodesk.git")
        self.sh([sys.executable, str(self.clone / "bin" / "maestro"), "engine", "--install"])
        self.assertEqual(self.engine_record()["repo"], "owner/maestrodesk")
        # system mode: the service user reads a clone owned by another account (git "dubious ownership")
        other = {**self.env, "GIT_TEST_ASSUME_DIFFERENT_OWNER": "1"}
        plain = subprocess.run(["git", "-C", str(self.clone), "status", "--short"], cwd=self.tmp, env=other, capture_output=True, text=True)
        if plain.returncode == 0:
            return  # git without the GIT_TEST_ASSUME_DIFFERENT_OWNER hook: nothing to simulate
        (self.home / ".dispatch" / "engine.json").unlink()
        r = subprocess.run([sys.executable, str(self.clone / "bin" / "maestro"), "engine", "--install"], cwd=self.tmp, env=other,
                           capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.engine_record()["commit"], self.git(self.up, "rev-parse", "HEAD").strip())

    def test_update_flow(self):
        out = self.update("--check")
        self.assertIn("0 new commit(s)", out)
        self.upstream_change()
        out = self.update("--check")
        self.assertIn("1 new commit(s)", out)
        self.assertIn(NEW_CHANGELOG_LINE, out)
        self.assertNotIn(NEW_PROMPT_LINE, (self.home / "dispatch/prompts/producer.md").read_text(encoding="utf-8"))

        self.log.write_text("")
        out = self.update()
        self.assertIn(NEW_CHANGELOG_LINE, out)
        self.assertIn("Reconnect the MCP server", out)
        self.assertIn("differs from the generated one", out)
        self.assertIn(f"+{NEW_PROMPT_LINE}", out)
        # install.sh ran with the new code; the Producer's prompt is left alone without consent
        self.assertIn(NEW_PROMPT_LINE, (self.home / "dispatch/prompts/producer.md").read_text(encoding="utf-8"))
        self.assertEqual(self.claude_md.read_text(encoding="utf-8"), self.prompt_before)
        calls = self.systemctl_calls()
        self.assertIn("systemctl --user try-restart maestro-web maestro-events", calls)
        self.assertLess(calls.index("systemctl --user reset-failed maestro-web maestro-events"),
                        calls.index("systemctl --user try-restart maestro-web maestro-events"))
        for c in calls:  # never a restart / stop of the Producer's own unit
            words = c.split()
            if any(w in words for w in ("restart", "try-restart", "stop", "reload-or-restart")):
                self.assertFalse({"maestro", "maestro.service"} & set(words), c)
        self.assertEqual(self.git(self.clone, "rev-parse", "HEAD"), self.git(self.up, "rev-parse", "HEAD"))

        out = self.update("--regen-prompt")
        self.assertIn("already up to date", out)
        self.assertIn(NEW_PROMPT_LINE, self.claude_md.read_text(encoding="utf-8"))
        backups = list(self.claude_md.parent.glob("CLAUDE.md.bak-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), self.prompt_before)
        self.assertIn("Producer prompt: up to date", self.update())

    def test_no_restart_and_refusals(self):
        self.upstream_change()
        self.log.write_text("")
        out = self.update("--no-restart")
        self.assertIn("not restarted (--no-restart)", out)
        self.assertFalse([c for c in self.systemctl_calls() if any("restart" in w for w in c.split())])
        with open(self.clone / "README.md", "a", encoding="utf-8") as f:
            f.write("local edit\n")
        self.assertIn("local changes", self.update(code=1))

    def test_cut_then_resumed(self):
        """Installation cut before its end: the next `maestro update` takes it up again, although git has nothing new."""
        mark = self.home / ".dispatch/update-pending.json"
        v1 = self.git(self.clone, "rev-parse", "HEAD").strip()
        self.upstream_change()
        real = (self.up / "install.sh").read_text(encoding="utf-8")
        (self.up / "install.sh").write_text("#!/usr/bin/env bash\nexit 3\n", encoding="utf-8")  # cut before any copy
        self.git(self.up, "commit", "-q", "-am", "v2 cut")
        self.assertIn("install.sh failed (exit 3)", self.update(code=1))
        self.assertEqual(json.loads(mark.read_text(encoding="utf-8"))["from"], v1)
        self.assertEqual(mark.stat().st_mode & 0o777, 0o600)
        self.assertIn("did not reach its end", self.update("--check"))
        # the cause goes away without a new commit
        self.git(self.clone, "update-index", "--assume-unchanged", "install.sh")
        (self.clone / "install.sh").write_text(real, encoding="utf-8")
        self.log.write_text("")
        out = self.update()
        self.assertNotIn("already up to date", out)
        self.assertIn("resumed", out)
        self.assertIn(NEW_CHANGELOG_LINE, out)  # since the version before the update that was cut
        self.assertIn("Reconnect the MCP server", out)
        self.assertIn(NEW_PROMPT_LINE, (self.home / "dispatch/prompts/producer.md").read_text(encoding="utf-8"))
        self.assertIn("systemctl --user try-restart maestro-web maestro-events", self.systemctl_calls())
        self.assertFalse(mark.exists())
        self.assertIn("already up to date", self.update())
        # unreadable mark: resumed too; a pull that fails leaves no mark of its own
        mark.write_text("{", encoding="utf-8")
        self.assertIn("resumed", self.update())
        self.assertFalse(mark.exists())
        self.git(self.clone, "commit", "-q", "--allow-empty", "-m", "local")
        self.git(self.up, "commit", "-q", "--allow-empty", "-m", "v3")
        self.assertIn("pull --ff-only failed", self.update(code=1))
        self.assertFalse(mark.exists())


if __name__ == "__main__":
    unittest.main()
