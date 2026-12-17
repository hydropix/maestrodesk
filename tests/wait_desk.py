"""Shared by the tests that start web/app.py: wait until the desk answers, and fail at once, with a clear
message, when it refuses (401/403): the test runs with the real config (web_auth), outside tests/isolated.sh."""
import time
import urllib.error
import urllib.request

NOT_ISOLATED = "isolation absente : lance via tests/isolated.sh"


def wait_desk(base, tries=100, on_refused=None):
    """True once /api/presence answers; RuntimeError(NOT_ISOLATED) on 401/403 (no retry, after on_refused()); False after the tries."""
    for _ in range(tries):
        try:
            urllib.request.urlopen(base + "/api/presence", timeout=1)
            return True
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                if on_refused:
                    on_refused()  # the caller stops the server it started
                raise RuntimeError(NOT_ISOLATED) from None
            time.sleep(0.1)
        except OSError:
            time.sleep(0.1)
    return False
