"""Desk poll loop: a rendering error no longer stops the following renderings, does not light up
"homelab unreachable" and stays visible (console + window.__pollErrs); /api/state has a maximum delay (POLL_TIMEOUT).
End to end in headless Chromium on a test desk (Web of test_reunions).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_poll"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_reunions as tr  # noqa: E402


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestPoll(unittest.TestCase):
    def setUp(self):
        self.w = tr.Web()
        self.prof = tempfile.TemporaryDirectory(prefix="poll-cdp-")
        self.b = tl.Cdp(self.prof.name)
        self.b.screen(1600, 1000)
        self.b.goto(self.w.base + "/")
        self.b.wait("typeof poll === 'function' && D !== null && document.getElementById('net-led').className.includes('led-t')", 60)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def test_erreur_de_rendu_isolee(self):
        b = self.b
        b.js("window.__after = 0; const o = cfRestoreFields;"
             "cfRestoreFields = () => { window.__after++; o(); };"
             "renderHist = () => { throw new Error('rendu cassé exprès'); };")
        b.wait("window.__after >= 3", 30)  # the last rendering still goes through, reading after reading
        errs = b.js("window.__pollErrs")
        self.assertTrue(any("rendu cassé exprès" in e for e in errs), errs)
        self.assertIn("led-t", b.js("document.getElementById('net-led').className"))  # not a network outage
        self.assertLessEqual(len(errs), 20)

    def test_delai_maximal(self):
        self.assertEqual(self.b.js("POLL_TIMEOUT"), 15000)


if __name__ == "__main__":
    unittest.main()
