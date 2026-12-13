"""Upcoming deadlines for the desk "Fil" clock.

Three sources, read without writing anything:
  - quotas: next 5 h / 7 d reset of each account (merge of the readings done by app.quotas);
  - registry ~/maestro/open-loops.json: todo / open items whose `when` contains a time
    (`at`, `reset`, `hours`, `days`); the time kept is the earliest possible;
  - Maestro's user systemd timers (~/.config/systemd/user/maestro-*.timer, simple `OnCalendar`).
"""
import datetime as dt
import json
import os
import re
import time
from pathlib import Path

import events  # dispatch/events.py: same reading of the conditions as the observer (parse)
import open_loops
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

HORIZON = 15 * 86400           # s: beyond that, nothing is shown
LABEL_MAX = 42                 # characters of a label taken from `question`
TIMERS = Path(os.environ.get("MAESTRO_TIMERS_DIR", Path.home() / ".config/systemd/user"))
WINDOWS = (("five_hour", "5 h"), ("seven_day", "7 j"))
TIMER_LABELS = {"maestro-hygiene.timer": lambda: i18n.t("srv.hygiene_hebdo")}  # otherwise: Description of the timer
DAYS_SD = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def label_of(it: dict) -> str:
    """`label` if given; otherwise start of `question` (without the leading "(action promise...)" parenthesis),
    cut at the first end of sentence or at LABEL_MAX characters (on a word); otherwise the id."""
    lab = str(it.get("label") or "").strip()
    if lab:
        return lab[:80]
    q = re.sub(r"^\s*\([^)]*\)\s*", "", str(it.get("question") or "")).strip()
    q = re.split(r"(?<=[^\d\s])\s?[.:;!?](?=\s|$)|\s[—–]\s|\s\(", q, maxsplit=1)[0].strip()
    if q:
        if len(q) > LABEL_MAX:
            q = q[:LABEL_MAX].rsplit(" ", 1)[0].rstrip(" ,;:(«") + "…"
        return q[0].upper() + q[1:]
    return str(it.get("id") or "?").replace("-", " ").replace("_", " ")


def _account(spec: str, quota: dict) -> str | None:
    """Like events.World.account: exact name, otherwise unique fragment (case-insensitive)."""
    low = spec.lower()
    exact = [a for a in quota if a.lower() == low]
    if exact:
        return exact[0]
    part = [a for a in quota if low in a.lower()]
    return part[0] if len(part) == 1 else None


def _next_hour(h: int, now: float) -> float:
    lt = dt.datetime.fromtimestamp(now)
    t = lt.replace(hour=h % 24, minute=0, second=0, microsecond=0)
    return (t if t.timestamp() > now else t + dt.timedelta(days=1)).timestamp()


def atom_time(kind: str, a: tuple, quota: dict, now: float) -> float | None:
    """Earliest time at which the atom can become true; `now` if it already is (time window, day);
    None if the atom does not depend on the time (task, quota in %, place...)."""
    if kind == "at":
        return open_loops.parse_time(f"{a[0]} {a[1]}:{a[2]}" if a[1] else a[0])
    if kind == "reset":
        acc = _account(a[0] or a[1], quota)
        w = ((quota.get(acc) or {}).get(events.WINDOW[a[2].lower()]) or {}) if acc else {}
        return float(w["resets"]) if w.get("resets") else None
    if kind == "hours":
        s, e = int(a[0]), int(a[1])
        h = dt.datetime.fromtimestamp(now).hour
        inside = (s <= h or h < e) if s > e else (s <= h < e)
        return now if inside else _next_hour(s, now)
    if kind == "days":
        days = {events.DAYS[d.strip().lower()] for d in a[0].split(",")}
        today = dt.datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
        for k in range(8):
            d = today + dt.timedelta(days=k)
            if d.weekday() in days:
                return now if k == 0 else d.timestamp()
    return None


def cond_time(node, quota: dict, now: float):
    """-> (earliest time or None, conditional) for an events.parse tree.
    all = the latest of its times; any = the earliest; not = ignored (no time)."""
    kind, args, _ = node
    if kind == "not":
        return None, True
    if kind in ("all", "any"):
        parts = [cond_time(c, quota, now) for c in args]
        times = [t for t, _ in parts if t is not None]
        cond = any(c for _, c in parts) or len(times) < len(parts)
        if not times:
            return None, cond
        return (max(times) if kind == "all" else min(times)), cond
    t = atom_time(kind, args, quota, now)
    return t, t is None


def loop_events(items: list, quota: dict, now: float) -> list:
    out = []
    for it in items or []:
        if it.get("status") not in ("todo", "open") or not it.get("when"):
            continue
        when = it["when"]
        try:
            node = events.parse({k: v for k, v in when.items() if k != "for"} if isinstance(when, dict) else when)
        except ValueError:
            continue
        t, cond = cond_time(node, quota, now)
        if t is None:
            continue
        if isinstance(when, dict) and when.get("for"):
            t += events.duration(when["for"])
        if now <= t <= now + HORIZON:
            out.append({"t": round(t), "kind": "producer", "id": it.get("id"), "label": label_of(it), "cond": cond})
    return out


def cond_text(node) -> str:
    """Readable condition of an events.parse tree: atoms as written, all = "and", any = "or", not = "not"."""
    kind, args, raw = node
    if kind == "not":
        return i18n.t("srv.pas") + cond_text(args) + ")"
    if kind in ("all", "any"):
        return "(" + (" " + i18n.t("srv.et" if kind == "all" else "srv.ou") + " ").join(cond_text(c) for c in args) + ")"
    return raw or kind


def armed(items: list, state: dict, log_lines: list, quota: dict, now: float) -> list:
    """Armed promises (`todo`/`open` with `when`, like `events.subscriptions`) for the Memory window:
    {id, label, project, when, error, next, value, why, checked, fired_at, count, last}. `next` = next dated
    deadline (cond_time, `for` added) or None = "on event"; `last` = last fired / expired / error line of
    events.jsonl. Errors first, then by deadline, then the others."""
    subs = (state or {}).get("subs") or {}
    last = {}
    for ln in log_lines:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("id") and d.get("event") in ("fired", "expired", "error"):
            last[d["id"]] = {"at": d.get("at"), "kind": d["event"], "why": str(d.get("why") or "")[:300]}
    out = []
    for it in events.subscriptions(items or []):
        when, sub = it["when"], subs.get(it["id"]) or {}
        row = {"id": it["id"], "label": label_of(it), "project": it.get("project"), "status": it.get("status"),
               "error": None, "next": None, "when": "", "value": sub.get("value"), "why": sub.get("why"),
               "checked": sub.get("checked"), "fired_at": sub.get("fired_at"), "count": sub.get("count", 0),
               "last": last.get(it["id"])}
        try:
            node = events.parse({k: v for k, v in when.items() if k != "for"} if isinstance(when, dict) else when)
            row["when"] = cond_text(node) + ((" " + i18n.t("srv.pendant", when['for'])) if isinstance(when, dict) and when.get("for") else "")
            t, _ = cond_time(node, quota, now)
            if t is not None:
                row["next"] = round(t + (events.duration(when["for"]) if isinstance(when, dict) and when.get("for") else 0))
        except ValueError as e:
            row["error"] = str(e)
            row["when"] = json.dumps(when, ensure_ascii=False)[:300]
        out.append(row)
    out.sort(key=lambda r: (r["error"] is None, r["next"] is None, r["next"] or 0, r["id"]))
    return out


def quota_events(quota: dict, now: float) -> list:
    out = []
    for acc, q in sorted((quota or {}).items()):
        for key, win in WINDOWS:
            r = ((q or {}).get(key) or {}).get("resets")
            if r and now < r <= now + HORIZON:
                out.append({"t": round(r), "kind": "quota", "win": i18n.t("srv.fenetre_7_j") if key == "seven_day" else win, "account": acc})
    return out


def next_calendar(spec: str, now: float) -> float | None:
    """Simple OnCalendar: `[Days] *-*-* HH:MM[:SS]` (days `Mon,Tue` or `Mon..Fri`), `daily`, `weekly`.
    Any other form -> None (the timer is not shown)."""
    s = spec.strip().lower()
    s = {"daily": "*-*-* 00:00", "weekly": "mon *-*-* 00:00"}.get(s, s)
    m = re.fullmatch(r"(?:([a-z,.]+)\s+)?\*-\*-\*\s+(\d{1,2}):(\d{2})(?::\d{2})?", s)
    if not m:
        return None
    days = set(range(7))
    if m[1]:
        days = set()
        for part in m[1].split(","):
            if ".." in part:
                a, b = (DAYS_SD.get(x[:3]) for x in part.split("..", 1))
                if a is None or b is None:
                    return None
                days |= set(range(a, b + 1))
            elif part[:3] in DAYS_SD:
                days.add(DAYS_SD[part[:3]])
            else:
                return None
    today = dt.datetime.fromtimestamp(now).replace(hour=int(m[2]), minute=int(m[3]), second=0, microsecond=0)
    for k in range(8):
        d = today + dt.timedelta(days=k)
        if d.weekday() in days and d.timestamp() > now:
            return d.timestamp()
    return None


def timer_events(now: float, folder: Path = TIMERS) -> list:
    out = []
    for f in sorted(folder.glob("maestro-*.timer")):
        try:
            text = f.read_text(encoding="utf-8")
        except OSError:
            continue
        cal = re.search(r"^OnCalendar=(.+)$", text, re.M)
        desc = re.search(r"^Description=(.+)$", text, re.M)
        t = next_calendar(cal[1], now) if cal else None
        if t and t <= now + HORIZON:
            lab = (TIMER_LABELS[f.name]() if f.name in TIMER_LABELS else None) or (desc[1].strip() if desc else f.stem)
            out.append({"t": round(t), "kind": "cron", "id": f.name, "label": lab})
    return out


def agenda(quota: dict, items: list | None = None, now: float | None = None, timers: Path = TIMERS) -> dict:
    now = time.time() if now is None else now
    items = open_loops.load_items() if items is None else items
    evs = quota_events(quota, now) + loop_events(items, quota, now) + timer_events(now, timers)
    evs.sort(key=lambda e: (e["t"], e["kind"]))
    return {"now": now, "horizon": HORIZON, "events": evs}
