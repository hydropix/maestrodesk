"""Reading the Producer's tmux screen: is a Claude Code menu left open (/mcp, /config, /model, permission dialog…)?
What is typed in the input area (input_text)?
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


# Escape sequences of `capture-pane -e`: SGR (group 1 = its codes), other CSI, OSC (hyperlinks)
ESC = re.compile(r"\x1b\[([0-9;:]*)m|\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


def undimmed(line):
    """Visible text outside greyed passages (SGR 2). The "2" of a colour (38;2;r;g;b) is not a greyed passage:
    Claude Code colours a typed /command this way."""
    out, dim, pos = [], False, 0
    for m in ESC.finditer(line):
        if not dim:
            out.append(line[pos:m.start()])
        pos = m.end()
        if m.group(1) is None:
            continue
        codes, i = m.group(1).split(";"), 0
        while i < len(codes):
            c = codes[i]
            if c in ("38", "48", "58"):  # extended colour: ;5;n or ;2;r;g;b
                i += {"5": 3, "2": 5}.get(codes[i + 1] if i + 1 < len(codes) else "", 1)
                continue
            if c in ("", "0", "22"):
                dim = False
            elif c == "2":
                dim = True
            i += 1
    if not dim:
        out.append(line[pos:])
    return "".join(out)


def input_text(screen):
    """Text typed in Claude Code's input area ("" = empty; its greyed suggestion does not count), or None when no
    input area is recognised (menu, dialog, start-up): never read None as "empty". `screen` = `capture-pane -e -p`.
    A long paste is shown as a placeholder: `[Pasted text #1 +12 lines]`."""
    lines = screen.splitlines()
    rules = [i for i, ln in enumerate(lines) if RULE.match(ESC.sub("", ln))]
    if len(rules) < 2:
        return None
    area = lines[rules[-2] + 1:rules[-1]]
    text = "\n".join(undimmed(ln).replace("❯", "").replace("\xa0", " ").strip() for ln in area).strip()
    return text if text or any("❯" in ln for ln in area) else None
