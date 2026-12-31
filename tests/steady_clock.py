"""Wall clock of a test process that never goes back.

The clock of WSL steps back now and then (0.4 s, about once a minute, measured on 2026-12-31): a test that orders events by
date (queue, transcript against note) then sees the second one first. Import this module by its folder, like lang_fr, before
the engine modules: from there time.time() of the process follows the monotonic clock.

    import steady_clock  # noqa: E402,F401

What still reads the clock of the machine: dt.datetime.now(), time.strftime() without a date, and the dates the kernel gives
to files. A file whose date is compared with time.time() is therefore dated by stamp() after each write.
"""
import os
import time

_WALL, _MONO = time.time(), time.monotonic()


def now():
    return _WALL + time.monotonic() - _MONO


time.time = now


def stamp(path):
    t = now()
    os.utime(path, (t, t))
