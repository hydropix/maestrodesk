"""Folding of desk windows ("-" / "+", winMin in web/static/app.js).
End to end in headless Chromium (CDP over a pipe) on a test desk (Web of test_reunions: fake HOME,
fake worker, free port): button on each window type, bar alone, content and scrolling kept, state
sent in the desktop layout and restored on reload, nothing on phone.
Screenshot: MAESTRO_SHOTS=<folder>. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_repli"""
import base64
import json
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_reunions as tr  # noqa: E402

TYPES = ["doc", "code", "img", "meet", "task", "report", "box", "mem", "hist", "aside", "dec"]
LONG_MD = "# Plan de test\n\n" + "\n\n".join(f"## Partie {i}\n\nParagraphe {i} : du texte pour remplir la feuille." for i in range(80))
LONG_TXT = "\n".join(f"ligne {i} = {i * i}" for i in range(400))
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z/C/HgAGgwJ/lK3Q6wAAAABJRU5ErkJggg==")


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestRepli(unittest.TestCase):
    def setUp(self):
        self.w = tr.Web()
        (self.w.home / "uploads").mkdir(mode=0o700, exist_ok=True)
        (Path(self.w.env["MAESTRO_OPEN_LOOPS"])).write_text(json.dumps({"items": [
            {"id": "sauvegarde", "project": "proj", "question": "Garder la sauvegarde ?", "status": "open", "asked_at": "2026-12-07T10:00:00"}]}))
        self.prof = tempfile.TemporaryDirectory(prefix="repli-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def upload(self, name, data):
        req = urllib.request.Request(self.w.base + "/api/upload", data=data, headers={"X-Maestro": "1", "X-Filename": name,
                                                                                         "Content-Type": "application/octet-stream"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    def load(self, w=1600, h=1000, mobile=False):
        self.b.screen(w, h, mobile)
        self.b.goto(self.w.base + "/")
        self.b.wait("typeof MaestroLayout === 'object' && !!document.querySelector('[data-meet-new]') && document.getElementById('net-led').className.includes('led-t')", 20)
        self.b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")

    def server_wins(self):
        return (self.w.call("/api/layout?c=desktop")[1].get("layout") or {}).get("wins") or {}

    def wait_server(self, pred):
        for _ in range(60):
            v = self.server_wins()
            if pred(v):
                return v
            time.sleep(0.2)
        self.fail(f"disposition serveur : {v!r}")

    def click_el(self, sel):
        """Real mouse click (dragging objects captures the pointer: an el.click() would not see it)."""
        b = self.b
        b.js(f"(() => {{ const e = document.querySelector({json.dumps(sel)}); const id = e.closest('[data-obj]').dataset.obj; toFront(id); fit(rectOf(id), 1, true); }})()")
        time.sleep(0.3)
        x, y = b.js(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
        self.assertTrue(b.js(f"document.elementFromPoint({x}, {y})?.closest({json.dumps(sel)}) === document.querySelector({json.dumps(sel)})"), sel)
        for t in ("mouseMoved", "mousePressed", "mouseReleased"):
            b.page("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", buttons=1 if t == "mousePressed" else 0, clickCount=1)
        time.sleep(0.2)

    def shot(self, name):
        if tr.SHOTS:
            time.sleep(0.4)
            Path(tr.SHOTS, name).write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

    def open_all(self, md, txt, png, mid):
        b = self.b
        b.js(f"openWin({json.dumps(md)}); openWin({json.dumps(txt)}); openWin({json.dumps(png)});"
             f"openMeetWin({json.dumps(mid)}); openTaskWin('1207-120000-aaaa'); openReportWin('1207-120000-bbbb');"
             "boxAdd(boxItem('report', '1207-120000-cccc'), false); openMemWin(); openHistWin(); openDecWin('l:sauvegarde');"
             "openAside({quote: 'Un passage cité', source: {label: 'conversation'}});")
        b.wait("document.querySelectorAll('section.win').length === 11 && !!document.querySelector('.win-doc .win-md') && !!document.querySelector('.win-listing')", 20)

    def ids(self):
        return self.b.js("""(() => { const o = {}; for (const e of document.querySelectorAll('section.win')) {
            const c = e.classList, k = c.contains('win-doc') ? 'doc' : c.contains('win-photo') ? 'img' : c.contains('win-sheet') ? 'code'
              : c.contains('adwin') || c.contains('dwin') ? 'dec' : c.contains('aswin') ? 'aside' : c.contains('fbox') ? 'box' : c.contains('rwin') ? 'report'
              : c.contains('hwin') ? 'hist' : c.contains('wtool') ? 'mem' : c.contains('mwin') ? 'meet' : 'task';
            o[k] = e.dataset.obj; } return o; })()""")

    def test_repli_toutes_fenetres(self):
        b, w = self.b, self.w
        md = {**self.upload("plan.md", LONG_MD.encode()), "kind": "md"}
        txt = {**self.upload("journal.txt", LONG_TXT.encode()), "kind": "text"}
        png = {**self.upload("photo.png", PNG), "kind": "image"}
        mid = w.call("/api/meeting/open", {"project": "proj", "subject": "Refonte de l’import"})[1]["meeting"]["id"]
        tr.wait_for(lambda: w.turn_done(mid), 30)
        self.load()
        self.open_all(md, txt, png, mid)
        ids = self.ids()
        self.assertEqual(sorted(ids), sorted(TYPES))
        b.wait("document.querySelector('.mwin .mt-chip-p .mt-chip-t').textContent === 'proj'", 15)
        # Each window: "-" right before "x"
        for k, i in ids.items():
            sel = f"[data-obj='{i}']"
            self.assertEqual(b.js(f"(() => {{ const m = document.querySelector(\"{sel} .win-min\"); return [m.querySelector('path').getAttribute('d'), m.nextElementSibling.matches('.win-x, .fbox-x')]; }})()"), ["M6 15l6-6 6 6", True], k)  # box: x = Empty

        # Scrolling noted before folding: document in the middle, listing, meeting thread at the bottom
        doc, code, meet = (f"[data-obj='{ids[k]}']" for k in ("doc", "code", "meet"))
        b.js(f"document.querySelector(\"{doc} .win-body\").scrollTop = 900; document.querySelector(\"{code} .win-body\").scrollTop = 1200;"
             f"const m = document.querySelector(\"{meet} .mt-body\"); m.scrollTop = m.scrollHeight;")
        b.js(f"document.querySelector(\"{meet} .mt-in\").value = 'brouillon gardé'")
        mtop = b.js(f"document.querySelector(\"{meet} .mt-body\").scrollTop")
        h0 = {k: b.js(f"document.querySelector(\"[data-obj='{i}']\").offsetHeight") for k, i in ids.items()}
        for k, i in ids.items():
            self.click_el(f"[data-obj='{i}'] .win-min")
            sel = f"[data-obj='{i}']"
            st = b.js(f"""(() => {{ const e = document.querySelector("{sel}"), bar = e.querySelector('.win-bar');
                return {{min: e.classList.contains('min'), h: e.offsetHeight, bar: bar.offsetHeight, btn: e.querySelector('.win-min path').getAttribute('d'),
                         label: e.querySelector('.win-min').getAttribute('aria-label'), name: e.querySelector('.win-name').textContent,
                         body: !!e.querySelector('.win-body, .fbox-well, .ad-body') && getComputedStyle(e.querySelector('.win-body, .fbox-well, .ad-body')).display}}; }})()""")
            self.assertTrue(st["min"], k)
            self.assertEqual((st["btn"], st["label"]), ("M6 9l6 6 6-6", "Déplier"), k)
            self.assertEqual(st["body"], "none", k)
            self.assertLess(st["h"], min(h0[k], 200), (k, st))
            self.assertTrue(st["name"].strip(), k)
        # Header of a folded meeting: type, subject, project lead . machine
        self.assertEqual(b.js(f"[...document.querySelectorAll(\"{meet} .mt-with, {meet} .win-name, {meet} .mt-chip-p, {meet} .mt-chip-m\")].map((e) => e.offsetHeight > 0 && e.textContent.trim())"),
                         ["Réunion avec le lead proj · labo", "Refonte de l’import", "proj", "Labo"])
        self.wait_server(lambda v: all(v.get(i, {}).get("min") for k, i in ids.items() if k != "aside"))
        self.assertEqual(b.js("window.__errs"), [])
        if tr.SHOTS:  # rows in two columns, far from the console, in both themes
            b.js("""(() => { const y = [0, 0]; [...document.querySelectorAll('section.win')].forEach((e, i) => { const c = i % 2, id = e.dataset.obj;
                pos[id] = [-3000 + c * 860, y[c]]; y[c] += e.offsetHeight + 36; placeObj(id); });
                fit({x: -3060, y: -60, w: 1760, h: Math.max(...y) + 100}, 1, true); })()""")
            theme = b.js("document.documentElement.dataset.theme || ''")
            for t in ("light", "dark"):
                b.js(f"document.documentElement.dataset.theme = '{t}'")
                time.sleep(0.8)
                self.shot(f"fenetres-repliees-{t}.png")
            b.js(f"document.documentElement.dataset.theme = '{theme}'")

        # Unfold: scrolling and draft intact
        for k in ("doc", "code", "meet"):
            self.click_el(f"[data-obj='{ids[k]}'] .win-min")
        self.assertEqual(b.js(f"document.querySelector(\"{doc} .win-body\").scrollTop"), 900)
        self.assertEqual(b.js(f"document.querySelector(\"{code} .win-body\").scrollTop"), 1200)
        self.assertEqual(b.js(f"document.querySelector(\"{meet} .mt-body\").scrollTop"), mtop)
        self.assertEqual(b.js(f"document.querySelector(\"{meet} .mt-in\").value"), "brouillon gardé")
        self.assertEqual(b.js(f"document.querySelector(\"{doc}\").offsetHeight"), h0["doc"])
        self.wait_server(lambda v: not v.get(ids["doc"], {}).get("min") and v.get(ids["mem"], {}).get("min"))

        # Reload: folded as before ("+"), unfolded stay unfolded
        self.load()
        b.wait(f"!!document.querySelector(\"[data-obj='{ids['mem']}']\") && !!document.querySelector(\"{meet}\")", 15)
        for k, i in ids.items():
            if k == "aside":
                continue
            want = k not in ("doc", "code", "meet")
            self.assertEqual(b.js(f"(() => {{ const e = document.querySelector(\"[data-obj='{i}']\"); return [e.classList.contains('min'), e.querySelector('.win-min path').getAttribute('d')]; }})()"),
                             [want, "M6 9l6 6 6-6" if want else "M6 15l6-6 6 6"], k)
        # Reopening a folded window (Memory, report) unfolds it
        b.js(f"openMemWin(); openReportWin('1207-120000-bbbb')")
        self.assertFalse(b.js(f"document.querySelector(\"[data-obj='{ids['mem']}']\").classList.contains('min')"))
        self.assertFalse(b.js(f"document.querySelector(\"[data-obj='{ids['report']}']\").classList.contains('min')"))
        self.assertEqual(b.js("window.__errs"), [])

    def ink(self, sel):
        """Ink of the icon in the button, measured against the **painted** edges of the button: the engine rounds to
        the CSS pixel the position of the button and that of its icon together, the layout rectangle may differ by
        1/4 px.
        Screenshots with and without the icon, plain black button and white icon (difference = exact coverage), read in
        a canvas. Returns the offset (CSS px) of the center of the ink box (50 % threshold) and of the centroid from the
        center of the button."""
        b, M = self.b, 3
        r = b.js(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }})()")
        clip = {"x": r[0] - M, "y": r[1] - M, "width": r[2] + 2 * M, "height": r[3] + 2 * M, "scale": 1}
        shot = lambda: b.page("Page.captureScreenshot", format="png", clip=clip)["data"]
        style = lambda bg, sh, col: b.js(f"Object.assign(document.querySelector({json.dumps(sel)}).style, {{background: '{bg}', boxShadow: '{sh}', color: '{col}'}})")
        vis = lambda v: b.js(f"document.querySelector({json.dumps(sel)} + ' svg').style.visibility = '{v}'")
        real = shot()  # real look (board)
        style("#000", "none", "#fff")
        on = shot()
        vis("hidden")
        off = shot()
        vis("")
        style("", "", "")
        res = b.js(f"""(async () => {{
          const load = (d) => new Promise((ok) => {{ const i = new Image(); i.onload = () => ok(i); i.src = 'data:image/png;base64,' + d; }});
          const [a, z] = await Promise.all([load('{on}'), load('{off}')]);
          const px = (im) => {{ const c = document.createElement('canvas'); c.width = im.width; c.height = im.height;
            const g = c.getContext('2d'); g.drawImage(im, 0, 0); return g.getImageData(0, 0, im.width, im.height).data; }};
          const A = px(a), Z = px(z), W = a.width, H = a.height;
          const blk = (x, y) => {{ const k = (y * W + x) * 4; return Z[k] + Z[k + 1] + Z[k + 2] < 8; }};
          const my = H >> 1, mx = W >> 1;
          let bx0 = 0, bx1 = W - 1, by0 = 0, by1 = H - 1;
          while (bx0 < W - 1 && !blk(bx0, my)) bx0++; while (bx1 > 0 && !blk(bx1, my)) bx1--;
          while (by0 < H - 1 && !blk(mx, by0)) by0++; while (by1 > 0 && !blk(mx, by1)) by1--;
          const cx = (bx0 + bx1 + 1) / 2, cy = (by0 + by1 + 1) / 2;
          let x0 = W, y0 = H, x1 = -1, y1 = -1, sx = 0, sy = 0, sw = 0;
          for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {{
            const k = (y * W + x) * 4, d = (A[k] - Z[k] + A[k + 1] - Z[k + 1] + A[k + 2] - Z[k + 2]) / 3;
            if (d <= 0) continue;
            if (d > 127) {{ x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }}
            sx += d * (x + .5); sy += d * (y + .5); sw += d; }}
          return {{W, btn: [bx1 - bx0 + 1, by1 - by0 + 1], c: [cx, cy], box: [(x0 + x1 + 1) / 2 - cx, (y0 + y1 + 1) / 2 - cy],
                   mass: [sx / sw - cx, sy / sw - cy], size: [x1 - x0 + 1, y1 - y0 + 1]}};
        }})()""")
        f = res["W"] / clip["width"]
        cv = lambda key: [v / f for v in res[key]]
        return {"box": cv("box"), "mass": cv("mass"), "size": cv("size"), "btn": cv("btn"), "c": res["c"], "on": real}

    def test_chevron_centre(self):
        """Fold button chevron centered in the painted button, in both states and both themes, on a
        normal button (task, 34 px), on paper (document, 30 px) and on the To decide ticket; real rendering at x8."""
        b = self.b
        md = {**self.upload("plan.md", LONG_MD.encode()), "kind": "md"}
        self.load(1400, 900)
        b.page("Emulation.setDeviceMetricsOverride", width=1400, height=900, deviceScaleFactor=8, mobile=False)
        b.js(f"openTaskWin('1207-120000-aaaa'); openWin({json.dumps(md)}); openDecWin('l:sauvegarde')")
        b.wait("document.querySelectorAll('section.win').length === 3")
        b.wait("(dec.seen || []).includes('l:sauvegarde')", 30)  # "To decide" comes forward by itself once: not in the middle of a measure
        ids = self.ids()
        shots = []
        for theme in ("dark", "light"):
            b.js(f"document.documentElement.dataset.theme = '{theme}'")
            for k in ("task", "doc", "dec"):
                sel = f"[data-obj='{ids[k]}'] .win-min"
                for state in ("ouvert", "replié"):
                    b.js(f"(() => {{ const id = '{ids[k]}', r = rectOf(id); toFront(id); goView(Math.round(700 - r.x - r.w / 2), Math.round(120 - r.y), 1, true); }})()")
                    b.page("Input.dispatchMouseEvent", type="mouseMoved", x=2, y=2)  # no hover
                    b.js("document.querySelectorAll('.win').forEach((e) => e.classList.remove('arrive', 'unseen'))")
                    b.wait(f"(() => {{ const r = JSON.stringify(document.querySelector({json.dumps(sel)}).getBoundingClientRect()); const same = r === window.__r; window.__r = r; return same; }})()")
                    time.sleep(1.2)  # end of transitions (halo, hover)
                    for _ in range(3):  # To decide may be rewritten between two screenshots: redo
                        m = self.ink(sel)
                        if m["size"][0] <= 12 and m["size"][1] <= 7.5:
                            break
                    want = 34 if k != "doc" else 30
                    self.assertEqual(m["btn"], [want, want], (theme, k, state))
                    for axis in (0, 1):  # ink box centered to 1/8 px
                        self.assertLessEqual(abs(m["box"][axis]), 0.07, (theme, k, state, m["box"], m["mass"]))
                        self.assertLessEqual(abs(m["mass"][axis]), 0.3, (theme, k, state, m["box"], m["mass"]))
                    if state == "ouvert":  # "^": centroid at the center or a bit lower, never above
                        self.assertGreaterEqual(m["mass"][1], -0.05, (theme, k, m["mass"]))
                    shots.append((f"{k} · {state} · {theme}", m["on"], m["box"], m["c"]))
                    self.click_el(sel)
                self.assertFalse(b.js(f"document.querySelector(\"[data-obj='{ids[k]}']\").classList.contains('min')"))
        if tr.SHOTS:  # board: each button at x8, cross at the center of the painted button
            data = b.js(f"""(async () => {{
              const L = {json.dumps([list(x) for x in shots])};
              const ims = await Promise.all(L.map(([, d]) => new Promise((ok) => {{ const i = new Image(); i.onload = () => ok(i); i.src = 'data:image/png;base64,' + d; }})));
              const cw = 340, ch = 400, cols = 6, c = document.createElement('canvas');
              c.width = cols * cw; c.height = Math.ceil(L.length / cols) * ch;
              const g = c.getContext('2d'); g.fillStyle = '#7a7a7a'; g.fillRect(0, 0, c.width, c.height);
              L.forEach(([t, , bx, cc], i) => {{
                const im = ims[i], x = (i % cols) * cw + (cw - im.width) / 2, y = Math.floor(i / cols) * ch + 16;
                g.drawImage(im, x, y);
                g.strokeStyle = 'rgba(255,0,200,.85)'; g.lineWidth = 1;
                g.beginPath(); g.moveTo(x + cc[0], y); g.lineTo(x + cc[0], y + im.height); g.moveTo(x, y + cc[1]); g.lineTo(x + im.width, y + cc[1]); g.stroke();
                g.fillStyle = '#fff'; g.textAlign = 'center'; g.font = '600 16px sans-serif';
                g.fillText(t, (i % cols) * cw + cw / 2, y + im.height + 26);
                g.font = '13px monospace'; g.fillText(`écart ${{bx.map((v) => (v >= 0 ? '+' : '') + v.toFixed(2)).join(' / ')}} px`, (i % cols) * cw + cw / 2, y + im.height + 46);
              }});
              return c.toDataURL('image/png').split(',')[1];
            }})()""")
            Path(tr.SHOTS, "chevron-centre-x8.png").write_bytes(base64.b64decode(data))

    def test_telephone_rien(self):
        b = self.b
        md = {**self.upload("plan.md", LONG_MD.encode()), "kind": "md"}
        self.load(390, 844, True)
        b.js(f"openWin({json.dumps(md)}); phOpen(winId({json.dumps(md)}))")
        b.wait("!!document.querySelector('#ph-body .win-doc')")
        self.assertEqual(b.js("getComputedStyle(document.querySelector('#ph-body .win-min')).display"), "none")
        # Even marked folded (layout of a PC), the window stays whole on phone
        b.js("document.querySelector('#ph-body .win-doc').classList.add('min')")
        self.assertNotEqual(b.js("getComputedStyle(document.querySelector('#ph-body .win-doc .win-body')).display"), "none")


if __name__ == "__main__":
    unittest.main()
