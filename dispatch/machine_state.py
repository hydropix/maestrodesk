"""Part of core.py (loaded by `_part`, docs/architecture.md#parts-of-corepy); it never imports core.
State of the machines before a launch: folder of Maestro's conversation, machine reachable, project's folder, same
repository elsewhere, reservable memory; lines added to the answer of a launch."""
import base64
import json
import os
import re
import shlex
import subprocess
import time
from pathlib import Path

import guard
import i18n
from task_store import HOME
from token_usage import _setting


# Folder of Maestro's conversation: a local worker working there would write its transcript
# next to its own (the desk and `claude --continue` take the most recent).
MAESTRO_DIR = Path.home() / "maestro"


# ---------- machine reachable before launching ----------
# Incident of 2026-12-08: run_task accepted on a PC that had been off since 08:11 (metrics.json: offline), task
# "running" ~3 min then "Connection timed out". Check before any launch: reading of metrics.json
# fresh and online → nothing (no network); offline, stale or missing → TCP connection to the SSH port (3 s);
# no answer → immediate refusal. Local machine: never tested.
METRICS = HOME / "metrics.json"
METRICS_FRESH = 180  # s: beyond that, stale reading (maestro-metrics.timer reads every minute; cf. events.STALE)
REACH_TIMEOUT = 3.0  # s: TCP connection to the SSH port


def metrics_of(name: str) -> dict | None:
    try:
        return (json.loads(METRICS.read_text(encoding="utf-8")).get("machines") or {}).get(name)
    except (OSError, ValueError, AttributeError):
        return None


def ssh_target(host: str) -> tuple[str, int]:
    """Actual (name, port) of an SSH alias (`ssh -G`, local, no network); (host, 22) by default."""
    try:
        r = subprocess.run(["ssh", "-G", host], capture_output=True, text=True, timeout=5)
        opts = dict(l.split(None, 1) for l in r.stdout.splitlines() if " " in l)
        return opts.get("hostname", host).strip(), int(opts.get("port", 22))
    except (OSError, ValueError, subprocess.SubprocessError):
        return host, 22


def tcp_reachable(host: str, timeout: float = REACH_TIMEOUT) -> bool:
    import socket
    name, port = ssh_target(host)
    try:
        with socket.create_connection((name, port), timeout=timeout):
            return True
    except OSError:
        return False


def same_repo(cfg: dict, project: str) -> list[str]:
    """Other projects of the same repo on other machines: same last folder of the path (case-insensitive),
    or name "<project>-<suffix>" (alpha → alpha-office, alpha-gpu)."""
    p = cfg["projects"][project]
    base = re.split(r"[\\/]", p["path"].rstrip("\\/"))[-1].lower()
    out = []
    for name, q in cfg["projects"].items():
        if name == project or q["machine"] == p["machine"]:
            continue
        if re.split(r"[\\/]", q["path"].rstrip("\\/"))[-1].lower() == base or name.rsplit("-", 1)[0] == project:
            out.append(name)
    return out


def unreachable_error(cfg: dict, project: str, info: dict | None, why: str = "") -> ValueError:
    machine = cfg["projects"][project]["machine"]
    at = (info or {}).get("at")
    if at:
        t = time.localtime(at)
        day = "" if time.strftime("%Y%m%d", t) == time.strftime("%Y%m%d") else time.strftime((" " + i18n.t("core.le_d_m")), t)
        since = i18n.t("core.injoignable_depuis_dernier_releve", day, time.strftime('%H:%M', t))
    else:
        since = i18n.t("core.injoignable_aucun_releve")
    msg = i18n.t("core.rien_n_a_ete_lance", machine, since, f' — {why}' if why else '')
    others = []
    for name in same_repo(cfg, project):
        m = cfg["projects"][name]["machine"]
        i = metrics_of(m) or {}
        on = cfg["machines"].get(m, {}).get("transport") == "local" or (
            not i.get("offline") and time.time() - (i.get("at") or 0) <= METRICS_FRESH)
        others.append(i18n.t("core.sur", name, m, i18n.t("core.en_ligne") if on else i18n.t("core.hors_ligne_aussi")))
    if others:
        msg += (" " + i18n.t("core.meme_depot_enregistre_ailleurs") + " ") + ", ".join(others) + "."
    msg += (" " + i18n.t("core.ou_attendre_son_retour_promesse_avec", machine))
    return ValueError(msg)


def reach_check(cfg: dict, project: str) -> None:
    """Refuses (ValueError) if the project's machine does not answer. No network if its reading is fresh and online."""
    machine = cfg["projects"][project]["machine"]
    m = cfg["machines"].get(machine) or {}
    if m.get("transport") == "local":
        return
    info = metrics_of(machine)
    if info and not info.get("offline") and time.time() - (info.get("at") or 0) <= METRICS_FRESH:
        return
    if tcp_reachable(m.get("host") or machine):
        return
    raise unreachable_error(cfg, project, info)


# ---------- reservable memory before launching (docs/memory.md) ----------
GIB = 2 ** 30


def memory_state(cfg: dict, machine: str) -> dict:
    """Reservable memory (commit) of a machine against its two thresholds: {"state": "ok" | "low" | "unknown", "free",
    "warn", "model" (bytes; 0 = check off)}. Offline, stale or missing reading, or any error: "unknown", which never
    refuses anything."""
    try:
        m = cfg["machines"].get(machine) or {}
        lim = {k: float(m[key] if m.get(key) is not None else _setting(key, default, cfg)) * GIB
               for k, key, default in (("warn", "memory_warn_gb", 8), ("model", "memory_model_gb", 16))}
        info = metrics_of(machine) or {}
        if info.get("offline") or time.time() - (info.get("at") or 0) > METRICS_FRESH:
            return {"state": "unknown"}
        free = info["commit"]["total"] - info["commit"]["used"]
        return {"state": "low" if free < lim["warn"] else "ok", "free": free, **lim}
    except Exception:  # noqa: BLE001  (a measure that cannot be read never blocks)
        return {"state": "unknown"}


def _gb(n: float) -> str:
    return f"{n / GIB:.1f}"


def memory_check(cfg: dict, project: str, loads_model: bool) -> dict:
    """memory_state of the project's machine. Refuses (ValueError) only a task declared as loading an AI model, when
    less than memory_model_gb can still be reserved."""
    machine = cfg["projects"][project]["machine"]
    s = memory_state(cfg, machine)
    if loads_model and s["state"] != "unknown" and s["free"] < s["model"]:
        others = [f"{n} ({cfg['projects'][n]['machine']})" for n in same_repo(cfg, project)
                  if (o := memory_state(cfg, cfg["projects"][n]["machine"]))["state"] != "unknown"
                  and o["free"] >= o["model"]]
        raise ValueError(i18n.t("core.memoire_refus_modele", machine, _gb(s["free"]), _gb(s["model"]))
                         + (" " + i18n.t("core.memoire_ailleurs", ", ".join(others)) if others else ""))
    return s


def memory_note(meta: dict) -> str:
    """Line added to the answer of a launch: low memory, or a declared model that could not be checked."""
    mem = meta.get("memory") or {}
    if mem.get("state") == "low":
        vals = meta["machine"], _gb(mem["free"]), _gb(mem["warn"])
        return "\n" + (i18n.t("core.memoire_basse_modele", *vals) if meta.get("loads_model")
                       else i18n.t("core.memoire_basse", *vals))
    if mem.get("state") == "unknown":
        return "\n" + i18n.t("core.memoire_inconnue", meta["machine"])
    return ""


def secret_note(cfg: dict) -> str:
    """Line added to the answer of a launch: entries of `secret_paths` that protect nothing (docs/guards.md)."""
    bad = guard.ignored_paths(cfg)
    return "\n" + i18n.t("core.secret_paths_ignores", " ; ".join(bad[:5])) if bad else ""


def check_dir(machine: dict, path: str, create: bool = False) -> tuple[str, str]:
    """Checks (and creates if needed, parents included) a project's folder through the task channel.
    Returns (state, detail): ok | created | missing | error (creation refused…) | unreachable (ssh could not
    connect) | slow (connected but no answer within 40 s)."""
    if machine.get("transport") == "local":
        if Path(path).resolve() == MAESTRO_DIR.resolve():
            return "error", i18n.t("core.est_le_dossier_de_maestro_interdit", MAESTRO_DIR)
        if os.path.isdir(path):
            return "ok", ""
        if not create:
            return "missing", ""
        try:
            os.makedirs(path)
            return "created", ""
        except OSError as e:
            return "error", str(e)
    if machine.get("shell", "posix") == "posix":
        q = shlex.quote(path)
        mk = f"mkdir -p -- {q} && echo DIR_CREATED" if create else "echo DIR_MISSING"
        remote = f"if [ -d {q} ]; then echo DIR_OK; else {mk}; fi"
    else:  # cmd or powershell: encoded PowerShell, independent of the login shell
        p = "'" + path.replace("'", "''") + "'"
        mk = ("try { [void][IO.Directory]::CreateDirectory($p); 'DIR_CREATED' } "
              "catch { 'DIR_ERROR ' + $_.Exception.Message }") if create else "'DIR_MISSING'"
        ps = (f"$ProgressPreference='SilentlyContinue'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
              f"$p={p}; if (Test-Path -LiteralPath $p -PathType Container) {{ 'DIR_OK' }} else {{ {mk} }}")
        remote = "powershell -NoProfile -NonInteractive -EncodedCommand " + \
            base64.b64encode(ps.encode("utf-16-le")).decode()
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", machine["host"], remote],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40)
    except subprocess.TimeoutExpired as e:
        return "slow", str(e)[:300]
    except OSError as e:
        return "unreachable", str(e)[:300]
    for state, tag in (("ok", "DIR_OK"), ("created", "DIR_CREATED"), ("missing", "DIR_MISSING")):
        if tag in r.stdout:
            return state, ""
    if r.returncode == 255:  # ssh itself failed (PC off, Tailscale, key…)
        return "unreachable", (r.stderr.strip().splitlines() or ["ssh : code 255"])[-1][:300]
    err = next((l[len("DIR_ERROR"):].strip() for l in r.stdout.splitlines() if l.startswith("DIR_ERROR")),
               None) or (r.stderr.strip().splitlines() or [f"code {r.returncode}"])[-1]
    return "error", err[:300]
