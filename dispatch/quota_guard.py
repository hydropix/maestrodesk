"""Caution rule on the quota of Claude accounts (docs/quota.md). No token, no network.

Level of each account (green < caution < tight < cap) from the real usage compared with the goal point of the desk
gauge (share of the window already elapsed, web/static/app.js `win().pace`) and a cap, depending on the account
role: "prioritaire" (the Producer's account: reserve, strict rules) or "secondaire" (5 h window usable
to the end). Points: history `quota-history.jsonl`, `quota.json`, and last `rate_limit_event` of recent task
streams. Used by dispatch (core.quota_route, re-read on each call) and by maestro-events (Web Push alert).
"""
import json
import os
import time
from pathlib import Path
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.dirname(_os.path.abspath(__file__))  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

HOME = Path(os.environ.get("DISPATCH_HOME", Path.home() / ".dispatch"))
LEVELS = ("vert", "prudence", "tendu", "plafond")
# window: (API key, length s, look-back s, minimum gap between two points s); the slope is informative only
WINDOWS = {"5h": ("five_hour", 5 * 3600, 30 * 60, 5 * 60), "7d": ("seven_day", 7 * 86400, 6 * 3600, 3600)}
ROLES = ("prioritaire", "secondaire")
# Thresholds per role and window (% points): cap = ceiling; caution / tight = lead over the goal (usage − share
# elapsed of the window) from which that level applies (None = never); near = tight from cap − near
# (None = never). config.json "quota_accounts" {account: {"role": …, "5h": {…}, "7d": {…}}} replaces them.
POLICY = {
    "prioritaire": {"5h": {"cap": 85, "prudence": 10, "tendu": 20, "near": 10},
                    "7d": {"cap": 92, "prudence": 10, "tendu": 20, "near": 5}},
    "secondaire": {"5h": {"cap": 98, "prudence": None, "tendu": None, "near": None},
                   "7d": {"cap": 98, "prudence": 10, "tendu": 20, "near": None}},
}
STALE = 45 * 60          # last point older than that: level unknown (never blocking)
SLACK = 15 * 60          # resetsAt rounded by the API: same window within 15 min
LIVE_AGE = 45 * 60       # task stream read if it moved less than that ago
TAIL = 512 * 1024        # bytes read at the end of a file (history, stream)
CAP_PRUDENCE = 2         # tasks running at most on an account in caution
# Hard limit (survival mode, Director 2026-12-08; 7 d window added 2026-12-15): 5 h or 7 d window of the Producer's
# account ≥ this threshold → nothing starts on that account (even with an override), running tasks cut and put back
# in the queue. config.json "quota_survival" (number, %; 0 = disabled) replaces it; "quota_survival_7d" for the 7 d.
SURVIVAL_DEFAULT = 95
SURVIVAL_START_DEFAULT = 90  # "no more starts" threshold (config.json "quota_survival_start", 0 = disabled)
SURVIVAL_FRESH = 20 * 60  # s: only readings newer than that count (never cut on stale data)
SURVIVAL_RESET_MARGIN = 120  # s: reset imminent → no point cutting


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _tail_lines(path: Path, size: int = TAIL) -> list[str]:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            n = f.tell()
            f.seek(max(0, n - size))
            data = f.read()
    except OSError:
        return []
    lines = data.decode("utf-8", "replace").splitlines()
    return lines[1:] if n > size else lines  # 1st line cut


def _point(at, wins: dict) -> dict | None:
    """{at, five_hour: (used, resets), seven_day: (…)}; used in 0–1."""
    p = {"at": at}
    for key in ("five_hour", "seven_day"):
        w = wins.get(key) or {}
        u, r = _num(w.get("used", w.get("utilization"))), _num(w.get("resets", w.get("resetsAt")))
        if u is not None and r is not None:
            p[key] = (float(u), float(r))
    return p if _num(at) and len(p) > 1 else None


def history_points(account: str, home: Path | None = None) -> list[dict]:
    res = []
    for line in _tail_lines((home or HOME) / "quota-history.jsonl"):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("account") == account:
            p = _point(d.get("at"), d)
            if p:
                res.append(p)
    return res


def current_points(home: Path | None = None) -> dict:
    """quota.json → {compte: point}."""
    try:
        accs = json.loads(((home or HOME) / "quota.json").read_text(encoding="utf-8")).get("accounts") or {}
    except (OSError, ValueError, AttributeError):
        return {}
    res = {}
    for acc, v in accs.items():
        p = _point((v or {}).get("at"), v or {}) if isinstance(v, dict) else None
        if p:
            res[acc] = p
    return res


def live_points(account_of_machine, now: float, home: Path | None = None) -> dict:
    """Last rate_limit_event of task streams modified in the last 45 min → {account: [points]}. The event has
    no time: the point is dated by the mtime, so a reading made long ago may look recent (see current_reading)."""
    res = {}
    tasks = (home or HOME) / "tasks"
    try:
        dirs = list(tasks.iterdir())
    except OSError:
        return res
    for d in dirs:
        out = d / "out.json"
        try:
            mt = out.stat().st_mtime
        except OSError:
            continue
        if now - mt > LIVE_AGE:
            continue
        try:
            machine = json.loads((d / "meta.json").read_text(encoding="utf-8")).get("machine")
        except (OSError, ValueError, AttributeError):
            continue
        acc = account_of_machine(machine)
        if not acc:
            continue
        for line in reversed(_tail_lines(out)):
            if '"rate_limit_event"' not in line:
                continue
            try:
                w = (json.loads(line).get("rate_limit_info") or {}).get("unifiedWindows") or {}
            except (ValueError, AttributeError):
                continue
            p = _point(mt, w)
            if p:
                res.setdefault(acc, []).append(p)
                break
    return res


def policy(account: str, cfg: dict, producer: str) -> dict:
    """Role and thresholds of an account: {"role", "5h": {cap, prudence, tendu, near}, "7d": {…}}. config.json
    "quota_accounts": key = account name (else fragment, case-insensitive); "role" prioritaire|secondaire (default:
    prioritaire for the Producer's account, secondaire otherwise); "5h" / "7d": thresholds replaced one by one."""
    spec = {}
    accs = cfg.get("quota_accounts") or {}
    if isinstance(accs, dict):
        spec = accs.get(account) if isinstance(accs.get(account), dict) else next(
            (v for k, v in accs.items() if isinstance(v, dict) and str(k).strip().lower() in account.lower()), {})
    role = spec.get("role") if spec.get("role") in ROLES else ("prioritaire" if account == producer else "secondaire")
    res = {"role": role}
    for w in WINDOWS:
        base = dict(POLICY[role][w])
        over = spec.get(w) if isinstance(spec.get(w), dict) else {}
        for k in base:
            if k in over and (over[k] is None or _num(over[k]) is not None):
                base[k] = None if over[k] is None else float(over[k])
        res[w] = base
    return res


def current_reading(pts: list[tuple], now: float) -> tuple[tuple, list[tuple]]:
    """(reading that counts, earlier points of its window) among the (at, used, resets) of one window type, not empty.
    `at` may be later than the real reading (live_points), so the latest point is not always the right one: a window
    still running wins over a finished one, the latest reset over another; within the window, the highest usage read
    less than STALE ago (usage only goes up; bounded so that a usage lowered before the reset is seen). No such
    reading: the last point of a running window, else the last one (the caller sees it is too old or over)."""
    live = [p for p in pts if p[2] > now and now - p[0] <= STALE]
    if live:
        reset = max(p[2] for p in live)
        best = max((p for p in live if reset - p[2] <= SLACK), key=lambda p: (p[1], p[0]))
    else:
        best = max([p for p in pts if p[2] > now] or pts)
    before, top = [], 0.0
    for p in sorted(p for p in pts if abs(p[2] - best[2]) <= SLACK and p[0] < best[0]):
        if p[1] >= top:  # below an earlier point: an old reading dated too late
            before.append(p)
            top = p[1]
    return best, before


def window_state(points: list[dict], win: str, pol: dict, now: float) -> dict:
    """Level of a window. points: all those of the account (any order); pol: thresholds of the window (policy()[win]).
    Returns {level, used, resets, goal (goal point = % of the window elapsed, like the desk gauge),
    ahead (used − goal), rate (%/min or None, informative), cap, why, known}."""
    key, length, back, gap = WINDOWS[win]
    cap = pol["cap"]
    pts = sorted((p["at"], *p[key]) for p in points if key in p)
    res = {"win": win, "level": "vert", "used": None, "resets": None, "goal": None, "ahead": None, "rate": None,
           "cap": cap, "why": "", "known": False, "rule": ""}
    if not pts:
        res["why"] = i18n.t("quota.aucun_releve")
        return res
    (at, u, r), before = current_reading(pts, now)
    if now - at > STALE:
        res["why"] = i18n.t("quota.releve_vieux_de_min", round((now - at) / 60))
        return res
    if r <= now:  # the window of the last reading is over: new window, unknown but fresh
        res.update(known=True, used=0.0, why=i18n.t("quota.fenetre_reinitialisee_depuis_le_dernier_"))
        return res
    used = u * 100
    goal = min(100.0, max(0.0, 100 * (1 - (r - now) / length)))
    ahead = used - goal
    res.update(known=True, used=used, resets=r, goal=goal, ahead=ahead)
    same = [(t, uu) for t, uu, _ in before if at - back <= t <= at - gap]
    if same:
        res["rate"] = max((u - uu) * 100 / ((at - t) / 60) for t, uu in (same[0], same[-1]))
    over = i18n.t("quota.objectif_points", _pct(used), _pct(goal), round(ahead))
    # rule: which threshold set the level ("cap", "near": absolute, replaced by the adaptive reserve of the
    # Producer, docs/quota-budget.md#adaptive-reserve; "ahead": lead over the goal)
    if used >= cap:
        res["level"], res["why"], res["rule"] = "plafond", i18n.t("quota.plafond", _pct(used), _pct(cap)), "cap"
    elif pol.get("near") is not None and used >= cap - pol["near"]:
        res["level"], res["why"] = "tendu", i18n.t("quota.proche_du_plafond", _pct(used), _pct(cap - pol['near']), _pct(cap))
        res["rule"] = "near"
    elif pol.get("tendu") is not None and ahead >= pol["tendu"]:
        res["level"], res["why"], res["rule"] = "tendu", over, "ahead"
    elif pol.get("prudence") is not None and ahead >= pol["prudence"]:
        res["level"], res["why"], res["rule"] = "prudence", over, "ahead"
    return res


def ahead_level(w: dict, pol: dict) -> str:
    """Level of a window from its lead over the goal alone (the cap / near rules left aside): used when the adaptive
    reserve replaces the ceiling of the Producer's 5 h window (docs/quota-budget.md#adaptive-reserve)."""
    a = w.get("ahead")
    if a is None:
        return "vert"
    if pol.get("tendu") is not None and a >= pol["tendu"]:
        return "tendu"
    if pol.get("prudence") is not None and a >= pol["prudence"]:
        return "prudence"
    return "vert"


def account_state(account: str, points: list[dict], pol: dict, now: float) -> dict:
    wins = {w: window_state(points, w, pol[w], now) for w in WINDOWS}
    worst = max(wins.values(), key=lambda s: LEVELS.index(s["level"]))
    known = any(s["known"] for s in wins.values())
    return {"account": account, "role": pol.get("role", ""), "level": worst["level"], "worst": worst["win"],
            "known": known, "windows": wins}


def states(cfg: dict, producer: str, now: float | None = None, home: Path | None = None) -> dict:
    """{account: account_state} for each known account (machines of config.json + readings)."""
    now = time.time() if now is None else now
    machines = cfg.get("machines") or {}

    def account_of_machine(name):
        m = machines.get(name) or {}
        return m.get("account") or (producer if m.get("transport") == "local" else None)

    cur = current_points(home)
    live = live_points(account_of_machine, now, home)
    accounts = {a for a in (account_of_machine(n) for n in machines) if a} | set(cur) | set(live)
    res = {}
    for acc in sorted(accounts):
        pts = history_points(acc, home) + ([cur[acc]] if acc in cur else []) + live.get(acc, [])
        res[acc] = account_state(acc, pts, policy(acc, cfg, producer), now)
    return res


def _setting(cfg: dict, key: str, default: float) -> float:
    v = cfg.get(key, default)
    return float(v) if _num(v) is not None else float(default)


def survival_threshold(cfg: dict, win: str = "5h") -> float:
    """Cut threshold of a window (%, 0 = disabled). 7 d: config.json "quota_survival_7d", else that of the 5 h."""
    thr5 = _setting(cfg, "quota_survival", SURVIVAL_DEFAULT)
    return thr5 if win == "5h" else _setting(cfg, "quota_survival_7d", thr5)


def survival_start_threshold(cfg: dict, win: str = "5h") -> float:
    """Threshold at which starts are blocked (≤ cut threshold). 7 d: "quota_survival_start_7d", else that of the 5 h."""
    v = _setting(cfg, "quota_survival_start", SURVIVAL_START_DEFAULT)
    if win != "5h":
        v = _setting(cfg, "quota_survival_start_7d", v)
    thr = survival_threshold(cfg, win)
    return min(v, thr) if thr > 0 else v


def survival(cfg: dict, producer: str, now: float | None = None, home: Path | None = None) -> dict:
    """Hard limit of the Producer's account, on its 5 h AND 7 d windows: {blocked (≥ 90%: no more starts), active
    (≥ 95%: in addition, running tasks are cut), win (window that blocks: "5h" | "7d"), used (%), resets, at,
    threshold, start, why}. Several windows over a threshold: the cut wins over the block, then the latest reset
    (the one that lasts). Nothing blocked: fields of the 5 h window.
    A window counts only on a reading less than 20 min old (quota.json, history or stream of a task of the account)
    whose window is not over; several readings: the highest (within a window, usage only goes up).
    quota.json missing, unreadable or stale → inactive."""
    now = time.time() if now is None else now
    res = {"active": False, "blocked": False, "win": "5h", "used": None, "resets": None, "at": None,
           "threshold": survival_threshold(cfg), "start": survival_start_threshold(cfg), "account": producer, "why": ""}
    wins = [w for w in WINDOWS if survival_threshold(cfg, w) > 0 or survival_start_threshold(cfg, w) > 0]
    if not wins:
        res["why"] = i18n.t("quota.limite_dure_desactivee")
        return res
    machines = cfg.get("machines") or {}

    def account_of_machine(name):
        m = machines.get(name) or {}
        return m.get("account") or (producer if m.get("transport") == "local" else None)

    pts = history_points(producer, home) + live_points(account_of_machine, now, home).get(producer, [])
    cur = current_points(home).get(producer)
    if cur:
        pts.append(cur)
    found, calm = [], []
    for w in wins:
        key = WINDOWS[w][0]
        thr, start = survival_threshold(cfg, w), survival_start_threshold(cfg, w)
        fresh = [(p[key][0] * 100, p[key][1], p["at"]) for p in pts
                 if key in p and now - p["at"] <= SURVIVAL_FRESH and p[key][1] > now + SURVIVAL_RESET_MARGIN]
        if not fresh:
            continue
        used, resets, at = max(fresh)
        st = {"win": w, "used": used, "resets": resets, "at": at, "threshold": thr, "start": start}
        if thr > 0 and used >= thr:
            found.append((2, resets, {**st, "active": True, "blocked": True, "why": i18n.t(
                "quota.limite_dure_reset", producer, w, _pct(used), _pct(thr), hm(resets))}))
        elif start > 0 and used >= start:
            found.append((1, resets, {**st, "blocked": True, "why": i18n.t(
                "quota.plus_aucun_depart_reset", producer, w, _pct(used), _pct(start), hm(resets))}))
        else:
            calm.append((st, f"{w} {_pct(used)} < {_pct(start if start > 0 else thr)}"))
    if found:
        res.update(max(found, key=lambda x: x[:2])[2])
    elif calm:
        res.update({k: v for k, v in calm[0][0].items()})
        res["why"] = i18n.t("quota.separateur").join(t for _, t in calm)
    else:
        res["why"] = i18n.t("quota.aucun_releve_recent_20_min_de")
    return res


# ---------- textes ----------

def hm(t: float) -> str:
    lt, now = time.localtime(t), time.localtime()
    return time.strftime("%H:%M" if lt[:3] == now[:3] else "%d/%m %H:%M", lt)


def _pct(x: float) -> str:
    return f"{round(x)} %"


def _rate(r: float) -> str:
    t = f"{r:+.1f} %/min"
    return t.replace(".", ",") if i18n.lang() == "fr" else t


def window_text(s: dict) -> str:
    if not s["known"]:
        return i18n.t("quota.fenetre_inconnue", s['win'], s['why'])
    if s["resets"] is None:
        return i18n.t("quota.reinitialise", s['win'])
    rate = f", {_rate(s['rate'])}" if s["rate"] is not None and s["rate"] > 0 else ""
    return i18n.t("quota.fenetre_objectif_reset", s['win'], _pct(s['used']), _pct(s['goal']), rate, hm(s['resets']))


def state_text(st: dict) -> str:
    """« Work : vert — 5h 51 % (objectif 82 %, +0,6 %/min), reset 13:10 ; 7d 35 % (objectif 64 %), reset … »."""
    wins = st["windows"]
    if not st["known"]:
        return i18n.t("quota.compte_quota_inconnu", st['account'], wins['5h']['why'])
    return i18n.t("quota.compte_niveau", st['account'], st['level'], i18n.t("quota.separateur").join(window_text(wins[w]) for w in WINDOWS))
