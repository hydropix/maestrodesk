"""Talking to a task from its window: copy of its files (large ones go on in a thread), question to Haiku, message to the worker,
question dismissed. web/app.py imports every name of this file again and gives it UPLOADS, MAX_MESSAGE and refuse_if_stopping."""
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import server as dispatch  # registry, task reading
import files
import i18n
import prompts  # noqa: E402  (prompts/desk/<lang>.md)
from machines_view import read_json
from task_titles import DIRECT_SUFFIX, TASK_SPLIT, task_title
from task_view import _tool_line, dismissed_of, task_file
from transcript_text import _flatten

HOME = Path.home()
UPLOADS = MAX_MESSAGE = refuse_if_stopping = None  # set by app.py: attachments, longest message, refusal while the desk stops


COPYING = {}  # (task, n) -> (thread, result): copies of large files in progress, continued after the 202 answer
COPYING_LOCK = threading.Lock()
COPY_POLL = 2   # s: same, for a page that shows the progress and asks again (&poll=1)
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


FOLLOW_STATES = ("done", "needs_input", "failed", "interrupted")
FOLLOW_LOCK = threading.Lock()


WORKER_ATTACH_MAX = 10  # like composer.js PIECES_MAX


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
