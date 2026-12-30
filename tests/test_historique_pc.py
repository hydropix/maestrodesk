"""History of the PC cards (web/task_view.py): beyond the 40 recent tasks, `older_tasks` completes
each machine up to MACHINE_HIST, with a cache of finished tasks. Fake data in a temporary folder
(DISPATCH_HOME), never the real ~/.dispatch.
Browser: real mouse clicks (CDP Input) on a PC card of a test instance - the "Tâches" tab unfolds,
"See more" / "Collapse", task row, renaming, project key, and dragging the card still works.
Run: ~/dispatch/.venv/bin/python -m unittest discover tests (the dispatch venv provides mcp)."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import base64
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
from pc_cards import own_cards  # noqa: E402
import test_decisions as td  # noqa: E402  (Server)

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="hist-pc-test-")
os.environ["DISPATCH_HOME"] = str(Path(TMP.name) / "dispatch")
os.environ["DISPATCH_CODE"] = str(ROOT / "dispatch")
os.environ["MAESTRO_TRANSCRIPTS"] = str(Path(TMP.name) / "transcripts")
try:
    sys.path.insert(0, str(ROOT / "web"))
    spec = importlib.util.spec_from_file_location("app_under_test", ROOT / "web" / "app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
except ImportError as e:  # mcp absent outside the dispatch venv
    app, SKIP = None, str(e)
else:
    SKIP = ""


def make_task(i, machine, parent=None, result="Fait.", code="0"):
    tid = f"1201-{100000 + i:06d}-{i:04x}"
    d = app.dispatch.TASKS / tid
    d.mkdir(parents=True)
    started = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 7200 + i))
    meta = {"task_id": tid, "project": f"proj-{machine}", "machine": machine, "started": started,
            "prompt_preview": f"Tâche {i}"}
    if parent:
        meta["parent"] = parent
    (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (d / "out.json").write_text(json.dumps({"type": "result", "result": result, "is_error": False}), encoding="utf-8")
    (d / "exit").write_text(code)
    return tid


@unittest.skipIf(app is None, SKIP)
class TestHistoriquePc(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # 10 old ones on pc2 (one of them a question), then 45 recent ones on pc1 (including the answer to the question)
        cls.old = [make_task(i, "pc2", result="Choix ?\n\nQUESTION: A ou B ?" if i == 3 else "Fait.") for i in range(10)]
        cls.recent = [make_task(10 + i, "pc1", parent=cls.old[3] if i == 44 else None) for i in range(45)]

    def test_top40_inchange(self):
        tasks = app.list_tasks(dirs=app.task_dirs())
        self.assertEqual(len(tasks), 40)
        self.assertEqual({t["machine"] for t in tasks}, {"pc1"})
        self.assertEqual(tasks[0]["id"], self.recent[-1])

    def test_older_complete_chaque_machine(self):
        dirs = app.task_dirs()
        tasks = app.list_tasks(dirs=dirs)
        older = app.older_tasks(tasks, dirs)
        # pc1 already has 40 >= 20 tasks: nothing more; pc2: its 10, from most recent to oldest
        self.assertEqual([t["id"] for t in older], list(reversed(self.old)))
        self.assertTrue(all(t["machine"] == "pc2" for t in older))
        q = next(t for t in older if t["id"] == self.old[3])
        self.assertEqual(q["state"], "needs_input")
        self.assertTrue(q["answered"], "réponse parmi les 40 récentes")
        self.assertFalse(next(t for t in older if t["id"] == self.old[2])["answered"])
        for k in ("id", "title", "project", "state", "age", "duration", "ended_ago", "files"):
            self.assertIn(k, older[0])

    def test_limite_par_machine(self):
        dirs = app.task_dirs()
        older = app.older_tasks(app.list_tasks(dirs=dirs), dirs, per=3)
        self.assertEqual([t["id"] for t in older], list(reversed(self.old))[:3])

    def test_cache_et_relecture(self):
        dirs = app.task_dirs()
        tasks = app.list_tasks(dirs=dirs)
        first = {t["id"]: t for t in app.older_tasks(tasks, dirs)}
        self.assertIn(self.old[0], app._OLD_ROWS)
        again = {t["id"]: t for t in app.older_tasks(tasks, dirs)}
        self.assertEqual(first[self.old[5]]["state"], again[self.old[5]]["state"])
        self.assertGreaterEqual(again[self.old[5]]["age"], first[self.old[5]]["age"])
        # the task changes (output rewritten as a failure): read again
        d = app.dispatch.TASKS / self.old[5]
        (d / "exit").write_text("1")
        os.utime(d / "exit", ns=(time.time_ns(), time.time_ns() + 10**9))
        self.assertEqual({t["id"]: t for t in app.older_tasks(tasks, dirs)}[self.old[5]]["state"], "failed")
        (d / "exit").write_text("0")

    def test_dossier_disparu_retire_du_cache(self):
        dirs = app.task_dirs()
        tasks = app.list_tasks(dirs=dirs)
        app.older_tasks(tasks, dirs)
        app._OLD_ROWS["1201-000000-dead"] = ((), {}, 0, 0)
        app.older_tasks(tasks, dirs)
        self.assertNotIn("1201-000000-dead", app._OLD_ROWS)


def mouse(b, x, y, kind="click", to=None):
    """Real left click (or drag to `to`): pointerdown -> drag capture -> pointerup -> click."""
    b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
    b.page("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", buttons=1, clickCount=1)
    if to:
        for i in range(1, 6):
            b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x + (to[0] - x) * i / 5, y=y + (to[1] - y) * i / 5, button="left", buttons=1)
        x, y = to
    b.page("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", buttons=0, clickCount=1)
    time.sleep(0.3)


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestFicheNavigateur(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        home = self.s.home
        (home / "tasks").mkdir(parents=True)
        (home / "config.json").write_text(json.dumps({
            "machines": {"labo": {"host": "local", "shell": "posix", "claude": "true", "transport": "local", "place": "Labo"}},
            "projects": {"proj": {"machine": "labo", "path": str(home), "notes": "", "permission_mode": "auto"}}}), encoding="utf-8")
        for i in range(8):
            tid = f"1201-{100000 + i:06d}-{i:04x}"
            d = home / "tasks" / tid
            d.mkdir()
            started = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 7200 + i))
            (d / "meta.json").write_text(json.dumps({"task_id": tid, "project": "proj", "machine": "labo", "started": started,
                                                     "prompt_preview": f"Tâche {i}"}), encoding="utf-8")
            (d / "out.json").write_text(json.dumps({"type": "result", "result": "Fait.", "is_error": False}), encoding="utf-8")
            (d / "exit").write_text("0")
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="hist-pc-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def at(self, sel):
        """Visible center of the element, and checks that no other element covers it."""
        r = self.b.js(f"""(() => {{ const e = document.querySelector({json.dumps(sel)}); if (!e) return null;
          if (e.closest('.m-low')) e.scrollIntoView({{ block: 'nearest' }}); // the card keeps its size: its lists scroll
          const r = e.getBoundingClientRect(), x = r.x + Math.min(r.width / 2, 40), y = r.y + r.height / 2;
          const hit = document.elementFromPoint(x, y); return [x, y, !!hit && e.contains(hit)]; }})()""")
        self.assertIsNotNone(r, sel)
        self.assertTrue(r[2], f"{sel} recouvert par " + str(self.b.js(f"document.elementFromPoint({r[0]}, {r[1]})?.closest('[data-obj]')?.dataset.obj + ' ' + document.elementFromPoint({r[0]}, {r[1]})?.className")))
        return r[0], r[1]

    def test_clics_de_la_fiche(self):
        b = self.b
        b.screen(1500, 950)
        b.goto(self.s.base + "/")
        own_cards(b, 1)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")
        b.js("centerOn('m:labo')")
        time.sleep(1.2)
        hist, tab, mtab = '[data-mhist="labo"]', '[data-obj="m:labo"] .m-tab[data-mtab=tasks]', '[data-obj="m:labo"] .m-tab[data-mtab=meets]'
        shown = lambda sel: b.js(f"!document.querySelector('{sel}').hidden")  # noqa: E731
        self.assertFalse(shown(hist), "replié par défaut")
        self.assertFalse(shown('[data-obj="m:labo"] .m-meet'), "replié par défaut")
        # Tasks tab: click -> unfolded; click again -> folded
        mouse(b, *self.at(tab))
        self.assertTrue(shown(hist), "l'onglet « Tâches » ne se déplie pas")
        self.assertEqual(b.js(f"document.querySelector('{tab}').getAttribute('aria-selected')"), "true")
        self.assertEqual(b.js(f"document.querySelectorAll('{hist} .hist-it').length"), 5)
        mouse(b, *self.at(tab))
        self.assertFalse(shown(hist))
        # Exclusive tabs: Meetings open, then Tasks -> Meetings folded; the « + Réunion » button on the same line
        mouse(b, *self.at(mtab))
        self.assertTrue(shown('[data-obj="m:labo"] .m-meet'))
        mid = lambda sel: b.js(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return r.top + r.height / 2; }})()")  # noqa: E731
        self.assertLess(abs(mid(tab) - mid('[data-meet-new="labo"]')), 12, "onglets et « + Réunion » sur une ligne")
        mouse(b, *self.at(tab))
        self.assertTrue(shown(hist))
        self.assertFalse(shown('[data-obj="m:labo"] .m-meet'))
        self.assertTrue(b.js("mhOpen.has('labo') && !meetOldOpen.has('tab:labo')"))
        # See more (3) then Collapse
        mouse(b, *self.at("[data-mhist-more=\"labo\"]"))
        b.wait(f"document.querySelectorAll('{hist} .hist-it').length === 8")
        mouse(b, *self.at("[data-mhist-less=\"labo\"]"))
        b.wait(f"document.querySelectorAll('{hist} .hist-it').length === 5")
        self.assertTrue(shown(hist), "reste déplié après le re-rendu")
        # Task row -> task window
        tid = b.js(f"document.querySelector('{hist} .hist-it').dataset.openTask")
        mouse(b, *self.at(f'{hist} .hist-it[data-open-task="{tid}"]'))
        b.wait(f"!!document.querySelector('[data-obj=\"t:{tid}\"]')")
        mouse(b, *self.at(f'[data-obj="t:{tid}"] .win-x'))  # laid over the card: closed by its cross
        self.assertFalse(b.js(f"!!document.querySelector('[data-obj=\"t:{tid}\"]')"))
        b.js("centerOn('m:labo')")
        time.sleep(1.2)
        # Recent end of the project (no more project key since the "Banner and drawer" redesign) -> its task window
        rid = b.js("document.querySelector('[data-obj=\"m:labo\"] .prow.recent').dataset.task")
        mouse(b, *self.at(f'[data-obj="m:labo"] .prow.recent[data-task="{rid}"]'))
        b.wait(f"!!document.querySelector('[data-obj=\"t:{rid}\"]')")
        b.js(f"closeWin('t:{rid}')")
        b.js("centerOn('m:labo')")
        time.sleep(1.2)
        # PC name: click -> the input area talks about the PC
        mouse(b, *self.at('[data-rename="labo"]'))
        b.wait("document.getElementById('msg').value.startsWith('Sur ce PC (Labo), ')")
        b.js("centerOn('m:labo')")
        time.sleep(1.2)
        # Renaming: Shift + click on the name -> field; Esc cancels
        x, y = self.at('[data-rename="labo"]')
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", buttons=1, clickCount=1, modifiers=8)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", buttons=0, clickCount=1, modifiers=8)
        time.sleep(0.3)
        self.assertTrue(b.js("!!document.querySelector('[data-obj=\"m:labo\"] .eng-in')"))
        b.page("Input.dispatchKeyEvent", type="rawKeyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)
        b.wait("!!document.querySelector('[data-rename=\"labo\"]')")
        # Drag the card: grabbed on an inert area, it moves (and the summary does not capture the drag)
        before = b.js("pos['m:labo'].slice()")
        x, y = self.at('[data-obj="m:labo"] .m-head')
        mouse(b, x, y, to=(x + 120, y + 60))
        after = b.js("pos['m:labo'].slice()")
        self.assertGreater(abs(after[0] - before[0]) + abs(after[1] - before[1]), 50, "la fiche ne se déplace plus")
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
