"""Part of core.py (loaded by `_part`, docs/architecture.md#parts-of-corepy); it never imports core.
Launch and stop of a worker: the WRAPPER that runs around each `claude -p` and its waiting times, start on the host
(systemd --user unit) or over ssh, identity of a launcher, stop on the host and on the worker's machine."""
import os
import signal
import subprocess
import time
from pathlib import Path

import i18n
from remote_cmd import STOP_TIMEOUT, TASK_MARK, parse_stop, remote_command, stop_command, stop_marks
from task_store import load_config


# No work that outlives the turn: `claude -p` 2.1.337 keeps going after its `result` as long as background
# tasks (Bash/PowerShell run_in_background, Monitor, background sub-agents) are running, and emits one
# `result` per turn. Technical block (checked on 2026-12-06 on 2.1.337: run_in_background parameter
# and Monitor tool absent): environment variable + denied tools; the instruction only doubles it.
WORKER_ENV = {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}
BG_TOOLS = ["Monitor", "ScheduleWakeup", "CronCreate", "CronDelete", "RemoteTrigger"]
# Tools a worker task may never use: they wait for a human "yes" that `claude -p` cannot give (the task would
# block). PublishPlugin: publishing a plugin is done by the Director in an interactive session.
TASK_DENIED = [*BG_TOOLS, "PublishPlugin"]


def _proc_stat(pid) -> tuple[str, str] | None:
    """(state letter, identity "<boot id>:<start tick>") of a process; None if unknown (no such process, no /proc)."""
    try:
        rest = Path(f"/proc/{int(pid)}/stat").read_text(errors="replace").rpartition(")")[2].split()
        return rest[0], Path("/proc/sys/kernel/random/boot_id").read_text().strip() + ":" + rest[19]
    except (OSError, ValueError, IndexError):
        return None


def launcher_id(pid) -> dict:
    """{"pid", "pid_start"} for meta.json: a number alone may belong to another process later (reboot, reuse)."""
    st = _proc_stat(pid) if pid else None
    return {"pid": pid or None, **({"pid_start": st[1]} if st else {})}


def _on_host(meta: dict) -> bool:
    """The worker runs on the host itself: nothing of it can go on elsewhere."""
    machine = load_config()["machines"].get(meta.get("machine") or "") or {}
    return bool(meta.get("unit") or meta.get("local_fallback") or machine.get("transport") == "local")


# ---------- launching ----------

GRACE = 8  # s left to the worker to finish after its `result`
BG_WAIT = 1800  # max s of waiting for a `result` left with background tasks (claude -p resumes by itself)
PENDING_WAIT = 180  # max s of waiting, after a `result`, for an injected message sent but not yet read by claude
NOISE_WAIT = 30  # max s of waiting, after a `result`, for a stream that keeps writing events that are not a turn
# Detached wrapper: writes `exit` even if this server restarts in the meantime. End = a `result` with no new turn
# after it (`assistant`, `user`, `system/init`: same rule as scan_stream) and no background task running, still
# true after GRACE s. Any other event after the `result` (`ui_status`, `commands_changed`, unknown) never cancels the
# end: it only restarts the grace period, NOISE_WAIT s at most. A `result` followed by another turn
# (background tasks, resume with pending notifications, injected message) closes nothing. Background tasks running:
# wait up to BG_WAIT s, then cut (`bg_timeout`). Local unit (UNIT_STOPS_ALL): no `leftover`,
# systemd stops the rest. `ended` prints "<line of the last result> <background tasks>", nothing if there is no
# `result` or if a turn followed it; its awk program is copied in wait-any.sh (tests check that they are identical).
# Two input modes (docs/tasks.md#injecting-a-message-into-a-running-task):
# - `inbox.jsonl` present (tasks, since 2026-12-09): claude reads in `--input-format stream-json` the lines of
#   the mailbox, sent as they come by `feed` (1st line = prompt; following = injected messages,
#   appended by slip() under the `inbox.lock` lock). claude only stops at the end of its input: at the detected
#   end, if every line was read (`"isReplay":true` in out.json, --replay-user-messages), the wrapper sets
#   `inbox.closed` under the lock → `feed` stops → claude exits; otherwise it waits for the next turn (PENDING_WAIT
#   at most). Read times: one `date +%s` line per line read in `inbox.read`. `inbox.closed` is
#   always set before `exit`: a message injected after goes to `after.jsonl` (relaunched as a follow_up).
# - otherwise (meetings, new ticket, earlier tasks): prompt.txt on standard input, as before.
WRAPPER = r"""
S=; [ -f "$T/inbox.jsonl" ] && S=1
ended() {
  grep -q '"type":"result"' "$T/out.json" 2>/dev/null || return 0
  LC_ALL=C awk '
  function id(s) { return match(s, /"task_id":"[^"]*"/) ? substr(s, RSTART + 11, RLENGTH - 12) : "" }
  /"type":"result"/ && /"duration_api_ms"/ { end = NR; next }
  { head = substr($0, 1, 400); type = match(head, /"type":"[a-z_]*"/) ? substr(head, RSTART + 8, RLENGTH - 9) : "" }
  type == "assistant" || type == "user" { end = 0; next }
  type != "system" { next }
  head ~ /"subtype":"init"/ { end = 0; next }
  head ~ /"subtype":"background_tasks_changed"/ {
    for (k in bg) delete bg[k]
    for (s = $0; (k = id(s)) != ""; s = substr(s, RSTART + RLENGTH)) bg[k] = 1
    next
  }
  head ~ /"subtype":"task_started"/ && /"is_backgrounded":true/ { bg[id($0)] = 1; next }
  head ~ /"subtype":"task_(notification|updated)"/ && /"status":"(completed|stopped|failed|killed|cancelled|error)"/ { delete bg[id($0)] }
  END { n = 0; for (k in bg) n++; if (end) print end, n }' "$T/out.json"
}
sent() { wc -l < "$T/inbox.jsonl"; }
reads() { r=$(grep -c '"isReplay":true' "$T/out.json" 2>/dev/null); echo "${r:-0}"; }
feed() {
  n=0
  while [ ! -e "$T/inbox.closed" ]; do
    t=$(sent)
    if [ "$t" -gt "$n" ]; then sed -n "$((n + 1)),${t}p" "$T/inbox.jsonl" || exit 0; n=$t; fi
    sleep 1
  done
}
rn=0
track() {
  [ -n "$S" ] || return 0
  r=$(reads)
  while [ "$rn" -lt "$r" ]; do date +%s >> "$T/inbox.read"; rn=$((rn + 1)); done
}
close_in() { ( flock -w 20 9 || exit 1; [ "$(sent)" -le "$(reads)" ] || exit 1; : > "$T/inbox.closed" ) 9>> "$T/inbox.lock"; }
closed() { [ -z "$S" ] || ( flock -w 20 9; : > "$T/inbox.closed" ) 9>> "$T/inbox.lock"; }
# in one move: a reader that sees `exit` never finds it empty (= failed task)
end_with() { echo "$1" > "$T/exit.tmp" && mv -f "$T/exit.tmp" "$T/exit"; }
cut() {
  track; closed
  [ -n "$UNIT_STOPS_ALL" ] || : > "$T/leftover"
  kill $p 2>/dev/null
  wait $p
  if grep '"type":"result"' "$T/out.json" | tail -n 1 | grep -q '"is_error":true'; then x=1; else x=0; fi
  end_with $x
  exit 0
}
if [ -n "$S" ]; then
  feed | "$@" > "$T/out.json" 2> "$T/err.log" &
else
  "$@" < "$T/prompt.txt" > "$T/out.json" 2> "$T/err.log" &
fi
p=$!
bgw=0
pw=0
nw=0
prev=
while kill -0 $p 2>/dev/null; do
  track
  e=$(ended)
  [ "$e" = "$prev" ] || nw=0
  prev=$e
  case $e in
  '') ;;
  *' 0')
    size=$(wc -c < "$T/out.json")
    i=0
    while [ $i -lt "$GRACE" ] && kill -0 $p 2>/dev/null; do sleep 1; i=$((i + 1)); done
    nw=$((nw + GRACE))
    if kill -0 $p 2>/dev/null && { [ "$(wc -c < "$T/out.json")" = "$size" ] || [ $nw -ge "$NOISE_WAIT" ]; } &&
      [ "$(ended)" = "$e" ]; then
      [ -n "$S" ] || cut
      track
      if close_in || [ $pw -ge "$PENDING_WAIT" ]; then
        closed
        i=0
        while [ $i -lt $((GRACE + 5)) ] && kill -0 $p 2>/dev/null; do sleep 1; i=$((i + 1)); done
        # a turn or a background task started in the meantime: let it finish
        kill -0 $p 2>/dev/null && [ "$(ended)" = "$e" ] && cut
      else
        pw=$((pw + GRACE))
      fi
    fi
    continue ;;
  *)
    bgw=$((bgw + 2))
    if [ $bgw -ge "$BG_WAIT" ]; then : > "$T/bg_timeout"; cut; fi ;;
  esac
  pw=0
  sleep 2
done
# before `wait`, which waits for the whole pipeline: `feed` only stops on inbox.closed
track; closed
wait $p
c=$?
# 255 = ssh itself, before the final result (docs/tasks.md#connection-lost). Once started, the worker may go on alone
# on the PC; nothing received: only if ssh says that it could not connect (not a refused key)
if [ $c = 255 ] && [ -z "$UNIT_STOPS_ALL" ]; then
  case $(ended) in
  *' 0') ;;
  *)
    if [ -s "$T/out.json" ]; then : > "$T/leftover"; : > "$T/ssh_lost"
    elif grep -qiE 'timed out|not responding|no route|unreachable|connection (refused|reset|closed)|could not resolve|broken pipe' "$T/err.log"; then
      : > "$T/ssh_lost"
    fi ;;
  esac
fi
end_with $c
"""

# ---------- local tasks (the host itself) ----------

LOCAL_PATH = f"{Path.home()}/.local/bin:/usr/local/bin:/usr/bin:/bin"


# The wrapper outlives its parent: with an inherited pipe (maestro-events reads the output of the process that
# launches), the parent's parent would wait for the end of the task.
NO_STDIO = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}


def user_bus_env() -> dict:
    """Environment to reach the systemd --user manager (absent from system services)."""
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return {**os.environ, "XDG_RUNTIME_DIR": run,
            "DBUS_SESSION_BUS_ADDRESS": os.environ.get("DBUS_SESSION_BUS_ADDRESS") or f"unix:path={run}/bus"}


def clean_env(extra: dict) -> dict:
    """Environment of a local claude launched without systemd: without the variables of the parent
    Claude Code session (CLAUDECODE…: claude refuses to start inside another session)."""
    return {**{k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}, "PATH": LOCAL_PATH, **extra}


def wrapper_env(d: Path) -> dict:
    """Variables the WRAPPER reads: every launch passes them all from here. The script has no default of its own, the
    constants above are the only source (read at each call)."""
    return {"T": str(d), "GRACE": str(GRACE), "BG_WAIT": str(BG_WAIT), "PENDING_WAIT": str(PENDING_WAIT),
            "NOISE_WAIT": str(NOISE_WAIT)}


def launch_local(d: Path, task_id: str, cmd: list[str], cwd: str, wenv: dict | None = None) -> dict:
    """Wrapper in a transient systemd --user unit: outlives dispatch and the desk, escapes
    the caps of maestro.service (2 cores, 2 GB) and the read-only mode of maestro-web; stop =
    the whole control group. Fallback without a --user manager (lingering absent): detached sh."""
    unit = f"maestro-task-{task_id}.service"
    env = {**wrapper_env(d), "PATH": LOCAL_PATH, "UNIT_STOPS_ALL": "1",
           **(WORKER_ENV if wenv is None else wenv)}
    run = ["systemd-run", "--user", "--quiet", "--collect", "--expand-environment=no", f"--unit={unit}",
           i18n.t("core.description_maestro_tache", task_id), f"--working-directory={cwd}",
           "-p", "Nice=10", "-p", "TimeoutStopSec=15", *(f"--setenv={k}={v}" for k, v in env.items()),
           "sh", "-c", WRAPPER, "sh", *cmd]
    try:
        r = subprocess.run(run, capture_output=True, text=True, timeout=30, env=user_bus_env())
        reason = r.stderr.strip()[-300:] or f"code {r.returncode}"
    except (OSError, subprocess.TimeoutExpired) as e:
        r, reason = None, str(e)[:300]
    if r is not None and r.returncode == 0:
        q = subprocess.run(["systemctl", "--user", "show", "-p", "MainPID", "--value", unit],
                           capture_output=True, text=True, timeout=10, env=user_bus_env())
        return {**launcher_id(int(q.stdout.strip() or 0)), "unit": unit}
    env.pop("UNIT_STOPS_ALL")
    proc = subprocess.Popen(["sh", "-c", WRAPPER, "sh", *cmd], cwd=cwd, start_new_session=True,
                            env=clean_env(env), **NO_STDIO)
    return {**launcher_id(proc.pid), "local_fallback": reason}


# ssh gives up after 7 to 8 min without an answer (docs/tasks.md#connection-lost): a cut of 5 min must pass, and after it
# TCP may wait up to 2 min more before it sends again. 10 answers (about 5 min) lost cuts of 4 min in the tests.
SSH_ALIVE = ["-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=15"]


def launch_remote(d: Path, task_id: str, machine: dict, path: str, args: list[str], wenv: dict | None = None) -> dict:
    """Wrapper in a detached sh on the host, around the `ssh` that runs claude on the worker's machine. args = arguments
    of claude, path = its folder there. wenv = environment of claude: WORKER_ENV by default (turn of a meeting), a task
    adds the model of its sub-agents."""
    remote = remote_command(machine, path, args, {TASK_MARK: task_id, **(WORKER_ENV if wenv is None else wenv)})  # mark: stop_remote
    cmd = ["ssh", "-o", "BatchMode=yes", *SSH_ALIVE, machine["host"], remote]
    proc = subprocess.Popen(["sh", "-c", WRAPPER, "sh", *cmd], cwd=d, start_new_session=True,
                            env={**os.environ, **wrapper_env(d)}, **NO_STDIO)
    return launcher_id(proc.pid)


def stop_worker(meta: dict) -> bool:
    """Stops a task's worker (systemd --user unit, otherwise the wrapper's group).
    True if something was still running."""
    if meta.get("unit"):
        env, unit = user_bus_env(), meta["unit"]
        try:
            if subprocess.run(["systemctl", "--user", "is-active", "--quiet", unit], env=env, timeout=10).returncode:
                return False
            subprocess.run(["systemctl", "--user", "stop", unit], env=env, capture_output=True, timeout=30)
            return True
        except (OSError, subprocess.TimeoutExpired):
            return False
    if not meta.get("pid"):  # killpg(0) would target our own group
        return False
    st = _proc_stat(meta["pid"])
    if st and meta.get("pid_start") and st[1] != meta["pid_start"]:  # number reused: someone else's process
        return False
    try:
        os.killpg(meta["pid"], signal.SIGTERM)
        return True
    except (ProcessLookupError, PermissionError):
        return False


# ---------- stop on the remote machine (cancel_task, meeting_stop): script and marks in remote_cmd.py ----------

def remote_stop(machine: dict, marks: list[str]) -> dict:
    """Stops the marked processes and their descendants on the remote machine, then verifies.
    {"found", "left", "names", "left_names"}; {"error": …} if the stop could be neither done nor verified."""
    remote, stdin = stop_command(machine, marks)
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", machine["host"], remote],
                           input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=STOP_TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"error": i18n.t("core.pas_de_reponse_en_s", STOP_TIMEOUT)}
    except OSError as e:
        return {"error": str(e)[:300]}
    res = parse_stop(r.stdout)
    if res is None:
        err = [l for l in r.stderr.splitlines() if l.strip() and not l.startswith(("#< CLIXML", "<Objs"))]
        return {"error": (err or [f"ssh : code {r.returncode}"])[-1][:300]}
    return res


def stop_remote(d: Path, meta: dict) -> tuple[bool, str]:
    """After stop_worker: stops the worker on its machine and verifies it → (verified, text); result in
    meta["remote_stop"] (to be written by the caller). Not verified or processes remaining → `leftover` file
    (the resume will ask the worker to stop the processes of its session first)."""
    name = meta.get("machine") or ""
    machine = load_config()["machines"].get(name)
    if _on_host(meta):
        return True, ""  # host: the systemd unit (or the wrapper's group) takes everything with it
    if not machine:
        res = {"error": i18n.t("core.machine_absente_du_registre", name)}
    else:
        try:
            res = remote_stop(machine, stop_marks(meta["task_id"], meta.get("session_id")))
        except ValueError as e:
            res = {"error": str(e)}
    meta["remote_stop"] = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), **res}
    if res.get("error"):
        (d / "leftover").touch()
        return False, (i18n.t("core.arret_non_verifie_sur_la_connexion", name, res['error']))
    if res["left"]:
        (d / "leftover").touch()
        return False, (i18n.t("core.processus_tournent_encore_sur_malgre_l", res['left'], name, ', '.join(res['left_names'])))
    if res["found"]:
        return True, (i18n.t("core.processus_arretes_sur_verifie_plus_rien", res['found'], name, ', '.join(res['names'])))
    return True, i18n.t("core.verifie_sur_plus_aucun_processus_de", name)
