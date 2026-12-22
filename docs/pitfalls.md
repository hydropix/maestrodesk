# Pitfalls

Parent: [architecture](architecture.md). Each row: symptom, then the method that works. The rows come from
building and running MaestroDesk; they are generic and carry no dates, machines or people.

## Tests

| Symptom | Method |
|---|---|
| The suite reports OK while many tests did not run: without Chromium or without the dispatch venv, `skipUnless` skips them silently | Run the suite through `tests/run.sh`, which refuses to start without them; use `rapide` to skip browser tests on purpose. Read the count of skipped tests |
| A browser test passes alone and fails on a loaded machine: a fixed wait (`wait(..., 5)`) while animations slow down under load, or a server layout kept from the previous test decides where windows open | Wait for the real state (end of the animation) with a wide bound (60 s); start each `setUp` from an empty layout. Reproduce load with several `python3 -c 'while 1: pass'` processes |
| `python -m unittest tests.test_x` fails with `ModuleNotFoundError` for a helper module, while `discover tests` works | A test module that imports another test module inserts the `tests/` folder into `sys.path` first. Check each module by importing `tests.test_x` from the root |
| A test waits for a condition after a page reload and gets true on the **old** page, then fails on the next step | Set a marker (`window.oldPage = 1`) before the action that reloads, and require it to be absent in the wait |
| A browser test waits on a `querySelector` that exists, but never succeeds | `Runtime.evaluate` with `returnByValue` returns a DOM node as `{}`: return a boolean (`!!…`) or a plain value |
| A test sees an unknown key in the layout or registry | Every test server sets its own temporary files (registry, layout, `DISPATCH_HOME`), never the real ones |
| A test of a state on hover fails in headless Chromium: `matchMedia('(hover:none)')` is true even under emulation | Remove the `@media (hover:none)` rule in the page (`sheet.deleteRule`), then send `Input.dispatchMouseEvent mouseMoved`; wait for the transition to end before reading computed style |
| After a `getComputedStyle().opacity` read right after a change, the start value comes back | Wait for the end of the `transition` (at least its duration) before reading the computed style |
| A test with a real mouse click does not reach the element | Use real CDP mouse events (`Input.dispatchMouseEvent`); `el.click()` or `.open = true` do not exercise the drag logic |
| `elementFromPoint` on the floor returns the viewport, not the floor element | The floor is the target outside `[data-obj]` / `.hud` (often the viewport); do not aim at the floor element |
| Browser tests on the real desk change its layout (a headless Chromium at 1600×1000 rewrote `layout.json` just by loading it) | Test on a desk with a fake `HOME`. On a real desk, open it with `?readonly=1` ([desk-layout](desk-layout.md)); to recover, `layout.json.bak1`…`5` |
| Chromium on Linux without Google keys: Web Push subscription is refused or answered 410 | Check the send path with `webpush.send` on a real subscribed device; the headless browser cannot subscribe |
| A Web Push subscription never answers in headless Chrome, sometimes for minutes | Use a visible Chrome placed off screen (`--window-position=-32000,-32000`) with a dedicated profile, and wait at least 200 s for the first subscription; no `confirm()` in the tested path (it blocks CDP) |
| A test needs a command that lasts (`sleep`) and the worker refuses it as a standalone sleep | Give a real small job in several steps |
| A browser test in CDP over pipes fails at start (`--remote-debugging-pipe`) | Pipes must be on fd 3 and 4 of the child: `pass_fds=(3, 4)` plus a `preexec_fn` that `dup2`s them; messages separated by `\0` |
| `rm -rf "$T"` in a test deletes the folder of the running task itself | Never `rm -rf` a path held in a variable from inside a task: use `tempfile.TemporaryDirectory()` in Python, or `mktemp -d /tmp/<name>.XXXX` and check the `/tmp/` prefix before deleting |
| A test of the task wrapper, run from inside a task, never records leftover processes | Remove `UNIT_STOPS_ALL=1` from the test's environment: the task inherits it from its unit |

## Windows workers and SSH

| Symptom | Method |
|---|---|
| `ssh` from the host to a Windows PC: `cmd.exe /c` and its children survive a killed `ssh` session under OpenSSH for Windows | Stop a task on the machine itself (a second connection that marks processes and their descendants), and verify before reporting "stopped" |
| `claude -p` finished, but the task stays "running" for minutes: the result line is not written while `Stop` hooks run | `claude -p` waits for the `Stop` hooks before writing `result` (at most 600 s). Find heavy hooks (CPU, large transcript lines) with `Get-CimInstance Win32_Process` (`ParentProcessId`) |
| A JSON argument (`--agents`) reaches the Windows program without its `"`: plain `"…"` quoting in `cmd.exe`, or Windows PowerShell 5.1 passing it to a native program | MSVCRT escaping (`\"`, backslashes before a quote doubled), also inside PowerShell quotes; keep the text free of `& \| < > ^ % !` |
| `powershell -EncodedCommand` over SSH fails or is cut on a long script: base64 of UTF-16 grows the script 2.7 times and `cmd.exe` stops at 8 191 characters | Gzip the script and send a short bootstrap that inflates it and runs it with `iex`; exit code and inherited stdin survive |
| A Windows script run over SSH with `ConvertFrom-Json` on a big transcript burns CPU minutes | Read only the last lines of big files, and only what the parser needs |
| A `.ps1` written without BOM is read as ANSI by Windows PowerShell 5.1: accented letters become garbage | Save `.ps1` files as UTF-8 **with BOM** |
| A `.ps1` downloaded from the internet is refused (not signed) | `Unblock-File <script>`, then run it again |
| A PowerShell command with several lines does not run over SSH (default shell `cmd`) | `powershell -NoProfile -EncodedCommand <base64 UTF-16LE>` |
| stderr full of CLIXML ("Preparing modules…") after an SSH PowerShell call | `$ProgressPreference='SilentlyContinue'` at the top of the encoded script; read the result on stdout |
| Administrator SSH key does not work from `~\.ssh` | For administrators the key goes in `C:\ProgramData\ssh\administrators_authorized_keys` |
| `icacls … Administrators` fails on a French Windows | Use SIDs: `*S-1-5-32-544` (Administrators), `*S-1-5-18` (SYSTEM) |
| MagicDNS does not resolve on the host | Use the Tailscale IP addresses in the SSH client configuration |
| `git worktree remove` on Windows: "Function not implemented"; the folder stays, orphaned | `node_modules` folders of worktrees are often **junctions** to the main repository's. List them (`Get-ChildItem -Recurse -Attributes ReparsePoint`), delete only the links (`[IO.Directory]::Delete(link, $false)`), then `git worktree remove`. Never `Remove-Item -Recurse` on a folder that contains a junction: it can empty the target |
| A two-window test server on Windows: two processes listen on the same port with no error, and requests reach the wrong one | Before a test, `netstat -ano` (or `Get-NetTCPConnection -State Listen`) and choose a free port (`MAESTRO_WEB_PORT`) |
| A server still answers after a restart on Windows | Stop the old process by PID and check the response header before testing again |
| A Python patch written with `Path.write_text` on Windows turns the file into CRLF, and a `sh` script breaks | Write bytes (`write_bytes(s.encode())`); check `git diff --stat` before deploying |
| A Heredoc in bash turns `\n` or `$$` into something else; `\\x00` is interpreted | Write the script with a file tool and run it; `ast.parse` before any copy |
| A Python file written through a bash heredoc has `b"\n"` turned into a real line break, and no longer parses | Check with `ast.parse` and stop the command chain before copying (`&&` in a single command) |

## Claude Code CLI

| Symptom | Method |
|---|---|
| `claude -p --output-format json` gives no usage and no credential expiry | Usage: `stream-json --verbose`, then `rate_limit_event.unifiedWindows`. Expiry: `refreshTokenExpiresAt` in the credentials file of the PC |
| A `claude -p` task blocks on a tool that asks for a human "yes" (`PublishPlugin`): no one can answer it | Deny the tool to every task (`TASK_DENIED` in `dispatch/core.py`, `--disallowedTools`): the worker gets a clear refusal and reports; the action goes to the Director as a card |
| A finished report is flagged "announces a follow-up": a regex without word boundaries (`I'?ll check` matched "wi**ll check**") and impersonal phrases ("still running", "encore en cours") in the last 300 characters | Match only first-person promises with `\b`, in the last paragraph; test true and false positives on real reports (`tests/test_dispatch_bg.py`) |
| `claude -p` reports "OAuth session expired" | Sign in again with `claude auth login` on that PC (the CLI login is separate from the desktop app) |
| `claude setup-token` or `CLAUDE_CODE_OAUTH_TOKEN` cannot start Remote Control | Use `claude auth login` for Remote Control |
| The Producer seems interrupted after a `/mcp` Reconnect: a menu page was left open and Ctrl+b d detached tmux with it | Leave every menu with Esc until the input area is back, then detach; the desk shows a banner with **Close the menu** ([architecture](architecture.md#menu-left-open)) |
| A new setting read by `core.py` raises `KeyError` in the Producer's tools after a deploy, though the tests pass (found in review, 2026-12-16) | The MCP server recompiled `core.py` on change but kept the `settings` module it imported first (until a Reconnect; again on 2026-12-18 with `subagent_model`). Since 2026-12-19 `core.settings`, `core.prompts`, `core.i18n` are `_Live` handles: `_engine_module` runs the sibling again when its file changes (mtime + size, checked at most once a second), and `prompts` / `i18n` with it. A failing sibling keeps the old one: read a key added in the same deploy with `core._setting(key, default, cfg)`, which keeps the registry value. Test: `tests/test_settings_reload.py` |
| A token from `claude setup-token` gives "Invalid bearer token" (401) | Paste the code shown by the login page **into the terminal** that asks for it, then save the token the command prints afterwards (prefix `sk-ant-oat01-`). Check the file without printing it: prefix, no `#` |
| Workers ask questions for harmless commands | Use `auto` mode rather than `acceptEdits` with a narrow list |
| `--permission-mode plan` used as a read-only session: the model still writes files and commits | `plan` is only an instruction in non-interactive mode. Use `--permission-mode dontAsk --permission-prompts none --setting-sources ""` plus `--disallowedTools Edit,Write,…`. Test refusals with a model forced to try |
| A read-only meeting refuses to read another repository on the same PC (access denied) | `dontAsk` refuses any read outside the project folder: add the other folder with `--add-dir` |
| With `--setting-sources ""` the project's `CLAUDE.md` is not loaded | Have the prompt ask the session to read it |
| A `deny` rule on `<folder>/*` or `<folder>/*/**` blocks the folder itself, even with an `allow` on the file | Target sub-folders by prefix (`files/0*/**`); test with `claude -p --settings <json>` on a throwaway folder before changing a live session. `tests/test_maestro_settings.py` models this block |
| A background-task run returns several `result` lines: the task is marked done while the worker waits for its tests ("I'll continue once the monitor reports") | The end of a task is a `result` line with no background task still running. Workers without background tasks: `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1` |
| The end of a task is detected on "the last line is `result`", but the CLI writes `system` / `ui_*` lines after it | Do not list the lines to ignore (the next unknown one, `commands_changed` on 2026-12-21, froze finished tasks again): only a new turn or a background task cancels an end ([tasks](tasks.md#life-of-a-task)). Check the real end shape in real `out.json` files before writing a rule |
| The `type` key is not the first key of `out.json` and a line-based parser misses it | Parse the JSON, do not match the text of the line |
| A `follow_up` on the same session displays a cost of tens of dollars for a few seconds | `total_cost_usd` in `result` is **cumulative for the session**. Cost of one turn = its value minus the one of the parent session; never sum a chain |
| A task's tokens are wrong for sub-agents or for a follow-up | In `result`, `usage` is the **main session of this run only**, while `modelUsage` (per model, sub-agents included) and `total_cost_usd` are **cumulative for the session**. Sub-agents = `modelUsage` − parent's `modelUsage` − `usage`. The stream never carries the sub-agents' messages (only `task_started` / `task_notification` with a total), and its `assistant` events undercount output (one event per content block, same message id). Measured with `claude -p` 2026-12; see [tasks](tasks.md#usage-gauges) |
| A message sent to a session that is busy stays "queued" and is never shown | Queued messages are absorbed during the turn: there is no `user` line, only an `attachment` `queued_command`. Find the real format by searching the real transcript (`grep`) before writing a detector |
| A long or multi-line message sent to a session is not seen as received | The transcript wraps it in `<pasted_content id="…">`: compare after unwrapping and ignoring blanks, never by raw equality |
| A fork of a session (`--resume … --fork-session`) pays the full context at every question | Use the same `--tools` as the parent (the cache prefix must match) and `--no-session-persistence` so no new transcript appears. Measure `usage.cache_read_input_tokens` |
| A session hook prints a long text: the model sees only the start ("Output too large… saved to …", 2 KB preview) | Keep hook output under about 8 KB and check it with a test; put the important part first and the full text in a file |
| After `/clear`, the session ignores a constraint that was in the hook output | Keep the hook output under about 8 KB (checked by a test), the important part first; the rule that matters is also enforced by code (refused by dispatch) |
| Renaming a session with `/rename` is lost after `/clear` | Send `/rename <title>` again after each `/clear` |
| `/exit` sent by tmux has no effect: the session stays open | With a background shell or scheduled task, the CLI asks "Exit and stop tasks / Stay": send Enter to confirm |
| A session gets stuck on a permission request visible only in tmux | Use `allow` plus a confirmation in the conversation; no tool of the Producer should be in `ask` |
| A `PreToolUse` hook that rewrites `<registry update> && wait-any.sh &` (final `&` removed, `run_in_background` set through `updatedInput`) lets a broken registry through | Tried on 2026-12-22 (claude 2.1.354, throwaway session): the rewrite works, the wake-up comes and the permission rules still apply without `permissionDecision`, but `PostToolUse` fires when the background command is **launched**, before the registry is written, so `check-loops.sh` sees the old valid file and never runs again. `bash-guard.sh` therefore keeps refusing the command |

## Host and systemd

| Symptom | Method |
|---|---|
| A task stays `running` for hours after its PC was switched off, although `ssh` (`ServerAliveInterval=30`) has died | Under `dash`, `wait $p` on a background pipeline (`feed \| ssh &`) waits for the whole pipeline, so the wrapper hangs while `feed` loops. Do not rely on the wrapper to notice a lost machine: `maestro-events` fails such tasks ([tasks](tasks.md#unreachable-machine)) |
| Restarting the Producer's service kills a running worker's `ssh` session | The `ssh` process belongs to the service's cgroup and dies with it. Wait for running tasks to finish before a restart. Putting worker sessions in their own scope (`systemd-run --user --scope`) is a lead that is not tested in this project |
| A service that starts a detached process through a child read with `capture_output=True` hangs until its timeout | The detached process inherits the pipe, which stays open as long as it lives (`start_new_session` changes nothing). Give it `/dev/null` for stdin, stdout and stderr (`core.NO_STDIO`) |
| A dead launcher is seen alive by `os.kill(pid, 0)` | Zombie not reaped by its parent, or number reused after a reboot: read the state and the start time in `/proc/<pid>/stat`, with the boot id (`core._alive`) |
| `systemd-run` of a `sh -c` script: `$p`, `$?`, `"$@"` are empty | systemd expands `${VAR}` / `$VAR` in the command: `--expand-environment=no` (systemd ≥ 254) |
| `claude -p` started from a child of a Claude Code session behaves as if nested | Remove `CLAUDECODE` and `CLAUDE_*` from the environment, or start through `systemd-run --user` (new environment) |
| `sudo systemctl restart …` asks for a password from a service | A sudoers rule must match the full command and unit name (`sudo -n /usr/bin/systemctl restart <unit>.service`); the installer never writes sudoers rules |
| `tmux` says "no server running" under `sudo -u <user>` | `TMUX_TMPDIR=<dir>` and `-L <socket>` must be the same for every caller |
| Stopping the Producer kills the tmux server brutally | Send `/exit` first (what `ExecStop` does), then `kill-server` only after a delay |
| A unit cannot write its state: `ProtectHome=read-only` refuses writes | Add the folder to `ReadWritePaths`, and check it with `systemctl show <unit> -p ReadWritePaths` before deploying. Durable state goes in a writable folder |
| A new state folder under the data folder is not purged or kept as intended | `files/`: only folders named like a task id are purged (`files.TASK_DIR`), so never name a state or document folder like one. A cleaner lists what it may delete, never what it must keep |
| A file written by a task on the host is missing from the desk | The web unit has `PrivateTmp=yes`: write deliverables in the task's own output folder, and check them through the API, not with a shell `ls` |
| A long-running Python service grows to its `MemoryMax` | Check `memory.stat` of the cgroup (`anon` vs `file`) and `smaps` before calling it a leak. Read a file that grows by blocks from the end and only the appended part |
| Dictation service slower than the same code run by hand | `CPUQuota` ≈ 100 % × threads, and idle threads throttled by it: measure the average CPU and set `CPUQuota` ≥ 2 × threads |

## Desk server (Python)

| Symptom | Method |
|---|---|
| The desk looks dead: a `fetch` fails with a `TypeError`, no clear error | An expired Cloudflare Access session answers `302` to the login page without CORS. Send `X-Requested-With: XMLHttpRequest` (Access then answers 401) and `redirect: 'manual'`; reproduce with `curl -D -` without the cookie |
| Requests from the page are refused after the desk is put behind a proxy | The desk checks the `Host` header against its allow-list (`MAESTRO_WEB_HOSTS`), and `X-Maestro: 1` and `Origin` on every POST; the proxy must keep the public host name and the list must include it |
| Two desk servers start on the same port in test runs | See the Windows row above: check the port before starting |
| A state write to the desk fails with 503 | The state folder is not writable for the unit (see `ReadWritePaths`) |
| A request sent before the first `/api/state` moves the view of a test | Do not add a request before the first state; read the data from the state (revision `-1` differs from the server's) |
| A message delivered but the send reports failure (network error or 5xx) | A network failure is not "not sent": check the transcript before returning the text to the user. Report `sent: false` only when nothing was pasted |
| A JSON file bigger than a read limit reads as empty | A JSON file is read whole or not at all; never truncate before parsing |
| A video from a headless Chromium on Linux plays nowhere: `MEDIA_ERR_SRC_NOT_SUPPORTED` | Use WebM VP9 in tests and mock-ups (`ffmpeg -c:v libvpx-vp9`). Check H.264 in the real target browser |
| A WebM made from JPEG frames plays in Chromium but is refused by Chrome or Edge on Windows | Encode VP9 with limited-range BT.709 colours and keyframes every 2 × fps; check the stream with `ffprobe -show_streams` before delivering; read the reason of a refusal in the player's error |
| A video thumbnail with `ffmpeg -ss` on a JPEG produces no file with exit code 0 | Try again without `-ss`; check that the output file exists, not only the exit code |
| A video served with `max-age=3600` and no validator keeps the old version after replacement | Serve with `ETag` and `no-cache` |
| A drawing made on one browser disappears after another browser that was open before it sends its full layout | Share state as operations (add, remove by id) merged by the server, with erase marks; never write the full state from a tab that may be stale |

## Desk page (JavaScript and CSS)

| Symptom | Method |
|---|---|
| A new function in the page script is never called, with no error: another function of the same name lower down wins | `grep -n "function <name>"` before naming a global function |
| A new window key prefix (`m:` of the mind maps) silently matches objects that already use it (PC cards `m:<machine>`): the machines' code closes the cards or reads parts they do not have | `grep -n "startsWith('<prefix>')"` in `app.js` before choosing a prefix; if the server already froze it, tell the two apart by the window type (`isMach`) |
| A test of an operation that reorders an array passes with two items and fails with three: the helper returned the same array it splices, so an index read after the splice points one item further | Read the target before mutating; test moves with at least three siblings |
| A radio button rendered `checked` shows unchecked: the same block is rendered twice in the page (a hidden list and a window) with the same `name`; outside a form one name = one group for the whole document, the last rendered wins | Make radio names unique per container (`name="adp-<scope>-<key>"`) |
| A browser test counts twice the elements of a window: a hidden panel of the other layout (phone list on PC) renders the same blocks | Render a layout's panel only in that layout (and again on the media-query change), or scope selectors to the window (`[data-obj='…']`) |
| A migration done while restoring the layout (old window dropped) never reaches the server | The first snapshot after start is the sync baseline (`layoutStart`): flag the migration so that snapshot is queued instead (`layMigrated`) |
| The page stops at load with `Cannot access 'D' before initialization` | A function that runs during the restore of the layout must not read a `let`/`const` declared lower; read guarded values from the window table, the rest in `queueMicrotask` or at the first refresh |
| A click on a non-button element of a draggable object does nothing: the `pointerdown` starts a drag and `click` never arrives | A clickable element that is not a `button` / `a` / `input` must be listed in the `INTERACTIVE` set of the page script |
| `setPointerCapture` throws with synthetic pointers | Wrap it in `try` / `catch` |
| After a `pointerdown` that captures the pointer, `e.target` is the viewport, not the element under the pointer | Read the element with `document.elementFromPoint(e.clientX, e.clientY)` |
| A `hidden` element stays visible: a more precise `display` rule wins over `[hidden]{display:none}` | Write the display rule with `:not([hidden])`; the test checks the computed display, not the attribute |
| A `hidden` element stays visible for any class that sets `display` | Add `.<class>[hidden]{display:none}` to any class that sets `display`; test with `document.elementFromPoint` |
| A form stops sending after a microphone button is added to one of its fields | The submit handler must target the submit button (`button:not([type=button])`); any button added inside a form is `type="button"` |
| An inline script is refused by the page | The Content Security Policy allows `script-src 'self'` only: put the code in a `.js` file and list it in the static files |
| An icon is shifted by a few pixels: a padding reset loses to a later rule with equal specificity | Raise specificity (`.win-btn.win-min`); check centring by measurement, not by eye |
| The centre of an icon measured from a bounding rectangle is off by a quarter pixel | Measure painted edges at a high device pixel ratio (8) and attend the end of transitions |
| A placeholder in a textarea is cut without an ellipsis although `text-overflow: ellipsis` is set | Use `white-space:nowrap;overflow:hidden` on `::placeholder` and truncate in JS to the usable width (`measureText`, `ResizeObserver`) |
| A scrollbar keeps its arrows: `::-webkit-scrollbar-button{display:none}` has no effect (Chromium ≥ 121) | As soon as `scrollbar-width` or `scrollbar-color` is set, Chromium ignores the `::-webkit-scrollbar*` rules: use the standard properties only where `@supports not selector(::-webkit-scrollbar)` |
| An element of the view that is positioned in CSS pixels stays big on a 150 % display scale | Put everything outside the map under one scale (`zoom: var(--ui-k)` on each child of the viewport outside the map), chosen by structure, not by a list of classes. Position set in JS in window pixels divided by the scale |
| After focusing a field off screen, the coordinates of the map are wrong by hundreds of pixels | Measure in the object's frame (rectangle of the field minus that of the object, divided by the scale); in tests use `focus({preventScroll: true})` |
| A double-click on a window's title bar is handled as a double-click on the floor | Read the element under the pointer after a capturing `pointerdown` (see above) |
| A zoom animation zigzags when zooming and panning together | A single target view is changed by every gesture; the display only catches up with it. Clamp the animation's time step to `≥ 0` (first frame 16 ms); test the trajectory frame by frame, not only the final state |
| A new browser that writes its layout on the first refresh, though nothing moved | A value a new browser computes by itself stays in memory until a real change; test that a new browser with an empty server does not overwrite anything |
| Two open tabs keep reloading each other after every automatic change | Reload only when the user comes back to the tab; a tab left behind keeps its automatic changes and sends nothing (409) |
| A popup opened behind a modal, invisible | Give each overlay an explicit `z-index` and test the click with real mouse events while a modal is open |
| After an item closes and is reopened with the same registry id, its buttons stay greyed out until a reload | Key local state by id, forget it when the item closes (`gone`), and tie it to the content (signature); test "closed, then reopened with the same id" without reloading |
| A phone panel is empty after an action that closes the current window | After such an action, re-render explicitly and test the content shown, not only the stack |
| A window "cannot be moved": pressing its frame (tray, outer rim) does nothing | A frame drawn with `box-shadow` (or outside the element box) takes no pointer: the press falls on the floor. Give the frame a real element (transparent block, `z-index:-1` inside the object) and test `document.elementFromPoint` on it, not only the look |
| The page script's errors are hard to find | Record `window.__errs` before loading the script (`e.lineno`, `e.error.stack`) |
| Windows on the desk flicker at a regular rhythm (every reading of `/api/state`), worst with many or large windows and while something else animates (dictation meter) | A render guard whose signature holds a value that moves on every poll (ages in seconds, `Date.now()`, metrics) rewrites `innerHTML` each time and the whole window is repainted. Compare the generated HTML (minus per-build values such as animation phases) with the last one written, and skip layout reads when nothing was written. A shown time ("12 s", "il y a 3 min", reset in…) is such a value even inside the compared HTML: wrap it in `tm()` (title / aria-label: element marked `data-tm`), compare `tmKey(html)` and patch the times in place with `tmPatch` (PC cards, History, discussions list, 2026-12-15). Measure with `__stab.report()` in the console (rebuilds per desk object and per minute, moves without a gesture, layout reloads; `?stab=1` = counter in the corner) and "Paint flashing" in the browser's rendering tools |
| Windows flicker again and again, mostly when zooming out, though each window was guarded by its own signature | Each fix guarded one window; the mechanism stayed: a real change (a new line, a metric, the Journal's server `now`) still rewrote the whole window with `innerHTML` (every node and image recreated: blank images until decoded on a GPU screen, invisible headless), and a zoom out woke every window back in sight at once. Write periodic renders with `domPatch(el, html)` (`web/static/morph.js`: nodes kept, only what differs written), never `innerHTML` (`tests/test_morph.py` fails otherwise), and spread the rereadings out after the gesture (`wakeRun`) |

## Git

| Symptom | Method |
|---|---|
| `git stash` then `git stash pop` in one worktree takes the stash of another session working on the same repository | The stash list is shared by all worktrees of a repository. Never `git stash` with parallel worktrees: compare with a detached throwaway worktree (`git worktree add --detach <dir> main`) |
| A merge is committed with conflict markers because the output of `git merge` was filtered by `tail` | After a merge: `git diff --name-only --diff-filter=U`, then `git grep -n "^<<<<<<<"` before committing. Do not filter the output of `git merge` |
| A file installed from `main` is reported "not on main" by `deploy.sh`: its version exists only in a merge commit (two branches changed the same file), and `git log --raw` shows no diff for merges | `git log -m --raw` (diff of a merge against each parent); count a merge once |
| Several sessions edit the same web folder and one deploys half-done code | Deploy only when every session has finished; targeted edits, never `checkout` on a shared checkout (`git stash`: line above) |
| Git inside WSL cannot read a Windows worktree (`gitdir: C:/…`) | Clone the branch with **Windows git** (`git clone -c core.autocrlf=false -b <branch> <url-or-path> <dir>`) in a Windows folder purged automatically (then run from `/mnt/c/…`: `rapide` passes, about 105 s, 2026-12-21), and run the tests from the clone. Do not leave clones in `~` |
| Windows shows a WSL notification while a worker works: `git` was run inside WSL on the Windows disk (`/mnt/c/…`: clone, status, a test that lists files), 16 of 16 cases checked on 2026-12-21 | Never run `git` in WSL on `/mnt/c`: clone, commit and compare with Windows git, run only the tests in WSL. The tests list files without git (`tracked()` of `tests/test_deploy.py`) and stub it (`tests/test_install.py`) |
| A script loses its executable bit when copied through Windows: tests that run it fail | Set the bit in git (`git update-index --chmod=+x <file>`) and check it in the clone that runs the tests |

## Quota and accounts

| Symptom | Method |
|---|---|
| An account is judged "tight" from a short slope, and tasks are queued although usage is well under the pace | Judge the quota on the real usage compared to the share of the window already elapsed (the gauge point), not on a short slope; use thresholds per account role |
| A "healthy" check says a PC is on while it is off | A daily connection check is not live reachability. Use the live metrics (`offline`, age under about 3 minutes), and let the dispatch tool test reachability itself before it starts a task |
| A task accepted on a PC that is off stays "running" for minutes, then times out | Check reachability in the code before any launch (fresh metrics, or TCP port 22 with a short timeout) and refuse if SSH cannot connect |
| A project registered on a folder that does not exist fails at once with a bare "path not found" | Create the folder at registration; refuse runs with a clear message "project folder not found" |
| The suite is green on a development PC and two thirds red on the host that runs MaestroDesk ("app.py does not answer": the installed instance turns on Cloudflare Access, 401), with test servers left running | Never let a test read the HOME of the machine: `tests/run.sh` gives the suite a temporary `HOME`, removes inherited `MAESTRO_*` / `DISPATCH_*`, sets `DISPATCH_CODE` and `MAESTRO_JOURNALD=off`, and stops each module's processes; prove it with a fake installation (instance in cloudflare-access, `~/dispatch`, `~/.dispatch`) |
| A Plastic merge check-in with `cm checkin --all` carries phantom changes (files rewritten by Unity, touched dates) and local deletions | List the pending changes, drop the files identical to the loaded changeset (`cm cat`), check in by path: `tools/plastic-checkin/plastic-checkin.ps1` |
| A worker is told it "may not" restart `maestro-web` | The right to restart is inside `deploy.sh` (`sudo -n` on one exact command): `./deploy.sh web --restart`, not `systemctl` ([deploy](deploy.md#restarting-the-desk-from-a-worker)) |
| The desk is deployed alone and its « Update » window fails: the new `web/app.py` reads a setting the installed `dispatch/settings.py` does not know yet | Deploy `web` with the `dispatch` of the same commit; `deploy.sh` refuses `web` alone when they differ ([deploy](deploy.md#refusals)) |
| A duplicate id reaches `open-loops.json` although `check-loops.sh` refuses duplicates, and `registry_upkeep.py --week` stops | The hook ran only after Edit/Write: a Producer write in Bash/python (`json.dump`) was never checked. The hook now also runs after a Bash command naming `open-loops.json` (merge the `PostToolUse` `Bash` entry into the installed `settings.json` by hand), and the upkeep merges an exact copy ([registry](registry.md#registry-upkeep-registry_upkeeppy)) |
| A tool of dispatch calls the desk on `127.0.0.1` and gets "connection refused" | The desk listens on `MAESTRO_WEB_BIND` only (a tailnet address, say). Set `desk_url` (`MAESTRO_DESK_URL`) in the instance; never hard-code an address in the engine. |
| A paragraph added to `prompts/producer.md` (new tool, new status) never reaches the Producer of an installation | The instance's `producer.md` replaces every engine section with the same `## ` heading: port the paragraph into that section too, and check the rendered prompt: `MAESTRO_INSTANCE=<instance> python3 dispatch/prompts.py producer \| grep <tool name>` |
| A Chromium test fails under load (6 modules in parallel) and passes alone: fixed `time.sleep` too short | Wait for a state: `b.wait(expr, timeout)` / `b.settle()`; `tests/run.sh` reruns the failed module once, alone, and flags it `FLAKY` |
| Every Chromium test of a module fails at once with « Chromium fermé » when `TMPDIR` points to a task's outputs folder, green with the default `TMPDIR` | Chromium dies at start, "Socket path too long": `<TMPDIR>/org.chromium.Chromium.XXXXXX/SingletonSocket` exceeds the 107 bytes of a Unix socket path. Read Chromium's stderr (the tests send it to `/dev/null`); `tests_scratch` (`tests/isolation.sh`) falls back to `/tmp` past 32 characters |
| A module test fails after ~10 s with `app.py ne répond pas` | The test desk was started with the real config (`web_auth`) and answers 401: the test was run without isolation. Run it through `tests/isolated.sh` (the helper `tests/wait_desk.py` now fails at once with « isolation absente : lance via tests/isolated.sh ») |
| The desk background glitches (shimmers) while panning at the far zoom levels | A repeated background pattern (`.floor`: dots 40 px apart, 3.2 px) scaled under the pixel aliases differently at each sub-pixel offset. Hide it below a zoom (`#world.lod-2 .floor`), do not scale a fine pattern down to a few pixels |
| Holes and flicker on a real screen when many windows are in view, mostly after a zoom out; nothing in screenshots | Permanent `will-change: transform` on a zoomable plane: it stays drawn at the largest scale and exceeds the graphics memory budget. Keep it only during the gesture ([desk-scale](desk-scale.md#drawing-load)). Screenshots wait for the full drawing: read `missing tiles` in a trace with an emulated GPU (`tests/bench_dessin.py`) |
| Small stray texts appear at the far left of the desk plane when zoomed far out | An element "hidden" by a large negative offset (`left:-9999px`) inside the zoomable plane: the offset is scaled with the zoom. Hide in place (`.sr`: 1 px, `overflow:hidden`, `clip-path:inset(50%)`); `tests/test_sr_masque.py` refuses offsets of 1000 px or more in `app.css` |
| A desk error (meeting refused, project not added) is "shown" but the user never sees it; the browser test is green | `#toast` was a child of `#vp`, which is `position:fixed`, hence its own stacking context: any z-index inside it stays under the forms appended to `body` (`.dict-back` z 40, blurred scrim). Keep the toast and the banners out of `#vp` (`index.html`), z-index above every overlay, repeat a form's error inside the form (`role=alert`); test that `document.elementFromPoint` at the toast's centre is the toast, not only `!hidden` (`tests/test_projet_obsolete.py`, `DeskStatic`) |
