"""install.sh and bin/maestro: install in a temporary HOME, idempotence, units, doctor, uninstall.

Nothing touches the real user: HOME is a temporary folder and `systemctl`, `loginctl` and `claude` are stubs
placed first on PATH (a real `systemctl --user` would act on the live user manager whatever HOME is). The
Python venv is not created (--no-venv): a link to the running interpreter stands in for it.
`systemd-analyze --user verify` runs on the rendered units when available (skipped otherwise).
Run: python3 -m unittest tests.test_install
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent
INSTALL = SRC / "install.sh"
BIN = SRC / "bin" / "maestro"
LINUX = sys.platform.startswith("linux") and shutil.which("bash") is not None

STUB = """#!/bin/sh
echo "$(basename "$0") $*" >> "$STUB_LOG"
case "$(basename "$0") $*" in
  "claude mcp get dispatch") [ -f "$STUB_DIR/mcp-added" ]; exit $? ;;
  "claude mcp add"*) touch "$STUB_DIR/mcp-added"; mkdir -p "$HOME"; echo '{"mcpServers": {"dispatch": {}}}' > "$HOME/.claude.json" ;;
  "claude mcp remove"*) rm -f "$STUB_DIR/mcp-added" ;;
  "systemctl --user enable"*) [ ! -f "$STUB_DIR/enable-fails" ]; exit $? ;;
  "claude auth status"*) echo '{"loggedIn": false}' ;;
  "claude --version") echo "9.9.9 (Claude Code)" ;;
  "loginctl show-user"*) echo no ;;
esac
exit 0
"""


def load_cli():
    loader = importlib.machinery.SourceFileLoader("maestro_cli", str(BIN))
    spec = importlib.util.spec_from_loader("maestro_cli", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


@unittest.skipUnless(LINUX, "Linux + bash required")
class Install(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="test-install-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.stubs = self.tmp / "stubs"
        self.stubs.mkdir()
        self.log = self.tmp / "calls.log"
        # git too: `maestro engine` would read this clone, maybe on the Windows disk (docs/pitfalls.md); its record of
        # the commit is tested in test_update
        for name in ("systemctl", "loginctl", "claude", "git"):
            p = self.stubs / name
            p.write_text(STUB)
            p.chmod(0o755)
        # Stand-in venv: --no-venv skips its creation, systemd-analyze wants an executable ExecStart
        venv = self.home / "dispatch/.venv/bin"
        venv.mkdir(parents=True)
        (venv / "python").symlink_to(sys.executable)
        self.env = {**os.environ, "HOME": str(self.home), "PATH": f"{self.stubs}:{os.environ['PATH']}",
                    "STUB_LOG": str(self.log), "STUB_DIR": str(self.stubs), "MAESTRO_UNIT_ETC": str(self.tmp / "etc")}
        self.env.pop("MAESTRO_INSTANCE", None)

    def install(self, *args, code=0):
        r = subprocess.run(["bash", str(INSTALL), "--no-venv", "--sandbox", "off", *args], cwd=self.tmp, env=self.env,
                           capture_output=True, text=True, timeout=120)
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, code, out)
        return out

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def snapshot(self):
        skip = ("calls.log",)
        return {str(p.relative_to(self.home)): p.read_bytes() for p in sorted(self.home.rglob("*"))
                if p.is_file() and not p.is_symlink() and p.name not in skip}

    def test_install_idempotent_doctor_uninstall(self):
        out = self.install("--no-start")
        units = self.home / ".config/systemd/user"
        names = sorted(p.name for p in units.iterdir())
        self.assertEqual(names, sorted([
            "maestro.service", "maestro-web.service", "maestro-events.service", "maestro-hygiene.service",
            "maestro-hygiene.timer", "maestro-health.service", "maestro-health.timer", "maestro-loops.service",
            "maestro-loops.timer", "maestro-metrics.service", "maestro-metrics.timer", "maestro-quota.service",
            "maestro-quota.timer"]), out)
        self.assertFalse((units / "maestro-voice.service").exists())
        # Engine copied with the deploy.sh layout, data folders private, the Producer's files in place
        for rel in ("dispatch/server.py", "dispatch/core.py", "web/app.py", "web/static/app.js",
                    "maestro/CLAUDE.md", "maestro/.claude/settings.json", "maestro/.claude/hooks/open-loops.sh"):
            self.assertTrue((self.home / rel).is_file(), rel)
        self.assertTrue(os.access(self.home / "maestro/.claude/hooks/open-loops.sh", os.X_OK))
        # maestro/CLAUDE.md is generated from prompts/producer.md (dispatch/prompts.py), not copied from the engine
        self.assertIn("**MaestroDesk** is the application", (self.home / "maestro/CLAUDE.md").read_text())
        self.assertTrue((self.home / "dispatch/prompts/producer.md").is_file())
        self.assertTrue((self.home / "dispatch/i18n/fr.json").is_file() and (self.home / "dispatch/i18n/en.json").is_file())
        self.assertTrue(os.access(self.home / "dispatch/wait-any.sh", os.X_OK))
        self.assertFalse((self.home / "dispatch/config.example.json").exists())
        self.assertEqual((self.home / ".dispatch").stat().st_mode & 0o777, 0o700)
        self.assertEqual(json.loads((self.home / ".dispatch/config.json").read_text()), {"machines": {}, "projects": {}})
        inst = self.home / "maestro-instance"
        self.assertTrue((inst / "config.json").is_file() and (inst / "env").is_dir())
        self.assertIn("MODE=user", (inst / "install.conf").read_text())
        self.assertTrue((self.home / ".local/bin/maestro").is_symlink())
        calls = self.calls()
        self.assertIn("loginctl enable-linger " + pwd.getpwuid(os.getuid()).pw_name, calls)
        enable = [c for c in calls if c.startswith("systemctl --user enable")]
        self.assertEqual(len(enable), 1, calls)
        self.assertNotIn("--now", enable[0])  # --no-start
        for u in ("maestro.service", "maestro-web.service", "maestro-events.service", "maestro-quota.timer"):
            self.assertIn(u, enable[0].split())
        self.assertNotIn("maestro-quota.service", enable[0].split())  # oneshot started by its timer
        self.assertEqual(sum(c.startswith("claude mcp add") for c in calls), 1)
        self.assertIn(f"claude mcp add --scope user dispatch -- {self.home}/dispatch/.venv/bin/python "
                      f"{self.home}/dispatch/server.py", calls)

        # Declared before the units start: the Producer only sees the servers declared when it starts
        self.assertLess(next(i for i, c in enumerate(calls) if c.startswith("claude mcp add")), calls.index(enable[0]))
        self.assertRegex(out, r"1\. Start the Producer, as .*/login.*then: systemctl --user restart maestro")

        # User-mode units: no User=, no system-only lines, absolute paths of this HOME, no placeholder left
        web = (units / "maestro-web.service").read_text()
        self.assertNotIn("User=", web)
        self.assertNotIn("network-online", web)
        self.assertIn("WantedBy=default.target", web)
        self.assertIn(f"ExecStart={self.home}/dispatch/.venv/bin/python {self.home}/web/app.py", web)
        self.assertIn("Environment=TMUX_TMPDIR=%t/maestro-tmux", web)
        self.assertIn(f"EnvironmentFile=-{inst}/env/web.env", web)
        self.assertNotIn("ProtectSystem", web)  # --sandbox off
        self.assertNotIn("MAESTRO_STT_URL", web)  # voice off
        for p in units.iterdir():
            self.assertIsNone(re.search(r"@[A-Za-z_]+@", p.read_text()), p.name)
        producer = (units / "maestro.service").read_text()
        launcher = f"{self.home}/dispatch/.venv/bin/python {self.home}/dispatch/producer_start.py"
        self.assertIn(f'"{launcher} --run --remote-control maestro --model opus --effort medium"', producer)
        self.assertIn(f"ExecCondition=/bin/sh -c '{launcher} --check; [ $$? -ne 75 ]'\n", producer)
        self.assertTrue((self.home / "dispatch/producer_start.py").is_file())

        # Second run: same files byte for byte, MCP not declared twice, instance kept
        (inst / "config.json").write_text('{"maestro_account": "mine"}\n')
        before = self.snapshot()
        self.install("--no-start")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(sum(c.startswith("claude mcp add") for c in self.calls()), 1)

        # A Producer prompt edited by the owner is kept; an engine file is refreshed
        (self.home / "maestro/CLAUDE.md").write_text("mine\n")
        (self.home / "web/app.py").write_text("stale\n")
        out = self.install("--no-start")
        self.assertEqual((self.home / "maestro/CLAUDE.md").read_text(), "mine\n")
        self.assertEqual((self.home / "web/app.py").read_bytes(), (SRC / "web/app.py").read_bytes())
        self.assertIn("kept (yours)", out)

        # doctor --offline: runs, reports the stand-ins honestly (exit 1 = the fake venv has no mcp, no login)
        r = subprocess.run([sys.executable, str(BIN), "doctor", "--offline", "--sandbox", "off"], env=self.env,
                           capture_output=True, text=True, timeout=60)
        out = r.stdout + r.stderr
        self.assertIn("result:", out)
        self.assertRegex(out, r"ok +engine files +all present")
        self.assertRegex(out, r"ok +units +13 up to date \(user mode\)")
        self.assertRegex(out, r"ok +MCP dispatch +declared")
        self.assertRegex(out, r"ok +desk bind +127\.0\.0\.1")
        self.assertRegex(out, r"maestro_account += \"mine\" \(instance\)")
        self.assertRegex(out, r"warn +web push +off: push_subject is empty")
        # Only the settings that are not at their default
        self.assertNotRegex(out, r"\n +(modules|lang|memory_warn_gb|quota_mode) +=")
        # A unit edited by hand is reported as drift
        (units / "maestro-web.service").write_text(web + "# edited\n")
        r = subprocess.run([sys.executable, str(BIN), "doctor", "--offline", "--sandbox", "off"], env=self.env,
                           capture_output=True, text=True, timeout=60)
        self.assertRegex(r.stdout, r"warn +units +differ from the templates: maestro-web\.service")

        # Uninstall: units and MCP declaration gone, code, data and instance kept, and listed
        out = self.install("--uninstall")
        for rel in ("dispatch", "modules", ".dispatch", "maestro-instance"):
            self.assertIn(f"  {self.home / rel}   (", out)
        self.assertNotIn("maestro-speak", out)  # never installed
        self.assertEqual(list(units.iterdir()), [], out)
        self.assertTrue(any(c.startswith("systemctl --user disable --now") for c in self.calls()))
        self.assertIn("claude mcp remove --scope user dispatch", self.calls())
        self.assertFalse((self.home / ".local/bin/maestro").exists())
        for rel in ("web/app.py", ".dispatch/config.json", "maestro-instance/config.json"):
            self.assertTrue((self.home / rel).exists(), rel)

    def test_producer_announced_as_it_is(self):
        """systemd says "started" as soon as tmux is there: a Producer that dies right after is not announced as running."""
        conv = self.home / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(self.home / "maestro"))
        conv.mkdir(parents=True)
        (conv / "a.jsonl").touch()  # nothing to wait for
        tmux, seen = self.stubs / "tmux", self.stubs / "seen"
        tmux.write_text(f'#!/bin/sh\n[ -f "{seen}" ] && exit 1\ntouch "{seen}"\n')  # there once, then gone
        tmux.chmod(0o755)
        self.assertIn("1. The Producer does NOT run", self.install())
        self.assertIn("1. Start the Producer", self.install("--no-start"))
        tmux.write_text("#!/bin/sh\nexit 0\n")
        self.assertIn("1. The Producer is running", self.install())

    def test_missing_packages_listed_at_once(self):
        few = self.tmp / "few"
        few.mkdir()
        for name in ("bash", "dirname", "uname", "git", "curl"):
            (few / name).symlink_to(shutil.which(name))
        (few / "systemctl").symlink_to(self.stubs / "systemctl")
        self.env["PATH"] = str(few)
        r = subprocess.run([shutil.which("bash"), str(INSTALL)], cwd=self.tmp, env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 1)
        self.assertIn("sudo apt-get install tmux python3 openssh-client python3-venv)", r.stderr)

    def test_claude_just_installed(self):
        """Claude Code puts itself in ~/.local/bin, which Debian adds to PATH at the next login only: found all the same."""
        local = self.home / ".local/bin"
        local.mkdir(parents=True)
        shutil.move(self.stubs / "claude", local / "claude")
        out = self.install("--no-start")
        self.assertNotIn("Claude Code not found", out)
        self.assertTrue(any(c.startswith("claude mcp add") for c in self.calls()))
        self.assertIn("which is not on the PATH of this terminal", out)
        self.env["PATH"] = f"{local}:{self.env['PATH']}"
        self.assertNotIn("not on the PATH", self.install("--no-start"))

    def test_linger_refused_said_at_the_end(self):
        (self.stubs / "loginctl").write_text("#!/bin/sh\nexit 1\n")
        out = self.install("--no-start")
        self.assertIn("sudo loginctl enable-linger", out[out.index("Next steps:"):])

    def test_unit_that_does_not_start(self):
        """A Producer that gave up (start limit) must not stop the installation: the rest runs with the new code."""
        (self.stubs / "enable-fails").touch()
        out = self.install()  # code 0
        self.assertIn("a service did not start", out.splitlines()[-1])
        self.assertIn("result:", out)
        user = [c for c in self.calls() if c.startswith("systemctl --user ")]
        reset, enable = (next(i for i, c in enumerate(user) if f" {w} " in c) for w in ("reset-failed", "enable"))
        self.assertLess(reset, enable)  # past failures forgotten, or systemd refuses for 15 min
        self.assertIn("maestro.service", user[reset].split())
        (self.stubs / "enable-fails").unlink()
        self.assertNotIn("did not start", self.install())

    def test_voice_and_options(self):
        self.install("--voice", "--on-failure", "notify-failure@%n.service", "--remote-control", "")
        units = self.home / ".config/systemd/user"
        self.assertTrue((units / "maestro-voice.service").exists())
        self.assertTrue((units / "maestro-dictee.timer").exists())   # nightly dictation learning, voice only
        self.assertIn("backfill.py --new", (units / "maestro-dictee.service").read_text())
        web = (units / "maestro-web.service").read_text()
        self.assertIn("Environment=MAESTRO_STT_URL=http://127.0.0.1:8741", web)
        self.assertIn("OnFailure=notify-failure@%n.service", web)
        self.assertNotIn("--remote-control", (units / "maestro.service").read_text())
        enable = [c for c in self.calls() if c.startswith("systemctl --user enable")]
        self.assertIn("--now", enable[0])
        # Choices are remembered; turning voice off removes its unit
        self.install("--no-voice", "--no-start")
        self.assertFalse((units / "maestro-voice.service").exists())
        self.assertFalse((units / "maestro-dictee.timer").exists())
        self.assertIn("OnFailure=notify-failure@%n.service", (units / "maestro-web.service").read_text())

    def modules(self):
        return json.loads((self.home / "maestro-instance/config.json").read_text())["modules"]

    def test_options_switch_the_module_on(self):
        """--voice and --speak: the service alone shows nothing on the desk, its module must be on and the desk restarted."""
        restart = "systemctl --user restart maestro-web.service"
        out = self.install("--voice")
        self.assertEqual(self.modules(), ["voice"], out)
        self.assertIn(restart, self.calls())  # after the units, which bring the address of the service
        self.assertLess(next(i for i, c in enumerate(self.calls()) if " enable " in c), self.calls().index(restart))
        # The other choices of config.json are kept; "-voice" gives way
        cfg = self.home / "maestro-instance/config.json"
        cfg.write_text(json.dumps({"lang": "fr", "modules": ["presence", "-voice", "-aside"]}))
        self.install("--voice", "--speak", "--no-start")
        self.assertEqual(json.loads(cfg.read_text()), {"lang": "fr", "modules": ["presence", "-aside", "voice", "speak"]})
        # Without the option, a module switched off by hand stays off, and doctor says so
        cfg.write_text(json.dumps({"modules": []}))
        self.log.write_text("")
        self.assertRegex(self.install(), r"warn +module voice +service installed but module off .*maestro module voice on")
        self.assertEqual(self.modules(), [])
        self.assertNotIn(restart, self.calls())
        cfg.write_text(json.dumps({"modules": ["all"]}))
        self.install("--no-voice", "--no-start")
        self.assertEqual(self.modules(), ["all", "-voice"])
        self.assertNotIn(restart, self.calls())  # --no-start

    def test_module_command(self):
        self.install("--no-start")
        cli = lambda *a: subprocess.run([sys.executable, str(BIN), "module", *a], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(cli("voice", "on").returncode, 0)
        self.assertEqual(self.modules(), ["voice"])
        self.assertEqual(cli("voice", "off").returncode, 0)
        self.assertEqual(self.modules(), [])
        self.assertIn("unknown module", cli("nope", "on").stderr)
        # Decided elsewhere: said, not announced as done
        (self.home / "maestro-instance/env/web.env").write_text("MAESTRO_MODULES=-voice\n")
        r = cli("voice", "on")
        self.assertEqual(r.returncode, 1)
        self.assertIn("still off", r.stderr)

    def test_speak(self):
        self.install("--speak", "--no-venv", "--no-start")
        units = self.home / ".config/systemd/user"
        self.assertTrue((units / "maestro-speak.service").exists())
        self.assertTrue((self.home / "modules/speak/install.sh").exists() and (self.home / "modules/speak/french.yaml").exists())
        self.assertTrue(any("maestro-speak.service" in c for c in self.calls() if c.startswith("systemctl --user enable")))
        self.install("--no-speak", "--no-venv", "--no-start")
        self.assertFalse((units / "maestro-speak.service").exists())

    def test_refusals(self):
        out = self.install("--system", code=1)
        self.assertIn("--system must run as root", out)
        out = self.install("--bogus", code=1)
        self.assertIn("unknown option", out)
        # The saved mode is kept: a system install re-run by its user without options is refused, not turned
        # into a user install; an explicit other mode is refused too
        inst = self.home / "maestro-instance"
        inst.mkdir()
        (inst / "install.conf").write_text("MODE=system\nSERVICE_USER=svc\n")
        out = self.install(code=1)
        self.assertIn("system mode", out)
        out = self.install("--user", code=1)
        self.assertIn("--uninstall first", out)
        self.assertFalse((self.home / ".config/systemd").exists())

    def test_verify_units(self):
        if not shutil.which("systemd-analyze"):
            self.skipTest("systemd-analyze absent")
        self.install("--no-start", "--voice", "--speak", "--no-venv", "--on-failure", "notify-failure@%n.service")
        # ExecStart targets must exist and be executable for verify
        for d in ("voice/.venv/bin",):
            (self.home / d).mkdir(parents=True, exist_ok=True)
            (self.home / d / "python").symlink_to(sys.executable)
        speak = self.home / ".local/share/maestro-speak"
        speak.mkdir(parents=True, exist_ok=True)
        (speak / "pocket-tts").symlink_to(sys.executable)
        units = sorted(str(p) for p in (self.home / ".config/systemd/user").iterdir())
        r = subprocess.run(["systemd-analyze", "--user", "verify", *units], env={**self.env, "PATH": os.environ["PATH"]},
                           capture_output=True, text=True, timeout=120)
        err = "\n".join(line for line in (r.stdout + r.stderr).splitlines()
                        if "maestro" in line and not re.search(r"Failed to (connect|create)|bus", line)
                        # systemd < 254: warning only, the unit is loaded (docs/install.md, Failure alerts)
                        and not re.search(r"Unknown key.*RestartMode", line))
        if r.returncode != 0 and not err:
            self.skipTest(f"systemd-analyze unusable here: {(r.stdout + r.stderr)[-300:]}")
        self.assertEqual(err, "", r.stdout + r.stderr)


@unittest.skipUnless(LINUX, "Linux required")
class Render(unittest.TestCase):
    """System-mode rendering (the dedicated-user layout), without root."""

    def setUp(self):
        self.cli = load_cli()
        self.tmp = Path(tempfile.mkdtemp(prefix="test-units-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def render(self, **conf):
        c = {**self.cli.CONF_DEFAULTS, "MODE": "system", "SERVICE_USER": "svc", **conf}
        t = self.cli.Target(c, Path("/srv/inst"), home_dir="/home/svc", etc=str(self.tmp / "etc"))
        return t, {tp.name[:-3]: (t.scope(tp), t.render(tp)) for tp in t.templates()}

    def test_system_mode(self):
        t, units = self.render(ON_FAILURE="notify-failure@%n.service", VOICE="on")
        scope, web = units["maestro-web.service"]
        self.assertEqual(scope, "system")
        for line in ("User=svc", "Group=svc", "WantedBy=multi-user.target", "ProtectSystem=strict",
                     "ProtectHome=read-only", "Environment=TMUX_TMPDIR=/run/maestro-tmux",
                     "ReadWritePaths=-/home/svc/.dispatch/tasks", "OnFailure=notify-failure@%n.service",
                     "Environment=MAESTRO_TRANSCRIPTS=/home/svc/.claude/projects/-home-svc-maestro",
                     "EnvironmentFile=-/srv/inst/env/web.env", "After=network-online.target maestro.service"):
            self.assertIn(line + "\n", web)
        # events and hygiene stay user units of the service user, on the same tmux socket
        scope, events = units["maestro-events.service"]
        self.assertEqual(scope, "user")
        self.assertNotIn("User=", events)
        self.assertIn("Environment=TMUX_TMPDIR=/run/maestro-tmux\n", events)
        self.assertEqual(units["maestro-hygiene.timer"][0], "user")
        self.assertIn("IPAddressDeny=any\n", units["maestro-voice.service"][1])
        self.assertNotIn("maestro-speak.service", units)  # SPEAK=off
        self.assertEqual(t.dest(self.cli.UNITS_SRC / "maestro-web.service.in"), self.tmp / "etc/maestro-web.service")

    def test_speak_unit(self):
        """Voice of the module speak: user unit, only with SPEAK=on, loopback only, nothing of the text in the journal."""
        _, units = self.render(SPEAK="on")
        self.assertNotIn("maestro-voice.service", units)
        scope, text = units["maestro-speak.service"]
        self.assertEqual(scope, "user")
        self.assertNotIn("User=", text)
        for line in ("StandardOutput=null", "StandardError=null", "Environment=RAYON_NUM_THREADS=1", "Environment=SPEAK_SPEED=1.0", "EnvironmentFile=-/srv/inst/env/speak.env",
                     "WorkingDirectory=/home/svc/.local/share/maestro-speak", "WantedBy=default.target"):
            self.assertIn(line + "\n", text)
        start = re.search(r"^ExecStart=(.*)$", text, re.M)[1]
        self.assertTrue(start.startswith("/usr/bin/python3 /home/svc/modules/speak/speak_serve.py /home/svc/.local/share/maestro-speak/pocket-tts serve --host 127.0.0.1 --port ${SPEAK_PORT} "), start)
        self.assertNotIn("--language", start)  # would download the model again, unchecked

    def test_failure_alerts(self):
        """OnFailure= on every service but the frequent probes; one alert per breakdown (RestartMode=direct + start limit)."""
        everything = {"VOICE": "on", "SPEAK": "on"}
        _, units = self.render(ON_FAILURE="notify-failure@%n.service", **everything)
        services = {n: text for n, (_, text) in units.items() if n.endswith(".service")}
        def section(text, name):
            return re.search(rf"^\[{name}\]\n(.*?)(?=^\[|\Z)", text, re.M | re.S)[1]
        alert = {n for n, x in services.items() if "OnFailure=notify-failure@%n.service\n" in section(x, "Unit")}
        # every minute / every 15 min: an alert at each run would be noise
        self.assertEqual(set(services) - alert, {"maestro-metrics.service", "maestro-quota.service"})
        always = {n for n, x in services.items() if "Restart=always\n" in section(x, "Service")}
        self.assertEqual(always, {"maestro.service", "maestro-web.service", "maestro-events.service",
                                  "maestro-voice.service", "maestro-speak.service"})
        self.assertEqual({n for n, x in services.items() if "RestartMode=" in x}, always)
        for n in always:
            unit, service = section(services[n], "Unit"), section(services[n], "Service")
            self.assertIn("RestartMode=direct\n", service, n)
            window = int(re.search(r"^StartLimitIntervalSec=(\d+)$", unit, re.M)[1])
            burst = int(re.search(r"^StartLimitBurst=(\d+)$", unit, re.M)[1])
            pause = int(re.search(r"^RestartSec=(\d+)$", service, re.M)[1])
            self.assertLess(burst * pause, window, f"{n}: start limit never reached, no alert")
        self.assertIn("StartLimitBurst=10\n", services["maestro-events.service"])
        _, units = self.render(**everything)  # ON_FAILURE empty
        self.assertEqual([n for n, (_, x) in units.items() if re.search(r"^OnFailure=", x, re.M)], [])

    def doctor(self, **states):
        """Rows of check_services with these states of the units {name: "UnitFileState ActiveState SubState"}."""
        home = self.tmp / "home"
        (home / ".claude").mkdir(parents=True, exist_ok=True)
        t = self.cli.Target({**self.cli.CONF_DEFAULTS, "MODE": "user"}, self.tmp / "inst", home_dir=str(home))

        def run(cmd, **kw):
            name = cmd[cmd.index("show") + 1]
            f, a, s = states.get(re.sub(r"[.-]", "_", name), "enabled active running").split()
            return subprocess.CompletedProcess(cmd, 0, f"UnitFileState={f}\nActiveState={a}\nSubState={s}\n", "")
        r = self.cli.Report()
        with unittest.mock.patch.object(self.cli, "run", run), contextlib.redirect_stdout(io.StringIO()), \
                unittest.mock.patch.object(self.cli, "producer_needs", lambda t: self.needs):
            self.cli.check_services(t, r)
        return r, {n: (level, detail) for level, n, detail in r.rows}

    def test_doctor_isolation(self):
        """SANDBOX=auto on a host where it does not work: the units go without it, and it is said."""
        def rows(works, *args):
            out = io.StringIO()
            env = {"HOME": str(self.tmp), "MAESTRO_INSTANCE": str(self.tmp / "inst")}
            with unittest.mock.patch.object(self.cli, "sandbox_works", lambda: works), contextlib.redirect_stdout(out), \
                    unittest.mock.patch.dict(os.environ, env):
                self.cli.main(["doctor", "--offline", *args])
            return [ln for ln in out.getvalue().splitlines() if ln.split()[1:2] == ["isolation"]]
        self.assertRegex("".join(rows(False)), r"^ +warn .*dbus-user-session")
        self.assertEqual(rows(True), [])
        self.assertEqual(rows(False, "--sandbox", "off"), [])  # chosen
        inst = self.tmp / "inst"
        inst.mkdir()
        (inst / "install.conf").write_text(f"MODE=system\nSERVICE_USER={pwd.getpwuid(os.getuid()).pw_name}\n")
        self.assertEqual(rows(False), [])  # its units are always isolated

    def test_doctor_services(self):
        self.needs = ""
        r, rows = self.doctor()
        self.assertFalse(r.failed())
        self.assertEqual({level for level, _ in rows.values()}, {"ok"})
        # The Producer gave up: FAIL, with what it said last and the commands that start it again
        exit_ = self.tmp / "home/.claude/maestro-last-exit.txt"
        exit_.parent.mkdir(parents=True, exist_ok=True)
        exit_.write_text("banner\n\nInvalid API key\n\nPane is dead (status 1, Wed Dec 30)\n\n")
        r, rows = self.doctor(maestro_service="enabled failed failed")
        self.assertTrue(r.failed())
        level, detail = rows["maestro.service"]
        self.assertEqual(level, "FAIL")
        self.assertRegex(detail, r"Invalid API key; see journalctl --user -u maestro\.service")
        self.assertIn("systemctl --user reset-failed maestro.service && systemctl --user start maestro.service", detail)
        # Between two tries (RestartSec), and for the other services too
        self.assertEqual(self.doctor(maestro_service="enabled activating auto-restart")[1]["maestro.service"][0], "FAIL")
        self.assertEqual(self.doctor(maestro_web_service="enabled failed failed")[1]["maestro-web.service"][0], "FAIL")
        self.assertEqual(self.doctor(maestro_service="enabled activating start-pre")[1]["maestro.service"][0], "warn")  # waits for the API
        # Not started: a Producer that does not run is never "ok"
        self.needs = "not logged in"
        self.assertEqual(self.doctor(maestro_service="enabled inactive dead")[1]["maestro.service"], ("FAIL", "enabled, inactive: not logged in"))
        self.needs = ""
        self.assertIn("systemctl --user start maestro", self.doctor(maestro_service="enabled inactive dead")[1]["maestro.service"][1])
        # A desk stopped by hand, a run of a timer that failed: a warning
        self.assertFalse(self.doctor(maestro_web_service="enabled inactive dead", maestro_quota_service="static failed failed")[0].failed())

    def test_templates_neutral(self):
        """No host-specific value in the templates: addresses, users and domains come from the instance."""
        for tp in (SRC / "units").glob("*.in"):
            text = tp.read_text()
            self.assertIsNone(re.search(r"\b(?:\d{1,3}\.){3}\d{1,3}\b(?<!127\.0\.0\.1)(?<!0\.0\.0\.0)", text), tp.name)
            self.assertNotIn("/home/", text, tp.name)
            self.assertRegex(text.splitlines()[0], r"^# scope: (system|user)$", tp.name)

    def test_no_sudoers(self):
        for p in (INSTALL, BIN):
            self.assertNotIn("sudoers", p.read_text().replace("Never writes sudoers rules", ""), p.name)
        r = subprocess.run(["bash", "-n", str(INSTALL)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
