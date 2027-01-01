"""Typed engine settings: one table, read by dispatch, the web desk, events and hooks.

Pure module (stdlib only, no fcntl): importable on any OS and testable on its own.

Where a value comes from, first match wins:
  1. the dispatch registry `config.json` passed as `cfg` (keys written at runtime by the Producer's tools,
     e.g. `twins`, `maestro_account`);
  2. an environment variable (the setting's own name, then its legacy names);
  3. the instance file `$MAESTRO_INSTANCE/config.json` (default `~/maestro-instance/config.json`);
  4. the neutral default of the table.

`python3 settings.py` prints the effective values (used by `maestro doctor`, lot 7).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import NamedTuple


def instance_dir() -> Path:
    """Instance folder: private settings, prompts and modules of one installation (engine stays generic)."""
    return Path(os.environ.get("MAESTRO_INSTANCE") or Path.home() / "maestro-instance").expanduser()


class Setting(NamedTuple):  # NamedTuple, not dataclass: works when loaded by path without sys.modules
    key: str
    type: type
    default: object
    env: tuple[str, ...]
    doc: str


SETTINGS: tuple[Setting, ...] = (
    Setting("maestro_account", str, "main", ("MAESTRO_ACCOUNT",),
            "Label of the Claude account used by the Producer's own machine (the host). Machines on the same "
            "account share its quota; this account is the 'priority' one of the quota rule."),
    Setting("twins", list, [], ("MAESTRO_TWINS",),
            "Twin project groups used to reroute a task when one account's quota is tight, "
            "e.g. [[\"research-gpu\", \"research-home\"]]. Empty = no rerouting."),
    Setting("push_subject", str, "", ("MAESTRO_PUSH_SUBJECT",),
            "VAPID contact for Web Push (https URL or mailto:), required by Apple. Empty = push notifications off."),
    Setting("public_url", str, "", ("MAESTRO_PUBLIC_URL",),
            "Public https address of the desk, shown in hints (microphone, notifications need https). Empty = no hint."),
    Setting("docs_url", str, "", ("MAESTRO_DOCS_URL",),
            "Base URL of the documentation linked from the desk. Empty = no link."),
    Setting("cf_proxy", str, "", ("MAESTRO_CF_PROXY",),
            "Network (CIDR) of the Cloudflare tunnel bridge: requests from it are located by CF-Connecting-IP. "
            "Empty = no Cloudflare tunnel."),
    Setting("presence_move_minutes", float, 15, ("MAESTRO_PRESENCE_MOVE_MINUTES",),
            "Module presence: minutes the user must keep being seen at another known place before the move is believed (a "
            "VPN that goes out through the other place looks like a move). 0 = at once (modules/presence/README.md)."),
    Setting("modules", list, [], ("MAESTRO_MODULES",),
            "Optional modules to switch on or off, applied in order to each module's default: \"id\" or \"+id\" = on, "
            "\"-id\" = off, \"all\" / \"none\". Env form is comma-separated, e.g. presence,voice,-aside "
            "(dispatch/modules.py)."),
    Setting("screen_urls", dict, {}, ("MAESTRO_SCREEN_URLS",),
            "Module screen: address of the web page that shows the screen of each PC, by machine name of the registry, e.g. "
            "{\"pc-a\": \"https://screen.example.com/\"}. Shown in a card of the desk: its origin is allowed in the desk's "
            "frame-src; needs https, another origin than the desk, and public_url. Not an access control "
            "(modules/screen/README.md). Empty = no action."),
    Setting("screen_clipboard", list, [], ("MAESTRO_SCREEN_CLIPBOARD",),
            "Module screen: machines of screen_urls whose clipboard follows Ctrl+C, Ctrl+X and Ctrl+V of their screen card, e.g. "
            "[\"pc-a\"]. Needs the helper of tools/desk-clip on each of them, the script of the page of the tool and web_auth "
            "cloudflare-access (modules/screen/clip.md). Empty = off."),
    Setting("web_auth", str, "none", ("MAESTRO_WEB_AUTH",),
            "Desk authentication, comma-separated modes, any one suffices: none | token | cloudflare-access | "
            "tailscale. 'none' is accepted only when the desk listens on loopback addresses (web/auth.py)."),
    Setting("cf_access_team", str, "", ("MAESTRO_CF_ACCESS_TEAM",),
            "Cloudflare Access team name or domain (e.g. myteam or myteam.cloudflareaccess.com), "
            "for web_auth cloudflare-access."),
    Setting("cf_access_aud", str, "", ("MAESTRO_CF_ACCESS_AUD",),
            "Application Audience (AUD) tag of the Cloudflare Access application, for web_auth cloudflare-access."),
    Setting("tailscale_users", list, [], ("MAESTRO_TAILSCALE_USERS",),
            "Tailscale login names allowed by web_auth tailscale, e.g. [\"alice@example.com\"]. "
            "Empty = any user the local tailscaled can identify (your tailnet and nodes shared with you)."),
    Setting("default_permission_mode", str, "auto", ("MAESTRO_DEFAULT_PERMISSION_MODE",),
            "Claude Code permission mode of a project registered without one (auto, acceptEdits, default, plan...). "
            "'auto' lets unattended `claude -p` workers run tools; stricter modes may stop a task on a prompt."),
    Setting("lang", str, "en", ("MAESTRO_LANG",),
            "Language of the texts the engine writes (en | fr, or any i18n/<lang>.json): engine and desk texts (dispatch/i18n.py, "
            "i18n/<lang>.json), protocol markers it writes (FILE: / FICHIER:...), worker and meeting prompts "
            "(prompts/worker/<lang>.md)."),
    Setting("worker_lang", str, "", ("MAESTRO_WORKER_LANG",),
            "Language of the worker and meeting prompts when it differs from lang. Empty = lang."),
    Setting("user_title", str, "Director", ("MAESTRO_USER_TITLE",),
            "Persona: how prompts, the session hook, engine messages and the desk name the human user "
            "({user} in the catalogues)."),
    Setting("assistant_title", str, "Producer", ("MAESTRO_ASSISTANT_TITLE",),
            "Persona: how prompts, engine messages and the desk name the dispatching Claude session "
            "({assistant} in the catalogues; the desk's console title is it in capitals)."),
    Setting("desk_url", str, "", ("MAESTRO_DESK_URL",),
            "Base URL of the desk's local API, used by the Producer's desk tools (end_meeting, box_arrange, desk_show…), "
            "e.g. http://127.0.0.1:8740. Empty = loopback address on MAESTRO_WEB_PORT (default 8740): set it when the "
            "desk listens only on another address (MAESTRO_WEB_BIND). Must be an address the desk accepts as Host."),
    Setting("user_aliases", list, [], ("MAESTRO_USER_ALIASES",),
            "Other words for the user, accepted in event conditions (`<alias> at|on ...`, next to `director` and "
            "user_title) and recognised in task titles (\"Request from <alias>: ...\"), e.g. a first name used in "
            "older registry items. Env form is comma-separated."),
    Setting("speak_lang", str, "", ("MAESTRO_SPEAK_LANG",),
            "Module speak: language of the voice (en | fr). Empty = lang, or the language of the only voice installed "
            "(modules/speak/voice_lang.py). After a change: modules/speak/install.sh, then restart maestro-speak."),
    Setting("speak_words", dict, {}, ("MAESTRO_SPEAK_WORDS",),
            "Module speak: pronunciations, {written: said}, e.g. {\"homelab\": \"home lab\"}. Whole words; an entry with a "
            "capital letter only matches as written. For one language only: {\"en\": {written: said}}. Env form is a JSON object."),
    Setting("speak_reply_wait", float, 3, ("MAESTRO_SPEAK_REPLY_WAIT",),
            "Module speak: seconds the microphone stays open after a spoken question when nobody speaks "
            "(modules/speak/reply.md), 1 to 30. 0 = the microphone never opens by itself."),
    Setting("speak_reply_pause", float, 1.5, ("MAESTRO_SPEAK_REPLY_PAUSE",),
            "Module speak: seconds of silence that end an answer dictated after a spoken question, 0.5 to 10."),
    Setting("update_check_hours", int, 12, ("MAESTRO_UPDATE_CHECK_HOURS",),
            "Hours between two checks of the desk for a newer engine on GitHub (web/update_check.py): one request to "
            "api.github.com carrying the installed commit, the repository and the branch. 0 = off, no request."),
    Setting("ci_watch", str, "", ("MAESTRO_CI_WATCH",),
            "Public GitHub repository whose CI maestro-events watches, \"owner/name\" (branch main) or \"owner/name@branch\": the "
            "Producer is woken once when it stays red (docs/ci-watch.md). Empty = off, no request."),
    Setting("ci_watch_minutes", float, 10, ("MAESTRO_CI_WATCH_MINUTES",),
            "Minutes between two requests of ci_watch to api.github.com, 5 at least."),
    Setting("ci_watch_red_minutes", float, 20, ("MAESTRO_CI_WATCH_RED_MINUTES",),
            "Minutes the CI watched by ci_watch must have been red before the Producer is woken: time for whoever pushed to repair it."),
    Setting("follow_cost_guard", int, 150_000, ("MAESTRO_FOLLOW_COST_GUARD",),
            "Context (tokens) from which the Producer's follow_up is refused when it would lose the prompt cache "
            "(last call older than prompt_cache_ttl, or another exact model): the first turn rewrites the whole context "
            "cold. confirm_cost=true launches it anyway. Automatic relaunches are never refused. 0 = off."),
    Setting("follow_cost_switch", int, 50_000, ("MAESTRO_FOLLOW_COST_SWITCH",),
            "Context (tokens) from which the Producer's follow_up that changes model is refused even when the last "
            "call is within prompt_cache_ttl (the cache is per exact model, the new one re-reads everything cold). "
            "confirm_cost=true launches it anyway. 0 = off."),
    Setting("follow_cost_max", int, 250_000, ("MAESTRO_FOLLOW_COST_MAX",),
            "Context (tokens) above which the Producer's follow_up is refused even with a warm cache and the same "
            "model (every turn re-reads it): prefer a new run_task with a summary. confirm_cost=true launches it "
            "anyway. 0 = off."),
    Setting("prompt_cache_ttl", int, 3600, ("MAESTRO_PROMPT_CACHE_TTL",),
            "Lifetime (seconds) of the workers' prompt cache (Claude Code writes a 1 h cache): past it, a resumed "
            "session is re-read cold. Used by the follow_up cost warnings and by follow_cost_guard."),
    Setting("subagent_model", str, "sonnet", ("MAESTRO_SUBAGENT_MODEL",),
            "Model of a worker's sub-agents started without a model and without a model in their definition "
            "(CLAUDE_CODE_SUBAGENT_MODEL of the task: general-purpose). Empty (registry or instance file; an empty "
            "environment variable is ignored) = the lead's model."),
    Setting("nudge_turns", int, 80, ("MAESTRO_NUDGE_TURNS",),
            "Main-session turns of a running task without any sub-agent after which maestro-events injects one "
            "short reminder to delegate or to write progress notes (docs/subagents.md#delegation-signals). 0 = off."),
    Setting("chain_follow_max", int, 10, ("MAESTRO_CHAIN_FOLLOW_MAX",),
            "Follow-ups in one chain from which the Producer's follow_up answer advises a fresh start with a "
            "brief (never refused). 0 = off."),
    Setting("chain_compact_max", int, 2, ("MAESTRO_CHAIN_COMPACT_MAX",),
            "Context compactions in one chain from which the Producer's follow_up answer advises a fresh start "
            "with a brief (never refused). 0 = off."),
    Setting("unreachable_fail_minutes", float, 10, ("MAESTRO_UNREACHABLE_FAIL_MINUTES",),
            "Minutes a worker PC may stay unreachable (metrics probe offline, SSH port closed) before maestro-events "
            "fails its running tasks (docs/tasks.md#unreachable-machine). A machine's own `unreachable_minutes` in "
            "the registry wins. 0 = off."),
    Setting("memory_warn_gb", float, 8, ("MAESTRO_MEMORY_WARN_GB",),
            "Reservable memory (GB, commit) of a worker PC under which a task starts with a visible warning "
            "(docs/memory.md). A machine's own `memory_warn_gb` in the registry wins. 0 = off."),
    Setting("memory_model_gb", float, 16, ("MAESTRO_MEMORY_MODEL_GB",),
            "Reservable memory (GB, commit) of a worker PC under which a task declared `loads_model` is refused "
            "(docs/memory.md). A machine's own `memory_model_gb` in the registry wins. 0 = off."),
    Setting("secret_paths", list, [], ("MAESTRO_SECRET_PATHS",),
            "Keys and credentials of this installation, added to the built-in list (dispatch/guard.py, docs/guards.md): the "
            "file tools of a task cannot read them and the desk never serves them. \"~/x\" (home of each machine), \"/x\" "
            "(Linux) or \"C:\\\\x\" (Windows); * and ? allowed; a folder covers all it holds. Env form is a JSON list."),
    Setting("quota_mode", str, "levels", ("MAESTRO_QUOTA_MODE",),
            "What decides a task's start under the quota rule (docs/quota-budget.md): 'levels' = levels by fixed "
            "thresholds (the budget is computed and shown only); 'budget' = the task's estimated cost must fit in the "
            "account's budget. The hard limit, freezes and overrides apply in both modes."),
    Setting("quota_week_ratio", float, 0.11, ("MAESTRO_QUOTA_WEEK_RATIO",),
            "Weekly points spent per point of the 5 h window, used until it is learnt from quota-history.jsonl (3 "
            "windows of 5 h moved by 20 points or more). quota_accounts.<account>.week_ratio fixes it per account."),
    Setting("quota_producer_reserve", float, 5, ("MAESTRO_QUOTA_PRODUCER_RESERVE",),
            "Points of the 5 h window of the Producer's account kept out of the task budget, below the hard limit's "
            "block threshold (quota_survival_start)."),
    Setting("quota_reserve_mode", str, "fixed", ("MAESTRO_QUOTA_RESERVE_MODE",),
            "Reserve of the Producer on its 5 h window (docs/quota-budget.md#adaptive-reserve): 'fixed' = the fixed "
            "thresholds (ceiling 85 %, tight from 75 %; quota_producer_reserve in budget mode); 'adaptive' = the "
            "Producer's measured consumption until the reset, plus a margin, between quota_reserve_floor and "
            "quota_reserve_max. The adaptive reserve is computed and shown in both modes."),
    Setting("quota_reserve_floor", float, 4, ("MAESTRO_QUOTA_RESERVE_FLOOR",),
            "Smallest adaptive reserve of the Producer, in points of the 5 h window, even right before the reset."),
    Setting("quota_reserve_max", float, 15, ("MAESTRO_QUOTA_RESERVE_MAX",),
            "Largest adaptive reserve of the Producer, in points of the 5 h window (15 = never stricter than the fixed "
            "ceiling of 85 %)."),
    Setting("quota_reserve_pct", float, 90, ("MAESTRO_QUOTA_RESERVE_PCT",),
            "Percentile (50–99.9) of the Producer's consumption outside tasks over a span that the adaptive reserve "
            "covers."),
    Setting("quota_reserve_days", float, 14, ("MAESTRO_QUOTA_RESERVE_DAYS",),
            "Days of quota-history.jsonl over which the Producer's consumption outside tasks is measured."),
)
BY_KEY = {s.key: s for s in SETTINGS}
CSV_LISTS = {"modules", "user_aliases"}  # list settings also accepted as a comma-separated string

_cache: dict = {"path": None, "mtime": None, "data": {}}


def instance_config() -> dict:
    """$MAESTRO_INSTANCE/config.json, re-read when it changes; {} if absent or invalid."""
    p = instance_dir() / "config.json"
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return {}
    if _cache["path"] != p or _cache["mtime"] != mtime:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        _cache.update(path=p, mtime=mtime, data=data if isinstance(data, dict) else {})
    return _cache["data"]


def _coerce(s: Setting, value):
    if s.type is list:
        if isinstance(value, str):
            v = value.strip()
            if s.key in CSV_LISTS and not v.startswith("["):  # MAESTRO_MODULES=presence,voice
                value = [x.strip() for x in v.split(",") if x.strip()]
            else:
                value = json.loads(v) if v else []
        if not isinstance(value, list):
            raise ValueError(f"setting {s.key}: list expected")
        return value
    if s.type is dict:
        if isinstance(value, str):
            value = json.loads(value)
        if not isinstance(value, dict):
            raise ValueError(f"setting {s.key}: object expected")
        return value
    if s.type is bool and isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return s.type(value)


def source(key: str, cfg: dict | None = None) -> tuple[object, str]:
    """(value, origin) with origin = registry | env:<NAME> | instance | default."""
    s = BY_KEY[key]
    if cfg and key in cfg:
        return _coerce(s, cfg[key]), "registry"
    for name in s.env:
        v = os.environ.get(name)
        if v:
            return _coerce(s, v), f"env:{name}"
    inst = instance_config()
    if key in inst:
        return _coerce(s, inst[key]), "instance"
    return (s.type(s.default) if s.type in (list, dict) else s.default), "default"


def get(key: str, cfg: dict | None = None):
    """Effective value of a setting (see the module docstring for precedence)."""
    return source(key, cfg)[0]


def effective(cfg: dict | None = None) -> list[dict]:
    return [{"key": s.key, "value": v, "from": o, "doc": s.doc}
            for s in SETTINGS for v, o in [source(s.key, cfg)]]


if __name__ == "__main__":
    print(f"instance: {instance_dir()}")
    for row in effective():
        print(f"  {row['key']:16} = {json.dumps(row['value'], ensure_ascii=False):40} ({row['from']})")
    sys.exit(0)
