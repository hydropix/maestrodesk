"""Director's images for a worker (docs/attachments.md): files.push_files (ssh that creates the folders and prints
their path, then scp -s; Windows, posix, local machine, unreachable PC), and web/task_talk.py worker_attachments as used
by the message to the lead and the meetings (validated "date/name" only, lines with the path on the PC, nothing
sent when the copy fails). Fake `run` and fake dispatch functions, no PC, no browser.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_pj_worker"""
import base64
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))
import files as F  # noqa: E402
import uploads as U  # noqa: E402

WIN_DIR = r"C:\Users\alice\.dispatch\outputs\pj-2026-12-19"


class R:
    def __init__(self, rc=0, out=b"", err=b""):
        self.returncode, self.stdout, self.stderr = rc, out, err


class Push(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pj-worker-")
        self.src = Path(self.tmp.name) / "capture.png"
        self.src.write_bytes(b"png")
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def run_ok(self, out):
        def run(cmd, timeout):
            self.calls.append((cmd, timeout))
            return R(0, out if cmd[0] == "ssh" else b"")
        return run

    def test_windows(self):
        m = {"host": "pc1", "shell": "cmd"}
        res = F.push_files(m, [(self.src, "2026-12-19", "capture.png")], "/unused",
                           run=self.run_ok(("noise\r\n" + WIN_DIR + "\r\n").encode()))
        self.assertEqual(res, [(WIN_DIR + r"\capture.png", WIN_DIR)])
        (ssh, t1), (scp, t2) = self.calls
        self.assertEqual(ssh[:2], ["ssh", *F.SSH_OPTS][:2])
        self.assertEqual(ssh[-2], "pc1")
        self.assertTrue(ssh[-1].startswith("powershell -NoProfile -NonInteractive -EncodedCommand "))
        ps = base64.b64decode(ssh[-1].rsplit(" ", 1)[1]).decode("utf-16-le")
        self.assertIn(r"'.dispatch\outputs\' + $n", ps)
        self.assertIn("'pj-2026-12-19'", ps)
        self.assertEqual(scp, ["scp", "-s", "-q", *F.SSH_OPTS, "--", str(self.src),
                               "pc1:/C:/Users/alice/.dispatch/outputs/pj-2026-12-19/"])
        self.assertLess(t2, 100)  # synchronous request behind a proxy that cuts at about 100 s

    def test_posix_deux_jours(self):
        m = {"host": "lin", "shell": "posix"}
        other = Path(self.tmp.name) / "log.txt"
        other.write_bytes(b"x")
        out = b"/home/bob/.dispatch/outputs/pj-2026-12-19\n/home/bob/.dispatch/outputs/pj-2026-12-18\n"  # order of the days of items
        res = F.push_files(m, [(self.src, "2026-12-19", "capture.png"), (other, "2026-12-18", "log.txt")], "/unused",
                           run=self.run_ok(out))
        self.assertEqual([p for p, _ in res], ["/home/bob/.dispatch/outputs/pj-2026-12-19/capture.png",
                                               "/home/bob/.dispatch/outputs/pj-2026-12-18/log.txt"])
        self.assertEqual(len(self.calls), 3)  # one ssh, one scp per folder
        self.assertIn('mkdir -p "$HOME/.dispatch/outputs/pj-2026-12-19"', self.calls[0][0][-1])

    def test_local(self):
        root = Path(self.tmp.name) / "outputs"
        res = F.push_files({"transport": "local"}, [(self.src, "2026-12-19", "capture.png")], root,
                           run=lambda *a: self.fail("no ssh for the local machine"))
        dest = root / "pj-2026-12-19" / "capture.png"
        self.assertEqual(res, [(dest.as_posix(), dest.parent.as_posix())])
        self.assertEqual(dest.read_bytes(), b"png")

    def test_injoignable_et_reponse_bizarre(self):
        m = {"host": "pc1", "shell": "cmd"}
        with self.assertRaises(F.FileError) as c:
            F.push_files(m, [(self.src, "2026-12-19", "capture.png")], "/u", run=lambda cmd, t: R(255, err=b"Connection timed out"))
        self.assertEqual(c.exception.code, 503)
        with self.assertRaises(F.FileError) as c:
            F.push_files(m, [(self.src, "2026-12-19", "capture.png")], "/u", run=self.run_ok(b"C:\\autre\\dossier\r\n"))
        self.assertEqual(c.exception.code, 502)
        self.assertEqual(len(self.calls), 1)  # no scp after a wrong answer
        with self.assertRaises(F.FileError):
            F.push_files(m, [(self.src, "../x", "capture.png")], "/u", run=self.run_ok(b""))


try:
    os.environ.setdefault("DISPATCH_CODE", str(ROOT / "dispatch"))
    _tmp = tempfile.TemporaryDirectory(prefix="pj-worker-app-")
    os.environ.setdefault("DISPATCH_HOME", str(Path(_tmp.name) / "d"))
    os.environ.setdefault("MAESTRO_TRANSCRIPTS", str(Path(_tmp.name) / "tr"))
    _spec = importlib.util.spec_from_file_location("app_pj_worker", ROOT / "web" / "app.py")
    app = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(app)
    SKIP = ""
except ImportError as e:  # mcp missing outside the dispatch venv
    app, SKIP = None, str(e)


@unittest.skipIf(SKIP, SKIP)
class Api(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pj-worker-api-")
        (Path(self.tmp.name) / "uploads").mkdir()
        self.store = U.Store(Path(self.tmp.name) / "uploads")
        self.rel = self.store.save("image.png", b"png")["rel"]
        self.pushed, self.sent = [], []
        d = app.dispatch
        self.saved = {k: getattr(d, k) for k in ("load_config", "task_dir", "read_meta", "state_of", "live_task",
                                                  "slip", "resume", "read_output", "TASKS", "meeting_dir", "read_meeting", "meeting_say", "meeting_open",
                                                  "meeting_summary")}
        self.saved_store, self.saved_push = app.task_talk.UPLOADS, app.files.push_files
        app.task_talk.UPLOADS = self.store
        d.load_config = lambda: {"machines": {"pc1": {"host": "pc1", "shell": "cmd"}},
                                 "projects": {"proj": {"machine": "pc1", "path": r"C:\p"}}}
        d.task_dir = lambda tid: Path(self.tmp.name) / tid
        d.read_meta = lambda p: {"machine": "pc1"}
        d.state_of = lambda p: "running"
        d.live_task = lambda tid: tid
        d.slip = lambda tid, text, by="", desk=False: (self.sent.append(text), {"via": "inbox"})[1]
        d.meeting_dir = lambda mid: Path(self.tmp.name) / mid
        d.read_meeting = lambda p: {"id": p.name, "machine": "pc1"}
        d.meeting_say = lambda mid, text, pj_dirs=None: (self.sent.append((text, pj_dirs)), {"id": mid})[1]
        d.meeting_open = lambda project, subject, context, **kw: (self.sent.append((context, kw.get("pj_dirs"))), {"id": "r1"})[1]
        d.meeting_summary = lambda p: {"id": p.name}

        def push(machine, items, root):
            self.pushed.append((machine["host"], [(str(p), day, n) for p, day, n in items]))
            return [(WIN_DIR + "\\" + n, WIN_DIR) for _, _, n in items]
        app.files.push_files = push

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(app.dispatch, k, v)
        app.task_talk.UPLOADS, app.files.push_files = self.saved_store, self.saved_push
        self.tmp.cleanup()

    def line(self):
        return app.i18n.marker("attachment", WIN_DIR + r"\capture.png")

    def test_message_au_lead(self):
        r = app.direct_follow_up("0101-000000-test", "regarde", [self.rel])
        self.assertEqual(r["mode"], "slip")
        self.assertEqual(self.sent, ["regarde\n" + self.line()])
        self.assertEqual(self.pushed[0][0], "pc1")
        self.assertEqual(self.pushed[0][1][0][1:], (self.rel.split("/")[0], "capture.png"))
        # Image only: accepted; nothing at all: refused
        self.sent.clear()
        app.direct_follow_up("0101-000000-test", "", [self.rel])
        self.assertEqual(self.sent, [self.line()])
        with self.assertRaises(ValueError):
            app.direct_follow_up("0101-000000-test", "", [])

    def finished(self, resume, other):
        """Finished task of session "s"; `other` = meta of another task of the same session."""
        d = app.dispatch
        d.TASKS = Path(self.tmp.name) / "tasks"
        for tid, meta in (("0101-000000-test", {}), ("0101-000001-next", other)):
            (d.TASKS / tid).mkdir(parents=True)
            (d.TASKS / tid / "meta.json").write_text(json.dumps({"task_id": tid, "machine": "pc1", "project": "proj",
                                                                 "prompt_preview": "x", "session_id": "s", **meta}))
        (d.TASKS / "0101-000000-test" / "exit").write_text("0")
        d.task_dir = lambda tid: d.TASKS / tid
        d.read_meta = lambda p: json.loads((p / "meta.json").read_text())
        d.read_output = lambda p: None
        d.state_of = lambda p: "done"
        d.live_task = lambda tid: None
        d.resume = resume

    def test_devance_par_une_autre_reprise(self):
        """The Producer resumes the session while the desk's message starts: injected there, not lost."""
        def resume(*a, **k):
            app.dispatch.live_task = lambda tid: "0101-000001-next"
            raise app.dispatch.SessionBusy("occupée")
        self.finished(resume, {"session_id": "another"})
        r = app.direct_follow_up("0101-000000-test", "regarde")
        self.assertEqual((r["mode"], r["task"]), ("slip", "0101-000001-next"))
        self.assertEqual(self.sent, ["regarde"])

    def test_suite_deja_en_file_refusee(self):
        started = []
        self.finished(lambda *a, **k: started.append(a), {"queued": {"at": 1}})
        with self.assertRaises(ValueError):
            app.direct_follow_up("0101-000000-test", "regarde")
        self.assertEqual((started, self.sent), ([], []))

    def test_reunion(self):
        app.meeting_post("say", {"id": "r1", "text": "et ça ?", "attachments": [self.rel]})
        self.assertEqual(self.sent, [("et ça ?\n" + self.line(), [WIN_DIR])])
        self.sent.clear()
        app.meeting_post("say", {"id": "r1", "text": "sans image"})
        self.assertEqual(self.sent, [("sans image", [])])
        self.sent.clear()
        app.meeting_post("open", {"project": "proj", "subject": "S", "context": "", "attachments": [self.rel]})
        self.assertEqual(self.sent, [(self.line(), [WIN_DIR])])

    def test_refus_sans_envoi(self):
        for bad in (["../../etc/passwd"], ["2026-12-19/absent.png"], "pas-une-liste", [self.rel] * 11):
            with self.assertRaises((ValueError, U.UploadError), msg=bad):
                app.direct_follow_up("0101-000000-test", "x", bad)
        self.assertEqual(self.sent, [])

        def down(*a):
            raise F.FileError(503, "machine injoignable")
        app.files.push_files = down
        with self.assertRaises(F.FileError):
            app.meeting_post("say", {"id": "r1", "text": "x", "attachments": [self.rel]})
        self.assertEqual(self.sent, [])  # the copy failed: the message is not sent


if __name__ == "__main__":
    unittest.main()
