# Deploying the engine

Parent: [architecture](architecture.md). Related: [install](install.md) · [modules](modules.md) ·
[configuration](configuration.md#instance-folder).

The repository is the source of truth for everything that runs. `deploy.sh` (repository root) copies files from a
clone to the installation, file by file (`install -D -m <mode>`), never a whole folder: the installation holds files
that are not in the repository (registry, local Claude Code settings). Run it as the service user, from a clone
on the reference branch that is up to date (`git pull --ff-only`), without `sudo`. Reference branch: `DEPLOY_BRANCH`,
else the remote's default branch (`origin/HEAD`), else `main`; "main" below means that branch.

This is the contributors' tool (one group at a time, backups, rollback). A user updates a whole installation with
`maestro update` ([install](install.md#24-updating)).

## Commands

| Command | Effect |
|---|---|
| `./deploy.sh` (same as `status`) | Read-only (plus `git fetch`). Per group: files identical to the remote branch, different, or missing. A different file is classified as in [Origin of an installed file](#origin-of-an-installed-file). Also lists the installed files unknown to the branch, split into **legacy** and **not recognised**, and the last deployment per group. Deletes nothing. |
| `./deploy.sh <group>… [--dry-run] [--root DIR] [--restart] [--accord] [--ecraser] [--ecarter] [--force-branch] [--sans-dispatch]` | Refusals, then checks, then backup, then copy of the files that differ, then the state file and `~/.dispatch/engine.json`, then the follow-up steps printed. Nothing to copy: "Already up to date", `engine.json` written, and `--restart` still restarts the desk. |
| `./deploy.sh rollback <YYYYMMDD-HHMMSS> [--accord] [--restart] [--dry-run]` | Reinstalls a backup (group modes, syntax checks), removes the files that deployment created (`web` needs its `dispatch`: [guards](guards.md#rolling-back)), and first backs up the state it replaces, so a rollback can itself be undone. |

## Origin of an installed file

| Origin | How it is found | `deploy` |
|---|---|---|
| same as main | blob = the branch's | not copied |
| old version of main | blob in the last 200 commits of the file on the branch, merge commits included (`git log -m`: a version born in a merge is an old version) | replaced |
| OFF MAIN | blob known to the clone, from a commit that shares history with the branch (unmerged work?) | refused without `--ecraser` |
| legacy | previous installation: blob known to the clone only from commits with no common history with the branch (`git log --all --find-object`, `git merge-base`: an old repository's branch), or blob unknown to the clone and file older than the cutoff. Cutoff: `DEPLOY_LEGACY_BEFORE` (any `date -d` value), else the first commit of the branch: nothing this repository deployed can be older, `install -D` stamps the copy time | replaced (backed up), listed apart |
| NOT RECOGNISED | blob unknown to the clone, file newer than the cutoff: local edit, or deployed from a commit this clone does not have. The last deployment of the file in `~/.dispatch/deploys.jsonl` (commit, branch, date) is shown | refused without `--ecraser` |

Installed files the branch does not know (`web/*.py`, `web/static/*`, `dispatch/*.py`, `dispatch/*.sh`, `voice/*.py`,
`modules/*/*`) follow the same cutoff: legacy or not recognised. `--ecarter` moves the legacy ones of the chosen groups
into the deployment's backup (`DEPLOY-INFO.json` and `deploys.jsonl` field `ecartes`); a rollback of that backup puts
them back. Backups and rollbacks keep the files' dates (`install -p`), so a restored legacy file stays legacy. Not recognised files are never moved.

## Groups

| Group | Repository files | Installed to (mode) | Afterwards |
|---|---|---|---|
| `web` | `web/*.py`, `web/*.json`, `web/static/*` | `~/web/` (644) | restart `maestro-web` (does not interrupt the Producer; `--restart`). A new `ReadWritePaths` entry needs its folder created first. Goes with the `dispatch` of the same commit (see [Refusals](#refusals)). |
| `voice` | `voice/*` | `~/voice/` (644) | restart `maestro-voice`; `install.sh` or `requirements.txt` changed: rerun the voice install script. |
| `dispatch` (needs `--accord`) | `dispatch/*` except `config.example.json` | `~/dispatch/` (`wait-any.sh` 755, others 644) | `core.py` and its siblings `settings.py`, `prompts.py`, `i18n.py`, `filepaths.py`, `pushfiles.py`, `guard.py`, `decision_card.py` are reloaded on the next tool call, no Reconnect and so are the [parts of core.py](#parts-of-corepy) (check for the "new version in error" warning; a failing sibling keeps its previous version and says so on the MCP server's stderr). `core.py`, its parts, its siblings, `server.py`, `open_loops.py`, `webpush.py`: restart `maestro-web`. `core.py`, its parts, its siblings, `events.py`, `producer_watch.py`, `ci_watch.py`, `open_loops.py`: restart `maestro-events` and run `events.py --check`. `server.py` (tools, signatures): **Reconnect** the MCP server (`/mcp` in the Producer's session). |
| `hook` (needs `--accord`) | `maestro/.claude/hooks/*` | `~/maestro/.claude/hooks/` (755) | nothing: read on every `SessionStart`. |
| `units` | rendered from `units/*.in` by `bin/maestro units` | `~/.config/systemd/user/` (644) | `daemon-reload` is done by the script; restart the unit. A different installed file is replaced (after backup); `status` reports it. |
| `modules` | `modules/<id>/<file>`, `modules/<id>/static/<file>` | `~/modules/<id>/` (644) | restart `maestro-web` and `maestro-events` (they load modules at start). |
| not copied | rendered Producer prompt, `maestro/.claude/settings.json`, system-scope units | the Producer's home, `/etc/systemd/system/` | done by the administrator; `status` reports them. Restarting `maestro` **interrupts the Producer's conversation**: check it is idle first. |

`--accord` means the owner agrees to touch a component used by the running Producer session.

### Parts of core.py

The MCP server only watches `core.py` and remembers a failed load until `core.py` changes again
([architecture](architecture.md#parts-of-corepy)). The script reads the list of the parts in the `_part("…")` calls:

| Step | What the script does |
|---|---|
| Copy and rollback | `dispatch/core.py` last, after the parts, the siblings and the texts. A rollback deletes the files added by the deployment after that |
| A part changed, not `core.py`; or a part newer than it (copy cut before this step), even with nothing left to copy | The installed `core.py` gets the date of now (line "date refreshed"; its content does not change) |
| Rollback that puts back a `core.py` with parts | Dated now instead of its old date, which the server may have loaded with other parts |
| Steps printed | A part counts as `core.py` |

`maestro engine --install` (`install.sh`, `maestro update`) also copies `core.py` last, after everything else. It then dates it
now when it has copied a part, or when an installed part is newer than it (line "date refreshed"): running it again completes an
installation cut before that step. Nothing changed = date kept, no reload.

## Refusals

| Refusal | How to lift |
|---|---|
| Clone not on the default branch, uncommitted tracked changes, or `HEAD` differs from the remote branch after `git fetch` | `--force-branch` (the installation becomes "not on main") |
| An installed file to replace is OFF MAIN or NOT RECOGNISED ([origin](#origin-of-an-installed-file); work from another task?) | `--ecraser`, after `status`; files of an old installation deployed after the cutoff: `DEPLOY_LEGACY_BEFORE=<date of the switch>` |
| `HEAD` does not include the remote branch (stale branch would reinstall old versions) | `git rebase`, or `--ecraser` |
| `dispatch` or `hook` without `--accord` | add `--accord` |
| `web` without `dispatch`, with `web/` files to copy, while the installed `dispatch/*.py` or text catalogues (`~/dispatch/i18n/*.json`) differ from the clone or miss a file: the desk imports them (`settings.py`…) and a desk newer than its dispatch can break (e.g. a setting it reads is unknown). Nothing in `web/` to copy (restart, modules only): a warning only. Not checked when no dispatch file is installed at all (trial `--root`) | deploy them together: `./deploy.sh web dispatch --accord [--restart]`; or `--sans-dispatch` (web group without dispatch only) when the desk does not need them |
| A check fails | none: **nothing is copied** |
| Another deployment is running | `flock` on `~/deploy-backup/.lock` |

## Checks before any copy

Run on a temporary tree equal to what will run after the copy:

- `python -m py_compile` of each `.py`, `python -m json.tool` of each `*.json` and `*.webmanifest`, `sh -n` of
  each `*.sh`;
- an import in a separate process with a clean environment and a temporary `HOME` (all `dispatch` modules except
  the probes that act at import time; `import app` for the desk);
- `web`: the files of `web/static/` match the values of `STATIC_FILES` in `web/app.py`, and every asset path cited
  by the page is a key of `STATIC_FILES` (otherwise it would 404).

## Restarting the desk from a worker

Run `deploy.sh` itself without `sudo`. Its only privileged step is the restart of `maestro-web`, which it runs as
`sudo -n /usr/bin/systemctl restart maestro-web.service` (`DEPLOY_RESTART_WEB` replaces the command). A worker that
must restart the desk therefore calls `./deploy.sh web --restart`, never `systemctl` or `sudo` by hand: the script
checks the desk before and after and reports a lost cleanup request. `--restart` restarts even when there is nothing to copy.

The desk is checked at `<base>/api/state`, `<base>` being the first that is set:

| Source | Example |
|---|---|
| `DEPLOY_STATE_URL` (full URL, tests) | `http://127.0.0.1:9/api/state` |
| setting `desk_url` (registry `~/.dispatch/config.json`, `MAESTRO_DESK_URL`, instance `config.json`; [configuration](configuration.md#settings)) | `http://<address>:8740` |
| first address of `MAESTRO_WEB_BIND` and `MAESTRO_WEB_PORT`, from the environment, then `<instance>/env/web.env` (the unit's `EnvironmentFile`); `0.0.0.0` / `::` = loopback | `MAESTRO_WEB_BIND=<address>,<address 2>` |
| default | `http://127.0.0.1:8740` |

| Situation | What it means |
|---|---|
| `Restart refused (sudo?)` | No sudoers rule for that exact command, or a password is asked (`-n` forbids it). The files are already copied: only the restart is missing. The worker stops and reports; an administrator restarts the unit. |
| Rule to add (administrator) | In `/etc/sudoers.d/` (checked with `visudo -c`): `<service-user> ALL=(root) NOPASSWD: /usr/bin/systemctl restart maestro-web.service`, one line per unit (`maestro-voice.service` for `voice`). The rule must match the full command and unit name; the installer never writes it. |
| `maestro-web` restarted by a worker's own `systemctl` | Not needed and not allowed by the rule: only the exact command above is. |

Restarting `maestro-web` does not interrupt the Producer's conversation; restarting `maestro` does (see
[Refusals](#refusals) and the table above).

### Session cleanup in progress

| Desk before the restart (`session.step`) | `--restart` |
|---|---|
| `clearing` ([session cleanup](session-cleanup.md): the session is being reset, or an interrupted cleanup is being settled) | Waits, `DEPLOY_CLEAR_WAIT` (150 s) at most. Still `clearing`: **not restarted**, exit code 1; the files are in place, run `./deploy.sh web --restart` once it is over |
| `pending`, `handoff` | Restarts: the desk resumes the request |
| No answer | Restarts, with a warning |

A cleanup that starts between this check and the stop is finished by the desk itself before it quits.

### Stop of the services

On SIGTERM (`systemctl stop` or `restart`) each service finishes what would be cut in two. At rest: under 2 s.

| Service | Finishes | At most | Then |
|---|---|---|---|
| `maestro-web` | Launches and messages in progress, answer to the page included, and the pass of the meetings loop: 60 s (`STOP_INFLIGHT`). Keys of a [session cleanup](session-cleanup.md): 45 s (`STOP_RESET`). Both counted from the signal | 60 s | Quits; a launch still in progress is cut, and the journal says how many |
| `maestro-events` | The step in progress ([events](events.md#stop)) | 90 s, by systemd only | Killed |

The units set `TimeoutStopSec=90` (keep it above 60 for `maestro-web`) and `KillMode=process`: the signal reaches the
service, not its `ssh` and `tmux` children.

| Request to the desk while it stops | |
|---|---|
| Waited for if already started, else refused: 503, `sent: false`, "desk restarting, try again in a few seconds" | `/api/send`, `/api/task/follow-up`, `/api/task/dismiss`, `/api/meeting/*`, `/api/talk/*` (`launches()` in `web/producer_tmux.py`) |
| Served until the desk quits, not waited for | Pages and reads; layout, boxes, post-its, mind maps, marks (short, atomic writes); uploads; `/api/task/ask` and the routes of the modules (`aside`, dictation, [`run`](run.md), [`power`](../modules/power/README.md)) |

## Files the script keeps

| Item | Value |
|---|---|
| Backup | `~/deploy-backup/<YYYYMMDD-HHMMSS>/`: replaced files at their path relative to `~`, plus `DEPLOY-INFO.json` (`source`, `nouveaux`); the latest 10 are kept. |
| State | `~/.deployed.json`: per group `{commit, branch, at, files, backup}`. |
| History | `~/.dispatch/deploys.jsonl`: one line per deployment or rollback, never rewritten. |
| Installed version | `~/.dispatch/engine.json` ([update-check](update-check.md#installed-version-dispatchenginejson)), after each deployment (not `--dry-run`, not `rollback`), from the clone: `bin/maestro engine --record`. It names the clone's `HEAD`, even when only some groups were deployed. |
| Desk in `token` mode | The state check reads the desk with `Authorization: Bearer <secret>` taken from `DEPLOY_TOKEN`, `MAESTRO_WEB_TOKEN` or the instance's `web-token` file, in clear text (a hash cannot be used). The header is passed through `curl -K`, never on the command line. |
| Variables | `DEPLOY_BRANCH`, `DEPLOY_LEGACY_BEFORE`, `DEPLOY_ROOT`, `DEPLOY_INSTANCE`, `DEPLOY_UNITS_HOME`, `DEPLOY_TOKEN`, `DEPLOY_REPO`, `DEPLOY_ETC`, `DEPLOY_BACKUPS`, `DEPLOY_PYTHON`, `DEPLOY_STATE_URL`, `DEPLOY_RESTART_WEB`, `DEPLOY_USER_SYSTEMCTL`, `DEPLOY_NO_FETCH`, `DEPLOY_WAIT`, `DEPLOY_CLEAR_WAIT` (used mostly by `tests/test_deploy_*.py`). |

Without the script: `install -D -m 644 <f> ~/<f>` file by file (`-m 755` for `wait-any.sh` and the hook), after
backing up the installed file, `core.py` last (`touch` it if only one of its parts changed); a rollback is the reverse.

Running tasks survive a restart of the dispatch server (detached wrapper). They do not survive a restart of
`maestro.service` when they run from its cgroup (worker tasks over SSH); local tasks run in their own transient
units and do survive. A task killed this way becomes `failed` about a minute later
([tasks](tasks.md#lost-launcher)), its worker possibly still running on the PC. Check `/api/state` for running tasks before restarting `maestro`.

## Not verified

- Parts of `core.py` reloaded by the MCP server of a real installation (tested with `server.py` on a copy of `dispatch/` and
  with `deploy.sh` and `maestro engine --install` on temporary installations, 2026-12-29).
- [Stop of the services](#stop-of-the-services) under a real systemd, and during a launch over SSH (tested with real
  processes, a real SIGTERM and a local launch made slow, `tests/test_arret_propre.py`, 2026-12-29).
- Legacy detection against the real previous installation (tested with dated fake files and a fake
  `deploys.jsonl`, 2026-12-16).
- `--restart` against a real `maestro-web` (tested with a fake state endpoint and a fake command); a real
  `daemon-reload` for the `units` group.
- The desk address taken from `desk_url` or `env/web.env` on a real host (tested with fake desks on loopback
  addresses, 2026-12-16); `engine.json` written by `deploy.sh` then read by a real desk and checked on GitHub.
