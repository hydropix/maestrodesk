"""Answer to a spoken question, from the words heard to the message sent (module speak, reply.md). The page only records, plays and
tells what was done; everything is decided here, in memory. Nothing is sent before the page says that the acknowledgement was
heard to its end, and the card is read again at that moment.

`port` (web.py, Cards) is everything outside: card(key) -> Card or None, say(key, *args) -> text in the language of the voice,
lines(text) -> sentences to say, deliver(key, sig, kind, index, asked, heard, how, fixes, handler) (raises Refused, or
OSError / RuntimeError)."""
import secrets
import threading
import time
from dataclasses import dataclass, field

import understand

KEEP = 600      # s without a word: the dialogue is over
MAX_TALKS = 20
ROUNDS = 6      # answers heard for one question, whatever they were
MAX_HEARD = 4000


GONE = {"closed": "m_speak.rep_closed", "changed": "m_speak.rep_changed", "answered": "m_speak.rep_answered", "click": "m_speak.rep_click"}
OK = {"yes": "m_speak.rep_ok_yes", "no": "m_speak.rep_ok_no", "option": "m_speak.rep_ok_option"}


@dataclass
class Card:
    """A question of the desk, as it is now."""
    key: str                    # "l:<registry item>" or "t:<task>"
    sig: str                    # fingerprint (web/answered.py): another one = another question
    options: list = field(default_factory=list)  # [(letter, label)]
    recommended: int | None = None
    click: bool = False         # deletion, publication, sending to others…: never answered out loud
    whole: bool = True          # False: several questions in one, for the screen


@dataclass
class Talk:
    id: str
    key: str
    sig: str
    asked: str                  # sentence said: what a "yes" answers, which may not be worded as the card
    used: float
    step: int = 0
    act: str = "ask"            # what follows the sentence of this step: ask (microphone), send, end
    lines: list = field(default_factory=list)
    pending: tuple | None = None  # (kind, index of the option or None, words heard, fixes): read back, or about to leave
    how: str = ""               # direct | confirmed
    again: bool = False         # already asked again once
    rounds: int = 0
    sent: bool = False


class Refused(Exception):
    """The card can no longer be answered; code: closed, changed, answered or click."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def check(card, sig):
    """Refused unless this is still the question that was asked, and one that the voice may answer. `answered`: by the port."""
    if card is None:
        raise Refused("closed")
    if card.sig != sig:
        raise Refused("changed")
    if card.click or not card.whole:
        raise Refused("click")


class Talks:
    def __init__(self, port, lang=lambda: "fr", clock=time.monotonic):
        self.port, self.lang, self.clock = port, lang, clock
        self.lock = threading.RLock()
        self.talks = {}

    def open(self, card, asked=""):
        """Id of a new dialogue about this card, once `asked` is said, or None: it is not for the voice."""
        if card.click or not card.whole or self.lang() not in understand.WORDS:
            return None
        said = [" ".join(self.port.lines(label)) for _, label in card.options]
        if not all(said) or len(set(said)) < len(said):  # options that sound the same
            return None
        with self.lock:
            now = self.clock()
            kept = sorted((t for t in self.talks.values() if now - t.used <= KEEP), key=lambda t: t.used)[-MAX_TALKS + 1:]
            t = Talk(secrets.token_hex(12), card.key, card.sig, asked, now)
            self.talks = {x.id: x for x in [*kept, t]}
            return t.id

    def _talk(self, tid):
        t = self.talks.get(tid)
        if not t or self.clock() - t.used > KEEP:
            raise Refused("closed")
        t.used = self.clock()
        return t

    def _tell(self, t, act, *texts):
        text = " ".join(texts)
        t.step, t.act, t.lines = t.step + 1, act, self.port.lines(text)
        if act == "end":
            t.pending = None
        return {"step": t.step, "act": act, "lines": len(t.lines), "text": text}

    def line(self, tid, step, n):
        """Sentence n of the current step, or None."""
        with self.lock:
            t = self._talk(tid)
            return t.lines[n] if t.step == step and 0 <= n < len(t.lines) else None

    def hear(self, tid, heard, fixes=()):
        """Words heard ("" = none understood) -> {step, act, lines, text}: what to say, then what to do."""
        say = self.port.say
        with self.lock:
            t = self._talk(tid)
            if t.sent or t.act != "ask":
                raise Refused("closed")
            card = self.port.card(t.key)
            try:
                check(card, t.sig)
            except Refused as e:
                return self._tell(t, "end", say(GONE[e.code]))
            t.rounds += 1
            heard = " ".join(str(heard or "").split())[:MAX_HEARD]
            labels = [label for _, label in card.options]
            kind, i = understand.read(heard, labels, self.lang(), t.pending is not None, card.recommended)
            if kind == "cancel":
                return self._tell(t, "end", say("m_speak.rep_annule"))
            if t.pending and kind == "yes":
                t.how = "confirmed"
                return self._tell(t, "send", say("m_speak.rep_ok"))
            if t.rounds >= ROUNDS and kind not in ("yes", "no", "option"):
                return self._tell(t, "end", say("m_speak.rep_abandon"))
            if t.pending and kind == "no":
                t.pending = None
                return self._tell(t, "ask", say("m_speak.rep_redis"))
            if kind == "unclear":
                return self._again(t, labels)
            if kind in ("free", "maybe") and understand.needs_click(heard, lang=self.lang()):  # an order to delete or publish, whatever the card asks
                return self._tell(t, "end", say(GONE["click"]))
            t.pending = (kind, i, heard, list(fixes or ()))
            if kind in ("yes", "no", "option"):
                t.how = "direct"
                return self._tell(t, "send", say(OK[kind], *([_flat(labels[i])] if kind == "option" else [])))
            if kind == "maybe":
                return self._tell(t, "ask", say("m_speak.rep_confirme_option", _flat(labels[i])))
            return self._tell(t, "ask", say("m_speak.rep_confirme", _flat(heard)))

    def _again(self, t, labels):
        say = self.port.say
        if t.again:
            return self._tell(t, "end", say("m_speak.rep_abandon"))
        t.again = True
        if t.pending:
            return self._tell(t, "ask", say("m_speak.rep_encore_confirme"))
        if labels:
            return self._tell(t, "ask", say("m_speak.rep_encore_options", say("m_speak.rep_ou").join(map(_flat, labels))))
        return self._tell(t, "ask", say("m_speak.rep_encore"))

    def send(self, tid, step, handler=None):
        """The acknowledgement was heard to its end: {"sent": True}, or what to say when nothing left."""
        with self.lock:
            t = self._talk(tid)
            if t.sent:  # reply lost on the way: the same answer, once
                return {"sent": True}
            if t.act != "send" or t.step != step:
                raise Refused("closed")
            kind, i, heard, fixes = t.pending
            try:
                self.port.deliver(t.key, t.sig, kind, i, t.asked, heard, t.how, fixes, handler)
            except Refused as e:
                return self._tell(t, "end", self.port.say(GONE[e.code]))
            except (OSError, RuntimeError):
                return self._tell(t, "end", self.port.say("m_speak.rep_echec"))
            t.sent, t.pending, t.lines = True, None, []
            return {"sent": True}


def _flat(text):
    """Inside a sentence of the desk: no full stop before its end, no Markdown sign."""
    return " ".join(str(text).replace("*", "").replace("`", "").split()).rstrip(" .;:,!…")
