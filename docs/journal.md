Parent: [architecture.md](architecture.md).

# Journal window

Day summary of the desk: days, figures of the day, events. Page `web/static/win-journal.js`, data
`GET /api/journal?day=&q=` (`web/journal.py`, which lists its sources in its header), computed on read, no tokens.

## Fourteen days: the Producer beside the tasks

A band under the figures of the day: one column per day, tasks above and the Producer below, the Producer's share in
percent under each column, and for the selected day its amount, its share and the usual one. A click on a column selects
the day. Amounts are API equivalent dollars, like the tasks' (a Max plan bills none of them).

| Point | Rule |
|---|---|
| Files | `MAESTRO_TRANSCRIPTS`: `<session>.jsonl` and `<session>/subagents/**/*.jsonl`. A session whose id is a task's is left out (its cost is the task's) |
| One response | Written about three times: counted once per message id, across files too, with its largest output |
| Day | Local date of the first line of the response |
| Price | The table of `dispatch/token_usage.py` (`INPUT_PRICE` by model family, `TOKEN_WEIGHT`); unknown model: Opus |
| Reading | `web/producer_usage.py`, a thread of its own: a request waits 0.25 s at most. Only what was appended is read again. During the first reading the band says so and the page asks again every 2 s |
| Kept | Nothing on disk: a restart of the desk reads the transcripts again. A file not written for 45 days is not read, a day further back has no figure |
| Tasks | The journal's own: cost of a task at the day it started |
| Share | Producer / (Producer + tasks). No spending, or no figure: "—" |
| Usual | Median share of the 7 days before the selected one, today never counted; absent under 3 days |
| Day in progress | A task running or queued has no cost yet: the share is too high, the band says it |
| Window | The 14 days ending today; a selected day further back becomes the last column |
| Hidden | When a machine is chosen (the Producer has none) and during a search |

A day before the oldest response read has no Producer figure, its tasks still show. Claude Code deletes old transcripts
(`cleanupPeriodDays`, 30 days by default): after a restart of the desk the days older than that have no figure.
An unreadable transcript is named in the footer of the window (`producer_usage`), the others are counted.

## Not verified

- On a real host: the first reading with the Producer's own transcripts, and its sub-agents' folders there (timed on a
  PC's transcripts only, 2026-12-31: 1.4 GB in 3.8 s).
