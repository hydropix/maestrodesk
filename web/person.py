"""Who clicked: the rule of the actions that reach a PC (modules `run` and `power`, docs/run.md#server-side).

Only the page of the desk, opened by a person signed in through Cloudflare Access: never a process of the host, a
script with a token, nor a PC of the tailnet (a worker gets the Director's login from `tailscale whois`)."""
import ipaddress


def is_local(ip, binds):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return True
    a = getattr(a, "ipv4_mapped", None) or a
    return a.is_loopback or ip in binds or str(a) in binds


def identity_ok(who, test_local=False):
    """Only a Cloudflare Access identity (signed JWT, held by the browser). Not `tailscale:<login>`: any PC of the
    tailnet, a worker included, gets the Director's login from `tailscale whois` and can forge the page's headers.
    Not `token`: one shared secret, also held by host tools. Not `none`. Tests: `none` too."""
    who = str(who or "")
    return who.startswith("cloudflare:") or (test_local and who == "none")


def caller(app, handler, test_local=False):
    """Identity of the person who clicked, None if refused. A browser page of the desk only: Origin present (equal
    to the Host, checked by app.py), same-origin fetch (browsers send Sec-Fetch-Site on https only, the case of
    Cloudflare Access), no script token, not from the host itself, signed in through Cloudflare Access."""
    h, ip = handler.headers, handler.client_address[0]
    if not h.get("Origin") or h.get("Sec-Fetch-Site") != "same-origin" or h.get("Authorization"):
        return None
    if not test_local and is_local(ip, app.BINDS):
        return None
    who = app.AUTH.identify(ip, h) if app.AUTH is not None else None
    return who if identity_ok(who, test_local) else None
