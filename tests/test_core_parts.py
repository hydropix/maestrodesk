"""Parts of core.py (`_part`, docs/architecture.md#parts-of-corepy) loaded by the real server.py on a copy of dispatch/:
part changed then core.py touched, failing part, core.py arrived before its part, live siblings; then the same server
on a folder updated by the real `maestro engine --install` (class Install).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_core_parts (Linux: fcntl; mcp for server.py)."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import contextlib
import importlib.util
import inspect
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="core-parts-test-")
os.environ["DISPATCH_HOME"] = TMP.name + "/home"
os.environ["MAESTRO_PROMPTS"] = str(ROOT / "prompts")
os.environ["MAESTRO_I18N"] = str(ROOT / "i18n")
os.environ["MAESTRO_INSTANCE"] = TMP.name + "/no-instance"
HAS_MCP = importlib.util.find_spec("mcp") is not None
WIN = {"shell": "cmd"}


class Served(unittest.TestCase):
    """A copy of dispatch/ (self.engine) and the server.py of that copy."""
    def setUp(self):
        self.engine = Path(tempfile.mkdtemp(dir=TMP.name)) / "dispatch"
        shutil.copytree(ROOT / "dispatch", self.engine, ignore=shutil.ignore_patterns("__pycache__"))
        self.ours = {p.stem for p in self.engine.glob("*.py")}
        saved = {n: sys.modules.pop(n, None) for n in self.ours}
        path, code = list(sys.path), os.environ.get("DISPATCH_CODE")
        os.environ["DISPATCH_CODE"] = str(self.engine)

        def back():
            sys.path[:] = path
            os.environ.pop("DISPATCH_CODE")
            if code is not None:
                os.environ["DISPATCH_CODE"] = code
            for n, m in saved.items():
                sys.modules.pop(n, None)
                if m is not None:
                    sys.modules[n] = m
        self.addCleanup(back)
        self.tick = 0

    def start(self):
        """server.py as the MCP server runs it; its first load of core.py happens here."""
        spec = importlib.util.spec_from_file_location("server_under_test", self.engine / "server.py")
        self.server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.server)
        return self.call()[0]

    def call(self):
        """What a tool call gets: (core module, warning)."""
        with contextlib.redirect_stderr(io.StringIO()):
            return self.server.core()

    def touch(self, name="core"):
        self.tick += 5  # coarse dates (Windows disk under WSL)
        p = self.engine / f"{name}.py"
        st = p.stat()
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + self.tick * 1_000_000_000))

    def edit(self, name, old, new):
        p = self.engine / f"{name}.py"
        text = p.read_text(encoding="utf-8")
        self.assertEqual(text.count(old), 1, old)
        p.write_text(text.replace(old, new), encoding="utf-8")


@unittest.skipUnless(HAS_MCP and sys.platform != "win32", "server.py needs mcp (dispatch venv) and Linux")
class Parts(Served):
    GIVEN = ("producer_account", "check_model", "check_effort", "card_lineage", "_inherit_effort")  # to quota_routing

    def test_every_name_is_still_in_core(self):
        core = self.start()
        for name in ("TASK_MARK", "STOP_TIMEOUT", "MARK_OK", "STOP_PS", "STOP_SH", "stop_marks", "stop_command", "parse_stop",
                     "JOB_CS", "win_arg", "job_launcher", "remote_command"):
            self.assertIs(getattr(core, name), getattr(sys.modules["remote_cmd"], name), name)
            self.assertIs(getattr(self.server, name), getattr(core, name), name)
        for name in ("DENIAL_TARGET_KEYS", "DENIALS_SHOWN", "DENIAL_REASON_MAX", "DENIAL_BOILERPLATE", "DENIAL_COMMAND",
                     "DENIAL_DELETES", "USAGE_CHUNK", "_DENIAL_CACHE", "_denial_target", "_tool_result_text", "_denial_line",
                     "_denial_reason", "permission_denials", "denials_flag", "denials_lines"):
            self.assertIs(getattr(core, name), getattr(sys.modules["denials"], name), name)
            self.assertIs(getattr(self.server, name), getattr(core, name), name)
        for name in ("DESK_LOG", "MEET_QUIET", "BOX_KINDS", "POSTIT_ACTIONS", "MINDMAP_ACTIONS", "desk_url", "desk_log",
                     "desk_headers", "bureau_call", "meeting_activity", "desk_push", "desk_show", "desk_close", "desk_status",
                     "_postit_line", "postit", "_mindmap_outline", "_mindmap_live", "mindmap"):
            self.assertIs(getattr(core, name), getattr(sys.modules["desk_tools"], name), name)
            if name not in ("desk_show", "desk_close", "desk_status", "postit", "mindmap"):  # server.py: its own tools
                self.assertIs(getattr(self.server, name), getattr(core, name), name)
        for name in ("QUESTION_LINE", "FILE_START", "OPTION_LINE", "FENCE", "question_of", "RESULT_MAX", "question_start",
                     "cut_report", "BLOCK_LINE", "RESUME_LINE", "_BLOCK_BYTES", "DONE_TAG", "BLOCK_ACTION_MAX",
                     "_block_marks", "_scan_block", "blocked_of", "blocked_text", "_jsonl"):
            self.assertIs(getattr(core, name), getattr(sys.modules["reports"], name), name)
            self.assertIs(getattr(self.server, name), getattr(core, name), name)
        for name in ("HOME", "CONFIG", "TASKS", "OUTPUTS", "load_config", "save_config", "task_dir", "read_meta",
                     "write_meta"):
            self.assertIs(getattr(core, name), getattr(sys.modules["task_store"], name), name)
            self.assertIs(getattr(self.server, name), getattr(core, name), name)
        for name in ("_OUT_CACHE", "OUT_CACHE_MAX", "OUT_CHUNK", "_lines_back", "_result_obj", "read_output", "run_model"):
            self.assertIs(getattr(core, name), getattr(sys.modules["stream_out"], name), name)
            self.assertIs(getattr(self.server, name), getattr(core, name), name)
        for name in ("MODEL_ALIASES", "MODEL_CURRENT", "MODEL_VERSION", "CACHE_SWITCH_MIN", "CACHE_TAIL", "INPUT_PRICE",
                     "_setting", "cache_ttl", "model_family", "model_version", "context_window", "last_context",
                     "TOKEN_WEIGHT", "USAGE_KINDS", "_USAGE_CACHE", "USAGE_CACHE_MAX", "_tok", "_tok_sum", "_tok_minus",
                     "_tok_weight", "_usage_line", "stream_usage", "_model_usage", "_parent_result", "task_usage",
                     "HEAVY_CONTEXT", "session_age", "model_switch", "cold_cost", "hot_cost", "heavy_context_warning",
                     "_usd", "cache_switch_warning", "cost_guard"):
            self.assertIs(getattr(core, name), getattr(sys.modules["token_usage"], name), name)
            self.assertIs(getattr(self.server, name), getattr(core, name), name)
        for name in ("MAESTRO_DIR", "METRICS", "METRICS_FRESH", "REACH_TIMEOUT", "metrics_of", "ssh_target", "tcp_reachable",
                     "same_repo", "unreachable_error", "reach_check", "GIB", "memory_state", "_gb", "memory_check",
                     "memory_note", "secret_note", "check_dir"):
            self.assertIs(getattr(core, name), getattr(sys.modules["machine_state"], name), name)
            self.assertIs(getattr(self.server, name), getattr(core, name), name)
        for name in ("WORKER_ENV", "BG_TOOLS", "TASK_DENIED", "_proc_stat", "launcher_id", "_on_host", "GRACE", "BG_WAIT",
                     "PENDING_WAIT", "NOISE_WAIT", "WRAPPER", "LOCAL_PATH", "NO_STDIO", "user_bus_env", "clean_env",
                     "wrapper_env", "launch_local", "SSH_ALIVE", "launch_remote", "stop_worker", "remote_stop", "stop_remote"):
            self.assertIs(getattr(core, name), getattr(sys.modules["runner"], name), name)
            self.assertIs(getattr(self.server, name), getattr(core, name), name)
        for name in ("BG_DONE", "NEW_TURN", "CONTINUES", "TRAILER", "last_paragraph", "scan_stream", "interruption_cause",
                     "interruption_of", "quota_of", "_alive", "_launcher_alive", "LOST_GRACE", "launcher_lost", "settle",
                     "state_of", "SessionBusy", "NotQueued", "_LaunchLock", "_in_queue", "session_task", "session_last"):
            self.assertIs(getattr(core, name), getattr(sys.modules["task_state"], name), name)
            self.assertIs(getattr(self.server, name), getattr(core, name), name)
        for name in ("attachment_list", "attachment_files"):
            self.assertIs(getattr(core, name), getattr(sys.modules["handed_files"], name), name)
            self.assertIs(getattr(self.server, name), getattr(core, name), name)
        for name in ("LOST_WATCH", "link_lost", "release", "lost_workers", "release_before", "released_note"):
            self.assertIs(getattr(core, name), getattr(sys.modules["lost_workers"], name), name)
            self.assertIs(getattr(self.server, name), getattr(core, name), name)
        for name in ("MEETINGS", "MEETING_DENIED", "MEETING_ALLOWED", "MEETING_STATES", "MEETING_TEXT_MAX",
                     "meeting_args", "MEETING_BRIEF", "MEETING_EXTRA", "MEETING_ADDED", "MEETING_START",
                     "MEETING_CONCLUDE", "meeting_dir", "read_meeting", "write_meeting", "meeting_lock", "turn_dir",
                     "turn_state", "extra_dirs", "dirs_text", "check_extra", "launch_turn", "_last_turn_state",
                     "meeting_open", "meeting_say", "meeting_add_project", "meeting_conclude", "meeting_stop",
                     "meeting_end", "meeting_set_archived", "meeting_settle", "meeting_notice", "stream_view",
                     "meeting_detail", "meeting_summary", "meeting_list", "DISPATCH_PATH", "meeting_unreadable",
                     "open_meeting", "meeting_add", "meeting_archive", "meetings", "end_meeting", "desk_view"):
            self.assertIs(getattr(core, name), getattr(sys.modules["meeting_tools"], name), name)
            if name not in ("open_meeting", "meetings", "end_meeting", "desk_view"):  # server.py: its own tools
                self.assertIs(getattr(self.server, name), getattr(core, name), name)
        for name in ("SLIP_MAX", "SLIP_WRAP", "SLIP_WRAP_USER", "SLIP_LATE", "_inbox_line", "_InboxLock", "_replays",
                     "slip_text", "slips_of", "slips_flag", "slips_lines", "live_task", "slip", "slip_reply", "_mark_sent",
                     "late_slips", "NUDGE_BY", "_nudge_marks", "nudge_of", "_turn_ended", "nudge_sweep", "chain_of",
                     "chain_note", "subagent_flag"):
            self.assertIs(getattr(core, name), getattr(sys.modules["slips"], name), name)
            self.assertIs(getattr(self.server, name), getattr(core, name), name)
        self.assertIs(core._slip_flush, sys.modules["slips"].slip_flush)  # core.slip_flush(task_id) gives it _follow
        self.assertEqual(str(inspect.signature(core.TOOLS["slip_flush"])), "(task_id: str) -> str | None")
        self.assertTrue(core.TOOLS["slip_flush"].__doc__)
        for name in ("_open_loops", "account_of", "freeze_check", "_quota_guard", "_quota_budget", "running_specs", "budget",
                     "running_by_account", "DEFAULT_TWINS", "QUEUE_RETRY", "REROUTE_RULE", "obsolete_of",
                     "obsolete_successor", "obsolete_check", "twins_of", "twins", "new_task_id", "queued_tasks", "_unity_key",
                     "unity_blocker", "_can_launch", "quota_route", "enqueue", "queue_text", "_update_queued",
                     "SURVIVAL_RESUME", "survival_state", "survival_block", "survival_cut", "survival_sweep",
                     "_reroute_prompt"):
            self.assertIs(getattr(core, name), getattr(sys.modules["quota_routing"], name), name)
            self.assertIs(getattr(self.server, name), getattr(core, name), name)
        self.assertIs(core._start_queued, sys.modules["quota_routing"].start_queued)  # core.start_queued gives launch, resume
        self.assertIs(core._dequeue, sys.modules["quota_routing"].dequeue)  # core.dequeue gives start_queued
        self.assertEqual(str(inspect.signature(core.start_queued)), "(task_id: str) -> str")
        self.assertEqual(str(inspect.signature(core.dequeue)), "(start=None, now: float | None = None, stop=None) -> list[str]")
        for part, name in (("meeting_tools", "obsolete_check"), ("meeting_tools", "survival_block"),
                           ("slips", "freeze_check"), ("slips", "survival_block"),
                           *(("quota_routing", n) for n in self.GIVEN)):  # the other way: given to the part
            self.assertIs(getattr(sys.modules[part], name), getattr(core, name), name)

    def test_reload_keeps_lock_and_paths(self):
        """A call still in the old core.py and one in the new: same launch lock, same folders; caches start empty."""
        import fcntl
        old = self.start()
        old._OUT_CACHE["left"] = 1
        with old._LaunchLock():
            self.touch()
            core, warn = self.call()
            self.assertEqual(warn, "")
            self.assertIsNot(core._LaunchLock, old._LaunchLock)
            with open(core.TASKS / "locks" / "launch.lock") as f:
                self.assertRaises(BlockingIOError, fcntl.flock, f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with core._LaunchLock():  # free again, and held by the new one
            with open(old.TASKS / "locks" / "launch.lock") as f:
                self.assertRaises(BlockingIOError, fcntl.flock, f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        box = old.TASKS / "1230-000000-lock"  # mailbox of a task: same rule
        box.mkdir(exist_ok=True)
        for one, other in ((old, core), (core, old)):
            with one._InboxLock(box), open(other._InboxLock(box).path) as f:
                self.assertRaises(BlockingIOError, fcntl.flock, f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for name in ("HOME", "CONFIG", "TASKS", "OUTPUTS", "METRICS", "MAESTRO_DIR", "LOCAL_PATH", "WRAPPER"):
            self.assertEqual(getattr(core, name), getattr(old, name), name)
        self.assertEqual(core._OUT_CACHE, {})
        self.assertEqual(old._OUT_CACHE, {"left": 1})
        # the parts read each other's new version
        self.assertIs(sys.modules["task_state"].stop_worker, core.stop_worker)
        self.assertIsNot(core.stop_worker, old.stop_worker)
        self.assertIs(old.settle.__globals__["stop_worker"], old.stop_worker)
        for mod in (old, core):  # a message in progress in the old version keeps the rules of the old version
            self.assertIs(mod.slip.__globals__["freeze_check"], mod.freeze_check)
            self.assertIs(mod.slip.__globals__["survival_block"], mod.survival_block)
            self.assertIs(mod.slip_flush.__globals__["_slip_flush"], mod._slip_flush)
            self.assertIs(mod.slip_flush.__globals__["_follow"], mod._follow)
            for name in self.GIVEN:  # same for a pass of the queue
                self.assertIs(mod.quota_route.__globals__[name], getattr(mod, name), name)
            for name in ("quota_route", "queued_tasks", "_LaunchLock", "_quota_guard", "survival_state", "meeting_stop"):
                self.assertIs(mod._dequeue.__globals__[name], getattr(mod, name), name)
            for name in ("_start_queued", "_dequeue", "start_queued", "launch", "resume"):
                self.assertIs(mod.dequeue.__globals__[name], getattr(mod, name), name)

    def test_part_changed_then_core_touched(self):
        """Even at the same size and within the same second: no .pyc is read."""
        old = self.start()
        self.edit("remote_cmd", 'TASK_MARK = "MAESTRO_TASK"', 'TASK_MARK = "MAESTRO_MARK"')
        core, warn = self.call()
        self.assertIs(core, old)  # server.py only watches core.py
        self.touch()
        core, warn = self.call()
        self.assertEqual((core.TASK_MARK, warn), ("MAESTRO_MARK", ""))
        self.assertEqual(core.stop_marks("1208-131759-298b", None), ["MAESTRO_MARK=1208-131759-298b"])
        self.assertEqual(old.stop_marks("1208-131759-298b", None), ["MAESTRO_TASK=1208-131759-298b"])  # a call in progress

    def test_failing_part_keeps_the_old_version(self):
        for bad in ("this is not python\n", "raise RuntimeError('broken')\n", "raise SystemExit(3)\n"):
            with self.subTest(bad):
                old = self.start()
                part, text = sys.modules["remote_cmd"], (self.engine / "remote_cmd.py").read_text(encoding="utf-8")
                (self.engine / "remote_cmd.py").write_text(text + bad, encoding="utf-8")
                self.touch()
                if "SystemExit" in bad:  # server.py only catches Exception
                    self.assertRaises(SystemExit, self.call)
                else:
                    core, warn = self.call()
                    self.assertIs(core, old)
                    self.assertTrue(warn)
                self.assertIs(sys.modules["remote_cmd"], part)
                (self.engine / "remote_cmd.py").write_text(text, encoding="utf-8")
                self.touch()
                core, warn = self.call()
                self.assertIsNot(core, old)
                self.assertEqual(warn, "")

    def test_second_part_fails_the_first_goes_back(self):
        """Every part goes back, and one that did not exist before is gone."""
        old = self.start()
        part = sys.modules["remote_cmd"]
        self.addCleanup(sys.modules.pop, "part_two", None)
        (self.engine / "part_two.py").write_text("import remote_cmd\nX = remote_cmd.TASK_MARK\nraise RuntimeError('broken')\n",
                                                 encoding="utf-8")
        self.edit("core", '\n_part("remote_cmd")\n', '\n_part("remote_cmd")\n_part("part_two")\n')
        self.touch()
        core, warn = self.call()
        self.assertIs(core, old)
        self.assertIn("broken", warn)
        self.assertIs(sys.modules["remote_cmd"], part)
        self.assertNotIn("part_two", sys.modules)
        # repaired: it sees the part loaded just before it, not the old one
        (self.engine / "part_two.py").write_text("import remote_cmd\n", encoding="utf-8")
        self.touch()
        core, warn = self.call()
        self.assertEqual(warn, "")
        self.assertIsNot(sys.modules["remote_cmd"], part)
        self.assertIs(sys.modules["part_two"].remote_cmd, sys.modules["remote_cmd"])

    def test_core_arrives_before_its_part(self):
        old = self.start()
        (self.engine / "part_new.py").unlink(missing_ok=True)
        self.addCleanup(sys.modules.pop, "part_new", None)
        self.edit("core", '\n_part("remote_cmd")\n', '\n_part("remote_cmd")\n_part("part_new")\nfrom part_new import NEW\n')
        self.touch()
        core, warn = self.call()
        self.assertIs(core, old)
        self.assertIn("part_new", warn)
        (self.engine / "part_new.py").write_text("NEW = 1\n", encoding="utf-8")
        core, warn = self.call()
        self.assertIs(core, old)  # the failure is remembered: hence core.py last, or touched (deploy.sh)
        self.assertTrue(warn)
        self.touch()
        core, warn = self.call()
        self.assertEqual((core.NEW, warn), (1, ""))

    def test_live_siblings(self):
        """A part follows a sibling that changes alone; ours, not the one of another folder of sys.path."""
        other = Path(tempfile.mkdtemp(dir=TMP.name))
        (other / "i18n.py").write_text("raise RuntimeError('i18n of another folder')\n", encoding="utf-8")
        core = self.start()
        sys.path.insert(0, str(other))
        sys.modules.pop("i18n")
        self.touch()
        core, warn = self.call()
        self.assertEqual(warn, "")
        self.assertEqual(Path(sys.modules["i18n"].__file__).parent, self.engine)
        with (self.engine / "i18n.py").open("a", encoding="utf-8") as fh:
            fh.write("\n\ndef t(key, *a):\n    return 'new ' + key\n")
        self.touch("i18n")
        core.SIBLING_CHECK_S = 0
        with self.assertRaises(ValueError) as e:
            core.stop_marks("a b", None)
        self.assertEqual(str(e.exception), "new core.marque_d_arret_invalide")

    def test_a_name_of_the_part_is_not_replaced(self):
        """Only modules are replaced by the live siblings, not a variable that has the name of one."""
        self.start()
        with (self.engine / "remote_cmd.py").open("a", encoding="utf-8") as fh:
            fh.write("\nguard = 'mine'\n")
        self.touch()
        self.assertEqual(self.call()[1], "")
        self.assertEqual(sys.modules["remote_cmd"].guard, "mine")


@unittest.skipUnless(HAS_MCP and sys.platform != "win32", "server.py needs mcp (dispatch venv) and Linux")
class Install(Served):
    """`maestro engine --install` (install.sh, `maestro update`) under a running server.py: docs/install.md."""
    CALL = '\n_part("remote_cmd")\n'

    def setUp(self):
        super().setUp()
        self.home, self.clone = self.engine.parent, Path(tempfile.mkdtemp(dir=TMP.name))
        for d in ("bin", "dispatch", "prompts", "i18n"):
            shutil.copytree(ROOT / d, self.clone / d, ignore=shutil.ignore_patterns("__pycache__"))
        (self.home / "maestro").mkdir()
        (self.home / "maestro" / "CLAUDE.md").write_text("mine\n", encoding="utf-8")  # not generated
        self.addCleanup(sys.modules.pop, "part_new", None)
        self.install()
        for i, p in enumerate(sorted(self.engine.glob("*.py"))):  # installed long ago, core.py last
            at = 1_700_000_000 + (100 if p.name == "core.py" else i)
            os.utime(p, (at, at))

    def install(self, ok=True):
        env = {**os.environ, "HOME": str(self.home)}
        env.pop("MAESTRO_ENGINE", None)
        r = subprocess.run([sys.executable, str(self.clone / "bin" / "maestro"), "engine", "--install"], env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode == 0, ok, r.stdout + r.stderr)
        return r.stdout

    def upstream(self, name, old, new):
        p = self.clone / "dispatch" / name
        text = p.read_text(encoding="utf-8") if p.exists() else ""
        self.assertIn(old, text)
        p.write_text(text.replace(old, new, 1) if old else text + new, encoding="utf-8")

    def cut_at(self, name):
        """The next install stops when it reaches this file, as if killed there; returns what lifts it."""
        d = self.engine / f"{name}.maestro-new"
        d.mkdir()
        return d.rmdir

    def date(self):
        return (self.engine / "core.py").stat().st_mtime_ns

    def new_mark(self):
        self.upstream("remote_cmd.py", 'TASK_MARK = "MAESTRO_TASK"', 'TASK_MARK = "MAESTRO_MARK"')

    def test_part_changed_alone(self):
        old, content = self.start(), (self.engine / "core.py").read_bytes()
        self.new_mark()
        out = self.install()
        core, warn = self.call()
        self.assertEqual((core.TASK_MARK, warn), ("MAESTRO_MARK", ""))
        self.assertIsNot(core, old)
        self.assertIn("core.py: date refreshed", out)
        self.assertEqual((self.engine / "core.py").read_bytes(), content)
        at = self.date()  # once is enough
        self.assertNotIn("date refreshed", self.install())
        self.assertEqual(self.date(), at)

    def test_core_dated_in_the_future(self):
        """The clock was ahead at the last install: the copied part is older than core.py."""
        at = self.engine.stat().st_mtime + 86400
        os.utime(self.engine / "core.py", (at, at))
        self.start()
        self.new_mark()
        self.install()
        self.assertEqual(self.call()[0].TASK_MARK, "MAESTRO_MARK")

    def test_nothing_to_reload(self):
        """Same version again, or another file of dispatch/: core.py is left alone."""
        old, at = self.start(), self.date()
        self.assertIn("engine: 0 file(s) copied", self.install())
        self.upstream("wait-any.sh", "", "\n# changed\n")
        self.assertIn("engine: 1 file(s) copied", self.install())
        self.assertEqual(self.date(), at)
        self.assertIs(self.call()[0], old)

    def test_core_and_its_new_part_cut_before_the_part(self):
        """core.py never arrives before what it needs: the old version stays, without a warning, until the next install."""
        old = self.start()
        self.upstream("core.py", self.CALL, self.CALL + '_part("part_new")\nfrom part_new import NEW\n')
        self.upstream("part_new.py", "", "NEW = 1\n")
        lift = self.cut_at("part_new.py")
        self.install(ok=False)
        core, warn = self.call()
        self.assertEqual(warn, "")
        self.assertIs(core, old)
        lift()
        self.install()
        core, warn = self.call()
        self.assertEqual((core.NEW, warn), (1, ""))

    def test_core_is_the_last_file(self):
        """Everything else is in place when core.py arrives: siblings, prompts and texts too."""
        self.upstream("core.py", "", "\n# changed\n")
        for p in ("dispatch/settings.py", "prompts/worker/en.md", "i18n/fr.json"):
            with (self.clone / p).open("a", encoding="utf-8") as fh:
                fh.write("\n")
        self.cut_at("core.py")
        self.install(ok=False)
        for p, dst in (("dispatch/settings.py", "settings.py"), ("prompts/worker/en.md", "prompts/worker/en.md"),
                       ("i18n/fr.json", "i18n/fr.json")):
            self.assertEqual((self.engine / dst).read_bytes(), (self.clone / p).read_bytes(), p)

    def test_cut_between_the_part_and_the_date(self):
        """The part is in place, core.py not dated yet: the next install has no part to copy and must still do it."""
        old = self.start()
        self.new_mark()
        self.upstream("zz.txt", "", "a file after the part\n")
        lift = self.cut_at("zz.txt")
        self.install(ok=False)
        self.assertIn("MAESTRO_MARK", (self.engine / "remote_cmd.py").read_text(encoding="utf-8"))
        self.assertIs(self.call()[0], old)
        lift()
        self.install()
        core, warn = self.call()
        self.assertEqual((core.TASK_MARK, warn), ("MAESTRO_MARK", ""))


if __name__ == "__main__":
    unittest.main()
