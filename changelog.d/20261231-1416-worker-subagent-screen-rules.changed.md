- Worker instructions: sub-agents are for voluminous collecting or a large independent piece of work; a batch that needs
  judgement stays with the lead, Opus as a sub-agent only for a large independent piece run in parallel; `collecte`
  before reading more than 5 large files. A change to what is seen that was not looked at on a capture is said in the
  first sentence of the report; "not verified" is kept for what could change the user's decision. **Upgrading**: deploy
  `dispatch`, make sure `~/dispatch/core.py` is reloaded (`touch` it, or Reconnect, when it did not change), then
  restart `maestro-web` and `maestro-events`. An instance that overrides `subagent_rule` or `unverified_rule` keeps its
  own text. See [docs/subagents.md](docs/subagents.md).
