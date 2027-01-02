- `run_task` and `follow_up`: `attachments` also takes a file delivered by a task that ran on the host, to hand it to a
  worker's PC. Only once that task is finished, only a file its report declares with a `FILE:` line, and only from its own
  output folder; links, drafts, secret places and files changed since the request are refused, nothing launched.
  **Upgrading**: deploy `dispatch`, restart `maestro-web` and `maestro-events`, then Reconnect the MCP server (`/mcp` in the
  Producer's session). See [docs/attachments.md](docs/attachments.md#file-delivered-by-a-task-of-the-host).
