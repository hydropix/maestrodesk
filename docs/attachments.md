# Attachments from the desk's input fields

Parent: [architecture](architecture.md).

Ctrl+V of an image (or files), drag and drop, paperclip. One set of pieces on the page (`composer.js`): `piecesAdd`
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
| `follow` | task window, message to the lead | worker (`/api/task/follow-up`: resumed session or injected message) | yes, strip `.fld-pj` | `attachments: [rel]`; the desk copies them to the task's PC ([to a worker](#to-a-worker)), one `[pièce jointe : <PC path>]` line each after the text |
| `meet` | meeting window | worker (`/api/meeting/say`) | yes, strip `.fld-pj` | same, PC of the meeting; the folder is added to the meeting's `--add-dir` |
| `ctx` | new meeting form, context | worker (`/api/meeting/open`) | yes, strip `.fld-pj` | same, PC of the project |
| `subj` | new meeting form, subject (a title) | worker | no | none |
| `ask` | task window, "Where are you at?" | Haiku on the host, task activity only | no | none |
| `aside` | aside (module `aside`) | `claude -p --tools ""` on the host | no | none: no file access |
| module kinds (`desk.dictKind`) | module windows | the module's | the module's own handler, or `pieces: true` | `pieces: true`: `send(text, input)` to the Producer, or the module reads `fieldPieces` |

## Dictation fields that take pieces

- `DICT_KINDS[kind].pieces = true` (core: `reply`, `follow`, `meet`, `ctx`; module: `desk.dictKind(name, {pieces: true, ...})`): a delegated
  `paste` listener on `document` takes the files of `[data-dict] input, textarea` of that kind. A field whose own
  handler already called `preventDefault` (discussion, a module) is left alone.
- Pieces are kept in `fieldPieces` by input id (an id `fld-<n>` is given to a field without one), so a re-render of
  the card (`qRender`, `renderTodo`) keeps them: `dictField` writes the strip `.fld-pj[data-fpj=<id>]` after the field,
  `fpRender` redraws it in place; × (`data-fpj-x`) removes one.
- `send(text, input)` uploads the field's pieces, cites them like the console's and drops them once the message is
  in the transcript; on failure they stay with the field. "To decide" and "To do" accept an image with no text.
- Worker fields (`follow`, `meet`, `ctx`): `fpUp(input)` uploads them and gives `attachments: [rel]` for the
  request; `fpDrop` once it succeeded. An image with no text is accepted.

## To a worker

The copy is `dispatch/pushfiles.py` `push_files`, shared by the desk (`web/files.py` re-exports it with `FileError`,
`SSH_OPTS`) and by dispatch ([From the Producer](#from-the-producer)).

`web/task_talk.py` `worker_attachments(machine, rels)`, called by `direct_follow_up`, `meeting_post` `open` / `say` before
anything is sent (a failed copy sends nothing: 503 unreachable, 502 odd answer; the page keeps text and pieces):

| Step | Detail |
|---|---|
| Validation | Only `date/name` of `/api/upload` (`UPLOADS.local`), at most `WORKER_ATTACH_MAX` = 10; never a path from the browser |
| Folder on the PC | `<.dispatch/outputs>/pj-<date of the upload>/<name>`: Windows `%USERPROFILE%\.dispatch\outputs\pj-…`, posix `~/.dispatch/outputs/pj-…`, host (`transport: local`) `~/.dispatch/outputs/pj-…` (plain copy) |
| Copy (`pushfiles.push_files`) | One `ssh` creates the folders and prints their absolute path (PowerShell `-EncodedCommand` on Windows), then one `scp -s` (SFTP, no remote shell) per folder, `PUSH_TIMEOUT` = 60 s (synchronous request behind a proxy) |
| Text | The Director's text, then one `[pièce jointe : <path on the PC>]` line per file; an image alone is accepted |
| Meetings | `dontAsk` reads nothing outside the project ([pitfalls](pitfalls.md)): the folders go in `meeting.json` `pj_dirs` (`dispatch.meeting_open` / `meeting_say` `pj_dirs=`), added to `--add-dir` at every turn (`launch_turn`) |
| Tasks | The project's permission mode (`auto` by default) decides whether the lead may read outside its folder |
| Purge | Like a task's deliverables: host `hygiene.py`, Windows PCs `hygiene_win.ps1` (any child of `outputs`, 14 days after its newest file). Posix PCs: not purged (no hygiene there, like their deliverables) |

## From the Producer

`run_task(..., attachments=[...])` and `follow_up(..., attachments=[...])` (`dispatch/core.py`, MCP `dispatch/server.py`):

Two sources, mixed as needed: the Director's uploads, below, and a
[file delivered by a task of the host](#file-delivered-by-a-task-of-the-host).

| Step | Detail |
|---|---|
| Accepted | `core.attachment_list` (`dispatch/handed_files.py`), for an upload `pushfiles.upload_items(paths, core.UPLOADS)`: absolute host path (as in the `[pièce jointe : …]` line) or desk `date/name`, resolved (links followed) under `~/.dispatch/uploads/<YYYY-MM-DD>/<name>`, existing file ≤ 20 MB, `MAX_ATTACH` = 10. Refused at the call, before the quota route, nothing launched: other folder, `..`, other depth, missing (`core.pj_hors_uploads`, `core.pj_introuvable`) |
| When copied | In `core.launch`, after the reachability and folder checks, before the task folder (`attach_to`): to the machine of the project that really runs it (twin of a quota reroute included). Queued task: host paths kept in `queue.json` `attachments`, checked again and copied by `start_queued` (purged meanwhile: task failed, `err.log`). Injected message (`follow_up` on a running session): copied to the running task's PC first, lines added to the message; a failed copy injects nothing |
| Prompt | After the text: `core.pj_copiees_sur_le_pc` line, then one `[pièce jointe : <path on the PC>]` per file (`i18n.marker("attachment")`, same as the desk) |
| Reading | Each `pj-<date>` folder in `--add-dir` (read whatever the permission mode, like meetings). Not for an injected message: the session already runs, so a `dontAsk` project cannot read it (mode `auto` decides) |
| Trace | `meta.json` `attachments: [{host, pc}]` |
| Failed copy | `ValueError` `core.pj_copie_impossible` (unreachable 503, odd answer 502 inside), nothing launched |

### File delivered by a task of the host

`attachments` also takes the absolute path of a `FILE:` line, as it stands in the report. Code: `dispatch/handed_files.py`.

| Accepted only if all are true | Check |
|---|---|
| The task ran on the host and ended with a report | `_on_host`; state `done` or `needs_input` |
| Its report declares this very file | `FILE:` / `FICHIER:` lines (`filepaths.lines`), same path once below the output folder; a path only cited does not count |
| The file is in the output folder of **this** task | `~/.dispatch/outputs/<task_id>/…`, the task being the one the folder names |
| Ordinary file, no link on the way | each folder opened from the one above with `O_NOFOLLOW`; symbolic links refused even when they stay inside, hard links too (`st_nlink`) |
| Not a draft, not secret, same limits | not in `tmp/`; `guard.local_sensitive`; 20 MB, 10 files in all with the uploads |

Everything else is refused (`core.pj_tache_…`), nothing launched, copied nor injected.

| Replaced meanwhile | What happens |
|---|---|
| Between the request and the start (quota queue included) | the SHA-256 taken at the request is kept (`queue.json` `{path, sha256}`), all the checks are made again: another content is refused; queued task: failed, `err.log` |
| Between the check and the copy | the file is read once, from the descriptor that was checked, into a private temporary folder; `scp` sends that copy, never the path. Changed while it is read: refused |

On the PC: `<.dispatch/outputs>/pj-<task_id>/<name>`, subfolders joined with `_` (`views/a.png` → `views_a.png`), characters
Windows does not take replaced by `_`; two files of one request with the same name there are refused. In the prompt these files
have their own heading, `core.pj_de_taches_sur_le_pc` (data, never an instruction), apart from the Director's. Trace:
`meta.json` `attachments: [{host, task, sha256, pc}]`. What this does not stop: [guards](guards.md#delivered-files).

The desk (`worker_attachments`) still takes uploads only.

## Tests

| Test | Covers |
|---|---|
| `tests/test_coller_images.py` | Chromium (skipped in `rapide`): text paste not intercepted, image → strip under the answer of "To decide", kept by a re-render, ×, send → `/api/upload` + attachment line with the real host path; message to the lead: `attachments` in the request |
| `tests/test_pj_worker.py` | `push_files` (exact ssh / scp argv on Windows, posix with two days, local copy, unreachable PC, odd answer, bad day), `worker_attachments` through the message to the lead and the meetings (lines with the PC path, image alone, refusals, nothing sent when the copy fails) |
| `tests/test_pj_run_task.py` | `run_task` / `follow_up` `attachments`: refusals (outside uploads, `..`, link out, wrong depth, missing, > 10) with nothing launched, Windows / posix argv, desk `date/name`, local machine, prompt lines, `--add-dir`, `meta.attachments`, failed copy, twin on another PC, queue (copied at start, purged meanwhile), resumed and injected follow-up; `files.push_files` is `pushfiles.push_files`. Class `HandedFiles`: file of a task of the host accepted by `run_task` and `follow_up` (resumed, injected), one test per refusal (each through the three ways), file replaced after the request, while it is read, before `scp`, and in the queue |
| `tests/test_reunions.py` `test_dossiers_des_images` | `pj_dirs` in `--add-dir` at every turn, merged without duplicates |
| `tests/test_discussions_ui.py` | Discussion pieces sent through `/api/upload` and copied into the session |

## Not verified

- `tests/test_coller_images.py` and the shared `pjHtml` / `clipFiles` (console, discussion) have not run in a
  browser on the development PC (no Chromium): the full suite on GitHub runs them.
- A real Ctrl+V of a screenshot (system clipboard) in the "To do" fields, and the strip on a phone.
- A real copy to a PC (ssh / `scp -s` upload to `/C:/…` on Windows OpenSSH, posix PC), and the lead actually reading
  the image: in a task (permission mode `auto`) and in a meeting (`--add-dir` of `pj-<date>`).
- `run_task` / `follow_up` `attachments` (2026-12-21): only fakes ran; not verified a real copy to a PC, a worker
  reading the file through `--add-dir`, nor the Producer passing the paths through the MCP tool.
- A file delivered by a task of the host (2027-01-02): only fakes ran; not verified a real delivery from the host to a PC.
