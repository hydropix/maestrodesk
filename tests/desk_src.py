"""Source text of the desk page scripts, for the tests that read JavaScript as text.

The desk code is spread over the scripts of web/static/: the <script> tags of index.html, then app.js (added by
layout.js at run time). A test that reads desk_js() keeps passing when code moves from app.js to one of them.
A new script must therefore have its own tag in index.html to be seen here.
mindmap.js and mindmap-ui.js are left out: they have their own tests (test_mindmap*.py).
"""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "web" / "static"
OWN_TESTS = ("mindmap.js", "mindmap-ui.js")


def desk_files():
    """Names of the scripts, in the order the page runs them; app.js last."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    tags = re.findall(r'<script\b[^>]*?\ssrc="/([^"?]+\.js)"', html)
    if not tags:
        raise AssertionError("no <script src> found in web/static/index.html")
    return [n for n in tags if n not in OWN_TESTS and n != "app.js"] + ["app.js"]


def desk_js():
    """The scripts one after the other; the newline keeps line anchors (^const ...) valid across files."""
    return "\n".join((STATIC / n).read_text(encoding="utf-8") for n in desk_files())
