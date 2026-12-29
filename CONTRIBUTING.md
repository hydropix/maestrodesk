# Contributing

Thank you for your interest. MaestroDesk is a small project and **every change is reviewed and approved by the
maintainer** before it is merged: nothing reaches the default branch without that approval (pull request,
one approval, review by the code owners listed in `.github/CODEOWNERS`).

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
  ([why](docs/pitfalls.md#git)): `tests/run.sh rapide` passes there (120 modules,
  about 105 s with `-j 6`, measured 2026-12-21), and nothing piles up inside WSL.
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
In browser tests, wait for a state (`b.wait(expr, timeout)`, `b.settle()` after a gesture), not a fixed `time.sleep`. Without Chromium or the venv, the browser tests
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

## Style

- Python standard library where possible. The Producer's MCP server pins `mcp<2`.
- Settings go through the table in `dispatch/settings.py`; do not read a new `MAESTRO_*` variable from several places.
- Optional features that do not belong to the core go in a module ([docs/modules.md](docs/modules.md)).
- Windows scripts (`.ps1`) are UTF-8 with a BOM, so that Windows PowerShell 5.1 reads accented text correctly.
  A script that must be executable is marked in git: `git update-index --chmod=+x <file>`.
- Keep the diff focused: no drive-by reformatting, no unrelated renames.

## Shape of the code

`tests/test_structure.py` (part of `rapide`, about 1 s) fails with the thing to do when one of these is broken:

| Rule | Limit | Exceptions, in the test |
|---|---|---|
| Size of a code file (outside `tests/`) | 800 lines | `FILES`: ceiling = size + 2 %, with the reason; lower it when code leaves the file |
| Size of a Python function | 80 lines, 30 branches | `FUNCTIONS`; its row follows the function when it moves |
| A part never imports the file it was taken from | no `core` nor `server` in `dispatch/*.py`, no `app` in `web/*.py` | `IMPORT_EXCEPTIONS`: programs of their own |
| Page scripts (`web/static/`, `modules/*/static/`) share one scope | a top-level name is declared once | none |
| A script of `web/static/` has its tag in `index.html` | | `app.js` (added by `layout.js`), `sw.js` |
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

## Documentation

A change of behaviour, path, port, service, setting, security rule or procedure updates the documentation in the
same commit: [README](README.md), [architecture](docs/architecture.md), [modules](docs/modules.md),
[configuration](docs/configuration.md), [install](docs/install.md), [tasks](docs/tasks.md),
[quota](docs/quota.md), [events](docs/events.md), [deploy](docs/deploy.md), [pitfalls](docs/pitfalls.md),
this file and [SECURITY](SECURITY.md). State each fact in one place and link to it from elsewhere. A failure that
cost real time gets a line in [pitfalls](docs/pitfalls.md): the symptom, then the method that works.

## Translations (i18n)

The engine and the desk speak French and English. To add or change a text:

1. add the key to **both** `i18n/fr.json` and `i18n/en.json`, in the same position (the catalogues have the same
   keys in the same order);
2. use it with `i18n.t("key", ...)` on the server side; desk strings use the `ui.*` and `html.*` keys;
3. run `tests/run.sh rapide i18n_catalogues i18n_ui`.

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
- The maintainer may ask for changes or decline a feature that is not generic enough; that is not a judgement on
  your installation, only on what the engine should carry.
- By contributing, you agree that your contribution is licensed under the Apache License 2.0 ([LICENSE](LICENSE)).
