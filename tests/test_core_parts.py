"""Parts of core.py (`_part`, docs/architecture.md#parts-of-corepy) loaded by the real server.py on a copy of dispatch/:
part changed then core.py touched, failing part, core.py arrived before its part, live siblings.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_core_parts (Linux: fcntl; mcp for server.py)."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import contextlib
import importlib.util
import io
import shutil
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


@unittest.skipUnless(HAS_MCP and sys.platform != "win32", "server.py needs mcp (dispatch venv) and Linux")
class Parts(unittest.TestCase):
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

    def test_every_name_is_still_in_core(self):
        core = self.start()
        for name in ("TASK_MARK", "STOP_TIMEOUT", "MARK_OK", "STOP_PS", "STOP_SH", "stop_marks", "stop_command", "parse_stop",
                     "JOB_CS", "win_arg", "job_launcher", "remote_command"):
            self.assertIs(getattr(core, name), getattr(sys.modules["remote_cmd"], name), name)
            self.assertIs(getattr(self.server, name), getattr(core, name), name)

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


if __name__ == "__main__":
    unittest.main()
