"""Registry fields for the desk's "To decide" / "To do" windows (docs/registry-desk.md): `chantier`, `kind: "action"` +
`steps`, `options[].image`. 1) open_loops alone (fields, cleaning, has_image, fingerprint unchanged, reminder skips
the things to do); 2) web/todo.py store; 3) app.py on a test port (dispatch venv, no browser): /api/state (steps_done,
no image path), POST /api/todo/step, GET /api/loop/image and its refusals. Fake data in a temporary folder.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_chantiers"""
import datetime as dt
import json
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "web"))
sys.path.insert(0, str(HERE.parent / "dispatch"))
import lang_fr  # noqa: E402,F401
import answered  # noqa: E402
import open_loops  # noqa: E402
import todo  # noqa: E402
import test_decisions as td  # noqa: E402  (Server: app.py on a free port, fake home)
import test_layout as tl  # noqa: E402
from desk_src import desk_js  # noqa: E402

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x35\x81\x84\x00\x00\x00\x00IEND\xaeB`\x82")


class FieldsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "open-loops.json"

    def tearDown(self):
        self.tmp.cleanup()

    def rows(self, *items):
        self.path.write_text(json.dumps({"items": [{"status": "open", "question": "Q", "date": "2026-12-10", **r} for r in items]}),
                             encoding="utf-8")
        return {r["id"]: r for r in open_loops.open_items(today=dt.date(2026, 12, 14), path=self.path)}

    def test_new_fields(self):
        got = self.rows(
            {"id": "a", "chantier": "pont-v2", "chantier_titre": "Pont v2", "label": "Couleur du pont",
             "options": [{"label": "Rouge", "image": "C:\\captures\\rouge.png"}, {"label": "Bleu", "image": "h:pont/bleu.png"},
                         {"label": "Vert", "image": 3}, {"label": "Jaune", "image": "x" * 1001}]},
            {"id": "b", "kind": "Action", "steps": ["Ouvrir la scène", "", "  Lancer   le  test ", 7, None, {"x": 1},
                                                 "Lancer :  \r\n```\n  ./serveur  --port 1\n```\n"], "due": "2026-12-20"},
            {"id": "c", "steps": ["ignoré sans kind"]},
            {"id": "d", "kind": "action"})
        a, b, c, d = got["a"], got["b"], got["c"], got["d"]
        self.assertEqual((a["chantier"], a["chantier_titre"], a["label"], a["kind"], a["steps"]), ("pont-v2", "Pont v2", "Couleur du pont", None, None))
        self.assertEqual([o.get("has_image") for o in a["options"]], [True, True, None, None])
        self.assertNotIn("rouge.png", json.dumps(got))  # the path never leaves the server
        self.assertNotIn("bleu.png", json.dumps(got))
        self.assertEqual((b["kind"], b["steps"], b["due"], b["chantier"]), ("action", ["Ouvrir la scène", "Lancer le test", "7", "Lancer :\n```\n  ./serveur  --port 1\n```"], "2026-12-20", None))  # several lines (command, code block): kept, for the copy
        self.assertEqual((c["kind"], c["steps"]), (None, None))
        self.assertEqual((d["kind"], d["steps"]), ("action", None))

    def test_steps_never_cut_silently(self):
        limit = "x" * open_loops.MAX_STEP
        long = "Lancer :\n```\n" + "y" * open_loops.MAX_STEP + "\n```"
        got = self.rows({"id": "a", "kind": "action", "steps": ["ok", limit, long]},
                        {"id": "b", "kind": "action", "steps": [f"étape {n}" for n in range(33)]},
                        {"id": "c", "kind": "action", "steps": ["", *["z"] * open_loops.MAX_STEPS]})
        self.assertEqual(got["a"]["steps"][:2], ["ok", limit])
        self.assertIn("Étape trop longue", got["a"]["steps"][2])
        self.assertNotIn("yyy", got["a"]["steps"][2])  # nothing left to copy
        self.assertEqual(got["b"]["steps"][:30], [f"étape {n}" for n in range(30)])
        self.assertEqual(len(got["b"]["steps"]), 31)
        self.assertIn("3 étape(s) de plus", got["b"]["steps"][30])
        self.assertEqual(got["c"]["steps"], ["z"] * open_loops.MAX_STEPS)
        self.assertEqual(open_loops.steps_problems({"steps": ["", "z"]}), [])

    def test_raw_options_keep_the_image_at_the_same_index(self):
        it = {"options": ["", {"label": "A", "image": " h:a.png "}, "B", {"label": "C", "image": "D:\\c.jpg"}]}
        self.assertEqual([o.get("image") for o in open_loops.options_of(it, raw=True)], ["h:a.png", None, "D:\\c.jpg"])
        self.assertEqual([o["label"] for o in open_loops.options_of(it)], ["A", "B", "C"])

    def test_fingerprint_unchanged_by_the_new_fields(self):
        base = {"id": "a", "question": "Faut-il A ?", "recommendation": "B", "options": [{"label": "A"}, {"label": "B"}], "recommended": 1}
        old = self.rows(base)["a"]
        new = self.rows({**base, "chantier": "x", "chantier_titre": "X", "label": "L",
                         "options": [{"label": "A", "image": "h:a.png"}, {"label": "B"}]})["a"]
        self.assertEqual(answered.loop_sig(old), answered.loop_sig(new))  # marks of answered.json stay valid at deploy

    def test_reminder_skips_things_to_do(self):
        import loops_reminder
        self.rows({"id": "dec", "date": "2026-12-01"}, {"id": "act", "kind": "action", "steps": ["x"], "date": "2026-12-01"})
        sent = []
        with tempfile.TemporaryDirectory() as d:
            old = (open_loops.PATH, loops_reminder.STATE)
            loops_reminder.STATE = Path(d) / "loops-reminder.json"
            open_loops.open_items.__defaults__ = (None, self.path)
            try:
                loops_reminder.main(dt.datetime(2026, 12, 14, 12, 0).astimezone(), send=lambda m, topic: (sent.append(m), (1, []))[1])
            finally:
                open_loops.open_items.__defaults__ = (None, old[0])
                loops_reminder.STATE = old[1]
        self.assertEqual([m["tag"] for m in sent], ["loop-dec"])


class TodoStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.paths = [Path(self.tmp.name) / "web" / "todo.json", Path(self.tmp.name) / "files" / "todo.json"]
        self.store = todo.Store(self.paths)

    def tearDown(self):
        self.tmp.cleanup()

    def test_tick_untick_persist(self):
        steps = ["a", "b", "c"]
        self.assertEqual(self.store.tick("x", 2, True, steps)["steps_done"], [2])
        self.assertEqual(self.store.tick("x", 0, True, steps)["steps_done"], [0, 2])
        self.assertEqual(self.store.tick("x", 2, False, steps)["steps_done"], [0])
        self.assertEqual(todo.Store(self.paths).done_of("x", steps), [0])

    def test_reset_when_steps_change(self):
        self.store.tick("x", 1, True, ["a", "b"])
        self.assertEqual(self.store.done_of("x", ["a", "b", "c"]), [])
        self.assertEqual(self.store.tick("x", 0, True, ["a", "b", "c"])["steps_done"], [0])

    def test_prune_and_refusals(self):
        self.store.tick("x", 0, True, ["a"])
        self.store.tick("y", 0, True, ["a"], open_ids={"y"})
        self.assertEqual(set(self.store.items), {"y"})
        for iid, i, steps in (("../x", 0, ["a"]), ("x", 1, ["a"]), ("x", -1, ["a"]), ("x", "0", ["a"]), ("x", True, ["a"]), ("x", 0, [])):
            with self.assertRaises(todo.TodoError, msg=(iid, i)):
                self.store.tick(iid, i, True, steps)

    def test_annotate(self):
        self.store.tick("x", 1, True, ["a", "b"])
        loops = [{"id": "x", "kind": "action", "steps": ["a", "b"]}, {"id": "y", "kind": None, "steps": None}]
        self.store.annotate(loops)
        self.assertEqual(loops[0]["steps_done"], [1])
        self.assertNotIn("steps_done", loops[1])


TASK = "1214-100000-abcd"


@unittest.skipUnless(tl.VENV_PY.exists(), "venv de dispatch absent")
class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = s = td.Server()
        out = Path(s.tmp.name) / "pc"
        out.mkdir()
        (out / "rouge.png").write_bytes(PNG)
        (out / "notes.txt").write_text("x")
        (s.home / "files" / "pont").mkdir(parents=True)
        (s.home / "files" / "pont" / "bleu.png").write_bytes(PNG)
        (s.home / "config.json").write_text(json.dumps({
            "machines": {"labo": {"host": "local", "shell": "posix", "claude": "true", "transport": "local", "place": "Labo"}},
            "projects": {"alpha": {"machine": "labo", "path": str(s.home), "notes": "", "permission_mode": "auto"}}}), encoding="utf-8")
        d = s.home / "tasks" / TASK
        d.mkdir(parents=True)
        (d / "meta.json").write_text(json.dumps({"task_id": TASK, "project": "alpha", "machine": "labo",
                                                 "started": time.strftime("%Y-%m-%d %H:%M:%S"), "prompt_preview": "x", "seen": True}))
        (d / "prompt.txt").write_text("# Tâche\n")
        (d / "out.json").write_text(json.dumps({"type": "result", "is_error": False,
                                                "result": f"Fait.\n\nFICHIER: {out / 'rouge.png'}\nFICHIER: {out / 'notes.txt'}"}))
        (d / "exit").write_text("0")
        cls.secret = Path(s.tmp.name) / "secret.png"
        cls.secret.write_bytes(PNG)
        s.set_loops([
            td.loop("img", "Quelle couleur ?", task_id=TASK, chantier="pont", chantier_titre="Pont v2",
                    options=[{"label": "Rouge", "image": str(out / "rouge.png")}, {"label": "Bleu", "image": "h:pont/bleu.png"},
                             {"label": "Secret", "image": str(cls.secret)}, {"label": "Notes", "image": str(out / "notes.txt")},
                             {"label": "Sans"}, {"label": "Absent", "image": "h:pont/absent.png"}]),
            td.loop("nopc", "Sans tâche ?", options=[{"label": "A", "image": str(out / "rouge.png")}]),
            td.loop("act", "Tester le pont", kind="action", steps=["Ouvrir la scène", "Lancer le test"], chantier="pont"),
            td.loop("dec", "Décision simple ?"),
            {**td.loop("closed", "Fermée", kind="action", steps=["x"]), "status": "done"},
        ])
        s.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def get(self, path, headers=None):
        req = urllib.request.Request(self.srv.base + path, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def post(self, path, body, headers=None):
        req = urllib.request.Request(self.srv.base + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "X-Maestro": "1", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def state(self):
        code, body = self.get("/api/state")
        self.assertEqual(code, 200)
        return body.decode(), {l["id"]: l for l in json.loads(body)["open_loops"]}

    def img(self, iid, i, extra=""):
        return self.get(f"/api/loop/image?id={urllib.parse.quote(iid)}&i={i}{extra}")

    def test_state_fields_and_no_path(self):
        raw, st = self.state()
        self.assertEqual(st["img"]["chantier"], "pont")
        self.assertEqual([o.get("has_image") for o in st["img"]["options"]], [True, True, True, True, None, True])
        loops = json.dumps(st)  # (the task's own file list cites rouge.png: that is /api/file's business)
        self.assertNotIn("rouge.png", loops)
        self.assertNotIn("bleu.png", raw)
        self.assertNotIn("secret.png", raw)
        self.assertEqual((st["act"]["kind"], st["act"]["steps"], st["act"]["steps_done"]), ("action", ["Ouvrir la scène", "Lancer le test"], []))
        self.assertTrue(st["act"]["dsig"])  # "Marquer fait" uses the same answered mark
        self.assertNotIn("closed", st)

    def test_todo_step(self):
        self.assertEqual(self.post("/api/todo/step", {"id": "act", "i": 1, "done": True}), (200, {"ok": True, "id": "act", "steps_done": [1]}))
        self.assertEqual(self.state()[1]["act"]["steps_done"], [1])
        self.assertTrue((self.srv.layout.parent / "todo.json").exists())
        self.assertEqual(self.post("/api/todo/step", {"id": "act", "i": 1, "done": False})[1]["steps_done"], [])
        self.assertEqual(self.post("/api/todo/step", {"id": "act", "i": 2, "done": True})[0], 400)  # no step 2
        self.assertEqual(self.post("/api/todo/step", {"id": "dec", "i": 0, "done": True})[0], 404)  # a decision has no steps
        self.assertEqual(self.post("/api/todo/step", {"id": "closed", "i": 0, "done": True})[0], 404)  # closed item
        self.assertEqual(self.post("/api/todo/step", {"id": "nope", "i": 0, "done": True})[0], 404)
        self.assertEqual(self.post("/api/todo/step", {"id": "act", "i": 0, "done": True}, {"X-Maestro": "0"})[0], 403)

    def test_image_served(self):
        code, body = self.img("img", 0)  # cited by the item's task (local machine: read in place)
        self.assertEqual((code, body), (200, PNG))
        code, body = self.img("img", 1)  # h: file of the host
        self.assertEqual((code, body), (200, PNG))
        self.assertEqual(self.img("img", 1, "&thumb=1"), (200, PNG))
        code, body = self.img("img", 0, "&check=1")
        self.assertEqual((code, json.loads(body)), (200, {"ok": True, "size": len(PNG)}))

    def test_image_refused(self):
        cases = {("nope", 0): 404, ("img", 9): 404, ("img", "x"): 400, ("img", 4): 404,  # unknown id, bad index, no image
                 ("img", 2): 404,   # absolute path not cited by the task: never served
                 ("img", 3): 415,   # not a picture
                 ("img", 5): 404,   # h: file missing
                 ("nopc", 0): 404,  # path of a PC without a task
                 ("closed", 0): 404}
        for (iid, i), code in cases.items():
            self.assertEqual(self.img(iid, i)[0], code, (iid, i))
        self.assertEqual(self.get("/api/loop/image?id=img&i=0", {"Sec-Fetch-Site": "cross-site"})[0], 403)


class LayoutRoundTripTest(unittest.TestCase):
    """The new windows (ad, af, g:<message>) and a gallery box card survive the server layout (web/layout.py,
    fiches.fix_layout): nothing filters their keys, types or fields."""

    def test_aller_retour(self):
        s = td.Server()
        try:
            s.start()
            files = [{"rel": "h:pont/a.png", "name": "a.png", "ext": "png", "kind": "image"},
                     {"rel": "h:pont/b.png", "name": "b.png", "ext": "png", "kind": "image"}]
            lay = {"pos": {"ad": [100, 200], "af": [1300, 200], "g:u7": [100, 1000]}, "order": ["ad", "af", "g:u7"],
                   "wins": {"ad": {"type": "decide", "w": 1060, "h": 700, "sel": "c:pont"},
                            "af": {"type": "todo", "w": 980, "h": 640, "sel": "act", "min": True},
                            "g:u7": {"type": "gal", "msg": "u7", "files": files},
                            "box": {"type": "box", "items": [{"k": "gal", "id": "u8", "files": files, "at": 1},
                                                             {"k": "dec", "id": "l:pont", "at": 2}]}}}
            req = urllib.request.Request(s.base + "/api/layout", data=json.dumps({"c": "desktop", "layout": lay}).encode(),
                                         headers={"Content-Type": "application/json", "X-Maestro": "1"})
            urllib.request.urlopen(req, timeout=5).read()
            got = s.layout_of()
            for k in ("ad", "af", "g:u7"):
                self.assertEqual(got["wins"][k], lay["wins"][k], k)
                self.assertEqual(got["pos"][k], lay["pos"][k], k)
            self.assertEqual([it["k"] for it in got["wins"]["box"]["items"]], ["gal", "dec"])
        finally:
            s.close()


class DeskWiringTest(unittest.TestCase):
    """Without a browser: the gallery card key on the server side, and the windows wired in app.js / index.html
    (the end-to-end checks are in tests/test_chantiers_ui.py, Chromium)."""
    APP = desk_js()

    def test_cle_galerie(self):
        import boxes
        import fiches
        self.assertTrue(boxes.KEY_RE.match("g:4f1c-9a2b"))
        self.assertFalse(boxes.KEY_RE.match("g:../x"))
        self.assertEqual(fiches.item_key({"k": "gal", "id": "4f1c-9a2b", "files": []}), "g:4f1c-9a2b")
        self.assertEqual(fiches.item_key({"k": "dec", "id": "l:pont"}), "d:l:pont", "carte de décision de la boîte toujours valide")

    def test_fenetres_branchees(self):
        app = self.APP
        for fn in ("function openDecWin(", "function renderAd(", "function adSend(", "function openTodoWin(", "function renderTodo(",
                   "function todoStep(", "function openGalWin(", "function galOf("):
            self.assertIn(fn, app)
        self.assertIn("'decide', 'todo', 'gal'", app, "types gardés dans la disposition")
        self.assertNotIn("function renderDecWins(", app, "plus une fenêtre par décision")
        self.assertIn("/api/todo/step", app)
        self.assertIn("/api/loop/image", app)
        html = (HERE.parent / "web" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="c-todo"', html)

    def test_abandon_branche(self):
        """"Drop…" of a thing to do: optional why, confirmation, same answered mark as "Mark done" (registry never written)."""
        i = self.APP.index("async function todoDrop(")
        body = self.APP[i:self.APP.index("\n}", i)]
        self.assertIn("ui.af_abandon_msg", body)
        self.assertIn("(v ? i18n.t('ui.af_abandon_pourquoi', v) : '')", body, "pourquoi facultatif")
        self.assertIn("decMark(key, l.dsig)", body)
        self.assertIn("data-af-drop>", self.APP)
        self.assertIn("e.target.matches('.af-drop')) return todoDrop(", self.APP, "envoyé même sans pourquoi")
        import i18n as I
        self.assertEqual(I.t("ui.af_abandon_msg", "pont", " (jeu)", "Tester le pont") + I.t("ui.af_abandon_pourquoi", "trop cher"),
                         "Abandon : pont (jeu) — Tester le pont · Pourquoi : trop cher")
        for lg in ("fr", "en"):
            keys = json.loads((HERE.parent / "i18n" / f"{lg}.json").read_text(encoding="utf-8"))
            for k in ("ui.af_abandonner", "ui.af_pourquoi", "ui.af_confirmer_abandon", "ui.af_abandon_msg", "ui.af_abandon_pourquoi", "ui.af_marque_abandon"):
                self.assertIn(k, keys, (lg, k))

    def test_champs_a_faire(self):
        """"A question…" and "Why": the multi-line field with microphone, its styles and keys (no bare input)."""
        static = HERE.parent / "web" / "static"
        js, css = (static / "win-todo.js").read_text(encoding="utf-8"), (static / "app.css").read_text(encoding="utf-8")
        for fid in ("af-q-", "af-w-"):
            self.assertIn(f"dictField('reply', `<textarea id=\"{fid}", js)
        self.assertIn("(isPhone() && touchKb.matches)", js, "Entrée envoie, Maj+Entrée à la ligne, comme la zone de saisie")
        self.assertIn(":is(.q-reply,.q-explain) input,:is(.af-ask,.af-drop) textarea{", css, "mêmes styles que « Autre… »")

    def test_galerie_fichier_seul(self):
        """Gallery = 2 images or more of OUVRIR: lines; an image of a FICHIER: line never opens by itself."""
        i = self.APP.index("function galOf(")
        body = self.APP[i:self.APP.index("\n}", i)]
        self.assertIn("if (imgs.length < 2) return null;", body)
        self.assertIn("f.kind === 'image' && f.open", body)

    def test_photo_barre_en_haut(self):
        """Image windows (photo, gallery): header bar (fold, close) at the top like the other windows."""
        css = (HERE.parent / "web" / "static" / "app.css").read_text(encoding="utf-8")
        rule = css[css.index("html:not(.phone) .win-photo .win-bar{"):]
        rule = rule[:rule.index("}")]
        self.assertNotIn("order:", rule)

    def body(self, start):
        i = self.APP.index(start)
        return self.APP[i:self.APP.index(chr(10) + "}", i)]

    def test_radios_par_conteneur(self):
        """Host failure 2026-12-14: the hidden phone list (#questions) and the window rendered radios with the same
        name, one group per document: the list unchecked the window's preselected option."""
        self.assertIn('name="adp-${scope}-${k}"', self.body("function adBlockHtml("))
        self.assertIn("adChHtml(x, 'p')", self.APP)

    def test_liste_telephone_seulement(self):
        """Host failure 2026-12-14: on PC the hidden phone list (#questions) rendered every block a second time (6 picture
        cards for 3 options). It is rendered on the phone layout only, and again on a switch to it."""
        body = self.body("function renderQuestions(")
        self.assertLess(body.index("if (!isPhone())"), body.index("decItems()"))
        self.assertIn("phoneMQ.addEventListener?.('change', () => { if (D) { sigs.questions = null; renderQuestions(); } });", self.APP)

    def test_migration_envoyee(self):
        """An old d:<key> window dropped at restore must reach the server (not become the sync baseline)."""
        self.assertIn("layMigrated = true", self.body("function restoreWin("))
        self.assertIn("BOOT.push || layMigrated", self.body("function layoutStart("))

    def test_galerie_ordre_du_message(self):
        """Gallery in message order (the server lists FICHIER: before OUVRIR: lines)."""
        self.assertIn("text.indexOf", self.body("function galOf("))

    def test_selection_suit_la_reprise(self):
        """Worker question taken over in the registry: the selection follows it even when renderAd runs first."""
        self.assertIn("'t:' + c.task === sel", self.body("function adSel(") + self.APP[self.APP.index("function adHeir("):][:300])

    def test_ancienne_fenetre_retiree(self):
        """Migration: an old per-decision window ('decision' type) of a saved layout is dropped on restore."""
        i = self.APP.index("function restoreWin(")
        body = self.APP[i:self.APP.index("\nfunction ", i + 10)]
        self.assertIn("'decision'", body)

    def test_en_attente_ouvre_la_fenetre(self):
        """Director 2026-12-14: « En attente » opens "To decide" directly (no intermediate list under the button);
        nothing left to answer = a toast, never an empty window."""
        body = self.body("function pendGo(")
        self.assertIn("openDecWin(null)", body)
        self.assertLess(body.index("toast("), body.index("openDecWin(null)"))
        self.assertIn("pendBtn.addEventListener('click', (e) => { e.stopPropagation(); pendGo(); });", self.APP)
        css = (HERE.parent / "web" / "static" / "app.css").read_text(encoding="utf-8")
        for src, mark in ((self.APP, "function pendGo("), (css, ".adwin.ad-tray>.ad-rim{")):
            self.assertIn(mark, src)  # the absences below are not checked on the wrong text
            self.assertNotIn("pend-pop", src)
            self.assertNotIn("decKeep", src)

    def test_compteur_apres_lot(self):
        """Host failure 2026-12-14: after a chantier batch answer « En attente (n) » kept its old count until the next
        read (decAnswered quiet = no decClosed, the only caller of renderPend on that path)."""
        self.assertIn("renderPend()", self.body("async function adSend("))


if __name__ == "__main__":
    unittest.main()
