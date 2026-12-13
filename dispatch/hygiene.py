#!/usr/bin/env python3
"""Hygiene of Maestro's working files (maestro-hygiene.timer, --user unit, weekly).
No Claude token. Policy: docs/tasks.md#hygiene.

Host (~/.dispatch):
  outputs/<task_id>/  delivered files (FICHIER:): deleted OUTPUTS_DAYS days after their last file
  tasks/<id>/         task finished for STREAMS_DAYS days: out.json cut down to its `result` event
                      (report, session, cost: History, card, task_result unchanged), err.log cut down
                      to its tail; prompt.txt, meta.json, exit kept forever
  uploads/YYYY-MM-DD/ attachments: days older than UPLOADS_DAYS days deleted
Windows PCs: dispatch/hygiene_win.ps1 over SSH (same rule for %USERPROFILE%\\.dispatch\\outputs);
a PC that is off = "offline", no error.
Report: ~/.dispatch/hygiene.json (space per folder and per machine, what was purged, anomalies).
Anomaly (total above MAESTRO_HYGIENE_MAX_GB, folder that grew by more than
MAESTRO_HYGIENE_GROWTH_GB since the previous report, PC reachable but report impossible)
→ Web Push notification (like the decisions reminder). --dry-run: nothing is deleted or written.
"""
import argparse
import base64
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import core  # noqa: E402
import i18n  # noqa: E402

OUTPUTS_DAYS = 14
STREAMS_DAYS = 30
UPLOADS_DAYS = 30
ERR_KEEP = 8192  # bytes kept at the end of err.log (the desk reads 3000)
MAX_GB = float(os.environ.get("MAESTRO_HYGIENE_MAX_GB", "20"))
GROWTH_GB = float(os.environ.get("MAESTRO_HYGIENE_GROWTH_GB", "5"))
HISTORY = 12  # reports kept per machine
GB = 1024 ** 3

HOME_DIR = Path.home()
REPORT = core.HOME / "hygiene.json"
UPLOADS = core.HOME / "uploads"
PS_SCRIPT = Path(__file__).with_name("hygiene_win.ps1")


def du(path: Path) -> int:
    if not path.exists():
        return 0
    r = subprocess.run(["du", "-sb", str(path)], capture_output=True, text=True)
    try:
        return int(r.stdout.split()[0])
    except (IndexError, ValueError):
        return 0


def tmp_bytes() -> int:
    """Entries of /tmp owned by the user (scratch files of the local workers)."""
    uid, total = os.getuid(), 0
    for p in Path("/tmp").iterdir():
        try:
            if p.lstat().st_uid == uid:
                total += du(p) if p.is_dir() and not p.is_symlink() else p.lstat().st_size
        except OSError:
            pass
    return total


def newest_mtime(p: Path) -> float:
    m = p.lstat().st_mtime
    if p.is_dir() and not p.is_symlink():
        for f in p.rglob("*"):
            try:
                m = max(m, f.lstat().st_mtime)
            except OSError:
                pass
    return m


def task_running(task_id: str) -> bool:
    d = core.TASKS / task_id
    return d.is_dir() and not (d / "exit").exists() and not core.read_meta(d).get("cancelled")


def remove(p: Path, dry: bool) -> int:
    size = du(p) if p.is_dir() else p.lstat().st_size
    if not dry:
        shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
    return size


def purge_outputs(now: float, dry: bool) -> tuple[list[str], int]:
    removed, freed = [], 0
    if not core.OUTPUTS.is_dir():
        return removed, freed
    for p in sorted(core.OUTPUTS.iterdir()):
        try:
            if task_running(p.name) or now - newest_mtime(p) < OUTPUTS_DAYS * 86400:
                continue
            freed += remove(p, dry)
            removed.append(p.name)
        except OSError as e:
            print(f"outputs/{p.name} : {e}", file=sys.stderr)
    return removed, freed


def purge_uploads(dry: bool) -> tuple[list[str], int]:
    removed, freed = [], 0
    if not UPLOADS.is_dir():
        return removed, freed
    limit = (dt.date.today() - dt.timedelta(days=UPLOADS_DAYS)).isoformat()
    for p in sorted(UPLOADS.iterdir()):
        if p.is_dir() and len(p.name) == 10 and p.name < limit:  # YYYY-MM-DD folders (like web/uploads.py)
            try:
                freed += remove(p, dry)
                removed.append(p.name)
            except OSError as e:
                print(f"uploads/{p.name} : {e}", file=sys.stderr)
    return removed, freed


def _rewrite(path: Path, data: bytes, dry: bool) -> int:
    """Replace the content while keeping the dates (the desk dates tasks by out.json)."""
    st = path.stat()
    if not dry:
        tmp = path.with_name(path.name + ".hyg")
        tmp.write_bytes(data)
        os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
        os.replace(tmp, path)
    return st.st_size - len(data)


def compact_tasks(now: float, dry: bool) -> tuple[list[str], int]:
    """Tasks finished for STREAMS_DAYS days: out.json → only the `result` line; err.log → its tail."""
    done, freed = [], 0
    for d in sorted(core.TASKS.iterdir()):
        if not d.is_dir() or not (d / "meta.json").exists():
            continue  # tasks/meetings/ (meetings): not a task
        try:
            end = d / "exit"
            if not end.exists() and not core.read_meta(d).get("cancelled"):
                continue  # running
            ref = end if end.exists() else d / "meta.json"
            if now - ref.stat().st_mtime < STREAMS_DAYS * 86400:
                continue
            gain = 0
            out = d / "out.json"
            if out.exists() and out.stat().st_size > 0:
                res = core.read_output(d)
                data = (json.dumps(res, ensure_ascii=False) + "\n").encode() if res else b""
                if out.stat().st_size > len(data) + 4096:
                    gain += _rewrite(out, data, dry)
            err = d / "err.log"
            if err.exists() and err.stat().st_size > ERR_KEEP + 1024:
                with err.open("rb") as f:
                    f.seek(-ERR_KEEP, os.SEEK_END)
                    gain += _rewrite(err, b"[...]\n" + f.read(), dry)
            if gain > 0:
                done.append(d.name)
                freed += gain
        except (OSError, ValueError) as e:
            print(f"tasks/{d.name} : {e}", file=sys.stderr)
    return done, freed


def homelab(dry: bool) -> dict:
    now = time.time()
    outs, f1 = purge_outputs(now, dry)
    ups, f2 = purge_uploads(dry)
    tasks, f3 = compact_tasks(now, dry)
    dirs = {
        "dispatch_tasks": du(core.TASKS), "dispatch_outputs": du(core.OUTPUTS),
        "dispatch_uploads": du(UPLOADS), "dispatch_files": du(core.HOME / "files"),
        "claude_projects": du(HOME_DIR / ".claude" / "projects"), "src": du(HOME_DIR / "src"),
        "deploy_backup": du(HOME_DIR / "deploy-backup"), "voice": du(HOME_DIR / "voice"),
        "cache": du(HOME_DIR / ".cache"), "tmp": tmp_bytes(),
    }
    return {"state": "ok", "dirs": dirs, "total": sum(dirs.values()),
            "removed": {"outputs": outs, "uploads": ups, "tasks_compacted": tasks},
            "freed": f1 + f2 + f3, "disk_free": shutil.disk_usage(HOME_DIR).free}


def windows(machine: dict, dry: bool) -> dict:
    script = f"$Days = {OUTPUTS_DAYS}; $Dry = ${'true' if dry else 'false'}\n" + PS_SCRIPT.read_text(encoding="utf-8")
    enc = base64.b64encode(script.encode("utf-16-le")).decode()
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", machine["host"],
                            f"powershell -NoProfile -NonInteractive -EncodedCommand {enc}"],
                           capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return {"state": "error", "error": "timed out (300 s)"}
    if r.returncode == 255:
        return {"state": "offline"}
    for line in reversed(r.stdout.splitlines()):
        if line.startswith("HYGIENE:"):
            try:
                res = json.loads(line[8:])
            except json.JSONDecodeError:
                break
            dirs = {k: int(v or 0) for k, v in (res.get("dirs") or {}).items()}
            return {"state": "ok", "root": res.get("root"), "dirs": dirs, "total": sum(dirs.values()),
                    "removed": {"outputs": res.get("removed") or []}, "freed": int(res.get("freed") or 0),
                    "disk_free": int(res.get("disk_free") or 0)}
    return {"state": "error", "error": (r.stderr or r.stdout).strip()[-300:] or f"code {r.returncode}"}


def anomalies(machines: dict, prev: dict) -> list[str]:
    res = []
    for name, m in machines.items():
        if m["state"] == "error":
            res.append(i18n.t("hyg.bilan_impossible", name, m.get('error', '?')[:120]))
        if m["state"] != "ok":
            continue
        if m["total"] > MAX_GB * GB:
            res.append(i18n.t("hyg.go_occupes_par_le_travail_de", name, f"{m['total'] / GB:.1f}", f"{MAX_GB:g}"))
        before = (prev.get(name) or {}).get("dirs") or {}
        for k, v in m["dirs"].items():
            if k in before and v - before[k] > GROWTH_GB * GB:
                res.append(i18n.t("hyg.a_grossi_de_go_en_une", name, k, f"{(v - before[k]) / GB:.1f}"))
    return res


def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if abs(n) < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def main(argv=None, send=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="delete nothing, write nothing: print the report")
    ap.add_argument("--only", help="machines to process, comma-separated (default: all)")
    args = ap.parse_args(argv)
    dry = args.dry_run
    only = set(args.only.split(",")) if args.only else None
    try:
        old = json.loads(REPORT.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        old = {}
    prev = old.get("machines") or {}

    machines = {}
    for name, m in core.load_config().get("machines", {}).items():
        if only and name not in only:
            continue
        if m.get("transport") == "local":
            machines[name] = homelab(dry)
        elif m.get("shell", "cmd") in ("cmd", "powershell"):
            machines[name] = windows(m, dry)
        else:
            machines[name] = {"state": "skipped", "error": f"shell {m.get('shell')} not supported"}
    found = anomalies(machines, prev)

    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    history = old.get("history") or {}
    for name, m in machines.items():
        if m["state"] == "ok":
            m["checked"] = now
            history[name] = ((history.get(name) or []) + [[now[:10], m["total"]]])[-HISTORY:]
        elif m["state"] == "offline" and prev.get(name, {}).get("dirs"):
            p = prev[name]  # last known report, for the reading and the next growth
            m.update({k: p[k] for k in ("dirs", "total", "checked", "disk_free") if k in p})
    report = {"checked": now, "dry_run": dry,
              "keep_days": {"outputs": OUTPUTS_DAYS, "task_streams": STREAMS_DAYS, "uploads": UPLOADS_DAYS},
              "thresholds_gb": {"total": MAX_GB, "growth": GROWTH_GB},
              "machines": {**{k: v for k, v in prev.items() if only and k not in machines}, **machines},
              "anomalies": found, "history": history}

    for name, m in machines.items():
        if m["state"] == "ok":
            n = sum(len(v) for v in m["removed"].values())
            print(f"{name}: {human(m['total'])} — {n} item(s) purged, {human(m['freed'])} freed"
                  + (" [dry run]" if dry else ""))
            for k, v in m["removed"].items():
                if v:
                    print(f"  {k}: {', '.join(v[:20])}" + (" …" if len(v) > 20 else ""))
        else:
            print(f"{name}: {m['state']}" + (f" ({m['error']})" if m.get("error") else ""))
    for a in found:
        print("ANOMALY " + a)
    if dry:
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return 0

    tmp = REPORT.with_name(REPORT.name + ".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, REPORT)
    if found:
        if send is None:
            import webpush
            send = webpush.send_all
        try:
            ok, errors = send({"title": i18n.t("hyg.maestro_hygiene_des_fichiers"), "tag": "hygiene", "url": "/",
                               "body": " · ".join(found)[:300]})
            print(f"notification: {ok} device(s)" + (f" ; {'; '.join(errors)}" if errors else ""))
        except Exception as e:  # the notification must not make the purge fail
            print(f"notification failed: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
