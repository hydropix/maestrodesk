# Clipboard between two PCs

Parent: [module `screen`](README.md). Helper of the PC displayed: [tools/desk-clip](../../tools/desk-clip/README.md).

Ctrl+C, Ctrl+X and Ctrl+V in the card of a screen work as in a window of the same PC, both ways. Text only for now (1 million
characters at most). Off by default; a machine without the helper, or a page without the script, works as before.

| What it needs | Where |
|---|---|
| Helper installed on each PC displayed (Windows, `shell` `cmd` or `powershell`) | that PC: [desk-clip.ps1](../../tools/desk-clip/README.md#installing) |
| `"screen_clipboard": ["pc-a"]` (names of `screen_urls`) | `$MAESTRO_INSTANCE/config.json`; read again at each refresh of the desk |
| Script in the page of the tool (`still.js` and `clip.js`, one file) | [still_install.py](still.md#installing), again if `still.js` alone was installed |
| Desk opened through Cloudflare Access | Same rule as the [module `run`](../../docs/run.md#server-side). With any other sign-in the keys stay as before |

## What happens

| Key | Path |
|---|---|
| Ctrl+C, Ctrl+X | The page holds the key; the helper notes the number of its clipboard (`arm`, no content read); the PC gets the key; the helper waits for a new copy, 1 s at most, and gives it back; the desk writes it to the clipboard of the viewer |
| Ctrl+V | The browser hands the text over with its `paste` event (no permission asked); the helper puts it in the clipboard of the PC; the PC gets the key |
| Keys typed meanwhile | Kept, then given in order |

| Case | Rule |
|---|---|
| Something newer was copied on the PC since the screen got the focus, whatever the way | Ctrl+V pastes that; nothing is replaced |
| Text of the viewer unchanged since the last exchange | Not sent again: Ctrl+V pastes what the PC has |
| Copy marked as confidential on the PC | Stays there; the card says so. Marks read: `ExcludeClipboardContentFromMonitorProcessing`, `Clipboard Viewer Ignore`, `CanIncludeInClipboardHistory` = 0, `CanUploadToCloudClipboard` = 0 |
| Image, file | Not sent; the card says so; the key works on the PC alone |
| PC that does not answer in time (1 s for a copy, 5 s for a paste) | Ctrl+C: the copy is made on the PC only, and the card says so. Ctrl+V pastes nothing, and says so: it would be an older copy. The next ones as without the helper; tried again after 1 min, then less often (10 min at most) |
| Copy, then another program at once | Meant to be written all the same: the browser is asked while the desk still has the focus ([not verified](#not-verified)) |
| Ctrl+Shift+V, menus and mouse, Ctrl+Insert | Untouched: only the three keys cross |

## Path and protection

Page of the tool (`clip.js`) → desk page (`static/screen.js`) → `POST /api/m/screen/clip` (`screen_clip.py`) → `ssh`, standard
input → helper. No new port, no password.

| Point | Rule |
|---|---|
| When | Only on a real press of the three keys, in the frame that has the focus. The helper never watches the clipboard: focus only reads a number (`GetClipboardSequenceNumber`), a content is read only after `arm`, and only if it is new |
| Who | Route: same origin, `Sec-Fetch-Site: same-origin`, no token, Cloudflare Access identity, not from the host. A connection belongs to its identity |
| Which PC | `screen_clipboard`, in the registry, over SSH |
| Kept | Nowhere: no file, log, error text, command line nor browser console. The desk page keeps a hash of the last text. On the PC, the pasted text is marked so that Windows leaves it out of its history (Win+V) and of its synchronization |
| Seen by the page of the tool | What you paste (it already receives your keys); not what comes back from the PC |
| Seen on the way | Host of the desk, in memory (it could go to its swap), and **the proxy that ends https in front of the desk (Cloudflare)**, like everything on the desk |

Limits: a password manager that does not mark its copies is not recognised. Text that arrives on the PC of the viewer is an
ordinary copy: its Windows history may keep it. Text of the viewer never seen before, brought back to the screen after a copy made on the
PC, replaces that copy at Ctrl+V. The same text copied again by the viewer after a copy by mouse on the PC is not seen as new.

## Messages

Between the page of the tool and the desk, one exact origin each way, never `*`.

| Message | From → to |
|---|---|
| `DESK_CLIP_READY`, `DESK_CLIP_FOCUS`, `DESK_CLIP_OTHER` | page → desk: script there; focus gained; what the viewer has is not text |
| `DESK_CLIP_MISSED` | page → desk: key given to the PC without waiting any more |
| `DESK_CLIP_ON`, `DESK_CLIP_OFF` | desk → page: helper answers, or no more |
| `DESK_CLIP_ASK` `{requestId, op, text?}` | page → desk, `op`: `arm`, `copy`, `paste` |
| `DESK_CLIP_ANSWER` `{requestId, state}` | desk → page, never with the text |

Route: `{machine, session, op, text?}`, `op`: `open`, `close`, `ping` (every minute), or one of the helper → `{state, text?}`. One `ssh` per card,
closed with the stream, or after 150 s without a request; 8 at most. The helper also ends by itself
([when](../../tools/desk-clip/README.md#when-it-ends)).

## When it fails

Each failure seen by the server is one line of the journal of the desk (`journalctl --user -u maestro-web`), never with the text:
`module screen: clipboard of pc-a, open failed: nobody signed in on the PC, or helper task missing (code 3)`.

| Reason | Meaning |
|---|---|
| `no answer from the PC in time` | Connection open, but no answer: 20 s for the start of the helper, 6 s for a request |
| `... (code N)` | `ssh` ended. 255: SSH itself; 1: helper not installed or stopped on an error (also any code of the helper when the SSH shell is PowerShell); 3: nobody signed in, or task missing; 4: pipe held by another account; 5: helper left without a request for 3 min; other: connection lost |
| `clipboard of the PC used by another program`, `request refused by the helper` | Answers `busy` and `bad` |
| `connection closed`, `not set for this machine`, `too many connections`... | Refused by the server. `an unknown PC`: request refused before its machine was read, or machine not in `screen_clipboard` |

Not in the journal: what the rules above keep on purpose (nothing new, confidential, image, too long, something newer), and what only the
browser sees (its own waits, shorter than those of the server; its refusal to write to the clipboard): the card says it.

Tests: `tests/test_screen_module.py` (`ClipServer`, `ClipRules`, `test_clipboard_*`: fake SSH and PC, real keys in Chromium),
`tests/test_desk_clip.py` (real helper, on a clipboard of its own, Windows only).

## Not verified

- With a real tool, a real PC and a real desk behind Cloudflare Access: delay felt on Ctrl+C and Ctrl+V, full screen with captured keys.
- Ctrl+C then another program at once (Alt+Tab): tests only move the focus inside the desk.
- Helper started by its scheduled task from SSH, in the session of the user; PC locked, or with nobody signed in.
- Pipes of the real SSH server of Windows: the test makes overlapped ones itself. PC cut from the network during a connection.
- Marks of real password managers; Firefox and Safari; Mac as the viewer (Cmd is not Ctrl: nothing is intercepted).
- `tests/run.sh` does not run the Windows test: run it by hand on a PC after a change of the helper.
