# plastic-checkin

Checks in the pending changes of a Plastic SCM workspace without `cm checkin --all`. Worker PCs (Windows, `cm` on `PATH`).

Reference copy: this repository, `tools/plastic-checkin/`, installed per user in `%USERPROFILE%\Tools\plastic-checkin\`
(copy `plastic-checkin.ps1` and this file; nothing else, no per-PC configuration).

```
powershell -NoProfile -ExecutionPolicy Bypass -File %USERPROFILE%\Tools\plastic-checkin\plastic-checkin.ps1 -Workspace <folder> -Comment "<message>" [-CommentFile <file>] [-DryRun] [-UndoIdentical] [-Changeset <n>] [-Json]
```

| Exit | Meaning |
|---|---|
| 0 | done, or nothing to check in (`-DryRun`: list printed). Read `message`, `notSent` and `outside`: changes can remain |
| 2 | bad usage (workspace or comment file missing, no comment) |
| 3 | refused: `-All` |
| 6 | `cm` failed (status, undo, checkin), its list of changes is not understood (`detail`: the first lines; nothing is checked in), or the loaded changeset is not readable (pass `-Changeset`). `error` says "the check-in WAS DONE" when only the status read after it is unusable: do not run it again |
| 7 | too many paths for one command line (`-MaxCommandChars`, 28000): one changeset cannot be split, check in folders by hand |

## How it works
1. Loaded changeset: `cm status --header` (first `cs:<n>`), or `-Changeset`.
2. Pending changes: `cm status --machinereadable --fieldseparator=* --fullpaths --noheader --controlledchanged
   --changed --localdeleted --localmoved` (private files are never listed). One line per item (`*` written as a space here):
   `<codes> <path> <True|False> <merge info>`, or `<codes> <n>% <old path> <new path> <True|False> <merge info>` for a
   moved item. **Every** line must be understood, otherwise exit 6: an unreadable list is never "nothing to check in".
   (`--short` is not usable: with search types, `cm` 10 prints a table for people, not one path per line.)
   `cm` output is read as UTF-8 and the report is written as UTF-8 (accented file names).
   - `notSent[]`: items deleted or moved on disk only (codes `LD`, `LM`). Checking them in takes `--all`; record them
     first with `cm remove` / `cm move`.
   - `outside[]`: pending items of the workspace that are not under `-Workspace`.
3. For each existing file: `cm cat "<file>#cs:<n>" --file=<temp>`, then size and SHA-256 compared. Identical: left out
   (`identical[]`); `-UndoIdentical` also runs one `cm undo` on them. Directories, added, deleted and moved items (both paths), and
   files absent from the changeset are kept (`toCheckin[]`).
4. One `cm checkin <paths> --applychanged -c=<comment>` (the script never passes `--all` / `-a`), then a second status:
   `stillPending` is the number of changes left (`notSent` and `outside` not counted).

Use `-DryRun` first on a real merge to read the two lists. `-Json` prints one JSON object (`exit`, `changeset`,
`pending`, `identical`, `toCheckin`, `notSent`, `outside`, `message`, `checkin`, `stillPending`, or `error` / `refused`).

Test: `tests/test_plastic_checkin.py` (real script, fake `cm` through `PLASTIC_CM` that prints the real formats; skipped
without PowerShell). Checked on a real workspace with `-DryRun` (`cm` 10.0.16, changed files only; UTF-8 file names read from
a console in code page 850 and without a console).

## Not verified
- On a real server: the check-in itself, `cm undo` on a file pending in a merge, check-in of deleted / moved items by
  path, and the lines of moved items (`MV`, `LM`: format taken from another tool that reads them).
- A pending folder is passed to `cm checkin` by path, and `cm` applies a check-in recursively: whether identical files
  below it are then sent too.
