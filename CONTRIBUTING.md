# Contributing

Thank you for your interest. MaestroDesk is a small project and **the maintainer decides everything that lands on
`main`**. GitHub enforces the rest, for administrators too: `main` only takes a commit whose `quick` check is green on
that exact commit, and refuses forced pushes and deletion.

- Open an issue first for anything beyond a small fix: use the **Idea** form for a feature, the **Bug report** form
  for a defect. We agree on the approach before you write code.
- To bring a feature you built for your own installation into the engine, read
  [docs/contributing-a-feature.md](docs/contributing-a-feature.md).
- Security problems are not public issues: follow [SECURITY.md](SECURITY.md).

## Environment

- The host side targets Linux with systemd (tested on Ubuntu 24.04, also under WSL), Python 3.11 or later, `tmux`,
  `git`. The test runner expects a virtualenv at `~/dispatch/.venv` with `mcp<2` and `cryptography`
  (`python3 -m venv ~/dispatch/.venv && ~/dispatch/.venv/bin/pip install "mcp<2" cryptography`).
- The tests use `fcntl` and POSIX tools: they do not run under Windows Python. On Windows, use WSL.
- Browser tests need Chromium or Chrome (`chromium`, `chromium-browser`, or `google-chrome` on `PATH`).
- Fork the repository, then work on a branch of your fork. Run the tests from a clone of your branch (some tests
  read the repository's own files, and a Windows git worktree breaks git inside Linux).
  On a Windows PC with WSL, make a throwaway clone on the Windows side with **Windows git**
  (`git clone -c core.autocrlf=false …`, for example in a temporary folder that is purged automatically) and run only
  the tests from WSL, through `/mnt/c/…`; never run `git` inside WSL on the Windows disk
  ([why](docs/pitfalls.md#git)): `tests/run.sh rapide` passes there (171 modules,
  about 180 s with `-j 6`, measured 2026-12-30), and nothing piles up inside WSL.
- Install and layout of a real installation: [docs/install.md](docs/install.md),
  [docs/architecture.md](docs/architecture.md).

## Tests

```sh
tests/run.sh rapide            # no browser: skips the tests that need Chromium (use this while you work)
tests/run.sh                   # full suite: needs Chromium and ~/dispatch/.venv, stops early without them
tests/run.sh -j 4 settings     # some modules only (test_<name>.py), 4 at a time
```

`tests/run.sh` runs each `tests/test_*.py` in its own process. A module that fails is rerun once, alone, and announced (`RETRY`); if it then passes it is reported
`FLAKY` (the first failure's output is printed) and the suite stays green; failing again alone is a real failure.
In browser tests, wait for a state (`b.wait(expr, timeout)`, `b.settle()` after a gesture), not a fixed `time.sleep`. A test that orders events by date imports `tests/steady_clock.py`
([why](docs/pitfalls.md#tests)). Without Chromium or the venv, the browser tests
would be skipped silently, so the full mode refuses to start instead. Use `rapide` to skip them on purpose and
read the count of skipped tests in the output. Run the **full suite** before you send a change that touches the
desk (`web/`). A module that fails once is rerun alone: timing-sensitive browser tests can flake under load.

Some tests that check the Producer's prompt read a private instance folder when `MAESTRO_TEST_INSTANCE` points to
one (else `../maestrodesk-instance` next to the checkout); without it they skip and the suite still says `OK`.
`tests/run.sh` then warns at the start and prints under the total how many were skipped (each such test is marked
with `needs_instance` from `tests/producer_prompt.py`, which leaves a line the script counts).

The suite is **isolated from a MaestroDesk installed on the same machine** (`tests/isolation.sh`): it runs with a
temporary `HOME` (a folder under the real `~/.cache` holding only a link to `~/dispatch/.venv`, removed at the end),
so it never reads `~/maestro-instance`, `~/dispatch`, `~/.dispatch` or `~/.claude`; `DISPATCH_CODE` is the checkout,
`MAESTRO_JOURNALD=off`, and inherited `MAESTRO_*` / `DISPATCH_*` variables are removed (`MAESTRO_TEST*`,
`MAESTRO_TESTS`, `MAESTRO_ENGINE`, `MAESTRO_SHOTS` are kept). Every process started by a module is stopped when the
module ends (its process group) and when the suite ends (marker `MAESTRO_TEST_RUN`). Temporary files go under
`$TMPDIR/maestro-tests-XXXXXX/` (removed at the end); a `TMPDIR` longer than 32 characters is replaced by `/tmp`,
since Chromium and tmux put Unix sockets there (107 bytes at most). Tests run outside `run.sh`,
such as the tests of a private module of an instance, get the same isolation through `tests/isolated.sh`:

```
cd <instance>/modules/<id>/tests
MAESTRO_ENGINE=<engine> bash <engine>/tests/isolated.sh ~/dispatch/.venv/bin/python -m unittest test_<name>
```

A test that needs a fake worker uses the fakes of `tests/`, never a real PC or a real account. Add a test for
each behaviour you change.

### Before every push

The quick suite is green **here** before a branch leaves: GitHub only confirms it, and sends an e-mail for every red. Selected
modules, or a run cut before its end, do not count. The hook [`tools/git-hooks/pre-push`](tools/git-hooks/pre-push) does it:
it runs `tests/run.sh rapide` on a throwaway clone of the exact commit and refuses the push if it is not green. Install it in
each new clone (its worktrees share it):

```sh
cp tools/git-hooks/pre-push "$(git rev-parse --git-common-dir)/hooks/"
```

Or once per machine, for all its clones of this repository, present and future (git 2.36 or later):

```sh
mkdir -p ~/.config/maestrodesk/hooks && cp tools/git-hooks/pre-push ~/.config/maestrodesk/hooks/
git config -f ~/.config/maestrodesk/gitconfig core.hooksPath "$HOME/.config/maestrodesk/hooks"
git config --global includeIf."hasconfig:remote.*.url:$(git remote get-url origin)".path "$HOME/.config/maestrodesk/gitconfig"
```

- A copy, never `core.hooksPath` on the folder of the repository: checking out a branch from outside would then run its hooks.
- Allow 4 min (`MAESTRO_TESTS_JOBS=12` shortens it), and 10 min to the command that pushes. Files already green are not tested
  again: landing the same commit on `main` is immediate. If GitHub closed the connection meanwhile, push again.
- Windows: `git` of Windows; the suite runs in the default WSL distribution.
- Whole output of the last run: `quick-last.log` in the git folder. The output of a red or flaky run also stays in
  `quick-logs/` there (newest 10, one file per run, named by UTC time and commit), so the next push does not erase it; a
  flaky one also prints its first error lines. A run cut before its end leaves what it had written there, not in
  `quick-last.log`. Browser tests are not run: see the full suite above.
- `git push --no-verify` skips it: only for a throwaway branch meant to be red. A clone without the hook checks nothing.

### On GitHub

[`tests.yml`](.github/workflows/tests.yml) runs on GitHub's machines, with a read-only token and no secret:

| Event | Jobs | Needed to land on `main` |
|---|---|---|
| Push on any branch | `quick`: `tests/run.sh rapide`, search for keys and tokens | Yes, on the exact commit |
| Push on `main` | `quick`, and `suite`: full suite with a browser, in 4 parts | No: read the result afterwards |
| By hand: `gh workflow run tests.yml --ref <branch>` | `quick` and `suite` | No: do it before landing a change to the desk |
| Pull request from a fork | `quick` | See [below](#pull-requests-from-a-fork-maintainer) |

The first pull request of a new contributor waits for the maintainer to allow the run.

## Shape of the code

`tests/test_structure.py` (part of `rapide`, about 1 s) fails with the thing to do when one of these is broken:

| Rule | Limit | Exceptions, in the test |
|---|---|---|
| Size of a code file (outside `tests/`) | 800 lines | `FILES`: ceiling = size + 2 %, with the reason; lower it when code leaves the file |
| Size of a Python function | 80 lines, 30 branches | `FUNCTIONS`; its row follows the function when it moves |
| A part never imports the file it was taken from | no `core` nor `server` in `dispatch/*.py`, no `app` in `web/*.py` | `IMPORT_EXCEPTIONS`: programs of their own |
| Parts of `core.py` ([rules](docs/architecture.md#parts-of-corepy)) | `_part("name")` at the start of a line; reloaded siblings imported as `import x` at the top; no name shared by `dispatch/` and `web/` | none |
| Page scripts (`web/static/`, `modules/*/static/`) share one scope | a top-level name is declared once | none |
| A script of `web/static/` has its tag in `index.html` | | `app.js` (added by `layout.js`), `sw.js` |
| Kinds of window: each `type` written in `wins[…]` is declared once ([desk-layout](docs/desk-layout.md#kinds-of-window)) | `WIN_KINDS` or `CORE_TYPES` | none |
| Table [Where to change what](docs/architecture.md#where-to-change-what) | files and words exist | none |

Raising a ceiling is allowed when the code really belongs there: write the reason on the row.

**Moving code**: move it unchanged in one commit, change it in another, and prove the move:

```sh
python3 tests/check_move.py origin/main          # origin/main against the files on disk, new files included
python3 tests/check_move.py <commit>~1 <commit>  # a commit
```

It compares all the lines of `web/static/*.js`, `dispatch/*.py` and `web/*.py`, wherever they are, and lists what is `GONE`,
what is `NEW` and what is out of `ORDER` inside a block. Exit code 1 = something to read: only the header, the imports and the
wiring of the new file should be there. Not seen: the order of whole functions and of statements at column 0, blank lines.
On a Windows clone, run it with Windows Python (it calls `git`).

## Style

- Python standard library where possible. The Producer's MCP server pins `mcp<2`.
- Settings go through the table in `dispatch/settings.py`; do not read a new `MAESTRO_*` variable from several places.
- Optional features that do not belong to the core go in a module ([docs/modules.md](docs/modules.md)).
- Windows scripts (`.ps1`) are UTF-8 with a BOM, so that Windows PowerShell 5.1 reads accented text correctly.
  A script that must be executable is marked in git: `git update-index --chmod=+x <file>`.
- Keep the diff focused: no drive-by reformatting, no unrelated renames.

## Documentation

A change of behaviour, path, port, service, setting, security rule or procedure updates the documentation in the
same commit: [README](README.md), [architecture](docs/architecture.md), [modules](docs/modules.md),
[configuration](docs/configuration.md), [install](docs/install.md), [tasks](docs/tasks.md),
[quota](docs/quota.md), [events](docs/events.md), [deploy](docs/deploy.md), [pitfalls](docs/pitfalls.md),
this file and [SECURITY](SECURITY.md). State each fact in one place and link to it from elsewhere. A failure that
cost real time gets a line in [pitfalls](docs/pitfalls.md): the symptom, then the method that works.

## Changelog

A user-visible change adds its own file to `changelog.d/`, in the same commit: name, format and assembly at a release
in [changelog.d/README.md](changelog.d/README.md). Never edit `CHANGELOG.md` for it.

## Translations (i18n)

The engine and the desk speak French and English; another language is [one file](docs/i18n.md#adding-a-language). To add or change a text:

1. add the key to **both** `i18n/fr.json` and `i18n/en.json`, in the same position (the catalogues have the same
   keys in the same order);
2. use it with `i18n.t("key", ...)` on the server side; desk strings use the `ui.*` and `html.*` keys;
3. run `python3 tools/i18n_check.py` (any system), then `tests/run.sh rapide i18n i18n_catalogues i18n_language`.

Another language may lag behind: the missing text is shown in English. Never a table of texts in the code of a module, nor a test
of the language: what differs goes in the [language sheet](docs/i18n.md#language-sheet).

Protocol markers that the code and the prompts read (`QUESTION:`, `FILE:`, `WAIT:`, ...) have one form per
language in the `MARKERS` table of `dispatch/i18n.py`; readers accept every form, writers use the `lang` one
(see [docs/i18n.md](docs/i18n.md#protocol-markers)). Add a new marker there, never as a literal in a reader.

## Data and secrets

Never commit tokens, passwords, private keys, host names, addresses, account settings, or personal data (names,
e-mail addresses, company or project names) in code, documentation, tests or test data. The instance folder and
the registry are private by design: they stay out of the repository. Use neutral placeholders in examples and in
tests (`alice`, `host`, `proj-a`, `example.com`). Check your diff before you push.

## Commits and pull requests

- Write the commit message in plain English: what changed and why. One topic per commit when you can.
- One topic per pull request. Fill in the template: what and why, tests run, documentation, i18n, no personal data.
- Keep your branch up to date with the default branch; resolve conversations before asking for the final review.
- Contributors work from a fork with a pull request; the maintainer lands it by hand, and GitHub then shows it as merged.
- The maintainer may ask for changes or decline a feature that is not generic enough; that is not a judgement on
  your installation, only on what the engine should carry.
- By contributing, you agree that your contribution is licensed under the Apache License 2.0 ([LICENSE](LICENSE)).

### Landing on main

For whoever has write access. **Do not open a pull request from a branch of this repository, and never use the merge or
"Update branch" button**: GitHub signs the commits it makes for an account, even the trial merge of a pull request that
is only open, with the e-mail address of that account ([pitfalls](docs/pitfalls.md#git)).

Set the `noreply` address once per clone: the first command prints it.

```sh
gh api user --jq '"\(.id)+\(.login)@users.noreply.github.com"'
git config user.email <address printed above>
```

Install the [hook that tests before every push](#before-every-push) in the same clone. Then, on your branch, one command at a time:

```sh
git fetch origin
git merge origin/main                                             # "Already up to date" is fine
git log --format='%ae %ce' origin/main..HEAD                      # only noreply addresses
git push origin HEAD                                              # the hook runs the quick suite first
gh run list --workflow tests.yml --commit <full sha of HEAD>      # id of the run; repeat if still empty
gh run watch <id> -i 30 --exit-status                             # quick must be green
git push origin HEAD:main
```

- `-i 30`: without it `gh run watch` asks GitHub every 3 s, and several sessions use up the 5,000 requests per hour of the account.
- `main` moved in the meantime (`non-fast-forward` or `fetch first`): start again at `git fetch`. The merge makes a new
  commit, which needs its own green `quick`. Never force.
- `Required status check "quick" is expected`: `quick` is not finished, or not green, on this exact commit. A commit
  added after the green one has to be pushed and tested too. Only a commit with exactly the same files as a tested one
  passes without its own run (seen on 2026-12-29).
- Afterwards, wait for the full suite on `main` (`gh run list --branch main --limit 1`, `gh run watch <id> -i 30 --exit-status`),
  then delete the branch.
- Before deleting a remote branch, check with `git ls-remote --heads origin <branch>` that it is still on the commit you
  expect, and stop if it is not; then use the plain `git push origin --delete <branch>`, never a forced form such as
  `--force-with-lease`.

### Pull requests from a fork (maintainer)

Pull requests from outside stay welcome. The merge button must not be used: land them by hand, with the author's commits
unchanged. Read the diff first, `.github/` and `tests/` above all: the check runs the files of the pull request.

```sh
git fetch origin pull/<n>/head
git switch -c land-<n> FETCH_HEAD
```

Continue as in [Landing on main](#landing-on-main); the address check then concerns only your own commits. GitHub marks
the pull request as merged when its commits reach `main`.
