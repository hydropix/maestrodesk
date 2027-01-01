"""Phone: the "✕ Close" button at the top of the menu sheet (sticky header, 44 px), next to the other ways to close it
(touching the veil, Escape); absent on the desktop layout. Headless Chromium through CDP, real clicks.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_menu_telephone  (MAESTRO_SHOTS=<folder> for screenshots)"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dictee_trace as dt  # noqa: E402
import test_layout as tl  # noqa: E402
from test_saisie_audio import Base  # noqa: E402


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium or the dispatch venv is missing")
class MenuTelephone(Base):
    def setUp(self):
        self.w = dt.Web()
        self.prof = tempfile.TemporaryDirectory(prefix="menu-tel-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def open_menu(self):
        self.click("#ph-menu-btn")
        self.b.wait("!document.getElementById('ph-menu').hidden")

    def test_fermer(self):
        b = self.b
        self.open(self.w.base, 390, 844, True)
        b.wait("document.documentElement.classList.contains('phone')")
        self.open_menu()
        self.assertTrue(self.shown(".ph-mclose"))
        r = b.js("(() => { const r = document.querySelector('.ph-mclose').getBoundingClientRect(); return [r.height, r.top, innerHeight]; })()")
        self.assertGreaterEqual(r[0], 44)
        self.assertTrue(b.js("document.querySelector('.ph-mclose').getAttribute('aria-label')"))
        self.shot("menu-telephone-ouvert.png")
        self.click(".ph-mclose")
        b.wait("document.getElementById('ph-menu').hidden")
        self.assertEqual(b.js("document.getElementById('ph-menu-btn').getAttribute('aria-expanded')"), "false")
        self.shot("menu-telephone-ferme.png")
        # still there: touching the veil, and Escape
        self.open_menu()
        for ty, bt in (("mousePressed", 1), ("mouseReleased", 0)):
            b.page("Input.dispatchMouseEvent", type=ty, x=195, y=10, button="left", clickCount=1, buttons=bt)
        b.wait("document.getElementById('ph-menu').hidden")
        self.open_menu()
        b.page("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)
        b.page("Input.dispatchKeyEvent", type="keyUp", key="Escape", code="Escape", windowsVirtualKeyCode=27)
        b.wait("document.getElementById('ph-menu').hidden")

    def test_producer_arrete(self):
        """The phone says what the PC says of a stopped Producer, and it fits in the header."""
        b = self.b
        self.open(self.w.base, 390, 844, True)
        b.wait("document.documentElement.classList.contains('phone') && !!D")
        got = b.js("(() => { D = { ...D, online: false, tasks: [] }; phRender(); renderHead(); const s = document.querySelector('#ph-status>span:last-child');"
                   " return [s.textContent, i18n.t('ui.producer_arrete'), s.scrollWidth <= s.clientWidth, document.documentElement.scrollWidth <= innerWidth]; })()")
        self.assertEqual(got[0], got[1])
        self.assertEqual(got[2:], [True, True], "cut or wider than the screen at 390 px")
        self.shot("telephone-producer-arrete.png")

    def test_producer_arrete_a_decider(self):
        """Stopped, with tasks running and "n to decide": shorter, nothing cut, in both languages."""
        b = self.b
        for lang, short, full in (("fr", "arrêté · 3 en cours", "arrêté, voir sur l’hôte · 3 en cours"),
                                  ("en", "stopped · 3 running", "stopped, see on the host · 3 running")):
            with mock.patch.dict(os.environ, MAESTRO_LANG=lang):
                w = dt.Web()
            self.addCleanup(w.close)
            self.open(w.base, 390, 844, True)
            b.wait("document.documentElement.classList.contains('phone') && !!D")
            b.js("poll = async () => {}")  # no reading comes back over the fake one
            for n, want in ((12, short), (0, full)):
                got = b.js("(() => { D = { ...D, online: false, tasks: [1, 2, 3].map((i) => ({ id: 't' + i, state: 'running', project: 'p', machine: 'pc1', title: 'T' })) };"
                           f" pendCounts = () => ({{ items: [], n: {n} }}); phRender(); const s = document.querySelector('#ph-status>span:last-child');"
                           " return [s.textContent, s.scrollWidth <= s.clientWidth, document.documentElement.scrollWidth <= innerWidth, !!document.getElementById('ph-q').offsetWidth]; })()")
                self.shot(f"telephone-arrete-{lang}-{n}.png")
                with self.subTest(lang=lang, to_decide=n):
                    self.assertEqual(got[1:], [True, True, n > 0], "cut, wider than the screen, or no badge")
                    self.assertEqual(got[0], want)

    def test_bureau_inchange(self):
        self.open(self.w.base, 1280, 800, False)
        self.assertFalse(self.shown("#ph-menu"))
        self.assertFalse(self.shown(".ph-mclose"))


if __name__ == "__main__":
    unittest.main()
