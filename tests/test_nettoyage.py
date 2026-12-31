"""Session cleanup (SessionReset): running tasks, automatic thresholds, Director message
during the handover. app.py imported with fake paths (never the real ~/.dispatch nor the real
tmux session); tmux replaced by a simulation (subprocess.run), send to Maestro replaced by a write
in a fake transcript. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_nettoyage"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
from steady_clock import stamp  # noqa: E402  (transcript, note and desk compared by date)
import datetime as dt
import importlib.util
import itertools
import json
import subprocess
import os
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_decisions as td  # noqa: E402  (make_task)

ROOT = Path(__file__).resolve().parent.parent


def iso(age=0.0):
    return dt.datetime.fromtimestamp(time.time() - age, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


PARTS = ("producer_tmux", "session_reset")  # files taken out of web/app.py that read the names replaced by these tests


def put(app, **names):
    """Replaces each name in app.py and in the PARTS, wherever it is read: each file has its own copy of an imported name."""
    for name, value in names.items():
        held = [m for m in (app, *(getattr(app, p, None) for p in PARTS)) if hasattr(m, name)]
        assert held, name
        for m in held:
            setattr(m, name, value)


def load_app(tmp):
    """app.py as a new process would load it: the PARTS too, whose settings are read from the environment."""
    for part in PARTS:
        sys.modules.pop(part, None)
    fake = {"DISPATCH_HOME": str(tmp / "dispatch"), "MAESTRO_TRANSCRIPTS": str(tmp / "transcripts"),
            "DISPATCH_CODE": str(ROOT / "dispatch"), "MAESTRO_SESSION_RESET": "auto",
            "MAESTRO_RESET_STATE": str(tmp / "web" / "reset.json"), "MAESTRO_HANDOFF": str(tmp / "handoff.md"),
            "MAESTRO_LAYOUT_FILE": str(tmp / "web" / "layout.json"), "MAESTRO_PRESENCE_FILE": str(tmp / "web" / "presence.json")}
    for k in ("MAESTRO_RESET_IDLE", "MAESTRO_RESET_CONTEXT", "MAESTRO_RESET_CONTEXT_HIGH"):
        fake[k] = None  # default values of the code
    saved = {k: os.environ.get(k) for k in fake}
    for k, v in fake.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    try:
        spec = importlib.util.spec_from_file_location("maestro_web_app_nettoyage", ROOT / "web" / "app.py")
        mod = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(ROOT / "web"))
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


RULE = "\x1b[38;2;136;136;136m" + "─" * 60
FOOTER = "\x1b[2m\x1b[39m  \x1b[0m\x1b[38;2;255;107;128m⏵⏵ bypass permissions on \x1b[38;2;168;168;168m(shift+tab to cycle)\x1b[39m"


def screen(line):
    """Screen of Claude Code 2.1.354 at rest, as `capture-pane -e -p` gives it (read on 2026-12-23): greyed
    suggestion in an empty input area, a /command coloured in it."""
    word, _, rest = line.partition(" ")
    shown = f"\x1b[38;2;177;185;249m{word}\x1b[39m{' ' + rest if rest else ''}" if line.startswith("/") else line
    return "\n".join(["● bonjour", RULE, "\x1b[39m❯ " + (shown or '\x1b[2mTry "how do I log an error?"\x1b[0m'), RULE,
                      FOOTER, ""])


class FakeTmux:
    """subprocess.run of the tmux commands: keeps the input; /clear + Enter = new transcript."""

    def __init__(self, t):
        self.t, self.line, self.typed, self.menu = t, "", [], False

    def shown(self):
        return "  esc to go back" if self.menu else screen(self.line)

    def run(self, cmd, **kw):
        args = cmd[3:] if cmd[:3] == ["tmux", "-L", "maestro"] else cmd
        if args[:1] == ["capture-pane"]:  # footer of a Claude Code menu left open, or nothing (app.pane_menu, tests/test_menu_ouvert.py)
            return subprocess.CompletedProcess(cmd, 0, self.shown().encode(), b"")
        if args[:1] == ["send-keys"]:
            keys = args[3:]
            if keys[:1] == ["-l"]:
                self.line += keys[1]
            elif keys == ["C-u"]:
                self.line = ""
            elif keys == ["Enter"] and self.line:
                self.typed.append(self.line)
                if self.line == "/clear":
                    self.t.new_session()
                self.line = ""
        return None


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory(prefix="nettoyage-test-")
        cls.tmp = Path(cls.tmpdir.name)
        (cls.tmp / "transcripts").mkdir()
        try:
            cls.app = load_app(cls.tmp)
        except Exception as e:  # noqa: BLE001
            raise unittest.SkipTest(f"web/app.py non importable : {e}")

    @classmethod
    def tearDownClass(cls):
        cls.tmpdir.cleanup()

    def setUp(self):
        a = self.app
        self.n = itertools.count()
        self.sent = []
        self.tmux = FakeTmux(self)
        self._orig = {k: getattr(a, k) for k in ("tmux_alive", "send_to_maestro", "RESET_QUIET", "MENU_DELAY", "CLEAR_POLL", "KEY_WAIT")}
        self._sub = a.subprocess.run
        a.subprocess.run = self.tmux.run
        put(a, tmux_alive=lambda: True, send_to_maestro=self.fake_send, RESET_QUIET=0, MENU_DELAY=0, CLEAR_POLL=0.01, KEY_WAIT=0.05)
        a.TYPING["at"] = None
        a.MENU_CACHE.update(at=0.0, hint=None)
        for p in (self.tmp / "transcripts").glob("*.jsonl"):
            p.unlink()
        self.path = self.tmp / "transcripts" / "s0.jsonl"
        self.path.write_text("")
        put(a, TRANSCRIPT=a.Transcript())
        self.reset = a.RESET = a.SessionReset(paths=[self.tmp / "web" / f"reset-{self.id()}.json"])
        self.handoff = Path(a.HANDOFF)
        self.handoff.unlink(missing_ok=True)

    def tearDown(self):
        put(self.app, **self._orig)
        self.app.subprocess.run = self._sub

    # --- transcript factice ---
    def new_session(self):
        self.path = self.tmp / "transcripts" / f"s{next(self.n) + 1}.jsonl"
        self.path.write_text("")
        stamp(self.path)
        time.sleep(0.01)

    def write(self, **d):
        d.setdefault("timestamp", iso())
        d.setdefault("uuid", str(uuid.uuid4()))
        with self.path.open("a") as f:
            f.write(json.dumps(d) + "\n")
        stamp(self.path)

    def user_msg(self, text, age=0.0):
        self.write(type="user", message={"role": "user", "content": text}, origin={"kind": "human"}, timestamp=iso(age))

    def maestro(self, text="ok", context=50_000, age=0.0, end=True):
        self.write(type="assistant", timestamp=iso(age), message={
            "role": "assistant", "model": "claude-opus-5-5", "content": [{"type": "text", "text": text}],
            "stop_reason": "end_turn" if end else "tool_use",
            "usage": {"input_tokens": 10, "cache_read_input_tokens": context - 10, "cache_creation_input_tokens": 0}})

    def fake_send(self, text, keep_typed=False):
        """The message arrives in the session (user line, like Claude Code at rest)."""
        self.sent.append(text)
        self.write(type="user", message={"role": "user", "content": text})

    def maestro_writes_note(self):
        """Full handover turn: note written, "ready", end of turn."""
        time.sleep(0.01)
        self.handoff.write_text("# note\n## Tâches en cours\n- 1207-x : relire")
        stamp(self.handoff)
        self.maestro("prêt", context=60_000)

    def tick(self, n=1):
        for _ in range(n):
            self.reset.tick()

    def cleared(self):
        return self.tmux.typed.count("/clear")


class TestTaches(Base):
    def test_nettoyage_avec_tache_en_cours(self):
        tid = td.make_task(self.app.dispatch.HOME, 1, "")
        (self.app.dispatch.TASKS / tid / "exit").unlink()
        self.assertEqual(self.app.dispatch.state_of(self.app.dispatch.TASKS / tid), "running")
        self.user_msg("salut", age=300)
        self.maestro("bonjour", context=80_000, age=290)
        self.reset.request("user")
        self.tick()
        self.assertEqual(self.reset.step, "handoff", self.reset.wait)
        self.assertTrue(self.sent and self.sent[0].startswith(self.app.HANDOFF_TAG))
        self.assertIn("Running tasks", self.sent[0])  # English: read by the Producer only
        self.assertIn("wait-any", self.sent[0])
        self.maestro_writes_note()
        time.sleep(0.05)
        self.tick()
        self.assertEqual(self.cleared(), 1)
        self.assertIsNone(self.reset.step)
        self.assertTrue(self.reset.last["ok"], self.reset.last)


class TestMenu(Base):
    def test_clear_attend_la_fermeture_du_menu(self):
        """A Claude Code menu left open would swallow /clear: the clean-up stays in `handoff` until it is closed."""
        self.user_msg("salut", age=300)
        self.maestro("bonjour", context=80_000, age=290)
        self.reset.request("user")
        self.tick()
        self.assertEqual(self.reset.step, "handoff", self.reset.wait)
        self.maestro_writes_note()
        time.sleep(0.05)
        self.tmux.menu = True
        self.tick()
        self.assertEqual(self.reset.step, "handoff")
        self.assertEqual(self.cleared(), 0)
        self.tmux.menu = False
        self.app.MENU_CACHE.update(at=0.0)
        self.tick()
        self.assertEqual(self.cleared(), 1)
        self.assertTrue(self.reset.last["ok"], self.reset.last)


class TestSeuils(Base):
    def test_defauts(self):
        a = self.app
        self.assertEqual((a.AUTO_IDLE, a.AUTO_IDLE2, a.AUTO_HIGH), (600, 3000, 200_000))
        self.assertEqual((a.AUTO_FACTOR, a.AUTO_MARGIN, a.BASE_DEFAULT, a.GROWTH_DEFAULT), (40, 10_000, 45_000, 600))

    def test_formule(self):
        t = self.app.auto_thresholds
        b, g, s10, s50 = t(None, 0, 0)                      # tout inconnu : B 45k, g 600
        self.assertEqual((b, g, s50), (45_000, 600, 55_000))
        self.assertAlmostEqual(s10, 45_000 + (40 * 45_000 * 600) ** 0.5, delta=1)   # ≈ 78 k
        self.assertTrue(77_000 < s10 < 79_000)
        self.assertEqual(t(45_000, 75_000, 50)[1], 600)     # (75k − 45k) / 50 appels
        self.assertEqual(t(45_000, 46_000, 11)[1], 300)     # borne basse
        self.assertEqual(t(45_000, 245_000, 11)[1], 1500)   # borne haute
        self.assertEqual(t(50_000, 60_000, 1)[1], 600)      # a single call: g unknown
        self.assertEqual(t(60_000, 70_000, 3)[3], 70_000)   # B included in the 50 min threshold

    def test_base_mesuree(self):
        for ctx in (46_000, 47_000, 48_000):
            self.maestro("a", context=ctx)
        snap = self.app.TRANSCRIPT.snapshot()
        self.assertEqual((snap["base"], snap["calls"]), (46_000, 3))
        self.maestro("compactage", context=20_000)           # chute > 40 % : nouveau B
        snap = self.app.TRANSCRIPT.snapshot()
        self.assertEqual((snap["base"], snap["calls"]), (20_000, 1))

    def test_seuil_haut_user_present(self):
        self.user_msg("on avance", age=90)
        self.maestro("oui", context=250_000, age=80)
        # The Director is typing (draft, keystroke 5 s ago): nothing
        self.app.TYPING["at"] = time.time() - 5
        self.tick()
        self.assertIsNone(self.reset.step)
        self.assertEqual(self.sent, [])
        # Dictation in progress (the page sends 0): nothing
        self.app.note_typing("0")
        self.tick()
        self.assertIsNone(self.reset.step)
        # He finished writing more than a minute ago: goes, even if present
        self.app.TYPING["at"] = time.time() - 120
        self.tick()
        self.assertEqual(self.reset.step, "handoff")
        self.assertEqual(self.reset.by, "auto")
        self.assertIn("contexte 250k", self.sent[0])

    def test_seuil_haut_message_recent(self):
        self.user_msg("tu peux regarder ?", age=20)
        self.maestro("je regarde", context=250_000, age=15)
        self.tick()
        self.assertIsNone(self.reset.step)
        self.assertEqual(self.sent, [])

    def test_seuil_bas(self):
        self.user_msg("à plus", age=300)
        self.maestro("ok", context=150_000, age=290)
        self.tick()
        self.assertIsNone(self.reset.step)  # present for 5 min, under the high threshold

    def test_seuil_bas_absent(self):
        self.user_msg("à plus", age=11 * 60)
        self.maestro("début", context=45_000, age=700)   # B = 45k
        self.maestro("ok", context=150_000, age=650)
        self.tick()
        self.assertEqual(self.reset.step, "handoff")
        self.assertIn("absent depuis plus de 10 min", self.sent[0])

    def test_seuil_10_min_sous_la_formule(self):
        self.user_msg("à plus", age=11 * 60)
        self.maestro("début", context=45_000, age=700)
        self.maestro("ok", context=70_000, age=650)      # < B + sqrt(40*B*g) ~ 78k, and < 50 min
        self.tick()
        self.assertIsNone(self.reset.step)

    def test_seuil_50_min(self):
        self.user_msg("à plus", age=51 * 60)
        self.maestro("début", context=45_000, age=3100)
        self.maestro("ok", context=57_000, age=3050)     # > B + 10k = 55k, silence > 50 min
        self.tick()
        self.assertEqual(self.reset.step, "handoff")
        self.assertIn("absent depuis plus de 50 min", self.sent[0])

    def test_seuil_50_min_pas_atteint(self):
        self.user_msg("à plus", age=30 * 60)
        self.maestro("début", context=45_000, age=1900)
        self.maestro("ok", context=57_000, age=1850)     # au-dessus de 55k mais silence de 30 min seulement
        self.tick()
        self.assertIsNone(self.reset.step)

    def test_producer_occupe(self):
        self.user_msg("à plus", age=900)
        self.maestro("je lance", context=250_000, age=5, end=False)
        self.tick()
        self.assertIsNone(self.reset.step)


class TestHorloge(Base):
    def test_dates_et_non_ages(self):
        """Dates of the transcript and of the note compared as such: a slow machine between two readings of the clock changes nothing."""
        real = self.app.time

        class Slow:  # every reading of the clock is 50 ms later than the one before
            def __init__(self):
                self.late = 0.0

            def __getattr__(self, name):
                return getattr(real, name)

            def time(self):
                self.late += 0.05
                return real.time() + self.late
        self.app.HANDOFF.write_text("note", encoding="utf-8")
        t = real.time() - 5
        os.utime(self.app.HANDOFF, (t, t))
        at = lambda s: dt.datetime.fromtimestamp(t + s, dt.timezone.utc).isoformat()
        slow = Slow()
        put(self.app, time=slow)  # note_stale
        self.app.transcript.time = slow  # iso_age
        self.addCleanup(put, self.app, time=real)
        self.addCleanup(setattr, self.app.transcript, "time", real)
        self.assertFalse(self.app.note_stale({"last_prompt": at(-0.01)}))
        self.assertTrue(self.app.note_stale({"last_prompt": at(0.01)}))
        self.assertFalse(self.app.note_stale({"last_prompt": None}))


class TestUserDAbord(Base):
    def start(self):
        self.user_msg("salut", age=300)
        self.maestro("bonjour", context=80_000, age=290)
        self.reset.request("user")
        self.tick()
        self.assertEqual(self.reset.step, "handoff")

    def test_message_pendant_la_passation(self):
        self.start()
        # The Director writes while Maestro drafts: his message is absorbed during the turn
        self.write(type="attachment", attachment={"type": "queued_command", "commandMode": "prompt",
                                                  "prompt": "attends, encore une chose"})
        self.maestro_writes_note()
        self.tick()
        self.assertEqual(self.cleared(), 0)
        self.assertEqual(self.reset.step, "pending")
        # Maestro answers him; 60 s after his message, new handover then /clear
        self.maestro("bien sûr, voilà")
        self.tick()
        self.assertEqual(self.reset.wait, "Le Director vient d'écrire")
        self.assertEqual(len(self.sent), 1)
        put(self.app, RESET_AFTER_USER=0)
        try:
            self.tick()
            self.assertEqual(self.reset.step, "handoff")
            self.assertEqual(len(self.sent), 2)
            self.maestro_writes_note()
            time.sleep(0.05)
            self.tick()
        finally:
            put(self.app, RESET_AFTER_USER=60)
        self.assertEqual(self.cleared(), 1)
        old = (self.tmp / "transcripts" / "s0.jsonl").read_text()
        self.assertLess(old.index("attends, encore une chose"), old.rindex("[nettoyage de session]"))

    def test_message_en_file(self):
        self.start()
        self.maestro_writes_note()
        self.write(type="queue-operation", operation="enqueue", content="et le port ?")
        self.tick()
        self.assertEqual(self.cleared(), 0)
        self.assertEqual(self.reset.step, "handoff")

    def test_message_juste_avant_clear(self):
        """The message arrives between the decision and /clear: check under the lock, /clear does not go out."""
        self.start()
        self.maestro_writes_note()
        orig = self.app.user_first

        def late(sent):
            self.user_msg("stop, j'ai une question")
            return orig(sent)
        put(self.app, user_first=late)
        try:
            self.tick()
        finally:
            put(self.app, user_first=orig)
        self.assertEqual(self.cleared(), 0)
        self.assertEqual(self.reset.step, "pending")
        self.assertIsNone(self.reset.last)

    def just_before_clear(self, happens):
        """`happens` runs between the decision to send /clear and the check under the lock of the terminal."""
        self.start()
        self.maestro_writes_note()
        orig, seen = self.app.user_first, []

        def late(sent):
            seen.append(self.app.SEND_LOCK.locked())
            time.sleep(0.01)
            happens()
            return orig(sent)
        put(self.app, user_first=late)
        try:
            self.tick()
        finally:
            put(self.app, user_first=orig)
        self.assertEqual(seen, [True], "checked once, no send can slip in")
        self.assertEqual((self.cleared(), self.tmux.typed, self.tmux.line), (0, [], ""), "nothing typed")
        self.assertEqual((self.reset.step, self.reset.last), ("pending", None), "same request, another note first")

    def test_main_reprise_juste_avant_clear(self):
        """The Producer starts working again by itself (end of a background wait): /clear would cut its turn."""
        self.just_before_clear(lambda: self.maestro("je reprends", end=False))
        self.assertIn("a repris la main", self.reset.wait)

    def test_note_depassee_juste_avant_clear(self):
        """An event received and dealt with in between: at rest again, but the note does not tell it."""
        def event():
            self.write(type="user", message={"role": "user", "content": self.app.EVENT_TAGS[0] + " tâche finie"})
            self.maestro("vu")
        self.just_before_clear(event)
        self.assertIn("nouvelle note", self.reset.wait)

    def test_note_depassee_sans_redemarrage(self):
        """Same event before the decision: no key at all, then a second note and /clear."""
        self.start()
        self.maestro_writes_note()
        time.sleep(0.01)
        self.write(type="user", message={"role": "user", "content": self.app.EVENT_TAGS[0] + " tâche finie"})
        self.maestro("vu")
        self.tick()
        self.assertEqual((self.cleared(), self.reset.step, self.tmux.typed), (0, "pending", []))
        self.assertIn("nouvelle note", self.reset.wait)
        self.tick()
        self.assertEqual((self.reset.step, len(self.sent)), ("handoff", 2))
        self.maestro_writes_note()
        self.tick()
        self.assertEqual(self.cleared(), 1)
        self.assertTrue(self.reset.last["ok"], self.reset.last)

    def test_consigne_absorbee_pas_user(self):
        self.user_msg("salut", age=300)
        self.maestro("bonjour", context=80_000, age=290)
        self.write(type="attachment", attachment={"type": "queued_command", "commandMode": "prompt",
                                                  "prompt": self.app.HANDOFF_TAG + " Message automatique"})
        snap = self.app.TRANSCRIPT.snapshot()
        self.assertLess(snap["last_human"], snap["handoff_at"])


class TestModele(Base):
    """Model on the Producer's card: read from the transcript, never a stale or a foreign one."""

    def shown(self, started=0):
        run = self.tmux.run
        self.app.STARTED_CACHE.update(at=0.0, started=0)
        self.app.subprocess.run = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, f"{started}\n".encode(), b"") \
            if "#{session_created}" in cmd else run(cmd, **kw)
        return self.app.producer_model(self.app.TRANSCRIPT.snapshot())

    def reply(self, model, age=0.0, **kw):
        self.write(type="assistant", timestamp=iso(age), message={"role": "assistant", "model": model, "content": [],
                                                                  "stop_reason": "end_turn"}, **kw)

    def test_derniere_reponse(self):
        self.assertIsNone(self.shown())
        self.reply("claude-opus-5-5", age=60)
        self.assertEqual(self.shown(), "claude-opus-5-5")
        self.reply("claude-opus-5-6", age=50)
        self.reply("<synthetic>", age=40)  # API error written by Claude Code
        self.reply("claude-haiku-5-5", age=30, isSidechain=True)
        self.assertEqual(self.shown(), "claude-opus-5-6")

    def test_commande_model(self):
        self.reply("claude-opus-5-5", age=60)
        out = "<local-command-stdout>Set model to %s</local-command-stdout>"
        for text, want in (("`Opus 5.6` for this session only", "claude-opus-5-6"),
                           ("\x1b[1mSonnet 5.6\x1b[22m", "claude-sonnet-5-6"), ("`claude-opus-5-5`", "claude-opus-5-5"),
                           ("`Default`", None)):  # unreadable: nothing shown until the next reply
            self.write(type="system", subtype="local_command", content=out % text)
            self.assertEqual(self.shown(), want, text)
        self.write(type="user", message={"role": "user", "content": out % "`claude-opus-5-6`"})  # older versions
        self.assertEqual(self.shown(), "claude-opus-5-6")
        self.user_msg("Set model to Haiku 5.5")  # an ordinary message changes nothing
        self.assertEqual(self.shown(), "claude-opus-5-6")

    def test_redemarrage(self):
        self.reply("claude-opus-5-5", age=60)
        self.assertEqual(self.shown(started=int(time.time()) - 3600), "claude-opus-5-5")
        self.assertIsNone(self.shown(started=int(time.time()) - 30))  # restarted since: unknown until a reply
        self.reply("claude-opus-5-6")
        self.assertEqual(self.shown(started=int(time.time()) - 30), "claude-opus-5-6")


if __name__ == "__main__":
    unittest.main()
