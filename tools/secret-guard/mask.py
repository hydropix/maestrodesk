#!/usr/bin/env python3
"""mask.py - run a command or read a file without displaying its secrets (secret_mask.py).

The whole output is read in memory, masked, and only then displayed or written. After an internal error or with an
unusable config, nothing of the raw output is displayed.

    python mask.py cmd [-o FILE] -- <command...>     runs it, masks stdout AND stderr, keeps its exit code
    python mask.py file [-o FILE] <path...>          reads files (.env, compose, JSON)
    <command> 2>&1 | python mask.py                  filter (stdin)

Prefer "cmd --" to the filter: it keeps the exit code and covers stderr. No endless stream (logs -f).
Rules of the installation: section "mask" of config.json next to this script, or of the file named by
SECRET_GUARD_CONFIG; without a file, the built-in rules only. Exit codes: those of the command; 2 bad usage or
config; 70 internal error.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from secret_mask import Masker, decode  # noqa: E402


class Refused(Exception):
    """Error whose text is written here: safe to display."""


def options():
    """Arguments of Masker. A rule that cannot be read stops everything: fewer rules would show more."""
    named = os.environ.get("SECRET_GUARD_CONFIG")
    path = Path(named) if named else HERE / "config.json"
    if not named and not path.exists():
        return {}
    try:
        config = json.loads(path.read_text("utf-8-sig"))
        section = config.get("mask") or {}
        unknown = set(section) - {"extra_names", "record_fields", "section_names"}
        if unknown:
            raise ValueError("unknown key: " + ", ".join(sorted(unknown)))
        res = {}
        for field in ("record_fields", "section_names"):
            value = section.get(field) or []
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError(f"{field}: list of names expected")
            res[field] = value
        if section.get("extra_names"):
            res["extra_names"] = re.compile(section["extra_names"], re.I)
        return res
    except (OSError, ValueError, AttributeError, TypeError, re.error) as e:
        raise Refused(f"config {path}: {e}; nothing displayed") from None


def run(args):
    """-> (masked output, masked errors, exit code, output file)"""
    mode, target = args.pop(0) if args else "stdin", None
    if len(args) >= 2 and args[0] == "-o":
        target, args = args[1], args[2:]
    masker = Masker(**options())                 # before the command runs or stdin is read
    if mode == "stdin":
        return masker(decode(sys.stdin.buffer.read())), "", 0, target
    if mode == "cmd":
        args = args[1:] if args[:1] == ["--"] else args
        exe = shutil.which(args[0]) if args else None
        if not exe:
            raise Refused("command missing or not found")
        p = subprocess.run([exe, *args[1:]], capture_output=True)
        out, err = masker(decode(p.stdout)), masker(decode(p.stderr))
        return masker(out) if err else out, err, p.returncode, target     # again: values learnt in stderr
    if mode == "file" and args:
        parts = []
        for f in args:
            try:
                parts.append((f"==> {f} <==\n" if len(args) > 1 else "") + masker(decode(Path(f).read_bytes())))
            except OSError as e:
                raise Refused(f"{f}: {e.strerror}") from None
        return "\n".join(parts), "", 0, target
    raise Refused("usage: mask.py [cmd [-o FILE] -- command... | file [-o FILE] path...]  (or a filter on stdin)")


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace", newline="")
    if sys.argv[1:] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    try:
        out, err, code, target = run(sys.argv[1:])
        if target:
            Path(target).write_bytes(out.encode())
            print(f"mask: masked output written to {target}")
        else:
            sys.stdout.write(out + ("" if not out or out.endswith("\n") else "\n"))
        sys.stderr.write(err)
        return code
    except Refused as e:
        print(f"mask: {e}", file=sys.stderr)
        return 2
    except Exception as e:                       # never a traceback: it could quote the raw data
        print(f"mask: internal error ({type(e).__name__}), raw output NOT displayed", file=sys.stderr)
        return 70


if __name__ == "__main__":
    sys.exit(main())
