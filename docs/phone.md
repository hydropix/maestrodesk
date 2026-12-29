# Phone: menu, reports to read, open documents

Parent: [architecture](architecture.md). Related: [desk-tools](desk-tools.md) · [postits](postits.md) ·
[desk-layout](desk-layout.md) · [modules](modules.md#desk-side).

Phone layout = `html.phone` (`PHONE_MQ` of `layout.js`): the conversation alone, everything else in panels opened from the menu
(☰). Panels and their stack (`phStack`, tied to the browser history): `web/static/app.js`, `---------- phone`. Menu, lists and rule
of the reports: `web/static/phone-menu.js`, `web/static/phone-menu.css`, loaded before `app.js` (its names are used at the call only).

## Menu

Fits in 360 × 780 without scrolling, with 12 tools. From top to bottom:

| Part | Content (`data-ph`) |
|---|---|
| Quota line | "Quota: 5 h 13 % · 7 d 42 %"; above 95 % in red |
| Counters | To decide (`questions`, blue above 0), To do (`af`), Running (`run`: running and queued), To read (`unread`). A touch opens the list |
| Tools, 3 per line | PC (`pc`), History (`hist`), Journal (`jr`) / Discussions (`talks`), Memory (`mem`), Documents (`ph-docs`) / Post-its (`pis`), New post-it (`pi-new`), Boxes (`ph-boxes`), then the entries of the active modules (`mod:<module>:<id>`; their `sub` is a tooltip), then Update (`upd`), only when there is one |
| Settings | Theme (`theme`), Notifications (`push`) |

A panel opened from the menu goes back to it ("‹ Menu", the phone's own back, Escape: `phVia`, `phUp`); opened from elsewhere, or
after a creation (post-it, box), it goes back to the conversation. "Boxes" lists the automatic box, the user's boxes and "New box".

## Reports to read

Only for the layout of class `phone` (`BOOT.cls`): a PC window made narrow keeps the rule of the PC.

| Subject | Rule |
|---|---|
| Report that ends | No window, nothing in the automatic box: banner "Task finished" (12 s), then "To read" |
| To read (`phUnread`) | `done`, `failed` or `interrupted`, not opened on the phone (`read` of the layout), ended less than 12 h ago (`READ_AFTER`, the delay of the History window) |
| Archived | Opened, or older than 12 h. Nothing is deleted: "Archives" of the same screen, then the journal |
| Failure (`failed`, `interrupted`) | To read until it is opened, or until "Mark all read". Kept in the layout (`inbox.ko`, 100 at most) because `/api/state` only sends the recent tasks |
| Failure that ended while the phone was closed | Taken at the next reading if it ended after `inbox.since` (12 h before the last one) and if the desk still sends it: 40 most recent tasks, and 20 per PC |
| Opened report | Read at once; its window closes when its panel is left. Kept open: pinned from a box (`wins[id].pin`), or shown by the Producer (`desk_show`) and not opened yet |
| First load after the update | Windows of reports and reports of the automatic box are removed (`phReportsOut`), without a read mark: less than 12 h = to read, the others archived, failures included. The user's own boxes are not touched |

The read marks of the phone and of the PCs are separate, as their layouts are.

## Lists

| Screen | Sections |
|---|---|
| "To read" / "Running" / "History" (window `hist`, `phHistHtml`) | To read (button "Mark all read"), Running, Questions (waiting for an answer), Archives. "Running" puts its section first. A row to read opens the report, the others the task |
| "Open documents" (`ph-docs`, `phDocsHtml`) | Open tasks, Files (documents, images, galleries), Others (meetings, discussions, asides, post-its, mind maps, windows of modules), most recent first |

One line per item: title cut on one line, project below, time on the right (day when older than 12 h and not today); "failed" or
"interrupted" in red before the project; why the task failed or waits, when the desk knows it, on lines of its own, never cut. Date of a window: when it was opened (`wins[id].at`, phone only), else the end of its task
or the day of its attachment.

## Not verified

- On a real phone: back gesture, touch, installed app, notch, text enlarged by the system.
- `test_boites.TestBoitesNavigateur.test_telephone`: skipped by the CI (touch drag), its path through "Boxes" has not run.
