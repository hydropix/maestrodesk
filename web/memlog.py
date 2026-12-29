"""Memory record of the desk service: every EVERY s, one line in `web-memory.jsonl` next to layout.json (docs/architecture.md#memory-record).

A line = date, uptime, RssAnon / RssFile (kB), threads, live Python blocks, then the number of entries of the main
caches: numbers only, never an id, a title nor a text. RssAnon that grows while `blocks` and the caches stay flat =
memory freed but not returned by malloc; all growing together = something is really kept.
Bounded to KEEP lines, replaced atomically. No /proc/self/status with RssAnon (not Linux) = nothing at all. A probe only
reads what is already in memory: it must never build the cache it measures."""
import datetime as dt
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

NAME = "web-memory.jsonl"
EVERY = 600        # s
KEEP = 7 * 144     # lines: 7 days
STATUS = Path("/proc/self/status")
FIELDS = {"RssAnon": "anon_kb", "RssFile": "file_kb", "Threads": "threads"}


def status(path=STATUS):
    """{anon_kb, file_kb, threads} of this process, {} where the system does not give them."""
    try:
        text = Path(path).read_text(encoding="ascii", errors="replace")
    except OSError:
        return {}
    got = {FIELDS[k]: int(v) for k, v in re.findall(r"^(\w+):\s+(\d+)", text, re.M) if k in FIELDS}
    return got if "anon_kb" in got else {}


class Recorder:
    def __init__(self, paths, probes, status_path=STATUS, clock=time.time, keep=KEEP):
        """paths: files in order of preference (the first writable one is used); probes: {name: function -> int}."""
        self.paths, self.probes = [Path(p) for p in paths], probes
        self.status_path, self.clock, self.keep = status_path, clock, keep
        self.started = clock()

    @classmethod
    def beside(cls, layout_paths, probes, **kw):
        return cls([Path(p).with_name(NAME) for p in layout_paths], probes, **kw)

    def sample(self):
        """One line (dict), None outside Linux. A probe that fails gives null and stops nothing."""
        mem = status(self.status_path)
        if not mem:
            return None
        now, caches = self.clock(), {}
        for name, fn in self.probes.items():
            try:
                caches[name] = int(fn())
            except Exception:  # noqa: BLE001  (cache changed by another thread, or absent from another version)
                caches[name] = None
        return {"at": dt.datetime.fromtimestamp(now, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "up": round(now - self.started), **mem, "blocks": sys.getallocatedblocks(), "caches": caches}

    def record(self):
        """Adds a line to the file; False if there is nothing to write or nowhere to write it."""
        row = self.sample()
        if row is None:
            return False
        for path in self.paths:
            tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
            try:
                old = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text("\n".join([*old, json.dumps(row)][-self.keep:]) + "\n", encoding="utf-8")
                tmp.replace(path)
                return True
            except (OSError, ValueError):
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
        return False

    def loop(self, every=EVERY):
        while True:
            try:
                self.record()
            except Exception as e:  # noqa: BLE001  (a measure never disturbs the desk)
                print(f"memlog: {e!r}", file=sys.stderr, flush=True)
            time.sleep(every)

    def start(self):
        """Background thread; None outside Linux (no thread, no file)."""
        if not status(self.status_path):
            return None
        th = threading.Thread(target=self.loop, daemon=True, name="memlog")
        th.start()
        return th
