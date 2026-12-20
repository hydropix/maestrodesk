"""Queue of the Producer's commands to the desk ("show", "close") — docs/desk-tools.md.

The Producer (dispatch MCP tools) queues a command with POST /api/desk/push (restricted to the host itself); each
browser reads it in /api/state (`desk.pending`), **claims** it with POST /api/desk/ack (the first one wins: a single
screen acts, at most once), then runs it with its usual opening functions. The layout stays the browser's: nothing
here modifies it.

File: desk.json next to layout.json (= {"version": 1, "seq", "cmds": [...]}), atomic write in the first writable
folder. Command: {id, at (epoch), ttl, action: show|close, kind: meeting|task|report|file|postit|mindmap, target, urgent, note,
status: queued|applied|skipped|expired, by (screen), done_at}. TTL 15 min; 10 commands / 10 min; the same command
already waiting is the same one (no duplicate); at most MAX_KEEP commands kept."""
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "dispatch")  # dispatch/i18n.py: texts of the engine
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

TTL = 900
RATE = (10, 600)      # commands / seconds
MAX_KEEP = 100
ACTIONS = ("show", "close")
KINDS = ("meeting", "task", "report", "file", "postit", "mindmap")
NOTE_MAX = 200
FILE_RE = re.compile(r"^(?:h:(?!.*\.\.)[\w][\w./ -]{0,200}|\d{4}-\d{2}-\d{2}/[\w][\w. -]{0,100})$")  # rel of a file card


class DeskError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


class Store:
    def __init__(self, paths, clock=time.time):
        self.paths = [Path(p) for p in paths]
        self.lock = threading.Lock()
        self.clock = clock
        self.data = None

    @classmethod
    def beside(cls, layout_paths, clock=time.time):
        return cls([Path(p).with_name("desk.json") for p in layout_paths], clock)

    def _load(self):
        if self.data is None:
            self.data = {"version": 1, "seq": 0, "cmds": []}
            for p in self.paths:
                try:
                    d = json.loads(p.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if isinstance(d, dict) and isinstance(d.get("cmds"), list):
                    self.data = {"version": 1, "seq": int(d.get("seq") or 0), "cmds": [c for c in d["cmds"] if isinstance(c, dict)]}
                    break
        return self.data

    def _write(self):
        body = json.dumps(self.data, ensure_ascii=False)
        for p in self.paths:
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                tmp = p.with_name(p.name + ".tmp")
                tmp.write_text(body, encoding="utf-8")
                os.replace(tmp, p)
                return
            except OSError:
                continue
        raise DeskError(500, i18n.t("srv.desk_not_writable"))

    def _expire(self, now):
        changed = False
        for c in self.data["cmds"]:
            if c.get("status") == "queued" and now > c["at"] + c.get("ttl", TTL):
                c["status"], c["done_at"] = "expired", now
                changed = True
        keep = self.data["cmds"][-MAX_KEEP:]
        if len(keep) != len(self.data["cmds"]):
            self.data["cmds"], changed = keep, True
        return changed

    def push(self, cmd):
        """Command already checked by the caller (existing target) -> {id, status, dup?}. Refusal: DeskError."""
        if not isinstance(cmd, dict):
            raise DeskError(400, i18n.t("srv.desk_bad_command"))
        action, kind, target = cmd.get("action"), cmd.get("kind"), str(cmd.get("target", ""))
        if action not in ACTIONS or kind not in KINDS or not target or len(target) > 250:
            raise DeskError(400, i18n.t("srv.desk_bad_command"))
        if kind == "file" and not FILE_RE.match(target):
            raise DeskError(400, i18n.t("srv.desk_bad_file"))
        if kind != "file" and not re.fullmatch(r"[\w-]{1,64}", target):
            raise DeskError(400, i18n.t("srv.desk_bad_id"))
        with self.lock:
            self._load()
            now = self.clock()
            self._expire(now)
            for c in self.data["cmds"]:  # same command already waiting: the same one
                if c["status"] == "queued" and (c["action"], c["kind"], c["target"]) == (action, kind, target):
                    return {"id": c["id"], "status": "queued", "dup": True}
            if sum(1 for c in self.data["cmds"] if c["at"] > now - RATE[1]) >= RATE[0]:
                raise DeskError(429, i18n.t("srv.desk_rate", RATE[0], RATE[1] // 60))
            self.data["seq"] += 1
            c = {"id": f"k{self.data['seq']}-{uuid.uuid4().hex[:4]}", "at": now, "ttl": TTL, "action": action, "kind": kind,
                 "target": target, "urgent": bool(cmd.get("urgent")), "note": " ".join(str(cmd.get("note") or "").split())[:NOTE_MAX],
                 "status": "queued"}
            self.data["cmds"].append(c)
            self._write()
            return {"id": c["id"], "status": "queued"}

    def ack(self, cid, status, client=""):
        """A screen claims (applied) or gives up (skipped): -> {"won": bool, "status"}. The first one wins."""
        if status not in ("applied", "skipped"):
            raise DeskError(400, i18n.t("srv.desk_bad_status"))
        with self.lock:
            self._load()
            now = self.clock()
            c = next((x for x in self.data["cmds"] if x.get("id") == str(cid)), None)
            if not c:
                return {"won": False, "status": "unknown"}
            self._expire(now)
            if c["status"] != "queued":
                return {"won": False, "status": c["status"]}
            c["status"], c["by"], c["done_at"] = status, str(client)[:40], now
            self._write()
            return {"won": True, "status": status}

    def public(self):
        """For /api/state: waiting commands + the 10 last handled ones."""
        with self.lock:
            self._load()
            now = self.clock()
            if self._expire(now):
                try:
                    self._write()
                except DeskError:
                    pass
            cmds = self.data["cmds"]
            return {"pending": [dict(c) for c in cmds if c["status"] == "queued"],
                    "done": [dict(c) for c in cmds if c["status"] != "queued"][-10:]}

    def log(self):
        """Outcomes of the commands (applied / skipped / expired), for the desk journal."""
        with self.lock:
            self._load()
            return [dict(c) for c in self.data["cmds"] if c["status"] != "queued"]
