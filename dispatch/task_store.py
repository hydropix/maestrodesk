"""Part of core.py (loaded by `_part`, docs/architecture.md#parts-of-corepy); it never imports core.
Files of dispatch on the host: paths under $DISPATCH_HOME, registry `config.json`, folder and `meta.json` of a
task."""
import json
import os
import time
import uuid
from pathlib import Path

import i18n

HOME = Path(os.environ.get("DISPATCH_HOME", Path.home() / ".dispatch"))
CONFIG = HOME / "config.json"
TASKS = HOME / "tasks"
TASKS.mkdir(parents=True, exist_ok=True)
OUTPUTS = HOME / "outputs"


# ---------- config ----------

def load_config() -> dict:
    if not CONFIG.exists():
        return {"machines": {}, "projects": {}}
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def save_config(cfg: dict) -> None:
    CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------- task files ----------

def task_dir(task_id: str) -> Path:
    d = TASKS / task_id
    if not (d / "meta.json").exists():
        raise ValueError(i18n.t("core.tache_inconnue", task_id))
    return d


def read_meta(d: Path) -> dict:
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    if (d / "leftover").exists():  # set by the wrapper, which does not write meta.json
        meta["leftover_processes"] = True
    if "unreachable" not in meta and not meta.get("cancelled"):
        try:  # set by the wrapper too: its ssh stopped by itself (docs/tasks.md#connection-lost)
            at = round((d / "ssh_lost").stat().st_mtime)
            meta["unreachable"] = {"machine": meta.get("machine"), "at": at, "ssh": True}
        except OSError:
            pass
    return meta


def start_key(d: Path, started, file: str = "meta.json") -> tuple[str, str]:
    """Sort key of a task or meeting folder: (start date, name). Never the name alone: MMDD-HHMMSS-xxxx has no year. `started`
    missing or unreadable: date of `file`."""
    fmt = "%Y-%m-%d %H:%M:%S"
    try:
        return time.strftime(fmt, time.strptime(started, fmt)), d.name
    except (TypeError, ValueError):
        try:
            return time.strftime(fmt, time.localtime((d / file).stat().st_mtime)), d.name
        except OSError:  # folder just removed
            return "", d.name


def write_meta(d: Path, meta: dict) -> None:
    """Atomic write (temporary file + rename): a reader (desk, wait-any) never sees
    a half-written meta.json."""
    tmp = d / f".meta.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp"
    tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, d / "meta.json")
