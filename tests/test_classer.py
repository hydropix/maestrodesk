""""Dismiss" an outdated task question (dispatch.dismiss_question).
Logic: core.py and app.py on fake data (temporary DISPATCH_HOME, never the real ~/.dispatch).
Browser: headless Chromium (CDP, real mouse clicks) on a test app.py (test_decisions.Server):
button in the "To decide" window, confirmation on the second click, protected POST, window closed, counter,
"dismissed" task window. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_classer"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server, make_task, FAKE_SEND)

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="classer-test-")
_env = os.environ.get("DISPATCH_HOME")
os.environ["DISPATCH_HOME"] = str(Path(TMP.name) / "core")  # folder specific to this module (not shared)
spec = importlib.util.spec_from_file_location("core_classer", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
# Desk: its own folder (never the real ~/.dispatch, nor that of another already imported test module:
# `server` is cached at the first import and shared); the environment is restored as is afterwards.
os.environ["DISPATCH_HOME"] = str(Path(TMP.name) / "app")
core.TASKS.mkdir(parents=True, exist_ok=True)

QUESTION = "J'ai deux pistes.\n\nQUESTION: Quel port ? A : 8080 — habituel / B : 9000 — libre"


def mouse(b, x, y):
    """Real left click (CDP Input), like test_historique_pc."""
    b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
    b.page("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", buttons=1, clickCount=1)
    b.page("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", buttons=0, clickCount=1)
    time.sleep(0.3)


def task(i, result=QUESTION, code="0", tasks=None, **meta):
    tasks = Path(tasks or core.TASKS)
    tid = td.make_task(tasks.parent, i, result)
    d = tasks / tid
    (d / "prompt.txt").write_text(f"Tâche :\n# Tâche {i}\n", encoding="utf-8")
    if code is None:
        (d / "exit").unlink()
    else:
        (d / "exit").write_text(code)
    if meta:
        m = json.loads((d / "meta.json").read_text())
        m.update(meta)
        (d / "meta.json").write_text(json.dumps(m))
    return tid


class Core(unittest.TestCase):
    def test_classe_une_question(self):
        tid = task(1)
        self.assertEqual(core.state_of(core.task_dir(tid)), "needs_input")
        out = core.dismiss_question(tid, "tranchée  ailleurs\n(vitb)")
        self.assertIn("classée sans suite", out)
        meta = json.loads((core.TASKS / tid / "meta.json").read_text())
        self.assertEqual(meta["dismissed"]["note"], "tranchée ailleurs (vitb)")
        self.assertRegex(meta["dismissed"]["at"], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
        self.assertEqual(meta["task_id"], tid, "le reste de meta.json est gardé")
        self.assertEqual(sorted(p.name for p in (core.TASKS / tid).iterdir() if p.name.startswith(".")), [], "pas de fichier temporaire laissé")
        self.assertEqual(core.state_of(core.task_dir(tid)), "needs_input", "l'état de dispatch ne change pas")
        self.assertIn("déjà classée", core.dismiss_question(tid))
        self.assertIn("[question classée sans suite]", core.tasks(only_active=False))

    def test_refus(self):
        done = task(2, "Fait.")
        with self.assertRaisesRegex(ValueError, "état done, pas une question en attente"):
            core.dismiss_question(done)
        running = task(3, code=None)
        (core.TASKS / running / "out.json").write_text("")
        with self.assertRaisesRegex(ValueError, "état running"):
            core.dismiss_question(running)
        with self.assertRaisesRegex(ValueError, "Tâche inconnue"):
            core.dismiss_question("0000-000000-dead")
        with self.assertRaisesRegex(ValueError, "invalide"):
            core.dismiss_question("../config")
        self.assertNotIn("dismissed", json.loads((core.TASKS / done / "meta.json").read_text()))

    def test_extra_et_outil_mcp(self):
        # `extra` goes through core.TOOLS; the MCP tool is declared in server.py
        self.assertIs(core.TOOLS["dismiss_question"], core.dismiss_question)
        src = (ROOT / "dispatch" / "server.py").read_text()
        self.assertIn('def dismiss_question(task_id: str, note: str = "") -> str:', src)
        self.assertIn('_call("dismiss_question"', src)

    def test_write_meta_atomique(self):
        tid = task(4, "Fait.")
        d = core.TASKS / tid
        ino = d.joinpath("meta.json").stat().st_ino
        core.write_meta(d, {**core.read_meta(d), "seen": True})
        self.assertNotEqual(d.joinpath("meta.json").stat().st_ino, ino, "remplacé par rename, pas réécrit sur place")
        self.assertTrue(core.read_meta(d)["seen"])


try:
    os.environ.setdefault("DISPATCH_CODE", str(ROOT / "dispatch"))
    os.environ.setdefault("MAESTRO_TRANSCRIPTS", str(Path(TMP.name) / "transcripts"))
    sys.path.insert(0, str(ROOT / "web"))
    spec_app = importlib.util.spec_from_file_location("app_classer", ROOT / "web" / "app.py")
    app = importlib.util.module_from_spec(spec_app)
    spec_app.loader.exec_module(app)
    SKIP = ""
except ImportError as e:  # mcp absent outside the dispatch venv
    app, SKIP = None, str(e)
finally:
    if _env is None:
        os.environ.pop("DISPATCH_HOME", None)
    else:
        os.environ["DISPATCH_HOME"] = _env


@unittest.skipIf(app is None, SKIP)
class Bureau(unittest.TestCase):
    def test_classee_compte_comme_repondue(self):
        tid = task(20, tasks=app.dispatch.TASKS)  # dispatch already imported by another test: its DISPATCH_HOME
        self.addCleanup(shutil.rmtree, app.dispatch.TASKS / tid)  # do not skew the tests that share it
        row = lambda: next(t for t in app.list_tasks(dirs=app.task_dirs()) if t["id"] == tid)
        self.assertFalse(row()["answered"])
        self.assertIsNone(row()["dismissed"])
        res = app.dismiss_task(tid, "réglé à part")
        self.assertEqual(res["dismissed"]["note"], "réglé à part")
        self.assertTrue(row()["answered"])
        self.assertEqual(row()["dismissed"]["note"], "réglé à part")
        self.assertEqual(app.task_detail(tid)["dismissed"]["note"], "réglé à part")
        # History per PC: beyond the recent `limit`
        dirs = app.task_dirs()
        older = app.older_tasks([], dirs, limit=0)
        self.assertTrue(next(t for t in older if t["id"] == tid)["answered"])
        with self.assertRaisesRegex(ValueError, "invalide"):
            app.dismiss_task("../x")


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Navigateur(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        self.q1 = td.make_task(self.s.home, 1, QUESTION, project="appli")
        self.q2 = td.make_task(self.s.home, 2, "QUESTION: Je publie ? Recommandation : oui.", project="site")
        for tid in (self.q1, self.q2):
            (self.s.home / "tasks" / tid / "prompt.txt").write_text("Tâche :\n# Choix du port\n", encoding="utf-8")
        self.s.set_loops([])
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="classer-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def load(self, w=1600, h=1000, mobile=False):
        b = self.b
        b.screen(w, h, mobile)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''")
        b.wait("document.getElementById('net-led').className.includes('led-t')")
        b.js(td.FAKE_SEND)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")

    def click(self, sel):
        b = self.b
        b.js(f"document.querySelector(\"{sel}\").scrollIntoView({{block: 'center'}})")
        r = b.wait(f"(() => {{ const r = document.querySelector(\"{sel}\")?.getBoundingClientRect(); return r && r.width ? [r.x + r.width / 2, r.y + r.height / 2] : null; }})()")
        mouse(b, *r)

    def select(self, key):
        """Row of the "To decide" window clicked (in front, view unchanged): its decision in the right pane."""
        self.b.js(f"toFront('ad'); document.querySelector(\"[data-obj='ad'] [data-ad-sel='{key}']\").click()")
        self.b.wait(f"document.querySelector(\"[data-obj='ad'] [data-ad-sel='{key}']\")?.classList.contains('on')")

    def meta(self, tid):
        return json.loads((self.s.home / "tasks" / tid / "meta.json").read_text())

    def test_pc(self):
        b = self.b
        self.load()
        b.wait("document.querySelectorAll('.ad-list .ad-row').length === 2")
        self.assertEqual(b.js("document.getElementById('c-pend').textContent.trim()"), "En attente (2)")
        # q1 selected by its row: openDecWin would move the view (refocus / centerOn, animated) and the real click below
        # would land where the button was before the move
        self.select(f"t:{self.q1}")
        win = "[data-obj='ad']"
        btn = f"{win} [data-dismiss='{self.q1}']"
        self.assertEqual(b.js(f"document.querySelector(\"{btn}\").textContent"), "Classer sans suite")
        # First click: confirmation, nothing is sent
        self.click(btn)
        self.assertEqual(b.js(f"document.querySelector(\"{btn}\").textContent"), "Confirmer : classer sans suite ?")
        time.sleep(0.5)
        self.assertNotIn("dismissed", self.meta(self.q1))
        # Second click: dismissed, gone from the window, counter up to date, nothing sent to the Producer
        self.click(btn)
        b.wait(f"!document.querySelector(\"{btn}\") && !document.querySelector(\"[data-ad-sel='t:{self.q1}']\")", timeout=8)
        self.assertIn("dismissed", self.meta(self.q1))
        self.assertNotIn("dismissed", self.meta(self.q2))
        b.wait("document.getElementById('c-pend').textContent.trim() === 'En attente (1)'")
        self.assertEqual(b.js("window.__sent"), [])
        # Kept at the next reading (server: answered) and not reopened
        time.sleep(4)
        self.assertFalse(b.js(f"!!document.querySelector(\"[data-ad-sel='t:{self.q1}']\")"))
        self.assertEqual(b.js(f"D.tasks.find((t) => t.id === '{self.q1}').answered"), True)
        # Task window: DISMISSED state and mention
        b.js(f"openTaskWin('{self.q1}')")
        b.wait(f"!!document.querySelector(\"[data-obj='t:{self.q1}'] .twin-dis\")")
        self.assertTrue(b.js(f"document.querySelector(\"[data-obj='t:{self.q1}'] .twin-dis\").textContent.startsWith('Question classée sans suite le ')"))
        self.assertEqual(b.js(f"document.querySelector(\"[data-obj='t:{self.q1}'] .twin-st\").textContent"), "CLASSÉE")
        # Confirmation abandoned: comes back by itself
        self.select(f"t:{self.q2}")
        btn2 = f"[data-obj='ad'] [data-dismiss='{self.q2}']"
        self.click(btn2)
        b.wait(f"document.querySelector(\"{btn2}\").textContent === 'Classer sans suite'", timeout=8)
        self.assertNotIn("dismissed", self.meta(self.q2))
        self.assertEqual(b.js("window.__errs"), [])

    def test_telephone(self):
        b = self.b
        self.load(390, 844, mobile=True)
        b.wait("document.querySelectorAll('#questions .ad-row').length === 2")
        b.js("phOpen('questions')")
        b.js(f"document.querySelector(\"#questions [data-ad-sel='t:{self.q2}']\").click()")
        sel = f"#questions [data-dismiss='{self.q2}']"
        self.click(sel)
        self.click(sel)
        b.wait(f"!document.querySelector(\"{sel}\")", timeout=8)
        self.assertIn("dismissed", self.meta(self.q2))
        self.assertEqual(b.js("window.__errs"), [])

    def test_post_protege(self):
        body = json.dumps({"id": self.q1}).encode()
        req = urllib.request.Request(self.s.base + "/api/task/dismiss", data=body, headers={"Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(e.exception.code, 403)
        self.assertNotIn("dismissed", self.meta(self.q1))
        ok = urllib.request.Request(self.s.base + "/api/task/dismiss", data=body,
                                    headers={"Content-Type": "application/json", "X-Maestro": "1"})
        with urllib.request.urlopen(ok, timeout=5) as r:
            self.assertTrue(json.loads(r.read())["ok"])
        with self.assertRaises(urllib.error.HTTPError) as e:  # no longer waiting for an answer? still needs_input: "already dismissed"
            done = td.make_task(self.s.home, 9, "Fait.")
            urllib.request.urlopen(urllib.request.Request(self.s.base + "/api/task/dismiss", data=json.dumps({"id": done}).encode(),
                                                          headers={"Content-Type": "application/json", "X-Maestro": "1"}), timeout=5)
        self.assertEqual(e.exception.code, 400)
        self.assertIn("pas une question en attente", json.loads(e.exception.read())["error"])


if __name__ == "__main__":
    unittest.main()
