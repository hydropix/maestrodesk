# Mind maps

Parent: [architecture](architecture.md). Sub-pages: [mindmap-page](mindmap-page.md) (page model `mindmap.js`: operations,
layout, indented list, proposals, undo) · [mindmap-desk](mindmap-desk.md) (window `mindmap-ui.js`: card, unfolded map,
keyboard, autosave) · [mindmap-proposals](mindmap-proposals.md) (proposals on the desk: panel, preview, accept /
refuse). Related: [postits](postits.md) (the model copied here) · [desk-tools](desk-tools.md) · [deploy](deploy.md).

A mind map is a tree of ideas on the desk, part of the core app (not a module). Folded, it is a card like the
others: the root's text, « 12 idées », a badge « n proposition(s) ». It can be moved and filed in boxes. Unfolded,
its nodes are drawn in `#world` over a darkened floor, as an automatic horizontal tree that is edited with the
keyboard. The Director edits maps. The Producer lists, reads and creates maps but never changes an existing one:
it sends **proposals** (a batch of operations and one sentence) that the Director accepts or refuses. There is no
phone editor in V1: the card shows « Ouvrir sur PC ».

State as of 2026-12-20: the server side (store, API, desk kind, card key), the page model
([mindmap-page](mindmap-page.md)), the Producer tool and the basic desk window ([mindmap-desk](mindmap-desk.md):
card, unfolded map, keyboard editing, autosave, drag and drop, multiple selection, context menu, branch colours,
motion, level of detail) and the proposals panel ([mindmap-proposals](mindmap-proposals.md): preview, removal of
single changes, accept as one undo step, refuse) are in place.

## Object

| Field | Value |
|---|---|
| Map `id` | `m` + 8 hex, made by the server (`web/mindmaps.py` `ID_RE`); never reused (`dead`) |
| `rootId`, `nodes` | Id of the root node, `{id: Node}`. The map's title is the root's text |
| `by` / `mby` | Who created it / changed its nodes last: `director` or `producer` (anything else = `director`; only `new` can be `producer`) |
| `at` / `mt` | Creation / last change of the nodes, epoch ms; `mt` strictly increases at each change (`save`, `accept` that applied something): concurrent-edit check |
| `pmt` | Last change of `pending`, epoch ms, strictly increasing (`propose`, `accept`, `refuse`): the page re-reads the map when it moves |
| `pending` | `[Prop]`, at most `MAX_PENDING` = 20; **not** part of `mt`: a proposal never makes the Director's save fail |
| `gone` | Deletion time (epoch ms): still listed and readable (Undo), removed after `GONE_KEEP` = 7 days, id kept in `dead` |

| Node field | Value |
|---|---|
| `id` | `NODE_RE` `^[A-Za-z0-9_-]{1,40}$`. Made by the page when it creates a node (any unique string of that form); made by the server (`k` + 8 hex) for `new` and accepted `add` |
| `parentId` | `null` for the root only |
| `children` | Ordered ids; parent and children always agree both ways |
| `text` | One line: blanks folded, trimmed, ≤ `TEXT_MAX` = 500 characters; may be empty in a `save` (node just created) |
| `side` | Optional, `"left"` or `"right"` (placement of a root child); the only stored position, nodes are laid out by the page. **Set by the page only**: the server never sets one (an accepted `add` under the root has none); the page places it on the lighter side and stores it with its next `save` |
| `color` | Optional, palette token `^[a-z][a-z0-9-]{0,19}$` or `#rrggbb` (anything else = 400: it lands in page styles) |
| `collapsed` | Optional, `true` = branch folded (stored) |
| `by`, `at`, `mt` | Optional author, creation and change times of the node (epoch ms); missing = time of the save |

Unknown node fields are dropped on `save`.

## Storage

| Item | Value |
|---|---|
| File | `mindmaps.json` beside `layout.json`: `~/.dispatch/web/mindmaps.json` (fallback `~/.dispatch/files/mindmaps.json`) = `{version: 1, rev, at, maps: [Map], dead: [id]}`. An invalid file is copied to `mindmaps.json.illisible-<date>` before being rewritten. Instance data, never in the repository |
| Writer | The desk server only (`web/mindmaps.py` `Store`), operations applied under a lock, atomic write (temporary file + rename) of the whole file into the first writable folder; read: the copy with the highest `rev` |
| Revision | `rev` + 1 at each change, published as `mindmaps_rev` in `/api/state`; the page re-reads `GET /api/mindmaps` (summaries) when it changes, then `?id=` for an open map whose `mt` or `pmt` moved |
| Layout | Window `m:<id>` (place and size of the card), like `n:<id>`; unfolded state not stored; node positions not stored |
| Cost | Whole file rewritten at each save: 50 maps × 200 ideas = 1.7 MB file, `save` ≈ 15 ms (median, Windows PC, 2026-12-20; `tests/test_mindmaps.py` `test_write_time` fails above 2 s) |

## Limits

| Constant | Value | Over it |
|---|---|---|
| `MAX_MAPS` | 300 live maps (`new`, `undel`) | 413 |
| `MAX_NODES` | 2000 nodes per map, root included | 413 (`save`, `new`, `propose`); `limit` skip at `accept` |
| `TEXT_MAX` | 500 characters per node | 413 |
| `MAX_MAP_BYTES` | 900 000 bytes: `{rootId, nodes}` serialized compactly in UTF-8 | 413. Below `MAX_BODY`, so a map the server holds can always be saved. Binds before `MAX_NODES` × `TEXT_MAX` (2000 × 500 characters do not fit) |
| `MAX_BODY` | 1 MiB, body of `POST /api/mindmaps` (other routes: 256 KB) | 400 before reading. A client must send UTF-8 as is (`JSON.stringify`, Python `ensure_ascii=False`): `é` escapes triple the size of accented text |
| `MAX_OPS` | 20 operations per request | 400 |
| `MAX_PENDING` | 20 proposals waiting in a map | 413 |
| `MAX_PROP_OPS` | 100 operations per proposal | 413 |
| `NOTE_MAX` | 300 characters, sentence of a proposal (required) | 413 |

## API (same authentication, `X-Maestro: 1` and origin check as `/api/postits`)

| Route | Answer |
|---|---|
| `GET /api/mindmaps` | `{rev, at, maps: [Summary]}`, Summary = `{id, title, count, pending, by, mby, at, mt, pmt, gone?}` (`title` = root text, `count` = nodes, `pending` = proposals waiting). Live maps and those deleted less than `GONE_KEEP` ago |
| `GET /api/mindmaps?id=m…` | `{rev, at, map: Map}` (whole, `pending` included; also a deleted one); 404 unknown or purged |
| `POST /api/mindmaps {ops: [...]}` | Operations applied in order; **one refused = nothing applied**. → `{ok, rev, at, maps: [Summary], ids, pids, accepted, map}`: `ids` = created map ids, `pids` = created proposal ids, `accepted` = one `{id, pid, applied, skipped, refs}` per `accept`, `map` = whole current map named by the last operation (`null` if purged) |

Errors `MindmapError(code, msg)` → `{error, ...extra}`:

| Code | When | Extra |
|---|---|---|
| 400 | Malformed request or operation, invalid id, invalid tree in `save`, empty `new`, impossible operation in `propose`, invalid `drop` | `propose`: `skipped` (same form as in `accepted`) |
| 403 | No `X-Maestro` / bad origin; `save`, `del`, `undel`, `accept`, `refuse` with `by: "producer"` (the Producer proposes, it never changes a map) | |
| 404 | Map unknown or deleted (`save`, `propose`, `accept`), proposal unknown (`accept`); `GET ?id=` of an unknown map | |
| 409 | `save` whose `mt` is not the map's (changed elsewhere): nothing written | `map` = the current map |
| 413 | A limit of the table above | `propose`: `skipped` when `MAX_NODES` would be passed |
| 503 | File not writable in any folder | |

## Operations

| Operation | Fields | Rule |
|---|---|---|
| `new` | `title`, `text?` (indented list), `by` | Root = `title`, the list's top-level lines are its children. Empty `title`: a single top-level line becomes the root (an exported map read back); several go under a root without text; no title and no line = 400. The server makes every id. Producer: direct creation |
| `save` | `id`, `mt`, `rootId`, `nodes`, `by` | Whole tree, `mt` = the map's `mt` the editor started from, else **409**. Only `rootId` and `nodes` are taken: `pending`, `by`, `at` stay the server's. Tree checked: one root without parent, parent ↔ children agree, no duplicate, every node reachable from the root (else 400). Identical tree = no change, no new `rev` |
| `del` / `undel` | `id` | Marks / clears `gone`. Already deleted / restored / purged = no effect |
| `propose` | `id`, `note`, `ops: [Op]`, `by` (default `producer`) | Checked at reception, against the current map: form, refs, and a trial run where any skip refuses the whole proposal (400, or 413 for `limit`). Stored in `pending` with a server `pid` (`p` + 6 hex), returned in `pids`. Changes `pmt`, not `mt` |
| `accept` | `id`, `pid`, `drop?: [string]` | Map deleted or unknown = 404 (the proposal stays: Undo of the deletion finds it). Removes the proposal from `pending`, runs its operations on the **current** map, skipping those that became impossible (reasons below); `drop` = refs of `add`s and ids of nodes the Director removed before accepting. `accepted[].refs` = `{ref: new node id}`. Changes `mt` if anything was applied: the page **flushes its pending save first**, then adopts the returned `map` and its `mt`. Unknown `pid` = 404 |
| `refuse` | `id`, `pid` | Removes the proposal. Unknown `pid`, unknown or deleted map = no effect |
| `withdraw` | `id`, `pid`, `by` | The Producer takes back **its own** waiting proposal (changes `pmt`, not `mt`). Unknown `pid`, unknown or deleted map = no effect. `by` other than `producer`, or a proposal not made by the Producer = 403 (the Director uses `refuse`) |

`by` is trusted as given, like the post-its': the Producer's tool sends `by: "producer"` on **every** operation
(`new`, `propose`), which is what makes the server refuse it the operations that change an existing map (403). Ids
are checked whole (`re.fullmatch`): a trailing newline is refused.

### Operations of a proposal (`Op`)

| Op | Fields | Effect |
|---|---|---|
| `add` | `ref`, `parent`, `text`, `index?` | New node (`by: producer`) under `parent`, at `index` (0-based, clamped; absent = last). `ref` (`NODE_RE`): provisional id, usable as `parent` / `id` by the **following** operations of the same proposal; unique in the proposal and different from every id of the map at reception |
| `rename` | `id`, `text` | New text (non-empty) |
| `move` | `id`, `parent`, `index?` | Moved under `parent` (index counted after taking it out) |
| `del` | `id` | Removes the node and its whole subtree |

`parent` and `id` name a node of the map or a `ref` of an earlier `add`. `text` is folded to one line, 1 to
`TEXT_MAX` characters. A ref is resolved before node ids.

| Skip reason (`accepted[].skipped[] = {i, op, reason}`, `i` = index in the proposal) | When |
|---|---|
| `gone` | The node named by `id` or `parent` no longer exists (deleted meanwhile, or inside a subtree deleted by an earlier op) |
| `dep` | Names the `ref` of an `add` that was skipped (transitive) |
| `root` | `move` or `del` of the root |
| `cycle` | `move` under itself or one of its descendants |
| `limit` | `add` past `MAX_NODES` |
| `removed` | Removed by the Director: `add` whose `ref` is in `drop`, `rename` / `move` / `del` whose `id` is in `drop`, or any op naming a removed ref (cascade) |

### Indented list (`new.text`; `mindmaps.parse_outline`)

| Rule | Value |
|---|---|
| Lines | `\n`, `\r\n` or `\r`; blank lines skipped |
| Indent | Leading spaces, a tab = 4 columns. Deeper than the previous line = its child, **one level whatever the jump**; shallower = back to the last line indented as much or less |
| Bullets | A leading `- `, `* `, `+ `, `1. ` or `1) ` is dropped |
| Text | Folded to one line, ≤ `TEXT_MAX` (else 413) |
| Export (page) | `- text`, root on the first line, two spaces per level: read back by `new` with an empty title |

## Desk wiring (server side)

| Item | Value |
|---|---|
| Card key | `m:<id>` (`boxes.KEY_RE` `^[nm]:[\w-]{1,40}$`; does not clash with the meetings' `mt:`; the PC cards' `m:<machine>` is told apart on the page by `isMach`, [mindmap-desk](mindmap-desk.md#card-folded)), box header `{k: 'mindmap', id, at}` (`fiches.item_key`) |
| Producer command | Kind `mindmap` of the desk queue (`web/desk.py` `KINDS`): `app.py` `desk_push` checks that the map exists and is not deleted (else 404) |
| Texts | `srv.mm_*` in `i18n/fr.json` and `i18n/en.json` |

## Producer tool `mindmap`

`dispatch/desk_tools.py` `mindmap(action, id="", title="", text="", note="", ops="", pid="")`, MCP tool in `dispatch/server.py`,
permission `mcp__dispatch__mindmap` in `maestro/.claude/settings.json`, line in `prompts/producer.md`. Through
`bureau_call` only, never the file; **every operation carries `by: "producer"`**. Model: the `postit` tool ([postits](postits.md)).

| Action | Needs | Does |
|---|---|---|
| `list` | | One line per live map: id, title, ideas, proposals waiting |
| `read` | `id` | Indented list, each idea followed by `[its id]` (to name `parent` / `id` in `ops`), then the waiting proposals `[pid] note`. Unknown or deleted map = error |
| `new` | `title` and/or `text` (indented list) | `new` operation, direct creation, returns the id. Journal `mindmap_new` |
| `propose` | `id`, `note`, `ops` (JSON text of a list of `Op`, above) | `propose` operation; the map is unchanged until the Director accepts. Server refusals (400 with the skipped op, 413) come back as the error. Journal `mindmap_propose` (+ `pid`) |
| `withdraw` | `id`, `pid` | `withdraw` operation. Journal `mindmap_withdraw` |

`desk_show("mindmap", id)` / `desk_close("mindmap", id)`: kind `mindmap` ([desk-tools](desk-tools.md)). Journal
`desk.jsonl` labels: `srv.desk_j_mindmap_new` / `_propose` / `_withdraw`; tool texts: `core.mindmap_*`.

## Upgrading

| Step | Why |
|---|---|
| `./deploy.sh web dispatch --accord --restart` | New `web/mindmaps.py`, routes `/api/mindmaps`, `mindmaps_rev`, kind `mindmap`: desk restart; `i18n/*.json` belongs to the `dispatch` group, which `web` needs here |
| `./deploy.sh dispatch` too | The Producer tool (`dispatch/desk_tools.py`, `server.py`) and `settings.json`; the MCP server needs a Reconnect to list the new tool (it is reachable meanwhile through `extra`) |
| Nothing else | `mindmaps.json` is created on first use, in a folder the desk already writes: no migration |

## Tests

| Module | Covers |
|---|---|
| `tests/test_mindmaps.py` | `withdraw` (own proposals only, 403 otherwise); the `mindmap` tool against the real desk (list / read / new / propose / withdraw, `by: producer`, refusals, journal, `desk_show` / `desk_close`); registration (TOOLS, server, settings, prompt) and journal labels; indented list; store (`new` with list, reload, `save` + 409 + no-change, tree checks, colours / sides, limits, batch atomic, delete / undo / expiry, Producer refused on existing maps, invalid file, fallback, write time); proposals (`mt` untouched by `propose`, accept with skips `gone` / `dep` / `cycle` / `limit`, deleted map, removals and cascade, refuse, refusals at reception); `KEY_RE` / `item_key` / boxes with `m:`; kind `mindmap`; real `app.py` routes (`/api/mindmaps`, `?id=`, `mindmaps_rev`, 409 / 400 with extras, 403, map above 256 KB, `desk_push` target) |

## Not verified

- Page side: see [mindmap-desk](mindmap-desk.md#not-verified) and [mindmap-proposals](mindmap-proposals.md#not-verified)
  (their browser tests have not run yet).
- The Producer tool against the real Producer (MCP session, Reconnect) and `desk_show("mindmap", …)` shown by a real page: tested against the desk server only.
- Write time on the host's disk (measured on a Windows PC only).
