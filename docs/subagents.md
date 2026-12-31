# Sub-agents of a task and delegation signals

Parent: [tasks](tasks.md). Related: [configuration](configuration.md) · [events](events.md). Code:
`dispatch/core.py` (`worker_agents`, `worker_env`), its parts `dispatch/slips.py` (`nudge_sweep`, `chain_note`,
`subagent_flag`) and `dispatch/token_usage.py` (`stream_usage`),
`dispatch/events.py` (`nudge_pass`), slots `subagent_rule`, `delegate_reminder`, `subagent_nudge_*` of
`prompts/worker/<lang>.md`.

Why (audit of 2026-12-18, ~1 300 tasks): leads delegated little (16 % of the heaviest tasks started a sub-agent),
long follow-up chains (14 to 33 links, up to 1 425 turns, 7 compactions) started none, and 76 % of the sub-agents ran
on Opus. Anthropic's advice followed: a rule that must always apply goes into configuration, not into the prompt;
a sub-agent for a side task that would flood the context, returning a condensed result; long work restarts from a
fresh session with progress notes rather than chaining forever.

## Sub-agents of a task

Every task (`launch`, follow-ups included) starts `claude -p` with `--agents <JSON>` and
`CLAUDE_CODE_SUBAGENT_MODEL`. Nothing is written into the projects' repositories or the PCs' `~/.claude/`: `--agents`
ranks above the project's `.claude/agents/` and the user's `~/.claude/agents/` and lasts one session.

| Agent | Model | Effort | Tools | Use |
|---|---|---|---|---|
| `collecte` | `haiku` | `medium` | all but `Edit`, `Write`, `NotebookEdit`, `Agent` | reading, searching, logs, commits, web: facts, paths, figures |
| `execution` | `sonnet` | `medium` | the task's | a code batch with a well-defined plan (steps, files, done criterion), reviewed by the lead |
| `Explore` | setting `subagent_model` (empty: the lead's) | `medium` | read only, as `collecte` | replaces the built-in `Explore`, which runs on the lead's model whatever `CLAUDE_CODE_SUBAGENT_MODEL` says |

- Model of a sub-agent, first match: the `model` of the Agent call (the lead may ask for `opus` for a large independent
  piece of work), the agent's definition, `CLAUDE_CODE_SUBAGENT_MODEL` (setting `subagent_model`, default `sonnet`:
  `general-purpose`), the lead's. `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` is not used: it would ignore the call's model.
  Built-in `Plan` keeps the lead's model.
- Texts of the agents: `AGENT_TEXTS` in `core.py`, short English (read by the models only). The JSON crosses SSH and
  `cmd.exe` (no `& | < > ^ % !`, ASCII-escaped) and must fit a `cmd.exe` line of 8 191 characters.
- Quoting of the JSON per machine shell (`remote_command`): `posix` with `shlex`; `cmd` and `kill_tree` with MSVCRT
  escaping (`win_arg`); `powershell` with MSVCRT escaping inside PowerShell quotes (Windows PowerShell 5.1 hands `"`
  unescaped to a native program). The `kill_tree` launcher gzips its PowerShell script behind a short bootstrap
  (`-EncodedCommand` is base64 of UTF-16).
- The instruction (`subagent_rule`, every brief) opens with the use (voluminous collecting or a large independent
  piece of work), then names both agents and the routing: well-defined batches → `execution`; collecting →
  `collecte`, before the lead reads more than 5 large files to understand; judgement stays with the lead; Opus only
  for a large independent piece of work run in parallel. It gives the brief (goal, sources, bounds, return format)
  and a return of at most 2 000 tokens, and asks for a `Subagents:` line listing the calls actually made. A
  follow-up's reminder (`follow_up_brief`) adds one sentence (`delegate_reminder`).
- Meetings are unchanged (read only, no `--agents`).

## Delegation signals

| Signal | Where | When | Effect |
|---|---|---|---|
| Reminder after a compaction | `maestro-events`, pass `nudge_pass` every 60 s | a new `compact_boundary` event in the task's `out.json` | message injected into the running task (`subagent_nudge_compact`): delegate, or write progress notes to a file and propose a fresh start |
| Reminder after turns without a sub-agent | same | `nudge_turns` (default 80) main-session calls since the last sub-agent started (or since the start), then again every `nudge_turns` | message `subagent_nudge_turns`, same advice |
| Long chain | answer of the Producer's `follow_up` (launched or queued) | the chain (links by `parent`) reaches `chain_follow_max` (10) follow-ups or `chain_compact_max` (2) compactions | one sentence advising a fresh `run_task` with a brief; never a refusal |
| Sub-agent stats | `tasks` row | running, blocked or unread task with an out.json (a read finished row is not re-read) | `[subagents: n (haiku 2, sonnet 1), compactions: k]`; models from the sub-agents' own messages |

- A reminder is an injected message (`slip`, by `dispatch`, marked `auto` in `slips.jsonl`), only into an open mailbox
  of a task in the middle of a turn: never between turns (it would open a new one) and never into `after.jsonl`
  (it would relaunch the session). A reminder the task ends without reading is `dropped`, not relaunched. Freeze or
  survival mode: nothing is injected, tried again on the next pass.
- Already sent: `nudges.json` in the task folder (`compact` = compactions already signalled, `turns_at` = turn of the
  last reminder). A compaction wins over the turns (one message) and restarts their count.
- Counts come from `stream_usage` (incremental reading of `out.json`): `turns`, `turns_since_sub`, `compactions`,
  `sub_models`.

Tests: `tests/test_subagents.py`.

Not verified (as of 2026-12-18):
- The `compact_boundary` event in a task's stream-json output (seen in transcripts, not provoked in `claude -p`).
- `--agents` (with `effort`) on worker PCs running an older Claude Code than 2.1.348.
- `--agents` on a real worker PC through SSH (`cmd`, `powershell`, `kill_tree`): the quoting and the gzipped
  launcher were checked locally through `cmd.exe` and Windows PowerShell 5.1 with a stub program; PowerShell 7.3+
  as the SSH shell is not supported by the `powershell` quoting.

Checked with a real `claude -p` 2.1.348 (Windows), fresh session, `--input-format stream-json --session-id` and
`--resume`: `collecte` ran on Haiku, the replaced `Explore` and
  `general-purpose` on Sonnet, `effort` accepted; stream shapes `task_started` (`tool_use_id`, `subagent_type`) and
  sub-agent messages (`parent_tool_use_id`, `message.model`).
