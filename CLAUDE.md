# CLAUDE.md: working on the MaestroDesk engine

MaestroDesk runs one long Claude Code conversation (the Producer) on a Linux host and dispatches work to Claude
Code on worker PCs over SSH (`claude -p`), with a web desk to follow it. This file is for contributors working on
the **engine** with Claude Code. The Producer's own role is `prompts/producer.md`.

## Documentation map (`docs/`, English)

| File | Content |
|---|---|
| [docs/architecture.md](docs/architecture.md) | **Entry point.** Principle, flow, services, data on the host, repository map |
| [docs/install.md](docs/install.md) | Installing the host and the workers, instance folder, `maestro` commands, troubleshooting |
| [docs/worker-token.md](docs/worker-token.md) | One-year token of a worker PC (`CLAUDE_CODE_OAUTH_TOKEN`), declared end `token_until`, daily check and badge, reminder on the phone before the end of any login, installing, checking, going back |
| [docs/configuration.md](docs/configuration.md) | Every setting, its environment variable and default, precedence, instance folder |
| [docs/i18n.md](docs/i18n.md) | Languages: [adding one](docs/i18n.md#adding-a-language) (one file, `tools/i18n_check.py`), fallback, language sheet `lang.*`, titles, protocol markers, server and desk texts |
| [docs/modules.md](docs/modules.md) | Optional modules: manifest, discovery, activation, desk API |
| [docs/run.md](docs/run.md) | Module `run` (off by default): "Run on <machine>" on the Producer's `run:<machine>` blocks, server checks, SSH execution, timeout and stop, journal `run.jsonl`, GUI and interactive commands, risks |
| [modules/power/README.md](modules/power/README.md) | Module `power` (off by default): "Shut down" on the cards of the Windows PCs, never the host; machines, `power_off`, delay held by the server, unforced `shutdown /s /t 0`, states, journal, routes |
| [modules/screen/still.md](modules/screen/still.md) | Module `screen`, last picture kept during a pause: script `still.js` for the page of the tool, `still_install.py` (`--check`, `--remove`), messages, checks, after an update |
| [modules/screen/clip.md](modules/screen/clip.md) | Module `screen`, clipboard both ways (Ctrl+C / X / V, text): setting `screen_clipboard`, `clip.js`, `screen_clip.py`, helper of the PC [tools/desk-clip](tools/desk-clip/README.md), rules, protection, messages |
| [modules/speak/screen.md](modules/speak/screen.md) | Module `speak`, announcements on the screen: outline on the window and the item (or on what leads there), banner, when they end, phone, `speak_said`, `desk.find` |
| [modules/speak/reply.md](modules/speak/reply.md) | Module `speak`, answer out loud: `<!-- say? <id>: … -->`, microphone (`X-Maestro-Reply`, `reply.js`, `desk.listen`), what is understood (`understand.py`), dialogue and sending (`converse.py`, `voice_cards.py`, `talk.js`), only a click (`irreversible`), voice detection, `speak_reply_wait` / `speak_reply_pause` |
| [docs/attachments.md](docs/attachments.md) | Attachments (Ctrl+V of an image, drop, paperclip) per input field with dictation: recipient, how the image arrives (`send`, `/api/talk/say`, copy to the worker's PC `files.push_files` into `.dispatch/outputs/pj-<date>/`, meeting `pj_dirs` → `--add-dir`), `DICT_KINDS[k].pieces`, `fieldPieces`; Producer `run_task` / `follow_up` `attachments` (uploads only, `dispatch/pushfiles.py`) |
| [docs/tasks.md](docs/tasks.md) | Task lifecycle, cancellation, injected messages, blocked tasks, hygiene |
| [docs/guards.md](docs/guards.md) | Guards against texts that try to give orders: pilot tools removed from tasks, secret files (`secret_paths`), delivered files refused, frames `<external-text>` (`guard.py`, `external` of `send`), watch on the Producer's instructions (`producer_watch.py`, `--accept`), what each does not stop |
| [docs/memory.md](docs/memory.md) | Reservable memory (commit) of the PCs: reading in `metrics.json`, warning at launch, refusal of tasks declared `loads_model`, settings `memory_warn_gb` / `memory_model_gb`, unknown = never blocked |
| [docs/subagents.md](docs/subagents.md) | Sub-agents of a task (`--agents`: `collecte`, `execution`, `Explore`; `CLAUDE_CODE_SUBAGENT_MODEL`), delegation signals (reminder after a compaction or `nudge_turns` turns, long-chain advice in `follow_up`, stats in `tasks`) |
| [docs/quota.md](docs/quota.md) | Quota caution rule: levels, twins, queue, hard limit |
| [docs/quota-budget.md](docs/quota-budget.md) | Quota budget calculator: spendable 5 h points per account (both windows, learnt weekly/5 h ratio), task costs, `quota_mode`, adaptive reserve of the Producer (`quota_reserve_mode`), tool `budget`, projection alerts |
| [docs/desk-layout.md](docs/desk-layout.md) | Kinds of window declared once (`WIN_KINDS`), what stays outside the table; desk layout guards: backups `layout.json.bak1`…`5` (one per 10 min at most, before a write), read-only mode `?readonly=1` (no layout send, every non-GET refused in the browser, badge) for tests and measures |
| [docs/desk-header.md](docs/desk-header.md) | Header of the Producer's window: line (state, counters, quota bars), toolbar with names (`.tool`, `short` / `end` of `desk.button`), names or icons (`toolbar.js`), narrow width |
| [docs/desk-tools.md](docs/desk-tools.md) | Producer tools on the desk: `end_meeting` (guard 24 h / 30 min, `force`), `desk_view`, `box_arrange`, `desk_show` / `desk_close` / `desk_status` (queue `desk.json`, claimed then run by the browser), setting `desk_url` |
| [docs/desk-fullscreen.md](docs/desk-fullscreen.md) | Full screen of a window inside the app (`winFull`, `FULL_BTN`), no tab nor separate window for the contents of the desk, windows arriving behind, links that still go out |
| [docs/journal.md](docs/journal.md) | Journal window: band of fourteen days, what the Producer consumes beside the tasks (`web/producer_usage.py`: transcripts and sub-agents' files, one count per response, price table, share, usual share) |
| [docs/desk-scale.md](docs/desk-scale.md) | Desk with many windows: no rereading out of sight (view, folded, tab hidden) and rereading on return, level of detail by zoom (`lod.js`: frame 0.33/0.37, tile 0.19/0.22), mini-map at most 10/s, bench `tests/bench_fenetres.py` |
| [docs/phone.md](docs/phone.md) | Phone: menu as a dashboard (counters, tools), way back to it, finished reports "To read" then archived (12 h, failures kept), "Open documents", rows (`phone-menu.js`, `phone-menu.css`) |
| [docs/machines-card.md](docs/machines-card.md) | Card « Machines » (`pcs`, `pc-list.js`): rows of fixed height, pane(s), order by drag or keyboard, detached PCs `m:<machine>` (put back by a drop), layout key `pcs`, phone list and panel, going back |
| [docs/postits.md](docs/postits.md) | Post-its (« pense-bêtes »): Markdown notes on the desk (`postits.json`, `/api/postits`, ops `new` / `edit` with `mt` + 409 / `del` / `undel`), window `n:<id>`, boxes, phone list, `postit` tool, `desk_show` kind `postit`, upgrading |
| [docs/mindmap.md](docs/mindmap.md) | Mind maps: object (map, nodes, `pending` proposals), `mindmaps.json`, `/api/mindmaps` (summaries, `?id=`), ops `new` / `save` with `mt` + 409 / `del` / `undel` / `propose` / `accept` (`drop`, skip reasons) / `refuse`, limits, error codes, indented list, card `m:<id>`, kind `mindmap`; page model in [docs/mindmap-page.md](docs/mindmap-page.md) |
| [docs/mindmap-desk.md](docs/mindmap-desk.md) | Mind map desk window `mindmap-ui.js` (`MMUI`): card `m:<id>` (`isMach` for PC cards), unfolded map over a veil in `#world`, keyboard table (window capture), edit, autosave 500 ms with `baseMt` + 409, live re-read, `MMUI.flush()` before `accept`, hooks in `app.js` |
| [docs/mindmap-proposals.md](docs/mindmap-proposals.md) | Mind map proposals on the desk: badge, panel `.mmap-props`, preview on the map (dashed adds, struck deletes, old text, ghost link of a move), × per change (`drop`), accept (flush first, one undo step, skipped ops toast), refuse, live arrival |
| [docs/mindmap-page.md](docs/mindmap-page.md) | Mind map page model `mindmap.js` (no DOM): operations and refusals, `layoutTree` with fixed sides, indented list import / export, `applyProposal` and ignored ops, undo / redo |
| [docs/session-cleanup.md](docs/session-cleanup.md) | Session cleanup (`SessionReset`): phases saved before each key, rules for typing in the Producer's terminal, SIGTERM, recovery after a restart |
| [docs/events.md](docs/events.md) | `when` subscriptions and the `maestro-events` service |
| [docs/ci-watch.md](docs/ci-watch.md) | CI watch of `maestro-events` (off by default): wakes the Producer once when a branch stays red on GitHub (`ci_watch`, `ci_watch_minutes`, `ci_watch_red_minutes`), states, unknown = never an alert, limits |
| [docs/registry.md](docs/registry.md) | Daily registry upkeep without tokens (`registry_upkeep.py`: archive of closed items, status `dormant`, `keep`, wake, `--dry-run`, `--week`; long histories moved to the archive, promises without a trigger reported), always-read memory (`memory_watch.py`: snapshots, B from the transcripts, `--families`), "Curve" tab of the Memory window, installing |
| [docs/registry-desk.md](docs/registry-desk.md) | Registry on the desk: fields `chantier`, `kind: "action"` + `steps`, `options[].image`; answered marks (`answered.json`), ticked steps (`todo.json`), `/api/loop/image`; windows "To decide" (two panes, visuals of the task in the description, sandboxed HTML boards `&view=1`) and "To do", gallery of images |
| [docs/answer-queue.md](docs/answer-queue.md) | Answers to decision cards handed to the Producer one per turn (`answer_queue.py`, `answer: true` of `/api/send`, `answer-queue.json`): when one leaves, 30 min limit, restart, session cleanup, automatic messages |
| [docs/decision-card.md](docs/decision-card.md) | Decision card: lines `FILE A:`, `FILE board ABC:`, `FILE before:` / `after:`, `FILE: … \| caption`, kinds, corrections, defects, report sent back once to its lead, card filed from the task (`extra(name="decision")`), data `card` of `/api/state` (`dispatch/decision_card.py`, `web/cards.py`) |
| [docs/decision-view.md](docs/decision-view.md) | Decision card on the desk and on the phone (`decision-view.js`, `BV`): parts, layout by `model`, choose then validate, what a refresh keeps, options written "B then A" |
| [docs/decision-explain.md](docs/decision-explain.md) | "Explain" on a decision card (`decision-explain.js`, `DX`; `web/explain.py`): message to the Producer (`explain` marker, never an answer), registry field `explanations`, requests that wait (`explain.json`), novelty |
| [docs/update-check.md](docs/update-check.md) | Update indicator: `~/.dispatch/engine.json` (installed commit), check of GitHub by `web/update_check.py` (`GET /api/update`, setting `update_check_hours`), « Update (n) » button and window |
| [docs/deploy.md](docs/deploy.md) | `deploy.sh`: groups, refusals, checks, backup, rollback; stop of the services (what SIGTERM waits for, 60 s / 90 s) |
| [docs/contributing-a-feature.md](docs/contributing-a-feature.md) | Taking a feature from an installation into the engine |
| [docs/pitfalls.md](docs/pitfalls.md) | Pitfalls met while building it, each with the method that works |
| [changelog.d/](changelog.d/README.md) | User-visible changes: one new file per change in the same commit, never a line in `CHANGELOG.md` (assembled at a release by `tools/changelog.py`) |
| [SECURITY.md](SECURITY.md), [CONTRIBUTING.md](CONTRIBUTING.md) | Threat model and defaults; environment, tests, style, review |

## Maintenance rules

1. **Read before acting**: `docs/architecture.md`, then the page of the area you touch. Do not rediscover what is
   written, and do not trust a memory of a previous conversation.
2. **Update the docs in the same commit** as the change: any change of behaviour, path, port, service, setting,
   security rule or procedure updates the page that owns it. A commit that changes code without its doc is incomplete.
3. **One fact, one place.** The most specific page carries it; the others link to it. Do not copy between
   `README.md`, this file and `docs/`.
4. **Dense and factual**: tables and lists, exact names (files, variables, ports), no narrative.
5. **True now**: fix or delete what becomes false. Date states that age (versions, "as of YYYY-MM-DD").
6. **Pitfalls**: a failure that cost real time becomes a line in `docs/pitfalls.md` (symptom, then method).
7. **Not verified**: what is shipped without a real test is listed under "Not verified" in its page, and removed
   once tested.
8. **Hierarchy**: a page past about 200 lines, or mixing two subjects, is split into sub-pages with a summary and
   links in the parent. Each page starts with its "Parent: ..." line.
9. **Tests**: every behaviour you change has a test, run through `tests/run.sh` (`rapide` while you work, the
   full suite with Chromium before sending a desk change). Tests use the fakes of `tests/`, never a real PC or account.
10. **Texts**: a user-visible text goes to `i18n/fr.json` and `i18n/en.json` together.
11. **No secrets and no personal data**: never a token, password, key, host name, address or account in code, docs,
    tests or test data; use neutral placeholders. The instance folder and the registry are private and stay out
    of the repository.

## Working rules

- Run the tests from a clone of your branch on Linux or WSL (`tests/run.sh rapide`; details in
  [CONTRIBUTING.md](CONTRIBUTING.md)). Do not run them from a Windows git worktree.
- Deploy according to [docs/deploy.md](docs/deploy.md). A restart of the `maestro` service interrupts the
  Producer's conversation: check that it is idle first.
- Restart the desk with `./deploy.sh web --restart` (sudo is only inside the script, see
  [docs/deploy.md](docs/deploy.md#restarting-the-desk-from-a-worker)); never run `systemctl` or `sudo` by hand.
- Several sessions on `web/` in parallel: deploy only when all have finished.
- Never open a pull request from a branch of this repository. A change lands on the default branch on the maintainer's
  decision, once `quick` is green on the exact commit: [CONTRIBUTING.md](CONTRIBUTING.md#landing-on-main).
- Commands the human must run (logins, one-time codes, `sudo`): name the machine and the account, step by step.
  Claude Code logins are done by the human.
- Network, DNS and reverse-proxy configuration are outside this repository; document only what the engine expects.
