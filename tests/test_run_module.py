"""Module `run` (modules/run, docs/run.md): Run button on the run:<machine> blocks of the Producer's messages.
Pure part (block parsing, remote line, local caller); server part with a fake `ssh` that runs the remote line in
`sh` (posix machine) and answers the stop script; the button in Chromium. Run: python3 -m unittest tests.test_run_module"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import datetime as dt
import importlib.util
import json
import stat
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("run_web", ROOT / "modules" / "run" / "web.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)

try:
    import fcntl  # noqa: F401
    HAS_FCNTL = True
except ImportError:
    HAS_FCNTL = False

MSG = ("Lance ceci :\n\n```run:pc-a\necho bonjour; exit 3\n```\n\nPas celui-ci :\n```text\nexit 1\n```\n"
       "Puis :\n```run:pc-a\nsleep 30\n```\n```run:pc-b\necho b\n```\n```run:pc-a\nligne 1\nligne 2\n```\n"
       "```run:hote\nid\n```\n```run:inconnu\nid\n```\n")


class Pure(unittest.TestCase):
    def test_blocks(self):
        self.assertEqual(run.blocks(MSG), [("pc-a", "echo bonjour; exit 3"), ("pc-a", "sleep 30"), ("pc-b", "echo b"),
                                           ("pc-a", "ligne 1\nligne 2"), ("hote", "id"), ("inconnu", "id")])
        self.assertEqual(run.blocks("```run: pc-a\nx\n```"), [])        # space: not a marker
        self.assertEqual(run.blocks("```run:pc-a extra\nx\n```"), [])   # whole info string only
        self.assertEqual(run.blocks("```run:pc-é\nx\n```"), [])         # ASCII names only, as in the page
        self.assertEqual(run.blocks("```Run:pc\nx\n```"), [])
        self.assertEqual(run.blocks("texte ```run:pc\nx"), [("pc", "x")])  # unclosed fence: same split as md()
        self.assertEqual(run.blocks(None), [])

    def test_same_rule_as_the_page(self):
        # md() in app.js marks the blocks the server accepts: same marker, same split
        js = (ROOT / "web" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("const RUN_MARK = /^" + run.MARK.pattern + "$/;", js)
        self.assertIn("String(src).split(/" + run.FENCE.pattern + "/)", js)
        self.assertIn("i % 4 === 2", js)
        manifest = json.loads((ROOT / "modules" / "run" / "module.json").read_text(encoding="utf-8"))
        self.assertFalse(manifest["default_enabled"])
        for name in manifest["static"]:
            self.assertTrue((ROOT / "modules" / "run" / "static" / name).is_file(), name)

    def test_check_command(self):
        run.check_command("schtasks /run /tn MyApp-Open")
        for bad in ("", "a\nb", "a\rb", "x" * (run.CMD_MAX + 1)):
            with self.assertRaises(run.RunError) as c:
                run.check_command(bad)
            self.assertEqual(c.exception.code, 400)

    def test_remote_line(self):
        self.assertEqual(run.remote_line({"shell": "cmd"}, "261216-120000-abcdef", "schtasks /run /tn X"),
                         'set "MAESTRO_EXEC=261216-120000-abcdef" && schtasks /run /tn X')
        self.assertEqual(run.remote_line({"shell": "powershell"}, "i", "Get-Date"), "$env:MAESTRO_EXEC='i'; Get-Date")
        self.assertEqual(run.remote_line({}, "i", "uname"), "MAESTRO_EXEC=i; export MAESTRO_EXEC; uname")

    def test_identity(self):
        self.assertTrue(run.person.identity_ok("cloudflare:someone@example.com"))
        for who in ("tailscale:someone@example.com", "token", "none", "", None, "cloudflare"):
            self.assertFalse(run.person.identity_ok(who), who)
        self.assertTrue(run.person.identity_ok("none", test_local=True))
        self.assertFalse(run.person.identity_ok("tailscale:x", test_local=True))

    def test_is_local(self):
        for ip in ("127.0.0.1", "127.0.0.2", "::1", "::ffff:127.0.0.1", "100.64.0.5", "garbage"):
            self.assertTrue(run.person.is_local(ip, ["100.64.0.5"]), ip)
        for ip in ("100.64.0.6", "172.24.0.3", "::ffff:172.24.0.3"):
            self.assertFalse(run.person.is_local(ip, ["100.64.0.5"]), ip)


FAKE_SSH = """#!/bin/sh
# Fake ssh: logs its arguments, answers the stop script, runs any other remote line in sh.
for last; do :; done
printf '%s\\n' "$*" >> "$FAKE_SSH_LOG"
if [ "$last" = "sh -s" ]; then cat >/dev/null; echo "MSTOP found=1 left=0 names=sleep leftnames="; exit 0; fi
exec sh -c "$last"
"""


def assistant_line(uuid, text, ts):
    return json.dumps({"type": "assistant", "uuid": uuid, "timestamp": ts,
                       "message": {"role": "assistant", "content": [{"type": "text", "text": text}], "stop_reason": "end_turn"}})


def user_line(uuid, text, ts):
    return json.dumps({"type": "user", "uuid": uuid, "timestamp": ts, "message": {"role": "user", "content": text}})


@unittest.skipUnless(HAS_FCNTL, "fcntl absent (Windows): server part played on Linux")
class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import test_layout as tl
        if not tl.VENV_PY.exists():
            raise unittest.SkipTest("venv de dispatch absent")
        cls.tl = tl

    def serve(self, modules="run", local="1", timeout="2"):
        self.bin = tempfile.TemporaryDirectory(prefix="run-ssh-")
        self.addCleanup(self.bin.cleanup)
        ssh = Path(self.bin.name) / "ssh"
        ssh.write_text(FAKE_SSH)
        ssh.chmod(ssh.stat().st_mode | stat.S_IXUSR)
        self.log = Path(self.bin.name) / "ssh.log"
        env = {"MAESTRO_MODULES": modules, "MAESTRO_RUN_TIMEOUT": timeout, "FAKE_SSH_LOG": str(self.log),
               "PATH": self.bin.name + os.pathsep + os.environ.get("PATH", "")}
        if local:
            env["MAESTRO_RUN_TEST_LOCAL"] = local
        w = self.tl.WebServer(extra_env=env)
        self.addCleanup(w.close)
        t = Path(w.tmp.name)
        (t / "dispatch").mkdir(exist_ok=True)
        (t / "dispatch" / "config.json").write_text(json.dumps({"projects": {}, "machines": {
            "pc-a": {"host": "pc-a", "shell": "posix"}, "pc-b": {"host": "pc-b", "shell": "posix"},
            "hote": {"host": "localhost", "shell": "local", "transport": "local"}}}), encoding="utf-8")
        now = dt.datetime.now(dt.timezone.utc)
        old = (now - dt.timedelta(days=2)).isoformat()
        lines = [user_line("u1", "```run:pc-a\necho collé par le Director\n```", now.isoformat()),
                 assistant_line("old", "```run:pc-a\necho vieux\n```", old),
                 assistant_line("m1", MSG, now.isoformat())]
        (t / "transcripts" / "s.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.w, self.journal = w, t / "dispatch" / "files" / "modules" / "run" / "run.jsonl"
        self.page = {"Origin": w.base, "Sec-Fetch-Site": "same-origin"}
        self.assertEqual(w.call("/api/state")[0], 200)  # transcript read
        return w

    def start(self, item, n, machine, command, headers=None):
        body = {"item": item, "n": n, "machine": machine, "command": command}
        return self.w.call("/api/m/run/start", body, headers=self.page if headers is None else headers)

    def wait(self, rid, secs=15):
        end = time.time() + secs
        while time.time() < end:
            code, r = self.w.call("/api/m/run/status?id=" + rid)
            self.assertEqual(code, 200, r)
            if r["state"] != "running":
                return r
            time.sleep(0.1)
        self.fail("run still running")

    def entries(self):
        return [json.loads(x) for x in self.journal.read_text(encoding="utf-8").splitlines()]

    def test_run_output_code_and_journal(self):
        self.serve()
        code, r = self.start("m1-0", 0, "pc-a", "echo bonjour; exit 3")
        self.assertEqual(code, 200, r)
        self.assertEqual((r["state"], r["machine"], r["who"]), ("running", "pc-a", "none"))
        done = self.wait(r["id"])
        self.assertEqual((done["state"], done["code"], done["out"]), ("done", 3, "bonjour\n"))
        self.assertIsNotNone(done["dur"])
        self.assertIn(f"pc-a MAESTRO_EXEC={r['id']}; export MAESTRO_EXEC; echo bonjour; exit 3", self.log.read_text())
        self.assertIn("-o BatchMode=yes", self.log.read_text())
        start, end = self.entries()
        self.assertEqual((start["ev"], start["who"], start["machine"], start["command"], start["item"], start["n"]),
                         ("start", "none", "pc-a", "echo bonjour; exit 3", "m1-0", 0))
        self.assertEqual((end["ev"], end["id"], end["state"], end["code"], end["tail"]), ("end", r["id"], "done", 3, "bonjour\n"))
        self.assertEqual(stat.S_IMODE(self.journal.stat().st_mode), 0o600)
        runs = self.w.call("/api/m/run/list")[1]
        self.assertEqual([x["id"] for x in runs["runs"]], [r["id"]])
        self.assertNotIn("out", runs["runs"][0])
        self.assertEqual(runs["timeout"], 2)
        self.assertEqual(self.w.call("/api/m/run/status?id=nope")[0], 404)
        mods = self.w.call("/api/modules")[1]["modules"]
        row = next(m for m in mods if m["id"] == "run")
        self.assertEqual((row["css"], row["js"]), (["/api/m/run/static/run.css"], ["/api/m/run/static/run.js"]))

    def test_provenance(self):
        self.serve()
        cases = [
            (("u1", 0, "pc-a", "echo collé par le Director"), 404),  # Director's message: never run
            (("absent-0", 0, "pc-a", "id"), 404),
            (("old-0", 0, "pc-a", "echo vieux"), 410),                # more than 24 h
            (("m1-0", 9, "pc-a", "id"), 404),                          # no such block
            (("m1-0", -1, "pc-a", "id"), 400),
            (("m1-0", "0", "pc-a", "echo bonjour; exit 3"), 400),
            (("m1-0", 0, "pc-a", "exit 1"), 409),                   # text shown ≠ text of the transcript
            (("m1-0", 0, "pc-b", "echo bonjour; exit 3"), 409),        # machine shown ≠ marker
            (("m1-0", 3, "pc-a", "ligne 1\nligne 2"), 400),            # several lines
            (("m1-0", 4, "hote", "id"), 403),                          # the host itself
            (("m1-0", 5, "inconnu", "id"), 404),
        ]
        for args, want in cases:
            self.assertEqual(self.start(*args)[0], want, args)
        self.assertFalse(self.log.exists())  # nothing reached ssh
        self.assertFalse(self.journal.exists())

    def test_page_only(self):
        self.serve()
        args = ("m1-0", 2, "pc-b", "echo b")
        for h in ({}, {"Sec-Fetch-Site": "same-origin"}, {"Origin": self.w.base},
                  {**self.page, "Sec-Fetch-Site": "cross-site"}, {**self.page, "Authorization": "Bearer x"}):
            self.assertEqual(self.start(*args, headers=h)[0], 403, h)
        self.assertEqual(self.start(*args, headers={**self.page, "Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.start(*args, headers={**self.page, "X-Maestro": "0"})[0], 403)
        self.assertEqual(self.start(*args)[0], 200)

    def test_real_desk_refuses_host_and_no_auth(self):
        self.serve(local="")
        code, r = self.start("m1-0", 2, "pc-b", "echo b")
        self.assertEqual(code, 403, r)
        self.assertFalse(self.log.exists())

    def test_timeout_stop_and_busy(self):
        self.serve()
        code, r = self.start("m1-0", 1, "pc-a", "sleep 30")
        self.assertEqual(code, 200, r)
        self.assertEqual(self.start("m1-0", 0, "pc-a", "echo bonjour; exit 3")[0], 429)  # one at a time per machine
        code, b = self.start("m1-0", 2, "pc-b", "echo b")                              # another machine: fine
        self.assertEqual(code, 200, b)
        done = self.wait(r["id"])
        self.assertEqual((done["state"], done["code"]), ("timeout", None))
        self.assertEqual(done["stop"], {"found": 1, "left": 0, "names": ["sleep"], "left_names": []})
        self.assertIn("pc-a sh -s", self.log.read_text())
        self.assertLess(done["dur"], 10)
        end = [e for e in self.entries() if e["ev"] == "end" and e["id"] == r["id"]]
        self.assertEqual(end[0]["state"], "timeout")

    def test_rate_limit(self):
        self.serve()
        for i in range(run.RATE_N):
            code, r = self.start("m1-0", 2, "pc-b", "echo b")
            self.assertEqual(code, 200, (i, r))
            self.wait(r["id"])
        self.assertEqual(self.start("m1-0", 2, "pc-b", "echo b")[0], 429)

    def test_module_off(self):
        self.serve(modules="")
        self.assertEqual(self.start("m1-0", 2, "pc-b", "echo b")[0], 404)
        self.assertEqual(self.w.call("/api/m/run/list")[0], 404)

    def browser(self):
        if not self.tl.CHROMIUM:
            self.skipTest("Chromium absent")
        p = tempfile.TemporaryDirectory(prefix="run-cdp-")
        self.addCleanup(p.cleanup)
        b = self.tl.Cdp(p.name)
        self.addCleanup(b.close)
        b.screen(1600, 1000, False)
        b.goto(self.w.base + "/")
        b.wait("typeof D !== 'undefined' && !!D && !!document.querySelector('.b-mae[data-item=\"m1-0\"] .cb')", 20)
        return b

    def test_browser_button_on_each_run_block(self):
        """One labelled button per run: block of the Producer, none elsewhere (friction 2026-12-27: `desk.lang` called as
        a function, one empty button on the first block, nothing on the others)."""
        self.serve()
        b = self.browser()
        b.wait("document.querySelectorAll('.b-mae[data-item=\"m1-0\"] .run-btn').length >= 6", 10)
        self.assertEqual(b.js("Maestro.modules.get('run').decorate(), 'ok'"), "ok")  # no exception
        labels = "[...document.querySelectorAll('.b-mae[data-item=\"m1-0\"] .cb')].map((c) => [...c.querySelectorAll('.run-btn')].map((x) => x.textContent))"
        self.assertEqual(b.js(labels), [["▶ Exécuter sur pc-a"], [], ["▶ Exécuter sur pc-a"], ["▶ Exécuter sur pc-b"],
                                        ["▶ Exécuter sur pc-a"], ["▶ Exécuter sur hote"], ["▶ Exécuter sur inconnu"]])
        self.assertTrue(b.js("document.body.textContent.includes('echo collé par le Director')"))
        self.assertEqual(b.js("[...document.querySelectorAll('.run-btn')].filter((x) => !x.closest('.b-mae[data-item]')).length"), 0)
        self.assertFalse(self.log.exists())  # nothing run

    def test_browser_module_off(self):
        self.serve(modules="")
        self.assertEqual(self.browser().js("document.querySelectorAll('.run-btn').length"), 0)


if __name__ == "__main__":
    unittest.main()
