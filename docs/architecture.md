# Architecture

Parent: [README](../README.md). Related: [modules](modules.md) · [configuration](configuration.md) ·
[install](install.md) · [tasks](tasks.md) · [quota](quota.md) · [events](events.md) · [deploy](deploy.md) ·
[pitfalls](pitfalls.md).

## Principle

One **Claude Code conversation**, the **Producer**, runs continuously on a Linux host, in a `tmux` session
with Remote Control. The human user, the **Director**, talks to it from claude.ai, the Claude apps or the
MaestroDesk web desk. Messages from the desk are pasted into that same session: there is one conversation,
not a second agent.

The Producer does not produce work itself. It does not edit code, build, or run `ssh` on its own. It plans,
splits the work, and starts tasks through the MCP server `dispatch`:

- a **task** is a `claude -p` run on a worker PC over SSH, or on the host itself (a transient
  `systemd-run --user` unit);
- a **meeting** is a read-only session on a project, opened by the Director from the desk; the Producer only
  receives the final plan;
- a **free chat** is a throwaway session on the host, without a project or the Producer.

The Producer's role is defined by `prompts/producer.md`, rendered with the sections of the instance
(`<instance>/producer.md`) by `dispatch/prompts.py producer` into `~/maestro/CLAUDE.md`.

Names: **MaestroDesk** is the application (desk, dispatch, workers, `maestro-*` services). **Producer** is the
dispatching session. **Director** is the human user. The worker sessions are the team. Persona labels are set
in the instance ([configuration](configuration.md#settings)). Identifiers keep their `maestro` names
(services, paths, `MAESTRO_*` variables, `X-Maestro*` headers, MCP tools).

## Flow

```
claude.ai / apps ──Remote Control──┐            browser ──https──► reverse proxy / tunnel with access control
                                   ▼                                       │
host: tmux -L maestro "claude --continue --remote-control …"       maestro-web (web/app.py, 127.0.0.1:8740)
   │  MCP stdio                                                     reads transcript and ~/.dispatch,
   ▼                                                                pastes messages into the tmux session
dispatch/server.py ── ssh <alias> "cd /d <dir> && claude -p --output-format json …" ──► Windows worker PC
   │                └── systemd-run --user … claude -p ──────────────► host (local project)
   │ writes ~/.dispatch/tasks/<id>/{prompt.txt,out.json,err.log,exit,meta.json}
   ▼
dispatch/wait-any.sh (started in the background by the Producer) exits when a task ends → the Producer wakes up
maestro-events (user service): `when` conditions of the registry → `[event]` message pasted into tmux
```

- A worker output that ends with `QUESTION: …` is relayed by the Producer. The Director's answer goes to
  `follow_up`, which resumes the same worker session (`claude --resume <session_id>`).
- A worker that needs input writes `WAIT: <action>` and later `RESUME:` (blocking-task protocol).
- Files produced by a worker are announced with `FILE: <absolute path>` (a relative path is completed or reported by
  dispatch: [tasks](tasks.md#delivered-files)). The desk copies them on request
  (SFTP for PCs, local copy for the host), up to `files.MAX_SIZE` = 500 MB, `scp` timeout `files.COPY_TIMEOUT` = 30 min.
  A copy longer than `COPY_WAIT` (`web/task_talk.py`) = 50 s (a reverse proxy such as Cloudflare cuts a slow answer at about 100 s)
  goes on in a thread (`app.task_file_wait`): a later request joins the same copy
  (never a second `scp`). Until its end `/api/file` answers no 2xx: **503** `{copying: true}` for the file itself (a browser
  saves the body of any 2xx under the name of the file), **202** `{copying: true, done, total}` with `check=1` (bytes, once
  `scp` has begun; `files.PARTS`). `&poll=1` shortens the wait of a check to `COPY_POLL` = 2 s: `fileReady` (`desk-media.js`)
  asks that way every second, for the windows and the viewer: "Copying from … x %", then the file is read and "Download"
  offered. A video or sound player retries every 3 s.
  Files are then served in chunks with `Range` → 206. `files.clean_path` drops a size suffix written after the path
  (`SIZE_SUFFIX`: `(23,7 Mo)`, `(1.2 GB)`, never `(1)` or `(v2)`). The `ssh` probe is tried twice; a machine still
  unreachable answers **503**, and the `ssh` / `scp` stderr is logged (logger `maestro.files`, journal of `maestro-web`).
- Opening a file never replaces the desk (installed app included; `app.js`, viewer in `web/static/desk-media.js`): an attachment opens a window on the map
  (PDF: about 90 % × 86 % of the visible area, bounded 760–1600 × 640–1800 map pixels, unless the user resized it);
  a plain link to `/api/file`, `/api/upload` or `/api/talk/file` (discussion files, Markdown links) is caught and opens
  the viewer `#lb` (image, video, PDF in a frame, text / Markdown read in place, download card otherwise; × and Esc
  close it). On a touch screen (`touchUi`: phone layout or `pointer: coarse`) no PDF goes into a frame (`pdfFrameOk`):
  a card offers "Open in the reader" (`download` → the system's reader, the app stays behind). No content of
  the desk opens a tab or a separate window; windows grow with their "Full screen" button: [desk-fullscreen](desk-fullscreen.md).
- Sounds (`files.AUDIOS` = `wav`, `mp3`, `ogg`, `oga`, `opus`, `flac`, `m4a`, mirrored by `desk-media.js` `AUDIO_EXT`) are
  served inline (`audio/*` in `files.INLINE`, `Range` → 206 like a video; also under `~/.dispatch/files`, `HOME_EXT`).
  An attachment shows a chip: ▶ / ❚❚, time and total, seek bar; its name opens a window with the native `<audio>`
  player (`audBox`, also used by the viewer for a link and by `OPEN:`). The chips drive **one shared player**
  (`aud.el`, a detached `Audio`), so a rewrite of the thread or of a task window (`innerHTML`) never stops playback;
  `play()` runs in the tap itself (iOS). The total is read before playback, one file at a time (`audProbe`,
  `preload="metadata"`: copies the file from the PC, like a video thumbnail). One sound at a time: a window's player
  pauses the shared one and the reverse. A format the browser cannot decode shows the reason under the chip.
- PCs: one card, [machines-card](machines-card.md). Card of a detached PC, bottom line (2026-12-19, `mTabsHtml` in `pc-cards.js`): two exclusive tabs and the « + Réunion » button.
  « Tâches » = the machine's tasks (running, to read, finished; `D.tasks` + `D.older`, `MH_FIRST` / `MH_STEP` /
  `MH_MAX` rows). « Réunions » = its concluded or finished meetings, then the archived ones in a folded « Archivées »
  group; running meetings have their tile among the running tasks only. No tab open by default; a click on the open
  tab folds it. Open tab saved in the layout (`open.mh` = Tasks, `open.mo` key `tab:<machine>` = Meetings).
- A meeting's final plan arrives as `[meeting concluded] … FILE: …`. These markers are protocol strings: the
  engine writes them in the `lang` language and reads the English and the French forms (`FICHIER:`, `ATTENTE:`,
  `REPRISE:`, `[réunion conclue]`…) whatever the setting. See [i18n](i18n.md#protocol-markers).
- A worker's last output line is the result: `dispatch` reads the last useful line (ignoring every event that is not a turn) to
  know a task has ended.

### Menu left open

A Claude Code menu or dialog left open in the Producer's tmux session (`/mcp`, `/config`, `/model`, permission
prompt; detaching with Ctrl+b d leaves it open) swallows every pasted message: the Producer looks interrupted.

| Piece | Rule |
|---|---|
| Detection | `dispatch/tmuxscreen.menu_hint(screen)`: a footer `esc to go back` / `exit` / `close` / `cancel` among the last 4 non-empty lines, below the last rule of the input area (the same words in the conversation do not count; `esc to interrupt` is a turn in progress, not a menu) |
| `/api/state` | `menu` = that footer line or `null` (`producer_tmux.pane_menu`, `capture-pane` read again at most every `MENU_TTL` = 3 s) |
| Desk | Banner at the bottom of the conversation ("The Producer is stuck in a Claude Code menu", footer quoted) with a **Close the menu** button → `POST /api/menu/close` |
| `POST /api/menu/close` | `app.close_menu`: Escape, screen read again, at most 6 times (a page inside `/mcp` needs 2), under the tmux lock; answers `{ok, menu}` (`menu` = footer still shown) |
| Sending | `/api/send` refused (`NotSent`, text back in the field) while a menu is open, except the answers to decision cards, which wait ([answer queue](answer-queue.md)); `maestro-events` waits ([events](events.md#waking-the-producer)) |
| Session clean-up | `/clear` is not typed while a menu is open: the clean-up stays in `handoff` until it is closed. Keys, restart and recovery: [session cleanup](session-cleanup.md) |
| Producer | Its prompt tells it to have the human leave menus with Esc before detaching |

Closing a permission prompt with Escape refuses that tool call: the quoted footer (`Esc to cancel`) says which kind
of screen it is.

## Services and timers

| Unit | Kind | Role |
|---|---|---|
| `maestro.service` | system or user | The Producer session in `tmux`, restarted 30 s after a stop, `ExecStop` = `/exit`; `dispatch/producer_start.py` waits for the first login ([install](install.md#first-start-of-the-producer)) |
| `maestro-web.service` | system or user | The desk (`web/app.py`) on `MAESTRO_WEB_BIND` / `MAESTRO_WEB_PORT` (default `127.0.0.1:8740`) |
| `maestro-events.service` | user | Watches `when` conditions and wakes the Producer (the `[event]` message) |
| `maestro-voice.service` | system or user | Local speech service for dictation (only with `--voice` / module `voice`) |
| `maestro-speak.service` | user | Local voice that reads the Producer's replies, `127.0.0.1:8742` (only with `SPEAK=on`, [module `speak`](../modules/speak/README.md)) |
| `maestro-quota.timer` | timer | Quota probe every 15 min |
| `maestro-metrics.timer` | timer | Machine metrics every minute (CPU, RAM, GPU, disks, reachability) |
| `maestro-health.timer` | timer | Daily account and connection check at 08:00; fails on a broken or expired login, [notifies](worker-token.md#reminder-before-the-end) of one that expires soon |
| `maestro-loops.timer` | timer | Reminder of open decisions at 09:00 and 18:00 |
| `maestro-hygiene.timer` | timer | Weekly disk hygiene, Sunday 10:00 |
| `maestro-dictee.timer` | timer | Nightly dictation learning from the Producer's sessions, 04:30 (module `voice`, [details](../modules/voice/README.md#learnt-corrections)) |

Templates are in `units/*.in`, rendered with the values of `install.conf` (`maestro units`). Installation
modes and the list of units are in [install](install.md).

## Data on the host

Data lives under the Producer's user home, in `~/.dispatch` (mode 700), `~/maestro` and `~/web`. Paths below
are relative to the service user's home.

| Path | Content | Written by |
|---|---|---|
| `.dispatch/config.json` | Registry: `machines` (host, shell, claude path, place, account, kill_tree, unreachable_minutes, memory_warn_gb, memory_model_gb, [token_until](worker-token.md)) and `projects` (machine, path, permission_mode, allowed_tools, model, notes); runtime keys such as `twins`, `maestro_account`, `quota_survival`, `quota_survival_start` (and their `_7d` forms) ([configuration](configuration.md#precedence)) | dispatch tools (`register_*`) |
| `.dispatch/tasks/<MMDD-HHMMSS-xxxx>/` | `prompt.txt`, `out.json` (`claude -p` output), `err.log`, `exit`, `meta.json`, `notified` | dispatch, `wait-any.sh`, desk |
| `.dispatch/tasks/meetings/<rMMDD-HHMMSS-xxxx>/` | Meetings: `meeting.json`, `plan.md`, one folder per turn | dispatch, desk |
| `.dispatch/tasks/locks/launch.lock` | Lock of the launches ([tasks](tasks.md#simultaneous-launches-and-cancellations)); empty, recreated if missing | dispatch, desk, `maestro-events` |
| `.dispatch/tasks/chats/<cMMDD-HHMMSS-xxxx>/` | Free chats: `chat.json`, turns, `work/`, `cfg/`; purged after 30 days without a message unless archived | desk (`web/chats.py`) |
| `.dispatch/chat-token` | Long-lived token for free chats (mode 600, read by systemd only through `EnvironmentFile`) | the Director |
| `.dispatch/health.json` | Daily account and connection state (not live reachability; that is `metrics.json`). Card of the host (`transport: "local"`): the expiry date of its login is read at each refresh, and a login renewed since the check (later date, not passed) ends its error; without a readable date, the check stands. Known limit: the other PCs show a new login only after the next check (08:00, or `health_check.py` run by hand) | `health_check.py` |
| `.dispatch/health-reminder.json` | Day of the last notification of each login that expires soon ([reminder](worker-token.md#reminder-before-the-end)) | `health_check.py` |
| `.dispatch/quota.json` | Latest usage per account and window (`five_hour`, `seven_day`) | `quota_probe.py` |
| `.dispatch/quota-history.jsonl` | One line per account and probe; lines older than 30 days are purged | `quota_probe.py` |
| `.dispatch/quota-learn.json` | Learnt values of the quota budget (ratio weekly / 5 h, $ → points, task costs), recomputed every 15 min ([quota-budget](quota-budget.md)) | `quota_budget.py` |
| `.dispatch/metrics.json` | Per machine: CPU, RAM, reservable memory (`commit`, [memory](memory.md)), GPUs, disks, boot time, short history, `offline` flag | `metrics_probe.py` |
| `maestro/open-loops.json` | Registry of decisions awaited from the Director and actions promised by the Producer (`open`, `todo`, `done`, `dropped`, `dormant`, optional `when`, `freeze`, `quota_override`, `constraint`, `keep`; desk fields `chantier`, `kind: "action"` + `steps`, `options[].image`, `explanations`: [registry on the desk](registry-desk.md)). Read by the desk, the reminder and events; written by the Producer, and once a day by `registry_upkeep.py` (archive of closed items and of long histories, sleep / wake: [registry](registry.md)) | Producer; `registry_upkeep.py` |
| `.dispatch/files/` | `<task_id>/`: cache of files copied from PCs (7 days unused, 3 GB quota), the only folders purged. Everything else is kept, without limit: the Producer's documents (root or any other folder), dictation corrections and statistics, desk state, `modules/`, `boxfiles/` | `web/files.py`, voice module |
| `.dispatch/web/` | Desk state: `layout.json` (desk layout; backups `layout.json.bak1`…`5`, read-only mode `?readonly=1`: [desk-layout](desk-layout.md)), `boxes.json` and `boxfiles/` (boxes; [copies set aside](#box-copies-set-aside)), `postits.json` (post-its: [postits](postits.md)), `mindmaps.json` (mind maps: [mindmap](mindmap.md)), `answered.json` (decisions answered, any browser), `explain.json` (explanations asked: [decision-explain](decision-explain.md)), `answer-queue.json` (answers waiting for the Producer: [answer queue](answer-queue.md)), `todo.json` (steps of the things to do ticked: [registry on the desk](registry-desk.md)), `presence.json` | desk |
| `.dispatch/producer-watch.json` | Hashes of the Producer's instructions, settings and hooks (mode 600) — [guards](guards.md#changes-of-the-producers-instructions) | `producer_watch.py` |
| `.dispatch/engine.json` | Installed engine version: `commit`, `describe`, `branch`, `repo` (GitHub only), `at` (mode 600) — [update-check](update-check.md) | `maestro engine --install` |
| `.dispatch/update-pending.json` | Update in progress: `from` (commit before it), `at` (mode 600); there after the end = cut, resumed by the next one — [install](install.md#24-updating) | `maestro update` |
| `.dispatch/web/update.json` (fallback `.dispatch/files/update.json`) | Last answer of the update check (new commits on GitHub), keyed on (repo, commit, branch) | `web/update_check.py` |
| `.dispatch/web/desk.json` (fallback `.dispatch/files/desk.json`), `.dispatch/desk.jsonl` | Queue of the Producer's commands to the desk (`{version, seq, cmds:[{id, at, ttl, action, kind, target, urgent, status, by}]}`, TTL 15 min) and journal of its actions on the desk (never purged) — [desk-tools](desk-tools.md) | `web/desk.py` (`POST /api/desk/*`); dispatch (`desk_log`) |
| `.dispatch/web/web-memory.jsonl` (fallback `.dispatch/files/`) | Memory of the desk service every 10 min, 7 days ([memory record](#memory-record)) | `web/memlog.py` |
| `.dispatch/uploads/AAAA-MM-JJ/` | Files the Director attaches to messages (mode 700, 30 days, 1 GB; fields that take them: [attachments](attachments.md)) | `web/uploads.py` |
| `.dispatch/push/` | Web Push keys (`vapid.pem`, mode 600) and `subscriptions.json` | `webpush.py` |
| `.dispatch/outputs/<task_id>/` | Files delivered by a task (`FILE:`), purged after 14 days | workers, `hygiene.py` |
| `.dispatch/events/` | `state.json`, `events.jsonl`, lock shared with the desk for tmux sends | `maestro-events` |
| `.dispatch/deploys.jsonl` | One line per deployment or rollback, never purged | `deploy.sh` |
| `.dispatch/hygiene.json` | Weekly disk report per machine, purges, anomalies | `hygiene.py` |
| `.claude/projects/<project>/*.jsonl` | Transcript of the Producer; the newest file is the active conversation | Claude Code |
| `.claude/projects/<project>/memory/*.md` | Producer's automatic memory (`MEMORY.md` = index), shown in the desk's memory window | Producer |
| `.claude/projects/<project>/memory/archive/open-loops-<year>.json` | Closed registry items and oldest steps of long histories (`history_of`), archived by the daily upkeep (JSON list), read by the journal — [registry](registry.md) | `registry_upkeep.py` |
| `.dispatch/memwatch/` | `snapshots.jsonl`, `b.jsonl`, `curve.html`: size of the always-read memory and context at the first call (B), "Curve" tab of the Memory window — [registry](registry.md#always-read-memory-memory_watchpy) | `memory_watch.py` |
| `maestro/handoff.md`, `maestro/session-context.md` | Handoff note before a session reset; full text of what the `SessionStart` hook summarises | Producer; hook |
| `.ssh/config`, `.ssh/id_ed25519` | Aliases of the worker PCs; the host's key (one key to all PCs) | install, manual |

### Damaged files of the desk

Each case is reported in the journal of `maestro-web` (`journalctl`), never on the page.

| File | Damage | What the desk does |
|---|---|---|
| Transcript of the Producer | Line that is not UTF-8 or not JSON, token count that is not a number | Line skipped, the rest is shown. One report per reading: file, number of lines, byte of the first one, never the content. Reported again after a restart: the line is still there |
| `boxes.json`, `postits.json`, `mindmaps.json` | Not UTF-8, not JSON, without its list | Copied as it is to `<name>.illisible-<date>` when read. The copy of the other folder is used, otherwise the store starts empty |
| The same three | `rev` that is not a number | Copied the same way; the content is shown, `rev` counts as 0 (the other folder wins if it has a higher one) |
| The same three | Cannot be read (permissions, disk), or copy impossible (disk full) | Renamed to `<name>.illisible-<date>` just before the first write; if the rename fails, that folder is not written |

After any damage to `boxes.json`, the copies of filed files are not deleted until a restart that follows a
write. To recover: stop
`maestro-web`, repair the set-aside file, put it back under its name, start `maestro-web`, reload the open pages (a page ignores a
`rev` lower than the one it holds).

### Errors of the desk

Every request that reaches a route gets an answer, body `{error}` (`web/app.py` `_get`, `_post`, `_run`; routes of the modules:
[modules](modules.md)). Frozen route by route in `tests/route_answers.json`.

| What fails | Answer |
|---|---|
| Refusal of a store (layout, boxes, post-its…) | Its own code |
| `ValueError`; body of a POST that is not a JSON object | GET 404, POST 400 with `sent: false` (`/api/upload`, `/api/file/thumb` and the modules: without `sent`) |
| Body too long (message, image of a video, upload) | 400 or 413, once the body has been read (`_too_long`, 64 MB at most; beyond, connection cut) |
| Disk or remote PC (`OSError`, `RuntimeError`) | 503 with the message of the error (500 "cache inaccessible" for `/api/file`, `/api/loop/image`, `/api/file/thumb`). "Notifications unavailable" only on `/api/push/key` |
| Anything else | 500 "internal error: <type>", traceback in the journal. No `sent`: the page asks `/api/send/check` before giving a text back |
| Failure once the answer has begun (file cut half-way) | Connection cut: nothing may be added to what the browser saves |

### Box copies set aside

`boxfiles/` (`~/.dispatch/web/`, fallback `~/.dispatch/files/`) holds the copies of the files filed in a box
(`boxes.Keep`: `t/<task>/<n>-<name>`, `u/<date>/<name>`, `u/h:<path under files/>`), deleted when no box holds them any
more. An earlier version left some behind, sometimes the last copy of a document.

| Subject | Detail |
|---|---|
| When | Once per `boxfiles/` folder, at the first `Keep.sync` (start of the desk), before any deletion |
| What | Every copy present, filed ones included, under `boxfiles/aside/t` and `aside/u` (same relative path): hard links, so no disk space, and the content outlives the deletion of the copy |
| Proof | `boxfiles/aside.json` `{at, copies}`, written once every link is checked (same inode); journal line « copies set aside » |
| Failure | No `aside.json`: nothing is deleted in that folder, journal line « nothing deleted », tried again at each change of a box and at each start |
| Life | Never purged, served or counted in the 2 GB quota of the copies. Delete `aside/` by hand once checked and **keep `aside.json`** (without it, the present copies are set aside again) |

### Memory record

`web-memory.jsonl` (`web/memlog.py`): one line at the start of `maestro-web`, then every 10 min, 1008 lines at most. Numbers only.
Linux only: elsewhere, no thread and no file.

| Field | Meaning |
|---|---|
| `at`, `up` | UTC date; seconds since the start of the service |
| `anon_kb`, `file_kb`, `threads` | `RssAnon`, `RssFile`, `Threads` of `/proc/self/status` |
| `blocks` | Live Python blocks (`sys.getallocatedblocks`) |
| `caches` | Entries per cache (`app.memory_probes`); `out_cache_bytes` in bytes; `null` = not readable |

Reading: `anon_kb` grows while `blocks` and `caches` are flat = memory freed but kept by malloc; `blocks` grows with a cache = that
cache. Last lines: `tail -n 5 ~/.dispatch/web/web-memory.jsonl`.

## Repository

| Path | Role | Deployed to |
|---|---|---|
| `dispatch/server.py`, `core.py` | MCP server `dispatch`: stable shell (tools) and logic reloaded on each call | `~/dispatch/` (venv `.venv`, `mcp<2`) |
| `dispatch/remote_cmd.py`, `denials.py`, `desk_tools.py`, `reports.py`, `task_store.py`, `stream_out.py`, `token_usage.py`, `machine_state.py`, `runner.py`, `task_state.py`, `lost_workers.py`, `handed_files.py`, `meeting_tools.py`, `slips.py`, `quota_routing.py` | [Parts of core.py](#parts-of-corepy) | `~/dispatch/` |
| `dispatch/wait-any.sh` | Blocks until a task ends; run in the background so the Producer is woken up. One at a time: `flock` on `.dispatch/wait-any.lock` (pid in `wait-any.lock.pid`); a second one exits at once naming the running one | `~/dispatch/` |
| `dispatch/quota_guard.py`, `quota_probe.py`, `quota_budget.py` | Quota levels per account (green, caution, tight, ceiling), survival mode for the Producer's account, budget calculator | `~/dispatch/` |
| `dispatch/health_check.py`, `metrics_probe.py`, `loops_reminder.py`, `open_loops.py`, `webpush.py` | Timers and helpers | `~/dispatch/` |
| `dispatch/decision_card.py`, `web/cards.py` | [Decision card](decision-card.md): options, pictures and defects of a question, for the desk | `~/dispatch/`, folder of `web/app.py` |
| `dispatch/events.py` | Watcher of `when` subscriptions (service `maestro-events`) | `~/dispatch/` |
| `dispatch/ci_watch.py` | [CI watch](ci-watch.md), a step of `events.py` | `~/dispatch/` |
| `dispatch/producer_start.py` | Start of the Producer: login and trust checked before a first session, `--continue` or a new conversation | `~/dispatch/` |
| `dispatch/guard.py`, `producer_watch.py` | Tools and files refused to tasks, frames of outside texts; watch on the Producer's instructions ([guards](guards.md)) | `~/dispatch/` |
| `dispatch/registry_upkeep.py`, `memory_watch.py` | Daily, no tokens: archive closed registry items, put forgotten decisions to sleep; watch the always-read memory ([registry](registry.md)) | `~/dispatch/` |
| `web/page.py`, `web/task_titles.py` | Served page with its texts (`index.html`, `i18n.js`: [i18n](i18n.md#desk)); title of a task read from its prompt. `web/app.py` imports their names again | `~/web/` |
| `web/machines_view.py` | Data of the PC cards: projects, health, metrics, latest quota of each account; name of a machine. `web/app.py` imports its names again | `~/web/` |
| `web/task_view.py` | Tasks as the desk shows them: rows, history per PC, data of the task window, file cited by a report. `web/app.py` imports its names again and gives it `DOCS`, `KEEP`, `FILE_CACHE` | `~/web/` |
| `web/task_talk.py` | Talking to a task from its window: copy of a file with its wait, question to Haiku, message to the worker with its attachments, question dismissed. `web/app.py` imports its names again and gives it `UPLOADS`, `MAX_MESSAGE`, `refuse_if_stopping` | `~/web/` |
| `web/registry_view.py` | Open items of the registry with their answers, steps and pictures, Memory window, consolidated journal, deadlines of the clock. `web/app.py` imports its names again and gives it `ANSWERED`, `TODO`, `FILE_CACHE`, `MODULES`, `TRANSCRIPTS`, `MEMORY_DIR`, `upload_local` | `~/web/` |
| `web/transcript.py`, `web/transcript_text.py` | Reading of the Producer's conversation, line after line; its texts: markers and technical messages, what is hidden from a message, hidden comments of a reply. `web/app.py` imports their names again, holds the one `TRANSCRIPT` and gives `transcript.py` its folder (`TRANSCRIPTS`) | `~/web/` |
| `web/explain.py` | Explanations asked on a decision card, `explain.json` (["Explain"](decision-explain.md)) | `~/web/` |
| `web/store_file.py` | Files of `answered.json`, `explain.json`, `todo.json`, `postits.json`, `mindmaps.json`, `boxes.json`: atomic write into the first writable folder, choice of the copy read, [damaged file](#damaged-files-of-the-desk) set aside. Each store keeps its checks, its lock and its errors. `layout.py`, `answer_queue.py`, `desk.py` write their own files | `~/web/` |
| `web/producer_tmux.py` | The Producer's terminal: screen read (menu, input area, turn in progress), menu closed, message pasted and seen to arrive in the transcript, keys of a session cleanup, lock shared with `maestro-events`; what a stop of the desk waits for (`inflight`, `launches`) and refuses (`STOPPING`). `web/app.py` imports its names again and gives it `TRANSCRIPT`; `AnswerPort` stays there with the queue of answers and the cleanup it reads | `~/web/` |
| `web/session_reset.py` | [Session cleanup](session-cleanup.md): `SessionReset`, last checks before `/clear`, `/rename`, thresholds of the automatic rule, `MAESTRO_RESET_*` settings. `web/app.py` imports its names again, holds the one `RESET` with its loop (`reset_loop`) and the limits of a stop (`STOP_RESET`), and gives it `TRANSCRIPT`, `TRANSCRIPTS`, `ANSWERS`, `TYPING` | `~/web/` |
| `web/producer_tmux.py` `producer_model` | Model on the Producer's card: last reply of the transcript or last `/model` (`model_set`), API errors (`<synthetic>`) and sub-agents ignored; hidden when the tmux session (`session_created`) is newer than that line (restart, maybe on another model), until the next reply: nothing in the transcript gives the model earlier. Not verified: a real restart of the Producer, `/model` in the interactive screen (format read from `claude -p`) | `~/web/` |
| `dispatch/tmuxscreen.py` | Reads the Producer's tmux screen: Claude Code menu left open ([menu left open](#menu-left-open)), text of the input area ([session cleanup](session-cleanup.md#rules-for-the-keys)) | `~/dispatch/` |
| `dispatch/hygiene.py`, `hygiene_win.ps1` | Weekly purge and disk report, on the host and on PCs | `~/dispatch/` |
| `dispatch/settings.py` | Typed settings: one table, precedence, `python3 settings.py` prints effective values | `~/dispatch/` |
| `dispatch/modules.py` | Optional module loader (discovery, manifest, activation) | `~/dispatch/` |
| `dispatch/prompts.py` | Renders the Producer's prompt and the worker preamble | `~/dispatch/` |
| `prompts/producer.md`, `prompts/worker/{fr,en}.md`, `prompts/desk/{fr,en}.md` | Producer's role (template), worker instructions and desk prompts (free chat, task question, aside) by language | `~/dispatch/prompts/` |
| `dispatch/i18n.py`, `i18n/<lang>.json` | Texts the engine writes (`i18n.t(key, ...)`), language from `lang`, titles from `user_title` / `assistant_title`; protocol markers (`FILE:` / `FICHIER:`, `QUESTION:`...) written in `lang`, read in both languages ([i18n](i18n.md)) | `~/dispatch/`, `~/dispatch/i18n/` |
| `maestro/.claude/settings.json`, `maestro/.claude/hooks/*.sh` | Producer's permissions; `SessionStart` (summary of constraints, open items and next steps, output under 8 KB), `PreToolUse` on Bash (`bash-guard.sh`: refuses `wait-any.sh` started with a shell `&`, inside `sh -c`, or under `timeout` / `nohup` / `setsid`, exit 2; quoted text and `echo` / `printf` arguments are ignored; the message says the whole command was cancelled, parts before it included) and `PostToolUse` (`check-loops.sh`: checks the registry after each Edit/Write, and after a Bash command that names `open-loops.json`) | `~/maestro/.claude/` |
| `web/app.py`, `web/modhost.py`, `web/auth.py`, `web/*.py`, `web/static/*` | Desk server, module host, authentication, files, layout, boxes, post-its (`postits.py`), mind maps (`mindmaps.py`, page model `mindmap.js`, window `mindmap-ui.js`: [mindmap](mindmap.md)), [journal](journal.md), agenda; many windows: [desk-scale](desk-scale.md) (`lod.js`) | `~/web/` |
| `modules/<id>/` (`presence`, `voice`, `aside`, `run`, `power`, `screen`, `speak`) | Optional modules, see [modules](modules.md) | `~/modules/` |
| `voice/` | Dictation service (`stt.py`, corrections, install script) | `~/voice/` (venv) |
| `units/*.in` | systemd unit templates, rendered by `bin/maestro units` | `~/.config/systemd/user/` or `/etc/systemd/system/` |
| `bin/maestro` | Command of the installation: `init`, `doctor`, `status`, `units`, `conf`, `engine`, … | `~/.local/bin/maestro` |
| `install.sh` | Installer (see [install](install.md)) | run from the clone |
| `deploy.sh` | Deploys the clone to the installation by group (`web`, `voice`, `dispatch`, `hook`, `units`, `modules`), with checks, backup and `rollback` | run from the clone |
| `setup-worker.ps1` | Prepares a Windows PC (administrator): OpenSSH, host key, firewall rule limited to the tailnet, checks `claude` | each worker PC |
| `tools/unity-ensure/` | Optional helper for Unity editors on worker PCs (reference copy) | worker PCs |
| `tools/safe-rm/` | Deletion limited to the allowed folders, for workers whose `rm` is refused (reference copy) | worker PCs |
| `tools/app-launch/` | Opens an `.exe` of a project folder on the logged-in user's screen, for workers whose `schtasks` is refused (reference copy) | worker PCs |
| `tools/desk-clip/` | Clipboard helper of a PC displayed by the module `screen` | each PC displayed |
| `tools/secret-guard/` | Masks the secrets of a command output or a file, and optional hook that refuses to read listed devices unmasked; off until an installation activates it | each PC that wants it |
| `tools/mesure_couts.py` | Read-only cost estimate from task outputs and transcripts | host |
| `tools/git-hooks/pre-push` | Quick suite before every push ([CONTRIBUTING](../CONTRIBUTING.md#before-every-push)) | clones that push |
| `changelog.d/`, `tools/changelog.py` | Pending changelog entries, one file per change, and their assembly into `CHANGELOG.md` at a release ([format](../changelog.d/README.md)) | — |
| `instance-example/` | Template of the instance folder ([configuration](configuration.md#instance-folder)) | copied to the instance |
| `tests/` | Test suite (unittest). Browser tests need Chromium; see [CONTRIBUTING](../CONTRIBUTING.md) | — |

## Parts of core.py

`dispatch/core.py` is split into parts, files `dispatch/<part>.py` it loads with `_part("<part>")`:

| Part | Content |
|---|---|
| `remote_cmd` | Command lines sent to the worker PCs, script that stops a task there |
| `denials` | Permission refusals of a worker, read from `out.json`: list, flag of `tasks`, lines of `task_result` |
| `desk_tools` | Tools of the Producer on the web desk: calls to the desk's API, journal, windows, post-its, mind maps ([desk tools](desk-tools.md)) |
| `reports` | Reading of a worker's report and messages: `QUESTION:` and its options, report cut for `task_result`, `ATTENTE:` / `REPRISE:` of a blocked task ([tasks](tasks.md#blocked-tasks)) |
| `task_store` | Paths under `$DISPATCH_HOME`, registry `config.json`, folder and `meta.json` of a task, sort key of the lists (`start_key`) |
| `stream_out` | Reading of a task's `out.json`: final `result` (only the appended part read again), model of the `init` event |
| `token_usage` | Context, tokens and API-equivalent cost of a task (desk gauges), price of the prompt cache: warnings and refusal of a follow-up ([tasks](tasks.md#consumption)) |
| `machine_state` | State of a machine before a launch: reachable, project's folder, same repository elsewhere, reservable memory ([memory](memory.md)) |
| `runner` | Launch and stop of a worker: `WRAPPER` and its waiting times, start on the host or over ssh, identity of a launcher, stop on the host and on the worker's machine ([tasks](tasks.md)) |
| `task_state` | State of a task read from its folder, dead launcher, launch lock, tasks of a session ([tasks](tasks.md#lost-launcher)) |
| `lost_workers` | Worker of a task whose link was lost: stopped on its PC and verified before a relaunch ([tasks](tasks.md#old-worker-stopped-before-a-relaunch)) |
| `handed_files` | `attachments` of `run_task` / `follow_up`: the Director's uploads, and files delivered by a finished task of the host, checked then copied ([attachments](attachments.md#file-delivered-by-a-task-of-the-host)) |
| `meeting_tools` | Meetings: folder, turns, conclusion, thread for the desk, tools of the Producer, `end_meeting` and `desk_view`. `core.py` gives it two rules of `quota_routing`, loaded later: `obsolete_check`, `survival_block` |
| `slips` | Messages injected into a running task: mailbox, state of each message, relaunch of the unread ones ([tasks](tasks.md#injecting-a-message-into-a-running-task)); reminders to delegate, long-chain advice, sub-agents in `tasks` ([subagents](subagents.md#delegation-signals)). `core.py` gives it `freeze_check` and `survival_block` of `quota_routing`, loaded later, and, at each call of `slip_flush`, `_follow`, which stays there |
| `quota_routing` | Account of a machine, freeze, twins, obsolete projects, Unity project in use, quota rule (`quota_route`: reading, decision without any reading, twin, texts), queue and its start ([quota](quota.md)), tool `budget`, survival mode. `core.py` gives it what stays there: `producer_account`, `check_model`, `check_effort`, `card_lineage`, `_inherit_effort` and, at each call of `start_queued`, `launch` and `resume` (`core.start_queued` and `core.dequeue` keep their signatures) |

| Rule | Why |
|---|---|
| Each run of `core.py` runs its parts again, in the order of the calls. If a part fails, all of them go back to their previous version and the previous `core.py` stays in service | `server.py` only watches `core.py`: a part changed alone is loaded once `core.py` changes too, or its date (`deploy.sh` and `maestro engine --install` do it: [deploy](deploy.md#parts-of-corepy)) |
| `core.py` imports again by name everything that left it, private names included | `core.X` and `server.X` keep working for the desk, `events.py` and the tests |
| A part never imports `core`; another part, only at its top, after its `_part` call | One version of everything per run |
| A part imports the reloaded siblings (`settings`, `i18n`…: `SIBLING_DEPS`) as `import x`, at its top | `_part` replaces them by the live handles; `from x import y` would keep the old `y` |
| Names unique across `dispatch/` and `web/`, no subfolder | The desk loads both folders by short name; `deploy.sh` ignores subfolders |
| A test that replaces a name used by a part replaces it in the part (`sys.modules["<part>"]`), or on `core` after `follow_parts(core)` (`tests/core_names.py`: `core` and every part that has the name) | The part does not read the names of `core`: a fake left on `core` alone lets the part call the real function |

Tests: `tests/test_core_parts.py`, `tests/test_structure.py`.

## Where to change what

First file to open for a change, and a word to search there. Checked by `tests/test_structure.py` (files and words exist):
code that moves takes its row with it. What each folder is for: [Repository](#repository).

| To change | Open | Look for |
|---|---|---|
| Launch, resume or cancel of a task | `dispatch/core.py` | `def launch(`, `def follow_up(`, `def cancel_task(` |
| Step of a launch: refusals, arguments of claude, instruction to the worker, files and start under the launch lock | `dispatch/core.py` | `def _launch_checks(`, `def _launch_args(`, `def _launch_brief(`, `def _launch_start(` |
| Script around a worker, its waiting times, start on the host or over ssh, stop | `dispatch/runner.py` | `WRAPPER = `, `def launch_local(`, `def launch_remote(`, `def stop_worker(`, `def stop_remote(` |
| Launch lock, tasks of a session | `dispatch/task_state.py` | `class _LaunchLock`, `def session_task(` |
| State of a task | `dispatch/task_state.py` | `def state_of(`, `def settle(` |
| Reading of a task's output | `dispatch/stream_out.py` | `def read_output(`, `def run_model(` |
| Registry `config.json`, task folder and `meta.json` | `dispatch/task_store.py` | `def load_config(`, `def write_meta(` |
| Machine checked before a launch: reachable, project's folder, memory | `dispatch/machine_state.py` | `def reach_check(`, `def check_dir(`, `def memory_check(` |
| Command sent to a worker PC | `dispatch/remote_cmd.py` | `def remote_command(`, `def job_launcher(` |
| Question, options, cut of a report | `dispatch/reports.py` | `def question_of(`, `def cut_report(` |
| Blocked task: `ATTENTE:` / `REPRISE:` lines | `dispatch/reports.py` | `def blocked_of(`, `def _scan_block(` |
| Message injected into a running task, relaunch of the unread ones | `dispatch/slips.py` | `def slip(`, `def slips_of(`, `def slip_flush(` |
| Reminder to delegate, advice on a long chain | `dispatch/slips.py` | `def nudge_of(`, `def chain_note(` |
| Gauges: context, tokens, cost of a task | `dispatch/token_usage.py` | `def task_usage(` |
| Prompt cache: price tables, warnings and refusal of a follow-up, exact model behind an alias | `dispatch/token_usage.py` | `def cost_guard(`, `MODEL_CURRENT`, `INPUT_PRICE` |
| Permission refusals of a task shown to the Producer | `dispatch/denials.py` | `def permission_denials(`, `def denials_lines(` |
| Quota rule before a launch: what it reads, decision, choice of the twin | `dispatch/quota_routing.py`, `dispatch/quota_guard.py` | `def _quota_facts(`, `class _QuotaFacts`, `def _quota_reason(`, `def _quota_twin(` |
| Quota rule before a launch: texts of the answer | `dispatch/quota_routing.py` | `def _launch_note(`, `def _hold_text(` |
| Quota queue, list of the twins | `dispatch/quota_routing.py` | `def dequeue(`, `def twins_of(` |
| Survival mode: running tasks cut and queued again | `dispatch/quota_routing.py` | `def survival_sweep(`, `def survival_cut(` |
| Launch refused: frozen account, obsolete project | `dispatch/quota_routing.py` | `def freeze_check(`, `def obsolete_check(` |
| Quota budget | `dispatch/quota_budget.py` | |
| Producer's tools on the desk: windows, post-its, mind maps | `dispatch/desk_tools.py` | `def desk_show(`, `def postit(`, `def mindmap(` |
| Producer's tools on the desk that read the meetings | `dispatch/meeting_tools.py` | `def end_meeting(`, `def desk_view(` |
| Producer's tool on the boxes of the desk | `dispatch/core.py` | `def box_arrange(` |
| Meetings | `dispatch/meeting_tools.py`, `web/app.py`, `web/static/win-meeting.js` | `def meeting_open(`, `def meeting_post(`, `function openMeetWin(`, `function meetInit(` |
| Signature of a tool of the Producer | `dispatch/server.py` | `_call(` |
| Instructions given to the workers | `prompts/worker/en.md`, `prompts/worker/fr.md`, `dispatch/prompts.py` | |
| Setting | `dispatch/settings.py` | |
| Text or protocol marker | `i18n/en.json`, `i18n/fr.json`, `dispatch/i18n.py` | `MARKERS` |
| `when` conditions, waking the Producer | `dispatch/events.py` | |
| Route of the desk API | `web/app.py`, `tests/test_routes.py` | `ROUTES = {`, `RAW_ROUTES = {`, `CASES = {` |
| Errors of the routes, checks before them (host, sign-in, origin) | `web/app.py` | `def do_GET(`, `def do_POST(`, `def _post(` |
| Content of `/api/state` | `web/app.py` | `def state(` |
| Data of the PC cards, latest quota of each account, renaming a machine | `web/machines_view.py` | `def machines(`, `class QuotaScan`, `def quotas(`, `def rename_machine(` |
| Row of a task in the lists, history per PC, data of the task window, file cited by a report | `web/task_view.py` | `def task_row(`, `def older_tasks(`, `def task_detail(`, `def task_file(` |
| Question about a task, message to its worker, attachments sent to a PC, copy of a file of a task | `web/task_talk.py` | `def ask_task(`, `def direct_follow_up(`, `def worker_attachments(`, `def task_file_wait(` |
| Registry on the desk (open items, answers, steps, pictures), memory files, journal object, clock | `web/registry_view.py` | `def pending_decisions(`, `def loop_image(`, `def maestro_memory(`, `def journal_obj(`, `def agenda_now(` |
| Reading of the Producer's conversation, by kind of line | `web/transcript.py` | `class Transcript`, `def _add_user(`, `def _add_absorbed(`, `def _add_reply(` |
| Texts of the Producer's conversation: messages hidden or shown in grey, suggestion and sentence to say | `web/transcript_text.py` | `def tech_kind(`, `def unpaste(`, `def split_suggestion(`, `def split_say(` |
| Sending to the Producer, tmux keys, screen read | `web/producer_tmux.py`, `dispatch/tmuxscreen.py` | `def send_to_maestro(`, `def submit(`, `def pane_input(` |
| Launches and sends waited for when the desk stops | `web/producer_tmux.py`, `web/app.py` | `def launches(`, `def inflight(`, `def stop(` |
| Answers to decision cards, one per turn | `web/answer_queue.py`, `web/app.py` | `class Queue`, `class AnswerPort` |
| Session cleanup | `web/session_reset.py` | `class SessionReset`, `def clear_maestro(`, `def auto_thresholds(` |
| Texts put into the served page | `web/page.py` | `def render_page(`, `def page_texts(` |
| Title of a task on the desk | `web/task_titles.py` | `def task_title(`, `def guess_title(` |
| Sign-in, allowed origins | `web/auth.py` | |
| File served by the desk (new page script) | `web/app.py`, `web/static/index.html` | `STATIC_FILES`, `<script src=` |
| Boxes, post-its, mind maps: data | `web/boxes.py`, `web/postits.py`, `web/mindmaps.py` | |
| Boxes on the desk (automatic, Director's), preview of a card, menu of the map | `web/static/win-boxes.js` | `function openBoxWin(`, `function mbSync(`, `function floorMenuOpen(`, `function boxesInit(` |
| File of a small store of the desk: write, fallback folder, invalid file | `web/store_file.py`, `tests/test_store_file.py` | `def write(`, `def read_items(`, `def read_newest(` |
| Map: zoom, drag, mini-map | `web/static/app.js`, `web/static/lod.js` | `---------- vue`, `---------- pointer`, `---------- mini-carte` |
| Gauges of the PC cards: quota dials and chips, PC resources | `web/static/pc-gauges.js`, `web/static/seuils.js` | `function quotaParts(`, `function resHtml(` |
| Card « Machines »: rows, panes, order, detached PCs ([machines-card](machines-card.md)) | `web/static/pc-list.js`, `web/static/pc-list.css` | `function renderPcs(`, `function paneHtml(`, `function pcsDragStart(`, `function pcsOut(` |
| PC cards: state, running tasks and meetings, module links and notes, tabs | `web/static/pc-cards.js` | `function machineHtml(`, `function renderMachines(`, `function projRows(`, `function mTabsHtml(`, `function pcCardsInit(` |
| Common base of the page: element lookups, interface scale, escaped text, time strings | `web/static/desk-dom.js` | `function anchorK(`, `function tmPatch(` |
| Attachments shown, sound player, video thumbnails, full-screen viewer | `web/static/desk-media.js` | `function attHtml(`, `function audToggle(`, `function lbOpen(`, `function mediaInit(` |
| Kind of window: reopening, closing, titles, place on the phone ([desk-layout](desk-layout.md#kinds-of-window)) | `web/static/desk-ui.js`, `web/static/app.js`, `tests/test_win_kinds.py` | `const WIN_KINDS`, `function winKind(`, `function restoreWin(`, `const CORE_TYPES` |
| Icon of a window, microphone of a field, kinds of dictable fields | `web/static/desk-ui.js` | `const WIN_ICO`, `const winTile`, `const dictKit`, `const DICT_KINDS`, `function deskUiInit(` |
| [Journal window](journal.md) (day summary) | `web/static/win-journal.js`, `web/journal.py` | `function openJrWin(`, `function jrInit(` |
| What the Producer consumes (band of the Journal) | `web/producer_usage.py`, `web/static/win-journal.js` | `class ProducerUsage`, `def band(`, `function jrBand(` |
| Memory and History windows | `web/static/win-memory.js` | `function openMemWin(`, `function openHistWin(`, `function memInit(` |
| Update window, gallery of the images of a message | `web/static/win-update.js`, `web/update_check.py` | `function openUpdWin(`, `function openGalWin(`, `function updInit(` |
| Post-its: windows, list | `web/static/win-postits.js` | `function openNoteWin(`, `function openPisWin(`, `function piInit(` |
| Free discussions: list, windows | `web/static/win-talk.js`, `web/chats.py` | `function openTalksWin(`, `function openTalkWin(`, `function talkInit(` |
| Aside: « Ask… » on a selected text, cost of a question | `web/static/win-aside.js`, `modules/aside/web.py` | `function openAside(`, `function asideCostTxt(`, `function asideInit(` |
| Task window: activity, usage, injected messages, question and message to the lead | `web/static/win-task.js` | `function openTaskWin(`, `function usageHtml(`, `function taskInit(` |
| Conversation window | `web/static/app.js` | `---------- rendu` |
| Message field: sending, attachments, height | `web/static/composer.js` | `async function send(`, `function piecesAdd(`, `function autosize(`, `function composerInit(` |
| Markdown on the desk: messages, code blocks, documents | `web/static/desk-md.js` | `function md(`, `function mdDoc(` |
| Dictation: microphone, review pop-up, visualizer | `web/static/dictation.js` | `function startRec(`, `function dpOpen(`, `function listen(`, `function dictationInit(` |
| "To decide" window: list, chantier pane, answers sent together | `web/static/win-decide.js` | `function openDecWin(`, `function adBlockHtml(`, `function decideInit(` |
| Decisions: cards, answers, marks, automatic opening | `web/static/decisions-chat.js`, `web/static/decision-view.js`, `dispatch/decision_card.py` | `function cardHtml(`, `function autoDecs(`, `function decSent(`, `function decisionsInit(` |
| "To do" window | `web/static/win-todo.js`, `web/todo.py` | `function openTodoWin(`, `function todoInit(` |
| "Explain" on a decision, notes above its choices | `web/static/decision-explain.js`, `web/explain.py`, `dispatch/open_loops.py` | `function notes(`, `async function submit(`, `def waiting(`, `def explanations_of(` |
| Questions read by the desk: options, recommendation, answers chosen | `web/static/decision-parse.js`, `dispatch/decision_card.py` | `function parseQuestion(`, `function loopOptions(` |
| Mind map window | `web/static/mindmap-ui.js`, `web/static/mindmap.js` | |
| Phone layout: conversation, panels, menu sheet | `web/static/phone.js`, `web/static/app.css` | `function phOpen(`, `function phRender(`, `function phMode(`, `function phoneInit(` |
| Phone: menu, reports to read, open documents ([phone](phone.md)) | `web/static/phone-menu.js`, `web/static/phone-menu.css` | `function phMenuHtml(`, `const phUnread` |
| Layout of the desk, kept on the host | `web/static/layout.js`, `web/layout.py` | |
| Optional module | `dispatch/modules.py`, `web/modhost.py` | |
| Installation, deployment | `bin/maestro`, `install.sh`, `deploy.sh` | |

## Not verified

- Memory of `maestro-web` (2026-12-29): the growth was reproduced and reduced on made-up data only; the effect on a real
  installation is to be read in the [memory record](#memory-record) after a few hours.
- Floor right click after the removal of the pen (2026-12-16): `rcBegin` / `rcEnd` in `app.js` (menu on release
  without moving, no menu after a drag, no browser menu) and the edited `test_boites` step 8 / `test_plan` have not run
  in a browser (Chromium not allowed on the dev PC); run them on the host.
- Menu left open (2026-12-15): footer read on a real screen for a tool page of `/mcp` only; other menus (`/config`,
  `/model`, permission prompt) are untested. The desk banner has never run in a browser (`test_menu_ouvert.Bandeau`
  needs Chromium). The session clean-up waiting before `/clear` is tested with fakes only.
- Large files (2026-12-12): a real copy of about 500 MB from a Windows PC through a reverse proxy (202, then the player
  resumes in a real browser), real `scp` throughput against `COPY_TIMEOUT`, the progress shown on a real copy, a download on a phone.
- Files opened in the installed app (2026-12-13): PDF window and viewer, discussion links in the app on
  Android / iPhone and on a computer. Not tried in a real installed app.
- Sounds (2026-12-14): a real iPhone / Android (tap, lock screen), Safari (`ogg`, `opus` unsupported there), 24-bit or
  float WAV, a copy longer than `COPY_WAIT` (202, retry: a retried `play()` may need a second tap on iOS). Browser test
  `tests/test_audio.py` covers desktop and phone width in headless Chromium.
- PC card tabs (2026-12-19): tab switching, the line fitting on a narrow card and the phone view have not run in a
  browser (Chromium not allowed on the dev PC); the edited `test_historique_pc`, `test_reunions`, `test_cartes_pc` run on
  the host.
- Desk stability (2026-12-15): times patched in place (`tm` / `tmPatch`: PC cards, History, discussions list) and the
  stability measure (`window.__stab`, `?stab=1`) tested only by `tests/test_rendu_cible.py` (headless Chromium, not run
  on the dev PC); not yet watched on a real desk with running tasks. Since 2026-12-20 every periodic render of a window (task,
  meeting, discussion, discussions list, History, Memory, Journal, PC cards, tooltip, "To decide", clock thread) goes
  through `domPatch` (`web/static/morph.js`: nodes kept, only what differs is written), guarded by `tests/test_morph.py`;
  not yet watched on the Director's GPU screen.
