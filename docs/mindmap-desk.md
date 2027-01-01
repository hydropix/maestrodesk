# Mind map: desk window

Parent: [mindmap](mindmap.md) (data format, store, API). Sub-page: [mindmap-proposals](mindmap-proposals.md)
(panel, preview, accept / refuse of the Producer's proposals). Related: [mindmap-page](mindmap-page.md) (model
`mindmap.js`) · [postits](postits.md) (the card model copied here) · [desk-scale](desk-scale.md).

`web/static/mindmap-ui.js`, one global `MMUI`, loaded by `index.html` after `mindmap.js` and before `layout.js`
(which loads `app.js`); its functions use the globals of `app.js` at call time only, and `app.js` calls
`MMUI.init()` just before it restores the windows. `app.js` keeps hooks only (listed below). Styles: `app.css`,
classes `.mmap-*` (`.mm-*` belongs to the mini-map), tokens `--mmap-*` in both theme blocks. Texts `ui.mm_*`.

## Card (folded)

| Item | Behaviour |
|---|---|
| Window | Layout window `m:<map id>` (`wins` type `mindmap`: `{map}`), 240 px wide: kicker « Mind map », ×, root text (3 lines), « n idées », badge « n propositions » when proposals wait. Moved, filed in boxes (box kind `mindmap`), restored at reload; closed at the first read if the map no longer exists (`MMUI` sync) |
| PC cards | Detached machines (phone: all) are `m:<machine>` too: `isMach(id)` (`app.js`) = `m:` **and** not a `mindmap` window (mini-map, phone « PC » list, removal of machines that left) |
| Unfold | Double-click on the card (capture listener on `#vp`, element under the pointer: the drag captures the pointer there), or Enter / Space on its face (a click without moving focuses it). The unfolded state is not stored |
| Create | Floor menu « + Nouvelle mind map » (shown when `/api/state` has `mindmaps_rev`): `new` with the title « Sans titre », card centred on the clicked spot, unfolded with the root in edit mode (text selected) |
| Close | ×: the window closes, the map stays; toast « Mind map fermée · Rouvrir » (8 s). The floor menu lists up to 6 closed maps (live, neither on the desk nor in a box, most recent first): « Rouvrir « titre » » |
| Phone | Card in the list and in the boxes, full screen with « Ouvrir sur PC pour lire et modifier cette mind map. »; never unfolds |
| Producer | `desk_show("mindmap", id)`: `deskKey` `m:`, opener `MMUI.openCard`, automatic box item `mindmap`. `desk_close`: waits while the map is unfolded |

## Unfolded map

| Item | Behaviour |
|---|---|
| Scene | `.mmap-scene` in `#world` (`z-index` 1 000 000, above `restack`'s): `.mmap-veil` (near black 58 % / warm brown 42 % light, like the desk's `--scrim`) resized at each `applyView` (`MMUI.view()`) to cover exactly the screen; `.mmap-frame` (no pointer events: clicks go to the veil), a desk window kept at the size of the interface (`--ui-k`) whatever the zoom by `scale(uiK / zoom)`, redrawn on `resize`; sizes here × `--ui-k`: chassis `.mmap-win` (`--dev-bg`, `--dev-sh`, 22 px) at `WIN_M` = 20 px from the viewport, inset screen `.mmap-scr` (`--scr-bg`, `--scr-sh`, 14 px; `WIN_PAD` 12 px, title bar `WIN_BAR` 46 px); `.mmap-layer` at the card's centre with the links (`svg`) and the nodes, clipped (`clip-path`) to the inset screen. Title bar `.mmap-wbar` in `#vp` (`--ui-k` too, so it stays in the band of the frame; its events stop there): `.wtile` with `WIN_ICO.mm`, root text, « Mind map · n idées », « Replier » (`.mmap-fold`), × (`.mmap-wx`: folds like « Replier », the card stays on the desk at its place; only the card's own × closes it). Nodes follow zoom and pan with the desk (no zoom of their own). The card is hidden meanwhile, `body.mmap-on` hides the HUD (the toast stays) |
| Layout | `MindMap.layoutTree` with the real measure: a hidden `.mmap-node.mmap-meas` (same box as the nodes: padding 8 / 12 px, line 20 px, root 26 px, max 240 px), main branches measured bold (`mmap-d1`, `depth` given by `layoutTree`), fractional width (`getComputedStyle`) rounded up + 1 px (otherwise a text wraps out of its box), cached by style and text |
| Camera | At opening: root + first level framed in the inset screen (`scr()`), zoom between 0.5 and 1 (a first level too big: centred on the root at 0.5). Keyboard moves bring the selected node back into the inset screen only when it leaves it. Folding gives back the desk view of before (`goView`); the desk selection is untouched |
| Mouse | Veil: drag = pan (3 px threshold, `panBy`), click without moving = nothing (validates an edit in progress; only « Replier » and × fold), right button = nothing (no floor menu). Wheel and middle button go on to the desk (zoom, pan). Node: click selects, Ctrl / Shift + click adds to or removes from the selection, drag moves ([below](#drag-and-drop)), double-click edits, right click opens [its menu](#context-menu). « Replier » and × in the title bar. Never the desk's double-click (« Tout voir ») |
| Selection | `sel` = the focused node (arrows, edit, new nodes); `multi` = a multiple selection (Ctrl / Shift + click; a plain click, an arrow or Escape brings it back to one node). Delete, Space, colour, copy and drag act on its top nodes (`MindMap.topLevel`), one undo step. Selected nodes get a 1.5 px `--sig-t` ring and a `--sig-halo` glow, the focused one of a multiple selection a second `--sig-rim` ring |
| Node controls | « + » (22 px round key on the outer bottom corner, shown on hover; the root has one per side): new child, edited. Chevron on the outer edge of a node with children: folded = always shown, `› n` with the count of hidden ideas; unfolded = on hover, folds. Neither takes the focus, neither starts an edit on double-click |
| Colours | Each main branch has its colour (palette token given by the model when it becomes a main branch; one without colour, from an accepted proposal, shows `PALETTE[i % 8]` by its rank under the root); its descendants inherit it (link). A main branch shows it as an 8 px LED (`.mmap-d1::after`; `::before` is the dashed frame of a proposal), no tint, no coloured border. Palette `--mmap-c0`…`c7` = desk colours only, themed by the desk tokens: `--sig` (slate), `--tu-out` (sand), `--ok-t` (sage), `--ico` (grey), `--sig-t`, `--tu-cm`, `--txt2`, `--grip-dot`; no orange, violet nor teal (`test_window_look`) |
| Look | Direction « A · Fenêtre » (2026-12-20): the desk's own materials. Ideas = cards (`--card-bg`, `--card-sh`, 12 px; text `--txt-soft`, main branches bold `--txt-h`), root = a key (`--key-bg`, `--key-sh`, `--key-txt`, 14 px, Space Grotesk), « + » and chevron = small keys, edit = an input (`--in-bg`, `--in-sh`, `--sig-rim` ring), menu hover `--track`; selection, drop marks and ghost in the slate signal colour (`--mmap-sel` = `--sig-t`), card accent, badge and current proposal in `--sig`. The folded card is a desk chassis (`.dev`, 22 px). The card's own focus ring stays the desk's `--focus` |
| Fold | Escape (outside an edit), « Replier », × of the title bar (the card stays); × of the card and `closeWin` fold first, then close the card: edit validated, pending save sent; the next unfold waits for its answer (otherwise it would start from a stale `mt` and get 409) |

### Keyboard

One `keydown` listener on `window` (capture), `stopImmediatePropagation` for every key while a map is unfolded:
no listener of the desk runs (`document`, `world`). Only Ctrl + / − / 0 (desk zoom) go through.

| Key | Selected node | In edit |
|---|---|---|
| Tab | New child, edited | Validates, then new child |
| Shift+Tab | Up one level (`outdent`) | Validates, then up one level |
| Enter | New sibling after it (root: child), edited | Validates |
| Shift+Enter | | Line break (folded to a space at the end of the edit: node text is one line, [mindmap](mindmap.md#object)) |
| F2, double-click | Edit (caret at the end) | |
| Any character | Replaces the text and edits | Typed |
| Escape | Folds the map | Validates without folding |
| Delete, Backspace | Deletes the node and its subtree (not the root), selects the next sibling, else the previous, else the parent | Text |
| ← → | Spatial: towards the outside of its side = first child, towards the root = parent; from the root: first main branch of that side | Caret |
| ↑ ↓ | Previous / next sibling (main branches: same side) | Caret |
| Space | Folds / unfolds the branch (chevron `› n`; selection: all its nodes with children, like the first one) | Space |
| Alt+↑ / Alt+↓ | Moves among its siblings | |
| Ctrl+Z, Ctrl+Shift+Z (Ctrl+Y) | Undo, redo (`MindMap.history`, 100 steps) | Native undo of the field |
| Ctrl+C / Ctrl+V | Copies the branch (multiple selection: each top node's branch) as an indented list / pastes a list under the node (`exportOutline`, `insertOutline`): `copy` / `paste` events, no `navigator.clipboard` (plain http) | Text |
| Shift+F10, ContextMenu | Opens the menu at the focused node | |
| Escape (selection, menu, drag) | Multiple selection: back to one node; menu: closes it; drag: cancels it (nothing moves) | |

### Drag and drop

Pointer down on a node (not the root) and 4 px of movement: the node, or the whole selection when it is part of it,
is dimmed and a ghost follows the pointer (count badge for several). Target = `MindMap.dropTarget` on the last layout
([mindmap-page](mindmap-page.md#operations)): node under the pointer, top quarter = before it, bottom quarter = after
it (bar between the siblings), middle = last child (frame around it); on the root, the side of the pointer. Back on a
dragged node: no mark, nothing happens. Under a dragged node: red frame, cursor « not allowed », and the drop only shows the toast « Impossible de déposer
une idée sur elle-même ou dans sa propre branche ». Drop = `moveNodes` (one undo step, saved); same place = nothing.
Near the screen edge (28 px) the map pans. The live re-read waits until the drop.

### Context menu

`.mmap-menu` in `#vp` (above the scene) at the pointer, styled like the desk's floor menu (radius 16 px, padding 7 px, items 11 px), kept on screen; acts on the selection. Items: Modifier (F2),
Nouvelle idée enfant (Tab), Nouvelle idée sœur (Entrée; not on the root), Plier / Déplier la branche (Espace; when a
node has children), Couleur (8 palette swatches + « Couleur de la branche » = own colour removed; not on the root),
Copier en texte (Ctrl+C), Supprimer (Suppr; not on the root). Several nodes selected: colour, fold, copy, delete only.
Keys: arrows / Tab move, Enter / Space press, Escape closes; a click beside it only closes it. « Copier en texte »
runs `document.execCommand('copy')` inside the click (user gesture) and fills the `copy` event with the list; toast
« Copié en texte : n idées », or « Copie refusée par le navigateur : utilisez Ctrl+C » when the browser refuses.

### Motion and level of detail

| Item | Behaviour |
|---|---|
| Layout changes | Nodes and their links move together from where they are drawn (rAF tween 180 ms, ease-out); a new node starts from its parent and pops in (`mmap-in`), a removed or folded one fades out (`mmap-out`, 200 ms, no pointer events). Sizes are never tweened |
| Opening / closing | The map grows out of its card, the veil fades in (`mmap-enter`); folding fades it out (`mmap-leave`: no pointer events, removed 200 ms later) |
| Reduced motion | `prefers-reduced-motion: reduce`: no tween, no animation, removals at once |
| Zoomed out | Levels of `lod.js` on `#world` (`lod-1` below 0.33, `lod-2` below 0.19, with hysteresis): no shadows nor controls; `lod-1`: texts of the root and main branches only; `lod-2`: the root's text only, nodes filled with their colour, thicker links. Sizes and layout unchanged |

### Edit

- A `textarea.mmap-edit` over the node; the text is applied live (`rename`, no undo step, layout follows), then
  `finishEdit` at the end: blanks folded, empty leaf deleted, empty root « Sans titre ».
- One undo step per edit, from the map before it; a node created by Tab / Enter and its text are one step; a node
  created and left empty leaves no trace (no step, no save).

## Save and live re-read

| Item | Behaviour |
|---|---|
| Save | Whole map (`save`, `by: director`) 500 ms after the last change. `baseMt` = the `mt` of the last server answer (the model stamps its own `mt` at each operation: never sent). One save at a time; a change during a save sends another one after it, from the new `mt` |
| 409 | Toast « Mind map modifiée ailleurs : la version du serveur est rechargée », the server map shown, undo history cleared, edit dropped |
| Other errors | Toast, retried 4 s later; 404: toast « Cette mind map n'existe plus. » |
| Leaving the page | `pagehide`: edit validated, pending save sent with `keepalive` (browsers cap such bodies at 64 KB: a larger map is lost when the tab closes within 500 ms of a change) |
| Live | `mindmaps_rev` of `/api/state` → summaries (`GET /api/mindmaps`), cards and box titles re-rendered. Unfolded map whose `mt` or `pmt` moved: `GET ?id=`, adopted only when nothing of ours waits (no edit, no pending or running save; otherwise our save gets 409 and reloads); `pmt` alone: only `pending` refreshed |
| Undo | The shown map keeps the current `pending` / `pmt` ([mindmap-page](mindmap-page.md#undo--redo)) |
| Proposals | Panel, preview, accept / refuse: [mindmap-proposals](mindmap-proposals.md). The live re-read refreshes `pending` there; `MMUI.flush()` sends the pending save and resolves on the answer (called before an `accept`) |

## Hooks in `app.js` and the files split from it

In `win-boxes.js`: `mbFiche`, the `box…` functions, the floor menu. In `phone.js`: `phTitle`.

`applyView` (`MMUI.view`), `isMach`, `deskKey` / `deskShow` / `deskTick` (close waits), `mbFiche` (`m:`), `closeWin` (`MMUI.closed`), × (`MMUI.close`), `boxKind`
(`m:`), `boxWin`, `boxFill`, `boxTabOf`, `boxOpenIt`, `boxItemOf`, floor menu (`data-fm=mm`, `.fm-mm`), `CORE_TYPES` +
`restoreWin`, `MMUI.init()`, `pollStep(MMUI.poll)`, `phTitle`, phone list "Open documents", `WIN_ICO.mm`.

## Upgrading

| Step | Why |
|---|---|
| `./deploy.sh web dispatch --accord --restart` | New `web/static/mindmap-ui.js` served by `app.py` (`STATIC_FILES`): desk restart; `i18n/*.json` belongs to the `dispatch` group |
| Reload the open desk tabs | New scripts |

## Tests

| Module | Covers |
|---|---|
| `tests/test_mindmap_ui.py` | Static (in `rapide`): served, script order, one global, hooks, texts. Chromium: floor menu → card + unfolded map, 20 ideas with the keyboard only, no text out of its box, saved, desk listeners never reached (F types), undo / redo / delete, wheel zoom and drag pan on the map, Escape folds and gives the camera back, double-click on the card / click on the veil, live re-read, 409, reload; `test_drag_fold_copy` (reduced motion): drag to another parent, drop under itself refused, « + » on hover, chevron folds (count) / unfolds, menu colour, pasted list given back by « Copier en texte »; phone card. `MAESTRO_SHOTS=<folder>`: `mindmap-*.png` (unfolded map, folded branch, menu, folded card; dark and light) |
| `tests/test_mindmap_ui.py` `test_bar_in_frame` | Title bar centred in the band of the frame at 1300, 1600 and 1900 px, screen scaling 100 % and 125 %, and after a resize while unfolded |
| `tests/test_mindmap_ui.py` `test_proposals` | [mindmap-proposals](mindmap-proposals.md#tests) |
| `tests/test_mindmap.py` | The model (`reorder` by one step among plain siblings included; `topLevel`, `moveNodes`, `dropTarget`) |

## Not verified

- `tests/test_mindmap_ui.py` Chromium part: run once on a host with Chromium (step 3), which found texts wrapping
  out of their box (width rounded by `offsetWidth`, main branches measured in normal weight). The fix (fractional
  width + 1 px, bold measure at depth 1) and the "no node overflows" check of `test_pc` have **not run** in Chromium
  yet (no browser on the dev PC; to run: `tests/run.sh mindmap_ui`).
- Step 4 (drag and drop, multiple selection, « + », chevron, menu, colours, tween and animations, level of detail):
  its Chromium test `test_drag_fold_copy` and the screenshots have **not run**; the script was only driven once in
  jsdom with the desk stubbed (chevron, « + », drag to a parent, refused drop, undo, multiple selection, menu colour
  and copy, delete, save, fold), with and without reduced motion. Never seen: the tween, the animations, the drop
  marks, the menu, the zoomed-out levels, touch dragging.
- Look of the card and of the unfolded map (both themes), the hint bar, focus rings: not seen by a human. The
  balanced layout (columns centred on the root) not seen in a browser either: the root's « + » per side, the tween
  when a side shifts.
- Window look « A · Fenêtre » (2026-12-20): frame, title bar, card nodes, key root, LEDs, clip to the inset screen,
  both themes, zoom 0.5 to 1, `lod-1` / `lod-2`: not seen in a browser (no browser on the dev PC); its Chromium checks
  (bar texts, inset screen at 32 / 66 / 32 / 32 px × `--ui-k`, « Replier » and × of the bar in `test_pc`) have **not run**.
- IME composition starting on a selected node (the first character may be lost), touch pan on a PC with a touch
  screen, two PCs editing the same map at once (409 path only in the test).
- Reaching a map: on the phone only through a box or `desk_show` (no phone menu entry, the phone keeps its own layout);
  on the PC, a closed map past the 6 most recent of the floor menu can only come back by `desk_show` (no list
  window yet).
- A machine whose name has the form of a map id (`m` + 8 hex) would share the card key `m:<id>`.
