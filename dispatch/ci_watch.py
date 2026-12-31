"""Watch on the CI of one branch on GitHub (docs/ci-watch.md): wakes the Producer when it stays red. No Claude token.

Called by events.py at each run; asks GitHub at most every `ci_watch_minutes`: `GET /repos/<repo>/actions/runs` of the pushes
on the branch (no authentication). Off while the setting `ci_watch` is empty. What it knows is in state["ci"] of the watcher:
  key        "<repo>@<branch>": another value starts afresh
  status     green | red | pending (a run has not ended) | unknown (GitHub did not answer, or no verdict); `why` if unknown
  since      start of `status`;  known: last status other than unknown;  next_at: next request
  red_since  first red of the episode, kept while pending or unknown, removed by a green
  alerted    this episode was reported
Pure module (stdlib and i18n).
"""
import datetime as dt
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import i18n

API = "https://api.github.com"
TIMEOUT = 10  # s
MAX_BODY = 8 * 1024 * 1024
RUNS = 20  # runs asked for, about 15 KB each
MIN_EVERY = 5  # min: GitHub allows 60 requests per hour and address without authentication, shared with the update check
MAX_WAIT = 3600  # s: longest wait asked by GitHub that is followed
STUCK = 6 * 3600  # s: a run not ended after that (waiting for an approval…) no longer hides the previous one
BAD = ("failure", "timed_out", "startup_failure")  # cancelled, skipped, neutral… say nothing: the run before decides
TARGET = re.compile(r"([A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100})(?:@((?!.*\.\.)[A-Za-z0-9._/-]{1,200}))?")


def target(value):
    """"owner/name[@branch]" → (repo, branch), main by default; None if it cannot be read."""
    m = TARGET.fullmatch(str(value).strip())
    return (m.group(1), m.group(2) or "main") if m else None


def _epoch(text, default):
    try:
        return dt.datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return default


def fetch(repo, branch, now):
    """→ (runs, None, None), or (None, reason, time before which GitHub must not be asked again or None)."""
    q = urllib.parse.urlencode({"branch": branch, "event": "push", "per_page": RUNS, "exclude_pull_requests": "true"})
    req = urllib.request.Request(f"{API}/repos/{repo}/actions/runs?{q}",
                                 headers={"User-Agent": "MaestroDesk", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            runs = json.loads(r.read(MAX_BODY))["workflow_runs"]
            if not isinstance(runs, list):
                raise TypeError
            return runs, None, None
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            wait, reset = (int(h) if h.isdigit() else 0 for h in (e.headers.get(k) or "" for k in ("Retry-After", "X-RateLimit-Reset")))
            return None, f"GitHub {e.code}: rate limited or refused", min(max(now + wait, reset), now + MAX_WAIT)
        return None, f"GitHub {e.code}" + (": repository not found or private" if e.code == 404 else ""), None
    except OSError as e:  # URLError, timeout
        return None, f"GitHub unreachable: {getattr(e, 'reason', None) or e}"[:200], None
    except Exception as e:  # noqa: BLE001  (cut answer, not JSON, other shape: never a verdict)
        return None, f"GitHub: unexpected answer ({type(e).__name__})", None


def judge(runs, now):
    """→ (status, red runs). For each workflow, its latest run that says something decides."""
    seen = {}
    runs = [r for r in runs if isinstance(r, dict) and isinstance(r.get("run_number"), int) and isinstance(r.get("id"), int)]
    for r in sorted(runs, key=lambda r: -r["run_number"]):
        wf = r.get("workflow_id")
        if wf in seen:
            continue
        if r.get("status") != "completed":
            if now - _epoch(r.get("run_started_at") or r.get("created_at"), now) < STUCK:
                seen[wf] = ("pending", r)
        elif r.get("conclusion") in BAD:
            seen[wf] = ("red", r)
        elif r.get("conclusion") == "success":
            seen[wf] = ("green", r)
    kinds = {k for k, _ in seen.values()}
    status = next((k for k in ("pending", "red", "green") if k in kinds), "unknown")
    return status, [r for k, r in seen.values() if k == "red"]


def _withdraw(state):
    """Removes the alert not delivered yet. → True if there was one."""
    pending = state.get("pending") or []
    keep = [e for e in pending if e.get("kind") != "ci"]
    if len(keep) == len(pending):
        return False
    state["pending"] = keep
    return True


def check(state, now, get, log):
    """One run. get(key): setting; log(entry): journal of the watcher. Queues at most one alert per red episode."""
    value = str(get("ci_watch") or "").strip()
    if not value:
        if state.pop("ci", None):
            _withdraw(state)
        return
    where = target(value)
    key = "@".join(where) if where else value
    mem = state.get("ci") or {}
    if mem.get("key") != key:
        _withdraw(state)
        mem = state["ci"] = {"key": key}
    if now < mem.get("next_at", 0):
        return
    every = max(MIN_EVERY, get("ci_watch_minutes")) * 60
    mem["next_at"] = now + every  # before anything that may fail
    runs, why, not_before = fetch(*where, now) if where else (None, "setting ci_watch unreadable, expected owner/name[@branch]", None)
    status, red = judge(runs, now) if runs is not None else ("unknown", [])
    if runs is not None and status == "unknown":
        why = "no finished run of a push on this branch"
    mem["next_at"] = max(now + every, not_before or 0)
    mem["checked"] = now
    if status != mem.get("status"):
        mem.update(status=status, since=now)
        log({"ci": key, "status": status, **({"why": why} if why else {})})
    mem["why"] = why
    if status == "unknown":
        return  # nothing learnt: the episode, and an alert already queued, stay as they are
    mem["known"] = status
    if status != "red" and _withdraw(state):
        mem["alerted"] = False  # repaired, or perhaps about to be, before the Producer was told
    if status == "green":
        mem.pop("red_since", None)
        mem["alerted"] = False
    if status == "red":
        mem.setdefault("red_since", min(now, *(_epoch(r.get("updated_at"), now) for r in red)))
        left = mem["red_since"] + get("ci_watch_red_minutes") * 60 - now
        if mem.get("alerted"):
            return
        if left > 0:
            mem["next_at"] = min(mem["next_at"], now + max(left, 60))
            return
        mem["alerted"] = True
        state.setdefault("pending", []).append({"kind": "ci", "id": "ci", "why": _alert(where, red, mem, now), "queued": now})
        log({"event": "ci", "id": "ci", "why": key, "runs": [r["id"] for r in red]})


def _alert(where, red, mem, now):
    """Text of the alert. Name of a workflow and commit come from the repository: reduced to plain characters."""
    repo, branch = where
    rows = [i18n.tp("evt.ci_execution", re.sub(r"[^\w .-]", "", str(r.get("name")))[:40],
                    re.sub(r"[^0-9a-f]", "", str(r.get("head_sha")))[:9], f"https://github.com/{repo}/actions/runs/{r['id']}") for r in red]
    return i18n.tp("evt.ci_rouge", repo, branch, round((now - mem["red_since"]) / 60), " ; ".join(rows))


def message(events):
    """Lines of the Producer's message for these alerts."""
    return [f"- {e['why']}" for e in events] + [i18n.tp("evt.ci_consigne")]


def describe(state):
    """Line of `events.py --check`, None if the watch is off or never ran."""
    mem = state.get("ci") or {}
    if not mem.get("status"):
        return None
    names = {"green": i18n.t("evt.ci_green"), "red": i18n.t("evt.ci_red"), "pending": i18n.t("evt.ci_pending"),
             "unknown": i18n.t("evt.ci_unknown")}
    at = lambda t: time.strftime("%d/%m %H:%M", time.localtime(t))  # noqa: E731
    line = i18n.t("evt.ci_etat", mem["key"], names[mem["status"]], at(mem["since"]), at(mem["checked"]))
    if mem["status"] == "unknown":
        line += " " + i18n.t("evt.ci_inconnu_detail", mem.get("why"), names[mem.get("known", "unknown")])
    return line
