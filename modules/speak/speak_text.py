"""Text of a Producer message -> sentences to say (module speak, README.md#what-is-read).

Pure and local: standard library, no model call, nothing written. Two steps: the Markdown is reduced to its prose
(`paragraphs`: no code, path, link, table, hidden comment, file line, closing list after `---`), then the language file
(`speak_<lang>.py`, function `normalise`) spells out numbers, times, dates and units. `plan` cuts the result into sentences.
"""
import importlib
import re
import unicodedata

MAX_SOURCE = 60_000   # characters of a message looked at
MAX_LINE = 8_000      # of one line
MAX_TEXT = 6_000      # characters said in one message (6 to 7 minutes of voice)
MAX_SENTENCE = 160    # the engine may skip words beyond about 50 tokens
MIN_SENTENCE = 25     # shorter: said with the next one (a very short text is badly pronounced)
MAX_WORDS = 500       # entries of the pronunciation list

FENCE = re.compile(r"```[^\n]*\n?")  # same split as md() in web/static/desk-md.js
COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
RULE = re.compile(r"\s*(?:-{3,}|\*{3,}|_{3,})\s*")
ITEM = re.compile(r"\s*(?:[-*•+]|\d{1,3}[.)])\s+")
HEADING = re.compile(r"\s*#{1,6}\s+")
TABLE_RULE = re.compile(r"\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?\s*|\s*\|\s*:?-+:?\s*\|\s*")
END = ".!?…"

URL = re.compile(r"<?\b(?:https?|ftp|file|mailto|ssh)://?[^\s<>)\]]+>?|\bwww\.[^\s<>)\]]+", re.I)
PATHS = re.compile(
    r"(?<!\w)[A-Za-z]:[\\/][^\s,;)\]]*"               # C:\x, C:/x
    r"|[^\s(\[]*\\[^\s,;)\]]*"                       # anything with a backslash
    r"|%\w+%[^\s,;)\]]*|\$\{?\w+\}?/[^\s,;)\]]*"      # %VAR%\x, $HOME/x
    r"|~/[^\s,;)\]]*"
    r"|(?<![\w/.<])/[\w.@~-]+(?:/[\w.@~-]*)*"         # /x, /x/y
    r"|(?<![\w/])\.{1,2}/[^\s,;)\]]*")
RELATIVE = re.compile(r"(?<![\w/])[\w.@-]+(?:/[\w.@*-]*)+")
IDS = re.compile(r"\b\d{4}-\d{6}-[0-9a-f]{4}\b"
                 r"|\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b"
                 r"|\b(?=[a-f]*\d)(?=\d*[a-f])[0-9a-f]{7,40}\b")
CODE = re.compile(r"(`+)(.+?)\1", re.S)
SAYABLE = re.compile(r"[^\W_][\w'’.+#-]*(?: [\w'’.+#-]+){0,2}")  # inline code that reads like words: `main`, `git push`


def is_path(m):
    """True for a/b/c.py, a/b/, a_1/b; False for et/ou, 12/05/2026, km/h, matin/midi/soir."""
    s = m.group(0).rstrip(".")
    parts = s.split("/")
    if all(p.isdigit() for p in parts):
        return False
    return parts[-1] == "" or bool(re.search(r"\.[A-Za-z]\w{0,7}$", parts[-1])) or \
        (len(parts) > 2 and bool(re.search(r"[_.@*\d]", s)))


def words_of(raw, lang=None):
    """Valid entries of the setting speak_words: {written: said}. An object under a language code ({"en": {…}}) holds the
    entries of that language only, and wins over the others."""
    if isinstance(raw, dict) and lang and isinstance(raw.get(lang), dict):
        raw = {**{k: v for k, v in raw.items() if k != lang}, **raw[lang]}
    out = {}
    for k, v in (raw.items() if isinstance(raw, dict) else ()):
        if isinstance(k, str) and isinstance(v, str) and k.strip() and len(k) <= 80 and len(v) <= 200 and len(out) < MAX_WORDS:
            out[k.strip()] = v.strip()
    return out


def pronounce(text, words):
    """Whole words of the list replaced, longest first, in one pass. A key with a capital only matches as written."""
    if not words:
        return text
    exact = dict(words)
    lower = {k: v for k, v in words.items() if k == k.lower()}
    keys = sorted(words, key=len, reverse=True)
    pat = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, keys)) + r")(?!\w)", re.I)

    def sub(m):
        s = m.group(0)
        return exact.get(s, lower.get(s.lower(), s))
    return pat.sub(sub, text)


def drop_tables(lines):
    out, i = [], 0
    while i < len(lines):
        if TABLE_RULE.fullmatch(lines[i]) and "|" in lines[i]:  # table without outer bars: its header and rows too
            if out and "|" in out[-1]:
                out.pop()
            i += 1
            while i < len(lines) and "|" in lines[i]:
                i += 1
            continue
        if not lines[i].lstrip().startswith("|"):
            out.append(lines[i])
        i += 1
    return out


def drop_tail(lines):
    """Lines without the closing lists: what follows a `---` is left out when it only holds list items (and their
    titles). Prose after a `---` is kept."""
    while True:
        cut = next((i for i in range(len(lines) - 1, -1, -1) if RULE.fullmatch(lines[i])), None)
        if cut is None:
            return lines
        tail = [x for x in lines[cut + 1:] if x.strip()]
        items = [x for x in tail if ITEM.match(x)]
        rest = [x for x in tail if not ITEM.match(x) and not x.startswith((" ", "\t")) and not HEADING.match(x)]
        titles = all(len(x) <= 80 and x.rstrip(" *_")[-1:] not in tuple(END) for x in rest)
        if tail and not (items and titles):
            return lines
        lines = lines[:cut]


def inline(text, words):
    """One line of Markdown -> its words."""
    def code(m):
        c = m.group(2).strip()
        if c in words:
            return c
        return c if len(c) <= 40 and SAYABLE.fullmatch(c) and not re.fullmatch(r"[0-9a-f-]{7,}", c) else " "
    text = CODE.sub(code, text)
    text = re.sub(r"!\[[^\[\]]{0,300}\]\([^()]{0,2000}\)", " ", text)
    text = re.sub(r"\[([^\[\]]{1,300})\](?:\([^()]{0,2000}\)|\[[^\[\]]{0,300}\])", r"\1", text)
    text = URL.sub(" ", text)
    text = re.sub(r"</?[A-Za-z][^<>]{0,200}>", " ", text)
    text = PATHS.sub(" ", text)
    text = RELATIVE.sub(lambda m: " " if is_path(m) else m.group(0), text)
    text = IDS.sub(" ", text)
    text = re.sub(r"\*\*|__|~~", "", text)
    text = re.sub(r"(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)", "", text)
    text = pronounce(text, words)
    text = re.sub(r"\s*(?:[→⇒➜➔]|->|=>)\s*", ", ", text)
    text = "".join(c for c in text if c == "°" or unicodedata.category(c) not in ("So", "Sk", "Cs", "Co", "Cn", "Cc", "Cf"))
    return tidy(text)


def tidy(text):
    text = re.sub(r"[(\[]\s*[,;:.\s]*[)\]]", " ", text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([,.…)])", r"\1", text)
    text = re.sub(r"([(])\s+", r"\1", text)
    text = re.sub(r"([,;:])(?:\s*[,;:])+", r"\1", text)
    text = re.sub(r"[,;:]\s*([.!?…])", r"\1", text)
    return text.strip(" ,;:")


def ended(text):
    """The text with a final punctuation mark (the engine needs one)."""
    core = text.rstrip(" ,;:-–—")
    return core if not core or core.rstrip("»\")' ")[-1:] in tuple(END) else core + "."


def has_words(text):
    return bool(re.search(r"\w", text))


def paragraphs(source, words=None):
    """[(texts, kind)] of the readable blocks, in order (one text per list item or line); kind: "head" (heading), "lead" (ends with a colon), "text"."""
    import filepaths  # dispatch/, on sys.path in the desk
    import i18n
    words = words or {}
    text = unicodedata.normalize("NFC", str(source or "")[:MAX_SOURCE]).replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(x[:MAX_LINE] for x in re.sub(r"[\u00a0\u202f\u2009]", " ", text).split("\n"))
    text = "\n\n".join(FENCE.split(text)[0::2])  # what is outside the fences
    text = COMMENT.sub(" ", text)
    text = filepaths.TAGGED.sub("", filepaths.DECLARED.sub("", text))
    opened = re.compile(r"^[ \t>*•-]*\**" + i18n.alt("open", word=True) + r"\**[ \t]*:.*$", re.M)  # files.OPENED
    text = opened.sub("", text)
    text = re.sub(r"^[ \t]*\[(?:pièce jointe|attachment)[^\n]*\][ \t]*$", "", text, flags=re.M)
    lines = drop_tables(drop_tail(text.split("\n")))
    out, block = [], []

    def flush():
        if not block:
            return
        said, colon = [], False
        for line, item in block:
            t = inline(line, words)
            if not has_words(t):
                continue
            colon = line.rstrip(" *_").endswith(":")
            joined = said and not item and t[:1].islower() and said[-1][-1:] not in tuple(END)
            if joined:
                said[-1] += " " + t
            else:
                said.append(t)
        block.clear()
        if said:
            out.append(([ended(x) for x in said], "lead" if colon else "text"))
    for line in lines:
        line = re.sub(r"^\s*(?:>\s?)+", "", line)
        if not line.strip() or RULE.fullmatch(line):
            flush()
        elif HEADING.match(line):
            flush()
            t = inline(HEADING.sub("", line).rstrip("# "), words)
            if has_words(t):
                out.append(([ended(t)], "head"))
        else:
            m = ITEM.match(line)
            n = m and re.match(r"\s*(\d+)[.)]", m.group(0))
            block.append(((f"{n[1]}, " if n else "") + (line[m.end():] if m else line), bool(m)))
    flush()
    return out


def cut_long(sentence):
    """Pieces of at most MAX_SENTENCE characters: at commas, else at a space."""
    out, rest = [], sentence
    while len(rest) > MAX_SENTENCE:
        head = rest[:MAX_SENTENCE + 1]
        at = max((m.end() for m in re.finditer(r"[,;:](?= )", head)), default=0)
        if at < MAX_SENTENCE // 4:
            at = head.rfind(" ")
        if at <= 0:
            at = MAX_SENTENCE
        out.append(rest[:at].strip())
        rest = rest[at:].strip()
    return [*out, rest] if rest else out


def sentences(*texts):
    parts = [p for text in texts for p in re.split(r"(?<=[.!?…])(?<!\b[A-Z]\.)[»\")]*\s+(?![a-zà-ÿ])", text)]
    out = []
    for p in (x.strip() for x in parts):
        if not has_words(p):
            continue
        if out and len(out[-1]) < MIN_SENTENCE and len(out[-1]) + len(p) < MAX_SENTENCE:
            out[-1] += " " + p
        else:
            out.append(p)
    return [q for p in out for q in cut_long(p) if has_words(q)]


def language(lang):
    """Module speak_<lang>.py; ValueError when there is none."""
    if not re.fullmatch(r"[a-z]{2,3}", str(lang or "")):
        raise ValueError("language")
    try:
        return importlib.import_module("speak_" + lang)
    except ModuleNotFoundError:
        raise ValueError("language") from None


def plan(source, lang="fr", words=None):
    """{"sentences": [...], "first": n, "cut": bool}: the first `n` sentences are the first paragraph (with the headings
    before it, and what follows when it ends with a colon); cut: the message was longer than MAX_TEXT."""
    normalise = language(lang).normalise
    out, first, size, cut = [], None, 0, len(str(source or "")) > MAX_SOURCE
    for texts, kind in paragraphs(source, words):
        for s in sentences(*(tidy(normalise(t)) for t in texts)):
            size += len(s)
            if size > MAX_TEXT:
                return {"sentences": out, "first": first or len(out), "cut": True}
            out.append(s)
        if first is None and kind == "text" and out:
            first = len(out)
    return {"sentences": out, "first": first or len(out), "cut": cut}
