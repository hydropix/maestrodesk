"""Screen module: address of the web page that shows each PC's screen (setting screen_urls), given to the desk.

Off by default. It only provides links: access to the screen is protected by the tool behind the address (README.md).
"""
import sys
import urllib.parse

_warned = set()  # (machine, repr of the value) already reported: /api/state is read every 2 s


def valid_url(value):
    """True for an http(s) address with a host, without credentials nor characters that URL parsers drop or rewrite."""
    if not isinstance(value, str) or "\\" in value or any(c.isspace() or not c.isprintable() for c in value):
        return False
    try:
        u = urllib.parse.urlsplit(value)
        u.port  # raises ValueError when out of range or not a number
    except ValueError:
        return False
    return u.scheme in ("http", "https") and bool(u.hostname) and "@" not in u.netloc


def _warn(key, text):
    if key not in _warned:
        _warned.add(key)
        print(f"module screen: {text}", file=sys.stderr, flush=True)


def urls(raw):
    """{machine: address}: the valid entries of the setting; a refused one is logged once, without its address."""
    out = {}
    for machine, url in raw.items():
        if valid_url(url):
            out[machine] = url
        else:
            _warn((machine, repr(url)), f"address of {machine!r} refused (screen_urls: http(s) address, no credentials)")
    return out


def register(api):
    def state():
        try:
            raw = api.dispatch.settings.get("screen_urls", api.dispatch.load_config())
        except ValueError as e:
            _warn(("", type(e).__name__), "setting screen_urls is not a JSON object {machine: address}")
            return {}
        return urls(raw)

    api.state("screen_urls", state)
