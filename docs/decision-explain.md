# Decision card: "Explain"

Parent: [registry on the desk](registry-desk.md). Code: `web/explain.py` (`Store`, `waiting`), `web/static/decision-explain.js` (one
global, `DX`), `dispatch/open_loops.py` (`explanations_of`, `explanations_problems`), `web/app.py` (`hand_over`), `web/registry_view.py`
(`explain_card`, `explanation_seen`). Tests: `tests/test_decision_explain.py`.

The user asks for more about a choice without answering it. The card stays in "To decide", with its choices. Free words
("Other…") are another thing: an answer, [kept on the card](registry-desk.md#free-answer).

## On the card

| Part | Behaviour |
|---|---|
| Button "Explain" | Next to "Other…" ("Answer…" on a question without options), PC and phone; under "Other…" in a block of a chantier. Not on things to do, nor in tickets |
| Field | Typed or dictated, with attachments; sent empty = "Give me more details." One field at a time: it closes "Other…", whose text is kept. Text kept across a refresh and a reload like the one of "Other…" ([display](decision-view.md#rules)) |
| After the send | "Explanation requested", time and question, above the choices and on the row of the list; same thing on every screen |
| Answer of the Producer | Last explanation above the choices (Markdown), with its question; the ones before folded ("Earlier exchanges (n)"); "Explanation requested" goes |
| Novelty | "New explanation" on the card and its row, dot after the counter "Waiting (n)"; over, on every screen, at the first press in the window (or on the phone) with the card in sight. Nothing opens nor makes a sound |

## Message received by the Producer

Through the [answer queue](answer-queue.md), one per turn, marker `explain` first ([markers](i18n.md#protocol-markers)), after
`[voice]` when dictated; texts in the language of the desk (`ui.dx_msg`):

```
[explanation requested] This is not an answer: nothing is decided.
Item: <registry id> (<project>)          or: none, question of the task not in the registry yet (<project>)
Task: <task id>                          or: none
Request: <question>
```

It never has the form of an answer ("Pending decision …", "Answer to the question of task …").

## Field `explanations` of the registry

Written by the Producer in the item, oldest first; the item stays `open`, nothing else changes:

```json
"explanations": [{"question": "<the request, copied>", "answer": "<Markdown>", "at": "YYYY-MM-DD HH:MM"}]
```

| Subject | Rule |
|---|---|
| Limits | the last 20, 4000 characters each; an entry without `answer` is not shown: `check-loops.sh` tells the Producer at once |
| Fingerprint | not part of `dsig`: the card is neither asked again nor moved |
| Question of a task not filed yet | filed first (`extra(name="decision")`), then answered in the item: the request follows the task into it |

## Requests that wait (`explain.json`)

Next to `layout.json`, like `answered.json`: `{version, items: {key: {at, asks: [{q, at, after}], seen}}}`; `after` = fingerprint of
the last explanation when the request left. `/api/state` adds to each open decision `asks` (`[{q, at}]` still waiting), `explained`
(fingerprint of an explanation nobody has seen yet, else `null`) and `explanations`; `asks` on the task questions.

- `POST /api/send` with `explain: {key, q}` (no `answer`): queued, then kept as a request. Closed item, empty question: 400, nothing sent.
  File not writable: the message leaves all the same, only the mark is missing (journal of `maestro-web`).
- `POST /api/decision/explained {key, sig}`: seen.
- A request is settled by an explanation added since that repeats its question, the question of a later request, or none of the
  questions asked (reworded). Only an explanation that repeats an earlier question leaves it waiting.
- Pruning at each write: items no longer open, 60 days, 500 entries, 10 requests per card.

Out loud ([module `speak`](../modules/speak/reply.md)), what is said stays an answer, never a request.

## Not verified

- With a real Producer: the message read as a request, the field filled, on a real desk and a real phone.
