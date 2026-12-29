#!/usr/bin/env python3
"""Proof that moving code changed nothing: python3 tests/check_move.py <base> [<head>]

Compares web/static/*.js, dispatch/*.py and web/*.py between <base> and <head> (default: the files on disk, not yet
committed ones included). <base> is replaced by its merge base with <head>, so that commits added to the base branch
meanwhile are not reported. Each group is compared as a whole: a line that only changed file or place is not shown.

  GONE   lines of the base found nowhere any more
  NEW    lines that were not in the base: the header and the imports of a new part are expected here, read them
  ORDER  two lines that followed each other inside a block and no longer do (moved with their lines shuffled or cut)

Blank lines are not compared; indentation and trailing spaces are. Order is checked inside blocks only: whole functions
and statements at column 0 may be arranged differently, and JavaScript statements at column 0 run in script order.
Exit code: 0 nothing to report, 1 something to read, 2 usage or git error.
Run it with the git that owns the clone (on a Windows clone: Windows Python, not WSL). Standard library only.
"""
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GROUPS = (("web/static", ".js"), ("dispatch", ".py"), ("web", ".py"))


def _lines(text):
    """[(number, line)] without the blank lines."""
    return [(i, s) for i, s in enumerate(text.replace("\r\n", "\n").split("\n"), 1) if s.strip()]


def _inside(line):
    """Is this line inside a block (indented, or closing one)?"""
    return line[0] in " \t)]}"


def _flat(files):
    """[(path, number, line, line before, line after)] of {path: text}."""
    out = []
    for path in sorted(files):
        rows = _lines(files[path])
        for k, (n, s) in enumerate(rows):
            out.append((path, n, s, rows[k - 1][1] if k else None, rows[k + 1][1] if k + 1 < len(rows) else None))
    return out


def _excess(rows, others):
    """The rows whose line is more frequent here than in the others. Among several copies of a line, the ones whose
    neighbours are not found together in the others come first."""
    left = Counter(r[2] for r in rows) - Counter(r[2] for r in others)
    pairs = {(r[2], r[4]) for r in others}
    copies = {}
    for r in rows:
        if r[2] in left:
            copies.setdefault(r[2], []).append(r)
    out = []
    for line, rs in copies.items():
        rs.sort(key=lambda r: ((r[3], line) in pairs) + ((line, r[4]) in pairs))
        out += rs[:left[line]]
    return sorted(out, key=lambda r: r[:2])


def compare(old, new):
    """{path: text} of one group, before and after -> (gone, added, order): [(path, number, line)] twice, then
    [(path, number, line, next line)]."""
    a, b = _flat(old), _flat(new)
    gone, added = _excess(a, b), _excess(b, a)
    lost = Counter((r[2], r[4]) for r in a) - Counter((r[2], r[4]) for r in b)
    shown = {r[2] for r in gone}  # already reported, their neighbours changed with them
    order = []
    for path, n, s, _, after in a:
        if after is None or not _inside(after) or s in shown or after in shown or not lost[(s, after)]:
            continue
        lost[(s, after)] -= 1
        order.append((path, n, s, after))
    return [r[:3] for r in gone], [r[:3] for r in added], order


def git(*args, root=ROOT, data=None):
    r = subprocess.run(["git", "-C", str(root), *args], input=data, capture_output=True)
    if r.returncode:
        raise RuntimeError(r.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed")
    return r.stdout


def _mine(path):
    folder, _, name = path.rpartition("/")
    return next((g for g in GROUPS if folder == g[0] and name.endswith(g[1])), None)


def at_commit(ref, root=ROOT):
    """{group: {path: text}} of a commit."""
    out = {g: {} for g in GROUPS}
    listed = git("ls-tree", "-r", "-z", "--name-only", ref, "--", "web", "dispatch", root=root).decode("utf-8")
    for path in filter(_mine, listed.split("\0")):
        out[_mine(path)][path] = git("show", f"{ref}:{path}", root=root).decode("utf-8")
    return out


def on_disk(root=ROOT):
    out = {g: {} for g in GROUPS}
    for g in GROUPS:
        for p in (Path(root) / g[0]).glob("*" + g[1]):
            out[g][f"{g[0]}/{p.name}"] = p.read_bytes().decode("utf-8")
    return out


def report(old, new, say=print):
    """Prints the differences; True when there is nothing to read."""
    clean = True
    for g in GROUPS:
        gone, added, order = compare(old[g], new[g])
        clean = clean and not (gone or added or order)
        say(f"{g[0]}/*{g[1]}: {len(gone)} gone, {len(added)} new, {len(order)} out of order")
        for title, rows in (("GONE ", gone), ("NEW  ", added)):
            for path, n, s in rows:
                say(f"  {title} {path}:{n}: {s}")
        for path, n, s, after in order:
            say(f"  ORDER {path}:{n}: {s.strip()}\n        no longer followed by: {after.strip()}")
    return clean


def main(argv):
    if len(argv) not in (1, 2) or argv[0].startswith("-"):
        print(re.search(r"python3 .*", __doc__).group(0), file=sys.stderr)
        return 2
    try:
        base = git("merge-base", argv[0], argv[1] if len(argv) > 1 else "HEAD").decode().strip()
        old = at_commit(base)
        new = at_commit(argv[1]) if len(argv) > 1 else on_disk()
    except RuntimeError as e:
        print(f"check_move.py: {e}", file=sys.stderr)
        return 2
    print(f"From {base[:10]} to {argv[1] if len(argv) > 1 else 'the files on disk'}")
    return 0 if report(old, new) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
