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

## Learnt corrections

The list grows by itself: the Producer reports each name it corrects from context, the command keeps the count,
and the variant joins the list at the second distinct dictation (no manual edit, nothing to remember across
sessions). The Director deletes wrong entries in the « Dictée » tab; a deleted variant never comes back.

| Command (user of the Producer, on the host) | Effect | Exit |
|---|---|---|
| `python3 ~/voice/corrections.py --propose "<heard>" "<meant>" [--context "<sentence>"]` | One sighting in `dictee-candidats.json`, once per dictation (same `--context` → same dictation; without it, same minute). At `SEUIL` = 2 dictations: added to the list, `{"de": [...], "vers": ..., "ajoute": <date>, "auto": true}`, or the variant joins the entry that already goes to that text; the candidate is removed | 0 (`counted`, `added`, `known`, `conflict`: the list corrects it to another text, nothing changed), 2 refused, 1 error |
| `python3 ~/voice/corrections.py --refuse "<heard>" ["<meant>"]` | Adds to `dictee-refus.json`: never learnt | 0 |
| `python3 ~/voice/corrections.py --faux "<heard>"` | `faux` + 1 of the entry that corrects it | 0, 1 unknown |

| Rule | Detail |
|---|---|
| Refused | empty, same text on both sides, more than 4 words or 80 characters; **a common word alone** (case-insensitive) from `voice/common-words.txt` (shipped, FR + EN), the host's word lists when present (`/usr/share/dict/{words,french,american-english,british-english}`, `/usr/share/hunspell/{fr_FR,en_US}.dic`) and the instance's `dictee-mots-courants.txt` (`MAESTRO_DICTEE_COMMUNS`, words separated by spaces or lines, `#` comments); **a variant in the refusals**, whatever its target |
| Refusals | `dictee-refus.json` (`MAESTRO_DICTEE_REFUS`, next to the list): `{"version": 1, "refus": [{"de", "vers", "date", "origine": "suppression" \| "refus"}]}`. Written by the desk for each variant of an entry the Director deletes (before the list is rewritten: an unreadable refusals file blocks the deletion), and by `--refuse` |
| Candidates | `dictee-candidats.json` (`MAESTRO_DICTEE_CANDIDATS`): `{"version": 1, "candidats": [{"de", "vers", "n", "dictees": [last 10 ids], "premier", "dernier", "exemples": [≤ 3 sentences]}]}`; 5,000 pending at most (oldest dropped) |
| Writing | lock `dictee-corrections.json.lock` (`flock`) shared by the desk and the command; list: `.bak` then atomic write (`.tmp` + rename), permissions kept (new file: 0644), one entry per line, JSON re-checked. The voice service only reads, and reloads on change |
| Producer | `maestro/.claude/settings.json`: `Bash(python3 ~/voice/corrections.py:*)` allowed; `Edit` of the refusals and candidates denied |

**Backfill** from past sessions (`voice/backfill.py`, no tokens):
`python3 ~/voice/backfill.py --sessions <folder of Claude Code *.jsonl> [--dry-run] [--file <list>]`.

| Step | Detail |
|---|---|
| Read | every `*.jsonl` of the folder: user messages starting with `[voice] ` (`[dictated] `, `[dictée] `), hidden `[corrections : …]` note and place mention removed, and the Producer's text reply up to the next real user message (tool results, thinking, sidechains skipped; 12,000 characters at most). A dictation repeated by a resumed session counts once, with its longest reply |
| Pair | a group of 1–3 words of the dictation that the reply does not contain, close to a group of the reply that the dictation does not contain: same first letter, folded texts (no accents, case, separators) of similar length with `difflib` ratio ≥ 0.8, or the same letters when the reply joins the words into one name (`home lab` → `homelab`). The reply side is a name: one word that is not common or has a capital, or several words each with a capital or a digit (`Claude Code`). Not: plural or feminine endings, hyphenated words split by the dictation; the shortest heard group wins (`Pixar` rather than `Pixar est`), the closest reply group per heard group |
| Keep | seen in `SEUIL` (2) distinct dictations, one target per heard text (the most frequent; others reported as ambiguous), and `corrections.check` (common word alone, refusals, length) |
| Write | `--dry-run`: printed, nothing written. Otherwise each dictation goes through `corrections.propose` (same lock, `.bak`, atomic write): printed `added`, `known` (a second run adds nothing), `conflict` or `refused`; last line `added: N` |

Not verified: on the real host (the command, the desk deletion writing the refusals, the system word lists, the
backfill on the real sessions).

## Settings

| What | Where | Default |
|---|---|---|
| Enable | `"modules": ["voice"]` in the instance `config.json` (or `MAESTRO_MODULES=voice`) | off |
| Service address | `MAESTRO_STT_URL` (e.g. `http://127.0.0.1:8741`) | none: dictation unavailable |
| Correction list | `MAESTRO_DICTEE_CORRECTIONS` | `~/.dispatch/files/dictee-corrections.json` |
| Usage counters | `MAESTRO_DICTEE_STATS` | next to the list |
| Refusals, candidates, local common words | `MAESTRO_DICTEE_REFUS`, `MAESTRO_DICTEE_CANDIDATS`, `MAESTRO_DICTEE_COMMUNS` | `dictee-refus.json`, `dictee-candidats.json`, `dictee-mots-courants.txt` next to the list |

The speech model (about 600 MB) is licensed CC BY 4.0: see `NOTICE`.
