"""Layout shared between PCs: a tab left open on the other PC no longer
rewrites an outdated layout (409), it takes it back (reload, draft kept) when the Director is not there
or on returning to it; the Director who uses a tab keeps control (forced send); read tasks and unfolded
sections of the PC cards shared. Two headless Chromium on a test app.py.
Run: python3 -m unittest tests.test_dispo_synchro"""
import json
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_boites as tb  # noqa: E402

LOADED = "typeof layCheck === 'function' && document.getElementById('net-led').className.includes('led-t')"


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestDispoSynchro(unittest.TestCase):
    def setUp(self):
        self.f = tb.Fixture()
        self.f.s.start()
        self.base = self.f.s.base
        self.profs, self.brs = [], []

    def tearDown(self):
        for b in self.brs:
            b.close()
        for p in self.profs:
            p.cleanup()
        self.f.s.close()

    def browser(self):
        p = tempfile.TemporaryDirectory(prefix="dispo-cdp-")
        b = tl.Cdp(p.name)
        self.profs.append(p); self.brs.append(b)
        b.page("Page.enable")
        b.page("Page.addScriptToEvaluateOnNewDocument", source="window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")
        b.screen(1600, 1000)
        b.goto(self.base + "/")
        b.wait(LOADED, 20)
        b.wait("MaestroLayout.sync && layoutReady", 10)
        return b

    def srv(self):
        with urllib.request.urlopen(f"{self.base}/api/layout?c=desktop", timeout=5) as r:
            return json.loads(r.read())

    def write(self, b, js):
        """Change made in b, sent right away; waits for it to be kept on the host."""
        at = self.srv()["at"]
        b.js(f"lastUse = Date.now(); laySeen = Date.now(); {js}; saveNow(); MaestroLayout.sync.flush()")
        end = time.time() + 5
        while time.time() < end and self.srv()["at"] == at:
            time.sleep(0.1)
        self.assertNotEqual(self.srv()["at"], at)

    def mark(self, b, idle=60, seen=None):
        """Marker (lost on reload), frequency safeguard reset, simulated inactivity."""
        seen = idle if seen is None else seen
        b.js(f"window.__mark = 1; sessionStorage.clear(); lastUse = Date.now() - {idle * 1000}; laySeen = Date.now() - {seen * 1000}")

    def reloaded(self, b, timeout=10):
        b.wait("window.__mark === undefined && " + LOADED, timeout)
        b.wait("layoutReady", 10)

    def still(self, b, secs):
        time.sleep(secs)
        self.assertEqual(b.js("window.__mark"), 1, "rechargé alors qu'il ne devait pas")

    def test_reprise_entre_deux_pc(self):
        r0, r1, r2, r3 = (f"r:{t}" for t in [*self.f.ids, self.f.files])
        t0, t1, t2, t3 = self.f.ids + [self.f.files]
        a, b = self.browser(), self.browser()

        # 1. Neglected tab (the Director is on the other PC): does not reload by itself (two PCs turned on would
        #    reload each other); when the pointer returns (after 10 s of nothing) -> resume, draft kept
        self.mark(b)
        b.js("msgEl.value = 'brouillon du Director'")
        self.write(a, f"openReportWin('{t0}')")
        self.still(b, 4)
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=400, y=400)
        self.reloaded(b)
        self.assertTrue(b.js(f"!!wins['{r0}'] && objs.has('{r0}')"))
        self.assertEqual(b.js("msgEl.value"), "brouillon du Director")
        self.assertIn("Bureau mis à jour", b.js("document.getElementById('toast').textContent"))
        self.assertEqual(b.js("MaestroLayout.sync.base"), self.srv()["at"])

        # 1 bis. A reading of the state made before this tab's own send is not another PC: no reload
        old = self.srv()["at"]
        self.mark(b, idle=0, seen=0)
        self.write(b, "pos.console = [900, 300]; placeObj('console')")
        b.js(f"D.layout_at = {{ ...D.layout_at, [BOOT.cls]: '{old}' }}; layCheck()")
        self.still(b, 3)

        # 2. Return through the tab becoming visible again (hidden tab: reading every 15 s only)
        self.mark(b)
        self.write(a, "pos.console = [1000, 300]; placeObj('console')")
        self.still(b, 2)
        b.js("document.dispatchEvent(new Event('visibilitychange'))")
        self.reloaded(b)
        self.assertEqual(b.js("pos.console"), [1000, 300])

        # 3. Automatic change from a late tab (Director absent from that tab): refused and kept here,
        #    nothing overwritten; resume on return
        self.mark(b, idle=20, seen=0)
        self.write(a, f"openReportWin('{t1}')")
        b.js(f"openReportWin('{t2}', false, true); saveNow(); MaestroLayout.sync.flush()")
        b.wait("MaestroLayout.sync.stale", 5)
        self.still(b, 3)
        lay = self.srv()["layout"]
        self.assertIn(r1, lay["wins"])
        self.assertNotIn(r2, lay["wins"])
        b.js("laySeen = Date.now() - 15000")
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=420, y=400)
        self.reloaded(b)
        self.assertTrue(b.js(f"!!wins['{r1}'] && !wins['{r2}']"))

        # 4. The Director uses this tab: never reloaded under his fingers, his change goes out (forced)
        self.mark(b, idle=0, seen=0)
        self.write(a, "pos.console = [1200, 300]; placeObj('console')")
        b.js(f"lastUse = Date.now(); openReportWin('{t3}'); saveNow(); MaestroLayout.sync.flush()")
        end = time.time() + 6
        while time.time() < end and r3 not in self.srv()["layout"]["wins"]:
            time.sleep(0.2)
        self.assertIn(r3, self.srv()["layout"]["wins"])
        self.still(b, 1)
        self.assertEqual(b.js("MaestroLayout.sync.base"), self.srv()["at"])

        # 5. Nothing during an open aside (disposable); resume at the next return once closed
        self.mark(b)
        b.js("asides.set('a:test', {})")
        self.write(a, "pos.console = [1400, 300]; placeObj('console')")
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=440, y=400)
        self.still(b, 3)
        b.js("asides.delete('a:test'); laySeen = Date.now() - 15000")
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=460, y=400)
        self.reloaded(b)
        self.assertEqual(b.js("pos.console"), [1400, 300])

        # 6. Read tasks and unfolded sections of the PC cards: shared (union for the read tasks)
        self.mark(b, idle=0, seen=0)
        self.write(a, f"markRead('{t0}', true); mhOpen.add('labo'); meetOldOpen.add('arch:labo')")
        self.assertEqual(self.srv()["layout"]["open"], {"mh": ["labo"], "mo": ["arch:labo"]})
        c = self.browser()
        self.assertTrue(c.js(f"tasksRead.has('{t0}') && mhOpen.has('labo') && meetOldOpen.has('arch:labo')"))
        self.write(b, f"markRead('{t1}', true)")  # B late but in service: forced, without losing t0 (union)
        self.assertTrue({t0, t1} <= set(self.srv()["layout"]["read"]))
        self.assertEqual(a.js("window.__errs") + b.js("window.__errs") + c.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
