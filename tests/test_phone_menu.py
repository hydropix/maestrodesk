"""Phone menu (docs/phone.md): 1) in node, the rules of the finished reports (to read / archived, failures kept, first load) and
the HTML of the lists, with a small fake page; 2) in headless Chromium, the menu, its lists and the way back.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_phone_menu  (MAESTRO_SHOTS=<folder> for screenshots)"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lang_fr  # noqa: E402,F401  (French texts checked)
import test_boite as tb  # noqa: E402
import test_layout as tl  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "web" / "static" / "phone-menu.js").read_text(encoding="utf-8")

PAGE = r"""
const READ_AFTER = 12 * 3600, H = 3600, BOX_ID = 'box', MEM_ID = 'mem', HIST_ID = 'hist', JR_ID = 'jr', TALKS_ID = 'talks', AF_ID = 'af', UPD_ID = 'upd', PIS_ID = 'pis';
let D = { now: 1e6, tasks: [], older: [] }, order = [], layMigrated = false, saves = 0, notes = [], closed = [];
const tasksRead = new Set(), BOOT = { cls: 'phone', source: 'server' }, saved = {}, wins = {}, pos = {}, objs = new Map(), phStack = [];
let peekId = null;
const WIN_KINDS = { hist: { tool: true }, box: { docs: false }, mbox: { docs: false } };
const MOD = { tools: new Set() }, STATES = { running: ['EN COURS'], queued: ['EN ATTENTE'], done: ['FINI'], cancelled: ['ANNULÉE'] };
const i18n = { t: (k, n) => k.slice(3) + (n ?? ''), many: (n) => n > 1 }, esc = String, tm = (s) => s, dur = (s) => s + 's';
const taskTitle = (t) => t.title || t.id, stateKey = (t) => t.state, taskOpen = (t) => t.state === 'needs_input' && !t.answered, taskAsks = (t) => taskOpen(t) && !t.sent, hhmm = () => 'HH:MM', dayMonth = () => 'JJ mois', relLbl = () => 'joint', machShort = (m) => m;
const whyHtml = (w) => (w ? `<span class="row-why">${w}</span>` : ''), waitNote = (t) => t.queued || '';
const phTitle = (id) => wins[id].name || id;
const save = () => { saves++; }, phNotify = (id) => notes.push(id), closeWin = (id) => { closed.push(id); objs.delete(id); delete wins[id]; };
const task = (id, state, h, o = {}) => ({ id, state, title: 'T ' + id, project: 'beta', machine: 'pc1', ended_ago: state === 'running' ? null : h * H, age: h * H + 60, duration: 60, ...o });
const ids = (l) => l.map((t) => t.id);
const count = (html, title) => new RegExp('<h3>' + title + '(?: <span>(\\d+)</span>)?').exec(html)?.[1] ?? '0';
"""


@unittest.skipUnless(shutil.which("node"), "node absent")
class Rules(unittest.TestCase):
    def js(self, body):
        with tempfile.TemporaryDirectory(prefix="phone-menu-") as t:
            f = Path(t) / "x.js"
            f.write_text(PAGE + JS.replace("'use strict';", "", 1) + "\n" + body, encoding="utf-8")
            r = subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_to_read_or_archived(self):
        got = self.js("""
D.tasks = [task('run', 'running', 0), task('a', 'done', 1), task('b', 'done', 11.9), task('old', 'done', 12.1), task('read', 'done', 1), task('q', 'needs_input', 1), task('x', 'cancelled', 1)];
D.older = [task('c', 'done', 3), task('a', 'done', 1)];
tasksRead.add('read');
console.log(JSON.stringify(ids(phUnreads())));""")
        self.assertEqual(got, ["a", "c", "b"])

    def test_first_load_archives_old_failures_then_a_failure_stays(self):
        got = self.js("""
const out = [];
D.tasks = [task('ko-old', 'failed', 30), task('ko', 'failed', 2), task('cut', 'interrupted', 3), task('ok', 'done', 2)];
phInTick(); out.push(ids(phUnreads()), saves, ids(phIn.ko));
phInTick(); out.push(saves);                                       // nothing new: nothing saved
D.now += 20 * H; D.tasks = [task('late', 'failed', 15)]; phInTick(); // ended while the phone was closed; the others left the tasks sent by the desk
out.push(ids(phUnreads()).sort());
tasksRead.add('ko'); phInTick(); out.push(ids(phUnreads()).sort(), ids(phIn.ko).sort());
D.tasks.push(task('cut', 'done', 23)); phInTick(); out.push(ids(phUnreads())); // finally finished
console.log(JSON.stringify(out));""")
        self.assertEqual(got, [["ko", "ok", "cut"], 1, ["cut", "ko"], 1, ["cut", "ko", "late"], ["cut", "late"], ["cut", "late"], ["late"]])

    def test_failure_read_long_ago_does_not_come_back(self):
        got = self.js("""
D.tasks = [task('ko', 'failed', 1)]; phInTick(); tasksRead.add('ko'); phInTick();
D.now += 40 * H; D.tasks = [task('ko', 'failed', 41)]; phInTick();
tasksRead.delete('ko'); phInTick();                                 // out of the 300 kept marks
console.log(JSON.stringify(ids(phUnreads())));""")
        self.assertEqual(got, [])

    def test_windows_left_open_before_the_change(self):
        got = self.js("""
const fill = () => { Object.assign(wins, { 'r:a': { type: 'report', unseen: true }, 'r:b': { type: 'report' }, 'r:p': { type: 'report', pin: true }, 't:c': { type: 'task' }, 'f:1': {},
  'bx:1': { type: 'mbox' }, box: { type: 'box', items: [{ k: 'report', id: 'z' }, { k: 'file', f: {} }] } }); order = Object.keys(wins); for (const k of order) pos[k] = [0, 0]; };
const out = [];
fill(); phReportsOut(); out.push(Object.keys(wins), order, Object.keys(pos).length, wins.box.items.map((x) => x.k), layMigrated, tasksRead.size);
saved.inbox = { since: 5, ko: [{ id: 'k', end: 9 }, null, 'bad'] }; layMigrated = false; // next loads: a report shown and not opened stays, the box too
fill(); phReportsOut(); out.push(Object.keys(wins), wins.box.items.length, layMigrated, phIn);
BOOT.cls = 'desktop'; fill(); phReportsOut(); out.push(Object.keys(wins).length);
console.log(JSON.stringify(out));""")
        kept = ["r:p", "t:c", "f:1", "bx:1", "box"]
        self.assertEqual(got, [kept, kept, 5, ["file"], True, 0, ["r:p", "t:c", "f:1", "bx:1", "box", "r:a"], 2, False, {"since": 5, "ko": [{"id": "k", "end": 9}]}, 7])

    def test_report_closed_when_left(self):
        got = self.js("""
for (const [id, w] of Object.entries({ 'r:a': {}, 'r:open': {}, 'r:new': { unseen: true }, 'r:pin': { pin: true }, 'r:peek': {} })) { wins[id] = { type: 'report', ...w }; objs.set(id, {}); }
peekId = 'r:peek'; phStack.push('hist', 'r:open', 't:x'); phReportsLeft();
const one = [...closed]; BOOT.cls = 'desktop'; phStack.length = 0; phReportsLeft();
console.log(JSON.stringify([one, closed.length]));""")
        self.assertEqual(got, [["r:a"], 1])

    def test_arrival_is_a_banner_only(self):
        got = self.js("""
phArrived([task('a', 'done', 0), task('old', 'done', 13)]);
console.log(JSON.stringify([notes, saves, Object.keys(wins)]));""")
        self.assertEqual(got, [["r:a"], 1, []])

    def test_every_task_in_one_section(self):
        got = self.js("""
D.tasks = [task('run', 'running', 0), task('queue', 'queued', 0), task('q', 'needs_input', 1), task('qa', 'needs_input', 1, { answered: true }), task('a', 'done', 1), task('ko', 'failed', 1, { cause: 'PC injoignable' }), task('old', 'done', 20), task('x', 'cancelled', 1)];
phInTick();
const html = phHistHtml(), arch = html.slice(html.indexOf('<details'));
phHistAt = 'run'; const run = phHistHtml();
console.log(JSON.stringify([count(html, 'ph_a_lire'), count(html, 'en_cours_5'), count(html, 'questions'), (arch.match(/ph-line"/g) || []).length, (html.match(/ph-line"/g) || []).length,
  (html.match(/data-ph-rep/g) || []).length, html.indexOf('ph_a_lire') < html.indexOf('en_cours_5'), run.indexOf('en_cours_5') < run.indexOf('ph_a_lire'),
  html.includes('<span class="row-why">PC injoignable</span><small><em class="ko">echec_2</em> · beta</small>'), html.includes('data-ph-read')]));""")
        self.assertEqual(got, ["2", "2", "1", 3, 8, 2, True, True, True, True])

    def test_documents(self):
        got = self.js("""
D.tasks = [task('c', 'failed', 20)];
Object.assign(wins, { 't:c': { type: 'task', task: 'c' }, 'f:1': { name: 'a.md', task: 'c', at: 999999 }, 'u:2': { name: 'b.png', rel: '1970-01-02/b.png', unseen: true }, 'g:3': { type: 'gal', files: [{ name: 'x' }, { name: 'y' }] },
  'mt:4': { type: 'meeting', name: 'Point' }, hist: { type: 'hist' }, box: { type: 'box' }, 'bx:1': { type: 'mbox' }, ghost: {} });
for (const k of Object.keys(wins)) if (k !== 'ghost') objs.set(k, {});
const h = phDocsHtml();
console.log(JSON.stringify([phDocs().length, count(h, 'ph_taches_ouvertes'), count(h, 'fichiers'), count(h, 'autres'), h.includes('echec_2'), h.indexOf('a.md') < h.indexOf('b.png'), h.includes('ph-line unseen'), h.includes('x, y')]));""")
        self.assertEqual(got, [5, "1", "3", "1", True, True, True, True])


class Wiring(unittest.TestCase):
    def test_served_before_app(self):
        html = (ROOT / "web" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index('src="/phone-menu.js"'), html.index('src="/layout.js"'))  # layout.js adds app.js
        self.assertLess(html.index('href="/app.css"'), html.index('href="/phone-menu.css"'))
        app = (ROOT / "web" / "app.py").read_text(encoding="utf-8")
        for f in ("phone-menu.js", "phone-menu.css"):
            self.assertIn(f'"/{f}": ("{f}"', app)

    def test_nothing_of_app_js_used_while_loading(self):
        # loaded before app.js: at column 0, only declarations and values of its own
        top = [ln for ln in JS.splitlines() if re.match(r"(?:let|const) ", ln) and "=>" not in ln]
        for ln in top:
            self.assertNotRegex(ln, r"\b(?:wins|objs|MOD|D|BOOT|saved|_ID|HIST_ID|i18n)\b", ln)


MENU = "document.getElementById('ph-menu')"


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium or the dispatch venv is missing")
class Phone(unittest.TestCase):
    setUp, tearDown, task, arrive, browser, rect, server_layout = (getattr(tb.TestBoite, n) for n in ("setUp", "tearDown", "task", "arrive", "browser", "rect", "server_layout"))

    def shot(self, b, name):
        tb.TestBoite.shot(self, b, name)

    def tap(self, b, sel):
        self.assertTrue(b.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}); e?.scrollIntoView({{block: 'nearest'}}); return !!e; }})()"), sel)
        b.settle()
        x, y, w, h = self.rect(b, sel)
        self.assertTrue(b.js(f"!!document.elementFromPoint({x + w / 2}, {y + h / 2})?.closest({json.dumps(sel)})"), f"{sel} covered")
        b.page("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x + w / 2, "y": y + h / 2}])
        b.page("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        b.settle()

    def phone_layout(self, cond, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            lay = self.s.layout_of("phone")
            if lay and cond(lay):
                return lay
            time.sleep(0.3)
        self.fail(f"phone layout: {self.s.layout_of('phone')}")

    def put(self, lay):
        req = urllib.request.Request(self.s.base + "/api/layout", data=json.dumps({"c": "phone", "layout": lay}).encode(),
                                     headers={"X-Maestro": "1", "Origin": self.s.base, "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5).read()

    def age(self, tid, hours):
        t = time.time() - hours * 3600
        os.utime(self.s.home / "tasks" / tid / "exit", (t, t))

    def test_menu_fits_without_scrolling(self):
        """360 × 780, both themes, two modules and an update: everything visible, no text cut in the tools."""
        for theme in ("dark", "light"):
            b = self.browser(360, 780, mobile=True, theme=theme)
            b.js("PH_ICON.probe = PH_ICON.docs; for (const label of ['Billets', 'Messagerie']) MOD.menu.push({ id: label, label, icon: 'probe', module: 'x', click() { window.__mod = label; } });"
                 "{ const f = quotaParts, h = phMenuHtml; phMenuHtml = () => { quotaParts = () => ({ five: {}, week: {}, p5: 13, p7: 42 }); try { return h(); } finally { quotaParts = f; } }; } upd.data = { available: true, latest: 'abc', behind: 3, commits: [] }")
            self.tap(b, "#ph-menu-btn")
            b.wait(f"!{MENU}.hidden && !!document.querySelector('[data-ph=upd]')")
            self.assertEqual(b.js("document.querySelector('.ph-quota').textContent"), "Quota du Producer : 5 h 13 % · 7 j 42 %")
            self.shot(b, f"phone-menu-{theme}.png")
            self.assertLessEqual(b.js("(() => { const e = document.getElementById('ph-menu-in'); return e.scrollHeight - e.clientHeight; })()"), 0)
            self.assertGreaterEqual(b.js("document.getElementById('ph-menu-in').getBoundingClientRect().top"), 0)
            self.assertEqual(b.js("[...document.querySelectorAll('.ph-count')].map((e) => e.dataset.ph)"), ["questions", "af", "run", "unread"])
            self.assertEqual(b.js("[...document.querySelectorAll('.ph-tile')].map((e) => e.dataset.ph)"),
                             ["pc", "hist", "jr", "talks", "mem", "ph-docs", "pis", "pi-new", "ph-boxes", "mod:Billets", "mod:Messagerie", "upd"])
            self.assertEqual(b.js("new Set([...document.querySelectorAll('.ph-tile')].map((e) => Math.round(e.getBoundingClientRect().left))).size"), 3)
            cut = "[...document.querySelectorAll('.ph-count span,.ph-tile b,.ph-tile small,.ph-row .key,.ph-quota')].filter((e) => e.scrollWidth > e.clientWidth || e.scrollHeight > e.clientHeight + 1).map((e) => e.textContent)"
            self.assertEqual(b.js(cut), [])
            self.assertEqual(b.js("document.querySelector('[data-ph=pi-new] b span').getClientRects().length"), 1)
            self.assertEqual(b.js("[...document.querySelectorAll('.ph-row [data-ph]')].map((e) => e.dataset.ph)"), ["theme", "push"])
            self.tap(b, "[data-ph='mod:Billets']")
            self.assertEqual(b.js("[window.__mod, document.getElementById('ph-menu').hidden]"), ["Billets", True])
            self.assertEqual(b.js("window.__errs.concat(window.__pollErrs)"), [])

    def test_report_to_read_then_archived(self):
        b = self.browser(360, 780, mobile=True, theme="dark")
        ids = [self.arrive(b, project=f"p{i}", title=f"Une tâche au titre assez long pour être coupé sur une seule ligne {i}") for i in range(6)]
        ko = self.arrive(b, project="gamma", fail=True)
        self.assertEqual(b.js("[Object.keys(wins).filter((k) => k.startsWith('r:') || k === 'box').length, document.getElementById('ph-note').hidden, document.querySelector('.ph-dot').hidden]"), [0, False, False])
        self.tap(b, "#ph-note")
        b.wait("document.getElementById('ph-title').textContent === 'À lire'")
        b.js("phHome()")
        b.wait("document.getElementById('ph-sheet').hidden")
        self.assertTrue(b.js(f"{MENU}.hidden"), "not opened from the menu: back to the conversation")
        self.tap(b, "#ph-menu-btn")
        unread = "document.querySelector('[data-ph=unread] b').textContent"
        n = int(b.js(unread))
        self.assertEqual(n, 7 + len(self.old))
        self.tap(b, "[data-ph=unread]")
        b.wait("document.querySelectorAll('#ph-body [data-ph-rep]').length === " + str(n))
        self.assertEqual(b.js("document.getElementById('ph-back-t').textContent"), "Menu")
        row = f"#ph-body [data-ph-rep='{ko}']"
        self.assertEqual(b.js(f"document.querySelector(\"{row} small\").textContent"), "échec · gamma")
        self.assertRegex(b.js(f"document.querySelector(\"{row} .ph-line-h\").textContent"), r"^\d\d:\d\d$")
        first = f"#ph-body [data-ph-rep='{ids[0]}']"
        self.assertEqual(b.js(f"(() => {{ const e = document.querySelector(\"{first} b\"); return [e.scrollWidth > e.clientWidth, e.getClientRects().length]; }})()"), [True, 1])
        self.assertTrue(b.js("document.documentElement.scrollWidth <= 360"))
        self.shot(b, "phone-to-read-dark.png")
        b.js("document.documentElement.setAttribute('data-theme', 'light')")
        self.shot(b, "phone-to-read-light.png")
        # opened: the report, then archived when left, and its window closed
        self.tap(b, first)
        b.wait("!!document.querySelector('#ph-body .rwin .rwin-stamp')")
        self.tap(b, "#ph-back")
        b.wait(f"document.getElementById('ph-title').textContent === 'À lire' && document.querySelectorAll('#ph-body [data-ph-rep]').length === {n - 1}")
        self.assertTrue(b.js(f"!objs.has('r:{ids[0]}') && !!document.querySelector(\"#ph-body .ph-arch [data-open-task='{ids[0]}']\")"))
        # the list scrolls, rows keep their height
        self.assertTrue(b.js("(() => { const e = document.querySelector('#ph-body .hist-body'); return e.scrollHeight > e.clientHeight && [...e.querySelectorAll('.ph-lines')].every((x) => x.scrollHeight <= x.clientHeight + 1); })()"))
        self.tap(b, "#ph-body [data-ph-read]")
        self.assertEqual(b.js("[document.querySelectorAll('#ph-body [data-ph-rep]').length, phUnreads().length]"), [0, 0])
        b.js("history.back()")  # the phone's own back
        b.wait(f"document.getElementById('ph-sheet').hidden && !{MENU}.hidden")
        self.assertEqual(b.js(unread), "0")
        self.phone_layout(lambda l: set(ids) | {ko} <= set(l.get("read") or []))
        self.assertEqual(b.js("window.__errs.concat(window.__pollErrs)"), [])

    def test_reports_left_open_before(self):
        """Layout of a phone from before: many reports open and in the box, some old."""
        new, old = [self.task(project="n") for _ in range(3)], [self.task(project="o", fail=i == 0) for i in range(3)]
        for t in old:
            self.age(t, 30)
        wins = {f"r:{t}": {"type": "report", "task": t, "name": t, "w": 640, "h": 720, "unseen": True} for t in new + old}
        wins["box"] = {"type": "box", "items": [{"k": "report", "id": self.old[0], "at": 1}]}
        self.put({"wins": wins, "pos": {k: [0, 0] for k in wins}, "order": list(wins), "auto": {"rep": self.old + new + old}})
        b = self.browser(360, 780, mobile=True)
        self.assertEqual(b.js(tb.REPORTS), 0)
        self.assertEqual(sorted(b.js("phUnreads().map((t) => t.id)")), sorted(self.old + new))
        lay = self.phone_layout(lambda l: "inbox" in l and not any(k.startswith("r:") or k == "box" for k in l["wins"]))
        self.assertEqual(lay.get("read"), [])
        self.assertTrue(all((self.s.home / "tasks" / t / "out.json").is_file() for t in new + old))
        self.tap(b, "#ph-menu-btn")
        self.tap(b, "[data-ph=hist]")
        b.wait("document.getElementById('ph-title').textContent === 'Historique'")
        self.assertTrue(b.js(f"!!document.querySelector(\"#ph-body .ph-arch [data-open-task='{old[0]}']\")"), "old failure: archived, still reachable")

    def test_documents_boxes_and_back(self):
        b = self.browser(360, 780, mobile=True)
        t = self.old[0]
        b.js("openWin({ rel: '2026-12-08/plan.md', name: 'plan.md', ext: 'md', kind: 'text' }, false, true)")
        self.assertIn("Nouveau document : plan.md", b.js("document.getElementById('ph-note').textContent"))
        b.js(f"openTaskWin('{t}', false, true)")
        self.assertEqual(b.js("document.getElementById('ph-note').dataset.id"), "ph-docs")
        self.tap(b, "#ph-menu-btn")
        self.assertIn("2 ouverts", b.js("document.querySelector('[data-ph=ph-docs]').textContent"))
        self.tap(b, "[data-ph=ph-docs]")
        self.assertEqual(b.js("[...document.querySelectorAll('#ph-body .ph-sec h3')].map((e) => e.textContent)"), ["Tâches ouvertes 1", "Fichiers 1"])
        self.assertEqual(b.js("[document.getElementById('ph-title').textContent, document.getElementById('ph-back-t').textContent]"), ["Documents ouverts", "Menu"])
        self.shot(b, "phone-documents.png")
        self.tap(b, f"#ph-body [data-ph='t:{t}']")
        b.wait("!!document.querySelector('#ph-body .twin')")
        self.tap(b, "#ph-close")
        b.wait("document.querySelectorAll('#ph-body .ph-line').length === 1")
        self.tap(b, "#ph-back")
        b.wait(f"!{MENU}.hidden")
        self.tap(b, "[data-ph=ph-boxes]")
        b.wait("document.getElementById('ph-title').textContent === 'Boîtes'")
        self.shot(b, "phone-boxes.png")
        self.tap(b, "#ph-body [data-ph=box-new]")
        b.wait("document.activeElement?.classList.contains('mbox-name')", 5)
        b.js("phHome()")
        b.wait("document.getElementById('ph-sheet').hidden")
        self.assertTrue(b.js(f"{MENU}.hidden"))
        self.assertEqual(b.js("window.__errs.concat(window.__pollErrs)"), [])


if __name__ == "__main__":
    unittest.main()
