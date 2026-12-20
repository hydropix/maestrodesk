"""Mind maps on the desk (docs/mindmap-desk.md, web/static/mindmap-ui.js).
- Static (always run): mindmap-ui.js served by app.py, loaded after mindmap.js and before layout.js (which loads
  app.js), app.js hooks (MMUI.init before the restore loop, window type 'mindmap' restored, PC cards told apart from
  mind map cards), texts ui.mm_* in both catalogues, no class of the mini-map (.mm-*) used by the map.
- Chromium (skipped in `rapide`; tools of test_layout.py, test app.py on a free port, data in a temporary folder):
  floor menu « + Nouvelle mind map » → card + unfolded map with the root in edit mode; 20 ideas with the keyboard only;
  saved on the server; desk shortcuts never reached while unfolded; wheel zoom and drag pan applied to the map (veil
  still covering the screen); undo / redo; Escape folds (desk camera given back); double-click on the card unfolds,
  a click without moving on the background folds; 409 (changed elsewhere: toast, server version shown); live re-read;
  reload keeps the card and the map; phone: card with « Ouvrir sur PC », no unfolding.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_mindmap_ui"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr)
import json
import re
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server, make_task)

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "web" / "static"
UI_JS = STATIC / "mindmap-ui.js"
APP_JS = STATIC / "app.js"

# key -> (code, windowsVirtualKeyCode)
KEYS = {"Enter": ("Enter", 13), "Tab": ("Tab", 9), "Escape": ("Escape", 27), "Delete": ("Delete", 46), "F2": ("F2", 113),
        "ArrowLeft": ("ArrowLeft", 37), "ArrowUp": ("ArrowUp", 38), "ArrowRight": ("ArrowRight", 39),
        "ArrowDown": ("ArrowDown", 40), " ": ("Space", 32), "z": ("KeyZ", 90), "f": ("KeyF", 70), "x": ("KeyX", 88)}
ALT, CTRL, SHIFT = 1, 2, 8


def http(base, path, ops=None):
    req = urllib.request.Request(base + path, data=None if ops is None else json.dumps({"ops": ops}).encode(),
                                 headers={"Content-Type": "application/json", "X-Maestro": "1"}, method="GET" if ops is None else "POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


class Static(unittest.TestCase):
    def test_served_and_loaded(self):
        src = (ROOT / "web" / "app.py").read_text(encoding="utf-8")
        self.assertIn('"/mindmap-ui.js": ("mindmap-ui.js", "text/javascript; charset=utf-8")', src)
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertIn('<script src="/mindmap-ui.js"></script>', html)
        self.assertLess(html.index("/mindmap.js"), html.index("/mindmap-ui.js"), "le modèle avant la fenêtre")
        self.assertLess(html.index("/mindmap-ui.js"), html.index("/layout.js"), "mindmap-ui.js avant layout.js (qui charge app.js)")

    def test_one_global(self):
        js = UI_JS.read_text(encoding="utf-8")
        tops = [m for m in re.findall(r"^(?:const|let|var|function|class)\s+(\w+)", js, re.M)]
        self.assertEqual(tops, ["MMUI"], "un seul nom global (un nom partagé avec app.js casserait son chargement)")
        self.assertNotRegex(js, r"['\". ]mm-(console|q|mat|obj|view)\b", "classes de la mini-carte")

    def test_app_hooks(self):
        app = APP_JS.read_text(encoding="utf-8")
        self.assertLess(app.index("MMUI.init();"), app.index("for (const [id, w] of Object.entries(wins)) {\n  try { restoreWin(id, w); }"),
                        "câblage avant la restauration des fenêtres")
        self.assertRegex(app, r"CORE_TYPES = new Set\(\[[^\]]*'mindmap'")
        self.assertIn("else if (w.type === 'mindmap')", app)
        self.assertIn("MMUI.view();", app.split("function applyView()")[1].split("\n}")[0], "voile recalé à chaque vue")
        self.assertIn("pollStep(() => MMUI.poll(D))", app)
        # PC cards m:<machine> vs mind map cards m:<map id>: never a bare startsWith('m:') for machines
        self.assertEqual(re.findall(r"startsWith\('m:'\)", app), ["startsWith('m:')"], "seul isMach teste m:")
        self.assertIn("const isMach = (id) => id.startsWith('m:') && wins[id]?.type !== 'mindmap';", app)

    def test_texts(self):
        cat = {n: json.loads((ROOT / "i18n" / f"{n}.json").read_text(encoding="utf-8")) for n in ("fr", "en")}
        used = set(re.findall(r"i18n\.t\('(ui\.mm_\w+)'", UI_JS.read_text(encoding="utf-8") + APP_JS.read_text(encoding="utf-8")))
        self.assertTrue(used)
        for n in ("fr", "en"):
            self.assertEqual(sorted(k for k in used if k not in cat[n]), [], f"clés absentes de {n}.json")
        self.assertEqual(sorted(k for k in cat["fr"] if k.startswith("ui.mm_")), sorted(k for k in cat["en"] if k.startswith("ui.mm_")))


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestMindmapUi(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        tr = Path(self.s.env["MAESTRO_TRANSCRIPTS"]) / "sess.jsonl"
        ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 600))
        tr.write_text(json.dumps({"type": "user", "uuid": "u1", "timestamp": ts, "message": {"role": "user", "content": "Bonjour"}}) + "\n", encoding="utf-8")
        td.make_task(self.s.home, 1, "Fait.")
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="mindmap-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def load(self, w=1600, h=1000, mobile=False):
        b = self.b
        b.page("Page.enable")
        b.page("Page.addScriptToEvaluateOnNewDocument", source="window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")
        b.screen(w, h, mobile)
        if mobile:
            b.page("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && document.getElementById('net-led').className.includes('led-t') && MMUI.st.loaded", 20)
        b.js(td.FAKE_SEND)

    def key(self, k, mods=0):
        code, vk = KEYS[k]
        p = dict(key=k, code=code, windowsVirtualKeyCode=vk, modifiers=mods)
        text = k if len(k) == 1 and not mods & (CTRL | ALT) else None
        if text:
            self.b.page("Input.dispatchKeyEvent", type="keyDown", text=text, **p)
        else:
            self.b.page("Input.dispatchKeyEvent", type="rawKeyDown", **p)
        self.b.page("Input.dispatchKeyEvent", type="keyUp", **p)
        time.sleep(0.03)

    def type(self, text):
        self.b.wait("document.activeElement?.classList.contains('mmap-edit')", 3)
        self.b.page("Input.insertText", text=text)
        time.sleep(0.03)

    def mouse(self, x0, y0, x1, y1, steps=8, clicks=1):
        b = self.b
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0, y=y0)
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=x0, y=y0, button="left", buttons=1, clickCount=clicks)
        for k in range(1, steps + 1):
            b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0 + (x1 - x0) * k / steps, y=y0 + (y1 - y0) * k / steps, button="left", buttons=1)
            time.sleep(0.02)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=x1, y=y1, button="left", buttons=0, clickCount=clicks)
        time.sleep(0.3)

    def click(self, x, y, clicks=1):
        for n in range(1, clicks + 1):
            for t in ("mousePressed", "mouseReleased"):
                self.b.page("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", buttons=1 if t == "mousePressed" else 0, clickCount=n)
        time.sleep(0.3)

    def nodes(self):
        return self.b.js("MMUI.st.open ? Object.keys(MMUI.st.open.map.nodes).length : -1")

    def server(self, mid):
        return http(self.s.base, "/api/mindmaps?id=" + mid)["map"]

    def to_root(self):
        for _ in range(8):
            side = self.b.js("(() => { const s = MMUI.st.open; return s.sel === s.map.rootId ? null : s.lay.pos[s.sel].side; })()")
            if side is None:
                return
            self.key("ArrowRight" if side == "left" else "ArrowLeft")
        self.fail("racine jamais atteinte")

    def veil_free(self):
        """A screen point on the veil, outside every node and button."""
        return self.b.js("(() => { for (let y = 120; y < 900; y += 37) for (let x = 60; x < 1540; x += 41) { const e = document.elementFromPoint(x, y); if (e && e.classList.contains('mmap-veil')) return [x, y]; } return null; })()")

    def root_rect(self):
        return self.b.js("(() => { const r = document.querySelector('.mmap-node.mmap-root').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()")

    def test_pc(self):
        b = self.b
        self.load()
        b.js("window.__desk = 0; document.addEventListener('keydown', () => window.__desk++, true); world.addEventListener('keydown', () => window.__desk++)")
        # 1. Floor menu: « + Nouvelle mind map » → card on the server and on the desk, unfolded, root in edit mode
        free = b.js("(() => { for (let y = 160; y < 900; y += 40) for (let x = 120; x < 1400; x += 40) { const e = document.elementFromPoint(x, y); if (e && !e.closest('[data-obj],.hud,.toast,#mini')) return [x, y]; } return null; })()")
        self.assertTrue(free)
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=free[0], y=free[1], button="right", buttons=2, clickCount=1)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=free[0], y=free[1], button="right", buttons=0, clickCount=1)
        b.wait("!floorMenu.hidden && !floorMenu.querySelector('[data-fm=mm]').hidden", 3)
        b.js("floorMenu.querySelector('[data-fm=mm]').click()")
        b.wait("!!MMUI.st.open && document.activeElement?.classList.contains('mmap-edit')", 8)
        maps = http(self.s.base, "/api/mindmaps")["maps"]
        self.assertEqual(len(maps), 1)
        mid, wid = maps[0]["id"], "m:" + maps[0]["id"]
        self.assertTrue(b.js(f"objs.has('{wid}') && wins['{wid}'].type === 'mindmap'"))
        self.assertEqual(b.js("getComputedStyle(document.querySelector('.hud.nav')).visibility"), "hidden", "HUD caché")
        # the veil covers the screen and is above every window
        vr = b.js("(() => { const r = document.querySelector('.mmap-veil').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })()")
        self.assertLessEqual(vr[0], 1); self.assertLessEqual(vr[1], 1); self.assertGreaterEqual(vr[2], 1599); self.assertGreaterEqual(vr[3], 999)
        self.assertTrue(b.js("document.elementFromPoint(innerWidth - 30, innerHeight / 2)?.closest('.mmap-scene') != null"), "reste du bureau sous le voile")
        # 2. 20 ideas with the keyboard only: 4 main branches × (branch + 4 ideas)
        self.type("Projet")
        self.key("Enter")
        for br in range(4):
            if br:
                self.to_root()
            self.key("Tab"); self.type(f"Branche {br}"); self.key("Enter")
            self.key("Tab"); self.type(f"Idée {br}.0"); self.key("Enter")
            for i in range(1, 4):
                self.key("Enter"); self.type(f"Idée {br}.{i}"); self.key("Enter")
        self.assertEqual(self.nodes(), 21)
        self.assertEqual(b.js("document.querySelectorAll('.mmap-node:not(.mmap-meas)').length"), 21)
        self.assertEqual(b.js("MMUI.st.open.map.nodes[MMUI.st.open.map.rootId].children.map((k) => MMUI.st.open.map.nodes[k].side).join()"), "right,left,right,left")
        # no text out of its box: short texts on one line, inside the node (bold main branches included); only the text
        # span is looked at (badges and buttons of the node sit outside it on purpose)
        over = b.js("[...document.querySelectorAll('.mmap-node:not(.mmap-meas):not(.mmap-out)')].filter((el) => { const t = el.querySelector('.mmap-t'), r = el.getBoundingClientRect(), q = t.getBoundingClientRect(); return t.getClientRects().length > 1 || q.left < r.left - 1 || q.right > r.right + 1 || q.top < r.top - 1 || q.bottom > r.bottom + 1; }).map((el) => el.querySelector('.mmap-t').textContent)")
        self.assertEqual(over, [], "texte sorti de sa boîte")
        b.wait(f"(() => {{ const s = MMUI.st.open; return !s.dirty && !s.saving; }})()", 5)
        self.assertEqual(len(self.server(mid)["nodes"]), 21, "enregistrée ~500 ms après la dernière modification")
        self.assertEqual(self.server(mid)["nodes"][self.server(mid)["rootId"]]["text"], "Projet")
        # 3. Desk shortcuts never reached: F types into the node instead of framing; Ctrl+Z gives the text back
        b.wait("!T", 20)
        v0 = b.js("[V.x, V.y, V.z]")
        sel_text = b.js("MMUI.st.open.map.nodes[MMUI.st.open.sel].text")
        self.key("f")
        self.assertEqual(b.js("document.activeElement.value"), "f", "saisie directe : remplace et édite")
        self.key("Escape")
        self.assertTrue(b.js("!!MMUI.st.open"), "Échap en édition valide sans replier")
        self.assertEqual(b.js("MMUI.st.open.map.nodes[MMUI.st.open.sel].text"), "f")
        time.sleep(0.3)
        self.assertEqual(b.js("[V.x, V.y, V.z]"), v0, "F n'a pas cadré")
        self.assertEqual(b.js("window.__desk"), 0, "aucun écouteur clavier du bureau atteint")
        # 4. Undo / redo
        self.key("z", CTRL)
        self.assertEqual(b.js("MMUI.st.open.map.nodes[MMUI.st.open.sel].text"), sel_text, "Ctrl+Z")
        self.key("z", CTRL | SHIFT)
        self.assertEqual(b.js("MMUI.st.open.map.nodes[MMUI.st.open.sel].text"), "f", "Ctrl+Maj+Z")
        self.key("z", CTRL)
        self.key("Delete")
        self.assertLess(self.nodes(), 21, "Suppr")
        self.key("z", CTRL)
        self.assertEqual(self.nodes(), 21, "suppression annulée")
        # 5. Zoom (wheel) and pan (drag on the veil) apply to the map; the veil keeps covering the screen
        b.wait("!T", 20)
        r0 = self.root_rect()
        b.page("Input.dispatchMouseEvent", type="mouseWheel", x=800, y=500, deltaX=0, deltaY=-360)
        b.wait("!T", 20)
        r1 = self.root_rect()
        self.assertGreater(r1[2], r0[2] * 1.2, "zoom appliqué aux nœuds")
        vr = b.js("(() => { const r = document.querySelector('.mmap-veil').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })()")
        self.assertLessEqual(vr[0], 1); self.assertGreaterEqual(vr[3], 999)
        p = self.veil_free()
        self.assertTrue(p)
        self.mouse(p[0], p[1], p[0] + 120, p[1] + 60)
        r2 = self.root_rect()
        self.assertTrue(b.js("!!MMUI.st.open"), "un glisser ne replie pas")
        self.assertAlmostEqual(r2[0] - r1[0], 120, delta=4)
        self.assertAlmostEqual(r2[1] - r1[1], 60, delta=4)
        self.assertEqual(b.js("window.__desk"), 0)
        # 6. Escape folds: card back, desk camera given back
        cam = b.js("[MMUI.st.open.cam.x, MMUI.st.open.cam.y, MMUI.st.open.cam.z]")
        self.key("Escape")
        b.wait("!MMUI.st.open && !document.querySelector('.mmap-scene')", 3)
        b.wait("!T", 20)
        for a, c in zip(b.js("[V.x, V.y, V.z]"), cam):
            self.assertAlmostEqual(a, c, delta=1)
        self.assertEqual(b.js("getComputedStyle(document.querySelector('.hud.nav')).visibility"), "visible")
        b.wait(f"document.querySelector(\"[data-obj='{wid}'] .mmap-count\").textContent.includes('21')", 5)
        self.assertEqual(b.js(f"document.querySelector(\"[data-obj='{wid}'] .mmap-name\").textContent"), "Projet")
        # 7. Double-click on the card unfolds; a click without moving on the background folds
        b.wait("!T", 20)
        c = b.js(f"(() => {{ const r = document.querySelector(\"[data-obj='{wid}'] .mmap-face\").getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }})()")
        self.click(c[0], c[1], clicks=2)
        b.wait("!!MMUI.st.open", 5)
        self.assertEqual(self.nodes(), 21)
        p = self.veil_free()
        self.click(p[0], p[1])
        b.wait("!MMUI.st.open", 3)
        b.wait("!T", 20)  # camera flying back: the card moves on the screen meanwhile
        # 8. Live re-read (another PC saves) and 409 (both change the map)
        c = b.js(f"(() => {{ const r = document.querySelector(\"[data-obj='{wid}'] .mmap-face\").getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }})()")
        self.click(c[0], c[1], clicks=2)
        b.wait("!!MMUI.st.open", 5)
        m = self.server(mid)
        m["nodes"][m["rootId"]]["text"] = "Projet (autre PC)"
        http(self.s.base, "/api/mindmaps", [{"op": "save", "id": mid, "mt": m["mt"], "rootId": m["rootId"], "nodes": m["nodes"], "by": "director"}])
        b.wait("MMUI.st.open.map.nodes[MMUI.st.open.map.rootId].text === 'Projet (autre PC)'", 15)
        b.js("MMUI.st.open.sel = MMUI.st.open.map.rootId")
        m = self.server(mid)
        m["nodes"][m["rootId"]]["text"] = "Version serveur"
        b.js("MMUI.st.open.reading = true")  # the next re-read is held: the local change goes out against the old mt
        http(self.s.base, "/api/mindmaps", [{"op": "save", "id": mid, "mt": m["mt"], "rootId": m["rootId"], "nodes": m["nodes"], "by": "director"}])
        self.key("Tab"); self.type("Perdue"); self.key("Enter")
        b.wait("document.getElementById('toast').textContent.includes('ailleurs')", 5)
        b.js("MMUI.st.open.reading = false")
        self.assertEqual(b.js("MMUI.st.open.map.nodes[MMUI.st.open.map.rootId].text"), "Version serveur", "409 : version du serveur affichée")
        self.assertEqual(self.nodes(), 21)
        # 9. Reload keeps the card and the map
        self.key("Escape")
        b.wait("!MMUI.st.open", 3)
        time.sleep(0.8)  # layout save (debounce 300 ms)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && MMUI.st.loaded", 20)
        b.wait(f"objs.has('{wid}') && document.querySelector(\"[data-obj='{wid}'] .mmap-name\").textContent === 'Version serveur'", 10)
        b.js(f"MMUI.unfold('{wid}')")
        b.wait("!!MMUI.st.open", 5)
        self.assertEqual(self.nodes(), 21)
        self.assertEqual(b.js("window.__errs"), [])

    def test_phone(self):
        b = self.b
        mid = http(self.s.base, "/api/mindmaps", [{"op": "new", "title": "Idées", "text": "- A\n- B", "by": "director"}])["ids"][0]
        self.load(390, 844, mobile=True)
        b.js(f"MMUI.openCard('{mid}')")
        b.wait(f"objs.has('m:{mid}')", 5)
        b.wait(f"getComputedStyle(document.querySelector(\"[data-obj='m:{mid}'] .mmap-phone\")).display !== 'none'", 5)
        self.assertIn("PC", b.js(f"document.querySelector(\"[data-obj='m:{mid}'] .mmap-phone\").textContent"))
        b.js(f"MMUI.unfold('m:{mid}')")
        time.sleep(0.5)
        self.assertFalse(b.js("!!MMUI.st.open"), "pas d'édition sur téléphone")
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
