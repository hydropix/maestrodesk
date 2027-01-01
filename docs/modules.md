# Optional modules

Parent: [architecture](architecture.md). Settings: [configuration](configuration.md#settings).

A module adds a feature to the engine without changing the core: server routes, desk windows and buttons,
event conditions, and files under its own folder. A module can be shipped with the engine (`modules/<id>/`)
or kept private in the instance folder.

## Components

| Component | File | Role |
|---|---|---|
| Loader | `dispatch/modules.py` (pure, stdlib, no `fcntl`) | Discovery, manifest, activation, `requires_engine`, import of an entry point (`maestro_module_<id>_<web\|events>`; the module folder is put on `sys.path`). `python3 dispatch/modules.py` lists modules and their state |
| Desk host | `web/modhost.py` (`Host`, `WebApi`) | Calls `register(api)` of each active module's `web` file, when `web/app.py` loads (after everything else) |
| Events host | `dispatch/events.py` (`EventsApi`, `load_modules`) | Calls `register(api)` of each `events` file: event condition atoms |
| Engine version | `modules.ENGINE_VERSION` = `0.2.0` | Compared with `requires_engine` (`>=X.Y`, `>X.Y`, `==X.Y`; a bare `X.Y` means `>=`) |

## Manifest `module.json`

| Key | Meaning |
|---|---|
| `id` | Must equal the folder name; `[a-z][a-z0-9-]{0,39}` |
| `version`, `name`, `description` | Descriptive. `name` and `description` are returned by `GET /api/modules` |
| `requires_engine` | Engine version constraint (see above) |
| `default_enabled` | Whether the module is on when no setting changes it |
| `web` | Desk entry point file, in the module folder |
| `events` | Events entry point file, in the module folder (never above it) |
| `static` | `.js` and `.css` files for the desk, simple names in `<module>/static/`, loaded in manifest order (see [desk side](#desk-side)) |
| `routes` | Legacy paths served outside `/api/m/<id>/`; all must start with `/api/`; a trailing `/` makes a prefix. No shipped module declares any since lot 3 |
| `events_atoms` | Condition prefixes the module adds; they are false while the module is disabled |
| `docs` | Documentation file of the module, in the module folder |

An invalid manifest lists the module as disabled with its reason. It never stops the desk.

## Discovery and activation

Search path, in order:

1. the engine's `modules/` folder (`MAESTRO_MODULES_DIR`, default: next to `dispatch/`);
2. `$MAESTRO_INSTANCE/modules` (private modules of an installation);
3. `MAESTRO_MODULES_PATH` (folders separated by `os.pathsep`; tests and development).

A module with the same `id` found later replaces the earlier one.

Activation: the `modules` setting (see [configuration](configuration.md#settings)) is applied in order on top of each
module's `default_enabled`. Tokens: `id` or `+id` = enabled, `-id` = disabled, `all`, `none`. Environment form:
a comma-separated list, e.g. `presence,voice,-aside`.

## Desk API (`WebApi`)

| Call | Effect |
|---|---|
| `route(method, path, fn, raw=False, max_body=None)` | `GET` or `POST` under `/api/m/<id>/` (except `/api/m/<id>/static/`, reserved). JSON routes: `fn(data, handler)` returns an object; `data` is the JSON body or the query parameters. `raw`: `fn(handler)` writes the response itself. Dispatched by `MODULES.handle` **after** the checks of `app.py` (`Host`, `X-Maestro` and `Origin` on POST). A disabled module has no route: 404 |
| `state(key, fn)`, `extend("presence" \| "memory", key, fn)` | Adds a key to `/api/state`, `/api/presence` or `/api/memory`. A key that raises is omitted |
| `task_tag(pattern, label)` | Task tag, listed by `GET /api/modules` (`tags`) |
| `on_send(fn, order)` | Note added to the message sent to the Producer: `fn(text, data, handler)` returns the text or `(text, cancel)`. Run in order (`voice` 10, `presence` 90) |
| `on_poll(fn)` | Called on each `GET /api/state` |
| `frame_src(fn)` | `fn()` returns the origins (`https://host[:port]`) that the desk page may show in a frame. Added to the page's policy as `frame-src 'self' <origins>`, asked again each time the page is served (`Host.csp`). Anything but a plain origin (wildcard, path, `;`) is left out and logged; no origin = policy unchanged |
| `thread(fn)` | Thread started by `main()` |
| `keep_dir(name)` | Folder of `~/.dispatch/files` that is never purged or served (`files.KEEP_DIRS`); `files/modules/<id>` (`api.data_dir`) always is |
| `export(obj)` / `module(id)` | Object shared between modules (`None` if the module is disabled) |
| `app`, `dispatch`, `id`, `dir`, `manifest` | `app` is a live view of the globals of `app.py` (`_ThisModule`) |

Errors of a route: an exception with an integer `code` gives that code; `ValueError` gives 404 (GET) or 400
(POST); `Busy` gives 429; `RuntimeError` and `OSError` give 503.

Static files: `GET /api/m/<id>/static/<name>` is served by the host (`Host.static`, before the routes) when the
module is loaded and `<name>` is listed in `static`; otherwise 404. Content types for JS and CSS, `no-store`,
and the desk's Content Security Policy.

`GET /api/modules` returns `{modules, tags}`. Each discovered module is a row with `id`, `version`, `name`,
`description`, `source`, `enabled` (activation), `reason` (why it is on or off), and `loaded`; a module whose load
failed also has `error`. A loaded module adds its `js` and `css` URLs, in manifest order. `tags` lists the task tags.

Core fields that stay in the core even when all modules are disabled: `WHERE` (the `(from: …)` mention, see
[architecture](architecture.md)) and `FIX_NOTE` (the `[corrections: …]` note), removed from the display for
older messages; both read in English and French ([i18n](i18n.md#protocol-markers)).

## Desk side

`web/static/layout.js` and `app.js`:

| Step | Detail |
|---|---|
| Reading | `layout.js` reads `/api/modules` together with `/api/layout` (same 3 s delay) into `MaestroLayout.modules`; links the `css` of loaded modules after `app.css`. If not read, `app.js` requests it again |
| State | `modSetList`: `MOD.on` = modules that are `enabled` and `loaded`; `modActive(id)`; the class `html.no-voice` is set when the `voice` module is absent |
| Restore | `restoreWin`: a window whose type is outside the core (`WIN_KINDS`, `CORE_TYPES`: [desk-layout](desk-layout.md#kinds-of-window)) is set aside (`MOD.parked`) |
| Scripts | End of `app.js`: `modLoad()` runs the `js` of each module one after the other (8 s max each; an error sets `MOD.failed`), reopens the windows set aside by type (`restore`; `false` or an unknown type = forgotten, unless a script failed), sets `Maestro.modules.ready`, **then** runs the first `poll()` |
| Refresh | `modButtons` (button visibility) and each `onState(D)` in `pollStep` (an error in one does not stop the others) |

API for a module: `Maestro.modules.define(id, (desk) => exports)` (classic script: code inside the function, no
global name); `Maestro.modules.get(id)` returns `exports` (tests); also `.active(id)`, `.list()`, `.ready`.

| `desk.` | Effect |
|---|---|
| `window(type, {restore(id, w), close(id), min(id, on), busy(id), title, tool, prefix, box})` | Window type of the module: reopened on load (`restore`; `false` = forgotten), cleaned up on close (`closeWin`; `close` may return a promise: the element is hidden, then removed once it settles, 3 s at most), told about the fold (`min`), short title on phones. `tool`: single window whose id equals the type (position remembered in `MEMO_IDS`, no × on phones, not in "Open documents"). `busy(id, preview)` true: no page reload by the layout sync meanwhile; asked with `preview` true for a preview: not closed when the pointer leaves it. `box: {icon, head(id), open(id)}` (with a `prefix` of 3 letters or more): the window can be filed in boxes; header `{k: 'mod', type, id}`, `head` = its `{t, s, p}` (title, subtitle, section), key = window id (`boxes.KEY_RE`); module off: the card stays in its box. `prefix`: prefix of window ids (e.g. `tn:`). A type already taken, or a prefix that clashes with the core prefixes (`t: r: mt: d: a: f: u: m: q: g: n: nd: dl: bx:`), is an error. Modules keep the keys they had before (for the Director's saved layout) |
| `button({id, icon, title, label, short, end, visible(D), click})` | Tool of the [toolbar of the console](desk-header.md#toolbar-con-tools-32-px): icon and name (`short`, about 12 characters, else `label`); `end`: at the far right; hidden while `visible(D)` is false |
| `menu({id, icon, label, sub, visible(D), click})` | Tool of the [phone menu](phone.md#menu) (`data-ph="mod:<module>:<id>"`): icon and `label`, about 12 characters; `sub` is its tooltip |
| `cardLink({id, label, title(m), href(m, D)})` | Link in the header of a PC card (`m`: row of `D.machines`), opened in a new tab without opener; absent while `href` returns nothing or anything but an `http(s)://` address. For a real outside site only: contents of the desk stay in the app ([desk-fullscreen](desk-fullscreen.md)). Built by the core because a card is rewritten at each change: a node added by a script would be lost |
| `cardButton({id, label, title(m), visible(m, D), click(m, D)})` | Button at the same place, built by the core for the same reason |
| `cardLink`, `cardButton` with `place: 'state', icon, active(m, D)` | Same action on the first line of the card, at the right of the state of the PC (`.hact`), on the first line of its pane in the [card « Machines »](machines-card.md) (never on its row): icon `icon` (`icon()` below), `label` (one short word, 60 px at most) on hover and with the keyboard focus, always there on a phone. PC off: disabled, icon struck through. `active(m, D)` true: class `on`, its look is up to the module's CSS. `title(m, {off, on})` gives the text of each case. No module there: line unchanged |
| `cardLink`, `cardButton` with `place: 'state', blocked(m, D)` | True: action disabled on this browser, icon not struck through; `title(m, {off, on, blocked})` says why |
| `cardNote({id, text(m, D), tone(m, D), click(m, D), clickable(m, D)})` | Line of text under the state of the PC, on its card; empty = no line. `tone` `warn` = red. With `click`, the line is a button (unless `clickable` returns false) |
| `cardsChanged()` | What `visible`, `blocked`, `active`, `href`, `title` or `text` return has changed: PC cards redrawn now, not at the next refresh |
| `messageButton({id, label(it), icon(it), title(it), visible(it), active(it), click(it)})` | Button on each reply of the Producer, after its time (`it`: item of `D.chat`; `icon`: name given to `icon()`). Built by the core, in `.ts`: kept with its focus when the thread is redrawn, left out of the text of the message. `active` true: class `on` |
| `messagesChanged()` | What these functions return has changed: buttons redrawn now, scroll kept |
| `onMic(fn)`, `micOpen()` | `fn()` just before the microphone is asked for a dictation (cut any sound there, synchronously); microphone opening or recording |
| `listen({open(stream, ctx), end(), heard, said(d)})` | Opens the dictation of the console without a click: same recording, **no review and nothing in the field**: the text goes to `said`, no message, no sound of the desk when it opens nor closes (the module plays its own). Returns `{drop(), finish()}`, or `null` when it is not the time (dictation or review in progress, page hidden, phone, no module `voice`). `open`: microphone open; `end`: closed; `said`: once, after `end`: `{text, fixes}`, `text` empty when no word was understood, `null` when closed without an answer or when the dictation failed. The module sets `heard` to true once somebody speaks: before that nothing is transcribed. It checks the permission of the microphone and closes it itself ([module `speak`](../modules/speak/reply.md)) |
| `onState(fn)` | `fn(D)` at each `/api/state` refresh |
| `onPoll(fn)` | `fn({idle})` before each `/api/state` request (`idle`: seconds since the page was last used, or loaded if later); returns an object of headers to add, read by the module's `api.on_poll` |
| `icon(name, paths)` | Icon (24 × 24 SVG paths) for `winTile(name)` and the phone menu |
| `dictKind(name, spec)` | Kind of dictable field (`DICT_KINDS`, `data-dict`); `pieces: true`: Ctrl+V of an image in the field, sent by `send(text, input)` or read in `fieldPieces` ([attachments](attachments.md)) |
| `t(key, ...args)`, `lang`, `locale` | Texts of the desk in the `lang` setting (the core's `i18n.t`, `web/static/i18n.js`: `{0}`, `{1}`… replaced, fallback to English, unknown key = the key itself and a console warning); `locale` = Intl locale for dates and numbers (`fr-FR`, `en-GB`). Texts of a module of this repository: `ui.<module>_*` and `m_<module>.*` of `i18n/<lang>.json`. A private module may ship its own in its script or reuse core keys — see [i18n](i18n.md#desk) |
| `find({kind, id})`, `zoom` | Where a task, an open registry item, a meeting, a PC or a reply of the Producer is on the desk now, without touching anything: `null` or `{kind, key, title, win, shown, up, marks, open()}` (`marks`: selectors to point at; `open` on a click only); comment of `deskFind` in `app.js`. `zoom`: scale of the desk |
| `keptOf(id, key)`, `keepFor(id, key, value)`, `boxed(id)` | Value kept with the layout for a window id, whether the window is open, filed in a box or a preview (`memo`; empty value = forgotten); is the card in a box |
| `leaveTo(url)` | On a click only: an outside http(s) page takes the place of the desk in the same window (sign-in a frame cannot show); drafts kept for the return, `confirm` first when something would be lost. `false`: the desk stays. Kept and lost: [module `screen`](../modules/screen/README.md#sign-in-to-do-again) |
| `send(text, withPieces, fixes, external)` | Message to the Producer in the user's name; `external` = parts of it written by someone else (ticket title, label), framed by the server ([guards](guards.md#frames)) |
| `id`, `api` | Module id and `/api/m/<id>` |
| `D`, `wins`, `objs`, `pos`, `phStack`, `world`, `msgEl` | Live state of the page |
| `esc`, `md`, `hhmm`, `whenFr`, `dur`, `toast`, `post`, `send`, `poll`, `save`, `copyText`, `cpBubble`, `autosize`, `isPhone`, `placeOf`, `lbOpen`, `register`, `winEnter`, `winPlace`, `memoSize`, `memoPlace`, `winTile`, `winMin`, `toFront`, `isVisible`, `centerOn`, `closeWin`, `drawMini`, `winRename`, `arrived`, `refocus`, `deskToast`, `phOpen`, `phBack`, `phHome`, `dictKit`, `dictPrefixOf`, `dictClear`, `dictTarget`, `micClick`, `touchKb`, `fieldPieces`, `MIN_BTN`, `MIC_SVG`, `MEET_LOCK`, `STATES`, `DICT_KINDS`, `active` | Core functions (`DESK` in `app.js`). `arrived(id, auto, restore)`, after `winEnter`: the window leaves the automatic box, and is a preview when it is filed in a box. `deskToast(text, fn, label, ms)`: toast with one button. `winRename(a, b, patch)` renames an open window (a draft that receives its id) |

The shipped `voice` and `aside` modules have no script: their interface stays in the core, switched on by the
module. Dictation (microphone buttons on fields, `#mic`, the Dictation tab of the Memory window, the audio bar
on phones) appears only with `voice`. "Ask…" appears only with `aside`. `presence` has no interface: the
`X-Maestro-Active` header is sent while the page is used (a gesture less than 2 min ago) and has no effect without the module.

## Shipped modules

| Module | Default | Content | Routes and keys |
|---|---|---|---|
| `presence` | off | `lieu.py`; place table `$MAESTRO_INSTANCE/lieux.json` (`MAESTRO_LIEUX_FILE`; template `lieux.example.json`) | `where` in `/api/presence`; mention added on send; atoms `director at\|on …` (and `directeur …`) |
| `voice` | off | `voice.py`, `dictee.py`; speech service in `voice/` (`maestro-voice`); interface in the core | `POST /api/m/voice/dictate`, `POST /api/m/voice/dictee/delete`, `POST /api/m/voice/dictee/learn`, `/add`, `/ignore`; `voice` key of the state; `dictee` key of the memory; corrections note |
| `aside` | on | Throwaway side question on a selection of the desk; interface in the core | `POST /api/m/aside/ask` (body ≤ 400 kB) |
| `run` | off | "Run on <machine>" on the `run:<machine>` blocks of the Producer's messages: confirmed command run over SSH, output, exit code, journal — [run](run.md) | `POST /api/m/run/start`, `GET /api/m/run/status`, `GET /api/m/run/list` |
| `power` | off | "Shut down" on the first line of the card of the Windows PCs, never the host: confirmation, delay with cancel, unforced full shutdown over SSH, followed until the PC no longer answers — [README](../modules/power/README.md) | `POST /api/m/power/check`, `/start`, `/cancel`, `GET /api/m/power/status`; `power` key of the state |
| `screen` | off | "Screen" on the first line of the card of the PCs that have an address in `screen_urls`: opens it in a card of the desk; the security of the access depends on the tool behind it — [README](../modules/screen/README.md) | `GET /api/m/screen/here` (PC of the browser, with `presence`); `screen_urls` and `screen_refused` keys of the state; `frame-src` of the page |
| `speak` | off | "Listen" on the Producer's replies and spoken announcements (`<!-- say: … -->`, blocks, failures, questions, long tasks), read by a local voice (`maestro-speak`, Kyutai Pocket TTS, English or French) — [README](../modules/speak/README.md) | `POST /api/m/speak/plan`, `/say`, `/stop`, `/announce`, `/hear`, `/talk`, `/answer`, `/leave`, `/seen`; keys `speak` and `speak_said` of `/api/state` |

A private module can live in the instance folder (`$MAESTRO_INSTANCE/modules/<id>/`): it is discovered after the
engine's modules, with the same manifest rules. The instance's `config.json` enables it with `"modules"`.
Example: `"modules": ["presence", "voice", "<private-id>"]`.

## Tests

- `tests/test_modules.py`: pure part (also on Windows); server part (test module: routes enabled and disabled,
  checks, `/api/state`, `/api/modules`, `static` files); atom of a disabled module.
- `tests/test_sans_module.py`: desk with `MAESTRO_MODULES=none` (no console error and no failed request at
  load; no orphan button for dictation, microphones, "Ask…", or the phone keyboard; the layout of a removed
  module's window is forgotten), plus a check with `presence,voice`. `app.js`, `app.css` and `index.html` must
  contain no reference to a removed module (pattern search).
- The test servers of the other modules enable `presence,voice` (`MAESTRO_TEST_MODULES` changes that).

## Deployment

`deploy.sh` (group `modules`) and `bin/maestro engine --install` copy `modules/<id>/<file>` and the desk assets
`modules/<id>/static/<file>` of the engine's modules to `~/modules/<id>/`; other sub-folders (tests, data) stay in
the repository. Modules of the instance (`$MAESTRO_INSTANCE/modules/<id>/`) are read in place, never copied.

## Not verified

- The desk in production with modules: loading and registry were tested only in the test suite. TODO: record a
  real deployment.
