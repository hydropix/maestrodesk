"""Dictation corrections list, kept by Maestro (see docs/modules.md#shipped-modules).

JSON file (MAESTRO_DICTEE_CORRECTIONS, default ~/.dispatch/files/dictee-corrections.json: folder
where the desk can write to delete an entry; this service only reads it):
  {"version": 1, "corrections": [{"de": ["Cloud Code"], "vers": "Claude Code", "ajoute": "2026-12-06", "vu": 3}]}

Applied by stt.py right after the transcription. Case-insensitive comparison, on whole words
("Cloud Codex" does not change), several words separated by spaces or hyphens, surrounding punctuation
kept; a single pass (one correction does not trigger another), longest variant
first. Re-read when its modification date changes; absent or invalid -> raw text + warning
in the journal (once per file version). No cap on the number of entries: all
variants are indexed by first word, a sentence only tries those of its own words (measurement
docs/modules.md#shipped-modules); only limit, for safety: a file of MAX_BYTES at most.
Each replacement can be traced (apply(..., trace)): the desk cites it to Maestro, hidden from the Director.

Command line (Maestro, wrongly applied correction noticed; .bak, atomic write, JSON re-checked):
  python3 ~/voice/corrections.py --faux "<variant heard>"   -> "faux" field + 1
Standard library only.
"""
import json
import os
import re
import sys
from pathlib import Path

PATH = Path(os.environ.get("MAESTRO_DICTEE_CORRECTIONS",
                           str(Path.home() / ".dispatch" / "files" / "dictee-corrections.json")))
MAX_BYTES = 16 * 1024 * 1024  # safety limit only (about 150,000 entries)
_SEP = re.compile(r"[\s\-‐‑]+")
_WORD = re.compile(r"\w+")
_START = re.compile(r"(?<!\w)(?:\w+|[^\w\s])")  # start of a word, or isolated sign (".NET", "C#")


def _warn(msg):
    print(f"corrections: {msg}", file=sys.stderr, flush=True)


def _key(s):
    return _SEP.sub(" ", s.strip()).casefold()


def compile_rules(data):
    """JSON content -> (variants grouped by first word, variant -> correction table, cache of the
    compiled expressions), or None if nothing usable."""
    if not isinstance(data, dict) or not isinstance(data.get("corrections"), list):
        raise ValueError("object {\"corrections\": [...]} expected")
    entries = data["corrections"]
    table = {}
    for i, e in enumerate(entries):
        de = e.get("de") if isinstance(e, dict) else None
        vers = e.get("vers") if isinstance(e, dict) else None
        if isinstance(de, str):
            de = [de]
        if not isinstance(de, list) or not isinstance(vers, str) or not vers.strip():
            _warn(f"entry {i + 1} ignored (\"de\" list of texts and \"vers\" text expected)")
            continue
        for v in de:
            if isinstance(v, str) and _key(v) and _key(v) != _key(vers):
                table.setdefault(_key(v), vers.strip())
    if not table:
        return None
    groups = {}
    for v in sorted(table, key=len, reverse=True):
        groups.setdefault(_head(v), []).append(r"[\s\-‐‑]+".join(map(re.escape, v.split(" "))))
    return groups, table, {}


def _head(s):
    """Index key: first word without case, or first character if it is not a letter."""
    m = _WORD.match(s)
    return (m.group(0) if m else s[0]).casefold()


def _matcher(rules, head):
    """Expression of the variants that start with this word, compiled on first encounter."""
    groups, _, cache = rules
    rx = cache.get(head)
    if rx is None and head in groups:
        rx = cache[head] = re.compile("(?:" + "|".join(groups[head]) + r")(?!\w)", re.IGNORECASE)
    return rx


def apply(text, rules, trace=None):
    """Corrected text and replacements made per entry ({"vers": count}). The desk keeps the
    count (~/.dispatch/files/dictee-stats.json): this service may not write anywhere.
    One pass: at each word start, only the variants that start with that word are tried
    (the longest first); cost independent of the length of the list.
    `trace` (list) receives each replacement: {"de": text heard, "vers": text put, "at": position
    in the original text} - the desk announces it to Maestro, hidden from the Director."""
    hits = {}
    if not rules or not text:
        return text, hits
    table = rules[1]
    out, pos = [], 0
    for t in _START.finditer(text):
        i = t.start()
        if i < pos:
            continue
        rx = _matcher(rules, t.group(0).casefold())
        m = rx.match(text, i) if rx else None
        if not m:
            continue
        rep = table.get(_key(m.group(0)))
        if rep is None:
            continue
        hits[rep] = hits.get(rep, 0) + 1
        # "Home Lab est prêt." -> "Homelab est prêt.": capital kept at the start of a sentence
        before = text[:i].rstrip()
        if m.group(0)[0].isupper() and rep[0].islower() and (not before or before[-1] in ".!?…"):
            rep = rep[0].upper() + rep[1:]
        if trace is not None:
            trace.append({"de": m.group(0), "vers": rep, "at": i})
        out += [text[pos:i], rep]
        pos = m.end()
    if not out:
        return text, hits
    out.append(text[pos:])
    return "".join(out), hits


class Corrections:
    """List re-read on each change of the file (modification date and size)."""

    def __init__(self, path=PATH):
        self.path = Path(path)
        self.stamp = None
        self.rules = None

    def load(self):
        try:
            st = self.path.stat()
            stamp = (st.st_mtime_ns, st.st_size)
        except FileNotFoundError:
            stamp = "missing"
        except OSError as e:
            stamp = f"unreadable: {e}"
        if stamp == self.stamp:
            return self.rules
        self.stamp, self.rules = stamp, None
        if isinstance(stamp, str):
            _warn(f"{self.path} {stamp}: dictation without corrections")
            return None
        try:
            if stamp[1] > MAX_BYTES:
                raise ValueError(f"file of {stamp[1]} bytes, safety limit {MAX_BYTES}")
            self.rules = compile_rules(json.loads(self.path.read_text(encoding="utf-8")))
            n = len(self.rules[1]) if self.rules else 0
            print(f"corrections: {n} variants loaded from {self.path}", file=sys.stderr, flush=True)
        except (OSError, ValueError, re.error) as e:
            _warn(f"{self.path} invalid ({e}): dictation without corrections")
        return self.rules

    def __call__(self, text, trace=None):
        try:
            return apply(text, self.load(), trace)
        except Exception as e:  # never block the dictation
            _warn(f"failure ({e!r}): raw text")
            if trace is not None:
                trace.clear()
            return text, {}


# ---------- Maestro's command line: "faux" counter (wrongly applied corrections noticed) ----------

def _dump(data):
    """Same layout as Maestro's and the desk's (web/dictee.py): one correction per line."""
    parts = []
    for k, v in data.items():
        if k == "corrections" and isinstance(v, list):
            rows = ",\n".join("    " + json.dumps(e, ensure_ascii=False) for e in v)
            parts.append(f'  "corrections": [\n{rows}\n  ]' if rows else '  "corrections": []')
        else:
            parts.append(f"  {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}")
    return "{\n" + ",\n".join(parts) + "\n}\n"


def _write(path, text, mode):
    """Atomic write: temporary file in the same folder, then rename (permissions kept)."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as f:
            os.fchmod(f.fileno(), mode)
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def bump_faux(variant, path=PATH, n=1):
    """Adds n to the "faux" field of the entry that corrects this variant (the one the service applies:
    the first of the list that contains it, case-insensitive; failing that, the entry whose "vers" is this text,
    if it is alone). .bak backup, atomic write, JSON re-checked. -> (entry, new value)."""
    path = Path(path)
    if path.is_symlink():
        raise ValueError(f"{path} is a symbolic link: refused")
    raw = path.read_bytes()
    if len(raw) > MAX_BYTES:
        raise ValueError(f"file larger than {MAX_BYTES} bytes")
    data = json.loads(raw)
    items = data.get("corrections") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError("object {\"corrections\": [...]} expected")
    key = _key(variant)
    if not key:
        raise ValueError("empty variant")
    found = None
    for e in items:
        de = e.get("de") if isinstance(e, dict) else None
        de = [de] if isinstance(de, str) else de if isinstance(de, list) else []
        if any(isinstance(v, str) and _key(v) == key for v in de):
            found = e
            break
    if found is None:
        by_vers = [e for e in items if isinstance(e, dict) and isinstance(e.get("vers"), str) and _key(e["vers"]) == key]
        if len(by_vers) != 1:
            raise LookupError(f"no entry corrects \"{variant}\"" if not by_vers
                              else f"several entries go to \"{variant}\": give the original variant")
        found = by_vers[0]
    old = found.get("faux")
    found["faux"] = (old if isinstance(old, int) and old >= 0 else 0) + n
    text = _dump(data)
    json.loads(text)  # always valid JSON
    mode = path.stat().st_mode & 0o777
    _write(path.with_name(path.name + ".bak"), raw.decode("utf-8"), mode)
    _write(path, text, mode)
    return found, found["faux"]


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Dictation corrections list (docs/modules.md#shipped-modules).")
    ap.add_argument("--faux", metavar="VARIANT", required=True,
                    help="count one wrongly applied correction for the entry that corrects this variant (heard text)")
    ap.add_argument("--file", default=str(PATH), help=f"corrections file (default {PATH})")
    a = ap.parse_args(argv)
    try:
        e, n = bump_faux(a.faux, a.file)
    except (OSError, ValueError, LookupError) as ex:
        print(f"error: {ex}", file=sys.stderr)
        return 1
    print(f"\"{a.faux}\" → \"{e.get('vers')}\": faux = {n}, vu = {e.get('vu')} (backup {a.file}.bak)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
