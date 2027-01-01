# Module `speak` (off by default)

Parent: [modules](../../docs/modules.md).

"Listen" on each reply of the Producer: a voice that runs on the host reads it aloud in the browser. No language model is
called and the text never leaves the machine. English or French, for the voice and the [spoken answers](reply.md)
([language](#language-of-the-voice)).

| On the button | Effect |
|---|---|
| "Listen" | Reads the first paragraph (with the headings before it; with what follows when it ends with a colon) |
| "Stop" | Same button while it reads: sound cut at once, and the voice service stops computing |
| "Read on" | Same button after the first paragraph, when something is left: reads the rest. "Listen" again after that, or after a stop |

One reading at a time in the page. The sound is cut before the microphone opens for a dictation, and no reading starts while
it is open. A reading stops when its message leaves the thread. Voice stopped or in error: a short message, the rest of the
desk is not affected.

## Announcements

A spoken notification: one short sentence, chosen by the Producer, said without a click. The Producer writes it in a hidden
comment of its message; the desk removes it from the text (also with the module off):

```
<!-- say: The build of the demo is ready. -->
```

`<!-- say <id> <id>: … -->` names the tasks (or registry items) the sentence is about, so that the desk does not say the same
thing ([no repeat](#automatic-announcements)).

`<!-- say? <id>: … -->` is a question to [answer out loud](#answer-out-loud): the only thing that opens the microphone.

**Muted by default.** Button of the console (speaker, struck through while muted): a click cuts the sentence being said and opens
the choice for this browser (`localStorage` `speak-voice`, shared by its tabs). No button and no announcement on a phone nor in
read-only mode.

| Level (`speak-voice`) | Said |
|---|---|
| Mute (`0`, default) | Nothing |
| Important (`1`) | The sentences of the Producer and the [automatic announcements](#automatic-announcements) |
| Everything (`all`) | Also every start and end of a task, every PC that comes back, and the subscriptions with `repeat` |

| Rule | Value |
|---|---|
| Length | About 15 words asked of the Producer; 160 characters said at most, whole sentences first (300 read in the comment). Several comments in one block: the last one |
| One screen speaks | Among those switched on, the last one used; a muted, closed or blocked one no longer counts, one that stops polling counts for up to 75 s. The server gives each sentence once |
| Waits | Dictation, reading or video in progress, meeting still open whose window is in sight on that screen. The other screens stay silent meanwhile |
| Given up | 90 s after the message was written; also when a newer sentence is waiting. The gap that follows an announcement of the desk does not count |
| Never caught up | Written before the page was loaded, the voice switched on, the user came back, or the desk started |
| Gap | 3 min between two announcements |
| Quiet hours | `MAESTRO_QUIET_HOURS` (`22-8`), same variable as the notifications, read by `maestro-web`: a value of your own also goes in `env/web.env`. `0-0` there: announcements at any hour, the notifications keep their own quiet hours (`env/events.env`, `env/loops.env`). Restart `maestro-web` |
| Nobody there | Silent when no switched-on screen was used for 2 h. Work in another program counts as an absence: the desk does not see it |

The browser holds the sound back until a click on the page (after a reload, for example): "Click to turn the voice back on"
shows next to the button, and any click or key on the desk is enough. Meanwhile that screen is not chosen.

The Producer has to be told when to write the comment: [`prompts/producer.md`](../../prompts/producer.md), section 5, "Spoken
sentence". An instance with its own `producer.md` takes the same text. Without it nothing is said.
Update the desk before the prompt, otherwise the comment shows in the thread.

### Automatic announcements

The desk looks at the tasks, the registry and the PCs every 5 s (`watch.py`, no token, nothing written) and says by itself:

| Said at the level "important" | Condition |
|---|---|
| Task blocked (`WAIT:`) | Still blocked after 45 s, like the push notification. Once per block |
| Task failed or interrupted | Not relaunched meanwhile (follow-up, resumed session, or same title and project launched again) |
| Question of a task, or new open decision of the registry | Not answered nor dismissed. As on the desk, the open registry item stands for the question of its task: "decision", or "to do" for a thing to do that takes over a question not said yet (the other things to do are silent). They count as one |
| End of a task | 20 min or more, and not followed up meanwhile (intermediate step) |
| Deferred start | Out of the quota queue after 2 min or more (not a follow-up waiting for its session), or a `when` fired with something else than tasks, items, hours and days in it (time, quota, PC…) |
| PC back | After 2 min offline at least, when an open item waited for it (`online <pc>`) or a task was lost with it |

| Rule | Value |
|---|---|
| On the screen first | A question or a decision waits as the desk does before showing it: end of the Producer's turn, question read by it, 3 min at most |
| Checked again | When the voice is about to speak: answered or filed elsewhere, it is not said, or under its new name |
| Hold | 45 s before any of these (except a start): what is lifted, answered or relaunched, or told by the Producer meanwhile, is not said |
| Once | One announcement per task and per state. What is already true when the desk starts is never said |
| Grouped | What is due together makes one sentence, 140 characters at most: name when there is one, count otherwise ("3 tasks finished"). Order: blocks, failures, questions, PCs, conditions, starts, ends. What does not fit waits for the next one. An announcement waits up to 20 s when another change is about to be due |
| Order with the Producer | Blocks, failures and questions, then the sentence of the Producer, then the rest |
| No repeat | A sentence of the Producer written after the change hides it: by its ids, otherwise by the title of the task in the sentence, or the name of the project (except for a block, a failure or a question). The other way round, a sentence without a question mark (nor `say?`) is dropped when the desk said the same thing less than 5 min before |
| Given up | 90 s, or 10 min for a block, a failure or a question while it still holds; the 3 min gap does not count |
| Names | Title of the task or label of the item, 55 characters at most, otherwise name of the project, otherwise none. Never said: identifier, path, address, long number, anything about a password or a key. A title is only read aloud, whoever wrote it |
| Language | That of the [voice](#language-of-the-voice), texts `m_speak.dit_*` of `i18n/` |

The notifications do not change: a block still gives a push. A task launched again under another title is not recognised as a
relaunch, and a task cut by the hard quota limit is not a failure (it goes back to the queue).

## On the screen

While it is said and until it is looked at, an announcement shows what it is about: a banner with the sentence, an outline on the
window and the item or on what leads there, phone included. Nothing opens nor moves without a click: [screen.md](screen.md).

## Answer out loud

After a question that its author marked (`say?`), the microphone opens, and closes after 3 s if nobody speaks. A clear answer is
sent at once, after a spoken acknowledgement; any other is read back and confirmed out loud: [reply.md](reply.md). An announcement
of the desk only informs.

## Install

About 250 MB in `~/.local/share/maestro-speak/` (program, model of one language, one voice); no system package, no Python
dependency. x86_64 with AVX2, or aarch64. As the owner of the installation:

```sh
maestro conf --set SPEAK=on              # or ./install.sh --speak, which does all the steps, module included
sh ~/modules/speak/install.sh            # downloads, checks sizes and sha256
maestro units --install && systemctl --user daemon-reload
systemctl --user enable --now maestro-speak
```

Then `maestro module speak on` and restart `maestro-web`. An installation updated with
[`deploy.sh`](../../docs/deploy.md): groups `dispatch web modules`, the commands above, group `units` instead of `maestro units`.

| File | Source (pinned in `install.sh`) | Size |
|---|---|---|
| `pocket-tts` | Release `v4.0.1` of `github.com/kyutai-labs/pocket-tts` (archive 8.6 MB, not kept) | 25 MB |
| `<model>/model.safetensors`, `tokenizer.json` (`english` or `french`) | `huggingface.co/kyutai/pocket-tts-without-voice-cloning`, revision of the [voice sheet](#voice-sheets) | 219 MB |
| `<model>/<voice>.safetensors` | same | 7 MB |
| `<model>/config.yaml` | `<model>.yaml` of this folder: configuration of the release with local paths, so that nothing is downloaded at start | — |

Uninstall: `systemctl --user disable --now maestro-speak`, `SPEAK=off`, `maestro units --install`, `maestro module speak off`,
restart `maestro-web`, then remove the folder `~/.local/share/maestro-speak`.

## Settings

| Setting | Where | Default | Meaning |
|---|---|---|---|
| `speak_words` | `config.json` | `{}` | Pronunciations, `{written: said}`. Whole words, longest first; an entry with a capital letter only matches as written. Under a language code, for that language only. Read again at each reading |
| `speak_lang` | `config.json` | empty | `en` or `fr`. Empty: follows the desk ([language](#language-of-the-voice)) |
| `speak_reply_wait`, `speak_reply_pause` | `config.json` | `3`, `1.5` | [Answer out loud](reply.md): seconds without a voice before the microphone closes (`0`: never opens), seconds of silence that end the answer |
| `SPEAK_VOICE` | `env/speak.env` | `paul` in French, `michael` in English | `anna`, `azelma`, `charles`, `eponine`, `eve`, `fantine`, `george`, `jane`, `mary`, `michael`, `paul`, `vera`. After a change: `install.sh`, then restart `maestro-speak` |
| `SPEAK_SPEED` | `env/speak.env` | `1.0` | [Speed](#speed) of the voice, 0.8 to 1.5, decimal point. After a change: restart `maestro-speak` only |
| `SPEAK_PORT` | `env/speak.env` | `8742` | Port on 127.0.0.1; then also `MAESTRO_SPEAK_URL=http://127.0.0.1:<port>` in `env/web.env` (loopback only, any other address is refused) |

```json
{
  "modules": ["speak"],
  "speak_words": {"homelab": "home lab", "fr": {"homelab": "homme lab", "GitHub": "guite hub"}}
}
```

A pronunciation is written as a reader of that language would say it; adjust by ear.

### Language of the voice

One voice at a time. `voice_lang.py` decides, for the desk, the service and `install.sh`:

| `speak_lang` | Voices installed | Language |
|---|---|---|
| set | any | `speak_lang` |
| empty | none, or that of `lang` among them | `lang` (English when `lang` has no [voice sheet](#voice-sheets)) |
| empty | only another one | that one: an installation made before the English voice keeps its French voice |

To change: `speak_lang` in `config.json`, `sh ~/modules/speak/install.sh` (about 226 MB more; the program is shared), then
restart `maestro-speak`. The other language stays on disk; remove its folder (`french` or `english`) to free the space. While the
voice of the chosen language is not installed, "Listen" says so instead of reading with the other voice, and `maestro doctor`
fails on `speak voice`. `MAESTRO_LANG` or `MAESTRO_SPEAK_LANG` given by the environment goes in both `env/web.env` and `env/speak.env`.

A message in the other language is read by the installed voice, with its rules.

### Voice sheets

`voice_<lang>.txt`, one line per item: `model <folder>`, `revision <commit of the model repository>`, `default <voice>`,
`file <sha256> <size> <name>`, `voice <sha256> <size> <name>`. The revision is the one named by the configuration of the engine's
release for that language: they differ between languages.

### Speed

`SPEAK_SPEED=1.05` to `1.10` is slightly faster. It applies to "Listen" and to the announcements; the pitch of the voice does not
move. The pause between two sentences (0.12 s) is not changed.

| Point | Detail |
|---|---|
| Why not the engine | Pocket TTS v4.0.1 has no speed setting, neither at start nor per sentence |
| At `1.0` | `speak_serve.py` replaces itself with the engine: same process, same port, same sound as without it |
| Otherwise | The engine listens on a free loopback port; `speak_serve.py` (Python standard library) listens on `SPEAK_PORT` and shortens the sound while it streams: it skips whole periods of the voice under a 12 ms crossfade, the rest is copied as it is. About 15 ms of computing per second of sound |
| Wrong value | Not a number, `1,05`, out of range: 1.0, and a warning in the journal (`journalctl --user -t maestro-speak`) |

## What is read

`speak_text.py` keeps the prose of the message:

| Left out | Kept |
|---|---|
| Code blocks, hidden comments, tables, `FILE:` / `OPEN:` lines, attachments | Headings, paragraphs, list items (with their number) |
| Paths, addresses, task ids, commit ids, emoji | Text of a link |
| Inline code that does not read like words (options, `a_b`) | Inline code of one to three words (`main`) |
| Lists that end the message after a `---` | Prose after a `---` |

`speak_fr.py` and `speak_en.py` write in full letters numbers, decimals, ordinals, times, dates, percentages, amounts, units, ranges, fractions
and versions: the voice cannot read digits. 30/12 is a date; 10/12 only after a word such as "le", else "dix sur douze".
In English: day first, as on the desk (12/31 is read as a date all the same when the year is there), 18:20 is "six twenty PM", 2026 "twenty twenty-six".

Limits: 6,000 characters for one message (the page says when the rest is not read), 160 for one sentence, 60 s of sound for one
sentence, 2 sentences computed at the same time for all browsers (then 429 after 2 s).

## How it works

| Part | Role |
|---|---|
| `static/speak.js` | Button (`desk.messageButton`), reading sentence by sentence: the next one is asked while the last one received waits |
| `web.py` | `POST /api/m/speak/plan`, `/say`, `/stop`. The page sends the id of a message and a sentence number: the server reads the message in the transcript. Same access as the rest of the desk |
| `announce.py` | Which announcement may be said now, by which screen: pure logic, in memory. `Announcer(sources, quiet, desk, compose)`: a source is a function returning `[{id, at, text, about}]` (`chosen` in `web.py`: comments of the Producer); `desk` is the `Watch` |
| `understand.py`, `converse.py`, `voice_cards.py`, `static/talk.js` | Answer to a spoken question: [reply.md](reply.md#how-it-works) |
| `watch.py` | What the desk announces by itself: compares the snapshots of `Reader` (`web.py`, background thread), names, grouped sentence; pure logic, in memory |
| Announcement | Each poll of a switched-on screen carries `X-Maestro-Speak` (`<screen>;<seconds since last use>;<0, 1 busy, - off>`, then `;all` at the level "everything"); `/api/state` `speak` names the sentence and the screen; that screen gets the sound with `POST /api/m/speak/announce` (410 for anybody else); `/leave` when the page closes. Then [screen.md](screen.md) |
| `maestro-speak.service` | User service, `speak_serve.py` ([speed](#speed)) then `pocket-tts serve` on 127.0.0.1:8742: int8 weights, one thread, `Nice=10`, 768 MB at most. No access control of its own: any process of the host can ask it to speak |

Privacy: no text is written on disk. The requests logged by `maestro-web` carry no text; the output of `maestro-speak` is
discarded, because the engine writes the start of some sentences in its warnings.

## Troubleshooting

`maestro-speak` leaves nothing in the journal but the warning about [`SPEAK_SPEED`](#speed). To see why it does not start:

```sh
systemctl --user stop maestro-speak && cd ~/.local/share/maestro-speak
RAYON_NUM_THREADS=1 ./pocket-tts serve --host 127.0.0.1 --port 8742 --config english/config.yaml --default-voice english/michael.safetensors --quantize
```

(`french/…` for the French voice.) `maestro doctor` says when `SPEAK=on` and the program or the voice of the language is missing.

## Other languages

| File | Content |
|---|---|
| `voice_<lang>.txt` | [Voice sheet](#voice-sheets): model, pinned revision, checksums, voices |
| `<model>.yaml` | Configuration of the model, with local paths |
| `speak_<lang>.py` | The one file of code: `normalise(text)`, numbers, times, dates and units in words |
| `i18n/<lang>.json` | Texts `m_speak.*` ([adding a language](../../docs/i18n.md#adding-a-language)) |
| `answer_<lang>.json` | For the spoken answers: [word list](reply.md#word-list-of-a-language). Without it the microphone stays closed |

## Attribution

| Work | Author and licence |
|---|---|
| Program Pocket TTS | Kyutai, [MIT](https://github.com/kyutai-labs/pocket-tts/blob/v4.0.1/LICENSE) |
| English and French models, [pocket-tts-without-voice-cloning](https://huggingface.co/kyutai/pocket-tts-without-voice-cloning) | Kyutai, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Files unchanged (converted to int8 in memory). Its page lists prohibited uses (impersonation, deception…) |
| Voices | Speakers of the [VCTK corpus](https://datashare.ed.ac.uk/handle/10283/3443) (CSTR, University of Edinburgh), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), recordings enhanced and turned into voice states by Kyutai ([tts-voices](https://huggingface.co/kyutai/tts-voices)); "paul" is the speaker p259 |

The other voices of the model are not offered: some forbid commercial use.

## Not verified

The tests use a fake voice service. With the real one, on a real host:

- `SPEAK_SPEED`: how it sounds by ear, and the service under systemd. Measured with the real engine and the voice `michael` outside
  systemd (2026-12-29): duration divided by the speed, same pitch, same time to the first sound;
- the service under systemd, with the language chosen by `voice_lang.py`. Measured outside systemd (English, WSL on a Ryzen 9 7900X, one
  thread, 2026-12-31): complete `install.sh`, 8 times real time, first sound in 0.05 to 0.1 s, 435 MB at most;
- how it sounds: pauses between sentences, short sentences, long ones cut at a comma, acronyms, names;
- "Stop" through a reverse proxy, real computing stopped;
- announcements: hidden or minimised window (polls slowed down, tab put to sleep), installed app, Firefox and Safari, two real
  PCs; the tests cover headless Chromium with a fake sound;
- microphone opened during a reading with real devices; phone (sound unlocked by the tap, silent switch, screen locked).
