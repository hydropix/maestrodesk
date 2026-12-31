"""Order of "To decide" (docs/registry-desk.md#order): the question asked first on top, one rule for the registry items
(asked_at with a time, or date alone) and the task questions, on the PC and on the phone. The registry is read by open_loops,
then the page functions run in node, when present.
Run: python3 -m unittest tests.test_decide_order"""
import datetime as dt
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_decision_grisee import JS, NODE, const, fn  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "dispatch"))
import open_loops  # noqa: E402


def ts(*a):
    return dt.datetime(*a).timestamp()


def rows(*items):
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "open-loops.json"
        p.write_text(json.dumps({"items": [{"status": "open", "question": "Q", **i} for i in items]}), encoding="utf-8")
        return open_loops.open_items(path=p)


class AskedTs(unittest.TestCase):
    def test_forms(self):
        utc = dt.datetime(2026, 12, 30, 4, 43, tzinfo=dt.timezone.utc).timestamp()
        for item, want in (
                ({"date": "2026-12-24"}, ts(2026, 12, 24)),
                ({"asked_at": "2026-12-30 04:43"}, ts(2026, 12, 30, 4, 43)),
                ({"asked_at": "2026-12-30T04:43:10"}, ts(2026, 12, 30, 4, 43, 10)),
                ({"asked_at": "2026-12-30T04:43Z"}, utc),
                ({"asked_at": "2026-12-30T06:43+02:00"}, utc),
                ({"asked_at": "2026-12-30 in the evening"}, ts(2026, 12, 30)),
                ({"asked_at": "yesterday", "date": "2026-12-24"}, ts(2026, 12, 24)),
                ({"asked_at": "2026-12-30 04:43", "date": "2026-12-24"}, ts(2026, 12, 30, 4, 43)),
                ({"asked_at": None}, None), ({"date": "yesterday"}, None)):
            self.assertEqual(open_loops.asked_ts(item), want, item)

    def test_registry_order_unchanged(self):
        """The order of open_items is the one of the "To do" window: not touched by asked_ts."""
        got = rows({"id": "none"}, {"id": "iso", "asked_at": "2026-12-30T01:00"}, {"id": "space", "asked_at": "2026-12-30 04:43"},
                   {"id": "day", "date": "2026-12-24"})
        self.assertEqual([r["id"] for r in got], ["day", "space", "iso", "none"])


PAGE = """
const i18n = { t: (k) => k, many: (n) => n > 1 }, dur = String, taskTitle = () => '', decOrigin = () => '', loopTip = () => '', loopAge = () => '';
const histSteps = () => [], cardOpts = (c, o) => o, parseQuestion = (text) => ({ text, opts: [], subs: [], reco: '' });
const loopOptions = (l) => ({ text: l.question, opts: [], reco: '' }), taskById = () => ({}), decSent = () => false;
const D = %s;
%s
const g = adGroups();
console.log(JSON.stringify({ all: decItems().map((c) => c.key), shown: adIds(g), in: g.chantiers.map((x) => x.items.map((c) => c.key)) }));
"""


@unittest.skipUnless(NODE, "node missing")
class Order(unittest.TestCase):
    def page(self, items, tasks=()):
        """tasks: (id, asked_ts), newest first as /api/state gives them."""
        d = {"open_loops": rows(*items), "tasks": [{"id": i, "state": "needs_input", "question": "Q", "asked_ts": at, "ended_ago": 5} for i, at in tasks]}
        code = "\n".join([const(n) for n in ("openQs", "loopTasks", "adItems", "chTitle", "adIds", "byAsked")]
                         + [fn(n) for n in ("taskCard", "loopCard", "decItems", "adGroups")])
        r = subprocess.run([NODE, "-"], input=PAGE % (json.dumps(d), code), capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_both_date_forms_and_task_questions(self):
        got = self.page([{"id": "undated"}, {"id": "timed", "asked_at": "2026-12-30 04:43"}, {"id": "same-day", "date": "2026-12-30"},
                         {"id": "iso", "asked_at": "2026-12-30T01:00"}, {"id": "old", "date": "2026-12-24"}],
                        [("1231-080000-0002", ts(2026, 12, 31, 8)), ("1228-080000-0001", ts(2026, 12, 28, 8))])
        self.assertEqual(got["shown"], ["l:old", "t:1228-080000-0001", "l:same-day", "l:iso", "l:timed", "t:1231-080000-0002", "l:undated"])

    def test_equal_dates(self):
        """Registry order, then the tasks by id; undated ones the same, at the end."""
        at = ts(2026, 12, 24)
        got = self.page([{"id": "z", "date": "2026-12-24"}, {"id": "y"}, {"id": "a", "date": "2026-12-24"}, {"id": "b"}],
                        [("1224-000000-0002", at), ("1224-000000-0001", at)])
        self.assertEqual(got["shown"], ["l:z", "l:a", "t:1224-000000-0001", "t:1224-000000-0002", "l:y", "l:b"])

    def test_reminder_or_update_keeps_the_place(self):
        items = [{"id": "first", "date": "2026-12-20"}, {"id": "second", "asked_at": "2026-12-21 10:00"}]
        want = self.page(items)["shown"]
        items[0].update(last_reminded="2026-12-31", woken_at="2026-12-31", question="Rewritten", recommendation="A")
        self.assertEqual(self.page(items)["shown"], want)
        self.assertEqual(want, ["l:first", "l:second"])

    def test_chantiers(self):
        """Chantiers stay above the decisions alone: ranked by their oldest decision, same rule inside."""
        got = self.page([{"id": "alone", "date": "2026-12-01"}, {"id": "n2", "chantier": "new", "asked_at": "2026-12-30 09:00"},
                         {"id": "o2", "chantier": "old", "asked_at": "2026-12-31 09:00"}, {"id": "n1", "chantier": "new", "date": "2026-12-29"},
                         {"id": "o1", "chantier": "old", "date": "2026-12-10"}, {"id": "todo", "kind": "action", "date": "2026-11-01"}])
        self.assertEqual(got["shown"], ["c:old", "c:new", "l:alone"])
        self.assertEqual(got["in"], [["l:o1", "l:o2"], ["l:n1", "l:n2"]])
        self.assertEqual(got["all"][0], "l:alone")


if __name__ == "__main__":
    unittest.main()
