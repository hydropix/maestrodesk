"""tests/isolation.sh tests_scratch: a TMPDIR too long for Unix sockets is replaced by /tmp (Chromium's SingletonSocket).
And the durations printed by tests/run.sh."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ISOLATION = ROOT / "tests" / "isolation.sh"
# <TMPDIR>/org.chromium.Chromium.XXXXXX/SingletonSocket, sun_path 108 bytes with the final NUL
CHROMIUM_SOCKET_TAIL = len("/org.chromium.Chromium.XXXXXX/SingletonSocket")


def scratch(tmpdir):
    env = {k: v for k, v in os.environ.items() if k != "TMPDIR"}
    if tmpdir is not None:
        env["TMPDIR"] = tmpdir
    r = subprocess.run(["bash", "-c", f'. "{ISOLATION}"; tests_scratch'], env=env, capture_output=True, text=True, timeout=10)
    if r.returncode == 0 and r.stdout.strip():
        shutil.rmtree(r.stdout.strip(), ignore_errors=True)
    return r


class TestTestsScratch(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="tt-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.base, True)

    def test_short_tmpdir_kept(self):
        r = scratch(str(self.base) + "/")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(str(Path(r.stdout.strip()).parent), str(self.base))
        self.assertEqual(r.stderr, "")

    def test_long_tmpdir_replaced_by_tmp(self):
        long = self.base / ("x" * 60)  # a task's outputs folder, say
        long.mkdir()
        r = scratch(str(long))
        self.assertEqual(r.returncode, 0, r.stderr)
        got = Path(r.stdout.strip())
        self.assertEqual(str(got.parent), "/tmp")
        self.assertIn("TMPDIR too long", r.stderr)
        # what the tests then export: TMPDIR=<scratch>/tmp; Chromium's socket must fit in sun_path
        self.assertLessEqual(len(f"{got}/tmp") + CHROMIUM_SOCKET_TAIL, 107)

    def test_unset_tmpdir_is_tmp(self):
        r = scratch(None)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(str(Path(r.stdout.strip()).parent), "/tmp")

    def test_limit_leaves_room_for_chromium(self):
        # worst kept base (32 characters) + /maestro-tests-XXXXXX/tmp
        self.assertLessEqual(32 + len("/maestro-tests-XXXXXX/tmp") + CHROMIUM_SOCKET_TAIL, 107)
        self.assertIn("TESTS_TMP_MAX=32", ISOLATION.read_text(encoding="utf-8"))


class TestDurations(unittest.TestCase):
    def test_clock_set_back(self):
        """Durations of tests/run.sh: the time of day going back between two readings (WSL) gives no negative duration."""
        line = next(x for x in (ROOT / "tests/run.sh").read_text(encoding="utf-8").splitlines() if x.startswith("now_ms()"))
        r = subprocess.run(["bash", "-c", f"{line}\nunset EPOCHREALTIME; EPOCHREALTIME=200.000000; a=$(now_ms)\n"
                            "EPOCHREALTIME=100.000000; b=$(now_ms); echo $((b - a))"], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(0 <= int(r.stdout) < 5000, r.stdout)


if __name__ == "__main__":
    unittest.main()
