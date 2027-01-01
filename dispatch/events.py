#!/usr/bin/env python3
"""maestro-events: permanent watcher of Maestro's subscriptions (docs/events.md). No Claude token.

The `todo` / `open` items of the registry ~/maestro/open-loops.json may carry a `when` condition.
Every 15 s, this service only re-reads the files already written by dispatch and by the probes
(tasks, metrics.json, quota.json, registry), evaluates the conditions and, when one **becomes** true
(held `for`), notifies:
  - Maestro: "[event] …" message pasted into its tmux session (same channel as the desk), only
    if it is idle, the Director is not typing in the desk and no session cleanup is in progress;
    grouping 30 s, at most 6 wake-ups per hour;
  - the Director: Web Push notification (`notify: push|both`), outside quiet hours.
It never writes the registry: its state goes in ~/.dispatch/events/ (state.json, events.jsonl, alive).

  events.py            loop (maestro-events service)
  events.py --check    evaluates once and prints each subscription (nothing sent, nothing written);
                       the address of the desk comes from the setting of the service (service_env)
"""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import ci_watch  # noqa: E402  (CI of a branch on GitHub)
import core  # noqa: E402  (read_meta, read_output, question_of ; DISPATCH_HOME)
import guard  # noqa: E402  (frame of a text written by a task)
import modules  # noqa: E402  (optional modules: their `events` entry adds condition atoms)
import open_loops  # noqa: E402
import producer_watch  # noqa: E402  (instructions, settings and hooks of the Producer)
import quota_guard  # noqa: E402
import tmuxscreen  # noqa: E402  (Claude Code menu left open on the Producer's screen)
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.dirname(_os.path.abspath(__file__))  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

HOME = core.HOME
if "TMUX_TMPDIR" not in os.environ and os.path.isdir("/run/maestro-tmux"):
    os.environ["TMUX_TMPDIR"] = "/run/maestro-tmux"  # Maestro's socket (maestro.service), also for --check
EV = HOME / "events"
STATE, LOG, ALIVE, SEND_LOCK = EV / "state.json", EV / "events.jsonl", EV / "alive", EV / "send.lock"
METRICS, QUOTA = HOME / "metrics.json", HOME / "quota.json"
LOOPS = open_loops.PATH
TRANSCRIPTS = Path(os.environ.get("MAESTRO_TRANSCRIPTS", Path.home() / ".claude/projects/-home-maestro-maestro"))
TMUX = ["tmux", "-L", os.environ.get("MAESTRO_TMUX_SOCKET", "maestro")]
TARGET = os.environ.get("MAESTRO_TMUX_TARGET", "maestro")
BUREAU = os.environ.get("MAESTRO_EVENTS_BUREAU", "").rstrip("/")  # ex. http://100.64.0.1:8740
BUREAU_HOST = os.environ.get("MAESTRO_EVENTS_BUREAU_HOST", "homelab:8740")
SEND = os.environ.get("MAESTRO_EVENTS_SEND", "off").strip().lower() == "on"
QUIET_HOURS = os.environ.get("MAESTRO_QUIET_HOURS", "22-8")

TAG = i18n.marker("event")  # "[événement]" / "[event]" (i18n.MARKERS), language of the lang setting
INTERVAL = int(os.environ.get("MAESTRO_EVENTS_INTERVAL", "15"))  # s between two runs
GATHER = int(os.environ.get("MAESTRO_EVENTS_GATHER", "30"))      # s of grouping after a first trigger
MAX_WAKES = int(os.environ.get("MAESTRO_EVENTS_MAX_WAKES", "6"))  # Maestro wake-ups per sliding hour
QUIET = int(os.environ.get("MAESTRO_EVENTS_QUIET", "30"))         # s of Maestro calm before writing
QUIET_AFTER_USER = 120  # … if the Director spoke in the last 10 minutes (he may be about to answer)
USER_RECENT = 600
TYPING_RECENT = 120      # s since the last keystroke in the desk's input area
RETRY_AFTER = 300        # s before retrying after a failed send
STALE = {"metrics": 180, "quota": 45 * 60}  # beyond that: stale data → condition unknown
QUIET_CPU = float(os.environ.get("MAESTRO_EVENTS_QUIET_CPU", "15"))  # max CPU % for "quiet"
QUIET_GPU = 10.0
SEEN = os.environ.get("MAESTRO_EVENTS_SEEN", "30m")  # "director at|on": desk activity older than that → false
SURVIVAL_EVERY = 30      # s between two hard-limit checks (survival mode, docs/quota.md)
QUOTA_EVERY = 60         # s between two quota-level computations (push alert, docs/quota.md)
WATCH_EVERY = 60         # s between two looks at the Producer's instructions, settings and hooks (docs/guards.md)
WATCH_RETRY = 3600       # … before a report that reached no device is sent again
NUDGE_EVERY = 60         # s between two delegation-reminder passes (docs/subagents.md#delegation-signals)
RESET_TRUE = 1800        # s during which "reset …" stays true after an observed reset
LOG_KEEP = 2000          # lines kept in events.jsonl
DAYS = {"lun": 0, "mar": 1, "mer": 2, "jeu": 3, "ven": 4, "sam": 5, "dim": 6,
        "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def now_iso(t=None):
    return dt.datetime.fromtimestamp(t or time.time()).astimezone().isoformat(timespec="seconds")


def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def duration(s) -> int:
    """"30s", "5m", "2h", "1d" (or a number of seconds) → seconds."""
    if s in (None, "", 0, False):
        return 0
    if isinstance(s, (int, float)) and not isinstance(s, bool):
        return int(s)
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(s|m|min|h|d|j)?\s*", str(s))
    if not m:
        raise ValueError(i18n.t("evt.duree_illisible", repr(s)))
    return int(float(m.group(1)) * {"s": 1, None: 1, "m": 60, "min": 60, "h": 3600, "d": 86400, "j": 86400}[m.group(2)])


def quiet_hour(hour, spec=QUIET_HOURS):
    try:
        a, b = (int(x) for x in spec.split("-"))
    except ValueError:
        return False
    return (a <= hour or hour < b) if a > b else (a <= hour < b)


# ---------- data (one snapshot per run) ----------

class World:
    """What the conditions see: tasks, machines, quotas, registry, clock. Read-only."""

    def __init__(self, state, now=None):
        self.now = now or time.time()
        self.local = dt.datetime.fromtimestamp(self.now)
        self.state = state
        self._metrics = self._quota = self._presence = None
        self._running = None
        self.task_cache = state.setdefault("task_cache", {})  # id -> final state (a finished task no longer changes)
        self.loops = []

    # tasks
    def running(self):
        """{task_id: machine} of the running tasks (same rule as wait-any.sh)."""
        if self._running is None:
            self._running = {}
            try:
                dirs = [d for d in core.TASKS.iterdir() if d.name not in self.task_cache]
            except OSError:
                dirs = []
            for d in dirs:
                if not (d / "meta.json").exists():
                    continue
                st = self.task_state(d.name)
                if st == "running":
                    meta = load_json(d / "meta.json", {}) or {}
                    self._running[d.name] = meta.get("machine") or "?"
        return self._running

    def task_state(self, tid):
        """running | done | failed | question | cancelled | None (unknown). Interrupted = failed.
        Side effect: verdict.json cache of core.interruption_of."""
        if tid in self.task_cache:
            return self.task_cache[tid]
        d = core.TASKS / tid
        try:
            meta = core.read_meta(d)
        except (OSError, ValueError):
            return None
        if meta.get("cancelled"):
            st = "cancelled"
        else:
            out = core.read_output(d)
            ex = d / "exit"
            if not ex.exists() and (out is None or (d / "inbox.jsonl").exists()):
                # box mode (injected messages): the wrapper closes; core.state_of = settle if the wrapper is dead
                # no `result`: only a dead launcher ends it (core.launcher_lost)
                if core.state_of(d) == "running" or not ex.exists():
                    return "running"
                out = core.read_output(d)
            if not ex.exists():
                # old wrapper: `result` present for 15 s = finished (like wait-any.sh)
                if out is None or self.now - (d / "out.json").stat().st_mtime < 15:
                    return "running"
                info = core.scan_stream(d)  # intermediate `result` (next turn, background tasks)
                if info["after"] and core.state_of(d) != "running" and ex.exists():
                    return self.task_state(tid)  # dead launcher, just closed
                if info["after"] or ((info["bg"] or info["bg_now"]) and self.now - (d / "out.json").stat().st_mtime < core.BG_WAIT):
                    return "running"
                code = "1" if out.get("is_error") else "0"
            else:
                code = ex.read_text().strip()
            if code != "0" or out is None or out.get("is_error") or core.interruption_of(d):
                st = "failed"  # interrupted (apparent end, core.interruption_of): never `done`
            elif core.question_of(out.get("result")):
                st = "question"
            else:
                st = "done"
        if (d / "exit").exists() or st == "cancelled":
            self.task_cache[tid] = st
        return st

    # probes
    def metrics(self):
        if self._metrics is None:
            data = load_json(METRICS, {}) or {}
            try:
                fresh = self.now - METRICS.stat().st_mtime <= STALE["metrics"]
            except OSError:
                fresh = False
            self._metrics = (data.get("machines") or {}, fresh)
        return self._metrics

    def quota(self):
        if self._quota is None:
            self._quota = (load_json(QUOTA, {}) or {}).get("accounts") or {}
        return self._quota

    def presence(self):
        """/api/presence of the desk ({} if it does not answer), read once per run."""
        if self._presence is None:
            self._presence = bureau_presence()
        return self._presence

    def account(self, name):
        accs = self.quota()
        low = name.lower()
        exact = [a for a in accs if a.lower() == low]
        if exact:
            return exact[0]
        part = [a for a in accs if low in a.lower()]
        return part[0] if len(part) == 1 else None


def _pct(x):
    return i18n.percent(round(x))


ACC = r"(?:'([^']+)'|(\S+))"
ATOMS = [
    (re.compile(r"task\s+(\S+)\s+(ended|done|failed|question|cancelled|blocked)", re.I), "task"),
    (re.compile(r"all\s+idle", re.I), "all_idle"),
    (re.compile(r"(idle|quiet|online|offline)\s+(\S+)", re.I), "machine"),
    (re.compile(rf"quota\s+{ACC}\s+(5h|7d)\s*(<=|>=|<|>)\s*(\d+(?:[.,]\d+)?)\s*%", re.I), "quota"),
    (re.compile(rf"reset\s+{ACC}\s+(5h|7d)", re.I), "reset"),
    (re.compile(r"at\s+(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2}):(\d{2}))?", re.I), "at"),
    (re.compile(r"hours\s+(\d{1,2})\s*-\s*(\d{1,2})", re.I), "hours"),
    (re.compile(r"days\s+([a-z]{3}(?:\s*,\s*[a-z]{3})*)", re.I), "days"),
    (re.compile(r"loop\s+(\S+)\s+(closed|done|dropped)", re.I), "loop"),
    (re.compile(r"session\s+start", re.I), "session"),
    (re.compile(r"absent\s+(\d+(?:\.\d+)?\s*(?:s|m|min|h|d|j))", re.I), "absent"),
]
ATOM_CHECK = {}  # kind -> check(match, text) raising ValueError (atoms added by modules)
OFF_ATOMS = []   # (prefix, module id) of atoms owned by a disabled module: always false, never an error
SESSION_START = "session start"  # presented by the SessionStart hook (open-loops.sh), never by the watcher
WINDOW = {"5h": "five_hour", "7d": "seven_day"}


def parse(cond):
    """Validates a condition (text atom or {all|any|not}); ValueError with a readable message otherwise."""
    if isinstance(cond, str):
        s = cond.strip()
        for rx, kind in ATOMS:
            m = rx.fullmatch(s)
            if m:
                if kind in ATOM_CHECK:
                    ATOM_CHECK[kind](m, s)
                if kind == "days" and any(d.strip().lower() not in DAYS for d in m.group(1).split(",")):
                    raise ValueError(i18n.t("evt.jour_inconnu_dans", repr(s)))
                return (kind, m.groups(), s)
        low = " ".join(s.lower().split())
        for prefix, mid in OFF_ATOMS:
            if low.startswith(prefix):
                return ("off", (mid,), s)
        raise ValueError(i18n.t("evt.condition_inconnue", repr(s)))
    if isinstance(cond, dict):
        keys = [k for k in ("all", "any", "not") if k in cond]
        if len(keys) != 1:
            raise ValueError(i18n.t("evt.une_condition_composee_a_exactement_une"))
        k = keys[0]
        if k == "not":
            return ("not", parse(cond["not"]), None)
        if not isinstance(cond[k], list) or not cond[k]:
            raise ValueError(i18n.t("evt.attend_une_liste_non_vide", k))
        return (k, [parse(c) for c in cond[k]], None)
    raise ValueError(i18n.t("evt.condition_illisible", repr(cond)))


def evaluate(node, w: World):
    """→ (True | False | None if unknown, explanation in the engine language)."""
    kind, args, text = node
    if kind == "all":
        res = [evaluate(n, w) for n in args]
        v = False if any(r[0] is False for r in res) else None if any(r[0] is None for r in res) else True
        return v, f" {i18n.t('srv.et')} ".join(r[1] for r in res)
    if kind == "any":
        res = [evaluate(n, w) for n in args]
        v = True if any(r[0] is True for r in res) else None if any(r[0] is None for r in res) else False
        return v, f" {i18n.t('srv.ou')} ".join(r[1] for r in res)
    if kind == "not":
        v, why = evaluate(args, w)
        return (None if v is None else not v), i18n.t("evt.non", why)
    try:
        return ATOM_EVAL[kind](args, w)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
        return None, f"{text} : {e}"


def ev_task(a, w):
    tid, want = a[0], a[1].lower()
    st = w.task_state(tid)
    if st is None:
        return None, i18n.t("evt.tache_inconnue", tid)
    if st == "running" and (b := core.blocked_of(core.TASKS / tid, st)):
        st = i18n.t("evt.bloquee", short(b.get('action') or '', 80))
        return want == "blocked", i18n.t("evt.tache", tid, st)
    v = st != "running" if want == "ended" else st == want
    return v, i18n.t("evt.tache", tid, st)


def ev_all_idle(a, w):
    r = w.running()
    return not r, i18n.t("evt.aucune_tache_en_cours") if not r else i18n.t("evt.tache_s_en_cours", len(r))


def ev_machine(a, w):
    what, m = a[0].lower(), a[1]
    if what in ("idle", "quiet"):
        busy = [t for t, mach in w.running().items() if mach == m]
        if busy:
            return False, i18n.t("evt.tache_en_cours", m, busy[0])
        if what == "idle":
            return True, i18n.t("evt.sans_tache", m)
        machines, fresh = w.metrics()
        info = machines.get(m)
        if not fresh or not info or info.get("offline"):
            return None, i18n.t("evt.releve_de_charge_absent_ou_perime", m)
        hist = [h for h in (info.get("hist") or []) if w.now - (h[0] or 0) <= 300][-3:]
        if len(hist) < 3:
            return None, i18n.t("evt.pas_assez_de_releves_recents", m)
        cpu = max(h[1] or 0 for h in hist)
        gpu = max((h[3] or 0) for h in hist)
        ok = cpu < QUIET_CPU and gpu < QUIET_GPU
        return ok, i18n.t("evt.cpu_aucune_tache", m, i18n.t("evt.seul") if ok else i18n.t("evt.charge"), _pct(cpu), f', GPU {_pct(gpu)}' if gpu else '')
    machines, fresh = w.metrics()
    if not fresh:
        return None, i18n.t("evt.releves_des_machines_perimes")
    info = machines.get(m)
    if info is None:
        return None, i18n.t("evt.machine_inconnue_des_releves", m)
    on = not info.get("offline") and w.now - (info.get("at") or 0) <= STALE["metrics"]
    return (on if what == "online" else not on), (i18n.t("evt.joignable", m) if on else i18n.t("evt.injoignable", m))


def ev_quota(a, w):
    acc = w.account(a[0] or a[1])
    if not acc:
        return None, i18n.t("evt.compte_inconnu", a[0] or a[1])
    q = w.quota()[acc]
    if w.now - (q.get("at") or 0) > STALE["quota"]:
        return None, i18n.t("evt.quota_perime", acc)
    win = q.get(WINDOW[a[2]]) or {}
    used = win.get("used")
    if used is None:
        return None, i18n.t("evt.quota_inconnu", acc, a[2])
    pct, lim = used * 100, float(a[4].replace(",", "."))
    v = {"<": pct < lim, "<=": pct <= lim, ">": pct > lim, ">=": pct >= lim}[a[3]]
    return v, i18n.t("evt.quota_a", acc, a[2], _pct(pct))


def ev_reset(a, w):
    acc = w.account(a[0] or a[1])
    if not acc:
        return None, i18n.t("evt.compte_inconnu", a[0] or a[1])
    at = ((w.state.get("resets") or {}).get(acc) or {}).get(a[2], {}).get("at")
    v = bool(at) and w.now - at <= RESET_TRUE
    return v, f"quota {acc} {a[2]} {i18n.t('evt.reinitialise_a') + ' ' + time.strftime('%H:%M', time.localtime(at)) if v else i18n.t('evt.pas_reinitialise_recemment')}"


def ev_at(a, w):
    day = dt.date.fromisoformat(a[0])
    t = dt.datetime(day.year, day.month, day.day, int(a[1] or 0), int(a[2] or 0))
    return w.local >= t, f"{t:%d/%m %H:%M} {i18n.t('evt.passe') if w.local >= t else i18n.t('evt.pas_encore')}"


def ev_hours(a, w):
    s, e = int(a[0]), int(a[1])
    h = w.local.hour
    v = (s <= h or h < e) if s > e else (s <= h < e)
    return v, (i18n.t("evt.h_dans", h, s, e) if v else i18n.t("evt.h_hors_de", h, s, e))


def ev_days(a, w):
    days = {DAYS[d.strip().lower()] for d in a[0].split(",")}
    return w.local.weekday() in days, i18n.t("evt.jour", i18n.t('evt.autorise') if w.local.weekday() in days else i18n.t('evt.exclu'))


LOOP_TRUE = {"closed": ("done", "dropped"), "done": ("done",), "dropped": ("dropped",)}


def ev_loop(a, w):
    """`loop <id> closed` = done or dropped (unchanged); `done` / `dropped` = that status only. The explanation
    always names the real status: an abandon is never presented as a closing like the others."""
    it = next((i for i in w.loops if i.get("id") == a[0]), None)
    if it is None:
        return None, i18n.t("evt.element_absent_du_registre", a[0])
    st = it.get("status")
    v = st in LOOP_TRUE[a[1].lower()]
    why = i18n.t("evt.loop_fait", a[0]) if st == "done" else i18n.t("evt.loop_abandonne", a[0]) if st == "dropped" else i18n.t("evt.ouvert", a[0])
    return v, why


def dropped_deps(node, w):
    """Ids cited by the `loop … closed|done` atoms of a parsed condition whose item is `dropped` (in order, without
    repeats). `loop x dropped` expects the abandon: it fires as usual."""
    out = []

    def walk(n):
        kind, args, _ = n
        if kind in ("all", "any"):
            for x in args:
                walk(x)
        elif kind == "not":
            walk(args)
        elif kind == "loop" and args[1].lower() != "dropped" and args[0] not in out and any(i.get("id") == args[0] and i.get("status") == "dropped" for i in w.loops):
            out.append(args[0])
    walk(node)
    return out


def ev_session(a, w):
    # The SessionStart hook presents these promises first at the next start / resume / cleanup:
    # the watcher never wakes Maestro for them (false here, without being an error).
    return False, i18n.t("evt.attend_le_prochain_demarrage_de_session")


def ev_absent(a, w):
    """The Director sent no message for the duration: `last_user` of /api/presence (the desk counts neither
    automatic messages, nor events, nor interruptions). Desk unreachable → unknown."""
    need = duration(a[0])
    p = w.presence()
    if not p:
        return None, i18n.t("evt.bureau_injoignable_presence_du_director_") if BUREAU else i18n.t("evt.bureau_non_configure_presence")
    last = p.get("last_user", p.get("last_human"))
    if not last:
        return None, i18n.t("evt.aucun_message_du_director_connu_du")
    age = w.now - dt.datetime.fromisoformat(str(last).replace("Z", "+00:00")).timestamp()
    mins = round(age / 60)
    return age >= need, i18n.t("evt.le_director_dernier_message_il_y", i18n.t("evt.absent") if age >= need else i18n.t("evt.present"), mins)


ATOM_EVAL = {"session": ev_session, "absent": ev_absent, "task": ev_task, "all_idle": ev_all_idle, "machine": ev_machine, "quota": ev_quota, "reset": ev_reset,
             "at": ev_at, "hours": ev_hours, "days": ev_days, "loop": ev_loop}


def ev_off(a, w):
    return False, i18n.t("evt.module_desactive", a[0])


ATOM_EVAL["off"] = ev_off


class EventsApi:
    """What a module's `events` entry receives (dispatch/modules.py): api.atom(...) adds a condition atom;
    api.events is this module (duration, SEEN, World...)."""

    def __init__(self, module):
        self.id, self.dir, self.manifest = module.id, module.path, module.manifest
        self.events = sys.modules[__name__]

    def atom(self, pattern, kind, evaluate, check=None):
        """pattern: regex matched against the whole atom; evaluate(groups, world) -> (True|False|None, why);
        check(match, text) raises ValueError when the registry is written with a wrong value."""
        if kind in ATOM_EVAL:
            raise ValueError(f"module {self.id}: condition kind {kind!r} already taken")
        ATOMS.append((re.compile(pattern, re.I) if isinstance(pattern, str) else pattern, kind))
        ATOM_EVAL[kind] = evaluate
        if check:
            ATOM_CHECK[kind] = check


def load_modules(cfg=None):
    """Atoms of the enabled modules; those of a disabled (or broken) module evaluate to false."""
    for m in modules.discover(cfg):
        off = [(" ".join(p.lower().split()), m.id) for p in m.manifest.get("events_atoms", [])]
        if not m.enabled:
            OFF_ATOMS.extend(off)
            continue
        try:
            code = modules.load(m, "events")
            if code is not None and hasattr(code, "register"):
                code.register(EventsApi(m))
        except Exception as e:  # noqa: BLE001  (a broken module must not stop the observer)
            print(f"module {m.id}: conditions not loaded ({e!r})", file=sys.stderr, flush=True)
            OFF_ATOMS.extend(off)


load_modules(core.load_config())


def track_resets(state, now):
    """Notes the time each quota window was reset (`resets` moving forward)."""
    seen = state.setdefault("resets", {})
    for acc, q in ((load_json(QUOTA, {}) or {}).get("accounts") or {}).items():
        for short, key in WINDOW.items():
            r = (q.get(key) or {}).get("resets")
            if not r:
                continue
            cur = seen.setdefault(acc, {}).setdefault(short, {})
            if cur.get("resets") and r > cur["resets"] + 60 and now >= cur["resets"] - 60:
                cur["at"] = now
            cur["resets"] = r


# ---------- subscriptions ----------

def subscriptions(items):
    """`todo`/`open` items that carry a `when`."""
    return [it for it in items if isinstance(it, dict) and it.get("status") in ("todo", "open") and it.get("when")
            and isinstance(it.get("id"), str)]


def fingerprint(it):
    raw = json.dumps([it.get("when"), it.get("until"), it.get("notify"), it.get("repeat")], sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def when_key(it):
    return json.dumps(it.get("when"), sort_keys=True, ensure_ascii=False)


def still_due(events, kind):
    """Re-reads the registry just before sending: removes the events whose item is closed (done/dropped),
    absent, or whose `when` has changed since the evaluation. Registry unreadable → None (retry on the next run)."""
    reg = load_json(LOOPS)
    if not (isinstance(reg, dict) and isinstance(reg.get("items"), list)):
        return None
    by_id = {it.get("id"): it for it in reg["items"] if isinstance(it, dict)}
    keep, dropped = [], []
    for e in events:
        it = by_id.get(e["id"])
        if e["kind"] == "ci":  # not an item of the registry; ci_watch withdraws it itself
            keep.append(e)
        elif it is None or it.get("status") in ("done", "dropped"):
            dropped.append((e["id"], i18n.t("evt.clos_2") if it else i18n.t("evt.absent")))
        elif "when_key" in e and when_key(it) != e["when_key"]:
            dropped.append((e["id"], i18n.t("evt.when_change")))
        else:
            keep.append(e)
    if dropped:
        log({"dropped": [i for i, _ in dropped], "why": [w for _, w in dropped], "channel": kind})
    return keep


def short(s, n):
    s = " ".join(str(s or "").split())
    s = re.sub(r"^\(action promise\)\s*", "", s)
    return s if len(s) <= n else s[:n - 1] + "…"


def check(state, items, w: World, log=True):
    """Evaluates all subscriptions; returns [(item, sub, value, explanation, event | None)]."""
    subs = state.setdefault("subs", {})
    out, alive = [], set()
    for it in subscriptions(items):
        iid, fp = it["id"], fingerprint(it)
        alive.add(iid)
        sub = subs.get(iid)
        if not sub or sub.get("fp") != fp:
            sub = subs[iid] = {"fp": fp, "since": None, "fired_at": None, "rearmed": True}
        when = it["when"]
        event = None
        try:
            cond = {k: v for k, v in when.items() if k != "for"} if isinstance(when, dict) else when
            node = parse(cond)
            hold = duration(when.get("for")) if isinstance(when, dict) else 0
            repeat = duration(it.get("repeat")) if it.get("repeat") else 0
            until = open_loops.parse_date(it.get("until"))
        except ValueError as e:
            sub["value"], sub["why"] = None, i18n.t("evt.illisible", e)
            if not sub.get("error_sent"):
                sub["error_sent"] = True
                event = {"kind": "error", "why": str(e)}
            out.append((it, sub, None, sub["why"], event))
            continue
        v, why = evaluate(node, w)
        sub["value"], sub["why"], sub["checked"] = v, why, w.now
        if v is True:
            sub["since"] = sub.get("since") or w.now
        else:
            sub["since"] = None
            if v is False and sub.get("fired_at"):
                sub["rearmed"] = True  # back to false: a `repeat` may trigger again
        held = v is True and w.now - sub["since"] >= hold
        can = not sub.get("fired_at") or (repeat and sub.get("rearmed") and w.now - sub["fired_at"] >= repeat)
        # An action this condition waits on was abandoned: the Producer is woken once (whatever `notify` says)
        # instead of the follow-up running as if it had been done (`loop x closed`) or waiting forever (`loop x done`).
        drop = [d for d in dropped_deps(node, w) if d not in sub.get("dropped_sent", [])]
        if drop:
            sub["dropped_sent"] = sub.get("dropped_sent", []) + drop
            if v is True and can:  # consumed: the Producer decides, no second "condition met" after `for`
                sub["fired_at"], sub["rearmed"] = w.now, False
                sub["count"] = sub.get("count", 0) + 1
            event = {"kind": "dropped", "why": i18n.t("evt.dependance_abandonnee", ", ".join(drop), why)}
        elif held and can:
            sub["fired_at"], sub["rearmed"] = w.now, False
            sub["count"] = sub.get("count", 0) + 1
            event = {"kind": "fired", "why": why + (" (" + i18n.t("evt.depuis_min", hold // 60) + ")" if hold >= 60 else "")}
        elif until and not sub.get("fired_at") and not sub.get("expired_sent") and w.local.date() > until:
            sub["expired_sent"] = True
            event = {"kind": "expired", "why": i18n.t("evt.echeance_du_depassee_sans_que_la", format(until, '%d/%m'), why)}
        out.append((it, sub, v, why, event))
    for gone in set(subs) - alive:  # item closed or `when` removed
        del subs[gone]
    return out


# ---------- Maestro: is it available? ----------

def tmux(*args, **kw):
    return subprocess.run([*TMUX, *args], capture_output=True, timeout=10, **kw)


def latest_transcript():
    try:
        files = sorted(TRANSCRIPTS.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return None
    return files[-1] if files else None


# Texts of human origin that are not messages from the Director (same list as the SessionStart hook)
NOT_USER = ("<", *i18n.forms("event"), *i18n.forms("handoff"), "[Request interrupted by user", "This session is being continued",
             "Caveat: The messages below were generated", "The user sent a new message while you were working")


def _human_text(d):
    """Text of a human message (the Director) in this entry, otherwise None."""
    msg, a = d.get("message"), d.get("attachment")
    if d.get("type") == "user" and isinstance(msg, dict) and not d.get("isMeta") and not d.get("isSidechain") \
            and (d.get("origin") or {}).get("kind", "human") == "human":
        c = msg.get("content")
        texts = [c] if isinstance(c, str) else [b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text"]
    elif d.get("type") == "attachment" and isinstance(a, dict) and a.get("type") == "queued_command" \
            and a.get("commandMode") == "prompt" and (a.get("origin") or {}).get("kind", "human") == "human":
        texts = [a.get("prompt") if isinstance(a.get("prompt"), str) else ""]
    else:
        return None
    t = "\n".join(texts).strip()
    if not t or t.startswith(NOT_USER):
        return None
    return t


def transcript_state(path, tail=512 * 1024):
    """{busy, last_human (epoch), age (s since the last write)} from the end of the transcript."""
    res = {"busy": False, "last_human": None, "age": None}
    if not path:
        return res
    st = path.stat()
    res["age"] = time.time() - st.st_mtime
    with path.open("rb") as f:
        f.seek(max(0, st.st_size - tail))
        data = f.read()
    for line in data.splitlines():
        try:
            d = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(d, dict):
            continue
        t, msg = d.get("type"), d.get("message")
        if t == "user" and isinstance(msg, dict) and not d.get("isMeta") and not d.get("isSidechain"):
            res["busy"] = True
        elif t == "assistant" and isinstance(msg, dict) and not d.get("isSidechain"):
            res["busy"] = msg.get("stop_reason") != "end_turn"
        elif t == "system" and d.get("subtype") == "turn_duration":
            res["busy"] = False
        if _human_text(d) is not None:
            try:
                res["last_human"] = dt.datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).timestamp()
            except (KeyError, ValueError, AttributeError):
                pass
    if res["busy"] and res["age"] > 600:
        res["busy"] = False  # nothing written for 10 min: interrupted turn (same rule as the desk)
    return res


ANSI = re.compile(r"\x1b\[([0-9;]*)m")


def pane_state():
    """{alive, working, input, menu} from the tmux screen: `working` = "esc to interrupt" shown;
    `input` = text typed in the input area (Claude Code's greyed suggestion does not count);
    `menu` = footer of a Claude Code menu left open (tmuxscreen.menu_hint), otherwise None."""
    r = tmux("capture-pane", "-e", "-p", "-t", TARGET)
    if r.returncode != 0:
        return {"alive": False, "working": False, "input": "", "menu": None}
    lines = r.stdout.decode("utf-8", "replace").splitlines()
    plain = [ANSI.sub("", ln) for ln in lines]
    typed = tmuxscreen.input_text("\n".join(lines)) or ""
    working = any("esc to interrupt" in ln for ln in plain[-12:])
    return {"alive": True, "working": working, "input": typed, "menu": tmuxscreen.menu_hint("\n".join(lines))}


SERVICE_KEYS = ("MAESTRO_EVENTS_BUREAU", "MAESTRO_EVENTS_BUREAU_HOST", "MAESTRO_WEB_TOKEN", "MAESTRO_INSTANCE")


def service_env():
    """SERVICE_KEYS as the maestro-events service receives them: `Environment=` of its user unit and drop-ins, then its
    `EnvironmentFile=` (which wins). Without a unit: env/events.env of the instance. Files read as text, never run;
    the values may be secret: do not print them."""
    unit = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd/user/maestro-events.service"
    env, files = {}, []

    def pairs(path):
        try:
            text = Path(path).read_text(encoding="utf-8")
        except (OSError, ValueError):
            return
        for line in text.splitlines():
            key, eq, val = (x.strip() for x in line.partition("="))
            if eq and not key.startswith(("#", ";")):
                yield key, val

    for conf in (unit, *sorted(unit.with_name(unit.name + ".d").glob("*.conf"))):
        for key, val in pairs(conf):
            if key == "EnvironmentFile":  # an empty value resets the list, as in systemd
                files = [*files, val.removeprefix("-")] if val else []
            elif key == "Environment":
                try:
                    env = {**env, **dict(p.split("=", 1) for p in shlex.split(val) if "=" in p)} if val else {}
                except ValueError:  # unbalanced quote
                    pass
    for path in files or [modules.instance_dir() / "env/events.env"]:
        for key, val in pairs(path):
            env[key] = val[1:-1] if len(val) > 1 and val[0] == val[-1] and val[0] in "\"'" else val
    return {k: env[k] for k in SERVICE_KEYS if k in env}


def use_service_env():
    """--check from a terminal: address, Host header and token of the desk as the service has them. A variable already
    set in the environment, even empty, is kept."""
    global BUREAU, BUREAU_HOST
    for k, v in service_env().items():
        os.environ.setdefault(k, v)
    BUREAU = os.environ.get("MAESTRO_EVENTS_BUREAU", "").rstrip("/")
    BUREAU_HOST = os.environ.get("MAESTRO_EVENTS_BUREAU_HOST", BUREAU_HOST)


def bureau_headers():
    """Host header, plus `Authorization: Bearer <secret>` when the desk is in `token` mode (web_auth): the secret
    is MAESTRO_WEB_TOKEN or the plain-text `web-token` file of the instance. A pbkdf2 hash there cannot be sent
    as a token: no header, and the desk refuses this internal call (store the plain secret instead)."""
    h = {"Host": BUREAU_HOST}
    tok = os.environ.get("MAESTRO_WEB_TOKEN", "").strip()
    if not tok:
        try:
            tok = (modules.instance_dir() / "web-token").read_text(encoding="utf-8").strip()
        except OSError:
            tok = ""
    if tok and not tok.startswith("pbkdf2_sha256$"):
        h["Authorization"] = "Bearer " + tok
    return h


def bureau_presence():
    """{typing_age, reset_step} from the desk; {} if it does not answer."""
    if not BUREAU:
        return {}
    try:
        req = urllib.request.Request(BUREAU + "/api/presence", headers=bureau_headers())
        with urllib.request.urlopen(req, timeout=4) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return {}


def maestro_free():
    """(True, "") if Maestro can be written to now, otherwise (False, reason)."""
    pane = pane_state()
    if not pane["alive"]:
        return False, i18n.t("evt.maestro_ne_tourne_pas")
    if pane["menu"]:
        return False, i18n.t("evt.menu_ouvert", pane["menu"])
    if pane["working"]:
        return False, i18n.t("evt.maestro_travaille")
    if pane["input"]:
        return False, i18n.t("evt.texte_en_cours_de_saisie_dans")
    ts = transcript_state(latest_transcript())
    if ts["busy"]:
        return False, i18n.t("evt.maestro_travaille_tour_en_cours")
    quiet = QUIET
    if ts["last_human"] and time.time() - ts["last_human"] < USER_RECENT:
        quiet = QUIET_AFTER_USER
    if ts["age"] is not None and ts["age"] < quiet:
        return False, i18n.t("evt.conversation_active_il_y_a_moins", quiet)
    p = bureau_presence()
    if p.get("reset_step"):
        return False, i18n.t("evt.nettoyage_de_session_en_cours")
    if p.get("typing_age") is not None and p["typing_age"] < TYPING_RECENT:
        return False, i18n.t("evt.le_director_ecrit_dans_le_bureau")
    return True, ""


def received(path, offset, text):
    if not path or not path.exists():
        return False
    with path.open("rb") as f:
        f.seek(offset)
        data = f.read()
    want = " ".join(text.split())
    for line in data.splitlines():
        try:
            d = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(d, dict):
            continue
        msg, a = d.get("message"), d.get("attachment")
        cands = [str(d.get("content", ""))] if d.get("type") == "queue-operation" else []
        if d.get("type") == "user" and isinstance(msg, dict) and isinstance(msg.get("content"), str):
            cands.append(msg["content"])
        if isinstance(a, dict) and isinstance(a.get("prompt"), str):
            cands.append(a["prompt"])
        if any(" ".join(re.sub(r"</?pasted_content[^>]*>", " ", c).split()) == want for c in cands):
            return True
    return False


def send_to_maestro(text):
    """Pastes the message into the tmux session then Enter, under the lock shared with the desk.
    Never empties the input area: if someone typed something there, nothing is sent."""
    EV.mkdir(parents=True, exist_ok=True)
    with open(SEND_LOCK, "a+") as lk:
        try:
            fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(i18n.t("evt.le_bureau_envoie_un_message_en"))
        ok, why = maestro_free()  # rechecked under the lock, just before pasting
        if not ok:
            raise RuntimeError(why)
        path = latest_transcript()
        offset = path.stat().st_size if path else 0
        tmux("load-buffer", "-b", "events", "-", input=text.encode(), check=True)
        tmux("paste-buffer", "-p", "-d", "-b", "events", "-t", TARGET, check=True)
        for _ in range(4):
            time.sleep(0.6)
            tmux("send-keys", "-t", TARGET, "Enter", check=True)
            for _ in range(10):
                time.sleep(0.3)
                cur = latest_transcript()
                if received(cur, offset if cur == path else 0, text):
                    return
        raise RuntimeError(i18n.t("evt.maestro_n_a_pas_pris_le"))


# ---------- messages ----------

def framed_why(why):
    """Reason of an event; in a frame if it quotes the action of a blocked task, written by that task (docs/guards.md)."""
    return guard.inline(why) if i18n.t("evt.bloquee", "\0").split("\0")[0] in why else why


def maestro_message(events):
    ci, events = [e for e in events if e["kind"] == "ci"], [e for e in events if e["kind"] != "ci"]
    if not events:
        return "\n".join([i18n.tp("evt.ci_entete", i18n.marker("event")), *ci_watch.message(ci)])
    lines = [i18n.tp("evt.message_automatique_de_l_observateur_mae", i18n.marker("event"), len(events), str(LOOPS).replace(str(Path.home()), '~', 1))]
    for e in events:
        head = {"fired": i18n.tp("evt.condition_remplie"), "expired": i18n.tp("evt.echeance_depassee"), "error": i18n.tp("evt.condition_illisible_2"),
                "dropped": i18n.tp("evt.action_abandonnee")}[e["kind"]]
        lines.append(i18n.tp("evt.ligne_d_evenement", e['id'], head, framed_why(e['why']), short(e['question'], 160)))
    if any(e["kind"] == "dropped" for e in events):
        lines.append(i18n.tp("evt.abandon_consigne"))
    lines.append(i18n.tp("evt.fais_l_action_ou_pose_la"))
    return "\n".join(lines + (ci_watch.message(ci) if ci else []))


def push_message(events):
    if len(events) == 1:
        e = events[0]
        return {"title": i18n.t("evt.producer", e.get('project') or i18n.t("evt.rappel")), "tag": f"event-{e['id']}",
                "body": short(e["question"], 180) + f"\n{short(e['why'], 120)}", "url": "/#loops"}
    return {"title": i18n.t("evt.producer_rappels", len(events)), "tag": "events",
            "body": " · ".join(short(e["question"], 60) for e in events[:4]), "url": "/#loops"}


def log(entry):
    EV.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now_iso(), **entry}, ensure_ascii=False) + "\n")


def trim_log():
    try:
        lines = LOG.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    if len(lines) > LOG_KEEP * 1.2:
        tmp = Path(str(LOG) + ".tmp")
        tmp.write_text("\n".join(lines[-LOG_KEEP:]) + "\n", encoding="utf-8")
        os.replace(tmp, LOG)


# ---------- loop ----------

LAST_LOOPS = []


STOP = {"asked": False}  # SIGTERM received (ask_stop)


def ask_stop(signum, frame):
    """SIGTERM: a flag only. The step in progress ends (message pasted AND submitted), the state is written, run() quits."""
    STOP["asked"] = True


def nap(seconds):
    """Wait between two runs, given up at once when a stop is asked (one long sleep would go on after the signal)."""
    end = time.monotonic() + seconds
    while not STOP["asked"] and (left := end - time.monotonic()) > 0:
        time.sleep(min(0.5, left))


def tick(state, now=None, send=None, push=None, save=None):
    """One run: evaluate, queue, deliver. Returns the list of new events. save(): called after each step."""
    now = now or time.time()
    send = send or send_to_maestro
    track_resets(state, now)
    reg = load_json(LOOPS)
    if isinstance(reg, dict) and isinstance(reg.get("items"), list):
        LAST_LOOPS[:] = reg["items"]  # registry being written: last readable version kept (in memory)
    items = LAST_LOOPS
    w = World(state, now)
    w.loops = items
    new = []
    for it, sub, v, why, ev in check(state, items, w):
        if not ev:
            continue
        notify = str(it.get("notify") or ("maestro" if it.get("status") == "todo" else "push")).lower()
        if ev["kind"] == "error":
            notify = "maestro"
        elif ev["kind"] == "dropped":
            notify = "both" if notify in ("push", "both") else "maestro"  # an abandon always wakes the Producer
        e = {**ev, "id": it["id"], "when_key": when_key(it), "project": it.get("project"), "question": it.get("question") or "",
             "notify": notify, "urgent": bool(it.get("urgent")), "queued": now}
        new.append(e)
        log({"event": e["kind"], "id": e["id"], "why": e["why"], "notify": notify})
        if notify in ("maestro", "both"):
            state.setdefault("pending", []).append(e)
        if notify in ("push", "both"):
            state.setdefault("push_pending", []).append(e)
    steps = (("deliver", lambda: deliver(state, now, send, push)),
             ("quota", lambda: quota_alerts(state, now, push)),
             ("budget", lambda: budget_alerts(state, now, push)),
             ("survival", lambda: survival_pass(state, now, push)),
             ("queue", lambda: queue_pass(state, now)),
             ("slip", lambda: slip_pass(state, now)),
             ("card", lambda: card_pass(state, now)),
             ("nudge", lambda: nudge_pass(state, now)),
             ("blocked", lambda: blocked_pass(state, now, push, w)),
             ("unreachable", lambda: unreachable_pass(state, now, w)),
             ("producer_watch", lambda: producer_pass(state, now, push)),
             ("ci", lambda: ci_watch.check(state, now, core.settings.get, log)))
    for name, step in steps:
        if STOP["asked"]:
            break  # what is left is due again at the first pass of the next start
        try:
            step()
        except Exception as e:  # noqa: BLE001  (the service must not fall over for an alert)
            if name == "deliver":
                raise
            log({f"{name}_error": repr(e)})
        if save:
            save()  # a later step may be long: what was just sent is never sent twice
    return new


UNREACHABLE_WATCH = 7 * 86400  # s a failed task stays watched for the return of its machine


def unreachable_limit(cfg, machine) -> int:
    """Seconds of silence before a running task of `machine` is failed (0 = off): the machine's
    `unreachable_minutes` in the registry, otherwise the setting `unreachable_fail_minutes`."""
    m = (cfg.get("machines") or {}).get(machine) or {}
    v = m.get("unreachable_minutes")
    if v is None:
        v = core.settings.get("unreachable_fail_minutes", cfg)
    try:
        return max(0, int(float(v) * 60))
    except (TypeError, ValueError):
        return 0


def _started(meta):
    try:
        return time.mktime(time.strptime(meta.get("started") or "", "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return 0


def lost_connections(now):
    """{task_id: time of the cut} of the tasks ended by the loss of their ssh (docs/tasks.md#connection-lost) whose
    PC is still awaited."""
    res = {}
    for f in core.TASKS.glob("*/ssh_lost"):
        try:
            at, d = f.stat().st_mtime, f.parent
            if now - at > UNREACHABLE_WATCH or not (d / "exit").exists():
                continue
            meta = core.read_meta(d)
        except (OSError, ValueError):
            continue
        u = meta.get("unreachable") or {}
        if u.get("ssh") and not (u.get("back") or u.get("resumed") or meta.get("cancelled") or meta.get("survival_cut")):
            res[d.name] = {"machine": u.get("machine"), "at": at}
    return res


def resumed_by(tid, meta):
    """Task that already resumes (or waits in the queue to resume) the session of `tid`, None otherwise. `tid` itself: its
    worker was stopped for a relaunch (docs/tasks.md#old-worker-stopped-before-a-relaunch), nothing left to resume."""
    stop = meta.get("remote_stop") or {}
    if stop and not stop.get("error") and not stop.get("left"):
        return tid
    session = meta.get("session_id")
    last = core.session_last(session)
    if last and last != tid:
        return last
    return next((q["id"] for q in core.queued_tasks() if session and q["meta"].get("session_id") == session), None)


def unreachable_pass(state, now, w=None):
    """Running task whose machine does not answer (docs/tasks.md#unreachable-machine): failed after the limit.
    Silence = metrics.json fresh and the machine `offline`, measured from the latest of: last good reading,
    task start, last write of out.json; confirmed by a TCP connection to the SSH port before acting.
    A failed task, or one ended by the loss of its ssh, stays watched: when its machine is online again,
    `unreachable.back` is set and `notified` removed (wait-any.sh wakes the Producer again), unless its session was
    resumed meanwhile. Returns the ids failed by this run."""
    w = w or World(state, now)
    cfg = core.load_config()
    machines, fresh = w.metrics()
    watch = state.setdefault("unreachable_watch", {})
    failed = []
    for tid, machine in w.running().items():
        if tid in watch:
            continue
        m = (cfg.get("machines") or {}).get(machine) or {}
        limit = unreachable_limit(cfg, machine)
        info = machines.get(machine) or {}
        if not limit or not fresh or m.get("transport") == "local" or not info.get("offline"):
            continue
        d = core.TASKS / tid
        meta = core.read_meta(d)
        if meta.get("queued") or meta.get("cancelled"):
            continue
        try:
            wrote = (d / "out.json").stat().st_mtime
        except OSError:
            wrote = 0
        since = max(info.get("at") or 0, _started(meta), wrote)
        if now - since < limit:
            continue
        if core.state_of(d) != "running":  # settle may close a final result first
            continue
        if core.tcp_reachable(m.get("host") or machine):
            log({"unreachable_skip": tid, "machine": machine, "why": "tcp"})
            continue
        if core.stop_worker(meta):  # wrapper + ssh (hung or not): nothing can come back through them
            time.sleep(0.3)
            try:  # wrapper started by this process (queue fallback): reap it, or settle sees it alive
                if int(meta.get("pid") or 0) > 0:
                    os.waitpid(int(meta["pid"]), os.WNOHANG)
            except (ChildProcessError, ValueError, OSError):
                pass
        if core.state_of(d) != "running":  # final result already in out.json: settle closes it (wrapper dead)
            log({"unreachable_settled": tid, "machine": machine})
            continue
        meta = core.read_meta(d)
        meta["unreachable"] = {"machine": machine, "since": round(since), "at": round(now),
                               "minutes": round((now - since) / 60)}
        core.write_meta(d, meta)
        if (d / "inbox.jsonl").exists():
            (d / "inbox.closed").touch()  # a later injected message goes to after.jsonl
        (d / "exit").write_text("255")  # after stop_worker: the wrapper can no longer overwrite it
        watch[tid] = {"machine": machine, "at": now}
        failed.append(tid)
        log({"unreachable_fail": tid, "machine": machine, "since": since})
    for tid, wi in lost_connections(now).items():
        watch.setdefault(tid, wi)
    for tid, wi in list(watch.items()):
        info = machines.get(wi["machine"]) or {}
        if now - wi["at"] > UNREACHABLE_WATCH:
            watch.pop(tid)
            continue
        if not fresh or info.get("offline") or (info.get("at") or 0) <= wi["at"]:
            continue
        d = core.TASKS / tid
        try:
            meta = core.read_meta(d)
        except (OSError, ValueError):
            watch.pop(tid)
            continue
        other = resumed_by(tid, meta) if "unreachable" in meta else None
        if other:
            meta["unreachable"]["resumed"] = other
            core.write_meta(d, meta)
        elif "unreachable" in meta:
            meta["unreachable"]["back"] = round(info["at"])
            meta["seen"] = False  # shown again as new by `tasks`
            core.write_meta(d, meta)
            (d / "notified").unlink(missing_ok=True)  # wait-any.sh reports the task again
            log({"unreachable_back": tid, "machine": wi["machine"]})
        watch.pop(tid)
    return failed


BLOCK_PUSH_AFTER = 45  # s of blocking before the Web Push (a wait lifted at once does not disturb the Director)


def blocked_pass(state, now, push=None, w=None):
    """Blocked tasks (worker ATTENTE: line, docs/tasks.md#blocked-tasks): one Web Push per block (task + hour
    of start) after BLOCK_PUSH_AFTER s, outside quiet hours (not caught up afterwards). Returns the tasks notified."""
    w = w or World(state, now)
    running = w.running()
    sent = {k: v for k, v in (state.get("blocked_pushed") or {}).items() if k in running}
    state["blocked_pushed"] = sent
    done = []
    for tid in running:
        d = core.TASKS / tid
        b = core.blocked_of(d, "running")
        if not b or now - (b.get("since") or now) < BLOCK_PUSH_AFTER or sent.get(tid) == b.get("since"):
            continue
        if quiet_hour(dt.datetime.fromtimestamp(now).hour):
            continue
        meta = load_json(d / "meta.json", {}) or {}
        msg = {"title": i18n.t("evt.bloquee_a_toi", meta.get('project') or i18n.t("evt.tache_2")), "tag": f"blk-{tid}", "url": "/",
               "body": short(b.get("action") or "", 180) + ("\n" + i18n.t("evt.la_tache_reprend_seule_une_fois"))}
        if push is None:
            import webpush
            push = webpush.send_all
        ok, errors = push(msg)
        log({"blocked_push": tid, "action": b.get("action"), "devices": ok, "errors": errors})
        if ok or not errors:
            sent[tid] = b.get("since")
            done.append(tid)
    return done


SLIP_RETRY = 120  # s between two relaunch attempts of the same task (freeze, unreachable machine…)


def nudge_pass(state, now):
    """Delegation reminders injected into running tasks (core.nudge_sweep), every NUDGE_EVERY s. Returns the sweep."""
    if now - state.get("nudge_at", 0) < NUDGE_EVERY:
        return []
    state["nudge_at"] = now
    res = core.nudge_sweep()
    for r in res:
        log({"nudge": r["task"], "kind": r["kind"], **({"error": r["error"]} if r.get("error") else {"via": r.get("via")})})
    return res


def slip_pass(state, now):
    """Injected messages never read from a finished task (docs/tasks.md#injecting-a-message-into-a-running-task):
    relaunched as a follow_up of the same session (core.slip_flush). Failure → retried after SLIP_RETRY s. Returns ids."""
    retry = state.setdefault("slip_retry", {})
    done = []
    try:
        dirs = [d for d in core.TASKS.iterdir() if (d / "slips.jsonl").exists() and (d / "exit").exists()]
    except OSError:
        return done
    for d in dirs:
        if STOP["asked"]:
            break
        if now - retry.get(d.name, 0) < SLIP_RETRY or not core.late_slips(d):
            continue
        try:
            text = SLIP_FLUSH(d.name)
        except Exception as e:  # noqa: BLE001  (freeze, unreachable, session resumed…: later)
            retry[d.name] = now
            log({"slip_flush": d.name, "error": str(e)[:500]})
            continue
        retry.pop(d.name, None)
        if text:
            done.append(d.name)
            log({"slip_flush": d.name, "out": text[:500]})
    for k in [k for k, t in retry.items() if now - t > 86400]:
        retry.pop(k)
    return done


def card_pass(state, now):
    """Reports finished and never checked: format of their decision card, sent back once to the lead when it is not followed
    (core.card_return, docs/decision-card.md#sent-back-to-the-lead). One per pass. Returns the id checked, or None."""
    try:
        due = sorted(d for d in core.TASKS.iterdir() if (d / core.CARD_DUE).exists() and (d / "exit").exists())
    except OSError:
        return None
    if not due:
        return None
    tid = due[0].name
    try:
        mark = CARD_CHECK(tid)
    finally:
        try:  # taken, whatever happened: never looked at twice
            os.rename(due[0] / core.CARD_DUE, due[0] / core.CARD_MARK)
        except OSError:
            pass
    if mark.get("why", "") not in ("done", "failed", "cancelled", "interrupted", "no options") and not mark.get("ok"):
        log({"card_return": tid, **{k: mark[k] for k in ("to", "why", "faults") if k in mark}})
    return tid


START_TIMEOUT = 180  # s for a launch in its own unit (reachability, folder check, copy of attachments)


def run_scoped(unit, *args):
    """events.py <args> in its own unit (systemd scope): the processes it launches (wrapper, ssh) are neither in the
    cgroup of maestro-events (MemoryMax 128M) nor killed if it restarts."""
    return subprocess.run(["systemd-run", "--user", "--scope", "--collect", "--quiet", f"--unit={unit}",
                           sys.executable, str(Path(__file__).resolve()), *args],
                          capture_output=True, text=True, timeout=START_TIMEOUT)


SLIP_REFUSED = 3  # exit code of --slip-flush: refused by core (freeze, unreachable machine…), tried again later


def slip_detached(task_id):
    """core.slip_flush in its own unit. Refusal, or launch whose end is not known: exception (retried after SLIP_RETRY s;
    core then finds the session running). In this process only when systemd-run cannot start the unit."""
    try:  # unique name: the unit lives as long as the worker it launched
        r = run_scoped(f"maestro-slip-{task_id}-{int(time.time())}", "--slip-flush", task_id)
    except OSError as e:
        why = repr(e)
    else:
        if r.returncode == 0:
            return r.stdout.strip() or None
        if r.returncode != 1:
            raise RuntimeError((r.stdout + r.stderr).strip()[-500:] or f"code {r.returncode}")
        why = (r.stdout + r.stderr).strip()[-500:]
    log({"slip_flush": task_id, "fallback": i18n.t("evt.dans_maestro_events"), "why": why})
    return core.slip_flush(task_id)


SLIP_FLUSH = slip_detached


def card_detached(task_id):
    """core.card_return in its own unit (it may start a worker). Not started: in this process; taken meanwhile: nothing."""
    d = core.TASKS / task_id
    if core.state_of(d) == "needs_input":
        try:
            run_scoped(f"maestro-card-{task_id}", "--card-return", task_id)
        except (OSError, subprocess.SubprocessError) as e:
            log({"card_return": task_id, "error": repr(e)})
    return core.card_return(task_id)


CARD_CHECK = card_detached


def start_detached(task_id):
    """Launches a task of the queue in its own unit (run_scoped). Without systemd-run: in this process."""
    try:
        r = run_scoped(f"maestro-queue-{task_id}", "--start-queued", task_id)
        log({"queue_start": task_id, "code": r.returncode, "out": (r.stdout + r.stderr).strip()[-500:]})
        if r.returncode == 0:
            return
    except (OSError, subprocess.SubprocessError) as e:
        log({"queue_start": task_id, "error": repr(e)})
    log({"queue_start": task_id, "fallback": i18n.t("evt.dans_maestro_events")})
    core.start_queued(task_id)


QUEUE_START = start_detached


def queue_pass(state, now):
    """Quota queue (docs/quota.md): launches whatever can go. Returns the launched ids."""
    started = core.dequeue(start=QUEUE_START, now=now, stop=lambda: STOP["asked"])
    if started:
        log({"queue_started": started})
    return started


def quota_alerts(state, now, push=None, w=None):
    """Push to the Director when an account turns tight or capped (docs/quota.md): once per account,
    window (reset) and level; outside quiet hours (not marked sent: pushed back to the end of quiet hours if the
    level holds). Never wakes the Producer (it would cost quota on its account). Returns the messages sent."""
    if now - state.get("quota_at", 0) < QUOTA_EVERY:
        return []
    state["quota_at"] = now
    cfg = core.load_config()
    producer = core.producer_account(cfg)
    sts = quota_guard.states(cfg, producer, now)
    sent = {k: v for k, v in (state.get("quota_pushed") or {}).items() if (v.get("resets") or 0) > now - 86400}
    state["quota_pushed"] = sent
    if quiet_hour(dt.datetime.fromtimestamp(now).hour):
        return []
    running = (w or World(state, now)).running()
    done = []
    try:  # quota_mode = budget: the projection alerts (budget_alerts) replace the level ones of the Producer's account
        by_budget = core._quota_budget().setting("quota_mode", cfg, "levels") == "budget"
    except Exception:  # noqa: BLE001
        by_budget = False
    for acc, st in sts.items():
        lvl = st["level"]
        if not st["known"] or lvl not in ("tendu", "plafond") or (by_budget and acc == producer):
            continue
        ws = st["windows"][st["worst"]]
        key = f"{acc}|{st['worst']}|{round((ws['resets'] or 0) / 900)}"
        if quota_guard.LEVELS.index(lvl) <= quota_guard.LEVELS.index(sent.get(key, {}).get("level", "vert")):
            continue
        queued = {q["id"]: q for q in core.queued_tasks()}
        n = sum(1 for t, m in running.items() if t not in queued and core.account_of(cfg, m) == acc)
        nq = sum(1 for q in queued.values() if core.account_of(cfg, q["meta"].get("machine") or "") == acc)
        effect = (i18n.t("evt.plus_rien_ne_part_sur_ce") + ((" " + i18n.t("core.reserve_du_producer")) if acc == producer else "")
                  if lvl == "plafond" else i18n.t("evt.nouvelles_taches_reroutees_ou_mises_en"))
        effect += (" " + i18n.t("evt.en_file", nq)) if nq else ""
        msg = {"title": i18n.t("evt.producer_quota", acc, lvl), "tag": f"quota-{acc}", "url": "/",
               "body": short(quota_guard.state_text(st).split(" — ", 1)[-1], 160)
               + ("\n" + i18n.t("evt.tache_en_cours_sur_ce_compte", n, 's' if n > 1 else '', effect))}
        if push is None:
            import webpush
            push = webpush.send_all
        ok, errors = push(msg)
        log({"quota_push": acc, "level": lvl, "why": ws["why"], "devices": ok, "errors": errors})
        if ok or not errors:
            sent[key] = {"level": lvl, "resets": ws["resets"], "at": now_iso(now)}
            done.append(msg)
    return done


def budget_alerts(state, now, push=None):
    """Projection alerts (docs/quota-budget.md#alerts): Web Push to the Director when, at the current velocity, a
    window of the Producer's account would cross its limit (block threshold of the hard limit) before the end of the
    current 5 h window, while it is still under it. Once per account, window and 5 h window; quiet hours: pushed
    back (not marked sent). Never wakes the Producer. Returns the messages sent."""
    if now - state.get("budget_at", 0) < QUOTA_EVERY:
        return []
    state["budget_at"] = now
    cfg = core.load_config()
    producer = core.producer_account(cfg)
    qb = core._quota_budget()
    sent = {k: v for k, v in (state.get("budget_pushed") or {}).items() if (v.get("resets") or 0) > now - 86400}
    state["budget_pushed"] = sent
    if quiet_hour(dt.datetime.fromtimestamp(now).hour):
        return []
    b = qb.budgets(cfg, producer, now, running=core.running_specs(cfg)).get(producer) or {}
    done = []
    for win, resets in qb.alerts(b):
        key = f"{producer}|{win}|{round(resets / 900)}"
        if key in sent:
            continue
        msg = {"title": i18n.t("budget.alerte_titre", producer), "tag": f"budget-{producer}-{win}", "url": "/",
               "body": qb.alert_text(b, win)}
        if push is None:
            import webpush
            push = webpush.send_all
        ok, errors = push(msg)
        log({"budget_push": producer, "win": win, "devices": ok, "errors": errors})
        if ok or not errors:
            sent[key] = {"resets": resets, "at": now_iso(now)}
            done.append(msg)
    return done


def producer_pass(state, now, push=None):
    """Instructions, settings or hooks of the Producer changed outside a deployment (producer_watch): one Web Push per
    change, held during quiet hours, tried again until a device gets it. Never wakes the Producer. Returns the files."""
    if now - state.get("watch_at", 0) < WATCH_EVERY:
        return []
    state["watch_at"] = now
    mem = state.setdefault("producer_watch", {})
    items = producer_watch.due(mem, now)
    if not items:
        return []
    if mem.get("logged") != items:
        log({"producer_changed": sorted(items)})
        mem["logged"] = items
    if quiet_hour(dt.datetime.fromtimestamp(now).hour) or now < mem.get("retry_at", 0):
        return []
    names = sorted(items)
    msg = {"title": i18n.t("evt.consignes_modifiees"), "tag": "producer-watch", "url": "/",
           "body": i18n.t("evt.consignes_modifiees_corps", ", ".join(names[:4]) + (f" (+{len(names) - 4})" if len(names) > 4 else ""))}
    if push is None:
        import webpush
        push = webpush.send_all
    ok, errors = push(msg)
    log({"producer_watch_push": names, "devices": ok, "errors": errors})
    if not ok:
        mem["retry_at"] = now + WATCH_RETRY
        return []
    producer_watch.told(mem, items)
    return names


def survival_pass(state, now, push=None):
    """Hard limit of the Producer's account (survival mode): cuts and requeues its running tasks, stops the meeting
    turns on its machines (core.survival_sweep), then a one-line Web Push to the Director per blocking window (5 h or 7 d)
    (quiet hours: pushed back). Never wakes the Producer. Returns the result of the sweep (or None)."""
    if now - state.get("survival_at", 0) < SURVIVAL_EVERY:
        return None
    state["survival_at"] = now
    cfg = core.load_config()
    res = core.survival_sweep(cfg, stop=lambda: STOP["asked"])
    failed = {c["task"]: c["error"] for c in res["late"] if c.get("error")}
    if len(res["late"]) > len(failed) or failed != state.get("survival_failed", {}):  # the same error is logged once
        log({"survival_late": res["late"]})
    state["survival_failed"] = failed
    surv = res["surv"]
    sent = {k: v for k, v in (state.get("survival_pushed") or {}).items() if (v.get("resets") or 0) > now - 86400}
    state["survival_pushed"] = sent
    if not surv.get("active"):
        return res
    if res["cut"] or res["meetings"]:
        log({"survival_cut": [c.get("task") for c in res["cut"]], "requeued": [c.get("requeued") for c in res["cut"]],
             "errors": [c["error"] for c in res["cut"] if c.get("error")], "meetings": res["meetings"],
             "why": surv.get("why")})
    pend = state.setdefault("survival_counts", {})
    key = str(round((surv.get("resets") or 0) / 900))
    c = pend.setdefault(key, {"cut": 0, "meetings": 0})
    c["cut"] += sum(1 for x in res["late"] + res["cut"] if x.get("requeued"))
    c["meetings"] += len(res["meetings"])
    for k in [k for k in pend if k != key]:
        del pend[k]
    if key in sent or quiet_hour(dt.datetime.fromtimestamp(now).hour):
        return res
    what = []
    if c["cut"]:
        what.append(i18n.t("evt.tache_coupee_et_remise_en_file", c['cut'], 's' if c['cut'] > 1 else '', 's' if c['cut'] > 1 else '', 's' if c['cut'] > 1 else ''))
    if c["meetings"]:
        what.append(i18n.t("evt.tour_de_reunion_arrete", c['meetings'], 's' if c['meetings'] > 1 else '', 's' if c['meetings'] > 1 else ''))
    msg = {"title": i18n.t("evt.producer_limite_dure_quota", surv.get('account')), "tag": f"survie-{surv.get('account')}",
           "url": "/", "body": i18n.t("evt.survie_corps", surv.get("win", "5h"), _pct(surv["used"]), _pct(surv["threshold"]),
           ", ".join(what) + i18n.t("lang.list_separator") if what else "", i18n.t("evt.plus_rien_ne_part_avant_le", quota_guard.hm(surv['resets'])))}
    if push is None:
        import webpush
        push = webpush.send_all
    ok, errors = push(msg)
    log({"survival_push": surv.get("account"), "devices": ok, "errors": errors})
    if ok or not errors:
        sent[key] = {"resets": surv.get("resets"), "at": now_iso(now)}
    return res


def deliver(state, now, send, push):
    # The Director (Web Push), outside quiet hours
    pp = state.get("push_pending") or []
    if pp and not quiet_hour(dt.datetime.fromtimestamp(now).hour):
        pp = still_due(pp, "push")
        if pp is not None:
            state["push_pending"] = pp
    if pp and not quiet_hour(dt.datetime.fromtimestamp(now).hour):
        try:
            if push is None:
                import webpush
                push = webpush.send_all
            ok, errors = push(push_message(pp))
            log({"push": [e["id"] for e in pp], "devices": ok, "errors": errors})
            if ok or not errors:
                state["push_pending"] = []
        except Exception as e:  # noqa: BLE001  (the service must not fall over for a notification)
            log({"push_error": repr(e)})
    # Maestro
    pending = state.get("pending") or []
    if not pending:
        state.pop("waiting", None)
        return
    urgent = any(e.get("urgent") for e in pending)
    first = min(e["queued"] for e in pending)
    wakes = [t for t in state.get("wakes", []) if now - t < 3600]
    state["wakes"] = wakes
    if not urgent:
        if now - first < GATHER:
            return
        if len(wakes) >= MAX_WAKES:
            state["waiting"] = i18n.t("evt.plafond_de_reveils_par_heure_atteint", MAX_WAKES)
            return
    if now < state.get("retry_at", 0):
        return
    if not SEND and send is send_to_maestro:
        if state.get("waiting") != i18n.t("evt.envoi_desactive_maestro_events_send_off"):
            state["waiting"] = i18n.t("evt.envoi_desactive_maestro_events_send_off")
            log({"waiting": state["waiting"], "ids": [e["id"] for e in pending]})
        return
    ok, why = maestro_free() if send is send_to_maestro else (True, "")
    if not ok:
        state["waiting"] = why
        return
    pending = still_due(pending, "maestro")
    if pending is None:
        state["waiting"] = i18n.t("evt.registre_illisible_ecriture_en_cours_rel")
        return
    state["pending"] = pending
    if not pending:
        state.pop("waiting", None)
        return
    text = maestro_message(pending)
    try:
        send(text)
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        state["waiting"] = i18n.t("evt.envoi_rate", e)
        state["retry_at"] = now + (INTERVAL if any(v in str(e) for v in i18n.variants("evt.le_bureau_envoie_un_message_en")) else RETRY_AFTER)
        log({"send_error": str(e), "ids": [x["id"] for x in pending]})
        return
    wakes.append(now)
    state["wakes"], state["pending"] = wakes, []
    state.pop("waiting", None)
    log({"sent": [e["id"] for e in pending], "text": text})


def run():
    EV.mkdir(parents=True, exist_ok=True)
    single = open(EV / "service.lock", "a+")
    try:
        fcntl.flock(single, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print(i18n.t("evt.maestro_events_tourne_deja_sortie"), flush=True)
        return 0
    signal.signal(signal.SIGTERM, ask_stop)
    SEND_LOCK.touch()  # the desk only opens it (ProtectHome=read-only): it must exist
    state = load_json(STATE, {}) or {}
    state.pop("loops_cache", None)
    print(i18n.t("evt.maestro_events_envoi_a_maestro_tmux", LOOPS, i18n.t("evt.active") if SEND else i18n.t("evt.desactive"), TMUX[2], TARGET, INTERVAL), flush=True)
    n, written = 0, None

    def save():
        nonlocal written
        text = json.dumps(state)
        if text != written:
            write_json(STATE, state)
            written = text

    while not STOP["asked"]:
        try:
            tick(state, save=save)
            state["alive"] = now_iso()
            save()
            ALIVE.touch()
            n += 1
            if n % 240 == 0:
                trim_log()
        except Exception as e:  # noqa: BLE001  (the loop must never die)
            print(f"maestro-events : {e!r}", flush=True)
        nap(INTERVAL)
    save()  # the last run may have failed before its own
    return 0


def show():
    """--check: state of each subscription, without writing or sending anything."""
    use_service_env()
    state = json.loads(json.dumps(load_json(STATE, {}) or {}))
    reg = load_json(LOOPS, {}) or {}
    items = reg.get("items") or []
    w = World(state)
    w.loops = items
    rows = check(state, items, w)
    if not rows:
        print(i18n.t("evt.aucun_abonnement_aucun_element_todo_open"))
    for it, sub, v, why, ev in rows:
        mark = {True: "✓", False: "✗", None: "?"}[v]
        fired = i18n.t("evt.declenche", now_iso(sub['fired_at'])) if sub.get("fired_at") and not ev else ""
        print(f"{mark} [{it['id']}] {why}{fired}{' ' + i18n.t('evt.se_declencherait_maintenant') if ev else ''}")
    real = load_json(STATE, {}) or {}
    if real.get("pending"):
        print(i18n.t("evt.en_attente_d_envoi", [e['id'] for e in real['pending']], real.get('waiting') or 'regroupement'))
    if ci := ci_watch.describe(real):
        print(ci)
    ok, why = maestro_free()
    try:
        age = time.time() - ALIVE.stat().st_mtime
        svc = i18n.t("evt.service_actif_dernier_passage_il_y", round(age)) if age < 4 * INTERVAL else i18n.t("evt.service_arrete_dernier_passage_il_y", round(age / 60))
    except OSError:
        svc = i18n.t("evt.service_jamais_lance")
    print(i18n.t("evt.maestro_etat_service", i18n.t('evt.disponible') if ok else i18n.t('evt.pas_disponible') + ' ' + why, svc))
    try:
        cfg = core.load_config()
        for st in quota_guard.states(cfg, core.producer_account(cfg)).values():
            print("Quota " + quota_guard.state_text(st))
        sv = core.survival_state(cfg)
        hard = (sv.get('account'), round(sv.get('threshold') or 0), sv.get('why'))
        print(i18n.t("evt.limite_dure_atteinte", *hard) if sv.get('active') else i18n.t("evt.limite_dure_non_atteinte", *hard))
        for q in core.queued_tasks():
            print(i18n.t("evt.en_file_2", q['id'], q['project'], q['kind'], q['meta']['queued'].get('why') or '?'))
    except Exception as e:  # noqa: BLE001
        print(i18n.t("evt.quota_niveaux_non_calcules", repr(e)))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help=i18n.t("evt.evaluer_une_fois_et_afficher_sans"))
    ap.add_argument("--start-queued", metavar="TASK_ID", help=i18n.t("evt.lancer_une_tache_de_la_file"))
    ap.add_argument("--slip-flush", metavar="TASK_ID", help=i18n.t("evt.relancer_les_messages_non_lus"))
    ap.add_argument("--card-return", metavar="TASK_ID", help=i18n.t("evt.card_return_help"))
    a = ap.parse_args()
    if a.card_return:
        print(json.dumps(core.card_return(a.card_return), ensure_ascii=False))
        return 0
    if a.slip_flush:
        try:
            print(core.slip_flush(a.slip_flush) or "")
        except Exception as e:  # noqa: BLE001
            print(e)
            return SLIP_REFUSED
        return 0
    if a.start_queued:
        print(core.start_queued(a.start_queued))
        return 0
    return show() if a.check else run()


if __name__ == "__main__":
    sys.exit(main())
