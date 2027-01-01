"""Server-side texts: `t(key, *args)` reads the catalogues `i18n/<lang>.json`.

Pure module (stdlib + settings, no fcntl): importable on any OS and testable on its own.

A catalogue is a flat JSON object `{key: text}`; `{0}`, `{1}`... in a text are replaced by the call's arguments
(`format(arg)`, in one pass: nothing else is interpreted, other braces stay as they are).
`{user}` / `{assistant}` = the persona settings `user_title` / `assistant_title` (`{USER}` / `{ASSISTANT}`: the same
in capitals), filled in the same pass.
The language is the `lang` setting (see settings.py): any `<lang>.json` put there is a language. A key missing from it
falls back to `en`, then to `fr`. An unknown key (absent from those too) raises KeyError when MAESTRO_I18N_STRICT is on (tests/run.sh sets it),
otherwise the key itself is returned so that a typo never breaks a task.

The `lang.*` keys of a catalogue are the sheet of the language: how it writes numbers, dates, quotes, recommendations
(docs/i18n.md#language-sheet). No code asks which language it is.

Catalogues: $MAESTRO_I18N, else `i18n/` next to this file (deployed: ~/dispatch/i18n/), else the repository's
`i18n/`. They are re-read when their file changes.

Protocol markers the code reads back (`FILE:` / `FICHIER:`, `WAIT:` / `ATTENTE:`, `[event]` / `[événement]`...) live in
one table, MARKERS: writers use `marker(name)` (form of the current language), readers accept every form whatever the
language (`forms`, `alt`, `starts`). The desk gets the same table through web/static/i18n.js. See docs/i18n.md.
"""
from __future__ import annotations

import functools
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import settings  # noqa: E402

FALLBACK = ("en", "fr")  # languages asked in turn for a key that the chosen one does not have
# Language of the texts pasted into the Producer's session that only it reads (session cleanup, [event] messages,
# meeting conclusion): English whatever `lang`, like prompts/producer.md (fewer tokens). `tp(key)` writes them.
PRODUCER_LANG = "en"
_PARAM = re.compile(r"\{(\d+|user|assistant|USER|ASSISTANT)\}")
_CODE = re.compile(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})*")  # name of a catalogue: "de", "pt-br"
_cache: dict = {}  # (folder, lang) -> (mtime, {key: text})

# Protocol markers: the code writes them and reads them back (worker reports, messages to the Producer, task prompts).
# Writers: marker(name) = form of the current language. Readers: every form below, whatever `lang` (a worker may write
# in `worker_lang`, an old line may be in the other language). `{0}` = the variable part; `{user}` = persona.
MARKERS = {
    # worker report lines: "WORD:" at the start of a line (bullet, bold allowed)
    "file": {"fr": "FICHIER:", "en": "FILE:"},          # delivered file; FICHIER in any case, FILE in capitals only
    "question": {"fr": "QUESTION:", "en": "QUESTION:"},  # question to the user, ends the report
    "wait": {"fr": "ATTENTE:", "en": "WAIT:"},          # blocked on a simple action of the user
    "resume": {"fr": "REPRISE:", "en": "RESUME:"},      # end of a WAIT:
    # words after "FILE" in a report (decision card, dispatch/filepaths.py TAGGED), read in any case
    "board": {"fr": "planche", "en": "board"},
    "before": {"fr": "avant", "en": "before"},
    "after": {"fr": "après", "en": "after"},
    # Producer message line: file to put in front of the user (the desk opens it once, any format)
    "open": {"fr": "OUVRIR:", "en": "OPEN:"},
    # tags at the start (or inside) of a message
    "done": {"fr": "[c'est fait]", "en": "[done]"},      # injected message: the user did the WAIT: action
    "meeting": {"fr": "[réunion conclue]", "en": "[meeting concluded]"},     # desk -> Producer: plan of a meeting
    "event": {"fr": "[événement]", "en": "[event]"},     # maestro-events -> Producer
    "handoff": {"fr": "[nettoyage de session]", "en": "[session cleanup]"},  # desk -> Producer, before /clear
    "attachment": {"fr": "[pièce jointe : {0}]", "en": "[attachment: {0}]"},  # one line per attached file
    "where": {"fr": "(depuis : {0})", "en": "(from: {0})"},  # presence module: place, end of a user message
    "corrections": {"fr": "[corrections : {0}]", "en": "[corrections: {0}]"},  # voice module: dictation fixes
    "spoken": {"fr": "[réponse à voix haute, note du bureau : {0}]", "en": "[spoken answer, note of the desk: {0}]"},  # speak module
    "explain": {"fr": "[explication demandée]", "en": "[explanation requested]"},  # desk -> Producer: question about a decision, no answer
    "direct": {"fr": " (message direct du {user})", "en": " (direct message from the {user})"},  # task title suffix
    "free_chat": {"fr": "Discussion libre", "en": "Free discussion"},  # default title of a free discussion
    # step of a ticket task tag, "[ticket <ref> · analysis|fix]" (read by a ticket module)
    "ticket_analysis": {"fr": "analyse", "en": "analysis"},
    "ticket_fix": {"fr": "correctif", "en": "fix"},
}
# forms also read in any case (FICHIER always was), and without their accents
_ANY_CASE = {("file", "fr"), *((n, lg) for n in ("board", "before", "after") for lg in ("fr", "en"))}


def catalogue_dir() -> Path:
    return _folder(os.environ.get("MAESTRO_I18N"))


@functools.lru_cache(maxsize=8)
def _folder(env: str | None) -> Path:
    if env:
        return Path(env).expanduser()
    here = Path(__file__).resolve().parent
    return here / "i18n" if (here / "i18n").is_dir() else here.parent / "i18n"


def has(lg: str) -> bool:
    """Whether language `lg` has a catalogue."""
    return bool(_CODE.fullmatch(lg)) and (catalogue_dir() / f"{lg}.json").is_file()


def known(lg) -> str | None:
    """`lg` as its catalogue is named, or its main language ("fr-CA" -> "fr"); None without a catalogue."""
    want = str(lg or "").strip().lower().replace("_", "-")
    return next((x for x in (want, want.split("-")[0]) if has(x)), None)


def lang() -> str:
    """Language of the engine's own texts: setting `lang`; one without a catalogue is English, for the texts
    and for what the page announces."""
    return known(settings.get("lang")) or FALLBACK[0]


def locale(lg: str | None = None) -> str:
    """Intl locale of `lg` (default: the current language) for the dates and numbers of the desk: its `lang.locale`, else its code."""
    lg = lg or lang()
    own = str(catalogue(lg).get("lang.locale") or lg)
    return own if re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", own) else "en-GB"


def persona() -> dict:
    """{user}, {assistant}, {USER}, {ASSISTANT} of the texts (settings user_title / assistant_title)."""
    u, a = str(settings.get("user_title") or "Director"), str(settings.get("assistant_title") or "Producer")
    return {"user": u, "assistant": a, "USER": u.upper(), "ASSISTANT": a.upper()}


def catalogue(lg: str) -> dict:
    p = catalogue_dir() / f"{lg}.json"
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return {}
    hit = _cache.get((p, lg))
    if hit is None or hit[0] != mtime:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        hit = _cache[(p, lg)] = (mtime, data if isinstance(data, dict) else {})
    return hit[1]


def strict() -> bool:
    return os.environ.get("MAESTRO_I18N_STRICT", "").strip().lower() in ("1", "true", "yes", "on")


def fill(text: str, args: tuple = (), key: str = "", pers: dict | None = None) -> str:
    """`{n}` -> args[n], `{user}`... -> persona, in one pass (an argument is never re-substituted)."""
    pers = pers if pers is not None else persona()

    def sub(m):
        g = m.group(1)
        if g in pers:
            return pers[g]
        i = int(g)
        if i < len(args):
            return format(args[i])
        if strict():
            raise IndexError(f"i18n: key {key!r} needs argument {i}, {len(args)} given")
        return m.group(0)
    return _PARAM.sub(sub, text)


def with_persona(text: str, pers: dict | None = None) -> str:
    """Only the persona of `text` filled in ({user}, {assistant}, {USER}, {ASSISTANT}); `{n}` left as is."""
    pers = pers if pers is not None else persona()
    return _PARAM.sub(lambda m: pers.get(m.group(1), m.group(0)), text)


def t(key: str, *args) -> str:
    """Text of `key` in the current language (fallback: FALLBACK), `{n}` replaced by args[n], persona filled in."""
    return t_in(lang(), key, *args)


def tp(key: str, *args) -> str:
    """Text of `key` in the Producer's language (PRODUCER_LANG): messages pasted into its session that only it reads.
    Markers inside stay the caller's choice (`marker(name)` = language of `lang`, read in every form)."""
    return t_in(PRODUCER_LANG, key, *args)


def t_in(lg: str, key: str, *args) -> str:
    """Text of `key` in language `lg` (fallback: FALLBACK), `{n}` replaced by args[n], persona filled in."""
    text = next((c[key] for c in map(catalogue, (lg, *FALLBACK)) if key in c), None)
    if text is None:
        if strict():
            raise KeyError(f"i18n: unknown key {key!r}")
        return key
    return fill(text, args, key)


def number(x: float, digits: int, sign: bool = False) -> str:
    """`x` with `digits` decimals, written as in the current language; sign: "+" in front of a positive number."""
    return f"{x:{'+' if sign else ''}.{digits}f}".replace(".", t("lang.decimal"))


def percent(x) -> str:
    """"46 %" / "46%"."""
    return t("ui.pourcent", x)


def usd(x: float) -> str:
    """"1,20 $" / "$1.20"."""
    return t("ui.cout_usd", number(x, 2))


def variants(key: str) -> list[str]:
    """Texts of `key` in every available language (distinct, `{n}` left as is, persona filled in): for code that reads
    back text written earlier, possibly in another language (journald lines kept after a change of `lang`)."""
    out: list[str] = []
    pers = persona()
    for p in sorted(catalogue_dir().glob("*.json")):
        v = catalogue(p.stem).get(key)
        if v is not None:
            v = with_persona(v, pers)
            if v not in out:
                out.append(v)
    return out


# ---------- protocol markers ----------

def marker(name: str, *args, lg: str | None = None) -> str:
    """Form of marker `name` to write, in `lg` (default: the `lang` setting; unknown language -> en)."""
    forms = MARKERS[name]
    return fill(forms.get(lg or lang()) or forms["en"], args, name)


def forms(name: str) -> tuple[str, ...]:
    """Every form of marker `name` (distinct; `{0}` and what follows cut off, persona filled in), for readers."""
    pers = persona()
    out: list[str] = []
    for v in MARKERS[name].values():
        v = with_persona(v, pers).split("{0}")[0]
        if v not in out:
            out.append(v)
    return tuple(out)


def words(name: str) -> tuple[str, ...]:
    """Report-line markers ("FILE:"...) without their colon."""
    return tuple(f[:-1] if f.endswith(":") else f for f in forms(name))


def _ci(s: str) -> str:
    def one(c):
        both = c.upper() + c.lower()
        bare = unicodedata.normalize("NFD", both)[::2] if len(unicodedata.normalize("NFD", both)) == 4 else ""
        return f"[{both}{bare}]"
    return "".join(one(c) if c.isalpha() and c.upper() != c.lower() else re.escape(c) for c in s)


def alt(name: str, word: bool = False) -> str:
    """Regex (Python and JavaScript syntax, no flag needed) matching any form of marker `name`: `(?:A|B)`.
    word=True: report-line markers without their colon (the caller allows bold between the word and the colon)."""
    out, pers = [], persona()
    for lg, v in MARKERS[name].items():
        f = with_persona(v, pers).split("{0}")[0]
        if word and f.endswith(":"):
            f = f[:-1]
        rx = _ci(f) if (name, lg) in _ANY_CASE else re.escape(f)
        if rx not in out:
            out.append(rx)
    return "(?:" + "|".join(out) + ")"


def starts(name: str, text: str) -> str | None:
    """The form of marker `name` that `text` starts with, or None."""
    return next((f for f in forms(name) if text.startswith(f)), None)


def contains(name: str, text: str) -> bool:
    """Whether `text` contains a form of marker `name` (any case)."""
    low = (text or "").lower()
    return any(f.lower() in low for f in forms(name))


def page_markers() -> dict:
    """Markers for the desk (web/static/i18n.js): {name: {"w": form to write (before `{0}`), "end": what follows `{0}`,
    "re": regex source of every form's start}}. `done` is written to a worker: in the worker prompts' language
    (`worker_lang`, else `lang`)."""
    wl = str(settings.get("worker_lang") or lang()).strip().lower()
    out = {}
    for n in MARKERS:
        w, _, end = marker(n, "{0}", lg=wl if n == "done" else None).partition("{0}")
        out[n] = {"w": w, "end": end, "re": alt(n), "rw": alt(n, word=True)}
    return out
