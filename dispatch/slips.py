"""Part of core.py (loaded by `_part`, docs/architecture.md#parts-of-corepy); it never imports core.
Messages injected into a running task: mailbox, state of each message, relaunch of the unread ones; delegation signals:
reminder to a running task, advice on a long chain, sub-agents in `tasks`."""
import fcntl
import json
import os
import time
import uuid
from pathlib import Path

import i18n
import prompts
import settings
from reports import _jsonl
from stream_out import read_output
from task_state import NEW_TURN, scan_stream, session_task, state_of
from task_store import TASKS, load_config, read_meta, task_dir
from token_usage import stream_usage

freeze_check = survival_block = None  # set by core.py: rules of quota_routing.py, which imports this part


def _P(*a, **kw) -> str:
    return prompts.render(*a, **kw)


# ---------- messages injected into a running task (docs/tasks.md#injecting-a-message-into-a-running-task) ----------
# claude -p --input-format stream-json reads a user message that arrived during a turn as soon as the tool in
# progress ends (same turn, no interruption); arrived after the `result`, it opens a new turn (checked on 2026-12-09:
# host 2.1.341, Windows PC 2.1.337 over SSH). Task files: `inbox.jsonl` (mailbox read by the
# WRAPPER), `inbox.lock`, `inbox.read` (read times), `inbox.closed` (mailbox closed), `after.jsonl` (nothing:
# trace of messages that cannot be sent, earlier task or closed mailbox), `slips.jsonl` (one injected message per line:
# id, at, by, text, via inbox|after, n = mailbox line, relay|desk = the user's own request), `slips_sent.json`
# (id → relaunch task), `slips_sending.json` (relaunch being sent: see _sent_before). Header: `slip_wrap` (the Producer or dispatch), `slip_wrap_user` when the message carries the
# user's request (Producer's `follow_up(relay=True)`, or written on the desk): the worker's permission classifier
# must see it as the user's (frictions of 2026-12-19: injected instructions refused as "not wanted").

SLIP_MAX = 20_000
SLIP_WRAP = _P("slip_wrap")
SLIP_WRAP_USER = _P("slip_wrap_user")
SLIP_LATE = _P("slip_late") + "\n\n"


def _inbox_line(text: str) -> str:
    return json.dumps({"type": "user", "message": {"role": "user", "content": text}}, ensure_ascii=False) + "\n"


class _InboxLock:
    """Lock of the mailbox (flock, shared with the WRAPPER: `flock 9` on inbox.lock)."""

    def __init__(self, d: Path):
        self.path = d / "inbox.lock"

    def __enter__(self):
        self.f = open(self.path, "a")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def _replays(d: Path) -> int:
    """Mailbox lines read by claude according to out.json (`"isReplay":true`), if inbox.read is behind."""
    try:
        with (d / "out.json").open("rb") as f:
            return sum(1 for raw in f if b'"isReplay":true' in raw)
    except OSError:
        return 0


def slip_text(slip: dict) -> str:
    at = time.strftime("%H:%M", time.localtime(slip.get("at") or time.time()))
    if slip.get("desk") or slip.get("relay"):  # the user's own request; never claimed otherwise
        by = _P("slip_by_desk" if slip.get("desk") else "slip_by_relay")
        return SLIP_WRAP_USER.format(by=by, at=at, text=slip.get("text") or "")
    return SLIP_WRAP.format(by=slip.get("by") or _P("slip_by_default"), at=at, text=slip.get("text") or "")


def slips_of(d: Path, meta: dict | None = None) -> list[dict]:
    """Injected messages of a task with their state: pending (not read yet, the task is running), read (read_at),
    late (task finished without having read it: automatic relaunch to come), sent (relaunched: sent_to), dropped (task
    cancelled, or dispatch's own reminder (`auto`) never read)."""
    slips = _jsonl(d / "slips.jsonl")
    if not slips:
        return []
    meta = meta or read_meta(d)
    try:
        sent = json.loads((d / "slips_sent.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        sent = {}
    try:
        reads = [float(x) for x in (d / "inbox.read").read_text().split()]
    except (OSError, ValueError):
        reads = []
    ended = (d / "exit").exists()
    n_read = len(reads)
    if ended and not meta.get("cancelled") and any(s.get("via") == "inbox" and (s.get("n") or 0) > n_read for s in slips):
        n_read = max(n_read, _replays(d))  # wrapper killed before noting the read
    res = []
    for s in slips:
        s = dict(s)
        if s.get("id") in sent:
            s.update(state="sent", sent_to=sent[s["id"]].get("to"), sent_at=sent[s["id"]].get("at"))
        elif s.get("via") == "inbox" and (s.get("n") or 0) <= n_read:
            n = s["n"]
            s.update(state="read", read_at=reads[n - 1] if n <= len(reads) else None)
        elif meta.get("cancelled") or (ended and s.get("auto")):
            s["state"] = "dropped"
        else:
            s["state"] = "late" if ended else "pending"
        res.append(s)
    return res


def slips_flag(d: Path, meta: dict, st: str) -> str:
    """Mention of the injected messages for `tasks`."""
    slips = slips_of(d, meta)
    if not slips:
        return ""
    by = lambda k: [s for s in slips if s["state"] == k]
    parts = []
    if by("pending"):
        parts.append(i18n.t("core.message_s_glisse_s_non_lu", len(by('pending'))))
    if by("read"):
        parts.append(f"{len(by('read'))} lu(s)")
    if by("late"):
        parts.append(i18n.t("core.non_lu_s_avant_la_fin", len(by('late'))))
    if by("sent"):
        parts.append((i18n.t("core.non_lu_s_relance_s_dans") + " ") + ", ".join(sorted({s.get('sent_to') or '?' for s in by('sent')})))
    if by("dropped"):
        parts.append(i18n.t("core.jamais_lu_s_tache_annulee", len(by('dropped'))))
    return (" " + i18n.t("core.glisses") + " ") + " ; ".join(parts) + "]"


def slips_lines(d: Path, meta: dict) -> str:
    """Injected messages for task_result."""
    rows = []
    for s in slips_of(d, meta):
        at = time.strftime("%H:%M", time.localtime(s.get("at") or 0))
        what = {"pending": i18n.t("core.pas_encore_lu"),
                "read": i18n.t("core.lu") + ((" " + i18n.t("core.a", time.strftime('%H:%M', time.localtime(s['read_at'])))) if s.get("read_at") else ""),
                "late": i18n.t("core.non_lu_arrive_apres_la_fin"),
                "sent": i18n.t("core.non_lu_relance_dans", s.get('sent_to')), "dropped": i18n.t("ui.jamais_lu_tache_annulee")}[s["state"]]
        text = " ".join((s.get("text") or "").split())
        rows.append(i18n.t("core.par", at, s.get('by'), what, text[:160], '…' if len(text) > 160 else ''))
    return ((i18n.t("core.messages_glisses") + "\n") + "\n".join(rows) + "\n") if rows else ""


def live_task(task_id: str) -> str | None:
    """Task that currently runs the session of task_id (itself or a continuation), otherwise None."""
    d = task_dir(task_id)
    if state_of(d) == "running":
        return task_id
    meta = read_meta(d)
    session = (read_output(d) or {}).get("session_id") or meta.get("session_id")
    return session_task(session, task_id)


def slip(task_id: str, text: str, by: str | None = None, live_only: bool = False, relay: bool = False,
         desk: bool = False) -> dict:
    """Injects a message into the running task task_id: appended to its mailbox (read by claude as soon as its current
    action ends); task from before injected messages or mailbox already closed: kept in after.jsonl, relaunched as a
    follow_up at the end (slip_flush, maestro-events). Refusal (ValueError): frozen account, Producer's survival mode.
    live_only: mailbox closed = nothing written, via None; the message is marked `auto` and is dropped, never
    relaunched, if the task ends without reading it (dispatch's own reminders). relay: the Producer passes on the
    user's request or decision; desk: written by the user on the desk; either one → header `slip_wrap_user` (kept in
    the record, so a relaunch keeps it). Returns {task, id, via}."""
    text = (text or "").replace("\r\n", "\n").strip()
    if not text or len(text) > SLIP_MAX:
        raise ValueError(i18n.t("core.message_vide_ou_trop_long_caracteres", SLIP_MAX))
    d = task_dir(task_id)
    meta = read_meta(d)
    cfg = load_config()
    if meta.get("project") in cfg["projects"]:
        freeze_check(cfg, meta["project"])  # account freeze: nothing goes through
        survival_block(cfg, meta["project"])  # Producer's survival mode: nothing is injected
    rec = {"id": uuid.uuid4().hex[:8], "at": time.time(), "by": by or _P("slip_by_default"), "text": text,
           **({"auto": True} if live_only else {}), **({"desk": True} if desk else {"relay": True} if relay else {})}
    with _InboxLock(d):
        live = (d / "inbox.jsonl").exists() and not (d / "inbox.closed").exists() and not (d / "exit").exists()
        if live:
            with (d / "inbox.jsonl").open("rb") as f:
                rec["n"] = sum(1 for _ in f) + 1
            rec["via"] = "inbox"
            with (d / "inbox.jsonl").open("a", encoding="utf-8") as f:
                f.write(_inbox_line(slip_text(rec)))
        elif live_only:
            return {"task": task_id, "id": None, "via": None}
        else:
            rec["via"] = "after"
            with (d / "after.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        with (d / "slips.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return {"task": task_id, "id": rec["id"], "via": rec["via"]}


def slip_reply(r: dict) -> str:
    if r["via"] == "inbox":
        return (i18n.t("core.message_glisse_dans_la_tache_en", r['task']))
    return (i18n.t("core.tache_en_cours_lancee_avant_les", r['task']))


def _mark_sent(d: Path, ids: list[str], to: str) -> None:
    with _InboxLock(d):
        try:
            sent = json.loads((d / "slips_sent.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            sent = {}
        for i in ids:
            sent[i] = {"to": to, "at": time.time()}
        tmp = d / f".slips_sent.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(sent, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, d / "slips_sent.json")


def late_slips(d: Path) -> list[dict]:
    if not (d / "slips.jsonl").exists() or not (d / "exit").exists():
        return []
    return [s for s in slips_of(d) if s["state"] == "late"]


SENDING = "slips_sending.json"  # {ids, text, at}: written just before a relaunch, removed once it is in slips_sent.json


def _delivered(d: Path, text: str, since: float) -> str | None:
    """Task that holds `text` (whole relaunch) in its prompt or its mailbox, written after `since`; not the task folder d.
    A folder whose launch failed before the worker started (neither meta.json nor out.json) does not count."""
    quoted = json.dumps(text, ensure_ascii=False)[1:-1]
    for o in sorted(TASKS.iterdir()):
        if o == d or not ((o / "meta.json").exists() or (o / "out.json").exists()):
            continue
        for name, want in (("prompt.txt", text), ("inbox.jsonl", quoted), ("after.jsonl", quoted)):
            try:
                if (o / name).stat().st_mtime >= since - 2 and want in (o / name).read_text(encoding="utf-8", errors="replace"):
                    return o.name
            except OSError:
                continue
    return None


def _sent_before(d: Path) -> None:
    """A relaunch cut between the launch and its record (process killed, end of the launch not known) is recorded now when the
    message did leave: otherwise it would be sent twice."""
    try:
        s = json.loads((d / SENDING).read_text(encoding="utf-8"))
        ids, text, at = list(s["ids"]), str(s["text"]), float(s["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return
    to = _delivered(d, text, at)
    if to:
        _mark_sent(d, ids, to)
        (d / SENDING).unlink(missing_ok=True)


def _sending(d: Path, ids: list[str], text: str) -> None:
    tmp = d / f".slips_sending.{os.getpid()}.tmp"
    tmp.write_text(json.dumps({"ids": ids, "text": text.strip(), "at": time.time()}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, d / SENDING)


def slip_flush(task_id: str, _follow) -> str | None:
    """Injected messages never read from a finished (not cancelled) task: a follow_up of the same session (or injected
    into the continuation already running). Called by maestro-events. Returns the follow_up text, None if nothing to do;
    ValueError (freeze, machine unreachable…): retried later."""
    d = task_dir(task_id)
    if state_of(d) in ("running", "queued", "cancelled"):
        return None
    _sent_before(d)
    late = late_slips(d)
    if not late:
        return None
    ids = [s["id"] for s in late]
    by = f" {i18n.t('srv.et')} ".join(sorted({s.get("by") or i18n.t("core.le_producer") for s in late}))
    msg = SLIP_LATE + "\n\n---\n\n".join(slip_text(s) for s in late)  # each message keeps its own header
    live = live_task(task_id)
    _sending(d, ids, msg)
    if live and live != task_id:
        r = slip(live, msg, by=by)  # outer header: dispatch's relaunch, the Producer variant (claims nothing)
        _mark_sent(d, ids, live)
        (d / SENDING).unlink(missing_ok=True)
        return slip_reply(r)
    text, new = _follow(task_id, msg, extra={"slip_followup": task_id})
    if new:
        _mark_sent(d, ids, new)
        (d / SENDING).unlink(missing_ok=True)
    return text


# ---------- delegation signals (docs/subagents.md#delegation-signals) ----------
# A lead that never delegates fills its context until it is compacted (audit of 2026-12-18: chains of 14 to 33
# follow-ups, up to 1 425 turns and 7 compactions, no sub-agent). maestro-events injects one short reminder into the
# running task: at each new compaction, and after `nudge_turns` turns without a sub-agent (again every `nudge_turns`
# turns). Only into a live mailbox: never an after.jsonl that would relaunch the session. Already sent: nudges.json.
NUDGE_BY = "dispatch"


def _nudge_marks(d: Path) -> dict:
    try:
        m = json.loads((d / "nudges.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return m if isinstance(m, dict) else {}


def nudge_of(d: Path, cfg: dict | None = None) -> tuple[str, str, dict] | None:
    """(kind compact|turns, text, new marks of nudges.json) of the reminder due for the task folder d, or None.
    A compaction wins over the turns (one message) and restarts their count."""
    u = stream_usage(d)
    if not u:
        return None
    done = _nudge_marks(d)
    marks = {**done}
    if u["compactions"] > int(done.get("compact") or 0):
        marks.update(compact=u["compactions"], turns_at=u["turns"])
        return "compact", _P("subagent_nudge_compact").format(n=u["compactions"]), marks
    every = int(settings.get("nudge_turns", cfg) or 0)
    last_sub = u["turns"] - u["turns_since_sub"]
    if every > 0 and u["turns"] - max(last_sub, int(done.get("turns_at") or 0)) >= every:
        marks["turns_at"] = u["turns"]
        return "turns", _P("subagent_nudge_turns").format(n=u["turns_since_sub"]), marks
    return None


def _turn_ended(d: Path) -> bool:
    """The last turn of out.json is over: a `result` with no turn event after it (same rule as the WRAPPER; other events
    ignored). Read from the last 64 KB, the whole stream only if they hold neither."""
    try:
        with (d / "out.json").open("rb") as f:
            f.seek(max(0, f.seek(0, 2) - 65536))
            lines = [x for x in f.read().splitlines() if x.strip()]
    except OSError:
        return True
    if not lines:
        return True
    for raw in reversed(lines):
        head = raw[:400].replace(b" ", b"").decode("utf-8", "replace")
        if any(k in head for k in NEW_TURN) and ('"type":"system"' not in head or NEW_TURN[2] in head):
            return False
        if b'"type":"result"' in raw:
            return True
    info = scan_stream(d)
    return info["result"] is not None and not info["after"]


def nudge_sweep(cfg: dict | None = None) -> list[dict]:
    """Delegation reminders of the running tasks whose mailbox is open (maestro-events). [{task, kind, via|error}]."""
    cfg = cfg or load_config()
    res = []
    for d in TASKS.iterdir() if TASKS.is_dir() else ():
        if (d / "exit").exists() or not (d / "inbox.jsonl").exists() or (d / "inbox.closed").exists():
            continue
        if not (d / "meta.json").exists() or _turn_ended(d):  # between turns: a message would open a new one
            continue
        try:
            due = nudge_of(d, cfg)
        except (OSError, ValueError, KeyError):
            continue
        if not due:
            continue
        kind, text, marks = due
        try:
            r = slip(d.name, text, by=NUDGE_BY, live_only=True)
        except ValueError as e:  # frozen account, survival mode: nothing goes in, tried again later
            res.append({"task": d.name, "kind": kind, "error": str(e)[:200]})
            continue
        if r["via"]:
            (d / "nudges.json").write_text(json.dumps(marks), encoding="utf-8")
        res.append({"task": d.name, "kind": kind, "via": r["via"]})
    return res


def chain_of(task_id: str, limit: int = 500) -> list[Path]:
    """Folders of the chain ending with task_id (follow-ups linked by `parent`), oldest first."""
    out, seen, tid = [], set(), task_id
    while tid and tid not in seen and len(out) < limit:
        seen.add(tid)
        d = TASKS / tid
        if not (d / "meta.json").exists():
            break
        out.append(d)
        try:
            tid = read_meta(d).get("parent")
        except (OSError, ValueError):
            break
    return out[::-1]


def chain_note(task_id: str, cfg: dict | None = None) -> str:
    """Advice added to the follow_up answer once the chain ending with task_id (the new follow-up included) has
    `chain_follow_max` follow-ups or `chain_compact_max` compactions: start afresh with a brief. Never a refusal."""
    fmax = int(settings.get("chain_follow_max", cfg) or 0)
    cmax = int(settings.get("chain_compact_max", cfg) or 0)
    if fmax <= 0 and cmax <= 0:
        return ""
    chain = chain_of(task_id)
    follows, compactions = len(chain) - 1, 0
    if not (fmax > 0 and follows >= fmax):  # each out.json is read whole once: stop as soon as the answer is known
        for d in reversed(chain):
            compactions += (stream_usage(d) or {}).get("compactions", 0)
            if cmax > 0 and compactions >= cmax:
                break
        else:
            return ""
    detail = i18n.t("core.suites_n", follows) + (", " + i18n.t("core.compactions_n", compactions) if compactions else "")
    return " " + i18n.t("core.chaine_longue_nouveau_depart", detail)


def subagent_flag(d: Path) -> str:
    """Sub-agents of a task for its `tasks` row: count, models, compactions; '' without out.json."""
    u = stream_usage(d)
    if not u:
        return ""
    models = ", ".join(f"{k} {v}" for k, v in sorted(u["sub_models"].items()))
    text = i18n.t("core.sous_agents_n", u["sub_started"]) + (f" ({models})" if models else "")
    if u["compactions"]:
        text += ", " + i18n.t("core.compactions_n", u["compactions"])
    return f" [{text}]"
