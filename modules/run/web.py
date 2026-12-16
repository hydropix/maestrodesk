"""Run module: runs a command block of the Producer on a PC, after the Director's confirmation (docs/run.md).

Off by default. The page sends only which block of which Producer message to run; the server reads the command from
the Producer's transcript itself, so a report, a file, a post-it or a script in the page cannot have its own text run.
"""
import ipaddress
import json
import os
import re
import secrets
import signal
import subprocess
import threading
import time
from collections import deque
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..", "dispatch")
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

app = None  # web/app.py (live view of its globals), set by register()
API = None

# Same split as md() in web/static/app.js: the info string of a fence is the rest of its line.
FENCE = re.compile(r"```([^\n]*)\n?")
MARK = re.compile(r"run:([\w.-]{1,40})", re.ASCII)  # whole info string (stripped), e.g. run:pc-studio
CMD_MAX = 2000             # characters of the command (cmd.exe line limit: 8191)
OUT_MAX = 64 * 1024        # bytes of output kept (stdout and stderr together)
TAIL_LOG = 2000            # characters of output written to the journal
TIMEOUT = max(1, min(600, int(os.environ.get("MAESTRO_RUN_TIMEOUT") or 60)))  # s; the variable is for the tests
MAX_AGE = 24 * 3600        # s: a block older than this is refused
RATE_N, RATE_WINDOW = 10, 600
KEEP = 50                  # runs kept in memory (output shown by the desk)
VAR = "MAESTRO_EXEC"       # mark in the remote command line, found by dispatch's stop script
# Tests only: accept a caller on loopback and the auth mode `none` (the real desk refuses both).
ALLOW_LOCAL = os.environ.get("MAESTRO_RUN_TEST_LOCAL") == "1"

LOCK = threading.Lock()
RUNS = {}                  # id -> record (insertion order)
RECENT = deque()           # start times, for the rate limit

TEXTS = {
    "fr": {
        "page": "Exécution refusée : seule la page du bureau ouverte par son adresse Cloudflare Access (https), par une personne connectée, peut lancer une commande.",
        "item": "Message du Producer introuvable (trop ancien pour le fil, ou pas un message du Producer).",
        "old": "Bloc trop ancien (plus de 24 h) : demandez au Producer de le réécrire.",
        "block": "Bloc de commande introuvable dans ce message.",
        "changed": "La commande ou la machine ne correspond plus au message du Producer : rien n'a été lancé.",
        "empty": "Commande vide.",
        "lines": "Une seule ligne par commande.",
        "long": "Commande trop longue ({0} caractères au plus).",
        "machine": "Machine inconnue du registre : {0}.",
        "local": "Exécution refusée sur l'hôte lui-même ({0}).",
        "rate": "Trop d'exécutions : {0} par {1} min au plus.",
        "busy": "Une commande tourne déjà sur {0}.",
        "unknown": "Exécution inconnue.",
    },
    "en": {
        "page": "Run refused: only the desk page opened at its Cloudflare Access address (https), by a signed-in person, can start a command.",
        "item": "Producer message not found (too old for the thread, or not a Producer message).",
        "old": "Block too old (more than 24 h): ask the Producer to write it again.",
        "block": "Command block not found in this message.",
        "changed": "The command or the machine no longer matches the Producer's message: nothing was started.",
        "empty": "Empty command.",
        "lines": "One line per command.",
        "long": "Command too long ({0} characters at most).",
        "machine": "Machine unknown to the registry: {0}.",
        "local": "Run refused on the host itself ({0}).",
        "rate": "Too many runs: {0} per {1} min at most.",
        "busy": "A command is already running on {0}.",
        "unknown": "Unknown run.",
    },
}


def tr(key, *args):
    table = TEXTS.get(i18n.lang()) or TEXTS["en"]
    return (table.get(key) or TEXTS["en"][key]).format(*args)


class RunError(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


# ---------- pure part ----------

def blocks(text):
    """[(machine, command)] of the run:<machine> blocks of a message, in order (index = `n` sent by the page)."""
    parts = FENCE.split(str(text or ""))  # text, info, code, info (closing fence), text, info, code…
    out = []
    for i in range(2, len(parts), 4):
        m = MARK.fullmatch(parts[i - 1].strip())
        if m:
            out.append((m.group(1), re.sub(r"\n$", "", parts[i]).strip()))
    return out


def check_command(command):
    if not command:
        raise RunError(400, tr("empty"))
    if "\n" in command or "\r" in command:
        raise RunError(400, tr("lines"))
    if len(command) > CMD_MAX:
        raise RunError(400, tr("long", CMD_MAX))


def remote_line(machine, rid, command):
    """Command line given to the PC's login shell: the mark first (stop on timeout), then the command."""
    shell = machine.get("shell", "posix")
    if shell == "cmd":
        return f'set "{VAR}={rid}" && {command}'
    if shell == "powershell":
        return f"$env:{VAR}='{rid}'; {command}"
    return f"{VAR}={rid}; export {VAR}; {command}"


def is_local(ip, binds):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return True
    a = getattr(a, "ipv4_mapped", None) or a
    return a.is_loopback or ip in binds or str(a) in binds


# ---------- guards ----------

def caller(handler):
    """Identity of the person who clicked, or RunError 403. A browser page of the desk only: Origin present (equal
    to the Host, checked by app.py), same-origin fetch (browsers send Sec-Fetch-Site on https only, the case of
    Cloudflare Access), no script token, not from the host itself, signed in through Cloudflare Access."""
    h = handler.headers
    ip = handler.client_address[0]
    if not h.get("Origin") or h.get("Sec-Fetch-Site") != "same-origin" or h.get("Authorization"):
        raise RunError(403, tr("page"))
    if not ALLOW_LOCAL and is_local(ip, app.BINDS):
        raise RunError(403, tr("page"))
    who = app.AUTH.identify(ip, h) if app.AUTH is not None else None
    if not identity_ok(who, ALLOW_LOCAL):
        raise RunError(403, tr("page"))
    return who


def identity_ok(who, test_local=False):
    """Only a Cloudflare Access identity (signed JWT, held by the browser). Not `tailscale:<login>`: any PC of the
    tailnet, a worker included, gets the Director's login from `tailscale whois` and can forge the page's headers.
    Not `token`: one shared secret, also held by host tools. Not `none`. Tests: `none` too."""
    who = str(who or "")
    return who.startswith("cloudflare:") or (test_local and who == "none")


def producer_item(item_id):
    for it in app.TRANSCRIPT.snapshot()["items"]:
        if it.get("id") == item_id:
            if it.get("k") == "maestro":
                return it
            break
    raise RunError(404, tr("item"))


def machine_of(name):
    m = (app.dispatch.load_config().get("machines") or {}).get(name)
    if not isinstance(m, dict) or not m.get("host"):
        raise RunError(404, tr("machine", name))
    if m.get("transport") == "local" or m.get("shell") == "local":
        raise RunError(403, tr("local", name))
    return m


# ---------- journal ----------

def journal(entry):
    """Append-only `<data_dir>/run.jsonl` (mode 600; never served nor purged)."""
    API.data_dir.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}, ensure_ascii=False) + "\n"
    fd = os.open(API.data_dir / "run.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)


def close_interrupted():
    """At load: a start without an end (desk restarted during a run) gets an end line `interrupted`."""
    path = API.data_dir / "run.jsonl"
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return
    open_ids = {}
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("ev") == "start":
            open_ids[e.get("id")] = e
        elif e.get("ev") == "end":
            open_ids.pop(e.get("id"), None)
    for rid, e in open_ids.items():
        journal({"ev": "end", "id": rid, "machine": e.get("machine"), "state": "interrupted", "code": None})


# ---------- execution ----------

def public(rec, out=True):
    keys = ("id", "item", "n", "machine", "command", "who", "start", "state", "code", "dur", "truncated", "stop")
    d = {k: rec.get(k) for k in keys}
    if out:
        d["out"] = rec.get("out", "")
    return d


def execute(rec, machine):
    t0 = time.monotonic()
    argv = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", machine["host"],
            remote_line(machine, rec["id"], rec["command"])]
    buf, total = bytearray(), 0
    try:
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             start_new_session=True)
    except OSError as e:
        return finish(rec, "error", None, str(e)[:300], t0, 0)

    def reader():
        nonlocal total
        fd = p.stdout.fileno()
        while True:
            try:
                chunk = os.read(fd, 8192)
            except OSError:
                break
            if not chunk:
                break
            total += len(chunk)
            if len(buf) < OUT_MAX:
                buf.extend(chunk[:OUT_MAX - len(buf)])
                text = buf.decode("utf-8", errors="replace")
                with LOCK:
                    rec["out"] = text
            elif not rec.get("truncated"):
                with LOCK:
                    rec["truncated"] = True

    th = threading.Thread(target=reader, daemon=True)
    th.start()
    stop = None
    try:
        code, state = p.wait(timeout=TIMEOUT), "done"
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.wait()
        code, state = None, "timeout"
        # Killing ssh does not stop the command on a Windows PC: the stop script of dispatch finds it by its mark.
        try:
            stop = app.dispatch.remote_stop(machine, [f"{VAR}={rec['id']}"])
        except Exception as e:  # noqa: BLE001  (reported, never raised in this thread)
            stop = {"error": str(e)[:300]}
    th.join(5)
    p.stdout.close()
    finish(rec, state, code, stop, t0, total)


def finish(rec, state, code, extra, t0, total):
    with LOCK:
        rec.update(state=state, code=code, dur=round(time.monotonic() - t0, 1))
        if state == "error":
            rec["out"] = (rec.get("out") or "") + str(extra or "")
        elif extra is not None:
            rec["stop"] = extra
        out = rec.get("out") or ""
    journal({"ev": "end", "id": rec["id"], "machine": rec["machine"], "state": state, "code": code,
             "dur": rec["dur"], "bytes": total, "stop": rec.get("stop"), "tail": out[-TAIL_LOG:]})


# ---------- routes ----------

def start(data, handler):
    """POST /api/m/run/start {item, n, machine, command}: machine and command are those the page showed in the
    confirmation; they must equal the block read from the transcript, else nothing runs (409)."""
    who = caller(handler)
    item_id = str(data.get("item") or "")
    n = data.get("n")
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        raise RunError(400, tr("block"))
    it = producer_item(item_id)
    age = app.iso_age(it.get("ts"))
    if age is None or age > MAX_AGE:
        raise RunError(410, tr("old"))
    found = blocks(it.get("text"))
    if n >= len(found):
        raise RunError(404, tr("block"))
    name, command = found[n]
    check_command(command)
    if str(data.get("command") or "").strip() != command or str(data.get("machine") or "") != name:
        raise RunError(409, tr("changed"))
    machine = machine_of(name)
    with LOCK:
        now = time.time()
        while RECENT and now - RECENT[0] > RATE_WINDOW:
            RECENT.popleft()
        if len(RECENT) >= RATE_N:
            raise app.Busy(tr("rate", RATE_N, RATE_WINDOW // 60))
        if any(r["state"] == "running" and r["machine"] == name for r in RUNS.values()):
            raise app.Busy(tr("busy", name))
        rid = time.strftime("%y%m%d-%H%M%S-") + secrets.token_hex(3)
        rec = {"id": rid, "item": item_id, "n": n, "machine": name, "command": command, "who": who,
               "start": time.strftime("%Y-%m-%d %H:%M:%S"), "state": "running", "code": None, "dur": None,
               "out": "", "truncated": False}
        RUNS[rid] = rec
        RECENT.append(now)
        for old in [k for k, r in RUNS.items() if r["state"] != "running"][:max(0, len(RUNS) - KEEP)]:
            del RUNS[old]
    journal({"ev": "start", "id": rid, "who": who, "ip": handler.client_address[0], "machine": name,
             "host": machine["host"], "shell": machine.get("shell", "posix"), "command": command, "item": item_id, "n": n})
    threading.Thread(target=execute, args=(rec, machine), daemon=True).start()
    with LOCK:
        return public(rec)


def status(data, handler):
    """GET /api/m/run/status?id=: state, exit code, output (64 kB at most), duration."""
    with LOCK:
        rec = RUNS.get(str(data.get("id") or ""))
        if rec is None:
            raise RunError(404, tr("unknown"))
        return public(rec)


def recent(data, handler):
    """GET /api/m/run/list: the runs kept in memory, without their output (the page re-attaches them to blocks)."""
    with LOCK:
        return {"runs": [public(r, out=False) for r in RUNS.values()], "timeout": TIMEOUT}


def register(api):
    global app, API
    app, API = api.app, api
    close_interrupted()
    api.route("POST", "/api/m/run/start", start, max_body=8192)
    api.route("GET", "/api/m/run/status", status)
    api.route("GET", "/api/m/run/list", recent)
