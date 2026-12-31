"""Desk, "To decide": a card still to decide is never greyed (its answer kept by the page), without a browser. The functions
of app.js run in node, when present, on fake states; end to end in Chromium: tests/test_decisions.py.
Run: python3 -m unittest tests.test_decision_grisee"""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from desk_src import desk_js  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
JS = desk_js()
NODE = shutil.which("node")


def fn(name):
    return re.search(rf"^(?:async )?function {name}\(.*?^}}", JS, re.M | re.S).group(0)


def const(name):
    m = re.search(rf"^const {name} = .*$", JS, re.M)
    return m.group(0) if m else ""


CODE = "\n".join([const(n) for n in ("qAnswered", "qSig", "qDone", "qPicks", "qCards", "decSending", "decRow", "decMine", "decCard", "decDone", "askKey", "taskOpen", "taskAsks", "taskSent", "qFlying", "ansOf", "extAns")]
                 + [re.search(r"^const decFree = .*?^};", JS, re.M | re.S).group(0)]
                 + [fn(n) for n in ("decSent", "decMark", "decAnswered", "qSend", "cardHtml", "cardOpts", "loopCard")])

HARNESS = """
const POLL_TIMEOUT = 0, DEC_SENT_TTL = 2 * 3600e3, dec = { sent: {} };
let D, sendOk = true, onSend = null, posts = [], postOk = true, sent = 0;
const i18n = { t: (k) => k, many: (n) => n > 1 }, esc = String, qMd = String;
const post = (path, b) => { posts.push(b); return postOk ? Promise.resolve({}) : Promise.reject(new Error('503')); };
let external = null, kept = null;
const send = async (text, inp, fixes, ext, k) => { sent++; external = ext; kept = k; await null; onSend?.(); return sendOk; };
const nop = () => {}, save = nop, decLeave = (ks) => ks.forEach((k) => decSending.add(k)), decBack = (ks) => ks.forEach((k) => decSending.delete(k));
const decClosed = nop, renderPend = nop, DX = { btn: () => '', form: () => '', notes: () => '' }, qRender = nop, loopAge = () => '', loopTip = loopAge, dur = loopAge, taskTitle = () => '', decOrigin = () => '', histSteps = () => [];
const loopOptions = (l) => ({ text: l.question, opts: l.options.map((o, i) => ({ key: 'AB'[i], label: o.label, desc: o.description, rec: i === l.recommended })) });
const grey = (s) => (qDone(s) ? 'GREY' : 'ACTIVE'), secHtml = grey, directBtns = grey, BV = { html: (c, s) => grey(s), drop: nop };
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

    def test_libelle_marque_externe(self):
        """The label of an option goes to the desk as `external` (framed for the Producer); a typed answer never does."""
        self.assertEqual(self.play("row(); const c = card(), a = ansOf(c.secs[0].opts[1]);"
                                   " await qSend(c.secs[0].msg(a), [['x', a]], c); out.push(external);"
                                   " decSending.clear(); qAnswered.clear(); await qSend('t', [['x', 'libre']], c); out.push(external)"),
                         [["B — Deux"], []])

    def test_echec_message(self):
        """Answer refused: the card comes back, so the message never says that the text is in the input box or the review."""
        self.assertEqual(self.play("row(); sendOk = false; await answer(); out.push(kept, view())"), [True, "ACTIVE"])
        self.assertRegex(fn("adSend"), r"await send\(.*, true, go\.map\(decCard\)\)\) \{ if \(keys\.length\) decBack\(keys\)")
        for lg in ("en", "fr"):
            t = json.loads((ROOT / "i18n" / f"{lg}.json").read_text(encoding="utf-8"))
            got = self.send_failures(t)
            back = {False: t["ui.texte_remis_dans_la_zone_de"], True: t["ui.texte_garde_dans_la_relecture"]}
            for phone in (False, True):
                card, busy, typed = got[phone]
                self.assertEqual(card, t["ui.message_non_envoye_raison"].replace("{0}", "refusé"))
                self.assertEqual(busy, t["ui.envoi_deja_en_cours"])
                self.assertIn(back[phone], typed)  # typed message: the text does go back
                for text in (card, busy):
                    for word in ("input box", "review", "zone de saisie", "relecture"):
                        self.assertNotIn(word, text)

    def send_failures(self, texts):
        """Messages of the real send() on a PC, then on a phone: [card refused, card while a send runs, typed refused]."""
        code = """
const T = %s, i18n = { t: (k, ...a) => T[k].replace(/\\{(\\d)\\}/g, (_, i) => a[i]) };
let D = null, phone = false, shown = '', sending = false;
const pending = [], pieces = [], renderChat = () => {}, renderPieces = renderChat, isPhone = () => phone, toast = (t) => { shown = t; };
class Element {}
const post = () => Promise.reject(Object.assign(new Error('refusé'), { status: 503, sent: false }));
%s
(async () => { const out = [];
  for (phone of [false, true]) {
    const row = [];
    await send('x', false, null, [], true); row.push(shown);
    sending = true; await send('x', false, null, [], true); row.push(shown); sending = false;
    await send('x', true, null, []); row.push(shown);
    out.push(row);
  }
  console.log(JSON.stringify(out)); })();
""" % (json.dumps(texts), fn("send"))
        r = subprocess.run([NODE, "-"], input=code, capture_output=True, text=True, encoding="utf-8", timeout=20)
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

    def test_reponse_libre(self):
        """Words of one's own ("Other…"): the card stays, usable, with them; a choice made afterwards takes it out; closed item: gone."""
        free = "const inp = { blur() {} }, other = () => qSend('t', [['x', 'Pourquoi ?']], card(), null, inp);"
        self.assertEqual(self.play(free + "row(); await other(); out.push(posts[0], view(), decFree('l:x'), decDone('l:x'));"
                                   "row({ answered_at: 5, free: 'Pourquoi ?' }); decMine.clear(); out.push(view(), decFree('l:x'), decCard(card()));"
                                   "await answer(); out.push(view(), decFree('l:x'))"),
                         [{"key": "l:x", "sig": "aa", "free": "Pourquoi ?"}, "ACTIVE", "Pourquoi ?", False, "ACTIVE", "Pourquoi ?", ["l:x", "aa", 5], "out", None])
        self.assertEqual(self.play(free + "row(); sendOk = false; await other(); out.push(posts.length, view(), decFree('l:x'))"), [0, "ACTIVE", None])

    def test_question_de_la_tache_d_un_element(self):
        """Free answer to an item: the question of its task takes the plain mark, it does not come back once the item is closed."""
        self.assertEqual(self.play("row({ task_id: 'k' }); D.tasks = [{ id: 'k', state: 'needs_input', dsig: 'bb' }];"
                                   "await qSend('t', [['x', 'Non']], card(), null, { blur() {} }); out.push(posts, taskAsks(D.tasks[0]), taskSent(D.tasks[0]));"
                                   "D.open_loops = []; out.push(taskAsks(D.tasks[0]), taskSent(D.tasks[0]))"),
                         [[{"key": "l:x", "sig": "aa", "free": "Non"}, {"key": "t:k", "sig": "bb"}], True, True, False, True])

    def test_envoi_en_echec_puis_double(self):
        self.assertEqual(self.play("row(); sendOk = false; out.push(await answer(), view()); sendOk = true;"
                                   "const r = await Promise.all([answer(), answer()]); out.push(r, sent, view())"), [False, "ACTIVE", [True, False], 2, "out"])


# Phone list: the real renderQuestions and its grouping, the cards replaced by their key
PHONE = """
let D, phone = true, now = 1000, timers = [];
const els = {}, $ = (s) => (els[s] ||= { innerHTML: '', dataset: {}, replaceChildren() { this.innerHTML = ''; }, get firstChild() { return this.innerHTML; } });
const phStack = [], BV = { pull() {}, after() {} }, adTyping = () => false, adPatch = (el, html) => { el.innerHTML = html; return true; };
const i18n = { t: (k, ...a) => [k, ...a].join(' ') }, esc = String, isPhone = () => phone, sigs = {};
const decSending = new Set(), decSent = (k) => decSending.has(k) || !!D.items.find((c) => c.key === k)?.answered;
const decItems = () => D.items, todoItems = () => [], chTitle = (c) => c.ch;
const qAnswered = new Map(), qPicks = new Map(), adPick = new Map(), adSkip = new Set();
const cardHtml = (c) => `[${c.key}]`, adChHtml = (x) => `[${x.ch}:${x.items.map((c) => c.key)}]`, adHeir = () => null;
const adListHtml = (g) => g.chantiers.map(adChHtml).join('') + g.singles.map(cardHtml).join('');
const performance = { now: () => now }, document = { hidden: false };
const setTimeout = (f, ms) => { timers.push(ms); return timers.length; }, clearTimeout = (t) => { if (t) timers[t - 1] = null; }, poll = () => {};
let decLeftAt = -1e9, pollT = 0, phDec = null;
%s
const it = (key, o) => ({ key, title: key, meta: '', secs: [], ...o });
const list = (...items) => { D = { items }; renderQuestions(); return [els['#questions'].innerHTML, els['#q-title'].innerHTML.replace(/<.*?>/g, '')]; };
const out = []; %s; console.log(JSON.stringify(out));
"""


@unittest.skipUnless(NODE, "node missing")
class PhoneList(unittest.TestCase):
    def play(self, body, names=("renderQuestions", "adGroups", "adAllHtml"), consts=("adIds",)):
        code = "\n".join([const(n) for n in consts] + [fn(n) for n in names])
        r = subprocess.run([NODE, "-"], input=PHONE % (code, body), capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_answered_card_leaves(self):
        """Alone or in a chantier, answered here (send running) or from another device: out of the list and of its count."""
        rows = self.play("out.push(list(it('a'), it('b'), it('c', { ch: 'z' }), it('d', { ch: 'z' })));"
                         "out.push(list(it('a', { answered: 1 }), it('b'), it('c', { ch: 'z', answered: 1 }), it('d', { ch: 'z' })));"
                         "decSending.add('b'); out.push(list(it('a'), it('b'))); decSending.clear(); out.push(list(it('a'), it('b')))")
        self.assertIn("[z:c,d]", rows[0][0])
        self.assertIn("[a][b]", rows[0][0])
        self.assertEqual(rows[0][1], "ui.a_decider_3 4")
        self.assertIn("[z:d]", rows[1][0])
        self.assertIn("[b]", rows[1][0])
        self.assertNotIn("[a]", rows[1][0])
        self.assertEqual(rows[1][1], "ui.a_decider_3 2")
        self.assertEqual(rows[2:], [['<nav class="ph-decs">[a]</nav>', "ui.a_decider_3 1"], ['<nav class="ph-decs">[a][b]</nav>', "ui.a_decider_3 2"]])  # leaves, back after a failure

    def test_one_at_a_time(self):
        """Panel "decision": the card chosen in the list; when it is answered elsewhere, another one takes its place."""
        self.assertEqual(self.play("phStack.push('questions', 'decision'); phDec = 'b'; out.push(list(it('a'), it('b'))[0], list(it('a'), it('b', { answered: 1 }))[0], phDec);"
                                   "phDec = 'c:z'; out.push(list(it('a'), it('c', { ch: 'z' }))[0].includes('[z:c]'))"), ["[b]", "[a]", "a", True])

    def test_last_card(self):
        rows = self.play("out.push(list(it('a', { answered: 1 }))); out.push(list())")
        self.assertIn("ui.ad_plus_rien", rows[0][0])
        self.assertIn("ui.reponses_envoyees_au_producer", rows[0][0])
        self.assertEqual(rows[0][1], "ui.rien_a_decider")
        self.assertIn("ui.quand_une_decision", rows[1][0])

    def test_tap_right_after_a_departure(self):
        """The next card takes the place of the one that leaves: a quick second tap does not answer it (phone only)."""
        self.assertEqual(self.play("const tap = (detail) => dblSend({ detail, target: { closest: () => ({}) } });"
                                   "out.push(tap(1)); decLeftAt = now; now += 200; out.push(tap(1)); phone = false; out.push(tap(1), tap(2)); phone = true; now += 400; out.push(tap(1))",
                                   (), ("DBL_TAP_MS", "dblSend")), [False, True, False, True, False])

    def test_one_poll_timer(self):
        self.assertEqual(self.play("pollNext(); pollNext(); document.hidden = true; pollNext(); out.push(timers)", ("pollNext",)),
                         [[None, None, 15000]])


if __name__ == "__main__":
    unittest.main()
