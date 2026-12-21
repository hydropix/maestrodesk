"""Desk layout kept on the host (web/layout.py, /api/layout, web/static/layout.js).
- Store: read, atomic write, classes, limits (no dependency).
- API: app.py launched on a test port (dispatch venv, skipped if missing).
- layout.js: server choice / migration / local fallback, view adaptation, batched sends - in
  headless Chromium (temporary profile), skipped without Chromium.
- End to end: real desk in Chromium driven by CDP (--remote-debugging-pipe): migration,
  server is authoritative, other screen size, separate phone.
Run: python3 -m unittest discover tests
"""
import importlib.util
import json
import os
import shutil
import socket
import sys
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wait_desk import wait_desk  # noqa: E402  (401/403: isolation absente)

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("layout_under_test", ROOT / "web" / "layout.py")
layout = importlib.util.module_from_spec(spec)
spec.loader.exec_module(layout)
# Common source of the browser tests (the other modules import CHROMIUM from here). MAESTRO_TESTS=rapide
# (tests/run.sh rapide): Chromium deliberately ignored, all browser tests are skipped.
RAPIDE = os.environ.get("MAESTRO_TESTS") == "rapide"
CHROMIUM = None if RAPIDE else shutil.which("chromium") or shutil.which("chromium-browser")
VENV_PY = Path.home() / "dispatch" / ".venv" / "bin" / "python"


class TestStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="layout-test-")
        self.path = Path(self.tmp.name) / "web" / "layout.json"
        self.store = layout.Store(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_vide(self):
        self.assertEqual(self.store.get("desktop"), {"layout": None, "at": None})

    def test_ecrit_relit_par_classe(self):
        r = self.store.put("desktop", {"pos": {"console": [760, 200]}})
        self.assertTrue(r["ok"])
        self.store.put("phone", {"wins": {}})
        self.assertEqual(self.store.get("desktop")["layout"], {"pos": {"console": [760, 200]}})
        self.assertEqual(self.store.get("desktop")["at"], r["at"])
        self.assertEqual(self.store.get("phone")["layout"], {"wins": {}})
        data = json.loads(self.path.read_text())
        self.assertEqual(data["version"], 1)
        self.assertEqual(set(data["layouts"]), {"desktop", "phone"})
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ["layout.json", "layout.json.bak1"])  # no .tmp left

    def test_derniere_ecriture_gagne(self):
        self.store.put("desktop", {"v": 1})
        self.store.put("desktop", {"v": 2})
        self.assertEqual(self.store.get("desktop")["layout"], {"v": 2})

    def test_refus(self):
        for cls, lay, code in (("tablet", {}, 400), ("desktop", [1], 400), ("desktop", None, 400),
                               ("desktop", {"x": "a" * layout.MAX_BYTES}, 413)):
            with self.subTest(cls=cls, code=code), self.assertRaises(layout.LayoutError) as cm:
                self.store.put(cls, lay)
            self.assertEqual(cm.exception.code, code)
        with self.assertRaises(layout.LayoutError):
            self.store.get("../x")
        self.assertFalse(self.path.exists())

    def test_base_onglet_depasse(self):
        """Send from an outdated layout (another tab wrote since): 409 + "at" kept, unless forced."""
        a = self.store.put("desktop", {"v": 1})["at"]
        b = self.store.put("desktop", {"v": 2}, base=a)["at"]
        self.assertGreater(b, a)
        with self.assertRaises(layout.LayoutError) as cm:
            self.store.put("desktop", {"v": "vieux"}, base=a)
        self.assertEqual((cm.exception.code, cm.exception.extra), (409, {"at": b}))
        self.assertEqual(self.store.get("desktop")["layout"], {"v": 2})
        c = self.store.put("desktop", {"v": 3}, base=a, force=True)["at"]  # the Director uses the tab
        self.store.put("desktop", {"v": 4})  # without base (new, old code): last write wins
        self.assertEqual(self.store.get("desktop")["layout"], {"v": 4})
        self.assertGreater(self.store.get("desktop")["at"], c)
        self.store.put("phone", {"p": 1}, base="n'importe")  # class without layout: nothing to protect
        # "at" to the microsecond, strictly increasing even in a burst
        ats = [self.store.put("desktop", {"v": i})["at"] for i in range(20)]
        self.assertEqual(ats, sorted(set(ats)))
        self.assertRegex(ats[0], r"\.\d{6}\+00:00$")

    def test_ats(self):
        self.assertEqual(self.store.ats(), {})
        a = self.store.put("desktop", {"v": 1})["at"]
        self.assertEqual(self.store.ats(), {"desktop": a})
        p = self.store.put("phone", {"p": 1})["at"]
        self.assertEqual(self.store.ats(), {"desktop": a, "phone": p})

    def test_taches_lues_union(self):
        """Key read (read tasks): union like auto, a lagging tab erases nothing."""
        self.store.put("desktop", {"read": ["a", "b"]})
        self.store.put("desktop", {"read": ["c"]})
        self.assertEqual(self.store.get("desktop")["layout"]["read"], ["a", "b", "c"])
        self.store.put("desktop", {"wins": {}})
        self.assertEqual(self.store.get("desktop")["layout"]["read"], ["a", "b", "c"])
        self.store.put("desktop", {"read": [str(i) for i in range(400)]})
        self.assertEqual(len(self.store.get("desktop")["layout"]["read"]), layout.READ_MAX)

    def test_fichier_illisible(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{pas du json")
        self.assertEqual(self.store.get("desktop")["layout"], None)
        self.store.put("desktop", {"ok": 1})
        self.assertEqual(self.store.get("desktop")["layout"], {"ok": 1})

    def test_dossier_non_inscriptible(self):
        ro = Path(self.tmp.name) / "ro"
        ro.mkdir(mode=0o500)
        try:
            with self.assertRaises(layout.LayoutError) as cm:
                layout.Store(ro / "layout.json").put("desktop", {})
            self.assertEqual(cm.exception.code, 503)
        finally:
            ro.chmod(0o700)


class TestSauvegardes(unittest.TestCase):
    """Copies <file>.bak1..bak<BACKUPS> before a write, at most one per BACKUP_EVERY (docs/desk-layout.md)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="layout-bak-")
        self.path = Path(self.tmp.name) / "web" / "layout.json"
        self.now = 1_000_000.0
        self.store = layout.Store(self.path, clock=lambda: self.now)

    def tearDown(self):
        self.tmp.cleanup()

    def bak(self, i):
        return json.loads(layout.backup_path(self.path, i).read_text())["layouts"]["desktop"]["layout"]

    def test_premiere_ecriture_sans_copie(self):
        self.store.put("desktop", {"v": 0})
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ["layout.json"])

    def test_copie_avant_ecriture(self):
        self.store.put("desktop", {"v": 0})
        self.store.put("desktop", {"v": 1})
        self.assertEqual(self.bak(1), {"v": 0})
        self.assertEqual(self.store.get("desktop")["layout"], {"v": 1})

    def test_rafale_une_seule_place(self):
        """A burst (test browser on the real desk) uses one slot: the layout from before it stays in .bak1."""
        self.store.put("desktop", {"bon": 1})
        for i in range(20):
            self.now += 5
            self.store.put("desktop", {"rafale": i})
        self.assertEqual(self.bak(1), {"bon": 1})
        self.assertFalse(layout.backup_path(self.path, 2).exists())

    def test_rotation_bornee(self):
        for i in range(layout.BACKUPS + 4):
            self.store.put("desktop", {"v": i})
            self.now += layout.BACKUP_EVERY + 1
        names = sorted(p.name for p in self.path.parent.iterdir())
        self.assertEqual(names, ["layout.json"] + [f"layout.json.bak{i}" for i in range(1, layout.BACKUPS + 1)])
        last = layout.BACKUPS + 3
        self.assertEqual([self.bak(i)["v"] for i in range(1, layout.BACKUPS + 1)], [last - i for i in range(1, layout.BACKUPS + 1)])

    def test_copie_impossible_n_empeche_pas_l_ecriture(self):
        self.store.put("desktop", {"v": 0})
        layout.backup_path(self.path, 1).mkdir()  # .bak1 is a folder: the copy fails
        self.now += layout.BACKUP_EVERY + 1
        self.store.put("desktop", {"v": 1})
        self.assertEqual(self.store.get("desktop")["layout"], {"v": 1})

    def test_copie_dans_le_dossier_ecrit(self):
        """Fallback: the backup goes next to the file actually written."""
        web, files = Path(self.tmp.name) / "w2", Path(self.tmp.name) / "f2"
        web.mkdir()
        files.mkdir()
        st = layout.Store(f"{web / 'layout.json'}:{files / 'layout.json'}", clock=lambda: self.now)
        web.chmod(0o500)
        try:
            st.put("desktop", {"v": 0})
            st.put("desktop", {"v": 1})
        finally:
            web.chmod(0o700)
        self.assertEqual(sorted(p.name for p in files.iterdir()), ["layout.json", "layout.json.bak1"])
        self.assertEqual(list(web.iterdir()), [])


class TestRepli(unittest.TestCase):
    """~/.dispatch/web not writable (unit installed without ReadWritePaths) -> ~/.dispatch/files."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="layout-repli-")
        t = Path(self.tmp.name)
        self.web, self.files = t / "web", t / "files"
        self.web.mkdir()
        self.files.mkdir()
        self.main, self.fallback = self.web / "layout.json", self.files / "layout.json"
        self.store = layout.Store(f"{self.main}:{self.fallback}")

    def tearDown(self):
        self.web.chmod(0o700)
        self.tmp.cleanup()

    def test_chaine_et_liste(self):
        self.assertEqual(self.store.paths, [self.main, self.fallback])
        self.assertEqual(layout.Store([self.main]).paths, [self.main])
        self.assertEqual(layout.Store(self.main).paths, [self.main])

    def test_principal_inscriptible(self):
        self.store.put("desktop", {"v": 1})
        self.assertTrue(self.main.exists())
        self.assertFalse(self.fallback.exists())

    def test_repli_si_principal_non_inscriptible(self):
        self.web.chmod(0o500)
        r = self.store.put("desktop", {"v": 1})
        self.assertTrue(r["ok"])
        self.assertFalse(self.main.exists())
        self.assertEqual(json.loads(self.fallback.read_text())["layouts"]["desktop"]["layout"], {"v": 1})
        self.assertEqual(self.store.get("desktop")["layout"], {"v": 1})
        self.assertEqual(sorted(p.name for p in self.files.iterdir()), ["layout.json"])  # no .tmp left
        self.store.put("phone", {"p": 1})  # garde l'autre classe
        self.assertEqual(self.store.get("desktop")["layout"], {"v": 1})

    def test_aucun_inscriptible(self):
        self.web.chmod(0o500)
        self.files.chmod(0o500)
        try:
            with self.assertRaises(layout.LayoutError) as cm:
                self.store.put("desktop", {})
            self.assertEqual(cm.exception.code, 503)
        finally:
            self.files.chmod(0o700)

    def _write(self, path, layouts):
        path.write_text(json.dumps({"version": 1, "layouts": layouts}))

    def test_lecture_plus_recent_par_classe(self):
        self._write(self.main, {"desktop": {"at": "2026-12-07T08:00:00+00:00", "layout": {"from": "web"}},
                                "phone": {"at": "2026-12-07T10:00:00+00:00", "layout": {"from": "web"}}})
        self._write(self.fallback, {"desktop": {"at": "2026-12-07T09:00:00+00:00", "layout": {"from": "files"}},
                                    "phone": {"at": "2026-12-07T07:00:00+00:00", "layout": {"from": "files"}}})
        self.assertEqual(self.store.get("desktop")["layout"], {"from": "files"})
        self.assertEqual(self.store.get("phone")["layout"], {"from": "web"})
        # the installed unit finally allows ~/.dispatch/web: the merge is written there, the fallback stays intact
        self.store.put("phone", {"from": "new"})
        data = json.loads(self.main.read_text())["layouts"]
        self.assertEqual(data["desktop"]["layout"], {"from": "files"})
        self.assertEqual(data["phone"]["layout"], {"from": "new"})
        self.assertEqual(self.store.get("desktop")["layout"], {"from": "files"})

    def test_un_fichier_illisible(self):
        self.main.write_text("{pas du json")
        self._write(self.fallback, {"desktop": {"at": "2026-12-07T09:00:00+00:00", "layout": {"ok": 1}}})
        self.assertEqual(self.store.get("desktop")["layout"], {"ok": 1})

    def test_cache_des_fichiers_pc_n_y_touche_pas(self):
        """web/files.py: Cache.clean only purges <root>/<task>/<file>; layout.json is at the root."""
        spec = importlib.util.spec_from_file_location("files_under_test", ROOT / "web" / "files.py")
        files = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(files)
        self.web.chmod(0o500)
        self.store.put("desktop", {"v": 1})
        old = time.time() - 30 * 86400
        os.utime(self.fallback, (old, old))
        task = self.files / "1201-000000-abcd"
        task.mkdir()
        (task / "0-vieux.txt").write_text("x")
        os.utime(task / "0-vieux.txt", (old, old))
        cache = files.Cache(self.files)
        cache.clean(force=True)
        self.assertFalse(task.exists())  # the cache does purge its old files...
        self.assertTrue(self.fallback.exists())  # ...but not the layout, even an old one
        self.assertEqual(self.store.get("desktop")["layout"], {"v": 1})

    def test_purge_hygiene_ne_fait_que_mesurer(self):
        """dispatch/hygiene.py only deletes in outputs/, uploads/ and compacts tasks/; files/ is measured."""
        src = (ROOT / "dispatch" / "hygiene.py").read_text()
        lines = [ln for ln in src.splitlines() if '"files"' in ln or "'files'" in ln]
        self.assertTrue(lines)
        self.assertTrue(all("du(core.HOME / \"files\")" in ln for ln in lines), lines)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class WebServer:
    """app.py on 127.0.0.1:<free port>, data in a temporary folder."""

    def __init__(self, extra_env=None):
        self.tmp = tempfile.TemporaryDirectory(prefix="layout-web-")
        t = Path(self.tmp.name)
        (t / "transcripts").mkdir()
        self.port = free_port()
        self.file = t / "web" / "layout.json"
        self.fallback = t / "files" / "layout.json"
        env = dict(os.environ, MAESTRO_MODULES=os.environ.get("MAESTRO_TEST_MODULES", "presence,voice"), DISPATCH_CODE=str(ROOT / "dispatch"), DISPATCH_HOME=str(t / "dispatch"),
                   MAESTRO_TRANSCRIPTS=str(t / "transcripts"), MAESTRO_WEB_BIND="127.0.0.1",
                   MAESTRO_WEB_PORT=str(self.port), MAESTRO_WEB_HOSTS=f"127.0.0.1:{self.port}",
                   MAESTRO_LAYOUT_FILE=f"{self.file}:{self.fallback}", MAESTRO_RESET_STATE=str(t / "web" / "reset.json"),
                   MAESTRO_OPEN_LOOPS=str(t / "loops.json"), TMUX_TMPDIR=str(t))  # never the real registry
        env.update(extra_env or {})
        self.proc = subprocess.Popen([str(VENV_PY), str(ROOT / "web" / "app.py")], env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.base = f"http://127.0.0.1:{self.port}"
        if wait_desk(self.base, on_refused=lambda: (self.close(), self.proc.kill(), self.proc.wait())):
            return
        self.close()
        self.proc.kill()  # never left running when its start fails
        self.proc.wait()
        raise RuntimeError("app.py ne répond pas")

    def call(self, path, body=None, headers=None):
        h = {"Content-Type": "application/json", "X-Maestro": "1", **(headers or {})}
        req = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(),
                                     headers=h if body is not None else {})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def close(self):
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.tmp.cleanup()


@unittest.skipUnless(VENV_PY.exists(), "venv de dispatch absent")
class TestApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.web = WebServer()

    @classmethod
    def tearDownClass(cls):
        cls.web.close()

    def test_aller_retour(self):
        self.assertEqual(self.web.call("/api/layout?c=phone"), (200, {"layout": None, "at": None}))
        code, r = self.web.call("/api/layout", {"c": "desktop", "layout": {"pos": {"console": [1, 2]}}})
        self.assertEqual((code, r["ok"]), (200, True))
        code, r = self.web.call("/api/layout?c=desktop")
        self.assertEqual(r["layout"], {"pos": {"console": [1, 2]}})
        self.assertTrue(self.web.file.exists())

    def test_repli_files(self):
        """Web folder not writable (like the installed unit): POST 200, written in files/."""
        d = self.web.file.parent
        d.mkdir(exist_ok=True)
        saved = self.web.file.read_bytes() if self.web.file.exists() else None
        self.web.file.unlink(missing_ok=True)
        d.chmod(0o500)
        try:
            code, r = self.web.call("/api/layout", {"c": "phone", "layout": {"repli": 1}})
            self.assertEqual((code, r.get("ok")), (200, True))
            self.assertTrue(self.web.fallback.exists())
            self.assertEqual(self.web.call("/api/layout?c=phone")[1]["layout"], {"repli": 1})
        finally:
            d.chmod(0o700)
            if saved is not None:
                self.web.file.write_bytes(saved)

    def test_onglet_depasse_409(self):
        _, a = self.web.call("/api/layout", {"c": "desktop", "layout": {"v": 1}})
        _, b = self.web.call("/api/layout", {"c": "desktop", "base": a["at"], "layout": {"v": 2}})
        self.assertEqual(self.web.call("/api/state")[1]["layout_at"]["desktop"], b["at"])
        code, r = self.web.call("/api/layout", {"c": "desktop", "base": a["at"], "layout": {"v": "vieux"}})
        self.assertEqual((code, r["at"]), (409, b["at"]))
        code, r = self.web.call("/api/layout", {"c": "desktop", "base": a["at"], "force": True, "layout": {"v": 3}})
        self.assertEqual(code, 200)
        self.assertEqual(self.web.call("/api/layout?c=desktop")[1]["layout"], {"v": 3})

    def test_refus(self):
        self.assertEqual(self.web.call("/api/layout?c=tv")[0], 400)
        self.assertEqual(self.web.call("/api/layout", {"c": "tv", "layout": {}})[0], 400)
        self.assertEqual(self.web.call("/api/layout", {"c": "desktop", "layout": "x"})[0], 400)
        self.assertEqual(self.web.call("/api/layout", {"c": "desktop", "layout": {"x": "a" * layout.MAX_BYTES}})[0], 413)
        # without the page header, or from another origin: refused
        self.assertEqual(self.web.call("/api/layout", {"c": "desktop", "layout": {}}, {"X-Maestro": "0"})[0], 403)
        self.assertEqual(self.web.call("/api/layout", {"c": "desktop", "layout": {}}, {"Origin": "https://evil.example"})[0], 403)


def chromium_eval(tmp, html):
    """Local HTML page; returns the JSON written in <pre id="r">...</pre>."""
    page = Path(tmp) / "t.html"
    page.write_text(html)
    r = subprocess.run([CHROMIUM, "--headless", "--no-sandbox", "--disable-gpu", f"--user-data-dir={tmp}/p",
                        "--virtual-time-budget=5000", "--dump-dom", page.as_uri()], capture_output=True, text=True, timeout=60)
    dom = r.stdout
    return json.loads(dom[dom.rindex('<pre id="r">') + 12:dom.rindex("</pre>")].replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">"))


JS_CASES = r"""
const L = MaestroLayout, out = {};
const store = (o) => ({ getItem: (k) => (k in o ? o[k] : null) });
const lay = { pos: { console: [1, 2] } };
out.serveur = L.choose({ layout: lay, at: 'x' }, { pos: {} });
out.migration = L.choose({ layout: null, at: null }, lay);
out.vide = L.choose({ layout: null, at: null }, null);
out.horsLigne = L.choose(null, lay);
out.horsLigneVide = L.choose(null, null);
out.localDesktop = L.readLocal('desktop', store({ 'maestro-layout-v1': JSON.stringify(lay) }));
out.localPhoneAncienne = L.readLocal('phone', store({ 'maestro-layout-v1': JSON.stringify(lay) }));
out.localPhone = L.readLocal('phone', store({ 'maestro-layout-v1': '{"a":1}', 'maestro-layout-phone-v1': '{"b":2}' }));
out.localIllisible = L.readLocal('desktop', store({ 'maestro-layout-v1': '{x' }));
out.memeEcran = L.adaptView({ x: 10, y: 20, z: 0.5 }, { w: 1600, h: 900 }, { w: 1600, h: 900 }, 0.15, 2);
out.plusPetit = L.adaptView({ x: 0, y: 0, z: 1 }, { w: 1600, h: 1000 }, { w: 800, h: 700 }, 0.15, 2);
out.plusGrand = L.adaptView({ x: -100, y: -50, z: 1 }, { w: 1000, h: 800 }, { w: 2000, h: 1600 }, 0.15, 2);
out.borne = L.adaptView({ x: 0, y: 0, z: 0.2 }, { w: 3000, h: 2000 }, { w: 800, h: 600 }, 0.15, 2);
out.sansEcran = L.adaptView({ x: 1, y: 2, z: 1 }, null, { w: 800, h: 600 }, 0.15, 2);
out.hud = [[2560, 1351, 1], [1920, 955, 1], [1536, 740, 1.25], [1280, 620, 1.5], [876, 1651, 1.5], [1100, 700, 1], [800, 500, 1], [1280, 800, 2]].map(([w, h, d]) => L.uiScale(w, h, d, false));
out.hudPhone = L.uiScale(390, 844, 3, true);
out.classe = L.screenClass({ matches: true }) + '/' + L.screenClass({ matches: false });
// Envois groupés : faux minuteur (manuel) et faux fetch
(async () => {
  const sent = [], timers = [];
  let fail = false;
  const s = L.makeSync('desktop', {
    delay: 100, setTimeout: (f) => { timers.push(f); return timers.length; }, clearTimeout: () => {},
    fetch: async (url, o) => { sent.push(JSON.parse(o.body)); if (fail) throw new Error('hors ligne'); return { ok: true }; },
  });
  const run = async () => { const f = timers.pop(); timers.length = 0; if (f) await f(); };
  s.baseline('{"a":1}');
  s.queue('{"a":1}'); await run();
  out.syncSansChangement = sent.length;
  s.queue('{"a":2}'); s.queue('{"a":3}'); await run();
  out.syncGroupe = sent.map((b) => b.layout);
  out.syncClasse = sent[0]?.c;
  fail = true; s.queue('{"a":4}'); await run();
  out.syncEchecEnAttente = s.pending;
  out.syncNouvelEssaiPrevu = timers.length;
  fail = false; await run();
  out.syncRepris = sent.at(-1).layout; out.syncFini = s.pending;
  s.queue('{"a":5}'); await s.flush();
  out.syncFlush = sent.at(-1).layout;
  // Base et refus (409) : un autre onglet a écrit depuis
  const sent2 = [], timers2 = [];
  let reply = { ok: true, status: 200, json: async () => ({ ok: true, at: 'T2' }) };
  const c = L.makeSync('desktop', { base: 'T1', delay: 100, setTimeout: (f) => { timers2.push(f); return timers2.length; }, clearTimeout: () => {},
    fetch: async (url, o) => { sent2.push(JSON.parse(o.body)); return reply; } });
  const run2 = async () => { const f = timers2.pop(); timers2.length = 0; if (f) await f(); };
  const conflicts = [];
  c.onConflict = (at) => conflicts.push(at);
  c.queue('{"b":1}'); await run2();
  out.baseEnvoyee = sent2[0].base; out.baseApres = c.base;
  reply = { ok: false, status: 409, json: async () => ({ error: 'x', at: 'T9' }) };
  c.queue('{"b":2}'); await run2();
  out.conflits = conflicts; out.stale = c.stale; out.base409 = sent2[1].base;
  const n = sent2.length; c.queue('{"b":3}'); await run2();
  out.rienApresRefus = sent2.length - n; out.prevuApresRefus = timers2.length;
  reply = { ok: true, status: 200, json: async () => ({ ok: true, at: 'T10' }) };
  await c.force(); out.force = sent2.at(-1); out.baseForce = c.base; out.staleApresForce = c.stale;
  c.stop(); c.queue('{"b":4}'); await run2(); await c.flush(); out.rienApresStop = sent2.at(-1).layout;
  // Read-only mode: no send, nothing pending; fetch refuses writes locally
  const sent3 = [], timers3 = [];
  const ro = L.makeSync('desktop', { readonly: true, delay: 100, setTimeout: (f) => { timers3.push(f); return timers3.length; }, clearTimeout: () => {},
    fetch: async (url, o) => { sent3.push(o.body); return { ok: true }; } });
  ro.queue('{"r":1}'); await ro.flush(); await ro.force();
  out.roEnvois = sent3.length; out.roMinuteurs = timers3.length; out.roPending = ro.pending;
  out.roUrl = ['?readonly=1', '?a=2&readonly', '?readonly=0', '?readonly=false', '', '?x=1'].map(L.readonlyFrom);
  const seen = [];
  const f = L.readonlyFetch(async (input, init) => { seen.push((init?.method || 'GET') + ' ' + input); return new Response('{}'); }, 'http://desk.test', 'non');
  const posts = await Promise.all([f('/api/layout', { method: 'POST', body: '{}' }), f('http://desk.test/api/desk/ack', { method: 'post' }),
    f(new Request('http://desk.test/api/boxes', { method: 'POST', body: '{}' }))]);
  out.roRefus = await Promise.all(posts.map(async (r) => [r.status, (await r.json()).readonly]));
  await f('/api/state'); await f('/api/layout?c=desktop', { method: 'HEAD' }); await f('http://other.test/x', { method: 'POST' });
  out.roPasses = seen;
  document.body.insertAdjacentHTML('beforeend', '<pre id="r">' + JSON.stringify(out).replace(/</g, '\\u003c') + '</pre>');
})();
"""


@unittest.skipUnless(CHROMIUM, "Chromium absent")
class TestLayoutJs(unittest.TestCase):
    def test_fonctions(self):
        with tempfile.TemporaryDirectory(prefix="layout-js-") as tmp:
            got = chromium_eval(tmp, f"""<!doctype html><meta charset="utf-8"><body>
<script>{(ROOT / 'web/static/layout.js').read_text()}</script><script>{JS_CASES}</script>""")
        lay = {"pos": {"console": [1, 2]}}
        self.assertEqual(got["serveur"], {"layout": lay, "source": "server", "push": False})
        self.assertEqual(got["migration"], {"layout": lay, "source": "migration", "push": True})
        self.assertEqual(got["vide"], {"layout": {}, "source": "empty", "push": False})
        self.assertEqual(got["horsLigne"], {"layout": lay, "source": "local", "push": False})
        self.assertEqual(got["horsLigneVide"]["source"], "empty")
        self.assertEqual(got["localDesktop"], lay)
        self.assertEqual(got["localPhoneAncienne"], lay)
        self.assertEqual(got["localPhone"], {"b": 2})
        self.assertIsNone(got["localIllisible"])
        self.assertEqual(got["memeEcran"], {"x": 10, "y": 20, "z": 0.5})
        # 1600x1000 seen entirely at 100 % -> on 800x700: zoom 0.5, same area centered
        self.assertEqual(got["plusPetit"], {"x": 0, "y": 100, "z": 0.5})
        # area (100, 50, 1000x800) -> 2000x1600: zoom 2, top-left corner brought back to (-200, -100)
        self.assertEqual(got["plusGrand"], {"x": -200, "y": -100, "z": 2})
        self.assertEqual(got["borne"]["z"], 0.15)
        self.assertEqual(got["sansEcran"], {"x": 1, "y": 2, "z": 1})
        # HUD: 1 up to ~1080p maximized, then the share of the window, floor max(0.6; 0.85 / dpr)
        self.assertEqual(got["hud"], [1, 1, 0.79, 0.66, 0.6, 0.85, 0.85, 0.71])
        self.assertEqual(got["hudPhone"], 1)
        self.assertEqual(got["classe"], "phone/desktop")
        self.assertEqual(got["syncSansChangement"], 0)
        self.assertEqual(got["syncGroupe"], [{"a": 3}])
        self.assertEqual(got["syncClasse"], "desktop")
        self.assertTrue(got["syncEchecEnAttente"])
        self.assertEqual(got["syncNouvelEssaiPrevu"], 1)
        self.assertEqual(got["syncRepris"], {"a": 4})
        self.assertFalse(got["syncFini"])
        self.assertEqual(got["syncFlush"], {"a": 5})
        self.assertEqual((got["baseEnvoyee"], got["baseApres"]), ("T1", "T2"))
        self.assertEqual((got["conflits"], got["stale"], got["base409"]), (["T9"], True, "T2"))
        self.assertEqual((got["rienApresRefus"], got["prevuApresRefus"]), (0, 0))
        self.assertEqual(got["force"], {"c": "desktop", "base": "T2", "force": True, "layout": {"b": 3}})
        self.assertEqual((got["baseForce"], got["staleApresForce"]), ("T10", False))
        self.assertEqual(got["rienApresStop"], {"b": 3})
        self.assertEqual((got["roEnvois"], got["roMinuteurs"], got["roPending"]), (0, 0, False))
        self.assertEqual(got["roUrl"], [True, True, False, False, False, False])
        self.assertEqual(got["roRefus"], [[403, True]] * 3)
        self.assertEqual(got["roPasses"], ["GET /api/state", "HEAD /api/layout?c=desktop", "POST http://other.test/x"])


class Cdp:
    """Headless Chromium driven by the DevTools protocol over pipes (fd 3 and 4), without dependency."""

    def __init__(self, profile, extra=()):
        r_cmd, w_cmd = os.pipe()
        r_out, w_out = os.pipe()

        def fds():
            os.dup2(r_cmd, 3)
            os.dup2(w_out, 4)
        self.proc = subprocess.Popen([CHROMIUM, "--headless", "--no-sandbox", "--disable-gpu", "--remote-debugging-pipe",
                                      f"--user-data-dir={profile}", *extra, "about:blank"], preexec_fn=fds, pass_fds=(3, 4),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(r_cmd)
        os.close(w_out)
        self.w, self.r = os.fdopen(w_cmd, "wb", buffering=0), os.fdopen(r_out, "rb", buffering=0)
        self.buf, self.n = b"", 0
        tid = self.send("Target.createTarget", url="about:blank")["targetId"]
        self.sid = self.send("Target.attachToTarget", targetId=tid, flatten=True)["sessionId"]

    def send(self, method, session=None, **params):
        self.n += 1
        msg = {"id": self.n, "method": method, "params": params}
        if session:
            msg["sessionId"] = session
        self.w.write(json.dumps(msg).encode() + b"\0")
        while True:
            while b"\0" not in self.buf:
                chunk = self.r.read(65536)
                if not chunk:
                    raise RuntimeError("Chromium fermé")
                self.buf += chunk
            raw, self.buf = self.buf.split(b"\0", 1)
            d = json.loads(raw)
            if d.get("id") == self.n:
                if "error" in d:
                    raise RuntimeError(d["error"])
                return d.get("result", {})

    def page(self, method, **params):
        return self.send(method, self.sid, **params)

    def js(self, expr):
        r = self.page("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            raise RuntimeError(r["exceptionDetails"])
        return r["result"].get("value")

    def wait(self, expr, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            try:
                v = self.js(expr)
            except RuntimeError:
                v = None
            if v:
                return v
            time.sleep(0.2)
        raise AssertionError(f"attente dépassée : {expr}")

    def settle(self, timeout=10):
        """Replaces a fixed sleep after a gesture: waits for a STATE, with a ceiling: two frames, no finite CSS
        animation still running, and the geometry of the elements (every [data-obj], and the elements they
        contain) identical across two samples 120 ms apart (JS-driven animations too). Best effort: past the
        ceiling it returns and lets the assertion that follows fail with its own message."""
        js = """(async () => {
            const frame = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
            const snap = () => [...document.querySelectorAll('[data-obj], [data-obj] *')].slice(0, 400).map(e => {
                const r = e.getBoundingClientRect(); return [r.x, r.y, r.width, r.height].map(Math.round).join(','); }).join(';');
            const end = performance.now() + %d;
            let prev = null;
            while (performance.now() < end) {
                await frame();
                const run = document.getAnimations().some(a => a.playState === 'running' && isFinite(a.effect.getComputedTiming().endTime));
                const cur = snap();
                if (!run && cur === prev) return true;
                prev = cur;
                await new Promise(r => setTimeout(r, 120));
            }
            return true; })()""" % (timeout * 1000)
        try:
            self.js(js)
        except RuntimeError:
            pass

    def screen(self, w, h, mobile=False):
        self.page("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=mobile)

    def goto(self, url):
        self.page("Page.navigate", url=url)
        time.sleep(0.3)

    def close(self):
        try:
            self.send("Browser.close")
        except (RuntimeError, OSError):
            pass
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.w.close()
        self.r.close()


@unittest.skipUnless(CHROMIUM and VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestBoutEnBout(unittest.TestCase):
    def setUp(self):
        self.web = WebServer()
        self.prof = tempfile.TemporaryDirectory(prefix="layout-cdp-")
        self.b = Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.web.close()

    def server(self, cls):
        return self.web.call(f"/api/layout?c={cls}")[1]["layout"]

    def ready(self):
        # app.js launched by layout.js, first /api/state reading displayed
        self.b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''")
        self.b.wait("document.getElementById('net-led').className.includes('led-t')")

    def test_migration_puis_serveur_fait_foi(self):
        b, base = self.b, self.web.base
        b.screen(1600, 1000)
        b.goto(base + "/api/presence")  # same origin: the old local layout is set
        old = {"pos": {"console": [1000, 300]}, "order": ["console"], "view": {"x": 0, "y": 0, "z": 1}, "wins": {}, "sizes": {}}
        b.js(f"localStorage.setItem('maestro-layout-v1', {json.dumps(json.dumps(old))}); localStorage.setItem('maestro-nav-open', '1')")
        b.goto(base + "/")
        self.ready()
        self.assertEqual(b.js("MaestroLayout.boot.source"), "migration")
        for _ in range(50):  # batched send (~1.5 s)
            srv = self.server("desktop")
            if srv:
                break
            time.sleep(0.2)
        self.assertEqual(srv["pos"]["console"], [1000, 300])
        self.assertEqual(srv["screen"], {"w": 1600, "h": 1000})
        self.assertTrue(srv["nav"])
        self.assertIsNone(self.server("phone"))

        # The server is authoritative: another layout is set there (other PC), the local copy is ignored
        srv["pos"]["console"] = [2000, 600]
        self.web.call("/api/layout", {"c": "desktop", "layout": srv})
        b.goto(base + "/")
        self.ready()
        self.assertEqual(b.js("MaestroLayout.boot.source"), "server")
        self.assertEqual(b.js("document.getElementById('o-console').style.left"), "2000px")
        self.assertEqual(b.js("JSON.parse(localStorage.getItem('maestro-layout-v1')).pos.console"), [2000, 600])
        # Nothing changed: loading sends nothing back to the server
        at = self.web.call("/api/layout?c=desktop")[1]["at"]
        time.sleep(2.5)
        self.assertEqual(self.web.call("/api/layout?c=desktop")[1]["at"], at)

        # A change (closing the map) goes to the server, batched, and on page close
        b.js("document.getElementById('nav-btn').click()")
        b.js("document.dispatchEvent(new Event('visibilitychange'))")  # nothing: the page is visible
        for _ in range(50):
            if self.server("desktop").get("nav") is False:
                break
            time.sleep(0.2)
        self.assertIs(self.server("desktop")["nav"], False)

    def test_navigateur_neuf_n_ecrase_rien(self):
        # Empty server, browser without local copy (2nd PC opened before the main PC): the "See all" framing
        # of the first display is not sent; a real change, if
        b, base = self.b, self.web.base
        b.screen(1400, 900)
        b.goto(base + "/")
        self.ready()
        self.assertEqual(b.js("MaestroLayout.boot.source"), "empty")
        time.sleep(2.5)
        self.assertIsNone(self.server("desktop"))
        b.js("document.getElementById('nav-btn').click()")
        for _ in range(50):
            if self.server("desktop"):
                break
            time.sleep(0.2)
        self.assertTrue(self.server("desktop")["nav"])

    def test_lecture_seule(self):
        """?readonly=1 (docs/desk-layout.md): a desk loaded on another screen size, a window moved: the layout
        on the host and the browser's copy stay as they were; no request other than GET reaches the host."""
        b, base = self.b, self.web.base
        lay = {"pos": {"console": [0, 0]}, "order": ["console"], "view": {"x": 0, "y": 0, "z": 1},
               "wins": {}, "sizes": {}, "nav": False, "screen": {"w": 1600, "h": 1000}}
        at = self.web.call("/api/layout", {"c": "desktop", "layout": lay})[1]["at"]
        b.screen(1000, 800)
        b.goto(base + "/?readonly=1")
        self.ready()
        self.assertTrue(b.js("MaestroLayout.readonly && !!document.querySelector('.ro-badge')"))
        b.js("document.getElementById('nav-btn').click()")
        b.js("window.dispatchEvent(new Event('pagehide'))")  # flush path (listener on window)
        got = b.js("(async () => { const r = await fetch('/api/postits', { method: 'POST', headers: {'Content-Type': 'application/json', 'X-Maestro': '1'}, body: '{\"ops\": []}' }); return [r.status, (await r.json()).readonly]; })()")
        self.assertEqual(got, [403, True])
        time.sleep(3)
        self.assertEqual(self.web.call("/api/layout?c=desktop")[1]["at"], at)
        self.assertEqual(self.server("desktop"), lay)
        self.assertIsNone(b.js("localStorage.getItem('maestro-layout-v1')"))
        # Same page without the parameter: writes again
        b.goto(base + "/")
        self.ready()
        self.assertFalse(b.js("MaestroLayout.readonly || !!document.querySelector('.ro-badge')"))

    def test_autre_ecran_et_telephone(self):
        b, base = self.b, self.web.base
        lay = {"pos": {"console": [0, 0]}, "order": ["console"], "view": {"x": 0, "y": 0, "z": 1},
               "wins": {}, "sizes": {}, "nav": False, "screen": {"w": 1600, "h": 1000}}
        self.web.call("/api/layout", {"c": "desktop", "layout": lay})
        b.screen(1000, 800)
        b.goto(base + "/")
        self.ready()
        # same map area (1600x1000 at 100 %) whole on 1000x800: zoom 0.625, centered
        v = b.js("(() => { const m = document.getElementById('world').style.transform.match(/translate\\(([-\\d.]+)px, ?([-\\d.]+)px\\) scale\\(([\\d.]+)\\)/); return m.slice(1).map(Number); })()")
        self.assertAlmostEqual(v[2], 0.625, places=3)
        self.assertAlmostEqual(v[0], 0, places=1)
        self.assertAlmostEqual(v[1], (800 - 1000 * 0.625) / 2, places=1)
        time.sleep(2.5)  # local adaptation only: nothing sent back
        self.assertEqual(self.server("desktop")["view"], {"x": 0, "y": 0, "z": 1})

        # Phone: separate layout, the PCs' layout intact
        b.screen(390, 800, mobile=True)
        b.goto(base + "/")
        self.ready()
        self.assertEqual(b.js("MaestroLayout.boot.cls"), "phone")
        self.assertTrue(b.js("document.documentElement.classList.contains('phone')"))
        b.js("document.getElementById('ph-menu-btn').click()")
        b.js("document.querySelector('[data-ph=\"hist\"]').click()")  # opens the History window
        b.wait("!!document.querySelector('[data-obj=\"hist\"]')")
        b.page("Page.navigate", url="about:blank")  # pagehide -> immediate send
        for _ in range(50):
            phone = self.server("phone")
            if phone:
                break
            time.sleep(0.2)
        self.assertIn("hist", phone["wins"])
        self.assertEqual(self.server("desktop"), lay)


if __name__ == "__main__":
    unittest.main()
