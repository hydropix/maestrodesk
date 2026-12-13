# unity-ensure

Opens the Unity Editor on a whitelisted project in the interactive user session (workers arrive over SSH, session 0), waits until it is ready, and gracefully closes clean editors. Worker PCs.

Reference copy: Maestro repository `tools/unity-ensure/`, installed per user in `%USERPROFILE%\Tools\unity-ensure\`.

```
powershell -NoProfile -ExecutionPolicy Bypass -File %USERPROFILE%\Tools\unity-ensure\unity-ensure.ps1 -Project <name>|<project folder> [-CloseOthers] [-Close] [-StatusOnly] [-Json] [-TimeoutSec 600] [-MinFreeGB 12] [-BusyMinutes 10] [-OutDir <folder>] [-DialogAfterSec 60]
```

## Install on a PC
1. Copy `unity-ensure.ps1`, `unity-dialog.ps1`, `dialog-probe.ps1`, `open-project.ps1`, `projects.ps1`, `eval-close.cs`, `README.md` into `%USERPROFILE%\Tools\unity-ensure\` (keep `requests\`).
2. Write `projects.json` there (see `projects.example.json`): project name -> folder, the folders registered for this PC in Maestro's dispatch registry. This file is per PC and is the only place where paths live; it is never overwritten by an update.
3. Once per PC, from the user's account: `unity-dialog.ps1 -Install -Json` (scheduled task `Unity-Dialog-Probe`), and the scheduled task `Unity-Ensure-Open` (below) if missing.

| Exit | Meaning |
|---|---|
| 0 | editor open and ready (or closed, with `-Close`) |
| 2 | bad usage |
| 3 | a dialog waits for a human; nothing touched. Seen by `unity-dialog.ps1` (asked from 60 s after the editor start, then every 60 s while not ready: `dialogs[]` = `title`, `message`, `buttons`, `png`), reported by the editor, or suspected (not ready, log silent 3 min, and `unity-dialog` could not tell) |
| 4 | project ready, but another editor was kept (dirty, in Play, busy, worker in the folder, refused to quit) |
| 5 | timeout waiting for ready (a large reimport can take 15+ min; the editor stays open, call again) |
| 6 | editor unreachable / not open (`-StatusOnly`) / no interactive session / launcher failure / `projects.json` missing |
| 7 | refused: global lock held 120 s, or less than `-MinFreeGB` RAM free to open a second editor |

## How it works
- Opening: scheduled task `Unity-Ensure-Open` (created once with `schtasks /create ... /it`, interactive user, manual trigger) runs `open-project.ps1` in the desktop session. The script writes `requests\open.json` (a project name, never a path) and runs `schtasks /run`. Only the projects of `projects.json` are whitelisted (`-Project` = a name or the folder of one of them).
- Waiting: from `-DialogAfterSec` (60 s) after the editor process started, while it is not ready, `unity-dialog.ps1 -Project <folder> [-OutDir]` is run every 60 s (about 3 s each). Blocked -> exit 3 at once. A silent log with `unity-dialog` answering 0 (busy, no dialog) keeps waiting; probe impossible (exit 6) -> the 3-minute rule decides. `-DialogAfterSec 0` disables the probe.
- Ready = `unity status` lists the editor as `ready` and `editor status` (`editor_status` on older pipeline packages) says ready, not compiling, no domain reload.
- Closing = `eval-close.cs` run in the editor: it checks (Play stopped, no dirty scene or prefab, not compiling/importing) and calls `EditorApplication.Exit(0)` in the same call. Never a kill: if the editor does not quit within 90 s it is left alone and reported.
- "A worker uses the folder" = a Claude transcript written in `~\.claude\projects\<folder>` within `-BusyMinutes`, or a claude/codex/node/python process whose command line mentions the folder. An editor in that case is never closed.
- Global lock `requests\unity-ensure.lock` (two simultaneous calls wait in line).
- The Hub token in the Unity command line is never printed.

## unity-dialog: is the Editor stuck on a popup?
On Unity < 6000.7 the pipeline cannot report a modal dialog: every command, `editor_status` included, just times out. When a Unity command has not answered for about 60 s, call:

```
powershell -NoProfile -ExecutionPolicy Bypass -File %USERPROFILE%\Tools\unity-ensure\unity-dialog.ps1 [-Project <name>|<folder>] [-OutDir <folder>] [-Json] [-TimeoutSec 45] [-Install]
```

| Exit | Meaning |
|---|---|
| 0 | no modal dialog: the editor is busy (compile, import, long eval), not blocked |
| 2 | bad usage |
| 3 | blocked: `editors[].dialogs[]` gives `title`, `message`, `buttons`, `kind` (`dialog` or `progress`) and `png` (capture) |
| 6 | probe impossible: nobody logged in, task missing (run `-Install`), no report |

- **Read-only.** It never clicks, types, focuses or closes anything. On exit 3, ask the user (capture + buttons) instead of retrying.
- The JSON also gives `locked` (lock screen up: LogonUI.exe in the session) and `idleSeconds` (time since the user's last keyboard/mouse input).
- Scheduled task `Unity-Dialog-Probe` (interactive token, manual trigger; created by `-Install` from the user's account, once per PC) runs `dialog-probe.ps1` in the desktop session through `conhost --headless` (no window flashes). It enumerates the windows of each `Unity.exe`, keeps the `#32770` dialogs and the windows owned by a disabled main window, reads their controls (`WM_GETTEXT` with a timeout, UI Automation as fallback) and captures them with `PrintWindow`. Request/report: `requests\dialog.json` / `requests\dialog.result.json`; captures default to `requests\captures`. About 3 s per call.
- Verified with the screen locked, on "Scene(s) Have Been Modified" and on an `EditorUtility.DisplayDialog`.

## Known limits
- Needs a logged-in interactive session (explorer.exe in session >= 1). Not tested with a locked or disconnected session.
- Unsaved work other than scenes/prefabs (ScriptableObject edits, Inspector changes not yet saved) is not detected by the clean check: `-Close`/`-CloseOthers` should only be used on editors nobody is working in.
- A modal dialog (upgrade, Save changes?) needs a human; `--accept-upgrades` is deliberately not used. The editor is opened with `-ignorecompilererrors`, so compile errors do not raise the Safe Mode dialog. To see which dialog blocks: `unity-dialog.ps1` below.
- Opening a second editor next to a heavily importing one can exhaust RAM (a full ProjectA reimport used about 46 GB).
