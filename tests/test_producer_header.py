"""Header of the Producer's window (docs/desk-header.md): tools as raised keys under the name, icons alone at every width;
counters, states, quota dial, update, menu of a tool, keyboard, nothing cut nor overlapping whatever the width. Also: the window without the management of its context (docs/session-cleanup.md, "What the desk shows"): nothing in the page
nor in the texts, `session` of /api/state reduced to what still has a reader; in a browser, header, price of an aside, menu banner."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401
import base64
import json
import re
import tempfile
import unittest
import urllib.request

import test_decisions as td  # noqa: E402  (Server)
import test_layout as tl  # noqa: E402

ROOT = tl.ROOT
SHOTS = os.environ.get("MAESTRO_SHOTS")

# A frozen reading: (run, to decide, to do, update, 5 h used, week used), busy, online
SET = """(run, pend, todo, upd, five, week, busy = true, online = true) => {
  // No reading comes back over the fake one, not even the one in progress
  const K = window.__keep = window.__keep || { renderHead, phRender }, mute = () => {};
  poll = async () => {}; renderPend = renderTodoBtn = renderUpd = mute;
  const now = Date.now() / 1000;
  D.tasks = Array.from({ length: run }, (_, i) => ({ id: 't' + i, state: 'running', project: 'p', machine: 'pc1', title: 'T' }));
  D.online = online; D.busy = busy; D.model = 'claude-opus-5-6'; D.maestro_expires = null;
  D.maestro_quota = five == null ? null : { at: now, five_hour: { used: five, resets: now + 1.1 * 3600 }, seven_day: { used: week, resets: now + 2.2 * 86400 } };
  delete sigs.mq; K.renderHead(); renderHead = mute;
  document.querySelector('#c-pend .led').className = 'led' + (pend ? ' led-s' : '');
  const put = (id, n) => { const b = document.getElementById(id); b.hidden = n == null; b.querySelector('b').textContent = n ?? 0; b.classList.toggle('none', !n); };
  put('c-pend', pend); put('c-todo', todo); put('c-upd', upd); document.getElementById('ph-q').hidden = !pend; document.querySelector('#ph-q b').textContent = pend || 0;
  K.phRender(); phRender = mute; document.getElementById('ph-q').hidden = !pend; document.querySelector('#ph-q b').textContent = pend || 0;
}"""
# Buttons of modules: one with a tooltip of its own, the others without, the last one at the end
MODS = """(names) => { MOD.buttons.splice(0).forEach((b) => b.el.remove()); window.__clicks = [];
  names.forEach((n, i) => modButton('t', { id: 'x' + i, icon: 'hist', label: n, title: i ? undefined : 'Read only', click: () => __clicks.push('x' + i) }));
  modButton('t', { id: 'x-end', icon: 'speak', label: 'End', end: true, click: () => __clicks.push('end') }); }"""
# What sticks out of the header, is cut, or is over something else
FAULTS = """(() => { const h = document.querySelector('.con-head'), H = h.getBoundingClientRect(), out = [];
  const L = [...h.querySelectorAll('h1,.con-st,.cnt,.dial,.q-figs,.tool,.ph-status,.ph-q,.ph-menu-btn')].filter((e) => e.getBoundingClientRect().width);
  const nm = (e) => e.id || e.className || e.tagName;
  for (const a of L) { const x = a.getBoundingClientRect(); if (x.right > H.right + 7 || x.left < H.left - 10 || x.top < H.top - 2 || x.bottom > H.bottom + 2) out.push('out ' + nm(a));
    for (const b of L) if (a !== b && !a.contains(b) && !b.contains(a)) { const y = b.getBoundingClientRect();
      if (Math.min(x.right, y.right) - Math.max(x.left, y.left) > 1 && Math.min(x.bottom, y.bottom) - Math.max(x.top, y.top) > 1) out.push(nm(a) + ' over ' + nm(b)); } }
  return out; })()"""
# The tools: icon alone, name in the tooltip and in the accessible name, every counter whole; [] or what is wrong
BAR = """[...document.querySelectorAll('.con-tools .tool')].filter((e) => e.offsetWidth).flatMap((e) => { const out = [], n = e.querySelector('.tool-n');
  if (e.querySelector('svg').getBoundingClientRect().width < 15) out.push('icon ' + e.id);
  if (e.innerText.trim() !== (n ? n.textContent : '')) out.push('text ' + e.id);
  if (!e.title || !e.getAttribute('aria-label')) out.push('name ' + e.id);
  if (e.scrollWidth > e.clientWidth + 1) out.push('cut ' + e.id);
  return out; })"""
CUT = "[...document.querySelectorAll('#con-sub')].filter((e) => e.offsetWidth && e.scrollWidth > e.clientWidth + 1).map((e) => e.textContent)"


@unittest.skipUnless(tl.VENV_PY.exists(), "venv de dispatch absent")
class TestState(unittest.TestCase):
    def test_session(self):
        s = td.Server()
        try:
            s.start()
            with urllib.request.urlopen(s.base + "/api/state", timeout=10) as r:
                got = json.loads(r.read())["session"]
        finally:
            s.close()
        # context: price of an aside; step, mode: deploy.sh; wait, last: why a cleanup waits or failed
        self.assertEqual(set(got), {"context", "mode", "step", "wait", "last"})


class TestPage(unittest.TestCase):
    def test_nothing_left(self):
        for name in ("index.html", "app.js", "app.css"):
            text = (ROOT / "web" / "static" / name).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"c-ctx|con-ctx|ctx-tip|ctxAsk|api/session/reset", text), name)


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestDesk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = td.Server()
        cls.addClassCleanup(cls.s.close)
        cls.s.start()
        prof = tempfile.TemporaryDirectory(prefix="header-cdp-")
        cls.addClassCleanup(prof.cleanup)
        cls.b = tl.Cdp(prof.name)
        cls.addClassCleanup(cls.b.close)
        cls.b.screen(1600, 1000, False)
        cls.b.goto(cls.s.base + "/")
        cls.b.wait("typeof D !== 'undefined' && !!D")

    def setUp(self):
        self.b.screen(1600, 1000, False)
        self.b.goto(self.s.base + "/")
        self.b.wait("typeof D !== 'undefined' && !!D && Maestro.modules.ready && typeof modButton === 'function'")
        self.b.js("window.__errs = []; addEventListener('error', (e) => __errs.push(e.message))")

    def set(self, *a):
        self.b.js(f"({SET})({','.join(json.dumps(x) for x in a)})")

    def mods(self, *names):
        self.b.js(f"({MODS})({json.dumps(names)})")

    def text(self, sel):
        return self.b.js(f"document.querySelector({json.dumps(sel)}).innerText.replace(/\\s+/g, ' ').trim()")

    def shot(self, name):
        if not SHOTS:
            return
        r = self.b.js("(() => { const r = document.getElementById('o-console').getBoundingClientRect(); return [r.x, r.y, r.width]; })()")
        ph = self.b.js("isPhone()")
        clip = dict(x=0, y=0, width=390, height=250, scale=2) if ph else dict(x=max(0, r[0] - 15), y=max(0, r[1] - 15), width=r[2] + 30, height=300, scale=2)
        png = self.b.page("Page.captureScreenshot", format="png", clip=clip)["data"]
        with open(os.path.join(SHOTS, name + ".png"), "wb") as f:
            f.write(base64.b64decode(png))

    def flat(self, width=None):
        """The map at 100 %, the console alone at the top left (width: another one than its own)."""
        self.b.js("""(() => { const s = document.createElement('style'); s.textContent = `html:not(.phone) #world{transform:none!important}
          html:not(.phone) #o-console{left:20px!important;top:60px!important;transition:none!important%s}`; document.head.append(s); })()""" % (f";width:{width}px" if width else ""))

    def test_header(self):
        kids = "[...document.querySelector(%s).children].map((e) => e.id || e.classList[0] || e.tagName).join(' ')"
        self.assertEqual(self.b.js(kids % "'.con-head'"), "con-row")
        self.assertEqual(self.b.js(kids % "'.con-row'"), "logo con-id counters c-quota ph-only")
        self.assertEqual(self.b.js(kids % "'.con-id'"), "con-t1 ph-status con-tools")
        self.mods("Mail", "Tickets")
        self.assertEqual(self.b.js(kids % "'.con-tools'"), "hist-btn jr-btn mem-btn x0 x1 dl-btn pi-btn c-upd x-end")
        named = lambda i: self.b.js(f"(() => {{ const e = document.getElementById('{i}'); return [e.title, e.getAttribute('aria-label')]; }})()")  # noqa: E731
        self.assertEqual(named("x0"), ["Mail · Read only", "Mail"], "the tooltip says the name")
        self.assertEqual(named("x1"), ["Tickets", "Tickets"])
        self.assertEqual(named("c-upd")[0], "Mise à jour · Une nouvelle version de MaestroDesk est publiée")

    def test_each_tool_opens(self):
        """One click each, as before."""
        b = self.b
        self.mods("Mail")
        for sel, win in (("#hist-btn", "hist"), ("#jr-btn", "jr"), ("#mem-btn", "mem"), ("#dl-btn", "talks"), ("#pi-btn", "pis")):
            self.assertFalse(b.js(f"document.querySelector('{sel}').hidden"), sel)
            b.js(f"document.querySelector('{sel}').click()")
            b.wait(f"[...objs.keys()].includes('{win}')", 5)
        b.js("document.querySelector('#x0').click(); document.querySelector('#x-end').click()")
        self.assertEqual(b.js("__clicks"), ["x0", "end"])
        self.set(0, 0, 0, 3, .2, .2)
        for sel, win in (("#c-todo", "af"), ("#c-upd", "upd")):
            b.js(f"document.querySelector('{sel}').click()")
            b.wait(f"[...objs.keys()].includes('{win}')", 5)
        self.assertEqual(b.js("__errs"), [])

    def test_states(self):
        b = self.b
        led = "document.querySelector('#c-busy .led').className"
        self.set(2, 1, 7, None, .26, .28)
        self.assertEqual(self.text(".counters"), "2 en cours 1 en attente 7 à faire")
        self.assertEqual((self.text("#con-sub"), b.js(led)), ("réfléchit · hôte · Opus 5.6", "led on"))
        self.assertTrue(b.js("document.getElementById('c-upd').hidden"))
        self.set(1, 0, 0, 0, .26, .28)  # at zero, the same box as the others
        self.assertEqual(b.js("new Set([...document.querySelectorAll('.cnt')].map((e) => { const r = e.getBoundingClientRect(); return [r.left, r.height].map(Math.round).join(); })).size"), 1)
        self.assertEqual(b.js("getComputedStyle(document.querySelector('#c-upd .tool-n')).boxShadow"), "none")
        self.set(0, None, None, None, .26, .28, False)  # nothing waits: the counters to click are away, as before
        self.assertEqual((self.text(".counters"), self.text("#con-sub"), b.js(led)), ("0 en cours", "à l’écoute · hôte · Opus 5.6", "led led-t"))
        self.set(0, 0, 0, 3, None, None, False, False)
        self.assertEqual((self.text("#con-sub"), b.js(led), self.text(".q-figs")), ("arrêté, voir sur l’hôte", "led led-r", "quota pas encore relevé"))
        self.assertEqual(self.text("#c-upd"), "3")

    def test_quota_dial(self):
        b = self.b
        dial = """(() => { const d = document.querySelector('#c-quota .dial'), v = (n) => d.style.getPropertyValue(n); return [d.querySelector('b').textContent, v('--c5'), v('--k5'), v('--m5'), v('--c7'), v('--m7'),
          ['busy', 'dim', 'crit'].filter((c) => d.classList.contains(c)).join(' '), d.title.length > 20]; })()"""
        figs = "[...document.querySelectorAll('#c-quota .q-fig')].map((e) => [e.innerText.replace(/\\s+/g, ' ').trim(), e.classList.contains('crit'), e.title.length > 20])"
        self.set(1, 0, 0, None, .26, .28)
        self.assertEqual(b.js(dial), ["26", "var(--o)", "26%", "78%", "var(--v)", "69%", "busy", True])
        self.assertEqual(b.js(figs), [["5 h 26 %", False, True], ["sem. 28 %", False, True]])
        self.set(1, 0, 0, None, .88, .61, False)  # 5 h: 78 % of the window gone, 10 points ahead; week: behind its pace
        self.assertEqual(b.js(dial), ["88", "var(--r)", "78%", "88%", "var(--v)", "69%", "", True])
        self.assertEqual(b.js(figs), [["5 h 88 % +10", False, True], ["sem. 61 %", False, True]])
        for five, text in ((.97, "97"), (1, "100")):
            self.set(1, 0, 0, None, five, .2)
            self.assertEqual((b.js(dial)[0], b.js(dial)[6], [f[1] for f in b.js(figs)]), (text, "busy crit", [True, False]))
            self.assertEqual(b.js("(() => { const c = document.querySelector('#c-quota .dial-core'); return c.scrollWidth <= c.clientWidth; })()"), True)
            self.shot(f"quota-{text}")
        self.set(1, 0, 0, None, None, None)
        self.assertEqual((b.js(dial)[0], b.js(dial)[6], b.js(figs)), ("—", "busy dim", []))
        self.assertIn("quota", b.js("document.querySelector('#c-quota .dial').title").lower())
        self.shot("quota-unknown")

    def test_nothing_cut(self):
        """Wide, narrow and phone; light and dark; usual, loaded, long names; screen enlarged."""
        b = self.b
        usual, loaded = (2, 1, 7, None, .26, .28), (112, 114, 123, 103, .88, .61)
        short, long = ("Mail", "Tickets"), ("Internal messages", "Customer support tickets", "Another long module name")
        for fmt, w in (("wide", None), ("narrow", 640), ("phone", None)):
            for dpr in (1, 1.5):
                b.page("Emulation.setDeviceMetricsOverride", width=390 if fmt == "phone" else round(1706 / dpr), height=844, deviceScaleFactor=dpr, mobile=fmt == "phone")
                b.goto(self.s.base + "/")
                b.wait("typeof D !== 'undefined' && !!D && Maestro.modules.ready")
                self.flat(w)
                for what, st, names in (("usual", usual, short), ("loaded", loaded, short), ("long", loaded, long)):
                    self.mods(*names)
                    self.set(*st)
                    for theme in ("dark", "light"):
                        b.js(f"document.documentElement.setAttribute('data-theme', '{theme}')")
                        with self.subTest(fmt=fmt, dpr=dpr, what=what, theme=theme):
                            self.assertEqual(b.js(FAULTS), [])
                            self.assertEqual(b.js(CUT), [])
                            self.assertEqual(b.js(BAR), [])
                            if fmt != "phone":  # one line of tools, two when narrow, three with still more tools
                                self.assertLessEqual(b.js("document.querySelector('.con-head').offsetHeight"), 90 if fmt == "wide" else 175 if what == "long" else 135)
                                self.assertEqual(b.js("document.querySelector('.dial').offsetWidth"), 84 if fmt == "wide" else 58)
                        if dpr == 1:
                            self.shot(f"{fmt}-{what}-{theme}")

    def test_resize(self):
        """From wide to narrow and back: nothing over anything, nothing out, the same answer both ways."""
        b = self.b
        self.flat()
        self.mods("Mail", "Tickets", "Notes")
        self.set(12, 14, 23, 12, .88, .61)
        widths = [*range(1500, 619, -40), 860, 852, 851, 850, 620]
        seen = {}
        for w in widths + widths[::-1]:
            b.js(f"document.getElementById('o-console').style.setProperty('width', '{w}px', 'important')")
            with self.subTest(width=w):
                self.assertEqual((b.js(FAULTS), b.js(BAR), b.js(CUT)), ([], [], []))
                h = b.js("document.querySelector('.con-head').offsetHeight")
                self.assertEqual(seen.setdefault(w, h), h)
        self.assertEqual(b.js("__errs"), [])

    def test_counter_of_a_module(self):
        """A module adds its own counter to its tool: shown whole, the tool keeps its size."""
        b = self.b
        self.mods("Mail")
        size = b.js("document.getElementById('x0').offsetWidth")
        b.js("""(() => { const e = document.getElementById('x0'); e.style.position = 'relative';
          e.insertAdjacentHTML('beforeend', '<span id="x-n" style="position:absolute;top:-5px;right:-6px;height:16px;padding:0 4px">99+</span>'); })()""")
        self.assertEqual(b.js("document.getElementById('x0').offsetWidth"), size)
        self.assertTrue(b.js("""(() => { const r = document.getElementById('x-n').getBoundingClientRect(), e = document.elementFromPoint(r.x + r.width / 2, r.y + 3); return !!e.closest('#x0'); })()"""))

    def test_mouse_and_keyboard(self):
        """Hover, real click, Tab through the tools in the order of the line with a visible focus, Enter opens."""
        b = self.b
        self.flat()
        self.mods("Mail")
        self.set(2, 1, 7, 3, .26, .28)
        box = lambda i: b.js(f"(() => {{ const r = document.getElementById('{i}').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")  # noqa: E731
        look = lambda i: b.js(f"getComputedStyle(document.getElementById('{i}')).backgroundImage")  # noqa: E731
        before, (x, y) = look("x0"), box("x0")
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        self.assertNotEqual(look("x0"), before)
        for kind in ("mousePressed", "mouseReleased"):
            b.page("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)
        self.assertEqual(b.js("__clicks"), ["x0"])
        b.js("document.getElementById('hist-btn').focus()")
        order = []
        for _ in range(8):
            order.append(b.js("document.activeElement.id"))
            if len(order) > 1:
                self.assertEqual(b.js("getComputedStyle(document.activeElement).outlineStyle"), "solid", order[-1])
            for kind in ("keyDown", "keyUp"):
                b.page("Input.dispatchKeyEvent", type=kind, key="Tab", code="Tab", windowsVirtualKeyCode=9)
        self.assertEqual(order, ["hist-btn", "jr-btn", "mem-btn", "x0", "dl-btn", "pi-btn", "c-upd", "x-end"])
        b.js("document.getElementById('x-end').focus()")
        for kind, text in (("keyDown", "\r"), ("keyUp", "")):
            b.page("Input.dispatchKeyEvent", type=kind, key="Enter", code="Enter", windowsVirtualKeyCode=13, text=text)
        self.assertEqual(b.js("__clicks"), ["x0", "end"])

    def test_price_of_an_aside(self):
        self.assertIn("165k", self.b.js("(() => { const s = D.session; D.session = {...s, context: 165000}; const t = asideFullCost(); D.session = s; return t; })()"))

    def test_button_of_the_menu_banner(self):
        self.assertEqual(self.b.js("""(() => { const d = document.createElement('div'); d.className = 'b-menu';
          d.innerHTML = '<button type="button" class="ctx-btn">x</button>'; document.body.append(d);
          const c = getComputedStyle(d.firstChild), r = [Math.round(parseFloat(c.height)), Math.round(parseFloat(c.borderTopWidth)), c.cursor].join(' '); d.remove(); return r; })()"""), "34 1 pointer")  # rounded: the page may be scaled


if __name__ == "__main__":
    unittest.main()
