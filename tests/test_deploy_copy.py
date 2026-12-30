"""deploy.sh, what it copies (docs/deploy.md): static files, backup and rollback, core.py and its parts,
--root, engine.json.
Fixture: tests/deploy_fixture.py. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_deploy_copy
"""
import json
import os
import re
import shutil
import time
import unittest
from pathlib import Path

from tests.deploy_fixture import DEPLOY, SAMPLE, DeployCase, web_count


class Deploy(DeployCase):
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
