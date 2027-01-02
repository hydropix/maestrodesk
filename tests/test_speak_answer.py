"""Module `speak`, answer to a spoken question (modules/speak/reply.md): what the words mean (understand.py), the dialogue
(converse.py), the page that plays it (talk.js, in node), then the real server: which sentence opens the microphone, what the
Producer receives, what is refused. In Chromium: test_speak_module.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_speak_answer"""
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
import lang_fr  # noqa: E402,F401  (French texts checked)
import test_speak_module as sm  # noqa: E402
import steady_clock  # noqa: E402

for d in ("dispatch", "modules/speak"):
    sys.path.insert(0, str(ROOT / d))
import converse  # noqa: E402
import speak_text  # noqa: E402
import understand  # noqa: E402

FR = json.loads((ROOT / "i18n" / "fr.json").read_text(encoding="utf-8"))
COLOURS = ["Rouge", "Bleu", "Vert foncé"]


class Words(unittest.TestCase):
    def check(self, rows, labels=(), **kw):
        for heard, want in rows:
            want = want if isinstance(want, tuple) else (want, None)
            self.assertEqual(understand.read(heard, labels, **kw), want, (heard, labels))

    def test_yes_and_no(self):
        self.check([("Oui.", "yes"), ("Ouais, vas-y !", "yes"), ("D'accord.", "yes"), ("Euh, oui, merci.", "yes"), ("Bien sûr que oui", "yes"),
                    ("Non.", "no"), ("Non, pas du tout.", "no"), ("Pas d'accord.", "no"), ("Absolument pas", "no"), ("Bien sûr que non", "no")])

    def test_a_word_outside_the_list_is_never_a_yes(self):
        self.check([(t, "free") for t in ("Oui, mais pas ce soir.", "Oui sauf la dernière page", "Oui demain", "On y va mais doucement", "C'est pas bon",
                                          "Non, enfin si, demain", "Oui à condition de garder le titre", "Je crois que oui", "Demain matin")])

    def test_unclear(self):
        self.check([(t, "unclear") for t in ("", "...", "Euh.", "Oui non", "Oui ?", "B")])

    def test_options(self):
        self.check([("La bleue.", ("option", 1)), ("bleu", ("option", 1)), ("Oui, la rouge", ("option", 0)), ("Je prends la deuxième", ("option", 1)),
                    ("la première", ("option", 0)), ("La dernière.", ("option", 2)), ("option 2", ("option", 1)), ("le vert", ("option", 2)),
                    ("ta recommandation", ("option", 1)), ("plutôt la rouge", ("option", 0)),
                    ("B", ("maybe", 1)), ("la B", ("maybe", 1)), ("deux", ("maybe", 1)), ("rouge ?", ("maybe", 0)),
                    ("Oui.", "unclear"), ("la quatrième", "unclear"), ("la D", "unclear"),
                    ("pas la rouge", "free"), ("la rouge ou la bleue", "free"), ("les deux", "free"), ("la rouge avec un cadre", "free"),
                    ("non, la bleue", "free"), ("aucune des trois", "free")], COLOURS, recommended=1)

    def test_labels_inside_one_another(self):
        self.check([("garder", ("maybe", 0))], ["Ne pas garder", "Attendre"])
        self.check([("garder", ("option", 1)), ("ne pas garder", ("option", 0))], ["Ne pas garder", "Garder"])
        self.check([("ce soir", "unclear")], ["Ce soir à 20 h", "Ce soir à 22 h"])
        self.check([("dix minutes", ("option", 0)), ("minutes", "unclear")], ["10 minutes", "20 minutes"])
        self.check([("version B", ("maybe", 1))], ["Version A", "Version B"])  # only the letter tells them apart
        self.check([("deux", "unclear")], ["Deux colonnes", "Trois colonnes"])  # the second, or the one with two columns

    def test_options_yes_and_no(self):
        self.check([("oui", ("option", 0)), ("non", ("option", 1))], ["Oui", "Non"])
        self.check([("oui", ("maybe", 0))], ["Oui, ce soir", "Non"])

    def test_confirming(self):
        self.check([("Oui.", "yes"), ("envoie", "yes"), ("non", "no"), ("Annule.", "cancel"), ("non, laisse tomber", "cancel"), ("non, la bleue", ("option", 1)),
                    ("la rouge", ("option", 0)), ("oui, la rouge", ("option", 0)), ("non, plutôt demain", "free"), ("oui mais demain", "free")], COLOURS, confirming=True)
        self.check([("non", "no"), ("oui", "yes")], ["Oui", "Non"], confirming=True)  # about what was read back

    def test_needs_a_click(self):
        for t in ("On publie ?", "Supprimer l'ancienne page ?", "J'envoie le mail au client ?", "Je déploie ce soir ?", "Mettre en ligne ?", "Effacer ?",
                  "Push to main?", "Delete the old files?", "Send it?", "Buy the licence?"):
            self.assertTrue(understand.needs_click(t), t)
        for t in ("On garde le cadre ?", "La partie publique est claire ?", "Which layout?", "Rouge ou bleu ?", ""):
            self.assertFalse(understand.needs_click(t), t)


class Port:
    def __init__(self, card):
        self.now, self.sent, self.fails = card, [], None

    def card(self, key):
        return self.now

    def say(self, key, *args):
        return FR[key].format(*args)

    def lines(self, text):
        return speak_text.sentences(speak_text.tidy(speak_text.language("fr").normalise(text)))

    def deliver(self, *args):
        if self.fails:
            raise self.fails
        self.sent.append(args)


class Dialogue(unittest.TestCase):
    def talk(self, options=(), clock=time.time, **kw):
        self.card = converse.Card("l:x", "a" * 16, [(chr(65 + i), x) for i, x in enumerate(options)], **kw)
        self.p = Port(self.card)
        self.t = converse.Talks(self.p, clock=clock)
        self.id = self.t.open(self.card, "On garde ?")
        return self.id

    def hear(self, *words):
        """[(act, text)] of each answer, the last step kept."""
        out = []
        for w in words:
            self.s = self.t.hear(self.id, w)
            out.append((self.s["act"], self.s["text"]))
        return out

    def test_clear_answer(self):
        self.talk()
        self.assertEqual(self.hear("Oui."), [("send", "Compris, c'est oui. Je transmets.")])
        self.assertEqual(self.p.sent, [])  # only once the acknowledgement was heard
        self.assertEqual(self.t.send(self.id, self.s["step"]), {"sent": True})
        self.assertEqual(self.p.sent, [("l:x", "a" * 16, "yes", None, "On garde ?", "Oui.", "direct", [], None)])
        self.assertEqual(self.t.send(self.id, self.s["step"]), {"sent": True})  # reply lost, asked again
        self.assertEqual(len(self.p.sent), 1)

    def test_the_answer_read_back_is_the_one_sent(self):
        self.talk()
        got = self.hear("Oui, mais pas ce soir.", "Oui.")
        self.assertEqual(got, [("ask", "J'ai compris : Oui, mais pas ce soir. Je transmets, oui ou non ?"), ("send", "Compris, je transmets.")])
        self.t.send(self.id, self.s["step"])
        self.assertEqual(self.p.sent[0][2:7], ("free", None, "On garde ?", "Oui, mais pas ce soir.", "confirmed"))

    def test_correction_replaces(self):
        self.talk(COLOURS)
        self.assertEqual([a for a, _ in self.hear("B", "non, la première")], ["ask", "send"])
        self.t.send(self.id, self.s["step"])
        self.assertEqual(self.p.sent[0][2:4], ("option", 0))
        self.talk()
        self.assertEqual([a for a, _ in self.hear("demain", "après-demain matin", "oui")], ["ask", "ask", "send"])
        self.t.send(self.id, self.s["step"])
        self.assertEqual(self.p.sent[0][5], "après-demain matin")

    def test_no_to_the_confirmation_is_not_the_answer(self):
        self.talk()
        self.assertEqual(self.hear("demain", "non")[1], ("ask", "D'accord, je ne l'envoie pas. Quelle est ta réponse ?"))
        self.assertEqual(self.hear("non")[0][0], "send")  # this one is

    def test_an_order_to_delete_or_publish_is_not_taken(self):
        """The card is harmless, not the answer in free words: a click, as for a card that deletes."""
        for words in (["Non, supprime-le."], ["Oui, et publie la page."], ["demain", "non, publie-la"], ["demain", "envoie-le à l'équipe"]):
            self.talk()
            act, text = self.hear(*words)[-1]
            self.assertEqual((act, "un clic" in text), ("end", True), (words, text))
            self.assertRaises(converse.Refused, self.t.send, self.id, self.s["step"])
            self.assertEqual(self.p.sent, [])
        self.talk()
        self.assertEqual([a for a, _ in self.hear("demain", "oui, envoie")], ["ask", "send"])  # of the answer read back

    def test_asked_again_once(self):
        self.talk()
        self.assertEqual([a for a, _ in self.hear("", "euh")], ["ask", "end"])
        self.talk(COLOURS)
        got = self.hear("oui", "oui")
        self.assertEqual(got[0], ("ask", "Je n'ai pas compris. Tu choisis : Rouge ; ou bien : Bleu ; ou bien : Vert foncé ?"))
        self.assertEqual(got[1][0], "end")
        with self.assertRaises(converse.Refused):
            self.t.hear(self.id, "la rouge")  # over
        self.assertEqual(self.p.sent, [])

    def test_never_endless(self):
        self.talk()
        acts = [a for a, _ in self.hear(*[f"demain vers {w}" for w in ("midi", "minuit", "le soir", "le matin", "la nuit", "Paris")])]
        self.assertEqual(acts, ["ask"] * 5 + ["end"])

    def test_cancelled(self):
        self.talk()
        self.assertEqual([a for a, _ in self.hear("demain", "annule")], ["ask", "end"])

    def test_read_back_whole(self):
        self.talk()
        long = " ".join(f"mot{chr(97 + i % 26)}{chr(97 + i // 26)}" for i in range(200))
        s = self.t.hear(self.id, long)
        self.assertGreater(s["lines"], 5)
        said = " ".join(self.t.line(self.id, s["step"], n) for n in range(s["lines"]))
        self.assertTrue(all(w in said for w in long.split()))
        self.assertIsNone(self.t.line(self.id, s["step"], s["lines"]))
        self.assertIsNone(self.t.line(self.id, s["step"] - 1, 0))

    def test_card_read_again(self):
        for change, text in (({"sig": "b" * 16}, "a changé"), ({"click": True}, "un clic"), (None, "plus ouverte")):
            self.talk()
            self.p.now = change and converse.Card(**{**vars(self.card), **change})
            act, said = self.hear("Oui.")[0]
            self.assertEqual((act, text in said), ("end", True), said)
        for fails, text in ((converse.Refused("answered"), "déjà une réponse"), (converse.Refused("click"), "un clic"), (OSError("disk"), "pas pu partir")):
            self.talk()
            self.hear("Oui.")
            self.p.fails = fails
            r = self.t.send(self.id, self.s["step"])
            self.assertEqual((r["act"], text in r["text"]), ("end", True), r)

    def test_late_or_wrong_step(self):
        now = [1000.0]
        self.talk(clock=lambda: now[0])
        self.hear("Oui.")
        for step in (self.s["step"] - 1, None, self.s["step"] + 1):
            self.assertRaises(converse.Refused, self.t.send, self.id, step)
        self.assertRaises(converse.Refused, self.t.send, "unknown", 1)
        now[0] += converse.KEEP + 1
        self.assertRaises(converse.Refused, self.t.send, self.id, self.s["step"])
        self.assertIs(converse.Talks(self.p).clock, time.monotonic)  # a silence is measured whatever the time of day does

    def test_not_for_the_voice(self):
        self.assertIsNone(self.talk(click=True))
        self.assertIsNone(self.talk(whole=False))
        self.assertIsNone(self.talk(["Rouge", "**Rouge**"]))  # same sound
        self.assertIsNone(converse.Talks(Port(None), lang=lambda: "de").open(converse.Card("l:x", "a" * 16)))


PAGE = r"""
const on = {}, onDoc = {}, log = []; let mic = null, sound = null, reply = null, canAsk = true, phone = false; const answers = [];
globalThis.addEventListener = (e, f) => { on[e] = f; };
globalThis.document = { hidden: false, addEventListener: (e, f) => { onDoc[e] = f; } };
const desk = { api: '/m', t: (k) => k, toast: (t) => log.push(['toast', t]), poll() {}, isPhone: () => phone,
  post: async (p, b) => { log.push([p, b.text ?? b.step]); const a = answers.shift(); if (a instanceof Error) throw a; return a; } };
const R = { get listening() { return !!mic; }, tell: (t) => { R.told = t; }, drop() { const m = mic; mic = null; m?.(null); }, told: '',
  ask(w, p, said) { if (!canAsk) return false; log.push(['mic', w, p]); mic = said; return true; } };
const T = MaestroTalk(desk, R, (p, b) => { log.push(['voice', b.step, b.n]); return new Promise((ok) => { sound = ok; }); }, () => { sound?.(false); sound = null; });
const tick = async () => { for (let i = 0; i < 12; i++) await null; };
const say = async (d) => { const m = mic; mic = null; m(d); await tick(); };
const heard = async (whole = true) => { const s = sound; sound = null; s(whole); await tick(); };
const esc = () => { let used = false; on.keydown({ key: 'Escape', preventDefault() { used = true; }, stopImmediatePropagation() {} }); return used; };
const send = (lines = 1) => ({ step: 1, act: 'send', lines, text: 'ack' }), again = { step: 1, act: 'ask', lines: 1, text: 'sure?' };
const out = (x) => console.log(JSON.stringify(x ?? [log, T.active, R.told]));
"""


@unittest.skipUnless(shutil.which("node"), "node absent")
class Page(unittest.TestCase):
    def js(self, body):
        with tempfile.TemporaryDirectory(prefix="talk-") as t:
            f = Path(t) / "x.js"
            f.write_text((ROOT / "modules/speak/static/talk.js").read_text(encoding="utf-8") + PAGE + "\n(async () => {" + body + "})();", encoding="utf-8")
            r = subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_sent_after_the_acknowledgement(self):
        got = self.js("answers.push(send(2), { sent: true }); T.start('3;1.5;abc'); await say({ text: 'oui' }); await heard(); const before = log.length; await heard(); out([log, before, T.active, R.told]);")
        self.assertEqual(got, [[["mic", 3000, 1500], ["/m/hear", "oui"], ["voice", 1, 0], ["voice", 1, 1], ["/m/answer", 1], ["toast", "ui.speak_reponse_envoyee"]], 4, False, ""])

    def test_cancelled_during_the_acknowledgement(self):
        for how in ("esc()", "on.pointerdown({})", "(document.hidden = true, onDoc.visibilitychange())", "await heard(false)"):  # key, click, page hidden, voice cut or failed
            got = self.js(f"answers.push(send(), {{ sent: true }}); T.start('3;1.5;abc'); await say({{ text: 'oui' }}); {how}; await tick(); out();")
            self.assertEqual(got, [[["mic", 3000, 1500], ["/m/hear", "oui"], ["voice", 1, 0], ["toast", "ui.speak_reponse_non_envoyee"]], False, ""], how)

    def test_confirmation_reopens_the_microphone(self):
        got = self.js("answers.push(again, { ...send(), step: 2 }, { sent: true }); T.start('3;1.5;abc'); await say({ text: 'demain' }); await heard(); await say({ text: 'oui' }); await heard(); out();")
        self.assertEqual([x[0] for x in got[0]], ["mic", "/m/hear", "voice", "mic", "/m/hear", "voice", "/m/answer", "toast"])

    def test_silence_and_failures(self):
        silent = self.js("T.start('3;1.5;abc'); await say(null); out();")
        self.assertEqual(silent, [[["mic", 3000, 1500]], False, ""])  # no message
        self.assertEqual(self.js("answers.push(new Error('x')); T.start('3;1.5;abc'); await say({ text: 'oui' }); out();")[0][-1], ["toast", "ui.speak_reponse_non_envoyee"])
        self.assertEqual(self.js("answers.push(send(), new Error('x')); T.start('3;1.5;abc'); await say({ text: 'oui' }); await heard(); out();")[0][-1], ["toast", "ui.speak_reponse_verifier"])
        self.assertEqual(self.js("answers.push(send()); T.start('3;1.5;abc'); await say({ text: 'oui' }); phone = true; await heard(); out();")[0][-1], ["toast", "ui.speak_reponse_non_envoyee"])
        self.assertEqual(self.js("canAsk = false; out([T.start('3;1.5;abc'), T.start('3;1.5'), T.start('0;1;abc'), T.active, log]);"), [False, False, False, False, []])

    def test_refused_at_the_last_moment_is_said(self):
        got = self.js("answers.push(send(), { step: 2, act: 'end', lines: 1, text: 'too late' }); T.start('3;1.5;abc'); await say({ text: 'oui' }); await heard(); const told = R.told; await heard(); out([log.slice(3), told, T.active]);")
        self.assertEqual(got, [[["/m/answer", 1], ["voice", 2, 0]], "too late", False])

    def test_escape_left_alone_otherwise(self):
        self.assertEqual(self.js("const a = esc(); T.start('3;1.5;abc'); const b = esc(); out([a, b, T.active]);"), [False, False, True])  # microphone open: reply.js


@unittest.skipUnless(sm.tl and sm.tl.VENV_PY.exists(), "venv de dispatch absent")
class OnTheDesk(unittest.TestCase):
    S = "ecran-numero-1"
    ITEM = {"id": "cadre", "status": "open", "project": "demo", "label": "Cadre du menu", "question": "On garde le cadre ?", "date": "2026-12-20"}
    CHOICE = {**ITEM, "question": "Quelle couleur ?", "options": [{"label": "Rouge", "description": "plus vif"}, {"label": "Bleu"}], "recommended": 0}

    def serve(self, *items, **kw):
        self.v = sm.Voice()
        self.addCleanup(self.v.close)
        self.d = sm.Desk(self.v.url, modules="speak,voice", **kw)
        self.addCleanup(self.d.close)
        self.tmp = Path(self.d.w.tmp.name)
        self.registry(*items)
        self.poll()
        self.n = 0

    def registry(self, *items):
        (self.tmp / "loops.json").write_text(json.dumps({"items": list(items)}), encoding="utf-8")

    def poll(self):
        req = urllib.request.Request(self.d.base + "/api/state", headers={"X-Maestro-Speak": f"{self.S};0.0;0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    def ask(self, comment):
        """The Producer writes this comment: header of the sound."""
        self.n += 1
        aid = f"n{self.n}-0"
        self.d.add(f"n{self.n}", "Texte. " + comment)
        sm.wait(lambda: (self.poll()["speak"] or {}).get("id") == aid, what="offer")
        req = urllib.request.Request(self.d.base + "/api/m/speak/announce", data=json.dumps({"id": aid, "screen": self.S, "play": "annonce-0001"}).encode(),
                                     headers={"Content-Type": "application/json", "X-Maestro": "1"})
        with urllib.request.urlopen(req, timeout=30) as r:
            self.assertEqual(r.read()[:4], b"RIFF")
            head = r.headers["X-Maestro-Reply"]
        self.talk = head and head.split(";")[2]
        return head and ";".join(head.split(";")[:2])

    def call(self, path, **body):
        return self.d.call("/api/m/speak" + path, {"talk": self.talk, **body})

    def queue(self):
        f = self.tmp / "web" / "answer-queue.json"
        return [x["text"] for x in json.loads(f.read_text(encoding="utf-8"))["items"]] if f.exists() else []

    ASK = "<!-- say? cadre: On garde le cadre du menu ? -->"

    def test_only_a_marked_question_opens_the_microphone(self):
        long = "Une phrase assez longue pour prendre toute la place permise à une annonce, sans rien demander à personne ici, et qui continue encore un peu. "
        several = {**self.ITEM, "question": "Deux points.\n1) On garde le cadre ?\n2) On garde le titre ?"}
        screen = " Réponds à l'écran."
        for item, settings, comment, head, end in (
                (self.ITEM, {}, self.ASK, "3;1.5", ""), (self.ITEM, {"speak_reply_wait": 6, "speak_reply_pause": 0.1}, self.ASK, "6;0.5", ""),
                (self.ITEM, {"speak_reply_wait": 0}, self.ASK, None, ""), (self.ITEM, {}, "<!-- say cadre: On garde le cadre ? -->", None, ""),
                (self.ITEM, {}, "<!-- say? autre: On garde le cadre ? -->", None, ""), (self.ITEM, {}, "<!-- say?: On garde le cadre ? -->", None, ""),
                ({**self.ITEM, "kind": "action"}, {}, self.ASK, None, ""), (self.ITEM, {}, f"<!-- say? cadre: {long * 2} On garde ? -->", None, screen),
                ({**self.ITEM, "irreversible": True}, {}, self.ASK, None, screen), ({**self.ITEM, "question": "On publie la page ?"}, {}, self.ASK, None, screen),
                ({**self.ITEM, "recommendation": "Oui, puis publier la page."}, {}, self.ASK, None, screen),
                (self.ITEM, {}, "<!-- say? cadre: On supprime le cadre ? -->", None, screen), (several, {}, self.ASK, None, screen)):
            with self.subTest(comment[:40], item=item["question"], settings=settings):
                self.serve(item, settings=settings)
                self.assertEqual(self.ask(comment), head)
                self.assertTrue(self.v.texts[0].endswith(end) and ("écran" in self.v.texts[0]) == bool(end), self.v.texts)
                self.assertLessEqual(len(self.v.texts[0]), 160)

    def test_yes(self):
        self.serve(self.ITEM)
        self.ask(self.ASK)
        code, s = self.call("/hear", text="Oui, vas-y.", fixes=[{"de": "vasi", "vers": "vas-y"}, {"said": "Oui, vasi."}])
        self.assertEqual((code, s["act"], s["text"]), (200, "send", "Compris, c'est oui. Je transmets."))
        self.assertEqual(self.d.w.call("/api/m/speak/talk", {"talk": self.talk, "step": 9, "n": 0, "play": "annonce-0002"})[0], 410)
        self.assertEqual(self.queue(), [])
        self.assertEqual(self.call("/answer", step=s["step"]), (200, {"sent": True}))
        self.assertEqual(self.queue(), ["[voice] Décision en attente cadre (demo) : Oui\n[réponse à voix haute, note du bureau : question posée « On garde le cadre du menu ? », mots entendus « Oui, vas-y. », envoyés sans relecture]"
                                        "\n\n[corrections : « vasi » → « vas-y »]"])
        self.assertTrue(self.poll()["open_loops"][0]["answered_at"])
        self.assertEqual(self.call("/answer", step=s["step"]), (200, {"sent": True}))
        self.assertEqual(len(self.queue()), 1)

    def test_words_of_ones_own_keep_the_card(self):
        """Like « Autre… » on the screen: an answer, never a request for an explanation, and the card shows it until the item is closed."""
        self.serve(self.ITEM)
        self.ask(self.ASK)
        s = self.call("/hear", text="Pourquoi pas, mais seulement ce soir.")[1]
        s = self.call("/hear", step=s["step"], text="Oui.")[1]
        self.assertEqual(self.call("/answer", step=s["step"])[1], {"sent": True})
        it = self.poll()["open_loops"][0]
        self.assertEqual((it["free"], it["asks"]), ("Pourquoi pas, mais seulement ce soir.", []))
        self.assertTrue(self.queue()[0].startswith("[voice] Décision en attente cadre (demo) : Pourquoi pas"))

    def test_option_framed_as_the_text_of_somebody_else(self):
        self.serve(self.CHOICE)
        self.assertEqual(self.ask("<!-- say? cadre: Rouge ou bleu ? -->"), "3;1.5")
        s = self.call("/hear", text="La bleue.")[1]
        self.assertEqual(self.call("/answer", step=s["step"])[1], {"sent": True})
        self.assertEqual(self.queue(), ["[voice] Décision en attente cadre (demo) : <external-text>B — Bleu</external-text>\n[réponse à voix haute, note du bureau : question posée « Rouge ou bleu ? », mots entendus « La bleue. », envoyés sans relecture]"])

    def test_the_sentence_said_goes_with_the_answer(self):
        """Worded the other way round from the card: the Producer sees what the "yes" answers."""
        self.serve(self.ITEM)
        self.assertEqual(self.ask("<!-- say? cadre: On change le cadre du menu ? -->"), "3;1.5")
        s = self.call("/hear", text="Oui.")[1]
        self.assertEqual(self.call("/answer", step=s["step"])[1], {"sent": True})
        self.assertIn("question posée « On change le cadre du menu ? », mots entendus « Oui. »", self.queue()[0])

    def test_question_of_a_task(self):
        self.serve()
        d = self.tmp / "dispatch" / "tasks" / "1210-100001-ab01"
        d.mkdir(parents=True)
        (d / "prompt.txt").write_text("# Menu\n\nTexte.", encoding="utf-8")
        (d / "meta.json").write_text(json.dumps({"task_id": d.name, "project": "demo", "machine": "pc", "session_id": "s1", "started": time.strftime("%Y-%m-%d %H:%M:%S")}), encoding="utf-8")
        (d / "out.json").write_text(json.dumps({"type": "result", "subtype": "success", "is_error": False, "session_id": "s1", "result": "Fait.\n\nQUESTION: Quelle couleur ?\nA : Rouge — vif\nB : Bleu"}), encoding="utf-8")
        steady_clock.put(d / "exit", "0")
        self.assertEqual(self.ask(f"<!-- say? {d.name}: Rouge ou bleu ? -->"), "3;1.5")
        s = self.call("/hear", text="la première")[1]
        self.assertEqual(self.call("/answer", step=s["step"])[1], {"sent": True})
        self.assertIn(f"Réponse à la question de la tâche {d.name} (demo) : <external-text>A — Rouge</external-text>\n", self.queue()[0])
        self.assertTrue(next(t for t in self.poll()["tasks"] if t["id"] == d.name)["answered_at"])

    def test_refused_when_it_leaves(self):
        """The card is read again at the last moment, whatever the page says."""
        for how, text in (("changed", "a changé"), ("closed", "plus ouverte"), ("irreversible", "un clic"), ("clicked", "déjà une réponse"), ("marked", "déjà une réponse")):
            with self.subTest(how):
                self.serve(self.ITEM)
                self.ask(self.ASK)
                s = self.call("/hear", text="Oui.")[1]
                row = self.poll()["open_loops"][0]
                if how == "changed":
                    self.registry({**self.ITEM, "question": "On garde le cadre et le titre ?"})
                elif how == "closed":
                    self.registry({**self.ITEM, "status": "done"})
                elif how == "irreversible":
                    self.registry({**self.ITEM, "irreversible": True})
                elif how == "clicked":  # queued, not marked yet
                    self.assertEqual(self.d.call("/api/send", {"text": "Décision en attente cadre (demo) : Non", "answer": True})[0], 200)
                else:
                    self.assertEqual(self.d.call("/api/decision/answered", {"key": "l:cadre", "sig": row["dsig"]})[0], 200)
                before = self.queue()
                code, r = self.call("/answer", step=s["step"])
                self.assertEqual((code, r["act"], text in r["text"]), (200, "end", True), r)
                self.assertEqual(self.queue(), before)

    def test_click_after_a_spoken_answer_is_refused(self):
        self.serve(self.ITEM)
        sig = self.poll()["open_loops"][0]["dsig"]
        self.ask(self.ASK)
        s = self.call("/hear", text="Oui.")[1]
        self.assertEqual(self.call("/answer", step=s["step"])[1], {"sent": True})
        late = {"text": "Décision en attente cadre (demo) : Non", "answer": True, "cards": [{"key": "l:cadre", "sig": sig}]}
        code, r = self.d.call("/api/send", late)
        self.assertEqual((code, r["sent"], len(self.queue())), (400, False, 1))
        self.assertEqual(self.d.call("/api/send", {**late, "cards": [{"key": "l:autre", "sig": sig}]})[0], 200)

    def test_once_with_requests_at_the_same_time(self):
        self.serve(self.ITEM)
        self.ask(self.ASK)
        s = self.call("/hear", text="Oui.")[1]
        ts = [threading.Thread(target=self.call, args=("/answer",), kwargs={"step": s["step"]}) for _ in range(5)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(30)
        self.assertEqual(len(self.queue()), 1)

    def test_bad_requests_and_silence_of_the_log(self):
        self.serve(self.ITEM)
        self.ask(self.ASK)
        self.assertEqual(self.call("/hear", text=3)[0], 400)
        self.assertEqual(self.d.call("/api/m/speak/hear", {"talk": "x", "text": "Oui."})[0], 410)
        self.assertEqual(self.call("/answer", step=1)[0], 410)  # nothing heard yet
        self.assertEqual(self.call("/hear", text=sm.SECRET + " demain")[1]["act"], "ask")
        self.assertNotIn(sm.SECRET, self.d.output())


class SameLineAsAClick(unittest.TestCase):
    """The answer names the card as the page does (loopCard, taskCard, ansOf)."""

    def test_page_sources(self):
        page = (ROOT / "web/static/decisions-chat.js").read_text(encoding="utf-8") + (ROOT / "web/static/decision-parse.js").read_text(encoding="utf-8")
        for text in ("i18n.t('ui.decision_en_attente', l.id, proj ? ' (' + proj + ')' : '', a)", "i18n.t('ui.reponse_a_la_question_de_la', t.id, t.project)", "msg: (a) => `${head} : ${a}`",
                     "const ansOf = (o) => `${o.key} — ${o.label}`"):
            self.assertIn(text, page)  # changed there: change voice_cards.py deliver too


if __name__ == "__main__":
    unittest.main()
