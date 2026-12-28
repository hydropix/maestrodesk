"""Paths of the FICHIER: / FILE: lines of a report: one rule for the desk (web/files.py, which files it serves) and for
dispatch (core.task_result: relative paths completed, lines the desk cannot serve reported to the Producer).
docs/tasks.md#delivered-files"""
import re
from typing import NamedTuple

import i18n

MAX_SIZE = 500 * 1024 * 1024  # largest file the desk copies from a PC and serves
MAX_FILES = 20  # files of a report the desk lists (FICHIER: lines first, then cited screenshots / PDFs)
MAX_LEN = 400

# "FICHIER: C:\...\x.pdf" / "FILE: ..." (i18n.MARKERS: FICHIER in any case, FILE in capitals), possibly as a
# bullet, in bold or between backticks
DECLARED = re.compile(r"^[ \t>*•-]*\**" + i18n.alt("file", word=True) + r"\**[ \t]*:\**[ \t]*(.+?)[ \t]*$", re.M)
# Lines of a decision card (docs/decision-card.md): "FILE A: <path> | <view>", "FILE board ABC: <path>", "FILE before: <path>",
# "FILE after: <path>"; FILE / FICHIER in capitals only
CAPITALS = "(?:" + "|".join(map(re.escape, i18n.words("file"))) + ")"
TAGGED = re.compile(r"^[ \t>*•-]*\**" + CAPITALS + r"[ \t]+(?:(?P<option>[A-H])"
                    r"|(?P<board>" + i18n.alt("board", word=True) + r")(?:[ \t]+(?P<letters>[A-H](?:[ \t,/+-]*[A-H])*))?"
                    r"|(?P<before>" + i18n.alt("before", word=True) + r")|(?P<after>" + i18n.alt("after", word=True) + r"))"
                    r"\**[ \t]*:\**[ \t]*(?P<path>[^|\n]*[^|\s])[ \t\r]*(?:\|[ \t]*(?P<caption>[^\n]*?)[ \t\r]*)?$", re.M)
# "FILE: <path> | <caption>" (capitals only): the path stops at the bar, which no path may contain
CAPTIONED = re.compile(r"^[ \t>*•-]*\**" + CAPITALS + r"\**[ \t]*:\**[ \t]*(?P<path>[^|\n]*[^|\s])[ \t]*\|[ \t]*(?P<caption>[^\n]*?)[ \t\r]*$", re.M)
FENCE = re.compile(r"^[ \t]*(?:```|~~~)", re.M)
# size suffix "(23,7 Mo)" / "(1.2 GB)" written after the path of a FILE: line (not part of a real file name)
SIZE_SUFFIX = re.compile(r"\s+\(\s*\d+(?:[.,]\d+)?\s*(?:[KMGT]i?[oB]|[oB])\s*\)\s*$", re.I)
BAD_CHARS = re.compile(r"[\x00-\x1f\"*?<>|\[\]‘’‚‛`]")
WIN_ABS = re.compile(r"[A-Za-z]:[\\/].*")
# not expanded by anyone: %USERPROFILE%\x, ~/x, $HOME/x, ${VAR}, $env:VAR
VARIABLE = re.compile(r"^(?:~|%[\w()]+%|\$(?:env:)?\{?\w+)")
WINDOWS_SHELLS = ("cmd", "powershell")


def strip(raw):
    """Path written on a FILE: line without its quotes, backticks, size suffix and final punctuation."""
    p = str(raw or "").strip().strip("`'\"").strip()
    p = SIZE_SUFFIX.sub("", p).strip().strip("`'\"").strip()
    return re.sub(r"[.,;)]+$", "", p)


def clean_path(raw):
    """Normalized absolute path, or None if it is not acceptable."""
    p = strip(raw)
    if not p or len(p) > MAX_LEN or BAD_CHARS.search(p):
        return None
    if WIN_ABS.fullmatch(p):
        p = p.replace("/", "\\")
        parts = p.split("\\")
        if any(part in ("", ".", "..") for part in parts[1:]) or ":" in p[2:]:
            return None
        return p
    if p.startswith("/") and not p.startswith("//"):
        if "\\" in p or any(part in (".", "..") for part in p.split("/")[1:]):
            return None
        return p
    return None


def check(raw, base=None, shell=None):
    """Path of a FILE: line -> (path, why, joined).
    path: normalized absolute path or None; joined: True when a relative path was completed from base (folder of the
    task's project on its PC, the worker's working directory); why: None, or the reason the desk cannot serve it:
    "invalid" (forbidden characters, "..", too long, UNC, drive without a slash), "variable" (%VAR%, ~, $HOME not
    expanded), "relative" (relative path and no project folder), "os" (Windows path for a Linux machine or the
    reverse: path kept, the desk refuses it when copying). shell = shell of the machine (posix | cmd | powershell)."""
    p = strip(raw)
    if not p or len(p) > MAX_LEN or BAD_CHARS.search(p):
        return None, "invalid", False
    win = (shell or "posix") in WINDOWS_SHELLS
    if WIN_ABS.fullmatch(p) or p.startswith("/"):
        c = clean_path(p)
        if c is None:
            return None, "invalid", False
        if shell and win != bool(WIN_ABS.fullmatch(c)):
            return c, "os", False
        return c, None, False
    if VARIABLE.match(p):
        return None, "variable", False
    if p.startswith("\\") or re.match(r"[A-Za-z]:", p):
        return None, "invalid", False
    if not base:
        return None, "relative", False
    b = str(base).rstrip("\\/")
    rel = re.sub(r"^(?:\.[\\/])+", "", p)
    joined = (b.replace("/", "\\") + "\\" + rel.replace("/", "\\")) if win else (b + "/" + rel.replace("\\", "/"))
    c = clean_path(joined)
    if c is None:
        return None, "invalid", False
    return c, None, True


class Line(NamedTuple):
    raw: str      # path as written, without the caption
    start: int    # its place in the text
    end: int
    role: str     # "file" | "option" | "board" | "before" | "after"
    letters: str  # option: its letter; board: its letters in the order drawn
    caption: str
    new: bool     # form of a decision card: listed after the plain lines (indexes of the older reports unchanged)


def lines(text):
    """Every FILE: / FICHIER: line of text, plain ones and those of a decision card, in the order of the text. A tagged line
    in a code block is an example, not a file."""
    text, res = text or "", {}
    marks = [m.start() for m in FENCE.finditer(text)]
    for m in DECLARED.finditer(text):
        res[m.start()] = Line(m.group(1), m.start(1), m.end(1), "file", "", "", False)
    for m in CAPTIONED.finditer(text):
        res[m.start()] = Line(m["path"], m.start("path"), m.end("path"), "file", "", _caption(m), True)
    for m in TAGGED.finditer(text):
        if sum(p <= m.start() for p in marks) % 2:
            continue
        role = next(r for r in ("option", "board", "before", "after") if m[r])
        letters = m["option"] or re.sub(r"[^A-H]", "", m["letters"] or "")
        res[m.start()] = Line(m["path"], m.start("path"), m.end("path"), role, letters, _caption(m), True)
    return [res[k] for k in sorted(res)]


def _caption(m):
    return (m["caption"] or "").strip().strip("`*").strip()[:200]


def declared(text):
    """lines(text) in the order the desk lists them: plain lines, then those of a decision card."""
    return sorted(lines(text), key=lambda x: x.new)


def rewrite(text, mapping):
    """text where the path of each FILE: line found in mapping (raw path -> new path) is replaced."""
    if not mapping:
        return text
    for x in reversed(lines(text)):
        if x.raw in mapping:
            text = text[:x.start] + mapping[x.raw] + text[x.end:]
    return text
