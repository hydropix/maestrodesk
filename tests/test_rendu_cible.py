"""Desk: targeted re-renders. A reading of /api/state that shows nothing new writes nothing: "To decide" (list and
pane) only updates its ages, the conversation is not rebuilt for the Producer's typing dots, the console labels are
written only when they change, the input placeholder is not measured again; a PC card, the History window and the
discussions list only patch their durations (tm / tmPatch, no element recreated); the stability measure
(window.__stab) counts rebuilds and moves made without a gesture.
Headless Chromium driven by CDP (test_layout.py), test app.py of test_decisions.py; never the real ~/.dispatch.
Run: python3 -m unittest tests.test_rendu_cible"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import tempfile
import unittest

import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server, make_task)

# Counts the readings of /api/state sent by the page (poll() calls the global fetch at each reading)
COUNT_POLLS = """(() => { if (window.__polls != null) return; window.__polls = 0; const f0 = window.fetch;
  window.fetch = (u, ...o) => { if (String(u).includes('/api/state')) window.__polls++; return f0(u, ...o); }; })()"""


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestRenduCible(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        # Finished just now: its age ("il y a 3 s") changes at every reading
        self.q = td.make_task(self.s.home, 1, "QUESTION: Quel port pour le serveur ? A : 8080 — habituel (recommandé) / B : 9000 — libre", project="appli")
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="rendu-cdp-")
        self.b = tl.Cdp(self.prof.name)
        b = self.b
        b.screen(1600, 1000)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''")
        b.wait("document.getElementById('net-led').className.includes('led-t')")
        b.js(COUNT_POLLS)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def polls(self, n=2):
        """Waits for n more readings, rendered (the next one sent)."""
        start = self.b.js("window.__polls")
        self.b.wait(f"window.__polls >= {start + n + 1}", 30)

    def test_a_decider_ages_seuls(self):
        b = self.b
        b.wait(f"!!document.querySelector(\"[data-obj='ad'] [data-ad-sel='t:{self.q}']\")")
        b.js(f"document.querySelector(\"[data-obj='ad'] [data-ad-sel='t:{self.q}']\").click()")
        b.wait("!!document.querySelector(\"[data-obj='ad'] .ad-list .ad-age\")")
        b.js("""(() => { window.__ad = { n: 0, ages: [...document.querySelectorAll("[data-obj='ad'] .ad-age")].map((e) => e.textContent) };
          window.__adMo = new MutationObserver((rs) => { window.__ad.n += rs.length; });
          for (const s of ['.ad-list', '.ad-pane']) __adMo.observe(document.querySelector("[data-obj='ad'] " + s), { childList: true }); })()""")
        self.polls()
        r = b.js("""(() => { __adMo.disconnect(); return { n: __ad.n, before: __ad.ages,
          after: [...document.querySelectorAll("[data-obj='ad'] .ad-age")].map((e) => e.textContent) }; })()""")
        self.assertEqual(r["n"], 0, "liste et volet non réécrits")
        self.assertEqual(len(r["after"]), len(r["before"]))
        self.assertNotEqual(r["after"], r["before"], "les âges suivent quand même")

    def test_points_du_producer_seuls(self):
        b = self.b
        r = b.js("""(() => { const mo = new MutationObserver(() => {}); mo.observe(chatEl, { childList: true });
          const was = [D.online, D.busy, D.chat]; D.online = true;
          D.chat = [{ k: 'maestro', id: 'm1', text: 'Bonjour.', ts: new Date().toISOString() }]; D.busy = false; renderChat(); mo.takeRecords();
          D.busy = true; renderChat(); const on = mo.takeRecords();
          D.busy = false; renderChat(); const off = mo.takeRecords();
          mo.disconnect(); [D.online, D.busy, D.chat] = was; renderChat();
          const n = (rs, k) => rs.reduce((a, x) => a + x[k].length, 0);
          return { onAdd: n(on, 'addedNodes'), onDel: n(on, 'removedNodes'), offAdd: n(off, 'addedNodes'), offDel: n(off, 'removedNodes'),
                   typing: !!chatEl.querySelector(':scope > .typing') }; })()""")
        self.assertEqual([r["onAdd"], r["onDel"]], [1, 0], "les points ajoutés seuls")
        self.assertEqual([r["offAdd"], r["offDel"]], [0, 1], "les points retirés seuls")
        self.assertFalse(r["typing"])

    def test_libelles_et_aide_non_reecrits(self):
        b = self.b
        self.polls(1)  # first readings settled
        b.js("""(() => { window.__lab = 0; window.__fit = 0;
          window.__labMo = new MutationObserver((rs) => { window.__lab += rs.length; });
          for (const s of ['#con-sub', '#c-busy', '#c-run', '#c-pend', '#stop'])
            __labMo.observe(document.querySelector(s), { childList: true, subtree: true, attributes: true, characterData: true });
          const f = window.fitPh; window.fitPh = (el) => { window.__fit++; return f(el); }; })()""")
        self.polls()
        r = b.js("(() => { __labMo.disconnect(); return { lab: __lab, fit: __fit }; })()")
        self.assertEqual(r["lab"], 0, "libellés de la console réécrits sans changement")
        self.assertEqual(r["fit"], 0, "aide de la zone de saisie remesurée sans changement")

    # A running task whose duration moves between two readings (5 s → 7 s): nothing else changes
    FAKE = """(dur) => { const now = Date.now() / 1000;
      D.machines = [{ name: 'pcx', place: 'PCX', projects: [{ name: 'appli-x', state: 'running' }], running: true, health: {}, quota: null, metrics: null,
        last: { state: 'running', project: 'appli-x', title: 'T', age: dur, ended_ago: null } }];
      D.tasks = [{ id: '1215-000001-0001', project: 'appli-x', machine: 'pcx', state: 'running', title: 'Tâche longue', age: dur, duration: dur, ended_ago: null }];
      D.meetings = []; pcs.out.add('pcx'); }"""

    def frozen(self, body):
        """Runs body with a fake D in one synchronous call (no reading in between), then puts D back."""
        return self.b.js(f"""(() => {{ const was = D; D = JSON.parse(JSON.stringify(D)); const fake = {self.FAKE};
          try {{ {body} }} finally {{ D = was; delete sigs.machines; renderMachines(); }} }})()""")

    def test_fiche_pc_durees_seules(self):
        r = self.frozen("""fake(5); delete sigs.machines; renderMachines();
          const el = objs.get('m:pcx'), before = el.querySelector('.prow .dur').textContent, first = el.querySelector('.prow');
          const mo = new MutationObserver(() => {}); mo.observe(el, { childList: true, subtree: true });
          fake(7); renderMachines();
          const recs = mo.takeRecords(); mo.disconnect();
          const elems = recs.reduce((a, x) => a + [...x.removedNodes, ...x.addedNodes].filter((n) => n.nodeType === 1).length, 0);
          return { before, after: el.querySelector('.prow .dur').textContent, same: el.querySelector('.prow') === first, elems };""")
        self.assertEqual(r["elems"], 0, "fiche PC réécrite pour une durée")
        self.assertTrue(r["same"], "ligne de tâche recréée")
        self.assertNotEqual(r["before"], r["after"], "la durée suit quand même")
        self.assertIn("7", r["after"])

    def test_fiche_pc_reecrite_si_changement(self):
        r = self.frozen("""fake(5); delete sigs.machines; renderMachines();
          const el = objs.get('m:pcx'), first = el.querySelector('.prow');
          fake(7); D.tasks[0].title = 'Autre titre'; renderMachines();
          return { same: el.querySelector('.prow') === first, title: el.querySelector('.prow .pt').textContent };""")
        self.assertTrue(r["same"], "un vrai changement met la fiche à jour en place (domPatch), sans recréer la ligne")
        self.assertEqual(r["title"], "Autre titre")

    def test_historique_durees_seules(self):
        r = self.frozen("""openHistWin(); fake(5); hist.sig = ''; renderHist();
          const body = hist.el.querySelector('.hist-body'), row = body.querySelector('.hist-it'), before = row.querySelector('small').textContent;
          const mo = new MutationObserver(() => {}); mo.observe(body, { childList: true, subtree: true });
          fake(7); renderHist();
          const recs = mo.takeRecords(); mo.disconnect();
          const elems = recs.reduce((a, x) => a + [...x.removedNodes, ...x.addedNodes].filter((n) => n.nodeType === 1).length, 0);
          return { elems, same: body.querySelector('.hist-it') === row, before, after: body.querySelector('.hist-it small').textContent };""")
        self.assertEqual(r["elems"], 0, "historique réécrit pour une durée")
        self.assertTrue(r["same"])
        self.assertNotEqual(r["before"], r["after"])

    def test_tm_cle_et_patch(self):
        r = self.b.js("""(() => {
          const a = `<p title="x">A ${tm('5 s')}</p><i data-tm title="reset dans 3 min" aria-label="q 3 min"></i>`;
          const b = `<p title="x">A ${tm('7 s')}</p><i data-tm title="reset dans 2 min" aria-label="q 2 min"></i>`;
          const c = `<p title="y">A ${tm('7 s')}</p><i data-tm title="reset dans 2 min"></i>`;
          const el = document.createElement('div'); el.innerHTML = a; const p = el.firstChild;
          const ok = tmPatch(el, b);
          return { same: tmKey(a) === tmKey(b), diff: tmKey(a) !== tmKey(c), ok, kept: el.firstChild === p, txt: el.textContent,
            title: el.querySelector('i').title, aria: el.querySelector('i').getAttribute('aria-label'),
            bad: tmPatch(el, `<p>${tm('1')}${tm('2')}</p>`) }; })()""")
        self.assertTrue(r["same"], "durées et attributs data-tm hors de la clé")
        self.assertTrue(r["diff"], "un autre attribut reste dans la clé")
        self.assertTrue(r["ok"] and r["kept"])
        self.assertEqual(r["txt"], "A 7 s")
        self.assertEqual([r["title"], r["aria"]], ["reset dans 2 min", "q 2 min"])
        self.assertFalse(r["bad"], "structure différente : pas de patch")

    def test_mesure_de_stabilite(self):
        b = self.b
        b.js("""(() => { __stab.reset(); const was = D; D = JSON.parse(JSON.stringify(D));
          D.machines = [{ name: 'pcy', place: 'PCY', projects: [], running: false, health: {}, quota: null, metrics: null, last: null }];
          pcs.out.add('pcy'); delete sigs.machines; renderMachines(); const el = objs.get('m:pcy'); el.innerHTML = el.innerHTML; D = was; })()""")
        b.wait("__stab.report().objects.some((o) => o.id === 'm:pcy' && o.rebuilds >= 1 && o.opens >= 1)")
        r = b.js("""(() => { stab.gest = 0; stabTick(); __stab.reset(); const id = 'console', p0 = pos[id].slice();
          pos[id] = [p0[0] + 40, p0[1]]; stabTick(); const after = __stab.report(); pos[id] = p0; placeObj(id);
          stab.gest = Date.now(); pos[id] = [p0[0] + 80, p0[1]]; stabTick(); const g = __stab.report().moves_no_gesture; pos[id] = p0; placeObj(id);
          return { moves: after.moves_no_gesture, last: after.moves.at(-1), withGesture: g }; })()""")
        self.assertEqual(r["moves"], 1, "déplacement sans geste compté")
        self.assertEqual(r["last"]["id"], "console")
        self.assertEqual(r["last"]["what"], "pos")
        self.assertEqual(r["withGesture"], 1, "déplacement avec geste non compté")

    # ---- in place everywhere (domPatch, web/static/morph.js): a periodic render never recreates window nodes
    def test_dompatch(self):
        r = self.b.js("""(() => {
          const el = document.createElement('div');
          el.innerHTML = '<p class="a" title="x">Un <b>deux</b></p><img src="/logo.svg" alt=""><i>fin</i><u>en trop</u>';
          const p = el.firstChild, img = el.querySelector('img');
          const mo = new MutationObserver(() => {}); mo.observe(el, { childList: true, subtree: true });
          const ch = domPatch(el, '<p class="b">Un <b>trois</b></p><img src="/logo.svg" alt=""><i>fin</i>');
          const recs = mo.takeRecords(); mo.disconnect();
          const removed = recs.reduce((a, x) => a + [...x.removedNodes].filter((n) => n.nodeType === 1).length, 0);
          return { ch, same: el.firstChild === p && el.querySelector('img') === img, html: el.innerHTML, removed,
            again: domPatch(el, el.innerHTML) }; })()""")
        self.assertTrue(r["ch"])
        self.assertTrue(r["same"], "paragraphe et image gardés")
        self.assertEqual(r["html"], '<p class="b">Un <b>trois</b></p><img src="/logo.svg" alt=""><i>fin</i>')
        self.assertEqual(r["removed"], 1, "seul l'élément disparu est retiré")
        self.assertFalse(r["again"], "même HTML : rien d'écrit")

    def elems_removed(self, sel, body):
        """Runs body (JS) and counts the elements removed under sel meanwhile."""
        return self.b.js(f"""(() => {{ const root = document.querySelector({sel!r});
          const mo = new MutationObserver(() => {{}}); mo.observe(root, {{ childList: true, subtree: true }});
          {body}
          const recs = mo.takeRecords(); mo.disconnect();
          return recs.reduce((a, x) => a + [...x.removedNodes].filter((n) => n.nodeType === 1).length, 0); }})()""")

    def test_fenetre_tache_en_place(self):
        b, q = self.b, self.q
        b.js(f"openTaskWin({q!r})")
        b.wait(f"!!taskWins.get({q!r}) && !!objs.get('t:' + {q!r})")
        data = ("{ id: %r, state: 'done', title: 'T', project: 'appli', machine: 'pc1', prompt: 'Demande', result: 'Compte rendu', "
                "activity: [], files: [], slips: [], usage: null, errors: E }") % q
        dx, dy, dz = (data.replace("E", v) for v in ("'x'", "'y'", "'z'"))
        b.js(f"(() => {{ const tw = taskWins.get({q!r}); tw.busy = true; tw.data = {dx}; tw.sig = ''; renderTaskWin({q!r}); }})()")
        n = self.elems_removed(f"[data-obj='t:{q}'] .twin-body", f"""const tw = taskWins.get({q!r});
          tw.data = {dy}; renderTaskWin({q!r});
          tw.data = {dz}; renderTaskWin({q!r});""")
        r = b.js(f"(() => {{ const t = objs.get('t:' + {q!r}).querySelector('.twin-err').textContent; taskWins.get({q!r}).busy = false; return t; }})()")
        self.assertEqual(n, 0, "fenêtre de tâche : corps réécrit au lieu d'être mis à jour")
        self.assertEqual(r, "z")

    def test_journal_en_place(self):
        b = self.b
        b.js("openJrWin()")
        b.wait("!!jr.data && !!jr.el.querySelector('.jr-main').firstElementChild", 30)
        n = self.elems_removed("[data-obj='jr']", "jr.data = { ...jr.data, now: jr.data.now + 5 }; renderJr(); jr.data = { ...jr.data, now: jr.data.now + 5 }; renderJr();")
        self.assertEqual(n, 0, "Journal réécrit à chaque relecture (now du serveur)")

    def test_reveil_etale_au_dezoom(self):
        """Windows back in sight (zoom out): reread once the view stops, one at a time (wakeRun)."""
        b = self.b
        b.js("openJrWin(); openMemWin();")
        b.wait("!!jr.el && !!mem.el", 30)
        # both windows in the view at zoom 1, nothing animating
        b.js("""(() => { stopAnim(); V.z = 1; V.x = 0; V.y = 0; pos[JR_ID] = [100, 100]; pos[MEM_ID] = [700, 100];
          placeObj(JR_ID); placeObj(MEM_ID); applyView(); })()""")
        b.wait("onView.has(JR_ID) && onView.has(MEM_ID) && lod === 0 && !wins[JR_ID]?.min && !wins[MEM_ID]?.min", 10)
        r = b.js("""(async () => {
          const reads = [], f0 = window.fetch;
          window.fetch = (u, ...o) => { const s = String(u); if (s.includes('/api/journal') || s.includes('/api/memory')) reads.push(performance.now()); return f0(u, ...o); };
          try {
            stale.add(JR_ID); stale.add(MEM_ID); viewAt = performance.now(); // the view has just moved
            wake(JR_ID); wake(MEM_ID);
            const during = reads.length;
            await new Promise((ok) => setTimeout(ok, 150)); viewAt = performance.now(); // still moving: rereading waits
            const t1 = performance.now();
            await new Promise((ok) => setTimeout(ok, 1200));
            return { during, n: reads.length, first: reads[0] - t1, gap: reads[1] - reads[0] };
          } finally { window.fetch = f0; } })()""")
        self.assertEqual(r["during"], 0, "relecture pendant le geste")
        self.assertEqual(r["n"], 2, r)
        self.assertGreaterEqual(r["first"], 340, "attend que la vue s'arrête")
        self.assertGreaterEqual(r["gap"], 50, "une fenêtre à la fois")

if __name__ == "__main__":
    unittest.main()
