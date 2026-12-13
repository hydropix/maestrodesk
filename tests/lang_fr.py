"""Language of the tests that check French texts of the engine (lot 12a).

The engine's default language is `en` (dispatch/settings.py `lang`). A test module whose assertions read French texts
(messages of dispatch, the desk, prompts of the workers) pins French for its own process, and the subprocesses it
starts with os.environ, by importing this module first, before any engine module:

    import os, sys  # noqa: E401
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import lang_fr  # noqa: E402,F401  (MAESTRO_LANG=fr)

(by its folder, not as `tests.lang_fr`: test modules are also imported from other folders, e.g. a private module's
tests that reuse test_decisions).

ENV is the same setting for a subprocess started with an environment built from scratch.
"""
import os

ENV = {"MAESTRO_LANG": "fr"}
os.environ.update(ENV)
