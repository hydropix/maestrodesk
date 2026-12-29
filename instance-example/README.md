# Instance folder (example)

An instance holds everything that belongs to one installation: settings, the Producer's own prompt,
private modules. The engine stays generic and reads the instance from `$MAESTRO_INSTANCE`
(default `~/maestro-instance`).

Start from this folder: `cp -r instance-example ~/maestro-instance`, then edit `config.json`.

## `config.json`

| Key | Default | Meaning |
|---|---|---|
| `maestro_account` | `main` | Label of the Claude account used by the Producer's machine. Machines with the same `account` share its quota; this one is the priority account of the quota rule. |
| `twins` | `[]` | Twin project groups for rerouting when an account's quota is tight, e.g. `[["research-gpu", "research-home"]]`. |
| `push_subject` | empty | VAPID contact for Web Push (`https://…` or `mailto:…`). Empty = push notifications off. |
| `public_url` | empty | Public https address of the desk, shown in hints (microphone and notifications need https). |
| `docs_url` | empty | Base URL of the documentation linked from the desk. |
| `cf_proxy` | empty | CIDR of the Cloudflare tunnel bridge, if the desk is reached through a Cloudflare tunnel. |
| `presence_move_minutes` | `15` | Module `presence`: minutes seen at the other known place before the move is believed; `0` = at once. |
| `web_auth` | `none` | Desk authentication, comma-separated, any one suffices: `none` (only when the desk listens on 127.0.0.1 / ::1), `token`, `cloudflare-access`, `tailscale`. The desk refuses to start on a non-local address without authentication. |
| `cf_access_team` | empty | Cloudflare Access team name (or `<team>.cloudflareaccess.com`), for `cloudflare-access`. |
| `cf_access_aud` | empty | Audience (AUD) tag of the Cloudflare Access application, for `cloudflare-access`. |
| `tailscale_users` | `[]` | Tailscale logins allowed by `tailscale`; empty = any user your tailscaled identifies. |
| `default_permission_mode` | `auto` | Claude Code permission mode of a project registered without one. |
| `lang` | `en` | Language of the texts the engine writes (`en`, `fr`): messages, desk, protocol markers, worker prompts. See [i18n](../docs/i18n.md). |
| `worker_lang` | empty | Language of the worker and meeting prompts, if different from `lang`. |
| `user_title` | `Director` | Persona: how prompts, the session hook, engine messages and the desk name you. |
| `assistant_title` | `Producer` | Persona: how prompts, engine messages and the desk name the dispatching Claude session. |
| `user_aliases` | `[]` | Other words for you, accepted in event conditions (`<alias> at home`) and recognised in task titles. |

## Prompts

- `producer.md` (optional): sections laid over the engine's `prompts/producer.md`. A section is the text before the
  first `## ` line, or one `## ` heading and what follows it; an instance section replaces the engine section with
  the same heading, a new heading is appended at the end. Assemble with `python3 ~/dispatch/prompts.py producer`.
- `prompts/worker/<lang>.md` (optional): slots overriding those of the engine's `prompts/worker/<lang>.md`
  (`<!-- slot: name -->` lines; e.g. `model_rule`, the model choice rule given to workers and meetings).
- `prompts/worker.d/*.md` (optional): fragments appended, in name order, to the preamble of every new worker task.

Token mode: put the secret (or its hash, `python3 ~/web/auth.py hash`) in `web-token` in this folder
(`chmod 600`), or set `MAESTRO_WEB_TOKEN`. Never commit it. The session cookie is `Secure`: serve the
desk over https (reverse proxy, `tailscale serve`, tunnel) or on localhost.

Precedence, first match wins: the dispatch registry (`~/.dispatch/config.json`, written at runtime),
an environment variable (`MAESTRO_ACCOUNT`, `MAESTRO_TWINS`, `MAESTRO_PUSH_SUBJECT`, `MAESTRO_PUBLIC_URL`,
`MAESTRO_DOCS_URL`, `MAESTRO_CF_PROXY`, `MAESTRO_WEB_AUTH`, `MAESTRO_CF_ACCESS_TEAM`,
`MAESTRO_CF_ACCESS_AUD`, `MAESTRO_TAILSCALE_USERS`, `MAESTRO_DEFAULT_PERMISSION_MODE`, `MAESTRO_LANG`,
`MAESTRO_WORKER_LANG`, `MAESTRO_USER_TITLE`, `MAESTRO_ASSISTANT_TITLE`, `MAESTRO_USER_ALIASES`), this file, then the default.
`python3 ~/dispatch/settings.py` prints the effective values and where each one comes from.
