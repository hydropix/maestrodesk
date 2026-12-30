# Reservable memory of the PCs

Parent: [tasks](tasks.md). Related: [configuration](configuration.md#settings) · [architecture](architecture.md). Code:
`dispatch/metrics_probe.py` (`commit_of`, `commit_local`), `dispatch/machine_state.py` (`memory_state`, `memory_check`,
`memory_note`), `web/machines_view.py` (`machines`), slot `memory_low` of `prompts/worker/<lang>.md`. Tests:
`tests/test_memory.py`.

Windows refuses an allocation when the **commit** limit (RAM + page file) is reached, even with a lot of free RAM: an
application may reserve tens of GB without using them. Loading an AI model next to such an application can crash both,
while every RAM gauge looks fine. Free RAM is therefore not used for this check.

## Reading

`maestro-metrics.timer` (every minute) writes `commit: {used, total}` (bytes) per machine in `metrics.json`.

| Machine | Source | Without it |
|---|---|---|
| Windows | `Win32_OperatingSystem`: `TotalVirtualMemorySize`, `FreeVirtualMemory` (the query already made for the RAM) | key absent |
| Host (Linux) | `/proc/meminfo`: `CommitLimit` − `Committed_AS`, only with `vm.overcommit_memory=2`; in the other modes this limit does not bind | key absent |
| Remote `posix` machine | not probed | no reading |

Key absent, machine `offline`, reading older than `METRICS_FRESH` (180 s), unreadable value or setting: **unknown**,
which never blocks and never counts as "0 free".

## At launch

`launch` calls `memory_check` after `reach_check`, on the machine really used: `run_task`, `follow_up`, desk messages,
twins, start from the queue. Meetings (read-only) are not checked.

| Reservable memory | Ordinary task | Task declared `loads_model` |
|---|---|---|
| Enough | starts | starts |
| Under `memory_model_gb` (16 GB) | starts | **refused**, nothing launched; the message gives the amount, the minimum and the PCs with the same repo and enough memory |
| Under `memory_warn_gb` (8 GB) | starts with a warning: `⚠ memory` line in the answer, mark in `tasks`, `memory` in `meta.json`, rule in the worker's prompt (load no model, else `QUESTION:`) | refused |
| Unknown | starts | starts; the answer says that nothing was checked |

Both are settings, `0` = off; a machine's own `memory_warn_gb` / `memory_model_gb` in the registry win (a PC whose
RAM + page file is around 16 GB needs a lower `memory_model_gb`, otherwise it refuses every model).

With `memory_model_gb` under `memory_warn_gb`, a declared task may start in the warning zone: it gets the warning, not
the rule against loading a model.

Defaults are estimates, not measured limits: 8 GB leaves room for a worker, its tools and a build; 16 GB is about the
weights of a 7 to 8 billion parameter model in 16 bits, which pass through reserved memory even when they end up on
the GPU. A larger model needs a higher value.

Opening a Unity editor has its own check on the PC, in the tool that opens it
([tools/unity-ensure](../tools/unity-ensure/README.md#memory-before-opening)); ordinary tasks are not concerned.

## Declaring a task that loads a model

`run_task(..., loads_model=true)`. Nothing is guessed from the prompt.

- `follow_up` inherits the declaration of the previous task; `loads_model=false` lifts it for a follow-up that loads
  nothing, `true` sets it. On a running task the message is injected without a check unless `true` is given: then the memory
  is checked first and the task becomes declared.
- Quota queue: the declaration is kept (`queue.json`) and checked at the start, not at the arrival. Refused then: the
  task is `failed`, the reason is in its `err.log` and the Producer is woken. A twin without enough memory is not offered.
- Before a Reconnect of dispatch: `extra(name="run_task", arguments={..., "loads_model": true})`.

## On the desk

PC card: the tooltip of the Memory cell gives the reservable memory. Under `memory_warn_gb` the cell turns red, shows
that amount instead of the RAM, and the card gets a badge. The desk uses `memory_state`: no second threshold.

## Limits

- A task that loads a model without declaring it gets the warning only.
- A desk message to a finished declared task inherits the declaration and can be refused; the desk cannot lift it, only
  `follow_up(loads_model=false)` can.
- Two declared tasks started within a minute or two both see the memory before either model is loaded.

Not verified: the desk card in a browser; a real refusal on an installation.
