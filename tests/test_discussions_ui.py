"""Free discussions, desk interface: "Discussions" button, list (new,
archive, delete + Undo, rename), `dl:<id>` window (thread, reply, 2nd message, attachment, quota banner,
"Envoyer au Producer", reload), "indisponible" banner (server without token), 390 px phone (panel).
The host's headless Chromium; web/app.py server on a free port, temporary DISPATCH_HOME, fake claude
(tests/fake_claude_meeting.py) started without an isolated unit (MAESTRO_CHAT_ISOLATE=off, fake XDG_RUNTIME_DIR -> sh
-c).
Screenshots: MAESTRO_SHOTS=<folder>. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_discussions_ui"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts checked: MAESTRO_LANG=fr, tests/lang_fr.py)
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import test_layout as tl  # noqa: E402  (Cdp, free_port, CHROMIUM, VENV_PY; MAESTRO_TESTS=rapide -> Chromium ignored)

FAKE = ROOT / "tests" / "fake_claude_meeting.py"
SHOTS = os.environ.get("MAESTRO_SHOTS")


def wait_for(fn, timeout=20, step=0.2):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    raise AssertionError("attente dépassée")


class Web:
    """Test desk: local machine (fake claude), no useful project, discussions without isolation (isolate=False:
    variable absent -> server "in service", without token -> discussions unavailable)."""

    def __init__(self, isolate_off=True):
        self.tmp = tempfile.TemporaryDirectory(prefix="discussions-web-")
        t = Path(self.tmp.name)
        (t / "transcripts").mkdir()
        (t / "transcripts" / "sess.jsonl").write_text("")
        self.home = t / "dispatch"
        (self.home / "uploads").mkdir(parents=True)
        (self.home / "config.json").write_text(json.dumps({
            "machines": {"homelab": {"transport": "local", "claude": str(FAKE), "host": "local", "shell": "posix", "place": "Homelab"}},
            "projects": {}}), encoding="utf-8")
        self.port = tl.free_port()
        env = dict(os.environ, MAESTRO_MODULES=os.environ.get("MAESTRO_TEST_MODULES", "presence,voice"), DISPATCH_CODE=str(ROOT / "dispatch"), DISPATCH_HOME=str(self.home),
                   MAESTRO_TRANSCRIPTS=str(t / "transcripts"), MAESTRO_WEB_BIND="127.0.0.1",
                   MAESTRO_WEB_PORT=str(self.port), MAESTRO_WEB_HOSTS=f"127.0.0.1:{self.port}",
                   MAESTRO_LAYOUT_FILE=str(t / "web" / "layout.json"), MAESTRO_RESET_STATE=str(t / "web" / "reset.json"),
                   MAESTRO_PRESENCE_FILE=str(t / "web" / "presence.json"), MAESTRO_LIEUX_FILE=str(t / "lieux.json"),
                   MAESTRO_TAILSCALE_STATUS=str(t / "ts.json"), MAESTRO_OPEN_LOOPS=str(t / "loops.json"),
                   TMUX_TMPDIR=str(t), XDG_RUNTIME_DIR=str(t / "no-user-bus"), MAESTRO_STT_URL="http://127.0.0.1:9")
        env.pop("MAESTRO_CHAT_ISOLATE", None)
        if isolate_off:
            env["MAESTRO_CHAT_ISOLATE"] = "off"
        self.base = f"http://127.0.0.1:{self.port}"
        self.proc = subprocess.Popen([str(tl.VENV_PY), str(ROOT / "web" / "app.py")], env=env, cwd=str(ROOT / "web"),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            wait_for(lambda: self.ok("/api/presence"), timeout=10, step=0.1)
        except AssertionError:
            self.close()
            raise

    def ok(self, path):
        try:
            urllib.request.urlopen(self.base + path, timeout=1)
            return True
        except OSError:
            return False

    def call(self, path, body=None):
        h = {"Content-Type": "application/json", "X-Maestro": "1"}
        req = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(), headers=h)
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def idle(self, cid):
        st, d = self.call(f"/api/talk/{cid}")
        return st == 200 and not d.get("busy") and d

    def close(self):
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.tmp.cleanup()


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Navigateur(unittest.TestCase):
    def setUp(self):
        self.webs = []
        self.prof = tempfile.TemporaryDirectory(prefix="discussions-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        for w in self.webs:
            w.close()

    def web(self, **kw):
        w = Web(**kw)
        self.webs.append(w)
        return w

    def load(self, w, width=1500, height=950, mobile=False, theme="dark"):
        b = self.b
        b.screen(width, height, mobile)
        if mobile:
            b.page("Emulation.setTouchEmulationEnabled", enabled=True, maxTouchPoints=5)
        b.goto(w.base + "/")
        b.wait("typeof MaestroLayout === 'object'")
        b.js(f"localStorage.setItem('maestro-theme', '{theme}')")
        b.goto(w.base + "/")
        b.wait("typeof MaestroLayout === 'object' && typeof D !== 'undefined' && !!D", 20)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)));"
             "window.__sent = []; const f = window.fetch; window.fetch = (u, o) => { if (u === '/api/send') window.__sent.push(o.body); return f(u, o); };")

    def shot(self, name, sel=None):
        if not SHOTS:
            return
        time.sleep(0.6)
        kw = {}
        if sel:
            r = self.b.js(f"(() => {{ const r = document.querySelector('{sel}').getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }})()")
            m = 24
            x, y = max(0, r[0] - m), max(0, r[1] - m)
            kw["clip"] = {"x": x, "y": y, "width": r[2] + 2 * m, "height": r[3] + 2 * m, "scale": 1}
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        Path(SHOTS, name).write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png", **kw)["data"]))

    def say(self, text):
        self.b.js("{ const t = document.querySelector('.dlwin .dl-in'); t.value = %s; t.dispatchEvent(new Event('input'));"
                  "t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})) }" % json.dumps(text))

    IDLE = ("!!document.querySelector('.dlwin') && document.querySelector('.dlwin .dl-st .twin-st').textContent === 'OUVERTE'"
            " && !document.querySelector('.dlwin .mt-think') && !document.querySelector('.dlwin .dl-user.pending')")

    def test_bureau_cycle_complet(self):
        b, w = self.b, self.web()
        self.load(w)
        # Button under "homelab", next to the Journal, same style
        b.wait("!document.getElementById('dl-btn').hidden && document.getElementById('dl-btn').offsetWidth > 0")
        self.assertTrue(b.js("document.getElementById('dl-btn').classList.contains('mem-btn') && document.getElementById('dl-btn').previousElementSibling.id === 'jr-btn'"))
        b.js("document.getElementById('dl-btn').click()")
        b.wait("!!document.querySelector('.dlist') && document.querySelector('.dlist .dl-list').innerText.includes('Aucune discussion')")
        self.assertEqual(b.js("Object.keys(wins).filter((k) => k.startsWith('dl:')).length"), 0)  # nothing opens by itself
        # New discussion -> empty window, then 1st message -> reply
        b.js("document.querySelector('.dlist .dl-new').click()")
        b.wait("!!document.querySelector('.dlwin')", 15)
        cid = b.js("document.querySelector('.dlwin').dataset.obj.slice(3)")
        self.assertRegex(cid, r"^c\d{4}-\d{6}-[0-9a-f]{4}$")
        self.assertEqual(b.js(f"wins['dl:{cid}'].type"), "talk")
        b.wait("document.querySelector('.dlwin .dl-body').innerText.includes('Discussion libre')")
        self.say("Bonjour, parle-moi des volcans")
        b.wait("document.querySelector('.dlwin .dl-body').innerText.includes('Bien reçu : « Bonjour, parle-moi des volcans')", 30)
        b.wait(self.IDLE, 30)
        self.assertEqual(b.js("document.querySelector('.dlwin .dl-model').textContent"), "Opus")
        self.assertIn("Opus", b.js("document.querySelector('.dlwin .dl-meta').textContent"))
        # Title = 1st message (list and window)
        b.wait("document.querySelector('.dlist .dl-t')?.textContent === 'Bonjour, parle-moi des volcans'", 10)
        # 2nd message (--resume), grey send, never to the Producer
        self.assertFalse(b.js("document.querySelector('.dlwin .dl-comp .send').classList.contains('hot')"))
        self.say("Et le Piton de la Fournaise ?")
        b.wait("document.querySelectorAll('.dlwin .dl-ans .mt-say').length === 2", 30)
        b.wait(self.IDLE, 30)
        self.assertEqual(b.js("window.__sent"), [])
        self.assertIn("2 messages", b.js("document.querySelector('.dlist .dl-row').innerText"))
        # Attachment: sent through /api/upload, cited in the bubble and in "Fichiers"
        b.js(f"piecesAdd(talkWins.get('{cid}').pieces, [new File(['bonjour'], 'note.txt', {{type: 'text/plain'}})]); renderTalkPieces('{cid}')")
        b.wait("!document.querySelector('.dlwin .dl-pj').hidden")
        self.say("Lis la note")
        b.wait("!!document.querySelector('.dlwin .dl-user .dl-att-f') && document.querySelector('.dlwin .dl-user .dl-att-f').textContent.includes('note.txt')", 20)
        b.wait(self.IDLE, 30)
        self.assertTrue(b.js("document.querySelector('.dlwin .dl-pj').hidden"))
        b.wait("!document.querySelector('.dlwin .dl-files').hidden && document.querySelector('.dlwin .dl-flist').textContent.includes('pj/note.txt')", 15)
        href = b.js("document.querySelector('.dlwin .dl-f').getAttribute('href')")
        with urllib.request.urlopen(w.base + href, timeout=5) as r:
            self.assertEqual(r.read(), b"bonjour")
        # Dictation: [voice] prefix, like the meeting
        b.js(f"CX = talkWins.get('{cid}').target; dpOpen(); dpFill('et les geysers', '[voice] ', []); dpValidate()")
        b.wait("document.querySelector('.dlwin .dl-body').innerText.includes('[voice] et les geysers')", 15)
        b.wait(self.IDLE, 30)
        # Quota limit banner (data simulated in the page)
        b.js(f"{{ const tw = talkWins.get('{cid}'); tw.data = {{...tw.data, quota: {{...tw.data.quota, blocked: true, resets: Date.now() / 1000 + 3600}}}}; renderTalkWin('{cid}') }}")
        self.assertIn("reprise après", b.js("document.querySelector('.dlwin .dl-band').innerText"))
        self.assertTrue(b.js("document.querySelector('.dlwin .dl-comp .send').disabled"))
        b.js(f"{{ const tw = talkWins.get('{cid}'); tw.data = {{...tw.data, quota: {{...tw.data.quota, blocked: false, model: 'sonnet', level: 'prudence'}}}}; renderTalkWin('{cid}') }}")
        self.assertEqual(b.js("document.querySelector('.dlwin .dl-model').textContent"), "Sonnet · quota en prudence")
        b.js(f"refreshTalkWin('{cid}', true)")
        b.wait("document.querySelector('.dlwin .dl-band').hidden && document.querySelector('.dlwin .dl-model').textContent === 'Opus'")
        # Error 400 (reply in progress): toast, text kept in the field
        b.js("window.__p = post; post = (u, x) => (u === '/api/talk/say' ? Promise.reject(new Error('La discussion répond encore : attendre sa réponse (ou l’arrêter).')) : window.__p(u, x))")
        self.say("message refusé")
        b.wait("!document.getElementById('toast').hidden && document.getElementById('toast').textContent.includes('répond encore')")
        self.assertEqual(b.js("document.querySelector('.dlwin .dl-in').value"), "message refusé")
        b.js("post = window.__p; document.querySelector('.dlwin .dl-in').value = ''")
        # Rename: double-click on the window title, Enter
        b.js("document.querySelector('.dlwin .dl-bar .win-name').dispatchEvent(new MouseEvent('dblclick', {bubbles: true}))")
        b.wait("!!document.querySelector('.dlwin .dl-ren')")
        b.js("{ const i = document.querySelector('.dlwin .dl-ren'); i.value = 'Volcans'; i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})) }")
        b.wait("document.querySelector('.dlist .dl-t')?.textContent === 'Volcans' && document.querySelector('.dlwin .dl-bar .win-name').textContent === 'Volcans'", 10)
        self.assertEqual(w.call(f"/api/talk/{cid}")[1]["title"], "Volcans")
        # Rename from the list, Esc = give up
        b.js("document.querySelector('.dlist .dl-t').dispatchEvent(new MouseEvent('dblclick', {bubbles: true}))")
        b.wait("!!document.querySelector('.dlist .dl-ren')")
        b.js("{ const i = document.querySelector('.dlist .dl-ren'); i.value = 'autre'; i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})) }")
        self.assertEqual(b.js("document.querySelector('.dlist .dl-t').textContent"), "Volcans")
        b.wait(self.IDLE, 10)
        b.js("document.querySelector('.dlist').style.display = 'none'")  # screenshot: the window alone
        self.shot("discussion-libre.png", ".dlwin")
        b.js("document.querySelector('.dlist').style.display = ''")
        # "Envoyer au Producer": normal send() of the last cited reply (failure here: text returned to the Producer's
        # field)
        b.js("document.querySelector('.dlwin [data-dl=producer]').click()")
        b.wait("window.__sent.length === 1")
        sent = json.loads(b.js("window.__sent[0]"))["text"]
        self.assertTrue(sent.startswith("À propos de la discussion « Volcans » :\n> Bien reçu"), sent)
        b.wait("document.getElementById('msg').value.includes('À propos de la discussion') || document.getElementById('toast').textContent.includes('Envoyé au Producer')", 60)
        b.js("document.getElementById('msg').value = ''")
        # Reload: dl:<id> window and list reopened, thread re-read
        self.load(w)
        b.wait(f"!!document.querySelector('[data-obj=\"dl:{cid}\"]') && document.querySelector('.dlwin .dl-body').innerText.includes('Piton de la Fournaise')", 20)
        b.wait("!!document.querySelector('.dlist .dl-row')", 10)
        # Archive from the window: closed, filed in "Archives"; take out from the list
        b.js("document.querySelector('.dlwin [data-dl=archive]').click()")
        b.wait("!document.querySelector('.dlwin') && !!document.querySelector('.dlist .dl-arch .dl-row')", 15)
        self.assertTrue(w.call(f"/api/talk/{cid}")[1]["archived"])
        b.js("document.querySelector('.dlist .dl-arch').open = true")
        b.js("document.querySelector('.dlist .dl-arch [data-dl-arch]').click()")
        b.wait("!document.querySelector('.dlist .dl-arch') && !!document.querySelector('.dlist .dl-rows .dl-row:not(.dl-gone)')", 15)
        self.assertFalse(w.call(f"/api/talk/{cid}")[1]["archived"])
        # Delete asked first: « Non » keeps it
        b.js("document.querySelector('.dlist [data-dl-del]').click()")
        b.wait("!!document.querySelector('.dlist .dl-ask [data-dl-no]')")
        b.js("document.querySelector('.dlist [data-dl-no]').click()")
        self.assertFalse(b.js("!!document.querySelector('.dlist .dl-ask, .dlist .dl-gone')"))
        # Delete + Undo: nothing is called
        b.js("document.querySelector('.dlist [data-dl-del]').click()")
        b.js("document.querySelector('.dlist [data-dl-yes]').click()")
        b.wait("!!document.querySelector('.dlist .dl-gone')")
        self.assertIn("supprimée", b.js("document.querySelector('.dlist .dl-gone').innerText"))
        b.js("document.querySelector('.dlist [data-dl-undo]').click()")
        self.assertFalse(b.js("!!document.querySelector('.dlist .dl-gone')"))
        time.sleep(6)
        self.assertEqual(w.call(f"/api/talk/{cid}")[0], 200)
        # Delete for good: the call goes out after 5 s
        b.js(f"openTalkWin('{cid}')")
        b.wait("!!document.querySelector('.dlwin')")
        b.js("document.querySelector('.dlist [data-dl-del]').click()")
        b.js("document.querySelector('.dlist [data-dl-yes]').click()")
        time.sleep(3)
        self.assertEqual(w.call(f"/api/talk/{cid}")[0], 200)
        b.wait("!document.querySelector('.dlist .dl-row') && !document.querySelector('.dlwin')", 15)
        self.assertEqual(w.call(f"/api/talk/{cid}")[0], 404)  # unknown discussion
        self.assertFalse(b.js(f"'dl:{cid}' in wins"))
        self.assertEqual(b.js("window.__errs.concat(window.__pollErrs)"), [])

    def test_nouvelle_visible_repliee(self):
        b, w = self.b, self.web()
        self.load(w)
        b.js("document.getElementById('dl-btn').click()")
        b.wait("!!document.querySelector('.dlist .dl-new')")
        b.js("winMin('talks', true)") if b.js("typeof TALKS_ID === 'undefined'") else b.js("winMin(TALKS_ID, true)")
        b.wait("document.querySelector('.dlist').classList.contains('min')")
        time.sleep(0.4)
        r = b.js("(() => { const r = document.querySelector('.dlist .dl-new').getBoundingClientRect(); const o = document.querySelector('.dlist').getBoundingClientRect(); return [r.width, r.height, r.bottom <= o.bottom, getComputedStyle(document.querySelector('.dlist .dl-new')).display]; })()")
        self.assertGreater(r[0], 30)
        self.assertTrue(r[2])
        self.assertNotEqual(r[3], "none")
        self.shot("discussions-repliee.png", ".dlist")
        b.js("document.querySelector('.dlist .dl-new').click()")
        b.wait("!!document.querySelector('.dlwin')", 20)

    def test_fold_kept_on_reload(self):
        """A discussion and the list: opened, folded, found again folded after a reload, then unfolded."""
        b, w = self.b, self.web()
        self.load(w)
        b.js("document.getElementById('dl-btn').click()")
        b.wait("!!document.querySelector('.dlist .dl-new')")
        b.js("document.querySelector('.dlist .dl-new').click()")
        b.wait("!!document.querySelector('.dlwin')", 20)
        wid = b.js("document.querySelector('.dlwin').dataset.obj")
        b.js(f"winMin('{wid}', true); winMin(TALKS_ID, true); saveNow()")
        b.wait("!MaestroLayout.sync.pending && document.querySelector('.dlwin').classList.contains('min') && document.querySelector('.dlist').classList.contains('min')", 10)
        self.load(w)
        b.wait(f"objs.has('{wid}') && objs.has(TALKS_ID)", 10)
        self.assertEqual(b.js(f"[objs.get('{wid}').classList.contains('min'), objs.get(TALKS_ID).classList.contains('min')]"), [True, True])
        b.js(f"winMin('{wid}', false); winMin(TALKS_ID, false)")
        b.wait("document.querySelector('.dlwin .dl-body').innerText.includes('Discussion libre') && !!document.querySelector('.dlist .dl-row')", 20)
        self.assertEqual(b.js("window.__errs"), [])

    def test_indisponible_sans_jeton(self):
        """Server "in service" (isolation active) without ~/.dispatch/chat-token: reason displayed, nothing opens."""
        b, w = self.b, self.web(isolate_off=False)
        self.load(w)
        self.assertFalse(b.js("D.talk.ok"))
        b.wait("!document.getElementById('dl-btn').hidden")
        b.js("document.getElementById('dl-btn').click()")
        b.wait("!!document.querySelector('.dlist .dl-band')")
        self.assertIn("jeton des discussions absent", b.js("document.querySelector('.dlist .dl-band').innerText"))
        self.assertTrue(b.js("document.querySelector('.dlist .dl-new').disabled"))
        st, d = w.call("/api/talk/open", {"text": "x"})
        self.assertEqual(st, 400)
        self.assertEqual(b.js("window.__errs.concat(window.__pollErrs)"), [])

    def test_bouton_cache_sans_talks(self):
        """Desk from before the discussions (talks absent from /api/state): button hidden, phone menu without entry."""
        b, w = self.b, self.web()
        self.load(w)
        b.wait("!document.getElementById('dl-btn').hidden")
        b.js("{ const f = window.fetch; window.fetch = async (u, o) => { const r = await f(u, o); if (String(u) !== '/api/state') return r;"
             " const j = await r.json(); delete j.talks; delete j.talk; return new Response(JSON.stringify(j), {status: 200, headers: {'Content-Type': 'application/json'}}); } }")
        b.wait("document.getElementById('dl-btn').hidden", 10)
        self.assertNotIn("data-ph=\"talks\"", b.js("phMenuHtml()"))

    def test_telephone(self):
        from test_historique_pc import mouse
        b, w = self.b, self.web()
        st, r = w.call("/api/talk/open", {"text": "Une recette de rougail saucisses ?"})
        self.assertEqual(st, 200)
        cid = r["talk"]["id"]
        wait_for(lambda: w.idle(cid), 30)
        self.load(w, 390, 844, mobile=True)
        at = lambda sel: b.js(f"(() => {{ const r = document.querySelector('{sel}').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
        mouse(b, *at("#ph-menu-btn"))
        b.wait("!document.getElementById('ph-menu').hidden && !!document.querySelector('[data-ph=talks]')")
        mouse(b, *at("[data-ph=talks]"))
        b.wait("!!document.querySelector('#ph-body .dlist .dl-row')")
        self.assertEqual(b.js("document.getElementById('ph-title').textContent"), "Discussions")
        mouse(b, *at("#ph-body .dlist .dl-open .dl-tx small"))
        b.wait("!!document.querySelector('#ph-body .dlwin') && document.querySelector('#ph-body .dlwin .dl-body').innerText.includes('Bien reçu')", 20)
        self.assertEqual(b.js("document.getElementById('ph-title').textContent"), "Discussion")
        r = b.js("(() => { const r = document.querySelector('#ph-body .dlwin').getBoundingClientRect(); return [r.width, r.height]; })()")
        self.assertGreater(r[0], 360)
        self.assertGreater(r[1], 600)
        snd = "document.querySelector('#ph-body .dlwin .dl-comp .send')"
        self.assertEqual(b.js(f"{snd}.innerText.trim()"), "Envoyer")
        self.assertEqual(b.js(f"getComputedStyle({snd}.querySelector('.mt-snd-ico')).display"), "block")
        self.assertTrue(b.js("!!document.querySelector('#ph-body .dlwin [data-dict=talk] .mic')"))
        # Finger input: Enter = line break, send by the button
        b.js("{ const t = document.querySelector('#ph-body .dl-in'); t.value = 'Avec du riz ?'; t.dispatchEvent(new Event('input')) }")
        mouse(b, *at("#ph-body .dlwin .dl-comp .send"))
        b.wait("document.querySelectorAll('#ph-body .dlwin .dl-ans .mt-say').length === 2", 30)
        b.wait("document.querySelector('#ph-body .dlwin .dl-st .twin-st').textContent === 'OUVERTE' && !document.querySelector('#ph-body .dlwin .mt-think')", 30)
        # Panel within the screen frame (nothing overflows on the right)
        self.assertLessEqual(b.js("Math.round(document.querySelector('#ph-body .dlwin .dl-foot').getBoundingClientRect().right)"), 390)
        self.shot("discussion-libre-telephone.png")
        mouse(b, *at("#ph-back"))
        b.wait("!!document.querySelector('#ph-body .dlist')")
        self.assertEqual(b.js("window.__sent"), [])
        self.assertEqual(b.js("window.__errs.concat(window.__pollErrs)"), [])


if __name__ == "__main__":
    unittest.main()
