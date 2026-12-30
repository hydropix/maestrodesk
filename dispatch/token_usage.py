"""Part of core.py (loaded by `_part`, docs/architecture.md#parts-of-corepy); it never imports core.
Context, tokens and API-equivalent cost of a task (desk gauges), price of the prompt cache: warnings and refusal of
a follow-up."""
import json
import os
import re
import time
from pathlib import Path

import i18n
import settings
from denials import USAGE_CHUNK
from stream_out import read_output, run_model
from task_store import TASKS, read_meta

MODEL_ALIASES = ("opus", "sonnet", "haiku", "fable")
# Exact model behind each alias (read from the `init` event with claude 2.1.354, 2026-12-21). To update when an alias
# moves to a new version: model_switch compares it with the model of the last run (docs/tasks.md).
MODEL_CURRENT = {"opus": "claude-opus-5-6", "sonnet": "claude-sonnet-5-6", "haiku": "claude-haiku-5-5",
                 "fable": "claude-fable-5-2"}
MODEL_VERSION = re.compile(r"claude-[a-z]+-(\d{1,2})(?:-(\d{1,2}))?(?!\d)")

# Prompt cache specific to the exact model (5.5 and 5.6 do not share it): a follow_up that changes model re-reads
# the whole conversation cold
# (1 h cache write = 2x the input price) instead of re-reading it from cache (0.05x); same after the cache lifetime.
# Small contexts and heavy ones are warned about; the Producer's follow_up on a heavy one that would lose the cache
# is refused unless confirm_cost=true (follow_cost_guard, follow_cost_switch, follow_cost_max).
CACHE_SWITCH_MIN = 50_000   # context (tokens) below which the full re-read is negligible
CACHE_TAIL = 4 * 1024 * 1024  # end of out.json read to find the last call
INPUT_PRICE = {"opus": 4.0, "sonnet": 2.0, "haiku": 0.1, "fable": 8.0}  # $/M input tokens (2026-11)


def _setting(key: str, default, cfg: dict | None = None):
    """settings.get(key, cfg); when the loaded settings module does not know the key (a new settings.py that fails
    to load, a caller holding an old module): the registry value if `cfg` has one, else `default`."""
    try:
        return settings.get(key, cfg)
    except KeyError:
        return cfg[key] if cfg and key in cfg else default


def cache_ttl() -> int:
    """Lifetime (s) of the workers' prompt cache: setting prompt_cache_ttl (default 3600, Claude Code's 1 h cache)."""
    return int(_setting("prompt_cache_ttl", 3600) or 3600)


def model_family(model: str | None) -> str:
    """"opus", "claude-opus-5-6", "claude-opus-5-5[1m]" → opus; empty if unknown."""
    m = (model or "").lower()
    return next((f for f in INPUT_PRICE if f in m), "")


def model_version(model: str | None) -> tuple[int, int] | None:
    """"claude-opus-5-6" → (5, 6), "claude-haiku-4-5-20251001" → (4, 5); None for an alias or an unknown form."""
    m = MODEL_VERSION.match((model or "").lower())
    return (int(m[1]), int(m[2] or 0)) if m else None


def context_window(model: str | None) -> int | None:
    """Context window known from the model name alone (running task, no `modelUsage` yet): 1M with the "[1m]" suffix
    and for every 5.x model, suffix or not (contextWindow measured on opus, sonnet, haiku and fable, 2026-12-21)."""
    v = model_version(model)
    return 1_000_000 if "[1m]" in (model or "").lower() or (v and v[0] == 5) else None


def last_context(d: Path) -> int:
    """Context size at the last call of the main session (excluding sub-agents): input + cache read +
    cache written of the last `assistant` event of out.json; 0 if not found."""
    try:
        with (d / "out.json").open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - CACHE_TAIL))
            tail = f.read().decode("utf-8", errors="replace")
    except OSError:
        return 0
    for line in reversed(tail.splitlines()):
        if '"assistant"' not in line:
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("type") != "assistant" or e.get("parent_tool_use_id"):
            continue
        u = (e.get("message") or {}).get("usage") or {}
        return sum(int(u.get(k) or 0) for k in
                   ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    return 0


# ---------- context, tokens and API-equivalent cost of a task (desk gauges, docs/tasks.md#consumption) ----------
# Price of a token relative to an input token, the same for every model (Claude Code's list, checked 2026-12 against
# modelUsage.costUSD): output 5x, cache read 0.05x, cache write 1.25x (5 min) / 2x (1 h).
TOKEN_WEIGHT = {"in": 1.0, "out": 5.0, "read": 0.05, "w5m": 1.25, "w1h": 2.0}
USAGE_KINDS = ("in", "out", "read", "write")
# Incremental reading of out.json for the live figures: path -> (inode, offset, fingerprint, state). Only the part
# appended since the previous call is read (a running task's out.json grows to tens of MB).
_USAGE_CACHE: dict = {}
USAGE_CACHE_MAX = 256


def _tok(u: dict, camel: bool = False) -> dict:
    """{in, out, read, write, w1h} of an API `usage` (snake_case) or of a `modelUsage` entry (camelCase).
    Cache writes without the 5 min / 1 h detail count as 1 h (the workers' Claude Code writes a 1 h cache)."""
    def g(k):
        v = u.get(k)
        return int(v) if isinstance(v, (int, float)) else 0
    if camel:
        t = {"in": g("inputTokens"), "out": g("outputTokens"), "read": g("cacheReadInputTokens"),
             "write": g("cacheCreationInputTokens")}
        has = "cacheCreationEphemeral1hInputTokens" in u or "cacheCreationEphemeral5mInputTokens" in u
        h = g("cacheCreationEphemeral1hInputTokens")
    else:
        t = {"in": g("input_tokens"), "out": g("output_tokens"), "read": g("cache_read_input_tokens"),
             "write": g("cache_creation_input_tokens")}
        cc = u.get("cache_creation") if isinstance(u.get("cache_creation"), dict) else {}
        v = cc.get("ephemeral_1h_input_tokens")
        has, h = bool(cc), (int(v) if isinstance(v, (int, float)) else 0)
    t["w1h"] = h if has else t["write"]
    return t


def _tok_sum(items) -> dict:
    s = {k: 0 for k in (*USAGE_KINDS, "w1h")}
    for t in items:
        for k in s:
            s[k] += t.get(k, 0)
    return s


def _tok_minus(a: dict, b: dict) -> dict:
    return {k: max(0, a.get(k, 0) - b.get(k, 0)) for k in (*USAGE_KINDS, "w1h")}


def _tok_weight(t: dict) -> float:
    """Cost of t in input-token equivalents."""
    w = TOKEN_WEIGHT
    return (t["in"] * w["in"] + t["out"] * w["out"] + t["read"] * w["read"] + t["w1h"] * w["w1h"]
            + max(0, t["write"] - t["w1h"]) * w["w5m"])


def _usage_line(st: dict, raw: bytes) -> None:
    if b'"usage"' not in raw and b'"subtype"' not in raw:  # cheap filter: the key order of a line is not fixed
        return
    try:
        e = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return
    if not isinstance(e, dict):
        return
    if e.get("type") == "assistant" and not e.get("parent_tool_use_id"):
        m = e.get("message") if isinstance(e.get("message"), dict) else {}
        u = m.get("usage")
        if isinstance(u, dict):
            t = _tok(u)
            mid = m.get("id") or f"_{len(st['msgs'])}"
            prev = st["msgs"].get(mid)  # one event per content block, same id: keep the largest output
            if prev is None or t["out"] >= prev["out"]:
                st["msgs"][mid] = t
            st["ctx"] = t["in"] + t["read"] + t["write"]
    elif e.get("type") == "assistant":  # message of a sub-agent: its real model (call > definition > env > lead)
        m = e.get("message") if isinstance(e.get("message"), dict) else {}
        s = st["subs"].get(e.get("parent_tool_use_id"))
        if s is not None and not s["model"]:
            s["model"] = model_family(m.get("model")) or str(m.get("model") or "")
    elif e.get("type") == "system":
        sub = e.get("subtype")
        if sub == "init" and not st["model"]:
            st["model"] = str(e.get("model") or "")
        elif sub == "task_started" and e.get("task_type", "local_agent") == "local_agent":
            st["started"] += 1
            st["sub_at"] = len(st["msgs"])
            if e.get("tool_use_id"):
                st["subs"][e["tool_use_id"]] = {"type": str(e.get("subagent_type") or ""), "model": ""}
        elif sub == "compact_boundary":
            st["compact"] += 1
        elif sub == "task_notification":
            u = e.get("usage") if isinstance(e.get("usage"), dict) else {}
            n = u.get("total_tokens")
            st["sub_total"] += int(n) if isinstance(n, (int, float)) else 0
            st["ended"] += 1


def stream_usage(d: Path) -> dict | None:
    """Figures read from the stream-json flow of out.json (live, also for a task without a `result` line): context
    at the last call of the main session, its tokens (sum of its calls, deduplicated per message id; output is
    undercounted by the stream), sub-agents started / finished and their total tokens (task_notification, without
    detail per kind), model of the init event; `turns` = calls of the main session, `turns_since_sub` = those since
    the last sub-agent started (all of them without any), `compactions` (compact_boundary events), `sub_models` =
    model family -> sub-agents (from their own messages; one still without a message is not counted). None without out.json. Only the part appended since the previous call
    is read (_USAGE_CACHE)."""
    out = d / "out.json"
    key = str(out)
    try:
        f = out.open("rb")
    except OSError:
        _USAGE_CACHE.pop(key, None)
        return None
    with f:
        fs = os.fstat(f.fileno())
        size, ino = fs.st_size, fs.st_ino
        st, pos = None, 0
        c = _USAGE_CACHE.pop(key, None)
        if c and c[0] == ino and c[1] <= size:
            f.seek(max(0, c[1] - 64))
            if f.read(min(64, c[1])) == c[2]:
                pos, st = c[1], c[3]
        if st is None:
            pos, st = 0, {"msgs": {}, "ctx": 0, "model": "", "started": 0, "ended": 0, "sub_total": 0,
                          "subs": {}, "sub_at": 0, "compact": 0}
        f.seek(pos)
        carry = b""
        while pos < size:
            buf = f.read(min(USAGE_CHUNK, size - pos))
            if not buf:
                break
            parts = (carry + buf).split(b"\n")
            carry = parts.pop()
            for raw in parts:
                _usage_line(st, raw)
            pos += len(buf)
        end = pos - len(carry)  # the unterminated final line is read again next time
        f.seek(max(0, end - 64))
        _USAGE_CACHE[key] = (ino, end, f.read(min(64, end)), st)
        while len(_USAGE_CACHE) > USAGE_CACHE_MAX:
            _USAGE_CACHE.pop(next(iter(_USAGE_CACHE)))
    models: dict = {}
    for s in st["subs"].values():
        if s["model"]:
            models[s["model"]] = models.get(s["model"], 0) + 1
    return {"context": st["ctx"], "main": _tok_sum(st["msgs"].values()), "model": st["model"],
            "sub_started": st["started"], "sub_ended": st["ended"], "sub_total": st["sub_total"],
            "turns": len(st["msgs"]), "turns_since_sub": len(st["msgs"]) - st["sub_at"],
            "compactions": st["compact"], "sub_models": models}


def _model_usage(out: dict | None) -> dict:
    mu = (out or {}).get("modelUsage")
    return {k: v for k, v in mu.items() if isinstance(v, dict)} if isinstance(mu, dict) else {}


def _parent_result(d: Path, meta: dict, out: dict) -> tuple[bool, dict | None]:
    """(same session, parent's `result` with modelUsage) for a follow_up: modelUsage and total_cost_usd are
    cumulative over a session (result.usage is not), so a follow-up subtracts its parent's. (False, None) when the
    task does not continue its parent's session."""
    pid = str(meta.get("parent") or "")
    if not re.fullmatch(r"[\w-]{1,64}", pid):
        return False, None
    pd = TASKS / pid
    try:
        pout = read_output(pd)
        psid = (pout or {}).get("session_id") or read_meta(pd).get("session_id")
    except (OSError, ValueError):
        return False, None
    sid = out.get("session_id") or meta.get("session_id")
    if not sid or psid != sid:
        return False, None
    return True, (pout if isinstance(pout, dict) and _model_usage(pout) else None)


def task_usage(d: Path, meta: dict | None = None, out: dict | None = None) -> dict | None:
    """Context, tokens and API-equivalent cost of a task, for the desk gauges (docs/tasks.md#consumption).
    `result` line present: exact. main = result.usage (this run only); sub-agents = modelUsage (whole session,
    sub-agents included) minus the parent's for a follow-up, minus main; cost = total_cost_usd (minus the parent's),
    split between main and sub-agents by the token weights within the main model's costUSD.
    Otherwise (running, cut, no `result`; or a follow-up whose parent has no `result`): approx=True, stream figures,
    sub-agents as a total only (sub_total), cost of the main session only (cost_main, price table INPUT_PRICE).
    None if nothing is known."""
    if meta is None:
        meta = read_meta(d)
    if out is None:
        out = read_output(d)
    s = stream_usage(d)
    r = out if isinstance(out, dict) and isinstance(out.get("usage"), dict) else None
    if s is None and r is None:
        return None
    s = s or {"context": 0, "main": _tok_sum([]), "model": "", "sub_started": 0, "sub_ended": 0, "sub_total": 0}
    model = (s["model"] or meta.get("model") or "").removesuffix("[1m]")
    marks = {name: int(_setting(k, dflt) or 0) for name, k, dflt in
             (("switch", "follow_cost_switch", 50_000), ("guard", "follow_cost_guard", 150_000),
              ("max", "follow_cost_max", 250_000))}  # 0 = rule off
    res = {"model": model, "context": s["context"], "context_max": context_window(s["model"] or meta.get("model")),
           "marks": marks, "subagents": max(s["sub_started"], s["sub_ended"]),
           "approx": True, "main": None, "sub": None, "sub_total": s["sub_total"],
           "cost": None, "cost_main": None, "cost_sub": None}
    same, parent = _parent_result(d, meta, r) if r else (False, None)
    if r and r["usage"].get("iterations") and not res["context"]:
        it = r["usage"]["iterations"]
        if isinstance(it, list) and isinstance(it[-1], dict):
            t = _tok(it[-1])
            res["context"] = t["in"] + t["read"] + t["write"]
    mus = _model_usage(r)
    # Exact window of this session's model, even when the parent's figures are missing
    cw = next((v.get("contextWindow") for k, v in mus.items() if k.removesuffix("[1m]") == model), None)
    if isinstance(cw, (int, float)) and cw > 0:
        res["context_max"] = int(cw)
    if r and not (same and parent is None):
        main = _tok(r["usage"])
        pmus = _model_usage(parent)
        own = {k: _tok_minus(_tok(v, camel=True), _tok(pmus.get(k, {}), camel=True)) for k, v in mus.items()}
        cost, pcost = r.get("total_cost_usd"), (parent or {}).get("total_cost_usd")
        if isinstance(cost, (int, float)):
            cost = max(0.0, cost - (pcost if isinstance(pcost, (int, float)) else 0))
        else:
            cost = None
        mkey = next((k for k in own if k.removesuffix("[1m]") == model), None) or \
            max(own, key=lambda k: _tok_weight(own[k]), default=None)
        sub = _tok_minus(_tok_sum(own.values()), main) if own else None
        cost_main = None
        if mkey:
            raw, praw = mus[mkey].get("costUSD"), pmus.get(mkey, {}).get("costUSD")
            if isinstance(raw, (int, float)) and cost is not None:
                mcost = max(0.0, raw - (praw if isinstance(praw, (int, float)) else 0))
                w = _tok_weight(own[mkey])
                cost_main = min(cost, mcost * min(1.0, _tok_weight(main) / w) if w else mcost)
            cw = mus[mkey].get("contextWindow")
            if not model and isinstance(cw, (int, float)) and cw > 0:
                res["context_max"] = int(cw)
            res["model"] = res["model"] or mkey.removesuffix("[1m]")
        res.update(approx=False, main={k: main[k] for k in USAGE_KINDS},
                   sub={k: sub[k] for k in USAGE_KINDS} if sub else None, cost=cost, cost_main=cost_main,
                   cost_sub=max(0.0, cost - cost_main) if cost is not None and cost_main is not None else None)
        return res
    main = _tok(r["usage"]) if r else s["main"]  # result.usage is this run's own, even without the parent's figures
    price = INPUT_PRICE.get(model_family(model) or "opus", INPUT_PRICE["opus"])
    res.update(main={k: main[k] for k in USAGE_KINDS}, cost_main=_tok_weight(main) * price / 1e6)
    return res


HEAVY_CONTEXT = 150_000  # context (tokens) from which a follow-up warns: each of its turns re-reads it


def session_age(d: Path, now: float | None = None) -> float | None:
    """Seconds since the last call of the task's session (mtime of exit / out.json); None if neither exists."""
    try:
        end = max(p.stat().st_mtime for p in (d / "exit", d / "out.json") if p.exists())
    except ValueError:
        return None
    return (time.time() if now is None else now) - end


def model_switch(d: Path, prev: dict, model: str | None) -> tuple[str, str, str] | None:
    """(previous model, new model, new family) when `model` runs on another exact model than the previous task's (the
    cache is per exact model: claude-opus-5-5 → claude-opus-5-6 loses it); None when unchanged, not given (claude then
    keeps the session's exact model) or unknown. An alias of the same family is a switch only when MODEL_CURRENT is
    newer than the last run: a table late on Claude Code never refuses anything."""
    new = model_family(model)
    old = (run_model(d) or prev.get("model") or "").removesuffix("[1m]")
    if not model or not new or not model_family(old):
        return None
    if new != model_family(old):
        return old, model, new
    asked = model.lower().removesuffix("[1m]")
    if asked in MODEL_ALIASES:
        if old.lower() in MODEL_ALIASES or (model_version(old) or (0, 0)) >= model_version(MODEL_CURRENT[asked]):
            return None
        return old, MODEL_CURRENT[asked], new
    return None if asked == old.lower() else (old, model, new)


def cold_cost(ctx: int, family: str) -> float:
    """$ of rewriting `ctx` tokens into the 1 h cache (2x the input price)."""
    return ctx * 2 * INPUT_PRICE[family or "opus"] / 1e6


def hot_cost(ctx: int, family: str) -> float:
    """$ of re-reading `ctx` tokens from the cache (0.05x the input price)."""
    return ctx * 0.05 * INPUT_PRICE[family or "opus"] / 1e6


def heavy_context_warning(d: Path, prev: dict, model: str | None, now: float | None = None) -> str:
    """Warning (empty text otherwise) when a continuation resumes a session whose last context is ≥ HEAVY_CONTEXT:
    each turn re-reads it (from the cache, or rewritten cold after the cache lifetime); a short retouch costs less as
    a new task with a summary."""
    ctx = last_context(d)
    if ctx < HEAVY_CONTEXT:
        return ""
    fam = model_family(model or run_model(d) or prev.get("model") or "") or "opus"
    age = session_age(d, now)
    turn = hot_cost(ctx, fam)
    first = turn if age is not None and age < cache_ttl() else cold_cost(ctx, fam)
    return "\n" + i18n.t("core.contexte_lourd_suite", ctx // 1000, _usd(first), _usd(turn),
                          _usd(first + 19 * turn))


def _usd(x: float) -> str:
    return f"{x:.2f}".replace(".", ",") + " $"


def cache_switch_warning(d: Path, prev: dict, model: str | None, now: float | None = None) -> str:
    """Warning (empty text otherwise) when a continuation asks for a different model than the previous
    task, finished within the cache lifetime, on a context ≥ CACHE_SWITCH_MIN: estimated cost."""
    sw = model_switch(d, prev, model)
    age = session_age(d, now)
    if not sw or age is None:
        return ""
    ctx = last_context(d)
    if age >= cache_ttl() or ctx < CACHE_SWITCH_MIN:
        return ""
    old_name, target, new = sw
    return (("\n" + i18n.t("core.cache_changement_de_modele_sur_un", old_name, target, ctx // 1000, int(age // 60),
                           _usd(cold_cost(ctx, new)), _usd(hot_cost(ctx, model_family(old_name))))))


def cost_guard(d: Path, prev: dict, model: str | None, now: float | None = None) -> str:
    """Refusal text (empty otherwise) for a follow_up asked by the Producer. Three rules, same estimate as the
    warnings above; not applied to dispatch's own relaunches (slip_flush, quota queue) nor to the desk:
    1. context > follow_cost_max (default 250k), even with a warm cache: every turn re-reads it;
    2. context ≥ follow_cost_guard (default 150k) that would lose the prompt cache (last call older than the cache
       lifetime, or another model);
    3. another model within the cache lifetime on a context ≥ follow_cost_switch (default 50k): the per-model
       cache of the previous one is lost. Each setting: 0 = rule off."""
    limit = int(_setting("follow_cost_guard", 150_000) or 0)
    sw_limit = int(_setting("follow_cost_switch", 50_000) or 0)
    max_ctx = int(_setting("follow_cost_max", 250_000) or 0)
    ctx = last_context(d)
    age, sw = session_age(d, now), model_switch(d, prev, model)
    lost = age is None or age >= cache_ttl()
    fam = sw[2] if sw else (model_family(model or run_model(d) or prev.get("model") or "") or "opus")
    if max_ctx > 0 and ctx > max_ctx:
        return i18n.t("core.garde_cout_refus_max", ctx // 1000, max_ctx // 1000,
                      _usd(cold_cost(ctx, fam) if lost or sw else hot_cost(ctx, fam)), _usd(hot_cost(ctx, fam)))
    reasons = []
    if lost:
        reasons.append(i18n.t("core.garde_cout_cache_expire", "?" if age is None else int(age // 60),
                              cache_ttl() // 60))
    if sw:
        reasons.append(i18n.t("core.garde_cout_changement_modele", sw[0], sw[1]))
    threshold, key = limit, "follow_cost_guard"
    if limit <= 0 or ctx < limit or not reasons:
        # Rule 3: model change with a warm cache, on a smaller context
        if not (sw and not lost and sw_limit > 0 and ctx >= sw_limit):
            return ""
        threshold, key = sw_limit, "follow_cost_switch"
    return i18n.t("core.garde_cout_refus", ctx // 1000, f" {i18n.t('srv.et')} ".join(reasons),
                  _usd(cold_cost(ctx, fam)), _usd(hot_cost(ctx, fam)), threshold // 1000, key)
