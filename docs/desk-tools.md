# Producer tools on the desk

Parent: [architecture](architecture.md). Related: [tasks](tasks.md) · [configuration](configuration.md#settings) ·
[SECURITY](../SECURITY.md).

The Producer can end a forgotten meeting, see what the user has on screen, tidy their boxes, keep post-its and show or
close a window.
It **never writes the desk's files** (`Edit(~/.dispatch/web/**)` is denied in `maestro/.claude/settings.json`): it goes
through MCP tools of dispatch (`dispatch/desk_tools.py`, a [part of core.py](architecture.md#parts-of-corepy), and
`dispatch/server.py`; `end_meeting` and `desk_view` read the meetings: `dispatch/meeting_tools.py`; `box_arrange` checks a
meeting too and stays in `dispatch/core.py`, since `meeting_tools.py` loads `desk_tools.py`).

## Who owns what

| State | Owner | So the Producer… |
|---|---|---|
| Layout (`layout.json`: open windows, positions) | the **browser** (written whole, `base` + 409) | never modifies it; window actions go through the `desk.json` queue read by the page |
| Boxes (`boxes.json`), post-its (`postits.json`), mind maps (`mindmaps.json`) | the **desk server**, by operations under the lock of its process | calls the desk's local API (`bureau_call`), never writes the file |
| Meetings (`tasks/meetings/*/meeting.json`) | dispatch (`meeting_*`) | direct call |

## Tools (`core.TOOLS`, MCP, `allow` in `maestro/.claude/settings.json`)

| Tool | Effect |
|---|---|
| `end_meeting(meeting_id, force=False, archive=False)` | `meeting_end` + guard: a meeting opened by the user (`by: bureau`) is refused without `force` when their last activity (last `say` / `conclude` turn, else opening) is under **24 h**; opened by the Producer, under **30 min**; a running conclusion is always refused without `force`. Already ended = no effect. `archive=true` files it at once. The desk's "End" button (`POST /api/meeting/end`) has no guard |
| `desk_view()` | Read-only: presence (`/api/presence`: typing, place), open windows of the `desktop` and `phone` layouts (`/api/layout`), boxes and content, meetings open for more than 24 h. A desk that does not answer = "unavailable" lines, never an error |
| `box_arrange(action, box, name, items)` | `list`, `new` (id `p…`, placed right of the last box), `rename`, `delete` (the user can undo within 1 day), `put` / `out` (`items` = `[{kind: meeting\|task\|report, id}]`, key `mt:` / `t:` / `r:`, existence checked; card header `{k, id, at}` re-read from the data by the page) |
| `postit(action, id, title, body)` | `list` / `read` / `new` / `edit` / `delete` of the desk's post-its (`/api/postits`, `by: producer`; delete undoable 7 days): [postits](postits.md#producer-dispatchdesk_toolspy-mcp-dispatchserverpy) |
| `mindmap(action, id, title, text, note, ops, pid)` | `list` / `read` / `new` / `propose` / `withdraw` of the desk's mind maps (`/api/mindmaps`, `by: producer`; proposes only, never changes a map): [mindmap](mindmap.md#producer-tool-mindmap) |
| `desk_show(kind, target, urgent=False, note="")` | Queues "show": `kind` = `meeting` (id), `task` (id), `report` (task id), `file` (`h:<path under ~/.dispatch/files>` or `<YYYY-MM-DD>/<name>` of an attachment), `postit` (note id `n…`, must exist and not be deleted), `mindmap` (map id `m…`, same rule: [mindmap](mindmap.md#desk-wiring-server-side)); `desk_close` takes the same kinds |
| `desk_close(kind, target)` | Queues "close" (the meeting keeps running; to end it: `end_meeting`) |
| `desk_status()` | Pending commands and outcomes (applied by which screen, ignored, expired) |

A new MCP tool needs a **Reconnect** of the Producer session; until then `extra(name="end_meeting", arguments={…})` reaches
any function of `core.TOOLS`. `core.py` itself is hot-reloaded.

## Reaching the desk (setting `desk_url`)

`bureau_call` posts to the desk's local API with the page's own headers (`X-Maestro: 1`, `Host` = the address's host:port,
which the desk must accept) and `Authorization: Bearer <secret>` in `token` mode (`MAESTRO_WEB_TOKEN`, or the plain-text
`web-token` file of the instance; a pbkdf2 hash cannot be sent). Address: setting **`desk_url`** (`MAESTRO_DESK_URL`,
instance `config.json`), else `http://127.0.0.1:<MAESTRO_WEB_PORT or 8740>`. A desk that listens only on another address
(`MAESTRO_WEB_BIND`, e.g. a tailnet address) needs `desk_url` set in the instance. No address is built in.

## Command queue (`web/desk.py`, `desk.json`)

```
Producer ─ desk_show / desk_close ─► core.desk_push ─POST /api/desk/push─► web/desk.py (desk.json, TTL 15 min)
browser ─ GET /api/state ─► `desk.pending` ─ deskTick() ─POST /api/desk/ack (claim, first wins)─► runs it
```

| Item | Value |
|---|---|
| Push (`POST /api/desk/push`) | `desk_push` of `web/app.py`: refused (403) when an `Origin` header is present (a page) or when the source address is neither a listening address of the desk (`BINDS`) nor loopback (tunnel, other PCs); target checked (meeting / task exists, `FILE_RE` for files); same `action+kind+target` waiting = the same command (`dup`); 10 commands / 10 min (429); TTL 900 s then `expired`; 100 kept. Also subject to `web_auth` like every route |
| Claim (`POST /api/desk/ack {id, status: applied\|skipped, client}`) | Under a lock: the first wins (`won`), other screens do nothing → at most one execution. The screen in use (`!document.hidden`, gesture < 120 s) claims at once, the others after `DESK_TAKE` = 20 s |
| Execution (`deskTick`, `app.js`, after `autoMeetings` in `poll`) | **Quiet (default)**: `autoOpen(…)` = the single rule of the automatic box: already `BOX_AT` = 4 cards placed on their own and not taken in hand → box (wave on the box), otherwise the window (no absence or burst rule since 2026-12-21; the mark `wins[id].auto` is kept across reloads), `focusGuard`, no window moved. **Urgent**: `openMeetWin` / `openTaskWin` / `openReportWin` / `openWin` outside auto mode (front, centred, `phOpen` on phone); waits while the user types (`deskBusy`: keystroke < 5 s in a field or a draft), falls back to quiet after `DESK_URGENT` = 60 s. Card filed by the user (`mbWhere`): floating preview, never taken out of their box; already in the automatic box or already open: nothing (unless urgent). **Close**: `closeWin`, never when the user has the focus in it or types: the command waits until it expires. Toast "The Producer opened “…” · Undo" (8 s) |
| Journal | `desk.jsonl` (dispatch: `queued`, `refused`, the box and meeting actions) + outcomes (`applied` by which screen, `skipped`, `expired`) read from `desk.json`: source `producer` of `web/journal.py`, type `desk` (System group) |
| Files | `~/.dispatch/web/desk.json` (fallback `~/.dispatch/files/desk.json`, like `layout.json`), `~/.dispatch/desk.jsonl` (written by dispatch, never purged) |

Texts: `core.desk_*`, `srv.desk_*` (server), `ui.desk_*` (page) in both catalogues.

## Showing a file

A Producer message line `OUVRIR: <absolute path>` (`OPEN:` in English; capitals, alone on its line, bullet or bold
allowed) attaches the file **and** makes the desk open it once by itself, whatever its format (PDF, image, video,
sound, `.md`, text): `web/files.py` `OPENED`, `extract(text, opens=True)` called by `app.py` `cited_files` (entry
`open: true`), `app.js` `autoDocs` (same rules as a cited `.md`: message younger than 30 min, never reopened, not
when the card is filed in a box, quiet `autoOpen`). The path must be one the desk can serve: a `FILE:` path of a task
report, or a document of the Producer under `~/.dispatch/files/`; otherwise nothing is attached. A `FILE:` /
`FICHIER:` line keeps its behaviour (attachment; a `.md` opens by itself, an image never does: thumbnail, opened by a click). In a worker report an `OUVRIR:` line is
ignored. Two images or more to open in one message (`OUVRIR:` lines): one gallery window instead
([gallery](registry-desk.md#gallery-of-images)). For a window to open or close at a given moment, or urgently, use
`desk_show` / `desk_close`.

## Upgrading

- Install `maestro/.claude/settings.json` (the seven desk `mcp__dispatch__…` permissions, `postit` and `mindmap` included) and the rendered Producer prompt
  **before** the Reconnect of the `dispatch` MCP server: otherwise each new tool opens a permission prompt in tmux.
- `deploy.sh web --restart`: new `web/desk.py` and `/api/desk/*` routes need a restart of the desk.
- `desk.json` and `desk.jsonl` are created on first use: no migration.
- Set `desk_url` when the desk listens only on a non-loopback address (`MAESTRO_WEB_BIND`).

## Tests

`tests/test_desk.py` (guard, force, archive, journal, boxes against a fake desk serving the real `web/boxes.py`, registration),
`tests/test_desk_bureau.py` (queue, real `app.py` routes, tools, journal source, wiring). No browser test of `deskTick`.
`tests/test_postits.py` (`postit` tool, kind `postit`; [postits](postits.md#tests)).
`tests/test_ouvrir.py` (`OUVRIR:` / `OPEN:` lines: extraction, `cited_files`, worker reports ignored, `autoDocs` condition;
in node, what `autoDocs` opens: cited images never, designated ones, a `.md` once).

## Not verified

- `deskTick` / `deskShow` in a real browser (PC and phone): only the JS syntax and the server side are tested. To check in
  Chromium: quiet / urgent show, while typing, two screens, close with the focus inside, Undo.
- The tools called from a real Producer session (MCP after a Reconnect) against a real desk, in `token` mode.
- The `producer` source in the Journal window (System type, counter label).
- `OUVRIR:` in a real browser: a PDF and an image cited by the Producer open once (only the server side and the
  `autoDocs` condition are tested).
