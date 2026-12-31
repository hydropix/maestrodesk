# Changelog

All notable changes to MaestroDesk are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.2.0] - 2026-12-31

### Added

- "To decide": "Explain" next to "Other…" asks the Producer for more about a choice, typed, dictated or empty ("more details"), without
  answering: the card stays, marked "Explanation requested", and the reply shows above the choices (registry field `explanations`).
  See [docs/decision-explain.md](docs/decision-explain.md). **Upgrading**: deploy `web`, `dispatch`, `hook` and `modules`, restart
  `maestro-web` and `maestro-events`; add the rule of `prompts/producer.md` ("Explanations") to an instance that has its own instructions.
- Desk: one card « Machines » for all the PCs: a row of fixed height per PC, in the order you choose (drag, or Alt + ↑ ↓ on the row), and
  a pane for the chosen one. Tasks no longer change its size nor its place. A PC can be detached into a card of its own, at its
  last place, or at a free one when something is there now. On the phone, « PC » opens the same list in words, then one panel per machine ([machines-card](docs/machines-card.md)).
  **Upgrading**: deploy `web` and `dispatch` (texts), restart `maestro-web`, reload the pages. The places of the former PC cards stay in the layout.
- Module `speak`: after a spoken announcement that asks something (question or decision announced by the desk, sentence of the
  Producer with a question mark), the microphone opens for the answer and closes after 3 s if nobody speaks. The answer goes through
  the review of the dictation, never sent by itself. Only when the browser already allows the microphone; "Answer out loud" in the menu
  of the voice button turns it off, on by default where the voice is on. **Upgrading**: deploy `dispatch`, `web` and `modules`
  together, restart `maestro-web`, reload the pages. See [modules/speak/reply.md](modules/speak/reply.md).
- Module `speak`: `SPEAK_SPEED` in `env/speak.env` (0.8 to 1.5, default 1.0: nothing changes), speed of the voice for "Listen" and
  the announcements, same pitch. **Upgrading**: deploy `modules` and `units` together (the unit starts a new file of the module),
  restart `maestro-speak` only. See [modules/speak/README.md](modules/speak/README.md#speed).
- Phone: the menu is a dashboard that fits on one screen: counters (to decide, to do, running, to read), tools three per line,
  theme and notifications. A finished report no longer opens a window: it goes to "To read", and is archived once opened or after
  12 h; a failure stays until it is opened. New screens "To read" / History and "Open documents", with a way back to the menu. The
  reports left open on a phone are sorted the same way at the first load, none is deleted. **Upgrading**: deploy `web`, restart
  `maestro-web`, reload the phone. See [docs/phone.md](docs/phone.md).
- Memory record of the desk: `web-memory.jsonl`, every 10 min, 7 days, numbers only. See
  [docs/architecture.md](docs/architecture.md#memory-record).
- Decision cards, written by the leads: the workers are told the format of a question with choices and of its pictures. A report
  that does not follow it is sent back to its lead once, with the exact list; refused by a freeze, the quota or the cost guard, or
  still wrong afterwards, the card is shown as it is and can always be answered. The Producer files a question from its task,
  `extra(name="decision")`, without copying options nor pictures. **Upgrading**: deploy `dispatch` and `web` together, restart
  `maestro-web` and `maestro-events`, then render the Producer prompt; no Reconnect. Sessions started before are never sent back.
  See [docs/decision-card.md](docs/decision-card.md#sent-back-to-the-lead).
- Module `speak`: what an announcement is about is shown while it is said and until it is looked at: outline on the window and the
  item, or on the button that leads there, and one banner that opens it; also on the phone, also for the ids of
  `<!-- say <ids>: … -->`. Nothing opens nor moves by itself. A question filed in the registry is announced under its new name
  ("decision", "to do"), a question or a decision waits until the desk may show it, and everything is checked again when the voice
  speaks. **Upgrading**: deploy `dispatch` (texts), `web` and `modules` together, restart `maestro-web`, reload the pages. See
  [modules/speak/screen.md](modules/speak/screen.md).
- Registry upkeep: the Producer's promises without a trigger (`todo` without `when`, quiet for more than 7 days,
  `MAESTRO_STALE_DAYS`) are reported in one bounded line at session start, in the log and in `--week`; never closed nor put to
  sleep. The oldest steps of a history over 3000 characters (`MAESTRO_HISTORY_MAX`) move to the yearly archive, which is written and
  checked first. **Upgrading**: deploy `dispatch`, then `hook` and the Producer prompt; copy `open-loops.json` before the first
  real run, no service to restart. See [docs/registry.md](docs/registry.md).
- "To decide", big view: pictures or videos of the options large, at one place and one size, with a view selector shared by all the
  options; board, before / after, "See also", "Enlarge" inside the desk. A click on an option now only selects it: "Validate this
  choice" sends. Choice, view and text of "Other…" survive a refresh and a reload. What a report lacks is said in one sentence and
  never blocks the answer. Phone: a list, then one decision at a time. **Upgrading**: deploy `dispatch` and `web` together, restart
  `maestro-web` and `maestro-events`. See [docs/decision-view.md](docs/decision-view.md).
- Decision cards, reading of a new format: `FILE A: <path> | <view>` (picture or video of an option), `FILE board ABC:`,
  `FILE before:` / `FILE after:`, `FILE: <path> | <caption>` and their French forms. The kind of card is deduced, letters written in
  the labels are given to the buttons, and what is wrong (missing picture, other letters, other proportions…) is listed for the page
  (`card` in `/api/state`), without ever blocking an answer. The instructions of the workers come later.
  **Upgrading**: deploy `dispatch` and `web` together, restart `maestro-web` and `maestro-events`. See
  [docs/decision-card.md](docs/decision-card.md).
- `tools/secret-guard` (optional, off until an installation activates it): `mask.py` runs a command or reads a file and hides
  its secrets, by field name or by shape; `command_guard.py`, a Claude Code hook, refuses to read the listed devices without
  it. Addresses and names of a site stay in its own `config.json`. **To use it**: copy the folder on each PC, write the
  config, add the hook. See [tools/secret-guard/README.md](tools/secret-guard/README.md).
- Module `power` (off by default): "Shut down" on the cards of the Windows PCs, on a PC and on a phone, never on the host.
  Confirmation with the running tasks and open meetings, 15 s to cancel, full shutdown that never forces applications to close, then
  "off", or "still on" with the applications that hold it back. Desk opened through Cloudflare Access only. A machine is left out with
  `"power_off": false` in the registry. Module API: `desk.cardNote`. See [modules/power/README.md](modules/power/README.md).
- Module `speak`: the desk announces by itself, where the voice is on, blocked and failed tasks, questions and decisions, ends of
  tasks of 20 min or more, deferred starts and the return of an awaited PC: once each, grouped, after 45 s, without repeating the
  Producer (`<!-- say <task id>: … -->` names the task a sentence is about). The button of the console now opens a choice: mute,
  important (default where the voice was on), everything. See
  [modules/speak/README.md](modules/speak/README.md#automatic-announcements).
- Module `speak`: spoken announcements. The Producer may end a message with a hidden `<!-- say: … -->` (a short sentence); the
  desk says it without a click on one screen only, the last one used among those where the voice was switched on (new button
  of the console, off by default, never on a phone). It waits for a dictation, a reading or an open meeting, is given up after
  90 s, and keeps 3 min between two sentences and the quiet hours (`MAESTRO_QUIET_HOURS=0-0` in `env/web.env`: none); silent after 2 h without use of the desk. Module API: `desk.onPoll`. **To use it**: update the
  desk, then tell the Producer in its prompt when to write the comment. See
  [modules/speak/README.md](modules/speak/README.md#announcements).
- `tools/unity-ensure`: no editor is opened (exit 7) when Windows can reserve less than 24 GB more (commit; `-MinCommitGB`, `0` =
  off), however much RAM is free; the report gives the figures (`memory`) and the clean and unused Unity to relaunch
  (`relaunch`), which the worker proposes to the user. Ordinary tasks and open editors are not blocked. New file
  `eval-clean.cs` to copy on the PCs. See
  [tools/unity-ensure/README.md](tools/unity-ensure/README.md#memory-before-opening).
- Guards against texts that try to give orders to a task or to the Producer, without any new confirmation: tasks do not get the
  tools that launch tasks, their file tools do not read keys and credentials (new setting `secret_paths` completes the
  list), the desk never copies nor serves such files, outside texts reach the Producer between `<external-text>` tags, and a
  change of its instructions, settings or hooks outside an update sends a notification. They reduce the risk, they do not
  remove it. **Upgrading**: render the Producer's prompt again; restart `maestro-web` and `maestro-events`. See
  [docs/guards.md](docs/guards.md).
- Module `speak` (off by default): "Listen" on each reply of the Producer, read aloud by a voice that runs on the host (Kyutai
  Pocket TTS, French): first paragraph, then "Read on"; "Stop" ends the sound and the computing; silent before the microphone
  opens. The text never leaves the machine. Settings `speak_words`, `speak_lang`, `SPEAK` in `install.conf`, `./install.sh
  --speak`. Module API: `desk.messageButton`, `messagesChanged`, `onMic`, `micOpen`. See
  [modules/speak/README.md](modules/speak/README.md).
- "Full screen" on the windows of documents, images, videos, sounds, PDF, HTML pages and on reports: the window fills the whole
  app; again or Esc, back to its size and place, reading position, playback and typed text kept. A window that arrives
  meanwhile is announced in the bar. HTML files of a task are now shown (sandboxed) in their window. See
  [docs/desk-fullscreen.md](docs/desk-fullscreen.md).
- **Removed**: "Tab ↗" and every tab or separate window for a content of the desk (they left the installed app). What cannot be
  shown is offered as a download. Module `screen`: no more link to a new tab; every machine of `screen_urls` opens in its
  card. **Upgrading**: the setting `screen_window` no longer exists (ignored); `screen_urls` now needs https addresses and
  `public_url`, and allows these origins in the desk's `frame-src`. Not on a phone, nor at another address of the desk.
- Module `screen`: "Sign in again" on the card when the sign-in of the screen has expired: its page takes the place of the desk in
  the same window, then Back returns to the desk, windows and unsent text kept, and the screen starts again.
- Module `screen`: pause / resume button in the bar of the card. Pause closes the stream; the card stays in its place, and stays
  paused when folded, filed in a box or after a reload, until resumed by hand.
- Module `screen`: Ctrl+C, Ctrl+X and Ctrl+V go through between the PC that watches and the PC displayed, both ways (text). Off by
  default: setting `screen_clipboard`, a helper on each PC displayed (`tools/desk-clip`), Cloudflare Access, and
  `still_install.py` run again. See [modules/screen/clip.md](modules/screen/clip.md).
- Module `screen`: the last picture stays in the card while its screen is paused or cut out of sight, then until the first new
  one. Needs a small script in the page of the remote-screen tool (`modules/screen/still_install.py`); without it, the
  pause is as before. See [modules/screen/still.md](modules/screen/still.md).
- Memory of the PCs: the memory Windows can still reserve (commit) is read every minute with the RAM and shown on the PC
  card. Under `memory_warn_gb` (8 GB) a task starts with a visible warning; a task declared `loads_model=true`
  (`run_task`, `follow_up`) is refused under `memory_model_gb` (16 GB). No recent reading never blocks. **Upgrading**:
  Reconnect dispatch for the new parameter, restart `maestro-web` and `maestro-events`. See
  [docs/memory.md](docs/memory.md).
- Module `screen` (off by default): "View screen" on the card of each PC that has an address in the new setting
  `screen_urls`, opened in a new tab. It only opens a link: the security of the access depends on the tool you chose.
  Module API: `desk.cardLink`. See [modules/screen/README.md](modules/screen/README.md).
- Module `screen`: "View screen" opens the screen of a PC in a card of the desk (moved, folded, filed in boxes like any
  card; when it cannot, the click says why and offers the tab), for the machines of the new
  setting `screen_window` (empty by default: nothing changes, security policy included). Full screen with the reserved
  keys, stream cut after 30 s folded, never started by itself. Module API: `api.frame_src`, `desk.cardButton`, `min`,
  `busy` and `box` of `desk.window`, `close` that may return a promise. See
  [modules/screen/README.md](modules/screen/README.md#card-of-the-desk).
- Module `screen`: "Exit full screen", a tab always there at the top centre of a screen in full screen (with its text on
  entry and on hover); the card comes back as it was, the stream goes on. The framed page no longer goes in full screen
  by itself (`allow` without `fullscreen`): the desk does it for it.
- Module `screen`: the stream is also cut after 30 s when nobody can see it (tab hidden, card out of the view or tiny at
  the far zoom), as for a folded card, and starts again by itself on return.
- Module `screen`: "View screen" becomes "Screen" on the first line of the PC card, at the right of its state (one line
  less): icon alone, word on hover and with the keyboard focus, always there on a phone; icon filled while the card of
  that screen is open, disabled and struck through when the PC is off. Module API: `place: 'state'`, `icon` and `active`
  of `desk.cardLink` / `desk.cardButton`, `desk.cardsChanged`. See [docs/modules.md](docs/modules.md#desk-side).
- Module `screen`: the screen of a PC no longer opens in a browser that runs on this same PC (the picture filmed itself in a
  loop): "Screen" disabled there, sentence instead of the stream in a card already open. The PC is recognised with the
  module `presence`; when it is not certain, nothing is blocked. Module API: `blocked` of `desk.cardLink` /
  `desk.cardButton`. See [modules/screen/README.md](modules/screen/README.md#never-on-itself).
- `run_task` and `follow_up` take `attachments`: files the Director uploaded on the desk (host paths under
  `~/.dispatch/uploads` only; any other path, `..` or a missing file is refused, nothing launched), copied to the
  worker's PC at launch with the desk's mechanism (now `dispatch/pushfiles.py`, shared with `web/files.py`), with
  their path on the PC in the worker's prompt. See [docs/attachments.md](docs/attachments.md#from-the-producer).

- Desk: read-only mode `?readonly=1` for tests, measures and screenshots on a real desk (no layout send, nothing
  written on the host, badge), and backups of the layout `layout.json.bak1`…`5` before a write (one per 10 min at
  most). See [docs/desk-layout.md](docs/desk-layout.md).
- `tools/app-launch/app-launch.ps1`: a worker opens an application on the logged-in user's screen (one-time
  interactive scheduled task, deleted after), only an `.exe`, or a shortcut without arguments to one, under a project
  folder of the PC's `projects.json`; no command, no arguments; paths resolved (`..`, links, junctions) before the
  check. Allowed by one permission rule on the PC instead of `schtasks`; Windows workers get the command in their
  preamble ([tools/app-launch/README.md](tools/app-launch/README.md)).
- Quota: adaptive reserve of the Producer on its 5 h window (setting `quota_reserve_mode`, default `fixed`: no change
  of behaviour). The consumption outside tasks is measured per span (15 min to 5 h, P90 over 14 days) from
  `quota-history.jsonl`; reserve = expected consumption until the reset + 2 pts, between 4 and 15 pts; only the
  part of a task spent before the reset counts. Shown by the `budget` tool in both modes; the 90 % / 95 % hard
  limit is unchanged ([docs/quota-budget.md](docs/quota-budget.md#adaptive-reserve)).

- Desk: mind maps on the desk (`web/static/mindmap-ui.js`): floor menu « + Nouvelle mind map », card `m:<id>`
  (moved, filed in boxes, closed and reopened from the floor menu; phone: « Ouvrir sur PC »), unfolded over a
  darkened desk and edited with the keyboard (Tab, Enter, F2, Delete, arrows, Space, Alt+arrows, undo / redo,
  copy / paste of a branch as an indented list), saved 500 ms after the last change with the 409 check, live
  re-read ([docs/mindmap-desk.md](docs/mindmap-desk.md)).
- Desk: unfolded mind maps get the mouse: drag and drop of ideas to another parent or place (target shown, refused
  on itself or under itself), multiple selection (Ctrl / Shift + click), « + » on hover, chevron with the count of
  hidden ideas, context menu (edit, new child / sibling, fold, Couleur, Copier en texte, delete; Shift+F10), one
  colour per main branch, layout and open / close animations (none with reduced motion), fewer details when zoomed
  out; model `topLevel`, `moveNodes`, `dropTarget` ([docs/mindmap-desk.md](docs/mindmap-desk.md)).
- Desk: the Producer's mind map proposals on the unfolded map: panel with each proposal's sentence, preview (added
  ideas dashed, deleted ones struck, old text of a rename struck, ghost link to a new parent), × to remove one change
  (an added idea takes its proposed children), « Tout accepter » as one undo step (ops that became impossible: toast),
  « Tout refuser », proposals arriving live ([docs/mindmap-proposals.md](docs/mindmap-proposals.md)).
- Upgrading: deploying the mind maps adds the MCP tool `mindmap` to the Producer: deploy `dispatch` too, update the
  settings (`settings.json`) and Reconnect the MCP server ([docs/mindmap.md](docs/mindmap.md#upgrading)).
- Producer: tool `mindmap` (list / read / new / propose / withdraw; every operation sent with `by: "producer"`, it only
  proposes on an existing map), server operation `withdraw` (the Producer takes back its own waiting proposals, 403
  for anything else), journal `mindmap_new` / `mindmap_propose` / `mindmap_withdraw`, `desk_show("mindmap", id)`
  ([docs/mindmap.md](docs/mindmap.md#producer-tool-mindmap)).
- Desk: server side of the mind maps: `~/.dispatch/web/mindmaps.json`, `/api/mindmaps` (summaries, whole map with
  `?id=`, `save` of the whole map with `mt` + 409, Producer proposals `propose` / `accept` / `refuse` kept apart from
  the map), `mindmaps_rev`, card key `m:`, desk kind `mindmap` ([docs/mindmap.md](docs/mindmap.md)).
- Desk: mind map page model `web/static/mindmap.js`: tree operations, automatic layout with
  fixed sides, indented list import / Markdown export, undo / redo, Producer proposals applied in one step with
  the ops that depend on a removed one ignored ([docs/mindmap.md](docs/mindmap-page.md)).
- Tasks: an injected message that carries the user's request says so to the worker (header `slip_wrap_user`):
  `follow_up(relay=true)` when the Producer passes on the user's answer or decision, and always for the user's
  messages from the desk; the Producer's own instructions keep the old header
  ([docs/tasks.md](docs/tasks.md#injecting-a-message-into-a-running-task)).
- Tasks: the worker's permission refusals (mode `auto` classifier, `dontAsk`, `deny` rules) appear in
  `task_result` (tool, target, reason given to the worker) and in the `tasks` row, so the Producer sees which action
  was refused ([docs/tasks.md](docs/tasks.md#tools-mcp-server-dispatch)).
- Desk: Ctrl+V of an image in the answer fields that go to the Producer ("To decide" answer, "To do" question and
  drop reason), with a thumbnail under the field, sent like the console's attachments; module dictation kinds can
  opt in with `pieces: true` ([attachments](docs/attachments.md)).
- Desk: Ctrl+V of an image in the message to the lead, the meeting composer and a new meeting's context: the desk
  copies it to the worker's PC (`ssh` + `scp -s`, `.dispatch/outputs/pj-<date>/`, purged like deliverables) and
  cites it by its path there; a meeting reads that folder through `--add-dir`.
- Tasks: one task at a time per Unity project (`"unity": true`, same machine and folder): a second `run_task` or
  `follow_up` is queued behind the running one and starts when it ends, instead of waiting for its Play mode and
  asking the Director ([docs/tasks.md](docs/tasks.md#one-task-at-a-time-per-unity-project)). Git projects unchanged.
- Desk with many windows: a window out of the view, folded or zoomed out below 19 % is no longer reread by its
  timer and is reread when it comes back (windows keep their real content at every zoom); the mini-map is redrawn at
  most 10 times per second; bench `tests/bench_fenetres.py` ([docs/desk-scale.md](docs/desk-scale.md)).

- Tasks: every task gets the sub-agents `collecte` (Haiku, read only), `execution` (Sonnet) and a read-only
  `Explore`, through `--agents`, and `CLAUDE_CODE_SUBAGENT_MODEL` (setting `subagent_model`, default `sonnet`); the
  delegation rule is shorter and names them, and a follow-up's reminder recalls it
  ([docs/subagents.md](docs/subagents.md)).
- Tasks: `maestro-events` injects one reminder to delegate or write progress notes after a compaction or
  `nudge_turns` turns without a sub-agent; `follow_up` advises a fresh start past `chain_follow_max` follow-ups or
  `chain_compact_max` compactions; the `tasks` row shows sub-agents, their models and compactions.
- One-year token on a worker PC (`claude setup-token`, variable `CLAUDE_CODE_OAUTH_TOKEN`): the daily check and the badge of the PC
  recognise it and follow the end date declared in the registry (`token_until`), with an alert 14 days before. A token without a
  date is said, without an alert; PCs with a classic login are followed as before. **Upgrading**: deploy `dispatch` and `web`
  together, restart `maestro-web`, reload the pages; no Reconnect. See [docs/worker-token.md](docs/worker-token.md).

### Changed

- "To decide": a free answer ("Other…", or words said out loud) no longer takes the card out: it shows "Answer sent, waiting" with the
  text until the item is closed or the task goes on; a choice can still be made. Counters, task lists and phone say the same.
  `decision` files again a question answered on the desk as long as nothing went to the lead.
  See [docs/registry-desk.md](docs/registry-desk.md#free-answer).
- Card « Machines »: the pane no longer shows the resources of the PC (CPU, memory, GPU, disk) nor the alerts already on its row; their
  details are on hover of the gauges and of the third line of the row. It keeps the name, the commands, the line of the quotas (share
  and reset, 5 h and week) and what waits for a click. The « Tasks » tab is open at first and at each change of PC, and no longer
  repeats the tasks shown as tiles. Cards of detached PCs unchanged. **Upgrading**: deploy `web`, restart `maestro-web`, reload the
  pages. See [docs/machines-card.md](docs/machines-card.md).
- Worker instructions: sub-agents are for voluminous collecting or a large independent piece of work; a batch that needs
  judgement stays with the lead, Opus as a sub-agent only for a large independent piece run in parallel; `collecte`
  before reading more than 5 large files. A change to what is seen that was not looked at on a capture is said in the
  first sentence of the report; "not verified" is kept for what could change the user's decision. **Upgrading**: deploy
  `dispatch`, make sure `~/dispatch/core.py` is reloaded (`touch` it, or Reconnect, when it did not change), then
  restart `maestro-web` and `maestro-events`. An instance that overrides `subagent_rule` or `unverified_rule` keeps its
  own text. See [docs/subagents.md](docs/subagents.md).
- Desk: on the quota dials, the margin left before the pace marker shows in a pale version of the color of each ring (5 h and
  week). Nothing changes once the marker is reached or passed. **Upgrading**: deploy `web`, restart `maestro-web`, reload the
  pages. See [docs/quota.md](docs/quota.md#dial-on-the-desk).
- Card « Machines »: a row only informs, nothing in it can be clicked on its own. A click chooses the machine, a drag changes the
  order, and dropping the row on the background of the desk detaches the machine there (dashed outline while dragging; nothing over
  another window, Escape cancels). Shut down, screen, « Detach » (now an icon, like « Put back ») and renaming are in the pane,
  which no longer repeats its row and lists the tasks in one column. Order with the keyboard: Alt + ↑ ↓ on the row. The card has the
  see-through frame of the cards of PCs. A click on the name of a machine no longer writes it in the message to the Producer,
  anywhere; Shift + click still renames it. **Upgrading**: deploy `dispatch` (texts) and `web` together, restart `maestro-web`,
  reload the pages. See [docs/machines-card.md](docs/machines-card.md).
- Module `speak`: a spoken answer no longer waits in a review window. A clear one (yes, no, one option) is sent after a spoken
  acknowledgement that Esc or a click cancels; any other is read back and confirmed out loud. The microphone only opens after a
  question marked by the Producer, `<!-- say? <id>: … -->`, about one open decision: no longer after the announcements of the
  desk, nor after a mere question mark. Deletion, publication, sending to others (new registry field `irreversible`, or the words
  of the question): a click only, refused by the server. The Producer sees that the answer was spoken and the words heard.
  A click on a decision already answered elsewhere is refused. **Upgrading**: deploy `dispatch web modules`, restart
  `maestro-web`, reload the pages, **then** add "Spoken sentence" of `prompts/producer.md` (section 5) to the `producer.md` of the
  instance: until then the microphone no longer opens. See [modules/speak/reply.md](modules/speak/reply.md).
- Desk: the PC cards and their tabs move from `app.js` to `web/static/pc-cards.js`, unchanged.
  **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Desk: the "To do" window moves from `app.js` to `web/static/win-todo.js`, unchanged.
  **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Desk: the "To decide" window moves from `app.js` to `web/static/win-decide.js`, unchanged.
  **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Desk: the boxes, the preview of a card and the menu of the map move from `app.js` to `web/static/win-boxes.js`, unchanged.
  **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Desk: the phone layout (panels, menu sheet) moves from `app.js` to `web/static/phone.js`, unchanged.
  **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Desk: the dictation (microphone, review pop-up, visualizer) moves from `app.js` to `web/static/dictation.js`, unchanged.
  **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Desk: the decision cards, answers and marks move from `app.js` to `web/static/decisions-chat.js`, unchanged.
  **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Desk: the message field (sending, attachments) moves from `app.js` to `web/static/composer.js`, unchanged.
  **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Desk: a kind of window is declared in one place (`WIN_KINDS`), as the modules already do: reopening, closing, titles, place
  on the phone. Nothing changes on screen nor in the saved layouts. **Upgrading**: deploy `web`, reload the desk.
  See [docs/desk-layout.md](docs/desk-layout.md#kinds-of-window).
- Changelog entries are now one file each in `changelog.d/`, assembled into this file at a release
  (`tools/changelog.py`); `maestro update` lists the pending ones too. See [changelog.d/README.md](changelog.d/README.md).
- Module `speak`, answer out loud: the microphone closes after 3 s without a voice instead of 4.5, counted from the end of the opening
  sound; still 1.5 s of silence after an answer. Clearer opening sound, a different one when it closes, larger sign with the
  seconds left, filled in red once a voice is heard. **Upgrading**: a `speak_reply_wait` written in `config.json` keeps its value
  (the example file had `4.5`): set it to `3` or remove it. Deploy `dispatch`, `web` and `modules` together, restart `maestro-web`,
  reload the pages. See [modules/speak/reply.md](modules/speak/reply.md#sounds-and-sign).
- Network cut between the host and a worker PC. Before any relaunch (`run_task`, `follow_up`, queue, desk, meeting), dispatch stops
  on the PC the old worker of a task whose link was lost and verifies it; not verified: refused, nothing starts, and the answer
  says why. No more two workers at once on the same work. The link is given up after 7 to 8 min of silence instead of 2: a cut of 5 min no
  longer fails a task whose worker is silent meanwhile; one that writes on a Windows PC is still lost, and a PC that loses power is
  reported later. A cut by the hard limit of the quota now keeps the result of its stop on the PC. **Upgrading**: deploy `dispatch`
  (texts included), restart `maestro-web` and `maestro-events`; no Reconnect. See
  [docs/tasks.md](docs/tasks.md#old-worker-stopped-before-a-relaunch).
- Answers to decision cards reach the Producer one at a time, in order, each once the turn before it is over, instead of being
  pasted together into the turn in progress. They are kept on the host: a restart of the desk, a session cleanup or a stopped
  Producer loses none. Chat messages still go at once. **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages. See
  [docs/answer-queue.md](docs/answer-queue.md).
- Engine: the launch of a task (`launch`) is split into checks, arguments, instruction and start; same refusals, files and commands
  (`tests/test_launch_table.py`). **Upgrading**: deploy `dispatch`, restart `maestro-web` and `maestro-events`.
- Engine: the quota rule (`quota_route`) is split into reading, decision, choice of the twin and texts; same decisions, same texts
  (`tests/test_quota_route_table.py`). **Upgrading**: deploy `dispatch`, restart `maestro-web` and `maestro-events`.
- Engine: the accounts, the quota queue, the choice of the machine and the survival mode move from `core.py` to its part
  `dispatch/quota_routing.py`, unchanged; a task queued or cut by the version before is started once by this one, and the
  reverse (`tests/test_queue_versions.py`). **Upgrading**: deploy `dispatch`, restart `maestro-web` and `maestro-events`.
- Engine: the messages injected into a running task and the delegation reminders move from `core.py` to its part
  `dispatch/slips.py`, unchanged; the task files keep their format, read by the version before and after
  (`tests/test_slips_versions.py`). **Upgrading**: deploy `dispatch`, restart `maestro-web` and `maestro-events`.
- Engine: the meetings, with `end_meeting` and `desk_view`, move from `core.py` to its part `dispatch/meeting_tools.py`,
  unchanged. **Upgrading**: deploy `dispatch`, restart `maestro-web` and `maestro-events`.
- Engine: the `ssh` start of a worker, written twice (task, turn of a meeting), is one function, `runner.launch_remote`; same
  commands and inputs, frozen by `tests/test_launch_remote.py`. **Upgrading**: deploy `dispatch`, restart `maestro-web` and
  `maestro-events`.
- Engine: the launch and the stop of a worker, and the reading of the state of a task, move from `core.py` to its parts
  `dispatch/runner.py` and `dispatch/task_state.py`, unchanged; tasks already running keep their launcher and are read the same
  way. **Upgrading**: deploy `dispatch`, restart `maestro-web` and `maestro-events`.
- Engine: the checks of a machine before a launch (reachable, project's folder, reservable memory) move from `core.py` to its
  part `dispatch/machine_state.py`, unchanged. **Upgrading**: deploy `dispatch`, restart `maestro-web` and `maestro-events`.
- Engine: the context, tokens and cost of a task and the warnings on the prompt cache move from `core.py` to its part
  `dispatch/token_usage.py`, unchanged. **Upgrading**: deploy `dispatch`, restart `maestro-web` and `maestro-events`.
- Engine: the reading of a task's output (final result, model) moves from `core.py` to its part
  `dispatch/stream_out.py`, unchanged. **Upgrading**: deploy `dispatch`, restart `maestro-web` and `maestro-events`.
- Engine: the paths, the registry `config.json` and the task files (`meta.json`) move from `core.py` to its part
  `dispatch/task_store.py`, unchanged. **Upgrading**: deploy `dispatch`, restart `maestro-web` and `maestro-events`.
- Desk: the rendering of the served page moves from `app.py` to `web/page.py`, the title of a task to
  `web/task_titles.py`, unchanged. **Upgrading**: deploy `web`, restart `maestro-web`.
- Engine: the reading of a worker's report (question, options, cut, blocked task) moves from `core.py` to its part
  `dispatch/reports.py`, unchanged. **Upgrading**: deploy `dispatch`, restart `maestro-web` and `maestro-events`.
- Engine: the Producer's tools on the web desk (windows, post-its, mind maps) move from `core.py` to its part
  `dispatch/desk_tools.py`, unchanged. **Upgrading**: deploy `dispatch`, restart `maestro-web` and `maestro-events`.
- Engine: the reading of a worker's permission refusals moves from `core.py` to its part `dispatch/denials.py`, unchanged.
  **Upgrading**: deploy `dispatch`, restart `maestro-web` and `maestro-events`.
- Desk: the reading of the Producer's conversation moves from `app.py` to `web/transcript.py`, the functions on its texts to
  `web/transcript_text.py`, unchanged.
  **Upgrading**: deploy `web`, restart `maestro-web`.
- Desk: the data of the PC cards moves from `app.py` to `web/machines_view.py`, the rows and the window of a task to
  `web/task_view.py`, the questions and messages to a task to `web/task_talk.py`, the registry, the memory, the journal and the
  clock to `web/registry_view.py`, the Producer's terminal to `web/producer_tmux.py`, the session cleanup to
  `web/session_reset.py`, unchanged. The routes of `app.py` are two tables, `ROUTES` and `RAW_ROUTES`: same paths, answers and
  checks. **Upgrading**: deploy `web`, restart `maestro-web`.
- Desk: the answers given, the steps ticked, the post-its, the mind maps and the boxes write and read their files through
  `web/store_file.py`: same files, same folders, same errors; an older version reads them. **Upgrading**: deploy `web`, restart
  `maestro-web`.
- Desk: the gauges of the PC cards (quota dials and chips, PC resources) move from `app.js` to `web/static/pc-gauges.js`,
  unchanged. **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Desk: the display of Markdown moves from `app.js` to `web/static/desk-md.js`, the reading of the questions (options,
  recommendation, answers chosen) to `web/static/decision-parse.js`, unchanged. **Upgrading**: deploy `web`, restart
  `maestro-web`, reload the pages.
- Desk: the common base of the page moves from `app.js` to `web/static/desk-dom.js`; the attachments, the sound player, the
  video thumbnails and the viewer to `web/static/desk-media.js`, unchanged. **Upgrading**: deploy `web`, restart
  `maestro-web`, reload the pages.
- Desk: the Journal window moves from `app.js` to `web/static/win-journal.js`, unchanged. **Upgrading**: deploy `web`,
  restart `maestro-web`, reload the pages.
- Desk: the Memory and History windows move from `app.js` to `web/static/win-memory.js`, unchanged. **Upgrading**: deploy
  `web`, restart `maestro-web`, reload the pages.
- Desk: the Update window and the galleries of images move from `app.js` to `web/static/win-update.js`, unchanged.
  **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Desk: the window icons, the microphone of the fields and their kinds move from `app.js` to `web/static/desk-ui.js`, unchanged.
  **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Desk: the post-its (windows and list) move from `app.js` to `web/static/win-postits.js`, unchanged.
  **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Desk: the free discussions (list and windows) move from `app.js` to `web/static/win-talk.js`, unchanged.
  **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Desk: the asides (« Ask… » on a selected text) move from `app.js` to `web/static/win-aside.js`, unchanged.
  **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Desk: the task window moves from `app.js` to `web/static/win-task.js`, unchanged.
  **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Desk: the meetings (rows, form, window) move from `app.js` to `web/static/win-meeting.js`, unchanged.
  **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Engine: `dispatch/core.py` can be made of several files, reloaded together without a Reconnect; first part
  `dispatch/remote_cmd.py`. `deploy.sh` copies `core.py` last, at the deployment and at the rollback, and refreshes its date when
  only a part changed. **Upgrading**: deploy `dispatch`, restart `maestro-web` and `maestro-events`. See
  [docs/architecture.md](docs/architecture.md#parts-of-corepy).
- Clean stop: on a restart, the desk waits up to 60 s for the launches in progress (follow-up of a task, meetings, discussions,
  messages) and refuses new ones with a message; `maestro-events` ends its step and writes its state before it quits. No more
  worker running without its record, notification sent twice, or text left in the Producer's input area.
  **Upgrading**: deploy `web`, `dispatch` and `units` together (system mode: the administrator installs `maestro-web.service`),
  then restart `maestro-web` and `maestro-events`. This first restart still stops the old way: do it when nothing is being
  launched. See [docs/deploy.md](docs/deploy.md#stop-of-the-services).
- Tests on GitHub run by themselves again: quick suite on every pushed branch and on pull requests of forks, full suite on
  `main`. `main` only takes a commit whose `quick` check is green on that exact commit, without a pull request. See
  [CONTRIBUTING.md](CONTRIBUTING.md#landing-on-main).
- Failure alerts (`ON_FAILURE`): `maestro-events`, `maestro-hygiene` and `maestro-dictee` have one too, and a service in a crash
  loop sends a single alert, when systemd gives up (`RestartMode=direct`, systemd 254 or later; ignored before).
  `maestro-events` now gives up after 10 starts in 15 minutes instead of restarting for ever. **Upgrading**: the alert unit
  must exist for the system manager and for the user manager; `./install.sh` or `daemon-reload` is enough, no restart. See
  [docs/install.md](docs/install.md#failure-alerts).
- `tools/plastic-checkin`: a check-in requires the fingerprint given by `-DryRun` (`-Fingerprint`) and is refused, with nothing
  sent, if the list or the content of a file has changed since (exit 8); outside a merge the files to send must be named
  (exit 3 without), so the work of another session is no longer carried along. The worker instruction describes the two
  steps. **Upgrading**: copy the tool on each worker PC and deploy `dispatch` together; a call of the former form is
  refused. See [tools/plastic-checkin/README.md](tools/plastic-checkin/README.md).
- Unity projects: the instruction given to the workers follows the tool: the probe is run with `-Act neutral`, the worker lets
  it close the blocking windows without asking and names each one in its report; a `QUESTION:` only for a window that does not
  close. Copy `tools/unity-ensure` on the PCs first ([docs/tasks.md](docs/tasks.md#unity-projects)).
- `tools/unity-ensure`: blocking windows of the Unity editor are closed by default (`-DialogAct neutral`: neutral button,
  else the title-bar X, else Escape; rules in the new `dialog-rules.json`; a button that writes a versioned file is never
  clicked), final exit 8 instead of 0 with `dialogsClosed[]` to report; `unity-dialog.ps1 -Act neutral` does it on
  demand (read-only by default); windows without Win32 controls are read with Windows OCR; an editor in Play mode counts
  as ready. See [tools/unity-ensure/README.md](tools/unity-ensure/README.md).
- Producer prompt: an unclear or badly dictated answer to a request for approval is not a yes; before a push or a merge
  to `main` with several candidate branches or machines, the Producer confirms which one; a visual fix of the desk is
  closed only after the user's confirmation on their screen (a "To do" item is created when it goes live). Effective
  once the prompt is regenerated; an instance that replaces these sections must carry the rules itself.
- Desk: a single rule for the automatic card box: a card goes into the box only when 4 cards placed on their own and
  not taken in hand are already on the desk. The "user away 20 min" rule (box without wave, "While you were away"
  banner) and the "3 arrivals in 2 min" burst rule are removed; a new decision always opens the "To decide" window
  ([docs/desk-tools.md](docs/desk-tools.md)).
- Worker preamble: whatever was not actually tested (browser, rendering, execution) is marked « not verified » in
  the report, never presented as done (slot `unverified_rule`, `prompts/worker/{en,fr}.md`).
- Mind map: a click on the empty background (inside the window screen or outside the window) no longer folds the
  open map; it only validates an edit in progress. Fold with « Replier », ×, or Escape. Dragging still pans.

- Mind map: the unfolded map is a desk window (direction « A · Fenêtre »): chassis, inset screen, title bar with the
  map's title, « Mind map · n idées », « Replier » and ×; ideas are cards, the root a key, a main branch shows its
  tone as a LED, and the branch palette uses desk colours only (slate, sand, sage, greys). No settings to change
  ([docs/mindmap-desk.md](docs/mindmap-desk.md#unfolded-map)).

- Desk: unfolded mind maps are balanced: each side's main branches are centred on the root, above and below it, in
  their order (a change on one side never moves the root nor the other side). Design pass to match the desk: ink
  root, slate selection and accents, branch palette without orange, violet nor teal, warm veil in the light theme,
  context menu like the floor menu ([docs/mindmap-page.md](docs/mindmap-page.md#layout),
  [docs/mindmap-desk.md](docs/mindmap-desk.md)).

- Texts pasted into the Producer's session that only it reads are English whatever `lang` (fewer tokens): the
  session cleanup instruction (the handoff note `handoff.md` is now asked in English), the `[event]` messages of
  `maestro-events` and the meeting conclusion; the markers keep the language of `lang`
  ([docs/i18n.md](docs/i18n.md#producer-language)).
- Desk, PC card: History, the meetings and the « + Réunion » button now share one line: two exclusive tabs,
  « Tâches » (the machine's tasks; meetings left out) and « Réunions » (concluded meetings, archived ones folded
  under « Archivées »), none open by default ([architecture](docs/architecture.md#flow)).

### Fixed

- Desk: the first message or answer to a Producer that has just been started again is seen to arrive at once. It was looked for only
  in the conversation of before: 15 s of waiting, then a delivery reported as failed. **Upgrading**: deploy `web`, restart
  `maestro-web`. See [docs/answer-queue.md](docs/answer-queue.md#neither-lost-nor-sent-twice).
- Desk: a request that fails for a reason nothing foresees gets an answer (500, details in the journal) instead of a cut connection; a
  body that is not a JSON object is refused (400); a disk error no longer reads "notifications unavailable" everywhere.
  **Upgrading**: deploy `web`, restart `maestro-web`. See [docs/architecture.md](docs/architecture.md#errors-of-the-desk).
- Desk: images only cited by the Producer (`FILE:` lines) no longer open a gallery window by themselves when there are two or more:
  they stay thumbnails, opened by a click. `OPEN:` still opens the file it names, and only that one; a cited `.md` still opens once.
  A gallery already on the desk stays until it is closed. **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
  See [docs/desk-tools.md](docs/desk-tools.md#showing-a-file).
- Desk: the clock at the top no longer keeps a wrong width for up to a minute after some loads.
  **Upgrading**: deploy `web`, restart `maestro-web`, reload the pages.
- Desk: a large file asked while it is still being copied from its PC is no longer saved as a small wrong file under the right name.
  Its window and the viewer show the progress of the copy ("Copying from … 42 %") and offer "Download" only once the file is there; a
  text, a PDF or a picture then opens by itself. **Upgrading**: deploy `dispatch` (texts) and `web` together, restart
  `maestro-web`, reload the pages. See [docs/architecture.md](docs/architecture.md#flow).
- "To decide", on the PC and on the phone: the question asked first is on top. The questions of the tasks came before the registry
  items, the latest first. Chantiers stay above the decisions alone. **Upgrading**: deploy `dispatch` and `web` together, restart
  `maestro-web` and `maestro-events`, reload the pages. See [docs/registry-desk.md](docs/registry-desk.md#order).
- Hard limit of the quota: a running task cut while `maestro-events` stops or is killed is no longer lost without a word: its
  resumption is announced with the cut, queued before the slow stop on the PC, and created at the next start if it is missing, once,
  with its unread messages. The service no longer begins another cut when it is told to stop. **Upgrading**: deploy `dispatch`,
  restart `maestro-events`. See [docs/quota.md](docs/quota.md#alerts-and-hard-limit).
- Quota: a task is no longer rerouted to a twin project whose account is frozen in the registry; it waits in the queue.
- Desk: one damaged line (bytes that are not UTF-8) in the Producer's conversation no longer blocks its display and the sending of
  messages, even after a restart; it is skipped and reported in the journal. Same fix for the quota read in the output of a task.
  Damaged `postits.json`, `mindmaps.json` or `boxes.json`: the file is always set aside (`<name>.illisible-<date>`) and reported
  before anything is written, and no longer stops the whole desk. **Upgrading**: deploy `web` and `dispatch` together (texts),
  restart `maestro-web`. See [docs/architecture.md](docs/architecture.md#damaged-files-of-the-desk).
- Desk, new installation: the very first message to the Producer arrived but was shown as not taken. **Upgrading**: deploy `web`,
  restart `maestro-web`.
- `install.sh` says at the end whether the Producer runs, instead of taking a start for a success. The start check never holds back a
  Producer when the check itself breaks. **Upgrading**: deploy `dispatch` before `units`.
- Finishing touches of the installation: the texts of the desk and of the Producer say "the host" instead of "the homelab";
  `maestro doctor` shows only the settings that are not at their default and warns when the user services run without isolation;
  `./install.sh --uninstall` lists all it keeps; the token of the free discussions is explained in
  [docs/install.md](docs/install.md#free-discussions). **Upgrading**: deploy `web` and `dispatch` together, restart `maestro-web` and
  `maestro-events`, reload the pages.
- `install.sh --voice` and `--speak` installed the service but left its module off: no microphone, no voice. They now switch the module on
  and restart a desk that was running; without the option, `config.json` is not touched. New command `maestro module <id> on|off`;
  `maestro doctor` warns about a service whose module is off.
- Installation by the README alone on a new Debian: the Quick start gives every command (packages, Claude Code, services kept after a
  logout, SSH key, Windows script), `install.sh` lists all the missing packages at once, finds a Claude Code installed a minute before in
  the same terminal, and ends with what is left to do (`PATH`, `enable-linger`).
- A Producer that does not run is seen: `maestro doctor` ends with `FAIL` (it said `ok`), with the last screen and the commands to start
  it again, and the head of the desk says "stopped, see on the host". `install.sh` and `maestro update` no longer stop on a service that
  gave up: the other services get the new code. **Upgrading**: deploy `web` and `dispatch` (texts), restart `maestro-web`, reload the pages.
- First start of the Producer: on a new installation it stopped for good with "No conversation found to continue", and before the login
  it waited on a screen that nobody sees while the desk showed it online. It now starts a first conversation by itself, only when there
  is none to continue, and is not started before the login and the trust of `~/maestro`: `maestro status` and the end of `install.sh`
  say what is missing and the command to start it. `install.sh` declares the `dispatch` server before the first start. **Upgrading**:
  deploy `dispatch` before `units` (or `./install.sh`, which does both); the running Producer is not touched, the change applies at its
  next restart. See [docs/install.md](docs/install.md#first-start-of-the-producer).
- Unread injected messages: a relaunch cut just after it left (process killed, end of the launch not known) is no longer sent a
  second time. See [docs/tasks.md](docs/tasks.md#injecting-a-message-into-a-running-task). A task id already taken in the same
  second is drawn again instead of making the launch fail. **Upgrading**: deploy `dispatch`, restart `maestro-web` and `maestro-events`.
- Session cleanup: on a busy machine, the handoff note could be seen as out of date for one round. **Upgrading**: restart `maestro-web`.
- Questions: a recommendation written in English in a sentence ("Recommendation: B", "My recommendation is B", "I recommend B")
  marks its option, like the French ones; only "(recommended)" did. **Upgrading**: deploy `dispatch` and `web` together, restart
  `maestro-web` and `maestro-events`, reload the pages.
- Title of a task without a "# title" line: a heading of its text ("## …") is no longer taken as the title, and "The Director asks:
  « … »" gives the quote without its marks. **Upgrading**: restart `maestro-web`.
- Description of the tool `desk_show`: `mindmap` is listed. **Upgrading**: Reconnect the `dispatch` MCP server.
- `maestro update` resumes an update that was cut before its end instead of answering "already up to date": installation, restart of
  the services and CHANGELOG lines since the version before it. See [docs/install.md](docs/install.md#24-updating).
- `deploy.sh`: run again after a copy that was cut, it refreshes the date of `core.py` when one of its parts is newer, so the new
  part is loaded, even with nothing left to copy. The list of hot-reloaded files names `decision_card.py`.
- Clock of the desk: a promise whose time window is open now (`hours 0-6`, at 3 am) stays at the left edge of the thread. It
  disappeared during its window. Display only. **Upgrading**: deploy `web`, reload the pages.
- Module `speak`, microphone after a question: a noise taken for a voice leaves no message nor sound, and a window narrowed to the
  phone layout closes the microphone and no longer stretches the banner. **Upgrading**: deploy `web` and `modules`, reload the pages.
- `maestro update` and `install.sh`: a change in a part of `dispatch/core.py` is loaded by the running MCP server. `core.py` is
  copied last, and its date is refreshed when one of its parts is newer, also after an installation that was cut; nothing changed
  = no reload. **Upgrading**: nothing to do by hand, the update that brings this already does it. See
  [docs/deploy.md](docs/deploy.md#parts-of-corepy).
- Desk: windows opened on their own and not touched still count towards the automatic box after a reload. Each reload used to start
  the count again and leave 4 more windows open. **Upgrading**: deploy `web`, reload the pages.
- Module `presence`: a PC that joins a VPN going out through the other place no longer counts at once as a move of the user. A move
  between the two known places is believed after 15 min (`presence_move_minutes`, `0` = as before); a VPN used for longer still
  counts. Opening or reloading a page is no longer taken for a use of it. **Upgrading**: deploy `dispatch` (setting), `web` and
  `modules` together, restart `maestro-web`, reload the pages. See
  [modules/presence/README.md](modules/presence/README.md#move-from-one-place-to-the-other).
- Memory of `maestro-web`: the journal, the conversation and the quota readings no longer load whole files, and the unit limits the
  malloc arenas (`MALLOC_ARENA_MAX=2`). On made-up data, 219–259 MB become 94 MB. **Upgrading**: deploy `web`, install the
  new unit (`daemon-reload`), restart `maestro-web`.
- `events.py --check` run from a terminal reads the address of the desk in the setting of the `maestro-events` service, instead of
  saying "desk unreachable"; without any address it says "desk address not configured". **Upgrading**: deploy `dispatch` and
  `modules` together, restart `maestro-events` and `maestro-web`. See [docs/events.md](docs/events.md#service).
- Workers resuming after a cut identify their leftover processes by name and PID, and are told never to print full command lines: such
  a list could copy a token into a journal. **Upgrading**: deploy `dispatch` (prompts); an instance that replaces `recovery_rule`
  changes its own text.
- Decision card: "Retry" copies again at once instead of repeating for a minute the failure kept by the host; "Loading…" during the
  first copy of a video; the name and the button of an HTML board no longer cover the top of its page.
- Module `speak`: the outline of the header buttons ("Pending", "To do", "n to decide", menu) stays inside their edge: it no longer
  touches "n running", and the phone banner no longer covers it, upright or on its side. **Upgrading**: deploy `modules`.
- A question whose options are written "B : …" then "A : …" shows its real buttons, with their letters, instead of Yes / No.
- Desk, "To decide": the list shows the title of the item (`label`) even when its task is old (it showed the project); a
  letter repeated at the start of an option's label is removed (the button already carries it); pictures of the options and of the
  visuals are shown whole, never cropped; "recommended" no longer covers the picture; `(recommended)` in English is read.
- `tools/plastic-checkin`: after a check-in, `changeset` was the changeset loaded before it; it is now the one created (`null`
  and `changesetError` if `cm` does not give it), the other is `loadedChangeset`. Private files, never added to Plastic, were not
  mentioned: they are listed in `private` (`privateRequested` when asked for), still never sent. **Upgrading**: copy the script
  again on the PCs. See [tools/plastic-checkin/README.md](tools/plastic-checkin/README.md).
- Module `run`: the "Run on <machine>" button was empty on the first block and missing on the others, so no command could be
  run from the desk. **Upgrading**: restart `maestro-web`, then reload the page. See [docs/run.md](docs/run.md).
- `task_result`: the reason of a refused command is readable. Claude Code copies the whole command in it, so a long command hid
  the end; it is now replaced by its length and, if so, "contains a deletion". See [docs/tasks.md](docs/tasks.md).
- Tasks: the instructions ask for scripts created with the Write tool and run with a short command, deletions made alone, and no
  second try of a refused command in another form ([docs/tasks.md](docs/tasks.md#hygiene)).
- `open_meeting` tells the Producer when the context cites a file of a `.dispatch` folder (report, deliverable): the session of the
  meeting cannot read it, and nobody was told. See [docs/tasks.md](docs/tasks.md).
- "To do" window: a step was cut at 600 characters without a word, sometimes in the middle of a command to copy. The limit is
  now 4000; beyond it, or past 30 steps, a notice says what is not shown, and the Producer is told as soon as it writes the item.
  **Upgrading**: restart `maestro-web` and `maestro-events`; steps already ticked are kept, except on an item whose step was cut.
  See [docs/registry-desk.md](docs/registry-desk.md).
- Tasks: the instruction about scratch files no longer contradicts itself: those of the task's `tmp` folder are left to the purge,
  only those created elsewhere are deleted, one by one, by their full literal path; a refused deletion is left as is and
  reported ([docs/tasks.md](docs/tasks.md#hygiene)).
- `tools/unity-ensure`: amounts of memory no longer depend on the language of Windows (`-MinFreeGB 0,58` was read as 58); the
  import workers of an editor are no longer taken for editors (`-Close` could end with 4 after closing it).
- `tools/unity-ensure`: `unity-ensure -StatusOnly` no longer closes windows nor waits: one read-only look (0 ready, 3 blocked by a
  dialog, 5 open but not ready, 6 not open). The probe only looks at and closes the windows of the editor of `-Project`, never
  those of another project, and reports everything it closed; `unity-dialog -Act neutral` without `-Project` is refused
  (exit 2). **Upgrading**: copy the tool again on each worker PC, its files together.
- Module `screen`, clipboard between two PCs: every try failed (503), because the helper of the PC never received the requests
  of the desk behind the pipes of the SSH server of Windows. It also ends by itself when the desk is gone, instead of
  piling up. Each failure is in the journal of the desk, with the PC and the reason, never the text. **Upgrading**: run
  `desk-clip.ps1` again on each PC displayed; restart `maestro-web`. See [modules/screen/clip.md](modules/screen/clip.md#when-it-fails).
- A message in which the user types the `external-text` tag is shown as typed (the tag disappeared from the desk). The tags of the
  engine stay hidden on the desk and present in what the Producer receives; a typed one is always defused there. See
  [docs/guards.md](docs/guards.md#frames).
- An answer sent by button that fails no longer says that its text is back in the input box, or kept in the review on a phone:
  the card is what comes back. Same for "To do" and for the suggested reply on a phone.
- Phone: an answered decision leaves the "Pending" list at once, as on the PC (it stayed there, greyed, until the Producer
  closed it); it comes back with the typed text and a message if the send fails. The desk also reads its state as soon as
  it returns to the foreground.
- "To decide": a decision asked again under the same id with only a description or the recommended option changed, or
  answered twice while its answered mark was late or lost, stayed greyed until a reload. A double click no longer reaches
  the next decision, and a decision rewritten while its answer leaves is no longer taken as answered.
- `tools/unity-ensure`: `-Close` no longer refuses because of the session that calls it. That session is ignored only
  when it is proven (session id, parent process and its record agree); every other recent session is now checked, not
  only the latest one, sub-agents included, and the refusal says who is there and what to do. New file to install:
  `session-guard.ps1`.
- Tasks: the waiting times of the launch script (`NOISE_WAIT`, `PENDING_WAIT`…) come from `dispatch/core.py` only; the
  four launches left at least `NOISE_WAIT` out and the script used its own values.
- Session cleanup: a restart of the desk in the middle no longer leaves `/clear` typed and not sent (which also kept
  `maestro-events` from writing). The desk finishes the keys in progress before it stops; at startup it finishes or
  cancels an interrupted cleanup, `/clear` never being sent twice. `deploy.sh --restart` waits for a cleanup in
  progress, 150 s at most, then refuses (exit 1). A cleanup no longer erases or sends a text typed in the Producer's
  terminal, and asks for a new note if the Producer received anything after writing it. See
  [docs/session-cleanup.md](docs/session-cleanup.md).
- A `/command` typed in the Producer's terminal in true colour was read as an empty input area by `maestro-events`.
- `tools/plastic-checkin/plastic-checkin.ps1` announced 0 pending changes when there were some (it expected one path per
  line, `cm` 10 prints a table): it now reads `cm status --machinereadable`, and an output it does not understand is an
  error (exit 6), never "nothing to check in". Items deleted or moved on disk only (`notSent`) and items outside the
  folder (`outside`) are reported. Copy the script again on each PC.
- `tools/safe-rm` and `tools/app-launch`: every path was refused on Linux (parent of a first-level folder read as empty);
  nothing changes on Windows.
- Tasks: a queued task cancelled while it was starting no longer starts; two resumes of the same session at the same
  moment (desk, Producer, `maestro-events`) launch one worker, the second message being injected into it; a second
  follow-up queued on the same session waits for the first one to end instead of failing. **Upgrading**: restart
  `maestro-events` and `maestro-web` together, the protection needs both
  ([docs/tasks.md](docs/tasks.md#simultaneous-launches-and-cancellations)).
- Quota: an old reading of a task still writing no longer hides a more recent, higher one, nor the current window behind
  the finished one: an almost full account was seen as green and tasks started on it. Thresholds unchanged.
  **Upgrading**: restart `maestro-events` and `maestro-web` ([docs/quota.md](docs/quota.md#data)).
- Tasks: when `ssh` or `claude` stops without a result (short network cut, crash) while its launcher lives, the task
  fails at once instead of staying `running`; after a cut connection, the cause (PC unreachable) is shown, the Producer
  is woken again when the PC is back, unless the session was already resumed, and the resume first asks the worker to
  stop what it left on the PC. **Upgrading**: restart `maestro-events` and `maestro-web`; running tasks keep the old
  behaviour ([docs/tasks.md](docs/tasks.md#connection-lost)).
- Desk: a task failed because its PC stopped answering says so in plain words (task and report windows, history, chat
  card) before the raw `ssh` error; a follow-up waiting for the end of the task that uses its session shows « ATTEND UNE
  TÂCHE » / "WAITING FOR A TASK" and that task's title instead of a wait for quota. In the history and on the chat card,
  these reasons (and a wait for quota, in the history) have lines of their own and are no longer cut. **Upgrading**: restart `maestro-web`
  ([docs/tasks.md](docs/tasks.md#unreachable-machine), [docs/quota.md](docs/quota.md#queue)).
- Tasks: a task whose launcher died on the host (reboot, service restarted) no longer stays `running` for ever: it
  fails about a minute later, with the cause, and the Producer is woken. The launcher is recognized by its start time,
  not only its process number. Relaunches of unread injected messages run in their own unit, and `maestro-events` is no
  longer held (up to 180 s) by the output of a task it starts. **Upgrading**: tasks already stuck become `failed`, and
  their unread injected messages are relaunched ([docs/tasks.md](docs/tasks.md#lost-launcher)).
- Desk: the copies of the host's documents taken out of a box (`u/h:…`, at the root or two folders deep) are cleaned
  like the others; one of them no longer stops the whole cleanup. **Upgrading**: at the first start, the desk sets
  every existing copy aside before deleting anything, and deletes nothing if that is incomplete
  ([docs/architecture.md](docs/architecture.md#box-copies-set-aside)).
- Desk: the Producer's documents in a subfolder of `~/.dispatch/files` (notes, images of a decision) are no longer
  deleted after 7 days or by the 3 GB quota: only the copies of the tasks' files (`<task_id>/`) are purged. A
  subfolder or a refused deletion no longer stops the purge nor the opening of a file
  ([docs/architecture.md](docs/architecture.md)).
- `tools/mesure_couts.py` works on a desk in `token` mode (it answered 401): the secret is read like the engine does
  and sent as a header only, never printed or written.
- Tests: no `git` is run any more on the clone under test (it raised Windows notifications when run from WSL).
- Tasks: a session that wrote an event after its final result (`commands_changed` after a plugin install, or any other
  that is not a new turn) stayed "running" for ever and blocked the queue; it now ends after the grace period, 30 s at
  most if such events never stop. New turns, background tasks and unread injected messages still hold the end
  ([docs/tasks.md](docs/tasks.md#life-of-a-task)).
- Desk: holes and flicker with many windows in view, mostly after a zoom out: the plane is drawn again at the scale
  shown instead of keeping the drawing of the closest zoom, which filled the graphics memory; the conversation and the
  card boxes are updated in place. `?rendu=a|b|c` in the address compares drawing modes
  ([docs/desk-scale.md](docs/desk-scale.md#drawing-load)).
- Claude 5.6 models (Claude Code 2.1.354): the context gauge of a running task has its maximum again (1M for every 5.x
  model, the name no longer carries `[1m]`); the cost guard and the cache warning of `follow_up` see a change of exact
  version (a 5.5 session resumed with the alias `opus`, asked, inherited or project default, runs on 5.6 and rewrites
  its whole context). See [docs/tasks.md](docs/tasks.md#model-change-and-prompt-cache).
- Desk, Producer's card: the model follows `/model` at once, ignores API errors and sub-agents, and is hidden after a
  restart until the first reply instead of showing the previous one.
- Desk, mind map: the × of the unfolded map's title bar only leaves the map (like « Replier »); it no longer closes
  its card on the desk.
- Reports: a `FILE:` line with a path relative to the project's folder is completed by dispatch when the file exists
  on the PC (absolute path in `task_result`, file served by the desk); every `FILE:` line the desk cannot serve
  (relative path not found, variable, `..`, wrong system, missing, folder, too large, beyond 20) is reported to the
  Producer above the report with its reason ([docs/tasks.md](docs/tasks.md#delivered-files)).

- Tests: `tests/run.sh` and `tests/isolated.sh` no longer fail every Chromium test (« Chromium fermé ») when `TMPDIR`
  is a long path: Chromium's socket did not fit in the 107 bytes of a Unix socket path. A `TMPDIR` longer than 32
  characters is replaced by `/tmp`, with a warning (`tests_scratch` in `tests/isolation.sh`).

- Desk: windows no longer flicker when they update or when zooming out. Every periodic render (task, meeting,
  discussion, discussions list, History, Memory, Journal, PC cards, tooltip, "To decide", clock thread) updates the
  window in place (`web/static/morph.js`, `domPatch`): elements, thumbnails, scroll and focus kept, only what changed is
  written. Windows back in sight after a zoom out are reread once the view stops, one at a time.
- Desk: mind map node texts no longer wrap out of their box: widths measured fractional + 1 px, main branches
  measured in their bold font (`layoutTree` gives `depth` to `measure`) ([docs/mindmap-desk.md](docs/mindmap-desk.md)).
- Mind map page model: `reorder` down among plain siblings moved the node two steps instead of one.
- Desk: an obsolete project is no longer offered when opening a meeting, adding a project to it or in the PC card's
  "At rest" drawer; the refusal names the replacement project when the reason does, and a desk error (meeting not
  opened, project not added) now shows above the form and inside it, instead of under the form's backdrop
  ([docs/tasks.md](docs/tasks.md#obsolete-projects)).
- Dictation: the « À vérifier » list no longer flags words with an elision or a hyphen (« J'ai », « Peux-tu »,
  « n'est »): the source `inconnu` cuts the elision and splits on hyphens before the word lists, and suggests on the
  remaining part only ([voice module](modules/voice/README.md)).
- Desk: the chat card of a `run_task` / `follow_up` that started nothing (cost guard, validation error, frozen
  account) shows « REFUSED » with the reason instead of staying « running » with an empty « Follow-up · »; a task
  accepted into the quota or Unity queue gets its id ([tasks](docs/tasks.md#injecting-a-message-into-a-running-task)).
- Tests: `tests/run.sh` warns when the instance overlay is missing (`MAESTRO_TEST_INSTANCE`) and prints how many
  Producer-prompt tests were skipped, instead of a bare `OK`.
- Dispatch: a setting added to `settings.py` no longer raises `KeyError` in the Producer's tools after a
  deploy: `settings.py`, `prompts.py` and `i18n.py` are reloaded when their file changes, like `core.py`, without
  a Reconnect; with an old settings module, the sub-agent model still comes from the registry
  ([docs/pitfalls.md](docs/pitfalls.md)).
- Desk: far out (zoom below 19 %) the dotted floor is hidden: its dots, scaled under the pixel,
  made the background glitch while panning.
- Desk bench `tests/bench_fenetres.py` runs again (`%` of its page script escaped); options `--phases` (with
  `zoom_nolod`) and `--repeat`, frames after a change of level of detail; `test_placement` waits for the placed
  window instead of a fixed pause.
- Desk: when zoomed far out, the screen-reader-only labels ("Message to the Producer", "The Producer is listening"
  and the others of class `.sr`) no longer show up at the far left of the plane; they are now clipped in place.
- Tasks: a finished report is no longer marked "interrupted, announces a follow-up" for "will check", "encore en
  cours" or "une fois les tests terminés"; only a first-person promise in the last paragraph counts
  ([docs/tasks.md](docs/tasks.md#life-of-a-task)).
- Tasks: `PublishPlugin` is denied to worker tasks (it waited for a human "yes" and blocked the task).
- Producer hook `bash-guard.sh`: also refuses `wait-any.sh` under `timeout` (killed, exit 124, wake-up lost),
  `nohup` or `setsid`, and no longer reacts to wait-any quoted in a string or printed by `echo` / `printf` (the
  argument of a shell's `-c` still counts; `timeout 5 ls && wait-any.sh` is allowed).
- Producer hook `bash-guard.sh`: refusing `wait-any.sh &` now says the whole command was cancelled, including what
  came before it.

### Added

- `tools/safe-rm/safe-rm.ps1`: deletion on a worker PC only inside `.dispatch\outputs`, the user temp folder and task worktrees, never in or above a Plastic workspace or Unity project; paths resolved (`..`, links, junctions) before the check, one refused path = nothing deleted, links never followed. Allowed by one permission rule on the PC instead of `rm` ([tools/safe-rm/README.md](tools/safe-rm/README.md)).
- Dictation: « À vérifier » list at the top of the « Dictée » tab (`backfill.py --suspects`, each night): pending
  candidates, retouches the learning refused, unknown words (with a host word list); Correct adds the entry
  (`POST /api/m/voice/dictee/add`), Ignore writes a refusal (`/ignore`). Vocabulary of the instance
  (`dictee-vocabulaire.txt`): terms taken as backfill targets even when the Producer does not repeat them
  ([modules/voice/README.md](modules/voice/README.md#learnt-corrections)).
- Desk, task window: "Usage" gauges, with context against the follow-up thresholds, tokens of the main session and
  of the sub-agents by kind, and the API-equivalent cost split between main and sub-agents. Figures are exact once the
  task has its `result` line and marked « ≈ » while it runs (`core.task_usage`, field `usage` of `/api/task/<id>`,
  [docs/tasks.md](docs/tasks.md#usage-gauges)).
- Dictation: the direct send carries the text heard (`{said}`) like a reviewed dictation, and every dictated message
  is kept in a private journal (`dictee-retouches.jsonl`, 2 MB at most, `MAESTRO_DICTEE_JOURNAL`), replayable with
  `voice/backfill.py --journal`; the meeting window learns the Director's retouches too
  (`POST /api/m/voice/dictee/learn`) ([modules/voice/README.md](modules/voice/README.md#learnt-corrections)).
- Dictation: nightly learning from the Producer's sessions (`voice/backfill.py --new`, unit `maestro-dictee.timer`, module
  `voice`, 04:30): only the session files changed since the last run, every corrected name counted once per dictation
  across nights. The backfill skips variants already in the list, groups variants on their core, reads
  `~/.claude/projects` recursively by default (`MAESTRO_DICTEE_SESSIONS`), and takes dotted names (`CLAUDE.md`) and
  terms with one capitalised word (`coût API`) as targets ([modules/voice/README.md](modules/voice/README.md#learnt-corrections)).
- Dictation learning: variants of one mishearing count together (heard text reduced to its core, `le cloud MD` and
  `de Cloud MD` → `cloud MD`); `corrections.py --merge-candidates` regroups the pending candidates once; a meant text
  with an ordinary word (`coût API`) needs 3 dictations instead of 2; the Director's retouches learn the whole name
  (`Cloud Code` → `Claude Code`, `cloud MD` → `CLAUDE.md`) instead of a refused common word
  ([modules/voice/README.md](modules/voice/README.md#learnt-corrections)). Neutral names replace private examples in the docs and tests.
- Tests: a test server that answers 401/403 (module test run without `tests/isolated.sh`, real `web_auth`) now fails at once with
  « isolation absente : lance via tests/isolated.sh » instead of retrying and ending on `app.py ne répond pas` (`tests/wait_desk.py`).
- Worker hygiene rule 7: temporary files go only in `outputs/<task_id>/tmp/` (purged after 14 days), never at a
  workspace, repository or system temp root; a refused deletion is not worked around ([docs/tasks.md](docs/tasks.md#hygiene)).
- Quota budget calculator (`dispatch/quota_budget.py`, [docs/quota-budget.md](docs/quota-budget.md)): what each
  account can still spend in points of its 5 h window, combining both windows (5 h windows left before the weekly
  reset, weekly/5 h ratio learnt from `quota-history.jsonl`, default `quota_week_ratio` 0.11), committed load of
  running tasks, velocity and projections; cost of a task by model, effort and project learnt from finished tasks
  (P80 of `total_cost_usd`, converted to 5 h points by regression on the history; cache `quota-learn.json`).
- Tool `extra(name="budget")`: budget per account, limiting factor, and whether a given task fits (Sonnet
  alternative).
- Setting `quota_mode` (`levels` by default, `budget`): in `budget` mode the task's estimated cost must fit in its
  account's budget instead of the levels; queued tasks start when their cost fits. Settings `quota_week_ratio`,
  `quota_producer_reserve`; per account `week_ratio`, `plan_since`; `quota_task_points`.
- Events: Web Push when, at the current velocity, a window of the Producer's account would cross its limit
  (replaces its level alerts in `budget` mode).
- Obsolete projects: registry field `obsolete` (`register_project(obsolete="replaced by …")`, or notes starting with
  `OBSOLÈTE` / `OBSOLETE`): every task, follow-up, queued start and meeting on the project is refused, and it is never
  a quota twin. The project's notes now reach the worker at the start of each new task; optional field `repo` makes
  the worker check its push remote before any `git push` ([tasks](docs/tasks.md#obsolete-projects)).
- `deploy.sh`: files of a previous installation (unknown to the clone, older than the repository) are "legacy", not
  "OFF MAIN": replaced without `--ecraser` and listed apart; `--ecarter` moves the unused ones into the backup. A
  file the clone does not know at all is reported "NOT RECOGNISED" with its last recorded deployment. Reference
  branch = the remote's default branch or `DEPLOY_BRANCH`, not only `main` ([deploy](docs/deploy.md#origin-of-an-installed-file)).

- Dictation: the Director's retouches of a dictated message before sending (review pop-up, console) feed the learnt
  corrections (same threshold and rules as `--propose`); undoing a correction of the list counts it as wrong
  (`faux`). « Dictée » tab: `vu` shows the real uses, « auto » badge on entries added automatically
  ([voice module](modules/voice/README.md#learnt-corrections)).
- Dictation: backfill of the corrections list from the Producer's past sessions, `voice/backfill.py --sessions
  <folder> [--dry-run]`: mangled names the Producer wrote correctly in its reply, seen in two distinct dictations, go
  through the same rules as `--propose` ([voice module](modules/voice/README.md#learnt-corrections)).
- Dictation: the corrections list learns by itself. The Producer reports each name it corrects with
  `corrections.py --propose "<heard>" "<meant>"`; the count is kept in `dictee-candidats.json` and the variant joins
  the list at the second distinct dictation (`"auto": true`). Never a common word alone (`voice/common-words.txt`, the
  host's word lists, the instance's `dictee-mots-courants.txt`). An entry the Director deletes in the « Dictée » tab
  goes to `dictee-refus.json` and is never learnt again (`--refuse` adds one by hand). Shared file lock between the desk
  and the command ([voice module](modules/voice/README.md#learnt-corrections)).

### Fixed

- `tools/plastic-checkin/plastic-checkin.ps1`: the group titles `cm status` prints (`Changed`, `Added`, translated) were read as paths (exit 6, "no changes"); only absolute paths under the workspace are kept. `cm` output and the report are read and written as UTF-8, so accented file names go through. The test's fake `cm` now emits titles and accented paths.

### Removed

- Desk, Producer's window: the size of its context and the "Clean up" button, with their explanations. The automatic cleanup
  (`MAESTRO_SESSION_RESET=auto`) is unchanged; the conversation still shows "handover note requested" and "New session". The reason
  of a failed cleanup is in the log of `maestro-web` and in `/api/state` (`session.last`). With `manual`, a cleanup is asked by
  `POST /api/session/reset`. `MAESTRO_CONTEXT_WINDOW` (scale of the gauge) is no longer read. **Upgrading**: deploy `dispatch`
  (texts) and `web` together, restart `maestro-web`, reload the pages, then render the Producer prompt. See
  [docs/session-cleanup.md](docs/session-cleanup.md#what-the-desk-shows).
- Desk: the pen on the background (right click or Ctrl + left click on the floor, eraser, "Clear the whole drawing"
  button, `/api/ink`, `ink_rev`). Right click on the floor without moving still opens the floor menu. An existing
  `~/.dispatch/web/ink.json` is no longer read and can be deleted.

### Added

- Desk: trash button on each row of the « Pense-bêtes » list (confirmation in the row, then the 7-day bin and the « Undo » toast).

### Changed

- Desk: no deletion without a confirmation. Post-its: ⋯ → Supprimer asks inside the note; × only closes (toast
  « Rouvrir ») and asks before discarding unsaved text; deleted notes are kept 7 days (was 1) under « Supprimés » of
  the Pense-bêtes list, with « Restaurer »; new Pense-bêtes button in the Producer column toolbar. Free discussions:
  the delete button asks in the row before the 5 s Undo ([post-its](docs/postits.md)).
- Tests: `tests/run.sh` reruns a failed module once, alone, and flags it `FLAKY` (never silent); browser tests wait
  for a state (`Browser.settle()`) instead of fixed sleeps in `boite`, `boites`, `decisions`.

### Added

- Module `run` (off by default): a command block marked `run:<machine>` in a Producer message can be run on that PC
  over SSH, after the Director's confirmation; output and exit code shown, 60 s at most, no input, journal
  `~/.dispatch/files/modules/run/run.jsonl`. Server part: `/api/m/run/start|status|list` ([run](docs/run.md)).
  Desk: "Run on <machine>" button, confirmation with the exact command (operators highlighted, Run delayed 1.5 s),
  output and exit code under the block. Core: `md()` marks `run:<machine>` blocks (`data-run`, `data-n`) and Producer
  bubbles carry `data-item`. Runs are accepted only from a Cloudflare Access identity (not `tailscale`, `token`,
  `none`): a worker PC on the tailnet shares the Director's login.
- Desk: post-its (« pense-bêtes »), short Markdown notes with an always-visible Copy button on code blocks. Created from
  the floor menu or the phone menu, edited in place (a version changed elsewhere is refused, text kept), deleted with
  Undo (kept 1 day), folded to a small square, filed in boxes, listed on the phone. Stored by the desk in
  `~/.dispatch/web/postits.json` (`/api/postits`, `postits_rev`). Producer: new MCP tool `postit` and `desk_show` /
  `desk_close` kind `postit` (Reconnect `/mcp` after deploying; [docs/postits.md](docs/postits.md)).
- Producer hook `check-loops.sh` also runs after a Bash command that names `open-loops.json` (a python `json.dump`
  bypassed the Edit/Write check and let a duplicate id in). Merge the new `PostToolUse` `Bash` entry of
  `maestro/.claude/settings.json` into the installed one by hand.
- `deploy.sh`: writes `~/.dispatch/engine.json` after each deployment (new `maestro engine --record`), so the desk's
  « Mise à jour » / "Update" button works on an installation updated with the script.
- `deploy.sh web` refuses when the installed `dispatch` differs from the clone (the desk imports it): deploy
  `web dispatch --accord` together, or `--sans-dispatch`.
- Dispatch: two more refusals on the Producer's `follow_up` (`confirm_cost=true` still passes): a change of model within
  the cache lifetime on a context ≥ `follow_cost_switch` (default 50000; the cache is per model), and any context
  above `follow_cost_max` (default 250000) even with a warm cache and the same model (the refusal advises a new
  `run_task` with a summary). `0` = rule off.
- Dispatch: cost guard on `follow_up`. On a context ≥ `follow_cost_guard` tokens (default 150000, `0` = off) that
  would lose the prompt cache (last call older than `prompt_cache_ttl`, default 3600 s, or another model), the
  Producer's `follow_up` is refused with the context, the reason, the estimated cold cost and how to pass:
  `confirm_cost=true`. Dispatch's own relaunches (unread injected messages, quota queue, resumption after a cut) and
  the Director's desk messages are not guarded. The warnings use the `prompt_cache_ttl` setting too.

- Dispatch: a running task whose PC stops answering (metrics probe offline and SSH port closed) for
  `unreachable_fail_minutes` (default 10; per machine `unreachable_minutes`; 0 = off) is failed by `maestro-events`
  with the cause in `tasks` / `task_result`, which wakes the Producer; when the PC comes back the task is marked and
  reported again (the session may have gone on: `follow_up` resumes it).

- Desk: a Claude Code menu or dialog left open in the Producer's tmux session (`/mcp`, `/config`, permission prompt…)
  is detected (`dispatch/tmuxscreen.py`): banner at the bottom of the conversation with a **Close the menu** button
  (`POST /api/menu/close`, Escape until it is gone, 6 at most), `menu` in `/api/state`; while it is open the desk
  refuses to send, the session clean-up waits before `/clear` and `maestro-events` does not wake the Producer.

- Quota: the hard limit (survival mode) of the Producer's account also watches its 7-day window: from 90 % no new
  task starts on the account (queued, even with a `quota_override`), direct messages and meetings are refused; from
  95 % running tasks are cut and requeued, resumed after the weekly reset. Messages and the Web Push name the window
  (`5h` / `7d`). New settings `quota_survival_7d` / `quota_survival_start_7d` (default: the 5 h values).

- Desk, "To do" window: « Abandonner… » / "Abandon…" button on each action, optional "why", then « Confirmer
  l'abandon ». Sends `Abandon : <id> (<projet>) — <titre> · Pourquoi : …` to the Producer and takes the item off the
  list everywhere (same answered mark as "Done"); the Producer sets `dropped` and draws the consequences.
- Events: atoms `loop <id> done` and `loop <id> dropped` (exact status) next to `loop <id> closed` (unchanged: done or
  dropped). When a `loop … closed|done` condition cites an abandoned item, the Producer is woken once with "awaited
  action abandoned" (even with `notify: push`) instead of the follow-up passing as done; the registry upkeep keeps
  items cited by the new atoms.
- Desk, meeting window: concluding shows a spinner in the middle of the window ("Concluding…", then the step: request
  sent, the lead writes the plan, sending the plan to the Producer) from the click until the Producer is told; "End
  without a plan", "Conclude" and the composer go away meanwhile and come back if the conclusion fails (error shown in
  the window). "Stop" stays and interrupts the conclusion. Kept across a reload (server state `concluding`).
- Desk: « Mise à jour (n) » / "Update (n)" indicator when the branch the installation follows has new commits on
  GitHub; its window lists them, links the CHANGELOG and gives `maestro update` to copy; "Hide until the next
  version". The desk server checks `api.github.com` every `update_check_hours` (default 12, `0` = off) with the
  installed commit recorded by `maestro engine --install` in `~/.dispatch/engine.json`.
- `maestro update`: `git pull --ff-only`, `install.sh`, restart of `maestro-web` and `maestro-events` (never the
  Producer), diff of the Producer prompt with a regeneration only on consent (`--regen-prompt`, backup kept),
  CHANGELOG lines since the installed commit and hand steps (MCP Reconnect); `--check` changes nothing.
- Desk: sounds (`.wav`, `.mp3`, `.ogg`, `.flac`, `.m4a`…) cited by `FILE:` / `OPEN:` play in the desk: a chip with
  play / pause, time and seek bar in the thread and the task window (playback survives refreshes), a window with
  the native player when the name is clicked, phone included. Served inline as `audio/*` with byte ranges.
- "To decide": the description of a decision shows the visuals of its task (and of the task ids quoted in it) as one
  compact row of tiles: pictures, videos, HTML boards (sandboxed preview, `GET /api/file?...&view=1`), other files;
  click = full-screen viewer.
- Registry fields for the desk: `chantier` / `chantier_titre` group decisions and things to do; `kind: "action"` +
  `steps` (+ `due`) marks an open item as a thing to do by the user, not a decision (no Web Push reminder); options
  may carry an `image`, served by `GET /api/loop/image` from the host or from the files cited by the item's task (the
  path never reaches the browser). Ticked steps are shared by every browser (`todo.json`, `POST /api/todo/step`).
- Desk: "To do" window (button « À faire (n) », phone menu): things to do grouped by chantier, shared checklist,
  question to the Producer, "Mark done"; never opens by itself.
- Desk: two images or more cited in one Producer message (`OPEN:` or `FILE:` lines) open as one gallery window
  (grid, viewer with ‹ ›), one card for the boxes.
- Desk: a decision whose options carry pictures shows them; click to choose, "Enlarge" opens the viewer.
- Daily registry upkeep without tokens (`dispatch/registry_upkeep.py`): closed items move to a yearly archive,
  forgotten decisions (asked 10 days ago or more and already reminded) become `dormant` instead of piling up, `keep`
  protects an item, the Producer wakes one by setting it back to `open`; `--dry-run`, `--week` report.
- Watch of the Producer's always-read memory (`dispatch/memory_watch.py`): daily size of the prompt, memory index,
  start-up hook and registry, context at the first call after each start, `/clear` or compaction (from the
  transcripts), `--families`; shown in a new "Curve" tab of the Memory window. "Dormant" group in the Registry tab;
  archived decisions stay in the journal.

### Changed

- « Décisions en attente »: when the last decision leaves, the window shows « Plus rien à décider » (with « À faire : n › »
  when there are things to do) for at least 8 s before it closes, instead of closing after three reads.
- Desk: the dictation review pop-up (`#dict-pop`) shows the text in an area editable in place (`#dp-in`); "Confirm"
  becomes **Send** (Enter, Shift+Enter = new line; on a phone Enter is a new line and only the button sends) and
  "Edit" becomes **To the input box**. Esc discards at once only an unedited text (edited: a 2nd Esc within 3 s).
  On a PC the pop-up can be resized (corner grip, double-click = normal size) or enlarged (header button); the size
  is kept in the browser (`localStorage` `maestro-dict-pop-size`). `[voice]` prefix and corrections note unchanged:
  a correction edited away is no longer cited. Not verified on a real phone.
- Docs: updating an installation (`git pull --ff-only`, `./install.sh`, restart of `maestro-web` and
  `maestro-events`, Producer prompt, MCP Reconnect) in `docs/install.md` §2.4; first start no longer says that
  re-running the installer is enough for running units; README states that releases are tagged.
- "To decide" window: slate tray around it, like the PC cards' tray, with « À DÉCIDER » engraved on top.
- Desk: the PC card tray (`.mat`) gradient is flipped, dark at the top next to the PC name, light at the bottom (both themes, colors unchanged).
- Desk: PC card name now opaque white (black in light theme) for legibility.
- Desk: the « En attente (n) » button opens the "To decide" window directly; the list under the button is gone
  (nothing left to answer = a short notice, no empty window; an answer already sent can no longer be reopened).
- Desk: "To decide" is one window in two panes (list of chantiers and single decisions, detail on the right) instead
  of one window per decision; a chantier is answered in one message ("Follow the recommendations" or a
  selection). Old per-decision windows of a saved layout are dropped silently.
- Desk: image windows (single image, gallery) have their title bar with fold and close at the top, like every
  other window, instead of under the picture.

### Fixed

- File cache (`web/files.py`): a failed copy no longer deletes the shared task folder (which made concurrent images 502); each copy writes its own temporary file renamed atomically, at most 3 `scp` at once per machine, one retry on failure.
- `registry_upkeep.py`: a duplicate id no longer blocks `--week` / `--dry-run` (warning); the daily run merges an
  exact copy with an alert and refuses only differing copies.
- « À faire » on a phone: the « Pourquoi » field of the abandon form takes a full line (the mic no longer covers it).
- Worker preamble: a `QUESTION:` about choices shown on a labelled board or in screenshots keeps the board's letters
  and order; the recommendation is said in words, never by moving it to A.
- « À faire »: only the box ticks a step (a click or a selection on its text no longer does); step text is
  selectable and rendered like the conversation (`code` copied by a click, ``` blocks with the copy button); a
  multi-line step keeps its line breaks in the registry (one-line steps still have their spaces folded).
- « À décider »: when only some options have a picture, the others are text cards of the same height (label,
  description, « recommandé » inside) instead of an empty grey frame; option descriptions now show under pictures.
- `deploy.sh`: the desk check before and after `--restart` targets the address the desk listens on (setting
  `desk_url`, else `MAESTRO_WEB_BIND` / `MAESTRO_WEB_PORT` of the instance's `env/web.env`), no longer always
  `127.0.0.1:8740`; `--restart` restarts even when there is nothing to copy; an installed version born in a merge
  commit is an "old version of main", no longer "OFF MAIN" (which asked for `--ecraser`).
- "To decide": the window can be moved by its slate tray again (the thick top with the engraved name, the sides):
  the tray was only drawn with `box-shadow`, which takes no click, so a press there fell on the floor.
- "To decide": an answer (Enter, option, « Autre… », chantier batch) leaves the right pane at once, before the
  message reaches the Producer; it no longer waits for the registry, and comes back with a message if the send fails.
- Desk: a message injected into a running task (`follow_up` while the task runs) shows in the conversation as its
  own card — the message, "Injected into · <task>", and whether the worker has read it — instead of a task card
  stuck on "RUNNING".

- Desk: other windows no longer rewrite on readings that show nothing new. "To decide" updates only the ages of
  its list and pane (pictures no longer reload, open history and chosen options stay); the conversation is no
  longer rebuilt at each start and end of a Producer turn (the typing dots come and go alone); the Discussions list
  no longer rewrites every minute; window headers and console labels are written only when they change; the input
  placeholders are measured again only when their text changes.

- Desk: PC cards no longer rebuild on every 2-second reading. Task ages in seconds changed the cards' signature
  on every poll, so every card was rewritten (`innerHTML`) and repainted whole: the likely cause of the regular
  flicker seen on big desks, mostly while dictating (link to dictation not yet confirmed in a browser). A card is now rewritten only when what it shows changes (HTML compared without
  the animation phases), and nothing is measured when no card changed. The History window no longer rewrites its
  list every minute when nothing changed.

- "To decide": an answer is now kept on the host (`answered.json`), the same on every device: answered on the phone
  = answered on the PC, with no 2-hour expiry, until the Producer closes the item; rewritten after the answer, it
  comes back once. Registry items dated by `date` (the Producer's field) show their age again.

- Journal: the "producer" source failed as soon as `desk.jsonl` had a line (undefined status map).

- Opening a file from the desk no longer replaces the app (installed app included): a PDF opens in a large window
  on the desk, links to desk files open the viewer, and on a phone or tablet the PDF goes to the system's reader
  while the app stays open behind it.

## [0.1.0] - 2026-12-13

### Added

- The Producer can put a file in front of the user: an `OPEN: <path>` line (`OUVRIR:` in French) in its message
  attaches the file and the desk opens it once by itself, whatever the format (PDF, image, video, Markdown). `FILE:`
  lines keep working as before: an attachment, and a Markdown document still opens by itself.
- Resuming a session whose context is already heavy (150k tokens or more) now warns, with the estimated cost of the
  first turn and of each later turn, and suggests a fresh task with a summary for a short retouch. The follow-up is
  launched anyway.
- Worker reports now end with a `Subagents:` line that gives the model and purpose of each subagent, so delegation
  can be checked task by task.

- `run_task` takes an optional `machine` argument, the machine the user named. A name that is not a registered
  machine, or not the project's machine, is refused before anything starts. The answer lists the machines and tells
  the Producer to ask instead of guessing a mangled or dictated name.
- A `PreToolUse` hook on the Producer's Bash tool (`maestro/.claude/hooks/bash-guard.sh`) refuses `wait-any.sh`
  started with a shell `&`. Run that way it marks finished tasks as notified without ever waking the Producer.
- `wait-any.sh` runs one at a time: a second one exits at once and names the one already running.
- `tools/plastic-checkin/plastic-checkin.ps1`: checks in the pending changes of a Plastic SCM workspace (a merge, for
  example) by path in one changeset, leaving out the files that are byte-identical to the loaded changeset, and
  refusing `--all`. Workers on Unity projects are told to use it instead of `cm checkin --all`.
- Documentation of the sudo step of `deploy.sh`: how a worker restarts the desk (`./deploy.sh web --restart`), what
  `Restart refused (sudo?)` means, and the sudoers rule an administrator adds.

### Changed

- Worker and meeting instructions on subagents now focus on protecting the lead's own context. Steps that are mostly
  reading or collecting (many files, logs, commits, tickets, web pages, code exploration) are delegated, and the
  subagent returns only its conclusion. Reasoning, decisions and the final writing stay with the lead. Each subagent's
  model is chosen for the subagent's own work, not for the importance of the task.
- The model rule states that collecting and extracting facts counts as research, so it can go to Haiku.
- Workers that ask a question with options (`A`, `B`…) use the same labels in their report.
- `task_result` without `full=True` always returns the worker's `QUESTION:` line and all its options. A long report
  is now cut in its body, not at its end.
- Workers are told never to use `git stash`, because the stash is shared by every worktree of a repository. They set
  work aside with a commit on their branch instead.
