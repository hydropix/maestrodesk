"""Desk, "To decide": a card still to decide is never greyed (its answer kept by the page), without a browser. The functions
of app.js run in node, when present, on fake states; end to end in Chromium: tests/test_decisions.py.
Run: python3 -m unittest tests.test_decision_grisee"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "web" / "static" / "app.js").read_text(encoding="utf-8")
NODE = shutil.which("node")


def fn(name):
    return re.search(rf"^(?:async )?function {name}\(.*?^}}", JS, re.M | re.S).group(0)


def const(name):
    m = re.search(rf"^const {name} = .*$", JS, re.M)
    return m.group(0) if m else ""


CODE = "\n".join([const(n) for n in ("qAnswered", "qSig", "qDone", "qPicks", "qCards", "decSending", "decRow", "decMine")]
                 + [fn(n) for n in ("decSent", "decMark", "decAnswered", "qSend", "cardHtml", "loopCard")])

HARNESS = """
const POLL_TIMEOUT = 0, DEC_SENT_TTL = 2 * 3600e3, dec = { sent: {} };
let D, sendOk = true, onSend = null, posts = [], postOk = true, sent = 0;
const i18n = { t: (k) => k, many: (n) => n > 1 }, esc = String, qMd = String;
const post = (path, b) => { posts.push(b); return postOk ? Promise.resolve({}) : Promise.reject(new Error('503')); };
const send = async () => { sent++; await null; onSend?.(); return sendOk; };
const nop = () => {}, save = nop, decLeave = (ks) => ks.forEach((k) => decSending.add(k)), decBack = (ks) => ks.forEach((k) => decSending.delete(k));
const decClosed = nop, qRender = nop, loopAge = () => '', loopAgeHtml = () => '', taskTitle = () => '', decOrigin = () => '', histSteps = () => [];
const loopOptions = (l) => ({ text: l.question, opts: l.options.map((o, i) => ({ key: 'AB'[i], label: o.label, desc: o.description, rec: i === l.recommended })) });
const secHtml = (s) => (qDone(s) ? 'GREY' : 'ACTIVE');
%s
// Reading of the registry: row as /api/state gives it
const row = (o) => { D = { open_loops: [{ id: 'x', question: 'Q', dsig: 'aa', options: [{ label: 'Un', description: 'd' }, { label: 'Deux' }], recommended: 0, answered_at: null, reasked: false, ...o }], tasks: [] }; };
const card = () => loopCard(D.open_loops[0], {});
const answer = () => { const c = card(); return qSend('t', [['x', 'A']], c); };
const view = () => (decSent('l:x') ? 'out' : cardHtml(card()).match(/GREY|ACTIVE/)[0]);
const tick = () => new Promise((r) => setTimeout(r, 5));
(async () => { const out = []; %s; console.log(JSON.stringify(out)); })();
"""


@unittest.skipUnless(NODE, "node missing")
class Grisee(unittest.TestCase):
    def play(self, body):
        r = subprocess.run([NODE, "-"], input=HARNESS % (CODE, body), capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_description_ou_recommandation_seule(self):
        for change in ("options: [{ label: 'Un', description: 'autre' }, { label: 'Deux' }]", "recommended: 1"):
            self.assertEqual(self.play(f"row(); await answer(); out.push(view()); await tick(); row({{ dsig: 'bb', reasked: true, {change} }}); out.push(view())"),
                             ["out", "ACTIVE"], change)

    def test_deuxieme_reponse_marque_en_retard_ou_perdue(self):
        for ok in ("true", "false"):
            again = "row({ dsig: 'bb', question: 'Q2', reasked: true })"
            self.assertEqual(self.play(f"row(); await answer(); await tick(); {again}; out.push(view()); postOk = {ok}; await answer(); {again}; out.push(view());"
                                       "row({ dsig: 'cc', question: 'Q3', reasked: true }); out.push(view())"), ["ACTIVE", "out", "ACTIVE"], ok)

    def test_reecrite_pendant_l_envoi(self):
        # the current card was drawn again meanwhile (phone list): the mark still goes to the question answered
        self.assertEqual(self.play("row(); onSend = () => { row({ dsig: 'bb', question: 'Q2' }); cardHtml(card()); }; await answer(); out.push(posts[0].sig, view())"),
                         ["aa", "ACTIVE"])

    def test_marque_locale_expiree(self):
        self.assertEqual(self.play("postOk = false; row(); await answer(); row(); out.push(view()); dec.sent['l:x'] -= 3 * 3600e3; out.push(view())"), ["out", "ACTIVE"])

    def test_envoi_en_echec_puis_double(self):
        self.assertEqual(self.play("row(); sendOk = false; out.push(await answer(), view()); sendOk = true;"
                                   "const r = await Promise.all([answer(), answer()]); out.push(r, sent, view())"), [False, "ACTIVE", [True, False], 2, "out"])


if __name__ == "__main__":
    unittest.main()
