# Header of the Producer's window

Parent: [architecture](architecture.md). Related: [modules](modules.md#desk-side) · [quota](quota.md#bars-in-the-header) ·
[phone](phone.md) · [update-check](update-check.md).

`.con-head` of `web/static/index.html`, styles at `.con-head` in `web/static/app.css`, filled by `renderHead` (`app.js`).
Test: `tests/test_producer_header.py`.

## Line (`.con-row`, 60 px)

| Element | Content |
|---|---|
| `.logo` | Living logo (`logo.js`), 92 px, halo over the margins |
| `#c-busy`, `#con-sub` | Light, then state · host · model (· end of the login under 7 days). Stopped: red light, "stopped, see on the host" alone |
| `#c-run` | Running tasks. Not a button |
| `#c-pend` | To decide, opens the window; hidden when nothing waits; "•" = explanation received |
| `#c-todo` | To do, opens the window; hidden at 0 while its window is closed |
| `#c-quota` | `barsHtml`: a bar per window ([quota](quota.md#bars-in-the-header)) |
| `.ph-acts` | Phone only |

## Toolbar (`.con-tools`, 32 px)

History, Journal, Memory · buttons of the modules, Discussions, Post-its · at the far right Update (`#c-upd`, only when there is
one), then the modules' buttons declared with `end` (voice). One click each.

A tool (`.tool`) = icon and name (`.tool-l`); the tooltip says more. A module gives its name with `short`, else `label` is shown
([modules](modules.md#desk-side)).

**Names or icons, never both** (`web/static/toolbar.js`): as soon as one name does not fit in full, all the tools are icons alone
(`.con-tools.icons`); all the names come back with the room. No name is ever cut.

| Point | How |
|---|---|
| Decision | The bar with its names is wider than its room (`scrollWidth`), measured before the paint. No width is written anywhere, and what is shown now does not count: one limit both ways, no flicker |
| When | `ResizeObserver` on the bar, the names and the counters: window, update shown, tool of a module, language, font size |
| Icon alone | The name is added in front of the tooltip and of the accessible name when they do not contain it, also after a module rewrites them. Counters stay (`.tool-n`, or any other child of the tool) |

## Widths

`.con-head` is the container `con-head`: under 800 px the counters are stacked, the tools are closer, the bars are shorter.
Same height. The console is 1060 px wide, so this only serves another width given to it.
Phone (`html.phone`): logo 48 px, title, status (`#ph-status`, `phRender`: state · running tasks; stopped: "stopped, see on the host", or "stopped" alone beside
"n to decide", which leaves no room for more), "n to decide", menu; the toolbar is in the [menu](phone.md#menu).

`.con-head` has `z-index: 3`: the menus of the toolbar open over the thread.
