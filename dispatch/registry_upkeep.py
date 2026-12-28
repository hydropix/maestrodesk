#!/usr/bin/env python3
"""Daily upkeep of the Producer's registry (~/maestro/open-loops.json), no tokens — docs/registry.md.

  registry_upkeep.py              archive closed items, put forgotten decisions to sleep, wake those set back to `open`
  registry_upkeep.py --dry-run    print what would be done (archive check included), write nothing
  registry_upkeep.py --week       report: items put to sleep in the last 7 days (one line each), promises without a trigger; write nothing

1. Archive: `done` / `dropped` -> `<memory>/archive/open-loops-<year>.json` (JSON list, extended, field `archived`),
   except items cited by a `when` condition of a remaining item (`loop <id> closed|done|dropped`: a missing id makes the condition
   unknown in events.py).
2. Sleep: `open` -> `dormant` (+ `dormant_at`) when asked >= DORMANT_DAYS days ago (latest of `asked_at`, `date`,
   `woken_at`) and already reminded (`last_reminded`), except `keep`, `urgent`, `until`, `when`, `freeze`,
   `quota_override`, `constraint`, or a linked task still waiting (running, queued, blocked, unfiled question).
3. Wake: an `open` item that still carries `dormant_at` (set back to `open` by the Producer) -> `woken_at` = today,
   `dormant_at` removed: the delay starts again from there.
4. Long history: `historique` of an active item (`open`, `todo`) over HISTORY_MAX characters -> oldest steps moved to
   the archive, one record per step `{"history_of": id, "n": position from 1, "step", "archived"}`; the newest stay,
   after a mark `[+12 (… 2026-12-10) → memory/archive, history_of: <id>]` (12 = steps moved so far).
Promises without a trigger (`todo` without `when`, quiet for more than STALE_DAYS days) are only reported, never changed:
end of every report, and SessionStart hook (open-loops.sh, which calls `stale_text`).
Duplicate id (a write that bypassed the check-loops.sh hook, e.g. Bash/python): exact copies are merged (first kept,
alert printed, registry rewritten); differing copies refuse the writing run (exit 1, both named); `--week` and
`--dry-run` only warn.
Writes: archive first (no duplicates, read back and compared), then registry; temporary file + os.replace, `.bak` = previous version,
permissions kept, JSON validated again (rules of check-loops.sh); registry changed between read and write (the
Producer writes it without a lock) -> everything is redone, up to 3 times.
Output is operator output (cron log, the Producer's consolidation): plain English.
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import tempfile
from pathlib import Path

HOME = Path.home()
LOOPS = Path(os.environ.get("MAESTRO_OPEN_LOOPS", HOME / "maestro/open-loops.json"))
TRANSCRIPTS = Path(os.environ.get("MAESTRO_TRANSCRIPTS", HOME / ".claude/projects/-home-maestro-maestro"))
MEM = Path(os.environ.get("MAESTRO_MEMORY", TRANSCRIPTS / "memory"))  # same default as web/app.py MEMORY_DIR
ARCHIVE_DIR = MEM / "archive"
DORMANT_DAYS = int(os.environ.get("MAESTRO_DORMANT_DAYS", "10"))
STALE_DAYS = int(os.environ.get("MAESTRO_STALE_DAYS", "7"))  # 0 = off; read by the SessionStart hook too
# Over 4000 characters (open_loops.MAX_TEXT) the desk no longer shows the end of a history, i.e. its newest steps
HISTORY_MAX = int(os.environ.get("MAESTRO_HISTORY_MAX", "3000"))  # 0 = off
STATUS = ("open", "todo", "done", "dropped", "dormant")
CLOSED = ("done", "dropped")
# Any of these fields (non-empty) forbids sleep: security / deadline / condition / freeze / prohibition
NEVER = ("keep", "urgent", "until", "when", "freeze", "quota_override", "constraint")
LOOP_ATOM = re.compile(r"\s*loop\s+(\S+)\s+(?:closed|done|dropped)\s*", re.I)  # same atom as events.ATOMS
# Durable by nature: no trigger expected. Not NEVER: `keep` / `urgent` promises are the last ones to hide, and
# `until` alone wakes nobody
DURABLE = ("constraint", "freeze", "quota_override")
STEP_SEP = re.compile(r"\s+\|\s+")  # same split as the desk (histSteps, app.js)
STEP_DATE = re.compile(r"\W*(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}(?:/\d{2,4})?)\b")
MOVED = re.compile(r"\[\+(\d+)(?: \(… ([^)]*)\))? → memory/archive, history_of: .*\]")
WAITING = ("running", "queued", "needs_input")


class Refused(Exception):
    """Registry or archive unreadable / invalid: nothing is written."""


def parse_date(s):
    try:
        return dt.date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def validate(data, what="registry", dups=None):
    """Same rules as maestro/.claude/hooks/check-loops.sh. dups: list -> a duplicate id is appended there
    (its index) instead of refused."""
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise Refused(f"{what}: an object with an 'items' list is required")
    seen = set()
    for n, it in enumerate(data["items"]):
        if not isinstance(it, dict):
            raise Refused(f"{what}: item #{n + 1} is not an object")
        iid = it.get("id")
        if not isinstance(iid, str) or not iid.strip():
            raise Refused(f"{what}: item #{n + 1} has no 'id'")
        if iid in seen:
            if dups is not None:
                dups.append(n)
                continue
            raise Refused(f"{what}: duplicate id '{iid}'")
        seen.add(iid)
        if it.get("status") not in STATUS:
            raise Refused(f"{what}: item '{iid}' has status '{it.get('status')}'")


def atoms(c):
    if isinstance(c, str):
        yield c
    elif isinstance(c, dict):
        for k in ("all", "any", "not"):
            if k in c:
                yield from atoms(c[k])
    elif isinstance(c, list):
        for x in c:
            yield from atoms(x)


def cited(items):
    """Ids cited by `loop <id> closed|done|dropped` in the conditions of the given items."""
    out = set()
    for it in items:
        for a in atoms(it.get("when")):
            if m := LOOP_ATOM.fullmatch(a):
                out.add(m[1])
    return out


def task_waiting(tid):
    """Is the linked task still waiting (running, queued, blocked, unfiled question)? In doubt: yes."""
    if not tid:
        return False
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import core  # noqa: PLC0415  (creates ~/.dispatch/tasks: only when an item has a task)
        d = core.TASKS / str(tid)
        if not (d / "meta.json").exists():
            return False  # purged or unknown task: nothing waits
        st = core.state_of(d)
        if st == "needs_input" and core.read_meta(d).get("dismissed"):
            return False
        return st in WAITING
    except Exception:  # noqa: BLE001
        return True


def since(it):
    """Start of the sleep delay: latest of asked_at, date, woken_at."""
    ds = [d for d in (parse_date(it.get(k)) for k in ("asked_at", "date", "woken_at")) if d]
    return max(ds) if ds else None


def why_awake(it, today, waiting=task_waiting):
    """None if the `open` item must go to sleep, otherwise the reason (short text)."""
    for k in NEVER:
        if it.get(k):
            return k
    if not parse_date(it.get("last_reminded")):
        return "never reminded"
    start = since(it)
    if not start:
        return "unreadable date"
    if (today - start).days < DORMANT_DAYS:
        return f"{(today - start).days} d"
    if waiting(it.get("task_id")):
        return "task waiting"
    return None


def last_activity(it, today):
    """Latest readable date of a promise; None if none is. A future date is no activity (a deadline, a typo): ignored."""
    ds = [d for d in (parse_date(it.get(k)) for k in ("asked_at", "date", "woken_at", "last_reminded")) if d and d <= today]
    return max(ds, default=None)


def stale(items, today=None):
    """Promises without a trigger: [(item, days since the last activity)], oldest first, then the undated ones (None):
    in doubt a promise is reported, never left out."""
    today = today or dt.date.today()
    if STALE_DAYS <= 0:
        return []
    rows = []
    for it in items:
        if it.get("status") != "todo" or it.get("when") or any(it.get(k) for k in DURABLE):
            continue
        d = last_activity(it, today)
        if d is None or (today - d).days > STALE_DAYS:
            rows.append((it, (today - d).days if d else None))
    return sorted(rows, key=lambda r: (r[1] is None, -(r[1] or 0)))


def stale_text(rows, room=600):
    """One line: count, then as many ids as fit in `room` UTF-8 bytes (None = all). "" if there is nothing to say."""
    if not rows:
        return ""
    undated = sum(1 for _, n in rows if n is None)
    s = (f"Promises without a trigger: {len(rows)} `todo` with no `when`, quiet for more than {STALE_DAYS} days"
         + (f" ({undated} undated)" if undated else "") + ". Give each a `when`, do it, or close it. Oldest first: ")
    for k, (it, n) in enumerate(rows):
        one = ("" if k == 0 else ", ") + f"{it.get('id')} ({f'{n} d' if n is not None else 'undated'})"
        if room is not None and len((s + one).encode()) > room - 20:  # 20: "… + n more"
            return s + f" … + {len(rows) - k} more"
        s += one
    return s


def shorten(it, today):
    """Moves the oldest steps of a too long `historique` out of `it` (modified) -> archive records, [] if nothing moves.
    The newest steps stay, up to half of HISTORY_MAX (not one move per day), at least the last one; a step is never cut.
    `n` is absolute: a run that starts again after the archive was written makes the same records (ignored as duplicates)."""
    h = it.get("historique")
    if HISTORY_MAX <= 0 or not isinstance(h, str) or len(h) <= HISTORY_MAX:
        return []
    steps = [s for s in STEP_SEP.split(h.strip()) if s]
    before, date = 0, None
    if steps and (m := MOVED.fullmatch(steps[0])):
        before, date = int(m[1]), m[2]
        steps = steps[1:]
    cut, size = len(steps) - 1, len(steps[-1]) if steps else 0
    while cut > 0 and size + len(steps[cut - 1]) + 3 <= HISTORY_MAX // 2:
        cut -= 1
        size += len(steps[cut]) + 3
    if cut <= 0:
        return []
    for s in steps[:cut]:  # a kept step may hold only a time: the mark carries the last date moved
        if m := STEP_DATE.match(s):
            date = m[1]
    mark = f"[+{before + cut}{f' (… {date})' if date else ''} → memory/archive, history_of: {it['id']}]"
    it["historique"] = " | ".join([mark, *steps[cut:]])
    return [{"history_of": it["id"], "n": before + n, "step": s, "archived": today.isoformat()}
            for n, s in enumerate(steps[:cut], 1)]


def plan(data, today, waiting=task_waiting):
    """-> (new registry, items to archive, log of actions). `data` is not modified."""
    items = [dict(i) for i in data["items"]]
    keep_ids = cited([i for i in items if i.get("status") not in CLOSED])
    actions, archive, remain = [], [], []
    for it in items:
        st = it.get("status")
        if st in CLOSED:
            if it["id"] in keep_ids:
                actions.append(("kept", it, "cited by a loop … condition"))
                remain.append(it)
            else:
                archive.append({**it, "archived": today.isoformat()})
                actions.append(("archived", it, st))
            continue
        if st == "open" and it.get("dormant_at"):
            it.pop("dormant_at")
            it["woken_at"] = today.isoformat()
            actions.append(("woken", it, "set back to open"))
        elif st == "open":
            if (why_awake(it, today, waiting)) is None:
                it["status"], it["dormant_at"] = "dormant", today.isoformat()
                actions.append(("asleep", it, f"asked {it.get('asked_at') or it.get('date')}, reminded {it.get('last_reminded')}"))
        if it.get("status") in ("open", "todo"):
            size = len(str(it.get("historique") or ""))
            if moved := shorten(it, today):
                archive += moved
                actions.append(("shortened", it, f"history {size} -> {len(it['historique'])} characters, {len(moved)} step(s) moved"))
        remain.append(it)
    return {**data, "items": remain}, archive, actions


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


def write_atomic(path: Path, text: str, mode=None, backup: bytes | None = None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup is not None:
        _replace(path.with_name(path.name + ".bak"), backup, mode)
    _replace(path, text.encode("utf-8"), mode)


def _replace(path, raw, mode):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def archive_path(today):
    return ARCHIVE_DIR / f"open-loops-{today.year}.json"


def merge_archive(path: Path, new: list[dict]):
    """-> (full text, number added, previous bytes or None). Archive = JSON list; exact duplicate ignored."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raw, old = None, []
    else:
        try:
            old = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as e:
            raise Refused(f"archive {path} unreadable ({e})") from None
        if not isinstance(old, list):
            raise Refused(f"archive {path}: a JSON list is required")
    strip = lambda d: json.dumps({k: v for k, v in d.items() if k != "archived"}, sort_keys=True, ensure_ascii=False)  # noqa: E731
    have = {strip(d) for d in old if isinstance(d, dict)}
    add = [d for d in new if strip(d) not in have]
    return dump(old + add), len(add), raw


def same(a, b):
    return json.dumps(a, sort_keys=True, ensure_ascii=False) == json.dumps(b, sort_keys=True, ensure_ascii=False)


def dedupe(data, strict=True, out=print):
    """Duplicate ids -> (data without the exact copies, number removed). An exact copy is dropped with an alert;
    differing copies: Refused if strict, otherwise a warning and the first one kept (read-only reports)."""
    dups = []
    validate(data, dups=dups)
    if not dups:
        return data, 0
    items, first, drop = data["items"], {}, set()
    for n, it in enumerate(items):
        first.setdefault(it["id"], n)
    for n in dups:
        it, ref = items[n], items[first[items[n]["id"]]]
        if same(it, ref):
            drop.add(n)
            out(f"ALERT: duplicate id '{it['id']}' (exact copy): merged. The registry was written outside the "
                "Edit/Write check (Bash/python?).")
        elif strict:
            raise Refused(f"registry: duplicate id '{it['id']}' with different contents (items #{first[it['id']] + 1} "
                          f"and #{n + 1}): keep one, then run again")
        else:
            drop.add(n)
            out(f"WARNING: duplicate id '{it['id']}' with different contents (items #{first[it['id']] + 1} and "
                f"#{n + 1}): the first one is read here; the daily upkeep refuses to write until one is removed.")
    return {**data, "items": [it for n, it in enumerate(items) if n not in drop]}, len(drop)


def read_registry(strict=True, out=print):
    """-> (data, raw bytes, signature, mode, exact duplicates merged)."""
    raw = LOOPS.read_bytes()
    st = LOOPS.stat()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise Refused(f"registry {LOOPS} unreadable ({e})") from None
    data, merged = dedupe(data, strict, out)
    return data, raw, (st.st_mtime_ns, st.st_size), st.st_mode & 0o777, merged


def line(kind, it, why=""):
    q = " ".join(str(it.get("question") or it.get("label") or "").split())
    q = q if len(q) <= 110 else q[:109] + "…"
    return f"- {kind} [{it['id']}] {it.get('project') or '?'} · {q}" + (f" ({why})" if why else "")


def run(today=None, dry=False, waiting=task_waiting, out=print):
    today = today or dt.date.today()
    for attempt in range(3):
        data, raw, sig, mode, merged = read_registry(strict=not dry, out=out)
        new, to_archive, actions = plan(data, today, waiting)
        n = {k: sum(1 for a in actions if a[0] == k) for k in ("archived", "kept", "asleep", "woken", "shortened")}
        if dry:
            if to_archive:  # the real run would refuse an unreadable archive: say it now
                merge_archive(archive_path(today), to_archive)
            break
        if not (to_archive or n["asleep"] or n["woken"] or merged):
            break
        text = dump(new)
        validate(json.loads(text))
        apath = archive_path(today)
        if to_archive:
            atext, _added, araw = merge_archive(apath, to_archive)
            json.loads(atext)
            amode = apath.stat().st_mode & 0o777 if araw is not None else 0o644
            try:
                write_atomic(apath, atext, amode, backup=araw)
                written = apath.read_bytes()
            except OSError as e:
                raise Refused(f"archive {apath} not written ({e}): registry left as it was") from None
            if written != atext.encode("utf-8"):
                raise Refused(f"archive {apath} read back different: registry left as it was")
        st = LOOPS.stat()
        if (st.st_mtime_ns, st.st_size) != sig or LOOPS.read_bytes() != raw:
            out(f"Registry changed during the upkeep (attempt {attempt + 1}/3): starting again.")
            continue
        write_atomic(LOOPS, text, mode, backup=raw)
        break
    else:
        raise Refused("registry changed at every attempt: nothing written (the archive, without duplicates, is up to date)")
    head = "Dry run (nothing written)" if dry else "Registry upkeep"
    out(f"{head} {today}: {len(data['items'])} item(s) -> {len(new['items'])}; archived {n['archived']}, "
        f"kept (cited) {n['kept']}, put to sleep {n['asleep']}, woken {n['woken']}, histories shortened {n['shortened']}.")
    for kind, it, why in actions:
        if kind != "archived" or dry:
            out(line(kind, it, why))
    if to_archive:
        out(f"Archive: {archive_path(today)}")
    if s := stale_text(stale(new["items"], today)):
        out(s)
    return actions


def week(today=None, days=7, out=print):
    """Report for the weekly consolidation: items put to sleep in the last `days` days."""
    today = today or dt.date.today()
    data = read_registry(strict=False, out=out)[0]
    rows = [i for i in data["items"] if i.get("status") == "dormant" and (d := parse_date(i.get("dormant_at")))
            and (today - d).days < days]
    rows.sort(key=lambda i: i.get("dormant_at"))
    out(f"Put to sleep from {today - dt.timedelta(days=days - 1)} to {today}: {len(rows)}"
        + (" (to wake one: status -> open)." if rows else "."))
    for i in rows:
        out(f"- {i['dormant_at']} [{i['id']}] {i.get('project') or '?'} · asked {i.get('asked_at') or i.get('date') or '?'}"
            f" · {' '.join(str(i.get('question') or '').split())[:120]}")
    total = sum(1 for i in data["items"] if i.get("status") == "dormant")
    out(f"Dormant in total: {total}.")
    if s := stale_text(stale(data["items"], today), room=2000):
        out(s)
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description="Daily upkeep of the Producer's registry (docs/registry.md).")
    ap.add_argument("--dry-run", action="store_true", help="print what would be done, write nothing")
    ap.add_argument("--week", action="store_true", help="items put to sleep in the last 7 days, promises without a trigger")
    a = ap.parse_args(argv)
    try:
        if a.week:
            week()
        else:
            run(dry=a.dry_run)
    except FileNotFoundError:
        print(f"No registry ({LOOPS}): nothing to do.")
    except Refused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
