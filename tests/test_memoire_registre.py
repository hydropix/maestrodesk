"""Registry of the Memory window (/api/memory, maestro_memory) read in full.
A registry of more than 256 KB (MEMORY_TEXT_MAX) was truncated -> unreadable JSON -> empty Registry tab (2026-12-11).
Temporary file only. Run: python3 -m unittest discover tests
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from test_layout import VENV_PY  # noqa: E402

PROBE = """
import json, sys
sys.path[:0] = [sys.argv[1] + '/web', sys.argv[1] + '/dispatch']
import app
print(json.dumps([i['status'] for i in app.maestro_memory()['loops']['items']]))
"""


@unittest.skipUnless(Path(VENV_PY).exists(), "venv de dispatch absent")
class RegistreGros(unittest.TestCase):
    def test_registre_de_plus_de_256_ko(self):
        items = [{"id": f"i{n}", "status": "done", "question": "x" * 900} for n in range(400)]
        items += [{"id": "ouvert", "status": "open", "question": "?", "constraint": True,
                   "when": {"all": ["director at maison", "task x done"]}}]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "open-loops.json"
            p.write_text(json.dumps({"_doc": "test", "items": items}))
            self.assertGreater(p.stat().st_size, 256 * 1024)
            env = {**os.environ, "MAESTRO_OPEN_LOOPS": str(p), "MAESTRO_MEMORY": d}
            out = subprocess.run([str(VENV_PY), "-c", PROBE, str(ROOT)], env=env, capture_output=True,
                                 text=True, timeout=60, cwd=d)
            self.assertEqual(out.returncode, 0, out.stderr)
            st = json.loads(out.stdout.strip().splitlines()[-1])
            self.assertEqual(len(st), 401)
            self.assertEqual(st[-1], "open")


if __name__ == "__main__":
    unittest.main()
