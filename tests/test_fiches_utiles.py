"""Desk: place only the useful cards. End to end, two PCs open (two
headless Chromium on the same test app.py): burst of reports, Producer message with 4 FICHIER:,
worker question taken up in the registry or settled by the Producer during its turn, question already placed then
rephrased in the registry (window kept in place), reload with an outdated decision in the layout,
question answered (intended removal). Each window is followed by its node (MutationObserver set before app.js):
none must disappear without a gesture from the Director, and none in less than 10 s.
Simulated Producer in the page: /api/state re-read with online = true and busy = window.__busy.
Run: python3 -m unittest tests.test_fiches_utiles"""
import json
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402


def row(key):
    """JS: the \"To decide\" window lists this decision."""
    return f"!!document.querySelector(\"[data-obj='ad'] [data-ad-sel='{key}']\")"

# Set before app.js: simulated Producer (online, turn in progress = __busy) and windows life log
SPY = """(() => {
  window.__busy = false;
  const f = window.fetch;
  window.fetch = async (u, o) => {
    const r = await f(u, o);
    if (typeof u === 'string' && u.startsWith('/api/state') && r.ok) {
      const j = await r.clone().json(); j.online = true; j.busy = !!window.__busy;
      return new Response(JSON.stringify(j), { status: r.status, headers: { 'Content-Type': 'application/json' } });
    }
    return r;
  };
  window.__log = []; const born = new Map();
  new MutationObserver((recs) => {
    const now = Date.now();
    for (const r of recs) {
      for (const n of r.addedNodes) if (n.nodeType === 1 && n.classList.contains('win') && !born.has(n)) { born.set(n, now); __log.push({ ev: 'add', id: n.dataset.obj, t: now }); }
      for (const n of r.removedNodes) if (born.has(n) && !n.isConnected) { __log.push({ ev: 'rm', id: n.dataset.obj, t: now, life: now - born.get(n) }); born.delete(n); }
    }
  }).observe(document, { childList: true, subtree: true });
  // Fiches de la boîte : présence relevée toutes les 200 ms
  window.__box = {};
  setInterval(() => {
    if (typeof wins === 'undefined') return;
    const now = Date.now(), ids = new Set((wins.box?.items || []).map((it) => it.k + ':' + it.id));
    for (const k of ids) if (!__box[k] || __box[k].out) __box[k] = { in: now };
    for (const [k, v] of Object.entries(__box)) if (!ids.has(k) && !v.out) { v.out = now; __log.push({ ev: 'box-out', id: k, t: now, life: now - v.in }); }
  }, 200);
})()"""

FILES = ["C:\\Travail\\plan-alpha.md", "C:\\Travail\\notes-textures.md", "C:\\Travail\\alpha-jour.png", "C:\\Travail\\alpha-nuit.png"]


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestFichesUtiles(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        self.n = 0
        self.tr = Path(self.s.env["MAESTRO_TRANSCRIPTS"]) / "sess.jsonl"
        self.say("user", "Bonjour", -600)
        self.task()  # already finished before the first visit: the browsers are not "new"
        self.s.start()
        self.profs, self.brs = [], []

    def tearDown(self):
        for b in self.brs:
            b.close()
        for p in self.profs:
            p.cleanup()
        self.s.close()

    def say(self, kind, text, ago=0):
        self.n += 1
        ts = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() + ago))
        msg = {"role": "user", "content": text} if kind == "user" else \
            {"role": "assistant", "model": "claude-test", "stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}
        with self.tr.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"type": kind if kind == "user" else "assistant", "uuid": f"u{self.n}", "timestamp": ts, "message": msg}) + "\n")

    def task(self, result="Fait.\n\nLigne du compte rendu.", project="alpha", seen=False, parent=None, running=False):
        self.n += 1
        i = self.n
        tid = f"1208-{90000 + i:06d}-{i:04x}"
        d = self.s.home / "tasks" / tid
        d.mkdir(parents=True)
        started = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 600 + i))
        meta = {"task_id": tid, "project": project, "machine": "pc1", "started": started, "title": f"Tâche {i}",
                "prompt_preview": f"Tâche {i}", "seen": seen}
        if parent:
            meta["parent"] = parent
        (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        (d / "prompt.txt").write_text(f"# Tâche {i}\n\nDétail.", encoding="utf-8")
        if not running:
            (d / "out.json").write_text(json.dumps({"type": "result", "result": result, "is_error": False}), encoding="utf-8")
            (d / "exit").write_text("0")
        return tid

    def mark_seen(self, tid):
        p = self.s.home / "tasks" / tid / "meta.json"
        m = json.loads(p.read_text())
        m["seen"] = True
        p.write_text(json.dumps(m), encoding="utf-8")

    def browser(self):
        p = tempfile.TemporaryDirectory(prefix="utiles-cdp-")
        b = tl.Cdp(p.name)
        self.profs.append(p); self.brs.append(b)
        b.page("Page.enable")
        b.page("Page.addScriptToEvaluateOnNewDocument", source=SPY)
        b.screen(1600, 1000)
        self.open(b)
        return b

    def open(self, b):
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''", 20)
        b.wait("document.getElementById('net-led').className.includes('led-t') && Array.isArray(autoList('rep'))", 20)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")

    def all(self, expr, timeout=20):
        for b in self.brs:
            b.wait(expr, timeout)

    def busy(self, on):
        for b in self.brs:
            b.js(f"window.__busy = {'true' if on else 'false'}")

    def log(self, b):
        return b.js("window.__log")

    def added(self, b, wid):
        return any(e["ev"] == "add" and e["id"] == wid for e in self.log(b))

    def check_log(self, log, allowed, who):
        """No window nor box card removed in less than 10 s; only the expected removals."""
        out = [e for e in log if e["ev"] != "add"]
        for e in out:
            self.assertGreaterEqual(e["life"], 10000, f"{who} : {e['id']} posée puis retirée en {e['life']} ms")
            self.assertIn(e["id"], allowed, f"{who} : {e['id']} retirée sans geste du Director ({e})")

    def test_bout_en_bout(self):
        A, B = self.browser(), self.browser()
        logs = {}

        # 1. 4 reports at once, the first with 4 FICHIER:, then the Producer's message that copies them
        t1 = self.task("Maquettes faites.\n\n" + "\n".join(f"FICHIER: {f}" for f in FILES))
        rest = [self.task() for _ in range(3)]
        self.all(f"(autoList('rep') || []).includes('{rest[-1]}')")
        self.say("assistant", "Les maquettes du alpha sont prêtes :\n\n" + "\n".join(f"FICHIER: {f}" for f in FILES))
        # 2 Markdown documents + the gallery of the 2 images (FICHIER: images of one Producer message = one gallery, intended
        # since 2026-12-14): 4 keys marked (each image of the gallery too)
        self.all("(autoList('doc') || []).length === 4")
        time.sleep(12)
        for b in (A, B):
            # the 4 reports placed (threshold BOX_AT = 4, no burst rule), then the 2 Markdown documents + 1 gallery in the box
            self.assertEqual(b.js("[...objs.keys()].filter((k) => k.startsWith('r:')).sort()"), sorted([f"r:{t1}"] + [f"r:{t}" for t in rest]))
            self.assertEqual(b.js("(wins.box?.items || []).length"), 3)
            self.assertEqual(b.js("(wins.box?.items || []).filter((it) => it.k === 'file').length"), 2)
            self.assertEqual(b.js("(wins.box?.items || []).filter((it) => it.k === 'gal').map((it) => it.files.map((f) => f.name))"),
                             [["alpha-jour.png", "alpha-nuit.png"]])

        # 2. Worker question during the Producer's turn, which reads it then takes it up in the registry: never a
        #    row for the worker's question, the registry item in the "To decide" window, opened after its turn
        self.busy(True)
        q1 = self.task("J'ai fini l'essai.\n\nQUESTION: Je garde la texture de jour ?\nA : oui\nB : non")
        time.sleep(10)
        self.mark_seen(q1)
        self.s.set_loops([td.loop("texture-jour", "Texture de jour : on la garde ?", task_id=q1, project="alpha")])
        time.sleep(4)
        for b in (A, B):
            self.assertFalse(b.js("objs.has('ad') || [...objs.keys()].some((k) => k.startsWith('d:'))"), "rien de posé pendant le tour du Producer")
        self.busy(False)
        self.all(row("l:texture-jour"), 15)
        for b in (A, B):
            self.assertFalse(b.js(row(f"t:{q1}")), "question reprise au registre : jamais montrée")

        # 3. Question that the Producer settles itself (follow_up) during its turn: never shown
        self.busy(True)
        q2 = self.task("QUESTION: Je relance le rendu complet ?", project="alpha")
        self.all(f"D.tasks.some((t) => t.id === '{q2}' && t.state === 'needs_input')")
        time.sleep(3)
        self.mark_seen(q2)
        self.task(parent=q2, running=True)
        self.all(f"!openQs().some((t) => t.id === '{q2}')")
        self.busy(False)
        time.sleep(12)
        for b in (A, B):
            self.assertFalse(b.js(row(f"t:{q2}")), "question réglée par le Producer : jamais montrée")

        # 4. Question shown (Producer out of turn, already read), rephrased later in the registry: same window, in
        # place, the row becomes the registry one
        q3 = self.task("QUESTION: Quelle résolution pour la carte ? A : 2K / B : 4K", seen=True)
        self.all(row(f"t:{q3}"), 20)
        before = {id(b): b.js("[...pos.ad]") for b in (A, B)}
        time.sleep(4)
        self.s.set_loops([td.loop("texture-jour", "Texture de jour : on la garde ?", task_id=q1, project="alpha"),
                          td.loop("resolution", "Résolution de la carte : 2K ou 4K ?", task_id=q3, project="alpha")])
        self.all(f"{row('l:resolution')} && !{row(f't:{q3}')}")
        for b in (A, B):
            self.assertEqual(b.js("[...pos.ad]"), before[id(b)], "fenêtre gardée sur place")
            self.assertTrue(b.js("decItems().find((c) => c.key === 'l:resolution').secs[0].text.includes('Résolution de la carte')"))
            self.assertFalse(b.js("(wins.box?.items || []).some((it) => it.id === 'l:resolution')"))

        # 5. The Director answers in the conversation at texture-jour; the Producer closes it: its row leaves
        self.say("user", "Oui, garde la texture de jour.")
        self.s.set_loops([td.loop("resolution", "Résolution de la carte : 2K ou 4K ?", task_id=q3, project="alpha")])
        self.task(parent=q1, running=True)
        self.all(f"!{row('l:texture-jour')}", 15)
        time.sleep(1)  # layout sent

        # 6. Other PC reloaded, with a window of the former one-window-per-decision desk in the server layout: never
        # shown, removed; the "To decide" window comes back to its place
        logs["B1"] = self.log(B)
        lay = self.s.layout_of()
        lay["wins"]["d:l:perimee"] = {"type": "decision", "key": "l:perimee", "w": 560}
        lay["pos"]["d:l:perimee"] = [100, 100]
        req = urllib.request.Request(self.s.base + "/api/layout", data=json.dumps({"c": "desktop", "layout": lay}).encode(),
                                     headers={"Content-Type": "application/json", "X-Maestro": "1"}, method="POST")
        urllib.request.urlopen(req, timeout=5).read()
        self.open(B)
        B.wait(row("l:resolution"), 10)
        time.sleep(10)
        self.assertFalse(self.added(B, "d:l:perimee"), "ancienne fenêtre de décision jamais montrée au rechargement")
        self.assertNotIn("d:l:perimee", B.js("Object.keys(wins)"))

        # 7. Question answered: the Producer closes resolution -> nothing left, the window leaves both PCs
        self.s.set_loops([])
        self.task(parent=q3, running=True)
        self.all("!objs.has('ad')", 30)

        logs["A"], logs["B2"] = self.log(A), self.log(B)
        self.check_log(logs["A"], {"ad"}, "PC A")
        self.check_log(logs["B1"], set(), "PC B")
        self.check_log(logs["B2"], {"ad"}, "PC B rechargé")
        for k in ("A", "B2"):
            self.assertTrue(any(e["ev"] == "rm" and e["id"] == "ad" for e in logs[k]), "fenêtre vide retirée")
        for b in (A, B):
            self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
