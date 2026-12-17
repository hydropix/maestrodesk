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

Command line (Maestro; .bak, atomic write, JSON re-checked, file lock shared with the desk):
  python3 ~/voice/corrections.py --faux "<variant heard>"              -> "faux" field + 1
  python3 ~/voice/corrections.py --propose "<heard>" "<meant>" [--context "<sentence>"]
      -> one sighting in dictee-candidats.json, on the core of the heard text (common words at its edges
         dropped: "le cloud MD" and "de Cloud MD" count as "cloud MD"); at SEUIL sightings in distinct
         dictations (SEUIL_PLAIN when the meant text is made of ordinary words) the variant goes straight
         into the list ("auto": true), unless it is refused (dictee-refus.json: entries the Director
         deleted never come back) or a common word alone
  python3 ~/voice/corrections.py --merge-candidates   -> pending candidates regrouped on their core (once,
         after an upgrade), promoted when they reach the threshold
  python3 ~/voice/corrections.py --refuse "<heard>" ["<meant>"]       -> never added automatically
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


# ---------- Automatic learning: candidates, refusals, promotion (--propose, --refuse) ----------

SEUIL = 2          # sightings in distinct dictations before a variant joins the list
SEUIL_PLAIN = 3    # ... when the meant text has an ordinary word ("coût API"): more risk of a wrong fix
MAX_WORDS = 4      # a variant longer than that is a rewritten sentence, not a mishearing
MAX_LEN = 80
MAX_CANDIDATES = 5000   # oldest pending candidates dropped beyond that
COMMON = Path(__file__).with_name("common-words.txt")   # shipped list (FR + EN frequent words)
# System word lists, read when present (one word per line; hunspell: "word/flags")
SYSTEM_DICTS = ("/usr/share/dict/words", "/usr/share/dict/french", "/usr/share/dict/american-english",
                "/usr/share/dict/british-english", "/usr/share/hunspell/fr_FR.dic", "/usr/share/hunspell/en_US.dic")


def _side(path, env, name):
    return Path(os.environ.get(env) or Path(path).with_name(name))


def vocab_path(path=PATH):
    return _side(path, "MAESTRO_DICTEE_VOCABULAIRE", "dictee-vocabulaire.txt")


def vocabulary(path=PATH):
    """Terms of the instance the dictation tends to mangle (dictee-vocabulaire.txt next to the list: one term per
    line, "#" comments; names of projects, machines, tools). Used as targets by the backfill even when the reply
    does not repeat them, as names by needed(), as suggestions in the list to check. Missing file -> []."""
    try:
        lines = vocab_path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        t = " ".join(line.split("#", 1)[0].split())
        if t and len(t) <= MAX_LEN and len(t.split()) <= MAX_WORDS and t not in out:
            out.append(t)
    return out[:2000]


def refus_path(path=PATH):
    return _side(path, "MAESTRO_DICTEE_REFUS", "dictee-refus.json")


def candidats_path(path=PATH):
    return _side(path, "MAESTRO_DICTEE_CANDIDATS", "dictee-candidats.json")


def _today():
    import datetime as dt
    return dt.date.today().isoformat()


class _Lock:
    """Exclusive lock on <list>.lock, shared with the desk (modules/voice/dictee.py): two processes
    (the desk deleting, Maestro proposing) never write the list or the refusals at the same time."""

    def __init__(self, path):
        self.path = Path(path).with_name(Path(path).name + ".lock")

    def __enter__(self):
        import fcntl
        self.f = open(self.path, "a")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        self.f.close()   # closing releases the lock


def _load(path, key):
    """{"version": 1, key: [...]} of a side file (missing -> empty); a link or an invalid file -> ValueError."""
    path = Path(path)
    if path.is_symlink():
        raise ValueError(f"{path} is a symbolic link: refused")
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {"version": 1, key: []}
    if len(raw) > MAX_BYTES:
        raise ValueError(f"{path}: file larger than {MAX_BYTES} bytes")
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get(key), list):
        raise ValueError(f"{path}: object {{\"{key}\": [...]}} expected")
    return data


def _save(path, data, key):
    path = Path(path)
    rows = ",\n".join("    " + json.dumps(e, ensure_ascii=False) for e in data[key])
    head = {k: v for k, v in data.items() if k != key}
    text = "{\n" + "".join(f"  {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)},\n"
                            for k, v in head.items())
    text += f'  "{key}": [\n{rows}\n  ]\n}}\n' if rows else f'  "{key}": []\n}}\n'
    json.loads(text)  # always valid JSON
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    _write(path, text, mode)


def _variants(e):
    de = e.get("de") if isinstance(e, dict) else None
    de = [de] if isinstance(de, str) else de if isinstance(de, list) else []
    return [v for v in de if isinstance(v, str)]


def refused(variant, path=PATH):
    """True if this heard text is in the refusals (deleted by the Director, or refused)."""
    key = _key(variant)
    return any(isinstance(r, dict) and isinstance(r.get("de"), str) and _key(r["de"]) == key
               for r in _load(refus_path(path), "refus")["refus"])


def add_refus(pairs, origin, path=PATH, locked=False):
    """Adds (heard, meant) pairs to the refusals (no duplicate on the heard text). Returns the number added.
    Called by --refuse and by the desk when the Director deletes an entry (modules/voice/dictee.py)."""
    def run():
        p = refus_path(path)
        data = _load(p, "refus")
        known = {_key(r["de"]) for r in data["refus"] if isinstance(r, dict) and isinstance(r.get("de"), str)}
        n = 0
        for de, vers in pairs:
            k = _key(de or "")
            if not k or k in known:
                continue
            known.add(k)
            data["refus"].append({"de": " ".join(de.split())[:MAX_LEN], "vers": " ".join(str(vers or "").split())[:MAX_LEN],
                                  "date": _today(), "origine": origin})
            n += 1
        if n:
            _save(p, data, "refus")
        return n
    if locked:
        return run()
    with _Lock(path):
        return run()


_common_cache = {}


def common_words(path=PATH):
    """Casefolded common words: shipped list + system word lists + the instance's dictee-mots-courants.txt."""
    files = [COMMON, *map(Path, SYSTEM_DICTS), _side(path, "MAESTRO_DICTEE_COMMUNS", "dictee-mots-courants.txt")]
    stamp = []
    for f in files:
        try:
            st = f.stat()
            stamp.append((str(f), st.st_mtime_ns, st.st_size))
        except OSError:
            pass
    stamp = tuple(stamp)
    if _common_cache.get("stamp") != stamp:
        words = set()
        for f, *_ in stamp:
            try:
                with open(f, encoding="utf-8", errors="replace") as fh:
                    system = f in SYSTEM_DICTS
                    for line in fh:
                        toks = line.split()
                        if not toks or toks[0].startswith("#"):
                            continue
                        for t in toks[:1] if system else toks:   # hunspell: "word/flags  morphology"
                            w = t.split("/", 1)[0]
                            if w and not w.isdigit():
                                words.add(w.casefold())
            except OSError:
                pass
        _common_cache.update(stamp=stamp, words=words)
    return _common_cache["words"]


def check(heard, meant, path=PATH):
    """Reason why this pair may never be learnt, or None."""
    k, v = _key(heard or ""), _key(meant or "")
    if not k or not v:
        return "empty text"
    if k == v:
        return "the heard text and the meant text are the same"
    words = k.split(" ")
    if len(words) > MAX_WORDS or len(k) > MAX_LEN or len(v) > MAX_LEN:
        return f"too long (at most {MAX_WORDS} words, {MAX_LEN} characters): a rewritten sentence, not a mishearing"
    if len(words) == 1 and k in common_words(path):
        return (f"\"{heard.strip()}\" is a common word alone (articles around it do not count): it would cause false "
                "positives (give a variant of several words that belong to the name)")
    if refused(heard, path):
        return f"\"{heard.strip()}\" is in the refusals ({refus_path(path).name}): never added again automatically"
    return None


def _name_word(w):
    return any(c.isupper() or c.isdigit() for c in w)


def needed(meant, path=PATH):
    """Dictations needed before a variant is learnt: SEUIL for a name (each word has a capital or a digit,
    or is not a common word), SEUIL_PLAIN when the meant text has an ordinary word ("coût API")."""
    if _key(meant or "") in {_key(v) for v in vocabulary(path)}:
        return SEUIL   # a term of the instance's vocabulary is a name
    common = common_words(path)
    words = _EDIT_WORDS.findall(meant or "")
    return SEUIL if all(_name_word(w) or w.casefold() not in common for w in words) else SEUIL_PLAIN


def core(heard, meant, path=PATH):
    """The heard text without the common words at its edges that do not belong to the meant text
    ("le cloud MD" -> "cloud MD" for "CLAUDE.md", "home lab" kept for "homelab"): a word is dropped when it
    is common, is not a word of the meant text, and dropping it does not make the spelling less close."""
    import difflib
    words = " ".join(str(heard or "").split()).split(" ")
    if len(words) < 2:
        return " ".join(words)
    common, target = common_words(path), fold(meant or "")
    mine = {w.casefold() for w in _EDIT_WORDS.findall(meant or "")}
    score = lambda ws: difflib.SequenceMatcher(None, fold(" ".join(ws)), target).ratio()
    shrunk = True
    while shrunk and len(words) > 1:
        shrunk = False
        for rest, w in ((words[1:], words[0]), (words[:-1], words[-1])):
            k = w.casefold()
            if k in common and k not in mine and score(rest) >= score(words):
                words, shrunk = rest, True
                break
    return " ".join(words)


def _row_key(r, path):
    """(core key, meant key) of a candidate row, or None if it is not one."""
    if not isinstance(r, dict) or not isinstance(r.get("de"), str) or not isinstance(r.get("vers"), str):
        return None
    return _key(core(r["de"], r["vers"], path)), _key(r["vers"])


def _merge(rows, group, heard):
    """One row for the rows of `group` (same core, same meant text): dictations joined, counts added (a
    dictation seen in two rows counts once), examples kept; the others are removed from rows."""
    first = group[0]
    ids, n, seen_ids = [], 0, 0
    for r in group:
        rid = [x for x in r.get("dictees", []) if isinstance(x, str)] if isinstance(r.get("dictees"), list) else []
        n += r["n"] if isinstance(r.get("n"), int) and r["n"] >= 0 else 0
        seen_ids += len(rid)
        ids += [x for x in rid if x not in ids]
    n -= seen_ids - len(ids)   # the same dictation in two rows
    ex = []
    for r in group:
        ex += [x for x in r.get("exemples", []) if isinstance(x, str) and x not in ex]
    dates = [str(r.get(k)) for r in group for k in ("premier", "dernier") if r.get(k)]
    first.update(de=first["de"] if _key(first["de"]) == _key(heard) else heard, n=max(n, len(ids)), dictees=ids[-10:])
    if ex:
        first["exemples"] = ex[-3:]
    if dates:
        first["premier"], first["dernier"] = min(dates), max(dates)
    for r in group[1:]:
        rows.remove(r)
    return first


def _read_list(path):
    """(raw bytes or None, data, items) of the list; ValueError if it cannot be used."""
    if path.is_symlink():
        raise ValueError(f"{path} is a symbolic link: refused")
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raw = None
    if raw is not None and len(raw) > MAX_BYTES:
        raise ValueError(f"file larger than {MAX_BYTES} bytes")
    data = json.loads(raw) if raw is not None else {"version": 1, "corrections": []}
    items = data.get("corrections") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError("object {\"corrections\": [...]} expected")
    return raw, data, items


def _in_list(items, k):
    """The "vers" of the entry that already corrects this heard key, or None."""
    for e in items:
        if any(_key(v) == k for v in _variants(e)):
            return e.get("vers") if isinstance(e.get("vers"), str) else ""
    return None


def _append(items, heard, meant):
    """Promotion: the variant joins the entry that already goes to that text, or a new entry."""
    entry = next((e for e in items if isinstance(e, dict) and isinstance(e.get("vers"), str)
                  and e["vers"].strip() == meant), None)
    if entry is not None:
        entry["de"] = _variants(entry) + [heard]
    else:
        entry = {"de": [heard], "vers": meant, "ajoute": _today(), "auto": True}
        items.append(entry)
    return entry


def _write_list(path, data, raw):
    text = _dump(data)
    json.loads(text)  # always valid JSON
    mode = path.stat().st_mode & 0o777 if raw is not None else 0o644
    if raw is not None:
        _write(path.with_name(path.name + ".bak"), raw.decode("utf-8"), mode)
    _write(path, text, mode)


def _sighting(context):
    import hashlib
    import time
    c = " ".join(str(context or "").split()).casefold()
    return hashlib.sha1(c.encode()).hexdigest()[:12] if c else "t" + str(int(time.time() // 60))


def propose(heard, meant, context=None, path=PATH):
    """One sighting of heard -> meant (Maestro corrected a dictated name from context, or the Director retouched it).
    The heard text is reduced to its core first (common words at its edges dropped, see core), and a pending
    candidate with the same core and meant text takes the sighting (older rows of that core are merged into it).
    Counted in dictee-candidats.json, once per dictation (same --context, or same minute without it);
    at needed(meant) distinct dictations, the variant goes straight into the list. -> (status, detail):
      "refused"  rule broken (detail: reason), nothing written
      "known"    the list already corrects it that way
      "conflict" the list corrects it to another text (detail: that text): left to Maestro and the Director
      "counted"  sighting recorded (detail: n)
      "added"    written into the list (detail: the entry)"""
    path = Path(path)
    heard, meant = " ".join(str(heard).split()), " ".join(str(meant).split())
    said = heard
    if heard and meant:
        heard = core(heard, meant, path)
    why = check(heard, meant, path)
    if not why and said != heard and refused(said, path):   # the text as heard was refused (or ignored) by the Director
        why = f"\"{said}\" is in the refusals ({refus_path(path).name}): never added again automatically"
    if why:
        return "refused", why
    k = _key(heard)
    with _Lock(path):
        raw, data, items = _read_list(path)
        vers = _in_list(items, k)
        if vers is not None:
            return ("known", vers) if _key(vers) == _key(meant) else ("conflict", vers)
        cp = candidats_path(path)
        cand = _load(cp, "candidats")
        rows = cand["candidats"]
        group = [r for r in rows if _row_key(r, path) == (k, _key(meant))]
        if group:
            c = _merge(rows, group, heard)
        else:
            c = {"de": heard, "vers": meant, "n": 0, "dictees": [], "premier": _today()}
            rows.append(c)
        ids = c["dictees"] if isinstance(c.get("dictees"), list) else []
        n = c.get("n") if isinstance(c.get("n"), int) and c.get("n") >= 0 else 0
        sid = _sighting(context)
        if sid not in ids:   # once per dictation (the last 10 are remembered)
            ids.append(sid)
            n += 1
        c["dictees"], c["n"], c["dernier"] = ids[-10:], n, _today()
        if context:
            ex = [x for x in c.get("exemples", []) if isinstance(x, str)]
            ctx = " ".join(str(context).split())[:160]
            if ctx not in ex:
                c["exemples"] = (ex + [ctx])[-3:]
        if c["n"] < needed(meant, path):
            del rows[:-MAX_CANDIDATES]
            _save(cp, cand, "candidats")
            return "counted", c["n"]
        entry = _append(items, heard, meant)
        _write_list(path, data, raw)
        rows.remove(c)
        _save(cp, cand, "candidats")
        return "added", entry


def merge_candidates(path=PATH):
    """Pending candidates regrouped on their core (rows written before the grouping existed, see core):
    rows of the same core and meant text become one, and a merged row that reaches needed() is promoted
    (unless check() refuses it or the list already has it). -> (rows merged away, [promoted entries])."""
    path = Path(path)
    with _Lock(path):
        raw, data, items = _read_list(path)
        cp = candidats_path(path)
        cand = _load(cp, "candidats")
        rows = cand["candidats"]
        groups = {}
        for r in rows:
            key = _row_key(r, path)
            if key:
                groups.setdefault(key, []).append(r)
        merged, promoted = 0, []
        for key, group in groups.items():
            heard, meant = core(group[0]["de"], group[0]["vers"], path), group[0]["vers"]
            if len(group) > 1 or _key(group[0]["de"]) != key[0]:
                merged += len(group) - 1
                c = _merge(rows, group, heard)
            else:
                c = group[0]
            n = c.get("n") if isinstance(c.get("n"), int) else 0
            if n >= needed(meant, path) and not check(heard, meant, path) and _in_list(items, key[0]) is None:
                promoted.append(_append(items, heard, meant))
                rows.remove(c)
        if promoted:
            _write_list(path, data, raw)
        if merged or promoted or groups:
            _save(cp, cand, "candidats")
        return merged, promoted


# ---------- The Director's retouches before sending a dictated message (desk, modules/voice/dictee.py) ----------

EDIT_RATIO = 0.7   # spelling similarity of a retouched group (the Director's own fix: a little looser than backfill)
_EDIT_WORDS = re.compile(r"\w+(?:['’.]\w+)*")   # "CLAUDE.md", "v1.5": one word


def fold(s):
    """Comparison form: no accents, no case, no separators."""
    import unicodedata
    s = unicodedata.normalize("NFKD", s.casefold())
    return re.sub(r"[\W_]+", "", "".join(c for c in s if not unicodedata.combining(c)))


def inflection(a, b):
    """Same word up to a plural or feminine ending (tâche / tâches): not a mishearing."""
    short, long_ = sorted((a, b), key=len)
    return long_.startswith(short) and long_[len(short):] in ("s", "x", "e", "es")


def edit_pairs(dictated, sent, applied=(), path=PATH):
    """[(heard, meant)] the Director fixed by hand between the dictated text and the sent text: words replaced
    (1 to MAX_WORDS - 1 on each side), close in spelling (fold, EDIT_RATIO) or joined into one name
    ("home lab" -> "homelab"); not a case, accent or punctuation change, not a plural, not the undoing of a
    correction of the list (`applied`: its "vers" texts, counted as "faux" instead, see wrong_fixes).
    A single common word replaced ("Cloud" -> "Claude") takes in the unchanged words around it that are part of
    the name in the sent text (capital or digit: "Code"), so the whole name is learnt ("Cloud Code" -> "Claude Code")."""
    import difflib
    a = list(_EDIT_WORDS.finditer(dictated))
    b = list(_EDIT_WORDS.finditer(sent))
    undo = {_key(v) for v in applied if isinstance(v, str)}
    out = []
    sm = difflib.SequenceMatcher(None, [m.group(0).casefold() for m in a], [m.group(0).casefold() for m in b], autojunk=False)
    common = None
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != "replace" or not (0 < i2 - i1 < MAX_WORDS and 0 < j2 - j1 < MAX_WORDS):
            continue
        if i2 - i1 == 1:
            common = common_words(path) if common is None else common
            if a[i1].group(0).casefold() in common:
                same = lambda x, y: x.group(0).casefold() == y.group(0).casefold() and _name_word(y.group(0))
                while max(i2 - i1, j2 - j1) < MAX_WORDS - 1 and i2 < len(a) and j2 < len(b) and same(a[i2], b[j2]):
                    i2, j2 = i2 + 1, j2 + 1
                while max(i2 - i1, j2 - j1) < MAX_WORDS - 1 and i1 > 0 and j1 > 0 and same(a[i1 - 1], b[j1 - 1]):
                    i1, j1 = i1 - 1, j1 - 1
        g = dictated[a[i1].start():a[i2 - 1].end()]
        t = sent[b[j1].start():b[j2 - 1].end()]
        fg, ft = fold(g), fold(t)
        if not fg or not ft or _key(g) in undo:
            continue
        if fg == ft:
            if not (i2 - i1 > 1 and j2 - j1 == 1):
                continue   # case, accents or punctuation only: the list ignores case anyway
        elif inflection(fg, ft) or difflib.SequenceMatcher(None, fg, ft).ratio() < EDIT_RATIO:
            continue       # a rewritten passage, not a mishearing
        out.append((g, t))
    return out


def wrong_fixes(sent, fixes):
    """Heard texts of the list's corrections the Director undid: the "vers" no longer in the sent text and
    the heard text back in it (whole words, case-insensitive)."""
    def has(text, v):
        words = v.split()
        return bool(words) and re.search(r"(?<!\w)" + r"[\s\-‐‑]+".join(map(re.escape, words)) + r"(?!\w)", text, re.I)
    out = []
    for f in fixes or ():
        de, vers = (f.get("de"), f.get("vers")) if isinstance(f, dict) else (None, None)
        if isinstance(de, str) and isinstance(vers, str) and not has(sent, vers) and has(sent, de) and de not in out:
            out.append(de)
    return out


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Dictation corrections list (modules/voice/README.md).")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--faux", metavar="VARIANT",
                   help="count one wrongly applied correction for the entry that corrects this variant (heard text)")
    g.add_argument("--propose", nargs=2, metavar=("HEARD", "MEANT"),
                   help=f"one sighting of a mangled name corrected from context; added to the list at {SEUIL} distinct dictations")
    g.add_argument("--refuse", nargs="+", metavar="TEXT", help="HEARD [MEANT]: never add this variant automatically")
    g.add_argument("--merge-candidates", action="store_true",
                   help="regroup the pending candidates on their core (once, after an upgrade); promote those that reach the threshold")
    ap.add_argument("--context", help="with --propose: the dictated sentence (one count per dictation, kept as an example)")
    ap.add_argument("--file", default=str(PATH), help=f"corrections file (default {PATH})")
    a = ap.parse_args(argv)
    try:
        if a.merge_candidates:
            merged, promoted = merge_candidates(a.file)
            print(f"candidates merged: {merged}; added to the list: {len(promoted)}"
                  + "".join(f"\n  {e['de'][-1]!r} -> {e['vers']!r}" for e in promoted))
            return 0
        if a.propose:
            status, detail = propose(*a.propose, context=a.context, path=a.file)
            h, m = a.propose
            msg = {"refused": f"not learnt: {detail}",
                   "known": f"\"{h}\" is already corrected to \"{detail}\"",
                   "conflict": f"\"{h}\" is already corrected to \"{detail}\", not to \"{m}\": nothing changed",
                   "counted": f"\"{h}\" → \"{m}\": seen in {detail} dictation(s), added at {needed(m, a.file)}",
                   "added": f"\"{h}\" → \"{m}\": added to the list (backup {a.file}.bak)"}[status]
            print(msg, file=sys.stderr if status == "refused" else sys.stdout)
            return 2 if status == "refused" else 0
        if a.refuse:
            if len(a.refuse) > 2:
                ap.error("--refuse takes HEARD [MEANT]")
            n = add_refus([(a.refuse[0], a.refuse[1] if len(a.refuse) > 1 else "")], "refus", a.file)
            print(f"\"{a.refuse[0]}\": " + ("added to the refusals" if n else "already refused"))
            return 0
        with _Lock(a.file):
            e, n = bump_faux(a.faux, a.file)
    except (OSError, ValueError, LookupError) as ex:
        print(f"error: {ex}", file=sys.stderr)
        return 1
    print(f"\"{a.faux}\" → \"{e.get('vers')}\": faux = {n}, vu = {e.get('vu')} (backup {a.file}.bak)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
