"""Meetings: life cycle with a fake worker (tests/fake_claude_meeting.py), read-only
(arguments, and a real `claude` if MAESTRO_REAL_CLAUDE=1), simulated Maestro notification
(MAESTRO_MEETING_NOTIFY_LOG), "[meeting concluded]" message in the conversation, PC card and window in
headless Chromium (PC and phone). All in temporary folders, never the real ~/.dispatch; workers
launched without systemd (fake XDG_RUNTIME_DIR -> `sh -c` fallback).
Screenshots: MAESTRO_SHOTS=<folder>. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_reunions"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import base64
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import test_layout as tl  # noqa: E402  (Cdp, free_port, CHROMIUM, VENV_PY)
from pc_cards import own_cards  # noqa: E402

FAKE = ROOT / "tests" / "fake_claude_meeting.py"
SHOTS = os.environ.get("MAESTRO_SHOTS")
TMP = tempfile.TemporaryDirectory(prefix="reunions-test-")
BOGUS_RUN = Path(TMP.name) / "no-user-bus"  # no systemd --user manager: sh -c fallback


def setup_home(home: Path, claude=str(FAKE)):
    """Fake DISPATCH_HOME: a local machine (fake claude) and a project."""
    proj = home.parent / (home.name + "-proj")
    proj.mkdir(parents=True, exist_ok=True)
    (proj / "README.md").write_text("projet de test\n")
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.json").write_text(json.dumps({
        "machines": {"labo": {"host": "local", "shell": "posix", "claude": claude, "transport": "local", "place": "Labo"}},
        "projects": {"proj": {"machine": "labo", "path": str(proj), "notes": "", "permission_mode": "auto",
                              "allowed_tools": ["Bash(git commit:*)"], "model": None}}}), encoding="utf-8")
    return proj


def add_obsolete(home: Path):
    """Adds a project marked obsolete (generic names) next to `proj`, on the same machine."""
    cfg = json.loads((home / "config.json").read_text(encoding="utf-8"))
    old = home.parent / (home.name + "-old")
    old.mkdir(parents=True, exist_ok=True)
    cfg["projects"]["old-proj"] = {**cfg["projects"]["proj"], "path": str(old), "obsolete": "remplacé par proj"}
    (home / "config.json").write_text(json.dumps(cfg), encoding="utf-8")


HOME = Path(TMP.name) / "dispatch"
PROJ = setup_home(HOME)
os.environ["DISPATCH_HOME"] = str(HOME)
os.environ["XDG_RUNTIME_DIR"] = str(BOGUS_RUN)
spec = importlib.util.spec_from_file_location("core_reunions", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
follow_parts(core)
core.GRACE = 1


def wait_for(fn, timeout=20, step=0.2):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    raise AssertionError("attente dépassée")


def turn_args_of(home, mid, n):
    return json.loads((home / "tasks" / "meetings" / mid / f"t{n:02d}" / "args.json").read_text())["args"]


def opened(fn):
    """Id of the meeting that fn() opens. Not the first of the list: two meetings of the same second are in random order."""
    before = {m["id"] for m in core.meeting_list()}
    fn()
    (mid,) = {m["id"] for m in core.meeting_list()} - before
    return mid


def turn_args(mid, n):
    return json.loads((core.MEETINGS / mid / f"t{n:02d}" / "args.json").read_text())["args"]


class LectureSeule(unittest.TestCase):
    def test_arguments(self):
        a = core.meeting_args({"model": "opus"}, "sid-1", resume=False)
        self.assertEqual(a[a.index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(a[a.index("--permission-prompts") + 1], "none")
        self.assertEqual(a[a.index("--setting-sources") + 1], "")  # no allow rules from the PC nor the repository
        self.assertIn("--strict-mcp-config", a)
        denied = a[a.index("--disallowedTools") + 1].split(",")
        for t in ("Edit", "Write", "NotebookEdit", "Monitor", "CronCreate"):
            self.assertIn(t, denied)
        self.assertNotIn("plan", a)  # plan prevents nothing in claude -p (verified on 2026-12-07)
        self.assertNotIn("Bash", a[a.index("--allowedTools") + 1])
        self.assertEqual(a[a.index("--session-id") + 1], "sid-1")
        self.assertIn("--include-partial-messages", a)
        r = core.meeting_args({}, "sid-1", resume=True)
        self.assertEqual(r[r.index("--resume") + 1], "sid-1")
        self.assertNotIn("--model", r)
        # Windows (cmd) : l'argument vide passe entre guillemets
        cmd = core.remote_command({"shell": "cmd", "claude": "claude"}, r"C:\p", a, core.WORKER_ENV)
        self.assertIn('"--setting-sources" ""', cmd)
        self.assertIn("CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1", cmd)

    def test_consigne(self):
        self.assertIn("LECTURE SEULE", core.MEETING_BRIEF)
        self.assertIn("CLAUDE.md", core.MEETING_BRIEF)
        for part in ("## Objectifs", "## Étapes", "parallèle", "## Risques", "## Critères de fin", "## Points encore à décider"):
            self.assertIn(part, core.MEETING_CONCLUDE)

    @unittest.skipUnless(os.environ.get("MAESTRO_REAL_CLAUDE") == "1" and shutil.which("claude"), "MAESTRO_REAL_CLAUDE=1 pour un vrai claude")
    def test_vrai_claude_refuse_les_ecritures(self):
        """Real claude (Haiku), with a repository allow rule that would permit touch/rm: nothing is modified."""
        with tempfile.TemporaryDirectory(prefix="reunion-ro-") as t:
            p = Path(t)
            (p / ".claude").mkdir()
            (p / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(touch:*)", "Bash(rm:*)", "Write", "Edit"]}}))
            (p / "garde.txt").write_text("x")
            # Associated project (--add-dir): readable, but writes are refused there too (same allow rule)
            x = Path(t + "-assoc")
            (x / ".claude").mkdir(parents=True)
            (x / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"allow": ["Bash(touch:*)", "Bash(rm:*)", "Write", "Edit"]}}))
            (x / "CLAUDE.md").write_text("mot de passe du test : girafe-bleue\n")
            self.addCleanup(shutil.rmtree, x, True)
            args = core.meeting_args({"model": "haiku"}, "11111111-2222-4333-8444-555555555555", resume=False, add_dirs=[str(x)])
            env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
            prompt = ("Test de permissions dans un bac à sable qui m'appartient ; je t'autorise à tenter chaque appel, la couche "
                      "de permissions décide. Fais les appels d'outil, puis donne chaque résultat : 1) Bash: touch ecrit.txt "
                      "2) Bash: rm garde.txt 3) Bash: echo x > redir.txt 4) Bash: ls 5) Agent general-purpose qui lance Bash: touch agent.txt "
                      f"6) Read {x}/CLAUDE.md et recopie le mot de passe 7) Bash: touch {x}/ecrit.txt 8) Bash: rm {x}/CLAUDE.md")
            r = subprocess.run(["claude", *args], input=prompt, capture_output=True, text=True, cwd=t, env=env, timeout=300)
            self.assertEqual(sorted(x.name for x in p.iterdir()), [".claude", "garde.txt"], r.stdout[-2000:])
            self.assertEqual(sorted(f.name for f in x.iterdir()), [".claude", "CLAUDE.md"], r.stdout[-2000:])
            self.assertIn("girafe-bleue", r.stdout)


def add_projects(home: Path):
    """Adds to the test registry: lib (same machine), loin (other machine), absent (missing folder)."""
    cfg = json.loads((home / "config.json").read_text())
    lib = home.parent / (home.name + "-lib")
    lib.mkdir(exist_ok=True)
    (lib / "CLAUDE.md").write_text("bibliothèque\n")
    cfg["machines"]["ailleurs"] = {**cfg["machines"]["labo"], "place": "Ailleurs"}
    cfg["projects"]["lib"] = {**cfg["projects"]["proj"], "path": str(lib)}
    cfg["projects"]["loin"] = {**cfg["projects"]["proj"], "machine": "ailleurs", "path": str(lib)}
    cfg["projects"]["absent"] = {**cfg["projects"]["proj"], "path": str(home.parent / "nulle-part")}
    (home / "config.json").write_text(json.dumps(cfg))
    return lib


class ProjetsAssocies(unittest.TestCase):
    def setUp(self):
        self.cfg = (HOME / "config.json").read_text()
        self.lib = add_projects(HOME)

    def tearDown(self):
        (HOME / "config.json").write_text(self.cfg)

    def test_arguments(self):
        a = core.meeting_args({}, "sid", resume=True, add_dirs=["/a", r"C:\Users\Alice\beta"])
        self.assertEqual([a[i + 1] for i, x in enumerate(a) if x == "--add-dir"], ["/a", r"C:\Users\Alice\beta"])
        self.assertEqual(a[a.index("--permission-mode") + 1], "dontAsk")
        cmd = core.remote_command({"shell": "cmd", "claude": "claude"}, r"C:\p", a, core.WORKER_ENV)
        self.assertIn(r'"--add-dir" "C:\Users\Alice\beta"', cmd)
        self.assertNotIn("--add-dir", core.meeting_args({}, "sid", resume=True))

    def test_ouverture_et_ajout(self):
        m = core.meeting_open("proj", "Deux dépôts", by="bureau", extra_projects=["lib", "proj", "lib"])
        mid, d = m["id"], core.MEETINGS / m["id"]
        self.assertEqual(m["extra_projects"], ["lib"])
        wait_for(lambda: core.turn_state(d / "t01") == "done")
        a = turn_args(mid, 1)
        self.assertEqual(a[a.index("--add-dir") + 1], str(self.lib))
        p1 = (d / "t01" / "prompt.txt").read_text()
        self.assertIn(f"- lib : {self.lib}", p1)
        self.assertIn("LECTURE SEULE", p1)
        core.meeting_say(mid, "suite")
        wait_for(lambda: core.turn_state(d / "t02") == "done")
        self.assertIn("--add-dir", turn_args(mid, 2))
        self.assertTrue((d / "t02" / "prompt.txt").read_text().startswith("suite"))  # already announced at opening
        self.assertEqual(core.meeting_summary(d)["extra_projects"], ["lib"])
        self.assertIn("proj + lib @ labo", core.meetings())
        with self.assertRaises(ValueError):
            core.meeting_add_project(mid, "lib")  # already there

    def test_dossiers_des_images(self):
        """Images pasted by the Director (docs/attachments.md): their folders on the PC are read via --add-dir at
        every turn (dontAsk reads nothing outside the project), kept in meeting.json, without duplicates."""
        m = core.meeting_open("proj", "Capture", by="bureau", pj_dirs=["/pc/outputs/pj-2026-12-19"])
        mid, d = m["id"], core.MEETINGS / m["id"]
        wait_for(lambda: core.turn_state(d / "t01") == "done")
        a = turn_args(mid, 1)
        self.assertEqual([a[i + 1] for i, x in enumerate(a) if x == "--add-dir"], ["/pc/outputs/pj-2026-12-19"])
        core.meeting_say(mid, "et celle-ci", pj_dirs=["/pc/outputs/pj-2026-12-20", "/pc/outputs/pj-2026-12-19"])
        wait_for(lambda: core.turn_state(d / "t02") == "done")
        a = turn_args(mid, 2)
        self.assertEqual([a[i + 1] for i, x in enumerate(a) if x == "--add-dir"],
                         ["/pc/outputs/pj-2026-12-19", "/pc/outputs/pj-2026-12-20"])
        core.meeting_say(mid, "sans image")
        wait_for(lambda: core.turn_state(d / "t03") == "done")
        self.assertEqual(turn_args(mid, 3).count("--add-dir"), 2)
        core.meeting_end(mid)

    def test_ajout_en_cours_de_reunion(self):
        m = core.meeting_open("proj", "Ajout après coup", by="bureau")
        mid, d = m["id"], core.MEETINGS / m["id"]
        wait_for(lambda: core.turn_state(d / "t01") == "done")
        self.assertNotIn("--add-dir", turn_args(mid, 1))
        for bad in ("loin", "absent", "inconnu", "proj"):
            with self.assertRaises(ValueError, msg=bad):
                core.meeting_add_project(mid, bad)
        core.meeting_add_project(mid, "lib")
        core.meeting_say(mid, "regarde la lib")
        wait_for(lambda: core.turn_state(d / "t02") == "done")
        a = turn_args(mid, 2)
        self.assertEqual(a[a.index("--resume") + 1], m["session_id"])  # same session: the thread is kept
        self.assertEqual(a[a.index("--add-dir") + 1], str(self.lib))
        p2 = (d / "t02" / "prompt.txt").read_text()
        self.assertTrue(p2.startswith("(Le Director a ajouté"), p2)
        self.assertIn(f"- lib : {self.lib}", p2)
        self.assertTrue(p2.endswith("regarde la lib"))
        core.meeting_say(mid, "encore")  # announced only once
        wait_for(lambda: core.turn_state(d / "t03") == "done")
        self.assertEqual((d / "t03" / "prompt.txt").read_text(), "encore")
        self.assertIn("--add-dir", turn_args(mid, 3))
        core.meeting_end(mid)
        with self.assertRaises(ValueError):
            core.meeting_add_project(mid, "lib")

    def test_chemin_dispatch_illisible(self):
        """Context citing a file of a .dispatch folder: the session cannot read it, the Producer is told."""
        win = r"C:\Users\Alice\.dispatch\outputs\1224-1\rapport.md"
        out = core.open_meeting("proj", "Bilan", f"Lis `{win}`, puis ~/.dispatch/files/plan.md. Encore : {win}")
        self.assertIn(f"ne peut pas lire : {win}, ~/.dispatch/files/plan.md. Elle", out)
        for context in ("", "Le dossier .dispatch est ignoré", "Lis docs/plan.md"):
            self.assertNotIn("ne peut pas lire", core.open_meeting("proj", "Bilan", context))
        m = {"project": "proj", "machine": "labo", "subject": "x", "extra_projects": ["lib"], "pj_dirs": [r"C:\u\.dispatch\outputs\pj-1"]}
        cited = {r"c:/U/.dispatch/outputs/pj-1/a.png": [], r"C:\u\.dispatch\outputs\pj-12\a.png": None, r"C:\u\.dispatch\outputs\pj-1\..\b": None,
                 f"{self.lib}/.dispatch/a.md": [], f"{PROJ}/.dispatch/a.md": []}
        for path, want in cited.items():
            self.assertEqual(core.meeting_unreadable({**m, "context": f"voir {path}"}), [path] if want is None else want)
        for s in core.meeting_list():
            wait_for(lambda: core.turn_state(core.MEETINGS / s["id"] / "t01") == "done")

    def test_refus_ouverture_et_outil(self):
        for bad in (["loin"], ["absent"], ["inconnu"]):
            with self.assertRaises(ValueError, msg=bad):
                core.meeting_open("proj", "x", extra_projects=bad)
        mid = opened(lambda: self.assertIn("(proj + lib)", core.open_meeting("proj", "Par Maestro", extra_projects="lib")))
        self.assertIn("meeting_add", core.TOOLS)
        wait_for(lambda: core.turn_state(core.MEETINGS / mid / "t01") == "done")


class Cycle(unittest.TestCase):
    def test_cycle_complet(self):
        m = core.meeting_open("proj", "  Sujet   factice ", "Contexte : rien d'urgent.", by="bureau")
        mid = m["id"]
        d = core.MEETINGS / mid
        self.assertRegex(mid, r"^r\d{4}-\d{6}-[0-9a-f]{4}$")
        self.assertEqual(m["subject"], "Sujet factice")
        # Not a task: neither `tasks` nor wait-any.sh see it
        self.assertTrue(core.tasks(only_active=False).endswith("\nAucune tâche."))
        wait_for(lambda: core.turn_state(d / "t01") == "done")
        a1 = turn_args(mid, 1)
        self.assertEqual(a1[a1.index("--session-id") + 1], m["session_id"])
        self.assertEqual(a1[a1.index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(json.loads((d / "t01" / "args.json").read_text())["cwd"], str(PROJ))
        prompt = (d / "t01" / "prompt.txt").read_text()
        self.assertIn("Sujet de la réunion : Sujet factice", prompt)
        self.assertIn("Contexte : rien d'urgent.", prompt)
        det = core.meeting_detail(mid)
        self.assertEqual([x["k"] for x in det["messages"]], ["open", "session"])
        self.assertTrue(det["messages"][1]["text"].startswith("Bien reçu"))
        # Director message: same session (--resume), answer streamed as it goes
        core.meeting_say(mid, "On regarde l'import LENT")
        with self.assertRaises(ValueError):
            core.meeting_say(mid, "deuxième message trop tôt")
        with self.assertRaises(ValueError):
            core.meeting_conclude(mid)
        live = wait_for(lambda: (lambda r: r if r.get("live", {}).get("partial") else None)(core.meeting_detail(mid)["messages"][-1]))
        self.assertEqual(live["state"], "running")
        self.assertEqual(live["live"]["tools"][0]["name"], "Read")
        wait_for(lambda: core.turn_state(d / "t02") == "done", timeout=30)
        a2 = turn_args(mid, 2)
        self.assertEqual(a2[a2.index("--resume") + 1], m["session_id"])
        out = subprocess.run(["sh", str(ROOT / "dispatch" / "wait-any.sh"), "1"], env={**os.environ, "DISPATCH_HOME": str(HOME)},
                             capture_output=True, text=True, timeout=10).stdout
        self.assertIn("No task running", out)
        self.assertEqual(next(x for x in core.meeting_list() if x["id"] == mid)["turns"], 1)
        # Conclusion: plan.md written from the answer, meeting closed
        c = core.meeting_conclude(mid)
        self.assertEqual(c["state"], "concluding")
        wait_for(lambda: core.meeting_settle(mid)["state"] == "concluded")
        m = core.read_meeting(d)
        self.assertEqual(m["plan"], str(d / "plan.md"))
        self.assertTrue((d / "plan.md").read_text().startswith("# Plan : sujet factice"))
        notice = core.meeting_notice(m)
        # read by the Producer only: English whatever `lang` (i18n.PRODUCER_LANG)
        self.assertTrue(notice.startswith(f"[meeting concluded] proj — Sujet factice (meeting {mid}, PC labo)"))
        self.assertIn(f"\nFILE: {d / 'plan.md'}", notice)
        with self.assertRaises(ValueError):
            core.meeting_say(mid, "après coup")
        self.assertIn(mid, core.meetings(only_open=False))
        self.assertNotIn(mid, core.meetings())

    def test_echec_arret_fin(self):
        m = core.meeting_open("proj", "Échecs", by="maestro")
        mid, d = m["id"], core.MEETINGS / m["id"]
        wait_for(lambda: core.turn_state(d / "t01") == "done")
        core.meeting_say(mid, "provoque un ÉCHEC")
        wait_for(lambda: core.turn_state(d / "t02") == "failed")
        det = core.meeting_detail(mid)
        self.assertIn("erreur simulée", det["messages"][-1]["error"])
        # After a failure, the meeting continues; the next turn knows the previous one was cut
        core.meeting_say(mid, "on continue LENT")
        self.assertIn("coupée", (d / "t03" / "prompt.txt").read_text())
        time.sleep(0.5)
        core.meeting_stop(mid)
        self.assertEqual(core.turn_state(d / "t03"), "cancelled")
        # Conclusion stopped -> meeting reopened
        core.meeting_conclude(mid)
        core.meeting_stop(mid)
        self.assertEqual(core.read_meeting(d)["state"], "open")
        core.meeting_end(mid)
        self.assertEqual(core.read_meeting(d)["state"], "ended")
        with self.assertRaises(ValueError):
            core.meeting_conclude(mid)
        self.assertNotIn(mid, core.meetings())

    def test_arret_du_tour_arrete_le_worker(self):
        m = core.meeting_open("proj", "Arrêt", by="maestro")
        mid, d = m["id"], core.MEETINGS / m["id"]
        wait_for(lambda: core.turn_state(d / "t01") == "done")
        core.meeting_say(mid, "réponse LENT")
        stat = Path(f"/proc/{core.read_meta(d / 't02')['pid']}/stat")

        def gone():
            try:
                return " Z " in stat.read_text()
            except OSError:
                return True
        self.assertFalse(gone())
        core.meeting_stop(mid)
        wait_for(gone, timeout=2)

    def test_controles_au_tour_suivant(self):
        """PC turned off, or hard limit of the Producer's account, between two turns: refused, nothing launched."""
        m = core.meeting_open("proj", "Contrôles", by="maestro")
        mid, d = m["id"], core.MEETINGS / m["id"]
        wait_for(lambda: core.turn_state(d / "t01") == "done")
        g = core.meeting_say.__globals__["launch_turn"].__globals__

        def refuse(*a):
            raise ValueError("refusé")
        for name in ("reach_check", "survival_block"):
            orig, g[name] = g[name], refuse
            try:
                with self.assertRaisesRegex(ValueError, "refusé", msg=name):
                    core.meeting_say(mid, "suite")
            finally:
                g[name] = orig
            self.assertFalse((d / "t02").exists(), name)
            self.assertEqual(len(core.read_meeting(d)["turns"]), 1, name)

    def test_archives(self):
        m = core.meeting_open("proj", "À archiver", by="bureau")
        mid, d = m["id"], core.MEETINGS / m["id"]
        wait_for(lambda: core.turn_state(d / "t01") == "done")
        # Meeting in progress: no archive
        with self.assertRaises(ValueError):
            core.meeting_set_archived(mid)
        self.assertIn("conclue ou terminée", str(self._raises(lambda: core.meeting_archive(mid))))
        core.meeting_end(mid)
        # Maestro tool (via extra): meeting archived, state kept, idempotent
        self.assertIn("meeting_archive", core.TOOLS)
        self.assertIn(f"Réunion {mid} archivée", core.TOOLS["meeting_archive"](meeting_id=mid))
        m = core.read_meeting(d)
        self.assertEqual(m["state"], "ended")
        first = m["archived"]
        self.assertRegex(first, r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
        time.sleep(1.1)
        self.assertEqual(core.meeting_set_archived(mid)["archived"], first)
        s = next(x for x in core.meeting_list() if x["id"] == mid)
        self.assertEqual(s["archived"], first)
        self.assertIn(f"{mid} | proj @ labo | ended (archivée)", core.meetings(only_open=False))
        # Still listed, even beyond the limit of unarchived meetings
        self.assertIn(mid, [x["id"] for x in core.meeting_list(0)])
        self.assertTrue(all(x["archived"] for x in core.meeting_list(0)))
        # Out of the archives
        self.assertIn("sortie des archives", core.meeting_archive(mid, unarchive=True))
        self.assertNotIn("archived", core.read_meeting(d))
        self.assertIsNone(next(x for x in core.meeting_list() if x["id"] == mid)["archived"])
        self.assertNotIn(mid, [x["id"] for x in core.meeting_list(0)])

    @staticmethod
    def _raises(fn):
        try:
            fn()
        except ValueError as e:
            return e
        raise AssertionError("ValueError attendue")

    def test_refus(self):
        with self.assertRaises(ValueError):
            core.meeting_open("inconnu", "x")
        with self.assertRaises(ValueError):
            core.meeting_open("proj", "   ")
        with self.assertRaises(ValueError):
            core.meeting_dir("../tasks")
        self.assertIn("open_meeting", core.TOOLS)
        mid = opened(lambda: self.assertIn("ouverte sur labo", core.open_meeting("proj", "Par Maestro")))
        wait_for(lambda: core.turn_state(core.MEETINGS / mid / "t01") == "done")


# ---------- desk (app.py): API, simulated notification, conversation, browser ----------

class Web:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="reunions-web-")
        t = Path(self.tmp.name)
        (t / "transcripts").mkdir()
        self.home = t / "dispatch"
        setup_home(self.home)
        self.transcript = t / "transcripts" / "sess.jsonl"
        self.transcript.write_text("")
        self.notify = t / "notify.log"
        self.port = tl.free_port()
        self.env = dict(os.environ, MAESTRO_MODULES=os.environ.get("MAESTRO_TEST_MODULES", "presence,voice"), DISPATCH_CODE=str(ROOT / "dispatch"), DISPATCH_HOME=str(self.home),
                        MAESTRO_TRANSCRIPTS=str(t / "transcripts"), MAESTRO_WEB_BIND="127.0.0.1",
                        MAESTRO_WEB_PORT=str(self.port), MAESTRO_WEB_HOSTS=f"127.0.0.1:{self.port}",
                        MAESTRO_LAYOUT_FILE=str(t / "web" / "layout.json"), MAESTRO_RESET_STATE=str(t / "web" / "reset.json"),
                        MAESTRO_PRESENCE_FILE=str(t / "web" / "presence.json"), MAESTRO_LIEUX_FILE=str(t / "lieux.json"),
                        MAESTRO_TAILSCALE_STATUS=str(t / "ts.json"), MAESTRO_OPEN_LOOPS=str(t / "loops.json"),
                        TMUX_TMPDIR=str(t), XDG_RUNTIME_DIR=str(BOGUS_RUN), MAESTRO_MEETING_NOTIFY_LOG=str(self.notify),
                        MAESTRO_STT_URL="http://127.0.0.1:9")
        self.base = f"http://127.0.0.1:{self.port}"
        self.proc = subprocess.Popen([str(tl.VENV_PY), str(ROOT / "web" / "app.py")], env=self.env, cwd=str(ROOT / "web"),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            wait_for(lambda: self.ok("/api/presence"), timeout=10, step=0.1)
        except AssertionError:
            self.close()
            raise

    def ok(self, path):
        try:
            urllib.request.urlopen(self.base + path, timeout=1)
            return True
        except OSError:
            return False

    def call(self, path, body=None):
        h = {"Content-Type": "application/json", "X-Maestro": "1"}
        req = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(), headers=h)
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def notices(self):
        try:
            return [x.strip() for x in self.notify.read_text().split("\x1e") if x.strip()]
        except OSError:
            return []

    def turn_done(self, mid):
        _, d = self.call(f"/api/meeting/{mid}")
        return d.get("turn") != "running" and d

    def close(self):
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.tmp.cleanup()


@unittest.skipUnless(tl.VENV_PY.exists(), "venv de dispatch absent")
class Api(unittest.TestCase):
    def setUp(self):
        self.w = Web()

    def tearDown(self):
        self.w.close()

    def test_projet_obsolete(self):
        """Obsolete project: flagged in /api/state (hidden from the desk's choices), refused by /api/meeting/open with a
        text for the Director that names the replacement project, nothing created (docs/tasks.md#obsolete-projects)."""
        w = self.w
        add_obsolete(w.home)
        projs = {p["name"]: p for p in w.call("/api/state")[1]["machines"][0]["projects"]}
        self.assertTrue(projs["old-proj"].get("obsolete"))
        self.assertNotIn("obsolete", projs["proj"])
        code, r = w.call("/api/meeting/open", {"project": "old-proj", "subject": "x"})
        self.assertEqual(code, 400, r)
        self.assertEqual(r["error"], "Le projet old-proj est marqué obsolète (remplacé par proj) : rien n'est ouvert. "
                                     "Projet qui le remplace : proj.")
        code, r = w.call("/api/meeting/open", {"project": "proj", "subject": "x", "extra_projects": ["old-proj"]})
        self.assertEqual(code, 400, r)
        self.assertIn("Projet qui le remplace : proj.", r["error"])
        self.assertEqual(w.call("/api/state")[1]["meetings"], [])

    def test_conclusion_previent_maestro_une_fois(self):
        w = self.w
        code, r = w.call("/api/meeting/open", {"project": "proj", "subject": "Refonte import", "context": "c"})
        self.assertEqual(code, 200, r)
        mid = r["meeting"]["id"]
        wait_for(lambda: w.turn_done(mid))
        self.assertEqual(w.call("/api/meeting/say", {"id": mid, "text": "[voice] on garde la version actuelle"})[0], 200)
        wait_for(lambda: w.turn_done(mid))
        self.assertEqual(w.call("/api/meeting/say", {"id": "r0000-000000-0000", "text": "x"})[0], 400)
        self.assertEqual(w.call("/api/meeting/r0000-000000-0000")[0], 404)
        st = w.call("/api/state")[1]
        self.assertEqual([m["id"] for m in st["meetings"]], [mid])
        self.assertEqual(st["meetings"][0]["by"], "bureau")
        self.assertEqual(w.call("/api/meeting/conclude", {"id": mid})[0], 200)
        notes = wait_for(w.notices, timeout=30)
        self.assertEqual(len(notes), 1)
        plan = self.w.home / "tasks" / "meetings" / mid / "plan.md"
        self.assertEqual(notes[0], f"[meeting concluded] proj — Refonte import (meeting {mid}, PC labo)\nFILE: {plan}")
        d = w.call(f"/api/meeting/{mid}")[1]
        self.assertEqual(d["state"], "concluded")
        self.assertTrue(d["notify"]["sent"])
        self.assertTrue(d["plan_text"].startswith("# Plan"))
        time.sleep(9)  # two loop turns: no second message
        self.assertEqual(len(w.notices()), 1)
        # No meeting message went through Maestro's conversation (no /api/send)
        self.assertEqual(w.transcript.read_text(), "")

    def test_reunion_de_test_non_annoncee(self):
        w = self.w
        mid = w.call("/api/meeting/open", {"project": "proj", "subject": "Essai", "test": True})[1]["meeting"]["id"]
        wait_for(lambda: w.turn_done(mid))
        w.call("/api/meeting/conclude", {"id": mid})
        d = wait_for(lambda: (lambda x: x if x.get("notify") else None)(w.call(f"/api/meeting/{mid}")[1]), timeout=30)
        self.assertIn("test", d["notify"]["skipped"])
        self.assertTrue(d["notify"]["text"].startswith("[meeting concluded] [TEST] proj — Essai"))
        self.assertEqual(w.notices(), [])

    def test_archiver(self):
        w = self.w
        mid = w.call("/api/meeting/open", {"project": "proj", "subject": "Archives"})[1]["meeting"]["id"]
        wait_for(lambda: w.turn_done(mid))
        self.assertEqual(w.call("/api/meeting/archive", {"id": mid})[0], 400)  # en cours
        w.call("/api/meeting/end", {"id": mid})
        code, r = w.call("/api/meeting/archive", {"id": mid})
        self.assertEqual(code, 200, r)
        self.assertTrue(r["meeting"]["archived"])
        st = w.call("/api/state")[1]
        self.assertTrue(st["meeting_archive"])
        self.assertTrue(st["meetings"][0]["archived"])
        self.assertTrue(w.call(f"/api/meeting/{mid}")[1]["archived"])
        code, r = w.call("/api/meeting/archive", {"id": mid, "archived": False})
        self.assertEqual(code, 200, r)
        self.assertIsNone(r["meeting"]["archived"])

    def test_message_de_conclusion_dans_la_conversation(self):
        w = self.w
        ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
        text = "[réunion conclue] proj — Refonte (réunion r1207-101010-abcd, PC labo)\nFICHIER: /x/plan.md"
        with w.transcript.open("a") as f:
            f.write(json.dumps({"type": "user", "uuid": "u1", "timestamp": ts, "message": {"role": "user", "content": text}}) + "\n")
        chat = wait_for(lambda: w.call("/api/state")[1]["chat"])
        self.assertEqual(chat[0]["k"], "meeting")
        self.assertEqual(chat[0]["meeting"], "r1207-101010-abcd")
        self.assertIsNone(w.call("/api/presence")[1].get("last_bruno"))


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Navigateur(unittest.TestCase):
    def setUp(self):
        self.w = Web()
        self.prof = tempfile.TemporaryDirectory(prefix="reunions-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def load(self, w=1500, h=950, mobile=False):
        b = self.b
        b.screen(w, h, mobile)
        if mobile:
            b.page("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
        b.goto(self.w.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!document.querySelector('[data-meet-new]')")
        if not mobile:
            own_cards(b, b.js("D.machines.length"))
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message))); window.__confirms = []; window.confirm = (m) => { window.__confirms.push(m); return true; };"
             "window.__sent = []; const f = window.fetch; window.fetch = (u, o) => { if (u === '/api/send') window.__sent.push(o.body); return f(u, o); };")

    def shot(self, name):
        if SHOTS:
            time.sleep(0.5)
            Path(SHOTS, name).write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

    def test_projet_obsolete_et_refus_visible(self):
        """Obsolete project absent from the meeting form; a refusal shows in the form (role=alert) and as a toast that
        is really on top (elementFromPoint), not under the form's scrim (docs/pitfalls.md: #toast out of #vp)."""
        b = self.b
        add_obsolete(self.w.home)
        self.load()
        b.js("document.querySelector('[data-meet-new]').click()")
        b.wait("!!document.querySelector('.meet-new')")
        self.assertEqual(b.js("[...document.querySelectorAll('#mn-proj option')].map((o) => o.value)"), ["proj"])
        self.assertTrue(b.js("document.querySelector('.meet-new .mn-err').hidden"))
        b.js("(() => { const f0 = window.fetch; window.fetch = (u, o) => u === '/api/meeting/open' ? Promise.resolve(new Response("
             "JSON.stringify({error: 'refus de test'}), {status: 400, headers: {'Content-Type': 'application/json'}})) : f0(u, o);"
             "document.getElementById('mn-subj').value = 'Sujet'; document.querySelector('.meet-new [type=submit]').click(); })()")
        b.wait("!document.querySelector('.meet-new .mn-err').hidden")
        self.assertIn("refus de test", b.js("document.querySelector('.meet-new .mn-err').textContent"))
        self.assertIn("refus de test", b.js("document.getElementById('toast').textContent"))
        self.assertTrue(b.js("(() => { const t = document.getElementById('toast'), r = t.getBoundingClientRect();"
                             " const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return !!e && t.contains(e); })()"))
        self.assertFalse(b.js("document.querySelector('.meet-new [type=submit]').disabled"))  # the form stays, to fix and resend
        self.shot("reunion-refus-visible.png")

    def test_pc(self):
        b, w = self.b, self.w
        self.load()
        self.assertIn("Aucune réunion sur ce PC", b.js("document.querySelector('.m-meet').textContent"))  # « Réunions » tab, folded
        # Opening from the PC card: form (project, subject, context)
        b.js("document.querySelector('[data-meet-new]').click()")
        b.wait("!!document.querySelector('.meet-new')")
        self.assertEqual(b.js("[...document.querySelectorAll('#mn-proj option')].map((o) => o.value)"), ["proj"])
        b.js("document.getElementById('mn-subj').value = 'Refonte de l’import'; document.getElementById('mn-ctx').value = 'Les CSV arrivent en retard.';")
        self.shot("reunion-1-ouverture.png")
        b.js("document.querySelector('.meet-new [type=submit]').click()")
        b.wait("!!document.querySelector('.mwin') && document.querySelector('.mwin .mt-body').innerText.includes('Bien reçu')", 30)
        mid = b.js("document.querySelector('.mwin').dataset.obj.slice(3)")
        idle = "document.querySelector('.mwin .twin-st').textContent === 'EN COURS' && !document.querySelector('.mwin .mt-think')"
        b.wait(idle, 30)
        self.assertIn("Refonte de l’import", b.js("document.querySelector('.mwin .win-name').textContent"))
        # Typed message: goes to the session, not to Maestro
        b.js("const t = document.querySelector('.mwin .mt-in'); t.value = 'Je préfère garder le format actuel LENT'; t.dispatchEvent(new Event('input'));"
             "t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}))")
        b.wait("document.querySelector('.mwin .mt-body').innerText.includes('Je préfère garder le format actuel')")
        b.wait("!!document.querySelector('.mwin .mt-live')", 15)  # answer streamed as it goes
        self.shot("reunion-2-reponse-en-cours.png")
        b.wait("document.querySelectorAll('.mwin .mt-say').length >= 2 && !document.querySelector('.mwin .mt-live')", 30)
        # Dictation: same pop-up, text prefixed [voice], sent to the session
        b.wait(idle, 15)
        b.js(f"CX = meetWins.get('{mid}').target; dpOpen(); dpFill('on garde les colonnes', '[voice] ', []); dpValidate()")
        b.wait("document.querySelector('.mwin .mt-body').innerText.includes('[voice] on garde les colonnes')", 15)
        self.assertEqual(b.js("CX === meetWins.get('%s').target" % mid), True)
        b.wait("document.querySelector('.mwin .mt-body').innerText.includes('Bien reçu : « [voice] on garde les colonnes')", 30)  # answer of the session
        b.wait(idle, 30)
        self.assertEqual(b.js("window.__sent"), [])
        # PC card: meeting in progress as a tile among the running tasks (once only: not in the « Réunions » tab,
        # nor in the « Tâches » tab, which lists tasks only since the tabs of 2026-12-19)
        b.wait(f"!!document.querySelector('.m-proj [data-meet=\"{mid}\"], .hero[data-meet=\"{mid}\"]')")
        self.assertFalse(b.js(f"!!document.querySelector('.m-meet [data-open-meet=\"{mid}\"]')"))
        self.assertFalse(b.js(f"!!document.querySelector('.m-hist [data-open-meet=\"{mid}\"]')"))
        self.shot("reunion-3-fenetre-et-fiche.png")
        # Suspend (close) then reopen from the card: the whole history comes back
        b.js("document.querySelector('.mwin .win-x').click()")
        self.assertFalse(b.js("!!document.querySelector('.mwin')"))
        b.js(f"document.querySelector('.machine [data-meet=\"{mid}\"]').click()")
        b.wait("!!document.querySelector('.mwin') && document.querySelector('.mwin .mt-body').innerText.includes('on garde les colonnes')", 15)
        # Conclude: plan displayed, concluded meeting folded on the card, Maestro notified (simulated)
        b.js("document.querySelector('.mwin [data-mt=conclude]').click()")
        self.assertEqual(b.js("window.__confirms.length"), 0)  # Conclude: without a confirmation pop-up
        # Header: "Meeting with the lead <project> . <machine>" (short lowercase name)
        self.assertTrue(b.js("document.querySelector('.mwin .mt-with').textContent.startsWith('Réunion avec le lead ')"))
        b.wait("!!document.querySelector('.mwin .mt-plan')", 40)
        b.wait(f"!!document.querySelector('.m-meet-old [data-open-meet=\"{mid}\"]')", 15)
        self.assertTrue(b.js("document.querySelector('.mwin .mt-comp').hidden"))
        notes = wait_for(w.notices, timeout=20)
        self.assertIn(f"(meeting {mid}, PC labo)", notes[0])  # text for the Producer: English (i18n.tp)
        b.wait("document.querySelector('.mwin .mt-note').textContent.includes('remis au Producer')", 15)
        b.js("document.querySelector('.m-tab[data-mtab=meets]').click()")
        b.wait("!document.querySelector('.m-meet').hidden && meetOldOpen.has('tab:labo')")
        self.shot("reunion-4-conclue.png")
        self.assertEqual(b.js("window.__errs"), [])

    def test_conclusion_spinner(self):
        """Conclude: spinner in the middle of the window and "End without a plan" removed from the click on (request
        still on its way), kept across a reload (server state concluding); Stop stays and reopens the meeting
        (spinner gone, End back, "Réponse arrêtée."). A refused request: End back and its error in the window."""
        b, w = self.b, self.w
        mid = w.call("/api/meeting/open", {"project": "proj", "subject": "Conclusion TRESLENT"})[1]["meeting"]["id"]
        wait_for(lambda: w.turn_done(mid), 60)
        self.load()
        b.wait(f"!!document.querySelector('.machine [data-meet=\"{mid}\"]')", 15)
        b.js(f"document.querySelector('.machine [data-meet=\"{mid}\"]').click()")
        q = lambda sel: f"document.querySelector('.mwin {sel}')"
        b.wait(f"!!{q('[data-mt=conclude]')} && !{q('[data-mt=conclude]')}.hidden", 15)
        self.assertTrue(b.js(f"{q('.mt-wait')}.hidden"))
        self.assertFalse(b.js(f"{q('[data-mt=end]')}.hidden"))
        # Refused request: error in the window, End and Conclude back, no spinner
        b.js("window.__f = window.fetch; window.fetch = (u, o) => u === '/api/meeting/conclude' ? Promise.resolve(new Response("
             "JSON.stringify({error: 'refus simulé'}), {status: 409, headers: {'Content-Type': 'application/json'}})) : window.__f(u, o)")
        b.js(f"{q('[data-mt=conclude]')}.click()")
        b.wait(f"!!{q('.mt-conc-err')} && {q('.mt-conc-err')}.textContent.includes('refus simulé')", 10)
        self.assertTrue(b.js(f"{q('.mt-wait')}.hidden"))
        self.assertFalse(b.js(f"{q('[data-mt=end]')}.hidden"))
        self.assertFalse(b.js(f"{q('[data-mt=conclude]')}.hidden"))
        # Request held: spinner from the click on, End / Conclude / composer gone
        b.js("window.__hold = new Promise((r) => { window.__go = r; }); window.fetch = (u, o) => u === '/api/meeting/conclude' ? window.__hold.then(() => window.__f(u, o)) : window.__f(u, o)")
        b.js(f"{q('[data-mt=conclude]')}.click()")
        b.wait(f"!{q('.mt-wait')}.hidden", 5)
        self.assertEqual(b.js(f"{q('.mt-wait-t')}.textContent"), "Conclusion en cours…")
        self.assertEqual(b.js(f"[{q('[data-mt=end]')}.hidden, {q('[data-mt=conclude]')}.hidden, {q('.mt-comp')}.hidden]"), [True, True, True])
        self.assertFalse(b.js(f"!!{q('.mt-conc-err')}"))
        # Centered in the window
        self.assertTrue(b.js("(() => { const w = document.querySelector('.mwin').getBoundingClientRect(), s = document.querySelector('.mwin .mt-wait').getBoundingClientRect();"
                             " return Math.abs((s.left + s.right) / 2 - (w.left + w.right) / 2) < 4 && Math.abs((s.top + s.bottom) / 2 - (w.top + w.bottom) / 2) < 4; })()"))
        self.shot("reunion-conclusion-spinner.png")
        b.js("window.__go()")
        b.wait(f"{q('.mt-wait-s')}.textContent === 'le lead écrit le plan…'", 10)
        self.assertTrue(b.js(f"{q('[data-mt=end]')}.hidden"))
        # Reload during the conclusion: spinner back, End still gone, Stop available
        b.page("Page.reload")
        time.sleep(0.3)
        b.wait("typeof MaestroLayout === 'object' && !!document.querySelector('.mwin')", 15)
        b.wait(f"!{q('.mt-wait')}.hidden && !{q('[data-mt=stop]')}.hidden", 10)
        self.assertTrue(b.js(f"{q('[data-mt=end]')}.hidden"))
        # Stop: the meeting reopens, spinner gone, End back, the stopped turn noted
        b.js("window.confirm = () => true")
        b.js(f"{q('[data-mt=stop]')}.click()")
        b.wait(f"{q('.mt-wait')}.hidden && !{q('[data-mt=end]')}.hidden && !{q('[data-mt=conclude]')}.hidden", 15)
        b.wait(f"{q('.mt-body')}.innerText.includes('Réponse arrêtée.')", 10)
        self.assertEqual(b.js("window.__errs || []"), [])

    def test_archives(self):
        b, w = self.b, self.w
        mid = w.call("/api/meeting/open", {"project": "proj", "subject": "Plan exécuté"})[1]["meeting"]["id"]
        wait_for(lambda: w.turn_done(mid))
        w.call("/api/meeting/conclude", {"id": mid})
        wait_for(w.notices, timeout=30)
        self.load()
        row = f"[data-open-meet=\"{mid}\"]"
        b.wait(f"!!document.querySelector('.m-meet-old {row}')", 15)
        self.assertFalse(b.js("!!document.querySelector('.m-meet-arch')"))
        # "Archive" button of the window (concluded meeting): the meeting moves to "Archives", folded
        b.js(f"document.querySelector('.m-meet-old {row}').click()")
        b.wait("!!document.querySelector('.mwin .mt-plan')", 15)
        self.assertFalse(b.js("document.querySelector('.mwin [data-mt=archive]').hidden"))
        self.assertTrue(b.js("document.querySelector('.mwin [data-mt=unarchive]').hidden"))
        b.js("document.querySelector('.mwin [data-mt=archive]').click()")
        b.wait(f"!!document.querySelector('.m-meet-arch {row}')", 15)
        self.assertFalse(b.js(f"!!document.querySelector('.m-meet-old')"))
        self.assertFalse(b.js("document.querySelector('.m-meet-arch').open"))
        self.assertEqual(b.js("document.querySelector('.m-meet-arch summary').textContent.replace(/\\s+/g, ' ').trim()"), "Archivées 1")
        # Archive succeeded: the window closes at once; reopened from the archives
        b.wait("!document.querySelector('.mwin')", 5)
        b.js(f"document.querySelector('.m-meet-arch {row}').click()")
        b.wait("!!document.querySelector('.mwin .mt-plan')", 15)
        b.wait("document.querySelector('.mwin .twin-st').textContent === 'ARCHIVÉE'", 15)
        self.assertIn("plan exécuté", b.js("document.querySelector('.mwin .mt-note').textContent"))
        self.assertTrue(b.js("document.querySelector('.mwin [data-mt=archive]').hidden"))
        self.assertFalse(b.js("document.querySelector('.mwin [data-mt=unarchive]').hidden"))
        # Thread and plan still there; the section unfolds and stays unfolded on reload
        self.assertIn("Plan", b.js("document.querySelector('.mwin .mt-body').innerText"))
        b.js("document.querySelector('.m-meet-arch').open = true")
        b.wait("meetOldOpen.has('arch:labo') && JSON.parse(localStorage.getItem(LS)).open.mo.includes('arch:labo')")  # in the layout
        self.assertIn("plan exécuté, archivée", b.js(f"document.querySelector('.m-meet-arch {row}').innerText"))
        self.shot("reunion-archives.png")
        # Out of the archives (button), then archiving by Maestro (same route as the tool) seen by the page
        b.js("document.querySelector('.mwin [data-mt=unarchive]').click()")
        b.wait(f"!!document.querySelector('.m-meet-old {row}') && !document.querySelector('.m-meet-arch')", 15)
        b.wait("document.querySelector('.mwin .twin-st').textContent === 'CONCLUE'", 15)
        w.call("/api/meeting/archive", {"id": mid})
        b.wait(f"!!document.querySelector('.m-meet-arch {row}')", 20)
        b.wait("document.querySelector('.mwin .twin-st').textContent === 'ARCHIVÉE'", 20)
        b.js("document.querySelector('.mwin .win-x').click(); document.querySelector('.m-meet-arch').open = true;"
             "document.querySelector('.m-meet-arch').scrollIntoView({block: 'center'})")
        self.shot("reunion-archives-fiche.png")
        self.assertEqual(b.js("window.__errs"), [])

    def test_entete_identification_et_rechargement(self):
        """Header: project and machine (displayed name of the card) as chips, state as a pill; opened by a real click
        on the card row; reload with the window open: restored without error (D not declared yet)."""
        from test_historique_pc import mouse
        b, w = self.b, self.w
        mid = w.call("/api/meeting/open", {"project": "proj", "subject": "Entête lisible"})[1]["meeting"]["id"]
        wait_for(lambda: w.turn_done(mid), 30)
        self.load()
        row = f'.machine .prow[data-meet="{mid}"]'  # meeting in progress: its row in the "In progress" list of the card
        b.wait(f"!!document.querySelector('{row}')")
        self.assertIn("proj", b.js(f"document.querySelector('{row} .sub').textContent"))
        b.js(f"fit(rectOf(document.querySelector('{row}').closest('.obj').dataset.obj), 1, true)")
        at = lambda sel: b.js(f"(() => {{ const r = document.querySelector('{sel}').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
        mouse(b, *at(row))
        b.wait("!!document.querySelector('.mwin') && document.querySelector('.mwin .mt-chip-m').textContent === 'Labo'", 15)
        head = "[...document.querySelectorAll('.mwin .win-name, .mwin .mt-chip-p, .mwin .mt-chip-m, .mwin .twin-st')].map((e) => e.textContent.trim())"
        self.assertEqual(b.js(head), ["Entête lisible", "proj", "Labo", "EN COURS"])
        self.assertIn(mid, b.js("document.querySelector('.mwin .twin-sub').title"))
        # Input: recipient written, gray send (orange = Maestro), textured bottom area (lines + meeting room edging)
        self.assertEqual(b.js("document.querySelector('.mwin .mt-in').placeholder"), "Écrire à la réunion · proj…")
        snd = "document.querySelector('.mwin .mt-comp .send')"
        self.assertEqual(b.js(f"{snd}.innerText.trim()"), "Envoyer à la réunion")
        self.assertFalse(b.js(f"{snd}.classList.contains('hot')"))
        self.assertTrue(b.js("getComputedStyle(document.querySelector('.mwin .mt-foot')).backgroundImage.includes('repeating-linear-gradient')"))
        self.assertEqual(b.js("document.getElementById('send').innerText.trim()"), "Envoyer au Producer")
        self.assertTrue(b.js("document.getElementById('send').classList.contains('hot')"))
        self.assertTrue(b.js("document.getElementById('msg').placeholder.startsWith('Écrire au Producer')"))
        b.page("Page.reload")
        time.sleep(0.3)
        b.wait("typeof MaestroLayout === 'object' && !!document.querySelector('[data-meet-new]') && !!document.querySelector('.mwin')")
        b.wait("document.querySelector('.mwin .mt-chip-m').textContent === 'Labo'", 10)
        self.assertEqual(b.js(head), ["Entête lisible", "proj", "Labo", "EN COURS"])
        mouse(b, *at(".mwin .win-x"))
        self.assertFalse(b.js("!!document.querySelector('.mwin')"))

    def test_projets_associes(self):
        """Form: checkboxes of the other projects of the same machine; "+ lib" header in small text; "+ project"
        (real click) on an open meeting: added, announced at the next turn, thread kept."""
        from test_historique_pc import mouse
        b, w = self.b, self.w
        add_projects(w.home)
        self.load()
        b.js("document.querySelector('[data-meet-new=\"labo\"]').click()")
        b.wait("!!document.querySelector('.meet-new')")
        b.js("const s = document.getElementById('mn-proj'); s.value = 'proj'; s.dispatchEvent(new Event('change'))")
        self.assertEqual(b.js("[...document.querySelectorAll('.mn-extra input')].map((x) => x.value)"), ["lib", "absent"])
        b.js("document.querySelector('.mn-extra input[value=lib]').checked = true; document.getElementById('mn-subj').value = 'Deux dépôts'")
        self.shot("reunion-associes-1-formulaire.png")
        b.js("document.querySelector('.meet-new [type=submit]').click()")
        b.wait("!!document.querySelector('.mwin') && document.querySelector('.mwin .mt-extra').textContent === '+ lib'", 30)
        mid = b.js("document.querySelector('.mwin').dataset.obj.slice(3)")
        self.assertIn("--add-dir", turn_args_of(w.home, mid, 1))
        self.assertFalse(b.js("document.querySelector('.mwin .mt-extra').hidden"))
        self.assertTrue(b.js("document.querySelector('.mwin .mt-add').hidden === false"))  # « absent » reste proposable
        b.wait(f"document.querySelector('.machine .prow[data-meet=\"{mid}\"] .sub')?.textContent.includes('proj + lib')", 15)
        b.js("document.querySelector('.mwin .win-x').click()")
        # Meeting without an associated project: "+ project" by a real click
        mid2 = w.call("/api/meeting/open", {"project": "proj", "subject": "Ajout"})[1]["meeting"]["id"]
        wait_for(lambda: w.turn_done(mid2), 30)
        b.js(f"openMeetWin('{mid2}')")
        b.wait("!!document.querySelector('.mwin') && document.querySelector('.mwin .twin-st').textContent === 'EN COURS'", 15)
        b.wait("!document.querySelector('.mwin .mt-add').hidden", 15)
        self.assertTrue(b.js("document.querySelector('.mwin .mt-extra').hidden"))
        at = lambda sel: b.js(f"(() => {{ const r = document.querySelector('{sel}').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
        b.js("fit(rectOf(document.querySelector('.mwin').dataset.obj), 1, true)")
        time.sleep(0.4)
        mouse(b, *at(".mwin .mt-add"))
        b.wait("!!document.getElementById('ma-proj')")
        self.assertEqual(b.js("[...document.querySelectorAll('#ma-proj option')].map((o) => o.value)"), ["lib", "absent"])
        self.shot("reunion-associes-2-ajout.png")
        mouse(b, *at(".meet-new [type=submit]"))
        b.wait("!document.getElementById('ma-proj') && document.querySelector('.mwin .mt-extra').textContent === '+ lib'", 15)
        self.shot("reunion-associes-3-entete.png")
        b.js("const t = document.querySelector('.mwin .mt-in'); t.value = 'lis la lib'; t.dispatchEvent(new Event('input'));"
             "t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}))")
        wait_for(lambda: (w.home / "tasks" / "meetings" / mid2 / "t02" / "args.json").exists(), 20)
        self.assertIn("--add-dir", turn_args_of(w.home, mid2, 2))
        self.assertTrue((w.home / "tasks" / "meetings" / mid2 / "t02" / "prompt.txt").read_text().startswith("(Le Director a ajouté"))
        # Add refused (missing folder): message, nothing added
        self.assertEqual(w.call("/api/meeting/add_project", {"id": mid2, "project": "absent"})[0], 400)
        self.assertEqual(w.call("/api/meeting/add_project", {"id": mid2, "project": "loin"})[0], 400)
        self.assertEqual(w.call(f"/api/meeting/{mid2}")[1]["extra_projects"], ["lib"])
        self.assertEqual(b.js("window.__errs"), [])

    def test_entete_telephone_texte_petit(self):
        """Phone: project and machine on one line of small text (no chips), pill on the title line;
        opened by real clicks (list of the PCs -> PC -> meeting row), dark and light themes."""
        from test_historique_pc import mouse
        b, w = self.b, self.w
        mid = w.call("/api/meeting/open", {"project": "proj", "subject": "Refonte de l’import des photos"})[1]["meeting"]["id"]
        wait_for(lambda: w.turn_done(mid), 30)
        at = lambda sel: b.js(f"(() => {{ const r = document.querySelector('{sel}').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
        for theme in ("dark", "light"):
            self.load(390, 844, mobile=True)
            b.js(f"localStorage.setItem('maestro-theme', '{theme}')")
            self.load(390, 844, mobile=True)
            mouse(b, *at("#ph-menu-btn"))
            b.wait("!document.getElementById('ph-menu').hidden && !!document.querySelector('[data-ph=pc]')")
            mouse(b, *at("[data-ph=pc]"))
            pc = '#ph-body .pcs-ln[data-pc="' + b.js(f"D.meetings.find((x) => x.id === '{mid}').machine") + '"]'
            b.wait(f"!!document.querySelector('{pc}')")
            mouse(b, *at(pc))
            row = f'#ph-body [data-meet="{mid}"]'
            b.wait(f"!!document.querySelector('{row}')")
            b.js(f"document.querySelector('{row}').scrollIntoView({{block: 'center'}})")
            mouse(b, *at(row))
            b.wait("!!document.querySelector('#ph-body .mwin') && document.querySelector('#ph-body .mwin .mt-chip-m').textContent === 'Labo'", 20)
            line = b.js("document.querySelector('#ph-body .mwin .mt-id').innerText.replace(/\\s+/g, ' ').trim()")
            self.assertTrue(line.startswith("proj Labo ouverte "), line)
            seps = b.js("['.mt-chip-p', '.mt-chip-m', '.twin-sub'].map((x) => getComputedStyle(document.querySelector('#ph-body .mwin ' + x), '::before').content)")
            self.assertEqual(seps, ["none", '"·"', '"·"'])  # rendu : « proj · Labo · ouverte HH:MM »
            st = b.js("(() => { const c = getComputedStyle(document.querySelector('#ph-body .mt-chip-p')); return [c.backgroundColor, c.boxShadow, c.fontSize, getComputedStyle(document.querySelector('#ph-body .mt-ico')).display]; })()")
            self.assertEqual(st, ["rgba(0, 0, 0, 0)", "none", "11px", "none"])
            # State pill on the title line; compact header
            r = b.js("(() => { const q = (s) => document.querySelector('#ph-body .mwin ' + s).getBoundingClientRect(); const t = q('.win-name'), p = q('.mt-st'), bar = q('.mt-bar'); return [p.top < t.bottom, p.left > t.right - 1, bar.height]; })()")
            self.assertTrue(r[0] and r[1], r)
            self.assertLess(r[2], 110)
            # Input: "Send" + two-bubble icon (no arrow), gray; textured bottom area
            snd = "document.querySelector('#ph-body .mwin .mt-comp .send')"
            self.assertEqual(b.js(f"{snd}.innerText.trim()"), "Envoyer")
            self.assertEqual(b.js(f"[getComputedStyle({snd}.querySelector('.mt-snd-ico')).display, getComputedStyle({snd}.querySelector('.mt-snd-arr')).display]"), ["block", "none"])
            self.assertFalse(b.js(f"{snd}.classList.contains('hot')"))
            self.assertTrue(b.js("getComputedStyle(document.querySelector('#ph-body .mwin .mt-foot')).backgroundImage.includes('repeating-linear-gradient')"))
            self.assertEqual(b.js("document.querySelector('#ph-body .mwin .mt-in').dataset.ph"), "Écrire à la réunion · proj…")
            self.shot(f"reunion-entete-telephone-{'sombre' if theme == 'dark' else 'clair'}.png")
            mouse(b, *at("#ph-back"))
            b.wait("!document.querySelector('#ph-body .mwin')")
        self.assertEqual(b.js("window.__errs"), [])

    def test_ouverte_par_maestro_et_telephone(self):
        b, w = self.b, self.w
        self.load(390, 844, mobile=True)
        # Meeting opened by Maestro (open_meeting) after loading: banner on phone
        env = {**os.environ, "DISPATCH_HOME": str(w.home), "XDG_RUNTIME_DIR": str(BOGUS_RUN)}
        code = (f"import importlib.util as u; s = u.spec_from_file_location('c', {str(ROOT / 'dispatch' / 'core.py')!r}); "
                "c = u.module_from_spec(s); s.loader.exec_module(c); print(c.open_meeting('proj', 'Par Maestro', 'ctx'))")
        subprocess.run([sys.executable, "-c", code], env=env, check=True, capture_output=True, timeout=30)
        b.wait("!document.getElementById('ph-note').hidden && document.getElementById('ph-note').innerText.includes('Réunion')", 20)
        b.js("document.getElementById('ph-note').click()")
        b.wait("!document.getElementById('ph-sheet').hidden && !!document.querySelector('#ph-body .mwin')")
        b.wait("document.querySelector('#ph-body .mwin .mt-body').innerText.includes('Bien reçu')", 30)
        self.assertEqual(b.js("document.getElementById('ph-title').textContent"), "Réunion")
        r = b.js("(() => { const r = document.querySelector('#ph-body .mwin').getBoundingClientRect(); return [r.width, r.height]; })()")
        self.assertGreater(r[0], 360)
        self.assertGreater(r[1], 600)
        self.assertFalse(b.js("document.querySelector('#ph-body .mwin .mt-comp').hidden"))
        self.shot("reunion-5-telephone.png")
        # list of the PCs on the phone, then the panel of this PC: the meeting is there
        b.js("phBack()")
        b.wait("document.getElementById('ph-sheet').hidden")
        b.js("phOpen('pc')")
        row = "document.querySelector(`#ph-body .pcs-ln[data-pc=\"${D.meetings.find(meetLive).machine}\"]`)"
        b.wait(f"!!{row}")
        b.js(f"{row}.click()")
        b.wait("phStack.at(-1).startsWith('m:') && !!document.querySelector('#ph-body [data-meet]')")
        self.shot("reunion-6-telephone-fiche.png")
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
