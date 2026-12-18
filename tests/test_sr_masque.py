"""Screen-reader-only texts (class .sr: "Message to the Producer", "The Producer is listening"...) are hidden in
place (1 px, clipped), never pushed off screen: inside the zoomable desk plane, an offset like left:-9999px is
scaled down with the zoom and the text showed up at the far left when zoomed out (2026-12-18). No stylesheet rule
may hide anything by a large negative offset. No browser. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_sr_masque"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = (ROOT / "web" / "static" / "app.css").read_text(encoding="utf-8")


class SrMasque(unittest.TestCase):
    def test_sr_clipped_in_place(self):
        m = re.search(r"(?m)^\.sr\{([^}]*)\}", CSS)
        self.assertIsNotNone(m)
        rule = m.group(1)
        for decl in ("position:absolute", "width:1px", "height:1px", "overflow:hidden", "clip-path:inset(50%)"):
            self.assertIn(decl, rule)
        self.assertNotRegex(rule, r"(left|top|right|bottom|text-indent)\s*:\s*-")

    def test_no_large_negative_offset(self):
        css = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
        bad = [m.group(0) for m in re.finditer(r"[^{}]*\{[^}]*(?<![\w-])(left|top|right|bottom|text-indent)\s*:\s*-(\d{4,})px[^}]*\}", css)
               if not m.group(0).lstrip().startswith(".floor")]  # .floor: the dotted desk floor, meant to extend in every direction
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
