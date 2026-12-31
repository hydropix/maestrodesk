# Decision card: display ("big view")

Parent: [decision card](decision-card.md). Code: `web/static/decision-view.js` (one global, `BV`), `web/static/decisions-chat.js` (`cardHtml`,
`renderQuestions`), `web/static/win-decide.js` (`adBlockHtml`, `renderAd`), `web/static/decision-parse.js` (`optRun`), `web/static/app.css` (`bv-*`). Tests: `tests/test_decision_view.py`,
`tests/test_decisions.py`, `tests/test_chantiers_ui.py`.

Same HTML in the "To decide" window (PC, `ad`, 1240 × 780, list 270 px) and in the phone panel `decision`.

## Card

| Part | Content |
|---|---|
| Head | title, `project · asked … · report` (opens the task window), Dismiss |
| Question | 78 characters wide at most; a long one scrolls in its own zone on a PC |
| Banner | one sentence from `defects`, always ending with "you can answer all the same". Not repeated there, as they only concern the author of the report: options without consequence, too many options or views, files without a caption |
| Notes | last explanation, requests that wait (["Explain"](decision-explain.md)), [free answer](registry-desk.md#free-answer) sent; above the banner |
| Pictures and options | by `model`, below |
| See also | captioned attachments (thumbnails), then the files without a caption, folded behind their count. A report without any tagged line keeps its [strip of tiles](registry-desk.md#visuals-of-a-decision) |
| Foot | always visible: "Your choice: A · label", "Explain", "Other…", "Validate this choice" |

| `model` | Layout |
|---|---|
| `views` | stage on the left, options on the right (1.42 : 1, options 290 px at least); view selector under the stage; options marked untried or without picture apart, under "No picture" |
| `choice` | options over the whole width |
| `board` | board once, whole, on the left; options on the right |
| `result` | before and after side by side (one below the other on a phone), options below |

## Rules

| Subject | Rule |
|---|---|
| Choice | a click on an option selects it and shows its picture; only "Validate this choice" sends, with the same text as before. The recommended option is selected at the start; without a recommendation the first one is shown and a click is needed. Yes / No and "Follow the recommendation" (question without options) still answer in one click |
| Same place, same size | one cell per option and view, all in one stage whose proportions come from all the pictures (from 1 : 1 to 2.6 : 1); a picture is always whole (`object-fit: contain`). PC: height limited to 460 px or 38 % of the width of the pane, so that "Enlarge" and the views stay in sight |
| View | matched by caption between options, by position when the captions differ; kept when the option changes. Videos: the moment is kept if the durations differ by less than 0.3 s |
| Enlarge | viewer of the desk (`lbOpen`): ‹ › goes through the same view of every option |
| Picture that does not come | 202 (copy from the PC in progress): asked again every 3 s; otherwise the reason and "Retry", which asks with `&check=1&retry=1`: the host forgets the failure it keeps 60 s (`FAIL_TTL`) and copies again |
| "Loading…" | until the picture, the thumbnail of a video or the video being played is there (`waits`). A thumbnail made while the first copy is still running (202) is tried again every 3 s, 15 min at most |
| HTML board | shown whole under a 48 px band that carries its name and "Enlarge the board" |
| Kept across refresh and reload | choice, view, texts of "Other…" and "Explain", moment of a video: `localStorage` `maestro.dec-drafts`, 14 days, 80 questions, dropped once answered. Another question under the same id: only the texts are kept |
| Chantier block | same stage and rows as soon as the decision has pictures, otherwise radios; the answers still leave together |
| Several questions in one item | former sections, sent together |
| Phone | list, then one card ("‹ To decide", "1 of 4"; opened at once when there is only one); after an answer, the next one; thumbnails 92 px, 16 : 9 |
| Accessibility | options and views are buttons with `aria-pressed`, in named groups |

Rendering: `domPatch` compares by position. Every part of the card has its `.bv-slot` and every option × view its cell, even empty;
never render one of them conditionally ([pitfalls](pitfalls.md)).

## Options written in another order

`optRun` (`decision-parse.js`) and `_run` (`dispatch/decision_card.py`), same rule: consecutive option lines are a list when their letters are
exactly A, B, C… (or 1, 2, 3…) in any order. Letters and order of the text are kept. With a letter missing or repeated, the line stays in the text and the reading starts again at the
next line (`B, B, A`: options B and A, the first B in the text).

## Not verified

- On a real desk and a real phone: only Chromium in the CI. To look at: pictures copied from a PC for the first time (wait, retry),
  switching between two real videos (moment kept), safe area under the foot of an installed app, screen reader.
