"""Desk authentication: who may open the web desk.

Pure module (stdlib, `cryptography` imported lazily for Cloudflare Access only, no fcntl): importable and
testable on any OS. The HTTP handler of `app.py` calls `Auth.guard(handler)` first thing in `do_GET` /
`do_POST`; everything else (Host allow-list, Sec-Fetch-Site, X-Maestro header) stays where it was.

Modes (setting `web_auth`, a comma-separated list: a request passes if ANY listed mode accepts it):
  none               no authentication; allowed only when every listen address is loopback
                     (`check_startup` refuses to start otherwise, unless explicitly overridden).
  token              shared secret (password or random token): `/login` form -> signed session cookie
                     (`HttpOnly; Secure; SameSite=Strict`), or `Authorization: Bearer <token>` for scripts.
                     Secret from `MAESTRO_WEB_TOKEN` or the file `$MAESTRO_INSTANCE/web-token`, either the
                     plain secret or a `pbkdf2_sha256$...` hash (`python3 auth.py hash`).
                     Constant-time comparison, failed attempts limited per client and globally.
  cloudflare-access  Cloudflare Access in front of the desk: the `Cf-Access-Jwt-Assertion` JWT (or the
                     `CF_Authorization` cookie) is verified (RS256 signature against the team's public keys,
                     audience, issuer, expiry), not merely checked for presence.
  tailscale          the peer address is resolved with `tailscale whois`; optional allow-list of login
                     names (setting `tailscale_users`, empty = any user the local tailscaled can identify).

Note: a `Secure` cookie is not stored by browsers over plain http, except on localhost. Token mode
therefore needs https in front (reverse proxy, `tailscale serve`, tunnel) or a loopback address.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import ipaddress
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

MODES = ("none", "token", "cloudflare-access", "tailscale")
COOKIE = "maestro_session"
SESSION_DAYS = 30
FAIL_WINDOW = 600          # s: sliding window of the attempt limiter
FAIL_PER_CLIENT = 5        # failed logins per client address in the window
FAIL_GLOBAL = 30           # failed logins, all clients together, in the window
JWT_LEEWAY = 60            # s of clock skew accepted on exp / nbf / iat
CERTS_TTL = 3600           # s: Cloudflare public keys cache
CERTS_RETRY = 60           # s: minimum delay between two key fetches (unknown kid)
WHOIS_TTL = 60             # s: tailscale whois cache (positive), negative answers cached 10 s
PBKDF2_ITER = 300_000
# Reachable without authentication: needed before login or fetched without cookies by browsers
PUBLIC_PATHS = frozenset({"/login", "/logout", "/icon.svg", "/icon-192.png", "/icon-512.png",
                          "/manifest.webmanifest"})
LOGIN_CSP = ("default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; form-action 'self'; "
             "frame-ancestors 'none'; base-uri 'none'")


class AuthConfigError(ValueError):
    """Invalid or incomplete authentication settings (the desk refuses to start)."""


# ---------- helpers ----------

def parse_modes(value) -> list[str]:
    """'token, tailscale' -> ['token', 'tailscale']; unknown names and 'none' mixed with others are errors."""
    items = value if isinstance(value, (list, tuple)) else str(value or "none").split(",")
    modes = [m.strip().lower() for m in items if str(m).strip()] or ["none"]
    bad = [m for m in modes if m not in MODES]
    if bad:
        raise AuthConfigError(f"web_auth: unknown mode(s) {', '.join(bad)} (expected: {', '.join(MODES)})")
    if "none" in modes and len(modes) > 1:
        raise AuthConfigError("web_auth: 'none' cannot be combined with another mode")
    return list(dict.fromkeys(modes))


def is_loopback(bind: str) -> bool:
    b = bind.strip().strip("[]")
    if b == "localhost":
        return True
    try:
        return ipaddress.ip_address(b).is_loopback
    except ValueError:
        return False


def b64url_decode(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def hash_secret(secret: str, iterations: int = PBKDF2_ITER, salt: bytes | None = None) -> str:
    """pbkdf2_sha256$<iterations>$<salt b64>$<hash b64>, to store in the web-token file instead of the secret."""
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", secret.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_secret(candidate: str, stored: str) -> bool:
    """Constant-time check of a candidate against the stored secret (plain or pbkdf2 hash)."""
    if not candidate or not stored:
        return False
    if stored.startswith("pbkdf2_sha256$"):
        try:
            _, it, salt, want = stored.split("$", 3)
            dk = hashlib.pbkdf2_hmac("sha256", candidate.encode(), base64.b64decode(salt), int(it))
        except (ValueError, TypeError):
            return False
        return hmac.compare_digest(dk, base64.b64decode(want))
    return hmac.compare_digest(candidate.encode(), stored.encode())


# ---------- failed-attempt limiter ----------

class Limiter:
    """Failed attempts in a sliding window, per client and globally (thread-safe)."""

    def __init__(self, per_client=FAIL_PER_CLIENT, total=FAIL_GLOBAL, window=FAIL_WINDOW, clock=time.monotonic):
        self.per_client, self.total, self.window, self.clock = per_client, total, window, clock
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, now):
        for k in list(self._fails):
            self._fails[k] = [t for t in self._fails[k] if now - t < self.window]
            if not self._fails[k]:
                del self._fails[k]

    def blocked(self, client: str) -> bool:
        with self._lock:
            self._prune(self.clock())
            return (len(self._fails.get(client, ())) >= self.per_client
                    or sum(len(v) for v in self._fails.values()) >= self.total)

    def fail(self, client: str):
        with self._lock:
            self._fails.setdefault(client, []).append(self.clock())

    def success(self, client: str):
        with self._lock:
            self._fails.pop(client, None)


# ---------- signed session cookie ----------

class Sessions:
    """Stateless session cookie `v1.<expiry>.<nonce>.<hmac>`. The signing key mixes a random server key
    (kept on disk so sessions survive a restart) with a fingerprint of the secret: changing the secret
    logs every browser out."""

    def __init__(self, server_key: bytes, secret_fingerprint: bytes, days: int = SESSION_DAYS, clock=time.time):
        self.key = hmac.new(server_key, b"maestro-session|" + secret_fingerprint, hashlib.sha256).digest()
        self.ttl, self.clock = days * 86400, clock

    def _sig(self, payload: str) -> str:
        return base64.urlsafe_b64encode(hmac.new(self.key, payload.encode(), hashlib.sha256).digest()).decode().rstrip("=")

    def issue(self) -> str:
        payload = f"v1.{int(self.clock()) + self.ttl}.{secrets.token_urlsafe(12)}"
        return f"{payload}.{self._sig(payload)}"

    def valid(self, value: str | None) -> bool:
        if not value or value.count(".") != 3:
            return False
        payload, _, sig = value.rpartition(".")
        if not hmac.compare_digest(sig, self._sig(payload)):
            return False
        try:
            return int(payload.split(".")[1]) > self.clock()
        except ValueError:
            return False

    def cookie(self, value: str) -> str:
        return f"{COOKIE}={value}; Path=/; Max-Age={self.ttl}; HttpOnly; Secure; SameSite=Strict"

    @staticmethod
    def clear_cookie() -> str:
        return f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Strict"


def load_server_key(paths) -> bytes:
    """32 random bytes kept in the first writable path (created 0600); in memory if none is writable."""
    for p in [Path(x) for x in paths]:
        try:
            return p.read_bytes()[:64] or _create_key(p)
        except FileNotFoundError:
            try:
                return _create_key(p)
            except OSError:
                continue
        except OSError:
            continue
    print("auth: no writable place for the session key, sessions end at restart", file=sys.stderr, flush=True)
    return secrets.token_bytes(32)


def _create_key(p: Path) -> bytes:
    p.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key)
    return key


def cookie_value(header: str | None, name: str) -> str | None:
    for part in (header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == name:
            return v
    return None


# ---------- Cloudflare Access JWT ----------

class CloudflareAccess:
    """Verifies the Access JWT: RS256 signature with the team's keys, `aud`, `iss`, `exp` / `nbf`."""

    def __init__(self, team: str, aud: str, fetch=None, clock=time.time):
        team = team.strip().removeprefix("https://").strip("/")
        if not team or not aud:
            raise AuthConfigError("cloudflare-access needs cf_access_team and cf_access_aud")
        self.domain = team if "." in team else f"{team}.cloudflareaccess.com"
        self.issuer = f"https://{self.domain}"
        self.aud = aud.strip()
        self.fetch = fetch or self._fetch
        self.clock = clock
        self._keys: dict[str, object] = {}
        self._fetched = 0.0   # last successful key fetch
        self._tried = 0.0     # last attempt, successful or not (throttle)
        self._lock = threading.Lock()

    def _fetch(self) -> dict:
        with urllib.request.urlopen(f"{self.issuer}/cdn-cgi/access/certs", timeout=5) as r:
            return json.load(r)

    def _key(self, kid: str):
        now = self.clock()
        with self._lock:
            stale = not self._fetched or now - self._fetched > CERTS_TTL
            if (kid not in self._keys or stale) and (not self._tried or now - self._tried > CERTS_RETRY):
                self._tried = now  # endpoint down: at most one attempt per CERTS_RETRY, not one per request
                try:
                    self._keys = {k["kid"]: jwk_to_key(k) for k in self.fetch().get("keys", [])
                                  if k.get("kty") == "RSA" and k.get("kid")}
                    self._fetched = now
                except Exception as e:  # noqa: BLE001  (network or format error: keep the old keys)
                    print(f"auth: Cloudflare keys not fetched ({e!r})", file=sys.stderr, flush=True)
            return self._keys.get(kid)

    def verify(self, token: str | None) -> dict | None:
        """Claims if the token is valid, else None."""
        if not token or token.count(".") != 2:
            return None
        try:
            h64, p64, s64 = token.split(".")
            header, claims = json.loads(b64url_decode(h64)), json.loads(b64url_decode(p64))
            sig = b64url_decode(s64)
        except (ValueError, TypeError):
            return None
        if not isinstance(header, dict) or not isinstance(claims, dict) or header.get("alg") != "RS256":
            return None
        key = self._key(str(header.get("kid", "")))
        if key is None:
            return None
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
        try:
            key.verify(sig, f"{h64}.{p64}".encode(), padding.PKCS1v15(), hashes.SHA256())
        except InvalidSignature:
            return None
        now = self.clock()
        aud = claims.get("aud")
        auds = aud if isinstance(aud, list) else [aud]
        try:
            if self.aud not in auds or claims.get("iss") != self.issuer:
                return None
            if float(claims.get("exp", 0)) < now - JWT_LEEWAY:
                return None
            if "nbf" in claims and float(claims["nbf"]) > now + JWT_LEEWAY:
                return None
        except (TypeError, ValueError):
            return None
        return claims


def jwk_to_key(jwk: dict):
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers
    n = int.from_bytes(b64url_decode(jwk["n"]), "big")
    e = int.from_bytes(b64url_decode(jwk["e"]), "big")
    return RSAPublicNumbers(e, n).public_key()


# ---------- Tailscale ----------

class Tailscale:
    """Peer identity through `tailscale whois --json <ip>` (cached)."""

    def __init__(self, users=(), binary: str | None = None, run=subprocess.run, clock=time.monotonic):
        self.users = {u.strip().lower() for u in users or () if str(u).strip()}
        self.binary = binary or os.environ.get("MAESTRO_TAILSCALE") or shutil.which("tailscale") or "tailscale"
        self.run, self.clock = run, clock
        self._cache: dict[str, tuple[float, str | None]] = {}
        self._lock = threading.Lock()

    def login(self, ip: str) -> str | None:
        now = self.clock()
        with self._lock:
            hit = self._cache.get(ip)
            if hit and hit[0] > now:
                return hit[1]
        login = None
        try:
            out = self.run([self.binary, "whois", "--json", ip], capture_output=True, text=True, timeout=3)
            if out.returncode == 0:
                data = json.loads(out.stdout or "{}")
                login = ((data.get("UserProfile") or {}).get("LoginName") or "").strip() or None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            login = None
        with self._lock:
            self._cache[ip] = (now + (WHOIS_TTL if login else 10), login)
        return login

    def allows(self, ip: str) -> str | None:
        login = self.login(ip)
        if login and (not self.users or login.lower() in self.users):
            return login
        return None


# ---------- the guard ----------

class Auth:
    def __init__(self, modes, binds, token: str = "", key_paths=(), cf_team: str = "", cf_aud: str = "",
                 tailscale_users=(), allow_open: bool = False, tailscale: Tailscale | None = None,
                 cloudflare: CloudflareAccess | None = None):
        self.modes = parse_modes(modes)
        self.binds = list(binds)
        self.allow_open = allow_open
        self.token = (token or "").strip()
        self.limiter = Limiter()
        self.sessions = None
        self.cf = cloudflare
        self.ts = tailscale
        if "token" in self.modes:
            if not self.token:
                raise AuthConfigError("token mode: set MAESTRO_WEB_TOKEN or write the secret (or its hash) "
                                      "to $MAESTRO_INSTANCE/web-token")
            fp = hashlib.sha256(self.token.encode()).digest()
            self.sessions = Sessions(load_server_key(key_paths), fp)
        if "cloudflare-access" in self.modes and self.cf is None:
            self.cf = CloudflareAccess(cf_team, cf_aud)
        if "tailscale" in self.modes and self.ts is None:
            self.ts = Tailscale(tailscale_users)
        self._bearer_ok: set[bytes] = set()

    @classmethod
    def from_settings(cls, settings, binds, key_paths, allow_open=False):
        """Build from dispatch/settings.py (web_auth, cf_access_team, cf_access_aud, tailscale_users)."""
        token = os.environ.get("MAESTRO_WEB_TOKEN", "")
        if not token:
            try:
                token = (settings.instance_dir() / "web-token").read_text(encoding="utf-8").strip()
            except OSError:
                token = ""
        return cls(settings.get("web_auth"), binds, token=token, key_paths=key_paths,
                   cf_team=settings.get("cf_access_team"), cf_aud=settings.get("cf_access_aud"),
                   tailscale_users=settings.get("tailscale_users"), allow_open=allow_open)

    # ----- startup -----

    def check_startup(self):
        """Raise AuthConfigError if the desk would listen on a non-local address without authentication."""
        exposed = [b for b in self.binds if not is_loopback(b)]
        if self.modes == ["none"] and exposed and not self.allow_open:
            raise AuthConfigError(
                f"refusing to listen on {', '.join(exposed)} without authentication. Set web_auth "
                f"(token, cloudflare-access, tailscale) or bind to 127.0.0.1; to accept the risk anyway: "
                f"MAESTRO_WEB_INSECURE_NO_AUTH=1 or --insecure-no-auth")
        if self.ts is not None and not (os.path.sep in self.ts.binary and os.path.exists(self.ts.binary)
                                        or shutil.which(self.ts.binary)):
            raise AuthConfigError(f"tailscale mode: '{self.ts.binary}' not found")

    def describe(self) -> str:
        return ", ".join(self.modes) + (" (open on purpose)" if self.allow_open and self.modes == ["none"] else "")

    # ----- per request -----

    def identify(self, client_ip: str, headers) -> str | None:
        """Who is calling ('none', 'token', 'cloudflare:<email>', 'tailscale:<login>'), or None if refused."""
        if self.modes == ["none"]:
            return "none"
        if self.sessions is not None:
            if self.sessions.valid(cookie_value(headers.get("Cookie"), COOKIE)):
                return "token"
            auth = headers.get("Authorization") or ""
            if auth.startswith("Bearer ") and self._bearer(auth[7:].strip(), client_ip):
                return "token"
        if self.cf is not None:
            claims = self.cf.verify(headers.get("Cf-Access-Jwt-Assertion")
                                    or cookie_value(headers.get("Cookie"), "CF_Authorization"))
            if claims:
                return f"cloudflare:{claims.get('email') or claims.get('sub') or '?'}"
        if self.ts is not None:
            login = self.ts.allows(client_ip)
            if login:
                return f"tailscale:{login}"
        return None

    def _bearer(self, candidate: str, client: str) -> bool:
        digest = hashlib.sha256(candidate.encode()).digest()
        if digest in self._bearer_ok:  # pbkdf2 is slow: remember a verified token
            return True
        if self.limiter.blocked(client):
            return False
        if verify_secret(candidate, self.token):
            self._bearer_ok.add(digest)
            self.limiter.success(client)
            return True
        self.limiter.fail(client)
        return False

    def login(self, client: str, candidate: str) -> tuple[int, str | None]:
        """(HTTP code, cookie value): 200 + cookie, 401 wrong secret, 429 too many attempts."""
        if self.sessions is None:
            return 404, None
        if self.limiter.blocked(client):
            return 429, None
        if verify_secret(candidate, self.token):
            self.limiter.success(client)
            return 200, self.sessions.issue()
        self.limiter.fail(client)
        return 401, None

    def guard(self, handler) -> bool:
        """True = go on. False = the response (401 / login page / redirect) has been written."""
        path = handler.path.split("?", 1)[0]
        if path == "/login" and self.sessions is not None:
            if handler.command == "POST":
                self._login_post(handler)
            else:
                self._login_page(handler, 200)
            return False
        if path == "/logout" and self.sessions is not None:
            self._send(handler, 303, b"", "text/plain", [("Location", "/login"), ("Set-Cookie", Sessions.clear_cookie())])
            return False
        if path in PUBLIC_PATHS:
            return True
        if self.identify(handler.client_address[0], handler.headers):
            return True
        if path.startswith("/api/") or handler.command != "GET":
            body = json.dumps({"error": "authentication required"}).encode()
            self._send(handler, 401, body, "application/json; charset=utf-8")
        elif self.sessions is not None:
            self._send(handler, 303, b"", "text/plain", [("Location", "/login")])
        else:
            self._send(handler, 401, b"Authentication required.\n", "text/plain; charset=utf-8")
        return False

    # ----- login page -----

    def _login_post(self, handler):
        # Same-origin form only (login CSRF): Origin, when sent, must be this host
        origin, host = handler.headers.get("Origin"), handler.headers.get("Host")
        if (origin and origin not in (f"http://{host}", f"https://{host}")) or \
                handler.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
            return self._login_page(handler, 403, i18n.t("srv.login_origin"))
        try:
            length = int(handler.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if not 0 <= length <= 4096:
            return self._login_page(handler, 400, i18n.t("srv.invalid_request"))
        form = urllib.parse.parse_qs(handler.rfile.read(length).decode("utf-8", "replace"))
        code, value = self.login(handler.client_address[0], (form.get("token") or [""])[0])
        if code == 200:
            return self._send(handler, 303, b"", "text/plain", [("Location", "/"), ("Set-Cookie", self.sessions.cookie(value))])
        msg = i18n.t("srv.too_many_attempts_try_again_in") if code == 429 else i18n.t("srv.wrong_password_or_token")
        self._login_page(handler, code, msg)

    def _login_page(self, handler, code, message=""):
        # Page shown before sign-in: texts and `lang` of the desk's language, nothing else about the installation
        title, heading, field, button = (html.escape(s) for s in (
            i18n.t("srv.login_title"), i18n.t("srv.login_heading"), i18n.t("srv.login_field"), i18n.t("srv.login_button")))
        note = f'<p class="err">{html.escape(message)}</p>' if message else ""
        page = f"""<!doctype html><html lang="{html.escape(i18n.lang())}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><link rel="icon" href="/icon.svg">
<style>body{{font:16px system-ui,sans-serif;background:#1c1d20;color:#e8e6e1;display:grid;place-items:center;min-height:100vh;margin:0}}
form{{display:grid;gap:12px;width:min(320px,90vw)}}input,button{{font:inherit;padding:10px;border-radius:6px;border:1px solid #555;background:#2a2b2f;color:inherit}}
button{{cursor:pointer}}.err{{color:#f28b82;margin:0}}</style></head>
<body><form method="post" action="/login"><h1>{heading}</h1>{note}
<input type="password" name="token" autocomplete="current-password" placeholder="{field}" autofocus required>
<button type="submit">{button}</button></form></body></html>""".encode()
        self._send(handler, code, page, "text/html; charset=utf-8", csp=LOGIN_CSP)

    @staticmethod
    def _send(handler, code, body: bytes, ctype, extra=(), csp="default-src 'none'; frame-ancestors 'none'"):
        handler.send_response(code)
        handler.send_header("Content-Type", ctype)
        handler.send_header("Content-Length", str(len(body)))
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("Content-Security-Policy", csp)
        handler.send_header("X-Content-Type-Options", "nosniff")
        handler.send_header("Referrer-Policy", "no-referrer")
        for k, v in extra:
            handler.send_header(k, v)
        handler.end_headers()
        if body:
            handler.wfile.write(body)


if __name__ == "__main__":
    # python3 auth.py hash  -> reads a secret (no echo) and prints the line to store in $MAESTRO_INSTANCE/web-token
    if sys.argv[1:] == ["hash"]:
        import getpass
        s = getpass.getpass("Secret: ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
        if not s:
            sys.exit("empty secret")
        print(hash_secret(s))
        sys.exit(0)
    sys.exit("usage: python3 auth.py hash")
