# MaestroDesk

**Run Claude Code on your Windows PCs and your Linux host from one conversation.** One Claude Code session, the
**Producer**, lives on the Linux host. Tell it what you need: it splits the work into tasks, sends each one to Claude Code
on the machine that holds the project (over SSH for the PCs), relays the questions to you and brings the results back.

Talk to it from claude.ai, the Claude apps (Remote Control) or the MaestroDesk web desk.

*Unofficial project, not affiliated with, endorsed by or sponsored by Anthropic. Claude and Claude Code are products of
Anthropic.*

![Diagram: the Producer on a Linux host sends tasks to Claude Code on two Windows PCs and on the host itself](docs/images/overview.png)

## Is it for you?

| Your situation | Does it fit? |
|---|---|
| One person, several Windows PCs (and projects on the Linux host if you like), and you want to hand off work from one place | Yes, this is what it is built for |
| One PC and a few projects | Probably more than you need: the Claude apps may be enough |
| Work to run on Macs or on other Linux PCs, or a team with several users | Not supported today |

One Claude subscription is enough. [INTEGRATING.md](INTEGRATING.md) helps you, or your AI assistant, decide in more detail.

## What it does

- **Work stays where the project is.** Each task is a `claude -p` run in a folder you registered, on the machine that has the
  repository, the GPU or the editor it needs. [Tasks](docs/tasks.md)
- **Questions reach you, answers go back.** A worker that needs a decision stops on a `QUESTION:`; your answer resumes the
  same session. [Tasks](docs/tasks.md)
- **It watches your quota.** It reads the 5-hour and 7-day usage that Claude Code reports, and when an account runs short
  it queues tasks, or reroutes them to a twin project on another account if you declared one. [Quota](docs/quota.md)
- **The next step starts at the right moment.** The Producer can be woken when a task ends or when a PC comes back online,
  and carry on from there. [Events](docs/events.md)
- **One desk for everything.** A web page with the conversation, the tasks, the open questions and the state of each PC, plus
  post-its and mind maps. [Post-its](docs/postits.md) · [Mind maps](docs/mindmap.md)

> **Security warning.** MaestroDesk gives whoever controls the host, or the desk, the ability to run
> Claude Code on every registered PC, and the worker SSH key gives an administrator shell on each PC.
> Protect the host and the desk like an SSH key to all your machines. Do not expose the desk to the
> internet without authentication and TLS. Read [SECURITY.md](SECURITY.md) before installing.

## Quick start

Check the [requirements](#requirements) first: a Linux host with systemd, and Windows PCs on the same
[Tailscale](https://tailscale.com/download) network as the host.

**1. On the Linux host**, as an ordinary user who may use `sudo` (not root), prepare the system (Debian / Ubuntu), then install Claude Code:

```sh
sudo apt-get update
sudo apt-get install -y git curl tmux openssh-client python3 python3-venv dbus-user-session
sudo loginctl enable-linger $USER     # the services keep running when you log out, and start at boot
curl -fsSL https://claude.ai/install.sh | bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc && . ~/.bashrc
```

Install MaestroDesk, log in to Claude once, then start the Producer:

```sh
git clone https://github.com/hydropix/maestrodesk.git ~/src/maestrodesk
cd ~/src/maestrodesk
./install.sh
cd ~/maestro && claude     # /login, then "Yes, I trust this folder" (not the default answer), then /exit
systemctl --user restart maestro
maestro status             # "Producer session: running"
```

The Producer does not start before the login; `maestro status` says what it is waiting for.

**2. Still on the host**, show its **public** SSH key, one line to copy (no such file: create the key with `ssh-keygen -t ed25519`):

```sh
cat ~/.ssh/id_ed25519.pub
```

**On each Windows PC**, install Claude Code and log in, from an ordinary PowerShell:

```powershell
irm https://claude.ai/install.ps1 | iex
claude auth login     # "claude" not found: open a new PowerShell first
```

Then, from a PowerShell opened as administrator, with the line copied from the host between the quotes:

```powershell
cd $HOME
irm https://raw.githubusercontent.com/hydropix/maestrodesk/main/setup-worker.ps1 -OutFile setup-worker.ps1
powershell -ExecutionPolicy Bypass -File .\setup-worker.ps1 -MaestroKey "ssh-ed25519 AAAA... me@host"
```

It installs the SSH server of Windows and opens it to the Tailscale network only
([another network](docs/install.md#6-worker-pcs)).

**3. Back on the host**, add each PC to `~/.ssh/config`, with the Windows account that is logged in to Claude Code (it
must be an administrator), then connect once with `ssh my-pc` to accept the key of the PC:

```
Host my-pc
    HostName <Tailscale name of the PC>
    User <Windows user name>
```

**4. Ask the Producer** to register `my-pc` and a project folder on it, then check everything on the host with `maestro doctor`.

The desk listens on `http://127.0.0.1:8740` on the host. To reach it from another device, set up authentication first:
[exposing the desk](docs/install.md#5-exposing-the-desk). Full guide: [docs/install.md](docs/install.md).

## How it fits together

```
claude.ai / mobile / desktop app
        │  Remote Control
        ▼
 Linux host (systemd, tmux)
   ├─ Producer: one Claude Code session (MCP server "dispatch")
   ├─ maestro-web: the desk (browser, 127.0.0.1:8740 by default)
   └─ maestro-events, quota / metrics / hygiene timers
        │  ssh (Tailscale or LAN)
        ├──────────────────────┬──────────────────────┐
        ▼                      ▼                      ▼
   Windows PC            Windows PC             Windows PC
   claude -p (worker)    claude -p (worker)     claude -p (worker)
```

- Each task is a `claude -p` run on a worker PC, in a project folder you registered. Its state lives under
  `~/.dispatch/tasks/<id>/` on the host.
- The host can run tasks too, without SSH: ask the Producer to register it as a machine with `shell=local`.
- A worker that needs an answer ends its output with a line `QUESTION: ...`. You answer, and the reply
  resumes the same session (`claude --resume`).
- The desk shows tasks, questions, quota gauges and the state of each PC. It can also open meetings with a
  project's session, read-only.

The full picture is in [docs/architecture.md](docs/architecture.md).

## Requirements

- **Host**: Linux with systemd (tested under WSL: Ubuntu 24.04, Debian 13), Python 3.11 or later with its `venv` module,
  `tmux`, `git`, `curl`, `ssh`, [Tailscale](https://tailscale.com/download/linux) to reach the PCs, and Claude Code for the user
  who runs the Producer.
- **Each worker PC**: Windows with [Tailscale](https://tailscale.com/download/windows), OpenSSH Server (installed by
  `setup-worker.ps1`), and Claude Code logged in for the Windows user that runs the workers.
- **Accounts**: one Claude subscription is enough (log the same account in on the host and every PC); a second
  one adds headroom ([INTEGRATING.md](INTEGRATING.md#how-many-claude-accounts-one-is-enough)). Every user brings
  their own Claude accounts and subscriptions. MaestroDesk does not share,
  pool or proxy credentials. Each worker uses the Claude account signed in on its own PC, and the Producer
  uses the account of the host user. The quota rules read the 5-hour and 7-day usage that Claude Code reports
  (see [docs/configuration.md](docs/configuration.md)).
- **Optional**: dictation (`./install.sh --voice`, about 800 MB) and a voice that reads the replies, in French only
  (`./install.sh --speak`, about 250 MB). Reload the page of the desk afterwards; browsers give the microphone only to
  `localhost` or an https address.

## Limits

- Workers run unattended (`claude -p`): no permission prompt can be clicked. An action outside the permissions is
  refused; the worker then usually stops on a `QUESTION:` that you answer from the desk or the apps, and the same
  session resumes. Narrow `allowed_tools` per project and start with the default `auto` permission mode.
- Work runs on Windows PCs (OpenSSH with a `cmd` shell) and on the Linux host itself. Other Linux PCs and Macs are not
  supported yet.
- One Producer per installation, one user: the desk authenticates by Tailscale identity, Cloudflare Access or a
  shared secret, with no user accounts and no roles.
- Worker PCs must stay awake: there is no Wake-on-LAN. A task is refused at once if its PC does not answer
  (nothing is created; it can wait for the PC with a `when: online` promise). A PC that sleeps during a task ends
  it as failed; the task can be resumed.
- Quota rules are based on the usage Claude Code reports. When an account is tight they warn, reroute a task
  to a twin project, or queue it; a freeze of an account refuses new tasks until its reset.
- Releases are tagged (latest: `v0.2.0`, 2026-12-31); between two releases the latest commit of the default branch
  is supported. Updating an installation: [docs/install.md](docs/install.md#24-updating).

## Documentation

| File | Content |
|---|---|
| [docs/install.md](docs/install.md) | Installation of the host and of the worker PCs, options, instance folder, uninstall, `maestro` commands |
| [docs/architecture.md](docs/architecture.md) | Principles, data flow, data files, repository layout |
| [docs/modules.md](docs/modules.md) | Optional modules: manifest, discovery, activation, desk API, shipped modules |
| [docs/configuration.md](docs/configuration.md) | Every setting, its environment variable and default, precedence, instance folder |
| [docs/tasks.md](docs/tasks.md) | Task lifecycle, cancellation, injected messages, blocked tasks, hygiene |
| [docs/quota.md](docs/quota.md) | Quota caution rule: levels, twins, queue, hard limit |
| [docs/events.md](docs/events.md) | `when` subscriptions and the `maestro-events` service |
| [docs/deploy.md](docs/deploy.md) | Deploying the engine with `deploy.sh`: groups, checks, backup, rollback |
| [docs/pitfalls.md](docs/pitfalls.md) | Technical pitfalls met while building MaestroDesk, with the method that works |
| [docs/contributing-a-feature.md](docs/contributing-a-feature.md) | Taking a feature from your installation into the engine |
| [SECURITY.md](SECURITY.md) | Threat model, defaults, recommendations, reporting |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Environment, tests, style, commits, translations, review |
| [LICENSE](LICENSE), [NOTICE](NOTICE) | Apache License 2.0; third-party components and their notices |
