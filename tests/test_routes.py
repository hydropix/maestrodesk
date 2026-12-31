"""Routes of the desk (web/app.py), one by one: what each request calls and with which arguments, code and type of the answer,
who is refused and in which order, errors, body too long, service stopping. tests/route_answers.json was written by the code
from before the tables ROUTES and RAW_ROUTES (2026-12-30). After a wanted change, write it again and read the diff:
MAESTRO_TEST_WRITE=1 python3 -m unittest tests.test_routes
A new route: one line in CASES. The desk is served from this process, on a port of its own; what the routes call is replaced by
fakes that note their calls, except in test_real (temporary folders). No PC, no Producer, no browser."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib.util
import io
import json
import socket
import tempfile
import threading
import types
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
ANSWERS = ROOT / "tests" / "route_answers.json"
TMP = tempfile.TemporaryDirectory(prefix="routes-")
HOME = Path(TMP.name).resolve()
(HOME / "dispatch" / "tasks").mkdir(parents=True)
(HOME / "transcripts").mkdir()
(HOME / "dispatch" / "config.json").write_text('{"machines": {}, "projects": {}}', encoding="utf-8")
(HOME / "a.txt").write_text("file", encoding="utf-8")
os.environ.update(DISPATCH_HOME=str(HOME / "dispatch"), DISPATCH_CODE=str(ROOT / "dispatch"), MAESTRO_OPEN_LOOPS=str(HOME / "loops.json"),
                  MAESTRO_TRANSCRIPTS=str(HOME / "transcripts"), MAESTRO_INSTANCE=str(HOME / "none"), MAESTRO_LANG="en",
                  MAESTRO_MODULES="none", MAESTRO_JOURNALD="off", TMUX_TMPDIR=str(HOME))
sys.path.insert(0, str(ROOT / "web"))
try:
    spec = importlib.util.spec_from_file_location("app_routes", ROOT / "web" / "app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    SKIP = ""
except ImportError as e:  # mcp missing outside the dispatch venv
    app, SKIP = None, str(e)

# One normal request per route: (method, path of the route) -> (parameters, body). A path ending with "/" serves what follows it
CASES = {
    ("GET", "/api/file"): ("?task=t1&n=0", None),
    ("GET", "/api/upload"): ("?f=2026-01-02/a.txt", None),
    ("GET", "/api/loop/image"): ("?id=d1&i=1&retry=1", None),
    ("GET", "/api/state"): ("", None),
    ("GET", "/api/presence"): ("", None),
    ("GET", "/api/agenda"): ("", None),
    ("GET", "/api/update"): ("?refresh=1", None),
    ("GET", "/api/push/key"): ("", None),
    ("GET", "/api/memory"): ("", None),
    ("GET", "/api/journal"): ("?day=2026-01-02&q=a+b", None),
    ("GET", "/api/modules"): ("", None),
    ("GET", "/api/desk"): ("", None),
    ("GET", "/api/boxes"): ("", None),
    ("GET", "/api/postits"): ("", None),
    ("GET", "/api/mindmaps"): ("?id=m1", None),
    ("GET", "/api/layout"): ("?c=desktop", None),
    ("GET", "/api/task/"): ("t1", None),
    ("GET", "/api/meeting/"): ("r1", None),
    ("GET", "/api/talk/file"): ("?id=c1&name=a.txt", None),
    ("GET", "/api/talk/"): ("c1", None),
    ("POST", "/api/upload"): ("", b"bytes"),
    ("POST", "/api/file/thumb"): ("?task=t1&n=0", b"jpeg"),
    ("POST", "/api/task/ask"): ("", {"id": "t1", "question": "why?"}),
    ("POST", "/api/layout"): ("", {"c": "desktop", "layout": {"x": 1, "ink": 2}, "base": "b", "force": True}),
    ("POST", "/api/desk/push"): ("", {"kind": "task", "target": "t1"}),
    ("POST", "/api/decision/answered"): ("", {"key": "l:d1", "sig": "s"}),
    ("POST", "/api/decision/explained"): ("", {"key": "l:d1", "sig": "s"}),
    ("POST", "/api/todo/step"): ("", {"id": "d1", "i": 0, "done": True}),
    ("POST", "/api/desk/ack"): ("", {"id": "c1", "status": "applied", "client": "w"}),
    ("POST", "/api/boxes"): ("", {"ops": [1]}),
    ("POST", "/api/postits"): ("", {"ops": [1]}),
    ("POST", "/api/mindmaps"): ("", {"ops": [1]}),
    ("POST", "/api/meeting/"): ("say", {"id": "r1", "text": "a"}),
    ("POST", "/api/talk/"): ("say", {"id": "c1", "text": "a"}),
    ("POST", "/api/task/dismiss"): ("", {"id": "t1", "note": "n"}),
    ("POST", "/api/task/follow-up"): ("", {"id": "t1", "text": "a", "attachments": ["d/a.png"]}),
    ("POST", "/api/send"): ("", {"text": " a\r\nb ", "answer": True, "external": ["b"]}),
    ("POST", "/api/send/check"): ("", {"text": " a\r\nb ", "age": "5"}),
    ("POST", "/api/interrupt"): ("", {}),
    ("POST", "/api/menu/close"): ("", {}),
    ("POST", "/api/session/reset"): ("", {}),
    ("POST", "/api/machine"): ("", {"name": "pc", "place": "Desk"}),
    ("POST", "/api/push/subscribe"): ("", {"subscription": {"endpoint": "e"}, "label": "l"}),
    ("POST", "/api/push/unsubscribe"): ("", {"endpoint": "e"}),
}
# Other ways through the same routes: (method, path, body)
MORE = {
    "empty body": ("POST", "/api/task/ask", b""),
    "file, check": ("GET", "/api/file?task=t1&n=0&check=1&retry=1", None),
    "file, thumbnail": ("GET", "/api/file?task=t1&n=0&thumb=1", None),
    "picture of an option, check": ("GET", "/api/loop/image?id=d1&i=1&check=1", None),
    "attachment, check": ("GET", "/api/upload?f=2026-01-02/a.txt&check=1", None),
    "maps, all": ("GET", "/api/mindmaps", None), "maps, empty id": ("GET", "/api/mindmaps?id=", None),
    "no refresh": ("GET", "/api/update?refresh=0", None), "journal, no day": ("GET", "/api/journal", None),
    "parameter twice": ("GET", "/api/layout?c=a&c=b", None),
    "task, two levels": ("GET", "/api/task/a/b?c=/d", None), "task, no id": ("GET", "/api/task/", None),
    "discussion called file": ("GET", "/api/talk/file/x", None), "discussion, two levels": ("GET", "/api/talk/x/file", None),
    "meeting, parameters in the action": ("POST", "/api/meeting/say?x=/y", {"id": "r1"}),
    "discussion, file is an action like any other": ("POST", "/api/talk/file", {"id": "c1"}),
    "cleanup cancelled": ("POST", "/api/session/reset", {"action": "cancel"}),
    "message without text": ("POST", "/api/send", {}), "message too long": ("POST", "/api/send", {"text": "x" * 20_001}),
    "check, bad age": ("POST", "/api/send/check", {"text": "a", "age": "x"}),
    "layout, not an object": ("POST", "/api/layout", {"layout": []}),
    "subscription, nothing given": ("POST", "/api/push/subscribe", {}),
    "module route": ("GET", "/api/m/fake/x?a=1", None), "module route, POST": ("POST", "/api/m/fake/x", {"a": 1}),
    "module route on a core path": ("GET", "/api/taken?a=1", None),
    "page": ("GET", "/", None), "page, parameters": ("GET", "/?readonly=1", None), "script": ("GET", "/app.js?v=1", None),
    "unknown": ("GET", "/api/nothing", None), "unknown, POST": ("POST", "/api/nothing", {}), "page, POST": ("POST", "/", {}),
}
BODIES = {"not JSON": b"{", "a list": b"[]", "a number": b"1", "not UTF-8": b'"\xff"'}
TARGETS = {  # replaced on app.py (looked up at each call) and on what it holds
    "": "state presence agenda_now maestro_memory boxes_get task_detail ask_task desk_push decision_answered todo_step meeting_post "
        "talk_post dismiss_task direct_follow_up hand_over seen_since interrupt_maestro close_menu rename_machine note_typing",
    "UPDATE": "status", "webpush": "public_key add send remove", "MODULES": "public poll send_notes", "DESK": "public ack",
    "POSTITS": "get change", "MINDMAPS": "get change", "LAYOUT": "get put", "BOXES": "change", "UPLOADS": "save entry", "TALKS": "detail file",
    "RESET": "cancel request public", "FILE_CACHE": "forget", "dispatch": "meeting_detail",
}
FILE = {"rel": "a.txt", "path": "/a.txt", "name": "a.txt", "ext": "txt", "kind": "text"}
RETURNS = {"boxes_get": {"boxes": []}, "close_menu": None, "note_typing": None, "MODULES.poll": None, "TALKS.file": HOME / "a.txt",
           "UPLOADS.save": {"rel": "a.txt", "ext": "txt"}, "RESET.public": {"step": None}, "direct_follow_up": {"task": "t2"},
           "webpush.add": {"endpoint": "e"}, "webpush.send": 201, "webpush.public_key": "key", "hand_over": None}
NEVER_FAIL = ("note_typing", "MODULES.poll", "MODULES.send_notes")


def plain(x):
    return x if isinstance(x, (str, int, float, bool, type(None))) else {k: plain(v) for k, v in x.items()} if isinstance(x, dict) else \
        [plain(v) for v in x] if isinstance(x, (list, tuple)) else f"<{len(x)} bytes>" if isinstance(x, bytes) else f"<{type(x).__name__}>"


@unittest.skipIf(SKIP, SKIP)
class Routes(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.httpd = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.httpd.daemon_threads = True
        cls.httpd.handle_error = lambda *a: None  # an error after the start of an answer: the connection is cut
        cls.port = cls.httpd.server_address[1]
        app.HOSTS.add(f"127.0.0.1:{cls.port}")
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.write = bool(os.environ.get("MAESTRO_TEST_WRITE"))
        cls.want = {} if cls.write else json.loads(ANSWERS.read_text(encoding="utf-8"))
        cls.got = {}

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        if cls.write:
            line = lambda x: json.dumps(x, ensure_ascii=False)  # noqa: E731  (one row per line: a diff names the route)
            ANSWERS.write_text("{" + ",\n".join(f"{line(part)}: {{\n" + ",\n".join(f" {line(k)}: {line(v)}" for k, v in rows.items()) + "}"
                                                for part, rows in sorted(cls.got.items())) + "}\n", encoding="utf-8")

    def setUp(self):
        self.calls, self.broken = [], None
        p = mock.patch.object(app.Handler, "log_message", lambda *a: None)
        p.start()
        self.addCleanup(p.stop)

    def frozen(self, part, rows):
        rows = json.loads(json.dumps(rows))
        self.got[part] = rows
        if self.write:
            return
        self.assertEqual(list(rows), list(self.want[part]))
        for name, row in rows.items():
            with self.subTest(name):
                self.assertEqual(row, self.want[part][name])

    # ---------- fakes ----------

    def fake(self, name):
        def call(*args, **kw):
            self.calls.append([name, *plain(args), *([plain(kw)] if kw else []), f"in flight: {app.INFLIGHT[0]}"])
            if self.broken and name not in NEVER_FAIL:
                raise self.broken
            if name == "MODULES.send_notes":
                return ["note"], [lambda: self.calls.append(["undo"])]
            return RETURNS[name] if name in RETURNS else {"from": name}
        return call

    def quiet(self):
        """The journal of the errors nothing foresees, kept out of the output of the tests."""
        p = mock.patch.object(sys, "stderr", io.StringIO())
        self.addCleanup(p.stop)
        return p.start()

    def patch(self, owner, name, new):
        p = mock.patch.object(owner, name, new)
        p.start()
        self.addCleanup(p.stop)

    def fakes(self):
        for holder, names in TARGETS.items():
            for n in names.split():
                self.patch(app if not holder else getattr(app, holder), n, self.fake(f"{holder}.{n}" if holder else n))
        self.patch(app, "journal_obj", lambda: types.SimpleNamespace(get=self.fake("journal.get")))
        for n in ("task_file_wait", "task_file", "loop_image"):
            self.patch(app, n, lambda *a, _f=self.fake(n), **kw: _f(*a, **kw) and (FILE, HOME / "a.txt"))
        self.patch(app, "upload_local", lambda *a, _f=self.fake("upload_local"): _f(*a) and (HOME / "a.txt", FILE))
        self.patch(app.KEEP, "upload", lambda rel: None)
        module = {"module": "fake", "fn": lambda data, handler: self.fake("module")(data), "raw": False, "max_body": None}
        for key in (("GET", "/api/m/fake/x"), ("POST", "/api/m/fake/x"), ("GET", "/api/taken")):
            app.MODULES.routes[key] = module
            self.addCleanup(app.MODULES.routes.pop, key)

    # ---------- requests ----------

    def ask(self, method, path, body=None, host=None, length=None, headers=None):
        """(code, headers, body), or "cut". Nothing more is sent after the body: a longer Content-Length reads what came."""
        data = body if isinstance(body, bytes) else b"" if body is None else json.dumps(body).encode()
        head = {"Host": host or f"127.0.0.1:{self.port}", **({"X-Maestro": "1", "Content-Length": len(data) if length is None else length}
                                                             if method == "POST" else {}), **(headers or {})}
        with socket.create_connection(("127.0.0.1", self.port), timeout=20) as s:
            s.sendall("".join([f"{method} {path} HTTP/1.0\r\n", *(f"{k}: {v}\r\n" for k, v in head.items() if v is not None), "\r\n"]).encode() + data)
            s.shutdown(socket.SHUT_WR)
            raw = b""
            while chunk := s.recv(1 << 16):
                raw += chunk
        if not raw:
            return "cut"
        top, _, rest = raw.partition(b"\r\n\r\n")
        lines = top.decode().split("\r\n")
        return int(lines[0].split()[1]), dict(x.split(": ", 1) for x in lines[1:]), rest

    def row(self, *args, short=False, **kw):
        """What is kept of a request: [code, type, JSON body, calls]; short: [code, error or names of what was called]."""
        self.calls.clear()
        res = self.ask(*args, **kw)
        if res == "cut":
            return "cut"
        code, head, body = res
        ctype = head.get("Content-Type", "")
        data = json.loads(body) if ctype.startswith("application/json") else f"<{'some' if body else 'no'} bytes>"
        if short:
            return [code, data.get("error", [c[0] for c in self.calls]) if isinstance(data, dict) else [c[0] for c in self.calls]]
        return [code, ctype, data, list(self.calls)]

    @staticmethod
    def grouped(rows):
        """{answers: routes that give them}: most routes answer alike."""
        out = {}
        for name, row in rows.items():
            out.setdefault(json.dumps(row, ensure_ascii=False), []).append(name)
        return {f"{i} {names[0]}": {"routes": names, "answers": json.loads(row)} for i, (row, names) in enumerate(out.items(), 1)}

    # ---------- tests ----------

    def test_every_route_is_here(self):
        self.assertEqual(set(CASES), {(m, p.rstrip("?")) for m, p in (*app.ROUTES, *app.RAW_ROUTES)})

    def test_calls(self):
        """Normal request of each route: what is called, arguments, answer."""
        self.fakes()
        rows = {f"{m} {p}": self.row(m, p + more, body, headers={"X-Filename": "a.txt", "X-Maestro-Typing": "3"} if "upload" in p or "state" in p else None)
                for (m, p), (more, body) in CASES.items()}
        self.frozen("calls", {**rows, **{name: self.row(*req) for name, req in MORE.items()}})

    def test_who_is_refused(self):
        """Host, then sign-in, then origin, before the modules and the core routes alike: nothing is called."""
        self.fakes()
        guard = types.SimpleNamespace(guard=lambda h: h._json(401, {"error": "sign in"}))
        ways = {"other host": {"host": "elsewhere"}, "other host, not signed in": {"host": "elsewhere", "auth": guard},
                "not signed in": {"auth": guard}, "not signed in, no header": {"auth": guard, "headers": {"X-Maestro": None}},
                "sign-in not configured": {"auth": None}, "no header": {"headers": {"X-Maestro": None}},
                "other origin": {"headers": {"Origin": "https://elsewhere"}},
                "same origin": {"headers": {"Origin": f"https://127.0.0.1:{self.port}"}},
                "other site": {"headers": {"Sec-Fetch-Site": "cross-site"}}, "same site": {"headers": {"Sec-Fetch-Site": "same-site"}},
                "same page": {"headers": {"Sec-Fetch-Site": "same-origin"}}}
        rows = {}
        for m, p, body in [*((m, p + more, body) for (m, p), (more, body) in CASES.items()), *(MORE[n] for n in MORE if n.startswith(("module", "page", "unk")))]:
            rows[f"{m} {p}"] = row = {}
            for name, way in ways.items():
                way = dict(way)
                with mock.patch.object(app, "AUTH", way.pop("auth", app.AUTH)):
                    code, said = self.row(m, p, body, short=True, **way)
                row[name] = [code, said if code != 200 else "served"]
                if code in (401, 403, 421) or name == "sign-in not configured":
                    self.assertEqual(self.calls, [], (m, p, name))
        self.frozen("refused", self.grouped(rows))

    def test_errors(self):
        """What is called fails: code and body of the answer, per route. Always an answer."""
        self.fakes()
        self.quiet()
        errors = {"ValueError": ValueError("x"), "ChatError": app.chats.ChatError("x"), "OSError": OSError("x"), "RuntimeError": RuntimeError("x"),
                  "NotSent": app.NotSent("x"), "InputBusy": app.InputBusy("x"), "Busy": app.Busy("x"),
                  "CalledProcessError": app.subprocess.CalledProcessError(1, "x"), "HTTPError": urllib.error.URLError("x"),
                  "LayoutError": app.layout.LayoutError(409, "x", at="t"), "BoxError": app.boxes.BoxError(400, "x"),
                  "DeskError": app.desk.DeskError(403, "x"), "PostitError": app.postits.PostitError(409, "x", note=1),
                  "MindmapError": app.mindmaps.MindmapError(409, "x", map=1), "AnsweredError": app.answered.AnsweredError(400, "x"),
                  "TodoError": app.todo.TodoError(404, "x"), "FileError": app.files.FileError(404, "x"), "FileError 202": app.files.FileError(202, "x"),
                  "UploadError": app.uploads.UploadError(404, "x"), "KeyError": KeyError("x")}
        rows = {}
        for (m, p), (more, body) in CASES.items():
            rows[f"{m} {p}"] = row = {}
            for name, self.broken in errors.items():
                r = self.row(m, p + more, body)
                self.assertNotEqual(r, "cut", (m, p, name))
                row[name] = [r[0], r[2]]
        self.frozen("errors", self.grouped(rows))

    def test_error_nothing_foresees(self):
        """500 and a line in the journal. Without `sent`: the message may have left, the page looks for it before giving it back."""
        self.fakes()
        journal, self.broken = self.quiet(), KeyError("x")
        self.assertEqual(self.row("POST", "/api/send", {"text": "a"})[::2], [500, {"error": "internal error: KeyError"}])
        self.assertIn("KeyError", journal.getvalue())
        self.assertEqual(app.INFLIGHT[0], 0)

    def test_disk_error(self):
        """Notifications are named only where they are asked for."""
        self.fakes()
        self.broken = OSError("disk full")
        self.assertEqual(self.row("GET", "/api/boxes")[::2], [503, {"error": "disk full"}])
        self.assertEqual(self.row("GET", "/api/push/key")[::2], [503, {"error": "notifications unavailable: disk full"}])

    def test_error_during_an_answer(self):
        """A file cut half-way: nothing is added to what the browser saves."""
        self.fakes()

        def half(handler, *args, **kw):
            handler._headers(200, "text/plain", 10)
            handler.wfile.write(b"abc")
            raise OSError("x")
        self.patch(app.Handler, "_send_file", half)
        code, _, body = self.ask("GET", "/api/talk/file?id=c1&name=a.txt")
        self.assertEqual((code, body), (200, b"abc"))

    def test_other_requests_on_the_same_paths(self):
        """Other method, parameters, slash, level added: POST compares the path with its parameters."""
        self.fakes()
        rows = {}
        for (m, p), (more, body) in CASES.items():
            whole = p + more
            for method in ("GET", "POST"):
                for path in dict.fromkeys((p, whole, p + "?x=1", p.rstrip("/"), p.rstrip("/") + "/", whole.split("?")[0] + "/x", p.upper(), "/" + p)):
                    rows[f"{method} {path}"] = self.row(method, path, body if method == m else {}, short=True)
        for method in ("HEAD", "PUT", "DELETE", "OPTIONS", "PATCH"):
            rows[method] = [self.ask(method, "/api/state")[0], self.ask(method, "/api/send")[0]]
        self.frozen("paths", rows)

    def test_bodies(self):
        """Body not readable or too long, per POST route."""
        self.fakes()
        send, lay, maps = app.MAX_MESSAGE * 4, app.layout.MAX_BYTES + 1024, app.mindmaps.MAX_BODY
        rows = {}
        for m, p in [*((m, p + more) for (m, p), (more, _) in CASES.items() if m == "POST"), ("POST", "/api/nothing"), ("POST", "/api/layout?x=1")]:
            rows[p] = {**{name: self.row(m, p, b, short=True) for name, b in BODIES.items()},
                       "length not a number": self.row(m, p, b"{}", length="x", short=True),
                       **{f"{n} bytes": self.row(m, p, b"", length=n, short=True) for size in (send, lay, maps) for n in (size, size + 1)}}
        self.frozen("bodies", self.grouped(rows))

    def test_refusal_while_the_body_is_still_leaving(self):
        """Body refused for its size, sent slowly: the answer arrives, the connection is not cut under the sender."""
        self.fakes()
        big = 24 * 1024 * 1024  # above every limit, and far more than what the sockets hold
        for path, code in (("/api/send", 400), ("/api/upload", 413), ("/api/file/thumb?task=x&n=0", 413), ("/api/m/fake/x", 400)):
            with self.subTest(path=path), socket.create_connection(("127.0.0.1", self.port), timeout=20) as s:
                s.sendall(f"POST {path} HTTP/1.0\r\nHost: 127.0.0.1:{self.port}\r\nX-Maestro: 1\r\nContent-Length: {big}\r\n\r\n".encode())
                time.sleep(0.3)  # time to refuse on the header alone
                s.sendall(b"x" * big)
                raw = b""
                while chunk := s.recv(1 << 16):
                    raw += chunk
                self.assertEqual(int(raw.split()[1]), code)
                self.assertIn(b"error", raw)
        self.assertEqual(self.calls, [])

    def test_service_stopping(self):
        """Starts and sends are refused once their body is read, the rest goes on; both counted as in flight or not."""
        self.fakes()
        app.STOPPING.set()
        self.addCleanup(app.STOPPING.clear)
        rows = {f"{m} {p}": [self.row(m, p + more, body, short=True), self.row(m, p + more, b"{" if m == "POST" else None, short=True)]
                for (m, p), (more, body) in CASES.items()}
        self.frozen("stopping", rows)
        self.assertEqual(app.INFLIGHT[0], 0)

    def test_page_files(self):
        for path, (_, ctype) in app.STATIC_FILES.items():
            with self.subTest(path):
                code, head, body = self.ask("GET", path)
                self.assertEqual((code, head["Content-Type"], len(body)), (200, ctype, int(head["Content-Length"])))

    def test_real(self):
        """The real functions on empty folders: code, type, keys of the answer. Not here: the keys sent to the Producer's screen."""
        rows = {}
        for (m, p), (more, body) in CASES.items():
            if p in ("/api/interrupt", "/api/menu/close", "/api/session/reset", "/api/push/subscribe", "/api/send"):
                continue
            for name, path, b in (("normal", p + more, body), ("empty", p, b"" if m == "POST" else None)):
                res = self.ask(m, path, b)
                code, head, raw = res
                self.assertEqual(int(head["Content-Length"]), len(raw))
                data = json.loads(raw) if head["Content-Type"].startswith("application/json") else {}
                rows[f"{m} {p}, {name}"] = [code, head["Content-Type"], " ".join(sorted(data))]
        self.frozen("real", rows)


if __name__ == "__main__":
    unittest.main()
