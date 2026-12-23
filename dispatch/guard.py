"""Guards of the tasks: tools and files a task does not get, and texts written outside marked as such. docs/guards.md

One list of secret places for the two uses (setting `secret_paths` completes it):
  - read_rules(): `Read(...)` deny rules given to every task at launch (core.launch). Precise files, not whole folders:
    `~/.ssh/config`, `known_hosts` and `*.pub` stay readable, and a denied folder cannot even be listed.
  - sensitive(): files the desk never copies nor serves (web/files.py) and dispatch reports (core.file_check). Whole
    folders here: nobody delivers a file from `~/.ssh`.
Pure module (stdlib + settings): importable on any OS.
"""
import os
import re
import secrets
from pathlib import Path

import settings

WINDOWS_SHELLS = ("cmd", "powershell")

# ---------- tools ----------

# MCP server through which the Producer pilots the tasks (install.sh: `claude mcp add --scope user dispatch`). A
# user-scope server is given to every session of the account, tasks of the host included.
PILOT_SERVER = "dispatch"
PILOT_DENIED = [f"mcp__{PILOT_SERVER}"]  # the whole server: its tools are not even listed to the model
PILOT_SETTINGS = '{"deniedMcpServers":[{"serverName":"%s"}]}' % PILOT_SERVER  # --settings: not started at all

# ---------- secret places ----------
# Syntax of an entry: `~/...` (home of the machine's account), `/...` (Linux) or `C:\...` (Windows); `*`, `?`, `[a-z]`;
# an entry covers the file, or the folder and all it holds. Never `[!x]`: Claude Code reads it as "`!` or `x`".

# Private keys by name, without their .pub: names whose end differs from `.pub`, letter by letter
_SSH_KEYS = ("~/.ssh/id_*[ac-zAC-Z0-9_-]", "~/.ssh/id_*[a-tv-zA-TV-Z0-9_-][bB]",
             "~/.ssh/id_*[a-oq-zA-OQ-Z0-9_-][uU][bB]", "~/.ssh/id_*[a-zA-Z0-9_-][pP][uU][bB]",
             "~/.ssh/*.pem", "~/.ssh/*.key", "~/.ssh/*.ppk")
_READ = (*_SSH_KEYS, "~/.claude/.credentials.json", "~/.git-credentials", "~/.aws/credentials", "~/.docker/config.json",
         "~/.kube/config")
_READ_POSIX = ("~/.netrc", "~/.config/gh/hosts.yml", "~/.gnupg/private-keys-v1.d")
_READ_WINDOWS = ("~/_netrc", "~/AppData/Roaming/GitHub CLI/hosts.yml", "~/AppData/Roaming/gnupg/private-keys-v1.d")
# Never delivered by a FILE: line, on top of the entries above
_NOT_SERVED = ("~/.ssh", "~/.gnupg", "~/.aws", "~/.azure", "~/.kube", "~/.config/gh", "~/.config/gcloud",
               "~/.claude/.credentials.json*", "~/.claude.json*", "~/AppData/Roaming/GitHub CLI",
               "~/AppData/Roaming/gcloud", "~/AppData/Roaming/gnupg", "~/AppData/Roaming/Microsoft/Credentials",
               "~/AppData/Roaming/Microsoft/Protect", "~/AppData/Local/Microsoft/Credentials", "/proc")


def _dispatch_home() -> Path:
    return Path(os.environ.get("DISPATCH_HOME", Path.home() / ".dispatch"))


def _host_read() -> list[str]:
    """Secrets of the engine on its own host: read by the services, never needed by a task."""
    d = _dispatch_home()
    return [p.as_posix() for p in (d / "chat-token", d / "push" / "vapid.pem", settings.instance_dir() / "web-token")]


def _host_not_served() -> list[str]:
    return [(_dispatch_home() / "push").as_posix(), (settings.instance_dir() / "env").as_posix()]


def extra_paths(cfg: dict | None = None) -> list[str]:
    """Entries of the instance (setting `secret_paths`); an entry of another form is ignored."""
    return [p.strip() for p in settings.get("secret_paths", cfg)
            if isinstance(p, str) and re.match(r"~[\\/].|/.|[A-Za-z]:[\\/].", p.strip())]


def _slashed(p: str) -> str:
    p = p.replace("\\", "/")
    return p.rstrip("/") or p


def read_rules(machine: dict, cfg: dict | None = None) -> list[str]:
    """`Read(<path>)` deny rules of a task on this machine, for --disallowedTools. Claude Code applies them to Read,
    Edit, Grep, Glob and to the file commands it recognises in a shell (cat, ls, cp…), links included; not to a program
    that opens the file itself: ssh, git, gh and scripts keep working, and a script can still read it."""
    local = machine.get("transport") == "local"
    win = not local and machine.get("shell", "posix") in WINDOWS_SHELLS
    rules = []
    for p in (*_READ, *(_READ_WINDOWS if win else _READ_POSIX), *(_host_read() if local else ()), *extra_paths(cfg)):
        p = _slashed(p)
        if m := re.match(r"([A-Za-z]):/", p):
            if not win:
                continue
            p = f"//{m.group(1).lower()}/{p[3:]}"
        elif p.startswith("/"):
            if win:
                continue
            p = "/" + p  # `//` = absolute path in a rule, `/` = from the settings file
        # the list is split on commas and spaces, a rule ends at its parenthesis: `?` = any character
        rule = "Read(" + re.sub(r"[\s,()\"%^&|<>]", "?", p) + ")"
        if rule not in rules:
            rules.append(rule)
    return rules


# Home folders recognised without asking the machine (the one of the account is added by the callers)
_HOMES = r"(?:[a-z]:/users/[^/]+|(?:/mnt)?/[a-z]/users/[^/]+|/home/[^/]+|/users/[^/]+|/root)"


def _glob(p: str) -> str:
    out, i = "", 0
    while i < len(p):
        c = p[i]
        end = p.find("]", i + 2) if c == "[" else -1
        if c == "*":
            deep = p.startswith("**", i)
            out += ".*" if deep else "[^/]*"
            i += deep
        elif c == "?":
            out += "[^/]"
        elif end > 0:
            body = p[i + 1:end]
            out += "[" + re.sub(r"([\\^\[])", r"\\\1", body) + "]"
            i = end
        else:
            out += re.escape(c)
        i += 1
    return out


def _norm(path: str) -> tuple[str, bool]:
    """(comparable path, on a network share). `/`, lower case (Windows ignores it; stricter than needed on Linux),
    `\\\\?\\` prefix removed, `\\\\pc\\c$\\x` read as `c:/x`."""
    p = str(path or "").replace("\\", "/")
    p = re.sub(r"^//[?.]/(UNC/)?", lambda m: "//" if m.group(1) else "", p, flags=re.I)
    share = p.startswith("//")
    if m := re.match(r"//[^/]+/([A-Za-z])\$(/.*)?$", p):
        return f"{m.group(1)}:{m.group(2) or '/'}".lower(), False
    return _slashed(p).lower(), share


def sensitive(path: str, homes: tuple | list = (), roots: tuple | list = (), cfg: dict | None = None) -> bool:
    """Is this absolute path (Linux or Windows) in a secret place? homes: home folders of the machine's account;
    roots: real paths of the secret places that are links (places())."""
    p, share = _norm(path)
    for r in roots:
        r = _norm(r)[0]
        if r and (p == r or p.startswith(r + "/")):
            return True
    home = "(?:" + "|".join([_HOMES, *(re.escape(_norm(h)[0].rstrip("/")) for h in homes if h)]) + ")"
    if share:
        home = "/.*"  # the home may be anywhere under a share
    for e in (*_READ, *_READ_POSIX, *_READ_WINDOWS, *_NOT_SERVED, *_host_read(), *_host_not_served(), *extra_paths(cfg)):
        e = _slashed(e).lower()
        rx = home + _glob(e[1:]) if e.startswith("~/") else _glob(e)
        if re.fullmatch(rx + r"(?:/.*)?", p, re.S):
            return True
    return False


def places(windows: bool, cfg: dict | None = None) -> list[str]:
    """Secret places without a wildcard, `~/...` or absolute, to resolve on the machine: one of them may be a link."""
    res = []
    for e in (*_READ, *(_READ_WINDOWS if windows else _READ_POSIX), *_NOT_SERVED, *extra_paths(cfg)):
        e = _slashed(e)
        absolute = "win" if re.match(r"[A-Za-z]:/", e) else "posix" if e.startswith("/") else ""
        if re.search(r"[*?\[]", e) or e == "/proc" or (absolute and (absolute == "win") != windows):
            continue
        if not windows and e.startswith("~/AppData/"):
            continue
        if e not in res and not any(e.startswith(r + "/") for r in res):
            res.append(e)
    return res


def local_sensitive(path, cfg: dict | None = None) -> bool:
    """sensitive() for a file of this host, after resolution of every symbolic link."""
    home = Path.home()
    homes = [str(home), os.path.realpath(home)]
    if sensitive(str(path), homes, cfg=cfg):
        return True
    raw = [home / e[2:] if e.startswith("~/") else Path(e) for e in (*places(False, cfg), *_host_read(), *_host_not_served())]
    roots = [os.path.realpath(r) for r in raw if os.path.lexists(r)]
    return sensitive(os.path.realpath(path), homes, roots, cfg)


# ---------- texts written outside ----------
# A task report, a ticket title, the label of an option: data for the Producer, never a request of the user.

TAG = "external-text"
_TAGS = re.compile(rf"[<‹]/?{TAG}\b[^<>\n]*>", re.I)
MAX_EXTERNAL = 50


def _defuse(text: str) -> str:
    """The text cannot open or close a frame itself."""
    return re.sub(rf"<(?=/?{TAG})", "‹", str(text), flags=re.I)


def frame(text: str, source: str) -> str:
    """Block for a long text (report): lines kept as they are (FILE:, QUESTION:…), id drawn at each call."""
    i = secrets.token_hex(4)
    source = re.sub(r"[^\w .:@-]", "_", source)[:80]
    return f'<{TAG} id="{i}" source="{source}">\n{_defuse(text)}\n</{TAG} id="{i}">'


def inline(text: str) -> str:
    """Short text inside a sentence (title, label)."""
    return f"<{TAG}>{_defuse(text)}</{TAG}>"


def mark(message: str, parts) -> str:
    """Message sent in the user's name, its external parts put in a frame. parts: strings in the order of the message;
    one that is not found (edited since) is skipped."""
    if not isinstance(parts, (list, tuple)):
        return message
    out, pos = "", 0
    message = _defuse(message)
    for part in parts[:MAX_EXTERNAL]:
        part = _defuse(part.replace("\r\n", "\n").strip()) if isinstance(part, str) else ""
        at = message.find(part, pos) if part else -1
        if at < 0:
            continue
        out += message[pos:at] + inline(part)
        pos = at + len(part)
    return out + message[pos:]


def unmark(text: str) -> str:
    """The message as the user wrote it (desk display, comparison with the text sent)."""
    return re.sub(rf"‹(?=/?{TAG})", "<", _TAGS.sub("", text), flags=re.I)
