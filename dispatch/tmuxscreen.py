"""Reading the Producer's tmux screen: is a Claude Code menu left open (/mcp, /config, /model, permission dialog…)?
While one is open, the Producer receives nothing: a pasted message lands in the menu. Shared by the desk
(web/app.py: banner + "Close the menu" button, sending refused) and maestro-events (no `[event]` pasted)."""
import re

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
RULE = re.compile(r"^\s*─{10,}")  # rules around Claude Code's input area (never drawn while a menu is open)
# Footer of a Claude Code menu or dialog; "esc to interrupt" (turn in progress) is not one
MENU = re.compile(r"\besc to (go back|exit|close|cancel)\b", re.I)
TAIL = 4  # the footer is among the last non-empty lines of the screen


def menu_hint(screen):
    """Footer line of the open menu (str, ≤ 120 characters), or None. `screen` = output of `tmux capture-pane -p`
    (ANSI sequences allowed). A menu's footer is at the bottom of the screen, below the last rule of the input
    area: the same words in the conversation above the input area do not count."""
    lines = [ANSI.sub("", ln).rstrip() for ln in screen.splitlines()]
    filled = [i for i, ln in enumerate(lines) if ln.strip()]
    last_rule = max((i for i, ln in enumerate(lines) if RULE.match(ln)), default=-1)
    for i in reversed(filled[-TAIL:]):
        if i > last_rule and MENU.search(lines[i]):
            return " ".join(lines[i].split())[:120]
    return None
