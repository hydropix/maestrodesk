"""Part of core.py (loaded by `_part`, docs/architecture.md#parts-of-corepy); it never imports core.
State of a task, read from its folder: end of the stream, end that is not one, dead launcher, closing of a task without
`exit`; launch lock shared by the processes, tasks of a session."""
import fcntl
import json
import os
import re
import subprocess
import time
from pathlib import Path

import i18n
from reports import question_of
from runner import BG_WAIT, GRACE, _on_host, _proc_stat, stop_worker, user_bus_env
from stream_out import read_output
from task_store import TASKS, read_meta, start_key, write_meta


BG_DONE = {"completed", "stopped", "failed", "killed", "cancelled", "error"}
# After a `result`, these events = a new turn has started (the `result` was not the last one)
NEW_TURN = ('"type":"assistant"', '"type":"user"', '"subtype":"init"')
# Report that announces a follow-up instead of delivering it: a first-person promise in the last paragraph only
# (frictions 2026-12-17). Impersonal states are not promises: "the hook will check", "still running", "encore en
# cours", "une fois les tests terminés" appear in finished reports (what remains, what others do). Not "in the
# background": reports often say "no background process".
CONTINUES = re.compile(
    r"\b(I['’]?ll|I will|I'm going to|I am going to|let me) (now )?(continue|resume|report|get back|come back|"
    r"check back|follow up|keep (you )?posted|wait|check)\b|\b(I'm|I am) (still )?waiting for\b|\bkeep you posted\b|"
    r"\b(je|j['’]) ?(continuerai|reprendrai|reviens|reviendrai|attends|poursuivrai|relancerai|vérifierai|"
    r"vais (continuer|reprendre|revenir|attendre|poursuivre|relancer|vérifier|surveiller))\b", re.I)


# Lines the worker brief puts at the end of every report (prompts/worker/*.md): not the end of the text itself
TRAILER = re.compile(r"\s*(Subagents|Sous-agents|(FILE|FICHIER)(\s+([A-H]|(board|planche)[\sA-H,/+-]*|before|after|avant|apr[eè]s))?|RESUME|REPRISE)\s*:", re.I)


def last_paragraph(text: str) -> str:
    """Last non-empty paragraph (blocks separated by a blank line), trailer lines (`Subagents:`, `FILE:`…) left
    out, its last 300 characters."""
    lines = (text or "").splitlines()
    while lines and (not lines[-1].strip() or TRAILER.match(lines[-1])):
        lines.pop()
    paras = [p.strip() for p in re.split(r"\n\s*\n", "\n".join(lines)) if p.strip()]
    return paras[-1][-300:] if paras else ""


def scan_stream(d: Path) -> dict:
    """Reads the whole stream-json stream: last `result`, number of `result`s, turn started after the last
    (`after`), background tasks running at the time of the last `result` (`bg`: id → description) and at the end of
    the stream (`bg_now`). Any other event after a `result` (`commands_changed`, `ui_…`, unknown) changes nothing."""
    info = {"result": None, "results": 0, "after": False, "bg": {}, "bg_now": {}}
    bg = {}
    try:
        f = (d / "out.json").open("rb")
    except OSError:
        return info
    with f:
        for raw in f:
            line = raw.decode("utf-8", errors="replace")
            key = line[:400].replace(" ", "")  # type at the head, except for `result` (at the end of the line)
            is_result = '"type":"result"' in line or '"type": "result"' in line
            if is_result or '"type":"system"' in key:
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(ev, dict):
                    continue
                if ev.get("type") == "result":
                    info.update(result=ev, after=False, bg=dict(bg))
                    info["results"] += 1
                    continue
                sub = ev.get("subtype")
                if sub == "background_tasks_changed":
                    bg = {t.get("task_id"): t.get("description", "") for t in ev.get("tasks") or []}
                elif sub == "task_started" and ev.get("is_backgrounded"):
                    bg[ev.get("task_id")] = ev.get("description", "")
                elif sub in ("task_notification", "task_updated"):
                    status = ev.get("status") or (ev.get("patch") or {}).get("status")
                    if status in BG_DONE:
                        bg.pop(ev.get("task_id"), None)
                elif sub == "init" and info["result"] is not None:
                    info["after"] = True
            elif info["result"] is not None and any(k in key for k in NEW_TURN):
                info["after"] = True
    info["bg_now"] = bg
    return info


def interruption_cause(info: dict) -> str:
    """Reason why the last `result` is not a real end of task; "" if it is one."""
    out = info.get("result")
    if out is None:
        return ""
    if info.get("after"):
        return i18n.t("core.coupee_en_plein_travail_un_nouveau")
    if info.get("bg"):
        names = ", ".join(i18n.t("core.entre_guillemets", v) if v else k for k, v in list(info["bg"].items())[:3])
        return i18n.t("core.tour_termine_avec_tache_s_de", len(info['bg']), names)
    text = (out.get("result") or "").strip()
    if out.get("num_turns") == 0:
        return i18n.t("core.reprise_sans_aucun_tour_0_tour")
    if not text:
        return i18n.t("core.compte_rendu_vide")
    tail = last_paragraph(text)
    if not question_of(text) and (m := CONTINUES.search(tail)):
        return i18n.t("core.le_compte_rendu_annonce_une_suite", tail[max(0, m.start() - 60):m.end() + 40].strip())
    return ""


def interruption_of(d: Path) -> str:
    """interruption_cause of the stream, cached in verdict.json (key: size + mtime of out.json)."""
    out = d / "out.json"
    try:
        st = out.stat()
    except OSError:
        return ""
    stamp = [st.st_size, st.st_mtime_ns]
    vf = d / "verdict.json"
    try:
        v = json.loads(vf.read_text(encoding="utf-8"))
        if v.get("stamp") == stamp:
            return v.get("cause", "")
    except (OSError, ValueError):
        pass
    cause = interruption_cause(scan_stream(d))
    try:
        vf.write_text(json.dumps({"stamp": stamp, "cause": cause}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return cause


def quota_of(event: dict) -> dict | None:
    """Quota of the Claude account from a rate_limit_event event of the stream-json stream."""
    w = (event.get("rate_limit_info") or {}).get("unifiedWindows") or {}
    res = {k: {"used": w[k].get("utilization"), "resets": w[k].get("resetsAt")}
           for k in ("five_hour", "seven_day") if isinstance(w.get(k), dict)}
    return res or None


def _alive(pid, start: str | None = None) -> bool:
    """The process runs: not a zombie (a killed launcher whose parent has not reaped it still answers to kill 0) and,
    when its identity was recorded (`pid_start`), still the same process."""
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except PermissionError:
        pass
    except (ProcessLookupError, ValueError, OverflowError):
        return False
    st = _proc_stat(pid)
    return not st or (st[0] not in "ZX" and (not start or st[1] == start))


def _launcher_alive(meta: dict) -> bool | None:
    """The task's launcher (WRAPPER) runs; None = unknown (no pid recorded, no answer from systemd)."""
    if meta.get("pid"):
        return _alive(meta["pid"], meta.get("pid_start"))
    if not meta.get("unit"):
        return None
    try:
        r = subprocess.run(["systemctl", "--user", "show", "-p", "ActiveState", "--value", meta["unit"]],
                           capture_output=True, text=True, timeout=10, env=user_bus_env())
    except (OSError, subprocess.TimeoutExpired):
        return None
    st = r.stdout.strip()
    return None if r.returncode or not st else st not in ("inactive", "failed")


LOST_GRACE = 60  # s between a launcher first seen dead and the failure (a stop in progress writes `exit` itself)


def launcher_lost(d: Path, meta: dict) -> bool:
    """Task without a final `result` whose launcher is dead (host or service restarted): nothing will ever write
    `exit`. Failed after LOST_GRACE s without a sign of life (docs/tasks.md#lost-launcher). True if closed. No SSH
    here (state_of is polled): a worker left on a PC is said by `leftover`, never stopped."""
    gone = d / "launcher_gone"  # its mtime = first seen dead; not in meta.json, which other processes rewrite
    try:
        if _launcher_alive(meta) is not False:
            gone.unlink(missing_ok=True)
            return False
        if not gone.exists():
            gone.touch()
            return False
        out = d / "out.json"
        if time.time() - max(gone.stat().st_mtime, out.stat().st_mtime if out.exists() else 0) < LOST_GRACE:
            return False
        fresh, on_host = read_meta(d), _on_host(meta)
        if (d / "exit").exists():
            return True
        if fresh.get("cancelled") or fresh.get("pid") != meta.get("pid"):
            return False
        stop_worker(fresh)  # what is left of its group on the host (feed, ssh)
        fresh["launcher_lost"] = {"at": round(time.time())}
        write_meta(d, fresh)
        if not on_host:
            (d / "leftover").touch()  # the resume asks the worker to stop the processes of its session first
        if (d / "inbox.jsonl").exists():
            (d / "inbox.closed").touch()
        with (d / "exit").open("x") as f:  # last: wait-any.sh and slip_pass act as soon as it is there
            f.write("255")
    except FileExistsError:
        return True
    except (OSError, ValueError):  # file being written, read-only folder: next reading
        return False
    return True


def settle(d: Path, meta: dict) -> bool:
    """Task without `exit` whose out.json already carries the final `result`: close it. Wrapper safety net
    (tasks launched before it, wrapper killed): acts GRACE + 5 s after the result. The SSH connection
    still open = processes left on the PC (test server…) → leftover, without killing them."""
    out = read_output(d)
    if out is None:
        return launcher_lost(d, meta)
    if (d / "inbox.jsonl").exists() and _alive(meta.get("pid"), meta.get("pid_start")):
        return False  # box mode: claude waits for its input; the living wrapper closes (injected messages read)
    info = scan_stream(d)
    if info["after"]:  # a new turn has started: the `result` was intermediate
        return launcher_lost(d, meta)
    if (info["bg"] or info["bg_now"]) and time.time() - (d / "out.json").stat().st_mtime < BG_WAIT:
        return False  # claude -p resumes by itself when its background tasks finish
    if not meta.get("result_seen") or meta["result_seen"] < (d / "out.json").stat().st_mtime - 1:
        meta["result_seen"] = (d / "out.json").stat().st_mtime  # ≈ time of the result (last line)
        write_meta(d, meta)
    if time.time() - meta["result_seen"] < GRACE + 5:
        return False
    if stop_worker(meta) and not meta.get("unit"):  # wrapper + ssh: closes the connection
        (d / "leftover").touch()  # local unit: its processes are stopped with it
        time.sleep(0.3)
    if not (d / "exit").exists():
        (d / "exit").write_text("1" if out.get("is_error") else "0")
    return True


def state_of(d: Path) -> str:
    """running | done | needs_input | interrupted | failed | cancelled.
    Blocked task (ATTENTE:): stays `running` here; blocked_of says it separately (displayed `blocked`).
    interrupted = apparent end that is not one (interruption_of): never `done`."""
    meta = read_meta(d)
    if meta.get("cancelled"):
        return "cancelled"
    if meta.get("queued") and not (d / "exit").exists():
        return "queued"  # quota queue (docs/quota.md): not launched yet
    if not (d / "exit").exists() and not settle(d, meta):
        return "running"
    out = read_output(d)
    code = (d / "exit").read_text().strip()
    if code != "0" or out is None or out.get("is_error"):
        return "failed"
    if interruption_of(d):
        return "interrupted"
    if question_of(out.get("result")):
        return "needs_input"
    return "done"


# ---------- one launch at a time (docs/tasks.md#simultaneous-launches-and-cancellations) ----------
# The Producer's server, the desk and maestro-events are separate processes: a check made before the slow steps of a
# launch (SSH, copy of attachments) is out of date when the worker starts. launch() checks again under this lock.

class SessionBusy(ValueError):
    """The session is already used by a running task: nothing launched."""


class NotQueued(ValueError):
    """Task of the queue cancelled, or started by someone else, in the meantime: nothing launched."""


class _LaunchLock:
    """Lock (flock) from the last check to the write of meta.json, shared by every process; also held to change the
    `queued` block. Short: never around an SSH call. Not reentrant. Its file is never deleted."""

    def __enter__(self):
        folder = TASKS / "locks"  # under tasks/: the only folder the desk can write; no meta.json: not a task
        folder.mkdir(exist_ok=True)
        self.f = open(folder / "launch.lock", "a")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        self.f.close()  # releases the lock


def _in_queue(d: Path, meta: dict) -> bool:
    return isinstance(meta.get("queued"), dict) and not meta.get("cancelled") and not (d / "exit").exists()


def session_task(session: str | None, but: str | None = None) -> str | None:
    """Running task (other than `but`) that uses the session, the most recent first; None = free."""
    runs = []
    for d in TASKS.iterdir() if session else ():
        if d.name == but or not (d / "meta.json").exists() or (d / "exit").exists():
            continue
        try:
            meta = read_meta(d)
            if meta.get("session_id") == session and not meta.get("cancelled") and state_of(d) == "running":
                runs.append(start_key(d, meta.get("started")))
        except (OSError, ValueError):  # one unreadable task never stops the queue
            continue
    return max(runs)[1] if runs else None


def session_last(session: str | None) -> str | None:
    """Last task started on the session (never one that stayed in the queue); None = unknown."""
    runs = []
    for d in TASKS.iterdir() if session else ():
        try:
            meta = read_meta(d)
        except (OSError, ValueError):
            continue
        if meta.get("session_id") == session and not meta.get("queued"):
            runs.append(start_key(d, meta.get("started")))
    return max(runs)[1] if runs else None
