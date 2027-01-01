"""Module `power` (modules/power/README.md): "Shut down" on the cards of the Windows PCs. Pure part anywhere; server and
Chromium parts on Linux with a fake `ssh` first in the PATH: no command ever leaves for a real PC.
Screenshots: MAESTRO_SHOTS=<folder>. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_power_module"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import base64
import importlib.util
import json
import re
import socket
import stat
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("power_web", ROOT / "modules" / "power" / "web.py")
power = importlib.util.module_from_spec(spec)
spec.loader.exec_module(power)

try:
    import fcntl  # noqa: F401
    import test_layout as tl
    from pc_cards import own_cards  # noqa: E402
    from test_cartes_pc import task
except ImportError:  # Windows: pure part only
    tl = None

SHOTS = os.environ.get("MAESTRO_SHOTS")
PC = {"host": "pc-a", "shell": "cmd"}

# `-G` leads to the test's own port ("PC" that answers), or to a closed one once `off` exists. `mode` = what the PC does.
FAKE_SSH = """#!/bin/sh
D="$FAKE_DIR"
if [ "$1" = "-G" ]; then
  echo "hostname 127.0.0.1"; if [ -e "$D/off" ]; then echo "port 1"; else echo "port $(cat "$D/port")"; fi; exit 0
fi
for last; do :; done
printf '%s\\n' "$last" >> "$D/log"
case "$last" in
  *shutdown.exe*)
    case "$(cat "$D/mode")" in
      net) echo "ssh: connect to host pc-a port 22: Connection timed out"; exit 255;;
      locked) echo MAESTRO_POWER_SENT; echo "Un autre utilisateur est connecte.(1191)"; exit 167;;
      blocked) echo MAESTRO_POWER_SENT; exit 0;;
      cut) echo MAESTRO_POWER_SENT; : > "$D/off"; exit 255;;
      *) echo MAESTRO_POWER_SENT; : > "$D/off"; exit 0;;
    esac;;
  *EncodedCommand*) echo "APP=notepad.exe"; echo "APP=notepad.exe"; exit 0;;
esac
exit 99
"""


class Pure(unittest.TestCase):
    def test_eligible(self):
        for m in (PC, {"host": "x", "shell": "powershell"}, {**PC, "transport": "ssh"}, {**PC, "power_off": True}):
            self.assertTrue(power.eligible(m), m)
        for m in (None, {}, "pc", {"shell": "cmd"}, {"host": "x"}, {"host": "x", "shell": "posix"}, {"host": "x", "shell": "local"},
                  {"host": "local", "shell": "cmd"}, {**PC, "transport": "local"}, {**PC, "power_off": False},
                  {**PC, "power_off": "false"}, {**PC, "power_off": 0}, {**PC, "power_off": None}):
            self.assertFalse(power.eligible(m), m)

    def test_the_host_by_its_address(self):
        self.assertTrue(power.own_address("127.0.0.1"))
        self.assertTrue(power.own_address("localhost"))
        self.assertIs(power.own_address("192.0.2.1"), False)
        self.assertIsNone(power.own_address("no-such-host.invalid"))

    def test_never_forced_nor_delayed_by_windows(self):
        for shell in ("cmd", "powershell"):
            line = power.shutdown_line(shell)
            args = re.search(r"shutdown\.exe\"? ([^;&]*)", line).group(1).split()
            self.assertEqual(args, ["/s", "/t", "0"], line)  # /t above 0 implies /f; no /f, /r, /h, /hybrid
        script = base64.b64decode(power.blockers_line(90).split()[-1]).decode("utf-16-le")
        self.assertIn("AddSeconds(-90)", script)
        self.assertNotIn("shutdown", script.lower())

    def test_windows_code(self):
        self.assertEqual(power.windows_code(0, ""), 0)
        self.assertEqual(power.windows_code(255, "(1191)"), 255)
        self.assertEqual(power.windows_code(1191 & 255, "Texte.(1191)"), 1191)
        for k in (1115, 1190, 1191, 1271, 5):
            self.assertEqual(power.windows_code(k & 255, ""), k)
        self.assertEqual(power.windows_code(42, "(7)"), 42)

    def test_texts_and_manifest(self):
        fr = json.loads((ROOT / "i18n/fr.json").read_text(encoding="utf-8"))  # en.json has the same keys: test_i18n_catalogues
        js = (ROOT / "modules/power/static/power.js").read_text(encoding="utf-8")
        ended = re.findall(r"'(\w+)'", re.search(r"ENDED = \[(.*?)\]", js)[1])
        said = {*power.LIVE, "off", "still_on", *ended} - {"given_up"}  # keys built from the state of the shutdown
        more = {s + "_more" for s in {*ended, "off"} - {"given_up"}}
        self.assertEqual([k for k in sorted(said | more | {"why_" + w for w in power.REFUSED.values()}) if "ui.power_" + k not in fr], [])
        self.assertEqual(fr["ui.power_title"], "Éteindre {0}\u00a0?")  # no line break before the sign
        self.assertFalse(json.loads((ROOT / "modules/power/module.json").read_text(encoding="utf-8"))["default_enabled"])

    def test_no_tool_for_the_agents(self):
        for p in [*(ROOT / "dispatch").glob("*.py"), *(ROOT / "prompts").rglob("*.md")]:
            self.assertNotIn("/api/m/power", p.read_text(encoding="utf-8"), p.name)


class Desk:
    """app.py with the module, a fake PC and a fake ssh."""

    def __init__(self, mode="ok", local="1", modules="power", **env):
        self.dir = tempfile.TemporaryDirectory(prefix="power-ssh-")
        d = self.d = Path(self.dir.name)
        (d / "ssh").write_text(FAKE_SSH)
        (d / "ssh").chmod(0o755)
        self.pc = socket.create_server(("127.0.0.1", 0), backlog=64)
        (d / "port").write_text(str(self.pc.getsockname()[1]))
        (d / "mode").write_text(mode)
        e = {"MAESTRO_MODULES": modules, "FAKE_DIR": str(d), "PATH": str(d) + os.pathsep + os.environ.get("PATH", ""),
             "MAESTRO_POWER_EVERY": "0.1", **{"MAESTRO_POWER_" + k: str(v) for k, v in env.items()}}
        if local:
            e["MAESTRO_POWER_TEST_LOCAL"] = local
        self.w = tl.WebServer(extra_env=e)
        self.home = Path(self.w.tmp.name) / "dispatch"
        self.home.mkdir(exist_ok=True)
        self.config()
        self.metrics()
        self.journal = self.home / "files" / "modules" / "power" / "power.jsonl"
        self.page = {"Origin": self.w.base, "Sec-Fetch-Site": "same-origin"}

    def config(self, **pc):
        (self.home / "config.json").write_text(json.dumps({"screen_urls": {n: "https://screen.example.com/" + n for n in ("pc-a", "pc-off")}, "projects": {"alpha": {"machine": "pc-a", "path": "C:\\alpha"}}, "machines": {
            "pc-a": {**PC, "place": "Bureau", **pc}, "pc-off": {"host": "pc-off", "shell": "cmd", "place": "Atelier"},
            "pc-out": {**PC, "place": "Exclu", "power_off": False}, "linux": {"host": "linux", "shell": "posix", "place": "Linux"},
            "hote": {"host": "local", "shell": "posix", "transport": "local", "place": "Serveur"}}}), encoding="utf-8")

    def metrics(self, shift=0, off=("pc-off",)):
        g = 2 ** 30
        (self.home / "metrics.json").write_text(json.dumps({"machines": {n: {
            "at": time.time() + shift - (9000 if n in off else 5), "cpu": 12, "hist": [], "ram": {"used": 8 * g, "total": 32 * g},
            "disks": [{"id": "C:", "size": 1000 * g, "free": 500 * g}], **({"offline": True} if n in off else {})}
            for n in ("pc-a", "pc-off", "pc-out", "linux", "hote")}}), encoding="utf-8")

    def post(self, what, body, headers=None):
        return self.w.call("/api/m/power/" + what, body, headers=self.page if headers is None else headers)

    def op(self, machine="pc-a"):
        return self.w.call("/api/m/power/status?machine=" + machine)[1]["op"]

    def until(self, state, secs=15):
        end = time.time() + secs
        while time.time() < end:
            op = self.op()
            if op and op["state"] == state:
                return op
            time.sleep(0.05)
        raise AssertionError(f"{state} attendu, lu : {self.op()}")

    def log(self):
        p = self.d / "log"
        return p.read_text() if p.exists() else ""

    def events(self):
        return [json.loads(x) for x in self.journal.read_text(encoding="utf-8").splitlines()] if self.journal.exists() else []

    def close(self):
        self.w.close()
        self.pc.close()
        self.dir.cleanup()


@unittest.skipUnless(tl and tl.VENV_PY.exists(), "Linux et venv de dispatch requis")
class Server(unittest.TestCase):
    def desk(self, *a, **k):
        d = Desk(*a, **k)
        self.addCleanup(d.close)
        return d

    def test_shutdown_until_off_then_on_again(self):
        d = self.desk(DELAY=0.6, BACK=0)
        self.assertEqual(d.post("check", {"machine": "pc-a"}), (200, {"machine": "pc-a", "busy": [], "delay": 0.6}))
        code, op = d.post("start", {"machine": "pc-a", "seen": []})
        self.assertEqual((code, op["state"]), (200, "countdown"), op)
        self.assertGreater(op["left"], 0)
        self.assertEqual(d.log(), "", "rien n'est envoyé pendant le délai")
        self.assertEqual(d.post("start", {"machine": "pc-a", "seen": []})[0], 409, "une seule à la fois")
        d.until("off")
        self.assertEqual(d.log(), power.shutdown_line("cmd") + "\n", "une seule commande")
        self.assertEqual([(e["ev"], e.get("state")) for e in d.events()], [("start", None), ("send", None), ("end", "off")])
        self.assertEqual(d.events()[0]["who"], "none")
        self.assertEqual(stat.S_IMODE(d.journal.stat().st_mode), 0o600)
        st = d.w.call("/api/state")[1]["power"]
        self.assertEqual(st["machines"], ["pc-a", "pc-off"])
        self.assertEqual(st["ops"]["pc-a"]["state"], "off")
        d.metrics(shift=30)  # read online again: started again
        end = time.time() + 10  # /api/state is cached for a moment
        while d.w.call("/api/state")[1]["power"]["ops"] and time.time() < end:
            time.sleep(0.2)
        self.assertEqual(d.w.call("/api/state")[1]["power"]["ops"], {})

    def test_connection_cut_by_the_shutdown(self):
        d = self.desk("cut", DELAY=0)
        d.post("start", {"machine": "pc-a", "seen": []})
        d.until("off")

    def test_cancel(self):
        d = self.desk(DELAY=30)
        op = d.post("start", {"machine": "pc-a", "seen": []})[1]
        self.assertEqual(d.post("cancel", {"id": op["id"]}, headers={})[0], 403)
        self.assertEqual(d.post("cancel", {"id": op["id"]})[1]["state"], "cancelled")
        self.assertEqual(d.post("cancel", {"id": op["id"]})[0], 409)
        time.sleep(0.3)
        self.assertEqual((d.log(), d.op()["state"]), ("", "cancelled"))
        self.assertEqual(d.events()[-1]["state"], "cancelled")
        self.assertEqual(d.post("start", {"machine": "pc-a", "seen": []})[0], 200, "on peut recommencer")

    def test_still_on_names_the_applications(self):
        d = self.desk("blocked", DELAY=0, STILL_ON=0.3)
        d.post("start", {"machine": "pc-a", "seen": []})
        self.assertEqual(d.until("still_on")["apps"], ["notepad.exe"])
        self.assertEqual(d.log().count("shutdown.exe"), 1, "jamais relancé ni forcé")
        (d.d / "off").touch()  # the application is closed: the shutdown completes
        d.until("off")

    def test_refused_by_windows_and_not_sent(self):
        d = self.desk("locked", DELAY=0)
        d.post("start", {"machine": "pc-a", "seen": []})
        op = d.until("refused")
        self.assertEqual((op["code"], op["why"]), (1191, "session"))
        (d.d / "mode").write_text("net")
        d.post("start", {"machine": "pc-a", "seen": []})
        self.assertIn("timed out", d.until("failed")["detail"])
        self.assertNotIn("send_again", d.log())

    def test_refused_machines(self):
        d = self.desk(DELAY=0)
        for name in ("hote", "linux", "pc-out", "inconnu", ""):
            for what in ("check", "start"):
                self.assertEqual(d.post(what, {"machine": name, "seen": []})[0], 403, (what, name))
        self.assertEqual(d.post("start", {"machine": ["pc-a"]})[0], 403)
        (d.d / "off").touch()
        self.assertEqual(d.post("start", {"machine": "pc-a", "seen": []})[0], 409, "PC qui ne répond pas")
        self.assertEqual((d.log(), d.events()), ("", []))

    def test_page_only(self):
        d = self.desk(DELAY=0)
        for h in ({}, {"Sec-Fetch-Site": "same-origin"}, {"Origin": d.w.base}, {**d.page, "Authorization": "Bearer x"},
                  {**d.page, "Sec-Fetch-Site": "cross-site"}, {**d.page, "Origin": "https://evil.example"}, {**d.page, "X-Maestro": "0"}):
            for what in ("check", "start"):
                self.assertEqual(d.post(what, {"machine": "pc-a", "seen": []}, headers=h)[0], 403, (what, h))
        self.assertEqual(d.log(), "")

    def test_real_desk_refuses_the_host(self):
        """Without the variable of the tests: a caller of the host, even with the headers of the page."""
        d = self.desk(local="", DELAY=0)
        self.assertEqual(d.post("start", {"machine": "pc-a", "seen": []})[0], 403)
        self.assertEqual(d.log(), "")

    def test_work_under_way(self):
        d = self.desk(DELAY=1.2)
        (d.home / "tasks").mkdir(exist_ok=True)
        a = task(d.home, 1, "alpha", "pc-a", "Rendu long", running=True)
        code, r = d.post("start", {"machine": "pc-a", "seen": []})
        self.assertEqual((code, [b["id"] for b in r["busy"]]), (409, [a]))
        self.assertEqual(d.post("check", {"machine": "pc-a"})[1]["busy"], [{"id": a, "kind": "task", "title": "Rendu long", "project": "alpha"}])
        self.assertEqual(d.post("start", {"machine": "pc-a", "seen": [a]})[0], 200)
        b = task(d.home, 2, "alpha", "pc-a", "Arrivée pendant le délai", running=True)
        self.assertEqual([x["id"] for x in d.until("new_work")["busy"]], [b])
        self.assertEqual(d.log(), "", "rien d'envoyé")

    def test_work_of_january_after_300_tasks_of_december(self):
        """Ids have no year: by name, the running task of January would come after TASKS_READ tasks of December."""
        d = self.desk(DELAY=0)

        def put(tid, started, done):
            p = d.home / "tasks" / tid
            p.mkdir(parents=True)
            (p / "meta.json").write_text(json.dumps({"task_id": tid, "project": "alpha", "machine": "pc-a", "started": started, "title": "Rendu", "prompt_preview": "Rendu"}))
            if done:
                (p / "out.json").write_text(json.dumps({"type": "result", "result": "Fait.", "is_error": False}))
                (p / "exit").write_text("0")
        for i in range(power.TASKS_READ + 20):
            put(f"1231-{i // 60:02d}{i % 60:02d}00-{i:04x}", f"2026-12-31 {i // 60:02d}:{i % 60:02d}:00", True)
        put("0101-001000-00bb", "2027-01-01 00:10:00", False)
        self.assertEqual([b["id"] for b in d.post("check", {"machine": "pc-a"})[1]["busy"]], ["0101-001000-00bb"])
        self.assertEqual(d.post("start", {"machine": "pc-a", "seen": []})[0], 409)
        self.assertEqual(d.log(), "", "rien d'envoyé")

    def test_taken_out_during_the_delay(self):
        d = self.desk(DELAY=0.8)
        d.post("start", {"machine": "pc-a", "seen": []})
        d.config(power_off=False)
        d.until("failed")
        self.assertEqual(d.log(), "")

    def test_module_off(self):
        d = self.desk(modules="none")
        self.assertEqual(d.post("start", {"machine": "pc-a", "seen": []})[0], 404)
        self.assertNotIn("power", d.w.call("/api/state")[1])


class Restart(unittest.TestCase):
    def test_interrupted(self):
        """Desk restarted: before the command nothing is sent, after it the result is unknown."""
        with tempfile.TemporaryDirectory(prefix="power-journal-") as t:
            old_api, power.API = power.API, type("A", (), {"data_dir": Path(t)})
            self.addCleanup(lambda: (setattr(power, "API", old_api), power.OPS.clear()))
            for i, name in enumerate(("pc-1", "pc-2", "pc-3")):
                op = {"id": str(i), "machine": name}
                power.journal("start", op, who="x")
                if i:
                    power.journal("send", op)
                if i == 2:
                    power.journal("end", op, state="off")
            power.close_interrupted()
            self.assertEqual({n: o["state"] for n, o in power.OPS.items()}, {"pc-1": "interrupted", "pc-2": "lost"})
            n = len((Path(t) / "power.jsonl").read_text().splitlines())
            power.close_interrupted()
            self.assertEqual(len((Path(t) / "power.jsonl").read_text().splitlines()), n, "une seule fin par extinction")


@unittest.skipUnless(tl and tl.VENV_PY.exists() and getattr(tl, "CHROMIUM", None), "Chromium ou venv de dispatch absent")
class Page(unittest.TestCase):
    def open(self, mode="ok", phone=False, busy=False, **env):
        self.d = Desk(mode, modules="power,screen", **env)  # `screen` too: two actions on the first line of the card
        self.addCleanup(self.d.close)
        if busy:
            (self.d.home / "tasks").mkdir(exist_ok=True)
            task(self.d.home, 1, "alpha", "pc-a", "Rendu des planches du chapitre 3", running=True)
        prof = tempfile.TemporaryDirectory(prefix="power-cdp-")
        self.addCleanup(prof.cleanup)
        b = self.b = tl.Cdp(prof.name)
        self.addCleanup(b.close)
        self.phone = phone
        b.page("Page.enable")
        b.page("Page.addScriptToEvaluateOnNewDocument", source="window.__errs = []; addEventListener('error', (e) => __errs.push(e.message)); for (const f of ['alert', 'confirm', 'prompt']) window[f] = () => { __errs.push('native ' + f); }")
        b.screen(*((390, 844, True) if phone else (1500, 950)))
        b.goto(self.d.w.base + "/")
        b.wait("window.Maestro?.modules?.ready && document.querySelectorAll('.pcs-ln').length === 5")
        if phone:
            self.card_on_phone("pc-a")
        else:
            own_cards(b, 5)
            b.js("""(() => { ['m:pc-a', 'm:pc-off', 'm:pc-out', 'm:hote'].forEach((id, i) => { pos[id] = [60 + (i % 2) * 640, -1400 + Math.floor(i / 2) * 420]; placeObj(id); });
              fit({x: 30, y: -1430, w: 1300, h: 860}, 1, true); })()""")
        b.settle()
        return b

    def card_on_phone(self, name):
        self.b.js(f"phOpen('m:{name}')")
        self.b.wait(f"document.querySelector(\"[data-obj='m:{name}'] [data-card-btn='power:off']\")?.getBoundingClientRect().width > 0")

    def btn(self, m="pc-a"):
        return f"document.querySelector(\"[data-obj='m:{m}'] [data-card-btn='power:off']\")"

    def click(self, sel):
        """Real click or tap at the centre of the element, checked to be the one on top."""
        x, y, hit = self.b.js(f"(() => {{ const e = {sel}, r = e.getBoundingClientRect(), x = r.x + r.width / 2, y = r.y + r.height / 2; return [x, y, e.contains(document.elementFromPoint(x, y))]; }})()")
        self.assertTrue(hit, "élément couvert : " + sel)
        if self.phone:
            self.b.page("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
            self.b.page("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        else:
            for t in ("mousePressed", "mouseReleased"):
                self.b.page("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)

    def text(self):
        return self.b.js("document.querySelector('.pw-pop')?.innerText || ''").replace("\u00a0", " ")

    def shot(self, name):
        self.b.settle(3)
        if SHOTS:
            Path(SHOTS, f"power-{name}.png").write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

    def inside(self):
        """Window and its buttons inside the screen, buttons high enough for a finger."""
        self.assertTrue(self.b.js("""[...document.querySelectorAll('.pw-pop, .pw-pop button')].every((e) => { const r = e.getBoundingClientRect();
          return r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight && (e.tagName !== 'BUTTON' || (r.height >= 44 && e.scrollWidth <= e.clientWidth + 1)); })"""))

    def confirm(self):
        self.click(self.btn())
        self.b.wait("!!document.querySelector('.pw-go')")
        self.assertTrue(self.b.js("document.querySelector('.pw-go').disabled"), "pas actif tout de suite")
        self.b.wait("!document.querySelector('.pw-go').disabled")

    def whole(self, phone):
        """Confirmation naming the PC and the work, countdown, closing, cancel from the card, then the PC off."""
        tag = "telephone" if phone else "pc"
        b = self.open(phone=phone, busy=True, DELAY=8)
        if phone:
            self.assertLessEqual(b.js("document.documentElement.scrollWidth"), 390)
        self.shot(tag + "-1-fiche")
        self.confirm()
        txt = self.text()
        for word in ("Éteindre Bureau ?", "Rendu des planches du chapitre 3", "quelqu’un sur place", "Éteindre quand même"):
            self.assertIn(word.lower(), txt.lower())
        self.inside()
        self.shot(tag + "-2-confirmation")
        self.click("document.querySelector('.pw-go')")
        b.wait("/Extinction dans \\d+ s/.test(document.querySelector('.pw-big')?.textContent)")
        self.inside()
        self.shot(tag + "-3-delai")
        self.click("document.querySelector('[data-pw-close]')")
        b.wait("!document.querySelector('.pw-pop')")
        b.wait("!!document.querySelector(\"[data-obj='m:pc-a'] [data-card-note]\")")
        self.click("document.querySelector(\"[data-obj='m:pc-a'] [data-card-note]\")")
        b.wait("!!document.querySelector('[data-pw-stop]')")
        self.click("document.querySelector('[data-pw-stop]')")
        b.wait("document.querySelector('.pw-big')?.textContent === 'Extinction annulée'")
        self.assertEqual(self.d.log(), "")
        self.click("document.querySelector('[data-pw-again]')")
        b.wait("document.querySelector('.pw-go')?.disabled === false")
        self.click("document.querySelector('.pw-go')")
        b.wait("document.querySelector('.pw-big')?.textContent === 'Éteint'", 25)
        self.shot(tag + "-4-eteint")
        self.click("document.querySelector('[data-pw-close]')")
        b.wait("/Éteint à .* depuis le bureau/.test(document.querySelector(\"[data-obj='m:pc-a'] .m-note\")?.textContent)")
        self.assertEqual(self.d.log().count("shutdown.exe"), 1)
        self.assertEqual(b.js("window.__errs"), [])

    def test_pc(self):
        self.whole(False)

    def test_telephone(self):
        self.whole(True)

    def test_first_line_on_a_phone(self):
        """« Écran » and « Éteindre » side by side: whole words, inside the card, areas to touch that do not overlap."""
        b = self.open(phone=True)
        for w in (390, 360):
            b.screen(w, 800, True)
            for m in ("pc-a", "pc-off"):
                self.card_on_phone(m)
                b.settle(3)
                r = b.js(f"""(() => {{ const c = document.querySelector("[data-obj='m:{m}'] .machine"), a = [...c.querySelectorAll('.hact')], B = (e) => e.getBoundingClientRect();
                  return {{ n: a.length, whole: a.every((e) => e.querySelector('.w').scrollWidth <= e.querySelector('.w').clientWidth + 1),
                    inside: a.every((e) => B(e).right <= B(c).right && B(e).left >= B(c).left), gap: B(a[1]).left - B(a[0]).right,
                    state: c.querySelector('.st').clientWidth, want: c.querySelector('.st').scrollWidth }}; }})()""")
                self.shot(f"telephone-ligne-{w}-{m}")
                self.assertEqual((r["n"], r["whole"], r["inside"]), (2, True, True), (w, m, r))
                self.assertGreaterEqual(r["gap"], 0, (w, m, r))
                self.assertLessEqual(r["want"], r["state"] + 1, ("état du PC coupé", w, m, r))

    def test_which_cards(self):
        b = self.open()
        self.assertEqual(b.js("[...document.querySelectorAll(\"[data-card-btn='power:off']\")].map((e) => [e.dataset.machine, e.disabled])"),
                         [["pc-a", False], ["pc-off", True]])
        b.js("Maestro.modules.get('power').ask('hote')")
        b.wait("/ne peut pas être éteint/.test(document.getElementById('toast').textContent)")
        self.assertFalse(b.js("!!document.querySelector('.pw-pop')"))

    def test_keyboard(self):
        b = self.open()
        self.confirm()
        self.assertTrue(b.js("document.activeElement.hasAttribute('data-pw-close')"), "Annuler a le focus")
        b.js("document.querySelector('.pw-go').focus()")
        for t in ("keyDown", "keyUp"):
            b.page("Input.dispatchKeyEvent", type=t, key="Enter", code="Enter", windowsVirtualKeyCode=13, text="\r" if t == "keyDown" else "")
        time.sleep(0.3)
        self.assertIsNone(self.d.op(), "Entrée ne confirme pas")
        for t in ("keyDown", "keyUp"):
            b.page("Input.dispatchKeyEvent", type=t, key="Escape", code="Escape", windowsVirtualKeyCode=27)
        b.wait("!document.querySelector('.pw-pop')")

    def test_still_on(self):
        b = self.open("blocked", phone=True, DELAY=0.2, STILL_ON=1)
        self.confirm()
        self.click("document.querySelector('.pw-go')")
        b.wait("document.querySelector('.pw-big')?.textContent === 'Toujours allumé'")
        self.assertIn("notepad.exe", self.text())
        self.inside()
        self.shot("telephone-5-toujours-allume")

    def test_locked_session(self):
        b = self.open("locked", DELAY=0.2)
        self.confirm()
        self.click("document.querySelector('.pw-go')")
        b.wait("document.querySelector('.pw-big')?.textContent === 'Toujours allumé'")
        self.assertIn("1191", self.text())
        self.assertIn("verrouillée", self.text())
        self.shot("pc-5-refus")

    def test_work_that_starts_while_reading(self):
        b = self.open()
        self.confirm()
        (self.d.home / "tasks").mkdir(exist_ok=True)
        task(self.d.home, 2, "alpha", "pc-a", "Tâche arrivée entre-temps", running=True)
        self.click("document.querySelector('.pw-go')")
        b.wait("/Tâche arrivée entre-temps/.test(document.querySelector('.pw-pop')?.innerText)")
        self.assertIsNone(self.d.op())


if __name__ == "__main__":
    unittest.main()
