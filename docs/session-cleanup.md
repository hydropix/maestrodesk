# Session cleanup: keys, restart, recovery

Parent: [architecture](architecture.md)

Resetting the Producer's conversation (`MAESTRO_SESSION_RESET` = `manual` or `auto`, `SessionReset` in `web/session_reset.py`, keys in `web/producer_tmux.py`):
handoff instruction, note, `/clear`, `/rename`. This page says what is typed in the Producer's terminal, and what
happens when the desk stops in the middle.

## Steps

| `step` | `phase` | Meaning |
|---|---|---|
| `pending` | — | Waits for calm: Producer idle, nobody writing in the desk, input area of the terminal empty, no [answer to a decision card](answer-queue.md) waiting (the automatic rule does not start either). From the instruction on, such an answer waits for the end of the cleanup |
| `pending` | `ask` | The handoff instruction is being pasted and sent |
| `handoff` | — | Waits for the note and the end of the turn (`HANDOFF_TIMEOUT` = 900 s) |
| `clearing` | `typed` | `/clear` is being typed, Enter **not** pressed |
| `clearing` | `entered` | Enter pressed, or about to be; waits for the new transcript |
| `clearing` | `rename` | Session reset; `/rename <title>` is being typed |

The state is in `session-reset.json` (`MAESTRO_RESET_STATE`); each phase is saved **before** its keys. `/api/state`
(`session.step`) and `/api/presence` (`reset_step`) show the step: `maestro-events` does not write until it is over.

## What the desk shows

No gauge, button nor setting: the automatic rule needs nobody.

| Where | What |
|---|---|
| Conversation | Line "handover note requested", then "New session"; an [answer to a decision card](answer-queue.md) that waits for the end is marked "queued" |
| `/api/state` `session` | `mode`, `step`, `wait` (why it waits), `last` (`at`, `ok`, `by`, `error`: result of the last one); also `context`, for the price of an aside |
| Log of `maestro-web` | `session cleanup: …`: reason of a failure, resumed request; `auto cleanup: …`: thresholds |

On request (`manual`, or a request lost by a restart: `deploy.sh` prints the command): `POST /api/session/reset`
`{"action": "request"}`, `"cancel"` to give up while it is not `clearing`.

## Rules for the keys

| Rule | How |
|---|---|
| The input area is read before each key | `dispatch/tmuxscreen.input_text` on `capture-pane -e`: text between the last two rules, without the greyed suggestion; `None` = no input area recognised (menu, dialog), never taken for "empty" |
| Nothing is typed over somebody's text | Instruction and `/clear` need an empty input area; otherwise the request waits (reason in `session.wait`), `handoff` until its timeout |
| Nothing but our text is submitted | Enter only if the area holds exactly the command, read again after the 0.8 s of the command menu, or our paste alone (`[Pasted text #1]`, the instruction itself); the later Enters (nothing received) too |
| Nothing but our text is erased | `C-u` only if the area holds exactly the command. Given up without a restart too: the command is withdrawn; screen unreadable at that moment = settled like an interruption (`Unsettled`) |
| No `/clear` without a note up to date | Note written after the instruction, turn over, no message from the user since, and nothing else received after the note (`[event]`, end of a background wait: `note_stale`); otherwise back to `pending`, new note |

A message sent by the user from the desk still clears the input area first (`send_to_maestro` without `keep_typed`).

## Stop of the desk (SIGTERM)

`stop()` starts nothing new and waits for the keys in progress: 45 s at most (`STOP_RESET`). The launches and messages it
also waits for, the refusals and the limit of systemd: [deploy](deploy.md#stop-of-the-services).
`deploy.sh --restart` waits before that ([deploy](deploy.md#session-cleanup-in-progress)).

## Start after an interruption

Killed anyway (crash, `SIGKILL`): `load()` finds the phase and `_recover` settles it from the loop, 3 s after startup,
under the tmux lock, whatever `MAESTRO_SESSION_RESET` says now (`off`: line erased, request cancelled).

| Phase found | On the screen | What is done |
|---|---|---|
| `ask` | Instruction in the transcript | Goes on in `handoff` |
| `ask` | Empty for 20 s | Back to `pending`, sent again after the usual checks |
| `ask` | The instruction in clear, alone | Erased, back to `pending` |
| `typed` | `/clear`, or empty for 20 s | Erased; back to `handoff`: every check again, then `/clear` (it had never been submitted) |
| `entered`, or state of an older version | `/clear` | Erased, cleanup abandoned: never submitted a second time |
| `entered` | Empty, no new transcript for 20 s | Abandoned, "check the session" |
| `rename`, or any after `ask` with a new transcript born from the old one (`derived-from`) | — | Success; our leftover command erased, `/rename` if the area is empty |
| any | Any other text | Left as it is, abandoned with a message |
| any | Input area unreadable for 120 s | Nothing typed, abandoned with a message |

An abandoned automatic cleanup is decided again by the automatic rule; a requested one has to be asked again.

## Limits

- Desk killed between the paste of the instruction and Enter: Claude Code shows `[Pasted text #1]`, which cannot be told
  from a paste of the user. It is left, the message says so, and `maestro-events` waits until somebody clears the line
  (a message sent from the desk clears it).
- The reading and the key are two tmux commands: a character typed in the few milliseconds between them is not seen.

## Not verified

- Screens read on a real Claude Code 2.1.354 in tmux (2026-12-23): empty area, `/clear`, `/rename`, pasted text, `C-u`,
  a start-up dialog. The whole cleanup, its interruption and its recovery are tested with a simulated terminal only
  (`tests/test_nettoyage_interrompu.py`); a real restart of `maestro-web` during a cleanup has not been tried.
