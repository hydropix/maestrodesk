# MaestroDesk

MaestroDesk runs one Claude Code conversation, the **Producer**, on a Linux host. You talk to the Producer
from claude.ai or the Claude mobile and desktop apps (Remote Control), or from the MaestroDesk web desk. The
Producer does not write code itself: it splits the work into tasks and sends each task over SSH to Claude
Code (`claude -p`) on your Windows PCs, the **workers**. Results come back to the conversation; questions
from a worker are relayed to you, and your answer goes back to the same worker session.

> **Security warning.** MaestroDesk gives whoever controls the host, or the desk, the ability to run
> Claude Code on every registered PC, and the worker SSH key gives an administrator shell on each PC.
> Protect the host and the desk like an SSH key to all your machines. Do not expose the desk to the
> internet without authentication and TLS. Read [SECURITY.md](SECURITY.md) before installing.

MaestroDesk is an unofficial project. It is not affiliated with, endorsed by or sponsored by Anthropic.
Claude and Claude Code are products of Anthropic.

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
- A worker that needs an answer ends its output with a line `QUESTION: ...`. You answer, and the reply
  resumes the same session (`claude --resume`).
- The desk shows tasks, questions, quota gauges and the state of each PC. It can also open meetings with a
  project's session, read-only.

The full picture is in [docs/architecture.md](docs/architecture.md).

Not sure it fits you? [INTEGRATING.md](INTEGRATING.md) is written for an LLM assistant: its first section says
who should install it whole (one person, several Windows PCs, many projects), whether one Claude account is
enough (yes), how unattended tasks behave and the security model. The rest helps an assistant merge
MaestroDesk's ideas into a harness you already run.

## Requirements

- **Host**: Linux with systemd (tested on WSL Ubuntu 24.04, systemd 255), Python 3.11 or later, `tmux`,
  `git`, `curl`, `ssh`, and Claude Code for the user who runs the Producer.
- **Each worker PC**: Windows with OpenSSH Server, [Tailscale](https://tailscale.com) (or another network
  path from the host), and Claude Code logged in for the Windows user that runs the workers.
- **Accounts**: one Claude subscription is enough (log the same account in on the host and every PC); a second
  one adds headroom ([INTEGRATING.md](INTEGRATING.md#how-many-claude-accounts-one-is-enough)). Every user brings
  their own Claude accounts and subscriptions. MaestroDesk does not share,
  pool or proxy credentials. Each worker uses the Claude account signed in on its own PC, and the Producer
  uses the account of the host user. The quota rules read the 5-hour and 7-day usage that Claude Code reports
  (see [docs/configuration.md](docs/configuration.md)).
- **Optional**: dictation (`install.sh --voice`) downloads about 700 MB of speech model.

## Quick start

```sh
git clone https://github.com/hydropix/maestrodesk.git ~/src/maestrodesk
cd ~/src/maestrodesk
./install.sh                                     # installs the units, the venvs and the instance folder
```

Then, on each worker PC, from an administrator PowerShell, run `setup-worker.ps1 -MaestroKey <host .pub>`.
The script refuses to run without a key and never embeds one. Then register the PC and a project with the
Producer, and check the installation with `maestro doctor`.

The step-by-step guide, options, uninstall and troubleshooting are in [docs/install.md](docs/install.md).

## Limits

- Workers run unattended (`claude -p`): no permission prompt can be clicked. An action outside the permissions is
  refused; the worker then usually stops on a `QUESTION:` that you answer from the desk or the apps, and the same
  session resumes. Narrow `allowed_tools` per project and start with the default `auto` permission mode.
- Workers are Windows PCs (OpenSSH with a `cmd` shell). There is no worker for other systems yet.
- One Producer per installation, one user: the desk authenticates by Tailscale identity, Cloudflare Access or a
  shared secret, with no user accounts and no roles.
- Worker PCs must stay awake: there is no Wake-on-LAN. A task is refused at once if its PC does not answer
  (nothing is created; it can wait for the PC with a `when: online` promise). A PC that sleeps during a task ends
  it as failed; the task can be resumed.
- Quota rules are based on the usage Claude Code reports. When an account is tight they warn, reroute a task
  to a twin project, or queue it; a freeze of an account refuses new tasks until its reset.
- Releases are tagged (first: `v0.1.0`, 2026-12-13); between two releases the latest commit of the default branch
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
