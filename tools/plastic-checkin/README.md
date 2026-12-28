# plastic-checkin

Checks in the pending changes of a Plastic SCM workspace without `cm checkin --all`. Worker PCs (Windows, `cm` on `PATH`).

Reference copy: this repository, `tools/plastic-checkin/`, installed per user in `%USERPROFILE%\Tools\plastic-checkin\`
(copy `plastic-checkin.ps1` and this file; nothing else, no per-PC configuration).

Always two calls, with the same paths:

```
powershell -NoProfile -ExecutionPolicy Bypass -File %USERPROFILE%\Tools\plastic-checkin\plastic-checkin.ps1 -Workspace <folder> -DryRun [options] ["<path>" "<path>" ...]
powershell -NoProfile -ExecutionPolicy Bypass -File %USERPROFILE%\Tools\plastic-checkin\plastic-checkin.ps1 -Workspace <folder> -Comment "<message>" -Fingerprint <fingerprint of the first call> [options] ["<path>" "<path>" ...]
```

Options: `-CommentFile <file>`, `-PathsFile <file>` (UTF-8, one path per line, added to the others), `-UndoIdentical`, `-Changeset <n>`, `-Json`.

| | Paths | What is sent |
|---|---|---|
| No merge under way | **Required**: files or folders, absolute or relative to `-Workspace`, at the end of the command, each one an argument (no comma, no wildcard, not the workspace itself) | The pending changes at these paths; the others are listed in `notRequested[]` and left alone |
| Merge under way | Optional | The whole list (or the paths given). `outsideMerge[]`: the changes `cm` does not tie to the merge, to read first, they may be another session's |

"Merge under way" is read in the merge information of the pending items, never taken from the caller.

| Exit | Meaning |
|---|---|
| 0 | done, or nothing to check in (`-DryRun`: list and `fingerprint`). Read `message`, `notSent`, `notRequested`, `private` and `outside`: changes can remain |
| 2 | bad usage (workspace, comment file or paths file missing, no comment, a path that is not one or that has no pending change; `privateRequested[]`: those that are private files, to `cm add` first) |
| 3 | refused, nothing checked in (`refused`): `-All`; no path outside a merge; no `-Fingerprint`; a folder of the list contains pending changes that were not requested (`detail`), and `cm` would send them too |
| 6 | `cm` failed (status, undo, checkin), its list of changes is not understood (`detail`: the first lines; nothing is checked in), or the loaded changeset is not readable (pass `-Changeset`). `error` says "the check-in WAS DONE" when only the status read after it is unusable: do not run it again |
| 7 | too many paths for one command line (`-MaxCommandChars`, 28000): one changeset cannot be split, check in folders by hand |
| 8 | refused, nothing checked in nor undone: the list, the content of a file or the paths are not those of the `-DryRun`. Run it again and read the new list |

## How it works
1. Loaded changeset: `cm status --header` (first `cs:<n>`), or `-Changeset`.
2. Pending changes: `cm status --machinereadable --fieldseparator=* --fullpaths --noheader --controlledchanged
   --changed --localdeleted --localmoved`. One line per item (`*` written as a space here):
   `<codes> <path> <True|False> <merge info>`, or `<codes> <n>% <old path> <new path> <True|False> <merge info>` for a
   moved item. **Every** line must be understood, otherwise exit 6: an unreadable list is never "nothing to check in".
   (`--short` is not usable: with search types, `cm` 10 prints a table for people, not one path per line.)
   `cm` output is read as UTF-8 and the report is written as UTF-8 (accented file names).
   - `notSent[]`: items deleted or moved on disk only (codes `LD`, `LM`). Checking them in takes `--all`; record them
     first with `cm remove` / `cm move`.
   - `outside[]`: pending items of the workspace that are not under `-Workspace`.
   - `private[]` (200 at most) and `privateCount`: files and folders never added to Plastic, ignored ones left out, from a
     separate `cm status --private`. Never sent, never in the fingerprint: `cm add` those that belong to the work, then
     `-DryRun` again. `privateError` instead of the list: they could not be read, which is not "none".
3. For each existing file: `cm cat "<file>#cs:<n>" --file=<temp>`, then size and SHA-256 compared. Identical: left out
   (`identical[]`); `-UndoIdentical` also runs one `cm undo` on them. Directories, added, deleted and moved items (both paths), and
   files absent from the changeset are kept (`toCheckin[]`).
4. Fingerprint: 16 hexadecimal digits of the SHA-256 of the loaded changeset and, for each item of `toCheckin[]`, its state,
   paths, merge information and content. Identical files and the order of the list do not count. It is computed again and
   compared before the undo and the check-in.
5. One `cm checkin <paths> --applychanged -c=<comment>` (the script never passes `--all` / `-a`), then a second status:
   `stillPending` is the number of changes left (`notSent`, `private` and `outside` not counted).
6. `changeset`: the loaded changeset, and once the check-in is done the changeset it **created**, read in the output of `cm`
   (`cs:<n>@br:/…`); `null` with `changesetError` if it is not there. `loadedChangeset`: always the loaded one.

`-Json` prints one JSON object (`exit`, `changeset`, `loadedChangeset`, `changesetError`, `private`, `privateCount`, `privateError`,
`privateRequested`, `merge`, `fingerprint`, `outsideMerge`, `notRequested`,
`pending`, `identical`, `toCheckin`, `notSent`, `outside`, `message`, `checkin`, `stillPending`, or `error` / `refused`).

Test: `tests/test_plastic_checkin.py` (real script, fake `cm` through `PLASTIC_CM` that prints the real formats; skipped
without PowerShell). Checked on a real workspace with `-DryRun` (`cm` 10.0.16, changed files only; UTF-8 file names read from
a console in code page 850 and without a console).

## Not verified
- On a real merge: the merge information `cm` prints for its items (anything but `NO_MERGES` or nothing counts as a merge).
  If it were missing, the script would ask for paths, never send more. Same for a check-in limited to some paths during a merge.
- On a real server: the check-in itself, `cm undo` on a file pending in a merge, check-in of deleted / moved items by
  path, and the lines of moved items (`MV`, `LM`: format taken from another tool that reads them).
- `changeset` after a real check-in: the reading of the number is tested on lines copied from the form `cm` 10.0.16 prints
  (`Created changeset cs:<n>@br:/<branch>@<repo>@<server> (mount:'/')`), not by a check-in of this version. The private list was
  checked with `-DryRun` on a real workspace.
- A pending folder is passed to `cm checkin` by path, and `cm` applies a check-in recursively: whether identical files
  below it are then sent too (other changes below it are refused, exit 3).
