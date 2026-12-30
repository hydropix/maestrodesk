# Module `voice` (off by default)

Desk dictation through a local speech-to-text service (Parakeet, `voice/` folder of the engine, unit
`maestro-voice`).

- `POST /api/m/voice/dictate`: PCM s16le mono 16 kHz → text, already passed through the correction list.
- `/api/state` gains `voice` (true when the service address is set); `/api/memory` gains `dictee`, the
  correction list (`vu` = real uses, `auto`), shown in the Memory window; `POST /api/m/voice/dictee/delete` removes one entry;
  `POST /api/m/voice/dictee/learn {text, fixes}` learns from a dictated message sent to a meeting (below);
  `POST /api/m/voice/dictee/add {de, vers}` and `POST /api/m/voice/dictee/ignore {de}` answer the list to check (below).
- A dictated message (prefix `[voice] `) carries a hidden note `[corrections: …]` (`[corrections : …]` in French) for the Producer.
- The dictation interface lives in the desk core (`web/static/dictation.js`, fields of the windows: `web/static/desk-ui.js`) and shows only while this module is on:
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
| `python3 ~/voice/corrections.py --merge-candidates` | Once after an upgrade: pending candidates of the same core and meant text merged into one row (dictations joined, a dictation in two rows counted once), promoted when they reach the threshold; a second run changes nothing | 0 |
| `python3 ~/voice/corrections.py --faux "<heard>"` | `faux` + 1 of the entry that corrects it | 0, 1 unknown |

| Rule | Detail |
|---|---|
| Core | the heard text is reduced before anything else (`corrections.core`): a word at its start or end is dropped when it is common, is not a word of the meant text and dropping it does not lower the spelling similarity (`le cloud MD`, `de Cloud MD` → `cloud MD` for `CLAUDE.md`; `home lab` kept for `homelab`, `Cloud Code` kept for `Claude Code`). Candidates are keyed on the core: variants of one mishearing count together |
| Threshold | `SEUIL` = 2 dictations when the meant text is a name (each word has a capital or a digit, or is not a common word); `SEUIL_PLAIN` = 3 when it has an ordinary word (`coût API`): `corrections.needed` |
| Refused | empty, same text on both sides, more than 4 words or 80 characters; **a common word alone** (case-insensitive, after the core: `le cloud` → `Claude` is refused) from `voice/common-words.txt` (shipped, FR + EN), the host's word lists when present (`/usr/share/dict/{words,french,american-english,british-english}`, `/usr/share/hunspell/{fr_FR,en_US}.dic`) and the instance's `dictee-mots-courants.txt` (`MAESTRO_DICTEE_COMMUNS`, words separated by spaces or lines, `#` comments); **a variant in the refusals**, whatever its target |
| Refusals | `dictee-refus.json` (`MAESTRO_DICTEE_REFUS`, next to the list): `{"version": 1, "refus": [{"de", "vers", "date", "origine": "suppression" \| "refus"}]}`. Written by the desk for each variant of an entry the Director deletes (before the list is rewritten: an unreadable refusals file blocks the deletion), and by `--refuse` |
| Candidates | `dictee-candidats.json` (`MAESTRO_DICTEE_CANDIDATS`): `{"version": 1, "candidats": [{"de", "vers", "n", "dictees": [last 10 ids], "premier", "dernier", "exemples": [≤ 3 sentences]}]}`; 5,000 pending at most (oldest dropped) |
| Writing | lock `dictee-corrections.json.lock` (`flock`) shared by the desk and the command; list: `.bak` then atomic write (`.tmp` + rename), permissions kept (new file: 0644), one entry per line, JSON re-checked. The voice service only reads, and reloads on change |
| Producer | `maestro/.claude/settings.json`: `Bash(python3 ~/voice/corrections.py:*)` allowed; `Edit` of the refusals and candidates denied |

**The Director's retouches** (no tokens): the page carries `{"said": <text received>}` among the fixes of every
dictation (reviewed in the pop-up, then Validate or "To the input box" and Send, and the direct send, which has no
review: nothing to learn then, but the message is kept in the journal) up to `POST /api/send`; the module's `on_send`
hook calls `dictee.learn(sent text, fixes)`. The meeting window, which does not go through `/api/send`, posts the same
`{text, fixes}` to `POST /api/m/voice/dictee/learn` once its message is sent. `dictee.learn` loads `voice/corrections.py`
from the engine (`../../voice`, or `MAESTRO_VOICE_CODE`; absent → nothing learnt, line in the desk's log):

| Signal | Detail |
|---|---|
| Retouche | `corrections.edit_pairs`: word alignment (`difflib`) of the dictated and sent texts (a dotted name such as `CLAUDE.md` is one word); a replaced group of 1–3 words on each side; a single common word replaced takes in the unchanged neighbours that are part of the name in the sent text (capital or digit: `Cloud Code` → `Claude Code`, not `Cloud` → `Claude`); close in spelling (`EDIT_RATIO` 0.7 on folded texts) or joined into one name; not a case, accent or punctuation change, not a plural, not a rewritten passage → `corrections.propose(heard, meant, context = sent text)`: same threshold and rules as `--propose` |
| Undone correction | `corrections.wrong_fixes`: a fix of the list whose `vers` is no longer in the sent text while its heard text is back → `faux` + 1 of that entry (never learnt the other way) |
| Log | `dictation, retouches: 'Maïstro' -> 'Maestro' counted` in the desk's log (only when a pair is found) |
| Private journal | `dictee-retouches.jsonl` next to the list (`MAESTRO_DICTEE_JOURNAL`), mode 600, private to the instance: one line per dictated message, retouched or not, `{"t", "said", "sent", "applied": [vers of the list's fixes], "pairs": [[heard, meant, status]]}`; past 2 MB (`JOURNAL_MAX`) the older half is dropped. Replay after a change of the rules: `python3 ~/voice/backfill.py --journal [<file>]` (each retouch through `edit_pairs` and `propose` again, once per message; prints `N dictated message(s) read; added: …, counted: …`) |

Covered: every field that sends to the Producer through `/api/send` (console, pop-up, decisions, to-do questions)
and the meeting window. A correction made later, in the conversation, is learnt by the nightly backfill (below).

« Dictée » tab: the « utilisée » column shows `vu`, the real uses (`dictee-stats.json`, counted by the desk at each
dictation); the list's own `vu` field is no longer shown. An entry added automatically (`"auto": true`) has an
« auto » badge (tooltip: learnt from two dictations, deleting it = never comes back).

**Backfill** from past sessions (`voice/backfill.py`, no tokens):
`python3 ~/voice/backfill.py [--sessions <folder of Claude Code *.jsonl>]... [--dry-run | --new] [--file <list>]`.

| Step | Detail |
|---|---|
| Read | every `*.jsonl` of the folders, recursively (`--sessions`, repeatable; default `MAESTRO_DICTEE_SESSIONS`, paths separated by `:`, else `~/.claude/projects`): user messages starting with `[voice] ` (`[dictated] `, `[dictée] `), hidden `[corrections : …]` note and place mention removed, and the Producer's text reply up to the next real user message (tool results, thinking, sidechains skipped; 12,000 characters at most). A dictation repeated by a resumed session counts once, with its longest reply |
| Pair | a group of 1–3 words of the dictation that the reply does not contain, close to a group of the reply that the dictation does not contain: same first letter, folded texts (no accents, case, separators) of similar length with `difflib` ratio ≥ 0.8, or the same letters when the reply joins the words into one name (`home lab` → `homelab`). A dotted name is one word (`CLAUDE.md`). The reply side is a name: one word that is not common or has a capital, or several words each with a capital or a digit (`Claude Code`), or a term of several words with at least one capital or digit that shares no word with the heard group (`coûts a pi` → `coût API`; not `Maïstro sur` → `Maestro sur le`). Not: plural or feminine endings, hyphenated words split by the dictation; the shortest heard group wins (`Kalvor` rather than `Kalvor est`), the closest reply group per heard group |
| Keep | seen in `SEUIL` (2) distinct dictations, one target per heard text (the most frequent; others reported as ambiguous), grouped on the core of the heard text (`corrections.core`), not already in the list (`already in the list`, or `the list corrects it to "…"`) and `corrections.check` on the core (common word alone, refusals, length) |
| Write | `--dry-run`: printed, nothing written. Otherwise each dictation goes through `corrections.propose` (same lock, `.bak`, atomic write): printed `added`, `conflict` or `refused`, `skipped (already in the list)` on a second run; last line `added: N` |
| Nightly | `--new`, unit `maestro-dictee.timer` (user, module `voice`, 04:30, `Persistent`): only the session files whose size or modification date changed since the last run (state `dictee-backfill.json` next to the list, `MAESTRO_DICTEE_BACKFILL`); every pair, even seen once, that is not in the list nor refused goes through `corrections.propose`, which counts it once per dictation across nights and adds it at its threshold. One line: `N session file(s) changed, M dictation(s) read; added: …, counted: …, skipped: …`. Installed and enabled by `install.sh --voice`; after an upgrade by `deploy.sh`, enable it once: `systemctl --user enable --now maestro-dictee.timer` (user of the Producer) |

**List to check** (« À vérifier » at the top of the « Dictée » tab): what the automatic learning cannot decide, for the
Director to settle in one click. Written each night by `backfill.py --suspects` (second command of
`maestro-dictee.service`) into `dictee-suspects.json` next to the list (`MAESTRO_DICTEE_SUSPECTS`, mode 600), 100 at most,
sorted by count; `/api/memory` shows 50, without what the list or the refusals now cover.

| Source | Detail |
|---|---|
| `candidat` | a pending candidate (`dictee-candidats.json`), whatever its count, with its meant text as suggestion |
| `retouche` | a group the Director retouched (private journal) that the learning refused: rewritten, too far in spelling (`et d'or` → `dehors`), common word |
| `inconnu` | a word of 4+ letters (checked part by part: elision cut off, `j'avais` → `avais`, and split on hyphens, `Peux-tu` → `Peux` + `tu`; only the remaining part is shown) missing from the word lists and from the Producer's reply, in 2+ dictations; only when the lists hold `OOV_MIN_DICT` (20,000) words (a host word list installed: `/usr/share/dict`, hunspell), else this source is off; suggestion = the closest vocabulary term |

Correct (the input is prefilled with the suggestion; Enter = Correct): `dictee.add` adds `{"de": [heard], "vers": typed,
"ajoute"}` (no `auto`), or the variant joins the entry that already goes to that text; refused if the heard text is already
corrected, empty, over 80 characters or 4 words. Ignore: `dictee.ignore` writes the heard text to the refusals
(`"origine": "ignore"`): never shown nor learnt again (a refusal also blocks a variant whose core differs).

**Vocabulary of the instance** (`dictee-vocabulaire.txt` next to the list, `MAESTRO_DICTEE_VOCABULAIRE`; one term per line,
`#` comments, 4 words and 80 characters at most): names of projects, machines and tools the dictation mangles. The
backfill takes each term as a target even when the Producer's reply does not repeat it (same spelling rules as the
reply's names); a meant text of the vocabulary needs `SEUIL` dictations (a name); the list to check suggests the closest
term. Private to the instance: never in this repository.

Not verified: in a browser (the « À vérifier » section, its Correct / Ignore buttons and the typed text kept across refreshes, the direct send carrying `{said}`, the meeting window posting to `dictee/learn`); on the real host (the journal, the nightly timer and its default sessions folder, the command, the desk deletion writing the refusals, the system word lists, the
backfill on the real sessions).

## Settings

| What | Where | Default |
|---|---|---|
| Enable | `./install.sh --voice` (service and module), or `maestro module voice on`: `"modules": ["voice"]` in the instance `config.json` (or `MAESTRO_MODULES=voice`) | off |
| Service address | `MAESTRO_STT_URL` (e.g. `http://127.0.0.1:8741`) | none: dictation unavailable |
| Correction list | `MAESTRO_DICTEE_CORRECTIONS` | `~/.dispatch/files/dictee-corrections.json` |
| Usage counters | `MAESTRO_DICTEE_STATS` | next to the list |
| Refusals, candidates, local common words | `MAESTRO_DICTEE_REFUS`, `MAESTRO_DICTEE_CANDIDATS`, `MAESTRO_DICTEE_COMMUNS` | `dictee-refus.json`, `dictee-candidats.json`, `dictee-mots-courants.txt` next to the list |
| Sessions read by the backfill | `MAESTRO_DICTEE_SESSIONS` (folders separated by `:`, in `env/voice.env`) | `~/.claude/projects` |
| Nightly backfill state | `MAESTRO_DICTEE_BACKFILL` | `dictee-backfill.json` next to the list |
| List to check (private) | `MAESTRO_DICTEE_SUSPECTS` | `dictee-suspects.json` next to the list |
| Vocabulary of the instance (private) | `MAESTRO_DICTEE_VOCABULAIRE` | `dictee-vocabulaire.txt` next to the list |
| Journal of the dictated messages (private) | `MAESTRO_DICTEE_JOURNAL` (desk and `backfill.py --journal`) | `dictee-retouches.jsonl` next to the list |

The speech model (about 600 MB) is licensed CC BY 4.0: see `NOTICE`.
