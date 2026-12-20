# Mind map

Parent: [architecture](architecture.md). Related: [postits](postits.md) · [desk-scale](desk-scale.md).

A desk window holding a tree of ideas, edited with the keyboard, with undo / redo; the Producer sends proposals
(batches of operations) that the Director accepts in one undo step. Being built (as of 2026-12-20): the store and
its API (server side, `web/mindmaps.py`) own the data format and are documented by their own change; this page has
the page model so far. The `## Data` summary below gives way to the store's section once both are merged.

## Data

```
Map  = {id: "m"+8 hex, rootId, nodes: {id: Node}, by, mby, at, mt, pmt, gone?, pending: [Prop]}
Node = {id, parentId|null, children: [id], text, side?: "left"|"right", color?, collapsed?, by?, at, mt}
Prop = {pid, by: "producer", at, note, ops: [Op]}
Op   = {op: "add", ref, parent, text, index?} | {op: "rename", id, text} | {op: "move", id, parent, index?}
     | {op: "del", id}
```

- `at`, `mt`: epoch milliseconds; `mt` strictly increases at each change of the tree (node or map), `pmt` at each
  change of `pending` only. `by` / `mby`: who created / last changed. Map ids and the ids of accepted adds are made
  by the store; node ids made on the page: `k` + 8 hex by default.
- `side`: only on the main branches (children of the root), set once and kept; `color`: a token
  `[a-z][a-z0-9-]{0,19}` (the page's palette `c0`..`c7`, mapped to theme colours) or `#rrggbb`; descendants inherit
  the nearest one.
- Limits: 2 000 nodes, 500 characters per node; the page cuts longer text before saving (the store refuses it).

## Page model

`web/static/mindmap.js`, no DOM, loaded by `index.html` before `layout.js`; one global `MindMap`. Tests:
`tests/test_mindmap.py` (JS cases in Node when on the PATH, otherwise in headless Chromium).

### Operations

Every operation takes the map, its arguments, then the options `{now, newId, by, untitled}` (clock in ms, node id
generator, who acts, label of an untitled root: the page passes the i18n text). It returns `{map, ...}` with a new
map (the input is never changed; the map gets `mt` / `mby`; `newMap` is for tests and previews, the store makes the
real maps), the same map when nothing changes, or
`{map: <same map>, err}` when refused.

| Function | Effect | Refusals (`err`) |
|---|---|---|
| `newMap(o)` | Map with a root (`o.id`, `o.text`, default untitled) | |
| `addChild(map, parent, text, index?, o)` → `{map, id}` | Child at `index` (default last); opens a folded parent | `gone`, `limit` |
| `addSibling(map, id, text, o)` → `{map, id}` | Just after `id`; next to a main branch: main branch on the same side | `root`, `gone`, `limit` |
| `rename(map, id, text, o)` | New text (cut at 500) | `gone` |
| `finishEdit(map, id, o)` | End of an edit: blanks folded to one space and trimmed (as the store); an empty leaf is deleted, an empty root or node with children becomes `o.untitled` (children kept) | `gone` |
| `remove(map, id, o)` → `{map, removed}` | Deletes the node and its subtree | `root`, `gone` |
| `move(map, id, parent, index?, side?, o)` | `index`: position among the new parent's children once the node is taken out | `root`, `cycle` (under itself or a descendant), `gone` |
| `indent(map, id, o)` | Last child of its previous sibling (a main branch: previous on its side) | `root`, `first` |
| `outdent(map, id, o)` | Sibling just after its parent; to the root level, keeps the side of its old parent | `root` (root or main branch) |
| `reorder(map, id, delta, o)` | Moves among its siblings (`-1` up, `+1` down); a main branch among those of its side | `root`, `edge` |
| `toggleCollapse(map, id, value?, o)` | Folds / unfolds (`value` omitted: toggles) | `root`, `leaf` (no child) |
| `setColor(map, id, color, o)` | Sets or removes (`null`) the colour | `color` (not a token or `#rrggbb`) |
| `colorOf(map, id)` | Own colour or nearest ancestor's | |

- A node that becomes a main branch gets a side (the lighter one: fewer main branches, ties to the right, so
  right, left, right...) and the least used palette token, unless it brings its own; a main branch moved deeper
  loses both and inherits its new branch's.

### Layout

`layoutTree(map, {measure?, gapX?, gapY?})` → `{pos: {id: {x, y, w, h, depth, side, color, root?, folded?}}, bounds:
{x0, y0, x1, y1}}`; `x`, `y` top-left, in px of `#world`.

- Root centred on (0, 0). Each side is a column of main branches stacked downwards from the root's top edge, in the
  order of `root.children`; children right of their parent (left side: mirrored), a parent centred on its
  children's block; `gapX` 48 between depths, `gapY` 12 between sibling blocks.
- Stability: a new main branch (at the end of its side) moves no node; a node added inside a branch moves nothing on
  the other side and nothing above that branch on its side. The branches below it on the same side move down
  (they must, to make room). So the root sits at the top of its columns, not at their vertical middle.
- A main branch without `side` (added by an accepted proposal: the store sets none) is placed on the lighter side,
  in order, until the page saves one.
- Folded node: descendants not placed, `folded` = their count.
- `measure(text, isRoot)` → `{w, h}`, injected by the page (real text measuring). Default `estimate`: greedy word
  wrap at `LAYOUT.maxW` = 240 px, larger font for the root.

### Indented list

| Function | Effect |
|---|---|
| `parseOutline(text)` → `[{text, children}]` | Indent by tabs or spaces (any consistent width, tab = 4), bullets `-` `*` `+` `1.` `1)` dropped, blank lines ignored |
| `fromOutline(text, o)` → `{map, truncated}` | One top-level line: the root; several: under an untitled root; `truncated` past 2 000 nodes |
| `insertOutline(map, parent, text, o)` → `{map, ids, err?}` | Paste a list under `parent` (`err: "limit"`: nodes up to the limit kept) |
| `exportOutline(map, {from?})` | Markdown list `- text`, two spaces per level, folded branches included, newlines in a node become spaces |

`exportOutline(fromOutline(x))` gives the canonical form of `x`; `exportOutline(fromOutline(exportOutline(m)))` =
`exportOutline(m)`. Sides and colours are not in the text.

### Proposals

`applyProposal(map, prop, removed = [], o)` → `{map, applied, ignored: [{i, op, reason}], ids: {ref: node id}}`:
applies `prop.ops` in order on one new map (record it as one undo step), as the store does at `accept`: a preview,
or the map shown until the store answers (its map and `mt` are then adopted). `removed`: what the Director
unticked, op indexes (numbers) or strings, refs of adds and node ids as in the store's `drop` (every op whose `ref`
or `id` it is). `prop` leaves `map.pending` (by `pid`) and `pmt` moves; `mt` / `mby` (`o.by`, default `director`)
only when something was applied. Nodes added are `by: "producer"`. An add's `ref` names its node for the following
ops (`parent` / `id` may be a `ref` or a real id).

| `reason` | Op ignored when |
|---|---|
| `removed` | unticked, or built on an unticked add (transitive) |
| `dep` | built on an add ignored for another reason (transitive) |
| `gone` | its node or parent does not exist (any more) |
| `root` | it deletes or moves the root |
| `cycle` | it moves a node under itself or a descendant |
| `limit` | the map has 2 000 nodes |
| `empty` | `add` / `rename` with empty text (the store refuses such a proposal at `propose`) |
| `op` | unknown `op` (same) |

`rejectProposal(map, pid, o)`: the proposal leaves `pending`, `pmt` moves, not `mt` (`err: "gone"` if absent).

### Undo / redo

`history(limit = 100)` → `{record(before, after), undo(current), redo(current), canUndo(), canRedo(), clear(),
size()}`: snapshots of the maps (never changed in place, so cheap to keep). `record` after each operation that
changed the map (same object: nothing recorded) clears the redo; `undo` / `redo` return the map to show, or `null`.
Oldest steps dropped past `limit`. The snapshots hold `pending` too: the window keeps the current map's
`pending` and `pmt` when it shows an undone / redone map, otherwise a proposal that arrived since would vanish.

## Not verified

- The page model's tests run in Node on the dev PC (WSL); the Chromium path of `tests/test_mindmap.py` (used on a
  host without Node) has not been run.
- Indented list: the store's `new` takes "root on the first line, no bullet" and refuses more than one top-level
  line or past 2 000 nodes; `parseOutline` reads that form too, `exportOutline` writes `- ` on every line,
  `fromOutline` truncates instead of refusing.
- No window uses the model yet: keyboard editing, real text measuring and the i18n label `untitled` come with the
  window.
