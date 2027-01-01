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
import re
import unicodedata

import speak_text


def _set(text):
    return frozenset(x.strip() for x in text.split(","))


def _stem_fr(w):
    """bleue = bleu, vertes = vert."""
    return re.sub(r"(?<=\w{3})e$", "", re.sub(r"(?<=\w{3})[sx]$", "", w))


def _stem_en(w):
    """columns = column. A final e is kept: "note" is not "not"."""
    return re.sub(r"(?<=\w{3})s$", "", w)


# Everything without accents nor punctuation ("d'accord" -> "d accord"), 4 words at most. A phrase wins over its words.
FR = {
    "yes": _set("oui, ouais, ouaip, oui oui, ok, okay, yes, d accord, vas y, allez y, allons y, on y va, bien sur, bien sur que oui, tout a fait, "
                "exact, exactement, absolument, parfait, c est bon, c est ca, c est oui, ca marche, ca me va, volontiers, fais le, faites le"),
    "no": _set("non, non non, nan, no, pas du tout, absolument pas, surtout pas, bien sur que non, certainement pas, pas d accord, "
               "c est non, non merci"),
    "filler": _set("euh, heu, hum, hein, ben, bah, bon, alors, donc, eh, eh bien, ah, oh, merci, s il te plait, s il vous plait, voila"),
    "go": _set("envoie, envoie le, envoie la, transmets, transmets le, transmets la, confirme, je confirme, valide, je valide"),  # yes, while confirming
    "cancel": _set("annule, annule tout, laisse tomber, oublie, stop, arrete, n envoie rien, n envoie pas"),
    "article": _set("le, la, les, l, de, du, des, d, ce, cette, celle, celui"),
    "choose": _set("je, j, prends, je prends, on prend, prenons, choisis, prefere, je prefere, veux, je veux, voudrais, je voudrais, je dirais, "
                   "plutot, option, l option, choix, solution, reponse, on part sur, je pars sur, va pour, c est, ce sera, mets, moi"),
    "not": _set("ne, n, pas, sans, ni, aucun, aucune, jamais, rien, non, sauf, plus"),
    "rank": [_set("premier, premiere, option un, numero un, choix un"), _set("deuxieme, second, seconde, option deux, numero deux, choix deux"),
             _set("troisieme, option trois, numero trois, choix trois"), _set("quatrieme, option quatre, numero quatre, choix quatre"),
             _set("cinquieme, option cinq, numero cinq, choix cinq"), _set("sixieme, option six, numero six, choix six"),
             _set("septieme, option sept, numero sept, choix sept"), _set("huitieme, option huit, numero huit, choix huit")],
    "last": _set("dernier, derniere"),
    "number": ["un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit"],
    "recommended": _set("ta recommandation, je suis ta recommandation, comme tu recommandes, comme tu conseilles, celle que tu recommandes, recommandee"),
    "both": _set("les"),  # "les deux": both, not the second
    "pointer": frozenset(),
    "stem": _stem_fr,
}
# Same form. Apostrophes are gone: "don't" -> "don t", "let's" -> "let s".
EN = {
    "yes": _set("yes, yes yes, yeah, yep, yup, ok, okay, o k, oui, sure, sure thing, of course, absolutely, definitely, certainly, exactly, correct, "
                "perfect, all right, alright, that s right, that s correct, that s it, that s a yes, sounds good, that works, works for me, "
                "go ahead, yes do, please do, do it, let s do it, lets do it, let s go, lets go"),
    "no": _set("no, no no, nope, nah, non, not at all, absolutely not, definitely not, certainly not, of course not, no way, that s a no, "
               "no thanks, no thank you"),
    "filler": _set("uh, um, uhm, er, erm, hmm, mm, ah, oh, eh, well, so, then, please, thanks, thank you, thank you very much"),
    "go": _set("send, send it, send that, confirm, confirmed, i confirm"),
    "cancel": _set("cancel, cancel it, cancel that, cancel everything, forget it, forget that, never mind, nevermind, stop, drop it, "
                   "send nothing, don t send, don t send it, don t send anything, do not send, do not send it"),
    "article": _set("the, of, this, that"),
    "choose": _set("i, i d, i ll, i take, i ll take, i will take, i pick, i ll pick, i choose, i want, i d like, i would like, i prefer, i d prefer, "
                   "i would say, i d say, i ll go with, i d go with, i would go with, we ll go with, let s go with, lets go with, go with, "
                   "let s take, lets take, let s pick, take, pick, choose, option, choice, answer, solution, it s, it is, it will be"),
    "not": _set("not, no, never, nothing, none, neither, nor, without, except, cannot, t"),  # "t": every "n't"
    "rank": [_set("first, first one, first option, first choice, option one, number one, choice one"),
             _set("second, second one, second option, second choice, option two, number two, choice two"),
             _set("third, third one, third option, third choice, option three, number three, choice three"),
             _set("fourth, fourth one, fourth option, fourth choice, option four, number four, choice four"),
             _set("fifth, fifth one, fifth option, fifth choice, option five, number five, choice five"),
             _set("sixth, sixth one, sixth option, sixth choice, option six, number six, choice six"),
             _set("seventh, seventh one, seventh option, seventh choice, option seven, number seven, choice seven"),
             _set("eighth, eighth one, eighth option, eighth choice, option eight, number eight, choice eight")],
    "last": _set("last, last one, last option, last choice"),
    "number": ["one", "two", "three", "four", "five", "six", "seven", "eight"],
    "recommended": _set("your recommendation, follow your recommendation, your suggestion, your pick, recommended, recommended one, recommended option, "
                        "what you recommend, what you suggest, as you recommend, as you suggest, one you recommend, one you suggest"),
    "both": frozenset(),
    "pointer": _set("the, this, that"),  # "that one", "the two": points at nothing we know; "the blue one": the blue
    "stem": _stem_en,
    # Only a click, on top of CLICK, for a voice in this language (a French one keeps its list)
    "click": re.compile(r"\b(?:post(?:s|ed|ing)?\b|upload|submi[ts]|e ?mail|mail(?:s|ed|ing)?\b|sent\b|forward(?:s|ed|ing)? (?:it|them|this|that|the)\b|"
                        r"go(?:es|ing)? live\b|put(?:s|ting)? (?:\w+ )?(?:live\b|online\b)|pay(?:s|ing)?\b|paid\b|"
                        r"order(?:s|ed|ing)? (?:it|them|this|that|the|a|an|one|some|more)\b|trash|discard|destroy|throw(?:s|ing)? (?:\w+ )?(?:away|out)\b|"
                        r"uninstall)"),
}
WORDS = {"fr": FR, "en": EN}
# Decision that only a click may answer, whatever its author forgot to say: deletion, publication, sending to others, payment.
# Too many hits cost a click; a miss costs an action that cannot be undone.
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
    stem = w["stem"]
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
        ways += [x[:-1] for x in ways if len(x) > 1 and x[-1] == "one" and x[-2] not in w["not"] and not any(x[-2] in r for r in w["rank"] + [w["last"]])]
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
