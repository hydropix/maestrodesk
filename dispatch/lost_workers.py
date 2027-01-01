"""Part of core.py (loaded by `_part`, docs/architecture.md#parts-of-corepy); it never imports core.
Workers whose link with the host was lost (docs/tasks.md#old-worker-stopped-before-a-relaunch): the task is over here, but its
worker may go on alone on its PC. It is stopped there, and the stop verified, before anything relaunches its work."""
import fcntl
import os
import time
from pathlib import Path

import i18n
from runner import _on_host, stop_remote
from task_store import TASKS, load_config, read_meta, start_key, write_meta

LOST_WATCH = 7 * 86400  # s after the end of a task during which its worker is still looked for


def link_lost(d: Path, meta: dict) -> bool:
    """Finished task whose worker may still run on its PC: ssh, PC or launcher lost, or a stop asked and not verified.
    False once a stop was verified. Processes left after a normal report (`leftover` alone) are not a lost worker."""
    stop = meta.get("remote_stop") or {}
    if stop and not stop.get("error") and not stop.get("left"):
        return False
    if not (d / "exit").exists() or meta.get("queued") or _on_host(meta):
        return False
    return bool((d / "ssh_lost").exists() or meta.get("unreachable") or meta.get("launcher_lost")
                or (meta.get("cancelled") and (stop or meta.get("survival_cut"))))  # cut, then killed before its stop


def release(d: Path) -> dict | None:
    """Stops the lost worker of the task folder d (its marks only) and verifies it: {"task", "machine", "stopped": processes}.
    None = nothing to do. ValueError = not verified, nothing may be relaunched. One process at a time: whoever waited
    reads that the stop is done and never repeats it, or it would hit the continuation that has just started."""
    if not link_lost(d, read_meta(d)):
        return None
    with open(d / "stop.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        meta = read_meta(d)
        if not link_lost(d, meta):
            return None
        ok, detail = stop_remote(d, meta)
        write_meta(d, {**read_meta(d), "remote_stop": meta.get("remote_stop") or {}})
    if not ok:
        raise ValueError(i18n.t("core.relance_refusee_ancien_worker", d.name, detail))
    return {"task": d.name, "machine": meta.get("machine"), "stopped": (meta.get("remote_stop") or {}).get("found", 0)}


def _folder(cfg: dict, project: str | None) -> tuple | None:
    """(machine, folder) of a project; Windows: case and slashes ignored."""
    p = cfg["projects"].get(project)
    if not p:
        return None
    path = str(p.get("path") or "")
    if (cfg["machines"].get(p.get("machine")) or {}).get("shell") in ("cmd", "powershell"):
        path = path.replace("/", "\\").lower()
    return p.get("machine"), path.rstrip("\\/")


def lost_workers(projects: list[str], session: str | None = None) -> list[Path]:
    """Folders of the tasks whose lost worker must be stopped first, oldest first. session = continuation: that session only;
    otherwise a new task: those of the same folder on the same machine as `projects`. A task whose session was started
    again since is left out: its marks are those of the newer one."""
    cfg, now = load_config(), time.time()
    folders = {f for f in (_folder(cfg, p) for p in projects) if f}
    last, found = {}, []
    for d in TASKS.iterdir():
        try:
            meta = read_meta(d)
        except (OSError, ValueError):
            continue
        sid = meta.get("session_id")
        if not sid or meta.get("queued") or (session and sid != session):
            continue
        last[sid] = max(last.get(sid, ("", "")), start_key(d, meta.get("started")))
        if not session and meta.get("project") not in projects and _folder(cfg, meta.get("project")) not in folders:
            continue
        try:
            if now - os.path.getmtime(d / "exit") < LOST_WATCH and link_lost(d, meta):
                found.append((sid, d))
        except OSError:  # no `exit`: still running
            continue
    return [d for _, d in sorted((last[sid], d) for sid, d in found if last[sid][1] == d.name)]


def release_before(projects: list[str], session: str | None = None) -> list[dict]:
    """Before a launch: stops the lost workers of lost_workers(). ValueError if one is not verified."""
    return [r for d in lost_workers(projects, session) if (r := release(d))]


def released_note(meta: dict) -> str:
    """Sentence of the answer of run_task / follow_up, with a leading space; "" without any."""
    return "".join(" " + (i18n.t("core.ancien_worker_arrete", r["task"], r["machine"], r["stopped"]) if r["stopped"]
                          else i18n.t("core.ancien_worker_absent", r["task"], r["machine"])) for r in meta.get("released") or [])
