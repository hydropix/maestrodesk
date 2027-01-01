"""Card of the host PC: its login is read now, not only at the daily check (docs/worker-token.md): a real web/app.py with a
temporary HOME, health.json written as at 8 am; badge of the desk (loginFacts of pc-cards.js) in node, when present.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_host_login"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import datetime as dt
import json
import time
import unittest
import urllib.request
from pathlib import Path

import test_decisions as td  # noqa: E402  (Server)
import test_layout as tl  # noqa: E402
import test_worker_token as wt  # noqa: E402  (badge in node)

SECRET = "fake-value-never-shown"


def when(days):
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0) + dt.timedelta(days=days)


def iso(days):
    return when(days).isoformat()


@unittest.skipUnless(tl.VENV_PY.exists(), "dispatch venv missing")
class HostCard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = cls.s = td.Server()
        cls.addClassCleanup(s.close)
        home = Path(s.tmp.name) / "home"
        (home / ".claude").mkdir(parents=True)
        cls.cred = home / ".claude/.credentials.json"
        s.env["HOME"] = str(home)
        s.home.mkdir(parents=True, exist_ok=True)
        (s.home / "config.json").write_text(json.dumps({"projects": {}, "machines": {
            "host": {"host": "localhost", "shell": "posix", "transport": "local"},
            "pc": {"host": "pc-alias", "shell": "cmd"}}}), encoding="utf-8")
        s.start()

    def login(self, content):
        """Writes the credentials file of the host: a number = days before the login expires."""
        self.cred.unlink(missing_ok=True)
        if isinstance(content, (int, float)):
            content = json.dumps({"claudeAiOauth": {"accessToken": SECRET, "refreshToken": SECRET,
                                                    "refreshTokenExpiresAt": int(when(content).timestamp() * 1000)}})
        if content is not None:
            self.cred.write_bytes(content.encode() if isinstance(content, str) else content)

    def cards(self, maestro, host, pc=None):
        """health.json of the daily check -> health of each card in /api/state."""
        (self.s.home / "health.json").write_text(json.dumps({"checked": iso(-0.2), "maestro": maestro,
                                                             "machines": {"host": host, "pc": pc or {}}}), encoding="utf-8")
        with urllib.request.urlopen(self.s.base + "/api/state", timeout=10) as r:
            body = r.read().decode()
        self.assertNotIn(SECRET, body)
        return {m["name"]: m["health"] for m in json.loads(body)["machines"]}

    def assert_days(self, entry, days):
        self.assertAlmostEqual((dt.datetime.fromisoformat(entry["expires"]) - when(days)).total_seconds(), 0, delta=60)

    def alert(self, entry):
        """Badge of the card of the desk for this entry, None = no warning."""
        badge = wt.Badge()
        badge.NOW = int(time.time() * 1000)
        return badge.facts(**entry)[1]

    def test_signed_in_again_after_the_check(self):
        for name, maestro, host in (
                ("about to expire at 8 am", {"state": "ok", "expires": iso(2)}, {"state": "ok", "expires": iso(2)}),
                ("expired at 8 am", {"state": "ok", "expires": iso(-1)}, {"state": "error"}),
                ("no login to read at 8 am", {"state": "error"}, {"state": "error"})):
            with self.subTest(name):
                self.login(30)
                got = self.cards(maestro, host)["host"]
                self.assert_days(got, 30)
                self.assertNotEqual(got.get("state"), "error")
                if wt.NODE:
                    self.assertIsNone(self.alert(got))

    def test_a_real_problem_still_shows(self):
        for name, live, maestro, host in (
                ("same login as at 8 am, refused", 20, None, {"state": "error"}),
                ("renewed but already passed", -0.5, {"state": "ok", "expires": iso(-3)}, {"state": "error"}),
                ("expires soon", 2.5, {"state": "ok", "expires": iso(2.5)}, {"state": "ok", "expires": iso(2.5)}),
                ("now expires sooner than at 8 am", 2.5, {"state": "ok", "expires": iso(25)}, {"state": "ok", "expires": iso(25)}),
                ("nothing known of the check", 20, {}, {"state": "error"})):
            with self.subTest(name):
                self.login(live)
                if maestro is None:  # exactly the date the check saw
                    ms = json.loads(self.cred.read_text())["claudeAiOauth"]["refreshTokenExpiresAt"]
                    maestro = {"state": "ok", "expires": dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).isoformat()}
                got = self.cards(maestro, host)["host"]
                self.assert_days(got, live)
                self.assertEqual(got.get("state"), host["state"])
                if wt.NODE:
                    self.assertIsNotNone(self.alert(got))

    def test_no_date_to_read_keeps_the_daily_check(self):
        host = {"state": "error", "expires": iso(2)}
        for name, content in (("absent", None), ("empty", ""), ("not JSON", "{"), ("not text", b"\xff\xfe"), ("a list", "[]"),
                              ("no login", "{}"), ("no date", '{"claudeAiOauth": {}}'),
                              ("date as text", '{"claudeAiOauth": {"refreshTokenExpiresAt": "soon"}}'),
                              ("date out of range", '{"claudeAiOauth": {"refreshTokenExpiresAt": 1e30}}')):
            with self.subTest(name):
                self.login(content)
                self.assertEqual(self.cards({"state": "ok", "expires": iso(2)}, host)["host"], host)

    def test_other_pcs_keep_the_daily_check(self):
        self.login(30)
        pc = {"state": "error", "expires": iso(2)}
        self.assertEqual(self.cards({"state": "ok", "expires": iso(2)}, {"state": "ok"}, pc)["pc"], pc)


if __name__ == "__main__":
    unittest.main()
