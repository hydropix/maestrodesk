# Mind map: page model

Parent: [mindmap](mindmap.md) (data format, store, API). Related: [desk-scale](desk-scale.md).

`web/static/mindmap.js`, no DOM, loaded by `index.html` before `layout.js`; one global `MindMap`. Tests:
`tests/test_mindmap.py` (JS cases in Node when on the PATH, otherwise in headless Chromium). Data: `Map`, `Node`,
`Prop`, `Op` as in [mindmap](mindmap.md#object); node ids made on the page: `k` + 8 hex by default.

## Operations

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
| `moveNodes(map, ids, parent, index?, side?, o)` | Several nodes as one operation: the top nodes of `ids` (`topLevel`), in tree order, from `index` on; `index` counts once **all** of them are taken out. Same place and side: the same map | `root`, `cycle`, `gone` |
| `topLevel(map, ids)` | `ids` without the nodes whose ancestor is in `ids`, in tree order (preorder); unknown ids dropped | |
| `dropTarget(map, pos, ids, x, y)` | Drop of a dragged selection at (`x`, `y`) in layout coordinates (`pos` of `layoutTree`): node under the point, its top quarter = `before`, bottom quarter = `after`, middle = `child` (last); the root = `child` on the side of the point. → `{mode, target, parentId, index, side}` for `moveNodes` | `none` (no node there), `self` (on a dragged node: no mark), `cycle` (under a dragged node, with `target`) |
| `indent(map, id, o)` | Last child of its previous sibling (a main branch: previous on its side) | `root`, `first` |
| `outdent(map, id, o)` | Sibling just after its parent; to the root level, keeps the side of its old parent | `root` (root or main branch) |
| `reorder(map, id, delta, o)` | Moves among its siblings (`-1` up, `+1` down); a main branch among those of its side | `root`, `edge` |
| `toggleCollapse(map, id, value?, o)` | Folds / unfolds (`value` omitted: toggles) | `root`, `leaf` (no child) |
| `setColor(map, id, color, o)` | Sets or removes (`null`) the colour | `color` (not a token or `#rrggbb`) |
| `colorOf(map, id)` | Own colour or nearest ancestor's | |

- A node that becomes a main branch gets a side (the lighter one: fewer main branches, ties to the right, so
  right, left, right...) and the least used palette token, unless it brings its own; a main branch moved deeper
  loses both and inherits its new branch's.

## Layout

`layoutTree(map, {measure?, gapX?, gapY?})` → `{pos: {id: {x, y, w, h, depth, side, color, root?, folded?}}, bounds:
{x0, y0, x1, y1}}`; `x`, `y` top-left, in px of `#world`.

- Root centred on (0, 0). Each side is a column of main branches in the order of `root.children`, top to bottom,
  centred vertically on the root: half its height above the root, half below (balanced). Children right of their
  parent (left side: mirrored), a parent centred on its children's block (so every level is balanced around its
  parent); `gapX` 48 between depths, `gapY` 12 between sibling blocks.
- Stability: a change on one side (new main branch, node added, folded, unfolded, dragged in or out) never moves
  the root nor the other side; the nodes of that side shift together (a new main branch at the end of its side
  raises the others by half its height + `gapY`), and the top-to-bottom order is always the order of
  `root.children`: keyboard siblings, `moveBy` and the `before` / `after` of `dropTarget` keep their meaning.
- A main branch without `side` (added by an accepted proposal: the store sets none) is placed on the lighter side,
  in order, until the page saves one.
- Folded node: descendants not placed, `folded` = their count.
- `measure(text, isRoot, depth)` → `{w, h}`, injected by the page (real text measuring; `depth` 1 = main branch,
  drawn bold). Default `estimate`: greedy word wrap at `LAYOUT.maxW` = 240 px, larger font for the root.

## Indented list

| Function | Effect |
|---|---|
| `parseOutline(text)` → `[{text, children}]` | Indent by tabs or spaces (any consistent width, tab = 4), bullets `-` `*` `+` `1.` `1)` dropped, blank lines ignored |
| `fromOutline(text, o)` → `{map, truncated}` | One top-level line: the root; several: under an untitled root; `truncated` past 2 000 nodes |
| `insertOutline(map, parent, text, o)` → `{map, ids, err?}` | Paste a list under `parent` (`err: "limit"`: nodes up to the limit kept) |
| `exportOutline(map, {from?})` | Markdown list `- text`, two spaces per level, folded branches included, newlines in a node become spaces |

`exportOutline(fromOutline(x))` gives the canonical form of `x`; `exportOutline(fromOutline(exportOutline(m)))` =
`exportOutline(m)`. Sides and colours are not in the text.

## Proposals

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

## Undo / redo

`history(limit = 100)` → `{record(before, after), undo(current), redo(current), canUndo(), canRedo(), clear(),
size()}`: snapshots of the maps (never changed in place, so cheap to keep). `record` after each operation that
changed the map (same object: nothing recorded) clears the redo; `undo` / `redo` return the map to show, or `null`.
Oldest steps dropped past `limit`. The snapshots hold `pending` too: the window keeps the current map's
`pending` and `pmt` when it shows an undone / redone map, otherwise a proposal that arrived since would vanish.

## Not verified

- The page model's tests run in Node on the dev PC (WSL); the Chromium path of `tests/test_mindmap.py` (used on a
  host without Node) has not been run.
- Indented list: the store's `new` reads the same forms (bullets, several top-level lines under a root without text,
  [mindmap](mindmap.md#indented-list-newtext-mindmapsparse_outline)) but refuses past 2 000 nodes (413) where
  `fromOutline` truncates.
- Used by the desk window ([mindmap-desk](mindmap-desk.md)): real text measuring and the i18n label `untitled` are
  passed there; its browser test has not run yet.
