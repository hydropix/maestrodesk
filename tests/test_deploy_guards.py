"""deploy.sh, what it refuses and how it names the installed versions (docs/deploy.md): status, clone off
main, files of another task or of a previous installation, checks before copying.
Fixture: tests/deploy_fixture.py. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_deploy_guards
"""
import json
import os
import shutil
import unittest

from tests.deploy_fixture import SAMPLE, DeployCase, dispatch_count, web_count


class Deploy(DeployCase):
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


if __name__ == "__main__":
    unittest.main()
