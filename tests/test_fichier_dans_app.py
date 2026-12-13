"""Files opened from the desk never replace the app (Director 2026-12-13: a PDF opened in the installed app took the
whole window, only the system's Back button got out). Static checks of web/static/app.js, no browser: plain links to
desk files are caught (viewer #lb), no PDF in a frame on a touch screen (card + download), "Tab ↗" downloads in the
installed app on a touch screen, the viewer has its document area, the PDF window is large.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_fichier_dans_app"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "web" / "static" / "app.js").read_text(encoding="utf-8")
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

    def test_onglet_telecharge_dans_l_app_tactile(self):
        self.assertRegex(JS, r"a\.matches\('\.win-open, #lb-tab'\)\)[\s\S]{0,120}appMode\(\) && touchUi\(\)[\s\S]{0,80}fileOut\(")

    def test_visionneuse_a_une_zone_document(self):
        self.assertIn('id="lb-doc"', HTML)
        self.assertIn("doc: $('#lb-doc')", JS)

    def test_fenetre_pdf_grande(self):
        self.assertRegex(JS, r"view === 'pdf' \? big\(vp\.clientWidth \* 0\.9, 760, 1600\)")


if __name__ == "__main__":
    unittest.main()
