"""Common setup of the deploy.sh tests (tests/test_deploy_*.py).
Temporary git repository (copy of the tracked files + local bare origin, no network) and temporary
installation (DEPLOY_ROOT): nothing touches the real installation or ~/deploy-backup.
Import checks: dispatch venv (~/dispatch/.venv, read only); tests skipped if missing.
"""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent
DEPLOY = SRC / "deploy.sh"
VENV_PY = Path.home() / "dispatch" / ".venv" / "bin" / "python"
GIT_ENV = {"GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
# Commits dated two days ago: the first one is the limit under which an installed file is "legacy", and a clock set back
# (WSL) makes a file just written older than a commit just made. Between the legacy files (30 days) and the recent ones.
GIT_ENV["GIT_AUTHOR_DATE"] = GIT_ENV["GIT_COMMITTER_DATE"] = f"@{int(time.time()) - 2 * 86400} +0000"


def tracked():
    """Files of the deployed folders, listed without git: git run from WSL on a clone of the Windows disk raises a
    Windows notification (docs/pitfalls.md). Left out: what .gitignore ignores."""
    out = [".gitattributes"]
    for top in ("web", "dispatch", "prompts", "i18n", "voice", "maestro", "modules", "units", "bin"):
        for p in (SRC / top).rglob("*"):
            if p.is_file() and not {"__pycache__", ".venv"} & set(p.parts) and p.suffix not in (".pyc", ".log") \
                    and p.name != ".env":
                out.append(p.relative_to(SRC).as_posix())
    return sorted(out)


SAMPLE = "web/sample.json"  # JSON of the web group added to the fixture repo (web/lieux.json left the engine in lot 2)


def web_count():
    """Files of the web group (web/*.py, web/*.json, web/static/*): the count follows the repository (new module =
        +1), + SAMPLE."""
    return 1 + sum(1 for f in tracked() if f.startswith("web/static/") or (f.count("/") == 1 and f.startswith("web/") and f.endswith((".py", ".json"))))


def modules_count():
    """Files of the modules group (modules/<id>/<file> and modules/<id>/static/<file>)."""
    return sum(1 for f in tracked() if f.startswith("modules/")
               and (f.count("/") == 2 or (f.count("/") == 3 and f.split("/")[2] == "static")))


def dispatch_count():
    """Files of the dispatch group (except config.example.json, never deployed)."""
    return sum(1 for f in tracked() if (f.startswith("dispatch/") and not f.endswith(".json"))
               or (f.startswith("prompts/") and f.endswith(".md") and f.count("/") <= 2)
               or (f.startswith("i18n/") and f.endswith(".json") and f.count("/") == 1))


@unittest.skipUnless(VENV_PY.exists(), "venv de dispatch absent")
class DeployCase(unittest.TestCase):
    """Base of the deploy tests: no test of its own."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-deploy-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo, self.root, self.etc = self.tmp / "repo", self.tmp / "root", self.tmp / "etc"
        self.root.mkdir()
        self.etc.mkdir()
        origin = self.tmp / "origin.git"
        self.git("init", "-q", "--bare", "-b", "main", str(origin), cwd=self.tmp)
        self.git("init", "-q", "-b", "main", str(self.repo), cwd=self.tmp)
        for f in tracked():
            (self.repo / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SRC / f, self.repo / f)
        (self.repo / SAMPLE).write_text('{"_doc": "sample"}' + "\n", encoding="utf-8")
        self.git("remote", "add", "origin", str(origin))
        self.commit("départ")

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env={**os.environ, **GIT_ENV},
                              capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, msg, push=True):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)
        if push:
            self.git("push", "-q", "origin", "main")
        return self.git("rev-parse", "--short", "HEAD")

    def run_deploy(self, *args, **env):
        e = {**os.environ, **GIT_ENV, "DEPLOY_ROOT": str(self.root), "DEPLOY_REPO": str(self.repo),
             "DEPLOY_ETC": str(self.etc), "DEPLOY_PYTHON": str(VENV_PY),
             "DEPLOY_STATE_URL": "http://127.0.0.1:9/api/state", "DEPLOY_RESTART_WEB": "false",
             "DEPLOY_USER_SYSTEMCTL": "true", "DEPLOY_WAIT": "5", **env}
        r = subprocess.run([str(DEPLOY), *args], cwd=self.tmp, env=e, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout + r.stderr

    def ok(self, *args, **env):
        code, out = self.run_deploy(*args, **env)
        self.assertEqual(code, 0, out)
        return out

    def refused(self, *args, **env):
        code, out = self.run_deploy(*args, **env)
        self.assertNotEqual(code, 0, out)
        self.assertIn("Refused", out)
        return out

    def installed(self):
        return sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*")
                      if p.is_file() and "deploy-backup" not in p.parts and ".dispatch" not in p.parts and p.name != ".deployed.json")

    def state(self):
        return json.loads((self.root / ".deployed.json").read_text(encoding="utf-8"))

    def edit(self, rel, text):
        (self.repo / rel).write_text(text, encoding="utf-8")
