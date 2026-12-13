"""Armed promises (Registry > "Armed" of the Memory window): agenda.armed / cond_text, /api/memory `loops.armed`,
tab in headless Chromium. Fake data, temporary folders.
Screenshot: MAESTRO_SHOTS=<folder>. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_memoire_armees"""
import base64
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path[:0] = [str(ROOT / "web"), str(ROOT / "dispatch")]
import test_layout as tl  # noqa: E402
import test_reunions as tr  # noqa: E402

NOW = time.time()
ITEMS = [
    {"id": "ok-heure", "status": "todo", "question": "Relancer le build. Détail.", "when": "at 2999-01-01 10:00"},
    {"id": "ok-evt", "status": "open", "label": "Attend la tâche", "when": {"all": ["task abc done", "director at maison"], "for": "5m"}},
    {"id": "casse", "status": "todo", "question": "Condition fausse", "when": "n'importe quoi"},
    {"id": "clos", "status": "done", "question": "Pas armée", "when": "at 2999-01-01 10:00"},
    {"id": "sans-when", "status": "todo", "question": "Pas armée non plus"},
]
STATE = {"subs": {"ok-evt": {"value": False, "why": "tâche abc : running", "checked": NOW, "count": 2}}}
LOG = [json.dumps({"at": "2026-12-10T09:00:00+01:00", "event": "fired", "id": "ok-evt", "why": "tâche abc : done"}),
       json.dumps({"at": "2026-12-11T09:00:00+01:00", "event": "error", "id": "casse", "why": "condition inconnue"})]


class Pur(unittest.TestCase):
    def test_armed(self):
        import agenda
        rows = agenda.armed(ITEMS, STATE, LOG, {}, NOW)
        self.assertEqual([r["id"] for r in rows], ["casse", "ok-heure", "ok-evt"])  # error, then dated, then on event
        self.assertTrue(rows[0]["error"])
        self.assertIsNotNone(rows[1]["next"])
        self.assertIsNone(rows[2]["next"])
        self.assertEqual(rows[2]["when"], "(task abc done et director at maison) pendant 5m")
        self.assertEqual(rows[2]["last"]["kind"], "fired")
        self.assertEqual(rows[2]["count"], 2)
        self.assertEqual(rows[2]["label"], "Attend la tâche")


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Onglet(unittest.TestCase):
    def setUp(self):
        self.w = tr.Web()
        Path(self.w.env["MAESTRO_OPEN_LOOPS"]).write_text(json.dumps({"items": ITEMS}))
        ev = self.w.home / "events"
        ev.mkdir(parents=True, exist_ok=True)
        (ev / "state.json").write_text(json.dumps(STATE))
        (ev / "events.jsonl").write_text("\n".join(LOG) + "\n")
        self.prof = tempfile.TemporaryDirectory(prefix="armees-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def test_onglet(self):
        st, d = self.w.call("/api/memory")
        self.assertEqual([a["id"] for a in d["loops"]["armed"]], ["casse", "ok-heure", "ok-evt"])
        b = self.b
        b.screen(1600, 1000, False)
        b.goto(self.w.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!document.querySelector('[data-meet-new]')", 20)
        b.js("openMemWin()")
        b.wait("!!document.querySelector('[data-mem-tab=loops]')", 10)
        b.js("document.querySelector('[data-mem-tab=loops]').click()")
        b.wait("!!document.querySelector('[data-mem-sub=armed]')", 10)
        self.assertIn("Armées (3)", b.js("document.querySelector('[data-mem-sub=armed]').textContent"))
        b.js("document.querySelector('[data-mem-sub=armed]').click()")
        b.wait("document.querySelectorAll('[data-armed]').length === 3", 10)
        ids = b.js("[...document.querySelectorAll('[data-armed]')].map((x) => x.dataset.armed)")
        self.assertEqual(ids, ["casse", "ok-heure", "ok-evt"])
        txt = b.js("document.querySelector('.mem-body').innerText")
        for s in ("Condition illisible", "Sur événement", "Échéance", "déclenchée", "Conditions en erreur"):
            self.assertIn(s.lower(), txt.lower())
        self.assertNotIn("clos", ids)
        if tr.SHOTS:
            Path(tr.SHOTS, "memoire-armees.png").write_bytes(base64.b64decode(b.page("Page.captureScreenshot", format="png")["data"]))
        b.js("document.querySelector('[data-mem-sub=all]').click()")
        b.wait("!document.querySelector('[data-armed]') && !!document.querySelector('details[data-key=\"loops:todo\"]')", 10)


if __name__ == "__main__":
    unittest.main()
