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
import fcntl
import gzip
import importlib.util
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
import unicodedata
import uuid
from pathlib import Path

HOME = Path(os.environ.get("DISPATCH_HOME", Path.home() / ".dispatch"))
CONFIG = HOME / "config.json"
TASKS = HOME / "tasks"
TASKS.mkdir(parents=True, exist_ok=True)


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


def _P(*a, **kw) -> str:
    return prompts.render(*a, **kw)


FILES_RULE = _P("files_rule")
OUTPUTS = HOME / "outputs"


# No work that outlives the turn: `claude -p` 2.1.337 keeps going after its `result` as long as background
# tasks (Bash/PowerShell run_in_background, Monitor, background sub-agents) are running, and emits one
# `result` per turn. Technical block (checked on 2026-12-06 on 2.1.337: run_in_background parameter
# and Monitor tool absent): environment variable + denied tools; the instruction only doubles it.
WORKER_ENV = {"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1"}
BG_TOOLS = ["Monitor", "ScheduleWakeup", "CronCreate", "CronDelete", "RemoteTrigger"]
# Tools a worker task may never use: they wait for a human "yes" that `claude -p` cannot give (the task would
# block). PublishPlugin: publishing a plugin is done by the Director in an interactive session.
TASK_DENIED = [*BG_TOOLS, "PublishPlugin"]
# Model and effort per task (`claude --model` / `--effort`, 2.1.337): claude only warns about an unknown effort
# (and ignores it) and rejects an unknown model only at the first API call: we validate before launching.
MODEL_ALIASES = ("opus", "sonnet", "haiku", "fable")
MODEL_FULL = re.compile(r"claude-[a-z0-9][a-z0-9.-]*(\[1m\])?")
# Exact model behind each alias (read from the `init` event with claude 2.1.354, 2026-12-21). To update when an alias
# moves to a new version: model_switch compares it with the model of the last run (docs/tasks.md).
MODEL_CURRENT = {"opus": "claude-opus-5-6", "sonnet": "claude-sonnet-5-6", "haiku": "claude-haiku-5-5",
                 "fable": "claude-fable-5-2"}
MODEL_VERSION = re.compile(r"claude-[a-z]+-(\d{1,2})(?:-(\d{1,2}))?(?!\d)")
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


# ---------- config ----------

def load_config() -> dict:
    if not CONFIG.exists():
        return {"machines": {}, "projects": {}}
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def save_config(cfg: dict) -> None:
    CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------- task files ----------

def task_dir(task_id: str) -> Path:
    d = TASKS / task_id
    if not (d / "meta.json").exists():
        raise ValueError(i18n.t("core.tache_inconnue", task_id))
    return d


def read_meta(d: Path) -> dict:
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    if (d / "leftover").exists():  # set by the wrapper, which does not write meta.json
        meta["leftover_processes"] = True
    if "unreachable" not in meta and not meta.get("cancelled"):
        try:  # set by the wrapper too: its ssh stopped by itself (docs/tasks.md#connection-lost)
            at = round((d / "ssh_lost").stat().st_mtime)
            meta["unreachable"] = {"machine": meta.get("machine"), "at": at, "ssh": True}
        except OSError:
            pass
    return meta


def write_meta(d: Path, meta: dict) -> None:
    """Atomic write (temporary file + rename): a reader (desk, wait-any) never sees
    a half-written meta.json."""
    tmp = d / f".meta.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp"
    tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, d / "meta.json")


# Cache of read_output, per process: path -> (inode, end, fingerprint, line). `end` = byte following the last
# newline already read; `line` = last `result` line before `end` (bytes) or None; `fingerprint` = the 64 bytes
# before `end` (file rewritten at the same inode = read everything again). Bounded (LRU). Without it, a running task
# (no `result` yet) made out.json be re-read and decoded in full (up to ~20 MB, > 120 MB of RAM) on each call
# (maestro-events: every 15 s); with it, only the appended part is read, in OUT_CHUNK blocks.
_OUT_CACHE: dict = {}
OUT_CACHE_MAX = 512
OUT_CHUNK = 256 * 1024


def _lines_back(f, lo: int, hi: int):
    """(start, bytes) of the lines of f between lo (start of line) and hi, from last to first, read in blocks:
    the memory held is that of the longest line, not that of the file."""
    pos, carry = hi, b""
    while pos > lo:
        n = min(OUT_CHUNK, pos - lo)
        pos -= n
        f.seek(pos)
        buf = f.read(n) + carry
        parts = buf.split(b"\n")
        carry = parts[0]
        off = pos + len(buf)
        for p in reversed(parts[1:]):
            off -= len(p)
            yield off, p
            off -= 1
    yield lo, carry


def _result_obj(raw: bytes):
    line = raw.decode("utf-8", errors="replace")
    if '"type":"result"' not in line.replace(" ", ""):
        return None
    try:
        obj = json.loads(line)
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) and obj.get("type") == "result" else None


def read_output(d: Path) -> dict | None:
    """Final object of the worker: the last `result` line of out.json (stream-json stream, one JSON line per
    event; old tasks have a single object). Read from the end, then only the part appended
    since the previous call (_OUT_CACHE); a fresh object on each call (the caller may modify it)."""
    out = d / "out.json"
    key = str(out)
    try:
        f = out.open("rb")
    except OSError:
        _OUT_CACHE.pop(key, None)
        return None
    with f:
        st = os.fstat(f.fileno())
        size = st.st_size
        lo, prev = 0, None
        c = _OUT_CACHE.pop(key, None)
        if c and c[0] == st.st_ino and c[1] <= size:
            f.seek(max(0, c[1] - 64))
            if f.read(min(64, c[1])) == c[2]:
                lo, prev = c[1], c[3]
        if size == 0:
            return None
        found, end = None, None
        for off, raw in _lines_back(f, lo, size):
            if end is None:
                end = off  # 1st line returned = last line: `end` = byte following the last newline
            obj = _result_obj(raw)
            if obj is not None:
                found = (off, raw, obj)
                break
        if found and found[0] < end:
            line = found[1]  # `result` in a complete line: it becomes the reference
        else:
            end, line = (lo, prev) if found else (end, prev)  # in the unterminated final line: re-read on the next call
        f.seek(max(0, end - 64))
        _OUT_CACHE[key] = (st.st_ino, end, f.read(min(64, end)), line)
        while len(_OUT_CACHE) > OUT_CACHE_MAX:
            _OUT_CACHE.pop(next(iter(_OUT_CACHE)))
        if found:
            return found[2]
        return json.loads(prev) if prev is not None else None


def run_model(d: Path) -> str:
    """Model actually used: `init` event at the head of out.json ("claude-opus-5-6";
    suffixed "[1m]" by claude before 2.1.354); empty if absent (task not started yet, old task)."""
    out = d / "out.json"
    try:
        with out.open("rb") as f:
            head = f.read(512 * 1024).decode("utf-8", errors="replace")
    except OSError:
        return ""
    for line in head.splitlines():
        if '"subtype":"init"' in line.replace(" ", ""):
            try:
                return str(json.loads(line).get("model") or "")
            except (json.JSONDecodeError, AttributeError):
                return ""
    return ""


# Prompt cache specific to the exact model (5.5 and 5.6 do not share it): a follow_up that changes model re-reads
# the whole conversation cold
# (1 h cache write = 2x the input price) instead of re-reading it from cache (0.05x); same after the cache lifetime.
# Small contexts and heavy ones are warned about; the Producer's follow_up on a heavy one that would lose the cache
# is refused unless confirm_cost=true (follow_cost_guard, follow_cost_switch, follow_cost_max).
CACHE_SWITCH_MIN = 50_000   # context (tokens) below which the full re-read is negligible
CACHE_TAIL = 4 * 1024 * 1024  # end of out.json read to find the last call
INPUT_PRICE = {"opus": 4.0, "sonnet": 2.0, "haiku": 0.1, "fable": 8.0}  # $/M input tokens (2026-11)


def _setting(key: str, default, cfg: dict | None = None):
    """settings.get(key, cfg); when the loaded settings module does not know the key (a new settings.py that fails
    to load, a caller holding an old module): the registry value if `cfg` has one, else `default`."""
    try:
        return settings.get(key, cfg)
    except KeyError:
        return cfg[key] if cfg and key in cfg else default


def cache_ttl() -> int:
    """Lifetime (s) of the workers' prompt cache: setting prompt_cache_ttl (default 3600, Claude Code's 1 h cache)."""
    return int(_setting("prompt_cache_ttl", 3600) or 3600)


def model_family(model: str | None) -> str:
    """"opus", "claude-opus-5-6", "claude-opus-5-5[1m]" → opus; empty if unknown."""
    m = (model or "").lower()
    return next((f for f in INPUT_PRICE if f in m), "")


def model_version(model: str | None) -> tuple[int, int] | None:
    """"claude-opus-5-6" → (5, 6), "claude-haiku-4-5-20251001" → (4, 5); None for an alias or an unknown form."""
    m = MODEL_VERSION.match((model or "").lower())
    return (int(m[1]), int(m[2] or 0)) if m else None


def context_window(model: str | None) -> int | None:
    """Context window known from the model name alone (running task, no `modelUsage` yet): 1M with the "[1m]" suffix
    and for every 5.x model, suffix or not (contextWindow measured on opus, sonnet, haiku and fable, 2026-12-21)."""
    v = model_version(model)
    return 1_000_000 if "[1m]" in (model or "").lower() or (v and v[0] == 5) else None


def last_context(d: Path) -> int:
    """Context size at the last call of the main session (excluding sub-agents): input + cache read +
    cache written of the last `assistant` event of out.json; 0 if not found."""
    try:
        with (d / "out.json").open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - CACHE_TAIL))
            tail = f.read().decode("utf-8", errors="replace")
    except OSError:
        return 0
    for line in reversed(tail.splitlines()):
        if '"assistant"' not in line:
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("type") != "assistant" or e.get("parent_tool_use_id"):
            continue
        u = (e.get("message") or {}).get("usage") or {}
        return sum(int(u.get(k) or 0) for k in
                   ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    return 0


# ---------- context, tokens and API-equivalent cost of a task (desk gauges, docs/tasks.md#consumption) ----------
# Price of a token relative to an input token, the same for every model (Claude Code's list, checked 2026-12 against
# modelUsage.costUSD): output 5x, cache read 0.05x, cache write 1.25x (5 min) / 2x (1 h).
TOKEN_WEIGHT = {"in": 1.0, "out": 5.0, "read": 0.05, "w5m": 1.25, "w1h": 2.0}
USAGE_KINDS = ("in", "out", "read", "write")
# Incremental reading of out.json for the live figures: path -> (inode, offset, fingerprint, state). Only the part
# appended since the previous call is read (a running task's out.json grows to tens of MB).
_USAGE_CACHE: dict = {}
USAGE_CACHE_MAX = 256
USAGE_CHUNK = 1024 * 1024


def _tok(u: dict, camel: bool = False) -> dict:
    """{in, out, read, write, w1h} of an API `usage` (snake_case) or of a `modelUsage` entry (camelCase).
    Cache writes without the 5 min / 1 h detail count as 1 h (the workers' Claude Code writes a 1 h cache)."""
    def g(k):
        v = u.get(k)
        return int(v) if isinstance(v, (int, float)) else 0
    if camel:
        t = {"in": g("inputTokens"), "out": g("outputTokens"), "read": g("cacheReadInputTokens"),
             "write": g("cacheCreationInputTokens")}
        has = "cacheCreationEphemeral1hInputTokens" in u or "cacheCreationEphemeral5mInputTokens" in u
        h = g("cacheCreationEphemeral1hInputTokens")
    else:
        t = {"in": g("input_tokens"), "out": g("output_tokens"), "read": g("cache_read_input_tokens"),
             "write": g("cache_creation_input_tokens")}
        cc = u.get("cache_creation") if isinstance(u.get("cache_creation"), dict) else {}
        v = cc.get("ephemeral_1h_input_tokens")
        has, h = bool(cc), (int(v) if isinstance(v, (int, float)) else 0)
    t["w1h"] = h if has else t["write"]
    return t


def _tok_sum(items) -> dict:
    s = {k: 0 for k in (*USAGE_KINDS, "w1h")}
    for t in items:
        for k in s:
            s[k] += t.get(k, 0)
    return s


def _tok_minus(a: dict, b: dict) -> dict:
    return {k: max(0, a.get(k, 0) - b.get(k, 0)) for k in (*USAGE_KINDS, "w1h")}


def _tok_weight(t: dict) -> float:
    """Cost of t in input-token equivalents."""
    w = TOKEN_WEIGHT
    return (t["in"] * w["in"] + t["out"] * w["out"] + t["read"] * w["read"] + t["w1h"] * w["w1h"]
            + max(0, t["write"] - t["w1h"]) * w["w5m"])


def _usage_line(st: dict, raw: bytes) -> None:
    if b'"usage"' not in raw and b'"subtype"' not in raw:  # cheap filter: the key order of a line is not fixed
        return
    try:
        e = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return
    if not isinstance(e, dict):
        return
    if e.get("type") == "assistant" and not e.get("parent_tool_use_id"):
        m = e.get("message") if isinstance(e.get("message"), dict) else {}
        u = m.get("usage")
        if isinstance(u, dict):
            t = _tok(u)
            mid = m.get("id") or f"_{len(st['msgs'])}"
            prev = st["msgs"].get(mid)  # one event per content block, same id: keep the largest output
            if prev is None or t["out"] >= prev["out"]:
                st["msgs"][mid] = t
            st["ctx"] = t["in"] + t["read"] + t["write"]
    elif e.get("type") == "assistant":  # message of a sub-agent: its real model (call > definition > env > lead)
        m = e.get("message") if isinstance(e.get("message"), dict) else {}
        s = st["subs"].get(e.get("parent_tool_use_id"))
        if s is not None and not s["model"]:
            s["model"] = model_family(m.get("model")) or str(m.get("model") or "")
    elif e.get("type") == "system":
        sub = e.get("subtype")
        if sub == "init" and not st["model"]:
            st["model"] = str(e.get("model") or "")
        elif sub == "task_started" and e.get("task_type", "local_agent") == "local_agent":
            st["started"] += 1
            st["sub_at"] = len(st["msgs"])
            if e.get("tool_use_id"):
                st["subs"][e["tool_use_id"]] = {"type": str(e.get("subagent_type") or ""), "model": ""}
        elif sub == "compact_boundary":
            st["compact"] += 1
        elif sub == "task_notification":
            u = e.get("usage") if isinstance(e.get("usage"), dict) else {}
            n = u.get("total_tokens")
            st["sub_total"] += int(n) if isinstance(n, (int, float)) else 0
            st["ended"] += 1


def stream_usage(d: Path) -> dict | None:
    """Figures read from the stream-json flow of out.json (live, also for a task without a `result` line): context
    at the last call of the main session, its tokens (sum of its calls, deduplicated per message id; output is
    undercounted by the stream), sub-agents started / finished and their total tokens (task_notification, without
    detail per kind), model of the init event; `turns` = calls of the main session, `turns_since_sub` = those since
    the last sub-agent started (all of them without any), `compactions` (compact_boundary events), `sub_models` =
    model family -> sub-agents (from their own messages; one still without a message is not counted). None without out.json. Only the part appended since the previous call
    is read (_USAGE_CACHE)."""
    out = d / "out.json"
    key = str(out)
    try:
        f = out.open("rb")
    except OSError:
        _USAGE_CACHE.pop(key, None)
        return None
    with f:
        fs = os.fstat(f.fileno())
        size, ino = fs.st_size, fs.st_ino
        st, pos = None, 0
        c = _USAGE_CACHE.pop(key, None)
        if c and c[0] == ino and c[1] <= size:
            f.seek(max(0, c[1] - 64))
            if f.read(min(64, c[1])) == c[2]:
                pos, st = c[1], c[3]
        if st is None:
            pos, st = 0, {"msgs": {}, "ctx": 0, "model": "", "started": 0, "ended": 0, "sub_total": 0,
                          "subs": {}, "sub_at": 0, "compact": 0}
        f.seek(pos)
        carry = b""
        while pos < size:
            buf = f.read(min(USAGE_CHUNK, size - pos))
            if not buf:
                break
            parts = (carry + buf).split(b"\n")
            carry = parts.pop()
            for raw in parts:
                _usage_line(st, raw)
            pos += len(buf)
        end = pos - len(carry)  # the unterminated final line is read again next time
        f.seek(max(0, end - 64))
        _USAGE_CACHE[key] = (ino, end, f.read(min(64, end)), st)
        while len(_USAGE_CACHE) > USAGE_CACHE_MAX:
            _USAGE_CACHE.pop(next(iter(_USAGE_CACHE)))
    models: dict = {}
    for s in st["subs"].values():
        if s["model"]:
            models[s["model"]] = models.get(s["model"], 0) + 1
    return {"context": st["ctx"], "main": _tok_sum(st["msgs"].values()), "model": st["model"],
            "sub_started": st["started"], "sub_ended": st["ended"], "sub_total": st["sub_total"],
            "turns": len(st["msgs"]), "turns_since_sub": len(st["msgs"]) - st["sub_at"],
            "compactions": st["compact"], "sub_models": models}


def _model_usage(out: dict | None) -> dict:
    mu = (out or {}).get("modelUsage")
    return {k: v for k, v in mu.items() if isinstance(v, dict)} if isinstance(mu, dict) else {}


def _parent_result(d: Path, meta: dict, out: dict) -> tuple[bool, dict | None]:
    """(same session, parent's `result` with modelUsage) for a follow_up: modelUsage and total_cost_usd are
    cumulative over a session (result.usage is not), so a follow-up subtracts its parent's. (False, None) when the
    task does not continue its parent's session."""
    pid = str(meta.get("parent") or "")
    if not re.fullmatch(r"[\w-]{1,64}", pid):
        return False, None
    pd = TASKS / pid
    try:
        pout = read_output(pd)
        psid = (pout or {}).get("session_id") or read_meta(pd).get("session_id")
    except (OSError, ValueError):
        return False, None
    sid = out.get("session_id") or meta.get("session_id")
    if not sid or psid != sid:
        return False, None
    return True, (pout if isinstance(pout, dict) and _model_usage(pout) else None)


def task_usage(d: Path, meta: dict | None = None, out: dict | None = None) -> dict | None:
    """Context, tokens and API-equivalent cost of a task, for the desk gauges (docs/tasks.md#consumption).
    `result` line present: exact. main = result.usage (this run only); sub-agents = modelUsage (whole session,
    sub-agents included) minus the parent's for a follow-up, minus main; cost = total_cost_usd (minus the parent's),
    split between main and sub-agents by the token weights within the main model's costUSD.
    Otherwise (running, cut, no `result`; or a follow-up whose parent has no `result`): approx=True, stream figures,
    sub-agents as a total only (sub_total), cost of the main session only (cost_main, price table INPUT_PRICE).
    None if nothing is known."""
    if meta is None:
        meta = read_meta(d)
    if out is None:
        out = read_output(d)
    s = stream_usage(d)
    r = out if isinstance(out, dict) and isinstance(out.get("usage"), dict) else None
    if s is None and r is None:
        return None
    s = s or {"context": 0, "main": _tok_sum([]), "model": "", "sub_started": 0, "sub_ended": 0, "sub_total": 0}
    model = (s["model"] or meta.get("model") or "").removesuffix("[1m]")
    marks = {name: int(_setting(k, dflt) or 0) for name, k, dflt in
             (("switch", "follow_cost_switch", 50_000), ("guard", "follow_cost_guard", 150_000),
              ("max", "follow_cost_max", 250_000))}  # 0 = rule off
    res = {"model": model, "context": s["context"], "context_max": context_window(s["model"] or meta.get("model")),
           "marks": marks, "subagents": max(s["sub_started"], s["sub_ended"]),
           "approx": True, "main": None, "sub": None, "sub_total": s["sub_total"],
           "cost": None, "cost_main": None, "cost_sub": None}
    same, parent = _parent_result(d, meta, r) if r else (False, None)
    if r and r["usage"].get("iterations") and not res["context"]:
        it = r["usage"]["iterations"]
        if isinstance(it, list) and isinstance(it[-1], dict):
            t = _tok(it[-1])
            res["context"] = t["in"] + t["read"] + t["write"]
    mus = _model_usage(r)
    # Exact window of this session's model, even when the parent's figures are missing
    cw = next((v.get("contextWindow") for k, v in mus.items() if k.removesuffix("[1m]") == model), None)
    if isinstance(cw, (int, float)) and cw > 0:
        res["context_max"] = int(cw)
    if r and not (same and parent is None):
        main = _tok(r["usage"])
        pmus = _model_usage(parent)
        own = {k: _tok_minus(_tok(v, camel=True), _tok(pmus.get(k, {}), camel=True)) for k, v in mus.items()}
        cost, pcost = r.get("total_cost_usd"), (parent or {}).get("total_cost_usd")
        if isinstance(cost, (int, float)):
            cost = max(0.0, cost - (pcost if isinstance(pcost, (int, float)) else 0))
        else:
            cost = None
        mkey = next((k for k in own if k.removesuffix("[1m]") == model), None) or \
            max(own, key=lambda k: _tok_weight(own[k]), default=None)
        sub = _tok_minus(_tok_sum(own.values()), main) if own else None
        cost_main = None
        if mkey:
            raw, praw = mus[mkey].get("costUSD"), pmus.get(mkey, {}).get("costUSD")
            if isinstance(raw, (int, float)) and cost is not None:
                mcost = max(0.0, raw - (praw if isinstance(praw, (int, float)) else 0))
                w = _tok_weight(own[mkey])
                cost_main = min(cost, mcost * min(1.0, _tok_weight(main) / w) if w else mcost)
            cw = mus[mkey].get("contextWindow")
            if not model and isinstance(cw, (int, float)) and cw > 0:
                res["context_max"] = int(cw)
            res["model"] = res["model"] or mkey.removesuffix("[1m]")
        res.update(approx=False, main={k: main[k] for k in USAGE_KINDS},
                   sub={k: sub[k] for k in USAGE_KINDS} if sub else None, cost=cost, cost_main=cost_main,
                   cost_sub=max(0.0, cost - cost_main) if cost is not None and cost_main is not None else None)
        return res
    main = _tok(r["usage"]) if r else s["main"]  # result.usage is this run's own, even without the parent's figures
    price = INPUT_PRICE.get(model_family(model) or "opus", INPUT_PRICE["opus"])
    res.update(main={k: main[k] for k in USAGE_KINDS}, cost_main=_tok_weight(main) * price / 1e6)
    return res


HEAVY_CONTEXT = 150_000  # context (tokens) from which a follow-up warns: each of its turns re-reads it


def session_age(d: Path, now: float | None = None) -> float | None:
    """Seconds since the last call of the task's session (mtime of exit / out.json); None if neither exists."""
    try:
        end = max(p.stat().st_mtime for p in (d / "exit", d / "out.json") if p.exists())
    except ValueError:
        return None
    return (time.time() if now is None else now) - end


def model_switch(d: Path, prev: dict, model: str | None) -> tuple[str, str, str] | None:
    """(previous model, new model, new family) when `model` runs on another exact model than the previous task's (the
    cache is per exact model: claude-opus-5-5 → claude-opus-5-6 loses it); None when unchanged, not given (claude then
    keeps the session's exact model) or unknown. An alias of the same family is a switch only when MODEL_CURRENT is
    newer than the last run: a table late on Claude Code never refuses anything."""
    new = model_family(model)
    old = (run_model(d) or prev.get("model") or "").removesuffix("[1m]")
    if not model or not new or not model_family(old):
        return None
    if new != model_family(old):
        return old, model, new
    asked = model.lower().removesuffix("[1m]")
    if asked in MODEL_ALIASES:
        if old.lower() in MODEL_ALIASES or (model_version(old) or (0, 0)) >= model_version(MODEL_CURRENT[asked]):
            return None
        return old, MODEL_CURRENT[asked], new
    return None if asked == old.lower() else (old, model, new)


def cold_cost(ctx: int, family: str) -> float:
    """$ of rewriting `ctx` tokens into the 1 h cache (2x the input price)."""
    return ctx * 2 * INPUT_PRICE[family or "opus"] / 1e6


def hot_cost(ctx: int, family: str) -> float:
    """$ of re-reading `ctx` tokens from the cache (0.05x the input price)."""
    return ctx * 0.05 * INPUT_PRICE[family or "opus"] / 1e6


def heavy_context_warning(d: Path, prev: dict, model: str | None, now: float | None = None) -> str:
    """Warning (empty text otherwise) when a continuation resumes a session whose last context is ≥ HEAVY_CONTEXT:
    each turn re-reads it (from the cache, or rewritten cold after the cache lifetime); a short retouch costs less as
    a new task with a summary."""
    ctx = last_context(d)
    if ctx < HEAVY_CONTEXT:
        return ""
    fam = model_family(model or run_model(d) or prev.get("model") or "") or "opus"
    age = session_age(d, now)
    turn = hot_cost(ctx, fam)
    first = turn if age is not None and age < cache_ttl() else cold_cost(ctx, fam)
    return "\n" + i18n.t("core.contexte_lourd_suite", ctx // 1000, _usd(first), _usd(turn),
                          _usd(first + 19 * turn))


def _usd(x: float) -> str:
    return f"{x:.2f}".replace(".", ",") + " $"


def cache_switch_warning(d: Path, prev: dict, model: str | None, now: float | None = None) -> str:
    """Warning (empty text otherwise) when a continuation asks for a different model than the previous
    task, finished within the cache lifetime, on a context ≥ CACHE_SWITCH_MIN: estimated cost."""
    sw = model_switch(d, prev, model)
    age = session_age(d, now)
    if not sw or age is None:
        return ""
    ctx = last_context(d)
    if age >= cache_ttl() or ctx < CACHE_SWITCH_MIN:
        return ""
    old_name, target, new = sw
    return (("\n" + i18n.t("core.cache_changement_de_modele_sur_un", old_name, target, ctx // 1000, int(age // 60),
                           _usd(cold_cost(ctx, new)), _usd(hot_cost(ctx, model_family(old_name))))))


def cost_guard(d: Path, prev: dict, model: str | None, now: float | None = None) -> str:
    """Refusal text (empty otherwise) for a follow_up asked by the Producer. Three rules, same estimate as the
    warnings above; not applied to dispatch's own relaunches (slip_flush, quota queue) nor to the desk:
    1. context > follow_cost_max (default 250k), even with a warm cache: every turn re-reads it;
    2. context ≥ follow_cost_guard (default 150k) that would lose the prompt cache (last call older than the cache
       lifetime, or another model);
    3. another model within the cache lifetime on a context ≥ follow_cost_switch (default 50k): the per-model
       cache of the previous one is lost. Each setting: 0 = rule off."""
    limit = int(_setting("follow_cost_guard", 150_000) or 0)
    sw_limit = int(_setting("follow_cost_switch", 50_000) or 0)
    max_ctx = int(_setting("follow_cost_max", 250_000) or 0)
    ctx = last_context(d)
    age, sw = session_age(d, now), model_switch(d, prev, model)
    lost = age is None or age >= cache_ttl()
    fam = sw[2] if sw else (model_family(model or run_model(d) or prev.get("model") or "") or "opus")
    if max_ctx > 0 and ctx > max_ctx:
        return i18n.t("core.garde_cout_refus_max", ctx // 1000, max_ctx // 1000,
                      _usd(cold_cost(ctx, fam) if lost or sw else hot_cost(ctx, fam)), _usd(hot_cost(ctx, fam)))
    reasons = []
    if lost:
        reasons.append(i18n.t("core.garde_cout_cache_expire", "?" if age is None else int(age // 60),
                              cache_ttl() // 60))
    if sw:
        reasons.append(i18n.t("core.garde_cout_changement_modele", sw[0], sw[1]))
    threshold, key = limit, "follow_cost_guard"
    if limit <= 0 or ctx < limit or not reasons:
        # Rule 3: model change with a warm cache, on a smaller context
        if not (sw and not lost and sw_limit > 0 and ctx >= sw_limit):
            return ""
        threshold, key = sw_limit, "follow_cost_switch"
    return i18n.t("core.garde_cout_refus", ctx // 1000, f" {i18n.t('srv.et')} ".join(reasons),
                  _usd(cold_cost(ctx, fam)), _usd(hot_cost(ctx, fam)), threshold // 1000, key)


BG_DONE = {"completed", "stopped", "failed", "killed", "cancelled", "error"}
# After a `result`, these events = a new turn has started (the `result` was not the last one)
NEW_TURN = ('"type":"assistant"', '"type":"user"', '"subtype":"init"')
# Report that announces a follow-up instead of delivering it: a first-person promise in the last paragraph only
# (frictions 2026-12-17). Impersonal states are not promises: "the hook will check", "still running", "encore en
# cours", "une fois les tests terminés" appear in finished reports (what remains, what others do). Not "in the
# background": reports often say "no background process".
CONTINUES = re.compile(
    r"\b(I['’]?ll|I will|I'm going to|I am going to|let me) (now )?(continue|resume|report|get back|come back|"
    r"check back|follow up|keep (you )?posted|wait|check)\b|\b(I'm|I am) (still )?waiting for\b|\bkeep you posted\b|"
    r"\b(je|j['’]) ?(continuerai|reprendrai|reviens|reviendrai|attends|poursuivrai|relancerai|vérifierai|"
    r"vais (continuer|reprendre|revenir|attendre|poursuivre|relancer|vérifier|surveiller))\b", re.I)


# Lines the worker brief puts at the end of every report (prompts/worker/*.md): not the end of the text itself
TRAILER = re.compile(r"\s*(Subagents|Sous-agents|(FILE|FICHIER)(\s+([A-H]|(board|planche)[\sA-H,/+-]*|before|after|avant|apr[eè]s))?|RESUME|REPRISE)\s*:", re.I)


def last_paragraph(text: str) -> str:
    """Last non-empty paragraph (blocks separated by a blank line), trailer lines (`Subagents:`, `FILE:`…) left
    out, its last 300 characters."""
    lines = (text or "").splitlines()
    while lines and (not lines[-1].strip() or TRAILER.match(lines[-1])):
        lines.pop()
    paras = [p.strip() for p in re.split(r"\n\s*\n", "\n".join(lines)) if p.strip()]
    return paras[-1][-300:] if paras else ""


def scan_stream(d: Path) -> dict:
    """Reads the whole stream-json stream: last `result`, number of `result`s, turn started after the last
    (`after`), background tasks running at the time of the last `result` (`bg`: id → description) and at the end of
    the stream (`bg_now`). Any other event after a `result` (`commands_changed`, `ui_…`, unknown) changes nothing."""
    info = {"result": None, "results": 0, "after": False, "bg": {}, "bg_now": {}}
    bg = {}
    try:
        f = (d / "out.json").open("rb")
    except OSError:
        return info
    with f:
        for raw in f:
            line = raw.decode("utf-8", errors="replace")
            key = line[:400].replace(" ", "")  # type at the head, except for `result` (at the end of the line)
            is_result = '"type":"result"' in line or '"type": "result"' in line
            if is_result or '"type":"system"' in key:
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(ev, dict):
                    continue
                if ev.get("type") == "result":
                    info.update(result=ev, after=False, bg=dict(bg))
                    info["results"] += 1
                    continue
                sub = ev.get("subtype")
                if sub == "background_tasks_changed":
                    bg = {t.get("task_id"): t.get("description", "") for t in ev.get("tasks") or []}
                elif sub == "task_started" and ev.get("is_backgrounded"):
                    bg[ev.get("task_id")] = ev.get("description", "")
                elif sub in ("task_notification", "task_updated"):
                    status = ev.get("status") or (ev.get("patch") or {}).get("status")
                    if status in BG_DONE:
                        bg.pop(ev.get("task_id"), None)
                elif sub == "init" and info["result"] is not None:
                    info["after"] = True
            elif info["result"] is not None and any(k in key for k in NEW_TURN):
                info["after"] = True
    info["bg_now"] = bg
    return info


def interruption_cause(info: dict) -> str:
    """Reason why the last `result` is not a real end of task; "" if it is one."""
    out = info.get("result")
    if out is None:
        return ""
    if info.get("after"):
        return i18n.t("core.coupee_en_plein_travail_un_nouveau")
    if info.get("bg"):
        names = ", ".join(i18n.t("core.entre_guillemets", v) if v else k for k, v in list(info["bg"].items())[:3])
        return i18n.t("core.tour_termine_avec_tache_s_de", len(info['bg']), names)
    text = (out.get("result") or "").strip()
    if out.get("num_turns") == 0:
        return i18n.t("core.reprise_sans_aucun_tour_0_tour")
    if not text:
        return i18n.t("core.compte_rendu_vide")
    tail = last_paragraph(text)
    if not question_of(text) and (m := CONTINUES.search(tail)):
        return i18n.t("core.le_compte_rendu_annonce_une_suite", tail[max(0, m.start() - 60):m.end() + 40].strip())
    return ""


def interruption_of(d: Path) -> str:
    """interruption_cause of the stream, cached in verdict.json (key: size + mtime of out.json)."""
    out = d / "out.json"
    try:
        st = out.stat()
    except OSError:
        return ""
    stamp = [st.st_size, st.st_mtime_ns]
    vf = d / "verdict.json"
    try:
        v = json.loads(vf.read_text(encoding="utf-8"))
        if v.get("stamp") == stamp:
            return v.get("cause", "")
    except (OSError, ValueError):
        pass
    cause = interruption_cause(scan_stream(d))
    try:
        vf.write_text(json.dumps({"stamp": stamp, "cause": cause}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return cause


def quota_of(event: dict) -> dict | None:
    """Quota of the Claude account from a rate_limit_event event of the stream-json stream."""
    w = (event.get("rate_limit_info") or {}).get("unifiedWindows") or {}
    res = {k: {"used": w[k].get("utilization"), "resets": w[k].get("resetsAt")}
           for k in ("five_hour", "seven_day") if isinstance(w.get(k), dict)}
    return res or None


def _proc_stat(pid) -> tuple[str, str] | None:
    """(state letter, identity "<boot id>:<start tick>") of a process; None if unknown (no such process, no /proc)."""
    try:
        rest = Path(f"/proc/{int(pid)}/stat").read_text(errors="replace").rpartition(")")[2].split()
        return rest[0], Path("/proc/sys/kernel/random/boot_id").read_text().strip() + ":" + rest[19]
    except (OSError, ValueError, IndexError):
        return None


def launcher_id(pid) -> dict:
    """{"pid", "pid_start"} for meta.json: a number alone may belong to another process later (reboot, reuse)."""
    st = _proc_stat(pid) if pid else None
    return {"pid": pid or None, **({"pid_start": st[1]} if st else {})}


def _alive(pid, start: str | None = None) -> bool:
    """The process runs: not a zombie (a killed launcher whose parent has not reaped it still answers to kill 0) and,
    when its identity was recorded (`pid_start`), still the same process."""
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except PermissionError:
        pass
    except (ProcessLookupError, ValueError, OverflowError):
        return False
    st = _proc_stat(pid)
    return not st or (st[0] not in "ZX" and (not start or st[1] == start))


def _launcher_alive(meta: dict) -> bool | None:
    """The task's launcher (WRAPPER) runs; None = unknown (no pid recorded, no answer from systemd)."""
    if meta.get("pid"):
        return _alive(meta["pid"], meta.get("pid_start"))
    if not meta.get("unit"):
        return None
    try:
        r = subprocess.run(["systemctl", "--user", "show", "-p", "ActiveState", "--value", meta["unit"]],
                           capture_output=True, text=True, timeout=10, env=user_bus_env())
    except (OSError, subprocess.TimeoutExpired):
        return None
    st = r.stdout.strip()
    return None if r.returncode or not st else st not in ("inactive", "failed")


LOST_GRACE = 60  # s between a launcher first seen dead and the failure (a stop in progress writes `exit` itself)


def _on_host(meta: dict) -> bool:
    """The worker runs on the host itself: nothing of it can go on elsewhere."""
    machine = load_config()["machines"].get(meta.get("machine") or "") or {}
    return bool(meta.get("unit") or meta.get("local_fallback") or machine.get("transport") == "local")


def launcher_lost(d: Path, meta: dict) -> bool:
    """Task without a final `result` whose launcher is dead (host or service restarted): nothing will ever write
    `exit`. Failed after LOST_GRACE s without a sign of life (docs/tasks.md#lost-launcher). True if closed. No SSH
    here (state_of is polled): a worker left on a PC is said by `leftover`, never stopped."""
    gone = d / "launcher_gone"  # its mtime = first seen dead; not in meta.json, which other processes rewrite
    try:
        if _launcher_alive(meta) is not False:
            gone.unlink(missing_ok=True)
            return False
        if not gone.exists():
            gone.touch()
            return False
        out = d / "out.json"
        if time.time() - max(gone.stat().st_mtime, out.stat().st_mtime if out.exists() else 0) < LOST_GRACE:
            return False
        fresh, on_host = read_meta(d), _on_host(meta)
        if (d / "exit").exists():
            return True
        if fresh.get("cancelled") or fresh.get("pid") != meta.get("pid"):
            return False
        stop_worker(fresh)  # what is left of its group on the host (feed, ssh)
        fresh["launcher_lost"] = {"at": round(time.time())}
        write_meta(d, fresh)
        if not on_host:
            (d / "leftover").touch()  # the resume asks the worker to stop the processes of its session first
        if (d / "inbox.jsonl").exists():
            (d / "inbox.closed").touch()
        with (d / "exit").open("x") as f:  # last: wait-any.sh and slip_pass act as soon as it is there
            f.write("255")
    except FileExistsError:
        return True
    except (OSError, ValueError):  # file being written, read-only folder: next reading
        return False
    return True


def settle(d: Path, meta: dict) -> bool:
    """Task without `exit` whose out.json already carries the final `result`: close it. Wrapper safety net
    (tasks launched before it, wrapper killed): acts GRACE + 5 s after the result. The SSH connection
    still open = processes left on the PC (test server…) → leftover, without killing them."""
    out = read_output(d)
    if out is None:
        return launcher_lost(d, meta)
    if (d / "inbox.jsonl").exists() and _alive(meta.get("pid"), meta.get("pid_start")):
        return False  # box mode: claude waits for its input; the living wrapper closes (injected messages read)
    info = scan_stream(d)
    if info["after"]:  # a new turn has started: the `result` was intermediate
        return launcher_lost(d, meta)
    if (info["bg"] or info["bg_now"]) and time.time() - (d / "out.json").stat().st_mtime < BG_WAIT:
        return False  # claude -p resumes by itself when its background tasks finish
    if not meta.get("result_seen") or meta["result_seen"] < (d / "out.json").stat().st_mtime - 1:
        meta["result_seen"] = (d / "out.json").stat().st_mtime  # ≈ time of the result (last line)
        write_meta(d, meta)
    if time.time() - meta["result_seen"] < GRACE + 5:
        return False
    if stop_worker(meta) and not meta.get("unit"):  # wrapper + ssh: closes the connection
        (d / "leftover").touch()  # local unit: its processes are stopped with it
        time.sleep(0.3)
    if not (d / "exit").exists():
        (d / "exit").write_text("1" if out.get("is_error") else "0")
    return True


def state_of(d: Path) -> str:
    """running | done | needs_input | interrupted | failed | cancelled.
    Blocked task (ATTENTE:): stays `running` here; blocked_of says it separately (displayed `blocked`).
    interrupted = apparent end that is not one (interruption_of): never `done`."""
    meta = read_meta(d)
    if meta.get("cancelled"):
        return "cancelled"
    if meta.get("queued") and not (d / "exit").exists():
        return "queued"  # quota queue (docs/quota.md): not launched yet
    if not (d / "exit").exists() and not settle(d, meta):
        return "running"
    out = read_output(d)
    code = (d / "exit").read_text().strip()
    if code != "0" or out is None or out.get("is_error"):
        return "failed"
    if interruption_of(d):
        return "interrupted"
    if question_of(out.get("result")):
        return "needs_input"
    return "done"


QUESTION_LINE = re.compile(r"^[ \t>*•-]*\**" + i18n.alt("question", word=True) + r"\**[ \t]*:\**[ \t]*(.*)$")
FILE_START = re.compile(r"^[ \t>*•-]*\**" + i18n.alt("file", word=True))  # FICHIER (any case) / FILE line: ends a question
OPTION_LINE = re.compile(r"^\s*(?:[-*•]\s+)?\**([A-H]|[1-9])\**\s?[):]\**\s+\S")  # same as OPT_LINE of app.js
FENCE = re.compile(r"^[ \t]*(```|~~~)")


def question_of(text) -> str:
    """Text of the last line starting with QUESTION: (outside a code block), followed by the
    lines of its paragraph (options A / B…; "FILE A:" lines written between the options are skipped). A mention "`QUESTION:`" in a sentence does not
    count. Empty if there is no question."""
    found, fence = None, False
    lines = (text or "").splitlines()
    for i, line in enumerate(lines):
        if FENCE.match(line):
            fence = not fence
        elif not fence and (m := QUESTION_LINE.match(line)):
            found = (i, m.group(1))
    if not found:
        return ""
    i, first = found
    parts, tagged = [first.strip()], False
    for line in lines[i + 1:]:
        if filepaths.TAGGED.match(line):
            tagged = True
            continue
        if not line.strip() or FENCE.match(line) or FILE_START.match(line) or (tagged and not OPTION_LINE.match(line)):
            break
        parts.append(line.rstrip())
    return "\n".join(p for p in parts if p).strip() or i18n.t("ui.question_sans_texte_voir_le_compte")


RESULT_MAX = 4000  # characters of a report returned by task_result without full=True


def question_start(text) -> int:
    """Offset of the last QUESTION: line (outside a code block) in text, -1 if none (same rule as question_of)."""
    found, fence, pos = -1, False, 0
    for line in (text or "").splitlines(keepends=True):
        if FENCE.match(line):
            fence = not fence
        elif not fence and QUESTION_LINE.match(line.rstrip("\r\n")):
            found = pos
        pos += len(line)
    return found


def cut_report(text: str, limit: int = RESULT_MAX) -> str:
    """Report shortened for task_result: the end that starts at the QUESTION: line (question, options A / B…, FILE:
    lines after it) is always kept whole; the cut falls in the body before it (frictions 2026-12-08: options read
    truncated, wrong label relayed). An end longer than limit: the QUESTION: line and its options only."""
    if len(text) <= limit:
        return text
    note = i18n.t("core.tronque_full_true_pour_tout_lire")
    q = question_start(text)
    if q < 0:
        return text[:limit] + "\n" + note
    tail = text[q:]
    if len(tail) > limit:
        tail = text[q:].splitlines()[0] + "\n" + "\n".join(question_of(text).splitlines()[1:])
    head = text[:max(0, min(q, limit - len(tail)))].rstrip()
    return (head + "\n" if head else "") + note + "\n\n" + tail.strip()


# ---------- blocked task: the worker waits for an action from the Director (docs/tasks.md#blocked-tasks) ----------

# ATTENTE: / WAIT:, REPRISE: / RESUME: in either language, whatever `lang` (i18n.MARKERS)
BLOCK_LINE = re.compile(r"^[ \t>*•-]*\**" + i18n.alt("wait", word=True) + r"\**[ \t]*:\**[ \t]*(.*)$")
RESUME_LINE = re.compile(r"^[ \t>*•-]*\**" + i18n.alt("resume", word=True) + r"\**[ \t]*:")
_BLOCK_BYTES = tuple(w.encode() for n in ("wait", "resume") for w in i18n.words(n))  # quick filter of out.json lines
DONE_TAG = i18n.marker("done", lg="fr")  # injected message "C'est fait" of the desk (any form: i18n.contains("done", …))
BLOCK_ACTION_MAX = 200


def _block_marks(text: str, cur: dict | None, now: float) -> dict | None:
    """Applies the ATTENTE: / REPRISE: lines of a worker text (outside code blocks) to the current state.
    Same action repeated (the worker says it again while waiting): start time kept."""
    fence = False
    for line in (text or "").splitlines():
        if FENCE.match(line):
            fence = not fence
        elif not fence and (m := BLOCK_LINE.match(line)):
            action = re.sub(r"[`*]+", "", m.group(1)).strip()[:BLOCK_ACTION_MAX] or i18n.t("core.action_du_director_voir_la_tache")
            cur = cur if cur and cur.get("action") == action else {"action": action, "since": now}
        elif not fence and RESUME_LINE.match(line):
            cur = None
    return cur


def _scan_block(d: Path) -> dict | None:
    """Last ATTENTE: not followed by a REPRISE: or a `result`, in the worker's text messages (out.json).
    Incremental read, state cached in blocked.json (shared by dispatch, maestro-web and maestro-events:
    the `since` time = first read of the line, to within the maestro-events interval)."""
    out, cache_f = d / "out.json", d / "blocked.json"
    try:
        f = out.open("rb")
    except OSError:
        return None
    with f:
        st = os.fstat(f.fileno())
        try:
            c = json.loads(cache_f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            c = {}
        if not isinstance(c, dict) or c.get("ino") != st.st_ino or not isinstance(c.get("pos"), int) or c["pos"] > st.st_size:
            c = {"ino": st.st_ino, "pos": 0, "cur": None}
        if c["pos"] == st.st_size:
            return c.get("cur")
        f.seek(c["pos"])
        data = f.read(st.st_size - c["pos"])
    end = data.rfind(b"\n") + 1  # only complete lines; the last one, being written, on the next call
    cur, now = c.get("cur"), time.time()
    for raw in data[:end].splitlines():
        if b'"type":"result"' in raw or b'"type": "result"' in raw:  # `type` sometimes at the end of the line
            try:
                if json.loads(raw).get("type") == "result":
                    cur = None
                    continue
            except (ValueError, AttributeError):
                pass
        if b'"assistant"' not in raw[:60] or not any(w in raw for w in _BLOCK_BYTES):
            continue
        try:
            ev = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(ev, dict) or ev.get("type") != "assistant":
            continue
        for part in (ev.get("message") or {}).get("content") or []:
            if isinstance(part, dict) and part.get("type") == "text":
                cur = _block_marks(part.get("text"), cur, now)
    if end:
        c.update(pos=c["pos"] + end, cur=cur)
        tmp = cache_f.with_name(f"blocked.json.{os.getpid()}")
        try:
            tmp.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
            tmp.replace(cache_f)
        except OSError:
            tmp.unlink(missing_ok=True)
    return cur


def blocked_of(d: Path, st: str | None = None) -> dict | None:
    """{"action", "since"} if the running task waits for an action from the Director (ATTENTE: line), otherwise None.
    Lifted by REPRISE:, the turn's `result`, the end of the task, or an injected message containing DONE_TAG
    (desk "C'est fait" button) written after the blocking started. `st`: state already known (avoids state_of)."""
    if (d / "exit").exists() or (st or "running") != "running":
        return None
    try:
        cur = _scan_block(d)
    except OSError:
        return None
    if not cur:
        return None
    for s in _jsonl(d / "slips.jsonl"):
        if i18n.contains("done", str(s.get("text", ""))) and (s.get("at") or 0) >= cur.get("since", 0):
            return None
    return cur


def blocked_text(b: dict, now: float | None = None) -> str:
    mins = max(0, round(((now or time.time()) - (b.get("since") or 0)) / 60))
    return i18n.t("core.attend_le_director_depuis_min", mins, b.get('action'))


# ---------- one launch at a time (docs/tasks.md#simultaneous-launches-and-cancellations) ----------
# The Producer's server, the desk and maestro-events are separate processes: a check made before the slow steps of a
# launch (SSH, copy of attachments) is out of date when the worker starts. launch() checks again under this lock.

class SessionBusy(ValueError):
    """The session is already used by a running task: nothing launched."""


class NotQueued(ValueError):
    """Task of the queue cancelled, or started by someone else, in the meantime: nothing launched."""


class _LaunchLock:
    """Lock (flock) from the last check to the write of meta.json, shared by every process; also held to change the
    `queued` block. Short: never around an SSH call. Not reentrant. Its file is never deleted."""

    def __enter__(self):
        folder = TASKS / "locks"  # under tasks/: the only folder the desk can write; no meta.json: not a task
        folder.mkdir(exist_ok=True)
        self.f = open(folder / "launch.lock", "a")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        self.f.close()  # releases the lock


def _in_queue(d: Path, meta: dict) -> bool:
    return isinstance(meta.get("queued"), dict) and not meta.get("cancelled") and not (d / "exit").exists()


def session_task(session: str | None, but: str | None = None) -> str | None:
    """Running task (other than `but`) that uses the session, the most recent first; None = free."""
    if not session:
        return None
    for d in sorted(TASKS.iterdir(), reverse=True):
        if d.name == but or not (d / "meta.json").exists() or (d / "exit").exists():
            continue
        try:
            meta = read_meta(d)
            if meta.get("session_id") == session and not meta.get("cancelled") and state_of(d) == "running":
                return d.name
        except (OSError, ValueError):  # one unreadable task never stops the queue
            continue
    return None


def session_last(session: str | None) -> str | None:
    """Last task started on the session (never one that stayed in the queue); None = unknown."""
    runs = []
    for d in TASKS.iterdir() if session else ():
        try:
            meta = read_meta(d)
        except (OSError, ValueError):
            continue
        if meta.get("session_id") == session and not meta.get("queued"):
            runs.append((meta.get("started") or "", d.name))
    return max(runs)[1] if runs else None


# ---------- launching ----------

GRACE = 8  # s left to the worker to finish after its `result`
BG_WAIT = 1800  # max s of waiting for a `result` left with background tasks (claude -p resumes by itself)
PENDING_WAIT = 180  # max s of waiting, after a `result`, for an injected message sent but not yet read by claude
NOISE_WAIT = 30  # max s of waiting, after a `result`, for a stream that keeps writing events that are not a turn
# Detached wrapper: writes `exit` even if this server restarts in the meantime. End = a `result` with no new turn
# after it (`assistant`, `user`, `system/init`: same rule as scan_stream) and no background task running, still
# true after GRACE s. Any other event after the `result` (`ui_status`, `commands_changed`, unknown) never cancels the
# end: it only restarts the grace period, NOISE_WAIT s at most. A `result` followed by another turn
# (background tasks, resume with pending notifications, injected message) closes nothing. Background tasks running:
# wait up to BG_WAIT s, then cut (`bg_timeout`). Local unit (UNIT_STOPS_ALL): no `leftover`,
# systemd stops the rest. `ended` prints "<line of the last result> <background tasks>", nothing if there is no
# `result` or if a turn followed it; its awk program is copied in wait-any.sh (tests check that they are identical).
# Two input modes (docs/tasks.md#injecting-a-message-into-a-running-task):
# - `inbox.jsonl` present (tasks, since 2026-12-09): claude reads in `--input-format stream-json` the lines of
#   the mailbox, sent as they come by `feed` (1st line = prompt; following = injected messages,
#   appended by slip() under the `inbox.lock` lock). claude only stops at the end of its input: at the detected
#   end, if every line was read (`"isReplay":true` in out.json, --replay-user-messages), the wrapper sets
#   `inbox.closed` under the lock → `feed` stops → claude exits; otherwise it waits for the next turn (PENDING_WAIT
#   at most). Read times: one `date +%s` line per line read in `inbox.read`. `inbox.closed` is
#   always set before `exit`: a message injected after goes to `after.jsonl` (relaunched as a follow_up).
# - otherwise (meetings, new ticket, earlier tasks): prompt.txt on standard input, as before.
WRAPPER = r"""
S=; [ -f "$T/inbox.jsonl" ] && S=1
ended() {
  grep -q '"type":"result"' "$T/out.json" 2>/dev/null || return 0
  LC_ALL=C awk '
  function id(s) { return match(s, /"task_id":"[^"]*"/) ? substr(s, RSTART + 11, RLENGTH - 12) : "" }
  /"type":"result"/ && /"duration_api_ms"/ { end = NR; next }
  { head = substr($0, 1, 400); type = match(head, /"type":"[a-z_]*"/) ? substr(head, RSTART + 8, RLENGTH - 9) : "" }
  type == "assistant" || type == "user" { end = 0; next }
  type != "system" { next }
  head ~ /"subtype":"init"/ { end = 0; next }
  head ~ /"subtype":"background_tasks_changed"/ {
    for (k in bg) delete bg[k]
    for (s = $0; (k = id(s)) != ""; s = substr(s, RSTART + RLENGTH)) bg[k] = 1
    next
  }
  head ~ /"subtype":"task_started"/ && /"is_backgrounded":true/ { bg[id($0)] = 1; next }
  head ~ /"subtype":"task_(notification|updated)"/ && /"status":"(completed|stopped|failed|killed|cancelled|error)"/ { delete bg[id($0)] }
  END { n = 0; for (k in bg) n++; if (end) print end, n }' "$T/out.json"
}
sent() { wc -l < "$T/inbox.jsonl"; }
reads() { r=$(grep -c '"isReplay":true' "$T/out.json" 2>/dev/null); echo "${r:-0}"; }
feed() {
  n=0
  while [ ! -e "$T/inbox.closed" ]; do
    t=$(sent)
    if [ "$t" -gt "$n" ]; then sed -n "$((n + 1)),${t}p" "$T/inbox.jsonl" || exit 0; n=$t; fi
    sleep 1
  done
}
rn=0
track() {
  [ -n "$S" ] || return 0
  r=$(reads)
  while [ "$rn" -lt "$r" ]; do date +%s >> "$T/inbox.read"; rn=$((rn + 1)); done
}
close_in() { ( flock -w 20 9 || exit 1; [ "$(sent)" -le "$(reads)" ] || exit 1; : > "$T/inbox.closed" ) 9>> "$T/inbox.lock"; }
closed() { [ -z "$S" ] || ( flock -w 20 9; : > "$T/inbox.closed" ) 9>> "$T/inbox.lock"; }
cut() {
  track; closed
  [ -n "$UNIT_STOPS_ALL" ] || : > "$T/leftover"
  kill $p 2>/dev/null
  wait $p
  if grep '"type":"result"' "$T/out.json" | tail -n 1 | grep -q '"is_error":true'; then echo 1; else echo 0; fi > "$T/exit"
  exit 0
}
if [ -n "$S" ]; then
  feed | "$@" > "$T/out.json" 2> "$T/err.log" &
else
  "$@" < "$T/prompt.txt" > "$T/out.json" 2> "$T/err.log" &
fi
p=$!
bgw=0
pw=0
nw=0
prev=
while kill -0 $p 2>/dev/null; do
  track
  e=$(ended)
  [ "$e" = "$prev" ] || nw=0
  prev=$e
  case $e in
  '') ;;
  *' 0')
    size=$(wc -c < "$T/out.json")
    i=0
    while [ $i -lt "$GRACE" ] && kill -0 $p 2>/dev/null; do sleep 1; i=$((i + 1)); done
    nw=$((nw + GRACE))
    if kill -0 $p 2>/dev/null && { [ "$(wc -c < "$T/out.json")" = "$size" ] || [ $nw -ge "$NOISE_WAIT" ]; } &&
      [ "$(ended)" = "$e" ]; then
      [ -n "$S" ] || cut
      track
      if close_in || [ $pw -ge "$PENDING_WAIT" ]; then
        closed
        i=0
        while [ $i -lt $((GRACE + 5)) ] && kill -0 $p 2>/dev/null; do sleep 1; i=$((i + 1)); done
        # a turn or a background task started in the meantime: let it finish
        kill -0 $p 2>/dev/null && [ "$(ended)" = "$e" ] && cut
      else
        pw=$((pw + GRACE))
      fi
    fi
    continue ;;
  *)
    bgw=$((bgw + 2))
    if [ $bgw -ge "$BG_WAIT" ]; then : > "$T/bg_timeout"; cut; fi ;;
  esac
  pw=0
  sleep 2
done
# before `wait`, which waits for the whole pipeline: `feed` only stops on inbox.closed
track; closed
wait $p
c=$?
# 255 = ssh itself, before the final result (docs/tasks.md#connection-lost). Once started, the worker may go on alone
# on the PC; nothing received: only if ssh says that it could not connect (not a refused key)
if [ $c = 255 ] && [ -z "$UNIT_STOPS_ALL" ]; then
  case $(ended) in
  *' 0') ;;
  *)
    if [ -s "$T/out.json" ]; then : > "$T/leftover"; : > "$T/ssh_lost"
    elif grep -qiE 'timed out|not responding|no route|unreachable|connection (refused|reset|closed)|could not resolve|broken pipe' "$T/err.log"; then
      : > "$T/ssh_lost"
    fi ;;
  esac
fi
echo $c > "$T/exit"
"""

# ---------- local tasks (the host itself) ----------

LOCAL_PATH = f"{Path.home()}/.local/bin:/usr/local/bin:/usr/bin:/bin"


# The wrapper outlives its parent: with an inherited pipe (maestro-events reads the output of the process that
# launches), the parent's parent would wait for the end of the task.
NO_STDIO = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}


def user_bus_env() -> dict:
    """Environment to reach the systemd --user manager (absent from system services)."""
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return {**os.environ, "XDG_RUNTIME_DIR": run,
            "DBUS_SESSION_BUS_ADDRESS": os.environ.get("DBUS_SESSION_BUS_ADDRESS") or f"unix:path={run}/bus"}


def clean_env(extra: dict) -> dict:
    """Environment of a local claude launched without systemd: without the variables of the parent
    Claude Code session (CLAUDECODE…: claude refuses to start inside another session)."""
    return {**{k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}, "PATH": LOCAL_PATH, **extra}


def wrapper_env(d: Path) -> dict:
    """Variables the WRAPPER reads: every launch passes them all from here. The script has no default of its own, the
    constants above are the only source (read at each call)."""
    return {"T": str(d), "GRACE": str(GRACE), "BG_WAIT": str(BG_WAIT), "PENDING_WAIT": str(PENDING_WAIT),
            "NOISE_WAIT": str(NOISE_WAIT)}


def launch_local(d: Path, task_id: str, cmd: list[str], cwd: str, wenv: dict | None = None) -> dict:
    """Wrapper in a transient systemd --user unit: outlives dispatch and the desk, escapes
    the caps of maestro.service (2 cores, 2 GB) and the read-only mode of maestro-web; stop =
    the whole control group. Fallback without a --user manager (lingering absent): detached sh."""
    unit = f"maestro-task-{task_id}.service"
    env = {**wrapper_env(d), "PATH": LOCAL_PATH, "UNIT_STOPS_ALL": "1",
           **(WORKER_ENV if wenv is None else wenv)}
    run = ["systemd-run", "--user", "--quiet", "--collect", "--expand-environment=no", f"--unit={unit}",
           i18n.t("core.description_maestro_tache", task_id), f"--working-directory={cwd}",
           "-p", "Nice=10", "-p", "TimeoutStopSec=15", *(f"--setenv={k}={v}" for k, v in env.items()),
           "sh", "-c", WRAPPER, "sh", *cmd]
    try:
        r = subprocess.run(run, capture_output=True, text=True, timeout=30, env=user_bus_env())
        reason = r.stderr.strip()[-300:] or f"code {r.returncode}"
    except (OSError, subprocess.TimeoutExpired) as e:
        r, reason = None, str(e)[:300]
    if r is not None and r.returncode == 0:
        q = subprocess.run(["systemctl", "--user", "show", "-p", "MainPID", "--value", unit],
                           capture_output=True, text=True, timeout=10, env=user_bus_env())
        return {**launcher_id(int(q.stdout.strip() or 0)), "unit": unit}
    env.pop("UNIT_STOPS_ALL")
    proc = subprocess.Popen(["sh", "-c", WRAPPER, "sh", *cmd], cwd=cwd, start_new_session=True,
                            env=clean_env(env), **NO_STDIO)
    return {**launcher_id(proc.pid), "local_fallback": reason}


def stop_worker(meta: dict) -> bool:
    """Stops a task's worker (systemd --user unit, otherwise the wrapper's group).
    True if something was still running."""
    if meta.get("unit"):
        env, unit = user_bus_env(), meta["unit"]
        try:
            if subprocess.run(["systemctl", "--user", "is-active", "--quiet", unit], env=env, timeout=10).returncode:
                return False
            subprocess.run(["systemctl", "--user", "stop", unit], env=env, capture_output=True, timeout=30)
            return True
        except (OSError, subprocess.TimeoutExpired):
            return False
    if not meta.get("pid"):  # killpg(0) would target our own group
        return False
    st = _proc_stat(meta["pid"])
    if st and meta.get("pid_start") and st[1] != meta["pid_start"]:  # number reused: someone else's process
        return False
    try:
        os.killpg(meta["pid"], signal.SIGTERM)
        return True
    except (ProcessLookupError, PermissionError):
        return False


# ---------- stop on the remote machine (cancel_task, meeting_stop) ----------
# Incident of 2026-12-08 (1208-131759-298b): killing the host's ssh kills nothing on a Windows
# PC. OpenSSH for Windows (9.5p2) closes its session (sshd -R / -z) but lets `cmd.exe /c …` live
# and everything it launched (claude.exe included): the worker keeps modifying the repo. Checked on
# Windows. Stop through a second connection: processes whose command line carries a mark
# (MAESTRO_TASK=<id> set by the command, or claude's session id) and all their descendants, killed
# then searched again (up to 3 passes); what remains is reported.
TASK_MARK = "MAESTRO_TASK"
STOP_TIMEOUT = 60  # s for the whole stop connection
MARK_OK = re.compile(r"[\w-]{8,100}")  # task or session id: no space or quote, long enough

# Windows: encoded PowerShell (so the marks do not appear in clear in its own command line;
# it and its ancestors are excluded anyway). Descendants by ParentProcessId, child
# created after its parent (reused PID excluded). Output: MSTOP found=<n> left=<n> names=<…> leftnames=<…>.
STOP_PS = r"""$ProgressPreference='SilentlyContinue';[Console]::OutputEncoding=[Text.Encoding]::UTF8
$marks=@(%MARKS%);$me=@{};$found=@{};$left=@{}
function Snap{@(Get-CimInstance Win32_Process|Select-Object ProcessId,ParentProcessId,Name,CreationDate,CommandLine)}
function Tree($all){$kids=@{};foreach($p in $all){$k=[int]$p.ParentProcessId;if(-not $kids.ContainsKey($k)){$kids[$k]=@()};$kids[$k]+=$p}
$set=@{};$q=New-Object Collections.Queue
foreach($p in $all){$c=[string]$p.CommandLine;$i=[int]$p.ProcessId;if($me.ContainsKey($i)){continue}
foreach($m in $marks){if($c.Contains($m)){$set[$i]=$p;$q.Enqueue($p);break}}}
while($q.Count){$p=$q.Dequeue();foreach($c in @($kids[[int]$p.ProcessId])){if(-not $c){continue};$i=[int]$c.ProcessId
if($set.ContainsKey($i) -or $me.ContainsKey($i) -or $i -eq [int]$p.ProcessId){continue}
if($c.CreationDate -lt $p.CreationDate){continue};$set[$i]=$c;$q.Enqueue($c)}};$set}
$all=Snap;$by=@{};foreach($p in $all){$by[[int]$p.ProcessId]=$p};$x=[int]$PID
while($by.ContainsKey($x) -and -not $me.ContainsKey($x)){$me[$x]=1;$x=[int]$by[$x].ParentProcessId}
for($r=0;$r -le 3;$r++){if($r){$all=Snap};$set=Tree $all
if($set.Count -eq 0){break};if($r -eq 3){$left=$set;break}
foreach($p in $set.Values){$found[[int]$p.ProcessId]=$p.Name;Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue}
Start-Sleep -Milliseconds 1500}
$n=@($found.Values|Sort-Object -Unique) -join ',';$l=@($left.Values|ForEach-Object{$_.Name}|Sort-Object -Unique) -join ','
"MSTOP found=$($found.Count) left=$($left.Count) names=$n leftnames=$l"
"""

# Linux / macOS: script read by `sh -s` on its standard input (the marks are in no command
# line: awk reads them from the environment). TERM on the 1st pass, KILL afterwards.
STOP_SH = r"""MARKS='%MARKS%'; export MARKS
tree() { ps -eo pid=,ppid=,comm=,args= | awk -v self="$$" '
  BEGIN { n = split(ENVIRON["MARKS"], m, "\n") }
  { pid[NR] = $1; pp[NR] = $2; nm[NR] = $3
    for (i = 1; i <= n; i++) if (m[i] != "" && $1 != self && index($0, m[i])) in_[$1] = 1 }
  END { do { ch = 0
             for (j = 1; j <= NR; j++) if (!(pid[j] in in_) && (pp[j] in in_) && pid[j] != self) { in_[pid[j]] = 1; ch = 1 }
        } while (ch)
        for (j = 1; j <= NR; j++) if (pid[j] in in_) print pid[j], nm[j] }'; }
found=""; left=""; r=0
while [ $r -le 3 ]; do
  set=$(tree); [ -n "$set" ] || break
  if [ $r -eq 3 ]; then left=$set; break; fi
  found="$found
$set"
  sig=TERM; [ $r -gt 0 ] && sig=KILL
  kill -$sig $(printf '%s\n' "$set" | awk '{print $1}') 2>/dev/null
  sleep 1.5; r=$((r + 1))
done
cnt() { printf '%s\n' "$1" | awk 'NF { print $1 }' | sort -u | wc -l | tr -d ' '; }
names() { printf '%s\n' "$1" | awk 'NF { print $2 }' | sort -u | paste -sd, -; }
echo "MSTOP found=$(cnt "$found") left=$(cnt "$left") names=$(names "$found") leftnames=$(names "$left")"
"""


def stop_marks(task_id: str, session_id: str | None) -> list[str]:
    """Marks of a task: MAESTRO_TASK=<id> (command line of the remote shell) and the session id
    (command line of claude: tasks launched before the mark, kill_tree launcher)."""
    for v in (task_id, session_id or "x" * 8):
        if not MARK_OK.fullmatch(v or ""):
            raise ValueError(i18n.t("core.marque_d_arret_invalide", repr(v)))
    return [f"{TASK_MARK}={task_id}"] + ([session_id] if session_id else [])


def stop_command(machine: dict, marks: list[str]) -> tuple[str, str | None]:
    """(remote command, standard input) of the stop script, depending on the machine's shell."""
    if machine.get("shell", "posix") in ("cmd", "powershell"):
        ps = STOP_PS.replace("%MARKS%", ",".join("'" + m + "'" for m in marks))
        return ("powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand "
                + base64.b64encode(ps.encode("utf-16-le")).decode(), None)
    return "sh -s", STOP_SH.replace("%MARKS%", "\n".join(marks))


def parse_stop(text: str) -> dict | None:
    m = re.search(r"^MSTOP found=(\d+) left=(\d+) names=(.*?) leftnames=(.*?)\s*$", text or "", re.M)
    if not m:
        return None
    split = lambda s: [x for x in s.split(",") if x]
    return {"found": int(m.group(1)), "left": int(m.group(2)), "names": split(m.group(3)),
            "left_names": split(m.group(4))}


def remote_stop(machine: dict, marks: list[str]) -> dict:
    """Stops the marked processes and their descendants on the remote machine, then verifies.
    {"found", "left", "names", "left_names"}; {"error": …} if the stop could be neither done nor verified."""
    remote, stdin = stop_command(machine, marks)
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", machine["host"], remote],
                           input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=STOP_TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"error": i18n.t("core.pas_de_reponse_en_s", STOP_TIMEOUT)}
    except OSError as e:
        return {"error": str(e)[:300]}
    res = parse_stop(r.stdout)
    if res is None:
        err = [l for l in r.stderr.splitlines() if l.strip() and not l.startswith(("#< CLIXML", "<Objs"))]
        return {"error": (err or [f"ssh : code {r.returncode}"])[-1][:300]}
    return res


def stop_remote(d: Path, meta: dict) -> tuple[bool, str]:
    """After stop_worker: stops the worker on its machine and verifies it → (verified, text); result in
    meta["remote_stop"] (to be written by the caller). Not verified or processes remaining → `leftover` file
    (the resume will ask the worker to stop the processes of its session first)."""
    name = meta.get("machine") or ""
    machine = load_config()["machines"].get(name)
    if _on_host(meta):
        return True, ""  # host: the systemd unit (or the wrapper's group) takes everything with it
    if not machine:
        res = {"error": i18n.t("core.machine_absente_du_registre", name)}
    else:
        try:
            res = remote_stop(machine, stop_marks(meta["task_id"], meta.get("session_id")))
        except ValueError as e:
            res = {"error": str(e)}
    meta["remote_stop"] = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), **res}
    if res.get("error"):
        (d / "leftover").touch()
        return False, (i18n.t("core.arret_non_verifie_sur_la_connexion", name, res['error']))
    if res["left"]:
        (d / "leftover").touch()
        return False, (i18n.t("core.processus_tournent_encore_sur_malgre_l", res['left'], name, ', '.join(res['left_names'])))
    if res["found"]:
        return True, (i18n.t("core.processus_arretes_sur_verifie_plus_rien", res['found'], name, ', '.join(res['names'])))
    return True, i18n.t("core.verifie_sur_plus_aucun_processus_de", name)


# Process tree of a Windows task (machine "kill_tree": true): a PowerShell launcher places itself
# in a KILL_ON_JOB_CLOSE Job Object then launches claude (inherited handles: stdin = prompt, stdout =
# stream); when the launcher ends (end of claude, or SSH session cut), Windows kills everything that the
# task launched, and nothing else. Not verified on a PC (docs/tasks.md).
JOB_CS = (
    "using System;using System.Runtime.InteropServices;public static class MJob{"
    "[StructLayout(LayoutKind.Sequential)]struct B{public long a,b;public uint f;public UIntPtr c,d;public uint e;"
    "public UIntPtr g;public uint h,i;}[StructLayout(LayoutKind.Sequential)]struct I{public ulong a,b,c,d,e,f;}"
    "[StructLayout(LayoutKind.Sequential)]struct E{public B b;public I i;public UIntPtr p,q,r,s;}"
    "[DllImport(\"kernel32.dll\")]static extern IntPtr CreateJobObject(IntPtr a,string n);"
    "[DllImport(\"kernel32.dll\")]static extern bool SetInformationJobObject(IntPtr j,int c,ref E i,uint l);"
    "[DllImport(\"kernel32.dll\")]static extern bool AssignProcessToJobObject(IntPtr j,IntPtr p);"
    "[DllImport(\"kernel32.dll\")]static extern IntPtr GetCurrentProcess();"
    "public static IntPtr Make(){IntPtr j=CreateJobObject(IntPtr.Zero,null);E x=new E();x.b.f=0x2000;"
    "if(!SetInformationJobObject(j,9,ref x,(uint)Marshal.SizeOf(x))||!AssignProcessToJobObject(j,GetCurrentProcess()))"
    "throw new Exception(\"job \"+Marshal.GetLastWin32Error());return j;}}"
)


def win_arg(a: str) -> str:
    """Argument for CommandLineToArgvW (MSVCRT rules)."""
    if a and not any(c in a for c in ' \t"'):
        return a
    out, bs = '"', 0
    for c in a:
        if c == "\\":
            bs += 1
            continue
        out += "\\" * (bs * 2 + 1 if c == '"' else bs) + c
        bs = 0
    return out + "\\" * (bs * 2) + '"'


def job_launcher(claude: str, path: str, args: list[str], env: dict) -> str:
    """Windows command: encoded PowerShell launcher (Job Object, see JOB_CS)."""
    ps_q = lambda s: "'" + s.replace("'", "''") + "'"
    line = " ".join(win_arg(a) for a in args)
    ps = (
        "$ErrorActionPreference='Stop';"
        + "".join(f"$env:{k}={ps_q(v)};" for k, v in env.items())
        + f"Set-Location -LiteralPath {ps_q(path)};Add-Type -TypeDefinition {ps_q(JOB_CS)};$j=[MJob]::Make();"
        f"$c=(Get-Command {ps_q(claude)} -CommandType Application | Select-Object -First 1).Source;"
        f"$a={ps_q(line)};if($c -match '\\.(cmd|bat)$'){{$a='/d /s /c \"\"'+$c+'\" '+$a+'\"';$c=$env:ComSpec}};"
        "$i=New-Object Diagnostics.ProcessStartInfo $c,$a;$i.UseShellExecute=$false;"
        "$p=[Diagnostics.Process]::Start($i);$p.WaitForExit();exit $p.ExitCode"
    )
    # Gzipped script behind a short bootstrap: -EncodedCommand is base64 of UTF-16 (x2.7) and cmd.exe stops at 8191
    # characters; JOB_CS and the JSON of --agents alone would come close (checked with Windows PowerShell 5.1)
    z = base64.b64encode(gzip.compress(ps.encode("utf-8"), mtime=0)).decode()
    boot = ("$z=New-Object IO.Compression.GZipStream((New-Object IO.MemoryStream(,[Convert]::FromBase64String("
            f"'{z}'))),[IO.Compression.CompressionMode]::Decompress);"
            "iex (New-Object IO.StreamReader($z,[Text.Encoding]::UTF8)).ReadToEnd()")
    return "powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand " + \
        base64.b64encode(boot.encode("utf-16-le")).decode()


def remote_command(machine: dict, path: str, args: list[str], env: dict | None = None) -> str:
    """Command line run by the remote login shell. The prompt goes through stdin.
    env = variables set for claude only (WORKER_ENV)."""
    claude = machine.get("claude", "claude")
    shell = machine.get("shell", "posix")
    env = env or {}
    if shell in ("cmd", "powershell") and machine.get("kill_tree"):
        return job_launcher(claude, path, args, env)
    if shell == "cmd":  # an argument with " (JSON of --agents): MSVCRT escaping, checked through cmd.exe
        q = lambda s: win_arg(s) if '"' in s else '"' + s + '"'
        sets = "".join(f'set "{k}={v}" && ' for k, v in env.items())
        return f"cd /d {q(path)} && {sets}{claude} " + " ".join(q(a) for a in args)
    if shell == "powershell":
        q = lambda s: "'" + s.replace("'", "''") + "'"
        # Windows PowerShell 5.1 hands a native program its " unescaped: MSVCRT escaping inside the quotes
        # (checked on 2026-12-18; PowerShell 7.3+ escapes by itself, not supported here)
        qa = lambda s: q(win_arg(s)[1:-1]) if '"' in s else q(s)
        sets = "".join(f"$env:{k}={q(v)}; " for k, v in env.items())
        return f"Set-Location {q(path)}; {sets}& {claude} " + " ".join(qa(a) for a in args)
    sets = "".join(f"{k}={shlex.quote(v)} " for k, v in env.items())
    return f"cd {shlex.quote(path)} && {sets}{claude} " + " ".join(shlex.quote(a) for a in args)


# Folder of Maestro's conversation: a local worker working there would write its transcript
# next to its own (the desk and `claude --continue` take the most recent).
MAESTRO_DIR = Path.home() / "maestro"


# ---------- machine reachable before launching ----------
# Incident of 2026-12-08: run_task accepted on a PC that had been off since 08:11 (metrics.json: offline), task
# "running" ~3 min then "Connection timed out". Check before any launch: reading of metrics.json
# fresh and online → nothing (no network); offline, stale or missing → TCP connection to the SSH port (3 s);
# no answer → immediate refusal. Local machine: never tested.
METRICS = HOME / "metrics.json"
METRICS_FRESH = 180  # s: beyond that, stale reading (maestro-metrics.timer reads every minute; cf. events.STALE)
REACH_TIMEOUT = 3.0  # s: TCP connection to the SSH port


def metrics_of(name: str) -> dict | None:
    try:
        return (json.loads(METRICS.read_text(encoding="utf-8")).get("machines") or {}).get(name)
    except (OSError, ValueError, AttributeError):
        return None


def ssh_target(host: str) -> tuple[str, int]:
    """Actual (name, port) of an SSH alias (`ssh -G`, local, no network); (host, 22) by default."""
    try:
        r = subprocess.run(["ssh", "-G", host], capture_output=True, text=True, timeout=5)
        opts = dict(l.split(None, 1) for l in r.stdout.splitlines() if " " in l)
        return opts.get("hostname", host).strip(), int(opts.get("port", 22))
    except (OSError, ValueError, subprocess.SubprocessError):
        return host, 22


def tcp_reachable(host: str, timeout: float = REACH_TIMEOUT) -> bool:
    import socket
    name, port = ssh_target(host)
    try:
        with socket.create_connection((name, port), timeout=timeout):
            return True
    except OSError:
        return False


def same_repo(cfg: dict, project: str) -> list[str]:
    """Other projects of the same repo on other machines: same last folder of the path (case-insensitive),
    or name "<project>-<suffix>" (alpha → alpha-office, alpha-gpu)."""
    p = cfg["projects"][project]
    base = re.split(r"[\\/]", p["path"].rstrip("\\/"))[-1].lower()
    out = []
    for name, q in cfg["projects"].items():
        if name == project or q["machine"] == p["machine"]:
            continue
        if re.split(r"[\\/]", q["path"].rstrip("\\/"))[-1].lower() == base or name.rsplit("-", 1)[0] == project:
            out.append(name)
    return out


def unreachable_error(cfg: dict, project: str, info: dict | None, why: str = "") -> ValueError:
    machine = cfg["projects"][project]["machine"]
    at = (info or {}).get("at")
    if at:
        t = time.localtime(at)
        day = "" if time.strftime("%Y%m%d", t) == time.strftime("%Y%m%d") else time.strftime((" " + i18n.t("core.le_d_m")), t)
        since = i18n.t("core.injoignable_depuis_dernier_releve", day, time.strftime('%H:%M', t))
    else:
        since = i18n.t("core.injoignable_aucun_releve")
    msg = i18n.t("core.rien_n_a_ete_lance", machine, since, f' — {why}' if why else '')
    others = []
    for name in same_repo(cfg, project):
        m = cfg["projects"][name]["machine"]
        i = metrics_of(m) or {}
        on = cfg["machines"].get(m, {}).get("transport") == "local" or (
            not i.get("offline") and time.time() - (i.get("at") or 0) <= METRICS_FRESH)
        others.append(i18n.t("core.sur", name, m, i18n.t("core.en_ligne") if on else i18n.t("core.hors_ligne_aussi")))
    if others:
        msg += (" " + i18n.t("core.meme_depot_enregistre_ailleurs") + " ") + ", ".join(others) + "."
    msg += (" " + i18n.t("core.ou_attendre_son_retour_promesse_avec", machine))
    return ValueError(msg)


def reach_check(cfg: dict, project: str) -> None:
    """Refuses (ValueError) if the project's machine does not answer. No network if its reading is fresh and online."""
    machine = cfg["projects"][project]["machine"]
    m = cfg["machines"].get(machine) or {}
    if m.get("transport") == "local":
        return
    info = metrics_of(machine)
    if info and not info.get("offline") and time.time() - (info.get("at") or 0) <= METRICS_FRESH:
        return
    if tcp_reachable(m.get("host") or machine):
        return
    raise unreachable_error(cfg, project, info)


# ---------- reservable memory before launching (docs/memory.md) ----------
GIB = 2 ** 30


def memory_state(cfg: dict, machine: str) -> dict:
    """Reservable memory (commit) of a machine against its two thresholds: {"state": "ok" | "low" | "unknown", "free",
    "warn", "model" (bytes; 0 = check off)}. Offline, stale or missing reading, or any error: "unknown", which never
    refuses anything."""
    try:
        m = cfg["machines"].get(machine) or {}
        lim = {k: float(m[key] if m.get(key) is not None else _setting(key, default, cfg)) * GIB
               for k, key, default in (("warn", "memory_warn_gb", 8), ("model", "memory_model_gb", 16))}
        info = metrics_of(machine) or {}
        if info.get("offline") or time.time() - (info.get("at") or 0) > METRICS_FRESH:
            return {"state": "unknown"}
        free = info["commit"]["total"] - info["commit"]["used"]
        return {"state": "low" if free < lim["warn"] else "ok", "free": free, **lim}
    except Exception:  # noqa: BLE001  (a measure that cannot be read never blocks)
        return {"state": "unknown"}


def _gb(n: float) -> str:
    return f"{n / GIB:.1f}"


def memory_check(cfg: dict, project: str, loads_model: bool) -> dict:
    """memory_state of the project's machine. Refuses (ValueError) only a task declared as loading an AI model, when
    less than memory_model_gb can still be reserved."""
    machine = cfg["projects"][project]["machine"]
    s = memory_state(cfg, machine)
    if loads_model and s["state"] != "unknown" and s["free"] < s["model"]:
        others = [f"{n} ({cfg['projects'][n]['machine']})" for n in same_repo(cfg, project)
                  if (o := memory_state(cfg, cfg["projects"][n]["machine"]))["state"] != "unknown"
                  and o["free"] >= o["model"]]
        raise ValueError(i18n.t("core.memoire_refus_modele", machine, _gb(s["free"]), _gb(s["model"]))
                         + (" " + i18n.t("core.memoire_ailleurs", ", ".join(others)) if others else ""))
    return s


def memory_note(meta: dict) -> str:
    """Line added to the answer of a launch: low memory, or a declared model that could not be checked."""
    mem = meta.get("memory") or {}
    if mem.get("state") == "low":
        vals = meta["machine"], _gb(mem["free"]), _gb(mem["warn"])
        return "\n" + (i18n.t("core.memoire_basse_modele", *vals) if meta.get("loads_model")
                       else i18n.t("core.memoire_basse", *vals))
    if mem.get("state") == "unknown":
        return "\n" + i18n.t("core.memoire_inconnue", meta["machine"])
    return ""


def secret_note(cfg: dict) -> str:
    """Line added to the answer of a launch: entries of `secret_paths` that protect nothing (docs/guards.md)."""
    bad = guard.ignored_paths(cfg)
    return "\n" + i18n.t("core.secret_paths_ignores", " ; ".join(bad[:5])) if bad else ""


def _open_loops():
    """dispatch/open_loops.py re-read on each call (like core.py: no Reconnect for a new version)."""
    spec = importlib.util.spec_from_file_location("open_loops_fresh", Path(__file__).resolve().parent / "open_loops.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def account_of(cfg: dict, machine: str) -> str | None:
    m = cfg["machines"].get(machine) or {}
    return m.get("account") or (producer_account(cfg) if m.get("transport") == "local" else None)


def freeze_check(cfg: dict, project: str) -> str:
    """Refuses (ValueError) if the Claude account of the project's machine is frozen in the registry
    (`freeze` item, docs/quota.md). Unreadable registry: returns a warning, launches."""
    machine = cfg["projects"][project]["machine"]
    account = account_of(cfg, machine)
    ol = _open_loops()
    items = ol.load_items()
    if items is None:
        return (i18n.t("core.registre_illisible_gels_de_compte_non", ol.PATH) + "\n")
    hits = [f for f in ol.freezes(items) if f["active"] and ol.account_matches(f["account"], account)]
    if not hits:
        return ""
    f = hits[0]
    it = next((i for i in items if i.get("id") == f["id"]), {})
    text = str(it.get("question") or "").strip()
    text = text if len(text) <= 240 else text[:240].rstrip() + "…"
    msg = (i18n.t("core.refuse_compte_gele_element_du_registre", account, f['id'], f['until'], machine, project))
    if text:
        msg += (" " + i18n.t("core.gel", text)) + ("" if text[-1] in ".!?…" else ".")
    others = []
    for name in same_repo(cfg, project):
        acc = account_of(cfg, cfg["projects"][name]["machine"])
        if not any(g["active"] and ol.account_matches(g["account"], acc) for g in ol.freezes(items)):
            others.append(i18n.t("core.compte", name, acc or '?'))
    if others:
        msg += (" " + i18n.t("core.meme_depot_sur_un_compte_non") + " ") + ", ".join(others) + "."
    win = f["until"].split()[1] if f["until"].startswith("reset ") else ""
    later = f"\"when\": \"reset '{account}' {win}\"" if win else i18n.t("core.un_when_adapte")
    msg += ((" " + i18n.t("core.ne_contourne_pas_le_gel_seul", f['id'], later)))
    raise ValueError(msg)


def _quota_guard():
    """dispatch/quota_guard.py re-read on each call (like open_loops.py)."""
    spec = importlib.util.spec_from_file_location("quota_guard_fresh", Path(__file__).resolve().parent / "quota_guard.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _quota_budget():
    """dispatch/quota_budget.py re-read on each call (like quota_guard.py)."""
    spec = importlib.util.spec_from_file_location("quota_budget_fresh", Path(__file__).resolve().parent / "quota_budget.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def running_specs(cfg: dict) -> dict:
    """{account: [(model, effort, project)]} of running tasks (committed load of the quota budget)."""
    res = {}
    for acc, ids in running_by_account(cfg).items():
        for tid in ids:
            try:
                meta = read_meta(TASKS / tid)
            except (OSError, ValueError):
                continue
            p = meta.get("project")
            res.setdefault(acc, []).append((meta.get("model") or cfg["projects"].get(p, {}).get("model"),
                                            meta.get("effort"), p))
    return res


def budget(account: str = "", model: str = "", effort: str = "", project: str = "") -> str:
    """Quota budget of each account (docs/quota-budget.md): points of its 5 h window it can still spend before the
    5 h reset and before the weekly reset, limiting factor (5 h or weekly), velocity and projection, weekly/5 h ratio.
    account = one account (fragment); project = its account; model / effort (/ project): estimated cost of such a
    task and whether it fits now. No token, no network."""
    cfg = load_config()
    producer = producer_account(cfg)
    qb = _quota_budget()
    if project and project not in cfg["projects"]:
        raise ValueError(i18n.t("core.projet_inconnu", project))
    buds = qb.budgets(cfg, producer, running=running_specs(cfg))
    if project:
        account = account_of(cfg, cfg["projects"][project]["machine"]) or account
    names = [a for a in buds if not account or account.lower() in a.lower()]
    if not names:
        return i18n.t("budget.aucun_compte")
    learnt = qb.learn(cfg, producer)
    model = check_model(model) or (cfg["projects"].get(project, {}).get("model") if project else None)
    effort = check_effort(effort)
    out = []
    for a in names:
        est = sonnet = None
        if model or effort or project:
            est = qb.estimate(learnt, a, cfg, model, effort, project)
            sonnet = qb.estimate(learnt, a, cfg, "sonnet", effort, project)
        out.append(qb.text(buds[a], est, sonnet))
    return "\n\n".join(out) + "\n" + i18n.t("budget.mode", qb.setting("quota_mode", cfg, "levels"))


def running_by_account(cfg: dict) -> dict:
    """{account: [task_id…]} of running tasks (all machines of the account); the queue is not in it."""
    res = {}
    for d in TASKS.iterdir():
        if (d / "exit").exists() or not (d / "meta.json").exists():
            continue
        try:
            meta = read_meta(d)
            if state_of(d) != "running":
                continue
        except (OSError, ValueError):
            continue
        acc = account_of(cfg, meta.get("machine") or "")
        if acc:
            res.setdefault(acc, []).append(d.name)
    return res


# ---------- quota rule: launch, reroute to a twin, or queue (docs/quota.md) ----------

# "Twin" projects: same work possible on either one (dispatch reroutes by itself to a
# twin whose account has headroom). config.json "twins" (list of groups) replaces this default; `twins` tool.
DEFAULT_TWINS: list = []  # neutral default; the instance sets its groups (setting `twins`)
QUEUE_RETRY = 180  # s: start requested but task still in the queue → requested again
REROUTE_RULE = _P("reroute_rule") + "\n\n"


def obsolete_of(proj: dict) -> str | None:
    """Why a project is obsolete, else None (docs/tasks.md#obsolete-projects): field `obsolete` (text = reason or
    successor; true = no reason), or notes starting with "OBSOLÈTE" / "OBSOLETE" (any case, accents ignored)."""
    mark = proj.get("obsolete")
    if mark:
        return mark.strip() if isinstance(mark, str) else ""
    notes = str(proj.get("notes") or "").strip()
    head = unicodedata.normalize("NFKD", notes[:12]).encode("ascii", "ignore").decode().lower()
    return notes if head.startswith("obsolete") else None


def obsolete_successor(cfg: dict, project: str, why: str | None) -> str | None:
    """Project that replaces an obsolete one, when its reason names it: a registered, non-obsolete project other than
    `project` whose name appears as a whole word (letters, digits, "-", "_") in `why`; the longest name wins."""
    text = (why or "").lower()
    names = sorted((n for n, p in cfg["projects"].items() if n != project and obsolete_of(p) is None),
                   key=len, reverse=True)
    for n in names:
        if re.search(r"(?<![\w-])" + re.escape(n.lower()) + r"(?![\w-])", text):
            return n
    return None


def obsolete_check(cfg: dict, project: str, desk: bool = False) -> None:
    """Refuses (ValueError) a task or a meeting on a project marked obsolete: nothing is launched. desk = text for the
    Director (desk route) rather than for the Producer; both name the replacement project when the reason names it."""
    why = obsolete_of(cfg["projects"].get(project) or {})
    if why is None:
        return
    succ = obsolete_successor(cfg, project, why)
    if desk:
        text = i18n.t("core.projet_obsolete_bureau", project, why or "—")
    else:
        text = i18n.t("core.projet_obsolete_refus", project, why or "—")
    raise ValueError(text + (" " + i18n.t("core.projet_obsolete_remplacant", succ) if succ else ""))


def twins_of(cfg: dict, project: str) -> list[str]:
    """Twins of a project (setting `twins`), registered and not obsolete."""
    groups = settings.get("twins", cfg)
    for g in groups if isinstance(groups, list) else []:
        if isinstance(g, list) and project in g:
            return [p for p in g if p != project and p in cfg["projects"]
                    and obsolete_of(cfg["projects"][p]) is None]
    return []


def twins(groups: list[list[str]] | None = None) -> str:
    """Twin projects (interchangeable: dispatch reroutes a task there when the project's account lacks quota).
    Without argument: current list. groups = new complete list of groups, e.g. [["research-gpu",
    "research-home"], ["alpha-office", "alpha-gpu"]]; [] = none. Only on the Director's decision."""
    cfg = load_config()
    if groups is None:
        cur = settings.get("twins", cfg)
        return (i18n.t("core.jumeaux") + " ") + ("; ".join(" = ".join(g) for g in cur) or i18n.t("core.aucun")) + \
            ("" if "twins" in cfg else (" " + i18n.t("core.defaut")))
    if not isinstance(groups, list) or not all(isinstance(g, list) and len(g) >= 2 for g in groups):
        raise ValueError(i18n.t("core.groups_liste_de_groupes_d_au"))
    seen = set()
    for g in groups:
        for p in g:
            if p not in cfg["projects"]:
                raise ValueError(i18n.t("core.projet_inconnu", p))
            if p in seen:
                raise ValueError(i18n.t("core.est_dans_deux_groupes", p))
            seen.add(p)
    cfg["twins"] = groups
    save_config(cfg)
    return twins()


def new_task_id() -> str:
    return time.strftime("%m%d-%H%M%S-") + uuid.uuid4().hex[:4]


def queued_tasks() -> list[dict]:
    """Queue of quota-waiting tasks, from oldest to newest: {id, at, project, kind, meta}."""
    res = []
    for d in TASKS.iterdir():
        if (d / "exit").exists() or not (d / "queue.json").exists():
            continue
        try:
            meta = read_meta(d)
        except (OSError, ValueError):
            continue
        q = meta.get("queued")
        if isinstance(q, dict) and not meta.get("cancelled"):
            res.append({"id": d.name, "at": q.get("at") or 0, "project": meta.get("project"), "kind": q.get("kind"),
                        "meta": meta})
    return sorted(res, key=lambda x: (x["at"], x["id"]))


# One task at a time per Unity project (registry "unity": true; friction 2026-12-18: a second task waited for the end
# of the Play mode started by the first and asked the Director for it). Same editor = same machine and same folder,
# whatever the registry name. Git projects are not concerned (parallel work through worktrees).
def _unity_key(p: dict) -> tuple | None:
    if not p or not p.get("unity"):
        return None
    return (p.get("machine"), str(p.get("path") or "").replace("/", "\\").rstrip("\\").lower())


def unity_blocker(cfg: dict, project: str, queued_id: str | None = None, queue: list | None = None) -> str | None:
    """Task that holds the Unity project of `project`: one running on the same folder, else one queued before
    `queued_id` (a new task: any queued one). None when the project is not a Unity project or is free."""
    key = _unity_key(cfg["projects"].get(project))
    if key is None:
        return None
    same = {name for name, p in cfg["projects"].items() if p.get("machine") == key[0]
            and str(p.get("path") or "").replace("/", "\\").rstrip("\\").lower() == key[1]}
    for d in sorted(TASKS.iterdir()):
        if d.name == queued_id or (d / "exit").exists() or not (d / "meta.json").exists():
            continue
        try:
            meta = read_meta(d)
            if meta.get("project") in same and state_of(d) == "running":
                return d.name
        except (OSError, ValueError):
            continue
    queue = queued_tasks() if queue is None else queue
    me = next((q for q in queue if q["id"] == queued_id), None)
    for q in queue:
        if q["id"] != queued_id and q["project"] in same and (me is None or (q["at"], q["id"]) < (me["at"], me["id"])):
            return q["id"]
    return None


def _can_launch(level: str, n_running: int, kind: str, cap: int) -> bool:
    if level == "vert":
        return True
    if level == "prudence":
        return n_running < cap
    if level == "tendu":
        return kind == "follow" and n_running < cap
    return False


def quota_route(cfg: dict, project: str, kind: str = "run", queued_id: str | None = None, model: str | None = None,
                effort: str | None = None, loads_model: bool = False) -> dict:
    """Decision of the quota rule for a task of the project (kind = run | follow):
    {"action": "launch" | "reroute" | "queue", "project": project where to launch, "account", "level", "note", "why",
    "text"[, "sonnet"]}. First come, first served queue per account: a task does not jump ahead of those already
    queued on the same account. queued_id = queue task being examined (only the older ones count).
    model / effort: those of the task (estimated cost, docs/quota-budget.md). Setting quota_mode = "budget": the
    estimated cost must fit in the account's budget (replaces the levels and CAP_PRUDENCE; unknown budget → levels).
    loads_model: a twin without the memory for a model is not offered (docs/memory.md).
    Unknown quota or internal error → launch."""
    machine = cfg["projects"][project]["machine"]
    account = account_of(cfg, machine)
    res = {"action": "launch", "project": project, "account": account, "level": "vert", "note": "", "why": "",
           "text": ""}
    try:
        busy = unity_blocker(cfg, project, queued_id)
    except Exception:  # noqa: BLE001  (never wrongly prevent work)
        busy = None
    if busy:  # Unity project held by another task: queued behind it, never rerouted (docs/tasks.md#unity-projects)
        res.update(action="queue", wait="unity", blocker=busy, why=i18n.t("core.unity_projet_occupe", busy))
        return res
    if not account:
        return res
    try:
        qg, ol = _quota_guard(), _open_loops()
        producer = producer_account(cfg)
        sts = qg.states(cfg, producer)
        running = running_by_account(cfg)
        queue = queued_tasks()
        items = ol.load_items() or []
        ovs = [o for o in ol.overrides(items) if o["active"]]
        surv = qg.survival(cfg, producer)
    except Exception as e:  # noqa: BLE001  (the rule must never wrongly prevent work)
        res["note"] = ("\n" + i18n.t("core.quota_non_verifie", type(e).__name__, e))
        return res
    try:  # budget (docs/quota-budget.md): its failure leaves the levels in charge; levels mode: only to show it
        qb = _quota_budget()
        mode = qb.setting("quota_mode", cfg, "levels")
        learnt, bud = {}, {}
        if mode == "budget" or (sts.get(account) or {}).get("level", "vert") != "vert":
            learnt = qb.learn(cfg, producer)
            bud = qb.budgets(cfg, producer, running=running_specs(cfg), learnt=learnt)
    except Exception:  # noqa: BLE001
        qb, learnt, bud, mode = None, {}, {}, "levels"
    me = next((q for q in queue if q["id"] == queued_id), None)

    def est(acc, proj, m=None):
        return qb.estimate(learnt, acc, cfg, m or model or cfg["projects"].get(proj, {}).get("model"), effort, proj)

    def by_budget(acc):
        return mode == "budget" and bool(bud.get(acc, {}).get("known"))

    def unity_waits(q):
        try:
            return bool(unity_blocker(cfg, q["project"], q["id"], queue))
        except Exception:  # noqa: BLE001
            return False

    held = {}  # queued id -> its session is in use

    def session_waits(q):
        if q["id"] not in held:
            held[q["id"]] = q["kind"] == "follow" and bool(session_task(q["meta"].get("session_id"), q["id"]))
        return held[q["id"]]

    def ahead(acc):
        return [q for q in queue if q["id"] != queued_id and (me is None or (q["at"], q["id"]) < (me["at"], me["id"]))
                and account_of(cfg, cfg["projects"].get(q["project"], {}).get("machine", "")) == acc
                and not unity_waits(q) and not session_waits(q)]  # waits for something else than the quota: holds nobody

    def override(acc):
        return next((o for o in ovs if ol.account_matches(o["account"], acc)), None)

    def adaptive(acc):
        """Levels mode with quota_reserve_mode=adaptive on the Producer's account (docs/quota-budget.md#adaptive-reserve):
        its 5 h ceiling / near-ceiling level is replaced by the test of the adaptive reserve."""
        b_ = bud.get(acc) or {}
        st_ = sts.get(acc) or {}
        return (not by_budget(acc) and b_.get("known") and b_.get("reserve_mode") == "adaptive" and st_.get("known")
                and st_["windows"]["5h"].get("rule") in ("cap", "near"))

    def level(acc, proj=project):
        st_ = sts[acc]
        if not adaptive(acc):
            return st_["level"]
        e = est(acc, proj)
        w5 = st_["windows"]["5h"]
        l5 = (qg.ahead_level(w5, qg.policy(acc, cfg, producer)["5h"])
              if qb.fits(bud[acc], e["points"], e.get("minutes"), weekly=False) else w5["level"])
        return max(l5, st_["windows"]["7d"]["level"], key=qg.LEVELS.index)

    def ok(acc, k, proj=project):
        if acc == producer and surv["blocked"]:  # hard limit (≥ 90%): nothing, even with an override
            return False
        st = sts.get(acc)
        if override(acc) or not st or not st["known"]:
            return True
        if ahead(acc):
            return False
        if by_budget(acc):
            e = est(acc, proj)
            return bool(qb.fits(bud[acc], e["points"], e.get("minutes")))
        return _can_launch(level(acc, proj), len(running.get(acc, [])), k, qg.CAP_PRUDENCE)

    st = sts.get(account)
    known = bool(st and st["known"])
    res.update(level=st["level"] if known else "inconnu", text=qg.state_text(st) if st else "")
    others = [i18n.t("core.compte_niveau", a, o['level']) + (f" ({qg.window_text(o['windows']['5h'])})" if o["known"] else i18n.t("core.inconnu_entre_parentheses"))
              for a, o in sts.items() if a != account]
    b = bud.get(account) or {}
    if ok(account, kind):
        ov = override(account)
        if by_budget(account) and not ov:
            res["note"] = "\n" + qb.short_text(b)
            return res
        if ov and known and st["level"] != "vert":
            res["note"] = ("\n" + i18n.t("core.quota_passe_droit_du_director_fin", res['text'], ov['id'], ov['until']))
        elif known and adaptive(account) and level(account) != st["level"]:  # let through by the adaptive reserve
            res["note"] = "\n" + i18n.t("budget.reserve_passe", res['text'], qb.pts(b["reserve"]), qg.hm(b["resets5"]))
        elif known and st["level"] == "prudence":
            res["note"] = (("\n" + i18n.t("core.quota_prudence_sonnet_par_defaut_opus", res['text'], qg.CAP_PRUDENCE))
                           + ((" " + i18n.t("core.autres_comptes", i18n.t("quota.separateur").join(others))) if others else ""))
        elif known and st["level"] != "vert":
            res["note"] = ("\n" + i18n.t("core.quota_suite_acceptee_les_nouvelles_tache", res['text']))
        if b.get("known") and known and st["level"] != "vert" and not ov:  # levels mode: budget shown only
            res["note"] += "\n" + qb.short_text(b)
        return res
    lvl = st["level"] if known else "inconnu"
    n = len(running.get(account, []))
    if account == producer and surv["blocked"]:
        res["why"] = (i18n.t("core.limite_dure_atteinte_mode_survie_du", qg._pct(surv['start'] if not surv['active'] else surv['threshold']), surv['why']))
        if not known:
            res.update(level="plafond", text=surv["why"])
    elif ahead(account):
        res["why"] = i18n.t("core.tache_s_deja_en_file_sur", len(ahead(account)))
    elif by_budget(account):
        e = est(account, project)
        res["why"] = i18n.t("budget.file", qb.cost_txt(e).rstrip(" :"), qb.pts(b["available"]), qb.limit_txt(b["limit_now"]))
        if e["family"] != "sonnet":
            s = est(account, project, "sonnet")
            if qb.fits(b, s["points"], s.get("minutes")):
                res["sonnet"] = i18n.t("budget.file_sonnet", qb.pts(s["points"]))
    elif known and adaptive(account) and level(account) in ("plafond", "tendu") and lvl in ("plafond", "tendu"):
        res["why"] = (i18n.t("core.plafond_atteint") if lvl == "plafond" else i18n.t("core.tendu_pas_de_nouvelle_tache")
                      ) + " " + i18n.t("budget.reserve_file", qb.pts(b["reserve"]), qg.hm(b["resets5"]))
    elif lvl == "plafond":
        res["why"] = i18n.t("core.plafond_atteint") + ((" " + i18n.t("core.reserve_du_producer")) if account == producer else "")
    elif lvl == "tendu":
        res["why"] = i18n.t("core.tendu_pas_de_nouvelle_tache") if kind == "run" else i18n.t("core.tendu_et_deja_taches_en_cours", n)
    else:
        res["why"] = i18n.t("core.prudence_et_deja_taches_en_cours", n, qg.CAP_PRUDENCE)
    if kind == "run":
        cands = []
        for twin in twins_of(cfg, project):
            tacc = account_of(cfg, cfg["projects"][twin]["machine"])
            if not tacc or tacc == account or not ok(tacc, "run", twin):
                continue
            try:
                reach_check(cfg, twin)
                memory_check(cfg, twin, loads_model)
            except ValueError:
                continue
            tst = sts.get(tacc)
            rank = qg.LEVELS.index(tst["level"]) if tst and tst["known"] else 0
            cands.append((rank, twin, tacc))
        if cands:
            _, twin, tacc = min(cands)
            tst = sts.get(tacc)
            res.update(action="reroute", project=twin, twin_account=tacc,
                       note=(f"\n⚠ quota {res['text']}" + (f"\n{qg.state_text(tst)}" if tst else "") + "."))
            return res
    res["action"] = "queue"
    res["note"] = (" " + i18n.t("core.autres_comptes", i18n.t("quota.separateur").join(others))) if others else ""
    if res.get("sonnet"):
        res["note"] += "\n" + res["sonnet"]
    return res


def enqueue(cfg: dict, kind: str, project: str, prompt: str, route: dict, model: str | None = None,
            effort: str | None = None, parent: str | None = None, session_id: str | None = None,
            at: float | None = None, extra: dict | None = None, attachments: list[str] | None = None,
            loads_model: bool = False) -> str:
    """Task accepted but put in the quota queue: folder and id right away (followed by tasks,
    wait-any, `when task … ended`, cancellable by cancel_task); maestro-events launches it when the account allows."""
    model, effort = check_model(model), check_effort(effort)
    task_id = new_task_id()
    d = TASKS / task_id
    d.mkdir()
    (d / "prompt.txt").write_text(prompt, encoding="utf-8")  # title; replaced by the full prompt at start
    (d / "queue.json").write_text(json.dumps({"kind": kind, "project": project, "prompt": prompt, "model": model,
                                              "effort": effort, "parent": parent,
                                              **({"loads_model": True} if loads_model else {}),
                                              **({"attachments": list(attachments)} if attachments else {})},
                                             ensure_ascii=False), encoding="utf-8")
    write_meta(d, {"task_id": task_id, "project": project, "machine": cfg["projects"][project]["machine"],
                   "session_id": session_id, "parent": parent, "started": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "prompt_preview": prompt[:200], "seen": False, "model": model, "effort": effort,
                   "queued": {"at": at or time.time(), "kind": kind, "account": route.get("account"),
                              "level": route.get("level"), "why": route.get("why"),
                              **({"wait": "unity", "blocker": route.get("blocker")} if route.get("wait") == "unity"
                                 else {})}, **(card_lineage(parent, extra or {}) if parent else {}), **(extra or {})})
    return task_id


def queue_text(task_id: str, route: dict) -> str:
    pos = next((i + 1 for i, q in enumerate(queued_tasks()) if q["id"] == task_id), "?")
    acc = route.get("account")
    if route.get("wait") == "unity":
        return i18n.t("core.tache_acceptee_en_attente_unity", task_id, route["blocker"], task_id)
    return (i18n.t("core.tache_acceptee_en_attente_de_quota", task_id, acc, route['why'], pos, task_id, route['text'], route['note']))


def start_queued(task_id: str) -> str:
    """Launches a task of the queue (called by maestro-events, in its own systemd unit). Launch failure
    (machine unreachable, folder missing…) → task failed (exit 1, err.log), the Producer is woken."""
    d = task_dir(task_id)
    meta = read_meta(d)
    q = meta.get("queued")
    if not _in_queue(d, meta):
        return i18n.t("core.tache_plus_en_file", task_id)
    spec = json.loads((d / "queue.json").read_text(encoding="utf-8"))
    extra = {"from_queue": {**q, "started_at": time.time(), "waited_s": round(time.time() - q.get("at", time.time()))},
             **{k: meta[k] for k in ("survival_resume", "slip_followup", "card_return") if k in meta}}
    target = spec.get("target") or spec["project"]
    try:
        if spec["kind"] == "follow":
            # after another follow-up of the session, resume that one: its leftover processes, its cost
            m = resume(session_last(meta.get("session_id")) or spec["parent"], spec["prompt"], extra=extra, model=spec.get("model"),
                       effort=spec.get("effort"), new_id=task_id, attachments=spec.get("attachments"),
                       loads_model=bool(spec.get("loads_model")))
        else:
            prompt = spec["prompt"]
            if target != spec["project"]:
                cfg = load_config()
                extra["rerouted_from"] = spec["project"]
                prompt = _reroute_prompt(cfg, spec["project"], target) + prompt
            m = launch(target, prompt, model=spec.get("model"), effort=spec.get("effort"), extra=extra,
                       task_id=task_id, attachments=spec.get("attachments"),
                       loads_model=bool(spec.get("loads_model")))
    except NotQueued as e:
        return str(e)
    except SessionBusy as e:  # resumed by someone else meanwhile: stays in the queue, dequeue waits for its end
        with _LaunchLock():
            meta = read_meta(d)
            if _in_queue(d, meta):
                meta["queued"].pop("starting", None)
                write_meta(d, meta)
        return str(e)
    except Exception as e:  # noqa: BLE001
        with _LaunchLock():
            meta = read_meta(d)
            if not _in_queue(d, meta):  # cancelled or started meanwhile: its state is not ours to change
                return i18n.t("core.tache_plus_en_file", task_id)
            meta["queued"]["error"] = str(e)[:1000]
            write_meta(d, meta)
            (d / "err.log").write_text((i18n.t("core.depart_de_la_file_d_attente", e) + "\n"), encoding="utf-8")
            (d / "exit").write_text("1")
        return i18n.t("core.tache_depart_impossible", task_id, e)
    return i18n.t("core.tache_partie_sur", task_id, m['machine'], target)


def _update_queued(d: Path, spec: dict | None = None, **fields) -> bool:
    """Changes the `queued` block (value None = field removed) and, if given, queue.json. False: no longer queued."""
    with _LaunchLock():
        meta = read_meta(d)
        if not _in_queue(d, meta):
            return False
        q = {k: v for k, v in {**meta["queued"], **fields}.items() if v is not None}
        if q != meta["queued"]:
            meta["queued"] = q
            write_meta(d, meta)
        if spec is not None:
            (d / "queue.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    return True


def dequeue(start=None, now: float | None = None, stop=None) -> list[str]:
    """One pass of the queue (maestro-events, every 15 s): per account, in order of arrival, launches the
    first task if the level allows it (or on a twin); at most one per account and per pass. Frozen account
    (registry): waits. start(task_id) really launches (default: start_queued in this process). stop(): true = nothing
    more is launched (the service is stopping)."""
    now = time.time() if now is None else now
    start = start or start_queued
    queue = queued_tasks()
    if not queue:
        return []
    cfg = load_config()
    ol = _open_loops()
    items = ol.load_items() or []
    frozen = [f for f in ol.freezes(items) if f["active"]]
    blocked, started = set(), []
    for q in queue:
        if stop and stop():
            break
        p = cfg["projects"].get(q["project"])
        acc = account_of(cfg, p["machine"]) if p else None
        if acc in blocked:
            continue
        if p and unity_blocker(cfg, q["project"], q["id"], queue):
            continue  # waits for its Unity project, without holding the other tasks of the account
        busy = session_task(q["meta"].get("session_id"), q["id"]) if q["kind"] == "follow" else None
        if busy:  # same rule: one worker at a time on a session
            _update_queued(TASKS / q["id"], wait="session", blocker=busy, why=i18n.t("core.session_occupee", busy))
            continue
        blocked.add(acc)
        if not p:
            continue
        if now - (q["meta"]["queued"].get("starting") or 0) < QUEUE_RETRY:
            continue
        if any(ol.account_matches(f["account"], acc) for f in frozen):
            continue
        d = TASKS / q["id"]
        try:
            spec = json.loads((d / "queue.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # unreadable request: left in the queue, never overwritten
        r = quota_route(cfg, q["project"], q["kind"] or "run", queued_id=q["id"], model=spec.get("model"),
                        effort=spec.get("effort"), loads_model=bool(spec.get("loads_model")))
        if r["action"] == "queue":
            if q["meta"]["queued"].get("wait"):  # its Unity project or session is free, the quota now holds it
                _update_queued(d, wait=None, blocker=None, why=r.get("why"))
            continue
        if not _update_queued(d, {**spec, "target": r["project"]}, starting=now):
            continue  # cancelled during this pass
        start(q["id"])
        started.append(q["id"])
    return started


# ---------- hard limit: Producer survival mode (docs/quota.md#alerts-and-hard-limit) ----------

SURVIVAL_RESUME = _P("survival_resume")


def survival_state(cfg: dict | None = None) -> dict:
    """quota_guard.survival of the Producer's account; internal error → inactive (never a cut by mistake)."""
    cfg = cfg or load_config()
    producer = producer_account(cfg)
    try:
        return _quota_guard().survival(cfg, producer)
    except Exception as e:  # noqa: BLE001
        return {"active": False, "account": producer, "why": i18n.t("core.erreur", type(e).__name__, e)}


def survival_block(cfg: dict, project: str) -> None:
    """Refusal (ValueError) of a start outside the queue (direct message from the desk, meeting) on the
    Producer's account from 90% of its 5 h or 7 d window (quota_survival_start, quota_survival_start_7d)."""
    acc = account_of(cfg, cfg["projects"][project]["machine"]) if project in cfg["projects"] else None
    if not acc or acc != producer_account(cfg):
        return
    s = survival_state(cfg)
    if s.get("blocked"):
        raise ValueError(i18n.t("core.refuse_limite_dure_de_quota_mode", s['why']))


def survival_cut(cfg: dict, task_id: str, surv: dict) -> dict:
    """Stops a running task of the Producer's account (like cancel_task) and queues its resumption (continuation of the
    same session, SURVIVAL_RESUME), placed before the other queued tasks (arrival time = start of the
    cut task). Returns {task, requeued, stopped, detail}."""
    d = task_dir(task_id)
    meta = read_meta(d)
    stop_worker(meta)
    cut = {"at": time.time(), "used": surv.get("used"), "resets": surv.get("resets"), "why": surv.get("why")}
    meta.update(cancelled=True, seen=True, survival_cut=cut)
    write_meta(d, meta)
    (d / "exit").write_text("143")
    (d / "notified").touch()
    ok, detail = stop_remote(d, meta)
    try:
        started = time.mktime(time.strptime(meta.get("started", ""), "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        started = None
    route = {"account": surv.get("account"), "level": "survie",
             "why": i18n.t("core.reprise_apres_coupure_par_la_limite", surv.get('why'))}
    session = (read_output(d) or {}).get("session_id") or meta.get("session_id")
    unread = [s for s in slips_of(d, {**meta, "cancelled": False}) if s["state"] == "late"]  # injected, never read
    prompt = SURVIVAL_RESUME + ("\n\n" + SLIP_LATE + "\n\n---\n\n".join(slip_text(s) for s in unread) if unread else "")
    new = enqueue(cfg, "follow", meta["project"], prompt, route, meta.get("model"), _inherit_effort(meta),
                  parent=task_id, session_id=session, at=started, extra={"survival_resume": task_id},
                  loads_model=bool(meta.get("loads_model")))
    if unread:
        _mark_sent(d, [s["id"] for s in unread], new)
    meta = read_meta(d)
    meta["survival_cut"] = {**cut, "requeued": new}
    write_meta(d, meta)
    return {"task": task_id, "requeued": new, "stopped": ok, "detail": detail}


def survival_sweep(cfg: dict | None = None, surv: dict | None = None) -> dict:
    """Hard limit reached: cuts the running tasks of the Producer's account (requeued) and stops the running
    meeting turns on its machines (no resumption: the Director relaunches). Returns {surv, cut, meetings}."""
    cfg = cfg or load_config()
    surv = surv or survival_state(cfg)
    res = {"surv": surv, "cut": [], "meetings": []}
    if not surv.get("active"):
        return res
    producer = producer_account(cfg)
    for tid in running_by_account(cfg).get(producer, []):
        try:
            res["cut"].append(survival_cut(cfg, tid, surv))
        except Exception as e:  # noqa: BLE001  (one failed task does not stop the others)
            res["cut"].append({"task": tid, "error": f"{type(e).__name__}: {e}"})
    if MEETINGS.exists():
        for md in MEETINGS.iterdir():
            try:
                m = read_meeting(md)
                if m.get("state") not in ("open", "concluding") or not m.get("turns"):
                    continue
                if account_of(cfg, m.get("machine") or "") != producer or _last_turn_state(md, m) != "running":
                    continue
                meeting_stop(m["id"])
                res["meetings"].append(m["id"])
            except Exception:  # noqa: BLE001
                continue
    return res


def _reroute_prompt(cfg: dict, orig: str, target: str) -> str:
    om, tm = cfg["projects"][orig]["machine"], cfg["projects"][target]["machine"]
    return REROUTE_RULE.format(orig=orig, orig_machine=om, orig_acc=account_of(cfg, om), target=target,
                               acc=account_of(cfg, tm))


def check_dir(machine: dict, path: str, create: bool = False) -> tuple[str, str]:
    """Checks (and creates if needed, parents included) a project's folder through the task channel.
    Returns (state, detail): ok | created | missing | error (creation refused…) | unreachable (ssh could not
    connect) | slow (connected but no answer within 40 s)."""
    if machine.get("transport") == "local":
        if Path(path).resolve() == MAESTRO_DIR.resolve():
            return "error", i18n.t("core.est_le_dossier_de_maestro_interdit", MAESTRO_DIR)
        if os.path.isdir(path):
            return "ok", ""
        if not create:
            return "missing", ""
        try:
            os.makedirs(path)
            return "created", ""
        except OSError as e:
            return "error", str(e)
    if machine.get("shell", "posix") == "posix":
        q = shlex.quote(path)
        mk = f"mkdir -p -- {q} && echo DIR_CREATED" if create else "echo DIR_MISSING"
        remote = f"if [ -d {q} ]; then echo DIR_OK; else {mk}; fi"
    else:  # cmd or powershell: encoded PowerShell, independent of the login shell
        p = "'" + path.replace("'", "''") + "'"
        mk = ("try { [void][IO.Directory]::CreateDirectory($p); 'DIR_CREATED' } "
              "catch { 'DIR_ERROR ' + $_.Exception.Message }") if create else "'DIR_MISSING'"
        ps = (f"$ProgressPreference='SilentlyContinue'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
              f"$p={p}; if (Test-Path -LiteralPath $p -PathType Container) {{ 'DIR_OK' }} else {{ {mk} }}")
        remote = "powershell -NoProfile -NonInteractive -EncodedCommand " + \
            base64.b64encode(ps.encode("utf-16-le")).decode()
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", machine["host"], remote],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40)
    except subprocess.TimeoutExpired as e:
        return "slow", str(e)[:300]
    except OSError as e:
        return "unreachable", str(e)[:300]
    for state, tag in (("ok", "DIR_OK"), ("created", "DIR_CREATED"), ("missing", "DIR_MISSING")):
        if tag in r.stdout:
            return state, ""
    if r.returncode == 255:  # ssh itself failed (PC off, Tailscale, key…)
        return "unreachable", (r.stderr.strip().splitlines() or ["ssh : code 255"])[-1][:300]
    err = next((l[len("DIR_ERROR"):].strip() for l in r.stdout.splitlines() if l.startswith("DIR_ERROR")),
               None) or (r.stderr.strip().splitlines() or [f"code {r.returncode}"])[-1]
    return "error", err[:300]


def launch(project: str, prompt: str, resume_session: str | None = None, parent: str | None = None,
           extra: dict | None = None, recovery: str = "", model: str | None = None,
           effort: str | None = None, task_id: str | None = None, attachments: list[str] | None = None,
           loads_model: bool = False) -> dict:
    """task_id given = task of the quota queue (folder already created). attachments = host files under UPLOADS,
    copied to the PC before anything is written (docs/attachments.md#from-the-producer).
    SessionBusy / NotQueued: nothing launched, checked again right before the start."""
    model, effort = check_model(model), check_effort(effort)  # before any effect (ssh, task folder)
    cfg = load_config()
    if project not in cfg["projects"]:
        raise ValueError(i18n.t("core.projet_inconnu_projets", project, ', '.join(cfg['projects']) or i18n.t("core.aucun")))
    obsolete_check(cfg, project)  # before any effect (ssh, task folder): docs/tasks.md#obsolete-projects
    proj = cfg["projects"][project]
    machine = cfg["machines"][proj["machine"]]
    reach_check(cfg, project)  # machine off: immediate refusal (incident of 2026-12-08)
    mem = memory_check(cfg, project, loads_model)  # refused only if declared; here = every path, on the PC really used
    if loads_model or mem["state"] == "low":
        extra = {**(extra or {}), **({"loads_model": True} if loads_model else {}),
                 **({"memory": mem} if mem["state"] != "ok" else {})}
    # Without this check, the task fails at once on a cmd "path not found", with no further clue.
    # ssh could not connect (machine down since its last reading): refused too; slow: we launch.
    state, detail = check_dir(machine, proj["path"])
    if state == "unreachable":
        raise unreachable_error(cfg, project, metrics_of(proj["machine"]), detail)
    if state == "missing":
        raise ValueError(i18n.t("core.dossier_du_projet_introuvable_sur_regist", proj['machine'], proj['path']))
    if state == "error" and machine.get("transport") == "local":
        raise ValueError(i18n.t("core.dossier_du_projet_refuse_sur", proj['machine'], detail))
    pj_dirs: list[str] = []
    if attachments:  # copied before the task folder: a failed copy launches nothing
        prompt, pj_dirs, pj_meta = attach_to(machine, attachments, prompt)
        if pj_meta:
            extra = {**(extra or {}), "attachments": pj_meta}

    queued_dir = bool(task_id)
    task_id = task_id or new_task_id()
    session_id = resume_session or str(uuid.uuid4())
    extra = {**(extra or {}), **card_lineage(parent if resume_session else None, extra or {})}

    args = ["-p", "--output-format", "stream-json", "--verbose", "--permission-mode",
            proj.get("permission_mode") or settings.get("default_permission_mode", cfg)]
    args += ["--resume", session_id] if resume_session else ["--session-id", session_id]
    if proj.get("allowed_tools"):
        args += ["--allowedTools", ",".join(proj["allowed_tools"])]
    args += ["--disallowedTools", ",".join([*TASK_DENIED, *guard.PILOT_DENIED, *guard.read_rules(machine, cfg)])]
    if machine.get("transport") == "local":  # only the host has the pilot server: not even started for a task
        args += ["--settings", guard.PILOT_SETTINGS]
    for p in pj_dirs:  # attachments readable whatever the permission mode (dontAsk reads nothing outside the project)
        args += ["--add-dir", p]
    stream = cfg.get("glisser", True) is not False  # injected messages (docs/tasks.md#injecting-a-message-into-a-running-task); false = roll back
    if stream:
        args += ["--input-format", "stream-json", "--replay-user-messages"]
    model = model or proj.get("model")
    if model:
        args += ["--model", model]
    effort = effort or DEFAULT_EFFORT  # never the machine's default (the account's effortLevel): medium
    args += ["--effort", effort]
    args += ["--agents", agents_arg(cfg)]  # docs/subagents.md#sub-agents-of-a-task
    wenv = worker_env(cfg)

    d = TASKS / task_id
    brief = FOLLOW_UP_BRIEF if resume_session else WORKER_BRIEF
    local = machine.get("transport") == "local"
    head, sep, tail = brief.rpartition("\n\n" + TASK_LABEL + "\n")
    if local:
        (OUTPUTS / task_id).mkdir(parents=True, exist_ok=True)
        head += local_files_rule(task_id)
    if proj.get("unity") and not local:  # Unity project: modal-window probe (docs/tasks.md#unity-projects)
        head += unity_rule(proj["path"], task_id, bool(resume_session))
    if not resume_session:
        head += app_launch_rule(machine)
        head += project_rule(project, proj)
    head += quota_rule(cfg, proj["machine"])
    if mem["state"] == "low" and not loads_model:  # declared and accepted (thresholds of a small PC): it may load it
        head += "\n\n" + _P("memory_low", free=_gb(mem["free"]))
    brief = head + hygiene_rule(task_id, local) + recovery + sep + tail
    with _LaunchLock():  # what was checked before the slow steps may have changed: nothing starts without this
        if queued_dir and not _in_queue(d, read_meta(d)):
            raise NotQueued(i18n.t("core.tache_plus_en_file", task_id))
        other = session_task(resume_session, task_id)
        if other:
            raise SessionBusy(i18n.t("core.la_session_de_est_deja_reprise", parent or task_id, other))
        d.mkdir(exist_ok=queued_dir)
        (d / "prompt.txt").write_text(brief + prompt, encoding="utf-8")
        if extra.get("card_format") and not extra.get("card_return"):  # its report may be sent back, once
            (d / CARD_DUE).write_text('{"checking": true}', encoding="utf-8")
        if stream:  # mailbox read by the WRAPPER: 1st line = the prompt, then the injected messages
            (d / "inbox.jsonl").write_text(_inbox_line(brief + prompt), encoding="utf-8")

        if machine.get("transport") == "local":
            run = launch_local(d, task_id, [machine.get("claude", "claude"), *args], proj["path"], wenv)
        else:
            remote = remote_command(machine, proj["path"], args, {TASK_MARK: task_id, **wenv})  # mark: stop_remote
            cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=30", machine["host"], remote]
            proc = subprocess.Popen(["sh", "-c", WRAPPER, "sh", *cmd], cwd=d, start_new_session=True,
                                    env={**os.environ, **wrapper_env(d)}, **NO_STDIO)
            run = launcher_id(proc.pid)

        meta = {
            "task_id": task_id, "project": project, "machine": proj["machine"],
            "session_id": session_id, "parent": parent, **run,
            "started": time.strftime("%Y-%m-%d %H:%M:%S"),
            "prompt_preview": prompt[:200], "seen": False, "model": model, "effort": effort,
            **({"input": "stream"} if stream else {}), **(extra or {}),
        }
        write_meta(d, meta)
    return meta


# ---------- messages injected into a running task (docs/tasks.md#injecting-a-message-into-a-running-task) ----------
# claude -p --input-format stream-json reads a user message that arrived during a turn as soon as the tool in
# progress ends (same turn, no interruption); arrived after the `result`, it opens a new turn (checked on 2026-12-09:
# host 2.1.341, Windows PC 2.1.337 over SSH). Task files: `inbox.jsonl` (mailbox read by the
# WRAPPER), `inbox.lock`, `inbox.read` (read times), `inbox.closed` (mailbox closed), `after.jsonl` (nothing:
# trace of messages that cannot be sent, earlier task or closed mailbox), `slips.jsonl` (one injected message per line:
# id, at, by, text, via inbox|after, n = mailbox line, relay|desk = the user's own request), `slips_sent.json`
# (id → relaunch task). Header: `slip_wrap` (the Producer or dispatch), `slip_wrap_user` when the message carries the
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


def _jsonl(path: Path) -> list[dict]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    res = []
    for line in lines:
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            res.append(obj)
    return res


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


def slip_flush(task_id: str) -> str | None:
    """Injected messages never read from a finished (not cancelled) task: a follow_up of the same session (or injected
    into the continuation already running). Called by maestro-events. Returns the follow_up text, None if nothing to do;
    ValueError (freeze, machine unreachable…): retried later."""
    d = task_dir(task_id)
    if state_of(d) in ("running", "queued", "cancelled"):
        return None
    late = late_slips(d)
    if not late:
        return None
    by = f" {i18n.t('srv.et')} ".join(sorted({s.get("by") or i18n.t("core.le_producer") for s in late}))
    msg = SLIP_LATE + "\n\n---\n\n".join(slip_text(s) for s in late)  # each message keeps its own header
    live = live_task(task_id)
    if live and live != task_id:
        r = slip(live, msg, by=by)  # outer header: dispatch's relaunch, the Producer variant (claims nothing)
        _mark_sent(d, [s["id"] for s in late], live)
        return slip_reply(r)
    text, new = _follow(task_id, msg, extra={"slip_followup": task_id})
    if new:
        _mark_sent(d, [s["id"] for s in late], new)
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


DENIAL_TARGET_KEYS = ("command", "file_path", "notebook_path", "path", "url", "query", "pattern",
                      "subagent_type", "skill", "description", "prompt")
DENIALS_SHOWN = 5
DENIAL_REASON_MAX = 300
DENIAL_BOILERPLATE = " IMPORTANT: You *may*"  # generic advice Claude Code appends to every refusal
# "Permission to use Bash with command <the whole command> has been denied.": the copied command hides the end
DENIAL_COMMAND = re.compile(r"^(Permission to use \S+) with command .*( has been denied\b)", re.S)
DENIAL_DELETES = re.compile(r"(?<![\w./-])(?:rm|rmdir|unlink|Remove-Item|(?:del|rd|erase)\s+/\w)(?=\s|$)|\s-delete\b", re.I)
_DENIAL_CACHE: dict = {}


def _denial_target(inp) -> str:
    """What the refused call aimed at (command, file, URL, sub-agent…), on one line, 100 characters at most."""
    if not isinstance(inp, dict):
        return ""
    parts = [f"{k}={inp[k]}" if k in ("subagent_type", "skill") else str(inp[k])
             for k in DENIAL_TARGET_KEYS if isinstance(inp.get(k), str) and inp[k].strip()][:2]
    text = " ".join(" · ".join(parts).split())
    return text[:100] + ("…" if len(text) > 100 else "")


def _tool_result_text(block: dict) -> str:
    c = block.get("content")
    if isinstance(c, list):
        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict))
    return c if isinstance(c, str) else ""


def _denial_line(st: dict, raw: bytes) -> None:
    """One line of out.json for permission_denials: a `result` (its denials) or a tool_result in error (its text)."""
    if b'"type":"result"' not in raw and b'"type": "result"' not in raw \
            and b'"is_error":true' not in raw and b'"is_error": true' not in raw:
        return
    try:
        ev = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return
    if not isinstance(ev, dict):
        return
    if ev.get("type") == "result":
        for x in ev.get("permission_denials") or []:
            if isinstance(x, dict):
                st["denials"].setdefault(x.get("tool_use_id") or len(st["denials"]), x)
        return
    content = (ev.get("message") or {}).get("content")
    for b in content if isinstance(content, list) else []:
        if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error"):
            text, copied = DENIAL_COMMAND.subn(r"\1\2", " ".join(_tool_result_text(b).split()))
            text = text.split(DENIAL_BOILERPLATE)[0].strip()
            st["reasons"][b.get("tool_use_id")] = (
                text[:DENIAL_REASON_MAX] + ("…" if len(text) > DENIAL_REASON_MAX else ""), bool(copied))


def _denial_reason(x: dict, reasons: dict) -> str:
    """Reason of one refusal; when Claude Code only copied the command (removed by _denial_line), the length of the
    command and whether it deletes something are added: the only clues left to the Producer."""
    text, copied = reasons.get(x.get("tool_use_id"), ("", False))
    cmd = (x.get("tool_input") or {}).get("command") if isinstance(x.get("tool_input"), dict) else None
    if copied and isinstance(cmd, str):
        text += " " + (i18n.t("core.refus_permission_commande_supprime", len(cmd)) if DENIAL_DELETES.search(cmd)
                       else i18n.t("core.refus_permission_commande", len(cmd)))
    return text


def permission_denials(d: Path) -> list[dict]:
    """Tool calls refused to the worker by Claude Code's permission layer (mode `auto` classifier, `dontAsk`,
    `deny` rules): the `permission_denials` of every `result` of out.json (one per turn, deduplicated by
    tool_use_id), each {tool, target, reason}; reason = text of the refused call's tool_result (what the worker
    was told), before Claude Code's generic advice (DENIAL_BOILERPLATE), DENIAL_REASON_MAX characters at most,
    without the copied command (_denial_reason).
    Only the part appended since the previous call is read (_DENIAL_CACHE, like stream_usage)."""
    out = d / "out.json"
    key = str(out)
    try:
        f = out.open("rb")
    except OSError:
        _DENIAL_CACHE.pop(key, None)
        return []
    with f:
        fs = os.fstat(f.fileno())
        size, ino = fs.st_size, fs.st_ino
        st, pos = None, 0
        c = _DENIAL_CACHE.pop(key, None)
        if c and c[0] == ino and c[1] <= size:
            f.seek(max(0, c[1] - 64))
            if f.read(min(64, c[1])) == c[2]:
                pos, st = c[1], c[3]
        if st is None:
            pos, st = 0, {"denials": {}, "reasons": {}}
        f.seek(pos)
        carry = b""
        while pos < size:
            buf = f.read(min(USAGE_CHUNK, size - pos))
            if not buf:
                break
            parts = (carry + buf).split(b"\n")
            carry = parts.pop()
            for raw in parts:
                _denial_line(st, raw)
            pos += len(buf)
        end = pos - len(carry)  # the unterminated final line is read again next time
        f.seek(max(0, end - 64))
        _DENIAL_CACHE[key] = (ino, end, f.read(min(64, end)), st)
    return [{"tool": x.get("tool_name") or "?", "target": _denial_target(x.get("tool_input")),
             "reason": _denial_reason(x, st["reasons"])} for x in st["denials"].values()]


def denials_flag(d: Path) -> str:
    """Permission refusals for the `tasks` row: count and tools; '' without any."""
    dn = permission_denials(d)
    if not dn:
        return ""
    tools = ", ".join(dict.fromkeys(x["tool"] for x in dn))
    return " [" + i18n.t("core.refus_permission_flag", len(dn), tools) + "]"


def denials_lines(d: Path) -> str:
    """Permission refusals for task_result: tool, target and reason of each (the first DENIALS_SHOWN)."""
    dn = permission_denials(d)
    if not dn:
        return ""
    rows = [f"- {x['tool']}" + (f" ({x['target']})" if x["target"] else "") + (f" — {x['reason']}" if x["reason"] else "")
            for x in dn[:DENIALS_SHOWN]]
    if len(dn) > DENIALS_SHOWN:
        rows.append(i18n.t("core.refus_permission_autres", len(dn) - DENIALS_SHOWN))
    return i18n.t("core.refus_permission_titre", len(dn)) + "\n" + guard.frame("\n".join(rows), "refusals") + "\n"


# ---------- FICHIER: lines of a report (docs/tasks.md#delivered-files) ----------

filepaths = _Live("filepaths")  # rule shared with the desk (web/files.py): which FILE: paths it serves
pushfiles = _Live("pushfiles")  # Director's attachments copied to a PC, shared with the desk (docs/attachments.md)
UPLOADS = HOME / "uploads"  # files the Director uploaded on the desk (web/uploads.py): the only attachments accepted


def attachment_items(attachments) -> list:
    """run_task / follow_up `attachments`: host files under UPLOADS only (pushfiles.upload_items), else ValueError."""
    return pushfiles.upload_items(attachments, UPLOADS)


def attach_to(machine: dict, attachments, prompt: str) -> tuple[str, list[str], list[dict]]:
    """Copies the attachments to the machine (validated again: a queued task may start after the purge) and adds one
    `[attachment: <path on the PC>]` line per file to the prompt. Returns (prompt, folders on the PC, meta entries)."""
    items = attachment_items(attachments)
    lines, dirs, pcs = pushfiles.attach(machine, items, OUTPUTS)
    if not lines:
        return prompt, [], []
    head = i18n.t("core.pj_copiees_sur_le_pc")
    return (prompt.rstrip() + "\n\n" + head + "\n" + lines, dirs,
            [{"host": str(src), "pc": pc} for (src, _, _), pc in zip(items, pcs)])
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
    ids = [o.name for o, m in _tasks_meta() if m.get("card_return") == task_id and card_holds(o, m, state_of(o))]
    return max(ids, default=None)


def card_answered(task_id: str) -> str:
    """Why the question of this task no longer waits ("" = it waits): dismissed, continued, or answered on the desk."""
    if read_meta(task_dir(task_id)).get("dismissed"):
        return "dismissed"
    for o, m in _tasks_meta():
        back = m.get("card_return") == task_id
        if (back and card_holds(o, m, state_of(o))) or (not back and m.get("parent") == task_id):
            return f"continued by {o.name}"
    for folder in ("web", "files"):  # web/answered.py
        try:
            items = json.loads((HOME / folder / "answered.json").read_text(encoding="utf-8")).get("items") or {}
        except (OSError, ValueError, AttributeError):
            continue
        if f"t:{task_id}" in items:
            return "answered on the desk"
    return ""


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
    new one, q-<task>). Checks the report first: when it is sent back to the lead, says which task to wait for."""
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
    why = "" if st != "needs_input" else card_answered(task_id)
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
        row = dict(it or {"id": key, "status": "open", "asked_at": now, "last_reminded": None})
        for k in ("options", "recommendation"):  # what the report now gives
            row.pop(k, None)
        row.update({k: v for k, v in fields.items() if v is not None}, status="open")
        if fields["recommended"] is None:
            row.pop("recommended", None)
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
    `[pièce jointe : …]` lines), copied to the PC at launch; any other path is refused, nothing launched.
    loads_model = the task will load an AI model on the PC: refused when its reservable memory is too low
    (docs/memory.md). Not declared: only a warning."""
    cfg = load_config()
    machine_check(cfg, project, machine)
    pj = [str(p) for p, _, _ in attachment_items(attachments)] or None  # refused at once, before the queue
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
        return (i18n.t("core.tache_lancee_sur_compte_au_lieu", warn, meta['task_id'], meta['machine'], twin, r['twin_account'], cfg['projects'][project]['machine'], project, r['account'], r['why'], _settings(meta), r['note'] + memory_note(meta) + secret_note(cfg)))
    meta = launch(project, prompt, model=model, effort=effort, attachments=pj, loads_model=loads_model)
    return i18n.t("core.tache_lancee_sur", warn, meta['task_id'], meta['machine'], project, _settings(meta),
                  r['note'] + memory_note(meta) + secret_note(cfg))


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
    pj = [str(p) for p, _, _ in attachment_items(attachments)] or None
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
    note += memory_note(meta) + secret_note(cfg)
    return (i18n.t("core.tache_lancee_suite_de_meme_session", warn, meta['task_id'], task_id, _settings(meta), note, cache)
            + chain_note(meta["task_id"], cfg)), meta["task_id"]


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
    for d in sorted(TASKS.iterdir(), reverse=True):
        if not (d / "meta.json").exists():
            continue
        meta = read_meta(d)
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
                    f"{i18n.t('core.depuis_depart', meta['started'])} | {meta['prompt_preview'][:80]!r}")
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
        remote = remote_command(machine, proj["path"], args, {TASK_MARK: tid, **WORKER_ENV})  # mark: stop_remote
        cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=30", machine["host"], remote]
        proc = subprocess.Popen(["sh", "-c", WRAPPER, "sh", *cmd], cwd=td, start_new_session=True,
                                env={**os.environ, **wrapper_env(td)}, **NO_STDIO)
        run = launcher_id(proc.pid)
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
    res, n = [], 0
    for d in sorted(MEETINGS.iterdir(), reverse=True):
        if not (d / "meeting.json").exists():
            continue
        try:
            m = read_meeting(d)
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


# ---------- desk: tools of the Producer on the web desk (docs/desk-tools.md) ----------
# The desk (web/app.py) owns the layout (the browser) and the boxes (boxes.json, under the lock of the web process):
# the Producer never writes those files, it goes through the desk's local API or the `desk.json` queue.
DESK_LOG = HOME / "desk.jsonl"  # journal of the Producer's actions on the desk, never purged (read by web/journal.py)
MEET_QUIET = {"user": 24 * 3600, "assistant": 30 * 60}  # inactivity required before ending without `force`, by who opened it
BOX_KINDS = {"meeting": ("mt:", "meet"), "task": ("t:", "task"), "report": ("r:", "report")}


def desk_url() -> str:
    """Base URL of the desk's API: setting `desk_url` (MAESTRO_DESK_URL, instance config), else the loopback
    address of the default port. A desk that listens on another address (MAESTRO_WEB_BIND) needs the setting."""
    return (settings.get("desk_url") or f"http://127.0.0.1:{os.environ.get('MAESTRO_WEB_PORT') or 8740}").rstrip("/")


def desk_log(**fields) -> None:
    """One line in the journal of the Producer's actions on the desk."""
    rec = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "by": "producer", **fields}
    try:
        with open(DESK_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


def desk_headers(host: str) -> dict:
    """Same-origin headers of the page (X-Maestro, known Host), plus `Authorization: Bearer <secret>` when the desk is
    in `token` mode: MAESTRO_WEB_TOKEN or the plain-text `web-token` file of the instance (a pbkdf2 hash cannot be sent)."""
    h = {"Host": host, "X-Maestro": "1", "Content-Type": "application/json"}
    tok = os.environ.get("MAESTRO_WEB_TOKEN", "").strip()
    if not tok:
        try:
            tok = (settings.instance_dir() / "web-token").read_text(encoding="utf-8").strip()
        except OSError:
            tok = ""
    if tok and not tok.startswith("pbkdf2_sha256$"):
        h["Authorization"] = "Bearer " + tok
    return h


def bureau_call(path: str, data: dict | None = None, timeout: float = 8) -> dict:
    """Call to the desk's local API."""
    import urllib.error
    import urllib.request
    base = desk_url()
    req = urllib.request.Request(base + path, data=None if data is None else json.dumps(data).encode(),
                                 headers=desk_headers(base.split("://", 1)[-1]))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error") or e.reason
        except (ValueError, OSError):
            msg = e.reason
        raise ValueError(i18n.t("core.desk_error", msg)) from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ValueError(i18n.t("core.desk_unreachable", base, e)) from None


def meeting_activity(m: dict) -> float:
    """Last activity of the user in the meeting (last message sent, else the opening), epoch seconds."""
    ats = [m.get("created")] + [t.get("at") for t in m.get("turns", []) if t.get("kind") in ("say", "conclude")]
    best = 0.0
    for a in ats:
        try:
            best = max(best, time.mktime(time.strptime(a, "%Y-%m-%d %H:%M:%S")))
        except (TypeError, ValueError):
            continue
    return best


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


def desk_push(action: str, kind: str, target: str, urgent: bool = False, note: str = "") -> str:
    """Queues a command for the desk (web/desk.py): the user's browser runs it within 2 s if it is open, otherwise it
    waits 15 min (then expires). Logged on the dispatch side (desk.jsonl)."""
    kind, target = (kind or "").strip().lower(), (target or "").strip()
    try:
        res = bureau_call("/api/desk/push", {"action": action, "kind": kind, "target": target, "urgent": bool(urgent), "note": note})
    except ValueError as e:
        desk_log(action=f"desk_{action}", kind=kind, target=target, status="refused", reason=str(e)[:200])
        raise
    desk_log(action=f"desk_{action}", kind=kind, target=target, status="queued", urgent=bool(urgent), id=res.get("id"),
             dup=bool(res.get("dup")))
    return res.get("id", "?") + (i18n.t("core.desk_already_waiting") if res.get("dup") else "")


def desk_show(kind: str, target: str, urgent: bool = False, note: str = "") -> str:
    """Shows the user a window of the desk. kind: meeting (meeting id) | task (id) | report (task id: its report) |
    file ("h:<path under ~/.dispatch/files>" or "<date>/<name>" of an attachment) | postit (note id n…) | mindmap (map id m…). urgent=false (default): quiet
    opening like an automatic one (the card goes into the box when the user is away or already has many cards, focus is
    never stolen); urgent=true: window brought to the front and centred, but never while the user is typing (the command
    waits). Read desk_view() first (already on screen? typing?). Max 10 commands / 10 min."""
    cid = desk_push("show", kind, target, urgent, note)
    return i18n.t("core.desk_show_queued", cid, kind, target, i18n.t("core.desk_mode_front") if urgent else i18n.t("core.desk_mode_quiet"))


def desk_close(kind: str, target: str) -> str:
    """Closes the window of a meeting / task / report / file / post-it / mind map on the user's desk (the meeting keeps running, only the
    window closes). Ignored if the user has the focus in it or is typing. To end a meeting: end_meeting."""
    cid = desk_push("close", kind, target)
    return i18n.t("core.desk_close_queued", cid, kind, target)


def desk_status() -> str:
    """Commands sent to the desk and their outcome (waiting, applied by which screen, ignored, expired)."""
    d = bureau_call("/api/desk")
    rows = [i18n.t("core.desk_status_waiting", c["id"], c["action"], c["kind"], c["target"], int(time.time() - c["at"]))
            for c in d.get("pending", [])]
    rows += [i18n.t("core.desk_status_row", c["id"], c["action"], c["kind"], c["target"], c["status"] + (f" ({c['by']})" if c.get("by") else ""))
             for c in d.get("done", [])]
    return "\n".join(rows) or i18n.t("core.desk_status_none")


POSTIT_ACTIONS = ("list", "read", "new", "edit", "delete")


def _postit_line(n: dict) -> str:
    who = i18n.t("core.postit_by_producer") if n.get("by") == "producer" else i18n.t("core.postit_by_user")
    at = time.strftime("%Y-%m-%d %H:%M", time.localtime((n.get("mt") or n.get("at") or 0) / 1000))
    return i18n.t("core.postit_row", n["id"], n.get("title") or "—", who, at, len(n.get("body") or ""))


def postit(action: str, id: str = "", title: str = "", body: str = "") -> str:
    """Post-its of the user's desk (« pense-bêtes »: short Markdown notes, e.g. a reference procedure with its commands
    in fenced code blocks, which the desk shows with a copy button). action: list (live notes: id, title, author, date,
    size) | read (id: title and full Markdown body) | new (title, body: creates it; returns its id n…; show it with
    desk_show("postit", id)) | edit (id, title and/or body: empty = unchanged; replaces the text, the desk shows it at
    once) | delete (id; the user can restore it for 7 days). The desk server applies it, you never write its files. Logged."""
    action = (action or "").strip().lower()
    nid = (id or "").strip()
    if action not in POSTIT_ACTIONS:
        raise ValueError(i18n.t("core.postit_action_unknown", ", ".join(POSTIT_ACTIONS)))
    if action == "list":
        live = [n for n in bureau_call("/api/postits").get("notes", []) if not n.get("gone")]
        return "\n".join(_postit_line(n) for n in live) or i18n.t("core.postit_none")
    if action == "new":
        res = bureau_call("/api/postits", {"ops": [{"op": "new", "title": title, "body": body, "by": "producer"}]})
        nid = (res.get("ids") or ["?"])[0]
        desk_log(action="postit_new", kind="postit", target=nid, status="applied", detail=title[:80])
        return i18n.t("core.postit_created", nid, title or "—")
    cur = next((n for n in bureau_call("/api/postits").get("notes", []) if n.get("id") == nid and not n.get("gone")), None)
    if not cur:
        raise ValueError(i18n.t("core.postit_unknown", repr(nid)))
    if action == "read":
        return f"# {cur.get('title') or '—'}\n{_postit_line(cur)}\n\n{cur.get('body') or ''}"
    if action == "edit":
        op = {"op": "edit", "id": nid, "mt": cur["mt"], "by": "producer"}
        if title:
            op["title"] = title
        if body:
            op["body"] = body
        if len(op) == 4:
            raise ValueError(i18n.t("core.postit_nothing_to_edit"))
        bureau_call("/api/postits", {"ops": [op]})
        desk_log(action="postit_edit", kind="postit", target=nid, status="applied", detail=(title or cur.get("title") or "")[:80])
        return i18n.t("core.postit_edited", nid)
    bureau_call("/api/postits", {"ops": [{"op": "del", "id": nid}]})
    desk_log(action="postit_delete", kind="postit", target=nid, status="applied", detail=(cur.get("title") or "")[:80])
    return i18n.t("core.postit_deleted", nid)


MINDMAP_ACTIONS = ("list", "read", "new", "propose", "withdraw")


def _mindmap_outline(m: dict) -> str:
    nodes = m.get("nodes", {})
    out = []

    def walk(nid, depth):
        n = nodes.get(nid)
        if n:
            out.append("  " * depth + f"- {n.get('text') or '…'} [{nid}]")
            for c in n.get("children", []):
                walk(c, depth + 1)
    walk(m.get("rootId"), 0)
    return "\n".join(out)


def _mindmap_live(mid: str) -> dict:
    import urllib.parse
    try:
        m = bureau_call("/api/mindmaps?id=" + urllib.parse.quote(mid)).get("map") or {}
    except ValueError:
        m = {}
    if not m or m.get("gone"):
        raise ValueError(i18n.t("core.mindmap_unknown", repr(mid)))
    return m


def mindmap(action: str, id: str = "", title: str = "", text: str = "", note: str = "", ops: str = "", pid: str = "") -> str:
    """Mind maps of the user's desk (docs/mindmap.md). Never changes an existing map: it proposes, the user accepts or
    refuses. action: list | read (id: indented list, each idea followed by [its id]) | new (title, text = indented list;
    direct creation, returns the id m…) | propose (id, note = one sentence, ops = JSON list of add / rename / move / del) |
    withdraw (id, pid: takes back one of its own proposals). Show one with desk_show("mindmap", id)."""
    if action not in MINDMAP_ACTIONS:
        raise ValueError(i18n.t("core.mindmap_action_unknown", ", ".join(MINDMAP_ACTIONS)))
    if action == "list":
        rows = [i18n.t("core.mindmap_row", s["id"], s.get("title") or "—", s.get("count", 0), s.get("pending", 0))
                for s in bureau_call("/api/mindmaps").get("maps", []) if not s.get("gone")]
        return "\n".join(rows) or i18n.t("core.mindmap_none")
    if action == "new":
        if not (title.strip() or text.strip()):
            raise ValueError(i18n.t("core.mindmap_need", "title / text"))
        res = bureau_call("/api/mindmaps", {"ops": [{"op": "new", "title": title, "text": text, "by": "producer"}]})
        mid = res["ids"][0]
        name = (res.get("map") or {}).get("nodes", {}).get((res.get("map") or {}).get("rootId"), {}).get("text") or title
        desk_log(action="mindmap_new", kind="mindmap", target=mid, status="applied", detail=name[:80])
        return i18n.t("core.mindmap_created", mid, name or "—")
    m = _mindmap_live(id)
    mid = m["id"]
    if action == "read":
        pend = "".join(f"\n[{p['pid']}] {p.get('note', '')}" for p in m.get("pending", []))
        return _mindmap_outline(m) + (("\n\n" + i18n.t("core.mindmap_row", mid, "", len(m["nodes"]), len(m["pending"])) + pend) if pend else "")
    if action == "propose":
        if not note.strip() or not ops.strip():
            raise ValueError(i18n.t("core.mindmap_need", "note, ops"))
        try:
            lst = json.loads(ops) if isinstance(ops, str) else ops
        except ValueError as e:
            raise ValueError(i18n.t("core.mindmap_ops_invalid", e)) from None
        if not isinstance(lst, list):
            raise ValueError(i18n.t("core.mindmap_ops_invalid", "not a list"))
        res = bureau_call("/api/mindmaps", {"ops": [{"op": "propose", "id": mid, "note": note, "ops": lst, "by": "producer"}]})
        pids = res.get("pids") or ["?"]
        desk_log(action="mindmap_propose", kind="mindmap", target=mid, status="applied", detail=note[:80], pid=pids[0])
        return i18n.t("core.mindmap_proposed", mid, pids[0])
    if not pid.strip():
        raise ValueError(i18n.t("core.mindmap_need", "pid"))
    bureau_call("/api/mindmaps", {"ops": [{"op": "withdraw", "id": mid, "pid": pid.strip(), "by": "producer"}]})
    desk_log(action="mindmap_withdraw", kind="mindmap", target=mid, status="applied", detail=pid.strip())
    return i18n.t("core.mindmap_withdrawn", mid, pid.strip())


# Functions callable by the shell's generic `extra` tool: the tools, plus those
# added here without a dedicated MCP tool (a new dedicated tool requires a Reconnect).
TOOLS = {f.__name__: f for f in (list_projects, register_machine, set_machine_account, register_project, run_task,
                                 follow_up, tasks, task_result, cancel_task, dismiss_question, open_meeting, meeting_add, meeting_archive,
                                 meetings, end_meeting, desk_view, box_arrange, desk_show, desk_close, desk_status, postit, mindmap, decision, twins, budget, slip_flush)}
