"""Desk: "To decide" window in two panes with chantiers, picture choice, "To do" window, gallery of images
(docs/registry-desk.md). End to end in headless Chromium driven by CDP (tools of test_layout.py): test app.py on a free
port, fake registry / files / transcript in a temporary folder; send to the Producer (/api/send) intercepted in the page.
Screenshots: MAESTRO_SHOTS=<folder> records chantiers-*.png (PC and phone).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_chantiers_ui"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr)
import base64
import json
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server, loop, make_task, FAKE_SEND)
from test_chantiers import PNG  # noqa: E402  (1 x 1 picture)

SHOTS = os.environ.get("MAESTRO_SHOTS")
CH = "pont-v2"


def decisions():
    return [
        td.loop("couleur", "Couleur du pont ?", chantier=CH, chantier_titre="Pont v2", project="jeu",
                options=[{"label": "Rouge", "image": "h:pont/rouge.png"}, {"label": "Bleu", "image": "h:pont/bleu.png"},
                         {"label": "Vert", "image": "h:pont/absent.png"}], recommended=1),
        td.loop("portee", "Portée du pont : 40 m ou 60 m ?", chantier=CH, chantier_titre="Pont v2", project="jeu",
                options=[{"label": "40 m", "description": "moins cher"}, {"label": "60 m", "description": "plus beau"}], recommended=0),
        td.loop("nom", "Nom du pont ?", chantier=CH, chantier_titre="Pont v2", project="jeu"),
        td.loop("seule", "Renouveler le nom de domaine ?", recommendation="Oui, pour 2 ans"),
        td.loop("test-pont", "Tester le pont en jeu", kind="action", chantier=CH, chantier_titre="Pont v2", project="jeu",
                label="Tester le pont", steps=["Ouvrir la scène Pont", "Traverser à pied puis en voiture", "Noter les accrocs"]),
        td.loop("sauvegarde", "Brancher le disque de sauvegarde", kind="action", project="maison", steps=["Brancher", "Lancer la copie"]),
    ]


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestChantiers(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        files = self.s.home / "files" / "pont"
        files.mkdir(parents=True)
        for n in ("rouge.png", "bleu.png", "photo1.png", "photo2.png", "photo3.png"):
            (files / n).write_bytes(PNG)
        self.s.set_loops(decisions())
        self.tr = Path(self.s.env["MAESTRO_TRANSCRIPTS"]) / "sess.jsonl"
        self.n = 0
        self.say("user", "Bonjour", -600)
        self.say("assistant", "Bonjour.", -590)
        td.make_task(self.s.home, 1, "Fait.")
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="chantiers-cdp-")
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

    def load(self, w=1600, h=1000, mobile=False):
        b = self.b
        b.screen(w, h, mobile)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''", 20)
        b.wait("document.getElementById('net-led').className.includes('led-t')", 20)
        b.js(td.FAKE_SEND)
        b.js("window.__errs = window.__errs || []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")

    def shot(self, name, sel=None):
        if not SHOTS:
            return
        time.sleep(0.5)
        if sel:
            self.b.js(f"(() => {{ const id = document.querySelector({json.dumps(sel)}).dataset.obj; fit(rectOf(id), 1, true); }})()")
            time.sleep(0.6)
        data = self.b.page("Page.captureScreenshot", format="png")["data"]
        Path(SHOTS, name).write_bytes(base64.b64decode(data))

    def state(self):
        with urllib.request.urlopen(self.s.base + "/api/state", timeout=10) as r:
            return {l["id"]: l for l in json.loads(r.read())["open_loops"]}

    def answered(self, lid, timeout=10):
        """Mark of the answer on the server: posted by the page after the send, so after the texts it shows at once."""
        end = time.monotonic() + timeout
        while not self.state()[lid]["answered_at"]:
            self.assertLess(time.monotonic(), end, f"{lid}: no answered mark on the server")
            time.sleep(0.1)

    def test_a_decider_chantier(self):
        b = self.b
        self.load()
        b.wait("!!document.querySelector(\"[data-obj='ad']\")", 20)  # opened by itself, once
        self.assertEqual(b.js("document.querySelectorAll('.adwin:not(.afwin)').length"), 1, "une seule fenêtre")
        self.assertEqual(b.js("document.querySelector(\"[data-obj='ad'] .ad-kind\").textContent"), "À décider · 4")
        self.assertEqual(b.js("document.getElementById('c-pend').textContent.trim()"), "4 en attente", "les choses à faire n'y sont pas")
        # left: CHANTIERS (Pont v2, 3) then SEULES (seule)
        self.assertEqual(b.js("[...document.querySelectorAll('.ad-list .ad-sec')].map((e) => e.textContent)"), ["Chantiers", "Seules"])
        self.assertEqual(b.js("[...document.querySelectorAll('.ad-list .ad-row')].map((e) => e.dataset.adSel)"), ["c:pont-v2", "l:seule"])
        self.assertEqual(b.js("document.querySelector(\"[data-ad-sel='c:pont-v2'] .ad-row-n\").textContent"), "3")
        b.js("document.querySelector(\"[data-ad-sel='c:pont-v2']\").click()")
        b.wait("document.querySelectorAll('.ad-pane .ad-blk').length === 3")
        self.assertTrue(b.js("document.querySelector(\"[data-ad-sel='c:pont-v2']\").classList.contains('on')"))
        # recommended preselected; pictures for "couleur"; "nom" (no option, no reco) left pending by default
        self.assertTrue(b.js("document.querySelector(\"[data-blk='l:portee'] [data-adpick='A — 40 m']\").checked"))
        self.assertEqual(b.js("document.querySelectorAll(\"[data-blk='l:couleur'] .bv-opt\").length"), 3)
        self.assertTrue(b.js("document.querySelector(\"[data-blk='l:couleur'] .bv-opt.on .bv-l\").textContent === 'Bleu'"))
        self.assertTrue(b.js("document.querySelector(\"[data-blk='l:nom']\").classList.contains('off')"))
        self.assertEqual(b.js("document.querySelector('.ad-count').textContent"), "2 cochées · 1 laissées en attente")
        self.assertIn("À faire liées : 1", b.js("document.querySelector('.ad-todo-link').textContent"))
        self.assertIn("Il manque l'image de C.", b.js("document.querySelector(\"[data-blk='l:couleur'] .bv-warn\").textContent"))
        self.shot("chantiers-a-decider-chantier.png", "[data-obj='ad']")
        # choose Rouge (picture) and 60 m, then validate: ONE message, one line per decision
        b.js("document.querySelector(\"[data-blk='l:couleur'] [data-adpick='A — Rouge']\").click()")
        b.js("document.querySelector(\"[data-blk='l:portee'] [data-adpick='B — 60 m']\").click()")
        b.js("document.querySelector('[data-ad-send]').click()")
        b.wait("window.__sent.length === 1", 5)
        self.assertEqual(b.js("window.__sent[0]"), "Chantier pont-v2, 2 décisions :\n"
                         "· Décision en attente couleur (jeu) : A — Rouge\n· Décision en attente portee (jeu) : B — 60 m")
        # at once, no confirmation step: "nom" stays, alone in its chantier
        b.wait("document.querySelectorAll('.ad-pane .ad-blk').length === 1", 2)
        self.assertFalse(b.js("!!document.querySelector('.ad-pane .dwin-ok')"))
        for _ in range(30):  # answered marks on the server (every browser), posted once the send succeeded
            st = self.state()
            if st["couleur"]["answered_at"] and st["portee"]["answered_at"]:
                break
            time.sleep(0.2)
        self.assertTrue(st["couleur"]["answered_at"] and st["portee"]["answered_at"])
        self.assertIsNone(st["nom"]["answered_at"])
        self.assertEqual(b.js("document.getElementById('c-pend').textContent.trim()"), "2 en attente")
        # "Other…" free answer for "nom", sent with Enter
        b.js("document.querySelector(\"[data-blk='l:nom'] [data-adpick='@other@']\").click()")
        b.js("(() => { const i = document.querySelector(\"[data-blk='l:nom'] [data-adother]\"); i.focus(); i.value = 'Pont des Brumes'; i.dispatchEvent(new Event('input', {bubbles: true})); })()")
        b.js("document.querySelector('[data-ad-send]').click()")
        b.wait("window.__sent.length === 2", 5)
        self.assertEqual(b.js("window.__sent[1]"), "Chantier pont-v2, 1 décision :\n· Décision en attente nom (jeu) : Pont des Brumes")
        # words of one's own: the block stays, with them, out of the next batch; it leaves once the Producer closes the item
        b.wait("document.querySelector(\"[data-blk='l:nom'] .dx\")?.textContent.includes('Pont des Brumes')", 5)
        self.assertTrue(b.js("document.querySelector(\"[data-blk='l:nom']\").classList.contains('off') && document.querySelector('[data-ad-send]').disabled"))
        self.assertEqual(b.js("document.getElementById('c-pend').textContent.trim()"), "2 en attente")
        self.s.set_loops([dict(i, status="done") if i["id"] == "nom" else i for i in json.loads(self.s.loops.read_text())["items"]])
        # the single decision: existing card (buttons, Other…, Répondre…)
        b.wait("document.querySelector(\"[data-ad-sel='l:seule']\")?.classList.contains('on')", 10)
        b.wait("!!document.querySelector('.ad-pane .ad-one .bv')", 5)
        self.shot("chantiers-a-decider-seule.png", "[data-obj='ad']")
        b.js("document.querySelector('.ad-pane .q-btns .key.hot').click()")
        b.wait("window.__sent.length === 3", 5)
        self.assertEqual(b.js("window.__sent[2]"), "Décision en attente seule (maestro) : je suis ta recommandation.")
        b.wait("!!document.querySelector('.ad-pane .ad-all')", 2)  # nothing left: a message until the window goes
        self.assertIn("Plus rien à décider", b.js("document.querySelector('.ad-pane .ad-all').textContent"))
        time.sleep(4)  # still there a few seconds later (DEC_EMPTY_MS): not a dry closing
        self.assertTrue(b.js("!!document.querySelector(\"[data-obj='ad'] .ad-all\")"))
        b.wait("!document.querySelector(\"[data-obj='ad']\")", 20)  # then the window goes
        for _ in range(30):  # the layout reaches the server a moment after the window closes
            lay = td.Server.layout_of(self.s)
            if "ad" not in lay["wins"]:
                break
            time.sleep(0.3)
        self.assertNotIn("ad", lay["wins"])
        self.assertFalse([k for k in lay["wins"] if k.startswith("d:")])
        self.assertEqual(b.js("window.__errs"), [])

    def test_suivre_les_recommandations(self):
        b = self.b
        self.load()
        b.wait("!!document.querySelector(\"[data-ad-sel='c:pont-v2']\")", 20)
        b.js("document.querySelector(\"[data-ad-sel='c:pont-v2']\").click()")
        b.wait("!!document.querySelector('[data-ad-reco]')")
        b.js("document.querySelector('[data-ad-reco]').click()")
        b.wait("window.__sent.length === 1", 5)
        self.assertEqual(b.js("window.__sent[0]"), "Chantier pont-v2, 2 décisions :\n"
                         "· Décision en attente couleur (jeu) : B — Bleu\n· Décision en attente portee (jeu) : A — 40 m")
        self.assertEqual(b.js("window.__errs"), [])

    def test_choix_en_images(self):
        b = self.b
        self.s.set_loops([td.loop("couleur", "Couleur du pont ?", project="jeu",
                                  options=[{"label": "Rouge", "image": "h:pont/rouge.png"}, {"label": "Bleu", "image": "h:pont/bleu.png"},
                                           {"label": "Vert", "image": "h:pont/absent.png"}], recommended=1)])
        self.load()
        b.wait("document.querySelectorAll(\"[data-obj='ad'] .bv-opt\").length === 3", 20)
        self.assertEqual(b.js("document.querySelector('.ad-pane .bv-opt.on .bv-l').textContent"), "Bleu", "recommandé présélectionné")
        self.assertIn("recommandé", b.js("document.querySelector('.ad-pane .bv-opt.on .bv-rec').textContent"))
        b.wait("document.querySelectorAll('.ad-pane .bv-cell img').length === 2 && [...document.querySelectorAll('.ad-pane .bv-cell img')].every((i) => i.complete)", 10)
        b.js("document.querySelector(\".ad-pane [data-bv-pick='C — Vert']\").click()")
        self.assertEqual(b.js("document.querySelector('.ad-pane .bv-empty').innerText.split('\\n').filter(Boolean)"), ["C · Vert", "Pas d'image fournie"])
        self.assertNotIn("rouge.png", b.js("document.querySelector('.ad-pane').innerHTML"), "chemin jamais envoyé au navigateur")
        self.assertLessEqual(b.js("document.querySelector('.ad-pane .bv-stage').offsetHeight"), 460, "square picture: kept inside the window")
        b.js("document.querySelector(\".ad-pane [data-bv-pick='A — Rouge']\").click()")
        b.wait("document.querySelector('.ad-pane .bv-choice').textContent === 'Ton choix : A · Rouge'", 5)
        self.assertEqual(b.js("window.__sent.length"), 0, "choisir n'envoie rien")
        self.shot("chantiers-choix-images.png", "[data-obj='ad']")
        # enlarge: viewer with ‹ › between the options that have a picture
        b.js("document.querySelector('.ad-pane .bv-zoom').click()")
        b.wait("!document.getElementById('lb').hidden")
        self.assertEqual(b.js("document.getElementById('lb-count').textContent"), "1 / 2")
        b.js("lbClose()")
        b.js("document.querySelector('.ad-pane [data-send-pick]').click()")
        b.wait("window.__sent.length === 1", 5)
        self.assertEqual(b.js("window.__sent[0]"), "Décision en attente couleur (jeu) : A — Rouge")
        self.assertEqual(b.js("window.__errs"), [])

    def test_choix_mixtes(self):
        # one option only has a picture: shown above, the options over the whole width, no empty frame
        b = self.b
        self.s.set_loops([td.loop("couleur", "Couleur du pont ?", project="jeu",
                                  options=[{"label": "Rouge", "description": "Comme la maquette", "image": "h:pont/rouge.png"},
                                           {"label": "Bleu", "description": "Plus calme"}, {"label": "Vert", "description": "Discret"}], recommended=1)])
        self.load()
        b.wait("document.querySelectorAll(\"[data-obj='ad'] .bv-opt\").length === 3", 20)
        self.assertEqual(b.js("document.querySelectorAll('.ad-pane .bv-proofs img').length"), 1)
        self.assertEqual(b.js("document.querySelector('.ad-pane .bv-proofs .bv-cap').textContent"), "A · Rouge")
        self.assertEqual(b.js("document.querySelectorAll('.ad-pane .bv-cols, .ad-pane .bv-empty, .ad-pane .bv-warn').length"), 0)
        self.assertEqual(b.js("[...document.querySelectorAll('.ad-pane .bv-d')].map((e) => e.textContent)"), ["Comme la maquette", "Plus calme", "Discret"])
        self.shot("chantiers-choix-mixtes.png", "[data-obj='ad']")
        self.assertEqual(b.js("window.__errs"), [])

    def test_a_faire(self):
        b = self.b
        self.load()
        b.wait("!document.getElementById('c-todo').hidden", 20)
        self.assertEqual(b.js("document.getElementById('c-todo').textContent.trim()"), "2 à faire")
        time.sleep(2.5)
        self.assertFalse(b.js("!!document.querySelector(\"[data-obj='af']\")"), "jamais ouverte toute seule")
        b.js("document.getElementById('c-todo').click()")
        b.wait("!!document.querySelector(\"[data-obj='af'] .af-steps\")")
        self.assertEqual(b.js("[...document.querySelectorAll('.afwin .af-ch')].map((e) => e.textContent)"), ["Pont v2"])
        self.assertEqual(b.js("[...document.querySelectorAll('.afwin .ad-row b')].map((e) => e.textContent)"), ["Tester le pont", "Brancher le disque de sauvegarde"])
        self.assertEqual(b.js("document.querySelector(\"[data-af-sel='test-pont'] .ad-row-n\").textContent"), "0/3")
        # steps ticked: shared (server)
        b.js("document.querySelector(\".afwin [data-step='1']\").click()")
        b.wait("document.querySelector(\"[data-af-sel='test-pont'] .ad-row-n\").textContent === '1/3'", 5)
        for _ in range(30):
            if self.state()["test-pont"].get("steps_done") == [1]:
                break
            time.sleep(0.2)
        self.assertEqual(self.state()["test-pont"]["steps_done"], [1])
        # linked decisions of the chantier
        self.assertIn("3 décisions", b.js("document.querySelector('.afwin .af-link').textContent"))
        self.shot("chantiers-a-faire.png", "[data-obj='af']")
        b.js("document.querySelector('.afwin .af-link').click()")
        b.wait("wins.ad?.sel === 'c:pont-v2'", 5)
        # a question, then done
        b.js("document.querySelector('.afwin [data-af-ask]').click()")
        self.champ_question()
        b.js("document.querySelector('.afwin .af-ask textarea').value = 'En voiture aussi ?'")
        b.js("document.querySelector('.afwin .af-ask').requestSubmit()")
        b.wait("window.__sent.length === 1", 5)
        self.assertEqual(b.js("window.__sent[0]"), "Question sur test-pont (jeu) : En voiture aussi ?")
        b.js("document.querySelector('.afwin [data-af-done]').click()")
        b.wait("window.__sent.length === 2", 5)
        self.assertEqual(b.js("window.__sent[1]"), "Fait : test-pont (jeu) — Tester le pont")
        b.wait("document.getElementById('c-todo').textContent.trim() === '1 à faire'", 5)
        self.answered("test-pont")
        # drop the other one: "Drop…" reveals the why, nothing sent before "Confirm the drop"
        b.wait("!!document.querySelector('.afwin [data-af-drop]')", 5)
        b.js("document.querySelector('.afwin [data-af-drop]').click()")
        b.wait("!document.querySelector('.afwin .af-drop').hidden", 5)
        self.assertEqual(b.js("window.__sent.length"), 2)
        b.js("document.querySelector('.afwin .af-drop textarea').value = 'Plus de disque'")
        b.js("document.querySelector('.afwin .af-drop').requestSubmit()")
        b.wait("window.__sent.length === 3", 5)
        self.assertEqual(b.js("window.__sent[2]"), "Abandon : sauvegarde (maison) — Brancher le disque de sauvegarde · Pourquoi : Plus de disque")
        self.answered("sauvegarde")
        b.wait("document.getElementById('c-todo').textContent.trim() === '0 à faire'", 5)
        # fold: stays open, bar only
        b.js("document.querySelector(\"[data-obj='af'] .win-min\").click()")
        b.wait("wins.af.min === true")
        self.assertEqual(b.js("window.__errs"), [])

    def champ_question(self):
        """Multi-line field with microphone: grows then scrolls, mic inside, normal button, Shift+Enter, draft kept."""
        b = self.b
        ta = "document.querySelector('.afwin .af-ask textarea')"
        inside = ("(() => { const f = document.querySelector('.afwin .af-ask textarea').getBoundingClientRect(), "
                  "m = document.querySelector('.afwin .af-ask .mic'); if (m.hidden) return true; const r = m.getBoundingClientRect(); "
                  "const t = document.querySelector('.afwin .af-ask textarea'), k = f.width / t.offsetWidth; " # the world is zoomed
                  "return r.top >= f.top && r.bottom <= f.bottom && r.right <= f.right && "
                  "r.left >= f.right - parseFloat(getComputedStyle(t).paddingRight) * k - 1; })()")
        height = f"{ta}.offsetHeight"
        typed = lambda v: b.js(f"(() => {{ const t = {ta}; t.value = {json.dumps(v)}; t.dispatchEvent(new Event('input', {{bubbles: true}})); }})()")
        one = b.js(height)
        self.assertTrue(b.js(inside), "microphone dans le champ, à côté du texte")
        self.assertEqual(b.js("getComputedStyle(document.querySelector('.afwin .af-ask>.key')).height"), "40px")
        typed("ligne\n" * 5)
        self.assertGreater(b.js(height), one)
        typed("ligne\n" * 40)
        self.assertLessEqual(b.js(height), 220)
        self.assertTrue(b.js(f"{ta}.scrollHeight > {ta}.clientHeight"), "au-delà : défilement")
        self.assertTrue(b.js(inside))
        key = lambda shift: b.js(f"{ta}.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter', shiftKey: {shift}, bubbles: true, cancelable: true}}))")
        self.assertTrue(key("true"), "Maj+Entrée : à la ligne, rien d'envoyé")
        typed("Brouillon\ngardé")
        b.js(f"{ta}.blur()") # a focused field freezes the pane
        b.js("document.querySelector('.afwin [data-af-ask]').click()")
        b.js("document.querySelector('.afwin [data-af-ask]').click()")
        self.assertEqual(b.js(f"{ta}.value"), "Brouillon\ngardé")
        typed("")
        self.assertFalse(key("false"), "Entrée prise par le champ")
        self.assertEqual(b.js("window.__sent.length"), 0, "champ vide : rien")

    def mouse(self, x0, y0, x1, y1, steps=8):
        """Real mouse (CDP): press at (x0, y0), move to (x1, y1), release (a click when both are equal)."""
        b = self.b
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0, y=y0)
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=x0, y=y0, button="left", clickCount=1, buttons=1)
        for k in range(1, steps + 1):
            b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0 + (x1 - x0) * k / steps, y=y0 + (y1 - y0) * k / steps,
                   button="left", buttons=1)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=x1, y=y1, button="left", clickCount=1, buttons=0)
        time.sleep(0.4)

    def center(self, sel):
        r = self.b.js(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }})()")
        return r[0] + r[2] / 2, r[1] + r[3] / 2

    def click_at(self, sel):
        x, y = self.center(sel)
        self.mouse(x, y, x, y)

    def test_a_faire_texte(self):
        # steps: text selectable, only the box ticks the step, commands copiable (inline code, block + copy button, line breaks)
        b = self.b
        self.s.set_loops([td.loop("serveur", "Lancer le serveur", kind="action", project="jeu", steps=[
            "Ouvrir un terminal\npuis aller dans `~/jeu`", "Lancer :\n```\n./serveur --port 8080\n./client\n```"])])
        self.load()
        b.wait("!document.getElementById('c-todo').hidden", 20)
        b.js("document.getElementById('c-todo').click()")
        b.wait("document.querySelectorAll('.afwin .af-st').length === 2")
        b.js("fit(rectOf('af'), 1, true)")
        time.sleep(0.6)
        st = ".afwin .af-st"
        self.assertEqual(b.js(f"document.querySelector('{st}').innerText"), "Ouvrir un terminal\npuis aller dans ~/jeu", "retour à la ligne gardé")
        self.assertEqual(b.js(f"document.querySelector('{st} code').textContent"), "~/jeu")
        self.assertEqual(b.js(f"document.querySelector('{st} .cb pre').textContent"), "./serveur --port 8080\n./client")
        self.assertEqual(b.js(f"getComputedStyle(document.querySelector('{st}')).userSelect"), "text")
        ticked = "[...document.querySelectorAll('.afwin [data-step]')].map((c) => c.checked)"
        # a click on the text ticks nothing
        r = b.js(f"(() => {{ const r = document.querySelector('{st} p').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }})()")
        x, y, w, h = r
        self.mouse(x + 20, y + 8, x + 20, y + 8)
        self.assertEqual(b.js(ticked), [False, False])
        # a drag selects the text (the window does not move) and ticks nothing
        self.mouse(x + 2, y + 8, x + w - 2, y + h - 4)
        self.assertIn("terminal", b.js("getSelection().toString()"))
        self.assertEqual(b.js(ticked), [False, False])
        self.assertEqual(b.js("document.querySelectorAll('.afwin .af-step.on').length"), 0)
        # copy: inline code by a click, the block by its button (clipboard stubbed); the selection above covers the
        # code, and a click inside a selection is left alone (copyClick): start from no selection
        b.js("getSelection().removeAllRanges()")
        b.js("Object.defineProperty(navigator, 'clipboard', {value: {writeText: (t) => { window.__cp = t; return Promise.resolve(); }}, configurable: true})")
        self.click_at(f"{st} code")
        b.wait("window.__cp === '~/jeu'", 5)
        x, y = self.center(f"{st} .cb")
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        self.click_at(f"{st} .cb-copy")
        b.wait("window.__cp === './serveur --port 8080\\n./client'", 5)
        self.assertEqual(b.js(ticked), [False, False])
        # only the box ticks the step (shared, server)
        self.click_at(".afwin [data-step='0']")
        b.wait("document.querySelector(\"[data-af-sel='serveur'] .ad-row-n\").textContent === '1/2'", 5)
        for _ in range(30):
            if self.state()["serveur"].get("steps_done") == [0]:
                break
            time.sleep(0.2)
        self.assertEqual(self.state()["serveur"]["steps_done"], [0])
        self.shot("chantiers-a-faire-texte.png", "[data-obj='af']")
        self.assertEqual(b.js("window.__errs"), [])

    def test_galerie(self):
        b = self.b
        self.load()
        r = (self.s.home / "files").as_posix()
        self.say("assistant", "Trois vues du pont.\n\n"
                 f"OUVRIR: {r}/pont/photo1.png\nOUVRIR: {r}/pont/photo2.png\nFICHIER: {r}/pont/photo3.png\n")
        b.wait("!!document.querySelector('.galwin')", 20)  # photo3 (FICHIER:) stays a thumbnail of the message
        self.assertEqual(b.js("document.querySelectorAll('.galwin').length"), 1, "une seule fenêtre pour les images du message")
        self.assertFalse(b.js("[...objs.keys()].some((k) => k.startsWith('u:h:pont/'))"), "pas une fenêtre par image")
        self.assertEqual(b.js("document.querySelector('.galwin .gal-kind').textContent"), "Images · 2")
        self.assertEqual(b.js("[...document.querySelectorAll('.galwin .gal-cap')].map((e) => e.textContent)"), ["photo1.png", "photo2.png"])
        self.shot("chantiers-galerie.png", ".galwin")
        b.js("document.querySelector(\".galwin [data-gi='1']\").click()")
        b.wait("!document.getElementById('lb').hidden")
        self.assertEqual(b.js("document.getElementById('lb-count').textContent"), "2 / 2")
        b.js("lbClose()")
        # closed then reload: not reopened (every image marked)
        b.js("document.querySelector('.galwin .win-x').click()")
        self.load()
        time.sleep(3)
        self.assertFalse(b.js("!!document.querySelector('.galwin')"))
        self.assertEqual(b.js("window.__errs"), [])

    def test_galerie_fichier_seul(self):
        """Images cited only by FICHIER: lines (no OUVRIR:), one or several: thumbnails, no window nor box card; a click opens the viewer."""
        b = self.b
        self.load()
        r = (self.s.home / "files").as_posix()
        self.say("assistant", f"Une seule vue.\n\nFICHIER: {r}/pont/photo3.png\n")
        self.say("assistant", f"Deux vues.\n\nFICHIER: {r}/pont/photo1.png\nFICHIER: {r}/pont/photo2.png\n")
        thumb = "document.querySelector(\"[data-att-rel$='pont/photo2.png']\")"
        b.wait(f"!!{thumb}", 20)
        time.sleep(3)
        self.assertFalse(b.js("!!document.querySelector('.galwin, .win-photo')"), "aucune fenêtre d'image")
        self.assertFalse(b.js("(wins.box?.items || []).some((it) => it.k === 'gal' || it.k === 'file')"), "rien dans la boîte")
        self.assertTrue(b.js("document.getElementById('lb').hidden"))
        b.js(f"{thumb}.click()")
        b.wait("!document.getElementById('lb').hidden")
        self.assertEqual(b.js("window.__errs"), [])

    def test_fenetre_image_barre_en_haut(self):
        """Image window (photo print) and gallery: fold and close at the top, like every other window."""
        b = self.b
        self.load()
        r = (self.s.home / "files").as_posix()
        self.say("assistant", f"La maquette.\n\nOUVRIR: {r}/pont/photo1.png\n")
        b.wait("!!document.querySelector('section.win-photo:not(.galwin) .win-x')", 20)
        for sel in ("section.win-photo:not(.galwin)",):
            top = b.js(f"""(() => {{ const w = document.querySelector("{sel}").getBoundingClientRect(), x = document.querySelector("{sel} .win-x").getBoundingClientRect(),
                m = document.querySelector("{sel} .win-min").getBoundingClientRect(), body = document.querySelector("{sel} .win-body").getBoundingClientRect();
                return [x.bottom <= body.top + 1, m.bottom <= body.top + 1, x.top - w.top < 60]; }})()""")
            self.assertEqual(top, [True, True, True], sel)
        self.shot("image-fenetre.png", "section.win-photo:not(.galwin)")
        self.say("assistant", f"Deux vues.\n\nOUVRIR: {r}/pont/photo2.png\nOUVRIR: {r}/pont/photo3.png\n")
        b.wait("!!document.querySelector('.galwin .win-x')", 20)
        top = b.js("""(() => { const x = document.querySelector('.galwin .win-x').getBoundingClientRect(), body = document.querySelector('.galwin .win-body').getBoundingClientRect();
            return x.bottom <= body.top + 1; })()""")
        self.assertTrue(top, "galerie : × en haut")
        self.shot("galerie-barre-en-haut.png", ".galwin")
        self.assertEqual(b.js("window.__errs"), [])

    def test_ancienne_fenetre_de_decision(self):
        """Migration: a d:<key> window of the former one-window-per-decision desk, kept in a saved layout, is removed
        on load without ever being shown; the box card of a decision stays valid and opens "To decide"."""
        b = self.b
        lay = {"pos": {"d:l:seule": [3000, 3000]}, "order": ["d:l:seule"],
               "wins": {"d:l:seule": {"type": "decision", "key": "l:seule", "w": 560},
                        "box": {"type": "box", "items": [{"k": "dec", "id": "l:portee", "at": 1}]}},
               "dec": {"seen": ["l:seule", "l:portee", "l:couleur", "l:nom"], "sent": {}, "reask": {}}}
        req = urllib.request.Request(self.s.base + "/api/layout", data=json.dumps({"c": "desktop", "layout": lay, "force": True}).encode(),
                                     headers={"Content-Type": "application/json", "X-Maestro": "1"})
        urllib.request.urlopen(req, timeout=5).read()
        self.b.js("window.__made = []")
        self.load()
        b.wait("!!document.querySelector(\"[data-obj='box']\")", 20)
        self.assertFalse(b.js("!!document.querySelector(\"[data-obj='d:l:seule']\")"))
        self.assertFalse(b.js("!!document.querySelector(\"[data-obj='ad']\")"), "tout déjà vu : rien ne s'ouvre seul")
        lay = td.Server.layout_of(self.s)
        for _ in range(30):
            lay = td.Server.layout_of(self.s)
            if "d:l:seule" not in lay["wins"]:
                break
            time.sleep(0.3)
        self.assertNotIn("d:l:seule", lay["wins"])
        self.assertNotIn("d:l:seule", lay["pos"])
        b.js("boxTake('d:l:portee')")
        b.wait("wins.ad?.sel === 'c:pont-v2'", 5)
        self.assertFalse(b.js("'d:l:portee' in wins || 'd:l:portee' in pos"))
        self.assertEqual(b.js("window.__errs"), [])

    def test_telephone(self):
        b = self.b
        self.load(390, 844, mobile=True)
        b.wait("document.getElementById('ph-q').hidden === false", 20)
        time.sleep(2)
        self.assertFalse(b.js("!!document.querySelector(\"[data-obj='ad']\")"), "pas de fenêtre sur téléphone")
        self.assertEqual(b.js("document.querySelector('#ph-q b').textContent"), "4")
        b.js("document.getElementById('ph-q').click()")
        b.wait("!document.getElementById('ph-sheet').hidden")
        self.assertEqual(b.js("[...document.querySelectorAll('#ph-body .ad-row')].map((e) => e.dataset.adSel)"), ["c:pont-v2", "l:seule"])
        b.js("document.querySelector(\"#ph-body [data-ad-sel='c:pont-v2']\").click()")
        self.assertEqual(b.js("document.querySelectorAll('#ph-body .ad-ch .ad-blk').length"), 3)
        self.assertEqual(b.js("document.getElementById('ph-title').textContent"), "1–3 sur 4")
        self.assertEqual(b.js("document.documentElement.scrollWidth <= 390"), True)
        time.sleep(0.6)
        self.shot("chantiers-telephone-liste.png")
        b.js("document.querySelector('#ph-body [data-ad-reco]').click()")
        b.wait("window.__sent.length === 1", 5)
        self.assertTrue(b.js("window.__sent[0].startsWith('Chantier pont-v2, 2 décisions :')"))
        # To do: menu entry, list then detail
        b.js("phHome()")
        b.wait("document.getElementById('ph-sheet').hidden", 5)
        b.js("document.getElementById('ph-menu-btn').click()")
        b.wait("!!document.querySelector(\"#ph-menu [data-ph='af']\")")
        b.js("document.querySelector(\"#ph-menu [data-ph='af']\").click()")
        b.wait("!document.getElementById('ph-sheet').hidden && !!document.querySelector('#ph-body .afwin')")
        b.js("document.querySelector(\"#ph-body [data-af-sel='sauvegarde']\").click()")
        b.wait("document.querySelector('#ph-body .afwin').classList.contains('af-detail')")
        time.sleep(0.4)
        self.shot("chantiers-telephone-a-faire.png")
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
