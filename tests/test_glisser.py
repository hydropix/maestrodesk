"""Messages injected into a running task (docs/tasks.md): real WRAPPER in box mode (inbox.jsonl) with a fake claude
that reads its input as stream-json, follow_up that injects if the session is running, end of task (reading,
time, box closed), message read too late -> relaunch as follow_up (core.slip_flush, events.slip_pass), cancellation
(never relaunched), re-queued by survival mode (message picked up in the resume), freeze and survival mode = refusal,
earlier tasks (after.jsonl), `ui_*` lines after the `result` (wrapper, settle, wait-any.sh, events).
Run: python3 -m unittest tests.test_glisser (no network; ~1 min, GRACE=1)."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="glisser-test-")
os.environ["DISPATCH_HOME"] = TMP.name + "/dispatch"
os.environ["MAESTRO_OPEN_LOOPS"] = TMP.name + "/open-loops.json"
os.environ["MAESTRO_EVENTS_BUREAU"] = ""
os.environ["MAESTRO_TRANSCRIPTS"] = TMP.name + "/transcripts"
(Path(TMP.name) / "dispatch" / "tasks").mkdir(parents=True)
sys.path.insert(0, str(ROOT / "dispatch"))
for m in ("core", "open_loops", "events", "quota_guard"):
    sys.modules.pop(m, None)
events = importlib.import_module("events")
core = events.core
follow_parts(core)
HOME = Path(os.environ["DISPATCH_HOME"])
LOOPS = Path(os.environ["MAESTRO_OPEN_LOOPS"])
CFG = {"maestro_account": "Personal", "machines": {"pc": {"host": "pc", "shell": "cmd", "claude": "claude", "account": "Personal"}},
       "projects": {"p": {"machine": "pc", "path": r"C:\p", "notes": ""}}}

# Fake claude -p --input-format stream-json --replay-user-messages: one turn per message; "TRAVAIL" = a tool of
# 3 s during which the messages that arrived are read in the same turn (like claude 2.1.337); FAKE=noreplay: the
# messages after the first are ignored (never read); FAKE=long: 60 s tool.
FAKE = r'''
import json, os, select, sys, time
mode = os.environ.get("FAKE", "")
buf = b""
def emit(o):
    sys.stdout.write(json.dumps(o, separators=(",", ":"), ensure_ascii=False) + "\n"); sys.stdout.flush()
def line(timeout=None):
    global buf
    while b"\n" not in buf:
        r, _, _ = select.select([0], [], [], timeout)
        if not r:
            return ""
        chunk = os.read(0, 65536)
        if not chunk:
            return None
        buf += chunk
    l, buf = buf.split(b"\n", 1)
    return l.decode()
def content(l):
    return json.loads(l)["message"]["content"]
n = 0
def turn(l):
    global n
    n += 1
    emit({"type": "system", "subtype": "init", "session_id": "s1", "model": "fake"})
    emit({**json.loads(l), "isReplay": True})
    seen = [content(l)[-12:]]
    if "TRAVAIL" in content(l):
        emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": "sleep"}}]}})
        time.sleep(60 if mode == "long" else 3)
        while (x := line(0)):
            emit({**json.loads(x), "isReplay": True})
            seen.append(content(x)[-12:])
        emit({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": "ok"}]}})
    emit({"type": "result", "subtype": "success", "is_error": False, "duration_api_ms": 5, "num_turns": 1,
          "result": "Fait : " + " | ".join(seen), "session_id": "s1"})
    emit({"type": "system", "subtype": "ui_status"})
    if mode == "changed":  # frictions 2026-12-21: event that is not a turn, after the final result
        emit({"type": "system", "subtype": "commands_changed", "commands": [{"name": "x", "type": "user"}]})
first = line()
turn(first)
while True:
    l = line()
    if l is None:
        break
    if mode == "noreplay":
        continue
    turn(l)
'''
FAKE_PY = Path(TMP.name) / "fake_claude.py"
FAKE_PY.write_text(FAKE)
_n = 0


def setUpModule():
    core.CONFIG.write_text(json.dumps(CFG), encoding="utf-8")


def new_task(prompt="VITE", stream=True, **meta):
    global _n
    _n += 1
    tid = f"1209-{_n:06d}-g{_n:03d}"
    d = core.TASKS / tid
    d.mkdir()
    (d / "prompt.txt").write_text(prompt, encoding="utf-8")
    if stream:
        (d / "inbox.jsonl").write_text(core._inbox_line(prompt), encoding="utf-8")
    core.write_meta(d, {"task_id": tid, "project": "p", "machine": "pc", "session_id": "s1", "parent": None,
                        "pid": None, "started": time.strftime("%Y-%m-%d %H:%M:%S"), "prompt_preview": prompt,
                        "seen": False, **meta})
    return tid, d


def start(d, fake="", grace=1, pending=3, cmd=None):
    env = {k: v for k, v in os.environ.items() if k != "UNIT_STOPS_ALL"}
    proc = subprocess.Popen(["sh", "-c", core.WRAPPER, "sh", *(cmd or [sys.executable, str(FAKE_PY)])], cwd=d,
                            start_new_session=True, env={**env, **core.wrapper_env(d), "GRACE": str(grace), "BG_WAIT": "60",
                                                         "PENDING_WAIT": str(pending), "FAKE": fake})
    meta = core.read_meta(d)
    meta["pid"] = proc.pid
    core.write_meta(d, meta)
    return proc


def wait_for(cond, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if cond():
                return True
        except OSError:  # out.json not created yet
            pass
        time.sleep(0.2)
    return False


def results(d):
    return [json.loads(l) for l in (d / "out.json").read_text().splitlines() if '"type":"result"' in l]


class Base(unittest.TestCase):
    def setUp(self):
        core.CONFIG.write_text(json.dumps(CFG), encoding="utf-8")
        LOOPS.write_text(json.dumps({"items": []}), encoding="utf-8")
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()

    def run_task(self, d, **kw):
        p = start(d, **kw)
        self.procs.append(p)
        return p


class SansResultat(Base):
    """ssh or claude stops without a final `result` while the launcher lives: the task ends, with its exit code."""
    # reads its instruction first: otherwise `feed` dies of SIGPIPE and the launcher is not held
    TURN = """read x; echo '{"type":"system","subtype":"init"}'; echo '{"type":"assistant","message":{}}'; """

    def end(self, script):
        tid, d = new_task()
        p = self.run_task(d, cmd=["sh", "-c", script])
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            self.fail("le lanceur attend sa boîte de messages : la tâche reste en cours")
        self.assertTrue((d / "inbox.closed").exists())
        self.assertEqual(core.state_of(d), "failed")
        return tid, d

    def test_connexion_coupee_en_plein_tour(self):
        tid, d = self.end(self.TURN + "exit 255")
        self.assertEqual((d / "exit").read_text().strip(), "255")
        self.assertTrue((d / "leftover").exists(), "le worker continue peut-être sur le PC")
        r = core.slip(tid, "arrivé après")
        self.assertEqual(r["via"], "after")
        self.assertEqual([s["state"] for s in core.slips_of(d)], ["late"])

    def test_claude_plante(self):
        _, d = self.end(self.TURN + "exit 1")
        self.assertEqual((d / "exit").read_text().strip(), "1")
        self.assertFalse((d / "leftover").exists())

    def test_connexion_refusee_au_depart(self):
        _, d = self.end("read x; exit 255")
        self.assertEqual((d / "exit").read_text().strip(), "255")
        self.assertFalse((d / "leftover").exists(), "rien n'a démarré")

    def test_arret_sans_erreur_ni_resultat(self):
        _, d = self.end(self.TURN + "exit 0")
        self.assertFalse((d / "leftover").exists())

    # What ssh writes on its stderr when it cannot connect at all
    NO_ROUTE = "echo 'ssh: connect to host pc port 22: Connection timed out' >&2; "

    def test_cause_pc_injoignable(self):
        """Cut during a turn, during background tasks, or connection never made: the cause is there with `exit`,
        before any pass of maestro-events."""
        bg = """echo '{"type":"result","is_error":false,"duration_api_ms":1,"result":"x"}'; """ \
             """echo '{"type":"system","subtype":"background_tasks_changed","tasks":[{"task_id":"b1"}]}'; """
        for name, script in (("tour", self.TURN), ("arrière-plan", self.TURN + bg), ("départ", "read x; " + self.NO_ROUTE)):
            with self.subTest(name):
                tid, _ = self.end(script + "exit 255")
                self.assertIn("PC pc injoignable, connexion SSH coupée à", core.tasks(only_active=False).split(tid)[1].split("\n")[0])
                self.assertIn("PC pc injoignable, connexion SSH coupée à", core.task_result(tid))

    def test_autre_echec_sans_cause_reseau(self):
        denied = "echo 'user@pc: Permission denied (publickey).' >&2; "
        for name, script in (("plantage", self.TURN + "exit 1"), ("clé refusée", "read x; " + denied + "exit 255")):
            with self.subTest(name):
                tid, d = self.end(script)
                self.assertNotIn("unreachable", core.read_meta(d))
                self.assertNotIn("injoignable", core.task_result(tid))

    def test_resultat_final_puis_coupure(self):
        """Connection lost after the final result: the report is there, no network cause."""
        tid, d = new_task()
        p = self.run_task(d, cmd=["sh", "-c", self.TURN + """echo '{"type":"result","is_error":false,"duration_api_ms":1,"result":"ok"}'; exit 255"""])
        p.wait(10)
        self.assertNotIn("unreachable", core.read_meta(d))


class Fin(Base):
    def test_fin_normale_ui_status_apres_result(self):
        tid, d = new_task()
        p = self.run_task(d)
        p.wait(20)
        self.assertEqual((d / "exit").read_text().strip(), "0")
        self.assertTrue((d / "inbox.closed").exists())
        self.assertEqual(len((d / "inbox.read").read_text().split()), 1, "1re ligne (le prompt) lue")
        self.assertIn('"subtype":"ui_status"', (d / "out.json").read_text().splitlines()[-1])
        self.assertFalse((d / "leftover").exists())
        self.assertEqual(core.state_of(d), "done")

    def test_evenement_etranger_apres_result(self):
        """`commands_changed` after the `result`: the task ends; a message injected in the meantime is still read."""
        tid, d = new_task()
        self.run_task(d, fake="changed").wait(20)
        self.assertEqual((d / "exit").read_text().strip(), "0")
        self.assertEqual(core.state_of(d), "done")
        tid, d = new_task()
        p = self.run_task(d, fake="changed", grace=4)
        self.assertTrue(wait_for(lambda: '"commands_changed"' in (d / "out.json").read_text()))
        core.slip(tid, "TRAVAIL M11")
        p.wait(40)
        self.assertEqual(len(results(d)), 2)
        self.assertIn("M11", results(d)[-1]["result"])
        self.assertEqual((core.slips_of(d)[0]["state"], core.state_of(d)), ("read", "done"))

    def test_glisse_pendant_un_outil_lu_dans_le_meme_tour(self):
        tid, d = new_task("TRAVAIL")
        p = self.run_task(d)
        self.assertTrue(wait_for(lambda: '"tool_use"' in (d / "out.json").read_text()))
        self.assertEqual(core.live_task(tid), tid)
        out = core.follow_up(tid, "consigne M1", model="haiku")
        self.assertIn("Message glissé dans la tâche", out)
        self.assertIn("ignorés", out)
        self.assertIn("NON LU", core.tasks(only_active=False))
        p.wait(30)
        res = results(d)
        self.assertEqual(len(res), 1, "lu dans le même tour : un seul compte rendu")
        self.assertIn("M1", res[0]["result"])
        (s,) = core.slips_of(d)
        self.assertEqual((s["state"], s["via"], s["n"]), ("read", "inbox", 2))
        self.assertGreaterEqual(s["read_at"], s["at"])
        self.assertIn("Message glissé par le Producer", json.loads((d / "inbox.jsonl").read_text().splitlines()[1])
                      ["message"]["content"], "consigne qui garde le compte rendu complet")
        self.assertIn("compte rendu final complet de toute la tâche", core.SLIP_WRAP)
        self.assertIn("[glissés : 1 lu(s)]", core.tasks(only_active=False))
        self.assertIn("Messages glissés :", core.task_result(tid))
        self.assertEqual(core.state_of(d), "done")

    def test_glisse_apres_le_result_nouveau_tour(self):
        tid, d = new_task("VITE")
        p = self.run_task(d, grace=4)
        self.assertTrue(wait_for(lambda: (d / "out.json").exists() and '"type":"result"' in (d / "out.json").read_text()))
        self.assertEqual(core.state_of(d), "running", "mode boîte : le wrapper clôt, pas settle")
        core.slip(tid, "après coup M2", by="le Director (bureau)")
        p.wait(30)
        res = results(d)
        self.assertEqual(len(res), 2)
        self.assertIn("M2", res[-1]["result"])
        self.assertEqual(core.slips_of(d)[0]["state"], "read")
        self.assertEqual(core.state_of(d), "done", "un tour après le `result` n'est pas une interruption")

    def test_jamais_lu_fermeture_apres_pending_wait_puis_relance(self):
        tid, d = new_task("VITE")
        p = self.run_task(d, fake="noreplay", pending=3)
        self.assertTrue(wait_for(lambda: (d / "inbox.read").exists()))
        core.slip(tid, "jamais lu M3")
        t0 = time.time()
        p.wait(40)
        self.assertLess(time.time() - t0, 25)
        self.assertEqual(core.slips_of(d)[0]["state"], "late")
        self.assertIn("relance automatique", core.tasks(only_active=False))
        calls = []
        orig = core._follow
        core._follow = lambda task_id, msg, *a, **kw: (calls.append((task_id, msg, kw)) or ("Tâche X lancée", "1209-999999-xxxx"))
        flush, events.SLIP_FLUSH = events.SLIP_FLUSH, core.slip_flush  # in this process: core is patched
        try:
            events.slip_pass({}, time.time())
        finally:
            core._follow, events.SLIP_FLUSH = orig, flush
        calls = [c for c in calls if c[0] == tid]  # other tasks of the module with unread messages
        self.assertEqual(len(calls), 1)
        self.assertIn("M3", calls[0][1])
        self.assertIn(core.SLIP_LATE[:40], calls[0][1])
        self.assertEqual(calls[0][2]["extra"], {"slip_followup": tid})
        (s,) = core.slips_of(d)
        self.assertEqual((s["state"], s["sent_to"]), ("sent", "1209-999999-xxxx"))
        self.assertIsNone(core.slip_flush(tid), "relancé une seule fois")

    def finished(self):
        """Task over, without running a worker."""
        tid, d = new_task("VITE")
        (d / "out.json").write_text(json.dumps({"type": "result", "result": "Fait.", "is_error": False, "session_id": "s1"}) + "\n", encoding="utf-8")
        (d / "inbox.closed").touch()
        (d / "exit").write_text("0")
        return tid, d

    def cut_flush(self, tid, follow):
        """slip_flush whose process dies before slips_sent.json is written; then the next pass. Returns its answer."""
        class Killed(BaseException):
            pass

        def killed(*a):
            raise Killed
        flush = core.slip_flush.__globals__["_slip_flush"]
        g, orig = flush.__globals__, core._follow
        mark, g["_mark_sent"], core._follow = g["_mark_sent"], killed, follow
        try:
            with self.assertRaises(Killed):
                core.slip_flush(tid)
            g["_mark_sent"] = mark
            return core.slip_flush(tid)
        finally:
            g["_mark_sent"], core._follow = mark, orig

    def test_relance_coupee_avant_sa_marque(self):
        """Process killed between the relaunch and its record: the message is not sent twice."""
        tid, d = self.finished()
        core.slip(tid, "une seule fois M6")
        sent = []

        def follow(task_id, msg, **kw):
            nid, nd = new_task(f"Consigne\n\n{msg}")
            (nd / "exit").write_text("0")
            sent.append(nid)
            return "Tâche lancée", nid
        self.assertIsNone(self.cut_flush(tid, follow))
        self.assertEqual(len(sent), 1)
        (s,) = core.slips_of(d)
        self.assertEqual((s["state"], s["sent_to"]), ("sent", sent[0]))
        self.assertFalse((d / "slips_sending.json").exists())
        # a second message, arrived later, still leaves
        core.slip(tid, "encore un M7")
        self.assertIsNotNone(self.flush_with(tid, follow))
        self.assertEqual(len(sent), 2)

    def flush_with(self, tid, follow):
        orig, core._follow = core._follow, follow
        try:
            return core.slip_flush(tid)
        finally:
            core._follow = orig

    def test_glisse_coupe_avant_sa_marque(self):
        """Same cut when the messages go into the task that already goes on with the session."""
        tid, d = self.finished()
        live, ld = new_task("TRAVAIL")
        self.addCleanup((ld / "exit").write_text, "0")  # not running any more for the other tests
        core.slip(tid, "dans la suite M8")
        g = core.slip_flush.__globals__["_slip_flush"].__globals__
        orig, g["live_task"] = g["live_task"], lambda t: live
        try:
            self.assertIsNone(self.cut_flush(tid, None))
        finally:
            g["live_task"] = orig
        self.assertEqual((ld / "inbox.jsonl").read_text(encoding="utf-8").count("M8"), 1)
        self.assertEqual(core.slips_of(d)[0]["sent_to"], live)

    def test_lancement_rate_message_renvoye(self):
        """Launch that failed before the worker started, its folder left behind: the message is sent again."""
        tid, d = self.finished()
        core.slip(tid, "à renvoyer M9")

        def fails(task_id, msg, **kw):
            nd = core.TASKS / "1209-999999-dead"
            nd.mkdir()
            self.addCleanup(shutil.rmtree, nd, True)
            (nd / "prompt.txt").write_text(msg, encoding="utf-8")
            raise OSError("no process")
        with self.assertRaises(OSError):
            self.flush_with(tid, fails)
        self.assertEqual(self.flush_with(tid, lambda t, m, **kw: ("ok", "1209-999998-good")), "ok")
        self.assertEqual(core.slips_of(d)[0]["sent_to"], "1209-999998-good")

    def test_boite_fermee_va_dans_after(self):
        tid, d = new_task("VITE")
        self.run_task(d).wait(20)
        r = core.slip(tid, "trop tard M4")
        self.assertEqual(r["via"], "after")
        self.assertIn("M4", (d / "after.jsonl").read_text())
        self.assertEqual(core.slips_of(d)[0]["state"], "late")


class Interruption(Base):
    def test_annulation_message_jamais_relance(self):
        tid, d = new_task("TRAVAIL")
        p = self.run_task(d, fake="long")
        self.assertTrue(wait_for(lambda: '"tool_use"' in (d / "out.json").read_text()))
        core.slip(tid, "annule-moi M5")
        orig = core.stop_remote
        core.stop_remote = lambda d, meta: (True, "")
        try:
            out = core.cancel_task(tid)
        finally:
            core.stop_remote = orig
        p.wait(10)
        self.assertIn("jamais lu(s), non relancé(s)", out)
        self.assertEqual(core.slips_of(d)[0]["state"], "dropped")
        self.assertEqual(core.late_slips(d), [])
        self.assertIsNone(core.slip_flush(tid))

    def test_tache_interrompue_relance_les_non_lus(self):
        # Wrapper killed (homelab restarted...): no `exit`; settle closes (wrapper dead), unread message -> relaunched
        tid, d = new_task("TRAVAIL")
        p = self.run_task(d, fake="noreplay")
        self.assertTrue(wait_for(lambda: '"type":"result"' in (d / "out.json").read_text()))
        core.slip(tid, "pas lu M6")
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        self.assertFalse((d / "exit").exists())
        old = time.time() - 60
        os.utime(d / "out.json", (old, old))
        meta = core.read_meta(d)
        meta["result_seen"] = old
        core.write_meta(d, meta)
        self.assertNotEqual(core.state_of(d), "running")
        self.assertEqual(core.slips_of(d)[0]["state"], "late")


class Survie(Base):
    def test_remise_en_file_reprend_les_messages_non_lus(self):
        tid, d = new_task("TRAVAIL")
        p = self.run_task(d, fake="long")
        self.assertTrue(wait_for(lambda: '"tool_use"' in (d / "out.json").read_text()))
        core.slip(tid, "à reprendre M7")
        orig = core.stop_remote
        core.stop_remote = lambda d, meta: (True, "")
        try:
            res = core.survival_cut(core.load_config(), tid, {"account": "Personal", "why": "95 %"})
        finally:
            core.stop_remote = orig
        p.wait(10)
        new = res["requeued"]
        spec = json.loads((core.TASKS / new / "queue.json").read_text())
        self.assertIn(core.SURVIVAL_RESUME[:40], spec["prompt"])
        self.assertIn("M7", spec["prompt"])
        (s,) = core.slips_of(d)
        self.assertEqual((s["state"], s["sent_to"]), ("sent", new))

    def test_refus_en_mode_survie_et_gel(self):
        tid, d = new_task("TRAVAIL")
        p = self.run_task(d, fake="long")
        self.assertTrue(wait_for(lambda: (d / "inbox.read").exists()))
        orig = core.survival_state
        core.survival_state = lambda cfg=None: {"active": False, "blocked": True, "why": "90 % atteint"}
        try:
            with self.assertRaisesRegex(ValueError, "mode survie"):
                core.follow_up(tid, "M8")
        finally:
            core.survival_state = orig
        LOOPS.write_text(json.dumps({"items": [{"id": "g", "status": "todo", "freeze": "perso"}]}))
        with self.assertRaisesRegex(ValueError, "gelé"):
            core.slip(tid, "M9")
        self.assertFalse((d / "slips.jsonl").exists(), "rien d'écrit")
        self.assertEqual(len((d / "inbox.jsonl").read_text().splitlines()), 1)
        p.kill()


class Avant(Base):
    def test_tache_d_avant_after_jsonl_relance_a_la_fin(self):
        tid, d = new_task("VITE", stream=False)
        (d / "out.json").write_text('{"type":"system","subtype":"init"}\n')
        meta = core.read_meta(d)
        meta["pid"] = os.getpid()
        core.write_meta(d, meta)
        out = core.follow_up(tid, "pour plus tard M10")
        self.assertIn("lancée avant les messages glissés", out)
        self.assertEqual(core.slips_of(d)[0]["state"], "pending")
        self.assertIn("M10", (d / "after.jsonl").read_text())
        self.assertEqual(core.late_slips(d), [])
        (d / "out.json").write_text('{"type":"result","is_error":false,"duration_api_ms":1,"num_turns":1,"result":"Fait."}\n'
                                    '{"type":"system","subtype":"ui_status"}\n')
        (d / "exit").write_text("0")
        self.assertEqual(core.state_of(d), "done")
        self.assertEqual(len(core.late_slips(d)), 1)



class Entete(Base):
    """Header of the injected message: the user's request (relay / desk) or the Producer's own (docs/tasks.md)."""

    def live(self):
        tid, d = new_task("VITE", session_id=f"entete-{_n}")  # own session: no other running task takes the message
        meta = core.read_meta(d)
        meta["pid"] = os.getpid()  # alive, no exit: running
        core.write_meta(d, meta)
        (d / "out.json").write_text('{"type":"system","subtype":"init"}\n')
        return tid, d

    def last(self, d):
        return json.loads((d / "inbox.jsonl").read_text().splitlines()[-1])["message"]["content"]

    def test_entete_producer_par_defaut(self):
        tid, d = self.live()
        core.follow_up(tid, "consigne du coordinateur")
        msg = self.last(d)
        self.assertTrue(msg.startswith("[Message glissé par le Producer pendant ta tâche"))
        self.assertNotIn("utilisateur", msg, "jamais d'autorité inventée")
        self.assertNotIn("relay", core.slips_of(d)[0])

    def test_entete_relay_demande_de_l_utilisateur(self):
        tid, d = self.live()
        out = core.follow_up(tid, "Lance le sous-agent Opus", relay=True)
        self.assertIn("Message glissé dans la tâche", out)
        msg = self.last(d)
        self.assertTrue(msg.startswith("[Message du Director (l'utilisateur) glissé pendant ta tâche ("), msg)
        self.assertIn("transmis par le Producer, qui relaie sa décision ou sa demande", msg)
        self.assertIn("C'est une demande de l'utilisateur", msg)
        self.assertIn("compte rendu final complet de toute la tâche", msg)
        self.assertTrue(msg.endswith("Lance le sous-agent Opus"))
        (s,) = core.slips_of(d)
        self.assertEqual((s["relay"], s["by"]), (True, "le Producer"))

    def test_entete_bureau_ecrit_par_l_utilisateur(self):
        tid, d = self.live()
        core.slip(tid, "Garde l'ancien logo", by="le Director (bureau)", desk=True)
        msg = self.last(d)
        self.assertIn("Message du Director (l'utilisateur) glissé", msg)
        self.assertIn("écrit par lui-même au bureau", msg)
        self.assertNotIn("transmis par le Producer", msg)
        self.assertIn('desk=True', (ROOT / "web" / "task_talk.py").read_text(encoding="utf-8").split("def direct_follow_up")[1]
                      .split("\ndef ")[0], "message direct du bureau : de l'utilisateur par nature")

    def test_entete_enregistrement_ancien_et_relance(self):
        old = core.slip_text({"at": 0, "by": "le Producer", "text": "T"})  # record from before relay
        self.assertTrue(old.startswith("[Message glissé par le Producer"))
        relay = core.slip_text({"at": 0, "by": "le Producer", "text": "T", "relay": True})
        self.assertIn("(l'utilisateur)", relay)
        tid, d = new_task("VITE", stream=False, session_id="entete-relance")
        (d / "out.json").write_text('{"type":"system","subtype":"init"}\n')
        meta = core.read_meta(d)
        meta["pid"] = os.getpid()
        core.write_meta(d, meta)
        core.follow_up(tid, "décision R1", relay=True)
        core.follow_up(tid, "correction P1")
        (d / "out.json").write_text('{"type":"result","is_error":false,"duration_api_ms":1,"num_turns":1,"result":"Fait."}\n'
                                    '{"type":"system","subtype":"ui_status"}\n')
        (d / "exit").write_text("0")
        seen = {}
        orig = core._follow
        core._follow = lambda t, m, **kw: (seen.update(msg=m), ("ok", None))[1]
        try:
            core.slip_flush(tid)
        finally:
            core._follow = orig
        r1, p1 = seen["msg"].split("\n\n---\n\n")
        self.assertIn("(l'utilisateur)", r1, "la relance garde l'en-tête de chaque message")
        self.assertTrue(r1.rstrip().endswith("décision R1"))
        self.assertNotIn("utilisateur", p1)
        self.assertTrue(p1.endswith("correction P1"))

    def test_entete_anglais(self):
        prompts = core.prompts
        en = prompts.render("slip_wrap_user", lg="en").format(by=prompts.render("slip_by_relay", lg="en"), at="10:00", text="T")
        self.assertTrue(en.startswith("[Message from the Director (the user) injected during your task (10:00), passed on "
                                      "by the Producer, who relays their decision or request. It is a request from the user"), en)
        self.assertIn("written by them on the desk", prompts.render("slip_by_desk", lg="en"))
        for lg in ("fr", "en"):
            self.assertEqual({"slip_wrap", "slip_wrap_user", "slip_by_relay", "slip_by_desk"} - set(prompts.slots("worker", lg)), set())


class FinDetectee(unittest.TestCase):
    def wait_any(self, home):
        return subprocess.run(["sh", str(ROOT / "dispatch" / "wait-any.sh"), "1"], env={**os.environ, "DISPATCH_HOME": str(home)},
                              capture_output=True, text=True, timeout=10).stdout

    def test_wait_any_ignore_ui_et_attend_le_wrapper_en_mode_boite(self):
        home = Path(tempfile.mkdtemp(dir=TMP.name))
        t = home / "tasks" / "a"
        t.mkdir(parents=True)
        (t / "meta.json").write_text("{}")
        (t / "out.json").write_text('{"type":"result","duration_api_ms":1,"result":"x"}\n{"type":"system","subtype":"ui_status"}\n')
        old = time.time() - 60
        os.utime(t / "out.json", (old, old))
        self.assertIn("Tasks finished: a", self.wait_any(home))
        (t / "notified").unlink()
        (t / "inbox.jsonl").write_text("{}\n")
        out = subprocess.run(["timeout", "3", "sh", str(ROOT / "dispatch" / "wait-any.sh"), "1"],
                             env={**os.environ, "DISPATCH_HOME": str(home)}, capture_output=True, text=True).stdout
        self.assertEqual(out, "", "mode boîte : finie seulement avec `exit`")
        (t / "exit").write_text("0")
        self.assertIn("Tasks finished: a", self.wait_any(home))

    def test_events_mode_boite(self):
        tid, d = new_task("VITE")
        (d / "out.json").write_text('{"type":"result","is_error":false,"duration_api_ms":1,"num_turns":1,"result":"Fait."}\n'
                                    '{"type":"system","subtype":"ui_status"}\n')
        old = time.time() - 60
        os.utime(d / "out.json", (old, old))
        meta = core.read_meta(d)
        meta["pid"] = os.getpid()  # wrapper vivant
        core.write_meta(d, meta)
        w = events.World({})
        self.assertEqual(w.task_state(tid), "running")
        meta["pid"] = 2 ** 22 + 12345  # wrapper dead: settle closes
        meta["result_seen"] = time.time() - 60
        core.write_meta(d, meta)
        self.assertEqual(events.World({}).task_state(tid), "done")

    def test_wrapper_sans_boite_inchange(self):
        tid, d = new_task("VITE", stream=False)
        worker = ('cat > /dev/null; echo \'{"type":"result","is_error":false,"duration_api_ms":1,"num_turns":1,"result":"x"}\'; '
                  'echo \'{"type":"system","subtype":"ui_status"}\'')
        p = start(d, cmd=["sh", "-c", worker])
        p.wait(20)
        self.assertEqual((d / "exit").read_text().strip(), "0")
        self.assertFalse((d / "inbox.closed").exists())
        self.assertFalse((d / "inbox.read").exists())

    def test_launch_ajoute_l_entree_en_flux(self):
        core.CONFIG.write_text(json.dumps({**CFG, "machines": {"pc": {**CFG["machines"]["pc"]}}}), encoding="utf-8")
        calls = []
        orig = (core.reach_check, core.check_dir, subprocess.Popen)
        core.reach_check = lambda cfg, p: None
        core.check_dir = lambda m, p: ("ok", "")

        class P:
            pid = 0

        core.subprocess.Popen = lambda *a, **kw: calls.append(a[0]) or P()
        try:
            meta = core.launch("p", "bonjour")
            cfg = json.loads(core.CONFIG.read_text())
            cfg["glisser"] = False
            core.CONFIG.write_text(json.dumps(cfg))
            meta2 = core.launch("p", "sans")
        finally:
            core.reach_check, core.check_dir, core.subprocess.Popen = orig
        self.assertIn("--input-format", calls[0][-1])
        self.assertIn("--replay-user-messages", calls[0][-1])
        self.assertEqual(meta["input"], "stream")
        line = json.loads((core.TASKS / meta["task_id"] / "inbox.jsonl").read_text())
        self.assertTrue(line["message"]["content"].endswith("bonjour"))
        self.assertNotIn("--input-format", calls[1][-1], "config « glisser »: false = retour arrière")
        self.assertFalse((core.TASKS / meta2["task_id"] / "inbox.jsonl").exists())


sys.path.insert(0, str(ROOT / "tests"))
import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server)


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists() and os.environ.get("MAESTRO_TESTS") != "rapide",
                     "Chromium ou venv de dispatch absent (ou mode rapide)")
class Bureau(unittest.TestCase):
    """Window of a running task: "Inject to lead", message in the box, "pending" state then "read at"."""

    def setUp(self):
        self.s = td.Server()
        self.sleeper = subprocess.Popen(["sleep", "300"])  # « wrapper » vivant
        tid = "1209-120000-beef"
        d = self.s.home / "tasks" / tid
        d.mkdir(parents=True)
        (d / "prompt.txt").write_text("Tâche :\n# Refonte du menu\n", encoding="utf-8")
        (d / "inbox.jsonl").write_text(core._inbox_line("Tâche :\n# Refonte du menu\n"), encoding="utf-8")
        (d / "out.json").write_text(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": "npm test"}}]}}) + "\n", encoding="utf-8")
        (d / "meta.json").write_text(json.dumps({"task_id": tid, "project": "site", "machine": "pc1", "session_id": "s1",
                                                 "pid": self.sleeper.pid, "started": time.strftime("%Y-%m-%d %H:%M:%S"),
                                                 "prompt_preview": "Refonte du menu", "input": "stream"}), encoding="utf-8")
        self.tid, self.d = tid, d
        self.s.set_loops([])
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="glisser-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()
        self.sleeper.kill()
        self.sleeper.wait()

    def test_glisser_depuis_la_fenetre_de_la_tache(self):
        b, tid = self.b, self.tid
        b.screen(1600, 1000, False)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''")
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")
        b.js(f"openTaskWin('{tid}')")
        win = f"[data-obj='t:{tid}']"
        b.wait(f"!document.querySelector(\"{win} .twin-f\").hidden")
        self.assertEqual(b.js(f"document.querySelector(\"{win} .twin-f button:not([type=button])\").textContent"), "Glisser au lead")
        self.assertIn("sans être interrompu", b.js(f"document.querySelector(\"{win} .twin-f textarea\").placeholder"))
        b.js(f"(() => {{ const ta = document.querySelector(\"{win} .twin-f textarea\"); ta.value = 'Garde l’ancien logo'; "
             f"document.querySelector(\"{win} .twin-f button:not([type=button])\").click(); }})()")
        b.wait(f"!!document.querySelector(\"{win} .twin-slip.pending\")", timeout=10)
        self.assertIn("en attente", b.js(f"document.querySelector(\"{win} .twin-slip\").textContent"))
        lines = (self.d / "inbox.jsonl").read_text().splitlines()
        self.assertEqual(len(lines), 2)
        msg = json.loads(lines[1])["message"]["content"]
        self.assertIn("Message du Director (l'utilisateur) glissé", msg)
        self.assertIn("écrit par lui-même au bureau", msg)
        self.assertTrue(msg.endswith("Garde l’ancien logo"))
        self.assertEqual(b.js(f"document.querySelector(\"{win} .twin-f textarea\").value"), "")
        # Read by claude (noted by the wrapper): "read at HH:MM"
        (self.d / "inbox.read").write_text(f"{int(time.time()) - 5}\n{int(time.time())}\n")
        b.js(f"refreshTaskWin('{tid}', true)")
        b.wait(f"!!document.querySelector(\"{win} .twin-slip.read\")", timeout=10)
        self.assertRegex(b.js(f"document.querySelector(\"{win} .twin-slip.read\").textContent"), r"lu à \d\d:\d\d")
        if td.SHOTS:
            b.js(f"document.querySelector(\"{win} .twin-f textarea\").value = 'Et vérifie le mode sombre'")
            data = b.page("Page.captureScreenshot", format="png")["data"]
            import base64
            Path(td.SHOTS, "glisser-fenetre-tache.png").write_bytes(base64.b64decode(data))
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
