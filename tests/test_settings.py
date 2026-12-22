"""Typed engine settings (dispatch/settings.py): precedence, coercion, instance file, neutral defaults.

Pure test: imports settings.py only (no fcntl), so it also runs on Windows.
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("settings_under_test", ROOT / "dispatch" / "settings.py")
settings = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(settings)

ENV_NAMES = [n for s in settings.SETTINGS for n in s.env] + ["MAESTRO_INSTANCE"]


class Settings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="settings-test-")
        self.addCleanup(self.tmp.cleanup)
        self.inst = Path(self.tmp.name) / "inst"
        self.inst.mkdir()
        clean = {k: v for k, v in os.environ.items() if k not in ENV_NAMES}
        clean["MAESTRO_INSTANCE"] = str(self.inst)
        p = mock.patch.dict(os.environ, clean, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def write(self, data):
        f = self.inst / "config.json"
        f.write_text(json.dumps(data), encoding="utf-8")
        os.utime(f, None)
        settings._cache.update(path=None)  # same-second rewrites keep the mtime

    def test_neutral_defaults(self):
        self.assertEqual(settings.get("maestro_account"), "main")
        self.assertEqual(settings.get("twins"), [])
        for key in ("push_subject", "public_url", "docs_url", "cf_proxy"):
            self.assertEqual(settings.get(key), "", key)

    def test_default_list_is_a_copy(self):
        settings.get("twins").append(["x", "y"])
        self.assertEqual(settings.get("twins"), [])

    def test_precedence(self):
        self.write({"maestro_account": "from-instance"})
        self.assertEqual(settings.source("maestro_account"), ("from-instance", "instance"))
        os.environ["MAESTRO_ACCOUNT"] = "from-env"
        self.assertEqual(settings.source("maestro_account"), ("from-env", "env:MAESTRO_ACCOUNT"))
        self.assertEqual(settings.source("maestro_account", {"maestro_account": "from-registry"}),
                         ("from-registry", "registry"))

    def test_empty_env_is_ignored(self):
        self.write({"push_subject": "mailto:ops@example.org"})
        os.environ["MAESTRO_PUSH_SUBJECT"] = ""
        self.assertEqual(settings.get("push_subject"), "mailto:ops@example.org")

    def test_list_from_env_and_registry(self):
        os.environ["MAESTRO_TWINS"] = '[["a-gpu", "a-home"]]'
        self.assertEqual(settings.get("twins"), [["a-gpu", "a-home"]])
        self.assertEqual(settings.get("twins", {"twins": []}), [])  # registry wins, even when empty
        with self.assertRaises(ValueError):
            settings.get("twins", {"twins": "not-a-list"})

    def test_dict_setting(self):
        settings.get("screen_urls")["x"] = "y"
        self.assertEqual(settings.get("screen_urls"), {}, "the default is a copy")
        self.write({"screen_urls": {"pc-a": "https://a.example"}})
        self.assertEqual(settings.source("screen_urls"), ({"pc-a": "https://a.example"}, "instance"))
        os.environ["MAESTRO_SCREEN_URLS"] = '{"pc-b": "https://b.example"}'
        self.assertEqual(settings.get("screen_urls"), {"pc-b": "https://b.example"})
        for bad in ("nope", "[]", ["pc-a"]):
            with self.assertRaises(ValueError):
                settings.get("screen_urls", {"screen_urls": bad})

    def test_screen_window(self):
        self.assertEqual(settings.get("screen_window"), [])
        self.write({"screen_window": ["pc-a"]})
        self.assertEqual(settings.source("screen_window"), (["pc-a"], "instance"))
        os.environ["MAESTRO_SCREEN_WINDOW"] = "pc-a, pc-b"
        self.assertEqual(settings.get("screen_window"), ["pc-a", "pc-b"])

    def test_bad_or_missing_instance_file(self):
        (self.inst / "config.json").write_text("{not json", encoding="utf-8")
        settings._cache.update(path=None)
        self.assertEqual(settings.get("maestro_account"), "main")
        os.environ["MAESTRO_INSTANCE"] = str(self.inst / "absent")
        self.assertEqual(settings.instance_config(), {})

    def test_instance_reread_on_change(self):
        self.write({"public_url": "https://one.example"})
        self.assertEqual(settings.get("public_url"), "https://one.example")
        self.write({"public_url": "https://two.example"})
        self.assertEqual(settings.get("public_url"), "https://two.example")

    def test_every_setting_documented(self):
        for s in settings.SETTINGS:
            self.assertTrue(s.doc and s.env, s.key)
            self.assertEqual(settings.BY_KEY[s.key], s)

    def test_example_instance_matches_table(self):
        ex = json.loads((ROOT / "instance-example" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(set(ex), set(settings.BY_KEY))
        for k, v in ex.items():
            self.assertEqual(v, settings.BY_KEY[k].default, k)

    def test_cli_prints_effective_values(self):
        self.write({"cf_proxy": "10.9.0.0/24"})
        out = subprocess.run([sys.executable, str(ROOT / "dispatch" / "settings.py")], capture_output=True,
                             text=True, check=True, env=os.environ.copy()).stdout
        self.assertIn(str(self.inst), out)
        self.assertRegex(out, r"cf_proxy\s+= \"10\.9\.0\.0/24\"\s+\(instance\)")


if __name__ == "__main__":
    unittest.main()
