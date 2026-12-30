"""Claude Code menu left open on the Producer's screen (incident of 2026-12-13: `/mcp` left on a tool's page after a
Reconnect, Ctrl+b d detached tmux with the menu still open, the Producer received nothing): footer read by
dispatch/tmuxscreen.py, `menu` of /api/state, sending refused (NotSent), POST /api/menu/close = Escape until the menu
is gone, banner + "Close the menu" button of the desk (headless Chromium). maestro-events: tests/test_events.py.
app.py imported with fake paths (tests/test_nettoyage.py), tmux replaced by a simulation (subprocess.run).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_menu_ouvert"""
import json
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dispatch"))
import tmuxscreen  # noqa: E402
import test_nettoyage as tn  # noqa: E402  (load_app)
import test_layout as tl  # noqa: E402  (Chromium)
import test_reunions as tr  # noqa: E402  (test desk)

RULE = "─" * 60
# Screen captured on the homelab on 2026-12-13 (end shortened): page of a tool in /mcp
MCP_TOOL = "\n".join([
    "● Voici les étapes :", "  3. Tape /mcp puis Entrée, choisis dispatch, puis Reconnect.", "",
    "✻ Churned for 5s · done 15:37", "▔" * 60, "  list_projects", "  dispatch", "",
    "  Full name:  mcp__dispatch__list_projects", "", "  Description",
    "  Lists the registered machines (transport, host, shell) and the projects.", "", "  esc to go back", "", ""])
# Input area at rest; the conversation above quotes the same words
IDLE = "\n".join(["● Pour sortir du menu : esc to go back, puis Ctrl+b d.", "", RULE, "❯ ", RULE,
                  "  ? for shortcuts", ""])
WORKING = "\n".join(["● Je lance la tâche…", "", "✻ Thinking… (esc to interrupt)", RULE, "❯ ", RULE, ""])
PERMISSION = "\n".join(["● Bash(ls)", "", "Do you want to proceed?", "❯ 1. Yes", "  2. No",
                        "", "Esc to cancel · Tab to amend", ""])


class Ecran(unittest.TestCase):
    def test_menu_mcp(self):
        self.assertEqual(tmuxscreen.menu_hint(MCP_TOOL), "esc to go back")

    def test_couleurs_ansi(self):
        self.assertEqual(tmuxscreen.menu_hint(MCP_TOOL.replace("esc to go back", "\x1b[2mesc\x1b[0m to go back")),
                         "esc to go back")

    def test_dialogue_de_permission(self):
        self.assertEqual(tmuxscreen.menu_hint(PERMISSION), "Esc to cancel · Tab to amend")

    def test_saisie_au_repos_meme_si_la_conversation_cite_les_mots(self):
        self.assertIsNone(tmuxscreen.menu_hint(IDLE))

    def test_tour_en_cours(self):
        self.assertIsNone(tmuxscreen.menu_hint(WORKING))

    def test_ecran_vide(self):
        self.assertIsNone(tmuxscreen.menu_hint(""))


class FakeScreen:
    """subprocess.run of the tmux commands: capture-pane = current screen; Escape closes one level of menu."""

    def __init__(self, levels):
        self.levels, self.escapes, self.pasted, self.keys = levels, 0, [], []

    def run(self, cmd, **kw):
        args = cmd[3:] if cmd[:3] == ["tmux", "-L", "maestro"] else cmd
        if args[:1] == ["capture-pane"]:
            return subprocess.CompletedProcess(cmd, 0, (MCP_TOOL if self.levels else IDLE).encode(), b"")
        if args[:1] == ["send-keys"]:
            self.keys.append(args[-1])
        if args[:1] == ["send-keys"] and args[-1] == "Escape":
            self.escapes += 1
            self.levels = max(0, self.levels - 1)
        if args[:1] in (["load-buffer"], ["paste-buffer"]):
            self.pasted.append(args[0])
        return subprocess.CompletedProcess(cmd, 0, b"", b"")


class Bureau(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory(prefix="menu-test-")
        cls.tmp = Path(cls.tmpdir.name)
        (cls.tmp / "transcripts").mkdir()
        try:
            cls.app = tn.load_app(cls.tmp)
        except Exception as e:  # noqa: BLE001
            raise unittest.SkipTest(f"web/app.py non importable : {e}")

    @classmethod
    def tearDownClass(cls):
        cls.tmpdir.cleanup()

    def setUp(self):
        a = self.app
        self._orig = (a.subprocess.run, a.tmux_alive, a.time.sleep, a.EVENTS_LOCK)
        tn.put(a, tmux_alive=lambda: True, EVENTS_LOCK=self.tmp / "absent.lock")
        a.time.sleep = lambda s: None
        a.MENU_CACHE.update(at=0.0, hint=None)

    def tearDown(self):
        a = self.app
        a.subprocess.run, alive, a.time.sleep, lock = self._orig
        tn.put(a, tmux_alive=alive, EVENTS_LOCK=lock)

    def screen(self, levels):
        s = FakeScreen(levels)
        self.app.subprocess.run = s.run
        return s

    def test_fermer_le_menu_echap_jusqu_a_disparition(self):
        s = self.screen(2)  # page of a tool inside /mcp: two Escape
        self.assertIsNone(self.app.close_menu())
        self.assertEqual(s.escapes, 2)
        self.assertIsNone(self.app.pane_menu())

    def test_menu_qui_ne_se_ferme_pas(self):
        s = self.screen(99)
        self.assertEqual(self.app.close_menu(), "esc to go back")
        self.assertEqual(s.escapes, 6)

    def test_sans_menu_rien_n_est_envoye(self):
        s = self.screen(0)
        self.assertIsNone(self.app.close_menu())
        self.assertEqual(s.escapes, 0)

    def test_envoi_refuse_menu_ouvert(self):
        s = self.screen(1)
        with self.assertRaises(self.app.NotSent) as e:
            self.app.send_to_maestro("bonjour")
        self.assertIn("Fermer le menu", str(e.exception))
        self.assertEqual(s.pasted, [], "rien de collé dans le menu")

    def test_premier_message_d_une_installation(self):
        """The first message creates the transcript: nothing to compare with when it leaves, yet it is seen to arrive."""
        s, a = self.screen(0), self.app
        f = self.tmp / "transcripts" / "11111111-1111-1111-1111-111111111111.jsonl"
        self.addCleanup(f.unlink, missing_ok=True)
        self.assertIsNone(a.latest_transcript())
        run = s.run

        def enter(cmd, **kw):
            if cmd[-1] == "Enter":
                f.write_text(json.dumps({"type": "user", "message": {"role": "user", "content": "bonjour"}}) + "\n")
            return run(cmd, **kw)
        a.subprocess.run = enter
        a.send_to_maestro("bonjour")  # raised "did not take the message"
        self.assertEqual(s.keys.count("Enter"), 1)

    def test_clear_refuse_menu_ouvert(self):
        s = self.screen(1)  # session clean-up: /clear would be typed into the menu
        with self.assertRaises(RuntimeError) as e:
            self.app.clear_maestro()
        self.assertIn("Fermer le menu", str(e.exception))
        self.assertEqual(s.keys, [], "rien tapé dans le menu")

    def test_lecture_en_cache(self):
        s = self.screen(1)
        self.assertEqual(self.app.pane_menu(), "esc to go back")
        s.levels = 0
        self.assertEqual(self.app.pane_menu(), "esc to go back")  # read again at most every MENU_TTL s
        self.assertIsNone(self.app.pane_menu(fresh=True))


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Bandeau(unittest.TestCase):
    def setUp(self):
        self.w = tr.Web()
        self.prof = tempfile.TemporaryDirectory(prefix="menu-cdp-")
        self.b = tl.Cdp(self.prof.name)
        self.b.screen(1600, 1000)
        self.b.goto(self.w.base + "/")
        self.b.wait("typeof renderChat === 'function' && D !== null", 60)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def test_bandeau_et_bouton(self):
        b = self.b
        # No tmux on the test desk: the menu is simulated in D (the next reading of /api/state puts it back to null)
        b.js("poll = () => {}; 1")
        time.sleep(2.5)  # the poll already scheduled runs once more, then stops (setTimeout(poll) reads the new one)
        b.js("D.online = true; D.menu = 'esc to go back'; renderChat(true); 1")
        self.assertTrue(b.js("!!document.querySelector('#chat .b-menu [data-menu-close]')"))
        self.assertIn("esc to go back", b.js("document.querySelector('.b-menu').textContent"))
        self.assertIn("bloqué dans un menu", b.js("document.querySelector('.b-menu').textContent"))
        b.js("document.querySelector('[data-menu-close]').click(); 1")
        b.wait("!document.querySelector('.b-menu')", 15)  # server: no menu left → banner gone
        self.assertIsNone(b.js("D.menu"))


if __name__ == "__main__":
    unittest.main()
