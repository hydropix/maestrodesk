# secret-guard

Parent: [docs/guards.md](../../docs/guards.md)

Reads a NAS, a gateway, a container or a `.env` without displaying its secrets, and refuses the commands that would display
them. Python 3.8+, standard library, Windows and Linux. Optional: **nothing in the engine uses it, and the guard refuses nothing
until an installation activates it**. The rules of a site (addresses, names, sections) live in its own `config.json`, never here.

| File | Role |
|---|---|
| `secret_mask.py` | Masking of a text (JSON, `.env`, YAML, XML, logs): pure functions |
| `mask.py` | Command line: runs a command or reads a file, displays the masked output |
| `command_guard.py` | Claude Code `PreToolUse` hook: refuses to read a listed device without the masker |
| `config.example.json` | Both sections of `config.json`, guard off |

## Masking

```bash
python mask.py cmd -- ssh nas.example 'cat /etc/app.conf'      # stdout and stderr masked, exit code kept
python mask.py file -o masked.json export.json                 # local file; -o writes instead of displaying
curl -s https://nas.example/api 2>&1 | python mask.py          # filter
```

Exit codes: those of the command; 2 bad usage or unusable config (nothing displayed); 70 internal error (nothing displayed).
Never send a masked output back to a device: `***MASKED***` would become the value.

A value is hidden by the **name** of its field (`*token*`, `*passw*`, `*secret*`, `*key`, nested, `name`/`value` pair, YAML
block, option `--token x`), then everywhere else in the same text; or by its **shape**: known tokens, private keys, password
hashes, `user:pass@` of a URL, long random strings, generated passwords with punctuation (the last ones only as a whole value).

Section `mask` of the config (`config.json` next to the script, or the file named by `SECRET_GUARD_CONFIG`; without a file, the
built-in rules):

| Key | Content |
|---|---|
| `extra_names` | One regular expression: further sensitive field names, e.g. `"^x_"` for an API that marks its secret fields so |
| `record_fields` | Fields proving that an object is a settings section, whose field `key` is its name and not a key |
| `section_names` | Exact names of sections, readable under a field named `key` |

**Names of sections.** Some APIs put the name of a settings section in a field `key` (`"key": "mgmt"`). In whole JSON they stay
readable without configuration. In a fragment (JSON cut by `head`, one line kept by `grep`, `key: mgmt`), nothing tells a
section from a password made of a word: hidden, unless listed in `section_names`. Mask first, then filter: `… | python
mask.py | grep '"key"'`.

**Secrets under a harmless name** (`"note": "…"`), share of random values still **displayed**, 300 draws each:

| Shape | 8 to 14 characters | 16 | 20 | 24 | 32 and more |
|---|---|---|---|---|---|
| Upper, lower, digits | 100 % | 12 % | 8 % | 0 % | 0 % |
| The same with punctuation | 100 % | 5 % | | 1 % | 0 % |
| Lower and digits | 100 % | 100 % | 100 % | 17 % | 0 % |
| Hexadecimal | 100 % | 100 % | | 100 % | 0 % |
| UUID | | | | | 100 % |

Not covered either: words, a column of a table named only by its header, encoded or compressed data, pictures. A field of this kind
goes into `extra_names`. The price of the generated-password rule: some lines of source code (`t = Path(x.tmp.name)`) are hidden.

## Guard

Refused: a network client (`curl`, `ssh`, `scp`, `irm`, Python…) really run against a listed device whose answer would be displayed
or written unmasked, also through a variable, a function, a loop, `bash -c`, an ssh hop or a local script. Accepted: output passed
to `mask.py`, thrown away, counted, kept in a variable that is not displayed, or written to a folder of `raw_dirs`. A device
only quoted (commit message, search, documentation) is ignored.

Section `guard`:

| Key | Content |
|---|---|
| `enabled` | `true` = active. Anything else, no `guard` section, no file or an empty `devices`: nothing is refused |
| `devices` | Regular expressions (case ignored): addresses, host names, **and names of the variables** that hold them |
| `names` | The same as plain identifiers inside Python code (default: `devices`) |
| `reader_scripts` | File names of scripts that read a device and print the raw answer |
| `trusted_scripts` | File names never analysed |
| `raw_dirs` | Folder names where a raw dump is allowed (backups for a rollback, kept out of git) |
| `masker`, `run_mode` | `mask.py`, `cmd` |
| `messages` | Texts of the refusals (`shown`, `draft`, `stderr`) and `help`, the command to use instead |

An unreadable file, or an active one with a wrong regular expression (or one that matches everything), refuses **every** call the hook
sees and says why, except reading that file itself with the Read tool: correct it with Read then Edit.

A config whose keys are at the top level (`devices` outside `guard`) leaves the guard **off** without a word: move them under
`guard`, add `"enabled": true`, then run the check of step 4.

A guard against mistakes, not a barrier: it does not see a compiled program, a Node / Perl / Ruby script file, an ssh alias missing
from `devices`, a host computed at run time or read from a file, an MCP server, nor the later display of a raw dump. Without Python
on the PC, Claude Code lets the call through.

### Activating it on a PC (the human)

1. Copy this folder to `%USERPROFILE%\Tools\secret-guard\` (Linux: `~/tools/secret-guard/`).
2. Write `config.json` there from `config.example.json`; keep its reference in the private instance folder.
   `"enabled": true` last.
3. In the `settings.json` of Claude Code (of the project, or of the account), in `hooks`:

```json
"PreToolUse": [
  {
    "matcher": "Bash|PowerShell|Monitor|Read|Grep|WebFetch",
    "hooks": [{ "type": "command", "timeout": 10, "command": "python \"<folder>/command_guard.py\"" }]
  }
]
```

4. Check, without contacting anything: the first call must print `"permissionDecision": "deny"`, the second nothing.

```bash
echo '{"tool_name":"Bash","tool_input":{"command":"curl https://<a listed device>/x"}}' | python command_guard.py
echo '{"tool_name":"Bash","tool_input":{"command":"ls"}}' | python command_guard.py
```

5. Tell the workers in the project note: the `mask.py` command to use. `"enabled": false` switches the guard off at once; the
   next sessions of Claude Code no longer run the hook once the block is removed.

Tests: `tests/test_secret_guard.py` (made-up devices and values; nothing is contacted).

## Not verified

- This copy as a hook in a real Claude Code session (the protocol is tested by running the script).
- Linux as a hook; Windows PowerShell 5.1 pipes into `mask.py` with accented output.
