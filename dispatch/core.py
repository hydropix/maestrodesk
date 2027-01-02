#!/usr/bin/env python3
"""Dispatch logic: launch Claude Code tasks on other machines over SSH and follow them.
Hot-reloaded by server.py (the MCP shell) when this file changes: no state in memory,
everything is on disk, tasks run in detached wrappers. Also importable by the web desk
and the scheduled probes (via server.py, which forwards the attributes).

State lives in $DISPATCH_HOME (default ~/.dispatch):
  config.json         machines + projects registry
  tasks/<id>/         prompt.txt, meta.json, out.json (stream-json), err.log, exit, leftover, launcher_gone,
                      ssh_lost
  tasks/meetings/<id>/ meetings: meeting.json, plan.md, one folder per turn (t01/, t02/… like a task)

Machine `transport: "local"` = the host itself: task launched without SSH, in a
`systemd-run --user` unit (outside the cgroup and sandbox of maestro.service / maestro-web).
"""
import base64
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent
# Sibling modules re-read when their file changes (stateless: their caches are rebuilt). The MCP server recompiles
# core.py on change but used to keep the siblings it imported first, until a Reconnect (KeyError on a new setting,
# docs/pitfalls.md). `prompts` and `i18n` import `settings`: reloaded too when `settings` is replaced.
SIBLING_DEPS = {"prompts": ("settings",), "i18n": ("settings",), "filepaths": ("i18n",), "pushfiles": ("i18n",),
                "guard": ("settings",), "decision_card": ("i18n",)}
SIBLING_CHECK_S = 1.0  # at most one stat per sibling and per second


def _stamp(path: Path):
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


_SIBLING_LOCK = threading.RLock()


def _engine_module(name: str, folder: Path | None = None):
    """Sibling module of the engine (dispatch/<name>.py), shared through sys.modules even when core.py is loaded by
    path, and executed again into a fresh module when its file changed since it was loaded (mtime + size) or when a
    sibling it imports was replaced. A new version that fails keeps the old one (message on stderr)."""
    mod = sys.modules.get(name)
    if mod is not None and time.monotonic() - getattr(mod, "_engine_checked", -1e9) < SIBLING_CHECK_S:
        return mod  # fast path, no lock
    with _SIBLING_LOCK:
        return _sibling_load(name, folder or ENGINE_DIR)


def _sibling_load(name: str, folder: Path):
    path = folder / f"{name}.py"
    mod = sys.modules.get(name)
    now = time.monotonic()
    if mod is not None:
        if now - getattr(mod, "_engine_checked", -1e9) < SIBLING_CHECK_S:
            return mod
        f = getattr(mod, "__file__", None)
        if f and Path(f).resolve() != path.resolve():
            return mod  # same name from another folder (tests, tools): not ours to replace
        deps = [_engine_module(d, folder) for d in SIBLING_DEPS.get(name, ())]
        stamp = _stamp(path)
        fresh = stamp is None or (getattr(mod, "_engine_stamp", None) == stamp
                                   and all(getattr(mod, d, dm) is dm for d, dm in zip(SIBLING_DEPS.get(name, ()), deps)))
        if fresh or getattr(mod, "_engine_failed", None) == stamp:
            mod._engine_checked = now
            return mod
    else:
        for d in SIBLING_DEPS.get(name, ()):
            _engine_module(d, folder)
        stamp = _stamp(path)
    spec = importlib.util.spec_from_file_location(name, path)
    new = importlib.util.module_from_spec(spec)
    old, sys.modules[name] = mod, new
    try:
        spec.loader.exec_module(new)
    except Exception as e:
        if old is None:
            sys.modules.pop(name, None)
            raise
        sys.modules[name] = old
        old._engine_failed, old._engine_checked = stamp, now
        print(f"dispatch: {name}.py failing, previous version kept: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return old
    new._engine_stamp, new._engine_checked = stamp, now
    return new


class _Live:
    """`settings.get(...)`, `prompts.render(...)`: each access reaches the current version of the sibling module."""
    __slots__ = ("_name",)

    def __init__(self, name: str):
        object.__setattr__(self, "_name", name)

    def __getattr__(self, attr):
        return getattr(_engine_module(self._name), attr)

    def __setattr__(self, attr, value):
        setattr(_engine_module(self._name), attr, value)


settings = _Live("settings")  # typed settings: registry > env > $MAESTRO_INSTANCE/config.json > default


def producer_account(cfg: dict | None = None) -> str:
    """Claude account of the Producer's machine (setting `maestro_account`)."""
    return settings.get("maestro_account", cfg)


MAESTRO_ACCOUNT = settings.get("maestro_account")  # value at import time, kept for older callers

# Files produced (screenshots, PDFs, exports…): the web interface spots these lines to open them
prompts = _Live("prompts")  # worker and meeting texts: prompts/worker/<lang>.md + instance slots (lot 4)
guard = _Live("guard")  # tools and files a task does not get, frames of external texts (docs/guards.md)
i18n = _Live("i18n")  # texts of the engine: i18n/<lang>.json (lot 10a-py)
filepaths = _Live("filepaths")  # rule shared with the desk (web/files.py): which FILE: paths it serves


# ---------- parts of core.py (docs/architecture.md#parts-of-corepy) ----------

LIVE = {n: _Live(n) for n in ("settings", *SIBLING_DEPS)}  # every reloaded sibling: what the parts get
_replaced = []  # (name, previous module) of the parts loaded by this run of core.py


def _part(name: str):
    """Part of core.py (dispatch/<name>.py), run again each time core.py runs, in the order of the calls. The siblings
    it imports are replaced by the live ones. On failure every part goes back to its previous version. No .pyc, like
    `_compile` of server.py. Call it at the start of a line, name in double quotes: deploy.sh reads the calls."""
    path = ENGINE_DIR / f"{name}.py"
    mod = importlib.util.module_from_spec(importlib.util.spec_from_file_location(name, path))
    _replaced.append((name, sys.modules.get(name)))
    sys.modules[name] = mod
    try:
        code = compile(path.read_bytes(), str(path), "exec")
        for n in LIVE:  # our own siblings first: a plain import could find one in another folder of sys.path, or none
            if n in code.co_names:
                _engine_module(n)
        exec(code, mod.__dict__)
    except BaseException:
        for n, old in reversed(_replaced):
            if old is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = old
        raise
    for n, live in LIVE.items():
        if isinstance(mod.__dict__.get(n), type(sys)):
            setattr(mod, n, live)
    return mod


_part("remote_cmd")
from remote_cmd import (JOB_CS, MARK_OK, STOP_PS, STOP_SH, STOP_TIMEOUT, TASK_MARK, job_launcher,  # noqa: E402,F401
                        parse_stop, remote_command, stop_command, stop_marks, win_arg)
_part("task_store")
from task_store import (HOME, CONFIG, TASKS, OUTPUTS, load_config, save_config, task_dir, read_meta, start_key, write_meta)  # noqa: E402,F401
_part("stream_out")
from stream_out import (_OUT_CACHE, OUT_CACHE_MAX, OUT_CHUNK, _lines_back, _result_obj, read_output, run_model)  # noqa: E402,F401
_part("denials")
from denials import (DENIAL_BOILERPLATE, DENIAL_COMMAND, DENIAL_DELETES, DENIAL_REASON_MAX,  # noqa: E402,F401
                     DENIAL_TARGET_KEYS, DENIALS_SHOWN, USAGE_CHUNK, _DENIAL_CACHE, _denial_line, _denial_reason,
                     _denial_target, _tool_result_text, denials_flag, denials_lines, permission_denials)
_part("desk_tools")
from desk_tools import (BOX_KINDS, DESK_LOG, MEET_QUIET, MINDMAP_ACTIONS, POSTIT_ACTIONS,  # noqa: E402,F401
                        _mindmap_live, _mindmap_outline, _postit_line, bureau_call, desk_close, desk_headers, desk_log,
                        desk_push, desk_show, desk_status, desk_url, meeting_activity, mindmap, postit)
_part("reports")
from reports import (BLOCK_ACTION_MAX, BLOCK_LINE, DONE_TAG, FENCE, FILE_START, OPTION_LINE,  # noqa: E402,F401
                     QUESTION_LINE, RESULT_MAX, RESUME_LINE, _BLOCK_BYTES, _block_marks, _jsonl, _scan_block,
                     blocked_of, blocked_text, cut_report, question_of, question_start)
_part("token_usage")
from token_usage import (MODEL_ALIASES, MODEL_CURRENT, MODEL_VERSION, CACHE_SWITCH_MIN, CACHE_TAIL, INPUT_PRICE,  # noqa: E402,F401
                         _setting, cache_ttl, model_family, model_version, context_window, last_context, TOKEN_WEIGHT,
                         USAGE_KINDS, _USAGE_CACHE, USAGE_CACHE_MAX, _tok, _tok_sum, _tok_minus, _tok_weight,
                         _usage_line, stream_usage, _model_usage, _parent_result, task_usage, HEAVY_CONTEXT,
                         session_age, model_switch, cold_cost, hot_cost, heavy_context_warning, _usd,
                         cache_switch_warning, cost_guard)
_part("machine_state")
from machine_state import (MAESTRO_DIR, METRICS, METRICS_FRESH, REACH_TIMEOUT, metrics_of,  # noqa: E402,F401
                           ssh_target, tcp_reachable, same_repo, unreachable_error, reach_check, GIB, memory_state,
                           _gb, memory_check, memory_note, secret_note, check_dir)
_part("runner")
from runner import (WORKER_ENV, BG_TOOLS, TASK_DENIED, _proc_stat, launcher_id, _on_host, GRACE,  # noqa: E402,F401
                    BG_WAIT, PENDING_WAIT, NOISE_WAIT, WRAPPER, LOCAL_PATH, NO_STDIO, user_bus_env, clean_env,
                    wrapper_env, launch_local, SSH_ALIVE, launch_remote, stop_worker, remote_stop, stop_remote)
_part("task_state")
from task_state import (BG_DONE, NEW_TURN, CONTINUES, TRAILER, last_paragraph, scan_stream,  # noqa: E402,F401
                        interruption_cause, interruption_of, quota_of, _alive, _launcher_alive, LOST_GRACE,
                        launcher_lost, settle, state_of, SessionBusy, NotQueued, _LaunchLock, _in_queue, session_task,
                        session_last)
_part("lost_workers")
from lost_workers import (LOST_WATCH, link_lost, release, lost_workers, release_before, released_note)  # noqa: E402,F401
_part("handed_files")
from handed_files import (attachment_files, attachment_list)  # noqa: E402,F401
_part("meeting_tools")
from meeting_tools import (MEETINGS, MEETING_DENIED, MEETING_ALLOWED, MEETING_STATES,  # noqa: E402,F401
                           MEETING_TEXT_MAX, meeting_args, MEETING_BRIEF, MEETING_EXTRA, MEETING_ADDED, MEETING_START,
                           MEETING_CONCLUDE, meeting_dir, read_meeting, write_meeting, meeting_lock, turn_dir,
                           turn_state, extra_dirs, dirs_text, check_extra, launch_turn, _last_turn_state,
                           meeting_open, meeting_say, meeting_add_project, meeting_conclude, meeting_stop,
                           meeting_end, meeting_set_archived, meeting_settle, meeting_notice, stream_view,
                           meeting_detail, meeting_summary, meeting_list, DISPATCH_PATH, meeting_unreadable,
                           open_meeting, meeting_add, meeting_archive, meetings, end_meeting, desk_view)
_part("slips")
from slips import (SLIP_MAX, SLIP_WRAP, SLIP_WRAP_USER, SLIP_LATE, _inbox_line, _InboxLock, _replays,  # noqa: E402,F401
                   slip_text, slips_of, slips_flag, slips_lines, live_task, slip, slip_reply, _mark_sent, late_slips,
                   slip_flush as _slip_flush, NUDGE_BY, _nudge_marks, nudge_of, _turn_ended, nudge_sweep, chain_of,
                   chain_note, subagent_flag)
_part("quota_routing")
from quota_routing import (_open_loops, account_of, freeze_check, _quota_guard, _quota_budget, running_specs,  # noqa: E402,F401
                           budget, running_by_account, DEFAULT_TWINS, QUEUE_RETRY, REROUTE_RULE, obsolete_of,
                           obsolete_successor, obsolete_check, twins_of, twins, new_task_id, queued_tasks, _unity_key,
                           unity_blocker, _can_launch, quota_route, enqueue, queue_text, start_queued as _start_queued,
                           _update_queued, dequeue as _dequeue, SURVIVAL_RESUME, survival_state, survival_block,
                           survival_cut, survival_sweep, _reroute_prompt)


def _P(*a, **kw) -> str:
    return prompts.render(*a, **kw)


FILES_RULE = _P("files_rule")


# Model and effort per task (`claude --model` / `--effort`, 2.1.337): claude only warns about an unknown effort
# (and ignores it) and rejects an unknown model only at the first API call: we validate before launching.
MODEL_FULL = re.compile(r"claude-[a-z0-9][a-z0-9.-]*(\[1m\])?")
EFFORTS = ("low", "medium", "high", "xhigh", "max")


def check_model(model: str | None) -> str | None:
    """Alias (opus, sonnet, haiku, fable) or full name claude-…; empty = default. Clear error otherwise."""
    model = (model or "").strip()
    if not model:
        return None
    if model.lower() in MODEL_ALIASES:
        return model.lower()
    if MODEL_FULL.fullmatch(model):
        return model
    raise ValueError(i18n.t("core.modele_non_reconnu_valeurs_ou_un", repr(model), ', '.join(MODEL_ALIASES)))


DEFAULT_EFFORT = "medium"


def check_effort(effort: str | None) -> str | None:
    """medium, high, xhigh, max; empty = default (medium at launch). `low` refused (Director's rule,
    2026-12-08: never low, for any model). Clear error otherwise."""
    effort = (effort or "").strip().lower()
    if not effort:
        return None
    if effort == "low":
        raise ValueError(i18n.t("core.effort_low_refuse_regle_du_director"))
    if effort not in EFFORTS:
        raise ValueError(i18n.t("core.effort_non_reconnu_valeurs_ou_rien", repr(effort), ', '.join(EFFORTS[1:])))
    return effort


def rule_effort(model: str | None, effort: str | None, allow_high: bool = False) -> None:
    """Director's model / effort rule (2026-12-08) on the final pair: Haiku up to high; Opus / Sonnet
    (and the default model, most often Opus) never above medium unless allow_high=true
    (waiver: established comprehension problem). Raises ValueError in French."""
    if not effort or effort in ("low", "medium") or allow_high:
        return
    if "haiku" in (model or "").lower():
        if effort == "high":
            return
        raise ValueError(i18n.t("core.effort_refuse_pour_haiku_medium_ou", effort))
    raise ValueError(i18n.t("core.effort_refuse_pour_opus_et_sonnet", effort, model or i18n.t("core.le_modele_par_defaut_opus")))


# Director's rule (2026-12-07), to apply as is: choice of the model of a task or of a sub-agent.
MODEL_RULE = _P("model_rule")
# Sub-agents of the workers (and of meetings): Director's instruction, carried by dispatch, not by the repos.
# When to delegate: from the official guide for Opus 5 / 5.5 (already delegates readily, verifies alone; audit of
# 2026-12-10); the choice of model stays the Director's rule.
SUBAGENT_WHEN = _P("subagent_when")
SUBAGENT_RULE = _P("subagent_rule")
FOREGROUND_RULE = _P("foreground_rule")
# Agents carried by dispatch to every task (`--agents`, docs/subagents.md#sub-agents-of-a-task): they rank above the
# project's `.claude/agents/` and leave the repositories untouched. `Explore` replaces the built-in one, which runs on
# the lead's model whatever CLAUDE_CODE_SUBAGENT_MODEL says (checked on 2026-12-18 with claude 2.1.348). Texts read by
# the models only, in short English: the JSON crosses cmd.exe (no & | < > ^ % !) and, on a kill_tree machine, is
# base64 of UTF-16 inside a command line of at most 8191 characters (test_dispatch_bg).
READ_ONLY_DENIED = ["Edit", "Write", "NotebookEdit", "Agent"]
AGENT_TEXTS = {
    "collecte": ("Read-only fact collection: files, logs, commits, web.",
                 "Read only. Do what the brief asks, nothing more. Reply with the conclusion only (facts, "
                 "paths:lines, figures, what is missing), under 2000 tokens."),
    "execution": ("Code batch with a well-defined plan (steps, files, done criterion).",
                  "Follow the plan without widening it; stop and say so if it is unclear or wrong. Run the asked "
                  "checks. Reply under 2000 tokens: done, files changed, checks, problems."),
    "Explore": ("Read-only search in code and files.",
                "Read only. Reply with the conclusion only (facts, paths:lines, short excerpts), under 2000 tokens."),
}


def worker_env(cfg: dict | None = None) -> dict:
    """Environment of a task's claude: WORKER_ENV + CLAUDE_CODE_SUBAGENT_MODEL (setting subagent_model; a sub-agent
    started without a model and without one in its definition: general-purpose)."""
    sub = (_setting("subagent_model", "sonnet", cfg) or "").strip()
    return {**WORKER_ENV, **({"CLAUDE_CODE_SUBAGENT_MODEL": sub} if sub else {})}


def worker_agents(cfg: dict | None = None) -> dict:
    """Sub-agents defined for every task: `collecte` (Haiku, read only), `execution` (Sonnet), `Explore`
    (read only, model of the setting subagent_model; without it, the lead's)."""
    sub = (_setting("subagent_model", "sonnet", cfg) or "").strip()
    t = lambda k: {"description": AGENT_TEXTS[k][0], "prompt": AGENT_TEXTS[k][1]}  # noqa: E731
    return {
        "collecte": {**t("collecte"), "model": "haiku", "effort": "medium", "disallowedTools": READ_ONLY_DENIED},
        "execution": {**t("execution"), "model": "sonnet", "effort": "medium"},
        "Explore": {**t("Explore"), **({"model": sub} if sub else {}), "effort": "medium",
                    "disallowedTools": READ_ONLY_DENIED},
    }


def agents_arg(cfg: dict | None = None) -> str:
    """JSON of `--agents`: compact, ASCII only (the command line crosses SSH and Windows code pages)."""
    return json.dumps(worker_agents(cfg), ensure_ascii=True, separators=(",", ":"))


WIN_OUTPUTS = "%USERPROFILE%\\.dispatch\\outputs"  # deliverables folder on a Windows PC
OUTPUTS_KEEP_DAYS = 14  # purge of deliverables: dispatch/hygiene.py (host) and hygiene_win.ps1 (PC)


def local_files_rule(task_id: str) -> str:
    """Instruction added on the local machine: maestro-web (PrivateTmp=yes) does not see the tasks' /tmp."""
    return " " + _P("local_files_rule", out=f"{OUTPUTS}/{task_id}/")


# Clean repository after check-in / commit (Director's request, 2026-12-08: 26 Unity files left "modified"
# on a Unity project after a check-in, byte-identical on the server). docs/tasks.md#hygiene, rule 5.
WORKSPACE_RULE = _P("workspace_rule")


def hygiene_rule(task_id: str, local: bool) -> str:
    """File hygiene (the Director's policy, docs/tasks.md#hygiene): rules injected into every task."""
    out = f"{OUTPUTS}/{task_id}/" if local else f"{WIN_OUTPUTS}\\{task_id}\\"
    return "\n\n" + _P("hygiene_rule", out=out, out_note="" if local else _P("hygiene_remote_note"),
                       tmp=out + "tmp" + ("/" if local else "\\"), keep_days=OUTPUTS_KEEP_DAYS)


# Unity projects (registry "unity": true): the editor can stay stuck on a modal window invisible over SSH
# (safe mode, compile errors, API update…) and the task ran endlessly. The probe closes the blocking windows of
# the task's own project (`-Act neutral`: cancel-type answers) and the worker reports them.
# Installed per user on the PCs: tools/unity-ensure/ (docs/tasks.md#unity-projects).
UNITY_TOOLS = "%USERPROFILE%\\Tools\\unity-ensure"
PLASTIC_TOOLS = "%USERPROFILE%\\Tools\\plastic-checkin"  # tools/plastic-checkin/: check-in without `--all`
# Opening an application on the user's screen from SSH (session 0, no desktop): tools/app-launch/, allowed by one
# permission rule on the PC that matches this exact spelling (forward slashes: Git Bash), never `schtasks` in general.
APP_LAUNCH = "powershell -NoProfile -ExecutionPolicy Bypass -File C:/Users/<account>/Tools/app-launch/app-launch.ps1"


def unity_rule(path: str, task_id: str, follow: bool) -> str:
    """Unity projects instruction: probe that closes the modal windows of this project's editor, closed windows
    reported, QUESTION: with the screenshot only for one that does not close."""
    out = f"{WIN_OUTPUTS}\\{task_id}"
    ps = "powershell -NoProfile -ExecutionPolicy Bypass -File "
    probe = f'{ps}{UNITY_TOOLS}\\unity-dialog.ps1 -Project "{path}" -Act neutral -Json -OutDir "{out}"'
    if follow:  # Play mode: full instruction of the 1st launch (length cap of the reminder)
        return "\n\n" + _P("unity_follow", probe=probe)
    ensure = f'{ps}{UNITY_TOOLS}\\unity-ensure.ps1 -Project "{path}" -Json -OutDir "{out}"'
    checkin = f'{ps}{PLASTIC_TOOLS}\\plastic-checkin.ps1 -Workspace "{path}"'
    return "\n\n" + _P("unity_first", probe=probe, ensure=ensure, checkin=checkin)


def app_launch_rule(machine: dict) -> str:
    """Windows worker (shell cmd / powershell): the only way to open an application on the user's screen
    (tools/app-launch/README.md). Other machines: nothing."""
    if machine.get("transport") == "local" or machine.get("shell", "posix") not in ("cmd", "powershell"):
        return ""
    return "\n\n" + _P("app_launch_rule", launch=APP_LAUNCH)


# Waiting for an action from the Director ("blocked" status, docs/tasks.md#blocked-tasks; incident 2026-12-10: a task on
# a Unity project waited ~15 min in silence for Unity's Play mode to end). Read by blocked_of.
WAIT_RULE = _P("wait_rule")


TASK_LABEL = _P("task_label")  # "Tâche :" separates the instruction from the task (desk display)
WORKER_BRIEF = _P("worker_brief") + prompts.fragments() + "\n\n" + TASK_LABEL + "\n"
# Continuation of a session: the instruction is already there, a reminder is enough ("Tâche :" separates for display)
FOLLOW_UP_BRIEF = (_P("follow_up_brief", foreground_rule_lc=FOREGROUND_RULE[:1].lower() + FOREGROUND_RULE[1:])
                   + "\n\n" + TASK_LABEL + "\n")


def project_rule(project: str, proj: dict) -> str:
    """New session: the project's registry note, and the push-target check when `repo` is set
    (docs/tasks.md#project-note-and-push-target). The texts are values: never re-substituted."""
    text = ""
    notes = str(proj.get("notes") or "").strip()
    if notes:
        text += "\n\n" + _P("project_notes", project=project, notes=notes)
    repo = str(proj.get("repo") or "").strip()
    if repo:
        text += "\n\n" + _P("push_check", repo=repo)
    return text


def quota_rule(cfg: dict, machine: str) -> str:
    """Task on the Producer's account: quota level at launch and survival-mode cut, shown to the worker
    (limit that ends the task, official audit of 2026-12-10). Other account, unreadable quota: nothing."""
    try:
        producer = producer_account(cfg)
        if account_of(cfg, machine) != producer:
            return ""
        qg = _quota_guard()
        st = qg.states(cfg, producer).get(producer)
        thr, thr7 = qg.survival_threshold(cfg), qg.survival_threshold(cfg, "7d")
        if thr <= 0 and thr7 <= 0:
            return ""
        now = qg.state_text(st) if st else _P("quota_unknown", account=producer)
        return "\n\n" + _P("quota_rule", now=now, pct=qg._pct(thr) if thr > 0 else "—",
                           pct7=qg._pct(thr7) if thr7 > 0 else "—")
    except Exception:  # noqa: BLE001  (information only, never a blocker)
        return ""


def recovery_rule(prev: dict, cause: str) -> str:
    """Continuation of a task that was cut or left processes: the worker stops them first (only it
    knows which ones it launched; other sessions may run on the same PC)."""
    why = _P("recovery_cause", cause=cause) if cause else _P("recovery_leftover")
    return "\n\n" + _P("recovery_rule", task_id=prev["task_id"], why=why)


def start_queued(task_id: str) -> str:
    return _start_queued(task_id, launch, resume)  # the part does the work; launch and resume stay here


def dequeue(start=None, now: float | None = None, stop=None) -> list[str]:
    start = start or start_queued
    return _dequeue(start, now, stop)


def _launch_checks(cfg: dict, project: str, loads_model: bool) -> dict:
    """Refusals of a launch (ValueError), before any effect; the project must be registered. Returns memory_check."""
    obsolete_check(cfg, project)  # docs/tasks.md#obsolete-projects
    proj = cfg["projects"][project]
    machine = cfg["machines"][proj["machine"]]
    reach_check(cfg, project)  # machine off: immediate refusal (incident of 2026-12-08)
    mem = memory_check(cfg, project, loads_model)  # refused only if declared; here = every path, on the PC really used
    # Without this check, the task fails at once on a cmd "path not found", with no further clue.
    # ssh could not connect (machine down since its last reading): refused too; slow: we launch.
    state, detail = check_dir(machine, proj["path"])
    if state == "unreachable":
        raise unreachable_error(cfg, project, metrics_of(proj["machine"]), detail)
    if state == "missing":
        raise ValueError(i18n.t("core.dossier_du_projet_introuvable_sur_regist", proj['machine'], proj['path']))
    if state == "error" and machine.get("transport") == "local":
        raise ValueError(i18n.t("core.dossier_du_projet_refuse_sur", proj['machine'], detail))
    return mem


def _launch_args(cfg: dict, proj: dict, session: list[str], model: str | None, effort: str, pj_dirs: list[str],
                 stream: bool) -> list[str]:
    """Arguments of claude for a task. session = its --session-id or --resume; pj_dirs = folders of its attachments."""
    machine = cfg["machines"][proj["machine"]]
    args = ["-p", "--output-format", "stream-json", "--verbose", "--permission-mode",
            proj.get("permission_mode") or settings.get("default_permission_mode", cfg), *session]
    if proj.get("allowed_tools"):
        args += ["--allowedTools", ",".join(proj["allowed_tools"])]
    args += ["--disallowedTools", ",".join([*TASK_DENIED, *guard.PILOT_DENIED, *guard.read_rules(machine, cfg)])]
    if machine.get("transport") == "local":  # only the host has the pilot server: not even started for a task
        args += ["--settings", guard.PILOT_SETTINGS]
    for p in pj_dirs:  # attachments readable whatever the permission mode (dontAsk reads nothing outside the project)
        args += ["--add-dir", p]
    if stream:
        args += ["--input-format", "stream-json", "--replay-user-messages"]
    if model:
        args += ["--model", model]
    return [*args, "--effort", effort, "--agents", agents_arg(cfg)]  # docs/subagents.md#sub-agents-of-a-task


def _launch_brief(cfg: dict, project: str, task_id: str, follow: bool, recovery: str, memory_low: dict | None) -> str:
    """Instruction put before the task: general one, rules of the machine and of the project, up to the label "Task:"."""
    proj = cfg["projects"][project]
    machine = cfg["machines"][proj["machine"]]
    local = machine.get("transport") == "local"
    head, sep, tail = (FOLLOW_UP_BRIEF if follow else WORKER_BRIEF).rpartition("\n\n" + TASK_LABEL + "\n")
    if local:
        head += local_files_rule(task_id)
    if proj.get("unity") and not local:  # Unity project: modal-window probe (docs/tasks.md#unity-projects)
        head += unity_rule(proj["path"], task_id, follow)
    if not follow:
        head += app_launch_rule(machine)
        head += project_rule(project, proj)
    head += quota_rule(cfg, proj["machine"])
    if memory_low:
        head += "\n\n" + _P("memory_low", free=_gb(memory_low["free"]))
    return head + hygiene_rule(task_id, local) + recovery + sep + tail


def _launch_start(d: Path, queued: bool, resumed: str | None, text: str, about: dict, more: dict, run) -> dict:
    """Starts the worker (`run()`: its launcher) and writes the files of the task, under the launch lock from the last check
    to meta.json. What was checked before the slow steps may have changed: nothing starts without this.
    queued = the folder d is in the quota queue; resumed = session to continue; about, more = fields of meta.json."""
    with _LaunchLock():
        if queued and not _in_queue(d, read_meta(d)):
            raise NotQueued(i18n.t("core.tache_plus_en_file", d.name))
        other = session_task(resumed, d.name)
        if other:
            raise SessionBusy(i18n.t("core.la_session_de_est_deja_reprise", about["parent"] or d.name, other))
        d.mkdir(exist_ok=queued)
        (d / "prompt.txt").write_text(text, encoding="utf-8")
        if more.get("card_format") and not more.get("card_return"):  # its report may be sent back, once
            (d / CARD_DUE).write_text('{"checking": true}', encoding="utf-8")
        if more.get("input") == "stream":  # mailbox read by the WRAPPER: 1st line = the prompt, then the injected messages
            (d / "inbox.jsonl").write_text(_inbox_line(text), encoding="utf-8")
        meta = {**about, **run(), "started": time.strftime("%Y-%m-%d %H:%M:%S"), **more}
        write_meta(d, meta)
    return meta


def launch(project: str, prompt: str, resume_session: str | None = None, parent: str | None = None,
           extra: dict | None = None, recovery: str = "", model: str | None = None,
           effort: str | None = None, task_id: str | None = None, attachments: list[str] | None = None,
           loads_model: bool = False) -> dict:
    """task_id given = task of the quota queue (folder already created). attachments = list of attachment_list,
    copied to the PC before anything is written (docs/attachments.md#from-the-producer).
    SessionBusy / NotQueued: nothing launched, checked again right before the start.
    Steps: _launch_checks, release_before, copy of the attachments, _launch_args, _launch_brief, _launch_start."""
    model, effort = check_model(model), check_effort(effort)  # before any effect (ssh, task folder)
    cfg = load_config()
    if project not in cfg["projects"]:
        raise ValueError(i18n.t("core.projet_inconnu_projets", project, ', '.join(cfg['projects']) or i18n.t("core.aucun")))
    mem = _launch_checks(cfg, project, loads_model)
    # docs/tasks.md#old-worker-stopped-before-a-relaunch: ValueError if it is not verified, nothing launched
    released = release_before([p for p in (project, (extra or {}).get("rerouted_from")) if p], resume_session)
    if released:
        extra = {**(extra or {}), "released": released}
    proj = cfg["projects"][project]
    machine = cfg["machines"][proj["machine"]]
    if loads_model or mem["state"] == "low":
        extra = {**(extra or {}), **({"loads_model": True} if loads_model else {}),
                 **({"memory": mem} if mem["state"] != "ok" else {})}
    pj_dirs: list[str] = []
    if attachments:  # copied before the task folder: a failed copy launches nothing
        prompt, pj_dirs, pj_meta = attach_to(machine, attachments, prompt)
        if pj_meta:
            extra = {**(extra or {}), "attachments": pj_meta}

    d = TASKS / (task_id or new_task_id())
    session_id = resume_session or str(uuid.uuid4())
    extra = {**(extra or {}), **card_lineage(parent if resume_session else None, extra or {})}
    stream = cfg.get("glisser", True) is not False  # injected messages (docs/tasks.md#injecting-a-message-into-a-running-task); false = roll back
    model = model or proj.get("model")
    effort = effort or DEFAULT_EFFORT  # never the machine's default (the account's effortLevel): medium
    args = _launch_args(cfg, proj, ["--resume" if resume_session else "--session-id", session_id], model, effort, pj_dirs, stream)
    wenv = worker_env(cfg)
    local = machine.get("transport") == "local"
    if local:
        (OUTPUTS / d.name).mkdir(parents=True, exist_ok=True)
    warn = mem if mem["state"] == "low" and not loads_model else None  # declared and accepted (small PC): it may load it
    brief = _launch_brief(cfg, project, d.name, bool(resume_session), recovery, warn)

    def run():
        if local:
            return launch_local(d, d.name, [machine.get("claude", "claude"), *args], proj["path"], wenv)
        return launch_remote(d, d.name, machine, proj["path"], args, wenv)

    return _launch_start(
        d, bool(task_id), resume_session, brief + prompt,
        {"task_id": d.name, "project": project, "machine": proj["machine"], "session_id": session_id, "parent": parent},
        {"prompt_preview": prompt[:200], "seen": False, "model": model, "effort": effort,
         **({"input": "stream"} if stream else {}), **extra}, run)


# ---------- FICHIER: lines of a report (docs/tasks.md#delivered-files) ----------

pushfiles = _Live("pushfiles")  # Director's attachments copied to a PC, shared with the desk (docs/attachments.md)
UPLOADS = HOME / "uploads"  # files the Director uploaded on the desk (web/uploads.py)


def attach_to(machine: dict, attachments, prompt: str) -> tuple[str, list[str], list[dict]]:
    """Copies the attachments to the machine (validated again: a queued task may start after the purge) and adds one
    `[attachment: <path on the PC>]` line per file to the prompt, the Director's files and those of earlier tasks each
    under its own heading. Returns (prompt, folders on the PC, meta entries)."""
    with tempfile.TemporaryDirectory(prefix="maestro-pj-") as private:
        items, about = attachment_files(attachments, UPLOADS, Path(private))
        _, dirs, pcs = pushfiles.attach(machine, items, OUTPUTS)
    meta = [{**a, "pc": pc} for a, pc in zip(about, pcs)]
    for head, of_task in ((i18n.t("core.pj_copiees_sur_le_pc"), False), (i18n.t("core.pj_de_taches_sur_le_pc"), True)):
        lines = [i18n.marker("attachment", m["pc"]) for m in meta if ("task" in m) == of_task]
        if lines:
            prompt = "\n".join([prompt.rstrip() + "\n\n" + head, *lines])
    return prompt, dirs, meta
FILE_PROBE_TIMEOUT = 40


def _probe_run(cmd: list, timeout: int):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


FILE_PROBE_CHARS = 2000  # paths per ssh call: an encoded PowerShell command stays under cmd.exe's 8191 characters


def probe_paths(machine: dict, paths: list[str]) -> list[str] | None:
    """State of each path on the machine: "SIZE <bytes>" | "DIR" | "MISSING", one ssh call per FILE_PROBE_CHARS of
    paths (one for a usual report). None = not reachable."""
    if not paths:
        return []
    if machine.get("transport") == "local":
        res = []
        for p in paths:
            try:
                res.append("DIR" if os.path.isdir(p) else f"SIZE {os.path.getsize(p)}" if os.path.isfile(p) else "MISSING")
            except OSError:
                res.append("MISSING")
        return res
    if not machine.get("host"):
        return None
    res, chunk, size = [], [], 0
    for p in paths + [None]:
        if chunk and (p is None or size + len(p) > FILE_PROBE_CHARS):
            got = _probe_chunk(machine, chunk)
            if got is None:
                return None
            res += got
            chunk, size = [], 0
        if p is not None:
            chunk.append(p)
            size += len(p) + 3
    return res


def _probe_chunk(machine: dict, paths: list[str]) -> list[str] | None:
    if machine.get("shell", "posix") in filepaths.WINDOWS_SHELLS:
        lits = ",".join("'" + p.replace("'", "''") + "'" for p in paths)
        ps = ("$ProgressPreference='SilentlyContinue'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; $i=0; "
              f"foreach ($p in @({lits})) {{ try {{ $x = Get-Item -LiteralPath $p -Force -ErrorAction Stop; "
              "if ($x.PSIsContainer) { \"$i DIR\" } else { \"$i SIZE \" + $x.Length } } catch { \"$i MISSING\" }; $i++ }")
        remote = "powershell -NoProfile -NonInteractive -EncodedCommand " + base64.b64encode(ps.encode("utf-16-le")).decode()
    else:
        remote = ("i=0; for p in " + " ".join(shlex.quote(p) for p in paths) + "; do "
                  'if [ -d "$p" ]; then echo "$i DIR"; elif [ -f "$p" ]; then echo "$i SIZE $(stat -c %s -- "$p")"; '
                  'else echo "$i MISSING"; fi; i=$((i+1)); done')
    try:
        r = _probe_run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", machine["host"], remote], FILE_PROBE_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    got = {}
    for line in (r.stdout or "").splitlines():
        if m := re.fullmatch(r"(\d+) (DIR|MISSING|SIZE \d+)", line.strip()):
            got[int(m.group(1))] = m.group(2)
    return [got[i] for i in range(len(paths))] if all(i in got for i in range(len(paths))) else None


def file_check(d: Path, meta: dict, text: str, cfg: dict | None = None) -> dict:
    """FICHIER: / FILE: lines of a report checked as the desk will serve them, kept in meta["file_check"] (key: size and
    mtime of out.json: a report is probed once): {"key", "fixed": {raw: absolute path} (relative path completed from the
    project's folder on the PC, the worker's working directory, where the file exists), "bad": [[raw, reason]],
    "unverified": machine not reachable}. The desk lists the fixed paths (web/files.py extract); task_result tells the
    Producer. Never raises for a machine or project that disappeared."""
    out = d / "out.json"
    try:
        st = out.stat()
        key = [st.st_size, st.st_mtime_ns]
    except OSError:
        key = None
    old = meta.get("file_check")
    if isinstance(old, dict) and old.get("key") == key and not old.get("unverified"):
        return old  # an unverified check is done again at the next reading (machine back)
    res = {"key": key, "fixed": {}, "bad": [], "unverified": False}
    lines = filepaths.declared(text)
    if lines:
        cfg = cfg or load_config()
        machine = cfg.get("machines", {}).get(meta.get("machine")) or {}
        base = (cfg.get("projects", {}).get(meta.get("project")) or {}).get("path")
        shell = "posix" if machine.get("transport") == "local" else machine.get("shell", "posix")
        name = meta.get("machine") or "?"
        todo, seen = [], set()
        for raw in (x.raw for x in lines):
            path, why, joined = filepaths.check(raw, base, shell)
            if path and path.lower() in seen:
                continue
            if path and (guard.local_sensitive(path, cfg) if machine.get("transport") == "local" else guard.sensitive(path, cfg=cfg)):
                res["bad"].append([raw, i18n.t("core.fichier_sensible")])
            elif why == "os" and shell == "posix":
                res["bad"].append([raw, i18n.t("core.fichier_os_windows", name)])
            elif why == "os":
                res["bad"].append([raw, i18n.t("core.fichier_os_linux", name)])
            elif why == "variable":
                res["bad"].append([raw, i18n.t("core.fichier_variable")])
            elif why == "relative":
                res["bad"].append([raw, i18n.t("core.fichier_relative")])
            elif why:
                res["bad"].append([raw, i18n.t("core.fichier_invalid")])
            elif len(seen) >= filepaths.MAX_FILES:
                res["bad"].append([raw, i18n.t("core.fichier_trop_nombreux", filepaths.MAX_FILES)])
            else:
                todo.append((raw, path, joined))
            if path:
                seen.add(path.lower())
        states = probe_paths(machine, [p for _, p, _ in todo])
        if states is None:
            res["unverified"] = True
            states = ["?"] * len(todo)
        for (raw, path, joined), s in zip(todo, states):
            if s.startswith("SIZE ") and int(s[5:]) > filepaths.MAX_SIZE:
                res["bad"].append([raw, i18n.t("core.fichier_trop_gros", int(s[5:]) // 2**20, filepaths.MAX_SIZE // 2**20)])
            elif joined and s.startswith("SIZE "):
                res["fixed"][raw] = path
            elif joined:
                res["bad"].append([raw, i18n.t("core.fichier_relatif_non_verifie", path) if s == "?"
                                   else i18n.t("core.fichier_relatif_introuvable", base, name)])
            elif s == "DIR":
                res["bad"].append([raw, i18n.t("core.fichier_dossier")])
            elif s == "MISSING":
                res["bad"].append([raw, i18n.t("core.fichier_introuvable", name)])
    meta["file_check"] = res
    return res


def checked_files(d: Path, meta: dict, text: str) -> dict:
    """file_check, kept in meta.json."""
    old = meta.get("file_check")
    fc = file_check(d, meta, text)
    if fc is not old:  # meta re-read: the probe may have taken 40 s, others write meta.json meanwhile
        fresh = read_meta(d)
        fresh["file_check"] = fc
        write_meta(d, fresh)
    return fc


def file_lines(fc: dict, meta: dict) -> str:
    """FICHIER: lines completed or refused, for task_result (above the report: never cut)."""
    head = ""
    if fc.get("fixed"):
        head += i18n.t("core.fichiers_completes", len(fc["fixed"])) + "\n" + \
            guard.frame("\n".join(f"- {raw} → {path}" for raw, path in fc["fixed"].items()), "paths") + "\n"
    if fc.get("bad"):
        head += i18n.t("core.fichiers_refuses", len(fc["bad"])) + "\n" + \
            guard.frame("\n".join(f"- {raw} — {why}" for raw, why in fc["bad"]), "paths") + "\n"
    if fc.get("unverified"):
        head += i18n.t("core.fichiers_non_verifies", meta.get("machine") or "?") + "\n"
    return head


# ---------- decision card of a report: sent back once, filed in the registry (docs/decision-card.md) ----------
# `card_due` (written by launch in the folder of a task whose session was told the format) = its report was never checked.
# card_return() takes it by a rename to `card_return.json` BEFORE anything else, so a report is checked, and sent back, once
# at most: whatever restarts or fails after that, nothing is tried again and the card is shown as it is.

cards = _Live("decision_card")
CARD_DUE, CARD_MARK = "card_due", "card_return.json"
CARD_CHECK_S = 300  # a check still "running" after that was cut: the card is shown as it is
CARD_CODES = ("no_picture", "board_letters", "views_differ", "proportions", "missing_file", "no_consequence",
              "too_many_options", "many_recommended")  # defects worth a turn of the lead; the others are only shown
CARD_TITLE_MAX, CARD_QUESTION_MAX = 40, 300
HEAD_BYTES = 65536        # start of a picture read on its PC, for its size
HEAD_PROBE_CHARS = 1200   # paths per ssh call (longer script than _probe_chunk, same 8191 characters of cmd.exe)


def card_lineage(parent: str | None, extra: dict) -> dict:
    """Marks of a new task: `card_format` = its session was told the format (first launch, or continuation of one that was);
    `card_return` = it continues a send-back that did not ask its question again (cut, failed, unread message): still the
    same send-back, never a second one."""
    if not parent:
        return {"card_format": True}
    try:
        pd = task_dir(parent)
        prev = read_meta(pd)
        res = {"card_format": True} if prev.get("card_format") else {}
        if prev.get("card_return") and (extra.get("slip_followup") or state_of(pd) != "needs_input"):
            res["card_return"] = prev["card_return"]
        return res
    except (OSError, ValueError):
        return {}


def card_mark(d: Path) -> dict:
    """What became of the check of a report: {} = none, {"checking"} = under way, {"ok"}, {"why"} = not sent back, {"to"}."""
    try:
        m = json.loads((d / CARD_MARK).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return m if isinstance(m, dict) else {}


def card_holds(d: Path, meta: dict, st: str) -> bool:
    """Does this send-back stand in for the question it comes from? Yes while it runs, when it asks again, or when somebody
    answered it: a message injected, or a continuation other than dispatch's own relaunches. Failed, cancelled or finished
    without a question: the first card is shown again."""
    if meta.get("parent") != meta.get("card_return") and not (meta.get("survival_resume") or meta.get("slip_followup")):
        return True
    return st in ("running", "queued", "needs_input") or any(not s.get("auto") for s in slips_of(d, meta))


def _tasks_meta():
    for o in TASKS.iterdir():
        try:
            yield o, read_meta(o)
        except (OSError, ValueError):
            continue


def card_latest(task_id: str) -> str | None:
    """Most recent send-back of the question of task_id that stands in for it, otherwise None."""
    ids = [start_key(o, m.get("started")) for o, m in _tasks_meta() if m.get("card_return") == task_id and card_holds(o, m, state_of(o))]
    return max(ids)[1] if ids else None


def card_answered(task_id: str, desk: bool = True) -> str:
    """Why the question of this task no longer waits ("" = it waits): dismissed, continued, or (desk) answered on the desk."""
    if read_meta(task_dir(task_id)).get("dismissed"):
        return "dismissed"
    for o, m in _tasks_meta():
        back = m.get("card_return") == task_id
        if (back and card_holds(o, m, state_of(o))) or (not back and m.get("parent") == task_id):
            return f"continued by {o.name}"
    return "answered on the desk" if desk and f"t:{task_id}" in _open_loops().desk_marks(HOME) else ""


def probe_heads(machine: dict, paths: list[str]) -> list[bytes]:
    """First HEAD_BYTES of each file (b"" = not read): enough for the size of a picture."""
    if machine.get("transport") == "local":
        res = []
        for p in paths:
            try:
                with open(p, "rb") as f:
                    res.append(f.read(HEAD_BYTES))
            except OSError:
                res.append(b"")
        return res
    if not machine.get("host"):
        return [b""] * len(paths)
    res, chunk = [], []
    for p in [*paths, None]:
        if chunk and (p is None or sum(len(x) + 3 for x in chunk) + len(p) > HEAD_PROBE_CHARS):
            res += _head_chunk(machine, chunk)
            chunk = []
        chunk.append(p)
    return res


def _head_chunk(machine: dict, paths: list[str]) -> list[bytes]:
    if machine.get("shell", "posix") in filepaths.WINDOWS_SHELLS:
        lits = ",".join("'" + p.replace("'", "''") + "'" for p in paths)
        ps = (f"$ProgressPreference='SilentlyContinue'; $i=0; $b=New-Object byte[] {HEAD_BYTES}; foreach ($p in @({lits})) {{ "
              "try { $f=[IO.File]::Open($p,'Open','Read','ReadWrite'); try { $n=$f.Read($b,0,$b.Length) } finally { $f.Close() }; "
              "\"$i \" + [Convert]::ToBase64String($b,0,$n) } catch {}; $i++ }")
        remote = "powershell -NoProfile -NonInteractive -EncodedCommand " + base64.b64encode(ps.encode("utf-16-le")).decode()
    else:
        remote = ("i=0; for p in " + " ".join(shlex.quote(p) for p in paths) + f'; do printf "%s " "$i"; head -c {HEAD_BYTES} -- "$p" '
                  "2>/dev/null | base64 | tr -d '\\n'; echo; i=$((i+1)); done")
    try:
        r = _probe_run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", machine["host"], remote], FILE_PROBE_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return [b""] * len(paths)
    got = {}
    for line in (r.stdout or "").splitlines():
        if m := re.fullmatch(r"(\d+) ([A-Za-z0-9+/=]+)", line.strip()):
            try:
                got[int(m[1])] = base64.b64decode(m[2])
            except ValueError:
                pass
    return [got.get(i, b"") for i in range(len(paths))]


def card_of(d: Path, meta: dict, text: str) -> tuple[dict, dict]:
    """(card, file_check) of a report, its files looked at on their machine. Same reading as the desk (web/cards.py), which
    never asks the PC. Not known (PC silent, video, vector): no defect."""
    fc = checked_files(d, meta, text)
    fixed, bad = fc.get("fixed") or {}, {b[0] for b in fc.get("bad") or []}
    rows = []
    for x in filepaths.lines(text):
        path = filepaths.clean_path(fixed.get(x.raw) or x.raw)
        name = (path or filepaths.strip(x.raw)).replace("\\", "/").rsplit("/", 1)[-1][:120]
        rows.append({"id": (path or x.raw).lower(), "ref": {}, "role": x.role, "letters": x.letters, "caption": x.caption,
                     "name": name, "ext": name.rpartition(".")[2].lower(), "path": path,
                     **({"missing": True} if x.raw in bad or not path else {})})
    look = [r for r in rows if r["role"] in ("option", "before", "after") and not r.get("missing") and r["ext"] in cards.IMAGES]
    if len(look) > 1 and not fc.get("unverified"):
        machine = load_config()["machines"].get(meta.get("machine")) or {}
        for r, head in zip(look, probe_heads(machine, [r["path"] for r in look])):
            if size := cards.picture_size(head):
                r["w"], r["h"] = size
    opts, ref = cards.options_of_text(question_of(text))
    return cards.build(opts, rows, ref=ref), fc


def card_faults(card: dict, fc: dict) -> list[str]:
    """What the lead must correct, one line each; [] = nothing worth a turn."""
    res = []
    for x in card["defects"]:
        if x["code"] not in CARD_CODES:
            continue
        if x["code"] == "missing_file" and fc.get("bad"):
            res += [f"{raw} : {why}" for raw, why in fc["bad"]]
        elif x["code"] == "views_differ":
            views = "; ".join(f"{o['key']} = {', '.join(v['caption'] or '?' for v in o['views'])}" for o in card["options"] if o["views"])
            res.append(f"{x['message']} ({views})")
        else:
            res.append(x["message"])
    return res


def card_return(task_id: str) -> dict:
    """Checks the report of a finished task, once, and sends it back to its lead when its question does not follow the format
    (one message, the exact list). Called by maestro-events and by `decision`. Returns card_mark."""
    d = task_dir(task_id)
    if not (d / CARD_DUE).exists():
        return card_mark(d)
    st = state_of(d)
    if st in ("running", "queued"):
        return {}
    try:
        os.rename(d / CARD_DUE, d / CARD_MARK)
        os.utime(d / CARD_MARK)
    except FileNotFoundError:  # taken by another process
        return card_mark(d)
    try:
        res = _card_return(task_id, d) if st == "needs_input" else {"why": st}
    except Exception as e:  # noqa: BLE001  (freeze, quota, cost, machine gone…: the card is shown as it is)
        res = {"why": f"{type(e).__name__}: {e}"[:500]}
    res = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), **res}
    tmp = d / f".{CARD_MARK}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, d / CARD_MARK)
    return res


def _card_return(task_id: str, d: Path) -> dict:
    def waits():
        if why := card_answered(task_id):
            raise ValueError(why)
        items = _open_loops().load_items()
        if items is None:
            raise ValueError("registry unreadable")
        if any(i.get("task_id") == task_id and i.get("status") in ("open", "done", "dropped") for i in items):
            raise ValueError("taken over by the registry")

    waits()
    meta, out = read_meta(d), read_output(d) or {}
    text = out.get("result") or ""
    if len(cards.options_of_text(question_of(text))[0]) < 2:
        return {"why": "no options"}
    card, fc = card_of(d, meta, text)
    faults = card_faults(card, fc)
    if not faults:
        return {"ok": True}
    cfg, project = load_config(), meta.get("project")
    if project not in cfg["projects"]:
        raise ValueError("unknown project")
    if warn := freeze_check(cfg, project):  # registry unreadable: not the moment for an automatic message
        raise ValueError(warn)
    model = meta.get("model") or cfg["projects"][project].get("model")
    if refused := cost_guard(d, meta, model):
        raise ValueError(refused)
    route = quota_route(cfg, project, "follow", model=meta.get("model"), effort=meta.get("effort"))
    if route["action"] != "launch":  # never queued: the question would wait with it
        raise ValueError(f"quota: {route['why']}")
    waits()  # the checks above may have taken a minute
    message = _P("card_return").format(faults="\n".join(f"- {x}" for x in faults))
    new = resume(task_id, message, extra={"card_return": task_id})
    return {"to": new["task_id"], "faults": faults}


def card_note(d: Path, st: str) -> str:
    """Line of task_result about the card of a question."""
    if st != "needs_input":
        return ""
    if to := card_mark(d).get("to"):
        try:
            return i18n.t("core.card_sent_back", to, state_of(task_dir(to))) + "\n"
        except ValueError:
            return ""
    return i18n.t("core.card_not_checked") + "\n" if (d / CARD_DUE).exists() else ""


def decision(task_id: str, title: str, question: str = "", id: str = "") -> str:
    """Files the question of a task in the registry (To decide), or completes the item that already carries it. title: 40
    characters at most; question: your wording, 300 at most, without the options (empty = the lead's own). Options, letters,
    order, recommendation and files come from the report. id: item to complete (default: the open one of this task, otherwise a
    new one, q-<task>). A question answered on the desk is asked again as long as nothing went to the lead. Checks the report first: when it is sent back to the lead, says which task to wait for."""
    title, question, id = " ".join(str(title or "").split()), str(question or "").strip(), str(id or "").strip()
    if not title or len(title) > CARD_TITLE_MAX:
        raise ValueError(i18n.t("core.card_title", CARD_TITLE_MAX, len(title)))
    if len(question) > CARD_QUESTION_MAX:
        raise ValueError(i18n.t("core.card_question", CARD_QUESTION_MAX, len(question)))
    if id and not re.fullmatch(r"[\w.#-]{1,120}", id):
        raise ValueError(i18n.t("srv.identifiant_invalide"))
    asked = task_id
    mark = card_return(task_id)
    if mark.get("checking") and time.time() - (task_dir(task_id) / CARD_MARK).stat().st_mtime < CARD_CHECK_S:
        raise ValueError(i18n.t("core.card_checking", task_id))
    task_id = card_latest(read_meta(task_dir(task_id)).get("card_return") or task_id) or task_id
    d = task_dir(task_id)
    st, meta = state_of(d), read_meta(d)
    if st in ("running", "queued") and task_id != asked:
        raise ValueError(i18n.t("core.card_wait", asked, task_id))
    why = "" if st != "needs_input" else card_answered(task_id, desk=False)
    if st != "needs_input" or why:
        raise ValueError(i18n.t("core.card_no_question", task_id, why or st))
    source = question_of((read_output(d) or {}).get("result"))
    text, best = cards.reword(source, question)
    if text is None:
        raise ValueError(i18n.t("core.card_options_changed"))
    if len(text) > _open_loops().MAX_TEXT:
        raise ValueError(i18n.t("core.card_question", _open_loops().MAX_TEXT, len(text)))
    family = {asked, task_id, meta.get("card_return")} - {None}
    iid, new = _card_file({"project": meta.get("project"), "machine": meta.get("machine"), "task_id": task_id, "label": title,
                           "question": text, "recommended": best}, family, id)
    keys = [o["key"] for o in cards.options_of_text(text)[0]]
    return (i18n.t("core.card_created", iid, task_id, ", ".join(keys) or "-", best or "-") if new
            else i18n.t("core.card_completed", iid, task_id, ", ".join(keys) or "-", best or "-"))


def _card_file(fields: dict, family: set, iid: str) -> tuple[str, bool]:
    """Writes the item: (id, created). Registry read again before the write (the Producer edits it without a lock)."""
    up = _engine_module("registry_upkeep")
    quiet = lambda *_: None  # noqa: E731  (stdout is the MCP channel)
    now = time.strftime("%Y-%m-%d %H:%M")
    for _ in range(3):
        try:
            data, raw, _sig, mode, _merged = up.read_registry(strict=True, out=quiet)
        except FileNotFoundError:
            data, raw, mode = {"items": []}, None, None
        except up.Refused as e:
            raise ValueError(str(e)) from None
        items = data["items"]
        if iid:
            hits = [i for i in items if i["id"] == iid]
        else:
            hits = [i for i in items if i.get("task_id") in family and i["status"] in ("open", "dormant") and i.get("kind") != "action"]
            if len(hits) > 1:
                raise ValueError(i18n.t("core.card_several", ", ".join(i["id"] for i in hits)))
        key = hits[0]["id"] if hits else iid or f"q-{fields['task_id']}"
        it = next((i for i in items if i["id"] == key), None)
        if it and (it["status"] not in ("open", "dormant") or it.get("kind") == "action" or (it.get("task_id") or fields["task_id"]) not in family):
            raise ValueError(i18n.t("core.card_other_item", key))  # another question, or one already closed
        if _open_loops().answer_on_its_way(HOME, {key, *family}):  # the Producer has not read it yet
            raise ValueError(i18n.t("core.card_answer_coming", key))
        row = dict(it or {"id": key, "status": "open", "asked_at": now, "last_reminded": None})
        for k in ("options", "recommendation"):  # what the report now gives
            row.pop(k, None)
        row.update({k: v for k, v in fields.items() if v is not None}, status="open")
        if fields["recommended"] is None:
            row.pop("recommended", None)
        if f"l:{key}" in _open_loops().desk_marks(HOME):
            row["asked_again"] = time.strftime("%Y-%m-%d %H:%M:%S")  # same words, new question: the card comes back
        new = {**data, "items": [row if i is it else i for i in items] if it else [*items, row]}
        up.validate(new)
        try:
            same = up.LOOPS.read_bytes() == raw
        except FileNotFoundError:
            same = raw is None
        if same:
            up.write_atomic(up.LOOPS, up.dump(new), mode)
            return key, it is None
    raise ValueError(i18n.t("core.card_registry_busy"))


# ---------- tools ----------

def list_projects() -> str:
    """Lists the registered machines and projects (machine, folder, notes)."""
    cfg = load_config()
    lines = [i18n.t("core.machines")]
    for name, m in cfg["machines"].items():
        acc = account_of(cfg, name)
        lines.append(f"- {name} : {m.get('transport', 'ssh')} {m.get('host', '')} ({m.get('shell', 'posix')})"
                     + (" · " + i18n.t("core.compte_court", acc) if acc else " · " + i18n.t("core.sans_compte_court")))
    lines.append(i18n.t("core.projets"))
    for name, p in cfg["projects"].items():
        why = obsolete_of(p)
        lines.append(f"- {name} → {p['machine']} : {p['path']}" + (" · Unity" if p.get("unity") else "")
                     + (" · " + i18n.t("core.projet_obsolete_court") if why is not None else "")
                     + (" · " + i18n.t("core.projet_depot", p["repo"]) if p.get("repo") else "")
                     + (f" — {p['notes']}" if p.get("notes") else "")
                     + (f" ({p['obsolete']})" if isinstance(p.get("obsolete"), str) and p["obsolete"].strip() else ""))
    return "\n".join(lines)


def default_machine_account(cfg: dict, name: str = "") -> str | None:
    """Claude account given to a machine registered without one: the Producer's account when no other machine
    carries another account (single-subscription install); otherwise None (unknown: no guess)."""
    producer = producer_account(cfg)
    others = {m.get("account") for n, m in cfg["machines"].items() if n != name and m.get("account")}
    return producer if others <= {producer} else None


def _account_note(cfg: dict, account: str | None, defaulted: bool) -> str:
    if not account:
        return " " + i18n.t("core.machine_sans_compte")
    if defaulted:
        return " " + i18n.t("core.machine_compte_defaut", account)
    return " " + i18n.t("core.machine_compte", account)


def register_machine(name: str, host: str, shell: str = "cmd", claude_path: str = "claude",
                     account: str | None = None) -> str:
    """Registers a machine reachable over SSH. host = SSH alias or Tailscale name.
    shell = remote login shell: cmd (Windows default), powershell or posix;
    local = the host itself (tasks launched without SSH, under Maestro's user).
    account = label of the Claude account logged in on the machine (quota rule, docs/quota.md). None = keep the
    current one, else the default (`default_machine_account`); "" = no account (outside the quota rule)."""
    if shell not in ("cmd", "powershell", "posix", "local"):
        raise ValueError(i18n.t("core.shell_doit_etre_cmd_powershell_posix"))
    cfg = load_config()
    # Merge: keeps the display fields (place, account) read by the web interface
    m = {**cfg["machines"].get(name, {}), "host": host, "shell": shell, "claude": claude_path}
    m.pop("transport", None)
    if shell == "local":
        m.update(shell="posix", transport="local")
    defaulted = False
    if account is not None:
        account = account.strip()
        if account:
            m["account"] = account
        else:
            m.pop("account", None)
    elif not m.get("account"):
        acc = producer_account(cfg) if shell == "local" else default_machine_account(cfg, name)
        if acc:
            m["account"], defaulted = acc, True
    cfg["machines"][name] = m
    save_config(cfg)
    return (i18n.t("core.machine_enregistree", name)
            + ((" " + i18n.t("core.locale_taches_lancees_sur_le_homelab")) if shell == "local" else ".")
            + _account_note(cfg, m.get("account"), defaulted))


def set_machine_account(name: str, account: str) -> str:
    """Changes the Claude account label of a registered machine, nothing else. "" = no account (outside the
    quota rule)."""
    cfg = load_config()
    if name not in cfg["machines"]:
        raise ValueError(i18n.t("core.machine_inconnue", name))
    m = cfg["machines"][name]
    account = (account or "").strip()
    if account:
        m["account"] = account
    else:
        m.pop("account", None)
    save_config(cfg)
    return i18n.t("core.machine_compte_change", name) + _account_note(cfg, m.get("account"), False)


def register_project(name: str, machine: str, path: str, notes: str = "",
                     permission_mode: str | None = None, allowed_tools: list[str] | None = None,
                     model: str | None = None, obsolete: str | None = None, repo: str | None = None) -> str:
    """Registers or updates a project: on which machine, in which folder.
    The folder is checked on the machine and created (parents included) if it does not exist.
    allowed_tools = Claude Code permission rules granted to the worker without asking,
    e.g. ["Bash(cargo build:*)", "Bash(git status:*)"].
    notes = given to the worker at the start of each new task. obsolete = text (reason, successor): no task nor
    meeting is launched on the project any more; "" = active again; None = unchanged. repo = expected push remote
    (e.g. "owner/name"): the worker checks it before any git push; "" = none; None = unchanged."""
    cfg = load_config()
    if machine not in cfg["machines"]:
        raise ValueError(i18n.t("core.machine_inconnue", machine))
    model = check_model(model)
    old = cfg["projects"].get(name, {})
    cfg["projects"][name] = {"machine": machine, "path": path, "notes": notes,
                             "permission_mode": permission_mode or settings.get("default_permission_mode", cfg),
                             "allowed_tools": allowed_tools or [], "model": model,
                             # set by hand in config.json, kept on update (docs/tasks.md#unity-projects)
                             **({"unity": True} if old.get("unity") else {})}
    for key, val in (("obsolete", obsolete), ("repo", repo)):  # None = keep (docs/tasks.md#obsolete-projects)
        val = old.get(key) if val is None else (val.strip() or None)
        if val:
            cfg["projects"][name][key] = val
    save_config(cfg)
    state, detail = check_dir(cfg["machines"][machine], path, create=True)
    folder = {
        "ok": i18n.t("core.dossier_present", path),
        "created": i18n.t("core.dossier_cree", path),
        "error": i18n.t("core.attention_dossier_absent_et_non_cree", path, detail),
        "unreachable": i18n.t("core.attention_injoignable_dossier_non_verifi", machine, detail, path),
        "slow": i18n.t("core.attention_ne_repond_pas_dossier_non", machine, detail, path),
    }[state]
    return i18n.t("core.projet_enregistre_sur", name, machine, folder)


RUN_DOC = """
    model = opus, sonnet, haiku (or fable, or a full name claude-…); effort = low, medium, high,
    xhigh, max. Without a value: the project's setting (register_project model=…), else Claude Code's own
    on the machine (mostly Opus today); effort: medium. The Director's rule: haiku only for simple documentation /
    research, never for code (effort medium, high at most); sonnet medium for pure code execution; opus medium
    for everything else. Never low; Opus / Sonnet never above medium unless allow_high=true (proven
    comprehension problem)."""


def _settings(meta: dict) -> str:
    s = " · ".join(x for x in (meta.get("model"), meta.get("effort") and f"effort {meta['effort']}") if x)
    return f" [{s}]" if s else ""


def machine_check(cfg: dict, project: str, machine: str | None) -> None:
    """machine = the machine the user named for this task (run_task machine=…): refused (ValueError, nothing
    launched) when it is not a registered machine (name or ssh host, any case) or not the project's machine
    (frictions 2026-12-08: a dictated "linuxchan" read as another machine, task launched on the wrong PC)."""
    if not machine or project not in cfg["projects"]:
        return
    want = cfg["projects"][project]["machine"]
    named = machine.strip().lower()
    match = [m for m, v in cfg["machines"].items() if named in (m.lower(), str(v.get("host") or "").lower())]
    if not match:
        raise ValueError(i18n.t("core.machine_inconnue_demander", machine, ", ".join(sorted(cfg["machines"]))))
    if want not in match:
        raise ValueError(i18n.t("core.machine_autre_que_celle_du_projet", project, want, machine))


def run_task(project: str, prompt: str, machine: str | None = None, model: str | None = None,
             effort: str | None = None, allow_high: bool = False, attachments: list[str] | None = None,
             loads_model: bool = False) -> str:
    """Starts a new Claude Code session on the project's machine, in the background.
    The prompt must stand on its own: the worker does not see this conversation.
    attachments = files the Director uploaded on the desk (host paths under ~/.dispatch/uploads, as cited in the
    `[pièce jointe : …]` lines), or files delivered by a finished task of the host in its own output folder
    (handed_files.py), copied to the PC at launch; any other path is refused, nothing launched.
    loads_model = the task will load an AI model on the PC: refused when its reservable memory is too low
    (docs/memory.md). Not declared: only a warning."""
    cfg = load_config()
    machine_check(cfg, project, machine)
    pj = attachment_list(attachments, UPLOADS) or None  # refused at once, before the queue
    if project in cfg["projects"]:
        obsolete_check(cfg, project)  # before the quota queue: never queued, never rerouted
    model, effort = check_model(model), check_effort(effort)
    rule_effort(model or cfg["projects"].get(project, {}).get("model"), effort, allow_high)
    warn = freeze_check(cfg, project) if project in cfg["projects"] else ""  # unknown project: launch says so
    if project not in cfg["projects"]:
        launch(project, prompt, model=model, effort=effort)  # raises "Projet inconnu"
    r = quota_route(cfg, project, "run", model=model, effort=effort, loads_model=loads_model)
    if r["action"] == "queue":
        return warn + queue_text(enqueue(cfg, "run", project, prompt, r, model, effort, attachments=pj,
                                         loads_model=loads_model), r)
    if r["action"] == "reroute":
        twin = r["project"]
        meta = launch(twin, _reroute_prompt(cfg, project, twin) + prompt, model=model, effort=effort,
                      extra={"rerouted_from": project, "reroute_why": r["why"]}, attachments=pj, loads_model=loads_model)
        return (i18n.t("core.tache_lancee_sur_compte_au_lieu", warn, meta['task_id'], meta['machine'], twin, r['twin_account'], cfg['projects'][project]['machine'], project, r['account'], r['why'], _settings(meta), r['note'] + released_note(meta) + memory_note(meta) + secret_note(cfg)))
    meta = launch(project, prompt, model=model, effort=effort, attachments=pj, loads_model=loads_model)
    return i18n.t("core.tache_lancee_sur", warn, meta['task_id'], meta['machine'], project, _settings(meta),
                  r['note'] + released_note(meta) + memory_note(meta) + secret_note(cfg))


run_task.__doc__ += RUN_DOC


def _inherit_effort(prev: dict) -> str | None:
    """Effort inherited from an earlier task: an old `low` becomes medium (rule of 2026-12-08)."""
    return "medium" if prev.get("effort") == "low" else prev.get("effort")


def _rule_follow(cfg: dict, prev: dict, model: str | None, effort: str | None, allow_high: bool) -> None:
    """Rule applied to the final pair of a follow-up, when the model or the effort is changed explicitly."""
    if model or effort:
        rule_effort(model or prev.get("model") or cfg["projects"].get(prev.get("project"), {}).get("model"),
                    effort or _inherit_effort(prev), allow_high)


def follow_up(task_id: str, message: str, model: str | None = None, effort: str | None = None,
              allow_high: bool = False, confirm_cost: bool = False, relay: bool = False,
              attachments: list[str] | None = None, loads_model: bool | None = None) -> str:
    """Continues the same remote session (with all its context): answer to a worker's QUESTION or next
    instruction. If the session is still running (this task or a follow-up), the message is INJECTED into it: the
    worker reads it as soon as its current action ends, without being interrupted (resent as a follow_up if not read
    before the end). model / effort: without a value, those of the previous task; otherwise changed for this
    follow-up (the context is kept); ignored for an injected message. REFUSED (nothing launched) when the session's
    context is ≥ follow_cost_guard and the prompt cache would be lost (last call older than the cache lifetime, or
    another model), or changes model within the cache lifetime on a context ≥ follow_cost_switch, or exceeds
    follow_cost_max even with a warm cache: confirm_cost=True launches it anyway. relay=True: the message passes on
    the user's request or decision; an injected message then says it comes from the user (header `slip_wrap_user`);
    ignored when the session is resumed (the message is then the user turn itself). attachments: like run_task
    (copied to the task's PC; injected message: copied first, a failed copy injects nothing).
    loads_model: like run_task; without a value, that of the previous task; False = this follow-up loads no model.
    An injected message is refused only with loads_model=True given here."""
    pj = attachment_list(attachments, UPLOADS) or None
    for last in (False, True):
        live = live_task(task_id)
        if live:
            break
        try:
            return _follow(task_id, message, model, effort, allow_high, guard=not confirm_cost, attachments=pj,
                           loads_model=loads_model)[0]
        except SessionBusy:  # resumed by someone else (desk, maestro-events) meanwhile: the message is injected there
            if last:
                raise
    mem_note = ""
    if loads_model:  # an injection never goes through launch(): checked here, before anything is copied
        cfg, lm = load_config(), read_meta(task_dir(live))
        if lm.get("project") in cfg["projects"]:
            mem = memory_check(cfg, lm["project"], True)
            mem_note = memory_note({"machine": lm.get("machine"), "memory": mem, "loads_model": True})
    if pj:
        cfg, lm = load_config(), read_meta(task_dir(live))
        mach = cfg["machines"].get(lm.get("machine"))
        if not mach:
            raise ValueError(i18n.t("srv.machine_inconnue", lm.get("machine")))
        message = attach_to(mach, pj, message)[0]
    r = slip(live, message, by=i18n.t("core.le_producer"), relay=relay)
    if loads_model:  # kept for a relaunch of the unread message and for the next follow-ups
        with _LaunchLock():
            write_meta(task_dir(live), {**read_meta(task_dir(live)), "loads_model": True})
    note = (" " + i18n.t("core.model_effort_ignores_la_session_tourne")) if model or effort else ""
    return slip_reply(r) + note + mem_note


def _follow(task_id: str, message: str, model: str | None = None, effort: str | None = None,
            allow_high: bool = False, extra: dict | None = None, guard: bool = False,
            attachments: list[str] | None = None, loads_model: bool | None = None) -> tuple[str, str | None]:
    """Body of follow_up when the session is not running: (text of the answer, id of the new task).
    guard: apply cost_guard (the Producer's follow_up only, never dispatch's own relaunches)."""
    cfg, prev = load_config(), read_meta(task_dir(task_id))
    if prev.get("project") in cfg["projects"]:
        obsolete_check(cfg, prev["project"])  # before the quota queue
    model, effort = check_model(model), check_effort(effort)
    _rule_follow(cfg, prev, model, effort, allow_high)
    # Model that will really be asked (resume, launch): an inherited alias may have moved to a newer version
    asked = model or prev.get("model") or cfg["projects"].get(prev.get("project"), {}).get("model")
    refused = cost_guard(task_dir(task_id), prev, asked) if guard else ""
    if refused:
        raise ValueError(refused)
    cache = cache_switch_warning(task_dir(task_id), prev, asked) or heavy_context_warning(task_dir(task_id), prev, asked)
    prev = {**prev, "effort": _inherit_effort(prev)}
    loads_model = bool(prev.get("loads_model")) if loads_model is None else loads_model
    warn = freeze_check(cfg, prev["project"]) if prev.get("project") in cfg["projects"] else ""
    if prev.get("project") in cfg["projects"]:
        r = quota_route(cfg, prev["project"], "follow", model=model or prev.get("model"), effort=effort or prev.get("effort"))
        if r["action"] != "launch":  # a continuation keeps its session, hence its machine: never rerouted
            st = state_of(task_dir(task_id))
            if st in ("running", "queued"):
                raise ValueError(i18n.t("core.la_tache_est_encore", task_id, i18n.t("ui.en_cours_3") if st == 'running' else i18n.t("ui.en_file")))
            session = (read_output(task_dir(task_id)) or {}).get("session_id") or prev.get("session_id")
            qid = enqueue(cfg, "follow", prev["project"], message, r, model or prev.get("model"),
                          effort or prev.get("effort"), parent=task_id, session_id=session, extra=extra,
                          attachments=attachments, loads_model=loads_model)
            return warn + queue_text(qid, r) + cache + chain_note(qid, cfg), qid
        note = r["note"]
    else:
        note = ""
    meta = resume(task_id, message, extra=extra, model=model, effort=effort, allow_high=allow_high,
                  attachments=attachments, loads_model=loads_model)
    note += released_note(meta) + memory_note(meta) + secret_note(cfg)
    return (i18n.t("core.tache_lancee_suite_de_meme_session", warn, meta['task_id'], task_id, _settings(meta), note, cache)
            + chain_note(meta["task_id"], cfg)), meta["task_id"]


def slip_flush(task_id: str) -> str | None:
    return _slip_flush(task_id, _follow)  # the part does the work; _follow stays here


slip_flush.__doc__ = _slip_flush.__doc__  # shown by the tool `extra`


def resume(task_id: str, message: str, extra: dict | None = None, model: str | None = None,
           effort: str | None = None, new_id: str | None = None, allow_high: bool = False,
           attachments: list[str] | None = None, loads_model: bool | None = None) -> dict:
    """Body of follow_up, shared with the web desk (extra = fields added to meta.json,
    e.g. {"direct": True} for a direct message from the Director). Empty model / effort = those of the
    previous task (without --model, claude already keeps the session's model; the effort, not).
    loads_model None = that of the previous task."""
    model, effort = check_model(model), check_effort(effort)
    d = task_dir(task_id)
    cfg = load_config()
    _rule_follow(cfg, read_meta(d), model, effort, allow_high)
    if new_id is None:  # start outside the queue (direct message from the desk…): hard limit of the Producer's account
        survival_block(cfg, read_meta(d).get("project"))
    st = state_of(d)
    if st == "running":
        raise SessionBusy(i18n.t("core.la_tache_tourne_encore", task_id))
    if st == "queued":
        raise ValueError(i18n.t("core.la_tache_est_encore_en_file", task_id))
    prev = read_meta(d)
    out = read_output(d) or {}
    session = out.get("session_id") or prev["session_id"]
    # Two claudes on the same session (continuation of an older task of the chain) would step on each other
    other = session_task(session, task_id)
    if other:
        raise SessionBusy(i18n.t("core.la_session_de_est_deja_reprise", task_id, other))
    cause = interruption_of(d) if st == "interrupted" else ""
    recovery = recovery_rule(prev, cause) if st == "interrupted" or prev.get("leftover_processes") else ""
    return launch(prev["project"], message, resume_session=session, parent=task_id, extra=extra, task_id=new_id,
                  recovery=recovery, model=model or prev.get("model"), effort=effort or _inherit_effort(prev),
                  attachments=attachments,
                  loads_model=bool(prev.get("loads_model")) if loads_model is None else loads_model)


def unreachable_text(meta: dict) -> str:
    """Cause of a task failed because its machine stopped answering: by maestro-events (docs/tasks.md#unreachable-machine)
    or by the end of its ssh (`ssh`, docs/tasks.md#connection-lost)."""
    u = meta.get("unreachable") or {}
    hm = lambda t: time.strftime("%H:%M", time.localtime(t or 0))  # noqa: E731
    machine = u.get("machine") or meta.get("machine")
    text = i18n.t("core.echec_connexion_coupee", machine, hm(u.get("at"))) if u.get("ssh") else \
        i18n.t("core.echec_pc_injoignable", machine, hm(u.get("since")), u.get("minutes"))
    if u.get("back"):
        text += " " + i18n.t("core.pc_revenu_session_peut_avoir_continue", hm(u["back"]), meta.get("task_id"))
    return text


def launcher_lost_text(meta: dict) -> str:
    """Cause of a task failed because its launcher died on the host (docs/tasks.md#lost-launcher)."""
    text = i18n.t("core.echec_lanceur_mort", time.strftime("%H:%M", time.localtime(meta["launcher_lost"].get("at") or 0)))
    if not _on_host(meta):
        text += " " + i18n.t("core.lanceur_mort_session_peut_continuer", meta.get("machine"), meta.get("task_id"))
    return text


def tasks(only_active: bool = True, project: str | None = None) -> str:
    """State of the tasks. only_active=True: running, plus the finished ones not yet read."""
    rows = []
    for d, meta in sorted(_tasks_meta(), key=lambda x: start_key(x[0], x[1].get("started")), reverse=True):
        if project and meta["project"] != project:
            continue
        st = state_of(d)
        if only_active and st not in ("running", "queued") and meta.get("seen"):
            continue
        if (d / "leftover").exists():
            meta["leftover_processes"] = True  # just set by state_of
        if st == "failed" and (d / "launcher_gone").exists():
            meta = read_meta(d)  # just closed by state_of: cause written in meta.json
        flag = ("" if meta.get("seen") or st in ("running", "queued") else " " + i18n.t("core.marque_nouveau")) + \
            ((" " + i18n.t("core.direct_message_du_director_depuis_le")) if meta.get("direct") else "") + \
            ((" " + i18n.t("core.processus_laisses_sur_le_pc")) if meta.get("leftover_processes") else "")
        if st == "running" and (b := blocked_of(d, st)):
            st, flag = "blocked", flag + (" " + i18n.t("core.reprend_seule_ne_pas_relancer", blocked_text({**b, "action": guard.inline(b.get("action") or "")})))
        if st == "interrupted":
            flag += " " + i18n.t("core.marque_interrompue", interruption_of(d))
        if st == "needs_input" and meta.get("dismissed"):
            flag += (" " + i18n.t("core.question_classee_sans_suite"))
        if st == "queued":
            flag += (" " + (i18n.t("core.en_attente_unity", meta['queued'].get('blocker') or '?')
                            if meta['queued'].get('wait') == 'unity'
                            else i18n.t("core.en_attente_session", meta['queued'].get('blocker') or '?')
                            if meta['queued'].get('wait') == 'session'
                            else i18n.t("core.en_attente_de_quota", meta['queued'].get('why') or '?')))
        if meta.get("rerouted_from"):
            flag += (" " + i18n.t("core.reroutee_depuis_faute_de_quota", meta['rerouted_from']))
        if (meta.get("memory") or {}).get("state") == "low":
            flag += " " + i18n.t("core.memoire_marque", _gb(meta["memory"]["free"]))
        if meta.get("survival_cut"):
            flag += (" " + i18n.t("core.coupee_par_la_limite_dure_de", meta['survival_cut'].get('requeued')))
        if meta.get("unreachable"):
            flag += " [" + unreachable_text(meta) + "]"
        if meta.get("launcher_lost"):
            flag += " [" + launcher_lost_text(meta) + "]"
        if meta.get("survival_resume"):
            flag += (" " + i18n.t("core.reprise_de_coupee_par_la_limite", meta['survival_resume']))
        if meta.get("slip_followup"):
            flag += (" " + i18n.t("core.relance_des_messages_glisses_non_lus", meta['slip_followup']))
        if st == "needs_input" and (to := card_mark(d).get("to")):
            flag += " " + i18n.t("core.card_flag", to)
        flag += slips_flag(d, meta, st)
        if st in ("running", "blocked") or not meta.get("seen"):  # whole out.json read once: live or new rows only
            flag += subagent_flag(d) + denials_flag(d)
        flag += _settings(meta)
        rows.append(f"- {meta['task_id']} | {meta['project']} @ {meta['machine']} | {st}{flag} | "
                    f"{i18n.t('core.depuis_depart', meta.get('started') or '?')} | {meta['prompt_preview'][:80]!r}")
    # Current time: the Producer only has the date (Claude Code) and writes dated `when` (audit of 2026-12-10)
    now = time.strftime(i18n.t("core.maintenant_y_m_d_h_m"))
    return now + "\n" + ("\n".join(rows) or i18n.t("core.aucune_tache"))


def task_result(task_id: str, full: bool = False) -> str:
    """Report of a finished task (marks the task as read)."""
    d = task_dir(task_id)
    st = state_of(d)  # before read_meta: state_of may close the task (leftover)
    meta = read_meta(d)
    if st == "running":
        b = blocked_of(d, st)
        return i18n.t("core.tache_encore_en_cours", task_id) + (
            i18n.t("core.bloquee_elle_reprend_seule_une_fois", blocked_text({**b, "action": guard.inline(b.get("action") or "")})) if b else ".")
    if st == "queued":
        if meta['queued'].get('wait') == 'unity':
            return i18n.t("core.tache_en_file_unity", task_id, meta['queued'].get('blocker') or '?')
        if meta['queued'].get('wait') == 'session':
            return i18n.t("core.tache_en_file_session", task_id, meta['queued'].get('blocker') or '?')
        return i18n.t("core.tache_en_file_d_attente_de", task_id, meta['queued'].get('why') or '?')
    meta["seen"] = True
    write_meta(d, meta)
    out = read_output(d)
    if meta.get("survival_cut"):
        sc = meta["survival_cut"]
        return (i18n.t("core.tache_coupee_par_la_limite_dure", task_id, sc.get('why'), sc.get('requeued')))
    note = (unreachable_text(meta) + "\n") if meta.get("unreachable") else ""
    note += (launcher_lost_text(meta) + "\n") if meta.get("launcher_lost") else ""
    if out is None:
        err = (d / "err.log").read_text(encoding="utf-8", errors="replace")[-2000:] if (d / "err.log").exists() else ""
        return note + i18n.t("core.tache_pas_de_sortie_exploitable_erreurs", task_id, st, guard.frame(err, f"task {task_id}, errors"))
    text = out.get("result") or ""
    fc = {}
    try:  # a check that fails never hides the report
        fc = checked_files(d, meta, text)
        text = filepaths.rewrite(text, fc.get("fixed"))
    except Exception as e:  # noqa: BLE001
        print(f"dispatch: file_check {task_id}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    if not full:
        text = cut_report(text)
    cost = out.get("total_cost_usd")
    stats = i18n.t("core.tours_min", out.get('num_turns', '?'), round(out.get('duration_ms', 0) / 60000, 1)) + \
        (i18n.t("core.cout_api_equivalent", format(cost, '.2f')) if isinstance(cost, (int, float)) else "")
    session = out.get("session_id") or meta["session_id"]
    leftover = ((i18n.t("core.connexion_coupee_apres_le_compte_rendu", meta['machine']) + "\n")) if meta.get("leftover_processes") else ""
    leftover = note + leftover
    if st == "interrupted":
        leftover = ((i18n.t("core.interrompue_travail_non_termine_ne_pas", interruption_of(d)) + "\n") + leftover)
    return (i18n.t("core.tache_session_reprise_sur_le_pc", task_id, meta['project'], meta['machine'], st, stats, session, session, leftover, card_note(d, st) + slips_lines(d, meta) + denials_lines(d) + file_lines(fc, meta),
                    guard.frame(text, f"report of task {task_id}")))


def cancel_task(task_id: str) -> str:
    """Stops a running task: cuts the SSH connection, then stops the worker and everything it launched
    on the machine and verifies it. "stopped" only if verified; otherwise says so clearly."""
    d = task_dir(task_id)
    if state_of(d) == "queued":
        with _LaunchLock():
            meta = read_meta(d)
            if _in_queue(d, meta):  # launch() checks it under the same lock: it will not start
                meta["cancelled"], meta["seen"] = True, True
                write_meta(d, meta)
                (d / "exit").write_text("143")
                (d / "notified").touch()
                return i18n.t("core.tache_retiree_de_la_file_d", task_id)
    if state_of(d) != "running":
        return i18n.t("core.tache_deja_terminee", task_id)
    meta = read_meta(d)  # after the lock: with the pid of a task that has just left the queue
    stop_worker(meta)
    meta["cancelled"] = True
    meta["seen"] = True
    write_meta(d, meta)  # cancelled from now on: the killed wrapper will write nothing more
    (d / "exit").write_text("143")
    (d / "notified").touch()
    ok, detail = stop_remote(d, meta)  # on a Windows PC, cutting ssh kills nothing (incident of 2026-12-08)
    write_meta(d, meta)
    lost = [s for s in slips_of(d, meta) if s["state"] == "dropped"]
    lost = ((" " + i18n.t("core.message_s_glisse_s_jamais_lu", len(lost)) + " ")
            + " ; ".join(i18n.t("core.entre_guillemets", ' '.join(s['text'].split())[:120]) for s in lost) + ".") if lost else ""
    if ok:
        return i18n.t("core.tache_arretee", task_id) + (f" : {detail}." if detail else ".") + lost
    return (i18n.t("core.attention_tache_annulee_cote_dispatch_ma", task_id, detail, meta['machine'], meta.get('session_id'), lost))


DISMISS_NOTE_MAX = 500


def dismiss_question(task_id: str, note: str = "") -> str:
    """Closes without follow-up the QUESTION of an outdated task (settled elsewhere, answered directly): no longer
    "To decide" in the desk, without follow_up (no token). Only a task in needs_input.
    note = why (optional, shown in the task window)."""
    if not re.fullmatch(r"[\w-]{1,64}", task_id or ""):
        raise ValueError(i18n.t("core.identifiant_de_tache_invalide", repr(task_id)))
    d = task_dir(task_id)
    st = state_of(d)
    if st != "needs_input":
        raise ValueError(i18n.t("core.tache_etat_pas_une_question_en", task_id, st))
    meta = read_meta(d)
    meta.pop("leftover_processes", None)  # added by read_meta from the `leftover` file
    if meta.get("dismissed"):
        return i18n.t("core.tache_question_deja_classee_sans_suite", task_id, meta['dismissed'].get('at', '?'))
    note = " ".join(str(note or "").split())[:DISMISS_NOTE_MAX]
    meta["dismissed"] = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "note": note}
    write_meta(d, meta)
    return i18n.t("core.tache_question_classee_sans_suite", task_id) + (f" ({note})." if note else ".")


# Not in desk_tools.py with its neighbours: it checks a meeting, and meeting_tools.py loads desk_tools.py
def box_arrange(action: str, box: str = "", name: str = "", items: list[dict] | None = None) -> str:
    """Tidies the user's desk into their boxes (the desk server applies it, every screen follows).
    action: list (boxes and content) | new (name) creates a box | rename (box, name) | delete (box; the user can undo it
    for 1 day) | put (box, items=[{"kind": "meeting"|"task"|"report", "id": "<id>"}]) files these cards (a card is in
    one box only; if its window is open the user sees it move into the box) | out (box, items) takes the cards out of
    the box (they become cards to open again). Logged."""
    action = (action or "").strip().lower()
    bx = bureau_call("/api/boxes")
    live = [b for b in bx.get("boxes", []) if not b.get("gone")]
    if action == "list":
        return "\n".join(i18n.t("core.desk_box_list_row", b["id"], b["name"], len(b["items"]),
                                ", ".join(x["key"] for x in sorted(b["items"], key=lambda x: x["o"]))) for b in live) or i18n.t("core.desk_boxes_none")
    ops, say = [], ""
    if action == "new":
        bid = "p" + uuid.uuid4().hex[:8]
        x = max([b["x"] for b in live], default=-420) + 420  # right of the last box
        y = live[-1]["y"] if live else 0
        label = name or i18n.t("core.desk_box_default_name")
        ops, say = [{"op": "new", "id": bid, "name": label, "x": x, "y": y}], i18n.t("core.desk_box_created", bid, label)
    else:
        b = next((b for b in live if b["id"] == box), None)
        if not b:
            raise ValueError(i18n.t("core.desk_box_unknown", repr(box), ", ".join(x["id"] for x in live) or i18n.t("core.desk_none")))
        if action == "rename":
            ops, say = [{"op": "name", "id": box, "name": name}], i18n.t("core.desk_box_renamed", box, name)
        elif action == "delete":
            ops, say = [{"op": "del", "id": box}], i18n.t("core.desk_box_deleted", box)
        elif action in ("put", "out"):
            if not isinstance(items, list) or not items:
                raise ValueError(i18n.t("core.desk_items_expected"))
            o = max([x["o"] for x in b["items"]], default=-1)
            keys = []
            for it in items[:50]:
                kind, iid = str((it or {}).get("kind", "")), str((it or {}).get("id", ""))
                if kind not in BOX_KINDS:
                    raise ValueError(i18n.t("core.desk_kind_unknown", repr(kind), ", ".join(BOX_KINDS)))
                pfx, k = BOX_KINDS[kind]
                if kind == "meeting":
                    meeting_dir(iid)
                elif not (TASKS / iid).is_dir():
                    raise ValueError(i18n.t("core.desk_item_unknown", kind, iid))
                keys.append((pfx + iid, {"k": k, "id": iid, "at": int(time.time() * 1000)}))
            if action == "put":
                for key, it in keys:
                    o += 1
                    ops.append({"op": "put", "id": box, "key": key, "o": o, "it": it})
                say = i18n.t("core.desk_box_put", len(keys), box, b["name"])
            else:
                ops = [{"op": "out", "id": box, "key": key} for key, _ in keys]
                say = i18n.t("core.desk_box_out", len(keys), box)
        else:
            raise ValueError(i18n.t("core.desk_action_unknown"))
    bureau_call("/api/boxes", {"ops": ops})
    desk_log(action="box_" + action, kind="box", target=box or ops[0].get("id"), status="applied", detail=say)
    return say


# What a part uses and cannot import: rules of quota_routing, loaded after the meetings and the injected messages it reads;
# functions that stay here (a part never imports core)
sys.modules["meeting_tools"].obsolete_check = obsolete_check
sys.modules["meeting_tools"].survival_block = survival_block
sys.modules["slips"].freeze_check = freeze_check
sys.modules["slips"].survival_block = survival_block
sys.modules["quota_routing"].producer_account = producer_account
sys.modules["quota_routing"].check_model = check_model
sys.modules["quota_routing"].check_effort = check_effort
sys.modules["quota_routing"].card_lineage = card_lineage
sys.modules["quota_routing"]._inherit_effort = _inherit_effort


# Functions callable by the shell's generic `extra` tool: the tools, plus those
# added here without a dedicated MCP tool (a new dedicated tool requires a Reconnect).
TOOLS = {f.__name__: f for f in (list_projects, register_machine, set_machine_account, register_project, run_task,
                                 follow_up, tasks, task_result, cancel_task, dismiss_question, open_meeting, meeting_add, meeting_archive,
                                 meetings, end_meeting, desk_view, box_arrange, desk_show, desk_close, desk_status, postit, mindmap, decision, twins, budget, slip_flush)}
