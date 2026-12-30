"""File written by the Producer itself under ~/.dispatch/files/ and cited by a FICHIER: line of its message
attached to the message ("h:<relative>", served by /api/upload read only), a .md
opens only once; nothing outside this folder, no upward path (..), never KEEP_DIRS (OpenProject session...),
never a symbolic link that leaves. 1) files.home_rel / home_local; 2) test app.py + headless Chromium.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_fichier_homelab"""
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "web"))
import files  # noqa: E402
import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402


class TestChemins(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="hf-")
        self.root = Path(self.tmp.name) / "files"
        (self.root / "modules").mkdir(parents=True)
        (self.root / "notes").mkdir()
        (self.root / "msg.md").write_text("# Message\n")
        (self.root / "notes" / "plan.md").write_text("plan")
        (self.root / "modules" / "session.json").write_text("{}")
        (self.root / "modules" / "lisez.md").write_text("x")
        (self.root / "layout.json").write_text("{}")
        (Path(self.tmp.name) / "secret.md").write_text("secret")
        os.symlink(Path(self.tmp.name) / "secret.md", self.root / "fuite.md")

    def tearDown(self):
        self.tmp.cleanup()

    def test_reconnus(self):
        r = self.root.as_posix()
        self.assertEqual(files.home_rel(f"{r}/msg.md", self.root), "h:msg.md")
        self.assertEqual(files.home_rel(f"{r}/notes/plan.md", self.root), "h:notes/plan.md")
        p, e = files.home_local("h:msg.md", self.root)
        self.assertEqual(p.read_text(), "# Message\n")
        self.assertEqual((e["rel"], e["name"], e["ext"], e["kind"]), ("h:msg.md", "msg.md", "md", "other"))

    def test_refuses(self):
        r = self.root.as_posix()
        for path in (f"{r}/../secret.md", f"{r}/notes/../msg.md", f"{r}/modules/session.json",
                     f"{r}/modules/lisez.md", f"{r}/layout.json", f"{r}/msg", f"{self.tmp.name}/secret.md",
                     "/etc/passwd", f"{r}/.cache.md", f"{r}x/msg.md"):
            self.assertIsNone(files.home_rel(path, self.root), path)
        for rel in ("h:../secret.md", "h:modules/session.json", "h:layout.json", "msg.md", "h:/etc/passwd.md",
                    "h:notes/../msg.md"):
            with self.assertRaises(files.FileError, msg=rel) as c:
                files.home_local(rel, self.root)
            self.assertEqual(c.exception.code, 400, rel)
        with self.assertRaises(files.FileError) as c:
            files.home_local("h:fuite.md", self.root)  # symbolic link that leaves the folder
        self.assertEqual(c.exception.code, 404)
        with self.assertRaises(files.FileError) as c:
            files.home_local("h:absent.md", self.root)
        self.assertEqual(c.exception.code, 404)


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestBureau(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        self.tr = Path(self.s.env["MAESTRO_TRANSCRIPTS"]) / "sess.jsonl"
        self.n = 0
        self.say("user", "Bonjour", -600)
        self.say("assistant", "Bonjour.", -590)
        self.root = self.s.home / "files"
        (self.root / "modules").mkdir(parents=True)
        (self.root / "message-gpp-fishmodifiers.md").write_text("# Modificateurs de poissons\n\nTexte du message à relire.\n")
        (self.root / "modules" / "session.json").write_text('{"cookie": "SECRET"}')
        td.make_task(self.s.home, 1, "Fait.")  # finished before the 1st visit: the browser is not "new"
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="hf-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def say(self, kind, text, ago=0):
        self.n += 1
        ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() + ago))
        msg = {"role": "user", "content": text} if kind == "user" else \
            {"role": "assistant", "model": "claude-test", "stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}
        with self.tr.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"type": kind, "uuid": f"u{self.n}", "timestamp": ts, "message": msg}) + "\n")

    def get(self, path):
        try:
            with urllib.request.urlopen(self.s.base + path, timeout=10) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def load(self):
        b = self.b
        b.screen(1600, 1000)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''", 20)
        b.wait("document.getElementById('net-led').className.includes('led-t') && Array.isArray(autoList('rep'))", 20)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")

    def test_message_du_producer(self):
        b = self.b
        self.load()  # browser already visited: the message that arrives afterwards is not "old"
        r = self.root.as_posix()
        self.say("assistant", "Voici le brouillon.\n\n"
                 f"FICHIER: {r}/message-gpp-fishmodifiers.md\n"
                 f"FICHIER: {r}/modules/session.json\n"
                 f"FICHIER: {r}/../tasks/x.md\n")
        b.wait("(D.chat || []).some((i) => i.k === 'maestro' && i.files)", 20)
        fl = b.js("D.chat.find((i) => i.k === 'maestro' && i.files).files")
        self.assertEqual([f["rel"] for f in fl], ["h:message-gpp-fishmodifiers.md"], "seul le document sous files/, hors modules")
        # .md opened by itself, once, labeled "hôte" (html.hote)
        b.wait("!!document.querySelector('.win-doc .win-md h1')", 20)
        self.assertIn("Modificateurs de poissons", b.js("document.querySelector('.win-doc .win-md').textContent"))
        self.assertIn("hôte", b.js("document.querySelector('.win-doc .win-t .lbl').textContent"))
        self.assertEqual(b.js("document.querySelectorAll('.atts .att').length"), 1, "pièce jointe sous le message")
        # route: read only, never outside the folder
        st, body = self.get("/api/upload?f=" + urllib.parse.quote("h:message-gpp-fishmodifiers.md"))
        self.assertEqual(st, 200)
        self.assertIn(b"Texte du message", body)
        for rel in ("h:../tasks/x.md", "h:modules/session.json", "h:%2E%2E/x.md"):
            st, body = self.get("/api/upload?f=" + urllib.parse.quote(rel, safe="%"))
            self.assertEqual(st, 400, rel)
            self.assertNotIn(b"SECRET", body)
        # closed then reload: not reopened
        b.js("document.querySelector('.win-doc .win-x').click()")
        b.wait("!document.querySelector('.win-doc')")
        time.sleep(1.5)  # layout sent
        self.load()
        time.sleep(3)
        self.assertFalse(b.js("!!document.querySelector('.win-doc')"), "document ouvert une seule fois")
        # reopened through its attachment
        b.js("document.querySelector('.atts .att').click()")
        b.wait("!!document.querySelector('.win-doc .win-md h1')", 10)
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
