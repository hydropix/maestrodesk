# Module `screen` (off by default)

Parent: [modules](../../docs/modules.md).

"Screen" on the first line of the card of a PC, after its state: opens a card (window) of the desk that shows the web page set
for that machine in `screen_urls`. Never a new tab nor a separate window. It works with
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
  "public_url": "https://desk.example.com"
}
```

| Point | Rule |
|---|---|
| `modules` | Add `"screen"` to the list you already have; then restart `maestro-web` |
| Key of `screen_urls` | Name of the machine in the dispatch registry (`machines` of `~/.dispatch/config.json`), not the display name of its card |
| Value | `https://` address with a host, on [conditions](#card-of-the-desk); an `http://` one is kept, but the click only says why it cannot show. Refused: any other scheme, spaces, control characters, `\`, an invalid port, a user name or password in the address (`user:pass@`) |
| Refused address | No button for that PC; the machine's name, without the address, is written once to the log of `maestro-web`. The other PCs are not affected |
| Changing an address | Read again at each refresh of the desk: no restart |
| Machine without an address | Card unchanged |
| Security policy | The origin of each address is added to the desk page's `frame-src`. An address that cannot be framed is written once to the log of `maestro-web` |

Other source of the setting (`MAESTRO_SCREEN_URLS`, a JSON object): [configuration](../../docs/configuration.md#settings).

## How it works

| Part | Role |
|---|---|
| `web.py` | Checks the addresses and adds `screen_urls` (`{machine: address}`, valid ones only) and `screen_refused` (`{machine: reason}`: the settings prevent it) to `/api/state`; gives their origins to the desk page's policy (`api.frame_src`): anyone who can open the desk can read them, so put no secret in an address |
| `still.js`, `still_install.py` | Optional script for the page of the tool, not served by the desk: last picture kept during a pause ([still.md](still.md)) |
| `clip.js`, `screen_clip.py` | Ctrl+C, Ctrl+X, Ctrl+V between the two PCs, off by default ([clip.md](clip.md)) |
| `static/screen.js`, `static/screen.css` | The card; declares the button with `desk.cardButton`, `place: 'state'` ([modules](../../docs/modules.md#desk-side)) |

| Action on the card of a PC | Look |
|---|---|
| Computer | Icon of a screen; the word "Screen" on its left on hover and with the keyboard focus |
| Phone | The word is always there, about 44 px high to touch; 350 px wide or less: the word alone |
| Card of that screen open on the desk, folded or stopped included | Icon filled; a click brings that card back. Filed in a box = not open |
| PC off or unreachable | Disabled, icon struck through. The desk does not know whether the tool answers: a PC wrongly seen as off has no action until its next reading |
| No valid address | Nothing, first line of the same height |

## Never on itself

The screen of a PC does not open in a browser that runs on this same PC: the picture would film itself in a loop. "Screen"
is disabled there (not struck through) and says why on hover. A card already there (desk loaded, taken out of a
box, opened from another device) shows the sentence instead of the stream, without loading the page.

Each browser asks `GET /api/m/screen/here?gpu=<its graphics card, by WebGL>` when the desk loads (`machine_here` in `web.py`).
A stream waits for the answer, 3 s at most. Not known: asked again every 5 minutes; known: kept until the desk is reloaded.
It needs the module [`presence`](../presence/README.md) and its settings (`cf_proxy`, `lieux.json`); this module has no setting for it.

| Desk opened through | PC of the browser |
|---|---|
| Its tailnet address | The machine of that address |
| The Cloudflare tunnel (`cf_proxy`) | The only machine of the registry at the place of the request (public address) whose NVIDIA card, read by the metrics, is the one of the browser |
| Anything else (loopback, other proxy) | Not known |

**Not known = nothing is blocked**, as before: module `presence` off; phone; unknown place, VPN; machine without a place; two
PCs of the place with the same card, or one whose cards were never read; browser that runs on another card than an NVIDIA one
(integrated graphics, no hardware acceleration) or hides its name (Firefox). Wrongly blocked in one case: a PC that is
not in the registry, at the same place, with the same card as the only registered one.

## Card of the desk

When the card cannot show the screen, the click says why in one sentence (`ui.ecran_*`) and opens nothing.

| Reason | Case |
|---|---|
| Phone | Phone layout, which includes a browser window of 760 px or less on a computer |
| Other address | The desk is not opened at the origin of `public_url` (scheme, name and port): the sentence gives the right address |
| `public_url` | Empty, or not https |
| Address of the screen | Not https, or the same origin as the desk |

A machine that has no valid address in `screen_urls` has no action.

| Condition | Rule |
|---|---|
| Address | `https://` (or `http://` on `localhost` / `127.0.0.1`), plain ASCII host name or IPv4, **another origin than the desk** |
| Desk | `public_url` set, and the desk opened at that address. At any other address, and on a phone: no stream, the click says why |
| Tool | Its pages must accept to be framed by the desk (no `X-Frame-Options`; `frame-ancestors` with the desk's address only). If its session cookie is `SameSite`, serve it on the same site as the desk (a subdomain) |
| Setting changed, module updated | Reload the desk: the policy and the scripts are sent with the page |
| Sign-in on another site | Not possible in the frame (only the tool's own origin is allowed): the card says so and offers ["Sign in again"](#sign-in-to-do-again) |

| Behaviour | Detail |
|---|---|
| Start | Only on a click ("Screen" on the card of the PC, card opened from a box, "Resume"). A desk that is loaded brings the card back without its stream, with "Resume" |
| Pause | Button of the bar, pause / resume. Pause: the stream is closed as when the card is closed; the last picture stays if the page of the tool has the [script](still.md), else a black card; the card keeps its place, size and order, and says it is paused, with "Resume". Nothing starts it again but a click on resume: neither its return in sight, nor "Screen" on the card of the PC (which brings it back). Kept with the layout (`desk.keepFor`, key `paused`) for each screen: folded, filed in a box and taken out, desk reloaded. Closed with ×, not in a box: "Screen" opens a new one, not paused. Resume on a folded card: starts once unfolded |
| Last picture | At a pause and at a cut out of sight, with the script only: [still.md](still.md) |
| Clipboard | Setting `screen_clipboard`: [clip.md](clip.md) |
| One connection per card | A new stream waits until the frame before is gone (`leaving`) |
| Boxes | Filed like any card (stream cut), key `screen:<machine>`; opened from a box = preview, which a live or paused screen keeps open until it is closed or pinned |
| Out of sight | Stream cut after 30 s, sound included, started again when the card is back in sight (only if this rule had cut it): card folded, tab hidden, card wholly out of the view, hidden behind another screen in full screen, or under 320 px wide on the screen at the far zoom level ([0.19 / 0.22](../../docs/desk-scale.md#zoom-levels)). A frame that is not displayed still believes it is visible |
| In full screen | Never cut while the tab shows; tab hidden: the rule above, and the card is back out of full screen |
| Closed, cut | The frame is emptied (`about:blank`), then removed: the page gets its `beforeunload` and can end its session; 1.5 s at most |
| Click in the image | Brings the card to the front. A click on the rest of the desk takes the keyboard back from the frame |
| Full screen | Button of the card (also on a last picture, without capture of the keys) or of the page. The body of the card goes in full screen, never the frame alone (everything outside the element in full screen is inert, the exit tab would not take clicks): the page may not do it itself, the desk does it on its [message](#card-of-the-desk). The desk captures the reserved keys (`navigator.keyboard.lock`, Chromium) as long as it lasts, for the page cannot do it from a frame |
| Leave full screen | Tab at the top centre, on a click, a tap, or Enter when it has the focus: with its text for 5 s on entry and on hover, small the rest of the time. The click does not reach the PC; the card is as before, same stream. Hold Esc: the way out with the keyboard (Tab goes to the PC) and when the page has captured the mouse, for no click reaches the desk then. Why a tab and not a band at the top edge: the desk sees no pointer over the frame, and a strip along the edge would take clicks meant for the PC |
| Button or shortcut of the page | Enters full screen, does not leave it: the page does not know it is in full screen |
| Tool set to go in full screen at the first click | Turn that setting off in the tool: it never sees its own request succeed and may keep each click for a new try |
| Layout changed on another PC | Not taken over (page reload) while a screen shows, or is cut because it is out of sight (not folded) |

### Sign-in to do again

"Sign in again" opens the address of the screen **in place of the desk, in the same window** (`desk.leaveTo`, `app.js`): the tool
sends to its sign-in page as it would anywhere. Then Back (Alt + ←), once per page crossed. No tab, no popup, never without a click.

The button shows only when the frame is really redirected to another site: an error the tool shows in its own page is not seen by
the desk (close the card, open it again). The browser does not say which card was refused: it is the next one to load. Another
screen that loads at that very instant may be marked instead: "Resume" on it; close and open the blank one.

| On return | Detail |
|---|---|
| Card | Its stream starts again by itself, once (`sessionStorage` `maestro.screen-back`, 30 min). Sign-in not done: the card says it again |
| Kept | Windows, their places, the view (layout); text of the console and of the dictation fields of the windows (`localStorage` `maestro.cf-drafts`, 12 h) |
| Lost, asked first (`leaveLoss`) | Attachments not sent, post-it being written, choices not sent, asides, dictation or send in progress |
| Lost without a question | Scroll positions, preview of a filed card, a word being corrected in the dictation corrections. The other live screens wait for "Resume" |
| Page kept alive by the browser (back/forward cache) | Nothing is lost |

Protections: `frame-src 'self' <origin>` and nothing else; `sandbox="allow-scripts allow-same-origin allow-forms
allow-pointer-lock"` (no navigation of the desk, no popup, dialog nor download); `allow="local-network;
autoplay"` (no full screen by the page itself, microphone, camera nor clipboard), `local-network` being what Chrome asks of a public page whose stream
goes to a private address; no referrer.

Messages accepted from the page: those of the [last picture](still.md#messages), of the [clipboard](clip.md#messages), and `{type: "REQUEST_KEYBOARD_LOCK", requestId, keys}` (`keys`: list of key codes, or
nothing for all), only from that frame and at its origin. The keys are captured only while that card is in full screen;
outside it, right after a click or a key of the user, the message puts the card in full screen (a page that sends no such
message has only the button of the card). No answer.

Tests: `tests/test_screen_module.py` (fake page, no video).

## Not verified

- PC of the browser: on real PCs, in particular which card Chrome or Edge gives on a PC that also has integrated graphics.
- "Screen" on the card of a PC: under a finger on a real phone, and with a screen reader.
- "Sign in again" in the installed app: how the window shows an outside page and its way back, number of Back steps after a real
  sign-in, a tool that takes Alt + ← for itself once its stream runs.
- Return with the page kept alive by the browser (tested with a simulated event).
- With a real remote-screen tool, in the installed app (PWA) and on a real phone.
- Full screen asked by the page of a real tool (tested with a fake page on the same site as the desk).
- Way out of full screen: above a real video, with the mouse captured (hold Esc), on a real tablet, Firefox and Safari.
- Tab hidden: browser that slows or freezes the tab before 30 s; real bit rate after the cut.
- Pause: real tool whose PC really stops encoding, time to show again.
- Last picture: [still.md](still.md#not-verified).
- Card: real stream (picture, sound, clean end of the session), reserved keys really captured in full screen, Chrome's
  "local network" permission asked from the frame, Firefox and Safari.
