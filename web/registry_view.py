"""Registry, memory, journal and deadlines for the desk: open items of the Producer's registry (answers, steps, pictures), its memory
files, consolidated journal, clock. web/app.py imports every name of this file again and gives it the names set to None below."""
import datetime as dt
import importlib
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

import server as dispatch  # registry, task reading
import agenda  # noqa: E402  (upcoming deadlines of the clock: quota resets, dated registry, timers)
import answered
import files
import i18n
import journal
import open_loops
import todo
import uploads
try:
    import memory_watch  # noqa: E402  (read-memory curve: "Curve" tab of the Memory window, docs/registry.md)
except ImportError:  # dispatch not deployed yet: empty tab, desk intact
    memory_watch = None
from machines_view import quotas, read_json
from task_talk import task_file_wait
from task_titles import task_title
from task_view import list_tasks, task_dirs
from transcript_text import (COMPACT_PREFIX, FIX_NOTE, NOT_USER_TAGS, PASTED, WHERE, mid_turn_prompt, tech_kind,
                             unpaste)

HOME = Path.home()
ANSWERED = EXPLAIN = TODO = FILE_CACHE = MODULES = None  # set by app.py: answered marks, explanations asked, ticked steps, copies of files, module host
TRANSCRIPTS = MEMORY_DIR = upload_local = None  # set by app.py: folders of the Producer, reading of an attachment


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


def open_ids():
    """Ids of the open registry items, None if it is unreadable."""
    items = open_loops.load_items()
    return None if items is None else {str(i.get("id")) for i in items if i.get("status") == "open"}


def decision_answered(data):
    """POST /api/decision/answered {key, sig, free?}: the Director answered this card (any browser); free = text of "Other…"."""
    free = data.get("free")
    return ANSWERED.mark(data.get("key"), data.get("sig"), open_ids(), free if isinstance(free, str) else None)


def explanation_seen(data):
    """POST /api/decision/explained {key, sig}: the last explanation of this card was in front of the Director."""
    return EXPLAIN.see(data.get("key"), data.get("sig"), open_ids())


def explain_card(ask):
    """`explain` of /api/send {key, q} -> (key, q, explanations already given); ValueError: card gone."""
    key, q = str(ask.get("key") or ""), str(ask.get("q") or "").strip()
    if not q or not answered.KEY_RE.match(key):
        raise ValueError(i18n.t("srv.parametres_invalides"))
    if key[0] == "t":
        return key, q, []
    try:
        return key, q, open_loops.explanations_of(open_loop(key[2:]))
    except LookupError as e:
        raise ValueError(str(e)) from None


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
