"""Large task files (docs/architecture.md#flow): 500 MB ceiling and 3 GB cache quota, cache purge with large files,
byte ranges (Range -> 206, never the whole file in memory) on a file of several MB, long copy continued in the
background (202 "copy in progress"). No browser. Run: python -m unittest tests.test_gros_fichiers"""
import base64
import importlib.util
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))
import test_boites as tb  # noqa: E402
import files as F  # noqa: E402

MB = 1024 * 1024


def real(path):
    """Line of the probe: real path of the file on the PC (files.probe_command)."""
    return b"REAL " + base64.b64encode(path.encode()) + b"\n"


def get(url, rng=None):
    req = urllib.request.Request(url, headers={"Range": rng} if rng else {})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


class TestLimites(unittest.TestCase):
    def test_constantes(self):
        self.assertEqual(F.MAX_SIZE, 500 * MB)
        self.assertEqual(F.CACHE_QUOTA, 3 * 1024 * MB)
        self.assertGreaterEqual(F.COPY_TIMEOUT, 1200)

    def test_taille_distante(self):
        def run(cmd, timeout):
            class R:
                returncode, stderr = 0, b""
                stdout = f"SIZE {F.MAX_SIZE + 1}\n".encode() if cmd[0] == "ssh" else b""
            return R()
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(F.FileError) as c:
                F.fetch_remote({"host": "pc", "shell": "powershell"}, "C:/x.mp4", Path(t) / "a", run)
            self.assertEqual(c.exception.code, 413)

    def test_scp_delai_long(self):
        seen = []

        def run(cmd, timeout):
            class R:
                returncode, stderr = 0, b""
                stdout = real("C:\\x.mp4") + f"SIZE {400 * MB}\n".encode()
            if cmd[0] == "scp":
                seen.append(timeout)
                Path(cmd[-1]).write_bytes(b"x")
            return R()
        with tempfile.TemporaryDirectory() as t:
            F.fetch_remote({"host": "pc", "shell": "powershell"}, "C:/x.mp4", Path(t) / "a", run)
        self.assertEqual(seen, [F.COPY_TIMEOUT])

    def test_clean_gros_fichiers(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            now = time.time()
            for i in range(4):  # 4 x 1 GB (sparse) = 4 GB > 3 GB quota: the oldest goes
                d = root / f"1201-00000{i}-abcd"
                d.mkdir()
                f = d / "0-clip.mp4"
                with f.open("wb") as fh:
                    fh.truncate(1024 * MB)
                os.utime(f, (now - 100 + i, now - 100 + i))
            F.Cache(root).clean(force=True)
            left = sorted(p.parent.name for p in root.glob("*/0-clip.mp4"))
            self.assertEqual(left, [f"1201-00000{i}-abcd" for i in (1, 2, 3)])
            self.assertFalse((root / "1201-000000-abcd").exists())  # empty folder removed


class TestRangeGros(unittest.TestCase):
    def setUp(self):
        self.f = tb.Fixture()
        self.data = os.urandom(5 * MB)
        (self.f.out / "gros.mp4").write_bytes(self.data)
        self.tid = self.f.task("Large clip", f"Done.\n\nFILE: {self.f.out / 'gros.mp4'}")
        self.f.s.start()
        self.url = f"{self.f.s.base}/api/file?task={self.tid}&n=0"

    def tearDown(self):
        self.f.s.close()

    def test_plage_milieu_et_fin(self):
        st, h, body = get(self.url, f"bytes={3 * MB}-{3 * MB + 99}")
        self.assertEqual((st, h["Content-Range"], body), (206, f"bytes {3 * MB}-{3 * MB + 99}/{5 * MB}", self.data[3 * MB:3 * MB + 100]))
        st, h, body = get(self.url, f"bytes={5 * MB - 10}-")
        self.assertEqual((st, body), (206, self.data[-10:]))

    def test_plage_ouverte_plafonnee(self):
        st, h, body = get(self.url, "bytes=0-")  # player: the chunk is capped at RANGE_MAX, it asks for the rest
        self.assertEqual((st, len(body), h["Accept-Ranges"]), (206, F.RANGE_MAX, "bytes"))
        self.assertEqual(h["Content-Range"], f"bytes 0-{F.RANGE_MAX - 1}/{5 * MB}")
        self.assertEqual(body, self.data[:F.RANGE_MAX])

    def test_entier(self):
        st, h, body = get(self.url)
        self.assertEqual((st, h["Content-Length"], body), (200, str(5 * MB), self.data))


try:
    os.environ.setdefault("DISPATCH_CODE", str(ROOT / "dispatch"))
    _tmp = tempfile.TemporaryDirectory(prefix="gros-")
    os.environ.setdefault("DISPATCH_HOME", str(Path(_tmp.name) / "d"))
    os.environ.setdefault("MAESTRO_TRANSCRIPTS", str(Path(_tmp.name) / "tr"))
    _spec = importlib.util.spec_from_file_location("app_gros", ROOT / "web" / "app.py")
    app = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(app)
    SKIP = ""
except ImportError as e:  # mcp missing outside the dispatch venv
    app, SKIP = None, str(e)


@unittest.skipIf(SKIP, SKIP)
class TestCopieEnCours(unittest.TestCase):
    def test_202_puis_resultat(self):
        gate = threading.Event()
        calls = []

        def slow(task_id, n):
            calls.append(n)
            gate.wait(10)
            return {"name": "a.mp4"}, Path("/tmp/a.mp4")
        orig, app.task_talk.task_file = app.task_talk.task_file, slow
        try:
            with self.assertRaises(F.FileError) as c:
                app.task_file_wait("t1", "0", wait=0.2)
            self.assertEqual(c.exception.code, 202)
            with self.assertRaises(F.FileError):  # same copy, never a second one
                app.task_file_wait("t1", "0", wait=0.1)
            gate.set()
            self.assertEqual(app.task_file_wait("t1", "0", wait=5)[1], Path("/tmp/a.mp4"))
            self.assertEqual(calls, ["0"])
            self.assertNotIn(("t1", "0"), app.COPYING)
        finally:
            app.task_talk.task_file = orig

    def test_erreur_transmise(self):
        def boom(task_id, n):
            raise F.FileError(502, "machine unreachable")
        orig, app.task_talk.task_file = app.task_talk.task_file, boom
        try:
            with self.assertRaises(F.FileError) as c:
                app.task_file_wait("t2", "0", wait=5)
            self.assertEqual(c.exception.code, 502)
        finally:
            app.task_talk.task_file = orig


class TestLectureDistante(unittest.TestCase):
    def test_suffixe_de_taille_retire(self):
        self.assertEqual(F.clean_path(r"C:\out\v.mp4 (23,7 Mo)"), r"C:\out\v.mp4")
        self.assertEqual(F.clean_path("/home/x/v.mp4 (512 Ko)"), "/home/x/v.mp4")
        self.assertEqual(F.clean_path("/home/x/v.mp4 (1.2 GB)"), "/home/x/v.mp4")

    def test_parentheses_legitimes_gardees(self):
        self.assertEqual(F.clean_path(r"C:\out\v (1).mp4"), r"C:\out\v (1).mp4")
        self.assertEqual(F.clean_path(r"C:\out (v2)\v.mp4"), r"C:\out (v2)\v.mp4")

    def test_sonde_relancee_puis_503(self):
        m = {"host": "h", "shell": "posix"}

        class R:
            def __init__(s, rc, err=b"", out=b""):
                s.returncode, s.stderr, s.stdout = rc, err, out
        calls = []

        def run(cmd, t):
            calls.append(cmd)
            return R(255, b"ssh: Connection timed out") if len(calls) < 2 else R(0, b"", b"SIZE 99999999999")
        with tempfile.TemporaryDirectory() as t:
            dest = Path(t) / "dest"
            with self.assertRaises(F.FileError) as c:
                F.fetch_remote(m, "/a.mp4", dest, run=run)
            self.assertEqual((len(calls), c.exception.code), (2, 413))  # the second attempt went through
            calls.clear()
            with self.assertRaises(F.FileError) as c:
                F.fetch_remote(m, "/a.mp4", dest, run=lambda cmd, t: (calls.append(1), R(255, b"Connection timed out"))[1])
            self.assertEqual((len(calls), c.exception.code), (2, 503))


class TestCopiesConcurrentes(unittest.TestCase):
    def test_une_copie_echoue_les_autres_servies(self):
        """12 simultaneous copies, one scp cut (twice): the 11 others are served, folder kept, <= 3 scp at once."""
        F.COPY_RETRY_DELAY = 0
        live, peak, lk = [0], [0], threading.Lock()

        def run(cmd, timeout):
            class R:
                returncode, stderr, stdout = 0, b"", b"SIZE 1\n"
            if cmd[0] == "scp":
                with lk:
                    live[0] += 1
                    peak[0] = max(peak[0], live[0])
                time.sleep(0.05)
                with lk:
                    live[0] -= 1
                if "-bad" in cmd[-2]:
                    R.returncode, R.stderr = 255, b"Connection closed"
                else:
                    Path(cmd[-1]).write_bytes(b"x")
            return R()
        old, F.real_path = F.real_path, lambda lines, path: path  # no link here: tests/test_guard.py
        self.addCleanup(setattr, F, "real_path", old)
        with tempfile.TemporaryDirectory() as t:
            c = F.Cache(t)
            m = {"host": "pc", "shell": "powershell"}
            res = {}

            def one(i):
                name = f"img{i}-bad.png" if i == 5 else f"img{i}.png"
                try:
                    res[i] = c.get("task1", i, {"name": name, "path": f"C:/{name}"}, m, run).is_file()
                except F.FileError as e:
                    res[i] = e.code
            th = [threading.Thread(target=one, args=(i,)) for i in range(12)]
            [x.start() for x in th]
            [x.join() for x in th]
            self.assertEqual([i for i, v in res.items() if v is not True], [5])
            self.assertTrue((Path(t) / "task1").is_dir())
            self.assertLessEqual(peak[0], F.MAX_COPIES)
            self.assertEqual(list((Path(t) / "task1").glob("*.part")), [])


if __name__ == "__main__":
    unittest.main()
