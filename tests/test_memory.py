"""Reservable memory (docs/memory.md): probe (Windows through a fake ssh, Linux through /proc values), warning at launch,
refusal of the tasks declared `loads_model` only, unknown reading never blocking, flag kept by the queue and the
follow-ups. Constants of the WRAPPER: one source, passed whole by every launch.
Run: python3 -m unittest tests.test_memory (Linux: fcntl; no network)."""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="memory-test-")
os.environ["DISPATCH_HOME"] = TMP.name
spec = importlib.util.spec_from_file_location("core_memory", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
follow_parts(core)
GIB = 2 ** 30


def reading(free=None, age=20, total=100, **kw):
    m = {"at": time.time() - age, "ram": {"used": 10 * GIB, "total": 64 * GIB}, **kw}  # RAM always looks free
    if free is not None:
        m["commit"] = {"used": (total - free) * GIB, "total": total * GIB}
    return m


def write_metrics(**machines):
    core.METRICS.write_text(json.dumps({"machines": machines}), encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        core.save_config({
            "machines": {"pc": {"host": "pc", "shell": "cmd", "claude": "claude"},
                         "pc2": {"host": "pc2", "shell": "cmd", "claude": "claude"},
                         "host": {"host": "local", "shell": "posix", "claude": "claude", "transport": "local"}},
            "projects": {"alpha": {"machine": "pc", "path": r"C:\src\alpha", "notes": ""},
                         "alpha-two": {"machine": "pc2", "path": r"C:\src\alpha", "notes": ""},
                         "desk": {"machine": "host", "path": "/src/desk", "notes": ""}}})
        self.popen = []

        def popen(cmd, **kw):
            self.popen.append((cmd, kw))
            return mock.Mock(pid=999999)
        for p in (mock.patch.object(core, "check_dir", lambda *a, **k: ("ok", "")),
                  mock.patch.object(core, "tcp_reachable", lambda *a, **k: True),
                  mock.patch.object(core.subprocess, "Popen", popen)):
            p.start()
            self.addCleanup(p.stop)

    def tid(self, out):
        return re.search(r"\d{4}-\d{6}-\w{4}", out).group()

    def meta(self, tid):
        return core.read_meta(core.task_dir(tid))


class Launch(Base):
    def test_enough_memory_says_nothing(self):
        write_metrics(pc=reading(free=40))
        out = core.run_task("alpha", "x", loads_model=True)
        self.assertNotIn("memory", out)
        meta = self.meta(self.tid(out))
        self.assertTrue(meta["loads_model"])
        self.assertNotIn("memory", meta)

    def test_low_memory_starts_with_a_visible_warning(self):
        write_metrics(pc=reading(free=3))
        out = core.run_task("alpha", "x")
        self.assertIn("⚠ memory: pc can only reserve 3.0 GB", out)
        self.assertEqual(len(self.popen), 1)
        tid = self.tid(out)
        self.assertIn("[low memory at start: 3.0 GB reservable]", core.tasks())
        self.assertIn("only 3.0 GB can still be reserved", (core.task_dir(tid) / "prompt.txt").read_text(encoding="utf-8"))

    def test_model_refused_and_nothing_launched(self):
        write_metrics(pc=reading(free=12), pc2=reading(free=50))
        before = set(core.TASKS.iterdir())
        with self.assertRaises(ValueError) as e:
            core.run_task("alpha", "x", loads_model=True)
        for part in ("REFUSED", "pc can only reserve 12.0 GB", "minimum 16.0 GB", "alpha-two (pc2)"):
            self.assertIn(part, str(e.exception))
        self.assertEqual(self.popen, [])
        self.assertEqual(set(core.TASKS.iterdir()), before)
        self.assertNotIn("memory", core.run_task("alpha", "x"))  # 12 GB: an ordinary task, no warning

    def test_accepted_model_is_not_told_to_load_nothing(self):
        cfg = core.load_config()
        cfg["machines"]["pc"]["memory_model_gb"] = 2  # small PC: under the warning threshold
        core.save_config(cfg)
        write_metrics(pc=reading(free=3))
        out = core.run_task("alpha", "x", loads_model=True)
        self.assertIn("⚠ memory: pc can only reserve 3.0 GB", out)
        self.assertIn("The task may load it", out)
        self.assertNotIn("Do not load any AI model",
                         (core.task_dir(self.tid(out)) / "prompt.txt").read_text(encoding="utf-8"))

    def test_prompt_text_is_never_guessed(self):
        write_metrics(pc=reading(free=3))
        core.run_task("alpha", "load the model and run the inference")
        self.assertEqual(len(self.popen), 1)

    def test_unknown_never_blocks(self):
        broken = reading()
        broken["commit"] = {"used": None, "total": "x"}
        for name, m in {"no value": reading(), "stale": reading(free=1, age=3600), "broken": broken,
                        "offline": reading(free=1, offline=True)}.items():
            with self.subTest(name):
                write_metrics(pc=m)
                self.assertIn("was not checked", core.run_task("alpha", "x", loads_model=True))
                self.assertNotIn("memory", core.run_task("alpha", "x"))
        core.METRICS.unlink()
        self.assertIn("was not checked", core.run_task("alpha", "x", loads_model=True))

    def test_thresholds(self):
        write_metrics(pc=reading(free=12))
        cfg = core.load_config()
        self.assertEqual(core.memory_state(cfg, "pc")["state"], "ok")
        self.assertEqual(core.memory_state({**cfg, "memory_warn_gb": 13}, "pc")["state"], "low")
        core.memory_check({**cfg, "memory_model_gb": 0}, "alpha", True)  # 0 = off
        cfg["machines"]["pc"]["memory_model_gb"] = 10  # the machine's own value wins
        core.memory_check({**cfg, "memory_model_gb": 64}, "alpha", True)
        self.assertEqual(core.memory_state({**cfg, "memory_warn_gb": "bad"}, "pc")["state"], "unknown")

    def test_old_settings_module(self):
        write_metrics(pc=reading(free=3))
        real = core.settings.get

        def old(key, cfg=None):
            if key.startswith("memory_"):
                raise KeyError(key)
            return real(key, cfg)
        with mock.patch.object(sys.modules["settings"], "get", old):
            self.assertEqual(core.memory_state(core.load_config(), "pc")["state"], "low")


class Continuation(Base):
    def start(self):
        write_metrics(pc=reading(free=40))
        tid = self.tid(core.run_task("alpha", "x", loads_model=True))
        write_metrics(pc=reading(free=12))
        return tid

    def finish(self, tid):
        (core.task_dir(tid) / "exit").write_text("0")

    def test_follow_up_inherits_or_lifts(self):
        tid = self.start()
        self.finish(tid)
        with self.assertRaises(ValueError) as e:
            core.follow_up(tid, "again")
        self.assertIn("REFUSED", str(e.exception))
        with self.assertRaises(ValueError):
            core.resume(tid, "from the desk")
        text, new = core._follow(tid, "write the summary", loads_model=False)
        self.assertNotIn("loads_model", self.meta(new))

    def test_injected_message(self):
        tid = self.start()
        with mock.patch.object(core, "live_task", lambda t: tid), \
                mock.patch.object(core, "slip", return_value={"task": tid, "id": "a", "via": "inbox"}) as slip:
            core.follow_up(tid, "a detail")
            self.assertEqual(slip.call_count, 1)
            with self.assertRaises(ValueError):
                core.follow_up(tid, "load another model", loads_model=True)
            self.assertEqual(slip.call_count, 1)

    def test_injected_declaration_is_kept(self):
        write_metrics(pc=reading(free=40))
        tid = self.tid(core.run_task("alpha", "x"))
        core.METRICS.unlink()
        with mock.patch.object(core, "live_task", lambda t: tid):
            self.assertIn("was not checked", core.follow_up(tid, "load a model", loads_model=True))
        self.finish(tid)  # never read: relaunched by dispatch, still declared
        write_metrics(pc=reading(free=12))
        with self.assertRaises(ValueError) as e:
            core.slip_flush(tid)
        self.assertIn("REFUSED", str(e.exception))
        self.assertEqual(len(core.late_slips(core.task_dir(tid))), 1)  # not lost

    def queue(self, **kw):
        return core.enqueue(core.load_config(), "run", "alpha", "x", {"account": "a", "why": "w"}, **kw)

    def test_queue_checks_at_start(self):
        write_metrics(pc=reading(free=12))
        plain, model, later = self.queue(), self.queue(loads_model=True), self.queue(loads_model=True)
        core.start_queued(plain)
        self.assertEqual(len(self.popen), 1)
        core.start_queued(model)
        self.assertEqual(len(self.popen), 1)
        self.assertEqual(core.state_of(core.task_dir(model)), "failed")
        self.assertIn("REFUSED", (core.task_dir(model) / "err.log").read_text(encoding="utf-8"))
        write_metrics(pc=reading(free=40))
        core.start_queued(later)
        self.assertTrue(self.meta(later)["loads_model"])
        self.assertEqual(len(self.popen), 2)


class WrapperConstants(Base):
    NAMES = ("GRACE", "BG_WAIT", "PENDING_WAIT", "NOISE_WAIT")

    def setUp(self):
        super().setUp()
        self.want = {}
        for i, n in enumerate(self.NAMES):  # values found nowhere else: a second source would show
            self.want[n] = str(7001 + i)
            p = mock.patch.object(core, n, 7001 + i)
            p.start()
            self.addCleanup(p.stop)

    def check(self, env):
        self.assertEqual({n: env.get(n) for n in self.NAMES}, self.want)

    def test_script_has_no_value_of_its_own(self):
        used = set(re.findall(r"\b(GRACE|[A-Z]+_WAIT)\b", core.WRAPPER))
        self.assertEqual(used, set(self.NAMES))
        self.assertNotRegex(core.WRAPPER, r"\$\{(?:GRACE|[A-Z]+_WAIT):?[-=]")
        self.check(core.wrapper_env(Path("/x")))

    def test_task_over_ssh(self):
        write_metrics(pc=reading(free=40))
        core.run_task("alpha", "x")
        self.check(self.popen[0][1]["env"])

    def test_meeting_turn(self):
        write_metrics(pc=reading(free=40))
        core.meeting_open("alpha", "plan")
        self.check(self.popen[0][1]["env"])

    def run_unit(self, launch):
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "0", "")
        with mock.patch.object(core.subprocess, "run", run):
            launch()
        cmd = next(c for c in calls if c[0] == "systemd-run")
        self.check(dict(a[len("--setenv="):].split("=", 1) for a in cmd if a.startswith("--setenv=")))

    def test_local_task(self):
        d = Path(tempfile.mkdtemp(dir=TMP.name))
        self.run_unit(lambda: core.launch_local(d, "1223-000000-aaaa", ["claude"], "/"))

    def test_isolated_chat(self):
        sys.path.insert(0, str(ROOT / "web"))
        import chats
        me = mock.Mock(core=core, token="/x")
        d = Path(tempfile.mkdtemp(dir=TMP.name))
        with mock.patch.object(chats, "ISOLATE", True):
            self.run_unit(lambda: chats.Chats._launch(me, d, d, "c-t01", ["claude"]))


class Probe(unittest.TestCase):
    """metrics_probe.py run as the timer does: one Windows PC behind a fake ssh, and this Linux host."""

    def probe(self, **raw):
        home = Path(tempfile.mkdtemp(dir=TMP.name))
        (home / "tasks").mkdir()
        (home / "config.json").write_text(json.dumps({
            "machines": {"pc": {"host": "pc", "shell": "cmd", "claude": "claude"},
                         "host": {"host": "local", "shell": "posix", "claude": "claude", "transport": "local"}},
            "projects": {"alpha": {"machine": "pc", "path": r"C:\alpha", "notes": ""}}}), encoding="utf-8")
        answer = {"cpu": 5, "ram_total": 64 * 2 ** 20, "ram_free": 40 * 2 ** 20, "gpu": [], "disks": [], "up": "", **raw}
        ssh = home / "ssh"
        ssh.write_text("#!/bin/sh\ncat <<'X'\n" + json.dumps(answer) + "\nX\n")
        ssh.chmod(0o755)
        subprocess.run([sys.executable, str(ROOT / "dispatch" / "metrics_probe.py")], check=True, timeout=60,
                       env={**os.environ, "DISPATCH_HOME": str(home), "PATH": f"{home}:{os.environ['PATH']}"})
        return json.loads((home / "metrics.json").read_text(encoding="utf-8"))["machines"]

    def test_windows(self):
        m = self.probe(commit_total=100 * 2 ** 20, commit_free=3 * 2 ** 20)  # KB, like Win32_OperatingSystem
        self.assertEqual(m["pc"]["commit"], {"used": 97 * GIB, "total": 100 * GIB})
        self.assertEqual(len(m["pc"]["hist"][0]), 5)  # positions read by the desk
        self.assertIn("ram", m["host"])  # the Linux host keeps its readings
        self.assertEqual("commit" in m["host"], Path("/proc/sys/vm/overcommit_memory").read_text().strip() == "2")

    def test_missing_value_is_unknown_not_zero(self):
        self.assertNotIn("commit", self.probe()["pc"])
        self.assertNotIn("commit", self.probe(commit_total=100 * 2 ** 20)["pc"])
        self.assertEqual(self.probe(commit_total=100, commit_free=0)["pc"]["commit"], {"used": 102400, "total": 102400})

    def test_linux_limit_only_when_it_binds(self):
        src = (ROOT / "dispatch" / "metrics_probe.py").read_text(encoding="utf-8")
        code = src[src.index("def commit_of("):src.index("def probe_local(")]
        mem = {"CommitLimit": 10 * GIB, "Committed_AS": 4 * GIB}
        for mode, want in (("0", {}), ("1", {}), ("2", {"commit": {"used": 4 * GIB, "total": 10 * GIB}})):
            ns = {"Path": lambda p, mode=mode: mock.Mock(read_text=lambda: mode + "\n")}
            exec(code, ns)
            self.assertEqual(ns["commit_local"](mem), want)
            self.assertEqual(ns["commit_local"]({}), {})


if __name__ == "__main__":
    unittest.main()
