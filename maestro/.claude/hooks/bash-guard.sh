#!/bin/sh
# PreToolUse (Bash): refuses a command that starts wait-any.sh with a shell `&` (frictions 2026-12-08). Detached by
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
# `&&`, redirections (2>&1, &>, >&2) are not a background `&`
plain = re.sub(r"&&|[0-9]*>&[0-9-]*|&>>?|\|&", " ", cmd)
for m in re.finditer(r"wait-any(\.sh)?\b", plain):
    rest = re.split(r"[;\n|]", plain[m.end():], maxsplit=1)[0]
    if "&" in rest:
        print("REFUSED: wait-any.sh started with `&`. The WHOLE command was cancelled: nothing in it ran, including "
              "what comes before wait-any (registry update, git, edits...). Run those parts again in a separate "
              "command. Detached by the shell, wait-any marks finished tasks \"notified\" without waking you: run "
              "`~/dispatch/wait-any.sh` alone, with the Bash tool's background mode (run_in_background), and only "
              "one at a time.", file=sys.stderr)
        sys.exit(2)
sys.exit(0)
PY
