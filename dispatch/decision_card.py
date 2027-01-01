"""Decision card (docs/decision-card.md): what a question, its options and the FILE: lines of a report make together.

Pure: texts and dictionaries in, dictionary out; no disk, no network. The desk (web/cards.py) brings the lines, the state
and the size of the files. The kind of card is deduced, never declared: "choice" (no picture), "views" (pictures per
option), "board" (one picture for all), "result" (before and after)."""
import functools
import re
import struct

import i18n

MAX_VIEWS = 3      # per option; the others become attachments
MAX_CHOICES = 5    # beyond: a defect, every option stays
MAX_ANNEXES = 4
RATIO = 1.05       # largest / smallest proportion accepted between pictures shown at the same place
IMAGES = {"png", "jpg", "jpeg", "gif", "webp", "bmp"}  # what the desk shows in place (web/files.py IMAGES, VIDEOS)
VIDEOS = {"mp4", "webm", "mov"}

# Defects: code -> text (i18n/<lang>.json)
TEXTS = {
    "letters": "card.letters",
    "unlinked": "card.unlinked",
    "no_picture": "card.no_picture",
    "views_differ": "card.views_differ",
    "proportions": "card.proportions",
    "board_letters": "card.board_letters",
    "missing_file": "card.missing_file",
    "no_consequence": "card.no_consequence",
    "too_many_options": "card.too_many_options",
    "many_recommended": "card.many_recommended",
    "too_many_annexes": "card.too_many_annexes",
    "no_caption": "card.no_caption",
}

# ---------- options written in a question: same rules as parseQuestion / optOf of decision-parse.js, splitOptions of desk-md.js
# (tests/test_decision_card.py plays the same questions through both) ----------
OPT_LINE = re.compile(r"^\s*(?:[-*•]\s+)?\**([A-H]|[1-9])\**\s?[):]\**\s+(\S.*)$")
# Recommendation written in a text. The words and their grammar come from the sheet of the languages (`lang.rec_*` of i18n/<lang>.json,
# regular expressions without a group); what surrounds them is here. The desk reads with the same ones (rec_sources, web/page.py).
REC_FORMS = {
    "MARK": r"\s*[(\[]\s*(?:option\s+)?(?:{rec_mark})\s*[)\]]|\s+[—–-]\s+(?:{rec_end})\s*$",   # "(recommended)", "… — recommended"
    "REF": r"(?:{rec_ref})\(?\**([A-H1-9])\b",                                                 # "I recommend B"
    "TAIL": r"[.;,]?\s+((?:{rec_tail})\(?\**[A-H1-9]\b.*)$",                                   # the same, at the end of an option
    "LINE": r"^\s*[-*•>]?\s*\**(?:{rec_line})(\S.*)$",                                         # "Recommendation: …", on its line
    "SENT": r"([.!?])\s+(?:{rec_sentence})(\S.*)$",                                            # "… ? Recommendation: …"
}
REC_WORD = re.compile(r"\{(\w+)\}")
REC_WORDS = sorted({k for form in REC_FORMS.values() for k in REC_WORD.findall(form)})


@functools.lru_cache(maxsize=64)
def rec_fragment(text):
    """`text` when it can be put in REC_FORMS, in Python and on the page; "" otherwise."""
    try:
        return text if text and not re.search(r"\(\?(?:P|[a-zA-Z]+[:)])", text) and not re.compile(text).groups else ""
    except re.error:
        return ""


@functools.lru_cache(maxsize=8)
def _rec_build(words):
    def every(m):
        return "|".join(w[m[1]] for w in map(dict, words) if w[m[1]]) or "(?!)"  # nothing at all: never found
    src = {name: REC_WORD.sub(every, form) for name, form in REC_FORMS.items()}
    return src, {name: re.compile(x) for name, x in src.items()}


def _rec():
    """French and English are always read, as the protocol markers are, and the language of the desk and of the workers. Asked at
    each reading: the catalogues may change under a running process."""
    langs = dict.fromkeys(("fr", "en", i18n.lang(), i18n.known(i18n.settings.get("worker_lang")) or "en"))
    return _rec_build(tuple(tuple((k, rec_fragment(texts.get("lang." + k, ""))) for k in REC_WORDS) for texts in map(i18n.catalogue, langs)))


def rec_sources():
    return _rec()[0]


REC_KEY = re.compile(r"^\s*\**\(?([A-H])\b(?![’'])")
SPLIT = (re.compile(r"^(.+?)\s+[—–]\s+(.+)$", re.S), re.compile(r"^(.+?)\s+-\s+(.+)$", re.S))
# Letter written at the start of a label: "A — Red", "A · Red", "A : Red" (noKey of app.js)
LETTER = re.compile(r"^\s*\**([A-H])\**\s*[—–·:]\**\s+(\S.*)$", re.S)
# "(not tried)" / "(no picture)": the option has no picture and says why
MARKS = {"untried": re.compile(r"\s*\(\s*(?:non essay[ée]e?|not tried|untried)\s*\)", re.I),
         "no_picture": re.compile(r"\s*\(\s*(?:sans image|no (?:image|picture)|without (?:image|picture))\s*\)", re.I)}


def _split_options(line):
    for first, second, cut in ((r"(^|\s)A ?: \S", r"(^|\s)B ?: \S", r"\s*[/·;,|]?\s+(?=[A-F] ?: \S)"),
                               (r"(^|\s)A\) \S", r"(^|\s)B\) \S", r"\s*[/·;,|]?\s+(?=[A-H]\) \S)"),
                               (r"(^|\s)1\) \S", r"(^|\s)2\) \S", r"\s*[/·;,|]?\s+(?=[1-9]\) \S)")):
        if re.search(first, line) and re.search(second, line):
            line = re.sub(cut, "\n", line)
    return line


def rec_key(text):
    m = REC_KEY.search(str(text or "")) or _rec()[1]["REF"].search(str(text or ""))
    return m.group(1) if m else None


def _run(lines, i):
    """Letters of the option lines that follow one another from line i (blank and recommendation lines skipped), in the order
    written ("B : ..." then "A : ..."), when they are exactly A, B, C... or 1, 2, 3...; otherwise None (optRun of app.js)."""
    keys, rec_line = [], _rec()[1]["LINE"]
    for line in lines[i:]:
        m = OPT_LINE.match(line)
        if m:
            keys.append(m[1])
        elif line.strip() and not rec_line.match(line):
            break
    base = "1" if keys[0].isdigit() else "A"
    return keys if len(keys) > 1 and sorted(keys) == [chr(ord(base) + j) for j in range(len(keys))] else None


def parse_question(src):
    """Question text -> ([(key, option as written)], key of the recommendation written in a sentence or None). Fewer than two
    options, or a list of sub-questions ("1) … ? 2) … ?"): no option."""
    return _parse(src)[:2]


def _parse(src):
    """parse_question, then the lines read and the number of the first option line (None: no option)."""
    opts, first, rest, closed, reco, run = [], None, [], False, "", None
    rec = _rec()[1]
    lines = "\n".join(map(_split_options, str(src or "").strip().split("\n"))).split("\n")
    for i, line in enumerate(lines):
        m = None if closed else OPT_LINE.match(line)
        if m and not opts:
            run = _run(lines, i)
        if m and (run[len(opts):len(opts) + 1] == [m[1]] if run else m[1] == chr(ord(opts[0][0]) + len(opts)) if opts else m[1] in "A1"):
            tail = rec["TAIL"].search(m[2])
            first = i if first is None else first
            opts.append((m[1], m[2][:tail.start()] if tail else m[2]))
            if tail:
                r = rec["LINE"].match(tail[1])
                if r:
                    reco = r[1]
                else:
                    rest.append(tail[1])
            continue
        r = rec["LINE"].match(line)
        sent = None if r else rec["SENT"].search(line)
        if r:
            reco = r[1]
            continue
        if sent:
            reco = sent[2]
            rest.append(line[:sent.start() + 1])
            continue
        if opts and line.strip():
            closed = True
        rest.append(line)
    if len(opts) < 2 or (opts[0][0].isdigit() and all(s.rstrip().endswith("?") for _, s in opts)):
        return [], None, lines, None
    ref = rec["REF"].search("\n".join(rest).strip())
    return opts, ref[1] if ref else rec_key(reco), lines, first


def reword(src, question):
    """Question of a report with other words before its options (question "" = its own words); the lines of the options are kept
    as written. -> (text, key of the recommended option or None); text None: the new words change what is read as options."""
    opts, ref, lines, first = _parse(src)
    read = [_read(k, s) for k, s in opts]
    best = _recommend(read, None, ref)[0]
    if not question:
        return str(src or "").strip(), best
    text = "\n".join([question, *(lines[first:] if first is not None else [])])
    return (text if parse_question(text)[0] == opts else None), best


def _take(rx, s):
    return bool(rx.search(s)), rx.sub("", s, count=1).strip()


def _read(key, label, description=None):
    """One option: marks and written letter read; description None = written in the label ("label — consequence")."""
    o = {"key": key, "raw": label, "rec": False, "mark": None}
    texts = [label, description or ""]
    for n, t in enumerate(texts):
        got, t = _take(_rec()[1]["MARK"], t)
        o["rec"] = o["rec"] or got
        for name, rx in MARKS.items():
            got, t = _take(rx, t)
            o["mark"] = name if got else o["mark"]
        texts[n] = t
    o["label"], o["description"] = texts
    m = LETTER.match(o["label"])
    o["letter"], o["bare"] = (m[1], m[2]) if m else (None, o["label"])
    o["split"] = description is None
    return o


def _letters(opts, fixes, defects):
    """The letter written in a label is the one of the button: removed when repeated, given to the button when every option
    has its own; otherwise nothing is touched and it is said."""
    written = [o["letter"] for o in opts]
    wrong = [o["key"] for o in opts if o["letter"] and o["letter"] != o["key"]]
    unclear = bool(wrong) and (None in written or len(set(written)) < len(written))
    same = [o["key"] for o in opts if o["letter"] == o["key"]]
    for o in opts:
        if o["letter"] and (o["letter"] == o["key"] or not unclear):
            o["key"], o["label"], o["letter"] = o["letter"], o["bare"], None
    if unclear:
        defects.append(("letters", wrong))
    elif wrong:
        fixes.append(("relettered", [o["key"] for o in opts]))
    if same and not (wrong and not unclear):
        fixes.append(("letter_removed", same))


def options_of_text(question):
    opts, ref = parse_question(question)
    return [_read(k, s) for k, s in opts], ref


def options_of_registry(rows):
    """rows: [{label, description}] of open_loops.options_of."""
    return [_read(chr(65 + i), str(r.get("label") or ""), str(r.get("description") or "")) for i, r in enumerate(rows or [])]


def _recommend(opts, recommended, ref):
    """Key of the recommended option. recommended: field of the registry (index from 0, letter or label)."""
    hit = None
    if isinstance(recommended, int) and not isinstance(recommended, bool):
        hit = opts[recommended] if 0 <= recommended < len(opts) else None
    elif isinstance(recommended, str) and recommended.strip():
        want = recommended.strip()
        hit = next((o for o in opts if o["key"] == want.upper() or want.lower() in (o["label"].lower(), o["raw"].strip().lower())), None)
    marked = [o for o in opts if o["rec"]]
    if not hit and not marked and ref:
        hit = next((o for o in opts if o["key"] == ref), None)
    best = hit or (marked[0] if marked else None)
    many = [o["key"] for o in opts if o["rec"] or o is best]
    return best["key"] if best else None, many if len(many) > 1 else []


def _same(s):
    """Text for a comparison: case, spaces, Markdown marks and final punctuation aside; signs count ("+10 %" is not "-10 %")."""
    return " ".join(re.sub(r"[*`_]+", "", str(s or "")).split()).strip(" .,;:!?«»\"'").casefold()


def _only(pairs):
    """{text: key} of the texts that name one key only."""
    by = {}
    for text, k in pairs:
        by.setdefault(text, set()).add(k)
    return {text: next(iter(ks)) for text, ks in by.items() if text and len(ks) == 1}


def _settle(opts):
    """Final keys and labels of options read for themselves (the question of a task): [(key, comparable label)]."""
    _letters(opts, [], [])
    _finish(opts)
    return [(o["key"], _same(o["label"])) for o in opts]


def _finish(opts):
    """Label and consequence of the options written on one line; a letter left to check stays in front of the label."""
    for o in opts:
        if o["split"]:
            text, head = (o["bare"], o["letter"] + " — ") if o["letter"] else (o["label"], "")
            m = SPLIT[0].match(text) or SPLIT[1].match(text)
            if m:
                o["label"], o["description"] = head + m[1].strip(), m[2].strip()


def link(files, question, opts):
    """Lines of a task's report for a registry item that takes its question over: the Producer may have reordered or
    rewritten the options, so a view follows the option of the same label, whatever its letter; a board, whose letters are
    drawn, stays one only if they still name the same options. The rest becomes attachments. -> (files, letters not linked)"""
    theirs = _only((label, k) for k, label in _settle(options_of_text(question)[0]))
    mine = [(_same(o["label"]), o["key"]) for o in opts]  # "Red — warm" written whole in the label: "Red" too
    short = [(_same(m[1]), o["key"]) for o in opts if (m := SPLIT[0].match(o["label"]))]
    names = _only(mine + short)
    to = {k: names[label] for label, k in theirs.items() if label in names}
    res, lost = [], []
    for f in files:
        if f["role"] == "option":
            if to.get(f["letters"]):
                f = {**f, "letters": to[f["letters"]]}
            else:
                lost.append(f["letters"])
                f = {**f, "role": "file", "letters": "", "option": f["letters"]}
        elif f["role"] == "board" and any(to.get(k) != k for k in f["letters"]):
            lost += [k for k in f["letters"] if to.get(k) != k]
            f = {**f, "role": "file", "option": f["letters"]}
        res.append(f)
    return res, list(dict.fromkeys(lost))


def kind_of(ext):
    ext = str(ext or "").lower()
    return "image" if ext in IMAGES else "video" if ext in VIDEOS else "other"


def _ratio(f):
    return f["w"] / f["h"] if f.get("w") and f.get("h") else None


def _off(pairs):
    """Keys whose proportions differ by more than 5 % from the others (both when they are two): pairs [(key, ratio)]."""
    known = sorted((r, k) for k, r in pairs if r)
    if len(known) < 2 or known[-1][0] / known[0][0] <= RATIO:
        return []
    if len(known) == 2:
        return [k for _, k in known]
    ref = known[(len(known) - 1) // 2][0]
    return [k for r, k in known if max(r, ref) / min(r, ref) > RATIO] or [k for _, k in known]


def _public(f, **more):
    res = {**f["ref"], "kind": f["kind"], "ext": f["ext"], "caption": f.get("caption") or "", **more}
    if f.get("name"):
        res["name"] = f["name"]
    if f.get("missing"):
        res["missing"] = True
    if f.get("w") and f.get("h"):
        res.update(w=f["w"], h=f["h"])
    return res


def build(opts, files, recommended=None, ref=None, question="", linked=False):
    """The card. opts: options_of_text / options_of_registry; files: [{id, ref, role, letters, caption, name, ext, missing, w, h}]
    in the order of the report (id: the same for the same file; ref: what the page uses to show it), those of the registry
    with own=True; linked: the files come from the task of a registry item, whose own question is `question`."""
    fixes, defects = [], []
    keys = [o["key"] for o in opts]
    _letters(opts, fixes, defects)
    moved = dict(zip(keys, [o["key"] for o in opts]))
    _finish(opts)
    keys = [o["key"] for o in opts]
    files = [{**f, "kind": kind_of(f["ext"])} for f in files]
    own = [{**f, "letters": moved[f["letters"]]} for f in files if f.get("own")]  # attached to an option, not to a letter
    files = [f for f in files if not f.get("own")]
    if linked:
        files, lost = link(files, question, opts)
        if lost:
            defects.append(("unlinked", lost))
    has = {f["letters"] for f in own}
    known = {f["id"] for f in own}
    files = own + [f for f in files if not (f["id"] in known and f["role"] in ("option", "file"))]

    views, boards, annexes, sides, lone = {k: [] for k in keys}, [], [], {}, []
    for f in files:
        role, k = f["role"], f["letters"]
        if role == "option" and f["kind"] != "other" and k in views:
            if any(v["id"] == f["id"] for v in views[k]):
                continue
            if len(views[k]) < MAX_VIEWS and (f.get("own") or k not in has):
                views[k].append(f)
                continue
        elif role == "option" and k not in views:
            defects.append(("letters", [k]))
        elif role == "board":
            boards.append(f)
            continue
        elif role in ("before", "after") and role not in sides:
            sides[role] = f
            continue
        annexes.append({**f, "option": f.get("option") or (k if role == "option" else "")})

    shown = [k for k in keys if views[k]]
    if len(keys) > 1 and len(shown) == 1:
        lone = [{**f, "option": shown[0]} for f in views[shown[0]]]
        views[shown[0]] = []
        fixes.append(("single_picture", shown))
        shown = []
    elif len(keys) > 1 and len(shown) == len(keys) and len({tuple(sorted(v["id"] for v in views[k])) for k in keys}) == 1:
        boards = [{**f, "letters": "".join(keys)} for f in views[keys[0]]] + boards
        views = {k: [] for k in keys}
        fixes.append(("same_picture", keys))
        shown = []
    if len(sides) == 1:
        lone += [{**f, "side": role} for role, f in sides.items()]
        sides = {}
    model = "result" if sides else "views" if shown else "board" if boards else "choice"

    best, many = _recommend(opts, recommended, ref)
    if shown:
        bare = [o["key"] for o in opts if not views[o["key"]] and not o["mark"]]
        if bare:
            defects.append(("no_picture", bare))
        names = {k: [_same(v.get("caption")) for v in views[k]] for k in shown}
        differ = len({tuple(sorted(n)) for n in names.values()}) > 1
        if differ:
            defects.append(("views_differ", shown))
        places = {}
        for k in shown:
            for i, v in enumerate(views[k]):
                places.setdefault(i if differ else (names[k][i], names[k][:i].count(names[k][i])), []).append((k, _ratio(v)))
        off = {k for pairs in places.values() for k in _off(pairs)}
        if off:
            defects.append(("proportions", [k for k in keys if k in off]))
    if sides and _off([(r, _ratio(f)) for r, f in sides.items()]):
        defects.append(("proportions", [], f"{i18n.marker('before')} / {i18n.marker('after')}"))
    drawn = {k for b in boards for k in b["letters"]}
    twice = {k for b in boards for k in b["letters"] if b["letters"].count(k) > 1}
    if boards and (drawn != set(keys) or twice):
        defects.append(("board_letters", sorted(drawn ^ set(keys) | twice)))
    gone = [f for f in [v for k in keys for v in views[k]] + boards + lone + [*sides.values()] + annexes if f.get("missing")]
    if gone:
        letters = {k for k in keys if any(v.get("missing") for v in views[k])} | {k for f in gone for k in f.get("option") or f["letters"]}
        defects.append(("missing_file", [k for k in keys if k in letters], ", ".join(dict.fromkeys(f["name"] for f in gone if f.get("name")))))
    mute = [o["key"] for o in opts if not o["description"] and not (not o["split"] and SPLIT[0].match(o["label"]))]
    if mute:
        defects.append(("no_consequence", mute))
    if len(opts) > MAX_CHOICES:
        defects.append(("too_many_options", []))
    if many:
        defects.append(("many_recommended", many))
    if len(annexes) > MAX_ANNEXES:
        defects.append(("too_many_annexes", []))
    if any(not f.get("caption") for f in annexes):
        defects.append(("no_caption", [], str(sum(not f.get("caption") for f in annexes))))

    def media(f):
        more = {"option": f["option"]} if f.get("option") else {}
        return _public(f, **more, **({"side": f["side"]} if f.get("side") else {}))
    return {"model": model, "recommended": best,
            "options": [{"key": o["key"], "label": o["label"], "description": o["description"], "mark": o["mark"],
                         "views": [_public(v) for v in views[o["key"]]]} for o in opts],
            "boards": [_public(f, letters=list(f["letters"])) for f in boards], "proofs": [media(f) for f in lone],
            "before": _public(sides["before"]) if sides else None, "after": _public(sides["after"]) if sides else None,
            "annexes": [media(f) for f in annexes],
            "fixes": [{"code": c, "options": ks} for c, ks in fixes],
            "defects": _messages(defects)}


def _messages(defects):
    """[{code, options, message}], one entry per code."""
    by = {}
    for code, ks, *extra in defects:
        d = by.setdefault(code, {"code": code, "options": [], "extra": ""})
        d["options"] += [k for k in ks if k not in d["options"]]
        d["extra"] = extra[0] if extra else d["extra"]
    limits = {"too_many_options": MAX_CHOICES, "too_many_annexes": MAX_ANNEXES}
    return [{"code": c, "options": d["options"],
             "message": i18n.t(TEXTS[c], d["extra"] or ", ".join(d["options"]) or limits.get(c, ""))}
            for c, d in by.items()]


# ---------- size of a picture, from the first bytes of its file ----------

def picture_size(data):
    """(width, height) of a PNG, GIF, BMP, WebP or JPEG, None if unknown (vector, truncated, other)."""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            size = struct.unpack(">II", data[16:24])
        elif data[:6] in (b"GIF87a", b"GIF89a"):
            size = struct.unpack("<HH", data[6:10])
        elif data[:2] == b"BM":
            size = tuple(map(abs, struct.unpack("<ii", data[18:26])))
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            size = _webp(data)
        elif data[:2] == b"\xff\xd8":
            size = _jpeg(data)
        else:
            return None
    except (struct.error, IndexError):
        return None
    return size if size and size[0] > 0 and size[1] > 0 else None


def _webp(d):
    if d[12:16] == b"VP8X":
        return 1 + int.from_bytes(d[24:27], "little"), 1 + int.from_bytes(d[27:30], "little")
    if d[12:16] == b"VP8L":
        n = struct.unpack("<I", d[21:25])[0]
        return 1 + (n & 0x3FFF), 1 + (n >> 14 & 0x3FFF)
    if d[12:16] == b"VP8 ":
        w, h = struct.unpack("<HH", d[26:30])
        return w & 0x3FFF, h & 0x3FFF
    return None


def _jpeg(d):
    i = 2
    while d[i] == 0xFF:
        m = d[i + 1]
        if m == 0xFF:
            i += 1
        elif 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack(">HH", d[i + 5:i + 9])
            return w, h
        else:
            i += 2 + struct.unpack(">H", d[i + 2:i + 4])[0]
    return None
