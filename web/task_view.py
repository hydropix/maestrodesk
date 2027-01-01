"""Tasks as the desk shows them: rows of the lists and of the history per PC, window of a task (activity, usage, injected
messages), file cited by a report. web/app.py imports every name of this file again and gives it DOCS, KEEP and FILE_CACHE."""
import json
import re
import time

import server as dispatch  # registry, task reading
import files
import i18n
from task_titles import TASK_SPLIT, task_title

DOCS = KEEP = FILE_CACHE = None  # set by app.py: card identity, files kept for the boxes, copies of the files of the tasks


# ---------- tasks, machines ----------

def question_of(out):
    return dispatch.question_of((out or {}).get("result"))


def task_row(d, meta, st, now):
    out = dispatch.read_output(d) if st != "running" else None
    try:
        started = time.mktime(time.strptime(meta["started"], "%Y-%m-%d %H:%M:%S"))
    except (KeyError, ValueError):
        started = now
    exit_file = d / "exit"
    ended = exit_file.stat().st_mtime if exit_file.exists() else None
    return {
        "id": meta["task_id"], "title": task_title(d, meta), "project": meta["project"], "machine": meta["machine"], "state": st,
        "seen": bool(meta.get("seen")), "parent": meta.get("parent"), "direct": bool(meta.get("direct")),
        "leftover": (d / "leftover").exists(),
        "prompt": meta.get("prompt_preview", ""),
        "age": round(now - started), "duration": round((ended or now) - started),
        "ended_ago": round(now - ended) if ended else None,
        "question": question_of(out) if st == "needs_input" else "",
        "asked_ts": (ended or started) if st == "needs_input" else None,  # rank in "To decide"; absolute: ended_ago is rounded
        "blocked": dispatch.blocked_of(d, st) if st == "running" else None,  # worker ATTENTE: line (docs/tasks.md#blocked-tasks)
        "dismissed": dismissed_of(meta) if st == "needs_input" else None,
        "files": files.public(files.task_extract(out, meta)),
        "cause": unreachable_cause(meta, st, short=True),
        **quota_info(meta, st),
    }


def unreachable_cause(meta, st, short=False):
    """Failure because the PC stopped answering (`unreachable`, docs/tasks.md#unreachable-machine): the sentence the
    desk shows before the raw ssh error, otherwise "". The Producer's text (core.unreachable_text) names its tools.
    short: the lists' version (history, chat card), the windows have the full one."""
    u = meta.get("unreachable")
    if st not in ("failed", "interrupted") or not isinstance(u, dict) or meta.get("survival_cut"):
        return ""
    machine, hm = u.get("machine") or meta.get("machine"), lambda t: time.strftime("%H:%M", time.localtime(t or 0))
    lost = hm(u.get("at") if u.get("ssh") else u.get("since"))
    if u.get("back"):
        back = hm(u["back"])
        return i18n.t("srv.pc_injoignable_revenu_court", machine, lost, back) if short else \
            i18n.t("srv.pc_injoignable_revenu", machine, lost, back)
    if short:
        return i18n.t("srv.pc_injoignable_court", machine, lost)
    if u.get("ssh"):
        return i18n.t("srv.pc_injoignable_coupure", machine, hm(u.get("at")))
    return i18n.t("srv.pc_injoignable_depuis", machine, hm(u.get("since")), u.get("minutes"))


def quota_info(meta, st):
    """Quota queue / rerouting (dispatch, docs/quota.md): texts for the desk."""
    res = {}
    q = meta.get("queued") if st == "queued" else None
    if isinstance(q, dict):
        res["queued"] = str(q.get("why") or "quota")
        if q.get("wait") == "session":  # follow-up waiting for the task that uses its session: nothing to do with quota
            res["waits_task"] = str(q.get("blocker") or "?")
    fq = meta.get("from_queue")
    if isinstance(fq, dict) and fq.get("waited_s") is not None:
        res["waited"] = round(fq["waited_s"])
    if meta.get("rerouted_from"):
        res["rerouted"] = str(meta["rerouted_from"])
    return res


def dismissed_of(meta):
    """Question dismissed (dispatch.dismiss_question): {at, note}, otherwise None."""
    d = meta.get("dismissed")
    return {"at": str(d.get("at", "")), "note": str(d.get("note", ""))} if isinstance(d, dict) else None


_STARTED = {}  # folder name -> start date of the task ("YYYY-MM-DD HH:MM:SS"), which does not change once it is launched


def _started(d):
    """Start date of a task, sortable. Missing or unreadable: date of its meta.json, asked again at the next reading."""
    at = _STARTED.get(d.name)
    if at is None:
        try:
            meta = dispatch.read_meta(d)
            at = time.strftime("%Y-%m-%d %H:%M:%S", time.strptime(meta["started"], "%Y-%m-%d %H:%M:%S"))
            if not meta.get("queued"):  # queued: dated again when it is launched
                _STARTED[d.name] = at
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            try:
                at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime((d / "meta.json").stat().st_mtime))
            except OSError:  # folder just removed
                at = ""
    return at


def task_dirs():
    """Task folders, from most recent to oldest. By start date: the name (MMDD-HHMMSS-xxxx) has no year."""
    return sorted((d for d in dispatch.TASKS.iterdir() if (d / "meta.json").exists()), key=lambda d: (_started(d), d.name), reverse=True)


def _answers(d, meta, st=None):
    """Tasks whose question no longer waits because of this one: its parent; a report sent back to its lead for the format of its
    card (`card_return`) only while the send-back stands in for it (dispatch.card_holds): otherwise its card is shown again."""
    back, parent = meta.get("card_return"), meta.get("parent")
    res = {parent} if parent and parent != back else set()
    if back:
        try:
            if dispatch.card_holds(d, meta, st or dispatch.state_of(d)):
                res.add(back)
        except (OSError, ValueError):
            pass
    return res


def list_tasks(limit=40, dirs=None):
    rows, answered = [], set()
    now = time.time()
    for d in (task_dirs() if dirs is None else dirs)[:limit]:
        try:
            meta, st = dispatch.read_meta(d), dispatch.state_of(d)
        except (OSError, json.JSONDecodeError):
            continue
        mine = _answers(d, meta, st)
        answered |= mine
        rows.append({**task_row(d, meta, st, now), "answers": sorted(mine)})
    for r in rows:
        r["answered"] = r["id"] in answered or bool(r.get("dismissed"))
    return rows


# History per PC (PC card): beyond the 40 recent tasks, the oldest ones of each machine
# up to MACHINE_HIST per machine. Machine and parent of a folder do not change (cache without end);
# the row of a finished task is kept as long as its files do not move (out.json can weigh MBs).
MACHINE_HIST = 20
_DIR_INFO = {}   # folder name -> (machine, parent, card_return)
_OLD_ROWS = {}   # folder name -> (file signature, row without durations, started, ended)


def _dir_info(d):
    info = _DIR_INFO.get(d.name)
    if info is None:
        meta = dispatch.read_meta(d)
        info = _DIR_INFO[d.name] = (meta.get("machine"), meta.get("parent"), meta.get("card_return"))
    return info


def _sig(d):
    sig = []
    for n in ("meta.json", "exit", "out.json", "leftover"):
        try:
            st = (d / n).stat()
            sig.append((st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append(None)
    return tuple(sig)


def _old_row(d, now):
    sig, hit = _sig(d), _OLD_ROWS.get(d.name)
    if hit and hit[0] == sig:
        row = dict(hit[1])
    else:
        meta, st = dispatch.read_meta(d), dispatch.state_of(d)
        row = task_row(d, meta, st, now)
        if st != "running":
            started = now - row["age"]
            ended = started + row["duration"] if row["ended_ago"] is not None else None
            _OLD_ROWS[d.name] = (sig, {**row, "_started": started, "_ended": ended})
            return row
    started, ended = row.pop("_started"), row.pop("_ended")
    row.update(age=round(now - started), duration=round((ended or now) - started),
               ended_ago=round(now - ended) if ended is not None else None)
    return row


def older_tasks(tasks, dirs, limit=40, per=MACHINE_HIST):
    """Tasks outside the `limit` most recent, to complete the history of each machine up to `per`."""
    count, parents, picked = {}, set(), []
    for t in tasks:
        count[t["machine"]] = count.get(t["machine"], 0) + 1
        parents |= set(t.get("answers") or ())
    now = time.time()
    for d in dirs[limit:]:
        try:
            machine, parent, back = _dir_info(d)
            parents |= _answers(d, dispatch.read_meta(d) if back else {"parent": parent})
        except (OSError, json.JSONDecodeError):
            continue
        if count.get(machine, 0) >= per:
            continue
        try:
            row = _old_row(d, now)
        except (OSError, json.JSONDecodeError, KeyError):
            continue
        count[machine] = count.get(machine, 0) + 1
        picked.append(row)
    for r in picked:
        r["answered"] = r["id"] in parents or bool(r.get("dismissed"))
    live = {d.name for d in dirs}
    for k in [k for k in _OLD_ROWS if k not in live]:
        del _OLD_ROWS[k]
    return picked


ACTIVITY_TAIL = 96 * 1024
TOOL_ARG = ("command", "file_path", "path", "pattern", "url", "query", "description", "prompt")


def _tool_line(b):
    inp = b.get("input") if isinstance(b.get("input"), dict) else {}
    arg = next((inp[k] for k in TOOL_ARG if isinstance(inp.get(k), str) and inp[k].strip()), "")
    return {"k": "tool", "name": str(b.get("name", "?"))[:60], "text": " ".join(arg.split())[:240]}


def activity(d, limit=14):
    """Latest actions of the worker, read from the end of the stream-json flow (out.json):
    assistant texts and tool calls, from oldest to newest."""
    out = d / "out.json"
    try:
        size = out.stat().st_size
        with out.open("rb") as f:
            f.seek(max(0, size - ACTIVITY_TAIL))
            lines = f.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    if size > ACTIVITY_TAIL:
        lines = lines[1:]  # first line probably cut
    res = []
    for line in lines:
        if '"assistant"' not in line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = ev.get("message") if isinstance(ev, dict) and ev.get("type") == "assistant" else None
        for b in (msg or {}).get("content") or []:
            if b.get("type") == "text" and b.get("text", "").strip():
                res.append({"k": "text", "text": b["text"].strip()[-600:]})
            elif b.get("type") == "tool_use":
                res.append(_tool_line(b))
    return res[-limit:]


def task_detail(task_id):
    if not re.fullmatch(r"[\w-]{1,64}", task_id):
        raise ValueError(i18n.t("srv.identifiant_invalide"))
    d = dispatch.task_dir(task_id)
    st = dispatch.state_of(d)  # before read_meta: may close the task (leftover)
    meta, out = dispatch.read_meta(d), dispatch.read_output(d)
    prompt = (d / "prompt.txt").read_text(encoding="utf-8", errors="replace")
    prompt = TASK_SPLIT.split(prompt, 1)[-1]
    res = {"id": task_id, "title": task_title(d, meta), "state": st, "project": meta["project"], "machine": meta["machine"],
           "started": meta.get("started"), "parent": meta.get("parent"), "direct": bool(meta.get("direct")),
           "leftover": bool(meta.get("leftover_processes")), "prompt": prompt[:20000], "session": (out or {}).get("session_id") or meta.get("session_id"),
           "result": ((out or {}).get("result") or "")[:30000], "activity": activity(d)}
    try:  # core.run_model: absent from a dispatch older than the desk
        used = dispatch.run_model(d)
    except AttributeError:
        used = ""
    res.update(model=meta.get("model") or "", effort=meta.get("effort") or "", model_used=used,
               dismissed=dismissed_of(meta) if st == "needs_input" else None)
    res.update(quota_info(meta, st), cause=unreachable_cause(meta, st))
    if st == "interrupted":
        try:  # core.interruption_of: absent from a dispatch older than the desk
            res["interrupted"] = dispatch.interruption_of(d)
        except AttributeError:
            pass
    if st in ("failed", "interrupted") and (d / "err.log").exists():
        res["errors"] = (d / "err.log").read_text(encoding="utf-8", errors="replace")[-3000:]
    if meta.get("launcher_lost") and hasattr(dispatch, "launcher_lost_text"):
        res["errors"] = (dispatch.launcher_lost_text(meta) + "\n" + res.get("errors", "")).strip()
    res["files"] = DOCS.annotate(task_id, files.public(files.task_extract(out, meta)))
    res["slips"] = slips_view(d, meta)
    res["usage"] = usage_view(d, meta, out)
    return res


def usage_view(d, meta, out):
    """Context, tokens and API-equivalent cost of the task (core.task_usage, docs/tasks.md#consumption); None
    when unknown or with a dispatch older than the desk. Never breaks the window."""
    try:
        return dispatch.task_usage(d, meta, out)
    except AttributeError:
        return None
    except Exception:  # noqa: BLE001 - a malformed out.json must not hide the task
        return None


def slips_view(d, meta):
    """Injected messages of the task for its window: who, when, text, state (pending | read | late | sent |
    dropped), read time, follow-up task."""
    try:  # core.slips_of: absent from a dispatch older than the desk
        slips = dispatch.slips_of(d, meta)
    except AttributeError:
        return []
    return [{"at": s.get("at"), "by": s.get("by"), "text": (s.get("text") or "")[:4000], "state": s["state"],
             "read_at": s.get("read_at"), "sent_to": s.get("sent_to")} for s in slips]


def task_file(task_id, n, kept=True):
    """File n cited in the task report: copy kept for a Director box (kept), otherwise read in
    place (local machine) or copied from the PC."""
    if not re.fullmatch(r"[\w-]{1,64}", task_id or "") or not re.fullmatch(r"\d{1,3}", n or ""):
        raise files.FileError(400, i18n.t("srv.parametres_invalides"))
    local = KEEP.task_file(task_id, n) if kept else None
    try:
        d = dispatch.task_dir(task_id)
    except ValueError as e:
        raise files.FileError(404, str(e))
    meta, out = dispatch.read_meta(d), dispatch.read_output(d)
    entries = files.task_extract(out, meta)
    if int(n) >= len(entries):
        raise files.FileError(404, i18n.t("srv.fichier_non_cite_dans_le_compte"))
    machine = dispatch.load_config()["machines"].get(meta["machine"])
    if not machine:
        raise files.FileError(404, i18n.t("srv.machine_inconnue", meta['machine']))
    entry = entries[int(n)]
    files.refuse_sensitive(entry["path"])  # also a copy kept for a box
    if local:
        return entry, local
    return entry, FILE_CACHE.get(task_id, int(n), entry, machine, name=meta["machine"])
