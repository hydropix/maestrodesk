"""Files of the small stores of the desk (answered, todo, postits, mindmaps, boxes): one JSON file next to layout.json, looked for in
several folders (~/.dispatch/web, fall back to ~/.dispatch/files). Each store keeps its data, its checks, its lock and the text of its
errors. Not here: layout.py (rotating backups, one entry per screen class), answer_queue.py (removes the other copies), desk.py."""
import json
import os
import time
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "dispatch")  # dispatch/i18n.py: texts of the engine
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402


def write(paths, body, encoding="utf-8"):
    """Atomic write into the first writable folder -> None, or [(path, OSError)] when there is none: nothing changed, no temporary
    file left. encoding None = that of the host."""
    errors = []
    for path in paths:
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(body, encoding=encoding)
            tmp.replace(path)
            return None
        except OSError as e:
            errors.append((path, e))
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    return errors


def set_aside(path, raw, encoding="utf-8"):
    """Invalid file set aside before being rewritten (manual recovery) -> path or failure reason."""
    dest = path.with_name(f"{path.name}.illisible-{time.strftime('%Y%m%d-%H%M%S')}")
    try:
        dest.write_text(raw, encoding=encoding)
        return str(dest)
    except OSError as e:
        return i18n.t("srv.impossible", e.strerror or e)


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


def read_newest(paths, field, valid, invalid):
    """{"rev", "at", field: [entry], "dead": [id]} of the file with the highest "rev" (the first one on a tie), without the entries
    refused by valid(entry); rev 0 and empty if there is none. invalid(path, raw): called for a file that is not one of ours."""
    best = None
    for path in paths:
        try:
            raw = path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            continue  # absent or unreadable: the other copy, else empty
        try:
            d = json.loads(raw)
        except ValueError:
            d = None
        if not (isinstance(d, dict) and isinstance(d.get(field), list)):
            invalid(path, raw)
            continue
        if best is None or int(d.get("rev") or 0) > best["rev"]:
            best = {"rev": int(d.get("rev") or 0), "at": d.get("at"),
                    field: [x for x in d[field] if valid(x)],
                    "dead": [x for x in d.get("dead") or [] if isinstance(x, str)]}
    return best or {"rev": 0, "at": None, field: [], "dead": []}
