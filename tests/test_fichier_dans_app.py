"""Files opened from the desk never replace the app (Director 2026-12-13: a PDF opened in the installed app took the
whole window, only the system's Back button got out). Static checks of web/static/app.js, no browser: plain links to
desk files are caught (viewer #lb), no PDF in a frame on a touch screen (card + download), no link of the desk
opens a tab or a separate window but the ones to outside sites, the viewer has its document area, the PDF window is large.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_fichier_dans_app"""
import re
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from desk_src import desk_js  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
JS = desk_js()
HTML = (ROOT / "web" / "static" / "index.html").read_text(encoding="utf-8")


class FichierDansApp(unittest.TestCase):
    def test_liens_vers_les_fichiers_interceptes(self):
        m = re.search(r"const DESK_FILE = /(.+)/;", JS)
        self.assertIsNotNone(m)
        pat = re.compile(m.group(1).replace("\\/", "/"))
        for p in ("/api/file", "/api/upload", "/api/talk/file"):
            self.assertRegex(p, pat)
        for p in ("/api/files", "/api/state", "/api/file/thumb"):
            self.assertNotRegex(p, pat)
        # capture phase, before the native navigation of a target=_blank link
        self.assertRegex(JS, r"DESK_FILE\.test\(u\.pathname\)\) return;[\s\S]{0,900}lbOpen\(\[f\], 0\)")

    def test_pas_de_pdf_en_cadre_sur_ecran_tactile(self):
        self.assertIn("const pdfFrameOk = () => !touchUi();", JS)
        self.assertIn("view === 'pdf' && !pdfFrameOk()", JS)  # window on the map
        self.assertIn("f.ext === 'pdf' && !pdfFrameOk()", JS)  # viewer
        self.assertRegex(JS, r"function fileCard[\s\S]{0,300}download: f\.name")

    def test_aucun_onglet_pour_un_contenu_du_bureau(self):
        """Every `_blank` / window.open left is a link to an outside site (docs/desk-fullscreen.md): listed here one by one."""
        outside = ('<a href="$2"', '<a href="${href}"', 'class="upd-link"', "D.rc_url", "data-card-link", "window.open(u.href, '_blank', '')", "// ")
        root = ROOT / "web" / "static"
        for p in [*root.glob("*.js"), root / "index.html", *(ROOT / "modules").rglob("static/*.js")]:
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if "_blank" in line or "window.open(" in line:
                    self.assertTrue(any(x in line for x in outside), f"{p.name}:{n} {line.strip()[:160]}")
        for lang in ("fr", "en"):
            cat = (ROOT / "i18n" / f"{lang}.json").read_text(encoding="utf-8")
            self.assertNotRegex(cat, r"Onglet ↗|Tab ↗|nouvel onglet|new tab")

    def test_visionneuse_a_une_zone_document(self):
        self.assertIn('id="lb-doc"', HTML)
        self.assertIn("doc: $('#lb-doc')", JS)

    def test_fenetre_pdf_grande(self):
        self.assertRegex(JS, r"view === 'pdf' \? big\(vp\.clientWidth \* 0\.9, 760, 1600\)")


if __name__ == "__main__":
    unittest.main()
