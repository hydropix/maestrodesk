"""Free discussions, server side: web/chats.py with the fake worker
(tests/fake_claude_meeting.py, no isolation: MAESTRO_CHAT_ISOLATE=off), claude arguments, quota (Sonnet in
caution, refusal at 90 %, cutoff at 95 %), attachments, files, purge, deletion; and the real isolated unit
(`systemd-run --user`, probe in place of claude) when the --user manager answers.
Everything in temporary folders, never the real ~/.dispatch. Run: ~/dispatch/.venv/bin/python -m unittest
tests.test_discussions"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
FAKE = ROOT / "tests" / "fake_claude_meeting.py"
TMP = tempfile.TemporaryDirectory(prefix="discussions-test-")
HOME = Path(TMP.name) / "dispatch"
HOME.mkdir()
(HOME / "config.json").write_text(json.dumps({
    "machines": {"homelab": {"host": "local", "shell": "posix", "claude": str(FAKE), "transport": "local"}},
    "projects": {}}), encoding="utf-8")
REAL_RUN = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
os.environ["DISPATCH_HOME"] = str(HOME)
os.environ["XDG_RUNTIME_DIR"] = str(Path(TMP.name) / "no-user-bus")  # sh -c fallback
os.environ["MAESTRO_CHAT_ISOLATE"] = "off"
sys.path.insert(0, str(ROOT / "web"))
spec = importlib.util.spec_from_file_location("core_discussions", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
follow_parts(core)
core.GRACE = 1
import chats  # noqa: E402


class Guard:
    """Fake quota_guard: level of the Producer's account."""
    def __init__(self, level):
        self.level = level

    def states(self, cfg, producer):
        return {producer: {"level": self.level}}


def wait_for(fn, timeout=20, step=0.2):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    raise AssertionError("attente dépassée")


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=TMP.name))
        self.ups = Path(tempfile.mkdtemp(dir=TMP.name))
        self.c = chats.Chats(core, upload_local=self.upload, root=self.root)
        self.level, self.surv = "vert", {}
        self._qg, self._ss = core._quota_guard, core.survival_state
        core._quota_guard = lambda: Guard(self.level)
        core.survival_state = lambda cfg=None: self.surv

    def tearDown(self):
        core._quota_guard, core.survival_state = self._qg, self._ss
        for r in self.c.rows(10_000):
            if r["busy"]:
                self.c.stop(r["id"])

    def upload(self, rel):
        p = self.ups / rel
        if not p.is_file():
            raise ValueError("introuvable")
        return p, {}

    def idle(self, cid):
        return wait_for(lambda: not self.c.summary(self.root / cid, self.c._read(self.root / cid))["busy"])

    def args(self, cid, n):
        return json.loads((self.root / cid / f"t{n:02d}" / "args.json").read_text())["args"]


class Arguments(unittest.TestCase):
    def test_permissions(self):
        a = chats.Chats(core, root=TMP.name).args({"session_id": "s1"}, "opus", resume=False)
        self.assertEqual(a[a.index("--permission-mode") + 1], "acceptEdits")  # write in the current folder only
        self.assertEqual(a[a.index("--permission-prompts") + 1], "none")
        self.assertEqual(a[a.index("--setting-sources") + 1], "")
        self.assertIn("--strict-mcp-config", a)
        self.assertIn("Bash", a[a.index("--disallowedTools") + 1].split(","))
        self.assertEqual(a[a.index("--allowedTools") + 1], "WebSearch,WebFetch")
        self.assertEqual((a[a.index("--model") + 1], a[a.index("--effort") + 1]), ("opus", "medium"))
        self.assertIn("--append-system-prompt", a)
        self.assertEqual(a[a.index("--session-id") + 1], "s1")


class Cycle(Base):
    def test_ouvrir_parler_reprendre(self):
        x = self.c.open("[voice] Bonjour, parle-moi des volcans")
        self.assertEqual(x["title"], "Bonjour, parle-moi des volcans")
        self.idle(x["id"])
        d = self.c.detail(x["id"])
        self.assertEqual([m["k"] for m in d["messages"]], ["user", "session"])
        self.assertIn("Bien reçu", d["messages"][1]["text"])
        self.assertEqual(d["messages"][1]["model"], "opus")
        self.assertFalse((self.root / x["id"] / "meta.json").exists())  # never taken for a task
        self.c.say(x["id"], "et ensuite ?")
        self.idle(x["id"])
        a = self.args(x["id"], 2)
        self.assertEqual(a[a.index("--resume") + 1], x["session_id"])
        self.assertEqual(Path(json.loads((self.root / x["id"] / "t02" / "args.json").read_text())["cwd"]).name, "work")

    def test_refus_pendant_reponse(self):
        x = self.c.open("réponds LENT")
        with self.assertRaises(chats.ChatError):
            self.c.say(x["id"], "encore")
        self.c.stop(x["id"])
        self.assertEqual(self.c.detail(x["id"])["messages"][1]["state"], "cancelled")
        self.c.say(x["id"], "reprends")  # turn cut: note at the top of the next one
        self.assertIn("coupée", (self.root / x["id"] / "t02" / "prompt.txt").read_text())

    def test_discussion_vide_puis_message(self):
        x = self.c.open("")
        self.assertEqual(x["turns"], [])
        self.c.say(x["id"], "Premier message")
        self.assertEqual(self.c._read(self.root / x["id"])["title"], "Premier message")

    def test_renommer_archiver_supprimer(self):
        x = self.c.open("")
        self.c.rename(x["id"], "Vacances")
        self.c.archive(x["id"])
        r = self.c.rows()
        self.assertEqual((r[0]["title"], bool(r[0]["archived"])), ("Vacances", True))
        self.c.archive(x["id"], archived=False)
        self.assertFalse(self.c.rows()[0]["archived"])
        self.c.delete(x["id"])
        self.assertFalse((self.root / x["id"]).exists())
        with self.assertRaises(chats.ChatError):
            self.c.detail(x["id"])

    def test_identifiant_invalide(self):
        for bad in ("../x", "c1210-000000-zzzz", ""):
            with self.assertRaises(chats.ChatError):
                self.c.detail(bad)


class Fichiers(Base):
    def test_piece_jointe_et_fichiers(self):
        (self.ups / "2026-12-10").mkdir()
        (self.ups / "2026-12-10" / "note.txt").write_text("contenu")
        x = self.c.open("lis la note", ["2026-12-10/note.txt"])
        self.assertTrue((self.root / x["id"] / "work" / "pj" / "note.txt").is_file())
        self.assertIn("[pièce jointe : pj/note.txt]", (self.root / x["id"] / "t01" / "prompt.txt").read_text())
        self.idle(x["id"])
        (self.root / x["id"] / "work" / "resume.md").write_text("# écrit par la session")
        d = self.c.detail(x["id"])
        self.assertEqual({f["name"] for f in d["files"]}, {"pj/note.txt", "resume.md"})
        self.assertEqual(d["messages"][0]["files"], ["note.txt"])
        self.assertEqual(self.c.file(x["id"], "resume.md").name, "resume.md")
        for bad in ("../chat.json", "../cfg", "/etc/passwd", "pj"):
            with self.assertRaises(chats.ChatError):
                self.c.file(x["id"], bad)

    def test_piece_jointe_introuvable(self):
        with self.assertRaises(chats.ChatError):
            self.c.open("x", ["2026-12-10/absent.txt"])
        self.assertEqual(self.c.rows(), [])  # nothing left behind


class Quota(Base):
    def test_sonnet_en_prudence(self):
        self.level = "prudence"
        x = self.c.open("bonjour")
        self.idle(x["id"])
        a = self.args(x["id"], 1)
        self.assertEqual(a[a.index("--model") + 1], "sonnet")
        self.assertEqual(self.c.detail(x["id"])["quota"]["model"], "sonnet")
        self.level = "vert"
        self.c.say(x["id"], "et là ?")
        self.idle(x["id"])
        a = self.args(x["id"], 2)
        self.assertEqual(a[a.index("--model") + 1], "opus")

    def test_refus_a_90(self):
        self.surv = {"blocked": True, "active": False, "why": "Personal : 5h 91 % ≥ 90 %", "resets": time.time() + 600}
        with self.assertRaises(chats.ChatError) as e:
            self.c.open("bonjour")
        self.assertIn("Limite de quota du Producer", str(e.exception))
        self.assertEqual(self.c.rows(), [])

    def test_coupure_a_95(self):
        x = self.c.open("réponds LENT")
        self.c.tick()
        self.assertTrue(self.c.rows()[0]["busy"])  # under the limit: nothing
        self.surv = {"blocked": True, "active": True, "why": "Personal : 5h 96 % ≥ 95 %"}
        self.c.tick()
        m = self.c.detail(x["id"])["messages"][1]
        self.assertEqual(m["state"], "cancelled")
        self.assertIn("limite dure", m["cause"])


class Purge(Base):
    def test_trente_jours(self):
        old = self.c.open("")
        kept = self.c.open("")
        arch = self.c.open("")
        self.c.archive(arch["id"])
        for x in (old, arch):
            d = self.root / x["id"]
            y = self.c._read(d)
            y["updated"] = "2026-10-01 10:00:00"
            self.c._write(d, y, touch=False)
        self.assertEqual(self.c.purge(), [old["id"]])
        self.assertEqual({r["id"] for r in self.c.rows()}, {kept["id"], arch["id"]})


class Pret(unittest.TestCase):
    def test_jeton(self):
        tok = Path(TMP.name) / "tok"
        c = chats.Chats(core, root=TMP.name, token=tok)
        old = chats.ISOLATE
        chats.ISOLATE = True
        try:
            self.assertIn("absent", c.ready()["why"])
            tok.write_text("CLAUDE_CODE_OAUTH_TOKEN=x\n")
            tok.chmod(0o644)
            self.assertIn("chmod 600", c.ready()["why"])
            tok.chmod(0o600)
            self.assertTrue(c.ready()["ok"])
        finally:
            chats.ISOLATE = old


PROBE = r"""#!/usr/bin/env python3
# Sonde lancée à la place de claude dans l'unité isolée : ce qu'elle voit, en flux stream-json.
import json, os, sys
sys.stdin.read()
seen = {{p: os.path.exists(p) for p in ("{dispatch}", "{home}/.claude", "{home}/maestro", "{home}/src", "{home}/.dispatch/config.json")}}
try:
    open("/etc/maestro-probe", "w")
    etc = True
except OSError:
    etc = False
open("ecrit.txt", "w").write("ok")
res = json.dumps({{"seen": seen, "etc": etc, "token": os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"),
                   "cfg": os.environ.get("CLAUDE_CONFIG_DIR"), "cwd": os.getcwd()}})
print(json.dumps({{"type": "result", "subtype": "success", "is_error": False, "duration_api_ms": 1, "result": res}}), flush=True)
"""


@unittest.skipUnless(shutil.which("systemd-run") and Path(REAL_RUN, "bus").exists(), "gestionnaire systemd --user absent")
class Isolation(unittest.TestCase):
    """Real isolated systemd-run --user unit (same path as in service), probe in place of claude."""

    def test_unite_isolee(self):
        root = Path(tempfile.mkdtemp(prefix="disc-iso-", dir=Path.home() / ".cache")) if (Path.home() / ".cache").is_dir() \
            else Path(tempfile.mkdtemp(prefix="disc-iso-"))
        tok = root / "tok"
        tok.write_text("CLAUDE_CODE_OAUTH_TOKEN=jeton-de-test\n")
        tok.chmod(0o600)
        old_env, old_iso = os.environ["XDG_RUNTIME_DIR"], chats.ISOLATE
        os.environ["XDG_RUNTIME_DIR"] = REAL_RUN
        chats.ISOLATE = True
        cfg_file = HOME / "config.json"
        cfg_old = cfg_file.read_text()
        try:
            c = chats.Chats(core, root=root / "chats", token=tok)
            x = c.open("")
            d = root / "chats" / x["id"]
            probe = d / "probe.py"  # only the discussion's folder is visible in the unit
            probe.write_text(PROBE.format(dispatch=str(Path.home() / ".dispatch"), home=str(Path.home())))
            probe.chmod(0o755)
            cfg = json.loads(cfg_old)
            cfg["machines"]["homelab"]["claude"] = str(probe)
            cfg_file.write_text(json.dumps(cfg))
            c.say(x["id"], "sonde")
            wait_for(lambda: (d / "t01" / "exit").exists(), timeout=40)
            out = json.loads(c.detail(x["id"])["messages"][1]["text"])
            self.assertEqual(set(out["seen"].values()), {False}, out["seen"])  # neither ~/.dispatch, nor ~/.claude, nor src
            self.assertFalse(out["etc"])
            self.assertEqual(out["token"], "jeton-de-test")
            self.assertEqual(out["cfg"], str(d / "cfg"))
            self.assertEqual(out["cwd"], str(d / "work"))
            self.assertTrue((d / "work" / "ecrit.txt").is_file())
            self.assertTrue(c.core.read_meta(d / "t01").get("unit", "").startswith("maestro-chat-"))
        finally:
            cfg_file.write_text(cfg_old)
            os.environ["XDG_RUNTIME_DIR"] = old_env
            chats.ISOLATE = old_iso
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
