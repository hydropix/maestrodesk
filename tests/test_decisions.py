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
from wait_desk import wait_desk  # noqa: E402  (401/403: isolation absente)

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
        if wait_desk(self.base, on_refused=lambda: (self.proc.kill(), self.proc.wait())):
            return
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

# Send held until the test answers it: window.__go(true) = sent, window.__go(false) = refused (503, sent: false)
HOLD_SEND = """(() => { const f = window.fetch; window.__held = [];
  const json = (b, st) => new Response(JSON.stringify(b), {status: st, headers: {'Content-Type': 'application/json'}});
  window.__go = (ok) => window.__held.shift()(ok ? json({ok: true}, 200) : json({error: 'refusé', sent: false}, 503));
  window.fetch = (u, o) => { if (u === '/api/send') { window.__sent.push(JSON.parse(o.body).text); return new Promise((r) => window.__held.push(r)); }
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

    def rows(self):
        """Keys listed on the left of the "To decide" window."""
        return self.b.js("[...document.querySelectorAll(\"[data-obj='ad'] .ad-row\")].map((e) => e.dataset.adSel)")

    def pick(self, key):
        """Row clicked: the right pane shows this decision."""
        self.b.js(f"document.querySelector(\"[data-obj='ad'] [data-ad-sel='{key}']\").click()")
        self.b.wait(f"document.querySelector(\"[data-obj='ad'] [data-ad-sel='{key}']\").classList.contains('on') && !!document.querySelector('.ad-pane .ad-one')")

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
        # One "To decide" window for every item, opened by itself once: q1 taken up by base-site (registry only,
        # no duplicate), q2, q3, sauvegarde, nom-domaine
        b.wait("document.querySelectorAll(\"[data-obj='ad'] .ad-row\").length === 5")
        self.assertEqual(b.js("document.querySelectorAll('section.adwin').length"), 1)
        self.assertEqual(sorted(self.rows()), sorted(["l:base-site", f"t:{self.q2}", f"t:{self.q3}", "l:sauvegarde", "l:nom-domaine"]))
        self.assertFalse(b.js("!!document.getElementById('o-questions').offsetWidth"), "ancien panneau caché sur PC")
        self.assertEqual(b.js("document.getElementById('c-pend').textContent.trim()"), "En attente (5)")
        self.assertEqual(b.js("document.querySelector(\"[data-obj='ad'] .ad-kind\").textContent"), "À décider · 5")
        self.assertEqual(b.js("document.querySelector(\"[data-obj='ad'] .wtile\").dataset.ico"), "dec")
        self.assertEqual(b.js("[...document.querySelectorAll(\"[data-obj='ad'] .ad-sec\")].map((e) => e.textContent)"), ["Seules"], "aucun chantier")
        # Never on the console
        self.assertFalse(b.js("(() => { const a = rectOf('ad'), c = rectOf('console'); return a.x < c.x + c.w && c.x < a.x + a.w && a.y < c.y + c.h && c.y < a.y + a.h; })()"))
        # Registry: its rewording and options, only once; the existing card in the right pane
        self.pick("l:base-site")
        pane = "[data-obj='ad'] .ad-pane"
        self.assertEqual(b.js(f"[...document.querySelectorAll(\"{pane} .bv-opt .bv-l\")].map((e) => e.textContent)"), ["SQLite", "Postgres"])
        self.assertTrue(b.js(f"document.querySelector(\"{pane} .bv-opt:has(.bv-rec)\").textContent.includes('SQLite')"))
        self.assertTrue(b.js(f"!!document.querySelector(\"{pane} [data-other]\")"))
        self.assertEqual(b.js(f"document.querySelector(\"{pane} .bv-choice\").textContent"), "Ton choix : A · SQLite", "recommandé proposé, rien d'envoyé")
        self.assertTrue(b.js(f"!!document.querySelector(\"{pane} [data-open-task='{self.q1}']\")"), "lien vers la tâche")
        self.assertEqual(b.js(f"document.querySelector(\"{pane} .bv-meta\").textContent"), "site-web · demandé aujourd’hui·compte rendu")
        self.pick("l:sauvegarde")
        self.assertTrue(b.js(f"document.querySelector(\"{pane} .bv-opt:has(.bv-rec)\").textContent.includes('90 jours')"))
        # Lone task question: options A / B extracted; without options: "Suivre la recommandation"
        self.pick(f"t:{self.q3}")
        self.assertEqual(b.js(f"[...document.querySelectorAll(\"{pane} .bv-opt .bv-l\")].map((e) => e.textContent)"), ["8080", "9000"])
        self.assertTrue(b.js(f"document.querySelector(\"{pane} .bv-opt:has(.bv-rec)\").textContent.includes('8080')"))
        self.assertRegex(b.js(f"document.querySelector(\"{pane} .bv-meta\").textContent"), "^appli · demandé il y a ")
        self.assertIn(f"tâche {self.q3} · lead appli · pc2", b.js(f"document.querySelector(\"{pane} .bv-meta\").title"))
        self.pick(f"t:{self.q2}")
        self.assertEqual(b.js(f"[...document.querySelectorAll(\"{pane} .q-btns .key\")].map((e) => e.textContent.trim())"), ["Suivre la recommandation", "Répondre…", "Expliquer"])
        self.shot("decisions-pc.png", fit=True)

        # Shared layout: the window, its selection and dec.seen on the server; no per-decision window
        lay = self.server_layout(lambda l: len(l.get("dec", {}).get("seen") or []) == 6 and f"t:{self.q1}" in l["dec"]["seen"]
                                 and (l["wins"].get("ad") or {}).get("sel") == f"t:{self.q2}")
        self.assertEqual(lay["wins"]["ad"]["type"], "decide")
        self.assertFalse([k for k in lay["wins"] if k.startswith("d:")])

        # Moved aside: position kept on reload
        before = b.js("[...pos.ad]")
        b.js("fit(bounds(), 1, true)")
        b.settle()
        self.drag("[data-obj='ad'] .ad-band", 300, -40)
        moved = b.js("[...pos.ad]")
        self.assertNotEqual(moved, before)
        self.server_layout(lambda l: l["pos"].get("ad") == moved)

        # Closing is not answering: counter unchanged; « En attente » reopens the window directly (no list) at the first row
        b.js("document.querySelector(\"[data-obj='ad'] .win-x\").click()")
        self.assertFalse(b.js("objs.has('ad')"))
        self.assertEqual(b.js("document.getElementById('c-pend').textContent.trim()"), "En attente (5)")
        b.js("document.getElementById('c-pend').click()")
        b.wait("objs.has('ad') && !!wins.ad.sel && document.querySelector(\"[data-obj='ad'] .ad-row\").classList.contains('on')")
        self.assertFalse(b.js("!!document.querySelector('.pend-pop')"))
        self.shot("decisions-pc-liste.png")
        self.pick("l:nom-domaine")
        b.wait("wins.ad.sel === 'l:nom-domaine'")
        # Fold: bar alone, still waiting
        b.js("document.querySelector(\"[data-obj='ad'] .win-min\").click()")
        self.assertTrue(b.js("wins.ad.min"))
        self.assertEqual(b.js("document.getElementById('c-pend').textContent.trim()"), "En attente (5)")
        self.server_layout(lambda l: (l["wins"].get("ad") or {}).get("min") is True)

        # Reload: folded window and selection kept; nothing reopens by itself
        self.load()
        b.wait("objs.has('ad')")
        time.sleep(2.5)
        self.assertTrue(b.js("wins.ad.min"))
        self.assertEqual(b.js("wins.ad.sel"), "l:nom-domaine")
        self.assertEqual(b.js("document.querySelectorAll('section.adwin').length"), 1)
        b.js("winMin('ad', false)")

        # Answer: message to the Producer (registry prefix); at once the row leaves and the pane shows the next
        # decision (no confirmation step), counter 4
        self.pick("l:base-site")
        b.js(f"document.querySelector(\"{pane} [data-send-pick]\").click()")
        b.wait("!document.querySelector(\"[data-ad-sel='l:base-site']\")", 2)
        self.assertNotEqual(b.js("wins.ad.sel"), "l:base-site")
        self.assertTrue(b.js(f"!!document.querySelector(\"{pane} .bv\") && !document.querySelector(\"{pane} .dwin-ok\")"))
        self.shot("decisions-pc-reponse.png", fit=True)
        self.assertEqual(b.js("window.__sent"), ["Décision en attente base-site (site-web) : A — SQLite"])
        self.assertEqual(b.js("document.getElementById('c-pend').textContent.trim()"), "En attente (4)")
        # Lone task question: recommended option -> "Réponse à la question de la tâche …"
        self.pick(f"t:{self.q3}")
        b.js(f"document.querySelector(\"{pane} [data-send-pick]\").click()")
        b.wait("window.__sent.length === 2", 5)
        self.assertEqual(b.js("window.__sent[1]"), f"Réponse à la question de la tâche {self.q3} (appli) : A — 8080")
        b.wait(f"!document.querySelector(\"[data-ad-sel='t:{self.q3}']\")", 8)
        # "Autre…": free answer
        self.pick("l:nom-domaine")
        b.js(f"document.querySelector(\"{pane} [data-other]\").click()")
        b.js(f"document.querySelector(\"{pane} .q-reply input\").value = 'Oui, 3 ans'")
        b.js(f"document.querySelector(\"{pane} .q-reply\").requestSubmit()")
        b.wait("window.__sent.length === 3", 5)
        self.assertEqual(b.js("window.__sent")[-1], "Décision en attente nom-domaine (maestro) : Oui, 3 ans")
        b.wait(f"document.querySelector(\"{pane} .dx\")?.textContent.includes('Oui, 3 ans')", 5)  # the card stays, with these words
        self.assertTrue(b.js("!!document.querySelector(\"[data-ad-sel='l:nom-domaine']\")"))

        # The Producer closes the decisions and asks a new one: layout entries cleaned up (dec), the window
        # shows the new one (brought forward, not focused); q1 kept "sent"
        self.s.set_loops([loop("sauvegarde", "Garder les sauvegardes 30 ou 90 jours ?\nA : 30 jours\nB : 90 jours", recommendation="B"),
                          loop("nouvelle", "Nouvelle décision : on migre le NAS ?")])
        b.wait("!!document.querySelector(\"[data-ad-sel='l:nouvelle']\")", 10)
        lay = self.server_layout(lambda l: "nom-domaine" not in json.dumps(l) and "base-site" not in json.dumps(l), 15)
        self.assertNotIn("l:nom-domaine", lay["dec"]["seen"])
        self.assertIn(f"t:{self.q1}", lay["dec"]["sent"], "question de q1 répondue par sa décision : gardée « envoyée »")
        self.assertFalse(b.js(f"!!document.querySelector(\"[data-ad-sel='t:{self.q1}']\")"), "pas remontrée")
        self.assertEqual(b.js("window.__errs"), [])

    def test_reprise_par_maestro(self):
        """Worker question already shown, then taken up by Maestro in the registry (same task_id): its row becomes the
        registry one, the selection follows (decRekey), the window stays in place."""
        b = self.b
        self.load()
        q3 = f"t:{self.q3}"
        b.wait(f"!!document.querySelector(\"[data-ad-sel='{q3}']\")")
        self.pick(q3)
        b.js("window.__node = objs.get('ad'); window.__pos = [...pos.ad]")
        items = json.loads(self.s.loops.read_text())["items"]
        self.s.set_loops(items + [loop("port", "Port du serveur : je garde 8080 ?", task_id=self.q3, project="appli", recommendation="Oui")])
        b.wait("!!document.querySelector(\"[data-ad-sel='l:port']\")", 10)
        self.assertFalse(b.js(f"!!document.querySelector(\"[data-ad-sel='{q3}']\")"))
        self.assertEqual(b.js("wins.ad.sel"), "l:port", "sélection reprise")
        self.assertTrue(b.js("objs.get('ad') === window.__node && window.__node.isConnected"), "même fenêtre")
        self.assertEqual(b.js("[...pos.ad]"), b.js("window.__pos"))
        self.assertEqual(b.js("document.getElementById('c-pend').textContent.trim()"), "En attente (5)")
        b.wait("!!document.querySelector('.ad-pane .q-btns .key.hot')")
        self.assertEqual(b.js("[...document.querySelectorAll('.ad-pane .q-btns .key')].map((e) => e.textContent.trim())"),
                         ["Suivre la recommandation", "Répondre…", "Expliquer"])
        b.js("document.querySelector('.ad-pane .q-btns .key.hot').click()")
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

    def test_reponse_immediate(self):
        """Director's report of 2026-12-14: after an answer, only the left list moved; the pane waited for /api/send. An option:
        the decision leaves the pane at once, stays out while the send runs (state reads), comes back with a message if the
        send fails. « Autre… » (2026-12-31): the card stays, with the words sent; refused, they are still in the field."""
        b = self.b
        self.load()
        pane = "[data-obj='ad'] .ad-pane"
        row = "[data-ad-sel='l:nom-domaine']"
        b.wait(f"!!document.querySelector(\"{row}\")", 20)
        b.js(HOLD_SEND)
        self.pick("l:nom-domaine")
        n0 = b.js("document.getElementById('c-pend').textContent.trim()")
        b.js(f"document.querySelector(\"{pane} .q-btns .key.hot\").click()")
        # before /api/send answers: row and pane already moved on
        b.wait(f"!document.querySelector(\"{row}\")", 2)
        self.assertEqual(b.js("window.__held.length"), 1, "envoi encore en cours")
        self.assertNotEqual(b.js("wins.ad.sel"), "l:nom-domaine")
        self.assertFalse(b.js(f"document.querySelector(\"{pane}\").textContent.includes('Nom de domaine')"))
        self.assertNotEqual(b.js("document.getElementById('c-pend').textContent.trim()"), n0, "compteur à jour tout de suite")
        time.sleep(3)  # state reads during the send: not shown again (no flicker)
        self.assertFalse(b.js(f"!!document.querySelector(\"{row}\")"))
        # refused: back, selected, message
        b.js("window.__go(false)")
        b.wait(f"!!document.querySelector(\"{row}\") && wins.ad.sel === 'l:nom-domaine'", 3)
        self.assertIn("Réponse non envoyée", b.js("document.getElementById('toast').textContent"))
        self.assertNotRegex(b.js("document.getElementById('toast').textContent"), "zone de saisie|relecture")  # the card is back, not the text
        self.assertEqual(b.js("document.getElementById('c-pend').textContent.trim()"), n0)
        # « Autre… », refused: same card, words still in the field
        b.js(f"document.querySelector(\"{pane} [data-other]\").click()")
        b.js(f"(() => {{ const i = document.querySelector(\"{pane} .q-reply input\"); i.focus(); i.value = 'Oui, 3 ans'; }})()")
        b.js(f"document.querySelector(\"{pane} .q-reply\").requestSubmit()")
        b.wait("window.__held.length === 1", 3)
        self.assertTrue(b.js(f"!!document.querySelector(\"{row}\")"))
        b.js("window.__go(false)")
        b.wait("!sending && !qFlying.size", 3)
        self.assertEqual(b.js(f"document.querySelector(\"{pane} .q-reply input\").value"), "Oui, 3 ans")
        self.assertFalse(b.js(f"document.querySelector(\"{pane} .q-reply\").hidden"))
        self.assertNotRegex(b.js("document.getElementById('toast').textContent"), "revient dans")
        # accepted: the card stays and is still counted, with the words sent, field closed, choices usable, after the state reads too
        b.js(f"document.querySelector(\"{pane} .q-reply\").requestSubmit()")
        b.wait("window.__held.length === 1", 3)
        b.js("window.__go(true)")
        note = f"document.querySelector(\"{pane} .dx\")?.textContent"
        b.wait(f"{note}?.includes('Réponse envoyée, en attente') && {note}.includes('« Oui, 3 ans »')", 5)
        time.sleep(3)
        self.assertIn("« Oui, 3 ans »", b.js(note))
        self.assertTrue(b.js(f"document.querySelector(\"{row}\").textContent.includes('Réponse envoyée, en attente')"))
        self.assertTrue(b.js(f"document.querySelector(\"{pane} .q-reply\").hidden"))
        self.assertEqual(b.js(f"[...document.querySelectorAll(\"{pane} .q-btns button\")].filter((e) => e.disabled).length"), 0)
        self.assertEqual(b.js("document.getElementById('c-pend').textContent.trim()"), n0)
        self.assertEqual(b.js("window.__sent")[-2:], ["Décision en attente nom-domaine (maestro) : Oui, 3 ans"] * 2)
        # a choice made afterwards is an answer like any other: the card leaves
        b.js(f"document.querySelector(\"{pane} .q-btns .key.hot\").click()")
        b.wait("window.__held.length === 1", 3)
        b.js("window.__go(true)")
        b.wait(f"!document.querySelector(\"{row}\") && !decSending.size", 5)
        self.assertEqual(b.js("window.__errs"), [])

    def test_repondue_ailleurs(self):
        """Case of 2026-12-14: answered on the phone, the PC must neither show it again nor count it, without the 2 h
        limit; rewritten by the Producer, it is shown again once."""
        b = self.b
        self.load()
        row = "[data-ad-sel='l:nom-domaine']"
        b.wait(f"!!document.querySelector(\"{row}\")", 15)
        self.post_answered("l:nom-domaine")
        b.wait(f"!document.querySelector(\"{row}\")", 10)  # open page: the row leaves
        self.assertTrue(b.js("decSent('l:nom-domaine')"))
        b.js("Date.now = ((n) => () => n() + 3 * 3600e3)(Date.now)")  # 3 h later: still answered
        self.assertTrue(b.js("decSent('l:nom-domaine')"))
        self.assertNotIn("l:nom-domaine", b.js("pendCounts().items.filter((c) => !decSent(c.key)).map((c) => c.key)"))
        # other PC (reload): never shown
        self.load()
        b.wait("objs.has('ad')")
        time.sleep(3)
        self.assertFalse(b.js(f"!!document.querySelector(\"{row}\")"), "décision répondue remontrée")
        # the Producer rewrites it after the answer: counted again, shown again once
        items = [i for i in json.loads(self.s.loops.read_text())["items"] if i["id"] != "nom-domaine"]
        self.s.set_loops(items + [loop("nom-domaine", "Nom de domaine : 2 ans ou 5 ans ?")])
        b.wait(f"!!document.querySelector(\"{row}\")", 20)
        self.assertFalse(b.js("decSent('l:nom-domaine')"))
        self.server_layout(lambda lay: (lay.get("dec") or {}).get("reask", {}).get("l:nom-domaine"))
        self.assertEqual(b.js("window.__errs"), [])

    def test_reposee_meme_id_boutons_actifs(self):
        """Case of 2026-12-08 (`audit-reprise`): decision answered from here, then moved to `todo` by the Producer,
        then put back later under the same id (new text and options). In the page left open, its
        buttons must be active (before: greyed out, "Envoyé au Producer", until reload)."""
        b = self.b
        self.load()
        row = "[data-ad-sel='l:nom-domaine']"
        b.wait(f"!!document.querySelector(\"{row}\")")
        self.pick("l:nom-domaine")
        b.js("document.querySelector('.ad-pane .q-btns .key.hot').click()")  # Follow the recommendation
        b.wait("window.__sent.length === 1", 5)
        b.wait(f"!document.querySelector(\"{row}\")", 8)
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
        b.wait("objs.has('ad')", 5)
        self.pick("l:nom-domaine")
        b.wait("wins.ad?.sel === 'l:nom-domaine' && !!document.querySelector('.ad-pane .bv-opt')", 5)
        self.assertEqual(b.js("[...document.querySelectorAll('.ad-pane .bv-opt, .ad-pane .bv-foot button')].filter((e) => e.disabled).length"), 0, "boutons grisés")
        self.assertFalse(b.js("!!document.querySelector('.ad-pane .q-sent')"), "« Envoyé au Producer » d'une ancienne réponse")
        b.js("document.querySelector('.ad-pane [data-send-pick]').click()")
        b.wait("window.__sent.length === 2", 5)
        self.assertEqual(b.js("window.__sent[1]"), "Décision en attente nom-domaine (maestro) : A — Oui, maintenant")
        self.assertEqual(b.js("window.__errs"), [])

    def rewrite(self, id_, question, **kw):
        """Registry rewritten in one go: same id, still open (the card never leaves the list)."""
        items = json.loads(self.s.loops.read_text())["items"]
        self.s.set_loops([loop(id_, question, **kw) if i["id"] == id_ else i for i in items])

    def usable(self, key):
        """The card is back in the window: row there, no button greyed, no "sent"."""
        self.b.wait(f"!!document.querySelector(\"[data-ad-sel='{key}']\")", 15)
        self.pick(key)
        self.assertEqual(self.b.js("[...document.querySelectorAll('.ad-pane .ad-one button')].filter((e) => e.disabled).length"), 0, "boutons grisés")
        self.assertFalse(self.b.js("!!document.querySelector('.ad-pane .q-sent')"), "réponse d'avant encore affichée")

    def test_reecrite_sans_changer_le_texte(self):
        """Case of 2026-12-23: card kept open under the same id, only a description and the recommended option changed.
        The server gives it back (other `dsig`); its buttons stayed greyed until a reload."""
        b = self.b
        self.load()
        b.wait("!!document.querySelector(\"[data-ad-sel='l:base-site']\")", 15)
        self.pick("l:base-site")
        b.js("document.querySelector('.ad-pane [data-send-pick]').click()")
        b.wait("window.__sent.length === 1 && !document.querySelector(\"[data-ad-sel='l:base-site']\")", 8)
        self.rewrite("base-site", "Base du site : SQLite ou Postgres ?", task_id=self.q1, project="site-web",
                     options=[{"label": "SQLite", "description": "un fichier"}, {"label": "Postgres", "description": "déjà installé"}], recommended=1)
        self.usable("l:base-site")
        b.js("document.querySelector('.ad-pane [data-send-pick]').click()")
        b.wait("window.__sent.length === 2", 5)
        self.assertTrue(b.js("window.__sent[1]").endswith("B — Postgres"))
        self.assertEqual(b.js("window.__errs"), [])

    def test_repondue_deux_fois_marque_perdue(self):
        """Answered, rewritten, answered again, and the second mark does not reach the server (it still says `reasked`
        for the first one): the card came back greyed. It stays out, and comes back usable once rewritten."""
        b = self.b
        self.load()
        row = "[data-ad-sel='l:nom-domaine']"
        b.wait(f"!!document.querySelector(\"{row}\")", 15)
        self.pick("l:nom-domaine")
        b.js("document.querySelector('.ad-pane .q-btns .key.hot').click()")
        b.wait(f"window.__sent.length === 1 && !document.querySelector(\"{row}\")", 8)
        self.rewrite("nom-domaine", "Nom de domaine : 2 ans ou 5 ans ?", options=["2 ans", "5 ans"], recommended=0)
        self.usable("l:nom-domaine")
        b.js("""(() => { const f = window.fetch; window.__marks = 0; window.fetch = (u, o) => {
          if (u !== '/api/decision/answered') return f(u, o);
          window.__marks++; return Promise.resolve(new Response('{"error":"disque plein"}', {status: 503})); }; })()""")
        b.js("document.querySelector('.ad-pane [data-send-pick]').click()")
        b.wait("window.__sent.length === 2 && window.__marks > 0", 5)
        b.js("window.__d = D")
        b.wait("D !== window.__d", 10)
        b.js("window.__d = D")
        b.wait("D !== window.__d && decRow('l:nom-domaine').reasked", 10)
        self.assertFalse(b.js(f"!!document.querySelector(\"{row}\")"), "carte répondue revenue grisée")
        self.rewrite("nom-domaine", "Nom de domaine : quel bureau d'enregistrement ?", options=["Le même", "Un autre"], recommended=0)
        self.usable("l:nom-domaine")
        self.assertEqual(b.js("window.__errs"), [])

    def test_reponses_rapides(self):
        """Several answers in a row while a send still runs: the second is refused and its card comes back usable; a card
        rewritten during its own send comes back usable; a double click never answers the next decision."""
        b = self.b
        self.load()
        b.wait("document.querySelectorAll(\"[data-obj='ad'] .ad-row\").length === 5", 20)
        b.js(HOLD_SEND)
        self.pick("l:sauvegarde")
        b.js("document.querySelector('.ad-pane [data-send-pick]').click()")
        self.pick("l:nom-domaine")
        b.js("document.querySelector('.ad-pane .q-btns .key.hot').click()")  # refused: a send is running
        self.usable("l:nom-domaine")
        self.assertEqual(b.js("window.__sent.length"), 1)
        self.rewrite("sauvegarde", "Garder les sauvegardes 60 ou 120 jours ?\nA : 60 jours\nB : 120 jours", recommendation="A")
        b.wait("decRow('l:sauvegarde').question.includes('120')", 10)
        b.js("window.__go(true)")
        b.wait("!sending && !decSending.size", 5)
        self.usable("l:sauvegarde")
        # double click: the first click sends, the second lands on the decision that took its place
        self.pick("l:nom-domaine")
        b.js("document.querySelector('.ad-pane .q-btns .key.hot').dispatchEvent(new MouseEvent('click', {bubbles: true, detail: 1}))")
        b.js("window.__go(true)")
        b.wait("!sending && !decSending.size && !!document.querySelector('.ad-pane [data-ans], .ad-pane [data-send-pick]')", 5)
        n = b.js("window.__sent.length")
        b.js("document.querySelector('.ad-pane [data-ans], .ad-pane [data-send-pick]').dispatchEvent(new MouseEvent('click', {bubbles: true, detail: 2}))")
        self.assertEqual((n, b.js("window.__sent.length"), b.js("decSending.size")), (2, 2, 0))
        self.assertEqual(b.js("window.__errs"), [])

    def phone_open(self, key):
        """Phone: panel "To decide", then the card of this decision."""
        b = self.b
        if b.js("document.getElementById('ph-sheet').hidden"):
            b.js("document.getElementById('ph-q').click()")
        elif b.js("phStack.at(-1) === 'decision'"):
            b.js("document.getElementById('ph-back').click()")
        b.wait(f"!!document.querySelector(\"#ph-body [data-ad-sel='{key}']\")", 10)
        b.js(f"document.querySelector(\"#ph-body [data-ad-sel='{key}']\").click()")
        b.wait(f"!!document.querySelector(\"#ph-body [data-card='{key}']\")", 5)

    def test_telephone_double_appui(self):
        """Phone: the card leaves as soon as it is answered; a second tap lands on the next card, sends nothing and
        announces no failure."""
        b = self.b
        self.load(390, 844, mobile=True)
        b.wait("document.getElementById('ph-q').hidden === false")
        b.js(HOLD_SEND)
        self.phone_open("l:sauvegarde")
        opt = "document.querySelector(\"#ph-body [data-card='l:sauvegarde'] [data-send-pick]\")"
        b.js(f"{opt}.click(); document.querySelector('#ph-body [data-ans], #ph-body [data-send-pick]').click()")
        self.assertEqual(b.js("[...decSending]"), ["l:sauvegarde"])
        self.assertFalse(b.js(f"!!{opt}"), "carte encore affichée pendant l'envoi")
        self.assertNotIn("non envoyée", b.js("document.getElementById('toast').textContent"))
        b.js("window.__go(true)")
        b.wait("!decSending.size", 5)
        self.assertFalse(b.js(f"!!{opt}"))
        self.assertEqual(b.js("window.__sent.length"), 1)
        self.assertEqual(b.js("window.__errs"), [])

    def test_telephone_fiche_repondue_part(self):
        """Phone, report of 2026-12-23: an answered card stayed in the list, greyed. Option refused = back with a
        message; accepted = gone; answered on another device = gone; the last one = « Plus rien à décider »."""
        b = self.b
        self.load(390, 844, mobile=True)
        b.wait("document.getElementById('ph-q').hidden === false")
        b.js(HOLD_SEND)
        card = "document.querySelector(\"#ph-body [data-card='l:nom-domaine']\")"
        self.phone_open("l:nom-domaine")
        self.assertRegex(b.js("document.getElementById('ph-title').textContent"), r"^\d sur 5$")
        self.assertEqual(b.js("document.getElementById('ph-back-t').textContent"), "À décider")
        b.js(f"{card}.querySelector('.q-btns .key.hot').click()")
        b.wait(f"!{card} && window.__held.length === 1", 2)
        b.js("window.__go(false)")
        b.wait(f"!!{card}", 3)
        time.sleep(0.5)  # longer than DBL_TAP_MS
        self.assertIn("Réponse non envoyée", b.js("document.getElementById('toast').textContent"))
        self.assertNotRegex(b.js("document.getElementById('toast').textContent"), "zone de saisie|relecture")  # the card is back, not the text
        b.js(f"{card}.querySelector('.q-btns .key.hot').click()")
        b.js("window.__go(true)")
        b.wait(f"!{card} && !decSending.size", 3)
        self.assertEqual(b.js("document.getElementById('q-title').textContent.trim()"), "4 à décider")
        self.assertTrue(b.js("!!document.querySelector('#ph-body [data-card]')"), "la suivante prend la place")
        self.assertRegex(b.js("document.getElementById('ph-title').textContent"), r"^\d sur 4$")
        self.phone_open("l:sauvegarde")
        self.post_answered("l:sauvegarde")
        b.wait("!document.querySelector(\"#ph-body [data-card='l:sauvegarde']\")", 10)
        self.assertFalse(b.js(f"!!{card}"), "revenue après une lecture")
        b.js("for (const c of decItems()) decSending.add(c.key); qRender()")  # all the others leave
        self.assertIn("Plus rien à décider", b.js("document.getElementById('questions').textContent"))
        self.assertEqual(b.js("document.querySelectorAll('#ph-body .bv').length"), 0)
        self.assertEqual(b.js("window.__errs"), [])

    def test_retour_au_premier_plan(self):
        """Hidden page = one reading every 15 s; shown again = read at once, and still one loop only."""
        b = self.b
        self.load(390, 844, mobile=True)
        b.js("""(() => { window.__n = 0; const f = window.fetch; window.fetch = (u, o) => { if (u === '/api/state') window.__n++; return f(u, o); };
          window.__hide = (h) => { Object.defineProperty(document, 'hidden', {value: h, configurable: true}); document.dispatchEvent(new Event('visibilitychange')); }; })()""")
        b.js("window.__hide(true)")
        time.sleep(4)  # the reading already planned is done, the next one is 15 s away
        n = b.js("window.__n")
        self.assertLessEqual(n, 1)
        b.js("window.__hide(false)")
        b.wait(f"window.__n === {n + 1}", 1)
        for _ in range(3):
            b.js("window.__hide(true); window.__hide(false)")
        n = b.js("window.__n")
        time.sleep(6.5)
        self.assertLessEqual(b.js("window.__n") - n, 4, "plusieurs boucles de lecture")
        self.assertEqual(b.js("window.__errs"), [])

    def test_telephone(self):
        b = self.b
        self.load(390, 844, mobile=True)
        b.wait("document.getElementById('ph-q').hidden === false")
        time.sleep(2.5)
        self.assertEqual(b.js("document.querySelectorAll('.adwin, .dwin').length"), 0, "pas de fenêtres flottantes")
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
        self.assertEqual(b.js("document.getElementById('ph-title').textContent"), "À décider")
        self.assertEqual(b.js("document.querySelectorAll('#ph-body .ad-row').length"), 5)
        self.assertEqual(b.js("document.getElementById('q-title').textContent.trim()"), "5 à décider")
        self.assertEqual(b.js("document.querySelectorAll(\"#ph-body [data-ad-sel='t:%s']\").length" % self.q1), 0, "pas de doublon")
        self.assertEqual(b.js("document.documentElement.scrollWidth <= 390"), True)
        b.settle()  # end of the panel animation
        self.shot("decisions-telephone.png")
        self.phone_open("l:sauvegarde")
        b.settle()
        self.shot("decisions-telephone-fiche.png")
        b.js("document.querySelector('#ph-body [data-send-pick]').click()")
        b.wait("window.__sent.length === 1", 5)
        self.assertEqual(b.js("window.__sent[0]"), "Décision en attente sauvegarde (maestro) : B — 90 jours")
        b.wait("document.querySelector('#ph-q b').textContent === '4'", 5)
        self.assertEqual(b.js("adGroups().singles.length"), 4)
        b.js("document.getElementById('ph-back').click()")
        b.wait("document.querySelectorAll('#ph-body .ad-row').length === 4", 5)  # fiche répondue hors de la liste
        self.assertEqual(b.js("document.getElementById('q-title').textContent.trim()"), "4 à décider")
        self.assertIsNone(self.s.layout_of("desktop"), "le téléphone ne touche pas la disposition des PC")
        if SHOTS:
            b.js("document.getElementById('theme-btn').click()")
            b.settle()
            self.shot("decisions-telephone-2.png")
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
