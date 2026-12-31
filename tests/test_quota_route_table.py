"""Quota rule, situation by situation: decision and exact text of quota_route, then what run_task, follow_up and a pass of
the queue answer. tests/quota_route_table.json was written by the code from before the split of quota_route (2026-12-30).
After a wanted change of a decision or of a text (i18n/en.json too), write it again and read the diff:
MAESTRO_TEST_WRITE=1 python3 -m unittest tests.test_quota_route_table
No network, no worker: the start of a task, the reach of a PC and its memory are fakes that note their calls."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib.util
import json
import shutil
import tempfile
import time
import types
import unittest
import uuid
from pathlib import Path
from unittest import mock

from tests.core_names import follow_parts

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "tests" / "quota_route_table.json"
TMP = tempfile.TemporaryDirectory(prefix="quota-table-")
HOME = Path(TMP.name).resolve()
os.environ.update(DISPATCH_HOME=str(HOME / "dispatch"), MAESTRO_OPEN_LOOPS=str(HOME / "loops.json"),
                  MAESTRO_INSTANCE=str(HOME / "none"), MAESTRO_LANG="en",
                  MAESTRO_TRANSCRIPTS=str(HOME / "transcripts"), TZ="UTC")
time.tzset()
spec = importlib.util.spec_from_file_location("core_quota_table", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
follow_parts(core)
AT = 1_800_000_000.5  # 2027-01-15 08:00 UTC, the clock does not move
STRFTIME, LOCALTIME = time.strftime, time.localtime
CFG = {"maestro_account": "Main",
       "machines": {"host": {"host": "local", "shell": "posix", "transport": "local"},
                    "pc1": {"host": "pc1", "shell": "posix", "account": "Main"},
                    "pc2": {"host": "pc2", "shell": "posix", "account": "Second"},
                    "pc3": {"host": "pc3", "shell": "posix", "account": "Third"},
                    "pc4": {"host": "pc4", "shell": "posix", "account": "Main"},
                    "bare": {"host": "bare", "shell": "posix"}},
       "projects": {"p": {"machine": "pc1", "path": "/p", "model": "opus"},
                    "twin-b": {"machine": "pc2", "path": "/p", "model": "opus"},
                    "twin-a": {"machine": "pc3", "path": "/p", "model": "opus"},
                    "light": {"machine": "pc4", "path": "/p", "model": "sonnet"},
                    "same": {"machine": "pc4", "path": "/p"}, "old": {"machine": "pc3", "path": "/old", "obsolete": True},
                    "desk": {"machine": "host", "path": "/desk"}, "bare": {"machine": "bare", "path": "/bare"},
                    "game": {"machine": "pc1", "path": "/game", "unity": True},
                    "game-twin": {"machine": "pc2", "path": "/game", "unity": True}}}
TWINS = {"twins": [["p", "twin-b", "twin-a"]]}
GAMES = {"twins": [["game", "game-twin"]]}
BUDGET, ADAPTIVE = {"quota_mode": "budget"}, {"quota_reserve_mode": "adaptive"}
# Readings (5 h used, 7 d used, hours before the 5 h reset, minutes since the reading) of an account
GREEN, CAUTION, TIGHT, NEAR, CAP = (.05, .3), (.32, .3), (.45, .3), (.78, .3), (.87, .3)
BLOCKED, SURVIVAL, OLD = (.92, .3), (.96, .3), (.99, .3, 4, 60)
FULL = {"Second": (.99, .3), "Third": (.99, .3)}  # no free twin


def busy(n, project="p"):
    return [(project, f"s-run{i}") for i in range(n)]


def leave(account="Main", **kw):
    return {"id": "leave", "status": "open", "question": "Finish the release.",
            "quota_override": {"account": account, "until": "2027-01-15 18:00"}, **kw}


def freeze(account="Main", until="2027-01-15 18:00"):
    return {"id": "frozen", "status": "open", "question": "Keep this account for the demo.",
            "freeze": {"account": account, "until": until, "since": "2027-01-15 07:00"}}


def S(kind="run", project="p", main=GREEN, **kw):
    return {"kind": kind, "project": project, "main": main, **kw}


SITUATIONS = {
    # ---------- before the levels ----------
    "no account": S(project="bare", main=CAP),
    "machine of the Producer itself": S(project="desk", main=CAP),
    "unity free": S(project="game"),
    "unity held by a running task": S(project="game", running=busy(1, "game"), cfg=GAMES),
    "unity held, account full": S(project="game", main=CAP, running=busy(1, "game"), cfg=GAMES),
    "unity held by a queued task": S(project="game", queue=[("game", "run", None)]),
    "unity, first of the queue": S(project="game", queue=[("game", "run", None), ("game", "run", None)], me=0),
    "unity, second of the queue": S(project="game", queue=[("game", "run", None), ("game", "run", None)], me=1),
    "unity check broken": S(project="game", running=busy(1, "game"), broken="unity_blocker"),
    "quota rule broken": S(main=CAP, broken="_quota_guard", cfg=TWINS),
    "registry broken": S(main=CAP, broken="_open_loops"),
    "registry unreadable": S(main=CAUTION, loops="{"),
    # ---------- levels, no twin ----------
    "green": S(),
    "green, follow-up": S("follow"),
    "green, three running": S(running=busy(3)),
    "no reading": S(main=None),
    "no reading, full twin": S(main=None, cfg=TWINS, others=FULL),
    "stale reading": S(main=OLD, cfg=TWINS),
    "caution": S(main=CAUTION),
    "caution, follow-up": S("follow", main=CAUTION),
    "caution, one running": S(main=CAUTION, running=busy(1)),
    "caution, two running": S(main=CAUTION, running=busy(2)),
    "caution, two running, follow-up": S("follow", main=CAUTION, running=busy(2)),
    "caution, two running elsewhere": S(main=CAUTION, running=busy(2, "twin-b")),
    "caution on 7 days": S(main=(.05, .7)),
    "tight": S(main=TIGHT),
    "tight, follow-up": S("follow", main=TIGHT),
    "tight, two running": S(main=TIGHT, running=busy(2)),
    "tight, two running, follow-up": S("follow", main=TIGHT, running=busy(2)),
    "near the ceiling, follow-up": S("follow", main=NEAR),
    "ceiling": S(main=CAP),
    "ceiling, follow-up": S("follow", main=CAP),
    "ceiling of a secondary account": S(project="twin-b", others=FULL),
    "tight on 7 days, secondary account": S(project="twin-b", others={"Second": (.05, .8)}),
    # ---------- hard limit ----------
    "blocked": S(main=BLOCKED),
    "blocked, follow-up": S("follow", main=BLOCKED),
    "blocked, host": S(project="desk", main=BLOCKED),
    "blocked on 7 days": S(main=(.05, .93)),
    "survival": S(main=SURVIVAL),
    "survival, pass-through": S(main=SURVIVAL, loops=[leave()]),
    "survival, free twin": S(main=SURVIVAL, cfg=TWINS),
    "survival, other account": S(project="twin-b", main=SURVIVAL),
    "blocked, level unknown": S(main=BLOCKED, broken="level"),
    # ---------- pass-through ----------
    "pass-through, green": S(loops=[leave()]),
    "pass-through, caution": S(main=CAUTION, loops=[leave()]),
    "pass-through, ceiling": S(main=CAP, loops=[leave()], cfg=TWINS),
    "pass-through, ceiling, follow-up": S("follow", main=CAP, loops=[leave()]),
    "pass-through, tasks already queued": S(main=CAP, loops=[leave()], queue=[("p", "run", None)]),
    "pass-through over": S(main=CAP, loops=[leave(quota_override={"account": "Main", "until": "2027-01-15 07:00"})]),
    "pass-through of a closed item": S(main=CAP, loops=[leave(status="done")]),
    "pass-through of another account": S(main=CAP, loops=[leave("Second")]),
    "pass-through, stale reading": S(main=OLD, loops=[leave()]),
    # ---------- queue ----------
    "one queued before": S(queue=[("p", "run", None)]),
    "two queued before, follow-up": S("follow", queue=[("p", "run", None), ("desk", "run", None)]),
    "one queued before, no reading": S(main=None, queue=[("p", "run", None)]),
    "one queued on another account": S(queue=[("twin-b", "run", None)]),
    "one queued of a project gone": S(queue=[("gone", "run", None)]),
    "first of the queue": S(queue=[("p", "run", None), ("p", "run", None)], me=0),
    "second of the queue": S(queue=[("p", "run", None), ("p", "run", None)], me=1),
    "second of the queue, free twin": S(queue=[("p", "run", None), ("p", "run", None)], me=1, cfg=TWINS),
    "queued before, waits for unity": S(running=busy(1, "game"), queue=[("game", "run", None)]),
    "queued before, waits for its session": S(running=[("p", "talk")], queue=[("p", "follow", "talk")]),
    "queued before, its session is free": S(queue=[("p", "follow", "talk")]),
    "queued before, unity check broken": S(running=busy(1, "game"), queue=[("game", "run", None)], broken="unity_blocker"),
    # ---------- twins ----------
    "two free twins": S(main=CAP, cfg=TWINS),
    "two free twins, tight": S(main=TIGHT, cfg=TWINS),
    "two free twins, caution with two running": S(main=CAUTION, running=busy(2), cfg=TWINS),
    "free twins, follow-up": S("follow", main=CAP, cfg=TWINS),
    "free twins, queued before": S(queue=[("p", "run", None)], cfg=TWINS),
    "greenest twin": S(main=CAP, cfg=TWINS, others={"Third": (.05, .7)}),
    "twin without reading": S(main=CAP, cfg=TWINS, others={"Second": (.05, .7), "Third": None}),
    "one twin full": S(main=CAP, cfg=TWINS, others={"Third": (.99, .3)}),
    "both twins full": S(main=CAP, cfg=TWINS, others=FULL),
    "full twin with a pass-through": S(main=CAP, cfg=TWINS, others=FULL, loops=[leave("Third")]),
    "twin in caution, two running": S(main=CAP, cfg=TWINS, others={"Second": (.05, .7), "Third": (.99, .3)},
                                      running=busy(2, "twin-b")),
    "twin with its own queue": S(main=CAP, cfg=TWINS, queue=[("twin-a", "run", None)]),
    "twin whose queue waits for a session": S(main=CAP, cfg=TWINS, running=[("twin-a", "talk")],
                                              queue=[("twin-a", "follow", "talk")]),
    "one twin unreachable": S(main=CAP, cfg=TWINS, down=["twin-a"]),
    "both twins unreachable": S(main=CAP, cfg=TWINS, down=["twin-a", "twin-b"]),
    "model, one twin short of memory": S(main=CAP, cfg=TWINS, loads=True, short=["twin-a"]),
    "model, both twins short of memory": S(main=CAP, cfg=TWINS, loads=True, short=["twin-a", "twin-b"]),
    "no model, twin short of memory": S(main=CAP, cfg=TWINS, short=["twin-a"]),
    "twin on the same account": S(main=CAP, cfg={"twins": [["p", "same"]]}),
    "twin without account": S(main=CAP, cfg={"twins": [["p", "bare"]]}),
    "obsolete twin, twin gone": S(main=CAP, cfg={"twins": [["p", "old", "gone"]]}),
    "twin of a full secondary account": S(project="twin-b", others=FULL, cfg={"twins": [["twin-b", "p"]]}),
    "twin on the blocked account": S(project="twin-b", main=BLOCKED, others=FULL, cfg={"twins": [["twin-b", "p"]]}),
    "first of the queue, free twin": S(main=CAP, cfg=TWINS, queue=[("p", "run", None), ("p", "run", None)], me=0),
    # ---------- budget ----------
    "budget, fits": S(cfg=BUDGET),
    "budget, fits, tight level": S(main=TIGHT, cfg=BUDGET),
    "budget too small, sonnet fits": S(main=(.81, .3), cfg=BUDGET),
    "budget too small, sonnet neither": S(main=(.84, .3), cfg=BUDGET),
    "budget too small, already sonnet": S(main=(.84, .3), cfg=BUDGET, model="sonnet"),
    "budget too small, follow-up": S("follow", main=(.81, .3), cfg=BUDGET),
    "budget too small for the week": S(main=(.05, .899), cfg=BUDGET),
    "budget too small, free twin": S(main=(.81, .3), cfg={**BUDGET, **TWINS}),
    "budget too small, twin too": S(main=(.81, .3), cfg={**BUDGET, **TWINS}, others={"Second": (.96, .3), "Third": (.95, .3)}),
    "budget too small, lighter twin on the same account": S(main=(.81, .3), cfg={**BUDGET, "twins": [["p", "light"]]}),
    "budget, chosen model": S(main=(.81, .3), cfg=BUDGET, model="haiku", effort="high"),
    "budget, learnt cost": S(main=(.6, .3), cfg=BUDGET, effort="medium", learn=30.0),
    "budget, tasks running": S(main=(.72, .3), cfg=BUDGET, running=busy(2)),
    "budget unknown": S(main=None, cfg=BUDGET),
    "budget, pass-through": S(main=CAP, cfg=BUDGET, loops=[leave()]),
    "budget, queued before": S(cfg=BUDGET, queue=[("p", "run", None)]),
    "budget, blocked": S(main=BLOCKED, cfg=BUDGET),
    "budget broken, green": S(cfg=BUDGET, broken="_quota_budget"),
    "budget broken, ceiling": S(main=CAP, cfg=BUDGET, broken="_quota_budget"),
    # ---------- adaptive reserve ----------
    "adaptive, near the ceiling, fits": S(main=(.80, .3, .5), cfg=ADAPTIVE),
    "adaptive, at the ceiling, fits": S(main=(.86, .3, .5), cfg=ADAPTIVE, model="sonnet"),
    "adaptive, at the ceiling, does not fit": S(main=(.86, .3, .5), cfg=ADAPTIVE),
    "adaptive, near the ceiling, does not fit": S(main=(.84, .3, .5), cfg=ADAPTIVE, model="fable"),
    "adaptive, does not fit, follow-up": S("follow", main=(.86, .3, .5), cfg=ADAPTIVE),
    "adaptive, fits, far above the goal": S(main=(.76, .3, 4), cfg=ADAPTIVE),
    "adaptive, fits, tight, follow-up": S("follow", main=(.76, .3, 4), cfg=ADAPTIVE),
    "adaptive, fits, caution on 7 days, two running": S(main=(.76, .7, .5), cfg=ADAPTIVE, model="sonnet", running=busy(2)),
    "adaptive, same, follow-up": S("follow", main=(.76, .7, .5), cfg=ADAPTIVE, model="sonnet", running=busy(2)),
    "adaptive, at the ceiling, caution on 7 days, two running": S(main=(.86, .7, .5), cfg=ADAPTIVE, model="haiku",
                                                                  running=busy(2)),
    "adaptive, fits before the reset but not in the week": S("follow", main=(.86, .898, .5), cfg=ADAPTIVE, model="sonnet"),
    "adaptive, ahead of the goal only": S(main=TIGHT, cfg=ADAPTIVE),
    "adaptive, free twin": S(main=(.86, .3, .5), cfg={**ADAPTIVE, **TWINS}),
    "adaptive, pass-through": S(main=(.80, .3, .5), cfg=ADAPTIVE, loops=[leave()]),
}
# Same worlds seen from the tools: the whole answer, what starts, and the waiting task written in the queue
TOOLS = ("green", "stale reading", "quota rule broken", "caution", "ceiling", "tight, follow-up", "ceiling, follow-up",
         "survival", "pass-through, ceiling", "two free twins", "free twins, follow-up", "both twins unreachable",
         "one queued before", "unity held by a running task", "budget too small, sonnet fits")
FROZEN = {
    "frozen": S(loops=[freeze()]),
    "frozen, follow-up": S("follow", loops=[freeze()]),
    "frozen until the reset": S(loops=[freeze(until="reset 5h")]),
    "frozen, twin listed": S(loops=[freeze()], cfg=TWINS),
    "frozen, everything": S(loops=[freeze(), freeze("Second"), freeze("Third")], cfg=TWINS),
    "frozen, pass-through": S(main=CAP, loops=[freeze(), leave()]),
    "other account frozen": S(loops=[freeze("Second")]),
    "full, twin frozen": S(main=CAP, cfg=TWINS, loops=[freeze("Third")]),
    "full, both twins frozen": S(main=CAP, cfg=TWINS, loops=[freeze("Second"), freeze("Third")]),
    "full, frozen twin with a pass-through": S(main=CAP, cfg=TWINS, loops=[freeze("Third"), leave("Third")]),
    "freeze over": S(loops=[freeze(until="2027-01-15 07:30")]),
    "freeze, registry unreadable": S(loops="{"),
}
PASSES = {
    "nothing": S(),
    "free": S(queue=[("p", "run", None), ("p", "follow", "talk"), ("twin-b", "run", None)]),
    "ceiling": S(main=CAP, queue=[("p", "run", None), ("twin-b", "run", None)]),
    "ceiling, free twin": S(main=CAP, cfg=TWINS, queue=[("p", "run", None), ("p", "follow", "talk")]),
    "ceiling, one twin frozen": S(main=CAP, cfg=TWINS, loops=[freeze("Third")], queue=[("p", "run", None)]),
    "ceiling, both twins frozen": S(main=CAP, cfg=TWINS, loops=[freeze("Second"), freeze("Third")],
                                    queue=[("p", "run", None)]),
    "ceiling, follow-up first": S(main=CAP, cfg=TWINS, queue=[("p", "follow", "talk"), ("p", "run", None)]),
    "frozen": S(loops=[freeze()], queue=[("p", "run", None), ("twin-b", "run", None)]),
    "unity held": S(running=busy(1, "game"), queue=[("game", "run", None), ("p", "run", None)]),
    "session held": S(running=[("p", "talk")], queue=[("p", "follow", "talk"), ("p", "run", None)]),
    "survival": S(main=SURVIVAL, loops=[leave()], queue=[("p", "run", None), ("twin-b", "run", None)]),
}


class Table(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.probes, self.started = [], []
        for obj, name, fake in (
                (time, "time", lambda: AT), (time, "localtime", lambda t=None: LOCALTIME(AT if t is None else t)),
                (time, "strftime", lambda fmt, t=None: STRFTIME(fmt, t or LOCALTIME(AT))),
                (time, "sleep", lambda s: None), (uuid, "uuid4", self.uuid), (core, "new_task_id", self.new_id),
                (core, "reach_check", self.reach_check), (core, "memory_check", self.memory_check),
                (core, "launch", self.launch), (core, "resume", self.resume),
                (core, "launch_remote", self.never), (core, "launch_local", self.never),
                (core, "check_dir", self.never), (core, "stop_worker", self.never), (core, "stop_remote", self.never)):
            p = mock.patch.object(obj, name, fake)
            p.start()
            self.addCleanup(p.stop)

    def never(self, *a, **k):
        raise AssertionError("a worker or a PC was reached")

    def uuid(self):
        self.n += 1
        return types.SimpleNamespace(hex=f"{self.n:08x}" + "0" * 24)

    def new_id(self):
        self.n += 1
        return f"0115-{self.n:06d}-abcd"

    def reach_check(self, cfg, project):
        self.probes.append(f"reach {project}")
        if project in self.s.get("down", ()):
            raise ValueError("unreachable")

    def memory_check(self, cfg, project, loads_model):
        self.probes.append(f"memory {project} {loads_model}")
        if loads_model and project in self.s.get("short", ()):
            raise ValueError("memory")
        return {"state": "ok"}

    def launch(self, project, prompt, **kw):
        self.started.append({"project": project, "prompt": prompt, **{k: v for k, v in kw.items() if v}})
        return {"task_id": self.new_id(), "machine": CFG["projects"][project]["machine"], "project": project,
                "model": kw.get("model"), "effort": kw.get("effort") or "medium"}

    def resume(self, task_id, message, **kw):
        return self.launch(core.read_meta(core.task_dir(task_id))["project"], message, resumed=task_id, **kw)

    def task(self, name, project, session, over=False):
        d = core.TASKS / name
        d.mkdir()
        (d / "out.json").write_text('{"type":"result","is_error":false,"duration_api_ms":1,"num_turns":1,"result":"Done."}\n'
                                    if over else '{"type":"system","subtype":"init"}\n', encoding="utf-8")
        core.write_meta(d, {"task_id": name, "project": project, "session_id": session, "parent": None,
                            "machine": CFG["projects"].get(project, {}).get("machine"), "pid": os.getpid(),
                            "started": "2027-01-15 07:50:00", "prompt_preview": "x", "seen": True})
        if over:
            (d / "exit").write_text("0", encoding="utf-8")
        os.utime(d / "out.json", (AT - 60, AT - 60))
        return name

    def world(self, s):
        """Dispatch folder of a situation, from nothing; ids of its queue."""
        self.s, self.n = s, 0
        self.probes.clear()
        self.started.clear()
        shutil.rmtree(core.HOME)
        core.TASKS.mkdir(parents=True)
        core.save_config({**json.loads(json.dumps(CFG)), **s.get("cfg", {})})
        read = {"Main": s["main"], "Second": GREEN, "Third": GREEN, **s.get("others", {})}
        accounts = {}
        for acc, r in read.items():
            if r:
                u5, u7, hours, age = (*r, 4, 1)[:4] if len(r) == 2 else (*r, 1)[:4]
                accounts[acc] = {"five_hour": {"used": u5, "resets": AT + hours * 3600},
                                 "seven_day": {"used": u7, "resets": AT + 3 * 86400}, "at": AT - age * 60, "via": "x"}
        (core.HOME / "quota.json").write_text(json.dumps({"accounts": accounts}), encoding="utf-8")
        if s.get("learn"):
            (core.HOME / "quota-learn.json").write_text(json.dumps(
                {"at": AT - 1, "ratios": {}, "conv": {"Main": {"a": 1.0, "b": 0, "n": 20, "source": "learnt"}},
                 "usd": {"opus|medium|p": [s["learn"]] * 5}, "reserve": {}, "minutes": {"opus": 20}}), encoding="utf-8")
        loops = s.get("loops", [])
        (HOME / "loops.json").write_text(loops if isinstance(loops, str) else json.dumps({"items": loops}), encoding="utf-8")
        for i, (project, session) in enumerate(s.get("running", ())):
            self.task(f"0115-07500{i}-runs", project, session)
        ids, cfg = [], core.load_config()
        cfg["projects"]["gone"] = {"machine": "pc1"}
        for i, (project, kind, session) in enumerate(s.get("queue", ())):
            parent = self.task(f"0115-07000{i}-over", project, session, over=True) if session else None
            ids.append(core.enqueue(cfg, kind, project, f"queued {i}", {"why": "full"}, parent=parent, session_id=session,
                                    at=AT - 600 + i))
        return ids

    def breaking(self):
        name = self.s.get("broken")
        if not name:
            return mock.patch.object(core, "_nothing", None, create=True)
        if name == "level":  # reading good enough for the hard limit, not for the level
            guard = core._quota_guard

            def unknown():
                qg = guard()
                states = qg.states
                qg.states = lambda *a, **k: {acc: {**st, "known": False} for acc, st in states(*a, **k).items()}
                return qg
            return mock.patch.object(core, "_quota_guard", unknown)
        return mock.patch.object(core, name, mock.Mock(side_effect=RuntimeError("broken")))

    def files(self):
        return {str(p): p.read_bytes() for p in core.HOME.rglob("*") if p.is_file() and p.name != "quota-learn.json"
                and p.parent.name != "locks"}

    # ---------- what each table holds ----------

    def route(self, s):
        ids = self.world(s)
        before = self.files()
        with self.breaking():
            r = core.quota_route(core.load_config(), s["project"], s["kind"], ids[s["me"]] if "me" in s else None,
                                 s.get("model"), s.get("effort"), s.get("loads", False))
        self.assertEqual(self.files(), before)  # it decides, it writes nothing
        return {**r, "asked": list(self.probes)}

    def tool(self, s):
        self.world(s)
        with self.breaking():
            try:
                if s["kind"] == "run":
                    said = core.run_task(s["project"], "# Work", model=s.get("model"), effort=s.get("effort"))
                else:
                    said = core.follow_up(self.task("0115-060000-past", s["project"], "past", over=True), "go on")
            except ValueError as e:
                said = f"REFUSED {e}"
        last = core.queued_tasks()[-1:]
        return {"said": said, "started": list(self.started), "queued": [q["meta"]["queued"] for q in last]}

    def queue_pass(self, s):
        self.world(s)
        asked = []
        core.dequeue(asked.append, now=AT)
        waiting = {}
        for q in core.queued_tasks():
            spec_ = json.loads((core.TASKS / q["id"] / "queue.json").read_text(encoding="utf-8"))
            waiting[q["id"]] = {**q["meta"]["queued"], **({"target": spec_["target"]} if "target" in spec_ else {})}
        return {"asked": asked, "queue": waiting}

    def test_table(self):
        got = {"route": {name: self.route(s) for name, s in SITUATIONS.items()},
               "tools": {name: self.tool(s) for name, s in {**{n: SITUATIONS[n] for n in TOOLS}, **FROZEN}.items()},
               "passes": {name: self.queue_pass(s) for name, s in PASSES.items()}}
        got = json.loads(json.dumps(got).replace(str(HOME), "<HOME>"))
        if os.environ.get("MAESTRO_TEST_WRITE"):
            TABLE.write_text(json.dumps(got, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        want = json.loads(TABLE.read_text(encoding="utf-8"))
        for part, rows in got.items():
            self.assertEqual(list(rows), list(want[part]), part)
            for name, row in rows.items():
                with self.subTest(f"{part}: {name}"):
                    self.assertEqual(row, want[part][name])

    def test_the_decision_reads_nothing(self):
        """Everything is read before _quota_reason: it opens no file, asks no clock, starts nothing."""
        part, seen = sys.modules["quota_routing"], []
        decide = part._quota_reason

        def alone(*a):
            with mock.patch("builtins.open", self.never), mock.patch("os.stat", self.never), \
                    mock.patch("os.scandir", self.never), mock.patch("os.listdir", self.never), \
                    mock.patch("time.time", self.never), mock.patch("subprocess.Popen", self.never):
                seen.append(decide(*a))
            return seen[-1]

        with mock.patch.object(part, "_quota_reason", alone):
            for name in ("green", "caution, two running", "tight", "ceiling", "blocked", "second of the queue",
                         "budget too small, sonnet fits", "adaptive, at the ceiling, does not fit"):
                self.route(SITUATIONS[name])
        self.assertEqual(seen, ["", "prudence", "tendu", "plafond", "survival", "ahead", "budget", "reserve_plafond"])


if __name__ == "__main__":
    unittest.main()
