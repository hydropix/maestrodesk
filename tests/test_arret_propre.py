"""Clean stop (docs/deploy.md#stop-of-the-services): real web/app.py and events.py processes, a real SIGTERM in the middle
of a launch or between the paste and Enter, and at rest. The launch is held by a fake `systemd-run` until the test lets it go (then
failure: the engine falls back to `sh -c`), Enter by a fake tmux: no delay to beat on a loaded machine. Fake worker. Everything in
temporary folders.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_arret_propre"""
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import test_layout as tl  # noqa: E402  (free_port, VENV_PY)
import test_nettoyage as tn  # noqa: E402  (screen of Claude Code at rest)
from wait_desk import wait_desk  # noqa: E402

FAKE = ROOT / "tests" / "fake_claude_meeting.py"
BUSY = {"fr": "bureau en redémarrage, réessaie dans quelques secondes", "en": "desk restarting, try again in a few seconds"}
AT_REST, TRIES = 2, 5  # s (docs/deploy.md); stops measured at most: a loaded machine delays one, a service that waits for something is late every time


def wait_for(fn, timeout=30, step=0.01):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if v := fn():
            return v
        time.sleep(step)
    raise AssertionError("timed out")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="stop-", ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "dispatch"
        (self.home / "tasks").mkdir(parents=True)
        (self.tmp / "transcripts").mkdir()
        self.go = self.tmp / "go"  # what the fakes hold goes on once this file exists (or the folder is gone)
        self.hold = f"while [ -d '{self.tmp}' ] && [ ! -e '{self.go}' ]; do sleep 0.05; done"
        self.env = {**os.environ, "DISPATCH_CODE": str(ROOT / "dispatch"), "DISPATCH_HOME": str(self.home), "TMUX_TMPDIR": str(self.tmp),
                    "MAESTRO_TRANSCRIPTS": str(self.tmp / "transcripts"), "MAESTRO_OPEN_LOOPS": str(self.tmp / "loops.json"),
                    "MAESTRO_MODULES": "", "XDG_RUNTIME_DIR": str(self.tmp / "no-bus"), "PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}"}

    def script(self, name, text):
        p = self.tmp / "bin" / name
        p.parent.mkdir(exist_ok=True)
        p.write_text(text, encoding="utf-8")
        p.chmod(0o755)

    def start(self, py, script):
        p = subprocess.Popen([str(py), str(ROOT / script)], env=self.env, cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait()))
        return p

    def stops_at_once(self, start):
        """SIGTERM at rest: exit code 0 each time, under AT_REST s. start() -> a process at rest."""
        took = []
        while not took or (took[-1] >= AT_REST and len(took) < TRIES):
            p = start()
            t = time.monotonic()
            p.send_signal(signal.SIGTERM)
            self.assertEqual(p.wait(30), 0)
            took.append(time.monotonic() - t)
        self.assertLess(took[-1], AT_REST, took)


@unittest.skipUnless(tl.VENV_PY.exists(), "needs ~/dispatch/.venv")
class Desk(Base):
    def setUp(self):
        super().setUp()
        self.launches = self.tmp / "launches"
        self.script("systemd-run", f"#!/bin/sh\necho x >> '{self.launches}'\n{self.hold}\nexit 1\n")
        (self.tmp / "proj").mkdir()
        (self.home / "config.json").write_text(json.dumps({"glisser": False,  # the fake worker reads its prompt to the end of stdin
            "machines": {"homelab": {"host": "local", "shell": "posix", "claude": str(FAKE), "transport": "local"}},
            "projects": {"proj": {"machine": "homelab", "path": str(self.tmp / "proj"), "notes": "", "permission_mode": "auto", "model": None}}}))
        port = tl.free_port()
        self.base = f"http://127.0.0.1:{port}"
        self.env.update(MAESTRO_WEB_BIND="127.0.0.1", MAESTRO_WEB_PORT=str(port), MAESTRO_WEB_HOSTS=f"127.0.0.1:{port}",
                        MAESTRO_CHAT_ISOLATE="off", MAESTRO_LANG="fr", MAESTRO_LAYOUT_FILE=str(self.tmp / "web/layout.json"),
                        MAESTRO_RESET_STATE=str(self.tmp / "web/reset.json"), MAESTRO_MEETING_NOTIFY_LOG=str(self.tmp / "notify"))

    def desk(self):
        p = self.start(tl.VENV_PY, "web/app.py")
        self.assertTrue(wait_desk(self.base, tries=300))
        return p

    def post(self, path, **body):
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "X-Maestro": "1"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def stop_during(self, path, lang="fr", **body):
        """SIGTERM while `path` launches; returns its answer. Meanwhile, the same address refuses a second try."""
        self.env["MAESTRO_LANG"] = lang
        self.go.unlink(missing_ok=True)
        desk, got = self.desk(), []
        th = threading.Thread(target=lambda: got.append(self.post(path, **body)))
        th.start()
        wait_for(self.launches.exists)
        desk.send_signal(signal.SIGTERM)
        busy = (503, {"error": BUSY[lang], "sent": False})
        wait_for(lambda: self.post(path) == busy, timeout=20)  # signal taken into account; an empty request launches nothing before that
        code, d = self.post(path, **body)
        self.assertEqual((code, d), busy)
        self.assertTrue(wait_desk(self.base, tries=10))  # what launches nothing is still answered
        self.assertIsNone(desk.poll())
        self.assertEqual(got, [])  # the launch is still held
        self.go.touch()
        self.assertEqual(desk.wait(30), 0)
        th.join(10)
        self.assertEqual(got[0][0], 200, got)
        self.assertEqual(self.launches.read_text(), "x\n")
        return got[0][1]

    def recorded(self, folder):
        """The only launch has its record, and its worker goes on after the desk."""
        self.assertTrue(json.loads((folder / "meta.json").read_text())["pid"])
        wait_for((folder / "exit").exists)
        self.assertEqual((folder / "exit").read_text().strip(), "0")

    def test_reunion(self):
        mid = self.stop_during("/api/meeting/open", project="proj", subject="Sujet")["meeting"]["id"]
        d = self.home / "tasks/meetings" / mid
        self.assertEqual([p.name for p in d.parent.glob("r*")], [mid])
        self.assertEqual([t["n"] for t in json.loads((d / "meeting.json").read_text())["turns"]], [1])
        self.recorded(d / "t01")

    def test_discussion(self):
        cid = self.stop_during("/api/talk/open", lang="en", text="Hello")["talk"]["id"]
        d = next(p for p in self.home.rglob(cid) if p.is_dir())
        self.assertEqual([p.name for p in d.glob("t0*")], ["t01"])
        self.recorded(d / "t01")
        p = self.desk()
        with urllib.request.urlopen(f"{self.base}/api/talk/{cid}", timeout=10) as r:
            self.assertEqual(json.loads(r.read())["turns"], 1)
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(30), 0)

    def test_suite_de_tache(self):
        old = self.home / "tasks/1201-000000-aaaa"
        old.mkdir()
        (old / "meta.json").write_text(json.dumps({"task_id": old.name, "project": "proj", "machine": "homelab", "session_id": "s-1",
                                                   "started": time.strftime("%Y-%m-%d %H:%M:%S"), "prompt_preview": "x", "seen": True}))
        (old / "prompt.txt").write_text("x")
        (old / "out.json").write_text(json.dumps({"type": "result", "result": "Fait.", "is_error": False, "session_id": "s-1"}) + "\n")
        (old / "exit").write_text("0")
        new = self.stop_during("/api/task/follow-up", id=old.name, text="encore")["task"]
        self.assertEqual({p.parent.name for p in self.home.glob("tasks/*/meta.json")}, {old.name, new})
        self.recorded(self.home / "tasks" / new)

    def test_au_repos(self):
        self.stops_at_once(self.desk)


TMUX = r"""#!/bin/sh
shift 2
case $1 in
capture-pane) cat "$D/screen" ;;
load-buffer) cat > "$D/buffer" ;;
paste-buffer) echo paste >> "$D/keys" ;;
send-keys) @HOLD@; echo "$4" >> "$D/keys"; "$PY" -c 'import json, sys
print(json.dumps({"type": "user", "message": {"content": open(sys.argv[1], encoding="utf-8").read()}}))' "$D/buffer" >> "$D/transcripts/s.jsonl" ;;
esac
"""


class Watcher(Base):
    def setUp(self):
        super().setUp()
        self.script("tmux", TMUX.replace("@HOLD@", self.hold))
        (self.tmp / "screen").write_text(tn.screen(""), encoding="utf-8")
        (self.tmp / "transcripts/s.jsonl").write_text("")
        (self.tmp / "loops.json").write_text(json.dumps({"items": [
            {"id": "x", "project": "p", "question": "do x", "status": "todo", "when": "at 2020-01-01"}]}))
        self.env.update(D=str(self.tmp), PY=sys.executable, MAESTRO_EVENTS_SEND="on", MAESTRO_EVENTS_BUREAU="", MAESTRO_EVENTS_GATHER="0",
                        MAESTRO_EVENTS_QUIET="0", MAESTRO_EVENTS_INTERVAL="60")
        self.keys = self.tmp / "keys"

    def between_two_runs(self):
        (self.home / "events/alive").unlink(missing_ok=True)
        p = self.start(sys.executable, "dispatch/events.py")
        wait_for((self.home / "events/alive").exists)
        time.sleep(0.3)
        return p

    def test_entre_collage_et_entree(self):
        p = self.start(sys.executable, "dispatch/events.py")
        wait_for(self.keys.exists)
        p.send_signal(signal.SIGTERM)
        self.assertEqual(self.keys.read_text(), "paste\n")  # Enter not pressed yet
        self.go.touch()
        self.assertEqual(p.wait(30), 0)
        self.assertEqual(self.keys.read_text(), "paste\nEnter\n")
        state = json.loads((self.home / "events/state.json").read_text())
        self.assertEqual((state["pending"], len(state["wakes"])), ([], 1))
        # next start: not sent again; then a stop between two runs
        self.stops_at_once(self.between_two_runs)
        self.assertEqual(self.keys.read_text(), "paste\nEnter\n")


class Units(unittest.TestCase):
    def test_delais(self):
        app = (ROOT / "web/app.py").read_text(encoding="utf-8")
        longest = max(int(re.search(rf"^{k} = (\d+)", app, re.M)[1]) for k in ("STOP_INFLIGHT", "STOP_RESET"))
        for name in ("maestro-web", "maestro-events"):
            unit = (ROOT / f"units/{name}.service.in").read_text(encoding="utf-8")
            self.assertIn("\nKillMode=process\n", unit)  # SIGTERM to the service only, not to its ssh and tmux
            self.assertGreaterEqual(int(re.search(r"^TimeoutStopSec=(\d+)$", unit, re.M)[1]), longest + 20)


if __name__ == "__main__":
    unittest.main()
