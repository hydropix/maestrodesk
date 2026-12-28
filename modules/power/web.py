"""Power module: shuts down a Windows PC from its card on the desk, after the Director's confirmation (README.md).

Off by default. The page sends a machine name, never a command. The delay is held here, then `shutdown /s /t 0`: a
delay given to shutdown.exe (`/t` above 0) implies `/f`, which closes applications without saving. Never forced, never
the host, no tool for the agents.
"""
import base64
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.environ.get("DISPATCH_CODE") or os.path.join(_HERE, "..", "..", "dispatch"), os.path.join(_HERE, "..", "..", "web")):
    if _p not in sys.path:
        sys.path.append(_p)
import i18n  # noqa: E402
import person  # noqa: E402  (web/person.py)

app = None  # web/app.py (live view of its globals), set by register()
API = None


def _env(name, default):
    """Durations in seconds; the variables are for the tests."""
    return float(os.environ.get("MAESTRO_POWER_" + name) or default)


DELAY = _env("DELAY", 15)            # between the confirmation and the command: time to cancel
STILL_ON = _env("STILL_ON", 180)     # still answering this long after the command: said on the desk
GIVE_UP = _env("GIVE_UP", 3600)      # no longer followed (an application may hold the shutdown for long)
EVERY = _env("EVERY", 4)             # between two connections to the SSH port
MISSES = 3                           # failed connections in a row = the PC no longer answers
SSH_TIMEOUT = 40
TASKS_READ = 300                     # last tasks read to find those that run on the PC
BACK = _env("BACK", 60)                            # reading of the PC this long after "off": it was started again
KEEP = 900                           # a finished state other than "off" stays on the card this long
SENT = "MAESTRO_POWER_SENT"          # printed on the PC just before the command: the connection did work
# Tests only: accept a caller on loopback, the auth mode `none`, and a "PC" on loopback.
ALLOW_LOCAL = os.environ.get("MAESTRO_POWER_TEST_LOCAL") == "1"

LIVE = ("countdown", "sending", "stopping")
FOLLOWED = ("stopping", "still_on")
# Codes of shutdown.exe (winerror.h)
IN_PROGRESS = 1115                   # a shutdown is already under way: followed like ours
REFUSED = {1190: "scheduled", 1191: "session", 1271: "session", 5: "rights"}

LOCK = threading.Condition()
OPS = {}                             # machine -> last operation

TEXTS = {
    "fr": {
        "page": "Extinction refusée : ouvrez le bureau par son adresse Cloudflare Access (https), en étant connecté.",
        "machine": "{0} ne peut pas être éteint depuis le bureau.",
        "offline": "{0} ne répond pas : déjà éteint ou injoignable.",
        "busy": "Une extinction de {0} est déjà en cours.",
        "changed": "Le travail en cours sur {0} a changé : relisez avant de confirmer.",
        "late": "Trop tard : la commande d'extinction est déjà partie.",
    },
    "en": {
        "page": "Shutdown refused: open the desk at its Cloudflare Access address (https), signed in.",
        "machine": "{0} cannot be shut down from the desk.",
        "offline": "{0} does not answer: already off or unreachable.",
        "busy": "A shutdown of {0} is already under way.",
        "changed": "The work under way on {0} has changed: read again before confirming.",
        "late": "Too late: the shutdown command has already been sent.",
    },
}


def tr(key, *args):
    return (TEXTS.get(i18n.lang()) or TEXTS["en"])[key].format(*args)


class PowerError(Exception):
    def __init__(self, code, text, **extra):
        super().__init__(text)
        self.code, self.extra = code, extra


# ---------- which machines ----------

def eligible(m):
    """Windows PC of the registry reached over SSH, not taken out by `"power_off": false`. Any other value than true
    takes it out too: a typing mistake must not make a machine eligible."""
    return (isinstance(m, dict) and bool(m.get("host")) and m["host"] != "local" and m.get("transport") in (None, "", "ssh")
            and m.get("shell") in ("cmd", "powershell") and m.get("power_off", True) is True)


def own_address(name):
    """True if this name leads to the host itself (an address that can be bound here); None if it is not resolved."""
    try:
        infos = socket.getaddrinfo(name, None, type=socket.SOCK_DGRAM)
    except (OSError, UnicodeError):
        return None
    for family, kind, proto, _, addr in infos:
        try:
            with socket.socket(family, kind, proto) as s:
                s.bind((addr[0], 0, *addr[2:]))
            return True
        except OSError:
            continue
    return False


def machine_of(name):
    m = (app.dispatch.load_config().get("machines") or {}).get(name)
    if not eligible(m):
        raise PowerError(403, tr("machine", name))
    return m


def not_the_host(name, m):
    own = not ALLOW_LOCAL and own_address(app.dispatch.ssh_target(m["host"])[0])
    if own is not False:
        raise PowerError(403, tr("machine", name)) if own else PowerError(409, tr("offline", name))


def busy_on(name):
    """Tasks running and meetings open on this machine: [{id, kind, title, project}]."""
    out = [{"id": t["id"], "kind": "task", "title": t.get("title") or "", "project": t.get("project") or ""}
           for t in app.list_tasks(limit=TASKS_READ, dirs=app.task_dirs()) if t.get("machine") == name and t.get("state") == "running"]
    out += [{"id": m["id"], "kind": "meeting", "title": m.get("subject") or "", "project": m.get("project") or ""}
            for m in app.meeting_rows() if m.get("machine") == name and m.get("state") in ("open", "concluding")]
    return out


# ---------- commands (the only ones this module sends) ----------

def shutdown_line(shell):
    """Full shutdown (no `/hybrid`), at once (`/t 0`: above 0, `/f` is implied), never `/f`."""
    if shell == "powershell":
        return f"'{SENT}'; & \"$env:SystemRoot\\System32\\shutdown.exe\" /s /t 0; exit $LASTEXITCODE"
    return f"echo {SENT}&& %SystemRoot%\\System32\\shutdown.exe /s /t 0"


def blockers_line(seconds):
    """Read-only: applications that asked Windows not to shut down (event 10001 of Winsrv) in the last `seconds`."""
    script = ("$ProgressPreference='SilentlyContinue'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
              "Get-WinEvent -FilterHashtable @{ProviderName='Microsoft-Windows-Winsrv';Id=10001;"
              f"StartTime=(Get-Date).AddSeconds(-{int(seconds)})}} -EA SilentlyContinue | "
              "ForEach-Object { 'APP=' + $_.Properties[0].Value }")
    return "powershell -NoProfile -NonInteractive -EncodedCommand " + base64.b64encode(script.encode("utf-16-le")).decode()


def ssh(m, line):
    """(exit code or None, output)."""
    try:
        r = subprocess.run(["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=5",
                            "-o", "ServerAliveCountMax=3", m["host"], line], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=SSH_TIMEOUT, start_new_session=True)
        return r.returncode, r.stdout.decode("utf-8", errors="replace")
    except subprocess.TimeoutExpired as e:
        return None, (e.stdout or b"").decode("utf-8", errors="replace")
    except OSError as e:
        return None, str(e)


def windows_code(code, out):
    """Code of shutdown.exe. The ssh client only passes on its low byte (1191 arrives as 167): the full one is read
    in the message, "...(1191)", or found among the codes known here."""
    if not code or code < 0 or code == 255:
        return code
    said = [int(n) for n in re.findall(r"\((\d{1,5})\)", out) if int(n) & 255 == code & 255]
    return said[-1] if said else next((k for k in (IN_PROGRESS, *REFUSED) if k & 255 == code & 255), code)


def blockers(m, seconds):
    names = re.findall(r"^APP=([^\r\n]{1,80})", ssh(m, blockers_line(seconds))[1], re.M)
    return sorted({n.strip() for n in names if n.strip()}, key=str.lower)[:6]


# ---------- journal ----------

def journal(ev, op, **more):
    """Append-only `<data_dir>/power.jsonl` (mode 600; never served nor purged)."""
    API.data_dir.mkdir(parents=True, exist_ok=True)
    entry = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "ev": ev, "id": op["id"], "machine": op["machine"], **more}
    fd = os.open(API.data_dir / "power.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, (json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8"))
    finally:
        os.close(fd)


def close_interrupted():
    """At load: an operation without an end (desk restarted meanwhile). Before the command: nothing was sent, the PC
    stays on. After it: no longer followed. Shown on the card if it is recent."""
    try:
        lines = (API.data_dir / "power.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return
    left = {}
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("ev") == "start":
            left[e.get("id")] = {**e, "sent": False}
        elif e.get("ev") == "send" and e.get("id") in left:
            left[e["id"]]["sent"] = True
        elif e.get("ev") == "end":
            left.pop(e.get("id"), None)
    for e in left.values():
        state = "lost" if e["sent"] else "interrupted"
        op = {"id": e["id"], "machine": e["machine"], "state": state, "who": e.get("who"), "since": time.time()}
        journal("end", op, state=state)
        try:
            began = time.mktime(time.strptime(e["at"], "%Y-%m-%d %H:%M:%S"))
        except (KeyError, TypeError, ValueError):
            continue
        if time.time() - began < KEEP:
            OPS[op["machine"]] = op


# ---------- one shutdown ----------

def put(op, state, **more):
    """New state; False if this operation is no longer the one of the machine (another was started)."""
    with LOCK:
        if OPS.get(op["machine"]) is not op:
            return False
        op.update(state=state, since=time.time(), **more)
        LOCK.notify_all()
    return True


def end(op, state, **more):
    put(op, state, **more)
    journal("end", op, state=state, **more)


def run(op):
    try:
        follow(op)
    except Exception as e:  # noqa: BLE001  (reported on the card, never left "under way")
        print(f"module power: {e!r}", file=sys.stderr, flush=True)
        end(op, "failed", detail=type(e).__name__)


def follow(op):
    name = op["machine"]
    with LOCK:
        LOCK.wait_for(lambda: op["state"] != "countdown", timeout=max(0, op["fire"] - time.monotonic()))
        if op["state"] != "countdown":
            return  # cancelled (journal written by cancel)
    # Read again: the registry, and what started during the delay
    try:
        m = machine_of(name)
        not_the_host(name, m)
    except PowerError as e:
        return end(op, "failed", detail=str(e))
    fresh = [b for b in busy_on(name) if b["id"] not in op["seen"]]
    with LOCK:
        if op["state"] != "countdown":
            return
        if not fresh:
            op.update(state="sending", since=time.time())
    if fresh:
        return end(op, "new_work", busy=fresh)
    journal("send", op, host=m["host"], command=shutdown_line(m["shell"]))
    t0 = time.monotonic()
    code, out = ssh(m, shutdown_line(m["shell"]))
    sent = SENT in out
    if not sent:
        return end(op, "failed", code=code, detail=out.strip()[-300:])
    code = windows_code(code, out)
    # The connection may be cut by the shutdown itself (255, or no answer): only the PC can tell
    if code not in (0, 255, None, IN_PROGRESS):
        return end(op, "refused", code=code, why=REFUSED.get(code, ""), detail=out.replace(SENT, "").strip()[-300:])
    if not put(op, "stopping"):
        return journal("end", op, state="replaced")
    misses = 0
    while time.monotonic() - t0 < GIVE_UP:
        misses = 0 if app.dispatch.tcp_reachable(m["host"]) else misses + 1
        if misses >= MISSES:
            return end(op, "off", after=round(time.monotonic() - t0))
        if OPS.get(name) is not op:
            return journal("end", op, state="replaced")
        if op["state"] == "stopping" and not misses and time.monotonic() - t0 > STILL_ON:
            apps = blockers(m, time.monotonic() - t0 + 5)
            put(op, "still_on", apps=apps)
            journal("still_on", op, apps=apps)
        time.sleep(EVERY)
    end(op, "given_up", apps=op.get("apps") or [])


# ---------- what the desk shows ----------

def public(op):
    d = {k: op.get(k) for k in ("id", "machine", "state", "since", "code", "why", "detail", "apps", "busy")}
    if op["state"] == "countdown":
        d["left"] = max(0, round(op["fire"] - time.monotonic(), 1))
    return d


def forget():
    """Drops the finished states that are no longer true or useful: the PC was started again, or some time has passed."""
    for name, op in list(OPS.items()):
        if op["state"] in LIVE + FOLLOWED:
            continue
        age = time.time() - op["since"]
        info = app.dispatch.metrics_of(name) or {} if op["state"] == "off" else {}
        back = not info.get("offline") and (info.get("at") or 0) > op["since"] + BACK
        if back if op["state"] == "off" else age > KEEP:
            del OPS[name]


def state():
    """Key `power` of /api/state: machines that have the button, and operations (without the seconds left)."""
    with LOCK:
        forget()
        ops = {n: {k: op.get(k) for k in ("id", "state", "since", "apps", "why")} for n, op in OPS.items()}
    return {"machines": [n for n, m in (app.dispatch.load_config().get("machines") or {}).items() if eligible(m)], "ops": ops}


# ---------- routes ----------

def allowed(handler):
    who = person.caller(app, handler, ALLOW_LOCAL)
    if who is None:
        raise PowerError(403, tr("page"))
    return who


def target(data):
    name = str(data.get("machine") or "")
    return name, machine_of(name)


def check(data, handler):
    """POST check {machine}: what the confirmation must say. Changes nothing."""
    allowed(handler)
    name, m = target(data)
    not_the_host(name, m)
    return {"machine": name, "busy": busy_on(name), "delay": DELAY}


def start(data, handler):
    """POST start {machine, seen: [ids]}: `seen` = tasks and meetings shown by the confirmation. Any other one: 409."""
    who = allowed(handler)
    name, m = target(data)
    not_the_host(name, m)
    seen = {str(x) for x in data.get("seen") or []} if isinstance(data.get("seen"), list) else set()
    busy = busy_on(name)
    if any(b["id"] not in seen for b in busy):
        raise PowerError(409, tr("changed", name), busy=busy)
    if not app.dispatch.tcp_reachable(m["host"]):
        raise PowerError(409, tr("offline", name))
    with LOCK:
        if name in OPS and OPS[name]["state"] in LIVE:
            raise PowerError(409, tr("busy", name))
        op = {"id": time.strftime("%y%m%d-%H%M%S-") + secrets.token_hex(3), "machine": name, "who": who, "seen": seen,
              "state": "countdown", "since": time.time(), "fire": time.monotonic() + DELAY}
        journal("start", op, who=who, ip=handler.client_address[0], delay=DELAY, busy=[b["id"] for b in busy])
        OPS[name] = op
        res = public(op)
    threading.Thread(target=run, args=(op,), daemon=True, name="power-" + name).start()
    return res


def cancel(data, handler):
    """POST cancel {id}: until the command is sent."""
    who = allowed(handler)
    with LOCK:
        op = next((o for o in OPS.values() if o["id"] == data.get("id")), None)
        if op is None or op["state"] != "countdown":
            raise PowerError(409, tr("late"))
        op.update(state="cancelled", since=time.time())
        LOCK.notify_all()
        res = public(op)
    journal("end", op, state="cancelled", who=who)
    return res


def status(data, handler):
    """GET status?machine=: last operation of the machine, with the seconds left before the command."""
    with LOCK:
        op = OPS.get(str(data.get("machine") or ""))
        return {"op": public(op) if op else None}


def register(api):
    global app, API
    app, API = api.app, api
    close_interrupted()
    api.state("power", state)
    api.route("POST", "/api/m/power/check", check, max_body=4096)
    api.route("POST", "/api/m/power/start", start, max_body=65536)
    api.route("POST", "/api/m/power/cancel", cancel, max_body=4096)
    api.route("GET", "/api/m/power/status", status)
