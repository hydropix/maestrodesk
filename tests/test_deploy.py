"""deploy.sh: repository -> installation deployment (docs/deploy.md).
Temporary git repository (copy of the tracked files + local bare origin, no network) and temporary
installation (DEPLOY_ROOT): nothing touches the real installation or ~/deploy-backup.
Import checks: dispatch venv (~/dispatch/.venv, read only); tests skipped if missing.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_deploy
"""
import http.server
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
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
class Deploy(unittest.TestCase):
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

    # ---------- tools ----------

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

    # ---------- tests ----------

    def test_status(self):
        out = self.ok("status")
        self.assertIn(f"web: 0 identical, 0 different, {web_count()} missing", out)
        self.assertIn(f"dispatch: 0 identical, 0 different, {dispatch_count()} missing", out)
        self.assertNotIn("config.example.json", out)
        self.assertIn("To be done by the Director", out)
        self.assertIn("missing: rendered/producer/CLAUDE.md", out)
        # no instance overlay: never suggest regenerating over the Director's prompt
        self.assertIn("producer.md missing, do not regenerate", out)
        self.ok("web")
        out = self.ok("status")
        self.assertIn(f"web: {web_count()} identical, 0 different, 0 missing — last deployment", out)
        # old version of main / outside main
        old = (self.repo / SAMPLE).read_text(encoding="utf-8")
        self.edit(SAMPLE, old.replace("{", "{ ", 1))
        h = self.commit("lieux")
        out = self.ok("status")
        self.assertIn("different: web/sample.json: old version of main", out)
        (self.root / "web/answered.py").write_text("# branche\n", encoding="utf-8")
        (self.root / "web/extra.py").write_text("", encoding="utf-8")
        out = self.ok("status")
        self.assertIn("different: web/answered.py: NOT RECOGNISED", out)
        self.assertIn("NOT RECOGNISED (unmerged branch, file added by hand?)", out)
        self.assertIn("\n  web/extra.py\n", out)
        self.assertIn(f"origin/main {h}", out)

    def test_refus_hors_main(self):
        self.git("checkout", "-q", "-b", "autre")
        out = self.refused("web")
        self.assertIn('"autre"', out)
        self.assertIn("--force-branch", out)
        self.git("checkout", "-q", "main")
        self.edit(SAMPLE, "{}\n")
        self.assertIn("uncommitted changes", self.refused("web"))
        self.commit("local", push=False)
        self.assertIn("≠ origin/main", self.refused("web"))
        self.assertEqual(self.installed(), [])
        self.assertFalse((self.root / ".deployed.json").exists())
        self.ok("web", "--force-branch")
        self.assertEqual(self.state()["web"]["branche"], "main")
        # branch behind origin/main: would restore old versions, even with --force-branch
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "-b", "vieille", "HEAD~1")
        self.assertIn("does not include origin/main", self.refused("web", "--force-branch"))

    def test_refus_fichier_hors_main(self):
        self.ok("web")
        (self.root / "web/answered.py").write_text("# travail d'une autre tâche\n", encoding="utf-8")
        self.edit("web/answered.py", (self.repo / "web/answered.py").read_text(encoding="utf-8") + "\n# suite\n")
        self.commit("answered")
        out = self.refused("web")
        self.assertIn("web/answered.py", out)
        self.assertIn("risk of overwriting the work of another task", out)
        self.assertEqual((self.root / "web/answered.py").read_text(encoding="utf-8"), "# travail d'une autre tâche\n")
        self.ok("web", "--ecraser")
        self.assertEqual((self.root / "web/answered.py").read_bytes(), (self.repo / "web/answered.py").read_bytes())
        # old version of main: replaced without --ecraser
        self.edit("web/answered.py", (self.repo / "web/answered.py").read_text(encoding="utf-8") + "# encore\n")
        self.commit("answered 2")
        self.ok("web")

    def old(self, rel, days=30):
        """Installed file dated before the repository's first commit (previous installation)."""
        t = (self.root / rel).stat().st_mtime - days * 86400
        os.utime(self.root / rel, (t, t))

    def test_heritage_ancienne_installation(self):
        """Files of a previous installation (other repository, separate history): "legacy", not "OFF MAIN";
        replaced without --ecraser, listed apart in status; --ecarter moves the unknown ones into the backup."""
        self.ok("web")
        (self.root / "web/answered.py").write_text("# ancienne installation\n", encoding="utf-8")
        self.old("web/answered.py")
        (self.root / "web/vieux_module.py").write_text("X = 1\n", encoding="utf-8")
        self.old("web/vieux_module.py")
        (self.root / "web/recent.py").write_text("Y = 2\n", encoding="utf-8")
        log = self.root / ".dispatch" / "deploys.jsonl"
        with log.open("a", encoding="utf-8") as fh:  # recorded by the previous installation's deploy.sh
            fh.write(json.dumps({"at": "2020-01-01T10:00:00+01:00", "commit": "abc1234", "branche": "master",
                                 "fichiers": ["web/answered.py"]}) + "\n")
        out = self.ok("status")
        self.assertIn("different: web/answered.py: legacy (previous installation", out)
        self.assertIn("last deployed from abc1234 (master) on 2020-01-01T10:00:00+01:00", out)
        self.assertNotIn("OFF MAIN", out)
        legacy, unknown = out.split("legacy (older than", 1)[1].split("NOT RECOGNISED (unmerged", 1)
        self.assertIn("web/vieux_module.py", legacy)
        self.assertNotIn("web/recent.py", legacy)
        self.assertIn("web/recent.py", unknown)
        out = self.ok("web")  # no --ecraser: the legacy version is backed up, then replaced
        self.assertIn("Legacy files of the previous installation, replaced (backed up): web/answered.py", out)
        self.assertEqual((self.root / "web/answered.py").read_bytes(), (self.repo / "web/answered.py").read_bytes())
        self.assertTrue((self.root / "web/vieux_module.py").exists())  # never removed without --ecarter
        # --ecarter: legacy files unknown to main go into the backup; the recent unknown one stays
        out = self.ok("web", "--ecarter", "--dry-run")
        self.assertIn("would set aside web/vieux_module.py", out)
        self.assertTrue((self.root / "web/vieux_module.py").exists())
        out = self.ok("web", "--ecarter")
        self.assertIn("set aside (legacy): web/vieux_module.py", out)
        self.assertFalse((self.root / "web/vieux_module.py").exists())
        self.assertTrue((self.root / "web/recent.py").exists())
        backup = max((self.root / "deploy-backup").glob("2*"))
        self.assertEqual((backup / "web/vieux_module.py").read_text(encoding="utf-8"), "X = 1\n")
        self.assertEqual(json.loads((backup / "DEPLOY-INFO.json").read_text(encoding="utf-8"))["ecartes"],
                         ["web/vieux_module.py"])
        self.assertEqual(json.loads(log.read_text(encoding="utf-8").splitlines()[-1])["ecartes"], ["web/vieux_module.py"])
        self.ok("rollback", backup.name)  # a rollback puts it back, with its date: still legacy
        self.assertEqual((self.root / "web/vieux_module.py").read_text(encoding="utf-8"), "X = 1\n")
        legacy = self.ok("status").split("legacy (older than", 1)[1].split("NOT RECOGNISED (unmerged", 1)[0]
        self.assertIn("web/vieux_module.py", legacy)

    def test_heritage_historique_separe(self):
        """A version known to the clone only from a branch with no common history with main (old repository
        fetched into the clone): legacy, replaced without --ecraser, even when recent."""
        self.ok("web")
        self.git("checkout", "-q", "--orphan", "ancien")
        self.git("rm", "-rq", "--cached", ".")
        (self.repo / "web/answered.py").write_text("# version de l'ancien dépôt\n", encoding="utf-8")
        self.git("add", "web/answered.py")
        self.git("commit", "-q", "-m", "ancien dépôt")
        self.git("checkout", "-q", "-f", "main")
        self.git("clean", "-qfd")
        (self.root / "web/answered.py").write_text("# version de l'ancien dépôt\n", encoding="utf-8")
        out = self.ok("status")
        self.assertIn("different: web/answered.py: legacy (previous installation; separate history, commit", out)
        self.edit("web/answered.py", (self.repo / "web/answered.py").read_text(encoding="utf-8") + "# suite\n")
        self.commit("answered")
        self.assertIn("Legacy files of the previous installation, replaced", self.ok("web"))

    def test_refus_version_d_une_branche(self):
        """A version from a branch of this repository not merged into main: still refused without --ecraser."""
        self.ok("web")
        self.git("checkout", "-q", "-b", "travail")
        self.edit("web/answered.py", (self.repo / "web/answered.py").read_text(encoding="utf-8") + "# branche\n")
        self.commit("travail", push=False)
        shutil.copyfile(self.repo / "web/answered.py", self.root / "web/answered.py")
        self.git("checkout", "-q", "main")
        self.assertIn("different: web/answered.py: OFF MAIN (version of another branch", self.ok("status"))
        self.edit("web/answered.py", (self.repo / "web/answered.py").read_text(encoding="utf-8") + "# main\n")
        self.commit("main")
        out = self.refused("web")
        self.assertIn("web/answered.py: OFF MAIN", out)
        self.assertIn("risk of overwriting the work of another task", out)
        self.ok("web", "--ecraser")

    def test_heritage_date_reglable(self):
        """DEPLOY_LEGACY_BEFORE moves the cutoff (old repository still deployed after the switch)."""
        self.ok("web")
        (self.root / "web/answered.py").write_text("# déployé depuis l'ancien dépôt\n", encoding="utf-8")
        self.assertIn("NOT RECOGNISED", self.ok("status"))
        self.edit("web/answered.py", (self.repo / "web/answered.py").read_text(encoding="utf-8") + "# suite\n")
        self.commit("answered")
        self.assertIn("risk of overwriting", self.refused("web"))
        out = self.ok("web", DEPLOY_LEGACY_BEFORE="tomorrow")
        self.assertIn("Legacy files of the previous installation, replaced", out)
        self.assertIn("date not understood", self.refused("status", DEPLOY_LEGACY_BEFORE="pas une date"))

    def test_branche_de_reference(self):
        """Reference branch = the remote's default branch (origin/HEAD), or DEPLOY_BRANCH; not only "main"."""
        self.git("branch", "-q", "-m", "main", "trunk")
        self.git("push", "-q", "origin", "trunk")
        self.git("remote", "set-head", "origin", "trunk")
        self.ok("web")
        self.assertEqual(self.state()["web"]["branche"], "trunk")
        self.assertIn("origin/trunk", self.ok("status"))
        self.git("checkout", "-q", "-b", "autre")
        self.assertIn("clean trunk = origin/trunk", self.refused("web"))
        self.git("checkout", "-q", "trunk")
        self.git("remote", "set-head", "origin", "-d")
        self.assertIn('clone on "trunk"', self.refused("web", DEPLOY_NO_FETCH="1"))
        self.assertIn("Already up to date", self.ok("web", DEPLOY_BRANCH="trunk"))

    def test_refus_sans_accord(self):
        out = self.refused("dispatch")
        self.assertIn("Director's agreement required", out)
        self.assertIn("Director's agreement required", self.refused("hook"))
        self.assertIn("--restart only applies to the web group", self.refused("voice", "--restart"))
        self.assertIn("unknown group", self.refused("maestro"))
        self.assertEqual(self.installed(), [])

    def test_controles_avant_copie(self):
        self.edit("web/answered.py", "def x(:\n")
        self.commit("cassé")
        out = self.refused("web")
        self.assertIn("py_compile failed", out)
        self.assertIn("nothing was copied", out)
        self.assertEqual(self.installed(), [])
        self.git("revert", "--no-edit", "HEAD")
        self.git("push", "-q", "origin", "main")
        # correct syntax, import failing (case of server.py:64 -> ImportError)
        core = (self.repo / "dispatch/core.py").read_text(encoding="utf-8")
        self.edit("dispatch/core.py", core + "\nraise RuntimeError('cassé à l import')\n")
        self.commit("core cassé")
        out = self.refused("dispatch", "--accord")
        self.assertIn("Import of dispatch failed", out)
        self.assertIn("cassé à l import", out)
        self.assertEqual(self.installed(), [])
        # the desk is tried with the installed dispatch (here absent: the repository's, broken) -> refused too
        out = self.refused("web")
        self.assertIn("Import of web/app.py failed", out)
        self.edit(SAMPLE, "{\n")
        self.edit("dispatch/core.py", core)
        self.commit("json cassé")
        self.assertIn("invalid JSON: web/sample.json", self.refused("web"))
        self.assertEqual(self.installed(), [])

    def test_static_files(self):
        (self.repo / "web/static/extra.js").write_text("// non servi\n", encoding="utf-8")
        self.commit("statique non listé")
        out = self.refused("web")
        self.assertIn("web/static/extra.js missing from STATIC_FILES", out)
        (self.repo / "web/static/extra.js").unlink()
        html = (self.repo / "web/static/index.html").read_text(encoding="utf-8")
        self.edit("web/static/index.html", html.replace("</head>", '<script src="/manque.js"></script></head>', 1))
        self.commit("référence absente")
        self.assertIn("index.html cites /manque.js, missing from STATIC_FILES", self.refused("web"))
        self.assertEqual(self.installed(), [])

    def test_copie_sauvegarde_rollback(self):
        backups = self.root / "deploy-backup"
        for i in range(12):
            (backups / f"20200101-0000{i:02d}").mkdir(parents=True)
        self.assertIn(f"would copy {web_count()} file(s)", self.ok("web", "--dry-run"))
        self.assertEqual(self.installed(), [])
        h1 = self.git("rev-parse", "--short", "HEAD")
        (self.root / ".dispatch").mkdir(exist_ok=True)
        (self.root / ".dispatch" / "producer-watch.json").write_text(json.dumps(
            {"files": {"maestro/.claude/hooks/open-loops.sh": "before", "maestro/CLAUDE.md": "other"}}))
        out = self.ok("web", "units", "dispatch", "hook", "voice", "--accord")
        self.assertIn("Reconnect dispatch", out)
        self.assertIn("systemctl --user restart maestro-events", out)
        self.assertIn("maestro-voice.service", out)
        mode = lambda rel: oct((self.root / rel).stat().st_mode & 0o777)
        self.assertEqual(mode("web/app.py"), "0o644")
        self.assertEqual(mode("dispatch/wait-any.sh"), "0o755")
        self.assertEqual(mode("maestro/.claude/hooks/open-loops.sh"), "0o755")
        ref = json.loads((self.root / ".dispatch" / "producer-watch.json").read_text())["files"]
        self.assertNotEqual(ref["maestro/.claude/hooks/open-loops.sh"], "before")  # deployed: no alert to come
        self.assertEqual(ref["maestro/CLAUDE.md"], "other")  # what this script did not write stays to be reported
        self.assertEqual(mode(".config/systemd/user/maestro-events.service"), "0o644")
        self.assertFalse((self.root / "dispatch/config.example.json").exists())
        self.assertFalse((self.root / "maestro/CLAUDE.md").exists())
        self.assertFalse((self.root / "maestro/.claude/settings.json").exists())
        self.assertEqual(list(self.etc.iterdir()), [])
        st = self.state()
        self.assertEqual(set(st), {"web", "units", "dispatch", "hook", "voice"})
        self.assertEqual(st["web"]["commit"], h1)
        self.assertEqual(len(st["web"]["fichiers"]), web_count())
        # second deployment: only the changed files, old version backed up
        old = (self.root / "web/app.py").read_bytes()
        self.edit("web/app.py", old.decode() + "\n# changement\n")
        (self.repo / "web/neuf.json").write_text("{}\n", encoding="utf-8")
        h2 = self.commit("app")
        out = self.ok("web")
        self.assertIn("Copied 2 file(s)", out)
        self.assertIn("maestro-web", out)
        st = self.state()
        self.assertEqual((st["web"]["commit"], sorted(st["web"]["fichiers"])), (h2, ["web/app.py", "web/neuf.json"]))
        self.assertEqual(st["dispatch"]["commit"], h1)
        b = backups / st["web"]["sauvegarde"]
        self.assertEqual((b / "web/app.py").read_bytes(), old)
        self.assertEqual(json.loads((b / "DEPLOY-INFO.json").read_text())["nouveaux"], ["web/neuf.json"])
        kept = sorted(p.name for p in backups.iterdir() if p.is_dir())
        self.assertEqual(len(kept), 10)
        self.assertIn(b.name, kept)
        self.assertIn("Already up to date", self.ok("web"))
        # rollback
        self.assertIn("would delete", self.ok("rollback", b.name, "--dry-run"))
        out = self.ok("rollback", b.name)
        self.assertIn("1 file(s), 1 deleted", out)
        self.assertEqual((self.root / "web/app.py").read_bytes(), old)
        self.assertEqual(mode("web/app.py"), "0o644")
        self.assertFalse((self.root / "web/neuf.json").exists())
        self.assertEqual(self.state()["web"]["commit"], f"retour {b.name}")
        # desk journal history: one line per deployment or rollback, in order
        log = [json.loads(l) for l in (self.root / ".dispatch/deploys.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([x["commit"] for x in log], [h1, h2, f"retour {b.name}"])
        self.assertEqual(set(log[0]["groupes"]), {"web", "units", "dispatch", "hook", "voice"})
        self.assertEqual((log[1]["groupes"], sorted(log[1]["fichiers"]), log[1]["sauvegarde"]), (["web"], ["web/app.py", "web/neuf.json"], b.name))
        self.assertEqual(log[2]["groupes"], ["web"])
        self.assertIn("old version of main", self.ok("status"))
        # dispatch rollback: agreement required
        self.edit("dispatch/wait-any.sh", (self.repo / "dispatch/wait-any.sh").read_text() + "# x\n")
        self.commit("wait")
        self.ok("dispatch", "--accord")
        b2 = self.state()["dispatch"]["sauvegarde"]
        self.assertIn("Director's agreement required", self.refused("rollback", b2))
        self.ok("rollback", b2, "--accord")
        self.assertEqual(mode("dispatch/wait-any.sh"), "0o755")

    def test_unites_rendues(self):
        """The units come from units/*.in (bin/maestro units), no more maestro/*.service."""
        self.assertFalse(list((SRC / "maestro").glob("*.service")) + list((SRC / "maestro").glob("*.timer")))
        self.assertFalse((SRC / "maestro/user").exists())
        units = self.root / ".config/systemd/user"
        out = self.ok("units", "--dry-run")
        self.assertIn(f"rendered/user/maestro-events.service → {units}/maestro-events.service", out)
        self.assertEqual(self.installed(), [])
        out = self.ok("units")
        self.assertIn("rendered/user/maestro-web.service", out)
        self.assertIn("systemctl --user restart maestro-events.service", out)
        text = (units / "maestro-events.service").read_text(encoding="utf-8")
        self.assertIn("Generated by `maestro units`", text)
        self.assertIn(f"ExecStart={self.root}/dispatch/.venv/bin/python", text)
        self.assertNotIn("@", text.replace("@@", ""))
        self.assertEqual(oct((units / "maestro-events.service").stat().st_mode & 0o777), "0o644")
        self.assertNotIn("maestro-voice.service", [p.name for p in units.iterdir()])  # VOICE=off
        self.assertEqual(list(self.etc.iterdir()), [])
        self.assertEqual(self.state()["units"]["commit"], self.git("rev-parse", "--short", "HEAD"))
        self.assertIn("Already up to date", self.ok("units"))
        self.assertIn("units: %d identical, 0 different, 0 missing" % len(list(units.iterdir())), self.ok("status"))
        # manual change: reported by status, replaced (backed up) without --ecraser
        (units / "maestro-events.service").write_text("# à la main\n", encoding="utf-8")
        self.assertIn("different: rendered/user/maestro-events.service: differs from the rendered templates", self.ok("status"))
        b = self.ok("units")
        self.assertIn("Copied 1 file(s)", b)
        self.assertEqual((units / "maestro-events.service").read_text(encoding="utf-8"), text)
        # the template changes (install.conf of the instance): VOICE=on adds the dictation unit
        inst = self.root / "maestro-instance"
        inst.mkdir()
        (inst / "install.conf").write_text("VOICE=on\nSANDBOX=off\n", encoding="utf-8")
        self.ok("units")
        self.assertIn("maestro-voice.service", [p.name for p in units.iterdir()])
        self.assertNotIn("ProtectSystem", (units / "maestro-web.service").read_text(encoding="utf-8"))
        # rollback of a units deployment
        name = self.state()["units"]["sauvegarde"]
        self.assertIn("would delete", self.ok("rollback", name, "--dry-run"))
        self.ok("rollback", name)
        self.assertNotIn("maestro-voice.service", [p.name for p in units.iterdir()])

    def test_unites_systeme_jamais_copiees(self):
        inst = self.root / "maestro-instance"
        inst.mkdir()
        (inst / "install.conf").write_text("MODE=system\nSERVICE_USER=svc\nSANDBOX=off\n", encoding="utf-8")
        out = self.ok("status")
        self.assertIn("To be done by the Director", out)
        self.assertIn(f"missing: rendered/system/maestro-web.service → {self.etc}/maestro-web.service", out)
        self.ok("units")
        self.assertEqual(sorted(p.name for p in (self.root / ".config/systemd/user").iterdir()),
                         ["maestro-events.service", "maestro-hygiene.service", "maestro-hygiene.timer"])
        self.assertEqual(list(self.etc.iterdir()), [])

    def test_modules(self):
        self.assertGreater(modules_count(), 0)
        out = self.ok("modules", "--dry-run")
        self.assertIn(f"would copy {modules_count()} file(s)", out)
        self.assertIn("maestro-web: sudo", out)
        self.assertIn("maestro-events", out)
        self.assertEqual(self.installed(), [])
        self.ok("modules")
        for rel in ("modules/presence/module.json", "modules/voice/web.py", "modules/aside/web.py"):
            self.assertTrue((self.root / rel).is_file(), rel)
        self.assertEqual(self.state()["modules"]["fichiers"].count("modules/aside/module.json"), 1)
        self.assertIn(f"modules: {modules_count()} identical", self.ok("status"))
        self.edit("modules/aside/module.json", "{\n")
        self.commit("module cassé")
        self.assertIn("invalid JSON: modules/aside/module.json", self.refused("modules"))
        self.edit("modules/aside/module.json", (SRC / "modules/aside/module.json").read_text(encoding="utf-8"))
        self.edit("modules/aside/web.py", "def x(:\n")
        self.commit("web cassé")
        self.assertIn("py_compile failed", self.refused("modules"))

    def test_modules_static(self):
        """A module's desk files (modules/<id>/static/) are deployed, not its other subfolders."""
        (self.repo / "modules/aside/static").mkdir()
        self.edit("modules/aside/static/aside.js", "// desk asset\n")
        (self.repo / "modules/aside/tests").mkdir()
        self.edit("modules/aside/tests/test_x.py", "pass\n")
        self.commit("module avec static")
        self.ok("modules")
        self.assertTrue((self.root / "modules/aside/static/aside.js").is_file())
        self.assertFalse((self.root / "modules/aside/tests").exists())

    def test_root(self):
        """--root replaces DEPLOY_ROOT; a trial creates nothing."""
        other = self.tmp / "autre"
        code, out = self.run_deploy("units", "modules", "--dry-run", "--root", str(other), DEPLOY_ROOT=str(self.root / "ignoré"))
        self.assertEqual(code, 0, out)
        self.assertIn("would copy", out)
        self.assertIn(str(other), out)
        self.assertEqual([p for p in other.rglob("*") if p.is_file() and p.name != ".lock"], [])  # only the lock
        self.assertFalse((self.root / "ignoré").exists())
        code, out = self.run_deploy("modules", "--root", str(other))
        self.assertEqual(code, 0, out)
        self.assertTrue((other / "modules/presence/module.json").is_file())
        self.assertTrue((other / ".deployed.json").is_file())
        self.refused("web", "--root")

    def test_jeton_appels_internes(self):
        """Desk in token mode: /api/state is read with `Authorization: Bearer`, the recovery command
        never writes the secret in its output."""
        seen = []

        class State(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.headers.get("Authorization"))
                body = json.dumps({"session": {"step": None, "mode": "auto"}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), State)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        url = f"http://127.0.0.1:{srv.server_address[1]}/api/state"
        inst = self.root / "maestro-instance"
        inst.mkdir()

        def run(**env):  # a web/ file changes at each pass: otherwise "Already up to date", no restart
            self.edit(SAMPLE, (self.repo / SAMPLE).read_text() + "\n")
            self.commit("lieux")
            seen.clear()
            return self.ok("web", "--restart", DEPLOY_STATE_URL=url, DEPLOY_RESTART_WEB="true", **env)

        run()
        self.assertEqual(seen, [None, None])  # no secret: no header
        (inst / "web-token").write_text('  s3cret"\\x \n', encoding="utf-8")  # spaces, quote and "\" of the secret
        run()
        self.assertEqual(seen, ['Bearer s3cret"\\x'] * 2)
        (inst / "web-token").write_text("pbkdf2_sha256$1$c2FsdA==$aGFzaA==\n", encoding="utf-8")  # hash: unusable
        run()
        self.assertEqual(seen, [None, None])
        out = run(MAESTRO_WEB_TOKEN="depuis-l-env")  # the environment takes precedence over the file
        self.assertEqual(seen, ["Bearer depuis-l-env"] * 2)
        self.assertNotIn("depuis-l-env", out)

    def test_restart(self):
        calls = []

        class State(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                calls.append(self.path)
                step = "requested" if len(calls) == 1 else None
                body = json.dumps({"session": {"step": step, "mode": "auto"}}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), State)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        url = f"http://127.0.0.1:{srv.server_address[1]}/api/state"
        out = self.ok("web", "--restart", DEPLOY_STATE_URL=url, DEPLOY_RESTART_WEB="true")
        self.assertIn("maestro-web answers", out)
        self.assertIn("Cleanup request lost", out)
        self.assertIn('"action":"request"', out)
        self.edit(SAMPLE, (self.repo / SAMPLE).read_text() + "\n")
        self.commit("lieux")
        out = self.ok("web", "--restart", DEPLOY_STATE_URL=url)  # DEPLOY_RESTART_WEB=false: sudo refused
        self.assertIn("Restart refused", out)
        # nothing to copy: --restart still restarts
        calls.clear()
        out = self.ok("web", "--restart", DEPLOY_STATE_URL=url, DEPLOY_RESTART_WEB="true")
        self.assertIn("Already up to date", out)
        self.assertIn("maestro-web answers", out)
        self.assertTrue(calls)

    def test_restart_attend_le_nettoyage(self):
        """--restart: waits while the desk is resetting the session, then restarts; past the limit, refused (exit 1)."""
        steps, mark = [], self.root / "restarted"

        class State(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                step = steps.pop(0) if len(steps) > 1 else steps[0]
                body = json.dumps({"session": {"step": step, "mode": "auto"}}).encode() if step != "down" else b""
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), State)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        env = {"DEPLOY_STATE_URL": f"http://127.0.0.1:{srv.server_address[1]}/api/state",
               "DEPLOY_RESTART_WEB": f"touch {mark}", "DEPLOY_CLEAR_WAIT": "60"}  # the loop ends by itself
        steps[:] = ["clearing", "down", "clearing", None]
        out = self.ok("web", "--restart", **env)
        self.assertIn("Session cleanup in progress", out)
        self.assertIn("maestro-web answers", out)
        self.assertNotIn("Cleanup request lost", out)
        self.assertTrue(mark.exists())
        mark.unlink()
        steps[:] = ["clearing"]
        code, out = self.run_deploy("web", "--restart", **{**env, "DEPLOY_CLEAR_WAIT": "2"})
        self.assertEqual(code, 1, out)
        self.assertIn("Restart NOT done", out)
        self.assertFalse(mark.exists())
        steps[:] = ["handoff"]  # resumed by the desk after a restart: not waited for
        self.assertNotIn("Session cleanup in progress", self.ok("web", "--restart", **env))
        self.assertTrue(mark.exists())

    def fake_desk(self, host="127.0.0.1"):
        """Fake /api/state on host:<free port>; returns (port, list of the paths asked)."""
        calls = []

        class State(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                calls.append(self.path)
                body = b'{"session": {"step": null, "mode": "off"}}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer((host, 0), State)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv.server_address[1], calls

    def test_adresse_du_bureau(self):
        """Without DEPLOY_STATE_URL, the desk is reached where it listens: first MAESTRO_WEB_BIND address and
        MAESTRO_WEB_PORT of the instance's env/web.env, or the setting desk_url (which wins)."""
        port, calls = self.fake_desk("127.0.0.2")  # not 127.0.0.1: an address of the host other than the default
        env = self.root / "maestro-instance" / "env"
        env.mkdir(parents=True)
        (env / "web.env").write_text(f"# desk\nMAESTRO_WEB_BIND=127.0.0.2,192.0.2.1\nMAESTRO_WEB_PORT={port}\n",
                                     encoding="utf-8")
        out = self.ok("web", "--restart", DEPLOY_STATE_URL="", DEPLOY_RESTART_WEB="true")
        self.assertIn("maestro-web answers", out)
        self.assertTrue(calls)
        # wildcard bind: loopback; desk_url of the instance wins over web.env
        port2, calls2 = self.fake_desk()
        (env / "web.env").write_text(f'MAESTRO_WEB_BIND="0.0.0.0"\nMAESTRO_WEB_PORT={port2}\n', encoding="utf-8")
        calls.clear()
        self.ok("web", "--restart", DEPLOY_STATE_URL="", DEPLOY_RESTART_WEB="true")
        self.assertTrue(calls2)
        self.assertFalse(calls)
        (self.root / "maestro-instance" / "config.json").write_text(
            json.dumps({"desk_url": f"http://127.0.0.2:{port}/"}), encoding="utf-8")
        calls2.clear()
        self.ok("web", "--restart", DEPLOY_STATE_URL="", DEPLOY_RESTART_WEB="true")
        self.assertTrue(calls)
        self.assertFalse(calls2)

    def test_origine_nee_d_un_merge(self):
        """A version that exists only in a merge commit (two branches changed the same file) is an old version of
        main, not "off main"."""
        f = "web/merge.json"
        self.edit(f, '{\n "a": 1,\n "b": 2,\n "c": 3\n}\n')
        self.commit("base")
        self.git("checkout", "-q", "-b", "cote")
        self.edit(f, '{\n "a": 10,\n "b": 2,\n "c": 3\n}\n')
        self.commit("cote", push=False)
        self.git("checkout", "-q", "main")
        self.edit(f, '{\n "a": 1,\n "b": 2,\n "c": 30\n}\n')
        self.commit("main", push=False)
        self.git("merge", "-q", "--no-edit", "cote")
        self.git("push", "-q", "origin", "main")
        merged = (self.repo / f).read_text(encoding="utf-8")
        self.assertEqual(merged, '{\n "a": 10,\n "b": 2,\n "c": 30\n}\n')  # blob born in the merge
        self.ok("web")
        self.edit(f, '{\n "a": 10,\n "b": 20,\n "c": 30\n}\n')
        self.commit("suite")
        out = self.ok("status")
        self.assertIn(f"different: {f}: old version of main", out)
        self.assertNotIn("OFF MAIN", out)
        self.assertIn("Copied 1 file(s)", self.ok("web"))  # no --ecraser needed

    def test_web_avec_son_dispatch(self):
        """web needs the dispatch of the same commit (web/app.py reads settings.py…): refused if the installed
        dispatch differs, unless deployed together or --sans-dispatch."""
        self.ok("web", "dispatch", "--accord")
        self.edit("dispatch/settings.py", (self.repo / "dispatch/settings.py").read_text(encoding="utf-8") + "\n# new\n")
        self.edit(SAMPLE, (self.repo / SAMPLE).read_text() + "\n")
        self.commit("settings + web")
        out = self.refused("web")
        self.assertIn("dispatch/settings.py", out)
        self.assertIn("./deploy.sh web dispatch --accord", out)
        self.assertIn("--restart", self.refused("web", "--restart", "--dry-run"))
        self.assertNotEqual((self.root / SAMPLE).read_bytes(), (self.repo / SAMPLE).read_bytes())
        self.assertIn("only applies", self.refused("dispatch", "--accord", "--sans-dispatch"))
        out = self.ok("web", "--sans-dispatch")
        self.assertIn("web deployed alone (--sans-dispatch)", out)
        self.assertEqual((self.root / SAMPLE).read_bytes(), (self.repo / SAMPLE).read_bytes())
        self.ok("web", "dispatch", "--accord")
        self.assertIn("Already up to date", self.ok("web"))
        # nothing of web/ to copy: a warning, the restart still runs
        self.edit("dispatch/settings.py", (self.repo / "dispatch/settings.py").read_text(encoding="utf-8") + "# again\n")
        self.commit("settings")
        port, calls = self.fake_desk()
        out = self.ok("web", "--restart", DEPLOY_STATE_URL=f"http://127.0.0.1:{port}/api/state", DEPLOY_RESTART_WEB="true")
        self.assertIn("Warning: installed dispatch differs", out)
        self.assertIn("maestro-web answers", out)
        # what the desk does not load (instruction templates) does not block web
        self.ok("dispatch", "--accord")
        prompt = sorted(f for f in tracked() if f.startswith("prompts/") and f.endswith(".md"))[0]
        self.edit(prompt, (self.repo / prompt).read_text(encoding="utf-8") + "\n")
        self.edit(SAMPLE, (self.repo / SAMPLE).read_text() + "\n")
        self.commit("prompt + web")
        self.assertNotIn("Warning: installed dispatch", self.ok("web"))

    # ---------- parts of core.py (docs/deploy.md#parts-of-corepy) ----------

    PART, CORE = "dispatch/remote_cmd.py", "dispatch/core.py"

    def copies(self, *args):
        """Runs deploy.sh with an `install` that logs, and a `rm` too: (output, installed or deleted paths, in order)."""
        bin_, log = self.tmp / "bin", self.tmp / "copies.log"
        bin_.mkdir(exist_ok=True)
        log.write_text("")
        for cmd in ("install", "rm"):
            (bin_ / cmd).write_text(f'#!/bin/bash\necho "{cmd} ${{@: -1}}" >>"{log}"\nexec {shutil.which(cmd)} "$@"\n')
            (bin_ / cmd).chmod(0o755)
        out = self.ok(*args, PATH=f"{bin_}:{os.environ['PATH']}")
        lines = [ln.split(" ", 1) for ln in log.read_text().splitlines()]
        backups = str(self.root / "deploy-backup")
        return out, [(c, str(Path(p).relative_to(self.root))) for c, p in lines
                     if p.startswith(str(self.root)) and not p.startswith(backups)]

    def append(self, rel, text="\n# new\n"):
        self.edit(rel, (self.repo / rel).read_text(encoding="utf-8") + text)

    def age(self, rel, seconds=3600):
        t = (self.root / rel).stat().st_mtime - seconds
        os.utime(self.root / rel, (t, t))
        return (self.root / rel).stat().st_mtime_ns

    def stamp(self, rel):
        return (self.root / rel).stat().st_mtime_ns

    def test_core_en_dernier(self):
        """core.py is copied after everything else, at the deployment and at the rollback; parts listed like core.py."""
        out, done = self.copies("web", "dispatch", "--accord")
        self.assertEqual(done[-1], ("install", self.CORE))
        self.assertEqual([p for _, p in done].count(self.CORE), 1)
        self.assertIn(("install", self.PART), done)
        self.assertIn(f"{self.listed()}, settings.py", out)
        self.assertNotIn("date refreshed", out)
        for f in (self.CORE, self.PART, "dispatch/settings.py", "i18n/fr.json", SAMPLE):
            self.append(f, "\n")
        self.commit("suite")
        out = self.ok("web", "dispatch", "--accord", "--dry-run")
        self.assertEqual([ln for ln in out.splitlines() if " → " in ln][-1].split()[0], self.CORE)
        before = self.age(self.CORE)  # the date the backup keeps
        _, done = self.copies("web", "dispatch", "--accord")
        self.assertEqual((len(done), done[-1]), (5, ("install", self.CORE)))
        name = self.state()["dispatch"]["sauvegarde"]
        self.assertEqual((self.root / "deploy-backup" / name / self.CORE).stat().st_mtime_ns, before)
        out, done = self.copies("rollback", name, "--accord")
        self.assertEqual((len(done), done[-1]), (5, ("install", self.CORE)))
        self.assertGreater(self.stamp(self.CORE), before)  # dated now, not the date of the backup
        self.assertLess(abs(time.time() - self.stamp(self.CORE) / 1e9), 600)

    def test_partie_seule_date_de_core(self):
        """A part changed without core.py: the installed core.py gets a new date, at the deployment and at the rollback."""
        self.ok("dispatch", "--accord")
        old = (self.root / self.PART).read_bytes()
        self.append(self.PART)
        self.commit("partie")
        before, content = self.age(self.CORE), (self.root / self.CORE).read_bytes()
        out = self.ok("dispatch", "--accord", "--dry-run")
        self.assertIn("date refreshed, one of its parts changes (dry run)", out)
        self.assertIn("maestro-web: sudo", out)
        self.assertEqual(self.stamp(self.CORE), before)
        out = self.ok("dispatch", "--accord")
        self.assertIn("Copied 1 file(s)", out)
        self.assertIn("date refreshed", out)
        for step in (self.listed(), "maestro-web: sudo", "maestro-events: systemctl"):
            self.assertIn(step, out)
        self.assertGreater(self.stamp(self.CORE), before)
        self.assertEqual((self.root / self.CORE).read_bytes(), content)
        name = self.state()["dispatch"]["sauvegarde"]
        before = self.age(self.CORE)
        self.assertIn("(dry run)", self.ok("rollback", name, "--accord", "--dry-run"))
        self.assertEqual(self.stamp(self.CORE), before)
        out = self.ok("rollback", name, "--accord")
        self.assertIn("date refreshed", out)
        self.assertIn("maestro-events: systemctl", out)
        self.assertEqual((self.root / self.PART).read_bytes(), old)
        self.assertGreater(self.stamp(self.CORE), before)
        # another file of dispatch: core.py is left alone
        self.ok("dispatch", "--accord")
        for n in self.parts():
            self.age(f"dispatch/{n}.py", 7200)
        self.append("dispatch/wait-any.sh")
        self.commit("autre")
        before = self.age(self.CORE)
        self.assertNotIn("date refreshed", self.ok("dispatch", "--accord"))
        self.assertEqual(self.stamp(self.CORE), before)

    def test_copie_coupee_avant_la_date(self):
        """Copy cut after a part and before the date of core.py: the next run dates it, with something left to copy or not;
        never without the dispatch group."""
        self.ok("web", "dispatch", "--accord")
        for f in (None, "dispatch/wait-any.sh"):
            if f:
                self.append(f)
                self.commit("reste")
            before = self.age(self.CORE)  # the parts are now newer
            self.assertNotIn("date refreshed", self.ok("web", "--sans-dispatch"))
            self.assertIn("(dry run)", self.ok("dispatch", "--accord", "--dry-run"))
            self.assertEqual(self.stamp(self.CORE), before)
            out = self.ok("dispatch", "--accord")
            self.assertIn("Copied 1 file(s)" if f else "nothing to copy", out)
            self.assertIn("date refreshed", out)
            if not f:
                self.assertIn("maestro-events: systemctl", out)
            self.assertGreater(self.stamp(self.CORE), before)
            before = self.stamp(self.CORE)
            self.assertNotIn("date refreshed", self.ok("dispatch", "--accord"))
            self.assertEqual(self.stamp(self.CORE), before)

    def test_fichiers_recharges_nommes(self):
        """The line on the hot reload names every file that asks for it."""
        text = DEPLOY.read_text(encoding="utf-8")
        files = re.search(r"^ +(dispatch/core\.py\S*)\) hot=1", text, re.M)[1].split("|")
        line = next(x for x in text.splitlines() if "((hot)) && say" in x)
        self.assertGreater(len(files), 5)
        self.assertEqual([f for f in files if f.removeprefix("dispatch/") not in line], [])

    def parts(self):
        """The parts of core.py, in the order of their _part calls."""
        core = (self.repo / self.CORE).read_text(encoding="utf-8")
        return re.findall(r'^_part\("(\w+)"\)$', core, re.M)

    def listed(self):
        """core.py and its parts, as the steps printed by deploy.sh name them."""
        return f"core.py (and its parts: {' '.join(sorted(n + '.py' for n in self.parts()))})"

    def test_premiere_partie_et_retour(self):
        """core.py without any part, then with all of them, then rolled back: the old core.py is back before the parts are
        deleted."""
        core = whole = (self.repo / self.CORE).read_text(encoding="utf-8")
        parts = {f"dispatch/{n}.py": (self.repo / f"dispatch/{n}.py").read_text(encoding="utf-8") for n in self.parts()}
        self.assertIn("dispatch/token_usage.py", parts)
        files = sorted(parts)
        # as before the split: the text of each part, without its imports, where core.py loaded it
        for path, text in parts.items():
            name = Path(path).stem
            call = re.compile(rf'^_part\("{name}"\)\nfrom {name} import \([^)]*\).*\n', re.M)
            self.assertEqual(len(call.findall(whole)), 1, name)
            body = text[[m.end() for m in re.finditer(r"^(?:import|from) .*\n", text, re.M)][-1]:]
            body += "".join(f"{new} = {old}\n" for old, new in re.findall(r"(\w+) as (\w+)", call.search(whole).group()))
            whole = call.sub(lambda _: body, whole)
            (self.repo / path).unlink()
        whole = re.sub(r'^sys\.modules\["\w+"\]\.\w+ = \w+\n', "", whole, flags=re.M)  # what core.py gives to a part
        self.edit(self.CORE, whole)
        self.commit("sans partie")
        out = self.ok("dispatch", "--accord")
        self.assertIn("  core.py, settings.py", out)
        self.edit(self.CORE, core)
        for path, text in parts.items():
            self.edit(path, text)
        self.commit("première partie")
        before = self.age(self.CORE)
        _, done = self.copies("dispatch", "--accord")
        self.assertEqual(done, [*(("install", f) for f in files), ("install", self.CORE)])
        name = self.state()["dispatch"]["sauvegarde"]
        out, done = self.copies("rollback", name, "--accord")
        self.assertEqual((done[0], sorted(done[1:])), (("install", self.CORE), [("rm", f) for f in files]))
        self.assertIn("maestro-events: systemctl", out)
        self.assertEqual((self.root / self.CORE).read_text(encoding="utf-8"), whole)
        self.assertEqual(self.stamp(self.CORE), before)  # no part: the date of the backup is kept
        for f in files:
            self.assertFalse((self.root / f).exists(), f)

    def test_engine_json(self):
        """deploy.sh writes ~/.dispatch/engine.json (installed version, Update button of the desk)."""
        self.git("branch", "-q", "-u", "origin/main")
        p = self.root / ".dispatch" / "engine.json"
        self.ok("web", "--dry-run")
        self.assertFalse(p.exists())
        self.ok("web")
        rec = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual((rec["commit"], rec["branch"]), (self.git("rev-parse", "HEAD"), "main"))
        self.assertNotIn("repo", rec)  # local origin, not GitHub
        self.assertEqual(oct(p.stat().st_mode & 0o777), "0o600")
        # already up to date: written too (installation deployed before this version of the script)
        p.unlink()
        self.assertIn("Already up to date", self.ok("web"))
        self.assertTrue(p.exists())


if __name__ == "__main__":
    unittest.main()
