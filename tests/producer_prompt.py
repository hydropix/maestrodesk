"""Producer prompt as deployed for the Director, for the tests that read it.

maestro/CLAUDE.md is no longer in the engine: the prompt is prompts/producer.md + the sections of
$MAESTRO_INSTANCE/producer.md (dispatch/prompts.py). The Director's overlay lives in his instance
repository: $MAESTRO_TEST_INSTANCE, else ../maestrodesk-instance next to the engine checkout; tests that need it
skip when it is absent (public checkout).
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRIVATE_INSTANCE = Path(os.environ.get("MAESTRO_TEST_INSTANCE") or ROOT.parent / "maestrodesk-instance")
HAS_INSTANCE = (PRIVATE_INSTANCE / "producer.md").exists()
SKIP_REASON = "Director's instance overlay absent ($MAESTRO_TEST_INSTANCE or ../maestrodesk-instance)"


def producer_text() -> str:
    """prompts/producer.md + the Director's overlay, rendered by dispatch/prompts.py."""
    env = {**os.environ, "MAESTRO_INSTANCE": str(PRIVATE_INSTANCE)}
    return subprocess.run([sys.executable, str(ROOT / "dispatch" / "prompts.py"), "producer"], env=env,
                          capture_output=True, check=True).stdout.decode("utf-8")
