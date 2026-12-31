"""Decision card of a report on the dispatch side (docs/decision-card.md): report sent back to its lead once at most
(core.card_return, events.card_pass), question filed in the registry from the task (core.decision), first card shown again when
the send-back fails (web/task_view.py _answers). Temporary folders; the worker is never started (launch_local replaced).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_card_return"""
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from tests.core_names import follow_parts

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
_TMP = tempfile.TemporaryDirectory(prefix="card-return-")
HOME = Path(_TMP.name)
LOOPS = HOME / "maestro" / "open-loops.json"
LOOPS.parent.mkdir()
os.environ.update(DISPATCH_HOME=str(HOME / ".dispatch"), MAESTRO_OPEN_LOOPS=str(LOOPS))
sys.path[:0] = [str(HERE), str(ROOT / "web"), str(ROOT / "dispatch")]
import lang_fr  # noqa: E402,F401
import core  # noqa: E402
import decision_card as dc  # noqa: E402
import events  # noqa: E402
import open_loops  # noqa: E402
follow_parts(core)

GOOD = "Fait.\nQUESTION: Quel fond ?\nA : Clair — se lit au soleil (recommandé)\nB : Sombre — repose les yeux"
BAD = "Fait.\nQUESTION: Quel fond ?\nA : Clair (recommandé)\nB : Sombre — repose les yeux (recommandé)"
_n = 0


def png(name, w=16, h=9):
    p = HOME / "out" / name
    p.parent.mkdir(exist_ok=True)
    p.write_bytes(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II", w, h))
    return p


class Base(unittest.TestCase):
    def setUp(self):
        global _n
        _n += 1
        core.TASKS = HOME / ".dispatch" / f"tasks{_n}"
        core.TASKS.mkdir(parents=True)
        core.CONFIG.write_text(json.dumps({"machines": {"pc": {"transport": "local", "claude": "true", "account": "Personal"}},
                                           "projects": {"site": {"machine": "pc", "path": str(HOME)}}}), encoding="utf-8")
        self.loops()
        self.sent = []
        for name, fn in (("launch_local", lambda d, tid, *a: self.sent.append(tid) or {"pid": None, "unit": "none"}),
                         ("_launcher_alive", lambda meta: True), ("reach_check", lambda *a: None)):
            p = mock.patch.object(core, name, fn)
            p.start()
            self.addCleanup(p.stop)
        for f in ("web", "files"):
            (core.HOME / f / "answered.json").unlink(missing_ok=True)

    def loops(self, *items):
        LOOPS.write_text(json.dumps({"items": list(items)}), encoding="utf-8")
        os.environ["MAESTRO_OPEN_LOOPS"] = str(LOOPS)
        core._engine_module("registry_upkeep").LOOPS = LOOPS

    def items(self):
        return {i["id"]: i for i in json.loads(LOOPS.read_text(encoding="utf-8"))["items"]}

    def end(self, tid, text, code="0"):
        d = core.TASKS / tid
        (d / "out.json").write_text(json.dumps({"type": "result", "subtype": "success", "result": text, "num_turns": 3, "duration_api_ms": 1,
                                                "session_id": core.read_meta(d)["session_id"]}) + "\n", encoding="utf-8")
        (d / "exit").write_text(code)
        return tid

    def ask(self, text):
        return self.end(core.launch("site", "# Fond\nfais")["task_id"], text)

    def prompt(self, tid):
        return (core.TASKS / tid / "prompt.txt").read_text(encoding="utf-8")

    def answered(self):
        import app
        with mock.patch.object(app.task_view, "dispatch", core):
            return {t["id"]: t["answered"] for t in app.list_tasks()}


class Faults(Base):
    def faults(self, text):
        d = core.TASKS / self.ask(text)
        return core.card_faults(*core.card_of(d, core.read_meta(d), text))

    def test_none(self):
        self.assertEqual(self.faults(GOOD), [])
        a, b = png("a.png"), png("b.png")
        self.assertEqual(self.faults(f"{GOOD}\nFICHIER A: {a} | jour\nFICHIER B: {b} | jour"), [])

    def test_corrected_or_minor_not_sent_back(self):
        a = png("a.png")
        self.assertEqual(self.faults(GOOD.replace("A : Clair", "A : A · Clair")), [])
        self.assertEqual(self.faults(f"{GOOD}\nFICHIER A: {a}"), [])  # one picture only: shown above the options
        self.assertEqual(self.faults(GOOD + "".join(f"\nFICHIER: {png(f'x{i}.png')}" for i in range(6))), [])  # captions, number

    def test_each(self):
        a, b, wide = png("a.png"), png("b.png"), png("w.png", 40, 9)
        three = GOOD + "\nC : Gris — neutre"
        many = "QUESTION: Lequel ?\n" + "\n".join(f"{k} : Choix {k} — effet {k}" for k in "ABCDEF")
        for text, words in ((BAD, ["Conséquence absente : A", "Plusieurs recommandations : A, B"]),
                            (f"{three}\nFICHIER A: {a}\nFICHIER B: {b}", ["Image manquante pour C"]),
                            (f"{GOOD}\nFICHIER planche AC: {a}", ["lettres de la planche"]),
                            (f"{GOOD}\nFICHIER A: {a} | jour\nFICHIER B: {b} | nuit", ["A = jour; B = nuit"]),
                            (f"{GOOD}\nFICHIER A: {a}\nFICHIER B: {wide}", ["5 % : A, B"]),
                            (f"{GOOD}\nFICHIER A: {a}\nFICHIER B: {HOME}/out/gone.png", ["gone.png : "]),
                            (many, ["Plus de 5 options"])):
            got = self.faults(text)
            self.assertEqual(len(got), len(words), got)
            for w, g in zip(words, got):
                self.assertIn(w, g)

    def test_heads_over_ssh(self):
        """Picture sizes read on the PC: one line per file, a file not read says nothing."""
        head = png("a.png").read_bytes()
        import base64
        seen = []

        def run(cmd, timeout):
            seen.append(cmd[-1])
            return subprocess.CompletedProcess(cmd, 0, f"0 {base64.b64encode(head).decode()}\r\n1 \r\n", "")
        for shell in ("cmd", "posix"):
            with mock.patch.object(core, "_probe_run", run):
                got = core.probe_heads({"host": "pc", "shell": shell}, ["C:\\a.png", "C:\\b.png"])
            self.assertEqual(got, [head, b""])
        self.assertLess(len(seen[0]), 8000)
        with mock.patch.object(core, "_probe_run", run):
            core.probe_heads({"host": "pc", "shell": "cmd"}, [f"C:\\{'x' * 390}{i}.png" for i in range(4)])
        self.assertTrue(all(len(c) < 8000 for c in seen))
        with mock.patch.object(core, "_probe_run", side_effect=OSError):
            self.assertEqual(core.probe_heads({"host": "pc"}, ["/a"]), [b""])

    def test_heads_posix_command(self):
        """The command really run by a Linux worker."""
        a = png("it's a.png")
        with mock.patch.object(core, "_probe_run", lambda cmd, t: subprocess.run(["sh", "-c", cmd[-1]], capture_output=True, text=True)):
            got = core.probe_heads({"host": "pc", "shell": "posix"}, [str(a), str(HOME / "none.png")])
        self.assertEqual([dc.picture_size(x) for x in got], [(16, 9), None])


class Once(Base):
    def test_sent_back_once(self):
        tid = self.ask(BAD)
        mark = core.card_return(tid)
        new = mark["to"]
        self.assertEqual(self.sent, [tid, new])
        meta = core.read_meta(core.TASKS / new)
        self.assertEqual((meta["card_return"], meta["parent"], meta["session_id"]), (tid, tid, core.read_meta(core.TASKS / tid)["session_id"]))
        for f in mark["faults"]:
            self.assertIn(f"- {f}\n", self.prompt(new))
        self.assertEqual(core.card_return(tid)["to"], new)
        self.end(new, BAD)  # still wrong: shown as it is
        self.assertFalse((core.TASKS / new / core.CARD_DUE).exists())
        core.card_return(new)
        for _ in range(3):
            events.card_pass({}, time.time())
        self.assertEqual(len(self.sent), 2)

    def test_service_pass(self):
        ok, bad, done = self.ask(GOOD), self.ask(BAD), self.ask("Fini.")
        with mock.patch.object(events, "CARD_CHECK", core.card_return):
            seen = [events.card_pass({}, 0) for _ in range(4)]
        self.assertEqual(sorted(x for x in seen if x), sorted([ok, bad, done]))
        self.assertEqual(len(self.sent), 4)
        self.assertTrue(core.card_mark(core.TASKS / ok)["ok"])

    def test_check_that_crashes_is_not_repeated(self):
        tid = self.ask(BAD)
        with mock.patch.object(events, "CARD_CHECK", side_effect=RuntimeError("x")):
            with self.assertRaises(RuntimeError):
                events.card_pass({}, 0)
        self.assertIsNone(events.card_pass({}, 0))
        self.assertNotIn("to", core.card_return(tid))
        # cut right after it was taken: the same
        tid = self.ask(BAD)
        os.rename(core.TASKS / tid / core.CARD_DUE, core.TASKS / tid / core.CARD_MARK)
        self.assertNotIn("to", core.card_return(tid))
        self.assertEqual(len(self.sent), 2)

    def test_older_sessions(self):
        """Session started before the format existed: neither its report nor those of its continuations."""
        tid = self.ask(BAD)
        d = core.TASKS / tid
        (d / core.CARD_DUE).unlink()
        core.write_meta(d, {k: v for k, v in core.read_meta(d).items() if k != "card_format"})
        self.assertEqual(core.card_return(tid), {})
        nxt = core.resume(tid, "B")["task_id"]
        self.assertFalse((core.TASKS / nxt / core.CARD_DUE).exists())

    def test_new_question_of_the_session(self):
        tid = self.ask(GOOD)
        core.card_return(tid)
        nxt = self.end(core.resume(tid, "B")["task_id"], BAD)
        self.assertIn("to", core.card_return(nxt))

    def test_not_after_an_answer(self):
        cont = self.ask(BAD)
        core.resume(cont, "B")
        self.assertIn("continued", core.card_return(cont)["why"])
        tid = self.ask(BAD)
        core.dismiss_question(tid)
        self.assertEqual(core.card_return(tid)["why"], "ValueError: dismissed")
        tid = self.ask(BAD)
        (core.HOME / "files").mkdir(exist_ok=True)
        (core.HOME / "files" / "answered.json").write_text(json.dumps({"items": {f"t:{tid}": {"at": 1, "sig": "0" * 16}}}))
        self.assertIn("answered on the desk", core.card_return(tid)["why"])
        tid = self.ask(BAD)
        self.loops({"id": "x", "status": "open", "task_id": tid})
        self.assertIn("registry", core.card_return(tid)["why"])

    def test_answer_during_the_check(self):
        tid = self.ask(BAD)
        real = core.card_of

        def slow(*a):
            core.resume(tid, "B")
            return real(*a)
        with mock.patch.object(core, "card_of", slow):
            self.assertIn("continued", core.card_return(tid)["why"])
        self.assertEqual(len(self.sent), 2)

    def test_refusals(self):
        """Freeze, quota that would queue, cost, hard limit: nothing sent nor queued, never tried again."""
        def freeze():
            self.loops({"id": "g", "status": "todo", "freeze": "personal"})
            return mock.patch.object(core, "_none", None, create=True)
        cases = {"freeze": freeze,
                 "quota": lambda: mock.patch.object(core, "quota_route", lambda *a, **k: {"action": "queue", "why": "plein"}),
                 "cost": lambda: mock.patch.object(core, "cost_guard", lambda *a, **k: "trop cher"),
                 "limit": lambda: mock.patch.object(core, "survival_state", lambda *a: {"active": False, "blocked": True, "why": "90 %"})}
        for name, make in cases.items():
            with self.subTest(name):
                self.loops()
                tid = self.ask(BAD)
                before = len(list(core.TASKS.iterdir()))
                with mock.patch.object(core, "producer_account", lambda *a: "Personal"), make():
                    self.assertTrue(core.card_return(tid)["why"])
                self.loops()
                self.assertNotIn("to", core.card_return(tid))
                self.assertEqual(len(list(core.TASKS.iterdir())), before)
                self.assertFalse(self.answered()[tid])

    def test_cut_then_resumed(self):
        """Hard limit during the send-back: its continuation is the same send-back, never a second one."""
        tid = self.ask(BAD)
        new = core.card_return(tid)["to"]
        with mock.patch.object(core, "stop_worker", lambda m: True), mock.patch.object(core, "stop_remote", lambda d, m: (True, "")):
            q = core.survival_cut(core.load_config(), new, {"account": "Personal", "why": "95 %"})["requeued"]
        self.assertTrue(self.answered()[tid])  # in the queue: the first card does not come back meanwhile
        core.start_queued(q)
        self.assertEqual(self.sent[-1], q)
        self.assertEqual(core.read_meta(core.TASKS / q)["card_return"], tid)
        self.assertTrue(self.answered()[tid])
        self.end(q, BAD)
        self.assertEqual(core.card_return(q), {})
        self.assertEqual(core.card_latest(tid), q)
        self.assertEqual((self.answered()[tid], self.answered()[q]), (True, False))


class Shown(Base):
    def test_first_card_comes_back(self):
        tid = self.ask(BAD)
        new = core.card_return(tid)["to"]
        self.assertIn(new, core.tasks())
        self.assertIn(f"attends {new}", core.task_result(tid))
        self.assertTrue(self.answered()[tid])  # while the lead corrects it
        self.end(new, "", code="1")
        self.assertFalse(self.answered()[tid])
        self.end(new, "Corrigé.")  # finished without a question
        self.assertFalse(self.answered()[tid])
        self.assertEqual(core.card_answered(tid), "")
        self.end(new, GOOD)
        self.assertEqual((self.answered()[tid], self.answered()[new]), (True, False))

    def test_answer_given_to_the_send_back(self):
        tid = self.ask(BAD)
        new = core.card_return(tid)["to"]
        core.slip(new, "B", desk=True)
        (core.TASKS / new / "inbox.read").write_text("1\n2\n")
        self.end(new, "Fait en B.")
        self.assertTrue(self.answered()[tid])

    def test_answer_to_a_send_back_that_ended_without_a_question(self):
        for text, code in (("", "1"), ("Corrigé.", "0")):
            tid = self.ask(BAD)
            new = core.card_return(tid)["to"]
            self.end(new, text, code)
            self.assertFalse(self.answered()[tid])
            self.end(core.resume(new, "B")["task_id"], "Fait en B.")
            self.assertTrue(self.answered()[tid])
            with self.assertRaisesRegex(ValueError, "Rien créé"):
                core.decision(tid, "Fond")

    def test_older_rows(self):
        import app
        tid = self.ask(BAD)
        new = core.card_return(tid)["to"]

        def row():
            with mock.patch.object(app.task_view, "dispatch", core):
                return {r["id"]: r for r in app.older_tasks([], app.task_dirs(), limit=0)}[tid]
        self.assertTrue(row()["answered"])
        self.end(new, "", code="1")
        self.assertFalse(row()["answered"])


class Decision(Base):
    def card(self, iid):
        import cards
        import files
        rows = [r for r in open_loops.open_items(path=LOOPS) if r["id"] == iid]
        with mock.patch.object(open_loops, "PATH", LOOPS):
            cards.Cards(core, files.Cache(HOME / "files")).annotate(rows, [])
        return rows[0]["card"]

    def same(self, text, question=""):
        tid = self.ask(text)
        core.decision(tid, "Fond du site", question)
        d = core.TASKS / tid
        want, got = core.card_of(d, core.read_meta(d), text)[0], self.card(f"q-{tid}")
        view = lambda c: (c["model"], c["recommended"], [(o["key"], o["label"], o["description"], o["mark"], [(v["caption"], v["name"]) for v in o["views"]])  # noqa: E731
                                                         for o in c["options"]], [b["letters"] for b in c["boards"]], [d["code"] for d in c["defects"]])
        self.assertEqual(view(got), view(want))
        return self.items()[f"q-{tid}"], tid

    def test_same_card_as_the_report(self):
        a, b = png("a.png"), png("b.png")
        it, tid = self.same(f"{GOOD}\nC : Gris — neutre (non essayé)\nFICHIER A: {a} | jour\nFICHIER B: {b} | jour", "On garde quel fond ?")
        self.assertEqual((it["label"], it["status"], it["project"], it["machine"], it["task_id"]), ("Fond du site", "open", "site", "pc", tid))
        self.assertTrue(it["question"].startswith("On garde quel fond ?\nA : Clair"))
        self.assertNotIn("options", it)
        self.same("QUESTION: Lequel ?\nB : Bleu — froid\nA : Rouge — chaud (recommandé)", "Quelle couleur ?")
        self.same("QUESTION: Lequel ?\n1) Bleu — froid\n2) Rouge — chaud", "Quelle couleur ?")
        self.same(f"{GOOD}\nFICHIER planche AB: {a}")
        # recommendation written in the words that are replaced: kept
        it, _ = self.same("QUESTION: Lequel ? Recommandation : B.\nA : Rouge — chaud\nB : Bleu — froid", "Quelle couleur ?")
        self.assertEqual(it["recommended"], "B")

    def test_open_question(self):
        tid = self.ask("QUESTION: Quel nom ?")
        core.decision(tid, "Nom")
        self.assertEqual(self.items()[f"q-{tid}"]["question"], "Quel nom ?")

    def test_bounds(self):
        tid = self.ask(GOOD)
        for args in (("",), ("x" * 41,), ("ok", "x" * 301), ("ok", "Lequel ?\nA : Autre — x\nB : Chose — y"), ("ok", "", "../x")):
            with self.assertRaises(ValueError):
                core.decision(tid, *args)
        self.assertEqual(self.items(), {})
        for tid in (self.ask("Fini."), core.launch("site", "# x")["task_id"]):
            with self.assertRaises(ValueError):
                core.decision(tid, "Titre")
        tid = self.ask(GOOD)
        core.resume(tid, "B")
        with self.assertRaisesRegex(ValueError, "continued"):
            core.decision(tid, "Titre")
        self.assertEqual(self.items(), {})

    def test_completes_an_item(self):
        tid = self.ask(GOOD)
        self.loops({"id": "keep", "status": "todo"}, {"id": "fond", "status": "open", "task_id": tid, "chantier": "site", "question": "?",
                                                     "asked_at": "2026-01-01", "options": [{"label": "vieux"}], "recommended": 0})
        core.decision(tid, "Fond", "Quel fond garder ?")
        got = self.items()
        self.assertEqual(list(got), ["keep", "fond"])
        self.assertEqual((got["fond"]["chantier"], got["fond"]["asked_at"], got["fond"]["recommended"]), ("site", "2026-01-01", "A"))
        self.assertNotIn("options", got["fond"])
        core.decision(tid, "Fond")  # again: still one item
        self.assertEqual(len(self.items()), 2)

    def desk(self, name, items):
        (core.HOME / "web").mkdir(exist_ok=True)
        f = core.HOME / "web" / name
        f.write_text(json.dumps({"items": items}), encoding="utf-8")
        self.addCleanup(f.unlink, missing_ok=True)

    def test_asked_again_while_nothing_went_to_the_lead(self):
        """Answered on the desk, nothing decided (case of 2026-12-31): the question can be filed; the same words asked again on an
        item already answered are a new question; once the task went on, refused as before."""
        import answered
        tid = self.ask(GOOD)
        self.desk("answered.json", {f"t:{tid}": {"at": 1, "sig": "0" * 16}})
        core.decision(tid, "Fond")
        iid = f"q-{tid}"
        self.assertNotIn("asked_again", self.items()[iid])
        before = answered.loop_sig(open_loops.open_items(path=LOOPS)[0])
        self.desk("answered.json", {f"l:{iid}": {"at": 1, "sig": before}, f"t:{tid}": {"at": 1, "sig": "0" * 16}})
        core.decision(tid, "Fond")
        self.assertNotEqual(answered.loop_sig(open_loops.open_items(path=LOOPS)[0]), before)
        core.resume(tid, "A")
        with self.assertRaisesRegex(ValueError, "Rien créé"):
            core.decision(tid, "Fond")

    def test_answer_on_its_way(self):
        """An answer that the Producer has not received yet: nothing filed over it. A request for an explanation is no answer."""
        tid = self.ask(GOOD)
        self.desk("answer-queue.json", [{"text": f"[explication demandée] Ce n’est pas une réponse.\nÉlément : aucun\nTâche : {tid}\nDemande : ?"},
                                        {"text": "Décision en attente autre (site) : A — Oui"}])
        core.decision(tid, "Fond")
        self.desk("answer-queue.json", [{"text": f"Chantier x, 1 décision :\n· Décision en attente q-{tid} (site) : A — Clair"}])
        with self.assertRaisesRegex(ValueError, "t'attend déjà"):
            core.decision(tid, "Fond")

    def test_new_question_new_item(self):
        tid = self.ask(GOOD)
        self.loops({"id": "other", "status": "open", "task_id": "1201-000000-aaaa"}, {"id": f"q-{tid}", "status": "done", "task_id": tid})
        for iid in ("other", ""):
            with self.assertRaisesRegex(ValueError, "nouvel identifiant"):
                core.decision(tid, "Fond", "", iid)

    def test_follows_the_send_back(self):
        tid = self.ask(BAD)
        with self.assertRaisesRegex(ValueError, "Rien créé"):  # never checked yet: checked, sent back
            core.decision(tid, "Fond")
        new = self.sent[-1]
        self.assertNotEqual(new, tid)
        self.assertEqual(self.items(), {})
        self.end(new, GOOD)
        core.decision(tid, "Fond")  # by the first id: the question asked again
        self.assertEqual(self.items()[f"q-{new}"]["task_id"], new)
        # send-back failed: the first question
        tid = self.ask(BAD)
        self.end(core.card_return(tid)["to"], "", code="1")
        core.decision(tid, "Fond")
        self.assertEqual(self.items()[f"q-{tid}"]["task_id"], tid)

    def test_being_checked(self):
        tid = self.ask(GOOD)
        os.rename(core.TASKS / tid / core.CARD_DUE, core.TASKS / tid / core.CARD_MARK)
        os.utime(core.TASKS / tid / core.CARD_MARK)
        with self.assertRaisesRegex(ValueError, "en cours de contrôle"):
            core.decision(tid, "Fond")
        os.utime(core.TASKS / tid / core.CARD_MARK, (1, 1))  # cut: shown as it is
        core.decision(tid, "Fond")

    def test_registry_unreadable_or_moving(self):
        tid = self.ask(GOOD)
        core.card_return(tid)
        LOOPS.write_text("{", encoding="utf-8")
        with self.assertRaises(ValueError):
            core.decision(tid, "Fond")
        self.assertEqual(LOOPS.read_text(encoding="utf-8"), "{")
        self.loops({"id": "a", "status": "open"})
        up = core._engine_module("registry_upkeep")
        real, n = up.validate, []

        def moved(data, *a, **k):  # the Producer writes between the reading and the write, once
            real(data, *a, **k)
            if not a and not k and not n:
                n.append(1)
                self.loops({"id": "a", "status": "open"}, {"id": "b", "status": "open"})
        with mock.patch.object(up, "validate", moved):
            core.decision(tid, "Fond")
        self.assertEqual(list(self.items()), ["a", "b", f"q-{tid}"])

    def test_no_new_tool(self):
        self.assertIn("decision", core.TOOLS)
        self.assertNotIn("def decision", (ROOT / "dispatch" / "server.py").read_text(encoding="utf-8"))


class Brief(unittest.TestCase):
    def test_rules(self):
        import prompts
        for lg, words in (("fr", ("2 à 5 options", "FICHIER A: <chemin> | <vue>", "FICHIER planche ABC:", "FICHIER avant:", "FICHIER après:", "(non essayé)", "(sans image)", "quatre au plus")),
                          ("en", ("2 to 5 options", "FILE A: <path> | <view>", "FILE board ABC:", "FILE before:", "FILE after:", "(not tried)", "(no picture)", "four at most"))):
            brief = prompts.render("worker_brief", lg=lg)
            for w in words:
                self.assertIn(w, brief)
            self.assertIn("- x", prompts.render("card_return", lg=lg).format(faults="- x"))


if __name__ == "__main__":
    unittest.main()
