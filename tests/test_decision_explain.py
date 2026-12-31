"""Decision card: "Explain" (docs/decision-explain.md) and the free answer that keeps the card (docs/registry-desk.md): the requests kept
on the host (web/explain.py), app.py on a test port, then the page in Chromium (PC and phone). Fake data in temporary folders.
MAESTRO_SHOTS=<folder> records the screens. Run: python3 -m unittest tests.test_decision_explain"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401
import json
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "web"), str(HERE.parent / "dispatch")]
import answered  # noqa: E402
import explain  # noqa: E402
import open_loops  # noqa: E402
import test_decisions as td  # noqa: E402  (Server, loop, make_task)
import test_layout as tl  # noqa: E402

QA = {"question": "Combien ça coûte ?", "answer": "Rien de **plus**.", "at": "2026-01-02 10:00"}


def ex(q, a="Réponse", at="2026-01-02 10:00"):
    return {"question": q, "answer": a, "at": at}


class StoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = [1_800_000_000.0]
        self.paths = [Path(tmp.name) / d / "explain.json" for d in ("web", "files")]
        self.store = explain.Store(self.paths, clock=lambda: self.now[0])

    def row(self, explanations=(), **kw):
        r = {"id": "a", "kind": None, "explanations": list(explanations), **kw}
        self.store.annotate([r], [])
        return [a["q"] for a in r["asks"]], r["explained"]

    def ask(self, q, given=(), key="l:a"):
        self.now[0] += 1
        self.store.ask(key, q, given, {"a"})

    def test_waits_until_the_answer(self):
        self.assertEqual(self.row(), ([], None))
        self.ask("Combien ?")
        self.ask("combien  ?")  # same request, sent twice
        self.assertEqual(self.row()[0], ["Combien ?"])
        waits, new = self.row([ex("Combien ?")])
        self.assertEqual(waits, [])
        self.assertEqual(new, explain.sig(ex("Combien ?")))
        self.store.see("l:a", new, {"a"})
        self.assertEqual(self.row([ex("Combien ?")]), ([], None))
        self.ask("Et après ?", [ex("Combien ?")])
        self.assertEqual(self.row([ex("Combien ?")]), (["Et après ?"], None))
        again = explain.Store(self.paths)  # after a restart
        r = {"id": "a", "explanations": [ex("Combien ?")]}
        again.annotate([r], [])
        self.assertEqual([a["q"] for a in r["asks"]], ["Et après ?"])

    def test_several_requests(self):
        self.ask("Un ?")
        self.ask("Deux ?")
        self.assertEqual(self.row([ex("Un ?")])[0], ["Deux ?"])          # the second one still waits
        self.assertEqual(self.row([ex("Deux ?")])[0], [])                # answered last: the ones before are settled
        self.assertEqual(self.row([ex("Un et deux, reformulé")])[0], [])  # never stuck on the words

    def test_question_of_a_task_followed_into_its_item(self):
        self.ask("Pourquoi ?", key="t:k")
        t = {"id": "k", "state": "needs_input", "answered": False}
        self.store.annotate([], [t])
        self.assertEqual([a["q"] for a in t["asks"]], ["Pourquoi ?"])
        self.assertEqual(self.row(task_id="k")[0], ["Pourquoi ?"])
        self.assertEqual(self.row([ex("Pourquoi ?")], task_id="k")[0], [])

    def test_pruned_refused_and_things_to_do_left_alone(self):
        self.ask("Un ?")
        self.store.ask("l:b", "Q", (), {"b"})
        self.assertEqual(set(self.store.items), {"l:b"})
        for key, sig in (("x:a", "0" * 16), ("l:a", "zz"), (None, None)):
            with self.assertRaises(answered.AnsweredError):
                self.store.see(key, sig)
        r = {"id": "b", "kind": "action"}
        self.store.annotate([r], [])
        self.assertNotIn("asks", r)


class RegistryTest(unittest.TestCase):
    def test_read_and_fingerprint(self):
        got = open_loops.explanations_of({"explanations": [QA, "texte", {"question": "sans réponse"}, {"answer": " seule "}]})
        self.assertEqual(got, [QA, {"question": "", "answer": "seule", "at": ""}])
        self.assertEqual(open_loops.explanations_of({"explanations": "texte"}), [])
        self.assertEqual(len(open_loops.explanations_of({"explanations": [QA] * 50})), open_loops.MAX_EXPLANATIONS)
        it = {"question": "Q", "options": None}
        self.assertEqual(answered.loop_sig(it), answered.loop_sig({**it, "explanations": [QA], "asked_again": None}))
        self.assertNotEqual(answered.loop_sig(it), answered.loop_sig({**it, "asked_again": "2026-01-02 10:00:00"}))


@unittest.skipUnless(tl.VENV_PY.exists(), "venv de dispatch absent")
class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = td.Server()
        cls.task = td.make_task(cls.srv.home, 1, "QUESTION: Quel port ? A : 8080 — habituel / B : 9000 — libre")
        cls.srv.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def setUp(self):
        self.srv.set_loops([td.loop("a", "Faut-il A ?", options=["Oui", "Non"])])

    def state(self):
        with urllib.request.urlopen(self.srv.base + "/api/state", timeout=10) as r:
            return json.loads(r.read())

    def item(self, iid="a"):
        return next(x for x in self.state()["open_loops"] if x["id"] == iid)

    def post(self, path, body):
        req = urllib.request.Request(self.srv.base + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "X-Maestro": "1"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def queue(self):
        f = self.srv.layout.parent / "answer-queue.json"
        return [x["text"] for x in json.loads(f.read_text(encoding="utf-8"))["items"]] if f.exists() else []

    def test_a_request_is_not_an_answer(self):
        code, _ = self.post("/api/send", {"text": "[explication demandée] a : combien ?", "explain": {"key": "l:a", "q": "combien ?"}})
        self.assertEqual(code, 200)
        self.assertIn("[explication demandée] a : combien ?", self.queue())  # kept for the end of the turn, like an answer
        it = self.item()
        self.assertEqual(([a["q"] for a in it["asks"]], it["answered_at"], it["free"], it["explained"]), (["combien ?"], None, None, None))
        # the choices still work: the card was not answered
        self.assertEqual(self.post("/api/send", {"text": "Décision a : A", "answer": True, "cards": [{"key": "l:a", "sig": it["dsig"]}]})[0], 200)
        # the Producer writes the explanation: same fingerprint, no longer waiting, flagged until seen
        self.srv.set_loops([td.loop("a", "Faut-il A ?", options=["Oui", "Non"], explanations=[ex("combien ?")])])
        now = self.item()
        self.assertEqual((now["dsig"], now["asks"]), (it["dsig"], []))
        self.assertEqual(self.post("/api/decision/explained", {"key": "l:a", "sig": now["explained"]})[0], 200)
        self.assertIsNone(self.item()["explained"])

    def test_refused(self):
        n = len(self.queue())
        for bad in ({"key": "l:closed", "q": "?"}, {"key": "l:a", "q": " "}, {"key": "../a", "q": "?"}):
            self.assertEqual(self.post("/api/send", {"text": "x", "explain": bad})[0], 400, bad)
        self.assertEqual(len(self.queue()), n)

    def test_question_of_a_task(self):
        self.assertEqual(self.post("/api/send", {"text": "[explication demandée] tâche", "explain": {"key": "t:" + self.task, "q": "pourquoi ?"}})[0], 200)
        row = next(t for t in self.state()["tasks"] if t["id"] == self.task)
        self.assertEqual([a["q"] for a in row["asks"]], ["pourquoi ?"])
        self.assertIsNone(row["answered_at"])
        self.srv.set_loops([td.loop("port", "Quel port ?", task_id=self.task)])
        self.assertEqual([a["q"] for a in self.item("port")["asks"]], ["pourquoi ?"])

    def test_free_answer_then_a_choice(self):
        self.srv.set_loops([td.loop("libre", "Faut-il B ?", options=["Oui", "Non"])])
        sig = self.item("libre")["dsig"]
        code, a = self.post("/api/decision/answered", {"key": "l:libre", "sig": sig, "free": "Je ne sais pas"})
        self.assertEqual(code, 200)
        it = self.item("libre")
        self.assertEqual((it["free"], it["answered_at"]), ("Je ne sais pas", a["at"]))
        send = lambda **kw: self.post("/api/send", {"text": f"Décision libre : A {kw}", "answer": True, "cards": [{"key": "l:libre", "sig": sig, **kw}]})[0]  # noqa: E731
        self.assertEqual(send(), 400)              # page that does not know of the free answer
        self.assertEqual(send(at=a["at"]), 200)    # page that shows it
        self.post("/api/decision/answered", {"key": "l:libre", "sig": sig})
        it = self.item("libre")
        self.assertEqual((it["free"], bool(it["answered_at"])), (None, True))
        self.assertEqual(send(at=it["answered_at"]), 400)  # a choice is final


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class PageTest(td.TestFenetresDecisions):
    """Same desk as tests/test_decisions.py; its own tests are not run again here."""
    PANE = "[data-obj='ad'] .ad-pane"

    def sel(self, css, root=None):
        return f"document.querySelector({json.dumps((root or self.PANE) + ' ' + css)})"

    def real_marks(self):
        """/api/send faked by the page: what the desk keeps of a request is asked to the server itself."""
        self.b.js("""(() => { const f = window.fetch; window.__bodies = []; window.fetch = (u, o) => {
          if (u === '/api/send') window.__bodies.push(JSON.parse(o.body)); return f(u, o); }; })()""")

    def explain_on_server(self, body):
        req = urllib.request.Request(self.s.base + "/api/send", data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "X-Maestro": "1"})
        self.assertEqual(urllib.request.urlopen(req, timeout=5).status, 200)

    def answer_item(self, iid, *explanations):
        self.s.set_loops([dict(i, explanations=list(explanations)) if i["id"] == iid else i for i in json.loads(self.s.loops.read_text())["items"]])

    def states(self):
        """What each view says of the question of q1 (item base-site): "To decide", counter, state in the task list, PC card."""
        return self.b.js(f"""(() => {{ const t = D.tasks.find((x) => x.id === '{self.q1}');
          return [adItems().some((c) => c.key === 'l:base-site'), pendCounts().n, STATES[stateKey(t)][0], taskAsks(t)]; }})()""")

    def test_explain_on_a_pc(self):
        b = self.b
        self.load()
        self.real_marks()
        b.wait("!!document.querySelector(\"[data-ad-sel='l:base-site']\")", 20)
        self.pick("l:base-site")
        self.assertEqual(self.states(), [True, 5, "À DÉCIDER", True])
        self.assertTrue(b.js(self.sel(".q-explain") + ".hidden"))
        # a real press: the window opened on its own, it takes the focus only after one (focusGuard)
        b.js(self.sel("[data-explain]") + ".dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}))")
        b.js(self.sel("[data-explain]") + ".click()")
        self.assertFalse(b.js(self.sel(".q-explain") + ".hidden"))
        self.assertEqual(b.js("document.activeElement.id"), "x-base-site")
        self.shot("expliquer-pc-champ.png", fit=True)
        # sent empty: "more details"; the card stays, its choices too
        b.js(self.sel(".q-explain") + ".requestSubmit()")
        b.wait("window.__sent.length === 1", 5)
        self.assertEqual(b.js("window.__sent[0]"), "[explication demandée] Ce n’est pas une réponse : rien n’est décidé.\nÉlément : base-site (site-web)\n"
                         f"Tâche : {self.q1}\nDemande : Donne-moi plus de détails.")
        body = b.js("window.__bodies[0]")
        self.assertEqual((body.get("answer"), body["explain"]), (None, {"key": "l:base-site", "q": "Donne-moi plus de détails."}))
        self.explain_on_server(body)
        b.wait(self.sel(".dx") + "?.textContent.includes('Explication demandée')", 5)
        time.sleep(3)  # after the reads of the state
        self.assertIn("Donne-moi plus de détails.", b.js(self.sel(".dx") + ".textContent"))
        self.assertIn("Explication demandée", b.js("document.querySelector(\"[data-ad-sel='l:base-site']\").textContent"))
        self.assertTrue(b.js(self.sel(".q-explain") + ".hidden"))
        self.assertFalse(b.js(self.sel("[data-send-pick]") + ".disabled"))
        self.assertEqual(self.states(), [True, 5, "À DÉCIDER", True])
        self.shot("expliquer-pc-demandee.png", fit=True)
        # the answers of the Producer: the last one in sight, above the choices, the others folded; flagged until a gesture
        self.answer_item("base-site", ex("Et la sauvegarde ?", "Une copie du fichier suffit."),
                         ex("Donne-moi plus de détails.", "**SQLite** : un seul fichier, rien à installer.\n\n- Postgres : un service de plus à tenir à jour", "2026-01-02 11:00"))
        b.wait(self.sel(".dx.new") + "?.textContent.includes('Nouvelle explication')", 10)
        self.assertEqual(b.js(f"document.querySelectorAll(\"{self.PANE} .dx\").length"), 1, "la marque « demandée » est partie")
        self.assertTrue(b.js(f"{self.sel('.dx strong')} && {self.sel('.dx')}.getBoundingClientRect().bottom <= {self.sel('.bv-opts')}.getBoundingClientRect().top"))
        self.assertFalse(b.js(self.sel(".dx details") + ".open"))
        self.assertIn("Échanges précédents (1)", b.js(self.sel(".dx summary") + ".textContent"))
        self.assertTrue(b.js("document.getElementById('c-pend').textContent.endsWith('•')"))
        self.shot("expliquer-pc-recue.png", fit=True)
        b.js(self.sel(".bv-t") + ".dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}))")
        b.wait(f"!{self.sel('.dx.new')} && !!{self.sel('.dx')}", 8)
        self.assertNotIn("Nouvelle explication", b.js("document.querySelector(\"[data-ad-sel='l:base-site']\").textContent"))
        # an option answers as before: out of every view
        b.js(self.sel("[data-send-pick]") + ".click()")
        b.wait("!document.querySelector(\"[data-ad-sel='l:base-site']\")", 5)
        self.assertEqual(self.states(), [False, 4, "RÉPONSE ENVOYÉE", False])
        self.assertEqual(b.js("window.__errs"), [])

    def test_free_answer_same_in_every_view(self):
        """Case of 2026-12-31: a question typed in « Autre… » took the card out while the task list still said « À DÉCIDER »."""
        b = self.b
        self.load()
        b.wait("!!document.querySelector(\"[data-ad-sel='l:base-site']\")", 20)
        self.pick("l:base-site")
        b.js(self.sel("[data-other]") + ".click()")
        b.js(f"{self.sel('.q-reply input')}.value = 'Quelle différence ?'; {self.sel('.bv-act .hot')}.click()")
        b.wait(self.sel(".dx") + "?.textContent.includes('Réponse envoyée, en attente')", 5)
        self.shot("autre-pc-envoyee.png", fit=True)
        self.assertEqual(self.states(), [True, 5, "RÉPONSE ENVOYÉE", True])
        self.load()  # another browser, or a reload
        b.wait("typeof D === 'object' && !!D", 10)
        self.assertEqual(self.states(), [True, 5, "RÉPONSE ENVOYÉE", True])
        # item closed: gone everywhere, the question of the task does not come back
        self.s.set_loops([i for i in json.loads(self.s.loops.read_text())["items"] if i["id"] != "base-site"])
        b.wait("!decItems().some((c) => c.key === 'l:base-site')", 10)
        self.assertFalse(b.js(f"adItems().some((c) => c.key === 't:{self.q1}')"))
        self.assertEqual(b.js("window.__errs"), [])

    def test_on_a_phone(self):
        b = self.b
        self.load(390, 844, mobile=True)
        self.real_marks()
        b.wait("document.getElementById('ph-q').hidden === false")
        self.phone_open("l:base-site")
        card = "#ph-body [data-card='l:base-site']"
        b.js(self.sel("[data-explain]", card) + ".click()")
        self.shot("expliquer-telephone-champ.png")
        inside = f"[...document.querySelectorAll(\"{card} .bv-act .key, {card} .q-explain:not([hidden]) *\")].every((e) => e.getBoundingClientRect().right <= 391)"
        self.assertTrue(b.js(inside) and b.js("document.documentElement.scrollWidth <= 390"))
        b.screen(360, 740, True)  # narrow phone: the three buttons and the field still fit
        time.sleep(0.5)
        self.assertTrue(b.js(inside.replace("391", "361")) and b.js("document.documentElement.scrollWidth <= 360"))
        self.shot("expliquer-telephone-etroit.png")
        b.screen(390, 844, True)
        b.js(f"{self.sel('.q-explain input', card)}.value = 'Laquelle est la plus sûre ?'; {self.sel('.q-explain', card)}.requestSubmit()")
        b.wait("window.__bodies.length === 1", 5)
        self.explain_on_server(b.js("window.__bodies[0]"))
        b.wait(self.sel(".dx", card) + "?.textContent.includes('Laquelle est la plus sûre ?')", 5)
        self.assertEqual(b.js("document.querySelector('#ph-q b').textContent"), "5")
        self.answer_item("base-site", ex("Laquelle est la plus sûre ?", "Les deux se valent ici."))
        b.wait(self.sel(".dx.new", card) + "?.textContent.includes('Les deux se valent ici.')", 10)
        time.sleep(0.4)
        self.shot("expliquer-telephone-recue.png")
        b.js("document.getElementById('ph-back').click()")
        b.wait("document.querySelector(\"#ph-body [data-ad-sel='l:base-site'] .dx-tag\")?.textContent === 'Nouvelle explication'", 5)
        self.shot("expliquer-telephone-liste.png")
        self.assertEqual(b.js("window.__errs"), [])


for _name in [n for n in dir(td.TestFenetresDecisions) if n.startswith("test_")]:
    if _name not in PageTest.__dict__:
        setattr(PageTest, _name, None)  # inherited: run by tests/test_decisions.py


if __name__ == "__main__":
    unittest.main()
