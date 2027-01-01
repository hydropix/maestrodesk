# One-year token on a worker PC

Parent: [install](install.md#6-worker-pcs). Related: [configuration](configuration.md) · [quota](quota.md) · [guards](guards.md).

The classic login of a PC (`claude auth login`) lasts about 30 days and is redone by hand. A token of `claude setup-token` lasts
one year. It is optional, PC by PC; a PC without it is followed as before. **Never on the host**: the Producer's session needs a
classic login (Remote Control refuses this token).

| Subject | Detail |
|---|---|
| Where the token is | User environment variable `CLAUDE_CODE_OAUTH_TOKEN` of the Windows account used by SSH. It wins over the classic login, which can stay in place |
| Where its end date is | `token_until` (`YYYY-MM-DD`) of the machine in `~/.dispatch/config.json` on the host. The date is declared by hand: no documented way to read it |
| How the check knows | `dispatch/health_check.py` (08:00) runs `Test-Path Env:CLAUDE_CODE_OAUTH_TOKEN` over SSH, in the environment the tasks get. Only the presence is read, never the value |
| What it writes | `~/.dispatch/health.json`, entry of the PC: `login: "token"`, `warn_days`, `expires` (declared day, 12:00 UTC; absent without a readable date) |

## What is said

| Situation | Daily check | Badge of the PC |
|---|---|---|
| Declared end 14 days away or more | valid until, days left | none (the date is in the description of the dial) |
| Less than 14 days (`TOKEN_WARN_DAYS`) | [reminder on the phone](#reminder-before-the-end) | days left |
| Passed | alert every day, non-zero exit | "end date passed" |
| No `token_until`, or not a date | said on the line of the PC, no alert | "token: end date to declare" |
| Claude answers with an error | alert with the message; if the token is refused, renew it (`claude auth login` would not help) | "token to check" |
| `token_until` declared, variable absent | classic login followed, the date is ignored | as for a classic login |

Only Windows PCs (`shell` `cmd` or `powershell`) are read, as for the classic login.

## Reminder before the end

Same rule for the one-year token, the classic login of a PC and the login of the host (both less than 5 days, `WARN_DAYS`).

| Subject | Detail |
|---|---|
| What is sent | Notification of the desk (Web Push) on the subscribed devices: days left, account, machine, what to do. Exit 0: no [failure alert](install.md#failure-alerts) |
| How often | At most one per day and per login, even if the check is run again (`~/.dispatch/health-reminder.json`) |
| No device got it (none subscribed, `push_subject` empty, sending refused) | The check fails: the reminder goes out through the failure alert, with the reason. Tried again at the next check |
| `MAESTRO_QUIET_HOURS` | Not applied: a check missed at 08:00 runs, and may notify, when the host starts |
| What stays a failure | Login expired, error of Claude, login of the host unreadable. In the same run, a reminder of another PC is still sent |

## Installing

1. On the PC, in the Windows session of the account used by SSH (`User` of `~/.ssh/config` on the host), open PowerShell and run
   `claude setup-token`. Sign in, in the browser, with the Claude account named by `account` of this machine in the registry.
2. Start menu, "Edit environment variables for your account", **User variables**, New: name `CLAUDE_CODE_OAUTH_TOKEN`, value = the
   token. Not `setx` nor a command with the token in it: it would stay in the history of the shell. Then copy something
   else (and empty Win+V if the clipboard history is on) and close the PowerShell window.
3. On the host, add the end date to the machine in `~/.dispatch/config.json` (or ask the Producer to): the day of step 1, one year
   later.

   ```json
   "my-pc": { "host": "my-pc", "shell": "cmd", "claude": "claude", "token_until": "2027-06-30" }
   ```

The new value is used by the next SSH connection. The programs already open on the PC keep the old environment.

## Checking

On the host, as the user that runs the Producer:

| Command | Expected |
|---|---|
| `ssh my-pc "powershell -NoProfile -Command Test-Path Env:CLAUDE_CODE_OAUTH_TOKEN"` | `True`. Never print the variable itself |
| `~/dispatch/.venv/bin/python ~/dispatch/health_check.py` | `my-pc : OK, one-year token valid until …`; the desk follows at its next refresh |
| `~/dispatch/.venv/bin/python ~/dispatch/quota_probe.py` | the account of the PC is listed, with its 5 h usage (an account shared with the Producer is read on the host, not on the PC) |

## Renewing

Steps 1 to 3 again: edit the variable instead of creating it, and change `token_until`.

## Going back to the classic login

1. On the PC, same window as step 2: delete `CLAUDE_CODE_OAUTH_TOKEN`.
2. In a new PowerShell window: `claude auth login`, if the classic login has lapsed.
3. On the host, remove `token_until`, then run the check.

Deleting the variable does not revoke the token. How to revoke one is not described in the documentation of Claude Code (read on
2026-12-31).

## Limits

- The variable applies to every Claude Code started by this Windows account, not only to the tasks: no Remote Control and no
  claude.ai connectors there, the MCP servers configured on the PC still work
  ([documentation](https://code.claude.com/docs/en/authentication)).
- Every program of the account, tasks included, can read the variable; Windows keeps it unencrypted in the registry of the account. The
  [secret files](guards.md#secret-files) rules cover files only.
- The token of the free discussions (`~/.dispatch/chat-token` on the host) is another one; its end is not followed.

## Not verified

- With a real token: the call of the tasks, and the `rate_limit_event` with both windows (`five_hour`, `seven_day`) that the quota
  probe reads. By reading only: the probe and the tasks inherit the environment of the SSH session, `--setting-sources ""` leaves
  out settings files, not variables, and `--bare`, which ignores this token, is not used. The third command above settles it.
- That a new SSH connection sees a user variable just added, without restarting `sshd`. The first command above settles it.
- The badge in a browser (its texts are tested in node).
