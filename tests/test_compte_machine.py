"""Claude account of a machine (docs/quota.md#roles-and-thresholds): `register_machine(account=…)`, default = the
Producer's account while no machine uses another one, kept on re-registration, "" = outside the rule,
`set_machine_account`, shown by `list_projects`, and an unlabelled machine of an older registry still works.
Fake data (temporary DISPATCH_HOME), no network."""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang_fr  # noqa: E402,F401  (French texts verified: MAESTRO_LANG=fr, tests/lang_fr.py)
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(prefix="compte-machine-test-")
os.environ["DISPATCH_HOME"] = TMP.name
os.environ.pop("MAESTRO_ACCOUNT", None)
spec = importlib.util.spec_from_file_location("core_compte", ROOT / "dispatch" / "core.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)


class CompteMachine(unittest.TestCase):
    def setUp(self):
        core.save_config({"maestro_account": "Perso", "machines": {
            "homelab": {"host": "localhost", "shell": "posix", "transport": "local", "claude": "claude"}},
            "projects": {"beta": {"machine": "ancien", "path": r"C:\beta", "notes": ""}}})

    def machines(self):
        return core.load_config()["machines"]

    def test_defaut_compte_unique(self):
        out = core.register_machine("pc1", "pc1")
        self.assertEqual(self.machines()["pc1"]["account"], "Perso")
        self.assertIn("Perso", out)
        self.assertEqual(core.account_of(core.load_config(), "pc1"), "Perso")

    def test_compte_explicite_puis_garde(self):
        core.register_machine("pc1", "pc1", account="Travail")
        core.register_machine("pc1", "pc1-new")  # re-registration without account: kept
        m = self.machines()["pc1"]
        self.assertEqual((m["account"], m["host"]), ("Travail", "pc1-new"))

    def test_pas_de_defaut_avec_plusieurs_comptes(self):
        core.register_machine("pc1", "pc1", account="Travail")
        out = core.register_machine("pc2", "pc2")
        self.assertNotIn("account", self.machines()["pc2"])
        self.assertIn("hors de la règle de quota", out)

    def test_vide_retire(self):
        core.register_machine("pc1", "pc1")
        core.register_machine("pc1", "pc1", account="")
        self.assertNotIn("account", self.machines()["pc1"])

    def test_set_machine_account(self):
        core.register_machine("pc1", "pc1")
        core.set_machine_account("pc1", " Travail ")
        self.assertEqual(self.machines()["pc1"]["account"], "Travail")
        core.set_machine_account("pc1", "")
        self.assertNotIn("account", self.machines()["pc1"])
        with self.assertRaises(ValueError):
            core.set_machine_account("inconnue", "Perso")
        self.assertIs(core.TOOLS["set_machine_account"], core.set_machine_account)

    def test_ancienne_machine_sans_compte(self):
        cfg = core.load_config()
        cfg["machines"]["ancien"] = {"host": "ancien", "shell": "cmd", "claude": "claude"}
        core.save_config(cfg)
        self.assertIsNone(core.account_of(core.load_config(), "ancien"))
        self.assertEqual(core.quota_route(core.load_config(), "beta")["action"], "launch")
        out = core.list_projects()
        self.assertIn("ancien : ssh ancien (cmd) · sans compte", out)
        self.assertIn("homelab : local localhost (posix) · compte Perso", out)

    def test_hote_local(self):
        core.register_machine("hote", "localhost", shell="local")
        self.assertEqual(self.machines()["hote"]["account"], "Perso")


if __name__ == "__main__":
    unittest.main()
