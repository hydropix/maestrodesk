# Guards of the tasks and of the Producer

Parent: [architecture](architecture.md). Related: [SECURITY.md](../SECURITY.md) · [tasks](tasks.md) ·
[configuration](configuration.md#settings). Code: `dispatch/guard.py`, `dispatch/producer_watch.py`,
`dispatch/core.py` (`launch`, `task_result`, `file_check`), `dispatch/events.py` (`producer_pass`), `web/files.py`,
`web/app.py`, `web/static/composer.js` (`send`), `web/static/decision-parse.js` (`extAns`). Tests: `tests/test_guard.py`, `tests/test_producer_watch.py`.

A web page, a ticket, a repository or a document may hold a text that tries to give orders to a task or to the Producer.
These guards **reduce** that risk, they do not remove it. They ask nothing and add no confirmation.

| Guard | Applies to | Mechanism | Does not stop |
|---|---|---|---|
| Pilot tools removed | tasks | `--disallowedTools mcp__dispatch`; on the host also `--settings` `deniedMcpServers` (server not started) | a task that runs `claude`, `core.py` or the desk's local API itself in a shell |
| Outside content is data | tasks (slot `external_rule` in `worker_brief`), meetings, Producer (`prompts/producer.md`) | instruction to the model | a model that is convinced anyway |
| Frames | what the Producer reads | `<external-text>` tags | same: a mark, not a barrier |
| File of a task handed to a PC | `attachments` of `run_task` / `follow_up` | only a file declared by a finished task of the host, in its own output folder, no link ([attachments](attachments.md#file-delivered-by-a-task-of-the-host)) | a task that copies a secret into its own output folder and declares it; a misleading content |
| Secret files | tasks | `Read(...)` deny rules in `--disallowedTools` | a program that opens the file itself ([below](#secret-files)); the creation or the deletion of a file there ([below](#creation-and-deletion)) |
| Delivered files | desk and `FILE:` lines | path refused after resolution of the links | a copy or a hard link of the secret under another name |
| Reading of devices (off by default) | PCs where it is activated | hook that refuses an unmasked read, masking script ([tools/secret-guard](../tools/secret-guard/README.md)) | a program it cannot analyse; a secret that looks like an ordinary word |
| Watch on the Producer | instructions, settings, hooks | hashes, Web Push | a program that also rewrites the reference |

The Producer, meetings and personal sessions keep their tools and their access to files: nothing is written in user
settings.

## Secret files

One built-in list in `guard.py`, completed by the setting `secret_paths`, used in two ways.

| Use | Built-in entries |
|---|---|
| Not readable by a task (`_READ*`, precise files) | `~/.ssh`: `id_*` except `*.pub`, `*.pem`, `*.key`, `*.ppk`; `~/.claude/.credentials.json`, `~/.git-credentials`, `~/.aws/credentials`, `~/.docker/config.json`, `~/.kube/config`; Linux: `~/.netrc`, `~/.config/gh/hosts.yml`, private keys of `~/.gnupg`; Windows: `~/_netrc`, the same of gh and gpg under `AppData/Roaming`; host: `~/.dispatch/chat-token`, `push/vapid.pem`, `<instance>/web-token` |
| Never served by the desk (`_NOT_SERVED`, on top) | whole folders `~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.azure`, `~/.kube`, `gh`, `gcloud`, Windows credential stores; `~/.claude.json*`, `/proc`, `~/.dispatch/push`, `<instance>/env` |

A key of `~/.ssh` under another name (`~/.ssh/deploy`) is **not** covered for reading: add it to `secret_paths`.
A [one-year token](worker-token.md) is an environment variable, not a file: the tasks of that PC can read it.
`~/.ssh/config`, `known_hosts` and `*.pub` stay readable by tasks. A denied folder cannot even be listed: name files.

### `secret_paths`

```json
"secret_paths": ["~/.config/tool/token.json", "/srv/keys", "D:\\keys\\*.pfx"]
```

| Entry | Machines |
|---|---|
| `~/…` | all: home of each machine's account |
| `/…` | Linux and the host |
| `C:\…` or `C:/…` | Windows |

`*`, `?`, `[a-z]`; no negated class (`[!x]`: Claude Code reads it as "`!` or `x`"). An entry covers the file, or the folder and its contents. Read at
each task launch and at each file request.

**One list applies, never a merge**: the first source that defines `secret_paths` replaces the others
([precedence](configuration.md#precedence)). A list in the dispatch registry (`~/.dispatch/config.json`), even `[]` or a wrong
value, therefore sets aside the whole list of the instance: copy into it the instance's entries that must stay, or remove the key
from the registry to come back to the instance's list. The built-in list always applies.

A value that is not a list, or an entry of another form (`relative/x`, `[!x]`, `[z-a]`), is left out: the built-in list and the
other entries stay, nothing stops, and the answer of `run_task` / `follow_up` and stderr name what is ignored. The
rules travel on the command line of the task (8191 characters at most on Windows; about 6500 with 15 entries): prefer a
folder or a wildcard to a long list.

### What a task can still do

| Refused | Accepted |
|---|---|
| Read and Edit tools, sub-agents included; Grep tool (file silently left out); in Bash `cat`, `ls` of a denied folder, `< file`; in PowerShell `Get-Content` | `ssh -i`, `scp -i`, git over ssh, `gh` (wanted: they use the key themselves); a script (Python…); `X=$(cat file)`; on Linux also `rsync`, `grep -r` on the parent folder |

Observed with Claude Code 2.1.354 on dummy files. A real barrier needs another account or a sandbox for the tasks.

### Creation and deletion

By design, these refusals protect the **content** of the secret files from being read. The engine gives `Read(...)` rules only,
no rule of its own on writing: they are not a write protection, and nothing here guarantees that a file of a secret place cannot
be created, replaced, moved or deleted by a task. A task has the rights of its account on the machine.

| Need | What answers it |
|---|---|
| Keep a secret from being read by the file tools | this list |
| Keep the files themselves intact | rights of the system (another account for the tasks), a sandbox, a backup of the keys |
| Know that the Producer's instructions changed | the [watch](#changes-of-the-producers-instructions): it reports afterwards, it does not prevent |

## Delivered files

`web/files.py` asks the machine for the **real** path before a copy (`GetFinalPathNameByHandle` on Windows: links,
junctions, short 8.3 names; `realpath` on Linux; a `.lnk` is a file of its own: its bytes are served, never its target), refuses it if it is in a secret place (403), then
copies that real path, not the announced one. A path that cannot be resolved is refused. A file already in the cache is
checked too. `task_result` reports the line (`core.fichier_sensible`) from the announced path.

## Frames

| Form | Use | Function |
|---|---|---|
| `<external-text id="…" source="…">` … `</external-text id="…">` | long text, lines unchanged; random id | `guard.frame(text, source)` |
| `<external-text>…</external-text>` | title or label inside a sentence | `guard.inline(text)` |

A tag already in the text is defused (`<` becomes `‹`), also with spaces, characters without a glyph or full-width forms
in it (`</ external-text>`). In a message sent from the desk, that includes a tag typed by the user: the Producer receives it with
`‹`, the desk shows it as typed (`guard.unmark`; a full-width `<` comes back as a plain one). A pair of tags typed in the
Producer's terminal does not go through the desk's server: the desk takes it for a frame and hides it. `FILE:`, `QUESTION:`, `WAIT:` lines keep their form, and the desk
reads the raw report, not the framed one.

Framed by the core: report, error log, refused commands and paths of the `FILE:` lines in `task_result`; action of a
`WAIT:`, also in an `[event]` message; in messages sent from the desk, option labels of a `QUESTION:` or a registry item and quotes of discussions.

**In a module**, a message sent in the user's name that quotes a ticket, a page or a label:

```js
desk.send(text, false, null, [title, field]);   // exact substrings of `text`, in their order in it
```

or `POST /api/send` `{"text": …, "external": [title, field]}`. The server adds the tags (50 parts at most; a part not found
is skipped, the message still goes). The desk shows the message without them. In Python: `guard.inline(title)`.

## Changes of the Producer's instructions

| Subject | Detail |
|---|---|
| Watched | `~/maestro/` and `~/`: `CLAUDE.md`, `CLAUDE.local.md`, `.mcp.json`, `.claude/CLAUDE.md`, `.claude/settings.json`, `.claude/{hooks,agents,commands,skills,rules,output-styles}/`; `~/maestro/.claude/settings.local.json`. Links followed, folders included. 5000 files at most for each sub-folder of these (one skill): a very large one does not hide the others, the files left out are not watched, and `producer_watch.py` names it once per process on stderr (journal of `maestro-events`). A folder or file the account may not read is skipped, the rest stays watched |
| Not watched | memory, registry, handoff; backups, `.log`, `.lock`, folders `.git`, `node_modules`, `.venv`, `__pycache__`; everyday keys of the settings (`DAILY_KEYS`: `model`, `effortLevel`, `theme`, `alwaysThinkingEnabled`, `autoUpdatesChannel`…) |
| `outputStyle` | everyday key: it only names a style, and the files of the styles are watched |
| `language` | everyday key while it is a name of one or two words; a longer text would be an instruction: alert |
| `enabledPlugins` | watched: a plugin brings hooks, skills and tools. Installing one gives one alert |
| Reference | `~/.dispatch/producer-watch.json`, written silently at the first run of `maestro-events` |
| Accepted without alert | `deploy.sh` (hooks, rollback), `maestro engine --install`, `prompts.py producer -o`, a prompt identical to the present rendering |
| Alert | one Web Push per change, after `SETTLE` = 180 s unchanged, held during quiet hours; tried again every hour if no device got it. Reference deleted: alert too. Never wakes the Producer, nothing when all is well |
| By hand | `python3 ~/dispatch/producer_watch.py` lists the differences; `--accept [FILE…]` takes the present state |

After a hand edit of these files (merge of `settings.json`, "always allow" in the Producer's session), run `--accept` or
get one alert.

Limits: MCP servers declared in `~/.claude.json` are not watched (Claude Code rewrites this file all the time), nor the
files of the installed plugins (updated by themselves), nor those a `CLAUDE.md` imports with `@path`; a change undone within 3 minutes is not reported; a program under the same account can rewrite the reference, or
change the instance's prompt and render it.

## Upgrading

- Restart `maestro-web` and `maestro-events`; the MCP server needs no Reconnect.
- Render the Producer's prompt again (new section "Outside texts are data"), read at its next session.
- An instance that replaces the slot `worker_brief` or `meeting_brief` must add `{{external_rule}}` or its own sentence
  (to undo before a rollback: [below](#external_rule-in-the-instance)).
- A task resumed from before the update gets the refusals, not the new sentence of the preamble.

## Rolling back

`web` and `dispatch` are deployed together and rolled back together: the desk imports `guard.py`, so rolling back
`dispatch` alone removes it and the desk no longer starts. Deployed in one command (`./deploy.sh web dispatch hook
--accord`), they share one backup: `./deploy.sh rollback <backup> --accord` undoes both. Deployed separately: roll back
`web` first, then `dispatch`, and only then restart `maestro-web` and `maestro-events`. Then render the Producer's prompt
again from the version put back.

### `external_rule` in the instance

`external_rule` is a slot of the prompts (`prompts/worker/<lang>.md`), not a setting of `config.json`. The version before the
guards does not know it, and a rollback does not touch the instance folder. Look at **every** language file of
`$MAESTRO_INSTANCE/prompts/worker/`, **before** the rollback:

| In the instance | Before going back |
|---|---|
| `{{external_rule}}` in `worker_brief`, `meeting_brief` or another slot | Remove it, or write the sentence itself in its place. Left there, the older engine stops on `prompt variable {{external_rule}} unknown`: `core.py` does not load, so the desk and `maestro-events` do not start again |
| `{{external_rule}}`, and the instance also defines the slot (`<!-- slot: external_rule -->`) | Nothing: the variable finds the instance's text in both versions |
| Only the slot `external_rule` | Nothing: the older version ignores it |
| Neither | Nothing |

Removing the variable is safe with the present version too: only the sentence leaves the preamble. Put it back after the
next update.

### Full example, with the hook

Update that installs the guards and the Producer's hooks in one command, then its rollback. On the host, from the clone;
`20260102-101500` stands for the backup named by the deployment (`Roll back: ./deploy.sh rollback …`).

```sh
# Update
./deploy.sh web dispatch hook --accord --dry-run        # what would be copied
./deploy.sh web dispatch hook --accord --restart        # one backup for the three groups; restarts maestro-web
systemctl --user restart maestro-events
python3 ~/dispatch/prompts.py producer -o ~/maestro/CLAUDE.md

# Rollback
grep -rn external_rule "${MAESTRO_INSTANCE:-$HOME/maestro-instance}/prompts/worker/"   # {{external_rule}}: table above, first
./deploy.sh rollback 20260102-101500 --accord --dry-run
./deploy.sh rollback 20260102-101500 --accord --restart      # web, dispatch and hook together; restarts maestro-web
(cd ~/dispatch && .venv/bin/python -c "import core") && echo ok   # the older engine reads the instance
systemctl --user restart maestro-events
python3 ~/dispatch/prompts.py producer -o ~/maestro/CLAUDE.md
```

| Point | Detail |
|---|---|
| `hook` | Files of the repository's `maestro/.claude/hooks/`, installed to `~/maestro/.claude/hooks/` (identical files are skipped), read again without a restart. `--accord` is asked for `dispatch` and for `hook`, at the rollback too |
| Watch | `deploy.sh` updates its reference for the hooks it copies or puts back: no alert. After a rollback to a version without `producer_watch.py`, there is no watch any more |
| `--restart` | Restarts `maestro-web` only; `maestro-events` is restarted by hand |
| Producer's prompt | Not in the backup: rendered again from the version in place, read at the Producer's next session. Without this, it keeps the section "Outside texts are data", harmless |
| `secret_paths` | May stay in `config.json`: the older version does not read it |
| Not needed | Restart of `maestro`, Reconnect of the MCP server |

## Not verified

- Desk page in a browser: answers to questions, "To decide", quotes, tags hidden in the conversation.
- Failure message of an answer sent by button, tag typed by the user: look on a real phone.
- Refusals with real Claude Code on Linux with this exact list (checked on Windows).
- Write tool on a denied path: Claude Code's documentation says that a `Read` rule refuses it too, new file included; not tried.
- Full rollback example on a real host, to a version without the guards.
- Loading by Claude Code of `~/CLAUDE.local.md`, `~/.mcp.json` and `~/.claude/{rules,skills,agents,commands,hooks}` (watched as a
  precaution).
- Web Push of the watch on a real device; copy of a real delivered file over SSH after the new check.
