#!/usr/bin/env python3
"""Maestro web interface: the "desk", served by the host on the tailnet only.

Reads without modifying:
  - Maestro's conversation (Claude Code JSONL transcript);
  - the registry and the tasks of the dispatch server (~/.dispatch);
  - ~/.dispatch/health.json (daily check) and the login expiry date;
  - ~/maestro/open-loops.json (pending decisions, kept by Maestro) and ~/.dispatch/loops-reminder.json;
  - Maestro's memory (~/.claude/projects/-home-maestro-maestro/memory/*.md) and ~/maestro/CLAUDE.md.
Writes only into the conversation, as if typed on the keyboard: the message is pasted into Maestro's
tmux session. So it is the same conversation as on claude.ai and the mobile app.
Exceptions, from a task window: "Where are you at?" (read-only Haiku, nothing is written)
and direct message to the worker (dispatch follow_up: new task in ~/.dispatch/tasks, marked direct);
Director attachments, saved in ~/.dispatch/uploads then cited by path in the message.

No dependency outside the standard library; reuses dispatch/server.py (dispatch venv).
"""
import contextlib
import email.utils
import datetime as dt
import fcntl
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOME = Path.home()
# dispatch next to web/ (~/web and ~/dispatch once deployed, the checkout in tests), never the HOME of the caller
sys.path.insert(0, os.environ.get("DISPATCH_CODE") or str(Path(__file__).resolve().parent.parent / "dispatch"))
import server as dispatch  # noqa: E402  (registry, task reading)
import guard  # noqa: E402  (dispatch/guard.py)
import files  # noqa: E402  (files produced by the tasks)
import open_loops  # noqa: E402  (registry of pending decisions, written by Maestro)
import webpush  # noqa: E402  (Web Push notifications to subscribed devices)
import uploads  # noqa: E402  (attachments pasted into the input area)
import layout  # noqa: E402  (desk layout, shared between browsers)
import boxes  # noqa: E402  (the Director's card boxes, shared across PCs, merged operation by operation)
import postits  # noqa: E402  (post-its of the desk, written by the Director or the Producer: docs/postits.md)
import cards  # noqa: E402  (decision cards: options, pictures and defects, docs/decision-card.md)
import mindmaps  # noqa: E402  (mind maps of the desk, the Producer only proposes changes: docs/mindmap.md)
import desk  # noqa: E402  (queue of the Producer's commands: show / close a window)
import answer_queue  # noqa: E402  (their answers, waiting for the end of the Producer's turn: answer-queue.json)
import answered  # noqa: E402  (decisions answered, shared by every browser: answered.json)
import todo  # noqa: E402  (steps of the things to do ticked by the Director, shared by every browser: todo.json)
import fiches  # noqa: E402  (card identity: a document delivered several times = a single card)
import memlog  # noqa: E402  (memory record of this service, docs/architecture.md#memory-record)
import journal  # noqa: E402  (consolidated journal: view computed at read time from the traces, re-read live)
import chats  # noqa: E402  (free discussions: disposable isolated sessions on the host)
import modules  # noqa: E402  (optional modules: discovery, activation; dispatch/modules.py)
import modhost  # noqa: E402  (desk side of the modules: routes, state keys, send notes; web/modhost.py)
import auth  # noqa: E402  (desk authentication: none on loopback, token, cloudflare-access, tailscale)
import update_check  # noqa: E402  (update indicator: newer engine on GitHub, docs/update-check.md)
import tmuxscreen  # noqa: E402  (Claude Code menu left open on the Producer's screen)
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402
from page import (STATIC, _I18N_SLOT, _LOCALES, _PAGE_CACHE, _PLACEHOLDER, _page_escape, page_texts,  # noqa: E402,F401
                  render_page)
from task_titles import (DIRECT_SUFFIX, OLD_DIRECT_SUFFIXES, PREAMBLE, QUOTE, TASK_SPLIT, TITLE_MAX, TITLES,  # noqa: E402,F401
                         USER_ALIASES, USER_LABEL, USER_QUOTE, USER_TITLE, _NAMES_ALT, _TITLE_ALT, _clean, _persona_alt,
                         _sentences, _shorten, guess_title, task_title)
from machines_view import (CONFIG_LOCK, PLACE_RE, QUOTAS, QuotaScan, machines, quotas, read_json,  # noqa: E402,F401
                           rename_machine)
import task_view  # noqa: E402  (tasks as the desk shows them)
from task_view import (ACTIVITY_TAIL, MACHINE_HIST, TOOL_ARG, _DIR_INFO, _OLD_ROWS, _answers, _dir_info, _old_row,  # noqa: E402,F401
                       _sig, _tool_line, activity, dismissed_of, list_tasks, older_tasks, question_of, quota_info,
                       slips_view, task_detail, task_dirs, task_file, task_row, unreachable_cause, usage_view)
import task_talk  # noqa: E402  (talking to a task from its window)
from task_talk import (ASKED, ASKING, ASK_ARGS, ASK_CONTEXT, ASK_COOLDOWN, ASK_DEFAULT, ASK_LOCK, ASK_PARALLEL,  # noqa: E402,F401
                       ASK_PROMPT, ASK_QUESTION_MAX, ASK_SYSTEM, ASK_TAIL, CLAUDE, COPYING, COPYING_LOCK, COPY_WAIT,
                       Busy, FOLLOW_LOCK, FOLLOW_STATES, TASK_ID, WORKER_ATTACH_MAX, _event_lines, ask_context, ask_task,
                       direct_follow_up, dismiss_task, maestro_token_fresh, task_file_wait, with_lines,
                       worker_attachments)
import registry_view  # noqa: E402  (registry, memory, journal and deadlines)
from registry_view import (INSTRUCTIONS, JOURNAL_SRC, LOOPS_TEXT_MAX, LOOP_FIELDS, MEMORY_FILES_MAX, MEMORY_ORDER,  # noqa: E402,F401
                           MEMORY_TEXT_MAX, _CURVE, _HIST, _JOURNAL, _JOURNAL_LOCK, agenda_now, armed_loops,
                           decision_answered, journal_director, journal_obj, loop_histories, loop_image, maestro_expiry,
                           maestro_memory, memory_curve, memory_rank, open_loop, pending_decisions, read_doc, todo_step)
import transcript  # noqa: E402  (reading of the Producer's conversation)
from transcript import CHAT_LIMIT, COMPACT_DROP, Transcript, iso_age, iso_epoch  # noqa: E402,F401
from transcript_text import (COMPACT_PREFIX, EVENT_TAGS, FIX_NOTE, HANDOFF_TAG, HANDOFF_TAGS, HIDDEN, INTERRUPTED,  # noqa: E402,F401
                             LAUNCHED, MEETING_ID, MEETING_TAGS, MODEL_SET, NOISE, NOT_USER_TAGS, PASTED, QUEUED,
                             RC_URL, REFUSAL_WRAP, SAY, SAY_MAX, SLIPPED, SUGGEST, SUGGEST_MAX, WHERE, derived_from,
                             mid_turn_prompt, model_set, same_message, split_say, split_suggestion, tech_kind,
                             unpaste, _flatten)

FILE_CACHE = files.Cache(dispatch.HOME / "files")
CARDS = cards.Cards(dispatch, FILE_CACHE)
# Card identity: canonical key of a document = its first delivery
DOCS = fiches.Docs(dispatch.TASKS, dispatch.read_meta, dispatch.read_output)
UPLOADS = uploads.Store(dispatch.HOME / "uploads")
# ~/.dispatch/web (ReadWritePaths of the service); fall back to ~/.dispatch/files while the installed unit does not allow it
LAYOUT = layout.Store(os.environ.get(
    "MAESTRO_LAYOUT_FILE", f"{dispatch.HOME / 'web' / 'layout.json'}:{dispatch.HOME / 'files' / 'layout.json'}"),
    fix=lambda lay: fiches.fix_layout(lay, DOCS.canon))
# Director's boxes: boxes.json next to layout.json; filed files copied into
# web/boxfiles, fall back to files/boxfiles (skipped by the cache purge: files.KEEP_DIR)
KEEP = boxes.Keep([p.parent / files.KEEP_DIR for p in LAYOUT.paths],
                  fetch_task=lambda task, n: task_file(task, str(n), kept=False)[1],
                  fetch_upload=lambda rel: upload_local(rel)[0])


def upload_local(rel):
    """Director attachment ("date/name") or host file cited by Maestro ("h:<relative>" under
    ~/.dispatch/files, read-only) -> (path, entry); UploadError otherwise."""
    if str(rel).startswith("h:"):
        try:
            return files.home_local(rel, FILE_CACHE.root)
        except files.FileError as e:
            raise uploads.UploadError(e.code, str(e))
    return UPLOADS.local(rel)
# Free discussions: the Director's attachments copied into the session folder
TALKS = chats.Chats(dispatch, upload_local=lambda rel: upload_local(rel))
KEEP_RUN = {"busy": False, "again": None, "gen": None}
KEEP_LOCK = threading.Lock()


def keep_sync(kept):
    """Copy of the filed files, in a thread (SSH copy possible); one at a time, the last state wins.
    Document: all its versions (fiches.Docs.kept_keys)."""
    KEEP_RUN["gen"] = DOCS.gen
    try:
        kept = {k: it for key, it in kept.items() for k in DOCS.kept_keys(key)}
    except Exception:  # noqa: BLE001  (unreadable index: keys as they are)
        pass
    with KEEP_LOCK:
        if KEEP_RUN["busy"]:
            KEEP_RUN["again"] = kept
            return
        KEEP_RUN["busy"] = True

    def run(k):
        while True:
            try:
                trusted = BOXES.trusted()
                if not trusted:  # boxes.json unreadable: delete nothing (copies = sometimes the last version)
                    print(i18n.t("srv.boites_copies_gardees", BOXES.doubt), file=sys.stderr, flush=True)
                KEEP.sync(k, prune=trusted)
            except Exception as e:  # noqa: BLE001  (never stop the service for a copy)
                print(i18n.t("srv.boites_copie_des_fichiers_ranges_en", repr(e)), file=sys.stderr, flush=True)
            with KEEP_LOCK:
                k, KEEP_RUN["again"] = KEEP_RUN["again"], None
                if k is None:
                    KEEP_RUN["busy"] = False
                    return
    threading.Thread(target=run, args=(kept,), daemon=True).start()


# Producer's commands to the desk (docs/desk-tools.md): desk.json next to layout.json
DESK = desk.Store.beside(LAYOUT.paths)
# Decisions answered by the Director (same mark on PC and phone, until the Producer closes or rewrites them)
ANSWERED = answered.Store.beside(LAYOUT.paths)
# Their answers, handed to the Producer one per turn (docs/answer-queue.md)
ANSWERS = answer_queue.Queue.beside(LAYOUT.paths)
# Steps of the things to do (registry `kind: "action"`) ticked by the Director, the same on PC and phone
TODO = todo.Store.beside(LAYOUT.paths)
BOXES = boxes.Store.beside(LAYOUT.paths, on_change=keep_sync, canon=DOCS.canon, fix=lambda d: fiches.fix_boxes(d, DOCS.canon))
# Post-its (« pense-bêtes »): postits.json next to layout.json, operations under the lock (docs/postits.md)
POSTITS = postits.Store.beside(LAYOUT.paths)
# Mind maps: mindmaps.json next to layout.json, a map saved whole, the Producer's proposals apart (docs/mindmap.md)
MINDMAPS = mindmaps.Store.beside(LAYOUT.paths)
# Update indicator: engine.json written by `maestro engine --install`, GitHub answer cached in update.json next to layout.json
UPDATE = update_check.Checker(dispatch.HOME / "engine.json", [p.with_name("update.json") for p in LAYOUT.paths],
                              hours=lambda: dispatch.settings.get("update_check_hours"))


def boxes_get():
    """Director's boxes; file card: kept = copy kept on the host (otherwise the original, if it still exists)."""
    res = BOXES.get()
    for b in res["boxes"]:
        for x in b["items"]:
            if x["key"].startswith("f:"):
                _, task, n = (DOCS.kept_keys(x["key"])[-1]).split(":")  # last version
                x["kept"] = bool(KEEP.task_file(task, n))
            elif x["key"].startswith("u:"):
                x["kept"] = bool(KEEP.upload(x["key"][2:]))
    return res


TRANSCRIPTS = Path(os.environ.get("MAESTRO_TRANSCRIPTS", HOME / ".claude/projects/-home-maestro-maestro"))
MEMORY_DIR = Path(os.environ.get("MAESTRO_MEMORY", TRANSCRIPTS / "memory"))
# Listen addresses, comma-separated (e.g. Tailscale IP + gateway of the Docker network
# through which the Cloudflare tunnel arrives)
BINDS = [b.strip() for b in os.environ.get("MAESTRO_WEB_BIND", "127.0.0.1").split(",") if b.strip()]
PORT = int(os.environ.get("MAESTRO_WEB_PORT", "8740"))
# Names under which the page is opened (protection against DNS rebinding)
HOSTS = {h.strip() for h in os.environ.get("MAESTRO_WEB_HOSTS", "").split(",") if h.strip()}
HOSTS |= {f"{b}:{PORT}" for b in BINDS} | {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}
# Who may open the desk (web/auth.py, setting web_auth); a bad setting stops main() before listening
ALLOW_OPEN = "--insecure-no-auth" in sys.argv[1:] or os.environ.get("MAESTRO_WEB_INSECURE_NO_AUTH") == "1"
try:
    AUTH, AUTH_ERROR = auth.Auth.from_settings(
        dispatch.settings, BINDS, [dispatch.HOME / "web" / "session.key", dispatch.HOME / "files" / "session.key"],
        allow_open=ALLOW_OPEN), None
except auth.AuthConfigError as e:
    AUTH, AUTH_ERROR = None, e
TMUX = ["tmux", "-L", "maestro"]
TARGET = "maestro"
MAX_MESSAGE = 20_000

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/desk-dom.js": ("desk-dom.js", "text/javascript; charset=utf-8"),
    "/i18n.js": ("i18n.js", "text/javascript; charset=utf-8"),  # texts of the page, rendered (render_page)
    "/seuils.js": ("seuils.js", "text/javascript; charset=utf-8"),
    "/lod.js": ("lod.js", "text/javascript; charset=utf-8"),
    "/mindmap.js": ("mindmap.js", "text/javascript; charset=utf-8"),
    "/mindmap-ui.js": ("mindmap-ui.js", "text/javascript; charset=utf-8"),
    "/decision-view.js": ("decision-view.js", "text/javascript; charset=utf-8"),
    "/phone-menu.js": ("phone-menu.js", "text/javascript; charset=utf-8"),
    "/morph.js": ("morph.js", "text/javascript; charset=utf-8"),
    "/pc-gauges.js": ("pc-gauges.js", "text/javascript; charset=utf-8"),
    "/desk-md.js": ("desk-md.js", "text/javascript; charset=utf-8"),
    "/decision-parse.js": ("decision-parse.js", "text/javascript; charset=utf-8"),
    "/desk-media.js": ("desk-media.js", "text/javascript; charset=utf-8"),
    "/desk-ui.js": ("desk-ui.js", "text/javascript; charset=utf-8"),
    "/win-journal.js": ("win-journal.js", "text/javascript; charset=utf-8"),
    "/win-memory.js": ("win-memory.js", "text/javascript; charset=utf-8"),
    "/win-update.js": ("win-update.js", "text/javascript; charset=utf-8"),
    "/win-postits.js": ("win-postits.js", "text/javascript; charset=utf-8"),
    "/win-talk.js": ("win-talk.js", "text/javascript; charset=utf-8"),
    "/win-aside.js": ("win-aside.js", "text/javascript; charset=utf-8"),
    "/win-task.js": ("win-task.js", "text/javascript; charset=utf-8"),
    "/win-meeting.js": ("win-meeting.js", "text/javascript; charset=utf-8"),
    "/layout.js": ("layout.js", "text/javascript; charset=utf-8"),
    "/theme.js": ("theme.js", "text/javascript; charset=utf-8"),
    "/logo.js": ("logo.js", "text/javascript; charset=utf-8"),
    "/horloge.js": ("horloge.js", "text/javascript; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/phone-menu.css": ("phone-menu.css", "text/css; charset=utf-8"),
    "/logo.svg": ("logo.svg", "image/svg+xml"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    # Embedded OFL fonts (latin subset, variable weight): no request to a third party
    "/fonts.css": ("fonts.css", "text/css; charset=utf-8"),
    "/inter.woff2": ("inter.woff2", "font/woff2"),
    "/jetbrains-mono.woff2": ("jetbrains-mono.woff2", "font/woff2"),
    "/space-grotesk.woff2": ("space-grotesk.woff2", "font/woff2"),
}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "font-src 'self'; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; "
       "base-uri 'none'; form-action 'none'")


# ---------- conversation ----------

AUTO_IDLE2 = int(os.environ.get("MAESTRO_RESET_IDLE2", "3000"))          # s without a Director message (before the cache expires, 1 h)
AUTO_FACTOR = float(os.environ.get("MAESTRO_RESET_FACTOR", "40"))        # 10 min threshold = B + sqrt(factor*B*g): rewriting B costs about 2x, re-reading from cache about 0.1x
AUTO_MARGIN = int(os.environ.get("MAESTRO_RESET_MARGIN", "10000"))       # seuil 50 min = B + marge
BASE_DEFAULT = int(os.environ.get("MAESTRO_RESET_BASE", "45000"))        # B inconnu
GROWTH_DEFAULT = int(os.environ.get("MAESTRO_RESET_GROWTH", "600"))      # g inconnu
GROWTH_MIN, GROWTH_MAX = 300, 1500                                       # bounds of g


def auto_thresholds(base, context, calls):
    """(B, g, 10 min threshold, 50 min threshold): B = context of the session's 1st call, g = average growth per call
    ((context - B) / calls, bounded), 10 min threshold = B + sqrt(factor*B*g), 50 min threshold = B + margin."""
    b = base or BASE_DEFAULT
    g = (context - b) / calls if base and calls > 1 and context and context > b else GROWTH_DEFAULT
    g = min(GROWTH_MAX, max(GROWTH_MIN, g))
    return b, g, round(b + (AUTO_FACTOR * b * g) ** 0.5), b + AUTO_MARGIN


transcript.TRANSCRIPTS = TRANSCRIPTS
TRANSCRIPT = Transcript()
# What the files taken out of this one need and that only exists here
task_view.DOCS, task_view.KEEP, task_view.FILE_CACHE = DOCS, KEEP, FILE_CACHE
task_talk.UPLOADS, task_talk.MAX_MESSAGE = UPLOADS, MAX_MESSAGE
registry_view.ANSWERED, registry_view.TODO, registry_view.FILE_CACHE = ANSWERED, TODO, FILE_CACHE
registry_view.TRANSCRIPTS, registry_view.MEMORY_DIR, registry_view.upload_local = TRANSCRIPTS, MEMORY_DIR, upload_local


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


def state():
    dirs = task_dirs()
    tasks = doc_ids(list_tasks(dirs=dirs))
    loops = pending_decisions()
    ANSWERED.annotate(loops, tasks)
    TODO.annotate(loops)
    CARDS.annotate(loops, tasks)
    mach, checked, maestro_quota = machines(tasks)
    chat = TRANSCRIPT.snapshot()
    thr = auto_thresholds(chat.get("base"), chat["context"], chat.get("calls") or 0)
    session = {"context": chat["context"], "window": CONTEXT_WINDOW, "auto_context": thr[2], "auto_high": AUTO_HIGH,
               "auto_idle": AUTO_IDLE, "auto_context2": thr[3], "auto_idle2": AUTO_IDLE2,
               "base": thr[0], "growth": round(thr[1]), **RESET.public()}
    online = tmux_alive()
    return {"now": time.time(), "online": online, "menu": pane_menu() if online else None, "busy": chat["busy"], "model": producer_model(chat), "rc_url": chat["rc_url"],
            "session": session,
            "boxes_rev": BOXES.rev(), "postits_rev": POSTITS.rev(), "mindmaps_rev": MINDMAPS.rev(), "layout_at": LAYOUT.ats(),
            "public_url": dispatch.settings.get("public_url"), **MODULES.values("state"),
            "maestro_expires": maestro_expiry(), "maestro_quota": maestro_quota, "health_checked": checked,
            "chat": slip_cards(cited_files(ANSWERS.chat(chat["items"]), tasks)), "tasks": tasks, "older": doc_ids(older_tasks(tasks, dirs)), "machines": mach, "open_loops": loops,
            "meetings": meeting_rows(), "meeting_extra": True,  # managed associated projects (app.js: controls shown)
            "meeting_archive": True,  # managed meeting archives ("Archive" button shown)
            "desk": DESK.public(),  # Producer commands (show / close): read and claimed by the browser
            "journal": True,  # /api/journal served ("Journal" button shown)
            "talks": talk_rows(), "talk": TALKS.ready()}  # free discussions ("Discussions" button shown)


def doc_ids(rows):
    """Task files: + doc (canonical card key) and vers (versions). Done at
    each reading (the rows of old tasks are kept in cache, their versions may change).
    Index changed while documents are filed: copies of the reviewed versions."""
    rows = [{**r, "files": DOCS.annotate(r["id"], r.get("files") or [])} if r.get("files") else r for r in rows]
    if KEEP_RUN["gen"] != DOCS.gen:
        keep_sync(BOXES.files())
    return rows


def slip_cards(items):
    """Chat cards of follow_ups injected into a running task (Transcript: `slip` = target task): the full text
    (`msg`) and the message state (slips_view: pending | read | late | sent | dropped, read_at, sent_to) under
    `slip_st`; the full text is kept only on these cards. Copies: the transcript cache is not touched."""
    seen, res = {}, []
    for it in items:
        if "msg" in it and not it.get("slip"):
            it = {k: v for k, v in it.items() if k != "msg"}
        elif it.get("slip"):
            tid = it["slip"]
            if tid not in seen:
                d = dispatch.TASKS / re.sub(r"[^\w-]", "_", tid)
                try:
                    seen[tid] = slips_view(d, dispatch.read_meta(d)) if (d / "meta.json").exists() else []
                except Exception:  # noqa: BLE001 — unreadable trace: card without state
                    seen[tid] = []
            same = [s for s in seen[tid] if s.get("text") == it["msg"]]  # same text injected twice: the closest in time
            age = iso_age(it.get("ts"))
            when = time.time() - age if age is not None else None
            s = min(same, key=lambda s: abs((s.get("at") or 0) - when)) if same and when else (same or [None])[-1]
            it = {**it, "slip_st": {k: s.get(k) for k in ("state", "read_at", "sent_to")} if s else None}
        res.append(it)
    return res


def cited_files(items, tasks):
    """Maestro messages that copy a FICHIER: line from a report: we attach the
    task's file (designated by task + index, like task attachments); a document
    written by Maestro under ~/.dispatch/files is attached by "h:<relative>" (served by /api/upload, read-only)."""
    known = {}
    for t in reversed(tasks):  # the most recent wins if two tasks cite the same path
        for f in t["files"]:
            known[f["path"].lower()] = {**f, "task": t["id"], "machine": t["machine"]}
    res = []
    for it in items:
        if it["k"] == "user" and any(f in it["text"] for f in i18n.forms("attachment")):
            found = [{**f, "inline": f["ext"] in files.INLINE} for f in UPLOADS.cited(it["text"])]
            if found:
                it = {**it, "uploads": found}
        if it["k"] == "maestro":
            found = []
            for f in files.extract(it["text"], opens=True):
                show = {"open": True} if f.get("open") else {}  # OUVRIR: line: the desk opens it once (autoDocs)
                if f["path"].lower() in known:
                    found.append({**known[f["path"].lower()], **show})
                elif rel := files.home_rel(f["path"], FILE_CACHE.root):  # written by Maestro under ~/.dispatch/files
                    found.append({**files.home_entry(rel, FILE_CACHE.root), **show})
            if found:
                it = {**it, "files": found}
        res.append(it)
    return res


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
        except json.JSONDecodeError:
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


SEEN_TAIL = 4 << 20  # bytes re-read at the end of the transcript for /api/send/check


def seen_since(text, age):
    """Did the message arrive in the transcript within the last `age` s (+ 10 s margin)? For a send whose
    reply got lost (desk restarted during the send, 503 although it arrives late).
    Age given by the page: no comparison between the phone's clock and the host's."""
    text = guard.mark(text, None)  # as sent: a tag typed by the user is defused (docs/guards.md)
    if ANSWERS.holds(lambda x: same_message(x, text)):
        return True
    path = latest_transcript()
    if not path:
        return False
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=min(max(age, 0), 3600) + 10)).strftime("%Y-%m-%dT%H:%M:%S")
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - SEEN_TAIL))
        data = f.read()
    return any(str(d.get("timestamp", ""))[:19] >= since and is_message(d, text) for d in _entries(data))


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


task_talk.refuse_if_stopping = refuse_if_stopping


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
    line = None
    for _ in range(4):
        time.sleep(0.6)
        line = pane_input()
        if ours(line):
            press("Enter")
        elif line and not received(path, offset, text):
            raise RuntimeError(i18n.t("srv.nettoyage_texte_laisse_dans_le_terminal"))
        for _ in range(10):
            time.sleep(0.3)
            if received(path, offset, text):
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
                if received(path, offset, text):
                    return
        raise RuntimeError(i18n.t("srv.le_producer_n_a_pas_pris"))


class AnswerPort:
    """What the queue of answers (answer_queue.py) reads and does in the Producer's session."""

    @staticmethod
    def hold():
        """Nothing may be typed, however long it lasts. A cleanup only `pending` waits for the answers instead."""
        return not tmux_alive() or bool(pane_menu(fresh=True)) or bool(RESET.recovering) \
            or RESET.step in ("handoff", "clearing") or RESET.phase is not None

    @staticmethod
    def busy():
        """A turn is in progress (transcript or screen), or the input area is not empty."""
        chat = TRANSCRIPT.snapshot()
        return bool(chat["busy"] or chat["queued"] or pane_working() or input_busy())

    @staticmethod
    def arrived(attempt, text):
        """Did an attempt reach the Producer: in the transcript of that moment, or in one written since (/clear)?"""
        old = Path(attempt["path"]) if attempt["path"] else None
        if old and old.exists() and received(old, attempt["offset"], text):
            return True
        since = utc_iso(attempt["first"])[:19]
        return any(str(d.get("timestamp", ""))[:19] >= since and is_message(d, text)
                   for p in TRANSCRIPTS.glob("*.jsonl") if p != old and p.stat().st_mtime >= attempt["first"]
                   for d in _entries(p.read_bytes()))

    @staticmethod
    def withdraw(text):
        """Erases our own paste left without its Enter; False = screen unreadable, look again."""
        with tmux_lock():
            line = pane_input()
            return line is not None and (not (is_text(line, text) or PASTE_MARK.fullmatch(line)) or erase_input(line))

    @staticmethod
    def send(text, before, force):
        send_to_maestro(text, keep_typed=not force, before=before)


def queue_answer(text):
    try:
        ANSWERS.add(text, unpaste(text))
    except OSError as e:
        raise NotSent(str(e)) from e


def hand_over(text, data):
    """Message of /api/send: at once, except the answer to a decision card (`answer`), which waits for its turn."""
    if data.get("answer") is True:
        queue_answer(text)
    else:
        send_to_maestro(text)


def answers_loop():
    while True:
        with inflight():
            if STOPPING.is_set():
                return
            try:
                ANSWERS.tick(AnswerPort)
            except Exception as e:  # noqa: BLE001  (the loop must never die)
                print(f"answer queue: {e!r}", flush=True)
        time.sleep(1)


def interrupt_maestro():
    with SEND_LOCK:
        subprocess.run([*TMUX, "send-keys", "-t", TARGET, "Escape"], check=True)


# ---------- session cleanup ----------
# Reset of Maestro's conversation (/clear in tmux: same process, same dispatch MCP server, same
# scheduled tasks, same Remote Control address), preceded by a handoff note
# written by Maestro. The SessionStart hook (source "clear") reinjects it with the latest messages
# of the Director. MAESTRO_SESSION_RESET setting: off (default: greyed-out "soon" button), manual (button),
# auto (button + automatic rule).

RESET_MODE = os.environ.get("MAESTRO_SESSION_RESET", "off").strip().lower()
if RESET_MODE not in ("off", "manual", "auto"):
    RESET_MODE = "off"
CONTEXT_WINDOW = int(os.environ.get("MAESTRO_CONTEXT_WINDOW", "400000"))  # jauge (≈ autocompact)
HANDOFF = Path(os.environ.get("MAESTRO_HANDOFF", HOME / "maestro/handoff.md"))
SESSION_TITLE = os.environ.get("MAESTRO_SESSION_TITLE", "Maestro")  # /rename after /clear (title of the notifications)
AUTO_IDLE = int(os.environ.get("MAESTRO_RESET_IDLE", "600"))            # s without a Director message (low threshold)
AUTO_HIGH = int(os.environ.get("MAESTRO_RESET_CONTEXT_HIGH", "200000"))  # tokens: cleanup even with the Director present
AUTO_GAP = 600          # s between two automatic triggers (a failed cleanup does not loop)
RESET_QUIET = 10        # s of Maestro inactivity before sending the instruction or /clear
RESET_AFTER_USER = 60  # s after a Director message: nothing goes out (his reply first)
RESET_TYPING = 60       # s since the last keystroke (or dictation in progress): the Director is writing, nothing goes out
HANDOFF_TIMEOUT = 900   # s to write the note; beyond that, cleanup abandoned
def handoff_prompt(why, path):
    """Handoff instruction sent to Maestro before a session cleanup (HANDOFF_TAG tag at the top)."""
    return i18n.tp("srv.consigne_de_passation", HANDOFF_TAG, why, path)


# State of the request kept on disk (resumed at startup: a desk restart no longer loses
# the Director's click). Dedicated folder ~/.dispatch/web (ReadWritePaths of the service); as long as the
# installed service does not allow it, fall back to ~/.dispatch/files (already writable, root never purged).
RESET_STATE = [Path(p) for p in os.environ.get(
    "MAESTRO_RESET_STATE", f"{dispatch.HOME / 'web/session-reset.json'}:{dispatch.HOME / 'files/session-reset.json'}").split(":") if p]
RESET_KEYS = ("step", "by", "since", "sent", "last", "auto_at", "rule", "phase", "phase_at", "session", "text")
CLEAR = "/clear"
KEY_WAIT = 3       # s for the input area to show what has just been typed (or to become readable)
MENU_DELAY = 0.8   # s before Enter: let the command menu display, otherwise Enter may get lost
CLEAR_POLL = 0.5   # s between two looks for the new transcript, 40 looks (Enter pressed again at the 20th)
STOP_INFLIGHT = 60  # s given at SIGTERM to the launches and sends in progress (INFLIGHT)…
STOP_RESET = 45    # …and, at the same time, to the keys of a cleanup (clear_maestro: about 40 s at worst); systemd kills at 90 s
RECOVER_SETTLE = 3   # s after startup before looking at an interrupted cleanup (keys and transcript still arriving)
RECOVER_WAIT = 20    # s for the trace of an Enter that may have gone (new transcript, instruction received)
RECOVER_MAX = 120    # s for a readable input area, then the cleanup is abandoned and nothing is touched


class SessionReset:
    """"As soon as possible" cleanup request: waits for Maestro to be at rest (dispatch tasks
    do not block: they survive /clear) and for the Director not to be writing, sends the handoff instruction, waits for the note then the end of the turn, and sends /clear.
    State kept in RESET_STATE at each change and resumed at startup (load)."""

    def __init__(self, paths=RESET_STATE):
        self.lock = threading.Lock()
        self.paths = paths
        self.step = None  # None | pending | handoff | clearing
        self.by = self.since = self.sent = None
        self.quiet_since = None
        self.last = None  # {"at", "ok", "by", "error"?}
        self.auto_at = 0.0
        self.wait = None  # why the request is still waiting (shown on the button)
        self.thr_log = 0
        # What the keys of the cleanup had reached, saved BEFORE each of them (recovery after a restart, _recover):
        # ask (instruction being pasted) | typed (/clear being typed, Enter not pressed) | entered (Enter pressed or
        # about to be) | rename (session reset, title being given back)
        self.phase = self.phase_at = None
        self.session = None  # name of the transcript that /clear leaves
        self.text = None  # instruction being pasted (phase ask)
        self.recovering = None  # time.monotonic() since when an interrupted cleanup is being settled (startup, Unsettled)
        self.active = False  # keys being sent: stop() waits for the end
        self.rule = None  # automatic rule that triggered: idle (Director absent 10 min) | idle2 (absent 50 min, before the cache expires) | high (large context)

    def public(self):
        with self.lock:
            return {"mode": RESET_MODE, "step": self.step, "by": self.by, "since": self.since, "last": self.last,
                    "wait": self.wait if self.step else None}

    def _save(self):
        """Writes the state (called under self.lock): first writable path; the copies further
        down the list are removed so that an old state does not come back at startup."""
        data = json.dumps({k: getattr(self, k) for k in RESET_KEYS})
        for i, path in enumerate(self.paths):
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name(path.name + ".tmp")
                tmp.write_text(data)
                tmp.replace(path)
            except OSError:
                continue
            for other in self.paths[i + 1:]:
                try:
                    other.unlink(missing_ok=True)
                except OSError:
                    pass
            return True
        print(i18n.t("srv.nettoyage_de_session_etat_non_enregistre"), flush=True)
        return False

    def load(self):
        """At startup: resumes the kept request. pending -> resumed; handoff -> resumed (the instruction has
        already gone, we wait for the note, delay counted from the send); interrupted while keys were being sent
        (clearing, or pending in phase `ask`) -> finished or abandoned by _recover, whatever RESET_MODE says."""
        for path in self.paths:
            try:
                data = json.loads(path.read_text())
                break
            except (OSError, ValueError):
                continue
        else:
            return
        with self.lock:
            for k in RESET_KEYS:
                if k in data:
                    setattr(self, k, data[k])
            self.auto_at = float(self.auto_at or 0)
            if self.step not in (None, "pending", "handoff", "clearing") or (self.step == "handoff" and not self.sent):
                self._finish(False, i18n.t("srv.etat_de_nettoyage_illisible_au_redemarra", repr(self.step)))
            elif self.step == "clearing" or (self.step == "pending" and self.phase == "ask"):
                self.recovering = time.monotonic()
                print(f"session cleanup: interrupted by a restart ({self.step}, {self.phase}), checking", flush=True)
            elif self.step and RESET_MODE == "off":
                self._finish(False, i18n.t("srv.nettoyage_desactive_au_redemarrage_du_bu"))
            elif self.step:
                print(f"session cleanup: request resumed ({self.step}, {self.by})", flush=True)

    def request(self, by="user"):
        if RESET_MODE == "off":
            raise RuntimeError(i18n.t("srv.nettoyage_de_session_desactive_maestro_s"))
        with self.lock:
            if not self.step:
                self.step, self.by, self.since, self.quiet_since, self.wait, self.rule = "pending", by, time.time(), None, None, None
                self._save()

    def cancel(self):
        with self.lock:
            if self.step == "clearing" or self.recovering:
                raise RuntimeError(i18n.t("srv.trop_tard_la_session_est_en"))
            self.step = None
            self._save()

    def _finish(self, ok, error=None):
        self.last = {"at": time.time(), "ok": ok, "by": self.by, **({"error": error} if error else {})}
        self._to(None)
        if error:
            print(f"session cleanup: {error}", flush=True)

    def _to(self, step):
        """New step, no key in progress (under self.lock)."""
        self.step, self.phase, self.phase_at, self.session, self.text, self.recovering = step, None, None, None, None, None
        self._save()

    def _mark(self, phase, session=None):
        """Called just before the keys of `phase`: what a restart must know."""
        with self.lock:
            self.phase, self.phase_at, self.session = phase, time.time(), session or self.session
            self._save()

    @contextlib.contextmanager
    def _keys(self):
        """Around everything that types in the terminal: stop() waits for the end. Yields False if the desk is
        stopping: nothing must start. (Flag raised first, STOPPING read next: the reverse of stop().)"""
        self.active = True
        try:
            yield not STOPPING.is_set()
        finally:
            self.active = False

    def _recover(self):
        """Cleanup interrupted while keys were being sent (desk restarted or killed): finish or abandon it, without
        ever submitting /clear a second time nor touching a text that is not exactly ours. Until then the step is
        kept: maestro-events does not write."""
        waited = time.monotonic() - self.recovering
        if waited < RECOVER_SETTLE:
            return
        with self._keys() as go:
            if not go:
                return
            if not tmux_alive():
                if waited > RECOVER_MAX:
                    with self.lock:
                        self._finish(False, i18n.t("srv.bureau_redemarre_pendant_le_clear_nettoy"))
                return
            with tmux_lock():
                step, ok, error = self._recovered(waited)
            if step == "wait":
                return
            with self.lock:
                if step and RESET_MODE == "off":
                    step, ok, error = None, False, i18n.t("srv.nettoyage_desactive_au_redemarrage_du_bu")
                if not step:
                    self._finish(ok, error)
                    return
                if step == "handoff" and self.phase == "ask":
                    self.sent = self.phase_at
                self._to(step)
                print(f"session cleanup: request resumed ({step}, {self.by})", flush=True)

    def _recovered(self, waited):
        """(step, ok, error) for _recover, under tmux_lock: step "wait" = look again later, "pending" / "handoff" =
        resumed there (every check is made again before any key), None = over (ok, error)."""
        late = waited > RECOVER_WAIT
        asking = self.phase == "ask"
        if asking:
            got = TRANSCRIPT.snapshot()["handoff_at"]
            if got and got >= utc_iso(self.phase_at - 2):
                return "handoff", None, None
            done = False
        else:
            # phase `rename`: the new transcript was seen before it
            done = self.phase == "rename" or (self.session and cleared_from(self.session, self.phase_at))
        line = pane_input()
        if line is None and waited <= RECOVER_MAX:
            return "wait", None, None
        if done:
            if line in (CLEAR, rename_command()):
                erase_input(line)
            try:
                rename_session()
            except Unsettled:
                if waited <= RECOVER_MAX:
                    return "wait", None, None
            return None, True, None
        if line is None:
            return None, False, i18n.t("srv.nettoyage_ecran_illisible")
        if line == "":
            if not late:
                return "wait", None, None
            if asking:
                return "pending", None, None
            if self.phase == "typed":  # Enter was never pressed
                return "handoff", None, None
            return None, False, i18n.t("srv.bureau_redemarre_pendant_le_clear_nettoy")
        if is_text(line, self.text or "") if asking else line == CLEAR:
            if not erase_input(line):
                return None, False, i18n.t("srv.nettoyage_ligne_non_effacee", line[:40])
            if asking:
                return "pending", None, None
            if self.phase == "typed":
                return "handoff", None, None
            return None, False, i18n.t("srv.nettoyage_interrompu_ligne_effacee")
        return None, False, i18n.t("srv.nettoyage_texte_laisse_dans_le_terminal")

    def _back(self, why):
        """A Director message arrived during the handoff: it goes first. Back to `pending`
        (same request); a new instruction will go out after his reply, the note must include it."""
        self.sent, self.quiet_since, self.wait = None, None, why
        self._to("pending")
        print(f"session cleanup: {why}", flush=True)

    def tick(self):
        if STOPPING.is_set():
            return
        if self.recovering:
            self._recover()
            return
        chat = TRANSCRIPT.snapshot()
        alive = tmux_alive()
        # Dispatch tasks no longer block: they survive /clear (the note lists them)
        idle = alive and not chat["busy"] and not chat["queued"]
        now = time.time()
        context = chat["context"] or 0
        user_age = iso_age(chat["last_human"])
        recent = user_age is not None and user_age < RESET_AFTER_USER
        typing_age = None if not TYPING["at"] else now - TYPING["at"]
        typing = typing_age is not None and typing_age < RESET_TYPING
        with self.lock:
            self.quiet_since = (self.quiet_since or now) if idle else None
            quiet = idle and now - self.quiet_since >= RESET_QUIET
            calm = quiet and not recent and not typing  # nothing goes out while the Director is writing or waiting
            free = calm and not ANSWERS.waiting()  # a cleanup starts after the answers; once started, they wait for its end
            if not self.step and RESET_MODE == "auto" and free and now - self.auto_at > AUTO_GAP:
                age = user_age if user_age is not None else 1e9
                thr = auto_thresholds(chat.get("base"), context, chat.get("calls") or 0)
                if context >= min(thr[2], thr[3]) and now - self.thr_log > 300:
                    self.thr_log = now
                    print(f"auto cleanup: B={thr[0]} g={thr[1]:.0f} threshold 10 min={thr[2]} threshold 50 min={thr[3]} context={context} silence={age:.0f}s",
                          file=sys.stderr, flush=True)
                rule = "high" if context >= AUTO_HIGH else \
                    "idle" if context >= thr[2] and age >= AUTO_IDLE else \
                    "idle2" if context >= thr[3] and age >= AUTO_IDLE2 else None
                if rule:
                    self.auto_at = now
                    self.step, self.by, self.since = "pending", "auto", now
                    self.rule = rule
                    self._save()
            step = self.step
            if step == "handoff":
                # A Director message received after the instruction (or still queued): it goes before /clear
                after = chat["handoff_at"] or dt.datetime.fromtimestamp(self.sent - 2, dt.timezone.utc).isoformat()
                if chat["last_human"] and chat["last_human"] >= after:
                    self._back(i18n.t("srv.message_du_director_pendant_la_passation"))
                    return
            self.wait = (i18n.t("srv.producer_arrete") if not alive else i18n.t("srv.le_director_ecrit") if typing
                         else i18n.t("srv.le_producer_travaille") if chat["busy"] or chat["queued"]
                         else i18n.t("srv.le_director_vient_d_ecrire") if recent else i18n.t("srv.quelques_secondes_de_calme")) if step == "pending" \
                else i18n.t("srv.note_de_passation") if step == "handoff" else None
        if step == "pending" and free:
            why = i18n.t("srv.demande_du_director") if self.by == "user" else \
                i18n.t("srv.regle_automatique_contexte_k", round(context / 1000)) + (
                    "" if getattr(self, "rule", "idle") == "high" else i18n.t("srv.le_director_absent_depuis_plus_de", round((AUTO_IDLE2 if getattr(self, "rule", "idle") == "idle2" else AUTO_IDLE) / 60)))
            if busy := input_busy():
                with self.lock:
                    self.wait = busy
                return
            with self._keys() as go:
                if go:
                    self._ask(why)
        elif step == "handoff":
            try:
                written = HANDOFF.stat().st_mtime >= self.sent - 2
            except OSError:
                written = False
            ended = (iso_epoch(chat["turn_end"]) or 0) > self.sent
            if written and ended and note_stale(chat):
                with self.lock:
                    if self.step == "handoff":
                        self._back(i18n.t("srv.note_de_passation_depassee"))
                return
            blocked = None
            # a Claude Code menu left open would swallow /clear: wait in `handoff` until it is closed
            if written and ended and calm and not pane_menu():
                blocked = input_busy()
                if not blocked:
                    with self._keys() as go:
                        blocked = self._clear() if go else None
                if not blocked:
                    return
                with self.lock:
                    self.wait = blocked
            if now - self.sent > HANDOFF_TIMEOUT:
                with self.lock:
                    if self.step == "handoff":
                        self._finish(False, blocked or i18n.t("srv.note_de_passation_non_ecrite_a"))

    def _ask(self, why):
        """Sends the handoff instruction. Nothing pasted (text in the terminal, desk stopping): still pending."""
        sent = time.time()
        self.text = handoff_prompt(why, HANDOFF)
        self._mark("ask")
        try:
            send_to_maestro(self.text, keep_typed=True)
        except Unsettled:
            with self.lock:
                self.recovering = time.monotonic()
            return
        except (RuntimeError, OSError, subprocess.CalledProcessError) as e:
            with self.lock:
                if isinstance(e, InputBusy) or (isinstance(e, NotSent) and STOPPING.is_set()):
                    self._to(self.step)
                    self.wait = str(e)
                else:
                    self._finish(False, i18n.t("srv.consigne_non_envoyee", e))
            return
        with self.lock:
            if self.step == "pending":  # not cancelled in the meantime
                self.sent, self.quiet_since = sent, None
                self._to("handoff")
            else:
                self._to(self.step)

    def _clear(self):
        """/clear. Returns why it had to wait (nothing typed, still in `handoff`), otherwise None."""
        with self.lock:
            if self.step != "handoff":
                return None
            self.step = "clearing"
            self._save()
        try:
            clear_maestro(self.sent, self._mark)
            with self.lock:
                self._finish(True)
        except InputBusy as e:
            with self.lock:
                self._to("handoff")
            return str(e)
        except Unsettled:
            with self.lock:
                self.recovering = time.monotonic()
        except UserFirst as e:
            with self.lock:
                self._back(str(e))
        except (RuntimeError, OSError, subprocess.CalledProcessError) as e:
            with self.lock:
                self._finish(False, str(e))
        return None


class UserFirst(RuntimeError):
    """Last check before /clear: a Director message (or a turn) arrived, /clear has not gone out."""


def user_first(sent):
    """Under tmux_lock (no Director send can slip in): reason not to send /clear, or None."""
    chat = TRANSCRIPT.snapshot()
    after = chat["handoff_at"] or dt.datetime.fromtimestamp(sent - 2, dt.timezone.utc).isoformat()
    if chat["last_human"] and chat["last_human"] >= after:
        return i18n.t("srv.message_du_director_pendant_la_passation")
    if chat["busy"] or chat["queued"]:
        return i18n.t("srv.le_producer_a_repris_la_main")
    if note_stale(chat):
        return i18n.t("srv.note_de_passation_depassee")
    return None


def utc_iso(t):
    """Epoch -> ISO timestamp comparable with those of the transcript."""
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()


def note_stale(chat):
    """Did the Producer receive anything after writing its note ([event], end of a background wait…)? The note no
    longer says everything: another one is asked before /clear."""
    at = iso_epoch(chat["last_prompt"])
    try:
        return at is not None and at > HANDOFF.stat().st_mtime
    except OSError:
        return True


def cleared_from(session, since):
    """Has a /clear left the transcript `session` (name) after `since`? The new one names it (`derived-from`)."""
    old = TRANSCRIPTS / session
    try:
        return any(p.stat().st_mtime >= since - 2 and derived_from(p) == old for p in TRANSCRIPTS.glob("*.jsonl"))
    except OSError:
        return False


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


def rename_command():
    return f"/rename {SESSION_TITLE}"


def rename_session(mark=lambda *a: None):
    """Gives the conversation its name back after /clear. The session is reset: a failure here is only logged."""
    if not SESSION_TITLE:
        return
    try:
        submit(rename_command(), mark, "rename", "rename")
        if wait_input("") == rename_command():  # Enter got lost
            press("Enter")
        if wait_input("") in (rename_command(), None):
            withdraw(rename_command())
    except Unsettled:
        raise
    except (RuntimeError, OSError, subprocess.CalledProcessError) as e:
        print(f"session cleanup: title not given back: {e}", flush=True)


def clear_maestro(sent=None, mark=lambda *a: None):
    """/clear in tmux, waits for the new transcript, then gives the conversation its name back.
    `sent` (instruction sent): last check under the lock, UserFirst if a message arrived. `mark(phase, session)`:
    called before the keys of each phase (SessionReset._mark). InputBusy: nothing was typed."""
    with tmux_lock():
        if STOPPING.is_set():
            raise InputBusy(i18n.t("srv.bureau_en_redemarrage_reessaie_dans_quel"))
        if not tmux_alive():
            raise RuntimeError(i18n.t("srv.le_producer_ne_tourne_pas"))
        if hint := pane_menu(fresh=True):  # /clear would be typed into the menu
            raise InputBusy(i18n.t("srv.menu_ouvert", hint))
        why = sent is not None and user_first(sent)
        if why:
            raise UserFirst(why)
        before = set(TRANSCRIPTS.glob("*.jsonl"))
        session = latest_transcript()
        submit(CLEAR, lambda phase: mark(phase, session and session.name), "typed", "entered")
        for i in range(40):
            time.sleep(CLEAR_POLL)
            if set(TRANSCRIPTS.glob("*.jsonl")) - before:
                break
            if i == 19 and pane_input() == CLEAR:  # Enter got lost: the command is still there, not submitted
                press("Enter")
        else:
            withdraw(CLEAR)
            raise RuntimeError(i18n.t("srv.clear_sans_effet_pas_de_nouveau"))
        time.sleep(2 * CLEAR_POLL)
        rename_session(mark)


RESET = SessionReset()


# ---------- presence (read by maestro-events before writing to Maestro) ----------
# The page sends X-Maestro-Typing (s since the last keystroke) with /api/state as long as its input area
# holds a recently typed draft; we keep the most recent keystroke, all devices combined.
TYPING = {"at": None}


def note_typing(value):
    try:
        age = float(value)
    except (TypeError, ValueError):
        return
    if 0 <= age < 3600:
        at = time.time() - age
        if not TYPING["at"] or at > TYPING["at"]:
            TYPING["at"] = at


def presence():
    chat = TRANSCRIPT.snapshot()
    return {"typing_age": None if not TYPING["at"] else round(time.time() - TYPING["at"], 1),
            "reset_step": RESET.public()["step"], "busy": chat["busy"], "last_human": chat["last_human"],
            "last_user": chat["last_user"], **MODULES.values("presence")}


# ---------- meetings ----------
# The Director talks directly to a project's session (dispatch.meeting_*); Maestro only receives the
# conclusion message, pasted by the loop below (a single sending source: no duplicates).
# Tests: MAESTRO_MEETING_NOTIFY_LOG = file where this message is written instead of the tmux session.
MEETING_NOTIFY_LOG = os.environ.get("MAESTRO_MEETING_NOTIFY_LOG")
MEETING_RETRY = 60  # s between two attempts when Maestro has not taken the message
MEETING_TRIED = {}  # id -> last announcement attempt (this process)


def meeting_rows():
    try:
        return dispatch.meeting_list(40)
    except OSError:
        return []


def notify_meeting(m):
    """Tells Maestro that a meeting is concluded -> `notify` field of meeting.json."""
    text = dispatch.meeting_notice(m)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    if m.get("test"):
        return {"skipped": i18n.t("srv.reunion_de_test_producer_non_prevenu"), "text": text, "at": now}
    try:
        if MEETING_NOTIFY_LOG:
            with open(MEETING_NOTIFY_LOG, "a", encoding="utf-8") as f:
                f.write(text + "\n\x1e\n")
        else:
            send_to_maestro(text)
    except Exception as e:  # noqa: BLE001  (retried later)
        return {"sent": False, "error": str(e)[:300], "text": text, "at": now, "tries": (m.get("notify") or {}).get("tries", 0) + 1}
    return {"sent": True, "text": text, "at": now}


def meetings_tick():
    """Conclusions finished -> plan saved (meeting_settle); concluded meeting not yet announced -> Maestro."""
    for s in meeting_rows():
        if s["state"] == "concluding":
            s = dispatch.meeting_settle(s["id"])
        if s["state"] != "concluded":
            continue
        d = dispatch.meeting_dir(s["id"])
        m = dispatch.read_meeting(d)
        n = m.get("notify") or {}
        if n.get("sent") or n.get("skipped"):
            continue
        if n and time.time() - time.mktime(time.strptime(n["at"], "%Y-%m-%d %H:%M:%S")) < MEETING_RETRY:
            continue
        # Delay also in memory: meeting.json not writable -> no resend every 4 s (audit 2026-12-08)
        if time.time() - MEETING_TRIED.get(s["id"], 0) < MEETING_RETRY:
            continue
        MEETING_TRIED[s["id"]] = time.time()
        info = notify_meeting(m)
        with dispatch.meeting_lock(d):
            m = dispatch.read_meeting(d)
            m["notify"] = info
            dispatch.write_meeting(d, m)


def meetings_loop():
    while True:
        with inflight():  # a conclusion pasted to the Producer and not recorded would be pasted again
            if STOPPING.is_set():
                return
            try:
                meetings_tick()
            except Exception as e:  # noqa: BLE001  (the loop must never die)
                print(i18n.t("srv.reunions", repr(e)), flush=True)
            try:
                TALKS.tick()  # free discussions: cut-off at the hard quota limit, purge at 30 days
            except Exception as e:  # noqa: BLE001
                print(f"discussions : {e!r}", flush=True)
        time.sleep(4)


def reset_loop():
    while True:
        try:
            RESET.tick()
        except Exception as e:  # noqa: BLE001  (the loop must never die)
            print(f"session cleanup: {e!r}", flush=True)
        if RESET_MODE == "off" and not RESET.recovering:
            return  # started only to settle a cleanup interrupted before the setting was turned off
        time.sleep(5)


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    server_version = "maestro-web"
    sys_version = ""

    def log_message(self, fmt, *args):
        if self.command != "GET" or not self.path.startswith("/api/state"):
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    def _headers(self, code, ctype, length, csp=CSP, extra=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", csp)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self._headers(code, "application/json; charset=utf-8", len(body))
        self.wfile.write(body)

    def _answer(self, res):
        """Result of a function of ROUTES."""
        if res is not SENT:
            self._json(200, res)

    def _host_ok(self):
        if self.headers.get("Host") in HOSTS:
            return True
        self._json(421, {"error": i18n.t("srv.hote_non_autorise")})
        return False

    def _file(self):
        """GET /api/file?task=<id>&n=<index>[&check=1]: file n cited by the task.
        check=1: copy only (JSON response), to report an error without leaving the page."""
        # A page from another site (booby-trapped image...) does not trigger an SSH copy
        if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            return self._json(403, {"error": i18n.t("srv.origine_refusee")})
        q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
        if q.get("thumb"):
            return self._thumb_get(q.get("task", [""])[0], q.get("n", [""])[0])
        if q.get("retry"):
            FILE_CACHE.forget(q.get("task", [""])[0], q.get("n", [""])[0])
        try:
            entry, local = task_file_wait(q.get("task", [""])[0], q.get("n", [""])[0])
            size = local.stat().st_size
        except files.FileError as e:
            return self._json(e.code, {"error": str(e), **({"copying": True} if e.code == 202 else {})})
        except OSError as e:
            return self._json(500, {"error": f"cache inaccessible : {e}"})
        if q.get("check"):
            return self._json(200, {"ok": True, "size": size})
        # view=1: HTML board shown in a sandboxed frame (files.HTML_VIEW_CSP); any other type is served as usual
        self._send_file(local, entry, view=bool(q.get("view")) and entry["ext"] in files.HTML_VIEW)

    def _loop_image(self):
        """GET /api/loop/image?id=<registry id>&i=<option index>[&thumb=1][&check=1][&retry=1]: picture of an option of a decision.
        thumb=1: the same file (no image thumbnail on the host; the browser scales it down)."""
        if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            return self._json(403, {"error": i18n.t("srv.origine_refusee")})
        q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
        try:
            entry, local = loop_image(q.get("id", [""])[0], q.get("i", [""])[0], retry=bool(q.get("retry")))
            size = local.stat().st_size
        except files.FileError as e:
            return self._json(e.code, {"error": str(e), **({"copying": True} if e.code == 202 else {})})
        except OSError as e:
            return self._json(500, {"error": f"cache inaccessible : {e}"})
        if q.get("check"):
            return self._json(200, {"ok": True, "size": size})
        self._send_file(local, entry)

    # ---------- video thumbnails ----------
    @staticmethod
    def _thumb_of(task_id, n):
        """Path of the cached thumbnail; an already made thumbnail is served without re-copying the video."""
        if not re.fullmatch(r"[\w-]{1,64}", task_id or "") or not re.fullmatch(r"\d{1,3}", n or ""):
            raise files.FileError(400, i18n.t("srv.parametres_invalides"))
        return files.thumb_path(FILE_CACHE.root, task_id, n)

    def _thumb_get(self, task_id, n):
        """GET /api/file?task&n&thumb=1: middle image of the video (JPEG). 404 = no ffmpeg (or nothing cached):
        the browser extracts it itself and sends it (POST /api/file/thumb)."""
        try:
            tp = self._thumb_of(task_id, n)
            if not tp.is_file():
                with FILE_CACHE._key_lock(("thumb", task_id, n)):
                    if not tp.is_file():
                        entry, local = task_file(task_id, n)
                        if entry["ext"] not in files.VIDEOS:
                            raise files.FileError(404, i18n.t("srv.pas_une_video"))
                        files.make_thumb(local, tp)
            os.utime(tp)
            data = tp.read_bytes()
        except files.FileError as e:
            return self._json(e.code, {"error": str(e)})
        except OSError as e:
            return self._json(500, {"error": f"cache inaccessible : {e}"})
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=600")
        self.send_header("Content-Security-Policy", files.FILE_CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()
        self.wfile.write(data)

    def _thumb_post(self):
        """POST /api/file/thumb?task&n, body = JPEG extracted by the browser (canvas) when the server has no ffmpeg."""
        q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
        task_id, n = q.get("task", [""])[0], q.get("n", [""])[0]
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > files.THUMB_MAX:
                raise files.FileError(413, i18n.t("srv.vignette_trop_grosse"))
            tp = self._thumb_of(task_id, n)
            data = self.rfile.read(length)
            entry, _ = task_file(task_id, n)
            if entry["ext"] not in files.VIDEOS:
                raise files.FileError(404, i18n.t("srv.pas_une_video"))
            if not tp.is_file():
                files.put_thumb(tp, data)
        except ValueError:
            return self._json(400, {"error": i18n.t("srv.longueur_invalide")})
        except files.FileError as e:
            return self._json(e.code, {"error": str(e)})
        except OSError as e:
            return self._json(500, {"error": f"cache inaccessible : {e}"})
        self._json(200, {"ok": True})

    def _send_file(self, local, entry, view=False):
        """File served whole, or a range (Range: bytes=...) -> 206: seeking within a video.
        view: HTML board inline under the sandbox CSP (files.HTML_VIEW_CSP)."""
        ctype, disp = files.headers_for(entry, view)
        st = local.stat()
        size = st.st_size
        # validators: a file replaced under the same name (re-encoded video) is never served again from the cache
        tag = files.etag(st)
        if tag in (self.headers.get("If-None-Match") or ""):
            self.send_response(304)
            self.send_header("ETag", tag)
            self.send_header("Cache-Control", "private, no-cache")
            self.end_headers()
            return
        if_range = self.headers.get("If-Range")
        rng = files.byte_range(self.headers.get("Range"), size) if not if_range or if_range == tag else None
        if rng == "bad":
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        start, end = rng or (0, size - 1)
        self.send_response(206 if rng else 200)
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Content-Disposition", disp)
        self.send_header("ETag", tag)
        self.send_header("Last-Modified", email.utils.formatdate(st.st_mtime, usegmt=True))
        self.send_header("Cache-Control", "private, no-cache")
        self.send_header("Content-Security-Policy", files.HTML_VIEW_CSP if view else files.PDF_CSP if entry["ext"] == "pdf" else files.FILE_CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()
        try:
            with local.open("rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(256 * 1024, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _talk_file(self):
        """GET /api/talk/file?id=<discussion>&name=<path in its folder>: file written by the session or attachment."""
        if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            return self._json(403, {"error": i18n.t("srv.origine_refusee")})
        q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
        try:
            local = TALKS.file(q.get("id", [""])[0], q.get("name", [""])[0])
        except chats.ChatError as e:
            return self._json(404, {"error": str(e)})
        name = local.name
        ext = name.rpartition(".")[2].lower() if "." in name else ""
        self._send_file(local, {"rel": name, "path": local.as_posix(), "name": name, "ext": ext, "kind": uploads.kind_of(ext)})

    def _upload_get(self):
        """GET /api/upload?f=<YYYY-MM-DD>/<name>[&check=1]: attachment sent by the Director."""
        if self.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            return self._json(403, {"error": i18n.t("srv.origine_refusee")})
        q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
        try:
            rel = q.get("f", [""])[0]
            try:
                local, entry = upload_local(rel)
            except uploads.UploadError as e:  # purged after 30 days: the copy kept for a Director box
                kept = KEEP.upload(rel) if e.code == 404 else None
                if not kept:
                    raise
                local, entry = kept, UPLOADS.entry(rel)
            size = local.stat().st_size
        except uploads.UploadError as e:
            return self._json(e.code, {"error": str(e)})
        if q.get("check"):
            return self._json(200, {"ok": True, "size": size})
        self._send_file(local, entry)

    def _upload_post(self):
        """POST /api/upload, body = file bytes, name in X-Filename (URI-encoded)
        -> {path, rel, name, ext, kind, size}; the path then goes into the message to Maestro."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self._json(400, {"error": i18n.t("srv.longueur_invalide")})
        if length > uploads.MAX_SIZE:
            return self._json(413, {"error": i18n.t("srv.fichier_trop_gros_max_mo", uploads.MAX_SIZE // 1024 // 1024)})
        name = urllib.parse.unquote(self.headers.get("X-Filename", ""))[:300]
        try:
            res = UPLOADS.save(name, self.rfile.read(length) if length > 0 else b"")
        except uploads.UploadError as e:
            return self._json(e.code, {"error": str(e)})
        self._json(200, {**res, "size": length, "inline": res["ext"] in files.INLINE})

    def _auth_ok(self):
        if AUTH is None:  # never served: main() stops on a bad setting
            self._json(503, {"error": "authentication not configured"})
            return False
        return AUTH.guard(self)

    def do_GET(self):
        if not self._host_ok() or not self._auth_ok():
            return
        if MODULES.handle(self, "GET"):
            return
        path = self.path.split("?", 1)[0]
        if raw := find_route(RAW_ROUTES, "GET", path):
            return raw(self)
        try:
            if route := find_route(ROUTES, "GET", path):
                q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
                return self._answer(route({k: v[0] for k, v in q.items()}, self))
        except (layout.LayoutError, boxes.BoxError, desk.DeskError, postits.PostitError, mindmaps.MindmapError) as e:
            return self._json(e.code, {"error": str(e), **getattr(e, "extra", {})})
        except ValueError as e:
            return self._json(404, {"error": str(e)})
        except OSError as e:  # VAPID keys cannot be created (ReadWritePaths)
            return self._json(503, {"error": i18n.t("srv.notifications_indisponibles", e)})
        if path in STATIC_FILES:
            name, ctype = STATIC_FILES[path]
            body = render_page(name) if name in ("index.html", "i18n.js") else (STATIC / name).read_bytes()
            self._headers(200, ctype, len(body), MODULES.csp(CSP) if name == "index.html" else CSP)
            return self.wfile.write(body)
        self._json(404, {"error": i18n.t("srv.introuvable")})

    def do_POST(self):
        if not self._host_ok() or not self._auth_ok():
            return
        # Request coming from the page itself: custom header (forces a CORS preflight, never
        # granted) + identical Origin. Another page open in the browser cannot write.
        origin, host = self.headers.get("Origin"), self.headers.get("Host")
        if self.headers.get("X-Maestro") != "1" or (origin and origin not in (f"http://{host}", f"https://{host}")):
            return self._json(403, {"error": i18n.t("srv.origine_refusee")})
        if MODULES.handle(self, "POST"):
            return
        if raw := find_route(RAW_ROUTES, "POST", self.path):
            return raw(self)
        with inflight() if launches(self.path) else contextlib.nullcontext():
            return self._post()

    def _post(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > BODY_MAX.get(self.path, MAX_MESSAGE * 4):
                raise ValueError(i18n.t("srv.message_trop_long"))
            data = json.loads(self.rfile.read(length) or b"{}")
            if launches(self.path):  # body read first: closing on an unread body could lose the reply
                refuse_if_stopping()
            route = find_route(ROUTES, "POST", self.path)
            if not route:
                return self._json(404, {"error": i18n.t("srv.introuvable")})
            self._answer(route(data, self))
        except (layout.LayoutError, boxes.BoxError, desk.DeskError, answered.AnsweredError, todo.TodoError,
                postits.PostitError, mindmaps.MindmapError, files.FileError, uploads.UploadError) as e:
            self._json(e.code, {"error": str(e), **getattr(e, "extra", {})})
        except Busy as e:
            self._json(429, {"error": str(e), "sent": False})
        except (ValueError, json.JSONDecodeError) as e:
            self._json(400, {"error": str(e), "sent": False})
        except NotSent as e:
            self._json(503, {"error": str(e), "sent": False})
        except (RuntimeError, OSError, subprocess.CalledProcessError) as e:
            self._json(503, {"error": str(e)})


def talk_rows():
    try:
        return TALKS.rows()
    except OSError:
        return []


def talk_post(action, data):
    """POST /api/talk/<open|say|stop|archive|rename|delete> -> {ok, talk: summary}; error -> 400 (ChatError)."""
    cid = str(data.get("id", ""))
    atts = data.get("attachments") or []
    if not isinstance(atts, list):
        raise ValueError(i18n.t("srv.liste_attendue", "attachments"))
    if action == "open":
        x = TALKS.open(str(data.get("text", "")), atts)
    elif action == "say":
        # Dictated text: [voice] prefix kept (the session guesses misheard words)
        x = TALKS.say(cid, str(data.get("text", "")), atts)
    elif action == "stop":
        x = TALKS.stop(cid)
    elif action == "archive":  # {id, archived: false} = take out of the archive
        x = TALKS.archive(cid, archived=data.get("archived", True) is not False)
    elif action == "rename":
        x = TALKS.rename(cid, str(data.get("title", "")))
    elif action == "delete":
        return {"ok": True, **TALKS.delete(cid)}
    else:
        raise ValueError(i18n.t("srv.action_inconnue"))
    d = TALKS._dir(x["id"])
    return {"ok": True, "talk": TALKS.summary(d, TALKS._read(d))}


def local_caller(handler):
    """Request from the host itself (dispatch, through the desk's address): no Origin header (not a page), source
    address = a listening address or loopback. The Cloudflare tunnel and the other PCs do not pass."""
    ip = handler.client_address[0]
    return not handler.headers.get("Origin") and (ip in BINDS or ip in ("127.0.0.1", "::1"))


def desk_push(handler, data):
    """POST /api/desk/push (Producer, tools `desk_show` / `desk_close`): target checked, command queued."""
    if not local_caller(handler):
        raise desk.DeskError(403, i18n.t("srv.desk_forbidden"))
    kind, target = str(data.get("kind", "")), str(data.get("target", ""))
    try:
        if kind == "meeting":
            dispatch.meeting_dir(target)
        elif kind in ("task", "report") and not (dispatch.TASKS / re.sub(r"[^\w-]", "_", target)).is_dir():
            raise ValueError(i18n.t("srv.desk_unknown_task", target))
        elif kind == "postit" and not POSTITS.live(target):
            raise ValueError(i18n.t("srv.pi_introuvable", target))
        elif kind == "mindmap" and not MINDMAPS.live(target):
            raise ValueError(i18n.t("srv.mm_introuvable", target))
    except ValueError as e:
        raise desk.DeskError(404, str(e)) from None
    return DESK.push({"action": data.get("action"), "kind": kind, "target": target, "urgent": data.get("urgent"),
                      "note": data.get("note")})


def meeting_post(action, data):
    """POST /api/meeting/<open|say|add_project|conclude|stop|end|archive> -> meeting summary."""
    mid = str(data.get("id", ""))
    if action == "open":
        extra = data.get("extra_projects") or []
        if not isinstance(extra, list):
            raise ValueError(i18n.t("srv.liste_attendue", "extra_projects"))
        project, context = str(data.get("project", "")), str(data.get("context", ""))
        lines, dirs = "", []
        if data.get("attachments"):  # images of the context: copied to the project's PC, read through --add-dir
            proj = dispatch.load_config()["projects"].get(project)
            if not proj:
                raise ValueError(i18n.t("core.projet_inconnu", project))
            lines, dirs = worker_attachments(proj["machine"], data["attachments"])
        m = dispatch.meeting_open(project, str(data.get("subject", "")),
                                  with_lines(context, lines), by="bureau", test=bool(data.get("test")),
                                  extra_projects=[str(x) for x in extra][:10], pj_dirs=dirs)
    elif action == "add_project":
        m = dispatch.meeting_add_project(mid, str(data.get("project", "")), by="bureau")
    elif action == "say":
        # Dictated text: [voice] prefix kept (the session guesses misheard words); the corrections
        # note stays reserved for Maestro
        lines, dirs = "", []
        if data.get("attachments"):  # copied to the meeting's PC first: a failure sends nothing
            lines, dirs = worker_attachments(dispatch.read_meeting(dispatch.meeting_dir(mid)).get("machine", ""), data["attachments"])
        m = dispatch.meeting_say(mid, with_lines(str(data.get("text", "")), lines), pj_dirs=dirs)
    elif action == "conclude":
        m = dispatch.meeting_conclude(mid)
    elif action == "stop":
        m = dispatch.meeting_stop(mid)
    elif action == "end":
        m = dispatch.meeting_end(mid)
    elif action == "archive":  # {id, archived: false} = take out of the archive
        m = dispatch.meeting_set_archived(mid, archived=data.get("archived", True) is not False)
    else:
        raise ValueError(i18n.t("srv.action_inconnue"))
    return {"ok": True, "meeting": dispatch.meeting_summary(dispatch.meeting_dir(m["id"]))}


# ---------- routes ----------
# (method, path) -> function. A new route: one line in ROUTES and its function (and one line in tests/test_routes.py). The
# checks come before, in do_GET and do_POST: host, sign-in, origin of a POST; then the routes of the modules. Paths:
#   - ending with "/": serves everything below; _last() gives the last level;
#   - GET: compared without the parameters. POST: compared with them, so a parameter makes it unknown, unless the path ends with "?".
# The names are looked up at each call, never here: a test may replace them on this file.

SENT = object()  # returned by a function that has written the answer itself
BODY_MAX = {"/api/mindmaps": mindmaps.MAX_BODY,  # bytes of the body of a POST; the others: MAX_MESSAGE * 4
            **dict.fromkeys(("/api/layout", "/api/boxes", "/api/postits"), layout.MAX_BYTES + 1024)}


def _last(path):
    return path.rsplit("/", 1)[1]


def find_route(table, method, path):
    """Function of a table for this path, or None: the exact path first, then the one that serves everything below it."""
    exact = table.get((method, path)) or table.get((method, path.split("?", 1)[0] + "?"))
    return exact or next((fn for (m, p), fn in table.items() if m == method and p.endswith("/") and path.startswith(p)), None)


def state_get(handler):
    note_typing(handler.headers.get("X-Maestro-Typing"))
    MODULES.poll(handler)
    return state()


def talk_file_get(handler):
    handler._talk_file()
    return SENT


def layout_post(data):
    lay = data.get("layout")
    if isinstance(lay, dict):
        lay.pop("ink", None)  # tab left on code older than the removal of the pen: its strokes are dropped
    return LAYOUT.put(str(data.get("c", "")), lay, base=data.get("base"), force=data.get("force") is True)


def boxes_post(data):
    BOXES.change(data.get("ops"))
    return {"ok": True, **boxes_get()}


def follow_up_post(data):
    return {"ok": True, **direct_follow_up(str(data.get("id", "")), str(data.get("text", "")), data.get("attachments") or [])}


def send_post(data, handler):
    text = str(data.get("text", "")).replace("\r\n", "\n").strip()
    if not text or len(text) > MAX_MESSAGE:
        raise ValueError(i18n.t("core.message_vide_ou_trop_long"))
    # Notes of the modules for Maestro, hidden from the Director (voice: dictation fixes, presence: place)
    notes, undo = MODULES.send_notes(text, data, handler)
    try:  # external: parts of the text the user did not write (option label, ticket title), framed (docs/guards.md)
        hand_over("\n\n".join([guard.mark(text, data.get("external")), *notes]), data)
    except Exception:
        for back in undo:
            back()  # not delivered: e.g. the place mention goes again with the next message
        raise
    return {"ok": True}


def send_check_post(data):
    return {"seen": seen_since(str(data.get("text", "")).replace("\r\n", "\n").strip(), float(data.get("age", 0)))}


def interrupt_post():
    interrupt_maestro()
    return {"ok": True}


def menu_close_post():
    left = close_menu()
    return {"ok": left is None, "menu": left}


def session_reset_post(data):
    if data.get("action") == "cancel":
        RESET.cancel()
    else:
        RESET.request("user")
    return {"ok": True, "session": RESET.public()}


def machine_post(data):
    rename_machine(str(data.get("name", "")), str(data.get("place", "")))
    return {"ok": True}


def push_subscribe_post(data):
    sub = webpush.add(data.get("subscription") or {}, str(data.get("label", "")))
    code = webpush.send(sub, {"title": "Maestro", "body": i18n.t("srv.notifications_activees_sur_cet_appareil"),
                              "tag": "push-test", "url": "/"}, ttl=600)
    if code in (404, 410):  # subscription refused outright by the push service: we do not keep it
        webpush.remove(sub["endpoint"])
    return {"ok": True, "test": code}


def push_unsubscribe_post(data):
    webpush.remove(str(data.get("endpoint", "")))
    return {"ok": True}


# fn(handler): reads the request and writes the answer itself, errors included (files, attachments)
RAW_ROUTES = {
    ("GET", "/api/file"): lambda h: h._file(),
    ("GET", "/api/upload"): lambda h: h._upload_get(),
    ("GET", "/api/loop/image"): lambda h: h._loop_image(),
    ("POST", "/api/upload"): lambda h: h._upload_post(),
    ("POST", "/api/file/thumb?"): lambda h: h._thumb_post(),
}
# fn(data, handler) -> object sent as JSON, or SENT. data: parameters of a GET (first value of each), JSON body of a POST.
# Errors: do_GET and _post. A POST that starts a worker or writes to a session also goes to launches()
ROUTES = {
    ("GET", "/api/state"): lambda d, h: state_get(h),
    ("GET", "/api/presence"): lambda d, h: presence(),
    ("GET", "/api/agenda"): lambda d, h: agenda_now(),
    ("GET", "/api/update"): lambda d, h: UPDATE.status(refresh=d.get("refresh") == "1"),
    ("GET", "/api/push/key"): lambda d, h: {"key": webpush.public_key()},
    ("GET", "/api/memory"): lambda d, h: maestro_memory(),
    ("GET", "/api/journal"): lambda d, h: journal_obj().get(d.get("day", ""), d.get("q", "")),
    ("GET", "/api/modules"): lambda d, h: MODULES.public(),
    ("GET", "/api/desk"): lambda d, h: DESK.public(),
    ("GET", "/api/boxes"): lambda d, h: boxes_get(),
    ("GET", "/api/postits"): lambda d, h: POSTITS.get(),
    ("GET", "/api/mindmaps"): lambda d, h: MINDMAPS.get(d.get("id")),
    ("GET", "/api/layout"): lambda d, h: LAYOUT.get(d.get("c", "")),
    ("GET", "/api/task/"): lambda d, h: task_detail(_last(h.path.split("?", 1)[0])),
    ("GET", "/api/meeting/"): lambda d, h: dispatch.meeting_detail(_last(h.path.split("?", 1)[0])),
    ("GET", "/api/talk/file"): lambda d, h: talk_file_get(h),
    ("GET", "/api/talk/"): lambda d, h: TALKS.detail(_last(h.path.split("?", 1)[0])),
    ("POST", "/api/task/ask"): lambda d, h: ask_task(str(d.get("id", "")), str(d.get("question", ""))),
    ("POST", "/api/task/dismiss"): lambda d, h: dismiss_task(str(d.get("id", "")), str(d.get("note", ""))),
    ("POST", "/api/task/follow-up"): lambda d, h: follow_up_post(d),
    ("POST", "/api/layout"): lambda d, h: layout_post(d),
    ("POST", "/api/desk/push"): lambda d, h: desk_push(h, d),
    ("POST", "/api/desk/ack"): lambda d, h: DESK.ack(str(d.get("id", "")), str(d.get("status", "")), str(d.get("client", ""))),
    ("POST", "/api/decision/answered"): lambda d, h: decision_answered(d),
    ("POST", "/api/todo/step"): lambda d, h: todo_step(d),
    ("POST", "/api/boxes"): lambda d, h: boxes_post(d),
    ("POST", "/api/postits"): lambda d, h: POSTITS.change(d.get("ops")),
    ("POST", "/api/mindmaps"): lambda d, h: MINDMAPS.change(d.get("ops")),
    ("POST", "/api/meeting/"): lambda d, h: meeting_post(_last(h.path), d),
    ("POST", "/api/talk/"): lambda d, h: talk_post(_last(h.path), d),
    ("POST", "/api/send"): lambda d, h: send_post(d, h),
    ("POST", "/api/send/check"): lambda d, h: send_check_post(d),
    ("POST", "/api/interrupt"): lambda d, h: interrupt_post(),
    ("POST", "/api/menu/close"): lambda d, h: menu_close_post(),
    ("POST", "/api/session/reset"): lambda d, h: session_reset_post(d),
    ("POST", "/api/machine"): lambda d, h: machine_post(d),
    ("POST", "/api/push/subscribe"): lambda d, h: push_subscribe_post(d),
    ("POST", "/api/push/unsubscribe"): lambda d, h: push_unsubscribe_post(d),
}


class _ThisModule:
    """This file seen by the modules (api.app): live view of its globals, also when it is loaded by path
    without an entry in sys.modules (tests)."""

    def __getattr__(self, name):
        try:
            return globals()[name]
        except KeyError:
            raise AttributeError(name) from None


# Optional modules (dispatch/modules.py, web/modhost.py): loaded last, their code may use any helper above
MODULES = modhost.Host(_ThisModule()).load(dispatch.load_config())
registry_view.MODULES = MODULES


def memory_probes():
    """{name: function -> number of entries} of the main caches, for memlog.py. Reads the journal already built, never
    journal_obj() (which would build it)."""
    def jr(fn):
        return lambda: fn(_JOURNAL["obj"]) if _JOURNAL["obj"] is not None else 0
    return {"journal_tasks": jr(lambda j: len(j._tasks)), "journal_files": jr(lambda j: len(j._tr)),
            "journal_messages": jr(lambda j: sum(len(v[2]) for v in list(j._tr.values()))), "journal_events": jr(lambda j: len(j._all[1])),
            "chat_items": lambda: len(TRANSCRIPT.items), "docs": lambda: len(DOCS.cache), "titles": lambda: len(TITLES),
            "dir_info": lambda: len(_DIR_INFO), "old_rows": lambda: len(_OLD_ROWS), "quota_seen": lambda: len(QUOTAS.seen),
            "copying": lambda: len(COPYING), "out_cache": lambda: len(dispatch._OUT_CACHE),
            "out_cache_bytes": lambda: sum(len(v[3] or b"") for v in list(dispatch._OUT_CACHE.values())),
            "usage_cache": lambda: len(dispatch._USAGE_CACHE), "denial_cache": lambda: len(dispatch._DENIAL_CACHE)}


def stop(signum, frame):
    """SIGTERM: lets the launches and sends in progress (STOP_INFLIGHT s at most) and the keys of a session cleanup
    (STOP_RESET s at most, same start) finish, then quits. Nothing new starts: refused meanwhile, the servers still
    answer (their own threads, main). Beyond that: _recover at the next startup."""
    STOPPING.set()
    start = time.monotonic()
    while (INFLIGHT[0] and time.monotonic() < start + STOP_INFLIGHT) or (RESET.active and time.monotonic() < start + STOP_RESET):
        time.sleep(0.05)
    if INFLIGHT[0]:
        print(f"stop: {INFLIGHT[0]} launch(es) or send(s) still in progress after {STOP_INFLIGHT} s, cut", flush=True)
    sys.stdout.flush()
    os._exit(0)


def main():
    try:
        if AUTH_ERROR:
            raise AUTH_ERROR
        AUTH.check_startup()
    except auth.AuthConfigError as e:
        sys.exit(i18n.t("srv.maestro_web", e))
    signal.signal(signal.SIGTERM, stop)
    servers = []
    for bind in BINDS:
        httpd = ThreadingHTTPServer((bind, PORT), Handler)
        httpd.daemon_threads = True
        servers.append(httpd)
    print(i18n.t("srv.maestro_web_sur_hotes_acceptes_authentif", ', '.join(f'{b}:{PORT}' for b in BINDS), ', '.join(sorted(HOSTS)), AUTH.describe()), flush=True)
    if not webpush.subject():  # Web Push needs a VAPID contact: say so instead of failing silently later
        print("warning: " + webpush.PUSH_OFF, file=sys.stderr, flush=True)
    for httpd in servers[1:]:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
    RESET.load()  # pending cleanup request kept before the restart
    if RESET_MODE != "off" or RESET.recovering:
        threading.Thread(target=reset_loop, daemon=True).start()
    threading.Thread(target=answers_loop, daemon=True).start()
    threading.Thread(target=meetings_loop, daemon=True).start()
    memlog.Recorder.beside(LAYOUT.paths, memory_probes()).start()
    MODULES.start()  # background loops of the modules (ticket refresh...)
    LAYOUT.migrate()  # cards put back on their canonical key, backup first
    keep_sync(BOXES.files())  # missing copies of the filed files (PC off at filing time...)
    first = threading.Thread(target=servers[0].serve_forever, daemon=True)
    first.start()
    while first.is_alive():  # main thread left free: stop() runs in it while the desk goes on answering
        time.sleep(1)


if __name__ == "__main__":
    main()
