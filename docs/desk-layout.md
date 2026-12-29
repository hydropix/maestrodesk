# Desk layout: backups and read-only mode

Parent: [architecture](architecture.md). Related: [desk-tools](desk-tools.md) · [desk-scale](desk-scale.md) ·
[pitfalls](pitfalls.md#tests).

The layout (open windows, positions, view, map) is written whole by the browser (`POST /api/layout`, `base` + 409:
`web/layout.py`, `web/static/layout.js`). Any page that loads the desk writes it, including a test or measuring
browser: two guards keep the Director's layout.

Key of the phone layout only: `inbox` (`{since, ko}`, failures not read yet: [phone](phone.md#reports-to-read)).

## Backups (host)

| Item | Value |
|---|---|
| Files | `layout.json.bak1` (newest) … `layout.json.bak5`, beside the file actually written (`~/.dispatch/web/`, fallback `~/.dispatch/files/`) |
| When | Before a write replaces `layout.json` (`Store._write`: `put`, `migrate`), only if `.bak1` is older than 10 min (`BACKUP_EVERY = 600`); older copies shift, the oldest is dropped (`BACKUPS = 5`) |
| Why the interval | A tab in use sends every ~1.5 s; a burst of writes (test browser, wrong screen) uses one slot, so the layout from before it stays in `.bak1` |
| Failure | A failed copy never blocks the save (`rotate_backups` returns `False`) |
| Read | Never read by the desk; not purged (files at the root of `files/` are kept) |
| Restore | Copy `layout.json.bakN` over `layout.json`, then reload the desk tabs (a tab still open on the bad layout gets 409 and re-reads) |

## Read-only mode (`?readonly=1`)

For tests, measures and screenshots on a real desk: `https://<desk>/?readonly=1` (any value but `0` / `false`).

| Effect | Where |
|---|---|
| No layout send (`makeSync` with `readonly`: `queue`, `flush`, `force` do nothing, `pending` false) | `layout.js` |
| Every request other than GET / HEAD to the desk's origin is answered **403** `{ok: false, readonly: true, error}` in the browser, nothing reaches the host: boxes, post-its, mind maps, `desk/ack` (Producer's `desk_show` commands are left to the Director's tabs), messages, thumbnails… | `layout.js` (`readonlyFetch`, installed before `app.js`, which wraps it) |
| The browser's local copy (`localStorage` `maestro-layout-v1`) is not written | `app.js` (`saveNow`, `layoutStart`) |
| Badge « Lecture seule » / « Read only » at the bottom centre (`.ro-badge`, texts `ui.lecture_seule*`) | `layout.js`, `app.css` |

Not covered: GET requests still go out, with their headers (`X-Maestro-Typing` on `/api/state` updates the typing
presence kept in memory if text is typed in the page). The refusal is a 403, not a 401: it does not show the
"session expired" banner (`cfIntercepted`).

Used by `tests/bench_fenetres.py` and `TestBoutEnBout.test_lecture_seule`. The other browser tests run on a fake
instance and check that changes are saved: they do not use it.

## Not verified

As of 2026-12-21, written on a PC without a browser; the Python tests ran (`tests/run.sh rapide`), not Chromium:
- `TestLayoutJs` read-only cases and `TestBoutEnBout.test_lecture_seule` (headless Chromium);
- the badge position and look on PC and phone;
- `bench_fenetres.py` with `?readonly=1`.
