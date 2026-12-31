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
from desk_src import desk_js  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
JS = desk_js()
FR = json.loads((ROOT / "i18n" / "fr.json").read_text(encoding="utf-8"))
NODE = shutil.which("node")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server)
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
        win, row = self.views(self.task(ssh_lost=True))
        self.assertEqual((win["state"], win["cause"]), ("failed", "PC pc injoignable : connexion coupée à 14:03."))
        self.assertEqual((row["state"], row["cause"]), ("failed", "PC pc injoignable depuis 14:03"))
        self.assertEqual(app.task_detail(self.task(ssh_lost=True))["errors"], RAW, "l'erreur brute reste en détail")

    def test_arretee_par_maestro_events_puis_revenu(self):
        u = {"machine": "pc", "since": AT, "at": AT + 660, "minutes": 11}
        win, row = self.views(self.task(err="", unreachable=u))
        self.assertEqual(win["cause"], "PC pc injoignable depuis 14:03 : tâche arrêtée après 11 min sans réponse.")
        self.assertEqual(row["cause"], "PC pc injoignable depuis 14:03")
        win, row = self.views(self.task(unreachable={**u, "back": AT + 1800}))
        self.assertEqual(win["cause"], "PC pc injoignable à 14:03, de nouveau joignable depuis 14:33 : "
                                       "le travail a pu y continuer.")
        self.assertEqual(row["cause"], "PC pc revenu à 14:33 (injoignable à 14:03) : le travail a pu continuer")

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
        src = "\n".join(re.search(rf"^const {n} = .*$", JS, re.M).group(0) for n in ("waitedTitle", "waitNote", "quotaNote", "stateKey"))
        states = re.search(r"^const STATES = \{.*?^\};", JS, re.M | re.S).group(0)
        script = f"""
const FR = {json.dumps(FR)};
const i18n = {{ t: (k, ...a) => FR[k].replace(/\\{{(\\d)\\}}/g, (_, n) => a[n]) }};
const taskSent = () => false; // tests/test_decision_explain.py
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
        self.assertIn("${whyHtml(t.cause || waitNote(t))}<small>", JS)  # history row: before the project and time
        self.assertIn("${t ? whyHtml(cardWhy(t)) : ''}", JS)  # chat card


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Lists(unittest.TestCase):
    """History and chat cards in Chromium, PC and phone: the reason is whole, the project and time stay visible."""
    TITLE = "Refaire le menu principal et la page des réglages"
    WHY = {"cut": "PC atelier injoignable depuis 14:03",
           "back": "PC atelier revenu à 14:33 (injoignable à 14:03) : le travail a pu continuer",
           "wait": f"attend la fin de la tâche « {TITLE} »", "quota": "en attente de quota : plafond atteint"}

    def measure(self, w, h, mobile):
        srv = td.Server()
        self.addCleanup(srv.close)
        (srv.home / "tasks").mkdir(parents=True)
        (srv.home / "config.json").write_text(json.dumps({"machines": {}, "projects": {}}), encoding="utf-8")
        srv.start()
        prof = tempfile.TemporaryDirectory(prefix="attente-cause-cdp-")
        self.addCleanup(prof.cleanup)
        b = tl.Cdp(prof.name)
        self.addCleanup(b.close)
        b.screen(w, h, mobile=mobile)
        b.goto(srv.base + "/")
        b.wait("typeof D !== 'undefined' && !!D && typeof histRow === 'function'")
        b.js("document.fonts.ready.then(() => true)")
        base = {"project": "appli-web", "machine": "atelier", "age": 5000, "duration": 600, "ended_ago": 4400}
        tasks = [{**base, "id": "cut", "title": "Essai", "state": "failed", "cause": self.WHY["cut"]},
                 {**base, "id": "back", "title": "Essai", "state": "failed", "cause": self.WHY["back"]},
                 {**base, "id": "wait", "title": "Essai", "state": "queued", "ended_ago": None, "queued": "x", "waits_task": "run"},
                 {**base, "id": "quota", "title": "Essai", "state": "queued", "ended_ago": None, "queued": "plafond atteint"},
                 {**base, "id": "run", "title": self.TITLE, "state": "running", "ended_ago": None}]
        # one synchronous call: no reading of /api/state in between
        return b.js("""(() => { const T = %s; const was = D; D = JSON.parse(JSON.stringify(D));
          D.tasks = T; D.older = []; D.online = true; D.busy = false;
          D.chat = T.map((t) => ({ k: 'task', id: 'i-' + t.id, task_id: t.id, project: t.project, ts: new Date().toISOString() }));
          try {
            openHistWin(); hist.sig = ''; renderHist();
            const cut = (e, top) => { for (let x = e; x && x !== top.parentElement; x = x.parentElement) {
              const s = getComputedStyle(x); if (s.display !== 'inline' && s.overflow !== 'visible' && (x.scrollWidth > x.clientWidth + 1 || x.scrollHeight > x.clientHeight + 1)) return true; }
              const a = e.getBoundingClientRect(), z = top.getBoundingClientRect();
              return !a.width || a.right > z.right + 1 || a.bottom > z.bottom + 1; };
            const read = (row) => { const e = row.querySelector('.row-why'), m = row.querySelector('small, .t2');
              return { why: e && e.textContent, cut: !!e && cut(e, row), meta: m.textContent, metaCut: cut(m, row) }; };
            const res = { hist: {}, card: {} };
            for (const t of T) res.hist[t.id] = read(hist.el.querySelector(`[data-open-task="${t.id}"],[data-ph-rep="${t.id}"]`));
            if (isPhone()) { phStack.length = 0; phRender(true); } // back to the conversation
            renderChat(true);
            for (const t of T) res.card[t.id] = read(chatEl.querySelector(`[data-task="${t.id}"]`));
            return res;
          } finally { D = was; } })()""" % json.dumps(tasks))

    def check(self, w, h, mobile=False):
        res = self.measure(w, h, mobile)
        for where, ids in (("hist", self.WHY), ("card", ("cut", "back", "wait"))):
            for i in ids:
                with self.subTest(where=where, task=i, width=w):
                    r = res[where][i]
                    self.assertEqual(r["why"], self.WHY[i])
                    self.assertFalse(r["cut"], r)
                    self.assertIn("appli-web", r["meta"])
                    self.assertFalse(r["metaCut"], r)
        self.assertIsNone(res["card"]["quota"]["why"], "carte : attente de quota inchangée")
        self.assertIsNone(res["hist"]["run"]["why"])

    def test_pc(self):
        self.check(1500, 950)

    def test_telephone(self):
        self.check(390, 844, mobile=True)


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
