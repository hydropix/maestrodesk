"""Protocol markers in both languages, default language en, adjustable titles (lot 12a, docs/i18n.md).

- Every reader of a marker (dispatch/core.py, web/files.py, web/uploads.py, web/app.py, dispatch/events.py, the voice
  module, the SessionStart hook, the desk's JavaScript) accepts the French and the English form, whatever `lang`;
  writers use the form of `lang` (table MARKERS of dispatch/i18n.py).
- Without MAESTRO_LANG nor instance config, the engine speaks English (worker prompt, messages, desk page).
- `user_title` / `assistant_title` replace "Director" / "Producer" in every engine and desk text.
The engine runs in subprocesses (module constants follow the environment): Linux (core.py needs fcntl) and the venv
of dispatch (web/app.py). The desk check runs i18n.js and the regexes of app.js in node, when present.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_marqueurs"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from desk_src import desk_js  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DISPATCH = ROOT / "dispatch"
LINUX = sys.platform.startswith("linux")
NODE = shutil.which("node")
ENV_DROP = ("MAESTRO_LANG", "MAESTRO_WORKER_LANG", "MAESTRO_USER_TITLE", "MAESTRO_ASSISTANT_TITLE",
            "MAESTRO_USER_ALIASES", "MAESTRO_INSTANCE", "MAESTRO_I18N", "MAESTRO_PROMPTS")


def load_i18n():
    sys.path.insert(0, str(DISPATCH))
    spec = importlib.util.spec_from_file_location("i18n_marqueurs", DISPATCH / "i18n.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


I18N = load_i18n()
FR = json.loads((ROOT / "i18n" / "fr.json").read_text(encoding="utf-8"))
EN = json.loads((ROOT / "i18n" / "en.json").read_text(encoding="utf-8"))
# Markers whose forms cannot occur by chance in a text (brackets, colon, capitals)
DISTINCT = ("file", "wait", "resume", "done", "meeting", "event", "handoff", "attachment", "where", "corrections")


def engine(code, **env):
    """Runs `code` with dispatch/ and web/ importable, in a temporary DISPATCH_HOME and an empty instance; returns the
    JSON printed by `out(...)`. env: extra variables (None = unset)."""
    tmp = tempfile.mkdtemp(prefix="marqueurs-")
    try:
        base = {k: v for k, v in os.environ.items() if k not in ENV_DROP}
        base.update({"DISPATCH_HOME": tmp + "/dispatch", "MAESTRO_INSTANCE": tmp + "/inst", "MAESTRO_I18N_STRICT": "1",
                     "MAESTRO_TRANSCRIPTS": tmp + "/transcripts", "DISPATCH_CODE": str(DISPATCH),
                     "MAESTRO_RESET_STATE": tmp + "/web/reset.json", "MAESTRO_HANDOFF": tmp + "/handoff.md",
                     "MAESTRO_LAYOUT_FILE": tmp + "/web/layout.json", "MAESTRO_PRESENCE_FILE": tmp + "/web/presence.json",
                     "MAESTRO_OPEN_LOOPS": tmp + "/open-loops.json", "MAESTRO_TEST_TMP": tmp})
        for k, v in env.items():
            if v is None:
                base.pop(k, None)
            else:
                base[k] = v
        Path(tmp, "inst").mkdir()
        head = ("import json, os, sys\nsys.path[:0] = [%r, %r]\nRES = {}\n"
                "def out(k, v):\n    RES[k] = v\n") % (str(DISPATCH), str(ROOT / "web"))
        r = subprocess.run([sys.executable, "-c", head + textwrap.dedent(code) + "\nprint(json.dumps(RES))\n"],
                           env=base, capture_output=True, text=True, timeout=120, cwd=tmp)
        if r.returncode:
            raise AssertionError(r.stderr[-3000:])
        return json.loads(r.stdout.strip().splitlines()[-1])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class Table(unittest.TestCase):
    """dispatch/i18n.py MARKERS: forms, regexes, writers per language; catalogues and prompts use their language."""

    def test_formes_et_regex(self):
        for name, forms in I18N.MARKERS.items():
            self.assertEqual(set(forms), {"fr", "en"}, name)
            rx = re.compile(I18N.alt(name))
            for lg, v in forms.items():
                f = I18N.with_persona(v).split("{0}")[0]
                self.assertTrue(rx.match(f), (name, lg, f))
                self.assertIn(f, I18N.forms(name))

    def test_ecriture_selon_la_langue(self):
        for lg, want in (("fr", ("FICHIER:", "ATTENTE:", "REPRISE:", "[c'est fait]", "[réunion conclue]", "[événement]",
                                 "[nettoyage de session]", "[pièce jointe : /x]", "(depuis : PC a)")),
                         ("en", ("FILE:", "WAIT:", "RESUME:", "[done]", "[meeting concluded]", "[event]",
                                 "[session cleanup]", "[attachment: /x]", "(from: PC a)"))):
            got = (I18N.marker("file", lg=lg), I18N.marker("wait", lg=lg), I18N.marker("resume", lg=lg),
                   I18N.marker("done", lg=lg), I18N.marker("meeting", lg=lg), I18N.marker("event", lg=lg),
                   I18N.marker("handoff", lg=lg), I18N.marker("attachment", "/x", lg=lg),
                   I18N.marker("where", "PC a", lg=lg))
            self.assertEqual(got, want)

    def test_fichier_toute_casse_file_en_capitales(self):
        rx = re.compile(r"^" + I18N.alt("file", word=True) + r":")
        for ok in ("FICHIER:", "Fichier:", "fichier:", "FILE:"):
            self.assertTrue(rx.match(ok), ok)
        for no in ("File:", "file:", "Files:"):
            self.assertFalse(rx.match(no), no)

    def test_catalogues_dans_leur_langue(self):
        # a catalogue text that carries a marker carries the form of its own language
        for cat, lg in ((FR, "fr"), (EN, "en")):
            other = "en" if lg == "fr" else "fr"
            for name in DISTINCT:
                theirs = I18N.with_persona(I18N.MARKERS[name][other]).split("{0}")[0]
                mine = I18N.with_persona(I18N.MARKERS[name][lg]).split("{0}")[0]
                if theirs == mine:
                    continue
                bad = [k for k, v in cat.items() if theirs in I18N.with_persona(v)]
                self.assertEqual(bad, [], f"{lg}.json: {theirs!r}")
        self.assertIn("[meeting concluded]", EN["core.reunion_conclue_reunion_pc_fichier"])
        self.assertIn("\nFILE: {5}", EN["core.reunion_conclue_reunion_pc_fichier"])
        self.assertTrue(EN["ui.decision_en_attente"].startswith("Pending decision"))

    def test_prompts_dans_leur_langue(self):
        en = (ROOT / "prompts/worker/en.md").read_text(encoding="utf-8") + (ROOT / "prompts/producer.md").read_text(encoding="utf-8")
        for f in ("FICHIER:", "ATTENTE:", "REPRISE:", "[c'est fait]", "[réunion conclue]", "[événement]",
                  "[nettoyage de session]", "(depuis : ", "[corrections : ", "· analyse]", "· correctif]"):
            self.assertNotIn(f, en)
        for f in ("FILE:", "WAIT:", "RESUME:", "[done]", "[meeting concluded]", "[event]", "[session cleanup]",
                  "· analysis]", "· fix]"):
            self.assertIn(f, en)
        fr = (ROOT / "prompts/worker/fr.md").read_text(encoding="utf-8")
        for f in ("FICHIER:", "ATTENTE:", "REPRISE:", "[c'est fait]"):
            self.assertIn(f, fr)
        for f in ("FILE:", "WAIT:", "RESUME:", "[done]"):
            self.assertNotIn(f, fr)


READERS = r"""
import core, files, uploads, i18n
tmp = os.environ["MAESTRO_TEST_TMP"]
for lg, (F, W, R, D) in {"fr": ("FICHIER:", "ATTENTE:", "REPRISE:", "[c'est fait]"),
                         "en": ("FILE:", "WAIT:", "RESUME:", "[done]")}.items():
    out("question_" + lg, core.question_of(f"Done.\nQUESTION: Which one?\nA: x\n{F} /tmp/a.png"))
    out("bold_question_" + lg, core.question_of(f"**QUESTION:** Which one?\n- **{F}** /tmp/a.png"))
    b = core._block_marks(f"Report\n**{W}** Unplug the headset", None, 1.0)
    out("block_" + lg, b and b["action"])
    out("resume_" + lg, core._block_marks(f"{W} Unplug\n{R} unplugged", None, 1.0))
    d = core.TASKS / ("t-" + lg)
    d.mkdir(parents=True)
    ev = {"type": "assistant", "message": {"content": [{"type": "text", "text": f"{W} Close Unity"}]}}
    (d / "out.json").write_text(json.dumps(ev) + "\n", encoding="utf-8")
    first = core.blocked_of(d, "running")
    out("scan_" + lg, first and first["action"])
    (d / "slips.jsonl").write_text(json.dumps({"id": "s", "at": first["since"] + 1, "by": "x",
                                               "text": D + " The user did it."}) + "\n", encoding="utf-8")
    out("done_" + lg, core.blocked_of(d, "running"))
    out("files_" + lg, [f["path"] for f in files.extract(f"{F} /tmp/a.png\n- **{F}** `/tmp/b.pdf`")])
    out("upload_" + lg, uploads.LINE.findall(i18n.marker("attachment", "/u/2026-12-12/a.png", lg=lg) + "\nhello"))
out("files_case", [f["path"] for f in files.extract("fichier: /tmp/c.png\nFile: /tmp/d.png\nFichier : /tmp/e.png")])
out("written", [i18n.marker(n) for n in ("file", "wait", "done", "event", "handoff", "meeting")])
"""

APP = r"""
import app, events, i18n
from pathlib import Path
tmp = os.environ["MAESTRO_TEST_TMP"]
out("tags", [app.HANDOFF_TAG, events.TAG, app.DIRECT_SUFFIX])
for lg in ("fr", "en"):
    tr = app.Transcript()
    for n, name in enumerate(("event", "meeting", "handoff")):
        tr._add({"type": "user", "uuid": f"{lg}{n}", "timestamp": "2026-12-12T10:00:00Z",
                 "message": {"role": "user", "content": i18n.marker(name, lg=lg) + " r1212-101010-abcd text"}})
    tr._add({"type": "user", "uuid": lg + "u", "timestamp": "2026-12-12T10:01:00Z",
             "message": {"role": "user", "content": "real message " + i18n.marker("where", "PC a", lg=lg)}})
    out("kinds_" + lg, [it["k"] for it in tr.items])
    out("event_text_" + lg, tr.items[0].get("text"))
    out("unpaste_" + lg, [app.unpaste("hi " + i18n.marker("where", "PC a", lg=lg)),
                           app.unpaste("hi " + i18n.marker("corrections", "x", lg=lg))])
    out("journal_" + lg, [app.journal_director({"type": "user", "message": {"role": "user", "content": t}})
                          for t in (i18n.marker("event", lg=lg) + " x", i18n.marker("handoff", lg=lg) + " x",
                                    i18n.marker("meeting", lg=lg) + " x", "hello " + i18n.marker("where", "PC a", lg=lg))])
    out("human_" + lg, [events._human_text({"type": "user", "message": {"role": "user", "content": t}})
                        for t in (i18n.marker("event", lg=lg) + " x", i18n.marker("handoff", lg=lg) + " x", "hello")])
    d = Path(tmp) / ("direct-" + lg)
    d.mkdir()
    (d / "prompt.txt").write_text("# Shadows" + i18n.marker("direct", lg=lg) + "\n\nlook", encoding="utf-8")
    out("title_" + lg, app.task_title(d, {"task_id": "direct-" + lg}))
    out("has_upload_" + lg, any(f in i18n.marker("attachment", "/x", lg=lg) for f in i18n.forms("attachment")))
"""


@unittest.skipUnless(LINUX, "core.py needs fcntl (Linux)")
class Readers(unittest.TestCase):
    """Each reader gets each marker in both languages, with `lang` fr and en."""

    def test_dispatch_et_fichiers(self):
        for lang in ("fr", "en"):
            r = engine(READERS, MAESTRO_LANG=lang)
            for lg in ("fr", "en"):
                self.assertEqual(r["question_" + lg], "Which one?\nA: x", (lang, lg))
                self.assertEqual(r["bold_question_" + lg], "Which one?", (lang, lg))
                self.assertEqual(r["block_" + lg], "Unplug the headset", (lang, lg))
                self.assertIsNone(r["resume_" + lg], (lang, lg))
                self.assertEqual(r["scan_" + lg], "Close Unity", (lang, lg))
                self.assertIsNone(r["done_" + lg], (lang, lg))
                self.assertEqual(r["files_" + lg], ["/tmp/a.png", "/tmp/b.pdf"], (lang, lg))
                self.assertEqual(r["upload_" + lg], ["/u/2026-12-12/a.png"], (lang, lg))
            self.assertEqual(r["files_case"], ["/tmp/c.png", "/tmp/e.png"], lang)  # FICHIER any case, FILE capitals only
            want = (["FICHIER:", "ATTENTE:", "[c'est fait]", "[événement]", "[nettoyage de session]", "[réunion conclue]"]
                    if lang == "fr" else ["FILE:", "WAIT:", "[done]", "[event]", "[session cleanup]", "[meeting concluded]"])
            self.assertEqual(r["written"], want)

    def test_bureau_et_evenements(self):
        for lang in ("fr", "en"):
            r = engine(APP, MAESTRO_LANG=lang)
            self.assertEqual(r["tags"], ["[nettoyage de session]", "[événement]", " (message direct du Director)"] if lang == "fr"
                             else ["[session cleanup]", "[event]", " (direct message from the Director)"])
            for lg in ("fr", "en"):
                self.assertEqual(r["kinds_" + lg], ["event", "meeting", "handoff", "user"], (lang, lg))
                self.assertEqual(r["event_text_" + lg], "r1212-101010-abcd text", (lang, lg))
                self.assertEqual(r["unpaste_" + lg], ["hi", "hi"], (lang, lg))
                self.assertEqual(r["journal_" + lg], [[], [], [], [["hello", "PC a"]]], (lang, lg))
                self.assertEqual(r["human_" + lg], [None, None, "hello"], (lang, lg))
                self.assertEqual(r["title_" + lg], "Shadows", (lang, lg))
                self.assertTrue(r["has_upload_" + lg], (lang, lg))

    def test_dictee(self):
        code = r"""
import importlib.util
spec = importlib.util.spec_from_file_location("dictee_m", %r)
dictee = importlib.util.module_from_spec(spec); spec.loader.exec_module(dictee)
out("note", dictee.note("open Claude Code now", [{"de": "Cloud Code", "vers": "Claude Code"}]))
out("strip", [dictee.FIX_NOTE.sub("", "text [corrections : « a » → « b »]"), dictee.FIX_NOTE.sub("", 'text [corrections: "a" → "b"]')])
""" % str(ROOT / "modules/voice/dictee.py")
        fr, en = engine(code, MAESTRO_LANG="fr"), engine(code, MAESTRO_LANG="en")
        self.assertEqual(fr["note"], "[corrections : « Cloud Code » → « Claude Code »]")
        self.assertEqual(en["note"], '[corrections: "Cloud Code" → "Claude Code"]')
        self.assertEqual(fr["strip"], ["text", "text"])
        self.assertEqual(en["strip"], ["text", "text"])


@unittest.skipUnless(LINUX, "the hook runs sh and python3")
class Hook(unittest.TestCase):
    """SessionStart hook (open-loops.sh): tags of both languages are never listed as messages of the user."""

    def test_messages_hors_balises(self):
        tags = ["[event] a", "[événement] b", "[session cleanup] c", "[nettoyage de session] d", "[meeting concluded] e",
                "[réunion conclue] f", "a real message"]
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / "open-loops.json").write_text(json.dumps({"items": []}), encoding="utf-8")
            tr = d / "transcripts"
            tr.mkdir()
            (tr / "old.jsonl").write_text("\n".join(json.dumps({"type": "user", "timestamp": f"2026-12-12T10:{k:02d}:00Z",
                                                                "message": {"role": "user", "content": m}})
                                                    for k, m in enumerate(tags)) + "\n", encoding="utf-8")
            os.utime(tr / "old.jsonl", (time.time() - 60, time.time() - 60))
            (tr / "new.jsonl").write_text("", encoding="utf-8")
            (d / "dh").mkdir()
            env = {k: v for k, v in os.environ.items() if k not in ENV_DROP}
            env.update({"CLAUDE_PROJECT_DIR": str(d), "HOME": str(d), "DISPATCH_HOME": str(d / "dh"),
                        "MAESTRO_DISPATCH_DIR": str(DISPATCH), "MAESTRO_INSTANCE": str(d / "inst"),
                        "MAESTRO_USER_TITLE": "Alice"})
            hook = {"source": "clear", "session_id": "new", "transcript_path": str(tr / "new.jsonl")}
            r = subprocess.run(["sh", str(ROOT / "maestro/.claude/hooks/open-loops.sh")], input=json.dumps(hook),
                               capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("a real message", r.stdout)
        for m in tags[:-1]:
            self.assertNotIn(m, r.stdout)
        self.assertIn("The Alice's last messages", r.stdout)  # persona (user_title)
        self.assertNotIn("Director", r.stdout)


@unittest.skipUnless(LINUX, "core.py needs fcntl (Linux)")
class DefaultEnglish(unittest.TestCase):
    """No MAESTRO_LANG, empty instance: worker prompt, engine messages and the desk page in English."""

    def test_moteur(self):
        r = engine(r"""
import settings, i18n, core
out("lang", [settings.get("lang"), i18n.lang()])
out("brief", core.WORKER_BRIEF)
try:
    core.task_dir("zzz")
except ValueError as e:
    out("msg", str(e))
""")
        self.assertEqual(r["lang"], ["en", "en"])
        self.assertEqual(r["msg"], "Unknown task: zzz")
        for f in ("FILE:", "WAIT:", "RESUME:", "[done]", "QUESTION:"):
            self.assertIn(f, r["brief"])
        for f in ("FICHIER", "ATTENTE", "REPRISE", "[c'est fait]", "Tâche"):
            self.assertNotIn(f, r["brief"])

    def test_bureau(self):
        r = engine(r"""
import app, events
page = app.render_page("index.html").decode()
js = app.render_page("i18n.js").decode()
out("html_lang", page[:300])
out("h1", page.count("<h1>PRODUCER</h1>"))
out("data", json.loads(js.split("const DATA = ", 1)[1].split(" || {", 1)[0]))
out("tags", [app.HANDOFF_TAG, events.TAG, app.handoff_prompt("why", "/h.md")[:120]])
""")
        self.assertIn('<html lang="en"', r["html_lang"])
        self.assertEqual(r["h1"], 1)
        data = r["data"]
        self.assertEqual((data["lang"], data["locale"]), ("en", "en-GB"))
        self.assertEqual(data["markers"]["attachment"]["w"], "[attachment: ")
        self.assertEqual(data["markers"]["attachment"]["end"], "]")
        self.assertEqual(data["markers"]["done"]["w"], "[done]")
        self.assertEqual(data["texts"]["html.parler_au_producer"], "Talk to the Producer")
        self.assertEqual(r["tags"][:2], ["[session cleanup]", "[event]"])
        self.assertTrue(r["tags"][2].startswith("[session cleanup] Automatic message from the desk, not from the Director"))

    def test_textes_du_producer_en_anglais(self):
        """Texts pasted into the Producer's session that only it reads: English whatever `lang`, markers in `lang`."""
        for lang in ("fr", "en"):
            r = engine(r"""
import app, events, core, i18n
out("handoff", app.handoff_prompt("why", "/h.md"))
out("event", events.maestro_message([{"id": "x1", "kind": k, "why": "w", "question": "q"}
                                     for k in ("fired", "expired", "error", "dropped")]))
out("meeting", core.meeting_notice({"project": "p", "subject": "s", "id": "r1", "machine": "m", "plan": "/p.md"}))
out("ui", i18n.t("evt.fais_l_action_ou_pose_la"))
""", MAESTRO_LANG=lang)
            tag, ev = ("[nettoyage de session]", "[événement]") if lang == "fr" else ("[session cleanup]", "[event]")
            self.assertTrue(r["handoff"].startswith(tag + " Automatic message from the desk, not from the Director"), lang)
            self.assertIn("in English", r["handoff"])
            self.assertNotIn("français", r["handoff"])
            self.assertTrue(r["event"].startswith(ev + " Automatic message from the maestro-events observer"), lang)
            for w in ("condition met", "deadline passed", "unreadable condition", "awaited action abandoned",
                      "An awaited action was abandoned", "Do the action"):
                self.assertIn(w, r["event"], lang)
            self.assertEqual(r["meeting"], "[meeting concluded] p — s (meeting r1, PC m)\nFILE: /p.md")
            # the rest of the engine keeps the language of the setting
            self.assertEqual(r["ui"].startswith("Fais l'action"), lang == "fr")


@unittest.skipUnless(LINUX, "core.py needs fcntl (Linux)")
class Titles(unittest.TestCase):
    """user_title / assistant_title in every text: no "Director" / "Producer" left, capitals for the console title."""

    CODE = r"""
import app, i18n, core
keys = [k for k in i18n.catalogue("fr")]
texts = {k: i18n.t(k, *(["x"] * 12)) for k in keys}
out("left", sorted(k for k, v in texts.items() if re.search(r"\{(user|assistant|USER|ASSISTANT)\}|\bDirector\b|\bProducer\b|PRODUCER", v)))
out("talk", i18n.t("html.parler_au_producer"))
page = app.render_page("index.html").decode()
out("h1", re.findall(r"<h1>([^<]*)</h1>", page))
out("page_left", bool(re.search(r"\bDirector\b|\bProducer\b|PRODUCER", page)))
js = app.render_page("i18n.js").decode()
out("js_left", bool(re.search(r"\{(user|assistant)\}|\bDirector\b|\bProducer\b|PRODUCER", js)))
out("direct", app.DIRECT_SUFFIX)
out("slip_by", core._P("slip_by_default"))
out("handoff", app.handoff_prompt("x", "/p"))
"""

    def test_titres(self):
        for lang, talk in (("en", "Talk to the Chef"), ("fr", "Parler au Chef")):
            r = engine("import re\n" + self.CODE, MAESTRO_LANG=lang, MAESTRO_USER_TITLE="Alice", MAESTRO_ASSISTANT_TITLE="Chef")
            self.assertEqual(r["left"], [], lang)
            self.assertEqual(r["talk"], talk)
            self.assertEqual(r["h1"], ["CHEF"])
            self.assertFalse(r["page_left"], lang)
            self.assertFalse(r["js_left"], lang)
            self.assertIn("Alice", r["direct"])
            self.assertIn("Chef", r["slip_by"])

    def test_titres_par_defaut(self):
        r = engine("import re\n" + self.CODE, MAESTRO_LANG="fr")
        self.assertEqual(r["talk"], "Parler au Producer")
        self.assertEqual(r["h1"], ["PRODUCER"])
        self.assertEqual(r["direct"], " (message direct du Director)")
        self.assertEqual(r["slip_by"], "le Producer")
        # handoff instruction: read by the Producer only, English whatever `lang` (i18n.PRODUCER_LANG), marker in `lang`
        pers = {"user": "Director", "assistant": "Producer", "USER": "DIRECTOR", "ASSISTANT": "PRODUCER"}
        self.assertEqual(r["handoff"], I18N.fill(EN["srv.consigne_de_passation"], ("[nettoyage de session]", "x", "/p"), pers=pers))


@unittest.skipUnless(LINUX and NODE, "node absent (or not Linux)")
class Desk(unittest.TestCase):
    """i18n.js as served (markers of the page) and the reader regexes of app.js, run in node, both languages."""

    def test_regex_du_bureau(self):
        app_js = desk_js()
        lines = [re.search(rf"^const {n} = .*$", app_js, re.M).group(0) for n in ("PIECE_LINE", "FILE_LINE")]
        for lang in ("fr", "en"):
            js = engine('import app\nout("js", app.render_page("i18n.js").decode())', MAESTRO_LANG=lang)["js"]
            probe = js + "\n" + "\n".join(lines) + r"""
const res = {
  pieces: ['[pièce jointe : /u/a.png]', '[attachment: /u/b.png]', 'hello'].map((t) => [...t.matchAll(PIECE_LINE)].map((m) => m[1])),
  report: "Done.\n**FICHIER:** /a.png\nFILE: /b.png\n- fichier : /c.png\nFile: kept\nend".replace(FILE_LINE, '').trim(),
  tagged: "FILE A: /a.png | day\n**FICHIER planche ABC:** /b.png\nFILE before: /c\nFICHIER après : /d\nFichier a : kept\nFILE Z: kept".replace(FILE_LINE, '').trim(),
  done: i18n.marker('done'), att: i18n.marker('attachment', '/x'),
};
console.log(JSON.stringify(res));
"""
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
                f.write(probe)
            try:
                r = subprocess.run([NODE, f.name], capture_output=True, text=True, timeout=60)
            finally:
                os.unlink(f.name)
            self.assertEqual(r.returncode, 0, r.stderr)
            res = json.loads(r.stdout)
            self.assertEqual(res["pieces"], [["/u/a.png"], ["/u/b.png"], []], lang)
            self.assertEqual(res["report"], "Done.\n\n\n\nFile: kept\nend", lang)
            self.assertEqual(res["tagged"], "Fichier a : kept\nFILE Z: kept", lang)
            self.assertEqual(res["done"], "[c'est fait]" if lang == "fr" else "[done]")
            self.assertEqual(res["att"], "[pièce jointe : /x]" if lang == "fr" else "[attachment: /x]")


if __name__ == "__main__":
    unittest.main()
