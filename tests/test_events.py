"""maestro-events (dispatch/events.py) and SessionStart hook: outdated events removed before sending, atoms
`session start` and `absent <duration>`, interruptions never counted as the Director (frictions of 2026-12-06).
Run: python3 -m unittest discover tests (no dependency, no network nor tmux)."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import datetime as dt
import importlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="events-test-")
os.environ["DISPATCH_HOME"] = TMP.name + "/dispatch"
os.environ["MAESTRO_OPEN_LOOPS"] = TMP.name + "/open-loops.json"
os.environ["MAESTRO_EVENTS_BUREAU"] = ""
os.environ["MAESTRO_USER_ALIASES"] = "alice"  # persona alias accepted in conditions (setting user_aliases)
os.environ["MAESTRO_MODULES"] = "presence"  # "director at|on" conditions come from the presence module
os.environ["MAESTRO_TRANSCRIPTS"] = TMP.name + "/transcripts"
(Path(TMP.name) / "dispatch" / "tasks").mkdir(parents=True)
sys.path.insert(0, str(ROOT / "dispatch"))
for m in ("core", "open_loops", "events"):
    sys.modules.pop(m, None)
events = importlib.import_module("events")
LOOPS = Path(os.environ["MAESTRO_OPEN_LOOPS"])


def registry(*items):
    LOOPS.write_text(json.dumps({"items": list(items)}), encoding="utf-8")


def item(iid="x", status="todo", when="at 2020-01-01", **kw):
    return {"id": iid, "project": "p", "question": f"faire {iid}", "status": status, "when": when, **kw}


def iso(seconds_ago):
    return dt.datetime.fromtimestamp(time.time() - seconds_ago, dt.timezone.utc).isoformat()


class Base(unittest.TestCase):
    def setUp(self):
        self.sent = []
        events.LAST_LOOPS[:] = []
        events.bureau_presence = lambda: {}
        if events.LOG.exists():
            events.LOG.unlink()

    def send(self, text):
        self.sent.append(text)

    def logged(self, key):
        if not events.LOG.exists():
            return []
        return [json.loads(ln) for ln in events.LOG.read_text().splitlines() if key in json.loads(ln)]


class Stop(Base):
    """SIGTERM (docs/events.md#stop): the step in progress ends, the others wait for the next start."""

    def setUp(self):
        super().setUp()
        self.addCleanup(events.STOP.update, asked=False)

    def test_steps_left_out(self):
        ran, saved = [], []
        orig = events.quota_alerts
        self.addCleanup(setattr, events, "quota_alerts", orig)
        events.quota_alerts = lambda *a, **k: ran.append(1)
        registry(item("a", urgent=True))

        def send(text):
            events.ask_stop(None, None)
            self.sent.append(text)
        state = {}
        events.tick(state, send=send, save=lambda: saved.append(list(state["pending"])))
        self.assertEqual((len(self.sent), state["pending"], ran, saved), (1, [], [], [[]]))

    def test_nothing_sent_once_asked(self):
        events.ask_stop(None, None)
        registry(item("a", urgent=True))
        state = {}
        events.tick(state, send=self.send)
        self.assertEqual((self.sent, [e["id"] for e in state["pending"]]), ([], ["a"]))  # kept for the next start

    def test_saved_before_a_step_that_fails(self):
        registry(item("a", urgent=True))
        state, saved = {}, []
        orig = events.quota_alerts
        self.addCleanup(setattr, events, "quota_alerts", orig)

        def cut(*a, **k):
            raise KeyboardInterrupt
        events.quota_alerts = cut
        with self.assertRaises(KeyboardInterrupt):
            events.tick(state, send=self.send, save=lambda: saved.append(list(state["pending"])))
        self.assertEqual((len(self.sent), saved), (1, [[]]))

    def test_nap(self):
        events.ask_stop(None, None)
        t = time.monotonic()
        events.nap(60)
        self.assertLess(time.monotonic() - t, 2)


class Stale(Base):
    """Point 1: registry re-read right before sending (after grouping or waiting)."""

    def queue(self, *items):
        registry(*items)
        state, t0 = {}, time.time()
        new = events.tick(state, now=t0, send=self.send)
        self.assertEqual(len(new), len(items))
        self.assertEqual(self.sent, [])  # grouping: nothing before GATHER
        return state, t0

    def test_closed_not_sent(self):
        state, t0 = self.queue(item("a"), item("b"))
        registry(item("a", status="done"), item("b", status="dropped"))
        events.tick(state, now=t0 + events.GATHER + 1, send=self.send)
        self.assertEqual(self.sent, [])
        self.assertEqual(state["pending"], [])
        self.assertEqual(self.logged("dropped")[-1]["dropped"], ["a", "b"])

    def test_when_changed_not_sent(self):
        state, t0 = self.queue(item("a"))
        registry(item("a", when="at 2099-01-01"))
        events.tick(state, now=t0 + events.GATHER + 1, send=self.send)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.logged("dropped")[-1]["why"], ["when changé"])

    def test_removed_not_sent(self):
        state, t0 = self.queue(item("a"))
        registry()
        events.tick(state, now=t0 + events.GATHER + 1, send=self.send)
        self.assertEqual(self.sent, [])

    def test_only_live_ones_sent(self):
        state, t0 = self.queue(item("a"), item("b"))
        registry(item("a", status="done"), item("b"))
        events.tick(state, now=t0 + events.GATHER + 1, send=self.send)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("[b]", self.sent[0])
        self.assertNotIn("[a]", self.sent[0])

    def test_unchanged_sent(self):
        state, t0 = self.queue(item("a"))
        events.tick(state, now=t0 + events.GATHER + 1, send=self.send)
        self.assertEqual(len(self.sent), 1)

    def test_unreadable_registry_waits(self):
        state, t0 = self.queue(item("a"))
        LOOPS.write_text("{ en cours d'écriture", encoding="utf-8")
        events.tick(state, now=t0 + events.GATHER + 1, send=self.send)
        self.assertEqual(self.sent, [])
        self.assertEqual(len(state["pending"]), 1)  # kept, re-read at the next pass
        registry(item("a"))
        events.tick(state, now=t0 + events.GATHER + 20, send=self.send)
        self.assertEqual(len(self.sent), 1)

    def test_push_closed_not_sent(self):
        pushed = []
        registry(item("a", notify="push"))
        state, t0 = {}, time.time()
        orig = events.quiet_hour
        events.quiet_hour = lambda h, spec=None: True  # quiet hours: kept in the queue
        try:
            events.tick(state, now=t0, send=self.send, push=lambda m: (pushed.append(m), (1, []))[1])
        finally:
            events.quiet_hour = orig
        registry(item("a", notify="push", status="done"))
        events.quiet_hour = lambda h, spec=None: False
        try:
            events.tick(state, now=t0 + 60, send=self.send, push=lambda m: (pushed.append(m), (1, []))[1])
        finally:
            events.quiet_hour = orig
        self.assertEqual(pushed, [])
        self.assertEqual(state["push_pending"], [])


class LoopAtoms(Base):
    """`loop <id> closed|done|dropped`: an abandoned action never passes silently for a done one (2026-12-15)."""

    def w(self, *items):
        w = events.World({}, time.time())
        w.loops = list(items)
        return w

    def test_truth_table(self):
        cases = {"open": (False, False, False), "done": (True, True, False), "dropped": (True, False, True)}
        for st, want in cases.items():
            w = self.w({"id": "a", "status": st})
            got = tuple(events.evaluate(events.parse(f"loop a {verb}"), w)[0] for verb in ("closed", "done", "dropped"))
            self.assertEqual(got, want, st)
        self.assertIsNone(events.evaluate(events.parse("loop a done"), self.w())[0], "absent = inconnu")
        self.assertIn("abandonné", events.evaluate(events.parse("loop a closed"), self.w({"id": "a", "status": "dropped"}))[1])
        self.assertIn("a fait", events.evaluate(events.parse("loop a closed"), self.w({"id": "a", "status": "done"}))[1])
        with self.assertRaises(ValueError):
            events.parse("loop a finished")

    def test_done_fires_normally(self):
        registry(item("a", status="done", when=None), item("b", when="loop a closed", notify="push"))
        new = events.tick({}, now=time.time(), send=self.send)
        self.assertEqual([(e["kind"], e["notify"]) for e in new], [("fired", "push")])

    def test_closed_dropped_wakes_the_producer(self):
        registry(item("a", status="dropped", when=None), item("b", status="open", when="loop a closed", notify="push"))
        state, t0 = {}, time.time()
        new = events.tick(state, now=t0, send=self.send, push=lambda m: (1, []))
        self.assertEqual([(e["kind"], e["notify"]) for e in new], [("dropped", "both")], "réveil forcé malgré notify: push")
        self.assertTrue(state["subs"]["b"]["fired_at"], "consommée : pas de « condition remplie » ensuite")
        self.assertEqual(events.tick(state, now=t0 + 20, send=self.send), [])
        events.tick(state, now=t0 + events.GATHER + 1, send=self.send)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("[b] awaited action abandoned", self.sent[0])  # English: read by the Producer only
        self.assertIn("do not run the follow-up", self.sent[0])

    def test_done_never_met_still_wakes_once(self):
        registry(item("a", status="dropped", when=None), item("b", when={"all": ["loop a done", "hours 0-24"]}))
        state, t0 = {}, time.time()
        new = events.tick(state, now=t0, send=self.send)
        self.assertEqual([(e["kind"], e["notify"]) for e in new], [("dropped", "maestro")])
        self.assertIsNone(state["subs"]["b"]["fired_at"])
        self.assertEqual(events.tick(state, now=t0 + 15, send=self.send), [], "une seule fois")

    def test_dropped_atom_is_expected(self):
        registry(item("a", status="dropped", when=None), item("b", when="loop a dropped"))
        new = events.tick({}, now=time.time(), send=self.send)
        self.assertEqual([e["kind"] for e in new], ["fired"], "l'abandon attendu déclenche normalement")


class SessionStart(Base):
    """Point 2: `session start` never wakes via the observer; the hook presents it first."""

    def test_parse_and_never_fires(self):
        self.assertEqual(events.parse("session start")[0], "session")
        self.assertEqual(events.parse("Session  Start")[0], "session")
        registry(item("s", when="session start"))
        state, t0 = {}, time.time()
        self.assertEqual(events.tick(state, now=t0, send=self.send), [])
        events.tick(state, now=t0 + 3600, send=self.send)
        self.assertEqual(self.sent, [])
        self.assertIs(state["subs"]["s"]["value"], False)  # not "unreadable"

    def test_any_branch_still_fires(self):
        registry(item("s", when={"any": ["session start", "at 2020-01-01"]}))
        self.assertEqual(len(events.tick({}, now=time.time(), send=self.send)), 1)

    def hook(self, *items, source="resume"):
        d = Path(tempfile.mkdtemp(dir=TMP.name))
        (d / "open-loops.json").write_text(json.dumps({"items": list(items)}))
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(d), "HOME": str(d), "MAESTRO_DISPATCH_DIR": str(ROOT / "dispatch")}
        r = subprocess.run(["sh", str(ROOT / "maestro/.claude/hooks/open-loops.sh")], input=json.dumps({"source": source}),
                           capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_hook_first(self):
        out = self.hook(item("autre", status="open", when=None), item("s1", when="session start"),
                        item("s2", status="open", when={"all": ["session start", "hours 8-23"]}),
                        item("fini", status="done", when="session start"))
        lines = out.splitlines()
        k = next(n for n, ln in enumerate(lines) if ln.startswith("## TO DO NOW (2"))
        self.assertIn("[s1]", lines[k + 1])
        self.assertIn("[s2]", lines[k + 2])
        self.assertLess(k, out.index("[autre]"))
        self.assertLess(out.index("Active constraints"), out.index("TO DO NOW"))  # tests/test_reprise.py
        self.assertIn("Other registry items (1", out)
        self.assertNotIn("[fini]", out)

    def test_hook_without_session_items(self):
        out = self.hook(item("autre", status="open", when=None))
        self.assertNotIn("TO DO NOW", out)
        self.assertIn("Other registry items (1", out)
        self.assertIn("[autre] open", out)

    def test_hook_on_clear(self):
        out = self.hook(item("s1", when="session start"), source="clear")
        self.assertIn("## TO DO NOW (1", out)
        self.assertIn("Session cleaned", out)
        self.assertLess(out.index("Session cleaned"), out.index("TO DO NOW"))


class Absent(Base):
    """Point 3: `absent <duration>` from last_user of /api/presence; desk unreachable -> unknown."""

    def value(self, cond, presence):
        events.bureau_presence = lambda: presence
        return events.evaluate(events.parse(cond), events.World({}))[0]

    def test_parse(self):
        for c in ("absent 45m", "absent 2h", "absent 90s", "absent 1d", "absent 30 min"):
            self.assertEqual(events.parse(c)[0], "absent", c)
        with self.assertRaises(ValueError):
            events.parse("absent")

    def test_values(self):
        self.assertIs(self.value("absent 45m", {"last_user": iso(50 * 60)}), True)
        self.assertIs(self.value("absent 45m", {"last_user": iso(10 * 60)}), False)
        self.assertIsNone(self.value("absent 45m", {}))  # desk unreachable
        self.assertIsNone(self.value("absent 45m", {"typing_age": None, "last_user": None, "last_human": None}))
        # older desk (without last_user): last_human
        self.assertIs(self.value("absent 45m", {"last_human": iso(3 * 3600)}), True)

    def test_unknown_blocks_all(self):
        self.assertIsNone(self.value({"all": ["absent 45m", "hours 0-24"]}, {}))

    def test_one_fetch_per_pass(self):
        calls = []
        events.bureau_presence = lambda: (calls.append(1), {"last_user": iso(3600)})[1]
        w = events.World({})
        events.evaluate(events.parse({"all": ["absent 45m", "absent 30m"]}), w)
        self.assertEqual(len(calls), 1)


class UserWhere(Base):
    """`<user alias> at|on …` from `where` of /api/presence (web/lieu.py); unknown or old -> false."""

    STUDIO = {"last_user": None, "where": {"lieu": "studio", "machine": "pc-office", "appareil": "pc",
                                            "via": "tailscale", "age": 120}}
    PHONE = {"where": {"lieu": "maison", "machine": None, "appareil": "telephone", "via": "cloudflare", "age": 30}}

    def value(self, cond, presence):
        events.bureau_presence = lambda: presence
        return events.evaluate(events.parse(cond), events.World({}))[0]

    def test_parse(self):
        for c in ("alice at maison", "alice at studio", "alice at exterieur", "alice at extérieur", "Alice at home",
                  "alice on phone", "alice on pc", "alice on téléphone", "alice on pc-office", "alice at maison 2h"):
            self.assertEqual(events.parse(c)[0], "director", c)
        # alias without first name (2026-12-08): same atom, the old one stays valid
        for c in ("director at maison", "Director on phone", "director at studio 2h", "director on pc-office",
                  "directeur at maison", "Directeur on phone"):
            self.assertEqual(events.parse(c)[0], "director", c)
        for c in ("alice at plage", "alice at", "alice on", "director at plage", "directeur at plage"):
            with self.assertRaises(ValueError, msg=c):
                events.parse(c)

    def test_values(self):
        self.assertIs(self.value("alice at studio", self.STUDIO), True)
        self.assertIs(self.value("alice at maison", self.STUDIO), False)
        self.assertIs(self.value("director at studio", self.STUDIO), True)
        self.assertIs(self.value("director at maison", self.STUDIO), False)
        self.assertIs(self.value("directeur at studio", self.STUDIO), True)
        self.assertIs(self.value("director on pc", self.STUDIO), True)
        self.assertIs(self.value("alice on pc", self.STUDIO), True)
        self.assertIs(self.value("alice on phone", self.STUDIO), False)
        self.assertIs(self.value("alice on Pc-office", self.STUDIO), True)
        self.assertIs(self.value("alice on pc-home", self.STUDIO), False)
        self.assertIs(self.value("alice at maison", self.PHONE), True)
        self.assertIs(self.value("alice on téléphone", self.PHONE), True)
        self.assertIs(self.value({"all": ["alice at maison", "alice on phone"]}, self.PHONE), True)
        self.assertIs(self.value({"not": "alice at exterieur"}, self.PHONE), True)

    def test_inconnu_ou_ancien_faux(self):
        self.assertIs(self.value("alice at maison", {"last_user": None, "where": None}), False)
        old = {"where": {**self.PHONE["where"], "age": 45 * 60}}
        self.assertIs(self.value("alice at maison", old), False)  # default 30 min
        self.assertIs(self.value("alice at maison 1h", old), True)
        self.assertIsNone(self.value("alice at maison", {}))  # desk unreachable

    def test_reveil_a_la_maison(self):
        registry(item("relance", when="alice at maison", question="lancer la commande depuis la maison"))
        events.bureau_presence = lambda: self.STUDIO
        state, now = {}, time.time()
        self.assertEqual(events.tick(state, now=now, send=self.send), [])
        events.bureau_presence = lambda: self.PHONE
        new = events.tick(state, now=now + 15, send=self.send)
        self.assertEqual([e["id"] for e in new], ["relance"])
        self.assertIn("à la maison", new[0]["why"])
        events.tick(state, now=now + 15 + events.GATHER, send=self.send)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("[relance]", self.sent[0])


class NotUser(unittest.TestCase):
    """Interruptions, notifications and harness messages are not messages from the Director."""

    def entry(self, text, **kw):
        return {"type": "user", "message": {"role": "user", "content": text}, "timestamp": iso(60), **kw}

    def test_human_text(self):
        self.assertEqual(events._human_text(self.entry("salut")), "salut")
        for t in ("[Request interrupted by user]", "[Request interrupted by user for tool use]",
                  "[événement] Message automatique", "<task-notification>…", "[nettoyage de session] …",
                  "The user sent a new message while you were working: …"):
            self.assertIsNone(events._human_text(self.entry(t)), t)
        self.assertIsNone(events._human_text(self.entry("x", origin={"kind": "task-notification"})))

    def test_transcript_last_human_ignores_interrupt(self):
        p = Path(TMP.name) / "t.jsonl"
        old = self.entry("vrai message")
        old["timestamp"] = iso(3600)
        p.write_text("\n".join(json.dumps(e) for e in (old, self.entry("[Request interrupted by user]"))) + "\n")
        last = events.transcript_state(p)["last_human"]
        self.assertAlmostEqual(last, time.time() - 3600, delta=5)



class MenuOuvert(unittest.TestCase):
    """Claude Code menu left open on the Producer's screen (2026-12-13): no `[event]` pasted, reason given."""

    def test_maestro_free_refuse(self):
        orig = events.pane_state
        events.pane_state = lambda: {"alive": True, "working": False, "input": "", "menu": "esc to go back"}
        try:
            ok, why = events.maestro_free()
        finally:
            events.pane_state = orig
        self.assertFalse(ok)
        self.assertIn("menu", why)
        self.assertIn("esc to go back", why)


class OutsideText(unittest.TestCase):
    """The action of a blocked task is written by that task: in a frame for the Producer, plain on the phone."""

    def test_blocked_action_framed(self):
        why = events.i18n.t("evt.tache", "t1", events.i18n.t("evt.bloquee", "close the editor"))
        e = {"id": "x", "kind": "fired", "why": why, "question": "Look at t1", "project": "p"}
        self.assertIn(f"<external-text>{why}</external-text>", events.maestro_message([e]))
        self.assertNotIn("external-text", events.push_message([e])["body"])
        self.assertNotIn("external-text", events.maestro_message([{**e, "why": events.i18n.t("evt.tache", "t1", "done")}]))


if __name__ == "__main__":
    unittest.main()
