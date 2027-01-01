"""Director's boxes: web/boxes.py (operations, merge, a single box per card, deletion
and Undo, copies of the filed files), /api/boxes routes, then end to end in headless Chromium (two PCs,
phone): corner button, right click without moving, name, file, reorder (drag, Alt + arrows), take out,
rename, delete + Undo, "Boîtes" menu and "Ranger dans…" on the phone.
Screenshots: MAESTRO_SHOTS=<folder>. Run: python3 -m unittest tests.test_boites"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import base64
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "web"))
import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402
import boxes as B  # noqa: E402

SHOTS = os.environ.get("MAESTRO_SHOTS")


def put(bid, key, o, it=None):
    op = {"op": "put", "id": bid, "key": key, "o": o}
    if it is not False:
        op["it"] = it or {"k": "report", "id": key.split(":", 1)[1], "t": key}
    return op


class TestStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="boites-")
        self.path = Path(self.tmp.name) / "web" / "boxes.json"
        self.seen = []
        self.s = B.Store([self.path], on_change=self.seen.append)

    def tearDown(self):
        self.tmp.cleanup()

    def keys(self, res, bid):
        b = next(x for x in res["boxes"] if x["id"] == bid)
        return [x["key"] for x in sorted(b["items"], key=lambda x: x["o"])]

    def test_operations(self):
        r = self.s.change([{"op": "new", "id": "a", "name": "  Alpha   références ", "x": 101, "y": 49}])
        self.assertEqual(r["rev"], 1)
        self.assertEqual(r["boxes"][0]["name"], "Alpha références")
        self.assertEqual([r["boxes"][0]["x"], r["boxes"][0]["y"]], [101, 49])
        # resend of the same creation: nothing changes
        self.assertEqual(self.s.change([{"op": "new", "id": "a", "name": "x", "x": 0, "y": 0}])["rev"], 1)
        r = self.s.change([put("a", "r:t1", 0), put("a", "r:t2", 1), put("a", "f:t3:0", 0.5, {"k": "file", "f": {"task": "t3", "n": 0, "name": "a.md"}})])
        self.assertEqual(self.keys(r, "a"), ["r:t1", "f:t3:0", "r:t2"])
        self.assertEqual(self.seen[-1], {"f:t3:0": {"k": "file", "f": {"task": "t3", "n": 0, "name": "a.md", "doc": "f:t3:0"}}})
        # reorder = new order key for a single card (header optional)
        r = self.s.change([put("a", "r:t2", -1, False)])
        self.assertEqual(self.keys(r, "a"), ["r:t2", "r:t1", "f:t3:0"])
        r = self.s.change([{"op": "name", "id": "a", "name": ""}, {"op": "at", "id": "a", "x": 400, "y": -20}])
        self.assertEqual((r["boxes"][0]["name"], r["boxes"][0]["x"], r["boxes"][0]["y"]), ("Nouvelle boîte", 400, -20))
        r = self.s.change([{"op": "out", "id": "a", "key": "r:t1"}])
        self.assertEqual(self.keys(r, "a"), ["r:t2", "f:t3:0"])
        # file re-read on reload (other process)
        self.assertEqual(self.keys(B.Store([self.path]).get(), "a"), ["r:t2", "f:t3:0"])

    def test_une_seule_boite_par_fiche(self):
        self.s.change([{"op": "new", "id": "a", "x": 0, "y": 0}, {"op": "new", "id": "b", "x": 0, "y": 0}, put("a", "r:t1", 0)])
        r = self.s.change([put("b", "r:t1", 0)])
        self.assertEqual(self.keys(r, "a"), [])
        self.assertEqual(self.keys(r, "b"), ["r:t1"])
        # late reorder from another PC, without header, in the box that no longer has it: no effect
        r = self.s.change([put("a", "r:t1", 3, False)])
        self.assertEqual((self.keys(r, "a"), self.keys(r, "b")), ([], ["r:t1"]))

    def test_deux_pc_ne_s_ecrasent_pas(self):
        """Two PCs started from the same state each send their operations: everything is kept."""
        self.s.change([{"op": "new", "id": "a", "x": 0, "y": 0}, put("a", "r:t1", 0), put("a", "r:t2", 1)])
        self.s.change([put("a", "r:t3", 2)])                      # PC 1 files t3
        r = self.s.change([put("a", "r:t1", 1.5, False), {"op": "new", "id": "b", "x": 9, "y": 9}])  # PC 2 reorders, creates b
        self.assertEqual(self.keys(r, "a"), ["r:t2", "r:t1", "r:t3"])
        self.assertEqual(sorted(b["id"] for b in r["boxes"]), ["a", "b"])

    def test_supprimer_annuler_puis_oubli(self):
        self.s.change([{"op": "new", "id": "a", "x": 0, "y": 0}, put("a", "f:t1:0", 0, {"k": "file"})])
        r = self.s.change([{"op": "del", "id": "a"}])
        self.assertTrue(r["boxes"][0]["gone"])
        self.assertIn("f:t1:0", self.s.files(), "boîte rétablissable : copie gardée")
        self.assertFalse(self.s.change([put("a", "r:x", 0)])["boxes"][0]["items"][-1]["key"] == "r:x", "boîte supprimée : rien n'y entre")
        r = self.s.change([{"op": "undel", "id": "a"}])
        self.assertNotIn("gone", r["boxes"][0])
        self.assertEqual(self.keys(r, "a"), ["f:t1:0"])
        # deleted for more than GONE_KEEP: removed, and does not come back (neither restored nor recreated)
        self.s.change([{"op": "del", "id": "a"}])
        self.s.data["boxes"][0]["gone"] = "2000-01-01T00:00:00+00:00"
        r = self.s.get()
        self.assertEqual(r["boxes"], [])
        self.assertEqual(self.s.files(), {})
        r = self.s.change([{"op": "undel", "id": "a"}, {"op": "new", "id": "a", "x": 0, "y": 0}])
        self.assertEqual(r["boxes"], [])

    def test_invalides(self):
        self.s.change([{"op": "new", "id": "a", "x": 0, "y": 0}])
        bad = [[], "x", [{"op": "new", "id": "../x", "x": 0, "y": 0}], [{"op": "put", "id": "a", "key": "../../etc", "o": 0, "it": {}}],
               [{"op": "put", "id": "a", "key": "r:t1", "o": "z", "it": {}}], [{"op": "zap", "id": "a"}],
               [put("a", "r:t1", 0, {"t": "x" * 5000})], [{"op": "at", "id": "a", "x": 1e12, "y": 0}]]
        for ops in bad:
            with self.assertRaises(B.BoxError, msg=ops):
                self.s.change(ops)
        # an invalid operation in a request: nothing applied
        with self.assertRaises(B.BoxError):
            self.s.change([put("a", "r:t1", 0), {"op": "zap", "id": "a"}])
        self.assertEqual(self.s.get()["boxes"][0]["items"], [])
        self.assertEqual(self.s.rev(), 1)


class TestKeep(unittest.TestCase):
    def test_copie_et_menage(self):
        with tempfile.TemporaryDirectory(prefix="boites-keep-") as t:
            t = Path(t)
            src = t / "src"
            src.mkdir()
            (src / "plan.md").write_text("# Plan")
            (src / "carte.png").write_bytes(b"\x89PNG")
            k = B.Keep(t / "boxfiles", fetch_task=lambda task, n: src / ("plan.md" if n == 0 else "absent.md"),
                       fetch_upload=lambda rel: src / "carte.png")
            res = k.sync({"f:1208-1:0": {}, "f:1208-1:1": {}, "u:2026-12-08/carte.png": {}, "r:x": {}})
            self.assertEqual(res["f:1208-1:0"], "ok")
            self.assertNotEqual(res["f:1208-1:1"], "ok")  # not found: retried later, without stopping
            self.assertEqual(k.task_file("1208-1", "0").read_text(), "# Plan")
            self.assertEqual(k.upload("2026-12-08/carte.png").read_bytes(), b"\x89PNG")
            self.assertIsNone(k.task_file("1208-1", "1"))
            k.sync({"u:2026-12-08/carte.png": {}})  # no longer filed: copy deleted
            self.assertIsNone(k.task_file("1208-1", "0"))
            self.assertTrue(k.upload("2026-12-08/carte.png"))
            k.sync({})
            self.assertEqual([p for p in (t / "boxfiles").rglob("*") if p.is_file()], [t / "boxfiles" / "aside.json"])

    NESTED, FLAT, DAY = "u:h:pont/v2/a.md", "u:h:note.md", "u:2026-12-08/b.md"

    def _keep(self, *keys):
        """Folder with the copies of keys, made as an earlier version left them (no aside.json) -> (root, Keep)."""
        tmp = tempfile.TemporaryDirectory(prefix="boites-aside-")
        self.addCleanup(tmp.cleanup)
        t = Path(tmp.name)
        for key in keys:
            p = t / "boxfiles" / "u" / key[2:]
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(key)
        (t / "src.md").write_text("src")
        return t / "boxfiles", B.Keep(t / "boxfiles", fetch_upload=lambda rel: t / "src.md")

    def _left(self, root, top="u"):
        return sorted("u:" + p.relative_to(root / top).as_posix() for p in (root / top).rglob("*") if p.is_file())

    def test_menage_copies_imbriquees_et_a_la_racine(self):
        """Documents of the host: a copy two folders deep stopped the cleanup, one at the root was never seen."""
        everything = (self.NESTED, self.FLAT, self.DAY, "u:h:pont/v2/b.md")
        root, k = self._keep(*everything)
        k.sync({self.NESTED: {}, self.FLAT: {}})
        self.assertEqual(self._left(root), sorted([self.NESTED, self.FLAT]))  # still filed: kept
        k.sync({})
        self.assertEqual(self._left(root), [])
        self.assertEqual(list((root / "u").iterdir()), [])  # empty folders removed, the deepest first

    def test_premier_menage_met_de_cote(self):
        everything = sorted([self.NESTED, self.FLAT, self.DAY])
        root, k = self._keep(*everything)
        k.sync({self.DAY: {}})
        self.assertEqual(self._left(root), [self.DAY])
        self.assertEqual(self._left(root, "aside/u"), everything)  # the filed one too: it existed before
        for key in everything:
            self.assertEqual((root / "aside" / "u" / key[2:]).read_text(), key)
        self.assertEqual(json.loads((root / "aside.json").read_text())["copies"], 3)
        # Later copies: normal cleanup, the folder set aside no longer changes nor counts in the quota
        k.sync({"u:h:neuf.md": {}})
        self.assertEqual(self._left(root), ["u:h:neuf.md"])
        self.assertEqual(k.size(), 3)
        k.sync({})
        self.assertEqual(self._left(root), [])
        self.assertEqual(self._left(root, "aside/u"), everything)

    def test_mise_de_cote_incomplete_rien_efface(self):
        everything = sorted([self.NESTED, self.FLAT, self.DAY])
        real = os.link

        def link(src, dest):
            if Path(src).name == "note.md" or Path(src).name == "h:note.md":
                raise OSError("disk")
            real(src, dest)
        root, k = self._keep(*everything)
        (root / "u" / "2026-12-08" / "c.md.part").write_text("x")
        with mock.patch.object(os, "link", link):
            self.assertEqual(k.sync({"u:h:neuf.md": {}})["u:h:neuf.md"], "ok")  # new copies still made
            k.sync({})
        self.assertEqual(self._left(root), sorted([*everything, "u:h:neuf.md", "u:2026-12-08/c.md.part"]))
        self.assertFalse((root / "aside.json").exists())
        k.sync({})  # cause gone: taken up again, everything set aside before the cleanup
        self.assertEqual(self._left(root), [])
        self.assertTrue(set(everything) < set(self._left(root, "aside/u")))

    def test_mise_de_cote_autre_fichier_a_la_place(self):
        root, k = self._keep(self.FLAT)
        (root / "aside" / "u").mkdir(parents=True)
        (root / "aside" / "u" / "h:note.md").write_text("other")
        k.sync({})
        self.assertEqual(self._left(root), [self.FLAT])  # not the same content set aside: nothing deleted

    def test_mise_de_cote_jamais_purgee(self):
        import files as F
        root, k = self._keep(self.FLAT)
        k.sync({})
        old = time.time() - 40 * 86400
        kept = root / "aside" / "u" / "h:note.md"
        os.utime(kept, (old, old))
        F.Cache(root.parent).clean(force=True)
        k.sync({})
        self.assertTrue(kept.is_file())

    def test_installation_neuve_sans_mise_de_cote(self):
        root, k = self._keep()
        k.sync({self.FLAT: {}})
        k.sync({})
        self.assertEqual(self._left(root), [])
        self.assertFalse((root / "aside").exists())

    def test_boxes_illisible_copies_gardees(self):
        """boxes.json unreadable at startup: empty list in appearance, but no copy deleted and file set aside
        (audit of 2026-12-08: otherwise permanent loss of the copies of files already purged on the PCs)."""
        with tempfile.TemporaryDirectory(prefix="boites-illisible-") as t:
            t = Path(t)
            (t / "src").mkdir()
            (t / "src" / "plan.md").write_text("# Plan")
            k = B.Keep(t / "boxfiles", fetch_task=lambda task, n: t / "src" / "plan.md")
            self.assertEqual(k.sync({"f:1208-1:0": {}})["f:1208-1:0"], "ok")
            path = t / "web" / "boxes.json"
            path.parent.mkdir()
            path.write_text('{"version": 1, "rev": 3, "boxes": [{"id": "b1", "items": [')  # cut off mid-write
            s = B.Store([path])
            self.assertEqual(s.files(), {})
            self.assertFalse(s.trusted())
            aside = list(path.parent.glob("boxes.json.illisible-*"))
            self.assertEqual(len(aside), 1)
            self.assertIn('"rev": 3', aside[0].read_text())
            k.sync(s.files(), prune=s.trusted())
            self.assertEqual(k.task_file("1208-1", "0").read_text(), "# Plan")  # kept
            path.write_text('{"version": 1, "rev": 4, "boxes": []}')
            s2 = B.Store([path])
            self.assertTrue(s2.trusted())
            k.sync(s2.files(), prune=s2.trusted())
            self.assertIsNone(k.task_file("1208-1", "0"))  # healthy empty file: normal cleanup
            self.assertTrue(B.Store([t / "absent" / "boxes.json"]).trusted())  # absent = first launch, not a doubt

    def test_repli_si_dossier_principal_en_lecture_seule(self):
        """Unit installed without ReadWritePaths=~/.dispatch/web: copy in files/boxfiles, which the cache purge
            skips."""
        import files as F
        with tempfile.TemporaryDirectory(prefix="boites-keep-") as t:
            t = Path(t)
            (t / "src").mkdir()
            (t / "src" / "plan.md").write_text("# Plan")
            ro = t / "web"
            ro.mkdir()
            ro.chmod(0o500)
            try:
                if os.access(ro, os.W_OK):
                    self.skipTest("droits non appliqués (root)")
                k = B.Keep([ro / F.KEEP_DIR, t / "files" / F.KEEP_DIR], fetch_task=lambda task, n: t / "src" / "plan.md")
                self.assertEqual(k.sync({"f:1208-1:0": {}})["f:1208-1:0"], "ok")
                kept = k.task_file("1208-1", 0)
                self.assertEqual(kept.parent.parent.parent, t / "files" / F.KEEP_DIR)
                old = time.time() - 40 * 86400
                os.utime(kept, (old, old))
                os.utime(kept.parent, (old, old))
                cache = F.Cache(t / "files")
                cache.clean(force=True)
                self.assertTrue(kept.is_file())  # never purged by the cache
                # The main folder becomes writable again: copy found in the fallback, not copied again
                ro.chmod(0o700)
                self.assertEqual(k.sync({"f:1208-1:0": {}})["f:1208-1:0"], "ok")
                self.assertFalse((ro / F.KEEP_DIR / "t").exists())
                k.sync({})
                self.assertFalse(kept.exists())
            finally:
                ro.chmod(0o700)


def http(base, path, ops=None):
    req = urllib.request.Request(base + path, data=None if ops is None else json.dumps({"ops": ops}).encode(),
                                 headers={"Content-Type": "application/json", "X-Maestro": "1"}, method="GET" if ops is None else "POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


class Fixture:
    """Test app.py with a local machine, a task that delivers two files (Markdown, PNG), reports."""
    def __init__(self):
        self.s = td.Server()
        home = self.s.home
        self.out = Path(self.s.tmp.name) / "outputs"
        self.out.mkdir()
        (self.out / "plan-alpha.md").write_text("# Plan du alpha\n\nTexte.", encoding="utf-8")
        (self.out / "carte.png").write_bytes(base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="))
        (home / "tasks").mkdir(parents=True)
        (home / "config.json").write_text(json.dumps({
            "machines": {"labo": {"host": "local", "shell": "posix", "claude": "true", "transport": "local", "place": "Labo"}},
            "projects": {"alpha": {"machine": "labo", "path": str(home), "notes": "", "permission_mode": "auto"}}}), encoding="utf-8")
        self.n = 0
        self.ids = [self.task(f"Entraînement LoRA, lot {i}") for i in range(1, 4)]
        self.files = self.task("Maquettes du alpha", f"Fait.\n\nFICHIER: {self.out / 'plan-alpha.md'}\nFICHIER: {self.out / 'carte.png'}")

    def task(self, title, result="Fait.\n\nCompte rendu."):
        self.n += 1
        tid = f"1208-{80000 + self.n:06d}-{self.n:04x}"
        d = self.s.home / "tasks" / tid
        d.mkdir()
        started = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 7200 + self.n * 60))
        (d / "meta.json").write_text(json.dumps({"task_id": tid, "project": "alpha", "machine": "labo", "started": started,
                                                 "title": title, "prompt_preview": title, "seen": True}), encoding="utf-8")
        (d / "prompt.txt").write_text(f"# {title}\n\nDétail.", encoding="utf-8")
        (d / "out.json").write_text(json.dumps({"type": "result", "result": result, "is_error": False}), encoding="utf-8")
        (d / "exit").write_text("0")
        return tid


class TestDemarrage(unittest.TestCase):
    def test_mise_de_cote_au_demarrage(self):
        """The desk starts on the copies of an earlier version, nobody read the instructions: nothing is lost."""
        f = Fixture()
        self.addCleanup(f.s.close)
        root = Path(f.s.layout).parent / "boxfiles"
        old = root / "u" / "h:pont" / "v2" / "a.md"
        old.parent.mkdir(parents=True)
        old.write_text("last copy")
        f.s.start()
        end = time.time() + 10
        while time.time() < end and old.exists():
            time.sleep(0.1)
        self.assertFalse(old.exists())
        self.assertEqual((root / "aside" / "u" / "h:pont" / "v2" / "a.md").read_text(), "last copy")


class TestRoutes(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        self.f.s.start()
        self.base = self.f.s.base

    def tearDown(self):
        self.f.s.close()

    def test_api_et_copie_du_fichier(self):
        st = http(self.base, "/api/state")
        self.assertEqual(st["boxes_rev"], 0)
        tid = self.f.files
        r = http(self.base, "/api/boxes", [{"op": "new", "id": "alpha", "name": "Alpha", "x": 0, "y": 0},
                                           put("alpha", f"f:{tid}:0", 0, {"k": "file", "f": {"task": tid, "n": 0, "name": "plan-alpha.md", "ext": "md"}})])
        self.assertEqual(r["rev"], 1)
        self.assertEqual(http(self.base, "/api/state")["boxes_rev"], 1)
        # copy kept on the host (app.py thread), visible in /api/boxes (kept)
        end = time.time() + 10
        while time.time() < end and not http(self.base, "/api/boxes")["boxes"][0]["items"][0].get("kept"):
            time.sleep(0.2)
        self.assertTrue(http(self.base, "/api/boxes")["boxes"][0]["items"][0]["kept"])
        # the original purged: the file still opens from the box
        (self.f.out / "plan-alpha.md").unlink()
        with urllib.request.urlopen(f"{self.base}/api/file?task={tid}&n=0", timeout=10) as resp:
            self.assertIn("Plan du alpha", resp.read().decode())
        # refused: without X-Maestro, invalid operation
        req = urllib.request.Request(self.base + "/api/boxes", data=b'{"ops":[{"op":"del","id":"alpha"}]}', headers={"Content-Type": "application/json"}, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(e.exception.code, 403)
        with self.assertRaises(urllib.error.HTTPError) as e:
            http(self.base, "/api/boxes", [{"op": "zap", "id": "alpha"}])
        self.assertEqual(e.exception.code, 400)
        # taken out of the box: copy deleted
        http(self.base, "/api/boxes", [{"op": "out", "id": "alpha", "key": f"f:{tid}:0"}])
        keep = Path(self.f.s.layout).parent / "boxfiles"
        end = time.time() + 10
        while time.time() < end and any(p.is_file() for p in keep.glob("[tu]/**/*")):
            time.sleep(0.2)
        self.assertFalse(any(p.is_file() for p in keep.glob("[tu]/**/*")))


if __name__ == "__main__":
    unittest.main()


def mouse(b, x0, y0, x1, y1, steps=10, button="left"):
    bits = {"left": 1, "right": 2}[button]
    b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0, y=y0)
    b.page("Input.dispatchMouseEvent", type="mousePressed", x=x0, y=y0, button=button, clickCount=1, buttons=bits)
    for k in range(1, steps + 1):
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0 + (x1 - x0) * k / steps, y=y0 + (y1 - y0) * k / steps, button=button, buttons=bits)
        time.sleep(0.02)
    b.page("Input.dispatchMouseEvent", type="mouseReleased", x=x1, y=y1, button=button, clickCount=1, buttons=0)
    time.sleep(0.4)


def rect(b, sel):
    return b.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}); if (!e) return null; const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }})()")


def key(b, k, code, vk, mods=0):
    b.page("Input.dispatchKeyEvent", type="rawKeyDown", key=k, code=code, windowsVirtualKeyCode=vk, modifiers=mods)
    b.page("Input.dispatchKeyEvent", type="keyUp", key=k, code=code, windowsVirtualKeyCode=vk, modifiers=mods)


ORDER = "(() => { const b = mbList()[0]; return b ? mbItems(b).map((x) => x.key) : null; })()"


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestBoitesNavigateur(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        self.f.s.start()
        self.base = self.f.s.base
        self.profs, self.brs = [], []

    def tearDown(self):
        for b in self.brs:
            b.close()
        for p in self.profs:
            p.cleanup()
        self.f.s.close()

    def browser(self, w=1600, h=1000, mobile=False, theme=None):
        p = tempfile.TemporaryDirectory(prefix="boites-cdp-")
        b = tl.Cdp(p.name)
        self.profs.append(p); self.brs.append(b)
        b.page("Page.enable")
        b.page("Page.addScriptToEvaluateOnNewDocument", source="window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")
        if theme:
            b.page("Page.addScriptToEvaluateOnNewDocument", source=f"localStorage.setItem('maestro-theme', '{theme}')")
        b.screen(w, h, mobile)
        if mobile:
            b.page("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
        b.goto(self.base + "/")
        b.wait("typeof MaestroLayout === 'object' && document.getElementById('net-led').className.includes('led-t') && mbLoaded", 20)
        if theme:
            b.js(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        return b

    def shot(self, b, name, clip=None):
        if SHOTS:
            b.settle()
            kw = {"clip": {**clip, "scale": 1}} if clip else {}
            Path(SHOTS, name).write_bytes(base64.b64decode(b.page("Page.captureScreenshot", format="png", **kw)["data"]))

    def frame(self, b, sel="[data-obj^='bx:']", z=1.0):
        """View framed on the chosen objects (readable screenshots)."""
        b.js(f"(() => {{ const rs = [...document.querySelectorAll({json.dumps(sel)})].map((e) => rectOf(e.dataset.obj)); if (!rs.length) return;"
             "const x = Math.min(...rs.map((r) => r.x)) - 60, y = Math.min(...rs.map((r) => r.y)) - 60;"
             "const w = Math.max(...rs.map((r) => r.x + r.w)) - x + 60, h = Math.max(...rs.map((r) => r.y + r.h)) - y + 60;"
             f"fit({{ x, y, w, h }}, {z}, true); }})()")
        b.settle()

    def srv(self):
        return http(self.base, "/api/boxes")["boxes"]

    def file_win(self, b, n):
        tid = self.f.files
        b.js(f"(() => {{ const t = D.tasks.find((x) => x.id === '{tid}'); openWin({{ ...t.files[{n}], task: '{tid}', machine: t.machine }}); }})()")
        return f"f:{tid}:{n}"

    def drag_win(self, b, wid, box_sel, where=0.5):
        """Window wid dragged by its bar onto the box (where: relative height in the well)."""
        b.js(f"toFront('{wid}')")
        r = rect(b, f"[data-obj='{wid}'] .win-bar")
        t = rect(b, f"{box_sel} .fbox-well")
        mouse(b, r[0] + 40, r[1] + 12, t[0] + t[2] / 2, t[1] + t[3] * where, steps=14)

    def test_pc_creer_ranger_reordonner_supprimer(self):
        b = self.browser(theme="dark")
        b.js("fit({x: 0, y: 0, w: 3200, h: 2000}, 1, true)")
        # 1. Corner button: box at the center of the view, name to type
        b.js("document.getElementById('box-new').click()")
        b.wait("document.activeElement?.classList.contains('mbox-name')", 5)
        self.frame(b, "[data-obj^='bx:'],#o-console", 0.9)
        self.shot(b, "boites-1-nommer-dark.png")
        b.page("Input.insertText", text="Alpha — références")
        key(b, "Enter", "Enter", 13)
        b.wait("mbSrv.boxes[0]?.name === 'Alpha — références'", 5)
        box = "[data-obj^='bx:']"
        lab = b.js(f"document.querySelector(\"{box} .fbox-label\").innerText")
        self.assertIn("ALPHA — RÉFÉRENCES", lab)
        self.assertIn("vide", lab)
        cx = b.js("(() => { const r = objs.get(mbIdOf ? 'bx:' + mbSrv.boxes[0].id : '').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()")
        self.assertLess(abs(cx[0] - 800), 700, "posée près du centre de la vue")
        self.assertFalse(b.js("(() => { const a = rectOf('bx:' + mbSrv.boxes[0].id), c = rectOf('console'); return a.x < c.x + c.w && c.x < a.x + a.w && a.y < c.y + c.h && c.y < a.y + a.h; })()"), "jamais sur la console")
        # 2. File: 3 reports and a document dragged onto the box
        bid = b.js("mbSrv.boxes[0].id")
        box = f"[data-obj='bx:{bid}']"
        wins = [f"r:{t}" for t in self.f.ids] + [self.file_win(b, 0)]
        for t in self.f.ids:
            b.js(f"openReportWin('{t}')")
        b.wait("[...objs.keys()].filter((k) => k.startsWith('r:') || k.startsWith('f:')).length === 4", 10)
        b.js(f"fit(bounds(), 1, true)")
        b.settle()
        for w in wins:
            self.drag_win(b, w, box, where=0.95)
            b.wait(f"!objs.has('{w}')", 5)
        b.wait(f"{ORDER}?.length === 4", 5)
        self.assertEqual(b.js(ORDER), wins, "chaque fenêtre rangée à la place du trait (en bas)")
        self.end_srv(lambda bs: [x["key"] for x in sorted(bs[0]["items"], key=lambda x: x["o"])] == wins)
        self.assertEqual(b.js(f"document.querySelectorAll(\"{box} .fcard\").length"), 4)
        self.assertRegex(b.js(f"document.querySelector(\"{box} .fcard .fcard-h\").textContent"), r"^\d{1,2} (janv\.|févr\.|mars|avr\.|mai|juin|juil\.|août|sept\.|oct\.|nov\.|déc\.)$", "date, pas l'heure")
        # 3. Reorder by dragging: the 4th (document) first
        self.frame(b, box, 1.3)
        c = rect(b, f"{box} .fcard[data-box='{wins[3]}'] .fcard-t")
        top = rect(b, f"{box} .fcard[data-box='{wins[0]}']")
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=c[0] + 30, y=c[1] + 8)
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=c[0] + 30, y=c[1] + 8, button="left", clickCount=1, buttons=1)
        for k in range(1, 11):
            b.page("Input.dispatchMouseEvent", type="mouseMoved", x=c[0] + 30, y=c[1] + 8 + (top[1] + 6 - c[1] - 8) * k / 10, button="left", buttons=1)
            time.sleep(0.02)
        self.assertTrue(b.js(f"!document.querySelector(\"{box} .mbox-line\").hidden"), "trait d'insertion")
        self.shot(b, "boites-2-reordonner-dark.png", clip=self.clip(b, box))
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=c[0] + 30, y=top[1] + 6, button="left", clickCount=1, buttons=0)
        b.wait(f"{ORDER}[0] === '{wins[3]}'", 5)
        self.assertEqual(b.js(ORDER), [wins[3], *wins[:3]])
        # 4. Keyboard: Alt + Down on the first
        b.js(f"document.querySelector(\"{box} .fcard[data-box='{wins[3]}']\").focus()")
        key(b, "ArrowDown", "ArrowDown", 40, mods=1)
        b.wait(f"{ORDER}[1] === '{wins[3]}'", 5)
        self.assertEqual(b.js("document.activeElement.dataset.box"), wins[3], "le focus suit la fiche")
        # 5. Click: the card opens as a preview and stays filed
        r = rect(b, f"{box} .fcard[data-box='{wins[0]}'] .fcard-t")
        mouse(b, r[0] + 20, r[1] + 8, r[0] + 20, r[1] + 8, steps=1)
        b.wait(f"objs.has('{wins[0]}') && peekId === '{wins[0]}'", 5)
        self.assertIn(wins[0], b.js(ORDER))
        b.js(f"closeWin('{wins[0]}')")
        # 6. Take out: dragged out of the box -> opened at the drop point, removed
        self.frame(b, box, 1.0)
        r = rect(b, f"{box} .fcard[data-box='{wins[1]}'] .fcard-t")
        bx = rect(b, box)
        ox = bx[0] + bx[2] + 120 if bx[0] + bx[2] + 120 < 1500 else bx[0] - 200
        mouse(b, r[0] + 20, r[1] + 8, ox, bx[1] + 60)
        b.wait(f"objs.has('{wins[1]}') && !{ORDER}.includes('{wins[1]}')", 5)
        # 7. Rename: double-click on the label
        r = rect(b, f"{box} .fbox-label b")
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=r[0] + 10, y=r[1] + 5, button="left", clickCount=1, buttons=1)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=r[0] + 10, y=r[1] + 5, button="left", clickCount=1, buttons=0)
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=r[0] + 10, y=r[1] + 5, button="left", clickCount=2, buttons=1)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=r[0] + 10, y=r[1] + 5, button="left", clickCount=2, buttons=0)
        b.wait("document.activeElement?.classList.contains('mbox-name')", 5)
        self.assertEqual(b.js("document.activeElement.value"), "Alpha — références")
        b.js("document.activeElement.select()")
        b.page("Input.insertText", text="Alpha")
        key(b, "Escape", "Escape", 27)
        b.settle()
        self.assertEqual(b.js("mbSrv.boxes[0].name"), "Alpha — références", "Échap : nom gardé")
        # 8. Right click without moving on the floor: "New box here" menu; dragged right click: no menu, nothing drawn
        free = b.js("(() => { for (let y = 120; y < 900; y += 40) for (let x = 80; x < 1500; x += 40) { const e = document.elementFromPoint(x, y); if (e && !e.closest('[data-obj],.hud,.toast,#mini')) return [x, y]; } return null; })()")
        self.assertTrue(free)
        mouse(b, free[0], free[1], free[0] + 120, free[1] + 40, button="right")
        self.assertTrue(b.js("floorMenu.hidden"), "trait : pas de menu")
        self.assertFalse(b.js("!!document.getElementById('ink')"), "plus de stylo sur le sol")
        mouse(b, free[0], free[1], free[0] + 2, free[1] + 1, steps=2, button="right")
        b.wait("!floorMenu.hidden", 3)
        self.shot(b, "boites-3-menu-sol-dark.png", clip=self.clip(b, ".floor-menu", 160))
        at = b.js("JSON.parse(floorMenu.dataset.at)")
        b.js("floorMenu.querySelector('[data-fm=box]').click()")
        b.wait("mbView.filter((x) => !x.gone).length === 2 && document.activeElement?.classList.contains('mbox-name')", 5)
        b.page("Input.insertText", text="Factures 2026")
        key(b, "Enter", "Enter", 13)
        b.wait("mbSrv.boxes.length === 2 && mbSrv.boxes[1].name === 'Factures 2026'", 5)
        nb = b.js("mbSrv.boxes[1]")
        self.assertLess(abs(nb["x"] - at[0]), 21)
        self.assertLess(abs(nb["y"] - at[1]), 21)
        # 9. From one box to another: moved (a single box per card)
        box2 = f"[data-obj='bx:{nb['id']}']"
        b.js(f"fit(bounds(), 1, true)")
        b.settle()
        r = rect(b, f"{box} .fcard[data-box='{wins[2]}'] .fcard-t")
        t = rect(b, f"{box2} .fbox-well")
        mouse(b, r[0] + 20, r[1] + 8, t[0] + t[2] / 2, t[1] + t[3] / 2, steps=14)
        b.wait(f"mbBox('{nb['id']}').items.length === 1", 5)
        self.assertNotIn(wins[2], b.js(ORDER.replace("mbList()[0]", f"mbBox('{bid}')")))
        self.end_srv(lambda bs: [len(x["items"]) for x in bs] == [2, 1])
        # 10. Filed file: copy kept on the host
        self.end_srv(lambda bs: any(x.get("kept") for bb in bs for x in bb["items"] if x["key"].startswith("f:")), 15)
        self.frame(b, "[data-obj^='bx:'],[data-obj^='r:'],[data-obj^='f:']", 1.1)
        self.shot(b, "boites-4-bureau-dark.png")
        b.js("document.documentElement.setAttribute('data-theme', 'light')")
        self.shot(b, "boites-4-bureau-light.png")
        b.js("document.documentElement.setAttribute('data-theme', 'dark')")
        # 11. Delete a full box: confirmation on the front
        self.frame(b, box, 1.3)
        b.js(f"document.querySelector(\"{box} .mbox-del\").click()")
        b.wait(f"!!document.querySelector(\"{box} .mbox-ask\")", 3)
        self.assertIn("Supprimer « Alpha — références » ?", b.js(f"document.querySelector(\"{box} .mbox-ask\").innerText"))
        txt = b.js(f"document.querySelector(\"{box} .mbox-ask\").innerText")
        for lib in ("Garder", "Déposer sur le bureau", "Tout supprimer", "fichiers d’origine"):
            self.assertIn(lib, txt)
        self.assertTrue(b.js(f"document.activeElement === document.querySelector(\"{box} [data-mb=drop]\")"))  # default = drop
        self.shot(b, "boites-5-supprimer-dark.png", clip=self.clip(b, box))
        b.js(f"document.querySelector(\"{box} [data-mb=kill]\").click()")
        b.wait(f"!document.querySelector(\"{box}\")", 3)
        # full box deleted: neither banner nor "Undo" button
        self.assertTrue(b.js("document.getElementById('toast').hidden"))
        self.assertFalse(b.js("!!document.querySelector('#toast .toast-act')"))
        self.end_srv(lambda bs: bs[0].get("gone"))
        self.assertFalse(b.js(f"!!document.querySelector(\"{box}\")"))
        # reload: the remaining box comes back to its place, folded if it was
        b.js(f"winMin('bx:{nb['id']}', true)")
        end = time.time() + 10  # the page saves 1.8 s later; the one that loads reads the layout of the server
        while time.time() < end and not ((self.f.s.layout_of() or {}).get("wins", {}).get(f"bx:{nb['id']}") or {}).get("min"):
            time.sleep(0.2)
        b.goto(self.base + "/")
        b.wait(f"typeof mbLoaded !== 'undefined' && mbLoaded && objs.has('bx:{nb['id']}')", 20)
        self.assertTrue(b.js(f"objs.get('bx:{nb['id']}').classList.contains('min')"))
        self.assertEqual(b.js(f"pos['bx:{nb['id']}']"), [nb["x"], nb["y"]])
        self.assertEqual(b.js("window.__errs"), [])

    def clip(self, b, sel, pad=40):
        r = rect(b, sel)
        return {"x": max(0, r[0] - pad), "y": max(0, r[1] - pad), "width": r[2] + 2 * pad, "height": r[3] + 2 * pad}

    def end_srv(self, cond, timeout=8):
        end = time.time() + timeout
        while time.time() < end:
            bs = self.srv()
            if bs and cond(bs):
                return bs
            time.sleep(0.25)
        self.fail(f"serveur : condition non remplie ({self.srv()})")

    def test_supprimer_boite_vide_sans_confirmation(self):
        """Empty: deleted in one click, without confirmation or "Undo"; full: confirmation kept."""
        b = self.browser(theme="dark")
        b.js("fit({x: 0, y: 0, w: 3200, h: 2000}, 1, true)")
        b.js("mbNew(100, 1400)")
        b.wait("document.activeElement?.classList.contains('mbox-name')", 5)
        b.js("document.activeElement.blur()")
        b.wait("mbList().length === 1 && objs.has('bx:' + mbList()[0].id)", 5)
        vid = b.js("mbList()[0].id")
        box = f"[data-obj='bx:{vid}']"
        # empty: one click on x and off it goes
        b.js(f"document.querySelector(\"{box} .mbox-del\").click()")
        b.wait(f"!document.querySelector(\"{box}\")", 3)
        self.assertFalse(b.js("!!document.querySelector('.mbox-ask')"))
        self.assertTrue(b.js("document.getElementById('toast').hidden"))
        self.assertFalse(b.js("!!document.querySelector('#toast .toast-act')"))
        self.end_srv(lambda bs: bs[0].get("gone"))
        # full: the confirmation is always asked
        b.js("mbNew(100, 1400)")
        b.wait("document.activeElement?.classList.contains('mbox-name')", 5)
        b.js("document.activeElement.blur()")
        b.wait("mbList().length === 1", 5)
        pid = b.js("mbList()[0].id")
        box = f"[data-obj='bx:{pid}']"
        w = self.file_win(b, 0)
        self.drag_win(b, w, box)
        b.wait(f"mbBox('{pid}').items.length === 1", 5)
        b.js(f"document.querySelector(\"{box} .mbox-del\").click()")
        b.wait(f"!!document.querySelector(\"{box} .mbox-ask\")", 3)
        self.assertTrue(b.js(f"!!document.querySelector(\"{box}\")"))
        self.assertEqual(b.js("window.__errs"), [])

    def test_supprimer_boite_pleine_trois_choix(self):
        """Full box: Keep (nothing), Drop (pile without rotation in place of the box), Delete all (cards not
            reopened)."""
        b = self.browser(theme="dark")
        b.js("fit({x: 0, y: 0, w: 3200, h: 2000}, 1, true)")

        def plein():
            b.js("mbNew(1900, 300)")
            b.wait("document.activeElement?.classList.contains('mbox-name')", 5)
            b.js("document.activeElement.blur()")
            b.wait("mbList().length >= 1", 5)
            bid = b.js("mbList()[0].id")
            sel = f"[data-obj='bx:{bid}']"
            for n in (0, 1):
                self.drag_win(b, self.file_win(b, n), sel, 0.5 + 0.1 * n)
            b.wait(f"mbBox('{bid}').items.length === 2", 8)
            return bid, sel

        def ouvrir(sel):
            b.js(f"document.querySelector(\"{sel} .mbox-del\").click()")
            b.wait(f"!!document.querySelector(\"{sel} .mbox-ask\")", 3)

        # Keep: nothing moves
        bid, sel = plein()
        ouvrir(sel)
        b.js(f"document.querySelector(\"{sel} [data-mb=keep]\").click()")
        self.assertFalse(b.js("!!document.querySelector('.mbox-ask')"))
        self.assertEqual(b.js(f"mbBox('{bid}').items.length"), 2)
        # Drop: pile in place of the box, without rotation, outside any input field
        bx, by = b.js(f"pos['bx:{bid}']")
        ouvrir(sel)
        b.js(f"document.querySelector(\"{sel} [data-mb=drop]\").click()")
        keys = [f"f:{self.f.files}:0", f"f:{self.f.files}:1"]
        b.wait(f"!document.querySelector(\"{sel}\") && {json.dumps(keys)}.every((k) => objs.has(k))", 8)
        for k in keys:
            x, y = b.js(f"pos['{k}']")
            self.assertLess(abs(x - bx), 120)
            self.assertLess(abs(y - by), 120)
            self.assertIn(b.js(f"objs.get('{k}').style.rotate"), ("", "0deg"))
            self.assertIn(b.js(f"getComputedStyle(objs.get('{k}')).transform"), ("none", "matrix(1, 0, 0, 1, 0, 0)"))
        self.assertFalse(b.js("!!document.querySelector('#toast .toast-act')"))
        self.end_srv(lambda bs: all(x.get("gone") for x in bs))
        # Delete all: cards closed, box gone, nothing reopened
        for k in keys:
            b.js(f"closeWin('{k}', true)")
        bid, sel = plein()
        ouvrir(sel)
        b.js(f"document.querySelector(\"{sel} [data-mb=kill]\").click()")
        b.wait(f"!document.querySelector(\"{sel}\")", 3)
        b.settle()
        self.assertFalse(b.js(f"{json.dumps(keys)}.some((k) => objs.has(k))"))
        self.assertTrue(b.js("document.getElementById('toast').hidden"))
        self.assertEqual(b.js("window.__errs"), [])

    def test_deux_pc_en_direct(self):
        a, b = self.browser(), self.browser()
        a.js("mbNew(100, 1400)")
        a.wait("document.activeElement?.classList.contains('mbox-name')", 5)
        a.page("Input.insertText", text="Commune")
        key(a, "Enter", "Enter", 13)
        bid = a.wait("mbSrv.boxes[0]?.name === 'Commune' && mbSrv.boxes[0].id", 5)
        b.wait(f"objs.has('bx:{bid}') && objs.get('bx:{bid}').querySelector('.fbox-label b').textContent === 'Commune'", 10)
        a.js(f"mbPut('bx:{bid}', boxItem('report', '{self.f.ids[0]}'), 0)")
        b.wait(f"mbBox('{bid}').items.length === 1 && !!objs.get('bx:{bid}').querySelector('.fcard')", 10)
        # B renames and moves; A sees it without reloading
        b.js(f"mbOp({{ op: 'name', id: '{bid}', name: 'Commune 2' }}, {{ op: 'at', id: '{bid}', x: 300, y: 1500 }})")
        a.wait(f"objs.get('bx:{bid}').querySelector('.fbox-label b').textContent === 'Commune 2' && pos['bx:{bid}'][0] === 300", 10)
        # A and B file at the same time: nothing overwritten
        a.js(f"mbPut('bx:{bid}', boxItem('report', '{self.f.ids[1]}'), 1)")
        b.js(f"mbPut('bx:{bid}', boxItem('report', '{self.f.ids[2]}'), 1)")
        for x in (a, b):
            x.wait(f"mbBox('{bid}').items.length === 3", 10)
        # A deletes: B removes it
        a.js(f"mbDelete('bx:{bid}')")
        b.wait(f"!objs.has('bx:{bid}')", 10)
        self.assertEqual(a.js("window.__errs") + b.js("window.__errs"), [])

    def test_rangee_ou_posee(self):
        """Report of 2026-12-08: card filed in a box on one PC, still open in another PC's tab
        -> both at once (then rewritten into the layout by that tab). A card is filed OR placed (the preview
        of a filed card stays outside the layout); the box is authoritative, live as on load."""
        r0, r1, r2 = (f"r:{t}" for t in self.f.ids)
        http(self.base, "/api/boxes", [{"op": "new", "id": "alpha", "name": "Alpha", "x": 0, "y": 1400}])
        a, b = self.browser(), self.browser()
        for x in (a, b):
            x.wait("!!mbBox('alpha') && objs.has('bx:alpha')", 10)
            x.js(f"openReportWin('{self.f.ids[0]}'); openReportWin('{self.f.ids[1]}')")
        b.wait(f"!!(wins['{r0}'] && wins['{r1}'])", 5)
        self.assertFalse(b.js(f"wins['{r0}'].kept"))
        # 1. A files r0 by dragging it onto the box; B (open since before) closes it without reloading
        a.js("fit(bounds(), 1, true)")
        self.drag_win(a, r0, "[data-obj='bx:alpha']")
        a.wait(f"!objs.has('{r0}') && mbSrv.boxes.some((x) => x.items.some((y) => y.key === '{r0}'))", 5)
        b.wait(f"!objs.has('{r0}') && !wins['{r0}']", 10)
        self.assertTrue(b.js(f"objs.has('{r1}')"))  # the other window stays
        end = time.time() + 10  # the layout sent by B no longer contains it
        while time.time() < end and r0 in (self.f.s.layout_of() or {}).get("wins", {}):
            time.sleep(0.3)
        self.assertNotIn(r0, (self.f.s.layout_of() or {}).get("wins", {}))
        # 2. Opened from the box: preview outside the layout, the card stays filed; taken out elsewhere: closed again
        b.js(f"mbOpen('bx:alpha', '{r0}')")
        b.wait(f"objs.has('{r0}') && peekId === '{r0}'", 5)
        time.sleep(4.5)  # two readings: the preview holds
        self.assertEqual(b.js(f"[objs.has('{r0}'), peekId, mbWhere('{r0}'), !!JSON.parse(snapshot()).wins['{r0}']]"), [True, r0, "bx:alpha", False])
        b.js("saveFlush()")
        b.settle()
        self.assertNotIn(r0, (self.f.s.layout_of() or {}).get("wins", {}))
        http(self.base, "/api/boxes", [{"op": "out", "id": "alpha", "key": r0}])
        b.wait(f"!objs.has('{r0}') && peekId === null", 10)
        http(self.base, "/api/boxes", [put("alpha", r0, 5)])
        # 3. On load: layout (written by a tab left open) with r1 placed while r1 is filed
        b.js(f"openReportWin('{self.f.ids[1]}')")
        b.wait(f"!!wins['{r1}']", 5)
        for x in (a, b):
            x.js("saveFlush()")
        a.close(); b.close(); self.brs.clear()
        stale = self.f.s.layout_of()
        self.assertIn(r1, stale["wins"])
        http(self.base, "/api/boxes", [put("alpha", r1, 6)])
        self.assertIn(r1, (self.f.s.layout_of() or {}).get("wins", {}))  # nobody fixed it: Director's state at 2026-12-08
        c = self.browser()
        c.wait(f"!objs.has('{r1}') && !wins['{r1}'] && !!objs.get('bx:alpha').querySelector('.fcard[data-box=\"{r1}\"]')", 10)
        # 4. Hidden tab (the other PC): fixed in memory without sending its layout
        c.js(f"openReportWin('{self.f.ids[2]}')")
        c.wait(f"!!wins['{r2}']", 5)
        c.js("saveFlush()")
        end = time.time() + 6
        while time.time() < end and r2 not in (self.f.s.layout_of() or {}).get("wins", {}):
            time.sleep(0.3)
        at = http(self.base, "/api/layout?c=desktop")["at"]
        c.js("Object.defineProperty(document, 'hidden', { configurable: true, get: () => true })")
        http(self.base, "/api/boxes", [put("alpha", r2, 7)])
        c.wait(f"!objs.has('{r2}')", 25)
        time.sleep(2.5)
        self.assertEqual(http(self.base, "/api/layout?c=desktop")["at"], at)
        # 5. Card of the automatic box filed in a Director box elsewhere: leaves the automatic one
        c.js("delete document.hidden")  # next reading: up to 15 s (hidden tab)
        tf = self.f.files
        c.js(f"boxAdd(boxItem('report', '{tf}'), false)")
        c.wait(f"boxHas('r:{tf}')", 5)
        http(self.base, "/api/boxes", [put("alpha", f"r:{tf}", 8)])
        c.wait(f"!boxHas('r:{tf}')", 25)
        self.assertEqual(c.js("window.__errs"), [])

    def test_apercu(self):
        """Director's option C (2026-12-08): a filed card opened from its box = floating preview (italic title,
        dotted outline, "Aperçu" badge, Pin button), outside the layout, replaced by the next one,
        closed on reload; moved, resized or pinned: kept, taken out of the box. Old kept mark migrated."""
        r0, r1, r2 = (f"r:{t}" for t in self.f.ids)
        http(self.base, "/api/boxes", [{"op": "new", "id": "alpha", "name": "Alpha", "x": 0, "y": 1400}] + [put("alpha", k, i) for i, k in enumerate((r0, r1, r2))])
        b = self.browser(theme="dark")
        b.wait("mbBox('alpha')?.items.length === 3 && objs.get('bx:alpha').querySelectorAll('.fcard').length === 3", 10)
        self.frame(b, "[data-obj='bx:alpha']", 0.8)
        box = "[data-obj='bx:alpha']"
        # 1. Click on a card: preview, card stays in the box ("preview" card), outside the layout
        r = rect(b, f"{box} .fcard[data-box='{r0}'] .fcard-t")
        mouse(b, r[0] + 20, r[1] + 8, r[0] + 20, r[1] + 8, steps=1)
        b.wait(f"peekId === '{r0}' && objs.get('{r0}')?.classList.contains('peek')", 5)
        el = f"objs.get('{r0}')"
        self.assertEqual(b.js(f"{el}.querySelector('.peek-badge').textContent"), "Aperçu")
        self.assertTrue(b.js(f"!!{el}.querySelector('.win-bar .peek-pin')"))
        self.assertEqual(b.js(f"getComputedStyle({el}.querySelector('.win-name')).fontStyle"), "italic")
        self.assertEqual(b.js(f"getComputedStyle({el}).outlineStyle"), "dashed")
        b.wait(f"!!objs.get('bx:alpha').querySelector('.fcard.is-peek[data-box=\"{r0}\"]')", 5)
        self.assertEqual(b.js(ORDER), [r0, r1, r2])
        snap = b.js("JSON.parse(snapshot())")
        self.assertNotIn(r0, snap["wins"]); self.assertNotIn(r0, snap["pos"]); self.assertNotIn(r0, snap["order"])
        self.frame(b, f"{box},[data-obj='{r0}']", 0.8)
        self.shot(b, "apercu-1-dark.png")
        b.js("document.documentElement.setAttribute('data-theme', 'light')")
        self.shot(b, "apercu-1-light.png")
        b.js("document.documentElement.setAttribute('data-theme', 'dark')")
        # 2. Another card: replaces the preview, in its place
        p0 = b.js(f"pos['{r0}']")
        b.js(f"mbOpen('bx:alpha', '{r1}')")
        b.wait(f"peekId === '{r1}' && !objs.has('{r0}')", 5)
        self.assertEqual(b.js(f"pos['{r1}']"), p0)
        self.assertEqual(b.js("document.querySelectorAll('.win.peek').length"), 1)
        # 3. Moved: kept on the desk, taken out of the box, in the layout
        r = rect(b, f"[data-obj='{r1}'] .win-bar")
        mouse(b, r[0] + 40, r[1] + 12, r[0] + 40, r[1] + 180, steps=10)
        b.wait(f"peekId === null && objs.has('{r1}') && !objs.get('{r1}').classList.contains('peek') && !objs.get('{r1}').querySelector('.peek-badge,.peek-pin')", 5)
        b.wait(f"!{ORDER}.includes('{r1}')", 5)
        self.assertEqual([x["key"] for x in self.srv()[0]["items"]], [r0, r2])
        b.js("saveFlush()")
        end = time.time() + 6
        while time.time() < end and r1 not in (self.f.s.layout_of() or {}).get("wins", {}):
            time.sleep(0.3)
        self.assertIn(r1, (self.f.s.layout_of() or {}).get("wins", {}))
        # 4. Resized: kept
        b.js(f"mbOpen('bx:alpha', '{r2}')")
        b.wait(f"peekId === '{r2}'", 5)
        h = rect(b, f"[data-obj='{r2}'] .win-rs")
        mouse(b, h[0] + h[2] / 2, h[1] + h[3] / 2, h[0] + h[2] / 2 + 60, h[1] + h[3] / 2 + 40, steps=6)
        b.wait(f"peekId === null && objs.has('{r2}') && !{ORDER}.includes('{r2}')", 5)
        # 5. Pin: kept
        b.js(f"mbPut('bx:alpha', boxItem('report', '{self.f.ids[2]}'), 1); closeWin('{r2}')")
        b.wait(f"{ORDER}.includes('{r2}')", 5)
        b.js(f"mbOpen('bx:alpha', '{r2}')")
        b.wait(f"peekId === '{r2}'", 5)
        b.js(f"objs.get('{r2}').querySelector('.peek-pin').click()")
        b.wait(f"peekId === null && objs.has('{r2}') && !{ORDER}.includes('{r2}')", 5)
        # 6. Reload: the preview is closed again, the card stays filed
        b.js(f"mbOpen('bx:alpha', '{r0}')")
        b.wait(f"peekId === '{r0}'", 5)
        b.js("saveFlush()")
        b.settle()
        b.goto(self.base + "/")
        b.wait("document.getElementById('net-led').className.includes('led-t') && mbLoaded", 20)
        b.settle()
        self.assertTrue(b.js(f"!objs.has('{r0}') && peekId === null && objs.has('{r1}') && objs.has('{r2}')"))
        self.assertEqual(b.js(ORDER), [r0])
        self.assertEqual(b.js("window.__errs"), [])
        b.close(); self.brs.remove(b)
        # 7. Migration: "opened and kept" window (kept) from before the preview, card in the box -> closed on load
        lay = self.f.s.layout_of()
        lay["wins"][r0] = {**lay["wins"][r1], "task": self.f.ids[0], "kept": 1}
        lay["pos"][r0] = [1400, 0]
        lay["order"].append(r0)
        req = urllib.request.Request(self.base + "/api/layout", data=json.dumps({"c": "desktop", "force": True, "layout": lay}).encode(),
                                     headers={"Content-Type": "application/json", "X-Maestro": "1"}, method="POST")
        urllib.request.urlopen(req, timeout=10).read()
        c = self.browser()
        c.wait(f"!objs.has('{r0}') && !wins['{r0}'] && objs.has('{r1}')", 10)
        self.assertEqual(c.js(ORDER), [r0])
        end = time.time() + 6
        while time.time() < end and r0 in (self.f.s.layout_of() or {}).get("wins", {}):
            time.sleep(0.3)
        self.assertNotIn(r0, (self.f.s.layout_of() or {}).get("wins", {}))
        self.assertFalse(any(w.get("kept") for w in (self.f.s.layout_of() or {}).get("wins", {}).values()))
        self.assertEqual(c.js("window.__errs"), [])

    def test_apercu_survol(self):
        """Director's feedback (2026-12-08): preview opened by a click closed when the mouse leaves the card, or on
            the 2nd click;
        going from the card to the preview without pause keeps it (one can read, pin)."""
        r0, r1, r2 = (f"r:{t}" for t in self.f.ids)
        http(self.base, "/api/boxes", [{"op": "new", "id": "alpha", "name": "Alpha", "x": 0, "y": 1400}] + [put("alpha", k, i) for i, k in enumerate((r0, r1, r2))])
        b = self.browser()
        b.wait("objs.get('bx:alpha')?.querySelectorAll('.fcard').length === 3", 10)
        self.frame(b, "[data-obj='bx:alpha']", 0.8)
        card = lambda k: rect(b, f"[data-obj='bx:alpha'] .fcard[data-box='{k}'] .fcard-t")
        move = lambda x0, y0, x1, y1, n=8: [b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0 + (x1 - x0) * i / n, y=y0 + (y1 - y0) * i / n) or time.sleep(0.03) for i in range(1, n + 1)]
        def click(k):
            c = card(k)
            mouse(b, c[0] + 20, c[1] + 8, c[0] + 20, c[1] + 8, steps=1)
            return c[0] + 20, c[1] + 8
        # 1. Click: preview; the mouse stays on the card: it stays
        x, y = click(r0)
        b.wait(f"peekId === '{r0}'", 5)
        move(x, y, x + 5, y + 2, 2)
        b.settle()
        self.assertEqual(b.js("peekId"), r0)
        # 2. The mouse leaves the card (downwards, far from the preview): closed, the card stays filed
        move(x + 5, y + 2, x, y + 600)
        b.wait(f"peekId === null && !objs.has('{r0}')", 3)
        self.assertEqual(b.js(ORDER), [r0, r1, r2])
        # 3. Second click on the same card: closed
        x, y = click(r1)
        b.wait(f"peekId === '{r1}'", 5)
        x, y = click(r1)
        b.wait(f"peekId === null && !objs.has('{r1}')", 3)
        # 4. From the card to the preview without pause: kept; pointer in the preview: it stays; Pin with the mouse =
        # kept
        x, y = click(r2)
        b.wait(f"peekId === '{r2}'", 5)
        p = rect(b, f"[data-obj='{r2}'] .peek-pin")
        move(x, y, p[0] - 120, p[1] + 60, 10)
        b.settle()
        self.assertEqual(b.js("peekId"), r2)
        move(p[0] - 120, p[1] + 60, p[0] + p[2] / 2, p[1] + p[3] / 2, 4)
        mouse(b, p[0] + p[2] / 2, p[1] + p[3] / 2, p[0] + p[2] / 2, p[1] + p[3] / 2, steps=1)
        b.wait(f"peekId === null && objs.has('{r2}') && !{ORDER}.includes('{r2}')", 5)
        # kept: the mouse can leave
        move(p[0], p[1], 50, 950)
        b.settle()
        self.assertTrue(b.js(f"objs.has('{r2}')"))
        # 5. Preview opened without the mouse (keyboard, History...): no closing on hover
        b.js(f"mbOpen('bx:alpha', '{r0}')")
        b.wait(f"peekId === '{r0}'", 5)
        move(50, 950, 1500, 100)
        b.settle()
        self.assertEqual(b.js("peekId"), r0)
        self.assertEqual(b.js("window.__errs"), [])

    def test_apercu_fil(self):
        """Director's choice A (2026-12-08): dotted thread from the card in the box to the preview; follows view, box
            and preview,
        no gesture, removed with the preview; nothing on phone."""
        r0, r1, r2 = (f"r:{t}" for t in self.f.ids)
        http(self.base, "/api/boxes", [{"op": "new", "id": "alpha", "name": "Alpha", "x": 0, "y": 1400}] + [put("alpha", k, i) for i, k in enumerate((r0, r1, r2))])
        b = self.browser(theme="dark")
        b.wait("objs.get('bx:alpha')?.querySelectorAll('.fcard').length === 3", 10)
        self.frame(b, "[data-obj='bx:alpha']", 0.8)
        b.js(f"mbOpen('bx:alpha', '{r1}')")
        b.wait(f"peekId === '{r1}' && !!document.querySelector('#world > .peek-fil path[d]')", 5)
        ends = ("(() => { const [c0, c1] = document.querySelectorAll('.peek-fil circle'); return [c0, c1].map((c) => { const r = c.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }); })()")
        card = f"(() => {{ const r = document.querySelector('.fcard[data-box=\"{r1}\"]').getBoundingClientRect(); return [r.right, r.top + r.height / 2]; }})()"
        peek = f"(() => {{ const r = objs.get('{r1}').getBoundingClientRect(); return [r.left, r.top]; }})()"
        def check():
            (a, c), k, p = b.js(ends), b.js(card), b.js(peek)
            self.assertLess(abs(a[0] - (k[0] - 6 * b.js("V.z"))), 3); self.assertLess(abs(a[1] - k[1]), 3)
            self.assertLess(abs(c[0] - (p[0] - 5 * b.js("V.z"))), 3); self.assertLess(c[1] - p[1], 40 * b.js("V.z")); self.assertGreater(c[1], p[1])
        check()
        self.assertEqual(b.js("getComputedStyle(document.querySelector('.peek-fil')).pointerEvents"), "none")
        self.frame(b, f"[data-obj='bx:alpha'],[data-obj='{r1}']", 0.85)
        self.shot(b, "apercu-fil-dark.png")
        b.js("document.documentElement.setAttribute('data-theme', 'light')")
        self.shot(b, "apercu-fil-light.png")
        # the view moves (pan, zoom): the thread follows
        b.js("V.x += 130; V.y -= 40; V.z *= 0.8; applyView()")
        time.sleep(0.3); check()
        # the box moves (other PC) and the preview moves (drag: kept afterwards): the thread follows as long as it is
        # a preview
        b.js("pos['bx:alpha'] = [pos['bx:alpha'][0], pos['bx:alpha'][1] + 160]; placeObj('bx:alpha')")
        time.sleep(0.3); check()
        # a click through the thread reaches what is below; preview closed: thread removed
        b.js(f"closeWin('{r1}')")
        b.wait("!document.querySelector('.peek-fil')", 3)
        self.assertEqual(b.js("window.__errs"), [])

    def test_apercu_vue_immobile(self):
        """Director's feedback (2026-12-08): opening the preview of a filed card neither moves nor zooms the camera,
            even if
        the preview falls off screen."""
        r0 = f"r:{self.f.ids[0]}"
        http(self.base, "/api/boxes", [{"op": "new", "id": "alpha", "name": "Alpha", "x": 0, "y": 0}, put("alpha", r0, 0)])
        b = self.browser(theme="dark")
        b.wait("objs.get('bx:alpha')?.querySelectorAll('.fcard').length === 1", 10)
        b.js("pos['bx:alpha'] = [0, 0]; placeObj('bx:alpha'); goView(-3000, -3000, 1, true)")
        b.settle()
        v0 = b.js("[V.x, V.y, V.z]")
        b.js(f"mbOpen('bx:alpha', '{r0}')")
        b.wait(f"peekId === '{r0}'", 5)
        b.settle()
        self.assertEqual(b.js("[V.x, V.y, V.z]"), v0)
        self.assertFalse(b.js(f"isVisible('{r0}')"))
        self.assertEqual(b.js("window.__errs"), [])

    def test_telephone(self):
        for theme in ("dark", "light"):
            self.phone(theme)

    def phone(self, theme):
        if theme == "light":
            # second pass: a box already exists
            pass
        b = self.browser(390, 844, mobile=True, theme=theme)
        tap = lambda sel: b.js(f"document.querySelector({json.dumps(sel)}).click()")
        tap("#ph-menu-btn")
        b.wait("!document.getElementById('ph-menu').hidden", 3)
        self.assertIn("BOÎTES", b.js("document.getElementById('ph-menu-in').innerText").upper())
        tap("[data-ph='ph-boxes']")
        b.wait("!document.getElementById('ph-sheet').hidden && !!document.querySelector(\"#ph-body [data-ph='box-new']\")", 3)
        if theme == "dark":
            tap("[data-ph='box-new']")
            b.wait("document.activeElement?.classList.contains('mbox-name')", 5)
            b.page("Input.insertText", text="Alpha — références")
            key(b, "Enter", "Enter", 13)
            b.wait("mbSrv.boxes[0]?.name === 'Alpha — références'", 5)
            for t in self.f.ids:
                b.js(f"mbPut('bx:' + mbSrv.boxes[0].id, boxItem('report', '{t}'), 99)")
            b.js(f"(() => {{ const t = D.tasks.find((x) => x.id === '{self.f.files}'); mbPut('bx:' + mbSrv.boxes[0].id, boxFill({{ k: 'file', f: {{ ...t.files[0], task: t.id, machine: t.machine }}, at: Date.now() }}), 0); }})()")
            b.wait("mbSrv.boxes[0]?.items.length === 4", 5)
            b.js("phBack()")
            b.settle()
        b.wait("!!document.querySelector(\"#ph-body [data-ph^='bx:']\")", 5)
        self.shot(b, f"boites-tel-1-menu-{theme}.png")
        tap("#ph-body [data-ph^='bx:']")
        b.wait("!document.getElementById('ph-sheet').hidden && document.querySelectorAll('#ph-body .fcard').length === 4", 20)
        self.assertEqual(b.js("document.getElementById('ph-title').textContent"), "Alpha — références")
        self.assertTrue(b.js("document.getElementById('ph-close').hidden"), "pas de × : la corbeille de la façade")
        self.assertTrue(b.js("getComputedStyle(document.querySelector('#ph-body .fcard-grip')).display !== 'none'"))
        if theme == "dark":
            # reorder by finger with the grab dots: the last one first
            g = rect(b, "#ph-body .fcard:last-of-type .fcard-grip")
            first = rect(b, "#ph-body .fcard")
            last_key = b.js("document.querySelector('#ph-body .fcard:last-of-type').dataset.box")
            b.page("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": g[0] + 8, "y": g[1] + 10}])
            for k in range(1, 11):
                b.page("Input.dispatchTouchEvent", type="touchMove", touchPoints=[{"x": g[0] + 8, "y": g[1] + 10 + (first[1] + 4 - g[1] - 10) * k / 10}])
                time.sleep(0.03)
            b.page("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
            b.wait(f"{ORDER}[0] === '{last_key}'", 5)
        self.shot(b, f"boites-tel-2-boite-{theme}.png")
        # touch a card: preview (Pin, no File), the card stays filed; back: closed
        k0 = b.js("document.querySelector('#ph-body .fcard').dataset.box")
        tap("#ph-body .fcard .fcard-t")
        b.wait(f"document.getElementById('ph-title').textContent !== 'Alpha — références' && objs.has('{k0}') && peekId === '{k0}'", 5)
        self.assertFalse(b.js("document.getElementById('ph-pin').hidden"))
        self.assertTrue(b.js("document.getElementById('ph-file').hidden"))
        self.assertTrue(b.js("document.getElementById('ph-sheet').classList.contains('peek')"))
        self.assertEqual(b.js("getComputedStyle(document.querySelector('#ph-title'), '::after').content"), '"APERÇU"')
        self.assertIn(k0, b.js(ORDER))
        time.sleep(0.2)
        self.assertFalse(b.js("!!document.querySelector('.peek-fil')"), "pas de fil sur téléphone")
        self.shot(b, f"boites-tel-3-apercu-{theme}.png")
        b.js("phBack()")
        b.wait(f"!objs.has('{k0}') && peekId === null && document.getElementById('ph-title').textContent === 'Alpha — références'", 5)
        # again, then Pin: out of the box, "File" offered again
        tap("#ph-body .fcard .fcard-t")
        b.wait(f"peekId === '{k0}'", 5)
        tap("#ph-pin")
        b.wait(f"!{ORDER}.includes('{k0}') && peekId === null && objs.has('{k0}')", 5)
        b.wait("document.getElementById('ph-pin').hidden && !document.getElementById('ph-file').hidden && !document.getElementById('ph-sheet').classList.contains('peek')", 3)
        b.js("saveFlush()")
        end = time.time() + 6
        while time.time() < end and k0 not in (self.f.s.layout_of("phone") or {}).get("wins", {}):
            time.sleep(0.3)
        self.assertIn(k0, self.f.s.layout_of("phone")["wins"])
        tap("#ph-file")
        b.wait("!document.getElementById('ph-menu').hidden && document.getElementById('ph-menu-in').textContent.includes('Ranger')", 3)
        self.assertIn("Nouvelle boîte", b.js("document.getElementById('ph-menu-in').textContent"))
        self.shot(b, f"boites-tel-4-ranger-{theme}.png")
        tap("#ph-menu-in [data-ph^='file:bx:']")
        b.wait(f"{ORDER}[0] === '{k0}' && !objs.has('{k0}')", 5)
        # trash: confirmation, Undo
        b.wait("!document.getElementById('ph-sheet').hidden && document.getElementById('ph-title').textContent === 'Alpha — références'", 5)
        tap("#ph-body .mbox-del")
        b.wait("!!document.querySelector('#ph-body .mbox-ask')", 3)
        tap("#ph-body [data-mb=keep]")
        self.assertFalse(b.js("!!document.querySelector('#ph-body .mbox-ask')"))
        self.assertEqual(b.js("window.__errs"), [])
        self.end_srv(lambda bs: len(bs[0]["items"]) == 4)  # the card just filed again: the next browser reads the server
        b.close(); self.brs.remove(b)
