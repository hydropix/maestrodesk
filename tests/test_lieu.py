"""Where the Director writes from (web/lieu.py, /api/state, /api/send, /api/presence, app.js).
- Locator: Tailscale / Cloudflare / device classification, learned IPs, correlation, mention, files (no dependency).
- API: app.py on a test port (dispatch venv), send to Maestro replaced by a capture.
- Browser: desk in headless Chromium (CDP), requests seen as coming from Cloudflare.
Fake data and temporary folders only. Run: python3 -m unittest discover tests
"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("MAESTRO_CF_PROXY", "172.30.0.0/24")  # tunnel bridge of the fixtures (no default since lot 1)
spec = importlib.util.spec_from_file_location("lieu_under_test", ROOT / "modules" / "presence" / "lieu.py")
lieu = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lieu)
sys.path.insert(0, str(ROOT / "tests"))
from test_layout import CHROMIUM, VENV_PY  # noqa: E402  (source commune, mode rapide)
from desk_src import desk_js  # noqa: E402
from wait_desk import wait_desk  # noqa: E402  (401/403: isolation absente)

CONF = {"homelab": "maison", "ips": {"83.0.0.7": "studio", "2a02:aaaa::/32": "studio"},
        "machines": {"pc-maison": "maison", "pc-studio": "studio", "gpu": "studio"},
        "labels": {"pc-maison": "PC maison", "pc-studio": "PC studio", "gpu": "PC 4090"}}
MACHINES = {"pc-maison": {"place": "Maison"}, "pc-studio": {"place": "Work"}, "gpu": {"place": "Atelier GPU"},
            "portable": {"place": None}}


def peer(name, ip, os_="windows", cur=""):
    return {"HostName": name.upper(), "DNSName": f"{name}.tail0000.ts.net.", "TailscaleIPs": [ip, "fd7a::1"],
            "OS": os_, "CurAddr": cur}


TS = {"Self": {"HostName": "homelab", "Addrs": ["81.0.0.20:1444", "192.168.1.149:41641", "172.30.0.1:41641"]},
      "Peer": {"a": peer("pc-maison", "100.88.0.1", cur="192.168.1.50:41641"),
               "b": peer("pc-studio", "100.72.0.1", cur="82.0.0.99:1372"),
               "c": peer("gpu", "100.96.0.1", cur="82.0.0.99:41641"),
               "d": peer("tel-s22", "100.122.0.1", os_="android", cur="192.168.1.60:41641"),
               "e": peer("portable", "100.70.0.1", cur="")}}
PC_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/140.0 Safari/537.36"
PHONE_UA = "Mozilla/5.0 (Linux; Android 14; SM-S901B) AppleWebKit/537.36 Chrome/140.0 Mobile Safari/537.36"


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


class LocatorCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="lieu-test-")
        t = Path(self.tmp.name)
        (t / "lieux.json").write_text(json.dumps(CONF))
        self.paths = [t / "web" / "presence.json", t / "files" / "presence.json"]
        self.ts = json.loads(json.dumps(TS))
        self.clock = Clock()
        self.loc = self.make()

    def make(self):
        return lieu.Locator(self.paths, Path(self.tmp.name) / "lieux.json", machines=lambda: MACHINES,
                            ts_status=lambda: self.ts, clock=self.clock)

    def tearDown(self):
        self.tmp.cleanup()

    def cf(self, ip, ua=PC_UA):
        return self.loc.classify("172.30.0.2", {"CF-Connecting-IP": ip, "User-Agent": ua})


class TestLocator(LocatorCase):
    def test_question_without_activity_learns_nothing(self):
        self.loc.observe("100.72.0.1", {"User-Agent": PC_UA})  # PC of a known place, just active
        ask = ("172.30.0.2", {"CF-Connecting-IP": "82.0.0.200", "User-Agent": PC_UA})
        self.assertEqual(self.loc.classify(*ask, learn=False)["lieu"], "exterieur")
        self.assertEqual(self.loc.classify(*ask)["lieu"], "studio")

    def test_tailscale_machine_fixe(self):
        w = self.loc.classify("100.72.0.1", {"User-Agent": PC_UA})
        self.assertEqual(w, {"via": "tailscale", "lieu": "studio", "machine": "pc-studio", "appareil": "pc"})
        self.assertEqual(self.loc.classify("100.88.0.1", {"User-Agent": PC_UA})["lieu"], "maison")
        self.assertEqual(self.loc.classify("100.96.0.1", {})["lieu"], "studio")

    def test_tailscale_telephone_selon_son_adresse(self):
        w = self.loc.classify("100.122.0.1", {"User-Agent": PHONE_UA})
        self.assertEqual((w["appareil"], w["lieu"], w["machine"]), ("telephone", "maison", "tel-s22"))  # homelab network
        self.ts["Peer"]["d"]["CurAddr"] = "82.0.0.99:5555"  # studio public IP (learned)
        self.loc._ts = (0, {})
        self.assertEqual(self.loc.classify("100.122.0.1", {})["lieu"], "studio")
        self.ts["Peer"]["d"]["CurAddr"] = "84.0.0.200:5555"  # 4G
        self.loc._ts = (0, {})
        self.assertEqual(self.loc.classify("100.122.0.1", {})["lieu"], "exterieur")
        self.ts["Peer"]["d"]["CurAddr"] = ""  # relais DERP
        self.loc._ts = (0, {})
        self.assertEqual(self.loc.classify("100.122.0.1", {})["lieu"], "exterieur")

    def test_machine_sans_lieu_fixe(self):
        self.assertEqual(self.loc.classify("100.70.0.1", {"User-Agent": PC_UA})["lieu"], "exterieur")

    def test_requetes_non_classees(self):
        self.assertIsNone(self.loc.classify("127.0.0.1", {}))
        self.assertIsNone(self.loc.classify("100.64.0.9", {}))  # homelab itself (maestro-events)
        self.assertIsNone(self.loc.classify("172.30.0.2", {}))  # Cloudflare without CF-Connecting-IP
        self.assertIsNone(self.loc.classify("84.0.0.1", {"CF-Connecting-IP": "81.0.0.20"}))  # not the tunnel

    def test_cloudflare(self):
        self.loc.tailnet()  # learns the IP of the homelab and that of the studio
        self.assertEqual(self.cf("81.0.0.20")["lieu"], "maison")
        self.assertEqual(self.cf("82.0.0.99")["lieu"], "studio")
        self.assertEqual(self.cf("83.0.0.7")["lieu"], "studio")  # table fixe
        self.assertEqual(self.cf("2a02:aaaa:5::1")["lieu"], "studio")  # CIDR network
        w = self.cf("84.0.0.33", PHONE_UA)
        self.assertEqual((w["lieu"], w["appareil"], w["via"], w["ip"]), ("exterieur", "telephone", "cloudflare", "84.0.0.33"))

    def test_ip_qui_change(self):
        self.loc.tailnet()
        self.ts["Peer"]["b"]["CurAddr"] = "82.0.0.150:1372"  # new studio IP
        self.ts["Peer"]["c"]["CurAddr"] = "82.0.0.150:41641"
        self.clock.t += 61
        self.loc.tailnet()
        self.assertEqual(self.cf("82.0.0.150")["lieu"], "studio")
        self.clock.t += 31 * 86400  # the old one is no longer seen: forgotten
        self.ts = {}
        self.assertEqual(self.cf("82.0.0.99")["lieu"], "exterieur")

    def test_ipv6_par_prefixe_64(self):
        self.ts["Peer"]["b"]["CurAddr"] = "[2a01:e0a:1:2::77]:41641"
        self.loc.tailnet()
        self.assertEqual(self.cf("2a01:e0a:1:2:abcd::9")["lieu"], "studio")
        self.assertEqual(self.cf("2a01:e0a:1:3::9")["lieu"], "exterieur")

    def test_correlation(self):
        self.loc.observe("100.88.0.1", {"User-Agent": PC_UA})  # PC maison actif par Tailscale
        self.clock.t += 120
        self.assertEqual(self.cf("2a01:e0a:99:1::5")["lieu"], "maison")  # unknown IPv6, same place
        self.assertIn("2a01:e0a:99:1::/64", self.loc.state["learned"])
        # phone or window too old: nothing learned
        self.assertEqual(self.cf("84.0.0.44", PHONE_UA)["lieu"], "exterieur")
        self.clock.t += 400
        self.assertEqual(self.cf("84.0.0.45")["lieu"], "exterieur")
        self.assertNotIn("84.0.0.45", self.loc.state["learned"])

    def test_observe_actif_seulement(self):
        self.assertIsNone(self.loc.observe("100.72.0.1", {}, active=False))
        self.assertIsNone(self.loc.current())
        self.loc.observe("100.72.0.1", {"User-Agent": PC_UA})
        self.clock.t += 30
        cur = self.loc.current()
        self.assertEqual((cur["lieu"], cur["machine"], cur["appareil"], cur["age"]), ("studio", "pc-studio", "pc", 30))

    def test_mention(self):
        w = self.loc.observe("100.72.0.1", {"User-Agent": PC_UA})
        self.assertEqual(self.loc.mention(w), "(depuis : PC studio)")
        self.clock.t += 600
        self.assertEqual(self.loc.mention(w), "")  # same place, less than an hour
        self.clock.t += 3600
        self.assertEqual(self.loc.mention(w), "(depuis : PC studio)")  # once per hour
        self.assertEqual(self.loc.mention(self.loc.classify("100.96.0.1", {})), "(depuis : PC 4090, studio)")
        self.assertEqual(self.loc.mention(self.cf("84.0.0.1", PHONE_UA)), "(depuis : téléphone, extérieur)")
        self.loc.tailnet()
        self.assertEqual(self.loc.mention(self.cf("81.0.0.20")), "(depuis : PC, maison)")
        self.loc.unmention()
        self.assertEqual(self.loc.mention(self.cf("81.0.0.20")), "(depuis : PC, maison)")

    def test_etat_garde_et_repli(self):
        self.loc.observe("100.72.0.1", {"User-Agent": PC_UA})
        self.loc.mention(self.loc.classify("100.72.0.1", {}))
        self.assertTrue(self.paths[0].exists())
        again = self.make()
        self.assertEqual(again.current()["lieu"], "studio")
        self.assertEqual(again.mention(again.classify("100.72.0.1", {})), "")  # mention kept
        # main not writable -> fallback; reads the most recent
        self.paths[0].unlink()
        self.paths[0].parent.chmod(0o500)
        try:
            loc = self.make()
            self.clock.t += 100
            loc.observe("100.88.0.1", {"User-Agent": PC_UA})
            self.clock.t += lieu.MOVE_MINUTES * 60  # still there after the delay: the move is believed
            loc.observe("100.88.0.1", {"User-Agent": PC_UA})
            self.assertTrue(self.paths[1].exists())
            self.assertEqual(self.make().current()["lieu"], "maison")
        finally:
            self.paths[0].parent.chmod(0o700)

    def test_tailscale_absent(self):
        def boom():
            raise OSError("tailscale introuvable")
        self.loc.ts_status = boom
        self.assertIsNone(self.loc.classify("100.72.0.1", {}))
        self.assertEqual(self.cf("83.0.0.7")["lieu"], "studio")


class TestMove(LocatorCase):
    """Move from a known place to the other: believed after `presence_move_minutes` (15 min), nothing else is delayed."""
    HOME_PC, HOME_CF, STUDIO_CF = ("100.88.0.1", None), ("172.30.0.2", "81.0.0.20"), ("172.30.0.2", "82.0.0.99")

    def setUp(self):
        super().setUp()
        self.loc.tailnet()  # public IPs of both places learned

    def at(self, minutes, who, ua=PC_UA):
        """Active request `minutes` after the start -> place shown."""
        self.clock.t = 1_800_000_000.0 + minutes * 60
        ip, cf = who
        got = self.loc.observe(ip, {"User-Agent": ua, **({"CF-Connecting-IP": cf} if cf else {})})["lieu"]
        self.assertEqual(self.loc.current()["lieu"], got)
        return got

    def test_vpn_through_the_other_place(self):
        """A message from home, then a PC of the home joins the VPN of the studio 6 min later: still home."""
        self.at(-1440, self.STUDIO_CF)  # at the studio the day before
        self.assertEqual(self.at(-60, self.HOME_CF), "studio")  # the way home waits for the delay too
        self.assertEqual(self.at(-30, self.HOME_CF), "maison")
        self.assertEqual(self.at(0, self.HOME_CF), "maison")
        for m in (7, 10, 15, 21):
            self.assertEqual(self.at(m, self.STUDIO_CF), "maison")
        self.assertEqual(self.at(21.5, self.HOME_CF), "maison")  # VPN cut
        self.assertEqual(self.at(23, self.STUDIO_CF), "maison")  # VPN again: the count starts again
        self.assertEqual(self.at(37, self.STUDIO_CF), "maison")

    def test_vpn_kept_longer_than_the_delay_is_not_covered(self):
        self.at(0, self.HOME_CF)
        self.assertEqual([self.at(m, self.STUDIO_CF) for m in (7, 21, 22)], ["maison", "maison", "studio"])

    def test_mention_follows_the_place_believed(self):
        self.at(0, self.HOME_CF)
        where = self.loc.observe("172.30.0.2", {"User-Agent": PC_UA, "CF-Connecting-IP": self.STUDIO_CF[1]})
        self.assertEqual(self.loc.mention(where), "(depuis : PC, maison)")

    def test_first_place_and_outside_at_once(self):
        outside = ("172.30.0.2", "84.0.0.9")
        self.assertEqual(self.at(0, outside, PHONE_UA), "exterieur")
        self.assertEqual(self.at(1, self.STUDIO_CF), "studio")  # first known place
        self.assertEqual(self.at(2, outside, PHONE_UA), "exterieur")
        self.assertEqual(self.at(3, self.STUDIO_CF), "studio")  # back to the same place
        self.at(4, outside, PHONE_UA)
        self.assertEqual(self.at(5, self.HOME_CF), "exterieur")  # the other place, even through outside
        self.assertEqual(self.at(10, outside, PHONE_UA), "exterieur")  # neither confirms nor cancels
        self.assertEqual(self.at(20, self.HOME_CF), "maison")

    def test_silence_starts_the_count_again(self):
        self.at(0, self.HOME_CF)
        self.at(5, self.STUDIO_CF)
        self.assertEqual(self.at(300, self.STUDIO_CF), "maison")
        self.assertEqual(self.at(345, self.STUDIO_CF), "studio")  # seen twice within the hour, 45 min apart

    def test_restart_and_old_file(self):
        self.at(0, self.HOME_CF)
        self.at(5, self.STUDIO_CF)
        self.loc = self.make()
        self.assertEqual(self.at(12, self.STUDIO_CF), "maison")
        self.assertEqual(self.at(20, self.STUDIO_CF), "studio")
        del self.loc.state["place"]  # file written before this delay existed
        self.loc._save(force=True)
        self.loc = self.make()
        self.assertEqual(self.at(21, self.HOME_CF), "studio")

    def test_delay_setting(self):
        self.loc.delay = lambda: 0
        self.at(0, self.HOME_CF)
        self.assertEqual(self.at(1, self.STUDIO_CF), "studio")
        self.assertEqual(lieu.move_delay(), 900)
        os.environ["MAESTRO_PRESENCE_MOVE_MINUTES"] = "5"
        self.addCleanup(os.environ.pop, "MAESTRO_PRESENCE_MOVE_MINUTES", None)
        self.assertEqual(lieu.move_delay(), 300)

    def test_nothing_wrong_learned_meanwhile(self):
        """PC of the studio on Tailscale during the delay, then an unknown address: learned as the studio, not as home."""
        self.at(0, self.HOME_CF)
        self.assertEqual(self.at(5, ("100.72.0.1", None)), "maison")
        self.at(6, ("172.30.0.2", "2a01:e0a:99:1::5"))
        self.assertEqual(self.loc.state["learned"]["2a01:e0a:99:1::/64"]["lieu"], "studio")


@unittest.skipUnless(shutil.which("node"), "node absent")
class TestLastUse(unittest.TestCase):
    """app.js, start of the loop: loading a page is not a use; what the modules read is counted from the loading."""

    def test_loading_is_not_a_use(self):
        src = desk_js()
        loop = src[src.index("let first = true, failures = 0"):src.index("const POLL_TIMEOUT")]
        js = """const on = {}; let now = 1.8e12; Date.now = () => now;
const document = { hidden: false, addEventListener: (ev, fn) => { on[ev] = fn; } }, msgEl = { addEventListener() {} };
""" + loop + """
const out = []; const add = () => out.push([activeHeaders()['X-Maestro-Active'] ?? null, screenIdle()]);
now += 3000; add(); on.pointerdown(); now += 2000; add(); document.hidden = true; add(); document.hidden = false; now += 120000; add();
console.log(JSON.stringify(out));"""
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [[None, 3], ["2.0", 2], [None, 2], [None, 122]])


HARNESS = r"""
import json, os, sys
sys.argv = ["app.py"]
sys.path.insert(0, os.environ["WEB_DIR"])
import app
sent = os.environ["SENT_FILE"]
def capture(text):
    with open(sent, "a") as f:
        f.write(json.dumps(text) + "\n")
app.send_to_maestro = capture
app.main()
"""


class WebServer:
    """app.py on 127.0.0.1:<port>; 127.0.0.0/8 plays the role of the Cloudflare tunnel bridge."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="lieu-web-")
        t = Path(self.tmp.name)
        (t / "transcripts").mkdir()
        (t / "ts.json").write_text(json.dumps(TS))
        (t / "lieux.json").write_text(json.dumps(CONF))
        self.sent = t / "sent.jsonl"
        self.state = t / "web" / "presence.json"
        self.port = _free_port()
        env = dict(os.environ, DISPATCH_CODE=str(ROOT / "dispatch"), DISPATCH_HOME=str(t / "dispatch"),
                   MAESTRO_TRANSCRIPTS=str(t / "transcripts"), MAESTRO_WEB_BIND="127.0.0.1",
                   MAESTRO_WEB_PORT=str(self.port), MAESTRO_WEB_HOSTS=f"127.0.0.1:{self.port}",
                   MAESTRO_LAYOUT_FILE=str(t / "web" / "layout.json"), MAESTRO_RESET_STATE=str(t / "web" / "reset.json"),
                   MAESTRO_PRESENCE_FILE=f"{self.state}:{t / 'files' / 'presence.json'}", MAESTRO_CF_PROXY="127.0.0.0/8",
                   MAESTRO_TAILSCALE_STATUS=str(t / "ts.json"), MAESTRO_LIEUX_FILE=str(t / "lieux.json"), TMUX_TMPDIR=str(t), WEB_DIR=str(ROOT / "web"),
                   SENT_FILE=str(self.sent), MAESTRO_MODULES="presence")
        self.proc = subprocess.Popen([str(VENV_PY), "-c", HARNESS], env=env, cwd=str(ROOT / "web"),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.base = f"http://127.0.0.1:{self.port}"
        if wait_desk(self.base, on_refused=lambda: (self.close(), self.proc.kill(), self.proc.wait())):
            return
        self.close()
        self.proc.kill()  # never left running when its start fails
        self.proc.wait()
        raise RuntimeError("app.py ne répond pas")

    def call(self, path, body=None, headers=None):
        h = {"Content-Type": "application/json", "X-Maestro": "1", **(headers or {})}
        req = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(), headers=h)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def sent_texts(self):
        try:
            return [json.loads(x) for x in self.sent.read_text().splitlines()]
        except OSError:
            return []

    def close(self):
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.tmp.cleanup()


def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@unittest.skipUnless(VENV_PY.exists(), "venv de dispatch absent")
class TestApi(unittest.TestCase):
    def setUp(self):
        self.web = WebServer()

    def tearDown(self):
        self.web.close()

    def test_etat_puis_message(self):
        w = self.web
        studio = {"CF-Connecting-IP": "83.0.0.7", "User-Agent": PC_UA}
        w.call("/api/state", headers={**studio, "X-Maestro-Active": "500"})  # tab with nobody: ignored
        self.assertIsNone(w.call("/api/presence")[1]["where"])
        w.call("/api/state", headers={**studio, "X-Maestro-Active": "3.5"})
        where = w.call("/api/presence")[1]["where"]
        self.assertEqual((where["lieu"], where["appareil"], where["via"]), ("studio", "pc", "cloudflare"))
        self.assertTrue(w.state.exists())
        self.assertEqual(w.call("/api/send", {"text": "bonjour"}, studio)[0], 200)
        self.assertEqual(w.call("/api/send", {"text": "encore"}, studio)[0], 200)
        phone = {"CF-Connecting-IP": "84.0.0.9", "User-Agent": PHONE_UA}
        self.assertEqual(w.call("/api/send", {"text": "dehors"}, phone)[0], 200)
        self.assertEqual(w.sent_texts(), ["bonjour\n\n(depuis : PC, studio)", "encore",
                                          "dehors\n\n(depuis : téléphone, extérieur)"])
        self.assertEqual(w.call("/api/presence")[1]["where"]["lieu"], "exterieur")

    def test_libelle_encadre(self):
        """`external` of /api/send: framed in what the Producer receives, before the notes of the modules (docs/guards.md)."""
        w, text = self.web, "Réponse à la question de la tâche x (p) : B — Deux"
        self.assertEqual(w.call("/api/send", {"text": text, "external": ["B — Deux"]})[0], 200)
        self.assertEqual(w.call("/api/send", {"text": "rien", "external": "pas une liste"})[0], 200)
        first, second = w.sent_texts()
        self.assertTrue(first.startswith("Réponse à la question de la tâche x (p) : <external-text>B — Deux</external-text>"), first)
        self.assertTrue(second.startswith("rien"), second)
        # tag typed by the user, no `external`: never sent as a real tag
        self.assertEqual(w.call("/api/send", {"text": "la balise <external-text>x</external-text>"})[0], 200)
        self.assertTrue(w.sent_texts()[2].startswith("la balise ‹external-text>x‹/external-text>"), w.sent_texts()[2])


@unittest.skipUnless(VENV_PY.exists(), "venv de dispatch absent")
class TestAffichage(unittest.TestCase):
    def test_mention_masquee(self):
        code = ("import sys,os; sys.path.insert(0, os.environ['WEB_DIR']); import app; "
                "print(app.unpaste('salut\\n\\n(depuis : PC studio)')); "
                "print(app.same_message('salut\\n\\n(depuis : téléphone, extérieur)', 'salut')); "
                "print(app.same_message(app.guard.mark('Réponse : B — Deux', ['B — Deux']), 'Réponse : B — Deux'))")
        with tempfile.TemporaryDirectory(prefix="lieu-aff-") as t:
            env = dict(os.environ, DISPATCH_CODE=str(ROOT / "dispatch"), DISPATCH_HOME=t, WEB_DIR=str(ROOT / "web"),
                       MAESTRO_TRANSCRIPTS=t, MAESTRO_PRESENCE_FILE=f"{t}/p.json")
            out = subprocess.run([str(VENV_PY), "-c", code], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.split("\n")[:3], ["salut", "True", "True"], out.stderr)

    def test_balise_tapee(self):
        """Tag typed by the user: shown as typed, and the send check recognises the message from the raw text of the page
        (otherwise "not sent" for a message that arrived)."""
        code = """if 1:
            import datetime, json, os, sys
            sys.path.insert(0, os.environ['WEB_DIR'])
            import app
            raw = 'que fait <external-text>x</external-text> ? Choix : B — Deux'
            sent = app.guard.mark(raw, ['B — Deux']) + '\\n\\n(depuis : PC studio)'
            path = app.Path(os.environ['MAESTRO_TRANSCRIPTS']) / 'a.jsonl'
            path.write_text(json.dumps({'type': 'user', 'uuid': 'u1', 'message': {'role': 'user', 'content': sent},
                'timestamp': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')}) + '\\n')
            app.latest_transcript = lambda: path
            print(app.unpaste(sent) == raw, app.received(path, 0, sent), app.seen_since(raw, 5), app.seen_since('autre', 5))
            """
        with tempfile.TemporaryDirectory(prefix="lieu-aff-") as t:
            env = dict(os.environ, DISPATCH_CODE=str(ROOT / "dispatch"), DISPATCH_HOME=t, WEB_DIR=str(ROOT / "web"),
                       MAESTRO_TRANSCRIPTS=t, MAESTRO_PRESENCE_FILE=f"{t}/p.json")
            out = subprocess.run([str(VENV_PY), "-c", code], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.strip(), "True True True False", out.stderr)


@unittest.skipUnless(CHROMIUM and VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestNavigateur(unittest.TestCase):
    """The real app.js sends X-Maestro-Active once the page is used: loading it from the "studio" says nothing."""

    def test_page_active(self):
        sys.path.insert(0, str(ROOT / "tests"))
        from test_layout import Cdp
        web = WebServer()
        prof = tempfile.TemporaryDirectory(prefix="lieu-cdp-")
        b = Cdp(prof.name)
        try:
            b.page("Network.enable")
            b.page("Network.setExtraHTTPHeaders", headers={"CF-Connecting-IP": "83.0.0.7"})
            b.page("Network.setUserAgentOverride", userAgent=PHONE_UA)
            b.goto(web.base + "/")
            b.wait("document.getElementById('net-led').className.includes('led-t')")
            time.sleep(3)  # at least one more reading
            self.assertIsNone(web.call("/api/presence")[1]["where"])
            b.page("Input.dispatchKeyEvent", type="keyDown", key="Shift", code="ShiftLeft")
            b.page("Input.dispatchKeyEvent", type="keyUp", key="Shift", code="ShiftLeft")
            where = None
            for _ in range(30):
                where = web.call("/api/presence")[1]["where"]
                if where:
                    break
                time.sleep(0.3)
            self.assertIsNotNone(where)
            self.assertEqual((where["lieu"], where["appareil"]), ("studio", "telephone"))
        finally:
            b.close()
            prof.cleanup()
            web.close()


if __name__ == "__main__":
    unittest.main()
