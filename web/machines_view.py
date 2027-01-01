"""Cards of the PCs: machines with their projects, health and metrics, latest quota of each account, name shown for a machine.
web/app.py imports every name of this file again."""
import datetime as dt
import json
import re
import threading
from pathlib import Path

import server as dispatch  # registry, task reading
import i18n
import lines  # noqa: E402  (complete lines of a growing file, one at a time)


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def maestro_expiry():
    """Expiry date of Maestro's login (nothing else is read from the file). None = absent or unreadable."""
    try:
        ms = read_json(Path.home() / ".claude/.credentials.json")["claudeAiOauth"]["refreshTokenExpiresAt"]
        return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).isoformat() if ms else None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def host_health(entry, seen, live):
    """health.json entry of the host, brought up to date with the expiry date its login has now (`live`). `seen`: the
    login as the daily check found it. A login renewed since (later date, not passed) ends the error of the check."""
    if not live:
        return entry
    now = dt.datetime.now(dt.timezone.utc)
    end = dt.datetime.fromisoformat(live)
    try:
        renewed = end > dt.datetime.fromisoformat(seen["expires"])
    except (KeyError, TypeError, ValueError):
        renewed = seen.get("state") == "error"  # the check could not read the login at all
    res = {**entry, "expires": live}
    if renewed and end > now and res.get("state") == "error":
        del res["state"]
    return res


class QuotaScan:
    """Last Anthropic quota seen in the stream-json flow of each task (rate_limit_event).
    Incremental reading: only the bytes added since the last pass are read."""

    def __init__(self):
        self.seen = {}  # task_id -> [offset, quota, at]
        self.lock = threading.Lock()

    def latest(self, rows):
        res = {}  # machine -> {five_hour, seven_day, at}
        with self.lock:
            for r in rows:
                out = dispatch.TASKS / r["id"] / "out.json"
                try:
                    size, mtime = out.stat().st_size, out.stat().st_mtime
                except OSError:
                    continue
                entry = self.seen.setdefault(r["id"], [0, None, None])
                if size > entry[0]:
                    new = lines.Lines(out, entry[0])
                    for line in new:
                        if b'"rate_limit_event"' in line:
                            try:
                                q = dispatch.quota_of(json.loads(line))
                            except (ValueError, AttributeError):  # ValueError: not JSON, or not UTF-8
                                q = None
                            if q:
                                entry[1], entry[2] = q, mtime
                    entry[0] = new.offset
                if entry[1] and (r["machine"] not in res or entry[2] > res[r["machine"]]["at"]):
                    res[r["machine"]] = {**entry[1], "at": entry[2]}
        return res


QUOTAS = QuotaScan()


def quotas(cfg, tasks, health):
    """Most recent quota of each account: task flows, daily check,
    periodic reading (quota.json, maestro-quota.timer). Shared by the machines of the account."""
    by_account = {}

    def keep(acc, q):
        if q and q.get("at") and (acc not in by_account or q["at"] > by_account[acc]["at"]):
            by_account[acc] = q

    account_of = lambda name: cfg["machines"].get(name, {}).get("account") or name
    for name, q in QUOTAS.latest(tasks).items():
        keep(account_of(name), q)
    for name, h in health.get("machines", {}).items():
        keep(account_of(name), h.get("quota"))
    for acc, q in read_json(dispatch.HOME / "quota.json").get("accounts", {}).items():
        keep(acc, q)
    return by_account


def machines(tasks):
    cfg = dispatch.load_config()
    health = read_json(dispatch.HOME / "health.json")
    by_account = quotas(cfg, tasks, health)
    metrics = read_json(dispatch.HOME / "metrics.json").get("machines", {})
    for name, m in metrics.items():  # same rule as the launches (docs/memory.md), not a second threshold in the page
        if name in cfg["machines"] and dispatch.memory_state(cfg, name)["state"] == "low":
            m["commit_low"] = True
    latest = {}
    for t in tasks:  # from most recent to oldest
        latest.setdefault(t["project"], t)
    live = maestro_expiry()
    res = []
    for name, m in cfg["machines"].items():
        state = health.get("machines", {}).get(name, {})
        if m.get("transport") == "local":  # the host uses Maestro's login: read now, not at 8 am
            state = host_health(state, health.get("maestro", {}), live)
        projects = []
        for pname, p in cfg["projects"].items():
            if p["machine"] != name:
                continue
            t = latest.get(pname)
            st = "idle"
            if t:
                if t["state"] == "running":
                    st = "running"
                elif t["state"] == "needs_input" and not t["answered"]:
                    st = "question"
                elif t["state"] in ("done", "failed", "interrupted") and (not t["seen"] or (t["ended_ago"] or 1e9) < 3600):
                    st = t["state"]
            row = {"name": pname, "state": st}
            if dispatch.obsolete_of(p) is not None:  # hidden from the desk's project choices (docs/tasks.md#obsolete-projects)
                row["obsolete"] = True
            projects.append(row)
        mine = [t for t in tasks if t["machine"] == name]
        last = mine[0] if mine else None
        res.append({"name": name, "place": m.get("place", ""), "account": m.get("account", ""),
                    "health": state, "projects": projects,
                    "running": sum(t["state"] == "running" for t in mine),
                    "last": last and {"project": last["project"], "title": last["title"], "state": last["state"], "age": last["age"],
                                      "ended_ago": last["ended_ago"]},
                    "quota": by_account.get(m.get("account") or name), "metrics": metrics.get(name)})
    maestro = by_account.get(dispatch.producer_account(cfg))
    return res, health.get("checked"), maestro


PLACE_RE = re.compile(r"[^\x00-\x1f\x7f<>]{1,40}")


def rename_machine(name, place):
    """Display name of a machine (place field of config.json). In-place write (same inode):
    the web service may only write this file (ReadWritePaths), not its folder."""
    place = " ".join(place.split())
    if not PLACE_RE.fullmatch(place):
        raise ValueError(i18n.t("srv.nom_vide_trop_long_40_max"))
    with CONFIG_LOCK:
        cfg = dispatch.load_config()
        if name not in cfg["machines"]:
            raise ValueError(i18n.t("srv.machine_inconnue_2"))
        cfg["machines"][name]["place"] = place
        dispatch.save_config(cfg)


CONFIG_LOCK = threading.Lock()
