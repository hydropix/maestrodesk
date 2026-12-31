# Decision card: lines of a report, kinds, corrections, defects

Parent: [registry on the desk](registry-desk.md). Code: `dispatch/filepaths.py` (`lines`, `TAGGED`, `CAPTIONED`),
`dispatch/decision_card.py` (pure: no disk, no network), `web/cards.py` (files known on the host), `web/app.py` `state`,
`web/static/decision-parse.js` `cardOpts`; `dispatch/core.py` (`card_return`, `decision`), `dispatch/events.py` (`card_pass`). Tests:
`tests/test_decision_card.py`, `tests/test_decision_page.py`, `tests/test_card_return.py`.

The leads are told the format (slot `choice_rule` of `prompts/worker/<lang>.md`, first launch of a session). The card is computed,
given to the page (`card` in `/api/state`) and shown as described in [its display](decision-view.md); a report that does not follow
the format is [sent back once](#sent-back-to-the-lead).

## Lines of a report

Keywords in capitals only; the words after `FILE` / `FICHIER` in any case, both languages read whatever `lang`.

| Line | Meaning |
|---|---|
| `A : <label> — <consequence> (recommended)` | option (`(recommandé)`, or a sentence `Recommendation: A`, `I recommend A`, `Recommandation : A`, `Je recommande A`); `(not tried)` / `(non essayé)`, `(no picture)` / `(sans image)` = without a picture, on purpose |
| `FILE A: <path> \| <view>` | view of option A: picture or video the desk plays in place, 3 per option (`MAX_VIEWS`) |
| `FILE board ABC: <path>` (`planche`) | one picture for several options, letters in the order they are drawn |
| `FILE before: <path>`, `FILE after: <path>` (`avant`, `après`) | result to validate |
| `FILE: <path> \| <caption>` | attachment |

- A plain `FILE:` line is read as before (attachments, thumbnails, opening, purge). The files of the new forms are listed after the
  plain and `OPEN:` lines, before the screenshots cited in the text: the index `n` of a file (its address: copies, boxes) does not
  move in a report without them. Same copy, same checks (`file_check`), same `MAX_FILES` = 20.
- A tagged line in a code block is an example: ignored. Written between two options, it does not cut the question (`question_of`, `dispatch/reports.py`).

## Kinds

Deduced, first match: `result` (before **and** after), `views` (two options or more with a view, or a single option), `board`,
`choice`. Everything else stays in the data: what has no place becomes an attachment, a lone "before" or "after" a proof.

## Corrected without asking

| `fixes[].code` | Case |
|---|---|
| `letter_removed` | The label repeats the letter of its button (`A — …`, `A · …`, `A : …`) |
| `relettered` | Every option carries its own written letter, all different, not those of the buttons: the written letter becomes the button's. The answer sent carries it; the picture written on an option of the registry stays on that option |
| `single_picture` | One option only has pictures: `proofs`, above the options (`option` = its letter) |
| `same_picture` | The same file on every option: one board |

## Defects

`defects[]` = `{code, options, message}`, one entry per code, message in `lang` (`card.*` of the catalogues). A defect never
prevents showing the card or answering; a card that cannot be computed is `null` (log `maestro.cards`).

| Code | Case |
|---|---|
| `letters` | Written letters neither the button's nor all different, or a view for a letter without option |
| `unlinked` | Registry item: views of the task that match none of its options (below) |
| `no_picture` | Kind `views`: option without picture nor mention |
| `views_differ` | The view names are not the same from one option to the other |
| `proportions` | More than 5 % apart (`RATIO`), same view of two options, or before / after |
| `board_letters` | Letters of the boards together ≠ letters of the options, or one drawn twice |
| `missing_file` | Path refused, not found, or not completed |
| `no_consequence`, `too_many_options` (> 5), `many_recommended`, `too_many_annexes` (> 4), `no_caption` | As named; `no_caption` counts the attachments without a caption |

What the host knows, without asking a PC (`/api/state` is read every few seconds):

- Missing file: `file_check` of the task (filled when the Producer reads the report, `task_result`), a copy that failed on a missing
  file (until it succeeds), or the file itself on the host.
- Proportions: header of the picture once copied in the cache (first display) or on the host; a video: its thumbnail. Unknown = no
  defect. The EXIF rotation of a JPEG is not read.
- "Same picture" compares paths, not contents.

## Sent back to the lead

`maestro-events` (`card_pass`, each run, one report at a time, in its own unit `maestro-card-<id>`: `events.py --card-return <id>`)
checks each finished report, `decision` (below) too if it comes first. One message (slot `card_return`), a `follow_up` of the same session with the exact list.

| Subject | Rule |
|---|---|
| Sent back for | `no_picture`, `board_letters`, `views_differ`, `proportions`, `missing_file`, `no_consequence`, `too_many_options`, `many_recommended` (`CARD_CODES`). Never for what is corrected alone, nor for `letters`, `too_many_annexes`, `no_caption`, nor a question with fewer than two options |
| Files | `file_check` (existence, on the PC), first 64 KB of the pictures of options, before and after for their size (`probe_heads`, ssh). PC silent, video, vector: not known, no defect |
| Once | `launch` writes `card_due` in the folder of a task whose session was told the format (meta `card_format`, inherited by its continuations). The check renames it to `card_return.json` **before** anything else, then writes there `{ok}`, `{why}` or `{to, faults}`. A crash or a restart after that: no send-back. No `card_due` (older sessions, send-backs): never checked |
| Continuation of a send-back | Task meta `card_return` = id of the first task; inherited when the send-back is cut by the hard limit, fails, or leaves an unread message (`card_lineage`): still the same one, never checked |
| Not sent | Answered (continued, dismissed, mark `t:<id>` of `answered.json`), taken over by a registry item (`task_id`, not `todo`), account frozen, hard limit, quota rule that would queue it, [cost guard](tasks.md#tools-mcp-server-dispatch), PC unreachable: final, `why` in `card_return.json` and `events.jsonl`. Checked again just before the launch |
| On the desk | The send-back stands in for the first question while it runs or is queued, when it asks again, or once somebody answered it: message injected, or continuation other than dispatch's own relaunches (`card_holds`). Failed, cancelled or finished without a question: the first card is shown again, as it is |
| For the Producer | `tasks` and `task_result` of the first task name the send-back to wait for |

## Card filed from the task

`extra(name="decision", arguments={"task_id", "title", "question"?, "id"?})` (`core.decision`; no tool of its own, so no Reconnect).

- `title` → `label`, 40 characters at most; `question`, 300 at most, replaces the words before the options. Longer, or changing what
  is read as options: refused, nothing written.
- The option lines are kept in `question` exactly as the lead wrote them (letters, order, marks); no `options` field, which would
  letter them by position. `recommended` = letter of the report. The files are read from the report through `task_id`, as below.
- Item: `id` given, otherwise the open or dormant item of the task, otherwise a new `q-<task id>`. Refused: item of another task, or
  closed (new question = new id). The other fields of a completed item stay (`chantier`, `asked_at`…).
- Answered on the desk, nothing sent to the lead yet (no continuation, not dismissed): filed again. An item already answered gets `asked_again`
  (time), which changes its fingerprint: the card comes back, even with the same words. Refused while an answer to it still waits in the
  [answer queue](answer-queue.md) (`open_loops.answer_on_its_way`): the Producer reads it first.
- The id of a task that was sent back leads to the send-back; while that one runs, nothing is created.
- Registry written like the daily upkeep (validated, atomic, read again before the write, 3 attempts).

## Registry items

Same checks on the items written by the Producer (`options`, or options in the text of the question). Pictures:
`options[].image` first, then the lines of the report of `task_id`. The Producer may have reordered or rewritten the options, so
a view follows the option with the **same label** (case, Markdown marks and final punctuation ignored; `Red — warm` also reads as
`Red`), whatever its letter, if one option only has it; a board stays one only if its
letters still name the same options. Otherwise: attachments, defect `unlinked`. To keep the pictures of a task: keep its labels.

## Data given to the page

`card` on each task still waiting (`tasks[]`, state `needs_input`, not answered) and each decision of `open_loops[]` (not the things
to do). `question` and `options` are untouched: the fingerprint `dsig` and the answered marks do not change.

```
card = {
  model: "choice" | "views" | "board" | "result",
  recommended: "A" | null,
  options: [{key, label, description, mark: null | "untried" | "no_picture", views: [media]}],
  boards: [media + letters: ["C", "A", "B"]],
  proofs: [media + option | side: "before" | "after"],     above the options
  before: media | null, after: media | null,              both or none
  annexes: [media + option?],
  fixes: [{code, options}], defects: [{code, options, message}]
}
media = {task, n | null, name, …} -> /api/file?task=&n=    or {loop, i, …} -> /api/loop/image?id=&i=
        + kind: "image" | "video" | "other", ext, caption, w?, h?, missing?: true
```

`n: null` = file that cannot be served (always `missing`). `loop`: picture of the registry; neither its path nor its name reaches
the browser.

## Not verified

- In a browser: corrected letters on a real card, tagged lines hidden in the report window.
- A real send-back to a lead on a PC: its effect on the report, the unit `maestro-card-<id>`, `probe_heads` through a real `ssh` (the
  PowerShell command was run on a Windows PC, the `sh` one on Linux).
- Copy from a real PC of a file cited by a tagged line; proportions of a video from its thumbnail.
