"""Optional modules (dispatch/modules.py, web/modhost.py, docs/modules.md).

1) Pure part (stdlib only, also runs on Windows): discovery, manifest checks, `requires_engine`, activation by
   the `modules` setting, instance and extra folders overriding the engine, the modules shipped with the engine.
2) Server part (skipped without fcntl / the dispatch venv): app.py on a free port with a test module: its
   routes answer only while it is on, behind the same guards as the core routes; /api/state and /api/modules;
   events.py: a condition owned by a disabled module is false, not an error.
"""
import importlib.util
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("modules_under_test", ROOT / "dispatch" / "modules.py")
modules = importlib.util.module_from_spec(spec)
spec.loader.exec_module(modules)
settings = modules._settings()

try:
    import fcntl  # noqa: F401
    HAS_FCNTL = True
except ImportError:
    HAS_FCNTL = False

ENV_KEYS = ("MAESTRO_MODULES", "MAESTRO_MODULES_DIR", "MAESTRO_MODULES_PATH", "MAESTRO_INSTANCE")


def write_module(root, mid, **manifest):
    d = Path(root) / mid
    d.mkdir(parents=True, exist_ok=True)
    (d / "module.json").write_text(json.dumps({"id": mid, "version": "1.0.0", **manifest}), encoding="utf-8")
    return d


class Base(unittest.TestCase):
    def setUp(self):
        self.saved = {k: os.environ.get(k) for k in ENV_KEYS}
        self.tmp = tempfile.TemporaryDirectory(prefix="modules-")
        t = Path(self.tmp.name)
        self.engine, self.inst, self.extra = t / "engine", t / "instance", t / "extra"
        self.engine.mkdir()
        os.environ.update(MAESTRO_MODULES_DIR=str(self.engine), MAESTRO_INSTANCE=str(self.inst))
        for k in ("MAESTRO_MODULES", "MAESTRO_MODULES_PATH"):
            os.environ.pop(k, None)
        settings._cache.update(path=None)

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        settings._cache.update(path=None)
        self.tmp.cleanup()

    def state(self, cfg=None):
        return {m.id: m.enabled for m in modules.discover(cfg)}


class Discovery(Base):
    def test_defaults_and_tokens(self):
        write_module(self.engine, "alpha", default_enabled=True)
        write_module(self.engine, "beta")
        self.assertEqual(self.state(), {"alpha": True, "beta": False})
        os.environ["MAESTRO_MODULES"] = "beta,-alpha"
        self.assertEqual(self.state(), {"alpha": False, "beta": True})
        os.environ["MAESTRO_MODULES"] = "none,+alpha"
        self.assertEqual(self.state(), {"alpha": True, "beta": False})
        os.environ["MAESTRO_MODULES"] = "all"
        self.assertEqual(self.state(), {"alpha": True, "beta": True})
        # registry config.json wins over the environment, even when empty
        self.assertEqual(self.state({"modules": []}), {"alpha": True, "beta": False})

    def test_instance_config_and_folder(self):
        write_module(self.engine, "alpha", default_enabled=True, name="engine copy")
        write_module(self.inst / "modules", "alpha", name="instance copy")
        write_module(self.inst / "modules", "private")
        (self.inst / "config.json").write_text(json.dumps({"modules": ["private"]}), encoding="utf-8")
        found = {m.id: m for m in modules.discover()}
        self.assertEqual(found["alpha"].manifest["name"], "instance copy")  # same id: the instance overrides
        self.assertEqual(found["alpha"].source, "instance")
        self.assertFalse(found["alpha"].enabled)  # default of the overriding manifest
        self.assertTrue(found["private"].enabled)
        self.assertEqual(found["private"].reason, "setting: private")

    def test_extra_path(self):
        write_module(self.extra, "gamma", default_enabled=True)
        self.assertNotIn("gamma", self.state())
        os.environ["MAESTRO_MODULES_PATH"] = str(self.extra)
        self.assertEqual(self.state(), {"gamma": True})
        self.assertEqual(modules.discover()[0].source, "path")

    def test_bad_manifests_are_reported_disabled(self):
        write_module(self.engine, "ok", default_enabled=True)
        write_module(self.engine, "renamed", default_enabled=True)
        (self.engine / "renamed" / "module.json").write_text(json.dumps({"id": "other"}))
        (self.engine / "broken").mkdir()
        (self.engine / "broken" / "module.json").write_text("{nope")
        write_module(self.engine, "badroute", default_enabled=True, routes=["/etc/passwd"])
        write_module(self.engine, "badstatic", default_enabled=True, static=["../app.js"])
        (self.engine / "nomanifest").mkdir()  # ignored: not a module
        found = {m.id: m for m in modules.discover()}
        self.assertEqual(sorted(found), ["badroute", "badstatic", "broken", "ok", "renamed"])
        self.assertTrue(found["ok"].enabled)
        for mid, why in (("renamed", "differs from its folder"), ("broken", "not valid JSON"), ("badroute", "/api/"),
                         ("badstatic", "static")):
            self.assertFalse(found[mid].enabled, mid)
            self.assertIn(why, found[mid].reason, mid)

    def test_requires_engine(self):
        self.assertTrue(modules.engine_ok(""))
        self.assertTrue(modules.engine_ok(">=0.1", "0.1.0"))
        self.assertTrue(modules.engine_ok("0.1", "0.2"))
        self.assertFalse(modules.engine_ok(">=0.2", "0.1.9"))
        self.assertFalse(modules.engine_ok(">1.0", "1.0.0"))
        self.assertTrue(modules.engine_ok("==1.0", "1.0.0"))
        self.assertFalse(modules.engine_ok("~1.0", "1.0.0"))  # unknown form: refused
        write_module(self.engine, "future", default_enabled=True, requires_engine=">=99")
        m = modules.discover()[0]
        self.assertFalse(m.enabled)
        self.assertIn("needs engine", m.reason)

    def test_entry_stays_inside_the_module(self):
        d = write_module(self.engine, "alpha", default_enabled=True, web="../escape.py", events="events.py")
        (self.engine / "escape.py").write_text("x = 1\n")
        (d / "events.py").write_text("LOADED = True\n")
        m = modules.discover()[0]
        self.assertIsNone(m.entry("web"))
        self.assertIsNone(m.entry("missing"))
        self.assertTrue(modules.load(m, "events").LOADED)


class Shipped(unittest.TestCase):
    """The modules shipped with the engine: valid manifests, entries present, defaults of the public release."""

    def test_engine_modules(self):
        saved = {k: os.environ.pop(k, None) for k in ENV_KEYS}
        os.environ["MAESTRO_INSTANCE"] = str(ROOT / "no-instance-here")
        try:
            found = {m.id: m for m in modules.discover({"modules": []})}
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual({k: m.enabled for k, m in found.items()}, {"aside": True, "power": False, "presence": False, "run": False, "screen": False, "speak": False, "voice": False})
        for m in found.values():
            self.assertEqual(m.source, "engine")
            self.assertIsNotNone(m.entry("web"), m.id)
            self.assertTrue((m.path / m.manifest["docs"]).is_file(), m.id)
        self.assertIsNotNone(found["presence"].entry("events"))
        self.assertTrue(found["presence"].manifest["events_atoms"])
        # every route under /api/m/<id>/ since lot 3: no legacy path left in the shipped manifests
        self.assertEqual([m.id for m in found.values() if m.manifest.get("routes")], [])


TEST_MODULE = '''
def register(api):
    api.route("GET", "/api/m/demo/hello", lambda data, handler: {"hello": data.get("name", "")})
    api.route("POST", "/api/m/demo/echo", lambda data, handler: {"echo": data})
    api.route("POST", "/api/m/demo/fail", fail)
    api.route("GET", "/api/demo-legacy", lambda data, handler: {"legacy": True})
    api.state("demo", lambda: {"on": True})
    api.extend("presence", "demo_here", lambda: 1)
    api.task_tag(r"\\[demo\\]", "demo")


def fail(data, handler):
    raise ValueError("bad input")
'''


@unittest.skipUnless(HAS_FCNTL, "fcntl absent (Windows): server part played on Linux")
class Server(Base):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "tests"))
        import test_layout as tl
        if not tl.VENV_PY.exists():
            raise unittest.SkipTest("venv de dispatch absent")
        cls.tl = tl

    def serve(self, enabled):
        d = write_module(self.extra, "demo", default_enabled=enabled, web="web.py", routes=["/api/demo-legacy"],
                         static=["demo.css", "demo.js", "absent.js"])
        (d / "web.py").write_text(TEST_MODULE)
        (d / "static").mkdir()
        (d / "static" / "demo.js").write_text("Maestro.modules.define('demo', () => ({}));")
        (d / "static" / "demo.css").write_text(".demo{}")
        (d / "static" / "other.js").write_text("// not declared in the manifest: never served")
        w = self.tl.WebServer(extra_env={"MAESTRO_MODULES": "", "MAESTRO_MODULES_PATH": str(self.extra),
                                   "MAESTRO_INSTANCE": str(self.inst)})
        self.addCleanup(w.close)
        return w

    def test_module_on(self):
        w = self.serve(True)
        self.assertEqual(w.call("/api/m/demo/hello?name=x"), (200, {"hello": "x"}))
        self.assertEqual(w.call("/api/demo-legacy"), (200, {"legacy": True}))
        self.assertEqual(w.call("/api/m/demo/echo", {"a": 1}), (200, {"echo": {"a": 1}}))
        self.assertEqual(w.call("/api/m/demo/fail", {}), (400, {"error": "bad input"}))
        self.assertEqual(w.call("/api/state")[1]["demo"], {"on": True})
        self.assertEqual(w.call("/api/presence")[1]["demo_here"], 1)
        mods = w.call("/api/modules")[1]
        row = next(m for m in mods["modules"] if m["id"] == "demo")
        self.assertTrue(row["enabled"] and row["loaded"])
        # desk assets (manifest `static`, files present), served by the host under /api/m/<id>/static/
        self.assertEqual((row["css"], row["js"]), (["/api/m/demo/static/demo.css"], ["/api/m/demo/static/demo.js"]))
        with urllib.request.urlopen(w.base + "/api/m/demo/static/demo.js", timeout=5) as r:
            self.assertEqual((r.headers["Content-Type"], r.read()[:22]), ("text/javascript; charset=utf-8", b"Maestro.modules.define"))
        for path in ("/api/m/demo/static/other.js", "/api/m/demo/static/absent.js", "/api/m/demo/static/..%2Fweb.py"):
            self.assertEqual(w.call(path)[0], 404, path)
        self.assertEqual(mods["tags"], [{"module": "demo", "pattern": r"\[demo\]", "label": "demo"}])
        # same guards as the core routes: POST without the page's header / from another origin, foreign Host
        code, _ = w.call("/api/m/demo/echo", {"a": 1}, headers={"X-Maestro": "0"})
        self.assertEqual(code, 403)
        code, _ = w.call("/api/m/demo/echo", {"a": 1}, headers={"Origin": "https://evil.example"})
        self.assertEqual(code, 403)
        req = urllib.request.Request(w.base + "/api/m/demo/hello", headers={"Host": "evil.example"})
        with self.assertRaises(urllib.error.HTTPError) as c:  # DNS rebinding guard of app.py, before the modules
            urllib.request.urlopen(req, timeout=5)
        self.assertGreaterEqual(c.exception.code, 400)

    def test_module_off(self):
        w = self.serve(False)
        for path in ("/api/m/demo/hello", "/api/demo-legacy", "/api/m/demo/static/demo.js"):
            self.assertEqual(w.call(path)[0], 404, path)
        self.assertEqual(w.call("/api/m/demo/echo", {"a": 1})[0], 404)
        self.assertNotIn("demo", w.call("/api/state")[1])
        row = next(m for m in w.call("/api/modules")[1]["modules"] if m["id"] == "demo")
        self.assertFalse(row["enabled"] or row["loaded"] or "js" in row)


@unittest.skipUnless(HAS_FCNTL, "fcntl absent (Windows)")
class EventsAtoms(unittest.TestCase):
    """A condition of a disabled module (presence) is false with a reason; enabled, it is evaluated by the module."""

    def run_events(self, mods):
        import subprocess
        code = ("import json, sys; sys.path.insert(0, 'dispatch'); import events; "
                "n = events.parse('director at maison'); print(json.dumps([n[0], events.evaluate(n, events.World({}))]))")
        with tempfile.TemporaryDirectory(prefix="modules-ev-") as t:
            env = dict(os.environ, DISPATCH_HOME=t, MAESTRO_MODULES=mods, MAESTRO_EVENTS_BUREAU="",
                       MAESTRO_OPEN_LOOPS=f"{t}/loops.json", MAESTRO_INSTANCE=f"{t}/instance")
            env.pop("MAESTRO_MODULES_PATH", None)
            out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=env, capture_output=True, text=True,
                                 timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout.strip().splitlines()[-1])

    def test_off_then_on(self):
        kind, (value, why) = self.run_events("-presence")
        self.assertEqual((kind, value), ("off", False))
        self.assertIn("presence", why)
        kind, (value, why) = self.run_events("presence")
        self.assertEqual(kind, "director")
        self.assertIsNone(value)  # address of the desk not configured (MAESTRO_EVENTS_BUREAU empty): unknown


if __name__ == "__main__":
    unittest.main()
