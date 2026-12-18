# safe-rm

Parent: [docs/tasks.md](../../docs/tasks.md#hygiene)

Deletion for the workers of a Windows PC whose Claude Code refuses `rm` (mode `auto`), limited to the allowed folders.
The PC's Claude settings allow **this script only**; plain `rm` stays refused.

Reference copy: this repository, `tools/safe-rm/`, installed per user in `%USERPROFILE%\Tools\safe-rm\` (copy
`safe-rm.ps1` and this file; no configuration).

```
powershell -NoProfile -ExecutionPolicy Bypass -File C:/Users/<user>/Tools/safe-rm/safe-rm.ps1 [-Recurse] [-DryRun] [-Json] <path> [<path> ...]
```

Forward slashes: the workers' Bash is Git Bash, which eats unquoted backslashes. Bash turns `~` and `/c/...` paths
into Windows paths for `powershell`.

## Allowed folders

| Folder | Source |
|---|---|
| `<profile>\.dispatch\outputs\` (deliverables and `<task_id>\tmp\`) | known folder `UserProfile` |
| `<LocalAppData>\Temp\` (user temp) | known folder `LocalApplicationData` |
| `<repo>\.claude\worktrees\<name>\` holding a `.git` **file** (git linked worktree of a task), wherever the repo is | the path itself |

Content only: an allowed folder itself is refused. The folders come from the Windows known folders, never from
`USERPROFILE`, `TEMP` or `TMP`: a caller cannot widen them. Prefer `git worktree remove` for a worktree (git also forgets
it); the script is for what git refuses to remove.

## Checks (every path, before anything is deleted)

1. Refused as given: wildcards (`*`, `?`), UNC and device paths (`\\…`, `//…`), drive-relative (`C:foo`), alternate
   data streams (`file:stream`), options other than `-Recurse` / `-DryRun` / `-Json`.
2. Resolved: `..` removed, then every link, junction or symbolic link among the **parent folders** replaced by its
   target (40 levels at most). The item itself is not followed: a link is deleted as a link.
3. Inside an allowed folder (resolved the same way), with a separator after it (`outputs-evil` is outside).
4. No Plastic workspace (`.plastic` folder) or Unity project (`ProjectSettings\ProjectVersion.txt`) at the item or
   above it; for a folder, none inside it either (links not followed).
5. A non-empty folder needs `-Recurse`.

One refused path = nothing deleted (exit 3). A missing path is listed in `missing`, not an error.
Deletion never follows a link: a link or junction met inside a folder is removed itself, never its content.
Read-only files are deleted.

| Exit | Meaning |
|---|---|
| 0 | deleted, nothing to delete, or `-DryRun` |
| 2 | no path given |
| 3 | refused (`refused[]`: path and reason); nothing deleted |
| 6 | deletion failed midway (`deleted[]` = what is gone), or unexpected error |

`-Json` prints one JSON object: `exit`, `deleted`, `missing`, `refused`, `wouldDelete` (on a refusal), `dryRun`, `error`.

## Installing on a PC (the human, on the PC)

1. Copy `safe-rm.ps1` and `README.md` to `%USERPROFILE%\Tools\safe-rm\`.
2. In `%USERPROFILE%\.claude\settings.json` (the account the workers run under), add to `permissions.allow`
   the exact command prefix, with the real account name:
   `"Bash(powershell -NoProfile -ExecutionPolicy Bypass -File C:/Users/<user>/Tools/safe-rm/safe-rm.ps1:*)"`.
3. Tell the workers: in the project note (`register_project` notes) of the PC's projects, the exact command above.
4. Check with dispatch tasks on the PC: a file in `outputs\<task_id>\tmp\` is deleted; a path in a workspace is refused.

The prefix rule only matches the command written exactly like this (absolute path, forward slashes). Another
spelling falls back to the normal permission check. The script folder must not be writable by the workers' tasks:
anyone who can edit the script can widen it.

Test: `tests/test_safe_rm.py` (real script on a copy whose allowed folder is a test folder; skipped without
PowerShell; junction cases on Windows only).

## Not verified

- On the studio PC itself, through a real `claude -p` task with the permission rule (tested here by running the script
  directly, Windows 11, Windows PowerShell 5.1).
- Symbolic links (need administrator or developer mode), OneDrive placeholders, and paths longer than 260 characters.
- `pwsh` 7 and Linux: the tests ran on Windows PowerShell 5.1 only.
