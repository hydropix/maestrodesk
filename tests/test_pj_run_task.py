"""Director's attachments in run_task / follow_up (docs/attachments.md#from-the-producer): only files under the host's
~/.dispatch/uploads (outside, `..`, link out of it, missing, wrong depth, too many: refused, nothing launched), copy
with the desk's mechanism (pushfiles.push_files: Windows and posix argv, local machine), lines with the path on the
PC in the prompt, --add-dir, queue (copied at start), twin of another machine, injected message, failed copy.
Fake ssh / scp (`pushfiles._run`), fake Popen, temporary DISPATCH_HOME; no PC.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_pj_run_task"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import base64
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="pj-run-task-")
os.environ["DISPATCH_HOME"] = TMP.name
spec = importlib.util.spec_from_file_location("core_pj_run_task", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
follow_parts(core)

WIN_DIR = r"C:\Users\alice\.dispatch\outputs\pj-2026-12-21"
LIN_DIR = "/home/bob/.dispatch/outputs/pj-2026-12-21"
CFG = {
    "machines": {
        "pcwin": {"host": "pcwin", "shell": "cmd", "claude": "claude"},
        "pclin": {"host": "pclin", "shell": "posix", "claude": "claude"},
        "hote": {"host": "local", "shell": "posix", "claude": "claude", "transport": "local"},
    },
    "projects": {
        "pw": {"machine": "pcwin", "path": r"C:\p", "notes": ""},
        "pl": {"machine": "pclin", "path": "/home/bob/p", "notes": ""},
        "ph": {"machine": "hote", "path": TMP.name, "notes": ""},
    },
}


class R:
    def __init__(self, rc=0, out=b"", err=b""):
        self.returncode, self.stdout, self.stderr = rc, out, err


class FakePopen:
    calls = []

    def __init__(self, cmd, **kw):
        FakePopen.calls.append(cmd)
        self.pid = 999999


class PjRunTask(unittest.TestCase):
    def setUp(self):
        core.save_config(json.loads(json.dumps(CFG)))
        self.orig = (core.check_dir, core.subprocess.Popen, core.reach_check, core.launch_local, core.quota_route,
                     core.pushfiles._run)
        core.check_dir = lambda *a, **kw: ("ok", "")
        core.reach_check = lambda *a, **kw: None
        core.subprocess.Popen = FakePopen
        core.launch_local = lambda d, tid, cmd, cwd, wenv=None: (FakePopen.calls.append(cmd), {"pid": 999999})[1]
        FakePopen.calls.clear()
        self.ssh = []
        self.ssh_out = {"pcwin": ("noise\r\n" + WIN_DIR + "\r\n").encode(), "pclin": (LIN_DIR + "\n").encode()}
        self.fail = False

        def run(cmd, timeout):
            self.ssh.append(cmd)
            if self.fail:
                return R(255, b"", b"ssh: connect to host pcwin port 22: Connection timed out")
            host = cmd[-2] if cmd[0] == "ssh" else ""
            return R(0, self.ssh_out.get(host, b"") if cmd[0] == "ssh" else b"")
        core.pushfiles._run = run
        self.up = core.UPLOADS / "2026-12-21"
        self.up.mkdir(parents=True, exist_ok=True)
        self.img = self.up / "capture.png"
        self.img.write_bytes(b"png")

    def tearDown(self):
        (core.check_dir, core.subprocess.Popen, core.reach_check, core.launch_local, core.quota_route,
         core.pushfiles._run) = self.orig

    def tid(self, out):
        return out.split()[1]

    def prompt(self, tid):
        return (core.task_dir(tid) / "prompt.txt").read_text(encoding="utf-8")

    def refused(self, paths, words):
        before = len(list(core.TASKS.iterdir()))
        with self.assertRaises(ValueError) as e:
            core.run_task("pw", "regarde", attachments=paths)
        self.assertIn(words, str(e.exception))
        self.assertEqual((self.ssh, FakePopen.calls), ([], []))
        self.assertEqual(len(list(core.TASKS.iterdir())), before)  # nothing launched, no task folder

    # ---- refusals ----
    def test_hors_uploads(self):
        other = Path(TMP.name) / "secret.txt"
        other.write_text("x")
        self.refused([str(other)], "refusée")
        self.refused(["/etc/passwd"], "refusée")
        self.refused([str(core.HOME / "outputs" / "x.png")], "refusée")

    def test_point_point(self):
        self.refused([str(self.up) + "/../2026-12-21/capture.png"], "refusée")
        self.refused(["2026-12-21/../../config.json"], "refusée")

    def test_lien_vers_dehors(self):
        target = Path(TMP.name) / "dehors.png"
        target.write_bytes(b"x")
        link = self.up / "lien.png"
        try:
            link.symlink_to(target)
        except OSError:
            self.skipTest("no symlink")
        self.refused([str(link)], "refusée")

    def test_mauvaise_profondeur(self):
        (core.UPLOADS / "top.png").write_bytes(b"x")
        self.refused([str(core.UPLOADS / "top.png")], "refusée")
        (core.UPLOADS / "pas-une-date").mkdir(exist_ok=True)
        (core.UPLOADS / "pas-une-date" / "a.png").write_bytes(b"x")
        self.refused([str(core.UPLOADS / "pas-une-date" / "a.png")], "refusée")

    def test_absent(self):
        self.refused([str(self.up / "absente.png")], "introuvable")

    def test_trop(self):
        self.refused([str(self.img)] * 11, "10")

    # ---- copy ----
    def test_windows(self):
        out = core.run_task("pw", "regarde la capture", attachments=[str(self.img)])
        tid = self.tid(out)
        (ssh, scp) = self.ssh
        self.assertEqual(ssh[-2], "pcwin")
        ps = base64.b64decode(ssh[-1].rsplit(" ", 1)[1]).decode("utf-16-le")
        self.assertIn("'pj-2026-12-21'", ps)
        self.assertEqual(scp, ["scp", "-s", "-q", *core.pushfiles.SSH_OPTS, "--", str(self.img.resolve()),
                               "pcwin:/C:/Users/alice/.dispatch/outputs/pj-2026-12-21/"])
        p = self.prompt(tid)
        self.assertIn("copiés sur ce PC", p)
        self.assertIn("[pièce jointe : " + WIN_DIR + "\\capture.png]", p)
        self.assertLess(p.index("regarde la capture"), p.index("[pièce jointe"))
        self.assertIn("--add-dir", FakePopen.calls[-1][-1])
        self.assertIn(WIN_DIR, FakePopen.calls[-1][-1])
        meta = core.read_meta(core.task_dir(tid))
        self.assertEqual(meta["attachments"], [{"host": str(self.img.resolve()), "pc": WIN_DIR + "\\capture.png"}])

    def test_linux_et_rel(self):
        out = core.run_task("pl", "regarde", attachments=["2026-12-21/capture.png"])  # desk's "date/name" too
        ssh, scp = self.ssh
        self.assertIn('mkdir -p "$HOME/.dispatch/outputs/pj-2026-12-21"', ssh[-1])
        self.assertEqual(scp[-1], "pclin:" + LIN_DIR + "/")
        self.assertIn("[pièce jointe : " + LIN_DIR + "/capture.png]", self.prompt(self.tid(out)))

    def test_machine_locale(self):
        out = core.run_task("ph", "regarde", attachments=[str(self.img)])
        dest = core.OUTPUTS / "pj-2026-12-21" / "capture.png"
        self.assertEqual(dest.read_bytes(), b"png")
        self.assertEqual(self.ssh, [])
        self.assertIn("[pièce jointe : " + dest.as_posix() + "]", self.prompt(self.tid(out)))

    def test_sans_pieces_inchange(self):
        out = core.run_task("pw", "rien")
        self.assertEqual(self.ssh, [])
        self.assertNotIn("pièce jointe", self.prompt(self.tid(out)))
        self.assertNotIn("--add-dir", FakePopen.calls[-1][-1])

    def test_copie_echouee(self):
        self.fail = True
        before = len(list(core.TASKS.iterdir()))
        with self.assertRaises(ValueError) as e:
            core.run_task("pw", "regarde", attachments=[str(self.img)])
        self.assertIn("rien n'est lancé", str(e.exception))
        self.assertEqual(FakePopen.calls, [])
        self.assertEqual(len(list(core.TASKS.iterdir())), before)

    # ---- routes ----
    def test_jumeau_autre_machine(self):
        core.quota_route = lambda cfg, project, kind="run", **kw: {
            "action": "reroute", "project": "pl", "account": "a", "twin_account": "b", "why": "quota", "note": "",
            "level": "orange", "text": ""}
        core.run_task("pw", "regarde", attachments=[str(self.img)])
        self.assertEqual(self.ssh[0][-2], "pclin")  # copied to the twin's PC, not the asked project's

    def test_file_attente(self):
        core.quota_route = lambda cfg, project, kind="run", **kw: {
            "action": "queue", "project": project, "account": "a", "why": "quota", "note": "", "level": "rouge",
            "text": ""}
        out = core.run_task("pw", "regarde", attachments=[str(self.img)])
        tid = self.queued_id()
        self.assertIn(tid, out)
        self.assertEqual(self.ssh, [])  # nothing copied while it waits
        spec = json.loads((core.task_dir(tid) / "queue.json").read_text(encoding="utf-8"))
        self.assertEqual(spec["attachments"], [str(self.img.resolve())])
        core.quota_route = self.orig[4]
        core.start_queued(tid)
        self.assertEqual(self.ssh[0][-2], "pcwin")
        self.assertIn("[pièce jointe : " + WIN_DIR + "\\capture.png]", self.prompt(tid))

    def queued_id(self):
        return next(d.name for d in core.TASKS.iterdir()
                    if (d / "queue.json").exists() and not (d / "exit").exists() and core.read_meta(d).get("queued"))

    def test_file_attente_purgee(self):
        core.quota_route = lambda cfg, project, kind="run", **kw: {
            "action": "queue", "project": project, "account": "a", "why": "quota", "note": "", "level": "rouge",
            "text": ""}
        core.run_task("pw", "regarde", attachments=[str(self.img)])
        tid = self.queued_id()
        self.img.unlink()  # purged before the start
        core.quota_route = self.orig[4]
        self.assertIn("introuvable", core.start_queued(tid))
        self.assertEqual((core.task_dir(tid) / "exit").read_text(), "1")

    # ---- follow_up ----
    def done_task(self, project="pw"):
        tid = self.tid(core.run_task(project, "premier"))
        d = core.task_dir(tid)
        (d / "out.json").write_text(json.dumps({"type": "result", "session_id": "s1", "result": "fini"}) + "\n")
        (d / "exit").write_text("0")
        self.ssh.clear()
        FakePopen.calls.clear()
        return tid

    def test_follow_up_reprise(self):
        tid = self.done_task()
        out = core.follow_up(tid, "et celle-ci", attachments=[str(self.img)])
        new = next(d.name for d in core.TASKS.iterdir()
                   if (d / "meta.json").exists() and core.read_meta(d).get("parent") == tid)
        self.assertIn(new, out)
        self.assertEqual(self.ssh[0][-2], "pcwin")
        self.assertIn("[pièce jointe : " + WIN_DIR + "\\capture.png]", self.prompt(new))

    def test_follow_up_refus(self):
        tid = self.done_task()
        with self.assertRaises(ValueError):
            core.follow_up(tid, "et celle-ci", attachments=["/etc/passwd"])
        self.assertEqual((self.ssh, FakePopen.calls), ([], []))

    def test_follow_up_injecte(self):
        tid = self.done_task("pl")
        sent = []
        orig = core.live_task, core.slip, core.slip_reply
        core.live_task = lambda t: tid
        core.slip = lambda live, text, **kw: sent.append((live, text)) or {"via": "inbox"}
        core.slip_reply = lambda r: "injecté"
        try:
            core.follow_up(tid, "regarde aussi", attachments=[str(self.img)])
            self.assertEqual(self.ssh[0][-2], "pclin")
            self.assertEqual(sent[0][0], tid)
            self.assertTrue(sent[0][1].startswith("regarde aussi"))
            self.assertIn("[pièce jointe : " + LIN_DIR + "/capture.png]", sent[0][1])
            self.fail = True  # failed copy: nothing injected
            sent.clear()
            with self.assertRaises(ValueError):
                core.follow_up(tid, "encore", attachments=[str(self.img)])
            self.assertEqual(sent, [])
        finally:
            core.live_task, core.slip, core.slip_reply = orig


class Bureau(unittest.TestCase):
    def test_meme_mecanisme(self):
        sys.path.insert(0, str(ROOT / "web"))
        import files  # noqa: E402
        import pushfiles  # noqa: E402
        self.assertIs(files.push_files, pushfiles.push_files)
        self.assertIs(files.FileError, pushfiles.FileError)


if __name__ == "__main__":
    unittest.main()
