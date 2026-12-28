# Decision card: lines of a report, kinds, corrections, defects

Parent: [registry on the desk](registry-desk.md). Code: `dispatch/filepaths.py` (`lines`, `TAGGED`, `CAPTIONED`),
`dispatch/decision_card.py` (pure: no disk, no network), `web/cards.py` (files known on the host), `web/app.py` `state`,
`app.js` `cardOpts`. Tests: `tests/test_decision_card.py`, `tests/test_decision_page.py`.

The card is computed and given to the page (`card` in `/api/state`). As of 2026-12-28 the page only uses its options (letter, label,
recommendation); the workers are not told about the format and nothing is sent back to them.

## Lines of a report

Keywords in capitals only; the words after `FILE` / `FICHIER` in any case, both languages read whatever `lang`.

| Line | Meaning |
|---|---|
| `A : <label> — <consequence> (recommended)` | option (`(recommandé)`); `(not tried)` / `(non essayé)`, `(no picture)` / `(sans image)` = without a picture, on purpose |
| `FILE A: <path> \| <view>` | view of option A: picture or video the desk plays in place, 3 per option (`MAX_VIEWS`) |
| `FILE board ABC: <path>` (`planche`) | one picture for several options, letters in the order they are drawn |
| `FILE before: <path>`, `FILE after: <path>` (`avant`, `après`) | result to validate |
| `FILE: <path> \| <caption>` | attachment |

- A plain `FILE:` line is read as before (attachments, thumbnails, opening, purge). The files of the new forms are listed after the
  plain and `OPEN:` lines, before the screenshots cited in the text: the index `n` of a file (its address: copies, boxes) does not
  move in a report without them. Same copy, same checks (`file_check`), same `MAX_FILES` = 20.
- A tagged line in a code block is an example: ignored. Written between two options, it does not cut the question (`core.question_of`).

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

- In a browser: corrected letters on a real card, whole pictures (`object-fit: contain`), pill under the picture, mention
  "(not tried)" after the description, tagged lines hidden in the report window.
- Copy from a real PC of a file cited by a tagged line; proportions of a video from its thumbnail.
