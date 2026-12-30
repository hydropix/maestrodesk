"""Part of core.py (loaded by `_part`, docs/architecture.md#parts-of-corepy); it never imports core.
Reading of a task's `out.json`: final `result` object (only the appended part is read again), model of the `init`
event."""
import json
import os
from pathlib import Path


# Cache of read_output, per process: path -> (inode, end, fingerprint, line). `end` = byte following the last
# newline already read; `line` = last `result` line before `end` (bytes) or None; `fingerprint` = the 64 bytes
# before `end` (file rewritten at the same inode = read everything again). Bounded (LRU). Without it, a running task
# (no `result` yet) made out.json be re-read and decoded in full (up to ~20 MB, > 120 MB of RAM) on each call
# (maestro-events: every 15 s); with it, only the appended part is read, in OUT_CHUNK blocks.
_OUT_CACHE: dict = {}
OUT_CACHE_MAX = 512
OUT_CHUNK = 256 * 1024


def _lines_back(f, lo: int, hi: int):
    """(start, bytes) of the lines of f between lo (start of line) and hi, from last to first, read in blocks:
    the memory held is that of the longest line, not that of the file."""
    pos, carry = hi, b""
    while pos > lo:
        n = min(OUT_CHUNK, pos - lo)
        pos -= n
        f.seek(pos)
        buf = f.read(n) + carry
        parts = buf.split(b"\n")
        carry = parts[0]
        off = pos + len(buf)
        for p in reversed(parts[1:]):
            off -= len(p)
            yield off, p
            off -= 1
    yield lo, carry


def _result_obj(raw: bytes):
    line = raw.decode("utf-8", errors="replace")
    if '"type":"result"' not in line.replace(" ", ""):
        return None
    try:
        obj = json.loads(line)
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) and obj.get("type") == "result" else None


def read_output(d: Path) -> dict | None:
    """Final object of the worker: the last `result` line of out.json (stream-json stream, one JSON line per
    event; old tasks have a single object). Read from the end, then only the part appended
    since the previous call (_OUT_CACHE); a fresh object on each call (the caller may modify it)."""
    out = d / "out.json"
    key = str(out)
    try:
        f = out.open("rb")
    except OSError:
        _OUT_CACHE.pop(key, None)
        return None
    with f:
        st = os.fstat(f.fileno())
        size = st.st_size
        lo, prev = 0, None
        c = _OUT_CACHE.pop(key, None)
        if c and c[0] == st.st_ino and c[1] <= size:
            f.seek(max(0, c[1] - 64))
            if f.read(min(64, c[1])) == c[2]:
                lo, prev = c[1], c[3]
        if size == 0:
            return None
        found, end = None, None
        for off, raw in _lines_back(f, lo, size):
            if end is None:
                end = off  # 1st line returned = last line: `end` = byte following the last newline
            obj = _result_obj(raw)
            if obj is not None:
                found = (off, raw, obj)
                break
        if found and found[0] < end:
            line = found[1]  # `result` in a complete line: it becomes the reference
        else:
            end, line = (lo, prev) if found else (end, prev)  # in the unterminated final line: re-read on the next call
        f.seek(max(0, end - 64))
        _OUT_CACHE[key] = (st.st_ino, end, f.read(min(64, end)), line)
        while len(_OUT_CACHE) > OUT_CACHE_MAX:
            _OUT_CACHE.pop(next(iter(_OUT_CACHE)))
        if found:
            return found[2]
        return json.loads(prev) if prev is not None else None


def run_model(d: Path) -> str:
    """Model actually used: `init` event at the head of out.json ("claude-opus-5-6";
    suffixed "[1m]" by claude before 2.1.354); empty if absent (task not started yet, old task)."""
    out = d / "out.json"
    try:
        with out.open("rb") as f:
            head = f.read(512 * 1024).decode("utf-8", errors="replace")
    except OSError:
        return ""
    for line in head.splitlines():
        if '"subtype":"init"' in line.replace(" ", ""):
            try:
                return str(json.loads(line).get("model") or "")
            except (json.JSONDecodeError, AttributeError):
                return ""
    return ""
