"""Desk: cause "PC unreachable" before the raw ssh error, and a follow-up waiting for the end of its session's task
(never called a wait for quota). Server: web/app.py on fake tasks (temporary DISPATCH_HOME). Page: functions of app.js run in
node, when present, and wiring of the windows. Isolation: tests/isolation.sh removes UNIT_STOPS_ALL.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_attente_cause"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util
import json
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "web" / "static" / "app.js").read_text(encoding="utf-8")
FR = json.loads((ROOT / "i18n" / "fr.json").read_text(encoding="utf-8"))
NODE = shutil.which("node")
TMP = tempfile.TemporaryDirectory(prefix="attente-cause-")
_env = os.environ.get("DISPATCH_HOME")
os.environ["DISPATCH_HOME"] = TMP.name + "/dispatch"
os.environ.setdefault("DISPATCH_CODE", str(ROOT / "dispatch"))
os.environ.setdefault("MAESTRO_TRANSCRIPTS", TMP.name + "/transcripts")
(Path(TMP.name) / "dispatch" / "tasks").mkdir(parents=True)
try:
    sys.path.insert(0, str(ROOT / "web"))
    spec = importlib.util.spec_from_file_location("app_attente_cause", ROOT / "web" / "app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    SKIP = ""
except ImportError as e:  # mcp absent outside the dispatch venv
    app, SKIP = None, str(e)
finally:
    if _env is None:
        os.environ.pop("DISPATCH_HOME", None)
    else:
        os.environ["DISPATCH_HOME"] = _env

RAW = "Timeout, server pc-alias not responding."
AT = time.mktime((2026, 1, 5, 14, 3, 0, 0, 0, -1))


@unittest.skipIf(app is None, SKIP)
class Server(unittest.TestCase):
    n = 0

    def task(self, code="255", err=RAW, ssh_lost=False, **meta):
        Server.n += 1
        tid = f"0105-14{Server.n:04d}-acau"
        d = app.dispatch.TASKS / tid
        d.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, d)
        started = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 600))
        (d / "meta.json").write_text(json.dumps({"task_id": tid, "project": "alpha", "machine": "pc", "session_id": "s",
                                                 "started": started, "prompt_preview": "bake", **meta}), encoding="utf-8")
        (d / "prompt.txt").write_text("bake", encoding="utf-8")
        if err:
            (d / "err.log").write_text(err, encoding="utf-8")
        if ssh_lost:
            (d / "ssh_lost").touch()
            os.utime(d / "ssh_lost", (AT, AT))
        if "queued" in meta:
            (d / "queue.json").write_text("{}", encoding="utf-8")
        elif code is not None:
            (d / "exit").write_text(code)
        return tid

    def views(self, tid):
        """The task's window and its row in the lists."""
        row = next(t for t in app.list_tasks(dirs=app.task_dirs()) if t["id"] == tid)
        return app.task_detail(tid), row

    def test_connexion_coupee(self):
        for v in self.views(self.task(ssh_lost=True)):
            self.assertEqual((v["state"], v["cause"]), ("failed", "PC pc injoignable : connexion coupée à 14:03."))
        self.assertEqual(app.task_detail(self.task(ssh_lost=True))["errors"], RAW, "l'erreur brute reste en détail")

    def test_arretee_par_maestro_events_puis_revenu(self):
        u = {"machine": "pc", "since": AT, "at": AT + 660, "minutes": 11}
        for v in self.views(self.task(err="", unreachable=u)):
            self.assertEqual(v["cause"], "PC pc injoignable depuis 14:03 : tâche arrêtée après 11 min sans réponse.")
        for v in self.views(self.task(unreachable={**u, "back": AT + 1800})):
            self.assertEqual(v["cause"], "PC pc injoignable à 14:03, de nouveau joignable depuis 14:33 : "
                                         "le travail a pu y continuer.")

    def test_pas_de_cause(self):
        for tid in (self.task(code="1", err="boom"), self.task(ssh_lost=True, cancelled=True),
                    self.task(ssh_lost=True, survival_cut={"requeued": "x"})):
            for v in self.views(tid):
                self.assertEqual(v["cause"], "", v["state"])
        self.assertEqual(app.unreachable_cause({"machine": "pc", "unreachable": {"ssh": True, "at": AT}}, "running"), "")

    def test_attente_de_session_ou_de_quota(self):
        q = {"at": time.time(), "kind": "follow", "why": "session occupée par la tâche 0105-140000-aaaa"}
        for v in self.views(self.task(queued={**q, "wait": "session", "blocker": "0105-140000-aaaa"})):
            self.assertEqual((v["state"], v["waits_task"]), ("queued", "0105-140000-aaaa"))
        for v in self.views(self.task(queued={**q, "why": "plafond atteint"})):
            self.assertEqual((v["state"], v["queued"]), ("queued", "plafond atteint"))
            self.assertNotIn("waits_task", v)


class Page(unittest.TestCase):
    @unittest.skipUnless(NODE, "node missing")
    def test_libelles(self):
        src = "\n".join(re.search(rf"^const {n} = .*$", JS, re.M).group(0) for n in ("waitedTitle", "quotaNote", "stateKey"))
        states = re.search(r"^const STATES = \{.*?^\};", JS, re.M | re.S).group(0)
        script = f"""
const FR = {json.dumps(FR)};
const i18n = {{ t: (k, ...a) => FR[k].replace(/\\{{(\\d)\\}}/g, (_, n) => a[n]) }};
const taskById = () => ({{ a: {{ title: 'Refaire le menu' }} }}), taskTitle = (t) => t.title, dur = String;
{states}
{src}
const show = (t) => [STATES[stateKey(t)][0], quotaNote(t)];
console.log(JSON.stringify([
  show({{ state: 'queued', queued: 'session occupée par la tâche a', waits_task: 'a' }}),
  show({{ state: 'queued', queued: 'session occupée par la tâche b', waits_task: 'b' }}),
  show({{ state: 'queued', queued: 'plafond atteint' }})]));"""
        r = subprocess.run([NODE, "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        known, unknown, quota = json.loads(r.stdout)
        self.assertEqual(known, ["ATTEND UNE TÂCHE", "attend la fin de la tâche « Refaire le menu »"])
        self.assertEqual(unknown, ["ATTEND UNE TÂCHE", "attend la fin de la tâche « b »"])
        self.assertEqual(quota, ["EN ATTENTE DE QUOTA", "en attente de quota : plafond atteint"])

    def test_cause_avant_l_erreur_brute(self):
        for name in ("renderTaskWin", "renderReportWin"):
            body = re.search(rf"^function {name}\(.*?^\}}", JS, re.M | re.S).group(0)
            self.assertIn("esc(d.cause", body, name)
            self.assertLess(body.index("esc(d.cause"), body.index("esc(d.errors)"), name)
        self.assertIn("d.errors, d.cause,", JS)  # signature of the task window: redrawn when the cause changes
        self.assertIn("const sub = [t.cause,", JS)  # history row


@unittest.skipUnless(sys.platform.startswith("linux"), "bash on Linux")
class Isolation(unittest.TestCase):
    def test_unit_stops_all_retiree(self):
        # own HOME and no MAESTRO_TEST_RUN: nothing here touches the processes or folders of the running suite
        with tempfile.TemporaryDirectory(prefix="isol-") as tmp:
            env = {k: v for k, v in os.environ.items() if k != "MAESTRO_TEST_RUN"}
            r = subprocess.run(["bash", "-c", f'. "{ROOT}/tests/isolation.sh"; isolate_tests "{ROOT}" "{tmp}"; '
                                              'echo "[${UNIT_STOPS_ALL-absent}]"'],
                               env={**env, "HOME": tmp, "UNIT_STOPS_ALL": "1"}, capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stdout.strip(), "[absent]", r.stderr)


if __name__ == "__main__":
    unittest.main()
