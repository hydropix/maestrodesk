"""tools/mesure_couts.py against a desk in `token` mode (fake server on a free port): the secret is sent as a Bearer
header, read from MAESTRO_WEB_TOKEN or the instance, and never appears in the output or in the --json file.
Run: python3 -m unittest tests.test_mesure_couts"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKEN = "test-desk-secret"


class Desk(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.seen.append((self.path, self.headers.get("Host"), self.headers.get("X-Maestro")))
        ok = self.headers.get("Authorization") == "Bearer " + TOKEN
        body = json.dumps({"events": []} if ok else {"error": "unauthorized"}).encode()
        self.send_response(200 if ok else 401)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Token(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="couts-")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.srv = HTTPServer(("127.0.0.1", 0), Desk)
        self.srv.seen = []
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def run_tool(self, env_token=None, file_token=None):
        inst = self.home / "instance"
        inst.mkdir(exist_ok=True)
        if file_token:
            (inst / "web-token").write_text(file_token + "\n")
        env = {**os.environ, "HOME": str(self.home), "DISPATCH_HOME": str(self.home / "dispatch"),
               "MAESTRO_INSTANCE": str(inst),
               "MAESTRO_JOURNAL_URL": f"http://127.0.0.1:{self.srv.server_port}/api/journal"}
        env.pop("MAESTRO_WEB_TOKEN", None)
        if env_token:
            env["MAESTRO_WEB_TOKEN"] = env_token
        out = self.home / "out.json"
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "mesure_couts.py"), "--since", "2026-12-06",
                            "--until", "2026-12-06 12:00", "--json", str(out)],
                           env=env, capture_output=True, text=True, timeout=60)
        written = out.read_text() if out.exists() else ""
        for t in (env_token, file_token):
            if t:
                self.assertNotIn(t, r.stdout + r.stderr + written)
        return r, written

    def test_token_from_environment_or_instance(self):
        for kw in ({"env_token": TOKEN}, {"file_token": TOKEN}):
            with self.subTest(**kw):
                r, written = self.run_tool(**kw)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(json.loads(written)["tasks"]["total"]["tasks"], 0)
        self.assertEqual(self.srv.seen[0], ("/api/journal?day=2026-12-06", f"127.0.0.1:{self.srv.server_port}", "1"))

    def test_refusal_says_what_to_set(self):
        for kw in ({}, {"env_token": "wrong-secret"}, {"file_token": "pbkdf2_sha256$1$aa$bb"}):
            with self.subTest(**kw):
                r, written = self.run_tool(**kw)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("MAESTRO_WEB_TOKEN", r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                self.assertEqual(written, "")


if __name__ == "__main__":
    unittest.main()
