"""Purge of ~/.dispatch/files (web/files.py Cache.clean): only the copies of the tasks' files are a cache; the
Producer's documents in the other folders are never deleted, neither by age nor by the quota (docs/architecture.md).
No browser. Run: python -m unittest tests.test_purge_cache"""
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))
import files as F  # noqa: E402

TASK = "1201-000000-abcd"
OLD = time.time() - 40 * 86400


class TestPurge(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="purge-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cache = F.Cache(self.root)

    def put(self, rel, data=b"x", old=True):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        if old:
            os.utime(p, (OLD, OLD))
        return p

    def test_documents_du_producer_gardes(self):
        docs = [self.put(r) for r in ("notes/plan.md", "pont/bleu.png", "pont/v2/rouge.png", "1201-notes/plan.md",
                                      "brouillon/essai.part", "seul.md")]
        (self.root / "vide").mkdir()
        copy = self.put(f"{TASK}/0-vieux.txt")
        self.cache.clean(force=True)
        self.assertEqual([p for p in docs if not p.is_file()], [])
        self.assertTrue((self.root / "vide").is_dir())
        self.assertFalse(copy.parent.exists())  # the cache itself is still purged

    def test_quota_sur_les_copies_seulement(self):
        doc = self.put("notes/plan.md", b"x" * 100)
        first = self.put(f"{TASK}/0-a.txt", b"x" * 60, old=False)
        os.utime(first, (time.time() - 100,) * 2)
        last = self.put(f"{TASK}/1-b.txt", b"x" * 60, old=False)
        with mock.patch.object(F, "CACHE_QUOTA", 80):
            self.cache.clean(force=True)
        self.assertTrue(doc.is_file())
        self.assertFalse(first.exists())
        self.assertTrue(last.is_file())  # the documents do not count in the quota of the copies

    def test_sous_dossier_n_arrete_pas_la_purge(self):
        for task in ("1201-000000-aaaa", "1201-000000-cccc"):  # on both sides of the odd one, whatever the order
            self.put(f"{task}/0-vieux.txt")
        sub = self.put(f"{TASK}/sous/x.txt").parent
        os.utime(sub, (OLD, OLD))
        self.cache.clean(force=True)
        self.assertEqual([d.name for d in self.root.iterdir()], [TASK])

    def test_purge_en_echec_n_empeche_pas_l_ouverture(self):
        self.put("1201-000000-aaaa/0-vieux.txt")

        def fetch(machine, path, dest, run, name):
            dest.write_bytes(b"new")
        entry = {"name": "a.txt", "path": "C:/a.txt"}
        with mock.patch.object(Path, "unlink", side_effect=PermissionError("no")), \
                mock.patch.object(F, "fetch_remote", fetch):
            got = self.cache.get(TASK, 0, entry, {"host": "pc", "shell": "powershell"})
        self.assertEqual(got.read_bytes(), b"new")

    def test_identifiants_de_dispatch(self):
        """The pattern follows core.new_task_id: a new form of id would no longer be purged."""
        src = (ROOT / "dispatch" / "quota_routing.py").read_text(encoding="utf-8")
        self.assertRegex(src, re.escape('time.strftime("%m%d-%H%M%S-") + uuid.uuid4().hex[:4]'))
        self.assertTrue(F.TASK_DIR.fullmatch(TASK))


if __name__ == "__main__":
    unittest.main()
