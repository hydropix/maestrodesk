"""Registry of the "open loops": what waits for a decision from the Director.

The file ~/maestro/open-loops.json is written by Maestro, at its request by core.decision, and by the daily upkeep; this module reads it (web desk,
scheduled reminder) and never writes it. Format:
  {"_doc": "...", "items": [{"id", "project", "machine", "task_id", "question", "recommendation",
                              "asked_at": "YYYY-MM-DD", "status": "open|todo|done|dropped|dormant",
                              "last_reminded": "YYYY-MM-DD" | null,
                              "options": [{"label", "description", "image"?}] (optional; image = path of a
                                picture of the option on the task's machine, or "h:<relative>" under ~/.dispatch/files),
                              "recommended": index (0 = first) | letter | label (optional),
                              "freeze": {"account", "until"?, "since"?} (optional: freeze of an account),
                              "quota_override": same (optional: Director's override of the quota rule),
                              "constraint": true (optional: prohibition in force, shown first at startup),
                              "keep": true (optional: never put to sleep), "dormant_at" / "woken_at" (upkeep),
                              "explanations": [{"question", "answer", "at": "YYYY-MM-DD HH:MM"}] (optional: what the
                                Director asked about the decision and the answer, oldest first; docs/decision-explain.md),
                              "asked_again" (written by core.decision: question asked again after an answer),
                              "label" (short title), "chantier" (group key) + "chantier_titre" (its label),
                              "kind": "action" + "steps": ["..."] + "due" (optional: an `open` thing TO DO by the
                                Director, not a decision: desk window "To do", out of "To decide")}]}
`dormant`: forgotten `open` decision put to sleep by dispatch/registry_upkeep.py (docs/registry.md); out of the
pending view, reminders and the start-up context; woken = status set back to `open`.
"""
import datetime as dt
import json
import os
import re
import time
from pathlib import Path
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.dirname(_os.path.abspath(__file__))  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

PATH = Path(os.environ.get("MAESTRO_OPEN_LOOPS", Path.home() / "maestro/open-loops.json"))
QUOTA = Path(os.environ.get("DISPATCH_HOME", Path.home() / ".dispatch")) / "quota.json"
FIELDS = ("id", "project", "machine", "task_id", "question", "recommendation", "asked_at", "date", "last_reminded")
# Short texts added for the desk (grouping, To do window); absent = None
EXTRA = {"label": 120, "chantier": 80, "chantier_titre": 120, "due": 40}
MAX_TEXT = 4000
MAX_OPTIONS = 8
MAX_STEPS = 30
MAX_STEP = 4000  # characters of a step; beyond: a notice instead of the text (a cut command must never be copied)
MAX_IMAGE = 1000
MAX_EXPLANATIONS = 20  # the latest ones
ACTION = "action"


def options_of(it: dict, raw: bool = False) -> list[dict] | None:
    """Options proposed for a decision (desk: one button each), cleaned; None if none.
    `image` (picture of the option): never sent to the browser, only `has_image`; raw=True keeps the path
    (server side: GET /api/loop/image). The index of an option is its index in this cleaned list."""
    items = it.get("options")
    if not isinstance(items, list):
        return None
    res = []
    for o in items[:MAX_OPTIONS]:
        o = {"label": o} if isinstance(o, str) else o
        if isinstance(o, dict) and str(o.get("label") or "").strip():
            row = {"label": str(o["label"]).strip()[:300], "description": str(o.get("description") or "").strip()[:1000]}
            img = o.get("image")
            if isinstance(img, str) and img.strip() and len(img.strip()) <= MAX_IMAGE:
                if raw:
                    row["image"] = img.strip()
                else:
                    row["has_image"] = True
            res.append(row)
    return res or None


def steps_of(it: dict) -> list[str] | None:
    """Steps of an action item (`kind: "action"`), cleaned: non-empty strings; None if none. Nothing is lost silently:
    a step over MAX_STEP characters is replaced by a notice, steps after the MAX_STEPS-th by one last notice."""
    steps = [t for _, t in _steps(it)]
    res = [t if len(t) <= MAX_STEP else i18n.t("loops.etape_trop_longue", len(t), MAX_STEP) for t in steps[:MAX_STEPS]]
    if len(steps) > MAX_STEPS:
        res.append(i18n.t("loops.etapes_en_trop", len(steps) - MAX_STEPS, MAX_STEPS))
    return res or None


def steps_problems(it: dict) -> list[str]:
    """What steps_of cannot show of an action item, said to the Producer as soon as it writes (check-loops.sh)."""
    steps = _steps(it)
    res = [f"step {n} has {len(t)} characters ({MAX_STEP} max): the desk shows a notice instead of its text"
           for n, t in steps[:MAX_STEPS] if len(t) > MAX_STEP]
    if len(steps) > MAX_STEPS:
        res.append(f"{len(steps)} steps ({MAX_STEPS} max): the last {len(steps) - MAX_STEPS} are not shown")
    return res


def _steps(it: dict) -> list[tuple[int, str]]:
    """(position in `steps` from 1, whole cleaned text) of the non-empty steps."""
    raw = it.get("steps")
    return [(n, _step(s)) for n, s in enumerate(raw if isinstance(raw, list) else [], 1)
            if isinstance(s, (str, int, float)) and str(s).strip()]


def _step(s) -> str:
    """One line: spaces folded. Several lines (commands, ``` block): lines and indentation kept, line ends trimmed."""
    t = str(s).strip()
    if "\n" not in t and "\r" not in t:
        return " ".join(t.split())
    return "\n".join(line.rstrip() for line in t.splitlines())


def explanations_of(it: dict) -> list[dict]:
    """Explanations given on a decision, oldest first: [{question, answer, at}]; entries without an answer skipped."""
    raw = it.get("explanations")
    res = []
    for e in raw if isinstance(raw, list) else []:
        if isinstance(e, dict) and isinstance(e.get("answer"), str) and e["answer"].strip():
            res.append({"question": str(e.get("question") or "").strip()[:MAX_TEXT], "answer": e["answer"].strip()[:MAX_TEXT],
                        "at": str(e.get("at") or "").strip()[:40]})
    return res[-MAX_EXPLANATIONS:]


def explanations_problems(it: dict) -> list[str]:
    """What explanations_of cannot show, said to the Producer as soon as it writes (check-loops.sh)."""
    raw = it.get("explanations")
    if raw is None:
        return []
    if not isinstance(raw, list):
        return ["explanations must be a list of {question, answer, at}: the desk shows nothing"]
    res = []
    for n, e in enumerate(raw, 1):
        if not isinstance(e, dict) or not isinstance(e.get("answer"), str) or not e["answer"].strip():
            res.append(f"explanation {n} has no `answer` text: the desk does not show it")
        elif len(e["answer"].strip()) > MAX_TEXT:
            res.append(f"explanation {n} has {len(e['answer'].strip())} characters ({MAX_TEXT} max): the desk cuts it")
    return res


def is_action(it: dict) -> bool:
    """Thing to do by the Director (not a decision): `kind: "action"`."""
    return str(it.get("kind") or "").strip().lower() == ACTION


def parse_date(s):
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def asked_of(it: dict):
    """Day the question was asked: `asked_at`, otherwise `date` (form written by the Producer); both read as
    "YYYY-MM-DD", "YYYY-MM-DD HH:MM" or ISO ("YYYY-MM-DDTHH:MM..."). None if neither is readable."""
    for k in ("asked_at", "date"):
        d = parse_date(it.get(k))
        if d:
            return d
    return None


def asked_ts(it: dict):
    """Moment the question was asked (epoch), rank in "To decide" (docs/registry-desk.md): same field and forms as asked_of.
    Without a readable time: 00:00 of that day; without an offset: time of the host. None without a readable date."""
    for k in ("asked_at", "date"):
        day = parse_date(it.get(k))
        if not day:
            continue
        try:
            at = dt.datetime.fromisoformat(re.sub(r"[zZ]$", "+00:00", str(it[k]).strip()))
        except ValueError:
            at = dt.datetime.combine(day, dt.time())
        try:
            return at.timestamp()
        except (OverflowError, OSError, ValueError):
            return None
    return None


def open_items(today: dt.date | None = None, path: Path = PATH) -> list[dict]:
    """`open` items of the registry, oldest to newest, with `age_days`
    (days since asked_at, None if the date is unreadable). File missing or unreadable → []."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get("items") if isinstance(data, dict) else None
    today = today or dt.date.today()
    res = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict) or it.get("status") != "open":
            continue
        row = {k: (str(it[k])[:MAX_TEXT] if it.get(k) is not None else None) for k in FIELDS}
        asked = asked_of(it)
        row["age_days"] = (today - asked).days if asked else None
        row["asked_ts"] = asked_ts(it)
        for k, n in EXTRA.items():
            v = it.get(k)
            row[k] = " ".join(str(v).split())[:n] if isinstance(v, (str, int, float)) and str(v).strip() else None
        row["kind"] = ACTION if is_action(it) else None
        row["steps"] = steps_of(it) if row["kind"] else None
        row["options"] = options_of(it)
        row["explanations"] = [] if row["kind"] else explanations_of(it)
        row["asked_again"] = str(it["asked_again"])[:40] if it.get("asked_again") else None
        rec = it.get("recommended")
        row["recommended"] = rec if isinstance(rec, int) and not isinstance(rec, bool) else (str(rec)[:300] if rec else None)
        res.append(row)
    res.sort(key=lambda r: r["asked_at"] or r["date"] or "9999")
    return res


# ---------- answers given on the desk, read by core.decision (docs/decision-card.md) ----------

def _desk_items(home: Path, name: str):
    """`items` of a file of the desk, of each folder it may be in."""
    for folder in ("web", "files"):
        try:
            items = json.loads((home / folder / name).read_text(encoding="utf-8")).get("items")
        except (OSError, ValueError, AttributeError):
            continue
        if items:
            yield items


def desk_marks(home: Path) -> set[str]:
    """Keys (`l:<item>`, `t:<task>`) of the cards answered on the desk (web/answered.py)."""
    return {str(k) for items in _desk_items(home, "answered.json") for k in items}


def answer_on_its_way(home: Path, ids: set[str]) -> bool:
    """Is an answer naming one of these items or tasks still waiting for the end of the Producer's turn (web/answer_queue.py)?
    A request for an explanation is not an answer."""
    named = re.compile(r"(?<![\w.#-])(?:" + "|".join(map(re.escape, sorted(ids))) + r")(?![\w#-])")
    texts = [str(x.get("text") or "") for items in _desk_items(home, "answer-queue.json") for x in items if isinstance(x, dict)]
    return any(named.search(t) and not any(m in t.split("\n", 1)[0] for m in i18n.forms("explain")) for t in texts)


# ---------- account freezes (docs/quota.md) ----------

LIVE = ("open", "todo")
WINDOWS = {"5h": ("five_hour", 5 * 3600), "7d": ("seven_day", 7 * 86400)}
SLACK = 15 * 60  # the API's resetsAt may be rounded (frictions 2026-12-08: 17:10 read, 17:18 expected)


def load_items(path: Path = PATH, tries: int = 3) -> list[dict] | None:
    """Registry items; None if unreadable (missing = []: no freeze possible).
    A write in progress makes the JSON invalid for a moment: re-read up to `tries` times."""
    for n in range(tries):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            items = data.get("items") if isinstance(data, dict) else None
            return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else None
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            if n + 1 < tries:
                time.sleep(0.2)
    return None


def load_quota(path: Path = QUOTA) -> dict:
    try:
        return (json.loads(path.read_text(encoding="utf-8")).get("accounts") or {})
    except (OSError, ValueError, AttributeError):
        return {}


def parse_time(s) -> float | None:
    """"YYYY-MM-DD HH:MM" (or "YYYY-MM-DDTHH:MM", local time) → epoch; date alone = 00:00."""
    m = re.fullmatch(r"\s*(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2}):(\d{2}))?\s*", str(s or ""))
    if not m:
        return None
    try:
        d = dt.date.fromisoformat(m[1])
        return dt.datetime(d.year, d.month, d.day, int(m[2] or 0), int(m[3] or 0)).timestamp()
    except ValueError:
        return None


def _hm(t: float) -> str:
    lt, now = time.localtime(t), time.localtime()
    return time.strftime("%H:%M" if lt[:3] == now[:3] else "%d/%m %H:%M", lt)


def account_matches(spec: str, account: str | None) -> bool:
    """Frozen account `spec` (exact name or fragment, case-insensitive: "perso") ↔ account of a machine.
    A fragment that designates several accounts freezes them all (caution)."""
    spec, account = str(spec or "").strip().lower(), str(account or "").strip().lower()
    return bool(spec and account and spec in account)


def freeze_of(it: dict, quota: dict | None = None, now: float | None = None) -> dict | None:
    """Freeze carried by a registry item, evaluated: None if the item carries none (or is closed); otherwise
    {id, account, active, until (text), why (text), problem (text or "")}.
    Lifting: item done / dropped or `freeze` removed (by hand); `until` "reset 5h|7d" = a quota window
    restarted after `since` (quota.json); `until` "YYYY-MM-DD HH:MM" = time passed; without `until`:
    by hand only."""
    fz = it.get("freeze")
    if not fz or it.get("status") not in LIVE:
        return None
    fz = {"account": fz} if isinstance(fz, str) else fz if isinstance(fz, dict) else {}
    now = time.time() if now is None else now
    acc = str(fz.get("account") or "").strip()
    until = str(fz.get("until") or "").strip()
    since = parse_time(fz.get("since"))
    res = {"id": it.get("id", "?"), "account": acc, "active": True, "until": i18n.t("loops.levee_a_la_main"), "why": "",
           "problem": ""}
    if not acc:
        res["problem"] = i18n.t("loops.freeze_account_manquant_ce_gel_ne")
        res["active"] = False
        return res
    m = re.fullmatch(r"reset\s+(5h|7d)", until, re.I)
    if m:
        key, length = WINDOWS[m[1].lower()]
        res["until"] = f"reset {m[1].lower()}"
        if since is None:
            res["problem"] = i18n.t("loops.freeze_since_manquant_aaaa_mm_jj")
            return res
        q = next((v for k, v in (quota or {}).items() if account_matches(acc, k)), None) or {}
        r = (q.get(key) or {}).get("resets")
        done_at = None
        if r and since < r <= now:
            done_at = r                      # reset known, passed since the freeze
        elif r and r - length > since + SLACK:
            done_at = r - length             # current window started after the freeze
        elif now >= since + length:
            done_at = since + length         # any window open at the time of the freeze is over
        if done_at:
            res["active"], res["why"] = False, i18n.t("loops.leve_reset_passe", m[1].lower(), _hm(done_at))
        elif r and r > now:
            res["until"] += (" " + i18n.t("loops.prevu", _hm(r)))
        return res
    if until:
        t = parse_time(until)
        if t is None:
            res["problem"] = i18n.t("loops.freeze_until_illisible_levee_a_la", repr(until))
            return res
        res["until"] = _hm(t)
        if now >= t:
            res["active"], res["why"] = False, i18n.t("loops.leve_passe", _hm(t))
    return res


def freezes(items: list[dict] | None = None, quota: dict | None = None, now: float | None = None) -> list[dict]:
    """Freezes declared in the registry (active or lifted automatically), in registry order."""
    items = load_items() if items is None else items
    quota = load_quota() if quota is None else quota
    return [f for f in (freeze_of(i, quota, now) for i in items or []) if f]


def overrides(items: list[dict] | None = None, quota: dict | None = None, now: float | None = None) -> list[dict]:
    """Quota overrides (`quota_override`, same shape and same lifting as `freeze`: docs/quota.md):
    the Director's decision to launch despite an account's quota level."""
    items = load_items() if items is None else items
    quota = load_quota() if quota is None else quota
    res = []
    for it in items or []:
        if it.get("quota_override"):
            f = freeze_of({**it, "freeze": it["quota_override"]}, quota, now)
            if f:
                res.append(f)
    return res
