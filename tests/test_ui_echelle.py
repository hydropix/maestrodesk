"""Common scale of the interface outside the map (--ui-k, uiScale of web/static/layout.js, zoom rule of app.css).
End to end in headless Chromium (CDP) on a test desk (Web of
test_reunions), same physical 1920x1080 screen at 100 %, 125 % and 150 % (Windows or browser zoom):
- task bubble of a PC card (#tip) of the same physical size, stuck to its anchor and inside the window;
- inventory: every element outside #world (children of #vp, of body, added in JS) is scaled, except .wave and
  the viewer (bar and arrows scaled);
- positions set in JS right under the zoom: copy bubble, "Pending" list, "Demander..." button;
- bubbles opened from a map object (#tip, "Pending", "Copied", "Demander...") at the size of that object when the
  map is reduced (anchorScale): report of 2026-12-08, task bubble 1.5 x bigger than the PC card.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_ui_echelle"""
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_reunions as tr  # noqa: E402

# Physical screen 1920 x 1080 (maximized window ~ 1920 x 955) at 100 / 125 / 150 %: CSS px = physical / dpr
SCALES = [(1920, 955, 1), (1536, 764, 1.25), (1280, 636, 1.5)]

# A running task on "labo" and a [data-run] anchor in the map (like the PC card button), bubble open
TIP = """(() => {
  layoutReady = false; // vue changée pour la mesure : rien n'est gardé sur le serveur de test (rendue ensuite, saveNow)
  const v0 = {...V}; if (window.Z1 !== false) { V.z = 1; applyView(); } // échelle commune : plan à 100 %
  D.tasks = D.tasks.filter((t) => t.id !== 'ui-1').concat([{id: 'ui-1', machine: 'labo', project: 'proj', state: 'running',
    title: 'Refonte de l’import des données', duration: 754}]);
  let a = document.getElementById('ui-anchor');
  if (!a) { a = Object.assign(document.createElement('button'), {id: 'ui-anchor', className: 'm-run', textContent: '1 tâche'});
    a.dataset.run = 'labo'; a.style.cssText = 'position:absolute;left:0;top:0;width:120px;height:26px'; world.append(a); }
  const z = V.z, ax = (vp.clientWidth * 0.3 - V.x) / z, ay = (vp.clientHeight * 0.25 - V.y) / z;
  a.style.left = ax + 'px'; a.style.top = ay + 'px';
  hideTip(); showTip('labo', true);
  const t = document.getElementById('tip').getBoundingClientRect(), r = a.getBoundingClientRect();
  const row = document.querySelector('#tip .tip-row').getBoundingClientRect();
  const font = parseFloat(getComputedStyle(document.querySelector('#tip .tip-top b')).fontSize) * document.getElementById('tip').currentCSSZoom;
  if (window.Z1 !== false) { Object.assign(V, v0); applyView(); saveNow(); }
  return {k: uiK(), w: t.width, h: t.height, rowH: row.height, left: t.left, top: t.top, right: t.right, bottom: t.bottom,
          aLeft: r.left, aBottom: r.bottom, W: innerWidth, H: innerHeight,
          font};
})()"""

# Everything outside the map, including on-demand elements (copy bubble, forms, list)
INVENTORY = """(() => {
  layoutReady = false; const v0 = {...V}; V.z = 1; applyView(); // vue de mesure, ni gardée ni envoyée (rendue à la fin)
  cpBubble(document.getElementById('send'), 'Copié'); toast('essai'); pendOpen();
  document.getElementById('cf-exp').hidden = false;
  const out = [], seen = new Set();
  const add = (el, why) => { if (!seen.has(el)) { seen.add(el); out.push({id: el.id || el.className || el.tagName, z: parseFloat(getComputedStyle(el).zoom), why}); } };
  for (const el of document.getElementById('vp').children) if (el.id !== 'world') add(el, 'vp');
  for (const el of document.body.children) if (el.id !== 'vp' && el.tagName !== 'SCRIPT') add(el, 'body');
  for (const s of ['.lb-bar', '.lb-nav', '.lb-img']) document.querySelectorAll(s).forEach((e) => add(e, s));
  document.getElementById('cf-exp').hidden = true;
  Object.assign(V, v0); applyView(); saveNow();
  return {k: uiK(), els: out};
})()"""

PLACES = """(() => {
  const k = uiK(), send = document.getElementById('send');
  cpBubble(send, 'Copié');
  const c = document.querySelector('.cp-tip').getBoundingClientRect(), s = send.getBoundingClientRect();
  pendOpen();
  const p = pendPop.getBoundingClientRect(), b = pendBtn.getBoundingClientRect();
  pendClose();
  toast('essai'); const ex = document.getElementById('cf-exp'), dp = document.getElementById('dict-pop'); ex.hidden = false; dp.hidden = false;
  const tr = document.getElementById('toast').getBoundingClientRect(), er = ex.getBoundingClientRect(), dr = dp.getBoundingClientRect();
  const dc = dp.firstElementChild.getBoundingClientRect();
  ex.hidden = true; dp.hidden = true;
  return {k, toastMid: tr.left + tr.width / 2, cfMid: er.left + er.width / 2, back: [dr.left, dr.top, dr.right, dr.bottom],
          dlgMid: [dc.left + dc.width / 2, dc.top + dc.height / 2], H: innerHeight, cpMid: c.left + c.width / 2, sendMid: s.left + s.width / 2, cpGap: s.top - c.bottom,
          popTop: p.top, btnBottom: b.bottom, popRight: p.right, btnRight: b.right, W: innerWidth};
})()"""


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestUiEchelle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = tr.Web()
        cls.prof = tempfile.TemporaryDirectory(prefix="ui-k-cdp-")
        cls.b = tl.Cdp(cls.prof.name)

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.prof.cleanup()
        cls.w.close()

    def load(self, w, h, dpr, mobile=False):
        self.b.page("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=dpr, mobile=mobile)
        self.b.goto(self.w.base + "/")
        self.b.wait("typeof MaestroLayout === 'object' && typeof D !== 'undefined' && D && document.getElementById('net-led').className.includes('led-t')", 20)
        time.sleep(0.3)

    def test_bulle_taches_meme_taille_physique(self):
        ref = None
        for w, h, dpr in SCALES:
            self.load(w, h, dpr)
            g = self.b.js(TIP)
            phys = {x: g[x] * dpr for x in ("w", "rowH", "font")}
            if ref is None:
                ref = phys
                self.assertEqual(g["k"], 1)
                self.assertAlmostEqual(g["w"], 440, delta=1)
            else:
                self.assertLess(g["k"], 1)
                for x in phys:  # same size on screen within 5 % (instead of 1.25 / 1.5 x bigger)
                    self.assertAlmostEqual(phys[x], ref[x], delta=ref[x] * 0.05, msg=(x, w, h, dpr, g))
            # stuck under its anchor, left-aligned, inside the window
            self.assertAlmostEqual(g["left"], g["aLeft"], delta=1, msg=g)
            self.assertAlmostEqual(g["top"], g["aBottom"] + 8, delta=1, msg=g)
            self.assertLessEqual(g["right"], g["W"] - 7, g)
            self.assertLessEqual(g["bottom"], g["H"] - 7, g)

    def test_inventaire_hors_du_plan(self):
        self.load(1280, 636, 1.5)
        g = self.b.js(INVENTORY)
        self.assertLess(g["k"], 1)
        ids = [e["id"] for e in g["els"]]
        for need in ("nav", "tip", "toast", "cf-exp", "z-badge", "dict-pop", "lb-bar", "cp-tip", "pend-pop", "aside-btn"):
            self.assertTrue(any(need in i for i in ids), (need, ids))
        for e in g["els"]:
            want = 1 if e["id"] in ("lb", "lb-img") else g["k"]  # visionneuse : l'image garde sa taille
            self.assertAlmostEqual(e["z"], want, delta=0.001, msg=e)

    def test_positions_posees_en_js(self):
        for w, h, dpr in SCALES[1:]:
            self.load(w, h, dpr)
            self.b.js("document.getElementById('c-pend').hidden = false")
            g = self.b.js(PLACES)
            self.assertAlmostEqual(g["cpMid"], g["sendMid"], delta=2, msg=g)
            self.assertAlmostEqual(g["cpGap"], 8, delta=1.5, msg=g)
            self.assertAlmostEqual(g["popTop"], g["btnBottom"] + 8, delta=1.5, msg=g)
            self.assertAlmostEqual(g["popRight"], g["btnRight"], delta=1.5, msg=g)
            # centered (left: 50 %) and full screen (inset: 0) always right under the zoom
            self.assertAlmostEqual(g["toastMid"], g["W"] / 2, delta=1.5, msg=g)
            self.assertAlmostEqual(g["cfMid"], g["W"] / 2, delta=1.5, msg=g)
            for got, want in zip(g["back"], [0, 0, g["W"], g["H"]]):
                self.assertAlmostEqual(got, want, delta=1, msg=g)
            self.assertAlmostEqual(g["dlgMid"][0], g["W"] / 2, delta=1.5, msg=g)
            self.assertAlmostEqual(g["dlgMid"][1], g["H"] / 2, delta=12, msg=g)  # entry animation (translation)

    def test_bulles_a_la_taille_du_plan(self):
        # 2560 x 1440 at 150 % (k ~ 0.95), reduced map: bubbles at the size of the object they come out of
        self.load(1706, 890, 1.5)
        # measurement view, neither kept nor sent (restored at the end)
        self.b.js("layoutReady = false; window.V0 = {...V}")
        for z, want in ((0.62, 0.62), (0.3, 0.6), (2, None)):
            self.b.js(f"V.z = {z}; applyView(); window.Z1 = false")
            g = self.b.js(TIP)
            k = g["k"]
            exp = k if want is None else want
            self.assertAlmostEqual(g["font"], 15 * exp, delta=0.05, msg=(z, g))
            self.assertAlmostEqual(g["left"], g["aLeft"], delta=1, msg=g)
            self.assertAlmostEqual(g["top"], g["aBottom"] + 8, delta=1, msg=g)
            o = self.b.js(f"""(() => {{ V.z = {z}; applyView(); document.getElementById('c-pend').hidden = false;
              const send = document.getElementById('send'); cpBubble(send, 'Copié'); pendOpen();
              const r = {{cp: document.querySelector('.cp-tip').currentCSSZoom, pend: pendPop.currentCSSZoom, k: uiK(),
                         toast: (toast('x'), document.getElementById('toast').currentCSSZoom)}};
              pendClose(); return r; }})()""")
            self.assertAlmostEqual(o["cp"], exp, delta=0.005, msg=(z, o))
            self.assertAlmostEqual(o["pend"], exp, delta=0.005, msg=(z, o))
            self.assertAlmostEqual(o["toast"], o["k"], delta=0.005, msg=(z, o))  # not opened from the map: --ui-k
        self.b.js("window.Z1 = true; Object.assign(V, V0); applyView(); saveNow()")
        # rule alone (also that of the "Demander..." button of a selection in the map)
        self.assertEqual(self.b.js("[0.62, 1, 0.3, 2].map((z) => MaestroLayout.anchorScale(z, 0.95, 1.5))"), [0.62, 0.95, 0.6, 0.95])
        self.assertEqual(self.b.js("[MaestroLayout.anchorScale(0.5, 1, 1), MaestroLayout.anchorScale(0.5, 0.7, 1)]"), [0.85, 0.7])

    def test_telephone_inchange(self):
        self.load(390, 844, 3, mobile=True)
        self.assertEqual(self.b.js("uiK()"), 1)
        self.assertEqual(self.b.js("document.getElementById('tip').currentCSSZoom"), 1)


if __name__ == "__main__":
    unittest.main()
