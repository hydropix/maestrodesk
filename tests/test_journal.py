"""Consolidated journal "Day summary" (web/journal.py, /api/journal, "Journal" window of the desk) -
Fake data in a temporary folder (DISPATCH_HOME, transcripts, registry,
deployment root), never the real ~/.dispatch; journald off (MAESTRO_JOURNALD=off) except for the dedicated test.
Band of fourteen days (web/producer_usage.py, its reading tested in test_producer_usage.py): price, tasks' sessions.
Browser: button under "homelab", window, days, chips, machine, grouping, search, click on a task,
phone (menu -> Journal). Screenshots if MAESTRO_SHOTS=<folder>.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_journal"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import base64
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402  (Server)

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="journal-test-")
T = Path(TMP.name)
os.environ.update(DISPATCH_HOME=str(T / "dispatch"), DISPATCH_CODE=str(ROOT / "dispatch"), MAESTRO_TRANSCRIPTS=str(T / "transcripts"),
                  MAESTRO_OPEN_LOOPS=str(T / "open-loops.json"), MAESTRO_DEPLOY_ROOT=str(T / "root"), MAESTRO_JOURNALD="off")
try:
    sys.path.insert(0, str(ROOT / "web"))
    spec = importlib.util.spec_from_file_location("app_journal_test", ROOT / "web" / "app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
except ImportError as e:  # mcp absent outside the dispatch venv
    app, SKIP = None, str(e)
else:
    SKIP = ""

DAY = 86400


def stamp(ts):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))


def iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ts))


def make_task(home, tid, at, project="alpha", machine="pc1", result="Fait.", code="0", cost=None, session=None, parent=None,
              model="sonnet", title=None, running=False, cancelled=False):
    d = home / "tasks" / tid
    d.mkdir(parents=True, exist_ok=True)
    meta = {"task_id": tid, "project": project, "machine": machine, "started": stamp(at), "model": model,
            "prompt_preview": f"# {title or 'Tâche ' + tid}\n\nDétail"}
    if session:
        meta["session_id"] = session
    if parent:
        meta["parent"] = parent
    if cancelled:
        meta["cancelled"] = True
    (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (d / "prompt.txt").write_text(f"# {title or 'Tâche ' + tid}\n\nDétail", encoding="utf-8")
    if running:
        (d / "out.json").write_text('{"type":"system","subtype":"init"}\n', encoding="utf-8")
        return tid
    res = {"type": "result", "result": result, "is_error": False, "duration_ms": 90000}
    if cost is not None:
        res["total_cost_usd"] = cost
    (d / "out.json").write_text('{"type":"system","subtype":"init"}\n' + json.dumps(res) + "\n", encoding="utf-8")
    (d / "exit").write_text(code)
    os.utime(d / "exit", (at + 90, at + 90))
    return tid


def fill(base, transcripts, loops, root, now):
    """A day and the day before: tasks (including session continuation, failure, question, running), meeting, registry,
    wake-ups, quota, deployments, Director messages."""
    y = now - DAY
    make_task(base, "1201-100000-aaaa", y + 60, title="Mesure GPU", cost=2.0, session="S1", result="Choix ?\n\nQUESTION: A ou B ?")
    make_task(base, "1201-100100-bbbb", now - 3000, title="Mesure GPU suite", cost=2.5, session="S1", parent="1201-100000-aaaa")
    make_task(base, "1201-100200-cccc", now - 2500, title="Build aquarium", code="1", result="Unity Editor déjà ouvert")
    make_task(base, "1201-100300-dddd", now - 2000, project="maestro-homelab", machine="homelab", model="opus", title="Journal consolidé",
              cost=1.25, result="Lequel ?\n\nQUESTION: Variante A ou C ?")
    make_task(base, "1201-100400-eeee", now - 1000, project="alpha-4090", machine="pc-render", model="opus", title="Merge SRPBatcher", running=True)
    make_task(base, "1201-100500-ffff", now - 900, title="Ménage du paquet", cancelled=True)
    m = base / "tasks" / "meetings" / "r1201-100000-abcd"
    m.mkdir(parents=True)
    (m / "meeting.json").write_text(json.dumps({"id": "r1201-100000-abcd", "project": "delta", "machine": "pc2", "subject": "MaestroDesk",
                                                "state": "concluded", "created": stamp(now - 1500), "concluded": stamp(now - 1200),
                                                "turns": [{"n": 1}, {"n": 2}]}), encoding="utf-8")
    loops.write_text(json.dumps({"items": [
        {"id": "choix-a", "project": "alpha", "machine": "pc1", "question": "Lancer le merge maintenant ?", "status": "open", "asked_at": iso(now - 800)},
        {"id": "vieux", "project": "alpha", "question": "Normal maps", "status": "done", "date": time.strftime("%Y-%m-%d", time.localtime(y)),
         "answer": "non, diagnostic d'abord"}]}), encoding="utf-8")
    ev = base / "events"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / "events.jsonl").write_text("\n".join(json.dumps(x) for x in [
        {"at": iso(now - 700), "event": "fired", "id": "fiches-pc", "why": "tâche 1201-100300-dddd : question"},
        {"at": iso(now - 690), "sent": ["fiches-pc"], "text": "[événement] …"},
        {"at": iso(now - 600), "event": "error", "id": "quota-code", "why": "condition inconnue"}]) + "\n", encoding="utf-8")
    (base / "quota-history.jsonl").write_text("\n".join(json.dumps(x) for x in [
        {"at": now - 1800, "account": "Work", "five_hour": {"used": 0.5}, "seven_day": {"used": 0.85}},
        {"at": now - 900, "account": "Work", "five_hour": {"used": 0.6}, "seven_day": {"used": 0.91}},
        {"at": now - 300, "account": "Work", "five_hour": {"used": 0.62}, "seven_day": {"used": 0.92}}]) + "\n", encoding="utf-8")
    (root / ".dispatch").mkdir(parents=True, exist_ok=True)
    (root / ".dispatch" / "deploys.jsonl").write_text(json.dumps({"at": iso(now - 400), "groupes": ["web"], "commit": "abc1234", "branche": "main",
                                                                  "fichiers": ["web/app.py", "web/static/app.js"], "sauvegarde": "20261201-120000"}) + "\n", encoding="utf-8")
    (root / ".deployed.json").write_text(json.dumps({
        "web": {"commit": "abc1234", "at": iso(now - 400), "fichiers": ["web/app.py"], "sauvegarde": "20261201-120000"},
        "voice": {"commit": "fc57e60", "at": iso(y + 300), "fichiers": ["voice/stt.py"], "sauvegarde": "20261130-090000"}}), encoding="utf-8")
    b = root / "deploy-backup" / time.strftime("%Y%m%d-%H%M%S", time.localtime(y + 600))
    (b / "dispatch").mkdir(parents=True)
    (b / "dispatch" / "core.py").write_text("x")
    (b / "DEPLOY-INFO.json").write_text(json.dumps({"source": "778f8a5", "nouveaux": []}))
    (root / "deploy-backup" / "20261201-120000").mkdir(parents=True)  # already described by deploys.jsonl: no duplicate
    transcripts.mkdir(parents=True, exist_ok=True)
    lines = [
        {"type": "user", "timestamp": iso(now - 3500), "message": {"role": "user", "content": "Vas-y pour le merge maintenant (depuis : maison · téléphone)"}},
        {"type": "user", "timestamp": iso(now - 3400), "message": {"role": "user", "content": "<task-notification>fin</task-notification>"}},
        {"type": "user", "timestamp": iso(now - 3300), "message": {"role": "user", "content": "[événement] Message automatique"}},
        {"type": "user", "timestamp": iso(now - 3200), "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "x", "content": "ok"}]}},
        {"type": "user", "timestamp": iso(now - 3100), "message": {"role": "user", "content": [{"type": "text", "text": "[voice] Et le journal, il en est où ?"}]}},
        {"type": "assistant", "timestamp": iso(now - 3000), "message": {"role": "assistant", "content": [{"type": "text", "text": "Il avance."}]}},
    ]
    (transcripts / "s1.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")


def reply(f, mid, at, usage, model="claude-opus-5-6"):
    """One response of the Producer appended to a transcript, written twice like Claude Code does."""
    f.parent.mkdir(parents=True, exist_ok=True)
    row = json.dumps({"type": "assistant", "uuid": mid, "timestamp": iso(at),
                      "message": {"id": mid, "model": model, "usage": usage, "content": []}})
    with f.open("a", encoding="utf-8") as fh:
        fh.write(row + "\n" + row + "\n")


@unittest.skipIf(app is None, SKIP)
class TestJournalSources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.now = time.time()
        # pin "now" in the middle of the local day: the day before and the day stay distinct
        lt = time.localtime(cls.now)
        cls.now = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 14, 0, 0, 0, 0, -1))
        fill(app.dispatch.HOME, Path(os.environ["MAESTRO_TRANSCRIPTS"]), Path(os.environ["MAESTRO_OPEN_LOOPS"]), Path(os.environ["MAESTRO_DEPLOY_ROOT"]), cls.now)
        cls.day = time.strftime("%Y-%m-%d", time.localtime(cls.now))
        cls.yday = time.strftime("%Y-%m-%d", time.localtime(cls.now - DAY))

    def setUp(self):
        app.journal.EVENTS_TTL = 0
        self.J = app.journal_obj()

    def ev(self, day=None, k=None):
        r = self.J.get(day or self.day)
        return [e for e in r["events"] if k is None or e["k"] == k], r

    def test_demarrages_lus_dans_les_deux_langues(self):
        # maestro-voice startup line: "Dictée (" kept in journald from before, "Dictation (" written now
        pat = dict((n, p) for n, _, p in app.journal.STARTS)["maestro-voice"]
        for line in ("Dictée (parakeet, 4 threads) sur 0.0.0.0:8741", "Dictation (parakeet, 4 threads) on 0.0.0.0:8741",
                     "Parakeet (x)"):
            self.assertRegex(line, pat)

    def test_taches_etats_et_cout_de_session(self):
        tasks, _ = self.ev(k="task")
        by = {e["ref"]["task"]: e for e in tasks}
        self.assertEqual(by["1201-100100-bbbb"]["c"], 0.5, "coût cumulé de la session : celui du parent retiré")
        self.assertEqual(by["1201-100200-cccc"]["st"], "err")
        self.assertIn("Unity Editor", by["1201-100200-cccc"]["err"])
        self.assertEqual((by["1201-100300-dddd"]["st"], by["1201-100300-dddd"]["ans"]), ("ask", False))
        self.assertIn("Variante A ou C", by["1201-100300-dddd"]["q"])
        self.assertEqual(by["1201-100400-eeee"]["st"], "run")
        self.assertEqual(by["1201-100500-ffff"]["st"], "cx")
        self.assertEqual(by["1201-100300-dddd"]["t"], "Journal consolidé")
        old, _ = self.ev(self.yday, "task")
        self.assertEqual((old[0]["st"], old[0]["ans"], old[0]["c"]), ("ask", True, 2.0), "question de la veille répondue par sa suite")

    def test_chiffres_du_jour(self):
        _, r = self.ev()
        k = r["kpi"]
        self.assertEqual((k["tasks"], k["failed"], k["running"], k["deploys"], k["meetings"]), (5, 1, 1, 1, 1))
        self.assertEqual(k["waiting"], 2, "question non répondue + décision ouverte du registre")
        self.assertAlmostEqual(k["cost"], 1.75)

    def test_autres_sources(self):
        evs, r = self.ev()
        kinds = {e["k"] for e in evs}
        self.assertTrue({"meet", "dec", "evt", "quota", "deploy", "msg"} <= kinds, kinds)
        evt = [e for e in evs if e["k"] == "evt"]
        self.assertEqual(sorted(e["st"] for e in evt), ["err", "ok"], "fired + error ; les lignes « sent » ignorées")
        q = [e for e in evs if e["k"] == "quota"]
        self.assertEqual(len(q), 1, "seuil de 90 % franchi une fois (85 → 91), pas à chaque relevé")
        self.assertIn("91 %", q[0]["t"])
        meet = next(e for e in evs if e["k"] == "meet")
        self.assertEqual((meet["t"], meet["turns"], meet["ref"]), ("MaestroDesk", 2, {"meeting": "r1201-100000-abcd"}))
        self.assertEqual(r["sources"]["services"], {"n": 0, "off": True})

    def test_deploiements_sans_doublon(self):
        today = [e for e in self.ev(k="deploy")[0]]
        self.assertEqual(len(today), 1)
        self.assertEqual(today[0]["t"], "Déploiement web · abc1234")
        y = self.ev(self.yday, "deploy")[0]
        self.assertEqual(sorted(e["t"] for e in y), ["Déploiement dispatch · 778f8a5", "Déploiement voice · fc57e60"],
                         ".deployed.json et sauvegarde sans deploys.jsonl")

    def test_registre_date_sans_heure(self):
        dec = self.ev(self.yday, "dec")[0]
        self.assertEqual(len(dec), 1)
        self.assertTrue(dec[0]["nt"])
        self.assertEqual(dec[0]["st"], "ok")

    def test_messages_du_director(self):
        msgs = self.ev(k="msg")[0]
        self.assertEqual([m["t"] for m in sorted(msgs, key=lambda m: m["at"])], ["Vas-y pour le merge maintenant", "Et le journal, il en est où ?"])
        self.assertEqual(sorted(m["d"] for m in msgs), ["dicté", "maison · téléphone"])
        # appended to the transcript: read without rereading the start
        f = Path(os.environ["MAESTRO_TRANSCRIPTS"]) / "s1.jsonl"
        with f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "user", "timestamp": iso(self.now - 100), "message": {"role": "user", "content": "Merci"}}) + "\n")
        self.assertEqual(len(self.ev(k="msg")[0]), 3)
        self.assertEqual(self.J._tr[f][1], f.stat().st_size)

    def test_jours_et_recherche(self):
        r = self.J.get(self.day, "gpu")
        self.assertEqual([d["day"] for d in r["days"]][:2], [self.day, self.yday])
        self.assertEqual(sum(b[0] for b in r["days"][0]["spark"]), r["days"][0]["n"])
        self.assertEqual({e["ref"]["task"] for e in r["matches"]}, {"1201-100000-aaaa", "1201-100100-bbbb"}, "recherche sur tous les jours")
        self.assertEqual(self.J.get(self.day, "gpu suite")["matches"][0]["t"], "Mesure GPU suite", "tous les mots")
        self.assertEqual(self.J.get("pas-une-date")["day"], r["today"])

    def test_source_en_panne(self):
        J = app.journal_obj()
        old = J.meetings
        J.meetings = lambda: 1 / 0
        try:
            r = J.get(self.day)
        finally:
            J.meetings = old
        self.assertIn("ZeroDivisionError", r["sources"]["réunions"]["error"])
        self.assertTrue(any(e["k"] == "task" for e in r["events"]), "les autres sources restent")

    def test_bandeau_du_producer(self):
        folder = Path(os.environ["MAESTRO_TRANSCRIPTS"])
        usage = {"input_tokens": 1_000_000, "output_tokens": 100_000, "cache_read_input_tokens": 1_000_000,
                 "cache_creation_input_tokens": 200_000,
                 "cache_creation": {"ephemeral_5m_input_tokens": 100_000, "ephemeral_1h_input_tokens": 100_000}}
        reply(folder / "pu.jsonl", "pu-1", self.now - 60, usage, "claude-opus-5-6")
        reply(folder / "pu" / "subagents" / "agent-a.jsonl", "pu-2", self.now - 50, usage, "claude-sonnet-5-6")
        reply(folder / "S1.jsonl", "pu-3", self.now - 40, usage, "claude-opus-5-6")  # session of a task: its cost is a task's
        try:
            _, r = self.ev()
            band = r["producer"]
            self.assertTrue(band["ready"])
            x = band["days"][-1]
            # opus: 4 in + 2 out + 0.2 read + 0.5 (5 min) + 0.8 (1 h) = 7.5 $; sonnet: half of it
            self.assertEqual((x["day"], x["p"], x["t"], x["open"]), (self.day, 11.25, 1.75, True))
            self.assertEqual(x["share"], 87)
            self.assertEqual(r["kpi"]["cost"], 1.75, "le chiffre des tâches ne change pas")
            self.assertEqual(r["sources"]["producer_usage"]["n"], 3)
            self.assertNotIn("producer_usage", app.journal_obj()._all[2], "le cache des sources n'est pas modifié")
        finally:
            for f in ("pu.jsonl", "pu/subagents/agent-a.jsonl", "S1.jsonl"):
                (folder / f).unlink()

    def test_rechargement_a_chaud(self):
        first = app.journal_obj()
        self.assertIs(app.journal_obj(), first)
        src = Path(TMP.name) / "journal-copie.py"
        src.write_text("x")
        old = app.registry_view.JOURNAL_SRC
        app.registry_view.JOURNAL_SRC = src
        try:
            second = app.journal_obj()
            self.assertIsNot(second, first, "journal.py changé : nouvelle instance")
            self.assertIs(app.journal_obj(), second)
        finally:
            app.registry_view.JOURNAL_SRC = old


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestJournalNavigateur(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        t = Path(self.s.tmp.name)
        self.root = t / "root"
        self.s.env.update(MAESTRO_DEPLOY_ROOT=str(self.root), MAESTRO_JOURNALD="off")
        home = self.s.home
        (home / "tasks").mkdir(parents=True)
        (home / "config.json").write_text(json.dumps({
            "machines": {"pc1": {"host": "local", "shell": "posix", "claude": "true", "transport": "local", "place": "Work"}},
            "projects": {"alpha": {"machine": "pc1", "path": str(home), "notes": "", "permission_mode": "auto"}}}), encoding="utf-8")
        # "now" pinned at 14:00 as in TestJournalSources: just after midnight the events of the last hour are the day before's
        self.now = time.mktime((*time.localtime()[:3], 14, 0, 0, 0, 0, -1))
        fill(home, t / "transcripts", self.s.loops, self.root, self.now)
        # thirteen earlier days of the Producer and of one task each, none for the eleventh day back; today 11.20 $ of output
        for back in range(13, -1, -1):
            if back == 11:
                continue
            out = 560_000 if not back else 60_000 + 9_000 * (back % 5)
            reply(t / "transcripts" / "pu.jsonl", f"d{back}", self.now - back * DAY - 30, {"output_tokens": out})
            if back > 1:
                make_task(home, f"1100-1000{back:02d}-pu", self.now - back * DAY, cost=18.0 + 6 * (back % 4), title=f"Lot {back}")
        make_task(home, "1100-110000-gros", self.now - 1100, cost=31.75, title="Gros lot")
        self.s.start()
        self.profs, self.brs = [], []

    def tearDown(self):
        for b in self.brs:
            b.close()
        for p in self.profs:
            p.cleanup()
        self.s.close()

    def browser(self, w=1600, h=1000, mobile=False, theme=None):
        p = tempfile.TemporaryDirectory(prefix="journal-cdp-")
        b = tl.Cdp(p.name)
        self.profs.append(p)
        self.brs.append(b)
        b.screen(w, h, mobile)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''", 20)
        b.wait("typeof D !== 'undefined' && !!D && !document.getElementById('jr-btn').hidden", 20)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")
        if theme:
            b.js(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        return b

    def shot(self, b, name):
        if td.SHOTS:
            time.sleep(1.5)
            Path(td.SHOTS, name).write_bytes(base64.b64decode(b.page("Page.captureScreenshot", format="png")["data"]))

    def click(self, b, sel):
        r = b.js(f"""(() => {{ const e = document.querySelector({json.dumps(sel)}); if (!e) return null; e.scrollIntoView({{block: 'nearest'}});
          const r = e.getBoundingClientRect(), x = r.x + Math.min(r.width / 2, 30), y = r.y + r.height / 2;
          const hit = document.elementFromPoint(x, y); return [x, y, !!hit && e.contains(hit)]; }})()""")
        self.assertIsNotNone(r, sel)
        self.assertTrue(r[2], f"{sel} recouvert")
        for t in ("mouseMoved", "mousePressed", "mouseReleased"):
            b.page("Input.dispatchMouseEvent", type=t, x=r[0], y=r[1], button="left", buttons=1 if t == "mousePressed" else 0, clickCount=1)
        time.sleep(0.4)

    def test_fenetre_journal(self):
        b = self.browser(theme="dark")
        b.js("fit(rectOf('console'), 0.9, true)")
        time.sleep(0.8)
        self.click(b, "#jr-btn")
        b.wait("!!document.querySelector('[data-obj=\"jr\"] .jr-kpi')")
        b.js("centerOn('jr')")
        time.sleep(0.8)
        jw = '[data-obj="jr"]'
        kpis = b.js(f"[...document.querySelectorAll('{jw} .jr-kpi b')].map((x) => x.textContent)")
        self.assertEqual([k.split(" ")[0] for k in kpis[:4]], ["6", "1", "2", "1"])
        self.assertEqual(kpis[0], "6 · 1 en cours")
        groups = b.js(f"[...document.querySelectorAll('{jw} .jr-gn')].map((x) => x.textContent)")
        self.assertIn("alpha", groups)
        self.assertEqual(set(groups[-2:]), {"Conversation", "Système"}, "conversation et système après les projets")
        self.assertEqual(b.js(f"document.querySelectorAll('{jw} .jr-day').length"), 13)
        # band: fourteen columns, share of the day under each, today selected and said to be in progress
        b.wait(f"document.querySelectorAll('{jw} .jr-pu-c').length === 14")
        shares = b.js(f"[...document.querySelectorAll('{jw} .jr-pu-c b')].map((x) => x.textContent)")
        self.assertEqual(shares[13 - 11], "—", "jour sans dépense")
        self.assertEqual(shares[-1], "25", "11,20 $ du Producer contre 33,50 $ de tâches")
        head = b.js(f"document.querySelector('{jw} .jr-pu-h').textContent")
        self.assertIn("≈ 11,20 $", head)
        self.assertIn("25 % du total, d’habitude", head)
        self.assertIn("surestimée", b.js(f"document.querySelector('{jw} .jr-pu-note').textContent"))
        self.shot(b, "journal-sombre.png")
        # "Questions" chip: tasks with a question + registry decisions
        self.click(b, f'{jw} [data-jr-ft="ask"]')
        self.assertEqual(sorted(b.js(f"[...document.querySelectorAll('{jw} .jr-row .jr-tt')].map((x) => x.textContent)")),
                         ["Journal consolidé", "Lancer le merge maintenant ?"])
        self.assertEqual(b.js("wins.jr.ft"), "ask", "filtre gardé dans la disposition")
        self.click(b, f'{jw} [data-jr-ft="all"]')
        # groupement par machine
        b.js(f"{{ const s = document.querySelector('{jw} .jr-grp'); s.value = 'm'; s.dispatchEvent(new Event('change', {{bubbles: true}})); }}")
        b.wait(f"[...document.querySelectorAll('{jw} .jr-gn')].some((x) => x.textContent === 'pc-render')")
        b.js(f"{{ const s = document.querySelector('{jw} .jr-grp'); s.value = 'p'; s.dispatchEvent(new Event('change', {{bubbles: true}})); }}")
        # a column selects its day; a machine filter hides the band (its figures are of the whole day)
        self.click(b, f'{jw} .jr-pu-c:nth-child(12)')
        b.wait(f"(document.querySelector('{jw} .jr-pu-c.on span:last-child')?.textContent) === String(new Date(Date.now() - 2 * 864e5).getDate())")
        self.assertIsNone(b.js(f"document.querySelector('{jw} .jr-pu-note')"), "jour fini : rien à signaler")
        b.js(f"{{ const s = document.querySelector('{jw} .jr-mach'); s.value = 'pc1'; s.dispatchEvent(new Event('change', {{bubbles: true}})); }}")
        b.wait(f"!document.querySelector('{jw} .jr-pu')")
        b.js(f"{{ const s = document.querySelector('{jw} .jr-mach'); s.value = ''; s.dispatchEvent(new Event('change', {{bubbles: true}})); }}")
        self.click(b, f'{jw} .jr-pu-c:nth-child(14)')
        b.wait(f"document.querySelector('{jw} .jr-sub').textContent.startsWith('Aujourd')")
        # veille
        self.click(b, f'{jw} .jr-day:nth-child(2)')
        b.wait(f"document.querySelector('{jw} .jr-sub').textContent.startsWith('Hier')")
        self.assertTrue(b.js(f"[...document.querySelectorAll('{jw} .jr-tt')].some((x) => x.textContent === 'Mesure GPU')"))
        # search across all days
        b.js(f"{{ const q = document.querySelector('{jw} .jr-q'); q.focus(); q.value = 'gpu'; q.dispatchEvent(new Event('input', {{bubbles: true}})); }}")
        b.wait(f"(document.querySelector('{jw} .jr-qh')?.textContent || '').startsWith('2 résultats')")
        # click on a task row -> task window
        self.click(b, f'{jw} .jr-row[data-open-task="1201-100100-bbbb"]')
        b.wait("!!document.querySelector('[data-obj=\"t:1201-100100-bbbb\"]')")
        # copy: text of the view
        self.assertIn("Mesure GPU suite", b.js("jrText()"))
        self.assertEqual(b.js("window.__errs"), [])

    def test_captures_du_bandeau(self):
        if not td.SHOTS:
            self.skipTest("captures only (MAESTRO_SHOTS)")
        for name, w, h, mobile, theme in (("clair", 1600, 1000, False, "light"), ("sombre", 1600, 1000, False, "dark"),
                                          ("tel-clair", 390, 844, True, "light"), ("tel-sombre", 390, 844, True, "dark")):
            b = self.browser(w, h, mobile, theme)
            b.js("openJrWin()")
            b.wait("document.querySelectorAll('.jr-pu-c').length === 14")
            if not mobile:
                b.js("V.z = 1; centerOn('jr')")
            self.shot(b, f"bandeau-{name}.png")

    def test_rechargement_et_clair(self):
        b = self.browser(theme="light")
        b.js("openJrWin()")
        b.wait("!!document.querySelector('[data-obj=\"jr\"] .jr-kpi')")
        b.js("wins.jr.grp = 'h'; save(); centerOn('jr')")
        time.sleep(1)
        self.shot(b, "journal-clair.png")
        b.goto(self.s.base + "/")
        b.wait("!!document.querySelector('[data-obj=\"jr\"] .jr-flat .jr-row')", 20)
        self.assertEqual(b.js("wins.jr.grp"), "h", "fenêtre et groupement rouverts au rechargement")

    def test_telephone(self):
        b = self.browser(390, 844, mobile=True)
        self.click(b, "#ph-menu-btn")
        b.wait("!!document.querySelector('#ph-menu-in [data-ph=\"jr\"]')")
        self.click(b, '#ph-menu-in [data-ph="jr"]')
        b.wait("!document.getElementById('ph-sheet').hidden && !!document.querySelector('#ph-body .jr-kpi')")
        self.assertEqual(b.js("document.getElementById('ph-title').textContent"), "Journal")
        w = b.js("document.querySelector('#ph-body .jwin').getBoundingClientRect().width")
        self.assertLessEqual(w, 390)
        self.assertLessEqual(b.js("document.querySelector('#ph-body .jr-main').scrollWidth - document.querySelector('#ph-body .jr-main').clientWidth"), 1,
                             "pas de défilement horizontal")
        b.wait("document.querySelectorAll('#ph-body .jr-pu-c').length === 14")
        cut = "[...document.querySelectorAll('#ph-body %s')].filter((x) => x.scrollWidth > x.clientWidth).map((x) => x.textContent)"
        self.assertEqual(b.js(cut % ".jr-kpi.cost b"), [], "montant à deux chiffres lu en entier")
        self.assertEqual(b.js(cut % ".jr-pu-c"), [], "parts lisibles sous les colonnes")
        self.shot(b, "journal-telephone.png")
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
