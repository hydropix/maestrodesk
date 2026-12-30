#!/usr/bin/env python3
"""Assembles the pending changelog entries of changelog.d/ into CHANGELOG.md, at a release (changelog.d/README.md).

    python3 tools/changelog.py           # inserts the entries under [Unreleased], then deletes their files
    python3 tools/changelog.py --check   # validates the files, changes nothing

Every file is validated before anything is written: one bad file and nothing changes. An entry already under
[Unreleased] is not inserted again, so a run cut between the write and the deletions is simply run again.
"""
import argparse
import os
import re
import sys
from pathlib import Path

CATEGORIES = ("Added", "Changed", "Deprecated", "Removed", "Fixed", "Security")  # Keep a Changelog, in its order
NAME = re.compile(r"\d{8}-\d{4}-[a-z0-9]+(?:-[a-z0-9]+)*\.(%s)\.md" % "|".join(c.lower() for c in CATEGORIES))
UNRELEASED = "## [Unreleased]"


def entries(lines: list[str]) -> list[str]:
    """The entries of a list of lines: each "- " line with the indented lines that continue it."""
    out: list[list[str]] = []
    inside = False
    for ln in lines:
        if ln.startswith("- "):
            out.append([ln])
            inside = True
        elif inside and ln.startswith("  ") and ln.strip():
            out[-1].append(ln)
        else:
            inside = False
    return ["\n".join(e) for e in out]


def content_error(text: str) -> str:
    """What is wrong with the text of a file ("" when nothing is)."""
    if text.startswith("\ufeff"):
        return "starts with a byte order mark (save it as UTF-8 without BOM)"
    lines = text.rstrip("\n").split("\n")
    if not lines[0].startswith("- "):
        return 'the first line does not start with "- "'
    for n, ln in enumerate(lines, 1):
        if ln.startswith("- ") and ln[2:].strip():
            continue
        if ln.startswith("  ") and ln.strip():
            continue
        return f'line {n}: neither an entry ("- text") nor its continuation (two spaces)'
    return ""


def read_pending(folder: Path) -> tuple[list[tuple[Path, str, list[str]]], list[str]]:
    """([(file, category, entries)] sorted by name, errors). README.md and hidden files are not entries."""
    found, errors = [], []
    for p in sorted(folder.iterdir() if folder.is_dir() else [], key=lambda x: x.name):
        if p.name == "README.md" or p.name.startswith("."):
            continue
        m = NAME.fullmatch(p.name)
        if not m or not p.is_file():
            errors.append(f"{p.name}: not named YYYYMMDD-HHMM-slug.category.md (changelog.d/README.md)")
            continue
        try:
            text = p.read_bytes().decode("utf-8").replace("\r\n", "\n")
        except UnicodeDecodeError:
            errors.append(f"{p.name}: not UTF-8")
            continue
        bad = content_error(text)
        if bad:
            errors.append(f"{p.name}: {bad}")
            continue
        found.append((p, m[1].capitalize(), entries(text.split("\n"))))
    return found, errors


def assemble(changelog: str, new: dict[str, list[str]]) -> tuple[str, int]:
    """(the changelog with the entries of `new` ({category: entries}) added under [Unreleased], how many were added).
    Lines are only inserted: at the top of the first section of the category, or in a new section at the top."""
    lines = changelog.split("\n")
    try:
        start = lines.index(UNRELEASED)
    except ValueError:
        raise ValueError(f'CHANGELOG.md has no "{UNRELEASED}" line') from None
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    seen = set(entries(lines[start:end]))
    inserts: list[tuple[int, list[str]]] = []
    missing: list[str] = []
    added = 0
    for cat in CATEGORIES:
        fresh = [e for e in dict.fromkeys(new.get(cat, [])) if e not in seen]
        if not fresh:
            continue
        added += len(fresh)
        block = "\n".join(fresh).split("\n")
        head = next((i for i in range(start + 1, end) if lines[i] == f"### {cat}"), None)
        if head is None:
            missing += [f"### {cat}", "", *block, ""]
            continue
        at = head + 1
        if at < len(lines) and not lines[at]:
            at += 1
        else:
            block = ["", *block]
        if at >= len(lines) or not lines[at].startswith("- "):
            block.append("")
        inserts.append((at, block))
    if missing:
        at = start + 1
        if at < len(lines) and not lines[at]:
            at += 1
        else:
            missing = ["", *missing]
        inserts.append((at, missing))
    for at, block in sorted(inserts, reverse=True):  # from the bottom: the positions above stay valid
        lines[at:at] = block
    return "\n".join(lines), added


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Assembles changelog.d/ into CHANGELOG.md (changelog.d/README.md).")
    ap.add_argument("--check", action="store_true", help="validate the files, change nothing")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent, help="repository (default: this one)")
    a = ap.parse_args(argv)
    found, errors = read_pending(a.root / "changelog.d")
    if errors:
        for e in errors:
            print(f"changelog: {e}", file=sys.stderr)
        print("changelog: nothing changed", file=sys.stderr)
        return 1
    if a.check:
        print(f"changelog: {len(found)} pending file(s), all valid")
        return 0
    if not found:
        print("changelog: nothing to assemble")
        return 0
    new: dict[str, list[str]] = {}
    for _, cat, items in reversed(found):  # newest file first, as the top of a section reads
        new.setdefault(cat, []).extend(items)
    target = a.root / "CHANGELOG.md"
    try:
        text, added = assemble(target.read_bytes().decode("utf-8"), new)
    except (OSError, ValueError) as e:
        print(f"changelog: {e}; nothing changed", file=sys.stderr)
        return 1
    if added:
        tmp = target.with_name("CHANGELOG.md.tmp")
        tmp.write_bytes(text.encode("utf-8"))
        tmp.chmod(target.stat().st_mode & 0o777)
        os.replace(tmp, target)
    for p, _, _ in found:
        p.unlink()
    print(f"changelog: {added} entr{'y' if added == 1 else 'ies'} added, {len(found)} file(s) deleted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
