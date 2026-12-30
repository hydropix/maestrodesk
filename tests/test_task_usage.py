"""core.task_usage / core.stream_usage: context, tokens and API-equivalent cost of a task for the desk gauges
(docs/tasks.md#usage-gauges). Fake out.json streams shaped like real `claude -p --output-format stream-json` runs
(2026-12): finished task with a sub-agent on another model and on the same model, running task (stream only,
incremental reading), follow-up on the same session (cumulative modelUsage / total_cost_usd minus the parent's),
task cut without a `result` line, follow-up whose parent has no `result`, no out.json.
Run: python3 -m unittest tests.test_task_usage"""
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="task-usage-test-")
os.environ["DISPATCH_HOME"] = TMP.name
spec = importlib.util.spec_from_file_location("core_task_usage", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)

SONNET, HAIKU = "claude-sonnet-5-5", "claude-haiku-5-5"


def line(**kw):
    return json.dumps(kw, separators=(",", ":")) + "\n"


def usage(i, o, r, w, w1h=None):
    return {"input_tokens": i, "output_tokens": o, "cache_read_input_tokens": r, "cache_creation_input_tokens": w,
            "cache_creation": {"ephemeral_5m_input_tokens": w - (w if w1h is None else w1h),
                               "ephemeral_1h_input_tokens": w if w1h is None else w1h}}


def model_usage(i, o, r, w, cost, w1h=None, window=1_000_000):
    return {"inputTokens": i, "outputTokens": o, "cacheReadInputTokens": r, "cacheCreationInputTokens": w,
            "cacheCreationEphemeral1hInputTokens": w if w1h is None else w1h,
            "cacheCreationEphemeral5mInputTokens": 0 if w1h is None else w - w1h, "costUSD": cost,
            "contextWindow": window}


def assistant(mid, u, parent=None):
    return line(type="assistant", parent_tool_use_id=parent, session_id="s1",
                message={"id": mid, "model": SONNET, "content": [{"type": "text", "text": "é" * 50}], "usage": u})


def init(sid="s1", model=SONNET):
    return line(type="system", subtype="init", model=model, session_id=sid)


def started():
    return line(type="system", subtype="task_started", task_id="a1", task_type="local_agent", description="Reply PONG")


def notification(total):
    return line(type="system", subtype="task_notification", task_id="a1", status="completed",
                usage={"total_tokens": total, "tool_uses": 0, "duration_ms": 1000})


def result(u, mu, cost, sid="s1"):
    return line(type="result", subtype="success", is_error=False, result="DONE", session_id=sid, num_turns=2,
                total_cost_usd=cost, usage=u, modelUsage=mu)


# Run 1 (measured): Sonnet main session + a Haiku sub-agent
RUN_OTHER_MODEL = (init() + assistant("m1", usage(2, 16, 16846, 13656)) + started()
                   + line(type="user", parent_tool_use_id="toolu_1", message={"content": "x"})
                   + notification(24564) + assistant("m2", usage(2, 5, 30502, 2522))
                   + result(usage(4, 155, 47348, 16178), {SONNET: model_usage(4, 155, 47348, 16178, 0.0710048),
                                                          HAIKU: model_usage(2, 5, 0, 24557, 0.003072325, w1h=0)},
                            0.074077125))
# Run 2 (measured): Sonnet main session + a Sonnet sub-agent (same model: merged in modelUsage)
RUN_SAME_MODEL = (init() + assistant("m1", usage(2, 16, 16846, 13656)) + started() + notification(24544)
                  + assistant("m2", usage(2, 5, 32495, 532))
                  + result(usage(4, 156, 49341, 14188), {SONNET: model_usage(6, 161, 49341, 38725, 0.1246506,
                                                                             w1h=14188)}, 0.1246506))
# Run 3 (measured): `--resume` of run 2, "Say OK": usage = this run, modelUsage / cost = whole session
RUN_FOLLOW = (init() + assistant("m3", usage(2, 4, 33026, 414))
              + result(usage(2, 4, 33026, 414), {SONNET: model_usage(8, 165, 82367, 39139, 0.1296532, w1h=14602)},
                       0.1296532))


class TaskUsage(unittest.TestCase):
    def setUp(self):
        core._USAGE_CACHE.clear()
        core._OUT_CACHE.clear()

    def task(self, tid, stream, parent=None, sid="s1"):
        d = core.TASKS / tid
        d.mkdir(parents=True, exist_ok=True)
        meta = {"task_id": tid, "project": "p", "machine": "pc", "session_id": sid}
        if parent:
            meta["parent"] = parent
        (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        if stream is not None:
            (d / "out.json").write_text(stream, encoding="utf-8")
        return d

    def test_finished_other_model(self):
        u = core.task_usage(self.task("t-other", RUN_OTHER_MODEL))
        self.assertFalse(u["approx"])
        self.assertEqual(u["main"], {"in": 4, "out": 155, "read": 47348, "write": 16178})
        self.assertEqual(u["sub"], {"in": 2, "out": 5, "read": 0, "write": 24557})
        self.assertEqual(sum(u["sub"].values()), 24564)  # = the task_notification total
        self.assertAlmostEqual(u["cost"], 0.074077125)
        self.assertAlmostEqual(u["cost_main"], 0.0710048, places=6)  # costUSD of the main model, no same-model sub
        self.assertAlmostEqual(u["cost_sub"], 0.003072325, places=6)
        self.assertEqual(u["context"], 2 + 30502 + 2522)  # last call of the main session
        self.assertEqual(u["context_max"], 1_000_000)
        self.assertEqual(u["model"], SONNET)
        self.assertEqual(u["subagents"], 1)
        self.assertEqual(u["marks"], {"switch": 50_000, "guard": 150_000, "max": 250_000})

    def test_finished_same_model(self):
        u = core.task_usage(self.task("t-same", RUN_SAME_MODEL))
        self.assertFalse(u["approx"])
        self.assertEqual(u["sub"], {"in": 2, "out": 5, "read": 0, "write": 24537})
        self.assertEqual(sum(u["sub"].values()), 24544)
        self.assertAlmostEqual(u["cost"], 0.1246506)
        # split by token weights inside the model's costUSD: the sub-agent's 24537 cache writes are most of it
        self.assertGreater(u["cost_sub"], 0.04)
        self.assertAlmostEqual(u["cost_main"] + u["cost_sub"], u["cost"])

    def test_running_stream_only(self):
        d = self.task("t-run", init() + assistant("m1", usage(2, 16, 16846, 13656))
                      + assistant("m1", usage(2, 40, 16846, 13656))  # same message, later block: larger output
                      + started())
        u = core.task_usage(d)
        self.assertTrue(u["approx"])
        self.assertEqual(u["main"], {"in": 2, "out": 40, "read": 16846, "write": 13656})
        self.assertIsNone(u["cost"])
        self.assertIsNone(u["sub"])
        self.assertEqual(u["subagents"], 1)
        self.assertEqual(u["sub_total"], 0)
        self.assertEqual(u["context_max"], 1_000_000)  # 5.x name without the "[1m]" suffix (claude 2.1.354)
        w = 2 + 40 * 5 + 16846 * 0.05 + 13656 * 2
        self.assertAlmostEqual(u["cost_main"], w * core.INPUT_PRICE["sonnet"] / 1e6)
        self.assertEqual(u["context"], 2 + 16846 + 13656)
        # appended part only, with an unterminated final line read again next time
        tail = notification(24564) + assistant("m2", usage(2, 5, 30502, 2522))
        with (d / "out.json").open("a", encoding="utf-8") as f:
            f.write(tail[:-30])
        u = core.task_usage(d)
        self.assertEqual(u["sub_total"], 24564)
        self.assertEqual(u["context"], 2 + 16846 + 13656)
        with (d / "out.json").open("a", encoding="utf-8") as f:
            f.write(tail[-30:])
        u = core.task_usage(d)
        self.assertEqual(u["context"], 2 + 30502 + 2522)
        self.assertEqual(u["main"]["read"], 16846 + 30502)
        core._USAGE_CACHE.clear()  # full re-read gives the same figures
        self.assertEqual(core.task_usage(d)["main"], u["main"])

    def test_sub_agent_messages_not_counted_as_main(self):
        d = self.task("t-side", init() + assistant("m1", usage(2, 10, 100, 50))
                      + assistant("x1", usage(1, 1, 999_999, 1), parent="toolu_1"))
        u = core.task_usage(d)
        self.assertEqual(u["main"]["read"], 100)
        self.assertEqual(u["context"], 152)

    def test_follow_up_same_session(self):
        self.task("t-p", RUN_SAME_MODEL)
        u = core.task_usage(self.task("t-f", RUN_FOLLOW, parent="t-p"))
        self.assertFalse(u["approx"])
        self.assertEqual(u["main"], {"in": 2, "out": 4, "read": 33026, "write": 414})
        self.assertEqual(u["sub"], {"in": 0, "out": 0, "read": 0, "write": 0})
        self.assertAlmostEqual(u["cost"], 0.1296532 - 0.1246506)
        self.assertAlmostEqual(u["cost_main"], u["cost"])

    def test_follow_up_new_session_not_subtracted(self):
        self.task("t-p2", RUN_SAME_MODEL.replace('"session_id":"s1"', '"session_id":"other"'), sid="other")
        out = RUN_OTHER_MODEL
        u = core.task_usage(self.task("t-f2", out, parent="t-p2"))
        self.assertAlmostEqual(u["cost"], 0.074077125)

    def test_follow_up_parent_without_result(self):
        self.task("t-p3", init() + assistant("m1", usage(2, 16, 16846, 13656)))  # parent cut, same session
        u = core.task_usage(self.task("t-f3", RUN_FOLLOW, parent="t-p3"))
        self.assertTrue(u["approx"])  # cumulative figures cannot be subtracted
        self.assertEqual(u["main"], {"in": 2, "out": 4, "read": 33026, "write": 414})  # result.usage is its own
        self.assertIsNone(u["cost"])
        self.assertIsNotNone(u["cost_main"])

    def test_cut_without_result(self):
        stream = RUN_OTHER_MODEL.rsplit('{"type":"result"', 1)[0]
        u = core.task_usage(self.task("t-cut", stream))
        self.assertTrue(u["approx"])
        self.assertEqual(u["main"], {"in": 4, "out": 21, "read": 47348, "write": 16178})  # stream: output undercounted
        self.assertEqual(u["sub_total"], 24564)
        self.assertIsNone(u["cost"])

    def test_no_output(self):
        self.assertIsNone(core.task_usage(self.task("t-none", None)))

    def test_result_without_stream_events(self):
        # old task: a single result object, no assistant events: context from usage.iterations
        r = json.loads(RUN_OTHER_MODEL.splitlines()[-1])
        r["usage"]["iterations"] = [usage(2, 5, 30502, 2522)]
        u = core.task_usage(self.task("t-old", json.dumps(r)))
        self.assertFalse(u["approx"])
        self.assertEqual(u["context"], 2 + 30502 + 2522)


class DeskView(unittest.TestCase):
    """web/task_view.py usage_view: field `usage` of GET /api/task/<id>; never breaks the window."""
    @classmethod
    def setUpClass(cls):
        t = Path(TMP.name)  # never the real ~/.dispatch, transcripts, registry or deployment root
        os.environ.update(DISPATCH_CODE=str(ROOT / "dispatch"), MAESTRO_TRANSCRIPTS=str(t / "transcripts"),
                          MAESTRO_OPEN_LOOPS=str(t / "open-loops.json"), MAESTRO_DEPLOY_ROOT=str(t / "root"),
                          MAESTRO_JOURNALD="off")
        try:
            import sys
            sys.path.insert(0, str(ROOT / "web"))
            s = importlib.util.spec_from_file_location("app_task_usage_test", ROOT / "web" / "app.py")
            cls.app = importlib.util.module_from_spec(s)
            s.loader.exec_module(cls.app)
        except ImportError as e:  # mcp absent outside the dispatch venv
            raise unittest.SkipTest(str(e))

    def test_usage_view(self):
        d = core.TASKS / "t-web"
        d.mkdir(parents=True, exist_ok=True)
        (d / "out.json").write_text(RUN_OTHER_MODEL, encoding="utf-8")
        meta = {"task_id": "t-web", "session_id": "s1"}
        out = json.loads(RUN_OTHER_MODEL.splitlines()[-1])
        u = self.app.usage_view(d, meta, out)
        self.assertFalse(u["approx"])
        self.assertAlmostEqual(u["cost"], 0.074077125)
        json.dumps(u)  # served as JSON
        for bad in ({"usage": "broken", "modelUsage": 3}, {"usage": {"input_tokens": "x"}, "modelUsage": {"m": "bad"},
                                                             "total_cost_usd": "?"}):
            v = self.app.usage_view(d, meta, bad)  # malformed result: no exception
            self.assertTrue(v is None or isinstance(v, dict))


if __name__ == "__main__":
    unittest.main()
