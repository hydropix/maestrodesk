# Update indicator

Parent: [install](install.md#24-updating). Related: [configuration](configuration.md#settings) ·
[SECURITY](../SECURITY.md#defaults).

The desk shows « Mise à jour (n) » / "Update (n)" when the branch the installation follows has commits that are not
installed. It never updates anything: the update itself is `maestro update` on the host ([install](install.md#24-updating)).

## Installed version (`~/.dispatch/engine.json`)

Written by `maestro engine --install` (`bin/maestro` `write_engine_record`, so by `install.sh` and `maestro update`),
and by `maestro engine --record` (only this file), which `deploy.sh` runs after each deployment
([deploy](deploy.md#files-the-script-keeps)); atomic, mode 600:

| Field | Source | Absent when |
|---|---|---|
| `commit` | `git rev-parse HEAD` of the clone | the clone is not a git repository or git fails |
| `describe` | `git describe --tags --always` | no `commit` |
| `branch` | `branch.<current>.merge` without `refs/heads/` (e.g. `main`) | detached HEAD, no upstream |
| `repo` | `<owner>/<name>` of the upstream remote URL, only for `github.com` (`https://…`, `git@github.com:…`, `ssh://git@github.com/…`) | another host, a local path |
| `at` | time of the install (epoch) | never |

Git runs with `-c safe.directory=<clone>`: in system mode the service user reads a clone owned by another account.
Without `commit`, `branch` or `repo` the desk makes no request and shows nothing.

## Server check (`web/update_check.py`, `GET /api/update`)

| Rule | Value |
|---|---|
| Request | `GET https://api.github.com/repos/<repo>/compare/<commit>...<branch>`, headers `User-Agent: MaestroDesk`, `Accept: application/vnd.github+json`, no authentication, timeout 10 s |
| When | on a call of `/api/update`, if the last check for the same (repo, commit, branch) is older than `update_check_hours` (default 12; 0 = off, no request); after a failure, after min(interval, 1 h) |
| Forced | `GET /api/update?refresh=1` ("Check now" in the window): at most once per 5 min (`REFRESH_MIN`) |
| Kept | `ahead_by` (upstream commits not installed) and the 20 newest commits (short sha, first line, committer date), newest first; full sha of the newest (`latest`) |
| Cache | in memory and `update.json` next to `layout.json` (`~/.dispatch/web/`, fallback `~/.dispatch/files/`), keyed on (repo, commit, branch): a restart does not fetch again, a new installed commit does |
| Errors | network, 404 (installed commit not on GitHub: local commits, fork without that commit), 403 / 429 (rate limit: 60 requests per hour per address without a token): nothing shown, message in `error`; never an exception in the desk |
| Test hook | `MAESTRO_UPDATE_API` replaces `https://api.github.com` (tests: a local fake server) |

Answer (same authentication as every `/api` route): `{enabled, available, behind, installed, commit, latest, commits:
[{sha, title, date}], changelog_url, compare_url, command: "maestro update", checked_at, error}`. `available` = `behind > 0` and no
error. `changelog_url` = `https://github.com/<repo>/blob/<branch>/CHANGELOG.md`
(without the [pending entries](../changelog.d/README.md) of `changelog.d/`, not yet released).
`compare_url` = `https://github.com/<repo>/compare/<commit>...<branch>` when `available`, else null: the commits and
files the branch adds, pending entries included.

## Desk (`web/static/win-update.js`)

| Element | Behaviour |
|---|---|
| Poll | `/api/update` at load, then every hour while the page is visible, and when the page comes back after more than an hour; never in the `/api/state` loop |
| `#c-upd` (after the other [tools of the console](desk-header.md#tools-con-tools)) | Shown only when `available` and `latest` is not the sha hidden on this browser |
| Phone | Menu entry « Mise à jour » with the count, same condition |
| Window `upd` (wins type `update`) | Opened only by a click, never by itself: installed version, number of new commits, list, link to `compare_url` on GitHub (else to the CHANGELOG), `maestro update` with a copy button, "Check now", "Hide until the next version" |
| Hide | Stores `latest` in `localStorage` `maestro.updHide` (this browser only); the indicator comes back when a newer commit is published |

## Tests

`tests/test_update_check.py`: `engine.json` parsing, fake GitHub server (available, up to date, 404, setting 0 = no
request, cache honoured and keyed on the installed commit, forced refresh rate limit), `/api/update` on a test desk.
`tests/test_update.py`: `engine.json` written with the clone's commit and branch. `tests/test_deploy_copy.py`: written by
`deploy.sh`. `tests/test_update_ui.py`: indicator,
window, hide, phone menu (headless Chromium).

## Not verified

- Browser test `tests/test_update_ui.py` (2026-12-15): written, not yet run (no Chromium on the dev PC).
- A real request to api.github.com from a host (the tests use a fake server).
- System mode on a real host: `-c safe.directory` tested with git 2.43 (`GIT_TEST_ASSUME_DIFFERENT_OWNER`,
  `tests/test_update.py`); older git may ignore it on the command line, then `engine.json` has no `commit` and the
  desk shows nothing.
- More than 250 commits behind: GitHub lists at most 250 commits in a compare, so `latest` may not be the branch
  head; "Hide until the next version" then holds until the update.
