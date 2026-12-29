# Contributing

Thank you for your interest. MaestroDesk is a small project and **the maintainer decides every merge**. GitHub
enforces the rest on the default branch: a pull request, a green `quick` check, no direct push, no forced push, for
administrators too. No approving review is required by GitHub: there is one maintainer, who cannot approve their own
pull requests.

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

### On GitHub

[`tests.yml`](.github/workflows/tests.yml) runs on GitHub's machines, with a read-only token and no secret:

| Event | Jobs | Blocks a merge |
|---|---|---|
| Pull request, each push on its branch | `quick`: `tests/run.sh rapide`, search for keys and tokens | Yes |
| Merge into `main` | `quick`, and `suite`: full suite with a browser, in 4 parts | No: read the result after the merge |
| By hand: `gh workflow run tests.yml --ref <branch>` | `quick` and `suite` | No: do it before merging a change to the desk |

The first pull request of a new contributor waits for the maintainer to allow the run.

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
- Merging (maintainer): see [below](#merging-maintainer).
- The maintainer may ask for changes or decline a feature that is not generic enough; that is not a judgement on
  your installation, only on what the engine should carry.
- By contributing, you agree that your contribution is licensed under the Apache License 2.0 ([LICENSE](LICENSE)).

### Merging (maintainer)

GitHub writes the account's e-mail address in public commits: the merge, and the trial merge it makes for each open
pull request (`refs/pull/<n>/merge`), where no option replaces it. Turn on *Settings › Emails › Keep my email addresses
private* on the account first, and leave *Public email* empty in the profile; check it with `git fetch origin refs/pull/<n>/merge` and
`git log -1 --format=%ae FETCH_HEAD`. Then merge with the `noreply` address, one command at a time:

```sh
gh pr checks <n> --watch --required
gh api user --jq '"\(.id)+\(.login)@users.noreply.github.com"'
gh pr merge <n> --merge --match-head-commit <sha> --author-email <address printed above>
```

- Merge commits only: no squash, no rebase, no button of the web page.
- After the merge, `git log -1 --format='%ae %ce' origin/main` shows only `noreply` addresses. Then wait for the
  full suite: `gh run list --branch main --limit 1`, `gh run watch <id> --exit-status`.
- Do not merge locally: `main` accepts pull requests only.
