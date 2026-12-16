"""Backfill of the dictation corrections list from the Producer's past sessions (modules/voice/README.md).

Reads Claude Code transcripts (*.jsonl of a folder given on the command line), takes each dictated message
(prefix "[voice] ", old forms "[dictated] ", "[dictée] ") and the Producer's reply to it, and looks for a
mangled name the Producer wrote correctly in its reply: a group of 1 to 3 words of the dictation that the
reply does not repeat, close in spelling (accents, case and separators ignored) to a group of the reply that
the dictation does not contain: "Maïstro" -> "Maestro", "Pixar" -> "Pixart", "Open Project" -> "OpenProject".

A pair is kept when it comes back in at least corrections.SEUIL distinct dictations and passes the rules of
corrections.check (common word alone, refusals, length). Then:
  --dry-run   prints what would be added, writes nothing
  (default)   reports each dictation through corrections.propose (same counting, lock, .bak, atomic
              write): the variant is added to the list, exactly as if the Producer had reported it.

  python3 ~/voice/backfill.py --sessions <folder of .jsonl> [--dry-run] [--file <list>]
Standard library only, no tokens.
"""
import argparse
import difflib
import json
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corrections  # noqa: E402

PREFIXES = ("[voice] ", "[dictated] ", "[dictée] ")   # modules/voice/voice.py PREFIXES
MAX_GRAM = 3        # words per group, on each side
MIN_RATIO = 0.8     # spelling similarity (difflib) of the folded texts
MIN_LEN = 4         # folded characters at least
REPLY_MAX = 12000   # characters of the reply read
_WORDS = re.compile(r"\w+(?:['’\-]\w+)*")
_NOTE = re.compile(r"\n\s*\[corrections ?:.*$", re.S)                     # hidden note of the desk
_PLACE = re.compile(r"\n\s*\((?:depuis|from) ?:[^\n]*\)\s*$")            # place mention of the desk


def fold(s):
    """Comparison form: no accents, no case, no separators."""
    s = unicodedata.normalize("NFKD", s.casefold())
    return re.sub(r"[\W_]+", "", "".join(c for c in s if not unicodedata.combining(c)))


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


def dictations(folder):
    """[(dictated text, reply text)] of every session file, without duplicates (resumed sessions repeat
    their history, sometimes cut before the reply: the same dictation counts once, with its longest reply)."""
    out = {}   # dictation (normalised) -> (text, reply): the copy with the longest reply wins
    for f in sorted(Path(folder).glob("*.jsonl")):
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


def _inflection(a, b):
    """Same word up to a plural or feminine ending (tâche / tâches): not a mishearing."""
    short, long_ = sorted((a, b), key=len)
    return long_.startswith(short) and long_[len(short):] in ("s", "x", "e", "es")


def _norm(text):
    """Words without case, separated by single spaces, with spaces around: whole-word containment."""
    return " " + " ".join(w for w in re.split(r"[\W_]+", text.casefold()) if w) + " "


def _name_like(w):
    return any(c.isupper() or c.isdigit() for c in w)


def pairs(dictated, reply, common):
    """{(heard, meant)} of one dictation: for each group heard, the closest group of the reply."""
    d_norm, r_norm = _norm(dictated), _norm(reply)
    targets = {}
    for t, tw in grams(reply):
        ft = fold(t)
        if len(ft) < MIN_LEN or _norm(t) in d_norm:
            continue   # too short, or the dictation already says it
        if len(tw) == 1 and tw[0].casefold() in common and not _name_like(tw[0]):
            continue   # a name is what gets mangled, not an ordinary word ("Maestro" is in some dictionaries)
        if len(tw) > 1 and not all(map(_name_like, tw)):
            continue   # several words: a name ("Claude Code"), not a piece of sentence ("le Maestro")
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
            if ft != fg and _inflection(ft, fg):
                continue
            r = 1.0 if ft == fg else difflib.SequenceMatcher(None, fg, ft).ratio()
            if r >= MIN_RATIO and (best is None or (r, -len(tw)) > best[0]):
                best = ((r, -len(tw)), t)
        if best:
            found.add((g, best[1]))
    # "Pixar est" -> "Pixart" when "Pixar" -> "Pixart" is there too: keep the shortest heard group
    return {(g, t) for g, t in found
            if not any(t2 == t and g2 != g and _norm(g2) in _norm(g) for g2, t2 in found)}


def candidates(folder, path=corrections.PATH, seuil=None):
    """[{de, vers, n, exemples, why}] sorted by n: why = None (learnt) or the reason it is not."""
    seuil = seuil or corrections.SEUIL
    common = corrections.common_words(path)
    seen = defaultdict(list)      # (heard key, meant) -> [(heard as written, dictation)]
    for dictated, reply in dictations(folder):
        for g, t in pairs(dictated, reply, common):
            seen[(corrections._key(g), t)].append((g, dictated))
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
        why = why or corrections.check(heard, t, path)
        out.append({"de": heard, "vers": t, "n": n, "dictees": dicts, "why": why})
    return sorted(out, key=lambda c: (-c["n"], c["de"].casefold()))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Backfill of the dictation corrections from the Producer's sessions.")
    ap.add_argument("--sessions", required=True, help="folder of the Claude Code transcripts (*.jsonl)")
    ap.add_argument("--dry-run", action="store_true", help="list what would be added, write nothing")
    ap.add_argument("--file", default=str(corrections.PATH), help=f"corrections file (default {corrections.PATH})")
    a = ap.parse_args(argv)
    folder = Path(a.sessions)
    if not folder.is_dir():
        print(f"error: {folder} is not a folder", file=sys.stderr)
        return 1
    found = dictations(folder)
    cands = candidates(folder, a.file)
    print(f"{len(found)} dictations read in {folder}; {len(cands)} pair(s) seen in {corrections.SEUIL}+ dictations")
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
