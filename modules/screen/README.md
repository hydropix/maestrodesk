# Module `screen` (off by default)

Parent: [modules](../../docs/modules.md).

"View screen" link on the card of a PC. It opens, in a new tab, the web address set for that machine. It works with any
remote-screen tool that has a web page: the module contains no code of such a tool and installs nothing.

> **It only opens a link.** The module does not check, protect, start or stop access to the screen: that depends
> entirely on the tool you chose (its sign-in, its encryption, where it can be reached from). Whoever controls that page
> controls the session open on the PC. Do not expose it to the Internet without strong authentication.

## Settings

In `$MAESTRO_INSTANCE/config.json`:

```json
{
  "modules": ["screen"],
  "screen_urls": {
    "pc-a": "https://screen.example.com/?host=1"
  }
}
```

| Point | Rule |
|---|---|
| `modules` | Add `"screen"` to the list you already have; then restart `maestro-web` |
| Key of `screen_urls` | Name of the machine in the dispatch registry (`machines` of `~/.dispatch/config.json`), not the display name of its card |
| Value | `http://` or `https://` address with a host. Refused: any other scheme, spaces, control characters, `\`, an invalid port, a user name or password in the address (`user:pass@`) |
| Refused address | No button for that PC; the machine's name, without the address, is written once to the log of `maestro-web`. The other PCs are not affected |
| Changing an address | Read again at each refresh of the desk: no restart |
| Machine without an address | Card unchanged |

Other sources of the setting (`MAESTRO_SCREEN_URLS`, a JSON object): [configuration](../../docs/configuration.md#settings).

## How it works

| Part | Role |
|---|---|
| `web.py` | Checks the addresses and adds `screen_urls` (`{machine: address}`, valid ones only) to `/api/state`: anyone who can open the desk can read them, so put no secret in an address |
| `static/screen.js` | Declares the link with `desk.cardLink` ([modules](../../docs/modules.md#desk-side)); the core writes it with `target="_blank"` and `rel="noopener noreferrer"`: the opened page has no access to the desk's page and does not receive its address |

The link stays on the card of a PC that is off: the desk does not know whether the tool answers.

Tests: `tests/test_screen_module.py`.

## Not verified

- With a real remote-screen tool, in the installed app (PWA) and on a real phone.
