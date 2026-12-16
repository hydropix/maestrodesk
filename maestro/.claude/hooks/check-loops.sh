#!/bin/sh
# PostToolUse (Edit|Write|MultiEdit): after each change of the registry ~/maestro/open-loops.json (or of
# ~/.dispatch/files/dictee-corrections.json), checks that it is still readable. PostToolUse (Bash): same check of the
# registry when the command names open-loops.json (a python json.dump bypassed Edit/Write: frictions 2026-12-15). Invalid → exit code 2: Claude Code sends
# the message (stderr) to the Producer, who must fix it right away.
# An unreadable registry empties "Pending", stops the reminders, blocks maestro-events and the SessionStart hook.
IN=$(cat)
HOOK_INPUT="$IN" exec python3 - <<'PY'
import json, os, sys
from pathlib import Path

try:
    hook = json.loads(os.environ.get("HOOK_INPUT") or "{}")
except json.JSONDecodeError:
    sys.exit(0)
path = str(((hook.get("tool_input") or {}).get("file_path")) or "")
if hook.get("tool_name") == "Bash":
    if "open-loops.json" not in str((hook.get("tool_input") or {}).get("command") or ""):
        sys.exit(0)
    path = os.environ.get("MAESTRO_OPEN_LOOPS") or os.path.expanduser("~/maestro/open-loops.json")
    if not os.path.exists(path):
        sys.exit(0)
name = Path(path).name
if name not in ("open-loops.json", "dictee-corrections.json"):
    sys.exit(0)

STATUS = ("open", "todo", "done", "dropped", "dormant")


def fail(msg):
    print(f"WARNING: {path} is now INVALID — {msg}. Fix it immediately (Read then Edit): as long as it is "
          "unreadable, the desk (\"Pending\"), the reminders, maestro-events and the start hook see "
          "nothing.", file=sys.stderr)
    sys.exit(2)


try:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
except OSError as e:
    fail(f"unreadable ({e.strerror or e})")
except ValueError as e:
    fail(f"invalid JSON ({e})")
if name == "dictee-corrections.json":
    if not isinstance(data, dict) or not isinstance(data.get("corrections"), list):
        fail("an object with a \"corrections\" list is required")
    sys.exit(0)
if not isinstance(data, dict) or not isinstance(data.get("items"), list):
    fail("an object with an \"items\" list is required")
seen = set()
for n, it in enumerate(data["items"]):
    if not isinstance(it, dict):
        fail(f"item no. {n + 1}: not an object")
    iid = it.get("id")
    if not isinstance(iid, str) or not iid.strip():
        fail(f"item no. {n + 1}: \"id\" missing")
    if iid in seen:
        fail(f"id \"{iid}\" duplicated")
    seen.add(iid)
    if it.get("status") not in STATUS:
        fail(f"item \"{iid}\": status \"{it.get('status')}\" (expected: {', '.join(STATUS)})")
PY
