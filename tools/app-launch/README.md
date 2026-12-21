# app-launch

Parent: [docs/tasks.md](../../docs/tasks.md#hygiene)

Opens an application on the screen of the user logged in to a Windows worker PC. A worker arrives over SSH, in
Windows session 0, which has no desktop: a program it starts never appears on the screen
([docs/run.md](../../docs/run.md#gui-programs-long-and-interactive-commands)). The usual way round, a scheduled task created with
`schtasks /it`, is an arbitrary command, and the permission check of the workers refuses it. The PC's Claude
settings allow **this script only**; `schtasks` stays refused.

Reference copy: this repository, `tools/app-launch/`, installed per user in `%USERPROFILE%\Tools\app-launch\` (copy
`app-launch.ps1` and this file, then write `projects.json`).

```
powershell -NoProfile -ExecutionPolicy Bypass -File C:/Users/<account>/Tools/app-launch/app-launch.ps1 [-DryRun] [-Json] <path of the .exe or .lnk>
```

Forward slashes: the workers' Bash is Git Bash, which eats unquoted backslashes. Windows workers (machine `shell`
`cmd` or `powershell`) get this line in their preamble on the first launch of a task (slot `app_launch_rule` of
`prompts/worker/<lang>.md`, `core.app_launch_rule`).

## Project folders: `projects.json`

Next to the script, written by the human, one entry per project folder of this PC (the folders registered in the
dispatch registry for this machine), same format as `tools/unity-ensure/projects.json`:

```json
{ "ProjectA": "C:\\Projects\\ProjectA", "ProjectB": "D:\\Work\\ProjectB" }
```

The folders come from this file only, never from a parameter or an environment variable: a caller cannot widen
them. A missing file, or one without a usable absolute path, = exit 6.

## Checks (before anything is launched)

1. Refused as given: wildcards (`*`, `?`), UNC and device paths (`\\…`, `//…`), drive-relative (`C:foo`), relative
   paths, alternate data streams (`file:stream`), quotes and commas (`explorer.exe` parses commas, also refused in
   the resolved path), options other than `-DryRun` / `-Json`, a second argument
   (no arguments are passed to the application).
2. Resolved: `..` removed, then every link, junction or symbolic link of the path, **the item itself included**,
   replaced by its target (40 levels at most).
3. Inside a project folder (resolved the same way), with a separator after it (`proj-evil` is outside); the folder
   itself is refused; an existing file.
4. Extension `.exe`, or `.lnk`: the shortcut is read (`WScript.Shell`), refused if it carries arguments; its target
   goes through checks 1 to 3 and must be an `.exe`. The target is launched, not the shortcut.

## Launch

1. An `explorer.exe` in a session ≥ 1 (someone logged in), else exit 6.
2. Scheduled task `MaestroDesk-Launch-<id>` (current account, logon type `Interactive`, time limit 2 min), action
   `explorer.exe "<exe>"` with the exe's folder as working folder: the desktop shell opens it like a double-click,
   the task ends at once.
3. Started, then deleted in all cases (`finally`).
4. Waits up to 15 s for a process of that `.exe` (same full path) in a session ≥ 1.

| Exit | Meaning |
|---|---|
| 0 | launched (`started`, `pid`), or `-DryRun` checks passed (`target`) |
| 2 | no path given |
| 3 | refused (`refused`: reason); nothing launched |
| 5 | task run, but no process of the `.exe` seen after 15 s (single-instance app already open, Windows prompt on screen, failed start) |
| 6 | nobody logged in, `projects.json` missing or empty, or unexpected error |

`-Json` prints one JSON object: `exit`, `path`, `target`, `shortcut`, `refused`, `started`, `pid`, `dryRun`, `error`.

## Installing on a PC (the human, on the PC)

1. Copy `app-launch.ps1` and `README.md` to `%USERPROFILE%\Tools\app-launch\`; write `projects.json` there
   (example: `projects.example.json`).
2. In `%USERPROFILE%\.claude\settings.json` (the account the workers run under), add to `permissions.allow` the
   exact command prefix, with the real account name:
   `"Bash(powershell -NoProfile -ExecutionPolicy Bypass -File C:/Users/<account>/Tools/app-launch/app-launch.ps1:*)"`.
   Never a rule on `schtasks`, `Start-Process` or `powershell` in general. The rule covers the **Bash** tool; the
   preamble tells the workers to use it.
3. Check with a dispatch task on the PC: an `.exe` of a project opens on the screen; a path outside the projects is
   refused (exit 3).

The prefix rule only matches the command written exactly like this (absolute path, forward slashes). Another
spelling falls back to the normal permission check. The script folder and `projects.json` must not be writable by
the workers' tasks: anyone who can edit them can widen them.

The guard limits **where** the `.exe` lives, not **what** it does: a task that can write an `.exe` into a project
folder (a build) can then launch it with the user's rights, on the user's desktop.

Test: `tests/test_app_launch.py` (real script with `-DryRun` on a copy whose project folder is a test folder;
skipped without PowerShell; shortcut and junction cases on Windows only); the preamble line in
`tests/test_blocage.py` (`test_lanceur_appli`).

## Not verified

- The launch itself (scheduled task, `explorer.exe` on the desktop, process seen, task deleted): not run in the tests,
  which stop at `-DryRun`.
- That the application keeps running once the task is deleted (expected: `explorer.exe` hands it to the desktop
  shell and ends).
- The permission rule above through a real `claude -p` task in mode `auto` (same gap as `tools/safe-rm`).
- The equivalent rule for Claude Code's PowerShell tool: not documented, not tested.
- Symbolic links (need administrator or developer mode),
  `pwsh` 7: the tests ran on Windows PowerShell 5.1 only.
