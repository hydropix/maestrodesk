"""Paths of the FICHIER: / FILE: lines of a report: one rule for the desk (web/files.py, which files it serves) and for
dispatch (core.task_result: relative paths completed, lines the desk cannot serve reported to the Producer).
docs/tasks.md#delivered-files"""
import re

import i18n

MAX_SIZE = 500 * 1024 * 1024  # largest file the desk copies from a PC and serves
MAX_FILES = 20  # files of a report the desk lists (FICHIER: lines first, then cited screenshots / PDFs)
MAX_LEN = 400

# "FICHIER: C:\...\x.pdf" / "FILE: ..." (i18n.MARKERS: FICHIER in any case, FILE in capitals), possibly as a
# bullet, in bold or between backticks
DECLARED = re.compile(r"^[ \t>*•-]*\**" + i18n.alt("file", word=True) + r"\**[ \t]*:\**[ \t]*(.+?)[ \t]*$", re.M)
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


def declared(text):
    """Raw paths of the FILE: / FICHIER: lines of text, in order: [(match, raw)]."""
    return [(m, m.group(1)) for m in DECLARED.finditer(text or "")]


def rewrite(text, mapping):
    """text where the path of each FILE: line found in mapping (raw path -> new path) is replaced."""
    if not mapping:
        return text

    def sub(m):
        raw = m.group(1)
        if raw not in mapping:
            return m.group(0)
        a, b = m.start(1) - m.start(0), m.end(1) - m.start(0)
        return m.group(0)[:a] + mapping[raw] + m.group(0)[b:]
    return DECLARED.sub(sub, text or "")
