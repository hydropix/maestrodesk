# plastic-checkin

Checks in the pending changes of a Plastic SCM workspace without `cm checkin --all`. Worker PCs (Windows, `cm` on `PATH`).

Reference copy: this repository, `tools/plastic-checkin/`, installed per user in `%USERPROFILE%\Tools\plastic-checkin\`
(copy `plastic-checkin.ps1` and this file; nothing else, no per-PC configuration).

```
powershell -NoProfile -ExecutionPolicy Bypass -File %USERPROFILE%\Tools\plastic-checkin\plastic-checkin.ps1 -Workspace <folder> -Comment "<message>" [-CommentFile <file>] [-DryRun] [-UndoIdentical] [-Changeset <n>] [-Json]
```

| Exit | Meaning |
|---|---|
| 0 | done, or nothing to check in (`-DryRun`: list printed) |
| 2 | bad usage (workspace or comment file missing, no comment) |
| 3 | refused: `-All` |
| 6 | `cm` failed (status, undo, checkin), or the loaded changeset is not readable (pass `-Changeset`) |
| 7 | too many paths for one command line (`-MaxCommandChars`, 28000): one changeset cannot be split, check in folders by hand |

## How it works
1. Loaded changeset: `cm status --header` (first `cs:<n>`), or `-Changeset`.
2. Pending changes: `cm status --short --fullpaths --noheader --controlledchanged --changed` (private files are never listed). Only lines that are absolute paths under `-Workspace` are kept
   (allow-list): the group titles `cm` prints (`Changed`, `Added`, translated or not) are dropped.
   `cm` output is read as UTF-8 and the report is written as UTF-8 (accented file names).
3. For each existing file: `cm cat "<file>#cs:<n>" --file=<temp>`, then size and SHA-256 compared. Identical: left out
   (`identical[]`); `-UndoIdentical` also runs one `cm undo` on them. Directories, added, deleted and moved items, and
   files absent from the changeset are kept (`toCheckin[]`).
4. One `cm checkin <paths> --applychanged -c=<comment>` (the script never passes `--all` / `-a`), then a second status:
   `stillPending` is the number of changes left.

Use `-DryRun` first on a real merge to read the two lists. `-Json` prints one JSON object (`exit`, `changeset`,
`pending`, `identical`, `toCheckin`, `checkin`, `stillPending`, or `error` / `refused`).

Test: `tests/test_plastic_checkin.py` (real script, fake `cm` through `PLASTIC_CM`; skipped without PowerShell).

## Not verified
- Against a real Plastic server and merge: the format of `cm status --short --fullpaths` (one path per line) and of
  `--header`, the exact group titles, whether `cm` really writes UTF-8 on the console, check-in of deleted / moved items by path, and `cm undo` on a
  file pending in a merge. The server was unreachable from the PC where the script was written.
