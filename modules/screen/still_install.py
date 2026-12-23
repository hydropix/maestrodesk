#!/usr/bin/env python3
"""Adds still.js and clip.js to the page of the remote-screen tool (still.md): copies them next to the page as one file, desk-still.js, and adds
one <script> tag before </head>. Can be run again at will (after an update of the tool, before each start).

  python3 still_install.py --page <folder of the tool>/<page>.html --desk https://desk.example.com
  ... --check    nothing written: 0 = in place and up to date, 1 = missing or different
  ... --remove   page as before, script deleted
Exit code: 0 done, 1 --check found a difference, 2 refused (nothing written).
"""
import argparse
import hashlib
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

SOURCES = [Path(__file__).resolve().parent / n for n in ("still.js", "clip.js")]
NAME = "desk-still.js"
TAG = re.compile(rb'<script src="desk-still\.js[^>]*></script>')
HEAD = re.compile(rb"</head\s*>", re.I)
DESK = re.compile(r"https://[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:\d{1,5})?|http://(localhost|127\.0\.0\.1)(:\d{1,5})?", re.ASCII)


def tag(desk, script):
    """The hash changes the address with the script: no old copy from the cache of the browser."""
    return f'<script src="{NAME}?v={hashlib.sha256(script).hexdigest()[:12]}" data-desk="{desk}"></script>'.encode()


def with_tag(page, new):
    """Page (bytes) with this tag only; None when it has no </head>."""
    page = TAG.sub(b"", page)
    m = HEAD.search(page)
    return page[:m.start()] + new + page[m.start():] if m else None


def write(path, data, like):
    """Whole file or nothing, with the rights and owner of `like`."""
    st = like.stat()
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        shutil.copymode(like, tmp)
        if hasattr(os, "chown") and (st.st_uid, st.st_gid) != (os.stat(tmp).st_uid, os.stat(tmp).st_gid):
            os.chown(tmp, st.st_uid, st.st_gid)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--page", type=Path, required=True, help="HTML page of the tool that shows the stream")
    p.add_argument("--desk", help="exact origin of the desk (its public_url), without a path")
    what = p.add_mutually_exclusive_group()
    what.add_argument("--check", action="store_true")
    what.add_argument("--remove", action="store_true")
    a = p.parse_args(argv)

    def refuse(text):
        print(f"Refused: {text}", file=sys.stderr)
        return 2

    if not a.page.is_file():
        return refuse(f"page not found: {a.page}")
    page, target = a.page.read_bytes(), a.page.parent / NAME
    try:
        if a.remove:
            clean = TAG.sub(b"", page)
            if clean != page:
                write(a.page, clean, a.page)
            target.unlink(missing_ok=True)
            print("removed")
            return 0
        if not DESK.fullmatch(a.desk or "") or re.fullmatch(r"https://.*:443|http://.*:80", a.desk):
            return refuse("--desk: exact origin of the desk, https, lower case, no path, no default port")
        script = b"\n".join(p.read_bytes() for p in SOURCES)
        new = with_tag(page, tag(a.desk, script))
        if new is None:
            return refuse(f"no </head> in {a.page}")
        same = (target.is_file() and target.read_bytes() == script, new == page)
        if a.check:
            print("in place" if all(same) else f"to install again (script {'ok' if same[0] else 'missing or old'}, page {'ok' if same[1] else 'without the right tag'})")
            return 0 if all(same) else 1
        if not same[0]:
            write(target, script, a.page)
        if not same[1]:
            write(a.page, new, a.page)
        print("already in place" if all(same) else "installed")
        return 0
    except OSError as e:
        return refuse(str(e))


if __name__ == "__main__":
    sys.exit(main())
