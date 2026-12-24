# desk-clip

Parent: [clipboard of the module `screen`](../../modules/screen/clip.md)

Small program of a Windows PC displayed on the desk: gives it, over SSH, the clipboard of the signed-in user, which an SSH session cannot
reach. It does nothing by itself.

## Installing

On that PC, with the account that is signed in on its screen **and** used by SSH. No administrator rights, no download: compiled there
from `desk-clip.cs` by the compiler of the .NET Framework 4 (part of Windows).

```
powershell -NoProfile -ExecutionPolicy Bypass -File tools\desk-clip\desk-clip.ps1
```

| Option | Effect |
|---|---|
| (none) | Installs, or brings up to date; again = no change |
| `-Check` | Writes nothing. 0 = in place and up to date, 1 = missing or different |
| `-Remove` | Stops it, deletes the task and the files |
| `-CompileOnly <folder>` | Compiles there only (tests) |

Exit code: 0 done, 2 failure, 3 another account is signed in on the screen.

| What is added | Detail |
|---|---|
| `%USERPROFILE%\Tools\desk-clip\` | `desk-clip.exe` (relay started by SSH), `desk-clipw.exe` (same source without a window), `source.sha256` |
| Scheduled task `Desk-Clip` | **No trigger**: not at logon, not on a timer. Started by the relay when the desk shows this PC; ordinary rights, session of the user |

No restart needed after an install, which stops the programs of the previous version.

## When it ends

| Program | Ends |
|---|---|
| `desk-clip.exe relay` (one per connection, 16 at most) | With its SSH connection; when `desk-clipw.exe` leaves; after 3 min without a request (the desk asks something every minute, and gives up after 150 s) |
| `desk-clipw.exe serve` | 60 s after the last connection |

## How it is protected

| Point | Rule |
|---|---|
| Pipe `desk-clip-<SID of the user>` | This user only (access list); other computers refused (`PIPE_REJECT_REMOTE_CLIENTS`); first instance only, and the relay checks its owner. No port |
| Reading | On `copy`, once per `arm`, within 5 s, and only if the clipboard changed after `arm`. Not when marked as confidential ([marks](../../modules/screen/clip.md#what-happens)) |
| Writing | On `paste`, only if nothing newer was copied since the last exchange. Marked: out of the Windows history and synchronization |
| Traces | No file, no log, no text in an error |

Who has this account on this PC (SSH included) can use it, as they can already read this clipboard.

| Line | Answer |
|---|---|
| (connection) | `0 ready 1` (1 = version) |
| `<n> ping`, `mark`, `arm` | `<n> ok` |
| `<n> copy` | `<n> text <base64>`, `none`, `secret`, `other` (image, file), `long`, `busy`, `bad` (no `arm`) |
| `<n> paste <base64>` | `<n> set`, `kept` (something newer), `busy`, `bad` |

Text is UTF-8. An image would be a new state and a new operation: the desk ignores what it does not know.

Test: `python tests/test_desk_clip.py` on a Windows PC (25 s; a clipboard of its own, nothing installed).
