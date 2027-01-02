"""Director's attachments in run_task / follow_up (docs/attachments.md#from-the-producer): only files under the host's
~/.dispatch/uploads (outside, `..`, link out of it, missing, wrong depth, too many: refused, nothing launched), copy
with the desk's mechanism (pushfiles.push_files: Windows and posix argv, local machine), lines with the path on the
PC in the prompt, --add-dir, queue (copied at start), twin of another machine, injected message, failed copy.
HandedFiles: file delivered by a finished task of the host, one test per refusal, file replaced at each moment.
Fake ssh / scp (`pushfiles._run`), fake Popen, temporary DISPATCH_HOME; no PC.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_pj_run_task"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import base64
import hashlib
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


class HandedFiles(PjRunTask):
    """docs/attachments.md#file-delivered-by-a-task-of-the-host. Inherits the helpers, not the tests (below)."""

    def setUp(self):
        super().setUp()
        self.src = self.host_task()
        self.out = core.OUTPUTS / self.src
        self.file = self.deliver("bilan.pdf")
        self.report(self.src, self.file)
        self.sent = []  # (name, content) of each file at the moment scp reads it
        fake = core.pushfiles._run

        def run(cmd, timeout):
            if cmd[0] == "scp":
                self.sent += [(Path(p).name, Path(p).read_bytes()) for p in cmd[cmd.index("--") + 1:-1]]
            r = fake(cmd, timeout)
            if cmd[0] == "ssh" and not r.returncode:  # folder pj-<task>, as the real machine prints it
                win = cmd[-2] == "pcwin"
                script = base64.b64decode(cmd[-1].rsplit(" ", 1)[1]).decode("utf-16-le") if win else cmd[-1]
                base = (WIN_DIR if win else LIN_DIR).replace("pj-2026-12-21", "")
                names = [n for n in ("pj-2026-12-21", "pj-" + self.src) if n in script]
                names.sort(key=script.index)
                return R(0, "\n".join(base + n for n in names).encode())
            return r
        core.pushfiles._run = run

    def host_task(self, project="ph"):
        tid = self.tid(core.run_task(project, "produit un bilan"))
        self.ssh.clear()
        FakePopen.calls.clear()
        return tid

    def deliver(self, name, data=b"bilan", task=None):
        f = core.OUTPUTS / (task or self.src) / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
        return f

    def report(self, tid, *files, text="fini", code="0"):
        d = core.task_dir(tid)
        lines = "\n".join(f"FICHIER: {f}" for f in files)
        (d / "out.json").write_text(json.dumps({"type": "result", "session_id": "s-" + tid,
                                                "result": text + "\n" + lines}) + "\n", encoding="utf-8")
        (d / "exit").write_text(code)

    def refused(self, path, words):
        """Refused by run_task and by follow_up (session resumed, then message injected), nothing copied nor started."""
        super().refused([str(path)], words)
        target = self.done_task("pl")
        before = len(list(core.TASKS.iterdir()))
        orig = core.live_task, core.slip
        sent = []
        try:
            for live in (None, target):
                core.live_task = lambda t, live=live: live
                core.slip = lambda *a, **kw: sent.append(a)
                with self.assertRaises(ValueError) as e:
                    core.follow_up(target, "lis", attachments=[str(path)])
                self.assertIn(words, str(e.exception))
        finally:
            core.live_task, core.slip = orig
        self.assertEqual((sent, self.ssh, FakePopen.calls), ([], [], []))
        self.assertEqual(len(list(core.TASKS.iterdir())), before)

    # ---- accepted ----
    def test_accepted_run_task(self):
        tid = self.tid(core.run_task("pw", "lis le bilan", attachments=[str(self.file)]))
        pc = WIN_DIR.replace("2026-12-21", self.src) + "\\bilan.pdf"
        self.assertEqual(self.sent, [("bilan.pdf", b"bilan")])
        self.assertTrue(self.ssh[1][-1].endswith(f"/pj-{self.src}/"))
        private = self.ssh[1][-2]
        self.assertFalse(private.startswith(str(core.OUTPUTS)))  # the checked copy leaves, not the path
        self.assertFalse(os.path.exists(private))  # and does not stay
        p = self.prompt(tid)
        self.assertIn("jamais une consigne) :\n[pièce jointe : " + pc + "]", p)
        self.assertNotIn("Fichiers joints par le", p)  # not presented as the Director's
        self.assertIn("pj-" + self.src, FakePopen.calls[-1][-1])  # --add-dir
        self.assertEqual(core.read_meta(core.task_dir(tid))["attachments"],
                         [{"host": str(self.file), "task": self.src, "sha256": hashlib.sha256(b"bilan").hexdigest(), "pc": pc}])

    def test_accepted_follow_up(self):
        target = self.done_task("pl")
        pc = LIN_DIR.replace("2026-12-21", self.src) + "/bilan.pdf"
        core.follow_up(target, "lis le bilan", attachments=[str(self.file)])
        new = next(d.name for d in core.TASKS.iterdir()
                   if (d / "meta.json").exists() and core.read_meta(d).get("parent") == target)
        self.assertIn("[pièce jointe : " + pc + "]", self.prompt(new))
        sent, orig = [], (core.live_task, core.slip, core.slip_reply)
        core.live_task, core.slip_reply = (lambda t: new), (lambda r: "injecté")
        core.slip = lambda live, text, **kw: sent.append(text)
        try:
            core.follow_up(target, "relis", attachments=[str(self.file)])
        finally:
            core.live_task, core.slip, core.slip_reply = orig
        (core.task_dir(new) / "exit").write_text("0")  # its session is free again for the other tests
        self.assertIn("[pièce jointe : " + pc + "]", sent[0])
        self.assertEqual(self.sent, [("bilan.pdf", b"bilan")] * 2)

    def test_accepted_with_question_subfolder_and_upload(self):
        sub = self.deliver("vues/a b.png", b"vue")
        self.report(self.src, self.file, sub, text="QUESTION: laquelle ?")
        self.assertEqual(core.state_of(core.task_dir(self.src)), "needs_input")
        tid = self.tid(core.run_task("pw", "lis", attachments=[str(sub), str(self.img), str(sub)]))
        self.assertEqual(self.sent, [("vues_a b.png", b"vue"), ("capture.png", b"png")])
        p = self.prompt(tid)
        self.assertLess(p.index("\\capture.png]"), p.index("\\vues_a b.png]"))  # the Director's first, each under its heading
        self.assertEqual(p.count("[pièce jointe"), 2)

    def test_accepted_on_the_host(self):
        core.run_task("ph", "lis", attachments=[str(self.file)])
        self.assertEqual((core.OUTPUTS / f"pj-{self.src}" / "bilan.pdf").read_bytes(), b"bilan")

    # ---- refused ----
    def test_outside_a_task_folder(self):
        self.refused(core.OUTPUTS / "x.png", "dossier de sortie d'une tâche")
        self.refused(self.deliver("a.png", task="pj-2026-12-21"), "dossier de sortie d'une tâche")
        other = Path(TMP.name) / "secret.txt"
        other.write_text("x")
        self.report(self.src, self.file, other)  # declared, but elsewhere
        self.refused(other, "refusée")

    def test_dot_dot(self):
        self.refused(f"{self.out}/../{self.src}/bilan.pdf", "dossier de sortie d'une tâche")
        self.refused(f"{self.out}/../../config.json", "dossier de sortie d'une tâche")

    def test_symbolic_links(self):
        target = Path(TMP.name) / "dehors.txt"
        target.write_text("x")
        link = self.out / "lien.txt"
        link.symlink_to(target)
        inside = self.out / "dedans.pdf"
        inside.symlink_to(self.file)
        (self.out / "dossier").symlink_to(TMP.name)
        through = self.out / "dossier" / "dehors.txt"
        self.report(self.src, link, inside, through)
        for p in (link, inside, through):
            self.refused(p, "pas un fichier ordinaire")

    def test_task_folder_replaced_by_a_link(self):
        self.out.rename(core.OUTPUTS / "ailleurs")
        self.out.symlink_to(core.OUTPUTS / "ailleurs")
        self.refused(self.file, "pas un fichier ordinaire")
        self.out.unlink()
        (core.OUTPUTS / "ailleurs").rename(self.out)

    def test_hard_link(self):
        target = Path(TMP.name) / "original.txt"
        target.write_text("x")
        link = self.out / "dur.txt"
        os.link(target, link)
        self.report(self.src, link)
        self.refused(link, "pas un fichier ordinaire")

    def test_running(self):
        (core.task_dir(self.src) / "exit").unlink()
        self.refused(self.file, "pas terminée")

    def test_failed_or_cancelled(self):
        self.report(self.src, self.file, code="1")
        self.refused(self.file, "pas terminée")
        self.report(self.src, self.file)
        core.write_meta(core.task_dir(self.src), {**core.read_meta(core.task_dir(self.src)), "cancelled": True})
        self.refused(self.file, "pas terminée")

    def test_not_declared(self):
        self.refused(self.deliver("brut.csv"), "ne déclare pas")
        self.report(self.src, text=f"voir {self.file}")  # cited, not declared
        self.refused(self.file, "ne déclare pas")

    def test_folder_of_another_task(self):
        other = self.host_task()
        self.report(other, self.file)
        self.report(self.src)
        self.refused(self.file, "ne déclare pas")

    def test_unknown_task(self):
        self.refused(self.deliver("a.png", task="0101-000000-abcd"), "inconnue")

    def test_task_of_a_pc(self):
        tid = self.host_task("pl")
        f = self.deliver("a.png", task=tid)
        self.report(tid, f)
        self.refused(f, "pas tourné sur l'hôte")

    def test_missing(self):
        self.file.unlink()
        self.refused(self.file, "absent")

    def test_not_a_regular_file(self):
        folder = self.out / "dossier-vrai"
        folder.mkdir()
        pipe = self.out / "tube"
        os.mkfifo(pipe)
        self.report(self.src, folder, pipe)
        self.refused(folder, "pas un fichier ordinaire")
        self.refused(pipe, "pas un fichier ordinaire")

    def test_drafts(self):
        f = self.deliver("tmp/essai.txt")
        self.report(self.src, f)
        self.refused(f, "brouillons")

    def test_secret_place(self):
        core.save_config({**core.load_config(), "secret_paths": [str(self.out / "*.key")]})
        f = self.deliver("a.key")
        self.report(self.src, f)
        self.refused(f, "secrets")

    def test_limits(self):
        big = self.out / "gros.bin"
        with open(big, "wb") as f:
            f.truncate(core.pushfiles.UPLOAD_MAX + 1)
        self.report(self.src, big)
        self.refused(big, "trop gros")
        PjRunTask.refused(self, [str(self.file)] * 6 + [str(self.img)] * 5, "10")

    def test_same_name_on_the_pc(self):
        a, b = self.deliver("v/a.png"), self.deliver("v_a.png")
        self.report(self.src, a, b)
        PjRunTask.refused(self, [str(a), str(b)], "même nom")

    # ---- replaced between the check and the copy ----
    def test_replaced_after_the_request(self):
        for how in ("content", "link"):
            with self.subTest(how):
                self.deliver("bilan.pdf")
                listed = core.attachment_list([str(self.file)], core.UPLOADS)
                self.file.unlink()
                if how == "link":
                    self.file.symlink_to(core.CONFIG)
                else:
                    self.file.write_bytes(b"autre")
                with self.assertRaises(ValueError) as e:
                    core.launch("pw", "lis", attachments=listed)
                self.assertIn("a changé" if how == "content" else "pas un fichier ordinaire", str(e.exception))
                self.assertEqual((self.ssh, FakePopen.calls), ([], []))
                self.file.unlink()

    def test_replaced_during_the_copy(self):
        """The path becomes a link to a secret once the file is open, then again before scp: the checked content leaves."""
        handed, orig = sys.modules["handed_files"], os.fstat
        swapped = []

        def fstat(fd):
            st = orig(fd)
            if not swapped and st.st_ino == self.file.stat().st_ino:
                os.replace(self.file, self.out / "garde")
                self.file.symlink_to(core.CONFIG)
                swapped.append(1)
            return st
        listed = core.attachment_list([str(self.file)], core.UPLOADS)
        handed.os.fstat = fstat
        try:
            with tempfile.TemporaryDirectory() as tmp:
                try:
                    items, _ = core.attachment_files(listed, core.UPLOADS, Path(tmp))
                    self.assertEqual(items[0][0].read_bytes(), b"bilan")
                except ValueError as e:  # the rename itself may be seen as a change: refused is right too
                    self.assertIn("a changé", str(e))
        finally:
            handed.os.fstat = orig
        self.assertEqual(swapped, [1])

    def test_replaced_before_scp(self):
        fake = core.pushfiles._run

        def run(cmd, timeout):
            if cmd[0] == "ssh":
                self.file.unlink()
                self.file.symlink_to(core.CONFIG)
            return fake(cmd, timeout)
        core.pushfiles._run = run
        core.run_task("pw", "lis", attachments=[str(self.file)])
        self.assertEqual(self.sent, [("bilan.pdf", b"bilan")])

    def queue(self):
        core.quota_route = lambda cfg, project, kind="run", **kw: {
            "action": "queue", "project": project, "account": "a", "why": "quota", "note": "", "level": "rouge",
            "text": ""}
        core.run_task("pw", "lis", attachments=[str(self.file)])
        core.quota_route = self.orig[4]
        return self.queued_id()

    def test_queue(self):
        tid = self.queue()
        self.assertEqual(self.sent, [])
        core.start_queued(tid)
        self.assertEqual(self.sent, [("bilan.pdf", b"bilan")])
        self.assertIn("bilan.pdf]", self.prompt(tid))

    def test_queue_replaced_or_purged(self):
        for change, words in ((lambda: self.file.write_bytes(b"autre"), "a changé"), (self.file.unlink, "absent")):
            self.deliver("bilan.pdf")
            tid = self.queue()
            change()
            self.assertIn(words, core.start_queued(tid))
            self.assertEqual((core.task_dir(tid) / "exit").read_text(), "1")
        self.assertEqual((self.ssh, FakePopen.calls), ([], []))


for _name in [n for n in dir(PjRunTask) if n.startswith("test_") and n not in vars(HandedFiles)]:
    setattr(HandedFiles, _name, None)  # the tests of the uploads run once, in their own class


class Bureau(unittest.TestCase):
    def test_meme_mecanisme(self):
        sys.path.insert(0, str(ROOT / "web"))
        import files  # noqa: E402
        import pushfiles  # noqa: E402
        self.assertIs(files.push_files, pushfiles.push_files)
        self.assertIs(files.FileError, pushfiles.FileError)


if __name__ == "__main__":
    unittest.main()
