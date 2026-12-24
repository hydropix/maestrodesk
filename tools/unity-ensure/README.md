# unity-ensure

Opens the Unity Editor on a whitelisted project in the interactive user session (workers arrive over SSH, session 0), waits until it is ready, and gracefully closes clean editors. Worker PCs.

Reference copy: Maestro repository `tools/unity-ensure/`, installed per user in `%USERPROFILE%\Tools\unity-ensure\`.

```
powershell -NoProfile -ExecutionPolicy Bypass -File %USERPROFILE%\Tools\unity-ensure\unity-ensure.ps1 -Project <name>|<project folder> [-CloseOthers] [-Close] [-StatusOnly] [-Json] [-TimeoutSec 600] [-MinFreeGB 12] [-MinCommitGB 24] [-BusyMinutes 10] [-OutDir <folder>] [-DialogAfterSec 60] [-DialogAct neutral|none]
```

## Install on a PC
1. Copy `unity-ensure.ps1`, `unity-dialog.ps1`, `dialog-probe.ps1`, `dialog-rules.json`, `open-project.ps1`, `projects.ps1`, `session-guard.ps1`, `eval-close.cs`, `eval-clean.cs`, `README.md` into `%USERPROFILE%\Tools\unity-ensure\` (keep `requests\`).
2. Write `projects.json` there (see `projects.example.json`): project name -> folder, the folders registered for this PC in Maestro's dispatch registry. This file is per PC and is the only place where paths live; it is never overwritten by an update.
3. Once per PC, from the user's account: `unity-dialog.ps1 -Install -Json` (scheduled task `Unity-Dialog-Probe`), and the scheduled task `Unity-Ensure-Open` (below) if missing.

| Exit | Meaning |
|---|---|
| 0 | editor open and ready (or closed, with `-Close`) |
| 2 | bad usage |
| 3 | a dialog does not close even after WM_CLOSE and Escape, or a rule says `ask`; nothing more is touched. Seen by `unity-dialog.ps1` (asked from 60 s after the editor start, then every 60 s while not ready: `dialogs[]` = `title`, `message`, `buttons`, `png`), reported by the editor, or suspected (not ready, log silent 3 min, and `unity-dialog` could not tell) |
| 4 | project ready, but another editor was kept (dirty, in Play, busy, another session in the folder, refused to quit); with `-Close`: the editor was not closed. `kept[]` says why, `messages[]` what to do |
| 5 | timeout waiting for ready (a large reimport can take 15+ min; the editor stays open, call again) |
| 6 | editor unreachable / not open / no interactive session / launcher failure / `projects.json` missing |
| 7 | refused, nothing opened: less than `-MinCommitGB` can still be reserved, less than `-MinFreeGB` RAM free to open a second editor (`memory`, `relaunch[]`: [below](#memory-before-opening)), or global lock held 120 s |
| 8 | editor ready, after `unity-dialog` closed dialogs (`dialogsClosed[]`: `title`, `message`, `answer`, `rule`, `png`). Report them to the user |

With `-StatusOnly` (read-only: one look, no lock, no wait; nothing is opened, closed or answered, whatever `-DialogAct` says; refused with `-Close` / `-CloseOthers`, exit 2): 0 = ready, 3 = a dialog blocks it (`dialogs[]`, left as is), 5 = open but not ready (busy, or the probe could not tell: `messages[]`), 6 = not open.

## How it works
- Opening: scheduled task `Unity-Ensure-Open` (created once with `schtasks /create ... /it`, interactive user, manual trigger) runs `open-project.ps1` in the desktop session. The script writes `requests\open.json` (a project name, never a path) and runs `schtasks /run`. Only the projects of `projects.json` are whitelisted (`-Project` = a name or the folder of one of them).
- Waiting: from `-DialogAfterSec` (60 s) after the editor process started, while it is not ready, `unity-dialog.ps1 -Project <folder> -Act <DialogAct> [-OutDir]` is run every 60 s (about 3 s each). With `-DialogAct neutral` (default) every blocking dialog is closed (policy below) and the wait goes on (final exit 8 instead of 0); a dialog that does not close -> exit 3 at once. `-DialogAct none` = read-only, any dialog gives exit 3. A silent log with `unity-dialog` answering 0 (busy, no dialog) keeps waiting; probe impossible (exit 6) -> the 3-minute rule decides. `-DialogAfterSec 0` disables the probe.
- Ready = `unity status` lists the editor as `ready` and `editor status` (`editor_status` on older pipeline packages) says `ready` or `playing` (Play mode, `state` ends with `play=playing|paused`), not compiling, no domain reload.
- Closing = `eval-close.cs` run in the editor: it checks (Play stopped, no dirty scene or prefab, not compiling/importing) and calls `EditorApplication.Exit(0)` in the same call. Never a kill: if the editor does not quit within 90 s it is left alone and reported.
- "Another session uses the folder" (`session-guard.ps1`) = a Claude transcript written in `~\.claude\projects\<folder>` within `-BusyMinutes` (sub-agents included), or a claude/codex/node/python process whose command line mentions the folder. An editor in that case is never closed (exit 4).
- **Only the calling session is ignored**, so a task can close the editor of its own project. It is recognized when three facts agree: the session id Claude Code gives to its commands (`CLAUDE_CODE_SESSION_ID`), the nearest agent among the parent processes, and the record of that process (`~\.claude\sessions\<pid>.json`: same process start, same session id, no other live process with that id). Ignored: its transcript, its process, the commands it runs; not another agent it started. If anything is missing or differs, nothing is ignored and the refusal says so.
- A refusal is not to be worked around: wait for the other session, or ask the user. `eval-close.cs` alone does not check the sessions.
- Global lock `requests\unity-ensure.lock` (two simultaneous calls wait in line).
- The Hub token in the Unity command line is never printed.

## Memory before opening
Checked before any editor is opened, even the first one; an editor already open is never refused, nor are the other tasks of the PC ([docs/memory.md](../../docs/memory.md) covers these).

- **Reservable memory** (commit: RAM + page file, minus what the programs have reserved): Windows refuses an allocation, and Unity crashes, when it runs out, even with a lot of free RAM. Under `-MinCommitGB` (24): exit 7. `0` = no check. Read in `Win32_OperatingSystem` (`FreeVirtualMemory`, as dispatch does); unreadable: a note, never a refusal.
- **Why 24**: measured on 2026-12-24 on an editor open for 2 h on a large project, 11.7 GB reserved, plus 5.9 and 6.0 GB for its two import workers. Under that, an editor cannot reach its ordinary size without hitting the limit. A full reimport can need more (see Known limits): the check does not cover it.
- `-CloseOthers`: the clean and unused editors are closed first, then both figures are read again.
- **`relaunch[]`** (`project`, `pid`, `heldGB`): the open editors whose relaunch would give memory back, only if no other session uses the folder and the editor says it is clean (`eval-clean.cs`: same checks as `eval-close.cs`, never quits). For the others, `messages[]` says why not. It is a proposal for the user: nothing is closed.
- The report always has `memory` (`commitFreeGB`, `commitLimitGB`, `ramFreeGB`, JSON numbers, `null` = unknown), with `-StatusOnly` too: read these instead of a script of your own, where `0,58` on a French Windows is not a number. `-MinFreeGB` and `-MinCommitGB` accept `0.5` and `0,5`.
- Import workers (`Unity.exe -name AssetImportWorker<n>`, same `-projectPath`) are not counted as editors; their memory is added to their editor's `heldGB`.

## unity-dialog: is the Editor stuck on a popup?
On Unity < 6000.7 the pipeline cannot report a modal dialog: every command, `editor_status` included, just times out. When a Unity command has not answered for about 60 s, call:

```
powershell -NoProfile -ExecutionPolicy Bypass -File %USERPROFILE%\Tools\unity-ensure\unity-dialog.ps1 [-Project <name>|<folder>] [-Act none|neutral (with -Project only)] [-Rules <file>] [-OutDir <folder>] [-Json] [-TimeoutSec 45] [-Install]
```

| Exit | Meaning |
|---|---|
| 0 | no modal dialog: the editor is busy (compile, import, long eval), not blocked |
| 2 | bad usage, `-Act neutral` without `-Project` included |
| 3 | a dialog does not close (or a rule says `ask`; with `-Act none`: any dialog): `editors[].dialogs[]` gives `title`, `message`, `buttons`, `kind` (`dialog` or `progress`), `textSource`, `decision` and `png` (capture). Ask the user (capture + buttons) instead of retrying |
| 6 | probe impossible: nobody logged in, task missing (run `-Install`), no report |
| 8 | `-Act neutral` only: dialogs were closed, nothing blocks any more. `acted[]` gives `title`, `message`, `buttons`, `answer` (`button <label>`, `WM_CLOSE` or `Escape`), `rule`, `closed`, `png` (capture taken before the answer). Report them to the user |

- **Only the editor of `-Project` is concerned**: `unity-dialog.ps1` finds its processes (command line of each `Unity.exe`) before the probe starts and sends their ids (`pids` of `requests\dialog.json`); the probe looks at no other editor. Project not open: exit 0, probe not started. A request without `pids` is read-only. Everything the probe did is in `acted[]` and named in `messages[]`, even if the editor has quit since.
- **`-Act none` (default) is read-only**: it never clicks, types, focuses or closes anything. Each dialog still carries the `decision` that `-Act neutral` would take.
- **`-Act neutral`: every blocking window is closed** (closing always gives a cancel-type answer), then probes again (chained dialogs, 4 answer rounds at most). Order:
  1. an explicit rule of `dialog-rules.json` (window title regex, optional message regex): `click` a Win32 button by label, `close`, or `ask` (none shipped);
  2. otherwise the first button of `neutralButtons` (No, Cancel, Close, Ignore, No Thanks, Dismiss...) that the window has, or a lone `OK`;
  3. otherwise close: `WM_CLOSE` (the title-bar X), then `Escape` (`IDCANCEL` plus the key) if the window is still there after 3 s;
  4. exit 3 only if the window is still open after all that.
  **Single guard:** a button of `neverClick` (`Dismiss Forever`, `Don't Show Again`...: it writes a versioned file such as `ProjectSettings/PackageManagerSettings.asset`) is never clicked, even by a rule: the window is closed instead. A click that does nothing falls back to the close sequence.
  A click is a `WM_COMMAND`/`BN_CLICKED` posted to the dialog: no focus, no mouse, works with the screen locked. The rules still exist to pick the *right* neutral answer (FMOD "Events Renamed" -> No, never the Event Reference Updater).
- **From another tool**: one call, `unity-dialog.ps1 -Project <folder> -Act neutral -Json`, then exit 0 = keep waiting, 8 = report `acted[]` and keep going, 3 = the window would not close: stop and ask the user.
- The JSON also gives `locked` (lock screen up: LogonUI.exe in the session) and `idleSeconds` (time since the user's last keyboard/mouse input).
- Scheduled task `Unity-Dialog-Probe` (interactive token, manual trigger; created by `-Install` from the user's account, once per PC) runs `dialog-probe.ps1` in the desktop session through `conhost --headless` (no window flashes). It enumerates the windows of each `Unity.exe`, keeps the `#32770` dialogs and the windows owned by a disabled main window, reads their controls (`WM_GETTEXT` with a timeout, UI Automation as fallback) and captures them (per-monitor DPI aware, `PrintWindow`, screen copy if that comes back blank). Request/report: `requests\dialog.json` / `requests\dialog.result.json`; captures default to `requests\captures`. About 3 s per call (plus about 1 s of OCR for a UI Toolkit window).
- **UI Toolkit windows** (Package Manager "Missing Signature", `ModalWindowContainer`): Unity draws them inside one bare `UnityContainerWndClass` window, with no Win32 control; the only text is the C# class name. Their text and buttons come from Windows OCR (`Windows.Media.Ocr`, built in, nothing to install) on the capture (`textSource: ocr`). Reading them from the editor is impossible: a modal also blocks `unity eval`. Their buttons cannot be clicked by handle, so they are closed with WM_CLOSE, which Unity answers like the X (cancel: "Missing Signature" closes without opening the Package Manager).
- Verified on one PC (Unity 6000.3, editor in Play mode): an `EditorUtility.DisplayDialog` (Yes/No -> No), a fake "Events Renamed" (rule -> No), a `-Rules` file, a Package Manager `CustomDisplayDialog` titled "Missing Signature" (OCR read, WM_CLOSE -> Cancel), an unknown UI Toolkit modal (WM_CLOSE), a Delete/Keep choice without neutral button (WM_CLOSE -> Keep, exit 8), a Yes/Maybe choice (WM_CLOSE), `unity-ensure.ps1` with a dialog open (exit 8, or 3 with `-DialogAct none`). Earlier: the screen locked, "Scene(s) Have Been Modified".

### Dialogs seen, and why no setting prevents them
| Dialog | Source | Prevention | Rule |
|---|---|---|---|
| Events Renamed (Yes/No) | FMOD `EventManager.cs`, after banks with a renamed event are refreshed | none local; only the `FMOD_SERIALIZE_GUID_ONLY` define (versioned, changes the serialization of every event reference) or a patch of the project's FMOD code | click No |
| Repair FMOD Libraries / Update FMOD Folder Metadata | FMOD `EditorUtils.cs`, at editor start | none | click Ignore |
| Missing Signature / Invalid Signature | Package Manager `InProjectPackagesMonitor.CheckForUntrustedPackages`, each time the installed packages change and one has no signature (packages of a private registry). Buttons: Open Package Manager / Close | none: no setting, skipped only in batch mode. Real fix: publish signed packages | WM_CLOSE (= Close) |
| Packages with Errors | Package Manager, once per project. Buttons: Open Package Manager / Dismiss / Dismiss Forever | "Dismiss Forever" writes `oneTimePackageErrorsPopUpShown` in `ProjectSettings/PackageManagerSettings.asset` (versioned): not used | click Dismiss |
| Scene(s) Have Been Modified | Unity, scene change with unsaved changes | none | click Cancel |
| API Update Required | Unity script updater | none | click No Thanks |
| project upgrade, non-matching editor, Safe Mode | Unity | Safe Mode avoided by `-ignorecompilererrors` | close (= Cancel / quit, the project stays as is) |

## Known limits
- A session started in another folder (parent or sub-folder of the project, another worktree) is seen only through a command line that names the project. An open session idle for more than `-BusyMinutes` does not count.
- The recognition of the caller relies on files Claude Code writes for itself (seen with version 2.1.354). If they change, the script refuses as if the caller were unknown.
- Needs a logged-in interactive session (explorer.exe in session >= 1). Not tested with a locked or disconnected session.
- Unsaved work other than scenes/prefabs (ScriptableObject edits, Inspector changes not yet saved) is not detected by the clean check: `-Close`/`-CloseOthers` should only be used on editors nobody is working in.
- Closing is always a cancel-type answer, never "Go Ahead" / "Save" / "Repair"; `--accept-upgrades` is deliberately not used. The editor is opened with `-ignorecompilererrors`, so compile errors do not raise the Safe Mode dialog.
- OCR may misread a character (`UI` read as `Ul`): the message is for the report, the decision relies on the window title. Buttons of a UI Toolkit window are recognized only if their label is listed in `dialog-rules.json` (`button`, `otherButtons`, `neutralButtons`).
- Opening a second editor next to a heavily importing one can exhaust RAM (a full ProjectA reimport used about 46 GB).

## Not verified
- The refusal for lack of memory and `eval-clean.cs` on a real editor (tested with fake figures and a fake Unity CLI).
- The targeting by project with two real editors open, and a real `-StatusOnly` (tested whole with fake processes, windows, scheduled task and Unity CLI: `tests/test_unity_dialog.py`).
- Closing a real editor with `session-guard.ps1` in place (tested whole with a fake Unity CLI and fake processes; the recognition of the caller was also checked, read-only, on a real session over SSH).
- A session run with `CLAUDE_CONFIG_DIR` set (its records and transcripts are looked for there too).
