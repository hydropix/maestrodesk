"""Header of the Producer's window (docs/desk-header.md): a line, then the toolbar with its names; counters, states, quota bars,
update, menu of the voice, nothing cut nor overlapping whatever the width. Also: the window without the management of its context (docs/session-cleanup.md, "What the desk shows"): nothing in the page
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
# Buttons of modules: some with a short name, one without, one at the end
MODS = """(names) => { MOD.buttons.splice(0).forEach((b) => b.el.remove()); window.__clicks = [];
  names.forEach((n, i) => modButton('t', { id: 'x' + i, icon: 'hist', label: n + ' (long name)', short: n, click: () => __clicks.push('x' + i) }));
  modButton('t', { id: 'x-end', icon: 'speak', label: 'End', end: true, click: () => __clicks.push('end') }); }"""
# What sticks out of the header, is cut, or is over something else
FAULTS = """(() => { const h = document.querySelector('.con-head'), H = h.getBoundingClientRect(), out = [];
  const L = [...h.querySelectorAll('h1,.con-st,.cnt,.con-quota,.tool,.ph-status,.ph-q,.ph-menu-btn')].filter((e) => e.getBoundingClientRect().width);
  const nm = (e) => e.id || e.className || e.tagName;
  for (const a of L) { const x = a.getBoundingClientRect(); if (x.right > H.right + 7 || x.left < H.left - 10 || x.top < H.top - 2 || x.bottom > H.bottom + 2) out.push('out ' + nm(a));
    for (const b of L) if (a !== b && !a.contains(b) && !b.contains(a)) { const y = b.getBoundingClientRect();
      if (Math.min(x.right, y.right) - Math.max(x.left, y.left) > 1 && Math.min(x.bottom, y.bottom) - Math.max(x.top, y.top) > 1) out.push(nm(a) + ' over ' + nm(b)); } }
  return out; })()"""
# The toolbar: names shown ("names"), icons alone ("icons"), or what is wrong
BAR = """(() => { const bar = document.querySelector('.con-tools'), T = [...bar.querySelectorAll('.tool')].filter((e) => e.offsetWidth), B = bar.getBoundingClientRect();
  const seen = (l) => getComputedStyle(l).clipPath === 'none', n = T.filter((e) => seen(e.querySelector('.tool-l'))).length;
  if (n && n < T.length) return 'mixed';
  for (const e of T) { const r = e.getBoundingClientRect(), l = e.querySelector('.tool-l');
    if (r.right > B.right + 1) return 'out ' + e.id;
    if (!e.querySelector('svg').getBoundingClientRect().width) return 'no icon ' + e.id;
    if (n && l.scrollWidth > l.clientWidth + 1) return 'cut ' + e.id;
    if (!n && !e.title.toLowerCase().includes(l.textContent.toLowerCase())) return 'no name in the tooltip of ' + e.id;
    if (!n && e.hasAttribute('aria-label') && !e.getAttribute('aria-label').toLowerCase().includes(l.textContent.toLowerCase())) return 'no name for ' + e.id; }
  return n ? 'names' : 'icons'; })()"""
FRAMES = "await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))"
CUT = "[...document.querySelectorAll('.tool-l,#con-sub')].filter((e) => e.offsetWidth && e.scrollWidth > e.clientWidth + 1).map((e) => e.textContent)"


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
        self.assertEqual(self.b.js(kids % "'.con-head'"), "con-row con-tools")
        self.assertEqual(self.b.js(kids % "'.con-row'"), "logo con-id counters c-quota ph-only")
        self.mods("Mail")
        self.assertEqual(self.b.js(kids % "'.con-tools'"), "hist-btn jr-btn mem-btn tool-sep x0 dl-btn pi-btn grow c-upd x-end")
        self.assertEqual(self.text("#hist-btn"), "Historique")
        self.assertEqual(self.text("#x0"), "Mail")
        self.assertEqual(self.text("#x-end"), "End", "no short name: its label")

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
        self.set(0, None, None, None, .26, .28, False)  # nothing waits: the counters to click are away, as before
        self.assertEqual((self.text(".counters"), self.text("#con-sub"), b.js(led)), ("0 en cours", "à l’écoute · hôte · Opus 5.6", "led led-t"))
        self.set(0, 0, 0, 3, None, None, False, False)
        self.assertEqual((self.text("#con-sub"), b.js(led), self.text("#c-quota")), ("arrêté, voir sur l’hôte", "led led-r", "quota pas encore relevé"))
        self.assertEqual(self.text("#c-upd"), "Mise à jour 3")

    def test_quota_bars(self):
        bars = """[...document.querySelectorAll('#c-quota .qb')].map((e) => [e.innerText.replace(/\\s+/g, ' ').trim(), ...['.qb-u', '.qb-a', '.qb-m'].map((s) => e.querySelector(s).style.width),
          e.style.getPropertyValue('--c'), e.classList.contains('crit'), e.title.length > 20])"""
        self.set(1, 0, 0, None, .88, .61)  # 5 h: 78 % of the window gone, 10 points ahead; week: behind its pace
        self.assertEqual(self.b.js(bars), [["5 h 88 % +10", "78%", "88%", "88%", "var(--r)", False, True], ["sem. 61 %", "61%", "61%", "69%", "var(--v)", False, True]])
        self.set(1, 0, 0, None, .97, .2)
        self.assertEqual([r[4:6] for r in self.b.js(bars)], [["var(--r)", True], ["var(--v)", False]])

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
                            if fmt != "phone":
                                self.assertEqual(b.js(BAR), "names" if fmt == "wide" and what != "long" else "icons")
                            if fmt != "phone":  # the line and the toolbar, whatever the content
                                self.assertLessEqual(b.js("document.querySelector('.con-head').offsetHeight"), 110)
                        if dpr == 1:
                            self.shot(f"{fmt}-{what}-{theme}")

    def width(self, w):
        self.b.js(f"(async () => {{ document.getElementById('o-console').style.setProperty('width', '{w}px', 'important'); {FRAMES}; }})()")

    def test_names_or_icons(self):
        """The update shown, a module, a name, the size of the text: the room decides, and the names come back."""
        b = self.b
        self.flat()
        self.mods("Internal chat", "Customer tickets")
        calm, upd = (2, 1, 7, None, .26, .28), (2, 1, 7, 12, .26, .28)
        bar = lambda: b.js(f"(async () => {{ {FRAMES}; return {BAR}; }})()")  # noqa: E731
        self.set(*calm)
        self.assertEqual(bar(), "names")
        self.shot("names")
        # Just enough room without the update, no more with it
        need = b.js("(() => { const g = document.querySelector('.con-tools .grow'); return document.getElementById('o-console').offsetWidth - g.offsetWidth; })()")
        self.width(need + 20)
        self.assertEqual(bar(), "names")
        self.set(*upd)
        self.assertEqual(bar(), "icons")
        self.assertEqual(b.js("(() => { const n = document.querySelector('#c-upd .tool-n'); return [n.textContent, n.offsetWidth > 0]; })()"), ["12", True])
        self.shot("icons")
        b.js("document.getElementById('x-end').title = 'Muted'; document.getElementById('x-end').setAttribute('aria-label', 'Muted')")  # the module rewrites it
        self.assertEqual(bar(), "icons")
        self.assertEqual(b.js("document.getElementById('x-end').title"), "End · Muted")
        self.set(*calm)
        self.assertEqual(bar(), "names")
        # The module declares one more tool, then it is hidden
        b.js("modButton('t', { id: 'x-more', icon: 'hist', label: 'More', click() {} })")
        self.assertEqual(bar(), "icons")
        b.js("document.getElementById('x-more').hidden = true")
        self.assertEqual(bar(), "names")
        # Another language, another size of text
        b.js("document.querySelector('#x0 .tool-l').textContent = 'A much longer name'")
        self.assertEqual(bar(), "icons")
        b.js("document.querySelector('#x0 .tool-l').textContent = 'Chat'")
        self.assertEqual(bar(), "names")
        b.js("document.head.append(Object.assign(document.createElement('style'), { id: 'big', textContent: '.con-tools .tool{font-size:17px}' }))")
        self.assertEqual(bar(), "icons")
        b.js("document.getElementById('big').remove()")
        self.assertEqual(bar(), "names")
        self.assertEqual(b.js("__errs"), [])

    def test_one_limit_both_ways(self):
        """Pixel by pixel, narrower then wider: one change each way, at the same width, and nothing moves while the width stays."""
        b = self.b
        self.flat()
        self.mods("Internal chat", "Customer tickets")
        self.set(2, 1, 7, 12, .26, .28)
        for lo, hi in ((700, 1500), (None, None)):
            if lo is None:
                lo, hi = first - 12, first + 12
            step = 20 if hi - lo > 100 else 1
            seen = b.js(f"""(async () => {{ const o = document.getElementById('o-console'), out = [], W = [];
              for (let w = {hi}; w >= {lo}; w -= {step}) W.push(w);
              for (const w of [...W, ...[...W].reverse()]) {{ o.style.setProperty('width', w + 'px', 'important'); {FRAMES}; const s = {BAR};
                let n = 0; const m = new MutationObserver((l) => {{ n += l.length; }}); m.observe(document.querySelector('.con-tools'), {{ attributes: true }});
                {FRAMES}; m.disconnect(); out.push([w, s, n, {BAR}]); }}
              return out; }})()""")
            self.assertEqual([r for r in seen if r[1] not in ("names", "icons") or r[2] or r[3] != r[1]], [])
            half = len(seen) // 2
            down, up = seen[:half], seen[half:][::-1]
            self.assertEqual(down, up, "same width, same answer")
            modes = [r[1] for r in down]
            self.assertEqual((modes[0], modes[-1], sum(x != y for x, y in zip(modes, modes[1:]))), ("names", "icons", 1))
            first = next(r[0] for r in down if r[1] == "icons")
        self.assertEqual(b.js("__errs"), [])

    def test_phone_then_wide(self):
        """Toolbar not displayed on a phone, decided when the page is wide again."""
        b = self.b
        self.mods("Mail")
        b.screen(390, 844, True)
        b.wait("isPhone()")
        self.assertEqual(b.js("document.querySelector('.con-tools').offsetWidth"), 0)
        b.screen(1600, 1000, False)
        b.wait("!isPhone()")
        self.assertEqual(b.js(f"(async () => {{ {FRAMES}; return {BAR}; }})()"), "names")

    def test_price_of_an_aside(self):
        self.assertIn("165k", self.b.js("(() => { const s = D.session; D.session = {...s, context: 165000}; const t = asideFullCost(); D.session = s; return t; })()"))

    def test_button_of_the_menu_banner(self):
        self.assertEqual(self.b.js("""(() => { const d = document.createElement('div'); d.className = 'b-menu';
          d.innerHTML = '<button type="button" class="ctx-btn">x</button>'; document.body.append(d);
          const c = getComputedStyle(d.firstChild), r = [Math.round(parseFloat(c.height)), Math.round(parseFloat(c.borderTopWidth)), c.cursor].join(' '); d.remove(); return r; })()"""), "34 1 pointer")  # rounded: the page may be scaled


if __name__ == "__main__":
    unittest.main()
