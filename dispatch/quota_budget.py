"""Quota budget calculator (docs/quota-budget.md). No token, no network.

How much an account can still spend, in points of its 5 h window, combining both windows: the room left in the 5 h
window, the number of 5 h windows that start before the weekly reset, and the weekly room converted with the ratio
r = weekly points per 5 h point, learnt from `quota-history.jsonl`. Adds the velocity (projection at the end of each
window) and the estimated cost of a task (model, effort, project), learnt from finished tasks (`total_cost_usd`)
and converted to 5 h points by a regression on the history. Used by dispatch (core.budget, core.quota_route in
`quota_mode=budget`) and by maestro-events (projection alerts). Learnt values are cached in `quota-learn.json`
(recomputed every 15 min). Any missing data gives "unknown", never a refusal.
"""
import json
import math
import os
import sys
import time
from pathlib import Path

_DISPATCH = os.environ.get("DISPATCH_CODE") or os.path.dirname(os.path.abspath(__file__))
if _DISPATCH not in sys.path:
    sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402


def _load_guard():
    """quota_guard.py read from this folder (like core._quota_guard): its HOME follows DISPATCH_HOME at load time and
    an edited file is taken into account, whatever quota_guard module the process imported first."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("quota_guard_for_budget", os.path.join(_DISPATCH, "quota_guard.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


qg = _load_guard()

H5 = 5 * 3600
D7 = 7 * 86400
LEARN_FILE = "quota-learn.json"
LEARN_EVERY = 15 * 60         # s: learnt values older than that are recomputed
LEARN_TAIL = 8 * 1024 * 1024  # bytes of quota-history.jsonl read for learning (30 days of probes)
TASK_DAYS = 21                # finished tasks taken into account for costs
MIN_WINDOWS = 3               # 5 h windows needed to trust a learnt ratio
MIN_DELTA5 = 0.20             # a window counts if its 5 h usage moved by at least 20 points
MAX_WINDOWS = 12              # most recent windows kept for the ratio
MIN_TASKS = 5                 # tasks needed for a cost class
MAX_TASKS = 60                # costs kept per class (most recent)
MIN_SLICES = 12               # history intervals needed for the $ → points regression
SLICE_MAX = 30 * 60           # s: longest interval between two probes used as a slice
DEFAULT_RATIO = 0.11
DEFAULT_RESERVE = 5.0
# Points of the 5 h window per task when nothing is learnt yet (P80); config.json "quota_task_points" replaces them
DEFAULT_TASK_POINTS = {"fable": 12.0, "opus": 8.0, "sonnet": 3.0, "haiku": 1.0, "": 8.0}
FAMILIES = ("fable", "opus", "sonnet", "haiku")
COMMITTED_SHARE = 0.5         # a running task is counted as half of its estimated cost
VELOCITY_SPANS = (30 * 60, 90 * 60)
VELOCITY_MIN_GAP = 5 * 60
# Adaptive reserve of the Producer (docs/quota-budget.md#adaptive-reserve, Director 2026-12-20)
RESERVE_SPANS = (15, 30, 60, 120, 240)  # min: spans measured (none of 300 fits inside one 5 h window); beyond 240, proportional
RESERVE_MIN_SPANS = 20                 # measured spans needed to trust the percentile of one span
RESERVE_MARGIN = 2.0                   # pts: probe granularity (15 min) and 1 % rounding of the API
DEFAULT_PRODUCER_RATE = 0.05           # pts/min when not learnt: 15 pts per 5 h, what the fixed ceiling assumes
DEFAULT_RESERVE_FLOOR = 4.0
DEFAULT_RESERVE_MAX = 15.0
DEFAULT_RESERVE_PCT = 90.0
DEFAULT_RESERVE_DAYS = 14.0
DEFAULT_TASK_MINUTES = 45.0            # duration of a task whose family has no measured one


# ---------- settings ----------

def setting(key: str, cfg: dict | None, default):
    """settings.get (registry, environment, instance file, table); `default` if the loaded settings module does not
    know the key (MCP server not reconnected) or the value is not a number."""
    try:
        import settings
        v = settings.get(key, cfg)
    except Exception:  # noqa: BLE001
        v = (cfg or {}).get(key, default)
    if isinstance(default, (int, float)) and not isinstance(default, bool):
        return float(v) if qg._num(v) is not None else float(default)
    return v if v is not None else default


def account_spec(account: str, cfg: dict) -> dict:
    """Entry of config.json "quota_accounts" for the account (same matching as quota_guard.policy)."""
    accs = cfg.get("quota_accounts") or {}
    if not isinstance(accs, dict):
        return {}
    if isinstance(accs.get(account), dict):
        return accs[account]
    return next((v for k, v in accs.items() if isinstance(v, dict) and str(k).strip().lower() in account.lower()), {})


def _epoch(v) -> float | None:
    """Epoch, "YYYY-MM-DD" (local midnight) or ISO date-time → epoch; None if unreadable."""
    if qg._num(v) is not None:
        return float(v)
    if not isinstance(v, str) or not v.strip():
        return None
    import datetime as dt
    try:
        d = dt.datetime.fromisoformat(v.strip())
    except ValueError:
        return None
    return d.timestamp()


def family(model: str | None) -> str:
    m = (model or "").lower()
    return next((f for f in FAMILIES if f in m), "")


def quantile(xs: list, q: float) -> float:
    s = sorted(xs)
    if not s:
        return 0.0
    k = (len(s) - 1) * q
    lo = math.floor(k)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


# ---------- learning: ratio weekly / 5 h ----------

def history_rows(home: Path) -> dict:
    """quota-history.jsonl → {account: [(at, u5, r5, u7, r7)]} sorted by time (u in 0–1); rows with both windows."""
    res = {}
    for line in qg._tail_lines(home / "quota-history.jsonl", LEARN_TAIL):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        p = qg._point(d.get("at"), d) if isinstance(d, dict) else None
        if p and "five_hour" in p and "seven_day" in p and isinstance(d.get("account"), str):
            res.setdefault(d["account"], []).append((p["at"], *p["five_hour"], *p["seven_day"]))
    for rows in res.values():
        rows.sort()
    return res


def windows(rows: list, since: float | None = None) -> list:
    """5 h windows of an account: [(start, Δ5h, Δ7d)] (fractions), for each window whose 5 h usage moved by
    ≥ MIN_DELTA5 within one weekly window, started after `since`; the MAX_WINDOWS most recent."""
    groups = []
    for row in rows:
        if groups and abs(row[2] - groups[-1][-1][2]) <= qg.SLACK:
            groups[-1].append(row)
        else:
            groups.append([row])
    res = []
    for g in groups:
        first, last = g[0], g[-1]
        if since is not None and first[0] < since:
            continue
        if abs(last[4] - first[4]) > qg.SLACK:  # weekly reset inside the window: Δ7d meaningless
            continue
        d5, d7 = last[1] - first[1], last[3] - first[3]
        if d5 >= MIN_DELTA5 and d7 >= 0:
            res.append((first[0], d5, d7))
    return res[-MAX_WINDOWS:]


def learn_ratio(rows: list, since: float | None) -> dict:
    """{"r", "high", "n"} learnt from the windows (pooled Σ Δ7d / Σ Δ5h; high = max(r, P75 of the windows)), or
    {"n"} alone when fewer than MIN_WINDOWS windows."""
    ws = windows(rows, since)
    if len(ws) < MIN_WINDOWS:
        return {"n": len(ws)}
    r = sum(w[2] for w in ws) / sum(w[1] for w in ws)
    return {"r": r, "high": max(r, quantile([w[2] / w[1] for w in ws], 0.75)), "n": len(ws)}


def ratio(account: str, cfg: dict, learnt: dict) -> dict:
    """Ratio used for the account: {"r", "high", "n", "source": "setting" | "learnt" | "default"}.
    quota_accounts.<account>.week_ratio fixes it; else learnt (≥ 3 windows since plan_since); else quota_week_ratio."""
    spec = account_spec(account, cfg)
    if qg._num(spec.get("week_ratio")) is not None and spec["week_ratio"] > 0:
        v = float(spec["week_ratio"])
        return {"r": v, "high": v, "n": 0, "source": "setting"}
    got = (learnt.get("ratios") or {}).get(account) or {}
    if qg._num(got.get("r")) is not None and got["r"] > 0:
        return {"r": got["r"], "high": got.get("high") or got["r"], "n": got.get("n", 0), "source": "learnt"}
    d = setting("quota_week_ratio", cfg, DEFAULT_RATIO)
    return {"r": d, "high": d * 1.1, "n": got.get("n", 0), "source": "default"}


# ---------- learning: cost of tasks ----------

def _tail(path: Path, size: int) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            n = f.tell()
            f.seek(max(0, n - size))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _head(path: Path, size: int) -> str:
    try:
        with open(path, "rb") as f:
            return f.read(size).decode("utf-8", "replace")
    except OSError:
        return ""


def task_rows(home: Path, cfg: dict, producer: str, now: float) -> list:
    """Finished tasks of the last TASK_DAYS days with a cost: [{id, account, family, effort, project, usd, start,
    end}], usd = own cost (total_cost_usd is cumulative over a session: the parent's is subtracted)."""
    machines = cfg.get("machines") or {}

    def account_of_machine(name):
        m = machines.get(name) or {}
        return m.get("account") or (producer if m.get("transport") == "local" else None)

    raw = {}
    try:
        dirs = list((home / "tasks").iterdir())
    except OSError:
        return []
    for d in dirs:
        try:
            if now - (d / "meta.json").stat().st_mtime > TASK_DAYS * 86400:
                continue
            end = (d / "exit").stat().st_mtime
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(meta, dict):
            continue
        res = None
        for size in (32 * 1024, 256 * 1024):  # the result line is the last one; a long report needs more
            for line in reversed(_tail(d / "out.json", size).splitlines()):
                if '"result"' in line and '"total_cost_usd"' in line:
                    try:
                        res = json.loads(line)
                        break
                    except ValueError:
                        continue
            if res is not None:
                break
        cost = qg._num((res or {}).get("total_cost_usd")) if isinstance(res, dict) else None
        if cost is None:
            continue
        model = meta.get("model") or ""
        if not family(model):
            for line in _head(d / "out.json", 64 * 1024).splitlines():
                if '"init"' in line:
                    try:
                        model = json.loads(line).get("model") or model
                    except (ValueError, AttributeError):
                        pass
                    break
        start = _epoch((meta.get("started") or "").replace(" ", "T")) or end
        raw[meta.get("task_id") or d.name] = {
            "id": meta.get("task_id") or d.name, "account": account_of_machine(meta.get("machine")),
            "family": family(model), "effort": meta.get("effort") or "medium", "project": meta.get("project") or "",
            "cum": float(cost), "session": (res or {}).get("session_id") or meta.get("session_id"),
            "parent": meta.get("parent"), "start": min(start, end), "end": end}
    for t in raw.values():
        p = raw.get(t["parent"] or "")
        t["usd"] = max(0.0, t["cum"] - p["cum"]) if p and p["session"] and p["session"] == t["session"] else t["cum"]
    return sorted(raw.values(), key=lambda t: t["end"])


def _task_usd(tasks: list, t0: float, t1: float) -> float:
    """$ of the tasks spent between t0 and t1 (each task's cost spread evenly over its duration)."""
    return sum(t["usd"] * max(0.0, min(t1, t["end"]) - max(t0, t["start"])) / max(60.0, t["end"] - t["start"])
               for t in tasks if t["end"] > t0 and t["start"] < t1)


def conversion(rows: list, tasks: list) -> dict:
    """Points of 5 h per $ of task for one account: least squares Δ5h = a·$ + b·hours over the intervals between two
    probes of the same window (b = spending outside tasks: Producer, meetings, desk). Too few intervals → rough
    a = ΣΔ5h / Σ$ (upper bound). {"a", "b", "n", "source"} or {} if no task cost overlaps the history."""
    sxx = sxh = shh = sxy = shy = 0.0
    n = 0
    sy_x = sx = 0.0
    for p, q in zip(rows, rows[1:]):
        dt = q[0] - p[0]
        if dt <= 0 or dt > SLICE_MAX or abs(q[2] - p[2]) > qg.SLACK or q[1] < p[1]:
            continue
        y = (q[1] - p[1]) * 100
        x = _task_usd(tasks, p[0], q[0])
        h = dt / 3600
        sxx, sxh, shh, sxy, shy, n = sxx + x * x, sxh + x * h, shh + h * h, sxy + x * y, shy + h * y, n + 1
        if x > 0:
            sy_x, sx = sy_x + y, sx + x
    if sx <= 0:
        return {}
    det = sxx * shh - sxh * sxh
    if n >= MIN_SLICES and det > 1e-12:
        a, b = (sxy * shh - shy * sxh) / det, (sxx * shy - sxh * sxy) / det
        if b < 0:
            a, b = sxy / sxx, 0.0
        if a > 0:
            return {"a": a, "b": b, "n": n, "source": "learnt"}
    return {"a": sy_x / sx, "b": None, "n": n, "source": "rough"}


# ---------- learning: adaptive reserve of the Producer ----------

def producer_spans(rows: list, tasks: list, a: float | None, since: float | None, q: float) -> dict:
    """Consumption outside tasks (Producer, meetings, desk) of one account over spans of RESERVE_SPANS minutes:
    {"15": {"p": percentile q in 5 h points, "n": spans measured}, …}. A span of S minutes = two probes of the same
    5 h window, the second being the first one at least S later and at most 1.5 S later; its value = Δ5h − a·$ of
    the tasks over the span (a = learnt conversion; without it, only the spans that no task overlaps), brought back
    to S minutes, at least 0. rows: (at, u5, r5, …) sorted by time."""
    import bisect
    rows = [r for r in rows if since is None or r[0] >= since]
    ats = [r[0] for r in rows]
    res = {}
    for span in RESERVE_SPANS:
        s, vals = span * 60, []
        for i, p in enumerate(rows):
            j = bisect.bisect_left(ats, p[0] + s, i + 1)
            if j >= len(rows):
                break
            q2 = rows[j]
            dt = q2[0] - p[0]
            if dt > 1.5 * s or abs(q2[2] - p[2]) > qg.SLACK or q2[1] < p[1]:
                continue
            x = _task_usd(tasks, p[0], q2[0])
            if x > 0 and not a:
                continue
            vals.append(max(0.0, (q2[1] - p[1]) * 100 - (a or 0.0) * x) * s / dt)
        res[str(span)] = {"p": round(quantile(vals, q), 3), "n": len(vals)}
    return res


def producer_need(learnt: dict, account: str, minutes: float) -> dict:
    """Expected consumption outside tasks of the account over the next `minutes` (at most 300): {"points",
    "source": "learnt" | "mixed" | "default", "curve": [(span, pts)]}. A span with fewer than RESERVE_MIN_SPANS
    measures takes DEFAULT_PRODUCER_RATE × span; the curve is made non-decreasing, interpolated linearly, and
    proportional under 15 min and beyond the last span."""
    m = max(0.0, min(H5 / 60, minutes))
    spans = ((learnt.get("reserve") or {}).get(account) or {})
    curve, n_learnt, best = [], 0, 0.0
    for span in RESERVE_SPANS:
        e = spans.get(str(span)) or {}
        if (e.get("n") or 0) >= RESERVE_MIN_SPANS and qg._num(e.get("p")) is not None:
            v, n_learnt = float(e["p"]), n_learnt + 1
        else:
            v = DEFAULT_PRODUCER_RATE * span
        best = max(best, v)
        curve.append((span, best))
    if m <= curve[0][0]:
        need = curve[0][1] * m / curve[0][0]
    else:
        need = curve[-1][1] * m / curve[-1][0]
        for (s0, v0), (s1, v1) in zip(curve, curve[1:]):
            if m <= s1:
                need = v0 + (v1 - v0) * (m - s0) / (s1 - s0)
                break
    src = "learnt" if n_learnt == len(RESERVE_SPANS) else ("default" if not n_learnt else "mixed")
    return {"points": need, "source": src, "curve": curve}


def producer_reserve(learnt: dict, account: str, cfg: dict, minutes: float) -> dict:
    """Adaptive reserve until the 5 h reset, `minutes` away: {"points" = max(floor, min(max, need + margin)),
    "need", "source", "curve", "floor", "max", "pct"}."""
    floor = max(0.0, setting("quota_reserve_floor", cfg, DEFAULT_RESERVE_FLOOR))
    top = max(floor, setting("quota_reserve_max", cfg, DEFAULT_RESERVE_MAX))
    nd = producer_need(learnt, account, minutes)
    return {"points": max(floor, min(top, nd["points"] + RESERVE_MARGIN)), "need": nd["points"],
            "source": nd["source"], "curve": nd["curve"], "floor": floor, "max": top,
            "pct": setting("quota_reserve_pct", cfg, DEFAULT_RESERVE_PCT)}


def learn(cfg: dict, producer: str, now: float | None = None, home: Path | None = None, force: bool = False) -> dict:
    """Learnt values, from the cache `quota-learn.json` if younger than LEARN_EVERY, else recomputed and written:
    {"at", "ratios": {account: {r, high, n}}, "conv": {account: {a, b, n, source}}, "usd": {class: [$…]},
    "reserve": {priority account: producer_spans()}, "minutes": {family: median duration of a task, min}}.
    Classes: "family|effort|project", "family|effort", "family"."""
    now = time.time() if now is None else now
    home = home or qg.HOME
    path = home / LEARN_FILE
    if not force:
        try:
            got = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(got, dict) and 0 <= now - (got.get("at") or 0) < LEARN_EVERY:
                return got
        except (OSError, ValueError):
            pass
    rows = history_rows(home)
    tasks = task_rows(home, cfg, producer, now)
    ratios, conv, usd, reserve, durs = {}, {}, {}, {}, {}
    since = now - max(1.0, setting("quota_reserve_days", cfg, DEFAULT_RESERVE_DAYS)) * 86400
    pct = min(99.9, max(50.0, setting("quota_reserve_pct", cfg, DEFAULT_RESERVE_PCT))) / 100
    for acc, rs in rows.items():
        ratios[acc] = learn_ratio(rs, _epoch(account_spec(acc, cfg).get("plan_since")))
        own = [t for t in tasks if t["account"] == acc]
        c = conversion(rs, own)
        if c:
            conv[acc] = c
        if qg.policy(acc, cfg, producer)["role"] == "prioritaire":
            reserve[acc] = producer_spans(rs, [t for t in own if t["end"] >= since],
                                          c.get("a") if c.get("source") == "learnt" else None, since, pct)
    for t in tasks:
        for k in (f"{t['family']}|{t['effort']}|{t['project']}", f"{t['family']}|{t['effort']}", t["family"]):
            usd.setdefault(k, []).append(round(t["usd"], 4))
        durs.setdefault(t["family"], []).append((t["end"] - t["start"]) / 60)
    usd = {k: v[-MAX_TASKS:] for k, v in usd.items()}
    minutes = {f: round(quantile(v[-MAX_TASKS:], 0.5), 1) for f, v in durs.items() if len(v) >= MIN_TASKS}
    res = {"at": now, "ratios": ratios, "conv": conv, "usd": usd, "reserve": reserve, "minutes": minutes}
    try:
        tmp = path.with_suffix(f".{os.getpid()}.tmp")  # MCP server and maestro-events may write at once
        tmp.write_text(json.dumps(res), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass
    return res


def estimate(learnt: dict, account: str, cfg: dict, model: str | None, effort: str | None = None,
             project: str | None = None) -> dict:
    """Estimated cost of a task in 5 h points: {"points" (P80), "median", "family", "effort", "n", "source":
    "learnt" | "default"}. Learnt: P80 of the past $ costs of the most precise class with ≥ MIN_TASKS tasks
    (family|effort|project, family|effort, family) × the account's learnt conversion (not a rough one); else the
    default points. "minutes": median duration of a task of the family (DEFAULT_TASK_MINUTES if not measured)."""
    f, e = family(model), (effort or "medium")
    dur = float((learnt.get("minutes") or {}).get(f) or DEFAULT_TASK_MINUTES)
    conv = (learnt.get("conv") or {}).get(account) or {}
    a = conv.get("a") if conv.get("source") == "learnt" else None  # rough = upper bound: default points instead
    usd = learnt.get("usd") or {}
    if a and f:
        for k in (f"{f}|{e}|{project or ''}", f"{f}|{e}", f):
            xs = usd.get(k) or []
            if len(xs) >= MIN_TASKS:
                return {"points": quantile(xs, 0.8) * a, "median": quantile(xs, 0.5) * a, "family": f, "effort": e,
                        "n": len(xs), "source": "learnt", "minutes": dur}
    table = dict(DEFAULT_TASK_POINTS)
    over = cfg.get("quota_task_points")
    if isinstance(over, dict):
        table.update({k: float(v) for k, v in over.items() if qg._num(v) is not None})
    pts = table.get(f, table[""])
    return {"points": pts, "median": pts, "family": f, "effort": e, "n": 0, "source": "default", "minutes": dur}


# ---------- budget ----------

def velocity(points: list, now: float) -> float | None:
    """Speed of the 5 h window in points per minute: the highest slope over the last 30 and 90 min of the current
    window (points at least 5 min apart); None if not measurable."""
    pts = sorted((p["at"], *p["five_hour"]) for p in points if "five_hour" in p and p["at"] <= now)
    if not pts:
        return None
    (at, u, _), before = qg.current_reading(pts, now)
    best = None
    for span in VELOCITY_SPANS:
        same = [(t, uu) for t, uu, _ in before if at - span <= t <= at - VELOCITY_MIN_GAP]
        if same:
            t0, u0 = same[0]
            v = (u - u0) * 100 / ((at - t0) / 60)
            best = v if best is None else max(best, v)
    return best


def caps(account: str, cfg: dict, producer: str) -> dict:
    """{"role", "cap5", "cap7", "reserve"}: priority account = block thresholds of the hard limit (100 if off) and
    quota_producer_reserve points of 5 h kept for the Producer; secondary = ceiling of its level rule, no reserve."""
    pol = qg.policy(account, cfg, producer)
    if pol["role"] == "prioritaire":
        c5, c7 = qg.survival_start_threshold(cfg, "5h"), qg.survival_start_threshold(cfg, "7d")
        return {"role": pol["role"], "cap5": c5 if c5 > 0 else 100.0, "cap7": c7 if c7 > 0 else 100.0,
                "reserve": max(0.0, setting("quota_producer_reserve", cfg, DEFAULT_RESERVE))}
    return {"role": pol["role"], "cap5": pol["5h"]["cap"] or 100.0, "cap7": pol["7d"]["cap"] or 100.0, "reserve": 0.0}


def account_budget(account: str, cfg: dict, producer: str, points: list, learnt: dict, now: float,
                   running: list | None = None) -> dict:
    """Budget of one account. points: all its quota points (history, quota.json, task streams); running:
    [(model, effort, project)] of its running tasks. Returns {known, why, role, used5, resets5, used7, resets7, cap5,
    cap7, reserve, ratio, windows_left, room5, room7, now (spendable before the 5 h reset), limit_now ("5h" | "7d"),
    total (spendable before the weekly reset), limit_total, committed, available (now − committed), velocity (5 h
    points per minute), proj5 (5 h usage at its reset), proj7 (weekly usage at its reset if the velocity holds, at
    most every window saturated), proj7_5h (weekly usage at the end of the current 5 h window), minutes_left (until
    the 5 h reset), reserve_mode ("fixed" | "adaptive"), reserve_adaptive (producer_reserve() until the reset, priority
    account; None otherwise), window_room (what a whole later 5 h window leaves to tasks)}. Points are points of the 5
    h window. Adaptive mode (priority account): reserve = the adaptive one and room5 = min(cap5, 100 − reserve) −
    used5, so that the Producer keeps its reserve up to 100 % and a task never starts past the block threshold."""
    pol = qg.policy(account, cfg, producer)
    w5 = qg.window_state(points, "5h", pol["5h"], now)
    w7 = qg.window_state(points, "7d", pol["7d"], now)
    res = {"account": account, "known": False, "why": w5["why"]}
    if not w5["known"]:
        return res
    c = caps(account, cfg, producer)
    rt = ratio(account, cfg, learnt)
    used5, resets5 = w5["used"], w5["resets"] or now + H5
    left = max(0.0, (resets5 - now) / 60)
    mode = "fixed"
    adapt = full = None
    eff5 = effn = max(0.0, c["cap5"] - c["reserve"])
    if c["role"] == "prioritaire":  # adaptive reserve: always computed (shown), used when quota_reserve_mode=adaptive
        adapt = producer_reserve(learnt, account, cfg, left)
        full = producer_reserve(learnt, account, cfg, H5 / 60)
        if setting("quota_reserve_mode", cfg, "fixed") == "adaptive":
            mode = "adaptive"
            c["reserve"] = adapt["points"]
            eff5 = max(0.0, min(c["cap5"], 100.0 - adapt["points"]))
            effn = max(0.0, min(c["cap5"], 100.0 - full["points"]))
    room5 = max(0.0, eff5 - used5)
    used7 = resets7 = None
    room7, n = math.inf, None
    total5 = room5
    if w7["known"]:
        used7, resets7 = w7["used"], w7["resets"] or now + D7
        n = math.ceil((resets7 - resets5) / H5) if resets7 > resets5 else 0
        total5 = room5 + n * effn
        room7 = max(0.0, c["cap7"] - used7) / rt["high"]
    committed = sum(COMMITTED_SHARE * estimate(learnt, account, cfg, m, e, p)["points"] for m, e, p in (running or []))
    v = velocity(points, now)
    proj5 = proj7 = proj7_5h = None
    if v is not None:
        proj5 = min(100.0, used5 + max(0.0, v) * max(0.0, resets5 - now) / 60)
        if used7 is not None:
            proj7_5h = min(100.0, used7 + rt["r"] * (proj5 - used5))
            spend = min(max(0.0, v) * max(0.0, resets7 - now) / 60, (100 - used5) + (n or 0) * 100)
            proj7 = min(100.0, used7 + rt["r"] * spend)
    nowb = min(room5, room7)
    total = min(total5, room7)
    res.update(known=True, why="", role=c["role"], used5=used5, resets5=resets5, used7=used7, resets7=resets7,
               cap5=c["cap5"], cap7=c["cap7"], reserve=c["reserve"], ratio=rt, windows_left=n, room5=room5,
               room7=room7, now=nowb, limit_now="5h" if room5 <= room7 else "7d", total=total,
               limit_total="5h" if total5 <= room7 else "7d", committed=committed,
               available=max(0.0, nowb - committed), velocity=v, proj5=proj5, proj7=proj7, proj7_5h=proj7_5h,
               minutes_left=left, reserve_mode=mode, reserve_adaptive=adapt, window_room=effn)
    return res


def budgets(cfg: dict, producer: str, now: float | None = None, home: Path | None = None,
            running: dict | None = None, learnt: dict | None = None) -> dict:
    """{account: account_budget} for each account known to the quota rule. running: {account: [(model, effort,
    project)]}."""
    now = time.time() if now is None else now
    home = home or qg.HOME
    learnt = learnt if learnt is not None else learn(cfg, producer, now, home)
    machines = cfg.get("machines") or {}

    def account_of_machine(name):
        m = machines.get(name) or {}
        return m.get("account") or (producer if m.get("transport") == "local" else None)

    cur = qg.current_points(home)
    live = qg.live_points(account_of_machine, now, home)
    accounts = {a for a in (account_of_machine(n) for n in machines) if a} | set(cur) | set(live)
    res = {}
    for acc in sorted(accounts):
        pts = qg.history_points(acc, home) + ([cur[acc]] if acc in cur else []) + live.get(acc, [])
        res[acc] = account_budget(acc, cfg, producer, pts, learnt, now, (running or {}).get(acc))
    return res


def cost_before_reset(b: dict, cost: float, minutes: float | None) -> float:
    """5 h part of a task's cost: adaptive mode = the share spent before the 5 h reset (cost × min(1, minutes left /
    task duration)), the rest falls on the next window; fixed mode = the whole cost. Capped at one window
    (window_room): a task estimated above a whole window still starts once the window is empty and nothing else is
    committed, instead of blocking the queue for good."""
    c5 = cost
    if b.get("reserve_mode") == "adaptive" and minutes and minutes > 0:
        c5 = cost * min(1.0, b["minutes_left"] / minutes)
    return min(c5, b.get("window_room", max(0.0, b["cap5"] - b["reserve"])))


def fits(b: dict, cost: float, minutes: float | None = None, weekly: bool = True) -> bool | None:
    """Does a task of `cost` points (lasting `minutes`) fit in the budget now? None if the budget is unknown. 5 h
    part: cost_before_reset ≤ room5 − committed. Weekly part (weekly=False: not tested, the levels decide it) strict:
    such a task waits for the weekly reset."""
    if not b.get("known"):
        return None
    c5 = cost_before_reset(b, cost, minutes)
    return c5 <= b["room5"] - b["committed"] + 1e-9 and (
        not weekly or cost <= b["room7"] - b["committed"] + 1e-9)


# ---------- texts ----------

def pts(x: float) -> str:
    return i18n.t("budget.pts", "∞" if x == math.inf else str(round(x)))


def _num_txt(x: float, nd: int = 2) -> str:
    t = f"{x:.{nd}f}"
    return t.replace(".", ",") if i18n.lang() == "fr" else t


def limit_txt(w: str) -> str:
    return i18n.t("budget.limite_5h") if w == "5h" else i18n.t("budget.limite_hebdo")


def ratio_txt(rt: dict) -> str:
    r, n = _num_txt(rt["r"]), rt.get("n", 0)
    if rt["source"] == "setting":
        return i18n.t("budget.ratio_reglage", r, n)
    if rt["source"] == "learnt":
        return i18n.t("budget.ratio_appris", r, n)
    return i18n.t("budget.ratio_defaut", r, n)


def cost_txt(est: dict) -> str:
    who = f"{est['family'] or '?'}/{est['effort']}"
    src = i18n.t("budget.cout_appris", est["n"]) if est["source"] == "learnt" else i18n.t("budget.cout_defaut")
    return i18n.t("budget.cout", who, pts(est["points"]), src)


def reserve_txt(b: dict) -> str:
    """« Réserve adaptative du Producer (désactivée) : 4 pts d'ici le reset 15:10 (…) ; courbe P90 … »."""
    r = b["reserve_adaptive"]
    state = i18n.t("budget.reserve_active") if b.get("reserve_mode") == "adaptive" else i18n.t("budget.reserve_off")
    src = (i18n.t("budget.reserve_apprise") if r["source"] == "learnt" else
           i18n.t("budget.reserve_mixte") if r["source"] == "mixed" else i18n.t("budget.reserve_defaut"))
    curve = " · ".join(f"{s} min {_num_txt(v, 1)}" for s, v in r["curve"])
    return i18n.t("budget.reserve", state, pts(r["points"]), qg.hm(b["resets5"]), _num_txt(r["need"], 1),
                  pts(r["floor"]), pts(r["max"]), round(r["pct"]), curve, src)


def short_text(b: dict) -> str:
    """One line: « Budget X : 42 pts de 5 h d'ici 16:00 (limite : hebdo) »."""
    if not b.get("known"):
        return i18n.t("budget.inconnu", b["account"], b.get("why") or "?")
    return i18n.t("budget.court", b["account"], pts(b["available"]), qg.hm(b["resets5"]), limit_txt(b["limit_now"]))


def text(b: dict, est: dict | None = None, sonnet: dict | None = None) -> str:
    """Full report of one account (tool `budget`)."""
    if not b.get("known"):
        return i18n.t("budget.inconnu", b["account"], b.get("why") or "?")
    r = b["ratio"]["r"]
    lines = [i18n.t("budget.ligne", b["account"], pts(b["available"]), qg.hm(b["resets5"]),
                    qg._pct(b["available"] * r), limit_txt(b["limit_now"]))]
    used7 = qg._pct(b["used7"]) if b["used7"] is not None else "?"
    lines.append(i18n.t("budget.etat", qg._pct(b["used5"]), qg._pct(b["cap5"]), used7, qg._pct(b["cap7"]),
                        pts(b["reserve"]), ratio_txt(b["ratio"])))
    if b["resets7"] is not None:
        lines.append(i18n.t("budget.total", qg.hm(b["resets7"]), pts(b["total"]), b["windows_left"],
                            limit_txt(b["limit_total"])))
    if b["committed"] > 0:
        lines.append(i18n.t("budget.engage", pts(b["committed"])))
    if b["velocity"] is not None:
        p7 = i18n.t("budget.proj7", qg._pct(b["proj7"]), qg.hm(b["resets7"])) if b["proj7"] is not None else ""
        lines.append(i18n.t("budget.vitesse", _num_txt(b["velocity"], 1), qg._pct(b["proj5"]), qg.hm(b["resets5"]), p7))
    if b.get("reserve_adaptive"):
        lines.append(reserve_txt(b))
    if est:
        ok = fits(b, est["points"], est.get("minutes"))
        line = cost_txt(est) + " " + (i18n.t("budget.passe") if ok else i18n.t("budget.passe_pas"))
        if not ok and sonnet and fits(b, sonnet["points"], sonnet.get("minutes")):
            line += " " + i18n.t("budget.avec_sonnet", pts(sonnet["points"]))
        lines.append(line)
    return "\n".join(lines)


def alert_text(b: dict, win: str) -> str:
    """Body of a projection alert (maestro-events)."""
    if win == "5h":
        return i18n.t("budget.alerte_5h", _num_txt(b["velocity"], 1), qg._pct(b["proj5"]), qg.hm(b["resets5"]),
                      qg._pct(b["cap5"]), qg._pct(b["used5"]))
    return i18n.t("budget.alerte_7d", _num_txt(b["velocity"], 1), qg._pct(b["proj7_5h"]), qg.hm(b["resets5"]),
                  qg._pct(b["cap7"]), qg._pct(b["used7"]))


def alerts(b: dict) -> list:
    """Windows whose projection crosses the limit while the usage is still under it: [(win, reset of the window
    that ends the projection)]. 5 h: proj5 ≥ cap5; weekly: proj7_5h (end of the current 5 h window) ≥ cap7."""
    if not b.get("known") or b.get("velocity") is None or b["velocity"] <= 0:
        return []
    res = []
    if b["used5"] < b["cap5"] <= b["proj5"]:
        res.append(("5h", b["resets5"]))
    if b["used7"] is not None and b["proj7_5h"] is not None and b["used7"] < b["cap7"] <= b["proj7_5h"]:
        res.append(("7d", b["resets5"]))
    return res
