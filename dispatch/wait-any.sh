#!/bin/sh
# Blocks until at least one dispatch task finishes, then prints which ones.
# Maestro launches it in the background: it is woken when the script exits.
# Finished = `exit` present, or (without inbox.jsonl) `result` as the last useful line of out.json for 15 s, with no
# background task (task launched by an old wrapper still connected: dispatch closes it on the next tasks / task_result).
D="${DISPATCH_HOME:-$HOME/.dispatch}/tasks"
INTERVAL="${1:-20}"
# One at a time (several steal each other's notifications): lock held while this process lives (flock, released by
# the kernel at its end, never stale). Already held: say who holds it and exit, which wakes the Producer.
LOCK="${DISPATCH_HOME:-$HOME/.dispatch}/wait-any.lock"
if command -v flock >/dev/null 2>&1 && mkdir -p "${LOCK%/*}" && exec 9>>"$LOCK"; then
  if ! flock -n 9; then
    other=$(cat "$LOCK.pid" 2>/dev/null)
    echo "wait-any already running (pid ${other:-?}): it will wake you when a task ends; do not start another." \
      "If it was started with '&' (it would never wake you), stop it (kill ${other:-<pid>}) and start one again in the background."
    exit 0
  fi
  echo $$ > "$LOCK.pid"
fi
finished() {
  [ -f "$1/exit" ] && return 0
  # Box mode (injected messages): claude waits for its input, only the wrapper (or settle) closes by writing `exit`
  [ -f "$1/inbox.jsonl" ] && return 1
  # `result` as the last useful line (`ui_*` lines ignored), with no background task running: otherwise claude -p goes on
  tail -n 40 "$1/out.json" 2>/dev/null | grep -v '"subtype":"ui_' | tail -n 1 | grep '"type":"result"' | grep -q '"duration_api_ms"' &&
    ! grep '"subtype":"background_tasks_changed"' "$1/out.json" | tail -n 1 | grep -qv '"tasks":\[\]' &&
    [ $(( $(date +%s) - $(stat -c %Y "$1/out.json") )) -ge 15 ]
}
while :; do
  done_now=""
  running=0
  for t in "$D"/*/; do
    [ -f "$t/meta.json" ] || continue
    if finished "$t"; then
      if [ ! -f "$t/notified" ]; then
        touch "$t/notified"
        done_now="$done_now $(basename "$t")"
      fi
    else
      running=$((running + 1))
    fi
  done
  if [ -n "$done_now" ]; then
    echo "Tasks finished:$done_now (still running: $running)"
    exit 0
  fi
  if [ "$running" -eq 0 ]; then
    echo "No task running."
    exit 0
  fi
  sleep "$INTERVAL"
done
