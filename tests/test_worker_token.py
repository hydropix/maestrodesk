"""PC signed in with a one-year token (docs/worker-token.md): daily check dispatch/health_check.py run as a process, with a
fake ssh and a temporary HOME; badge of the desk (loginFacts of pc-cards.js) in node, when present.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_worker_token"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import ast
import datetime as dt
import json
import re
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import test_layout as tl  # noqa: E402  (VENV_PY)

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "dispatch" / "health_check.py"
FR = json.loads((ROOT / "i18n" / "fr.json").read_text(encoding="utf-8"))
NODE = shutil.which("node")

# Runs the check with the sending to one device replaced: nothing leaves, whatever the test. $PUSH_CODE = HTTP answer.
RUN = """
import json, os, runpy, sys
check, log = sys.argv[1], os.environ["HOME"] + "/pushed.jsonl"
sys.path.insert(0, os.path.dirname(check))
import webpush
def send(sub, message, **kw):
    with open(log, "a") as f:
        f.write(json.dumps({**message, "device": sub["endpoint"], "kw": kw}) + "\\n")
    return int(os.environ.get("PUSH_CODE", "201"))
webpush.send = send
runpy.run_path(check, run_name="__main__")
"""

# Answers of each PC in ssh.json: login = output of the login probe, out = result of the mini claude -p. Logs the probe.
FAKE_SSH = f"""#!{sys.executable}
import base64, json, os, sys
home = os.environ["HOME"]
host, cmd = sys.argv[-2:]
pc = json.load(open(home + "/ssh.json"))[host]
if pc.get("off"):
    sys.exit(255)
if "-EncodedCommand " in cmd:
    ps = base64.b64decode(cmd.split("-EncodedCommand ")[1]).decode("utf-16-le")
    open(home + "/probe.ps1", "w").write(ps)
    print(pc["login"])
else:
    sys.stdin.read()
    print(json.dumps({{"type": "result", "is_error": pc.get("error", False), "result": pc.get("result", "OK")}}))
"""


def day(n):
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=n)).strftime("%Y-%m-%d")


def ms(days):
    """refreshTokenExpiresAt, in `days` days."""
    return int((dt.datetime.now().timestamp() + days * 86400) * 1000)


@unittest.skipUnless(tl.VENV_PY.exists(), "dispatch venv missing")
class DailyCheck(unittest.TestCase):
    def check(self, machine=None, host_days=25, devices=1, subject="https://desk.example.com", **pc):
        """(exit code, text, entry of the PC in health.json) for one PC `pc`. Notifications: self.pushed()."""
        tmp = tempfile.TemporaryDirectory(prefix="worker-token-")
        self.addCleanup(tmp.cleanup)
        home = self.home = Path(tmp.name)
        for d in ("bin", ".claude", "dispatch-home/tasks"):
            (home / d).mkdir(parents=True)
        (home / ".claude/.credentials.json").write_text(json.dumps({"claudeAiOauth": {"refreshTokenExpiresAt": ms(host_days)}}))
        (home / "dispatch-home/config.json").write_text(json.dumps({"projects": {}, "machines": {
            "pc": {"host": "pc-alias", "shell": "cmd", "claude": "claude", **(machine or {})}}}))
        (home / "ssh.json").write_text(json.dumps({"pc-alias": pc}))
        ssh = home / "bin/ssh"
        ssh.write_text(FAKE_SSH)
        ssh.chmod(0o755)
        (home / "dispatch-home/push").mkdir()
        (home / "dispatch-home/push/subscriptions.json").write_text(json.dumps(
            [{"endpoint": f"https://push.example.com/{n}", "label": f"phone {n}"} for n in range(devices)]))
        self.env = {"MAESTRO_PUSH_SUBJECT": subject}
        return self.again()

    def again(self, **env):
        """The same check once more, in the same HOME."""
        home = self.home
        r = subprocess.run([str(tl.VENV_PY), "-c", RUN, str(CHECK)], capture_output=True, text=True, timeout=60, env={
            **os.environ, "HOME": str(home), "DISPATCH_HOME": str(home / "dispatch-home"),
            "PATH": f"{home}/bin:{os.environ['PATH']}", **self.env, **env})
        self.assertNotIn("Traceback", r.stderr)
        health = json.loads((home / "dispatch-home/health.json").read_text())
        return r.returncode, r.stdout, health["machines"]["pc"]

    def pushed(self):
        """Notifications handed to the devices since the start of the test."""
        log = self.home / "pushed.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def healthy_text(self, text):
        """The journal of the desk marks a run as bad on these words."""
        src = (ROOT / "web/journal.py").read_text(encoding="utf-8")
        bad = re.compile(ast.literal_eval(re.search(r'HEALTH_BAD = re\.compile\(r(".*?"), re\.I\)', src).group(1).replace("\\", "\\\\")), re.I)
        self.assertIsNone(bad.search(text), text)

    def test_classic_login_unchanged(self):
        code, text, pc = self.check(login=str(ms(20)))
        self.assertEqual((code, pc["state"], sorted(pc)), (0, "ok", ["expires", "state"]))
        self.assertIn("pc : OK, connexion valable jusqu'au", text)
        self.assertIn("Tout est en ordre", text)
        self.assertEqual(self.pushed(), [])

    def test_classic_login_expired_and_error_unchanged(self):
        code, text, pc = self.check(login=str(ms(-1)))
        self.assertEqual((code, sorted(pc)), (1, ["expires", "state"]))
        self.assertIn("lancer « claude auth login » sur ce PC", text)
        code, text, pc = self.check(login="", error=True, result="OAuth session expired")
        self.assertEqual((code, pc), (1, {"state": "error"}))
        self.assertIn("ERREUR « OAuth session expired » — lancer « claude auth login » sur ce PC", text)
        self.assertEqual(self.pushed(), [])

    def test_login_expiring_soon_is_a_notification(self):
        code, text, pc = self.check({"account": "compte-a"}, login=str(ms(3)))
        self.assertEqual((code, pc["state"]), (0, "ok"))
        (msg,) = self.pushed()
        self.assertEqual(msg["title"], "Connexion Claude : expire dans 3 jours")
        self.assertEqual(msg["body"], "Compte compte-a, sur pc\nÀ faire sur ce PC : claude auth login")
        self.assertEqual(msg["tag"], "login-pc-pc")
        self.assertIn("RAPPEL :\n- pc : connexion expire le", text)
        self.assertIn("[notification envoyée]", text)
        for words in ("A FAIRE", "Tout est en ordre"):
            self.assertNotIn(words, text)

    def test_one_notification_per_day_and_per_login(self):
        self.check({"account": "compte-a"}, login=str(ms(3)), host_days=2)
        self.assertEqual(sorted(m["tag"] for m in self.pushed()), ["login-maestro", "login-pc-pc"])
        code, text, _ = self.again()
        self.assertEqual((code, len(self.pushed())), (0, 2))
        self.assertEqual(text.count("[déjà notifié aujourd’hui]"), 2)
        state = self.home / "dispatch-home/health-reminder.json"
        state.write_text(json.dumps({**json.loads(state.read_text()), "pc-pc": day(-2)}))  # the PC: last told two days ago
        self.assertEqual(self.again()[0], 0)
        self.assertEqual([m["tag"] for m in self.pushed()[2:]], ["login-pc-pc"])

    def test_host_login(self):
        code, text, _ = self.check(login=str(ms(20)), host_days=3)
        self.assertEqual(code, 0)
        (msg,) = self.pushed()
        self.assertIn("sur l’hôte\nÀ faire sur l’hôte : claude auth login, puis redémarrer le service maestro", msg["body"])
        code, text, _ = self.check(login=str(ms(20)), host_days=-1)
        self.assertEqual((code, self.pushed()), (1, []))
        self.assertIn("A FAIRE :\n- Maestro (hôte) : reconnecter", text)

    def test_reminder_that_reaches_nobody_fails_the_check(self):
        for args, env, why in (({"devices": 0}, {}, "aucun appareil inscrit"), ({"subject": ""}, {}, "push_subject is empty"),
                               ({}, {"PUSH_CODE": "403"}, "phone 0 : échec HTTP 403"), ({}, {"PUSH_CODE": "x"}, "ValueError")):
            with self.subTest(why), unittest.mock.patch.dict(os.environ, env):
                code, text, pc = self.check(login=str(ms(3)), **args)
                self.assertEqual((code, pc["state"]), (1, "ok"))
                self.assertRegex(text, r"A FAIRE :\n- pc : connexion expire le .*\[notification non reçue : .*" + re.escape(why))
        code, text, _ = self.again(PUSH_CODE="201")  # not counted as told: the next check sends it
        self.assertEqual(code, 0)
        self.assertIn("[notification envoyée]", text)

    def test_one_device_out_of_two_is_enough(self):
        self.assertEqual(self.check(login=str(ms(3)), devices=2)[0], 0)
        self.assertEqual(len(self.pushed()), 2)

    def test_reminder_and_failure_in_the_same_run(self):
        code, text, _ = self.check(login="", error=True, result="OAuth session expired", host_days=3)
        self.assertEqual((code, [m["tag"] for m in self.pushed()]), (1, ["login-maestro"]))
        self.assertRegex(text, r"(?s)RAPPEL :\n- Maestro .*A FAIRE :\n- pc : ERREUR")

    def test_declared_date_without_token_is_ignored(self):
        code, text, pc = self.check({"token_until": day(-3)}, login=str(ms(20)))
        self.assertEqual((code, sorted(pc)), (0, ["expires", "state"]))

    def test_token_with_a_far_end(self):
        code, text, pc = self.check({"token_until": day(300)}, login="one-year-token")
        self.assertEqual((code, pc), (0, {"state": "ok", "login": "token", "warn_days": 14, "expires": day(300) + "T12:00:00+00:00"}))
        self.assertIn("jeton d’un an valable jusqu’au " + day(300), text)
        self.healthy_text(text)

    def test_token_near_its_end(self):
        for n, want in ((10, 0), (-2, 1)):
            code, text, pc = self.check({"token_until": day(n)}, login="one-year-token")
            self.assertEqual((code, pc["state"]), (want, "ok"), n)
            self.assertEqual([m["body"] for m in self.pushed()], [] if want else [
                "pc\nÀ faire sur ce PC : claude setup-token, puis déclarer la nouvelle date de fin"], n)
            self.assertIn("pc : jeton d’un an à renouveler avant le " + day(n), text)
            self.assertNotIn("claude auth login", text)

    def test_token_without_date_or_with_a_bad_one(self):
        for value, words in ((None, "sans date de fin déclarée"), ("31/12/2027", "illisible (31/12/2027)"), (2027, "illisible (2027)")):
            code, text, pc = self.check({"token_until": value} if value else {}, login="one-year-token")
            self.assertEqual((code, pc), (0, {"state": "ok", "login": "token", "warn_days": 14}), value)
            self.assertIn(words, text)
            self.healthy_text(text)

    def test_token_refused(self):
        code, text, pc = self.check({"token_until": day(300)}, login="one-year-token", error=True, result="401 Invalid bearer token")
        self.assertEqual((code, pc["state"], pc["login"]), (1, "error", "token"))
        self.assertIn("claude setup-token", text)
        self.assertIn("claude auth login n’y changerait rien", text)

    def test_unreadable_answer_of_the_probe_is_not_a_token(self):
        code, text, pc = self.check({"token_until": day(3)}, login="one-year-token? no")
        self.assertEqual((code, pc), (0, {"state": "ok"}))

    def test_only_the_presence_of_the_token_is_read(self):
        self.check(login="one-year-token")
        ps = (self.home / "probe.ps1").read_text()
        self.assertIn("Test-Path Env:CLAUDE_CODE_OAUTH_TOKEN", ps)
        self.assertEqual(ps.count("CLAUDE_CODE_OAUTH_TOKEN"), 1)


@unittest.skipUnless(NODE, "node missing")
class Badge(unittest.TestCase):
    NOW = 1767225600000  # 2026-01-01 00:00 UTC

    def facts(self, days=None, **h):
        if days is not None:
            h["expires"] = dt.datetime.fromtimestamp(self.NOW / 1000 + days * 86400, dt.timezone.utc).isoformat()
        src = (ROOT / "web/static/pc-cards.js").read_text(encoding="utf-8")
        fn = re.search(r"^function loginFacts\(.*?^}", src, re.M | re.S).group(0)
        code = (f"const T = {json.dumps(FR)}; const i18n = {{ locale: 'fr-FR', t: (k, ...a) => T[k].replace(/\\{{(\\d+)\\}}/g, (m, i) => a[i]) }};\n"
                f"{fn}\nconsole.log(JSON.stringify(loginFacts({json.dumps(h)}, {self.NOW})));")
        r = subprocess.run([NODE, "-"], input=code, capture_output=True, text=True, encoding="utf-8", timeout=30,
                           env={**os.environ, "TZ": "UTC"})
        self.assertEqual(r.returncode, 0, r.stderr)
        res = json.loads(r.stdout)
        return res["conn"], (res["badge"] or {}).get("t"), (res["badge"] or {}).get("title")

    def test_classic_login(self):
        login = "Lancer « claude auth login » sur ce PC"
        self.assertEqual(self.facts(), ("", None, None))
        self.assertEqual(self.facts(20, state="ok"), ("connexion valable jusqu’au 21 janvier", None, None))
        self.assertEqual(self.facts(3.5, state="ok"), ("connexion valable jusqu’au 4 janvier", "connexion : 3 j", login))
        self.assertEqual(self.facts(-1, state="ok")[1:], ("connexion : expire aujourd’hui", login))
        self.assertEqual(self.facts(state="error"), ("", "connexion à refaire", login))

    def test_token(self):
        tok = {"login": "token", "warn_days": 14}
        self.assertEqual(self.facts(364.5, state="ok", **tok), ("jeton d’un an valable jusqu’au 31 décembre 2026", None, None))
        self.assertEqual(self.facts(10.5, state="ok", **tok)[1], "jeton : 10 j")
        self.assertEqual(self.facts(0.5, state="ok", **tok)[1], "jeton : expire aujourd’hui")
        self.assertEqual(self.facts(-2, state="ok", **tok)[1], "jeton : date de fin dépassée")
        self.assertEqual(self.facts(300, state="error", **tok)[1], "jeton à vérifier")
        self.assertIn("Si le jeton est refusé", self.facts(state="error", **tok)[2])
        self.assertEqual(self.facts(state="ok", **tok)[:2], ("", "jeton : date de fin à déclarer"))
        self.assertIn("token_until", self.facts(state="ok", **tok)[2])
        for days in (10.5, -2):
            self.assertIn("claude setup-token", self.facts(days, state="ok", **tok)[2])


if __name__ == "__main__":
    unittest.main()
