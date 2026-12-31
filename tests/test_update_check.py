"""Update indicator, server side (docs/update-check.md): engine.json reading, web/update_check.py against a fake GitHub
HTTP server (available, up to date, 404, setting 0 = no request, cache honoured and keyed on the installed commit,
forced refresh rate limit), remote URL parsing of bin/maestro, then GET /api/update on a test desk (dispatch venv).
No real network: the fake server listens on 127.0.0.1.
Run: python3 -m unittest tests.test_update_check"""
import importlib.machinery
import importlib.util
import json
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "web"))
import update_check  # noqa: E402

C1 = "1" * 40  # installed commit
C2 = "2" * 40


def sha(i):
    return f"{i:040x}"


def compare(n, shown=None):
    """GitHub compare answer: n upstream commits, `shown` of them listed (oldest first, as GitHub does)."""
    shown = n if shown is None else shown
    return {"status": "behind" if n else "identical", "ahead_by": n, "behind_by": 0,
            "commits": [{"sha": sha(100 + i), "commit": {"message": f"Change {i}\n\nbody", "author": {"date": "2026-12-01T10:00:00Z"},
                                                         "committer": {"date": f"2026-12-{1 + i % 28:02d}T10:00:00Z"}}}
                        for i in range(n - shown, n)]}


class FakeGitHub:
    """GET /repos/... answered with (code, body) of `answer`; requests kept in `hits` (path, headers)."""

    def __init__(self):
        self.answer = (200, compare(0))
        self.hits = []
        fake = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                fake.hits.append((self.path, dict(self.headers)))
                code, body = fake.answer
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def write_engine(path, **kw):
    rec = {"commit": C1, "describe": "v0.1.0-3-g1111111", "branch": "main", "repo": "owner/maestrodesk", "at": 1, **kw}
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps({k: v for k, v in rec.items() if v is not None}), encoding="utf-8")


class CheckerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.gh = FakeGitHub()
        self.now = [1_000_000.0]
        self.hours = 12
        self.engine = self.d / "engine.json"
        self.cache = [self.d / "web" / "update.json", self.d / "files" / "update.json"]
        write_engine(self.engine)

    def tearDown(self):
        self.gh.close()
        self.tmp.cleanup()

    def checker(self):
        return update_check.Checker(self.engine, self.cache, hours=lambda: self.hours, api=self.gh.base,
                                    clock=lambda: self.now[0], timeout=5)

    def test_read_engine_keeps_valid_fields(self):
        self.engine.write_text(json.dumps({"commit": "xyz", "repo": "a/b/c", "branch": "../x", "describe": "v1"}), encoding="utf-8")
        self.assertEqual(update_check.read_engine(self.engine), {"describe": "v1"})
        self.engine.write_text("not json", encoding="utf-8")
        self.assertEqual(update_check.read_engine(self.engine), {})
        self.assertEqual(update_check.read_engine(self.d / "absent.json"), {})

    def test_available(self):
        self.gh.answer = (200, compare(3))
        st = self.checker().status()
        self.assertTrue(st["enabled"])
        self.assertTrue(st["available"])
        self.assertEqual(st["behind"], 3)
        self.assertEqual([c["sha"] for c in st["commits"]], [sha(102)[:7], sha(101)[:7], sha(100)[:7]])  # newest first
        self.assertEqual(st["commits"][0]["title"], "Change 2")
        self.assertEqual(st["commits"][0]["date"], "2026-12-03T10:00:00Z")
        self.assertEqual(st["latest"], sha(102))
        self.assertEqual(st["installed"], "v0.1.0-3-g1111111")
        self.assertEqual(st["command"], "maestro update")
        self.assertEqual(st["changelog_url"], "https://github.com/owner/maestrodesk/blob/main/CHANGELOG.md")
        self.assertEqual(st["compare_url"], f"https://github.com/owner/maestrodesk/compare/{C1}...main")  # pending entries too
        self.assertIsNone(st["error"])
        self.assertEqual(st["checked_at"], self.now[0])
        path, headers = self.gh.hits[0]
        self.assertEqual(path, f"/repos/owner/maestrodesk/compare/{C1}...main")
        self.assertEqual(headers.get("User-Agent"), "MaestroDesk")
        self.assertEqual(headers.get("Accept"), "application/vnd.github+json")
        self.assertNotIn("Authorization", headers)

    def test_at_most_twenty_commits(self):
        self.gh.answer = (200, compare(25))
        st = self.checker().status()
        self.assertEqual(st["behind"], 25)
        self.assertEqual(len(st["commits"]), 20)
        self.assertEqual(st["commits"][0]["sha"], sha(124)[:7])
        self.assertEqual(st["latest"], sha(124))

    def test_up_to_date(self):
        self.gh.answer = (200, compare(0))
        st = self.checker().status()
        self.assertEqual((st["available"], st["behind"], st["commits"], st["error"]), (False, 0, [], None))
        self.assertIsNone(st["compare_url"])  # nothing to compare: the window links the CHANGELOG

    def test_errors_never_raise(self):
        self.gh.answer = (404, {"message": "Not Found"})
        st = self.checker().status()
        self.assertFalse(st["available"])
        self.assertIn("404", st["error"])
        self.gh.answer = (403, {"message": "API rate limit exceeded"})
        self.now[0] += 3600  # errors retried after min(interval, 1 h)
        st = self.checker().status()
        self.assertIn("rate limited", st["error"])
        self.gh.answer = (200, {"unexpected": True})
        self.now[0] += 3600
        self.assertIn("unexpected", self.checker().status()["error"])
        self.assertEqual(len(self.gh.hits), 3)
        down = update_check.Checker(self.engine, self.cache, hours=lambda: 12, api="http://127.0.0.1:9", clock=lambda: self.now[0] + 1e6, timeout=2)
        st = down.status()
        self.assertFalse(st["available"])
        self.assertIn("unreachable", st["error"])

    def test_setting_zero_means_no_request(self):
        self.hours = 0
        st = self.checker().status(refresh=True)
        self.assertEqual((st["enabled"], st["available"], st["error"]), (False, False, None))
        self.hours = "nonsense"
        self.assertFalse(self.checker().status()["enabled"])
        self.assertEqual(self.gh.hits, [])

    def test_unknown_version_means_no_request(self):
        for kw in ({"repo": None}, {"commit": None}, {"branch": None}):
            write_engine(self.engine, **kw)
            st = self.checker().status()
            self.assertFalse(st["enabled"], kw)
            self.assertIn("unknown", st["error"])
        self.engine.unlink()
        self.assertIn("missing", self.checker().status()["error"])
        self.assertEqual(self.gh.hits, [])

    def test_cache_honoured_and_keyed_on_the_installed_commit(self):
        self.gh.answer = (200, compare(2))
        c = self.checker()
        c.status()
        self.now[0] += 3600
        self.assertTrue(c.status()["available"])
        self.assertEqual(len(self.gh.hits), 1)
        # restart: the file cache is read, no new request
        self.assertEqual(self.checker().status()["behind"], 2)
        self.assertEqual(len(self.gh.hits), 1)
        self.assertTrue(self.cache[0].exists())
        self.assertEqual(self.cache[0].stat().st_mode & 0o777, 0o600)
        # past the interval: checked again
        self.now[0] += 12 * 3600
        self.gh.answer = (200, compare(0))
        self.assertFalse(c.status()["available"])
        self.assertEqual(len(self.gh.hits), 2)
        # a new installed commit (after maestro update): checked at once
        self.gh.answer = (200, compare(1))
        write_engine(self.engine, commit=C2)
        st = c.status()
        self.assertEqual(st["behind"], 1)
        self.assertEqual(len(self.gh.hits), 3)
        self.assertIn(C2, self.gh.hits[-1][0])

    def test_forced_refresh_rate_limited(self):
        c = self.checker()
        c.status()
        self.now[0] += 60
        c.status(refresh=True)
        self.assertEqual(len(self.gh.hits), 1)  # less than 5 min: cached answer
        self.now[0] += update_check.REFRESH_MIN
        self.gh.answer = (200, compare(4))
        self.assertEqual(c.status(refresh=True)["behind"], 4)
        self.assertEqual(len(self.gh.hits), 2)

    def test_branch_with_slash(self):
        write_engine(self.engine, branch="release/1.x")
        st = self.checker().status()
        self.assertTrue(self.gh.hits[0][0].endswith(f"{C1}...release/1.x"))
        self.assertEqual(st["changelog_url"], "https://github.com/owner/maestrodesk/blob/release/1.x/CHANGELOG.md")


@unittest.skipUnless(sys.platform.startswith("linux"), "bin/maestro imports pwd / grp (Linux)")
class RemoteUrlTest(unittest.TestCase):
    def test_github_repo(self):
        loader = importlib.machinery.SourceFileLoader("maestro_cli", str(ROOT / "bin" / "maestro"))
        spec = importlib.util.spec_from_loader("maestro_cli", loader)
        m = importlib.util.module_from_spec(spec)
        loader.exec_module(m)
        for url, want in (("https://github.com/owner/maestrodesk.git", "owner/maestrodesk"),
                          ("https://github.com/owner/maestrodesk", "owner/maestrodesk"),
                          ("https://github.com/owner/maestrodesk/", "owner/maestrodesk"),
                          ("https://token@github.com/owner/my.repo.git", "owner/my.repo"),
                          ("git@github.com:owner/maestrodesk.git", "owner/maestrodesk"),
                          ("ssh://git@github.com/owner/maestrodesk.git", "owner/maestrodesk"),
                          ("https://gitlab.com/owner/maestrodesk.git", ""),
                          ("https://github.com.evil.example/owner/x.git", ""),
                          ("/srv/git/maestrodesk", ""), ("", "")):
            self.assertEqual(m.github_repo(url), want, url)


try:
    import test_decisions as td  # noqa: E402  (Server: app.py on a free port, fake home)
    import test_layout as tl  # noqa: E402
    VENV = tl.VENV_PY.exists()
except ImportError:  # pragma: no cover
    VENV = False


@unittest.skipUnless(VENV, "venv de dispatch absent")
class ApiTest(unittest.TestCase):
    def setUp(self):
        self.gh = FakeGitHub()
        self.s = td.Server()
        self.s.env["MAESTRO_UPDATE_API"] = self.gh.base

    def tearDown(self):
        self.s.close()
        self.gh.close()

    def get(self, q=""):
        with urllib.request.urlopen(self.s.base + "/api/update" + q, timeout=20) as r:
            return json.loads(r.read())

    def test_api_update(self):
        write_engine(self.s.home / "engine.json")
        self.gh.answer = (200, compare(3))
        self.s.start()
        st = self.get()
        self.assertEqual((st["available"], st["behind"], st["latest"]), (True, 3, sha(102)))
        self.assertEqual(len(st["commits"]), 3)
        self.assertEqual(self.get()["behind"], 3)
        self.assertEqual(len(self.gh.hits), 1)  # cached
        self.assertTrue((self.s.layout.parent / "update.json").exists())

    def test_api_without_engine_json(self):
        self.s.start()
        st = self.get("?refresh=1")
        self.assertEqual((st["enabled"], st["available"]), (False, False))
        self.assertEqual(self.gh.hits, [])

    def test_api_setting_zero(self):
        write_engine(self.s.home / "engine.json")
        self.s.env["MAESTRO_UPDATE_CHECK_HOURS"] = "0"
        self.s.start()
        self.assertFalse(self.get("?refresh=1")["enabled"])
        self.assertEqual(self.gh.hits, [])


if __name__ == "__main__":
    unittest.main()
