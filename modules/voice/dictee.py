"""Dictation corrections list as seen from the desk (« Dictée » tab of the Memory window).

The file is written by Maestro and read by maestro-voice (voice/corrections.py, same path and
format). The desk only does three things (docs/modules.md#shipped-modules):
  - read it to display it (public);
  - delete an entry at the Director's request (delete): .bak backup alongside, atomic write,
    voice rereads it by itself (modification date changed); its variants go to the refusals
    (dictee-refus.json): corrections.py --propose never adds them back;
  - keep count of the replacements voice sends back with each dictation (count), in a small
    separate file: voice is not allowed to write anywhere, and Maestro's file is never
    rewritten for that;
  - tell Maestro about the replacements of a dictated message (note): « [corrections : « a » → « b »] »
    at the end of the message, hidden on display (app.unpaste, docs/modules.md#shipped-modules).

Folder ~/.dispatch/files (ReadWritePaths of maestro-web, root never purged by the cache).
Standard library only.
"""
import datetime as dt
import json
import os
import re
import threading
from pathlib import Path
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

PATH = Path(os.environ.get("MAESTRO_DICTEE_CORRECTIONS",
                           str(Path.home() / ".dispatch" / "files" / "dictee-corrections.json")))
STATS = Path(os.environ.get("MAESTRO_DICTEE_STATS", str(PATH.with_name("dictee-stats.json"))))
REFUS = Path(os.environ.get("MAESTRO_DICTEE_REFUS", str(PATH.with_name("dictee-refus.json"))))  # same as voice/corrections.py
# Private journal of the dictated messages: text heard and text sent (replayed by voice/backfill.py --journal)
JOURNAL = Path(os.environ.get("MAESTRO_DICTEE_JOURNAL", str(PATH.with_name("dictee-retouches.jsonl"))))
JOURNAL_MAX = 2 * 1024 * 1024   # beyond that, the older half is dropped
# List to check, written each night by voice/backfill.py --suspects
SUSPECTS = Path(os.environ.get("MAESTRO_DICTEE_SUSPECTS", str(PATH.with_name("dictee-suspects.json"))))
SUSPECTS_SHOWN = 50
_KEY = lambda v: " ".join(re.split(r"[\s\-‐‑]+", str(v).strip())).casefold()   # same as voice/corrections.py _key
MAX_BYTES = 16 * 1024 * 1024  # same safety limit as voice/corrections.py; no cap on entries
LOCK = threading.Lock()
FIX_MAX = 20     # replacements quoted at most in a note
FIX_LEN = 80     # characters per quoted text
# Note appended to a dictated message, hidden on display (same principle as « (depuis : …) »)
FIX_NOTE = re.compile(r"\s*" + i18n.alt("corrections") + r"[^\[\]\n]{1,4000}\]\s*$")  # every language


def _fix_text(v):
    """Text quoted in the note: one line, no brackets or French quotation marks (the note stays readable
    and always recognized by FIX_NOTE)."""
    v = " ".join(str(v).split())
    for a, b in (("[", "("), ("]", ")"), ("«", '"'), ("»", '"')):
        v = v.replace(a, b)
    return v[:FIX_LEN]


def note(text, fixes):
    """Note « [corrections : « Cloud Code » → « Claude Code » ; …] » of the dictation replacements
    still visible in the message (text edited by the Director: a « vers » that no longer appears is not
    quoted), without duplicates; "" if there are none (nothing is added)."""
    if not isinstance(fixes, list) or not text:
        return ""
    seen, parts = set(), []
    for f in fixes:
        if not isinstance(f, dict) or not isinstance(f.get("de"), str) or not isinstance(f.get("vers"), str):
            continue
        de, vers = _fix_text(f["de"]), _fix_text(f["vers"])
        if not de or not vers or (de.casefold(), vers.casefold()) in seen:
            continue
        words = f["vers"].split()
        if not words or not re.search(r"(?<!\w)" + r"\s+".join(map(re.escape, words)) + r"(?!\w)", text, re.IGNORECASE):
            continue
        seen.add((de.casefold(), vers.casefold()))
        parts.append(f"« {de} » → « {vers} »" if i18n.lang() == "fr" else f'"{de}" → "{vers}"')
        if len(parts) >= FIX_MAX:
            break
    return i18n.marker("corrections", (" ; " if i18n.lang() == "fr" else "; ").join(parts)) if parts else ""


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _read(path):
    """JSON content of a regular file (not a link); FileNotFoundError if missing."""
    if path.is_symlink():
        raise ValueError(i18n.t("m_voice.lien_symbolique_refuse"))
    with path.open("rb") as f:
        raw = f.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError(i18n.t("srv.fichier_trop_gros"))
    return json.loads(raw)


def _write(path, text, mode=None):
    """Atomic write: temporary file in the same folder, then rename (permissions kept)."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as f:
            if mode is not None:
                os.fchmod(f.fileno(), mode)
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _dump(data):
    """Same layout as Maestro's: one correction per line."""
    parts = []
    for k, v in data.items():
        if k == "corrections":
            rows = ",\n".join("    " + json.dumps(e, ensure_ascii=False) for e in v)
            parts.append(f'  "corrections": [\n{rows}\n  ]' if rows else '  "corrections": []')
        else:
            parts.append(f"  {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}")
    return "{\n" + ",\n".join(parts) + "\n}\n"


def _stats():
    try:
        uses = _read(STATS).get("uses")
    except (OSError, ValueError, AttributeError):
        return {}
    return uses if isinstance(uses, dict) else {}


def _texts(v):
    if isinstance(v, str):
        v = [v]
    return [str(x)[:200] for x in v if isinstance(x, (str, int, float))] if isinstance(v, list) else []


def public():
    """{path, mtime, entries:[{i, de, vers, ajoute, vu, auto, faux, uses, last_used, ok}], error} for /api/memory
    (vu = uses = real uses, dictee-stats.json; auto = learnt by corrections.py --propose)."""
    out = {"path": str(PATH).replace(str(Path.home()), "~", 1), "mtime": None, "entries": [], "error": None}
    try:
        st = PATH.stat()
        out["mtime"] = dt.datetime.fromtimestamp(st.st_mtime, dt.timezone.utc).isoformat()
        data = _read(PATH)
        items = data.get("corrections") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise ValueError(i18n.t("m_voice.objet_corrections_attendu"))
    except FileNotFoundError:
        out["error"] = "absent"
        return out
    except (OSError, ValueError) as e:
        out["error"] = i18n.t("m_voice.illisible", e)
        return out
    uses = _stats()
    for i, e in enumerate(items):
        e = e if isinstance(e, dict) else {}
        vers = e.get("vers") if isinstance(e.get("vers"), str) else ""
        u = uses.get(vers.strip()) if vers.strip() else None
        u = u if isinstance(u, dict) else {}
        out["entries"].append({
            "i": i, "de": _texts(e.get("de")), "vers": vers[:200],
            "ajoute": str(e["ajoute"])[:40] if e.get("ajoute") is not None else None,
            # vu = real uses counted by the desk (dictee-stats.json); the list's own "vu" (spotted before being added) is no longer shown
            "vu": u.get("n") if isinstance(u.get("n"), int) else 0,
            "auto": e.get("auto") is True,
            "faux": e.get("faux") if isinstance(e.get("faux"), int) and not isinstance(e.get("faux"), bool) else None,
            "uses": u.get("n") if isinstance(u.get("n"), int) else 0, "last_used": u.get("last"),
            "ok": bool(vers.strip()) and bool(_texts(e.get("de")))})
    try:
        out["since"] = _read(STATS).get("since")
    except (OSError, ValueError, AttributeError):
        out["since"] = None
    out["suspects"] = _suspects({_KEY(v) for e in items if isinstance(e, dict) for v in _texts(e.get("de"))})
    return out


def _suspects(listed):
    """The list to check (dictee-suspects.json), without what the list or the refusals now cover."""
    try:
        rows = _read(SUSPECTS).get("suspects")
    except (OSError, ValueError, AttributeError):
        return []
    try:
        refus = {_KEY(r["de"]) for r in _read(REFUS).get("refus", []) if isinstance(r, dict) and isinstance(r.get("de"), str)}
    except (OSError, ValueError, AttributeError):
        refus = set()
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or not isinstance(r.get("de"), str) or not r["de"].strip():
            continue
        if _KEY(r["de"]) in listed or _KEY(r["de"]) in refus:
            continue
        out.append({"de": r["de"][:80], "vers": str(r.get("vers") or "")[:80],
                    "n": r["n"] if isinstance(r.get("n"), int) and not isinstance(r.get("n"), bool) else 1,
                    "source": str(r.get("source") or "")[:20], "exemples": [str(x)[:160] for x in _texts(r.get("exemples"))[:3]]})
        if len(out) >= SUSPECTS_SHOWN:
            break
    return out


class _FileLock:
    """Lock <list>.lock shared with voice/corrections.py (Maestro's --propose / --faux run in another process)."""

    def __enter__(self):
        import fcntl
        self.f = open(PATH.with_name(PATH.name + ".lock"), "a")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        self.f.close()


def _refuse(entry, origin="suppression"):
    """The deleted entry's variants join the refusals ({"version": 1, "refus": [{de, vers, date, origine}]}):
    never added back automatically. Same format as voice/corrections.py add_refus."""
    try:
        data = _read(REFUS)
    except FileNotFoundError:
        data = {"version": 1, "refus": []}
    if not isinstance(data, dict) or not isinstance(data.get("refus"), list):
        raise ValueError(i18n.t("m_voice.illisible", REFUS.name))
    key = lambda v: " ".join(re.split(r"[\s\-‐‑]+", v.strip())).casefold()
    known = {key(r["de"]) for r in data["refus"] if isinstance(r, dict) and isinstance(r.get("de"), str)}
    today = dt.date.today().isoformat()
    vers = " ".join(str(entry.get("vers", "")).split())[:80]
    added = 0
    for v in _texts(entry.get("de")):
        if key(v) and key(v) not in known:
            known.add(key(v))
            data["refus"].append({"de": " ".join(v.split())[:80], "vers": vers, "date": today, "origine": origin})
            added += 1
    if added:
        rows = ",\n".join("    " + json.dumps(r, ensure_ascii=False) for r in data["refus"])
        head = "".join(f"  {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)},\n"
                       for k, v in data.items() if k != "refus")
        text = "{\n" + head + f'  "refus": [\n{rows}\n  ]\n}}\n'
        json.loads(text)  # always valid JSON
        _write(REFUS, text, REFUS.stat().st_mode & 0o777 if REFUS.exists() else 0o644)


def delete(index, vers, de):
    """Remove entry number index, provided it is still the one displayed (same « vers » and
    same variants): otherwise Maestro changed the list in the meantime → ValueError, nothing is written.
    Its variants are written to the refusals first (a failure there leaves the list untouched)."""
    with LOCK, _FileLock():
        try:
            raw = PATH.read_bytes()
            data = _read(PATH)
        except FileNotFoundError:
            raise ValueError(i18n.t("m_voice.liste_de_corrections_absente"))
        items = data.get("corrections") if isinstance(data, dict) else None
        if not isinstance(items, list) or not isinstance(index, int) or not 0 <= index < len(items):
            raise ValueError(i18n.t("m_voice.liste_modifiee_entre_temps_rouvrir_l"))
        e = items[index] if isinstance(items[index], dict) else {}
        if str(e.get("vers", "")) != vers or _texts(e.get("de")) != de:
            raise ValueError(i18n.t("m_voice.liste_modifiee_entre_temps_rouvrir_l"))
        _refuse(e)
        del items[index]
        text = _dump(data)
        json.loads(text)  # always valid JSON
        mode = PATH.stat().st_mode & 0o777
        _write(PATH.with_name(PATH.name + ".bak"), raw.decode("utf-8", "replace"), mode)
        _write(PATH, text, mode)
    return e


def add(de, vers):
    """The Director corrects an entry of the list to check: (de -> vers) joins the list (the entry that already goes to
    vers, or a new one without "auto"), .bak beside the file. ValueError if invalid or already corrected."""
    de, vers = " ".join(str(de).split()), " ".join(str(vers).split())
    if not de or not vers or len(de) > 80 or len(vers) > 80 or len(de.split()) > 4 or _KEY(de) == _KEY(vers):
        raise ValueError(i18n.t("m_voice.correction_invalide"))
    with LOCK, _FileLock():
        try:
            raw = PATH.read_bytes()
            data = _read(PATH)
        except FileNotFoundError:
            raw, data = None, {"version": 1, "corrections": []}
        items = data.get("corrections") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise ValueError(i18n.t("m_voice.objet_corrections_attendu"))
        for e in items:
            if isinstance(e, dict) and any(_KEY(v) == _KEY(de) for v in _texts(e.get("de"))):
                raise ValueError(i18n.t("m_voice.deja_corrige", de, str(e.get("vers", ""))))
        entry = next((e for e in items if isinstance(e, dict) and str(e.get("vers", "")).strip() == vers), None)
        if entry is not None:
            entry["de"] = _texts(entry.get("de")) + [de]
        else:
            entry = {"de": [de], "vers": vers, "ajoute": dt.date.today().isoformat()}
            items.append(entry)
        text = _dump(data)
        json.loads(text)  # always valid JSON
        mode = PATH.stat().st_mode & 0o777 if raw is not None else 0o644
        if raw is not None:
            _write(PATH.with_name(PATH.name + ".bak"), raw.decode("utf-8", "replace"), mode)
        _write(PATH, text, mode)
    return entry


def ignore(de):
    """The Director ignores an entry of the list to check: written to the refusals (origine "ignore"), so it is never
    learnt nor shown again."""
    de = " ".join(str(de).split())
    if not de or len(de) > 80:
        raise ValueError(i18n.t("m_voice.correction_invalide"))
    with LOCK, _FileLock():
        _refuse({"de": [de], "vers": ""}, "ignore")


_corr = None


def _corrections():
    """voice/corrections.py of the engine (same host: ~/voice), loaded once; None if absent (no learning)."""
    global _corr
    if _corr is None:
        import importlib.util
        f = Path(os.environ.get("MAESTRO_VOICE_CODE") or Path(__file__).resolve().parents[2] / "voice") / "corrections.py"
        try:
            spec = importlib.util.spec_from_file_location("voice_corrections", f)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _corr = mod
        except (OSError, ImportError, AttributeError) as e:
            print(f"dictation: {f} not loaded ({e}): retouches not learnt", file=_sys.stderr, flush=True)
            _corr = False
    return _corr or None


def journal(said, sent, applied, pairs):
    """One line {"t", "said", "sent", "applied", "pairs"} per dictated message in JOURNAL (mode 600, appended; past
    JOURNAL_MAX the older half is dropped). Never raises for the send."""
    line = json.dumps({"t": _now(), "said": said[:20000], "sent": sent[:20000], "applied": applied[:50],
                       "pairs": [[h, m, st] for h, m, st in pairs]}, ensure_ascii=False) + "\n"
    try:
        with LOCK:
            if JOURNAL.is_symlink():
                raise OSError(i18n.t("m_voice.lien_symbolique_refuse"))
            try:
                size = JOURNAL.stat().st_size
            except FileNotFoundError:
                size = 0
            if size + len(line.encode()) > JOURNAL_MAX:
                keep = JOURNAL.read_bytes()[-(JOURNAL_MAX // 2):]
                keep = keep[keep.find(b"\n") + 1:] if b"\n" in keep else b""
                _write(JOURNAL, keep.decode("utf-8", "replace") + line, 0o600)
            else:
                fd = os.open(JOURNAL, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
                try:
                    os.write(fd, line.encode())
                finally:
                    os.close(fd)
    except OSError as e:
        print(f"dictation: journal not written ({e})", file=_sys.stderr, flush=True)


def learn(sent, fixes):
    """The Director's retouches of a dictated message before sending it (pop-up or field): the page sends,
    among the fixes, {"said": text received from the dictation} for each dictation. Each word group fixed by
    hand counts as one sighting (corrections.propose, context = the sent text: once per message); a correction
    of the list the Director undid counts as "faux". Each dictated message, retouched or not (direct send), is kept
    in the private journal (journal). -> [(heard, meant, status)]. Never raises for the send."""
    said = [f["said"] for f in fixes or () if isinstance(f, dict) and isinstance(f.get("said"), str)] if isinstance(fixes, list) else []
    if not said or not sent:
        return []
    dictated = " ".join(" ".join(x.split()) for x in said)[:20000]
    rules = [f for f in fixes if isinstance(f, dict) and isinstance(f.get("de"), str) and isinstance(f.get("vers"), str)]
    out = []
    c = _corrections()
    if c is None:
        journal(dictated, sent, [f["vers"] for f in rules], out)
        return []
    for de in c.wrong_fixes(sent, rules):
        try:
            with c._Lock(PATH):
                c.bump_faux(de, PATH)
            out.append((de, None, "faux"))
        except (OSError, ValueError, LookupError):
            pass
    for heard, meant in c.edit_pairs(dictated, sent, [f["vers"] for f in rules], path=PATH):
        try:
            status, _ = c.propose(heard, meant, context=sent, path=PATH)
        except (OSError, ValueError) as e:
            status = f"error: {e}"
        out.append((heard, meant, status))
    journal(dictated, sent, [f["vers"] for f in rules], out)
    if out:
        print("dictation, retouches: " + "; ".join(f"{h!r} -> {m!r} {st}" for h, m, st in out), file=_sys.stderr, flush=True)
    return out


def count(hits):
    """Add a dictation's replacements to the statistics file ({« vers » : n})."""
    hits = {str(k)[:200]: v for k, v in (hits or {}).items() if isinstance(v, int) and v > 0} if isinstance(hits, dict) else {}
    if not hits:
        return
    with LOCK:
        try:
            data = _read(STATS)
            data = data if isinstance(data, dict) and isinstance(data.get("uses"), dict) else None
        except (OSError, ValueError):
            data = None
        now = _now()
        data = data or {"version": 1, "since": now, "uses": {}}
        for k, n in hits.items():
            u = data["uses"].get(k) if isinstance(data["uses"].get(k), dict) else {}
            data["uses"][k] = {"n": (u.get("n") if isinstance(u.get("n"), int) else 0) + n, "last": now}
        _write(STATS, json.dumps(data, ensure_ascii=False, indent=1) + "\n")
