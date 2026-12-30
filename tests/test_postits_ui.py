"""Post-its on the desk (docs/postits.md), end to end in headless Chromium driven by CDP (tools of test_layout.py): test
app.py on a free port, data in a temporary folder. PC: created from the floor menu (draft in edit mode, created on the
server at « Enregistrer »), Markdown code block with its copy button always visible, text selection in the body neither
moves nor closes the note while a drag of its band moves it, edit + save, stale edit (409: text kept, second save
overwrites), live update from the server, fold / unfold (real mouse click and drag), delete + Undo, closed note found
again from the floor menu list. Phone: menu « Pense-bêtes » → list → full-screen
note → Back. Screenshots: MAESTRO_SHOTS=<folder> records postit-*.png (open note with a code block, dark and light; phone).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_postits_ui"""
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
import test_decisions as td  # noqa: E402  (Server, make_task)

SHOTS = os.environ.get("MAESTRO_SHOTS")
BODY = "Dans la session tmux du Producer :\n\n```\n/mcp\n```\n\nPuis **Reconnect** sur `dispatch`."


def mouse(b, x0, y0, x1, y1, steps=10, button="left"):
    """Mouse drag through CDP (same as tests/test_boites.py)."""
    bits = {"left": 1, "right": 2}[button]
    b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0, y=y0)
    b.page("Input.dispatchMouseEvent", type="mousePressed", x=x0, y=y0, button=button, clickCount=1, buttons=bits)
    for k in range(1, steps + 1):
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0 + (x1 - x0) * k / steps, y=y0 + (y1 - y0) * k / steps, button=button, buttons=bits)
        time.sleep(0.02)
    b.page("Input.dispatchMouseEvent", type="mouseReleased", x=x1, y=y1, button=button, clickCount=1, buttons=0)
    time.sleep(0.4)


def rect(b, sel):
    return b.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}); if (!e) return null; const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }})()")


def http(base, path, ops=None):
    req = urllib.request.Request(base + path, data=None if ops is None else json.dumps({"ops": ops}).encode(),
                                 headers={"Content-Type": "application/json", "X-Maestro": "1"}, method="GET" if ops is None else "POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestPostits(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        tr = Path(self.s.env["MAESTRO_TRANSCRIPTS"]) / "sess.jsonl"
        ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 600))
        tr.write_text(json.dumps({"type": "user", "uuid": "u1", "timestamp": ts, "message": {"role": "user", "content": "Bonjour"}}) + "\n", encoding="utf-8")
        td.make_task(self.s.home, 1, "Fait.")
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="postits-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def load(self, w=1600, h=1000, mobile=False, theme="dark"):
        b = self.b
        b.page("Page.enable")
        b.page("Page.addScriptToEvaluateOnNewDocument", source="window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")
        b.page("Page.addScriptToEvaluateOnNewDocument", source=f"localStorage.setItem('maestro-theme', '{theme}')")
        b.screen(w, h, mobile)
        if mobile:
            b.page("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && document.getElementById('net-led').className.includes('led-t') && pi.loaded", 20)
        b.js(td.FAKE_SEND)

    def shot(self, name, sel=None):
        if not SHOTS:
            return
        time.sleep(0.5)
        if sel:
            self.b.js(f"(() => {{ const id = document.querySelector({json.dumps(sel)}).dataset.obj; fit(rectOf(id), 1, true); }})()")
            time.sleep(0.6)
        Path(SHOTS, name).write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

    def notes(self):
        return [n for n in http(self.s.base, "/api/postits")["notes"] if not n.get("gone")]

    def test_pc(self):
        b = self.b
        self.load()
        # 1. Floor menu (right click without moving): « + Nouveau post-it » at the clicked spot, draft in edit mode
        free = b.js("(() => { for (let y = 160; y < 900; y += 40) for (let x = 120; x < 1400; x += 40) { const e = document.elementFromPoint(x, y); if (e && !e.closest('[data-obj],.hud,.toast,#mini')) return [x, y]; } return null; })()")
        self.assertTrue(free)
        mouse(b, free[0], free[1], free[0] + 2, free[1] + 1, steps=2, button="right")
        b.wait("!floorMenu.hidden", 3)
        at = b.js("JSON.parse(floorMenu.dataset.at)")
        b.js("floorMenu.querySelector('[data-fm=note]').click()")
        b.wait("document.activeElement?.classList.contains('pi-in-t')", 5)
        draft = b.js("[...objs.keys()].find((k) => k.startsWith('nd:'))")
        self.assertTrue(draft)
        self.assertLess(abs(b.js(f"pos['{draft}'][0]") - at[0]), 21)
        self.assertEqual(self.notes(), [], "rien sur le serveur avant Enregistrer")
        self.assertEqual(b.js(f"document.querySelectorAll(\"[data-obj='{draft}'] .key.hot\").length"), 1, "une seule touche orange")
        b.page("Input.insertText", text="Reconnecter le MCP")
        b.js(f"document.querySelector(\"[data-obj='{draft}'] .pi-in-b\").value = {json.dumps(BODY)}")
        b.js(f"document.querySelector(\"[data-obj='{draft}'] .pi-save\").click()")
        b.wait("[...objs.keys()].some((k) => k.startsWith('n:'))", 5)
        nid = self.notes()[0]["id"]
        wid = "n:" + nid
        self.assertEqual(self.notes()[0]["by"], "director")
        self.assertFalse(b.js(f"objs.has('{draft}')"), "brouillon renommé")
        b.wait(f"!!document.querySelector(\"[data-obj='{wid}'] .pi-body .cb .cb-copy\")", 5)
        self.assertEqual(b.js(f"getComputedStyle(document.querySelector(\"[data-obj='{wid}'] .cb-copy\")).opacity"), "1", "bouton Copier toujours visible")
        self.assertEqual(b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-title\").textContent"), "Reconnecter le MCP")
        self.assertIn("toi", b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-foot\").textContent"))
        self.shot("postit-ouvert-sombre.png", f"[data-obj='{wid}']")
        b.js("document.documentElement.setAttribute('data-theme', 'light')")
        self.shot("postit-ouvert-clair.png", f"[data-obj='{wid}']")
        b.js("document.documentElement.setAttribute('data-theme', 'dark')")
        b.js(f"toFront('{wid}'); fit(rectOf('{wid}'), 1, true)")
        time.sleep(0.4)
        # 2. Text selection in the body: the note neither moves, nor folds, nor closes
        p0 = b.js(f"[...pos['{wid}']]")
        r = rect(b, f"[data-obj='{wid}'] .pi-body p")
        mouse(b, r[0] + 4, r[1] + r[3] / 2, r[0] + min(r[2] - 4, 160), r[1] + r[3] / 2, steps=8)
        self.assertEqual(b.js(f"[...pos['{wid}']]"), p0, "le texte se sélectionne, la note ne bouge pas")
        self.assertTrue(b.js("getSelection().toString().length > 3"))
        self.assertTrue(b.js(f"objs.has('{wid}') && !wins['{wid}'].min"))
        # 3. Drag of the band: moves it
        r = rect(b, f"[data-obj='{wid}'] .pi-kick")
        mouse(b, r[0] + 10, r[1] + 4, r[0] + 210, r[1] + 104, steps=10)
        self.assertNotEqual(b.js(f"[...pos['{wid}']]"), p0, "la bande déplace la note")
        # 4. Edit + save
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-edit\").click()")
        b.wait(f"objs.get('{wid}').classList.contains('pi-editing')", 3)
        self.assertEqual(b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-in-b\").value"), BODY)
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-in-b\").value = 'Version 2'")
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-save\").click()")
        b.wait(f"!objs.get('{wid}').classList.contains('pi-editing')", 5)
        self.assertEqual(self.notes()[0]["body"], "Version 2")
        # 5. Stale edit: changed elsewhere meanwhile → refused, text kept; a second save overwrites
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-edit\").click()")
        b.wait(f"objs.get('{wid}').classList.contains('pi-editing')", 3)
        n = self.notes()[0]
        http(self.s.base, "/api/postits", [{"op": "edit", "id": nid, "body": "Autre PC", "mt": n["mt"]}])
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-in-b\").value = 'Ma version'")
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-save\").click()")
        b.wait("!document.getElementById('toast').hidden && document.getElementById('toast').textContent.includes('ailleurs')", 5)
        self.assertTrue(b.js(f"objs.get('{wid}').classList.contains('pi-editing')"))
        self.assertEqual(b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-in-b\").value"), "Ma version")
        self.assertEqual(self.notes()[0]["body"], "Autre PC")
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-save\").click()")
        b.wait(f"!objs.get('{wid}').classList.contains('pi-editing')", 5)
        self.assertEqual(self.notes()[0]["body"], "Ma version")
        # 6. Live update: the Producer changes it, the open note follows
        n = self.notes()[0]
        http(self.s.base, "/api/postits", [{"op": "edit", "id": nid, "body": "Par le Producer\n\n```\nls\n```", "mt": n["mt"], "by": "producer"}])
        b.wait(f"document.querySelector(\"[data-obj='{wid}'] .pi-body\").textContent.includes('Par le Producer')", 8)
        # 7. Fold: 200 × 150 card with the title and « 1 commande »; click = unfold
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .win-min\").click()")
        b.wait(f"wins['{wid}'].min === true", 3)
        self.assertEqual(b.js(f"objs.get('{wid}').offsetWidth"), 200)
        self.assertEqual(b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-face small\").textContent"), "1 commande")
        self.shot("postit-plie.png", f"[data-obj='{wid}']")
        b.js(f"toFront('{wid}'); fit(rectOf('{wid}'), 1, true)")
        time.sleep(0.4)
        p1 = b.js(f"[...pos['{wid}']]")
        r = rect(b, f"[data-obj='{wid}'] .pi-face")
        mouse(b, r[0] + 30, r[1] + 30, r[0] + 150, r[1] + 90, steps=8)  # real drag: moves it, stays folded
        self.assertNotEqual(b.js(f"[...pos['{wid}']]"), p1)
        self.assertTrue(b.js(f"wins['{wid}'].min === true"), "un glisser ne déplie pas")
        r = rect(b, f"[data-obj='{wid}'] .pi-face")
        mouse(b, r[0] + 30, r[1] + 30, r[0] + 30, r[1] + 30, steps=1)  # real click (pointer captured by #vp)
        b.wait(f"!wins['{wid}'].min", 3)
        # 8. Delete from the ⋯ menu: asked first (« Non » keeps it), then Undo
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-more\").click()")
        b.wait(f"!document.querySelector(\"[data-obj='{wid}'] .pi-menu\").hidden", 3)
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-del\").click()")
        b.wait(f"!document.querySelector(\"[data-obj='{wid}'] .pi-ask\").hidden", 3)
        self.assertEqual(b.js("document.activeElement.className"), "key pi-ask-no", "« Non » a le focus")
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-ask-no\").click()")
        self.assertTrue(b.js(f"objs.has('{wid}') && document.querySelector(\"[data-obj='{wid}'] .pi-ask\").hidden"))
        self.assertEqual([x["id"] for x in self.notes()], [nid], "Non : rien supprimé")
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-more\").click()")
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-del\").click()")
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-ask-yes\").click()")
        b.wait(f"!objs.has('{wid}')", 3)
        b.wait("document.getElementById('toast').textContent.includes('Post-it supprimé')", 5)
        self.assertEqual(self.notes(), [])
        b.js("document.querySelector('#toast button').click()")
        b.wait(f"objs.has('{wid}')", 5)
        self.assertEqual([x["id"] for x in self.notes()], [nid])
        # 9. Closed with ×: toast « Rouvrir », then found again from the floor menu « Pense-bêtes » (list)
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .win-x\").click()")
        b.wait(f"!objs.has('{wid}')", 3)
        self.assertEqual([x["id"] for x in self.notes()], [nid], "× ferme, ne supprime pas")
        b.wait("document.getElementById('toast').textContent.includes('toujours dans Pense-bêtes')", 5)
        b.js("document.querySelector('#toast button').click()")
        b.wait(f"objs.has('{wid}')", 5)
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .win-x\").click()")
        b.wait(f"!objs.has('{wid}')", 3)
        self.assertFalse(b.js("document.getElementById('pi-btn').hidden"), "bouton Pense-bêtes visible")
        free = b.js("(() => { for (let y = 160; y < 900; y += 40) for (let x = 120; x < 1400; x += 40) { const e = document.elementFromPoint(x, y); if (e && !e.closest('[data-obj],.hud,.toast,#mini')) return [x, y]; } return null; })()")
        mouse(b, free[0], free[1], free[0] + 2, free[1] + 1, steps=2, button="right")
        b.wait("!floorMenu.hidden", 3)
        self.assertEqual(b.js("floorMenu.querySelector('[data-fm=pis] small').textContent"), "1 pense-bête")
        b.js("floorMenu.querySelector('[data-fm=pis]').click()")
        b.wait(f"!!document.querySelector(\".pislist [data-pi-open='{nid}']\")", 5)
        b.js(f"document.querySelector(\".pislist [data-pi-open='{nid}']\").click()")
        b.wait(f"objs.has('{wid}')", 5)
        # 10. Unsaved text: × asks first; « Non » keeps the editor and the text
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-edit\").click()")
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-in-b\").value += '\\nligne non enregistrée'")
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .win-x\").click()")
        b.wait(f"!document.querySelector(\"[data-obj='{wid}'] .pi-ask\").hidden", 3)
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-ask-no\").click()")
        self.assertIn("ligne non enregistrée", b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-in-b\").value"))
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .win-x\").click()")
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-ask-yes\").click()")
        b.wait(f"!objs.has('{wid}')", 3)
        self.assertNotIn("ligne non enregistrée", self.notes()[0]["body"])
        # 11. Deleted (confirmed): listed under « Supprimés » of the list, « Restaurer » brings it back
        b.js(f"openNoteWin('{nid}')")
        b.wait(f"objs.has('{wid}')", 5)
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-more\").click()")
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-del\").click()")
        b.js(f"document.querySelector(\"[data-obj='{wid}'] .pi-ask-yes\").click()")
        b.wait(f"!objs.has('{wid}')", 3)
        b.js("openPisWin()")
        b.wait("!!document.querySelector('.pislist [data-pi-bin]')", 5)
        b.js("document.querySelector('.pislist [data-pi-bin]').click()")
        b.wait(f"!!document.querySelector(\".pislist [data-pi-undel='{nid}']\")", 3)
        b.js(f"document.querySelector(\".pislist [data-pi-undel='{nid}']\").click()")
        b.wait(f"!!document.querySelector(\".pislist [data-pi-open='{nid}']\")", 5)
        self.assertEqual([x["id"] for x in self.notes()], [nid])
        # 12. Delete button of the list row: asked first (« Non » keeps it), then Undo from the toast
        sel = f".pislist [data-pi-del='{nid}']"
        self.assertGreaterEqual(b.js(f"document.querySelector(\"{sel}\").offsetWidth"), 40, "cible tactile")
        b.js(f"document.querySelector(\"{sel}\").click()")
        b.wait("!!document.querySelector('.pislist .pis-ask')", 3)
        self.assertEqual(b.js("document.activeElement.hasAttribute('data-pi-no')"), True, "« Non » a le focus")
        b.js("document.querySelector('.pislist [data-pi-no]').click()")
        b.wait("!document.querySelector('.pislist .pis-ask')", 3)
        self.assertEqual([x["id"] for x in self.notes()], [nid], "Non : rien supprimé")
        b.js(f"document.querySelector(\"{sel}\").click()")
        self.shot("postit-liste-supprimer.png", ".pislist")
        b.js("document.querySelector('.pislist [data-pi-yes]').click()")
        b.wait("document.getElementById('toast').textContent.includes('Post-it supprimé')", 5)
        self.assertEqual(self.notes(), [])
        b.js("document.querySelector('#toast button').click()")
        b.wait(f"!!document.querySelector(\".pislist [data-pi-open='{nid}']\")", 5)
        self.assertEqual([x["id"] for x in self.notes()], [nid])
        self.assertEqual(b.js("window.__errs"), [])
        self.assertEqual(b.js("window.__pollErrs"), [])

    def test_fold_kept_on_reload(self):
        """A note and the list: opened, folded, found again folded after a reload, then unfolded with their content."""
        b = self.b
        http(self.s.base, "/api/postits", [{"op": "new", "id": "n1", "title": "Relance", "body": "Texte gardé"}])
        self.load()
        nid = self.notes()[0]["id"]
        wid = f"n:{nid}"
        b.js(f"openNoteWin({json.dumps(nid)}); openPisWin(); winMin('{wid}', true); winMin(PIS_ID, true); saveNow()")
        b.wait(f"!MaestroLayout.sync.pending && objs.get('{wid}').classList.contains('min') && objs.get(PIS_ID).classList.contains('min')", 10)
        self.load()
        b.wait(f"objs.has('{wid}') && objs.has(PIS_ID)", 10)
        self.assertEqual(b.js(f"[objs.get('{wid}').classList.contains('min'), objs.get(PIS_ID).classList.contains('min')]"), [True, True])
        b.js(f"winMin('{wid}', false); winMin(PIS_ID, false)")
        b.wait(f"objs.get('{wid}').querySelector('.pi-body').textContent.includes('Texte gardé') && objs.get(PIS_ID).textContent.includes('Relance')", 10)
        self.assertEqual(b.js("window.__errs"), [])

    def test_telephone(self):
        b = self.b
        http(self.s.base, "/api/postits", [{"op": "new", "title": "Reconnecter le MCP", "body": BODY, "by": "producer"}])
        self.load(390, 844, mobile=True, theme="light")
        b.js("document.getElementById('ph-menu-btn').click()")
        b.wait("!!document.querySelector(\"#ph-menu [data-ph='pis']\")", 5)
        b.js("document.querySelector(\"#ph-menu [data-ph='pis']\").click()")
        b.wait("!document.getElementById('ph-sheet').hidden && !!document.querySelector('#ph-body .pislist .pis-row')", 5)
        self.assertIn("Reconnecter le MCP", b.js("document.querySelector('#ph-body .pis-row').textContent"))
        self.shot("postit-telephone-liste.png")
        self.assertGreaterEqual(b.js("document.querySelector('#ph-body .pis-del').offsetHeight"), 40, "cible tactile")
        b.js("document.querySelector('#ph-body .pis-del').click()")
        b.wait("!!document.querySelector('#ph-body .pis-ask')", 3)
        self.assertTrue(b.js("document.documentElement.scrollWidth <= 390"))
        self.shot("postit-telephone-supprimer.png")
        b.js("document.querySelector('#ph-body [data-pi-yes]').click()")
        b.wait("document.getElementById('toast').textContent.includes('Post-it supprimé')", 5)
        self.assertEqual(self.notes(), [])
        b.js("document.querySelector('#toast button').click()")
        b.wait("!!document.querySelector('#ph-body .pis-row')", 5)
        b.js("document.querySelector('#ph-body .pis-row').click()")
        b.wait("!!document.querySelector('#ph-body .piwin .cb-copy')", 5)
        self.assertEqual(b.js("getComputedStyle(document.querySelector('#ph-body .cb-copy')).opacity"), "1")
        self.assertEqual(b.js("document.getElementById('ph-title').textContent"), "Pense-bête")
        self.assertTrue(b.js("document.documentElement.scrollWidth <= 390"))
        self.shot("postit-telephone-note.png")
        # edit from the phone
        b.js("document.querySelector('#ph-body .pi-edit').click()")
        b.wait("!!document.querySelector('#ph-body .pi-in-b')", 3)
        b.js("document.querySelector('#ph-body .pi-in-b').value = 'Depuis le téléphone'")
        b.js("document.querySelector('#ph-body .pi-save').click()")
        b.wait("!document.querySelector('#ph-body .piwin').classList.contains('pi-editing')", 5)
        self.assertEqual(self.notes()[0]["body"], "Depuis le téléphone")
        b.js("phBack()")
        b.wait("!!document.querySelector('#ph-body .pislist')", 5)
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
