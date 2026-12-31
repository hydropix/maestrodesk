"""Card of a decision, "big view" (web/static/decision-view.js, data of docs/decision-card.md): pictures of the options at
one place and one size, options, fixed foot "Your choice / Other… / Validate", in the "To decide" window and on the phone.
1) static wiring and the model of decision-view.js in node (cards built by dispatch/decision_card.py); 2) the cards the
fixtures below make, read from /api/state (dispatch venv, no browser); 3) headless Chromium (CDP, tools of
test_layout.py). Screenshots: MAESTRO_SHOTS=<folder> records vue-*.png.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_decision_view"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr)
import base64
import json
import re
import shutil
import struct
import subprocess
import tempfile
import time
import unittest
import urllib.request
import zlib
from pathlib import Path

import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server, make_task, FAKE_SEND)
from test_video import GEN  # noqa: E402  (clip recorded by the browser itself)

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dispatch"))
import decision_card as dc  # noqa: E402  (pure: the cards given to node)
from desk_src import desk_js  # noqa: E402

SHOTS = os.environ.get("MAESTRO_SHOTS")
NODE = shutil.which("node")
APP = desk_js()
VIEW = (ROOT / "web" / "static" / "decision-view.js").read_text(encoding="utf-8")


# ---------- fixtures ----------

def png(path, rgb, w=320, h=200):
    """Plain picture of a real size (not 16:9, the default box: a size jump would show)."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = (b"\x00" + bytes(rgb) * w) * h
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


TWO = "A : Clair — fond blanc\nB : Sombre — fond noir"
# name -> (question and options, FILE lines). "{d}": folder of the pictures; gone.png is never written
CARDS = {
    "views": ("Quel thème garder ?\nA : Clair — fond blanc (recommandé)\nB : Sombre — fond noir\nC : Contraste — à voir (non essayé)",
              "FICHIER A: {d}/a1.png | Accueil\nFICHIER A: {d}/a2.png | Détail\n"
              "FICHIER B: {d}/b1.png | Accueil\nFICHIER B: {d}/b2.png | Détail"),
    "choice": ("Quelle base garder ?\nA : SQLite — un fichier (recommandé)\nB : Postgres — un serveur", ""),
    "board": ("Quelle palette ?\nA : Chaude — orangés (recommandé)\nB : Froide — bleus", "FICHIER planche AB: {d}/board.png"),
    "result": ("Le rendu convient ?\nA : Valider — on publie (recommandé)\nB : Corriger — on reprend",
               "FICHIER avant: {d}/before.png\nFICHIER après: {d}/after.png"),
    "missing": ("Quel fond ?\nA : Clair — fond blanc (recommandé)\nB : Sombre — fond noir",
                "FICHIER A: {d}/a1.png\nFICHIER B: {d}/gone.png"),
    "uncaptioned": ("Quel cadre ?\n" + TWO, "FICHIER A: {d}/a1.png\nFICHIER B: {d}/b1.png\nFICHIER: {d}/extra.png"),
    "norec": ("Quel contour ?\n" + TWO, "FICHIER A: {d}/a1.png\nFICHIER B: {d}/b1.png"),
    "clips": ("Quelle allure ?\nA : Lente — posée (recommandé)\nB : Vive — rapide", "FICHIER A: {d}/slow.mp4\nFICHIER B: {d}/fast.mp4"),
    "html": ("Quelle grille ?\nA : Large — aérée\nB : Serrée — dense", "FICHIER planche AB: {d}/board.html"),
    "order": ("Quel ordre ?\nB : Ensuite — plus tard\nA : Maintenant — tout de suite", ""),
}


def make_cards(s, names):
    """Local machine pc1, its pictures, one waiting question per name. -> {name: task id}"""
    out = Path(s.tmp.name) / "pc"
    out.mkdir()
    for i, n in enumerate(("a1", "a2", "b1", "b2", "board", "before", "after", "extra")):
        png(out / f"{n}.png", (40 + i * 25, 120, 220 - i * 20))
    (out / "board.html").write_text("<h1>A B</h1>", encoding="utf-8")
    s.home.mkdir(parents=True, exist_ok=True)
    (s.home / "config.json").write_text(json.dumps({
        "machines": {"pc1": {"host": "local", "shell": "posix", "claude": "true", "transport": "local", "place": "Labo"}},
        "projects": {"site-web": {"machine": "pc1", "path": str(s.home), "notes": "", "permission_mode": "auto"}}}), encoding="utf-8")
    s.set_loops([])
    ids = {}
    for i, name in enumerate(names, 1):
        question, files = CARDS[name]
        ids[name] = td.make_task(s.home, i, f"Fait.\n\nQUESTION: {question}\n{files.format(d=out.as_posix())}")
        (s.home / "tasks" / ids[name] / "prompt.txt").write_text("# Tâche\n", encoding="utf-8")
    return ids


def answer(tid, text):
    """Message expected for the answer to a task question (same form as tests/test_decisions.py)."""
    return f"Réponse à la question de la tâche {tid} (site-web) : {text}"


# ---------- without a browser ----------

class WiringTest(unittest.TestCase):
    def test_served_and_loaded(self):
        web = (ROOT / "web" / "app.py").read_text(encoding="utf-8")
        static = re.search(r"^STATIC_FILES = \{.*?^\}", web, re.M | re.S).group(0)
        self.assertIn('"/decision-view.js": ("decision-view.js"', static)
        page = (ROOT / "web" / "static" / "index.html").read_text(encoding="utf-8")
        scripts = re.findall(r'<script src="/([^"]+)"', page)
        self.assertIn("decision-view.js", scripts)
        self.assertLess(scripts.index("decision-view.js"), scripts.index("layout.js"))  # layout.js loads app.js


def const(name):
    return re.search(rf"^const {name} = .*$", APP, re.M).group(0)


@unittest.skipUnless(NODE, "node missing")
class ModelTest(unittest.TestCase):
    def node(self, body):
        code = "\n".join([
            "const i18n = { t: (k, ...a) => [k, ...a].join(' ') };",
            "const fileUrl = (task, n) => `/f/${task}/${n}`, loopImg = (id, i) => `/l/${id}/${i}`;",
            const("ansOf"), const("qSig"), const("AD_OTHER"), VIEW, "const out = [];", body,
            "console.log(JSON.stringify(out));"])
        r = subprocess.run([NODE, "-"], input=code, capture_output=True, text=True, encoding="utf-8", timeout=20)
        if r.returncode:
            raise AssertionError(r.stderr)
        return json.loads(r.stdout)

    @staticmethod
    def section(rows):
        """Section of the page for a task question with these files: [(role, letters, file name)]."""
        files = [{"id": name, "ref": {"task": "t", "n": n}, "role": role, "letters": letters, "caption": "", "name": name,
                  "ext": "png", "w": 320, "h": 200} for n, (role, letters, name) in enumerate(rows)]
        opts, ref = dc.options_of_text("Which?\nA : Red — warm\nB : Blue — cold")
        card = dc.build(opts, files, ref=ref)
        return {"id": "s", "text": "Which?", "card": card, "opts": [{"key": o["key"], "label": o["label"], "rec": False} for o in card["options"]]}

    def test_model_of_each_kind(self):
        kinds = {"views": [("option", "A", "a.png"), ("option", "B", "b.png")], "choice": [],
                 "board": [("board", "AB", "p.png")], "result": [("before", "", "x.png"), ("after", "", "y.png")]}
        for kind, rows in kinds.items():
            s = self.section(rows)
            got = self.node(f"const m = BV.model({json.dumps(s)}); out.push(m.model, m.opts.map((o) => [o.key, o.views.length]),"
                            " m.boards.length, !!m.before, !!m.after, BV.isPlain(m));")
            views = 1 if kind == "views" else 0
            self.assertEqual(got, [kind, [["A", views], ["B", views]], int(kind == "board"), kind == "result",
                                   kind == "result", kind == "choice"], kind)

    def test_one_picture_in_sight(self):
        """The stage always has one visible cell, the one of the option and of the view chosen."""
        s = self.section([("option", "A", "a.png"), ("option", "B", "b.png")])
        got = self.node("const esc = String, inline = String, isPhone = () => false, vthumbs = new Map();"
                        f"const s = {json.dumps(s)}; for (const a of ['A — Red', 'B — Blue'])"
                        " out.push([...BV.media(s, a, 'data-bv-pick').matchAll(/bv-cell on\">.*?data-u=\"([^\"]+)/g)].map((m) => m[1]));")
        self.assertEqual(got, [["/f/t/0"], ["/f/t/1"]])

    def test_section_without_card(self):
        plain = {"id": "s", "text": "Which?", "opts": [{"key": "A", "label": "Red"}, {"key": "B", "label": "Blue"}]}
        pictured = {**plain, "loop": "x", "opts": [{"key": "A", "label": "Red", "img": True, "i": 0}, {"key": "B", "label": "Blue", "i": 1}]}
        other = {**plain, "card": {"model": "views", "options": [{"views": []}]}}  # read with another number of options
        got = self.node("".join(f"{{ const m = BV.model({json.dumps(s)}); out.push([m.model, m.opts.map((o) => o.views.length),"
                                " m.boards.length + m.proofs.length + m.annexes.length + m.defects.length]); }" for s in (plain, pictured, other)))
        self.assertEqual(got, [["choice", [0, 0], 0], ["views", [1, 0], 0], ["choice", [0, 0], 0]])

    def test_chosen(self):
        base = {"text": "Which?", "opts": [{"key": "A", "label": "Red", "rec": False}, {"key": "B", "label": "Blue", "rec": True}]}
        none = {"text": "Which?", "opts": [{"key": "A", "label": "Red", "rec": False}, {"key": "B", "label": "Blue", "rec": False}]}
        got = self.node(f"""const r = {json.dumps({**base, 'id': 'r'})}, n = {json.dumps({**none, 'id': 'n'})};
out.push(BV.chosen(r)); BV.S(r).pick = 'A'; out.push(BV.chosen(r));
out.push(BV.chosen(n)); BV.S(n).pick = 'B'; out.push(BV.chosen(n)); BV.S(n).open = true; out.push(BV.chosen(n));""")
        self.assertEqual(got, ["B — Blue", "A — Red", "", "B — Blue", "@other@"])


@unittest.skipUnless(tl.VENV_PY.exists(), "venv de dispatch absent")
class RetryTest(unittest.TestCase):
    """« Retry » on the host: the failure kept for a minute is forgotten, for that file only."""
    def test_failure_forgotten(self):
        try:
            import core  # noqa: F401  (fcntl: Linux)
        except ImportError:
            self.skipTest("Linux only")
        sys.path.insert(0, str(ROOT / "web"))
        import files
        calls = []

        def run(*a, **k):
            calls.append(1)
            raise OSError("PC off")
        with tempfile.TemporaryDirectory() as tmp:
            cache, entry, pc = files.Cache(tmp), {"path": "C:\\a.png", "name": "a.png", "ext": "png"}, {"host": "pc", "shell": "cmd"}

            def ask():
                with self.assertRaises(files.FileError):
                    cache.get("t", 0, entry, pc, run=run)
                return len(calls)
            first = ask()
            self.assertGreater(first, 0)
            self.assertEqual(ask(), first)  # kept
            cache.forget("t", "0")
            self.assertGreater(ask(), first)
            for n in ("", None, "x", "7"):
                cache.forget("t", n)


class FixtureTest(unittest.TestCase):
    """The FILE lines of the fixtures make the cards the browser tests expect."""

    @classmethod
    def setUpClass(cls):
        cls.srv = s = td.Server()
        cls.ids = make_cards(s, list(CARDS))
        s.start()
        with urllib.request.urlopen(s.base + "/api/state", timeout=15) as r:
            tasks = {t["id"]: t for t in json.loads(r.read())["tasks"]}
        cls.cards = {name: tasks[tid]["card"] for name, tid in cls.ids.items()}

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def test_kinds(self):
        self.assertEqual({n: c["model"] for n, c in self.cards.items()},
                         {"clips": "views", "views": "views", "choice": "choice", "board": "board", "result": "result", "missing": "views",
                          "uncaptioned": "views", "norec": "views", "order": "choice", "html": "board"})

    def test_pictures_and_marks(self):
        a, b, c = self.cards["views"]["options"]
        self.assertEqual([[v["caption"] for v in o["views"]] for o in (a, b, c)], [["Accueil", "Détail"], ["Accueil", "Détail"], []])
        self.assertEqual((c["label"], c["mark"], self.cards["views"]["recommended"]), ("Contraste", "untried", "A"))
        self.assertEqual({(v["w"], v["h"]) for o in (a, b) for v in o["views"]}, {(320, 200)})
        self.assertEqual([d["code"] for d in self.cards["views"]["defects"]], [])

    def test_missing_order_and_no_recommendation(self):
        m = self.cards["missing"]
        self.assertEqual([d["options"] for d in m["defects"] if d["code"] == "missing_file"], [["B"]])
        self.assertTrue(m["options"][1]["views"][0]["missing"])
        self.assertEqual([o["key"] for o in self.cards["order"]["options"]], ["B", "A"])
        self.assertIsNone(self.cards["order"]["recommended"])
        self.assertIsNone(self.cards["norec"]["recommended"])
        self.assertEqual(len(self.cards["uncaptioned"]["annexes"]), 1)


# ---------- headless Chromium ----------

PANE = "[data-obj='ad'] .ad-pane"
PHONE = "#ph-body"


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestVue(unittest.TestCase):
    def start(self, *names):
        self.s = td.Server()
        self.addCleanup(self.s.close)
        self.ids = make_cards(self.s, names)
        self.s.start()
        prof = tempfile.TemporaryDirectory(prefix="vue-cdp-")
        self.addCleanup(prof.cleanup)
        self.b = tl.Cdp(prof.name)
        self.addCleanup(self.b.close)  # cleanups run last first: browser, profile, server

    def load(self, w=1600, h=1000, mobile=False):
        b = self.b
        b.screen(w, h, mobile)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''", 20)
        b.wait("document.getElementById('net-led').className.includes('led-t')", 20)
        b.js(td.FAKE_SEND)
        b.js("window.__errs = window.__errs || []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")

    def shot(self, name):
        if SHOTS:
            time.sleep(0.6)
            Path(SHOTS, name).write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

    def q(self, sel, expr="e"):
        """expr (of e) for every element matching sel."""
        return self.b.js(f"[...document.querySelectorAll({json.dumps(sel)})].map((e) => {expr})")

    def one(self, sel, expr):
        return self.b.js(f"((e) => {expr})(document.querySelector({json.dumps(sel)}))")

    def click(self, sel):
        self.b.js(f"document.querySelector({json.dumps(sel)}).click()")

    def rect(self, sel):
        return self.one(sel, "((r) => ({ x: r.left, y: r.top, w: r.width, h: r.height, r: r.right, b: r.bottom }))(e.getBoundingClientRect())")

    def loaded(self, scope):
        """Pictures in sight are there, and the "loading" text of the stage is gone."""
        sel = ", ".join(f"{scope} {x}" for x in (".bv-cell.on img", ".bv-pair img", ".bv-board img", ".bv-th img"))
        self.b.wait(f"[...document.querySelectorAll({json.dumps(sel)})].every((i) => i.complete && i.naturalWidth > 0)"
                    f" && [...document.querySelectorAll({json.dumps(scope + ' .bv-wait')})].every((e) => e.hidden)", 15)
        self.b.settle()

    def pick(self, name):
        key = f"t:{self.ids[name]}"
        row = f"[data-obj='ad'] [data-ad-sel='{key}']"
        self.b.wait(f"!!document.querySelector({json.dumps(row)})", 25)
        self.click(row)
        self.b.wait(f"!!document.querySelector({json.dumps(f'{PANE} .bv[data-card=' + chr(34) + key + chr(34) + ']')})", 10)
        self.loaded(PANE)

    def phone_open(self, name):
        """Phone: panel "To decide", then the card of this decision."""
        b, key = self.b, f"t:{self.ids[name]}"
        if b.js("document.getElementById('ph-sheet').hidden"):
            b.js("document.getElementById('ph-q').click()")
        elif b.js("phStack.at(-1) === 'decision'"):
            b.js("document.getElementById('ph-back').click()")
        row = f"{PHONE} [data-ad-sel='{key}']"
        b.wait(f"!!document.querySelector({json.dumps(row)})", 15)
        self.click(row)
        b.wait(f"!!document.querySelector({json.dumps(f'{PHONE} [data-card=' + chr(34) + key + chr(34) + ']')})", 10)
        self.loaded(PHONE)

    def sent(self):
        return self.b.js("window.__sent")

    def send(self, scope=PANE):
        self.click(f"{scope} [data-send-pick]")
        self.b.wait("window.__sent.length === 1", 8)
        time.sleep(1)

    def pressed(self, scope=PANE):
        return self.q(f"{scope} .bv-opt", "[e.dataset.k, e.getAttribute('aria-pressed')]")

    def tabs(self, scope=PANE):
        return self.q(f"{scope} .bv-tab", "[e.textContent, e.getAttribute('aria-pressed')]")

    def choice(self, scope=PANE):
        return self.one(f"{scope} .bv-choice", "e.textContent")

    def stage(self, scope=PANE):
        """What the stage shows: (name of the visible picture, its caption)."""
        return [self.one(f"{scope} .bv-stage .bv-cell.on img", "e.alt"), self.one(f"{scope} .bv-stage .bv-cap", "e.textContent")]

    def assert_shows(self, name, scope=PANE):
        self.loaded(scope)
        self.assertEqual(self.stage(scope), [name, name])

    def test_vues(self):
        self.start("views")
        b = self.b
        self.load()
        self.pick("views")
        self.assert_shows("A · Clair, Accueil")
        img = f"{PANE} .bv-cell.on img"
        self.assertEqual(self.one(img, "[getComputedStyle(e).objectFit, e.naturalWidth, e.naturalHeight]"), ["contain", 320, 200])
        stage = self.rect(f"{PANE} .bv-stage")
        for k, v in self.rect(img).items():  # whole, over the whole stage
            self.assertAlmostEqual(v, stage[k], delta=1, msg=k)
        self.assertEqual(self.pressed(), [["A", "true"], ["B", "false"], ["C", "false"]])
        self.assertEqual(self.tabs(), [["Accueil", "true"], ["Détail", "false"]])
        self.assertEqual(self.q(f"{PANE} .bv-opt[data-k='A'] .bv-rec", "e.textContent"), ["recommandé"])
        self.assertEqual(self.choice(), "Ton choix : A · Clair")
        # untried option: apart, under "Sans image", with its tag
        self.assertEqual(self.q(f"{PANE} .bv-opts > *", "e.classList.contains('bv-sub') ? e.textContent : e.dataset.k"),
                         ["A", "B", "Sans image", "C"])
        self.assertEqual(self.q(f"{PANE} .bv-opt[data-k='C'] .bv-tag", "e.textContent"), ["non essayé"])

        def same_place():
            b.settle()
            for k, v in self.rect(f"{PANE} .bv-stage").items():
                self.assertAlmostEqual(v, stage[k], delta=0.5, msg=k)

        self.click(f"{PANE} .bv-opt[data-k='B']")
        self.assert_shows("B · Sombre, Accueil")
        same_place()
        self.assertEqual(self.pressed(), [["A", "false"], ["B", "true"], ["C", "false"]])
        self.assertEqual(self.tabs(), [["Accueil", "true"], ["Détail", "false"]])
        self.click(f"{PANE} .bv-tab:nth-child(2)")
        self.assert_shows("B · Sombre, Détail")
        same_place()
        self.assertEqual(self.tabs(), [["Accueil", "false"], ["Détail", "true"]])
        self.click(f"{PANE} .bv-opt[data-k='A']")  # the view is kept from one option to the other
        self.assert_shows("A · Clair, Détail")
        same_place()
        self.click(f"{PANE} .bv-opt[data-k='B']")
        self.assert_shows("B · Sombre, Détail")
        self.assertEqual(self.sent(), [])
        self.send()
        self.assertEqual(self.sent(), [answer(self.ids["views"], "B — Sombre")])
        self.assertEqual(b.js("window.__errs"), [])

    def test_choix_planche_resultat(self):
        self.start("choice", "board", "result")
        b = self.b
        self.load()
        # choice: no stage, full-width rows
        self.pick("choice")
        self.assertEqual(self.q(f"{PANE} .bv-stage, {PANE} .bv-cols", "1"), [])
        media = self.rect(f"{PANE} .bv-media")
        rows = [self.rect(f"{PANE} .bv-opt[data-k='{k}']") for k in "AB"]
        for r in rows:
            self.assertAlmostEqual(r["w"], media["w"], delta=1)
        self.assertGreaterEqual(rows[1]["y"], rows[0]["b"])
        # board: one picture for all, with its own zoom
        self.pick("board")
        self.assertEqual(self.q(f"{PANE} .bv-media img", "e.naturalWidth"), [320])
        self.assertEqual(self.q(f"{PANE} .bv-stage.bv-board", "1"), [1])
        self.assertEqual(self.q(f"{PANE} .bv-board .bv-zoom", "[e.dataset.bvZoom, e.textContent]"), [["b0", "Agrandir la planche"]])
        self.assertEqual(self.q(f"{PANE} .bv-opt", "e.dataset.k"), ["A", "B"])
        # result: before and after side by side, labelled, the options below
        self.pick("result")
        pair = f"{PANE} .bv-pair:not(.bv-proofs)"
        self.assertEqual(self.q(f"{pair} .bv-cap", "e.textContent"), ["Avant", "Après"])
        self.assertEqual(self.q(f"{pair} img", "[e.naturalWidth, getComputedStyle(e).objectFit]"), [[320, "contain"]] * 2)
        left, right = self.rect(f"{pair} > :nth-child(1)"), self.rect(f"{pair} > :nth-child(2)")
        self.assertAlmostEqual(left["y"], right["y"], delta=1)
        self.assertAlmostEqual(left["w"], right["w"], delta=1)
        self.assertGreaterEqual(right["x"], left["r"])
        self.assertGreaterEqual(self.rect(f"{PANE} .bv-opts")["y"], left["b"])
        self.assertEqual(b.js("window.__errs"), [])

    def test_image_manquante(self):
        self.start("missing", "uncaptioned")
        b = self.b
        self.load()
        self.pick("missing")
        warn = self.one(f"{PANE} .bv-warn", "e.textContent")
        self.assertEqual(warn, "Il manque l'image de B. Tu peux répondre quand même.")
        self.click(f"{PANE} .bv-opt[data-k='B']")
        b.wait(f"!!document.querySelector({json.dumps(PANE + ' .bv-stage .bv-empty')})", 8)
        self.assertEqual(self.one(f"{PANE} .bv-empty b", "e.textContent"), "B · Sombre")
        self.assertEqual(self.q(f"{PANE} .bv-cell.on img, {PANE} .bv-stage .bv-zoom", "1"), [])  # empty frame
        said = (warn + self.one(f"{PANE} .bv", "e.textContent")).lower()
        for word in ("lead relancé", "redemand", "a été relancé"):
            self.assertNotIn(word, said)
        self.send()
        self.assertEqual(self.sent(), [answer(self.ids["missing"], "B — Sombre")])
        # files without a caption: folded, unfolded on demand
        self.pick("uncaptioned")
        more = f"{PANE} [data-bv-files]"
        self.assertEqual(self.one(more, "[e.textContent, e.getAttribute('aria-expanded')]"), ["1 autre fichier sans légende", "false"])
        self.assertEqual(self.q(f"{PANE} .dv", "1"), [])
        self.click(more)
        b.wait(f"!!document.querySelector({json.dumps(PANE + ' .dv .atts')})", 8)
        self.assertEqual(self.one(more, "e.getAttribute('aria-expanded')"), "true")
        self.assertEqual(self.q(f"{PANE} .dv [data-att-name]", "e.dataset.attName"), ["extra.png"])
        self.assertEqual(b.js("window.__errs"), [])

    def test_sans_recommandation(self):
        self.start("norec")
        self.load()
        self.pick("norec")
        go = f"{PANE} [data-send-pick]"
        self.assertEqual(self.one(go, "[e.disabled, e.dataset.sendPick]"), [True, ""])
        self.assertEqual(self.choice(), "Choisis une option")
        self.assertEqual(self.pressed(), [["A", "false"], ["B", "false"]])
        self.click(go)
        self.assertEqual(self.sent(), [])
        self.click(f"{PANE} .bv-opt[data-k='B']")
        self.assertEqual(self.one(go, "[e.disabled, e.dataset.sendPick]"), [False, "B — Sombre"])
        self.assertEqual(self.choice(), "Ton choix : B · Sombre")
        self.assertEqual(self.b.js("window.__errs"), [])

    def test_garde_l_etat(self):
        self.start("views")
        b = self.b
        self.load()
        self.pick("views")
        self.click(f"{PANE} .bv-opt[data-k='B']")
        self.click(f"{PANE} .bv-tab:nth-child(2)")
        self.click(f"{PANE} [data-other]")
        field = f"{PANE} .q-reply input"
        self.one(field, "(e.value = 'Un fond gris', e.dispatchEvent(new Event('input', { bubbles: true })), e.blur())")

        def kept():
            self.assert_shows("B · Sombre, Détail")
            self.assertEqual(self.tabs(), [["Accueil", "false"], ["Détail", "true"]])
            self.assertEqual(self.pressed(), [["A", "false"], ["B", "false"], ["C", "false"]])  # "Other…" is the choice
            self.assertEqual(self.one(f"{PANE} .q-reply", "e.hidden"), False)
            self.assertEqual(self.one(field, "e.value"), "Un fond gris")
            self.assertEqual(self.one(f"{PANE} [data-other]", "e.getAttribute('aria-expanded')"), "true")
            self.assertEqual(self.choice(), "Ton choix : Autre…")

        kept()
        imgs = f"{PANE} .bv-stage img"
        n = len(self.q(imgs, "(e.__mark = 1)"))
        self.assertGreaterEqual(n, 4)
        for _ in range(2):  # two state reads, each followed by a render of the pane
            b.js("window.__d = D")
            b.wait("D !== window.__d", 15)
            b.js("qRender()")
        kept()
        self.assertEqual(self.q(imgs, "e.__mark || 0"), [1] * n)  # same nodes: no picture read again
        time.sleep(1)  # draft written (debounce)
        self.load()
        self.pick("views")
        kept()
        self.click(f"{PANE} [data-other]")  # closed: the option picked before is still the choice
        self.assertEqual(self.pressed(), [["A", "false"], ["B", "true"], ["C", "false"]])
        self.assertEqual(self.sent(), [])
        self.assertEqual(b.js("window.__errs"), [])

    def test_video(self):
        """Played at its place on a click; a render never restarts it; the moment is kept for a clip of the same length."""
        self.start("clips")
        b = self.b
        clip = base64.b64decode(b.js(GEN + "('video/mp4;codecs=avc1')"))
        for n in ("slow.mp4", "fast.mp4"):
            (Path(self.s.tmp.name) / "pc" / n).write_bytes(clip)
        self.load()
        self.pick("clips")
        vid, V = f"{PANE} video.bv-vid", f"document.querySelector({json.dumps(PANE + ' video.bv-vid')})"
        self.assertEqual(self.q(vid, "1"), [])
        stage = self.rect(f"{PANE} .bv-stage")
        b.js("fit(rectOf('ad'), 1, true)")
        b.settle()
        self.shot("vue-video-pc.png")
        r = self.rect(f"{PANE} .bv-play")
        for t in ("mouseMoved", "mousePressed", "mouseReleased"):  # a real click: the browser lets the video play
            b.page("Input.dispatchMouseEvent", type=t, x=r["x"] + r["w"] / 2, y=r["y"] + r["h"] / 2, button="left",
                   buttons=1 if t == "mousePressed" else 0, clickCount=1)
        b.wait(f"!!{V} && !{V}.paused && {V}.currentTime > 0.1", 15)
        b.js(f"(() => {{ const v = {V}; v.__mark = 1; window.__reload = 0; v.addEventListener('loadstart', () => window.__reload++); }})()")

        def polls():
            for _ in range(2):
                b.js("window.__d = D")
                b.wait("D !== window.__d", 15)
                b.js("qRender()")

        polls()
        self.assertEqual(self.one(vid, "[e.__mark, e.paused]"), [1, False])
        self.assertEqual(b.js("window.__reload"), 0, "a render does not read the video again")
        # Other option while it plays: its own clip, at the same moment, at the same place
        src = self.one(vid, "e.getAttribute('src')")
        stage = self.rect(f"{PANE} .bv-stage")
        b.js(f"{V}.addEventListener('seeked', () => {{ if (window.__reload) window.__at ??= {V}.currentTime; }}); {V}.currentTime = 1.5;"
             f"document.querySelector({json.dumps(PANE + ' .bv-opt[data-k=' + chr(34) + 'B' + chr(34) + ']')}).click()")
        b.wait("window.__at != null", 15)
        self.assertNotEqual(self.one(vid, "e.getAttribute('src')"), src)
        self.assertAlmostEqual(b.js("window.__at"), 1.5, delta=0.4)
        self.assertEqual(self.rect(f"{PANE} .bv-stage"), stage)
        b.wait(f"!{V}.paused", 10)
        # Paused: stays paused, after a render and on the other option
        b.js(f"{V}.pause()")
        polls()
        self.assertTrue(self.one(vid, "e.paused"))
        self.click(f"{PANE} .bv-opt[data-k='A']")
        b.wait(f"{V}.getAttribute('src') === {json.dumps(src)} && {V}.readyState >= 2", 15)
        time.sleep(0.5)
        self.assertTrue(self.one(vid, "e.paused"))
        self.assertEqual(self.sent(), [])
        self.assertEqual(b.js("window.__errs"), [])

    def test_planche_html(self):
        """The name and the button of an HTML board are above its page, never on it."""
        self.start("html")
        self.load()
        self.pick("html")
        frame, stage = self.rect(f"{PANE} .bv-frame"), self.rect(f"{PANE} .bv-stage")
        for sel in (".bv-cap", ".bv-zoom"):
            r = self.rect(f"{PANE} .bv-html {sel}")
            self.assertGreaterEqual(r["y"], stage["y"])
            self.assertLessEqual(r["b"], frame["y"])
        self.assertAlmostEqual(frame["b"], stage["b"], delta=1)
        self.shot("vue-planche-html-pc.png")

    def test_reessayer(self):
        """The host is asked to forget its failure, then the picture is shown."""
        self.start("norec")
        b = self.b
        a1 = Path(self.s.tmp.name) / "pc" / "a1.png"
        good = a1.read_bytes()
        a1.write_bytes(b"not a picture")
        self.load()
        b.js("(() => { const f = window.fetch; window.__asked = []; window.fetch = (u, o) => { window.__asked.push(String(u)); return f(u, o); }; })()")
        self.pick("norec")
        btn = f"{PANE} [data-bv-retry]"
        b.wait(f"!!document.querySelector({json.dumps(btn)})", 25)
        a1.write_bytes(good)
        self.click(btn)
        b.wait(f"!document.querySelector({json.dumps(btn)})", 10)
        self.loaded(PANE)
        self.assertEqual(self.q(f"{PANE} .bv-cell.on img", "e.naturalWidth"), [320])
        self.assertEqual(len([u for u in b.js("window.__asked") if "retry=1" in u]), 1)
        self.assertEqual(b.js("window.__errs"), [])

    def test_video_en_cours_de_copie(self):
        """First copy from the PC still running (fake ssh, scp held by a file): "Loading…", then the thumbnail; the 202 answered
        meanwhile is never taken for an unreadable video."""
        self.start("clips")
        b, root = self.b, Path(self.s.tmp.name)
        clip = base64.b64decode(b.js(GEN + "('video/mp4;codecs=avc1')"))
        for n in ("slow.mp4", "fast.mp4"):
            (root / "pc" / n).write_bytes(clip)
        (root / "bin").mkdir()
        for name, body in (("ssh", 'for x; do :; done; exec sh -c "$x"'),
                           ("scp", f'while [ ! -e "{root}/go" ]; do sleep 0.1; done; for x; do p=$q; q=$x; done; exec cp "{root}/pc/$(basename "$p" | tr -d "\'")" "$q"')):
            (root / "bin" / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
            (root / "bin" / name).chmod(0o755)
        cfg = json.loads((self.s.home / "config.json").read_text(encoding="utf-8"))
        cfg["machines"]["pc1"] = {"host": "pc1", "shell": "posix", "claude": "true", "place": "Labo"}
        (self.s.home / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        # Same desk, the 202 after 0.3 s instead of 50 s
        app = ROOT / "web" / "app.py"
        self.s.proc.terminate()
        self.s.proc.wait(10)
        boot = ("import os, runpy, sys; p = sys.argv[1]; sys.path[:0] = [p.rsplit('/', 1)[0], os.environ['DISPATCH_CODE']]; sys.argv = [p];"
                " import task_talk; assert task_talk.COPY_WAIT == 50; task_talk.COPY_WAIT = 0.3; runpy.run_path(p, run_name='__main__')")
        self.s.proc = subprocess.Popen([str(tl.VENV_PY), "-c", boot, str(app)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       env={**self.s.env, "PATH": f"{root / 'bin'}:{os.environ['PATH']}"})
        self.assertTrue(td.wait_desk(self.s.base))
        self.load()
        row = f"[data-obj='ad'] [data-ad-sel='t:{self.ids['clips']}']"  # not pick(): it waits for the pictures
        b.wait(f"!!document.querySelector({json.dumps(row)})", 25)
        self.click(row)
        wait, img = f"{PANE} .bv-stage > .bv-wait", f"{PANE} .bv-cell.on img"
        b.wait(f"!!document.querySelector({json.dumps(img)})", 15)
        # the browser reads the video itself (no ffmpeg on the host, or its answer cut by a proxy): 202, asked again
        b.js(f"window.__st = []; (() => {{ const f = vthumbStatus; vthumbStatus = async (u) => {{ const s = await f(u); window.__st.push(s); return s; }};"
             f" const u = document.querySelector({json.dumps(img)}).dataset.u; vthumbs.set(u, vthumbMake(u)); }})()")
        b.wait("window.__st.length > 1", 20)
        self.assertEqual(b.js("[...new Set(window.__st)]"), [202])
        self.assertEqual(self.one(wait, "[e.hidden, e.textContent]"), [False, "Chargement…"])
        self.assertEqual(self.q(f"{PANE} .bv-dark, {PANE} [data-bv-retry]", "1"), [])
        self.shot("vue-video-copie-pc.png")
        (root / "go").touch()
        self.loaded(PANE)
        self.assertEqual(self.q(f"{PANE} .bv-dark", "1"), [])
        self.assertEqual(b.js("window.__errs"), [])

    def test_agrandir(self):
        self.start("views")
        b = self.b
        self.load()
        self.pick("views")
        pages = lambda: len([t for t in b.send("Target.getTargets")["targetInfos"] if t["type"] == "page"])  # noqa: E731
        before = pages()
        b.js("window.__opened = 0; window.open = () => { window.__opened++; return null; }")
        self.assertTrue(b.js("document.getElementById('lb').hidden"))
        for how in (f"{PANE} .bv-stage .bv-zoom", f"{PANE} .bv-stage"):  # the button, then the picture itself
            self.click(how)
            b.wait("!document.getElementById('lb').hidden", 8)
            b.wait("document.getElementById('lb-img').naturalWidth === 320", 8)
            self.assertIn("/api/file?task=", b.js("document.getElementById('lb-img').getAttribute('src')"))
            self.assertEqual(b.js("document.getElementById('lb-count').textContent"), "1 / 2")  # same view of A and B
            b.js("lbClose()")
        self.assertEqual((pages(), b.js("window.__opened")), (before, 0))
        self.assertEqual(self.sent(), [])
        self.assertEqual(b.js("window.__errs"), [])

    def test_lettres_dans_l_ordre_ecrit(self):
        self.start("order")
        self.load()
        self.pick("order")
        self.assertEqual(self.q(f"{PANE} .bv-opt", "[e.dataset.k, e.querySelector('.bv-k').textContent, e.querySelector('.bv-l').textContent]"),
                         [["B", "B", "Ensuite"], ["A", "A", "Maintenant"]])
        self.assertEqual(self.q(f"{PANE} [data-ans]", "1"), [])  # no Yes / No
        self.click(f"{PANE} .bv-opt[data-k='B']")
        self.send()
        self.assertEqual(self.sent(), [answer(self.ids["order"], "B — Ensuite")])
        self.assertEqual(self.b.js("window.__errs"), [])

    def test_telephone(self):
        self.start("views", "result")
        b = self.b
        self.load(390, 844, mobile=True)
        b.wait("document.getElementById('ph-q').hidden === false", 20)
        b.js("document.getElementById('ph-q').click()")
        b.wait(f"document.querySelectorAll('{PHONE} [data-ad-sel]').length === 2", 15)
        order = self.q(f"{PHONE} [data-ad-sel]", "e.dataset.adSel")
        for name in ("views", "result"):
            self.phone_open(name)
            self.assertEqual(b.js("document.getElementById('ph-title').textContent"),
                             f"{order.index('t:' + self.ids[name]) + 1} sur 2")
            # foot at the bottom of the screen, three buttons over its width (Explain, Other…, Confirm)
            self.assertAlmostEqual(self.rect(f"{PHONE} .bv-foot")["b"], 844, delta=2)
            keys = self.q(f"{PHONE} .bv-act .key", "((r) => [r.left, r.right, r.top])(e.getBoundingClientRect())")
            self.assertEqual(len(keys), 3)
            self.assertLessEqual(keys[0][0], 20)
            self.assertGreaterEqual(keys[2][1], 370)
            for x, y in zip(keys, keys[1:]):
                self.assertAlmostEqual(x[2], y[2], delta=1)
                self.assertLessEqual(x[1], y[0])
            # scrolled to the end: the last element is above the foot
            end = self.one(f"{PHONE} .bv-scroll", "(e.scrollTop = e.scrollHeight, [...e.children]"
                           ".filter((c) => c.getBoundingClientRect().height > 0).at(-1).getBoundingClientRect().bottom)")
            self.assertLessEqual(end, self.rect(f"{PHONE} .bv-foot")["y"] + 1)
            self.assertLessEqual(b.js("document.documentElement.scrollWidth"), 390)
            if name == "views":  # thumbnails of the options, whole
                th = self.q(f"{PHONE} .bv-opt .bv-th img", "((i, t) => [getComputedStyle(e).objectFit, e.naturalWidth,"
                            " i.left >= t.left - 0.5 && i.right <= t.right + 0.5 && i.top >= t.top - 0.5 && i.bottom <= t.bottom + 0.5])"
                            "(e.getBoundingClientRect(), e.parentElement.getBoundingClientRect())")
                self.assertEqual(th, [["contain", 320, True]] * 2)
            else:  # before above after
                pair = f"{PHONE} .bv-pair:not(.bv-proofs)"
                first, second = self.rect(f"{pair} > :nth-child(1)"), self.rect(f"{pair} > :nth-child(2)")
                self.assertAlmostEqual(first["x"], second["x"], delta=1)
                self.assertGreaterEqual(second["y"], first["b"])
        self.assertEqual(self.sent(), [])
        self.assertEqual(b.js("window.__errs"), [])

    def test_clair_et_sombre(self):
        names = ("views", "choice", "board", "result")
        self.start(*names)
        b = self.b
        self.load()
        for theme in ("light", "dark"):
            for device, size, scope, show in (("pc", (1600, 1000, False), PANE, self.pick),
                                              ("tel", (390, 844, True), PHONE, self.phone_open)):
                b.js(f"localStorage.setItem('maestro-theme', '{theme}')")
                self.load(*size)
                self.assertEqual(b.js("document.documentElement.getAttribute('data-theme')"), theme)
                if device == "tel":
                    b.wait("document.getElementById('ph-q').hidden === false", 20)
                for name in names:
                    show(name)
                    self.assertTrue(self.q(f"{scope} .bv .bv-opt", "1"), (theme, device, name))
                    if device == "pc":  # whole window in sight
                        b.js("fit(rectOf('ad'), 1, true)")
                        b.settle()
                    self.shot(f"vue-{name}-{device}-{'clair' if theme == 'light' else 'sombre'}.png")
                self.assertEqual(b.js("window.__errs"), [], (theme, device))

    def test_ancienne_taille(self):
        """Window size remembered from before the big view (1060 x 700): everything useful still in sight."""
        self.start("views")
        b = self.b
        self.load()
        self.pick("views")
        b.js("(() => { const e = document.querySelector(\"[data-obj='ad']\"); e.style.width = '1060px'; e.style.height = '700px'; fit(rectOf('ad'), 1, true); })()")
        b.settle()
        self.shot("vue-views-pc-1060.png")
        self.assertGreaterEqual(self.one(f"{PANE} .bv-opt", "e.offsetWidth"), 290)
        foot = self.rect(f"{PANE} .bv-foot")["y"]
        for sel in (".bv-zoom", ".bv-tab", ".bv-opt[data-k='C']"):
            self.assertLessEqual(self.rect(f"{PANE} {sel}")["b"], foot + 0.5, sel)


if __name__ == "__main__":
    unittest.main()
