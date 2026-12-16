# Module `run` (off by default)

"Run on <machine>" button on the command blocks marked `run:<machine>` in the Producer's messages: the Director
confirms, the desk runs the command over SSH on that PC (60 s at most, no input), shows the output and exit code,
and logs the run. Remote execution from the web page, without Claude Code's permission checks: read
[docs/run.md](../../docs/run.md) (rules, checks, risks) before turning it on with `"modules": [..., "run"]`.
