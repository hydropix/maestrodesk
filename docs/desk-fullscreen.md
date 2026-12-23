# Full screen of a window

Parent: [architecture](architecture.md). Related: [desk-scale](desk-scale.md) · [modules](modules.md#desk-side) · module
[`screen`](../modules/screen/README.md).

Contents of the desk open and grow inside the app: neither a browser tab nor a separate window (as of 2026-12-23).
Code: `web/static/app.js` (`winFull`, `scrollKeep`, `fullNews`), `web/static/app.css` (`winfull`). Tests:
`tests/test_fullscreen.py`, `tests/test_fichier_dans_app.py`.

| Content | How it grows |
|---|---|
| File window (document, text, image, video, sound, PDF, HTML page), task report | Button "Full screen" in the title bar (`FULL_BTN`), before the fold: the window covers the whole app. Same button or Esc: back to the size and place of before |
| Viewer `#lb` (attachment, image, video, link to a file) | Already covers the app; × or Esc |
| Screen of a PC | Its own full screen (browser API, captures the keys): [module `screen`](../modules/screen/README.md#card-of-the-desk) |
| What the browser cannot show (unreadable video, image or sound, unknown format) | Reason and "Download" button |
| Phone | No button: the panel of a window already fills the screen. PDF: card "Open in the reader" (download, system's reader); video: player in the panel |

| Rule | Detail |
|---|---|
| Element not moved | Classes only: `full` on the window, `winfull` on `<html>`. `#world` loses its transform, so `position: fixed` covers the app. Frame, player, typed text go on (moving an iframe in the page would reload it) |
| Not the browser's full screen | It makes everything outside the element inert: toast, viewer, dictation |
| Desk behind frozen | `V`, `pos` and `wins` are not touched; wheel, drag, double-click, F and Ctrl + / − / 0 do nothing; the state is not in the layout, no reload by the layout sync meanwhile |
| Scroll | The block at the top stays at the top when the width changes; not scrolled meanwhile = exactly the scroll of before |
| Never by itself | Only a click enters. A window that arrives by itself stays behind and is announced in the bar ("1 new window", `.win-new`: leaves full screen and goes to it). A window the user opens from full screen leaves it. `desk_show`: quiet |
| Esc | After the viewer, the dictation and the small forms, which keep theirs. Not received while the focus is inside a PDF or HTML frame (the browser gives the keys to the frame): button of the bar |

Links that still leave the app: outside sites only (Markdown links, GitHub changelog, Claude app, `desk.cardLink` of a
module). `test_fichier_dans_app` lists them one by one. In the installed app they open in the real browser. A link to a file
of the desk is caught (`deskFileClick`), Ctrl, Shift and the middle button included.

One page takes the place of the desk, in the same window: the sign-in of a screen, on a click
([module `screen`](../modules/screen/README.md#sign-in-to-do-again)).

## Not verified

- Installed app (PWA) on a real PC, a real PDF in full screen, two screens, tablet, Firefox and Safari.
