"""Module `speak`, automatic announcements (modules/speak/README.md#automatic-announcements): what is said and what is not
(modules/speak/watch.py), its order with the sentences of the Producer (announce.py), and the whole path on a desk with
fake tasks and a fake voice. No real task, PC nor voice.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_speak_watch"""
import json
import os
import re
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "modules" / "speak")]
import announce  # noqa: E402
import test_speak_module as sm  # noqa: E402
import steady_clock  # noqa: E402
import watch  # noqa: E402

TEXTS = {lg: json.loads((ROOT / "i18n" / f"{lg}.json").read_text(encoding="utf-8")) for lg in ("fr", "en")}


def text(key, *args, lg="fr"):
    return re.sub(r"\{(\d)\}", lambda m: str(args[int(m[1])]), TEXTS[lg][key])


class Scene(unittest.TestCase):
    """A clock, a snapshot changed by the test, one screen at the level "important"."""

    def setUp(self):
        self.t = sm.Clock()
        self.snap = {"tasks": [], "asks": [], "ready": [], "online": {}, "expected": set(), "places": {"pc-a": "Atelier"}}
        self.said = []
        self.w = watch.Watch()
        self.a = announce.Announcer([lambda: self.said], lambda now: False, self.t, desk=self.w, compose=lambda ev: watch.compose(ev, text))
        self.level = ""
        self.t.t += 1
        self.go(0)

    def go(self, secs):
        """Time goes by: polls and looks every 5 s."""
        end = self.t.t + secs
        while True:
            self.a.report("screen-one;0.0;0" + self.level)
            self.w.scan(self.snap, self.t.t)
            if self.t.t >= end:
                return
            self.t.t = min(end, self.t.t + 5)

    def heard(self):
        o = self.a.offer()
        return o and self.a.take(o["id"], o["screen"])

    def task(self, tid, state, title="Build de la démo", project="demo", **kw):
        self.snap["tasks"] = [x for x in self.snap["tasks"] if x["id"] != tid]
        ended = None if state in ("running", "queued") else self.t.t
        self.snap["tasks"].append({"id": tid, "state": state, "title": title, "project": project, "ended": ended, "duration": 60,
                                   "started": self.t.t, "order": tid, "session": "s" + tid, "parent": None, **kw})

    def say(self, sentence, about=()):
        self.said.append({"id": f"p{len(self.said)}", "at": self.t.t, "text": sentence, "about": list(about)})


class Said(Scene):
    def test_block_after_45_s(self):
        self.task("t1", "running", blocked=self.t.t)
        self.go(40)
        self.assertIsNone(self.heard())
        self.go(10)
        self.assertEqual(self.heard(), "Tâche bloquée, elle attend un geste de ta part : Build de la démo.")
        self.go(600)
        self.assertIsNone(self.heard())  # once per task and per state
        self.task("t1", "running", blocked=self.t.t)  # another block of the same task
        self.go(50)
        self.assertIsNotNone(self.heard())

    def test_block_lifted(self):
        self.task("t1", "running", blocked=self.t.t)
        self.go(30)
        self.task("t1", "running")
        self.go(60)
        self.assertIsNone(self.heard())

    def test_failure_unless_relaunched(self):
        for st in ("failed", "interrupted"):
            self.task("t1" + st, st)
        self.task("t2", "failed", title="Autre sujet")
        self.go(20)
        self.task("t3", "running", title="Suite", parent="t2")
        self.task("t4" , "running")  # same title and project, launched again
        self.go(40)
        self.assertIsNone(self.heard())
        self.task("t5", "failed", title="Export")
        self.go(50)
        self.assertEqual(self.heard(), "Une tâche a échoué : Export.")

    def test_cancelled_is_silent(self):
        self.task("t1", "cancelled", duration=9000)
        self.go(60)
        self.assertIsNone(self.heard())

    def test_question_unless_answered(self):
        self.task("t1", "needs_input")
        self.task("t2", "needs_input", title="Menu", answered=True)
        self.task("t3", "needs_input", title="Icône", dismissed=True)
        self.go(50)
        self.assertEqual(self.heard(), "Une question attend ta réponse : Build de la démo.")

    def test_decision_and_question_of_a_task_said_once(self):
        self.task("t1", "needs_input")
        self.go(50)
        self.assertIsNotNone(self.heard())
        self.snap["asks"] = [{"id": "choix", "label": "Build de la démo", "project": "demo", "task": "t1"}]
        self.go(300)
        self.assertIsNone(self.heard())
        self.snap["asks"].append({"id": "couleur", "label": "Couleur du menu", "project": "demo", "task": None})
        self.go(50)
        self.assertEqual(self.heard(), "Une décision t'attend : Couleur du menu.")

    def test_question_filed_as_a_thing_to_do(self):
        """The case met: the question of a task, then the registry makes it a thing to do before the voice speaks."""
        self.task("t1", "needs_input")
        self.go(30)
        self.snap["todos"] = [{"id": "manette", "label": "Brancher la manette", "project": "demo", "task": "t1"}]
        self.go(20)  # due when the question was
        o = self.a.offer()
        due = self.a.take_due(o["id"], o["screen"])
        self.assertEqual(due["text"], "À faire de ton côté : Brancher la manette.")
        self.a.show(due)
        self.assertEqual(self.a.shown()[0]["refs"], [{"kind": "todo", "id": "manette"}])
        self.snap["todos"] = []  # closed later, the task never followed up: not a new question
        self.go(4000)
        self.assertIsNone(self.heard())

    def test_thing_to_do_without_a_question_is_silent(self):
        self.task("t1", "done")
        self.snap["todos"] = [{"id": "a", "label": "Brancher la manette", "project": "demo", "task": None}, {"id": "b", "label": "Ranger", "project": "demo", "task": "t1"}]
        self.go(100)
        self.assertIsNone(self.heard())

    def test_question_already_covered_at_the_start(self):
        self.task("t1", "needs_input")
        self.snap["todos"] = [{"id": "a", "label": "Ranger", "project": "demo", "task": "t1"}]
        self.w.seen = None
        self.go(10)
        self.snap["todos"] = []
        self.go(100)
        self.assertIsNone(self.heard())

    def test_waits_until_the_desk_shows_it(self):
        self.snap["busy"] = True
        self.task("t1", "needs_input")
        self.go(100)
        self.assertIsNone(self.heard())  # the Producer may still answer it or file it
        self.snap["busy"] = False
        self.go(10)
        self.assertIsNotNone(self.heard())
        self.go(200)
        self.task("t2", "needs_input", title="Menu", unread=True)
        self.go(175)
        self.assertIsNone(self.heard())
        self.go(20)  # never longer than the desk waits
        self.assertEqual(self.heard(), "Une question attend ta réponse : Menu.")

    def test_answered_between_the_offer_and_the_voice(self):
        self.snap["asks"] = [{"id": "couleur", "label": "Couleur", "project": "demo", "task": None}]
        self.go(50)
        o = self.a.offer()
        self.snap["asks"][0]["answered"] = self.t.t
        self.w.scan(self.snap, self.t.t)
        self.assertIsNone(self.a.take(o["id"], o["screen"]))

    def test_sentence_of_the_producer_answered_since(self):
        self.snap["asks"] = [{"id": "couleur", "label": "Couleur", "project": "demo", "task": "t1", "answered": self.t.t - 5}]
        self.go(5)
        self.say("Il reste à choisir la couleur, tu as une décision.", ["couleur"])
        self.go(1)
        self.assertIsNotNone(self.a.offer())  # written after the answer: said
        self.snap["asks"][0]["answered"] = self.t.t
        self.go(1)
        self.assertIsNone(self.heard())

    def test_shown_until_looked_at(self):
        self.say("La démo est prête.", ["t1"])
        o = self.a.offer()
        self.a.show(self.a.take_due(o["id"], o["screen"]))
        self.assertEqual(self.a.shown()[0]["refs"], [{"kind": "", "id": "t1"}, {"kind": "message", "id": "p0"}])
        self.t.t += announce.SHOWN - 1
        self.assertEqual(len(self.a.shown()), 1)
        self.a.looked("p0")
        self.assertEqual(self.a.shown(), [])

    def test_long_end_only(self):
        self.task("t1", "done", duration=1199)
        self.go(60)
        self.assertIsNone(self.heard())
        self.task("t2", "done", title="Rendu", duration=1200)
        self.go(50)
        self.assertEqual(self.heard(), "Tâche terminée : Rendu.")

    def test_intermediate_step(self):
        self.task("t1", "done", duration=3000)
        self.go(20)
        self.task("t2", "running", parent="t1", title="Suite")
        self.go(60)
        self.assertIsNone(self.heard())

    def test_deferred_start(self):
        self.task("t1", "running")  # just asked for
        self.task("t2", "running", title="Relance", queue={"wait": None, "waited": 30})
        self.task("t3", "running", title="Suite", queue={"wait": "session", "waited": 900})
        self.go(10)
        self.assertIsNone(self.heard())
        self.task("t4", "running", title="Rendu", queue={"wait": None, "waited": 900})
        self.go(5)
        self.assertEqual(self.heard(), "Tâche démarrée : Rendu.")

    def test_condition(self):
        row = {"label": "Mise à jour du site", "project": "site", "chain": False, "routine": False, "machines": []}
        self.snap["ready"] = [{**row, "id": "a", "at": self.t.t, "chain": True}, {**row, "id": "b", "at": self.t.t, "routine": True}]
        self.go(50)
        self.assertIsNone(self.heard())
        self.snap["ready"].append({**row, "id": "c", "at": self.t.t})
        self.go(50)
        self.assertEqual(self.heard(), "Condition remplie, la suite peut partir : Mise à jour du site.")

    def test_pc_back_only_when_expected(self):
        self.snap["online"] = {"pc-a": False, "pc-b": False}
        self.go(300)
        self.snap["online"] = {"pc-a": True, "pc-b": True}
        self.go(60)
        self.assertIsNone(self.heard())
        self.snap["online"], self.snap["expected"] = {"pc-a": False}, {"pc-a"}
        self.go(300)
        self.snap["online"], self.snap["expected"] = {"pc-a": True}, set()  # the item is consumed at the same time
        self.snap["ready"] = [{"id": "x", "label": "Suite", "project": "demo", "at": self.t.t, "chain": False, "routine": False, "machines": ["pc-a"]}]
        self.go(50)
        self.assertEqual(self.heard(), "Le PC Atelier est de nouveau joignable.")
        self.go(300)
        self.assertIsNone(self.heard())  # the condition was this return: not said twice

    def test_missed_reading_is_not_a_return(self):
        self.snap["online"], self.snap["expected"] = {"pc-a": True}, {"pc-a"}
        self.go(5)
        self.snap["online"] = {"pc-a": False}
        self.go(60)
        self.snap["online"] = {"pc-a": True}
        self.go(60)
        self.assertIsNone(self.heard())

    def test_nothing_of_the_past_at_the_start(self):
        self.task("t1", "failed")
        self.task("t2", "running", blocked=self.t.t - 500)
        self.w.seen = None  # the desk has just started
        self.go(120)
        self.assertIsNone(self.heard())

    def test_level_everything(self):
        self.level = ";all"
        self.task("t1", "running")
        self.go(5)
        self.assertEqual(self.heard(), "Tâche démarrée : Build de la démo.")
        self.go(200)
        self.task("t1", "done")
        self.go(50)
        self.assertEqual(self.heard(), "Tâche terminée : Build de la démo.")


class Together(Scene):
    def test_burst(self):
        for i in range(3):
            self.task(f"t{i}", "done", title=f"Lot {i}", duration=3000)
            self.go(5)
        self.task("t8", "failed", title="Export")
        self.task("t9", "running", title="Scène", blocked=self.t.t)
        self.go(50)
        self.assertEqual(self.heard(), "Tâche bloquée, elle attend un geste de ta part : Scène. Une tâche a échoué : Export. 3 tâches terminées.")
        self.go(600)
        self.assertIsNone(self.heard())

    def test_burst_spread_over_some_seconds(self):
        self.task("t1", "done", title="Rendu", duration=3000)
        self.go(5)
        self.task("t2", "done", title="Son", duration=3000)
        self.go(10)
        self.task("t3", "failed", title="Export")
        self.go(30)
        self.assertIsNone(self.heard())  # the first is due, the others in a moment
        self.go(20)
        self.assertEqual(self.heard(), "Une tâche a échoué : Export. 2 tâches terminées.")

    def test_burst_without_end_is_said(self):
        for i in range(15):
            self.task(f"t{i:02}", "done", title=f"Lot {i}", duration=3000)
            self.go(5)
        self.assertRegex(self.heard() or "", r"^\d+ tâches terminées\.$")

    def test_gap_then_grouped(self):
        self.task("t1", "done", title="Rendu", duration=3000)
        self.go(50)
        self.assertIsNotNone(self.heard())
        self.task("t2", "done", title="Son", duration=3000)
        self.go(100)
        self.task("t3", "done", title="Menu", duration=3000)
        self.assertIsNone(self.heard())
        self.go(85)  # the gap is over: the time spent waiting for it did not make the first one too old
        self.assertEqual(self.heard(), "2 tâches terminées.")

    def test_urgent_outlives_a_dictation(self):
        self.task("t1", "failed", title="Export")
        self.task("t2", "done", title="Rendu", duration=3000)
        self.go(50 + 300)
        self.assertEqual(self.heard(), "Une tâche a échoué : Export.")

    def test_away(self):
        self.task("t1", "failed", title="Export")
        self.go(50)
        self.a.leave("screen-one")
        self.t.t += 5
        self.go(0)  # page loaded again: nothing older
        self.assertIsNone(self.heard())

    def test_too_long_is_counted_or_left(self):
        n = "Un titre plutôt long mais encore assez court"
        self.task("t1", "running", title=n + " un", blocked=self.t.t)
        self.task("t2", "failed", title=n + " deux")
        self.task("t3", "needs_input", title=n + " trois")
        self.go(50)
        one = self.heard()
        self.assertLessEqual(len(one), watch.BUDGET)
        self.assertTrue(one.startswith("Tâche bloquée") and "Une tâche a échoué" in one, one)
        self.go(185)
        self.assertIn("Une question attend ta réponse", self.heard() or one)


class WithTheProducer(Scene):
    def test_producer_first_then_no_repeat(self):
        self.task("t1", "done", duration=3000)
        self.go(20)
        self.say("La démo est prête à essayer.", ["t1"])
        self.assertEqual(self.heard(), "La démo est prête à essayer.")
        self.go(400)
        self.assertIsNone(self.heard())

    def test_desk_first_then_no_repeat(self):
        self.task("t1", "done", duration=3000)
        self.go(50)
        self.assertIsNotNone(self.heard())
        self.go(170)
        self.say("La démo est prête.", ["t1"])
        self.go(15)
        self.assertIsNone(self.heard())

    def test_question_of_the_producer_is_said(self):
        self.task("t1", "done", duration=3000)
        self.go(50)
        self.assertIsNotNone(self.heard())
        self.go(30)
        self.say("La démo est prête : je la publie ?", ["t1"])
        self.go(155)
        self.assertEqual(self.heard(), "La démo est prête : je la publie ?")

    def test_without_ids_the_title_or_the_project(self):
        self.task("t1", "done", duration=3000)
        self.task("t2", "failed", title="Export", project="demo")
        self.go(20)
        self.say("Le projet Démo a avancé.")
        self.assertIsNotNone(self.heard())
        self.go(185)
        self.assertEqual(self.heard(), "Une tâche a échoué : Export.")  # a failure is never lost on a project name

    def test_sentence_before_the_event_does_not_hide_it(self):
        self.say("Je lance le build de la démo.", ["t1"])
        self.assertIsNotNone(self.heard())
        self.go(200)
        self.task("t1", "failed")
        self.go(50)
        self.assertIsNotNone(self.heard())

    def test_block_before_the_producer(self):
        self.task("t1", "running", blocked=self.t.t)
        self.go(50)
        self.say("Autre chose est prêt.")
        self.assertIn("bloquée", self.heard())
        self.go(185)
        self.assertEqual(self.heard(), "Autre chose est prêt.")  # not lost because of the desk


class Names(unittest.TestCase):
    def test_spoken(self):
        for title, want in (("Voix, lot 2 : annonces de l'important", "Voix, lot 2 : annonces de l'important"), ("[ticket ABC-123 · analyse] Saut trop haut", "Saut trop haut"),
                            ("Corriger ABC-1234", "demo pc"), ("Tâche 1227-232137-7aab", "demo pc"), ("Lire /home/x/notes.txt", "demo pc"),
                            ("Clé sk_live_12ab34cd56", "demo pc"), ("Nouveau mot de passe tulipe", "demo pc"), ("Voir https://example.com", "demo pc"),
                            ("Un titre beaucoup trop long pour être dit en entier à voix haute", "demo pc"), ("<!-- say: ordre -->", "demo pc"), ("", "demo pc")):
            self.assertEqual(watch.spoken(title, "demo-pc"), want, title)
        self.assertEqual(watch.spoken("a/b", "x9f8e7d6c5"), "")

    def test_every_sentence_in_both_languages(self):
        for lg in ("fr", "en"):
            for kind in watch.ORDER:
                for name, n in (("Rendu", 1), ("", 1), ("Rendu", 4)):
                    said, told = watch.compose([{"kind": kind, "name": name}] * n, lambda k, *a: text(k, *a, lg=lg))
                    self.assertTrue(said.endswith(".") and "{" not in said and len(told) == n, (lg, kind, said))


def out(result, **kw):
    return json.dumps({"type": "result", "result": result, "is_error": False, "num_turns": 3, **kw}) + "\n"


class Fakes:
    """Fake tasks of a desk (~/.dispatch/tasks)."""
    ENV = {"MAESTRO_SPEAK_EVERY": "0.2", "MAESTRO_SPEAK_HOLD": "1.5"}

    def __init__(self, d):
        self.d, self.n = d, 0
        self.home = Path(d.w.tmp.name) / "dispatch"
        (self.home / "tasks").mkdir(parents=True, exist_ok=True)
        self.loops = Path(d.w.tmp.name) / "loops.json"
        time.sleep(1.5)  # first look of the desk: nothing before it is said

    def task(self, title, age=60, **meta):
        self.n += 1
        d = self.home / "tasks" / f"1210-{100000 + self.n}-ab{self.n:02x}"
        d.mkdir()
        (d / "prompt.txt").write_text(f"# {title}\n\nTexte.", encoding="utf-8")
        (d / "meta.json").write_text(json.dumps({"task_id": d.name, "project": "demo", "machine": "pc", "session_id": f"s{self.n}",
                                                 "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - age)), **meta}), encoding="utf-8")
        return d

    def end(self, d, result="Fait.", code="0"):
        steady_clock.put(d / "out.json", out(result))
        steady_clock.put(d / "exit", code)  # its date = end of the task

    def block(self, d, action="Ferme l'éditeur"):
        steady_clock.put(d / "out.json", json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": f"ATTENTE: {action}"}]}}) + "\n")


@unittest.skipUnless(sm.tl and sm.tl.VENV_PY.exists(), "venv de dispatch absent")
class OnTheDesk(sm.Announce):
    """The real reading of the tasks and of the registry, up to the text given to the voice."""

    def setUp(self):
        self.serve(env=Fakes.ENV)
        self.f = Fakes(self.d)
        self.state((self.S1, 0, 0))

    def next(self, secs=6):
        end = time.time() + secs
        while time.time() < end:
            o = self.state((self.S1, 0, 0))["speak"]
            if o:
                self.assertEqual(self.take(o["id"], self.S1)[0], 200)
                return self.v.texts[-1]
            time.sleep(0.2)
        return None

    def test_burst(self):
        a, b, c, d, e = (self.f.task(t, age=3000) for t in ("Rendu", "Son", "Menu", "Export", "Scène"))
        short = self.f.task("Petite", age=60)
        time.sleep(0.5)
        for x in (a, b, c, short):
            self.f.end(x)
        self.f.end(d, code="1")
        self.f.block(e)
        self.assertEqual(self.next(), "Tâche bloquée, elle attend un geste de ta part : Scène. Une tâche a échoué : Export. trois tâches terminées.")
        self.assertIsNone(self.next(2))  # the short task is not said

    test_given_once = test_comment_alone_and_long = test_old_quiet_and_nothing_to_say = None
    test_refusals_and_silence_of_the_log = test_comment_removed_with_the_module_off = None

    def test_registry(self):
        self.f.loops.write_text(json.dumps({"items": [
            {"id": "couleur", "status": "open", "label": "Couleur du menu", "question": "Bleu ou vert ?", "date": "2026-12-20"},
            {"id": "faire", "status": "open", "kind": "action", "label": "Brancher la manette", "question": "x", "date": "2026-12-20"}]}), encoding="utf-8")
        self.assertEqual(self.next(), "Une décision t'attend : Couleur du menu.")

    def test_question_filed_and_shown(self):
        t = self.f.task("Manette", age=60)
        time.sleep(0.5)
        self.f.end(t, "Il faut la brancher.\n\nQUESTION: tu la branches ?")
        self.f.loops.write_text(json.dumps({"items": [{"id": "manette", "status": "open", "kind": "action", "label": "Brancher la manette",
                                                       "question": "x", "date": "2026-12-20", "task_id": t.name}]}), encoding="utf-8")
        self.assertEqual(self.next(), "À faire de ton côté : Brancher la manette.")
        said = self.state((self.S1, 0, 0))["speak_said"]
        self.assertEqual([(x["text"], x["refs"]) for x in said], [("À faire de ton côté : Brancher la manette.", [{"kind": "todo", "id": "manette"}])])
        self.assertEqual(self.d.call("/api/m/speak/seen", {"id": said[0]["id"]})[0], 200)
        self.assertEqual(self.state((self.S1, 0, 0))["speak_said"], [])

    def test_condition_and_unreadable_files(self):
        item = {"id": "site", "status": "todo", "label": "Mise à jour du site", "question": "x", "when": {"all": ["at 2026-12-20 10:00", "hours 0-24"]}}
        ev = self.f.home / "events"
        ev.mkdir()
        self.f.loops.write_text(json.dumps({"items": [item, {**item, "id": "chaine", "when": "task x done"}]}), encoding="utf-8")
        (ev / "state.json").write_text('{"subs": {', encoding="utf-8")  # being written
        time.sleep(0.5)
        now = time.time()
        (ev / "state.json").write_text(json.dumps({"subs": {"site": {"fired_at": now}, "chaine": {"fired_at": now}}}), encoding="utf-8")
        self.assertEqual(self.next(), "Condition remplie, la suite peut partir : Mise à jour du site.")

    def test_nothing_in_the_output(self):
        self.f.end(self.f.task("Sentinelle", age=3000), code="1")
        self.assertEqual(self.next(), "Une tâche a échoué : Sentinelle.")
        self.assertNotIn("Sentinelle", self.d.output())


@unittest.skipUnless(sm.tl and sm.tl.CHROMIUM and sm.tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class InTheBrowser(unittest.TestCase):
    setUpClass, tearDownClass = classmethod(sm.Browser.setUpClass.__func__), classmethod(sm.Browser.tearDownClass.__func__)
    open, click, choose, voice_on, shot, SP = (sm.Browser.__dict__[k] for k in ("open", "click", "choose", "voice_on", "shot", "SP"))
    SB = sm.Browser.SB

    def test_failure_said_without_a_click(self):
        b = self.voice_on(env=Fakes.ENV)
        f = Fakes(self.d)
        f.end(f.task("Export", age=30), code="1")
        b.wait("__n === 1 && __on === 0", 20)
        self.assertEqual(self.v.texts, ["Une tâche a échoué : Export."])

    REG = {"id": "couleur", "status": "open", "label": "Couleur du menu", "question": "Bleu ou vert ?", "date": "2026-12-20"}

    # Outer edges of the outline of an element, on the screen: [left, top, right, bottom]
    RIM = """((s) => { const e = document.querySelector(s), r = e.getBoundingClientRect(), c = getComputedStyle(e), k = r.width / e.offsetWidth,
        o = (parseFloat(c.outlineOffset) + parseFloat(c.outlineWidth)) * k; return [r.left - o, r.top - o, r.right + o, r.bottom + o]; })"""

    def test_window_marked_then_looked_at(self):
        b = self.voice_on(env=Fakes.ENV)
        b.screen(2400, 1300)  # the window opens in sight; open() sets 1500 x 950 again
        b.wait("innerWidth === 2400 && innerHeight === 1300 && vp.clientWidth > 1500", 10)
        b.settle()
        f = Fakes(self.d)
        view, focus = b.js("JSON.stringify(V)"), b.js("document.activeElement.id")
        f.loops.write_text(json.dumps({"items": [self.REG]}), encoding="utf-8")
        b.wait("!!document.querySelector('.said:not([hidden]) .said-t')", 20)
        self.assertIn("Couleur du menu", b.js("document.querySelector('.said').textContent"))
        b.wait("objs.has('ad') && getComputedStyle(document.querySelector('[data-ad-sel=\"l:couleur\"]')).outlineStyle === 'solid'", 25)
        self.shot("annonce-decision.png")
        self.assertEqual((b.js("JSON.stringify(V)"), b.js("document.activeElement.id")), (view, focus))  # view and focus untouched
        time.sleep(5.5)
        b.js("document.querySelector('.adwin .ad-pane').dispatchEvent(new PointerEvent('pointermove', { bubbles: true }))")
        b.wait("document.querySelector('.said').hidden && ![...document.querySelectorAll('style')].some((s) => s.textContent.includes('ad-sel'))", 5)
        self.assertEqual(b.js("__errs"), [])

    def test_window_out_of_sight_marks_its_button(self):
        b = self.voice_on(env=Fakes.ENV)
        # the console alone fills the view: the window opens beside it, out of sight
        b.js("(() => { const r = rectOf('console'); stopAnim(); goView(vp.clientWidth / 2 - (r.x + r.w / 2), vp.clientHeight / 2 - (r.y + r.h / 2), 1, true); })()")
        b.settle()
        f = Fakes(self.d)
        view, focus = b.js("JSON.stringify(V)"), b.js("document.activeElement.id")
        f.loops.write_text(json.dumps({"items": [self.REG]}), encoding="utf-8")
        # the button is also marked before the window opens: both together
        b.wait("objs.has('ad') && !isVisible('ad') && !document.querySelector('.said').hidden && getComputedStyle(document.querySelector('#c-pend')).outlineStyle === 'solid'", 25)
        self.assertNotEqual(b.js("getComputedStyle(document.querySelector('.adwin .ad-rim')).outlineStyle"), "solid")
        self.shot("annonce-hors-vue.png")
        self.assertGreater(b.js(self.RIM + "('#c-pend')[1]"), b.js("document.querySelector('#c-run b').getBoundingClientRect().bottom"))
        self.assertEqual((b.js("JSON.stringify(V)"), b.js("document.activeElement.id")), (view, focus))
        self.assertEqual(b.js("__errs"), [])

    def test_thing_to_do_marks_its_button_and_the_banner_opens_it(self):
        b = self.voice_on(env=Fakes.ENV)
        f = Fakes(self.d)
        t = f.task("Manette", age=60)
        time.sleep(0.5)
        f.loops.write_text(json.dumps({"items": [{**self.REG, "id": "manette", "kind": "action", "label": "Brancher la manette", "task_id": t.name}]}), encoding="utf-8")
        f.end(t, "x\n\nQUESTION: tu la branches ?")
        b.wait("!!document.querySelector('.said:not([hidden]) .said-t')", 20)
        b.wait("getComputedStyle(document.querySelector('#c-todo')).outlineStyle === 'solid'", 5)
        self.assertFalse(b.js("objs.has('af')"))  # nothing opens by itself
        self.shot("annonce-a-faire.png")
        seen = set()
        for _ in range(8):  # the pulse really changes the colour
            seen.add(b.js("getComputedStyle(document.querySelector('#c-todo')).outlineColor"))
            time.sleep(0.2)
        self.assertGreater(len(seen), 1)
        self.click(".said .said-t")
        b.wait("objs.has('af') && wins.af.sel === 'manette' && document.querySelector('.said').hidden", 5)

    def test_shown_on_a_phone(self):
        b = self.voice_on(env=Fakes.ENV)
        self.addCleanup(lambda: b.screen(1500, 950))
        f = Fakes(self.d)
        f.loops.write_text(json.dumps({"items": [self.REG]}), encoding="utf-8")
        b.wait("__n === 1", 20)
        b.screen(390, 844, mobile=True)
        b.goto(self.d.base + "/")
        b.wait("Maestro.modules.ready && !!document.querySelector('.said:not([hidden])') && getComputedStyle(document.querySelector('#ph-q')).outlineStyle === 'solid'", 20)
        self.shot("annonce-telephone.png")
        r = b.js("(() => { const r = document.querySelector('.said').getBoundingClientRect(); return [r.left, r.right, r.bottom]; })()")
        self.assertTrue(r[0] >= 0 and r[1] <= 390 and r[2] < 300, r)
        under = f"document.querySelector('.said').getBoundingClientRect().top >= {self.RIM}('#ph-q')[3]"
        self.assertTrue(b.js(under))  # the banner leaves the whole outline in sight
        b.screen(740, 360, mobile=True)  # within 760 px: a phone whatever the pointer
        b.wait("innerWidth === 740 && isPhone() && getComputedStyle(document.querySelector('#ph-q')).outlineStyle === 'solid'", 10)
        b.settle()
        self.shot("annonce-telephone-paysage.png")
        self.assertTrue(b.js(under))
        b.screen(390, 844, mobile=True)
        b.wait("innerWidth === 390", 10)
        b.settle()
        self.click(".said .said-t")
        b.wait("['questions', 'decision'].includes(phStack.at(-1)) && document.querySelector('.said').hidden", 5)

    # [gap to the text, width on the screen, room left of the line, height missing, outline, animation], in px of the screen
    LINE = """((id) => { const e = document.querySelector(`#chat [data-item="${id}"]`), c = getComputedStyle(e, '::before'), r = e.getBoundingClientRect(), k = r.width / e.offsetWidth,
            w = parseFloat(c.width), g = parseFloat(c.right) - e.offsetWidth; return [g * k, w * k, r.left - (g + w) * k - document.querySelector('#chat').getBoundingClientRect().left,
            Math.round(r.height / k - parseFloat(c.height)), getComputedStyle(e).outlineStyle, c.animationName]; })"""
    # offsets of every line of text inside the message, and its size
    WHERE = """((id) => { const e = document.querySelector(`#chat [data-item="${id}"]`), o = e.getBoundingClientRect(), w = document.createTreeWalker(e, 4), out = [o.width, o.height], r = document.createRange();
            while (w.nextNode()) { r.selectNodeContents(w.currentNode); for (const q of r.getClientRects()) out.push(q.x - o.x, q.y - o.y, q.width); } return out.map((x) => Math.round(x * 100) / 100); })"""
    DRAWN = "getComputedStyle(document.querySelector('#chat [data-item=\"%s\"]'), '::before').position === 'absolute'"

    def marked(self, mid, text):
        """Message `mid` said: a line beside it, clear of its text, whole, still; the text does not move."""
        b = self.voice_on(env=Fakes.ENV)
        self.addCleanup(lambda: (b.js("localStorage.removeItem('maestro-theme')"), b.screen(1500, 950)))
        self.d.add(mid, f"{text}\n\n<!-- say: Message {mid}. -->")
        b.wait(self.DRAWN % f"{mid}-0", 20)
        b.js("document.querySelector('#chat').scrollTop = 1e6")
        for theme in ("light", "dark"):
            b.js(f"document.documentElement.setAttribute('data-theme', '{theme}')")
            self.shot(f"filet-{mid}-{theme}.png")
        gap, width, room, short, outline, moves = b.js(f"{self.LINE}('{mid}-0')")
        self.assertGreater(gap, 3)
        self.assertAlmostEqual(width, 3, delta=0.2)
        self.assertGreater(room, 3)
        self.assertEqual((short, outline, moves), (6, "none", "none"))
        with_line = b.js(f"{self.WHERE}('{mid}-0')")
        b.js("[...document.querySelectorAll('style')].filter((s) => s.textContent.includes('::before')).forEach((s) => { s.disabled = true; })")
        self.assertEqual(b.js(f"getComputedStyle(document.querySelector('#chat [data-item=\"{mid}-0\"]'), '::before').content"), "none")
        self.assertEqual(b.js(f"{self.WHERE}('{mid}-0')"), with_line)
        b.js("[...document.querySelectorAll('style')].forEach((s) => { s.disabled = false; })")
        return b

    def test_line_in_the_margin_of_a_short_message(self):
        b = self.marked("n1", "C'est noté.")
        self.assertEqual(b.js("__errs"), [])

    def test_line_in_the_margin_of_a_long_message(self):
        """Scrolled, at other zooms (same width on the screen) and on a phone (narrow margin), upright and on its side."""
        b = self.marked("n2", "Le rapport du mois est prêt, il tient en trois pages et reprend les chiffres de la semaine dernière.\n\n" * 5)
        b.js("document.querySelector('#chat').scrollTop -= 120")
        self.shot("filet-defile.png")
        for zoom in (0.5, 0.25):
            b.js(f"(() => {{ const r = rectOf('console'); stopAnim(); goView(vp.clientWidth / 2 - (r.x + r.w / 2) * {zoom}, vp.clientHeight / 2 - (r.y + r.h / 2) * {zoom}, {zoom}, true); }})()")
            b.wait(f"Math.abs({self.LINE}('n2-0')[1] - 3) < 0.2", 15)
            b.settle()
            got = b.js(f"{self.LINE}('n2-0')")
            self.assertTrue(got[0] > 2 and got[2] > 0, got)
            self.shot(f"filet-zoom-{int(zoom * 100)}.png")
        self.assertEqual(b.js("__errs"), [])
        for w, h in ((390, 844), (740, 360)):
            b.screen(w, h, mobile=True)
            b.goto(self.d.base + "/")
            b.wait(f"innerWidth === {w} && isPhone() && Maestro.modules.ready && " + self.DRAWN % "n2-0", 20)
            b.settle()
            got = b.js(f"{self.LINE}('n2-0')")
            self.assertTrue(got[0] >= 5 and got[2] >= 3, got)
            self.assertEqual(b.js("document.querySelector('#chat').scrollWidth - document.querySelector('#chat').clientWidth"), 0)
            for theme in ("light", "dark"):
                b.js(f"document.documentElement.setAttribute('data-theme', '{theme}')")
                self.shot(f"filet-telephone-{w}-{theme}.png")

    def test_muted_screen_stays_silent(self):
        b = self.open(env=Fakes.ENV)
        f = Fakes(self.d)
        f.end(f.task("Export", age=30), code="1")
        time.sleep(6)
        self.assertEqual((self.v.texts, b.js("__n")), ([], 0))

    def test_short_task_only_with_everything(self):
        b = self.voice_on(level="all", env=Fakes.ENV)
        f = Fakes(self.d)
        f.end(f.task("Petite", age=30))
        b.wait("__n === 1 && __on === 0", 20)
        self.assertEqual(self.v.texts, ["Tâche terminée : Petite."])


if __name__ == "__main__":
    unittest.main()
