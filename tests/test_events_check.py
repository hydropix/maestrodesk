"""`events.py --check` run from a terminal: address of the desk read in the setting of the maestro-events service (user
unit, drop-ins, env/events.env), "address not configured" told apart from "unreachable", no secret printed
(docs/events.md#service). Real script in a subprocess, fake desk on loopback, fake tmux.
Run: python3 -m unittest discover tests."""
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECRET = "sentinel-not-a-real-token"
UNSET = ("MAESTRO_EVENTS_BUREAU", "MAESTRO_EVENTS_BUREAU_HOST", "MAESTRO_WEB_TOKEN", "MAESTRO_INSTANCE",
         "MAESTRO_MODULES_PATH", "XDG_CONFIG_HOME")
CLOSED = "http://127.0.0.1:9"  # nothing listens there


class Desk(http.server.BaseHTTPRequestHandler):
    seen = []

    def do_GET(self):
        self.seen.append((self.path, self.headers.get("Host"), self.headers.get("Authorization")))
        body = json.dumps({"last_user": "2020-01-01T00:00:00Z",
                           "where": {"lieu": "maison", "appareil": "pc", "age": 5}}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@unittest.skipIf(os.name == "nt", "events.py needs fcntl")
class Check(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Desk)
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        Desk.seen.clear()
        tmp = tempfile.TemporaryDirectory(prefix="events-check-")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.instance = self.home / "instance"
        self.write(self.home / "loops.json", json.dumps({"items": [
            {"id": i, "project": "p", "question": i, "status": "todo", "when": w}
            for i, w in (("place", "director at maison"), ("away", "absent 45m"))]}))
        self.write(self.home / "bin/tmux", "#!/bin/sh\nexit 1\n").chmod(0o755)

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def unit(self, *lines, name="maestro-events.service"):
        self.write(self.home / ".config/systemd/user" / name, "\n".join(["[Service]", *lines, ""]))

    def check(self, **extra):
        env = {k: v for k, v in os.environ.items() if k not in UNSET}
        env.update(HOME=str(self.home), DISPATCH_HOME=str(self.home / "dispatch"), MAESTRO_LANG="fr",
                   MAESTRO_OPEN_LOOPS=str(self.home / "loops.json"), MAESTRO_MODULES="presence",
                   PATH=f"{self.home / 'bin'}:{env['PATH']}", **extra)
        r = subprocess.run([sys.executable, str(ROOT / "dispatch/events.py"), "--check"], env=env, capture_output=True,
                           text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(SECRET, r.stdout + r.stderr)
        rows = {i: next(ln for ln in r.stdout.splitlines() if f"[{i}]" in ln) for i in ("place", "away")}
        return rows

    def assertRows(self, rows, mark, text=""):
        for row in rows.values():
            self.assertTrue(row.startswith(mark), row)
            self.assertIn(text, row)

    def test_setting_of_the_service(self):
        """events.env wins over the unit; the Host header and the token are those of the service."""
        self.unit(f"Environment=MAESTRO_INSTANCE={self.instance}", f"Environment=MAESTRO_EVENTS_BUREAU={CLOSED}",
                  "Environment=MAESTRO_EVENTS_BUREAU_HOST=other", f"EnvironmentFile=-{self.instance}/env/events.env")
        self.write(self.instance / "env/events.env", f"# desk\nMAESTRO_EVENTS_BUREAU=\"{self.url}/\"\n"
                   f"MAESTRO_EVENTS_BUREAU_HOST=desk.example\nMAESTRO_WEB_TOKEN={SECRET}\n")
        self.assertRows(self.check(), "✓")
        self.assertEqual(set(Desk.seen), {("/api/presence", "desk.example", "Bearer " + SECRET)})

    def test_instance_of_the_unit(self):
        """web-token found through the instance folder named by the unit; optional events.env missing."""
        self.unit(f"Environment=MAESTRO_INSTANCE={self.instance} MAESTRO_EVENTS_BUREAU={self.url}",
                  f"EnvironmentFile=-{self.instance}/env/events.env")
        self.write(self.instance / "web-token", SECRET + "\n")
        self.assertRows(self.check(), "✓")
        self.assertEqual({a for _, _, a in Desk.seen}, {"Bearer " + SECRET})

    def test_drop_in(self):
        self.unit(f"Environment=MAESTRO_EVENTS_BUREAU={CLOSED}")
        self.unit(f"Environment=MAESTRO_EVENTS_BUREAU={self.url}", name="maestro-events.service.d/desk.conf")
        self.assertRows(self.check(), "✓")

    def test_without_unit(self):
        self.write(self.home / "maestro-instance/env/events.env", f"MAESTRO_EVENTS_BUREAU={self.url}\n")
        self.assertRows(self.check(), "✓")

    def test_environment_wins(self):
        self.unit(f"Environment=MAESTRO_EVENTS_BUREAU={CLOSED}")
        self.assertRows(self.check(MAESTRO_EVENTS_BUREAU=self.url), "✓")
        self.assertRows(self.check(MAESTRO_EVENTS_BUREAU=""), "?", "adresse du bureau non configurée")

    def test_not_configured(self):
        self.write(self.home / "maestro-instance/env/events.env", f"MAESTRO_WEB_TOKEN={SECRET}\n")
        rows = self.check()
        self.assertRows(rows, "?", "adresse du bureau non configurée")
        self.assertNotIn("injoignable", "".join(rows.values()))

    def test_unreachable(self):
        self.unit(f"Environment=MAESTRO_EVENTS_BUREAU={CLOSED} MAESTRO_WEB_TOKEN={SECRET}")
        rows = self.check()
        self.assertRows(rows, "?", "bureau injoignable")
        self.assertNotIn("non configurée", "".join(rows.values()))


if __name__ == "__main__":
    unittest.main()
