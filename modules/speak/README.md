# Module `speak` (off by default)

Parent: [modules](../../docs/modules.md).

"Listen" on each reply of the Producer: a voice that runs on the host reads it aloud in the browser. No language model is
called and the text never leaves the machine. French only for now ([other languages](#other-languages)).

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

Voice **off by default**. Button of the console (speaker, struck through while off): one click turns it on for this browser
(`localStorage` `speak-voice`, shared by its tabs), one click mutes it and cuts the sentence being said. No button and no
announcement on a phone nor in read-only mode.

| Rule | Value |
|---|---|
| Length | About 15 words asked of the Producer; 160 characters said at most, whole sentences first (300 read in the comment). Several comments in one block: the last one |
| One screen speaks | Among those switched on, the last one used; a muted, closed or blocked one no longer counts, one that stops polling counts for up to 75 s. The server gives each sentence once |
| Waits | Dictation, reading or video in progress, meeting still open whose window is in sight on that screen. The other screens stay silent meanwhile |
| Given up | 90 s after the message was written; also when a newer sentence is waiting |
| Never caught up | Written before the page was loaded, the voice switched on, the user came back, or the desk started |
| Gap | 3 min between two announcements |
| Quiet hours | `MAESTRO_QUIET_HOURS` (`22-8`), same variable as the notifications, read by `maestro-web`: a value of your own also goes in `env/web.env`. `0-0` there: announcements at any hour, the notifications keep their own quiet hours (`env/events.env`, `env/loops.env`). Restart `maestro-web` |
| Nobody there | Silent when no switched-on screen was used for 2 h. Work in another program counts as an absence: the desk does not see it |

The browser holds the sound back until a click on the page (after a reload, for example): "Click to turn the voice back on"
shows next to the button, and any click or key on the desk is enough. Meanwhile that screen is not chosen.

The Producer has to be told: add to its prompt (instance `producer.md`) when to write the comment. Without it nothing is said.
Update the desk before the prompt, otherwise the comment shows in the thread.

## Install

About 250 MB in `~/.local/share/maestro-speak/` (program, French model, one voice); no system package, no Python
dependency. x86_64 with AVX2, or aarch64. As the owner of the installation:

```sh
maestro conf --set SPEAK=on              # or ./install.sh --speak, which does all the steps but the settings
sh ~/modules/speak/install.sh            # downloads, checks sizes and sha256
maestro units --install && systemctl --user daemon-reload
systemctl --user enable --now maestro-speak
```

Then `"speak"` in `modules` of the instance's `config.json`, and restart `maestro-web`. An installation updated with
[`deploy.sh`](../../docs/deploy.md): groups `dispatch web modules`, the commands above, group `units` instead of `maestro units`.

| File | Source (pinned in `install.sh`) | Size |
|---|---|---|
| `pocket-tts` | Release `v4.0.1` of `github.com/kyutai-labs/pocket-tts` (archive 8.6 MB, not kept) | 25 MB |
| `french/model.safetensors`, `tokenizer.json` | `huggingface.co/kyutai/pocket-tts-without-voice-cloning`, revision `1e08e6a2` | 219 MB |
| `french/<voice>.safetensors` | same | 7 MB |
| `french/config.yaml` | `french.yaml` of this folder: configuration of the release with local paths, so that nothing is downloaded at start | — |

Uninstall: `systemctl --user disable --now maestro-speak`, `SPEAK=off`, `maestro units --install`, `"speak"` out of `modules`,
restart `maestro-web`, then remove the folder `~/.local/share/maestro-speak`.

## Settings

| Setting | Where | Default | Meaning |
|---|---|---|---|
| `speak_words` | `config.json` | `{}` | Pronunciations, `{written: said}`. Whole words, longest first; an entry with a capital letter only matches as written. Read again at each reading |
| `speak_lang` | `config.json` | `fr` | Language of the text preparation: that of the installed model |
| `SPEAK_VOICE` | `env/speak.env` | `paul` | `anna`, `azelma`, `charles`, `eponine`, `eve`, `fantine`, `george`, `jane`, `mary`, `michael`, `paul`, `vera`. After a change: `install.sh`, then restart `maestro-speak` |
| `SPEAK_PORT` | `env/speak.env` | `8742` | Port on 127.0.0.1; then also `MAESTRO_SPEAK_URL=http://127.0.0.1:<port>` in `env/web.env` (loopback only, any other address is refused) |

```json
{
  "modules": ["speak"],
  "speak_words": {"homelab": "homme lab", "GitHub": "guite hub"}
}
```

A pronunciation is written as a French reader would say it; adjust by ear.

## What is read

`speak_text.py` keeps the prose of the message:

| Left out | Kept |
|---|---|
| Code blocks, hidden comments, tables, `FILE:` / `OPEN:` lines, attachments | Headings, paragraphs, list items (with their number) |
| Paths, addresses, task ids, commit ids, emoji | Text of a link |
| Inline code that does not read like words (options, `a_b`) | Inline code of one to three words (`main`) |
| Lists that end the message after a `---` | Prose after a `---` |

`speak_fr.py` writes in full letters numbers, decimals, ordinals, times, dates, percentages, amounts, units, ranges, fractions
and versions: the voice cannot read digits. 30/12 is a date; 10/12 only after a word such as "le", else "dix sur douze".

Limits: 6,000 characters for one message (the page says when the rest is not read), 160 for one sentence, 60 s of sound for one
sentence, 2 sentences computed at the same time for all browsers (then 429 after 2 s).

## How it works

| Part | Role |
|---|---|
| `static/speak.js` | Button (`desk.messageButton`), reading sentence by sentence: the next one is asked while the last one received waits |
| `web.py` | `POST /api/m/speak/plan`, `/say`, `/stop`. The page sends the id of a message and a sentence number, never a text: the server reads the message in the transcript. Same access as the rest of the desk |
| `announce.py` | Which announcement may be said now, by which screen: pure logic, in memory. `Announcer(sources, quiet)`: a source is a function returning `[{id, at, text}]`; the only one today is `chosen` in `web.py` (comments of the Producer) |
| Announcement | Each poll of a switched-on screen carries `X-Maestro-Speak` (`<screen>;<seconds since last use>;<0, 1 busy, - off>`); `/api/state` `speak` names the sentence and the screen; that screen gets the sound with `POST /api/m/speak/announce` (410 for anybody else); `/leave` when the page closes |
| `maestro-speak.service` | User service, `pocket-tts serve` on 127.0.0.1:8742: int8 weights, one thread, `Nice=10`, 768 MB at most. No access control of its own: any process of the host can ask it to speak |

Privacy: no text is written on disk. The requests logged by `maestro-web` carry no text; the output of `maestro-speak` is
discarded, because the engine writes the start of some sentences in its warnings.

## Troubleshooting

`maestro-speak` leaves nothing in the journal. To see why it does not start:

```sh
systemctl --user stop maestro-speak && cd ~/.local/share/maestro-speak
RAYON_NUM_THREADS=1 ./pocket-tts serve --host 127.0.0.1 --port 8742 --config french/config.yaml --default-voice french/paul.safetensors --quantize
```

`maestro doctor` says when `SPEAK=on` and the program is missing.

## Other languages

Not done. Needed: `speak_<lang>.py` with `normalise(text)`, a `<model>.yaml` with local paths, its files in `install.sh`,
`SPEAK_MODEL` (folder of the model) in `env/speak.env`, and `speak_lang`.

## Attribution

| Work | Author and licence |
|---|---|
| Program Pocket TTS | Kyutai, [MIT](https://github.com/kyutai-labs/pocket-tts/blob/v4.0.1/LICENSE) |
| French model, [pocket-tts-without-voice-cloning](https://huggingface.co/kyutai/pocket-tts-without-voice-cloning) | Kyutai, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Files unchanged (converted to int8 in memory). Its page lists prohibited uses (impersonation, deception…) |
| Voices | Speakers of the [VCTK corpus](https://datashare.ed.ac.uk/handle/10283/3443) (CSTR, University of Edinburgh), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), recordings enhanced and turned into voice states by Kyutai ([tts-voices](https://huggingface.co/kyutai/tts-voices)); "paul" is the speaker p259 |

The other voices of the model are not offered: some forbid commercial use.

## Not verified

The tests use a fake voice service. With the real one, on a real host:

- complete run of `install.sh`, start of the service with the local configuration, memory, time to the first sound;
- how it sounds: pauses between sentences, short sentences, long ones cut at a comma, acronyms, names;
- "Stop" through a reverse proxy, real computing stopped;
- announcements: hidden or minimised window (polls slowed down, tab put to sleep), installed app, Firefox and Safari, two real
  PCs; the tests cover headless Chromium with a fake sound;
- microphone opened during a reading with real devices; phone (sound unlocked by the tap, silent switch, screen locked).
