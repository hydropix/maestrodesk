"""Sibling modules of core.py reloaded when their file changes (dispatch/core.py `_engine_module`, docs/pitfalls.md):
a setting added to settings.py after core was loaded, a run_task without KeyError and without Reconnect, the registry
value still first; `_setting(key, default, cfg)` with an old settings module; a failing settings.py keeps the old one.
Run: python3 -m unittest tests.test_settings_reload (Linux: fcntl)."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts: MAESTRO_LANG=fr, tests/lang_fr.py)
import contextlib
import importlib.util
import io
import shutil
import tempfile
import types
import unittest
from pathlib import Path

from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="settings-reload-test-")
os.environ["DISPATCH_HOME"] = TMP.name + "/home"
os.environ["MAESTRO_PROMPTS"] = str(ROOT / "prompts")
os.environ["MAESTRO_I18N"] = str(ROOT / "i18n")
os.environ["MAESTRO_INSTANCE"] = TMP.name + "/no-instance"
os.environ.pop("MAESTRO_SUBAGENT_MODEL", None)
ENGINE = Path(TMP.name) / "dispatch"  # copy of dispatch/: the test rewrites its settings.py
SIBLINGS = ("settings", "prompts", "i18n", "remote_cmd", "denials", "desk_tools", "reports", "filepaths")  # and the parts of core.py
REAL = (ROOT / "dispatch" / "settings.py").read_text(encoding="utf-8")
LINE = next(ln for ln in REAL.splitlines() if 'Setting("subagent_model"' in ln)
start = REAL.index(LINE)
OLD = REAL[:start] + REAL[REAL.index("    Setting(", start + len(LINE)):]  # settings.py before subagent_model


class FakePopen:
    calls = []

    def __init__(self, cmd, **kw):
        FakePopen.calls.append(cmd)
        self.pid = 999999


def write_settings(text: str, bump: int = 0):
    p = ENGINE / "settings.py"
    p.write_text(text, encoding="utf-8")
    st = p.stat()
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + bump * 1_000_000_000))  # coarse mtime (DrvFs, ext4 in a second)


class Reload(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(ENGINE, ignore_errors=True)
        shutil.copytree(ROOT / "dispatch", ENGINE, ignore=shutil.ignore_patterns("__pycache__"))
        write_settings(OLD)
        self.saved = {m: sys.modules.pop(m, None) for m in SIBLINGS}
        self.core = self.load_core()
        self.core.save_config({"machines": {"pc": {"host": "pc", "shell": "cmd", "claude": "claude"}},
                               "projects": {"p": {"machine": "pc", "path": r"C:\p", "notes": "",
                                                  "permission_mode": "auto", "allowed_tools": [], "model": None}}})
        FakePopen.calls.clear()

    def tearDown(self):
        for m in SIBLINGS:
            sys.modules.pop(m, None)
            if self.saved[m] is not None:
                sys.modules[m] = self.saved[m]

    def load_core(self):
        """core.py executed in a fresh module, like dispatch/server.py `_compile`."""
        mod = types.ModuleType("core")
        mod.__file__ = str(ENGINE / "core.py")
        exec(compile((ENGINE / "core.py").read_bytes(), mod.__file__, "exec"), mod.__dict__)
        follow_parts(mod)
        mod.check_dir = lambda *a, **kw: ("ok", "")
        mod.reach_check = lambda *a, **kw: None
        mod.subprocess = types.SimpleNamespace(**{**vars(mod.subprocess), "Popen": FakePopen})
        return mod

    def registry(self, **kw):
        cfg = self.core.load_config()
        cfg.update(kw)
        self.core.save_config(cfg)

    def remote(self):
        return FakePopen.calls[-1][-1].replace('"', "")

    def test_ancien_module_settings_garde_le_registre(self):
        """Immediate fix: settings module that does not know subagent_model, registry value kept, default otherwise."""
        core = self.core
        self.assertNotIn("subagent_model", core.settings.BY_KEY)
        self.assertEqual(core.worker_env({"subagent_model": "haiku"})["CLAUDE_CODE_SUBAGENT_MODEL"], "haiku")
        self.assertEqual(core.worker_env()["CLAUDE_CODE_SUBAGENT_MODEL"], "sonnet")
        self.assertEqual(core.worker_agents({"subagent_model": "haiku"})["Explore"]["model"], "haiku")
        self.registry(subagent_model="haiku")
        core.run_task("p", "x")
        self.assertIn("CLAUDE_CODE_SUBAGENT_MODEL=haiku", self.remote())

    def test_reglage_ajoute_apres_chargement(self):
        """Root fix: settings.py gains a setting after core was loaded; run_task reads it, no KeyError, no Reconnect."""
        core = self.core
        old = sys.modules["settings"]
        write_settings(REAL, bump=5)
        core.SIBLING_CHECK_S = 0
        os.environ["MAESTRO_SUBAGENT_MODEL"] = "opus"  # read only by the new settings.py
        try:
            core.run_task("p", "x")
            self.assertIn("CLAUDE_CODE_SUBAGENT_MODEL=opus", self.remote())
            self.registry(subagent_model="haiku")  # the registry still comes first
            core.run_task("p", "y")
            self.assertIn("CLAUDE_CODE_SUBAGENT_MODEL=haiku", self.remote())
        finally:
            os.environ.pop("MAESTRO_SUBAGENT_MODEL", None)
        new = sys.modules["settings"]
        self.assertIsNot(new, old)
        self.assertIn("subagent_model", new.BY_KEY)
        # prompts and i18n import settings: reloaded with it
        self.assertIs(core._engine_module("prompts").settings, new)
        self.assertIs(core._engine_module("i18n").settings, new)
        # a core compiled afterwards (server.py) shares the same modules
        self.assertIs(self.load_core()._engine_module("settings"), new)

    def test_sans_changement_pas_de_rechargement(self):
        core = self.core
        core.SIBLING_CHECK_S = 0
        first = core._engine_module("settings")
        core.settings.get("lang")
        self.assertIs(core._engine_module("settings"), first)
        self.assertIs(self.load_core()._engine_module("settings"), first)

    def test_settings_en_erreur_garde_l_ancien(self):
        core = self.core
        core.SIBLING_CHECK_S = 0
        old = core._engine_module("settings")
        write_settings(OLD + "\nthis is not python\n", bump=5)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertIs(core._engine_module("settings"), old)
            self.assertEqual(core.worker_env({"subagent_model": "haiku"})["CLAUDE_CODE_SUBAGENT_MODEL"], "haiku")
            core.run_task("p", "x")
        self.assertEqual(err.getvalue().count("settings.py failing"), 1)  # said once, not at every access
        write_settings(REAL, bump=10)
        self.assertIn("subagent_model", core.settings.BY_KEY)

    def test_throttle(self):
        """Without changes, at most one stat per sibling and per SIBLING_CHECK_S."""
        core = self.core
        first = core._engine_module("settings")
        write_settings(REAL, bump=5)
        self.assertIs(core._engine_module("settings"), first)  # checked less than a second ago


if __name__ == "__main__":
    unittest.main()
