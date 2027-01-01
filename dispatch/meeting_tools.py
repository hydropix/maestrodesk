"""Part of core.py (loaded by `_part`, docs/architecture.md#parts-of-corepy); it never imports core.
Meetings between the Director and the session of a project: folder, turns, conclusion, thread for the desk, tools of the
Producer; `end_meeting` and `desk_view`, desk tools that read the meetings."""
import fcntl
import json
import os
import re
import time
import uuid
from pathlib import Path

import i18n
import prompts
from desk_tools import MEET_QUIET, bureau_call, desk_log, meeting_activity
from machine_state import check_dir, metrics_of, reach_check, unreachable_error
from lost_workers import release
from runner import TASK_DENIED, launch_local, launch_remote, stop_remote, stop_worker
from stream_out import read_output
from task_state import interruption_of, state_of
from task_store import TASKS, load_config, read_meta, start_key, write_meta

obsolete_check = survival_block = None  # set by core.py: rules of quota_routing.py, which imports this part


def _P(*a, **kw) -> str:
    return prompts.render(*a, **kw)


# ---------- meetings ----------
# Discussion between the Director and a Claude Code session of ONE project, on the project's PC, to build a
# plan. Maestro does not attend: it only receives the plan at the end (the desk pastes a
# "[réunion conclue] …" message into its session). Each Director message = one `claude -p --resume` turn of the
# same session, launched like a task (same wrapper, same end at the `result`, same SSH / local unit), but
# filed under tasks/meetings/<id>/tNN/: wait-any.sh, `tasks` and the desk do not take it for a
# task (no meta.json at the first level), Maestro is not woken. Under tasks/ because it is the
# only folder where the desk (maestro-web, ProtectHome=read-only) can write and launch workers.

MEETINGS = TASKS / "meetings"
# Read-only enforced by claude itself, not by the instruction (checked on 2026-12-07, 2.1.337):
# --permission-mode plan prevents NOTHING in `claude -p` (touch, rm, git commit go through, sub-agents
# included); dontAsk refuses everything not pre-authorized, keeping the commands claude knows to be
# read-only (git log, ls, grep, cat…), including in sub-agents; --setting-sources ""
# discards the `allow` rules of the PC and repo settings (otherwise an allowed `Bash(git commit:*)` in
# the project would go through) — and hence the project's CLAUDE.md too, which the instruction makes it read;
# --strict-mcp-config: no MCP server (tools that could write elsewhere).
MEETING_DENIED = ["Edit", "Write", "NotebookEdit", "ExitPlanMode", *TASK_DENIED]
MEETING_ALLOWED = ["WebSearch", "WebFetch"]
MEETING_STATES = ("open", "concluding", "concluded", "ended")
MEETING_TEXT_MAX = 20_000


def meeting_args(proj: dict, session_id: str, resume: bool, add_dirs: list[str] | None = None) -> list[str]:
    """add_dirs = folders of the associated projects (same machine): --add-dir, read only (dontAsk refuses
    writes there too, checked on 2026-12-07 with a real claude 2.1.337)."""
    args = ["-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
            "--permission-mode", "dontAsk", "--permission-prompts", "none", "--setting-sources", "",
            "--strict-mcp-config", "--allowedTools", ",".join(MEETING_ALLOWED),
            "--disallowedTools", ",".join(MEETING_DENIED)]
    for p in add_dirs or []:
        args += ["--add-dir", p]
    args += ["--resume", session_id] if resume else ["--session-id", session_id]
    if proj.get("model"):
        args += ["--model", proj["model"]]
    return args


MEETING_BRIEF = _P("meeting_brief")
MEETING_EXTRA = "\n\n" + _P("meeting_extra")
MEETING_ADDED = _P("meeting_added") + "\n\n"
MEETING_START = "\n\n" + _P("meeting_start")
MEETING_CONCLUDE = _P("meeting_conclude")


def meeting_dir(mid: str) -> Path:
    if not re.fullmatch(r"r\d{4}-\d{6}-[0-9a-f]{4}", mid or ""):
        raise ValueError(i18n.t("core.reunion_inconnue", mid))
    d = MEETINGS / mid
    if not (d / "meeting.json").exists():
        raise ValueError(i18n.t("core.reunion_inconnue", mid))
    return d


def read_meeting(d: Path) -> dict:
    return json.loads((d / "meeting.json").read_text(encoding="utf-8"))


def write_meeting(d: Path, m: dict) -> None:
    m["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    tmp = d / "meeting.json.tmp"
    tmp.write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, d / "meeting.json")


class meeting_lock:
    """Lock of a meeting (the desk and Maestro can act at the same time)."""
    def __init__(self, d: Path):
        self.f = (d / "lock").open("a")

    def __enter__(self):
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def turn_dir(d: Path, n: int) -> Path:
    return d / f"t{n:02d}"


def turn_state(td: Path) -> str:
    """running | done | interrupted | failed | cancelled (a QUESTION: from the session counts as done)."""
    try:
        st = state_of(td)
    except (OSError, ValueError):
        return "failed"
    return "done" if st == "needs_input" else st


def extra_dirs(cfg: dict, m: dict) -> list[tuple[str, str]]:
    """(project, folder) of the associated projects still in the registry and on the meeting's machine."""
    res = []
    for name in m.get("extra_projects") or []:
        p = cfg["projects"].get(name)
        if p and p["machine"] == m["machine"] and name != m["project"]:
            res.append((name, p["path"]))
    return res


def dirs_text(pairs: list[tuple[str, str]]) -> str:
    return "\n".join(f"- {name} : {path}" for name, path in pairs)


def check_extra(cfg: dict, main: str, names: list[str], have: list[str] = (), desk: bool = False) -> list[str]:
    """Valid associated projects (registry, not obsolete, same machine as `main`, folder present), without duplicates.
    desk = refusal texts for the Director (obsolete_check)."""
    machine_name = cfg["projects"][main]["machine"]
    machine = cfg["machines"][machine_name]
    res = []
    for name in names or []:
        name = str(name).strip()
        if not name or name == main or name in res or name in have:
            continue
        p = cfg["projects"].get(name)
        if not p:
            raise ValueError(i18n.t("core.projet_inconnu", name))
        obsolete_check(cfg, name, desk)
        if p["machine"] != machine_name:
            raise ValueError(i18n.t("core.est_sur_pas_sur_seuls_les", name, p['machine'], machine_name))
        state, detail = check_dir(machine, p["path"])
        if state == "missing":
            raise ValueError(i18n.t("core.dossier_de_introuvable_sur", name, machine_name, p['path']))
        if state == "error" and machine.get("transport") == "local":
            raise ValueError(i18n.t("core.dossier_de_refuse_sur", name, machine_name, detail))
        res.append(name)
    return res


def launch_turn(d: Path, m: dict, prompt: str, kind: str, text: str = "") -> dict:
    """Launches a turn of the meeting session (new session at the first turn, --resume afterwards).
    Associated projects: --add-dir on each turn; those added since the previous turn are announced at the top."""
    cfg = load_config()
    if m["project"] not in cfg["projects"]:
        raise ValueError(i18n.t("core.projet_inconnu", m['project']))
    proj = cfg["projects"][m["project"]]
    machine = cfg["machines"][proj["machine"]]
    reach_check(cfg, m["project"])  # next turn of a meeting: PC turned off meanwhile → refusal
    survival_block(cfg, m["project"])  # hard limit of the Producer's account (survival mode)
    if m["turns"]:  # its link was lost: stopped on the PC first (docs/tasks.md#old-worker-stopped-before-a-relaunch)
        release(turn_dir(d, m["turns"][-1]["n"]))
    extra = extra_dirs(cfg, m)
    announced = m.setdefault("extra_announced", [])
    new = [x for x in extra if x[0] not in announced]
    if new and m["turns"]:
        prompt = MEETING_ADDED.format(dirs=dirs_text(new)) + prompt
    m["extra_announced"] = announced + [x[0] for x in new]
    n = len(m["turns"]) + 1
    td = turn_dir(d, n)
    td.mkdir()
    tid = f"{m['id']}-t{n:02d}"
    (td / "prompt.txt").write_text(prompt, encoding="utf-8")
    # + folders of the Director's images on the PC (pj_dirs, docs/attachments.md): dontAsk reads nothing outside
    args = meeting_args(proj, m["session_id"], resume=n > 1, add_dirs=[p for _, p in extra] + list(m.get("pj_dirs") or []))
    if machine.get("transport") == "local":
        run = launch_local(td, tid, [machine.get("claude", "claude"), *args], proj["path"])
    else:
        run = launch_remote(td, tid, machine, proj["path"], args)
    at = time.strftime("%Y-%m-%d %H:%M:%S")
    write_meta(td, {"task_id": tid, "meeting": m["id"], "project": m["project"], "machine": proj["machine"],
                    "session_id": m["session_id"], **run, "started": at, "prompt_preview": (text or kind)[:200],
                    "seen": True})
    turn = {"n": n, "kind": kind, "text": text, "at": at}
    m["turns"].append(turn)
    return turn


def _last_turn_state(d: Path, m: dict) -> str:
    return turn_state(turn_dir(d, m["turns"][-1]["n"])) if m["turns"] else "done"


def meeting_open(project: str, subject: str, context: str = "", by: str = "maestro", test: bool = False,
                 extra_projects: list[str] | None = None, pj_dirs: list[str] | None = None) -> dict:
    """Opens a meeting: creates its folder and launches the first turn (reading the repo, first questions).
    extra_projects = associated projects of the same machine, also read (--add-dir)."""
    subject = " ".join((subject or "").split())[:200]
    context = (context or "").strip()[:MEETING_TEXT_MAX]
    if not subject:
        raise ValueError(i18n.t("core.sujet_de_la_reunion_manquant"))
    cfg = load_config()
    if project not in cfg["projects"]:
        raise ValueError(i18n.t("core.projet_inconnu_projets", project, ', '.join(cfg['projects']) or i18n.t("core.aucun")))
    obsolete_check(cfg, project, by == "bureau")  # desk: text for the Director (docs/tasks.md#obsolete-projects)
    proj = cfg["projects"][project]
    machine = cfg["machines"][proj["machine"]]
    reach_check(cfg, project)
    survival_block(cfg, project)
    state, detail = check_dir(machine, proj["path"])
    if state == "unreachable":
        raise unreachable_error(cfg, project, metrics_of(proj["machine"]), detail)
    if state == "missing":
        raise ValueError(i18n.t("core.dossier_du_projet_introuvable_sur", proj['machine'], proj['path']))
    if state == "error" and machine.get("transport") == "local":
        raise ValueError(i18n.t("core.dossier_du_projet_refuse_sur", proj['machine'], detail))
    extra = check_extra(cfg, project, extra_projects or [], desk=by == "bureau")
    mid = "r" + time.strftime("%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    d = MEETINGS / mid
    d.mkdir(parents=True)
    m = {"id": mid, "project": project, "machine": proj["machine"], "subject": subject, "context": context,
         "state": "open", "by": by, "test": bool(test), "session_id": str(uuid.uuid4()),
         "created": time.strftime("%Y-%m-%d %H:%M:%S"), "turns": [], "plan": None, "notify": None,
         "extra_projects": extra, "pj_dirs": list(pj_dirs or [])}
    with meeting_lock(d):
        pairs = extra_dirs(cfg, m)
        prompt = MEETING_BRIEF.format(project=project) + (MEETING_EXTRA.format(dirs=dirs_text(pairs)) if pairs else "") + MEETING_START.format(
            subject=subject, context=(i18n.t("core.contexte_donne_par_le_director", context) + "\n") if context else "")
        launch_turn(d, m, prompt, "open", context)
        write_meeting(d, m)
    return m


def meeting_say(mid: str, text: str, pj_dirs: list[str] | None = None) -> dict:
    """Message from the Director: new turn of the same session. Refused if the session is still answering.
    pj_dirs: folders on the PC of the images cited in the text (web/app.py worker_attachments), read via --add-dir."""
    text = (text or "").replace("\r\n", "\n").strip()
    if not text or len(text) > MEETING_TEXT_MAX:
        raise ValueError(i18n.t("core.message_vide_ou_trop_long"))
    d = meeting_dir(mid)
    with meeting_lock(d):
        m = read_meeting(d)
        if m["state"] != "open":
            raise ValueError((i18n.t("ui.reunion_2") + " ") + (i18n.t("core.en_cours_de_conclusion") if m["state"] == "concluding" else i18n.t("core.terminee")))
        prev = _last_turn_state(d, m)
        if prev == "running":
            raise ValueError(i18n.t("core.la_session_repond_encore_attendre_sa"))
        note = ((i18n.t("srv.ta_reponse_precedente_a_ete_coupee") + "\n\n")
                if prev in ("interrupted", "failed", "cancelled") else "")
        if pj_dirs:
            m["pj_dirs"] = list(dict.fromkeys([*(m.get("pj_dirs") or []), *pj_dirs]))
        launch_turn(d, m, note + text, "say", text)
        write_meeting(d, m)
        return m


def meeting_add_project(mid: str, project: str, by: str = "maestro") -> dict:
    """Adds an associated project (same machine) to an ongoing meeting: read from the next turn
    (--add-dir), announced at the top of that turn; the thread is kept (--resume)."""
    d = meeting_dir(mid)
    with meeting_lock(d):
        m = read_meeting(d)
        if m["state"] not in ("open", "concluding"):
            raise ValueError(i18n.t("core.reunion_terminee"))
        cfg = load_config()
        if m["project"] not in cfg["projects"]:
            raise ValueError(i18n.t("core.projet_inconnu", m['project']))
        have = m.get("extra_projects") or []
        add = check_extra(cfg, m["project"], [project], have, desk=by == "bureau")
        if not add:
            raise ValueError(i18n.t("core.fait_deja_partie_de_la_reunion", project))
        m["extra_projects"] = have + add
        if not m["turns"]:
            m["extra_announced"] = list(m["extra_projects"])
        write_meeting(d, m)
        return m


def meeting_conclude(mid: str) -> dict:
    """"Conclude" button: the session writes the plan (last turn); meeting_settle records it."""
    d = meeting_dir(mid)
    with meeting_lock(d):
        m = read_meeting(d)
        if m["state"] != "open":
            raise ValueError((i18n.t("core.reunion_deja") + " ") + (i18n.t("core.en_cours_de_conclusion") if m["state"] == "concluding" else i18n.t("core.terminee")))
        if _last_turn_state(d, m) == "running":
            raise ValueError(i18n.t("core.la_session_repond_encore_attendre_sa_2"))
        launch_turn(d, m, MEETING_CONCLUDE.format(subject=m["subject"]), "conclude")
        m["state"] = "concluding"
        write_meeting(d, m)
        return m


def meeting_stop(mid: str) -> dict:
    """Stops the current turn (the meeting stays open; a stopped conclusion reopens it)."""
    d = meeting_dir(mid)
    with meeting_lock(d):
        m = read_meeting(d)
        if not m["turns"]:
            return m
        td = turn_dir(d, m["turns"][-1]["n"])
        if turn_state(td) == "running":
            meta = read_meta(td)
            stop_worker(meta)
            meta["cancelled"] = True
            write_meta(td, meta)
            (td / "exit").write_text("143")
            stop_remote(td, meta)  # result in meta["remote_stop"] (+ `leftover` if not verified)
            write_meta(td, meta)
        if m["state"] == "concluding":
            m["state"] = "open"
        write_meeting(d, m)
        return m


def meeting_end(mid: str) -> dict:
    """End without a plan (abandoned meeting): stops the current turn, state ended, Maestro not notified."""
    meeting_stop(mid)
    d = meeting_dir(mid)
    with meeting_lock(d):
        m = read_meeting(d)
        if m["state"] in ("concluded", "ended"):
            return m
        m["state"] = "ended"
        write_meeting(d, m)
        return m


def meeting_set_archived(mid: str, archived: bool = True) -> dict:
    """Files a concluded or ended meeting in the archives (plan executed) or takes it out. The state does not
    change: `archived` = date of archiving (absent = not archived). Idempotent."""
    d = meeting_dir(mid)
    with meeting_lock(d):
        m = read_meeting(d)
        if archived:
            if m["state"] not in ("concluded", "ended"):
                raise ValueError(i18n.t("core.reunion_seule_une_reunion_conclue_ou", mid, m['state']))
            if not m.get("archived"):
                m["archived"] = time.strftime("%Y-%m-%d %H:%M:%S")
                write_meeting(d, m)
        elif m.pop("archived", None):
            write_meeting(d, m)
        return m


def meeting_settle(mid: str) -> dict:
    """Finished conclusion: plan.md written from the answer, state concluded. Failed conclusion: meeting
    reopened (state open, `conclude_error`). Idempotent; called by the desk (loop and reads)."""
    d = meeting_dir(mid)
    with meeting_lock(d):
        m = read_meeting(d)
        if m["state"] != "concluding" or not m["turns"]:
            return m
        td = turn_dir(d, m["turns"][-1]["n"])
        st = turn_state(td)
        if st == "running":
            return m
        out = read_output(td) or {}
        plan = (out.get("result") or "").strip()
        if st == "done" and plan:
            (d / "plan.md").write_text(plan + "\n", encoding="utf-8")
            m.update(state="concluded", plan=str(d / "plan.md"), concluded=time.strftime("%Y-%m-%d %H:%M:%S"))
            m.pop("conclude_error", None)
        else:
            m["state"] = "open"
            m["conclude_error"] = {"interrupted": i18n.t("core.conclusion_coupee_avant_la_fin"), "cancelled": i18n.t("core.conclusion_arretee")}.get(
                st, i18n.t("core.la_session_n_a_pas_rendu")) + (" " + i18n.t("core.reessayer_conclure"))
        write_meeting(d, m)
        return m


def meeting_notice(m: dict) -> str:
    """Message pasted into Maestro's session at the conclusion (the only message of the meeting that reaches it)."""
    test = "[TEST] " if m.get("test") else ""
    return (i18n.tp("core.reunion_conclue_reunion_pc_fichier", test, m['project'], m['subject'], m['id'], m['machine'], m['plan']))


def stream_view(td: Path, limit: int = 2 << 20) -> dict:
    """What the session said during a turn: finished texts, text being written (partial stream),
    tools called (main session only, not sub-agents)."""
    texts, tools, partial = [], [], ""
    out = td / "out.json"
    try:
        size = out.stat().st_size
        with out.open("rb") as f:
            f.seek(max(0, size - limit))
            lines = f.read().decode("utf-8", errors="replace").splitlines()
        if size > limit:
            lines = lines[1:]
    except OSError:
        lines = []
    for line in lines:
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict) or ev.get("parent_tool_use_id"):
            continue
        t = ev.get("type")
        if t == "stream_event":
            e = ev.get("event") or {}
            if e.get("type") == "message_start":
                partial = ""
            elif e.get("type") == "content_block_delta" and (e.get("delta") or {}).get("type") == "text_delta":
                partial += e["delta"].get("text", "")
        elif t == "assistant":
            for b in (ev.get("message") or {}).get("content") or []:
                if b.get("type") == "text" and b.get("text", "").strip():
                    texts.append(b["text"].strip())
                    partial = ""
                elif b.get("type") == "tool_use":
                    inp = b.get("input") or {}
                    arg = next((str(inp[k]) for k in ("command", "file_path", "path", "pattern", "url", "query",
                                                      "description", "prompt") if inp.get(k)), "")
                    tools.append({"name": b.get("name", "?"), "text": arg[:240]})
    return {"texts": texts, "partial": partial, "tools": tools[-12:]}


def meeting_detail(mid: str) -> dict:
    """Full view for the desk: thread of the meeting (messages of the Director, answers of the session, answer
    being written as it comes), state, plan."""
    m = meeting_settle(mid)
    d = meeting_dir(mid)
    msgs = []
    for t in m["turns"]:
        td = turn_dir(d, t["n"])
        st = turn_state(td)
        if t["kind"] == "open":
            msgs.append({"k": "open", "text": m["subject"], "context": m.get("context", ""), "at": t["at"]})
        elif t["kind"] == "say":
            msgs.append({"k": "user", "text": t["text"], "at": t["at"]})
        else:
            msgs.append({"k": "conclude", "at": t["at"]})
        out = read_output(td) if st != "running" else None
        reply = {"k": "session", "n": t["n"], "state": st, "kind": t["kind"]}
        if out and out.get("result") and st in ("done", "interrupted"):
            reply["text"] = out["result"].strip()
        if st != "done" or not reply.get("text"):
            v = stream_view(td)
            reply["live"] = v
            if st == "failed" and (td / "err.log").exists():
                reply["error"] = (td / "err.log").read_text(encoding="utf-8", errors="replace")[-1500:]
        if st == "interrupted":
            reply["cause"] = interruption_of(td)
        msgs.append(reply)
    plan = ""
    if m.get("plan") and (d / "plan.md").exists():
        plan = (d / "plan.md").read_text(encoding="utf-8", errors="replace")
    return {**meeting_summary(d, m), "context": m.get("context", ""), "messages": msgs, "plan_text": plan,
            "notify": m.get("notify"), "conclude_error": m.get("conclude_error")}


def meeting_summary(d: Path, m: dict | None = None) -> dict:
    m = m or read_meeting(d)
    last = _last_turn_state(d, m) if m["turns"] else "done"
    return {"id": m["id"], "project": m["project"], "machine": m["machine"], "subject": m["subject"],
            "extra_projects": list(m.get("extra_projects") or []),
            "state": m["state"], "turn": last, "turns": sum(1 for t in m["turns"] if t["kind"] == "say"),
            "created": m["created"], "updated": m.get("updated", m["created"]), "by": m.get("by"),
            "test": bool(m.get("test")), "plan": m.get("plan"), "session": m["session_id"],
            "notified": bool((m.get("notify") or {}).get("sent")), "archived": m.get("archived")}


def meeting_list(limit: int = 60) -> list[dict]:
    """Meetings, most recent first (summaries for /api/state and the PC cards): the last `limit`
    non-archived, plus **all** the archived (kept indefinitely, always findable)."""
    if not MEETINGS.is_dir():
        return []
    res, n, found = [], 0, []
    for d in MEETINGS.iterdir():
        try:
            m = read_meeting(d)
            found.append((start_key(d, m.get("created"), "meeting.json"), d, m))
        except (OSError, ValueError, AttributeError):  # no meeting.json, unreadable
            continue
    for _, d, m in sorted(found, key=lambda x: x[0], reverse=True):
        try:
            if not m.get("archived"):
                if n >= limit:
                    continue
                n += 1
            res.append(meeting_summary(d, m))
        except (OSError, ValueError, KeyError):
            continue
    return res


# A path with a `.dispatch` folder in a text: /home/x/.dispatch/…, ~/.dispatch/…, C:\Users\x\.dispatch\…
DISPATCH_PATH = re.compile(r"""[^\s"'`<>()\[\]«»|,;]*\.dispatch[\\/][^\s"'`<>()\[\]«»|,;]*""", re.I)


def meeting_unreadable(m: dict) -> list[str]:
    """`.dispatch` paths (reports, deliverables, attachments) cited in the subject or context of a meeting that its session
    cannot read: `dontAsk` refuses everything outside the project, its associated projects and `pj_dirs`."""
    def norm(p):
        return str(p).replace("\\", "/").rstrip("/").lower() + "/"
    cfg = load_config()
    roots = [norm(p) for p in (cfg["projects"][m["project"]]["path"], *(p for _, p in extra_dirs(cfg, m)), *(m.get("pj_dirs") or []))]
    cited = (x.rstrip(".:!?*") for x in DISPATCH_PATH.findall(f"{m['subject']}\n{m['context']}"))
    return [p for p in dict.fromkeys(cited) if ".." in p or not any(norm(p).startswith(r) for r in roots)]


def open_meeting(project: str, subject: str, context: str = "", extra_projects: list[str] | None = None) -> str:
    """Opens a read-only meeting between the Director and the Claude Code session of a project (on its PC),
    to build a plan. Maestro does not attend: the Director leads it from the desk; at the conclusion,
    Maestro receives "[réunion conclue] … FICHIER: <plan.md>". extra_projects = associated projects of the
    same machine, also read (read-only)."""
    if isinstance(extra_projects, str):
        extra_projects = [x for x in re.split(r"[,\s]+", extra_projects) if x]
    m = meeting_open(project, subject, context, by="maestro", extra_projects=extra_projects)
    more = f" + {', '.join(m['extra_projects'])}" if m.get("extra_projects") else ""
    res = i18n.t("core.reunion_ouverte_sur_la_session_lit", m['id'], m['machine'], project, more, m['subject'])
    if bad := meeting_unreadable(m):
        shown = ", ".join(bad[:5]) + (f" (+{len(bad) - 5})" if len(bad) > 5 else "")
        res += "\n" + i18n.t("core.reunion_chemins_illisibles", shown)
    return res


def meeting_add(meeting_id: str, project: str) -> str:
    """Adds an associated project (same machine, read-only) to an ongoing meeting: read from the next turn."""
    m = meeting_add_project(meeting_id, project)
    return i18n.t("core.reunion_projets_associes_lus_a_partir", m['id'], ', '.join(m['extra_projects']))


def meeting_archive(meeting_id: str, unarchive: bool = False) -> str:
    """Files a concluded (or ended) meeting in the archives, when the tasks drawn from its plan are
    all finished: it leaves the "Réunions" list of the PC card (section "Archives", thread and plan
    kept). unarchive=true takes it out."""
    m = meeting_set_archived(meeting_id, archived=not unarchive)
    return (i18n.t("core.reunion_sortie_des_archives", m['id']) if unarchive else
            i18n.t("core.reunion_archivee_visible_dans_archives_d", m['id'], m['archived']))


def meetings(only_open: bool = True) -> str:
    """List of meetings (ongoing only by default): id, project, subject, state, archived, plan."""
    rows = []
    for s in meeting_list():
        if only_open and s["state"] not in ("open", "concluding"):
            continue
        rows.append(f"- {s['id']} | {s['project']}" + "".join(f" + {x}" for x in s["extra_projects"])
                    + f" @ {s['machine']} | {s['state']}" + ((" " + i18n.t("core.archivee")) if s["archived"] else "")
                    + ((" " + i18n.t("core.la_session_repond")) if s["turn"] == "running" else "") + (" [test]" if s["test"] else "")
                    + (" " + i18n.t("core.message_s_du_director_depuis", repr(s['subject']), s['turns'], s['created']))
                    + (f" | plan : {s['plan']}" if s["plan"] else ""))
    return "\n".join(rows) or i18n.t("core.aucune_reunion") + ((" " + i18n.t("core.en_cours")) if only_open else ".")


# ---------- desk: tools that read the meetings (the other desk tools: desk_tools.py) ----------
def end_meeting(meeting_id: str, force: bool = False, archive: bool = False) -> str:
    """Ends an open meeting without a plan (abandoned or forgotten): stops the running turn, state "ended", the Producer
    is not notified. Refused (unless force=true) when the meeting was opened by the user and they wrote nothing in it for
    less than 24 h, when it was opened by the Producer and the user wrote in it less than 30 min ago, or when a conclusion
    is running. archive=true: files it in the archives at once. Logged (desk.jsonl)."""
    d = meeting_dir(meeting_id)
    m = read_meeting(d)
    if m["state"] in ("concluded", "ended"):
        done = i18n.t("core.desk_meeting_concluded", m["id"]) if m["state"] == "concluded" else i18n.t("core.desk_meeting_already_ended", m["id"])
    else:
        who = "user" if m.get("by") in ("bureau", "desk") else "assistant"
        quiet = MEET_QUIET[who]
        idle = time.time() - meeting_activity(m)
        why = None
        if m["state"] == "concluding":
            why = i18n.t("core.desk_why_concluding")
        elif idle < quiet:
            thr = i18n.t("core.desk_threshold_h", quiet // 3600) if quiet >= 3600 else i18n.t("core.desk_threshold_min", quiet // 60)
            why = (i18n.t("core.desk_why_user", int(idle // 60), thr) if who == "user"
                   else i18n.t("core.desk_why_assistant", int(idle // 60), thr))
        if why and not force:
            desk_log(action="end_meeting", kind="meeting", target=m["id"], status="refused", reason=why)
            raise ValueError(i18n.t("core.desk_refused", m["id"], why))
        meeting_end(m["id"])
        desk_log(action="end_meeting", kind="meeting", target=m["id"], status="applied", force=bool(force and why),
                 reason=why or "")
        done = i18n.t("core.desk_ended_forced", m["id"], why) if why else i18n.t("core.desk_ended", m["id"])
    if archive:
        a = meeting_set_archived(m["id"], archived=True)
        desk_log(action="archive_meeting", kind="meeting", target=m["id"], status="applied")
        done += i18n.t("core.desk_archived", a["archived"])
    return done


def desk_view() -> str:
    """Read-only: what the user has in front of them on the desk (open windows on PC and phone, boxes and their
    content, whether they are typing, meetings open for more than 24 h). Read it before acting on the desk."""
    out = []
    try:
        pres = bureau_call("/api/presence")
        typing = pres.get("typing_age")
        where = pres.get("where") or {}
        out.append(i18n.t("core.desk_view_presence", ", ".join(filter(None, [
            i18n.t("core.desk_view_typing", f"{typing:.0f}") if typing is not None and typing < 600 else i18n.t("core.desk_view_not_typing"),
            i18n.t("core.desk_view_from", where.get("lieu"), where.get("appareil")) if where else "",
            i18n.t("core.desk_view_seen", f"{where['age']:.0f}") if where.get("age") is not None else ""]))))
    except ValueError as e:
        out.append(i18n.t("core.desk_view_unavailable", i18n.t("core.desk_l_presence"), e))
    for cls in ("desktop", "phone"):
        try:
            lay = bureau_call(f"/api/layout?c={cls}")
        except ValueError as e:
            out.append(i18n.t("core.desk_view_unavailable", i18n.t("core.desk_l_layout", cls), e))
            continue
        wins = ((lay.get("layout") or {}).get("wins")) or {}
        order = ((lay.get("layout") or {}).get("order")) or []
        ids = [i for i in order if i in wins] + [i for i in wins if i not in order]
        out.append(i18n.t("core.desk_view_windows", cls, lay.get("at") or "—", ", ".join(
            f"{i} ({wins[i].get('type', '?')}{i18n.t('core.desk_win_min') if wins[i].get('min') else ''}"
            f"{i18n.t('core.desk_win_unseen') if wins[i].get('unseen') else ''})" for i in ids) or i18n.t("core.desk_none")))
    try:
        bx = bureau_call("/api/boxes")
        rows = [i18n.t("core.desk_box_row", b["id"], b["name"],
                       ", ".join(x["key"] for x in sorted(b["items"], key=lambda x: x["o"])) or i18n.t("core.desk_empty"))
                for b in bx.get("boxes", []) if not b.get("gone")]
        out.append(i18n.t("core.desk_view_boxes", "\n".join(rows) or i18n.t("core.desk_none")))
    except ValueError as e:
        out.append(i18n.t("core.desk_view_unavailable", i18n.t("core.desk_l_boxes"), e))
    old = [s for s in meeting_list() if s["state"] in ("open", "concluding") and not s["test"]
           and time.time() - time.mktime(time.strptime(s["updated"], "%Y-%m-%d %H:%M:%S")) > 24 * 3600]
    if old:
        out.append(i18n.t("core.desk_view_old", ", ".join(f"{s['id']} ({s['subject'][:40]})" for s in old)))
    return "\n".join(out)
