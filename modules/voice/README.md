# Module `voice` (off by default)

Desk dictation through a local speech-to-text service (Parakeet, `voice/` folder of the engine, unit
`maestro-voice`).

- `POST /api/m/voice/dictate`: PCM s16le mono 16 kHz → text, already passed through the correction list.
- `/api/state` gains `voice` (true when the service address is set); `/api/memory` gains `dictee`, the
  correction list, shown in the Memory window; `POST /api/m/voice/dictee/delete` removes one entry.
- A dictated message (prefix `[voice] `) carries a hidden note `[corrections: …]` (`[corrections : …]` in French) for the Producer.
- The dictation interface lives in the desk core (`web/static/app.js`) and shows only while this module is on:
  microphones, the Memory window's « Dictée » tab, the phone's audio-only composer (without the module, the phone
  opens on the keyboard).

## Settings

| What | Where | Default |
|---|---|---|
| Enable | `"modules": ["voice"]` in the instance `config.json` (or `MAESTRO_MODULES=voice`) | off |
| Service address | `MAESTRO_STT_URL` (e.g. `http://127.0.0.1:8741`) | none: dictation unavailable |
| Correction list | `MAESTRO_DICTEE_CORRECTIONS` | `~/.dispatch/files/dictee-corrections.json` |
| Usage counters | `MAESTRO_DICTEE_STATS` | next to the list |

The speech model (about 600 MB) is licensed CC BY 4.0: see `NOTICE`.
