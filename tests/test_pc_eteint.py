"""PC card of a powered-off or unreachable machine: no color (gauges, dial, dots, badges in gray),
colors come back as soon as the machine answers. Test instance (other port) + headless Chromium:
two machines with the same readings (CPU / memory / disk in alert, quota), one of them offline; pixel
saturation of each card measured in a screenshot, in dark and light themes.
Screenshots: MAESTRO_SHOTS=<folder> python3 -m unittest tests.test_pc_eteint"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
from pc_cards import own_cards  # noqa: E402
import test_decisions as td  # noqa: E402  (Server)

SHOTS = os.environ.get("MAESTRO_SHOTS")
GiB = 2 ** 30

# Max saturation (0-255, max-min of the channels) of the pixels of an area of a PNG screenshot
SAT_JS = """(async (data, r) => {
  const img = new Image(); img.src = 'data:image/png;base64,' + data; await img.decode();
  const c = document.createElement('canvas'); c.width = r.w; c.height = r.h;
  const g = c.getContext('2d'); g.drawImage(img, -r.x, -r.y);
  const px = g.getImageData(0, 0, r.w, r.h).data; let max = 0, n = 0;
  for (let i = 0; i < px.length; i += 4) { const s = Math.max(px[i], px[i + 1], px[i + 2]) - Math.min(px[i], px[i + 1], px[i + 2]); if (s > max) max = s; if (s > 40) n++; }
  return [max, n];
})"""


def metrics(at, offline=False):
    hist = [[at - 60 * i, 95, 92, 0] for i in range(3, 0, -1)]
    m = {"at": at, "cpu": 95, "hist": hist, "ram": {"used": 30 * GiB, "total": 32 * GiB},
         "disks": [{"id": "C:", "size": 1000 * GiB, "free": 30 * GiB}]}
    if offline:
        m["offline"] = True
    return m


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestPcEteint(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        home = self.s.home
        (home / "tasks").mkdir(parents=True)
        mach = lambda place: {"host": "local", "shell": "posix", "claude": "true", "transport": "local", "place": place}  # noqa: E731
        (home / "config.json").write_text(json.dumps({
            "machines": {"allume": mach("Allumé"), "eteint": mach("Éteint")},
            "projects": {"pa": {"machine": "allume", "path": str(home), "notes": ""},
                         "pe": {"machine": "eteint", "path": str(home), "notes": ""}}}), encoding="utf-8")
        now = time.time()
        q = {"at": now - 60, "five_hour": {"used": 0.9, "resets": now + 3600}, "seven_day": {"used": 0.5, "resets": now + 3 * 86400}}
        (home / "health.json").write_text(json.dumps({"checked": "2026-12-08", "machines": {
            "allume": {"state": "ok", "quota": q}, "eteint": {"state": "ok", "quota": q}}}), encoding="utf-8")
        self.write_metrics(off=True)
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="pc-eteint-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def write_metrics(self, off):
        now = time.time()
        (self.s.home / "metrics.json").write_text(json.dumps({"machines": {
            "allume": metrics(now - 20), "eteint": metrics(now - (4 * 3600 if off else 20), offline=off)}}), encoding="utf-8")

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def sat(self, name):
        """Screenshot of the map; max saturation and number of colored pixels (> 40) of the card `name` (inset from the
        corner radius: without the beige base of the light theme)."""
        r = self.b.js(f"""(() => {{ const e = document.querySelector('[data-obj="m:{name}"] .machine').getBoundingClientRect();
          return {{x: Math.round(e.x) + 26, y: Math.round(e.y) + 26, w: Math.round(e.width) - 52, h: Math.round(e.height) - 52}}; }})()""")
        data = self.b.page("Page.captureScreenshot", format="png")["data"]
        return data, self.b.js(f"({SAT_JS})({json.dumps(data)}, {json.dumps(r)})")

    def load(self, theme):
        b = self.b
        b.screen(1500, 950)
        b.goto(self.s.base + "/")
        b.js(f"localStorage.setItem('maestro-theme', '{theme}')")
        b.goto(self.s.base + "/")
        own_cards(b, 2)
        b.wait("!!document.querySelector('[data-obj=\"m:eteint\"] .machine') && !!document.querySelector('[data-obj=\"m:allume\"] .machine')")
        # The two cards side by side on screen
        b.js("""(() => { pos['m:allume'] = [60, -1400]; pos['m:eteint'] = [720, -1400]; placeObj('m:allume'); placeObj('m:eteint');
          const h = Math.max(objs.get('m:allume').offsetHeight, objs.get('m:eteint').offsetHeight);
          fit({x: 30, y: -1430, w: 1300, h: h + 60}, 1, true); })()""")
        time.sleep(1)

    def test_gris_hors_ligne_puis_couleurs(self):
        b = self.b
        for theme in ("dark", "light"):
            with self.subTest(theme=theme):
                self.write_metrics(off=True)
                self.load(theme)
                self.assertEqual(b.js("document.documentElement.dataset.theme"), theme)
                self.assertTrue(b.js("!!document.querySelector('[data-obj=\"m:eteint\"] .machine.is-off')"))
                self.assertFalse(b.js("!!document.querySelector('[data-obj=\"m:allume\"] .machine.is-off')"))
                data, (on_max, on_n) = self.sat("allume")
                _, (off_max, off_n) = self.sat("eteint")
                if SHOTS:
                    import base64
                    Path(SHOTS, f"pc-eteint-{theme}{os.environ.get('MAESTRO_SHOT_SUFFIX', '')}.png").write_bytes(base64.b64decode(data))
                self.assertGreater(on_n, 200, "la fiche allumée garde ses couleurs (jauges rouges, cadran)")
                self.assertLessEqual(off_max, 12, f"fiche éteinte : pixel coloré (saturation {off_max}, {off_n} px > 40)")
                # The machine answers again: colors back at the next reading, without reloading
                self.write_metrics(off=False)
                b.wait("!document.querySelector('[data-obj=\"m:eteint\"] .machine.is-off')", timeout=30)
                time.sleep(0.5)
                _, (back_max, back_n) = self.sat("eteint")
                self.assertGreater(back_n, 200, "couleurs revenues")

    def test_verification_quotidienne_perimee(self):
        """Without a reading from the last minute, "off" according to health.json only if it is less than 10 min old
        (incident of 2026-12-09: 8 h-old reading taken as the current state)."""
        b, now = self.b, time.time()
        (self.s.home / "metrics.json").write_text(json.dumps({"machines": {"allume": metrics(now - 20)}}), encoding="utf-8")
        iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(t))  # noqa: E731
        sel = "!!document.querySelector('[data-obj=\"m:eteint\"] .machine.is-off')"
        for age, off in ((3 * 3600, False), (60, True)):
            with self.subTest(age=age):
                (self.s.home / "health.json").write_text(json.dumps({"checked": iso(now - age), "machines": {
                    "allume": {"state": "ok"}, "eteint": {"state": "offline"}}}), encoding="utf-8")
                self.load("dark")
                self.assertEqual(b.js(sel), off)


if __name__ == "__main__":
    unittest.main()
