"""What the Producer itself consumes, day by day, in API equivalent dollars (band of the Journal window:
docs/journal.md). Read from the transcripts of its sessions, `<session>.jsonl`, and of their sub-agents,
`<session>/subagents/**/*.jsonl`: only the part appended since the previous reading, in a thread of its own so that the
first reading (every file in full) holds no request back.

A response is written about three times in a transcript (one line per block, the same message id, the output growing):
it counts once, with the largest figures, at the local date of its first line. No file of its own: a restart of the desk
reads the transcripts again."""
import datetime as dt
import json
import statistics
import threading
import time
from pathlib import Path

import lines  # web/lines.py

KEEP_DAYS = 45        # a file not written for longer is not read, and a day further back has no figure
WAIT = 0.25           # s a request waits for the reading: enough for what was appended, not for the first one
PAUSE_EVERY = 500     # lines parsed between two short sleeps, so the other requests keep running
SPAN = 14             # days of the band
USUAL_DAYS, USUAL_MIN = 7, 3   # "usual" share: median of the 7 days before, from 3 days with a share


def _day(ts):
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def band(figures, first, events, day, today):
    """Band of the Journal: the SPAN days ending today, or at `day` when it is further back. Per day, `p` = the
    Producer's dollars (None: unknown), `t` = the tasks' (the journal's own events, at the day each task started),
    `share` = p in percent of p + t (None without p or without any spending), `open` = a task of that day has no cost
    yet, so the share is too high. `usual`: median share of the days before `day`, today never in it."""
    tasks, running = {}, set()
    for e in events:
        if e["k"] == "task":
            k = _day(e["at"])
            tasks[k] = tasks.get(k, 0.0) + (e.get("c") or 0)
            if e.get("st") in ("run", "queued"):
                running.add(k)

    def one(d):
        k = d.isoformat()
        p = figures.get(k, 0.0) if first and first <= k <= today else None
        t = tasks.get(k, 0.0)
        share = int(100 * p / (p + t) + 0.5) if p is not None and p + t > 0 else None
        return {"day": k, "p": None if p is None else round(p, 2), "t": round(t, 2), "share": share, "open": k in running}

    now = dt.date.fromisoformat(today)
    try:
        sel = dt.date.fromisoformat(day)
    except ValueError:
        sel = now
    end = now if 0 <= (now - sel).days < SPAN else min(sel, now)
    before = [one(sel - dt.timedelta(i)) for i in range(1, USUAL_DAYS + 1)]
    shares = [x["share"] for x in before if x["share"] is not None and x["day"] < today]
    return {"days": [one(end - dt.timedelta(i)) for i in range(SPAN - 1, -1, -1)],
            "usual": int(statistics.median(shares) + 0.5) if len(shares) >= USUAL_MIN else None}


class ProducerUsage:
    """`price(model, usage)`: dollars of one response from its API `usage` (the engine's price table)."""

    def __init__(self, transcripts, price):
        self.root, self.price = Path(transcripts), price
        self.lock = threading.Lock()   # the figures below, written by the reading thread, read by the requests
        self._files = {}     # path -> (inode, offset of the first line not read in full)
        self._seen = {}      # message id -> [epoch of its first line, output tokens, dollars, session]
        self._totals = {}    # (session, day) -> dollars
        self._bad = set()    # files that could not be read at the last pass
        self._thread = None
        self._parsed = 0
        self.ready = False   # every file has been read once: before that the totals are partial

    # ---------- reading (its own thread) ----------

    def refresh(self, wait=WAIT):
        """Reads what was appended, in the background; waits `wait` seconds for it at most."""
        with self.lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._scan, name="producer-usage", daemon=True)
                self._thread.start()
            thread = self._thread
        thread.join(wait)

    def _list(self):
        """(path, session) of the transcripts and of the sub-agents' files."""
        if not self.root.is_dir():
            return []
        main = [(f, f.stem) for f in self.root.glob("*.jsonl")]
        subs = [(f, f.relative_to(self.root).parts[0]) for f in self.root.glob("*/subagents/**/*.jsonl")]
        return sorted(main) + sorted(subs)

    def _scan(self):
        bad, limit = set(), time.time() - KEEP_DAYS * 86400
        try:
            files = self._list()
        except OSError:
            files, bad = [], {self.root.name}
        for path, session in files:
            try:
                st = path.stat()
                if st.st_mtime < limit:
                    continue
                self._read(path, session, st)
            except FileNotFoundError:  # removed since the listing: what was counted stays
                continue
            except OSError:
                bad.add(path.name)
        self._bad, self.ready = bad, True

    def _read(self, path, session, st):
        ino, off = self._files.get(path, (st.st_ino, 0))
        if ino != st.st_ino or st.st_size < off:  # replaced or cut: read again, the ids keep it from counting twice
            off = 0
        if st.st_size <= off:
            return
        read = lines.Lines(path, off)
        try:
            for raw in read:
                if b'"usage"' in raw and b'"assistant"' in raw:
                    self._line(raw, session)
        finally:
            self._files[path] = (st.st_ino, read.offset)

    def _line(self, raw, session):
        self._parsed += 1
        if not self._parsed % PAUSE_EVERY:
            time.sleep(0.002)
        try:
            d = json.loads(raw)
            msg = d["message"]
            usage, mid = msg["usage"], msg.get("id") or d["uuid"]
            if d.get("type") != "assistant" or not isinstance(usage, dict):
                return
            at = dt.datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).timestamp()
            out = int(usage.get("output_tokens") or 0)
            usd = float(self.price(msg.get("model"), usage))
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            return  # a damaged line, or one without these fields: the others count
        with self.lock:
            old = self._seen.get(mid)
            if old is not None:
                if out < old[1] or (out == old[1] and at >= old[0]):
                    return
                self._add(old[3], old[0], -old[2])
                at, session = min(at, old[0]), old[3]
            self._seen[mid] = [at, out, usd, session]
            self._add(session, at, usd)

    def _add(self, session, at, usd):
        key = (session, _day(at))
        self._totals[key] = self._totals.get(key, 0.0) + usd

    # ---------- figures ----------

    def figures(self, skip=(), now=None):
        """({day: dollars}, first day with a figure or None). `skip`: sessions that are not the Producer's (the tasks',
        whose cost the journal already counts)."""
        with self.lock:
            days = {}
            for (session, day), usd in self._totals.items():
                if session not in skip:
                    days[day] = days.get(day, 0.0) + usd
        if not days:
            return days, None
        floor = _day((time.time() if now is None else now) - (KEEP_DAYS - 1) * 86400)
        return days, max(min(days), floor)

    @property
    def unreadable(self):
        return sorted(self._bad)

    def __len__(self):
        return len(self._seen)
