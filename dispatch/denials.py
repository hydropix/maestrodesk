"""Part of core.py (loaded by `_part`, docs/architecture.md#parts-of-corepy); it never imports core.
Permission refusals of a worker, read from its out.json: list (`permission_denials`), flag of the `tasks` row and
lines of `task_result`."""
import json
import os
import re
from pathlib import Path

import guard
import i18n

USAGE_CHUNK = 1024 * 1024  # bytes read at a time from out.json; core.py imports it from here

DENIAL_TARGET_KEYS = ("command", "file_path", "notebook_path", "path", "url", "query", "pattern",
                      "subagent_type", "skill", "description", "prompt")
DENIALS_SHOWN = 5
DENIAL_REASON_MAX = 300
DENIAL_BOILERPLATE = " IMPORTANT: You *may*"  # generic advice Claude Code appends to every refusal
# "Permission to use Bash with command <the whole command> has been denied.": the copied command hides the end
DENIAL_COMMAND = re.compile(r"^(Permission to use \S+) with command .*( has been denied\b)", re.S)
DENIAL_DELETES = re.compile(r"(?<![\w./-])(?:rm|rmdir|unlink|Remove-Item|(?:del|rd|erase)\s+/\w)(?=\s|$)|\s-delete\b", re.I)
_DENIAL_CACHE: dict = {}


def _denial_target(inp) -> str:
    """What the refused call aimed at (command, file, URL, sub-agent…), on one line, 100 characters at most."""
    if not isinstance(inp, dict):
        return ""
    parts = [f"{k}={inp[k]}" if k in ("subagent_type", "skill") else str(inp[k])
             for k in DENIAL_TARGET_KEYS if isinstance(inp.get(k), str) and inp[k].strip()][:2]
    text = " ".join(" · ".join(parts).split())
    return text[:100] + ("…" if len(text) > 100 else "")


def _tool_result_text(block: dict) -> str:
    c = block.get("content")
    if isinstance(c, list):
        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict))
    return c if isinstance(c, str) else ""


def _denial_line(st: dict, raw: bytes) -> None:
    """One line of out.json for permission_denials: a `result` (its denials) or a tool_result in error (its text)."""
    if b'"type":"result"' not in raw and b'"type": "result"' not in raw \
            and b'"is_error":true' not in raw and b'"is_error": true' not in raw:
        return
    try:
        ev = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return
    if not isinstance(ev, dict):
        return
    if ev.get("type") == "result":
        for x in ev.get("permission_denials") or []:
            if isinstance(x, dict):
                st["denials"].setdefault(x.get("tool_use_id") or len(st["denials"]), x)
        return
    content = (ev.get("message") or {}).get("content")
    for b in content if isinstance(content, list) else []:
        if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error"):
            text, copied = DENIAL_COMMAND.subn(r"\1\2", " ".join(_tool_result_text(b).split()))
            text = text.split(DENIAL_BOILERPLATE)[0].strip()
            st["reasons"][b.get("tool_use_id")] = (
                text[:DENIAL_REASON_MAX] + ("…" if len(text) > DENIAL_REASON_MAX else ""), bool(copied))


def _denial_reason(x: dict, reasons: dict) -> str:
    """Reason of one refusal; when Claude Code only copied the command (removed by _denial_line), the length of the
    command and whether it deletes something are added: the only clues left to the Producer."""
    text, copied = reasons.get(x.get("tool_use_id"), ("", False))
    cmd = (x.get("tool_input") or {}).get("command") if isinstance(x.get("tool_input"), dict) else None
    if copied and isinstance(cmd, str):
        text += " " + (i18n.t("core.refus_permission_commande_supprime", len(cmd)) if DENIAL_DELETES.search(cmd)
                       else i18n.t("core.refus_permission_commande", len(cmd)))
    return text


def permission_denials(d: Path) -> list[dict]:
    """Tool calls refused to the worker by Claude Code's permission layer (mode `auto` classifier, `dontAsk`,
    `deny` rules): the `permission_denials` of every `result` of out.json (one per turn, deduplicated by
    tool_use_id), each {tool, target, reason}; reason = text of the refused call's tool_result (what the worker
    was told), before Claude Code's generic advice (DENIAL_BOILERPLATE), DENIAL_REASON_MAX characters at most,
    without the copied command (_denial_reason).
    Only the part appended since the previous call is read (_DENIAL_CACHE, like stream_usage)."""
    out = d / "out.json"
    key = str(out)
    try:
        f = out.open("rb")
    except OSError:
        _DENIAL_CACHE.pop(key, None)
        return []
    with f:
        fs = os.fstat(f.fileno())
        size, ino = fs.st_size, fs.st_ino
        st, pos = None, 0
        c = _DENIAL_CACHE.pop(key, None)
        if c and c[0] == ino and c[1] <= size:
            f.seek(max(0, c[1] - 64))
            if f.read(min(64, c[1])) == c[2]:
                pos, st = c[1], c[3]
        if st is None:
            pos, st = 0, {"denials": {}, "reasons": {}}
        f.seek(pos)
        carry = b""
        while pos < size:
            buf = f.read(min(USAGE_CHUNK, size - pos))
            if not buf:
                break
            parts = (carry + buf).split(b"\n")
            carry = parts.pop()
            for raw in parts:
                _denial_line(st, raw)
            pos += len(buf)
        end = pos - len(carry)  # the unterminated final line is read again next time
        f.seek(max(0, end - 64))
        _DENIAL_CACHE[key] = (ino, end, f.read(min(64, end)), st)
    return [{"tool": x.get("tool_name") or "?", "target": _denial_target(x.get("tool_input")),
             "reason": _denial_reason(x, st["reasons"])} for x in st["denials"].values()]


def denials_flag(d: Path) -> str:
    """Permission refusals for the `tasks` row: count and tools; '' without any."""
    dn = permission_denials(d)
    if not dn:
        return ""
    tools = ", ".join(dict.fromkeys(x["tool"] for x in dn))
    return " [" + i18n.t("core.refus_permission_flag", len(dn), tools) + "]"


def denials_lines(d: Path) -> str:
    """Permission refusals for task_result: tool, target and reason of each (the first DENIALS_SHOWN)."""
    dn = permission_denials(d)
    if not dn:
        return ""
    rows = [f"- {x['tool']}" + (f" ({x['target']})" if x["target"] else "") + (f" — {x['reason']}" if x["reason"] else "")
            for x in dn[:DENIALS_SHOWN]]
    if len(dn) > DENIALS_SHOWN:
        rows.append(i18n.t("core.refus_permission_autres", len(dn) - DENIALS_SHOWN))
    return i18n.t("core.refus_permission_titre", len(dn)) + "\n" + guard.frame("\n".join(rows), "refusals") + "\n"
