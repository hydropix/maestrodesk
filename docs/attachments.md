# Attachments from the desk's input fields

Parent: [architecture](architecture.md).

Ctrl+V of an image (or files), drag and drop, paperclip. One set of pieces on the page (`app.js`): `piecesAdd`
(type `PIECE_EXT`, at most `PIECES_MAX` = 10 per message, `PIECE_MAX` = 20 MB each), `uploadPiece` →
`POST /api/upload` → `~/.dispatch/uploads/YYYY-MM-DD/` on the host (`web/uploads.py`: sanitized name, 30 days,
1 GB), thumbnails `pjHtml` (`.pj-it`). `clipFiles(e)` reads the paste: a clipboard that also holds `text/plain`
(spreadsheet, word processor) is a text paste, left to the browser.

## Fields with dictation, as of 2026-12-19

| Field (`data-dict`) | Where | Recipient | Paste of an image | How the image arrives |
|---|---|---|---|---|
| console `#msg` | Producer console | Producer (host) | yes (also drop, paperclip), strip `#pj` | `send(text, true)`: upload, then one `[pièce jointe : <host path>]` line per piece after the text; the Producer reads the file |
| `talk` | free discussion window | host session (`web/chats.py`) | yes (also drop, paperclip), strip `.dl-pj` | `/api/talk/say` `attachments: [rel]`, copied into the session's `work/pj/` |
| `reply` | "To decide": answer (`q-reply`); "To do": question (`af-ask`) and why of a drop (`af-drop`) | Producer | yes, strip `.fld-pj` under the field | `send(text, input)`: same lines as the console |
| `follow` | task window, message to the lead | worker PC (`/api/task/follow-up`) | no | none: no copy from the host to a PC |
| `meet` | meeting window | worker PC (`/api/meeting/say`) | no | none |
| `subj`, `ctx` | new meeting form | worker PC (`/api/meeting/open`) | no | none |
| `ask` | task window, "Where are you at?" | Haiku on the host, task activity only | no | none |
| `aside` | aside (module `aside`) | `claude -p --tools ""` on the host | no | none: no file access |
| module kinds (`desk.dictKind`) | module windows | the module's | the module's own handler, or `pieces: true` | `pieces: true`: `send(text, input)` to the Producer, or the module reads `fieldPieces` |

## Dictation fields that take pieces

- `DICT_KINDS[kind].pieces = true` (core: `reply`; module: `desk.dictKind(name, {pieces: true, ...})`): a delegated
  `paste` listener on `document` takes the files of `[data-dict] input, textarea` of that kind. A field whose own
  handler already called `preventDefault` (discussion, a module) is left alone.
- Pieces are kept in `fieldPieces` by input id (an id `fld-<n>` is given to a field without one), so a re-render of
  the card (`qRender`, `renderTodo`) keeps them: `dictField` writes the strip `.fld-pj[data-fpj=<id>]` after the field,
  `fpRender` redraws it in place; × (`data-fpj-x`) removes one.
- `send(text, input)` uploads the field's pieces, cites them like the console's and drops them once the message is
  in the transcript; on failure they stay with the field. "To decide" and "To do" accept an image with no text.

## Tests

| Test | Covers |
|---|---|
| `tests/test_coller_images.py` | Chromium (skipped in `rapide`): text paste not intercepted, image → strip under the answer of "To decide", kept by a re-render, ×, send → `/api/upload` + attachment line with the real host path; message to the worker: paste left alone |
| `tests/test_discussions_ui.py` | Discussion pieces sent through `/api/upload` and copied into the session |

## Not verified

- `tests/test_coller_images.py` and the shared `pjHtml` / `clipFiles` (console, discussion) have not run in a
  browser (no Chromium on the development PC, CI paused): to run on the host before the deploy.
- A real Ctrl+V of a screenshot (system clipboard) in the "To do" fields, and the strip on a phone.
