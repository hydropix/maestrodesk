"""Desk with many windows (docs/desk-scale.md), real desk in headless Chromium driven by CDP:
- a window out of the view, or folded, is no longer reread by its timer, and is reread as soon as it comes back;
- frame level (zoom < 0.33): content not painted, face with the title, a reread suspended; back at 1: content,
  scroll position kept, reread resumed; hysteresis (0.35 stays at frame level), tile level (< 0.19);
  a focused window stays full;
- mini-map: at most ~10 drawings per second while the view moves, the last one always drawn; sizes kept by the
  ResizeObserver.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_bureau_charge"""
import json
import sys
import tempfile
import time
import unittest
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_reunions as tr  # noqa: E402

# Counter of the rereadings of the desk (fetch wrapped after the start): [ms, url]
SPY = """(() => { window.__f = []; const of = window.fetch;
  window.fetch = function (u) { __f.push([performance.now(), String(u)]); return of.apply(this, arguments); }; })()"""
# View centred on object id at scale z, without animation
LOOK = """((id, z) => { stopAnim(); const r = rectOf(id); V.z = z;
  V.x = vp.clientWidth / 2 - (r.x + r.w / 2) * z; V.y = vp.clientHeight / 2 - (r.y + r.h / 2) * z; applyView(); })"""


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestBureauCharge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = tr.Web()
        (cls.w.home / "uploads").mkdir(mode=0o700, exist_ok=True)  # created by the installer: absent from the fake home (503)

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def setUp(self):
        self.prof = tempfile.TemporaryDirectory(prefix="charge-cdp-")
        self.b = b = tl.Cdp(self.prof.name)
        b.screen(1600, 1000)
        b.page("Emulation.setFocusEmulationEnabled", enabled=True)
        b.goto(self.w.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''", 20)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)));"
             "for (const id of Object.keys(wins)) closeWin(id);")
        b.js(SPY)

    def tearDown(self):
        self.assertEqual(self.b.js("window.__errs"), [])
        self.b.close()
        self.prof.cleanup()

    # ---------- tools ----------
    def look(self, oid, z):
        self.b.js(f"{LOOK}({json.dumps(oid)}, {z})")
        time.sleep(0.3)  # IntersectionObserver: reported at the next frames

    def reads(self, part):
        return self.b.js(f"__f.filter((x) => x[1].includes({json.dumps(part)})).length")

    def task_win(self, tid):
        """Task window of an unknown task: the desk rereads it every 4 s (no data yet), in sight."""
        self.b.js(f"openTaskWin({json.dumps(tid)}); stopAnim()")
        self.look("t:" + tid, 1)
        self.b.wait(f"__f.some((x) => x[1].includes('/api/task/{tid}'))", 10)

    def quiet(self, part, secs=9):
        n = self.reads(part)
        time.sleep(secs)
        self.assertEqual(self.reads(part), n, f"relu hors de vue : {part}")

    def upload(self, name, data):
        req = urllib.request.Request(self.w.base + "/api/upload", data=data, method="POST",
                                     headers={"X-Filename": urllib.parse.quote(name), "X-Maestro": "1",
                                              "Content-Type": "application/octet-stream"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    # ---------- out of the view, folded ----------
    def test_hors_vue_pas_relue_puis_relue_au_retour(self):
        b = self.b
        self.task_win("t-loin")
        b.js("stopAnim(); V.x = -200000; V.y = -200000; applyView()")
        b.wait("!onView.has('t:t-loin')", 5)
        self.quiet("/api/task/t-loin")
        self.assertTrue(b.js("stale.has('t:t-loin')"))
        n = self.reads("/api/task/t-loin")
        self.look("t:t-loin", 1)
        b.wait(f"__f.filter((x) => x[1].includes('/api/task/t-loin')).length > {n}", 3)
        self.assertFalse(b.js("stale.has('t:t-loin')"))

    def test_repliee_pas_relue_puis_relue_depliee(self):
        b = self.b
        self.task_win("t-pli")
        b.js("winMin('t:t-pli', true)")
        self.quiet("/api/task/t-pli")
        n = self.reads("/api/task/t-pli")
        b.js("winMin('t:t-pli', false)")
        b.wait(f"__f.filter((x) => x[1].includes('/api/task/t-pli')).length > {n}", 3)

    # ---------- level of detail ----------
    def test_niveaux_de_detail(self):
        b = self.b
        up = self.upload("long.md", ("# Long document\n\n" + "\n\n".join(f"Paragraph {i} of the long document." for i in range(300))).encode())
        f = {k: up.get(k) for k in ("name", "ext", "kind", "rel", "path", "inline")}
        b.js(f"openWin({json.dumps(f)}); stopAnim()")
        oid = b.js(f"winId({json.dumps(f)})")
        b.wait(f"!!objs.get({json.dumps(oid)})?.querySelector('.win-md')", 10)
        self.look(oid, 1)
        sel = f"objs.get({json.dumps(oid)})"
        b.js(f"{sel}.querySelector('.win-body').scrollTop = 400")
        vis = f"getComputedStyle({sel}.querySelector('.win-bar')).visibility"
        face = f"(() => {{ const f = {sel}.querySelector(':scope > .lod-face'); return f ? [getComputedStyle(f).display, f.firstChild.textContent, getComputedStyle(f.firstChild).display] : null; }})()"
        lv = "[world.classList.contains('lod-1'), world.classList.contains('lod-2')]"
        self.assertEqual(b.js(lv), [False, False])
        self.look(oid, 0.3)
        self.assertEqual(b.js(lv), [True, False])
        self.assertEqual(b.js(vis), "hidden")
        # The title's computed `display` is not stable across Chromium versions (-webkit-box or flow-root):
        # check the effect instead, a very long name stays within 4 lines (52px / 1.12) and is clipped.
        got = b.js(face)
        self.assertEqual(got[:2], ["flex", "long.md"])
        self.assertIn(got[2], ("-webkit-box", "flow-root", "block"))
        clamp = b.js(f"""(() => {{ const t = {sel}.querySelector(':scope > .lod-face').firstChild, old = t.textContent;
            const cs = getComputedStyle(t);
            t.textContent = 'verylongname '.repeat(200) + '.md';
            const r = [cs.webkitLineClamp, cs.overflow, t.getBoundingClientRect().height, parseFloat(cs.lineHeight), t.scrollHeight > t.clientHeight];
            t.textContent = old; return r; }})()""")
        self.assertEqual(clamp[0], "4")
        self.assertEqual(clamp[1], "hidden")
        self.assertLessEqual(clamp[2], 4 * clamp[3] + 2)
        self.assertTrue(clamp[4])  # the text is really clipped
        self.look(oid, 0.35)  # between the two bounds: stays at frame level
        self.assertEqual(b.js(lv), [True, False])
        self.look(oid, 0.15)
        self.assertEqual(b.js(lv), [False, True])
        self.assertEqual(b.js(face)[2], "none")  # tile: no text
        floor = "getComputedStyle(document.querySelector('#world > .floor')).visibility"
        b.wait(f"{floor} === 'hidden'", 3)  # tile level: no floor dots (under the pixel, they shimmer while panning)
        self.look(oid, 1)
        self.assertEqual(b.js(lv), [False, False])
        self.assertEqual(b.js(vis), "visible")
        self.assertEqual(b.js(face)[0], "none")
        self.assertEqual(b.js(floor), "visible")
        self.assertEqual(b.js(f"{sel}.querySelector('.win-body').scrollTop"), 400)
        # Focused window: stays full at frame level
        b.js(f"{sel}.querySelector('.win-open').focus()")
        self.look(oid, 0.3)
        self.assertEqual(b.js(vis), "visible")
        self.assertEqual(b.js(face)[0], "none")

    def test_niveau_cadre_suspend_la_relecture(self):
        b = self.b
        self.task_win("t-cadre")
        self.look("t:t-cadre", 0.3)
        self.quiet("/api/task/t-cadre")
        n = self.reads("/api/task/t-cadre")
        self.look("t:t-cadre", 1)
        b.wait(f"__f.filter((x) => x[1].includes('/api/task/t-cadre')).length > {n}", 3)

    def test_deplacement_sans_bascule(self):
        """Flicker probe (zoomed out, then panning): at a fixed zoom, panning over two readings of /api/state
        changes no level of detail, removes no window face and rewrites no window (only its content may change)."""
        b = self.b
        up = self.upload("pan.md", ("# Pan\n\n" + "\n\n".join(f"Paragraph {i}." for i in range(80))).encode())
        f = {k: up.get(k) for k in ("name", "ext", "kind", "rel", "path", "inline")}
        b.js(f"openWin({json.dumps(f)}); stopAnim()")
        oid = b.js(f"winId({json.dumps(f)})")
        b.wait(f"!!objs.get({json.dumps(oid)})?.querySelector('.win-md')", 10)
        self.task_win("t-pan")
        for z in (0.25, 0.3, 0.5):
            with self.subTest(zoom=z):
                self.look(oid, z)
                time.sleep(0.5)
                b.js("""window.__mut = { lod: 0, faces: 0, wins: 0 };
window.__mo?.disconnect(); window.__mo = new MutationObserver((ms) => { for (const m of ms) {
  if (m.type === 'attributes' && m.target === world) __mut.lod++;
  if (m.type !== 'childList') continue;
  if ([...m.removedNodes].some((n) => n.classList?.contains('lod-face'))) __mut.faces++;
  if (m.target.classList?.contains('win') && [...m.removedNodes].some((n) => !n.classList?.contains('lod-face'))) __mut.wins++;
} }); __mo.observe(world, { subtree: true, childList: true, attributes: true, attributeFilter: ['class'] });
window.__panDone = (async () => { const t0 = performance.now(); stopAnim();
  while (performance.now() - t0 < 5000) { await new Promise((r) => requestAnimationFrame(r)); panBy(Math.sin((performance.now() - t0) / 400) * 6, 2 * Math.cos((performance.now() - t0) / 700)); applyView(); } })()""")
                b.js("__panDone")
                got = b.js("__mo.disconnect(), __mut")
                self.assertEqual(got, {"lod": 0, "faces": 0, "wins": 0})

    # ---------- mini-map ----------
    def test_minicarte_limitee(self):
        b = self.b
        b.js("navOpen(true)")
        b.wait("sizeOf.has('console')", 5)
        self.assertEqual(b.js("JSON.stringify(sizeOf.get('console')) === JSON.stringify([objs.get('console').offsetWidth, objs.get('console').offsetHeight])"), True)
        b.js("""window.__mm = 0; const o = drawMini; drawMini = function () { __mm++; return o(); };
window.__panDone = (async () => { const t0 = performance.now(); stopAnim();
  while (performance.now() - t0 < 1000) { await new Promise((r) => requestAnimationFrame(r)); V.x -= 3; applyView(); } })()""")
        b.js("__panDone")
        n = b.js("__mm")
        self.assertLessEqual(n, 13, f"mini-carte redessinée {n} fois en 1 s")
        self.assertGreaterEqual(n, 5)
        time.sleep(0.3)  # the last drawing, after the gesture
        got = b.js("""(() => { const r = document.querySelector('#mini .mm-view'); const m = miniMap;
  return [parseFloat(r.style.left), +((-V.x / V.z) * m.k + m.ox).toFixed(1)]; })()""")
        self.assertAlmostEqual(got[0], got[1], delta=0.2)


if __name__ == "__main__":
    unittest.main()
