# Quota caution rule

Parent: [architecture](architecture.md). Related: [configuration](configuration.md) · [events](events.md) ·
[tasks](tasks.md). Code: `dispatch/quota_guard.py`, `dispatch/quota_routing.py` (`quota_route`, `enqueue`,
`start_queued`, `survival_sweep`), `dispatch/events.py` (`quota_alerts`, `queue_pass`). Tests: `tests/test_quota.py`;
decisions and texts, situation by situation: `tests/test_quota_route_table.py`; queue and cut read by another version of the
engine: `tests/test_queue_versions.py`.

Each Claude account has a **level** (green < caution < tight < ceiling) computed per window (5 h and 7 days);
the account level is the worst window. The reference is the **pace target**, the marker on the desk gauge (share
of the window already elapsed). Being under it means headroom. The rule never refuses a task: it launches,
reroutes, or queues.

The **budget calculator** ([quota-budget](quota-budget.md)) adds what an account can still spend in points of
5 h, combining both windows, the velocity and the estimated cost of a task (`extra(name="budget")`); with the
setting `quota_mode` = `budget`, it decides the launch instead of the levels below.

## Data

| Source | Read |
|---|---|
| `~/.dispatch/quota-history.jsonl`, `~/.dispatch/quota.json` (probe every 15 min) | latest point per account and window |
| `tasks/<id>/out.json` modified less than 45 min ago | latest `rate_limit_event` (account = machine of the task) |

A `rate_limit_event` carries no time: it is dated by the last write of `out.json`, so an old reading of a task still
writing looks recent. Which reading counts, per window (`quota_guard.current_reading`, also used by the velocity of
the [budget](quota-budget.md)):

| Case | Reading |
|---|---|
| Readings less than 45 min old of a window still running | the **highest** usage of the window with the latest reset (usage only goes up within a window) |
| Only older ones | **unknown** (never blocking), even if a finished window has a recent point |
| No running window known, recent point whose reset has passed | fresh window (usage 0) |

A usage lowered before its reset is therefore seen once the old readings are 45 min old (or the task that carries one ends). No tokens, no network. Not verified: how often
real task streams carry an old reading.

## Dial on the desk

`dialHtml` (`web/static/pc-gauges.js`), `.dial` (`web/static/app.css`), large (84 px) and small (58 px); outer ring = 5 h,
inner ring = 7 days. Tests: `tests/test_quota_dial.py`.

| Part of a ring | Color |
|---|---|
| Used, up to the pace target | `--o` (5 h), `--v` (7 days); `--r` from 85 % used |
| Used beyond the pace target | `--ahead` (amber) |
| Margin: from the used share to the pace marker | Color of the ring mixed into `--track` (`--margin`: 40 % dark, 36 % light). Same pale color when the used part is red, never a pale red |
| Rest | `--track` |

No margin when the marker is reached or passed, or when there is none (window restarted since the reading, no reset time).

## Bars in the header

`barsHtml` (`web/static/pc-gauges.js`), `.qb` (`web/static/app.css`): [header of the Producer's window](desk-header.md), one bar
per window, same colors and marker as the dial; "+n" = points ahead of the pace; above 95 % the figure is red. Ideal pace, reset and
age of the reading: tooltip. Test: `tests/test_producer_header.py`.

## Roles and thresholds

`config.json` key `quota_accounts` maps an account name to `{"role": "priority"|"secondary", "5h": {...}, "7d": {...}}`
(the role names in the file are the French `prioritaire` / `secondaire`; keys may be a case-insensitive fragment).
Default: the Producer's account (`maestro_account`) is the priority account, the others are secondary. The account of
a machine is its `account` field in `machines` of `~/.dispatch/config.json`, set by `register_machine(…, account)`:
given = that label; omitted = the machine's current label, else the Producer's account while no other machine uses
another one (single subscription; the host, `shell=local`, always gets it), else none; `""` = none.
`set_machine_account(name, account)` changes it alone; `list_projects` shows it. A machine without an account is
**outside the rule** (always launched, never cut; the probe still reads it under the machine name): the case of PCs
registered before this parameter, until `set_machine_account` or a new `register_machine`. Thresholds
are replaceable one by one (`null` = never). Points are percentage points; "ahead" = usage minus pace target.

| Role, window | ceiling | tight | caution |
|---|---|---|---|
| priority, 5 h | usage >= 85 | usage >= 75, or ahead >= 20 | ahead >= 10 |
| priority, 7 d | usage >= 92 | usage >= 87, or ahead >= 20 | ahead >= 10 |
| secondary, 5 h | usage >= 98 | never | never |
| secondary, 7 d | usage >= 98 | ahead >= 20 | ahead >= 10 |

The slope is informative only; there is no projection in the level. With `quota_reserve_mode` = `adaptive`, the
ceiling and near-ceiling of the priority account's 5 h window give way to the
[adaptive reserve](quota-budget.md#adaptive-reserve) (default `fixed`: this table applies as is).

## Effect on task launch

| Account state | `run_task` | `follow_up` |
|---|---|---|
| green or unknown | launched | launched |
| caution, fewer than 2 tasks running on the account | launched with a warning line (prefer cheaper models) | same |
| tight, fewer than 2 running | not started now | launched with a note |
| otherwise (caution or tight with 2+, ceiling) | rerouted to a **twin** project on another account if one can start and its machine answers; else **queued** | **queued** (a follow-up keeps its session, hence its machine) |
| tasks already queued on that account | **queued** behind them (first come, first served) | same |

A pass-through (`quota_override` item in the registry), an unknown quota or an internal error launches the task
with a warning. An account freeze (`freeze` item) is a refusal: it is the owner's decision, not a quota question.
Direct desk messages, meetings, asides and free chats are outside the rule (they still count in the slope), except
under the hard limit below.

## Twins

`config.json` `"twins"` (setting `twins`): groups of interchangeable projects, `[["proj-a", "proj-b"], ...]`.
No implicit rerouting by repository: the same repository is not the same state (stale clone, local branch,
worktree, open editor). A twin whose account is frozen (`freeze` item) is never used, even with a pass-through. The rerouted prompt starts with a rule: fetch, work from the up-to-date remote branch, and
ask a `QUESTION:` without modifying anything if the task depends on work that is not there. `meta.json` records
`rerouted_from` and `reroute_why`.

## Queue

A queued task gets its id at once; `tasks/<id>/queue.json` holds the request and `meta.json` a `queued` block.
State `queued` (listed as active); `cancel_task` removes it, `follow_up` on it is refused. `maestro-events` starts
queued tasks every pass (15 s): oldest first, **at most one per account per pass**, a frozen account waits, and
a task just started is not retried for 180 s. The start runs in its own scope (`systemd-run --user --scope
--unit=maestro-queue-<id>`) so it is neither limited by nor killed with the events service. `"when": "task <id> ended"`
works on queued tasks. The same queue holds tasks waiting for their Unity project ([tasks](tasks.md#one-task-at-a-time-per-unity-project)):
skipped by the pass while the project is held, they do not count as "already queued" for their account. Same rule for a
follow-up whose session is used by a running task (several follow-ups queued on one task): `queued` block with
`"wait": "session"` and `"blocker"`, `tasks` shows `[waiting for the end of task X, same session]`; it starts, as its
own turn, once that task has ended. The desk then shows « ATTEND UNE TÂCHE » and "waiting for task X to end" (`waits_task` of
`/api/state` and of the task, `web/task_view.py` `quota_info`), without the word quota.

## Alerts and hard limit

`maestro-events` sends a Web Push to the owner when an account becomes tight or reaches the ceiling, without
waking the Producer. On the 5-hour **and** 7-day windows of the **Producer's account** a survival mode applies
(`quota_guard.survival`, checked every 30 s by `maestro-events`):

| Window | Block threshold (no new start) | Cut threshold | Settings (`~/.dispatch/config.json`) |
|---|---|---|---|
| 5 h | 90 % | 95 % | `quota_survival_start`, `quota_survival` |
| 7 d | same as 5 h | same as 5 h | `quota_survival_start_7d`, `quota_survival_7d` (absent = value of the 5 h key) |

`0` disables a threshold; the block threshold is never above the cut one. From the block threshold of either window,
new tasks of the account are queued even with a pass-through, and direct messages and meetings are refused; from the
cut threshold, running tasks are cut and requeued (resumption first), then resumed once no window blocks any more
(under the threshold, or after that window's reset). Several windows over a threshold: the cut wins over the block,
then the latest reset.

A cut survives a stop of `maestro-events` at any point (`survival_cut`, `_requeue_cut` in `dispatch/quota_routing.py`):

| Step | Rule |
|---|---|
| Cut recorded | One write of `meta.json`: `cancelled` and `survival_cut`, with the id of the resumption (`requeued`). Mark `survival_due` in the task folder until that resumption is in the queue and the stop on the PC was tried |
| Resumption | Queued at once, before the stop on the PC (up to 60 s) |
| Left unfinished (service killed, disk full…) | Ended by the next check, limit reached or not (`late` of `survival_sweep`, `survival_late` in `events.jsonl`): same id, so never two resumptions, and each unread injected message goes once |
| Service told to stop | No other task nor meeting is begun |
| Killed before the stop on the PC | Tried by that check too, once; not verified, the start of the resumption stops the old worker first ([tasks](tasks.md#old-worker-stopped-before-a-relaunch)) |

An error that lasts (project removed from the registry) is tried again every 30 s and logged once; nobody is notified.

Messages, the refusal and the Web Push name the window (`5h` / `7d`), its usage and its reset;
one push per blocking window. Only a probe younger than 20 min is trusted, per window.

Not verified: the 7-day hard limit on the host with real probes (tested with the fakes of `tests/test_quota.py`,
class `SurvieHebdo`).
