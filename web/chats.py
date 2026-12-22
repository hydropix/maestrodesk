"""Free discussions.
The Director opens from the desk a conversation unrelated to the projects: each discussion is a separate
Claude Code session on the host (`claude -p`, Opus effort medium, Sonnet when the Producer's quota is in
caution), in its own disposable folder. It sees neither the projects, nor the Producer, nor the registry, nor
~/.dispatch: each turn runs in an isolated `systemd-run --user` unit (PrivateUsers, /home replaced by a
tmpfs where only the discussion's folder is mounted back, private /tmp, read-only system) with a separate token
(`~/.dispatch/chat-token`, `CLAUDE_CODE_OAUTH_TOKEN=...`, read by systemd as EnvironmentFile, never by the session);
claude side: `acceptEdits` (writing in the current folder only), `--permission-prompts none`, no Bash,
WebSearch / WebFetch allowed.
Data: ~/.dispatch/tasks/chats/<id>/: chat.json, tNN/ (a turn = task folder: prompt.txt, meta.json,
out.json, err.log, exit), work/ (session folder: attachments in pj/, written files), cfg/
(CLAUDE_CONFIG_DIR: session resumed by --resume). No meta.json at the first level: neither `tasks`, nor wait-any, nor
hygiene.py takes it for a task. Delete = erase the folder. The desk drives everything (`tick`, 4 s).
"""
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402
import prompts  # noqa: E402

ID_RE = re.compile(r"c\d{4}-\d{6}-[0-9a-f]{4}")
MODEL = os.environ.get("MAESTRO_CHAT_MODEL", "opus")
PRUDENT_MODEL = os.environ.get("MAESTRO_CHAT_PRUDENT_MODEL", "sonnet")  # Producer's quota in caution or worse
EFFORT = os.environ.get("MAESTRO_CHAT_EFFORT", "medium")
# off = without isolated unit (tests, fake claude); never in service: without isolation the session would see ~/.dispatch
ISOLATE = os.environ.get("MAESTRO_CHAT_ISOLATE", "on") != "off"
TEXT_MAX = 20_000
TITLE_MAX = 80
ATTACH_MAX = 10                 # attachments per message
WORK_MAX = 500 << 20            # bytes of the work/ folder: beyond that, new messages refused
PURGE_DAYS = 30                 # non-archived discussion without a message for 30 d -> erased
PURGE_EVERY = 3600              # s between two purge passes
LIST_MAX = 40                   # non-archived discussions listed in /api/state (+ all the archived ones)
TURN_TIMEOUT = 1800             # s: a longer turn is stopped (web search that never ends)
PRUDENT_LEVELS = ("prudence", "tendu", "plafond")
DENIED = ["Bash", "NotebookEdit", "ExitPlanMode", "Monitor", "ScheduleWakeup", "CronCreate", "CronDelete",
          "RemoteTrigger"]
ALLOWED = ["WebSearch", "WebFetch"]
BRIEF = prompts.render("chat_brief", "desk", i18n.lang())  # prompts/desk/<lang>.md (persona filled in)


class ChatError(ValueError):
    pass


def now_s():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _ts(s):
    try:
        return time.mktime(time.strptime(s, "%Y-%m-%d %H:%M:%S"))
    except (TypeError, ValueError):
        return 0.0


def clean_title(text):
    t = re.sub(r"^\[voice\]\s*", "", " ".join(str(text or "").split()))
    return t[:TITLE_MAX - 1] + "…" if len(t) > TITLE_MAX else t


def dir_size(p):
    total = 0
    for root, _, names in os.walk(p):
        for n in names:
            try:
                total += os.lstat(os.path.join(root, n)).st_size
            except OSError:
                pass
    return total


class Chats:
    def __init__(self, core, upload_local=None, root=None, token=None, clock=time.time):
        self.core, self.upload_local, self.clock = core, upload_local, clock
        self.root = Path(root) if root else Path(core.TASKS) / "chats"
        self.token = Path(token) if token else Path(core.HOME) / "chat-token"
        self.last_purge = 0.0

    # ---------- fichiers ----------
    def _dir(self, cid):
        if not ID_RE.fullmatch(cid or ""):
            raise ChatError(i18n.t("srv.discussion_inconnue", cid))
        d = self.root / cid
        if not (d / "chat.json").exists():
            raise ChatError(i18n.t("srv.discussion_inconnue", cid))
        return d

    @staticmethod
    def _read(d):
        return json.loads((d / "chat.json").read_text(encoding="utf-8"))

    @staticmethod
    def _write(d, x, touch=True):
        if touch:
            x["updated"] = now_s()
        tmp = d / f"chat.json.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(x, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, d / "chat.json")

    def _lock(self, d):
        return self.core.meeting_lock(d)  # flock on d/lock (multi-threaded desk)

    def _turn_state(self, td):
        if not td.exists():
            return "failed"
        try:
            return self.core.turn_state(td)
        except Exception:  # noqa: BLE001
            return "failed"

    def _last_state(self, d, x):
        return self._turn_state(d / x["turns"][-1]["dir"]) if x.get("turns") else "done"

    # ---------- ready? quota ----------
    def ready(self):
        """{ok, why}: token present (non-empty file, owner only), local machine in the registry."""
        if ISOLATE:
            try:
                st = self.token.stat()
            except OSError:
                return {"ok": False, "why": i18n.t("srv.jeton_des_discussions_absent_dispatch_ch")}
            if not st.st_size:
                return {"ok": False, "why": i18n.t("srv.jeton_des_discussions_vide_dispatch_chat")}
            if st.st_mode & 0o077:
                return {"ok": False, "why": i18n.t("srv.jeton_des_discussions_lisible_par_d")}
        try:
            self._local(self.core.load_config())
        except ChatError as e:
            return {"ok": False, "why": str(e)}
        return {"ok": True, "why": ""}

    @staticmethod
    def _local(cfg):
        for name, m in (cfg.get("machines") or {}).items():
            if m.get("transport") == "local":
                return name, m
        raise ChatError(i18n.t("srv.aucune_machine_locale_homelab_au_registr"))

    def quota(self, cfg=None):
        """Producer's account (the host's): {level, model, blocked, cut, why, resets}. Error -> green (never
        blocking on an internal error, like quota_route)."""
        core = self.core
        cfg = cfg or core.load_config()
        producer = core.producer_account(cfg)
        res = {"account": producer, "level": "inconnu", "model": MODEL, "blocked": False, "cut": False, "why": "",
               "resets": None}
        try:
            st = core._quota_guard().states(cfg, producer).get(producer) or {}
            res["level"] = st.get("level", "inconnu")
        except Exception:  # noqa: BLE001
            pass
        if res["level"] in PRUDENT_LEVELS:
            res["model"] = PRUDENT_MODEL
        try:
            s = core.survival_state(cfg)
        except Exception:  # noqa: BLE001
            s = {}
        if s.get("blocked"):
            res.update(blocked=True, cut=bool(s.get("active")), why=s.get("why", ""), resets=s.get("resets"))
        return res

    # ---------- actions ----------
    def open(self, text="", attachments=None):
        """New discussion; first message launched right away if there is one."""
        r = self.ready()
        if not r["ok"]:
            raise ChatError(r["why"])
        self.root.mkdir(parents=True, exist_ok=True)
        cid = time.strftime("c%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        d = self.root / cid
        d.mkdir()
        (d / "work").mkdir()
        (d / "cfg").mkdir()
        x = {"id": cid, "title": clean_title(text) or i18n.marker("free_chat"), "titled": False, "created": now_s(),
             "session_id": str(uuid.uuid4()), "turns": []}
        self._write(d, x)
        if (text or "").strip() or attachments:
            try:
                return self.say(cid, text, attachments)
            except ChatError:
                shutil.rmtree(d, ignore_errors=True)  # nothing went out: no empty discussion left behind
                raise
        return x

    def say(self, cid, text, attachments=None):
        text = (text or "").replace("\r\n", "\n").strip()
        atts = [str(a) for a in (attachments or [])][:ATTACH_MAX + 1]
        if len(atts) > ATTACH_MAX:
            raise ChatError(i18n.t("ui.pieces_jointes_au_plus_par_message", ATTACH_MAX))
        if not text and not atts:
            raise ChatError(i18n.t("srv.message_vide"))
        if len(text) > TEXT_MAX:
            raise ChatError(i18n.t("srv.message_trop_long"))
        d = self._dir(cid)
        with self._lock(d):
            x = self._read(d)
            prev = self._last_state(d, x)
            if prev == "running":
                raise ChatError(i18n.t("srv.la_discussion_repond_encore_attendre_sa"))
            r = self.ready()
            if not r["ok"]:
                raise ChatError(r["why"])
            cfg = self.core.load_config()
            q = self.quota(cfg)
            if q["blocked"]:
                raise ChatError(i18n.t("srv.limite_de_quota_du_producer_atteinte", q['why']))
            if dir_size(d / "work") > WORK_MAX:
                raise ChatError(i18n.t("srv.dossier_de_la_discussion_plein_500"))
            names = self._attach(d, atts)
            prompt = text
            if names:
                prompt = "\n".join(i18n.t("srv.piece_jointe_pj", n) for n in names) + ("\n\n" + text if text else "")
            if prev in ("interrupted", "failed", "cancelled") and x["turns"]:
                prompt = (i18n.t("srv.ta_reponse_precedente_a_ete_coupee") + "\n\n") + prompt
            self._turn(d, x, prompt, text, names, q["model"], cfg)
            if not x.get("titled") and text and x["title"] in (*i18n.forms("free_chat"), ""):
                x["title"] = clean_title(text)
            self._write(d, x)
            return x

    def _attach(self, d, atts):
        """Director attachments ("date/name" of /api/upload) copied into work/pj/ -> names."""
        if not atts:
            return []
        if not self.upload_local:
            raise ChatError(i18n.t("srv.pieces_jointes_indisponibles"))
        pj = d / "work" / "pj"
        pj.mkdir(exist_ok=True)
        names = []
        for rel in atts:
            try:
                src, _ = self.upload_local(rel)
            except Exception as e:  # noqa: BLE001  (UploadError, FileError)
                raise ChatError(i18n.t("srv.piece_jointe_introuvable", rel, e))
            src = Path(src)
            name = re.sub(r"[^\w.\- ()]+", "_", src.name).strip(" .") or "file"
            stem, ext = os.path.splitext(name)
            k = 2
            while (pj / name).exists():
                name = f"{stem}-{k}{ext}"
                k += 1
            shutil.copyfile(src, pj / name)
            names.append(name)
        return names

    def args(self, x, model, resume):
        a = ["-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
             "--permission-mode", "acceptEdits", "--permission-prompts", "none", "--setting-sources", "",
             "--strict-mcp-config", "--allowedTools", ",".join(ALLOWED), "--disallowedTools", ",".join(DENIED),
             "--model", model, "--effort", EFFORT, "--append-system-prompt", BRIEF]
        a += ["--resume", x["session_id"]] if resume else ["--session-id", x["session_id"]]
        return a

    def _turn(self, d, x, prompt, text, names, model, cfg):
        _, machine = self._local(cfg)
        n = len(x["turns"]) + 1
        td = d / f"t{n:02d}"
        td.mkdir()
        tid = f"{x['id']}-t{n:02d}"
        (td / "prompt.txt").write_text(prompt, encoding="utf-8")
        cmd = [machine.get("claude", "claude"), *self.args(x, model, resume=n > 1)]
        run = self._launch(d, td, tid, cmd)
        self.core.write_meta(td, {"task_id": tid, "chat": x["id"], "machine": "homelab", "project": "",
                                  "session_id": x["session_id"], **run, "started": now_s(), "model": model,
                                  "prompt_preview": (text or i18n.t("ui.piece_jointe_2"))[:200], "seen": True})
        x["turns"].append({"n": n, "dir": td.name, "text": text, "files": names, "at": now_s(), "model": model})

    def _launch(self, d, td, tid, cmd):
        core = self.core
        work = d / "work"
        if not ISOLATE:
            return core.launch_local(td, tid, cmd, str(work))
        home = Path.home()
        unit = f"maestro-chat-{tid}.service"
        env = {"T": str(td), "GRACE": str(core.GRACE), "BG_WAIT": str(core.BG_WAIT), "PATH": core.LOCAL_PATH,
               "UNIT_STOPS_ALL": "1", "HOME": str(home), "CLAUDE_CONFIG_DIR": str(d / "cfg"), **core.WORKER_ENV}
        props = ["PrivateUsers=yes", "TemporaryFileSystem=/home", "PrivateTmp=yes", "ProtectSystem=strict",
                 "InaccessiblePaths=-/srv", f"BindPaths={d}", f"BindReadOnlyPaths={home}/.local/bin",
                 f"BindReadOnlyPaths=-{home}/.local/share/claude", f"EnvironmentFile={self.token}",
                 "Nice=10", "TimeoutStopSec=15", "MemoryMax=2G", f"RuntimeMaxSec={TURN_TIMEOUT}"]
        run = ["systemd-run", "--user", "--quiet", "--collect", "--expand-environment=no", f"--unit={unit}",
               f"--description=Maestro : discussion {tid}", f"--working-directory={work}",
               *(x for p in props for x in ("-p", p)), *(f"--setenv={k}={v}" for k, v in env.items()),
               "sh", "-c", core.WRAPPER, "sh", *cmd]
        try:
            r = subprocess.run(run, capture_output=True, text=True, timeout=30, env=core.user_bus_env())
        except (OSError, subprocess.TimeoutExpired) as e:
            r, why = None, str(e)[:300]
        else:
            why = r.stderr.strip()[-300:] or f"code {r.returncode}"
        if r is None or r.returncode:
            # Never fall back outside the isolated unit: the session would see all of ~/.dispatch
            (td / "err.log").write_text((i18n.t("srv.lancement_isole_impossible", why) + "\n"), encoding="utf-8")
            (td / "exit").write_text("1")
            return {"launch_error": why}
        q = subprocess.run(["systemctl", "--user", "show", "-p", "MainPID", "--value", unit],
                           capture_output=True, text=True, timeout=10, env=core.user_bus_env())
        pid = int(q.stdout.strip() or 0) or None
        # core.launcher_id: absent from a dispatch older than the desk
        return {**(core.launcher_id(pid) if hasattr(core, "launcher_id") else {"pid": pid}), "unit": unit}

    def stop(self, cid, why=None):
        """Stops the current turn (the discussion stays open)."""
        d = self._dir(cid)
        with self._lock(d):
            x = self._read(d)
            if x.get("turns"):
                td = d / x["turns"][-1]["dir"]
                if self._turn_state(td) == "running":
                    meta = self.core.read_meta(td)
                    meta.pop("leftover_processes", None)
                    self.core.stop_worker(meta)
                    meta["cancelled"] = True
                    if why:
                        meta["cut"] = why
                    self.core.write_meta(td, meta)
                    (td / "exit").write_text("143")
            self._write(d, x, touch=False)
            return x

    def archive(self, cid, archived=True):
        d = self._dir(cid)
        with self._lock(d):
            x = self._read(d)
            if archived and not x.get("archived"):
                x["archived"] = now_s()
            elif not archived:
                x.pop("archived", None)
            self._write(d, x, touch=False)
            return x

    def rename(self, cid, title):
        title = clean_title(title)
        if not title:
            raise ChatError(i18n.t("srv.titre_vide"))
        d = self._dir(cid)
        with self._lock(d):
            x = self._read(d)
            x.update(title=title, titled=True)
            self._write(d, x, touch=False)
            return x

    def delete(self, cid):
        """Stops the current turn then erases the whole folder (thread, files, session)."""
        self.stop(cid)
        d = self._dir(cid)
        shutil.rmtree(d)
        return {"id": cid, "deleted": True}

    # ---------- desk loop ----------
    def tick(self):
        """Hard limit at 95 % (cut-off): current turn stopped. Purge of forgotten discussions."""
        if not self.root.is_dir():
            return
        rows = [r for r in self.rows(limit=10_000) if r["busy"]]
        if rows:
            q = self.quota()
            for r in rows:
                if q["cut"]:
                    self.stop(r["id"], why=i18n.t("srv.limite_dure_de_quota_du_producer", q['why']))
        if self.clock() - self.last_purge >= PURGE_EVERY:
            self.last_purge = self.clock()
            self.purge()

    def purge(self):
        """Non-archived discussions without activity for PURGE_DAYS days -> erased."""
        gone = []
        limit = self.clock() - PURGE_DAYS * 86400
        for d in sorted(self.root.iterdir()) if self.root.is_dir() else []:
            if not ID_RE.fullmatch(d.name):
                continue
            try:
                x = self._read(d)
            except (OSError, ValueError):
                continue
            if x.get("archived") or _ts(x.get("updated")) > limit or self._last_state(d, x) == "running":
                continue
            shutil.rmtree(d, ignore_errors=True)
            gone.append(d.name)
        return gone

    # ---------- vues ----------
    def summary(self, d, x):
        st = self._last_state(d, x)
        last = x["turns"][-1] if x.get("turns") else None
        return {"id": x["id"], "title": x.get("title") or i18n.marker("free_chat"), "created": x.get("created"),
                "updated": x.get("updated"), "turns": len(x.get("turns") or []), "busy": st == "running",
                "state": st, "archived": x.get("archived"), "model": last.get("model") if last else None}

    def rows(self, limit=LIST_MAX):
        """The last `limit` non-archived ones (most recent first) + all the archived ones."""
        if not self.root.is_dir():
            return []
        res = []
        for d in self.root.iterdir():
            if not ID_RE.fullmatch(d.name):
                continue
            try:
                res.append(self.summary(d, self._read(d)))
            except (OSError, ValueError, KeyError):
                continue
        res.sort(key=lambda r: r.get("updated") or "", reverse=True)
        live = [r for r in res if not r["archived"]][:limit]
        return live + [r for r in res if r["archived"]]

    def _files(self, d):
        work = d / "work"
        out = []
        for root, dirs, names in os.walk(work):
            dirs[:] = sorted(x for x in dirs if not x.startswith("."))
            for n in sorted(names):
                p = Path(root) / n
                rel = p.relative_to(work).as_posix()
                try:
                    st = p.stat()
                except OSError:
                    continue
                out.append({"name": rel, "size": st.st_size, "at": time.strftime("%Y-%m-%d %H:%M:%S",
                                                                                 time.localtime(st.st_mtime)),
                            "pj": rel.startswith("pj/")})
                if len(out) >= 200:
                    return out
        return out

    def detail(self, cid):
        d = self._dir(cid)
        x = self._read(d)
        msgs = []
        for t in x.get("turns") or []:
            td = d / t["dir"]
            msgs.append({"k": "user", "n": t["n"], "text": t.get("text", ""), "files": t.get("files") or [],
                         "at": t["at"]})
            st = self._turn_state(td)
            m = {"k": "session", "n": t["n"], "state": st, "model": t.get("model"), "at": t["at"]}
            try:
                meta = self.core.read_meta(td)
            except Exception:  # noqa: BLE001
                meta = {}
            if meta.get("cut"):
                m["cause"] = meta["cut"]
            if st == "running":
                m["live"] = self.core.stream_view(td)
            else:
                out = {}
                try:
                    out = self.core.read_output(td) or {}
                except Exception:  # noqa: BLE001
                    pass
                m["text"] = (out.get("result") or "").strip()
                if out.get("total_cost_usd") is not None:
                    m["cost"] = out["total_cost_usd"]
                if not m["text"]:
                    texts = self.core.stream_view(td)["texts"]
                    m["text"] = "\n\n".join(texts)
                if st in ("failed", "interrupted"):
                    try:
                        m["error"] = (td / "err.log").read_text(encoding="utf-8", errors="replace").strip()[-400:]
                    except OSError:
                        m["error"] = ""
            msgs.append(m)
        return {**self.summary(d, x), "messages": msgs, "files": self._files(d), "quota": self.quota(),
                "ready": self.ready()}

    def file(self, cid, name):
        """Path of a file in the discussion's folder (work/), never outside it."""
        d = self._dir(cid)
        work = (d / "work").resolve()
        p = (work / str(name or "")).resolve()
        if not str(p).startswith(str(work) + os.sep) or not p.is_file():
            raise ChatError(i18n.t("srv.fichier_introuvable"))
        return p
