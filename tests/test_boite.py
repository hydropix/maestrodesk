"""Desk: card box and "already opened" state shared between PCs.
End to end in headless Chromium (CDP, tools of test_layout / test_decisions): test app.py, fake tasks,
never the real ~/.dispatch. Screenshots: MAESTRO_SHOTS=<folder> (PC light / dark, phone).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_boite"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import base64
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402

sys.path.insert(0, str(tl.ROOT / "web"))
import layout as L  # noqa: E402

BOX_COUNT = "(wins.box?.items?.length || 0)"
REPORTS = "[...objs.keys()].filter((k) => k.startsWith('r:')).length"


class MergeAuto(unittest.TestCase):
    def test_union(self):
        prev = {"auto": {"rep": ["a", "b"], "doc": ["x"], "meet": None}}
        new = {"wins": {}, "auto": {"rep": ["b", "c"], "doc": [], "meet": ["m"]}}
        out = L.merge_auto(prev, new)
        self.assertEqual(out["auto"]["rep"], ["a", "b", "c"])  # nothing lost, order kept
        self.assertEqual(out["auto"]["doc"], ["x"])
        self.assertEqual(out["auto"]["meet"], ["m"])
        self.assertEqual(out["wins"], {})
        self.assertIs(L.merge_auto(None, new), new)
        # Tab left on the old code (no auto key) or "never" list (null): nothing lost
        self.assertEqual(L.merge_auto(prev, {"wins": {}})["auto"], prev["auto"])
        self.assertEqual(L.merge_auto(prev, {"auto": {"rep": None, "doc": ["y"]}})["auto"], {"rep": ["a", "b"], "doc": ["x", "y"]})
        many = {"auto": {"rep": [str(i) for i in range(500)]}}
        self.assertEqual(len(L.merge_auto(many, {"auto": {"rep": ["z"]}})["auto"]["rep"]), 400)


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestBoite(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        self.n = 0
        self.old = [self.task() for _ in range(2)]  # already finished before the first visit: nothing opens
        self.s.start()
        self.profs, self.brs = [], []

    def tearDown(self):
        for b in self.brs:
            b.close()
        for p in self.profs:
            p.cleanup()
        self.s.close()

    def task(self, project="beta", machine="pc1", result="Fait.\n\n" + "Ligne du compte rendu.\n" * 5, title=None, fail=False):
        self.n += 1
        i = self.n
        tid = f"1207-{90000 + i:06d}-{i:04x}"
        d = self.s.home / "tasks" / tid
        d.mkdir(parents=True)
        started = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 3600 + i * 60))
        (d / "meta.json").write_text(json.dumps({"task_id": tid, "project": project, "machine": machine, "started": started,
                                                 "title": f"Tâche {i}", "prompt_preview": f"Tâche {i}"}), encoding="utf-8")
        (d / "prompt.txt").write_text(f"# {title or f'Tâche {i}'}\n\nDétail.", encoding="utf-8")
        (d / "out.json").write_text(json.dumps({"type": "result", "result": result, "is_error": fail}), encoding="utf-8")
        (d / "exit").write_text("1" if fail else "0")
        return tid

    def arrive(self, b, **kw):
        """One task end at a time, handled by the desk, then burst reset to zero (threshold only)."""
        tid = self.task(**kw)
        b.wait(f"(autoList('rep') || []).includes('{tid}')", 10)
        b.js("autoTimes.length = 0")
        return tid

    def browser(self, w=1600, h=1000, mobile=False, theme=None):
        p = tempfile.TemporaryDirectory(prefix="boite-cdp-")
        b = tl.Cdp(p.name)
        self.profs.append(p); self.brs.append(b)
        b.screen(w, h, mobile)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''", 20)
        b.wait("document.getElementById('net-led').className.includes('led-t')", 20)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")
        if theme:
            b.js(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        return b

    def shot(self, b, name):
        if td.SHOTS:
            time.sleep(3)  # arrival waves finished
            Path(td.SHOTS, name).write_bytes(base64.b64decode(b.page("Page.captureScreenshot", format="png")["data"]))

    def mouse(self, b, x0, y0, x1, y1, steps=8):
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0, y=y0)
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=x0, y=y0, button="left", clickCount=1, buttons=1)
        for k in range(1, steps + 1):
            b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x0 + (x1 - x0) * k / steps, y=y0 + (y1 - y0) * k / steps, button="left", buttons=1)
            time.sleep(0.02)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=x1, y=y1, button="left", clickCount=1, buttons=0)
        time.sleep(0.3)

    def rect(self, b, sel):
        return b.js(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }})()")

    def test_liseré_fini(self):
        """The "not yet seen" edge pulses 3 times (5 alternating half-cycles) then stays fixed: no endless animation."""
        b = self.browser()
        tid = self.task()
        b.wait(f"objs.has('r:{tid}')", 10)
        st = b.js(f"(() => {{ const s = getComputedStyle(objs.get('r:{tid}'), '::after'); return [s.animationName, s.animationIterationCount, s.animationFillMode, s.animationDirection]; }})()")
        self.assertEqual(st, ["unseen", "5", "both", "alternate"])
        self.assertNotIn("infinite", b.js("[...document.styleSheets].flatMap((s) => { try { return [...s.cssRules]; } catch { return []; } }).filter((r) => r.selectorText && r.selectorText.includes('unseen')).map((r) => r.cssText).join(' ')"))

    def test_seuil_boite_gestes(self):
        b = self.browser()
        b.js("fit(rectOf('console'), 0.6, true)")
        ids = [self.arrive(b, project=f"projet-{i}", machine="pc1") for i in range(6)]
        b.wait(f"{REPORTS} === 4 && {BOX_COUNT} === 2", 15)
        # 4 cards placed alone and not taken in hand, the next 2 in the box (most recent first), nothing loaded
        self.assertEqual(b.js("wins.box.items.map((it) => it.id)"), [ids[5], ids[4]])
        self.assertEqual(b.js("document.querySelectorAll('.fbox .fcard').length"), 2)
        self.assertEqual(b.js("document.querySelectorAll('.fbox .win-md, .fbox img').length"), 0)
        card = b.js("(() => { const c = document.querySelector('.fbox .fcard'); return [c.querySelector('.fcard-tab').textContent, c.querySelector('b').textContent, c.querySelector('small').textContent, c.querySelector('.fcard-h').textContent]; })()")
        self.assertEqual(card[0], "Rapport")
        self.assertEqual(card[1], b.js(f"taskTitle(taskById()['{ids[5]}'])"))
        self.assertIn("lead projet-5", card[2])
        self.assertRegex(card[3], r"^\d\d:\d\d$")
        self.assertEqual(b.js("document.querySelector('.fbox-label span').textContent"), "2 fiches")
        # The box does not cover any of the cards placed alone
        self.assertEqual(b.js("Object.keys(wins).filter((id) => wins[id].auto && objs.has(id)).filter((id) => cover(...Object.values(rectOf('box')), rectOf(id), 0)).length"), 0)
        self.assertTrue(b.js("document.querySelector('.fbox-label b').textContent.length > 3"))
        # Take a card in hand (click in its body): it no longer counts, the next one opens
        first = b.js("[...objs.keys()].filter((k) => k.startsWith('r:')).sort((a, b) => +objs.get(b).style.zIndex - +objs.get(a).style.zIndex)[0]")  # the one on top
        b.js(f"centerOn('{first}')"); time.sleep(0.8)
        x, y, w, h = self.rect(b, f"[data-obj='{first}'] .win-body")
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=x + w / 2, y=y + h / 2, button="left", clickCount=1, buttons=1)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=x + w / 2, y=y + h / 2, button="left", clickCount=1, buttons=0)
        self.assertFalse(b.js(f"!!wins['{first}'].auto"))
        nxt = self.arrive(b, project="suivant")
        b.wait(f"objs.has('r:{nxt}')", 10)
        self.assertEqual(b.js(BOX_COUNT), 2)
        # One more: threshold reached again -> box (3 cards); tabs never hidden by the next card
        self.arrive(b, project="encore")
        b.wait(f"{BOX_COUNT} === 3", 10)
        b.js("for (const id of Object.keys(wins)) if (id.startsWith('r:')) closeWin(id); centerOn('box')")
        time.sleep(0.8)
        hidden = b.js("""[...document.querySelectorAll('.fbox .fcard-tab')].filter((t) => { const r = t.getBoundingClientRect();
            const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return !(e === t || t.contains(e)); }).length""")
        self.assertEqual(hidden, 0)
        # Simple click on a card: nothing comes out, a reminder of the gesture
        x, y, w, h = self.rect(b, ".fbox .fcard")
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=x + w / 2, y=y + 30, button="left", clickCount=1, buttons=1)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=x + w / 2, y=y + 30, button="left", clickCount=1, buttons=0)
        self.assertEqual(b.js(BOX_COUNT), 3)
        self.assertIn("Glisse la fiche", b.js("document.getElementById('toast').textContent"))
        # Drag the first card out of the box: report opened in full where it is dropped, removed from the box
        key = b.js("wins.box.items[0].id")
        bx = self.rect(b, "[data-obj='box']")
        x, y, w, h = self.rect(b, ".fbox .fcard b")
        self.mouse(b, x + w / 2, y + h / 2, bx[0] + bx[2] + 260, y + 40)
        b.wait(f"objs.has('r:{key}')", 5)
        self.assertEqual(b.js(BOX_COUNT), 2)
        self.assertFalse(b.js(f"!!wins['r:{key}'].unseen || !!wins['r:{key}'].auto"))  # opened by the Director
        wr = self.rect(b, f"[data-obj='r:{key}']")
        self.assertLess(abs(wr[0] - (bx[0] + bx[2] + 160)), 140)  # top left corner near the drop point
        b.wait(f"!!document.querySelector(\"[data-obj='r:{key}'] .rwin-stamp\")", 5)
        # File: drag the window by its bar onto the box -> closed, at the top of the box
        x, y, w, h = self.rect(b, f"[data-obj='r:{key}'] .win-name")
        bx = self.rect(b, "[data-obj='box']")
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x + 20, y=y + 5)
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=x + 20, y=y + 5, button="left", clickCount=1, buttons=1)
        for k in range(1, 9):
            b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x + 20 + (bx[0] + bx[2] / 2 - x - 20) * k / 8, y=y + 5 + (bx[1] + 80 - y - 5) * k / 8, button="left", buttons=1)
            time.sleep(0.02)
        self.assertTrue(b.js("objs.get('box').classList.contains('drop')"))
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=bx[0] + bx[2] / 2, y=bx[1] + 80, button="left", clickCount=1, buttons=0)
        time.sleep(0.3)
        self.assertFalse(b.js(f"objs.has('r:{key}')"))
        self.assertEqual(b.js("wins.box.items[0].id"), key)
        self.assertFalse(b.js("objs.get('box').classList.contains('drop')"))
        # Layout kept: the box and its cards come back on reload
        time.sleep(2.5)
        b.goto(self.s.base + "/")
        b.wait("typeof wins === 'object' && objs.has('box')", 15)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")
        self.assertEqual(b.js(BOX_COUNT), 3)
        b.wait("document.querySelectorAll('.fbox .fcard').length === 3", 5)
        # Empty: two steps
        b.js("document.querySelector('.fbox-x').click()")
        self.assertTrue(b.js("objs.has('box')"))
        b.js("document.querySelector('.fbox-x').click()")
        self.assertFalse(b.js("objs.has('box')"))
        self.assertEqual(b.js("window.__errs"), [])

    def test_bord_a_saisir(self):
        """18 px edge that can be grabbed (target = the box, grab cursor): hatching permanently;
        the box is moved by grabbing it by the edge; the well keeps a normal cursor; phone: no edge."""
        b = self.browser()
        b.js("fit(rectOf('console'), 0.6, true)")
        for i in range(6):
            self.arrive(b, project=f"projet-{i}")
        b.wait(f"{BOX_COUNT} >= 1", 15)
        b.js("for (const id of Object.keys(wins)) if (id.startsWith('r:')) closeWin(id); fit(rectOf('box'), 1, true)")
        time.sleep(0.8)
        st = b.js("(() => { const s = getComputedStyle(objs.get('box')); return [s.borderLeftWidth, s.borderTopWidth, s.borderBottomWidth, objs.get('box').offsetWidth, s.backgroundImage.includes('repeating')]; })()")
        self.assertEqual(st, ["18px", "18px", "18px", 496, True])  # hatching at rest
        self.assertEqual(b.js("BOX_W"), 496)
        x, y, w, h = self.rect(b, "[data-obj='box']")
        z = b.js("V.z")
        hit = b.js(f"(() => {{ const t = document.elementFromPoint({x + 6 * z}, {y + h / 3}); return [t === objs.get('box'), getComputedStyle(t).cursor]; }})()")
        self.assertEqual(hit, [True, "grab"])
        wx, wy, ww, wh = self.rect(b, "[data-obj='box'] .fbox-well")
        self.assertEqual(b.js(f"getComputedStyle(document.elementFromPoint({wx + ww / 2}, {wy + 8})).cursor"), "default")
        # The hatching stays on hover (no condition)
        b.page("Input.dispatchMouseEvent", type="mouseMoved", x=x + 6 * z, y=y + h / 3)
        time.sleep(0.2)
        self.assertTrue(b.js("getComputedStyle(objs.get('box')).backgroundImage.includes('repeating')"))
        # Drag by the left edge: the box follows
        p0 = b.js("pos.box.slice()")
        self.mouse(b, x + 6 * z, y + h / 3, x + 6 * z + 200, y + h / 3 + 100)
        p1 = b.js("pos.box")
        self.assertGreater(p1[0] - p0[0], 120)
        self.assertGreater(p1[1] - p0[1], 50)
        self.assertEqual(b.js("window.__errs"), [])

    def test_partage_entre_pc(self):
        """A report closed on one PC does not come back on another PC (list shared in the layout)."""
        a = self.browser()
        tid = self.task()
        a.wait(f"objs.has('r:{tid}')", 10)
        a.js(f"closeWin('r:{tid}')")
        lay = td.TestFenetresDecisions.server_layout.__get__(self)(lambda l: tid in (l.get("auto") or {}).get("rep", []) and f"r:{tid}" not in l.get("wins", {}))
        self.assertIn(self.old[0], lay["auto"]["rep"])
        b = self.browser()  # other PC: fresh browser, same lists
        time.sleep(3)
        self.assertFalse(b.js(f"objs.has('r:{tid}')"))
        self.assertEqual(b.js(f"objs.has('r:{self.old[0]}')"), False)
        # A new task: opened only once (by the first who sees it), not twice
        t2 = self.task()
        b.wait(f"objs.has('r:{t2}')", 10)
        self.assertEqual(a.js("window.__errs") + b.js("window.__errs"), [])

    def server_layout(self, cond, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            lay = self.s.layout_of()
            if lay and cond(lay):
                return lay
            time.sleep(0.3)
        self.fail(f"disposition du serveur : condition non remplie ({self.s.layout_of()})")

    def test_migration_pile(self):
        """Old "Rapports arrivés" pile (pile type): its reports go into the box."""
        ids = [self.task() for _ in range(2)]
        import urllib.request
        lay = {"pos": {"reports": [100, 100]}, "wins": {"reports": {"type": "pile", "items": ids}}, "order": ["reports"], "auto": {"rep": self.old + ids}}
        req = urllib.request.Request(self.s.base + "/api/layout", data=json.dumps({"c": "desktop", "layout": lay}).encode(),
                                     headers={"X-Maestro": "1", "Origin": self.s.base, "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5).read()
        b = self.browser()
        b.wait("objs.has('box') && document.querySelectorAll('.fbox .fcard').length === 2", 10)
        self.assertFalse(b.js("'reports' in wins"))
        self.assertEqual(sorted(b.js("wins.box.items.map((it) => it.id)")), sorted(ids))

    def test_telephone(self):
        b = self.browser(390, 844, mobile=True)
        for i in range(6):
            self.task(project=f"p{i}")
        b.wait(f"{BOX_COUNT} === 4", 15)  # burst: the first 2 placed, the next ones in the box
        self.assertIn("Boîte", b.js("document.getElementById('ph-note').textContent") + b.js("phTitle('box')"))
        b.js("phOpen('box')")
        time.sleep(0.5)
        self.assertTrue(b.js("document.getElementById('ph-body').contains(objs.get('box'))"))
        self.shot(b, "boite-telephone.png")
        key = b.js("wins.box.items[0].id")
        x, y, w, h = self.rect(b, ".fbox .fcard")
        b.page("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x + w / 2, "y": y + 25}])
        b.page("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        b.wait(f"objs.has('r:{key}')", 5)
        self.assertEqual(b.js(BOX_COUNT), 3)
        self.assertEqual(b.js("phStack.at(-1)"), f"r:{key}")
        self.assertEqual(b.js("window.__errs"), [])

    WAVES = "(() => { if (window.__waves) return; window.__waves = []; const w = wave; wave = (id) => { window.__waves.push(id); return w(id); }; })()"
    AWAY = "lastUse = Date.now() - 21 * 60e3"

    def test_absence_pure(self):
        """Away = 20 min without a gesture here and (no desk ranked, or last active request of a desk >= 20 min)."""
        b = self.browser()
        self.assertEqual(b.js("""(() => { const n = Date.now(), m = 60e3;
            return [boxAway(n, n - 21 * m, null), boxAway(n, n - 21 * m, {age: 1300}), boxAway(n, n - 21 * m, {age: 60}),
                    boxAway(n, n - 19 * m, null), boxAway(n, n - 21 * m, {age: null})]; })()"""), [True, True, False, False, True])

    def test_rafale(self):
        """3 arrivals in 2 min: the first 2 placed, the 3rd in the box (wave on the box)."""
        b = self.browser()
        b.js(self.WAVES)
        ids = [self.task(project=f"r{i}") for i in range(3)]
        b.wait(f"{BOX_COUNT} === 1", 10)
        self.assertEqual(b.js(REPORTS), 2)
        self.assertEqual(b.js("wins.box.items[0].id"), ids[2])
        self.assertIn("box", b.js("window.__waves"))
        self.assertTrue(b.js("!!wins.box.unseen && !wins.box.away"))

    def test_absence_retour_sections_decisions(self):
        b = self.browser()
        b.js(td.FAKE_SEND); b.js(self.WAVES)
        b.js(self.AWAY)
        t1 = self.task(project="beta", title="Export PNG")
        t2 = self.task(project="alpha", title="Courbes", fail=True)
        t3 = self.task(project="beta", title="Palette", fail=True)
        t4 = self.task(project="beta", title="Aperçu")
        self.s.set_loops([td.loop("sauvegarde", "Garder 30 ou 90 jours ?\nA : 30 jours\nB : 90 jours", recommendation="B")])
        b.wait(f"{BOX_COUNT} === 5", 15)
        # Away: nothing placed (no report, no ticket), no wave; counted "Waiting", listed "in the box"
        self.assertEqual(b.js("[...objs.keys()].filter((k) => /^(r|d):/.test(k)).length"), 0)
        self.assertEqual(b.js("window.__waves"), [])
        self.assertEqual(b.js("wins.box.away"), 5)
        self.assertEqual(b.js("document.getElementById('c-pend').lastElementChild.textContent"), "En attente (1)")
        self.assertIn("dans la boîte", b.js("pendHtml(decItems())"))
        # Sections: decisions, then the project with a failure (beta, the most recent), failures first; then alpha
        secs = b.js("[...document.querySelectorAll('.fbox .fsec')].map((e) => [e.dataset.sec, e.querySelector('.fsec-n').textContent])")
        self.assertEqual(secs, [["À décider", "1 décision"], ["beta", "3 fiches · 1 échec"], ["alpha", "1 fiche · 1 échec"]])
        cards = b.js("[...document.querySelectorAll('.fbox .fcard')].map((e) => [e.querySelector('.fcard-tab').textContent, e.querySelector('b').textContent])")
        self.assertEqual([c[0] for c in cards], ["À décider", "ÉCHEC", "Rapport", "Rapport", "ÉCHEC"])
        self.assertEqual(b.js("getComputedStyle(document.querySelector('.fbox .fcard-tab.sig')).backgroundColor"),
                         b.js("getComputedStyle(document.querySelector('.fbox .fsec.sig .fsec-tab')).backgroundColor"))
        self.shot(b, "boite-absence-avant-retour.png")
        # Back: first gesture -> a single wave, on the box
        b.js("lastUse = Date.now()")
        b.page("Input.dispatchMouseEvent", type="mousePressed", x=5, y=500, button="left", clickCount=1, buttons=1)
        b.page("Input.dispatchMouseEvent", type="mouseReleased", x=5, y=500, button="left", clickCount=1, buttons=0)
        b.wait("window.__waves.length === 1", 5)
        self.assertEqual(b.js("window.__waves"), ["box"])
        self.assertTrue(b.js("!!wins.box.unseen && !('away' in wins.box) && !('back' in wins.box)"))
        # Divider: fold / unfold
        b.js("centerOn('box')"); time.sleep(0.6)
        b.js("document.querySelector('.fbox .fsec[data-sec=\"beta\"]').click()")
        self.assertEqual(b.js("document.querySelectorAll('.fbox .fcard').length"), 2)
        self.assertEqual(b.js("wins.box.fold"), ["beta"])
        b.js("document.querySelector('.fbox .fsec[data-sec=\"beta\"]').click()")
        self.assertEqual(b.js("document.querySelectorAll('.fbox .fcard').length"), 5)
        # Readable tabs with the dividers
        hidden = b.js("""[...document.querySelectorAll('.fbox .fcard-tab, .fbox .fsec-tab')].filter((t) => { const r = t.getBoundingClientRect();
            const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return !(e === t || t.contains(e)); }).length""")
        self.assertEqual(hidden, 0)
        # Take the decision out: the "To decide" window opens at that decision, no longer in the box, still counted
        x, y, w, h = self.rect(b, ".fbox .fcard b")
        bx = self.rect(b, "[data-obj='box']")
        self.mouse(b, x + w / 2, y + h / 2, bx[0] + bx[2] + 200, y)
        b.wait("objs.has('ad') && wins.ad.sel === 'l:sauvegarde'", 5)
        self.assertFalse(b.js("objs.has('d:l:sauvegarde')"), "plus de fenêtre par décision")
        self.assertEqual(b.js(BOX_COUNT), 4)
        self.assertEqual(b.js("document.getElementById('c-pend').lastElementChild.textContent"), "En attente (1)")
        # Back in the box, then decision closed by the Producer -> the card leaves the box
        b.js("closeWin('ad'); boxAdd(boxItem('dec', 'l:sauvegarde'), false)")
        self.assertEqual(b.js("wins.box.items[0].id"), "l:sauvegarde")
        self.s.set_loops([])
        b.wait(f"{BOX_COUNT} === 4", 15)
        self.assertFalse(b.js("!!document.querySelector('.fbox .fsec.sig')"))
        # Opened elsewhere (History): the card leaves the box
        b.js(f"openReportWin('{t1}')")
        self.assertEqual(b.js(BOX_COUNT), 3)
        self.assertEqual(b.js("window.__errs"), [])

    def test_plus_n_autres(self):
        b = self.browser()
        b.js(self.AWAY)
        for i in range(6):
            self.task(project="beta", title=f"Fiche {i}")
        b.wait(f"{BOX_COUNT} === 6", 15)
        self.assertEqual(b.js("document.querySelectorAll('.fbox .fcard').length"), 3)
        self.assertEqual(b.js("document.querySelector('.fbox .fsec-more').textContent"), "+ 3 autres")
        b.js("document.querySelector('.fbox .fsec-more').click()")
        self.assertEqual(b.js("document.querySelectorAll('.fbox .fcard').length"), 6)
        self.assertEqual(b.js("wins.box.all"), ["beta"])

    def test_telephone_absence(self):
        b = self.browser(390, 844, mobile=True)
        b.js(self.AWAY)
        for i in range(3):
            self.task(project=f"p{i}")
        b.wait(f"{BOX_COUNT} === 3", 15)
        self.assertTrue(b.js("document.getElementById('ph-note').hidden"))  # absent: no banner
        b.js("lastUse = Date.now()")
        b.page("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": 200, "y": 400}])
        b.page("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        b.wait("!document.getElementById('ph-note').hidden", 5)
        self.assertIn("Pendant ton absence : 3 fiches", b.js("document.getElementById('ph-note').textContent"))
        self.assertEqual(b.js("window.__errs"), [])

    def test_captures(self):
        if not td.SHOTS:
            self.skipTest("MAESTRO_SHOTS non défini")
        for theme in ("dark", "light"):
            b = self.browser(1600, 1000, theme=theme)
            b.js("for (const id of Object.keys(wins)) closeWin(id); fit(rectOf('console'), 0.75, true)")
            b.js(self.AWAY)
            for p, m, t, f in (("beta-4090", "pc-gpu", "Export PNG en 16 bits", False), ("alpha-4090", "pc-gpu", "Entraînement LoRA, lot 3", True),
                               ("delta", "desktop", "Règles du pare-feu invité", False), ("maestro-homelab", "homelab", "Purge hebdomadaire", False),
                               ("beta-4090", "pc-gpu", "Palette des calques", True), ("alpha-4090", "pc-gpu", "Courbes de perte", False),
                               ("delta", "pc-office", "Sauvegarde du contrôleur", False), ("beta-4090", "pc-gpu", "Aperçu plein écran", False)):
                self.task(project=p, machine=m, title=t, fail=f)
            self.s.set_loops([td.loop(f"garde-{theme}", "Garder les sauvegardes 30 ou 90 jours ?\nA : 30 jours\nB : 90 jours", recommendation="B", project="delta")])
            b.wait(f"{BOX_COUNT} === 9", 15)
            b.js("lastUse = Date.now()")
            b.page("Input.dispatchMouseEvent", type="mousePressed", x=5, y=500, button="left", clickCount=1, buttons=1)
            b.page("Input.dispatchMouseEvent", type="mouseReleased", x=5, y=500, button="left", clickCount=1, buttons=0)
            b.wait("!wins.box.away", 5)
            b.js("fit(bounds(), 1, true)")
            self.shot(b, f"boite-pc-{theme}.png")
            b.js("fit(rectOf('box'), 1.4, true)")
            self.shot(b, f"boite-pc-{theme}-proche.png")
            b.close(); self.brs.remove(b)
            self.s.set_loops([])


if __name__ == "__main__":
    unittest.main()
