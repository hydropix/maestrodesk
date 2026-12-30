"""Desk: periodic renders update windows in place (web/static/morph.js, docs/pitfalls.md: flicker).
Static guard (always run, no browser): domPatch served and loaded before horloge.js and app.js; the periodic renders
of the windows (task, meeting, discussion, discussions list, History, Memory, Journal, PC cards, tooltip, "To decide",
clock thread) never assign innerHTML, except their one-line error message. Behaviour in Chromium: test_rendu_cible.py.
Run: python3 -m unittest tests.test_morph"""
import re
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from desk_src import desk_js  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "web" / "static"
RENDERS = ("renderTaskWin", "renderMeetWin", "renderTalkWin", "renderTalkList", "renderHist", "renderMem", "renderJr",
           "renderMachines", "renderTip", "adPatch", "renderBox", "renderMBox", "renderChat")


def body_of(src, name):
    m = re.search(r"^(?:async )?function " + name + r"\(", src, re.M)
    assert m, name
    end = src.index("\n}\n", m.start())
    return src[m.start():end]


class TestMorph(unittest.TestCase):
    def test_servi_et_charge(self):
        self.assertIn('"/morph.js": ("morph.js", "text/javascript; charset=utf-8")', (ROOT / "web" / "app.py").read_text(encoding="utf-8"))
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index('<script src="/morph.js"></script>'), html.index("/horloge.js"))
        # the clock asks for its agenda as soon as it is read, layout.js sets the scale it is measured with: nothing between them
        self.assertIn('<script src="/horloge.js"></script>\n<script src="/layout.js"', html)
        self.assertLess(html.index("/morph.js"), html.index("/layout.js"), "avant layout.js (qui charge app.js)")

    def test_rendus_periodiques_sans_innerhtml(self):
        src = desk_js()
        for name in RENDERS:
            for line in body_of(src, name).splitlines():
                if re.search(r"\.innerHTML\s*=(?!=)", line) and "win-msg" not in line:
                    self.fail(f"{name} réécrit une fenêtre entière (innerHTML) : utiliser domPatch\n{line.strip()[:160]}")

    def test_horloge_en_place(self):
        src = (STATIC / "horloge.js").read_text(encoding="utf-8")
        render = src[src.index("function render()"):src.index("async function load()")]
        self.assertNotRegex(render, r"\.innerHTML\s*=(?!=)", "fil de l'horloge réécrit chaque minute")


if __name__ == "__main__":
    unittest.main()
