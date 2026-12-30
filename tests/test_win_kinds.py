"""Every kind of window of the core, on the PC and on the phone: opened, page
reloaded, found again as it was, closed; then a saved layout that holds all of them, old kinds and unknown ones included.
What is read is the layout itself (`wins`, as sent to the host): its format may not change, an older desk reads it back.
Headless Chromium through CDP, real app.py on a free port, temporary folders (tools of test_boite.py).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_win_kinds"""
import json
import sys
import time
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lang_fr  # noqa: E402,F401  (French texts checked)
import test_boite as tb  # noqa: E402
import test_decisions as td  # noqa: E402
import test_layout as tl  # noqa: E402

MEET, TALK, MSG = "r1209-210000-aaaa", "c1209-210000-bbbb", "m1"
FILE = {"rel": "2026-12-08/plan.md", "name": "plan.md", "ext": "md", "kind": "text"}
IMGS = [{"rel": f"2026-12-08/{n}.png", "name": f"{n}.png", "ext": "png", "kind": "image", "inline": False} for n in ("a", "b")]
# Tools: window id, type in the layout, opener, « its own state is empty » once closed
TOOLS = [
    ("jr", "jr", "openJrWin()", "jr.el === null && jr.data === null && jr.sig === ''"),
    ("mem", "mem", "openMemWin()", "mem.el === null && mem.sig === ''"),
    ("hist", "hist", "openHistWin()", "hist.el === null && hist.sig === ''"),
    ("talks", "talks", "openTalksWin()", "talkList.el === null && talkList.sig === ''"),
    ("upd", "update", "openUpdWin()", "upd.el === null && upd.sig === ''"),
    ("pis", "pis", "openPisWin()", "pi.list.el === null && pi.list.sig === ''"),
    ("af", "todo", "openTodoWin()", "af.el === null && af.sig === '' && af.lsig === ''"),
]
MEMO = {"mem", "hist", "ad", "af", "upd", "pis"}  # place and size kept after closing (key `memo` of the layout)
WINS = "JSON.parse(snapshot()).wins"


def post(base, path, body):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers={"X-Maestro": "1", "Origin": base, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium or the dispatch venv is missing")
class Kinds(unittest.TestCase):
    task, browser, tearDown = (getattr(tb.TestBoite, n) for n in ("task", "browser", "tearDown"))

    def setUp(self):
        self.s = td.Server()
        self.n = 0
        self.t1, self.t2, self.t3 = self.task(), self.task(), self.task()
        self.s.set_loops([td.loop("disque", "Quel disque ?"), td.loop("serveur", "Lancer le serveur", kind="action", steps=["Un", "Deux"])])
        self.s.start()
        self.profs, self.brs = [], []
        post(self.s.base, "/api/postits", {"ops": [{"op": "new", "title": "Courses", "body": "Pain"}]})
        post(self.s.base, "/api/mindmaps", {"ops": [{"op": "new", "title": "Carte", "text": "- Racine\n  - Un"}]})
        post(self.s.base, "/api/boxes", {"ops": [{"op": "new", "id": "alpha", "name": "Alpha", "x": 40, "y": 60}]})
        self.note = self.get("/api/postits")["notes"][0]["id"]
        self.map = self.get("/api/mindmaps")["maps"][0]["id"]
        # Windows of one content: id, type (None: a file has none), opener, state once closed
        self.docs = [
            ("t:" + self.t1, "task", f"openTaskWin('{self.t1}')", "taskWins.size === 0"),
            ("r:" + self.t2, "report", f"openReportWin('{self.t2}')", f"repWins.size === 0 && tasksRead.has('{self.t2}')"),
            ("mt:" + MEET, "meeting", f"openMeetWin('{MEET}')", "meetWins.size === 0"),
            ("dl:" + TALK, "talk", f"openTalkWin('{TALK}')", "talkWins.size === 0"),
            ("g:" + MSG, "gal", f"openGalWin({json.dumps({'id': MSG, 'files': IMGS})})", "true"),
            ("n:" + self.note, "note", f"openNoteWin('{self.note}')", "piWins.size === 0"),
            ("m:" + self.map, "mindmap", f"MMUI.openCard('{self.map}')", "true"),
            ("u:" + FILE["rel"], None, f"openWin({json.dumps(FILE)})", "true"),
        ]

    def get(self, path):
        with urllib.request.urlopen(self.s.base + path, timeout=5) as r:
            return json.loads(r.read())

    def ready(self, b):
        b.wait("Maestro.modules.ready && document.getElementById('net-led').className.includes('led-t') && !!D && mbLoaded && pi.loaded && MMUI.st.loaded", 20)
        b.settle()

    def reload(self, b):
        b.js("saveNow()")
        b.goto("about:blank")  # pagehide: the last change goes out
        time.sleep(1)
        b.goto(self.s.base + "/")
        self.ready(b)

    def no_error(self, b):
        self.assertEqual(b.js("window.__pollErrs"), [])

    def start(self, layout=None, phone=False):
        if layout:
            post(self.s.base, "/api/layout", {"c": "phone" if phone else "desktop", "layout": layout})
        b = self.browser(360, 780, mobile=True) if phone else self.browser()
        self.ready(b)
        return b

    def close_x(self, b, wid, clean):
        """Closed by its ×: element, place and entry of the layout gone, state of its script emptied."""
        others = b.js(f"Object.keys({WINS}).filter((k) => k !== {json.dumps(wid)}).sort()")
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .win-x\").click()")
        b.wait(f"!document.querySelector(\"[data-obj='{wid}']\")", 5)
        self.assertEqual(b.js(f"[objs.has({json.dumps(wid)}), {json.dumps(wid)} in wins, {json.dumps(wid)} in pos, order.includes({json.dumps(wid)}), !!({clean})]"), [False, False, False, False, True])
        self.assertEqual(b.js(f"Object.keys({WINS}).sort()"), others)
        self.assertEqual(b.js(f"!!memo[{json.dumps(wid)}]"), wid in MEMO)

    # ---------- PC ----------

    def test_pc_open_reload_close(self):
        b = self.start()
        b.wait("objs.has('ad')", 10)  # a decision waits: « To decide » opens by itself
        kinds = TOOLS + self.docs
        for wid, typ, call, _ in kinds:
            with self.subTest(open=wid):
                b.js(call)
                b.wait(f"objs.has({json.dumps(wid)})", 5)
                self.assertEqual(b.js(f"wins[{json.dumps(wid)}].type ?? null"), typ)
        b.js(f"boxAdd(boxItem('report', '{self.t1}'), false)")
        b.js("openAside({ quote: 'un passage', source: { label: 'x', kind: 'chat' } })")
        aside = b.js("[...objs.keys()].find((k) => k.startsWith('a:'))")
        self.assertTrue(aside)
        time.sleep(1.5)  # first reads of the windows: names, day and tab kept in the layout
        before, places = b.js(WINS), b.js("JSON.parse(snapshot()).pos")
        self.assertEqual(set(before), {k[0] for k in kinds} | {"ad", "box", "bx:alpha", aside})
        self.reload(b)
        after, places2 = b.js(WINS), b.js("JSON.parse(snapshot()).pos")
        for wid in sorted(set(before) - {aside}):
            with self.subTest(found=wid):
                self.assertEqual({k: v for k, v in after.get(wid, {}).items() if k != "unseen"}, {k: v for k, v in before[wid].items() if k != "unseen"})
                self.assertEqual(places2.get(wid), places[wid])
                self.assertTrue(b.js(f"!!objs.get({json.dumps(wid)})?.isConnected"))
        self.assertEqual(set(after), set(before) - {aside}, "an aside is never reopened")
        self.assertFalse(b.js(f"{json.dumps(aside)} in pos"))
        # Read again after the reload: each window has its content
        for expr in (f"taskWins.get('{self.t1}').data", f"repWins.get('{self.t2}').data", "jr.data", "mem.data", "hist.sig", "upd.sig", "af.sig", "ad.sig", "talkList.sig", "pi.list.sig"):
            with self.subTest(read=expr):
                b.wait(f"!!({expr})", 10)
        for wid, _, _, clean in kinds + [("ad", "", "", "ad.el === null && ad.sig === '' && ad.lsig === '' && ad.empty === 0")]:
            with self.subTest(close=wid):
                self.close_x(b, wid, clean)
        b.js("openAside({ quote: 'un passage', source: { label: 'x', kind: 'chat' } })")
        self.close_x(b, b.js("[...objs.keys()].find((k) => k.startsWith('a:'))"), "asides.size === 0")
        for _ in range(2):  # the box is emptied in two clicks
            b.js("document.querySelector(\"[data-obj='box'] .fbox-x\").click()")
        self.assertFalse(b.js("objs.has('box') || 'box' in wins"))
        post(self.s.base, "/api/boxes", {"ops": [{"op": "del", "id": "alpha"}]})
        b.wait("!objs.has('bx:alpha') && !('bx:alpha' in wins)", 10)
        self.reload(b)
        self.assertEqual(b.js(WINS), {})
        self.no_error(b)

    def all_kinds(self):
        """Entries of a saved layout, every key filled in: {id: entry}, as the desk writes them today."""
        t1, t2 = self.t1, self.t2
        return {
            "jr": {"type": "jr", "w": 900, "h": 700, "day": time.strftime("%Y-%m-%d"), "ft": "task", "mach": "", "grp": "h"},
            "mem": {"type": "mem", "tab": "instructions", "w": 700, "h": 600, "min": True},
            "hist": {"type": "hist", "w": 610, "h": 620, "arch": False},
            "talks": {"type": "talks", "w": 500, "h": 510, "arch": True},
            "upd": {"type": "update", "w": 520, "h": 530, "min": True},
            "pis": {"type": "pis", "w": 440, "h": 450},
            "af": {"type": "todo", "w": 800, "h": 600, "sel": "serveur"},
            "ad": {"type": "decide", "w": 1000, "h": 700, "sel": "l:disque", "unseen": True},
            "t:" + t1: {"type": "task", "task": t1, "w": 710, "h": 720, "unseen": True, "auto": True},
            "r:" + t2: {"type": "report", "task": t2, "name": "Tâche 2", "w": 650, "h": 660, "min": True, "auto": True},
            "mt:" + MEET: {"type": "meeting", "meeting": MEET, "name": "Point", "w": 690, "h": 700},
            "dl:" + TALK: {"type": "talk", "talk": TALK, "name": "Essai", "w": 670, "h": 680, "min": True},
            "g:" + MSG: {"type": "gal", "msg": MSG, "files": IMGS, "w": 560, "h": 430},
            "n:" + self.note: {"type": "note", "note": self.note, "min": True},
            "m:" + self.map: {"type": "mindmap", "map": self.map, "unseen": True},
            "u:" + FILE["rel"]: {**FILE, "w": 820, "h": 830, "min": True},
            "box": {"type": "box", "items": [{"k": "report", "id": t1, "at": 5}], "min": True},
            "bx:alpha": {"min": True, "type": "mbox", "box": "alpha"},
        }

    DROPPED = {  # never shown again: thrown away, old kinds, entry without its target, kind of no module
        "a:old": {"type": "aside", "name": "Aparté", "w": 560, "h": 680}, "d:l:disque": {"type": "decision", "key": "l:disque"},
        "mt:": {"type": "meeting"}, "dl:": {"type": "talk"}, "nd:1": {"type": "note", "draft": True}, "m:none": {"type": "mindmap"},
        "g:none": {"type": "gal", "msg": "none", "files": []},
        "screen:pc-a": {"type": "screen", "w": 500, "h": 400}, "what": {"type": "never-seen", "w": 500, "h": 400}, "odd": {"type": "constructor", "w": 500, "h": 400},
    }

    def layout(self, wins, **kw):
        ids = list(wins)
        return {"wins": wins, "pos": {"console": [760, 200], **{k: [40 + 20 * i, 60 + 20 * i] for i, k in enumerate(ids)}}, "order": ["console"] + ids,
                "view": {"x": 0, "y": 0, "z": 0.5}, "sizes": {}, "nav": False, "screen": {"w": 1600, "h": 1000}, "memo": {}, "read": [],
                "dec": {"seen": ["l:disque"], "sent": {}, "reask": {}}, "auto": {"rep": [self.t1, self.t2, self.t3], "doc": [], "meet": []}, **kw}

    def test_pc_saved_layout(self):
        keep = self.all_kinds()
        lay = self.layout({**keep, **self.DROPPED, "pile": {"type": "pile", "items": [self.t2]}})
        lay["pos"]["bx:alpha"] = [40, 60]  # place of the server
        b = self.start(lay)
        got = b.js(WINS)
        self.assertEqual(sorted(got), sorted(keep))
        for wid, w in keep.items():
            if wid != "box":
                with self.subTest(kind=wid):
                    self.assertEqual(got[wid], w)
                    self.assertEqual(b.js(f"pos[{json.dumps(wid)}]"), lay["pos"][wid])
                    self.assertEqual(b.js(f"objs.get({json.dumps(wid)}).classList.contains('min')"), bool(w.get("min")))
        # Old pile of reports: poured into the box, behind what it holds
        self.assertEqual([(i["k"], i["id"]) for i in got["box"]["items"]], [("report", self.t1), ("report", self.t2)])
        self.assertEqual(b.js("[wins.box.min, objs.get('box').classList.contains('min')]"), [True, True])
        self.assertEqual(b.js("Object.keys(pos).filter((k) => !objs.has(k))"), [])
        self.assertEqual(b.js(f"JSON.parse(snapshot()).order.filter((k) => {json.dumps(list(keep))}.includes(k)).length"), len(keep))
        self.assertNotIn("d:l:disque", b.js("JSON.parse(snapshot()).order"))
        end = time.time() + 10  # the old entries leave the host too
        while time.time() < end and set(self.s.layout_of()["wins"]) != set(keep):
            time.sleep(0.3)
        self.assertEqual(set(self.s.layout_of()["wins"]), set(keep))
        self.no_error(b)

    def test_module_window_of_a_failed_script_is_kept(self):
        """A script of a module that did not load: its windows wait for the next load, not shown."""
        b = self.start()
        b.page("Page.enable")
        b.page("Page.addScriptToEvaluateOnNewDocument", source="""(() => { const f = window.fetch; window.fetch = async (u, o) => {
          const r = await f(u, o); if (String(u) !== '/api/modules') return r;
          const j = await r.json(); j.modules.push({ id: 'broken', enabled: true, loaded: true, js: ['/api/m/broken/static/none.js'], css: [] });
          return new Response(JSON.stringify(j), { status: 200, headers: { 'Content-Type': 'application/json' } }); }; })()""")
        b.goto("about:blank")
        time.sleep(1)
        post(self.s.base, "/api/layout", {"c": "desktop", "force": True, "layout": self.layout({"screen:pc-a": {"type": "screen", "w": 500, "h": 400}})})
        b.goto(self.s.base + "/")
        self.ready(b)
        self.assertEqual(b.js("[wins['screen:pc-a'], objs.has('screen:pc-a')]"), [{"type": "screen", "w": 500, "h": 400}, False])
        self.assertTrue(b.js("MOD.failed"))

    def test_pc_reread(self):
        """What each poll draws again, what a window reads when it comes back in sight, names a module may not take."""
        b = self.start(self.layout(self.all_kinds()))
        # Only what runs inside a step of the poll counts: a talk has a timer of its own too
        b.js("""window.__seen = {}; window.__on = false; (() => { const spy = (n, f) => (...a) => { if (__on) (__seen[n] ??= []).push(a); return f(...a); };
          const step = pollStep; pollStep = (fn) => { __on = true; try { step(fn); } finally { __on = false; } };
          refreshTaskWin = spy('task', refreshTaskWin); refreshMeetWin = spy('meet', refreshMeetWin); renderMeetIds = spy('ids', renderMeetIds); refreshTalkWin = spy('talk', refreshTalkWin);
          renderReportWin = spy('rep', renderReportWin); renderBox = spy('box', renderBox); renderAd = spy('ad', renderAd); renderTodo = spy('af', renderTodo); renderUpd = spy('upd', renderUpd);
          renderHist = spy('hist', renderHist); renderTalkList = spy('talks', renderTalkList); refreshMem = spy('mem', refreshMem); refreshJr = spy('jr', refreshJr); })()""")
        b.wait("['task', 'meet', 'ids', 'talk', 'rep', 'box', 'ad', 'af', 'upd', 'hist', 'talks'].every((k) => __seen[k])", 10)
        self.assertEqual(b.js("[__seen.task[0], __seen.ids[0], __seen.meet[0], __seen.talk[0], __seen.rep[0]]"), [[self.t1], [MEET], [MEET], [TALK], [self.t2]])
        for wid, want in {"t:" + self.t1: {"task": [[self.t1, True]]}, "dl:" + TALK: {"talk": [[TALK, True]]}, "mem": {"mem": [[]]}, "jr": {"jr": [[]]}}.items():
            with self.subTest(wake=wid):
                self.assertEqual(b.js(f"(() => {{ __seen = {{}}; __on = true; wakeNow({json.dumps(wid)}); __on = false; return __seen; }})()"), want)
        self.assertEqual(b.js(f"(() => {{ __seen = {{}}; __on = true; for (const id of objs.keys()) if (!/^(t:|dl:|mem$|jr$)/.test(id)) wakeNow(id); __on = false; return __seen; }})()"), {})
        taken = "(t, s) => { try { modWindow('x', t, s || {}); return false; } catch (e) { return true; } }"
        types = ["aside", "task", "mem", "hist", "jr", "report", "box", "pile", "mbox", "meeting", "talks", "talk", "decision", "decide", "todo", "gal", "update", "note", "pis", "mindmap"]
        self.assertEqual(b.js(f"{json.dumps(types)}.filter((t) => !({taken})(t))"), [])
        pre = ["t:", "r:", "mt:", "d:", "a:", "f:", "u:", "m:", "q:", "g:", "dl:", "bx:"]
        self.assertEqual(b.js(f"{json.dumps(pre)}.filter((p, i) => !({taken})('probe-' + i, {{ prefix: p }}))"), [])
        self.assertEqual(b.js(f"['mem', 'hist', 'jr', 'talks', 'af', 'upd', 'pis'].filter((t) => !({taken})(t, {{ tool: true }}))"), [])
        self.assertFalse(b.js(f"({taken})('probe', {{ prefix: 'probe:' }})"), "a free name is accepted")

    # ---------- phone ----------

    # window id: (title of the bar, full title, « Close » shown, in « Open documents »)
    def phone_rows(self):
        tool = {"jr": "Journal", "mem": "Mémoire", "hist": "Historique", "talks": "Discussions", "upd": "Mise à jour", "pis": "Pense-bêtes", "af": "À faire"}
        rows = {k: (v, v, k == "upd", False) for k, v in tool.items()}
        rows.update({"t:" + self.t1: ("Tâche", "Tâche 1", True, True), "r:" + self.t2: ("Rapport", "Tâche 2", True, True), "mt:" + MEET: ("Réunion", "Point", True, True),
                     "dl:" + TALK: ("Discussion", "Essai", True, True), "g:" + MSG: ("Images", "Images · 2", True, True), "n:" + self.note: ("Pense-bête", "Courses", True, True),
                     "m:" + self.map: ("Mind map", "Carte", True, True), "u:" + FILE["rel"]: ("Document", "plan.md", True, True),
                     "box": ("Boîte", None, True, False), "bx:alpha": ("Alpha", "Alpha", False, False)})
        return rows

    def test_phone_saved_layout(self):
        keep = self.all_kinds()
        del keep["ad"]  # the phone has its own list of decisions
        keep["r:" + self.t2]["pin"] = True  # else a report does not stay open on the phone
        keep["t:" + self.t1]["at"] = 1700000000
        lay = self.layout({**keep, **self.DROPPED, "ad": self.all_kinds()["ad"], "r:" + self.t3: {"type": "report", "task": self.t3, "name": "x", "w": 640, "h": 720}}, inbox={"since": int(time.time()), "ko": []})
        b = self.start(lay, phone=True)
        got = b.js(WINS)
        self.assertEqual(sorted(got), sorted(keep))
        for wid, w in keep.items():
            if wid != "box":
                with self.subTest(kind=wid):
                    self.assertEqual(got[wid], w)
        rows = self.phone_rows()
        self.assertEqual(sorted(rows), sorted(keep))
        self.assertEqual(sorted(b.js("phDocs().map(([id]) => id)")), sorted(k for k, v in rows.items() if v[3]))
        for wid, (short, full, close, _) in rows.items():
            with self.subTest(panel=wid):
                b.js(f"phOpen({json.dumps(wid)})")
                self.assertEqual(b.js("[document.getElementById('ph-title').textContent, !document.getElementById('ph-close').hidden]"), [short, close])
                self.assertTrue(b.js(f"!!document.querySelector(\"#ph-body > [data-obj='{wid}']\")"))
                if full:
                    self.assertEqual(b.js(f"phTitle({json.dumps(wid)}, true)"), full)
                else:
                    self.assertTrue(b.js(f"phTitle({json.dumps(wid)}, true)").startswith("Boîte · "))
        self.no_error(b)

    def test_phone_open_reload_close(self):
        b = self.start(phone=True)
        b.js("upd.data = { available: true, latest: 'abc', behind: 3, commits: [] }")
        for wid, typ, _, _ in TOOLS:  # by the menu
            with self.subTest(open=wid):
                b.js("phMenuOpen()")
                b.wait(f"!!document.querySelector('#ph-menu-in [data-ph={wid}]')", 5)
                b.js(f"document.querySelector('#ph-menu-in [data-ph={wid}]').click()")
                b.wait(f"phStack.at(-1) === {json.dumps(wid)}", 5)
                self.assertEqual(b.js(f"[wins[{json.dumps(wid)}].type, document.getElementById('ph-back-t').textContent !== '']"), [typ, True])
        for wid, typ, call, _ in self.docs:
            with self.subTest(open=wid):
                b.js(call)
                b.wait(f"phStack.at(-1) === {json.dumps(wid)}", 5)
                self.assertEqual(b.js(f"wins[{json.dumps(wid)}].type ?? null"), typ)
        time.sleep(1.5)
        before = b.js(WINS)
        self.assertEqual(set(before), {k[0] for k in TOOLS + self.docs} | {"bx:alpha"})
        rep = "r:" + self.t2  # read: closed when its panel is left
        self.reload(b)
        after = b.js(WINS)
        self.assertEqual(set(after), set(before) - {rep})
        for wid in sorted(after):
            with self.subTest(found=wid):
                self.assertEqual(after[wid], before[wid])
        for wid, _, _, clean in [("upd", "update", "", TOOLS[4][3])] + self.docs:
            with self.subTest(close=wid):
                b.js(f"openReportWin('{self.t2}')" if wid == rep else f"phOpen({json.dumps(wid)})")
                b.wait(f"phStack.at(-1) === {json.dumps(wid)} && !document.getElementById('ph-close').hidden", 5)
                b.js("document.getElementById('ph-close').click()")
                b.wait(f"!objs.has({json.dumps(wid)}) && !phStack.length", 5)
                self.assertEqual(b.js(f"[{json.dumps(wid)} in wins, {json.dumps(wid)} in pos, !!({clean})]"), [False, False, True])
        self.reload(b)
        self.assertEqual(set(b.js(WINS)), {k[0] for k in TOOLS if k[0] != "upd"} | {"bx:alpha"}, "a tool stays: no « Close »")
        self.no_error(b)


if __name__ == "__main__":
    unittest.main()
