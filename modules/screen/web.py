"""Screen module: address of the web page that shows each PC's screen (setting screen_urls), given to the desk, and the
machines whose page may also be framed in a window of the desk (setting screen_window).

Off by default. Access to the screen is protected by the tool behind the address, not here (README.md).
"""
import re
import sys
import urllib.parse

LOOPBACK = ("localhost", "127.0.0.1")
HOST = re.compile(r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?", re.ASCII)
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


def origin(url):
    """Origin of an address as a browser writes it (default port left out), for frame-src; None when the address cannot
    be framed: not https (http only on loopback), or a host that is not a plain ASCII name (wildcard, `;`, IPv6...)."""
    if not valid_url(url):
        return None
    u = urllib.parse.urlsplit(url)
    if not HOST.fullmatch(u.hostname) or (u.scheme == "http" and u.hostname not in LOOPBACK):
        return None
    default = {"http": 80, "https": 443}[u.scheme]
    return f"{u.scheme}://{u.hostname}" + (f":{u.port}" if u.port not in (None, default) else "")


def windows(names, addresses, desk):
    """({machine: origin}, {machine: reason}): the screens a card of the desk may show, and those it cannot although they
    are listed. `desk` = public_url: without it, nothing (reason "public_url": the page could not tell its usual address);
    reason "address": not https, or the desk's own origin (the frame's sandbox would protect nothing)."""
    out, refused = {}, {}
    home = origin(desk) if desk else None
    if names and not home:
        _warn(("", "public_url"), "setting screen_window ignored: public_url is empty or not an https address")
        return out, {m: "public_url" for m in names if isinstance(m, str) and m in addresses}
    for machine in names:
        o = origin(addresses.get(machine)) if isinstance(machine, str) else None
        if o and o != home:
            out[machine] = o
        else:
            if isinstance(machine, str) and machine in addresses:
                refused[machine] = "address"
            _warn((repr(machine), "window", repr(o)), f"no window for {machine!r} (screen_window: needs an https address in "
                  "screen_urls, on another origin than the desk)")
    return out, refused


def register(api):
    get = api.dispatch.settings.get

    def addresses(cfg):
        try:
            return urls(get("screen_urls", cfg))
        except ValueError as e:
            _warn(("", type(e).__name__), "setting screen_urls is not a JSON object {machine: address}")
            return {}

    def framed():
        cfg = api.dispatch.load_config()
        try:
            names = get("screen_window", cfg)
        except ValueError:
            _warn(("", "screen_window"), "setting screen_window is not a list of machines")
            return {}, {}
        return windows(names, addresses(cfg), get("public_url", cfg)) if names else ({}, {})

    api.state("screen_urls", lambda: addresses(api.dispatch.load_config()))
    api.state("screen_window", lambda: list(framed()[0]))
    api.state("screen_refused", lambda: framed()[1])
    api.frame_src(lambda: framed()[0].values())
