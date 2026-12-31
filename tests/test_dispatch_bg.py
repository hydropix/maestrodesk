"""Tasks cut by background work (incident 2026-12-06, beta): detection on simulated stream-json
flows, real wrapper with a fake worker, resume. Run: python3 -m unittest discover tests
(no dependency; the wrapper runs with GRACE=1, a few seconds)."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util
import json
import re
import shutil
import os
import subprocess
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="dispatch-test-")
os.environ["DISPATCH_HOME"] = TMP.name
spec = importlib.util.spec_from_file_location("core_under_test", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)

SID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


def ev(**kw):
    return json.dumps(kw, separators=(",", ":"))


def init():
    return ev(type="system", subtype="init", session_id=SID, tools=["Bash"])


def text(t):
    return ev(type="assistant", message={"content": [{"type": "text", "text": t}]}, session_id=SID)


def tool(name="Bash"):
    return ev(type="assistant", message={"content": [{"type": "tool_use", "id": "t1", "name": name, "input": {}}]})


def tool_res(t="ok"):
    return ev(type="user", message={"content": [{"type": "tool_result", "tool_use_id": "t1", "content": t}]})


def bg(*tasks):
    return ev(type="system", subtype="background_tasks_changed",
              tasks=[{"task_id": t, "task_type": "local_bash", "description": f"desc {t}"} for t in tasks])


def notif(tid, status="completed"):
    return ev(type="system", subtype="task_notification", task_id=tid, status=status)


def result(t, turns=5, error=False, **kw):
    return ev(type="result", subtype="success", is_error=error, duration_api_ms=1000 if turns else 0,
              num_turns=turns, result=t, session_id=SID, **kw)


_n = 0


def make_task(lines, exit_code="0", session=SID, **meta):
    global _n
    _n += 1
    tid = f"1206-000000-{_n:04d}"
    d = core.TASKS / tid
    d.mkdir()
    (d / "out.json").write_text("\n".join(lines).replace(SID, session) + "\n", encoding="utf-8")
    if exit_code is not None:
        (d / "exit").write_text(exit_code)
    core.write_meta(d, {"task_id": tid, "project": "p", "machine": "m", "session_id": session, "parent": None,
                        "pid": None, "started": "2026-12-06 22:32:11", "prompt_preview": "x", "seen": False, **meta})
    return d


class Detection(unittest.TestCase):
    def test_normal_end_is_done(self):
        d = make_task([init(), tool(), tool_res(), text("Fait."), result("Fait. Tests OK, poussé.")])
        self.assertEqual(core.state_of(d), "done")
        d = make_task([init(), result("Fait, poussé. Aucun processus ne tourne en arrière-plan.")])
        self.assertEqual(core.state_of(d), "done")  # common formula in reports: not a continuation

    def test_incident_1_background_tests_and_monitor(self):
        # 1206-223211-d24c: tests launched in the background + Monitor, turn ended on "I'll continue…"
        d = make_task([init(), tool("PowerShell"), bg("b1n9r62oa"), tool_res("Command running in background"),
                       tool("Monitor"), bg("b1n9r62oa", "bdis4jkra"), tool_res("Monitor started"),
                       text("The tests are still running; I'll continue once the monitor reports."),
                       result("The tests are still running; I'll continue once the monitor reports.", turns=37)])
        self.assertEqual(core.state_of(d), "interrupted")
        self.assertIn("tâche(s) de fond", core.interruption_of(d))
        self.assertIn("INTERROMPUE", core.task_result(d.name))
        self.assertIn("[interrompue :", core.tasks(only_active=False))

    def test_announced_continuation_without_bg_events(self):
        d = make_task([init(), result("Les tests tournent encore ; je reprendrai dès qu'ils seront finis.")])
        self.assertEqual(core.state_of(d), "interrupted")
        self.assertIn("annonce une suite", core.interruption_of(d))
        d = make_task([init(), result("The build is still running, I'll report back.")])
        self.assertEqual(core.state_of(d), "interrupted")

    def test_announced_continuation_true_positives(self):
        for t in ("Tests lancés.\n\nI'll check back when the build finishes.",
                  "Build started; I’ll continue once it completes.",
                  "Le build tourne.\n\nJ'attends la fin des tests pour pousser.",
                  "Les tests tournent ; je vais vérifier le résultat ensuite.",
                  "Compilation en cours, je reviens vers toi dès qu'elle est finie.",
                  "I'm still waiting for the CI run.",
                  "Les tests tournent encore ; je reprendrai dès qu'ils seront finis.\n\nSous-agents : aucun",
                  "Build lancé, je reviens quand il est fini.\n\nFICHIER: C:\\x\\log.txt\nSous-agents : aucun",
                  "Build started; I'll report back.\n\nSubagents: none\n"):
            self.assertIn("annonce une suite", core.interruption_cause({"result": {"result": t, "num_turns": 5}}), t)

    def test_announced_continuation_false_positives(self):
        # frictions 2026-12-17 (1217-075230-8ce3): finished reports flagged "interrupted"
        for t in ("Done, pushed. The pre-commit hook will check the format on the next commit.",
                  "Fixed. The dispatcher will continue to retry on its own; nothing left to do.",
                  "Fait. Reste : la PR #12 du lot B est encore en cours (autre session).",
                  "Livré. Le déploiement se fera une fois les tests terminés sur le homelab, par maestrodesk-homelab.",
                  "Tests OK (412). The nightly job is still running on the host, not ours.",
                  "Merged. Waiting for the Director's review is not needed.",
                  "Fait. Je vérifie ensuite : non, déjà fait.\n\nCe qui reste : rien. Fichiers modifiés : core.py.",
                  "Pushed. The CI will report on the PR; run 123 is green.",
                  "I'll continue once the monitor reports.\n\nUpdate: the monitor reported, all 412 tests pass. Done.",
                  "J'attends le build.\n\nBuild fini, tests OK, poussé. Reste : rien.\n\nSous-agents : aucun\n"
                  "FICHIER: C:\\x\\log.txt"):
            self.assertEqual(core.interruption_cause({"result": {"result": t, "num_turns": 5}}), "", t)
        self.assertNotRegex("the hook will check it", core.CONTINUES)
        self.assertNotRegex("we still check it", core.CONTINUES)

    def test_incident_2_zero_turn_resume_cut_mid_work(self):
        # 1206-223543-c6ae: orphan notifications -> `result` at 0 turns, then the real turn, cut off
        d = make_task([notif("b1n9r62oa", "stopped"), notif("bdis4jkra", "stopped"), init(),
                       result("", turns=0, origin={"kind": "task-notification"}),
                       init(), tool("TaskCreate"), tool_res(), tool("PowerShell"), tool_res("ProcessId …")])
        (d / "leftover").touch()
        self.assertEqual(core.state_of(d), "interrupted")
        self.assertIn("nouveau tour", core.interruption_of(d))

    def test_zero_turn_or_empty_result(self):
        self.assertEqual(core.state_of(make_task([init(), result("", turns=0)])), "interrupted")
        self.assertIn("0 tour", core.interruption_of(make_task([init(), result("x", turns=0)])))
        self.assertEqual(core.state_of(make_task([init(), result("   ")])), "interrupted")

    def test_background_finished_then_final_result_is_done(self):
        # claude -p resumes by itself when the background task ends: 2 `result`, the last is the real end
        d = make_task([init(), bg("b1"), result("STARTED", turns=2), notif("b1"), bg(), init(),
                       text("FIN"), result("Tests OK (412), poussé.", turns=2, origin={"kind": "task-notification"})])
        self.assertEqual(core.state_of(d), "done")

    def test_question_still_needs_input(self):
        d = make_task([init(), result("Compte rendu.\n\nQUESTION: Je pousse ?\nA : oui (recommandé)\nB : non")])
        self.assertEqual(core.state_of(d), "needs_input")
        d = make_task([init(), result("Le serveur tournait en arrière-plan, arrêté.\n\nQUESTION: On publie ?")])
        self.assertEqual(core.state_of(d), "needs_input")

    def test_question_with_background_still_running_is_interrupted(self):
        d = make_task([init(), bg("b1"), result("QUESTION: J'attends les tests, on continue ?")])
        self.assertEqual(core.state_of(d), "interrupted")

    def test_error_stays_failed(self):
        self.assertEqual(core.state_of(make_task([init(), result("boom", error=True)], exit_code="1")), "failed")

    def test_verdict_cache_follows_file(self):
        d = make_task([init(), result("Fait.")])
        self.assertEqual(core.state_of(d), "done")
        self.assertTrue((d / "verdict.json").exists())
        with (d / "out.json").open("a") as f:
            f.write(init() + "\n" + tool() + "\n")
        self.assertEqual(core.state_of(d), "interrupted")

    def test_settle_does_not_close_intermediate_result(self):
        # old wrapper / killed wrapper: intermediate `result` followed by a turn in progress -> no closing
        d = make_task([init(), result("", turns=0), init(), tool()], exit_code=None, result_seen=time.time() - 100)
        os.utime(d / "out.json", (time.time() - 100, time.time() - 100))
        self.assertEqual(core.state_of(d), "running")
        self.assertFalse((d / "exit").exists())
        # background tasks running, recent: claude -p will resume -> still running
        d = make_task([init(), bg("b1"), result("Tests en cours.")], exit_code=None)
        os.utime(d / "out.json", (time.time() - 60, time.time() - 60))
        self.assertEqual(core.state_of(d), "running")


class Launch(unittest.TestCase):
    def test_command_blocks_background(self):
        args = ["-p", "--disallowedTools", ",".join(core.BG_TOOLS)]
        cmd = core.remote_command({"shell": "cmd", "claude": "claude"}, r"C:\p", args, core.WORKER_ENV)
        self.assertIn('set "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1" && claude', cmd)
        ps = core.remote_command({"shell": "powershell"}, r"C:\p", args, core.WORKER_ENV)
        self.assertIn("$env:CLAUDE_CODE_DISABLE_BACKGROUND_TASKS='1'", ps)
        sh = core.remote_command({"shell": "posix"}, "/p", args, core.WORKER_ENV)
        self.assertIn("CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1 claude", sh)
        self.assertIn("Monitor", core.BG_TOOLS)
        self.assertIn("PublishPlugin", core.TASK_DENIED)  # frictions 2026-12-17: waits for a human "yes"
        self.assertTrue(set(core.BG_TOOLS) <= set(core.TASK_DENIED))
        self.assertIn("PublishPlugin", core.MEETING_DENIED)
        self.assertIn('",".join([*TASK_DENIED, ', (ROOT / "dispatch" / "core.py").read_text(encoding="utf-8"))
        self.assertIn("premier plan", core.WORKER_BRIEF)
        self.assertIn("premier plan", core.FOLLOW_UP_BRIEF)

    def test_job_launcher_fits_cmd_line(self):
        args = ["-p", "--output-format", "stream-json", "--verbose", "--permission-mode", "auto", "--session-id", SID,
                "--allowedTools", "Bash(cargo build:*)", "--disallowedTools", ",".join(core.BG_TOOLS)]
        cmd = core.remote_command({"shell": "cmd", "kill_tree": True}, r"C:\Users\alice\Documents\GitHub\beta",
                                  args, core.WORKER_ENV)
        self.assertTrue(cmd.startswith("powershell "))
        self.assertLess(len(cmd), 8000)  # cmd.exe limit: 8191
        self.assertEqual(core.win_arg('Bash(git log:*)'), '"Bash(git log:*)"')
        self.assertEqual(core.win_arg('a"b'), '"a\\"b"')

    def test_resume_refuses_concurrent_session_and_injects_recovery(self):
        launched = []
        orig = core.launch
        core.launch = lambda *a, **kw: launched.append((a, kw)) or {"task_id": "new"}
        try:
            other = "11111111-2222-3333-4444-555555555555"
            parent = make_task([init(), bg("b1"), result("I'll continue once the monitor reports.")], session=other)
            running = make_task([init(), tool()], exit_code=None, session=other)
            with self.assertRaises(ValueError) as e:
                core.resume(parent.name, "suite")
            self.assertIn(running.name, str(e.exception))
            (running / "exit").write_text("143")
            core.write_meta(running, {**core.read_meta(running), "cancelled": True})
            core.resume(parent.name, "suite")
            self.assertIn("Reprise après coupure", launched[-1][1]["recovery"])
            self.assertIn("tâche(s) de fond", launched[-1][1]["recovery"])
        finally:
            core.launch = orig


WORKER = r'''
emit() { printf '%s\n' "$1"; }
case "$MODE" in
  bg_then_final)   # result intermédiaire avec tâche de fond, reprise 3 s plus tard, vraie fin
    emit '{"type":"system","subtype":"background_tasks_changed","tasks":[{"task_id":"b1"}]}'
    emit '{"type":"result","is_error":false,"duration_api_ms":1,"num_turns":2,"result":"STARTED"}'
    sleep 3
    emit '{"type":"system","subtype":"background_tasks_changed","tasks":[]}'
    emit '{"type":"system","subtype":"init"}'
    emit '{"type":"result","is_error":false,"duration_api_ms":1,"num_turns":2,"result":"FIN"}'
    exit 0 ;;
  zero_then_work)  # result à 0 tour (notifications orphelines), puis 4 s de vrai travail
    emit '{"type":"result","is_error":false,"duration_api_ms":0,"num_turns":0,"result":""}'
    emit '{"type":"system","subtype":"init"}'
    for i in 1 2 3 4; do sleep 1; emit '{"type":"assistant","message":{"content":[]}}'; done
    emit '{"type":"result","is_error":false,"duration_api_ms":1,"num_turns":4,"result":"Fait."}'
    exit 0 ;;
  leftover)        # vraie fin, mais un processus garde la connexion ouverte
    emit '{"type":"result","is_error":false,"duration_api_ms":1,"num_turns":1,"result":"Fait."}'
    sleep 30 ;;
  bg_forever)      # tâche de fond jamais finie : coupée après BG_WAIT
    emit '{"type":"system","subtype":"background_tasks_changed","tasks":[{"task_id":"b1"}]}'
    emit '{"type":"result","is_error":false,"duration_api_ms":1,"num_turns":1,"result":"En cours."}'
    sleep 30 ;;
  changed)         # frictions 2026-12-21: `commands_changed` (a plugin was installed) after the final result
    emit "$RESULT"; emit "$CHANGED"; emit '{"type":"system","subtype":"ui_log"}'
    sleep 30 ;;
  changed_60)      # more unrelated events than any `tail`
    emit "$RESULT"; for i in $(seq 60); do emit "$CHANGED"; done
    sleep 30 ;;
  chatter)         # events that never stop
    emit "$RESULT"; for i in $(seq 60); do emit "$CHANGED"; sleep 0.5; done ;;
  error_changed)
    emit '{"type":"result","is_error":true,"duration_api_ms":1,"num_turns":1,"result":"boom"}'; emit "$CHANGED"
    sleep 30 ;;
  bg_after)        # background task started after the result, then the turn it wakes up
    emit "$RESULT"; emit "$CHANGED"
    emit '{"type":"system","subtype":"task_started","task_id":"b2","is_backgrounded":true}'
    sleep 5
    emit '{"type":"system","subtype":"task_notification","task_id":"b2","status":"completed"}'
    emit '{"type":"system","subtype":"init"}'
    emit '{"type":"result","is_error":false,"duration_api_ms":1,"num_turns":1,"result":"FIN"}' ;;
  turn_after)      # new turn, busy in a long silent tool, unrelated events in the middle
    emit "$RESULT"; emit "$CHANGED"; emit '{"type":"system","subtype":"init"}'
    emit '{"type":"assistant","message":{"content":[]}}'; emit "$CHANGED"
    sleep 6
    emit '{"type":"result","is_error":false,"duration_api_ms":1,"num_turns":1,"result":"FIN"}' ;;
esac
'''
# `type` nested in the payload of the event: must not be taken for a `user` turn
CHANGED = ev(type="system", subtype="commands_changed", commands=[{"name": "x", "type": "user"}])
RESULT = ev(type="result", is_error=False, duration_api_ms=1, num_turns=1, result="Fait.")


class Wrapper(unittest.TestCase):
    def run_wrapper(self, mode, bg_wait=60):
        d = Path(tempfile.mkdtemp(dir=TMP.name))
        (d / "prompt.txt").write_text("x")
        t0 = time.time()
        env = {k: v for k, v in os.environ.items() if k != "UNIT_STOPS_ALL"}  # set if the test runs inside a local task
        subprocess.run(["sh", "-c", core.WRAPPER, "sh", "sh", "-c", WORKER], timeout=60,
                       env={**env, **core.wrapper_env(d), "GRACE": "1", "BG_WAIT": str(bg_wait), "MODE": mode,
                            "NOISE_WAIT": "3", "RESULT": RESULT, "CHANGED": CHANGED})
        return d, time.time() - t0

    def test_exit_never_read_empty(self):
        """state_of reads `exit` as soon as it exists: empty = "failed". Reading out.json (long on a big one) comes before."""
        shim = Path(tempfile.mkdtemp(dir=TMP.name))
        (shim / "grep").write_text(f"""#!/bin/sh
case "$*" in *is_error*) sleep 1 ;; esac
exec {shutil.which("grep")} "$@"
""")
        (shim / "grep").chmod(0o755)
        path, stop, seen = os.environ["PATH"], threading.Event(), set()

        def watch():
            while not stop.is_set():
                for f in Path(TMP.name).glob("tmp*/exit"):
                    if f not in before:
                        seen.add(f.read_text())
                time.sleep(0.02)
        before = set(Path(TMP.name).glob("tmp*/exit"))
        th = threading.Thread(target=watch)
        th.start()
        os.environ["PATH"] = f"{shim}:{path}"
        try:
            d, _ = self.run_wrapper("leftover")
        finally:
            os.environ["PATH"] = path
            time.sleep(0.1)
            stop.set()
            th.join()
        self.assertEqual(seen, {"0\n"})
        self.assertFalse((d / "exit.tmp").exists())

    def test_waits_for_turn_after_background(self):
        d, _ = self.run_wrapper("bg_then_final")
        self.assertEqual((d / "exit").read_text().strip(), "0")
        self.assertFalse((d / "leftover").exists())
        self.assertEqual(core.read_output(d)["result"], "FIN")

    def test_zero_turn_result_does_not_cut(self):
        d, _ = self.run_wrapper("zero_then_work")
        self.assertFalse((d / "leftover").exists())
        self.assertEqual(core.read_output(d)["result"], "Fait.")

    def test_leftover_still_cut(self):
        d, dt = self.run_wrapper("leftover")
        self.assertTrue((d / "leftover").exists())
        self.assertLess(dt, 15)

    def test_background_forever_cut_after_bg_wait(self):
        d, dt = self.run_wrapper("bg_forever", bg_wait=4)
        self.assertTrue((d / "bg_timeout").exists())
        self.assertLess(dt, 15)

    def test_unrelated_events_after_result_do_not_keep_the_task_open(self):
        modes = {"changed": "0", "changed_60": "0", "chatter": "0", "error_changed": "1"}
        with ThreadPoolExecutor() as pool:
            runs = dict(zip(modes, pool.map(self.run_wrapper, modes)))
        for mode, code in modes.items():
            with self.subTest(mode):
                d, dt = runs[mode]
                self.assertLess(dt, 15)
                self.assertEqual((d / "exit").read_text().strip(), code)
                self.assertTrue((d / "leftover").exists())

    def test_work_after_result_is_not_cut(self):
        modes = ("bg_after", "turn_after")
        with ThreadPoolExecutor() as pool:
            runs = list(pool.map(self.run_wrapper, modes))
        for mode, (d, _) in zip(modes, runs):
            with self.subTest(mode):
                self.assertFalse((d / "leftover").exists())
                self.assertEqual(core.read_output(d)["result"], "FIN")

    def test_settle_and_turn_ended_with_unrelated_events(self):
        old = time.time() - 60
        for after, state, ended in (([CHANGED] * 50, "done", True), ([CHANGED, init()], "running", False),
                                    ([CHANGED, notif("x"), bg("b9")], "running", True),
                                    ([CHANGED, init(), tool(), "x" * 70000, CHANGED], "running", False)):
            d = make_task([init(), tool(), tool_res(), result("Fait."), *after], exit_code=None, result_seen=old)
            os.utime(d / "out.json", (old, old))
            self.assertEqual(core._turn_ended(d), ended, after)
            self.assertEqual(core.state_of(d), state, after)


class WaitAny(unittest.TestCase):
    def test_intermediate_result_not_finished(self):
        home = Path(tempfile.mkdtemp(dir=TMP.name))
        t = home / "tasks" / "a"
        t.mkdir(parents=True)
        (t / "meta.json").write_text("{}")
        (t / "out.json").write_text(bg("b1") + "\n" + result("x") + "\n")
        old = time.time() - 60
        os.utime(t / "out.json", (old, old))
        r = subprocess.run(["timeout", "3", "sh", str(ROOT / "dispatch" / "wait-any.sh"), "1"],
                           env={**os.environ, "DISPATCH_HOME": str(home)}, capture_output=True, text=True)
        self.assertEqual(r.returncode, 124)  # still waiting: background task running
        (t / "out.json").write_text(bg() + "\n" + result("x") + "\n")
        os.utime(t / "out.json", (old, old))
        r = subprocess.run(["timeout", "5", "sh", str(ROOT / "dispatch" / "wait-any.sh"), "1"],
                           env={**os.environ, "DISPATCH_HOME": str(home)}, capture_output=True, text=True)
        self.assertIn("Tasks finished: a", r.stdout)

    def test_unrelated_events_after_result(self):
        for after, finished in (([CHANGED] * 50, True), ([CHANGED, init()], False), ([CHANGED, bg("b1")], False)):
            home = Path(tempfile.mkdtemp(dir=TMP.name))
            t = home / "tasks" / "a"
            t.mkdir(parents=True)
            (t / "meta.json").write_text("{}")
            (t / "out.json").write_text("\n".join([init(), result("x"), *after]) + "\n")
            os.utime(t / "out.json", (time.time() - 60,) * 2)
            r = subprocess.run(["timeout", "2", "sh", str(ROOT / "dispatch" / "wait-any.sh"), "1"],
                               env={**os.environ, "DISPATCH_HOME": str(home)}, capture_output=True, text=True)
            self.assertEqual("Tasks finished: a" in r.stdout, finished, after[-1])

    def test_same_end_rule_as_the_wrapper(self):
        prog = re.compile(r"  LC_ALL=C awk '\n.*?END \{.*?\}' ", re.S)
        a = prog.search(core.WRAPPER)
        self.assertIsNotNone(a)
        self.assertEqual(a.group(), prog.search((ROOT / "dispatch" / "wait-any.sh").read_text()).group())

    @unittest.skipUnless(shutil.which("flock"), "flock absent")
    def test_un_seul_a_la_fois(self):
        """Frictions 2026-12-08: a second wait-any exits at once and names the one already running."""
        home = Path(tempfile.mkdtemp(dir=TMP.name))
        t = home / "tasks" / "a"
        t.mkdir(parents=True)
        (t / "meta.json").write_text("{}")  # running: no exit, no out.json
        env = {**os.environ, "DISPATCH_HOME": str(home)}
        first = subprocess.Popen(["sh", str(ROOT / "dispatch" / "wait-any.sh"), "1"], env=env,
                                 stdout=subprocess.PIPE, text=True)
        try:
            for _ in range(50):
                if (home / "wait-any.lock.pid").exists():
                    break
                time.sleep(0.1)
            r = subprocess.run(["timeout", "5", "sh", str(ROOT / "dispatch" / "wait-any.sh"), "1"], env=env,
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0)
            self.assertIn(f"wait-any already running (pid {first.pid})", r.stdout)
            self.assertIsNone(first.poll())  # the first one keeps waiting
            (t / "exit").write_text("0")
            out, _ = first.communicate(timeout=10)
            self.assertIn("Tasks finished: a", out)
        finally:
            if first.poll() is None:
                first.kill()
        # Lock released with its process: a new one waits normally
        r = subprocess.run(["timeout", "3", "sh", str(ROOT / "dispatch" / "wait-any.sh"), "1"], env=env,
                           capture_output=True, text=True)
        self.assertIn("No task running.", r.stdout)
        self.assertNotIn("already running", r.stdout)


if __name__ == "__main__":
    unittest.main()
