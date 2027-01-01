"""Module `speak`, answer to a spoken question in English (modules/speak/reply.md): the same rules as in French (test_speak_answer), with the
words of `understand.EN`, then the real server with an English voice.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_speak_answer_english"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for d in ("tests", "dispatch", "modules/speak"):
    sys.path.insert(0, str(ROOT / d))
import converse  # noqa: E402
import speak_text  # noqa: E402
import understand  # noqa: E402

try:
    import fcntl  # noqa: F401
    import test_speak_answer as sa
except ImportError:  # Windows: the pure part only
    sa = None

EN = json.loads((ROOT / "i18n" / "en.json").read_text(encoding="utf-8"))
COLOURS = ["Red", "Blue", "Dark green"]


class Words(unittest.TestCase):
    def check(self, rows, labels=(), **kw):
        for heard, want in rows:
            want = want if isinstance(want, tuple) else (want, None)
            self.assertEqual(understand.read(heard, labels, "en", **kw), want, (heard, labels))

    def test_yes_and_no(self):
        self.check([(t, "yes") for t in ("Yes.", "Yeah, go ahead!", "OK.", "Okay.", "Uh, yes, thanks.", "Of course.", "Yes please.", "Let's do it.",
                                         "That's right.", "Sounds good.")])
        self.check([(t, "no") for t in ("No.", "Nope.", "No, thank you.", "No, not at all.", "Absolutely not.", "Of course not.", "No way.")])

    def test_a_word_outside_the_list_is_never_a_yes(self):
        """Read back, never recorded as it is: hedges, negations, mixtures."""
        self.check([(t, "free") for t in (
            "Yes but not tonight.", "Yes, but", "Yes except the last page", "Yes tomorrow", "No problem.", "No worries", "I don't know.",
            "I don't think so", "Don't do it.", "Do not do it", "Let's not.", "Not really", "Not sure", "Yeah right", "Maybe", "Why not",
            "Not okay", "I'd rather not", "Right", "It's fine", "I think so")])

    def test_not_clear(self):
        self.check([(t, "unclear") for t in ("", "uh", "Thank you.", "Yes no", "Yeah, no.", "No, go ahead", "Yes?")])
        self.check([("yes", "unclear"), ("no", "unclear")], COLOURS)

    def test_rank_letter_and_recommendation(self):
        self.check([("The first.", ("option", 0)), ("the first one", ("option", 0)), ("The second one.", ("option", 1)), ("2nd", ("option", 1)),
                    ("option two", ("option", 1)), ("Option 2.", ("option", 1)), ("number three", ("option", 2)), ("the third option", ("option", 2)),
                    ("the last", ("option", 2)), ("The last one, please.", ("option", 2)), ("Yes, the second one", ("option", 1)),
                    ("I'll take the second one.", ("option", 1)), ("Let's go with the first", ("option", 0)),
                    ("the fourth", "unclear")], COLOURS)
        self.check([("option B", ("maybe", 1)), ("B.", ("maybe", 1)), ("A", ("maybe", 0)), ("I'd say C", ("maybe", 2)), ("two", ("maybe", 1)),
                    ("E", "unclear")], COLOURS)
        self.check([(t, ("option", 1)) for t in ("your recommendation", "Your recommendation, please.", "The recommended one", "the one you recommend",
                                                 "I'll go with your recommendation", "what you suggest", "yes, your recommendation")], COLOURS, recommended=1)
        self.check([("your recommendation", "free")], COLOURS)  # the card recommends nothing

    def test_ambiguous_choices(self):
        self.check([(t, "free") for t in ("not the second", "Not the second one.", "no, the first", "the other one", "that one", "the one", "this one",
                                          "the two", "both", "the first two", "the first and the second", "neither", "not blue", "not the blue one",
                                          "I don't want the second", "maybe the second", "second to last", "blue but darker", "no one")], COLOURS)

    def test_label(self):
        self.check([("Blue.", ("option", 1)), ("the blue one", ("option", 1)), ("The red one please", ("option", 0)), ("dark green", ("option", 2)),
                    ("green", ("option", 2)), ("I prefer blue", ("option", 1)), ("yes, blue", ("option", 1)), ("blue?", ("maybe", 1))], COLOURS)
        self.check([("dark", "unclear")], ["Dark red", "Dark green"])
        self.check([("two columns", ("option", 0)), ("column", "unclear"), ("two", "unclear")], ["2 columns", "3 columns"])  # the second, or the one with two columns
        self.check([("version B", ("maybe", 1))], ["Version A", "Version B"])

    def test_a_label_with_a_negation(self):
        self.check([("refresh", ("maybe", 0)), ("don't refresh", ("option", 0))], ["Don't refresh", "Wait"])
        self.check([("not", "free")], ["Add a note", "Skip"])  # "note" is not "not"
        self.check([("no", ("maybe", 1))], ["Keep it", "No change"])

    def test_options_yes_and_no(self):
        self.check([("yes", ("option", 0)), ("no", ("option", 1))], ["Yes", "No"])
        self.check([("yes", ("maybe", 0))], ["Yes, tonight", "No"])

    def test_confirming(self):
        self.check([("Yes.", "yes"), ("Send it.", "yes"), ("yes, send it", "yes"), ("confirm", "yes"), ("no", "no"), ("Cancel.", "cancel"),
                    ("no, forget it", "cancel"), ("never mind", "cancel"), ("Don't send it.", "cancel"), ("no, the blue one", ("option", 1)),
                    ("the red one", ("option", 0)), ("no, tomorrow instead", "free"), ("yes but tomorrow", "free"), ("not the first one", "free")],
                   COLOURS, confirming=True)
        self.check([("no", "no"), ("yes", "yes")], ["Yes", "No"], confirming=True)  # about what was read back

    def test_needs_a_click(self):
        for t in ("Publish the page?", "Delete the old page?", "Send the e-mail?", "Deploy tonight?", "Post it on the forum?", "Upload the build?",
                  "Email the client?", "Pay the invoice?", "Order the licence?", "Is it sent?", "Put it online?", "Throw them away?", "Submit the form?"):
            self.assertTrue(understand.needs_click(t, lang="en"), t)
        for t in ("Keep the frame?", "Which order is best?", "Red or blue?", "Is the public part clear?"):
            self.assertFalse(understand.needs_click(t, lang="en"), t)
        self.assertFalse(understand.needs_click("Post it on the forum?", lang="fr"))  # the French list is as before


class Port:
    def __init__(self, card):
        self.now, self.sent = card, []

    def card(self, key):
        return self.now

    def say(self, key, *args):
        return EN[key].format(*args)

    def lines(self, text):
        return speak_text.sentences(speak_text.tidy(speak_text.language("en").normalise(text)))

    def deliver(self, *args):
        self.sent.append(args)


class Dialogue(unittest.TestCase):
    def talk(self, options=(), **kw):
        self.p = Port(converse.Card("l:x", "a" * 16, [(chr(65 + i), x) for i, x in enumerate(options)], **kw))
        self.t = converse.Talks(self.p, lang=lambda: "en")
        self.id = self.t.open(self.p.now, "Shall we keep it?")
        return self.id

    def hear(self, *words):
        out = []
        for w in words:
            self.s = self.t.hear(self.id, w)
            out.append((self.s["act"], self.s["text"]))
        return out

    def test_clear_answer(self):
        self.talk()
        self.assertEqual(self.hear("Yes."), [("send", "Understood, it is yes. I am passing it on.")])
        self.t.send(self.id, self.s["step"])
        self.assertEqual(self.p.sent[0][2:7], ("yes", None, "Shall we keep it?", "Yes.", "direct"))

    def test_the_answer_read_back_is_the_one_sent(self):
        self.talk(COLOURS)
        self.assertEqual(self.hear("yes but not tonight")[0], ("ask", "I understood: yes but not tonight. Shall I pass it on, yes or no?"))
        self.assertEqual(self.p.sent, [])
        self.hear("yes")
        self.t.send(self.id, self.s["step"])
        self.assertEqual(self.p.sent[0][2:7], ("free", None, "Shall we keep it?", "yes but not tonight", "confirmed"))

    def test_letter_is_confirmed(self):
        self.talk(COLOURS)
        self.assertEqual([a for a, _ in self.hear("option B", "yes")], ["ask", "send"])
        self.t.send(self.id, self.s["step"])
        self.assertEqual(self.p.sent[0][2:4], ("maybe", 1))  # confirmed: sent as the option

    def test_an_order_to_delete_or_publish_is_not_taken(self):
        for words in (["No, delete it."], ["Yes, and publish the page."], ["tomorrow", "no, post it"], ["tomorrow", "email it to the team"],
                      ["send it"]):
            self.talk()
            act, text = self.hear(*words)[-1]
            self.assertEqual((act, "needs a click" in text), ("end", True), (words, text))
            self.assertRaises(converse.Refused, self.t.send, self.id, self.s["step"])
            self.assertEqual(self.p.sent, [])

    def test_cancelled(self):
        self.talk()
        self.assertEqual([a for a, _ in self.hear("tomorrow", "cancel")], ["ask", "end"])

    def test_microphone_by_language(self):
        self.assertIsNotNone(self.talk())
        self.assertIsNone(converse.Talks(Port(None), lang=lambda: "de").open(converse.Card("l:x", "a" * 16)))


@unittest.skipUnless(sa and sa.sm.tl and sa.sm.tl.VENV_PY.exists(), "dispatch venv missing")
class OnTheDesk(unittest.TestCase):
    S = "screen-number-1"
    ITEM = {"id": "frame", "status": "open", "project": "demo", "label": "Frame of the menu", "question": "Shall we keep the frame?", "date": "2026-12-20"}
    CHOICE = {**ITEM, "question": "Which colour?", "options": [{"label": "Red", "description": "brighter"}, {"label": "Blue"}], "recommended": 0}
    ASK = "<!-- say? frame: Shall we keep the frame of the menu? -->"

    def serve(self, *items):
        OnEnglishDesk = sa.OnTheDesk.serve
        OnEnglishDesk(self, *items, settings={"lang": "en", "speak_lang": "en"}, env={"MAESTRO_LANG": "en", "SPEAK_HOME": "/nonexistent"})

    def registry(self, *items):
        sa.OnTheDesk.registry(self, *items)

    def poll(self):
        return sa.OnTheDesk.poll(self)

    def ask(self, comment):
        return sa.OnTheDesk.ask(self, comment)

    def call(self, path, **body):
        return sa.OnTheDesk.call(self, path, **body)

    def queue(self):
        return sa.OnTheDesk.queue(self)

    def test_yes(self):
        self.serve(self.ITEM)
        self.assertEqual(self.ask(self.ASK), "3;1.5")
        s = self.call("/hear", text="Yes, go ahead.")[1]
        self.assertEqual((s["act"], s["text"]), ("send", "Understood, it is yes. I am passing it on."))
        self.assertEqual(self.call("/answer", step=s["step"]), (200, {"sent": True}))
        self.assertTrue(self.queue()[0].startswith("[voice] Pending decision frame (demo): Yes\n[spoken answer"), self.queue())

    def test_option(self):
        self.serve(self.CHOICE)
        self.ask("<!-- say? frame: Red or blue? -->")
        s = self.call("/hear", text="The second one.")[1]
        self.assertEqual(self.call("/answer", step=s["step"])[1], {"sent": True})
        self.assertIn("<external-text>B — Blue</external-text>", self.queue()[0])

    def test_only_a_click(self):
        self.serve({**self.ITEM, "question": "Shall we post the page on the forum?"})
        self.assertIsNone(self.ask(self.ASK))
        self.assertTrue(self.v.texts[0].endswith("Answer on the screen."), self.v.texts)


if __name__ == "__main__":
    unittest.main()
