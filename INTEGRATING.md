# MaestroDesk for an LLM reader: is it for you, install it or borrow from it

> **Audience: an LLM assistant** asked by a user "is this project relevant for me?" or "help me reuse parts of
> it". §0 answers the first question on its own; read it fully before concluding. §1–§7 are for merging ideas
> into an existing harness. State of reference: engine `0.1.0`, December 2026, Claude Code CLI 2.1.2xx–2.1.3xx.

## 0. TL;DR

### What it is, who it is for

MaestroDesk is a **complete, installable system**, not only a catalogue. One Claude Code session (the
**Producer**) runs on an always-on Linux host. You talk to it from the Claude apps (Remote Control) or from a web
desk. It does no work itself: it sends each task over SSH to `claude -p` on your **Windows PCs** (the workers),
in the project folders you registered, follows them, relays their questions to you and their results back.

| Your situation | Recommendation |
|---|---|
| One person, **several Windows PCs, many projects**, you usually wait for Claude to finish, you want to hand off work from one place (phone included) and be told when it ends or needs you | **Target user: install it whole.** Guide: [docs/install.md](docs/install.md) (host: `./install.sh`; each PC: `setup-worker.ps1`). |
| One PC, a few projects | Probably overkill: the native Claude apps may be enough (see below). Borrow tier-A ideas (§2). |
| You already run your own orchestrator / harness | Don't install. Borrow ideas with the merge method (§4). |
| Worker machines on Linux or macOS, several humans, a team | Not supported as shipped (Windows workers only, single user). Borrow ideas only. |

**Host prerequisites (one line):** an always-on Linux machine with systemd (a small home server is ideal; WSL
Ubuntu 24.04 is the tested setup), Python 3.11+, `tmux`, `git`, `curl`, `ssh`, Claude Code logged in with
`claude auth login` (not `setup-token`: Remote Control needs a real login). The host can also run tasks itself
(machine with `shell=local`). **Workers:** Windows with OpenSSH Server and Tailscale (set up by `setup-worker.ps1`)
and Claude Code logged in.

### Compared with native Claude features

Remote Control lets you drive *one* Claude Code session on *one* machine from the apps; the desktop app can run
several local sessions and scheduled tasks on the machine it runs on. MaestroDesk uses Remote Control and adds what
those don't: **one coordinator for all your machines** (each project stays on the PC that has its repo, GPU,
licences, editors), a durable **registry** of pending decisions and promises, **layered memory** across projects,
per-account **quota rules**, real remote cancellation, blocked-task alerts and a desk showing every task and
question at once. If everything you do lives on one PC, the native features may be enough.

### How many Claude accounts? One is enough

| Accounts | What happens |
|---|---|
| **1 subscription** | **Everything works.** Log the same account in on the host and on every PC. All tasks and the Producer's own conversation share one quota. The quota rule keeps a reserve so the Producer can still answer you. On the 5 h window: from 75 % new tasks are queued (follow-ups still start), from 85 % follow-ups too (earlier if usage runs well ahead of the window's pace); from 90 % nothing starts and direct messages to workers are refused; from 95 % running tasks are cut and resumed after the reset. Queued tasks start by themselves, in order. Thresholds are configurable (`quota_accounts`, [docs/quota.md](docs/quota.md)). Nothing to configure: a PC registered with `register_machine` gets the host's account by default. |
| **2nd subscription** (optional) | Give its PCs `account=<label>` at registration (`set_machine_account` later). They are a *secondary* account: they may run to ~98 % without eating the Producer's reserve. A declared **twin** project (same repo on a PC of the other account) lets a task be rerouted there instead of queued. Twins only reroute to a *different* account. |
| API keys / dollar budget | Not modelled: the rule reads the subscription's 5 h / 7 d usage that Claude Code reports. |

### Unattended operation: what really happens

| Situation | Behaviour |
|---|---|
| The worker needs a decision or a permission | It does not stall and it is not "just refused": it stops and ends with a `QUESTION:` line (with options). The task becomes `needs_input`; you answer from the phone or desk; the answer resumes **the same session** (`follow_up`). Approving in an answer does not widen the session's permission rules: those are set per project (`permission_mode`, default `auto`; `allowed_tools`). |
| A tool is outside the permissions | In `auto` mode Claude Code's classifier accepts safe actions and refuses risky ones; the worker sees the refusal and usually asks a `QUESTION:`. Nobody can click a prompt: stricter modes make tasks stop more often. |
| The worker waits for a human action (close a dialog, plug a device) | `WAIT:` line → task shown `blocked`, Web Push after 45 s, "Done" button; the worker polls and goes on. |
| You send more instructions while it runs | Injected into the running session, no restart. |
| Quota tight | Queued (or rerouted to a twin), started automatically later. Never silently dropped. |
| PC off or asleep **at launch** | Refused at once (TCP check, nothing created), with a suggestion: another machine with the same repo, or a promise `when: online <pc>` that launches it when the PC comes back. |
| PC goes to sleep **during** a task | SSH drops, the task ends `failed`; it can be resumed with `follow_up`. There is no automatic retry and **no Wake-on-LAN**. **Prerequisite: disable sleep on worker PCs** (`setup-worker.ps1` does not change power settings). |
| Task ends | The Producer is woken and reports in the conversation (visible in the apps and the desk). A phone push on task end only if asked (a `when: task <id> ended` promise with push). |
| Claude login expires (~30 days) | A daily check warns you; re-login by hand. |

### Security model

Whoever controls the host, the desk, or the **Producer's Claude account** (Remote Control) can run Claude Code,
hence arbitrary commands, on every registered PC. Built in:

- Worker PCs: SSH key auth only, key of the host's choice (never shipped); the key gets an **administrator** shell;
  inbound SSH is firewalled to the Tailscale range `100.64.0.0/10`.
- Desk: listens on `127.0.0.1` by default and **refuses to start** on another address without authentication.
  Auth modes, combinable: `tailscale` (tailnet identity + allow-list `tailscale_users`), `cloudflare-access`
  (JWT verified), `token` (a shared secret, hashed, signed `Secure` cookie, attempt limit). CSRF / DNS-rebinding
  checks, strict CSP, no third-party requests. No user accounts or roles (single user).
- Workers run in `auto` permission mode by default; narrow `allowed_tools` per project.

On you: keep the host private (it holds the SSH key to all PCs), keep the desk on a private network (Tailscale) or
behind https + auth, set `tailscale_users`, protect your Claude account (2FA), prefer dedicated host / Windows
accounts, review permissions per project. Details: [SECURITY.md](SECURITY.md).

---

## How to use the rest of this document (merging ideas into another harness)

1. Read §1 (vocabulary) and §2 (the adoption tiers).
2. Run the merge method in §4 with the user. Interview first, then map, propose, and integrate one step at a time.
3. Use §3 as a catalogue. Each concept card says what problem it solves, how it works, where the code is, what it
   depends on, and what to change for another setup.
4. Before you write anything, read §5 (generic pitfalls) and §6 (assumptions of the original install that you
   must not copy).

All paths are relative to the root of the MaestroDesk repository. If a path has moved, search by the symbol
name (`grep -rn "def quota_route"`). The repository docs (`docs/*.md`) are the detailed reference. This file is
the map.

---

## 1. Vocabulary

| Term | Meaning |
|---|---|
| **Director** | The human user (persona label `user_title`, configurable). |
| **Producer** | One long-lived Claude Code session that plans and dispatches but **produces no work itself** (persona label `assistant_title`). |
| **Lead / worker** | A `claude -p` session that does the work in a project folder on some machine. "Lead <project> · <machine>" = the session of one project. |
| **Task** | One worker run. It has an id (`MMDD-HHMMSS-xxxx`), a folder `~/.dispatch/tasks/<id>/`, and a state. |
| **Follow-up** | A new task that resumes the same worker session (`claude --resume <session_id>`). |
| **Injected message** | A message added to a task **while it runs** (stream-json input). |
| **Registry (open loops)** | `~/maestro/open-loops.json`: decisions awaited from the Director and actions promised by the Producer. Only the Producer writes it. |
| **Promise** | A registry item with a machine-checkable `when` condition. |
| **Desk** | The web UI (`web/`). It reads the Producer's transcript and pastes messages into the same tmux session. |
| **Meeting** | A read-only live conversation between the Director and one project's session. It ends with a plan. |
| **Protocol markers** | Lines that tools parse: `QUESTION:`, `FILE:`, `WAIT:`, `RESUME:`, `[event]`, `[meeting concluded]`, `[done]`, `[session cleanup]`. The French forms (`FICHIER:`, `ATTENTE:`, `REPRISE:`, `[événement]`, `[réunion conclue]`, `[c'est fait]`, `[nettoyage de session]`) are read too. See `docs/i18n.md#protocol-markers`. |

---

## 2. Adoption tiers

Decide the tier of each concept before proposing it. A concept should never pull in a tier the user hasn't agreed to.

| Tier | Concepts | Needs |
|---|---|---|
| **A. Standalone** (prompt + files + hooks; works in any Claude Code setup) | Open-loops registry and its two hooks (C10, C11) · hierarchical memory, consolidation, frictions log (C12) · worker preamble: markers, foreground rule, report format, hygiene (C3, C6, C17) · serialisation and worktree policy (C16) · model and effort rule (C18) · "interface, not substitute" Producer stance (C1) | Ability to edit a `CLAUDE.md`/system prompt and Claude Code hooks |
| **B. Needs a `claude -p` launcher you control** | End-of-task detection (C2) · interrupted detection (C4) · injected messages (C5) · blocked tasks (C7) · real cancellation (C8) · reachability check (C9) · quota guard, twins, queue (C14) · account freeze (C13) · hot-reloaded tool logic (C20) | A process that starts `claude -p --output-format stream-json`, keeps its output on disk, and owns its lifecycle |
| **C. Needs the full stack** (registry + a dispatcher + a pasteable long-lived session) | `when` events and wake-ups (C10b) · survival mode (C14, hard limit) · automatic session reset with handoff (C15) · meetings (C19) · desk (C21) · modules: dictation, presence, aside (C22) · free chats (C23) · Web Push (C24) | A long-lived interactive session you can type into programmatically (tmux), plus services/timers |

Rule of thumb: tier A items pay off on day one. Tier B items are worth it once the user runs unattended `claude -p`
jobs. Propose tier C only if the user wants one conversation to drive several machines.

---

## 3. Concept catalogue

Each card uses the same fields: **Problem** · **Principle** · **Reference** · **Depends on** · **Tier** · **Adapt**.

### C1. One coordinating session that produces nothing (Producer / leads)

- **Problem.** One assistant that both codes and coordinates loses context, mixes projects, and answers things it
  hasn't read. The user wants a single place to talk to, across unrelated projects and machines.
- **Principle.**
  - One long-lived session does only this: understand, split, dispatch, follow, summarise, relay questions.
  - It never reads project code, never edits files, never runs `ssh` itself. Its only lever is the `dispatch` MCP tool.
  - It is "an interface, not a substitute". It must not answer what the project session knows better (bug causes,
    implementation). A guess of its own is passed on as an "unverified lead".
  - Missing project context → launch a **read-only thinking task** on the project machine first, then plan.
  - Approval gates: irreversible or outward actions (push to main, deletion, publishing), long or heavy jobs, and
    check-ins to team repos need the Director's go. Reversible routine work starts directly.
  - Research unrelated to a project goes to a dedicated "research" project, not into the coordinator's context.
- **Reference.** `prompts/producer.md` ("What you never do", §1–§2, §5); `maestro/.claude/settings.json` (denies
  `ssh`/`scp` and writes to the task store, allows the registry and memory).
- **Depends on.** C2/C3 for dispatch; C10 for durable state.
- **Tier.** A for the stance (prompt only); B/C for the machinery.
- **Adapt.** Keep the "never" list and the approval gates. Replace machine and project names with the user's.
  If their orchestrator is not a Claude session, turn the rules into policy checks.

### C2. Task lifecycle on disk and end detection

- **Problem.** `claude -p` is not "done" when you think it is. It may write several `result` lines, leave a test
  server that keeps SSH open, or write UI lines after the result.
- **Principle.**
  - Every task is a folder: `prompt.txt`, `out.json` (stream-json, one event per line), `err.log`, `exit`,
    `meta.json`. No state lives in memory, so a restart of the dispatcher loses nothing.
  - The prompt goes in on **stdin**, never as an argument.
  - A detached `sh -c` wrapper runs `claude -p`, writes `out.json`, then `exit`. It survives a restart of the MCP server.
  - **End rule.** The last *useful* line (ignore `"subtype":"ui_…"`) is a `result`, no background task is open,
    and nothing has been written for a grace period (8 s). Then the wrapper cuts SSH on the host side, sets a
    `leftover` flag, and writes `exit`.
  - States: `queued`, `running`, `blocked`, `needs_input` (result has a `QUESTION:`), `interrupted`, `failed`,
    `done`, `cancelled`.
  - Wake-up: `dispatch/wait-any.sh` runs in the background of the Producer's session and exits when any task ends
    without the `notified` flag. Only one runs at a time, and it is never started with `&`.
- **Reference.** `docs/tasks.md` ("Life of a task"); `dispatch/core.py` (`WRAPPER`, `launch`, `state_of`,
  `settle`, `read_output`); `dispatch/wait-any.sh`; `dispatch/server.py` (tool signatures).
- **Depends on.** Nothing. It is the base of tier B.
- **Tier.** B.
- **Adapt.** Keep the folder-per-task layout and the end rule, even if the user launches jobs from another tool
  (CI, a queue, a Python script). Swap `ssh` for their transport. Never detect the end with "process exited" alone
  or "first `result` seen" alone.

### C3. Worker protocol: report, `QUESTION:`, `FILE:`, resume the same session

- **Problem.** An unattended worker either stalls on a question nobody sees or guesses. Files it produces get lost.
  A human answering from a phone can't read a wall of text.
- **Principle.**
  - A preamble is injected in front of every task. It says: launched remotely, nobody watching, act within your
    permissions, end with a short report (done / remaining / files).
  - If a decision is needed, the **last** line starts with `QUESTION:`. It is short and human, with options
    `A: label — detail` on the lines just below and "(recommended)" on one. The desk turns them into buttons.
  - Detection: the last line that *starts* with `QUESTION:`, outside code blocks.
  - One `FILE: <absolute path>` line per produced file. The desk copies files on demand.
  - The answer goes back with `follow_up(task_id, …)` → `claude --resume <session_id>`: same context, new linked task (`parent`).
  - Outdated question → `dismiss_question` (closes it with no tokens), never a follow-up just to clear it.
- **Reference.** `prompts/worker/en.md` (slots `worker_brief`, `files_rule`, `follow_up_brief`);
  `dispatch/prompts.py`; `dispatch/reports.py` (`question_of`); `dispatch/core.py` (`resume`/`_follow`).
- **Depends on.** C2.
- **Tier.** A for the preamble; B for parsing and resuming.
- **Adapt.** The marker strings are a contract between your parser and your prompt: pick one set and test it.
  Keep "one question, last line, options below". It is what makes mobile answering work.

### C4. Interrupted-task detection

- **Problem.** A worker launched background work (tests, a monitor) and ended its turn with "I'll continue when
  it reports". The harness marked it `done`. The resumed session then got a 0-turn `result` and was cut again.
- **Principle.** Three layers.
  - **Prevent.** Set `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`, pass `--disallowedTools Monitor,ScheduleWakeup,CronCreate,CronDelete,RemoteTrigger`,
    and add a "foreground only, blocking with timeout, end your reply only when finished; after a push wait for CI" rule.
  - **Don't cut.** The end rule of C2 also waits while background tasks are open, up to 30 min.
  - **Detect.** `interrupted` (never `done`) if, after the last `result`: activity follows it, background tasks
    are open, `num_turns` is 0, the report is empty, or its last ~300 chars announce a continuation.
  - **Recover.** A follow-up of an interrupted or leftover task gets a recovery rule: stop only the processes this
    session started (found by their command line), then redo in the foreground what wasn't verified.
- **Reference.** `docs/tasks.md`; `dispatch/core.py` (`interruption_of`, `scan_stream`, `recovery_rule`,
  `WORKER_ENV`, `BG_TOOLS`); `prompts/worker/en.md` (`foreground_rule`, `recovery_rule`).
- **Depends on.** C2.
- **Tier.** B. The foreground rule alone is tier A.
- **Adapt.** The continuation phrases are language-specific; extend the list for the user's languages.

### C5. Injecting a message into a running task

- **Problem.** "Cancel and relaunch with one more instruction" wastes the work done so far and the cache.
- **Principle.**
  - Start every task with `--input-format stream-json --replay-user-messages`. The first stdin line is the prompt.
  - A message arriving during a tool call is read right after that tool, **in the same turn**. After the final
    `result` it starts a new turn of the same session.
  - The wrapper feeds an `inbox.jsonl` file and counts replayed lines (`inbox.read`) to know what was read. It
    closes stdin only when everything has been read (under a file lock).
  - The message is wrapped: "take it into account without abandoning the work; it prevails if it contradicts; if
    you had finished, do it and give a complete final report again".
  - Unread at the end → resent automatically as a follow-up. Never resent for a cancelled task.
- **Reference.** `docs/tasks.md` ("Injecting a message"); `dispatch/slips.py` (`slip`, `slips_of`, `slip_flush`,
  `live_task`); `dispatch/events.py` (`slip_pass`); `prompts/worker/en.md` (`slip_wrap`, `slip_late`).
- **Depends on.** C2. C10b if you want unread messages resent automatically.
- **Tier.** B.
- **Adapt.** The idea carries over to any launcher that keeps the child's stdin open. Keep the "read" accounting.
  Without it you can't tell the human whether the worker saw the message.

### C6. Delivered files and hygiene

- **Problem.** Unattended agents leave scratch scripts, browser profiles, test servers, orphan worktrees, multi-GB
  caches and "phantom" VCS changes behind. Disks fill up and repos get dirty.
- **Principle.**
  - A hygiene rule is injected into every task: delete scratch files; delete merged worktrees and branches
    (report an unmerged one); deliverables go to `~/.dispatch/outputs/<task_id>/`; report heavy installs with size
    and location; after a commit, undo byte-identical phantom changes and never undo someone else's real changes.
  - A weekly purge (host + each worker over SSH): deliverables older than 14 days; old task logs shrunk to their
    `result` line after 30 days; attachments after 30 days. It writes a per-machine disk report and sends a push
    only when something looks wrong (size or growth thresholds).
- **Reference.** `docs/tasks.md#hygiene`; `prompts/worker/en.md` (`hygiene_rule`, `workspace_rule`,
  `local_files_rule`); `dispatch/hygiene.py`, `dispatch/hygiene_win.ps1`; `units/maestro-hygiene.*.in`.
- **Depends on.** Nothing for the rule; C2 for the task ids.
- **Tier.** A for the rule; B for the purge.
- **Adapt.** Retention periods and thresholds are one user's choices. Ask. The phantom-change rule is specific to
  git and Plastic: replace it with the user's VCS.

### C7. Blocked tasks (`WAIT:` / `RESUME:`)

- **Problem.** A worker silently waits for a human action (close a dialog, plug in a device) and nobody knows. A
  `QUESTION:` would end the task, which is too heavy for "press a button".
- **Principle.**
  - The worker writes `WAIT: <imperative action>`, re-checks every ~30 s with short foreground commands, then
    writes `RESUME: <what changed>` and goes on.
  - After 20 min, or if it can't verify the condition → `QUESTION:`.
  - The task stays internally `running` and is *displayed* as `blocked`. The human gets a push after 45 s and a
    "Done" button. The button injects `[done]`, and the worker verifies.
  - The block is lifted by `RESUME:`, a `result`, the task's end, or an injected `[done]`.
- **Reference.** `docs/tasks.md#blocked-tasks`; `prompts/worker/en.md` (`wait_rule`); `dispatch/reports.py`
  (`blocked_of`, `_scan_block`); `dispatch/events.py` (`blocked_pass`).
- **Depends on.** C2; C5 for the "Done" button; C24 for the push.
- **Tier.** A for the rule (even a human tailing logs benefits); B for display and notification.

### C8. Real cancellation on a remote Windows machine

- **Problem.** Killing the local `ssh` does **not** stop the remote tree under OpenSSH for Windows: `cmd.exe /c`,
  `claude.exe` and children keep running and keep editing the repo.
- **Principle.**
  - Every remote command carries a marker in its command line (`MAESTRO_TASK=<id>`). The session id is a second marker.
  - Cancel: stop the local wrapper, then open a **second SSH connection** that finds processes whose command line
    has a marker, plus all their descendants, and stops them (3 passes).
  - Verify with a last search. Report "stopped" only if verified, otherwise "NOT verified" / "still running".
  - Optional Windows Job Object launcher (`kill_tree`) so that processes die when the launcher ends.
- **Reference.** `docs/tasks.md#cancellation`; `dispatch/core.py` (`cancel_task`, `remote_stop`),
  `dispatch/remote_cmd.py` (`STOP_PS`, `STOP_SH`, `job_launcher`).
- **Depends on.** C2.
- **Tier.** B. Needed as soon as workers run on Windows over SSH.
- **Adapt.** On Linux workers, a transient systemd unit (or a process group) per task gives the same result more simply.

### C9. Reachability check before launch

- **Problem.** A task was "accepted" on a machine that had been off for hours. It stayed "running" and then failed.
- **Principle.** Before every launch: if a fresh metrics sample (< 180 s) says the machine is online, launch.
  Otherwise try a TCP connect to the real SSH host and port with a 3 s timeout. On failure, refuse at once, create
  nothing, and suggest another machine with the same repo or a promise `when: online <machine>`. The project
  folder is checked too, and created at registration.
- **Reference.** `dispatch/core.py` (`reach_check`, `check_dir`, `same_repo`); `dispatch/metrics_probe.py`.
- **Depends on.** C2; a metrics probe is optional.
- **Tier.** B.

### C10. Open-loops registry (durable working memory)

- **Problem.** The conversation is a cache. It gets compacted or cleared, and promises ("I'll relaunch X when Y")
  and pending decisions disappear.
- **Principle.**
  - One JSON file, **written only by the coordinator**. Other components only read it.
  - Items: `{id, project, machine, task_id, question, recommendation, status: open|todo|done|dropped,
    asked_at, last_reminded, label, options[{label, description}], recommended, historique, when, notify, until,
    repeat, urgent}`.
  - `open` = a decision the human must make (shown in "Pending"). `todo` = an action the coordinator promised
    (hidden from the human).
  - Each question holds its *current* wording; earlier steps move to a history field.
  - Special items: `freeze` (C13), `quota_override` (C14), `constraint: true` (a standing prohibition shown first at start-up).
  - Reminders cost no tokens: a timer pushes items left open for ≥ 1 day, at most once a day per item.
  - "When everything is idle, re-read the `todo` items with no `when` once." Not on every wake-up.
- **Reference.** `prompts/producer.md` §6; `docs/architecture.md` (data table); `dispatch/open_loops.py`;
  `dispatch/loops_reminder.py`.
- **Depends on.** Nothing. C11 makes it robust.
- **Tier.** **A. This is the single most portable idea.**
- **Adapt.** Field names and language are free. Keep three things: single writer, explicit statuses, and a separate
  status for "my promise" vs "your decision".

### C10b. Conditional promises and the events watcher (`when`)

- **Problem.** Promises like "when the GPU machine is idle", "when the quota resets" or "tomorrow at 9" need
  someone to watch. Polling costs tokens, and prose conditions are forgotten.
- **Principle.**
  - A `when` field holds atoms combined with `all` / `any` / `not`, plus `for: "5m"` (must hold that long).
  - Atoms: `task <id> ended|done|failed|question|blocked`, `all idle`, `idle <m>`, `quiet <m>` (idle + low CPU and
    GPU, for benchmarks), `online|offline <m>`, `quota '<acct>' 5h|7d < N%`, `reset '<acct>' 5h|7d`, `at …`,
    `hours A-B`, `days …`, `loop <id> closed`, `session start`, `absent <duration>`, plus atoms from modules.
  - A tokenless service evaluates everything every 15 s from files already on disk. Logic is three-valued: stale
    data = unknown, and unknown never fires.
  - When a condition *becomes* true: either paste an `[event]` message into the coordinator's session ("not from
    the human; handle only these ids"), or send a Web Push to the human.
  - Guards: re-read the registry just before sending; group events within 30 s; at most 6 wake-ups per hour;
    never paste while the session is busy, while the human is typing, or when the input box holds a draft.
  - `session start` never wakes anyone. The start-up hook lists such items as "to do now".
- **Reference.** `docs/events.md`; `dispatch/events.py`; `units/maestro-events.service.in`; `tests/test_events.py`.
- **Depends on.** C10; C2 for task atoms; metrics and quota probes for those atoms; a pasteable session (tmux) for wake-ups.
- **Tier.** C for wake-ups. The evaluator alone plus Web Push is tier B.
- **Adapt.** If the user's harness has its own scheduler or event bus, keep the atom language and the guards, and
  replace the transport.

### C11. Start-up hook and registry validator

- **Problem.** After `/clear` or compaction, the coordinator ignored a constraint it had been given. The cause:
  the `SessionStart` hook printed 15 KB, Claude Code showed the model only a 2 KB preview, and the model never
  opened the saved file. Separately, a malformed registry silently disabled reminders and events.
- **Principle.**
  - **`SessionStart` hook** (start, resume, compaction, clear). Output is capped at **~7.6 KB**, most important
    first: active constraints (freezes, prohibitions); after a restart, tasks still running or unread (with
    "relaunch one wait-any"); "to do now" items; armed promises; one line per remaining item; memory status;
    after `/clear`, the handoff note plus the human's last messages **verbatim**. Anything cut ends with "see
    <file>". The full text is always written to `session-context.md`. A test enforces the byte budget.
  - **`PostToolUse` hook** on Edit/Write of the registry: validate the JSON, unique ids and allowed statuses. On
    error, exit 2 with a message, so the model fixes the file immediately.
- **Reference.** `maestro/.claude/hooks/open-loops.sh`, `maestro/.claude/hooks/check-loops.sh`,
  `maestro/.claude/hooks/bash-guard.sh` (`PreToolUse` on Bash: refuses the wake-up script started with `&`);
  `maestro/.claude/settings.json`.
- **Depends on.** C10; C15 for the handoff note.
- **Tier.** A.
- **Adapt.** The byte budget and "most important first" are the key points. A rule that really matters must also
  be enforced by code (see C13), not only by the hook text.

### C12. Hierarchical memory, consolidation, frictions log

- **Problem.** Flat memory grows until it no longer fits, gets contradictory, and duplicates task history.
- **Principle.**
  - **N0** always loaded: role prompt + a `MEMORY.md` index (one line per file, ≤ 100 lines; beyond that, sub-indexes).
  - **N1** on demand, by topic. Each file has `## Current state` (short, rewritten, a contradicting decision
    *replaces* the line, dated), then `## History`. ≤ 150 lines.
  - **N2** archive: `memory/archive/<topic>-<year>.md`, outside the index, found with grep. Closed registry items
    move there monthly.
  - **N3** episodic: task history and documents. Memory points to them (an id or a path) and never copies them.
  - Write at each milestone (decision, preference, durable fact), not at session end.
  - Weekly consolidation: a cheaper sub-agent proposes merges, rewrites, archive moves and contradictions,
    **read-only**. The coordinator applies them and reports in 2–3 lines.
  - One short **project card** per project, written by that project's session from its own docs (≤ 25 lines).
    The coordinator reads it before briefing a lead.
  - **Frictions log** (`frictions.md`): one line per friction as it happens, with the cause marked verified or
    hypothesis. Reviewed at consolidation; fixes go into code or tests rather than more prompt text.
- **Reference.** `prompts/producer.md` §6 and "Keep the conversation light".
- **Depends on.** Nothing.
- **Tier.** A.
- **Adapt.** The level limits are tunable. Keep the rewrite-not-append rule for "Current state". It is what stops
  contradictions.

### C13. Account freeze enforced by code

- **Problem.** The human said "nothing more on account X until the reset". After a context reset, the
  coordinator forgot.
- **Principle.** A registry item `freeze: {account, until: "reset 5h"|"reset 7d"|datetime, since}`. The dispatcher
  checks it before every launch and **refuses**, whatever the coordinator remembers. It is lifted by hand or
  automatically at the reset, computed from the quota windows with a 15 min margin for rounding. The start-up hook
  shows it first.
- **Reference.** `dispatch/open_loops.py` (`freeze_of`, `freezes`); `dispatch/quota_routing.py` (`freeze_check`).
- **Depends on.** C10; the quota probe for `reset …`.
- **Tier.** B.
- **Adapt.** The general pattern is "the human's prohibitions live in a file that code enforces". Reuse it for
  other prohibitions (no pushes, no machine X).

### C14. Quota guard: levels, twins, queue, survival mode

- **Problem.** Several machines share a few subscription accounts. If the coordinator's own account saturates,
  everything stops, including the ability to answer the human.
- **Principle.** (Thresholds, tables and queue details: `docs/quota.md`.)
  - **Probe**: a tiny Haiku call per account every 15 min with `--output-format stream-json --verbose` yields a
    `rate_limit_event` (5 h and 7 d windows); the same event in running tasks' `out.json` is fresher.
  - **Level** per account and window (green < caution < tight < ceiling), from usage compared with the **pace
    target** (share of the window elapsed). No projection: a slope-projection version queued tasks for nothing.
  - **Roles**: the *priority* account (the coordinator's) keeps a reserve; *secondary* accounts run to ~98 %.
  - **Never refuse for quota**: launch (warning, at most 2 concurrent in caution), else reroute to a declared
    **twin** project on another account, else **queue** (id at once, on disk, FIFO per account, cancellable).
  - **Survival mode** on the priority account's 5 h window: from 90 % nothing starts; from 95 % running tasks are
    cut and requeued, resumed after the reset. Only fresh data (< 20 min) triggers it.
  - `quota_override` registry item = the human's pass. Push alerts on tight / ceiling; the coordinator is never
    woken for quota (waking it costs quota).
- **Reference.** `docs/quota.md`; `dispatch/quota_guard.py`, `dispatch/quota_probe.py`; `dispatch/quota_routing.py`
  (`quota_route`, `enqueue`, `start_queued`, survival functions); `dispatch/events.py` (`queue_pass`,
  `quota_alerts`); `prompts/worker/en.md` (`quota_rule`, `reroute_rule`, `survival_resume`); `tests/test_quota.py`.
- **Depends on.** C2, C8 (cut), C10 (freeze/override), C10b's service (queue start, alerts), C24.
- **Tier.** B for levels, twins and the queue; C for survival mode.
- **Adapt.** All thresholds and roles are one user's choices. Ask which account must never saturate. Twins must
  be **declared**: never infer them from "same repo name", because the same repo can be in a different state.

### C15. Session reset with a handoff note (instead of auto-compaction)

- **Problem.** Auto-compaction of a long-lived session is late (~400k), expensive and lossy.
- **Principle.**
  - Reset when it is cheap: context ≥ B + √(40·B·g) and the human silent for 10 min, or ≥ B + 10k and silent for
    50 min (before the 1 h cache expires), or ≥ 200k at the first idle moment. B is the context at session start;
    g is the average growth per call.
  - Never while the human types, dictates, or within a minute of their message. Running dispatch tasks don't block it.
  - Sequence: paste `[session cleanup]` (French form `[nettoyage de session]`) → the coordinator writes `handoff.md` **by open topic** (state, decisions,
    unclear points, running tasks and what to do when each ends) and answers "ready". The harness checks the file
    changed and that the session is calm, then sends `/clear` and `/rename`.
  - A human message during the handoff goes first, and the procedure starts over.
  - After `/clear`: same process, MCP servers, background shells and cron jobs (verified). The start-up hook (C11)
    brings back the note and the human's last 10 messages verbatim.
- **Reference.** `web/app.py` (`SessionReset`, `auto_thresholds`), `web/transcript.py` (`Transcript`); `prompts/producer.md` ("Keep the
  conversation light"); `maestro/.claude/hooks/open-loops.sh`.
- **Depends on.** C11, a pasteable session, transcript reading.
- **Tier.** C. Doing the same thing by hand (write the handoff, `/clear`, rely on the hook) is tier A.

### C16. Serialisation and worktrees

- **Problem.** Parallel agents in the same folder trample each other (files, git index, Unity Library, VCS locks).
  Benchmarks are skewed by other load.
- **Principle.**
  - Parallelise independent work across projects and machines.
  - Never two tasks in the same folder. In a git repo, give the extra task its own worktree
    (`git worktree add ../<proj>-wt-<topic> -b <branch>`) and have it report the path and branch.
  - No worktree for non-git VCS, for game-engine projects with a heavy per-folder cache, or for folders without git: chain tasks there.
  - Measurements and benchmarks: the machine runs alone (C10b's `quiet <machine>`). Heavy GPU jobs: one per machine.
  - **Never `git stash` when other worktrees of the same repo are in use**: the stash stack is shared.
- **Reference.** `prompts/producer.md` §2.
- **Depends on.** Nothing.
- **Tier.** A.

### C17. Writing task prompts

- **Problem.** Workers don't see the coordinator's conversation, and prompts drift from the human's intent.
- **Principle.** First line `# <title>` (≤ 60 chars; the UI uses it as the task name). The prompt is
  self-contained: the goal, the human's request cleaned up but faithful, constraints ("read-only", "on a branch",
  "don't push"), the completion criterion, and what to report. Prefer `follow_up` on the last task of a project
  to keep context. Never put an irreversible action in a prompt unless the human asked for it explicitly. Questions
  relayed to the human are rewritten into 1–2 simple sentences with options and a recommendation.
- **Reference.** `prompts/producer.md` §3–§5.
- **Depends on.** C1 (stance), C3 (markers the prompt relies on).
- **Tier.** A.

### C18. Model and effort rule, cache-switch warning

- **Problem.** Defaulting everything to the largest model at high effort burns quota. Switching models on a
  follow-up throws away the prompt cache.
- **Principle.**
  - Rule (one user's choice, enforced by the dispatcher): Haiku only for simple docs and research, never code;
    Sonnet at medium for well-specified code execution; Opus at medium for the rest. `low` is refused. Above
    medium only with an explicit `allow_high` flag.
  - The same rule is injected for sub-agents, with "only for independent, voluminous parts; one rather than several".
  - The prompt cache is per model. A follow-up within the hour on a large context (> ~50k) that switches model
    gets a warning with the estimated extra cost. On a context ≥ `follow_cost_guard` (150k) that would lose the
    cache (expired or another model), the Producer's follow-up is refused unless `confirm_cost=true`; same for a model
    change within the hour on a context ≥ `follow_cost_switch` (50k) and for any context > `follow_cost_max` (250k); the
    dispatcher's own relaunches are not guarded.
  - Model and effort are validated before any side effect, because the CLI ignores an unknown effort and fails late
    on an unknown model.
- **Reference.** `prompts/worker/en.md` (`model_rule`, `subagent_rule`); `dispatch/core.py` (`check_model`,
  `check_effort`, `rule_effort`, `cache_switch_warning`, `cost_guard`).
- **Tier.** A for the rule text; B for enforcement.
- **Adapt.** Model names and the policy itself change over time and per user. Keep the *mechanism*: validate early,
  enforce in code, and warn on cache-breaking switches.

### C19. Read-only meetings with a project session

- **Problem.** Planning a non-trivial change needs a back-and-forth with a session that knows the repo, without it
  touching anything, and without loading the coordinator's context.
- **Principle.**
  - The human talks directly to a session on the project machine. Each message is one `claude -p --resume` turn.
  - Read-only is **technically enforced**: `--permission-mode dontAsk --permission-prompts none --setting-sources ""
    --strict-mcp-config`, write tools disallowed, read and search allowed, and `--add-dir` for other repos of the
    same machine. `plan` mode is **not** read-only under `-p`.
  - With `--setting-sources ""` the project's `CLAUDE.md` is not loaded, so the meeting brief tells the session to read it.
  - "Conclude" asks for a fixed-structure plan (objectives, context, ordered steps with parallelism and
    completion criteria, files, risks, open points). It is saved as `plan.md`, and only then does the coordinator
    receive `[meeting concluded] … FILE: plan.md`. The coordinator turns it into tasks and asks for approval.
- **Reference.** `prompts/worker/en.md` (`meeting_brief`, `meeting_start`, `meeting_conclude`, `meeting_extra`);
  `dispatch/core.py` (`meeting_open`, `meeting_args`, `meeting_conclude`); `dispatch/server.py` (`open_meeting`).
- **Depends on.** C2 launcher; a UI for the human (C21), or any chat front-end.
- **Tier.** C as shipped. The read-only flag set and the plan template are reusable on their own.

### C20. Hot-reloaded tool logic behind a stable MCP shell

- **Problem.** Restarting the MCP server or the coordinator session to fix a bug interrupts the human's conversation.
- **Principle.** `server.py` only declares tools and forwards each call to a function of the same name in
  `core.py`. `core.py` is recompiled on the next call when its mtime or size changes. It replaces the old module
  only if it loads; otherwise the old version keeps running and every answer carries a warning. A generic
  `extra(name, arguments)` tool can call any core function before a Reconnect exposes a new tool.
- **Reference.** `dispatch/server.py`, `dispatch/core.py`; `docs/tasks.md` ("Life of a task").
- **Depends on.** C2 (all state on disk, so swapping the module loses nothing).
- **Tier.** B.

### C21. The desk (web UI on the same conversation)

- **Problem.** The CLI and the phone app are poor at showing many tasks, questions, files and machine state at once.
- **Principle.**
  - There is no second agent. The desk **reads the coordinator's transcript** (`.jsonl`) and **pastes** messages
    into its tmux session, under a lock shared with the events watcher, and checks the transcript that each
    message arrived.
  - It shows tasks, per-machine cards, quota gauges, pending decisions with option buttons, files (copied from
    workers on demand), meetings, memory, a daily journal, and context size.
  - The answer to a decision becomes a message to the coordinator. A human can also message a worker directly or
    inject into a running task.
- **Reference.** `web/app.py`, `web/static/app.js`, `web/files.py`, `web/journal.py`, `web/auth.py`; `docs/architecture.md`; `SECURITY.md`.
- **Depends on.** C2, C10, a tmux-hosted session.
- **Tier.** C. The UI is large and opinionated: offer it whole or not at all. The **transcript-reading tricks**
  (§5) are reusable for any UI.

### C22. Optional modules: dictation, presence, aside

- **Problem.** Talking to the coordinator from a phone is slow by typing; reminders don't know where the human is;
  a quick question about one excerpt shouldn't grow the main context. And none of this should bloat the core.
- **Principle.** Modules add routes, desk assets and event atoms through `module.json` and a `register(api)`
  entry point, without touching the core.
  - `voice`: local speech-to-text, a `[voice] ` prefix, and a learned corrections table (only multi-word variants,
    never a common word alone).
  - `presence`: where the human writes from (network → place and device), mentioned in messages when it changes,
    plus atoms `director at <place>` / `director on <device>`.
  - `aside`: a throwaway question about a selected excerpt, sent to a small model or a fork of the session.
- **Reference.** `docs/modules.md`; `dispatch/modules.py`, `web/modhost.py`; `modules/{voice,presence,aside}/`.
- **Depends on.** C21 (desk host); C10b for the presence atoms.
- **Tier.** C (they plug into the desk). The *ideas* (place-aware reminders, a correction list for dictation) are portable.

### C23. Free chats (sandboxed throwaway sessions)

- **Problem.** The human wants an ordinary chat (with web search, attachments) without polluting the coordinator's
  context or giving that chat access to machines, projects or secrets.
- **Principle.** A `claude -p` session per chat on the host, with no project and no coordinator. It is isolated
  in a transient systemd user unit (private users, `/home` replaced by a tmpfs with only the chat's folder, a
  separate token file), runs with `acceptEdits` and no shell, and is purged after 30 days unless archived.
- **Reference.** `web/chats.py`.
- **Depends on.** C21 (UI); C14 (it switches to a cheaper model under caution and is refused/cut by the hard limit).
- **Tier.** C. The isolation recipe is reusable for any untrusted side session on Linux.

### C24. Web Push without a third-party service

- **Problem.** The human must learn about a blocked task, a quota alert or a due reminder without keeping a tab
  open, and without waking (and paying for) the coordinator.
- **Principle.** VAPID keys generated on first use. Pushes go to the human only, outside quiet hours (caught up
  afterwards), with a tag to collapse duplicates. They are used for blocked tasks, quota alerts, reminders, hygiene
  anomalies and push-only promises. They never wake the coordinator.
- **Reference.** `dispatch/webpush.py`; `push_subject` setting (`docs/configuration.md`).
- **Depends on.** Senders: C6 (hygiene anomalies), C7, C10/C10b (reminders, push-only promises), C14.
- **Tier.** B (needs an https origin for the browser subscription).

### Not portable as concepts

These are desk-only UX: boxes, pen layer, window layout sync, the deadline clock, the document viewer and the
phone layout. They solve UI problems of this desk, not orchestration problems. Mention them only if the user adopts the desk.

---

## 4. Merge method

### 4.1 Interview the user first (ask, don't assume)

Ask in one or two rounds, briefly:

1. **Orchestrator.** What coordinates their agents today? A Claude Code session, a script, a CI system, another
   framework, or nothing?
2. **Where sessions run.** OS of the coordinator and the workers; local only or remote (SSH, containers, cloud
   sandboxes); how workers are reached.
3. **Accounts and quota.** How many subscriptions or API keys? Which one must never run dry? Do they hit limits today?
4. **Results.** How do results and questions come back today? Who answers, and from which device?
5. **Memory.** Do they already have a `CLAUDE.md` hierarchy, a memory folder, a task tracker, hooks?
6. **Notifications.** Push, chat, email, or nothing?
7. **Risk tolerance.** Permission mode for unattended workers (`auto`, `acceptEdits`, stricter). What must always
   require their approval?
8. **Scope wish.** Are they looking for robustness of unattended runs, multi-machine dispatch, a UI, or cost control?

### 4.2 Map coverage

Fill this table with the user and show it to them. One row per concept from §3 that is relevant.

| Concept | User's current equivalent | Proposal: adopt / adapt / ignore | Why | Tier | Prerequisites |
|---|---|---|---|---|---|
| C10 Open-loops registry | e.g. "TODO list in CLAUDE.md" | adapt | single writer + statuses missing | A | none |
| … | | | | | |

Guidelines:
- **Adopt** when they have nothing equivalent and the tier is already satisfied.
- **Adapt** when they have something partial. Keep their format and add the missing invariant (single writer,
  byte budget, end rule, code enforcement…).
- **Ignore** when their tooling already covers it, or the tier is out of reach. Say so explicitly. Ignoring is a
  valid outcome.
- Never propose a tier-C concept until the tier-B base it needs is in place and working.

### 4.3 Propose an order

A typical order, smallest first:

1. Tier A prompts: worker preamble (C3, C4 foreground rule, C6, C7, C17, C18), serialisation (C16), the coordinator stance (C1).
2. Registry + hooks (C10, C11), then memory levels and the frictions log (C12).
3. If they run `claude -p` unattended: the task folder + end rule (C2), interrupted detection (C4), real
   cancellation if Windows workers (C8), reachability (C9).
4. Injected messages (C5), blocked display (C7), freeze (C13).
5. Quota levels and the queue (C14), then twins if they have several accounts.
6. Events watcher (C10b), then session reset (C15), meetings (C19), desk and modules (C21–C24) only if wanted.

### 4.4 Integrate in small, reversible steps

- **One concept per step.** Before each step state: the files you will touch, how to verify, how to roll back.
- **Never replace a working mechanism without the user's explicit yes.** Prefer adding next to it, behind a switch.
- **Keep a backup** of every file you change in their harness (or work on a branch).
- **Verify on their CLI version.** Re-check each CLI behaviour you rely on (stream-json event shapes, `result`
  fields, hook output limits, permission flags) with a throwaway run before building on it.
- **Test with fakes first.** The MaestroDesk tests use a fake `claude` script and a temporary `DISPATCH_HOME`. Do
  the same so you never touch the user's real tasks, registry or layout while testing.
- **Enforce in code what must not be forgotten.** Prompt text alone does not survive a context reset (C11, C13).
- After each step, write a one-line note in the user's own decision log (or memory): what was adopted, and why.

---

## 5. Generic pitfalls (observed; re-verify on your version)

| Symptom | What is going on / what works |
|---|---|
| Task marked done while the worker waits for its tests | With background tasks, `claude -p` emits a `result` per turn. End = `result` as last useful line, with no open background task (C2, C4). |
| End detection misses the end, or ends too early | The CLI writes `system` / `ui_*` lines **after** `result`. Ignore `"subtype":"ui_…"`, and parse JSON rather than matching text. |
| Resumed session ends instantly with an empty report | Orphaned background tasks from the previous process produce a 0-turn `result` first. Treat `num_turns == 0` as interrupted. |
| Cancelled task keeps editing the repo on Windows | OpenSSH for Windows leaves `cmd.exe /c` and children alive when `ssh` dies. Stop it remotely by marker (C8). |
| Coordinator ignores a constraint after `/clear` | Hook output over ~10k chars is replaced by a 2 KB preview, and the model doesn't open the saved file. Keep it under ~8 KB, most important first, and enforce the rule in code. |
| Switching model on a follow-up costs far more than expected | The prompt cache is per model. Keep the model on large recent contexts (C18). |
| Two sessions swapped each other's changes | `refs/stash` is shared by all worktrees of a repo. Never stash with concurrent worktrees. |
| Workers suddenly fail with "OAuth session expired" | CLI logins last about 30 days and are not extended. Check expiry daily (`refreshTokenExpiresAt` in the credentials file) and re-login by hand, or put a `claude setup-token` token (one year) on the workers: [docs/worker-token.md](docs/worker-token.md). |
| No usage data in `--output-format json` | Use `stream-json --verbose` and read `rate_limit_event`. |
| Session stuck on an invisible permission prompt | No coordinator tool in `ask`. Use `allow` plus confirmation in the conversation. |
| `deny` rule blocks a folder you allowed a file in | A `deny` on `<dir>/*` blocks the folder itself. Target sub-paths by prefix. |

More rows (read-only `-p` sessions, session costs, Remote Control logins, pasting into a busy session, systemd, PowerShell over SSH, Stop hooks, tests), grouped by area: `docs/pitfalls.md`.

---

## 6. Assumptions of the original install: do not copy as-is

| Assumption | Why it matters to you |
|---|---|
| Linux host (systemd, tmux) + **Windows** workers over SSH on a private overlay network | Much of the complexity (C8, encoded PowerShell, BOM, Job Objects) exists only for Windows over OpenSSH. With Linux or container workers, use process groups or units and drop it. |
| One human, one coordinator | No multi-user model: auth, registry and quota are single-tenant. |
| The author runs two subscription accounts: one *priority* (the coordinator's, shared with some workers), one *secondary* | One account works as shipped (§0); twins need two. With API keys or a budget in dollars, redesign the levels. |
| Workers run in `auto` permission mode | Chosen by one user after testing. Ask the user. Stricter modes make tasks stop on prompts more often. |
| The coordinator's prompt, memory and worker prompts are in English; the registry and human-facing text follow the human's language | Language choices are per user (`lang`, `worker_lang`). |
| Desk behind a reverse proxy / tunnel with access control | Never expose the desk without auth and TLS. It can run code on every registered machine (`SECURITY.md`). |
| Game-dev tooling: an editor-dialog probe, a non-git VCS, "no browser on worker PCs" (a password-manager prompt locked the Windows account) | Specific to that environment. Keep only the general lesson: tools that can block on a GUI need a probe and a `WAIT:`/`QUESTION:` path. |
| Coordinator service limited in CPU and memory; workers on the host run in separate user units | Prevents a build from starving or OOM-killing the coordinator. Re-derive limits for your host. |
| Specific numbers: 15 s event loop, 8 s grace, 180 s metrics freshness, 14 / 30-day retention, 85 / 90 / 95 % quota thresholds, reset formula constants, ~7.6 KB hook budget | Starting points that worked for one user. Treat them as defaults to discuss, not constants. The hook budget follows a CLI limit: re-measure it. |
| A daily login check, a 15-min quota probe and a per-minute metrics probe over SSH | Fine for a handful of machines. At scale, use push-based metrics. |

---

## 7. Minimal starter kit (if the user wants "just the good parts")

If the user has little time, propose these five, in order. Each is tier A or B and can be undone in minutes:

1. Worker preamble: report format, `QUESTION:` last line with options, `FILE:` lines, foreground-only, `WAIT:`/`RESUME:`,
   hygiene (`prompts/worker/en.md` as a template).
2. Open-loops registry with single writer and `open`/`todo` split, plus the `PostToolUse` validator (C10, C11).
3. `SessionStart` hook under ~8 KB that puts constraints and "to do now" first (C11).
4. Memory levels N0–N3 with rewrite-in-place "Current state" and a frictions log (C12).
5. If they run `claude -p` unattended: folder-per-task + the end rule + interrupted detection (C2, C4).
