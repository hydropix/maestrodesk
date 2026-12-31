# Card « Machines »

Parent: [architecture](architecture.md). Related: [desk-layout](desk-layout.md) · [phone](phone.md) · [modules](modules.md#desk-side).

One card for all the PCs (`pcs`, `PCS_ID`): a row of fixed height per PC and a pane for the chosen one. Its size and place only
change by the user's hand. Code: `web/static/pc-list.js`, `web/static/pc-list.css`; what a PC says (state, tasks, badges, notes) and
the card of one PC: `web/static/pc-cards.js`; dials and gauges: `web/static/pc-gauges.js`.

## What goes where

The row only informs. Nothing in it has an action, a link or a cursor of its own; tooltips give the details. Three gestures, for the whole row:
choose the PC (click, Enter), change its place (drag, Alt + ↑ ↓), take it out to its own card (drag onto the floor; keyboard:
Enter, then « Detach » in the pane). Every command is in the pane. The pane does not repeat
its row, always in the list of the same card: only the name comes back, as its title (two panes on a wide card), and the quotas,
with the time of each reset.

| Element | Row | Pane |
|---|---|---|
| Name | Text | Shift + click = rename; a plain click does nothing |
| Working, idle, off | Light and words | — (off with a meeting open: said here, the row counts the meeting) |
| « Detach » (icon), buttons of the modules on the first line (`place: 'state'`: screen, shut down) | — | Icons |
| Quota | Small dial: 5 h share, ring of the week | One compact line, 5 h and week: share, lead on the pace, reset (`machChips`); a second line rather than a cut one |
| CPU, memory, GPU, disk | Four small gauges (`pcsMini`): CPU, memory and VRAM shares, free disk. On hover: CPU peak, amounts of memory and VRAM, GPU load and heat, name of the disk and the others, age of an old reading | — |
| Your turn, lines of the modules (shutting down…), alerts, sign-in to redo (`pcsNotice`) | Third line, text: the first of them, `+n` for the others, a line that can be acted on in the pane (shutdown under way) before the rest; else the oldest task, else the last one. On hover: all of them | Only those with a button (« Done », line of a module that can be clicked), first in the scrolled part: the pane does not move |
| Running tasks and meetings | Their number | Tiles in one column, oldest first: one that starts goes last, a blocked one stays in place |
| Ended less than an hour ago | — | Tiles after the running ones |
| Tasks, Meetings, Asleep, links of the modules, « + Meeting » | — | Bottom line; the open list scrolls above it. One tab is always open: Tasks when the page opens and each time a PC comes to the pane (`pcs.tabs`, not kept in the layout). Tasks lists those that have no tile above |
| Question or action waiting | Thin slate outline | Same |

The card of a detached PC (`machineHtml`) and the panel of the phone, seen without the list, say everything. The tabs of the panel follow
the rule of the pane; those of a detached card stay as the user left them (`open.mh`, `open.mo`).

## Frame

The see-through tray of the cards of PCs, `.mat` (its background and shadow come from `app.css`, not copied), with the solid plate
`.dev` in it: the floor shows around the plate and behind the title. Margins 22 px (14 when the pane is under the list) instead of 30, so that the list and the pane
keep their room at the size already saved. Phone: neither.

## Rules

| Subject | Rule |
|---|---|
| Columns | From the width of the card only (`PCS_COLS`): pane under the list below 900 px, beside it from 900, second pane from 1500 (the PC chosen before) |
| Size | 1000 × 560 at first, 380 × 320 at least; corner `.win-rs`; kept in `sizes.pcs`. Place in `pos.pcs`; first one: a free place beside the console |
| Order | Drag of a row (mouse: anywhere; finger, stylus: its handle, a mark and not a button), Escape cancels. Keyboard: Alt + ↑ ↓ on the row; ↑ ↓ alone move the focus, Enter chooses |
| | A PC never seen goes last; one gone from the registry finds its place again when it comes back. The activity never moves a row |
| Drop of a row (`pcsZone`) | Over the card: the order, the rows make room. Over the floor of the desk: own card there; a dashed outline « Detach here » shows its place and size, and the list does not move. Over another window, a bar, outside the page, or a PC already detached: nothing, forbidden cursor |
| Own card | Dropped on the floor: card `m:<machine>` where the outline was (20 px grid), even over a neighbour; the view does not move. « Detach » in the pane: same card, at the place it had last if nothing is there now, else at a free one (beside the card « Machines », or to the right of everything): no other window moves; 580 × 620 at first, its own size (`sizes['m:<machine>']`), what does not fit scrolls. Its row stays, with a mark; a click on it goes to the card, which has « Put back » |
| Put back by a drop (`pcsBackDrag`) | The card `m:<machine>` moved (mouse: anywhere; finger, stylus: its handle) until the **pointer** is over « Machines », the held card aside: dashed outline « Put back here » on its row, « Machines » outlined, held card faded. Dropped: same as « Put back », the PC chosen, its row where it was in the order (the held card hides the list: no place to aim at). An overlap without the pointer, another window in front of « Machines », a bar: an ordinary move |
| | Escape during the move, over « Machines » or not, or a second finger: the card goes back where it was taken. Its place from before the drag stays in `pos`, for the next « Detach » |
| Redraw | Each row and each pane is written alone, only if what it says changed (`machPut`): scroll, focus and name being typed stay. During a drag the rows slide (`transform`); a PC that comes or goes waits for the drop, and so does the reload after a change on another PC (`laySafe`) |

Layout key `pcs`: `{order, sel, prev, out}` (`pcsSaved`).

## Phone

« PC » opens the list, in words instead of gauges; a touch on a row opens the panel `m:<machine>` (`paneHtml` too). The phone has its own
layout: it reads the order of the desktop one (`pcsCommon`, `GET /api/layout?c=desktop`) and never writes it; no reordering nor
detaching there. The rows keep their height there too: three lines of text, then the figures on one line (two kept free below 390 px wide). No button on the rows either: the commands are in the panel.

## Going back

`pos['m:<machine>']` of the layouts written before this card is never removed: an older desk puts its cards back where they were,
unless a PC has been detached since and its card moved, by hand (drop on the floor included) or because its place was taken.

## Not verified

- With a finger or a stylus: handle of a row, scroll of the list, phone panels; a detached card put back is tested with emulated touch only.
- A real desk with its many windows: first place of the card.
