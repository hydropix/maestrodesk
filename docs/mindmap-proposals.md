# Mind map: proposals on the desk

Parent: [mindmap-desk](mindmap-desk.md) (desk window `mindmap-ui.js`). Related: [mindmap](mindmap.md#operations)
(`propose` / `accept` / `refuse`, skip reasons) · [mindmap-page](mindmap-page.md#proposals) (`applyProposal`).

The Producer never changes a map: it sends proposals (`pending`, one sentence and a batch of operations). The
Director sees them on the unfolded map and accepts or refuses each one, whole or without some of its changes.

## Where they show

| Item | Behaviour |
|---|---|
| Folded card | Badge « n proposition(s) » (`pending` of the summary), on the desk, in boxes and on the phone |
| Panel | `.mmap-props` in `#vp`, top right, while the map is unfolded and proposals wait: title « Propositions du Producer · n », one block per proposal (its sentence, « n modifications », buttons « Voir sur la carte » / « Revenir à la carte », « Tout accepter », « Tout refuser »). Clicks, wheel and menus stop there (never the desk's); keys typed on its buttons are theirs (Enter, Space, Tab), Escape gives the focus back to the map. Rebuilt only when the proposals, the previewed one or its counts change |
| Previewed | One proposal at a time (`s.pv`): the first one when the map unfolds (not for a map just created), the next one after an accept or refuse, another on « Voir » or a click on its block; Escape or « Revenir à la carte » leaves it |
| Live | A proposal that arrives while the map is unfolded (`pmt` moved: re-read of `pending`) gets its block at once and the toast « Nouvelle proposition du Producer sur cette mind map »; it is not previewed by itself. A withdrawn one leaves the panel |

## Preview on the map

`preview(s)` runs `MindMap.applyProposal` twice on the current map, with the Director's removals: once whole (what
the accept would do: the ops it would skip are counted « n impossible(s) (idée supprimée entre-temps) »), once
without the moves, the deletions and the skipped ops (the map drawn, `s.drawn`). `s.map` is never changed by it.

| Change | Drawn as |
|---|---|
| `add` | New node, dashed border (`p-add`), dashed link |
| `rename` | New text, old text struck in a label above the node (`.mmap-was`), outlined (`p-ren`) |
| `move` | Node in its current place, dashed outline (`p-move`) and a dashed ghost link to its new parent (`path.mmap-pghost`) |
| `del` | Node and its subtree at 45 % opacity, text struck (`p-del`), links faded |

- Each changed node has a × (`.mmap-px`): its change leaves the proposal. Key removed = the `ref` of an add (the ops
  built on it go too, e.g. its proposed children), else the node id (every `rename` / `move` / `del` of that node);
  the same keys go to the store as `drop`. Counted in the block « n retirée(s) · Rétablir » (« Rétablir » empties
  them). Removals are kept per proposal while the page lives (`st.drops`, `mid|pid`), also when the map is folded.
- While a proposal is previewed the map is not edited (scene class `mmap-pv`): no selection, drag, edit, menu, « + »
  nor unfolded chevron; keys: Ctrl+Z / Ctrl+Y, Tab (to the panel), Escape. The hint bar shows the legend.

## Accept, refuse, undo

| Action | Behaviour |
|---|---|
| « Tout accepter » | Edit validated, pending save sent and awaited (`flush`, up to 3 tries; still not saved = toast, nothing accepted), then `accept` with `drop`. The server's map is adopted (its node ids), `baseMt` = its `mt`, and recorded as **one undo step** when something was applied. Toast « Proposition acceptée (Ctrl+Z pour annuler) », or « Proposition acceptée : n modification(s) ignorée(s) (idée(s) supprimée(s) entre-temps) » from `accepted[].skipped` (reason `removed` not counted: the Director's own choice) |
| Held meanwhile | `s.accepting`: keys, `apply` and the live re-read wait (a re-read would adopt the map and clear the undo history); the panel buttons are disabled |
| 404 | Proposal withdrawn or handled elsewhere: toast « Cette proposition n'est plus en attente », `pending` re-read |
| « Tout refuser » | Leaves the panel at once (`MindMap.rejectProposal`), `refuse` sent, toast « Proposition refusée ». Not an undo step (the map does not change) |
| Ctrl+Z after an accept | The map before the accept comes back and is saved; `pending` stays the current one: the accepted proposal does not come back ([undo](mindmap-desk.md#save-and-live-re-read)) |

## Tests

| Module | Covers |
|---|---|
| `tests/test_mindmap_ui.py` `test_proposals` (Chromium, reduced motion) | Proposals injected through the API: badge, preview (dashed adds, struck delete, old text, ghost link, map unchanged), × on two sibling adds in turn, × of an add takes its child, « Rétablir », accept (server map, toast, panel gone), Ctrl+Z (one step, saved, proposal not back), two proposals live, op skipped after a delete on the page (count, toast), refuse. `MAESTRO_SHOTS`: `mindmap-propositions-sombre.png` |

## Not verified

- `test_proposals` has **not run** in Chromium (no browser on the dev PC; to run: `tests/run.sh mindmap_ui`). The
  script was driven in jsdom with the desk stubbed and a fake store built on the model (preview marks, × and
  cascade, × on sibling adds one after the other, « Rétablir », Escape / « Voir », save flushed before accept, a poll during the accept, accept, Ctrl+Z /
  redo, live arrival, skipped op, refuse, 404).
- Never seen: the look of the panel and of the marks (both themes, zoomed out), the panel over a large map (it may
  hide nodes on the right), keyboard use of the panel, a proposal on a folded branch (its nodes may stay hidden).
