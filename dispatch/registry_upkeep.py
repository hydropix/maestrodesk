#!/usr/bin/env python3
"""Daily upkeep of the Producer's registry (~/maestro/open-loops.json), no tokens — docs/registry.md.

  registry_upkeep.py              archive closed items, put forgotten decisions to sleep, wake those set back to `open`
  registry_upkeep.py --dry-run    print what would be done (archive check included), write nothing
  registry_upkeep.py --week       report: items put to sleep in the last 7 days (one line each), write nothing

1. Archive: `done` / `dropped` -> `<memory>/archive/open-loops-<year>.json` (JSON list, extended, field `archived`),
   except items cited by a `when` condition of a remaining item (`loop <id> closed|done|dropped`: a missing id makes the condition
   unknown in events.py).
2. Sleep: `open` -> `dormant` (+ `dormant_at`) when asked >= DORMANT_DAYS days ago (latest of `asked_at`, `date`,
   `woken_at`) and already reminded (`last_reminded`), except `keep`, `urgent`, `until`, `when`, `freeze`,
   `quota_override`, `constraint`, or a linked task still waiting (running, queued, blocked, unfiled question).
3. Wake: an `open` item that still carries `dormant_at` (set back to `open` by the Producer) -> `woken_at` = today,
   `dormant_at` removed: the delay starts again from there.
Duplicate id (a write that bypassed the check-loops.sh hook, e.g. Bash/python): exact copies are merged (first kept,
alert printed, registry rewritten); differing copies refuse the writing run (exit 1, both named); `--week` and
`--dry-run` only warn.
Writes: archive first (no duplicates), then registry; temporary file + os.replace, `.bak` = previous version,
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
STATUS = ("open", "todo", "done", "dropped", "dormant")
CLOSED = ("done", "dropped")
# Any of these fields (non-empty) forbids sleep: security / deadline / condition / freeze / prohibition
NEVER = ("keep", "urgent", "until", "when", "freeze", "quota_override", "constraint")
LOOP_ATOM = re.compile(r"\s*loop\s+(\S+)\s+(?:closed|done|dropped)\s*", re.I)  # same atom as events.ATOMS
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
        n = {k: sum(1 for a in actions if a[0] == k) for k in ("archived", "kept", "asleep", "woken")}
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
            write_atomic(apath, atext, amode, backup=araw)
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
        f"kept (cited) {n['kept']}, put to sleep {n['asleep']}, woken {n['woken']}.")
    for kind, it, why in actions:
        if kind != "archived" or dry:
            out(line(kind, it, why))
    if n["archived"]:
        out(f"Archive: {archive_path(today)}")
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
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description="Daily upkeep of the Producer's registry (docs/registry.md).")
    ap.add_argument("--dry-run", action="store_true", help="print what would be done, write nothing")
    ap.add_argument("--week", action="store_true", help="items put to sleep in the last 7 days")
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
