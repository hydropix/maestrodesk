"""Clipboard between the PC that watches and the PC displayed (clip.md): one SSH connection per screen card, to the helper of
that PC (tools/desk-clip). Text passes through the memory of this process only: never in a file, a log, an error nor a
command line."""
import base64
import ipaddress
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time

TEXT_MAX = 1_000_000   # characters; same limit in screen.js and desk-clip.cs
BODY_MAX = 6 * TEXT_MAX + 4096
LINE_MAX = 4 * TEXT_MAX + 200
OPEN_S, OP_S, IDLE_S = 20, 6, 150  # helper started on demand; one operation; connection nobody uses any more
LINKS_MAX = 8
SESSION = re.compile(r"[0-9a-f-]{36}", re.ASCII)
OPS = ("ping", "mark", "arm", "copy", "paste")
# Relative to the folder of the account, where SSH starts: same line for cmd and PowerShell
REMOTE = r"Tools\desk-clip\desk-clip.exe relay"
# Exit code of ssh: its own (255), or the one of the helper (PowerShell turns those into 1)
ENDED = {255: "SSH connection failed or cut", 1: "helper not installed, or stopped on an error", 3: "nobody signed in on the PC, or helper task missing",
         4: "pipe of the helper held by another account", 5: "helper left without a request for 3 min"}
DONE = ("ok", "text", "none", "secret", "other", "long", "set", "kept")  # `none` to `kept`: rules of clip.md, not failures
FAILED = {"busy": "clipboard of the PC used by another program", "bad": "request refused by the helper"}
ALLOW_LOCAL = os.environ.get("MAESTRO_CLIP_TEST_LOCAL") == "1"  # tests only


class Refused(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


def log(machine, op, reason):
    """Journal of the desk. `reason`: always a text of this file, never one that comes from the request or the PC."""
    print(f"module screen: clipboard of {machine or 'an unknown PC'}, {op or 'request'} failed: {reason}", file=sys.stderr, flush=True)


def caller(app, handler):
    """Same rule as the module run (docs/run.md#server-side): a page of the desk only, same origin, signed in through
    Cloudflare Access. Any PC of the tailnet would otherwise pass for the Director and wait for the next copy."""
    h, ip = handler.headers, handler.client_address[0]
    try:
        a = ipaddress.ip_address(ip)
        a = getattr(a, "ipv4_mapped", None) or a
        local = a.is_loopback or ip in app.BINDS or str(a) in app.BINDS
    except ValueError:
        local = True
    who = str((app.AUTH.identify(ip, h) if app.AUTH is not None else None) or "")
    page = h.get("Origin") and h.get("Sec-Fetch-Site") == "same-origin" and not h.get("Authorization")
    if not page or not (who.startswith("cloudflare:") and not local or ALLOW_LOCAL):
        raise Refused(403, "clipboard: only the desk page, signed in through Cloudflare Access")
    return who


def machines(names, registry):
    """Machines of the setting screen_clipboard that can have the helper: Windows, reached over SSH."""
    out = []
    for name in names:
        m = registry.get(name) if isinstance(name, str) else None
        if isinstance(m, dict) and m.get("host") and m.get("transport") != "local" and m.get("shell") in ("cmd", "powershell") and name not in out:
            out.append(name)
    return out


class Link:
    """One connection: requests one at a time. Any failure closes it."""

    def __init__(self, host, who):
        self.who, self.lock, self.n, self.used = who, threading.Lock(), 0, time.monotonic()
        self.lines = queue.Queue(maxsize=4)
        self.p = subprocess.Popen(["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=15",
                                   "-o", "ServerAliveCountMax=2", host, REMOTE], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, start_new_session=True)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        try:
            while True:
                line = self.p.stdout.readline(LINE_MAX)
                if not line.endswith(b"\n"):
                    break
                self.lines.put(line.split(), timeout=OPEN_S)
        except (OSError, ValueError, queue.Full):
            pass
        try:
            self.p.wait(2)  # its own exit code tells why, the one of close() does not
        except subprocess.TimeoutExpired:
            pass
        self.close()
        try:
            self.lines.put_nowait(None)
        except queue.Full:
            pass

    def ended(self):
        """Why the connection is over, once ssh has ended."""
        self.reader.join(3)
        code = self.p.poll()
        if code is None or code < 0:  # stopped from here
            return "no answer from the PC in time"
        return f"{ENDED.get(code, 'connection to the PC lost')} (code {code})"

    def _wait(self, number, end):
        while True:
            try:
                got = self.lines.get(timeout=max(0.01, end - time.monotonic()))
            except queue.Empty:
                self.close()
                raise RuntimeError("clipboard: no answer from the PC in time") from None
            if got is None:
                raise RuntimeError(f"clipboard: {self.ended()}")
            if got[:1] == [number]:  # else: greeting of the shell, late answer
                return got[1:]

    def ready(self):
        with self.lock:
            if self._wait(b"0", time.monotonic() + OPEN_S)[:2] != [b"ready", b"1"]:
                self.close()
                raise RuntimeError("clipboard: helper of another version")

    def call(self, op, text=None):
        """(state, text or None)"""
        with self.lock:
            self.used = time.monotonic()
            self.n += 1
            number = str(self.n).encode()
            line = number + b" " + op.encode() + (b" " + base64.b64encode(text.encode()) if text is not None else b"") + b"\n"
            stuck = threading.Timer(OP_S, self.close)  # a write may block too
            stuck.start()
            try:
                self.p.stdin.write(line)
                self.p.stdin.flush()
                got = self._wait(number, time.monotonic() + OP_S)
            except (OSError, ValueError):
                why = self.ended()
                self.close()
                raise RuntimeError(f"clipboard: {why}") from None
            finally:
                stuck.cancel()
            try:
                return got[0].decode("ascii"), base64.b64decode(got[1]).decode() if len(got) > 1 else None
            except (IndexError, ValueError):
                self.close()
                raise RuntimeError("clipboard: answer not understood") from None

    def close(self):
        try:
            self.p.kill()
            self.p.wait(5)
        except (OSError, subprocess.TimeoutExpired):
            pass


class Clipboard:
    def __init__(self, app, listed):
        self.app, self.listed = app, listed  # listed() -> {machine: host}
        self.links, self.lock = {}, threading.Lock()

    def drop(self, key, link=None):
        """True if it was still there"""
        with self.lock:
            found = self.links.pop(key, None) if link is None or self.links.get(key) is link else None
        link = found or link
        if link:
            link.close()
        return bool(found)

    def reap(self):
        with self.lock:
            old = [(k, x) for k, x in self.links.items() if time.monotonic() - x.used > IDLE_S or x.p.poll() is not None]
        for k, x in old:
            lost = x.p.poll() is not None
            if self.drop(k, x) and lost:
                log(k[0], "connection", x.ended())

    def loop(self):
        while True:
            time.sleep(15)
            self.reap()

    def handle(self, handler):
        """POST clip {machine, session, op, text?} -> {state, text?}. op: open, close, ping, mark, arm, copy, paste. Raw route:
        no message of an error may quote the body. Each failure goes to the journal, with the PC."""
        data = None
        try:
            who = caller(self.app, handler)
            length = int(handler.headers.get("Content-Length") or 0)
            if not 0 < length <= BODY_MAX:
                raise Refused(413, "clipboard: too large")
            try:
                data = json.loads(handler.rfile.read(length))
            except ValueError:
                raise Refused(400, "clipboard: request not understood") from None
            answer = 200, self.do(who, data)
        except Refused as e:
            answer = e.code, {"error": str(e)}
        except (RuntimeError, OSError) as e:
            answer = 503, {"error": str(e) if isinstance(e, RuntimeError) else "clipboard: connection to the PC impossible"}
        except Exception as e:  # noqa: BLE001  (its text could hold the clipboard)
            answer = 500, {"error": f"clipboard: {type(e).__name__}"}
        try:
            state = answer[1].get("state")
            if state not in DONE:
                name, op = (data.get(k) for k in ("machine", "op")) if isinstance(data, dict) else (None, None)
                log(name if isinstance(name, str) and name in self.listed() else None, op if op in (*OPS, "open", "close") else None,
                    answer[1]["error"].removeprefix("clipboard: ") if "error" in answer[1] else FAILED.get(state, "answer not understood"))
        except Exception as e:  # noqa: BLE001  (same reason; the answer must leave)
            log(None, None, type(e).__name__)
        handler._json(*answer)

    def do(self, who, data):
        if not isinstance(data, dict):
            raise Refused(400, "clipboard: request not understood")
        name, session, op, text = (data.get(k) for k in ("machine", "session", "op", "text"))
        host = self.listed().get(name) if isinstance(name, str) else None
        if not host:
            raise Refused(404, "clipboard: not set for this machine")
        if not isinstance(session, str) or not SESSION.fullmatch(session) or op not in (*OPS, "open", "close"):
            raise Refused(400, "clipboard: request not understood")
        if (op == "paste") != (text is not None) or (op == "paste" and not (isinstance(text, str) and 0 < len(text) <= TEXT_MAX)):
            raise Refused(400, "clipboard: request not understood")
        key = (name, session)
        with self.lock:
            link = self.links.get(key)
        if link and link.who != who:
            raise Refused(403, "clipboard: connection of someone else")
        if op == "close":
            self.drop(key)
            return {"state": "ok"}
        if op == "open":
            self.reap()
            if not link:
                with self.lock:
                    if len(self.links) >= LINKS_MAX:
                        raise RuntimeError("clipboard: too many connections")
                    link = self.links[key] = Link(host, who)
                try:
                    link.ready()
                except RuntimeError:
                    self.drop(key, link)
                    raise
            op = "mark"
        elif not link:
            raise Refused(410, "clipboard: connection closed")
        try:
            state, got = link.call(op, text.encode("utf-16", "surrogatepass").decode("utf-16", "replace") if text else None)
        except RuntimeError:
            self.drop(key, link)
            raise
        return {"state": state, **({"text": got} if op == "copy" and state == "text" and got else {})}


def register(api, get):
    def listed():
        cfg = api.dispatch.load_config()
        registry = cfg.get("machines") or {}
        try:
            return {n: registry[n]["host"] for n in machines(get("screen_clipboard", cfg), registry)}
        except ValueError:
            return {}  # not a list

    clip = Clipboard(api.app, listed)
    api.state("screen_clipboard", lambda: list(listed()))
    api.route("POST", f"/api/m/{api.id}/clip", clip.handle, raw=True)
    api.thread(clip.loop)
