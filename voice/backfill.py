"""Backfill of the dictation corrections list from the Producer's past sessions (modules/voice/README.md).

Reads Claude Code transcripts (*.jsonl of a folder given on the command line), takes each dictated message
(prefix "[voice] ", old forms "[dictated] ", "[dictée] ") and the Producer's reply to it, and looks for a
mangled name the Producer wrote correctly in its reply: a group of 1 to 3 words of the dictation that the
reply does not repeat, close in spelling (accents, case and separators ignored) to a group of the reply that
the dictation does not contain: "Maïstro" -> "Maestro", "Kalvor" -> "Kalvort", "Data Hub" -> "DataHub".

A pair is kept when it comes back in at least corrections.SEUIL distinct dictations and passes the rules of
corrections.check (common word alone, refusals, length); a variant the list already has is skipped. Then:
  --dry-run   prints what would be added, writes nothing
  (default)   reports each dictation through corrections.propose (same counting, lock, .bak, atomic
              write): the variant is added to the list, exactly as if the Producer had reported it.
  --new       nightly mode (unit maestro-dictee.timer): only the session files changed since the last run
              (state dictee-backfill.json next to the list); every pair, even seen once, goes through
              corrections.propose, which keeps the count across nights (once per dictation)

  --journal [<file>]  replays the desk's private journal of dictated messages (modules/voice/dictee.py, default
              dictee-retouches.jsonl next to the list): each retouch (text heard -> text sent) goes through
              corrections.edit_pairs and corrections.propose again (once per message: run it after a change of the rules)

  --suspects  writes the list to check (dictee-suspects.json next to the list, shown in the desk's « Dictée » tab):
              pending candidates, retouches of the journal the learning refused, unknown words (only with a real
              word list on the host) seen in 2+ dictations; never a variant already in the list or refused

  python3 ~/voice/backfill.py [--sessions <folder>]... [--dry-run | --new | --journal [<file>] | --suspects] [--file <list>]
  (default folder: MAESTRO_DICTEE_SESSIONS, paths separated by ':', else ~/.claude/projects; read recursively)
Standard library only, no tokens.
"""
import argparse
import datetime as dt
import difflib
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corrections  # noqa: E402

PREFIXES = ("[voice] ", "[dictated] ", "[dictée] ")   # modules/voice/voice.py PREFIXES
MAX_GRAM = 3        # words per group, on each side
MIN_RATIO = 0.8     # spelling similarity (difflib) of the folded texts
MIN_LEN = 4         # folded characters at least
REPLY_MAX = 12000   # characters of the reply read
_WORDS = re.compile(r"\w+(?:['’.\-]\w+)*")   # "CLAUDE.md", "open-loops": one word
_NOTE = re.compile(r"\n\s*\[corrections ?:.*$", re.S)                     # hidden note of the desk
_PLACE = re.compile(r"\n\s*\((?:depuis|from) ?:[^\n]*\)\s*$")            # place mention of the desk


fold = corrections.fold
_inflection = corrections.inflection


def _text(content, kinds=("text",)):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content
                         if isinstance(b, dict) and b.get("type") in kinds and isinstance(b.get("text"), str))
    return ""


def _is_human(entry):
    """A real message of the user (not a tool result, not a meta or summary line)."""
    msg = entry.get("message") if isinstance(entry.get("message"), dict) else {}
    content = msg.get("content")
    if entry.get("isMeta") or entry.get("isCompactSummary"):
        return False
    if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
        return False
    return bool(_text(content).strip())


def session_files(folders):
    """*.jsonl of the folders, recursively (~/.claude/projects holds one folder per project), sorted."""
    folders = [folders] if isinstance(folders, (str, Path)) else folders
    return sorted({f for d in folders for f in Path(d).rglob("*.jsonl") if f.is_file()})


def dictations(folders, files=None):
    """[(dictated text, reply text)] of every session file (or of `files`), without duplicates (resumed sessions
    repeat their history, sometimes cut before the reply: the same dictation counts once, with its longest reply)."""
    out = {}   # dictation (normalised) -> (text, reply): the copy with the longest reply wins
    for f in (files if files is not None else session_files(folders)):
        current, reply = None, []
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in lines + [None]:
            e = None
            if line is not None:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(e, dict) or e.get("isSidechain"):
                    continue
            if e is None or (e.get("type") == "user" and _is_human(e)):
                if current is not None:
                    key = " ".join(current.split()).casefold()
                    r = "\n".join(x for x in reply if x)[:REPLY_MAX]
                    if key not in out or len(r) > len(out[key][1]):
                        out[key] = (current, r)
                current, reply = None, []
                if e is None:
                    break
                text = _text(e["message"].get("content")).strip()
                for p in PREFIXES:
                    if text.startswith(p):
                        text = _PLACE.sub("", _NOTE.sub("", text[len(p):])).strip()
                        current = text or None
                        break
            elif e.get("type") == "assistant" and current is not None:
                msg = e.get("message") if isinstance(e.get("message"), dict) else {}
                reply.append(_text(msg.get("content")))
    return list(out.values())


def grams(text):
    """Groups of 1 to MAX_GRAM consecutive words: [(original text, list of words)]."""
    words = _WORDS.findall(text)
    return [(" ".join(words[i:i + n]), words[i:i + n]) for n in range(1, MAX_GRAM + 1) for i in range(len(words) - n + 1)]


def _norm(text):
    """Words without case, separated by single spaces, with spaces around: whole-word containment."""
    return " " + " ".join(w for w in re.split(r"[\W_]+", text.casefold()) if w) + " "


def _name_like(w):
    return any(c.isupper() or c.isdigit() for c in w)


def pairs(dictated, reply, common, vocab=()):
    """{(heard, meant)} of one dictation: for each group heard, the closest group of the reply, or a term of the
    instance's vocabulary (corrections.vocabulary) that the dictation does not contain."""
    d_norm, r_norm = _norm(dictated), _norm(reply)
    targets = {}
    for t in vocab:
        ft = fold(t)
        if len(ft) >= MIN_LEN and _norm(t) not in d_norm:
            targets.setdefault(ft, (t, _WORDS.findall(t)))
    for t, tw in grams(reply):
        ft = fold(t)
        if len(ft) < MIN_LEN or _norm(t) in d_norm:
            continue   # too short, or the dictation already says it
        if len(tw) == 1 and tw[0].casefold() in common and not _name_like(tw[0]):
            continue   # a name is what gets mangled, not an ordinary word ("Maestro" is in some dictionaries)
        if len(tw) > 1 and not any(map(_name_like, tw)):
            continue   # several words: a name or a term with one ("Claude Code", "coût API"), not a piece of sentence
        targets.setdefault(ft, (t, tw))
    by_head = defaultdict(list)
    for ft, v in targets.items():
        by_head[ft[0]].append((ft, v))
    found = set()
    for g, gw in grams(dictated):
        fg = fold(g)
        if len(fg) < MIN_LEN or _norm(g) in r_norm:
            continue   # the reply repeats it: not corrected
        best = None
        for ft, (t, tw) in by_head.get(fg[0], ()):
            if abs(len(ft) - len(fg)) > max(2, len(fg) // 4):
                continue
            if ft == fg and (len(gw) == 1 or len(tw) > 1 or "-" in t):
                continue   # same letters: only words joined into one name count ("home lab" -> "homelab")
            ga, ta = [w.casefold() for w in gw], [w.casefold() for w in tw]
            if len(gw) > 1 and len(tw) > 1 and (ga[0] == ta[0] or ga[-1] == ta[-1]):
                core = ga[1:] if ga[0] == ta[0] else ga[:-1]
                if not (len(core) == 1 and core[0] in common):
                    continue   # shared word: the shorter pair stands on its own ("Cloud Code" kept: "Cloud" alone is common)
            if len(tw) > 1 and not all(map(_name_like, tw)) and set(ga) & set(ta):
                continue   # a term with ordinary words: only when no word is shared ("Maïstro sur" -> "Maestro sur le": no)
            if ft != fg and _inflection(ft, fg):
                continue
            r = 1.0 if ft == fg else difflib.SequenceMatcher(None, fg, ft).ratio()
            if r >= MIN_RATIO and (best is None or (r, -len(tw)) > best[0]):
                best = ((r, -len(tw)), t)
        if best:
            found.add((g, best[1]))
    # "Kalvor est" -> "Kalvort" when "Kalvor" -> "Kalvort" is there too: keep the shortest heard group
    return {(g, t) for g, t in found
            if not any(t2 == t and g2 != g and _norm(g2) in _norm(g) for g2, t2 in found)}


def _listed(path):
    """{heard key: vers} of the list (empty if it is missing or unreadable)."""
    try:
        _, _, items = corrections._read_list(Path(path))
    except (OSError, ValueError):
        return {}
    return {corrections._key(v): str(e.get("vers", "")) for e in items for v in corrections._variants(e)}


def why_not(heard, meant, path, listed):
    """Reason why this pair is not proposed: already in the list (whatever its target), or corrections.check
    on its core (common word alone, refusals, length); None if it can be."""
    c = corrections.core(heard, meant, path)
    for h in dict.fromkeys((heard, c)):
        k = corrections._key(h)
        if k in listed:
            return "already in the list" if corrections._key(listed[k]) == corrections._key(meant) \
                else f"the list corrects it to \"{listed[k]}\""
    return corrections.check(c, meant, path) or (corrections.check(heard, meant, path) if c != heard else None)


def candidates(folder, path=corrections.PATH, seuil=None, files=None):
    """[{de, vers, n, exemples, why}] sorted by n: why = None (learnt) or the reason it is not."""
    seuil = seuil or corrections.SEUIL
    common = corrections.common_words(path)
    vocab = corrections.vocabulary(path)
    listed = _listed(path)
    seen = defaultdict(list)      # (heard key, meant) -> [(heard as written, dictation)]
    for dictated, reply in dictations(folder, files):
        for g, t in pairs(dictated, reply, common, vocab):
            seen[(corrections._key(corrections.core(g, t, path)), t)].append((g, dictated))
    # one target per heard text: the most frequent wins, the others are reported as ambiguous
    best = {}
    for (k, t), hits in seen.items():
        n = len({d for _, d in hits})
        if n > best.get(k, ("", 0))[1]:
            best[k] = (t, n)
    out = []
    for (k, t), hits in seen.items():
        dicts = list(dict.fromkeys(d for _, d in hits))
        n = len(dicts)
        if n < seuil:
            continue
        forms = [g for g, _ in hits]
        heard = max(set(forms), key=forms.count)
        why = None if best[k][0] == t else f"ambiguous: \"{heard}\" also -> \"{best[k][0]}\""
        why = why or why_not(heard, t, path, listed)
        out.append({"de": heard, "vers": t, "n": n, "dictees": dicts, "why": why})
    return sorted(out, key=lambda c: (-c["n"], c["de"].casefold()))


def default_sessions():
    env = os.environ.get("MAESTRO_DICTEE_SESSIONS")
    return [x for x in env.split(":") if x] if env else [str(Path.home() / ".claude" / "projects")]


def state_path(path):
    return Path(os.environ.get("MAESTRO_DICTEE_BACKFILL") or Path(path).with_name("dictee-backfill.json"))


def nightly(folders, path):
    """--new: the session files changed since the last run; every pair goes through corrections.propose
    (which counts once per dictation and adds at the threshold). -> (files read, dictations, {status: n})."""
    sp = state_path(path)
    try:
        state = json.loads(sp.read_text(encoding="utf-8"))
        seen = state.get("files") if isinstance(state, dict) and isinstance(state.get("files"), dict) else {}
    except (OSError, ValueError):
        seen = {}
    files, stamps = [], {}
    for f in session_files(folders):
        try:
            st = f.stat()
        except OSError:
            continue
        stamps[str(f)] = [st.st_mtime_ns, st.st_size]
        if seen.get(str(f)) != stamps[str(f)]:
            files.append(f)
    common = corrections.common_words(path)
    vocab = corrections.vocabulary(path)
    listed = _listed(path)
    counts = defaultdict(int)
    found = dictations(folders, files)
    for dictated, reply in found:
        for g, t in pairs(dictated, reply, common, vocab):
            if why_not(g, t, path, listed):
                counts["skipped"] += 1
                continue
            status, detail = corrections.propose(g, t, context=dictated, path=path)
            counts[status] += 1
            if status == "added":
                listed = _listed(path)
                print(f"  added: \"{g}\" → \"{t}\"")
    text = json.dumps({"version": 1, "last": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                       "files": stamps}, ensure_ascii=False, indent=1) + "\n"
    mode = sp.stat().st_mode & 0o777 if sp.exists() else 0o644
    corrections._write(sp, text, mode)
    return len(files), len(found), dict(counts)


def journal_path(path):
    return Path(os.environ.get("MAESTRO_DICTEE_JOURNAL") or Path(path).with_name("dictee-retouches.jsonl"))


def replay(journal, path):
    """--journal: every retouch of the desk's journal through corrections.edit_pairs, then corrections.propose
    (context = the sent text: a message counts once, as when it was sent). -> (messages read, {status: n})."""
    counts, n = defaultdict(int), 0
    with open(journal, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            said, sent = (e.get("said"), e.get("sent")) if isinstance(e, dict) else (None, None)
            if not isinstance(said, str) or not isinstance(sent, str) or not said or not sent:
                continue
            n += 1
            applied = [x for x in e.get("applied", []) if isinstance(x, str)] if isinstance(e.get("applied"), list) else []
            for h, m in corrections.edit_pairs(said, sent, applied, path=path):
                status, _ = corrections.propose(h, m, context=sent, path=path)
                counts[status] += 1
    return n, dict(counts)


OOV_MIN_DICT = 20000   # unknown words are a source only with a real word list on the host (hunspell, /usr/share/dict)
SUSPECTS_MAX = 100


def suspects_path(path):
    return Path(os.environ.get("MAESTRO_DICTEE_SUSPECTS") or Path(path).with_name("dictee-suspects.json"))


def _suggest(heard, vocab):
    """Closest term of the vocabulary (folded spelling, ratio >= 0.6), or ""."""
    fh, best = fold(heard), (0.6, "")
    for t in vocab:
        r = difflib.SequenceMatcher(None, fh, fold(t)).ratio()
        if r >= best[0]:
            best = (r, t)
    return best[1]


_ELISION = re.compile(r"^(?:jusqu|lorsqu|puisqu|quoiqu|qu|[ldjnsctm])['’]", re.I)   # « J'ai », « l'interface »


def _unknown_parts(word, common, r_norm):
    """Parts of a dictated word to check for the source "inconnu": the elision cut off (« j'avais » → « avais ») and
    split on hyphens (« Peux-tu » → « Peux », « tu »); the parts of 4+ letters, without digits, missing from the
    word lists and from the Producer's reply. [] when every part is a common word."""
    k = word.casefold()
    if k in common:
        return []
    out = []
    for part in _ELISION.sub("", word).split("-"):
        if len(part) >= 4 and not any(c.isdigit() for c in part) and part.casefold() not in common \
                and _norm(part) not in r_norm:
            out.append(part)
    return out


def suspects(folders, path, journal=None):
    """The list to check, for the Director (« Dictée » tab): [{de, vers (suggestion, may be ""), n, source, exemples}]
    sorted by n, SUSPECTS_MAX at most. Sources: "candidat" (pending candidate, any count), "retouche" (a group the
    Director retouched that the learning refused: rewritten, common word), "inconnu" (word missing from the host's
    word lists, not repeated by the Producer's reply, in 2+ dictations; only when the lists hold OOV_MIN_DICT words).
    Never a variant already in the list or refused."""
    common = corrections.common_words(path)
    vocab = corrections.vocabulary(path)
    listed = _listed(path)
    known = set(listed) | {corrections._key(v) for v in listed.values()} | {corrections._key(v) for v in vocab}
    found = {}

    def add(heard, meant, source, dictation, n=0):
        heard = " ".join(str(heard).split())
        k = corrections._key(heard)
        if not k or k in known or len(heard) > corrections.MAX_LEN or corrections.refused(heard, path):
            return
        s = found.setdefault(k, {"de": heard, "vers": "", "source": source, "ids": [], "n": 0, "exemples": []})
        s["vers"] = s["vers"] or (meant or "")
        d = " ".join(str(dictation).split())
        if d and d not in s["ids"]:
            s["ids"].append(d)
            if len(s["exemples"]) < 3:
                s["exemples"].append(d[:160])
        s["n"] = max(s["n"], n, len(s["ids"]))

    for r in corrections._load(corrections.candidats_path(path), "candidats")["candidats"]:
        if isinstance(r, dict) and isinstance(r.get("de"), str) and isinstance(r.get("vers"), str):
            ex = [x for x in r.get("exemples", []) if isinstance(x, str)] or [""]
            for x in ex:
                add(r["de"], r["vers"], "candidat", x, r["n"] if isinstance(r.get("n"), int) else 1)
    j = Path(journal) if journal else None
    if j and j.is_file():
        with open(j, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                said, sent = (e.get("said"), e.get("sent")) if isinstance(e, dict) else (None, None)
                if not isinstance(said, str) or not isinstance(sent, str) or said == sent:
                    continue
                learnt = set(corrections.edit_pairs(said, sent, path=path))
                a = [m.group(0) for m in corrections._EDIT_WORDS.finditer(said)]
                b = [m.group(0) for m in corrections._EDIT_WORDS.finditer(sent)]
                sm = difflib.SequenceMatcher(None, [w.casefold() for w in a], [w.casefold() for w in b], autojunk=False)
                for op, i1, i2, j1, j2 in sm.get_opcodes():
                    if op == "replace" and i2 - i1 <= MAX_GRAM and j2 - j1 <= MAX_GRAM:
                        g, t = " ".join(a[i1:i2]), " ".join(b[j1:j2])
                        if fold(g) != fold(t) and not _inflection(fold(g), fold(t)) \
                                and not any(corrections._key(h) == corrections._key(g) for h, _ in learnt):
                            add(g, t, "retouche", sent)
    if len(common) >= OOV_MIN_DICT:
        unknown = defaultdict(list)
        for dictated, reply in dictations(folders):
            r_norm = _norm(reply)
            for w in set(_WORDS.findall(dictated)):
                for part in _unknown_parts(w, common, r_norm):
                    unknown[part.casefold()].append((part, dictated))
        for k, hits in unknown.items():
            if len({d for _, d in hits}) >= 2:
                for w, d in hits:
                    add(w, _suggest(w, vocab), "inconnu", d)
    out = sorted(found.values(), key=lambda s: (-s["n"], s["de"].casefold()))[:SUSPECTS_MAX]
    return [{"de": s["de"], "vers": s["vers"], "n": s["n"], "source": s["source"], "exemples": s["exemples"]}
            for s in out]


def write_suspects(folders, path, journal=None):
    rows = suspects(folders, path, journal)
    sp = suspects_path(path)
    text = json.dumps({"version": 1, "date": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                       "suspects": rows}, ensure_ascii=False, indent=1) + "\n"
    corrections._write(sp, text, 0o600)
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description="Backfill of the dictation corrections from the Producer's sessions.")
    ap.add_argument("--sessions", action="append",
                    help="folder of the Claude Code transcripts (*.jsonl, read recursively); repeatable "
                         "(default: MAESTRO_DICTEE_SESSIONS, else ~/.claude/projects)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="list what would be added, write nothing")
    mode.add_argument("--new", action="store_true",
                      help="nightly: only the session files changed since the last run, every pair counted")
    mode.add_argument("--suspects", action="store_true",
                      help="write the list to check of the desk's « Dictée » tab (dictee-suspects.json next to the list)")
    mode.add_argument("--journal", nargs="?", const="", metavar="FILE",
                      help="replay the desk's journal of dictated messages (default dictee-retouches.jsonl next to the list)")
    ap.add_argument("--file", default=str(corrections.PATH), help=f"corrections file (default {corrections.PATH})")
    a = ap.parse_args(argv)
    if a.journal is not None:
        j = Path(a.journal) if a.journal else journal_path(a.file)
        try:
            n, counts = replay(j, a.file)
        except (OSError, ValueError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        print(f"{n} dictated message(s) read in {j}; "
              + (", ".join(f"{k}: {v}" for k, v in sorted(counts.items())) or "no retouch"))
        return 0
    folders = [Path(x) for x in (a.sessions or default_sessions())]
    missing = [str(f) for f in folders if not f.is_dir()]
    if missing:
        print(f"error: not a folder: {', '.join(missing)}", file=sys.stderr)
        return 1
    if a.suspects:
        try:
            rows = write_suspects(folders, a.file, journal_path(a.file))
        except (OSError, ValueError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        print(f"{len(rows)} suspect(s) written to {suspects_path(a.file)}")
        return 0
    if a.new:
        try:
            nfiles, ndict, counts = nightly(folders, a.file)
        except (OSError, ValueError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        print(f"{nfiles} session file(s) changed, {ndict} dictation(s) read; "
              + (", ".join(f"{k}: {v}" for k, v in sorted(counts.items())) or "no pair"))
        return 0
    found = dictations(folders)
    cands = candidates(folders, a.file)
    print(f"{len(found)} dictations read in {', '.join(map(str, folders))}; "
          f"{len(cands)} pair(s) seen in {corrections.SEUIL}+ dictations")
    added = 0
    for c in cands:
        head = f"  {c['n']:>3} × \"{c['de']}\" → \"{c['vers']}\""
        example = " ".join(c["dictees"][0].split())[:120]
        if c["why"]:
            print(f"{head}: skipped ({c['why']})")
            continue
        if a.dry_run:
            print(f"{head}: would be added    e.g. « {example} »")
            added += 1
            continue
        status = None
        for d in c["dictees"]:
            status, detail = corrections.propose(c["de"], c["vers"], context=d, path=a.file)
            if status in ("added", "known", "conflict", "refused"):
                break
        print(f"{head}: {status}" + (f" ({detail})" if status in ("conflict", "refused") else ""))
        added += status == "added"
    print(("would add" if a.dry_run else "added") + f": {added}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
