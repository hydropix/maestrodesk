"""The Producer's terminal (tmux): screen read, menu closed, message pasted and seen to arrive, keys of a session cleanup; what a stop of
the desk waits for and refuses. web/app.py imports every name of this file again and gives it TRANSCRIPT."""
import contextlib
import datetime as dt
import fcntl
import json
import re
import subprocess
import threading
import time

import server as dispatch  # registry, task reading
import i18n
import tmuxscreen  # noqa: E402  (Claude Code menu left open on the Producer's screen)
from transcript import iso_age
from transcript_text import mid_turn_prompt, same_message

TRANSCRIPT = None  # reading of the Producer's conversation, set by app.py
TMUX = ["tmux", "-L", "maestro"]
TARGET = "maestro"


def tmux_alive():
    try:
        return subprocess.run([*TMUX, "has-session", "-t", TARGET], capture_output=True).returncode == 0
    except FileNotFoundError:  # tmux absent (essai local)
        return False


STARTED_CACHE = {"at": 0.0, "started": 0}


def producer_model(chat):
    """Model shown on the Producer's card: that of its last reply or /model; None when its tmux session was started
    since (restart, maybe on another model): unknown until the next reply, rather than the old one."""
    if not chat["model"]:
        return None
    if time.time() - STARTED_CACHE["at"] > MENU_TTL:
        try:
            r = subprocess.run([*TMUX, "display-message", "-p", "-t", TARGET, "#{session_created}"],
                               capture_output=True, timeout=5)
            started = int(r.stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError, TypeError, AttributeError):  # no tmux: not checked
            started = 0
        STARTED_CACHE.update(at=time.time(), started=started)
    age = iso_age(chat.get("model_ts"))
    return None if age is not None and time.time() - age < STARTED_CACHE["started"] else chat["model"]


MENU_TTL = 3  # s: screen read again at most every 3 s (every browser polls /api/state)
MENU_CACHE = {"at": 0.0, "hint": None}


def pane_menu(fresh=False):
    """Footer of a Claude Code menu left open on the Producer's screen (/mcp, /config, permission dialog…), or None.
    While it is open the Producer receives nothing: banner + "Close the menu" button on the desk."""
    if fresh or time.time() - MENU_CACHE["at"] > MENU_TTL:
        try:
            r = subprocess.run([*TMUX, "capture-pane", "-p", "-t", TARGET], capture_output=True, timeout=5)
            hint = tmuxscreen.menu_hint(r.stdout.decode("utf-8", "replace")) if r.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):  # tmux absent (local test) or stuck
            hint = None
        MENU_CACHE.update(at=time.time(), hint=hint)
    return MENU_CACHE["hint"]


def pane_input():
    """Text typed in the input area of the Producer's screen ("" = empty), None if it cannot be read (menu, dialog,
    tmux absent). Never cached: read just before each key of a session cleanup."""
    try:
        r = subprocess.run([*TMUX, "capture-pane", "-e", "-p", "-t", TARGET], capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return tmuxscreen.input_text(r.stdout.decode("utf-8", "replace")) if r.returncode == 0 else None


def pane_working():
    """Does the Producer's screen show a turn in progress? (events.pane_state reads the same words)"""
    try:
        r = subprocess.run([*TMUX, "capture-pane", "-p", "-t", TARGET], capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return any("esc to interrupt" in ln for ln in r.stdout.decode("utf-8", "replace").splitlines()[-12:])


def close_menu():
    """Escape until the menu is gone (a submenu of /mcp needs several), 6 at most. Under the tmux lock:
    no message pasted in between. Returns the footer still shown (None = closed)."""
    with tmux_lock():
        for _ in range(6):
            if not pane_menu(fresh=True):
                return None
            subprocess.run([*TMUX, "send-keys", "-t", TARGET, "Escape"], check=True)
            time.sleep(0.5)
        return pane_menu(fresh=True)


# ---------- writing to Maestro ----------

SEND_LOCK = threading.Lock()
# Lock shared with maestro-events (same tmux channel): created by this service, opened here read-only
# (flock works on a read-only descriptor, ProtectHome=read-only prevents nothing)
EVENTS_LOCK = dispatch.HOME / "events" / "send.lock"


@contextlib.contextmanager
def tmux_lock():
    with SEND_LOCK:
        try:
            f = EVENTS_LOCK.open("rb")
        except OSError:  # maestro-events never started: nothing to share
            yield
            return
        with f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield


def latest_transcript():
    """Transcript of the current session (the one the desk follows)."""
    TRANSCRIPT.refresh()
    return TRANSCRIPT.path


def is_message(d, text):
    """Transcript entry carrying this Director message (received, queued or absorbed during a turn)."""
    if d.get("type") == "queue-operation" and same_message(str(d.get("content", "")), text):
        return True
    if d.get("type") == "attachment" and same_message(mid_turn_prompt(d), text):
        return True
    msg = d.get("message")
    return d.get("type") == "user" and isinstance(msg, dict) and isinstance(msg.get("content"), str) \
        and same_message(msg["content"], text)


def _entries(data):
    for line in data.splitlines():
        try:
            d = json.loads(line)
        except ValueError:  # not JSON, or not UTF-8
            continue
        if isinstance(d, dict):
            yield d


def received(path, offset, text):
    """Does the message appear in the transcript after `offset` (received, or queued)?"""
    if not path:  # no conversation yet when the message left: the first one creates its transcript
        path, offset = latest_transcript(), 0
    if not path:
        return False
    with path.open("rb") as f:
        f.seek(offset)
        data = f.read()
    return any(is_message(d, text) for d in _entries(data))


def taken(path, offset, text, since):
    """received(), or in a transcript that appeared since the message left (epoch `since`): a session just started, or cleared,
    writes its first message in a new file. That file may begin with older messages: they are not this one."""
    if received(path, offset, text):
        return True
    now = latest_transcript()
    if not path or not now or now == path:
        return False
    first = dt.datetime.fromtimestamp(since - 2, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    return any(is_message(d, text) and str(d.get("timestamp") or first)[:19] >= first for d in _entries(now.read_bytes()))


class NotSent(RuntimeError):
    """Safe failure: nothing was pasted into Maestro's session (the page returns the text to the field)."""


# Service stop (SIGTERM, e.g. deployment): the writes that start or send something (launches) run to the end, reply
# included, before quitting; new ones are refused (NotSent). docs/deploy.md#stop-of-the-services
STOPPING = threading.Event()
INFLIGHT = [0]
INFLIGHT_LOCK = threading.Lock()


@contextlib.contextmanager
def inflight():
    """Around what stop() waits for. Counted first, STOPPING read next by the caller: the reverse of stop()."""
    with INFLIGHT_LOCK:
        INFLIGHT[0] += 1
    try:
        yield
    finally:
        with INFLIGHT_LOCK:
            INFLIGHT[0] -= 1


def launches(path):
    """POST that starts a worker or writes to a session: cut in two, it would leave a worker without its record."""
    return path in ("/api/send", "/api/task/follow-up", "/api/task/dismiss") or path.startswith(("/api/meeting/", "/api/talk/"))


def refuse_if_stopping():
    if STOPPING.is_set():
        raise NotSent(i18n.t("srv.bureau_en_redemarrage_reessaie_dans_quel"))




class InputBusy(NotSent):
    """The input area of the Producer's terminal is not empty, or cannot be read: a cleanup types nothing there."""


def input_busy():
    """Why a cleanup must not type in the Producer's terminal now, or None (input area read, and empty)."""
    line = pane_input()
    return None if line == "" else i18n.t("srv.nettoyage_ecran_illisible") if line is None else \
        i18n.t("srv.nettoyage_texte_dans_le_terminal")


def require_empty_input():
    if why := input_busy():
        raise InputBusy(why)


class Unsettled(RuntimeError):
    """Keys of a cleanup were sent and the input area can no longer be read: _recover settles it later."""


PASTE_MARK = re.compile(r"\[Pasted text #\d+[^\]\n]*\]")  # what Claude Code shows instead of a long paste


def is_text(line, text):
    """Does the input area hold exactly `text` (wrapped by the screen)?"""
    return bool(line) and "".join(line.split()) == "".join(text.split())


def paste_carefully(text, path, offset):
    """send_to_maestro(keep_typed=True), input area read empty: Enter only while the area holds our paste alone."""
    def ours(line):
        return bool(line) and (is_text(line, text) or PASTE_MARK.fullmatch(line) is not None)

    subprocess.run([*TMUX, "load-buffer", "-b", "web", "-"], input=text.encode(), check=True)
    subprocess.run([*TMUX, "paste-buffer", "-p", "-d", "-b", "web", "-t", TARGET], check=True)
    line, since = None, time.time()
    for _ in range(4):
        time.sleep(0.6)
        line = pane_input()
        if ours(line):
            press("Enter")
        elif line and not taken(path, offset, text, since):
            raise RuntimeError(i18n.t("srv.nettoyage_texte_laisse_dans_le_terminal"))
        for _ in range(10):
            time.sleep(0.3)
            if taken(path, offset, text, since):
                return
    line = pane_input()
    if ours(line):
        erase_input(line)
    elif line is None:
        raise Unsettled(i18n.t("srv.nettoyage_ecran_illisible"))
    raise RuntimeError(i18n.t("srv.le_producer_n_a_pas_pris"))


def send_to_maestro(text, keep_typed=False, before=None):
    """Pastes the message into the tmux session (bracketed paste: line breaks
    stay in the message), then Enter. Claude Code queues it if a turn is in progress.
    An Enter arriving too soon after the paste may be ignored: we wait to see the message
    in the transcript, otherwise we press Enter again.
    keep_typed (automatic sends): a text typed in the terminal is neither cleared (InputBusy) nor submitted.
    before(path, offset): last check under the lock, just before the first key; what it raises stops the send."""
    with tmux_lock():
        refuse_if_stopping()
        if not tmux_alive():
            raise NotSent(i18n.t("srv.le_producer_ne_tourne_pas_service"))
        if hint := pane_menu(fresh=True):  # the text would land in the menu (search field of /mcp…)
            raise NotSent(i18n.t("srv.menu_ouvert", hint))
        if keep_typed:
            require_empty_input()
        path = latest_transcript()
        offset = path.stat().st_size if path else 0
        if before:
            before(path, offset)
        if keep_typed:
            return paste_carefully(text, path, offset)
        since = time.time()
        # Clear the input area (leftover of a failed send or of typing) so as not to mix everything up
        subprocess.run([*TMUX, "send-keys", "-t", TARGET, "C-u"], check=True)
        time.sleep(0.2)
        subprocess.run([*TMUX, "load-buffer", "-b", "web", "-"], input=text.encode(), check=True)
        subprocess.run([*TMUX, "paste-buffer", "-p", "-d", "-b", "web", "-t", TARGET], check=True)
        for _ in range(4):
            time.sleep(0.6)
            subprocess.run([*TMUX, "send-keys", "-t", TARGET, "Enter"], check=True)
            for _ in range(10):
                time.sleep(0.3)
                if taken(path, offset, text, since):
                    return
        raise RuntimeError(i18n.t("srv.le_producer_n_a_pas_pris"))


def interrupt_maestro():
    with SEND_LOCK:
        subprocess.run([*TMUX, "send-keys", "-t", TARGET, "Escape"], check=True)
KEY_WAIT = 3       # s for the input area to show what has just been typed (or to become readable)
MENU_DELAY = 0.8   # s before Enter: let the command menu display, otherwise Enter may get lost


def press(*keys):
    subprocess.run([*TMUX, "send-keys", "-t", TARGET, *keys], check=True)


def wait_input(want):
    """Reads the input area until it is `want`, KEY_WAIT s at most; returns the last reading."""
    end = time.monotonic() + KEY_WAIT
    while (line := pane_input()) != want and time.monotonic() < end:
        time.sleep(0.2)
    return line


def erase_input(line):
    """Clears the input area if it still holds exactly `line` (typed by the desk); True if it is empty afterwards."""
    if pane_input() == line:
        press("C-u")
        return wait_input("") == ""
    return False


def submit(cmd, mark, typed, entered):
    """Types a command in an EMPTY input area (InputBusy otherwise) and presses Enter only if the area then holds
    exactly that command: a text typed by somebody at the terminal is neither erased nor sent."""
    wait_input("")
    require_empty_input()
    mark(typed)
    press("-l", cmd)
    line = wait_input(cmd)
    if line == cmd:
        time.sleep(MENU_DELAY)
        mark(entered)
        line = pane_input()
        if line == cmd:
            press("Enter")
            return
    withdraw(cmd)
    raise RuntimeError(i18n.t("srv.nettoyage_texte_laisse_dans_le_terminal") if line else i18n.t("srv.nettoyage_ecran_illisible"))


def withdraw(cmd):
    """Erases our command if it is alone in the input area; Unsettled if nothing can be read there."""
    if not erase_input(cmd) and wait_input("") is None:
        raise Unsettled(i18n.t("srv.nettoyage_ecran_illisible"))
