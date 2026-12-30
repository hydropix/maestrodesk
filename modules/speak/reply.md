# Answer out loud

Parent: [module `speak`](README.md).

After an announcement that asks something, the microphone of the desk opens by itself for the answer, and closes if nobody speaks.
The answer is an ordinary dictation of the console: same recording, same transcription, same review, never sent by itself.

## When it opens

At the real end of the sentence (plus the delay of the loudspeaker, 0.5 s at most), on the screen that said it, when all of this holds:

| Condition | Detail |
|---|---|
| The sentence asks something | Announcement of the desk with a question or a decision in it; sentence of the Producer with a question mark in what was really said. Not for a thing to do, a block, an end of task, nor after "Listen" |
| Said to its end | Cut, failed or said by another screen: nothing |
| Last of a series | Another announcement already due on this screen: after that one |
| Module `voice` on, dictation service up | Never on a phone nor in read-only mode: they do not speak |
| Microphone already allowed | The browser is never asked. Allow it once with an ordinary dictation; a browser that cannot tell (`navigator.permissions`) counts as not allowed |
| Free | No dictation, transcription nor review in progress; nothing typed or pasted for 8 s; page visible; no mind map open |
| Setting on | "Answer out loud", under the levels of the voice button; per browser (`localStorage` `speak-reply`), on by default |

## When it closes

| Case | Effect |
|---|---|
| Nobody speaks for `speak_reply_wait`, counted from the end of the opening sound | Closed; nothing transcribed nor written, no message. A word begun at the very end gets 0.6 s more |
| `speak_reply_pause` of silence after somebody spoke | End of the dictation, review window |
| Esc, click on the sign, "Cancel" of the console | Closed, nothing kept |
| Before a voice is heard: any click, any key, page hidden, window narrowed to the phone layout | Closed, nothing kept: the user answers by hand |
| Text typed or pasted, even after a voice was heard | Closed, nothing kept |
| Send after a voice was heard | End of the dictation, review window: unlike an ordinary dictation, never sent without it |
| Page hidden, or window narrowed to the phone layout, after a voice was heard | End of the dictation |
| Noise transcribed to nothing (422 of `/api/m/voice/dictate`) | The review closes by itself, no message nor sound; an ordinary dictation still says so |

The text already typed is never touched.

## Sounds and sign

| Moment | Sound | Sign, bottom of the screen, wherever the console is |
|---|---|---|
| Microphone asked, not open yet | none | none |
| Really open (first sound received, or 1.5 s without any) | Two rising notes, 0.3 s | "Listening", red outline, microphone, seconds left and a bar that empties |
| A voice is heard | none | "I hear you", filled in red, level of the voice; the bar empties during a silence |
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
| `web.py` `reply_to` | Header `X-Maestro-Reply: <wait>;<pause>` on the sound of the announcement, given to the one screen that says it |
| `static/reply.js` | `MaestroReply`: conditions, sign, setting. `MAESTRO_REPLY_SOUNDS`: notes and volume of the two sounds. `MaestroReplyGate`: is somebody speaking, time left. Nothing is taken for a voice before the end of the opening sound (its length, the delay of the loudspeaker, 0.1 s for the room); what is said meanwhile is recorded all the same. A voice is loud above the background (10 dB), periodic between 80 and 400 Hz, and uneven; a fan, a hum or a keyboard is not. 25 dB under the voice that answers = somebody else |
| `desk.listen` (`web/static/dictation.js`) | The dictation opened without a click ([modules](../../docs/modules.md)). Nothing is transcribed before the module says that a voice was heard |

The sound recorded while nobody speaks stays in the page and is dropped.

## Limits

- A voice nearby (conversation, television, music with singing) counts as an answer: it ends in the review, where Esc rejects it; 3 min at most.
- Typing in another program is not seen by the desk.
- A whispered answer is not heard.

## Not verified

`tests/test_speak_reply.py` uses synthetic sounds, `tests/test_speak_module.py` headless Chromium with a synthetic microphone. With a
real microphone and loudspeakers:

- echo of the end of the sentence or of the opening sound; short answers ("yes", "B"); levels with the automatic gain of the browser;
- volume of the two sounds; Bluetooth headset (its switch to the microphone may cut the start of the opening sound), Firefox, Safari, installed app;
- look of the sign on a real screen.
