"""What a spoken answer means (module speak, reply.md#what-is-understood). Rules only, no model: an answer is clear when ALL its
words belong to a short list (yes, no, the words of one option); one word outside the list, and it is not. Pure logic.

read(heard, labels, lang, confirming) -> (kind, index):
  "yes" / "no"   clear
  "option"       clear, index of the option
  "maybe"        probably this option (a letter alone, half of a label with "not" in it): to be confirmed
  "free"         words of the user, to be read back as they are
  "cancel"       only while confirming: give up
  "unclear"      nothing usable: ask again
"""
import json
import re
import sys
import unicodedata
from pathlib import Path

import speak_text


CLICK_LANGS = ("en", "fr")  # languages of CLICK, below: their file only adds to it
LISTS = ("yes", "no", "filler", "go", "cancel", "article", "choose", "not", "last", "recommended", "both", "pointer", "pointed")


def _lexicon(path):
    """Words of a language, answer_<lang>.json (reply.md#word-list-of-a-language). ValueError, KeyError or TypeError when something
    is missing or wrong."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    for words in (*(raw[k] for k in LISTS), *raw["rank"], raw["number"], raw["endings"], raw["click"]):
        if not isinstance(words, list) or not all(isinstance(x, str) and x for x in words):
            raise TypeError("list of words expected")
    if not (raw["yes"] and raw["no"] and raw["cancel"] and raw["not"] and len(raw["rank"]) == len(raw["number"]) == 8):
        raise ValueError("yes, no, cancel, not, eight ranks and eight numbers expected")
    if not raw["click"] and path.stem[len("answer_"):] not in CLICK_LANGS:
        raise ValueError("click expected: words that delete, publish, send or pay")
    return {**{k: frozenset(raw[k]) for k in LISTS}, "rank": [frozenset(x) for x in raw["rank"]], "number": raw["number"],
            "endings": [re.compile(rf"(?<=\w{{3}})(?:{x})$") for x in raw["endings"]],
            "click": re.compile(rf"\b(?:{'|'.join(raw['click'])})") if raw["click"] else None}


def _lexicons():
    """{language: words}. A language that cannot be read aloud, or whose file is wrong, is left out: the microphone stays closed."""
    out = {}
    for p in sorted(HERE.glob("answer_*.json")):
        lang = p.stem[len("answer_"):]
        if not (HERE / f"speak_{lang}.py").is_file():
            continue
        try:
            out[lang] = _lexicon(p)
        except (OSError, ValueError, KeyError, TypeError, re.error) as e:
            print(f"module speak: {p.name} left out: {e!r}", file=sys.stderr, flush=True)
    return out


HERE = Path(__file__).resolve().parent
WORDS = _lexicons()
# Decision that only a click may answer, whatever its author forgot to say: deletion, publication, sending to others, payment.
# Too many hits cost a click; a miss costs an action that cannot be undone: these words are read whatever the voice, and stay here
# so that no missing file can take them away. Those of a language file ("click") are added for a voice in that language.
CLICK = re.compile(r"\b(?:supprim|effac|detrui|ecras|purge|vid(?:er|ez|ons)\b|jet(?:er|te|on)|reinitialis|publi(?!c\b|cs\b|que)|diffus|envo[iy]|expedi|transmet|"
                   r"poste[rz]?\b|partag|deplo[iy]|mise? en (?:ligne|production|prod)|mett\w+ en (?:ligne|production|prod)|livr(?:er|e|ons)\b|"
                   r"push|pousse|merge|fusionn|achet|achat|pa(?:yer|ye|ie|iement|yment)\b|command(?:er|ons)\b|"
                   r"delet|remov|eras|wip(?:e|ing)|overwrit|reset|publish|releas|send|deploy|ship|share|buy|purchas|drop(?:s|ped|ping)?\b)")


def plain(text):
    s = "".join(c for c in unicodedata.normalize("NFKD", str(text or "").casefold()) if not unicodedata.combining(c))
    return re.findall(r"[^\W_]+", s)


def needs_click(*texts, lang=None):
    """lang: that of the voice."""
    rules = [CLICK, *filter(None, [WORDS.get(lang, {}).get("click")])]
    return any(rule.search(" ".join(plain(t))) for rule in rules for t in texts)


def _tokens(text, lang):
    return plain(speak_text.language(lang).normalise(str(text or "")))  # numbers in letters, on both sides


def _cut(tokens, *lists):
    """(what the lists do not cover, numbers of the lists found); longest phrases first."""
    rest, found, i = [], set(), 0
    while i < len(tokens):
        for n in range(4, 0, -1):
            phrase = " ".join(tokens[i:i + n])
            hit = next((k for k, words in enumerate(lists) if len(tokens) >= i + n and phrase in words), None)
            if hit is not None:
                found.add(hit)
                i += n
                break
        else:
            rest.append(tokens[i])
            i += 1
    return rest, found


def _labelled(rest, labels, w):
    """(kind, index) from the words of the labels, None: none has them all."""
    def stem(x):
        for ending in w["endings"]:  # bleue = bleu, columns = column
            x = ending.sub("", x)
        return x
    said, sets = {stem(x) for x in rest}, [{stem(x) for x in t if x not in w["article"]} for t in labels]
    exact = [i for i, s in enumerate(sets) if s == said]
    hits = exact if len(exact) == 1 else [i for i, s in enumerate(sets) if said <= s]
    if not hits:
        return None
    if len(hits) > 1:
        return "unclear", None
    i = hits[0]
    own = said - set().union(*(s for j, s in enumerate(sets) if j != i))
    left_out = {stem(x) for x in w["not"]} & sets[i] - said  # "publish" must not become "do not publish"
    yes_no = not exact and not _cut(rest, w["yes"], w["no"])[0]  # "oui" for the option "Oui, ce soir"
    letters = own and all(len(x) == 1 for x in own)  # heard wrong too easily
    return ("maybe" if left_out or yes_no or letters else "option"), i


def _ranked(tokens, count, recommended, w):
    """(kind, index) from "the first", "option two", "your recommendation", a letter or a number alone; None otherwise."""
    if w["both"] & set(tokens):
        return None
    rest = [x for x in _cut(tokens, w["filler"])[0] if x == "d" or x not in w["article"]]  # "la D": the letter
    phrase = " ".join(rest)
    short = " ".join(_cut(rest, w["choose"])[0])
    for p in (phrase, short):
        i = next((k for k, words in enumerate(w["rank"]) if p in words), None)
        if p in w["last"]:
            i = count - 1
        elif p in w["recommended"]:
            i = recommended
        if i is not None:
            return ("option", i) if i < count else ("unclear", None)
    if short in w["number"] and w["pointer"] & set(tokens):  # "the one", "the two"
        return None
    i = w["number"].index(short) if short in w["number"] else ord(short) - 97 if re.fullmatch("[a-h]", short) else None
    return None if i is None else ("maybe", i) if i < count else ("unclear", None)


def _option(tokens, labels, recommended, w):
    article = lambda ts: [x for x in ts if x not in w["article"]]  # noqa: E731
    ways = [article(tokens), article(_cut(tokens, w["filler"], w["choose"])[0]), article(_cut(tokens, w["yes"], w["filler"], w["choose"])[0])]
    if w["pointer"] & set(tokens):  # "the blue one"
        ways += [x[:-1] for x in ways if len(x) > 1 and x[-1] in w["pointed"] and x[-2] not in w["not"] and not any(x[-2] in r for r in w["rank"] + [w["last"]])]
    named = next((r for r in (_labelled(x, labels, w) for x in ways if x) if r), None)
    ranked = _ranked(tokens, len(labels), recommended, w) or _ranked(_cut(tokens, w["yes"])[0], len(labels), recommended, w)
    if named and ranked and named[1] != ranked[1]:
        return "unclear", None
    return named or ranked


def read(heard, labels=(), lang="fr", confirming=False, recommended=None):
    w = WORDS[lang]
    tokens = _tokens(heard, lang)
    yes = w["yes"] | w["go"] if confirming else w["yes"]
    rest, found = _cut(tokens, yes, w["no"], w["filler"])
    if not tokens or not rest and not found & {0, 1}:
        return "unclear", None
    if confirming and not _cut(tokens, w["cancel"], w["filler"], w["no"])[0] and _cut(tokens, w["cancel"])[1]:
        return "cancel", None
    if confirming and not rest and len(found & {0, 1}) == 1 and "?" not in heard:  # about the answer read back, not about the question
        return ("yes" if 0 in found else "no"), None
    if labels:
        texts = [_tokens(x, lang) for x in labels]
        got = _option(tokens, texts, recommended, w)
        if not got and confirming:  # "no, the first one"
            after, no = _cut(tokens, w["no"])
            got = _option(after, texts, recommended, w) if no and after else None
        if got:
            return ("maybe", got[1]) if got[0] == "option" and "?" in heard else got
    if not rest:
        clear = len(found & {0, 1}) == 1 and not labels and "?" not in heard
        return (("yes" if 0 in found else "no") if clear else "unclear"), None
    return ("unclear" if all(len(x) == 1 for x in tokens) else "free"), None
