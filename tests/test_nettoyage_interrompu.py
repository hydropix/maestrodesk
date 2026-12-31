"""Session cleanup cut by a restart of the desk (docs/session-cleanup.md): the desk is killed at each tmux command of
the cleanup, then started again on the same state file, the same terminal and the same transcripts. Whatever the
moment: /clear submitted once at most, a text typed at the terminal neither erased nor sent, no command of ours left
in the input area, no /clear without a note up to date. Also: SIGTERM (stop), reading of the input area.
Same simulation as tests/test_nettoyage.py. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_nettoyage_interrompu"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import json
import subprocess
import threading
import time
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dispatch"))
import tmuxscreen  # noqa: E402
import test_nettoyage as tn  # noqa: E402
from steady_clock import stamp  # noqa: E402


class Killed(BaseException):
    """The desk dies here (SIGKILL): no `except Exception` runs."""


class Terminal(tn.FakeTmux):
    """tn.FakeTmux + paste of the instruction, death of the desk before or after the nth key, text typed meanwhile."""

    def __init__(self, t):
        super().__init__(t)
        self.keys, self.die, self.lost, self.on_key, self.buffer, self.unread = 0, None, 0, None, "", False
        self.add = None  # text typed by somebody right after the desk has read exactly "/clear" on the screen

    def shown(self):
        return "\x1b[38;2;1;2;3m" + "─" * 60 + "\n❯ Yes\n  No\nenter to confirm · esc to decline" if self.unread else super().shown()

    def run(self, cmd, **kw):
        args = cmd[3:]
        if args[0] not in ("send-keys", "load-buffer", "paste-buffer"):
            res = super().run(cmd, **kw) or subprocess.CompletedProcess(cmd, 0, b"", b"")
            if self.add and "-e" in args and self.line == "/clear":
                self.line, self.add = self.line + self.add, None
            return res
        self.keys += 1
        if self.die == (self.keys, "before"):
            raise Killed
        if args[0] == "load-buffer":
            self.buffer = kw["input"].decode()
        elif args[0] == "paste-buffer":
            self.line += "[Pasted text #1]" if self.t.placeholder else self.buffer
        elif args[-1] == "Enter" and self.lost:
            self.lost -= 1  # Enter arrived too soon: ignored
        elif args[-1] == "Enter" and self.buffer and self.line:
            self.typed.append(self.line)
            self.t.write(type="user", message={"role": "user", "content": self.buffer})
            self.line = self.buffer = ""
        else:
            super().run(cmd, **kw)
        if self.on_key:
            self.on_key(args)
        if self.die == (self.keys, "after"):
            raise Killed
        return subprocess.CompletedProcess(cmd, 0, b"", b"")


class Base(tn.Base):
    WAITS = {"RECOVER_SETTLE": 0, "RECOVER_WAIT": 0.05, "RECOVER_MAX": 60, "STOP_INFLIGHT": 1, "STOP_RESET": 60}

    def setUp(self):
        super().setUp()
        a = self.app
        self._waits = {k: getattr(a, k) for k in (*self.WAITS, "RESET_MODE", "EVENTS_LOCK", "time")}
        tn.put(a, **self.WAITS, EVENTS_LOCK=self.tmp / "absent.lock")
        self.nap = 0.005  # s: longest sleep of the desk (the clock itself is the real one)
        tn.put(a, time=types.SimpleNamespace(**{**vars(time), "sleep": lambda s: time.sleep(min(s, self.nap))}))
        tn.put(a, send_to_maestro=self._orig["send_to_maestro"])  # the real one, on the simulated terminal
        self.placeholder = False
        self.path = self.tmp / "transcripts" / "session-0.jsonl"
        self.path.write_text("")
        (self.tmp / "transcripts" / "s0.jsonl").unlink()
        tn.put(a, TRANSCRIPT=a.Transcript())
        self.terminal()
        self.addCleanup(a.STOPPING.clear)

    def tearDown(self):
        tn.put(self.app, **self._waits)
        super().tearDown()

    def terminal(self):
        self.tmux = Terminal(self)
        self.app.subprocess.run = self.tmux.run

    def new_session(self):
        """Transcript born from a /clear: it names the one it leaves."""
        old = self.path.stem
        self.path = self.path.with_name(f"session-{next(self.n) + 1}.jsonl")
        self.path.write_text(json.dumps({"type": "derived-from", "sessions": [{"id": old, "via": "clear"}]}) + "\n")
        stamp(self.path)

    def restart(self):
        """New desk process: only the disk and the terminal remain."""
        a = self.app
        self.tmux.die = None
        a.STOPPING.clear()
        a.MENU_CACHE.update(at=0.0, hint=None)
        tn.put(a, TRANSCRIPT=a.Transcript())
        self.reset = a.RESET = a.SessionReset(paths=self.reset.paths)
        self.reset.load()

    def ask(self):
        self.user_msg("salut", age=300)
        self.maestro("bonjour", context=80_000, age=290)
        self.reset.request("user")
        self.tick()

    def ready(self):
        """Handover written, the next tick sends /clear."""
        self.ask()
        self.assertEqual(self.reset.step, "handoff", self.reset.last)
        self.maestro_writes_note()
        time.sleep(0.02)
        self.tmux.keys = 0

    def settle(self, seconds=20.0):
        """Ticks until the request is over, or for `seconds` once it waits for something of the Producer. The recovery
        itself is not counted in `seconds`: a loaded machine may freeze the test longer than that."""
        guard = time.monotonic() + 60
        while self.reset.recovering and time.monotonic() < guard:
            self.tick()
            time.sleep(0.01)
        end = time.monotonic() + seconds
        while self.reset.step == "handoff" and not self.tmux.line and time.monotonic() < end:
            self.tick()
            time.sleep(0.01)

    def tick_killed(self):
        try:
            self.tick()
        except Killed:
            return True
        return False


class TestTueAChaqueTouche(Base):
    def keys_of_a_clear(self):
        self.ready()
        self.tick()
        self.assertTrue(self.reset.last["ok"], self.reset.last)
        self.assertEqual(self.tmux.typed[-2:], ["/clear", "/rename Maestro"])
        return self.tmux.keys

    def again(self):
        self.doCleanups()
        self.tearDown()
        self.setUp()

    def test_clear(self):
        total = self.keys_of_a_clear()
        self.assertEqual(total, 4)  # /clear, Enter, /rename, Enter
        for typed in ("", "brouillon à garder"):
            for n in range(1, total + 1):
                for when in ("before", "after"):
                    with self.subTest(key=n, when=when, typed=typed):
                        self.again()
                        self.ready()
                        self.tmux.die = (n, when)
                        self.assertTrue(self.tick_killed())
                        self.tmux.line += typed  # typed at the terminal while the desk is down
                        self.restart()
                        self.assertIsNotNone(self.reset.public()["step"], "maestro-events must stay out")
                        self.settle()
                        self.assertLessEqual(self.cleared(), 1)
                        self.assertIsNone(self.reset.recovering)
                        self.assertFalse([x for x in self.tmux.typed if "brouillon" in x], "never sent")
                        if typed:
                            self.assertIn(typed, self.tmux.line, "never erased")
                            if self.cleared() == 0 and self.reset.step is None:
                                self.assertIn("laissé tel quel", self.reset.last["error"])
                        else:
                            self.assertEqual(self.tmux.line, "")
                            self.assertIsNone(self.reset.step)
                            # Enter not pressed: the cleanup is resumed. Enter about to be: abandoned.
                            self.assertEqual(self.cleared(), 0 if (n, when) == (2, "before") else 1)
                            self.assertEqual(self.reset.last["ok"], self.cleared() == 1, self.reset.last)
                            if self.cleared():
                                self.assertIn("/rename Maestro", self.tmux.typed)

    def test_consigne(self):
        for placeholder in (False, True):
            for n in range(1, 4):  # load-buffer, paste-buffer, Enter
                for when in ("before", "after"):
                    with self.subTest(key=n, when=when, placeholder=placeholder):
                        self.again()
                        self.placeholder = placeholder
                        self.tmux.die = (n, when)
                        with self.assertRaises(Killed):
                            self.ask()
                        self.restart()
                        self.assertIsNotNone(self.reset.public()["step"])
                        self.settle(0.5)
                        sent = (n, when) == (3, "after")
                        pasted = (n, when) in ((2, "after"), (3, "before"))
                        self.assertEqual(len(self.tmux.typed), 1 if sent else 0)
                        self.assertEqual(self.cleared(), 0)
                        if sent:
                            self.assertEqual(self.reset.step, "handoff")
                            self.maestro_writes_note()
                            time.sleep(0.02)
                            self.tick()
                            self.assertEqual(self.cleared(), 1)
                        elif pasted and placeholder:  # cannot be told from a paste of the user: left, and said
                            self.assertEqual(self.tmux.line, "[Pasted text #1]")
                            self.assertIn("laissé tel quel", self.reset.last["error"])
                        else:
                            self.assertEqual(self.tmux.line, "")
                            self.assertEqual(self.reset.step, "pending")
                            self.tick()
                            self.assertEqual(self.reset.step, "handoff")


    def test_consigne_et_brouillon(self):
        """Instruction pasted, then text typed after it while the desk is down: both left."""
        self.tmux.die = (2, "after")
        with self.assertRaises(Killed):
            self.ask()
        self.tmux.line += " mon brouillon"
        kept = self.tmux.line
        self.restart()
        self.settle()
        self.assertEqual((self.tmux.line, self.tmux.typed, self.reset.step), (kept, [], None))
        self.assertIn("laissé tel quel", self.reset.last["error"])


class TestReprise(Base):
    def killed_at(self, n, when):
        self.ready()
        self.tmux.die = (n, when)
        self.assertTrue(self.tick_killed())

    def test_nouveau_transcript_tardif(self):
        """Enter pressed, desk back before the new transcript exists: waited for, not sent again."""
        tn.put(self.app, RECOVER_WAIT=60)
        self.ready()
        born, self.new_session = self.new_session, lambda: None
        self.tmux.die = (2, "after")
        self.assertTrue(self.tick_killed())
        self.restart()
        self.tick(3)
        self.assertEqual(self.reset.step, "clearing")
        born()
        self.tick()
        self.assertTrue(self.reset.last["ok"], self.reset.last)
        self.assertEqual(self.cleared(), 1)

    def test_tue_pendant_le_titre(self):
        """/rename typed long after the last line of the new transcript: still a success, line cleaned."""
        self.killed_at(3, "after")
        old = time.time() - 10
        os.utime(self.path, (old, old))
        self.restart()
        self.settle()
        self.assertTrue(self.reset.last["ok"], self.reset.last)
        self.assertEqual((self.tmux.line, self.cleared(), self.tmux.typed[-1]), ("", 1, "/rename Maestro"))

    def test_entree_sans_trace(self):
        """Enter pressed, nothing came: never pressed again."""
        self.ready()
        self.new_session = lambda: None
        self.tmux.die = (2, "after")
        self.assertTrue(self.tick_killed())
        self.restart()
        self.settle()
        self.assertEqual(self.cleared(), 1)
        self.assertFalse(self.reset.last["ok"])

    def test_note_depassee_pendant_l_arret(self):
        """/clear typed, desk down, an [event] reaches the Producer: another note before any /clear."""
        self.killed_at(1, "after")
        time.sleep(0.02)
        self.write(type="user", message={"role": "user", "content": self.app.EVENT_TAGS[0] + " tâche finie"})
        self.maestro("vu")
        self.restart()
        while self.reset.recovering:
            self.tick()
        self.tick()
        self.assertEqual((self.cleared(), self.reset.step, self.tmux.line), (0, "pending", ""))
        self.assertIn("nouvelle note", self.reset.wait)

    def test_message_pendant_l_arret(self):
        self.killed_at(1, "after")
        self.user_msg("attends")
        self.restart()
        self.settle(0.5)
        self.assertEqual((self.cleared(), self.reset.step, self.tmux.line), (0, "pending", ""))

    def test_mode_off(self):
        """Cleanup turned off at the restart: the line is erased all the same, nothing is sent."""
        self.killed_at(1, "after")
        tn.put(self.app, RESET_MODE="off")
        self.restart()
        self.settle()
        self.assertEqual((self.cleared(), self.reset.step, self.tmux.line), (0, None, ""))
        self.assertFalse(self.reset.last["ok"])

    def test_etat_d_une_ancienne_version(self):
        """`clearing` without the phase: line erased, never sent (Enter may have gone)."""
        self.ready()
        self.tmux.line = "/clear"
        self.reset.paths[0].write_text(json.dumps({"step": "clearing", "by": "auto", "since": 1, "sent": time.time()}))
        self.restart()
        self.settle()
        self.assertEqual((self.cleared(), self.reset.step, self.tmux.line), (0, None, ""))

    def test_ecran_illisible(self):
        """Dialog on the screen: no key at all, abandoned after RECOVER_MAX."""
        self.killed_at(1, "after")
        self.restart()
        self.tmux.unread, self.tmux.keys = True, 0
        self.tick()
        self.assertEqual(self.reset.step, "clearing")
        tn.put(self.app, RECOVER_MAX=0)
        self.settle()
        self.assertEqual((self.tmux.keys, self.reset.step), (0, None))
        self.assertIn("illisible", self.reset.last["error"])

    def test_annulation_refusee_pendant_la_reprise(self):
        self.killed_at(1, "after")
        self.restart()
        with self.assertRaises(RuntimeError):
            self.reset.cancel()


class TestTexteAuTerminal(Base):
    """Somebody types in the Producer's terminal during a normal cleanup."""

    def test_avant_la_consigne(self):
        self.tmux.line = "je tape"
        self.ask()
        self.assertEqual((self.reset.step, self.tmux.line, self.tmux.keys), ("pending", "je tape", 0))
        self.assertIn("terminal", self.reset.wait)
        self.tmux.line = ""
        self.tick()
        self.assertEqual(self.reset.step, "handoff")

    def test_avant_clear(self):
        self.ready()
        self.tmux.line = "je tape"
        self.tick()
        self.assertEqual((self.reset.step, self.tmux.line, self.tmux.keys), ("handoff", "je tape", 0))
        self.tmux.line = ""
        self.tick()
        self.assertEqual(self.cleared(), 1)

    def test_pendant_clear(self):
        """Text added after /clear, before Enter: neither sent nor erased."""
        self.ready()

        def add(args):
            if args[-1] == "/clear":
                self.tmux.line += " attends"
        self.tmux.on_key = add
        self.tick()
        self.assertEqual((self.tmux.line, self.cleared(), self.reset.step), ("/clear attends", 0, None))
        self.assertEqual(self.tmux.keys, 1)

    def test_juste_avant_entree(self):
        """Text added while the command menu displays, after /clear was read alone: read again, not sent."""
        self.ready()
        self.tmux.add = " attends"
        self.tick()
        self.assertEqual((self.tmux.line, self.cleared(), self.reset.step), ("/clear attends", 0, None))
        self.assertEqual(self.tmux.keys, 1)

    def test_juste_avant_d_effacer(self):
        """Same during the recovery: the line is read again just before being erased."""
        self.ready()
        self.tmux.die = (1, "after")
        self.assertTrue(self.tick_killed())
        self.restart()
        self.tmux.add = " attends"
        self.settle()
        self.assertEqual((self.tmux.line, self.cleared(), self.reset.step), ("/clear attends", 0, None))

    def test_pendant_la_consigne(self):
        """Text added after the paste, or after a lost first Enter: neither sent nor erased."""
        for lost, on in ((0, "maestro"), (1, "Enter")):  # last argument of paste-buffer; Enter
            with self.subTest(on=on):
                self.placeholder = True
                self.tmux.lost, self.tmux.line, self.tmux.typed = lost, "", []

                def add(args):
                    if args[-1] == on:
                        self.tmux.line += " attends"
                self.tmux.on_key = add
                self.ask()
                self.assertEqual((self.tmux.line, self.tmux.typed), ("[Pasted text #1] attends", []))
                self.assertIsNone(self.reset.step)
                self.assertIn("laissé tel quel", self.reset.last["error"])

    def test_consigne_entree_perdue(self):
        self.placeholder = True
        self.tmux.lost = 1
        self.ask()
        self.assertEqual((self.reset.step, self.tmux.line, len(self.tmux.typed)), ("handoff", "", 1))

    def test_consigne_jamais_prise(self):
        self.placeholder = True
        self.tmux.lost = 9
        self.ask()
        self.assertEqual((self.reset.step, self.tmux.line, self.tmux.typed), (None, "", []))

    def test_ecran_illisible_apres_la_frappe(self):
        """/clear typed, then a dialog hides the input area: settled once it can be read again, without a restart."""
        self.ready()

        def hide(args):
            self.tmux.unread = args[-1] == "/clear"
        self.tmux.on_key = hide
        self.tick(2)
        self.assertEqual((self.reset.step, self.tmux.line), ("clearing", "/clear"))
        self.tmux.unread, self.tmux.on_key = False, None
        self.settle()
        self.assertEqual((self.cleared(), self.tmux.line), (1, ""))
        self.assertTrue(self.reset.last["ok"], self.reset.last)

    def test_titre_entrees_perdues(self):
        """Every Enter of /rename lost: the line does not stay in the terminal, the cleanup is a success."""
        for lost in (1, 9):
            with self.subTest(lost=lost):
                self.terminal()
                self.ready()

                def lose(args):
                    if args[-1].startswith("/rename"):
                        self.tmux.lost = lost
                self.tmux.on_key = lose
                self.tick()
                self.assertTrue(self.reset.last["ok"], self.reset.last)
                self.assertEqual((self.tmux.line, "/rename Maestro" in self.tmux.typed), ("", lost == 1))

    def test_entree_perdue(self):
        """First Enter ignored: pressed again only because the line is still exactly /clear."""
        self.ready()
        self.tmux.lost = 1
        self.tick()
        self.assertEqual(self.cleared(), 1)
        self.assertTrue(self.reset.last["ok"])

    def test_entrees_toutes_perdues(self):
        self.ready()
        self.tmux.lost = 9
        self.tick()
        self.assertEqual((self.cleared(), self.tmux.line), (0, ""))
        self.assertFalse(self.reset.last["ok"])

    def test_texte_apres_clear(self):
        """The user types in the new session: no /rename over it, the cleanup is a success."""
        self.ready()

        def typing(args):
            if args[-1] == "Enter":
                self.tmux.line = "bonjour"
        self.tmux.on_key = typing
        self.tick()
        self.assertEqual((self.tmux.line, self.cleared()), ("bonjour", 1))
        self.assertTrue(self.reset.last["ok"])


class TestArret(Base):
    """SIGTERM: the keys in progress run to the end, nothing starts."""

    def stop(self):
        a, gone = self.app, threading.Event()
        orig = a.os._exit
        a.os._exit = lambda code: gone.set()
        try:
            a.stop(None, None)
        finally:
            a.os._exit = orig
        self.assertTrue(gone.is_set())

    def test_clear_en_cours(self):
        self.ready()
        typed = threading.Event()

        def on_key(args):
            typed.set()
            self.app.STOPPING.wait(30)  # the stop arrives here, however slow the machine is
        self.tmux.on_key = on_key
        th = threading.Thread(target=self.tick)
        th.start()
        self.assertTrue(typed.wait(30))
        self.stop()  # /clear typed, Enter not pressed
        state = json.loads(self.reset.paths[0].read_text())
        self.assertEqual((state["step"], state["phase"], state["last"]["ok"]), (None, None, True))
        self.assertEqual((self.cleared(), self.tmux.line), (1, ""))
        th.join()

    def test_limite_de_temps(self):
        self.ready()
        self.app.STOP_RESET = 0.2
        self.reset.active = True
        t = time.monotonic()
        self.stop()
        self.assertLess(time.monotonic() - t, 30)  # not STOP_RESET of Base (60)

    def test_limite_des_lancements(self):
        """A launch that never ends is given up after STOP_INFLIGHT (1 s here), whatever STOP_RESET is (60)."""
        t = time.monotonic()
        with self.app.inflight():
            self.stop()
        self.assertEqual(self.app.INFLIGHT, [0])
        self.assertTrue(1 <= time.monotonic() - t < 30)

    def test_lancements_refuses(self):
        a = self.app
        for path in ("/api/send", "/api/task/follow-up", "/api/task/dismiss", "/api/meeting/say", "/api/talk/open"):
            self.assertTrue(a.launches(path), path)
        for path in ("/api/layout", "/api/boxes", "/api/task/ask", "/api/send/check", "/api/session/reset"):
            self.assertFalse(a.launches(path), path)
        a.STOPPING.set()
        with self.assertRaises(a.NotSent):  # it was waiting for FOLLOW_LOCK when the stop was asked
            a.direct_follow_up("1201-000000-aaaa", "encore")
        a.meetings_loop()  # returns, without a pass

    def test_rien_ne_commence(self):
        self.ready()
        self.app.STOPPING.set()
        self.tick()
        self.assertEqual((self.tmux.keys, self.reset.step), (0, "handoff"))
        with self.assertRaises(self.app.InputBusy):  # stop asked between the decision and the tmux lock
            self.app.clear_maestro(self.reset.sent)
        self.assertEqual(self.tmux.keys, 0)
        self.restart()
        self.tick()
        self.assertEqual(self.cleared(), 1)

    def test_consigne_non_perdue(self):
        """Stop asked just before the instruction: the request stays pending instead of failing."""
        self.user_msg("salut", age=300)
        self.maestro("bonjour", context=80_000, age=290)
        self.reset.request("user")
        self.app.STOPPING.set()
        self.reset._ask("test")
        self.assertEqual((self.reset.step, self.reset.phase, self.tmux.keys), ("pending", None, 0))


class TestSaisie(unittest.TestCase):
    """dispatch/tmuxscreen.input_text on screens of Claude Code 2.1.354."""

    def test_ecrans(self):
        read = tmuxscreen.input_text
        self.assertEqual(read(tn.screen("")), "")  # greyed suggestion
        self.assertEqual(read(tn.screen("/clear")), "/clear")  # 38;2;r;g;b is a colour, not a greyed passage
        self.assertEqual(read(tn.screen("/rename Maestro")), "/rename Maestro")
        self.assertEqual(read(tn.screen("[Pasted text #1]")), "[Pasted text #1]")
        self.assertEqual(read(tn.screen("\x1b[38;5;2mvert\x1b[39m")), "vert")
        self.assertEqual(read(tn.screen("a\n  b")), "a\nb")

    def test_illisible(self):
        for s in ("", "  esc to go back", "─" * 60 + "\n❯ Yes\n  No\nenter to confirm · esc to decline"):
            self.assertIsNone(tmuxscreen.input_text(s))


if __name__ == "__main__":
    unittest.main()
