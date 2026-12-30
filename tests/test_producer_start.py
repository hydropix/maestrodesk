"""dispatch/producer_start.py: a first session without --continue, never instead of a conversation that exists, and not
before the login and the trust of the folder. `claude` is a fake; --run goes through a real tmux, like the service.
Run: python3 -m unittest tests.test_producer_start
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent
SCRIPT = SRC / "dispatch" / "producer_start.py"
spec = importlib.util.spec_from_file_location("producer_start", SCRIPT)
ps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ps)

FAKE = """#!/bin/sh
if [ "$1 $2" = "auth status" ]; then /bin/cat "$HOME/auth"; exit 1; fi
echo "$*" >> "$HOME/calls"
if [ "$1" = --continue ]; then cat "$HOME/says"; exit "$(cat "$HOME/code")"; fi
"""


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux required")
class ProducerStart(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="test-start-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        (self.home / "maestro").mkdir()
        self.bin = self.home / "bin"
        self.bin.mkdir()
        (self.bin / "claude").write_text(FAKE)
        (self.bin / "claude").chmod(0o755)
        (self.home / "auth").write_text('{"loggedIn": false}')
        self.env = {"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin"}

    def state(self, **kw):
        (self.home / ".claude.json").write_text(json.dumps(kw))

    def conversation(self):
        d = self.home / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.home / "maestro"))
        d.mkdir(parents=True, exist_ok=True)
        (d / "abc.jsonl").write_text('{"type": "user"}\n')

    def test_waits_for_login_then_trust(self):
        needs = lambda **env: ps.needs(self.home, {**self.env, **env})
        self.assertEqual(needs(), "login")
        creds = self.home / ".claude/.credentials.json"
        creds.parent.mkdir()
        creds.write_text('{"mcpOAuth": {}}')  # what a logout leaves
        self.assertEqual(needs(), "login")
        self.assertEqual(needs(ANTHROPIC_API_KEY="k"), "trust")
        creds.write_text('{"claudeAiOauth": {}}')
        self.assertEqual(needs(), "trust")
        folder = str(self.home / "maestro")
        self.state(projects={folder: {"hasTrustDialogAccepted": False}})
        self.assertEqual(needs(), "trust")
        self.state(projects={folder: {"hasTrustDialogAccepted": True}})
        self.assertEqual(needs(), "")
        self.state(projects={str(self.home): {"hasTrustDialogAccepted": True}, folder: {"hasTrustDialogAccepted": False}})
        self.assertEqual(needs(), "")  # parent folder trusted

    def test_never_blocks_on_a_doubt(self):
        needs = lambda **env: ps.needs(self.home, {**self.env, **env})
        (self.home / "auth").write_text("error: unknown command")  # older Claude Code: no clear "no"
        self.assertEqual(needs(), "trust")
        self.state(projects={str(self.home / "maestro"): {"trustedSince": 1}})  # stored under another name
        self.assertEqual(needs(), "")
        (self.home / "auth").write_text('{"loggedIn": false}')
        self.assertEqual(needs(), "login")
        self.conversation()  # an installation in use: as before
        self.assertEqual(needs(), "")
        self.assertEqual(ps.needs(self.home, {**self.env, "PATH": "/nonexistent"}), "")

    def test_home_behind_a_link(self):
        link = Path(str(self.home) + "-link")
        link.symlink_to(self.home)
        self.addCleanup(link.unlink)
        self.assertEqual(ps.needs(link, self.env), "login")
        self.conversation()  # filed by Claude Code under the real path
        self.assertEqual(ps.needs(link, self.env), "")

    def test_claude_missing(self):
        env = {**self.env, "PATH": "/nonexistent"}
        self.assertEqual(ps.needs(self.home, env), "claude")
        local = self.home / ".local/bin"
        local.mkdir(parents=True)
        shutil.copy2(self.bin / "claude", local / "claude")  # just installed, not on PATH yet
        self.assertEqual(ps.needs(self.home, env), "login")

    def test_check_exit_code(self):
        r = subprocess.run([sys.executable, str(SCRIPT), "--check"], env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, ps.WAIT, r.stderr)
        self.assertIn("/login", r.stdout)
        self.conversation()
        self.assertEqual(subprocess.run([sys.executable, str(SCRIPT), "--check"], env=self.env).returncode, 0)

    def start(self, says, code):
        """--run in a tmux of its own; returns the calls of claude."""
        (self.home / "says").write_text(says + "\n")
        (self.home / "code").write_text(str(code))
        (self.home / "calls").unlink(missing_ok=True)
        env = {**self.env, "TMUX_TMPDIR": str(self.home), "LC_ALL": "C.UTF-8"}
        subprocess.run(["tmux", "-L", "t", "new-session", "-d", "-x", "120", "-y", "30",
                        f"'{sys.executable}' '{SCRIPT}' --run --model m; touch '{self.home}/done'"], env=env, check=True, timeout=20)
        end = time.time() + 20
        while not (self.home / "done").exists():
            self.assertLess(time.time(), end, "--run did not end")
            time.sleep(0.05)
        (self.home / "done").unlink()
        return (self.home / "calls").read_text().splitlines()

    @unittest.skipUnless(shutil.which("tmux"), "tmux required")
    def test_run(self):
        both = ["--continue --model m", "--model m"]
        self.assertEqual(self.start(ps.NOTHING, 1), both)
        self.conversation()  # a file without a conversation inside: Claude Code decides
        self.assertEqual(self.start(ps.NOTHING, 1), both)
        # A Producer that has a conversation is never replaced by a new one
        self.assertEqual(self.start("API error", 1), both[:1])
        self.assertEqual(self.start(f"{ps.NOTHING}\nthen a crash", 1), both[:1])
        self.assertEqual(self.start("bye", 0), both[:1])


if __name__ == "__main__":
    unittest.main()
