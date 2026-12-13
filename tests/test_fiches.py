"""Card identity: a document delivered several times (same path, or same name in the
follow-up of a task) = a single card with a canonical key (first delivery), with its versions; a card in a single
place; migration of the boxes and the layout (duplicates merged, backup before). Then in headless
Chromium: a single window for two deliveries, version choice, "Déjà dans <box>", preview of a filed card,
earlier layout and boxes re-read without duplicate.
Report of the Director of 2026-12-08: "plastic-chine-pilote-cloud.md" twice in a box and twice
open (delivered by task f297, then by its follow-up 44a9 in outputs\\ and in Documents\\).
Run: python3 -m unittest tests.test_fiches"""
import json
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "web"))
import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402
import test_boites as tb  # noqa: E402
import boxes as B  # noqa: E402
import fiches as F  # noqa: E402
import layout as L  # noqa: E402

A, B1, C, D, E = "1208-100000-aaaa", "1208-110000-bbbb", "1208-120000-cccc", "1208-130000-dddd", "1208-140000-eeee"


def mk_task(root, tid, started, result, parent=None, machine="labo", project="alpha"):
    d = Path(root) / tid
    d.mkdir(parents=True)
    meta = {"task_id": tid, "project": project, "machine": machine, "started": started, "prompt_preview": tid, "seen": True}
    if parent:
        meta["parent"] = parent
    (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (d / "prompt.txt").write_text(f"# Tâche {tid[-4:]}\n\nDétail.", encoding="utf-8")
    (d / "out.json").write_text(json.dumps({"type": "result", "result": result, "is_error": False}), encoding="utf-8")
    (d / "exit").write_text("0")
    return d


def read_meta(d):
    return json.loads((d / "meta.json").read_text())


def read_output(d):
    return json.loads((d / "out.json").read_text())


def scenario(root, out):
    """A delivers x.md; B (follow-up of A) redoes it in outputs\\B and copies it into Documents; C (other task) cites
        the copy
    from Documents; D (no link) delivers its own x.md; A also delivers notes.md (distinct document)."""
    o = Path(out)
    mk_task(root, A, "2026-12-08 10:00:00", f"FICHIER: {o / 'A' / 'x.md'}\nFICHIER: {o / 'A' / 'notes.md'}")
    mk_task(root, B1, "2026-12-08 11:00:00", f"FICHIER: {o / 'B' / 'x.md'}\nFICHIER: {o / 'Documents' / 'x.md'}", parent=A)
    mk_task(root, C, "2026-12-08 12:00:00", f"Voir la copie.\nFICHIER: {o / 'Documents' / 'x.md'}")
    mk_task(root, D, "2026-12-08 13:00:00", f"FICHIER: {o / 'D' / 'x.md'}")


class TestDocs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="fiches-")
        self.root = Path(self.tmp.name) / "tasks"
        self.root.mkdir()
        scenario(self.root, "/srv/out")
        self.docs = F.Docs(self.root, read_meta, read_output, every=0)

    def tearDown(self):
        self.tmp.cleanup()

    def test_meme_document_une_seule_cle(self):
        c = self.docs.canon
        self.assertEqual([c(f"f:{A}:0"), c(f"f:{B1}:0"), c(f"f:{B1}:1"), c(f"f:{C}:0")], [f"f:{A}:0"] * 4)
        self.assertEqual(c(f"f:{A}:1"), f"f:{A}:1")   # notes.md: other document
        self.assertEqual(c(f"f:{D}:0"), f"f:{D}:0")   # same name, other lineage, other path: other document
        self.assertEqual(c("r:" + A), "r:" + A)       # not a document: unchanged
        self.assertEqual(c(f"f:{A}:9"), f"f:{A}:9")   # unknown: unchanged
        vs = self.docs.versions(f"f:{A}:0")
        self.assertEqual([(v["task"], v["n"]) for v in vs], [(A, 0), (B1, 0), (B1, 1), (C, 0)])
        self.assertEqual(self.docs.kept_keys(f"f:{B1}:1"), [f"f:{A}:0", f"f:{B1}:0", f"f:{B1}:1", f"f:{C}:0"])
        ann = self.docs.annotate(B1, [{"n": 0, "path": "/srv/out/B/x.md"}, {"n": 1, "path": "/srv/out/Documents/x.md"}])
        self.assertEqual({a["doc"] for a in ann}, {f"f:{A}:0"})
        self.assertEqual(len(ann[0]["vers"]), 4)
        self.assertNotIn("vers", self.docs.annotate(D, [{"n": 0, "path": "/srv/out/D/x.md"}])[0])

    def test_cle_stable_quand_une_version_arrive(self):
        """Key fixed at creation: a new delivery (follow-up of B, filed by date) does not change it."""
        before = dict(self.docs.doc_of)
        gen = self.docs.gen
        mk_task(self.root, E, "2026-12-08 14:00:00", "FICHIER: /srv/out/E/x.md", parent=B1)
        self.docs.refresh(force=True)
        self.assertEqual(self.docs.canon(f"f:{E}:0"), f"f:{A}:0")
        self.assertTrue(all(self.docs.doc_of[k] == v for k, v in before.items()))
        self.assertGreater(self.docs.gen, gen)
        self.assertEqual(self.docs.versions(f"f:{A}:0")[-1]["task"], E)

    def test_fix_boxes(self):
        c = self.docs.canon
        hdr = lambda t, n: {"k": "file", "f": {"task": t, "n": n, "name": "x.md"}}  # noqa: E731
        data = {"boxes": [
            {"id": "plastic", "items": [{"key": f"f:{B1}:1", "o": 0, "it": hdr(B1, 1), "at": "2026-12-08T15:25:04+00:00"},
                                        {"key": f"f:{A}:0", "o": 1, "it": hdr(A, 0), "at": "2026-12-08T15:25:17+00:00"},
                                        {"key": "r:" + A, "o": 2, "it": {"k": "report", "id": A}, "at": "2026-12-08T15:00:00+00:00"}]},
            {"id": "autre", "items": [{"key": f"f:{C}:0", "o": 0, "it": hdr(C, 0), "at": "2026-12-08T16:00:00+00:00"},
                                      {"key": "r:" + A, "o": 1, "it": {"k": "report", "id": A}, "at": "2026-12-08T14:00:00+00:00"}]}]}
        n = F.fix_boxes(data, c)
        self.assertGreater(n, 0)
        keys = {b["id"]: [x["key"] for x in b["items"]] for b in data["boxes"]}
        # x.md: a single card, in the box where it was last filed; r:A: last filed in plastic
        self.assertEqual(keys, {"plastic": ["r:" + A], "autre": [f"f:{A}:0"]})
        self.assertEqual(data["boxes"][1]["items"][0]["it"]["f"]["doc"], f"f:{A}:0")
        self.assertEqual(F.fix_boxes(data, c), 0)  # idempotent

    def test_fix_layout(self):
        c = self.docs.canon
        lay = {"pos": {f"f:{A}:0": [0, 0], f"f:{B1}:1": [100, 0], "console": [5, 5]},
               "order": ["console", f"f:{A}:0", f"f:{B1}:1"],
               "wins": {f"f:{A}:0": {"task": A, "n": 0, "name": "x.md"}, f"f:{B1}:1": {"task": B1, "n": 1, "name": "x.md"},
                        f"f:{D}:0": {"task": D, "n": 0, "name": "x.md"},
                        "box": {"type": "box", "items": [{"k": "file", "f": {"task": C, "n": 0}}, {"k": "file", "f": {"task": B1, "n": 0}},
                                                         {"k": "file", "f": {"task": A, "n": 1}}, {"k": "file", "f": {"task": A, "n": 1}},
                                                         {"k": "report", "id": A}]}}}
        self.assertGreater(F.fix_layout(lay, c), 0)
        w = lay["wins"]
        self.assertEqual(sorted(k for k in w if k.startswith("f:")), [f"f:{A}:0", f"f:{D}:0"])
        self.assertEqual(w[f"f:{A}:0"]["doc"], f"f:{A}:0")
        self.assertEqual(lay["order"], ["console", f"f:{A}:0"])
        self.assertEqual(set(lay["pos"]), {"console", f"f:{A}:0"})
        # automatic box: x.md already open -> removed; notes.md only once; report kept
        self.assertEqual([F.item_key(it) for it in w["box"]["items"]], [f"f:{A}:1", "r:" + A])
        self.assertEqual(F.fix_layout(lay, c), 0)


class TestStores(unittest.TestCase):
    """Migration on load (.avant-identite backup) and keys of a tab left on the old code."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="fiches-st-")
        t = Path(self.tmp.name)
        (t / "tasks").mkdir()
        scenario(t / "tasks", "/srv/out")
        self.docs = F.Docs(t / "tasks", read_meta, read_output, every=0)
        self.web = t / "web"
        self.web.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_boites(self):
        path = self.web / "boxes.json"
        legacy = {"version": 1, "rev": 36, "at": "x", "dead": [], "boxes": [{"id": "plastic", "name": "Plastic Chine", "x": 0, "y": 0, "at": "x", "items": [
            {"key": f"f:{B1}:1", "o": -1, "it": {"k": "file", "f": {"task": B1, "n": 1}}, "at": "2026-12-08T15:25:04+00:00"},
            {"key": f"f:{A}:0", "o": 0, "it": {"k": "file", "f": {"task": A, "n": 0}}, "at": "2026-12-08T15:25:17+00:00"}]}]}
        path.write_text(json.dumps(legacy))
        s = B.Store([path], canon=self.docs.canon, fix=lambda d: F.fix_boxes(d, self.docs.canon))
        r = s.get()
        self.assertEqual(r["rev"], 37)
        self.assertEqual([x["key"] for x in r["boxes"][0]["items"]], [f"f:{A}:0"])
        self.assertEqual(json.loads((self.web / "boxes.json.avant-identite").read_text()), legacy)  # backup before
        self.assertEqual(json.loads(path.read_text())["rev"], 37)
        # tab left on the old code: files another delivery of the same document -> no new card
        r = s.change([tb.put("plastic", f"f:{C}:0", 5, {"k": "file", "f": {"task": C, "n": 0}})])
        self.assertEqual([(x["key"], x["o"]) for x in r["boxes"][0]["items"]], [(f"f:{A}:0", 5)])
        self.assertEqual(r["boxes"][0]["items"][0]["it"]["f"]["doc"], f"f:{A}:0")
        r = s.change([{"op": "out", "id": "plastic", "key": f"f:{B1}:0"}])  # taken out by another delivery: taken out
        self.assertEqual(r["boxes"][0]["items"], [])
        # re-read by another process: nothing left to migrate, backup not rewritten
        B.Store([path], canon=self.docs.canon, fix=lambda d: F.fix_boxes(d, self.docs.canon)).get()
        self.assertEqual(json.loads((self.web / "boxes.json.avant-identite").read_text()), legacy)

    def test_disposition(self):
        path = self.web / "layout.json"
        lay = {"wins": {f"f:{A}:0": {"task": A, "n": 0}, f"f:{B1}:1": {"task": B1, "n": 1}}, "order": [f"f:{A}:0", f"f:{B1}:1"], "pos": {}}
        legacy = {"version": 1, "layouts": {"desktop": {"at": "2026-12-08T15:27:04+00:00", "layout": lay}}}
        path.write_text(json.dumps(legacy))
        s = L.Store([path], fix=lambda x: F.fix_layout(x, self.docs.canon))
        self.assertGreater(s.migrate(), 0)
        self.assertEqual(json.loads((self.web / "layout.json.avant-identite").read_text()), legacy)
        got = s.get("desktop")["layout"]
        self.assertEqual(list(got["wins"]), [f"f:{A}:0"])  # foreground (B1:1) kept under the canonical key
        self.assertEqual(got["wins"][f"f:{A}:0"]["n"], 1)
        self.assertEqual(s.migrate(), 0)
        # write from a tab left on the old code: reshaped
        s.put("desktop", {"wins": {f"f:{C}:0": {"task": C, "n": 0}}, "order": [f"f:{C}:0"]})
        self.assertEqual(list(json.loads(path.read_text())["layouts"]["desktop"]["layout"]["wins"]), [f"f:{A}:0"])


class Fixture:
    """Test app.py: the lineage A -> B1 delivers the same document three times (local files, local machine)."""
    def __init__(self, before=None):
        self.s = td.Server()
        home, self.out = self.s.home, Path(self.s.tmp.name) / "outputs"
        for sub in ("A", "B", "Documents", "D"):
            (self.out / sub).mkdir(parents=True)
        (self.out / "A" / "x.md").write_text("# Plan pilote\n\nversion A", encoding="utf-8")
        (self.out / "A" / "notes.md").write_text("# Notes\n\nautre document", encoding="utf-8")
        (self.out / "B" / "x.md").write_text("# Plan pilote\n\nversion B", encoding="utf-8")
        (self.out / "Documents" / "x.md").write_text("# Plan pilote\n\nversion B (copie)", encoding="utf-8")
        (self.out / "D" / "x.md").write_text("# Autre x\n\nsans lien", encoding="utf-8")
        (home / "tasks").mkdir(parents=True)
        (home / "config.json").write_text(json.dumps({
            "machines": {"labo": {"host": "local", "shell": "posix", "claude": "true", "transport": "local", "place": "Labo"}},
            "projects": {"alpha": {"machine": "labo", "path": str(home), "notes": "", "permission_mode": "auto"}}}), encoding="utf-8")
        now = time.time()
        stamp = lambda h: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - h * 600))  # noqa: E731
        o = self.out
        mk_task(home / "tasks", A, stamp(4), f"Fait.\n\nFICHIER: {o / 'A' / 'x.md'}\nFICHIER: {o / 'A' / 'notes.md'}")
        mk_task(home / "tasks", B1, stamp(3), f"Fait.\n\nFICHIER: {o / 'B' / 'x.md'}\nFICHIER: {o / 'Documents' / 'x.md'}", parent=A)
        mk_task(home / "tasks", D, stamp(2), f"Fait.\n\nFICHIER: {o / 'D' / 'x.md'}")
        if before:
            before(self)

    def start(self):
        self.s.start()
        return self


def http(base, path, ops=None):
    return tb.http(base, path, ops)


class TestRoutes(unittest.TestCase):
    def test_etat_et_boites(self):
        f = Fixture().start()
        try:
            st = http(f.s.base, "/api/state")
            files = {t["id"]: t["files"] for t in st["tasks"]}
            self.assertEqual([x["doc"] for x in files[B1]], [f"f:{A}:0"] * 2)
            self.assertEqual([x["doc"] for x in files[A]], [f"f:{A}:0", f"f:{A}:1"])
            self.assertEqual([(v["task"], v["n"]) for v in files[A][0]["vers"]], [(A, 0), (B1, 0), (B1, 1)])
            self.assertNotIn("vers", files[A][1])
            self.assertEqual(files[D][0]["doc"], f"f:{D}:0")
            # file two deliveries of the same document: a single card
            http(f.s.base, "/api/boxes", [{"op": "new", "id": "p", "name": "P", "x": 0, "y": 0}])
            r = http(f.s.base, "/api/boxes", [tb.put("p", f"f:{B1}:1", 0, {"k": "file", "f": {"task": B1, "n": 1, "name": "x.md"}}),
                                              tb.put("p", f"f:{A}:0", 1, {"k": "file", "f": {"task": A, "n": 0, "name": "x.md"}})])
            self.assertEqual([x["key"] for x in r["boxes"][0]["items"]], [f"f:{A}:0"])
            # copy kept: all versions (re-read even if the PC is off when a version arrives)
            keep = Path(f.s.layout).parent / "boxfiles" / "t"
            end = time.time() + 10
            while time.time() < end and len([p for p in keep.rglob("*") if p.is_file()]) < 3:
                time.sleep(0.2)
            self.assertEqual(sorted(p.parent.name + "/" + p.name.split("-")[0] for p in keep.rglob("*") if p.is_file()),
                             sorted([f"{A}/0", f"{B1}/0", f"{B1}/1"]))
            end = time.time() + 5
            while time.time() < end and not http(f.s.base, "/api/boxes")["boxes"][0]["items"][0].get("kept"):
                time.sleep(0.2)
            self.assertTrue(http(f.s.base, "/api/boxes")["boxes"][0]["items"][0]["kept"])
        finally:
            f.s.close()

    def test_migration_au_demarrage(self):
        """Director's state at 2026-12-08: the same document twice in a box and twice open."""
        def before(fx):
            web = Path(fx.s.layout).parent
            web.mkdir(parents=True, exist_ok=True)
            (web / "boxes.json").write_text(json.dumps({"version": 1, "rev": 36, "at": "x", "dead": [], "boxes": [
                {"id": "plastic", "name": "Plastic Chine", "x": 0, "y": 1400, "at": "x", "items": [
                    {"key": f"f:{B1}:1", "o": -1, "it": {"k": "file", "f": {"task": B1, "n": 1, "name": "x.md", "ext": "md"}}, "at": "2026-12-08T15:25:04+00:00"},
                    {"key": f"f:{A}:0", "o": 0, "it": {"k": "file", "f": {"task": A, "n": 0, "name": "x.md", "ext": "md"}}, "at": "2026-12-08T15:25:17+00:00"}]}]}))
            wins = {f"f:{A}:0": {"task": A, "n": 0, "name": "x.md", "ext": "md", "kind": "other", "machine": "labo", "w": 600, "h": 400},
                    f"f:{B1}:0": {"task": B1, "n": 0, "name": "x.md", "ext": "md", "kind": "other", "machine": "labo", "w": 600, "h": 400}}
            (web / "layout.json").write_text(json.dumps({"version": 1, "layouts": {"desktop": {"at": "2026-12-08T15:27:04+00:00", "layout": {
                "pos": {f"f:{A}:0": [0, 0], f"f:{B1}:0": [700, 0]}, "order": [f"f:{A}:0", f"f:{B1}:0"], "wins": wins, "view": {"x": 0, "y": 0, "z": 1}}}}}))
        f = Fixture(before).start()
        try:
            web = Path(f.s.layout).parent
            self.assertTrue((web / "layout.json.avant-identite").exists())
            lay = f.s.layout_of()
            self.assertEqual([k for k in lay["wins"] if k.startswith("f:")], [f"f:{A}:0"])
            b = http(f.s.base, "/api/boxes")["boxes"][0]
            self.assertEqual([x["key"] for x in b["items"]], [f"f:{A}:0"])
            self.assertTrue((web / "boxes.json.avant-identite").exists())
        finally:
            f.s.close()


def wid_count(b):
    return b.js("[...objs.keys()].filter((k) => k.startsWith('f:')).length")


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestNavigateur(unittest.TestCase):
    def setUp(self):
        self.profs, self.brs = [], []

    def tearDown(self):
        for b in self.brs:
            b.close()
        for p in self.profs:
            p.cleanup()

    def browser(self, base):
        p = tempfile.TemporaryDirectory(prefix="fiches-cdp-")
        b = tl.Cdp(p.name)
        self.profs.append(p)
        self.brs.append(b)
        b.page("Page.enable")
        b.page("Page.addScriptToEvaluateOnNewDocument", source="window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")
        b.screen(1600, 1000, False)
        b.goto(base + "/")
        b.wait("typeof MaestroLayout === 'object' && document.getElementById('net-led').className.includes('led-t') && mbLoaded", 20)
        return b

    def open_att(self, b, tid, n):
        b.js(f"(() => {{ const t = D.tasks.find((x) => x.id === '{tid}'); openWin({{ ...t.files[{n}], task: '{tid}', machine: t.machine }}, false, false, true); }})()")  # like a click on the attachment

    def test_une_fiche_un_endroit(self):
        f = Fixture().start()
        try:
            http(f.s.base, "/api/boxes", [{"op": "new", "id": "plastic", "name": "Plastic Chine", "x": 0, "y": 1400}])
            b = self.browser(f.s.base)
            doc = f"f:{A}:0"
            # 1. Three deliveries of the same document: a single window, the most recent version, version choice
            self.open_att(b, A, 0)
            b.wait(f"objs.has('{doc}') && !!objs.get('{doc}').querySelector('.win-md')", 10)
            self.open_att(b, B1, 1)
            self.open_att(b, B1, 0)
            time.sleep(0.5)
            self.assertEqual(wid_count(b), 1)
            # last version clicked = the most recent (B1:1); A:0 clicked first = pinned then released
            b.wait(f"objs.get('{doc}').querySelector('.win-md')?.textContent.includes('version B')", 10)
            self.assertEqual(b.js(f"objs.get('{doc}').querySelectorAll('.win-ver option').length"), 3)
            b.js(f"(() => {{ const s = objs.get('{doc}').querySelector('.win-ver'); s.value = '{A}:0'; s.dispatchEvent(new Event('change')); }})()")
            b.wait(f"objs.get('{doc}').querySelector('.win-md')?.textContent.includes('version A')", 10)
            self.assertEqual(b.js(f"wins['{doc}'].v"), f"{A}:0")
            self.assertEqual(wid_count(b), 1)
            # 2. Filed; reopened by another delivery: preview; put back: closed; duplicate: refused, discreet return
            b.js("fit(bounds(), 1, true)")
            tb.TestBoitesNavigateur.drag_win(self, b, doc, "[data-obj='bx:plastic']")
            b.wait(f"!objs.has('{doc}') && mbSrv.boxes[0].items.length === 1", 10)
            self.assertEqual(http(f.s.base, "/api/boxes")["boxes"][0]["items"][0]["key"], doc)
            self.open_att(b, B1, 0)  # opened from B1's report: the same card, as a preview, left in the box
            b.wait(f"objs.has('{doc}') && peekId === '{doc}' && objs.get('{doc}').classList.contains('peek')", 5)
            b.wait(f"!!objs.get('bx:plastic').querySelector('.fcard.is-peek[data-box=\"{doc}\"]')", 5)
            tb.TestBoitesNavigateur.drag_win(self, b, doc, "[data-obj='bx:plastic']")  # put back in its box: closed, nothing added
            b.wait(f"!objs.has('{doc}') && peekId === null", 5)
            time.sleep(1)
            self.assertEqual([x["key"] for x in http(f.s.base, "/api/boxes")["boxes"][0]["items"]], [doc])
            self.assertFalse(b.js(f"!!objs.get('bx:plastic').querySelector('.fcard.is-peek')"))  # window closed: mark removed
            b.js(f"boxDup('bx:plastic', '{doc}')")  # same card again on its box (window placed): discreet return
            self.assertIn("Déjà dans « Plastic Chine »", b.js("document.getElementById('toast').textContent"))
            self.assertTrue(b.js(f"!!objs.get('bx:plastic').querySelector('.fcard.dup[data-box=\"{doc}\"]')"))
            # 3. Another document of the same name (other task, no link) stays another card
            self.open_att(b, D, 0)
            b.wait(f"objs.has('f:{D}:0')", 5)
            self.assertFalse(b.js(f"!!objs.get('f:{D}:0').querySelector('.win-ver')"))
            self.assertEqual(b.js("window.__errs"), [])
        finally:
            f.s.close()

    def test_migration_rechargee(self):
        """Earlier layout and box (the same document twice): one window, one card, after loading."""
        def before(fx):
            web = Path(fx.s.layout).parent
            web.mkdir(parents=True, exist_ok=True)
            (web / "boxes.json").write_text(json.dumps({"version": 1, "rev": 3, "at": "x", "dead": [], "boxes": [
                {"id": "plastic", "name": "Plastic Chine", "x": 0, "y": 1400, "at": "x", "items": [
                    {"key": f"f:{B1}:1", "o": -1, "it": {"k": "file", "f": {"task": B1, "n": 1, "name": "x.md", "ext": "md", "machine": "labo"}, "t": "x.md"}, "at": "2026-12-08T15:25:04+00:00"},
                    {"key": f"f:{A}:0", "o": 0, "it": {"k": "file", "f": {"task": A, "n": 0, "name": "x.md", "ext": "md", "machine": "labo"}, "t": "x.md"}, "at": "2026-12-08T15:25:17+00:00"}]}]}))
            w = {"name": "x.md", "ext": "md", "kind": "other", "machine": "labo", "w": 600, "h": 400}
            (web / "layout.json").write_text(json.dumps({"version": 1, "layouts": {"desktop": {"at": "2026-12-08T15:27:04+00:00", "layout": {
                "pos": {f"f:{D}:0": [0, 0], f"f:{B1}:0": [700, 0], f"f:{A}:1": [1400, 0]}, "order": [f"f:{D}:0", f"f:{A}:1", f"f:{B1}:0"],
                "wins": {f"f:{D}:0": {**w, "task": D, "n": 0}, f"f:{B1}:0": {**w, "task": B1, "n": 0}, f"f:{A}:1": {**w, "name": "notes.md", "task": A, "n": 1}},
                "view": {"x": 0, "y": 0, "z": 1}}}}}))
        f = Fixture(before).start()
        try:
            b = self.browser(f.s.base)
            doc = f"f:{A}:0"
            b.wait(f"mbView.length === 1 && !objs.has('{doc}') && !objs.has('f:{B1}:0')", 10)  # filed: window closed here
            self.assertEqual(b.js("[...objs.keys()].filter((k) => k.startsWith('f:')).sort()"), sorted([f"f:{A}:1", f"f:{D}:0"]))
            self.assertEqual(b.js(f"[...objs.get('bx:plastic').querySelectorAll('.fcard')].map((c) => c.dataset.box)"), [doc])
            # opened from the box: the most recent version, a single window
            b.js(f"mbOpen('bx:plastic', '{doc}')")
            b.wait(f"objs.get('{doc}')?.querySelector('.win-md')?.textContent.includes('version B')", 10)
            self.assertEqual(b.js("window.__errs"), [])
        finally:
            f.s.close()


if __name__ == "__main__":
    unittest.main()
