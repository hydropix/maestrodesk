# Desk layout: kinds of window, backups and read-only mode

Parent: [architecture](architecture.md). Related: [desk-tools](desk-tools.md) · [desk-scale](desk-scale.md) ·
[pitfalls](pitfalls.md#tests).

The layout (open windows, positions, view, map) is written whole by the browser (`POST /api/layout`, `base` + 409:
`web/layout.py`, `web/static/layout.js`). Any page that loads the desk writes it, including a test or measuring
browser: two guards keep the Director's layout.

Key of the phone layout only: `inbox` (`{since, ko}`, failures not read yet: [phone](phone.md#reports-to-read)).

## Kinds of window

`wins[id].type` in the layout says what a window is; a file window has none. Each kind of the core is declared once, in the
file that holds it: `WIN_KINDS.<type> = {…}` (fields: comment of `WIN_KINDS` in `web/static/desk-ui.js`). Windows of the modules:
`desk.window` ([modules](modules.md#desk-side)).

| Read from the declaration | Where |
|---|---|
| Reopening at load (`restore`) | `restoreWin` (`app.js`) |
| Own cleanup, place and size kept (`close`, `memo`) | `closeWin` |
| Drawn again at each poll, read again back in sight (`each`, `poll`, `wake`) | `poll`, `wakeNow` |
| Phone: titles, "Close" of the panel (`title`, `name`, `panelTitle`, `panel`, `stay`) | `PH_TITLES`, `phTitle`, `phRender` |
| Phone: tile of the menu, "Open documents" (`tool`, `tile`, `open`, `docs`) | `phTiles`, `phAct`, `phDocs` (`phone-menu.js`) |
| Type and prefix refused to the modules (`pfx`) | `modWindow` |

To add a kind: its opener writes `wins[id] = { type: '<type>', … }`, its file declares `WIN_KINDS.<type>`; nothing else.
`tests/test_structure.py` refuses a type written but not declared, `tests/test_win_kinds.py` opens, reloads and closes every
kind. A `type` already in the layouts is never renamed: an older desk reads them too.

Outside the table:

| What | Why |
|---|---|
| `CORE_TYPES` (`app.js`): `decide`, `todo`, `gal`, `mindmap`, `decision` | Own lines in the functions above; their source is checked word for word by `test_chantiers.py` and `test_mindmap_ui.py`. `decision` is an old kind, dropped at load; `mindmap` shares its prefix `m:` with the PC cards |
| `CORE_TYPES`: `task`, `report`, `meeting`, `talk`, `note`, `box`, `pile`, `mbox`, `aside` | Not moved to the table yet |
| Unknown type | Set aside for the modules (`MOD.parked`), forgotten if none declares it |
| Filing in a box (`boxWin`, `boxFill`, `boxTabOf`, `boxCard`, `boxOpenIt`, `boxItemOf`) | Its own list of card kinds (`it.k`), kept on the host by `web/boxes.py` |
| Drawing of the single windows in `poll` (`renderAd`, `renderTodo`, `renderUpd`, `renderHist`, `renderTalkList`, `renderBox`) | Some draw a button or close their window too: order kept |
| `deskKey`, `deskShow` (commands of the Producer), `deskFind`, `phNotify`, × of post-its and mind maps | One case per meaning, not per kind |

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
