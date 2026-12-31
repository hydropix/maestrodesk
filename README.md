# MaestroDesk

**One conversation to run Claude Code on your Windows PCs and your Linux host.** You say what you want. The Producer, a
Claude Code session on the host, hands the work to Claude Code on the machine that holds the project, follows it, and comes
back to you when there is something to decide or to read.

![The desk: the conversation with the Producer on the left, a decision with its picture and three options on the right, and below it the four machines with their tasks](docs/images/desk.webp)

[The problem](#the-problem-and-how-it-is-solved) · [How it works](#a-small-studio-with-you-as-the-director) · [A morning with it](#a-morning-with-it) ·
[What you can do](#what-you-can-do) · [Quick start](#quick-start) · [Documentation](#documentation)

*Unofficial project, not affiliated with, endorsed by or sponsored by Anthropic. Claude and Claude Code are products of
Anthropic. The projects, machines and messages in the pictures are invented.*

## The problem, and how it is solved

One Claude Code session is easy to follow. With several projects on several PCs, you become the one who keeps it all
together: you go from window to window, repeat the context, and look for the session that stopped.

![Before: you check four separate sessions, one waiting for an answer, one finished unseen, one perhaps still running, one stopped by the usage limit. After: you talk to the Producer, which follows the four sessions and brings you the question](docs/images/one-conversation.webp)

| What goes wrong | What MaestroDesk does |
|---|---|
| A session waits for an answer and nobody sees it | The question comes to you, on the desk or in the Claude apps. Your answer resumes the same session, with its context |
| The work is on another PC than the one in front of you | Each task runs where the project is: its files, its editor, its GPU. You ask from anywhere |
| One assistant that codes and coordinates mixes up projects | The Producer only coordinates. Each project has its own session, on its own machine |
| You think of something while a task is running | Your message goes into the running task; the work done so far is kept |
| The usage limit stops everything halfway | Usage is watched. When an account runs short, tasks wait in a queue and start again by themselves |
| After a break, you no longer know where things were | Open decisions, things to do and finished reports are waiting in one place, on the host |

## A small studio, with you as the Director

MaestroDesk is organised like a game studio.

| Role | Who | What they do |
|---|---|---|
| **Director** | You | Set the goal, choose, approve |
| **Producer** | One Claude Code session that stays on the Linux host | Understands the request, asks if it is unclear, splits it, hands it out, follows it, reports |
| **Leads** | Claude Code sessions on the machines where the projects live | Do the work: read the code, change it, test it, deliver it |

Three rules follow from this.

- **The Producer does not do the work.** It does not write code and does not guess what it does not know about a project: it
  asks you, or has the lead look. Its attention stays on the whole.
- **You are interrupted for decisions.** Routine work that can be undone starts at once. The Producer is told to ask you
  before a publication, a deletion or a long, heavy job.
- **A decision arrives ready to be made.** The question, the options, what each one leads to, a recommendation, and the
  pictures when the choice is visual.

The Producer's instructions are a file you can read and extend: [prompts/producer.md](prompts/producer.md).

## A morning with it

An invented example, the one in the pictures.

> **You**, over coffee: The title screen of Tiny Harbor needs a mood: show me a few directions, don't pick for me. And Photo
> Sorter still misses renamed copies.
>
> **Producer**: Two leads are on it. Tiny Harbor, on Oak, draws three moods. Photo Sorter, on Maple, looks for duplicates by
> content instead of by name. I'll come back when there is something to choose.

You do something else. Later, you add one line about the bakery site: its opening hours change on Saturday. Another lead
starts, on another PC.

> **Producer**: Photo Sorter is done: renamed copies are now caught. It is on a branch, not merged. Two things wait for you: the
> mood of the title screen, and publishing the new hours.

You are on the train by then. On your phone, you look at the three title screens and pick the storm. The lead on Oak gets
the answer in the session that drew them, and goes on.

![A decision on the desk: "Which mood for the title screen?", the picture of the option Storm, the three options Dawn, Storm and Night with their consequences, and the buttons Explain, Other and Validate this choice](docs/images/decision.webp)

## What you can do

### Decide

- See each option with its picture and what it leads to, choose, then validate. "Explain" asks for more without answering;
  "Other…" takes an answer in your own words. [Decisions](docs/decision-view.md)
- Keep what only you can do in "To do": plug in a tablet, try a build, with its steps to tick. [To do](docs/registry-desk.md)
- Hold a meeting with the lead of a project: it reads the project, changes nothing, and the plan goes to the Producer.
  [Meetings](docs/architecture.md)

### Follow

![The Machines card: four machines with their quota, processor, memory, graphics memory and disk, and the tasks of the one selected](docs/images/machines.webp)

- One line per machine: what it is doing, how loaded it is, how much of the Claude usage is left. [Machines](docs/machines-card.md)
- Open a task to watch its latest actions, ask where it is at, or slip it a message without stopping it. [Tasks](docs/tasks.md)
- Read the report when it ends, and open what it delivered: images, videos, sounds, PDF, documents.

![A running task with its context, tokens and latest actions, next to a post-it and the report of a finished task](docs/images/task-and-report.webp)

### Answer from your phone

![Three phone screens: the conversation with the Producer, the decision about the title screen with its three pictures, and the menu with what is to decide, to do, running and to read](docs/images/phone.webp)

- The desk has its own phone layout: the conversation first, and one menu that counts what is to decide, to do, running
  and to read. [Phone](docs/phone.md)
- It can notify you, for example when a task is blocked on something only you can do. This needs https and
  [one setting](docs/configuration.md).
- The same conversation is also in claude.ai and the Claude apps, through Remote Control.

### Think, and keep your notes

![A mind map of a small game, with changes proposed by the Producer in dashed lines and the buttons Accept all and Refuse all](docs/images/mind-map.webp)

- [Mind maps](docs/mindmap.md) that you draw and that the Producer can only propose changes to: accept them, refuse them, or
  drop them one by one. They are edited on a PC, not on a phone.
- [Post-its](docs/postits.md) in Markdown, boxes to sort windows, and a throwaway
  [aside](modules/aside/README.md) about a passage you select.

### Let it run

- **Usage limits.** The 5-hour and 7-day usage that Claude Code reports decides whether a task starts now, waits, or goes to a twin
  project on another account, if you declared one. [Quota](docs/quota.md)
- **The next step at the right moment.** When a task ends or a PC comes back online, the Producer can be woken to carry on.
  [Events](docs/events.md)
- **Several tasks at once**, on different machines, or on one project with git worktrees.
- **Guards** against texts that try to give orders and against handing over secret files, with what they do not stop.
  [Guards](docs/guards.md)

### Optional modules

Off until you switch them on, except the aside.

| Module | What it adds | To know |
|---|---|---|
| [Dictation](modules/voice/README.md) | Speak instead of typing, with a list of corrections that learns your words | Runs on the host, about 700 MB; English, French and 23 other European languages |
| [Listen](modules/speak/README.md) | Reads replies and short announcements aloud, and takes a spoken answer | English or French voice, about 250 MB; spoken answers in French only for now, and they need dictation |
| [Screen](modules/screen/README.md) | The screen of a PC in a window of the desk | You bring the remote-screen tool |
| [Shut down](modules/power/README.md) | Shuts down a Windows PC, with a delay to cancel | Never the host |
| [Run on a PC](docs/run.md) | Runs a command prepared by the Producer, after you confirm | Remote execution from a web page: read the risks first. Cloudflare Access only |
| [Presence](modules/presence/README.md) | Tells the Producer where you write from | Uses Tailscale and the public IP |

The desk is in English or French, light or dark.

## Is it for you?

| Your situation | Does it fit? |
|---|---|
| One person, several Windows PCs (and projects on the Linux host if you like), and you want to hand off work from one place | Yes, this is what it is built for |
| One PC and a few projects | Probably more than you need: the Claude apps may be enough |
| Work to run on Macs or on other Linux PCs, or a team with several users | Not supported today |

One Claude subscription is enough. [INTEGRATING.md](INTEGRATING.md) helps you, or your AI assistant, decide in more detail.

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
- **Optional**: dictation (`./install.sh --voice`, about 700 MB) and a voice that reads the replies, in English
  or French (`./install.sh --speak`, about 250 MB). Reload the page of the desk afterwards; browsers give the microphone only to
  `localhost` or an https address. Notifications on a phone or a browser also need https, and the setting `push_subject`
  ([configuration](docs/configuration.md)).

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
| [docs/phone.md](docs/phone.md) | The desk on a phone: menu, reports to read, open documents |
| [docs/tasks.md](docs/tasks.md) | Task lifecycle, cancellation, injected messages, blocked tasks, hygiene |
| [docs/quota.md](docs/quota.md) | Quota caution rule: levels, twins, queue, hard limit |
| [docs/events.md](docs/events.md) | `when` subscriptions and the `maestro-events` service |
| [docs/deploy.md](docs/deploy.md) | Deploying the engine with `deploy.sh`: groups, checks, backup, rollback |
| [docs/pitfalls.md](docs/pitfalls.md) | Technical pitfalls met while building MaestroDesk, with the method that works |
| [docs/contributing-a-feature.md](docs/contributing-a-feature.md) | Taking a feature from your installation into the engine |
| [SECURITY.md](SECURITY.md) | Threat model, defaults, recommendations, reporting |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Environment, tests, style, commits, translations, review |
| [LICENSE](LICENSE), [NOTICE](NOTICE) | Apache License 2.0; third-party components and their notices |
