# Module `presence` (off by default)

Where the Director writes from: place (`maison`, `studio`, `exterieur`), machine and device (PC, phone).

- Desk side (`web.py`, `lieu.py`): every active request is classified (Tailscale IP → machine; Cloudflare tunnel
  → `CF-Connecting-IP` → public IP table). `/api/presence` gains `where`; each message sent to the Producer
  ends with a hidden mention `(from: …)` (`(depuis : …)` in French), stripped from the conversation by the desk.
- Events side (`events.py`): conditions `director at <place> [duration]` and `director on phone|pc|<machine>
  [duration]` (aliases `directeur`, the `user_title` setting and the words of `user_aliases`; default freshness 30 min). While the module is off these
  conditions are always false.

## Settings

| What | Where | Default |
|---|---|---|
| Enable | `"modules": ["presence"]` in the instance `config.json` (or `MAESTRO_MODULES=presence`) | off |
| Place table | `$MAESTRO_INSTANCE/lieux.json` (or `MAESTRO_LIEUX_FILE`); template: `lieux.example.json` | none |
| Current state, learned IPs | `MAESTRO_PRESENCE_FILE` | `~/.dispatch/web/presence.json`, fallback `~/.dispatch/files/presence.json` |
| Cloudflare tunnel bridge | setting `cf_proxy` | none |
| Tailscale status | `MAESTRO_TAILSCALE_STATUS` (file, tests) | `tailscale status --json` |
