"""Answers to decision cards handed to the Producer one per turn (web/answer_queue.py, docs/answer-queue.md): order,
one turn each, chat messages not held back, restart at each key, cleanup, Producer stopped, limit. Simulated terminal
and transcripts of tests/test_nettoyage_interrompu.py; the last class runs the real HTTP server, without tmux.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_answer_queue"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (MAESTRO_LANG=fr)
import steady_clock  # noqa: E402,F401  (before answer_queue, which keeps time.time as a default value)
import json
import re
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))
import answer_queue as aq  # noqa: E402
import test_lieu as tl  # noqa: E402
import test_nettoyage as tn  # noqa: E402  (put)
import test_nettoyage_interrompu as ti  # noqa: E402
from desk_src import desk_js  # noqa: E402

A, B, C = (f"Décision en attente {x} (jeu) : A — Oui" for x in ("un", "deux", "trois"))


class Terminal(ti.Terminal):
    working = False  # "esc to interrupt" on the screen

    def shown(self):
        return ("✻ Thinking… (esc to interrupt)\n" if self.working else "") + super().shown()


class Base(ti.Base):
    def setUp(self):
        super().setUp()
        self.now = 0.0
        self.saved = aq.GRACE, self.app.ANSWERS
        aq.GRACE = 0
        self.paths = [self.tmp / f"{self._testMethodName}-{x}" / "answer-queue.json" for x in "ab"]
        self.queue()
        self.user_msg("salut", age=300)
        self.maestro("bonjour", age=290)

    def tearDown(self):
        aq.GRACE, answers = self.saved
        tn.put(self.app, ANSWERS=answers)
        super().tearDown()

    def terminal(self):
        self.tmux = Terminal(self)
        self.app.subprocess.run = self.tmux.run

    def queue(self):
        self.q = aq.Queue(self.paths, mono=lambda: self.now)
        tn.put(self.app, ANSWERS=self.q)

    def restart(self):
        super().restart()
        self.queue()

    def answer(self, *texts):
        for t in texts:
            self.app.queue_answer(t)

    def run_queue(self, seconds=10):
        for _ in range(seconds):
            self.q.tick(self.app.AnswerPort)
            self.now += 1

    def got(self):
        """Messages the Producer received, over all its transcripts, oldest first."""
        rows = []
        for p in (self.tmp / "transcripts").glob("*.jsonl"):
            for d in map(json.loads, p.read_text().splitlines()):
                if d.get("type") == "user" and d["message"]["content"] != "salut":
                    rows.append((d["timestamp"], d["message"]["content"]))
        return [t for _, t in sorted(rows, key=lambda r: r[0])]  # same millisecond: order of the file


class Order(Base):
    def test_one_per_turn(self):
        self.maestro("je travaille", end=False)
        self.answer(A, B, C)
        self.run_queue(60)
        self.assertEqual(self.got(), [], "a turn is in progress")
        for n, last in enumerate((A, B, C), 1):
            self.maestro("fini")
            self.run_queue(60)
            self.assertEqual(self.got(), [A, B, C][:n], "one answer, then its own turn")
        self.assertEqual(self.q.waiting(), 0)

    def test_calm_first(self):
        self.answer(A)
        self.run_queue(aq.QUIET)
        self.assertEqual(self.got(), [])
        self.run_queue(1)
        self.assertEqual(self.got(), [A])

    def test_chat_message_goes_first(self):
        self.maestro("je travaille", end=False)
        self.answer(A)
        self.app.send_to_maestro("attends, stop")
        self.assertEqual(self.got(), ["attends, stop"], "not held back, even during a turn")
        self.run_queue(30)
        self.assertEqual(self.got(), ["attends, stop"])
        self.maestro("d'accord")
        self.run_queue()
        self.assertEqual(self.got(), ["attends, stop", A])

    def test_turn_started_just_before_the_keys(self):
        """An automatic message or the chat took the terminal between the decision and the lock."""
        self.answer(A)
        orig = self.app.AnswerPort.send

        def send(text, before, force):
            self.user_msg("[événement] réveil")
            orig(text, before, force)
        self.app.AnswerPort.send = staticmethod(send)
        try:
            self.run_queue(4)
        finally:
            self.app.AnswerPort.send = staticmethod(orig)
        self.assertEqual((self.got(), self.tmux.keys), (["[événement] réveil"], 0))
        self.maestro("noté")
        self.run_queue()
        self.assertEqual(self.got()[1:], [A])

    def test_screen_still_working(self):
        """Transcript quiet for 10 min = "turn over" for the desk; the screen says otherwise (long command)."""
        self.tmux.working = True
        self.answer(A)
        self.run_queue(30)
        self.assertEqual(self.got(), [])
        self.tmux.working = False
        self.run_queue()
        self.assertEqual(self.got(), [A])

    def fresh(self):
        """Producer just started again: Claude Code creates the transcript of the new session with its first message."""
        self.path = self.tmp / "transcripts" / "session-9.jsonl"

    def test_new_session_seen_at_once(self):
        for keep_typed, keys in ((False, 4), (True, 3)):  # C-u for the chat only, load, paste, one Enter
            with self.subTest(keep_typed=keep_typed):
                self.fresh()
                self.app.send_to_maestro("bonjour toi", keep_typed=keep_typed)
                self.assertEqual((self.got(), self.tmux.keys), (["bonjour toi"], keys))
                self.tearDown()
                self.setUp()

    def test_answer_to_a_new_session(self):
        self.fresh()
        self.answer(A)
        self.run_queue(aq.QUIET + 1)
        self.assertEqual((self.got(), self.tmux.keys, self.q.waiting()), ([A], 3, 0), "taken at the first pass")

    def test_new_session_that_begins_with_older_messages(self):
        """The same words said earlier, copied at the head of the new transcript, are not the message just sent."""
        self.fresh()
        self.tmux.lost = 1

        def on_key(args):
            if args[-1] == "Enter" and not self.path.exists():
                self.user_msg("bonjour toi", age=300)
        self.tmux.on_key = on_key
        self.app.send_to_maestro("bonjour toi")
        self.assertEqual((self.got(), self.tmux.keys), (["bonjour toi"] * 2, 5), "Enter pressed again")

    def test_queued_at_claude_code(self):
        self.write(type="queue-operation", operation="enqueue", content="autre")
        self.answer(A)
        self.run_queue()
        self.assertEqual(self.got(), [])
        self.write(type="queue-operation", operation="dequeue")
        self.run_queue()
        self.assertEqual(self.got(), [A])

    def test_compaction(self):
        """The summary written in the middle of a turn does not end it."""
        self.maestro("je travaille", end=False)
        self.answer(A)
        self.write(type="user", isCompactSummary=True, message={"role": "user", "content": "résumé"})
        self.run_queue(30)
        self.assertNotIn(A, self.got())
        self.maestro("fini")
        self.run_queue()
        self.assertEqual(self.got().count(A), 1)


class Kept(Base):
    def test_killed_at_each_key(self):
        for placeholder in (False, True):
            for when in ("before", "after"):
                for key in range(1, 4):  # load-buffer, paste-buffer, Enter
                    with self.subTest(key=key, when=when, placeholder=placeholder):
                        self.placeholder = placeholder
                        self.terminal()
                        text = f"{A} {placeholder} {when} {key}"
                        self.answer(text, text + " bis")
                        self.tmux.die = (key, when)
                        with self.assertRaises(ti.Killed):
                            self.run_queue()
                        self.restart()
                        self.run_queue()
                        self.assertEqual([x for x in self.got() if x.startswith(text)], [text])
                        self.maestro("fini")
                        self.run_queue()
                        self.maestro("fini")
                        self.assertEqual([x for x in self.got() if x.startswith(text)], [text, text + " bis"])
                        self.assertEqual((self.tmux.line, self.q.waiting()), ("", 0))

    def test_killed_before_leaving_the_file(self):
        """Received, but the entry is still in the file: found in the transcript, not sent again (even after /clear)."""
        self.answer(A)
        self.q._done = lambda eid: None
        self.run_queue(4)
        self.new_session()
        self.restart()
        self.run_queue()
        self.assertEqual((self.got(), self.q.waiting()), ([A], 0))

    def test_enter_lost(self):
        """Never taken: withdrawn, kept, sent again."""
        self.answer(A)
        self.tmux.lost = 4
        self.run_queue(4)
        self.assertEqual((self.got(), self.q.waiting()), ([], 1))
        self.run_queue()
        self.assertEqual((self.got(), self.tmux.line), ([A], ""))

    def test_taken_without_a_trace(self):
        """Enter accepted, nothing recognised in the transcript: not sent again at each turn."""
        aq.GRACE = 20
        start = time.time()
        self.q = aq.Queue(self.paths, clock=lambda: start + self.now, mono=lambda: self.now)
        tn.put(self.app, ANSWERS=self.q)
        self.answer(A)
        pastes, run = [], self.tmux.run

        def swallow(cmd, **kw):
            if cmd[3] == "paste-buffer":
                pastes.append(self.now)
            res = run(cmd, **kw)
            if cmd[3] == "paste-buffer":
                self.tmux.line = self.tmux.buffer = ""
            return res
        self.app.subprocess.run = swallow
        self.run_queue(aq.LIMIT - 60)
        self.assertEqual(len(pastes), aq.TRIES)
        self.run_queue(aq.LIMIT)
        self.assertEqual((len(pastes), self.q.waiting()), (aq.TRIES + 1, 1))

    def test_late_trace(self):
        self.answer(A)
        self.tmux.lost = 4
        self.run_queue(4)
        self.user_msg(A)
        self.maestro("fini")
        self.run_queue()
        self.assertEqual(self.got(), [A])

    def test_producer_stopped(self):
        tn.put(self.app, tmux_alive=lambda: False)
        self.answer(A, B)
        self.run_queue(aq.LIMIT + 60)
        self.restart()
        self.run_queue(5)
        self.assertEqual((self.got(), self.tmux.keys, self.q.waiting()), ([], 0, 2))
        tn.put(self.app, tmux_alive=lambda: True)
        self.run_queue()
        self.assertEqual(self.got(), [A])

    def test_menu_open(self):
        self.tmux.menu = True
        self.answer(A)
        self.run_queue(aq.LIMIT + 60)
        self.assertEqual(self.tmux.keys, 0)
        self.tmux.menu = False
        self.run_queue()
        self.assertEqual(self.got(), [A])

    def test_same_answer_again(self):
        self.answer(A, A)
        self.assertEqual(self.q.waiting(), 1)

    def test_desk_stopping(self):
        self.answer(A)
        self.app.STOPPING.set()
        self.app.answers_loop()  # returns, without a pass
        self.assertEqual((self.tmux.keys, self.q.waiting()), (0, 1))

    def test_file(self):
        a, b = self.paths
        self.answer(A)
        old = a.read_text()
        a.unlink()
        a.mkdir()  # first folder not writable: the other one takes over
        self.answer(B)
        a.rmdir()
        a.write_text(old)  # older copy back: the newest file wins
        self.queue()
        self.assertEqual([x["text"] for x in self.q._load()], [A, B])
        self.answer(C)
        self.assertFalse(b.exists(), "one copy only")
        a.write_text("{broken")
        self.queue()
        self.assertEqual(self.q.waiting(), 0)
        self.assertEqual([p.read_text() for p in a.parent.glob("*.bad-*")], ["{broken"])

    def test_file_not_writable(self):
        for p in self.paths:
            p.mkdir(parents=True)
        with self.assertRaises(self.app.NotSent):  # the page puts the card back
            self.answer(A)
        self.assertEqual(self.q.waiting(), 0)


class Limit(Base):
    def test_one_answer_only(self):
        """End of the turn never seen: the first answer goes as before the queue, the next one has its own limit."""
        self.maestro("je travaille", end=False)
        self.answer(A, B)
        self.run_queue(aq.LIMIT)
        self.assertEqual(self.got(), [])
        self.run_queue(60)
        self.assertEqual(self.got(), [A])
        self.run_queue(aq.LIMIT)
        self.assertEqual(self.got(), [A, B])

    def test_text_left_at_the_terminal(self):
        self.tmux.line = "brouillon"
        self.answer(A)
        self.run_queue(60)
        self.assertEqual((self.got(), self.tmux.line), ([], "brouillon"))
        self.run_queue(aq.LIMIT)
        self.assertEqual((self.got(), self.tmux.line), ([A], ""))

    def test_failure_waits_for_the_next_limit(self):
        self.maestro("je travaille", end=False)
        self.answer(A)
        self.tmux.lost = 4
        self.run_queue(aq.LIMIT + 2)
        keys = self.tmux.keys
        self.run_queue(60)
        self.assertLessEqual(self.tmux.keys - keys, 1)  # our paste erased, no more
        self.assertEqual((self.got(), self.tmux.line, self.q.waiting()), ([], "", 1))


class Cleanup(Base):
    def test_requested_cleanup_waits_for_the_answers(self):
        self.reset.request("user")
        self.answer(A)
        self.tick(3)
        self.assertEqual((self.reset.step, self.tmux.keys), ("pending", 0))
        self.run_queue()
        self.assertEqual(self.got(), [A], "a cleanup only pending does not hold the answers")

    def test_automatic_cleanup_waits_for_the_answers(self):
        self.user_msg("salut", age=300)
        self.maestro("bonjour", context=250_000, age=290)
        self.reset.auto_at = 0
        self.answer(A)
        self.tick(3)
        self.assertIsNone(self.reset.step)
        self.q._done(self.q._load()[0]["id"])
        self.tick(1)
        self.assertIsNotNone(self.reset.step, "same situation without an answer: it starts")

    def test_answer_during_a_cleanup(self):
        """The handover is under way: the answer neither stops it nor gets lost, the new session receives it."""
        self.ready()
        first = self.path
        self.answer(A)
        self.run_queue(aq.LIMIT + 60)
        self.assertNotIn(A, self.got())
        self.tick()
        self.assertEqual((self.reset.step, self.cleared()), (None, 1), self.reset.last)
        self.assertNotEqual(self.path, first)
        self.run_queue()
        self.assertIn(json.dumps(A), self.path.read_text())
        self.assertNotIn(json.dumps(A), first.read_text())
        self.assertEqual((self.got().count(A), self.q.waiting()), (1, 0))


class Desk(Base):
    def test_chat_shows_it_at_once(self):
        items = [{"k": "maestro", "text": "?"}]
        self.answer(A + "\n\n[corrections : « a » → « b »]")
        row = self.q.chat(items)[-1]
        self.assertEqual((row["k"], row["text"], row["queued"]), ("user", A, True))
        self.assertEqual(len(items), 1, "the conversation read from the transcript is not touched")
        self.q._mark(self.q._load()[0]["id"], None, 0)
        got = [*items, {"k": "user", "text": A}]
        self.assertEqual(self.q.chat(got), got, "delivered, about to leave the queue: shown once")

    def test_lost_reply(self):
        """The page did not get the reply: the server says the answer is there, the card does not come back."""
        self.answer(A)
        self.assertTrue(self.app.seen_since(A, 5))
        self.assertFalse(self.app.seen_since(B, 5))


class Page(unittest.TestCase):
    def test_only_the_answers_to_the_cards(self):
        """The two senders of the "To decide" cards carry the flag, with the cards they answer; every other send() does not."""
        src = desk_js()
        flagged = [ln.strip() for ln in src.splitlines() if re.search(r"await send\(.*, true, (?:c \? \[|go\.map\().*", ln)]
        self.assertEqual(len(flagged), 2, flagged)
        self.assertTrue(all("extAns(" in ln for ln in flagged), flagged)
        self.assertIn("...(answer?.explain ? answer : answer ? { answer: true, cards: ", src)  # `explain`: tests/test_decision_explain.py


class Http(unittest.TestCase):
    def test_answer_with_the_producer_stopped(self):
        w = tl.WebServer()
        try:
            self.assertEqual(w.call("/api/send", {"text": A, "answer": True})[0], 200)
            self.assertEqual(w.call("/api/send", {"text": "bonjour"})[0], 200)
            self.assertEqual([t.split("\n")[0] for t in w.sent_texts()], ["bonjour"])  # the chat as before
            rows = [x for x in w.call("/api/state")[1]["chat"] if x["k"] == "user"]
            self.assertEqual([(x["text"], x["queued"]) for x in rows], [(A, True)])
            self.assertTrue(w.call("/api/send/check", {"text": A, "age": 1})[1]["seen"])
            kept = json.loads((w.state.parent / "answer-queue.json").read_text(encoding="utf-8"))
            self.assertEqual([x["shown"] for x in kept["items"]], [A])
        finally:
            w.close()


if __name__ == "__main__":
    unittest.main()
