"""wait_desk: a desk that answers 401/403 fails at once with the isolation message, without retrying."""
import http.server
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wait_desk as wd  # noqa: E402


def serve(code):
    hits = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(code)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, hits


class TestWaitDesk(unittest.TestCase):
    def test_refusal_fails_at_once(self):
        for code in (401, 403):
            srv, hits = serve(code)
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)
            t = time.time()
            with self.assertRaises(RuntimeError) as cm:
                wd.wait_desk(f"http://127.0.0.1:{srv.server_port}")
            self.assertEqual(str(cm.exception), "isolation absente : lance via tests/isolated.sh")
            self.assertEqual(len(hits), 1, "no retry")
            self.assertLess(time.time() - t, 3)

    def test_answer_ok(self):
        srv, _ = serve(200)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.assertTrue(wd.wait_desk(f"http://127.0.0.1:{srv.server_port}"))

    def test_nothing_listening(self):
        self.assertFalse(wd.wait_desk("http://127.0.0.1:9", tries=2))


if __name__ == "__main__":
    unittest.main()
