"""Desk side of optional modules (dispatch/modules.py): what a module's `web` entry can plug into app.py.

Each enabled module's `register(api)` receives a `WebApi`:
  api.route(method, path, fn, raw=False, max_body=None)
      JSON route: fn(data, handler) -> object sent as JSON (data = parsed body for POST, query dict for GET).
      raw route: fn(handler) writes the response itself (files, audio upload...).
      path: under /api/m/<id>/ (except /api/m/<id>/static/, kept for the desk assets) or listed in the manifest's
      `routes`; a trailing "/" serves the whole prefix.
      Routes go through the same checks as the core routes (Host, Sec-Fetch-Site / X-Maestro + Origin):
      app.py calls `Host.handle` after its own guards.
  api.state(key, fn)            key added to /api/state (fn() -> value); same with api.extend("presence"|"memory", ...)
  api.task_tag(pattern, label)  task tag such as "[ticket ABC-123 · analyse]", listed by /api/modules
  api.on_send(fn, order=50)     fn(text, data, handler) -> note (str) or (note, undo): note appended to a message
                                sent to the Producer, undo() called if the message could not be delivered
  api.on_poll(fn)               fn(handler) on each /api/state poll (presence, activity)
  api.frame_src(fn)             fn() -> origins ("https://host[:port]") the desk page may show in a frame: added to the
                                frame-src of its Content-Security-Policy, asked each time the page is served
  api.thread(fn)                background loop started with the server
  api.keep_dir(name)            folder of ~/.dispatch/files never purged nor served (files.KEEP_DIRS)
  api.export(obj) / api.module(id)  share an object with other modules (None if that module is off)
  api.app, api.dispatch, api.id, api.dir, api.manifest
  api.data_dir                  ~/.dispatch/files/modules/<id>: state of the module (create it when needed;
                                never purged nor served, like every folder of files/modules)

Desk assets: the manifest's `static` files (<module>/static/*.js|css) are served by the host itself at
GET /api/m/<id>/static/<name> while the module is loaded, and listed by /api/modules (`js`, `css`); layout.js links
the CSS and app.js runs the scripts, which plug into the page through Maestro.modules (docs/modules.md).

Errors raised by a route: exception with an int `code` -> that status; ValueError -> 404 (GET) / 400 (POST);
app.Busy -> 429; RuntimeError / OSError -> 503.
"""
import json
import re
import sys
import threading
import traceback
import urllib.parse
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

ENDPOINTS = ("state", "presence", "memory")
# Origin accepted in frame-src: scheme, plain ASCII host name or IPv4, port. No wildcard, path nor character that could
# start another source or directive (CSP host sources have no IPv6 form)
FRAME_ORIGIN = re.compile(r"https?://[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?(:[0-9]{1,5})?", re.ASCII)
STATIC_PATH = re.compile(r"/api/m/([a-z][a-z0-9-]{0,39})/static/([^/]+)")


class WebApi:
    def __init__(self, host, module):
        self._host, self._m = host, module
        self.id, self.dir, self.manifest = module.id, module.path, module.manifest
        self.app, self.dispatch = host.app, host.app.dispatch
        self.data_dir = self.dispatch.HOME / "files" / self.app.files.MODULES_DIR / self.id  # not created here

    def _path_ok(self, path):
        if path.startswith(f"/api/m/{self.id}/static/"):
            return False  # desk assets, served by Host.static
        return path.startswith(f"/api/m/{self.id}/") or path in self.manifest.get("routes", [])

    def route(self, method, path, fn, raw=False, max_body=None):
        method = method.upper()
        if method not in ("GET", "POST"):
            raise ValueError(f"module {self.id}: method {method} not supported")
        prefix = path.endswith("/")
        if not self._path_ok(path):
            raise ValueError(f"module {self.id}: route {path} outside /api/m/{self.id}/ and not declared in module.json")
        key = (method, path)
        if key in self._host.routes or (prefix and key in self._host.prefixes):
            raise ValueError(f"module {self.id}: route {method} {path} already taken")
        entry = {"module": self.id, "fn": fn, "raw": raw, "max_body": max_body}
        (self._host.prefixes if prefix else self._host.routes)[key] = entry

    def extend(self, endpoint, key, fn):
        if endpoint not in ENDPOINTS:
            raise ValueError(f"module {self.id}: unknown endpoint {endpoint} ({', '.join(ENDPOINTS)})")
        self._host.extensions[endpoint].append((self.id, key, fn))

    def state(self, key, fn):
        self.extend("state", key, fn)

    def task_tag(self, pattern, label):
        self._host.tags.append({"module": self.id, "pattern": pattern if isinstance(pattern, str) else pattern.pattern,
                                "label": label})

    def on_send(self, fn, order=50):
        self._host.senders.append((order, self.id, fn))
        self._host.senders.sort(key=lambda x: (x[0], x[1]))

    def on_poll(self, fn):
        self._host.pollers.append((self.id, fn))

    def frame_src(self, fn):
        self._host.frames.append((self.id, fn))

    def thread(self, fn):
        self._host.threads.append((self.id, fn))

    def keep_dir(self, name):
        self.app.files.KEEP_DIRS.add(name)

    def export(self, obj):
        self._host.exports[self.id] = obj

    def module(self, mid):
        return self._host.exports.get(mid)


class Host:
    """Modules loaded by the desk; app.py holds one instance (MODULES)."""

    def __init__(self, app):
        self.app = app
        self.routes, self.prefixes = {}, {}
        self.extensions = {e: [] for e in ENDPOINTS}
        self.tags, self.senders, self.pollers, self.threads = [], [], [], []
        self.frames = []
        self.exports, self.loaded, self.errors = {}, [], {}
        self.found = []

    def load(self, cfg=None):
        """Discover and register the enabled modules; a module that fails to load is reported, never fatal."""
        mods = self.app.modules
        self.found = mods.discover(cfg)
        for m in self.found:
            if not m.enabled:
                continue
            try:
                code = mods.load(m, "web")
                if code is not None and hasattr(code, "register"):
                    code.register(WebApi(self, m))
                self.loaded.append(m.id)
            except Exception as e:  # noqa: BLE001  (a broken module must not stop the desk)
                self.errors[m.id] = f"{type(e).__name__}: {e}"
                print(f"module {m.id}: not loaded ({e!r})", file=sys.stderr, flush=True)
                traceback.print_exc()
                for table in (self.routes, self.prefixes):
                    for k in [k for k, v in table.items() if v["module"] == m.id]:
                        del table[k]
                self.frames = [x for x in self.frames if x[0] != m.id]
        return self

    def public(self):
        """GET /api/modules: discovered modules, their state, desk assets of the loaded ones (js, css) and task tags."""
        out = []
        for m in self.found:
            row = m.public()
            row["loaded"] = m.id in self.loaded
            if m.id in self.errors:
                row["error"] = self.errors[m.id]
            if row["loaded"]:
                names = m.assets()
                for ext in ("css", "js"):
                    row[ext] = [f"/api/m/{m.id}/static/{n}" for n in names if n.endswith("." + ext)]
            out.append(row)
        return {"modules": out, "tags": self.tags}

    def static(self, handler, path):
        """GET /api/m/<id>/static/<name>: a desk asset declared in the manifest of a loaded module; False otherwise."""
        hit = STATIC_PATH.fullmatch(path)
        if not hit:
            return False
        mid, name = hit.groups()
        mod = next((m for m in self.found if m.id == mid and m.id in self.loaded), None)
        if mod is None or name not in mod.assets():
            handler._json(404, {"error": i18n.t("srv.introuvable")})
            return True
        try:
            body = (mod.path / "static" / name).read_bytes()
        except OSError:
            handler._json(404, {"error": i18n.t("srv.introuvable")})
            return True
        handler._headers(200, self.app.modules.STATIC_TYPES[name.rsplit(".", 1)[1]], len(body))
        handler.wfile.write(body)
        return True

    def values(self, endpoint):
        """Keys added by the modules to /api/state, /api/presence or /api/memory; a failing key is left out."""
        out = {}
        for mid, key, fn in self.extensions[endpoint]:
            try:
                out[key] = fn()
            except Exception as e:  # noqa: BLE001
                print(f"module {mid}: {endpoint}.{key} failed ({e!r})", file=sys.stderr, flush=True)
        return out

    def csp(self, base):
        """Policy of the desk page: `base` itself, unless a module declares origins to frame (api.frame_src)."""
        origins = set()
        for mid, fn in self.frames:
            try:
                for o in fn():
                    if not (isinstance(o, str) and FRAME_ORIGIN.fullmatch(o)):
                        raise ValueError("not an origin")
                    origins.add(o)
            except Exception as e:  # noqa: BLE001  (the page is served, with what was valid)
                print(f"module {mid}: frame_src failed ({e!r})", file=sys.stderr, flush=True)
        # 'self' repeated: once frame-src exists, default-src no longer covers the desk's own frames (PDF, boards)
        return f"{base}; frame-src 'self' {' '.join(sorted(origins))}" if origins else base

    def poll(self, handler):
        for mid, fn in self.pollers:
            try:
                fn(handler)
            except Exception as e:  # noqa: BLE001  (never blocks the poll)
                print(f"module {mid}: poll failed ({e!r})", file=sys.stderr, flush=True)

    def send_notes(self, text, data, handler):
        """(notes in order, undo callbacks) for a message to the Producer."""
        notes, undo = [], []
        for _, mid, fn in self.senders:
            try:
                res = fn(text, data, handler)
            except Exception as e:  # noqa: BLE001  (a note must never prevent sending)
                print(f"module {mid}: send note failed ({e!r})", file=sys.stderr, flush=True)
                continue
            note, back = res if isinstance(res, tuple) else (res, None)
            if note:
                notes.append(note)
            if back:
                undo.append(back)
        return notes, undo

    def start(self):
        for mid, fn in self.threads:
            threading.Thread(target=self._loop_guard, args=(mid, fn), daemon=True, name=f"module-{mid}").start()

    @staticmethod
    def _loop_guard(mid, fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            print(f"module {mid}: thread stopped ({e!r})", file=sys.stderr, flush=True)

    def find(self, method, path):
        hit = self.routes.get((method, path))
        if hit:
            return hit
        best = None
        for (m, prefix), entry in self.prefixes.items():
            if m == method and path.startswith(prefix) and (best is None or len(prefix) > len(best[0])):
                best = (prefix, entry)
        return best and best[1]

    def handle(self, handler, method):
        """Serve the request if a module route matches it; False otherwise. Called after app.py's guards."""
        path = handler.path.split("?", 1)[0]
        if method == "GET" and path.startswith("/api/m/") and self.static(handler, path):
            return True
        route = self.find(method, path)
        if not route:
            return False
        try:
            if route["raw"]:
                route["fn"](handler)
                return True
            if method == "GET":
                q = urllib.parse.parse_qs(handler.path.split("?", 1)[1] if "?" in handler.path else "")
                data = {k: v[0] for k, v in q.items()}
            else:
                length = int(handler.headers.get("Content-Length", "0"))
                if handler._too_long(length, route["max_body"] or self.app.MAX_MESSAGE * 4):
                    raise ValueError(i18n.t("srv.message_trop_long"))
                data = json.loads(handler.rfile.read(length) or b"{}")
                if not isinstance(data, dict):
                    raise ValueError(i18n.t("srv.objet_json_attendu"))
            handler._json(200, route["fn"](data, handler))
        except Exception as e:  # noqa: BLE001  (mapped to an HTTP status)
            handler._json(*self.status(e, method))
        return True

    def status(self, e, method):
        code = getattr(e, "code", None)
        if isinstance(code, int) and 400 <= code < 600:
            return code, {"error": str(e), **getattr(e, "extra", {})}
        if isinstance(e, self.app.Busy):
            return 429, {"error": str(e), "sent": False}
        if isinstance(e, (ValueError, json.JSONDecodeError)):
            return (404 if method == "GET" else 400), {"error": str(e)}
        if isinstance(e, (RuntimeError, OSError)):
            return 503, {"error": str(e)}
        print(f"route: {e!r}", file=sys.stderr, flush=True)
        traceback.print_exc()
        return 500, {"error": i18n.t("srv.erreur_interne", type(e).__name__)}

