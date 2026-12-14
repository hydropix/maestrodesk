"""Desk: targeted re-renders. A reading of /api/state that shows nothing new writes nothing: "To decide" (list and
pane) only updates its ages, the conversation is not rebuilt for the Producer's typing dots, the console labels are
written only when they change, the input placeholder is not measured again.
Headless Chromium driven by CDP (test_layout.py), test app.py of test_decisions.py; never the real ~/.dispatch.
Run: python3 -m unittest tests.test_rendu_cible"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import tempfile
import unittest

import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server, make_task)

# Counts the readings of /api/state sent by the page (poll() calls the global fetch at each reading)
COUNT_POLLS = """(() => { if (window.__polls != null) return; window.__polls = 0; const f0 = window.fetch;
  window.fetch = (u, ...o) => { if (String(u).includes('/api/state')) window.__polls++; return f0(u, ...o); }; })()"""


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestRenduCible(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        # Finished just now: its age ("il y a 3 s") changes at every reading
        self.q = td.make_task(self.s.home, 1, "QUESTION: Quel port pour le serveur ? A : 8080 — habituel (recommandé) / B : 9000 — libre", project="appli")
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="rendu-cdp-")
        self.b = tl.Cdp(self.prof.name)
        b = self.b
        b.screen(1600, 1000)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''")
        b.wait("document.getElementById('net-led').className.includes('led-t')")
        b.js(COUNT_POLLS)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def polls(self, n=2):
        """Waits for n more readings, rendered (the next one sent)."""
        start = self.b.js("window.__polls")
        self.b.wait(f"window.__polls >= {start + n + 1}", 30)

    def test_a_decider_ages_seuls(self):
        b = self.b
        b.wait(f"!!document.querySelector(\"[data-obj='ad'] [data-ad-sel='t:{self.q}']\")")
        b.js(f"document.querySelector(\"[data-obj='ad'] [data-ad-sel='t:{self.q}']\").click()")
        b.wait("!!document.querySelector(\"[data-obj='ad'] .ad-list .ad-age\")")
        b.js("""(() => { window.__ad = { n: 0, ages: [...document.querySelectorAll("[data-obj='ad'] .ad-age")].map((e) => e.textContent) };
          window.__adMo = new MutationObserver((rs) => { window.__ad.n += rs.length; });
          for (const s of ['.ad-list', '.ad-pane']) __adMo.observe(document.querySelector("[data-obj='ad'] " + s), { childList: true }); })()""")
        self.polls()
        r = b.js("""(() => { __adMo.disconnect(); return { n: __ad.n, before: __ad.ages,
          after: [...document.querySelectorAll("[data-obj='ad'] .ad-age")].map((e) => e.textContent) }; })()""")
        self.assertEqual(r["n"], 0, "liste et volet non réécrits")
        self.assertEqual(len(r["after"]), len(r["before"]))
        self.assertNotEqual(r["after"], r["before"], "les âges suivent quand même")

    def test_points_du_producer_seuls(self):
        b = self.b
        r = b.js("""(() => { const mo = new MutationObserver(() => {}); mo.observe(chatEl, { childList: true });
          const was = [D.online, D.busy, D.chat]; D.online = true;
          D.chat = [{ k: 'maestro', id: 'm1', text: 'Bonjour.', ts: new Date().toISOString() }]; D.busy = false; renderChat(); mo.takeRecords();
          D.busy = true; renderChat(); const on = mo.takeRecords();
          D.busy = false; renderChat(); const off = mo.takeRecords();
          mo.disconnect(); [D.online, D.busy, D.chat] = was; renderChat();
          const n = (rs, k) => rs.reduce((a, x) => a + x[k].length, 0);
          return { onAdd: n(on, 'addedNodes'), onDel: n(on, 'removedNodes'), offAdd: n(off, 'addedNodes'), offDel: n(off, 'removedNodes'),
                   typing: !!chatEl.querySelector(':scope > .typing') }; })()""")
        self.assertEqual([r["onAdd"], r["onDel"]], [1, 0], "les points ajoutés seuls")
        self.assertEqual([r["offAdd"], r["offDel"]], [0, 1], "les points retirés seuls")
        self.assertFalse(r["typing"])

    def test_libelles_et_aide_non_reecrits(self):
        b = self.b
        self.polls(1)  # first readings settled
        b.js("""(() => { window.__lab = 0; window.__fit = 0;
          window.__labMo = new MutationObserver((rs) => { window.__lab += rs.length; });
          for (const s of ['#con-sub', '#c-busy', '#c-run', '#c-pend', '#stop'])
            __labMo.observe(document.querySelector(s), { childList: true, subtree: true, attributes: true, characterData: true });
          const f = window.fitPh; window.fitPh = (el) => { window.__fit++; return f(el); }; })()""")
        self.polls()
        r = b.js("(() => { __labMo.disconnect(); return { lab: __lab, fit: __fit }; })()")
        self.assertEqual(r["lab"], 0, "libellés de la console réécrits sans changement")
        self.assertEqual(r["fit"], 0, "aide de la zone de saisie remesurée sans changement")


if __name__ == "__main__":
    unittest.main()
