"""Network cut between the host and a worker, simulated (docs/tasks.md#connection-lost): real ssh and sshd, the real WRAPPER and
stop script, a fake claude, each case in its own network namespace whose loopback loses every packet for a while. Nothing
else on the machine is touched. Delays are shortened: ssh gives up after about 15 s instead of 7 to 8 min.
Skipped without sshd, tc or user namespaces. sshd elsewhere: MAESTRO_TEST_SSHD=/path/to/sshd.
Run: python3 -m unittest tests.test_network_cut"""
import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SSHD = os.environ.get("MAESTRO_TEST_SSHD") or shutil.which("sshd", path="/usr/sbin:/usr/local/sbin:" + os.environ["PATH"])
TC = shutil.which("tc", path="/usr/sbin:/sbin:" + os.environ["PATH"])
IP = shutil.which("ip", path="/usr/sbin:/sbin:" + os.environ["PATH"])
# One line per start: pid, and "overlap" if an earlier worker still runs. Then silent for `plan` s, then its report.
CLAUDE = """#!/bin/sh
W='%s'
read -r first
o=alone; for p in $(cut -d' ' -f1 "$W/pids" 2>/dev/null); do kill -0 "$p" 2>/dev/null && o=overlap; done
echo "$$ $o" >> "$W/pids"
echo '{"type":"system","subtype":"init","session_id":"s"}'
echo '{"type":"user","isReplay":true}'
echo '{"type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"working"}]}}'
sleep "$(cat "$W/plan")" > /dev/null 2>&1  # does not hold the ssh channel once its parent is dead
echo '{"type":"result","subtype":"success","is_error":false,"duration_api_ms":1,"num_turns":1,"result":"REPORT"}'
"""


class World:
    """Inside the namespace: sshd, dispatch and the switch of the network."""

    def __init__(self, tmp):
        self.w = tmp
        (tmp / "bin").mkdir()
        (tmp / "claude").write_text(CLAUDE % tmp)
        (tmp / "claude").chmod(0o755)
        user = pwd.getpwuid(int(os.environ["REAL_UID"])).pw_name
        for k in ("host", "me"):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", tmp / k], check=True)
        (tmp / "sshd_config").write_text(
            f"Port 2222\nListenAddress 127.0.0.1\nHostKey {tmp}/host\nAuthorizedKeysFile {tmp}/me.pub\nStrictModes no\n"
            "PidFile none\nUsePAM no\n")
        (tmp / "ssh_config").write_text(
            f"Host pc\n HostName 127.0.0.1\n Port 2222\n User {user}\n IdentityFile {tmp}/me\n IdentitiesOnly yes\n"
            f" StrictHostKeyChecking no\n UserKnownHostsFile /dev/null\n LogLevel ERROR\n")
        ssh = shutil.which("ssh")
        (tmp / "bin/ssh").write_text(f"#!/bin/sh\nexec '{ssh}' -F '{tmp}/ssh_config' \"$@\"\n")
        (tmp / "bin/ssh").chmod(0o755)
        subprocess.run([IP, "link", "set", "lo", "up"], check=True)
        uid = ["unshare", "-U", f"--map-user={os.environ['REAL_UID']}", f"--map-group={os.environ['REAL_GID']}"]
        self.sshd = subprocess.Popen([*uid, SSHD, "-D", "-e", "-f", tmp / "sshd_config"],
                                     stderr=open(tmp / "sshd.log", "w"), stdin=subprocess.DEVNULL)
        os.environ.update(PATH=f"{tmp}/bin:{os.environ['PATH']}", DISPATCH_HOME=f"{tmp}/dispatch", MAESTRO_LANG="en",
                          MAESTRO_OPEN_LOOPS=f"{tmp}/loops.json", MAESTRO_INSTANCE=f"{tmp}/none")
        sys.path[:0] = [str(ROOT / "dispatch"), str(ROOT)]
        import core
        from tests.core_names import follow_parts
        self.core = follow_parts(core)
        core.reach_check = lambda *a: None
        core.SSH_ALIVE = ["-o", "ServerAliveInterval=1", "-o", "ServerAliveCountMax=15"]
        core.GRACE = 1
        core.save_config({"machines": {"pc": {"host": "pc", "shell": "posix", "claude": str(tmp / "claude")}},
                          "projects": {"p": {"machine": "pc", "path": str(tmp)}}})
        self.until(lambda: subprocess.run(["ssh", "-o", "BatchMode=yes", "pc", "true"], capture_output=True).returncode == 0, 15)

    def until(self, test, limit):
        """Seconds waited for `test`."""
        t0 = time.monotonic()
        while not test():
            assert time.monotonic() - t0 < limit, f"nothing after {limit} s\n" + (self.w / "sshd.log").read_text()[-2000:]
            time.sleep(0.2)
        return time.monotonic() - t0

    def cut(self):
        subprocess.run([TC, "qdisc", "add", "dev", "lo", "root", "netem", "loss", "100%"], check=True)

    def back(self):
        subprocess.run([TC, "qdisc", "del", "dev", "lo", "root"], check=True)

    def plan(self, seconds):
        (self.w / "plan").write_text(str(seconds))

    def workers(self):
        f = self.w / "pids"
        return [ln.split() for ln in f.read_text().splitlines()] if f.exists() else []

    def alive(self, n):
        try:
            os.kill(int(self.workers()[n][0]), 0)
            return True
        except ProcessLookupError:
            return False

    def start(self, seconds):
        self.plan(seconds)
        self.core.run_task("p", "work")
        self.until(self.workers, 20)
        time.sleep(1)
        (d,) = [x.parent for x in self.core.TASKS.glob("*/meta.json")]
        return d

    def state(self, d):
        return self.core.state_of(d)

    def relaunched(self, d, text):
        """The old worker is dead, only the new one worked, and its report arrived."""
        assert d.name in text, text
        self.until(lambda: len(self.workers()) == 2, 20)
        assert not self.alive(0) and self.workers()[1][1] == "alone", self.workers()
        new = max(x.parent for x in self.core.TASKS.glob("*/meta.json") if x.parent != d)
        self.until(lambda: self.state(new) != "running", 30)
        assert self.state(new) == "done", (self.state(new), (new / "err.log").read_text())
        stop = self.core.read_meta(d)["remote_stop"]
        assert not stop.get("error") and stop["left"] == 0, stop
        return stop


def case_short(w):
    """Cut shorter than the delay, the worker works on: its report arrives, nothing was declared lost."""
    d = w.start(9)
    w.cut()
    time.sleep(6)
    assert w.state(d) == "running"
    w.back()
    w.until(lambda: w.state(d) != "running", 40)
    assert w.state(d) == "done" and w.core.read_output(d)["result"] == "REPORT"
    assert not (d / "ssh_lost").exists() and len(w.workers()) == 1


def case_long(w):
    """Cut longer than the delay: failed, the worker goes on alone; no relaunch while it cannot be stopped."""
    d = w.start(120)
    w.cut()
    waited = w.until(lambda: w.state(d) != "running", 45)
    assert waited > 10, waited
    assert w.state(d) == "failed" and (d / "ssh_lost").exists() and w.alive(0)
    try:
        w.core.release(d)
        raise SystemExit("release must refuse")
    except ValueError as e:
        assert "REFUSED" in str(e), e
    w.back()
    w.plan(1)
    assert w.relaunched(d, w.core.run_task("p", "work again"))["found"] >= 1


def case_dead(w):
    """Worker killed during a short cut: known as soon as the network is back, not after the whole delay."""
    d = w.start(120)
    w.cut()
    time.sleep(1)
    os.kill(int(w.workers()[0][0]), 9)
    time.sleep(3)
    w.back()
    waited = w.until(lambda: w.state(d) != "running", 45)
    assert w.state(d) == "failed" and waited < 10, waited
    w.plan(1)
    w.core.follow_up(d.name, "go on")
    w.until(lambda: len(w.workers()) == 2, 20)
    assert w.workers()[1][1] == "alone"


def case_error(w):
    """Network up: a worker that dies is known at once."""
    d = w.start(120)
    os.kill(int(w.workers()[0][0]), 9)
    assert w.until(lambda: w.state(d) != "running", 45) < 8 and w.state(d) == "failed"


def case_cancel(w):
    """cancel_task during a cut: ends at once here, says that the stop is not verified; the relaunch stops the old worker."""
    d = w.start(120)
    w.cut()
    t0 = time.monotonic()
    text = w.core.cancel_task(d.name)
    assert time.monotonic() - t0 < 30 and "NOT verified" in text, text
    assert w.state(d) == "cancelled" and w.alive(0)
    w.back()
    w.plan(1)
    w.relaunched(d, w.core.follow_up(d.name, "go on"))


def case_quota(w):
    """Hard limit of the quota during a cut: cut here at once, its queued resumption stops the old worker first."""
    d = w.start(120)
    w.cut()
    res = w.core.survival_cut(w.core.load_config(), d.name, {"account": "a", "why": "test"})
    assert not res["stopped"] and w.state(d) == "cancelled" and w.alive(0), res
    w.back()
    w.plan(1)
    w.core.start_queued(res["requeued"])
    w.relaunched(d, json.dumps(w.core.read_meta(w.core.TASKS / res["requeued"])["released"]))


CASES = {k[5:]: v for k, v in list(globals().items()) if k.startswith("case_")}


def unavailable():
    if os.name == "nt" or not (SSHD and TC and IP and shutil.which("ssh-keygen") and shutil.which("unshare")):
        return "needs sshd, tc, ip, ssh-keygen and unshare"
    r = subprocess.run(["unshare", "-Urn", "sh", "-c", f"{IP} link set lo up && {TC} qdisc add dev lo root netem loss 100%"],
                       capture_output=True, text=True)
    return f"no network namespace: {r.stderr.strip()[-200:]}" if r.returncode else ""


class NetworkCut(unittest.TestCase):
    def test_cases(self):
        why = unavailable()
        if why:
            self.skipTest(why)
        env = {**os.environ, "REAL_UID": str(os.getuid()), "REAL_GID": str(os.getgid())}
        with tempfile.TemporaryDirectory(prefix="network-cut-") as tmp:
            runs = {}
            for name in CASES:
                (Path(tmp) / name).mkdir()
                runs[name] = subprocess.Popen(["unshare", "-Urn", sys.executable, __file__, name, f"{tmp}/{name}"], env=env,
                                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
            for name, p in runs.items():
                with self.subTest(case=name):
                    try:
                        out = p.communicate(timeout=150)[0]
                    except subprocess.TimeoutExpired:
                        os.killpg(p.pid, 9)
                        out = p.communicate()[0] + "\ntimeout"
                    self.assertEqual(p.returncode, 0, out)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in CASES:
        world = World(Path(sys.argv[2]))
        try:
            CASES[sys.argv[1]](world)
        finally:
            for pid, _ in world.workers():  # fake workers left by a failed case
                subprocess.run(["pkill", "-9", "-P", pid])
                subprocess.run(["kill", "-9", pid], stderr=subprocess.DEVNULL)
            world.sshd.kill()
    else:
        unittest.main()
