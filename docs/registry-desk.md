# Registry on the desk: "To decide", "To do", answered marks

Parent: [registry](registry.md). Code: `dispatch/open_loops.py` (`open_items`, `options_of`, `steps_of`, `is_action`),
`web/answered.py`, `web/todo.py`, `web/app.py` (`/api/state`, `/api/decision/answered`, `/api/todo/step`,
`/api/loop/image`), `web/static/app.js`. Tests: `tests/test_chantiers.py`, `tests/test_decision_repondue.py`
(server); `tests/test_decisions.py`, `tests/test_chantiers_ui.py` (browser).

## Registry fields read by the desk

Written by the Producer (`~/maestro/open-loops.json`, format: [architecture](architecture.md#data-on-the-host)),
read-only for the desk. All optional; an item without them shows as before.

| Field | Read as (`open_loops.open_items`) | Desk |
|---|---|---|
| `label` | text, 120 characters | title of a thing to do (otherwise the first line of `question`) |
| `chantier` + `chantier_titre` | text, 80 / 120 characters | groups decisions and things to do (label = `chantier_titre`, otherwise the key) |
| `kind: "action"` (case ignored) | `kind` = `"action"`, otherwise `null` | an `open` item that is a thing TO DO by the Director, not a decision: out of "To decide", "Pending (n)", Web Push reminders (`loops_reminder.py`); window "To do" |
| `steps` (with `kind: "action"`) | list of non-empty strings (30 max, 600 characters each, spaces folded); ignored without `kind` | checklist "Steps" of the "To do" window |
| `due` | text, 40 characters | shown in the meta line of a thing to do |
| `options[i].image` | string ≤ 1000 characters → `has_image: true`; **the path never reaches the browser** | picture of the option ([image choice](#picture-of-an-option)) |

Fingerprint `dsig` (`answered.loop_sig`): unchanged by these fields (question, recommendation, option labels and
descriptions, `recommended`), so the marks of `answered.json` stay valid when they appear.

Hooks: `check-loops.sh` only checks the object, `id` and `status`: the new fields pass. The `SessionStart` hook
(`open-loops.sh`) lists an open thing to do with the decisions (`open`).

## Answered marks (`web/answered.py`)

| Item | Behaviour |
|---|---|
| Age (`open_loops.open_items`) | `age_days` from `asked_at`, otherwise `date` (the field the Producer writes); both read as `YYYY-MM-DD`, `YYYY-MM-DD HH:MM` or ISO (first 10 characters); `date` sent to the desk too (tooltip "asked on"); sort by the same date |
| Answered | Mark kept on the host, the same for every browser (PC and phone): `POST /api/decision/answered {key, sig}` (key `l:<registry id>` or `t:<task>`), sent by the desk with the answer (`decAnswered` → `decMark`) and by "Mark done" of a thing to do; `answered.json` next to `layout.json` (`{version, items: {key: {at, sig}}}`), atomic write |
| Fingerprint `dsig` | `/api/state` adds `dsig`, `answered_at`, `reasked` to each open registry item (`loop_sig`: question, recommendation, options, recommended; not `last_reminded`) and to each worker question still waiting (`task_sig`: question). `answered_at` = mark with the same fingerprint: out of the "Pending (n)" count, never placed again, "answer sent" in the list, **no time limit** until the Producer closes the item |
| Answered item | Leaves the "To decide" window (and the "To do" window) on every desk at the next read, box card removed; kept if reopened by hand from "Pending" in this tab (`decKeep`) |
| Rewritten after the answer | Mark with another fingerprint → `reasked`: counted again, shown again **once** on PC (`dec.reask` key → fingerprint, in the desktop layout); its buttons are active (other text) |
| Local fallback | No server mark (old server, failed POST): this browser's `dec.sent`, 2 h (`DEC_SENT_TTL`), as before |
| Pruning | At each mark: `l:` keys of items no longer `open` (registry readable only), marks older than 60 days, 500 max |

## Ticked steps (`web/todo.py`)

- `POST /api/todo/step {id, i, done}` (header `X-Maestro: 1` like every POST): step `i` of the open thing to do `id`
  ticked (`done` absent or true) or unticked → `{ok, id, steps_done}`. Refused: unknown or closed id, item without
  `kind: "action"` or without steps (404), bad index (400), registry unreadable (503).
- `todo.json` next to `layout.json` = `{version, items: {id: {sig, done: [i], at}}}`, atomic write; `sig` = fingerprint
  of the steps: the Producer rewrites them → ticks start again from zero. Pruning at each tick: ids no longer open
  things to do, 300 max.
- `/api/state` adds `steps_done` (sorted indices) to each open thing to do carrying steps. Ticking is the Director's own
  checklist: nothing is sent to the Producer.

## Picture of an option

`GET /api/loop/image?id=<registry id>&i=<option index>[&thumb=1][&check=1]`, resolved on the server only from the
registry (the browser only knows `has_image`):

| `image` | Served |
|---|---|
| `h:<relative>` or an absolute path under `~/.dispatch/files` | file of the host, same rules as a Producer `FICHIER:` (`files.home_local`: document types, no `..`, no `KEEP_DIRS`, no link leaving the folder) |
| any other path | only if the report of the item's `task_id` cites it (`FICHIER:` lines, `files.extract`, case ignored): then `/api/file`'s copy of that file (`task_file_wait`, cache, 202 while copying) — same allow-list, nothing widened |

Refused: unknown or closed id, bad index, option without image (404), extension not a picture (415, checked before
any copy), path not cited by the task or item without `task_id` (404), other site (`Sec-Fetch-Site`, 403).
`thumb=1` serves the same file (no image thumbnail on the host); `check=1` = JSON `{ok, size}`. Index = index in the
cleaned option list (`options_of`: options without label skipped), the same as the desk's buttons.

## Not verified

- Shared "answered" mark (2026-12-14): server tested (store, `/api/state`, `POST /api/decision/answered`); not seen in a
  browser (`test_decisions.test_repondue_ailleurs` written, skipped without Chromium): answer on the phone then PC
  (count, list, window), item rewritten by the Producer (shown again once), answer then reload after 2 h, age "since
  n days" from `date`.
- Registry fields, steps and option pictures (2026-12-14): server tested (`tests/test_chantiers.py`); picture of an
  option copied from a real PC (SSH, Windows path written by the Producer vs path cited by the worker) never tried.
