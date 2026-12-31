"""Desk: "To decide" window, a decision alone in the right pane, with long text - the option buttons
stay visible without enlarging the window, the text scrolls in its zone, the registry history is folded.
Real case of 2026-12-10: item `alpha-frises-sombres` whose `question` the Producer lengthened at each step.
Headless Chromium (tools of test_decisions / test_layout). Screenshots: MAESTRO_SHOTS=<folder>.
Run: python3 -m unittest tests.test_decision_taille"""
import base64
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_decisions as td  # noqa: E402
import test_layout as tl  # noqa: E402

SHOTS = os.environ.get("MAESTRO_SHOTS")
LONGUE = "Aucun réglage ne distingue la surface : même kit dedans/dehors, abri. Il faut un petit ajout pour éclaircir seulement le sol hors de l'abri. Lequel, et dans quelle zone étais-tu (bar Red Door ou 111_Terrace) ? | 10/12 18:3x : c111 terminé, ambiante de surface floorTerraceAmbient (DAY 4, NIGHT 3,4, autres 3,7), rien sous l'abri, non checké (4000). 111 laissée à 1. À valider par le Director. | 18:45 : Director teste sur 4000 (level art Red Door rebuildé) : frises toujours extrêmement sombres → analyse aaaa (lecture seule). | aaaa : Red Door sous l'abri (−12 m) : 87 % du sol noir par construction (intérieur sans lumière de bord), liseré très sombre le soir (×0,5 + EVENING). Que faire ? | 18:55 Director : « surtout les ombres mouvantes qui assombrissent » → bbbb mesure leur poids et révise les options. | bbbb : ombres mouvantes = rideaux de la pièce (MovingCurtains_Example, sans réglage par ambiance) ; frises les prennent sur toute leur couleur (sprites : ambiante seule) ; poids faible (liseré 16→19 max) ; intérieur noir = 87 %. | 19:33 cccc : B fait (réglage floorCurtainsStrength_ par ambiance), mais sur Red Door le soir gain ~1,5 % seulement ; cœur noir inchangé. Surface : 4 jour / 3,4 nuit confirmées. Non checké. Checkin et suite ? | 21:5x Director : toujours trop sombre, il a modifié lui-même le réglage des frises de sol du kit LampConfig_02_Kitchen_room.asset (4000). Checker cccc + son réglage, sans piste C ? | 22:00 Director : peur d'un conflit avec l'ambiante de surface de la 4000, sol maintenant trop clair → dddd (lecture seule, mesures + options). Rien à checker avant. | 22:11 dddd : ambiante de surface annulée (valeurs à 1, code gardé), surface OK, sous l'abri inchangé (+7 % Red Door grâce à son kit). Son réglage est dans RoomLampSetting.asset (kit BAR), pas le kit Kitchen. 02_Red_Door_X reconstruite + sauvée. Checkin ?"
OPTIONS = [{'label': 'Tout checker', 'description': 'Code du lead + RoomLampSetting.asset + 02_Red_Door_X + tes 3 prefabs TestLamp/Red Door'}, {'label': 'Sans les 3 prefabs', 'description': 'Code + ton kit + scène ; tes 3 prefabs restent en attente'}, {'label': "Je teste d'abord", 'description': 'Tu regardes en jeu sur la 4000 avant'}]
HISTO = " | ".join(f"10/12 1{i}:00 : étape {i} — mesure, réglage et retour du Director sur les frises du bar" for i in range(8))


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestTailleDecision(unittest.TestCase):
    def setUp(self):
        self.s = td.Server()
        self.s.set_loops([
            td.loop("longue", LONGUE, project="alpha-4000", options=OPTIONS, recommended=1, recommendation="Sans les 3 prefabs"),
            td.loop("courte", "Checker code + kit + scène ?", project="alpha-4000", options=OPTIONS, recommended=1, historique=HISTO),
        ])
        self.s.start()
        self.prof = tempfile.TemporaryDirectory(prefix="dec-taille-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.s.close()

    def load(self):
        b = self.b
        b.screen(1600, 1000)
        b.goto(self.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''")
        b.wait("!!document.querySelector(\"[data-obj='ad'] .bv-opt\")", 20)

    def show(self, key):
        """The "To decide" window open at this decision (right pane)."""
        self.b.js(f"openDecWin('{key}')")
        self.b.wait(f"document.querySelector(\"[data-ad-sel='{key}']\")?.classList.contains('on') && document.querySelectorAll(\".ad-pane .bv-opt\").length >= 3")
        time.sleep(0.5)

    def shot(self, id_, name):
        if not SHOTS:
            return
        b = self.b
        b.js(f"(() => {{ fit(rectOf('{id_}'), 1, true); }})()")
        time.sleep(1.2)
        r = b.js(f"(() => {{ const r = document.querySelector(\"[data-obj='{id_}']\").getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }})()")
        data = b.page("Page.captureScreenshot", format="png", clip={"x": max(0, r[0] - 30), "y": max(0, r[1] - 30), "width": r[2] + 60, "height": r[3] + 60, "scale": 1})["data"]
        Path(SHOTS, name).write_bytes(base64.b64decode(data))

    def boutons_visibles(self, id_):
        """Each option entirely in the visible part of the card, without scrolling (the foot is always there)."""
        return self.b.js(f"""(() => {{ const w = document.querySelector("[data-obj='{id_}']"), body = w.querySelector('.bv-scroll').getBoundingClientRect();
          return [...w.querySelectorAll('.bv-opt')].map((o) => {{ const r = o.getBoundingClientRect(); return r.top >= body.top - 1 && r.bottom <= body.bottom + 1; }}); }})()""")

    def test_texte_long(self):
        b = self.b
        self.load()
        self.show("l:longue")
        self.shot("ad", "decision-longue.png")
        vis = self.boutons_visibles("ad")
        self.assertEqual(len(vis), 3)
        self.assertTrue(all(vis), f"boutons cachés sous le texte : {vis}")
        h = b.js("document.querySelector(\"[data-obj='ad']\").offsetHeight")
        self.assertLessEqual(h, 780, "fenêtre trop haute pour un texte long")
        # The text scrolls in its own zone, to the end
        t = b.js("(() => { const q = document.querySelector(\"[data-obj='ad'] .q-text\"); q.scrollTop = 1e6; return [q.scrollHeight > q.clientHeight, q.scrollTop > 0]; })()")
        self.assertEqual(t, [True, True])
        # Window enlarged by hand: the text takes the gained space, the buttons stay visible
        b.js("(() => { const e = document.querySelector(\"[data-obj='ad']\"); e.style.height = '880px'; })()")
        time.sleep(0.2)
        self.assertTrue(all(self.boutons_visibles("ad")))
        self.assertGreater(b.js("document.querySelector(\"[data-obj='ad'] .q-text\").clientHeight"), 350)
        b.js("(() => { const e = document.querySelector(\"[data-obj='ad']\"); e.style.height = '600px'; })()")
        time.sleep(0.2)
        self.assertTrue(all(self.boutons_visibles("ad")), "fenêtre réduite : texte rétréci, boutons gardés")

    def test_historique_replie(self):
        b = self.b
        self.load()
        self.show("l:courte")
        sel = "[data-obj='ad']"
        self.assertTrue(b.js(f"!!document.querySelector(\"{sel} details.q-hist:not([open])\")"), "historique replié")
        self.assertNotIn("étape 3", b.js(f"document.querySelector(\"{sel} .q-text\").textContent"))
        self.assertTrue(all(self.boutons_visibles("ad")))
        self.assertEqual(b.js(f"document.querySelectorAll(\"{sel} .q-hist li\").length"), 8)
        self.assertEqual(b.js(f"document.querySelector(\"{sel} .q-text\").offsetHeight < 60"), True, "texte court : pas de vide")
        self.shot("ad", "decision-historique.png")
        b.js(f"document.querySelector(\"{sel} .q-hist summary\").click()")
        time.sleep(0.3)
        self.assertTrue(b.js(f"document.querySelector(\"{sel} details.q-hist\").open"))
        self.shot("ad", "decision-historique-ouvert.png")


if __name__ == "__main__":
    unittest.main()
