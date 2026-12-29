# Module `presence` (off by default)

Where the Director writes from: place (`maison`, `studio`, `exterieur`), machine and device (PC, phone).

- Desk side (`web.py`, `lieu.py`): every active request is classified (Tailscale IP → machine; Cloudflare tunnel
  → `CF-Connecting-IP` → public IP table). `/api/presence` gains `where`; each message sent to the Producer
  ends with a hidden mention `(from: …)` (`(depuis : …)` in French), stripped from the conversation by the desk.
- Events side (`events.py`): conditions `director at <place> [duration]` and `director on phone|pc|<machine>
  [duration]` (aliases `directeur`, the `user_title` setting and the words of `user_aliases`; default freshness 30 min). While the module is off these
  conditions are always false.

## Move from one place to the other

Between the two known places (`maison`, `studio`), a move is believed only after `presence_move_minutes` (15 min) of
active requests from the new place (`Locator._settle`). Until then `/api/presence`, the mention and the conditions keep the
place shown before; machine, device and time are up to date.

| Case | Place shown |
|---|---|
| First known place; same place as before; `exterieur` | At once |
| The other known place | After the delay, at the first active request that follows it |
| Seen again at the known place during the delay | Kept, the move is forgotten |
| `exterieur` in between | Shown, neither confirms nor cancels the move |
| No request from the new place for more than 1 h (or the delay, if longer) | The count starts again |

Why: a PC that joins a VPN going out through the other place is seen there without having moved. **Not covered**: a VPN kept
in use longer than the delay still counts as a move, and the return then waits for the delay as well. A real move is known 15 min
late, so `director at <place>` fires later. The state (`place` in `presence.json`) survives a restart.

An active request = a page used less than 2 min ago (pointer, key, wheel, touch). Opening or reloading a page does not count.

## Settings

| What | Where | Default |
|---|---|---|
| Enable | `"modules": ["presence"]` in the instance `config.json` (or `MAESTRO_MODULES=presence`) | off |
| Place table | `$MAESTRO_INSTANCE/lieux.json` (or `MAESTRO_LIEUX_FILE`); template: `lieux.example.json` | none |
| Current state, learned IPs | `MAESTRO_PRESENCE_FILE` | `~/.dispatch/web/presence.json`, fallback `~/.dispatch/files/presence.json` |
| Delay before a move is believed | setting `presence_move_minutes` (minutes, `0` = at once) | `15` |
| Cloudflare tunnel bridge | setting `cf_proxy` | none |
| Tailscale status | `MAESTRO_TAILSCALE_STATUS` (file, tests) | `tailscale status --json` |

## Not verified

- The delay with a real VPN; the page side in a browser (`test_lieu.TestNavigateur`: Chromium not allowed on the dev PC). The
  start of the loop of `app.js` is tested with node.
