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
}
WORDS = {"fr": FR}
# Decision that only a click may answer, whatever its author forgot to say: deletion, publication, sending to others, payment.
# Too many hits cost a click; a miss costs an action that cannot be undone.
CLICK = re.compile(r"\b(?:supprim|effac|detrui|ecras|purge|vid(?:er|ez|ons)\b|jet(?:er|te|on)|reinitialis|publi(?!c\b|cs\b|que)|diffus|envo[iy]|expedi|transmet|"
                   r"poste[rz]?\b|partag|deplo[iy]|mise? en (?:ligne|production|prod)|mett\w+ en (?:ligne|production|prod)|livr(?:er|e|ons)\b|"
                   r"push|pousse|merge|fusionn|achet|achat|pa(?:yer|ye|ie|iement|yment)\b|command(?:er|ons)\b|"
                   r"delet|remov|eras|wip(?:e|ing)|overwrit|reset|publish|releas|send|deploy|ship|share|buy|purchas|drop(?:s|ped|ping)?\b)")


def plain(text):
    s = "".join(c for c in unicodedata.normalize("NFKD", str(text or "").casefold()) if not unicodedata.combining(c))
    return re.findall(r"[^\W_]+", s)


def needs_click(*texts):
    return any(CLICK.search(" ".join(plain(t))) for t in texts)


def _tokens(text, lang):
    return plain(speak_text.language(lang).normalise(str(text or "")))  # numbers in letters, on both sides


def _stem(w):
    """bleue = bleu, vertes = vert."""
    return re.sub(r"(?<=\w{3})e$", "", re.sub(r"(?<=\w{3})[sx]$", "", w))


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
    said, sets = {_stem(x) for x in rest}, [{_stem(x) for x in t if x not in w["article"]} for t in labels]
    exact = [i for i, s in enumerate(sets) if s == said]
    hits = exact if len(exact) == 1 else [i for i, s in enumerate(sets) if said <= s]
    if not hits:
        return None
    if len(hits) > 1:
        return "unclear", None
    i = hits[0]
    own = said - set().union(*(s for j, s in enumerate(sets) if j != i))
    left_out = {_stem(x) for x in w["not"]} & sets[i] - said  # "publish" must not become "do not publish"
    yes_no = not exact and not _cut(rest, w["yes"], w["no"])[0]  # "oui" for the option "Oui, ce soir"
    letters = own and all(len(x) == 1 for x in own)  # heard wrong too easily
    return ("maybe" if left_out or yes_no or letters else "option"), i


def _ranked(tokens, count, recommended, w):
    """(kind, index) from "the first", "option two", "your recommendation", a letter or a number alone; None otherwise."""
    if "les" in tokens:  # "les deux": both, not the second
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
    i = w["number"].index(short) if short in w["number"] else ord(short) - 97 if re.fullmatch("[a-h]", short) else None
    return None if i is None else ("maybe", i) if i < count else ("unclear", None)


def _option(tokens, labels, recommended, w):
    article = lambda ts: [x for x in ts if x not in w["article"]]  # noqa: E731
    ways = [article(tokens), article(_cut(tokens, w["filler"], w["choose"])[0]), article(_cut(tokens, w["yes"], w["filler"], w["choose"])[0])]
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
