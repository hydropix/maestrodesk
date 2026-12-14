"""Desk: "To decide", one window per worker question or registry item.
End to end in headless Chromium driven by CDP (tools of test_layout.py): test app.py on
a free port, fake data in a temporary folder (DISPATCH_HOME, MAESTRO_OPEN_LOOPS,
MAESTRO_LAYOUT_FILE), never the real ~/.dispatch. Send to Maestro (/api/send) intercepted in the page.
Screenshots: MAESTRO_SHOTS=<folder> records PC and phone (light and dark).
Run: python3 -m unittest tests.test_decisions (or discover tests)."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402  (Cdp, free_port, CHROMIUM, VENV_PY)

ROOT = tl.ROOT
SHOTS = os.environ.get("MAESTRO_SHOTS")


def make_task(home, i, result, project="site-web", machine="pc1"):
    tid = f"1207-{90000 + i:06d}-{i:04x}"
    d = home / "tasks" / tid
    d.mkdir(parents=True)
    started = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 3600 + i * 60))
    (d / "meta.json").write_text(json.dumps({"task_id": tid, "project": project, "machine": machine, "started": started,
                                             "title": f"Tâche {i}", "prompt_preview": f"Tâche {i}"}), encoding="utf-8")
    (d / "out.json").write_text(json.dumps({"type": "result", "result": result, "is_error": False}), encoding="utf-8")
    (d / "exit").write_text("0")
    return tid


class Server:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="decisions-web-")
        t = Path(self.tmp.name)
        (t / "transcripts").mkdir()
        self.home = t / "dispatch"
        self.loops = t / "open-loops.json"
        self.port = tl.free_port()
        self.layout = t / "web" / "layout.json"
        self.env = dict(os.environ, MAESTRO_MODULES=os.environ.get("MAESTRO_TEST_MODULES", "presence,voice"), DISPATCH_CODE=str(ROOT / "dispatch"), DISPATCH_HOME=str(self.home),
                        MAESTRO_TRANSCRIPTS=str(t / "transcripts"), MAESTRO_WEB_BIND="127.0.0.1",
                        MAESTRO_WEB_PORT=str(self.port), MAESTRO_WEB_HOSTS=f"127.0.0.1:{self.port}",
                        MAESTRO_LAYOUT_FILE=f"{self.layout}:{t / 'files' / 'layout.json'}",
                        MAESTRO_RESET_STATE=str(t / "web" / "reset.json"), MAESTRO_OPEN_LOOPS=str(self.loops),
                        TMUX_TMPDIR=str(t))
        self.base = f"http://127.0.0.1:{self.port}"
        self.proc = None

    def start(self):
        self.proc = subprocess.Popen([str(tl.VENV_PY), str(ROOT / "web" / "app.py")], env=self.env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                urllib.request.urlopen(self.base + "/api/presence", timeout=1)
                return
            except OSError:
                time.sleep(0.1)
        self.proc.kill()  # never left running when its start fails
        self.proc.wait()
        raise RuntimeError("app.py ne répond pas")

    def set_loops(self, items):
        self.loops.write_text(json.dumps({"items": items}), encoding="utf-8")

    def layout_of(self, cls="desktop"):
        with urllib.request.urlopen(f"{self.base}/api/layout?c={cls}", timeout=5) as r:
            return json.loads(r.read())["layout"]

    def close(self):
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.tmp.cleanup()


def loop(id_, question, **kw):
    return {"id": id_, "project": kw.pop("project", "maestro"), "question": question, "status": "open",
            "asked_at": time.strftime("%Y-%m-%d"), **kw}


# Send intercepted: nothing goes to tmux; messages are kept in window.__sent
FAKE_SEND = """(() => { if (window.__sent) return; window.__sent = []; const f = window.fetch;
  window.fetch = (u, o) => { if (u === '/api/send') { window.__sent.push(JSON.parse(o.body).text);
    return Promise.resolve(new Response('{"ok":true}', {status: 200, headers: {'Content-Type': 'application/json'}})); }
    return f(u, o); }; })()"""


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestFenetresDecisions(unittest.TestCase):
    def setUp(self):
        self.s = Server()
        h = self.s.home
        self.q1 = make_task(h, 1, "J'ai deux pistes.\n\nQUESTION: Quelle base pour le site ?\nA : SQLite — simple\nB : Postgres — robuste\nRecommandation : A")
        self.q2 = make_task(h, 2, "QUESTION: Je publie la version 2 maintenant ? Recommandation : oui, ce soir.", project="appli")
        # lone question (not taken up in the registry) with options A / B on one line
        self.q3 = make_task(h, 3, "QUESTION: Quel port pour le serveur ? A : 8080 — habituel (recommandé) / B : 9000 — libre", project="appli", machine="pc2")
        self.s.set_loops([
            loop("base-site", "Base du site : SQLite ou Postgres ?", task_id=self.q1, project="site-web",
                 options=[{"label": "SQLite", "description": "un fichier"}, {"label": "Postgres", "description": "serveur"}], recommended=0),
            loop("sauvegarde", "Garder les sauvegardes 30 ou 90 jours ?\nA : 30 jours\nB : 90 jours", recommendation="B"),
            loop("nom-domaine", "Renouveler le nom de domaine cette année ?", recommendation="Oui, pour 2 ans"),
        ])
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="decisions-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def load(self, w=1600, h=1000, mobile=False):
        b = self.b
        b.screen(w, h, mobile)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''")
        b.wait("document.getElementById('net-led').className.includes('led-t')")
        b.js(FAKE_SEND)
        b.js("window.__errs = window.__errs || []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")

    def wins(self):
        return self.b.js("[...document.querySelectorAll('.dwin')].map((e) => ({id: e.dataset.obj, x: parseFloat(e.style.left), y: parseFloat(e.style.top), "
                         "w: e.offsetWidth, h: e.offsetHeight, title: e.querySelector('.win-name').textContent, min: e.classList.contains('min')}))")

    def server_layout(self, cond, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            lay = self.s.layout_of()
            if lay and cond(lay):
                return lay
            time.sleep(0.3)
        self.fail(f"disposition du serveur : condition non remplie ({self.s.layout_of()})")

    def shot(self, name, fit=False):
        if not SHOTS:
            return
        import base64
        if fit:  # whole map on screen (app.js functions)
            self.b.js("fit(bounds(), 1, true)")
            time.sleep(0.6)
        data = self.b.page("Page.captureScreenshot", format="png")["data"]
        Path(SHOTS, name).write_bytes(base64.b64decode(data))

    def drag(self, sel, dx, dy):
        b = self.b
        r = b.js(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [r.left + 60, r.top + 18]; }})()")
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=r[0], y=r[1], button="left", clickCount=1, buttons=1)
        for k in range(1, 6):
            b.page("Input.dispatchMouseEvent", type="mouseMoved", x=r[0] + dx * k / 5, y=r[1] + dy * k / 5, button="left", buttons=1)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=r[0] + dx, y=r[1] + dy, button="left", clickCount=1, buttons=0)

    def test_pc(self):
        b = self.b
        self.load()
        # One "To decide" window per item: q1 taken up by base-site (registry only, no duplicate), q2, q3,
        # sauvegarde, nom-domaine
        b.wait("document.querySelectorAll('.dwin').length === 5")
        ws = self.wins()
        ids = sorted(w["id"] for w in ws)
        self.assertEqual(ids, sorted(["d:l:base-site", f"d:t:{self.q2}", f"d:t:{self.q3}", "d:l:sauvegarde", "d:l:nom-domaine"]))
        self.assertFalse(b.js("!!document.getElementById('o-questions').offsetWidth"), "ancien panneau caché sur PC")
        self.assertEqual(b.js("document.getElementById('c-pend').textContent.trim()"), "En attente (5)")
        # A single type: "À décider" label, same tile; origin in small text
        self.assertEqual(set(b.js("[...document.querySelectorAll('.dwin .dwin-kind')].map((e) => e.textContent)")), {"À décider"})
        self.assertEqual(set(b.js("[...document.querySelectorAll('.dwin .dwin-band .wtile')].map((e) => e.dataset.ico)")), {"dec"})
        sub = lambda k: b.js(f"document.querySelector(\"[data-obj='{k}'] .twin-sub\").textContent")
        self.assertEqual(sub("d:l:base-site"), f"Producer · site-web · tâche {self.q1}")
        self.assertEqual(sub(f"d:t:{self.q3}"), f"tâche {self.q3} · lead appli · pc2")
        self.assertEqual(sub("d:l:sauvegarde"), "Producer · maestro")
        # Registry: its rewording and options, only once
        q1 = "[data-obj='d:l:base-site']"
        self.assertEqual(b.js(f"[...document.querySelectorAll(\"{q1} .q-opt:not(.q-other) .q-opt-l\")].map((e) => e.textContent)"), ["SQLite", "Postgres"])
        self.assertTrue(b.js(f"document.querySelector(\"{q1} .q-opt.rec\").textContent.includes('SQLite')"))
        self.assertTrue(b.js(f"!!document.querySelector(\"{q1} .q-other\")"))
        self.assertTrue(b.js(f"!!document.querySelector(\"{q1} [data-open-task='{self.q1}']\")"), "lien vers la tâche")
        self.assertTrue(b.js("document.querySelector(\"[data-obj='d:l:sauvegarde'] .q-opt.rec\").textContent.includes('90 jours')"))
        # Lone task question: options A / B extracted, recommended one marked; without options: "Suivre la
        # recommandation"
        q3 = f"[data-obj='d:t:{self.q3}']"
        self.assertEqual(b.js(f"[...document.querySelectorAll(\"{q3} .q-opt:not(.q-other) .q-opt-l\")].map((e) => e.textContent)"), ["8080", "9000"])
        self.assertTrue(b.js(f"document.querySelector(\"{q3} .q-opt.rec\").textContent.includes('8080')"))
        q2 = f"[data-obj='d:t:{self.q2}']"
        self.assertEqual(b.js(f"[...document.querySelectorAll(\"{q2} .q-btns .key\")].map((e) => e.textContent.trim())"), ["Suivre la recommandation", "Répondre…"])
        # Cascade under the console: nothing on the console, not two windows at the same place
        con = b.js("(() => { const e = document.getElementById('o-console'); return [parseFloat(e.style.left), parseFloat(e.style.top), e.offsetWidth, e.offsetHeight]; })()")
        for w in ws:
            self.assertGreaterEqual(w["y"], con[1] + con[3], w)
        self.assertEqual(len({(w["x"], w["y"]) for w in ws}), 5)
        for i, w in enumerate(ws):  # side by side: none covers another of its row (next rows cascade)
            for v in ws[i + 1:]:
                if w["y"] != v["y"]:
                    continue
                self.assertTrue(w["x"] + w["w"] <= v["x"] or v["x"] + v["w"] <= w["x"] or w["y"] + w["h"] <= v["y"] or v["y"] + v["h"] <= w["y"], (w, v))
        self.shot("decisions-pc.png", fit=True)

        # Shared layout: windows and dec.seen on the server
        lay = self.server_layout(lambda l: len(l.get("dec", {}).get("seen") or []) == 6 and f"t:{self.q1}" in l["dec"]["seen"]
                                and sum(1 for w in l["wins"].values() if w.get("type") == "decision") == 5)
        self.assertNotIn("questions", lay["pos"])

        # Moved aside: position kept on reload
        sid = "d:l:nom-domaine"
        before = next(w for w in ws if w["id"] == sid)
        b.js("fit(bounds(), 1, true)")  # whole map on screen: the bar is visible
        time.sleep(0.4)
        z = b.js("parseFloat(document.getElementById('world').style.transform.match(/scale\\(([\\d.]+)\\)/)[1])")
        self.drag(f"[data-obj='{sid}'] .win-bar", 300, -40)
        moved = next(w for w in self.wins() if w["id"] == sid)
        self.assertAlmostEqual(moved["x"] - before["x"], round(300 / z / 20) * 20, delta=21)
        self.server_layout(lambda l: l["pos"].get(sid) == [moved["x"], moved["y"]])

        # Closing is not answering: counter unchanged, list "closed", reopened from the list
        b.js(f"document.querySelector(\"[data-obj='d:t:{self.q2}'] .win-x\").click()")
        self.assertEqual(b.js("document.querySelectorAll('.dwin').length"), 4)
        self.assertEqual(b.js("document.getElementById('c-pend').textContent.trim()"), "En attente (5)")
        b.js("document.getElementById('c-pend').click()")
        self.assertIn("fermée", b.js(f"document.querySelector(\".pend-pop [data-dec='t:{self.q2}']\").textContent"))
        self.shot("decisions-pc-liste.png")
        # Fold: the window keeps its bar alone, still waiting
        b.js("document.getElementById('c-pend').click()")
        b.js("document.querySelector(\"[data-obj='d:l:sauvegarde'] .dwin-min\").click()")
        self.assertTrue(next(w for w in self.wins() if w["id"] == "d:l:sauvegarde")["min"])
        self.assertEqual(b.js("document.getElementById('c-pend').textContent.trim()"), "En attente (5)")
        self.server_layout(lambda l: l["wins"].get("d:l:sauvegarde", {}).get("min") is True and f"d:t:{self.q2}" not in l["wins"])

        # Reload: positions kept, the closed window does not reopen, the folded one stays folded
        self.load()
        b.wait("document.querySelectorAll('.dwin').length === 4")
        time.sleep(2.5)  # a few readings: nothing reopens
        ws = {w["id"]: w for w in self.wins()}
        self.assertNotIn(f"d:t:{self.q2}", ws)
        self.assertEqual([ws[sid]["x"], ws[sid]["y"]], [moved["x"], moved["y"]])
        self.assertTrue(ws["d:l:sauvegarde"]["min"])
        # reopened from the list
        b.js("document.getElementById('c-pend').click()")
        b.js(f"document.querySelector(\".pend-pop [data-dec='t:{self.q2}']\").click()")
        b.wait(f"!!document.querySelector(\"[data-obj='d:t:{self.q2}']\")")
        self.assertTrue(b.js("document.querySelector('.pend-pop').hidden"))

        # Answer: message to Maestro (registry prefix), confirmation, window closed by itself, counter 4
        b.js(f"document.querySelector(\"{q1} .q-opt.rec\").click()")
        b.wait(f"!!document.querySelector(\"{q1} .dwin-ok\")", 5)
        self.shot("decisions-pc-reponse.png", fit=True)
        self.assertEqual(b.js("window.__sent"), ["Décision en attente base-site (site-web) : A — SQLite"])
        b.wait(f"!document.querySelector(\"{q1}\")", 5)
        self.assertEqual(b.js("document.getElementById('c-pend').textContent.trim()"), "En attente (4)")
        b.js("document.getElementById('c-pend').click()")
        self.assertIn("réponse envoyée", b.js("document.querySelector(\".pend-pop [data-dec='l:base-site']\").textContent"))
        self.assertIn("Producer · site-web", b.js("document.querySelector(\".pend-pop [data-dec='l:base-site']\").textContent"))
        b.js("document.getElementById('c-pend').click()")
        # Lone task question: recommended option -> "Réponse à la question de la tâche …"
        b.js(f"document.querySelector(\"{q3} .q-opt.rec\").click()")
        b.wait("window.__sent.length === 2", 5)
        self.assertEqual(b.js("window.__sent[1]"), f"Réponse à la question de la tâche {self.q3} (appli) : A — 8080")
        b.wait(f"!document.querySelector(\"{q3}\")", 5)
        # "Autre…": free answer
        sv = "[data-obj='d:l:nom-domaine']"
        b.js(f"document.querySelector(\"{sv} [data-other]\").click()")
        b.js(f"document.querySelector(\"{sv} .q-reply input\").value = 'Oui, 3 ans'")
        b.js(f"document.querySelector(\"{sv} .q-reply\").requestSubmit()")
        b.wait(f"!document.querySelector(\"{sv}\")", 5)
        self.assertEqual(b.js("window.__sent")[-1], "Décision en attente nom-domaine (maestro) : Oui, 3 ans")

        # Maestro closes the decisions (base-site too, before its follow_up): layout entries cleaned up
        # (pos, wins, dec); q1 reappears in the list, already answered, without reopening
        self.s.set_loops([loop("sauvegarde", "Garder les sauvegardes 30 ou 90 jours ?\nA : 30 jours\nB : 90 jours", recommendation="B"),
                          loop("nouvelle", "Nouvelle décision : on migre le NAS ?")])
        b.wait("!!document.querySelector(\"[data-obj='d:l:nouvelle']\")", 10)  # new -> opened by itself
        lay = self.server_layout(lambda l: "nom-domaine" not in json.dumps(l) and "base-site" not in json.dumps(l) and "d:l:nouvelle" in l["wins"], 15)
        self.assertNotIn("l:nom-domaine", lay["dec"]["seen"])
        self.assertIn(f"t:{self.q1}", lay["dec"]["sent"], "question de q1 répondue par sa décision : gardée « envoyée »")
        self.assertFalse(b.js(f"!!document.querySelector(\"[data-obj='d:t:{self.q1}']\")"), "pas rouverte")
        self.assertEqual(b.js("window.__errs"), [])

    def test_reprise_par_maestro(self):
        """Worker question already open, then taken up by Maestro in the registry (same task_id): its window
        becomes the registry one, in place (same node, same position); never closed then reopened, never two
        windows for the same question."""
        b = self.b
        self.load()
        q3 = f"d:t:{self.q3}"
        b.wait(f"!!document.querySelector(\"[data-obj='{q3}']\")")
        b.js(f"window.__node = objs.get('{q3}'); window.__pos = [...pos['{q3}']]")
        items = json.loads(self.s.loops.read_text())["items"]
        self.s.set_loops(items + [loop("port", "Port du serveur : je garde 8080 ?", task_id=self.q3, project="appli", recommendation="Oui")])
        b.wait("!!document.querySelector(\"[data-obj='d:l:port']\")", 10)
        self.assertFalse(b.js(f"!!document.querySelector(\"[data-obj='{q3}']\")"))
        self.assertTrue(b.js("objs.get('d:l:port') === window.__node && window.__node.isConnected"), "même fenêtre")
        self.assertEqual(b.js("pos['d:l:port']"), b.js("window.__pos"))
        self.assertEqual(b.js("document.getElementById('c-pend').textContent.trim()"), "En attente (5)")
        self.assertEqual(b.js("[...document.querySelectorAll(\"[data-obj='d:l:port'] .q-btns .key\")].map((e) => e.textContent.trim())"),
                         ["Suivre la recommandation", "Répondre…"])
        b.js("document.querySelector(\"[data-obj='d:l:port'] .q-btns .key.hot\").click()")
        b.wait("window.__sent.length === 1", 5)
        self.assertEqual(b.js("window.__sent[0]"), "Décision en attente port (appli) : je suis ta recommandation.")
        self.assertEqual(b.js("window.__errs"), [])

    def post_answered(self, key):
        """Answer recorded from another browser (phone): server mark with the fingerprint of /api/state."""
        with urllib.request.urlopen(self.s.base + "/api/state", timeout=10) as r:
            st = json.loads(r.read())
        sig = next(l["dsig"] for l in st["open_loops"] if "l:" + l["id"] == key)
        req = urllib.request.Request(self.s.base + "/api/decision/answered", data=json.dumps({"key": key, "sig": sig}).encode(),
                                     headers={"Content-Type": "application/json", "X-Maestro": "1"})
        urllib.request.urlopen(req, timeout=5).read()

    def test_repondue_ailleurs(self):
        """Case of 2026-12-14: answered on the phone, the PC must neither rebuild its window from the shared layout
        nor count it, without the 2 h limit; rewritten by the Producer, it is placed again once."""
        b = self.b
        self.load()
        sv = "[data-obj='d:l:nom-domaine']"
        b.wait(f"!!document.querySelector(\"{sv}\")", 15)
        self.server_layout(lambda lay: "d:l:nom-domaine" in (lay.get("wins") or {}))
        self.post_answered("l:nom-domaine")
        b.wait(f"!document.querySelector(\"{sv}\")", 10)  # open page: the window leaves
        self.assertTrue(b.js("decSent('l:nom-domaine')"))
        b.js("Date.now = ((n) => () => n() + 3 * 3600e3)(Date.now)")  # 3 h later: still answered
        self.assertTrue(b.js("decSent('l:nom-domaine')"))
        self.assertNotIn("l:nom-domaine", b.js("pendCounts().items.filter((c) => !decSent(c.key)).map((c) => c.key)"))
        # other PC (reload): never rebuilt, layout entry removed
        self.load()
        time.sleep(3)
        self.assertFalse(b.js(f"!!document.querySelector(\"{sv}\")"), "fenêtre répondue rebâtie")
        self.server_layout(lambda lay: "d:l:nom-domaine" not in (lay.get("wins") or {}))
        # the Producer rewrites it after the answer: counted again, placed again once
        items = [i for i in json.loads(self.s.loops.read_text())["items"] if i["id"] != "nom-domaine"]
        self.s.set_loops(items + [loop("nom-domaine", "Nom de domaine : 2 ans ou 5 ans ?")])
        b.wait(f"!!document.querySelector(\"{sv}\")", 20)
        self.assertFalse(b.js("decSent('l:nom-domaine')"))
        self.server_layout(lambda lay: (lay.get("dec") or {}).get("reask", {}).get("l:nom-domaine"))
        self.assertEqual(b.js("window.__errs"), [])

    def test_reposee_meme_id_boutons_actifs(self):
        """Case of 2026-12-08 (`audit-reprise`): decision answered from here, then moved to `todo` by the Producer,
        then put back later under the same id (new text and options). In the page left open, its
        buttons must be active (before: greyed out, "Envoyé au Producer", until reload)."""
        b = self.b
        self.load()
        sv = "[data-obj='d:l:nom-domaine']"
        b.wait(f"!!document.querySelector(\"{sv}\")")
        b.js(f"document.querySelector(\"{sv} .q-btns .key.hot\").click()")  # Follow the recommendation
        b.wait("window.__sent.length === 1", 5)
        b.wait(f"!document.querySelector(\"{sv}\")", 5)
        items = json.loads(self.s.loops.read_text())["items"]
        rest = [i for i in items if i["id"] != "nom-domaine"]
        # the Producer moves it to todo: it leaves "En attente" (at least DEC_GONE readings)
        self.s.set_loops(rest + [dict(loop("nom-domaine", "Renouveler le nom de domaine cette année ?"), status="todo")])
        b.wait("!Object.keys(dec.sent).includes('l:nom-domaine')", 15)
        # then puts it back, same id, new options
        self.s.set_loops(rest + [loop("nom-domaine", "Nom de domaine : on renouvelle maintenant ?",
                                      options=[{"label": "Oui, maintenant"}, {"label": "Plus tard"}], recommended=0)])
        b.wait("decItems().some((c) => c.key === 'l:nom-domaine' && c.secs[0].text.startsWith('Nom de domaine'))", 10)
        b.js("document.getElementById('c-pend').click()")
        b.js("document.querySelector(\".pend-pop [data-dec='l:nom-domaine']\").click()")
        b.wait(f"!!document.querySelector(\"{sv} .q-opt\")", 5)
        self.assertEqual(b.js(f"[...document.querySelectorAll(\"{sv} .q-opt\")].filter((e) => e.disabled).length"), 0, "boutons grisés")
        self.assertFalse(b.js(f"!!document.querySelector(\"{sv} .q-sent\")"), "« Envoyé au Producer » d'une ancienne réponse")
        self.assertFalse(b.js("[...document.querySelectorAll('#questions .q-opt')].some((e) => e.disabled)"), "liste (téléphone) grisée")
        b.js(f"document.querySelector(\"{sv} .q-opt.rec\").click()")
        b.wait("window.__sent.length === 2", 5)
        self.assertEqual(b.js("window.__sent[1]"), "Décision en attente nom-domaine (maestro) : A — Oui, maintenant")
        self.assertEqual(b.js("window.__errs"), [])

    def test_encoche_en_creux(self):
        """Ticket notch = real void (mask on .dwin-card): through it, the desk background is visible."""
        b = self.b
        self.load()
        b.wait("document.querySelectorAll('.dwin').length === 5")
        sel = "[data-obj='d:l:sauvegarde']"  # first row: no other window on top
        b.js("toFront('d:l:sauvegarde'); fit(rectOf('d:l:sauvegarde'), 1, true)")
        time.sleep(0.4)
        self.assertEqual(b.js(f"getComputedStyle(document.querySelector(\"{sel} .dwin-shape\"), '::before').content"), "none", "plus de rond plein")
        self.assertEqual(b.js(f"getComputedStyle(document.querySelector(\"{sel} .dwin-card\")).maskImage.split('radial-gradient').length - 1"), 2)
        # Desk background magenta, filter (edge, halo) off: the center of each notch must be magenta
        b.js("document.documentElement.style.setProperty('background', '#ff00ff', 'important'); "
             "for (const e of document.querySelectorAll('body, #desk, #vp, #plane')) e.style.setProperty('background', 'transparent', 'important'); "
             "const st = document.createElement('style'); st.id = 'probe'; st.textContent = '.dwin-shape{filter:none!important}'; document.head.append(st)")
        time.sleep(0.3)
        pts = b.js(f"""(() => {{ const c = document.querySelector("{sel} .dwin-card").getBoundingClientRect(); const ny = 72 * c.width / document.querySelector("{sel} .dwin-card").offsetWidth;
          return [[c.left + 3, c.top + ny], [c.right - 3, c.top + ny], [c.left + 3, c.top + ny + 30], [c.left + c.width / 2, c.top + ny + 30]]; }})()""")
        import base64
        shot = b.page("Page.captureScreenshot", format="png")["data"]
        # Pixels read in the page (canvas): no image dependency on the Python side
        b.js(f"""window.__px = null; (() => {{ const i = new Image(); i.onload = () => {{ const c = document.createElement('canvas'); c.width = i.width; c.height = i.height;
          const g = c.getContext('2d'); g.drawImage(i, 0, 0); const d = devicePixelRatio;
          window.__px = {json.dumps(pts)}.map(([x, y]) => [...g.getImageData(Math.floor(x * d), Math.floor(y * d), 1, 1).data.slice(0, 3)]); }};
          i.src = 'data:image/png;base64,{shot}'; }})()""")
        b.wait("window.__px !== null", 5)
        px = [tuple(v) for v in b.js("window.__px")]
        near = lambda p: p[0] > 200 and p[1] < 40 and p[2] > 180  # magenta (neighbouring shadows tolerated), the card has a green > 200
        self.assertTrue(near(px[0]), f"encoche gauche vide : {px}")
        self.assertTrue(near(px[1]), f"encoche droite vide : {px}")
        self.assertFalse(near(px[2]), f"bord plein sous l'encoche : {px}")
        self.assertFalse(near(px[3]), f"carte pleine : {px}")
        b.js("document.getElementById('probe').remove(); document.documentElement.style.removeProperty('background'); "
             "for (const e of document.querySelectorAll('body, #desk, #vp, #plane')) e.style.removeProperty('background')")
        # Folded: banner only, without mask
        b.js(f"document.querySelector(\"{sel} .dwin-min\").click()")
        b.wait(f"document.querySelector(\"{sel}\").classList.contains('min')")
        self.assertEqual(b.js(f"getComputedStyle(document.querySelector(\"{sel} .dwin-card\")).maskImage"), "none")
        b.js(f"document.querySelector(\"{sel} .dwin-min\").click()")
        b.wait(f"!document.querySelector(\"{sel}\").classList.contains('min')")
        if SHOTS:  # close-up, dark then light
            time.sleep(0.4)
            b.js(f"document.querySelector(\"{sel}\").classList.remove('unseen')")  # ordinary state (already seen)
            for _ in range(2):
                name = f"encoche-{'clair' if b.js('document.documentElement.dataset.theme') == 'light' else 'sombre'}.png"
                r = b.js(f"(() => {{ const r = document.querySelector(\"{sel}\").getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }})()")
                data = b.page("Page.captureScreenshot", format="png", clip={"x": max(r[0] - 30, 0), "y": max(r[1] - 30, 0),
                              "width": r[2] + 60, "height": r[3] + 60, "scale": 2})["data"]
                Path(SHOTS, name).write_bytes(base64.b64decode(data))
                b.js("document.getElementById('theme-btn').click()")
                time.sleep(0.5)
        self.assertEqual(b.js("window.__errs"), [])

    def test_telephone(self):
        b = self.b
        self.load(390, 844, mobile=True)
        b.wait("document.getElementById('ph-q').hidden === false")
        time.sleep(2.5)
        self.assertEqual(b.js("document.querySelectorAll('.dwin').length"), 0, "pas de fenêtres flottantes")
        self.assertEqual(b.js("document.querySelector('#ph-q b').textContent"), "5")
        # "Clean line" header: small text "5 à décider", flat ☰, all on one line
        self.assertEqual(b.js("document.getElementById('ph-q').textContent"), "5 à décider")
        self.assertEqual(b.js("getComputedStyle(document.getElementById('ph-q')).backgroundColor"), "rgba(0, 0, 0, 0)")
        self.assertEqual(b.js("getComputedStyle(document.getElementById('ph-menu-btn')).boxShadow"), "none")
        r = b.js("(() => { const h = document.querySelector('.con-head').getBoundingClientRect(), q = document.getElementById('ph-q').getBoundingClientRect(); return [h.height, q.height, q.right <= document.getElementById('ph-menu-btn').getBoundingClientRect().left]; })()")
        self.assertLessEqual(r[0], 60)
        self.assertGreaterEqual(r[1], 44)
        self.assertTrue(r[2])
        b.js("document.getElementById('ph-q').click()")
        b.wait("!document.getElementById('ph-sheet').hidden")
        self.assertEqual(b.js("document.getElementById('ph-title').textContent"), "En attente")
        self.assertEqual(b.js("document.querySelectorAll('#ph-body .q').length"), 5)
        self.assertEqual(b.js("document.getElementById('q-title').textContent.trim()"), "5 à décider")
        self.assertEqual(b.js("document.querySelectorAll(\"#ph-body [data-card='t:%s']\").length" % self.q1), 0, "pas de doublon")
        self.assertEqual(b.js("document.documentElement.scrollWidth <= 390"), True)
        time.sleep(0.6)  # end of the panel animation
        self.shot("decisions-telephone.png")
        b.js("document.querySelector(\"#ph-body [data-card='l:sauvegarde'] .q-opt.rec\").click()")
        b.wait("window.__sent.length === 1", 5)
        self.assertEqual(b.js("window.__sent[0]"), "Décision en attente sauvegarde (maestro) : B — 90 jours")
        b.wait("document.querySelector('#ph-q b').textContent === '4'", 5)
        self.assertIsNone(self.s.layout_of("desktop"), "le téléphone ne touche pas la disposition des PC")
        if SHOTS:
            b.js("document.getElementById('theme-btn').click()")
            time.sleep(0.4)
            self.shot("decisions-telephone-2.png")
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
