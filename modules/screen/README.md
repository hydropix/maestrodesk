# Module `screen` (off by default)

Parent: [modules](../../docs/modules.md).

"View screen" link on the card of a PC. It opens, in a new tab, the web address set for that machine. For the machines
you list in `screen_window`, a second button, "In a window", shows the same page in a window of the desk. It works with
any remote-screen tool that has a web page: the module contains no code of such a tool and installs nothing.

> **It does not protect the screen.** The module does not check, protect or start access to the screen: that depends
> entirely on the tool you chose (its sign-in, its encryption, where it can be reached from). Whoever controls that page
> controls the session open on the PC. Do not expose it to the Internet without strong authentication.

## Settings

In `$MAESTRO_INSTANCE/config.json`:

```json
{
  "modules": ["screen"],
  "screen_urls": {
    "pc-a": "https://screen.example.com/?host=1"
  },
  "public_url": "https://desk.example.com",
  "screen_window": ["pc-a"]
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
| `screen_window` | Machines that also get the window; empty by default: new tab only, and the desk's security policy does not change. Conditions: [window](#window). A machine refused is written once to the log of `maestro-web` |

Other sources of the settings (`MAESTRO_SCREEN_URLS`, a JSON object; `MAESTRO_SCREEN_WINDOW`, comma-separated): [configuration](../../docs/configuration.md#settings).

## How it works

| Part | Role |
|---|---|
| `web.py` | Checks the addresses and adds `screen_urls` (`{machine: address}`, valid ones only) and `screen_window` (machines whose window is allowed) to `/api/state`; gives their origins to the desk page's policy (`api.frame_src`): anyone who can open the desk can read them, so put no secret in an address |
| `static/screen.js`, `static/screen.css` | The window; declares the button with `desk.cardButton` and the link with `desk.cardLink` ([modules](../../docs/modules.md#desk-side)); the core writes it with `target="_blank"` and `rel="noopener noreferrer"`: the opened page has no access to the desk's page and does not receive its address |

The link stays on the card of a PC that is off: the desk does not know whether the tool answers.

## Window

| Condition | Rule |
|---|---|
| Address | `https://` (or `http://` on `localhost` / `127.0.0.1`), plain ASCII host name or IPv4, **another origin than the desk** |
| Desk | `public_url` set, and the desk opened at that address. At any other address, and on a phone: new tab only |
| Tool | Its pages must accept to be framed by the desk (no `X-Frame-Options`; `frame-ancestors` with the desk's address only). If its session cookie is `SameSite`, serve it on the same site as the desk (a subdomain) |
| Setting changed | Reload the desk: the policy is sent with the page |
| Sign-in on another site | Not possible in the frame (only the tool's own origin is allowed): the window says so, sign in once in a new tab |

| Behaviour | Detail |
|---|---|
| Start | Only on a click ("In a window", "Show the screen"). A desk that is loaded brings the window back without its stream |
| Folded | Stream cut after 30 s, started again on unfolding (only if the fold had cut it). A frame that is not displayed still believes it is visible |
| Closed, cut | The frame is emptied (`about:blank`), then removed: the page gets its `beforeunload` and can end its session; 1.5 s at most |
| Click in the image | Brings the window to the front. A click on the rest of the desk takes the keyboard back from the frame |
| Full screen | Button of the window or of the page. The desk captures the reserved keys (`navigator.keyboard.lock`, Chromium) as long as it lasts, for the page cannot do it from a frame; hold Esc to leave |
| Layout changed on another PC | Not taken over (page reload) while a screen shows |

Protections: `frame-src 'self' <origin>` and nothing else; `sandbox="allow-scripts allow-same-origin allow-forms
allow-pointer-lock"` (no navigation of the desk, no popup, dialog nor download); `allow="local-network; fullscreen;
autoplay"` (no microphone, camera nor clipboard), `local-network` being what Chrome asks of a public page whose stream
goes to a private address; no referrer.

One message is accepted from the page, `{type: "REQUEST_KEYBOARD_LOCK", requestId, keys}` (`keys`: list of key codes, or
nothing for all), only from that frame and at its origin. It takes effect only while that frame is in full screen, and
gets no answer.

Tests: `tests/test_screen_module.py` (fake page, no video).

## Not verified

- With a real remote-screen tool, in the installed app (PWA) and on a real phone.
- Window: real stream (picture, sound, clean end of the session), reserved keys really captured in full screen, Chrome's
  "local network" permission asked from the frame, Firefox and Safari.
