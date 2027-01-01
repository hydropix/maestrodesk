# Configuration

Parent: [architecture](architecture.md). Installation: [install](install.md).

Settings are declared once, in the table `SETTINGS` of `dispatch/settings.py`. The dispatch engine, the desk,
the events service and the hooks all read them through that table. `python3 ~/dispatch/settings.py` prints
every effective value and where it comes from; `maestro doctor` uses the same data.

## Precedence

First match wins:

1. the dispatch registry `config.json` (`~/.dispatch/config.json`), written at runtime by the Producer's tools;
2. the environment variable of the setting;
3. the instance file `$MAESTRO_INSTANCE/config.json` (default `~/maestro-instance/config.json`);
4. the default of the table.

Notes:

- A list setting (`twins`, `modules`, `tailscale_users`, `user_aliases`) given as an environment string is
  either comma-separated (`modules`, `user_aliases`) or a JSON array (`twins`, `tailscale_users`).
- `screen_urls` and `speak_words` given as environment strings are JSON objects.
- An empty environment variable is ignored (the next source applies).
- `MAESTRO_INSTANCE` itself is read before any setting. It is not in the table.

## Settings

| Key | Environment variable | Default | Meaning |
|---|---|---|---|
| `maestro_account` | `MAESTRO_ACCOUNT` | `main` | Label of the Claude account used by the host (the Producer). Machines on the same account share its quota; this account is the *priority* account of the quota rule |
| `twins` | `MAESTRO_TWINS` | `[]` | Groups of twin projects used to reroute a task when one account's quota is tight, e.g. `[["research-gpu", "research-home"]]`. Empty = no rerouting |
| `push_subject` | `MAESTRO_PUSH_SUBJECT` | empty | Contact for Web Push (VAPID subject, `https://…` or `mailto:…`; Apple requires one). Empty = push notifications off |
| `public_url` | `MAESTRO_PUBLIC_URL` | empty | Public https address of the desk, shown in hints (microphone and notifications need https). Empty = no hint |
| `docs_url` | `MAESTRO_DOCS_URL` | empty | Base URL of the documentation linked from the desk. Empty = no link |
| `cf_proxy` | `MAESTRO_CF_PROXY` | empty | Network (CIDR) of the Cloudflare tunnel bridge. Requests from it are located by `CF-Connecting-IP`. Empty = no Cloudflare tunnel |
| `presence_move_minutes` | `MAESTRO_PRESENCE_MOVE_MINUTES` | `15` | Module `presence`: minutes the user must keep being seen at the other known place before the move is believed. `0` = at once. See [presence](../modules/presence/README.md#move-from-one-place-to-the-other) |
| `modules` | `MAESTRO_MODULES` | `[]` | Modules to switch on or off, applied in order on top of each module's default: `id` or `+id` = on, `-id` = off, `all`, `none`. Environment form: comma-separated, e.g. `presence,voice,-aside`. See [modules](modules.md#discovery-and-activation) |
| `screen_urls` | `MAESTRO_SCREEN_URLS` | `{}` | Module `screen`: `{machine: address}` of the web page that shows the screen of each PC, shown in a card of the desk, e.g. `{"pc-a": "https://screen.example.com/"}` (env: JSON). Adds the origin of the address to the desk page's `frame-src`; needs https, another origin than the desk, and `public_url`. [Module `screen`](../modules/screen/README.md#settings). `screen_window` no longer exists (ignored, 2026-12-23) |
| `screen_clipboard` | `MAESTRO_SCREEN_CLIPBOARD` | `[]` | Module `screen`: machines whose clipboard follows Ctrl+C, Ctrl+X and Ctrl+V of their screen card, e.g. `["pc-a"]`. Needs a helper on each PC and `web_auth` `cloudflare-access`. [Clipboard](../modules/screen/clip.md) |
| `web_auth` | `MAESTRO_WEB_AUTH` | `none` | Desk authentication: comma-separated modes, any one is enough: `none`, `token`, `cloudflare-access`, `tailscale`. `none` is accepted only when the desk listens on a loopback address. See [SECURITY](../SECURITY.md) |
| `cf_access_team` | `MAESTRO_CF_ACCESS_TEAM` | empty | Cloudflare Access team name or domain (`myteam` or `myteam.cloudflareaccess.com`), for `cloudflare-access` |
| `cf_access_aud` | `MAESTRO_CF_ACCESS_AUD` | empty | Audience (AUD) tag of the Cloudflare Access application, for `cloudflare-access` |
| `tailscale_users` | `MAESTRO_TAILSCALE_USERS` | `[]` | Tailscale login names allowed by `tailscale`, e.g. `["alice@example.com"]`. Empty = any user the local `tailscaled` can identify (your tailnet and nodes shared with you) |
| `default_permission_mode` | `MAESTRO_DEFAULT_PERMISSION_MODE` | `auto` | Claude Code permission mode of a project registered without one (`auto`, `acceptEdits`, `default`, `plan`…). `auto` lets unattended workers run tools; stricter modes may stop a task on a prompt |
| `lang` | `MAESTRO_LANG` | `en` | Language of the texts the engine writes (`en`, `fr`, or any [language added](i18n.md#adding-a-language); unknown = English): engine messages and desk (`i18n/<lang>.json`), protocol markers it writes (`FILE:` / `FICHIER:`, `[event]` / `[événement]`…; both forms are always read), worker and meeting prompts (`prompts/worker/<lang>.md`). See [i18n](i18n.md) |
| `worker_lang` | `MAESTRO_WORKER_LANG` | empty | Language of the worker and meeting prompts (and of the markers workers are told to write) when it differs from `lang`. Empty = `lang` |
| `user_title` | `MAESTRO_USER_TITLE` | `Director` | Persona: how prompts, the session hook, engine messages and the desk name the human user (`{user}` in the catalogues). See [i18n](i18n.md#titles-persona) |
| `assistant_title` | `MAESTRO_ASSISTANT_TITLE` | `Producer` | Persona: how prompts, engine messages and the desk name the dispatching Claude session (`{assistant}`; the desk's console title is it in capitals) |
| `desk_url` | `MAESTRO_DESK_URL` | empty | Base URL of the desk's local API for the Producer's desk tools, e.g. `http://127.0.0.1:8740`. Empty = loopback on `MAESTRO_WEB_PORT` (default 8740); set it when the desk listens only on another address (`MAESTRO_WEB_BIND`). See [desk-tools](desk-tools.md#reaching-the-desk-setting-desk_url) |
| `user_aliases` | `MAESTRO_USER_ALIASES` | `[]` | Other words for the user, accepted in event conditions (`<alias> at …`, next to `director` and `user_title`) and recognised in task titles (`Request from <alias>: …`). Environment form: comma-separated |
| `follow_cost_guard` | `MAESTRO_FOLLOW_COST_GUARD` | `150000` | Context (tokens) from which the Producer's `follow_up` is refused when it would lose the prompt cache (last call older than `prompt_cache_ttl`, or another exact model, 5.5 → 5.6 included); `confirm_cost=true` launches it anyway. Automatic relaunches are never refused. `0` = off. See [tasks](tasks.md) |
| `follow_cost_switch` | `MAESTRO_FOLLOW_COST_SWITCH` | `50000` | Context (tokens) from which the Producer's `follow_up` that changes model is refused even within `prompt_cache_ttl` (the cache is per exact model); `confirm_cost=true` launches it anyway. `0` = off. See [tasks](tasks.md) |
| `follow_cost_max` | `MAESTRO_FOLLOW_COST_MAX` | `250000` | Context (tokens) above which the Producer's `follow_up` is refused even with a warm cache and the same model; advice: a new `run_task` with a summary; `confirm_cost=true` launches it anyway. `0` = off. See [tasks](tasks.md) |
| `prompt_cache_ttl` | `MAESTRO_PROMPT_CACHE_TTL` | `3600` | Lifetime (seconds) of the workers' prompt cache (Claude Code writes a 1 h cache). Used by the `follow_up` cost warnings and by `follow_cost_guard` |
| `speak_lang` | `MAESTRO_SPEAK_LANG` | empty | [Module `speak`](../modules/speak/README.md#language-of-the-voice): language of the voice (`en`, `fr`). Empty = `lang`, or that of the only voice installed |
| `speak_reply_wait` | `MAESTRO_SPEAK_REPLY_WAIT` | `3` | Module `speak`, [answer out loud](../modules/speak/reply.md): seconds the microphone stays open after a spoken question when nobody speaks, counted from the end of its opening sound (1 to 30); 0 = never opens by itself |
| `speak_reply_pause` | `MAESTRO_SPEAK_REPLY_PAUSE` | `1.5` | Same: seconds of silence that end the answer (0.5 to 10) |
| `speak_words` | `MAESTRO_SPEAK_WORDS` | `{}` | Module `speak`: pronunciations `{written: said}`, by language if wanted (env: JSON) |
| `update_check_hours` | `MAESTRO_UPDATE_CHECK_HOURS` | `12` | Hours between two checks of the desk for a newer engine on GitHub: one request to `api.github.com` with the installed commit, the repository and the branch. `0` = off, no request. See [update-check](update-check.md) |
| `ci_watch` | `MAESTRO_CI_WATCH` | empty | Public GitHub repository whose CI is watched, `owner/name` or `owner/name@branch`: the Producer is woken once when it stays red. Empty = off, no request. See [ci-watch](ci-watch.md) |
| `ci_watch_minutes` | `MAESTRO_CI_WATCH_MINUTES` | `10` | Minutes between two requests of `ci_watch`, 5 at least |
| `ci_watch_red_minutes` | `MAESTRO_CI_WATCH_RED_MINUTES` | `20` | Minutes of red before the Producer is woken |
| `memory_warn_gb` | `MAESTRO_MEMORY_WARN_GB` | `8` | Reservable memory (GB) of a PC under which a task starts with a warning. A machine's own value in the registry wins. `0` = off. See [memory](memory.md) |
| `memory_model_gb` | `MAESTRO_MEMORY_MODEL_GB` | `16` | Reservable memory (GB) of a PC under which a task declared `loads_model` is refused. A machine's own value in the registry wins. `0` = off. See [memory](memory.md) |
| `secret_paths` | `MAESTRO_SECRET_PATHS` (JSON) | `[]` | Keys and credentials of this installation: not readable by the file tools of tasks, never served by the desk, on top of the built-in list. A list in the registry replaces the instance's, without merging. Format: [guards](guards.md#secret_paths) |
| `quota_mode` | `MAESTRO_QUOTA_MODE` | `levels` | What decides a task's start under the quota rule: `levels` (fixed thresholds; budget computed and shown only) or `budget` (estimated cost must fit in the account's budget). See [quota-budget](quota-budget.md#decision-quota_route) |
| `quota_week_ratio` | `MAESTRO_QUOTA_WEEK_RATIO` | `0.11` | Weekly points per point of the 5 h window, used until learnt from `quota-history.jsonl`. See [quota-budget](quota-budget.md#ratio-weekly--5-h-r) |
| `quota_producer_reserve` | `MAESTRO_QUOTA_PRODUCER_RESERVE` | `5` | Points of the 5 h window of the Producer's account kept out of the task budget, below the hard limit's block threshold (fixed reserve) |
| `quota_reserve_mode` | `MAESTRO_QUOTA_RESERVE_MODE` | `fixed` | Reserve of the Producer on its 5 h window: `fixed` (ceiling 85 %, tight from 75 %; `quota_producer_reserve` in budget mode) or `adaptive` (measured consumption until the reset + margin). See [quota-budget](quota-budget.md#adaptive-reserve) |
| `quota_reserve_floor` | `MAESTRO_QUOTA_RESERVE_FLOOR` | `4` | Smallest adaptive reserve, 5 h points |
| `quota_reserve_max` | `MAESTRO_QUOTA_RESERVE_MAX` | `15` | Largest adaptive reserve, 5 h points (15 = never stricter than the fixed ceiling) |
| `quota_reserve_pct` | `MAESTRO_QUOTA_RESERVE_PCT` | `90` | Percentile (50–99.9) of the consumption outside tasks covered by the adaptive reserve |
| `quota_reserve_days` | `MAESTRO_QUOTA_RESERVE_DAYS` | `14` | Days of `quota-history.jsonl` over which that consumption is measured |
| `subagent_model` | `MAESTRO_SUBAGENT_MODEL` | `sonnet` | `CLAUDE_CODE_SUBAGENT_MODEL` of every task: model of a sub-agent started without a model and without a model in its definition (`general-purpose`). Empty (registry or instance file) = the lead's model. See [tasks](subagents.md#sub-agents-of-a-task) |
| `nudge_turns` | `MAESTRO_NUDGE_TURNS` | `80` | Main-session turns of a running task without any sub-agent after which `maestro-events` injects one reminder to delegate or write progress notes. `0` = off. See [tasks](subagents.md#delegation-signals) |
| `chain_follow_max` | `MAESTRO_CHAIN_FOLLOW_MAX` | `10` | Follow-ups in one chain from which the `follow_up` answer advises the Producer to start afresh with a brief (never refused). `0` = off |
| `chain_compact_max` | `MAESTRO_CHAIN_COMPACT_MAX` | `2` | Context compactions in one chain from which the `follow_up` answer gives the same advice. `0` = off |
| `unreachable_fail_minutes` | `MAESTRO_UNREACHABLE_FAIL_MINUTES` | `10` | Minutes a worker PC may stay unreachable (metrics probe offline, SSH port closed) before `maestro-events` fails its running tasks. A machine's own `unreachable_minutes` in the registry wins (e.g. a PC that sleeps often). `0` = off. See [tasks](tasks.md#unreachable-machine) |

Keys read from `~/.dispatch/config.json` by the quota rule, not in the table: `quota_survival` (default `95`, %:
cut running tasks) and `quota_survival_start` (default `90`, %: no new task; `0` disables it), for the 5 h window
of the Producer's account; `quota_survival_7d` and `quota_survival_start_7d` for its 7-day window (default: the
value of the 5 h key). See [quota](quota.md#alerts-and-hard-limit). Per account in `quota_accounts.<account>`:
`week_ratio` and `plan_since`, and `quota_task_points` ([quota-budget](quota-budget.md)). Items `freeze` (account
frozen until a reset) and `quota_override` live in `open-loops.json`. See [architecture](architecture.md#data-on-the-host).

## Other environment variables

These are read directly, not through the table. Most are set by the unit files; you rarely need to change them.

| Variable | Default | Meaning |
|---|---|---|
| `MAESTRO_INSTANCE` | `~/maestro-instance` | Instance folder (see below) |
| `MAESTRO_WEB_BIND` | `127.0.0.1` | Address(es) the desk listens on, comma-separated |
| `MAESTRO_WEB_PORT` | `8740` | Port of the desk |
| `MAESTRO_WEB_TOKEN` | — | Desk secret for `web_auth token` (a plain secret or its hash). Otherwise the file `web-token` of the instance is read |
| `MAESTRO_WEB_INSECURE_NO_AUTH` | — | `1` lets the desk start on a non-loopback address without authentication (also `--insecure-no-auth`). Do not use it outside a closed test network |
| `MAESTRO_MODULES_DIR` | `modules/` next to `dispatch/` | Engine modules folder |
| `MAESTRO_MODULES_PATH` | — | Extra module folders, separated by `os.pathsep` (tests, development) |
| `MAESTRO_SESSION_RESET` | `off` | Session reset of the desk: `off`, `manual` (only on request, `POST /api/session/reset`), `auto` (also by the automatic rule). The desk has no control for it ([session cleanup](session-cleanup.md#what-the-desk-shows)) |
| `MAESTRO_STT_URL` | — | Address of the speech service for the `voice` module; the desk unit sets it to `http://127.0.0.1:8741` when dictation is installed |
| `MAESTRO_QUIET_HOURS` | `22-8` | Hours without notifications (`events.env`, `loops.env`) nor spoken announcements of the module `speak` (`web.env`): each unit reads its own `env/<unit>.env`. Same hour twice (`0-0`): no quiet hours |
| `MAESTRO_SPEAK_URL` | `http://127.0.0.1:8742` | Address of the voice of the module `speak`; loopback only |
| `MAESTRO_FFMPEG` | `ffmpeg` in `PATH` | Path of `ffmpeg`, for video thumbnails |
| `MAESTRO_TMUX_SOCKET` | `maestro` | tmux socket name of the Producer session |
| `MAESTRO_ENGINE` | the clone | Engine folder used by `bin/maestro` and the tests |
| `MAESTRO_CLAUDE` | `claude` in `PATH`, else `~/.local/bin/claude` | Path of the Claude Code binary used by the desk |
| `MAESTRO_LIEUX_FILE` | `$MAESTRO_INSTANCE/lieux.json` | Place table of the `presence` module |
| `MAESTRO_UPDATE_API` | `https://api.github.com` | Base URL of the update check ([update-check](update-check.md)); tests point it to a fake server |

## Instance folder

The instance holds everything that belongs to one installation: settings, the Producer's own prompt and private
modules. The engine stays generic. Start from the template:

```sh
cp -r ~/src/maestrodesk/instance-example ~/maestro-instance
```

| Path in the instance | Role |
|---|---|
| `config.json` | Settings (table above). Keys not listed keep their default |
| `install.conf` | Installation choices written by `install.sh` (`MODE`, `SERVICE_USER`, `SANDBOX`, `VOICE`, `SPEAK`, `ON_FAILURE`, `CLAUDE_MODEL`, `CLAUDE_EFFORT`, `REMOTE_CONTROL`). Read or changed with `maestro conf`; applied by `maestro units` |
| `env/<unit>.env` | Extra environment for one unit (`maestro.env`, `web.env`, `events.env`, `quota.env`, `metrics.env`, `health.env`, `loops.env`, `hygiene.env`, `voice.env`, `speak.env`). Loaded with `EnvironmentFile=-`, so a missing file is not an error. Keep secrets here, mode 600 |
| `producer.md` | Optional sections laid over the engine's `prompts/producer.md`. A section is the text before the first `## ` line, or one `## ` heading and its text; an instance section replaces the engine section with the same heading; a new heading is appended |
| `prompts/worker/<lang>.md` | Optional slots that override those of the engine's `prompts/worker/<lang>.md` (`<!-- slot: name -->` lines, e.g. `model_rule`) |
| `prompts/desk/<lang>.md` | Optional slots that override those of the engine's `prompts/desk/<lang>.md` (`chat_brief`, `ask_system`, `aside_system`…) |
| `prompts/worker.d/*.md` | Optional fragments appended, in name order, to the preamble of every new worker task |
| `web-token` | Desk secret for `web_auth token` (mode 600), or its hash (`python3 ~/web/auth.py hash`). Never commit it |
| `lieux.json` | Place table of the `presence` module (template: `modules/presence/lieux.example.json`) |
| `modules/<id>/` | Private modules ([modules](modules.md#shipped-modules)) |

The instance is not part of the repository. Keep it out of public repositories: it holds paths, host names,
addresses and account settings.

Prompts are assembled with `python3 ~/dispatch/prompts.py producer`. The generated Producer prompt
(`~/maestro/CLAUDE.md`) is written once, when missing, and kept afterwards.
