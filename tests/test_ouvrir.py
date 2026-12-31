"""OUVRIR: / OPEN: line of a Producer message (frictions 2026-12-13: a PDF summary was not put in front of the user):
the file is attached like a FICHIER: line and marked open, the desk opens it once whatever its format (app.js
autoDocs); a FICHIER: line keeps its behaviour; in a worker report the line is ignored (task file indexes
unchanged). Fake data (temporary DISPATCH_HOME). Run: ~/dispatch/.venv/bin/python -m unittest tests.test_ouvrir"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="ouvrir-test-")
T = Path(TMP.name)
os.environ.update(DISPATCH_HOME=str(T / "dispatch"), DISPATCH_CODE=str(ROOT / "dispatch"),
                  MAESTRO_TRANSCRIPTS=str(T / "transcripts"), MAESTRO_OPEN_LOOPS=str(T / "open-loops.json"),
                  MAESTRO_JOURNALD="off")
sys.path.insert(0, str(ROOT / "web"))
import files  # noqa: E402
from desk_src import desk_js  # noqa: E402
try:
    spec = importlib.util.spec_from_file_location("app_ouvrir_test", ROOT / "web" / "app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
except ImportError as e:  # mcp absent outside the dispatch venv
    app, SKIP = None, str(e)
else:
    SKIP = ""

PDF = r"C:\Users\alice\.dispatch\outputs\t1\synthese.pdf"
PNG = r"C:\Users\alice\.dispatch\outputs\t1\capture.png"
MD = r"C:\Users\alice\.dispatch\outputs\t1\notes.md"


class Extract(unittest.TestCase):
    def test_lignes_ouvrir(self):
        text = f"Voici la synthèse.\n\nOUVRIR: {PDF}\n- **OPEN:** `{PNG}`\nFICHIER: {MD}\n"
        got = {f["name"]: f.get("open", False) for f in files.extract(text, opens=True)}
        self.assertEqual(got, {"synthese.pdf": True, "capture.png": True, "notes.md": False})

    def test_rapport_de_worker_ignore(self):
        """Without opens: an OUVRIR: line adds nothing and marks nothing (FILE: lines keep their indexes)."""
        text = f"FICHIER: {MD}\nOUVRIR: C:\\x\\autre.txt\n"
        got = files.extract(text)
        self.assertEqual([(f["n"], f["name"]) for f in got], [(0, "notes.md")])
        self.assertFalse(any("open" in f for f in got))

    def test_minuscules_et_phrase_ignorees(self):
        text = f"ouvrir: {PDF}\nIl faut OUVRIR: ce n'est pas une ligne.\n"
        self.assertFalse(any(f.get("open") for f in files.extract(text, opens=True)))

    def test_meme_fichier_cite_deux_fois(self):
        text = f"FICHIER: {PDF}\nOUVRIR: {PDF}\n"
        got = files.extract(text, opens=True)
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0]["open"])


@unittest.skipIf(app is None, f"app.py not importable ({SKIP})")
class CitedFiles(unittest.TestCase):
    def test_message_du_producer(self):
        tasks = [{"id": "t1", "machine": "pc", "files": files.public(files.extract(f"FICHIER: {PDF}\nFICHIER: {MD}\n"))}]
        home = app.FILE_CACHE.root.as_posix() + "/rapports/semaine.pdf"
        items = [{"k": "maestro", "id": "m1", "text": f"Synthèse prête.\nOUVRIR: {PDF}\nOUVRIR: {home}\nFICHIER: {MD}",
                  "ts": "2026-12-13T18:00:00Z"},
                 {"k": "maestro", "id": "m2", "text": f"Rappel.\nFICHIER: {PDF}", "ts": "2026-12-13T18:01:00Z"}]
        res = app.cited_files(items, tasks)
        f1 = {f["name"]: f for f in res[0]["files"]}
        self.assertTrue(f1["synthese.pdf"]["open"])
        self.assertEqual((f1["synthese.pdf"]["task"], f1["synthese.pdf"]["n"]), ("t1", 0))
        self.assertTrue(f1["semaine.pdf"]["open"])
        self.assertEqual(f1["semaine.pdf"]["rel"], "h:rapports/semaine.pdf")
        self.assertNotIn("open", f1["notes.md"])
        self.assertNotIn("open", res[1]["files"][0])  # FICHIER: alone: attachment only
        self.assertNotIn("open", tasks[0]["files"][0])  # the task's own entry is not changed


class AutoDocs(unittest.TestCase):
    def test_condition(self):
        js = desk_js()
        body = js[js.index("function autoDocs()"):]
        body = body[:body.index("\n}\n")]
        self.assertRegex(body, re.escape("if (!(MD_EXT.has(f.ext) || f.open) || done.has(key)) continue;"))
        self.assertIn("autoOpen(", body)


# The real galOf, galFile and autoDocs in node, around them a page reduced to what they read
PAGE = r"""
const DOCS_FRESH = 30 * 60e3, GAL_PFX = 'g:', MD_EXT = new Set(['md', 'markdown']);
let D = { chat: [] }, marks = [], out = [];
const autoList = () => marks, autoMark = (k, add) => { marks = [...marks, ...add]; };
const winId = (f) => 'f:' + f.name, boxHas = () => false, mbWhere = () => null;
const autoOpen = (it, open) => open(), openWin = (f) => out.push(f.name), openGalWin = (g) => out.push(g.files.map((f) => f.name));
const file = (n, name, open) => ({ task: 't1', n, name, ext: name.split('.').pop(), path: '/x/' + name, kind: name.endsWith('.png') ? 'image' : 'other', ...(open ? { open: true } : {}) });
const say = (...files) => { out = []; D.chat = [{ k: 'maestro', id: 'm' + marks.length + files.length, ts: new Date().toISOString(), text: files.map((f) => f.path).join(' '), files }]; autoDocs(); return out; };
"""


@unittest.skipUnless(shutil.which("node"), "node absent")
class OpenedAlone(unittest.TestCase):
    def js(self, body):
        src = desk_js()
        parts = []
        for start, end in (("const galFile = ", "\n"), ("function galOf(", "\n}\n"), ("function autoDocs()", "\n}\n")):
            i = src.index(start)
            parts.append(src[i:src.index(end, i) + len(end)])
        with tempfile.TemporaryDirectory(prefix="ouvrir-node-") as t:
            f = Path(t) / "x.js"
            f.write_text(PAGE + "".join(parts) + f"console.log(JSON.stringify({body}));", encoding="utf-8")
            r = subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_cited_images_never_open(self):
        self.assertEqual(self.js("say(file(0, 'a.png'))"), [])
        self.assertEqual(self.js("say(file(0, 'a.png'), file(1, 'b.png'))"), [])

    def test_only_the_designated_images_open(self):
        self.assertEqual(self.js("say(file(0, 'a.png', 1))"), ["a.png"])
        self.assertEqual(self.js("say(file(0, 'a.png', 1), file(1, 'b.png'))"), ["a.png"])
        self.assertEqual(self.js("say(file(0, 'a.png', 1), file(1, 'b.png'), file(2, 'c.png', 1))"), [["a.png", "c.png"]])

    def test_markdown_opens_once(self):
        self.assertEqual(self.js("[say(file(0, 'a.md'), file(1, 'b.png'), file(2, 'c.png')), (() => { out = []; autoDocs(); return out; })()]"),
                         [["a.md"], []])


if __name__ == "__main__":
    unittest.main()
