"""The pen on the desk background was removed (2026-12-16): no /api/ink route, no ink_rev in /api/state, an "ink"
key sent by a tab left on older code is dropped from the layout and never creates ink.json; the page has no pen
markup, styles, code or texts, and right click on the floor still opens the floor menu. No browser (the menu itself:
tests/test_boites.py). Run: ~/dispatch/.venv/bin/python -m unittest tests.test_sans_stylo"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import test_layout as tl  # noqa: E402  (WebServer)
from desk_src import desk_js  # noqa: E402


@unittest.skipUnless(tl.VENV_PY.exists(), "venv de dispatch absent")
class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = tl.WebServer()

    @classmethod
    def tearDownClass(cls):
        cls.ws.close()

    def test_no_route_no_rev(self):
        self.assertEqual(self.ws.call("/api/ink")[0], 404)
        self.assertNotEqual(self.ws.call("/api/ink", {"add": [{"i": "a1", "p": [0, 0, 10, 10]}]})[0], 200)
        code, st = self.ws.call("/api/state")
        self.assertEqual(code, 200)
        self.assertNotIn("ink_rev", st)

    def test_legacy_ink_dropped(self):
        code, r = self.ws.call("/api/layout", {"c": "desktop", "layout": {"pos": {"console": [1, 2]}, "ink": [{"i": "a1", "p": [0, 0, 10, 10]}]}})
        self.assertEqual(code, 200, r)
        code, r = self.ws.call("/api/layout?c=desktop")
        self.assertEqual(r["layout"]["pos"], {"console": [1, 2]})
        self.assertNotIn("ink", r["layout"])
        self.assertNotIn("ink", json.loads(self.ws.file.read_text(encoding="utf-8")).get("desktop", {}).get("layout", {}) or {})
        for p in (self.ws.file, self.ws.fallback):
            self.assertFalse(p.with_name("ink.json").exists(), p)


class Page(unittest.TestCase):
    def test_no_pen_left(self):
        self.assertFalse((ROOT / "web" / "ink.py").exists())
        js = desk_js()
        html = (ROOT / "web" / "static" / "index.html").read_text(encoding="utf-8")
        css = (ROOT / "web" / "static" / "app.css").read_text(encoding="utf-8")
        # landmarks: the absences below are not checked on an empty or wrong text
        self.assertIn("function floorMenuOpen(", js)
        self.assertIn('id="c-todo"', html)
        self.assertIn(".adwin.ad-tray>.ad-rim{", css)
        for needle in ("/api/ink", "inkBegin", "ink_rev", "ink-clear"):
            self.assertNotIn(needle, js)
        self.assertNotIn('id="ink', html)
        for needle in ("--ink:", ".ink{", "inking"):
            self.assertNotIn(needle, css)
        self.assertIn("floorMenuOpen(s.sx, s.sy)", js)  # right click without moving on the floor: menu kept

    def test_texts(self):
        for lang in ("fr", "en"):
            d = json.loads((ROOT / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
            for k in ("html.effacer_tout_le_dessin", "html.effacer_tout_le_dessin_du_fond", "ui.dessin_plein_efface_des_traits_maj",
                      "ui.dessin_efface_ctrl_z_pour_le", "srv.dessin_non_enregistre", "srv.dessin_plein", "srv.trait_invalide"):
                self.assertNotIn(k, d, (lang, k))
            for k in ("html.raccourcis_molette_ou_pincement_zoom_bou", "html.plan_et_zoom_clic_deplier_replier"):
                self.assertNotRegex(d[k].lower(), r"stylo|\bpen\b", (lang, k))


if __name__ == "__main__":
    unittest.main()
