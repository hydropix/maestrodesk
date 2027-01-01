# Registry on the desk: "To decide", "To do", answered marks

Parent: [registry](registry.md). Code: `dispatch/open_loops.py` (`open_items`, `options_of`, `steps_of`, `is_action`),
`web/answered.py`, `web/todo.py`, `web/registry_view.py`, `web/app.py` (`/api/state`, `/api/decision/answered`, `/api/todo/step`,
`/api/loop/image`), `web/static/win-decide.js`, `web/static/win-todo.js`, `web/static/decisions-chat.js`. Tests: `tests/test_chantiers.py`, `tests/test_decision_repondue.py`
(server); `tests/test_decision_grisee.py` (page functions in node); `tests/test_decisions.py`, `tests/test_chantiers_ui.py` (browser).

What the desk makes of a question, its options and its pictures (letters corrected, defects, data `card` of `/api/state`):
[decision card](decision-card.md).

## Registry fields read by the desk

Written by the Producer, or by dispatch at its request ([card filed from the task](decision-card.md#card-filed-from-the-task)) (`~/maestro/open-loops.json`, format: [architecture](architecture.md#data-on-the-host)),
read-only for the desk. All optional; an item without them shows as before.

| Field | Read as (`open_loops.open_items`) | Desk |
|---|---|---|
| `label` | text, 120 characters | title of the item: thing to do (otherwise the first line of `question`), decision (otherwise the linked task, then the project) |
| `chantier` + `chantier_titre` | text, 80 / 120 characters | groups decisions and things to do (label = `chantier_titre`, otherwise the key) |
| `kind: "action"` (case ignored) | `kind` = `"action"`, otherwise `null` | an `open` item that is a thing TO DO by the Director, not a decision: out of "To decide", "Pending (n)", Web Push reminders (`loops_reminder.py`); window "To do" |
| `steps` (with `kind: "action"`) | list of non-empty strings (30 max, 4000 characters each, `MAX_STEPS` / `MAX_STEP`; beyond, a notice replaces the step, or follows the 30th: never a cut command; one line: spaces folded; several lines: lines and indentation kept, line ends trimmed); ignored without `kind` | checklist "Steps" of the "To do" window, Markdown like the conversation (`code`, ``` block with copy button) |
| `due` | text, 40 characters | shown in the meta line of a thing to do |
| `options[i].image` | string ≤ 1000 characters → `has_image: true`; **the path never reaches the browser** | picture of the option ([image choice](#picture-of-an-option)) |
| `explanations` | `[{question, answer, at}]`, oldest first, last 20, 4000 characters each; not on a thing to do | what the user asked about the decision, above its choices: ["Explain"](decision-explain.md) |
| `asked_again` | text, written by `core.decision` when it asks again a question already answered on the desk | part of `dsig` when present: the card comes back with the same words |
| `irreversible` | true / absent, read by the module `speak` only, never sent to the browser | deletion, publication, sending to others: never [answered out loud](../modules/speak/reply.md#only-a-click), a click is needed |

Fingerprint `dsig` (`answered.loop_sig`): unchanged by these fields (question, recommendation, option labels and
descriptions, `recommended`), so the marks of `answered.json` stay valid when they appear.

Hooks: `check-loops.sh` checks the object, `id` and `status`, then warns the Producer (exit 2, registry valid) of the steps
of an open thing to do that the desk cannot show (`open_loops.steps_problems`: too long, too many). The `SessionStart` hook
(`open-loops.sh`) lists an open thing to do with the decisions (`open`).

## Answered marks (`web/answered.py`)

| Item | Behaviour |
|---|---|
| Age (`open_loops.open_items`) | `age_days` from `asked_at`, otherwise `date` (the field the Producer writes); both read as `YYYY-MM-DD`, `YYYY-MM-DD HH:MM` or ISO (first 10 characters); `date` sent to the desk too (tooltip "asked on"); sort by the same date |
| Answered | Mark kept on the host, the same for every browser (PC and phone): `POST /api/decision/answered {key, sig, free?}` (key `l:<registry id>` or `t:<task>`), sent by the desk with the answer (`decAnswered` → `decMark`) and by "Mark done" of a thing to do; `answered.json` next to `layout.json` (`{version, items: {key: {at, sig, free?}}}`), atomic write |
| Fingerprint `dsig` | `/api/state` adds `dsig`, `answered_at`, `reasked` to each open registry item (`loop_sig`: question, recommendation, options, recommended; not `last_reminded`) and to each worker question still waiting (`task_sig`: question). `answered_at` = mark with the same fingerprint: out of the "Pending (n)" count, never placed again, out of the phone list, **no time limit** until the Producer closes the item |
| Answered item (option, Yes / No, recommendation; [free answer](#free-answer): stays) | Leaves the "To decide" window, the phone list (and the "To do" window) on every desk at the next read, box card removed; a page back in the foreground reads at once (`visibilitychange` → `poll`, one timer: `pollNext`) |
| Rewritten after the answer | Mark with another fingerprint → `reasked`: counted again, shown again **once** on PC (`dec.reask` key → fingerprint, in the desktop layout); its buttons are active: the page remembers its own answers (`qAnswered`) by the same `dsig`, so a changed description or recommended option is enough; rewritten while the answer leaves = the mark goes to the question answered, the new one stays to decide |
| Never greyed while to decide | A card fully answered from this page but not `decSent` (local mark expired, asked again) forgets that answer (`cardHtml`). Double click: a second click (`dblSend`) sends nothing, the next decision being already under the pointer; an answer already leaving (`decSending`) is not sent twice. Phone: some browsers count every tap as a first one, so a send tap within `DBL_TAP_MS` (400 ms) of a departure is ignored too |
| Local fallback | No server mark (old server, failed POST): this browser's `dec.sent`, 2 h (`DEC_SENT_TTL`); in the page that answered, only for the question answered (`decMine`: key → `dsig`), even if the server still says `reasked` for an earlier answer (failed POST, or `/api/state` read before the mark) |
| Pruning | At each mark: `l:` keys of items no longer `open` (registry readable only), marks older than 60 days, 500 max |

### Free answer

Words of one's own ("Other…", "Answer…", a block of a chantier, or [out loud](../modules/speak/reply.md)) may decide nothing: they are sent
as an answer, and the card stays (`free` of the mark = the text; `free` on the rows of `/api/state`, `decFree` in the page).

| Subject | Rule |
|---|---|
| Card | "Answer sent, waiting" with the text, above the choices, and on its row; still in the list and in the counters |
| Choices | still usable: a choice made afterwards is an answer like any other, and the card leaves. `cards[].at` of `/api/send` = time of the free answer the page shows; without it, or another one = refused, as after any answer given elsewhere |
| Batch of a chantier | a block already answered with words is left out until a new choice is made in it |
| Until | the item is closed or rewritten; for a question not taken up in the registry: the task goes on, or is dismissed. The question of a task answered through its item takes the plain mark: it does not come back once the item is closed |

### Same thing in every view

`taskAsks` / `taskSent` (`web/static/decisions-chat.js`) read the card that stands for the question of a task (the item, else the question):

| Question of a task | "To decide", counters, light of the PC, "Questions" of the phone | State in the lists of tasks |
|---|---|---|
| Waits | yes | TO DECIDE |
| Free answer sent | yes | ANSWER SENT |
| Option chosen, not passed on yet | no (phone: "Answers sent") | ANSWER SENT |
| Task continued / dismissed | no | ANSWERED / FILED |

The answer itself reaches the Producer once its turn is over, one card at a time: [answer queue](answer-queue.md).

## Ticked steps (`web/todo.py`)

- `POST /api/todo/step {id, i, done}` (header `X-Maestro: 1` like every POST): step `i` of the open thing to do `id`
  ticked (`done` absent or true) or unticked → `{ok, id, steps_done}`. Refused: unknown or closed id, item without
  `kind: "action"` or without steps (404), bad index (400), registry unreadable (503).
- `todo.json` next to `layout.json` = `{version, items: {id: {sig, done: [i], at}}}`, atomic write; `sig` = fingerprint
  of the steps: the Producer rewrites them → ticks start again from zero. Pruning at each tick: ids no longer open
  things to do, 300 max.
- `/api/state` adds `steps_done` (sorted indices) to each open thing to do carrying steps. Ticking is the Director's own
  checklist: nothing is sent to the Producer.

## Picture of an option

`GET /api/loop/image?id=<registry id>&i=<option index>[&thumb=1][&check=1]`, resolved on the server only from the
registry (the browser only knows `has_image`):

| `image` | Served |
|---|---|
| `h:<relative>` or an absolute path under `~/.dispatch/files` | file of the host, same rules as a Producer `FICHIER:` (`files.home_local`: document types, no `..`, no `KEEP_DIRS`, no link leaving the folder) |
| any other path | only if the report of the item's `task_id` cites it (`FICHIER:` lines, `files.extract`, case ignored): then `/api/file`'s copy of that file (`task_file_wait`, cache, 202 while copying) — same allow-list, nothing widened |

Refused: unknown or closed id, bad index, option without image (404), extension not a picture (415, checked before
any copy), path not cited by the task or item without `task_id` (404), other site (`Sec-Fetch-Site`, 403).
`thumb=1` serves the same file (no image thumbnail on the host); `check=1` = JSON `{ok, size}`. Index = index in the
cleaned option list (`options_of`: options without label skipped), the same as the desk's buttons.

## "To decide" window (`ad`)

One window for every pending decision (`openDecWin`, layout type `decide`, id `ad`), replacing the former one window
per decision. Opens by itself with the same rules as before (`decReady`: stable state, Producer out of its turn;
`dec.seen` = never shown twice; never put into the box automatically); a new decision while it is open brings it forward
(halo, never the focus). Never on the phone (list `#questions`).

| Part | Content |
|---|---|
| Band | kicker `À DÉCIDER · n`, title « Décisions en attente », fold, × (closing is not answering) |
| Left list | « CHANTIERS »: one row per `chantier` (title, "n decisions · age", count), then « SEULES »: decisions without chantier and worker questions (title, origin · age). Selection kept in `wins.ad.sel` (`c:<chantier>` or the decision key); `decRekey` follows a question taken up in the registry |
| Pane, decision alone | the card (`cardHtml(c)`): [display](decision-view.md) |
| Pane, chantier | one block per decision: checkbox "include", radios (or [pictures](decision-view.md)) with the recommendation preselected + « recommandé » pill, Other… field, « détails » (task); a decision with neither option nor recommendation starts unchecked. Footer: « n cochées · m laissées en attente », « Suivre les recommandations », « ✓ Valider la sélection (n) ». Link « À FAIRE LIÉES : n › » when things to do share the chantier |
| Batch answer | ONE message: `Chantier <key>, n décisions :` then one line per included decision `· Décision en attente <id> (<projet>) : A — <label>` (or the free text); each included decision gets its answered mark (`decAnswered` → `decMark`, its `dsig`); unchecked ones stay pending |
| Answered | at once, before `/api/send` answers (`decLeave`: keys in `decSending`, `decSent` true, focused field blurred so the typing guard of `renderAd` does not hold the pane): the row leaves, the pane shows the next row (below, else above), or « ✓ Plus rien à décider » (`.ad-all`; + « Réponses envoyées au Producer » while answers wait for it, + « À faire : n › » opening "To do" when there are things to do); send OK = `dec.sent` + server mark take over (no flicker); failed = `decBack`: back, selected, typed « Autre… » text in its field, toast « Réponse non envoyée… »; empty window closed after `DEC_GONE` reads and at least `DEC_EMPTY_MS` (8 s, time to read the message) |

Entry points: the « n en attente » button opens the window directly (`pendGo`, 2026-12-14: no intermediate list;
selection kept if already open, unfolded and brought forward; closed = first chantier / decision; the decisions it
shows leave the boxes; nothing left to answer = toast « Rien en attente. », no window; an answer already sent can no
longer be reopened), a decision card taken out of a box (window at that key),
phone: `#questions`, the same list, then one decision or chantier at a time (panel `decision`), with the same batch buttons and the same rule as the window (answered = out at once,
back with its typed text and the toast on a failed send, « ✓ Plus rien à décider » after the last one: `adAllHtml`) (rendered on the phone layout only, again on a
switch to it; empty on PC).

Migration: a `d:<key>` window (type `decision`) of a saved layout is dropped silently at restore (never shown) and the
cleaned layout is sent to the server at start (`layMigrated`: not taken as the sync baseline); box
items `{k: 'dec'}` stay valid (`fiches.item_key` → `d:<key>`), taking one out opens the window at that decision.
`desk_show` / `desk_close` have no decision target (`web/desk.py` KINDS): nothing to migrate; `desk_view` lists `ad`.

### Order

The question asked first is on top, the latest at the bottom. One sort (`decItems`, `byAsked` in `web/static/decisions-chat.js`) for the
window, the phone list, « 1 of 4 », the row shown next and the first row selected.

| Case | Rule |
|---|---|
| Moment (`asked_ts` in `/api/state`, epoch) | registry item: `asked_at`, otherwise `date` (`open_loops.asked_ts`); task question: end of the task (`task_view.task_row`) |
| Date without a readable time | 00:00 of that day, host time |
| No readable date | at the end |
| Equal | order of the registry file, then the tasks by id |
| Reminder (`last_reminded`), wake (`woken_at`), rewritten question | place kept. A task question taken up in the registry takes the `asked_at` of its item |
| Chantiers | always above the decisions alone, even more recent; ranked by their oldest decision, same rule inside |

No other criterion (urgency, project). "To do" keeps its own order: `open_loops.open_items` (text of `asked_at`, otherwise `date`, oldest
first), things to do with a chantier first. Tests: `tests/test_decide_order.py`.

### Slate tray

Double contour inspired by the PC card (tray + device; variant A chosen by the Director on 2026-12-14 among three):
class `ad-tray` on the "To decide" window only (not "To do", which shares `.adwin`). The tray is tinted slate, thick
on top with the engraved `.ad-eng` « À DÉCIDER » (inside `.ad-band`, so it stays when folded), `--sig-rim` outer rim,
dark groove around the window. Drawn with stacked `box-shadow` rings (`--ad-ring`, halo `--ad-hi` when opened by
itself, `--ad-drop`): the window size is unchanged, the tray overflows it by `AD_RIM` = 14 px (sides, bottom) and
42 px (top); `overflow:visible`, band and body clipped to the radius; the orange arrival / unseen rims are recoloured
`--sig`. Automatic placement counts the tray (`adPlace` = `winPlace` on the enlarged box): it keeps the 20 px margins
off input fields and screen edges. Box-shadows take no pointer: a transparent `.ad-rim` block (absolute, same insets as
the tray, `z-index:-1` under the content, hidden on the phone) makes the tray a handle, so a press on the engraved
name or the rim moves the window like its band (`tests/test_a_decider_plateau.py`).

## Picture choice (`options[].image`)

As soon as one option has a picture: stage and rows of the [big view](decision-view.md), card alone and chantier block. Pictures load
from `/api/loop/image` only.

## Visuals of a decision

For every decision whose report has no tagged picture (otherwise: folded, [display](decision-view.md#card)), under the question and the
recommendation, above the options: one row of small tiles (`dvHtml`, `.dv` / `.atts.dv-strip`, about 58 px high,
scrolls sideways, never wraps), so the Director chooses without looking elsewhere.

| Item | Rule |
|---|---|
| Sources | files cited (`FICHIER:` / `OUVRIR:`, `files.extract`) by the item's `task_id` (worker question: its own task) and by the task ids quoted in `question` / `recommendation` (`DV_ID` = `new_task_id` format), 3 tasks max (`DV_TASKS`), duplicates removed |
| Where read | the task rows already in `/api/state` (`tasks`, `older`: nothing added to the survey); a task outside them: `GET /api/task/<id>` once per page, when its decision is rendered (`dvFetched`) |
| Order, bounds | pictures, videos, HTML boards, other files (report order inside each); 8 tiles (`DV_MAX`), then « +n » = task window; the first 2 boards get a live preview (`DV_FRAMES`), the others a badge |
| Tiles | picture (`loading="lazy"`), video (middle frame + ▶, same thumbnail as the thread), board (sandboxed frame scaled to 12 %, lazy, clicks go to a cover button), other file = compact chip; reuses `attHtml` and `/api/file` (copy from the PC on first display, same cache) |
| Click | picture: full-screen viewer with ‹ › over the row's pictures; video: viewer; board: viewer with a sandboxed frame; other file: window on the map (as in the thread) |
| HTML board | `GET /api/file?task&n&view=1`: `text/html`, `inline`, CSP `files.HTML_VIEW_CSP` (`sandbox` without any `allow-*` = opaque origin, no script, no desk cookie; images / fonts only from `data:` or the desk); frame `sandbox=""` too. Without `view=1` (or another type) unchanged: HTML is downloaded. Relative images of a board are not copied from the PC (not shown) |

## "To do" window (`af`)

Singleton (`openTodoWin`, layout type `todo`), **never opened by itself**: button « n à faire » next to « n en
attente » (`#c-todo`, hidden at 0), phone menu entry (list, then detail with Back). Can be folded.

| Part | Content |
|---|---|
| Band | kicker `À FAIRE · n`, « Pour toi » |
| Left list | by chantier (--sig mono header), then « SANS CHANTIER »; row = title (`label`, else question), project · age, ticked `k/n` |
| Right pane | meta (project, age, `due`), the question text, « CONSIGNES » checklist (only the box ticks; the text is selectable, inline `code` copied by a click, ``` blocks with the copy button; ticks shared by every browser: `POST /api/todo/step`, optimistic), --sig box « n décisions du chantier » with « Ouvrir › » (opens "To decide" at that chantier) |
| Actions | « Une question… » → `Question sur <id> (<projet>) : …`; « ✓ Marquer fait » → `Fait : <id> (<projet>) — <titre>`; « Abandonner… » opens an optional « Pourquoi » field with « Annuler » / « Confirmer l'abandon » (nothing sent before) → `Abandon : <id> (<projet>) — <titre>` + ` · Pourquoi : <why>` if given (en: `Abandoned: …`, ` · Why: …`). Both put the answered mark (the item leaves the list everywhere until the Producer closes it). The desk never writes the registry: the Producer sets `done` / `dropped` (an abandon wakes it again through `maestro-events` if a promise waited on the action: [events](events.md#waking-the-producer)) |
| « Une question » and « Pourquoi » fields | multi-line field with microphone (`dictField` + `textarea`), styles of « Autre… »: 2 lines, grows to 220 px then scrolls; Enter sends, Shift+Enter new line (phone keyboard: new line); draft kept per action across renders and reloads (`localStorage` `maestro.todo-drafts`, 7 days, gone once sent) |

## Gallery of images

A Producer message with at least two images to open (`OUVRIR:` lines, `galOf` in `web/static/win-update.js`, in message order) opens ONE gallery
window (`g:<message id>`, layout type `gal`, kicker `IMAGES · n`, grid with names) instead of one window per image;
a single one opens in its own window. An image only cited (`FICHIER:`) never opens by itself, whatever their number: thumbnail in the message, viewer on a click. Click = viewer with ‹ › over the gallery. For the automatic open and the boxes it is one card (`{k: 'gal', id, files}`,
`boxes.KEY_RE` `g:…`, `fiches.item_key`); all its image keys are marked in `auto` (never reopened one by one). Other
files of the message keep their own rules.

Image windows (photo print `.win-photo`: single image or video, gallery `.galwin`): header bar (caption, fold,
close) at the top like every other window, white margin below the picture (2026-12-14; before: bar under the
picture). The full-screen viewer already had its bar at the top.

## Not verified

- Order of "To decide" (2026-12-31): registry reading and page functions tested (node); not seen in a browser nor on a phone.
- Answered cards leaving the phone list, second tap ignored, reading on return to the foreground (2026-12-23): node tests
  (`test_decision_grisee.PhoneList`) and browser tests (`test_decisions.test_telephone*`, `test_retour_au_premier_plan`);
  not tried on a real phone (touch double tap, installed app woken up, dictated « Autre… »).
- Immediate answer (`decLeave` / `decBack`, 2026-12-14): browser tests `test_decisions.test_reponse_immediate` and the adapted
  `test_pc` / `test_a_decider_chantier` run only in the GitHub CI; never tried against a real slow `/api/send` (Producer busy).
- Slate tray `ad-tray` (2026-12-14): until 2026-12-15 the tray could not be grabbed (window "stuck" when pressed on
  the engraved name); `.ad-rim` browser test written (`TestPlateau`), not run on the dev PC (no Chromium); `memoPlace` (window
  brought back after a screen-size change) and other windows placed next to it still use the bare window box (the tray
  may touch them by up to 22 px on top).
- Visuals of a decision (2026-12-14): server tested (`tests/test_decision_visuels.py`: `view=1` headers, refusals,
  wiring); browser tests written (`TestVisuels`: window, viewer, sandboxed board, phone), not run on the dev PC (no
  Chromium). Never seen: real pictures copied from a PC on first display, a board with relative images, a task outside
  the survey (`/api/task/<id>` fetch).

- Shared "answered" mark (2026-12-14): server tested (store, `/api/state`, `POST /api/decision/answered`); not seen in a
  browser (`test_decisions.test_repondue_ailleurs` written, skipped without Chromium): answer on the phone then PC
  (count, list, window), item rewritten by the Producer (shown again once), answer then reload after 2 h, age "since
  n days" from `date`.
- Registry fields, steps and option pictures (2026-12-14): server tested (`tests/test_chantiers.py`); picture of an
  option copied from a real PC (SSH, Windows path written by the Producer vs path cited by the worker) never tried.
- Windows "To decide" (two panes), "To do", picture choice, gallery, phone list (2026-12-14): only `node --check` and
  the static wiring (`tests/test_chantiers.py`); browser tests written, not run (no Chromium on the dev PC):
  `tests/test_chantiers_ui.py`, `tests/test_decisions.py` and the adapted ones (`test_boite`, `test_fiches_utiles`,
  `test_decision_taille`, `test_cadrer`, `test_classer`, `test_cf_expire`, `test_placement`, `test_repli`,
  `test_dictee_champs`, `test_sans_module`, `test_i18n_ui`). Also not seen: the image window bar at the top
  (`test_chantiers_ui.test_fenetre_image_barre_en_haut`, shot `image-fenetre.png`). First host run of the browser suite (2026-12-14) failed in
  `test_chantiers_ui`, `test_decisions`, `test_repli`, `test_cadrer`, `test_classer`; fixed from the code without a
  browser (radio names per container, migration sent to the server, gallery in message order, selection following a
  takeover, tests adjusted). Second run: 11 / 13 modules pass; fixed blind again: phone list no longer rendered on PC
  (`test_a_decider_chantier`: 6 picture cards), `test_fiches_utiles` updated. Full suite with Chromium green in CI on 2026-12-14 (after the
  « En attente » change: button opens the window directly, counter refreshed after a chantier batch); host run to redo.
- « Abandonner… » of a thing to do (2026-12-15): static wiring and message text tested (`test_chantiers.test_abandon_branche`);
  browser step in `test_chantiers_ui.test_a_faire` (drop with a why, count to 0) green in CI with Chromium. Not seen
  on a real desk: the phone layout of the three buttons and the form (since 2026-12-16 the « Pourquoi » field takes a
  full line on a phone, the two buttons below: CSS only, not seen on a phone), dictation into the « Pourquoi » field.
- Multi-line « Une question » / « Pourquoi » fields (2027-01-01): static test (`test_chantiers.test_champs_a_faire`) and browser
  steps (`test_chantiers_ui.test_a_faire`, CI); not seen: light and dark themes, phone, narrow window, real dictation.
- Not handled: `registry_upkeep.py` may put an open thing to do to sleep (`dormant`) after 10 days like a decision;
  the Journal counts things to do as decisions; a gallery filed in a user box is not copied by `Keep` (images
  removed with the files cache); `thumb=1` of `/api/loop/image` serves the full picture.
