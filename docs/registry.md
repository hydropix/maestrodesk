# Registry upkeep, dormant items, always-read memory

Parent: [architecture](architecture.md). Code: `dispatch/registry_upkeep.py`, `dispatch/memory_watch.py`; desk:
`web/registry_view.py` (`memory_curve`), `web/journal.py`, `web/static/win-memory.js` (Memory window). Tests:
`tests/test_registry_upkeep.py`. Registry format: [architecture](architecture.md#data-on-the-host); `when`
conditions: [events](events.md).

Two scripts without tokens, meant to run once a day (scheduled by the installation, see [Installing](#installing)):
the registry stops growing, and the size of what the Producer reads at every start is tracked.

## Registry upkeep (`registry_upkeep.py`)

| Step | Rule |
|---|---|
| Archive | `done` / `dropped` → `<memory>/archive/open-loops-<year>.json` (JSON list, extended, field `archived` = date; exact duplicate ignored); **except** when a `when` condition of a remaining item (`open`, `todo`, `dormant`) contains `loop <id> closed`, `done` or `dropped` (a missing id makes the condition unknown in `events.py`): archived at the run after the citing item closes |
| Sleep | `open` → `dormant` + `dormant_at` when ≥ 10 days (`MAESTRO_DORMANT_DAYS`) since the latest of `asked_at`, `date`, `woken_at`, **and** already reminded by the Producer (`last_reminded` readable; Web Push reminders of `loops_reminder.py` do not count). Content kept as is |
| Never put to sleep | `keep: true` (security or must-not-fade decision, set by the Producer), `urgent`, `until`, `when` (subscription: `events.subscriptions` reads only `open` / `todo`), `freeze`, `quota_override`, `constraint`; a `task_id` whose task still waits (`core.state_of` = `running` — blocked included —, `queued`, `needs_input` not dismissed; unreadable state = waits); `todo` (promised actions: never) |
| Wake | The Producer (or the user through it) sets `status: "open"` back; at the next run, `dormant_at` still present → removed, `woken_at` = today: the 10-day delay starts again |
| Long history | `historique` (text) of an `open` / `todo` item over 3000 characters (`MAESTRO_HISTORY_MAX`, `0` = off; the desk shows the first 4000, so an over-long one hides its newest steps): oldest steps moved to the archive of the year, one record per step `{"history_of": <id>, "n": <position from 1>, "step", "archived"}`. The newest stay (up to half the limit, at least the last one, never cut) after a mark `[+12 (… 2026-12-10) → memory/archive, history_of: <id>]`: steps moved so far, last date among them. The mark stays when the item is archived: whole history = records `history_of` sorted by `n`, then the item's `historique`. No `id` nor date in the records: the journal skips them |
| Promises without a trigger | Reported, never changed: `todo` without `when`, last activity (latest of `asked_at`, `date`, `woken_at`, `last_reminded`) more than 7 days ago (`MAESTRO_STALE_DAYS`, `0` = off). Missing, free-text or future date = ignored; no readable date = reported as `undated`, after the dated ones. Left out: `constraint`, `freeze`, `quota_override`. Not left out: `keep`, `urgent`, `until` (wake nobody by themselves), a linked task. Shown: next table |
| Writing | Archive first (read back and compared; failure → registry untouched, exit 1), then registry; temporary file + `fsync` + `os.replace`, `.bak` = previous version (registry and archive), permissions kept (new archive: 644), JSON validated again (rules of `check-loops.sh`); registry changed between read and write (the Producer writes without a lock) → everything redone, 3 attempts, then refusal (exit 1) |
| Duplicate id | Exact copy (same JSON, keys sorted) → merged: first kept, `ALERT: duplicate id …` printed, registry rewritten. Different contents → the upkeep refuses to write (exit 1, both item numbers named: keep one, run again); `--dry-run` and `--week` only print `WARNING: …` and read the first one. Origin: a write that bypassed the Edit/Write check (Bash/python `json.dump`), now also checked after Bash (`check-loops.sh`, [architecture](architecture.md)) |
| Refusal | Registry or archive unreadable / invalid → nothing written, message on stderr, exit 1 |

Where the Producer sees the promises without a trigger (one line: count, undated count, ids and days, oldest first):

| Place | Bound |
|---|---|
| `SessionStart` hook (`open-loops.sh`), before "Other registry items"; computed live by `registry_upkeep.stale`, skipped if dispatch lacks it | 600 bytes, then "+ n more" |
| `~/maestro/session-context.md` | Whole list |
| Output of the daily run (its log) and `--dry-run` | 600 bytes |
| `--week` (weekly consolidation) | 2000 bytes |

The hook runs in the Producer's environment and the upkeep in cron's: set `MAESTRO_STALE_DAYS` in both, or in neither.

Commands (`~/dispatch/.venv/bin/python ~/dispatch/registry_upkeep.py …`): no option = upkeep; `--dry-run` = list
of what would be done (archived items included), nothing written; the archive of the year is read and checked too
(an unreadable archive is refused now rather than at the first real run); `--week` = items put to sleep in the last
7 days (one line: date, id, project, asked on, question) + total dormant + promises without a trigger, nothing written — read by the weekly
consolidation ([producer prompt](../prompts/producer.md), section 6). Output: plain English (operator output).

Paths: registry `MAESTRO_OPEN_LOOPS` (default `~/maestro/open-loops.json`); memory `MAESTRO_MEMORY` (default
`<MAESTRO_TRANSCRIPTS>/memory`, as the desk); tasks `DISPATCH_HOME`.

Effects of `dormant`: out of the pending view (`open_loops.open_items`), reminders (`loops_reminder.py`),
`SessionStart` hook (reads only `open` / `todo`), `maestro-events`; Memory window: collapsed group "Dormant", date
`dormant_at`; desk journal: state `cx`; `check-loops.sh` accepts it. No "Wake" button on the desk: it would be the
first write of the registry by the web server, without a lock shared with the Producer — to wake an item, ask the
Producer.

Archive: not shown by the Memory window (sub-folder); read by the journal (`open-loops-*.json` of
`<memory>/archive/`, ids absent from the live registry).

## Always-read memory (`memory_watch.py`)

| Output (`~/.dispatch/memwatch/`, `MAESTRO_MEMWATCH_DIR`) | Content |
|---|---|
| `snapshots.jsonl` | One line per run (the day's last one counts): `date`, `at`, `{bytes, tokens}` of `claude_md` (`<MAESTRO_DIR>/CLAUDE.md`, default `~/maestro`), `memory_md` (`<memory>/MEMORY.md`), `hook` (output of the `SessionStart` hook `MAESTRO_HOOK`, source `startup`, run with `CLAUDE_PROJECT_DIR` = temporary folder holding a copy of the registry: the Producer's `session-context.md` is never rewritten), `registry`; `active` (`open` + `todo`), `dormant`, `items` |
| `b.jsonl` | Recomputed in full at each run from the transcripts (`MAESTRO_TRANSCRIPTS/*.jsonl`, from `MAESTRO_MEMWATCH_SINCE`, empty = all): one point per first model call after the start of a file, a `compact_boundary` or a `/clear` command; `B` = `input_tokens` + `cache_read_input_tokens` + `cache_creation_input_tokens`; `kind` = `start` / `clear` / `compact` / `resume`; `model`, `entrypoint`, `version`, `hook_tokens` (size of the transcript's `SessionStart` attachment) |
| `curve.html` | Standalone page (SVG, no dependency, light / dark): B by trigger (points), injected files (lines), registry (separate panel: read back summarised by the hook, not injected as is), table of the last snapshot; native tooltip per point |

Estimated tokens = characters / 3.5 (an order of magnitude, not the model's count); B is exact (API usage).
Rules of B: `isSidechain` lines ignored; a message over several entries (same `message.id` in the file, or segment
kept by the compaction) counted once; transcript born from a `/clear` (`derived-from` entry, `via: clear`, as the
hook reads it) or `/clear` command in the file = `clear`; `SessionStart` attachment with no pending marker (resume in
the same file) = `resume`; message already seen in another transcript (copied history, markers included) ignored,
the first new one = `resume`. Reading order: date of the first line, then oldest last activity (the original stops
when the copy takes over). `compact` points: `post_tokens` and `n_tools` (`compactMetadata.postTokens`, number of
`preCompactDiscoveredTools` = deferred tools already loaded).

Options: `--families` (B by trigger × entry point × model: mean, min, max, hook, post, tools; nothing written),
`--png FILE` (same curve as PNG, needs matplotlib, absent from the dispatch venv), `--no-snapshot`, `--note TEXT`.
Labels of the curve come from the catalogues (`mem.*`, language `lang`); command-line output is plain English.

### Curve tab

- `GET /api/memory` → `courbe` = `memory_curve()` (`web/registry_view.py`) = `memory_watch.curve()`: `null` without
  `b.jsonl` nor `snapshots.jsonl` (or dispatch not deployed yet: guarded import), otherwise
  `{summary, html, points, snapshots, last}`; recomputed only when one of the two files changes (`mtime_ns`, size).
- `html` rendered by the server (`memory_watch.chart_body`, same code as `curve.html`): legends, 3 SVG panels (B by
  trigger; injected files; registry), table of the last snapshot; a panel without data = one `mc-empty` line.
  Classes prefixed `mc-`; colours in `app.css` (`.mem-curve`, categorical palette 1-4, dark by default, light under
  `[data-theme="light"]`).
- Desk: tab "Curve" of the Memory window, between "Registry" and "Dictation" (`memCurveHtml`); empty state; footer:
  points, days, last snapshot.

## Pending view on the desk ("To decide", "To do")

Moved to [registry on the desk](registry-desk.md): answered marks (`web/answered.py`), fields `chantier`, `kind: "action"`
+ `steps`, `options[].image`, windows "To decide" and "To do", gallery of images.

## Installing

On the host, as the service user, from an up-to-date clone (order matters):

1. `./deploy.sh dispatch --accord` (`registry_upkeep.py`, `memory_watch.py`, `open_loops.py`, catalogues, prompt
   templates); `open_loops.py` changed → restart `maestro-events` as `deploy.sh` says (`maestro-web`: step 4).
2. Producer prompt rendered with its section 6 (`dormant`, `keep`, upkeep): `MAESTRO_INSTANCE=<instance> python3
   ~/dispatch/prompts.py producer -o ~/maestro/CLAUDE.md` (needs step 1), and `./deploy.sh hook --accord`
   (`check-loops.sh` accepts `dormant`) — both **before** the first upkeep run: otherwise the Producer's first edit of
   the registry after an item went to sleep is refused by the hook, and the Producer does not know the status. The
   hook is read again at each call; the prompt at the next start, `/clear` or compaction.
3. `./deploy.sh web --restart` (`app.py`, `registry_view.py`, `journal.py`, `static/app.js`, `static/app.css`) after step 1: the desk
   imports `memory_watch` and reads the new texts from `~/dispatch/` when it starts.
4. Once: `registry_upkeep.py --dry-run` (read the list; it also checks an existing archive), then
   `memory_watch.py --families`, then `memory_watch.py` (first snapshot: the Curve tab fills).
5. Schedule both once a day, upkeep first (cron line of the service user, or a timer), e.g.
   `0 7 * * * cd ~ && ./dispatch/.venv/bin/python dispatch/registry_upkeep.py >> .dispatch/registry-upkeep.log 2>&1; ./dispatch/.venv/bin/python dispatch/memory_watch.py >> .dispatch/memwatch.log 2>&1`

## Not verified

- Moved histories and promises without a trigger (2026-12-28): tested on invented registries only; the mark has not been
  looked at in the desk's folded history. A code rollback does not bring moved steps back into the registry: copy the
  registry before the first real run.
- Curve tab (2026-12-13): never seen in a browser; tested: `curve()` empty / snapshots only / data, `/api/memory`
  (`courbe`), wiring of `app.js` and `app.css`. Not seen: colours in dark and light themes, phone (5 tabs in the bar),
  narrow width, tooltips, "Dormant" group and "dormant since" date of the Registry tab.
- Everything (2026-12-13): tested on fake registry, archive, tasks and transcripts (`tests/test_registry_upkeep.py`),
  never on a real host; the real transcript format of the Producer (`SessionStart` attachment, `/clear` in the same
  file or not) is assumed from transcripts of a Windows PC.
