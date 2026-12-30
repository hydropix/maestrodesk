#!/usr/bin/env python3
"""Start of the Producer (units/maestro.service.in): docs/install.md#first-start-of-the-producer

  producer_start.py --check        ExecCondition: exit 75 (WAIT) while a first session could only wait on a screen nobody sees
  producer_start.py --run ARGS...  claude --continue ARGS, without --continue when there is nothing to continue

Stdlib only; also loaded by bin/maestro (status, doctor), which runs before anything is installed.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

WAIT = 75  # only this code holds the unit back: a traceback or a broken venv must fail in sight, in ExecStart
NOTHING = "No conversation found to continue"  # Claude Code 2.1, exit 1
TOKENS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")
WHY = {
    "claude": "Claude Code not found: install it (curl -fsSL https://claude.ai/install.sh | bash), then run install.sh again",
    "login": "not logged in to Claude yet: cd ~/maestro && claude   (/login, \"Yes, I trust this folder\", then /exit)",
    "trust": "the folder ~/maestro is not trusted yet: cd ~/maestro && claude   (\"Yes, I trust this folder\", then /exit)",
}


def _json(p: Path):
    """Content of a JSON file; {} when it does not exist, None when it cannot be read."""
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None


def _places(home: Path, env) -> tuple[Path, Path]:
    """(folder of Claude Code, its .claude.json)."""
    own = env.get("CLAUDE_CONFIG_DIR")
    return (Path(own), Path(own) / ".claude.json") if own else (home / ".claude", home / ".claude.json")


def _folders(home: Path) -> set[Path]:
    """~/maestro as written, and as Claude Code may see it when the home folder is a link."""
    return {home / "maestro", (home / "maestro").resolve()}


def has_conversation(home: Path, env=os.environ) -> bool:
    projects = _places(home, env)[0] / "projects"
    return any(any((projects / re.sub(r"[^A-Za-z0-9]", "-", str(d))).glob("*.jsonl")) for d in _folders(home))


def _logged_in(home: Path, env, claude: str) -> bool:
    folder, state = _places(home, env)
    saved = _json(folder / ".credentials.json")
    if any(env.get(k) for k in TOKENS) or saved is None or "claudeAiOauth" in saved or (_json(state) or {}).get("primaryApiKey"):
        return True
    try:  # other ways to log in (cloud providers, apiKeyHelper): Claude Code knows; no clear "no" = yes
        r = subprocess.run([claude, "auth", "status", "--json"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL,
                           env={**env, "HOME": str(home)})
        return json.loads(r.stdout).get("loggedIn") is not False
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        return True


def _trusted(home: Path, env) -> bool:
    state = _json(_places(home, env)[1])
    if state is None:
        return True
    projects = state.get("projects") or {}
    for d in {p for f in _folders(home) for p in (f, *f.parents)}:  # a trusted parent folder is enough
        entry = projects.get(str(d))
        # an entry without the key: written by a Claude Code that stores it elsewhere, do not block on it
        if isinstance(entry, dict) and entry.get("hasTrustDialogAccepted", True):
            return True
    return False


def needs(home: Path, env=os.environ) -> str:
    """What a human has to do before the first session: "claude", "login", "trust" (keys of WHY), or "" when it can start.
    Never blocks an installation that already has a conversation, nor on a doubt."""
    if has_conversation(home, env):
        return ""
    claude = shutil.which("claude", path=env.get("PATH")) or shutil.which("claude", path=str(home / ".local/bin"))
    if not claude:
        return "claude"
    if not _logged_in(home, env, claude):
        return "login"
    return "" if _trusted(home, env) else "trust"


def _nothing_on_screen() -> bool:
    """Is the last line Claude Code left in this tmux pane NOTHING? The last one only: a conversation may quote it."""
    pane = os.environ.get("TMUX_PANE")
    if not pane:
        return False
    r = subprocess.run(["tmux", "capture-pane", "-p", "-t", pane], capture_output=True, text=True)
    lines = [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
    return bool(lines) and lines[-1] == NOTHING


def run(args: list[str]) -> int:
    """--continue is always tried first: a new conversation only starts when it is certain that there is none to lose."""
    code = subprocess.call(["claude", "--continue", *args])
    if code > 0 and (_nothing_on_screen() or not has_conversation(Path.home())):
        print("First conversation of the Producer.", flush=True)
        os.execvp("claude", ["claude", *args])
    return code if code >= 0 else 128 - code


if __name__ == "__main__":
    if sys.argv[1:2] == ["--run"]:
        sys.exit(run(sys.argv[2:]))
    if sys.argv[1:] != ["--check"]:
        sys.exit(__doc__)
    why = needs(Path.home())
    if why:
        print(f"Producer not started: {WHY[why]}, then restart this service")
    sys.exit(WAIT if why else 0)
