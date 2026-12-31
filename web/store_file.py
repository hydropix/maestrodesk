"""Files of the small stores of the desk (answered, todo, postits, mindmaps, boxes): one JSON file next to layout.json, looked for in
several folders (~/.dispatch/web, fall back to ~/.dispatch/files). Each store keeps its data, its checks, its lock and the text of its
errors. Not here: layout.py (rotating backups, one entry per screen class), answer_queue.py (removes the other copies), desk.py."""
import json
import locale
import os
import sys
import time
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "dispatch")  # dispatch/i18n.py: texts of the engine
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402


def write(paths, body, encoding="utf-8", unsaved=()):
    """Atomic write into the first writable folder -> None, or [(path, OSError)] when there is none: nothing changed, no temporary
    file left. encoding None = that of the host. unsaved (set of read_newest): files renamed to <name>.illisible-<date> first, not replaced."""
    errors = []
    for path in paths:
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(body, encoding=encoding)
            if path in unsaved and path.is_file():
                kept = _aside(path)
                path.replace(kept)
                unsaved.discard(path)
                _report(i18n.t("srv.invalide_copie_gardee", path, kept))
            tmp.replace(path)
            return None
        except OSError as e:
            errors.append((path, e))
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    return errors


def _aside(path):
    return path.with_name(f"{path.name}.illisible-{time.strftime('%Y%m%d-%H%M%S')}")


def _report(text):
    """To the journal of the service -> text."""
    print(text, file=sys.stderr, flush=True)
    return text


def read_items(paths, valid):
    """{key: entry} of the first file that has an "items" object (even empty), without the entries refused by valid(key, entry).
    Absent, unreadable or invalid files are skipped."""
    for path in paths:
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        items = d.get("items") if isinstance(d, dict) else None
        if isinstance(items, dict):
            return {k: v for k, v in items.items() if valid(k, v)}
    return {}


def _rev(d):
    """Its "rev" (absent = 0), None if it is not a number."""
    try:
        return int(d.get("rev") or 0)
    except (TypeError, ValueError, OverflowError):
        return None


def read_newest(paths, field, valid, encoding="utf-8"):
    """({"rev", "at", field: [entry], "dead": [id]}, doubt, unsaved) of the file with the highest "rev" (the first one on a tie),
    without the entries refused by valid(entry); rev 0 and empty if there is none. encoding None = that of the host.
    A damaged file (not text, not JSON, not one of ours, "rev" that is not a number: it counts as 0) is copied as it is to
    <name>.illisible-<date> and reported in the journal. doubt: that report, None if all is well; unsaved: the files that could
    be neither read nor copied, for write()."""
    best, doubt, unsaved = None, None, set()
    for path in paths:
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            continue
        except OSError as e:
            doubt = _report(i18n.t("srv.illisible_raison", path, e.strerror or e))
            unsaved.add(path)
            continue
        try:
            d = json.loads(raw.decode(encoding or locale.getpreferredencoding(False)))
        except ValueError:
            d = None
        ours = isinstance(d, dict) and isinstance(d.get(field), list)
        rev = _rev(d) if ours else None
        if rev is None:
            kept = _aside(path)
            try:
                kept.write_bytes(raw)
            except OSError as e:
                kept = i18n.t("srv.impossible", e.strerror or e)
                unsaved.add(path)
            doubt = _report(i18n.t("srv.invalide_copie_gardee", path, kept))
        if ours and (best is None or (rev or 0) > best["rev"]):
            best = {"rev": rev or 0, "at": d.get("at"),
                    field: [x for x in d[field] if valid(x)],
                    "dead": [x for x in d.get("dead") or [] if isinstance(x, str)]}
    return best or {"rev": 0, "at": None, field: [], "dead": []}, doubt, unsaved
