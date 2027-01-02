"""Wall clock of a test process, and of the desk it starts, that never goes back.

The clock of WSL steps back now and then (docs/pitfalls.md): a test that orders events by date (queue, transcript against
note) then sees the second one first. Import this module by its folder, like lang_fr, before the engine modules: from there
time.time() of the process follows the monotonic clock.

    import steady_clock  # noqa: E402,F401

A server started by the test reads its own clock: start it through this file, and it follows the same one (ENV).

    [python, steady_clock.__file__, "web/app.py", *args]

What still reads the clock of the machine: dt.datetime.now(), time.strftime() without a date, and the dates the kernel gives
to files. A file whose date is compared with time.time() is therefore dated by stamp() after each write, or written by put()
when a server may read it meanwhile.
"""
import os
import runpy
import sys
import time
from pathlib import Path

ENV = "MAESTRO_TEST_CLOCK"  # time of day minus monotonic clock (the same for every process), handed to the children
_AHEAD = float(os.environ.get(ENV) or time.time() - time.monotonic())
os.environ[ENV] = repr(_AHEAD)


def now():
    return _AHEAD + time.monotonic()


time.time = now


def stamp(path):
    t = now()
    os.utime(path, (t, t))


def put(path, text):
    """Writes a file that appears whole and already dated."""
    path = Path(path)
    part = path.with_name(path.name + ".part")
    part.write_text(text, encoding="utf-8")
    stamp(part)
    part.replace(path)


if __name__ == "__main__":
    sys.argv = sys.argv[1:]
    sys.path[0] = os.path.dirname(os.path.abspath(sys.argv[0]))
    runpy.run_path(sys.argv[0], run_name="__main__")
