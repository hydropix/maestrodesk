# Tasks: lifecycle, cancellation, injected messages, blocking, hygiene

Parent: [architecture](architecture.md). Sub-pages: [sub-agents and delegation signals](subagents.md),
[reservable memory](memory.md). Related:
[quota](quota.md) · [events](events.md) ·
[configuration](configuration.md). Code: `dispatch/server.py` (MCP shell), `dispatch/core.py` (logic, with its
[parts](architecture.md#parts-of-corepy) `runner.py`, `task_state.py`, `slips.py` and `quota_routing.py`),
`dispatch/hygiene.py`. Marker lines (`QUESTION:`, `FILE:`, `WAIT:`, `RESUME:`, `[event]`; French forms `FICHIER:`, `ATTENTE:`, `REPRISE:`,
`[événement]` are read too, see [i18n](i18n.md#protocol-markers)) are protocol
strings, not translated; see the i18n page.

## Tools (MCP server `dispatch`)

| Tool | Effect |
|---|---|
| `list_projects`, `register_machine`, `set_machine_account`, `register_project` | Read or edit the registry. `register_machine` takes the PC's Claude account (`account`, [quota](quota.md#roles-and-thresholds)); `register_project` checks the folder on the machine and creates it; its `obsolete` and `repo` fields are described in [Obsolete projects](#obsolete-projects). |
| `run_task(project, prompt, machine, model, effort, allow_high, attachments, loads_model)` | New worker session (`claude -p`, fresh `--session-id`). `attachments` = files the Director uploaded on the desk, or delivered by a finished task of the host in its own output folder, copied to the PC at launch ([attachments](attachments.md#from-the-producer)). `loads_model=true` = the task loads an AI model: refused when the PC's reservable memory is too low ([memory](memory.md)). `machine` (optional) = the machine the user named: `core.machine_check` refuses, before anything else and with nothing launched, a name that is no registered machine (key or `host`, any case; the answer lists the machines and says to ask) or not the project's machine. |
| `follow_up(task_id, message, ..., relay, attachments, loads_model)` | `attachments`: like `run_task`, copied to the task's PC before the message is injected or the session resumed. `loads_model`: inherited when omitted ([memory](memory.md#declaring-a-task-that-loads-a-model)). If the session is still running, the message is **injected** into it (`relay=true`: header saying it is the user's request, [below](#injecting-a-message-into-a-running-task)); otherwise the same session is resumed (`--resume`) as a new linked task. Warnings in the answer (launched anyway): a model change on a recent context ≥ 50k (`cache_switch_warning`: the cache is per exact model, [below](#model-change-and-prompt-cache)), otherwise a context ≥ `HEAVY_CONTEXT` = 150k (`heavy_context_warning`: every turn re-reads it, estimated cost of the first turn and of each next one; a short retouch is cheaper as a new task with a summary). **Cost guard** (`cost_guard`): refused, nothing launched, when the context is ≥ setting `follow_cost_guard` (150k) and the prompt cache would be lost: last call older than `prompt_cache_ttl` (3600 s), or another model; also refused: another model within `prompt_cache_ttl` on a context ≥ setting `follow_cost_switch` (50k), and any context > setting `follow_cost_max` (250k) even with a warm cache (advice: new `run_task` with a summary). Each threshold `0` = off. The refusal gives the context, the reason(s), the cold cost of the first turn and how to pass: `confirm_cost=true` (the warnings stay). Only the Producer's `follow_up` is guarded: dispatch's own relaunches (unread injected messages, `slip_flush`; quota queue and resumption after a hard-limit cut, `start_queued`) and the Director's direct messages from the desk are not. Same estimate as the warnings (`last_context`, `session_age`, `model_switch`, `cold_cost`). |
| `tasks(only_active, project)`, `task_result(task_id, full)` | State and report. Without `full`, a report over `RESULT_MAX` = 4000 characters is cut in its body: the end from the `QUESTION:` line (question, options, `FILE:` lines) is always returned whole (`core.cut_report`, `dispatch/reports.py`). **Permission refusals** of the worker (mode `auto` classifier, `dontAsk`, `deny` rules): `core.permission_denials` (`dispatch/denials.py`) reads the `permission_denials` of every `result` of `out.json` (one per turn, so injected messages count; deduplicated by `tool_use_id`) and the text of each refused call's `tool_result` (what the worker was told, before Claude Code's generic " IMPORTANT: You *may*…" advice, `DENIAL_REASON_MAX` = 300 characters; the command Claude Code copies in "Permission to use Bash with command … has been denied" is removed, its length and "contains a deletion" are added); only the part of `out.json` appended since the last call is read (`_DENIAL_CACHE`); `task_result` lists the first `DENIALS_SHOWN` = 5 (tool, target: command, file, URL, `subagent_type`…, reason), the `tasks` row says `[n permission denial(s): tools]` (running or unread tasks only, like the sub-agents flag). Tests: `tests/test_refus_permission.py`. Not verified: a refusal by the mode `auto` classifier (its `tool_result` text; shapes checked on a real `dontAsk` refusal, 2026-12-20). |
| `cancel_task(task_id)` | Real stop on the machine (below). |
| `dismiss_question(task_id, note)` | Closes an outdated question without a token. |
| `open_meeting`, `meetings` | Read-only meetings between the owner and a project session. The session reads the project and its associated projects only: `open_meeting` warns when `subject` or `context` cites a `.dispatch` path outside them (`core.meeting_unreadable`); the meeting is opened all the same. |
| `end_meeting`, `desk_view`, `box_arrange`, `desk_show`, `desk_close`, `desk_status` | The Producer on the desk: end a forgotten meeting, see what is on screen, tidy boxes, show or close a window — [desk-tools](desk-tools.md). |
| `extra(name, arguments)` | Calls any function of `core.TOOLS`; without `name`, lists them. Useful before a Reconnect. |

## Life of a task

- Id `MMDD-HHMMSS-xxxx`, folder `~/.dispatch/tasks/<id>/` (`prompt.txt`, `out.json`, `err.log`, `exit`, `meta.json`).
  The id has no year: every list is sorted by start date (`started` of `meta.json`, `created` for a meeting; missing or
  unreadable: date of the file), then by id within the same second (`task_store.start_key`, `task_view.task_dirs`).
- The prompt goes through **stdin**, never as an argument. The command is `ssh -o BatchMode=yes <alias> ...` for a
  PC, a transient `systemd-run --user` unit for the host; `claude -p --output-format stream-json --verbose
  --permission-mode <mode> [--allowedTools ...] --disallowedTools <TASK_DENIED + guards>` ([guards](guards.md)) with
  `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`. `TASK_DENIED` (`dispatch/runner.py`) = the background tools (`Monitor`,
  `ScheduleWakeup`, `CronCreate`, `CronDelete`, `RemoteTrigger`) and `PublishPlugin`, which waits for a human "yes":
  publishing a plugin is an action for the Director in an interactive session (meetings deny it too). Not verified:
  a real worker trying `PublishPlugin` (the refusal is the CLI's, not tested here).
- A detached `sh -c` wrapper writes `out.json` and `exit`; it survives a restart of the MCP server. `exit` is written
  as `exit.tmp` then renamed: whoever sees it never reads it empty (an empty `exit` counts as `failed`).
- **A task ends at its final `result` line**, because a worker may leave a test server that keeps the SSH connection
  open. Only a new turn (`assistant`, `user`, `system/init`), a running background task or an unread injected message
  cancels that end; any other event written after it (`ui_…`, `commands_changed` after a plugin install, unknown) does
  not. The wrapper waits for 8 s without writes (`GRACE`; at most 30 s, `NOISE_WAIT`, if such events never stop; these
  constants of `runner.py` reach the script through `wrapper_env`, and it has no value of its own), then
  closes the session's input, cuts the SSH connection on the host side (nothing is killed on the PC unless `kill_tree`
  is set) and writes `exit`. Same rule in `scan_stream`, `_turn_ended` and `wait-any.sh`. A task keeps the wrapper it
  was launched with: a deployment changes only the next ones. Not verified: a real worker whose session writes
  `commands_changed` after its result (tests use a fake `claude`).
- `ssh` or `claude` stops without a final `result` (network cut, crash): the wrapper closes the mailbox, writes the
  exit code, and the task is `failed` at once; unread injected messages are relaunched. Code 255 is the
  [connection lost](#connection-lost).
- States: `cancelled`, `running` (no `exit`), `failed` (`exit` non-zero, no output or `is_error`), `interrupted`
  (apparent end with background work, an announced continuation, or zero turns; announced continuation =
  `CONTINUES`, a first-person promise such as "I'll continue", "je reprendrai", "je vais vérifier", searched only in
  the last paragraph of the result, trailer lines `Subagents:` / `FILE:` / `RESUME:` left out: impersonal states like "still running", "encore en cours", "une fois les tests
  terminés", "the hook will check" do not count), `needs_input` (the result holds a
  `QUESTION:`), `done`; plus `queued` ([quota](quota.md#queue)) and `blocked` (below). `failed` also covers a task
  stopped because its machine no longer answers ([below](#unreachable-machine)) or whose launcher died on the host
  ([below](#lost-launcher)).
- `core.py` is recompiled on the next tool call when it changes, with its [parts](architecture.md#parts-of-corepy), and
  replaced only if it loads; a failing new
  version is reported with a warning and the old one is kept. Changing `server.py` (a tool, a signature) needs a
  Reconnect.
- Instructions injected into every task (`prompts/worker/<lang>.md`, slots, overridable by the instance): report,
  `QUESTION:` with options `A: …` and the **same labels** in the report; `WAIT:`; subagents (`subagent_rule`:
  for voluminous collecting or a large independent piece of work; reading and collecting to `collecte`,
  well-defined code batches to `execution`, judgement stays with the lead; model per the subagent's work through
  `model_rule`, condensed return; a `Subagents:` line in the
  report; agents, default model and delegation signals: [sub-agents](subagents.md)); foreground; untested behaviour and unseen display
  (`unverified_rule`: said in the first sentence of the report when no capture was looked at); `FILE:`; hygiene
  (below). Options and their pictures: slot `choice_rule`, [decision card](decision-card.md), which also describes the one message
  sent back when a question does not follow it.
- A worker that leaves processes behind after the report gets `leftover` (`[processes left on the PC]`); they are
  not killed blindly.

## Usage gauges

The task window of the desk shows, under the request, a "Usage" block: context, tokens and API-equivalent cost
(`core.task_usage`, `dispatch/token_usage.py`; field `usage` of `GET /api/task/<id>`, `web/task_view.py` `usage_view`; drawing `web/static/win-task.js` `usageHtml`,
light and dark colours `--tu-*` in `app.css`). Source: `out.json` only, nothing is read on the worker.

| Figure | `result` line present (exact) | Running, cut, or no `result` (`approx: true`, shown with « ≈ ») |
|---|---|---|
| Context | Input + cache read + cache write of the last call of the main session (stream; `usage.iterations` for an old single-object `out.json`) | Same (exact) |
| Context gauge | Scale = 1.2 × the largest follow-up threshold, in steps of 50k; ticks `follow_cost_switch`, `follow_cost_guard` ("heavy"), `follow_cost_max`; green below the guard, yellow below the max, red above. Model limit `contextWindow` of `modelUsage` | Model limit known from the name (`context_window`): 1M for every 5.x model (measured 2026-12-21, claude 2.1.354: the name no longer carries `[1m]`) and for a `[1m]` suffix, otherwise none |
| Main session tokens (input, output, cache read, cache write) | `result.usage` (this run only) | Sum of the main session's `assistant` events, one per message id (output undercounted by the stream) |
| Sub-agent tokens | `modelUsage` (whole session, all models, sub-agents included) minus the parent's for a follow-up on the same session, minus main: exact, per kind | Total only, `task_notification` `usage.total_tokens`, once each sub-agent has finished; no kind, context, model or cost per sub-agent |
| Cost | `total_cost_usd` minus the parent's (same session); includes the sub-agents | `cost` empty; `cost_main` = main tokens × `TOKEN_WEIGHT` × `INPUT_PRICE` (sub-agents not counted) |
| Main / sub-agent cost | Derived: the main model's `costUSD` is split by the token weights (`TOKEN_WEIGHT`: output 5×, cache read 0.05×, cache write 1.25× / 1 h 2×), the rest goes to the sub-agents | — |

A follow-up whose parent has no `result` line falls back to the right column (cumulative figures cannot be
subtracted). `stream_usage` reads only the part of `out.json` appended since its previous call (`_USAGE_CACHE`).
Tests: `tests/test_task_usage.py` (streams shaped like measured `claude -p` runs).

Not verified: the drawing in a browser (Chromium suite, light and dark themes, phone width); real tasks with
several sub-agents or a compaction.

## Model change and prompt cache

The prompt cache belongs to one exact model: 5.5 and 5.6 of the same family do not share it. `model_switch` compares
the model of the last run (`init` event of `out.json`) with the one the follow-up will really ask: `model` of the call,
else that of the previous task, else the project's. Measured 2026-12-21 with claude 2.1.354:

| Follow-up of a `claude-opus-5-5` session | Runs on | Cache |
|---|---|---|
| No `--model` (no model in the call, the task or the project) | `claude-opus-5-5` | kept |
| `--model opus` | `claude-opus-5-6` | lost |

- Exact model of an alias: table `MODEL_CURRENT` (`dispatch/token_usage.py`), **to update when an alias moves to a new
  version**. An alias counts as a switch only when the table is newer than the last run, so a late table misses a
  switch but never refuses wrongly.
- Limit: on a PC whose Claude Code is too old for the version of the table, the alias still gives the old model and
  each follow-up above the threshold is announced as a switch. Update Claude Code there, or `confirm_cost=true`.

## Cancellation

Killing the host's `ssh` does **nothing** on a Windows PC: OpenSSH leaves the `cmd.exe` tree (claude and its
children) running. `cancel_task` therefore:

1. stops the wrapper and `ssh` on the host (for a local task: `systemctl --user stop` of its unit), writes `exit` 143;
2. opens a **second SSH connection** and stops every process whose command line carries the marker
   `MAESTRO_TASK=<id>` or the session id, and their whole descendants (3 passes);
3. verifies with a last search. It answers "stopped" only if verified; otherwise "ATTENTION ... NOT verified" or
   "... still running" and records `meta.remote_stop`.

Limit: a grandchild whose parent died before the stop is not found.

## Simultaneous launches and cancellations

The Producer's server, the desk and `maestro-events` are separate processes, and a launch may take over a minute (SSH
check, copy of attachments). `launch` therefore checks again right before the start, under a lock shared by all of
them (`core._LaunchLock`, `flock` on `tasks/locks/launch.lock`), held until `meta.json` is written (`core._launch_start`;
refusals, files and arguments of a launch, case by case: `tests/test_launch_table.py`):

| Case | Result |
|---|---|
| Queued task cancelled while it starts | Never starts (`NotQueued`), stays `cancelled`, `exit` 143. If the start came first, `cancel_task` stops the running worker. |
| Same queued task started twice | One worker; the second start changes nothing. |
| Session resumed twice at once | One worker (`SessionBusy`). The message that comes second (`follow_up`, desk) is injected into the session that has just started. |
| Queued follow-up whose session is in use | Waits in the queue for the end of that task, then resumes from the last task started on the session (`session_last`: its leftover processes, its cost) ([queue](quota.md#queue)). |

Not covered: meeting and chat turns (a meeting turn still stops the [lost worker](#old-worker-stopped-before-a-relaunch) of the previous one); two processes of different versions during a deployment (the older one ignores
the lock until its restart). Tests: `tests/test_lancement_unique.py` (fake `ssh`). Not verified: a real race between
the desk, the Producer and `maestro-events` on real PCs.

## Injecting a message into a running task

Tasks are started with `--input-format stream-json --replay-user-messages`. A message arriving during a tool call
is read right after it, in the same turn; after the final `result` it starts a new turn of the same session. The
wrapper feeds `inbox.jsonl` line by line to claude and records the lines read in `inbox.read`. At the end it
closes the box (`inbox.closed`, under `inbox.lock`) only when every line is read; a message that arrives later
goes to `after.jsonl`. An injected message not read by the end is sent again as a `follow_up` by `maestro-events`
(`slip_pass`), in its own unit (`systemd-run --user --scope --unit=maestro-slip-<id>-<time>`, `events.py --slip-flush`):
neither limited by nor killed with the events service. A refusal (frozen account, unreachable machine) is retried
every 120 s; only a `systemd-run` that cannot start falls back to the service's own process. A cancelled task is never restarted. `"glisser": false` in `config.json` restores the older
behaviour. Injecting is refused for a frozen account and in survival mode ([quota](quota.md#alerts-and-hard-limit)).

Header of an injected message (`slips.slip_text`, slots of `prompts/worker/<lang>.md`), chosen by the record of
`slips.jsonl` so a relaunch keeps it:

| Record | Slot | Says |
|---|---|---|
| `desk: true` (Director on the desk, `web/task_talk.py` `direct_follow_up`) | `slip_wrap_user` + `slip_by_desk` | a request from the user, written by them on the desk |
| `relay: true` (Producer's `follow_up(relay=true)`: the user's answer, request or decision) | `slip_wrap_user` + `slip_by_relay` | a request from the user, passed on by the Producer |
| neither (Producer's own instruction, dispatch's reminders, older records) | `slip_wrap` (`{by}`) | injected by `{by}` |

Why: on 2026-12-19 two injected instructions were refused by the worker's permission classifier as actions not
wanted by the user; the old header never named the user. `slip_flush` wraps the unread messages again with
`slip_wrap` (by dispatch's relaunch), each keeping its own header inside. Before it sends them it writes `slips_sending.json`
(ids, text, time), removed once `slips_sent.json` is written: a pass that finds this file first looks for the text in the prompt or
mailbox of the tasks written since, and records the relaunch instead of sending it again. `relay` is ignored when the session is
resumed (the message is the user turn). An instance overriding `slip_wrap` gets the engine's `slip_wrap_user`
unless it overrides that too. Tests: `tests/test_glisser.py` (`test_entete_*`);
files written by another version of the engine: `tests/test_slips_versions.py`. Not verified: the effect on the
mode `auto` classifier of a real worker.

On the desk, a `follow_up` that was injected (reply of `slip_reply`, recognized in French and English by `SLIPPED`
in `web/transcript_text.py`, checked before `LAUNCHED`) shows in the Producer's conversation as a card `.card.slip`: the message
as title (2 lines; full text in the tooltip and in the task window on click), "Injected into · <task> · <place>",
and the message state in small on the right (not read yet / read at HH:MM / unread · auto follow-up / unread ·
followed up / never read; "injected" when not found). `Transcript` (`web/transcript.py`) keeps the full message (`msg`, 4000 chars,
normalized like `slip`); `slip_cards` (in `state()`) adds `slip_st` from `slips_view` (same text, closest in time)
and drops `msg` from the other cards. A `run_task` / `follow_up` whose result matches neither `SLIPPED`, `LAUNCHED`
nor `QUEUED` (accepted into the quota or Unity queue) started nothing (`cost_guard`, validation error, frozen
account, denied call): `Transcript` sets `refused` (first line of the result, MCP / `<tool_use_error>` wrapper
removed, 300 chars) and the card shows « REFUSED » in grey with that reason, instead of « running » for ever.
Tests: `tests/test_glisse_carte.py` (server side; the card itself is not checked in a browser).

## Blocked tasks

A worker that must wait for a human action (for example a Unity editor dialog) writes a line `WAIT: <action>` (`ATTENTE:`) and
later `RESUME:` (`REPRISE:`). While the last such line is a wait line, the task, internally still `running`, is shown as
`blocked`: the desk displays a banner, sends a Web Push after 45 s, and the atom `task <id> blocked` is true.
It is lifted by `RESUME:`, a `result`, the end of the task, or an injected message `[done]` (`[c'est fait]`).
Code: `dispatch/reports.py` (`blocked_of`, `_scan_block`).

## Unreachable machine

A PC switched off or cut from the network during a task: `maestro-events` (`unreachable_pass`, each run) fails the
task instead of leaving it `running`.

A task whose `ssh` ends by itself is already `failed` when this pass runs: see [connection lost](#connection-lost).
The table applies when `ssh` stays hung, and to tasks launched with a wrapper from before 2026-12-22.

| Step | Rule |
|---|---|
| Silence | `metrics.json` fresh (≤ 180 s) and the machine `offline` (last probe of `maestro-metrics` failed); measured from the latest of: its last good reading (`at`), the task start, the last write of `out.json`. Local machine (`transport: "local"`), stale metrics, queued or cancelled task: never. |
| Limit | Machine's `unreachable_minutes` in the registry, otherwise setting `unreachable_fail_minutes` (default 10, [configuration](configuration.md#settings)); `0` = off. For this pass, a shorter cut changes nothing: the next good reading resets the clock. |
| Confirmation | TCP connection to the SSH port (`core.tcp_reachable`, 3 s): open = busy PC whose probe timed out, nothing done. |
| Failure | Wrapper and `ssh` stopped on the host (`stop_worker`); a final `result` already in `out.json` is then closed normally (`settle`), never failed. Otherwise `meta.unreachable` = `{machine, since, at, minutes}`, `inbox.closed`, `exit` 255 → `failed`; `wait-any.sh` wakes the Producer. `tasks` / `task_result` show the cause (`core.unreachable_text`). Nothing is stopped on the PC. |
| Return | The task stays watched 7 days (`unreachable_watch` in the events state). First fresh online reading after the failure: `meta.unreachable.back`, `seen` reset, `notified` removed so `wait-any.sh` reports the task again; `task_result` says the session may have gone on on the PC and that `follow_up(<id>)` resumes it. `exit` is never rewritten: once `ssh` is stopped, no result can reach the host. |

Probable root cause (mechanism reproduced on 2026-12-16): in box mode the wrapper ran `wait $p` on the pipeline `feed | ssh`; under `dash` this
waited for `feed` too, which only stops on `inbox.closed`, so a `ssh` killed by `ServerAliveInterval` never led to
`exit` ([pitfalls](pitfalls.md#host-and-systemd)). Fixed on 2026-12-22 (mailbox closed first).

Desk: a `failed` or `interrupted` task with `meta.unreachable` has a `cause` (`unreachable_cause`, `web/task_view.py`): "PC X
unreachable…", or that it answers again since `back`. Shown first in the task window, in the report window's header, in the
history row and on the chat card (there a short version, on lines of its own that wrap: `.row-why`); the raw `ssh`
error stays under "Errors".

Tests: `tests/test_pc_injoignable.py`, `tests/test_attente_cause.py` (desk). Not verified: on a real PC switched off
during a task.

### Connection lost

`ssh` gives up after 7 to 8 min of silence (`runner.SSH_ALIVE`: 15 unanswered checks, 30 s apart) or a reset, and exits with 255: the wrapper ends
the task without waiting for `maestro-events`, whether or not the metrics ever showed the machine `offline`.

| Step | Rule |
|---|---|
| Marker | Code 255 before the final `result` (a `result` left with background tasks is not final), worker not on the host: the wrapper writes `leftover` and `ssh_lost`, then `exit`. Nothing received yet: `ssh_lost` alone, and only if `err.log` holds a connection error (not a refused key). |
| Cause | `read_meta` derives `meta.unreachable` = `{machine, at, ssh: true}` from `ssh_lost`: `tasks` / `task_result` say "PC unreachable, SSH connection lost at" as soon as `exit` is there (`core.unreachable_text`). |
| Return | Same as above: `unreachable_pass` watches the task 7 days (`events.lost_connections`); the first good reading after the cut sets `back` and wakes the Producer, once. No wake if the session was already resumed or has a queued follow-up (`meta.unreachable.resumed`), if its worker was stopped for a relaunch, nor for a cancelled task or one cut by the hard limit. |

What a cut does, network back within about 5 min:

| Worker during the cut | Task |
|---|---|
| Silent (long command) | Goes on, its report arrives. The output resumes up to 2 min after the network (TCP spaces out its attempts) |
| Writes, Windows PC | Lost: Windows resets the connection about 20 s after a write without an answer (measured 2026-12-30 on raw TCP connections); no `ssh` setting of the host changes it. Known when the network is back |
| Writes, Linux PC | Goes on (290 s, real `ssh` / `sshd`, 2026-12-30) |
| Dies | `failed` when the network is back |

10 checks (about 5 min) are not enough: cuts of 240 and 290 s were lost, the delay ran out before TCP sent again. Price of
the 15: a PC that loses power is reported after 7 to 8 min instead of 2. With the network up nothing changes: a dead worker or
a refused start is known at once. Cancellation and the hard limit of the quota end the task on the host at once; their
stop on the PC cannot be verified during the cut (`meta.remote_stop.error`).

### Old worker stopped before a relaunch

A task whose link was lost is over for dispatch, but its worker may still work on the PC. `launch` therefore stops it there and
verifies it before anything starts (`dispatch/lost_workers.py`, `release_before`): `run_task`, `follow_up`, message of the desk,
queue, resumption after the hard limit, relaunch of an unread message; and `launch_turn` for the previous turn of a meeting.

| Item | Rule |
|---|---|
| Task concerned (`link_lost`) | Finished less than 7 days ago (`LOST_WATCH`), worker not on the host, and `ssh_lost`, `meta.unreachable`, `meta.launcher_lost`, a cancellation (hard limit included) whose stop was not verified, or a cut by the hard limit whose stop never took place (service killed). Not a task that only left processes after its report (`leftover` alone) |
| `follow_up`, resumptions | The last task started on the same session, no other |
| New task (`run_task`) | Every such task of the same folder on the same machine (and of the original project when a twin takes over): nothing tells which one it replaces, and none can report any more |
| Stop | `stop_remote`: marks of that task only (`MAESTRO_TASK=<id>`, session id). Result in `meta.remote_stop`; once verified, never done again (`stop.lock` in the task folder), or it would hit the continuation, which has the same session. A lost session reopened by hand on the PC (`claude --resume <id>`) carries the same id: it is stopped too |
| Verified | `released` in the `meta.json` of the new task; the answer of `run_task` / `follow_up` says which worker was stopped |
| Not verified | `ValueError` "REFUSED, nothing launched": no worker starts. An unread message is tried again every 120 s; a queued task fails with this text and wakes the Producer |

The resumed session is still asked to look for its own leftover processes: a process detached from its parents escapes the
stop.

Tests: `tests/test_lost_workers.py` (rules, fake stop), `tests/test_network_cut.py` (real `ssh`, `sshd`, wrapper and stop script,
packets really lost in a network namespace, delays shortened: short cut, long cut, worker killed, cancellation, hard limit),
`tests/test_glisser.py` (`SansResultat`), `tests/test_pc_injoignable.py` (`ConnectionLost`). Not verified: a cut to a real
Windows PC (its `sshd`, the stop of a worker whose connection was reset).

## Lost launcher

The launcher (`WRAPPER`) dies without writing `exit`: host rebooted, `maestro.service` restarted (tasks over SSH),
killed for lack of memory. `state_of` (`settle` → `launcher_lost`, so the desk, `maestro-events` and the Producer's
tools alike) fails the task instead of leaving it `running`. A final `result` already in `out.json` still closes it normally.

| Step | Rule |
|---|---|
| Identity | `meta.pid` + `meta.pid_start` (`<boot id>:<start tick>` from `/proc`, `launcher_id`): a reused number is not the launcher, and `stop_worker` never signals it. A zombie is dead. Task from before `pid_start`: the number alone. Unit without pid: `systemctl --user show -p ActiveState`. No pid or no answer: unknown, stays `running`. |
| Grace | `LOST_GRACE` (60 s) from the first reading that finds it dead (mtime of `launcher_gone`) and from the last write of `out.json`: a stop in progress writes `exit` itself. |
| Failure | Rest of its process group stopped on the host; `meta.launcher_lost` = `{at}`, `leftover` (not for a worker on the host), `inbox.closed`, then `exit` 255 → `failed`; `wait-any.sh` wakes the Producer. `tasks`, `task_result` and the desk's task window show the cause (`core.launcher_lost_text`). |
| Worker on a PC | It may go on alone; nothing is stopped there (no SSH in a state reading). `follow_up`, or the relaunch of an unread injected message, first [stops it](#old-worker-stopped-before-a-relaunch), then carries the recovery instruction: stop the leftover processes of the session first. `cancel_task` answers "already finished". |

A launcher still alive whose `ssh` has died writes `exit` itself ([above](#life-of-a-task)). Tests:
`tests/test_lanceur_mort.py`. Not verified: a real reboot, a real restart of `maestro` or `maestro-events` during a
task (the relaunch in a real scope was tried once on WSL on 2026-12-22, from a stand-in service: it survived its stop).

## Unity projects

A project registered with `"unity": true` gets an extra rule in its prompt (slots `unity_first`, `unity_follow`,
`unity_stop`): open the editor with `tools/unity-ensure/unity-ensure.ps1`, and run `unity-dialog.ps1 -Act neutral` when a
Unity command stays unanswered. Both close the blocking windows of **that project's editor only**, with a cancel-type answer,
never with a button that writes versioned files (`neverClick`). The worker does not ask first: exit 8 = windows closed,
it carries on and names each one in its report (title, text, answer, capture). Exit 3 (a window that does not close) becomes a
`QUESTION:` with a capture; 0 means busy, 6 means the probe is impossible. Exit 7 of
`unity-ensure.ps1` (too little memory can still be reserved to open an editor) becomes a `QUESTION:` that proposes to relaunch
a clean and unused Unity, when there is one. `unity-ensure.ps1 -StatusOnly` only reads. With `-Close`
it ignores the calling session, it alone, and refuses (4) while another one works in the project. The scripts are installed
per PC and keep their paths in a local `projects.json` ([tools/unity-ensure/README.md](../tools/unity-ensure/README.md)).

The same rule (slot `plastic_checkin`, 1st launch only) tells the worker to check in on Plastic with
`tools/plastic-checkin/plastic-checkin.ps1`, never `cm checkin --all`: the script lists the pending changes
(`cm status`), leaves out the files whose bytes equal the loaded changeset (`cm cat`, SHA-256; `-UndoIdentical` also
runs `cm undo` on them), then checks in the rest **by path** in one changeset. Two steps: `-DryRun` gives the list and its
fingerprint, the check-in requires that `-Fingerprint` and refuses (8) if the list or a content has changed since, for
example by another session. Outside a merge the worker must name its files (3 without). `-All` is refused (3); 6 = `cm` failed or its output is not understood (never "nothing to check in"); 7 = too many paths for one command line (one changeset cannot be split).
The report gives the number of the changeset **created** (`changeset`; the loaded one is `loadedChangeset`) and the private files,
never sent (`private`). Installed per user in `%USERPROFILE%\Tools\plastic-checkin\`; details in
[tools/plastic-checkin/README.md](../tools/plastic-checkin/README.md).

### One task at a time per Unity project

A Unity project has one editor: two tasks on it got in each other's way (2026-12-18: the second waited for the end of
the Play mode started by the first and asked the Director for it). `run_task` and `follow_up` on a `"unity": true`
project whose folder (same machine, same path, case and slashes ignored, whatever the registry name) is held by a
running task, or by a task queued earlier, are **queued** behind it (`core.unity_blocker`, checked first in
`quota_route`): answer "WAITING: the Unity project is held by task X", `queued` block with `"wait": "unity"` and
`"blocker"`, `tasks` shows `[waiting for the Unity project: task X]`. `maestro-events` starts it once the project is
free, oldest first ([queue](quota.md#queue)); then the quota rule applies as usual. Such a task never holds the
account's quota queue, and is never rerouted to a twin. A message slipped into a running task is unaffected. Git
projects (no `unity`) still run in parallel (worktrees). Not covered: a direct message from the desk to a finished
session (`resume`) starts at once. Test: `tests/test_unity_queue.py`.

## Obsolete projects

| Item | Rule |
|---|---|
| Mark | Registry field `obsolete` (text: reason or successor; `true` = no reason), set by `register_project(…, obsolete="replaced by alpha")`, removed by `obsolete=""`, kept when omitted. Notes starting with `OBSOLÈTE` / `OBSOLETE` (any case, accents ignored) count as a mark too (`core.obsolete_of`). `list_projects` shows `OBSOLÈTE` / `OBSOLETE`. |
| Refusal | `core.obsolete_check`, nothing created: `run_task` and `follow_up` (before the quota queue), `launch` (follow-ups, desk messages, start of a queued task: the task fails with the reason), `open_meeting` and its associated projects. |
| Twins | An obsolete project is never chosen as a quota twin (`twins_of`). |
| Replacement | `core.obsolete_successor`: a registered, non-obsolete project whose name appears as a whole word in the reason (longest name wins); both refusal texts then end with "Replacement project: <name>." |
| Desk | `/api/state` flags the project (`machines[].projects[].obsolete: true`, from `obsolete_of`): the meeting form, its associated projects and "+ project" of a meeting never offer it (`liveProjects` in `web/static/win-meeting.js`), nor the "At rest" drawer of the PC card when it has nothing running or recent. `/api/meeting/open` and `/api/meeting/add_project` still refuse it (`by="bureau"`: text for the Director, key `core.projet_obsolete_bureau`, 400). A refusal shows in the form (`.mn-err`, `role=alert`) and as a toast above the form's scrim. Not verified in a browser (Chromium test `test_reunions.Navigateur.test_projet_obsolete_et_refus_visible`, as of 2026-12-20). |
| Caution | `register_project` rewrites `notes`, `permission_mode`, `allowed_tools` and `model` on every call (only `unity`, `obsolete` and `repo` are kept when omitted): pass their current values to change one field. |

## Project note and push target

| Field | Effect on a new session (not on a follow-up: the session already has it) |
|---|---|
| `notes` | Slot `project_notes`: "Note of the project <name> (dispatch registry): <notes>", before the hygiene rule. The text is inserted as a value, never substituted again (`{x}`, `{{y}}` stay as written). |
| `repo` (e.g. `owner/name`; `register_project(repo=…)`, `""` removes it) | Slot `push_check`: before any `git push`, the worker checks `git remote get-url --push <remote>` names it; otherwise it does not push and stops on a `QUESTION:`. An instruction only: no hook is installed on the machines. |

Tests: `tests/test_projet_obsolete.py`.

## Delivered files

Checked by dispatch when it hands over a report (`task_result`, `core.file_check`), with the rule the desk serves by
(`dispatch/filepaths.py`, shared with `web/files.py`). One probe per report (one `ssh` for every `FILE:` line, local
machine read in place), result kept in `meta.json` `file_check` (key: size and mtime of `out.json`): never probed twice.

| `FILE:` line | Effect |
|---|---|
| Relative path, file present under the project's folder (`projects.<name>.path`, the worker's working directory) | Completed: absolute path in the text `task_result` returns, list `core.fichiers_completes` above the report; the desk lists it after the report's other files (`file_check.fixed`, `files.task_extract`: indexes of the others unchanged) |
| Relative path not found there; `..`, forbidden character, UNC path, too long (`invalid`); `%VAR%`, `~`, `$HOME` (`variable`); Windows path for a Linux machine or the reverse; missing; a folder; over `MAX_SIZE` = 500 MB; beyond `MAX_FILES` = 20 | Listed with its reason under `core.fichiers_refuses` ("⚠ FILE: lines the desk cannot serve (n)") above the report (never cut by `cut_report`) |
| Path in a secret place | Listed the same way (`core.fichier_sensible`); the desk also resolves the links, then neither copies nor serves it ([guards](guards.md#delivered-files)) |
| Machine unreachable | `core.fichiers_non_verifies` ("FILE: lines not verified: <machine> unreachable"); relative paths listed as not completed, absolute ones not reported; `task_result` never fails on it |

Lines `FILE A:`, `FILE board ABC:`, `FILE before:` / `after:` and `FILE: <path> | <caption>` follow the same table ([decision card](decision-card.md)).

The desk alone never completes a relative path: a task whose report the Producer never reads (`task_result`) keeps its
relative lines unserved. A check left unverified is done again at the next `task_result`. Paths are probed by
chunks of `FILE_PROBE_CHARS` = 2000 characters (an encoded PowerShell command stays under the 8191 characters of `cmd.exe`). Tests: `tests/test_fichier_chemins.py`. Not verified: the probe on a
real Windows PC (PowerShell `Get-Item` loop; shape shared with `files.probe_command`).

## Hygiene

| What | Rule | By |
|---|---|---|
| Scratch files (test scripts, browser profiles, downloads) | In the task's `tmp` folder: left there, the purge takes them. Created elsewhere: deleted at the end of the task (rule 1). Test servers are stopped | worker (injected rule) |
| Worktrees and branches | Deleted after merge; an unmerged branch is kept and named in the report | worker |
| Delivered files (`FILE:` / `FICHIER:`) | `~/.dispatch/outputs/<task_id>/` (`%USERPROFILE%\.dispatch\outputs\<task_id>\` on PCs), deleted 14 days after the newest file | worker + weekly purge |
| Task history | `prompt.txt`, `meta.json`, `exit` kept; 30 days after the end `out.json` shrinks to its `result` line and `err.log` to its last 8 KB | weekly purge |
| Attachments | `~/.dispatch/uploads/` days older than 30 are deleted | desk + purge |
| Free chats | A non-archived chat idle for 30 days is deleted; `work/` is capped at 500 MB | desk (hourly) |
| Temporary files and folders | Only in `<outputs>/<task_id>/tmp/` (rule 7; purged with the task folder after 14 days, the worker deletes nothing there); never at the root of a workspace, of a version-control repository or of the system temp folder | worker |
| Deleting | Rule 8: one simple command per file or folder the task created, full literal path (no variable, wildcard, `~` or `..`), never a folder shared by several tasks. This is a form Claude Code's safety check can read; the check stays the judge: refused = the file stays and is named in the report, never another command. A scratch file with a secret is reported (without the secret), and the secret changed. Files and scripts are created with the Write tool then run with a short command, a deletion is never the end of another command, and a refused command is not retried in another form: in the tasks kept on one host (2026-12-28), 119 of the 127 refusals without a reason hit a command with `rm -r` / `rm -f`. Tried once on 2026-12-24 on a Windows PC in mode `auto`: `rm -r "<full path>"` of a folder inside the task's own folder was accepted; no other case tried | worker |
| Deletion on a PC whose Claude refuses `rm` | `tools/safe-rm/safe-rm.ps1`, only inside `.dispatch\outputs`, the user temp folder and task worktrees (`.claude\worktrees\<name>`); never in or above a Plastic workspace or Unity project; paths resolved (`..`, junctions) first; the PC's Claude settings allow this script only ([tools/safe-rm/README.md](../tools/safe-rm/README.md)) | worker |
| Opening an application on the user's screen | `tools/app-launch/app-launch.ps1 <exe or lnk>`, only an `.exe` (or a shortcut without arguments to one) under a folder of the PC's `projects.json`, no arguments; one-time interactive scheduled task, deleted after; the PC's Claude settings allow this script only, never `schtasks`; Windows workers get the command in their preamble (`app_launch_rule`) ([tools/app-launch/README.md](../tools/app-launch/README.md)) | worker |
| Heavy installs (models, caches) | Reported with size and place, deleted if the lead is dropped | worker |
| Phantom changes after a check-in / commit | Byte-identical or unrelated pending files undone (`workspace_rule`, rule 5) | worker |
| `git stash` | Never (rule 6): the stash is shared by all worktrees of a repository, another session may pop yours; set work aside with a commit on the branch | worker |

The weekly purge (`maestro-hygiene.timer`, Sunday 10:00, `hygiene.py [--dry-run] [--only m1,m2]`) runs on the host
and on each PC (`hygiene_win.ps1` over SSH; an unreachable PC is skipped and its last report kept) and writes
`~/.dispatch/hygiene.json`. An anomaly (total above `MAESTRO_HYGIENE_MAX_GB`, default 20; a folder grown by more
than `MAESTRO_HYGIENE_GROWTH_GB`, default 5; a reachable PC whose report fails) sends a Web Push; otherwise it is silent.
