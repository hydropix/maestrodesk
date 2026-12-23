# Last picture of a paused screen

Parent: [module `screen`](README.md).

The desk cannot read the page of the remote-screen tool: it has another origin, on purpose. A small script added to **that page**
(`still.js`, installed with [`clip.js`](clip.md) as one file, `desk-still.js`) gives the desk the last picture when it is asked. Optional: without it, or without an
answer in 0.5 s, the stream is cut just the same and the card is black, with its text and "Resume".

| Moment | What happens |
|---|---|
| Pause, or cut out of sight (30 s) | Same path: the script copies the picture (at most 3840 px a side and 3840 × 2400 pixels, reduced beyond), then the stream is closed as [before](README.md#card-of-the-desk). Script never announced = no wait |
| While paused | Picture at the place of the stream, fitted the same way (`object-fit: contain`, on black), follows the size of the card and full screen; small line at the bottom: state and "Resume" |
| Resume | The picture stays above the new stream, with "Resuming…", until the script says that a first picture is drawn. At most 10 s, or a click on it: what the page says instead (error, choice) must be seen. Page now without the script: 0.5 s after its load. Sign-in to do again: at once |
| Freed | Resume, closing, screen that cannot show here any more. Never in the layout, a file or a request: a desk reloaded, or a card filed in a box, has no picture |
| No picture | Nothing drawn yet, or a source that cannot be read: card as without the script |

## Installing

On the machine that serves the page of the tool, `--page` being the HTML file that shows the stream, `--desk` the exact
`public_url` of the desk:

```bash
python3 still_install.py --page /path/of/the/tool/stream.html --desk https://desk.example.com
```

`still.js` and `clip.js` must be next to `still_install.py`; `deploy.sh` puts them in `~/modules/screen/` of the desk host.

| Command | Effect |
|---|---|
| (none) | Copies `desk-still.js` next to the page and adds one `<script>` tag before `</head>`. Again: changes nothing, or brings both up to date |
| `--check` | Writes nothing. 0 = in place and up to date, 1 = missing or different |
| `--remove` | Page as before to the byte, script deleted |

Exit code 2 = refused, nothing written (page not found, no `</head>`, address of the desk not exact).

| Point | Rule |
|---|---|
| Restart | None when the tool reads its pages from the disk at each request; else restart it, which ends the open sessions |
| Browser | Close and open the card. Tag not seen: the page comes from the cache, reload it once by itself without the cache |
| Update of the tool | It replaces the page: the pause is black again, nothing else breaks. Install again; or run the command before each start (systemd: `ExecStartPre=-` in the unit of the tool, the `-` so that a refusal never stops the tool) |
| Security policy of the page | Needs `script-src 'self'` or none |
| Tool shown in several pages | One command per page that shows a stream |

## Messages

Every message goes to one exact origin, never `*`.

| Message | From → to | Checked by the receiver |
|---|---|---|
| `DESK_STILL_READY`, `DESK_STILL_LIVE` | page → desk: script there; first picture drawn | Live frame of a card, at its origin |
| `DESK_STILL_GRAB` `{requestId}` | desk → page | Sender = parent window, origin = `data-desk` |
| `DESK_STILL_IMAGE` `{requestId, image}` (`ImageBitmap`, or `null`) | page → desk | Frame asked, its origin, the random number of the request, type `ImageBitmap`, size. Else closed |

`data-desk` missing or not an exact https origin (http on loopback only): the script does nothing. **Whoever controls the page of
the desk can read the picture of that screen**: they could already see it there.

How it reads: the largest `<video>` or `<canvas>` that has a picture. A canvas read between two draws may be empty (WebGL): tried
again for 0.25 s, on each animation frame or every 50 ms (none in a hidden tab).

Tests: `tests/test_screen_module.py` (`StillInstall`; `test_still_*`: 2D, WebGL, worker canvas, `<video>`).

## Not verified

- With a real tool: picture not empty in the renderer it uses, hardware-decoded video, HDR colours, 4K (time to copy).
- Real tab hidden (tests simulate it): copy asked while the browser slows the page.
- Resume without any black with a real stream; Firefox and Safari; several paused 4K screens (about 35 MB each).
