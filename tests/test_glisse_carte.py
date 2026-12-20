"""Chat card of a follow_up injected into a running task (docs/tasks.md, injected messages): the Transcript
recognizes the reply of dispatch.slip_reply in French and English (`slip` = target task, full text `msg`),
slip_cards adds the message state (pending → read), the full text is kept only on these cards. app.py imported with
fake paths (test_nettoyage.load_app). Run: ~/dispatch/.venv/bin/python -m unittest tests.test_glisse_carte"""
import json
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_nettoyage as tn  # noqa: E402  (load_app, iso)

TID = "1214-150000-cafe"
MSG = "Garde l’ancien logo\r\net vérifie le mode sombre  "


class SlipCard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory(prefix="slip-card-test-")
        cls.tmp = Path(cls.tmpdir.name)
        (cls.tmp / "transcripts").mkdir()
        try:
            cls.app = tn.load_app(cls.tmp)
        except Exception as e:  # noqa: BLE001
            raise unittest.SkipTest(f"web/app.py cannot be imported: {e}")

    @classmethod
    def tearDownClass(cls):
        cls.tmpdir.cleanup()

    def setUp(self):
        a = self.app
        for p in (self.tmp / "transcripts").glob("*.jsonl"):
            p.unlink()  # a single transcript: the test's
        self.path = self.tmp / "transcripts" / "s0.jsonl"
        self.path.write_text("")
        a.TRANSCRIPT = a.Transcript()
        self.d = a.dispatch.TASKS / TID
        self.d.mkdir(parents=True, exist_ok=True)
        (self.d / "meta.json").write_text(json.dumps({"task_id": TID, "project": "site", "machine": "pc1",
                                                      "session_id": "s1", "input": "stream"}), encoding="utf-8")
        for f in ("inbox.read", "exit"):
            (self.d / f).unlink(missing_ok=True)
        text = MSG.replace("\r\n", "\n").strip()
        (self.d / "slips.jsonl").write_text(json.dumps({"id": "ab12", "at": time.time(), "by": "the Producer",
                                                        "text": text, "via": "inbox", "n": 2}) + "\n", encoding="utf-8")

    def write(self, **d):
        d.setdefault("timestamp", tn.iso())
        d.setdefault("uuid", str(uuid.uuid4()))
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")

    def call(self, tool_id, name, inp, result):
        self.write(type="assistant", message={"role": "assistant", "stop_reason": "tool_use", "content": [
            {"type": "tool_use", "id": tool_id, "name": name, "input": inp}]})
        self.write(type="user", message={"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tool_id, "content": [{"type": "text", "text": result}]}]})

    def cards(self):
        items = self.app.slip_cards(self.app.TRANSCRIPT.snapshot()["items"])
        return [i for i in items if i["k"] == "task"]

    def test_injected_fr(self):
        self.call("tu1", "mcp__dispatch__follow_up", {"task_id": "1214-140000-aaaa", "message": MSG},
                  f"Message glissé dans la tâche {TID} en cours (même session) : le worker le lit dès la fin de son "
                  "action en cours, sans être interrompu…")
        [c] = self.cards()
        self.assertEqual(c["slip"], TID)
        self.assertIsNone(c["task_id"])
        self.assertEqual(c["msg"], "Garde l’ancien logo\net vérifie le mode sombre")
        self.assertEqual(c["slip_st"]["state"], "pending")
        (self.d / "inbox.read").write_text(f"{int(time.time()) - 60}\n{int(time.time())}\n")
        [c] = self.cards()
        self.assertEqual(c["slip_st"]["state"], "read")
        self.assertTrue(c["slip_st"]["read_at"])
        self.assertNotIn("slip_st", self.app.TRANSCRIPT.snapshot()["items"][-1], "transcript cache untouched")

    def test_injected_en(self):
        self.call("tu1e", "mcp__dispatch__follow_up", {"task_id": "1214-140000-aaaa", "message": MSG},
                  f"Message injected into running task {TID} (same session): the worker reads it as soon as its "
                  "current action ends, without being interrupted…")
        [c] = self.cards()
        self.assertEqual(c["slip"], TID)
        self.assertIsNone(c["task_id"])
        self.assertEqual(c["slip_st"]["state"], "pending")

    def test_task_before_injection(self):
        for i, reply in enumerate((
                f"Tâche {TID} en cours, lancée avant les messages glissés (ou en train de se terminer) : message "
                "gardé, relancé automatiquement en follow_up dès sa fin (maestro-events).",
                f"Task {TID} is running, launched before injected messages existed (or is about to finish): message "
                "kept, relaunched automatically as a follow_up once it ends (maestro-events).")):
            with self.subTest(lang=("fr", "en")[i]):
                self.setUp()
                self.call(f"tu2{i}", "mcp__dispatch__follow_up", {"task_id": TID, "message": "something else"}, reply)
                [c] = self.cards()
                self.assertEqual(c["slip"], TID)
                self.assertIsNone(c["task_id"])
                self.assertIsNone(c["slip_st"], "message missing from slips.jsonl: card without state")

    def test_follow_up_started_and_run_task(self):
        self.call("tu3", "mcp__dispatch__follow_up", {"task_id": TID, "message": "next"},
                  "Tâche 1214-151000-bbbb lancée (suite de 1214-150000-cafe, même session).")
        self.call("tu4", "mcp__dispatch__run_task", {"project": "site", "prompt": "do X"},
                  "Task 1214-151100-cccc started on pc1 (site).")
        a, b = self.cards()
        self.assertEqual((a["task_id"], b["task_id"]), ("1214-151000-bbbb", "1214-151100-cccc"))
        self.assertFalse(a.get("slip") or b.get("slip"))
        self.assertNotIn("msg", a, "full text only on injected cards")

    def test_refused(self):
        self.call("tu5", "mcp__dispatch__follow_up", {"task_id": TID, "message": "x"},
                  "REFUSED — account « Max perso » frozen until the 5h reset.")
        [c] = self.cards()
        self.assertFalse(c.get("slip"))
        self.assertIsNone(c["task_id"])
        self.assertEqual(c["refused"], "REFUSED — account « Max perso » frozen until the 5h reset.")

    def test_refused_cost_guard_and_errors(self):
        """Ghost « Suite · » card: any reply that starts nothing marks the card refused (first line, no wrapper)."""
        for i, (reply, why) in enumerate((
                ("REFUSÉ — follow_up non lancé (garde-fou coût) : la session a un contexte de 400k tokens.\nDétail",
                 "REFUSÉ — follow_up non lancé (garde-fou coût) : la session a un contexte de 400k tokens."),
                ("Error executing tool follow_up: La tâche 1214-140000-aaaa tourne encore.",
                 "La tâche 1214-140000-aaaa tourne encore."),
                ("<tool_use_error>InputValidationError: message is required</tool_use_error>",
                 "InputValidationError: message is required"),
                ("", "?"))):
            with self.subTest(i=i):
                self.setUp()
                self.call(f"tu6{i}", "mcp__dispatch__follow_up", {"task_id": TID, "message": "x"}, reply)
                [c] = self.cards()
                self.assertIsNone(c["task_id"])
                self.assertEqual(c["refused"], why)

    def test_queued_and_pending_not_refused(self):
        self.call("tu7", "mcp__dispatch__run_task", {"project": "site", "prompt": "do X"},
                  "Tâche 1214-152000-dddd acceptée, EN ATTENTE DE QUOTA (compte « a » : orange ; 1e de la file).")
        self.call("tu8", "mcp__dispatch__follow_up", {"task_id": TID, "message": "y"},
                  "Task 1214-152100-eeee accepted, WAITING: the Unity project is held by task 1214-150000-cafe.")
        self.write(type="assistant", message={"role": "assistant", "stop_reason": "tool_use", "content": [
            {"type": "tool_use", "id": "tu9", "name": "mcp__dispatch__run_task", "input": {"project": "site", "prompt": "z"}}]})
        a, b, c = self.cards()
        self.assertEqual((a["task_id"], b["task_id"]), ("1214-152000-dddd", "1214-152100-eeee"))
        self.assertFalse(a.get("refused") or b.get("refused") or c.get("refused"), "no result yet: still running")


if __name__ == "__main__":
    unittest.main()
