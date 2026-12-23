"""Full screen of a window inside the app (docs/desk-fullscreen.md): the window covers the page, then comes back to its
size and place; same frame, same player, scroll and typed text kept; Esc after the viewer; view frozen; a window that
arrives by itself is announced and never takes the screen.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_fullscreen"""
import io
import sys
import tempfile
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_boites as tb  # noqa: E402
import test_layout as tl  # noqa: E402

GEO = "JSON.stringify([%s.getBoundingClientRect(), V, pos, Object.fromEntries(Object.entries(wins).map(([k, w]) => [k, [w.w, w.h]]))])"


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Fullscreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.prof = tempfile.TemporaryDirectory(prefix="full-cdp-")
        cls.b = tl.Cdp(cls.prof.name, ("--autoplay-policy=no-user-gesture-required",))

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.prof.cleanup()

    def setUp(self):
        self.f = tb.Fixture()
        self.addCleanup(self.f.s.close)
        out, b = self.f.out, self.b
        (out / "long.md").write_text("# Long\n\n" + "\n\n".join(f"Paragraph {i}. " + "Some words to fill the line. " * 12 for i in range(120)), encoding="utf-8")
        (out / "page.html").write_text("<!doctype html><title>x</title><h1>Page</h1><a href='https://example.com' target=_blank>out</a>", encoding="utf-8")
        snd = io.BytesIO()
        with wave.open(snd, "wb") as w:
            w.setnchannels(1), w.setsampwidth(1), w.setframerate(8000), w.writeframes(b"\x80" * 8000 * 20)
        (out / "sound.wav").write_bytes(snd.getvalue())
        (out / "broken.png").write_bytes(b"not an image")
        names = ["long.md", "page.html", "sound.wav", "carte.png", "broken.png"]
        self.tid = self.f.task("Files", "Done.\n\n" + "\n".join(f"FICHIER: {out / n}" for n in names))
        self.n = {n: i for i, n in enumerate(names)}
        self.f.s.start()
        b.screen(1500, 950)
        b.goto(self.f.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!D && window.Maestro?.modules?.ready", 30)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message))); window.open = () => { window.__errs.push('window.open'); return null; }; 1")

    def win(self, name, ready, kind="other"):
        """Opens a file window at zoom 0.7; returns the JS expression of its element."""
        i, ext = self.n[name], name.rsplit(".", 1)[1]
        inline = "false" if ext in ("md", "html") else "true"
        self.b.js(f"openWin({{task: '{self.tid}', n: {i}, name: '{name}', ext: '{ext}', kind: '{kind}', inline: {inline}, machine: 'labo'}})")
        self.id = f"f:{self.tid}:{i}"
        el = f"objs.get('{self.id}')"
        self.b.wait(f"!!{el} && !!{el}.querySelector('{ready}')", 20)
        self.b.js(f"stopAnim(); V.z = 0.7; V.x = 300 - pos['{self.id}'][0] * 0.7; V.y = 60 - pos['{self.id}'][1] * 0.7; applyView(); 1")
        self.b.settle()
        return el

    def click(self, sel):
        x, y = self.b.js(f"(() => {{ const r = {sel}.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
        for ty, n in (("mouseMoved", 0), ("mousePressed", 1), ("mouseReleased", 0)):
            self.b.page("Input.dispatchMouseEvent", type=ty, x=x, y=y, button="left" if n or ty == "mouseReleased" else "none", clickCount=1, buttons=n)

    def esc(self):
        for ty in ("keyDown", "keyUp"):
            self.b.page("Input.dispatchKeyEvent", type=ty, key="Escape", code="Escape", windowsVirtualKeyCode=27)

    def full(self, el):
        return self.b.js(f"(() => {{ const r = {el}.getBoundingClientRect(); return [r.x, r.y, r.width === innerWidth, r.height === innerHeight, document.elementFromPoint(3, 3)?.closest('[data-obj]') === {el}, document.elementFromPoint(innerWidth - 3, innerHeight - 3)?.closest('[data-obj]') === {el}]; }})()")

    FULL = [0, 0, True, True, True, True]

    def test_document(self):
        b = self.b
        el = self.win("long.md", ".win-md")
        body = f"{el}.querySelector('.win-body')"
        b.js(f"{body}.scrollTop = 4000; 1")
        first = f"[...{body}.querySelectorAll('p')].findIndex((p) => p.getBoundingClientRect().bottom > {body}.getBoundingClientRect().top + 1)"
        before, p0, top = b.js(GEO % el), b.js(first), b.js(f"{body}.scrollTop")
        self.click(f"{el}.querySelector('.win-full')")
        self.assertEqual(self.full(el), self.FULL)
        self.assertEqual(b.js(f"[{el}.querySelector('.win-full').textContent === i18n.t('ui.ecran_plein_quitter'), {el}.querySelector('.win-full').getAttribute('aria-pressed')]"), [True, "true"])
        self.assertAlmostEqual(b.js(first), p0, delta=1, msg="same paragraph at the top")
        # wheel, drag of the bar, double click, zoom keys: the desk behind does not move
        b.page("Input.dispatchMouseEvent", type="mouseWheel", x=700, y=20, deltaX=0, deltaY=300)
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=400, y=22, button="left", clickCount=1, buttons=1)
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=600, y=300, button="left", buttons=1)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=600, y=300, button="left", clickCount=1)
        b.js(f"{el}.querySelector('.win-bar').dispatchEvent(new MouseEvent('dblclick', {{bubbles: true, clientX: 5, clientY: 5}})); for (const key of ['+', '0', 'f']) document.dispatchEvent(new KeyboardEvent('keydown', {{key, code: key === 'f' ? 'KeyF' : '', ctrlKey: key !== 'f', bubbles: true}})); 1")
        self.assertEqual(self.full(el), self.FULL)
        self.assertEqual(b.js("laySafe()"), False, "no page reload meanwhile")
        self.click(f"{el}.querySelector('.win-full')")  # same button: back
        b.settle()
        self.assertEqual(b.js(GEO % el), before)
        self.assertAlmostEqual(b.js(f"{body}.scrollTop"), top, delta=2)
        # Esc, and the scroll done in full screen is followed
        self.click(f"{el}.querySelector('.win-full')")
        b.js(f"{body}.scrollTop += 2500; 1")
        p1 = b.js(first)
        self.esc()
        b.settle()
        self.assertEqual(b.js(GEO % el), before)
        self.assertGreater(p1, p0)
        self.assertAlmostEqual(b.js(first), p1, delta=1)
        self.assertEqual(b.js("window.__errs"), [])

    def test_same_frame_and_player(self):
        b = self.b
        el = self.win("page.html", "iframe.win-frame")
        fr = f"{el}.querySelector('iframe')"
        self.assertEqual(b.js(f"[{fr}.getAttribute('sandbox'), {fr}.getAttribute('src').endsWith('&view=1')]"), ["", True])
        b.js(f"window.__fr = {fr}; window.__loads = 0; __fr.addEventListener('load', () => window.__loads++); 1")
        b.wait("document.readyState === 'complete'", 5)
        b.js("new Promise((r) => setTimeout(() => { window.__loads = 0; r(); }, 1000))")
        self.click(f"{el}.querySelector('.win-full')")
        self.assertEqual(self.full(el), self.FULL)
        b.js("winFull(null)")
        self.assertEqual(b.js(f"new Promise((r) => setTimeout(() => r([window.__loads, {fr} === window.__fr]), 1000))"), [0, True])
        el = self.win("sound.wav", "audio")
        b.js(f"window.__a = {el}.querySelector('audio'); window.__stops = 0; __a.addEventListener('pause', () => window.__stops++); __a.play()")
        b.wait("__a.currentTime > 0.3", 10)
        self.click(f"{el}.querySelector('.win-full')")
        t = b.js("__a.currentTime")
        b.wait(f"__a.currentTime > {t} + 0.3", 10)
        self.esc()
        self.assertEqual(b.js(f"[fullId, __a.paused, window.__stops, {el}.querySelector('audio') === __a]"), [None, False, 0, True])

    def test_report_typing_and_viewer(self):
        """Text being typed and its cursor; Esc closes the viewer first, then full screen."""
        b = self.b
        b.js(f"openReportWin('{self.tid}')")
        el = f"objs.get('r:{self.tid}')"
        b.wait(f"!!{el}?.querySelector('.rwin-md')", 15)
        b.settle()
        b.js(f"window.__t = document.createElement('textarea'); {el}.querySelector('.rwin-foot').prepend(__t); __t.value = 'half a sentence'; __t.focus(); __t.setSelectionRange(4, 6); 1")
        self.click(f"{el}.querySelector('.win-full')")
        self.assertEqual(self.full(el), self.FULL)
        self.assertEqual(b.js("[__t.value, document.activeElement === __t, __t.selectionStart, __t.selectionEnd]"), ["half a sentence", True, 4, 6])
        b.js(f"{el}.querySelector('[data-att-kind=\"image\"]').click()")
        self.assertEqual(b.js("[lb.el.hidden, !!document.elementFromPoint(20, 400).closest('#lb')]"), [False, True], "viewer above")
        self.esc()
        self.assertEqual(b.js("[lb.el.hidden, fullId]"), [True, f"r:{self.tid}"])
        self.esc()
        self.assertEqual(b.js("[fullId, __t.value]"), [None, "half a sentence"])
        # a window opened by the user from full screen is shown on the desk
        b.js("winFull('r:%s')" % self.tid)
        self.click(f"{el}.querySelector('.rwin-foot [data-open-task]')")
        b.settle()
        self.assertEqual(b.js(f"[fullId, order.at(-1), document.documentElement.classList.contains('winfull')]"), [None, f"t:{self.tid}", False])

    def test_arrival_behind(self):
        b = self.b
        el = self.win("long.md", ".win-md")
        self.click(f"{el}.querySelector('.win-full')")
        a, c = self.f.ids[0], self.f.ids[1]
        b.js(f"openReportWin('{a}', false, true); openReportWin('{c}', false, true); 1")
        self.assertEqual(self.full(el), self.FULL, "never takes the screen")
        new = f"{el}.querySelector('.win-new')"
        self.assertEqual(b.js(f"[{new}.textContent === i18n.t('ui.fenetres_arrivees', 2), {new}.getClientRects().length]"), [True, 1])
        b.js(f"closeWin('r:{c}')")
        self.assertEqual(b.js(f"{new}.textContent === i18n.t('ui.fenetre_arrivee', 1)"), True)
        self.click(new)
        b.settle()
        self.assertEqual(b.js(f"[fullId, order.at(-1), isVisible('r:{a}'), document.querySelectorAll('.win-new, .win.full').length]"), [None, f"r:{a}", True, 0])
        # closed in full screen: the desk is back; never kept by the layout
        self.click(f"objs.get('r:{a}').querySelector('.win-full')")
        self.assertNotIn("full", b.js("snapshot()"))
        b.js(f"closeWin('r:{a}')")
        self.assertEqual(b.js("[fullId, document.documentElement.classList.contains('winfull')]"), [None, False])

    def test_no_tab(self):
        """No link of a file leaves the app, whatever the button or the key; unreadable image: download."""
        b = self.b
        el = self.win("carte.png", "img.win-img", "image")
        self.assertEqual(b.js(f"[{el}.querySelectorAll('a').length, document.querySelectorAll('#lb a').length]"), [0, 0])
        # double click on the button: full screen, the second click does not reach the image now under the pointer
        x, y = b.js(f"(() => {{ const r = {el}.querySelector('.win-full').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
        for n in (1, 2):
            for ty in ("mousePressed", "mouseReleased"):
                b.page("Input.dispatchMouseEvent", type=ty, x=x, y=y, button="left", clickCount=n)
        self.assertEqual(b.js("[fullId, lb.el.hidden]"), [self.id, True])
        self.esc()
        b.js(f"window.__a = Object.assign(document.createElement('a'), {{href: '/api/file?task={self.tid}&n={self.n['page.html']}', title: 'page.html', textContent: 'page'}}); document.querySelector('#chat').append(__a); 1")
        for ev in ("new MouseEvent('click', {bubbles: true, cancelable: true, ctrlKey: true})", "new MouseEvent('auxclick', {bubbles: true, cancelable: true, button: 1})"):
            self.assertEqual(b.js(f"[__a.dispatchEvent({ev}), lb.el.hidden, lb.el.classList.contains('lb-file')]"), [False, False, True])
            b.js("lbClose()")
        el = self.win("broken.png", "a.win-dl", "image")
        self.assertEqual(b.js(f"{el}.querySelector('a.win-dl').download"), "broken.png")
        self.assertEqual(b.js("window.__errs"), [])

    def test_phone(self):
        b = self.b
        self.addCleanup(b.screen, 1500, 950)
        b.screen(390, 844, True)
        b.goto(self.f.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!D && isPhone()", 30)
        b.js(f"openReportWin('{self.tid}')")
        b.wait("!!document.querySelector('.ph-body .rwin-md')", 15)
        b.js(f"winFull('r:{self.tid}')")
        self.assertEqual(b.js("[fullId, document.querySelector('.ph-body .win-full').getClientRects().length]"), [None, 0], "the panel already fills the screen")


if __name__ == "__main__":
    unittest.main()
