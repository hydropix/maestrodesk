"""Part of core.py (loaded by `_part`, docs/architecture.md#parts-of-corepy); it never imports core.
Tools of the Producer on the web desk (docs/desk-tools.md): calls to the desk's local API, journal `desk.jsonl`,
windows (`desk_show`, `desk_close`, `desk_status`), post-its, mind maps. `end_meeting` and
`desk_view` are in meeting_tools.py, `box_arrange` in core.py: they read the meetings."""
import json
import os
import time
from pathlib import Path

import i18n
import settings

HOME = Path(os.environ.get("DISPATCH_HOME", Path.home() / ".dispatch"))


# ---------- desk: tools of the Producer on the web desk (docs/desk-tools.md) ----------
# The desk (web/app.py) owns the layout (the browser) and the boxes (boxes.json, under the lock of the web process):
# the Producer never writes those files, it goes through the desk's local API or the `desk.json` queue.
DESK_LOG = HOME / "desk.jsonl"  # journal of the Producer's actions on the desk, never purged (read by web/journal.py)
MEET_QUIET = {"user": 24 * 3600, "assistant": 30 * 60}  # inactivity required before ending without `force`, by who opened it
BOX_KINDS = {"meeting": ("mt:", "meet"), "task": ("t:", "task"), "report": ("r:", "report")}


def desk_url() -> str:
    """Base URL of the desk's API: setting `desk_url` (MAESTRO_DESK_URL, instance config), else the loopback
    address of the default port. A desk that listens on another address (MAESTRO_WEB_BIND) needs the setting."""
    return (settings.get("desk_url") or f"http://127.0.0.1:{os.environ.get('MAESTRO_WEB_PORT') or 8740}").rstrip("/")


def desk_log(**fields) -> None:
    """One line in the journal of the Producer's actions on the desk."""
    rec = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "by": "producer", **fields}
    try:
        with open(DESK_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


def desk_headers(host: str) -> dict:
    """Same-origin headers of the page (X-Maestro, known Host), plus `Authorization: Bearer <secret>` when the desk is
    in `token` mode: MAESTRO_WEB_TOKEN or the plain-text `web-token` file of the instance (a pbkdf2 hash cannot be sent)."""
    h = {"Host": host, "X-Maestro": "1", "Content-Type": "application/json"}
    tok = os.environ.get("MAESTRO_WEB_TOKEN", "").strip()
    if not tok:
        try:
            tok = (settings.instance_dir() / "web-token").read_text(encoding="utf-8").strip()
        except OSError:
            tok = ""
    if tok and not tok.startswith("pbkdf2_sha256$"):
        h["Authorization"] = "Bearer " + tok
    return h


def bureau_call(path: str, data: dict | None = None, timeout: float = 8) -> dict:
    """Call to the desk's local API."""
    import urllib.error
    import urllib.request
    base = desk_url()
    req = urllib.request.Request(base + path, data=None if data is None else json.dumps(data).encode(),
                                 headers=desk_headers(base.split("://", 1)[-1]))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error") or e.reason
        except (ValueError, OSError):
            msg = e.reason
        raise ValueError(i18n.t("core.desk_error", msg)) from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise ValueError(i18n.t("core.desk_unreachable", base, e)) from None


def meeting_activity(m: dict) -> float:
    """Last activity of the user in the meeting (last message sent, else the opening), epoch seconds."""
    ats = [m.get("created")] + [t.get("at") for t in m.get("turns", []) if t.get("kind") in ("say", "conclude")]
    best = 0.0
    for a in ats:
        try:
            best = max(best, time.mktime(time.strptime(a, "%Y-%m-%d %H:%M:%S")))
        except (TypeError, ValueError):
            continue
    return best


def desk_push(action: str, kind: str, target: str, urgent: bool = False, note: str = "") -> str:
    """Queues a command for the desk (web/desk.py): the user's browser runs it within 2 s if it is open, otherwise it
    waits 15 min (then expires). Logged on the dispatch side (desk.jsonl)."""
    kind, target = (kind or "").strip().lower(), (target or "").strip()
    try:
        res = bureau_call("/api/desk/push", {"action": action, "kind": kind, "target": target, "urgent": bool(urgent), "note": note})
    except ValueError as e:
        desk_log(action=f"desk_{action}", kind=kind, target=target, status="refused", reason=str(e)[:200])
        raise
    desk_log(action=f"desk_{action}", kind=kind, target=target, status="queued", urgent=bool(urgent), id=res.get("id"),
             dup=bool(res.get("dup")))
    return res.get("id", "?") + (i18n.t("core.desk_already_waiting") if res.get("dup") else "")


def desk_show(kind: str, target: str, urgent: bool = False, note: str = "") -> str:
    """Shows the user a window of the desk. kind: meeting (meeting id) | task (id) | report (task id: its report) |
    file ("h:<path under ~/.dispatch/files>" or "<date>/<name>" of an attachment) | postit (note id n…) | mindmap (map id m…). urgent=false (default): quiet
    opening like an automatic one (the card goes into the box when the user is away or already has many cards, focus is
    never stolen); urgent=true: window brought to the front and centred, but never while the user is typing (the command
    waits). Read desk_view() first (already on screen? typing?). Max 10 commands / 10 min."""
    cid = desk_push("show", kind, target, urgent, note)
    return i18n.t("core.desk_show_queued", cid, kind, target, i18n.t("core.desk_mode_front") if urgent else i18n.t("core.desk_mode_quiet"))


def desk_close(kind: str, target: str) -> str:
    """Closes the window of a meeting / task / report / file / post-it / mind map on the user's desk (the meeting keeps running, only the
    window closes). Ignored if the user has the focus in it or is typing. To end a meeting: end_meeting."""
    cid = desk_push("close", kind, target)
    return i18n.t("core.desk_close_queued", cid, kind, target)


def desk_status() -> str:
    """Commands sent to the desk and their outcome (waiting, applied by which screen, ignored, expired)."""
    d = bureau_call("/api/desk")
    rows = [i18n.t("core.desk_status_waiting", c["id"], c["action"], c["kind"], c["target"], int(time.time() - c["at"]))
            for c in d.get("pending", [])]
    rows += [i18n.t("core.desk_status_row", c["id"], c["action"], c["kind"], c["target"], c["status"] + (f" ({c['by']})" if c.get("by") else ""))
             for c in d.get("done", [])]
    return "\n".join(rows) or i18n.t("core.desk_status_none")


POSTIT_ACTIONS = ("list", "read", "new", "edit", "delete")


def _postit_line(n: dict) -> str:
    who = i18n.t("core.postit_by_producer") if n.get("by") == "producer" else i18n.t("core.postit_by_user")
    at = time.strftime("%Y-%m-%d %H:%M", time.localtime((n.get("mt") or n.get("at") or 0) / 1000))
    return i18n.t("core.postit_row", n["id"], n.get("title") or "—", who, at, len(n.get("body") or ""))


def postit(action: str, id: str = "", title: str = "", body: str = "") -> str:
    """Post-its of the user's desk (« pense-bêtes »: short Markdown notes, e.g. a reference procedure with its commands
    in fenced code blocks, which the desk shows with a copy button). action: list (live notes: id, title, author, date,
    size) | read (id: title and full Markdown body) | new (title, body: creates it; returns its id n…; show it with
    desk_show("postit", id)) | edit (id, title and/or body: empty = unchanged; replaces the text, the desk shows it at
    once) | delete (id; the user can restore it for 7 days). The desk server applies it, you never write its files. Logged."""
    action = (action or "").strip().lower()
    nid = (id or "").strip()
    if action not in POSTIT_ACTIONS:
        raise ValueError(i18n.t("core.postit_action_unknown", ", ".join(POSTIT_ACTIONS)))
    if action == "list":
        live = [n for n in bureau_call("/api/postits").get("notes", []) if not n.get("gone")]
        return "\n".join(_postit_line(n) for n in live) or i18n.t("core.postit_none")
    if action == "new":
        res = bureau_call("/api/postits", {"ops": [{"op": "new", "title": title, "body": body, "by": "producer"}]})
        nid = (res.get("ids") or ["?"])[0]
        desk_log(action="postit_new", kind="postit", target=nid, status="applied", detail=title[:80])
        return i18n.t("core.postit_created", nid, title or "—")
    cur = next((n for n in bureau_call("/api/postits").get("notes", []) if n.get("id") == nid and not n.get("gone")), None)
    if not cur:
        raise ValueError(i18n.t("core.postit_unknown", repr(nid)))
    if action == "read":
        return f"# {cur.get('title') or '—'}\n{_postit_line(cur)}\n\n{cur.get('body') or ''}"
    if action == "edit":
        op = {"op": "edit", "id": nid, "mt": cur["mt"], "by": "producer"}
        if title:
            op["title"] = title
        if body:
            op["body"] = body
        if len(op) == 4:
            raise ValueError(i18n.t("core.postit_nothing_to_edit"))
        bureau_call("/api/postits", {"ops": [op]})
        desk_log(action="postit_edit", kind="postit", target=nid, status="applied", detail=(title or cur.get("title") or "")[:80])
        return i18n.t("core.postit_edited", nid)
    bureau_call("/api/postits", {"ops": [{"op": "del", "id": nid}]})
    desk_log(action="postit_delete", kind="postit", target=nid, status="applied", detail=(cur.get("title") or "")[:80])
    return i18n.t("core.postit_deleted", nid)


MINDMAP_ACTIONS = ("list", "read", "new", "propose", "withdraw")


def _mindmap_outline(m: dict) -> str:
    nodes = m.get("nodes", {})
    out = []

    def walk(nid, depth):
        n = nodes.get(nid)
        if n:
            out.append("  " * depth + f"- {n.get('text') or '…'} [{nid}]")
            for c in n.get("children", []):
                walk(c, depth + 1)
    walk(m.get("rootId"), 0)
    return "\n".join(out)


def _mindmap_live(mid: str) -> dict:
    import urllib.parse
    try:
        m = bureau_call("/api/mindmaps?id=" + urllib.parse.quote(mid)).get("map") or {}
    except ValueError:
        m = {}
    if not m or m.get("gone"):
        raise ValueError(i18n.t("core.mindmap_unknown", repr(mid)))
    return m


def mindmap(action: str, id: str = "", title: str = "", text: str = "", note: str = "", ops: str = "", pid: str = "") -> str:
    """Mind maps of the user's desk (docs/mindmap.md). Never changes an existing map: it proposes, the user accepts or
    refuses. action: list | read (id: indented list, each idea followed by [its id]) | new (title, text = indented list;
    direct creation, returns the id m…) | propose (id, note = one sentence, ops = JSON list of add / rename / move / del) |
    withdraw (id, pid: takes back one of its own proposals). Show one with desk_show("mindmap", id)."""
    if action not in MINDMAP_ACTIONS:
        raise ValueError(i18n.t("core.mindmap_action_unknown", ", ".join(MINDMAP_ACTIONS)))
    if action == "list":
        rows = [i18n.t("core.mindmap_row", s["id"], s.get("title") or "—", s.get("count", 0), s.get("pending", 0))
                for s in bureau_call("/api/mindmaps").get("maps", []) if not s.get("gone")]
        return "\n".join(rows) or i18n.t("core.mindmap_none")
    if action == "new":
        if not (title.strip() or text.strip()):
            raise ValueError(i18n.t("core.mindmap_need", "title / text"))
        res = bureau_call("/api/mindmaps", {"ops": [{"op": "new", "title": title, "text": text, "by": "producer"}]})
        mid = res["ids"][0]
        name = (res.get("map") or {}).get("nodes", {}).get((res.get("map") or {}).get("rootId"), {}).get("text") or title
        desk_log(action="mindmap_new", kind="mindmap", target=mid, status="applied", detail=name[:80])
        return i18n.t("core.mindmap_created", mid, name or "—")
    m = _mindmap_live(id)
    mid = m["id"]
    if action == "read":
        pend = "".join(f"\n[{p['pid']}] {p.get('note', '')}" for p in m.get("pending", []))
        return _mindmap_outline(m) + (("\n\n" + i18n.t("core.mindmap_row", mid, "", len(m["nodes"]), len(m["pending"])) + pend) if pend else "")
    if action == "propose":
        if not note.strip() or not ops.strip():
            raise ValueError(i18n.t("core.mindmap_need", "note, ops"))
        try:
            lst = json.loads(ops) if isinstance(ops, str) else ops
        except ValueError as e:
            raise ValueError(i18n.t("core.mindmap_ops_invalid", e)) from None
        if not isinstance(lst, list):
            raise ValueError(i18n.t("core.mindmap_ops_invalid", "not a list"))
        res = bureau_call("/api/mindmaps", {"ops": [{"op": "propose", "id": mid, "note": note, "ops": lst, "by": "producer"}]})
        pids = res.get("pids") or ["?"]
        desk_log(action="mindmap_propose", kind="mindmap", target=mid, status="applied", detail=note[:80], pid=pids[0])
        return i18n.t("core.mindmap_proposed", mid, pids[0])
    if not pid.strip():
        raise ValueError(i18n.t("core.mindmap_need", "pid"))
    bureau_call("/api/mindmaps", {"ops": [{"op": "withdraw", "id": mid, "pid": pid.strip(), "by": "producer"}]})
    desk_log(action="mindmap_withdraw", kind="mindmap", target=mid, status="applied", detail=pid.strip())
    return i18n.t("core.mindmap_withdrawn", mid, pid.strip())
