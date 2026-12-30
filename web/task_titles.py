"""Title of a task as the desk shows it, read from its prompt. web/app.py imports every name of this file again."""
import json
import re

import server as dispatch
import i18n

TASK_SPLIT = re.compile(r"(?:Tâche :|Task:)\n")  # separates the task instruction in prompt.txt (TASK_LABEL, in both languages)

# ---------- title of a task ----------
# Maestro opens each prompt with "# <short title>". Otherwise: title of the parent task (follow-up),
# or quote "..." from the Director, or first sentence describing the work (preambles ignored).
TITLE_MAX = 60
QUOTE = re.compile(r"«\s*(.+?)\s*»", re.S)
PREAMBLE = re.compile(
    r"^(d'autres|une autre|plusieurs autres?) (tâches?|sessions?)\b"
    r"|^(lecture seule|ne (touche|pousse|merge|déploie|fais|modifie|lance)|fais tout ton travail|crée ton propre worktree"
    r"|travaille (dans|en)|personne ne regarde|tu es lancé)\b"
    r"|^git |^\(rappel"
    r"|^(merci|bon travail|parfait|très bien|bravo|super|ok|d'accord)\b[\s.!,]*$"
    r"|^(contexte|à faire|contraintes?|consignes?)\b"
    r"|^tâche\s*:?$", re.I)
def _persona_alt(words):
    """Regex alternation of persona words, first letter in either case ("Director" -> [Dd]irector)."""
    return "|".join(f"[{w[0].upper()}{w[0].lower()}]{re.escape(w[1:])}" for w in dict.fromkeys(words) if w)


USER_TITLE = dispatch.settings.get("user_title")  # persona (settings user_title, user_aliases)
USER_ALIASES = [a for a in dispatch.settings.get("user_aliases") if isinstance(a, str) and a]
_TITLE_ALT = _persona_alt([USER_TITLE])
_NAMES_ALT = _persona_alt(USER_ALIASES)
# "Demande du Director :", "Sujet, demandé par le Director :" (aliases: old tasks)
USER_LABEL = re.compile(r"^[^:«]{0,40}\b(?:" + _persona_alt([USER_TITLE, *USER_ALIASES]) + r")\b[^:«]{0,25}:\s+")
# "le Director demande : « ... »", "The Director asks: « ... »" (alias without article)
USER_QUOTE = re.compile(r"\b(?:" + (_NAMES_ALT + "|" if _NAMES_ALT else "") + r"[Ll]e (?:" + _TITLE_ALT + r")|[Tt]he (?:" + _TITLE_ALT + r"))\b"
                        r"[^«.:]{0,45}:\s*«\s*(.{15,}?)\s*»", re.S)
TITLES = {}  # id -> title (the prompt of a task does not change)


def _clean(s):
    s = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", s)
    s = s.replace("**", "").replace("`", "").replace("’", "'")
    return " ".join(s.split()).strip()


def _shorten(s):
    s = s.strip(" .:;,")
    s = s[:1].upper() + s[1:]
    if len(s) <= TITLE_MAX:
        return s
    cut = s[:TITLE_MAX - 1]
    i = cut.rfind(" ")
    return (cut[:i] if i >= 40 else cut).rstrip(" ,;:—-") + "…"


def _sentences(text):
    """Sentences that may describe the work (preambles, context, code and subheadings discarded)."""
    for line in text.splitlines():
        if re.match(r"\s*#{1,6}\s", line):
            continue
        line = _clean(line)
        if not line or line[0] in "{[$~<" or re.match(r"(?:contexte|context)\b", line, re.I):  # context: paragraph skipped
            continue
        quotes = []  # quotes are not split into sentences
        masked = QUOTE.sub(lambda m: quotes.append(m.group(1)) or f"\x00{len(quotes) - 1}\x00", line)
        for sent in re.split(r"(?<=[.!?])\s+", masked):
            sent = re.sub(r"\x00(\d+)\x00", lambda m: f"« {quotes[int(m.group(1))]} »", sent).strip()
            if len(sent) >= 8 and not PREAMBLE.search(sent) and not sent.endswith(":"):
                yield sent


def guess_title(text):
    """Readable title taken from the prompt, without an LLM: Director's quote, otherwise "Demande du Director : ...",
    otherwise first sentence describing the work."""
    sents = list(_sentences(text))
    for s in sents:
        m = USER_QUOTE.search(s)
        if m:
            return _shorten(m.group(1))
    for s in sents:
        if USER_LABEL.match(s):
            return _shorten(re.sub(r"^«\s*([^«»]+?)\s*»$", r"\1", USER_LABEL.sub("", s).rstrip(" .")))
    if sents:
        q = next((q for q in QUOTE.findall(sents[0]) if len(q) >= 15), None)
        return _shorten(q or sents[0])
    return ""


def task_title(d, meta):
    tid = meta.get("task_id", d.name)
    if tid not in TITLES:
        try:
            text = TASK_SPLIT.split((d / "prompt.txt").read_text(encoding="utf-8", errors="replace"), 1)[-1]
        except OSError:
            text = meta.get("prompt_preview", "")
        first = next((l.strip() for l in text.splitlines() if l.strip()), "")
        first = next((first.removesuffix(s) for s in (DIRECT_SUFFIX, *OLD_DIRECT_SUFFIXES) if first.endswith(s)), first)  # direct message: same title as the task, flagged separately
        title = _shorten(_clean(first[2:])) if first.startswith("# ") else ""
        parent = meta.get("parent")
        if not title and parent and re.fullmatch(r"[\w-]{1,64}", parent):
            try:
                pd = dispatch.task_dir(parent)
                title = task_title(pd, dispatch.read_meta(pd))
            except (ValueError, OSError, json.JSONDecodeError):
                pass
        TITLES[tid] = title or guess_title(text) or meta.get("project", tid)
    return TITLES[tid]


DIRECT_SUFFIX = i18n.marker("direct")  # "(message direct du Director)" / "(direct message from the Director)"
OLD_DIRECT_SUFFIXES = (*(s for s in i18n.forms("direct") if s != DIRECT_SUFFIX),  # autre langue
                       *(f" (message direct {'de' if a[:1].isupper() else 'du'} {a})"  # tasks from before 2026-12-08
                         for a in USER_ALIASES))
