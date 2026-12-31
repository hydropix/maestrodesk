# Installing MaestroDesk

Installation guide. Parent: [README](../README.md). Covers the Linux host that runs the Producer and the desk,
and the Windows PCs that run the workers. Facts are taken from `install.sh`, `bin/maestro`, `setup-worker.ps1`
and the files under `units/`, `instance-example/` and `modules/`.

## 1. Requirements

| Where | What |
|---|---|
| Host | Linux with systemd, `python3` 3.11+, `systemctl`, `tmux`, `curl`, `git`, `ssh`. Debian / Ubuntu: `sudo apt-get install git curl tmux openssh-client python3 python3-venv dbus-user-session` (the last one: isolation of the user services, §2.2) |
| Host | [Tailscale](https://tailscale.com/download/linux) on the same tailnet as the PCs, to reach them |
| Host | Claude Code for the user who runs the Producer: `curl -fsSL https://claude.ai/install.sh \| bash`. It goes to `~/.local/bin`, as does the `maestro` command: put that folder on the `PATH` ([README](../README.md#quick-start)); `install.sh` finds it anyway |
| Host | `sudo loginctl enable-linger $USER`: without it the services stop when you log out and do not start at boot. The installer tries, which is refused on some hosts, and says so on its last lines |
| Each worker PC | Windows with PowerShell run as administrator, [Tailscale](https://tailscale.com) on the same tailnet as the host, Claude Code (`irm https://claude.ai/install.ps1 \| iex`, then `claude auth login`) |
| Optional | Dictation (`--voice`): about 700 MB of model download |

Tested: WSL Ubuntu 24.04 (systemd 255), WSL Debian 13 (systemd 257). TODO: list the host distributions tested on real hardware.

## 2. Installing the host

Clone the repository on the host, then run the installer from the clone. It is idempotent: running it again
updates the installation and keeps the saved choices.

```sh
git clone https://github.com/hydropix/maestrodesk.git ~/src/maestrodesk
cd ~/src/maestrodesk
./install.sh
```

### 2.1 Modes

| Mode | Command | What it does |
|---|---|---|
| `--user` (default) | `./install.sh` | Runs as the current user, who owns everything. User units in `~/.config/systemd/user`, then linger. |
| `--system` | `sudo ./install.sh --system [--service-user NAME]` | Runs as root. Creates the dedicated user `NAME` (default `maestro`) if absent, system units in `/etc/systemd/system`, and the user units of that user (events, hygiene) with linger. The clone must be readable by that user. |

The mode is saved in `install.conf`. Running with the other mode is refused (`run ./install.sh --uninstall first`).
The installer never writes sudoers rules.

### 2.2 Options

| Option | Meaning |
|---|---|
| `--instance DIR` | Instance folder. Default `~/maestro-instance` of the owner (or `$MAESTRO_INSTANCE`). |
| `--voice` / `--no-voice` | Dictation module: runs `voice/install.sh` (speech service, about 700 MB), switches the module `voice` on in `config.json` and restarts a desk already running. Default off. |
| `--speak` / `--no-speak` | Voice of the module `speak`: runs `modules/speak/install.sh` (about 250 MB) and its service, switches the module on in `config.json` and restarts a desk already running. Default off. Language, voice: [README](../modules/speak/README.md). |
| `--on-failure UNIT` | Unit started when a service fails, e.g. `notify-failure@%n.service`. `""` = none. The unit is yours to write: [Failure alerts](#failure-alerts). |
| `--sandbox auto\|on\|off` | Namespace sandbox of the user units. `auto` probes the host; when it does not work, the units are installed without it and `maestro doctor` warns (row `isolation`; on a minimal Debian, `dbus-user-session` is missing). System units are always sandboxed unless `off`. |
| `--remote-control NAME` | Name of the Remote Control session for the Producer (claude.ai / mobile app). `""` = off. Default `maestro`. |
| `--service-user NAME` | With `--system` only. |
| `--no-start` | Enable the units without starting them. |
| `--no-venv` | Do not create or update the Python virtual environments. |
| `--uninstall` | See §7. |
| `-h`, `--help` | Show the option summary. |

### 2.3 What the installer does

1. **Prerequisites**: checks the tools of §1 and lists everything that is missing, with the command. Missing Claude Code is a warning, not an error.
2. **Instance**: `maestro init`, then saves the choices in `<instance>/install.conf`.
3. **Engine files**: `maestro engine --install` copies the code into the home folder: `~/web`, `~/voice`,
   `~/dispatch` (with the prompt templates `prompts/` in `~/dispatch/prompts`), the modules (`modules/<id>/`), and
   the Producer's folder `~/maestro` (its `.claude/settings.json` is copied only if missing). The Producer's prompt
   `~/maestro/CLAUDE.md` is generated once, if missing, by `dispatch/prompts.py producer` (`prompts/producer.md` +
   the sections of `<instance>/producer.md`); an existing one is kept. It creates `~/.dispatch` (data, mode 700) and an empty `~/.dispatch/config.json`.
   `~/.local/bin/maestro` links to `bin/maestro` of the clone.
4. **Python venvs**: `~/dispatch/.venv` with `mcp<2` and `cryptography` (mcp 2.x renamed FastMCP). With `--voice`,
   `voice/install.sh` builds the speech venv.
5. **Desk modules**: only when `--voice`, `--speak` or their `--no-` form is given, `maestro module <id> on|off`; the other choices of
   `config.json` are kept. Service on and module off: a warning of `maestro doctor`.
6. **MCP server** (before the units: a session only sees the servers declared when it starts): `claude mcp add --scope user dispatch
   -- ~/dispatch/.venv/bin/python ~/dispatch/server.py`, only if `claude mcp get dispatch` fails.
7. **Units**: renders `units/*.in` with `install.conf`, installs and starts them. Linger is enabled for user units when
   possible; otherwise the installer ends with the command for an administrator.
   Past failures are cleared first (`reset-failed`: systemd refuses more than 5 starts in 15 min); a unit that still does not
   start is announced at the end and does not stop the installation.
   Units and timers are listed by `maestro units --list`.
8. **Check**: `maestro doctor --offline`.

### 2.4 Updating

From `v0.1.0`, which has no `maestro update`: `git pull --ff-only`, `./install.sh`, `systemctl --user restart maestro-web
maestro-events`, then the table below by hand. The next updates use `maestro update`.

The installation follows the default branch of the clone. Releases are tagged (`v0.1.0`, …) and listed in
[CHANGELOG.md](../CHANGELOG.md). As the owner of the installation, user mode:

```sh
maestro update --check     # fetch only: new commits, CHANGELOG lines, hand steps; changes nothing
maestro update             # git pull --ff-only, ./install.sh, restart maestro-web and maestro-events
```

`maestro update` refuses a clone with local changes to tracked files or a branch without upstream. After the pull it
continues with the new code: `./install.sh` (saved choices; extra options after `--`, e.g.
`maestro update -- --no-venv`), `systemctl --user try-restart maestro-web maestro-events` (+ `maestro-voice` with
dictation, `maestro-speak` with `SPEAK=on`; `--no-restart` skips it), then the Producer prompt check below, the CHANGELOG lines added since the
installed commit ([pending entries](../changelog.d/README.md) included) and the hand steps (table). It never restarts the `maestro` unit. Same steps by hand:
`git pull --ff-only`, `./install.sh`, `systemctl --user restart maestro-web maestro-events`.

The desk shows « Update (n) » when the followed branch on GitHub has commits that are not installed (installed
version in `~/.dispatch/engine.json`, check every `update_check_hours`): [update-check](update-check.md).

System mode: `maestro update` pulls and prints the rest, to run as root: `sudo ./install.sh --system`, then
`sudo systemctl try-restart maestro-web` and `sudo systemctl --user -M maestro@ try-restart maestro-events`
(`maestro` = the service user).

The installer does not restart a unit that is already running (except the desk when `--voice` or `--speak` is given): without the restart, the desk and the events watcher
keep the old code in memory until the next reboot. `dispatch/core.py` needs no restart (reloaded on the next tool
call, with its [parts](deploy.md#parts-of-corepy)). The `maestro` unit (the Producer) is never restarted by the update:
restarting it interrupts the Producer's conversation, so do it only when it is idle and only if a change needs it.

Update cut before its end (installation or restart failed, connection lost): run `maestro update` again, it resumes even when git has
nothing new. The mark is `~/.dispatch/update-pending.json` (commit before the update), written before the pull and removed after the
restart; not kept in system mode, whose end is done by hand.

| Changed upstream | Action |
|---|---|
| `prompts/producer.md` | `~/maestro/CLAUDE.md` is yours and never rewritten without consent. `maestro update` prints the diff with the generated prompt and asks (terminal only); `maestro update --regen-prompt` replaces it, backup `CLAUDE.md.bak-<date>`. By hand, compare: `python3 ~/dispatch/prompts.py producer \| diff ~/maestro/CLAUDE.md -`. Regenerate (replaces any edit made in that file; keep yours in `<instance>/producer.md`): `python3 ~/dispatch/prompts.py producer -o ~/maestro/CLAUDE.md`. Read at the Producer's next session start. |
| `dispatch/server.py` | Reconnect the MCP server: `/mcp` in the Producer's session. |
| `maestro/.claude/settings.json` | Copied only if missing: merge the new permissions into `~/maestro/.claude/settings.json` by hand, then `python3 ~/dispatch/producer_watch.py --accept` ([guards](guards.md#changes-of-the-producers-instructions)). |
| `units/*.in`, `install.conf` choices | Done by `./install.sh` (rendered, `daemon-reload`), then the restart above. `OnFailure=`, `RestartMode=` and `StartLimit*` apply at the `daemon-reload`, without a restart. |
| Desk state files (`~/.dispatch/web/*.json`) | Nothing: each store converts an older format when it loads it. |

Kept: the instance folder, `~/.dispatch` (data), `~/maestro/CLAUDE.md`, `~/maestro/.claude/settings.json`. Replaced
file by file, without backup: the engine files under `~/web`, `~/dispatch`, `~/voice`, `~/modules` and
`~/maestro/.claude/hooks` (a local edit there is lost). Not done: files removed upstream stay installed; the venv
check covers only `mcp<2` and `cryptography`.

## 3. The instance folder

The instance holds everything that belongs to one installation. The engine stays generic and reads the instance
from `$MAESTRO_INSTANCE`. It is never overwritten by the installer.

| Path | Content |
|---|---|
| `install.conf` | Installer choices, `KEY=value`: `MODE`, `SERVICE_USER`, `SANDBOX`, `VOICE`, `SPEAK`, `ON_FAILURE`, `CLAUDE_MODEL` (default `opus`), `CLAUDE_EFFORT` (default `medium`), `REMOTE_CONTROL` (default `maestro`). Edit with `maestro conf --set KEY=VALUE`. |
| `config.json` | Engine settings. Keys and defaults: [instance-example/README.md](../instance-example/README.md). |
| `env/<unit>.env` | Per-host values of one unit, read as `EnvironmentFile=-` (they override the unit's `Environment=`). Examples: `env/web.env` (desk bind addresses, allowed Host headers), `env/events.env` (desk address seen by `maestro-events`). |
| `web-token` | Only for `web_auth` = `token`. Mode 600. Never commit it. |

Defaults of the desk: `MAESTRO_WEB_BIND=127.0.0.1`, `MAESTRO_WEB_PORT=8740`. Bind addresses other than loopback are
waited for at boot (up to 180 s). `MAESTRO_WEB_HOSTS` lists the accepted Host headers. TODO: full list of keys
accepted in `env/web.env` and `env/events.env`.

Create the instance by hand if needed: `maestro init [--instance DIR] [--set key=value]...`. It copies
`instance-example/` and never overwrites an existing file.

## 4. First start

1. Log the Producer in once, as the owner of the installation, then start it (system mode: `sudo systemctl restart maestro`):
   ```sh
   cd ~/maestro && claude     # /login, then "Yes, I trust this folder" (not the default answer), then /exit
   systemctl --user restart maestro
   ```
2. Edit the instance: `$MAESTRO_INSTANCE/config.json` and `env/*.env` (desk address in `env/web.env`).
3. Re-run `./install.sh` (units rendered again), then restart the running units so they read the new values:
   `systemctl --user restart maestro-web maestro-events` (system mode: §2.4). The installer alone does not restart
   a unit that is already running.
4. Check: `maestro doctor` (full check, includes the API, the desk and the worker PCs; exit code 1 if a check fails)
   and `maestro status` (units, Producer session, desk address). A service that gave up or keeps stopping, or a Producer that
   does not run, is a `FAIL` with its last screen, its journal and the commands that start it again.

`maestro doctor --offline` skips the network and the systemd state.

### First start of the Producer

`dispatch/producer_start.py`, called by the unit `maestro`:

| Step | Rule |
|---|---|
| `--check` (`ExecCondition=`) | Before the first conversation only, the unit is **skipped** (`inactive`, `Result=exec-condition`: not failed, not restarted) while Claude Code is missing, not logged in, or `~/maestro` is not trusted: it would wait on a screen that nobody sees. The reason is in `maestro status`, `maestro doctor`, at the end of `install.sh` and in the journal. |
| Never blocked | Only exit code 75 of `--check` holds the unit back: a check that breaks lets it start, so that the breakage shows. An installation that already has a conversation; a login or a trust that cannot be read for certain; a token in `env/maestro.env` (`ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`) counts as a login. |
| `--run` (in `tmux`) | `claude --continue …`. A new conversation only when Claude Code stopped with an error **and** says `No conversation found to continue` on its last line, or no conversation file exists. |

After the login, start it by hand (command above): nothing watches for the login.

### Free discussions

Optional: the « Discussions » of the desk are conversations with Claude apart from the projects. They run on the host in an isolated
unit that does not see your login, so they need a token of their own, and the host registered as a machine
(ask the Producer: "register this host as a local machine"). As the owner of the installation:

```sh
claude setup-token                                          # prints a long-lived token
(umask 077; read -rsp "Token: " t; echo "CLAUDE_CODE_OAUTH_TOKEN=$t" > ~/.dispatch/chat-token)
```

## 5. Exposing the desk

The desk refuses to start on a non-local address without authentication. Set `web_auth` in `config.json`
(or `MAESTRO_WEB_AUTH`), comma-separated, any one mode is enough:

| Mode | Use |
|---|---|
| `none` | Only when the desk listens on `127.0.0.1` or `::1`. |
| `token` | Password or token, through the `/login` page. Secret in `MAESTRO_WEB_TOKEN` or `$MAESTRO_INSTANCE/web-token`. |
| `cloudflare-access` | Cloudflare Access in front of the desk. Needs `cf_access_team` and `cf_access_aud`. |
| `tailscale` | Tailscale identity of the caller. Optional `tailscale_users`. |

The session cookie is `Secure`: serve the desk over https (reverse proxy, `tailscale serve`, tunnel) or on localhost.
The modes, their defaults and the threat model are described in [SECURITY](../SECURITY.md#defaults).

## 6. Worker PCs

Run on each Windows PC, in PowerShell opened as administrator, from the folder that holds `setup-worker.ps1` (a clone, or the file
alone: [README](../README.md#quick-start)). `-ExecutionPolicy Bypass` is for this run only: Windows refuses scripts by default.

```powershell
powershell -ExecutionPolicy Bypass -File .\setup-worker.ps1 -MaestroKey "ssh-ed25519 AAAA... me@host"
```

`-MaestroKey` is required: the public key of the host (`cat ~/.ssh/id_ed25519.pub` on the host), either as the key line, between
quotes, or as the path of a `.pub` file. A private key is refused. The script checks the key before any change.

The script:

1. installs and starts OpenSSH Server (`sshd`, automatic start);
2. adds the host's key to `C:\ProgramData\ssh\administrators_authorized_keys`. Whoever holds the matching private key
   gets an administrator shell on this PC: pass only the key of a host you control;
3. limits inbound SSH (port 22) to the Tailscale range `100.64.0.0/10` (rule `Maestro-SSH-Tailnet`). Host and PC on another
   network: add its range afterwards, e.g.
   `Set-NetFirewallRule -Name Maestro-SSH-Tailnet -RemoteAddress 100.64.0.0/10,192.168.1.0/24`;
4. checks that `claude` is installed.

Then, on the host, as the user that runs the Producer:

1. Give the PC an SSH name in `~/.ssh/config`. `User` is the Windows account that is logged in to Claude Code; it must be
   an administrator, because the key is only accepted for administrators:

   ```
   Host my-pc
       HostName <Tailscale name of the PC>
       User <Windows user name>
   ```
2. Connect once with `ssh my-pc`, check and accept the key of the PC, then `exit`. Tasks use `BatchMode=yes`: they cannot
   answer that question, and fail until the key is accepted.
3. Ask the Producer to register `my-pc` (tool `register_machine`, `host` = this SSH name) and to test it.

The login of a PC is redone about every 30 days. To do it once a year instead: [one-year token](worker-token.md).

## 7. Uninstall

```sh
./install.sh --uninstall
```

It stops and removes the units (manifest `~/.config/maestrodesk/installed-units`), removes the MCP declaration and
the `~/.local/bin/maestro` link. It keeps the rest, and lists it with its paths: program (`~/dispatch`, `~/web`, `~/voice`,
`~/modules`, `~/maestro`), voice (`~/.local/share/maestro-speak`), `~/.dispatch` (data), the instance (settings), linger. Remove
those by hand if wanted.

## 8. `maestro` command reference

| Command | Purpose |
|---|---|
| `maestro init [--instance DIR] [--set key=value]...` | Create the instance folder (never overwrites). |
| `maestro doctor [--offline] [--sandbox auto\|on\|off]` | Check the installation. Exit 1 if a check fails. |
| `maestro status` | Units, Producer session, desk address. |
| `maestro units [--out DIR \| --install \| --uninstall \| --list] [--mode user\|system] [--home DIR] [--etc DIR] [--sandbox auto\|on\|off] [--set KEY=VALUE]...` | Render `units/*.in` (`--home`: service user's home, rendering only; `--etc`: system unit folder; `--set`: override an `install.conf` value). |
| `maestro conf [--set KEY=VALUE]...` | Read or update `install.conf`. |
| `maestro module ID on\|off` | Switch an [optional module](modules.md) in `config.json`, without touching the others. Exit 1 if `MAESTRO_MODULES` or the registry decides otherwise. |
| `maestro engine --install` | Copy the engine files of the clone into the home folder. |
| `maestro engine --record` | Only write `~/.dispatch/engine.json` (installed version, [update-check](update-check.md)); run by `deploy.sh`. |
| `maestro update [--check] [--regen-prompt] [--no-restart] [-- INSTALL_ARGS]` | Update the clone and the installation (§2.4). |

Global option: `--instance DIR`. Environment: `MAESTRO_INSTANCE`.

## 9. Troubleshooting

| Message | Action |
|---|---|
| `a service did not start` | `maestro doctor`: which one, and what to do. |
| `start of the service was attempted too often` | More than 5 starts in 15 min, those by hand count (desk restarted after each change of `config.json`): `systemctl --user reset-failed maestro-web`, then `systemctl --user start maestro-web`. |
| `Linux with systemd required` | The installer runs on Linux only. |
| `missing: ...` | Install the listed packages (command given in the message). |
| `claude: command not found`, `maestro: command not found` | `~/.local/bin` is not on the `PATH` of this terminal: command at the end of `install.sh`. |
| `Claude Code not found` | Install it, then re-run `./install.sh`. |
| `run as the user who will own MaestroDesk (not root), or use --system` | User mode: run `./install.sh` without `sudo`, or install in system mode. |
| `--system must run as root` | `sudo ./install.sh --system`. |
| `this installation is in ... mode` | Use the saved mode, or `./install.sh --uninstall` first. |
| `this clone is not readable by ...` | System mode: clone the repository where the service user can read it. |
| `the services stop when ... logs out` | `sudo loginctl enable-linger <user>`. |

## Failure alerts

`ON_FAILURE` (`--on-failure`, or `maestro conf --set ON_FAILURE=…` then `./install.sh`) names the unit that systemd starts
when a service fails. MaestroDesk does not provide it.

| Subject | Detail |
|---|---|
| Where the alert unit must exist | In **both** managers: `/etc/systemd/system/` for the system units, `~/.config/systemd/user/` of the service user for the user units. In system mode `maestro-events`, `maestro-hygiene`, `maestro-dictee` and `maestro-speak` are still user units. In user mode, the user side is enough. |
| Missing on one side | No error: the journal of the service only says `Failed to enqueue OnFailure= job, ignoring: Unit … not found`. Check: `systemctl cat 'notify-failure@x.service'` and `systemctl --user cat 'notify-failure@x.service'`. |
| Services with an alert | All but `maestro-metrics` (every minute) and `maestro-quota` (every 15 min): each failed run would send one. |
| One alert per breakdown | The services that are always restarted have `RestartMode=direct`: a crash followed by a restart is silent, the alert leaves when systemd gives up. |
| When systemd gives up | More than 5 starts in 15 min (`maestro-events`: 10). Restarts by hand and by a deployment count. |
| systemd older than 254 | `RestartMode=` is unknown: a warning in the journal, the unit works, and each crash sends an alert (6 for a limit of 5) instead of one. |
| No alert | A service that crashes too slowly to reach the limit (about every 3 min or more; `maestro-events`, every 90 s or more) is restarted for ever. Likewise `maestro` when its wait for the API ends on `TimeoutStartSec` (connections that hang): it keeps trying until the network is back. See `systemctl show <unit> -p NRestarts`. |
| After the alert | The service stays stopped, and `try-restart` (`maestro update`) does not start it. Once the cause is fixed: `systemctl [--user] reset-failed <unit>`, then `systemctl [--user] start <unit>`. |

## Not verified

- First start of the Producer after a real `/login` (tried on Debian 13 with a fake token and a closed API address, user and system mode).
- The steps of [Free discussions](#free-discussions) with a real token.
- An alert received from a real alert unit; `RestartMode=direct` on a version of systemd other than 255 (tried there with
  small test units: crash, clean exit, failed or timed-out `ExecStartPre`, `forking`).

- Host distributions other than WSL Ubuntu 24.04 (systemd 255) and WSL Debian 13 (systemd 257).
- `setup-worker.ps1` on a new Windows PC, and the rule of §6 for another network than Tailscale.
- `--voice` on real hardware (the speech service still lives in `voice/`); the microphone of a browser after `--voice`.
- Worker registration step of §6.
- `maestro update` in system mode and on a real host (tested with the fakes of `tests/test_update.py`).
