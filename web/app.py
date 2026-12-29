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
import importlib
import datetime as dt
import fcntl
import json
import os
import re
import shutil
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
import answered  # noqa: E402  (decisions answered, shared by every browser: answered.json)
import todo  # noqa: E402  (steps of the things to do ticked by the Director, shared by every browser: todo.json)
import fiches  # noqa: E402  (card identity: a document delivered several times = a single card)
import agenda  # noqa: E402  (upcoming deadlines of the clock: quota resets, dated registry, timers)
import lines  # noqa: E402  (complete lines of a growing file, one at a time)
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
try:
    import memory_watch  # noqa: E402  (read-memory curve: "Curve" tab of the Memory window, docs/registry.md)
except ImportError:  # dispatch not deployed yet: empty tab, desk intact
    memory_watch = None
import prompts  # noqa: E402  (prompts/desk/<lang>.md)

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
STATIC = Path(__file__).parent / "static"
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
CHAT_LIMIT = 120
MAX_MESSAGE = 20_000

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/i18n.js": ("i18n.js", "text/javascript; charset=utf-8"),  # texts of the page, rendered (render_page)
    "/seuils.js": ("seuils.js", "text/javascript; charset=utf-8"),
    "/lod.js": ("lod.js", "text/javascript; charset=utf-8"),
    "/mindmap.js": ("mindmap.js", "text/javascript; charset=utf-8"),
    "/mindmap-ui.js": ("mindmap-ui.js", "text/javascript; charset=utf-8"),
    "/decision-view.js": ("decision-view.js", "text/javascript; charset=utf-8"),
    "/phone-menu.js": ("phone-menu.js", "text/javascript; charset=utf-8"),
    "/morph.js": ("morph.js", "text/javascript; charset=utf-8"),
    "/pc-gauges.js": ("pc-gauges.js", "text/javascript; charset=utf-8"),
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
# Texts of the page (docs/i18n.md#desk): index.html carries {{key}} placeholders rendered here in the
# `lang` language; /i18n.js = web/static/i18n.js with the ui.* / html.* texts (fr overlaid with `lang`) put in place.
_PAGE_CACHE: dict = {}
_PLACEHOLDER = re.compile(r"\{\{([\w.]+)\}\}")
_I18N_SLOT = "/*I18N_DATA*/null"
_LOCALES = {"fr": "fr-FR", "en": "en-GB"}


def page_texts(lang: str) -> dict:
    """ui.* and html.* texts in `lang`, a key missing there taken from fr (same fallback as i18n.t); persona
    ({user}, {assistant}, {USER}, {ASSISTANT}: settings user_title / assistant_title) filled in, `{n}` left."""
    out = {k: v for k, v in i18n.catalogue(i18n.FALLBACK).items() if k.startswith(("ui.", "html."))}
    if lang != i18n.FALLBACK:
        out.update({k: v for k, v in i18n.catalogue(lang).items() if k in out})
    pers = i18n.persona()
    return {k: i18n.with_persona(v, pers) if "{" in v else v for k, v in out.items()}


def _page_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("\n", "&#10;")


def render_page(name: str) -> bytes:
    """index.html with its placeholders filled, or i18n.js with its data; cached per language and file dates."""
    lang = i18n.lang()
    src = STATIC / name
    stamp = (lang, i18n.strict(), tuple(i18n.persona().values()), dispatch.settings.get("worker_lang"), src.stat().st_mtime,
             *(p.stat().st_mtime for p in sorted(i18n.catalogue_dir().glob("*.json"))))
    hit = _PAGE_CACHE.get(name)
    if hit and hit[0] == stamp:
        return hit[1]
    texts = page_texts(lang)
    text = src.read_text(encoding="utf-8")
    if name == "i18n.js":
        data = {"lang": lang, "locale": _LOCALES.get(lang, lang), "strict": i18n.strict(), "texts": texts,
                "markers": i18n.page_markers()}
        text = text.replace(_I18N_SLOT, json.dumps(data, ensure_ascii=False), 1)
    else:
        def fill(m):
            k = m.group(1)
            if k == "lang":
                return _page_escape(lang)
            if k not in texts and i18n.strict():
                raise KeyError(f"i18n: unknown key {k!r} in {name}")
            return _page_escape(texts.get(k, k))
        text = _PLACEHOLDER.sub(fill, text)
    body = text.encode("utf-8")
    _PAGE_CACHE[name] = (stamp, body)
    return body


CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "font-src 'self'; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; "
       "base-uri 'none'; form-action 'none'")


# ---------- conversation ----------

LAUNCHED = re.compile(r"(?:Tâche|Task) (\S+) (?:lancée|started)")  # output of run_task / follow_up, in both languages (i18n)
# run_task / follow_up accepted into the quota or Unity queue (core.tache_acceptee_en_attente_*): a task id, not a refusal
QUEUED = re.compile(r"(?:Tâche|Task) (\S+) (?:acceptée|accepted)")
# Wrappers around a refused tool call (MCP error, validation error): stripped from the reason shown on the card
REFUSAL_WRAP = re.compile(r"</?tool_use_error>|^\s*(?:Error executing tool \S+:|Error:)\s*", re.M)
# follow_up injected into the running task (dispatch.slip_reply, both languages): no new task, the card shows the message
SLIPPED = re.compile(r"Message glissé dans la tâche (\S+) en cours|Tâche (\S+) en cours, lancée avant les messages glissés"
                     r"|Message injected into running task (\S+)|Task (\S+) is running, launched before injected messages")
TASK_SPLIT = re.compile(r"(?:Tâche :|Task:)\n")  # separates the task instruction in prompt.txt (TASK_LABEL, in both languages)
RC_URL = re.compile(r"https://claude\.ai/code/session_[A-Za-z0-9]+")
NOISE = re.compile(r"^<\d+;\d+;\d+[Mm]")  # stray mouse sequence in the terminal
# Long or multi-line paste: Claude Code shows it as "[Pasted text #n]" but writes it in full
# in the transcript, between these tags
# Compaction summary (auto or /compact): "user" message marked isCompactSummary; the start of the
# text is the fallback if the marker is missing
COMPACT_PREFIX = "This session is being continued from a previous conversation"
# Protocol tags (i18n.MARKERS): read in every language (the *_TAGS tuples), written in the current one (i18n.marker).
# Start of the handoff instruction sent by the desk before a session cleanup
HANDOFF_TAGS = i18n.forms("handoff")
HANDOFF_TAG = i18n.marker("handoff")  # written (language of the lang setting, read at startup)
MEETING_ID = re.compile(r"\br\d{4}-\d{6}-[0-9a-f]{4}\b")
# Start of the messages of the maestro-events observer (dispatch/events.py, docs/events.md): not the Director
EVENT_TAGS = i18n.forms("event")
# Desk message when a meeting concludes: not the Director's, discreet line
MEETING_TAGS = i18n.forms("meeting")
NOT_USER_TAGS = (*HANDOFF_TAGS, *EVENT_TAGS, *MEETING_TAGS)
PASTED = re.compile(r'\n?<pasted_content id="[^"]*">\n?|\n?</pasted_content id="[^"]*">\n?')
# Place mention added by the desk at the end of a Director message (docs/modules.md#shipped-modules): not displayed
WHERE = re.compile(r"\s*" + i18n.alt("where") + r"([^()\n]{1,80})\)\s*$")  # « (depuis : …) » / « (from: …) »
# Dictation note « [corrections : « a » → « b »] » added for Maestro (voice module, dictee.FIX_NOTE): stripped from
# display even when the voice module is off (older messages keep it)
FIX_NOTE = re.compile(r"\s*" + i18n.alt("corrections") + r"[^\[\]\n]{1,4000}\]\s*$")
# Technical messages that Claude Code writes on the user side (never the Director): hidden from the desk.
# <task-notification> = end of a background command (wait-any.sh) or of a sub-agent; the Director gets the information
# through Maestro's replies and the task reports
HIDDEN = ("<task-notification", "<system-reminder", "<local-command", "<command-", "<bash-", "<user-prompt-submit-hook",
          "Caveat: The messages below were generated", "The user sent a new message while you were working")
# Escape during a turn: grey line "Maestro interrupted"
INTERRUPTED = "[Request interrupted by user"


# `/model` typed in the Producer's session: "Set model to `Opus 5.6` for this session only" (claude 2.1.354, a
# `system` / `local_command` line; a `user` line with the full name in older versions)
MODEL_SET = re.compile(r"\s*<local-command-stdout>\s*Set model to (.{1,200})", re.S)


def model_set(text):
    """None when `text` is not the output of `/model`; otherwise the full name of the model it sets, "" if unreadable."""
    m = MODEL_SET.match(text if isinstance(text, str) else "")
    if not m:
        return None
    name = re.sub(r"\x1b\[[0-9;]*m", "", m.group(1)).lower()
    if full := re.search(r"claude-[a-z]+-\d+(?:-\d+)*", name):
        return full.group(0)
    v = re.search(r"\b(opus|sonnet|haiku|fable)\s+(\d+)(?:\.(\d+))?", name)
    return "claude-" + "-".join(x for x in v.groups() if x) if v else ""


def tech_kind(text, origin=None):
    """Technical message: "hide" (hidden), "interrupt" or "auto" (grey line), otherwise None (real message).
    `origin` = `origin.kind` of the entry (absent for the Director)."""
    if text.startswith(HIDDEN) or NOISE.match(text) or origin == "task-notification":
        return "hide"
    if text.startswith(INTERRUPTED):
        return "interrupt"
    if origin not in (None, "human"):
        return "auto"  # sender other than the Director (scheduled task, other session...)
    return None


# Suggested reply: hidden last line of a Maestro message, `<!-- suggestion: <text> -->`
# Removed from the displayed text; the last one becomes the item's `suggest`.
SUGGEST = re.compile(r"<!--\s*suggestion\s*:(.*?)-->", re.S | re.I)
SUGGEST_MAX = 1000


def split_suggestion(text):
    """(text without the suggestion comments, last suggestion or "")."""
    found = SUGGEST.findall(text)
    if not found:
        return text, ""
    return SUGGEST.sub("", text).strip(), " ".join(found[-1].split())[:SUGGEST_MAX]


# Sentence to say aloud (module speak): hidden `<!-- say: <sentence> -->`, removed from the displayed text; the last one
# becomes the item's `say` {text, at, about}. `<!-- say <id> <id>: ... -->`: tasks or registry items it is about.
SAY = re.compile(r"<!--\s*say((?:[\s,]+[\w-]{1,64}){0,10})\s*:(.*?)-->", re.S | re.I)
SAY_MAX = 300


def split_say(text):
    """(text without the "say" comments, last sentence or "", ids it is about)."""
    found = SAY.findall(text)
    if not found:
        return text, "", []
    ids, said = found[-1]
    return SAY.sub("", text).strip(), " ".join(said.split())[:SAY_MAX], re.findall(r"[\w-]+", ids)


def unpaste(text):
    """Director's text as displayed: without paste tags, location mention or dictation corrections
    note (added by the desk for Maestro, in this order at the end of the message), nor frames of external texts."""
    return guard.unmark(FIX_NOTE.sub("", WHERE.sub("", PASTED.sub("\n", text)))).strip()


def mid_turn_prompt(d):
    """Text of a Director message absorbed during a turn (attachment `queued_command`, mode
    `prompt`, human origin; `task-notification`s have the same shape), otherwise ""."""
    a = d.get("attachment")
    if not isinstance(a, dict) or a.get("type") != "queued_command" or a.get("commandMode") != "prompt" \
            or (a.get("origin") or {}).get("kind", "human") != "human":
        return ""
    p = a.get("prompt")
    return p if isinstance(p, str) else _flatten(p)


def same_message(a, b):
    """Same message, give or take the paste tags and whitespace."""
    return " ".join(unpaste(a).split()) == " ".join(unpaste(b).split())


def derived_from(path):
    """Previous transcript of a session born from a /clear (`derived-from` entry, `via: clear`), otherwise None."""
    try:
        with path.open("rb") as f:
            for _, line in zip(range(40), f):
                if b'"derived-from"' in line:
                    for s in json.loads(line).get("sessions") or []:
                        if s.get("via") == "clear" and re.fullmatch(r"[\w-]{8,64}", str(s.get("id", ""))):
                            prev = path.parent / f"{s['id']}.jsonl"
                            return prev if prev.is_file() else None
    except (OSError, json.JSONDecodeError):
        pass
    return None


AUTO_IDLE2 = int(os.environ.get("MAESTRO_RESET_IDLE2", "3000"))          # s without a Director message (before the cache expires, 1 h)
AUTO_FACTOR = float(os.environ.get("MAESTRO_RESET_FACTOR", "40"))        # 10 min threshold = B + sqrt(factor*B*g): rewriting B costs about 2x, re-reading from cache about 0.1x
AUTO_MARGIN = int(os.environ.get("MAESTRO_RESET_MARGIN", "10000"))       # seuil 50 min = B + marge
BASE_DEFAULT = int(os.environ.get("MAESTRO_RESET_BASE", "45000"))        # B inconnu
GROWTH_DEFAULT = int(os.environ.get("MAESTRO_RESET_GROWTH", "600"))      # g inconnu
GROWTH_MIN, GROWTH_MAX = 300, 1500                                       # bounds of g
COMPACT_DROP = 0.6                                                       # context < 60 % of the previous one = compaction: new B


def auto_thresholds(base, context, calls):
    """(B, g, 10 min threshold, 50 min threshold): B = context of the session's 1st call, g = average growth per call
    ((context - B) / calls, bounded), 10 min threshold = B + sqrt(factor*B*g), 50 min threshold = B + margin."""
    b = base or BASE_DEFAULT
    g = (context - b) / calls if base and calls > 1 and context and context > b else GROWTH_DEFAULT
    g = min(GROWTH_MAX, max(GROWTH_MIN, g))
    return b, g, round(b + (AUTO_FACTOR * b * g) ** 0.5), b + AUTO_MARGIN


class Transcript:
    """Incremental reading of the most recent transcript (appends only). After a /clear,
    Claude Code writes to a new file: we follow it keeping the messages already read,
    separated by a "new session" line."""

    def __init__(self):
        self.lock = threading.Lock()
        self.path, self.offset = None, 0
        self.items, self.tasks_by_tool = [], {}
        self.busy, self.model, self.last_ts = False, None, None
        self.model_ts = None  # ISO timestamp of the line that gave self.model (reply or /model)
        self.rc_url = None  # Remote Control address of the conversation (claude.ai/code/session_...)
        self.known = set()  # transcripts already seen: only a new file makes us switch session
        self.last_user = None  # like last_human, but kept from one session to the next (/clear): `absent` atom
        self._session_state()

    def _session_state(self):
        self.context = None     # tokens of the context at Maestro's last message
        self.base = None        # B: context at the 1st call after startup / cleanup / compaction
        self.calls = 0          # appels (messages d'API) depuis B, B compris
        self._mid = None        # id of the last counted message (one line per block: a single call)
        self.last_human = None  # ISO timestamp of the Director's last message
        self.turn_end = None    # ISO timestamp of the last turn end
        self.handoff_turn = False
        self.handoff_at = None  # ISO timestamp of the last [session cleanup] instruction received
        self.last_prompt = None  # ISO timestamp of the last prompt of any origin but that instruction (note_stale)
        self.queued = 0         # messages queued at Claude Code (enqueue - dequeue/remove), instruction included
        self.queue_ts = None    # last operation on the queue (a skewed count does not block for more than 10 min)

    def _reset(self, path):
        self.path, self.offset = path, 0
        self.items, self.tasks_by_tool = [], {}
        self.busy, self.model, self.model_ts, self.rc_url = False, None, None, None
        self._session_state()

    def _ingest(self, path, offset=0):
        """Reads the complete lines of `path` from `offset`; returns the new position."""
        new = lines.Lines(path, offset)
        for line in new:
            try:
                self._add(json.loads(line))
            except (json.JSONDecodeError, AttributeError, TypeError):
                continue
        return new.offset

    def _new_session(self, ts):
        if self.items and self.items[-1]["k"] == "session":
            self.items.pop()  # session left empty: a single line
        self.items.append({"id": f"session-{ts}", "k": "session", "ts": ts})
        self.busy = False
        self._session_state()

    def refresh(self):
        with self.lock:
            files = sorted(TRANSCRIPTS.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
            if not files:
                return
            fresh = [p for p in files if p not in self.known]
            self.known.update(files)
            if self.path is None or not self.path.exists():
                # Startup: the history from before a cleanup stays viewable
                path = files[-1]
                chain, prev = [], derived_from(path)
                while prev and len(chain) < 3 and prev not in chain:
                    chain.append(prev)
                    prev = derived_from(prev)
                self._reset(path)
                for old in reversed(chain):
                    self._ingest(old)
                    self._new_session(dt.datetime.fromtimestamp(old.stat().st_mtime, dt.timezone.utc).isoformat())
            elif fresh:
                # /clear (or new conversation): new file. The old one may still be written
                # afterwards (cost): we only look at files that appeared since.
                # Remote Control keeps the same address (same bridge): rc_url kept.
                self._ingest(self.path, self.offset)  # end of the old session not yet read
                self.path, self.offset = fresh[-1], 0
                self._new_session(dt.datetime.now(dt.timezone.utc).isoformat())
            path = self.path
            size = path.stat().st_size
            if size < self.offset:
                self._reset(path)
            if size == self.offset:
                return
            self.offset = self._ingest(path, self.offset)
            del self.items[:-CHAT_LIMIT * 2]

    def _add(self, d):
        t, msg = d.get("type"), d.get("message")
        ts = d.get("timestamp")
        if ts:
            self.last_ts = ts
        a = d.get("attachment")
        if t == "attachment" and isinstance(a, dict) and a.get("type") == "queued_command" \
                and not _flatten(a.get("prompt")).startswith(HANDOFF_TAGS):
            self.last_prompt = ts  # absorbed during a turn, whatever its origin
        if t in ("user", "system"):
            chosen = model_set(d.get("content") if t == "system" else _flatten((msg or {}).get("content")))
            if chosen is not None:
                self.model, self.model_ts = chosen or None, ts
        if t == "user" and isinstance(msg, dict) and (d.get("isCompactSummary")
                                                      or _flatten(msg.get("content")).startswith(COMPACT_PREFIX)):
            # Summary unreadable for the Director: a discreet line, without the content
            self.items.append({"id": d.get("uuid"), "k": "compact", "ts": ts})
        elif t == "user" and isinstance(msg, dict) and not d.get("isMeta"):
            content = msg.get("content")
            if isinstance(content, str):
                texts = [content]
            else:
                texts = [b.get("text", "") for b in content if b.get("type") == "text"]
                for b in content:
                    if b.get("type") == "tool_result" and b.get("tool_use_id") in self.tasks_by_tool:
                        res = _flatten(b.get("content"))
                        it = self.tasks_by_tool[b["tool_use_id"]]
                        if (m := SLIPPED.search(res)) and it.get("msg"):
                            it["slip"] = next(g for g in m.groups() if g)
                        elif m := LAUNCHED.search(res) or QUEUED.search(res):
                            it["task_id"] = m.group(1)
                        else:  # nothing started (cost_guard, validation error, denied call…): card "refused"
                            why = next((ln.strip() for ln in REFUSAL_WRAP.sub("", res).splitlines() if ln.strip()), "")
                            it["refused"] = why[:300] or "?"
                if any(b.get("type") == "tool_result" for b in content):
                    self.busy = True
            for text in texts:
                text = unpaste(text)
                origin = (d.get("origin") or {}).get("kind")
                tech = tech_kind(text, origin) if text else "hide"
                if tech == "hide":
                    if text.startswith("<task-notification") or origin == "task-notification":
                        self.busy, self.last_prompt = True, ts  # Maestro takes over again (end of wait-any.sh...)
                    continue
                if tech:
                    # Discreet grey line, does not count as a Director message
                    self.items.append({"id": d.get("uuid"), "k": tech, "text": text[:400], "ts": ts})
                    if tech == "interrupt":
                        self.busy = False
                        continue
                elif text.startswith(HANDOFF_TAGS):
                    # Desk instruction before a cleanup: a discreet line; the reply ("ready") is silenced
                    self.items.append({"id": d.get("uuid"), "k": "handoff", "ts": ts})
                    self.handoff_turn, self.handoff_at = True, ts
                elif tag := i18n.starts("event", text):
                    # Wake-up by the observer: discreet line, does not count as a Director message
                    self.items.append({"id": d.get("uuid"), "k": "event", "text": text[len(tag):].strip(), "ts": ts})
                elif tag := i18n.starts("meeting", text):
                    # Plan of a meeting handed over by the desk: discreet line (opens the meeting), not the Director
                    m = MEETING_ID.search(text)
                    self.items.append({"id": d.get("uuid"), "k": "meeting", "text": text[len(tag):].strip()[:400],
                                       "meeting": m.group(0) if m else None, "ts": ts})
                else:
                    self.items.append({"id": d.get("uuid"), "k": "user", "text": text, "ts": ts})
                    self.last_human, self.handoff_turn = ts, False
                    self.last_user = ts
                if not text.startswith(HANDOFF_TAGS):
                    self.last_prompt = ts
                self.busy = True
        elif t == "queue-operation":
            op = d.get("operation")
            self.queued = self.queued + 1 if op == "enqueue" else max(0, self.queued - 1) if op in ("dequeue", "remove") else self.queued
            self.queue_ts = ts
        elif t == "attachment" and (mid_turn_prompt(d) or "").startswith(HANDOFF_TAGS):
            # Instruction absorbed during a turn: never counted as a Director message
            self.items.append({"id": d.get("uuid"), "k": "handoff", "ts": ts})
            self.handoff_turn, self.handoff_at = True, ts
        elif t == "attachment" and mid_turn_prompt(d) and not mid_turn_prompt(d).startswith((*EVENT_TAGS, *MEETING_TAGS)) \
                and not tech_kind(unpaste(mid_turn_prompt(d))):
            # Director message that arrived during a turn: never written as a "user" line
            self.items.append({"id": d.get("uuid"), "k": "user", "text": unpaste(mid_turn_prompt(d)), "ts": ts})
            self.last_human, self.handoff_turn = ts, False
            self.last_user = ts
        elif t == "assistant" and isinstance(msg, dict):
            m = msg.get("model") or ""
            if m.startswith("claude-") and not d.get("isSidechain"):  # not "<synthetic>" (API error), not a sub-agent
                self.model, self.model_ts = m, ts
            u = msg.get("usage")
            if isinstance(u, dict) and not d.get("isSidechain"):
                ctx = sum(int(u.get(k) or 0) for k in
                          ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
                if ctx and (msg.get("id") is None or msg.get("id") != self._mid):
                    self._mid = msg.get("id")
                    if self.base is None or (self.context and ctx < self.context * COMPACT_DROP):  # start or compaction
                        self.base, self.calls = ctx, 1
                        print(i18n.t("srv.nettoyage_auto_b_premier_appel_apres", ctx), file=sys.stderr, flush=True)
                    else:
                        self.calls += 1
                self.context = ctx or self.context
            for i, b in enumerate(msg.get("content") or []):
                if b.get("type") == "text" and b.get("text", "").strip() and self.handoff_turn:
                    continue
                if b.get("type") == "text" and b.get("text", "").strip():
                    text, say, about = split_say(b["text"].strip())
                    text, sugg = split_suggestion(text)
                    extra = {**({"suggest": sugg} if sugg else {}), **({"say": {"text": say, "at": ts, "about": about}} if say else {})}
                    if text:
                        item = {"id": f"{d.get('uuid')}-{i}", "k": "maestro", "text": text, "ts": ts, **extra}
                        self.items.append(item)
                    elif extra:  # block reduced to hidden comments: they go to the preceding Maestro message
                        prev = next((x for x in reversed(self.items) if x["k"] == "maestro"), None)
                        if prev is not None:
                            prev.update(extra)
                elif b.get("type") == "tool_use" and b.get("name", "").endswith(("__run_task", "__follow_up")):
                    inp = b.get("input") or {}
                    item = {"id": b.get("id"), "k": "task", "ts": ts, "task_id": None,
                            "project": inp.get("project"), "parent": inp.get("task_id"),
                            "text": (inp.get("prompt") or inp.get("message") or "")[:400]}
                    if inp.get("message"):  # follow_up: full text kept in case the message is injected (chat card)
                        item["msg"] = str(inp["message"]).replace("\r\n", "\n").strip()[:4000]  # normalized like dispatch.slip
                    self.tasks_by_tool[b.get("id")] = item
                    self.items.append(item)
            self.busy = msg.get("stop_reason") != "end_turn"
            if not self.busy:
                self.turn_end = ts
        elif t == "system" and d.get("subtype") == "turn_duration":
            self.busy, self.turn_end = False, ts
        elif t == "system" and d.get("subtype") == "bridge_status":
            url = d.get("url") or ""
            if RC_URL.fullmatch(url):
                self.rc_url = url

    def snapshot(self):
        self.refresh()
        with self.lock:
            busy = self.busy
            if busy and self.path and time.time() - self.path.stat().st_mtime > 600:
                busy = False  # nothing written for 10 min: turn interrupted
            return {"items": self.items[-CHAT_LIMIT:], "busy": busy, "model": self.model, "model_ts": self.model_ts, "rc_url": self.rc_url,
                    "context": self.context, "base": self.base, "calls": self.calls, "last_human": self.last_human, "last_user": self.last_user,
                    "turn_end": self.turn_end, "handoff_at": self.handoff_at, "last_prompt": self.last_prompt,
                    "queued": self.queued if (iso_age(self.queue_ts) or 1e9) < 600 else 0}


def _flatten(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(c.get("text", "") for c in content if isinstance(c, dict))
    return ""


TRANSCRIPT = Transcript()


# ---------- tasks, machines ----------

def question_of(out):
    return dispatch.question_of((out or {}).get("result"))


# ---------- title of a task ----------
# Maestro opens each prompt with "# <short title>". Otherwise: title of the parent task (follow-up),
# or quote "..." from the Director, or first sentence describing the work (preambles ignored).
TITLE_MAX = 60
QUOTE = re.compile(r"«\s*(.+?)\s*»", re.S)
PREAMBLE = re.compile(
    r"^(d'autres|une autre|plusieurs autres?) (tâches?|sessions?)\b"
    r"|^(lecture seule|ne (touche|pousse|merge|déploie|fais|modifie|lance)|fais tout ton travail|crée ton propre worktree"
    r"|travaille (dans|en)|personne ne regarde|tu es lancé)\b"
    r"|^git |^\(rappel"
    r"|^(merci|bon travail|parfait|très bien|bravo|super|ok|d'accord)\b[\s.!,]*$"
    r"|^(contexte|à faire|contraintes?|consignes?)\b"
    r"|^tâche\s*:?$", re.I)
def _persona_alt(words):
    """Regex alternation of persona words, first letter in either case ("Director" -> [Dd]irector)."""
    return "|".join(f"[{w[0].upper()}{w[0].lower()}]{re.escape(w[1:])}" for w in dict.fromkeys(words) if w)


USER_TITLE = dispatch.settings.get("user_title")  # persona (settings user_title, user_aliases)
USER_ALIASES = [a for a in dispatch.settings.get("user_aliases") if isinstance(a, str) and a]
_TITLE_ALT = _persona_alt([USER_TITLE])
_NAMES_ALT = _persona_alt(USER_ALIASES)
# "Demande du Director :", "Sujet, demandé par le Director :" (aliases: old tasks)
USER_LABEL = re.compile(r"^[^:«]{0,40}\b(?:" + _persona_alt([USER_TITLE, *USER_ALIASES]) + r")\b[^:«]{0,25}:\s+")
# "le Director demande : « ... »" (alias without article)
USER_QUOTE = re.compile(r"\b(?:" + (_NAMES_ALT + "|" if _NAMES_ALT else "") + r"[Ll]e (?:" + _TITLE_ALT + r"))\b"
                        r"[^«.:]{0,45}:\s*«\s*(.{15,}?)\s*»", re.S)
TITLES = {}  # id -> title (the prompt of a task does not change)


def _clean(s):
    s = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", s)
    s = s.replace("**", "").replace("`", "").replace("’", "'")
    return " ".join(s.split()).strip()


def _shorten(s):
    s = s.strip(" .:;,")
    s = s[:1].upper() + s[1:]
    if len(s) <= TITLE_MAX:
        return s
    cut = s[:TITLE_MAX - 1]
    i = cut.rfind(" ")
    return (cut[:i] if i >= 40 else cut).rstrip(" ,;:—-") + "…"


def _sentences(text):
    """Sentences that may describe the work (preambles, context, code and subheadings discarded)."""
    for line in text.splitlines():
        line = _clean(line)
        if not line or line[0] in "{[$~<" or re.match(r"(?:contexte|context)\b", line, re.I):  # context: paragraph skipped
            continue
        quotes = []  # quotes are not split into sentences
        masked = QUOTE.sub(lambda m: quotes.append(m.group(1)) or f"\x00{len(quotes) - 1}\x00", line)
        for sent in re.split(r"(?<=[.!?])\s+", masked):
            sent = re.sub(r"\x00(\d+)\x00", lambda m: f"« {quotes[int(m.group(1))]} »", sent).strip()
            if len(sent) >= 8 and not PREAMBLE.search(sent) and not sent.endswith(":"):
                yield sent


def guess_title(text):
    """Readable title taken from the prompt, without an LLM: Director's quote, otherwise "Demande du Director : ...",
    otherwise first sentence describing the work."""
    sents = list(_sentences(text))
    for s in sents:
        m = USER_QUOTE.search(s)
        if m:
            return _shorten(m.group(1))
    for s in sents:
        if USER_LABEL.match(s):
            return _shorten(USER_LABEL.sub("", s))
    if sents:
        q = next((q for q in QUOTE.findall(sents[0]) if len(q) >= 15), None)
        return _shorten(q or sents[0])
    return ""


def task_title(d, meta):
    tid = meta.get("task_id", d.name)
    if tid not in TITLES:
        try:
            text = TASK_SPLIT.split((d / "prompt.txt").read_text(encoding="utf-8", errors="replace"), 1)[-1]
        except OSError:
            text = meta.get("prompt_preview", "")
        first = next((l.strip() for l in text.splitlines() if l.strip()), "")
        first = next((first.removesuffix(s) for s in (DIRECT_SUFFIX, *OLD_DIRECT_SUFFIXES) if first.endswith(s)), first)  # direct message: same title as the task, flagged separately
        title = _shorten(_clean(first[2:])) if first.startswith("# ") else ""
        parent = meta.get("parent")
        if not title and parent and re.fullmatch(r"[\w-]{1,64}", parent):
            try:
                pd = dispatch.task_dir(parent)
                title = task_title(pd, dispatch.read_meta(pd))
            except (ValueError, OSError, json.JSONDecodeError):
                pass
        TITLES[tid] = title or guess_title(text) or meta.get("project", tid)
    return TITLES[tid]


def task_row(d, meta, st, now):
    out = dispatch.read_output(d) if st != "running" else None
    try:
        started = time.mktime(time.strptime(meta["started"], "%Y-%m-%d %H:%M:%S"))
    except (KeyError, ValueError):
        started = now
    exit_file = d / "exit"
    ended = exit_file.stat().st_mtime if exit_file.exists() else None
    return {
        "id": meta["task_id"], "title": task_title(d, meta), "project": meta["project"], "machine": meta["machine"], "state": st,
        "seen": bool(meta.get("seen")), "parent": meta.get("parent"), "direct": bool(meta.get("direct")),
        "leftover": (d / "leftover").exists(),
        "prompt": meta.get("prompt_preview", ""),
        "age": round(now - started), "duration": round((ended or now) - started),
        "ended_ago": round(now - ended) if ended else None,
        "question": question_of(out) if st == "needs_input" else "",
        "blocked": dispatch.blocked_of(d, st) if st == "running" else None,  # worker ATTENTE: line (docs/tasks.md#blocked-tasks)
        "dismissed": dismissed_of(meta) if st == "needs_input" else None,
        "files": files.public(files.task_extract(out, meta)),
        "cause": unreachable_cause(meta, st, short=True),
        **quota_info(meta, st),
    }


def unreachable_cause(meta, st, short=False):
    """Failure because the PC stopped answering (`unreachable`, docs/tasks.md#unreachable-machine): the sentence the
    desk shows before the raw ssh error, otherwise "". The Producer's text (core.unreachable_text) names its tools.
    short: the lists' version (history, chat card), the windows have the full one."""
    u = meta.get("unreachable")
    if st not in ("failed", "interrupted") or not isinstance(u, dict) or meta.get("survival_cut"):
        return ""
    machine, hm = u.get("machine") or meta.get("machine"), lambda t: time.strftime("%H:%M", time.localtime(t or 0))
    lost = hm(u.get("at") if u.get("ssh") else u.get("since"))
    if u.get("back"):
        back = hm(u["back"])
        return i18n.t("srv.pc_injoignable_revenu_court", machine, lost, back) if short else \
            i18n.t("srv.pc_injoignable_revenu", machine, lost, back)
    if short:
        return i18n.t("srv.pc_injoignable_court", machine, lost)
    if u.get("ssh"):
        return i18n.t("srv.pc_injoignable_coupure", machine, hm(u.get("at")))
    return i18n.t("srv.pc_injoignable_depuis", machine, hm(u.get("since")), u.get("minutes"))


def quota_info(meta, st):
    """Quota queue / rerouting (dispatch, docs/quota.md): texts for the desk."""
    res = {}
    q = meta.get("queued") if st == "queued" else None
    if isinstance(q, dict):
        res["queued"] = str(q.get("why") or "quota")
        if q.get("wait") == "session":  # follow-up waiting for the task that uses its session: nothing to do with quota
            res["waits_task"] = str(q.get("blocker") or "?")
    fq = meta.get("from_queue")
    if isinstance(fq, dict) and fq.get("waited_s") is not None:
        res["waited"] = round(fq["waited_s"])
    if meta.get("rerouted_from"):
        res["rerouted"] = str(meta["rerouted_from"])
    return res


def dismissed_of(meta):
    """Question dismissed (dispatch.dismiss_question): {at, note}, otherwise None."""
    d = meta.get("dismissed")
    return {"at": str(d.get("at", "")), "note": str(d.get("note", ""))} if isinstance(d, dict) else None


def task_dirs():
    """Task folders, from most recent to oldest."""
    return sorted((d for d in dispatch.TASKS.iterdir() if (d / "meta.json").exists()), reverse=True)


def _answers(d, meta, st=None):
    """Tasks whose question no longer waits because of this one: its parent; a report sent back to its lead for the format of its
    card (`card_return`) only while the send-back stands in for it (dispatch.card_holds): otherwise its card is shown again."""
    back, parent = meta.get("card_return"), meta.get("parent")
    res = {parent} if parent and parent != back else set()
    if back:
        try:
            if dispatch.card_holds(d, meta, st or dispatch.state_of(d)):
                res.add(back)
        except (OSError, ValueError):
            pass
    return res


def list_tasks(limit=40, dirs=None):
    rows, answered = [], set()
    now = time.time()
    for d in (task_dirs() if dirs is None else dirs)[:limit]:
        try:
            meta, st = dispatch.read_meta(d), dispatch.state_of(d)
        except (OSError, json.JSONDecodeError):
            continue
        mine = _answers(d, meta, st)
        answered |= mine
        rows.append({**task_row(d, meta, st, now), "answers": sorted(mine)})
    for r in rows:
        r["answered"] = r["id"] in answered or bool(r.get("dismissed"))
    return rows


# History per PC (PC card): beyond the 40 recent tasks, the oldest ones of each machine
# up to MACHINE_HIST per machine. Machine and parent of a folder do not change (cache without end);
# the row of a finished task is kept as long as its files do not move (out.json can weigh MBs).
MACHINE_HIST = 20
_DIR_INFO = {}   # folder name -> (machine, parent, card_return)
_OLD_ROWS = {}   # folder name -> (file signature, row without durations, started, ended)


def _dir_info(d):
    info = _DIR_INFO.get(d.name)
    if info is None:
        meta = dispatch.read_meta(d)
        info = _DIR_INFO[d.name] = (meta.get("machine"), meta.get("parent"), meta.get("card_return"))
    return info


def _sig(d):
    sig = []
    for n in ("meta.json", "exit", "out.json", "leftover"):
        try:
            st = (d / n).stat()
            sig.append((st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append(None)
    return tuple(sig)


def _old_row(d, now):
    sig, hit = _sig(d), _OLD_ROWS.get(d.name)
    if hit and hit[0] == sig:
        row = dict(hit[1])
    else:
        meta, st = dispatch.read_meta(d), dispatch.state_of(d)
        row = task_row(d, meta, st, now)
        if st != "running":
            started = now - row["age"]
            ended = started + row["duration"] if row["ended_ago"] is not None else None
            _OLD_ROWS[d.name] = (sig, {**row, "_started": started, "_ended": ended})
            return row
    started, ended = row.pop("_started"), row.pop("_ended")
    row.update(age=round(now - started), duration=round((ended or now) - started),
               ended_ago=round(now - ended) if ended is not None else None)
    return row


def older_tasks(tasks, dirs, limit=40, per=MACHINE_HIST):
    """Tasks outside the `limit` most recent, to complete the history of each machine up to `per`."""
    count, parents, picked = {}, set(), []
    for t in tasks:
        count[t["machine"]] = count.get(t["machine"], 0) + 1
        parents |= set(t.get("answers") or ())
    now = time.time()
    for d in dirs[limit:]:
        try:
            machine, parent, back = _dir_info(d)
            parents |= _answers(d, dispatch.read_meta(d) if back else {"parent": parent})
        except (OSError, json.JSONDecodeError):
            continue
        if count.get(machine, 0) >= per:
            continue
        try:
            row = _old_row(d, now)
        except (OSError, json.JSONDecodeError, KeyError):
            continue
        count[machine] = count.get(machine, 0) + 1
        picked.append(row)
    for r in picked:
        r["answered"] = r["id"] in parents or bool(r.get("dismissed"))
    live = {d.name for d in dirs}
    for k in [k for k in _OLD_ROWS if k not in live]:
        del _OLD_ROWS[k]
    return picked


ACTIVITY_TAIL = 96 * 1024
TOOL_ARG = ("command", "file_path", "path", "pattern", "url", "query", "description", "prompt")


def _tool_line(b):
    inp = b.get("input") if isinstance(b.get("input"), dict) else {}
    arg = next((inp[k] for k in TOOL_ARG if isinstance(inp.get(k), str) and inp[k].strip()), "")
    return {"k": "tool", "name": str(b.get("name", "?"))[:60], "text": " ".join(arg.split())[:240]}


def activity(d, limit=14):
    """Latest actions of the worker, read from the end of the stream-json flow (out.json):
    assistant texts and tool calls, from oldest to newest."""
    out = d / "out.json"
    try:
        size = out.stat().st_size
        with out.open("rb") as f:
            f.seek(max(0, size - ACTIVITY_TAIL))
            lines = f.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    if size > ACTIVITY_TAIL:
        lines = lines[1:]  # first line probably cut
    res = []
    for line in lines:
        if '"assistant"' not in line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = ev.get("message") if isinstance(ev, dict) and ev.get("type") == "assistant" else None
        for b in (msg or {}).get("content") or []:
            if b.get("type") == "text" and b.get("text", "").strip():
                res.append({"k": "text", "text": b["text"].strip()[-600:]})
            elif b.get("type") == "tool_use":
                res.append(_tool_line(b))
    return res[-limit:]


def task_detail(task_id):
    if not re.fullmatch(r"[\w-]{1,64}", task_id):
        raise ValueError(i18n.t("srv.identifiant_invalide"))
    d = dispatch.task_dir(task_id)
    st = dispatch.state_of(d)  # before read_meta: may close the task (leftover)
    meta, out = dispatch.read_meta(d), dispatch.read_output(d)
    prompt = (d / "prompt.txt").read_text(encoding="utf-8", errors="replace")
    prompt = TASK_SPLIT.split(prompt, 1)[-1]
    res = {"id": task_id, "title": task_title(d, meta), "state": st, "project": meta["project"], "machine": meta["machine"],
           "started": meta.get("started"), "parent": meta.get("parent"), "direct": bool(meta.get("direct")),
           "leftover": bool(meta.get("leftover_processes")), "prompt": prompt[:20000], "session": (out or {}).get("session_id") or meta.get("session_id"),
           "result": ((out or {}).get("result") or "")[:30000], "activity": activity(d)}
    try:  # core.run_model: absent from a dispatch older than the desk
        used = dispatch.run_model(d)
    except AttributeError:
        used = ""
    res.update(model=meta.get("model") or "", effort=meta.get("effort") or "", model_used=used,
               dismissed=dismissed_of(meta) if st == "needs_input" else None)
    res.update(quota_info(meta, st), cause=unreachable_cause(meta, st))
    if st == "interrupted":
        try:  # core.interruption_of: absent from a dispatch older than the desk
            res["interrupted"] = dispatch.interruption_of(d)
        except AttributeError:
            pass
    if st in ("failed", "interrupted") and (d / "err.log").exists():
        res["errors"] = (d / "err.log").read_text(encoding="utf-8", errors="replace")[-3000:]
    if meta.get("launcher_lost") and hasattr(dispatch, "launcher_lost_text"):
        res["errors"] = (dispatch.launcher_lost_text(meta) + "\n" + res.get("errors", "")).strip()
    res["files"] = DOCS.annotate(task_id, files.public(files.task_extract(out, meta)))
    res["slips"] = slips_view(d, meta)
    res["usage"] = usage_view(d, meta, out)
    return res


def usage_view(d, meta, out):
    """Context, tokens and API-equivalent cost of the task (core.task_usage, docs/tasks.md#consumption); None
    when unknown or with a dispatch older than the desk. Never breaks the window."""
    try:
        return dispatch.task_usage(d, meta, out)
    except AttributeError:
        return None
    except Exception:  # noqa: BLE001 - a malformed out.json must not hide the task
        return None


def slips_view(d, meta):
    """Injected messages of the task for its window: who, when, text, state (pending | read | late | sent |
    dropped), read time, follow-up task."""
    try:  # core.slips_of: absent from a dispatch older than the desk
        slips = dispatch.slips_of(d, meta)
    except AttributeError:
        return []
    return [{"at": s.get("at"), "by": s.get("by"), "text": (s.get("text") or "")[:4000], "state": s["state"],
             "read_at": s.get("read_at"), "sent_to": s.get("sent_to")} for s in slips]


def task_file(task_id, n, kept=True):
    """File n cited in the task report: copy kept for a Director box (kept), otherwise read in
    place (local machine) or copied from the PC."""
    if not re.fullmatch(r"[\w-]{1,64}", task_id or "") or not re.fullmatch(r"\d{1,3}", n or ""):
        raise files.FileError(400, i18n.t("srv.parametres_invalides"))
    local = KEEP.task_file(task_id, n) if kept else None
    try:
        d = dispatch.task_dir(task_id)
    except ValueError as e:
        raise files.FileError(404, str(e))
    meta, out = dispatch.read_meta(d), dispatch.read_output(d)
    entries = files.task_extract(out, meta)
    if int(n) >= len(entries):
        raise files.FileError(404, i18n.t("srv.fichier_non_cite_dans_le_compte"))
    machine = dispatch.load_config()["machines"].get(meta["machine"])
    if not machine:
        raise files.FileError(404, i18n.t("srv.machine_inconnue", meta['machine']))
    entry = entries[int(n)]
    files.refuse_sensitive(entry["path"])  # also a copy kept for a box
    if local:
        return entry, local
    return entry, FILE_CACHE.get(task_id, int(n), entry, machine, name=meta["machine"])


COPYING = {}  # (task, n) -> (thread, result): copies of large files in progress, continued after the 202 answer
COPYING_LOCK = threading.Lock()
COPY_WAIT = 50  # s: below the ~100 s after which a reverse proxy such as Cloudflare cuts (524) a slow answer


def task_file_wait(task_id, n, wait=None):
    """task_file, with the copy from the PC in a thread: past `wait` s, FileError 202 "copy in progress" (the copy goes
    on; the browser asks again and joins the same copy, never a second scp; docs/architecture.md#flow)."""
    key = (task_id, n)
    with COPYING_LOCK:
        cur = COPYING.get(key)
        if cur is None:
            res = {}

            def work():
                try:
                    res["v"] = task_file(task_id, n)
                except BaseException as e:  # noqa: BLE001  (handed to the caller)
                    res["e"] = e

            cur = COPYING[key] = (threading.Thread(target=work, daemon=True), res)
            cur[0].start()
    cur[0].join(COPY_WAIT if wait is None else wait)
    if cur[0].is_alive():
        raise files.FileError(202, i18n.t("srv.copie_en_cours_depuis_le_pc"))
    with COPYING_LOCK:
        if COPYING.get(key) is cur:
            del COPYING[key]
    if "e" in cur[1]:
        raise cur[1]["e"]
    return cur[1]["v"]


# ---------- addressing a task from its window ----------
# "Where are you at?": Haiku reads the request and the end of the worker's flow, without tools; the task is
# not touched. "Send to the worker": dispatch follow_up (same session), marked direct.

class Busy(Exception):
    """Request refused for now (guard against repeated clicks) -> 429."""


TASK_ID = re.compile(r"[\w-]{1,64}")
CLAUDE = os.environ.get("MAESTRO_CLAUDE") or shutil.which("claude") or str(HOME / ".local/bin/claude")
ASK_TAIL = 1024 * 1024    # end of out.json read
ASK_CONTEXT = 30_000      # characters of activity given to the model
ASK_PROMPT = 8_000        # characters of the request
ASK_QUESTION_MAX = 500
ASK_COOLDOWN = 15         # s between two questions on the same task
ASK_PARALLEL = 2          # simultaneous questions, all tasks combined
ASK_DEFAULT = prompts.render("ask_default", "desk", i18n.lang())  # prompts/desk/<lang>.md
ASK_SYSTEM = prompts.render("ask_system", "desk", i18n.lang())  # persona (user_title, assistant_title) filled in
ASK_ARGS = ["-p", "--model", "haiku", "--no-session-persistence", "--tools", "", "--strict-mcp-config",
            "--setting-sources", "", "--system-prompt", ASK_SYSTEM]
ASK_LOCK = threading.Lock()
ASKING, ASKED = set(), {}  # tasks being queried right now; task_id -> end of the last question


def _event_lines(ev):
    """Readable lines of a stream-json event: texts, tool calls, results (truncated)."""
    msg = ev.get("message") if isinstance(ev.get("message"), dict) else {}
    content = msg.get("content") if isinstance(msg.get("content"), list) else []
    if ev.get("type") == "assistant":
        for b in content:
            if b.get("type") == "text" and b.get("text", "").strip():
                yield (i18n.t("srv.worker") + " ") + b["text"].strip()[-2000:]
            elif b.get("type") == "tool_use":
                t = _tool_line(b)
                yield f"[{t['name']}] {t['text']}"
    elif ev.get("type") == "user":
        for b in content:
            if b.get("type") == "tool_result":
                text = " ".join(_flatten(b.get("content")).split())
                if text:
                    yield (("  " + i18n.t("srv.erreur") + " ") if b.get("is_error") else "  → ") + text[:400]
    elif ev.get("type") == "result":
        yield (i18n.t("srv.resultat_final") + " ") + str(ev.get("result") or "")[-4000:]


def ask_context(d):
    """End of the worker's activity as text, bounded to ASK_CONTEXT characters."""
    out = d / "out.json"
    try:
        size = out.stat().st_size
        with out.open("rb") as f:
            f.seek(max(0, size - ASK_TAIL))
            lines = f.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    if size > ASK_TAIL:
        lines = lines[1:]  # first line probably cut
    res = []
    for line in lines:
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(ev, dict):
            res.extend(_event_lines(ev))
    return "\n".join(res)[-ASK_CONTEXT:]


def maestro_token_fresh():
    """Maestro's access token still valid for 5 min: the web service's claude (read-only home)
    must never renew it itself, it could not save the new one."""
    exp = read_json(HOME / ".claude/.credentials.json").get("claudeAiOauth", {}).get("expiresAt")
    return not isinstance(exp, (int, float)) or exp / 1000 > time.time() + 300


def ask_task(task_id, question):
    if not TASK_ID.fullmatch(task_id):
        raise ValueError(i18n.t("srv.identifiant_invalide"))
    question = " ".join(question.split())[:ASK_QUESTION_MAX] or ASK_DEFAULT
    d = dispatch.task_dir(task_id)
    with ASK_LOCK:
        if task_id in ASKING:
            raise Busy(i18n.t("srv.une_question_est_deja_en_cours"))
        wait = ASKED.get(task_id, 0) + ASK_COOLDOWN - time.time()
        if wait > 0:
            raise Busy(i18n.t("srv.attends_s_avant_de_reposer_une", int(wait) + 1))
        if len(ASKING) >= ASK_PARALLEL:
            raise Busy(i18n.t("srv.d_autres_questions_sont_en_cours"))
        ASKING.add(task_id)
    try:
        if not maestro_token_fresh():
            raise RuntimeError(i18n.t("m_aside.connexion_du_producer_en_cours_de"))
        meta, st = dispatch.read_meta(d), dispatch.state_of(d)
        prompt = TASK_SPLIT.split((d / "prompt.txt").read_text(encoding="utf-8", errors="replace"), 1)[-1]
        try:
            ago = f"{round((time.time() - (d / 'out.json').stat().st_mtime) / 60)} min"
        except OSError:
            ago = i18n.t("srv.aucune_activite_recue")
        context = ask_context(d) or i18n.t("srv.rien_recu_du_worker_pour_l")
        text = (i18n.t("srv.tache_projet_pc_etat_lancee_le", task_id, meta['project'], meta['machine'], st, meta.get('started'), time.strftime('%Y-%m-%d %H:%M:%S'), ago, prompt[:ASK_PROMPT], context, question))
        try:
            r = subprocess.run([CLAUDE, *ASK_ARGS], input=text, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=120, cwd=str(HOME))
        except subprocess.TimeoutExpired:
            raise RuntimeError(i18n.t("srv.pas_de_reponse_du_modele_en"))
        except OSError as e:
            raise RuntimeError(i18n.t("srv.claude_introuvable", e))
        answer = r.stdout.strip()
        if r.returncode != 0 or not answer:
            raise RuntimeError((i18n.t("m_aside.le_modele_n_a_pas_repondu") + " ") + ((r.stderr or r.stdout).strip().splitlines() or ["?"])[-1][:300])
        return {"answer": answer[:2000], "question": question, "at": time.time()}
    finally:
        with ASK_LOCK:
            ASKING.discard(task_id)
            ASKED[task_id] = time.time()


DIRECT_SUFFIX = i18n.marker("direct")  # "(message direct du Director)" / "(direct message from the Director)"
OLD_DIRECT_SUFFIXES = (*(s for s in i18n.forms("direct") if s != DIRECT_SUFFIX),  # autre langue
                       *(f" (message direct {'de' if a[:1].isupper() else 'du'} {a})"  # tasks from before 2026-12-08
                         for a in USER_ALIASES))
FOLLOW_STATES = ("done", "needs_input", "failed", "interrupted")
FOLLOW_LOCK = threading.Lock()


WORKER_ATTACH_MAX = 10  # like app.js PIECES_MAX


def worker_attachments(machine_name, atts):
    """Director's attachments for a worker (message to the lead, meeting): "date/name" of /api/upload, never a free
    path, copied to the worker's PC (files.push_files, docs/attachments.md). Returns (one attachment line per file,
    to add after the text; the folders on the PC). Nothing to copy: ("", [])."""
    if not isinstance(atts, list):
        raise ValueError(i18n.t("srv.liste_attendue", "attachments"))
    if not atts:
        return "", []
    if len(atts) > WORKER_ATTACH_MAX:
        raise ValueError(i18n.t("srv.trop_de_pieces_jointes", WORKER_ATTACH_MAX))
    machine = dispatch.load_config()["machines"].get(machine_name)
    if not machine:
        raise ValueError(i18n.t("srv.machine_inconnue", machine_name))
    items = []
    for rel in atts:
        p, e = UPLOADS.local(str(rel))
        day, name = e["rel"].split("/", 1)
        items.append((p, day, name))
    pushed = files.push_files(machine, items, dispatch.OUTPUTS)
    return "\n".join(i18n.marker("attachment", pc) for pc, _ in pushed), list(dict.fromkeys(d for _, d in pushed))


def with_lines(text, lines):
    return "\n".join(x for x in ((text or "").strip(), lines) if x)


def direct_follow_up(task_id, text, attachments=None):
    """Director's message to the worker: dispatch follow_up (same session, linked task, visible to Maestro
    through `tasks`), marked direct in meta.json, if the task is finished or waiting for an answer; injected message
    (dispatch.slip) if the session is still running. Returns {task, mode: launch | slip[, via]}."""
    if not TASK_ID.fullmatch(task_id):
        raise ValueError(i18n.t("srv.identifiant_invalide"))
    text = text.replace("\r\n", "\n").strip()
    if not (text or attachments) or len(text) > MAX_MESSAGE:
        raise ValueError(i18n.t("core.message_vide_ou_trop_long"))
    with FOLLOW_LOCK:
        refuse_if_stopping()  # stop asked while waiting for the lock: nothing has started yet
        d = dispatch.task_dir(task_id)
        meta, st = dispatch.read_meta(d), dispatch.state_of(d)
        if attachments:  # copied to the task's PC before anything is sent: a failure sends nothing
            text = with_lines(text, worker_attachments(meta.get("machine", ""), attachments)[0])

        def inject(live):
            r = dispatch.slip(live, text, by=i18n.t("srv.le_director_bureau"), desk=True)
            return {"task": live, "mode": "slip", "via": r["via"]}

        live = dispatch.live_task(task_id) if st != "queued" else None
        if live:  # the session is running (this task or a follow-up): injected message, read as soon as possible
            return inject(live)
        if st not in FOLLOW_STATES:
            raise ValueError(i18n.t("srv.la_tache_doit_etre_finie_en"))
        session = (dispatch.read_output(d) or {}).get("session_id") or meta.get("session_id")
        for o in dispatch.TASKS.iterdir():  # two workers on the same session would get mixed up
            try:
                om = dispatch.read_meta(o)
            except (OSError, json.JSONDecodeError):
                continue
            if om.get("session_id") == session and not om.get("cancelled") and not (o / "exit").exists():
                raise ValueError(i18n.t("srv.une_suite_de_cette_tache_tourne", om.get('task_id')))
        prompt = f"# {task_title(d, meta)}{DIRECT_SUFFIX}\n\n{text}"
        try:
            return {"task": dispatch.resume(task_id, prompt, extra={"direct": True})["task_id"], "mode": "launch"}
        except dispatch.SessionBusy:  # resumed by the Producer or maestro-events meanwhile (another process)
            live = dispatch.live_task(task_id)
            if not live:
                raise
            return inject(live)


def dismiss_task(task_id, note=""):
    """"Dismiss" (desk): dispatch.dismiss_question, no token. Refusal (not pending) -> 400."""
    if not TASK_ID.fullmatch(task_id):
        raise ValueError(i18n.t("srv.identifiant_invalide"))
    with FOLLOW_LOCK:  # not at the same time as a direct message to the lead on the same task
        msg = dispatch.dismiss_question(task_id, note)
        d = dispatch.task_dir(task_id)
        return {"ok": True, "message": msg, "dismissed": dismissed_of(dispatch.read_meta(d))}


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


class QuotaScan:
    """Last Anthropic quota seen in the stream-json flow of each task (rate_limit_event).
    Incremental reading: only the bytes added since the last pass are read."""

    def __init__(self):
        self.seen = {}  # task_id -> [offset, quota, at]
        self.lock = threading.Lock()

    def latest(self, rows):
        res = {}  # machine -> {five_hour, seven_day, at}
        with self.lock:
            for r in rows:
                out = dispatch.TASKS / r["id"] / "out.json"
                try:
                    size, mtime = out.stat().st_size, out.stat().st_mtime
                except OSError:
                    continue
                entry = self.seen.setdefault(r["id"], [0, None, None])
                if size > entry[0]:
                    new = lines.Lines(out, entry[0])
                    for line in new:
                        if b'"rate_limit_event"' in line:
                            try:
                                q = dispatch.quota_of(json.loads(line))
                            except (json.JSONDecodeError, AttributeError):
                                q = None
                            if q:
                                entry[1], entry[2] = q, mtime
                    entry[0] = new.offset
                if entry[1] and (r["machine"] not in res or entry[2] > res[r["machine"]]["at"]):
                    res[r["machine"]] = {**entry[1], "at": entry[2]}
        return res


QUOTAS = QuotaScan()


def quotas(cfg, tasks, health):
    """Most recent quota of each account: task flows, daily check,
    periodic reading (quota.json, maestro-quota.timer). Shared by the machines of the account."""
    by_account = {}

    def keep(acc, q):
        if q and q.get("at") and (acc not in by_account or q["at"] > by_account[acc]["at"]):
            by_account[acc] = q

    account_of = lambda name: cfg["machines"].get(name, {}).get("account") or name
    for name, q in QUOTAS.latest(tasks).items():
        keep(account_of(name), q)
    for name, h in health.get("machines", {}).items():
        keep(account_of(name), h.get("quota"))
    for acc, q in read_json(dispatch.HOME / "quota.json").get("accounts", {}).items():
        keep(acc, q)
    return by_account


def machines(tasks):
    cfg = dispatch.load_config()
    health = read_json(dispatch.HOME / "health.json")
    by_account = quotas(cfg, tasks, health)
    metrics = read_json(dispatch.HOME / "metrics.json").get("machines", {})
    for name, m in metrics.items():  # same rule as the launches (docs/memory.md), not a second threshold in the page
        if name in cfg["machines"] and dispatch.memory_state(cfg, name)["state"] == "low":
            m["commit_low"] = True
    latest = {}
    for t in tasks:  # from most recent to oldest
        latest.setdefault(t["project"], t)
    res = []
    for name, m in cfg["machines"].items():
        projects = []
        for pname, p in cfg["projects"].items():
            if p["machine"] != name:
                continue
            t = latest.get(pname)
            st = "idle"
            if t:
                if t["state"] == "running":
                    st = "running"
                elif t["state"] == "needs_input" and not t["answered"]:
                    st = "question"
                elif t["state"] in ("done", "failed", "interrupted") and (not t["seen"] or (t["ended_ago"] or 1e9) < 3600):
                    st = t["state"]
            row = {"name": pname, "state": st}
            if dispatch.obsolete_of(p) is not None:  # hidden from the desk's project choices (docs/tasks.md#obsolete-projects)
                row["obsolete"] = True
            projects.append(row)
        mine = [t for t in tasks if t["machine"] == name]
        last = mine[0] if mine else None
        res.append({"name": name, "place": m.get("place", ""), "account": m.get("account", ""),
                    "health": health.get("machines", {}).get(name, {}), "projects": projects,
                    "running": sum(t["state"] == "running" for t in mine),
                    "last": last and {"project": last["project"], "title": last["title"], "state": last["state"], "age": last["age"],
                                      "ended_ago": last["ended_ago"]},
                    "quota": by_account.get(m.get("account") or name), "metrics": metrics.get(name)})
    maestro = by_account.get(dispatch.producer_account(cfg))
    return res, health.get("checked"), maestro


PLACE_RE = re.compile(r"[^\x00-\x1f\x7f<>]{1,40}")


def rename_machine(name, place):
    """Display name of a machine (place field of config.json). In-place write (same inode):
    the web service may only write this file (ReadWritePaths), not its folder."""
    place = " ".join(place.split())
    if not PLACE_RE.fullmatch(place):
        raise ValueError(i18n.t("srv.nom_vide_trop_long_40_max"))
    with CONFIG_LOCK:
        cfg = dispatch.load_config()
        if name not in cfg["machines"]:
            raise ValueError(i18n.t("srv.machine_inconnue_2"))
        cfg["machines"][name]["place"] = place
        dispatch.save_config(cfg)


CONFIG_LOCK = threading.Lock()


def maestro_expiry():
    """Expiry date of Maestro's login (nothing else is read from the file)."""
    oauth = read_json(HOME / ".claude/.credentials.json").get("claudeAiOauth", {})
    ms = oauth.get("refreshTokenExpiresAt")
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).isoformat() if ms else None


_HIST = {"key": None, "by": {}}


def loop_histories():
    """`historique` field of registry items (steps "|", folded by the desk),
    read only when the file changes."""
    try:
        st = open_loops.PATH.stat()
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        return {}
    if key != _HIST["key"]:
        data = read_json(open_loops.PATH)
        items = data.get("items") if isinstance(data, dict) else None
        _HIST["by"] = {it.get("id"): str(it["historique"])[:open_loops.MAX_TEXT] for it in items if isinstance(it, dict)
                       and it.get("historique")} if isinstance(items, list) else {}
        _HIST["key"] = key
    return _HIST["by"]


def pending_decisions():
    """Open items of Maestro's registry (+ `historique`) + date of the last reminder sent (maestro-loops)."""
    sent = read_json(dispatch.HOME / "loops-reminder.json").get("reminded") or {}
    hist = loop_histories()
    return [{**it, "historique": hist.get(it["id"]), "pushed": sent.get(it["id"])} for it in open_loops.open_items()]


def decision_answered(data):
    """POST /api/decision/answered {key, sig}: the Director answered this card (any browser)."""
    items = open_loops.load_items()
    ids = None if items is None else {str(i.get("id")) for i in items if i.get("status") == "open"}
    return ANSWERED.mark(data.get("key"), data.get("sig"), ids)


def open_loop(iid):
    """Raw registry item `iid` still open (image path, steps), or LookupError; registry unreadable: OSError."""
    items = open_loops.load_items()
    if items is None:
        raise OSError(i18n.t("srv.registre_illisible"))
    for it in items:
        if str(it.get("id")) == str(iid) and it.get("status") == "open":
            return it
    raise LookupError(i18n.t("srv.element_du_registre_introuvable"))


def todo_step(data):
    """POST /api/todo/step {id, i, done}: step i of the thing to do `id` ticked or unticked (any browser)."""
    try:
        it = open_loop(str(data.get("id", "")))
    except LookupError as e:
        raise todo.TodoError(404, str(e))
    except OSError as e:
        raise todo.TodoError(503, str(e))
    steps = open_loops.steps_of(it) if open_loops.is_action(it) else None
    if not steps:
        raise todo.TodoError(404, i18n.t("srv.pas_de_consignes_pour_cet_element"))
    items = open_loops.load_items()
    ids = None if items is None else {str(i.get("id")) for i in items if i.get("status") == "open" and open_loops.is_action(i)}
    return TODO.tick(str(it.get("id")), data.get("i"), data.get("done") is not False, steps, ids)


def loop_image(iid, i, retry=False):
    """Picture of option i of the registry item iid -> (entry, local path), resolved on the server only (the path never
    reaches the browser): "h:<relative>" = file of the host under ~/.dispatch/files; otherwise a path cited by the
    report of the item's task (FICHIER: lines, same allow-list as /api/file), copied from its PC. FileError otherwise."""
    if not re.fullmatch(r"\d{1,2}", str(i or "")):
        raise files.FileError(400, i18n.t("srv.parametres_invalides"))
    try:
        it = open_loop(iid)
    except LookupError as e:
        raise files.FileError(404, str(e))
    except OSError as e:
        raise files.FileError(503, str(e))
    opts = open_loops.options_of(it, raw=True) or []
    if int(i) >= len(opts) or not opts[int(i)].get("image"):
        raise files.FileError(404, i18n.t("srv.pas_d_image_pour_cette_option"))
    path = opts[int(i)]["image"]
    if path.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].rpartition(".")[2].lower() not in files.IMAGES:
        raise files.FileError(415, i18n.t("srv.pas_une_image"))  # checked before any copy from a PC
    if path.startswith("h:") or files.home_rel(path, FILE_CACHE.root):
        rel = path if path.startswith("h:") else files.home_rel(path, FILE_CACHE.root)
        try:
            local, entry = upload_local(rel)
        except uploads.UploadError as e:
            raise files.FileError(e.code, str(e))
    else:
        task = str(it.get("task_id") or "")
        if not task:
            raise files.FileError(404, i18n.t("srv.image_hors_des_fichiers_cites_par_la"))
        try:
            td = dispatch.task_dir(task)
            out, meta = dispatch.read_output(td), dispatch.read_meta(td)
        except ValueError as e:
            raise files.FileError(404, str(e))
        want = (files.clean_path(path) or path).lower()
        n = next((e["n"] for e in files.task_extract(out, meta) if e["path"].lower() == want), None)
        if n is None:
            raise files.FileError(404, i18n.t("srv.image_hors_des_fichiers_cites_par_la"))
        if retry:
            FILE_CACHE.forget(task, str(n))
        entry, local = task_file_wait(task, str(n))
    if entry.get("ext") not in files.IMAGES:
        raise files.FileError(415, i18n.t("srv.pas_une_image"))
    return entry, local


# ---------- Maestro's memory: four fixed sources, read-only (except deletion of a
# dictation correction, dictee.delete) ----------
# No path comes from the request: the registry, the .md files of the memory folder (listed by the
# server, symbolic links refused) and the deployed CLAUDE.md.
MEMORY_DIR = Path(os.environ.get("MAESTRO_MEMORY", TRANSCRIPTS / "memory"))
INSTRUCTIONS = Path(os.environ.get("MAESTRO_INSTRUCTIONS", HOME / "maestro/CLAUDE.md"))
MEMORY_TEXT_MAX = 256 * 1024
LOOPS_TEXT_MAX = 16 * 1024 * 1024  # registry read in full (truncated = unreadable JSON = empty tab)
MEMORY_FILES_MAX = 60
LOOP_FIELDS = (*open_loops.FIELDS, "status", "note", "dormant_at")


def read_doc(path, limit=MEMORY_TEXT_MAX):
    """{name, mtime, size, text, cut} of an ordinary file (not a link), None otherwise."""
    try:
        st = path.lstat()
        if not path.is_file() or path.is_symlink():
            return None
        with path.open("rb") as f:
            raw = f.read(limit + 1)
    except OSError:
        return None
    return {"name": path.name, "size": st.st_size, "cut": len(raw) > limit,
            "mtime": dt.datetime.fromtimestamp(st.st_mtime, dt.timezone.utc).isoformat(),
            "text": raw[:limit].decode("utf-8", "replace")}


# Display order of the memory files, from the most general to the most specific: index, Director
# feedback, machines, projects, references, others; alphabetical within each category.
MEMORY_ORDER = (("memory.md",), ("feedback", "user"), ("machine",), ("project",), ("reference",))


def memory_rank(p):
    n = p.name.lower()
    for i, prefixes in enumerate(MEMORY_ORDER):
        if any(n == x or n.startswith(x) for x in prefixes):
            return (i, n)
    return (len(MEMORY_ORDER), n)


def armed_loops(raw):
    """Armed promises of the registry (agenda.armed); state and journal of maestro-events read as is, never an error."""
    try:
        items = [i for i in raw if isinstance(i, dict)] if isinstance(raw, list) else []
        try:
            state = json.loads((dispatch.HOME / "events" / "state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        try:
            lines = (dispatch.HOME / "events" / "events.jsonl").read_text(encoding="utf-8").splitlines()[-2000:]
        except OSError:
            lines = []
        try:
            by_account = quotas(dispatch.load_config(), list_tasks(dirs=task_dirs()), read_json(dispatch.HOME / "health.json"))
        except Exception:
            by_account = {}
        return agenda.armed(items, state, lines, by_account, time.time())
    except Exception:
        return []


_CURVE = {"key": None, "val": None}


def memory_curve():
    """"Curve" tab: snapshots of memory_watch.py (~/.dispatch/memwatch/), recomputed only when b.jsonl or
    snapshots.jsonl changes; None without data; never an error."""
    if memory_watch is None:
        return None
    try:
        key = tuple((p.stat().st_mtime_ns, p.stat().st_size) if p.exists() else None
                    for p in (memory_watch.OUT / "b.jsonl", memory_watch.OUT / "snapshots.jsonl"))
        if key != _CURVE["key"]:
            _CURVE["val"], _CURVE["key"] = memory_watch.curve(), key
        return _CURVE["val"]
    except Exception:  # noqa: BLE001
        return None


def maestro_memory():
    """GET /api/memory: full registry, memory files (memory_rank order), instructions."""
    loops = read_doc(open_loops.PATH, LOOPS_TEXT_MAX)
    items = []
    try:
        raw = json.loads(loops["text"]).get("items") if loops else None
    except (ValueError, AttributeError):
        raw = None
    for it in raw if isinstance(raw, list) else []:
        if isinstance(it, dict):
            items.append({k: (str(it[k])[:open_loops.MAX_TEXT] if it.get(k) is not None else None) for k in LOOP_FIELDS})
    try:
        names = sorted((p for p in MEMORY_DIR.iterdir() if p.suffix.lower() == ".md"), key=memory_rank)
    except OSError:
        names = []
    docs = [d for d in map(read_doc, names[:MEMORY_FILES_MAX]) if d]
    return {"loops": {"mtime": loops and loops["mtime"], "items": items, "armed": armed_loops(raw)},
            "memory": docs, "instructions": read_doc(INSTRUCTIONS), "courbe": memory_curve(), **MODULES.values("memory")}


def journal_director(d):
    """Director messages carried by a transcript line, for the consolidated journal: [(text, place)].
    Same rules as the desk conversation: technical messages, wake-ups, concluded meetings, handoff excluded."""
    t, msg = d.get("type"), d.get("message")
    raw, origin = [], (d.get("origin") or {}).get("kind")
    if t == "user" and isinstance(msg, dict) and not d.get("isMeta") and not d.get("isCompactSummary"):
        c = msg.get("content")
        if isinstance(c, str):
            raw = [c]
        elif isinstance(c, list) and not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            raw = [b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text"]
    elif t == "attachment":
        p = mid_turn_prompt(d)
        raw, origin = ([p] if p else []), None
    out = []
    for text in raw:
        if not text or text.startswith((COMPACT_PREFIX, *NOT_USER_TAGS)):
            continue
        m = WHERE.search(FIX_NOTE.sub("", PASTED.sub("\n", text)).rstrip())
        clean = unpaste(text)
        if clean and not tech_kind(clean, origin) and not clean.startswith(NOT_USER_TAGS):
            out.append((clean, m.group(1) if m else ""))
    return out


JOURNAL_SRC = Path(__file__).with_name("journal.py")
_JOURNAL = {"mtime": None, "obj": None}
_JOURNAL_LOCK = threading.Lock()


def journal_obj():
    """Consolidated journal. journal.py is re-read if it changed on disk: a fix
    deployed is picked up without restarting the desk; if it fails to load, the old version stays in service."""
    global journal
    with _JOURNAL_LOCK:
        try:
            mtime = JOURNAL_SRC.stat().st_mtime_ns
        except OSError:
            mtime = None
        if _JOURNAL["obj"] is not None and mtime == _JOURNAL["mtime"]:
            return _JOURNAL["obj"]
        _JOURNAL["mtime"] = mtime
        if _JOURNAL["obj"] is not None:
            try:
                journal = importlib.reload(journal)
            except Exception as e:  # noqa: BLE001
                print(f"journal.py: new version fails, old one kept ({type(e).__name__}: {e})", file=sys.stderr, flush=True)
                return _JOURNAL["obj"]
        _JOURNAL["obj"] = journal.Journal(dispatch, task_title, journal_director, open_loops.PATH, TRANSCRIPTS,
                                          deploy_root=os.environ.get("MAESTRO_DEPLOY_ROOT") or HOME,
                                          journald=os.environ.get("MAESTRO_JOURNALD", "on") != "off")
        return _JOURNAL["obj"]


def agenda_now():
    """Upcoming deadlines ("Fil" clock): quotas merged like the PC cards."""
    by_account = quotas(dispatch.load_config(), list_tasks(dirs=task_dirs()), read_json(dispatch.HOME / "health.json"))
    return agenda.agenda(by_account)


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
            "chat": slip_cards(cited_files(chat["items"], tasks)), "tasks": tasks, "older": doc_ids(older_tasks(tasks, dirs)), "machines": mach, "open_loops": loops,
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


def send_to_maestro(text, keep_typed=False):
    """Pastes the message into the tmux session (bracketed paste: line breaks
    stay in the message), then Enter. Claude Code queues it if a turn is in progress.
    An Enter arriving too soon after the paste may be ignored: we wait to see the message
    in the transcript, otherwise we press Enter again.
    keep_typed (automatic sends): a text typed in the terminal is neither cleared (InputBusy) nor submitted."""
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


def iso_age(ts):
    """Seconds elapsed since an ISO timestamp of the transcript (None if absent)."""
    try:
        return time.time() - dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None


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
            if not self.step and RESET_MODE == "auto" and calm and now - self.auto_at > AUTO_GAP:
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
        if step == "pending" and calm:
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
            ended = (iso_age(chat["turn_end"]) or 1e9) < now - self.sent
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
    age = iso_age(chat["last_prompt"])
    try:
        return age is not None and time.time() - age > HANDOFF.stat().st_mtime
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
        if path == "/api/file":
            return self._file()
        if path == "/api/upload":
            return self._upload_get()
        if path == "/api/loop/image":
            return self._loop_image()
        try:
            if path == "/api/state":
                note_typing(self.headers.get("X-Maestro-Typing"))
                MODULES.poll(self)
                return self._json(200, state())
            if path == "/api/presence":
                return self._json(200, presence())
            if path == "/api/agenda":
                return self._json(200, agenda_now())
            if path == "/api/update":
                q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
                return self._json(200, UPDATE.status(refresh=q.get("refresh", [""])[0] == "1"))
            if path == "/api/push/key":
                return self._json(200, {"key": webpush.public_key()})
            if path == "/api/memory":
                return self._json(200, maestro_memory())
            if path == "/api/journal":
                q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
                return self._json(200, journal_obj().get(q.get("day", [""])[0], q.get("q", [""])[0]))
            if path == "/api/modules":
                return self._json(200, MODULES.public())
            if path == "/api/desk":
                return self._json(200, DESK.public())
            if path == "/api/boxes":
                return self._json(200, boxes_get())
            if path == "/api/postits":
                return self._json(200, POSTITS.get())
            if path == "/api/mindmaps":
                q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
                return self._json(200, MINDMAPS.get(q["id"][0] if q.get("id") else None))
            if path == "/api/layout":
                q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
                return self._json(200, LAYOUT.get(q.get("c", [""])[0]))
            if path.startswith("/api/task/"):
                return self._json(200, task_detail(path.rsplit("/", 1)[1]))
            if path.startswith("/api/meeting/"):
                return self._json(200, dispatch.meeting_detail(path.rsplit("/", 1)[1]))
            if path == "/api/talk/file":
                return self._talk_file()
            if path.startswith("/api/talk/"):
                return self._json(200, TALKS.detail(path.rsplit("/", 1)[1]))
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
        if self.path == "/api/upload":
            return self._upload_post()
        if self.path.split("?", 1)[0] == "/api/file/thumb":
            return self._thumb_post()
        with inflight() if launches(self.path) else contextlib.nullcontext():
            return self._post()

    def _post(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            limit = mindmaps.MAX_BODY if self.path == "/api/mindmaps" else layout.MAX_BYTES + 1024 if self.path in ("/api/layout", "/api/boxes", "/api/postits") else MAX_MESSAGE * 4
            if length > limit:
                raise ValueError(i18n.t("srv.message_trop_long"))
            data = json.loads(self.rfile.read(length) or b"{}")
            if launches(self.path):  # body read first: closing on an unread body could lose the reply
                refuse_if_stopping()
            if self.path == "/api/task/ask":
                return self._json(200, ask_task(str(data.get("id", "")), str(data.get("question", ""))))
            if self.path == "/api/layout":
                lay = data.get("layout")
                if isinstance(lay, dict):
                    lay.pop("ink", None)  # tab left on code older than the removal of the pen: its strokes are dropped
                return self._json(200, LAYOUT.put(str(data.get("c", "")), lay, base=data.get("base"), force=data.get("force") is True))
            if self.path == "/api/desk/push":
                return self._json(200, desk_push(self, data))
            if self.path == "/api/decision/answered":
                return self._json(200, decision_answered(data))
            if self.path == "/api/todo/step":
                return self._json(200, todo_step(data))
            if self.path == "/api/desk/ack":
                return self._json(200, DESK.ack(str(data.get("id", "")), str(data.get("status", "")), str(data.get("client", ""))))
            if self.path == "/api/boxes":
                BOXES.change(data.get("ops"))
                return self._json(200, {"ok": True, **boxes_get()})
            if self.path == "/api/postits":
                return self._json(200, POSTITS.change(data.get("ops")))
            if self.path == "/api/mindmaps":
                return self._json(200, MINDMAPS.change(data.get("ops")))
            if self.path.startswith("/api/meeting/"):
                return self._json(200, meeting_post(self.path.rsplit("/", 1)[1], data))
            if self.path.startswith("/api/talk/"):
                return self._json(200, talk_post(self.path.rsplit("/", 1)[1], data))
            if self.path == "/api/task/dismiss":
                return self._json(200, dismiss_task(str(data.get("id", "")), str(data.get("note", ""))))
            if self.path == "/api/task/follow-up":
                return self._json(200, {"ok": True, **direct_follow_up(str(data.get("id", "")), str(data.get("text", "")), data.get("attachments") or [])})
            if self.path == "/api/send":
                text = str(data.get("text", "")).replace("\r\n", "\n").strip()
                if not text or len(text) > MAX_MESSAGE:
                    raise ValueError(i18n.t("core.message_vide_ou_trop_long"))
                # Notes of the modules for Maestro, hidden from the Director (voice: dictation fixes, presence: place)
                notes, undo = MODULES.send_notes(text, data, self)
                try:  # external: parts of the text the user did not write (option label, ticket title), framed (docs/guards.md)
                    send_to_maestro("\n\n".join([guard.mark(text, data.get("external")), *notes]))
                except Exception:
                    for back in undo:
                        back()  # not delivered: e.g. the place mention goes again with the next message
                    raise
            elif self.path == "/api/send/check":
                return self._json(200, {"seen": seen_since(str(data.get("text", "")).replace("\r\n", "\n").strip(),
                                                           float(data.get("age", 0)))})
            elif self.path == "/api/interrupt":
                interrupt_maestro()
            elif self.path == "/api/menu/close":
                left = close_menu()
                return self._json(200, {"ok": left is None, "menu": left})
            elif self.path == "/api/session/reset":
                if data.get("action") == "cancel":
                    RESET.cancel()
                else:
                    RESET.request("user")
                return self._json(200, {"ok": True, "session": RESET.public()})
            elif self.path == "/api/machine":
                rename_machine(str(data.get("name", "")), str(data.get("place", "")))
            elif self.path == "/api/push/subscribe":
                sub = webpush.add(data.get("subscription") or {}, str(data.get("label", "")))
                code = webpush.send(sub, {"title": "Maestro", "body": i18n.t("srv.notifications_activees_sur_cet_appareil"),
                                          "tag": "push-test", "url": "/"}, ttl=600)
                if code in (404, 410):  # subscription refused outright by the push service: we do not keep it
                    webpush.remove(sub["endpoint"])
                return self._json(200, {"ok": True, "test": code})
            elif self.path == "/api/push/unsubscribe":
                webpush.remove(str(data.get("endpoint", "")))
            else:
                return self._json(404, {"error": i18n.t("srv.introuvable")})
            self._json(200, {"ok": True})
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
