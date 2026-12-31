"""What the Producer consumes (web/producer_usage.py, band of fourteen days of the Journal): transcripts and sub-agents'
files made up in a temporary folder, read by the module alone, with a price of one dollar per output token.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_producer_usage"""
import datetime as dt
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))
import producer_usage as pu  # noqa: E402

TODAY = dt.date.today()


def day(back=0):
    return (TODAY - dt.timedelta(back)).isoformat()


def at(back=0, hour=12, minute=0, second=0):
    """Epoch of a local time, `back` days ago."""
    d = TODAY - dt.timedelta(back)
    return time.mktime((d.year, d.month, d.day, hour, minute, second, 0, 0, -1))


def line(mid, when, out=1, **more):
    iso = dt.datetime.fromtimestamp(when, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return json.dumps({"type": "assistant", "uuid": f"u-{mid}-{out}", "timestamp": iso,
                       "message": {"id": mid, "model": "claude-opus-5-6", "usage": {"output_tokens": out}}, **more}) + "\n"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="producer-usage-")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.u = pu.ProducerUsage(self.dir, lambda model, usage: float(usage["output_tokens"]))

    def write(self, name, *rows, mode="a"):
        f = self.dir / name
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open(mode, encoding="utf-8", newline="") as fh:
            fh.write("".join(rows))
        return f

    def read(self, **kw):
        self.u.refresh(10)
        self.assertTrue(self.u.ready)
        return self.u.figures(**kw)[0]


class TestLecture(Base):
    def test_une_reponse_ecrite_trois_fois_compte_une_fois(self):
        self.write("s1.jsonl", line("m1", at(), 1), line("m1", at(), 4), line("m1", at(), 9), line("m2", at(), 2))
        self.assertEqual(self.read(), {day(): 11.0}, "m1 = sa plus grande sortie, pas la somme des trois lignes")
        self.assertEqual(len(self.u), 2)

    def test_sous_agents_dans_leurs_fichiers(self):
        self.write("s1.jsonl", line("m1", at(), 5))
        self.write("s1/subagents/agent-a.jsonl", line("a1", at(), 7, isSidechain=True))
        self.write("s1/subagents/workflows/w1/agent-b.jsonl", line("b1", at(), 11, isSidechain=True))
        self.write("s1/tool-results/other.jsonl", line("x1", at(), 1000))
        self.assertEqual(self.read(), {day(): 23.0})

    def test_nouveau_fichier_rien_perdu_ni_double(self):
        self.write("s1.jsonl", line("m1", at(1), 5), line("m2", at(), 3))
        self.assertEqual(self.read(), {day(1): 5.0, day(): 3.0})
        # /clear opens another file; a resumed session copies the history into it
        self.write("s2.jsonl", line("m2", at(), 3), line("m3", at(), 4))
        self.assertEqual(self.read(), {day(1): 5.0, day(): 7.0})
        (self.dir / "s1.jsonl").unlink()
        self.assertEqual(self.read(), {day(1): 5.0, day(): 7.0}, "un fichier effacé depuis reste compté")

    def test_passage_de_minuit_a_l_heure_locale(self):
        self.write("s1.jsonl", line("m1", at(1, 23, 59, 59), 1), line("m1", at(0, 0, 0, 1), 6), line("m2", at(0, 0, 0, 1), 2))
        self.assertEqual(self.read(), {day(1): 6.0, day(): 2.0}, "la réponse à cheval reste au jour de sa première ligne")

    def test_seule_la_partie_ajoutee_est_relue(self):
        priced = []
        self.u.price = lambda model, usage: priced.append(usage["output_tokens"]) or 1.0
        f = self.write("s1.jsonl", line("m1", at(), 1), line("m2", at(), 2))
        self.read()
        self.write("s1.jsonl", line("m3", at(), 3))
        self.read()
        self.assertEqual(priced, [1, 2, 3])
        self.assertEqual(self.u._files[f][1], f.stat().st_size)

    def test_ligne_incomplete_puis_complete(self):
        whole = line("m2", at(), 8)
        self.write("s1.jsonl", line("m1", at(), 1), whole[:30])
        self.assertEqual(self.read(), {day(): 1.0})
        self.write("s1.jsonl", whole[30:])
        self.assertEqual(self.read(), {day(): 9.0})

    def test_lignes_abimees_et_fichier_illisible(self):
        self.write("s1.jsonl", '{"type":"assistant","usage" broken\n', '{"type":"assistant","message":{"usage":1}}\n',
                   line("m0", at(), 3).replace('"output_tokens": 3', '"output_tokens": "x"'), line("m1", at(), 4))
        (self.dir / "s2.jsonl").mkdir()  # cannot be opened as a file
        self.assertEqual(self.read(), {day(): 4.0})
        self.assertEqual(self.u.unreadable, ["s2.jsonl"])

    def test_sessions_des_taches_ecartees(self):
        self.write("s1.jsonl", line("m1", at(), 1))
        self.write("task.jsonl", line("m2", at(), 50))
        self.write("task/subagents/agent-a.jsonl", line("a1", at(), 50))
        self.assertEqual(self.read(skip={"task"}), {day(): 1.0})

    def test_fichier_ancien_pas_lu(self):
        f = self.write("s0.jsonl", line("m0", at(60), 9))
        os.utime(f, (at(60), at(60)))
        self.write("s1.jsonl", line("m1", at(), 1))
        self.assertEqual(self.read(), {day(): 1.0})

    def test_premier_jour_connu(self):
        self.assertEqual(self.u.figures(), ({}, None))
        self.write("s1.jsonl", line("m1", at(100), 1), line("m2", at(), 1))
        self.read()
        self.assertEqual(self.u.figures()[1], day(pu.KEEP_DAYS - 1), "plus loin que KEEP_DAYS : des fichiers ont pu être sautés")

    def test_la_premiere_lecture_ne_retient_pas_la_requete(self):
        self.write("s1.jsonl", line("m1", at(), 1))
        gate = threading.Event()
        self.u.price = lambda model, usage: 1.0 if gate.wait(10) else 0.0
        t0 = time.time()
        self.u.refresh(0.05)
        self.assertLess(time.time() - t0, 2)
        self.assertFalse(self.u.ready)
        self.u.figures()  # no deadlock while the reading goes on
        gate.set()
        self.assertEqual(self.read(), {day(): 1.0})


def task(back, cost, st="ok"):
    return {"k": "task", "at": at(back), "c": cost, "st": st}


class TestBandeau(unittest.TestCase):
    def test_quatorze_jours_parts_et_habitude(self):
        figures = {day(i): 10.0 for i in range(0, 8)}
        figures[day(0)] = 30.0
        events = [task(i, 90.0) for i in range(1, 8)] + [task(0, 70.0), task(0, None, "run"), {"k": "msg", "at": at()}]
        b = pu.band(figures, day(20), events, day(), day())
        self.assertEqual([x["day"] for x in b["days"]], [day(i) for i in range(13, -1, -1)])
        self.assertEqual(b["days"][-1], {"day": day(), "p": 30.0, "t": 70.0, "share": 30, "open": True})
        self.assertEqual(b["days"][-2]["share"], 10)
        self.assertEqual(b["usual"], 10, "médiane des sept jours d'avant, sans le jour choisi")

    def test_jour_sans_donnees(self):
        b = pu.band({day(1): 4.0}, day(3), [task(5, 2.0)], day(), day())
        by = {x["day"]: x for x in b["days"]}
        self.assertEqual((by[day(5)]["p"], by[day(5)]["t"], by[day(5)]["share"]), (None, 2.0, None), "avant les transcriptions")
        self.assertEqual((by[day(2)]["p"], by[day(2)]["share"]), (0.0, None), "rien dépensé : pas de part")
        self.assertEqual(by[day(1)]["share"], 100)
        self.assertIsNone(b["usual"], "moins de trois jours avec une part")
        empty = pu.band({}, None, [], day(), day())
        self.assertTrue(all(x["p"] is None and x["share"] is None for x in empty["days"]))

    def test_jour_choisi_plus_ancien(self):
        end = lambda sel: pu.band({}, None, [], sel, day())["days"][-1]["day"]
        self.assertEqual(end(day(13)), day(), "dans les quatorze jours : la fenêtre ne bouge pas")
        self.assertEqual(end(day(14)), day(14))
        self.assertEqual(end(day(-3)), day(), "jour à venir")
        self.assertEqual(end("2026-13-45"), day())


if __name__ == "__main__":
    unittest.main()
