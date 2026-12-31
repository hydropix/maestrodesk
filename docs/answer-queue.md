# Answers to decision cards: one per turn

Parent: [registry on the desk](registry-desk.md)

`web/answer_queue.py` (`Queue`), `web/app.py` (`AnswerPort`, `hand_over`, `answers_loop`). The user often answers several
cards in a row, on unrelated subjects. Pasted at once, the answers were absorbed by Claude Code in the middle of the turn in
progress, next to a tool result, several together. They now wait on the host; the Producer receives one, does its turn, then
receives the next.

## What goes through the queue

| Message | Path |
|---|---|
| Answer to a card of "To decide", PC or phone (`qSend`), and the batch of a workstream, still **one** message (`adSend`) | `POST /api/send` with `answer: true` → queue. `cards: [{key, sig}]`: refused (400, `sent: false`) when one of them already has an answer given elsewhere (`at`: [free answer](registry-desk.md#free-answer) the page knows of); `ANSWER_LOCK` |
| Request for an explanation (["Explain"](decision-explain.md)), not an answer | `explain: {key, q}` without `answer` → same queue, one turn of its own; the card is not marked answered |
| Answer given out loud ([module `speak`](../modules/speak/reply.md)) | Same queue, same line, plus the note `[spoken answer, …]`; the module marks the card under the same lock |
| Chat (typed or dictated), "To do" (done, dropped, question), quotes, message without the flag (older page) | At once, as before: it may join the turn in progress, and never waits behind the answers |

`/api/send` replies once the answer is **on disk**, even with the Producer stopped; not writable = 503 `sent: false`, the card
comes back. On the desk nothing changes: the card is answered at once, the message is in the conversation "queued" (`chat[]` of
`/api/state`, `queued: true`), now on every browser and after a reload. `/api/send/check` also looks in the queue.

## When an answer leaves

Pass every second, one thread; first in, first out. All of these, for `QUIET` = 3 s, then read again under the terminal lock just
before the first key:

- turn over in the transcript, nothing queued at Claude Code, no "esc to interrupt" on the screen;
- input area of the terminal readable and empty (a text typed there is neither erased nor sent).

| Situation | What happens |
|---|---|
| Producer stopped, menu open | Waits, without limit: nothing could be received. The answer is kept and shown "queued" |
| End of the turn never seen, text left at the terminal, screen unreadable | After `LIMIT` = 30 min **at the head of the queue**, that answer alone is sent the way chat messages are (input area cleared; joins the turn if there is one). The next one has its own 30 min |
| Turn cut without a trace | The transcript counts as at rest after 10 min without a line (`Transcript.snapshot`): normal delivery, unless the screen still shows a turn |
| Cleanup requested or due ([session cleanup](session-cleanup.md)) | It starts after the answers |
| Cleanup already started (handoff instruction, note, `/clear`, recovery) | The answers wait and go to the new session, or to the same one if the cleanup is given up |

30 min: longer than an ordinary turn, so that a real one is not cut into; short enough for an answer not to be forgotten.

## Neither lost nor sent twice

`answer-queue.json` next to `layout.json` (same folders, atomic, newest copy read, unreadable file set aside as `.bad-<time>`).
Each entry holds the final text (frames and notes of the modules included). `try` (transcript, position, time) is saved **before**
the keys; the entry is removed only once seen in the transcript, or in the one that appeared since the keys (`taken` in
`web/producer_tmux.py`: a session just started writes its first message in a new file), for chat messages too.

| After a restart of the desk or a failed delivery | Done |
|---|---|
| Answer in that transcript after that position, or in a newer one | Removed, not sent again |
| No trace for `GRACE` = 20 s | Our paste erased if it is alone in the input area, then normal delivery |
| `TRIES` = 2 attempts without a trace (taken but not recognised, after an update of Claude Code for instance) | `LIMIT` between two attempts instead of `GRACE`; the next answers wait behind. Log of `maestro-web`: `answer queue: not delivered, kept` |

The same text sent again while it waits is the same answer. SIGTERM waits for a delivery in progress
([deploy](deploy.md#stop-of-the-services)).

## Automatic messages

| Message | Behaviour |
|---|---|
| `[event]` of `maestro-events` | Unchanged: only when the Producer has been at rest for 30 s (120 s after a message of the user), under the same lock; the answers therefore go first |
| Meeting concluded | Unchanged: pasted at once by the desk, may land in the turn of an answer |
| End of a background command or task (`<task-notification>`) | Unchanged: written by Claude Code itself, may land in the turn of an answer. When it starts a turn, the answers wait for its end |

## Limits

- An answer sent after `LIMIT` during a turn is in the memory of Claude Code until it is read, like a chat message: lost if the
  Producer is killed at that moment.
- After a failed delivery, a lone `[Pasted text #n]` in the input area is taken for ours and erased, once: a paste made by
  somebody at the terminal in those seconds would go with it.
- The `absent` condition ([events](events.md)) counts the presence of the user from the delivery of the answer.

## Not verified

- Tested on a simulated terminal and transcripts, and on the HTTP server without tmux (`tests/test_answer_queue.py`). Not tried
  with a real Claude Code (first check: a short answer, a multi-line batch and a dictated one, Producer at rest, each leave within
  a few seconds), nor seen in a browser.
