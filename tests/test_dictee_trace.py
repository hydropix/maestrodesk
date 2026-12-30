"""Dictation: hidden trace of the corrections for Maestro.
- voice/corrections.py: traced replacements (apply(..., trace)), "faux" counter on the command line.
- web/dictee.py: "[corrections : …]" note (filter of retouched corrections), "faux" in public().
- API: app.py on a test port (dispatch venv), local fake dictation service, send to Maestro captured
  and copied into a test transcript: the note goes to Maestro, the display does not show it.
- Browser: real app.js in headless Chromium (Validate pop-up, Edit + retouch, Dictation tab).
Temporary folders only, never the real ~/.dispatch. Run: python3 -m unittest discover tests
"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "voice"))
import corrections  # noqa: E402

sys.path.insert(0, str(ROOT / "tests"))
from test_layout import CHROMIUM, VENV_PY  # noqa: E402  (common source, quick mode)
from wait_desk import wait_desk  # noqa: E402  (401/403: isolation absente)
LIST = {"version": 1, "corrections": [
    {"de": ["Cloud Code", "clode code"], "vers": "Claude Code", "ajoute": "2026-12-06", "vu": 3},
    {"de": ["bata"], "vers": "beta", "vu": 2, "faux": 1},
    {"de": ["home lab"], "vers": "homelab"}]}


def load_dictee(path):
    """web/dictee.py loaded with a test corrections file (path read at import)."""
    old = os.environ.get("MAESTRO_DICTEE_CORRECTIONS")
    os.environ["MAESTRO_DICTEE_CORRECTIONS"] = str(path)
    try:
        spec = importlib.util.spec_from_file_location("dictee_under_test", ROOT / "modules" / "voice" / "dictee.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        if old is None:
            os.environ.pop("MAESTRO_DICTEE_CORRECTIONS")
        else:
            os.environ["MAESTRO_DICTEE_CORRECTIONS"] = old


class Trace(unittest.TestCase):
    def test_trace(self):
        rules = corrections.compile_rules(LIST)
        trace = []
        text, hits = corrections.apply("cloud code et Home Lab. Home lab, bata", rules, trace)
        self.assertEqual(text, "Claude Code et homelab. Homelab, beta")
        self.assertEqual(hits, {"Claude Code": 1, "homelab": 2, "beta": 1})
        self.assertEqual(trace, [{"de": "cloud code", "vers": "Claude Code", "at": 0},
                                 {"de": "Home Lab", "vers": "homelab", "at": 14},
                                 {"de": "Home lab", "vers": "Homelab", "at": 24},
                                 {"de": "bata", "vers": "beta", "at": 34}])
        self.assertEqual(corrections.apply("rien", rules), ("rien", {}))  # no trace: unchanged

    def test_appel_et_echec(self):
        with tempfile.TemporaryDirectory(prefix="dictee-trace-") as t:
            p = Path(t, "c.json")
            p.write_text(json.dumps(LIST))
            c = corrections.Corrections(p)
            trace = []
            self.assertEqual(c("clode code", trace)[0], "Claude Code")
            self.assertEqual(trace, [{"de": "clode code", "vers": "Claude Code", "at": 0}])
            p.write_text("{pas du json")
            trace = []
            self.assertEqual(c("clode code", trace), ("clode code", {}))
            self.assertEqual(trace, [])


class Faux(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="dictee-faux-")
        self.p = Path(self.tmp.name, "dictee-corrections.json")
        self.p.write_text(json.dumps(LIST, ensure_ascii=False, indent=2))
        self.p.chmod(0o640)
        self.orig = self.p.read_bytes()

    def tearDown(self):
        self.tmp.cleanup()

    def test_incremente(self):
        e, n = corrections.bump_faux("CLOUD-code", self.p)
        self.assertEqual((e["vers"], n), ("Claude Code", 1))
        self.assertEqual(self.p.with_name(self.p.name + ".bak").read_bytes(), self.orig)
        data = json.loads(self.p.read_text())
        self.assertEqual(data["corrections"][0]["faux"], 1)
        self.assertEqual(data["corrections"][0]["vu"], 3)  # the rest intact
        self.assertEqual(data["corrections"][1:], LIST["corrections"][1:])
        self.assertEqual(self.p.stat().st_mode & 0o777, 0o640)
        self.assertEqual(len(self.p.read_text().splitlines()), 8)  # one entry per line
        self.assertEqual(corrections.bump_faux("bata", self.p)[1], 2)
        self.assertEqual(corrections.bump_faux("homelab", self.p)[1], 1)  # by "vers", single entry
        self.assertEqual([x.name for x in Path(self.tmp.name).iterdir() if x.name.endswith(".tmp")], [])

    def test_refus(self):
        with self.assertRaises(LookupError):
            corrections.bump_faux("inconnu", self.p)
        with self.assertRaises(ValueError):
            corrections.bump_faux("  ", self.p)
        self.assertEqual(self.p.read_bytes(), self.orig)
        self.assertFalse(self.p.with_name(self.p.name + ".bak").exists())

    def test_ligne_de_commande(self):
        cli = [sys.executable, str(ROOT / "voice" / "corrections.py")]
        out = subprocess.run(cli + ["--faux", "Cloud Code", "--file", str(self.p)], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("faux = 1", out.stdout)
        env = dict(os.environ, MAESTRO_DICTEE_CORRECTIONS=str(self.p))
        out = subprocess.run(cli + ["--faux", "Cloud Code"], capture_output=True, text=True, timeout=30, env=env)
        self.assertIn("faux = 2", out.stdout)
        out = subprocess.run(cli + ["--faux", "nulle part", "--file", str(self.p)], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 1)
        self.assertIn("no entry", out.stderr)
        self.assertEqual(json.loads(self.p.read_text())["corrections"][0]["faux"], 2)


class Note(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="dictee-note-")
        self.p = Path(self.tmp.name, "c.json")
        self.p.write_text(json.dumps(LIST))
        self.d = load_dictee(self.p)

    def tearDown(self):
        self.tmp.cleanup()

    def test_note(self):
        fx = [{"de": "Cloud Code", "vers": "Claude Code"}, {"de": "bata", "vers": "beta"},
              {"de": "cloud code", "vers": "Claude Code"}, {"de": "home lab", "vers": "homelab"}, "bruit", {"de": 1}]
        text = "[voice] lance Claude\nCode sur le projet beta"
        self.assertEqual(self.d.note(text, fx), "[corrections : « Cloud Code » → « Claude Code » ; « bata » → « beta »]")
        self.assertEqual(self.d.note("[voice] rien de tout ça, kalvorts", fx), "")  # retouched: nothing
        self.assertEqual(self.d.note(text, []), "")
        self.assertEqual(self.d.note(text, None), "")
        odd = self.d.note("[voice] a [b] c", [{"de": "x]\n[y «z»", "vers": "[b]"}])
        self.assertEqual(odd, "[corrections : « x) (y \"z\" » → « (b) »]")
        many = [{"de": f"m{i}", "vers": "beta"} for i in range(50)]
        self.assertEqual(self.d.note(text, many).count("→"), self.d.FIX_MAX)
        for msg in (f"{text}\n\n{self.d.note(text, fx)}", f"{text}\n\n{odd}"):
            self.assertEqual(self.d.FIX_NOTE.sub("", msg), text)

    def test_public_faux(self):
        e = self.d.public()["entries"]
        self.assertEqual([x["faux"] for x in e], [None, 1, None])


class FakeStt(BaseHTTPRequestHandler):
    """Fake maestro-voice: applies the real test list to the "heard" text."""
    said = "cloud code, et bata sur le home lab"
    rules = corrections.compile_rules(LIST)

    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", "0")))
        trace = []
        text, applied = corrections.apply(self.said, self.rules, trace)
        body = json.dumps({"text": text, "duration": 2.0, "seconds": 0.1, "recovered": 0, "unheard": 0,
                           "applied": applied, "corrected": sum(applied.values()), "fixes": trace}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


# app.py whose send to Maestro is replaced by a capture, copied into the test transcript
# (as Claude Code would do) to check the display.
HARNESS = """
import datetime, json, os, sys, uuid
sys.path.insert(0, os.environ["WEB_DIR"])
import app
def capture(text):
    with open(os.environ["SENT_FILE"], "a") as f:
        f.write(json.dumps(text) + "\\n")
    with open(os.environ["TRANSCRIPT_FILE"], "a") as f:
        f.write(json.dumps({"type": "user", "uuid": str(uuid.uuid4()), "message": {"role": "user", "content": text},
                            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat()}) + "\\n")
app.send_to_maestro = capture
app.queue_answer = capture  # its delivery: tests/test_answer_queue.py
app.main()
"""


class Web:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="dictee-trace-web-")
        t = Path(self.tmp.name)
        (t / "transcripts").mkdir()
        self.transcript = t / "transcripts" / "session.jsonl"
        self.transcript.write_text("")
        self.sent = t / "sent.jsonl"
        self.corr = t / "files" / "dictee-corrections.json"
        self.corr.parent.mkdir()
        self.corr.write_text(json.dumps(LIST, ensure_ascii=False))
        self.stt = ThreadingHTTPServer(("127.0.0.1", 0), FakeStt)
        threading.Thread(target=self.stt.serve_forever, daemon=True).start()
        sys.path.insert(0, str(ROOT / "tests"))
        from test_layout import free_port
        self.port = free_port()
        env = dict(os.environ, MAESTRO_MODULES=os.environ.get("MAESTRO_TEST_MODULES", "presence,voice"), DISPATCH_CODE=str(ROOT / "dispatch"), DISPATCH_HOME=str(t / "dispatch"),
                   MAESTRO_TRANSCRIPTS=str(t / "transcripts"), MAESTRO_WEB_BIND="127.0.0.1",
                   MAESTRO_WEB_PORT=str(self.port), MAESTRO_WEB_HOSTS=f"127.0.0.1:{self.port}",
                   MAESTRO_LAYOUT_FILE=str(t / "web" / "layout.json"), MAESTRO_RESET_STATE=str(t / "web" / "reset.json"),
                   MAESTRO_PRESENCE_FILE=str(t / "web" / "presence.json"), MAESTRO_LIEUX_FILE=str(t / "lieux.json"),
                   MAESTRO_TAILSCALE_STATUS=str(t / "ts.json"), TMUX_TMPDIR=str(t), WEB_DIR=str(ROOT / "web"),
                   MAESTRO_STT_URL=f"http://127.0.0.1:{self.stt.server_address[1]}",
                   MAESTRO_OPEN_LOOPS=str(t / "open-loops.json"),
                   MAESTRO_DICTEE_CORRECTIONS=str(self.corr), SENT_FILE=str(self.sent), TRANSCRIPT_FILE=str(self.transcript))
        self.proc = subprocess.Popen([str(VENV_PY), "-c", HARNESS], env=env, cwd=str(ROOT / "web"),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.base = f"http://127.0.0.1:{self.port}"
        if wait_desk(self.base, on_refused=lambda: (self.close(), self.proc.kill(), self.proc.wait())):
            return
        self.close()
        self.proc.kill()  # never left running when its start fails
        self.proc.wait()
        raise RuntimeError("app.py ne répond pas")

    def call(self, path, body=None, raw=None):
        h = {"Content-Type": "application/octet-stream" if raw else "application/json", "X-Maestro": "1"}
        data = raw if raw is not None else None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def sent_texts(self):
        try:
            return [json.loads(x) for x in self.sent.read_text().splitlines()]
        except OSError:
            return []

    def chat_users(self):
        return [it["text"] for it in self.call("/api/state")[1]["chat"] if it.get("k") == "user"]

    def close(self):
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.stt.shutdown()
        self.stt.server_close()
        self.tmp.cleanup()


NOTE = "[corrections : « cloud code » → « Claude Code » ; « bata » → « beta » ; « home lab » → « homelab »]"


@unittest.skipUnless(VENV_PY.exists(), "venv de dispatch absent")
class Api(unittest.TestCase):
    def setUp(self):
        self.w = Web()

    def tearDown(self):
        self.w.close()

    def test_chaine(self):
        w = self.w
        code, d = w.call("/api/m/voice/dictate", raw=b"\0\0" * 1600)
        self.assertEqual(code, 200, d)
        self.assertEqual(d["text"], "Claude Code, et beta sur le homelab")
        self.assertEqual(d["fixes"], [{"de": "cloud code", "vers": "Claude Code"}, {"de": "bata", "vers": "beta"},
                                      {"de": "home lab", "vers": "homelab"}])
        self.assertEqual(w.call("/api/send", {"text": d["message"], "fixes": d["fixes"]})[0], 200)
        # Retouched: "beta" is no longer there -> not cited
        self.assertEqual(w.call("/api/send", {"text": "[voice] Claude Code, et Bata sur le homelab", "fixes": d["fixes"]})[0], 200)
        self.assertEqual(w.call("/api/send", {"text": "[voice] sans correction", "fixes": []})[0], 200)
        self.assertEqual(w.call("/api/send", {"text": "tapé : Claude Code", "fixes": d["fixes"]})[0], 200)  # not a dictation
        self.assertEqual(w.sent_texts(), [
            f"[voice] Claude Code, et beta sur le homelab\n\n{NOTE}",
            "[voice] Claude Code, et Bata sur le homelab\n\n[corrections : « cloud code » → « Claude Code » ; « home lab » → « homelab »]",
            "[voice] sans correction", "tapé : Claude Code"])
        self.assertEqual(w.chat_users(), ["[voice] Claude Code, et beta sur le homelab",
                                          "[voice] Claude Code, et Bata sur le homelab",
                                          "[voice] sans correction", "tapé : Claude Code"])
        # The message as sent is recognized as arrived (catch-up of an uncertain send)
        self.assertTrue(w.call("/api/send/check", {"text": d["message"], "age": 30})[1]["seen"])
        mem = w.call("/api/memory")[1]["dictee"]["entries"]
        self.assertEqual([e["faux"] for e in mem], [None, 1, None])

    def test_retouches_apprises(self):
        """Lot 3: {said} among the fixes -> the Director's retouches are counted, added at the 2nd message;
        an undone correction of the list -> "faux". Lot 4: /api/memory gives vu (real uses) and auto."""
        w = self.w
        fix = [{"de": "bata", "vers": "beta"}]
        for i, said in enumerate(("relance Maïstro et beta", "Maïstro relance beta")):
            sent = said.replace("Maïstro", "Maestro")
            self.assertEqual(w.call("/api/send", {"text": "[voice] " + sent, "fixes": fix + [{"said": said}]})[0], 200)
        self.assertEqual(w.sent_texts()[0], "[voice] relance Maestro et beta\n\n[corrections : « bata » → « beta »]")  # {said} never quoted
        mem = w.call("/api/memory")[1]["dictee"]["entries"]
        learnt = [e for e in mem if e["vers"] == "Maestro"]
        self.assertEqual([(e["de"], e["auto"]) for e in learnt], [(["Maïstro"], True)])
        self.assertEqual({e["vers"]: e["auto"] for e in mem}["Claude Code"], False)
        # Undone correction: "beta" put back to "bata" -> faux + 1 on that entry, nothing learnt from it
        w.call("/api/send", {"text": "[voice] la bata est prête", "fixes": fix + [{"said": "la beta est prête"}]})
        mem = w.call("/api/memory")[1]["dictee"]["entries"]
        self.assertEqual({e["vers"]: e["faux"] for e in mem}["beta"], 2)
        self.assertNotIn("bata", [e["vers"] for e in mem])
        # vu = real uses, counted at each dictation
        w.call("/api/m/voice/dictate", raw=b"\0\0" * 1600)
        mem = w.call("/api/memory")[1]["dictee"]["entries"]
        self.assertEqual({e["vers"]: e["vu"] for e in mem}, {"Claude Code": 1, "beta": 1, "homelab": 1, "Maestro": 0})

    def test_lieu_et_note_masques(self):
        code = ("import sys,os; sys.path.insert(0, os.environ['WEB_DIR']); import app; "
                "print(repr(app.unpaste('[voice] salut\\n\\n[corrections : « a » → « b »]\\n\\n(depuis : PC studio)'))); "
                "print(app.same_message('[voice] salut\\n\\n[corrections : « a » → « b »]', '[voice] salut'))")
        with tempfile.TemporaryDirectory(prefix="dictee-aff-") as t:
            env = dict(os.environ, DISPATCH_CODE=str(ROOT / "dispatch"), DISPATCH_HOME=t, WEB_DIR=str(ROOT / "web"),
                       MAESTRO_TRANSCRIPTS=t, MAESTRO_PRESENCE_FILE=f"{t}/p.json", MAESTRO_DICTEE_CORRECTIONS=f"{t}/c.json")
            out = subprocess.run([str(VENV_PY), "-c", code], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.split("\n")[:2], ["'[voice] salut'", "True"], out.stderr)


@unittest.skipUnless(CHROMIUM and VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Navigateur(unittest.TestCase):
    """Real app.js: the pop-up (filled as after /api/m/voice/dictate) passes the corrections on send."""

    def setUp(self):
        from test_layout import Cdp  # noqa: F401  (path added by Web)
        self.w = Web()
        self.prof = tempfile.TemporaryDirectory(prefix="dictee-trace-cdp-")
        self.b = Cdp(self.prof.name)
        self.b.screen(1400, 900, False)
        self.b.goto(self.w.base + "/")
        self.b.wait("document.getElementById('net-led').className.includes('led-t')")
        self.b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def wait_sent(self, n):
        for _ in range(100):
            if len(self.w.sent_texts()) >= n:
                return self.w.sent_texts()
            time.sleep(0.1)
        self.fail(f"envoi non reçu ({self.w.sent_texts()})")

    def test_valider_editer_onglet(self):
        b = self.b
        fixes = json.dumps([{"de": "cloud code", "vers": "Claude Code"}, {"de": "bata", "vers": "beta"}])
        # Validate: typed text + dictation, corrections cited
        b.js("msgEl.value = 'tapé'; dpOpen(); "
             f"dpFill('Claude Code et beta', '[voice] ', {fixes}); dpValidate()")
        sent = self.wait_sent(1)
        self.assertEqual(sent[0], "[voice] tapé Claude Code et beta\n\n"
                                  "[corrections : « cloud code » → « Claude Code » ; « bata » → « beta »]")
        # Edit, then the Director removes "beta": only the still-visible correction goes out
        b.wait("!sending")
        b.js(f"dpOpen(); dpFill('Claude Code et beta', '[voice] ', {fixes}); dpEdit(); "
             "msgEl.value = msgEl.value.replace('beta', 'Bata'); document.getElementById('send').click()")
        sent = self.wait_sent(2)
        self.assertEqual(sent[1], "[voice] Claude Code et Bata\n\n[corrections : « cloud code » → « Claude Code »]")
        # Message typed afterwards: nothing from the previous dictation
        b.wait("!sending")
        b.js("msgEl.value = 'Claude Code encore'; document.getElementById('send').click()")
        self.assertEqual(self.wait_sent(3)[2], "Claude Code encore")
        # Conversation: the note is never displayed
        for _ in range(50):
            html = b.js("document.getElementById('chat') ? document.getElementById('chat').innerText : document.body.innerText")
            if "Claude Code et Bata" in html:
                break
            time.sleep(0.2)
        self.assertIn("Claude Code et Bata", html)
        self.assertNotIn("[corrections", html)
        # Dictation tab: "faux" displayed
        out = b.js("dicteeHtml({path: '~/x.json', entries: [{i: 0, de: ['bata'], vers: 'beta', vu: 4, uses: 4, faux: 2, ok: true}, "
                   "{i: 1, de: ['a'], vers: 'b', vu: 0, uses: 0, faux: null, auto: true, ok: true}]})")
        self.assertIn("dont 2 à tort", out)
        self.assertIn("<b>4</b>×", out)  # vu = real uses
        self.assertEqual(out.count("dic-faux"), 1)
        self.assertEqual(out.count('class="dic-auto"'), 1)  # "auto" badge on the learnt entry only
        self.assertNotIn("dic-vu", out)
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
