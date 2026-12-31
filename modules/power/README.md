# Module `power` (off by default)

Parent: [modules](../../docs/modules.md). Related: [module `run`](../../docs/run.md) · [SECURITY](../../SECURITY.md).

"Shut down" on the first line of the card of each Windows PC (its pane in the card « Machines »; its row only says that a shutdown
is under way), on a PC and on a phone: confirmation, 15 s to cancel, full
shutdown of Windows without forcing any application, then the state until the PC no longer answers.

## Turning it on

| Step | Where |
|---|---|
| Desk opened at its Cloudflare Access address; anything else answers 403 (same rule as [`run`](../../docs/run.md#server-side), shared code `web/person.py`) | `web_auth`, [configuration](../../docs/configuration.md) |
| `"modules": [..., "power"]` | instance `config.json` |
| Machine to leave out: `"power_off": false` on it (any value other than `true` leaves it out) | registry `~/.dispatch/config.json`, `machines` |
| Restart the desk (`maestro-web`) | [deploy](../../docs/deploy.md) |

## Which machines

| Machine | Button |
|---|---|
| Registry machine with `shell` `cmd` or `powershell`, reached over SSH | Yes; disabled while its card says off |
| The host (`transport` or `host` = `local`), a `posix` machine, one with `"power_off": false` | None, and the server refuses (403) |
| Entry whose SSH address is one of the host's own | The server refuses: the address can be bound locally (`own_address`) |

## What happens

| State | Meaning |
|---|---|
| Confirmation | Names the PC, lists its running tasks and open meetings, says that someone may have to be there to turn it on. Focus on Cancel; button active after 1.5 s; Enter never confirms. Something started since the list was shown: 409, new list, new confirmation |
| `countdown` | 15 s, held by the server. Cancel in the window; closing the window does not cancel, the line on the card opens it again (from any browser). A desk restart cancels (`interrupted`) |
| `new_work` | A task or meeting started during the delay: nothing is sent |
| `sending`, `stopping` | Command sent. The SSH port is tried every 4 s |
| `off` | 3 failed connections in a row: the PC no longer answers. A network cut looks the same. Forgotten when `metrics.json` reads the PC online again |
| `still_on` | Still answers after 3 min: names the applications that asked Windows to wait (event 10001 of `Microsoft-Windows-Winsrv`, read only; some of them do it at every shutdown without holding it back). Followed for 1 h (`given_up` after): the shutdown can still complete once they are closed |
| `refused` | Code of `shutdown.exe`: 1191 or 1271 (another user signed in, session locked), 1190 (already scheduled), 5 (rights). 1115 (already under way) is followed like ours |
| `failed` | SSH did not reach the PC: nothing sent |
| `lost` | Desk restarted after sending: result unknown |

## Command

`%SystemRoot%\System32\shutdown.exe /s /t 0`, the only one, written in `web.py`: the page sends a machine name.

- No delay given to Windows: "If the timeout period is greater than 0, the /f parameter is implied"
  ([shutdown](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/shutdown)), and `/f` closes
  applications without saving. The delay is therefore held by the desk, and `/f` is never used, not even on a refusal.
- Without `/f`, an application with unsaved work keeps the shutdown in progress until the user decides
  ([InitiateSystemShutdownEx](https://learn.microsoft.com/en-us/windows/win32/api/winreg/nf-winreg-initiatesystemshutdownexw)).
- `/s` without `/hybrid`: full shutdown, no fast startup, sleep nor hibernation.
- `ssh` passes on the low byte of the exit code only (1191 arrives as 167): `windows_code` finds the full one.

## Server side

| Route under `/api/m/power/` | Effect |
|---|---|
| `POST check` `{machine}` | `{busy: [{id, kind, title, project}], delay}`; changes nothing |
| `POST start` `{machine, seen: [ids]}` | Starts the countdown |
| `POST cancel` `{id}` | Until the command is sent, 409 after |
| `GET status?machine=` | Last operation, with `left` (s) |

`/api/state` has `power`: `{machines, ops}`. Journal `~/.dispatch/files/modules/power/power.jsonl` (mode 600): `start` (`who`, `ip`,
work under way), `send` (host, command), `still_on`, `end`. No MCP tool, no `desk_show` kind: agents cannot use it, and callers of
the host are refused.

Tests only: `MAESTRO_POWER_TEST_LOCAL`, `MAESTRO_POWER_DELAY`, `_STILL_ON`, `_GIVE_UP`, `_EVERY`, `_BACK`. Tests use a fake `ssh`.

## Not verified

- A real shutdown of a Windows PC from the desk: exit code, connection cut, time until "off", refusal when the session is locked,
  shutdown held back by an unsaved document. Checked on a real PC (2026-12-27): only the form of the `cmd` line (with another
  program) and the reading of event 10001.
- The identity behind Cloudflare Access on a real desk (tests use mode `none`).
