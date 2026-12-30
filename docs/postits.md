# Post-its (« pense-bêtes »)

Parent: [architecture](architecture.md). Related: [desk-tools](desk-tools.md) · [deploy](deploy.md) · [i18n](i18n.md).

A post-it is a short Markdown note on the desk, written by the Director (desk) or the Producer (`postit` tool): a
reference procedure, the commands to type for a recurring step. Fenced code blocks get a **Copy** button that is always
visible. Shared by every screen (PC and phone), stored by the desk server, never in the layout.

## Object

| Field | Value |
|---|---|
| `id` | `n` + 8 hex, made by the server (`web/postits.py` `ID_RE`) |
| `title` | ≤ `TITLE_MAX` = 120 characters, blanks folded; empty = first line of the body is shown |
| `body` | Markdown, ≤ `BODY_MAX` = 20000 characters; rendered by `mdDoc()` (`web/static/desk-md.js`), code blocks by `codeBlock()` |
| `by` / `mby` | Who created it / changed it last: `director` (the page) or `producer` (dispatch); anything else = `director` |
| `at` / `mt` | Creation / last change, epoch ms; `mt` strictly increases at each change (concurrent-edit check) |
| `gone` | Deletion time (epoch ms): still listed (toast Undo, « Supprimés » of the list), removed after `GONE_KEEP` = 7 days (1 day before 2026-12-16), id then kept in `dead` |

## Storage

| Item | Value |
|---|---|
| File | `postits.json` beside `layout.json` (an invalid file is copied to `postits.json.illisible-<date>` before being rewritten): `~/.dispatch/web/postits.json` (fallback `~/.dispatch/files/postits.json`) = `{version: 1, rev, at, notes: [...], dead: [...]}` — instance data, never in the repository |
| Writer | The desk server only (`web/postits.py` `Store`), operations applied under a lock, atomic write (temporary file + rename) into the first writable folder; read: the copy with the highest `rev` |
| Limits | `MAX_NOTES` = 300 live notes (413), `MAX_OPS` = 20 operations per request, one invalid operation = nothing applied |
| Revision | `rev` + 1 at each change, published as `postits_rev` in `/api/state`; the page re-reads `GET /api/postits` when it changes |

## API (same authentication, `X-Maestro: 1` and origin check as `/api/boxes`; body up to 256 KB)

| Route | Effect |
|---|---|
| `GET /api/postits` | `{rev, at, notes}`: live notes and those deleted less than `GONE_KEEP` ago (`gone` set) |
| `POST /api/postits {ops: [...]}` | Applies the operations in order → `{ok, ids, rev, at, notes}` (`ids` = ids of the created notes). Errors `PostitError(code, msg)`: 400 invalid, 404 unknown or deleted note (edit), 409 stale edit (`note` = the current note in the answer), 413 too long / too many, 503 not writable |

| Operation | Fields | Rule |
|---|---|---|
| `new` | `title`, `body`, `by` | Title or body required; the server makes the id |
| `edit` | `id`, `title?`, `body?`, `mt`, `by` | `mt` = the note's `mt` the editor started from, else **409** (nothing changed) |
| `del` | `id` | Marks `gone`; already deleted = no effect |
| `undel` | `id` | Clears `gone`; purged (id in `dead`) = no effect |

## Desk (`web/static/app.js`, section « Post-its »; `app.css` `.piwin`)

| Item | Behaviour |
|---|---|
| Look | "Taped card" (variant chosen by the Director on 2026-12-16): sheet of the desk's neutral `--paper` (`.pi-paper`, radius 6 px, shadow `--pi-sh`), small translucent grey tape strip at the top (`.pi-tape`, tokens `--tape`, `--tape-rim` in both theme blocks; overflows the window by 10 px, `overflow: visible`), no tint, no colour pill; no tape on the phone. Band: kicker « PENSE-BÊTE », title, ✎ (edit), fold, ⋯ (menu: Supprimer), × (closes the window, never deletes: see Close). Footer: author · date, « modifié par … » |
| Window | Layout window `n:<id>` (`wins` type `note`: `{note, min}`), placed and stacked like other windows, about 440 px wide, height from the content (body scrolls past 520 px). Restored at reload; closed at the first read if the note no longer exists |
| Folded | `winMin` (fold key): 200 × 150 card tilted −2° with the title (3 lines) and « n commandes » (fenced blocks) or « texte »; a click on it unfolds (handled on `#vp`: the mouse drag captures the pointer there), a drag moves it |
| Body | Selectable (`user-select: text`), inert: excluded from the mouse drag (`PI_INERT` in the `vp` pointerdown handler, also `DBL_KEEP`), `data-scroll` (wheel scrolls); in `MD_ROOT` (click on inline code copies it); copy button of code blocks always visible (`.pi-md .cb-copy`) |
| Create | Floor menu (right click without moving) « + Nouveau post-it » at the clicked spot, phone menu, `+ Nouveau` of the list: draft window `nd:<…>` in edit mode; `new` sent only on « Enregistrer » (window renamed `n:<id>`), « Annuler » leaves nothing |
| Edit | Title field + Markdown text, « Enregistrer » (the only `key hot`, Ctrl+Enter) / « Annuler ». 409: toast, text kept, the editor's base moves to the current version so a second « Enregistrer » overwrites. Deleted meanwhile (404): toast, text kept |
| Close | × (`piClose`, routed from the global `.win-x` handler): the note stays; toast « Post-it fermé (toujours dans Pense-bêtes) · Rouvrir » (8 s, reopened at its place). Text typed and not saved (draft or edit, `piDirty`): confirmation first (`piAsk` kind `discard`, « Non » focused / « Abandonner »); « Annuler » of the editor asks the same |
| Delete | ⋯ → Supprimer → confirmation inside the note (`.pi-ask`, `role=alertdialog`: « Supprimer ce post-it ? », « Non » focused / « Supprimer », Escape = Non), then: window closed, card taken out of its box, toast « Post-it supprimé · Annuler » (8 s, `undel`, reopened at its place) |
| Trash | List: « Supprimés (n) » (folded, `pi.list.bin`) = notes with `gone`, each with « Restaurer » (`undel`) until `GONE_KEEP` |
| Live | An open note is re-rendered when its content changes (another PC, the Producer), never while it is being edited; deleted elsewhere: closed |
| Boxes | Filed like any window (never while it is being edited): card key `n:<id>` (`boxes.KEY_RE` `^n:[\w-]{1,40}$`, `fiches.item_key` `k: 'note'`), header `{k: 'note', id, at}`, title read from the notes; taken out = opened. A note deleted by the Producer or on another PC leaves its card in the box (opened: « Ce post-it a été supprimé. ») |
| List | Tool window `pis` (title, author · date, count of commands; touch = the note; a trash button on each row asks inline « Supprimer ce post-it ? » (« Non » focused), then `del` + toast « Annuler » like the ⋯ menu; « Supprimés » below, with « Restaurer » only: no permanent deletion, the server only purges after `GONE_KEEP`): button `#pi-btn` of the Producer column toolbar (`.con-tools`, shown when `postits_rev` is published) and floor menu « Pense-bêtes (n) » on PC (a note closed with × is found again there), menu « Pense-bêtes » on the phone |
| Phone | Menu « Pense-bêtes » → list → full-screen note with Back, copy buttons visible, ✎ works; « Nouveau post-it » in the menu |

## Producer (`dispatch/desk_tools.py`, MCP `dispatch/server.py`)

| Tool | Effect |
|---|---|
| `postit(action, id="", title="", body="")` | `list` (live notes: id, title, author, date, size), `read` (id: title, line, Markdown body), `new` (title, body; `by: producer`; returns the id), `edit` (id; empty title / body = unchanged, so a field cannot be cleared; sends the `mt` it just read), `delete` (id; the Director can restore it for `GONE_KEEP` = 7 days). Through `bureau_call`, never the file; logged in `desk.jsonl` (`postit_new` / `postit_edit` / `postit_delete`, Journal labels `srv.desk_j_postit_*`) |
| `desk_show("postit", id)` / `desk_close("postit", id)` | Kind `postit` of the command queue (`web/desk.py` `KINDS`): target checked by `app.py` `desk_push` (note exists, not deleted, else 404); the page opens / closes `n:<id>` (`deskShow`, quiet = automatic-box rules; close waits while the note is being edited) |

Permission `mcp__dispatch__postit` in `maestro/.claude/settings.json`; one line in `prompts/producer.md` (desk tools).

## Texts

`ui.pi_*` (page), `srv.pi_*` and `srv.desk_j_postit_*` (server), `core.postit_*` (tool), in `i18n/fr.json` and `i18n/en.json`.

## Upgrading

| Step | Why |
|---|---|
| `./deploy.sh web dispatch --accord --restart` | New `web/postits.py`, routes `/api/postits`, `postits_rev`, kind `postit`: desk restart. `dispatch/desk_tools.py` ([part of core.py](architecture.md#parts-of-corepy)), `server.py`, `i18n/*.json`, `prompts/producer.md` are in the `dispatch` group, which `web` needs here (catalogues changed: `web` alone is refused) |
| Restart `maestro-events` and run `events.py --check` (administrator) | `desk_tools.py`, a part of `core.py`, changed ([deploy](deploy.md#groups)) |
| Install `maestro/.claude/settings.json` and the rendered prompt (`MAESTRO_INSTANCE=<instance> python3 ~/dispatch/prompts.py producer -o ~/maestro/CLAUDE.md`), administrator | Not copied by `deploy.sh`; must be in place **before** the Reconnect, otherwise the new tool asks for permission in tmux |
| Reconnect the `dispatch` MCP server (`/mcp` in the Producer's session, by the human) | New MCP tool `postit` (`server.py`). Meanwhile: `extra(name="postit", arguments={…})` (`desk_tools.py` is reloaded with `core.py` on the next call) |
| Nothing else | `postits.json` is created on first use, in a folder the desk already writes (`~/.dispatch/web`): no migration |

## Tests

| Module | Covers |
|---|---|
| `tests/test_postits.py` | Store (operations, limits, 409, delete / undo / expiry, atomic batch, fallback), `KEY_RE` / `item_key` / boxes with `n:`, desk kind `postit`, real `app.py` routes (`/api/postits`, `postits_rev`, 403 without `X-Maestro`, large body, `desk_push` target accepted / refused), the `postit` tool against the real desk (journal lines), registration (TOOLS, server, settings, prompt), journal labels, page wiring |
| `tests/test_postits_ui.py` | Chromium (skipped in `rapide`): floor menu → draft → save, copy button visible, selection in the body does not move the note, drag of the band moves it, edit, 409, live update, fold, delete + Undo; phone list → note → edit → Back. `MAESTRO_SHOTS=<folder>` saves `postit-ouvert-sombre.png`, `postit-ouvert-clair.png`, `postit-plie.png`, `postit-telephone-*.png`. The CI workflow sets neither `MAESTRO_SHOTS` nor an artifact upload |

## Not verified

- The look of the page side: `tests/test_postits_ui.py` (confirmations, « Rouvrir », « Supprimés » included) passes in
  headless Chromium (CI, 2026-12-16), but fold, drag, phone sheet, the confirmation boxes have not been seen by a human.
- The `postit` tool from a real Producer session after a Reconnect, and `desk_show("postit", …)` on a real desk.
- Two PCs editing the same note at once (409 path tested on the server and in the page test only).
