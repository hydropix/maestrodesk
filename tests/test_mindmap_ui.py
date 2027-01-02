"""Mind maps on the desk (docs/mindmap-desk.md, web/static/mindmap-ui.js).
- Static (always run): mindmap-ui.js served by app.py, loaded after mindmap.js and before layout.js (which loads
  app.js), app.js hooks (MMUI.init before the restore loop, window type 'mindmap' restored, PC cards told apart from
  mind map cards), texts ui.mm_* in both catalogues, no class of the mini-map (.mm-*) used by the map.
- Chromium (skipped in `rapide`; tools of test_layout.py, test app.py on a free port, data in a temporary folder):
  floor menu « + Nouvelle mind map » → card + unfolded map with the root in edit mode; 20 ideas with the keyboard only;
  saved on the server; desk shortcuts never reached while unfolded; wheel zoom and drag pan applied to the map (veil
  still covering the screen); undo / redo; Escape folds (desk camera given back); double-click on the card unfolds,
  a click without moving on the background leaves the map open; 409 (changed elsewhere: toast, server version shown); live re-read;
  reload keeps the card and the map; no text out of its box; phone: card with « Ouvrir sur PC », no unfolding.
  Step 4 (test_drag_fold_copy, reduced motion): drag and drop to another parent, drop under itself refused (red frame,
  nothing moves), « + » on hover, chevron folds (hidden count) and unfolds, menu « Couleur », pasted list given back
  by « Copier en texte ».
  test_bar_in_frame: the title bar stays in the band of its frame when the interface is scaled (--ui-k < 1).
  test_menu_under_pointer: the context menu opens at the pointer at 100 % and below, and stays whole near the edges.
  Step 6 (test_proposals, reduced motion): proposals injected through the API (as the Producer's tool does): badge on
  the card, preview (dashed adds, struck delete, old text of a rename, ghost link of a move), × of an add takes its
  child with it, « Rétablir », « Tout accepter » (server map, toast), Ctrl+Z undoes the acceptance in one step (saved,
  the proposal does not come back), two proposals arriving live, op skipped (node deleted meanwhile: toast),
  « Tout refuser ».
Screenshots: MAESTRO_SHOTS=<folder> records mindmap-*.png (unfolded map with a folded branch, its menu, folded card;
dark and light).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_mindmap_ui"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr)
import base64
import json
import re
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server, make_task)
from desk_src import desk_js  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "web" / "static"
UI_JS = STATIC / "mindmap-ui.js"
SHOTS = os.environ.get("MAESTRO_SHOTS")
LIVE = "#world .mmap-scene:not(.mmap-leave)"  # the open map (a folded one fades out for 200 ms)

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
        app = desk_js()
        self.assertLess(app.index("MMUI.init();"), app.index("for (const [id, w] of Object.entries(wins)) {\n  try { restoreWin(id, w);"),
                        "câblage avant la restauration des fenêtres")
        self.assertRegex(app, r"CORE_TYPES = new Set\(\[[^\]]*'mindmap'")
        self.assertIn("else if (w.type === 'mindmap')", app)
        self.assertIn("MMUI.view();", app.split("function applyView()")[1].split("\n}")[0], "voile recalé à chaque vue")
        self.assertIn("pollStep(() => MMUI.poll(D))", app)
        # PC cards m:<machine> vs mind map cards m:<map id>: never a bare startsWith('m:') for machines
        self.assertEqual(re.findall(r"startsWith\('m:'\)", app), ["startsWith('m:')"], "seul isMach teste m:")
        self.assertIn("const isMach = (id) => id.startsWith('m:') && wins[id]?.type !== 'mindmap';", app)

    def test_window_look(self):
        """Unfolded map = a desk window (direction A): frame + title bar, desk materials, palette of desk tokens only."""
        js = UI_JS.read_text(encoding="utf-8")
        for k in ('class="mmap-frame"', 'class="mmap-win"', 'class="mmap-scr"', "win-bar mmap-wbar", "mmap-fold", "mmap-wx", "WIN_ICO.mm"):
            self.assertIn(k, js)
        bar = js.split("function winBar(s)")[1].split("\n  }\n")[0]
        self.assertIn("closest('.mmap-fold,.mmap-wx')) fold()", bar, "× de la barre = replier")
        self.assertNotIn("close(", bar.replace("closest(", ""), "× de la barre ne ferme jamais la fiche")
        css = (STATIC / "app.css").read_text(encoding="utf-8")
        mm = "\n".join(l for l in css.splitlines() if "mmap" in l)
        pal = re.findall(r"--mmap-c(\d):([^;}]+)", mm)
        self.assertEqual(sorted({k for k, _ in pal}), [str(i) for i in range(8)])
        self.assertEqual([v for _, v in pal if not v.startswith("var(--")], [], "palette = couleurs du bureau, aucune teinte propre")
        self.assertNotRegex(mm, r"var\(--(o|o2|o3|v|v2|v3|t|t3)\)", "ni orange, ni violet, ni turquoise")
        for k in (".mmap-win{", "var(--dev-bg)", ".mmap-scr{", "var(--scr-bg)", "background:var(--card-bg)", "background:var(--key-bg)", ".mmap-node.mmap-d1::after{"):
            self.assertIn(k, mm)

    def test_texts(self):
        cat = {n: json.loads((ROOT / "i18n" / f"{n}.json").read_text(encoding="utf-8")) for n in ("fr", "en")}
        used = set(re.findall(r"i18n\.t\('(ui\.mm_\w+)'", UI_JS.read_text(encoding="utf-8") + desk_js()))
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

    def load(self, w=1600, h=1000, mobile=False, theme="dark", calm=False):
        b = self.b
        b.page("Page.enable")
        b.page("Page.addScriptToEvaluateOnNewDocument", source="window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")
        b.page("Page.addScriptToEvaluateOnNewDocument", source=f"localStorage.setItem('maestro-theme', '{theme}')")
        if calm:  # no tween nor fade: positions read at once
            b.page("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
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

    def shot(self, name, sel=None):
        if not SHOTS:
            return
        time.sleep(0.5)
        if sel:
            self.b.js(f"(() => {{ const id = document.querySelector({json.dumps(sel)}).dataset.obj; fit(rectOf(id), 1, true); }})()")
            time.sleep(0.6)
        Path(SHOTS, name).write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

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
        return self.b.js(f"(() => {{ const r = document.querySelector('{LIVE} .mmap-node.mmap-root').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }})()")

    def nid(self, text):
        return self.b.js(f"(() => {{ const m = MMUI.st.open.map; return Object.keys(m.nodes).find((k) => m.nodes[k].text === {json.dumps(text)}) || null; }})()")

    def at(self, text, sel="", fy=0.5):
        """Screen point in the node of that text (sel: one of its parts, e.g. ' .mmap-chev'); fy: height fraction."""
        r = self.b.js(f"(() => {{ const e = document.querySelector('{LIVE} [data-n=\"{self.nid(text)}\"]{sel}'); if (!e) return null; const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }})()")
        self.assertTrue(r, f"{text}{sel} absent")
        return [r[0] + r[2] / 2, r[1] + r[3] * fy]

    def parent(self, text):
        return self.b.js(f"(() => {{ const m = MMUI.st.open.map, p = m.nodes[{json.dumps(self.nid(text))}].parentId; return p ? m.nodes[p].text : null; }})()")

    def saved(self):
        self.b.wait("(() => { const s = MMUI.st.open; return !s.dirty && !s.saving; })()", 5)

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
        self.assertEqual(b.js("document.querySelectorAll('.mmap-node:not(.mmap-meas):not(.mmap-out)').length"), 21)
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
        b.wait("!MMUI.st.open && !document.querySelector('.mmap-scene')", 3)  # faded out, then removed
        b.wait("!T", 20)
        for a, c in zip(b.js("[V.x, V.y, V.z]"), cam):
            self.assertAlmostEqual(a, c, delta=1)
        self.assertEqual(b.js("getComputedStyle(document.querySelector('.hud.nav')).visibility"), "visible")
        b.wait(f"document.querySelector(\"[data-obj='{wid}'] .mmap-count\").textContent.includes('21')", 5)
        self.assertEqual(b.js(f"document.querySelector(\"[data-obj='{wid}'] .mmap-name\").textContent"), "Projet")
        # 7. Double-click on the card unfolds; a click without moving on the background does not fold
        b.wait("!T", 20)
        c = b.js(f"(() => {{ const r = document.querySelector(\"[data-obj='{wid}'] .mmap-face\").getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }})()")
        self.click(c[0], c[1], clicks=2)
        b.wait("!!MMUI.st.open", 5)
        self.assertEqual(self.nodes(), 21)
        # desk window: title bar (root text, « Mind map · 21 idées ») and inset screen at the interface scale whatever the zoom
        self.assertEqual(b.js("document.querySelector('.mmap-wbar .mmap-wname').textContent"), "Projet")
        self.assertIn("21", b.js("document.querySelector('.mmap-wbar .mmap-wsub').textContent"))
        fr = b.js("(() => { const r = document.querySelector('.mmap-scr').getBoundingClientRect(), v = vp.getBoundingClientRect(); return [r.left - v.left, r.top - v.top, v.right - r.right, v.bottom - r.bottom]; })()")
        k = b.js("uiK()")
        for a, e in zip(fr, [32, 66, 32, 32]):
            self.assertAlmostEqual(a, e * k, delta=2)
        p = self.veil_free()
        self.click(p[0], p[1])
        time.sleep(0.6)
        self.assertTrue(b.js("!!MMUI.st.open"), "un clic dans le vide ne replie pas")
        # outside the window (on the margin of the veil) neither
        self.click(8, 8)
        time.sleep(0.6)
        self.assertTrue(b.js("!!MMUI.st.open"), "un clic hors de la fenêtre ne replie pas")
        c = self.center(".mmap-wbar .mmap-fold")
        self.click(c[0], c[1])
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
        # 10. « Replier » of the title bar folds; × of the bar folds too: the card stays on the desk, at its place
        c = self.center(".mmap-wbar .mmap-fold")
        self.click(c[0], c[1])
        b.wait("!MMUI.st.open && !document.querySelector('.mmap-wbar')", 3)
        b.wait("!T", 20)
        b.js(f"MMUI.unfold('{wid}')")
        b.wait("!!MMUI.st.open", 5)
        at = b.js(f"JSON.stringify(pos['{wid}'])")
        c = self.center(".mmap-wbar .mmap-wx")
        self.click(c[0], c[1])
        b.wait("!MMUI.st.open && !document.querySelector('.mmap-wbar')", 5)
        b.wait("!T", 20)
        self.assertTrue(b.js(f"objs.has('{wid}') && !!wins['{wid}']"), "× de la carte dépliée : la fiche reste sur le bureau")
        self.assertEqual(b.js(f"JSON.stringify(pos['{wid}'])"), at, "fiche à sa place")
        self.assertFalse(b.js(f"objs.get('{wid}').classList.contains('mmap-open')"), "fiche de nouveau visible")
        self.assertEqual(self.server(mid)["nodes"][self.server(mid)["rootId"]]["text"], "Version serveur")
        self.assertEqual(b.js("window.__errs"), [])

    def test_bar_in_frame(self):
        """Title bar centred in the band above the inset screen, aligned with its sides, whatever the interface scale."""
        b = self.b
        mid = http(self.s.base, "/api/mindmaps", [{"op": "new", "title": "Plan", "text": "- A\n  - A1\n- B", "by": "director"}])["ids"][0]
        self.load(1300, 900, calm=True)
        b.js(f"MMUI.openCard('{mid}')")
        b.wait(f"objs.has('m:{mid}')", 5)
        gaps = """(() => { const R = (q) => document.querySelector(q).getBoundingClientRect(), w = R('.mmap-win'), s = R('.mmap-scr'), t = R('.mmap-wbar'), k = uiK();
          return [t.top - w.top, s.top - t.bottom, t.left - s.left, s.right - t.right].map((v) => Math.round(v / k * 10) / 10); })()"""
        # Opened at 1300 px, then resized while unfolded
        for w, h, dpr, scaled in ((1300, 900, 1, True), (1300, 900, 1.25, True), (1600, 1000, 1, True), (1900, 1000, 1, False)):
            b.page("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=dpr, mobile=False)
            b.wait(f"innerWidth === {w} && (uiK() < 1) === {json.dumps(scaled)}", 5)
            if not b.js("!!MMUI.st.open"):
                b.js(f"MMUI.unfold('m:{mid}')")
                b.wait("!!MMUI.st.open && !!MMUI.st.open.lay", 5)
            b.wait("!T", 20)
            b.js("(async () => { await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); })()")
            self.shot(f"mindmap-bar-{w}-{dpr}.png")
            with self.subTest(width=w, dpr=dpr):
                for got, want in zip(b.js(gaps), (6, 6, 0, 0)):
                    self.assertAlmostEqual(got, want, delta=1.5)
        self.assertEqual(b.js("window.__errs"), [])

    def test_menu_under_pointer(self):
        """The context menu opens at the pointer whatever the interface scale, and stays whole near the right and bottom."""
        b = self.b
        mid = http(self.s.base, "/api/mindmaps", [{"op": "new", "title": "Plan", "text": "- A\n- B", "by": "director"}])["ids"][0]
        self.load(1300, 900, calm=True)
        b.js(f"MMUI.openCard('{mid}')")
        b.wait(f"objs.has('m:{mid}')", 5)
        for w, h, scaled in ((1300, 900, True), (1900, 1000, False)):
            b.screen(w, h)
            b.wait(f"innerWidth === {w} && (uiK() < 1) === {json.dumps(scaled)}", 5)
            if not b.js("!!MMUI.st.open"):
                b.js(f"MMUI.unfold('m:{mid}')")
            b.wait("!!MMUI.st.open && !!MMUI.st.open.lay", 5)
            b.wait("!T", 20)
            for where, tx, ty in (("middle", w * 0.55, h * 0.3), ("corner", w - 90, h - 90)):
                with self.subTest(width=w, where=where):
                    if b.js("!!document.querySelector('.mmap-menu')"):  # left open by a failed case: it would eat the drag
                        self.key("Escape")
                    # pan the map (drag on the veil) until node B is at the target point
                    p0 = self.at("B")
                    dx, dy = tx - p0[0], ty - p0[1]
                    # a veil point from which the whole drag stays inside the window
                    v = b.js(f"(() => {{ for (let y = 60; y < {h} - 10; y += 23) for (let x = 20; x < {w} - 10; x += 29) {{ const X = x + ({dx}), Y = y + ({dy}); if (X > 5 && X < {w} - 5 && Y > 5 && Y < {h} - 5 && document.elementFromPoint(x, y)?.classList.contains('mmap-veil')) return [x, y]; }} return null; }})()")
                    self.assertTrue(v, "no veil point to drag from")
                    self.mouse(v[0], v[1], v[0] + dx, v[1] + dy)
                    x, y = self.at("B")
                    self.assertAlmostEqual(x, tx, delta=5)
                    self.assertAlmostEqual(y, ty, delta=5)
                    for t, buttons in (("mousePressed", 2), ("mouseReleased", 0)):
                        b.page("Input.dispatchMouseEvent", type=t, x=x, y=y, button="right", buttons=buttons, clickCount=1)
                    b.wait("!!document.querySelector('.mmap-menu')", 3)
                    self.shot(f"mindmap-menu-{where}-{w}.png")
                    left, top, right, bottom, vw, vh = b.js("(() => { const r = document.querySelector('.mmap-menu').getBoundingClientRect(), v = vp.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom, v.right, v.bottom]; })()")
                    if where == "middle":  # room on the right and below: top left corner under the pointer
                        self.assertAlmostEqual(left, x, delta=1.5)
                        self.assertAlmostEqual(top, y, delta=1.5)
                    else:  # no room: 8 px from the right and bottom edges
                        self.assertAlmostEqual(right, vw - 8, delta=1.5)
                        self.assertAlmostEqual(bottom, vh - 8, delta=1.5)
                    self.key("Escape")
                    b.wait("!document.querySelector('.mmap-menu')", 3)
        self.assertEqual(b.js("window.__errs"), [])

    def test_drag_fold_copy(self):
        b = self.b
        mid = http(self.s.base, "/api/mindmaps", [{"op": "new", "title": "Plan", "text": "- A\n  - A1\n  - A2\n- B", "by": "director"}])["ids"][0]
        self.load(calm=True)
        b.js(f"MMUI.openCard('{mid}')")
        b.wait(f"objs.has('m:{mid}')", 5)
        b.js(f"MMUI.unfold('m:{mid}')")
        b.wait("!!MMUI.st.open && !!MMUI.st.open.lay", 5)
        b.wait("!T", 20)
        # 1. Drag A1 onto the middle of B: child of B, saved
        p0, p1 = self.at("A1"), self.at("B")
        self.mouse(p0[0], p0[1], p1[0], p1[1], steps=12)
        self.assertEqual(self.parent("A1"), "B", "glisser-déposer : nouveau parent")
        self.assertTrue(b.js("!document.querySelector('.mmap-ghost') && document.querySelector('.mmap-drop').hidden"), "fantôme et repère retirés")
        self.saved()
        m = self.server(mid)
        self.assertEqual([m["nodes"][k]["text"] for k in m["nodes"][[k for k in m["nodes"] if m["nodes"][k]["text"] == "B"][0]]["children"]], ["A1"])
        # 2. Drop of A on its own child A2: red frame while dragging, nothing moves, toast
        p0, p1 = self.at("A"), self.at("A2")
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=p0[0], y=p0[1])
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=p0[0], y=p0[1], button="left", buttons=1, clickCount=1)
        for k in range(1, 11):
            b.page("Input.dispatchMouseEvent", type="mouseMoved", x=p0[0] + (p1[0] - p0[0]) * k / 10, y=p0[1] + (p1[1] - p0[1]) * k / 10, button="left", buttons=1)
            time.sleep(0.02)
        self.assertTrue(b.js("(() => { const d = document.querySelector('.mmap-drop'); return !d.hidden && d.classList.contains('no'); })()"), "repère « interdit »")
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=p1[0], y=p1[1], button="left", buttons=0, clickCount=1)
        time.sleep(0.3)
        self.assertEqual(self.parent("A"), "Plan")
        self.assertEqual(self.parent("A2"), "A")
        self.assertIn("elle-même", b.js("document.getElementById('toast').textContent"))
        # 3. « + » shows on hover
        p = self.at("B")
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=p[0], y=p[1])
        time.sleep(0.2)
        self.assertEqual(b.js(f"getComputedStyle(document.querySelector('{LIVE} [data-n=\"{self.nid('B')}\"] .mmap-plus')).opacity"), "1", "« + » au survol")
        # 4. Chevron of A: folds (hidden count shown, A2 gone), then unfolds
        c = self.at("A", " .mmap-chev")
        self.click(c[0], c[1])
        b.wait(f"MMUI.st.open.map.nodes['{self.nid('A')}'].collapsed === true", 3)
        self.assertIn("1", b.js(f"document.querySelector('{LIVE} [data-n=\"{self.nid('A')}\"] .mmap-chev.folded').textContent"), "nombre d'idées cachées")
        self.assertFalse(b.js(f"!!document.querySelector('{LIVE} [data-n=\"{self.nid('A2')}\"]')"), "A2 caché")
        self.saved()
        self.assertTrue(self.server(mid)["nodes"][self.nid("A")].get("collapsed"), "repli enregistré")
        b.wait("!T", 20)
        self.shot("mindmap-depliee-branche-pliee-sombre.png")
        c = self.at("A", " .mmap-chev")
        self.click(c[0], c[1])
        b.wait(f"!MMUI.st.open.map.nodes['{self.nid('A')}'].collapsed", 3)
        self.assertTrue(b.js(f"!!document.querySelector('{LIVE} [data-n=\"{self.nid('A2')}\"]')"), "A2 de retour")
        # 5. Menu « Couleur » on B
        p = self.at("B")
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=p[0], y=p[1], button="right", buttons=2, clickCount=1)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=p[0], y=p[1], button="right", buttons=0, clickCount=1)
        b.wait("!!document.querySelector('.mmap-menu')", 3)
        self.shot("mindmap-menu-sombre.png")
        sw = b.js("(() => { const r = document.querySelector('.mmap-menu [data-c=c3]').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()")
        self.click(sw[0], sw[1])
        self.assertFalse(b.js("!!document.querySelector('.mmap-menu')"), "menu fermé")
        self.assertEqual(b.js(f"MMUI.st.open.map.nodes['{self.nid('B')}'].color"), "c3")
        self.assertTrue(b.js("!!MMUI.st.open"), "la carte reste dépliée")
        # 6. A list pasted under the root comes back, indented under it, from « Copier en texte »
        r = self.at("Plan")
        self.click(r[0], r[1])
        listing = "- Idée 1\n  - Sous-idée\n- Idée 2"
        b.js("(() => { const dt = new DataTransfer(); dt.setData('text/plain', %s); document.activeElement.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true })); })()" % json.dumps(listing))
        self.assertEqual(self.parent("Idée 1"), "Plan", "liste collée sous la racine")
        self.click(r[0], r[1])
        b.js("window.__copied = null; const o = DataTransfer.prototype.setData; DataTransfer.prototype.setData = function (t, v) { window.__copied = v; return o.call(this, t, v); }")
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=r[0], y=r[1], button="right", buttons=2, clickCount=1)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=r[0], y=r[1], button="right", buttons=0, clickCount=1)
        b.wait("!!document.querySelector('.mmap-menu [data-act=copy]')", 3)
        cp = b.js("(() => { const r = document.querySelector('.mmap-menu [data-act=copy]').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()")
        self.click(cp[0], cp[1])  # a real click: the copy needs a user gesture
        copied = b.js("window.__copied")
        self.assertTrue(copied and copied.startswith("- Plan\n"), repr(copied))
        self.assertIn("\n".join("  " + x for x in listing.split("\n")), copied, "la liste collée revient telle quelle, sous la racine")
        self.assertEqual(copied, b.js("MindMap.exportOutline(MMUI.st.open.map)"))
        self.assertIn("Copié", b.js("document.getElementById('toast').textContent"))
        # 7. Screenshots: unfolded and folded, dark then light
        self.key("Escape")
        b.wait("!MMUI.st.open", 3)
        self.shot("mindmap-repliee-sombre.png", f"[data-obj='m:{mid}']")
        b.js("document.documentElement.setAttribute('data-theme', 'light')")
        self.shot("mindmap-repliee-clair.png", f"[data-obj='m:{mid}']")
        b.js(f"MMUI.unfold('m:{mid}')")
        b.wait("!!MMUI.st.open", 5)
        b.wait("!T", 20)
        self.shot("mindmap-depliee-clair.png")
        b.js("document.documentElement.setAttribute('data-theme', 'dark')")
        self.shot("mindmap-depliee-sombre.png")
        self.assertEqual(b.js("window.__errs"), [])

    def center(self, sel):
        r = self.b.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}); if (!e) return null; const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }})()")
        self.assertTrue(r, f"{sel} absent")
        return r

    def drawn(self, text):
        """Node id of that text in the map drawn (the preview's when a proposal is shown)."""
        return self.b.js(f"(() => {{ const m = MMUI.st.open.drawn; return Object.keys(m.nodes).find((k) => m.nodes[k].text === {json.dumps(text)}) || null; }})()")

    def test_proposals(self):
        b = self.b
        mid = http(self.s.base, "/api/mindmaps", [{"op": "new", "title": "Plan", "text": "- A\n  - A1\n  - A2\n- B\n- C", "by": "director"}])["ids"][0]
        m = self.server(mid)
        ids = {n["text"]: k for k, n in m["nodes"].items()}
        texts = lambda: sorted(n["text"] for n in self.server(mid)["nodes"].values())  # noqa: E731
        http(self.s.base, "/api/mindmaps", [{"op": "propose", "id": mid, "by": "producer", "note": "Structurer A", "ops": [
            {"op": "add", "ref": "n1", "parent": ids["A"], "text": "Nouvelle"}, {"op": "add", "ref": "n2", "parent": "n1", "text": "Sous-idée"},
            {"op": "rename", "id": ids["B"], "text": "B renommée"}, {"op": "move", "id": ids["A1"], "parent": ids["C"]},
            {"op": "del", "id": ids["A2"]}, {"op": "add", "ref": "s1", "parent": ids["C"], "text": "Frère 1"},
            {"op": "add", "ref": "s2", "parent": ids["C"], "text": "Frère 2"}]}])
        self.load(calm=True)
        b.js(f"MMUI.openCard('{mid}')")
        b.wait(f"objs.has('m:{mid}')", 5)
        # 1. Badge on the folded card
        b.wait(f"!document.querySelector(\"[data-obj='m:{mid}'] .mmap-badge\").hidden", 5)
        self.assertEqual(b.js(f"document.querySelector(\"[data-obj='m:{mid}'] .mmap-badge\").textContent"), "1 proposition")
        # 2. Unfolded: the proposal previewed at once, the map itself unchanged
        b.js(f"MMUI.unfold('m:{mid}')")
        b.wait("!!MMUI.st.open && !!MMUI.st.open.lay", 5)
        b.wait("!T", 20)
        self.assertEqual(b.js("MMUI.st.open.pv"), self.server(mid)["pending"][0]["pid"], "prévisualisée à l'ouverture")
        self.assertEqual(b.js("document.querySelector('.mmap-props .mmap-lot.cur .mmap-lot-note').textContent"), "Structurer A")
        self.assertEqual(b.js(f"[...document.querySelectorAll('{LIVE} .mmap-node.p-add .mmap-t')].map((e) => e.textContent).sort()"), ["Frère 1", "Frère 2", "Nouvelle", "Sous-idée"])
        self.assertTrue(b.js(f"document.querySelector('{LIVE} [data-n=\"{ids['A2']}\"]').classList.contains('p-del')"), "suppression barrée")
        self.assertEqual(b.js(f"document.querySelector('{LIVE} [data-n=\"{ids['B']}\"] .mmap-was').textContent"), "B", "ancien texte barré")
        self.assertEqual(b.js(f"document.querySelector('{LIVE} [data-n=\"{ids['B']}\"] .mmap-t').textContent"), "B renommée")
        self.assertEqual(b.js(f"document.querySelectorAll('{LIVE} .mmap-links path.mmap-pghost').length"), 1, "lien fantôme du déplacement")
        self.assertTrue(b.js(f"document.querySelector('{LIVE} [data-n=\"{ids['A1']}\"]').classList.contains('p-move')"))
        self.assertEqual(len(self.server(mid)["nodes"]), 6, "rien d'appliqué avant d'accepter")
        self.shot("mindmap-propositions-sombre.png")
        # 3. × on two sibling adds, one after the other (preview ids are renumbered: each × still names its own node)
        for t in ("Frère 1", "Frère 2"):
            c = self.center(f"{LIVE} [data-n=\"{self.drawn(t)}\"] .mmap-px")
            self.click(c[0], c[1])
            self.assertIsNone(self.drawn(t), t)
        self.assertEqual(b.js(f"[...document.querySelectorAll('{LIVE} .mmap-node.p-add .mmap-t')].map((e) => e.textContent).sort()"), ["Nouvelle", "Sous-idée"])
        # 3b. × on an add: its child leaves with it; « Rétablir »; × on the child only
        c = self.center(f"{LIVE} [data-n=\"{self.drawn('Nouvelle')}\"] .mmap-px")
        self.click(c[0], c[1])
        self.assertEqual(b.js(f"document.querySelectorAll('{LIVE} .mmap-node.p-add').length"), 0, "× retire aussi l'enfant proposé")
        self.assertIn("3 retirées", b.js("document.querySelector('.mmap-lot.cur .mmap-lot-n').textContent"))
        c = self.center(".mmap-props .mmap-lot-back")
        self.click(c[0], c[1])
        self.assertEqual(b.js(f"document.querySelectorAll('{LIVE} .mmap-node.p-add').length"), 4, "Rétablir : tout revient")
        for t in ("Frère 1", "Frère 2"):
            c = self.center(f"{LIVE} [data-n=\"{self.drawn(t)}\"] .mmap-px")
            self.click(c[0], c[1])
        c = self.center(f"{LIVE} [data-n=\"{self.drawn('Sous-idée')}\"] .mmap-px")
        self.click(c[0], c[1])
        self.assertEqual(b.js(f"[...document.querySelectorAll('{LIVE} .mmap-node.p-add .mmap-t')].map((e) => e.textContent)"), ["Nouvelle"])
        # 4. « Tout accepter »: server map, toast, panel gone
        c = self.center(".mmap-props .mmap-lot.cur [data-pa=ok]")
        self.click(c[0], c[1])
        b.wait("document.getElementById('toast').textContent.includes('acceptée')", 5)
        srv = self.server(mid)
        self.assertEqual(srv["pending"], [])
        self.assertEqual(texts(), sorted(["Plan", "A", "A1", "B renommée", "C", "Nouvelle"]), "accepté sans l'idée retirée, A2 supprimée")
        self.assertEqual(srv["nodes"][ids["A1"]]["parentId"], ids["C"], "A1 déplacée sous C")
        self.assertFalse(b.js("!!document.querySelector('.mmap-props')"))
        self.assertIsNone(b.js("MMUI.st.open.pv"))
        # 5. Ctrl+Z: the whole acceptance undone in one step, saved; the proposal does not come back
        self.key("z", CTRL)
        self.assertIsNone(self.nid("Nouvelle"))
        self.assertIsNotNone(self.nid("A2"))
        self.saved()
        self.assertEqual(texts(), sorted(["Plan", "A", "A1", "A2", "B", "C"]), "annulation enregistrée")
        self.assertEqual(self.server(mid)["pending"], [], "la proposition ne revient pas")
        # 6. Two proposals arrive while the map is open: shown live, not previewed
        for note, ops in (("Renommer A1", [{"op": "rename", "id": ids["A1"], "text": "A1 bis"}, {"op": "add", "ref": "x", "parent": ids["B"], "text": "Sous B"}]),
                          ("Ajouter Y", [{"op": "add", "ref": "y", "parent": ids["C"], "text": "Y"}])):
            http(self.s.base, "/api/mindmaps", [{"op": "propose", "id": mid, "by": "producer", "note": note, "ops": ops}])
        b.wait("document.querySelectorAll('.mmap-props .mmap-lot').length === 2", 15)
        self.assertIsNone(b.js("MMUI.st.open.pv"))
        # 7. A1 deleted on the page meanwhile: accepting the first one skips its rename (toast), applies the rest
        p = self.at("A1")
        self.click(p[0], p[1])
        self.key("Delete")
        self.saved()
        self.assertNotIn("A1", texts())
        c = self.center(".mmap-props .mmap-lot [data-pa=see]")
        self.click(c[0], c[1])
        self.assertIn("impossible", b.js("document.querySelector('.mmap-lot.cur .mmap-lot-n').textContent"))
        self.assertEqual(b.js("document.querySelector('.mmap-lot.cur .mmap-lot-note').textContent"), "Renommer A1")
        c = self.center(".mmap-props .mmap-lot.cur [data-pa=ok]")
        self.click(c[0], c[1])
        b.wait("document.getElementById('toast').textContent.includes('ignorée')", 5)
        self.assertIn("Sous B", texts())
        self.assertNotIn("A1 bis", texts())
        # 8. « Tout refuser » on the last one (previewed next)
        b.wait("document.querySelector('.mmap-lot.cur .mmap-lot-note')?.textContent === 'Ajouter Y'", 3)
        c = self.center(".mmap-props .mmap-lot.cur [data-pa=no]")
        self.click(c[0], c[1])
        b.wait("!document.querySelector('.mmap-props')", 5)
        self.assertEqual(self.server(mid)["pending"], [])
        self.assertNotIn("Y", texts())
        self.key("Escape")
        b.wait("!MMUI.st.open", 3)
        b.wait(f"document.querySelector(\"[data-obj='m:{mid}'] .mmap-badge\").hidden", 5)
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
