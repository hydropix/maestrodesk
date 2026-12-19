#!/bin/sh
# PreToolUse (Bash): refuses a command that starts wait-any.sh with a shell `&` (frictions 2026-12-08), or under
# timeout / nohup / setsid (2026-12-18); quoted text and echo / printf arguments do not count. Detached by
# the shell, it marks finished tasks "notified" without ever waking the Producer; the only right way is the Bash
# tool's own background mode (run_in_background). Refusal = exit code 2: Claude Code cancels the call and sends the
# message (stderr) to the Producer. Anything else, or unreadable input: allowed (exit 0).
IN=$(cat)
HOOK_INPUT="$IN" exec python3 - <<'PY'
import json, os, re, sys

try:
    hook = json.loads(os.environ.get("HOOK_INPUT") or "{}")
except json.JSONDecodeError:
    sys.exit(0)
cmd = str((hook.get("tool_input") or {}).get("command") or "")
CANCELLED = ("The WHOLE command was cancelled: nothing in it ran, including what comes before wait-any (registry "
             "update, git, edits...). Run those parts again in a separate command. ")
RIGHT_WAY = ("run `~/dispatch/wait-any.sh` alone, with the Bash tool's background mode (run_in_background), "
             "without a time limit, and only one at a time.")


def unquote(text):
    """Quoted text is a value, not a command (frictions 2026-12-18: `echo "wait-any.sh &"` was refused): masked, except
    the argument of a shell's `-c` (`sh -c "..."`, `bash -lc '...'`), which the shell runs."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n:
            out.append(text[i:i + 2])
            i += 2
            continue
        if c not in "'\"":
            out.append(c)
            i += 1
            continue
        j = i + 1
        while j < n and text[j] != c:
            j += 2 if c == '"' and text[j] == "\\" else 1
        inner = text[i + 1:j]
        before = "".join(out).split()
        run = bool(before) and re.fullmatch(r"-[a-z]*c", before[-1]) is not None and any(
            re.fullmatch(r"(?:.*/)?(?:sh|bash|zsh|dash|ksh)", w) for w in before[-4:-1])  # not `grep -c '...'`
        out.append(" " + (inner if run else "_") + " ")
        i = j + 1
    return "".join(out)


text = unquote(cmd)
# arguments of echo / printf are printed, not run (up to the next separator)
text = re.sub(r"(^|[;&|\n(]|&&|\|\|)(\s*)(echo|printf)\b[^;&|\n)]*", r"\1\2\3", text)
# `&&`, `||`, redirections (2>&1, &>, >&2) are not a background `&` (plain); `&&` / `||` still end a command for the
# wrapper check (bounds: `timeout 5 ls && wait-any.sh` is fine). Same length, so the same offsets.
OPS = r"&&|\|\||[0-9]*>&[0-9-]*|&>>?|\|&"
plain = re.sub(OPS, lambda x: x.group() if x.group() == "||" else " " * len(x.group()), text)
bounds = re.sub(OPS, lambda x: ";" * len(x.group()) if x.group() in ("&&", "||") else " " * len(x.group()), text)
for m in re.finditer(r"wait-any(\.sh)?\b", plain):
    rest = re.split(r"[;\n|]", plain[m.end():], maxsplit=1)[0]
    if "&" in rest:
        print("REFUSED: wait-any.sh started with `&`. " + CANCELLED + "Detached by the shell, wait-any marks finished "
              "tasks \"notified\" without waking you: " + RIGHT_WAY, file=sys.stderr)
        sys.exit(2)
    head = re.split(r"[;\n|&(]", bounds[:m.start()])[-1]
    wrap = re.search(r"(?:^|\s|/)(timeout|nohup|setsid|disown)\b", head)
    if wrap:
        print(f"REFUSED: wait-any.sh started under `{wrap.group(1)}`. " + CANCELLED + "Under timeout it is killed "
              "(exit 124) before any task ends and the wake-up is lost; nohup / setsid detach it like `&`: "
              + RIGHT_WAY, file=sys.stderr)
        sys.exit(2)
sys.exit(0)
PY
