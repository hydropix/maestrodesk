"""Card « Machines » (web/static/pc-list.js): one row per PC and a pane. The order is the user's (mouse, keyboard, kept after
a reload, a new PC last); three tasks that start move nothing; a PC leaves for its own card and comes back to its row; the
places of the cards of before « Machines » stay in the layout. Test desk on another port, fake data, headless Chromium.
Screenshots: MAESTRO_SHOTS=<folder> python3 -m unittest tests.test_machines_card"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401
import base64
import json
import tempfile
import time
import unittest
from pathlib import Path

import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server)
from test_cartes_pc import task  # noqa: E402

SHOTS = os.environ.get("MAESTRO_SHOTS")
PCS = ["atelier", "bureau", "cave", "dortoir"]
ORDER = "[...document.querySelectorAll('.pcs-ln')].map((e) => e.dataset.pc)"
RECTS = """[...document.querySelectorAll('.pcs,.pcs-ln,.pcs-pane,.pcs-pane .pcs-body,.pcs-ft')].map((e) => { const r = e.getBoundingClientRect();
  return [e.className.split(' ')[0], Math.round(r.x * 10), Math.round(r.y * 10), Math.round(r.width * 10), Math.round(r.height * 10)]; })"""
ROWS_PH = "[...document.querySelectorAll('.pcs-ln')].map((e) => [e.dataset.pc, e.offsetTop, e.offsetHeight])"


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class MachinesCard(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        self.addCleanup(self.s.close)
        (self.s.home / "tasks").mkdir(parents=True)
        self.config(PCS)
        task(self.s.home, 1, "p-atelier", "atelier", "Rendu des planches", running=True, age=600)
        self.s.start()
        prof = tempfile.TemporaryDirectory(prefix="machines-card-")
        self.addCleanup(prof.cleanup)
        self.b = tl.Cdp(prof.name)
        self.addCleanup(self.b.close)

    def config(self, names):
        (self.s.home / "config.json").write_text(json.dumps({
            "machines": {m: {"host": "local", "shell": "posix", "claude": "true", "transport": "local", "place": m.capitalize()} for m in names},
            "projects": {f"p-{m}": {"machine": m, "path": str(self.s.home), "notes": ""} for m in names}}), encoding="utf-8")

    def load(self, n=len(PCS), z=1):
        self.b.screen(1500, 950)
        self.b.goto(self.s.base + "/")
        self.b.wait(f"document.querySelectorAll('.pcs-ln').length === {n} && layoutReady")
        self.view(z)

    def view(self, z):
        self.b.js(f"stopAnim(); V.z = {z}; V.x = 60 - pos.pcs[0] * {z}; V.y = 60 - pos.pcs[1] * {z}; applyView(); 1")
        self.b.settle()

    def saved(self):
        """Waits for the layout to be on the server -> it."""
        self.b.wait("!saveTimer && !MaestroLayout.sync.pending && !MaestroLayout.sync.busy", 15)
        return self.s.layout_of()

    def shot(self, name):
        if SHOTS:
            Path(SHOTS, name + ".png").write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

    def center(self, sel):
        x, y, hit = self.b.js(f"""(() => {{ const e = document.querySelector({json.dumps(sel)}), r = e.getBoundingClientRect(), x = r.x + r.width / 2, y = r.y + r.height / 2;
          return [x, y, e.contains(document.elementFromPoint(x, y))]; }})()""")
        self.assertTrue(hit, "élément couvert : " + sel)
        return x, y

    def ev(self, kind, x, y):
        self.b.page("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="none" if kind == "mouseMoved" and not self.down else "left", buttons=int(self.down), clickCount=0 if kind == "mouseMoved" else 1)

    down = False

    def press(self, x, y):
        self.ev("mouseMoved", x, y)
        self.down = True
        self.ev("mousePressed", x, y)

    def release(self, x, y):
        self.down = False
        self.ev("mouseReleased", x, y)

    def click(self, sel):
        x, y = self.center(sel)
        self.press(x, y)
        self.release(x, y)

    def key(self, key, code):
        for ty in ("rawKeyDown", "keyUp"):
            self.b.page("Input.dispatchKeyEvent", type=ty, key=key, code=key, windowsVirtualKeyCode=code)

    def row(self, name, sub=""):
        return f".pcs-ln[data-pc={name}] {sub}".strip()

    def test_three_tasks_move_nothing(self):
        self.load()
        size = self.b.js("[objs.get('pcs').offsetWidth, objs.get('pcs').offsetHeight]")
        self.assertEqual(size, [1000, 560])
        for w in (1000, 1560, 460):  # beside the list, two panes, under the list
            with self.subTest(width=w):
                self.b.js(f"objs.get('pcs').style.width = '{w}px'; pcsFit(); 1")
                self.b.settle()
                before = self.b.js(RECTS)
                n = self.b.js("document.querySelectorAll('.pcs-pane .pcs-t').length")
                ids = [task(self.s.home, 10 * w + i, p, m, f"Tâche {i}", running=True, age=5) for i, (p, m) in enumerate((("p-atelier", "atelier"), ("p-atelier", "atelier"), ("p-cave", "cave")))]
                self.b.wait(f"D.tasks.some((t) => t.id === '{ids[2]}') && document.querySelectorAll('.pcs-pane .pcs-t').length === {n + 2}", 20)
                self.b.settle()
                self.assertEqual(self.b.js(RECTS), before, "la fiche, ses lignes et son volet restent où ils sont")
                self.assertEqual(self.b.js(ORDER), PCS)
                self.shot(f"machines-trois-taches-{w}")
                for i in ids:  # they end: same places again
                    d = self.s.home / "tasks" / i
                    (d / "out.json").write_text(json.dumps({"type": "result", "result": "Fait.", "is_error": False}), encoding="utf-8")
                    (d / "exit").write_text("0")
                self.b.wait(f"D.tasks.find((t) => t.id === '{ids[2]}').state === 'done'", 20)
                self.b.settle()
                self.assertEqual(self.b.js(RECTS), before)

    def test_drag_of_a_row(self):
        """At another zoom than 1, with readings in the middle; the card does not move; the click that ends it chooses nothing."""
        self.load(z=0.7)
        place = self.b.js("[...pos.pcs]")
        x, y = self.center(self.row("dortoir", ".pcs-cn"))
        _, top = self.center(self.row("bureau", ".pcs-cn"))
        self.press(x, y)
        self.ev("mouseMoved", x, y - 10)
        self.ev("mouseMoved", x, top - 8)
        self.assertEqual(self.b.js("[pcs.drag.moved, pcs.drag.to, laySafe()]"), [True, 1, False], "ni rechargement de la page pendant le geste")
        # a reading comes: new task, new PC. The row stays in the hand
        self.b.js("""window.__ln = document.querySelector('.pcs-ln[data-pc=dortoir]'); window.__tf = __ln.style.transform;
          D.machines.push({ ...D.machines[0], name: 'etage', place: 'Etage' }); D.machines[0].place = 'Atelier bis'; pcsRedraw(); 1""")
        self.assertEqual(self.b.js("[__ln.isConnected, __ln.style.transform === __tf && __tf !== '', __ln.classList.contains('lift')]"), [True, True, True])
        self.assertEqual(self.b.js("document.querySelector('.pcs-ln .eng').textContent"), "Atelier bis", "les autres lignes se mettent à jour")
        self.shot("machines-glisser")
        self.release(x, top - 8)
        want = ["atelier", "dortoir", "bureau", "cave"]
        self.assertEqual([n for n in self.b.js(ORDER) if n != "etage"], want)
        self.assertEqual(self.b.js("[pcs.sel, pcs.drag, document.querySelector('.pcs-ln.lift')]"), ["atelier", None, None])
        self.assertEqual(self.b.js("[...pos.pcs]"), place, "la fiche n'a pas bougé")
        self.assertEqual(self.b.js("[...document.querySelectorAll('.pcs-ln')].some((e) => e.style.transform)"), False)
        self.b.wait("document.querySelectorAll('.pcs-ln').length === 4", 10)  # the real reading: the invented PC is gone
        self.assertEqual([n for n in self.saved()["pcs"]["order"] if n != "etage"], want)
        # Escape: nothing changes
        time.sleep(0.5)
        x, y = self.center(self.row("atelier", ".pcs-cn"))
        self.press(x, y)
        self.ev("mouseMoved", x, y + 90)
        self.assertTrue(self.b.js("pcs.drag.moved"))
        self.key("Escape", 27)
        self.release(x, y + 90)
        self.assertEqual(self.b.js(ORDER), want)
        # a plain click chooses the PC
        time.sleep(0.5)
        self.click(self.row("cave", ".pcs-cn"))
        self.assertEqual(self.b.js("[pcs.sel, document.querySelector('.pcs-pane').dataset.pcPane]"), ["cave", "cave"])
        self.load()
        self.assertEqual(self.b.js(ORDER), want, "gardé après rechargement")

    def test_keyboard_then_a_new_machine_last(self):
        self.load()
        self.b.js(f"document.querySelector('{self.row('cave', '.pcs-grab')}').focus(); 1")
        self.key("ArrowUp", 38)
        self.key("ArrowUp", 38)
        self.key("ArrowUp", 38)  # already first
        self.assertEqual(self.b.js(ORDER), ["cave", "atelier", "bureau", "dortoir"])
        self.assertTrue(self.b.js(f"document.activeElement === document.querySelector('{self.row('cave', '.pcs-grab')}')"), "le focus suit la ligne")
        self.assertIn("1 sur 4", self.b.js("document.querySelector('.pcs-live').textContent"))
        self.assertEqual(self.b.js("pcs.sel"), "atelier", "le volet ne change pas")
        # rows: arrows move the focus, Enter chooses
        self.b.js(f"document.querySelector('{self.row('cave')}').focus(); 1")
        self.key("ArrowDown", 40)
        self.key("ArrowDown", 40)
        self.key("Enter", 13)
        self.assertEqual(self.b.js("[pcs.sel, pcs.prev]"), ["bureau", "atelier"])
        self.saved()
        # a PC registered in the middle of the others comes last; one that leaves and comes back finds its place again
        self.config(["atelier", "aaa", "bureau", "dortoir"])
        self.load()
        self.assertEqual(self.b.js(ORDER), ["atelier", "bureau", "dortoir", "aaa"])
        self.b.js("save()")
        self.saved()
        self.config(["aaa"] + PCS)
        self.load(5)
        self.assertEqual(self.b.js(ORDER), ["cave", "atelier", "bureau", "dortoir", "aaa"])

    def test_detached_then_put_back(self):
        # layout of before « Machines »: its cards had a place, which is still there afterwards
        old = {"pos": {"console": [760, 200], **{f"m:{m}": [60 + 20 * i, 1400 + 700 * i] for i, m in enumerate(PCS)}}, "wins": {}, "order": [f"m:{m}" for m in PCS] + ["console"]}
        self.s.layout.parent.mkdir(parents=True, exist_ok=True)
        self.s.layout.write_text(json.dumps({"version": 1, "layouts": {"desktop": {"at": "2026-01-01T00:00:00.000000+00:00", "layout": old}}}), encoding="utf-8")
        self.load()
        self.assertEqual(self.b.js("[...objs.keys()].filter((k) => k.startsWith('m:'))"), [])
        self.assertFalse(self.b.js("(() => { const a = rectOf('pcs'), c = rectOf('console'); return a.x < c.x + c.w && a.x + a.w > c.x && a.y < c.y + c.h && a.y + a.h > c.y; })()"), "pas sur la console")
        rows = self.b.js(RECTS)[:5]
        self.click(self.row("bureau", ".pcs-cn"))
        self.click(".pcs-pane [data-pcs-out=bureau]")
        self.b.wait("objs.has('m:bureau') && !T")
        self.assertEqual(self.b.js("pos['m:bureau']"), old["pos"]["m:bureau"], "à sa place d'avant")
        self.assertEqual(self.b.js("[pcs.sel !== 'bureau', document.querySelectorAll('[data-pc-pane=bureau]').length]"), [True, 0])
        self.assertEqual(self.b.js(ORDER), PCS, "sa ligne reste")
        self.b.js("""(() => { const e = objs.get('m:bureau'); sizes['m:bureau'] = [640, 480]; pcsOwnSize('m:bureau', e); save(); })()""")
        lay = self.saved()
        self.assertEqual([lay["pcs"]["out"], {k: lay["pos"][k] for k in old["pos"] if k.startswith("m:")}], [["bureau"], {k: v for k, v in old["pos"].items() if k.startswith("m:")}])
        self.load()
        self.assertEqual(self.b.js("[objs.get('m:bureau').offsetWidth, objs.get('m:bureau').offsetHeight]"), [640, 480])
        self.assertEqual(self.b.js(RECTS)[:5], rows)
        self.shot("machines-detachee")
        # put back from its row: the pane shows it, its row has not moved
        self.click(self.row("bureau", "[data-pcs-back]"))
        self.assertEqual(self.b.js("[objs.has('m:bureau'), document.querySelector('.pcs-pane').dataset.pcPane, pos['m:bureau']]"), [False, "bureau", old["pos"]["m:bureau"]])
        self.assertEqual(self.b.js(ORDER), PCS)
        self.assertEqual(self.saved()["pcs"]["out"], [])

    def test_size_and_place_kept(self):
        self.load()
        x, y = self.center(".pcs > .win-rs")
        self.press(x, y)
        self.ev("mouseMoved", x + 100, y + 60)
        self.release(x + 100, y + 60)
        size = self.b.js("[objs.get('pcs').offsetWidth, objs.get('pcs').offsetHeight]")
        self.assertEqual(size, [1100, 620])
        x, y = self.center(".pcs > .grip")
        self.press(x, y)
        self.ev("mouseMoved", x + 40, y + 80)
        self.release(x + 40, y + 80)
        lay = self.saved()
        self.assertEqual(lay["sizes"]["pcs"], size)
        self.load()
        self.assertEqual(self.b.js("[objs.get('pcs').offsetWidth, objs.get('pcs').offsetHeight, ...pos.pcs]"), size + lay["pos"]["pcs"])

    def test_pane_keeps_scroll_and_rename(self):
        for i in range(12):
            task(self.s.home, 100 + i, "p-atelier", "atelier", f"Tâche longue {i}", running=True, age=100 + i)
        self.load()
        self.b.wait("document.querySelectorAll('.pcs-pane .pcs-t').length === 13", 15)
        self.b.js("document.querySelector('.pcs-body').scrollTop = 120; window.__body = document.querySelector('.pcs-body'); 1")
        self.b.js("D.tasks.find((t) => t.title === 'Tâche longue 3').title = 'Autre titre'; pcsRedraw(); 1")
        self.assertEqual(self.b.js("[__body.isConnected, __body.scrollTop]"), [True, 120])
        self.b.js(f"document.querySelector('{self.row('cave', '.eng-btn')}').dispatchEvent(new MouseEvent('click', {{ bubbles: true, shiftKey: true }})); 1")
        self.b.js("document.querySelector('.pcs-ln .eng-in').value = 'Sous-sol'; pcsRedraw(); 1")
        self.assertEqual(self.b.js("document.querySelector('.pcs-ln .eng-in').value"), "Sous-sol", "le champ reste pendant une lecture")
        self.key("Enter", 13)
        self.b.wait(f"document.querySelector('{self.row('cave', '.eng-btn')}')?.textContent === 'Sous-sol'", 15)

    def test_phone_takes_the_order_of_the_desk(self):
        self.load()
        self.b.js("pcsPut('dortoir', 0); 1")
        self.saved()
        self.b.screen(390, 844, mobile=True)
        self.b.goto(self.s.base + "/")
        self.b.wait("isPhone() && document.querySelectorAll('.pcs-ln').length === 4")
        self.b.js("phOpen('pc'); 1")
        self.b.wait(f"{ORDER}[0] === 'dortoir'", 10)
        self.assertEqual(self.b.js("document.querySelectorAll('.pcs-pane, .pcs-grab').length"), 0)
        self.shot("machines-telephone")
        before = self.b.js(ROWS_PH)
        i = task(self.s.home, 71, "p-cave", "cave", "Tâche", running=True, age=5)
        self.b.wait(f"D.tasks.some((t) => t.id === '{i}') && !!document.querySelector('.pcs-ln[data-pc=cave] .pcs-cn')", 20)
        self.b.settle()
        self.assertEqual(self.b.js(ROWS_PH), before, "une tâche qui arrive ne décale pas la liste du téléphone")
        for w in (390, 360):  # nor do longer figures
            with self.subTest(width=w):
                self.b.screen(w, 844, mobile=True)
                self.b.settle()
                r = self.b.js(f"""(() => {{ const read = () => {ROWS_PH}, e = document.querySelector('.pcs-ln .pcs-tx'), a = read();
                  e.innerHTML = 'CPU <b>100 %</b>, mém. <b>100 %</b>, VRAM <b>100 %</b>, disque <b>96,0 Go</b>';
                  return [a, read(), e.scrollHeight <= e.clientHeight && e.scrollWidth <= e.clientWidth]; }})()""")
                self.assertEqual(r[0], r[1])
                self.assertTrue(r[2], "chiffres coupés")


if __name__ == "__main__":
    unittest.main()
