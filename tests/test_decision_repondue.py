"""Decisions answered, shared by every browser (web/answered.py) and age of registry items dated by `date`.
Store alone (no server), then app.py on a test port (dispatch venv; no browser): /api/state carries
dsig / answered_at / reasked, POST /api/decision/answered marks. Fake data in a temporary folder.
Run: python3 -m unittest tests.test_decision_repondue"""
import datetime as dt
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "web"))
sys.path.insert(0, str(HERE.parent / "dispatch"))
import lang_fr  # noqa: E402,F401
import answered  # noqa: E402
import open_loops  # noqa: E402
import test_decisions as td  # noqa: E402  (Server: app.py on a free port, fake home)
import test_layout as tl  # noqa: E402


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = [1_800_000_000.0]
        self.paths = [Path(self.tmp.name) / "web" / "answered.json", Path(self.tmp.name) / "files" / "answered.json"]
        self.store = answered.Store(self.paths, clock=lambda: self.now[0])

    def tearDown(self):
        self.tmp.cleanup()

    def test_mark_then_status_same_and_other_sig(self):
        self.store.mark("l:a", "0123456789abcdef", {"a"})
        self.assertEqual(self.store.status("l:a", "0123456789abcdef"), (self.now[0] * 1000, False))
        self.assertEqual(self.store.status("l:a", "fedcba9876543210"), (None, True))  # rewritten: reasked
        self.assertEqual(self.store.status("l:b", "0123456789abcdef"), (None, False))

    def test_persisted_and_reloaded(self):
        self.store.mark("t:1214-000000-abcd", "0123456789abcdef")
        again = answered.Store(self.paths)
        self.assertEqual(again.status("t:1214-000000-abcd", "0123456789abcdef")[0], self.now[0] * 1000)
        self.assertTrue(self.paths[0].exists())

    def test_no_expiry_before_max_age(self):
        self.store.mark("l:a", "0123456789abcdef", {"a"})
        self.now[0] += 3 * 86400  # 3 days later: still answered (no 2 h limit)
        self.assertIsNotNone(self.store.status("l:a", "0123456789abcdef")[0])

    def test_prune_closed_items_old_marks_and_cap(self):
        self.store.mark("l:a", "0123456789abcdef", {"a", "b"})
        self.store.mark("t:x", "0123456789abcdef", {"a", "b"})
        self.store.mark("l:b", "0123456789abcdef", {"b"})  # a closed: its mark goes
        self.assertEqual(self.store.status("l:a", "0123456789abcdef"), (None, False))
        self.assertIsNotNone(self.store.status("t:x", "0123456789abcdef")[0])  # tasks: kept
        self.store.mark("l:c", "0123456789abcdef", None)  # registry unreadable: l:b kept
        self.assertIsNotNone(self.store.status("l:b", "0123456789abcdef")[0])
        self.now[0] += (answered.MAX_AGE_DAYS + 1) * 86400
        self.store.mark("l:d", "0123456789abcdef", None)
        self.assertEqual(set(self.store.items), {"l:d"})
        for i in range(answered.MAX_ITEMS + 5):
            self.now[0] += 1
            self.store.mark(f"t:{i}", "0123456789abcdef")
        self.assertEqual(len(self.store.items), answered.MAX_ITEMS)
        self.assertNotIn("l:d", self.store.items)

    def test_invalid_refused(self):
        for key, sig in (("x:a", "0123456789abcdef"), ("l:", "0123456789abcdef"), ("l:a", "zz"), ("l:a/../b", "0123456789abcdef"), (None, None)):
            with self.assertRaises(answered.AnsweredError):
                self.store.mark(key, sig)

    def test_unwritable_keeps_previous(self):
        self.store.mark("l:a", "0123456789abcdef")
        for p in self.paths:
            p.parent.mkdir(parents=True, exist_ok=True)
            os.chmod(p.parent, 0o500)
        try:
            if os.access(self.paths[0].parent, os.W_OK):
                self.skipTest("root: folders always writable")
            with self.assertRaises(answered.AnsweredError):
                self.store.mark("l:b", "0123456789abcdef")
            self.assertNotIn("l:b", self.store.items)
        finally:
            for p in self.paths:
                os.chmod(p.parent, 0o700)

    def test_loop_sig_ignores_reminder_and_age(self):
        a = {"id": "a", "question": "Q ?", "recommendation": "R", "options": [{"label": "A", "description": ""}], "recommended": 0}
        self.assertEqual(answered.loop_sig(a), answered.loop_sig({**a, "last_reminded": "2026-12-14", "age_days": 3}))
        self.assertNotEqual(answered.loop_sig(a), answered.loop_sig({**a, "question": "Q2 ?"}))
        self.assertNotEqual(answered.loop_sig(a), answered.loop_sig({**a, "options": [{"label": "B", "description": ""}]}))

    def test_annotate_skips_answered_tasks(self):
        loops = [{"id": "a", "question": "Q"}]
        tasks = [{"id": "t1", "state": "needs_input", "answered": False, "question": "Q?"},
                 {"id": "t2", "state": "needs_input", "answered": True, "question": "Q?"},
                 {"id": "t3", "state": "done", "question": None}]
        self.store.mark("l:a", answered.loop_sig(loops[0]))
        self.store.annotate(loops, tasks)
        self.assertTrue(loops[0]["answered_at"])
        self.assertFalse(loops[0]["reasked"])
        self.assertEqual(tasks[0]["answered_at"], None)
        self.assertNotIn("dsig", tasks[1])
        self.assertNotIn("dsig", tasks[2])


class DateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "open-loops.json"

    def tearDown(self):
        self.tmp.cleanup()

    def items(self, *rows):
        self.path.write_text(json.dumps({"items": [{"status": "open", "question": "Q", **r} for r in rows]}), encoding="utf-8")
        return {r["id"]: r for r in open_loops.open_items(today=dt.date(2026, 12, 14), path=self.path)}

    def test_age_from_date_and_asked_at(self):
        got = self.items({"id": "d", "date": "2026-12-07"}, {"id": "dt", "date": "2026-12-13 12:12"},
                         {"id": "iso", "date": "2026-12-10T08:00:00+01:00"}, {"id": "a", "asked_at": "2026-12-11", "date": "2026-12-01"},
                         {"id": "none"}, {"id": "bad", "date": "hier"})
        self.assertEqual({k: v["age_days"] for k, v in got.items()}, {"d": 7, "dt": 1, "iso": 4, "a": 3, "none": None, "bad": None})
        self.assertEqual(got["dt"]["date"], "2026-12-13 12:12")  # sent to the desk (tooltip)

    def test_sorted_by_the_same_date(self):
        self.path.write_text(json.dumps({"items": [{"id": "new", "status": "open", "date": "2026-12-13"},
                                                   {"id": "old", "status": "open", "date": "2026-12-01 09:00"},
                                                   {"id": "nodate", "status": "open"}]}), encoding="utf-8")
        self.assertEqual([r["id"] for r in open_loops.open_items(path=self.path)], ["old", "new", "nodate"])


@unittest.skipUnless(tl.VENV_PY.exists(), "venv de dispatch absent")
class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = td.Server()
        cls.srv.set_loops([td.loop("a", "Faut-il A ?"), {**td.loop("b", "À faire : B"), "asked_at": None, "date": "2026-12-07 10:00"}])
        cls.srv.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def state(self):
        with urllib.request.urlopen(self.srv.base + "/api/state", timeout=10) as r:
            return {l["id"]: l for l in json.loads(r.read())["open_loops"]}

    def post(self, body, headers=None):
        req = urllib.request.Request(self.srv.base + "/api/decision/answered", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "X-Maestro": "1", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_flow(self):
        st = self.state()
        self.assertIsNone(st["a"]["answered_at"])
        self.assertFalse(st["a"]["reasked"])
        self.assertIsNotNone(st["b"]["age_days"])  # dated by `date`
        code, _ = self.post({"key": "l:a", "sig": st["a"]["dsig"]})
        self.assertEqual(code, 200)
        self.assertTrue(self.state()["a"]["answered_at"])  # answered, for every browser
        self.assertTrue((self.srv.layout.parent / "answered.json").exists())
        # Producer rewrites the question after the answer: reasked, not answered
        self.srv.set_loops([td.loop("a", "Faut-il A, version 2 ?"), {**td.loop("b", "À faire : B"), "date": "2026-12-07"}])
        time.sleep(0.05)
        st = self.state()
        self.assertIsNone(st["a"]["answered_at"])
        self.assertTrue(st["a"]["reasked"])
        self.assertEqual(self.post({"key": "l:a", "sig": st["a"]["dsig"]})[0], 200)
        st = self.state()
        self.assertTrue(st["a"]["answered_at"])
        self.assertFalse(st["a"]["reasked"])

    def test_refused(self):
        self.assertEqual(self.post({"key": "l:a", "sig": "nope"})[0], 400)
        self.assertEqual(self.post({"key": "../x", "sig": "0123456789abcdef"})[0], 400)
        self.assertEqual(self.post({"key": "l:a", "sig": "0123456789abcdef"}, {"X-Maestro": "0"})[0], 403)


if __name__ == "__main__":
    unittest.main()
