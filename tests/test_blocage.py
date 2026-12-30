"""Blocked task (docs/tasks.md): worker lines ATTENTE: / REPRISE: read in out.json (blocked_of), `blocked` status
of `tasks`, atom `task <id> blocked` and Web Push of maestro-events, worker instruction; desk PC card
(slate line at the top, "À TOI", "C'est fait" which lifts the block) in the host's headless Chromium.
Run: python3 -m unittest tests.test_blocage (screenshots: MAESTRO_SHOTS=<folder>)."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import base64
import importlib
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="blocage-test-")
os.environ["DISPATCH_HOME"] = TMP.name + "/dispatch"
os.environ["MAESTRO_OPEN_LOOPS"] = TMP.name + "/open-loops.json"
os.environ["MAESTRO_EVENTS_BUREAU"] = ""
os.environ["MAESTRO_TRANSCRIPTS"] = TMP.name + "/transcripts"
(Path(TMP.name) / "dispatch" / "tasks").mkdir(parents=True)
sys.path.insert(0, str(ROOT / "dispatch"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
for m in ("core", "open_loops", "events"):
    sys.modules.pop(m, None)
core = importlib.import_module("core")
events = importlib.import_module("events")
SHOTS = os.environ.get("MAESTRO_SHOTS")


def text_ev(text):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def tool_ev(cmd):
    return {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": cmd}}]}}


def new_task(home, n, *evs, project="alpha", machine="pc", title="Corriger le saut du poisson", age=600):
    tid = f"1210-{200000 + n:06d}-{n:04x}"
    d = home / "tasks" / tid
    d.mkdir(parents=True)
    started = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - age))
    (d / "meta.json").write_text(json.dumps({"task_id": tid, "project": project, "machine": machine, "started": started,
                                             "session_id": f"s{n}", "title": title, "prompt_preview": title}), encoding="utf-8")
    add(d, *evs)
    return d


def add(d, *evs):
    with (d / "out.json").open("a", encoding="utf-8") as f:
        for e in evs:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")


HOME = Path(os.environ["DISPATCH_HOME"])
N = iter(range(1, 1000))


class Detection(unittest.TestCase):
    def task(self, *evs):
        return new_task(HOME, next(N), *evs)

    def test_attente_puis_reprise(self):
        d = self.task(text_ev("Je lance le build."), text_ev("Unity est en mode Play.\n\nATTENTE: Quitte le mode Play d'Unity"))
        b = core.blocked_of(d)
        self.assertEqual(b["action"], "Quitte le mode Play d'Unity")
        since = b["since"]
        # the worker waits (commands, same line repeated): same block, same start time
        add(d, tool_ev("sleep 30; unity command editor_status"), text_ev("**ATTENTE:** `Quitte le mode Play d'Unity`"))
        self.assertEqual(core.blocked_of(d)["since"], since)
        self.assertTrue((d / "blocked.json").exists(), "état en cache (lecture incrémentale)")
        add(d, text_ev("REPRISE: l'éditeur est sorti du mode Play"))
        self.assertIsNone(core.blocked_of(d))

    def test_levee_par_result_et_par_fin(self):
        d = self.task(text_ev("ATTENTE: Branche la manette"))
        self.assertIsNotNone(core.blocked_of(d))
        add(d, {"type": "result", "result": "Fait.", "is_error": False})
        self.assertIsNone(core.blocked_of(d))
        d2 = self.task(text_ev("ATTENTE: Branche la manette"))
        (d2 / "exit").write_text("0")
        self.assertIsNone(core.blocked_of(d2), "tâche finie : plus bloquée")

    def test_ignores(self):
        # code block, incomplete line, marker inside a command, mention in the middle of a sentence
        d = self.task(text_ev("Exemple :\n```\nATTENTE: rien\n```\nLa règle « ATTENTE: » est connue."),
                      tool_ev("echo 'ATTENTE: faux'"))
        self.assertIsNone(core.blocked_of(d))
        with (d / "out.json").open("a", encoding="utf-8") as f:
            f.write(json.dumps(text_ev("ATTENTE: Ferme Rider")))  # no line break: still being written
        self.assertIsNone(core.blocked_of(d))
        with (d / "out.json").open("a", encoding="utf-8") as f:
            f.write("\n")
        self.assertEqual(core.blocked_of(d)["action"], "Ferme Rider")

    def test_cest_fait(self):
        d = self.task(text_ev("ATTENTE: Ferme l'éditeur"))
        b = core.blocked_of(d)
        with (d / "slips.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"id": "a", "at": b["since"] - 50, "by": "le Director (bureau)", "text": "[c'est fait] ancien"}) + "\n")
        self.assertIsNotNone(core.blocked_of(d), "message d'avant le blocage : sans effet")
        with (d / "slips.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"id": "b", "at": time.time() + 1, "by": "le Director (bureau)", "text": "[C'est fait] Le Director a fait l'action"}) + "\n")
        self.assertIsNone(core.blocked_of(d))

    def test_tasks_et_task_result(self):
        d = self.task(text_ev("ATTENTE: Quitte le mode Play d'Unity"))
        out = core.tasks(project="alpha")
        line = next(x for x in out.splitlines() if d.name in x)
        self.assertIn("| blocked [attend le Director depuis 0 min : <external-text>Quitte le mode Play d'Unity</external-text>", line)
        self.assertIn("BLOQUÉE", core.task_result(d.name))
        self.assertEqual(core.state_of(d), "running", "état interne inchangé (quota, glisser, annuler)")

    def test_consigne(self):
        self.assertIn("ATTENTE:", core.WORKER_BRIEF)
        self.assertIn("REPRISE:", core.WORKER_BRIEF)
        self.assertIn(core.DONE_TAG, core.WORKER_BRIEF)
        self.assertIn("mode Play", core.unity_rule("C:\\p", "t", False))

    def test_lanceur_appli(self):
        """Frictions L8: a worker could not open an application on the user's screen (`schtasks /it` refused by
        the permission check). Windows workers get the one allowed command, spelled like its permission rule."""
        for shell in ("cmd", "powershell"):
            rule = core.app_launch_rule({"transport": "ssh", "shell": shell})
            self.assertIn("powershell -NoProfile -ExecutionPolicy Bypass -File "
                          "C:/Users/<account>/Tools/app-launch/app-launch.ps1 <chemin du .exe ou du .lnk>", rule)
            self.assertIn("jamais `schtasks`", rule)
            self.assertIn("aucun argument", rule)
            self.assertIn("avec l'outil Bash", rule)
            self.assertIn("à la place de <account>", rule)
        self.assertEqual(core.app_launch_rule({"transport": "ssh", "shell": "posix"}), "")
        self.assertEqual(core.app_launch_rule({"transport": "ssh"}), "")
        self.assertEqual(core.app_launch_rule({"transport": "local", "shell": "cmd"}), "")
        en = (ROOT / "prompts" / "worker" / "en.md").read_text(encoding="utf-8")
        self.assertIn("<!-- slot: app_launch_rule -->", en)
        self.assertIn("never `schtasks`", en)


class Evenements(unittest.TestCase):
    def test_atome_et_push(self):
        d = new_task(HOME, next(N), text_ev("ATTENTE: Débranche le casque"))
        tid = d.name
        events.parse(f"task {tid} blocked")
        w = events.World({}, time.time())
        self.assertEqual(events.evaluate(events.parse(f"task {tid} blocked"), w)[0], True)
        self.assertEqual(events.evaluate(events.parse(f"task {tid} ended"), events.World({}, time.time()))[0], False)
        sent = []
        push = lambda msg: (sent.append(msg), (1, []))[1]  # noqa: E731
        state = {}
        noon = time.mktime(time.strptime("2026-12-10 14:00", "%Y-%m-%d %H:%M"))
        since = core.blocked_of(d)["since"]
        self.assertEqual(events.blocked_pass(state, since + 10, push), [], "pas avant BLOCK_PUSH_AFTER")
        late = max(since + events.BLOCK_PUSH_AFTER + 1, noon)
        if events.quiet_hour(time.localtime(late).tm_hour):
            late = noon + 86400 * ((late - noon) // 86400 + 1)  # 2 pm, outside quiet hours
        self.assertIn(tid, events.blocked_pass(state, late, push))  # (blocked tasks of the other tests too)
        mine = [m for m in sent if m["tag"] == f"blk-{tid}"]
        self.assertEqual(len(mine), 1)
        self.assertIn("Débranche le casque", mine[0]["body"])
        n = len(sent)
        self.assertEqual(events.blocked_pass(state, late + 30, push), [], "une seule notification par blocage")
        self.assertEqual(len(sent), n)
        add(d, text_ev("REPRISE: casque débranché"))
        self.assertEqual(events.evaluate(events.parse(f"task {tid} blocked"), events.World({}, time.time()))[0], False)

    def test_heures_calmes(self):
        d = new_task(HOME, next(N), text_ev("ATTENTE: Allume l'écran"))
        since = core.blocked_of(d)["since"]
        night = time.mktime(time.strptime("2026-12-11 03:00", "%Y-%m-%d %H:%M"))
        while night < since + 3600:
            night += 86400
        sent = []
        self.assertTrue(events.quiet_hour(3))
        self.assertEqual(events.blocked_pass({}, night, lambda m: (sent.append(m), (1, []))[1]), [])
        self.assertEqual(sent, [])


try:
    import test_layout as tl
    from pc_cards import own_cards  # noqa: E402
    import test_decisions as td
except Exception:  # noqa: BLE001
    tl = td = None


@unittest.skipUnless(tl and tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class FichePc(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        home = self.s.home
        (home / "tasks").mkdir(parents=True)
        mach = {"host": "local", "shell": "posix", "claude": "true", "transport": "local", "place": "Work"}
        (home / "config.json").write_text(json.dumps({"machines": {"pc-gpu": mach}, "projects": {
            n: {"machine": "pc-gpu", "path": str(home), "notes": ""} for n in ("alpha-4090", "gamma-4090", "outils-4090")}}), encoding="utf-8")
        now = time.time()
        q = {"at": now - 60, "five_hour": {"used": 0.37, "resets": now + 3600}, "seven_day": {"used": 0.16, "resets": now + 3 * 86400}}
        (home / "health.json").write_text(json.dumps({"checked": "2026-12-10", "machines": {"pc-gpu": {"state": "ok", "quota": q}}}), encoding="utf-8")
        G = 2 ** 30
        (home / "metrics.json").write_text(json.dumps({"machines": {"pc-gpu": {
            "at": now - 20, "cpu": 20, "hist": [], "ram": {"used": 12 * G, "total": 64 * G}, "disks": [{"id": "C:", "size": 1000 * G, "free": 400 * G}]}}}), encoding="utf-8")
        new_task(home, 1, text_ev("Je lance le bake."), project="gamma-4090", machine="pc-gpu", title="Bake des lightmaps de la scène Hub", age=1500)
        self.blk = new_task(home, 2, text_ev("Unity est en mode Play.\nATTENTE: Quitte le mode Play d'Unity"), project="alpha-4090",
                            machine="pc-gpu", title="Corriger le saut du poisson dans la lagune", age=900)
        (self.blk / "inbox.jsonl").write_text(core._inbox_line("consigne"), encoding="utf-8")
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="blocage-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def shot(self, name):
        if SHOTS:
            Path(SHOTS, name + ".png").write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

    def test_fiche(self):
        b = self.b
        b.screen(1400, 900)
        b.goto(self.s.base + "/")
        own_cards(b, 1)
        b.wait("document.querySelector('.machine .prow.blk') !== null")
        b.js("""(() => { pos['m:pc-gpu'] = [60, -1400]; placeObj('m:pc-gpu'); fit({x: 40, y: -1420, w: 620, h: 760}, 1, true); })()""")
        time.sleep(1)
        card = "[data-obj=\"m:pc-gpu\"] .machine"
        rows = b.js(f"[...document.querySelectorAll('{card} .runs .prow')].map((r) => r.className)")
        self.assertEqual(len(rows), 2)
        self.assertIn("blk", rows[0], "la tâche bloquée en tête")
        txt = b.js(f"document.querySelector('{card} .prow.blk').innerText")
        for mot in ("À TOI", "Quitte le mode Play d'Unity", "BLOQUÉE", "C’est fait", "Corriger le saut"):
            self.assertIn(mot, txt, mot)
        self.assertIn("1 attend ton action", b.js(f"document.querySelector('{card} .hero .h2').innerText"))
        self.assertTrue(b.js(f"document.querySelector('{card}').classList.contains('c-blk')"))
        self.shot("fiche-pc-bloquee-clair")
        b.js("localStorage.setItem('maestro-theme', 'dark')")
        b.goto(self.s.base + "/")
        own_cards(b, 1)
        b.wait("document.querySelector('.machine .prow.blk') !== null")
        b.js("""(() => { pos['m:pc-gpu'] = [60, -1400]; placeObj('m:pc-gpu'); fit({x: 40, y: -1420, w: 620, h: 760}, 1, true); })()""")
        time.sleep(1)
        self.shot("fiche-pc-bloquee-sombre")
        # "C'est fait": injected message "[c'est fait]" -> block lifted server side, the line goes back to "running"
        b.js(f"document.querySelector('{card} .blk-done').click()")
        b.wait("!document.querySelector('.machine .prow.blk')", 15)
        slips = [json.loads(x) for x in (self.blk / "slips.jsonl").read_text().splitlines()]
        self.assertIn("[c'est fait]", slips[-1]["text"])
        self.assertEqual(slips[-1]["via"], "inbox")
        self.assertIsNone(core.blocked_of(self.blk))
        self.assertFalse(b.js(f"document.querySelector('{card}').classList.contains('c-ask')"))


if __name__ == "__main__":
    unittest.main()
