# Announcements on the screen

Parent: [module `speak`](README.md).

What a spoken announcement is about is shown while it is said, then until it is looked at. Never done: opening a window, moving
the view, taking the focus, changing the selection of a window.

## What shows

| Where the item is | Outline (slate) on |
|---|---|
| Its window is open and in sight | The window, and the item inside (row and block of "To decide", row of "To do"). A message of the Producer: no outline, a [line in the margin](#line-of-a-message) |
| Folded | Its bar, its card in a box, and the button that leads there |
| Closed, in a box or out of sight | Its card in a box, and the button: "Pending (n)", "To do (n)", line of the task or of the meeting on the card of its PC, else History; Memory for a condition |
| Phone | "n to decide", or the menu button then its entry; the row once the list is open |

| Rule | Value |
|---|---|
| Header buttons | Outlined inside their edge: clear of the text beside them and of the phone banner |
| Pulse | Soft, 5 s, then the outline stays still. No pulse with reduced motion, nor for the line of a message |
| Banner | One, at the bottom (at the top when it would cover the field in use); under the header on a phone, away while the keyboard, a panel or the menu is open. Last sentence, `+n` for the others; a sentence about several items lists them. A click opens the item |
| Word before the sentence | What the item is now: a question filed since as a thing to do reads "To do" and leads there |
| Ends | Pointer, wheel or key in the window that shows the item (after the pulse), click on it, on what leads there or on the banner, `×`; item answered, filed or lifted; else 30 min. Looked at on one screen: gone from all |
| Shown on | Screens whose voice is on, and phones (which never speak); not in read-only mode |
| Voice that fails | The banner shows all the same |
| Sentence of the Producer | `<!-- say <ids>: … -->`: ids of tasks, open registry items or meetings, whatever they became. No id, or none found: its message |

Limit: a window in the view but behind another one counts as in sight; the banner still leads to it.

## Line of a message

| Rule | Value |
|---|---|
| Where | `::before` of `#chat .b-mae[data-item]`, in the margin left of the text, over the height of the message (time included): absolute, so the text does not move |
| Look | `--sig`, rounded, still; 3 px on the screen down to a zoom of 1/4, as the outline |
| Gap with the text | 11 px (margin of 28 px); 6 px on a phone (margin of 14 px) |
| When | Same start and same end as the outlines |

## How it works

| Part | Role |
|---|---|
| `/api/state` `speak_said` | `[{id, at, text, refs: [{kind, id}]}]`, the last 6, in memory (`announce.py` `show`, `shown`) |
| `POST /api/m/speak/seen {id}` | Looked at or closed (`looked`) |
| `desk.find(ref)` | Where the item is now, what to point at, how to open it (`deskFind`, `web/static/app.js`; [modules](../../docs/modules.md)) |
| `static/said.js` | Banner, outline and line. Both marks are a style sheet of selectors, not classes: the desk rewrites its elements |

## Not verified

In a real browser (`InTheBrowser` in `tests/test_speak_watch.py` covers the outline on "To decide" and its row, on "Pending (n)" when
that window is out of sight, on "To do (n)", the banner that opens the item, and on a phone the banner and "n to decide", upright and
on its side, and the line of a message: both themes, zoom, scroll, phone; `tests/test_speak_said.py` runs the logic in node on a fake page):

- phone: outline of the menu button and of its entries;
- look in both themes and at several zooms, card in a box, folded window, full screen, field under the banner, reduced motion.
