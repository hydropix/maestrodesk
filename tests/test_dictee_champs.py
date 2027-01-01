"""Dictation in all the desk's input fields.
Headless Chromium via CDP, real mouse clicks, fake mic, fake dictation service and send to Maestro captured
(test_dictee_trace.Web: fake HOME, temporary registry and layout, never the real ~/.dispatch); the
other sends (worker, meeting, Haiku, aside) are intercepted in the page (window.__posts), nothing leaves.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_dictee_champs"""
import json
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dictee_trace as dt  # noqa: E402
import test_decisions as td  # noqa: E402
import test_layout as tl  # noqa: E402
from test_saisie_audio import Base, FAKE_MIC  # noqa: E402

SAID = "Claude Code, et beta sur le homelab"  # text of the fake service, corrections applied
# Sends outside Maestro intercepted: bodies kept in window.__posts [[url, body]], fake response
FAKE_POSTS = """(() => { window.__posts = []; const f = window.fetch;
  const ok = {'/api/task/follow-up': {task: '0101-000000-test'}, '/api/meeting/open': {meeting: {id: 'r-test'}},
    '/api/task/ask': {question: 'q', answer: 'réponse', at: 1}, '/api/m/aside/ask': {answer: 'réponse', cost: 0, at: 1}};
  window.fetch = (u, o) => { if (ok[u]) { window.__posts.push([u, JSON.parse(o.body)]);
    return Promise.resolve(new Response(JSON.stringify(ok[u]), {status: 200, headers: {'Content-Type': 'application/json'}})); }
    return f(u, o); }; })()"""


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Champs(Base):
    def setUp(self):
        self.w = dt.Web()
        (Path(self.w.tmp.name) / "open-loops.json").write_text(json.dumps({"items": [
            td.loop("l1", "On publie la version 2 ?", recommendation="oui")]}), encoding="utf-8")
        self.prof = __import__("tempfile").TemporaryDirectory(prefix="dictee-champs-cdp-")
        self.b = tl.Cdp(self.prof.name, FAKE_MIC)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def load(self, w=1500, h=950, mobile=False):
        self.open(self.w.base, w, h, mobile)
        self.b.js(FAKE_POSTS)

    def posts(self, url):
        return [b for u, b in self.b.js("window.__posts") if u == url]

    def dictate(self, field, stop=None, shot=None):
        """Real dictation (fake mic) in the [data-dict] field; stop: selector clicked to finish (default: the mic)."""
        b = self.b
        mic = f"{field} .mic"
        self.click(mic)
        b.wait(f"document.querySelector({json.dumps(mic)}).dataset.state === 'rec'", 15)
        time.sleep(0.6)
        if shot:
            self.shot(shot)
        self.click(stop or mic)

    def popup(self):
        self.b.wait("!document.getElementById('dict-pop').hidden && !document.getElementById('dp-ok').disabled", 15)
        self.assertEqual(self.b.js("document.getElementById('dp-in').value"), SAID)

    def idle(self, field):
        self.b.wait(f"document.getElementById('dict-pop').hidden && document.querySelector({json.dumps(field + ' .mic')})?.dataset.state !== 'rec' && !rec && !dictDirect", 15)

    def test_retouche_apprise(self):
        """Console, real dictation (fake mic and service), the Director fixes a name in the pop-up, Send: the page
        sends {said} with the fixes and the desk counts the retouche (dictee-candidats.json), voice module lot 3."""
        b = self.b
        old, dt.FakeStt.said = dt.FakeStt.said, "relance Maïstro sur le serveur"
        try:
            self.load()
            self.click("#mic")
            b.wait("document.getElementById('mic').dataset.state === 'rec'", 15)
            time.sleep(0.6)
            self.click("#mic")
            b.wait("!document.getElementById('dict-pop').hidden && !document.getElementById('dp-ok').disabled", 15)
            self.assertEqual(b.js("document.getElementById('dp-in').value"), "relance Maïstro sur le serveur")
            b.js("(() => { const t = document.getElementById('dp-in'); t.value = t.value.replace('Maïstro', 'Maestro'); "
                 "t.dispatchEvent(new Event('input')); })()")
            self.click("#dp-ok")
            for _ in range(100):
                if self.w.sent_texts():
                    break
                time.sleep(0.1)
            self.assertEqual(self.w.sent_texts(), ["[voice] relance Maestro sur le serveur"])
            cands = json.loads((self.w.corr.parent / "dictee-candidats.json").read_text(encoding="utf-8"))["candidats"]
            self.assertEqual([(c["de"], c["vers"], c["n"]) for c in cands], [("Maïstro", "Maestro", 1)])
            self.assertEqual(b.js("window.__errs"), [])
        finally:
            dt.FakeStt.said = old

    def test_ordinateur(self):
        b = self.b
        self.load()
        # To decide: "Répondre…" -> mic in the field -> direct send (Send during listening)
        b.wait("!!document.querySelector('.dwin-body [data-other]')", 20)
        b.js("centerOn('ad')")
        time.sleep(0.5)
        self.click(".dwin-body [data-other]")
        f = ".dwin-body [data-dict=reply]"
        b.wait(f"!!document.querySelector('{f} .mic').getClientRects().length")
        self.assertEqual(b.js(f"getComputedStyle(document.querySelector('{f} .mic')).width"), "34px")
        # The mic is in the field, on the right
        inside = b.js(f"(() => {{ const i = document.querySelector('{f} input').getBoundingClientRect(), m = document.querySelector('{f} .mic').getBoundingClientRect(); "
                      "return m.left > i.left + i.width / 2 && m.right <= i.right && m.top >= i.top && m.bottom <= i.bottom; })()")
        self.assertTrue(inside)
        self.shot("dictee-champs-decision.png")
        self.dictate(f, stop=".dwin-body .q-reply .key", shot="dictee-champs-decision-ecoute.png")
        for _ in range(100):
            if self.w.sent_texts():
                break
            time.sleep(0.1)
        sent = self.w.sent_texts()
        self.assertEqual(len(sent), 1, sent)
        self.assertTrue(sent[0].startswith("[voice] Décision en attente l1"), sent[0])
        self.assertIn(SAID, sent[0])
        self.assertIn("[corrections :", sent[0])
        self.assertTrue(b.js("document.getElementById('dict-pop').hidden"), "envoi direct : pas de pop-up")

        # Direct message to the worker: pop-up, Validate -> "[voice]" at the top
        b.js("openTaskWin('0101-000000-test'); centerOn('t:0101-000000-test')")
        b.wait("!!document.querySelector('[data-obj=\"t:0101-000000-test\"] .twin-f')")
        time.sleep(0.5)
        b.js("document.querySelector('[data-obj=\"t:0101-000000-test\"] .twin-f').hidden = false")
        f = "[data-obj=\"t:0101-000000-test\"] [data-dict=follow]"
        self.shot("dictee-champs-tache.png")
        self.dictate(f, shot="dictee-champs-tache-ecoute.png")
        self.popup()
        self.assertEqual(b.js("document.getElementById('dp-ok').title"), "Envoyer au lead (Entrée)")
        self.click("#dp-ok")
        b.wait("window.__posts.some(([u]) => u === '/api/task/follow-up')")
        self.assertEqual(self.posts("/api/task/follow-up"), [{"id": "0101-000000-test", "text": "[voice] " + SAID}])
        # Edit then typed send: the prefix stays as long as the field keeps dictated text
        self.dictate(f)
        self.popup()
        self.click("#dp-edit")
        b.wait("document.getElementById('dict-pop').hidden")
        self.assertEqual(b.js(f"document.querySelector('{f} textarea').value"), SAID)
        b.js(f"document.querySelector('{f} textarea').value += ' merci'")
        self.click("[data-obj=\"t:0101-000000-test\"] .twin-f .key")
        b.wait("window.__posts.filter(([u]) => u === '/api/task/follow-up').length === 2")
        self.assertEqual(self.posts("/api/task/follow-up")[1]["text"], "[voice] " + SAID + " merci")
        b.wait("!document.querySelector('[data-obj=\"t:0101-000000-test\"] .twin-f .key').disabled")
        # Field emptied: no more prefix
        b.js(f"(() => {{ const t = document.querySelector('{f} textarea'); t.value = ''; t.dispatchEvent(new Event('input', {{bubbles: true}})); t.value = 'tapé'; }})()")
        self.click("[data-obj=\"t:0101-000000-test\"] .twin-f .key")
        b.wait("window.__posts.filter(([u]) => u === '/api/task/follow-up').length === 3")
        self.assertEqual(self.posts("/api/task/follow-up")[2]["text"], "tapé")

        # "Où en es-tu ?" (Haiku): Validate asks the question, without prefix
        f = "[data-obj=\"t:0101-000000-test\"] [data-dict=ask]"
        self.dictate(f)
        self.popup()
        self.click("#dp-ok")
        b.wait("window.__posts.some(([u]) => u === '/api/task/ask')")
        self.assertEqual(self.posts("/api/task/ask"), [{"id": "0101-000000-test", "question": SAID}])
        # Window closed during listening: dictation cancelled, nothing opens
        self.click("[data-obj=\"t:0101-000000-test\"] [data-dict=follow] .mic")
        b.wait("document.querySelector('[data-obj=\"t:0101-000000-test\"] [data-dict=follow] .mic').dataset.state === 'rec'", 15)
        self.click("[data-obj=\"t:0101-000000-test\"] .win-x")
        b.wait("!rec && !document.querySelector('[data-obj=\"t:0101-000000-test\"]')")
        time.sleep(0.5)
        self.assertTrue(b.js("document.getElementById('dict-pop').hidden"))
        self.assertEqual(b.js("CX === consoleTarget"), True)

        # Aside: dictated question -> Ask without prefix; "Envoyer à Maestro" of a dictated question -> prefixed
        b.js("openAside({quote: 'Un passage', source: {kind: 'chat', label: 'conversation'}})")
        time.sleep(0.5)
        f = ".aswin [data-dict=aside]"
        b.wait(f"!!document.querySelector('{f} .mic')")
        self.shot("dictee-champs-aparte.png")
        self.dictate(f)
        self.popup()
        self.assertEqual(b.js("document.getElementById('dp-ok').title"), "Demander (Entrée)")
        self.click("#dp-ok")
        b.wait("window.__posts.some(([u]) => u === '/api/m/aside/ask')")
        self.assertEqual(self.posts("/api/m/aside/ask")[0]["question"], SAID)
        b.wait("!document.querySelector('.aswin .as-ask').disabled", 10)
        self.dictate(f)
        self.popup()
        self.click("#dp-edit")
        self.click(".aswin .as-send")
        for _ in range(100):
            if len(self.w.sent_texts()) >= 2:
                break
            time.sleep(0.1)
        sent = self.w.sent_texts()
        self.assertTrue(sent[1].startswith("[voice] À propos de ce passage :"), sent[1])
        self.assertTrue(b.js("window.__errs.length === 0"), b.js("window.__errs"))

    def test_micro_et_barre_de_defilement(self):
        """Every multi-line field with a mic, text longer than the field: the mic touches neither the scrollbar nor the text."""
        b = self.b
        fields = [("af-drop", "reply", ""), ("af-ask", "reply", ""), ("as-form", "aside", "as-in"), ("meet-new", "ctx", "mn-in"), ("twin-f", "follow", "twin-fin")]
        for mobile, w, h in ((False, 1500, 950), (True, 390, 844)):
            self.load(w, h, mobile)
            for theme in ("dark", "light"):
                got = b.js(f"""(() => {{ document.documentElement.dataset.theme = '{theme}'; document.getElementById('mic-t')?.remove();
                  const d = document.createElement('div'); d.id = 'mic-t'; d.style.cssText = 'position:fixed;left:10px;top:10px;width:370px;z-index:999;background:var(--bg);display:grid;gap:10px';
                  d.innerHTML = {json.dumps(fields)}.map(([f, k, c]) => `<div class="afwin"><form class="${{f}}">${{dictField(k, `<textarea class="${{c}}" rows="2"></textarea>`)}}</form></div>`).join(''); document.body.append(d);
                  return [...d.querySelectorAll('.dict-s')].map((e) => {{ const t = e.querySelector('textarea'), m = e.querySelector('.mic'); m.hidden = false; t.style.height = '64px'; t.value = 'mot '.repeat(200); t.scrollTop = 30;
                    const T = t.getBoundingClientRect(), M = m.getBoundingClientRect(), c = getComputedStyle(t), k = T.width / t.offsetWidth; // the page may be scaled
                    return [e.closest('form').className, t.scrollHeight > t.clientHeight, Math.round((T.right - M.right) / k), parseFloat(c.paddingRight), Math.round(M.width / k), M.top >= T.top && M.bottom <= T.bottom]; }}); }})()""")
                self.shot(f"micro-defilement-{'phone' if mobile else 'desk'}-{theme}.png")
                with self.subTest(mobile=mobile, theme=theme):
                    self.assertEqual(len(got), len(fields))
                    for name, scrolls, gap, pad, size, inside in got:
                        self.assertTrue(scrolls and inside, name)
                        self.assertEqual((gap, pad, size), (10, 56, 36) if mobile else (10, 52, 34), name)
                        self.assertGreaterEqual(pad, gap + size, "text under the mic: " + name)

    def test_formulaire_reunion(self):
        b = self.b
        self.load()
        b.js("D.machines = [{name: 'pc1', place: 'PC1', projects: [{name: 'site-web'}]}]; meetNew('pc1', 'site-web')")
        b.wait("!!document.querySelector('.meet-new [data-dict=ctx] .mic')")
        self.shot("dictee-champs-reunion.png")
        # Context: Validate puts the text in the field, the form stays open
        self.dictate(".meet-new [data-dict=ctx]")
        self.popup()
        self.assertIn("Contexte", b.js("document.getElementById('dp-ok').title"))
        self.assertEqual(b.js("document.getElementById('dp-ok').textContent"), "Valider")  # fill: nothing is sent
        self.click("#dp-ok")
        b.wait("document.getElementById('dict-pop').hidden")
        self.assertEqual(b.js("document.getElementById('mn-ctx').value"), SAID)
        self.assertEqual(self.posts("/api/meeting/open"), [])
        # Dictated subject then direct send (Open the meeting during listening): subject without prefix, context
        # prefixed
        self.dictate(".meet-new [data-dict=subj]", stop=".meet-new [type=submit]")
        b.wait("window.__posts.some(([u]) => u === '/api/meeting/open')", 15)
        p = self.posts("/api/meeting/open")[0]
        self.assertEqual(p["subject"], SAID)
        self.assertEqual(p["context"], "[voice] " + SAID)
        self.assertEqual(p["project"], "site-web")

    def test_telephone(self):
        b = self.b
        self.load(390, 844, True)
        # Phone "To decide" list: Répondre… has its mic, in the field
        b.wait("!!document.querySelector('#questions .ad-row')", 20)
        b.js("document.getElementById('ph-q').click()")  # one decision only: shown at once
        b.wait("!!document.querySelector('#questions [data-other]')", 5)
        b.js("document.querySelector('#questions .q-reply').hidden = false")
        f = "#questions [data-dict=reply]"
        self.assertEqual(b.js(f"getComputedStyle(document.querySelector('{f} .mic')).width"), "36px")
        self.shot("dictee-champs-telephone.png")
        # Dictated answer, Validate: prefixed
        b.js(f"CX = dictTarget(document.querySelector('{f}')); dpOpen(); dpFill('oui vas-y', '[voice] ', [])")
        b.js("dpValidate()")
        for _ in range(100):
            if self.w.sent_texts():
                break
            time.sleep(0.1)
        self.assertTrue(self.w.sent_texts()[0].startswith("[voice] Décision en attente l1"), self.w.sent_texts())
        # Task card on phone: mic in "Message au worker", during listening
        b.js("openTaskWin('0101-000000-test'); document.querySelector('[data-obj=\"t:0101-000000-test\"] .twin-f').hidden = false")
        time.sleep(0.5)
        f = "[data-obj=\"t:0101-000000-test\"] [data-dict=follow]"
        self.click(f + " .mic")
        b.wait(f"document.querySelector('{f} .mic').dataset.state === 'rec'", 15)
        time.sleep(0.6)
        self.shot("dictee-champs-telephone-tache-ecoute.png")
        self.click(f + " .mic-cancel")
        b.wait(f"document.querySelector('{f} .mic').dataset.state === 'idle' && !rec")
        self.assertTrue(b.js("document.getElementById('dict-pop').hidden"))
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
