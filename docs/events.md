# Events: `when` subscriptions and the `maestro-events` service

Parent: [architecture](architecture.md). Related: [modules](modules.md) · [quota](quota.md) · [tasks](tasks.md).
Code: `dispatch/events.py`, `units/maestro-events.service.in`. Tests: `tests/test_events.py`,
`tests/test_events_check.py` (`--check`), `tests/test_arret_propre.py` (stop).

An item of the registry `~/maestro/open-loops.json` (`todo` or `open`) can carry a `when` condition (an item that
carries one is never put to sleep; a closed item cited by a `loop <id> …` atom is not archived: [registry](registry.md)). The service
evaluates every condition every 15 s, **without tokens** (it reads files already written by dispatch and the
probes), and notifies when a condition **becomes** true: the Producer by a message pasted into its session, or
the owner by Web Push. `wait-any.sh` remains the wake-up for task ends.

## Item fields

| Field | Values | Default | Role |
|---|---|---|---|
| `when` | atom (text), `{"all": [...]}`, `{"any": [...]}`, `{"not": ...}` (nestable); optional `for` at the top level of an object | none | The condition. Without it nothing is evaluated. |
| `when.for` | `30s`, `5m`, `2h`, `1d` | `0` | The condition must hold this long before firing. |
| `notify` | `maestro`, `push`, `both` | `maestro` (`todo`), `push` (`open`) | Who is told; `push` does not wake the Producer. |
| `until` | `YYYY-MM-DD` | none | Never fired by that date: one "deadline passed" event. |
| `repeat` | duration | absent | Absent: fires once. Otherwise fires again after a false pass and at least this long. |
| `urgent` | boolean | `false` | Ignores grouping and the hourly cap. |
| `label` | short text | derived from `question` | Label in the desk's timeline of deadlines. |

Changing `when`, `until`, `notify` or `repeat` rearms the subscription. An unreadable condition is reported once.

## Atoms

| Atom | True when |
|---|---|
| `task <id> ended` / `done` / `failed` / `question` / `cancelled` / `blocked` | State of the task (`ended` = no longer running; `blocked` = running but waiting for an action of the owner; `interrupted` counts as `failed`). |
| `all idle`, `idle <machine>` | No task running (anywhere, or on that machine). |
| `quiet <machine>` | `idle` and the last 3 probes (within 5 min) show CPU below 15 % and GPU below 10 % (`MAESTRO_EVENTS_QUIET_CPU`). |
| `online <m>` / `offline <m>` | Machine reachable or not (`metrics.json`, probe not older than 180 s). |
| `quota '<account>' 5h\|7d <\|<=\|>\|>= N%` | Usage of the window; the account is an exact name or a unique fragment. |
| `reset '<account>' 5h\|7d` | The window was reset in the last 30 min. |
| `at YYYY-MM-DD [HH:MM]`, `hours A-B`, `days mon,tue,...` | Local clock conditions (`hours 22-6` crosses midnight). |
| `loop <id> closed` | Item `<id>` is `done` or `dropped` (chains promises; unchanged). The explanation names the real status ("fait" / "abandonné"). |
| `loop <id> done` / `loop <id> dropped` | Item `<id>` has exactly that status. `done` never fires on an abandon; `dropped` is for a follow-up planned for the abandon. |
| `session start` | At the next start, resume, compaction or clear of the Producer's session. Always false for the watcher: the `SessionStart` hook lists such items at the top until they are done. |
| `absent <duration>` | The owner has sent no message for that long (automatic messages do not count; unknown if the desk is unreachable or its address not configured). |
| `director at <place>` / `director on <device>` | Provided by the optional `presence` module; false while the module is disabled. |

Three-valued logic: stale (`metrics.json` over 180 s, quota over 45 min) or missing data is **unknown**, and an
`all` containing an unknown does not fire. Example:
`{"all": ["quiet host", "quota main 5h < 80%", "hours 8-23"], "for": "5m"}`.

## Service

| Item | Value |
|---|---|
| Unit | user service, `Restart=always` 30 s, stops for good after 10 starts in 15 min ([failure alerts](install.md#failure-alerts); also when another instance holds the lock), `Nice=10`, `MemoryMax=128M`; a single instance (`flock` on `events/service.lock`). |
| Command | `events.py`; `events.py --check` prints the state of each subscription, the queue, the quota level of each account and the availability of the Producer, writing and sending nothing. |
| Address of the desk with `--check` | Run by hand, it reads the address, Host header, token and instance folder where the service has them: `Environment=` of the user unit and its drop-ins, then its `EnvironmentFile=` (`env/events.env`). A variable already set, even empty, wins. "Desk address not configured": none found; "desk unreachable": the address does not answer, or refuses. |
| Settings | `MAESTRO_EVENTS_BUREAU` (address of the desk; `http://127.0.0.1:8740` in the unit), `MAESTRO_EVENTS_BUREAU_HOST` (Host header sent to it), `MAESTRO_EVENTS_SEND` (`off`: nothing pasted, events kept queued), `MAESTRO_EVENTS_INTERVAL` (15), `_GATHER` (30), `_MAX_WAKES` (6), `_QUIET` (30). |
| Files (`~/.dispatch/events/`) | `state.json` (subscriptions, pending, wakes, quota alerts), `events.jsonl` (journal, 2000 lines), `alive`, `send.lock` (shared with the desk). |
| Registry | Never written; unreadable (mid-write) means the last readable version is used. |
| Other duties | Starts queued tasks ([quota](quota.md#queue)); re-sends unread injected messages of a finished task as a follow-up, in its own unit ([tasks](tasks.md#injecting-a-message-into-a-running-task)); closes a task whose launcher died ([tasks](tasks.md#lost-launcher)); fails a running task whose machine stopped answering, and marks its return ([tasks](tasks.md#unreachable-machine)); Web Push alerts of quota levels ([quota](quota.md#alerts-and-hard-limit)) and of budget projections ([quota-budget](quota-budget.md#alerts)); wakes the Producer when the CI of a branch stays red ([ci-watch](ci-watch.md)). |

### Stop

| SIGTERM arrives | What happens |
|---|---|
| Between two runs | Quits within 0.5 s |
| During the hard limit | The cut of a task in progress ends, no other begins ([quota](quota.md#alerts-and-hard-limit)) |
| During a run | The step in progress ends (message pasted, submitted and seen in the transcript; launch of a queued task…), the steps left are skipped (due again at the next start), `state.json` is written, then it quits |

Duration: a message to the Producer takes 15 s at most; a launch usually a few seconds, 180 s at worst (`START_TIMEOUT`). systemd
kills after 90 s (`TimeoutStopSec`). `state.json` is written after each step that changed it, so a message already sent is not sent
again, and a launch goes on in its own unit. `KillMode=process`: with the default, systemd would also stop the `tmux`
command in progress and leave the text in the input area without Enter.

## Waking the Producer

| Safeguard | Rule |
|---|---|
| Abandoned dependency | A `loop <id> closed` or `loop <id> done` atom of the condition cites an item now `dropped`: one event `dropped` per abandoned id (`dropped_sent` in the subscription), head "action attendue abandonnée", and a line telling the Producer not to run the follow-up as if it were done. Always wakes the Producer (`notify: push` → `both`). If the condition is true at that moment (`closed`), the subscription is consumed (no "condition met" afterwards); if not (`done`, never true now), it stays armed. Not raised for `loop <id> dropped` (the abandon is expected) |
| Re-read before sending | Just before the message, the registry is read again; an item that is `done`, `dropped`, missing or whose `when` changed is dropped. |
| Grouping | One message for all events, 30 s after the first. |
| Cap | 6 wake-ups per sliding hour (except `urgent`); the rest wait. |
| Producer busy | No send while the screen shows an interrupt prompt, while the transcript is mid-turn, or if it moved in the last 30 s (120 s if the owner wrote in the last 10 min). Harness messages do not count as the owner. |
| Input box | No send if the tmux input box holds text (`tmuxscreen.input_text`); a draft is never erased. |
| Menu open | No send while a Claude Code menu or dialog is open on the screen (`/mcp`, `/config`, permission prompt…: footer `esc to go back` / `exit` / `close` / `cancel` below the input area, `dispatch/tmuxscreen.py`). See [architecture](architecture.md#menu-left-open). |
| Desk | No send if the owner typed in the desk's input in the last 120 s, dictates, or a session clean-up is running. An unreachable desk ignores these two points. |
| Channel | Same as the desk: `load-buffer` + `paste-buffer -p` + Enter, verified in the transcript, under `send.lock`; a failure is retried after 5 min. |
| Web Push | `notify: push\|both`, outside `MAESTRO_QUIET_HOURS` (caught up afterwards). |

The pasted message starts with `[event]` (`[événement]` in French; a protocol marker) and says it comes from the watcher, not from the
owner. The text after the marker is English whatever `lang` ([Producer language](i18n.md#producer-language)).
