"""Card « Machines » (web/static/pc-list.js): one row per PC and a pane. The order is the user's (mouse, keyboard, kept after
a reload, a new PC last); three tasks that start move nothing; a PC leaves for its own card and comes back to its row; the
places of the cards of before « Machines » stay in the layout; a detached PC never lands on another window, except dropped there
by hand; a row has no button and its pane repeats only the name and the quotas, open on its tasks. Test desk on another port, fake data, headless Chromium.
Screenshots: MAESTRO_SHOTS=<folder> python3 -m unittest tests.test_machines_card"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401
import base64
import json
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import desk_src  # noqa: E402
import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server)
from test_cartes_pc import task  # noqa: E402

SHOTS = os.environ.get("MAESTRO_SHOTS")
PCS = ["atelier", "bureau", "cave", "dortoir"]
ORDER = "[...document.querySelectorAll('.pcs-ln')].map((e) => e.dataset.pc)"
RECTS = """[...document.querySelectorAll('.pcs,.pcs-ln,.pcs-pane,.pcs-pane .pcs-body,.pcs-ft')].map((e) => { const r = e.getBoundingClientRect();
  return [e.className.split(' ')[0], Math.round(r.x * 10), Math.round(r.y * 10), Math.round(r.width * 10), Math.round(r.height * 10)]; })"""
ROWS_PH = "[...document.querySelectorAll('.pcs-ln')].map((e) => [e.dataset.pc, e.offsetTop, e.offsetHeight])"


# pc-list.js alone: objects are plain rectangles [x, y, w, h]
PLACE_JS = """const world = { querySelector: () => null }, D = { machines: [] }, sigs = {}, objs = new Map(), pos = {}, sizes = {}, went = [];
const rectOf = (id) => ({ x: pos[id][0], y: pos[id][1], w: objs.get(id).w, h: objs.get(id).h });
%s
renderMachines = () => {}; pcsGo = (id) => went.push(id);
function run(windows, old, size) {
  objs.clear(); for (const k in pos) delete pos[k]; for (const k in sizes) delete sizes[k];
  for (const [id, [x, y, w, h]] of Object.entries(windows)) { pos[id] = [x, y]; objs.set(id, { w, h, querySelector: () => null }); }
  if (old) pos['m:cave'] = old;
  if (size) sizes['m:cave'] = size;
  pcs.out.clear(); pcsOut('cave', true);
  const at = pos['m:cave'], others = Object.fromEntries(Object.entries(pos).filter(([k]) => k !== 'm:cave'));
  return { at, others, out: [...pcs.out], went: went.splice(0) };
}
console.log(JSON.stringify(%s.map((a) => run(...a))));"""


@unittest.skipUnless(shutil.which("node"), "node absent")
class DetachedPlace(unittest.TestCase):
    """Place of a PC being detached, without a browser."""
    PCS_AT = [0, 0, 1000, 560]

    def detach(self, *cases):
        src = (desk_src.STATIC / "pc-list.js").read_text(encoding="utf-8").replace("'use strict';", "", 1)
        src = src.replace("const pcsGo =", "var pcsGo =", 1)
        js = "var renderMachines = () => {}, save = () => {};\n" + PLACE_JS % (src, json.dumps(cases))
        r = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        for (windows, *_), got in zip(cases, out):
            self.assertEqual(got["others"], {k: v[:2] for k, v in windows.items()}, "aucune autre fenêtre ne bouge")
            self.assertEqual([got["out"], got["went"]], [["cave"], ["m:cave"]])
        return [got["at"] for got in out]

    def assertFree(self, at, windows, size=(580, 620)):
        for k, (x, y, w, h) in windows.items():
            self.assertFalse(at[0] < x + w and at[0] + size[0] > x and at[1] < y + h and at[1] + size[1] > y, f"{at} sur {k}")

    def test_free_place_taken_again_as_it_was(self):
        """Not even snapped to the grid; its own size counts: next to a window without touching it."""
        w = {"pcs": self.PCS_AT}
        self.assertEqual(self.detach([w, [1507, 33]], [w, [1000, 0]], [w, [-433, 0], [433, 400]]), [[1507, 33], [1000, 0], [-433, 0]])

    def test_taken_place_left_for_a_free_one(self):
        w = {"pcs": self.PCS_AT}
        both = {**w, "console": [1040, 0, 700, 900]}
        full = {**both, "a": [-700, 0, 700, 900], "b": [0, 600, 1000, 700], "c": [0, -700, 1000, 660]}
        cases = [[w, [200, 100]], [both, [1300, 200]], [full, [200, 100]], [both, [-450, 0], [500, 900]]]
        for (windows, old, *size), at in zip(cases, self.detach(*cases)):
            with self.subTest(old=old, windows=list(windows)):
                self.assertNotEqual(at, old)
                self.assertFree(at, windows, *size)


# Row, pane, own card and phone panel as HTML: the real scripts, the rest of the desk stubbed
PANE_JS = """const TEXTS = %s, FILES = %s, D = %s;
const i18n = { locale: 'fr-FR', many: (n) => n > 1, t: (k, ...a) => { if (!(k in TEXTS)) throw new Error('texte ' + k); return TEXTS[k].replace(/\\{(\\d)\\}/g, (_, i) => a[+i]); } };
const document = { querySelector: () => null }, window = {}, world = {}, sigs = {}, isMach = () => false;
const mhOpen = new Set(), meetOldOpen = new Set(), WIN_ICO = { meet: '' }, MOD = { cards: [], notes: [] };
let phone = false;
const isPhone = () => phone, archived = (t) => t.state !== 'running', taskTitle = (t) => t.title, dur = (s) => s + ' s', meetLive = (x) => x.state === 'open', meetsHtml = () => '[réunions]';
const histRow = (t) => '[ligne ' + t.id + ']', blkDoneBtn = (id) => '[fait ' + id + ']', blkIco = () => '';
const taskAsks = (t) => t.state === 'needs_input' && !t.answered;
eval(FILES.join('\\n') + `
  const out = {}, m = (n) => D.machines.find((x) => x.name === n), row = (n) => pcsRowHtml(m(n), machFacts(m(n)));
  for (const { name } of D.machines) out[name] = { row: row(name), pane: paneHtml(m(name)), own: machineHtml(m(name)) };
  pcs.tabs.set('pris', 'meets'); out.meets = paneHtml(m('pris'));
  pcs.tabs.set('pris', 'idle'); out.idle = paneHtml(m('pris')); pcs.tabs.clear();
  phone = true; out.phone = paneHtml(m('pris'));
  console.log(JSON.stringify(out));`);"""


@unittest.skipUnless(shutil.which("node"), "node absent")
class PaneContent(unittest.TestCase):
    """What the row, the pane, the own card and the phone panel say, without a browser."""

    @classmethod
    def setUpClass(cls):
        now, g = time.time(), 2 ** 30
        res = {"at": now, "cpu": 58, "hist": [[0, 81, 64, 72]] + [[0, 58, 64, 72]] * 3, "ram": {"used": 41 * g, "total": 64 * g}, "commit": {"used": 10 * g, "total": 90 * g},
               "gpus": [{"util": 72, "mem_used": 14 * 1024, "mem_total": 24 * 1024, "temp": 79, "name": "Carte"}],
               "disks": [{"id": "C:", "size": 1000 * g, "free": 412 * g}, {"id": "D:", "size": 1000 * g, "free": 700 * g}]}
        quota = {"at": now, "five_hour": {"used": .46, "resets": now + 7600}, "seven_day": {"used": .31, "resets": now + 3 * 86400}}
        pc = lambda name, **kw: {"name": name, "account": "compte", "projects": [], "quota": quota, "metrics": res, "health": {}, **kw}
        t = lambda i, m, state, **kw: {"id": i, "project": "p", "machine": m, "title": "Titre " + i, "state": state, "age": 60, "duration": 60, **kw}
        data = {"machines": [pc("libre"), pc("eteint", metrics={**res, "offline": True, "at": now - 7200}), pc("pris", running=1, metrics={**res, "cpu": 97, "hist": [[0, 97, 64, 72]] * 4})],
                "tasks": [t("t1", "pris", "running"), t("t2", "pris", "running", blocked={"action": "Brancher la tablette", "since": now - 60}), t("t3", "pris", "done"), t("t4", "libre", "done")], "older": [], "meetings": []}
        root = desk_src.STATIC.parent.parent
        files = [(desk_src.STATIC / f).read_text(encoding="utf-8").replace("'use strict';", "", 1) for f in ("desk-dom.js", "seuils.js", "pc-gauges.js", "pc-cards.js", "pc-list.js")]
        js = PANE_JS % ((root / "i18n" / "fr.json").read_text(encoding="utf-8"), json.dumps(files), json.dumps(data))
        r = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, encoding="utf-8", timeout=30)
        assert r.returncode == 0, r.stderr
        cls.out = json.loads(r.stdout)

    def test_pane_has_quotas_and_no_resource(self):
        for name in ("libre", "eteint", "pris"):
            with self.subTest(pc=name):
                pane = self.out[name]["pane"]
                self.assertIn("5 h <b>46 %</b>", pane)
                self.assertIn("sem. <b>31 %</b>", pane)
                self.assertEqual(pane.count('class="q-r">↻ '), 2, "les deux remises à zéro")
                for word in ("CPU", "VRAM", "GPU", "Mémoire", "C:", "Go", "m-res", 'class="dial', "Au travail", "Au repos"):
                    self.assertNotIn(word, pane)

    def test_details_on_hover_of_the_row(self):
        for name, words in (("libre", ("pic sur 30 min : 81 %", "Mémoire 41,0 / 64 Go", "VRAM 14,0 / 24 Go", "Carte : calcul 72 %", "79 °C", "C: 412 Go libres", "autres : D: 700 Go libres")), ("eteint", ("dernier relevé il y a 2 h",))):
            tips = " ".join(re.findall(r'title="([^"]*)"', self.out[name]["row"])).replace("\u00a0", " ").replace("\u202f", " ")
            for word in words:
                self.assertIn(word, tips)

    def test_tasks_tab_by_default(self):
        sel = lambda html: re.findall(r'data-pcs-tab="(\w+)"[^>]*aria-selected="true"', html)
        for name in ("libre", "eteint", "pris"):
            self.assertEqual(sel(self.out[name]["pane"]), ["tasks"], name)
        self.assertEqual([sel(self.out[k]) for k in ("meets", "idle", "phone")], [["meets"], ["tasks"], ["tasks"]], "En veille vide : Tâches")
        self.assertIn("[ligne t4]", self.out["libre"]["pane"])
        self.assertIn("Aucune tâche récente", self.out["eteint"]["pane"])
        self.assertIn("[réunions]", self.out["meets"])
        self.assertNotIn("[ligne", self.out["meets"])

    def test_running_tasks_not_listed_twice(self):
        pane = self.out["pris"]["pane"]
        self.assertEqual([pane.count(f'data-task="{i}"') + pane.count(f"[ligne {i}]") for i in ("t1", "t2", "t3")], [1, 1, 1])
        self.assertNotIn("Aucune tâche récente", pane)

    def test_only_what_can_be_acted_on_in_the_pane(self):
        row, pane = self.out["pris"]["row"], self.out["pris"]["pane"]
        self.assertIn("Brancher la tablette", pane)
        self.assertEqual(pane.count("[fait t2]"), 1)
        self.assertNotIn("97 %", pane)  # the alert has no button: on the row, whole on hover
        self.assertRegex(row, r'class="pcs-av bk" title="[^"]*Brancher la tablette[^"]*CPU 97 %')
        self.assertNotIn("pcs-av", self.out["libre"]["pane"], "aucune ligne vide")

    def test_seen_without_the_list(self):
        """Own card and phone panel: quotas and resources stay."""
        for html in (self.out["pris"]["own"], self.out["phone"]):
            for word in ("46 %", "31 %", "CPU", "97 %", "412"):
                self.assertIn(word, html)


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

    def hold_readings(self):
        """No reading of /api/state from here (every 2 s, it replaces D): what the test writes in D stays. One under way ends first."""
        self.b.js("window.__poll = poll; poll = async () => {}; 1")
        self.b.wait("pollT !== 0")  # 0: a reading is running; the timer it sets calls the empty one
        self.b.js("clearTimeout(pollT); 1")

    def resume_readings(self):
        self.b.js("poll = window.__poll; poll(); 1")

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

    def key(self, key, code, alt=False):
        for ty in ("rawKeyDown", "keyUp"):
            self.b.page("Input.dispatchKeyEvent", type=ty, key=key, code=key, windowsVirtualKeyCode=code, modifiers=int(alt))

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
        self.hold_readings()  # the one in the middle is made by the test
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
        self.resume_readings()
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

    def drag(self, name, *to):
        """Holds the row of a PC and moves it to each of these points -> what the page says of the drop there."""
        x, y = self.center(self.row(name, ".pcs-cn"))
        self.press(x, y)
        self.ev("mouseMoved", x + 6, y)
        out = []
        for x, y in to:
            self.ev("mouseMoved", x, y)
            out.append(self.b.js("""(() => { const g = document.querySelector('.pcs-ghost'); return [pcs.drag.zone, pcs.drag.to, g && [g.offsetLeft, g.offsetTop, g.offsetWidth, g.offsetHeight],
              [...document.querySelectorAll('.pcs-ln')].some((e) => e.style.transform)]; })()"""))
        return out

    def test_drag_out_of_the_card(self):
        """Floor: own card where it is dropped, at its size, the view and the order as they were. Another window, Escape: nothing."""
        self.load(z=0.6)
        # the card on the right, the console under it, the floor on the left
        self.b.js("""(() => { const [x, y] = pos.pcs; pos.console = [x, y + 640]; placeObj('console'); V.x = 800 - x * V.z; V.y = 40 - y * V.z; applyView(); return 1; })()""")
        self.b.settle()
        state = "[V.x, V.y, V.z, pos.pcs, pos.console, pcs.sel, [...pcs.out], " + ORDER + "]"
        before = self.b.js(state)
        con = tuple(self.b.js("(() => { const r = document.querySelector('#o-console').getBoundingClientRect(); return [r.x + 80, r.y + 80]; })()"))
        floor = (150, 500)
        self.assertTrue(self.b.js("rcOnFloor(document.elementFromPoint(150, 500))"))
        # another window: nothing announced, nothing done
        self.assertEqual(self.drag("dortoir", con), [["none", 3, None, False]])
        self.release(*con)
        self.assertEqual(self.b.js(state), before)
        # floor, then Escape
        time.sleep(0.5)
        zone, to, ghost, slides = self.drag("dortoir", floor)[0]
        self.assertEqual([zone, to, ghost[2:], slides], ["floor", 3, [580, 620], False], "contour à la taille de la fiche, la liste ne bouge pas")
        self.shot("machines-glisser-dehors")
        self.key("Escape", 27)
        self.assertEqual(self.b.js("[pcs.drag, document.querySelectorAll('.pcs-ghost, .to-floor, .lift').length]"), [None, 0])
        self.release(*floor)
        self.assertEqual(self.b.js(state), before)
        # out, then back over the list: the order again
        time.sleep(0.5)
        x, y = self.center(self.row("bureau", ".pcs-cn"))
        got = self.drag("dortoir", floor, (x, y - 5))
        self.assertEqual([got[0][0], got[1]], ["floor", ["list", 1, None, True]])
        self.key("Escape", 27)
        self.release(x, y - 5)
        # dropped on the floor
        time.sleep(0.5)
        ghost = self.drag("dortoir", floor)[0][2]
        self.release(*floor)
        self.b.wait("objs.has('m:dortoir')")
        self.assertEqual(self.b.js(state), before[:6] + [["dortoir"], PCS])
        at = self.b.js("pos['m:dortoir']")
        self.assertEqual(at, ghost[:2], "là où le contour était")
        px, py = self.b.js("worldAt(150, 500)")
        self.assertTrue(at[0] <= px <= at[0] + 580 and at[1] <= py <= at[1] + 60, "sous le pointeur")
        self.assertTrue(self.b.js("document.activeElement.matches('[data-obj=\"m:dortoir\"] [data-pcs-back]')"))
        self.assertEqual(self.b.js("document.querySelectorAll('.pcs-ghost').length"), 0)
        self.shot("machines-lachee-sur-le-fond")
        # already out: its row no longer detaches
        time.sleep(0.5)
        self.assertEqual(self.drag("dortoir", (150, 120)), [["none", 3, None, False]])
        self.release(150, 120)
        self.assertEqual(self.b.js("pos['m:dortoir']"), at)
        self.assertEqual(self.saved()["pos"]["m:dortoir"], at)
        self.load()
        self.assertEqual(self.b.js("[pos['m:dortoir'], [...pcs.out]]"), [at, ["dortoir"]])

    HELD = """(() => { const g = document.querySelector('.pcs-ghost'), a = g?.getBoundingClientRect(), r = document.querySelector('.pcs-ln[data-pc=cave]').getBoundingClientRect(), e = objs.get('m:cave');
      return { back: !!g, onRow: !!g && ['x', 'y', 'width', 'height'].every((k) => Math.abs(a[k] - r[k]) < 1.5), marks: [document.querySelectorAll('.pcs.to-back').length, e.classList.contains('to-pcs')], at: [...pos['m:cave']] }; })()"""
    NOT_BACK = {"back": False, "onRow": False, "marks": [0, False]}

    def own_card(self, z=0.6):
        """« Machines » at the top left of the screen, the card of « cave » to its right -> where it is held."""
        self.load(z=z)
        self.b.js("pos.console = [pos.pcs[0], pos.pcs[1] + 1400]; placeObj('console'); pcsOut('cave', true, [pos.pcs[0] + 1300, pos.pcs[1] + 40]); 1")
        self.b.wait("objs.has('m:cave') && !T")
        self.view(z)
        return self.center("[data-obj='m:cave'] > .grip")

    def hold(self, frm, *to):
        """Takes the card there and moves it to each point -> what the page shows at each."""
        self.press(*frm)
        out = []
        for p in to:
            self.ev("mouseMoved", *p)
            out.append(self.b.js(self.HELD))
        return out

    def not_back(self, got):
        self.assertEqual({k: got[k] for k in self.NOT_BACK}, self.NOT_BACK)

    def over_pcs(self, dx=300, dy=200):
        return tuple(self.b.js(f"(() => {{ const r = pcs.el.getBoundingClientRect(); return [r.x + {dx}, r.y + {dy}]; }})()"))

    def test_card_dropped_on_machines(self):
        """Same end as « Put back »; the pointer decides, not the overlap; Escape brings the card back."""
        held = self.own_card()
        rows, at = self.b.js(ORDER), self.b.js("[...pos['m:cave']]")
        state = "[[...pcs.out], pos['m:cave'], mode, document.querySelectorAll('.pcs-ghost, .to-back, .to-pcs, .obj.lift').length]"
        over = self.over_pcs()
        # wide overlap, pointer beside « Machines »: an ordinary move
        edge = self.b.js("pcs.el.getBoundingClientRect().right")
        got = self.hold(held, (edge + 12, held[1] + 60))[0]
        self.not_back(got)
        self.assertTrue(self.b.js("(() => { const a = objs.get('m:cave').getBoundingClientRect(), b = pcs.el.getBoundingClientRect(); return a.left < b.right - 50 && a.top < b.bottom; })()"), "la fiche recouvre bien un bord")
        self.release(edge + 12, held[1] + 60)
        now = self.b.js("[...pos['m:cave']]")
        self.assertEqual(self.b.js(state), [["cave"], [round(v / 20) * 20 for v in got["at"]], None, 0])
        self.assertNotEqual(now, at)
        # over it, then out of it: the signs come and go
        held = self.center("[data-obj='m:cave'] > .grip")
        on, away = self.hold(held, over, (held[0], held[1] + 40))
        self.assertEqual([on["back"], on["onRow"], on["marks"]], [True, True, [1, True]])
        self.not_back(away)
        # Escape, over « Machines » then beside it
        self.ev("mouseMoved", *over)
        self.assertFalse(self.b.js("laySafe()"), "pas de rechargement pendant le geste")
        self.key("Escape", 27)
        self.assertEqual(self.b.js(state), [["cave"], now, None, 0])
        self.ev("mouseMoved", over[0] + 30, over[1])
        self.release(*over)
        self.assertEqual(self.b.js(state), [["cave"], now, None, 0], "le lâcher qui suit ne fait rien")
        self.hold(held, (held[0] + 60, held[1] + 90))
        self.key("Escape", 27)
        self.release(held[0] + 60, held[1] + 90)
        self.assertEqual(self.b.js(state), [["cave"], now, None, 0])
        # dropped, with a reading in the middle
        self.hold(held, over)
        self.b.js("D.machines[0].place = 'Atelier bis'; pcsRedraw(); 1")
        self.assertTrue(self.b.js(self.HELD)["back"])
        for th in ("light", "dark"):
            self.b.js(f"document.documentElement.setAttribute('data-theme', '{th}'); 1")
            self.b.settle()
            self.shot(f"machines-remettre-pendant-{th}")
        self.release(*over)
        self.assertEqual(self.b.js("[objs.has('m:cave'), pcs.sel, document.querySelector('.pcs-pane').dataset.pcPane, document.activeElement.dataset.pc]"), [False, "cave", "cave", "cave"])
        self.assertEqual(self.b.js(state), [[], now, None, 0], "sa place de fiche reste pour le prochain « Détacher »")
        self.assertEqual(self.b.js(ORDER), rows)
        self.assertEqual(self.b.js("document.querySelectorAll('.pcs-ln .pcs-mark').length"), 0)
        for th in ("light", "dark"):
            self.b.js(f"document.documentElement.setAttribute('data-theme', '{th}'); 1")
            self.b.settle()
            self.shot(f"machines-remettre-apres-{th}")
        lay = self.saved()
        self.assertEqual([lay["pcs"]["out"], lay["pcs"]["sel"], lay["pos"]["m:cave"]], [[], "cave", now])
        self.load()
        self.assertEqual(self.b.js("[objs.has('m:cave'), pcs.sel]"), [False, "cave"])

    def test_card_dropped_other_cases(self):
        """Another window in front of « Machines », several zooms, a row out of the view of the list, another page of the desk."""
        held = self.own_card(z=0.4)
        # the console over a part of « Machines »: there, an ordinary move; beside it, put back
        self.b.js("pos.console = [pos.pcs[0] + 500, pos.pcs[1] + 60]; placeObj('console'); toFront('console'); 1")
        front = self.over_pcs(250, 60)
        self.assertTrue(self.b.js(f"!!document.elementFromPoint({front[0]}, {front[1]}).closest('#o-console')"))
        behind, free = self.hold(held, front, self.over_pcs(60, 60))
        self.not_back(behind)
        self.assertTrue(free["back"] and free["onRow"])
        self.key("Escape", 27)
        self.release(*front)
        self.b.js("pos.console = [pos.pcs[0], pos.pcs[1] + 1400]; placeObj('console'); save(); 1")
        # a list that scrolls: the row comes into view
        self.b.js("pcs.el.style.height = '320px'; pcsPut('cave', 3); pcs.list.scrollTop = 0; 1")
        self.b.settle()
        self.assertTrue(self.b.js("pcs.list.scrollHeight > pcs.list.clientHeight + 20"))
        for z in (0.15, 0.4, 0.75):
            with self.subTest(zoom=z):
                self.b.js("pcs.list.scrollTop = 0; 1")
                self.view(z)
                held = self.center("[data-obj='m:cave'] > .grip")
                got = self.hold(held, self.over_pcs(200 * z, 150 * z))[0]
                self.assertTrue(got["back"] and got["onRow"], got)
                self.assertTrue(self.b.js("(() => { const a = pcs.rows.get('cave').getBoundingClientRect(), b = pcs.list.getBoundingClientRect(); return a.top >= b.top - 1 && a.bottom <= b.bottom + 1; })()"))
                self.key("Escape", 27)
                self.release(*held)
        self.saved()
        # another page opened before the drop: it takes the layout over when it is used again
        other = tempfile.TemporaryDirectory(prefix="machines-card-2-")
        self.addCleanup(other.cleanup)
        b2 = tl.Cdp(other.name)
        self.addCleanup(b2.close)
        b2.screen(1500, 950)
        b2.goto(self.s.base + "/")
        b2.wait("layoutReady && objs.has('m:cave')")
        over = self.over_pcs()
        self.hold(held, over)
        self.release(*over)
        self.assertEqual(self.saved()["pcs"]["out"], [])
        b2.js("layCheck(); 1")
        b2.wait("layoutReady && !!pcs.el && !objs.has('m:cave') && pcs.sel === 'cave'", 20)

    def test_card_put_back_with_a_finger(self):
        """Its handle; a second finger gives the card back; a touch taken away by the system puts nothing back."""
        held = self.own_card()
        over = self.over_pcs()
        self.b.page("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=2)
        touch = lambda kind, *pts: self.b.page("Input.dispatchTouchEvent", type=kind, touchPoints=[{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(pts)])
        at = self.b.js("[...pos['m:cave']]")
        for end in ("second", "touchCancel", "touchEnd"):
            with self.subTest(end=end):
                touch("touchStart", held)
                touch("touchMove", (held[0] - 40, held[1] + 20))
                touch("touchMove", over)
                self.b.wait("!!document.querySelector('.pcs-ghost')", 5)  # touch moves come with the next frame
                got = self.b.js(self.HELD)
                self.assertTrue(got["back"] and got["onRow"], got)
                if end == "second":
                    touch("touchStart", over, (over[0] + 100, over[1] + 300))
                    self.b.wait("!document.querySelector('.pcs-ghost')", 5)
                    self.not_back(self.b.js(self.HELD))
                    touch("touchEnd")
                    self.b.settle()
                    self.view(0.6)
                else:
                    touch(end)
                    self.b.wait("mode === null", 5)
                self.assertEqual(self.b.js("[objs.has('m:cave'), pos['m:cave'], document.querySelectorAll('.pcs-ghost, .to-back, .to-pcs, .obj.lift').length]"), [end != "touchEnd", at, 0])

    def test_row_informs_pane_commands(self):
        """No button on a row; the pane has them all and repeats nothing of the row but the name and the quotas. A shutdown under way: text on the
        row, before the rest, and a button in the pane."""
        now, g = time.time(), 2 ** 30
        res = {"at": now, "cpu": 58, "hist": [[0, 81, 64, 72]] + [[0, 58, 64, 72]] * 3, "ram": {"used": 41 * g, "total": 64 * g}, "commit": {"used": 10 * g, "total": 90 * g},
               "gpus": [{"util": 72, "mem_used": 14 * 1024, "mem_total": 24 * 1024, "temp": 79, "name": "GPU"}], "disks": [{"id": "C:", "size": 1000 * g, "free": 412 * g}]}
        (self.s.home / "metrics.json").write_text(json.dumps({"machines": {"atelier": res}}), encoding="utf-8")
        (self.s.home / "health.json").write_text(json.dumps({"checked": time.strftime("%Y-%m-%dT%H:%M:%S"), "machines": {"atelier": {"state": "ok", "quota": {
            "at": now, "five_hour": {"used": .46, "resets": now + 7600}, "seven_day": {"used": .31, "resets": now + 3 * 86400}}}}}), encoding="utf-8")
        self.load()
        self.b.js("""Maestro.modules.define('demo', (desk) => { desk.cardButton({ place: 'state', icon: 'screen', id: 'x', label: 'Demo', click: (m) => { window.__btn = m.name; } });
          desk.cardNote({ id: 'n', text: (m) => (window.__note && m.name === 'atelier' ? 'Extinction dans moins de 15 s' : ''), click: (m) => { window.__stop = m.name; } }); desk.cardsChanged(); }); 1""")
        self.b.wait("!!document.querySelector('.pcs-pane .hact') && document.querySelectorAll('.pcs-pane .q-chip').length === 2")
        text = lambda sel: self.b.js(f"document.querySelector({json.dumps(sel)}).innerText").replace("\u00a0", " ").replace("\u202f", " ")
        row, pane = text(self.row("atelier")), text(".pcs-pane .pcs-m")
        for word in ("46", "58 %", "64 %", "412", "1 tâche"):
            self.assertIn(word, row)
        for word in ("58 %", "64 %", "412", "1 tâche", "Au travail", "81 %", "Go", "C:"):
            self.assertNotIn(word, pane)
        for word in ("46 %", "31 %"):
            self.assertIn(word, pane)
        self.assertEqual(self.b.js("document.querySelectorAll('.pcs-pane .q-r').length"), 2, "les deux remises à zéro")
        self.assertEqual(self.b.js("""(() => { const p = document.querySelector('.pcs-pane .pcs-id').getBoundingClientRect(), r = [...document.querySelectorAll('.pcs-pane .q-chip')].map((e) => e.getBoundingClientRect());
          return [r.every((x) => x.right <= p.right + 1), r[0].top === r[1].top]; })()"""), [True, True], "une seule ligne, rien de coupé")
        tips = self.b.js("[...document.querySelectorAll('.pcs-ln[data-pc=atelier] .pcs-mini > div')].map((e) => e.title).join(' ')").replace("\u00a0", " ").replace("\u202f", " ")
        for word in ("81 %", "41,0 / 64 Go", "72 %", "79 °C", "14,0 / 24 Go", "C:"):
            self.assertIn(word, tips)
        self.assertEqual(self.b.js("document.querySelectorAll('.pcs-pane :is(.m-res, .dial, .bar, .pcs-l1 .led)').length"), 0)
        self.click(".pcs-pane .hact")
        self.assertEqual(self.b.js("[window.__btn, document.querySelector('.pcs-pane [data-pcs-out]').getAttribute('aria-label')]"), ["atelier", "Détacher, Atelier"])
        # one column of tiles, over the whole width
        self.assertEqual(self.b.js("(() => { const t = document.querySelector('.pcs-pane .pcs-t'), w = t.parentElement; return [getComputedStyle(w).gridTemplateColumns.split(' ').length, t.offsetWidth === w.clientWidth]; })()"), [1, True])
        before = self.b.js(RECTS)
        self.b.js("window.__note = true; cardsChanged(); 1")
        self.b.wait("!!document.querySelector('.pcs-pane [data-card-note]')")
        self.assertIn("Extinction dans moins", text(self.row("atelier", ".pcs-av")))
        self.assertEqual(self.b.js("document.querySelectorAll('.pcs-ln :is(button, a)').length"), 0)
        self.assertEqual(self.b.js(RECTS), before)
        self.click(".pcs-pane [data-card-note]")
        self.assertEqual(self.b.js("window.__stop"), "atelier")
        self.shot("machines-volet")

    OWN_ACTION = """[...document.querySelectorAll('.pcs-ln')].flatMap((ln) => [...ln.querySelectorAll('*')].filter((e) => e.closest('button, a, input, select, textarea, summary, label, [tabindex], [contenteditable], [role=button], [role=link], [role=tab]') !== ln
      || (e.hasAttribute('title') && !e.matches('.pcs-mini > div, .pcs-av')) || e.tagName === 'title' || [...e.attributes].some((a) => a.name.startsWith('on') || (a.name.startsWith('data-') && a.name !== 'data-tm'))
      || getComputedStyle(e).cursor !== getComputedStyle(ln).cursor).map((e) => e.outerHTML.slice(0, 120)))"""

    def test_nothing_in_a_row_has_its_own_action(self):
        """Every element of every kind of row (running, blocked, meeting, alert, off, detached, line of a module): no action, link
        nor cursor of its own, tooltips on the gauges and the notice only, and a real click on each of them chooses the PC and does nothing else."""
        self.load()
        self.hold_readings()
        self.b.js("""Maestro.modules.define('demo', (desk) => {
            desk.cardButton({ place: 'state', icon: 'screen', id: 'x', label: 'Demo', click: () => { window.__hit = 1; } });
            desk.cardNote({ id: 'n', text: (m) => (m.name === 'cave' ? 'Extinction' : ''), click: () => { window.__hit = 1; } }); });
          window.__state = () => {
            const T = D.tasks.find((t) => t.state === 'running'); T.blocked = { action: 'Brancher la tablette', since: Date.now() / 1000 - 60 };
            D.meetings = [{ id: 'rx', project: 'p-bureau', machine: 'bureau', subject: 'Logo', state: 'open', turn: '', created: '2026-01-01 10:00:00', age: 60, turns: 0, projects: ['p-bureau'] }];
            const g = 2 ** 30, at = Date.now() / 1000;
            for (const m of D.machines) { m.metrics = { at, cpu: 97, hist: [[0, 99, 50, 0], [0, 97, 50, 0], [0, 97, 50, 0], [0, 97, 50, 0]], ram: { used: 31.5 * g, total: 32 * g }, commit: { used: 10 * g, total: 90 * g }, gpus: [{ util: 9, mem_used: 23900, mem_total: 24000, temp: 90, name: 'GPU' }], disks: [{ id: 'C:', size: 100 * g, free: g }], ...(m.name === 'dortoir' ? { offline: true } : {}) }; m.quota = { at, five_hour: { used: .5, resets: at + 7600 }, seven_day: { used: .3, resets: at + 86400 } }; }
          }; __state(); pcs.out.add('cave'); pcsRedraw(); 1""")
        self.assertEqual(self.b.js("['bk', 'al', 'is-off', 'out', 'busy'].map((c) => !!document.querySelector('.pcs-ln.' + c + ', .pcs-ln .' + c))"), [True] * 5, "tous les cas sont là")
        self.assertEqual(self.b.js(self.OWN_ACTION), [])
        # real clicks: each element of the row of a PC, the other one being chosen before
        self.b.js("pcs.out.clear(); pcsRedraw(); 1")
        self.b.settle()
        wins = "[objs.size, document.getElementById('msg').value, window.__hit ?? null, !!document.querySelector('.eng-in'), [V.x, V.y, V.z]]"
        before = self.b.js(wins)
        for name, other in (("atelier", "bureau"), ("bureau", "atelier"), ("cave", "atelier"), ("dortoir", "atelier")):
            pts = self.b.js(f"""[...document.querySelectorAll('{self.row(name)} *')].map((e) => {{ const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2, r.width * r.height]; }})
              .filter((p) => p[2] > 0).map((p) => p.slice(0, 2).map(Math.round)).filter((p, i, a) => a.findIndex((q) => q[0] === p[0] && q[1] === p[1]) === i)""")
            self.assertGreater(len(pts), 10)
            for x, y in pts:
                self.b.js(f"__state(); pcs.sel = '{other}'; pcs.prev = ''; pcsRedraw(); 1")
                self.press(x, y)
                self.release(x, y)
                self.assertEqual(self.b.js("pcs.sel"), name, (x, y))
        self.assertEqual(self.b.js(wins), before)

    def test_tasks_tab_at_each_change_of_pc(self):
        self.load()
        tab = "document.querySelector('.pcs-pane .pcs-tab[aria-selected=true]')?.dataset.pcsTab"
        self.assertEqual(self.b.js(tab), "tasks")
        self.click(".pcs-pane [data-pcs-tab=meets]")
        self.assertEqual(self.b.js(f"[{tab}, !!document.querySelector('.pcs-pane .m-meet'), !!document.querySelector('.pcs-pane .m-hist')]"), ["meets", True, False])
        self.click(".pcs-pane [data-pcs-tab=meets]")
        self.assertEqual(self.b.js(tab), "meets", "un second clic ne ferme rien")
        self.b.js("pcsRedraw(); 1")
        self.assertEqual(self.b.js(tab), "meets", "gardé pendant une lecture")
        for name in ("bureau", "atelier"):
            self.click(self.row(name, ".pcs-cn"))
            self.assertEqual(self.b.js(f"[document.querySelector('.pcs-pane').dataset.pcPane, {tab}]"), [name, "tasks"])
        self.click(".pcs-pane [data-pcs-tab=meets]")
        self.load()
        self.assertEqual(self.b.js(tab), "tasks", "à l'ouverture")

    def test_keyboard_then_a_new_machine_last(self):
        self.load()
        self.b.js(f"document.querySelector('{self.row('cave')}').focus(); 1")
        for _ in range(3):  # the third: already first
            self.key("ArrowUp", 38, alt=True)
        self.assertEqual(self.b.js(ORDER), ["cave", "atelier", "bureau", "dortoir"])
        self.assertTrue(self.b.js(f"document.activeElement === document.querySelector('{self.row('cave')}')"), "le focus suit la ligne")
        self.assertIn("1 sur 4", self.b.js("document.querySelector('.pcs-live').textContent"))
        self.assertEqual(self.b.js("pcs.sel"), "atelier", "le volet ne change pas")
        # rows: arrows move the focus, Enter chooses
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
        # put back from its card: the pane shows it, its row has not moved
        self.assertEqual(self.b.js(f"document.querySelectorAll('{self.row('bureau', '.pcs-mark')}').length"), 1, "la ligne dit qu'elle est à part")
        self.click(self.row("bureau", ".pcs-cn"))  # its card, in front and in view
        self.b.wait("!T")
        self.b.settle()
        self.click("[data-obj='m:bureau'] [data-pcs-back]")
        self.assertEqual(self.b.js("[objs.has('m:bureau'), document.querySelector('.pcs-pane').dataset.pcPane, pos['m:bureau']]"), [False, "bureau", old["pos"]["m:bureau"]])
        self.assertEqual(self.b.js(ORDER), PCS)
        self.assertEqual(self.saved()["pcs"]["out"], [])

    def test_detached_when_its_place_is_taken(self):
        """Its former place is now under the card « Machines »: a free one, kept after a reload; nothing else moves."""
        self.load()
        self.b.js("pos['m:bureau'] = [pos.pcs[0] + 200, pos.pcs[1] + 100]; 1")
        self.click(self.row("bureau", ".pcs-cn"))
        places = "Object.fromEntries([...objs.keys()].filter((k) => k !== 'm:bureau').map((k) => [k, rectOf(k)]))"
        before = self.b.js(places)
        self.click(".pcs-pane [data-pcs-out=bureau]")
        self.b.wait("objs.has('m:bureau') && !T")
        over = """(() => { const a = rectOf('m:bureau'); return [...objs.keys()].filter((k) => { const c = rectOf(k);
          return k !== 'm:bureau' && a.x < c.x + c.w && a.x + a.w > c.x && a.y < c.y + c.h && a.y + a.h > c.y; }); })()"""
        self.assertEqual(self.b.js(over), [], "sur aucune fenêtre")
        self.assertEqual(self.b.js(places), before)
        self.shot("machines-detachee-place-prise")
        at = self.b.js("pos['m:bureau']")
        self.assertEqual(self.saved()["pos"]["m:bureau"], at)
        self.load()
        self.assertEqual(self.b.js("pos['m:bureau']"), at)
        # moved over the card by the user: a reload leaves it there
        self.b.js("pos['m:bureau'] = [pos.pcs[0] + 40, pos.pcs[1] + 300]; placeObj('m:bureau'); save(); 1")
        at = self.b.js("pos['m:bureau']")
        self.saved()
        self.load()
        self.assertEqual(self.b.js("pos['m:bureau']"), at)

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
        self.b.js("document.querySelector('.pcs-pane .eng-btn').dispatchEvent(new MouseEvent('click', { bubbles: true, shiftKey: true })); 1")
        self.b.js("document.querySelector('.pcs-pane .eng-in').value = 'Sous-sol'; pcsRedraw(); 1")
        self.assertEqual(self.b.js("document.querySelector('.pcs-pane .eng-in').value"), "Sous-sol", "le champ reste pendant une lecture")
        self.key("Enter", 13)
        self.b.wait("['.pcs-pane .eng-btn', '.pcs-ln[data-pc=atelier] .eng'].every((s) => document.querySelector(s)?.textContent === 'Sous-sol')", 15)

    def test_phone_takes_the_order_of_the_desk(self):
        self.load()
        self.b.js("pcsPut('dortoir', 0); 1")
        self.saved()
        self.b.screen(390, 844, mobile=True)
        self.b.goto(self.s.base + "/")
        self.b.wait("isPhone() && document.querySelectorAll('.pcs-ln').length === 4")
        self.b.js("phOpen('pc'); 1")
        self.b.wait(f"{ORDER}[0] === 'dortoir'", 10)
        self.assertEqual(self.b.js("document.querySelectorAll('.pcs-pane, .pcs-grab, .pcs-ln :is(button, a)').length"), 0)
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
