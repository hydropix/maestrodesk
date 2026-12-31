"""Consolidated desk journal ("Day summary").

View computed at read time from the existing traces, with no file of its own and no model (zero tokens):
tasks (`tasks/<id>/`), meetings (`tasks/meetings/`), registry (`open-loops.json`), wake-ups of
`maestro-events` (`events/events.jsonl`), quota readings (`quota-history.jsonl`), deployments
(`~/.dispatch/deploys.jsonl` written by deploy.sh, + `.deployed.json` and `deploy-backup/`), journald
(startups of maestro-web / maestro-voice / maestro-events, health readings, hygiene purges) and
Director messages (Producer transcripts).

The band of fourteen days (what the Producer itself consumes beside the tasks) comes from `producer_usage.py`.

Each source is read in a try: an unreadable source is reported (`sources[name].error`) without
blocking the others. Caches: tasks by file signature, transcripts by offset (appends
only), journald 60 s, all events EVENTS_TTL s.
"""
import datetime as dt
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402
import lines  # noqa: E402  (web/lines.py)
import producer_usage  # noqa: E402  (web/producer_usage.py)

EVENTS_TTL = 15          # s: full re-read at most every 15 s (the desk re-reads every 60 s)
JOURNALD_TTL = 60        # s: journalctl relaunched at most once a minute
SEARCH_MAX = 300         # results of a search (all days)
TEXT_MAX = 600           # characters kept of a Director message (search, tooltip)
QUOTA_STEPS = (0.80, 0.90, 0.95)
SPARK = 12               # bars of a day's mini-activity (2 h each)
LOCAL_MACHINE = "homelab"
# deploy.sh group from the installed path (backups without deploys.jsonl)
GROUP_OF = (("web/", "web"), ("voice/", "voice"), ("dispatch/", "dispatch"), ("maestro/", "hook"), (".config/", "units"))

# journald: (name, arguments, pattern) - a startup = one program launch line
STARTS = (
    ("maestro-web", ["-u", "maestro-web"], r"^Maestro web (?:sur|on) "),
    ("maestro-voice", ["-u", "maestro-voice"], r"^(Dictée|Dictation|Parakeet) \("),  # old French line kept in journald
    ("maestro-events", ["--user", "-u", "maestro-events"], r"^maestro-events ?: "),
)
SYSTEMD_LINE = re.compile(r"^(Starting|Started|Finished|Stopping|Stopped|Failed|Consumed|.*\.service: )")
HEALTH_BAD = re.compile(r"injoignable|unreachable|expir|échec|fail|erreur|error|refus|denied|KO\b", re.I)  # text of health_check.py, in both languages
SIZE = re.compile(r"([\d.,]+)\s*(o|Ko|Mo|Go|To)\b")


def _local(ts):
    return dt.datetime.fromtimestamp(ts).astimezone()


def day_of(ts):
    return _local(ts).strftime("%Y-%m-%d")


def parse_time(v):
    """Timestamp -> epoch seconds. Accepts epoch, ISO (with or without timezone: local time), "YYYY-MM-DD HH:MM:SS"."""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v) / (1000 if v > 1e11 else 1)
    s = str(v).strip()
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.astimezone()  # heure locale
    return d.timestamp()


def _short(text, n=160):
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def _sig(*paths):
    out = []
    for p in paths:
        try:
            st = p.stat()
            out.append((st.st_mtime_ns, st.st_size))
        except OSError:
            out.append(None)
    return tuple(out)


class Journal:
    """`dispatch`: MCP module (TASKS, HOME, read_meta, state_of, read_output, question_of);
    `task_title(d, meta)`: title of a task (the desk's one); `director(d)`: Director messages carried
    by a transcript line, [(text, place)]; `journald`: False to never launch journalctl (tests)."""

    def __init__(self, dispatch, task_title, director, loops_path, transcripts, deploy_root=None, journald=True):
        self.dispatch, self.task_title, self.director = dispatch, task_title, director
        self.home = Path(dispatch.HOME)
        self.loops_path, self.transcripts = Path(loops_path), Path(transcripts)
        self.deploy_root = Path(deploy_root) if deploy_root else Path.home()
        self.journald = journald
        self.lock = threading.Lock()
        self._tasks = {}      # folder name -> (signature, row)
        self._meet = {}       # folder -> (signature, event)
        self._tr = {}         # transcript -> (inode, offset of the first line not read in full, events)
        self._jd = {}         # journald source -> (instant, events)
        self._all = (0, [], {})
        self.usage = producer_usage.ProducerUsage(self.transcripts, self._price)

    # ---------- sources ----------

    def _task_rows(self):
        d0 = self.dispatch.TASKS
        rows, seen = [], set()
        for d in sorted(p for p in d0.iterdir() if (p / "meta.json").is_file()):
            seen.add(d.name)
            sig = _sig(d / "meta.json", d / "exit", d / "out.json")
            hit = self._tasks.get(d.name)
            if hit and hit[0] == sig and hit[1]["state"] not in ("running", "queued"):
                rows.append(hit[1])
                continue
            try:
                row = self._task_row(d)
            except (OSError, ValueError, KeyError):
                continue
            self._tasks[d.name] = (sig, row)
            rows.append(row)
        for k in set(self._tasks) - seen:
            del self._tasks[k]
        return rows

    def _task_row(self, d):
        ds = self.dispatch
        meta = ds.read_meta(d)
        st = ds.state_of(d)
        out = ds.read_output(d) if st not in ("running", "queued") else None
        started = parse_time(meta.get("started")) or (d / "meta.json").stat().st_mtime
        ended = None
        try:
            ended = (d / "exit").stat().st_mtime
        except OSError:
            pass
        res = (out or {}).get("result") if isinstance(out, dict) else None
        dur = (out or {}).get("duration_ms") if isinstance(out, dict) else None
        dur = dur / 1000 if isinstance(dur, (int, float)) else (ended - started if ended else None)
        cum = (out or {}).get("total_cost_usd") if isinstance(out, dict) else None
        q = err = ""
        if st == "needs_input":
            q = _short(ds.question_of(res), 220)
        elif st == "failed":
            err = _short(next((l for l in reversed(str(res or "").splitlines()) if l.strip()), ""), 200)
            if not err:
                try:
                    tail = (d / "err.log").read_bytes()[-2000:].decode("utf-8", "replace")
                    err = _short(next((l for l in reversed(tail.splitlines()) if l.strip()), ""), 200)
                except OSError:
                    pass
        try:
            title = self.task_title(d, meta)
        except Exception:  # noqa: BLE001 - an unreadable title must not hide the task
            title = meta.get("prompt_preview", d.name)[:80]
        return {"id": meta.get("task_id", d.name), "at": started, "state": st, "project": meta.get("project"),
                "machine": meta.get("machine"), "model": meta.get("model"), "session": meta.get("session_id"),
                "parent": meta.get("parent"), "cum": cum if isinstance(cum, (int, float)) else None,
                "dur": round(dur) if isinstance(dur, (int, float)) else None, "q": q, "err": err, "title": title,
                "direct": bool(meta.get("direct")), "dismissed": isinstance(meta.get("dismissed"), dict),
                "queued": isinstance(meta.get("queued"), dict), "rerouted": meta.get("rerouted_from")}

    def tasks(self):
        rows = self._task_rows()
        by_id = {r["id"]: r for r in rows}
        answered = {r["parent"] for r in rows if r["parent"]}
        ev = []
        st_map = {"done": "ok", "failed": "err", "needs_input": "ask", "running": "run", "cancelled": "cx",
                  "interrupted": "int", "queued": "queued"}
        for r in rows:
            cost = r["cum"]
            p = by_id.get(r["parent"] or "")
            if cost is not None and p and p["cum"] is not None and p["session"] and p["session"] == r["session"]:
                cost = max(0.0, cost - p["cum"])  # total_cost_usd is cumulative over the session (follow_up)
            ev.append({"at": r["at"], "k": "task", "st": st_map.get(r["state"], "run"), "m": r["machine"], "p": r["project"],
                       "t": r["title"], "model": r["model"], "dur": r["dur"], "c": round(cost, 4) if cost is not None else None,
                       "q": r["q"], "err": r["err"], "ans": r["id"] in answered or r["dismissed"], "direct": r["direct"],
                       "rerouted": r["rerouted"], "ref": {"task": r["id"]}})
        return ev

    def meetings(self):
        root = self.dispatch.TASKS / "meetings"
        ev, seen = [], set()
        if not root.is_dir():
            return ev
        for d in root.iterdir():
            f = d / "meeting.json"
            if not f.is_file():
                continue
            seen.add(d.name)
            sig = _sig(f)
            hit = self._meet.get(d.name)
            if not hit or hit[0] != sig:
                try:
                    m = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                turns = m.get("turns") if isinstance(m.get("turns"), list) else []
                state = str(m.get("state") or "")
                hit = (sig, {"at": parse_time(m.get("created")) or f.stat().st_mtime, "k": "meet",
                             "st": {"concluded": "ok", "open": "run", "running": "run"}.get(state, "ok" if m.get("concluded") else "run"),
                             "m": m.get("machine"), "p": m.get("project"), "t": _short(m.get("subject") or i18n.t("ui.reunion_2"), 120),
                             "turns": len(turns), "concluded": parse_time(m.get("concluded")),
                             "archived": bool(m.get("archived")), "ref": {"meeting": m.get("id") or d.name}})
                self._meet[d.name] = hit
            ev.append(hit[1])
        for k in set(self._meet) - seen:
            del self._meet[k]
        return ev

    def loops(self):
        try:
            items = json.loads(self.loops_path.read_text(encoding="utf-8")).get("items") or []
        except (OSError, ValueError, AttributeError):
            items = []
        ev = []
        st_map = {"open": "ask", "todo": "todo", "done": "ok", "dropped": "cx", "dormant": "cx"}
        live = {it.get("id") for it in items if isinstance(it, dict)}
        mem = Path(os.environ.get("MAESTRO_MEMORY") or self.transcripts / "memory")
        for p in sorted((mem / "archive").glob("open-loops-*.json")):
            try:  # closed items archived by registry_upkeep.py (docs/registry.md): kept in the journal
                arch = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(arch, list):
                items = items + [a for a in arch if isinstance(a, dict) and a.get("id") not in live]
        for it in items:
            if not isinstance(it, dict):
                continue
            at = parse_time(it.get("asked_at"))
            no_time = False
            if at is None and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(it.get("date") or "")):
                at, no_time = parse_time(str(it["date"]) + "T00:00:00"), True
            if at is None:
                continue
            ev.append({"at": at, "nt": no_time, "k": "dec", "st": st_map.get(it.get("status"), "ask"),
                       "m": it.get("machine"), "p": it.get("project"),
                       "t": _short(it.get("label") or it.get("question") or it.get("id"), 160),
                       "ans": _short(it.get("answer") or it.get("resolution") or it.get("reponse") or "", 160),
                       "id": it.get("id"), "ref": {"task": it["task_id"]} if it.get("task_id") else None})
        return ev

    def events_log(self):
        ev = []
        try:
            lines = (self.home / "events" / "events.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            return ev
        for line in lines:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            kind = d.get("event")
            if kind not in ("fired", "error"):
                continue
            at = parse_time(d.get("at"))
            if at is None:
                continue
            ev.append({"at": at, "k": "evt", "st": "err" if kind == "error" else "ok", "m": LOCAL_MACHINE,
                       "t": (i18n.t("srv.abonnement", d.get('id', '?')) + " ") + (i18n.t("ui.en_erreur") if kind == "error" else i18n.t("srv.declenche")),
                       "d": _short(d.get("why"), 200), "notify": d.get("notify")})
        return ev

    @staticmethod
    def _desk_what(action):
        """Label of a desk action of the journal (one literal i18n.t per key: the wiring test reads them)."""
        if action == "end_meeting":
            return i18n.t("srv.desk_j_end_meeting")
        if action == "archive_meeting":
            return i18n.t("srv.desk_j_archive_meeting")
        if action in ("desk_show", "show"):
            return i18n.t("srv.desk_j_show")
        if action in ("desk_close", "close"):
            return i18n.t("srv.desk_j_close")
        if action == "box_new":
            return i18n.t("srv.desk_j_box_new")
        if action == "box_rename":
            return i18n.t("srv.desk_j_box_rename")
        if action == "box_delete":
            return i18n.t("srv.desk_j_box_delete")
        if action == "box_put":
            return i18n.t("srv.desk_j_box_put")
        if action == "box_out":
            return i18n.t("srv.desk_j_box_out")
        if action == "postit_new":
            return i18n.t("srv.desk_j_postit_new")
        if action == "postit_edit":
            return i18n.t("srv.desk_j_postit_edit")
        if action == "postit_delete":
            return i18n.t("srv.desk_j_postit_delete")
        if action == "mindmap_new":
            return i18n.t("srv.desk_j_mindmap_new")
        if action == "mindmap_propose":
            return i18n.t("srv.desk_j_mindmap_propose")
        if action == "mindmap_withdraw":
            return i18n.t("srv.desk_j_mindmap_withdraw")
        return str(action or "?")

    @staticmethod
    def _desk_state(status):
        if status == "refused":
            return i18n.t("srv.desk_j_refused")
        if status == "queued":
            return i18n.t("srv.desk_j_queued")
        if status == "applied":
            return i18n.t("srv.desk_j_done")
        if status == "skipped":
            return i18n.t("srv.desk_j_skipped")
        if status == "expired":
            return i18n.t("srv.desk_j_expired")
        return ""

    def desk(self):
        """Producer's actions on the desk: `desk.jsonl` (written by dispatch: meetings ended, boxes, queued or refused
        commands) + outcomes of the commands (desk.json of the desk: applied by which screen, ignored, expired)."""
        ev = []
        st = {"applied": "ok", "queued": "ok", "refused": "err", "skipped": "ok", "expired": "err"}
        try:
            lines = (self.home / "desk.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        for line in lines:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            at = parse_time(d.get("at"))
            if at is None:
                continue
            what = self._desk_what(d.get("action"))
            txt = self._desk_state(d.get("status")) if d.get("status") in ("refused", "queued") else ""
            ev.append({"at": at, "k": "desk", "st": st.get(d.get("status"), "ok"), "m": LOCAL_MACHINE,
                       "t": i18n.t("srv.desk_j_title", what, d.get("target") or "").strip() + (f" ({txt})" if txt else ""),
                       "d": _short(d.get("reason") or d.get("detail"), 200)})
        for p in (self.home / "web" / "desk.json", self.home / "files" / "desk.json"):
            try:
                cmds = json.loads(p.read_text(encoding="utf-8")).get("cmds", [])
            except (OSError, ValueError, AttributeError):
                continue
            for c in cmds:
                if c.get("status") in ("applied", "skipped", "expired") and c.get("done_at"):
                    what = self._desk_what(c.get("action"))
                    res = self._desk_state(c["status"]) + (f" ({c['by']})" if c.get("by") else "")
                    ev.append({"at": float(c["done_at"]), "k": "desk", "st": "err" if c["status"] == "expired" else "ok", "m": LOCAL_MACHINE,
                               "t": i18n.t("srv.desk_j_outcome", what, c.get("target", ""), res), "d": ""})
            break
        return ev

    def quota(self):
        ev, last = [], {}
        try:
            fh = (self.home / "quota-history.jsonl").open(encoding="utf-8")
        except OSError:
            return ev
        with fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                at = parse_time(d.get("at"))
                for win, label in (("five_hour", "5 h"), ("seven_day", i18n.t("srv.fenetre_7_j"))):
                    w = d.get(win) or {}
                    u = w.get("used")
                    if not isinstance(u, (int, float)) or at is None:
                        continue
                    u = u / 100 if u > 1.5 else u
                    key = (d.get("account"), win)
                    prev = last.get(key)
                    last[key] = u
                    if prev is None:
                        continue
                    crossed = [s for s in QUOTA_STEPS if prev < s <= u]
                    if crossed:
                        ev.append({"at": at, "k": "quota", "st": "err" if crossed[-1] >= 0.95 else "warn", "m": None,
                                   "t": i18n.t("srv.quota_fenetre_pct", d.get('account', '?'), label, round(u * 100)),
                                   "d": i18n.t("srv.seuil_de_franchi", round(crossed[-1] * 100))})
        return ev

    def deploys(self):
        ev, backups = [], set()
        try:
            lines = (self.deploy_root / ".dispatch" / "deploys.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        for line in lines:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            at = parse_time(d.get("at"))
            if at is None:
                continue
            backups.add(d.get("sauvegarde"))
            ev.append(self._deploy_ev(at, d.get("groupes") or [], d.get("commit"), d.get("fichiers") or [], d.get("sauvegarde")))
        # Before deploys.jsonl: last deployment of each group (.deployed.json), then dates of the kept backups
        try:
            state = json.loads((self.deploy_root / ".deployed.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        merged = {}
        for g, s in state.items() if isinstance(state, dict) else []:
            if isinstance(s, dict) and s.get("sauvegarde") not in backups:
                m = merged.setdefault(s.get("sauvegarde") or s.get("at"), {"at": s.get("at"), "g": [], "commit": s.get("commit"), "f": []})
                m["g"].append(g)
                m["f"] += s.get("fichiers") or []
        for b, m in merged.items():
            at = parse_time(m["at"])
            if at is not None:
                backups.add(b)
                ev.append(self._deploy_ev(at, m["g"], m["commit"], m["f"], b))
        bdir = self.deploy_root / "deploy-backup"
        if bdir.is_dir():
            for p in bdir.iterdir():
                m = re.fullmatch(r"(\d{8}-\d{6})(-\d+)?", p.name)
                if m and p.name not in backups:
                    at = dt.datetime.strptime(m.group(1), "%Y%m%d-%H%M%S").astimezone().timestamp()
                    ev.append(self._deploy_ev(at, *self._backup_info(p), p.name))
        return ev

    @staticmethod
    def _backup_info(p):
        """deploy.sh backup: (groups, commit, files) from DEPLOY-INFO.json and the kept files."""
        try:
            info = json.loads((p / "DEPLOY-INFO.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            info = {}
        files = sorted(str(f.relative_to(p)) for f in p.rglob("*") if f.is_file() and f.name != "DEPLOY-INFO.json")
        files += [str(f) for f in info.get("nouveaux") or [] if isinstance(f, str)]
        groups = []
        for f in files:
            g = next((g for pre, g in GROUP_OF if f.startswith(pre)), None)
            if g and g not in groups:
                groups.append(g)
        return groups, info.get("source"), files

    @staticmethod
    def _deploy_ev(at, groups, commit, files, backup):
        back = str(commit or "").startswith("retour ")
        what = ", ".join(groups) if groups else ""
        t = (i18n.t("srv.retour_arriere") if back else i18n.t("srv.deploiement")) + (f" {what}" if what else "") + \
            (f" · {commit}" if commit and not back else f" · {commit[7:]}" if back else "")
        n = len(files)
        d = " · ".join(x for x in [i18n.t("srv.fichier", n, 's' if n > 1 else '') if n else "",
                                     ", ".join(Path(f).name for f in files[:3]) + ("…" if n > 3 else "") if n else "",
                                     i18n.t("srv.sauvegarde", backup) if backup else ""] if x)
        return {"at": at, "k": "deploy", "st": "warn" if back else "ok", "m": LOCAL_MACHINE, "t": t, "d": d,
                "files": list(files)[:40]}

    # ---------- journald ----------

    def _jctl(self, args):
        r = subprocess.run(["journalctl", "-q", "--no-pager", "-o", "json", *args], capture_output=True, text=True, timeout=20)
        if r.returncode not in (0, 1):
            raise OSError((r.stderr or "journalctl").strip()[:200])
        out = []
        for line in r.stdout.splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
        return out

    def _cached(self, key, fn):
        hit = self._jd.get(key)
        now = time.time()
        if hit and now - hit[0] < JOURNALD_TTL:
            return hit[1]
        ev = fn()
        self._jd[key] = (now, ev)
        return ev

    @staticmethod
    def _msg(d):
        m = d.get("MESSAGE")
        if isinstance(m, list):  # journald returns a non-UTF-8 message as a byte array
            m = bytes(x for x in m if isinstance(x, int)).decode("utf-8", "replace")
        return str(m or "")

    @staticmethod
    def _ts(d):
        try:
            return int(d["__REALTIME_TIMESTAMP"]) / 1e6
        except (KeyError, ValueError, TypeError):
            return None

    def starts(self):
        def run():
            ev = []
            for name, args, pat in STARTS:
                for d in self._jctl([*args, "-g", pat, "--output-fields=MESSAGE"]):
                    at = self._ts(d)
                    if at is not None:
                        ev.append({"at": at, "k": "svc", "st": "ok", "m": LOCAL_MACHINE, "t": i18n.t("srv.demarre", name),
                                   "d": _short(self._msg(d), 160)})
            return ev
        return self._cached("starts", run)

    def _runs(self, args, key):
        """Lines of a scheduled program grouped by run (_PID), without systemd's lines."""
        runs = {}
        for d in self._jctl([*args, "--output-fields=MESSAGE,_PID,_SYSTEMD_INVOCATION_ID"]):
            msg, at = self._msg(d).strip(), self._ts(d)
            if not msg or at is None or SYSTEMD_LINE.match(msg):
                continue
            k = d.get("_SYSTEMD_INVOCATION_ID") or d.get("_PID") or at
            r = runs.setdefault(k, {"at": at, "lines": []})
            r["lines"].append(msg)
        return list(runs.values())

    def health(self):
        def run():
            ev = []
            for r in self._runs(["-u", "maestro-health"], "health"):
                lines = r["lines"]
                bad = [l for l in lines if HEALTH_BAD.search(l)]
                ok = any(v in l for l in lines for v in i18n.variants("srv.tout_est_en_ordre")) and not bad  # lines kept in the old language
                ev.append({"at": r["at"], "k": "health", "st": "ok" if ok else "warn", "m": None,
                           "t": (i18n.t("srv.releve_de_sante") + " ") + (i18n.t("srv.tout_est_en_ordre_2") if ok else _short(bad[0] if bad else lines[-1], 90)),
                           "d": _short(" · ".join(lines), 400)})
            return ev
        return self._cached("health", run)

    def hygiene(self):
        def run():
            ev = []
            for r in self._runs(["--user", "-u", "maestro-hygiene"], "hyg"):
                lines = r["lines"]
                bad = [l for l in lines if HEALTH_BAD.search(l)]
                ev.append({"at": r["at"], "k": "hyg", "st": "warn" if bad else "ok", "m": None,
                           "t": i18n.t("srv.purge_hebdomadaire") + (" : " + _short(bad[0], 80) if bad else ""),
                           "d": _short(" · ".join(lines), 400)})
            return ev
        return self._cached("hygiene", run)

    # ---------- Director messages ----------

    def messages(self):
        ev = []
        files = sorted(self.transcripts.glob("*.jsonl")) if self.transcripts.is_dir() else []
        alive = set()
        for f in files:
            alive.add(f)
            try:
                st = f.stat()
            except OSError:
                continue
            ino, off, got = self._tr.get(f, (st.st_ino, 0, []))
            if ino != st.st_ino or st.st_size < off:
                off, got = 0, []
            if st.st_size > off:
                read = lines.Lines(f, off)
                got = got + self._parse_lines(read)
                off = read.offset
            self._tr[f] = (st.st_ino, off, got)
            ev += got
        for k in set(self._tr) - alive:
            del self._tr[k]
        return ev

    def _parse_lines(self, lines):
        out = []
        for raw in lines:
            if b'"type":"user"' not in raw and b'"type": "user"' not in raw and b"queued_command" not in raw:
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            at = parse_time(d.get("timestamp"))
            if at is None:
                continue
            for text, where in self.director(d) or []:
                voice = text.startswith("[voice] ")
                text = text[8:] if voice else text
                out.append({"at": at, "k": "msg", "st": None, "m": None, "p": None, "t": _short(text, 160),
                            "x": text[:TEXT_MAX], "d": " · ".join(x for x in [where, i18n.t("srv.dicte") if voice else ""] if x)})
        return out

    # ---------- what the Producer consumes (band of fourteen days) ----------

    def _price(self, model, usage):
        """Dollars of one response, API equivalent: the price table of the engine (dispatch/token_usage.py)."""
        ds = self.dispatch
        rate = ds.INPUT_PRICE[ds.model_family(model) or "opus"]
        return ds._tok_weight(ds._tok(usage)) * rate / 1e6

    def _producer(self, events, sessions, sources, day, today):
        """(band, sources): the reading goes on in its thread, `ready` False while the first one is not over."""
        self.usage.refresh()
        figures, first = self.usage.figures(skip=sessions) if self.usage.ready else ({}, None)
        bad = self.usage.unreadable
        src = {"n": len(self.usage), "since": first}
        if bad:
            src["error"] = _short(", ".join(bad), 160)
        band = producer_usage.band(figures, first, events, day, today)
        return {"ready": self.usage.ready, **band}, {**sources, "producer_usage": src}

    # ---------- assemblage ----------

    SOURCES = (("tâches", "tasks"), ("réunions", "meetings"), ("registre", "loops"), ("maestro-events", "events_log"),
               ("producer", "desk"),
               ("quota", "quota"), ("déploiements", "deploys"), ("services", "starts"), ("santé", "health"),
               ("hygiène", "hygiene"), ("messages", "messages"))
    JOURNALD = {"starts", "health", "hygiene"}

    def all_events(self):
        now = time.time()
        if now - self._all[0] < EVENTS_TTL:
            return self._all[1], self._all[2]
        events, sources = [], {}
        for name, fn in self.SOURCES:
            if fn in self.JOURNALD and not self.journald:
                sources[name] = {"n": 0, "off": True}
                continue
            try:
                got = getattr(self, fn)()
            except Exception as e:  # noqa: BLE001 - a failing source does not stop the journal
                sources[name] = {"n": 0, "error": _short(f"{type(e).__name__}: {e}", 160)}
                continue
            events += got
            sources[name] = {"n": len(got), "since": day_of(min(e["at"] for e in got)) if got else None}
        events.sort(key=lambda e: e["at"], reverse=True)
        self._all = (now, events, sources)
        return events, sources

    @staticmethod
    def _kpi(sel):
        tasks = [e for e in sel if e["k"] == "task"]
        cost = sum(e["c"] for e in tasks if e.get("c"))
        return {"tasks": len(tasks), "failed": sum(e["st"] == "err" for e in tasks),
                "waiting": sum(e["st"] == "ask" and not e.get("ans") for e in tasks) + sum(e["st"] == "ask" for e in sel if e["k"] == "dec"),
                "running": sum(e["st"] == "run" for e in tasks),
                "deploys": sum(e["k"] == "deploy" for e in sel), "meetings": sum(e["k"] == "meet" for e in sel),
                "messages": sum(e["k"] == "msg" for e in sel), "cost": round(cost, 2)}

    @staticmethod
    def _days(events):
        days = {}
        for e in events:
            loc = _local(e["at"])
            k = loc.strftime("%Y-%m-%d")
            d = days.get(k)
            if d is None:
                d = days[k] = {"day": k, "n": 0, "tasks": 0, "spark": [[0, 0, 0] for _ in range(SPARK)]}
            d["n"] += 1
            d["tasks"] += e["k"] == "task"
            b = d["spark"][min(SPARK - 1, loc.hour * SPARK // 24)]
            b[0] += 1
            b[1] += e.get("st") == "err"
            b[2] += e.get("st") == "ask"
        return days

    def get(self, day=None, q=None):
        t0 = time.time()
        with self.lock:
            events, sources = self.all_events()
            sessions = {row["session"] for _, row in self._tasks.values() if row["session"]}
        today = day_of(t0)
        if not day or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            day = today
        days = self._days(events)
        days.setdefault(today, {"day": today, "n": 0, "tasks": 0, "spark": [[0, 0, 0] for _ in range(SPARK)]})
        sel = [e for e in events if day_of(e["at"]) == day]
        band, sources = self._producer(events, sessions, sources, day, today)
        res = {"producer": band, "day": day, "today": today, "now": t0, "days": sorted(days.values(), key=lambda d: d["day"], reverse=True),
               "events": sel, "kpi": self._kpi(sel), "sources": sources}
        q = " ".join(str(q or "").split()).lower()
        if q:
            def hay(e):
                return " ".join(str(e.get(k) or "") for k in ("t", "d", "x", "p", "m", "q", "err", "ans", "id")).lower() + \
                    " " + " ".join(str(v) for v in (e.get("ref") or {}).values()).lower()
            words = q.split()
            found = [e for e in events if all(w in hay(e) for w in words)]
            res["q"], res["matches"], res["more"] = q, found[:SEARCH_MAX], max(0, len(found) - SEARCH_MAX)
        res["took_ms"] = round((time.time() - t0) * 1000)
        return res
