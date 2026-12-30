"""Registry upkeep (dispatch/registry_upkeep.py) and watch of the read memory (dispatch/memory_watch.py), "Curve" tab
of the Memory window, archived decisions in the journal, journal source "producer" with desk.jsonl lines —
docs/registry.md. Temporary folders only, no network, no matplotlib.
Run: tests/run.sh rapide registry_upkeep"""
import datetime as dt
import importlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="registry-test-")
T = Path(TMP.name)
os.environ.update({"DISPATCH_HOME": str(T / "dispatch"), "MAESTRO_OPEN_LOOPS": str(T / "maestro/open-loops.json"),
                   "MAESTRO_MEMORY": str(T / "memory"), "MAESTRO_TRANSCRIPTS": str(T / "transcripts"),
                   "MAESTRO_DIR": str(T / "maestro"), "MAESTRO_MEMWATCH_DIR": str(T / "memwatch"),
                   "MAESTRO_HOOK": str(T / "maestro/hook.sh")})
(T / "dispatch/tasks").mkdir(parents=True)
(T / "maestro").mkdir()
sys.path.insert(0, str(ROOT / "dispatch"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from desk_src import desk_js  # noqa: E402
for m in ("core", "registry_upkeep", "memory_watch"):
    sys.modules.pop(m, None)
R = importlib.import_module("registry_upkeep")
M = importlib.import_module("memory_watch")
LOOPS = R.LOOPS
TODAY = dt.date(2026, 12, 13)
OLD, RECENT = "2026-11-30", "2026-12-08"


def reg(*items):
    LOOPS.write_text(json.dumps({"_doc": "test", "items": list(items)}), encoding="utf-8")
    os.chmod(LOOPS, 0o640)


def it(iid, status="open", asked=OLD, reminded="2026-12-05", **kw):
    return {"id": iid, "project": "p", "question": f"question {iid}", "status": status, "asked_at": asked,
            "last_reminded": reminded, **kw}


def items():
    return {i["id"]: i for i in json.loads(LOOPS.read_text(encoding="utf-8"))["items"]}


def quiet(fn, *a, **kw):
    with redirect_stdout(io.StringIO()) as buf:
        res = fn(*a, **kw)
    return res, buf.getvalue()


def run(**kw):
    kw.setdefault("waiting", lambda tid: False)
    return quiet(R.run, TODAY, **kw)


class Upkeep(unittest.TestCase):
    def setUp(self):
        for p in (T / "memory").glob("**/*"):
            if p.is_file():
                p.unlink()
        for p in (T / "maestro").glob("open-loops.json*"):
            p.unlink()

    def archive(self):
        p = R.archive_path(TODAY)
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []

    def test_archive_except_cited(self):
        reg(it("a", "done"), it("b", "dropped"), it("c", "done"), it("d", "done"),
            it("w", "todo", when={"all": ["loop c closed", "hours 8-20"]}),
            it("z", "dormant", dormant_at="2026-12-01", when="loop d closed"))
        run()
        left = items()
        self.assertEqual(sorted(left), ["c", "d", "w", "z"])
        arch = self.archive()
        self.assertEqual(sorted(a["id"] for a in arch), ["a", "b"])
        self.assertTrue(all(a["archived"] == "2026-12-13" for a in arch))
        self.assertEqual(R.archive_path(TODAY).stat().st_mode & 0o777, 0o644)
        self.assertEqual(oct(LOOPS.stat().st_mode & 0o777), oct(0o640))  # permissions kept
        bak = json.loads((LOOPS.parent / "open-loops.json.bak").read_text(encoding="utf-8"))
        self.assertEqual(len(bak["items"]), 6)
        # 2nd run: nothing new, archive without duplicates; "c" archived once "w" is closed
        run()
        self.assertEqual(len(self.archive()), 2)
        reg(*[dict(v, status="done") if k == "w" else v for k, v in items().items()])
        run()
        self.assertEqual(sorted(items()), ["d", "z"])
        self.assertEqual(sorted(a["id"] for a in self.archive()), ["a", "b", "c", "w"])

    def test_cited_by_done_or_dropped_kept(self):
        """`loop <id> done|dropped` protect the cited item like `closed` (archived = missing = condition unknown)."""
        reg(it("c", "done"), it("d", "dropped"), it("e", "done"),
            it("w", "todo", when="loop c done"), it("x", "open", when={"not": "loop d dropped"}))
        run()
        self.assertEqual(sorted(items()), ["c", "d", "w", "x"])

    def test_existing_archive_extended(self):
        R.ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
        R.archive_path(TODAY).write_text(json.dumps([{"id": "old", "status": "done"}]), encoding="utf-8")
        reg(it("a", "done"))
        run()
        self.assertEqual([a["id"] for a in self.archive()], ["old", "a"])
        self.assertTrue(R.archive_path(TODAY).with_name("open-loops-2026.json.bak").exists())

    def test_sleep_and_exclusions(self):
        reg(it("sleepy"), it("never_reminded", reminded=None), it("recent", asked=RECENT),
            it("kept", keep=True), it("urgent", urgent=True), it("deadline", until="2026-12-30"),
            it("armed", when="at 2026-12-20"), it("frozen", freeze={"account": "personal"}), it("prohibited", constraint=True),
            it("override", quota_override={"account": "work"}), it("task", task_id="t1"),
            it("old_todo", "todo"))
        run(waiting=lambda tid: tid == "t1")
        st = {k: v["status"] for k, v in items().items()}
        self.assertEqual(st.pop("sleepy"), "dormant")
        self.assertEqual(items()["sleepy"]["dormant_at"], "2026-12-13")
        self.assertEqual(items()["sleepy"]["question"], "question sleepy")  # content kept
        self.assertEqual(st.pop("old_todo"), "todo")
        self.assertEqual(set(st.values()), {"open"}, st)

    def test_wake_then_not_asleep_again(self):
        reg(it("x"))
        run()
        self.assertEqual(items()["x"]["status"], "dormant")
        reg(dict(items()["x"], status="open"))  # the Producer (or the user through it) wakes it
        run()
        x = items()["x"]
        self.assertEqual((x["status"], x["woken_at"], x.get("dormant_at")), ("open", "2026-12-13", None))
        run()
        self.assertEqual(items()["x"]["status"], "open")  # next run: still awake
        quiet(R.run, TODAY + dt.timedelta(days=10), waiting=lambda t: False)
        self.assertEqual(items()["x"]["status"], "dormant")  # 10 days after waking

    def test_dry_run_writes_nothing(self):
        reg(it("a", "done"), it("x"))
        before = LOOPS.read_bytes()
        _, out = run(dry=True)
        self.assertEqual(LOOPS.read_bytes(), before)
        self.assertFalse(R.archive_path(TODAY).exists())
        self.assertFalse((LOOPS.parent / "open-loops.json.bak").exists())
        self.assertIn("Dry run", out)
        self.assertIn("archived [a]", out)
        self.assertIn("asleep [x]", out)

    def test_invalid_registry_refused(self):
        LOOPS.write_text('{"items": [{"id": "a", "status": "done"}, {"id": "a", "status": "open"}]}', encoding="utf-8")
        with self.assertRaises(R.Refused):
            run()
        LOOPS.write_text('{"items": [', encoding="utf-8")
        self.assertEqual(quiet(R.main, [])[0], 1)
        self.assertFalse(R.archive_path(TODAY).exists())

    def test_duplicate_exact_merged(self):
        """An exact copy (registry written by python, out of the check-loops.sh hook) is merged with an alert,
        and the registry is rewritten even when nothing else changes."""
        reg(it("dup", asked=RECENT), it("dup", asked=RECENT), it("b", asked=RECENT))
        _, out = run()
        self.assertIn("ALERT: duplicate id 'dup'", out)
        data = json.loads(LOOPS.read_text(encoding="utf-8"))["items"]
        self.assertEqual([i["id"] for i in data], ["dup", "b"])
        _, out = run()  # second run: nothing left to say
        self.assertNotIn("duplicate", out)

    def test_duplicate_different_week_dry_not_blocked(self):
        reg(it("dup", "dormant", dormant_at="2026-12-10"), it("dup", "open"))
        rows, out = quiet(R.week, TODAY)
        self.assertEqual([r["id"] for r in rows], ["dup"])
        self.assertIn("WARNING: duplicate id 'dup'", out)
        before = LOOPS.read_bytes()
        self.assertEqual(quiet(R.main, ["--dry-run"])[0], 0)
        self.assertEqual(quiet(R.main, ["--week"])[0], 0)
        with redirect_stdout(io.StringIO()), self.assertRaises(R.Refused) as e:
            R.run(TODAY, waiting=lambda tid: False)
        self.assertIn("different contents", str(e.exception))
        self.assertEqual(LOOPS.read_bytes(), before)

    def test_check_loops_after_bash(self):
        """The hook also runs after a Bash command that names the registry (python json.dump): duplicate refused."""
        hook = ROOT / "maestro/.claude/hooks/check-loops.sh"
        reg(it("dup"), it("dup"))
        bash = {"tool_name": "Bash", "tool_input": {"command": "python3 -c 'import json' # ~/maestro/open-loops.json"}}
        r = subprocess.run(["sh", str(hook)], input=json.dumps(bash), capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn('id "dup" duplicated', r.stderr)
        other = {"tool_name": "Bash", "tool_input": {"command": "ls"}}
        r = subprocess.run(["sh", str(hook)], input=json.dumps(other), capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_concurrent_write(self):
        reg(it("a", "done"), it("b"))
        real, calls = R.read_registry, []

        def racy(*a, **kw):
            res = real(*a, **kw)
            if not calls:  # the Producer writes just after our read
                d = json.loads(LOOPS.read_text(encoding="utf-8"))
                d["items"].append(it("new", asked=RECENT))
                LOOPS.write_text(json.dumps(d), encoding="utf-8")
            calls.append(1)
            return res
        R.read_registry = racy
        try:
            _, out = run()
        finally:
            R.read_registry = real
        self.assertIn("starting again", out)
        self.assertEqual(sorted(items()), ["b", "new"])  # the Producer's addition is not lost
        self.assertEqual([a["id"] for a in self.archive()], ["a"])

    def test_week(self):
        reg(it("x", "dormant", dormant_at="2026-12-10"), it("stale", "dormant", dormant_at="2026-11-20"), it("o"))
        rows, out = quiet(R.week, TODAY)
        self.assertEqual([r["id"] for r in rows], ["x"])
        self.assertIn("[x]", out)
        self.assertIn("Dormant in total: 2", out)

    # ---------- promises without a trigger ----------

    def todo(self, iid, asked=OLD, **kw):
        return it(iid, "todo", asked=asked, **{"reminded": None, **kw})

    def test_stale_threshold_and_exclusions(self):
        rows = [self.todo("day7", asked="2026-12-06"), self.todo("day8", asked="2026-12-05"), self.todo("oldest", asked="2026-11-01"),
                self.todo("armed", when="at 2026-12-20"), self.todo("rule", constraint=True),
                self.todo("frozen", freeze={"account": "work"}), self.todo("override", quota_override={"account": "work"}),
                self.todo("kept", keep=True), self.todo("urgent", urgent=True), self.todo("until", until="2026-12-30"),
                self.todo("seen", reminded="2026-12-12"), it("decision"), it("closed", "done"), it("asleep", "dormant")]
        got = [(i["id"], n) for i, n in R.stale(rows, TODAY)]
        # keep / urgent / until: no trigger either, and the last promises to hide
        self.assertEqual(got, [("oldest", 42), ("kept", 13), ("urgent", 13), ("until", 13), ("day8", 8)])

    def test_stale_dates_missing_or_free(self):
        rows = [self.todo("none", asked=None), self.todo("free", asked="early December"), self.todo("number", asked=12),
                self.todo("future", asked="2062-12-01"), self.todo("iso", asked="2026-12-01T10:00:00"),
                self.todo("second_field", asked="last week", date="2026-12-12"), self.todo("dated", asked="?", date="2026-11-30 09:00")]
        got = [(i["id"], n) for i, n in R.stale(rows, TODAY)]
        self.assertEqual(got, [("dated", 13), ("iso", 12), ("none", None), ("free", None), ("number", None), ("future", None)])
        self.assertIn("6 `todo`", R.stale_text(R.stale(rows, TODAY)))
        self.assertIn("(4 undated)", R.stale_text(R.stale(rows, TODAY)))

    def test_stale_text_bounded(self):
        rows = R.stale([self.todo(f"promise-number-{k:03d}") for k in range(120)], TODAY)
        s = R.stale_text(rows)
        self.assertLessEqual(len(s.encode()), 600)
        shown = s.count("promise-number-")
        self.assertTrue(s.endswith(f"(13 d) … + {120 - shown} more"), s)
        self.assertEqual(R.stale_text(rows, room=None).count("promise-number-"), 120)
        self.assertEqual(R.stale_text([]), "")

    def test_stale_only_reported(self):
        reg(self.todo("forgotten"))
        before = LOOPS.read_bytes()
        for _ in range(2):
            _, out = run()
            self.assertIn("forgotten (13 d)", out)
        self.assertIn("forgotten (13 d)", run(dry=True)[1])
        self.assertIn("forgotten (13 d)", quiet(R.week, TODAY)[1])
        self.assertEqual(LOOPS.read_bytes(), before)
        old, R.STALE_DAYS = R.STALE_DAYS, 0
        try:
            self.assertNotIn("forgotten", run()[1])
        finally:
            R.STALE_DAYS = old

    # ---------- long histories ----------

    def steps(self, a, b):
        return [f"2026-12-{1 + k // 10:02d} 1{k % 10}:00 : step {k} " + "x" * 80 for k in range(a, b)]

    def rebuilt(self, iid):
        """Whole history of an item: archived steps, then those left in the registry (or in its archived copy)."""
        arch = self.archive()
        item = items().get(iid) or next(a for a in arch if a.get("id") == iid)
        moved = sorted((a for a in arch if a.get("history_of") == iid), key=lambda a: a["n"])
        self.assertEqual([a["n"] for a in moved], list(range(1, len(moved) + 1)))  # no hole, no duplicate
        left = item["historique"].split(" | ")
        m = R.MOVED.fullmatch(left[0])
        self.assertEqual(int(m[1]), len(moved))
        return [a["step"] for a in moved] + left[1:]

    def test_history_moved_nothing_lost(self):
        all_steps = self.steps(0, 50)
        reg(it("long", asked=RECENT, historique=" | ".join(all_steps)), self.todo("promise", historique=" | ".join(all_steps)),
            it("short", asked=RECENT, historique="one | two"), it("no_history", asked=RECENT),
            it("odd", asked=RECENT, historique=["x" * 5000]))
        _, out = run()
        self.assertIn("histories shortened 2", out)
        for iid in ("long", "promise"):
            self.assertLess(len(items()[iid]["historique"]), R.HISTORY_MAX // 2 + 100)
            self.assertEqual(self.rebuilt(iid), all_steps)
        self.assertIn("history_of: long]", items()["long"]["historique"])
        self.assertEqual(items()["short"]["historique"], "one | two")
        self.assertNotIn("historique", items()["no_history"])
        self.assertEqual(items()["odd"]["historique"], ["x" * 5000])
        # second run: nothing changes
        reg_bytes, arch = LOOPS.read_bytes(), R.archive_path(TODAY).read_bytes()
        run()
        self.assertEqual((LOOPS.read_bytes(), R.archive_path(TODAY).read_bytes()), (reg_bytes, arch))
        # new steps, second move: the count goes on; then closed and archived: still linked
        more = self.steps(50, 90)
        reg(dict(items()["long"], historique=" | ".join([items()["long"]["historique"], *more])))
        run()
        self.assertEqual(self.rebuilt("long"), all_steps + more)
        reg(dict(items()["long"], status="done"))
        run()
        self.assertNotIn("long", items())
        self.assertEqual(self.rebuilt("long"), all_steps + more)

    def test_history_last_step_and_date(self):
        reg(it("one", asked=RECENT, historique="y" * 5000),
            it("last", asked=RECENT, historique="2026-12-02 10:00 : start | 11:00 : " + "z" * 5000))
        run()
        self.assertEqual(items()["one"]["historique"], "y" * 5000)  # a step is never cut
        h = items()["last"]["historique"]
        self.assertTrue(h.startswith("[+1 (… 2026-12-02) → memory/archive, history_of: last] | 11:00 : zzz"), h[:90])
        before = LOOPS.read_bytes()
        run()
        self.assertEqual(LOOPS.read_bytes(), before)

    def test_history_not_touched_when_asleep_or_closed(self):
        h = " | ".join(self.steps(0, 50))
        reg(it("sleepy", historique=h), it("closed", "done", historique=h))
        run()
        self.assertEqual((items()["sleepy"]["status"], items()["sleepy"]["historique"]), ("dormant", h))
        self.assertEqual([a["historique"] for a in self.archive()], [h])

    def test_history_dry_run(self):
        reg(it("long", asked=RECENT, historique=" | ".join(self.steps(0, 50))))
        before = LOOPS.read_bytes()
        self.assertIn("shortened [long]", run(dry=True)[1])
        self.assertEqual(LOOPS.read_bytes(), before)
        self.assertFalse(R.archive_path(TODAY).exists())

    def test_history_archive_failure(self):
        """Archive not written, or read back different: registry identical, exit code 1."""
        reg(it("long", keep=True, historique=" | ".join(self.steps(0, 50))))
        before, real = LOOPS.read_bytes(), R.write_atomic

        def full_disk(path, *a, **kw):
            raise OSError(28, "No space left on device")

        def truncated(path, text, *a, **kw):
            real(path, text[:-20], *a, **kw)
        for fake in (full_disk, truncated):
            R.write_atomic = fake
            try:
                with self.assertRaises(R.Refused):
                    run()
                self.assertEqual(LOOPS.read_bytes(), before)
                if fake is full_disk:
                    self.assertEqual(quiet(R.main, [])[0], 1)
            finally:
                R.write_atomic = real
        self.assertEqual(LOOPS.read_bytes(), before)

    def test_history_step_added_meanwhile(self):
        """The Producer appends steps after the archive was written: started again, nothing lost nor archived twice."""
        first, added, real = self.steps(0, 50), self.steps(50, 56), R.write_atomic
        reg(it("long", asked=RECENT, historique=" | ".join(first)))

        def racy(path, *a, **kw):
            real(path, *a, **kw)
            if path != LOOPS and "long" in items() and len(items()["long"]["historique"].split(" | ")) == 50:
                reg(it("long", asked=RECENT, historique=" | ".join(first + added)))
        R.write_atomic = racy
        try:
            _, out = run()
        finally:
            R.write_atomic = real
        self.assertIn("starting again", out)
        self.assertEqual(self.rebuilt("long"), first + added)

    def test_history_fits_the_desk(self):
        import open_loops
        self.assertLess(R.HISTORY_MAX, open_loops.MAX_TEXT)  # the desk cuts the end: the newest steps

    def test_task_waiting(self):
        d = T / "dispatch/tasks/t-run"
        d.mkdir(parents=True, exist_ok=True)
        (d / "meta.json").write_text(json.dumps({"machine": "m", "started": 0}), encoding="utf-8")
        self.assertTrue(R.task_waiting("t-run"))      # running (no exit file)
        self.assertFalse(R.task_waiting("unknown"))  # purged task
        self.assertFalse(R.task_waiting(None))

    def test_journal_reads_archive(self):
        """The desk journal keeps archived decisions (web/journal.py)."""
        from types import SimpleNamespace
        sys.path.insert(0, str(ROOT / "web"))
        journal = importlib.import_module("journal")
        reg(it("a", "done", asked="2026-12-01T10:00:00"), it("b", asked="2026-12-02T10:00:00"),
            it("c", asked="2026-12-10T10:00:00", historique=" | ".join(self.steps(0, 50))))
        run()
        reg(*[dict(v, status="done") if k == "c" else v for k, v in items().items()])  # moved steps, then closed: one event
        run()
        tr = T / "jtr"
        (tr / "memory").mkdir(parents=True, exist_ok=True)
        if (tr / "memory/archive").exists():
            (tr / "memory/archive").unlink()
        os.symlink(R.ARCHIVE_DIR, tr / "memory/archive")
        ev = journal.Journal.loops(SimpleNamespace(loops_path=LOOPS, transcripts=tr))
        self.assertEqual(sorted((e["id"], e["st"]) for e in ev), [("a", "ok"), ("b", "cx"), ("c", "ok")])

    def test_check_loops_accepts_dormant(self):
        reg(it("x", "dormant"))
        hook = ROOT / "maestro/.claude/hooks/check-loops.sh"
        inp = json.dumps({"tool_input": {"file_path": str(LOOPS)}})
        r = subprocess.run(["sh", str(hook)], input=inp, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)


# ---------- watch of the read memory ----------

def usage(b, cached=0.8):
    return {"input_tokens": 3, "cache_read_input_tokens": int(b * cached), "cache_creation_input_tokens": b - 3 - int(b * cached)}


def fake_transcripts(folder: Path, days=9, start=dt.datetime(2026, 12, 5, 9, 0, tzinfo=dt.timezone.utc), fork_name="fork"):
    """Fake transcripts in Claude Code's format: per day, a start-up (~38.5k, slowly rising), a compaction (~51.7k),
    a /clear on some days (new `derived-from` file, or command in the same file); a fork (history copied with its
    dates, compaction included); a resume in the same file; a subtask (sidechain)."""
    folder.mkdir(parents=True, exist_ok=True)
    n = 0

    def e(kind, at, **kw):
        nonlocal n
        n += 1
        base = {"type": kind, "timestamp": at.isoformat().replace("+00:00", "Z"), "uuid": f"u{n}", "sessionId": "s",
                "entrypoint": "cli", "version": "2.1.330", "isSidechain": False}
        return {**base, **kw}

    def asst(at, mid, b, **kw):
        return e("assistant", at, message={"id": mid, "model": "claude-opus-5-5", "usage": usage(b)}, **kw)

    first = None
    for d in range(days):
        t = start + dt.timedelta(days=d)
        grow = 37800 + d * 150
        rows = [e("attachment", t, attachment={"type": "hook_additional_context", "hookEvent": "SessionStart",
                                               "content": ["x" * (7000 + d * 40)]}),
                e("user", t + dt.timedelta(seconds=5), message={"role": "user", "content": "hello"}),
                asst(t + dt.timedelta(seconds=9), f"m{d}a", grow + (d * 37) % 300),
                asst(t + dt.timedelta(seconds=9), f"m{d}a", grow + (d * 37) % 300),  # same message in 2 entries
                asst(t + dt.timedelta(minutes=5), f"m{d}b", grow + 20000),
                asst(t + dt.timedelta(minutes=6), f"m{d}side", 9000, isSidechain=True),
                e("system", t + dt.timedelta(hours=4), subtype="compact_boundary", content="Conversation compacted"),
                asst(t + dt.timedelta(hours=4, minutes=1), f"m{d}c", 51200 + d * 170 + (d * 53) % 400),
                asst(t + dt.timedelta(hours=4, minutes=3), f"m{d}d", 70000)]
        if d == 1:  # /clear in the same file
            rows += [e("user", t + dt.timedelta(hours=7), message={"role": "user", "content":
                                                                     "<command-name>/clear</command-name>"}),
                     asst(t + dt.timedelta(hours=7, minutes=1), f"m{d}e", grow + 900)]
        if d in (4, 7):  # /clear = new transcript starting with `derived-from`
            tc = t + dt.timedelta(hours=7)
            clear = [{"type": "derived-from", "sessions": [{"id": f"jour{d}", "via": "clear"}], "timestamp": tc.isoformat()},
                     e("attachment", tc, attachment={"hookEvent": "SessionStart", "content": "y" * 7000}),
                     asst(tc + dt.timedelta(minutes=1), f"m{d}e", grow + 900)]
            (folder / f"clear{d}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in clear), encoding="utf-8")
        if d == 5:  # resume (--continue) in the same file
            rows += [e("attachment", t + dt.timedelta(hours=9), attachment={"hookEvent": "SessionStart", "content": "z"}),
                     asst(t + dt.timedelta(hours=9, minutes=1), f"m{d}r", 66000)]
        (folder / f"jour{d}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        first = first or rows
    rows = first[:8] + [asst(start + dt.timedelta(days=2, hours=2), "fork-new", 61000)]  # copy up to after the compaction
    (folder / f"{fork_name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


class Watch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fake_transcripts(M.TRANSCRIPTS)
        (M.MAESTRO / "CLAUDE.md").write_text("# Producer\n" + "rule\n" * 2000, encoding="utf-8")
        M.MEM.mkdir(parents=True, exist_ok=True)
        (M.MEM / "MEMORY.md").write_text("- [a](a.md) — b\n" * 40, encoding="utf-8")
        M.HOOK.write_text('#!/bin/sh\ncat >/dev/null\necho "ACTIVE CONSTRAINTS"\necho "$CLAUDE_PROJECT_DIR" > "$CLAUDE_PROJECT_DIR/session-context.md"\n'
                          'ls "$CLAUDE_PROJECT_DIR"\n', encoding="utf-8")

    def test_b_points(self):
        pts = M.b_points()
        kinds = {}
        for p in pts:
            kinds.setdefault(p["kind"], []).append(p["B"])
        self.assertEqual(len(kinds["start"]), 9)
        self.assertEqual(len(kinds["compact"]), 9)
        self.assertEqual(len(kinds["clear"]), 3)
        self.assertEqual(sorted(kinds["resume"]), [61000, 66000])  # fork (1st new message) + resume in the same file
        self.assertEqual(kinds["start"][0], 37800)
        self.assertTrue(all(b < 45000 for b in kinds["start"] + kinds["clear"]))
        self.assertTrue(all(b > 50000 for b in kinds["compact"]))
        self.assertNotIn(9000, [p["B"] for p in pts])  # sidechain ignored
        self.assertEqual(pts[0]["hook_tokens"], 2000)
        self.assertEqual(sorted(p["B"] for p in pts if p["kind"] == "compact")[0], 51200)  # nothing from the fork
        out = io.StringIO()
        M.families(pts, out=lambda s: out.write(s + "\n"))
        self.assertIn("compact", out.getvalue())

    def test_file_order(self):
        """Copy named before the original (same copied dates): the original (oldest last activity) first."""
        with tempfile.TemporaryDirectory() as d:
            old = M.TRANSCRIPTS
            M.TRANSCRIPTS = Path(d)
            try:
                fake_transcripts(Path(d), days=3, fork_name="aaa-fork")
                pts = M.b_points()
            finally:
                M.TRANSCRIPTS = old
        self.assertEqual([p["B"] for p in pts if p["kind"] == "resume"], [61000])
        self.assertEqual(len([p for p in pts if p["kind"] == "start"]), 3)
        self.assertEqual(len([p for p in pts if p["kind"] == "compact"]), 3)

    def test_snapshot_and_curve(self):
        reg(it("a"), it("b", "todo"), it("c", "dormant"), it("d", "done"))
        rc, out = quiet(M.main, [])
        self.assertEqual(rc, 0)
        row = json.loads((M.OUT / "snapshots.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual((row["active"], row["dormant"], row["items"]), (2, 1, 4))
        self.assertGreater(row["claude_md"]["tokens"], 2500)
        self.assertIsNotNone(row["hook"])
        self.assertFalse((M.MAESTRO / "session-context.md").exists())  # hook run on a copy
        page = (M.OUT / "curve.html").read_text(encoding="utf-8")
        self.assertIn("<svg", page)
        self.assertIn("After compaction", page)
        self.assertEqual(len((M.OUT / "b.jsonl").read_text(encoding="utf-8").splitlines()), 23)
        # 2nd snapshot the same day: one point per day on the curve
        quiet(M.main, [])
        self.assertEqual(len(M.daily(M.load_jsonl(M.OUT / "snapshots.jsonl"))), 1)


PROBE = """
import json, sys
sys.path[:0] = [sys.argv[1] + '/web', sys.argv[1] + '/dispatch']
import app
c = app.maestro_memory()['courbe']
print(json.dumps(None if c is None else {k: c[k] for k in ('points', 'snapshots')} | {'svg': c['html'].count('<svg')}))
"""


class CurveTab(unittest.TestCase):
    """"Curve" tab of the Memory window: memory_watch.curve() and /api/memory (web/registry_view.py)."""

    def test_empty(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(M.curve(d))

    def test_snapshots_only(self):
        with tempfile.TemporaryDirectory() as d:
            row = {"date": "2026-12-13", "at": "2026-12-13T07:00:00+01:00", "claude_md": {"bytes": 35, "tokens": 10},
                   "memory_md": None, "hook": None, "registry": {"bytes": 7, "tokens": 2}, "active": 1, "dormant": 0}
            M.append_jsonl(Path(d) / "snapshots.jsonl", row)
            c = M.curve(d)
        self.assertEqual((c["points"], c["snapshots"]), (0, 1))
        self.assertIn("no point in the transcripts", c["html"])  # empty B panel: a message, no empty axes
        self.assertEqual(c["html"].count("<svg"), 2)
        self.assertNotIn('class="pt', c["html"])  # classes prefixed mc- (no clash with the desk CSS)

    def test_api_memory(self):
        venv = Path.home() / "dispatch/.venv/bin/python"
        if not venv.exists():
            self.skipTest("dispatch venv missing")
        with tempfile.TemporaryDirectory() as d:
            env = {**os.environ, "MAESTRO_MEMORY": d, "MAESTRO_MEMWATCH_DIR": d + "/mw"}
            run_probe = lambda: subprocess.run([str(venv), "-c", PROBE, str(ROOT)], env=env, capture_output=True,  # noqa: E731
                                               text=True, timeout=60, cwd=d)
            out = run_probe()
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(out.stdout.strip().splitlines()[-1], "null")
            M.write_jsonl(Path(d) / "mw/b.jsonl", [{"at": f"2026-12-{n:02d}T09:00:09Z", "kind": k, "B": b}
                                                   for n in range(5, 14) for k, b in (("start", 38000 + n), ("compact", 51000 + n))]
                          + [{"at": "2026-12-09T15:00:00Z", "kind": "clear", "B": 39000}] * 5)
            out = run_probe()
            self.assertEqual(out.returncode, 0, out.stderr)
            got = json.loads(out.stdout.strip().splitlines()[-1])
            self.assertEqual((got["points"], got["svg"]), (23, 1))


class JournalDesk(unittest.TestCase):
    """Journal source "producer" with a desk.jsonl line: `st` was undefined in Journal.desk (NameError)."""

    def test_desk_lines(self):
        sys.path.insert(0, str(ROOT / "web"))
        journal = importlib.import_module("journal")
        with tempfile.TemporaryDirectory() as d:
            j = object.__new__(journal.Journal)
            j.home = Path(d)
            (Path(d) / "desk.jsonl").write_text(
                json.dumps({"at": "2026-12-13T10:00:00+00:00", "action": "end_meeting", "status": "refused",
                            "target": "m1", "reason": "too recent"}) + "\n"
                + json.dumps({"at": "2026-12-13T10:05:00+00:00", "action": "box_new", "status": "applied", "target": "b"}) + "\n",
                encoding="utf-8")
            ev = journal.Journal.desk(j)
        self.assertEqual([e["st"] for e in ev], ["err", "ok"])
        self.assertEqual(ev[0]["d"], "too recent")


class Wiring(unittest.TestCase):
    def test_desk_wiring(self):
        js = desk_js()
        for needle in ("['courbe', i18n.t('ui.courbe')]", "['dormant', i18n.t('ui.en_sommeil')", "memCurveHtml(d.courbe)",
                       "it.dormant_at && i18n.t('ui.en_sommeil_depuis_le_c1'"):
            self.assertIn(needle, js)
        self.assertIn(".mem-curve .mc-sk3", (ROOT / "web" / "static" / "app.css").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
