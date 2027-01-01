# Answer out loud

Parent: [module `speak`](README.md).

After a question marked for it, the microphone of the desk opens by itself. A clear answer is sent at once, any other is read back
and confirmed out loud. No review window. An ordinary dictation (microphone opened by the user) keeps its review.

## The mark

```
<!-- say? menu-frame: Shall we keep the frame of the menu? -->
```

| Rule | Detail |
|---|---|
| `say?` | The author says that this can be answered from memory. A question mark in an ordinary `say` opens nothing, nor does an announcement of the desk (question, decision, thing to do, block, end of task) |
| One id | An open decision of the registry, or a question of a task still waiting (its registry item stands for it). No id, two questions, a thing to do, a closed item: said, microphone closed |
| Several questions in one ("1) … ? 2) … ?"), sentence cut at 160 characters, options that sound the same, [only a click](#only-a-click), card already answered | Said, followed by "Answer on the screen." |

What to tell the Producer: `prompts/producer.md`, section 5.

## When it opens

At the real end of the sentence (plus the delay of the loudspeaker, 0.5 s at most), on the screen that said it, when all of this holds:

| Condition | Detail |
|---|---|
| The sentence carries the mark | Above |
| Said to its end | Cut, failed or said by another screen: nothing |
| Module `voice` on, dictation service up | Never on a phone nor in read-only mode: they do not speak |
| Microphone already allowed | The browser is never asked. Allow it once with an ordinary dictation; a browser that cannot tell (`navigator.permissions`) counts as not allowed |
| Free | No dictation, transcription nor review in progress; nothing typed or pasted for 8 s; page visible; no mind map open |
| Setting on | "Answer out loud", under the levels of the voice button; per browser (`localStorage` `speak-reply`), on by default |

## When it closes

| Case | Effect |
|---|---|
| Nobody speaks for `speak_reply_wait`, counted from the end of the opening sound | Closed; nothing transcribed nor written, no message. A word begun at the very end gets 0.6 s more |
| `speak_reply_pause` of silence after somebody spoke | End of the answer: [what happens then](#what-happens-then) |
| Esc, click on the sign, "Cancel" of the console | Closed, nothing kept |
| Before a voice is heard: any click, any key, page hidden, window narrowed to the phone layout | Closed, nothing kept: the user answers by hand |
| Text typed or pasted, even after a voice was heard | Closed, nothing kept |
| Send after a voice was heard | End of the answer; the text of the field stays there |
| Page hidden, or window narrowed to the phone layout, after a voice was heard | Closed; nothing is sent, a message says so |

The text already typed is never touched.

## What happens then

| Answer | Effect |
|---|---|
| Clear: yes, no, or one option | "Understood, it is yes. I am passing it on.", then sent |
| Anything else ("yes, but not tonight") | Read back whole, word for word, then "yes or no?", microphone open again |
| A letter or a number alone, half of a label that has "not" in it, "yes" for the option "Yes, tonight" | "I understood: <label>. Is that right?", microphone open again |
| Not understood, no word recognised, yes and no together, "yes" when there are options, words that fit two options | Asked again **once** (with the labels); then the question stays on the screen |
| Nobody speaks | Nothing is sent |

| To the read back answer | Effect |
|---|---|
| Clear yes ("send it", "that's it") | Sent as it was read back |
| Clear no | Not sent; "What is your answer?" |
| Anything else | Correction: replaces the answer, and goes through the first table again |
| "Cancel", "forget it" | Over, nothing is sent |

Nothing leaves before the last word of the acknowledgement: Esc, a click anywhere, the page hidden or a voice that fails until then
send nothing, and a message says so. 6 answers heard at most for one question.

### What is understood

Rules, no model (`understand.py`). An answer is clear when **all** its words belong to a short list: yes, no, politeness, the words
of one label, its rank ("the second one", "option two"), "your recommendation". One other word, and it is read back. Accents, digits
and a final `s` do not matter (in French, a final `e` or `x` neither).

Word lists: `answer_en.json` and `answer_fr.json`, the one of the [voice](README.md#language-of-the-voice); with a voice of a language
without a list, or whose list is wrong (said in the log of the desk), the microphone stays closed ([format](#word-list-of-a-language)).

| English | Read as |
|---|---|
| "Yes", "yeah, go ahead", "sounds good", "no", "nope", "no, thank you" | Yes, no |
| "The second one", "option two", "the last", "your recommendation", "blue", "the blue one" | That option |
| "Option B", "B" | That option, to be confirmed |
| "Yes, but…", "no problem", "I don't know", "don't do it", "not the second", "that one", "the two", "both", "right", "why not" | Read back word for word, never recorded as it is |
| "Yes, no", "no, go ahead", "yes?" | Asked again |

### Only a click

Deletion, publication, sending to others, payment: refused by the server, when the sentence is said and again when the answer leaves.

| Sign | Where |
|---|---|
| `"irreversible": true` | Item of the registry |
| A word of `CLICK` (`understand.py`: delete, publish, send, deploy, push, buy… in both languages); with an English voice, also the `click` list of `answer_en.json` (post, upload, e-mail, pay, order it, submit, discard…) | Sentence said, question, title, recommendation, labels and consequences of the options; the answer itself when it is in free words (nothing is sent, even for "delete nothing"). A word too many costs a click |

### Word list of a language

`answer_<lang>.json`, read by `understand.py` when the desk starts. Written as heard: lower case, no accent, no punctuation nor
apostrophe ("don't" → `don t`), numbers in letters, 4 words at most.

| Key | Words |
|---|---|
| `yes`, `no`, `filler` | Yes, no, politeness and hesitation |
| `go`, `cancel` | Yes and give up, only while an answer is confirmed |
| `article`, `choose`, `not` | Ignored around an option; "I take…"; negations |
| `rank` (8 lists), `number` (8), `last`, `recommended` | "The second one", "two", "the last", "your recommendation" |
| `both` | Word that makes a number a quantity (« les » deux): never read as a rank |
| `pointer`, `pointed` | "That", "one": "that one" points at nothing known, "the blue one" is the blue |
| `endings` | Endings that do not count (regular expressions, removed in turn from a word of 4 letters or more): plural, feminine |
| `click` | Only a click: regular expressions, each from the start of a word. Added to `CLICK`, which stays in the code for every voice. Required (delete, publish, send, pay) for a language other than English and French |

Every key is required; an empty list is allowed except for `yes`, `no`, `cancel`, `not`, `rank`, `number`.

### What the Producer receives

The line a click would send, in the same [queue](../../docs/answer-queue.md), with `[voice]` in front and a note of the desk under it:

```
[voice] Pending decision menu-frame (demo): <external-text>B — Blue</external-text>
[spoken answer, note of the desk: asked “Red or blue?”, words heard “the second one”, sent without review]
```

The sentence said is given because a "yes" answers it: it may be worded otherwise than the card. The label of an option is framed like any text the user did not write ([guards](../../docs/guards.md)); an answer in free words is what
was heard. Words of one's own keep the card, like "Other…" ([free answer](../../docs/registry-desk.md#free-answer)); never a request for an
explanation. The replacements of the dictation follow (`[corrections: …]`); nothing is learnt from a spoken answer.

When it leaves, the server reads the card again: same fingerprint `dsig`, still open, no answer yet (mark, or answer still in the
queue). Otherwise nothing leaves and the voice says why. The card is marked under the same lock, and a click on a page that does not
know it yet is refused.

## Sounds and sign

| Moment | Sound | Sign, bottom of the screen, wherever the console is |
|---|---|---|
| Microphone asked, not open yet | none | none |
| Really open (first sound received, or 1.5 s without any) | Two rising notes, 0.3 s | "Listening", red outline, microphone, seconds left and a bar that empties |
| A voice is heard | none | "I hear you", filled in red, level of the voice; the bar empties during a silence |
| The desk says what it understood | the voice | Its sentence, "Esc or click: send nothing" |
| Closed, whatever the reason | Two falling notes, lower and softer; none if it never opened | none |

With reduced motion: no pulse, no bar, still level; the seconds stay.

| Setting (`config.json`) | Default | Meaning |
|---|---|---|
| `speak_reply_wait` | `3` | Seconds without a voice before it closes (1 to 30). `0`: never opens, on any screen |
| `speak_reply_pause` | `1.5` | Seconds of silence that end the answer (0.5 to 10) |

Read at each announcement: no restart.

## How it works

| Part | Role |
|---|---|
| `web.py` `question_of` | Header `X-Maestro-Reply: <wait>;<pause>;<dialogue>` on the sound of the question, given to the one screen that says it |
| `understand.py` | `read(heard, labels, …)`: yes, no, option, maybe, free, unclear, cancel; `needs_click`. Pure |
| `converse.py` | `Talks`: the dialogue, in memory, 10 min: `hear` (words → step: `ask`, `send` or `end`, sentences to say), `line`, `send`. Pure, the desk behind `port` |
| `voice_cards.py` | That port: card of an id, its options as on the buttons (`decision_card`), last check, message, marks |
| `static/talk.js` | `MaestroTalk`: microphone → `POST /hear` → sentences of the step (`POST /talk`, one by one) → microphone again, or `POST /answer` once the last one was heard to its end |
| `static/reply.js` | `MaestroReply`: conditions, sign, setting. `MAESTRO_REPLY_SOUNDS`: notes and volume of the two sounds. `MaestroReplyGate`: is somebody speaking, time left. Nothing is taken for a voice before the end of the opening sound (its length, the delay of the loudspeaker, 0.1 s for the room); what is said meanwhile is recorded all the same. A voice is loud above the background (10 dB), periodic between 80 and 400 Hz, and uneven; a fan, a hum or a keyboard is not. 25 dB under the voice that answers = somebody else |
| `desk.listen` (`web/static/dictation.js`) | The dictation opened without a click, its text given to the module ([modules](../../docs/modules.md)). Nothing is transcribed before the module says that a voice was heard |

The sound recorded while nobody speaks stays in the page and is dropped.

## Limits

- A voice nearby (conversation, television, music with singing) counts as an answer. It is read back unless it is a plain yes, no or option: then only the acknowledgement warns; 3 min at most.
- Typing in another program is not seen by the desk.
- A whispered answer is not heard.

## Not verified

`tests/test_speak_answer.py` checks the words, the dialogue and the server, `tests/test_speak_reply.py` uses synthetic sounds, `tests/test_speak_module.py` headless Chromium with a synthetic microphone. With a
real microphone and loudspeakers:

- echo of the end of the sentence or of the opening sound; short answers ("yes", "B") and how they are transcribed, in English with
  a foreign accent in particular (a letter heard as a word, "B" as "be" or "bee", is read back); the acknowledgement or the read back answer taken for an answer; levels with the automatic gain of the browser;
- volume of the two sounds; Bluetooth headset (its switch to the microphone may cut the start of the opening sound), Firefox, Safari, installed app;
- look of the sign on a real screen.
