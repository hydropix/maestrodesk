"""Decision cards (docs/decision-card.md). 1) dispatch/decision_card.py alone: kinds, corrections, defects, sizes; the same
questions read by the page (node); 2) web/cards.py on fake tasks and a fake registry: nothing private, dsig unchanged; 3) the
real server: `card` in /api/state and its pictures served. The lines of a report: tests/test_decision_lines.py.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_decision_card"""
import json
import os
import re
import struct
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

from tests.core_names import follow_parts

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(ROOT / "web"), str(ROOT / "dispatch")]
import lang_fr  # noqa: E402,F401
import decision_card as dc  # noqa: E402
import test_decision_page as page  # noqa: E402  (functions of app.js in node)

try:
    import core  # noqa: E402  (fcntl: Linux)
    follow_parts(core)
    import files  # noqa: E402
except ImportError:
    core = files = None


def codes(card, what="defects"):
    return {d["code"]: d["options"] for d in card[what]}


def lines(*rows):
    """(role, letters, path[, caption[, extra]]) -> files of build()."""
    res = []
    for n, (role, letters, path, *more) in enumerate(rows):
        res.append({"id": path, "ref": {"task": "t", "n": n}, "role": role, "letters": letters, "name": path, "ext": path.rpartition(".")[2],
                    "caption": more[0] if more else "", **(more[1] if len(more) > 1 else {})})
    return res


def card(options, *rows, **k):
    opts, ref = dc.options_of_text("Which one?\n" + "\n".join(options))
    return dc.build(opts, lines(*rows), ref=ref, **k)


AB = ("A : Red — warm (recommandé)", "B : Blue — cold")
ABC = AB + ("C : Green — calm",)


class Kinds(unittest.TestCase):
    def test_choice(self):
        c = card(AB)
        self.assertEqual((c["model"], c["recommended"], c["defects"], c["fixes"]), ("choice", "A", [], []))
        self.assertEqual(c["options"][0], {"key": "A", "label": "Red", "description": "warm", "mark": None, "views": []})

    def test_views(self):
        c = card(AB, ("option", "A", "a.png", "day"), ("option", "A", "a.mp4", "night"), ("option", "B", "b.mp4", "Night"), ("option", "B", "b.png", "day"),
                 ("file", "", "n.md", "notes"))
        self.assertEqual((c["model"], c["defects"]), ("views", []))
        self.assertEqual(c["options"][0]["views"], [{"task": "t", "n": 0, "kind": "image", "ext": "png", "caption": "day", "name": "a.png"},
                                                    {"task": "t", "n": 1, "kind": "video", "ext": "mp4", "caption": "night", "name": "a.mp4"}])
        self.assertEqual([a["name"] for a in c["annexes"]], ["n.md"])

    def test_board(self):
        c = card(ABC, ("board", "CAB", "p.png"))
        self.assertEqual((c["model"], c["boards"][0]["letters"], c["defects"]), ("board", ["C", "A", "B"], []))

    def test_result(self):
        c = card(AB, ("before", "", "x.png"), ("after", "", "y.png"))
        self.assertEqual((c["model"], c["before"]["name"], c["after"]["name"]), ("result", "x.png", "y.png"))
        c = card((), ("after", "", "y.png"))  # alone: a picture for the whole question
        self.assertEqual((c["model"], c["after"], c["proofs"][0]["side"], c["options"]), ("choice", None, "after", []))


class Fixes(unittest.TestCase):
    def test_repeated_letter(self):
        c = card(("A : A — Red — warm", "B : B · Blue — cold"))
        self.assertEqual([(o["key"], o["label"], o["description"]) for o in c["options"]], [("A", "Red", "warm"), ("B", "Blue", "cold")])
        self.assertEqual((codes(c, "fixes"), c["defects"]), ({"letter_removed": ["A", "B"]}, []))

    def test_written_letter_wins(self):
        opts = dc.options_of_registry([{"label": "B — Blue", "description": "cold"}, {"label": "A — Red", "description": "warm"}])
        c = dc.build(opts, lines(("option", "A", "red.png"), ("option", "B", "blue.png")), recommended="B")
        self.assertEqual([(o["key"], o["label"], o["views"][0]["name"]) for o in c["options"]], [("B", "Blue", "blue.png"), ("A", "Red", "red.png")])
        self.assertEqual((c["recommended"], codes(c, "fixes"), c["defects"]), ("B", {"relettered": ["B", "A"]}, []))

    def test_own_picture_follows_its_option(self):
        """Picture written on the option itself (registry): its place counts, not a letter."""
        opts = dc.options_of_registry([{"label": "B — Blue", "description": "cold"}, {"label": "A — Red", "description": "warm"}])
        own = [{**f, "own": True} for f in lines(("option", "A", "blue.png"), ("option", "B", "red.png"))]  # A, B: the places
        self.assertEqual([(o["key"], o["views"][0]["name"]) for o in dc.build(opts, own)["options"]], [("B", "blue.png"), ("A", "red.png")])

    def test_letters_to_check(self):
        c = card(("A : B — Red — warm", "B : B — Blue — cold"))
        self.assertEqual([(o["key"], o["label"], o["description"]) for o in c["options"]], [("A", "B — Red", "warm"), ("B", "Blue", "cold")])
        self.assertEqual(codes(c), {"letters": ["A"]})
        self.assertIn("vérifier : A", c["defects"][0]["message"])
        self.assertEqual(codes(card(("A : Red — warm", "B : A — Blue — cold")))["letters"], ["B"])

    def test_single_picture(self):
        c = card(ABC, ("option", "B", "b.png"))
        self.assertEqual((c["model"], c["defects"], codes(c, "fixes")), ("choice", [], {"single_picture": ["B"]}))
        self.assertEqual((c["proofs"][0]["name"], c["proofs"][0]["option"], [o["views"] for o in c["options"]]), ("b.png", "B", [[], [], []]))

    def test_same_picture(self):
        c = card(AB, ("option", "A", "x.png"), ("option", "B", "x.png"))
        self.assertEqual((c["model"], c["boards"][0]["letters"], len(c["boards"]), c["defects"]), ("board", ["A", "B"], 1, []))


class Defects(unittest.TestCase):
    def test_missing_picture(self):
        two = (("option", "A", "a.png"), ("option", "B", "b.png"))
        self.assertEqual(codes(card(ABC, *two)), {"no_picture": ["C"]})
        for mark, name in (("(non essayé)", "untried"), ("(not tried)", "untried"), ("(sans image)", "no_picture"), ("(no picture)", "no_picture")):
            c = card(AB + ("C : Green — calm " + mark,), *two)
            self.assertEqual((c["defects"], c["options"][2]["mark"], c["options"][2]["description"]), ([], name, "calm"), mark)

    def test_views_differ(self):
        self.assertEqual(codes(card(AB, ("option", "A", "a.png", "day"), ("option", "B", "b.png", "night"))), {"views_differ": ["A", "B"]})

    def test_board_letters(self):
        self.assertEqual(codes(card(ABC, ("board", "AB", "p.png"))), {"board_letters": ["C"]})
        self.assertEqual(codes(card(AB, ("board", "AAB", "p.png"))), {"board_letters": ["A"]})
        self.assertEqual(codes(card(ABC, ("board", "AB", "p.png"), ("board", "C", "q.png"))), {})

    def test_proportions(self):
        def size(w, h):
            return {"w": w, "h": h}
        def three(c):
            return codes(card(ABC, ("option", "A", "a.png", "", size(160, 90)), ("option", "B", "b.png", "", size(1920, 1080)), ("option", "C", "c.png", "", c)))
        self.assertEqual(three(size(100, 100)), {"proportions": ["C"]})
        self.assertEqual(three(size(164, 90)), {})  # 2.5 %
        self.assertEqual(three({}), {})  # not known: nothing said
        c = card(AB, ("before", "", "x.png", "", size(100, 100)), ("after", "", "y.png", "", size(200, 100)))
        self.assertIn("proportions", codes(c))
        # day and night of one option may differ, not the same view of two options
        views = [("option", k, k + v + ".png", v, size(*wh)) for k in "AB" for v, wh in (("wide", (200, 100)), ("tall", (100, 200)))]
        self.assertEqual(codes(card(AB, *views)), {})

    def test_the_others(self):
        self.assertEqual(codes(card(("A : Red", "B : Blue — cold"))), {"no_consequence": ["A"]})
        self.assertEqual(codes(card([f"{k} : {k * 3} — x" for k in "ABCDEF"])), {"too_many_options": []})
        self.assertEqual(codes(card(("A : Red — warm (recommandé)", "B : Blue — cold (recommended)"))), {"many_recommended": ["A", "B"]})
        self.assertEqual(codes(card(AB, *(("file", "", f"{n}.md", "x") for n in range(5)))), {"too_many_annexes": []})
        self.assertEqual(codes(card(AB, ("file", "", "a.md"))), {"no_caption": []})
        c = card(AB, ("option", "A", "a.png"), ("option", "B", "b.png", "", {"missing": True}))
        self.assertEqual((codes(c), c["options"][1]["views"][0]["missing"]), ({"missing_file": ["B"]}, True))
        self.assertIn("b.png", c["defects"][0]["message"])

    def test_nothing_lost(self):
        c = card(AB, *(("option", "A", f"{n}.png", str(n)) for n in range(4)), ("option", "D", "d.png", "x"), ("option", "B", "b.pdf", "x"), ("before", "", "u.png", "x"), ("before", "", "v.png", "x"))
        self.assertEqual([a["name"] for a in c["annexes"]], ["3.png", "d.png", "b.pdf", "v.png"])
        self.assertEqual(codes(c)["letters"], ["D"])
        self.assertEqual(len(c["proofs"]), 4)  # the three views of A, only option with pictures, and the lone "before"


class Registry(unittest.TestCase):
    """Item of the registry linked to a task: the Producer may have changed the options."""
    Q = "Which?\nA : Red — warm\nB : Blue — cold"
    FILES = (("option", "A", "red.png"), ("option", "B", "blue.png"))

    def build(self, labels, rows=FILES, own=(), **k):
        opts = dc.options_of_registry([{"label": x, "description": "d"} for x in labels])
        return dc.build(opts, [{**f, "own": True} for f in lines(*own)] + lines(*rows), question=self.Q, linked=True, **k)

    def test_views_follow_the_label(self):
        c = self.build(["blue", "Red."])
        self.assertEqual([(o["key"], o["views"][0]["name"]) for o in c["options"]], [("A", "blue.png"), ("B", "red.png")])
        self.assertEqual(c["defects"], [])

    def test_rewritten_options_get_no_picture(self):
        c = self.build(["Warm look", "Cold look"])
        self.assertEqual((c["model"], [a["option"] for a in c["annexes"]], codes(c)["unlinked"]), ("choice", ["A", "B"], ["A", "B"]))

    def test_labels_that_differ_by_a_sign(self):
        """Never a picture on another option without a word."""
        def names(q, labels):
            c = dc.build(dc.options_of_registry([{"label": x, "description": "d"} for x in labels]), lines(*self.FILES), question=q, linked=True)
            return [[v["name"] for v in o["views"]] for o in c["options"]], codes(c).get("unlinked")
        self.assertEqual(names("Which?\nA : +10 % — x\nB : -10 % — y", ["-10 %", "+10 %"]), ([["blue.png"], ["red.png"]], None))
        self.assertEqual(names("Which?\nA : C++ — x\nB : C# — y", ["C#", "C++"]), ([["blue.png"], ["red.png"]], None))
        self.assertEqual(names("Which?\nA : Same — x\nB : Same — y", ["Same", "Other"]), ([[], []], ["A", "B"]))
        self.assertEqual(names("Which?\nA : Red — x\nB : Blue — y", ["Red — x", "Red — z"]), ([[], []], ["A", "B"]))

    def test_consequence_in_the_label(self):
        c = self.build(["Blue — cold", "Red — warm"])
        self.assertEqual(([o["views"][0]["name"] for o in c["options"]], c["defects"]), (["blue.png", "red.png"], []))

    def test_missing_picture_named_by_its_option(self):
        opts = dc.options_of_registry([{"label": "Red", "description": "d"}, {"label": "Blue", "description": "d"}])
        f = {"id": "h:x.png", "ref": {"loop": "x", "i": 1}, "role": "option", "letters": "B", "own": True, "ext": "png", "missing": True}
        d = dc.build(opts, [f])["defects"]
        self.assertEqual((d[0]["code"], d[0]["options"]), ("missing_file", ["B"]))
        self.assertIn(": B.", d[0]["message"])

    def test_board_reordered(self):
        self.assertEqual(self.build(["Red", "Blue"], (("board", "AB", "p.png"),))["model"], "board")
        c = self.build(["Blue", "Red"], (("board", "AB", "p.png"),))
        self.assertEqual((c["model"], codes(c)["unlinked"]), ("choice", ["A", "B"]))

    def test_picture_of_the_registry_first(self):
        c = self.build(["Red", "Blue"], own=(("option", "A", "mine.png"),))
        self.assertEqual([[v["name"] for v in o["views"]] for o in c["options"]], [["mine.png"], ["blue.png"]])

    def test_recommended(self):
        for r in (1, "B", "b", "blue", "B — Blue"):
            opts = dc.options_of_registry([{"label": "A — Red"}, {"label": "B — Blue"}])
            self.assertEqual(dc.build(opts, [], recommended=r)["recommended"], "B", r)
        opts = dc.options_of_registry([{"label": "Red", "description": "x (recommandé)"}, {"label": "Blue", "description": "x"}])
        self.assertEqual(codes(dc.build(opts, [], recommended=1)), {"many_recommended": ["A", "B"]})


class Sizes(unittest.TestCase):
    def test_headers(self):
        jpeg = b"\xff\xd8\xff\xe0\x00\x04ab\xff\xc2\x00\x11\x08" + struct.pack(">HH", 90, 160) + b"\0" * 9
        for data in (b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II", 160, 90), b"GIF89a" + struct.pack("<HH", 160, 90), jpeg,
                     b"BM" + b"\0" * 16 + struct.pack("<ii", 160, -90),
                     b"RIFF\0\0\0\0WEBPVP8X" + b"\0" * 8 + (159).to_bytes(3, "little") + (89).to_bytes(3, "little"),
                     b"RIFF\0\0\0\0WEBPVP8L\0\0\0\0\x2f" + struct.pack("<I", 159 | 89 << 14),
                     b"RIFF\0\0\0\0WEBPVP8 " + b"\0" * 10 + struct.pack("<HH", 160, 90)):
            self.assertEqual(dc.picture_size(data), (160, 90), data[:16])
        for data in (b"", b"<svg/>", jpeg[:9], b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"):
            self.assertIsNone(dc.picture_size(data))


QUESTIONS = ["Which?\nA : Red — warm (recommandé)\nB : Blue — cold", "Which? A : Red / B : Blue", "Which? 1) Red 2) Blue", "1) Is it red? 2) Is it blue?",
             "Which?\n- **A** : Red\n- B) Blue - cold\nRecommandation : B, cheaper", "Which?\nA) Red\nB) Blue. Ma recommandation : B", "Which?\nB : Red\nA : Blue",
             "Go on ? Recommandation : oui", "Which?\nA : Red\ntext\nB : Blue", "Which? Je recommande B.\nA : Red\nB : Blue", "A : only one", "",
             "Which?\nA : A — Red — warm\nB : B · Blue\nC : À part",
             # written in another order: only when the letters are exactly A, B, C…
             "Which?\nB : Blue — cold (recommandé)\nA : Red — warm", "Which? B : Blue / A : Red", "B : Blue / A : Red", "Which?\nC : c\nA : a\n\nB : b", "Which?\nA : a\nC : c\nB : b",
             "Which?\nB : b\nC : c", "Which?\nB : b\nRecommandation : A\nA : a", "Which?\n2) two\n1) one", "2) Is it blue? 1) Is it red?", "Which?\nB : b\ntext\nA : a",
             "Which?\nA : a\nB : b\nA : again", "Which?\nB : b\nB : c\nA : a"]
# recommendation in English: (text, letter of the recommended option or None)
AB_EN = "\nA : Red\nB : Blue"
ENGLISH = [("Which?" + AB_EN + "\nRecommendation: B", "B"), ("Which?" + AB_EN + "\nMy recommendation: B, cheaper", "B"),
           ("Which?" + AB_EN + "\n**Recommendation:** B because it is cheaper", "B"), ("Which?" + AB_EN + "\nRecommendation: A because it is warm", "A"),
           ("Which? Recommendation: B." + AB_EN, "B"), ("Which? I recommend B." + AB_EN, "B"), ("Which? I'd recommend option B." + AB_EN, "B"),
           ("Which? My recommendation is B." + AB_EN, "B"), ("Which? Recommended: B" + AB_EN, "B"), ("Which?" + AB_EN + ". My recommendation: A", "A"),
           ("Which?" + AB_EN + ". I recommend B", "B"), ("Which?\nA : Red\nB : Blue (my recommendation)", "B"), ("Which?\nA : Red — my recommendation\nB : Blue", "A"),
           # "A" as a word, a number that counts
           ("Which?" + AB_EN + "\nRecommendation: A new layout, later", None), ("Which? I recommend 2 passes." + AB_EN, None),
           ("Which? The recommended A4 size is kept." + AB_EN, None), ("Which?" + AB_EN + "\nRecommendation: neither", None)]
QUESTIONS += [q for q, _ in ENGLISH]


class SameAsThePage(unittest.TestCase):
    @unittest.skipUnless(page.NODE, "node missing")
    def test_questions(self):
        got = page.node(f"for (const q of {json.dumps(QUESTIONS)}) out.push(parseQuestion(q).opts.map((o) => [o.key, o.label, o.desc, o.rec]))")
        for q, js in zip(QUESTIONS, got):
            opts, ref = dc.options_of_text(q)
            c = dc.build(opts, [], ref=ref)
            self.assertEqual([[o["key"], o["label"], o["description"], o["key"] == c["recommended"]] for o in c["options"]], js, q)

    def test_recommendation_in_english(self):
        for q, want in ENGLISH:
            opts, ref = dc.options_of_text(q)
            self.assertEqual([o["label"].split(" ")[0].rstrip(".") for o in opts], ["Red", "Blue"], q)
            self.assertEqual(dc.build(opts, [], ref=ref)["recommended"], want, q)

    def test_written_in_another_order(self):
        keys = lambda q: [k for k, _ in dc.parse_question(q)[0]]
        self.assertEqual(keys("Which?\nB : Blue\nA : Red"), ["B", "A"])  # the letters and the order of the text
        self.assertEqual(keys("B : Blue / A : Red"), ["B", "A"])
        self.assertEqual(keys("Which?\nC : c\nA : a\nB : b"), ["C", "A", "B"])
        for q in ("Which?\nB : b\nC : c", "Which?\nB : b\ntext\nA : a"):
            self.assertEqual(keys(q), [], q)
        self.assertEqual(dc.parse_question("Which?\nB : b\nB : c\nA : a")[0][0][0], "B")  # repeated letter: the first one stays in the text

    @unittest.skipUnless(page.NODE, "node missing")
    def test_page_follows_the_card(self):
        """The answer carries the letter written by the author, and the picture keeps its place (i)."""
        opts = dc.options_of_registry([{"label": "B — Blue"}, {"label": "A — Red (not tried)"}])
        c = dc.build(opts, [], recommended=0)
        item = {"question": "Which?", "options": [{"label": "B — Blue", "has_image": True}, {"label": "A — Red (not tried)"}], "recommended": 0}
        code = "const i18n = { t: (k) => k };\n" + page.PARSE + "\n" + page.fn("cardOpts")
        got = page.node(f"const o = loopOptions({json.dumps(item)}).opts; out.push(cardOpts({json.dumps(c)}, o).map((x) => [ansOf(x), x.i, x.img, x.rec, x.mark]), cardOpts(null, o).length, cardOpts({{ options: [] }}, o).length)", code)
        self.assertEqual(got, [[["B — Blue", 0, True, True, ""], ["A — Red", 1, False, False, "untried"]], 2, 2])


class Texts(unittest.TestCase):
    def test_every_code_has_its_text(self):
        src = (ROOT / "dispatch" / "decision_card.py").read_text(encoding="utf-8")
        used = set(re.findall(r'defects\.append\(\("(\w+)"', src))
        self.assertEqual(used, set(dc.TEXTS))
        for lg in ("fr", "en"):
            cat = json.loads((ROOT / "i18n" / f"{lg}.json").read_text(encoding="utf-8"))
            self.assertEqual(used, {k[5:] for k in cat if k.startswith("card.")}, lg)


@unittest.skipUnless(files, "not Linux")
class Desk(unittest.TestCase):
    """web/cards.py with the real dispatch readers on a fake home."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.tmp.name)
        import cards
        import open_loops
        cls.core, cls.loops, cls.cards = core, open_loops, cards
        cls.old = (core.TASKS, open_loops.PATH, core.load_config)
        core.TASKS = cls.home / "tasks"
        open_loops.PATH = cls.home / "open-loops.json"
        core.load_config = lambda: {"machines": {"host": {"transport": "local"}, "pc": {"host": "pc", "shell": "cmd"}}, "projects": {}}

    @classmethod
    def tearDownClass(cls):
        cls.core.TASKS, cls.loops.PATH, cls.core.load_config = cls.old
        cls.tmp.cleanup()

    def png(self, name, w=16, h=9):
        p = self.home / "out" / name
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II", w, h))
        return p

    def task(self, tid, text, machine="host", **meta):
        d = self.core.TASKS / tid
        d.mkdir(parents=True, exist_ok=True)
        (d / "meta.json").write_text(json.dumps({"task_id": tid, "machine": machine, "project": "site", **meta}), encoding="utf-8")
        (d / "out.json").write_text(json.dumps({"type": "result", "result": text}) + "\n", encoding="utf-8")
        return {"id": tid, "state": "needs_input", "answered": False, "question": self.core.question_of(text)}

    def registry(self, *items):
        self.loops.PATH.write_text(json.dumps({"items": [{"status": "open", "question": "Which?", **i} for i in items]}), encoding="utf-8")
        return self.loops.open_items(path=self.loops.PATH)

    def run_cards(self, loops=(), tasks=()):
        c = self.cards.Cards(self.core, files.Cache(self.home / "files"))
        c.annotate(loops, tasks)
        return c

    def test_task_on_the_host(self):
        a, b = self.png("a.png"), self.png("b.png", 9, 16)
        row = self.task("1228-100000-aaaa", f"Done.\nQUESTION: Which?\nA : Red — warm\nB : Blue — cold\nC : Green — calm\nFILE A: {a}\nFILE B: {b}\nFILE C: {self.home}/out/gone.png")
        before = dict(row)
        self.run_cards(tasks=[row])
        self.assertEqual({k: v for k, v in row.items() if k != "card"}, before)
        self.assertEqual(row["card"]["model"], "views")
        self.assertEqual(codes(row["card"]), {"proportions": ["A", "B"], "missing_file": ["C"]})
        self.assertEqual(row["card"]["options"][0]["views"], [{"task": row["id"], "n": 0, "kind": "image", "ext": "png", "caption": "", "name": "a.png", "w": 16, "h": 9}])

    def test_task_on_a_pc(self):
        """Nothing asked to the PC: what dispatch checked, and the copies already there."""
        text = "QUESTION: Which?\nA : Red — warm\nB : Blue — cold\nFILE A: out\\a.png\nFILE B: C:\\b.png"
        row = self.task("1228-100000-bbbb", text, "pc", file_check={"fixed": {"out\\a.png": "C:\\p\\out\\a.png"}, "bad": [["C:\\b.png", "missing"]]})
        c = self.run_cards(tasks=[row])
        va, vb = (o["views"][0] for o in row["card"]["options"])
        self.assertEqual((va["n"], va.get("w"), va.get("missing"), vb["missing"]), (1, None, None, True))
        dest = c.cache.dest(row["id"], 1, {"name": "a.png"})
        dest.parent.mkdir(parents=True)
        dest.write_bytes(self.png("c.png", 32, 9).read_bytes())
        c.annotate([], [row])
        self.assertEqual(row["card"]["options"][0]["views"][0]["w"], 32)

    def test_registry(self):
        import answered
        a = self.png("a.png")
        (self.home / "files" / "site").mkdir(parents=True, exist_ok=True)
        (self.home / "files" / "site" / "secret-name.png").write_bytes(a.read_bytes())
        self.task("1228-100000-cccc", f"QUESTION: Which?\nA : Red — warm\nB : Blue — cold\nFILE B: {a}")
        rows = self.registry({"id": "x", "task_id": "1228-100000-cccc", "options": [{"label": "A — Red", "description": "warm", "image": "h:site/secret-name.png"},
                                                                                   {"label": "B — Blue", "description": "cold"}], "recommended": "B"},
                             {"id": "y", "question": "Which?\nA : Red — warm\nB : Blue — cold", "recommendation": "B, cheaper"},
                             {"id": "z", "options": [{"label": "Red", "description": "d", "image": "h:site/none.png"}, {"label": "Blue", "description": "d", "image": "C:\\x.png"}]},
                             {"id": "todo", "kind": "action"})
        sig = [answered.loop_sig(r) for r in rows]
        self.run_cards(loops=rows)
        by = {r["id"]: r for r in rows}
        x = by["x"]["card"]
        self.assertEqual((x["model"], x["recommended"], x["defects"], [o["label"] for o in x["options"]]), ("views", "B", [], ["Red", "Blue"]))
        self.assertEqual(x["options"][0]["views"], [{"loop": "x", "i": 0, "kind": "image", "ext": "png", "caption": "", "w": 16, "h": 9}])
        self.assertEqual(x["options"][1]["views"][0]["task"], "1228-100000-cccc")
        self.assertNotIn("secret-name", json.dumps(rows))  # a path of the registry never reaches the browser
        self.assertEqual(by["y"]["card"]["recommended"], "B")
        self.assertEqual(codes(by["z"]["card"]), {"missing_file": ["A", "B"]})
        self.assertNotIn("card", by["todo"])
        self.assertEqual([answered.loop_sig(r) for r in rows], sig)  # answered marks stay valid

    def test_never_breaks_the_desk(self):
        rows = [{"id": "gone", "state": "needs_input", "question": "Which?\nA : Red — x\nB : Blue — y"}, {"id": None, "state": "needs_input", "question": 3},
                {"id": "x", "state": "needs_input", "answered": True}, {"id": "y", "state": "done"}]
        with self.assertLogs("maestro.cards"):
            self.run_cards(tasks=rows)
        self.assertEqual((rows[0]["card"]["model"], rows[1]["card"], "card" in rows[2], "card" in rows[3]), ("choice", None, False, False))


class Server(unittest.TestCase):
    """app.py on a free port, fake home (tools of test_decisions)."""

    @classmethod
    def setUpClass(cls):
        import test_decision_visuels as tv
        import test_decisions as td
        import test_layout as tl
        if not core or not tl.VENV_PY.exists():
            raise unittest.SkipTest("dispatch venv missing")
        cls.srv = s = td.Server()
        tv.setup_home(s)
        out = Path(s.tmp.name) / "pc"
        cls.tid = td.make_task(s.home, 3, f"Done.\n\nQUESTION: Which?\nA : Red — warm\nB : Blue — cold\nFICHIER A: {out / 'a.png'} | day\nFICHIER B: {out / 'b.png'} | day")
        s.set_loops([td.loop("colour", "Which?", options=[{"label": "B — Blue"}, {"label": "A — Red"}], recommended=0)])
        s.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def get(self, path):
        with urllib.request.urlopen(self.srv.base + path, timeout=15) as r:
            return r.headers, r.read()

    def test_state(self):
        st = json.loads(self.get("/api/state")[1])
        task = next(t for t in st["tasks"] if t["id"] == self.tid)
        self.assertEqual((task["card"]["model"], task["card"]["defects"]), ("views", []))
        for o in task["card"]["options"]:
            v = o["views"][0]
            head, body = self.get(f"/api/file?task={v['task']}&n={v['n']}")
            self.assertEqual((head["Content-Type"], v["caption"], v["w"]), ("image/png", "day", 1))
            self.assertTrue(body.startswith(b"\x89PNG"))
        c = st["open_loops"][0]["card"]
        self.assertEqual(([o["key"] for o in c["options"]], c["recommended"]), (["B", "A"], "B"))


if __name__ == "__main__":
    unittest.main()
