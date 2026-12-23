#!/usr/bin/env python3
"""Watch on what drives the Producer: its instructions, settings and hooks. docs/guards.md#changes-of-the-producers-instructions

A change that does not come from a deployment or from a normal rendering of the prompt is reported to the user (Web Push
sent by events.py, producer_pass). Everyday writings (memory, registry, handoff) are not watched. Reference: hashes in
~/.dispatch/producer-watch.json, written at the first run, then by accept(): deploy.sh (hook group, rollback),
`maestro engine --install`, `prompts.py producer -o`, or by hand:

  python3 ~/dispatch/producer_watch.py                     what differs from the reference (exit 1 if anything does)
  python3 ~/dispatch/producer_watch.py --accept [FILE...]  take the present state as the reference (all, or these files)

Limit: a program running under the same account can rewrite the reference too. Pure module (stdlib; prompts on demand).
"""
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

SETTLE = 180  # s a change must stay the same before the alert: a deployment copies, then records
# Keys Claude Code or the user change every day: no effect on what the Producer may do nor on what it is told.
# outputStyle only names a style, whose file is watched. enabledPlugins stays watched: a plugin brings hooks, skills and tools.
DAILY_KEYS = ("$schema", "model", "effortLevel", "theme", "verbose", "fastMode", "tui", "editorMode", "alwaysThinkingEnabled",
              "outputStyle", "autoUpdatesChannel", "spinnerTipsEnabled", "feedbackSurveyState")
LANGUAGE = re.compile(r"[\w()-]{1,16}( [\w()-]{1,16})?")  # `language` is copied into the instructions: a name, not a sentence
# What Claude Code loads for a conversation in ~/maestro: this folder, its parents, the account
FILES = ("maestro/CLAUDE.md", "maestro/CLAUDE.local.md", "maestro/.claude/CLAUDE.md", "maestro/.mcp.json",
         "maestro/.claude/settings.json", "maestro/.claude/settings.local.json",
         "CLAUDE.md", "CLAUDE.local.md", ".mcp.json", ".claude/CLAUDE.md", ".claude/settings.json")
FOLDERS = tuple(f"{top}/{d}" for top in ("maestro/.claude", ".claude")
                for d in ("hooks", "agents", "commands", "skills", "rules", "output-styles"))
PROMPT = FILES[0]
IGNORED = (".bak", ".pyc", ".swp", ".tmp", ".log", ".lock", "~")
IGNORED_FOLDERS = {"__pycache__", ".git", "node_modules", ".venv"}
MAX_FILES = 5000  # per sub-folder of FOLDERS (one skill): a link to a huge tree must not hold the watcher
_cut = set()  # sub-folders over MAX_FILES already named on stderr
_hashes = {}  # path -> (stat, hash): a file is read again only when its stat changes


def reference_file() -> Path:
    return Path(os.environ.get("DISPATCH_HOME", Path.home() / ".dispatch")) / "producer-watch.json"


def _hash(p: Path) -> str | None:
    """Hash of a file, of its meaningful keys for a settings file; None if it does not exist."""
    try:
        st = p.stat()
        stamp = (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        if (known := _hashes.get(str(p))) and known[0] == stamp:
            return known[1]
        data = p.read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as e:
        return f"unreadable:{e.errno}"
    if p.name.startswith("settings") and p.suffix == ".json":
        try:
            d = json.loads(data.decode("utf-8"))
            data = json.dumps({k: v for k, v in d.items() if not _daily(k, v)}, sort_keys=True).encode()
        except (ValueError, AttributeError):
            pass
    res = hashlib.sha256(data).hexdigest()
    if time.time() - max(st.st_mtime, st.st_ctime) > 5:  # just written: the clock of the disk may miss a second change
        _hashes[str(p)] = (stamp, res)
    return res


def _daily(key: str, value) -> bool:
    return key in DAILY_KEYS or (key == "language" and isinstance(value, str) and bool(LANGUAGE.fullmatch(value)))


def _walk(root: Path) -> list[Path]:
    """Files under root, links followed (a skill is often a link to its repository). Each sub-folder of root (one skill)
    is walked on its own, MAX_FILES at most: a huge one never hides the next ones, and what is left out is said."""
    _, dirs, names = next(os.walk(root), ("", [], []))
    res = [Path(root, n) for n in sorted(names)]
    for d in sorted(d for d in dirs if d not in IGNORED_FOLDERS):
        res += _tree(Path(root, d), {os.path.realpath(root)})
    return [p for p in res if not _ignored(p.name) and os.path.isfile(p)]  # isfile: False without the rights to look


def _tree(root: Path, seen: set) -> list[Path]:
    """The first MAX_FILES files under root, each real folder once."""
    res = []
    for top, dirs, names in os.walk(root, followlinks=True):
        real = os.path.realpath(top)
        if real in seen:
            dirs[:] = []
            continue
        seen.add(real)
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_FOLDERS)
        res += [Path(top, n) for n in sorted(names) if not _ignored(n)]
        if len(res) > MAX_FILES:
            if root not in _cut:
                _cut.add(root)
                print(f"producer_watch: {root}: more than {MAX_FILES} files, only the first ones are watched "
                      "(docs/guards.md)", file=sys.stderr, flush=True)
            break
    return res[:MAX_FILES]


def _ignored(name: str) -> bool:
    return name.endswith(IGNORED) or ".bak-" in name


def snapshot() -> dict:
    """{path under the home: hash} of the watched files that exist."""
    home = Path.home()
    paths = [home / f for f in FILES]
    for d in FOLDERS:
        paths += _walk(home / d)
    res = {p.relative_to(home).as_posix(): _hash(p) for p in paths}
    return {k: v for k, v in res.items() if v}


def reference() -> dict | None:
    try:
        d = json.loads(reference_file().read_text(encoding="utf-8"))
        return d["files"] if isinstance(d["files"], dict) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write(files: dict) -> None:
    p = reference_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}")
    tmp.write_text(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "files": files}, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def accept(paths=None) -> None:
    """The present state of these files (all without `paths`) becomes the reference. With `paths` and no reference yet,
    nothing: the first run of the watch takes everything."""
    cur, ref = snapshot(), reference()
    if paths is None:
        return _write(cur)
    if ref is None:
        return None
    home, new = Path.home(), dict(ref)
    for p in paths:
        try:
            k = Path(os.path.abspath(p)).relative_to(home).as_posix()
        except ValueError:
            continue
        if k in cur:
            new[k] = cur[k]
        else:
            new.pop(k, None)
    if new != ref:
        _write(new)
    return None


def rendered() -> bool:
    """Is the installed prompt the one the engine and the instance render now?"""
    try:
        import prompts
        return (Path.home() / PROMPT).read_text(encoding="utf-8") == prompts.producer()
    except Exception:  # noqa: BLE001  (template missing, unknown variable: not a normal rendering)
        return False


def differences() -> dict:
    """{path: present hash or ""} of what differs from the reference; a prompt just rendered is accepted."""
    ref, cur = reference() or {}, snapshot()
    diff = {k: cur.get(k, "") for k in sorted({*ref, *cur}) if ref.get(k) != cur.get(k)}
    if PROMPT in diff and rendered():
        accept([Path.home() / PROMPT])
        diff.pop(PROMPT)
    return diff


def due(mem: dict, now: float) -> dict:
    """What to report now, {path: hash}; {} most of the time. mem = memory of the caller, kept between runs:
    known (a reference existed), seen (difference and since when), told (already reported)."""
    if reference() is None:
        lost = mem.get("known")
        accept()
        mem["known"] = True
        if not lost:
            return {}
        mem["lost"] = True  # reported until delivered
    mem["known"] = True
    diff = differences()
    if mem.get("lost"):
        diff[reference_file().name] = "lost"
    seen = mem.get("seen") or {}
    if seen.get("diff") != diff:
        seen = mem["seen"] = {"diff": diff, "since": now}
    mem["told"] = {k: v for k, v in (mem.get("told") or {}).items() if diff.get(k) == v}
    if now - seen["since"] < SETTLE:
        return {}
    return {k: v for k, v in diff.items() if mem["told"].get(k) != v}


def told(mem: dict, items: dict) -> None:
    """The report was delivered: silent until these files change again."""
    mem.setdefault("told", {}).update(items)
    if reference_file().name in items:
        mem.pop("lost", None)
        mem["told"].pop(reference_file().name, None)


def main(argv: list[str]) -> int:
    if argv[:1] == ["--accept"]:
        accept(argv[1:] or None)
        return 0
    if argv:
        print(__doc__, file=sys.stderr)
        return 2
    if reference() is None:
        print("no reference yet (written by maestro-events at its next run)")
        return 0
    diff = differences()
    for k, v in diff.items():
        print(f"{'changed' if v else 'removed'}: ~/{k}")
    return 1 if diff else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
