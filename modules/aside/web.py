"""Aside module: throwaway side discussion on a selection of the desk, POST /api/m/aside/ask (docs/modules.md#shipped-modules)."""
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402
import prompts  # noqa: E402

app = None  # web/app.py, set by register(): task helpers, Producer transcript, claude binary

# ---------- aside: parallel, throwaway discussion on a selection ----------
# Nothing is written anywhere: neither in Maestro's conversation nor on disk (no session
# recorded). The aside's thread is kept by the page and sent back with each question.
# haiku / sonnet: the excerpt + the message, document or task it comes from.
# full: fork of Maestro's session (--resume … --fork-session --no-session-persistence),
# same model, without reusing its cache; the original session is never modified (verified on 2026-12-06, docs/modules.md#shipped-modules).

ASIDE_ID = re.compile(r"[\w-]{1,40}")
ASIDE_MODES = {"haiku": "haiku", "sonnet": "sonnet", "full": None}
ASIDE_BODY = 400_000       # request bytes
ASIDE_QUOTE = 4_000        # characters of the excerpt
ASIDE_CONTEXT = 40_000     # characters of context (message, document, task)
ASIDE_QUESTION = 2_000
ASIDE_TURNS = 12           # previous exchanges sent back to the model
ASIDE_COOLDOWN = 3         # s between two questions of the same aside
ASIDE_PARALLEL = 3         # asides waiting for an answer, all combined (at most 1 « full »)
ASIDE_TIMEOUT = {"haiku": 120, "sonnet": 180, "full": 300}
ASIDE_DEFAULT, ASIDE_SYSTEM, ASIDE_FULL_FRAME = (prompts.render(n, "desk", i18n.lang())  # prompts/desk/<lang>.md
                                              for n in ("aside_default", "aside_system", "aside_full_frame"))
# Prompt cache off: each aside question has a fresh prefix (without tools, it cannot reuse
# Maestro's cache; the question changes every time); writing the cache would cost 2× the input
# for nothing (measured on 2026-12-06: 0 reads from one question to the next).
ASIDE_ENV = {**os.environ, "DISABLE_PROMPT_CACHING": "1"}
MAESTRO_DIR = Path(os.environ.get("MAESTRO_DIR", Path.home() / "maestro"))  # working folder of the session (--resume)
ASIDE_LOCK = threading.Lock()
ASIDING, ASIDED = {}, {}  # aside -> mode, for those awaiting an answer; aside -> end of the last question


def _aside_text(v, n):
    return str(v or "").replace("\r\n", "\n").strip()[:n]


def aside_context(source, context):
    """Context given to the model: for a task, its request and report read from disk;
    otherwise the text sent by the page (message, document, memory), bounded."""
    task = str(source.get("task") or "")
    if task and app.TASK_ID.fullmatch(task):
        d = app.dispatch.task_dir(task)
        if d.is_dir():
            meta = app.dispatch.read_meta(d)
            try:
                prompt = app.TASK_SPLIT.split((d / "prompt.txt").read_text(encoding="utf-8", errors="replace"), 1)[-1]
            except OSError:
                prompt = ""
            out = app.read_json(d / "out.json")
            result = str(out.get("result") or "") if isinstance(out, dict) else ""
            head = (i18n.t("m_aside.tache_projet_pc_etat", task, app.task_title(d, meta), meta.get('project'), meta.get('machine'), app.dispatch.state_of(d)))
            half = ASIDE_CONTEXT // 2
            return (i18n.t("m_aside.demande_faite_au_worker_compte_rendu", head, prompt[:half], result[-half:] if result else i18n.t("m_aside.pas_encore_de_compte_rendu")))
    return _aside_text(context, ASIDE_CONTEXT)


def aside_prompt(mode, source, quote, context, history, question):
    kind = {"chat": i18n.t("m_aside.un_message_de_la_conversation_avec"), "task": i18n.t("m_aside.une_tache"), "report": i18n.t("m_aside.le_rapport_d_une_tache"),
            "doc": i18n.t("m_aside.un_document"), "mem": i18n.t("m_aside.la_memoire_du_producer"), "q": i18n.t("m_aside.une_question_en_attente")}.get(source.get("kind"), i18n.t("m_aside.le_bureau"))
    title = _aside_text(source.get("title"), 200)
    parts = [ASIDE_FULL_FRAME] if mode == "full" else []
    parts.append(i18n.t("m_aside.extrait_selectionne_par_le_director_dans", kind, (' ' + i18n.t("core.entre_guillemets", title)) if title else '', quote))
    if mode != "full" and context:
        parts.append(i18n.t("m_aside.contexte_d_ou_vient_l_extrait", context))
    if history:
        parts.append((i18n.t("m_aside.echanges_precedents_de_cet_aparte") + "\n") + "\n\n".join(i18n.t("m_aside.le_director_toi", h['q'], h['a']) for h in history))
    parts.append(i18n.t("m_aside.question_du_director", question))
    return "\n\n".join(parts)


def aside_ask(data):
    aid = str(data.get("aside", ""))
    if not ASIDE_ID.fullmatch(aid):
        raise ValueError(i18n.t("m_aside.aparte_invalide"))
    mode = str(data.get("mode", "haiku"))
    if mode not in ASIDE_MODES:
        raise ValueError(i18n.t("m_aside.modele_inconnu"))
    quote = _aside_text(data.get("quote"), ASIDE_QUOTE)
    if not quote:
        raise ValueError(i18n.t("m_aside.extrait_vide"))
    question = _aside_text(data.get("question"), ASIDE_QUESTION) or ASIDE_DEFAULT
    source = data.get("source") if isinstance(data.get("source"), dict) else {}
    hist = data.get("history") if isinstance(data.get("history"), list) else []
    history = [{"q": _aside_text(h.get("q"), ASIDE_QUESTION), "a": _aside_text(h.get("a"), 8_000)}
               for h in hist[-ASIDE_TURNS:] if isinstance(h, dict)]
    with ASIDE_LOCK:
        if aid in ASIDING:
            raise app.Busy(i18n.t("m_aside.une_question_est_deja_en_cours"))
        wait = ASIDED.get(aid, 0) + ASIDE_COOLDOWN - time.time()
        if wait > 0:
            raise app.Busy(i18n.t("m_aside.attends_s", int(wait) + 1))
        if len(ASIDING) >= ASIDE_PARALLEL:
            raise app.Busy(i18n.t("m_aside.d_autres_apartes_attendent_leur_reponse"))
        if mode == "full" and "full" in ASIDING.values():
            raise app.Busy(i18n.t("m_aside.un_aparte_avec_le_contexte_complet"))
        ASIDING[aid] = mode
    try:
        if not app.maestro_token_fresh():
            raise RuntimeError(i18n.t("m_aside.connexion_du_producer_en_cours_de"))
        # No tools, no MCP server, no settings or hooks, nothing recorded
        args = ["-p", "--no-session-persistence", "--tools", "", "--strict-mcp-config", "--setting-sources", "",
                "--output-format", "json"]
        cwd, model = app.HOME, ASIDE_MODES[mode]
        if mode == "full":
            app.TRANSCRIPT.refresh()
            path, model = app.TRANSCRIPT.path, app.TRANSCRIPT.model
            if not path or not re.fullmatch(r"[\w-]{8,64}", path.stem):
                raise RuntimeError(i18n.t("m_aside.session_du_producer_introuvable"))
            args += ["--resume", path.stem, "--fork-session"] + (["--model", model] if model else [])
            cwd, context = MAESTRO_DIR, ""
        else:
            args += ["--model", model, "--system-prompt", ASIDE_SYSTEM]
            context = aside_context(source, data.get("context"))
        text = aside_prompt(mode, source, quote, context, history, question)
        try:
            r = subprocess.run([app.CLAUDE, *args], input=text, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=ASIDE_TIMEOUT[mode], cwd=str(cwd), env=ASIDE_ENV)
        except subprocess.TimeoutExpired:
            raise RuntimeError(i18n.t("m_aside.pas_de_reponse_du_modele_en", ASIDE_TIMEOUT[mode] // 60))
        except OSError as e:
            raise RuntimeError(i18n.t("srv.claude_introuvable", e))
        try:
            out = json.loads(r.stdout)
        except json.JSONDecodeError:
            out = None
        out = out if isinstance(out, dict) else {}
        answer = str(out.get("result") or "").strip()
        if r.returncode != 0 or out.get("is_error") or not answer:
            why = answer or (r.stderr or r.stdout).strip()
            raise RuntimeError((i18n.t("m_aside.le_modele_n_a_pas_repondu") + " ") + (why.splitlines() or ["?"])[-1][:300])
        u = out.get("usage") or {}
        return {"answer": answer[:20_000], "question": question, "at": time.time(), "mode": mode,
                "model": ", ".join(out.get("modelUsage") or {}) or model, "cost": out.get("total_cost_usd"),
                "tokens": {"input": u.get("input_tokens"), "cache_read": u.get("cache_read_input_tokens"),
                           "cache_write": u.get("cache_creation_input_tokens"), "output": u.get("output_tokens")}}
    finally:
        with ASIDE_LOCK:
            ASIDING.pop(aid, None)
            now = time.time()
            ASIDED[aid] = now
            for k in [k for k, t in ASIDED.items() if now - t > 3600]:
                del ASIDED[k]


def register(api):
    global app
    app = api.app
    api.route("POST", "/api/m/aside/ask", lambda data, handler: aside_ask(data), max_body=ASIDE_BODY)
