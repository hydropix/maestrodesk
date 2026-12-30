# Quota budget calculator

Parent: [quota](quota.md). Related: [configuration](configuration.md) · [events](events.md). Code:
`dispatch/quota_budget.py`, `dispatch/quota_routing.py` (`budget`, `quota_route`, `running_specs`), `dispatch/events.py`
(`budget_alerts`). Tests: `tests/test_quota_budget.py`, `tests/test_quota.py` (class `BudgetMode`).

How much an account can still spend, in **points of its 5 h window**, combining both windows. Pure computation: no
token, no network; missing data gives "unknown", never a refusal. The levels of [quota](quota.md) stay; the hard
limit, freezes, overrides and the first-come queue apply in both modes.

## Budget of an account

| Term | Value |
|---|---|
| `cap5`, `cap7` | priority account: block thresholds of the hard limit (`quota_survival_start`, `quota_survival_start_7d`; `0` → 100); secondary: ceiling of its level rule (98 / 98) |
| `reserve` | priority account: `quota_producer_reserve` points of 5 h kept for the Producer (default 5), or the [adaptive reserve](#adaptive-reserve); secondary: 0 |
| `room5` | `cap5 − reserve − used5`; adaptive: `min(cap5, 100 − reserve) − used5` |
| `windows_left` | 5 h windows that start before the weekly reset: `ceil((reset7 − reset5) / 5 h)`, 0 if the weekly reset comes first |
| `room7` | `(cap7 − used7) / r_high`, the weekly room in 5 h points |
| `now` | `min(room5, room7)`: spendable before the 5 h reset; `limit_now` = the smaller term (`5h` or `7d`) |
| `total` | `min(room5 + windows_left × (cap5 − reserve), room7)`: spendable before the weekly reset; `limit_total` |
| `committed` | ½ × estimated cost of each running task of the account |
| `available` | `now − committed`: what a new task can use |
| `velocity` | 5 h points per minute: highest slope over the last 30 and 90 min of the current window |
| `proj5` | 5 h usage at its reset if the velocity holds |
| `proj7_5h`, `proj7` | weekly usage at the end of the current 5 h window; at the weekly reset (every window saturated at most) |

Usage and resets come from the same points as the levels (`quota-history.jsonl`, `quota.json`, task streams; a
point older than 45 min = unknown).

## Ratio weekly / 5 h (r)

| Source | Rule |
|---|---|
| `quota_accounts.<account>.week_ratio` in `~/.dispatch/config.json` | fixed for that account |
| learnt | 5 h windows of the account in `quota-history.jsonl` (same `resetsAt` within 15 min) whose 5 h usage moved by ≥ 20 points inside one weekly window, started after `quota_accounts.<account>.plan_since` (date `YYYY-MM-DD` or epoch: set it when the plan changes); the 12 most recent; needs 3. `r = Σ Δ7d / Σ Δ5h`; `r_high = max(r, P75 of the windows)` |
| default | setting `quota_week_ratio` (0.11, measured on two accounts in 2026-12); `r_high = 1.1 × r` |

The tool says which source is used and on how many windows. `rate_limit_info` exposes only `five_hour` and
`seven_day` (as of 2026-12-16): the model's weight shows up in the task costs, not in r.

## Cost of a task

| Step | Rule |
|---|---|
| Own cost of a task | `total_cost_usd` of the `result` line of `out.json`, minus the parent's when it is the same session (cumulative over a session); finished tasks of the last 21 days; family (`fable`, `opus`, `sonnet`, `haiku`) from `meta.json` `model`, else the `init` event; effort from `meta.json` (default `medium`) |
| $ → 5 h points, per account | least squares `Δ5h = a·$ + b·hours` over the intervals between two probes of one window (≤ 30 min); `$` = cost of the account's tasks spread over their duration; `b` = spending outside tasks (Producer, meetings, desk). Fewer than 12 intervals: `a = ΣΔ5h / Σ$` (upper bound, marked rough) |
| Estimate | P80 of the $ costs of the most precise class with ≥ 5 tasks (`family|effort|project`, `family|effort`, `family`) × `a` when `a` is learnt (a rough `a` is not used); else default points: fable 12, opus 8, sonnet 3, haiku 1, unknown 8 (`quota_task_points` in `config.json`, e.g. `{"sonnet": 4}`) |

Learnt values are cached in `~/.dispatch/quota-learn.json` (`at`, `ratios`, `conv`, `usd`), recomputed when older
than 15 min. Deleting it is harmless.

## Decision (`quota_route`)

Setting `quota_mode`: `levels` (default) or `budget`.

| Mode | Effect |
|---|---|
| `levels` | Levels decide ([quota](quota.md#effect-on-task-launch)); a non-green account adds the line `Budget <account>: N pts of 5 h until HH:MM (limiting factor: …)` to the note |
| `budget`, budget known | The task's estimated cost (its model, else the project's; its effort; its project) must fit: its 5 h part, capped at one window (`cap5 − reserve`, so a task estimated above a whole window starts once the window is empty and nothing is committed), ≤ `room5 − committed`, and the whole cost ≤ `room7 − committed` (strict: it waits for the weekly reset); launched with the budget line; else rerouted to a twin whose account fits, else queued with `budget too small: …`; if Sonnet would fit, the note suggests cancelling and relaunching with `model="sonnet"` (the model is never changed by dispatch). Replaces the levels and the 2-task cap of caution. A follow-up follows the same test and is never rerouted |
| `budget`, budget unknown | Levels decide |

The queue pass (`maestro-events`) uses the model and effort of `queue.json`: a queued task starts when its cost fits.

## Adaptive reserve

Setting `quota_reserve_mode`: `fixed` (default) or `adaptive` (Director 2026-12-20: a fixed 15 % blocks tasks 15 min
before the reset, when the Producer can no longer spend it). Priority account, 5 h window only. Code:
`producer_spans`, `producer_need`, `producer_reserve`, `cost_before_reset` in `dispatch/quota_budget.py`.

| Term | Rule |
|---|---|
| Measure | spans of 15, 30, 60, 120, 240 min (no 300 min span fits inside one 5 h window) of `quota-history.jsonl` (`quota_reserve_days`, 14): two probes of one 5 h window, the second the first one ≥ S later and ≤ 1.5 S later; value = Δ5h − `a`·$ of the tasks over the span (learnt `a`; without it, only spans no task overlaps), brought back to S, ≥ 0 |
| Curve | per span, P`quota_reserve_pct` (90) of the values, cached in `quota-learn.json` (`reserve`); a span with fewer than 20 values takes 0.05 pts/min × S (15 pts per 5 h, what the fixed ceiling assumes); non-decreasing, linear between spans, proportional under 15 min and beyond 240 min |
| Reserve `R(T)` | `max(floor, min(max, curve(T) + 2))`, T = minutes until the 5 h reset (≤ 300); `quota_reserve_floor` 4, `quota_reserve_max` 15; margin 2 = probe every 15 min and 1 % rounding |
| Task share `C_T` | estimated cost × `min(1, T / duration)`; duration = median of the family's finished tasks (≥ 5), else 45 min; the rest falls on the next window |
| Test | `used5 + committed + C_T + R(T) ≤ 100` and `used5 + committed + C_T ≤ cap5` (block threshold, 90) |
| Levels mode | a 5 h level set by the ceiling (85) or near-ceiling (75) is replaced by this test; if it passes, the window keeps the level of its lead over the goal alone (`quota_guard.ahead_level`: caution / tight at +10 / +20); the 7 d window, the queue, the hard limit and overrides are unchanged |
| Budget mode | `reserve = R(T)`, `room5 = min(cap5, 100 − R(T)) − used5`, later windows `min(cap5, 100 − R(300))`, 5 h part of a task = `C_T`; weekly part unchanged |
| Display | the `budget` tool gives the reserve until the reset, its state (active / off), the curve and its source (learnt / partly learnt / default) in both modes: read it before switching to `adaptive` |

Example (20/12): 77 %, reset in 15 min, Opus 8 pts over 45 min: `R` = 4 (floor), `C_T` ≈ 2.7, 77 + 2.7 + 4 ≤ 100
→ starts (fixed: tight, queued). 82 % with 3 h left: `R` = 11 (default curve), room 89 − 82 = 7 < 8 → queued.

## Tool

`extra(name="budget", arguments={...})`, all optional: `account` (fragment), `project` (its account; class
of cost), `model`, `effort`. Per account: spendable points before the 5 h reset (≈ weekly %), limiting factor,
usage and limits, reserve, ratio and its source, total before the weekly reset with the windows left, committed
load, velocity and projections; with `model` / `effort` / `project`: estimated cost (P80, source) and whether it
fits now, Sonnet alternative. Last line: the current `quota_mode`.

## Alerts

`maestro-events` (`budget_alerts`, every 60 s): Web Push to the owner when, at the current velocity, a window of the
Producer's account would cross its limit while still under it: `proj5 ≥ cap5`, or `proj7_5h ≥ cap7`. Once per
window and 5 h window; quiet hours: pushed back. Never wakes the Producer. In `quota_mode=budget`, these replace the
level alerts (tight / ceiling) of the Producer's account; secondary accounts keep their level alerts.

## Not verified

- On the host with real probes and tasks: learnt r, conversion `a` / `b`, P80 costs, projection alerts (tested with
  the fakes of the tests only).
- Adaptive reserve: the curve learnt from the host's real probes, and the defaults (floor 4, P90, 14 days, 0.05
  pts/min); to read with `extra(name="budget")` for a few days before `quota_reserve_mode=adaptive`.
- Default task points and `quota_week_ratio` = 0.11: first values, to compare with `extra(name="budget")` in
  `levels` mode before switching to `budget`.
