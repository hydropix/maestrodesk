# Header of the Producer's window

Parent: [architecture](architecture.md). Related: [modules](modules.md#desk-side) · [quota](quota.md#dial-on-the-desk) ·
[phone](phone.md) · [update-check](update-check.md).

`.con-head` of `web/static/index.html`, styles at `.con-head` in `web/static/app.css`, filled by `renderHead` (`app.js`).
Test: `tests/test_producer_header.py`.

## Line (`.con-row`, 88 px)

| Element | Content |
|---|---|
| `.logo` | Living logo (`logo.js`), 116 px, halo over the margins |
| `.con-t1` | Name; light `#c-busy` and `#con-sub`: state · host · model (· end of the login under 7 days). Stopped: red light, "stopped, see on the host" alone |
| `.con-tools` | [Tools](#tools-con-tools), under the name |
| `#c-run` | Running tasks. Not a button |
| `#c-pend` | To decide, opens the window; hidden when nothing waits; "•" = explanation received |
| `#c-todo` | To do, opens the window; hidden at 0 while its window is closed |
| `#c-quota` | `dialHtml`, large ([quota](quota.md#dial-on-the-desk)), orbit while the Producer thinks; then `figuresHtml`: "5 h" and "week", "+n" = points ahead of the pace, red above 95 %. Unknown quota: dimmed dial, "—" |
| `.ph-acts` | Phone only |

## Tools (`.con-tools`)

History, Journal, Memory · buttons of the modules, Discussions, Post-its · Update (`#c-upd`, only when there is one), then the
modules' buttons declared with `end` (voice). One click each.

A tool (`.key.tool`) = a raised key with its icon alone (20 px), at every width. Its name is in the tooltip and in the accessible
name: `modButton` puts `label` in front of a `title` that does not contain it; a module that rewrites them afterwards keeps the
name in them. A counter stays visible (`.tool-n`, or any other child of the tool). Too many tools for the line: they wrap.

## Widths

`.con-head` is the container `con-head`. Under 800 px: state under the name, tools five per line, small dial without its figures
(they are in its tooltip). The console is 1060 px wide, so this only serves another width given to it.
Phone (`html.phone`): logo 48 px, title, status (`#ph-status`, `phRender`: state · running tasks; stopped: "stopped, see on the host", or "stopped" alone beside
"n to decide", which leaves no room for more), "n to decide", menu; the tools are in the [menu](phone.md#menu).

`.con-head` has `z-index: 3`: the menus of the tools open over the thread.
