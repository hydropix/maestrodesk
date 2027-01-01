"""Module `speak`, what the announcements show (modules/speak/screen.md): `deskFind` of app.js (where an item is now, what to point
at) and modules/speak/static/said.js (banner, outline, looked at), in node with a small fake page. The real page: test_speak_watch.
Run: python -m unittest tests.test_speak_said"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from desk_src import desk_js  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
APP = desk_js()
FIND = re.search(r"^function deskFind\(ref\) \{.*?^\}\n", APP, re.M | re.S).group(0)
SAID = (ROOT / "modules" / "speak" / "static" / "said.js").read_text(encoding="utf-8")

PAGE = r"""
const CSS = { escape: (s) => String(s) };
const AD_ID = 'ad', AF_ID = 'af', MEM_ID = 'mem', HIST_ID = 'hist';
let phone = false, fullId = null, view = new Set(), rows = new Set(), calls = [];
const isPhone = () => phone, phStack = [], wins = {}, objs = new Map(), V = { z: 0.5 };
const D = { tasks: [], older: [], machines: [], meetings: [], chat: [], dec: [], todo: [], speak_said: [] };
const isMach = (id) => id.startsWith('m:');
const PCS_ID = 'pcs', pcs = { out: new Set() }, pcsRow = (n) => `.pcs-ln[data-pc="${n}"]`, pcsPick = (n) => calls.push(['pick', n]), pcsGo = (w) => calls.push(['go', w]);
const isVisible = (id) => view.has(id), adItems = () => D.dec, todoItems = () => D.todo, decFree = () => null, adTarget = (k) => k, decId = (k) => 'd:' + k;
const todoTitle = (l) => l.label, taskTitle = (t) => t.title, meetById = (id) => D.meetings.find((m) => m.id === id);
const world = { querySelector: (s) => rows.has(s) };
const open = (n) => (...a) => calls.push([n, ...a]);
const openDecWin = open('dec'), openTodoWin = open('todo'), openTaskWin = open('task'), openMeetWin = open('meet'), openMemWin = open('mem'), refocus = open('focus'), phOpen = open('ph'), phHome = open('home');
const show = (id, min) => { objs.set(id, {}); wins[id] = { min }; view.add(id); };
"""
DOM = r"""
let now = 1e6; Date.now = () => now;
const timers = []; globalThis.setTimeout = (f, ms = 0) => { timers.push([now + ms, f]); return timers.length; }; globalThis.clearTimeout = (i) => { if (timers[i - 1]) timers[i - 1][1] = null; };
globalThis.requestAnimationFrame = (f) => setTimeout(f, 1);
const go = (ms) => { now += ms; for (const t of timers) if (t[1] && t[0] <= now) { const f = t[1]; t[1] = null; f(); } };
const on = {}, made = [];
const node = () => ({ hidden: false, innerHTML: '', textContent: '', set: new Set(), ev: {}, classList: { add() {}, remove() {} }, setAttribute() {}, contains: () => false, addEventListener(e, f) { this.ev[e] = f; } });
globalThis.document = { createElement: () => { const n = node(); made.push(n); return n; }, head: { appendChild: (n) => n }, body: { append() {} }, activeElement: null, addEventListener: (e, f) => { on[e] = f; } };
let tick; const posts = [];
const desk = { api: '/x', get D() { return D; }, zoom: 0.5, find: deskFind, isPhone, esc: String, t: (k, n) => k + (n ?? ''), post: async (p, b) => { posts.push([p, b.id]); }, onState: (f) => { tick = f; } };
let allowed = true;
MaestroSaid(desk, () => allowed);
const [sheet, el] = made;
const poll = () => { tick(); go(2); };
const over = (type, ...sels) => { on[type]({ type, target: { closest: (s) => sels.some((x) => s === x) } }); go(60); };
const press = (data, sel = '') => el.ev.click({ target: { closest: () => ({ dataset: data, matches: (s) => s === sel }) } });
"""


@unittest.skipUnless(shutil.which("node"), "node absent")
class Said(unittest.TestCase):
    def js(self, body, dom=True):
        with tempfile.TemporaryDirectory(prefix="said-") as t:
            f = Path(t) / "x.js"
            f.write_text("'use strict';\n" + PAGE + FIND + (SAID + DOM if dom else "") + "\n" + body, encoding="utf-8")
            r = subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_question_then_thing_to_do_then_nothing(self):
        got = self.js("""
D.dec = [{ key: 't:t1', task: 't1', title: 'Manette' }];
const at = () => { const s = deskFind({ kind: 'question', id: 't1' }); return s && [s.kind, s.shown, s.marks]; };
const out = [at()];
show('ad'); out.push(at()); view.delete('ad'); out.push(at()); view.add('ad'); wins.ad.min = true; out.push(at());
D.dec = []; D.todo = [{ id: 'm', task_id: 't1', label: 'Brancher' }]; out.push(at());
D.todo = []; D.tasks = [{ id: 't1', title: 'x', state: 'needs_input' }]; out.push(at());
console.log(JSON.stringify(out));""", dom=False)
        inside = ['[data-ad-sel="t:t1"]', '[data-blk="t:t1"]']
        box = '.fcard[data-box="d:t:t1"]'
        self.assertEqual(got, [["question", False, [box, "#c-pend"]], ["question", True, [".adwin.ad-tray>.ad-rim", *inside]], ["question", False, [box, "#c-pend"]],
                               ["question", False, ['[data-obj="ad"]', box, "#c-pend"]], ["todo", False, ["#c-todo"]], None])

    def test_ids_of_the_producer(self):
        got = self.js("""
D.tasks = [{ id: 't1', title: 'Rendu', state: 'done' }, { id: 't2', title: 'Scène', state: 'running', blocked: {} }];
D.meetings = [{ id: 'r1', subject: 'Point' }]; D.dec = [{ key: 'l:c', task: 't1', title: 'Couleur' }]; D.chat = [{ id: 'n1' }]; D.machines = [{ name: 'pc-a', place: 'Atelier' }];
rows.add('.mat [data-task="t2"]'); rows.add('.mat [data-meet="r1"]');
const k = (kind, id) => { const s = deskFind({ kind, id }); return s && [s.kind, s.title, s.win, s.marks.at(-1)]; };
const out = [k('', 'c'), k('', 't1'), k('done', 't1'), k('', 't2'), k('', 'r1'), k('', 'zz'), k('message', 'n1'), k('back', 'pc-a')];
deskFind({ kind: '', id: 'c' }).open(); deskFind({ kind: 'done', id: 't1' }).open();
phone = true; out.push(k('', 'c'), k('done', 't1')); phStack.push('questions'); out.push(deskFind({ kind: '', id: 'c' }).shown);
console.log(JSON.stringify([out, calls]));""", dom=False)
        self.assertEqual(got[0], [["decision", "Couleur", "ad", "#c-pend"], ["decision", "Couleur", "ad", "#c-pend"], ["task", "Rendu", "t:t1", "#hist-btn"],
                                  ["blocked", "Scène", "t:t2", '.mat [data-task="t2"]'], ["meeting", "Point", "mt:r1", '.mat [data-meet="r1"]'], None,
                                  ["message", "", "console", None], ["machine", "Atelier", "pcs", None],
                                  ["decision", "Couleur", "ad", "#ph-q"], ["task", "Rendu", "t:t1", '[data-ph="hist"]'], True])
        self.assertEqual(got[1], [["dec", "l:c"], ["task", "t1"]])

    def test_machine_in_the_card_or_detached(self):
        """A PC: its row in « Machines », or its own card; a task that no pane shows: the row of its PC."""
        got = self.js("""
D.machines = [{ name: 'pc-a', place: 'Atelier' }];
D.tasks = [{ id: 't1', title: 'Rendu', state: 'running', machine: 'pc-a' }, { id: 't2', title: 'Fini', state: 'done', machine: 'pc-a' }];
D.meetings = [{ id: 'r1', subject: 'Point', machine: 'pc-a' }];
rows.add('.pcs-ln[data-pc="pc-a"]'); show('pcs');
const back = () => { const s = deskFind({ kind: 'back', id: 'pc-a' }); s.open(); return [s.win, s.shown, s.marks]; };
const out = [back(), ...['t1', 't2', 'r1'].map((id) => deskFind({ kind: '', id }).marks.at(-1))];
pcs.out.add('pc-a'); show('m:pc-a'); out.push(back());
phone = true; phStack.push('pc'); out.push(back().slice(0, 2));
console.log(JSON.stringify([out, calls]));""", dom=False)
        row = '.pcs-ln[data-pc="pc-a"]'
        self.assertEqual(got[0], [["pcs", True, ['[data-obj="pcs"]', row]], row, "#hist-btn", ".mat " + row, ["m:pc-a", True, ['[data-obj="m:pc-a"]']], ["pcs", True]])
        self.assertEqual(got[1], [["pick", "pc-a"], ["go", "pcs"], ["go", "m:pc-a"], ["ph", "pc"]])

    def test_banner_outline_and_looked_at(self):
        got = self.js("""
const out = [];
poll(); out.push([el.hidden, sheet.textContent.includes('outline:')]);
D.dec = [{ key: 'l:c', title: 'Couleur' }]; D.speak_said = [{ id: 'a1', text: 'Une décision', refs: [{ kind: 'decision', id: 'c' }] }];
poll(); out.push([el.hidden, sheet.textContent.includes('#c-pend'), sheet.textContent.includes('animation'), calls.length]); out.push(/outline(-color)?:[^;]*sig-t\)!important/.test(sheet.textContent));
show('ad'); poll(); out.push([sheet.textContent.includes('#c-pend'), sheet.textContent.includes('.ad-rim'), sheet.textContent.includes('data-ad-sel')]);
over('pointermove', '[data-obj="ad"]'); out.push(posts.length); // still pulsing
go(5100); poll(); out.push([sheet.textContent.includes('animation'), sheet.textContent.includes('.ad-rim')]);
over('pointermove', '[data-obj="autre"]'); out.push(posts.length);
over('pointermove', '[data-obj="ad"]'); poll(); out.push([el.hidden, posts, sheet.textContent.includes('outline:')]);
console.log(JSON.stringify(out));""")
        self.assertEqual(got, [[True, False], [False, True, True, 0], False, [False, True, True], 0, [False, True], 0, [True, [["/x/seen", "a1"]], False]])

    def test_header_buttons_outlined_inside(self):
        got = self.js("""
const rule = (sel) => sheet.textContent.split('}').find((r) => r.split('{')[0].split(',').includes(sel)) || '';
const off = (sel) => /outline-offset:([^!]*)!/.exec(rule(sel))?.[1], out = [];
D.dec = [{ key: 'l:c', title: 'Couleur' }]; D.todo = [{ id: 'm', label: 'Brancher' }];
D.speak_said = [{ id: 'a1', text: 'x', refs: [{ kind: 'decision', id: 'c' }, { kind: 'todo', id: 'm' }] }];
poll(); out.push(off('#c-pend'), off('#c-todo'));
show('ad'); poll(); out.push(off('.adwin.ad-tray>.ad-rim'));
phone = true; poll(); out.push(off('#ph-q'), off('#ph-menu-btn'));
console.log(JSON.stringify(out));""")
        self.assertEqual(got, ["-6.0px", "-6.0px", "3px", "-3.0px", "-3.0px"])

    def test_message_has_a_line_in_the_margin(self):
        """No outline nor pulse on a message: a line beside it, of the same width on the screen, gone once looked at."""
        got = self.js("""
const out = [], css = () => sheet.textContent, n = (re) => re.exec(css())?.[1];
const line = () => [css().includes('outline'), css().includes('animation'), n(/::before\\{[^}]*width:([^;]*);/), n(/100% \\+ ([^)]*)\\)/)];
D.chat = [{ id: 'n1' }]; D.speak_said = [{ id: 'a1', text: 'x', refs: [{ kind: 'message', id: 'n1' }] }];
show('console'); poll(); out.push(line(), css().startsWith('#chat [data-item="n1"]{position:relative}#chat [data-item="n1"]::before{'));
desk.zoom = 0.1; poll(); out.push(line());
phone = true; poll(); out.push(line()); phone = false;
over('pointermove', '#chat [data-item="n1"]'); out.push(posts.length); // the first 5 s still do not count
go(5100); over('pointermove', '#chat [data-item="n1"]'); poll(); out.push(posts.length, css());
console.log(JSON.stringify(out));""")
        self.assertEqual(got, [[False, False, "6.0px", "11px"], True, [False, False, "12.0px", "11px"], [False, False, "3.0px", "6px"], 0, 1, "\n      @media"[:0] + got[-1]])
        self.assertNotIn("#chat", got[-1])

    def test_click_on_the_button_keeps_the_outline_until_the_item_is_seen(self):
        got = self.js("""
D.dec = [{ key: 'l:c', title: 'Couleur' }]; D.tasks = [{ id: 't1', title: 'Rendu', state: 'done' }];
D.speak_said = [{ id: 'a1', text: 'x', refs: [{ kind: 'decision', id: 'c' }] }, { id: 'a2', text: 'y', refs: [{ kind: 'done', id: 't1' }] }];
poll(); show('ad'); view.delete('ad'); // opened by the click, the view still on its way
over('pointerdown', '#c-pend'); go(500); const out = [posts.length];
over('pointerdown', '#hist-btn'); go(500); out.push(posts.map((p) => p[1]));
console.log(JSON.stringify(out));""")
        self.assertEqual(got, [0, ["a2"]])

    def test_several_kept_together(self):
        got = self.js("""
D.tasks = ['t1', 't2'].map((id) => ({ id, title: 'Lot ' + id, state: 'done' })); D.chat = [{ id: 'n1' }];
D.speak_said = [{ id: 'a1', text: 'Deux tâches', refs: [{ kind: 'done', id: 't1' }, { kind: 'done', id: 't2' }] }, { id: 'n1', text: 'Prêt', refs: [{ kind: '', id: 'inconnu' }, { kind: 'message', id: 'n1' }] }];
poll(); const n = () => (el.innerHTML.match(/<li>/g) || []).length, out = [[n(), el.innerHTML.includes('+1')]];
press({}, '[data-more]'); out.push([n(), el.innerHTML.includes('Lot t2')]);
press({ said: '1', spot: '0' }); out.push([calls, posts.length, n(), el.innerHTML.includes('Lot t1')]); // the other one stays
press({}, '[data-close]'); out.push([el.hidden, posts.map((p) => p[1])]);
console.log(JSON.stringify(out));""")
        self.assertEqual(got, [[1, True], [2, True], [[["task", "t1"]], 0, 2, False], [True, ["n1", "a1"]]])

    def test_answered_elsewhere_or_muted(self):
        got = self.js("""
D.chat = [{ id: 'n1' }]; D.dec = [{ key: 'l:c', title: 'Couleur' }];
D.speak_said = [{ id: 'n1', text: 'À choisir', refs: [{ kind: '', id: 'c' }, { kind: 'message', id: 'n1' }] }];
poll(); const out = [el.hidden]; allowed = false; poll(); out.push(el.hidden); allowed = true; poll(); out.push(el.hidden);
D.dec = []; poll(); out.push(el.hidden);
console.log(JSON.stringify(out));""")
        self.assertEqual(got, [False, True, False, True])


if __name__ == "__main__":
    unittest.main()
