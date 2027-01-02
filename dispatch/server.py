#!/usr/bin/env python3
"""MCP server "dispatch": stable shell started by Claude Code (stdio).

It keeps the MCP connection and declares the tools; each call is delegated to core.py, recompiled
from disk as soon as the file changes (mtime + size). Updating core.py therefore no longer needs a
Reconnect. A new version that fails (syntax, import…) is ignored: the last one that worked is used,
and the tool's result says so. Adding a tool or changing a signature still needs a Reconnect;
meanwhile, the `extra` tool calls any function of core.TOOLS.

`import server` (web desk, scheduled readings) gives access to the logic: server.state_of,
server.HOME… are passed on to core (version loaded at import).
"""
import inspect
import sys
import threading
import types
from pathlib import Path

from mcp.server.fastmcp import FastMCP
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.dirname(_os.path.abspath(__file__))  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

CORE = Path(__file__).resolve().parent / "core.py"
_lock = threading.Lock()
_core = None    # last working version of core
_loaded = None  # (mtime_ns, size) of that version
_failed = None  # ((mtime_ns, size), message) of the failing version


def _compile() -> types.ModuleType:
    """core.py executed in a fresh module: the old one stays intact if this fails. No .pyc
    (a file changed within the same second at the same size would be taken for the old one)."""
    mod = types.ModuleType("core")
    mod.__file__ = str(CORE)
    exec(compile(CORE.read_bytes(), str(CORE), "exec"), mod.__dict__)
    return mod


def core() -> tuple[types.ModuleType, str]:
    """(up-to-date logic module, warning or "")."""
    global _core, _loaded, _failed
    with _lock:
        try:
            st = CORE.stat()
            stamp = (st.st_mtime_ns, st.st_size)
        except OSError as e:
            stamp, _failed = None, (None, f"core.py unreadable: {e}")
        if stamp == _loaded:
            _failed = None
        elif stamp and (not _failed or _failed[0] != stamp):
            try:
                mod = _compile()
            except Exception as e:
                if _core is None:
                    raise
                _failed = (stamp, f"{type(e).__name__}: {e}")
                print(f"dispatch: core.py failing: {_failed[1]}", file=sys.stderr, flush=True)
            else:
                _core, _loaded, _failed = mod, stamp, None
                sys.modules["core"] = mod
        warn = (i18n.t("srv2.dispatch_nouvelle_version_en_erreur_anci", _failed[1]) + "\n") \
            if _failed and _core else ""
        return _core, warn


if core()[0] is None:
    raise ImportError(_failed[1])


def __getattr__(name):
    if name.startswith("__"):
        raise AttributeError(name)
    return getattr(_core, name)


def _call(name: str, kwargs: dict, registry: bool = False) -> str:
    mod, warn = core()
    if registry:
        funcs = getattr(mod, "TOOLS", {})
        if name not in funcs:
            raise ValueError(f"{warn}Unknown function: {name}. Available: {', '.join(funcs)}")
        fn = funcs[name]
    else:
        fn = getattr(mod, name)
    try:
        res = fn(**kwargs)
    except Exception as e:
        if warn:
            raise RuntimeError(f"{warn}{e}") from e
        raise
    return warn + (res if isinstance(res, str) else repr(res))


mcp = FastMCP("dispatch")


@mcp.tool()
def list_projects() -> str:
    """Lists the registered machines (transport, host, shell) and the projects (machine, folder, "Unity" when
    relevant, notes) with each machine's Claude account. Read-only. Does not show whether a machine is answering
    right now (~/.dispatch/metrics.json; `run_task` checks that itself)."""
    return _call("list_projects", {})


@mcp.tool()
def register_machine(name: str, host: str, shell: str = "cmd", claude_path: str = "claude",
                     account: str | None = None) -> str:
    """Registers a machine reachable over SSH. host = SSH alias or Tailscale name.
    shell = remote login shell: cmd (Windows default), powershell or posix.
    account = label of the Claude account logged in on that machine, used by the quota rule. Omitted: keeps the
    machine's current account, else the Producer's account when no machine uses another one (single subscription);
    with several accounts, pass it. "" = no account (the machine is outside the quota rule)."""
    return _call("register_machine", dict(name=name, host=host, shell=shell, claude_path=claude_path,
                                          account=account))


@mcp.tool()
def set_machine_account(name: str, account: str) -> str:
    """Changes only the Claude account label of a registered machine (quota rule). "" = no account."""
    return _call("set_machine_account", dict(name=name, account=account))


@mcp.tool()
def register_project(name: str, machine: str, path: str, notes: str = "",
                     permission_mode: str | None = None, allowed_tools: list[str] | None = None,
                     model: str | None = None, obsolete: str | None = None, repo: str | None = None) -> str:
    """Registers or updates a project: on which machine, in which folder.
    The folder is checked on the machine and created (parents included) if it does not exist.
    allowed_tools = Claude Code permission rules granted to the worker without asking,
    e.g. ["Bash(cargo build:*)", "Bash(git status:*)"].
    notes = given to the worker at the start of each new task (keep them short and true).
    obsolete = reason or successor (e.g. "replaced by alpha"): every task, follow-up and meeting on the project is
    then refused; "" = active again; omitted = unchanged. Notes starting with "OBSOLÈTE" / "OBSOLETE" count too.
    repo = expected push remote of the project (e.g. "owner/name"): the worker checks it before any git push and
    stops with a QUESTION if it differs; "" = none; omitted = unchanged.
    Caution: notes, permission_mode, allowed_tools and model are rewritten on every call (omitted = default, not
    kept): pass their current values when you change only one field."""
    return _call("register_project", dict(name=name, machine=machine, path=path, notes=notes,
                                          permission_mode=permission_mode,
                                          allowed_tools=allowed_tools, model=model, obsolete=obsolete, repo=repo))


@mcp.tool()
def run_task(project: str, prompt: str, machine: str | None = None, model: str | None = None,
             effort: str | None = None, allow_high: bool = False, attachments: list[str] | None = None,
             loads_model: bool = False) -> str:
    """Starts a new Claude Code session on the project's machine, in the background.
    The prompt must stand on its own: the worker does not see this conversation.
    model = opus, sonnet, haiku (or fable, or a full name claude-…); effort = medium (default), high,
    xhigh, max; never low (refused). Without a model: the project's setting (register_project model=…), else
    Claude Code's own on the machine (mostly Opus today). The Director's rule: haiku only for simple documentation /
    research, never for code (medium, high at most); sonnet medium for pure code execution; opus medium for
    everything else. Opus / Sonnet never above medium unless allow_high=true (waiver: proven comprehension
    problem).
    machine = the machine the user named for this task, if any (registered name or ssh host, as listed by
    list_projects): refused, nothing launched, when it is unknown or is not the project's machine — then ask the
    user, never guess a mangled or dictated name.
    Immediate refusal (text "REFUSED — …" or an error): project marked obsolete, machine unreachable or folder missing, account frozen by the
    registry (`freeze`), model or effort outside the rule. Quota: never a refusal, the answer says what happened —
    started (with a "⚠ quota …" line if the account is in caution), started on a twin project of another account
    ("… INSTEAD OF …"), or accepted "WAITING FOR QUOTA" (id given at once, state `queued`, automatic start in order
    of arrival, cancellable with cancel_task). Producer's account past the hard limit (90 %): queued even with an
    override. Returns: the task id (to follow with tasks / wait-any.sh).
    attachments = files the user uploaded on the desk, to hand to the worker: their host paths as cited in the
    "[pièce jointe : …]" / "[attachment: …]" lines (files under ~/.dispatch/uploads); or a file delivered by a task
    that ran on the host (not on a PC): the absolute path of its FILE: line, only once that task is finished and only
    inside its own output folder ~/.dispatch/outputs/<task_id>/ (not its tmp/). 10 files of 20 MB at most. Anything else
    is REFUSED, nothing launched: other folder, file of another task or not declared, task still running, link, `..`,
    missing file, file changed since the request. Never copy a file elsewhere to get past a refusal: tell the user.
    Copied to the worker's PC at launch (also when the task waits in the queue or goes to a twin); the worker's prompt
    gives their path on that PC.
    loads_model = true when the task will load an AI model on that PC (inference, training, local speech or image
    model…): declare it every time, nothing guesses it from the prompt. REFUSED, nothing launched, when the PC's
    reservable memory (commit) is under the setting memory_model_gb: tell the user, never retry without the flag to get
    past it. Any other task starts, with a "⚠ memory …" line when that memory is low: pass that line on."""
    return _call("run_task", dict(project=project, prompt=prompt, machine=machine,
                                  model=model, effort=effort, allow_high=allow_high, attachments=attachments,
                                  loads_model=loads_model))


@mcp.tool()
def follow_up(task_id: str, message: str, model: str | None = None, effort: str | None = None,
              allow_high: bool = False, confirm_cost: bool = False, relay: bool = False,
              attachments: list[str] | None = None, loads_model: bool | None = None) -> str:
    """Continues the same remote session (with all its context): answer to a worker's
    QUESTION or next instruction. If the task (or a follow-up of its session) is still running,
    the message is INJECTED into it: the worker reads it as soon as its current action ends, without
    being interrupted (no need for cancel_task); not read before the end → automatically resent as a follow_up.
    model / effort: without a value, those of the previous task; otherwise changed for this follow-up
    (the context is kept); ignored for an injected message.
    Cost guard: REFUSED (nothing launched) when the session's context is ≥ 150k tokens (setting follow_cost_guard)
    and the prompt cache would be lost — last call older than the cache lifetime (1 h), or another model: the first
    turn rewrites the whole context cold. The refusal gives the context, the reason and the estimated cost. Prefer a
    new run_task with a summary; confirm_cost=True launches the follow_up anyway (keep the model to keep the cache).
    Also REFUSED: a change of model within the cache lifetime on a context ≥ 50k tokens (setting follow_cost_switch;
    the cache is per model), and any context > 250k tokens even with a warm cache (setting follow_cost_max).
    relay=True when the message passes on the user's own request, answer or decision (their words, their choice):
    an injected message then tells the worker it comes from the user. Never for your own instructions or corrections
    (false authority). Ignored when the session is resumed instead of injected.
    attachments: as in run_task, copied to the task's PC before the message is injected or the session resumed.
    loads_model: as in run_task. Omitted = as the previous task; false = this follow-up loads no model; true also
    checks the memory before injecting into a running task."""
    return _call("follow_up", dict(task_id=task_id, message=message,
                                   model=model, effort=effort, allow_high=allow_high, confirm_cost=confirm_cost,
                                   relay=relay, attachments=attachments, loads_model=loads_model))


@mcp.tool()
def tasks(only_active: bool = True, project: str | None = None) -> str:
    """State of the tasks, most recent first, preceded by the host's current time ("Now: …").
    only_active=True: running or queued, plus finished ones not read yet; False: the whole history.
    project = filter. One line per task: id | project @ machine | state (running, queued, done, failed,
    needs_input = question waiting, interrupted, cancelled, blocked) + marks: [new] (unread), [direct: …]
    (message from the Director via the desk), [processes left on the PC], [interrupted: …], [question dismissed],
    [waiting for quota: …], [rerouted from …], [low memory at start: …], [cut by the hard quota limit …], [resumption of …],
    [follow-up of the unread injected messages …], [injected: n read / NOT READ / …], [model · effort] | since
    <start> | start of the prompt. Marks nothing as read."""
    return _call("tasks", dict(only_active=only_active, project=project))


@mcp.tool()
def task_result(task_id: str, full: bool = False) -> str:
    """Final report of a task (the worker's text, with its FILE: and QUESTION: lines) and marks it as
    read. full=True: report without cut. Task not finished: says so ("still running", "in the quota queue",
    "CUT by the hard quota limit …"); unreadable output: state + end of err.log."""
    return _call("task_result", dict(task_id=task_id, full=full))


@mcp.tool()
def cancel_task(task_id: str) -> str:
    """Stops a running task or removes it from the quota queue. Cutting the SSH connection is not enough
    on a Windows PC (the worker goes on): dispatch reconnects, stops everything the task started and
    checks. Answers: "stopped … verified: nothing of the task is running anymore", "removed from the quota queue",
    "already finished", or a warning "… NOT verified" (machine unreachable, processes left): then tell the
    Director. To add an instruction to a running task, use follow_up, not cancel_task."""
    return _call("cancel_task", dict(task_id=task_id))


@mcp.tool()
def dismiss_question(task_id: str, note: str = "") -> str:
    """Dismisses the QUESTION of an outdated task (settled elsewhere or answered directly):
    it is no longer "To decide" on the desk. No token spent (no follow_up, session not resumed).
    Only a task in needs_input. note = why, in a few words (optional)."""
    return _call("dismiss_question", dict(task_id=task_id, note=note))


@mcp.tool()
def open_meeting(project: str, subject: str, context: str = "", extra_projects: list[str] | None = None) -> str:
    """Opens a read-only meeting between the Director and the Claude Code session of a project (on its PC),
    to build a plan. Maestro does not attend: the Director leads it from the desk; at the conclusion,
    Maestro receives "[meeting concluded] … FILE: <plan.md>" (markers in the engine's language).
    context = what the session must know. extra_projects = associated projects of the SAME machine, also read
    read-only (e.g. ["alpha-office"])."""
    return _call("open_meeting", dict(project=project, subject=subject, context=context, extra_projects=extra_projects))


@mcp.tool()
def meetings(only_open: bool = True) -> str:
    """List of the meetings (open ones only by default; only_open=False: also the ended and archived ones):
    id | project (+ associated projects) @ machine | state (open, concluding, concluded, ended), "(archived)",
    "(the session is answering)" | subject | the Director's messages | since | plan (path, when it exists). Read-only."""
    return _call("meetings", dict(only_open=only_open))


@mcp.tool()
def end_meeting(meeting_id: str, force: bool = False, archive: bool = False) -> str:
    """Ends an open meeting without a plan (abandoned or forgotten); archive=true files it in the archives at once.
    Refused without force when the user wrote in it recently (opened by them: 24 h; opened by the Producer: 30 min) or
    when a conclusion is running: ask them then. Logged."""
    return _call("end_meeting", dict(meeting_id=meeting_id, force=force, archive=archive))


@mcp.tool()
def desk_view() -> str:
    """Read-only: what the user has in front of them on the desk (open windows on PC and phone, boxes and their
    content, whether they are typing, meetings open for more than 24 h). Read it before acting on the desk."""
    return _call("desk_view", {})


@mcp.tool()
def box_arrange(action: str, box: str = "", name: str = "", items: list[dict] | None = None) -> str:
    """Tidies the user's desk into their boxes. action: list | new (name) | rename (box, name) | delete (box) |
    put (box, items=[{"kind": "meeting"|"task"|"report", "id": "<id>"}]) | out (box, items). Logged."""
    return _call("box_arrange", dict(action=action, box=box, name=name, items=items))


@mcp.tool()
def desk_show(kind: str, target: str, urgent: bool = False, note: str = "") -> str:
    """Shows the user a window of their desk. kind: meeting | task | report (task id) | file ("h:<path under
    ~/.dispatch/files>" or "<date>/<name>") | postit (note id n…) | mindmap (map id m…). urgent=false: quiet opening (box if they are away); urgent=true: front,
    never while they type. Read desk_view() first; 10 commands max / 10 min."""
    return _call("desk_show", dict(kind=kind, target=target, urgent=urgent, note=note))


@mcp.tool()
def desk_close(kind: str, target: str) -> str:
    """Closes the window of a meeting / task / report / file / post-it / mind map on the user's desk (ignored if they are using it).
    The meeting keeps running: to end it, end_meeting."""
    return _call("desk_close", dict(kind=kind, target=target))


@mcp.tool()
def desk_status() -> str:
    """Commands sent to the desk and their outcome: waiting, applied (which screen), ignored, expired."""
    return _call("desk_status", {})


@mcp.tool()
def postit(action: str, id: str = "", title: str = "", body: str = "") -> str:
    """Post-its of the user's desk (short Markdown notes; fenced code blocks get a copy button). action: list | read (id) |
    new (title, body; returns the id n…) | edit (id, title and/or body; empty = unchanged) | delete (id; restorable 7 days).
    Show one with desk_show("postit", id). Logged."""
    return _call("postit", dict(action=action, id=id, title=title, body=body))


@mcp.tool()
def mindmap(action: str, id: str = "", title: str = "", text: str = "", note: str = "", ops: str = "", pid: str = "") -> str:
    """Mind maps of the user's desk. You never change an existing map: you propose, they accept or refuse. action: list
    (id, title, ideas, proposals waiting) | read (id: indented list with each idea's id) | new (title, text = indented
    list; direct creation, returns the id m…) | propose (id, note = one sentence, ops = JSON list of add / rename / move /
    del, see docs/mindmap.md) | withdraw (id, pid: takes back one of your waiting proposals). Show one with
    desk_show("mindmap", id). Logged."""
    return _call("mindmap", dict(action=action, id=id, title=title, text=text, note=note, ops=ops, pid=pid))


@mcp.tool()
def extra(name: str = "", arguments: dict | None = None) -> str:
    """Fallback tool: calls by name a dispatch function that does not have its own tool (yet),
    or a tool with a new parameter. Without a name: lists the functions and their help.
    E.g.: extra(name="tasks", arguments={"only_active": false})."""
    if name:
        return _call(name, arguments or {}, registry=True)
    mod, warn = core()
    lines = [f"- {n}{inspect.signature(f)} : {(inspect.getdoc(f) or '').splitlines()[0] if f.__doc__ else ''}"
             for n, f in getattr(mod, "TOOLS", {}).items()]
    return warn + (i18n.t("srv2.fonctions_extra_name_arguments") + "\n") + "\n".join(lines)


if __name__ == "__main__":
    mcp.run()
