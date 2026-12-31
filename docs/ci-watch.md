# CI watch: a branch that stays red on GitHub

Parent: [events](events.md). Code: `dispatch/ci_watch.py`, a step of `maestro-events` (`events.py`, `tick`). Tests:
`tests/test_ci_watch.py` (fake GitHub). Off by default, no token of a model, no GitHub account.

The watcher asks GitHub for the latest runs of the pushes on one branch and wakes the Producer once when that branch stays red.

## Settings

| Key ([configuration](configuration.md#settings)) | Default | Role |
|---|---|---|
| `ci_watch` | empty = off | `owner/name` (branch `main`) or `owner/name@branch`. Public repository |
| `ci_watch_minutes` | `10` | Between two requests, 5 at least |
| `ci_watch_red_minutes` | `20` | Red for this long before the alert: time for whoever pushed to repair it |

Read at each run: a change in the `config.json` of the instance needs no restart.

## States

For each workflow, the latest run that says something decides; then, over all workflows, the first line that applies:

| State | When | Effect |
|---|---|---|
| `pending` | A run has not ended (after 6 h it is ignored and the one before decides) | Nothing. An alert not delivered yet is withdrawn |
| `red` | `failure`, `timed_out`, `startup_failure` | Alert once `ci_watch_red_minutes` have passed since the first red of the episode |
| `green` | `success` everywhere | Ends the episode. An alert not delivered yet is withdrawn |
| `unknown` | No answer (network, 403 / 429, 404, 5xx, unreadable), or no run that says something | Never an alert. The episode stays as it was |

- `cancelled`, `skipped`, `neutral`, `action_required`, `stale` say nothing: the run before decides.
- One alert per episode, whatever the number of red commits; the next one needs a green in between.
- The alert follows the rules of [waking the Producer](events.md#waking-the-producer) (idle, grouped, hourly cap). It gives the
  repository, the workflow, the commit and the address of the run, never a text of the commit.
- 403 / 429: next request at the time GitHub gives, one hour later at most.

## Where to see it

`events.py --check` prints the last state without asking GitHub (`CI owner/name@main: unknown since … (reason; last known: green)`).
Each change of state is a line `ci` of `~/.dispatch/events/events.jsonl`; the detail is `ci` in `state.json`.

## Limits

- Only the pushes on the branch watched: a red on another branch is not seen
  ([hook before every push](../CONTRIBUTING.md#before-every-push)). A run started by hand or by a timer does not count; "Re-run" does.
- GitHub sends its own failure e-mail at once: the alert comes later, by design.
- A steady flow of pushes keeps the state `pending`, so the alert waits for the first moment without a run in progress.
- An alert held because the Producer is busy can be out of date by one interval.
- A workflow deleted or renamed while red counts until its run leaves the last 20.
- Without authentication GitHub allows 60 requests per hour and address, shared with the [update check](update-check.md);
  a private repository answers 404 (`unknown`).

## Not verified

On a real installation: a real red of a real repository, delivered in the Producer's session. The real answer of GitHub was read
once by the code, on a green branch (2027-01-01).
