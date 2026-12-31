"""Part of core.py (loaded by `_part`, docs/architecture.md#parts-of-corepy); it never imports core.
Accounts, quota queue, choice of the machine (twins, Unity project in use, obsolete project) and survival mode."""
import importlib.util
import json
import re
import time
import unicodedata
import uuid
from pathlib import Path

import i18n
import prompts
import settings
from lost_workers import release
from machine_state import memory_check, reach_check, same_repo
from meeting_tools import MEETINGS, _last_turn_state, meeting_stop, read_meeting
from runner import stop_remote, stop_worker
from slips import SLIP_LATE, _mark_sent, slip_text, slips_of
from stream_out import read_output
from task_state import NotQueued, SessionBusy, _in_queue, _LaunchLock, session_last, session_task, state_of
from task_store import TASKS, load_config, read_meta, save_config, task_dir, write_meta

# set by core.py, where they stay: account of the Producer, checks of a launch, marks of the decision cards
producer_account = check_model = check_effort = card_lineage = _inherit_effort = None


def _P(*a, **kw) -> str:
    return prompts.render(*a, **kw)


def _open_loops():
    """dispatch/open_loops.py re-read on each call (like core.py: no Reconnect for a new version)."""
    spec = importlib.util.spec_from_file_location("open_loops_fresh", Path(__file__).resolve().parent / "open_loops.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def account_of(cfg: dict, machine: str) -> str | None:
    m = cfg["machines"].get(machine) or {}
    return m.get("account") or (producer_account(cfg) if m.get("transport") == "local" else None)


def freeze_check(cfg: dict, project: str) -> str:
    """Refuses (ValueError) if the Claude account of the project's machine is frozen in the registry
    (`freeze` item, docs/quota.md). Unreadable registry: returns a warning, launches."""
    machine = cfg["projects"][project]["machine"]
    account = account_of(cfg, machine)
    ol = _open_loops()
    items = ol.load_items()
    if items is None:
        return (i18n.t("core.registre_illisible_gels_de_compte_non", ol.PATH) + "\n")
    hits = [f for f in ol.freezes(items) if f["active"] and ol.account_matches(f["account"], account)]
    if not hits:
        return ""
    f = hits[0]
    it = next((i for i in items if i.get("id") == f["id"]), {})
    text = str(it.get("question") or "").strip()
    text = text if len(text) <= 240 else text[:240].rstrip() + "…"
    msg = (i18n.t("core.refuse_compte_gele_element_du_registre", account, f['id'], f['until'], machine, project))
    if text:
        msg += (" " + i18n.t("core.gel", text)) + ("" if text[-1] in ".!?…" else ".")
    others = []
    for name in same_repo(cfg, project):
        acc = account_of(cfg, cfg["projects"][name]["machine"])
        if not any(g["active"] and ol.account_matches(g["account"], acc) for g in ol.freezes(items)):
            others.append(i18n.t("core.compte", name, acc or '?'))
    if others:
        msg += (" " + i18n.t("core.meme_depot_sur_un_compte_non") + " ") + ", ".join(others) + "."
    win = f["until"].split()[1] if f["until"].startswith("reset ") else ""
    later = f"\"when\": \"reset '{account}' {win}\"" if win else i18n.t("core.un_when_adapte")
    msg += ((" " + i18n.t("core.ne_contourne_pas_le_gel_seul", f['id'], later)))
    raise ValueError(msg)


def _quota_guard():
    """dispatch/quota_guard.py re-read on each call (like open_loops.py)."""
    spec = importlib.util.spec_from_file_location("quota_guard_fresh", Path(__file__).resolve().parent / "quota_guard.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _quota_budget():
    """dispatch/quota_budget.py re-read on each call (like quota_guard.py)."""
    spec = importlib.util.spec_from_file_location("quota_budget_fresh", Path(__file__).resolve().parent / "quota_budget.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def running_specs(cfg: dict) -> dict:
    """{account: [(model, effort, project)]} of running tasks (committed load of the quota budget)."""
    res = {}
    for acc, ids in running_by_account(cfg).items():
        for tid in ids:
            try:
                meta = read_meta(TASKS / tid)
            except (OSError, ValueError):
                continue
            p = meta.get("project")
            res.setdefault(acc, []).append((meta.get("model") or cfg["projects"].get(p, {}).get("model"),
                                            meta.get("effort"), p))
    return res


def budget(account: str = "", model: str = "", effort: str = "", project: str = "") -> str:
    """Quota budget of each account (docs/quota-budget.md): points of its 5 h window it can still spend before the
    5 h reset and before the weekly reset, limiting factor (5 h or weekly), velocity and projection, weekly/5 h ratio.
    account = one account (fragment); project = its account; model / effort (/ project): estimated cost of such a
    task and whether it fits now. No token, no network."""
    cfg = load_config()
    producer = producer_account(cfg)
    qb = _quota_budget()
    if project and project not in cfg["projects"]:
        raise ValueError(i18n.t("core.projet_inconnu", project))
    buds = qb.budgets(cfg, producer, running=running_specs(cfg))
    if project:
        account = account_of(cfg, cfg["projects"][project]["machine"]) or account
    names = [a for a in buds if not account or account.lower() in a.lower()]
    if not names:
        return i18n.t("budget.aucun_compte")
    learnt = qb.learn(cfg, producer)
    model = check_model(model) or (cfg["projects"].get(project, {}).get("model") if project else None)
    effort = check_effort(effort)
    out = []
    for a in names:
        est = sonnet = None
        if model or effort or project:
            est = qb.estimate(learnt, a, cfg, model, effort, project)
            sonnet = qb.estimate(learnt, a, cfg, "sonnet", effort, project)
        out.append(qb.text(buds[a], est, sonnet))
    return "\n\n".join(out) + "\n" + i18n.t("budget.mode", qb.setting("quota_mode", cfg, "levels"))


def running_by_account(cfg: dict) -> dict:
    """{account: [task_id…]} of running tasks (all machines of the account); the queue is not in it."""
    res = {}
    for d in TASKS.iterdir():
        if (d / "exit").exists() or not (d / "meta.json").exists():
            continue
        try:
            meta = read_meta(d)
            if state_of(d) != "running":
                continue
        except (OSError, ValueError):
            continue
        acc = account_of(cfg, meta.get("machine") or "")
        if acc:
            res.setdefault(acc, []).append(d.name)
    return res


# ---------- quota rule: launch, reroute to a twin, or queue (docs/quota.md) ----------

# "Twin" projects: same work possible on either one (dispatch reroutes by itself to a
# twin whose account has headroom). config.json "twins" (list of groups) replaces this default; `twins` tool.
DEFAULT_TWINS: list = []  # neutral default; the instance sets its groups (setting `twins`)
QUEUE_RETRY = 180  # s: start requested but task still in the queue → requested again
REROUTE_RULE = _P("reroute_rule") + "\n\n"


def obsolete_of(proj: dict) -> str | None:
    """Why a project is obsolete, else None (docs/tasks.md#obsolete-projects): field `obsolete` (text = reason or
    successor; true = no reason), or notes starting with "OBSOLÈTE" / "OBSOLETE" (any case, accents ignored)."""
    mark = proj.get("obsolete")
    if mark:
        return mark.strip() if isinstance(mark, str) else ""
    notes = str(proj.get("notes") or "").strip()
    head = unicodedata.normalize("NFKD", notes[:12]).encode("ascii", "ignore").decode().lower()
    return notes if head.startswith("obsolete") else None


def obsolete_successor(cfg: dict, project: str, why: str | None) -> str | None:
    """Project that replaces an obsolete one, when its reason names it: a registered, non-obsolete project other than
    `project` whose name appears as a whole word (letters, digits, "-", "_") in `why`; the longest name wins."""
    text = (why or "").lower()
    names = sorted((n for n, p in cfg["projects"].items() if n != project and obsolete_of(p) is None),
                   key=len, reverse=True)
    for n in names:
        if re.search(r"(?<![\w-])" + re.escape(n.lower()) + r"(?![\w-])", text):
            return n
    return None


def obsolete_check(cfg: dict, project: str, desk: bool = False) -> None:
    """Refuses (ValueError) a task or a meeting on a project marked obsolete: nothing is launched. desk = text for the
    Director (desk route) rather than for the Producer; both name the replacement project when the reason names it."""
    why = obsolete_of(cfg["projects"].get(project) or {})
    if why is None:
        return
    succ = obsolete_successor(cfg, project, why)
    if desk:
        text = i18n.t("core.projet_obsolete_bureau", project, why or "—")
    else:
        text = i18n.t("core.projet_obsolete_refus", project, why or "—")
    raise ValueError(text + (" " + i18n.t("core.projet_obsolete_remplacant", succ) if succ else ""))


def twins_of(cfg: dict, project: str) -> list[str]:
    """Twins of a project (setting `twins`), registered and not obsolete."""
    groups = settings.get("twins", cfg)
    for g in groups if isinstance(groups, list) else []:
        if isinstance(g, list) and project in g:
            return [p for p in g if p != project and p in cfg["projects"]
                    and obsolete_of(cfg["projects"][p]) is None]
    return []


def twins(groups: list[list[str]] | None = None) -> str:
    """Twin projects (interchangeable: dispatch reroutes a task there when the project's account lacks quota).
    Without argument: current list. groups = new complete list of groups, e.g. [["research-gpu",
    "research-home"], ["alpha-office", "alpha-gpu"]]; [] = none. Only on the Director's decision."""
    cfg = load_config()
    if groups is None:
        cur = settings.get("twins", cfg)
        return (i18n.t("core.jumeaux") + " ") + ("; ".join(" = ".join(g) for g in cur) or i18n.t("core.aucun")) + \
            ("" if "twins" in cfg else (" " + i18n.t("core.defaut")))
    if not isinstance(groups, list) or not all(isinstance(g, list) and len(g) >= 2 for g in groups):
        raise ValueError(i18n.t("core.groups_liste_de_groupes_d_au"))
    seen = set()
    for g in groups:
        for p in g:
            if p not in cfg["projects"]:
                raise ValueError(i18n.t("core.projet_inconnu", p))
            if p in seen:
                raise ValueError(i18n.t("core.est_dans_deux_groupes", p))
            seen.add(p)
    cfg["twins"] = groups
    save_config(cfg)
    return twins()


def new_task_id() -> str:
    for _ in range(20):  # 4 characters at random: an id of the same second may be taken
        tid = time.strftime("%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        if not (TASKS / tid).exists():
            break
    return tid


def queued_tasks() -> list[dict]:
    """Queue of quota-waiting tasks, from oldest to newest: {id, at, project, kind, meta}."""
    res = []
    for d in TASKS.iterdir():
        if (d / "exit").exists() or not (d / "queue.json").exists():
            continue
        try:
            meta = read_meta(d)
        except (OSError, ValueError):
            continue
        q = meta.get("queued")
        if isinstance(q, dict) and not meta.get("cancelled"):
            res.append({"id": d.name, "at": q.get("at") or 0, "project": meta.get("project"), "kind": q.get("kind"),
                        "meta": meta})
    return sorted(res, key=lambda x: (x["at"], x["id"]))


# One task at a time per Unity project (registry "unity": true; friction 2026-12-18: a second task waited for the end
# of the Play mode started by the first and asked the Director for it). Same editor = same machine and same folder,
# whatever the registry name. Git projects are not concerned (parallel work through worktrees).
def _unity_key(p: dict) -> tuple | None:
    if not p or not p.get("unity"):
        return None
    return (p.get("machine"), str(p.get("path") or "").replace("/", "\\").rstrip("\\").lower())


def unity_blocker(cfg: dict, project: str, queued_id: str | None = None, queue: list | None = None) -> str | None:
    """Task that holds the Unity project of `project`: one running on the same folder, else one queued before
    `queued_id` (a new task: any queued one). None when the project is not a Unity project or is free."""
    key = _unity_key(cfg["projects"].get(project))
    if key is None:
        return None
    same = {name for name, p in cfg["projects"].items() if p.get("machine") == key[0]
            and str(p.get("path") or "").replace("/", "\\").rstrip("\\").lower() == key[1]}
    for d in sorted(TASKS.iterdir()):
        if d.name == queued_id or (d / "exit").exists() or not (d / "meta.json").exists():
            continue
        try:
            meta = read_meta(d)
            if meta.get("project") in same and state_of(d) == "running":
                return d.name
        except (OSError, ValueError):
            continue
    queue = queued_tasks() if queue is None else queue
    me = next((q for q in queue if q["id"] == queued_id), None)
    for q in queue:
        if q["id"] != queued_id and q["project"] in same and (me is None or (q["at"], q["id"]) < (me["at"], me["id"])):
            return q["id"]
    return None


def _can_launch(level: str, n_running: int, kind: str, cap: int) -> bool:
    if level == "vert":
        return True
    if level == "prudence":
        return n_running < cap
    if level == "tendu":
        return kind == "follow" and n_running < cap
    return False


class _QuotaFacts:
    """What the quota rule decides on, read once by _quota_facts; the methods only compute: no file, clock nor network.
    cfg, project, account, producer; model, effort (of the task); qg, qb, ol (rule, budget, registry modules); states,
    running, overrides, freezes, survival; mode, learnt, budgets (docs/quota-budget.md); queue, me (its entry of the task being
    examined); ahead = {account: number of tasks to let pass first}."""

    def __init__(self, **read):
        self.__dict__.update(read)

    def known(self, acc: str) -> bool:
        return bool((self.states.get(acc) or {}).get("known"))

    def estimate(self, acc: str, project: str, model: str | None = None) -> dict:
        model = model or self.model or self.cfg["projects"].get(project, {}).get("model")
        return self.qb.estimate(self.learnt, acc, self.cfg, model, self.effort, project)

    def fits(self, acc: str, est: dict, **kw) -> bool:
        return bool(self.qb.fits(self.budgets[acc], est["points"], est.get("minutes"), **kw))

    def by_budget(self, acc: str) -> bool:
        return self.mode == "budget" and bool(self.budgets.get(acc, {}).get("known"))

    def override(self, acc: str) -> dict | None:
        return next((o for o in self.overrides if self.ol.account_matches(o["account"], acc)), None)

    def frozen(self, acc: str) -> bool:
        return any(self.ol.account_matches(z["account"], acc) for z in self.freezes)

    def adaptive(self, acc: str) -> bool:
        """Levels mode with quota_reserve_mode=adaptive on the Producer's account (docs/quota-budget.md#adaptive-reserve):
        its 5 h ceiling / near-ceiling level is replaced by the test of the adaptive reserve."""
        b = self.budgets.get(acc) or {}
        return bool(not self.by_budget(acc) and b.get("known") and b.get("reserve_mode") == "adaptive" and self.known(acc)
                    and self.states[acc]["windows"]["5h"].get("rule") in ("cap", "near"))

    def level(self, acc: str, project: str) -> str:
        st = self.states[acc]
        if not self.adaptive(acc):
            return st["level"]
        w5 = st["windows"]["5h"]
        l5 = (self.qg.ahead_level(w5, self.qg.policy(acc, self.cfg, self.producer)["5h"])
              if self.fits(acc, self.estimate(acc, project), weekly=False) else w5["level"])
        return max(l5, st["windows"]["7d"]["level"], key=self.qg.LEVELS.index)

    def blocked(self, acc: str) -> bool:
        return acc == self.producer and self.survival["blocked"]

    def accepts(self, acc: str, project: str, kind: str) -> bool:
        """May a task (run | follow) of the project start now on this account?"""
        if self.blocked(acc):  # hard limit (≥ 90%): nothing, even with an override
            return False
        if self.override(acc) or not self.known(acc):
            return True
        if self.ahead[acc]:
            return False
        if self.by_budget(acc):
            return self.fits(acc, self.estimate(acc, project))
        return _can_launch(self.level(acc, project), len(self.running.get(acc, [])), kind, self.qg.CAP_PRUDENCE)


def _quota_facts(cfg: dict, project: str, account: str, queued_id: str | None, model: str | None,
                 effort: str | None) -> _QuotaFacts:
    """Reads everything the rule needs for the project's account (the twins: _quota_twin)."""
    qg, ol = _quota_guard(), _open_loops()
    producer = producer_account(cfg)
    sts = qg.states(cfg, producer)
    running = running_by_account(cfg)
    queue = queued_tasks()
    items = ol.load_items() or []
    ovs, frozen = ([x for x in read(items) if x["active"]] for read in (ol.overrides, ol.freezes))
    surv = qg.survival(cfg, producer)
    try:  # budget (docs/quota-budget.md): its failure leaves the levels in charge; levels mode: only to show it
        qb = _quota_budget()
        mode = qb.setting("quota_mode", cfg, "levels")
        learnt, buds = {}, {}
        if mode == "budget" or (sts.get(account) or {}).get("level", "vert") != "vert":
            learnt = qb.learn(cfg, producer)
            buds = qb.budgets(cfg, producer, running=running_specs(cfg), learnt=learnt)
    except Exception:  # noqa: BLE001
        qb, learnt, buds, mode = None, {}, {}, "levels"
    return _QuotaFacts(cfg=cfg, project=project, account=account, producer=producer, model=model, effort=effort, qg=qg,
                       qb=qb, ol=ol, states=sts, running=running, overrides=ovs, freezes=frozen, survival=surv, mode=mode, learnt=learnt,
                       budgets=buds, queue=queue, me=next((q for q in queue if q["id"] == queued_id), None), ahead={})


def _read_ahead(f: _QuotaFacts, acc: str, queued_id: str | None) -> None:
    """f.ahead[acc]: queued tasks of the account older than the one examined. Those that wait for something else than the
    quota (their Unity project, their session) hold nobody."""
    def unity_waits(q):
        try:
            return bool(unity_blocker(f.cfg, q["project"], q["id"], f.queue))
        except Exception:  # noqa: BLE001
            return False

    f.ahead[acc] = sum(
        1 for q in f.queue
        if q["id"] != queued_id and (f.me is None or (q["at"], q["id"]) < (f.me["at"], f.me["id"]))
        and account_of(f.cfg, f.cfg["projects"].get(q["project"], {}).get("machine", "")) == acc and not unity_waits(q)
        and not (q["kind"] == "follow" and session_task(q["meta"].get("session_id"), q["id"])))


def _quota_reason(f: _QuotaFacts, kind: str) -> str:
    """Decision for the project's account, without any text: "" = starts there; else what holds the task."""
    acc = f.account
    if f.accepts(acc, f.project, kind):
        return ""
    if f.blocked(acc):
        return "survival"
    if f.ahead[acc]:
        return "ahead"
    if f.by_budget(acc):
        return "budget"
    lvl = f.states[acc]["level"]
    if f.adaptive(acc) and f.level(acc, f.project) in ("plafond", "tendu"):
        return f"reserve_{lvl}"
    return lvl


def _quota_twin(f: _QuotaFacts, queued_id: str | None, loads_model: bool) -> tuple[str, str] | None:
    """(twin project, its account) where the task may start: the greenest, then by name. Only a twin whose account accepts
    the task has its machine checked."""
    cands = []
    for twin in twins_of(f.cfg, f.project):
        acc = account_of(f.cfg, f.cfg["projects"][twin]["machine"])
        if not acc or acc == f.account or f.frozen(acc):  # a freeze wins over a pass-through
            continue
        _read_ahead(f, acc, queued_id)
        if not f.accepts(acc, twin, "run"):
            continue
        try:
            reach_check(f.cfg, twin)
            memory_check(f.cfg, twin, loads_model)
        except ValueError:
            continue
        cands.append((f.qg.LEVELS.index(f.states[acc]["level"]) if f.known(acc) else 0, twin, acc))
    return min(cands)[1:] if cands else None


def _launch_note(f: _QuotaFacts, text: str, others: str) -> str:
    """Line under the answer of a task that starts on its own account."""
    acc, qg, qb = f.account, f.qg, f.qb
    ov, b = f.override(acc), f.budgets.get(acc) or {}
    if f.by_budget(acc) and not ov:
        return "\n" + qb.short_text(b)
    if not f.known(acc) or f.states[acc]["level"] == "vert":
        return ""
    lvl = f.states[acc]["level"]
    if ov:
        return "\n" + i18n.t("core.quota_passe_droit_du_director_fin", text, ov["id"], ov["until"])
    if f.adaptive(acc) and f.level(acc, f.project) != lvl:  # let through by the adaptive reserve
        note = "\n" + i18n.t("budget.reserve_passe", text, qb.pts(b["reserve"]), qg.hm(b["resets5"]))
    elif lvl == "prudence":
        note = "\n" + i18n.t("core.quota_prudence_sonnet_par_defaut_opus", text, qg.CAP_PRUDENCE) + others
    else:
        note = "\n" + i18n.t("core.quota_suite_acceptee_les_nouvelles_tache", text)
    return note + ("\n" + qb.short_text(b) if b.get("known") else "")  # levels mode: budget shown only


def _hold_text(f: _QuotaFacts, reason: str, kind: str) -> str:
    """The `why` of a task that does not start on its own account (reason: _quota_reason)."""
    acc, qg, qb = f.account, f.qg, f.qb
    b, n = f.budgets.get(acc) or {}, len(f.running.get(acc, []))
    if reason == "survival":
        s = f.survival
        return i18n.t("core.limite_dure_atteinte_mode_survie_du", qg._pct(s["threshold"] if s["active"] else s["start"]), s["why"])
    if reason == "ahead":
        return i18n.t("core.tache_s_deja_en_file_sur", f.ahead[acc])
    if reason == "budget":
        return i18n.t("budget.file", qb.cost_txt(f.estimate(acc, f.project)).rstrip(" :"), qb.pts(b["available"]),
                      qb.limit_txt(b["limit_now"]))
    if reason.startswith("reserve_"):
        return (i18n.t("core.plafond_atteint") if reason == "reserve_plafond" else i18n.t("core.tendu_pas_de_nouvelle_tache")
                ) + " " + i18n.t("budget.reserve_file", qb.pts(b["reserve"]), qg.hm(b["resets5"]))
    if reason == "plafond":
        return i18n.t("core.plafond_atteint") + (" " + i18n.t("core.reserve_du_producer") if acc == f.producer else "")
    if reason == "tendu":
        return i18n.t("core.tendu_pas_de_nouvelle_tache") if kind == "run" else i18n.t("core.tendu_et_deja_taches_en_cours", n)
    return i18n.t("core.prudence_et_deja_taches_en_cours", n, qg.CAP_PRUDENCE)


def _sonnet_text(f: _QuotaFacts) -> str:
    """Budget too small for the task's model: says so when Sonnet would fit (the model is never changed here)."""
    if f.estimate(f.account, f.project)["family"] == "sonnet":
        return ""
    s = f.estimate(f.account, f.project, "sonnet")
    return i18n.t("budget.file_sonnet", f.qb.pts(s["points"])) if f.fits(f.account, s) else ""


def _others_text(f: _QuotaFacts) -> str:
    """Levels of the other accounts, with a leading space; "" without any."""
    others = [i18n.t("core.compte_niveau", a, o["level"]) + (f" ({f.qg.window_text(o['windows']['5h'])})" if o["known"]
                                                             else i18n.t("core.inconnu_entre_parentheses"))
              for a, o in f.states.items() if a != f.account]
    return " " + i18n.t("core.autres_comptes", i18n.t("quota.separateur").join(others)) if others else ""


def quota_route(cfg: dict, project: str, kind: str = "run", queued_id: str | None = None, model: str | None = None,
                effort: str | None = None, loads_model: bool = False) -> dict:
    """Decision of the quota rule for a task of the project (kind = run | follow):
    {"action": "launch" | "reroute" | "queue", "project": project where to launch, "account", "level", "note", "why",
    "text"[, "sonnet"]}. First come, first served queue per account: a task does not jump ahead of those already
    queued on the same account. queued_id = queue task being examined (only the older ones count).
    model / effort: those of the task (estimated cost, docs/quota-budget.md). Setting quota_mode = "budget": the
    estimated cost must fit in the account's budget (replaces the levels and CAP_PRUDENCE; unknown budget → levels).
    loads_model: a twin without the memory for a model is not offered (docs/memory.md).
    Unknown quota or internal error → launch.
    Steps: reading (_quota_facts, _read_ahead), decision (_quota_reason), twin (_quota_twin), texts."""
    account = account_of(cfg, cfg["projects"][project]["machine"])
    res = {"action": "launch", "project": project, "account": account, "level": "vert", "note": "", "why": "",
           "text": ""}
    try:
        busy = unity_blocker(cfg, project, queued_id)
    except Exception:  # noqa: BLE001  (never wrongly prevent work)
        busy = None
    if busy:  # Unity project held by another task: queued behind it, never rerouted (docs/tasks.md#unity-projects)
        res.update(action="queue", wait="unity", blocker=busy, why=i18n.t("core.unity_projet_occupe", busy))
        return res
    if not account:
        return res
    try:
        f = _quota_facts(cfg, project, account, queued_id, model, effort)
    except Exception as e:  # noqa: BLE001  (the rule must never wrongly prevent work)
        res["note"] = ("\n" + i18n.t("core.quota_non_verifie", type(e).__name__, e))
        return res
    _read_ahead(f, account, queued_id)
    reason = _quota_reason(f, kind)
    st, known, others = f.states.get(account), f.known(account), _others_text(f)
    res.update(level=st["level"] if known else "inconnu", text=f.qg.state_text(st) if st else "")
    if not reason:
        res["note"] = _launch_note(f, res["text"], others)
        return res
    res["why"] = _hold_text(f, reason, kind)
    if reason == "survival" and not known:
        res.update(level="plafond", text=f.survival["why"])
    sonnet = _sonnet_text(f) if reason == "budget" else ""
    if sonnet:
        res["sonnet"] = sonnet
    twin = _quota_twin(f, queued_id, loads_model) if kind == "run" else None
    if twin:
        tst = f.states.get(twin[1])
        res.update(action="reroute", project=twin[0], twin_account=twin[1],
                   note=(f"\n⚠ quota {res['text']}" + (f"\n{f.qg.state_text(tst)}" if tst else "") + "."))
        return res
    res.update(action="queue", note=others + ("\n" + sonnet if sonnet else ""))
    return res


def enqueue(cfg: dict, kind: str, project: str, prompt: str, route: dict, model: str | None = None,
            effort: str | None = None, parent: str | None = None, session_id: str | None = None,
            at: float | None = None, extra: dict | None = None, attachments: list[str] | None = None,
            loads_model: bool = False, task_id: str | None = None) -> str:
    """Task accepted but put in the quota queue: folder and id right away (followed by tasks,
    wait-any, `when task … ended`, cancellable by cancel_task); maestro-events launches it when the account allows.
    task_id = id already announced (_requeue_cut): its folder may be there, half written. meta.json, last, makes the task."""
    model, effort = check_model(model), check_effort(effort)
    d = TASKS / (task_id or new_task_id())
    d.mkdir(exist_ok=bool(task_id))
    task_id = d.name
    (d / "prompt.txt").write_text(prompt, encoding="utf-8")  # title; replaced by the full prompt at start
    (d / "queue.json").write_text(json.dumps({"kind": kind, "project": project, "prompt": prompt, "model": model,
                                              "effort": effort, "parent": parent,
                                              **({"loads_model": True} if loads_model else {}),
                                              **({"attachments": list(attachments)} if attachments else {})},
                                             ensure_ascii=False), encoding="utf-8")
    write_meta(d, {"task_id": task_id, "project": project, "machine": cfg["projects"][project]["machine"],
                   "session_id": session_id, "parent": parent, "started": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "prompt_preview": prompt[:200], "seen": False, "model": model, "effort": effort,
                   "queued": {"at": at or time.time(), "kind": kind, "account": route.get("account"),
                              "level": route.get("level"), "why": route.get("why"),
                              **({"wait": "unity", "blocker": route.get("blocker")} if route.get("wait") == "unity"
                                 else {})}, **(card_lineage(parent, extra or {}) if parent else {}), **(extra or {})})
    return task_id


def queue_text(task_id: str, route: dict) -> str:
    pos = next((i + 1 for i, q in enumerate(queued_tasks()) if q["id"] == task_id), "?")
    acc = route.get("account")
    if route.get("wait") == "unity":
        return i18n.t("core.tache_acceptee_en_attente_unity", task_id, route["blocker"], task_id)
    return (i18n.t("core.tache_acceptee_en_attente_de_quota", task_id, acc, route['why'], pos, task_id, route['text'], route['note']))


def start_queued(task_id: str, launch, resume) -> str:
    """Launches a task of the queue (called by maestro-events, in its own systemd unit). Launch failure
    (machine unreachable, folder missing…) → task failed (exit 1, err.log), the Producer is woken."""
    d = task_dir(task_id)
    meta = read_meta(d)
    q = meta.get("queued")
    if not _in_queue(d, meta):
        return i18n.t("core.tache_plus_en_file", task_id)
    spec = json.loads((d / "queue.json").read_text(encoding="utf-8"))
    extra = {"from_queue": {**q, "started_at": time.time(), "waited_s": round(time.time() - q.get("at", time.time()))},
             **{k: meta[k] for k in ("survival_resume", "slip_followup", "card_return") if k in meta}}
    target = spec.get("target") or spec["project"]
    try:
        if spec["kind"] == "follow":
            # after another follow-up of the session, resume that one: its leftover processes, its cost
            m = resume(session_last(meta.get("session_id")) or spec["parent"], spec["prompt"], extra=extra, model=spec.get("model"),
                       effort=spec.get("effort"), new_id=task_id, attachments=spec.get("attachments"),
                       loads_model=bool(spec.get("loads_model")))
        else:
            prompt = spec["prompt"]
            if target != spec["project"]:
                cfg = load_config()
                extra["rerouted_from"] = spec["project"]
                prompt = _reroute_prompt(cfg, spec["project"], target) + prompt
            m = launch(target, prompt, model=spec.get("model"), effort=spec.get("effort"), extra=extra,
                       task_id=task_id, attachments=spec.get("attachments"),
                       loads_model=bool(spec.get("loads_model")))
    except NotQueued as e:
        return str(e)
    except SessionBusy as e:  # resumed by someone else meanwhile: stays in the queue, dequeue waits for its end
        with _LaunchLock():
            meta = read_meta(d)
            if _in_queue(d, meta):
                meta["queued"].pop("starting", None)
                write_meta(d, meta)
        return str(e)
    except Exception as e:  # noqa: BLE001
        with _LaunchLock():
            meta = read_meta(d)
            if not _in_queue(d, meta):  # cancelled or started meanwhile: its state is not ours to change
                return i18n.t("core.tache_plus_en_file", task_id)
            meta["queued"]["error"] = str(e)[:1000]
            write_meta(d, meta)
            (d / "err.log").write_text((i18n.t("core.depart_de_la_file_d_attente", e) + "\n"), encoding="utf-8")
            (d / "exit").write_text("1")
        return i18n.t("core.tache_depart_impossible", task_id, e)
    return i18n.t("core.tache_partie_sur", task_id, m['machine'], target)


def _update_queued(d: Path, spec: dict | None = None, **fields) -> bool:
    """Changes the `queued` block (value None = field removed) and, if given, queue.json. False: no longer queued."""
    with _LaunchLock():
        meta = read_meta(d)
        if not _in_queue(d, meta):
            return False
        q = {k: v for k, v in {**meta["queued"], **fields}.items() if v is not None}
        if q != meta["queued"]:
            meta["queued"] = q
            write_meta(d, meta)
        if spec is not None:
            (d / "queue.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    return True


def dequeue(start, now: float | None = None, stop=None) -> list[str]:
    """One pass of the queue (maestro-events, every 15 s): per account, in order of arrival, launches the
    first task if the level allows it (or on a twin); at most one per account and per pass. Frozen account
    (registry): waits. start(task_id) really launches (its default is in core.dequeue). stop(): true = nothing more is
    launched (the service is stopping)."""
    now = time.time() if now is None else now
    queue = queued_tasks()
    if not queue:
        return []
    cfg = load_config()
    ol = _open_loops()
    items = ol.load_items() or []
    frozen = [f for f in ol.freezes(items) if f["active"]]
    blocked, started = set(), []
    for q in queue:
        if stop and stop():
            break
        p = cfg["projects"].get(q["project"])
        acc = account_of(cfg, p["machine"]) if p else None
        if acc in blocked:
            continue
        if p and unity_blocker(cfg, q["project"], q["id"], queue):
            continue  # waits for its Unity project, without holding the other tasks of the account
        busy = session_task(q["meta"].get("session_id"), q["id"]) if q["kind"] == "follow" else None
        if busy:  # same rule: one worker at a time on a session
            _update_queued(TASKS / q["id"], wait="session", blocker=busy, why=i18n.t("core.session_occupee", busy))
            continue
        blocked.add(acc)
        if not p:
            continue
        if now - (q["meta"]["queued"].get("starting") or 0) < QUEUE_RETRY:
            continue
        if any(ol.account_matches(f["account"], acc) for f in frozen):
            continue
        d = TASKS / q["id"]
        try:
            spec = json.loads((d / "queue.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # unreadable request: left in the queue, never overwritten
        r = quota_route(cfg, q["project"], q["kind"] or "run", queued_id=q["id"], model=spec.get("model"),
                        effort=spec.get("effort"), loads_model=bool(spec.get("loads_model")))
        if r["action"] == "queue":
            if q["meta"]["queued"].get("wait"):  # its Unity project or session is free, the quota now holds it
                _update_queued(d, wait=None, blocker=None, why=r.get("why"))
            continue
        if not _update_queued(d, {**spec, "target": r["project"]}, starting=now):
            continue  # cancelled during this pass
        start(q["id"])
        started.append(q["id"])
    return started


# ---------- hard limit: Producer survival mode (docs/quota.md#alerts-and-hard-limit) ----------

SURVIVAL_RESUME = _P("survival_resume")


def survival_state(cfg: dict | None = None) -> dict:
    """quota_guard.survival of the Producer's account; internal error → inactive (never a cut by mistake)."""
    cfg = cfg or load_config()
    producer = producer_account(cfg)
    try:
        return _quota_guard().survival(cfg, producer)
    except Exception as e:  # noqa: BLE001
        return {"active": False, "account": producer, "why": i18n.t("core.erreur", type(e).__name__, e)}


def survival_block(cfg: dict, project: str) -> None:
    """Refusal (ValueError) of a start outside the queue (direct message from the desk, meeting) on the
    Producer's account from 90% of its 5 h or 7 d window (quota_survival_start, quota_survival_start_7d)."""
    acc = account_of(cfg, cfg["projects"][project]["machine"]) if project in cfg["projects"] else None
    if not acc or acc != producer_account(cfg):
        return
    s = survival_state(cfg)
    if s.get("blocked"):
        raise ValueError(i18n.t("core.refuse_limite_dure_de_quota_mode", s['why']))


CUT_DUE = "survival_due"  # in the folder of a cut task until its resumption is queued and its stop on the PC was tried


def survival_cut(cfg: dict, task_id: str, surv: dict) -> dict:
    """Stops a running task of the Producer's account (like cancel_task) and queues its resumption (continuation of the
    same session, SURVIVAL_RESUME), placed before the other queued tasks (arrival time = start of the
    cut task). Returns {task, requeued, stopped, detail}. The service may be killed at any point: the cut is recorded in one
    write, with the id of the resumption, and survival_sweep ends what is left; the slow stop on the PC comes last."""
    d = task_dir(task_id)
    (d / CUT_DUE).touch()
    meta = {**read_meta(d), "cancelled": True, "seen": True, "survival_cut": {
        "at": time.time(), "used": surv.get("used"), "resets": surv.get("resets"), "why": surv.get("why"),
        "requeued": new_task_id()}}
    write_meta(d, meta)
    error = None
    try:
        _requeue_cut(cfg, d)
    except Exception as e:  # noqa: BLE001  (the worker is stopped all the same; the mark stays: tried again)
        error = e
    ok, detail = stop_remote(d, meta)
    write_meta(d, {**{k: meta[k] for k in ("remote_stop",) if k in meta}, **read_meta(d)})
    if error:
        raise error
    (d / CUT_DUE).unlink(missing_ok=True)
    return {"task": task_id, "requeued": meta["survival_cut"]["requeued"], "stopped": ok, "detail": detail}


def _requeue_cut(cfg: dict, d: Path) -> str:
    """Ends the cut recorded in d: launcher stopped, resumption queued under its announced id. May be done again: never two
    resumptions, and an unread injected message goes once (marked first, then written in the prompt)."""
    meta = read_meta(d)
    cut = meta["survival_cut"]
    new = cut["requeued"]
    if not (d / "exit").exists():
        stop_worker(meta)
    (d / "exit").write_text("143")
    (d / "notified").touch()
    if not (TASKS / new / "meta.json").exists():
        try:
            started = time.mktime(time.strptime(meta.get("started", ""), "%Y-%m-%d %H:%M:%S"))
        except ValueError:
            started = None
        unread = [s for s in slips_of(d, {**meta, "cancelled": False})
                  if s["state"] == "late" or s.get("sent_to") == new]
        if unread:
            _mark_sent(d, [s["id"] for s in unread], new)
        enqueue(cfg, "follow", meta["project"],
                SURVIVAL_RESUME + ("\n\n" + SLIP_LATE + "\n\n---\n\n".join(slip_text(s) for s in unread) if unread else ""),
                {"account": producer_account(cfg), "level": "survie",
                 "why": i18n.t("core.reprise_apres_coupure_par_la_limite", cut.get("why"))},
                meta.get("model"), _inherit_effort(meta), parent=d.name,
                session_id=(read_output(d) or {}).get("session_id") or meta.get("session_id"), at=started,
                extra={"survival_resume": d.name}, loads_model=bool(meta.get("loads_model")), task_id=new)
    return new


def _late_cuts(cfg: dict, stop) -> list[dict]:
    """Ends the cuts left unfinished (service killed, disk full…): [{task, requeued} or {task, error}]. The stop on the PC is
    tried once, by `release`: never on a resumption already started; not verified, its start tries again."""
    res = []
    for mark in sorted(TASKS.glob("*/" + CUT_DUE)):
        if stop():
            break
        d = mark.parent
        try:
            if read_meta(d).get("survival_cut"):  # else killed before the cut was recorded: nothing was done
                try:
                    new = _requeue_cut(cfg, d)
                finally:
                    if not read_meta(d).get("remote_stop"):
                        try:
                            release(d)
                        except ValueError:
                            pass
                res.append({"task": d.name, "requeued": new})
            mark.unlink()
        except Exception as e:  # noqa: BLE001  (tried again at the next pass)
            res.append({"task": d.name, "error": f"{type(e).__name__}: {e}"})
    return res


def survival_sweep(cfg: dict | None = None, surv: dict | None = None, stop=None) -> dict:
    """Hard limit reached: cuts the running tasks of the Producer's account (requeued) and stops the running
    meeting turns on its machines (no resumption: the Director relaunches). First, limit reached or not, ends the cuts left
    unfinished (_late_cuts). stop(): true = nothing more is begun (the service is stopping). Returns {surv, late, cut,
    meetings}."""
    cfg = cfg or load_config()
    surv = surv or survival_state(cfg)
    stop = stop or (lambda: False)
    res = {"surv": surv, "late": _late_cuts(cfg, stop), "cut": [], "meetings": []}
    if not surv.get("active"):
        return res
    producer = producer_account(cfg)
    for tid in running_by_account(cfg).get(producer, []):
        if stop():
            return res
        try:
            res["cut"].append(survival_cut(cfg, tid, surv))
        except Exception as e:  # noqa: BLE001  (one failed task does not stop the others)
            res["cut"].append({"task": tid, "error": f"{type(e).__name__}: {e}"})
    if MEETINGS.exists():
        for md in MEETINGS.iterdir():
            if stop():
                break
            try:
                m = read_meeting(md)
                if m.get("state") not in ("open", "concluding") or not m.get("turns"):
                    continue
                if account_of(cfg, m.get("machine") or "") != producer or _last_turn_state(md, m) != "running":
                    continue
                meeting_stop(m["id"])
                res["meetings"].append(m["id"])
            except Exception:  # noqa: BLE001
                continue
    return res


def _reroute_prompt(cfg: dict, orig: str, target: str) -> str:
    om, tm = cfg["projects"][orig]["machine"], cfg["projects"][target]["machine"]
    return REROUTE_RULE.format(orig=orig, orig_machine=om, orig_acc=account_of(cfg, om), target=target,
                               acc=account_of(cfg, tm))
