"""tools/secret-guard: masking of secrets (secret_mask.py, mask.py) and guard of the commands (command_guard.py), off
until a config activates it. Every device and value is made up, token formats are assembled at run time; nothing is
contacted: the commands are only analysed. Run: python3 -m unittest tests.test_secret_guard"""
import json
import os
import random
import re
import shutil
import string
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "tools" / "secret-guard"
sys.path.insert(0, str(TOOL))
from command_guard import Guard  # noqa: E402
from secret_mask import M, mask  # noqa: E402

F = "Fake-Secret!42"                                      # only its field name gives it away
MIXED = "aB3dE5gH7j" + "K9mN1pQr2S"                       # 20 characters, random looking
B64 = "kFv3/sB9+Qe7rT1xYz0aLm" + "N8pQ2uVw4iJk6hGf5dSc0="
PASSWORD = "tR7#kq2" + "!Zp9$vL4&x"                       # as a password manager makes them
SECTIONS = ("mgmt", "ips", "auto_speedtest", "super_cloudaccess", "rsyslogd", "snmp", "guest_access")


class Shapes(unittest.TestCase):
    def test_harmless_name(self):
        for v in (MIXED, B64, "9f8e7d6c5b4a" * 4, "JBSWY3DP" + "EHPK3PXP", "k3j5h2k5j3h2" + "g5k3j2h5g3k2",
                  "otpauth" + "://totp/x?secret=abc", ":".join(["a1"] * 16), "$6$" + "salt$fakefakefake"):
            for text in (json.dumps({"note": v}), f"note: {v}", f"NOTE={v}\n", f"see {v} here", f"<note>{v}</note>"):
                with self.subTest(text):
                    self.assertNotIn(v, mask(text))

    def test_generated_password_under_a_harmless_name(self):
        for text in (json.dumps({"note": PASSWORD}), json.dumps({"a": {"list": ["x", PASSWORD]}}, indent=1), f"note: {PASSWORD}",
                     f"NOTE={PASSWORD}\n", f"note: '{PASSWORD}'", json.dumps({"note": PASSWORD, "b": 1}, indent=1)[:-2]):
            with self.subTest(text):
                self.assertNotIn(PASSWORD, mask(text))

    def test_random_values(self):
        """Rates given in the README."""
        rnd, letters = random.Random(7), string.ascii_letters + string.digits
        for alphabet, size, most in ((letters, 32, 0.01), (letters, 16, 0.2), (letters + "!#$%&*+-=?@^_~", 16, 0.1),
                                     (letters + "!#$%&*+-=?@^_~", 24, 0.03)):
            draws = ["".join(rnd.choice(alphabet) for _ in range(size)) for _ in range(500)]
            shown = sum(v in mask(json.dumps({"note": v})) for v in draws)
            self.assertLessEqual(shown / 500, most, (size, len(alphabet)))

    def test_ordinary_text_untouched(self):
        for t in ("/srv/HomeBackup/service2026/Xa/b.tar.gz", "snapshot-20260102T043000Z.tar.gz", "2026-01-02T03:00:00Z",
                  "ExampleCoreTaskSchedulerGetInfo", "aa:bb:cc:dd:ee:ff", "12345678-1234-4234-8234-123456789abc",
                  '{"_id": "' + "0a1b2c3d" * 3 + '"}', "image@sha256:" + "ab12" * 16, "DISK 80EXAMPLE-00AB12",
                  "url: https://docs.example/a/B2?x=1", '{"path": "C:\\\\Program Files\\\\App-2\\\\Bin.exe"}', "mail: First.Last2@mail.example",
                  "version: 1.2.3-RC.1+Build.5", "file: Report_2026-01-02_Final.pdf", "when: Mon,02-Jan-2026_03:04"):
            with self.subTest(t):
                self.assertEqual(mask(t), t)


class Names(unittest.TestCase):
    def test_section_named_by_key(self):
        rows = [{"key": k, "enabled": True} for k in SECTIONS]
        for text in (json.dumps(rows), json.dumps(rows, indent=2)):
            self.assertEqual(json.loads(mask(text)), rows)

    def test_sections_in_a_fragment(self):
        """Cut JSON, lines of grep: hidden unless named by the config, then not erased elsewhere."""
        rows = [{"key": k, "enabled": True} for k in SECTIONS]
        for text in (json.dumps(rows)[:-3], json.dumps(rows, indent=2)[:-3], "\n".join(f'  "key": "{k}",' for k in SECTIONS),
                     "\n".join(f"key: {k}" for k in SECTIONS)):
            with self.subTest(text[:30]):
                self.assertEqual(mask(text, section_names=SECTIONS), text)
                self.assertNotIn("mgmt", mask(text))

    def test_section_names_open_nothing_else(self):
        for text in ('"api_key": "mgmt",', "password: mgmt", '"key": "dragon",', f"key: {F}"):
            with self.subTest(text):
                self.assertIn(M, mask(text, section_names=SECTIONS))

    def test_key_is_a_key(self):
        for o in ({"key": F}, {"key": "hunter2"}, {"key": "dragon", "ssid": "wifi"}, {"key": F, "value": 1},
                  {"key": "xkcdqwrtzpl"}, {"api_key": "mgmt"}):
            with self.subTest(o):
                self.assertIn(M, mask(json.dumps(o)))

    def test_record_fields(self):
        o = json.dumps({"key": "identity", "name": "x", "site_id": "1"})
        self.assertIn(M, mask(o))
        self.assertEqual(mask(o, record_fields=("site_id",)), o)

    def test_extra_names(self):
        self.assertIn("plain", mask("x_iapp: plain"))
        self.assertNotIn("plain", mask("x_iapp: plain", extra_names=re.compile("^x_")))

    def test_section_named_after_a_secret(self):
        r = mask(json.dumps({"key": "api_token", "value": F}))
        self.assertIn("api_token", r)
        self.assertNotIn(F, r)

    def test_forms(self):
        env = f"services:\n  db:\n    environment:\n      DB_PASSWORD: {F}\n      API_KEY: |\n        {F}\n      - name: SMTP_TOKEN\n        value: {F}\n"
        for text in (json.dumps({"a": [{"dbPassword": F}], "log": f"used {F}"}), f"export DB_PASS='{F}'", env, f"tool --password {F} x",
                     f"<Password>{F}</Password>", f"postgres://app:{F}@db:5432/x", f'{{"password": "{F}", "b": 1', f"PASSWORD={F}\nlog {F}",
                     json.dumps({"headers": [["X-Api-Key", F]]}), f"curl -u bob:{F} http://x"):
            with self.subTest(text):
                self.assertNotIn(F, mask(text))

    def test_descriptions_stay(self):
        for t in ("session_timeout: 3600", "password: none", '{"token_type": "bearer"}', "auth_mode=disabled"):
            with self.subTest(t):
                self.assertEqual(mask(t), t)
        for t in ("password: 3600", "pin: 1234", f"password_mode: {F}", "session: abcdef"):
            with self.subTest(t):
                self.assertIn(M, mask(t))


class Folder(unittest.TestCase):
    """A copy of the tool with its own config.json, as on a PC."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="secret-guard-")
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        for f in TOOL.glob("*.py"):
            shutil.copy(f, self.d)

    def config(self, value):
        (self.d / "config.json").write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")

    def script(self, *args, stdin=b""):
        env = {k: v for k, v in os.environ.items() if k != "SECRET_GUARD_CONFIG"}
        p = subprocess.run([sys.executable, "-B", *map(str, args)], input=stdin, capture_output=True, cwd=self.d, env=env, timeout=60)
        return p.returncode, p.stdout.decode("utf-8"), p.stderr.decode("utf-8")


class MaskCommand(Folder):
    def test_cmd_masks_both_outputs_and_keeps_the_code(self):
        code = f"import sys; print('password={F}'); print('token: {F}', file=sys.stderr); sys.exit(3)"
        rc, out, err = self.script("mask.py", "cmd", "--", sys.executable, "-c", code)
        self.assertEqual((rc, F in out + err, M in out, M in err), (3, False, True, True), (out, err))

    def test_filter_file_and_output(self):
        self.assertEqual(self.script("mask.py", stdin=f"é password={F}\n".encode())[1], f"é password={M}\n")
        (self.d / "x.env").write_bytes(f"A=1\nDB_PASS={F}\n".encode())
        self.assertEqual(self.script("mask.py", "file", "x.env")[1], f"A=1\nDB_PASS={M}\n")
        self.script("mask.py", "file", "-o", "out.txt", "x.env")
        self.assertEqual((self.d / "out.txt").read_text("utf-8"), f"A=1\nDB_PASS={M}\n")

    def test_rules_of_the_config(self):
        self.config({"mask": {"extra_names": "^x_", "section_names": ["mgmt"], "record_fields": []}})
        self.assertEqual(self.script("mask.py", stdin=b"key: mgmt\nx_a: plain")[1], f"key: mgmt\nx_a: {M}\n")

    def test_unusable_config_displays_nothing(self):
        for bad in ("{", {"mask": {"extra_names": "("}}, {"mask": {"section_names": "mgmt"}}, {"mask": {"section_name": []}}, []):
            with self.subTest(bad):
                self.config(bad)
                rc, out, err = self.script("mask.py", stdin=b"harmless")
                self.assertEqual((rc, out), (2, ""))
                self.assertIn("nothing displayed", err)

    def test_example_config(self):
        self.config((TOOL / "config.example.json").read_text("utf-8"))
        self.assertEqual(self.script("mask.py", stdin=b"a: 1")[:2], (0, "a: 1\n"))


CONFIG = {"enabled": True, "devices": [r"\bnas\.example\b", r"192\.0\.2\.10\b", r"\$(?:env:)?\{?NAS_HOST\b"],
          "names": ["^NAS_HOST$", r"nas\.example"], "reader_scripts": ["nas-run.sh"], "masker": "mask.py", "raw_dirs": ["raw"]}
URL = "https://nas.example/api"

DENIED = [
    f"curl {URL}", f"curl {URL} | cat", f"X=`curl {URL}`; echo $X", f"(curl {URL})", f"! curl {URL}", f"curl {URL} &",
    f"curl {URL} |& cat", f"case $x in a) curl {URL};; esac", f"diff <(curl {URL}) a", f"read X < <(curl {URL}); echo $X",
    f'C="curl {URL}"; $C', f'C="curl {URL}"; eval "$C"', f'echo "curl {URL}" | bash', f"cat <<E | sh\ncurl {URL}\nE",
    f"function f {{ curl {URL}; }}; f", "for h in a nas.example; do curl https://$h/x; done", "H=nas; curl https://$H.example/x",
    'curl "https://${NAS_HOST}/x"', "sh -x nas-run.sh < x", "scp nas.example:/etc/x .", "ssh gate 'ssh root@nas.example id'",
    f"curl {URL} | tee copy | python mask.py", f"curl {URL} > raw/../x", f"wget {URL}", f"curl {URL} | while read l; do echo $l; done",
    f"python mask.py cmd -- sh -c 'curl {URL} > x'", "ssh nas.example id | python mask.py", f"ls\ncurl \\\n  {URL}",
    f"python - <<E\nimport httpx\nprint(httpx.get('{URL}'))\nE", f"node -e \"fetch('{URL}')\"", f"curl -v {URL} | python mask.py",
    f"timeout 20 env A=1 curl {URL}", f"wsl -d Ubuntu -- bash -c 'curl {URL}'", "cat //nas.example/share/x.conf",
    f'git commit -m "x"; curl {URL}', f"curl '{URL}", "ssh gate 'bash -s' <<'E'\ncurl " + URL + "\nE",
]
ALLOWED = [
    f"curl {URL} | python mask.py", f"python3 -u tools/mask.py cmd -- curl -v {URL}", f"curl {URL} > raw/x.json",
    f"curl {URL} >/dev/null 2>&1 && echo up", f"curl {URL} | sha256sum", f'[ "$(curl {URL})" = ok ]', "ping nas.example",
    f"git commit -m 'curl {URL}'", f'gh pr create --body "curl {URL}"', f"grep -rn 'curl {URL}' .", f"# curl {URL}",
    f"cat > doc.md <<'E'\ncurl {URL}\nE", "echo 'ssh nas.example' >> notes", "cat nas-run.sh", f"curl https://other.example/?u={URL}",
    f"curl https://other.example -d 'target={URL}'", f"claude -p 'read {URL} with curl'", "ssh gate 'df -h'",
    "ssh -N -L 8080:nas.example:80 gate", "echo $((1 << 2))", "[[ a =~ ^(a|b)$ ]] && echo ok", "scp x.sh nas.example:/tmp/",
    f'R=$(curl {URL}); printf "%s" "$R" | python mask.py', "ssh nas.example id 2>&1 | python mask.py",
]
PS_DENIED = [f'Invoke-RestMethod -Uri "{URL}"', f"$r = irm {URL}\n$r | ConvertTo-Json", f"(irm {URL}).data",
             'curl.exe "https://$env:NAS_HOST/x"', f"iwr {URL} -OutFile C:\\tmp\\x.json", "Get-Content \\\\nas.example\\share\\x",
             f"[Net.WebClient]::new().DownloadString('{URL}')"]
PS_ALLOWED = [f"curl.exe {URL} | python mask.py", f"$r = curl.exe {URL}; $r | python mask.py", f"git commit -m @'\ncurl {URL}\n'@",
              "Test-NetConnection nas.example -Port 22", f"Select-String -Path *.md -Pattern 'curl {URL}'"]


class Commands(unittest.TestCase):
    def test_bash_and_powershell(self):
        for tool, commands, refused in (("Bash", DENIED, True), ("Bash", ALLOWED, False), ("PowerShell", PS_DENIED, True),
                                        ("PowerShell", PS_ALLOWED, False)):
            for c in commands:
                with self.subTest(c, refused=refused):
                    self.assertEqual(Guard(CONFIG).check(tool, {"command": c}) is not None, refused)

    def test_reasons(self):
        for c, reason in ((f"curl {URL}", "shown"), (f"curl {URL} > x.json", "draft"), ("ssh nas.example id | python mask.py", "stderr")):
            self.assertEqual(Guard(CONFIG).check("Bash", {"command": c}), reason)

    def test_other_tools(self):
        check = Guard(CONFIG).check
        self.assertIsNotNone(check("Read", {"file_path": "\\\\nas.example\\share\\x.conf"}))
        self.assertIsNotNone(check("WebFetch", {"url": URL, "prompt": "x"}))
        self.assertIsNone(check("Read", {"file_path": "docs/nas.example.md"}))
        self.assertIsNone(check("WebFetch", {"url": "https://other.example/?q=nas.example", "prompt": "x"}))

    def test_local_scripts(self):
        with tempfile.TemporaryDirectory(prefix="secret-guard-") as d:
            Path(d, "read.sh").write_text(f"#!/bin/sh\ncurl {URL}\n", "utf-8")
            Path(d, "clean.sh").write_text(f"#!/bin/sh\ncurl {URL} | python mask.py\n", "utf-8")
            Path(d, "read.py").write_text(f"import subprocess\nsubprocess.run(['curl', '{URL}'])\n", "utf-8")
            for c, refused in (("bash read.sh", True), ("./read.sh", True), ("python read.py", True), ("bash clean.sh", False),
                               ("cat read.sh", False), ("python mask.py cmd -- bash read.sh", False)):
                with self.subTest(c):
                    self.assertEqual(Guard(CONFIG, d).check("Bash", {"command": c}) is not None, refused)


class Activation(Folder):
    def hook(self, command=f"curl {URL}", *args, tool="Bash", field="command"):
        call = {"tool_name": tool, "cwd": str(self.d), "tool_input": {field: str(command)}}
        rc, out, err = self.script("command_guard.py", *args, stdin=json.dumps(call).encode())
        self.assertEqual((rc, err), (0, ""))
        if not out:
            return None
        answer = json.loads(out)["hookSpecificOutput"]
        self.assertEqual((answer["hookEventName"], answer["permissionDecision"]), ("PreToolUse", "deny"))
        return answer["permissionDecisionReason"]

    def test_off_until_activated(self):
        self.assertIsNone(self.hook())                                   # no config
        self.assertIsNone(self.hook(f"curl {URL}", self.d / "absent.json"))
        example = json.loads((TOOL / "config.example.json").read_text("utf-8"))
        off = [{}, {"mask": {}}, example] + [{"guard": {**CONFIG, "enabled": v}} for v in (False, None, "true", 1)]
        off += [{"guard": {k: v for k, v in CONFIG.items() if k != "enabled"}}]
        off += [CONFIG]                                                  # keys at the top level: not a "guard" section
        off += [{"guard": {**CONFIG, "devices": v}} for v in ([], [""], None)]     # an empty list is not "everything"
        for config in off:
            with self.subTest(config):
                self.config(config)
                self.assertIsNone(self.hook())
        example["guard"]["enabled"] = True
        self.config(example)
        self.assertIsNotNone(self.hook())

    def test_active(self):
        self.config({"guard": {**CONFIG, "devices": ["", *CONFIG["devices"]], "messages": {"help": "Use X."}}})
        self.assertIn("Use X.", self.hook())
        self.assertIsNone(self.hook("curl https://other.example/x"))
        self.assertIsNone(self.hook(f"curl {URL} | python mask.py"))

    def test_broken_config_is_said(self):
        for bad in ("{", {"guard": {**CONFIG, "devices": ["("]}}, {"guard": {**CONFIG, "devices": ["x*"]}},
                    {"guard": {**CONFIG, "devices": "nas"}}, {"guard": {**CONFIG, "names": [3]}}, {"guard": {**CONFIG, "messages": "x"}}):
            with self.subTest(bad):
                self.config(bad)
                self.assertIn("configuration cannot be applied", self.hook("ls") or "")
                self.assertIsNone(self.hook(self.d / "config.json", tool="Read", field="file_path"))      # to repair it
                self.assertIsNotNone(self.hook(self.d / "mask.py", tool="Read", field="file_path"))


if __name__ == "__main__":
    unittest.main()
