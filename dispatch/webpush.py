"""Web Push (RFC 8030/8291/8292) to the devices subscribed to the desk, with no third-party service to install.

The message is end-to-end encrypted (aes128gcm, device keys): the browser's push service (Apple, Google,
Mozilla) carries it without being able to read it. VAPID keys and subscriptions live in ~/.dispatch/push/
(created on first need). Uses the `cryptography` library (already in the dispatch venv, a dependency of mcp).
"""
import base64
import hashlib
import hmac
import json
import os
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.dirname(_os.path.abspath(__file__))  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

DIR = Path(os.environ.get("DISPATCH_HOME", Path.home() / ".dispatch")) / "push"
VAPID = DIR / "vapid.pem"
SUBS = DIR / "subscriptions.json"
try:
    import settings  # dispatch/settings.py, same folder (on sys.path for the desk and the dispatch scripts)
except ImportError:  # loaded alone
    settings = None


def subject() -> str:
    """VAPID contact (setting `push_subject`, required by Apple). Empty = Web Push is off."""
    return settings.get("push_subject") if settings else os.environ.get("MAESTRO_PUSH_SUBJECT", "")


PUSH_OFF = "Web Push off: setting push_subject is empty (instance config.json or MAESTRO_PUSH_SUBJECT)"
# Browser push services: no other host is contacted (no request to an address chosen by the page)
PUSH_HOSTS = ("fcm.googleapis.com", "android.googleapis.com", "push.apple.com", "push.services.mozilla.com",
              "notify.windows.com")
MAX_SUBS = 20


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _point(key) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


# ---------- VAPID keys ----------

def private_key(create: bool = True):
    try:
        return serialization.load_pem_private_key(VAPID.read_bytes(), None)
    except FileNotFoundError:
        if not create:
            raise
    key = ec.generate_private_key(ec.SECP256R1())
    DIR.mkdir(parents=True, exist_ok=True)
    fd = os.open(VAPID, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    return key


def public_key() -> str:
    """VAPID public key (the browser's applicationServerKey), base64url."""
    return b64u(_point(private_key()))


def vapid_header(endpoint: str, key=None) -> str:
    key = key or private_key()
    u = urllib.parse.urlsplit(endpoint)
    sub = subject()
    if not sub:
        raise ValueError(PUSH_OFF)
    claims = {"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": sub}
    signing = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}).encode()) + "." + b64u(json.dumps(claims).encode())
    r, s = decode_dss_signature(key.sign(signing.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={signing}.{b64u(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={b64u(_point(key))}"


# ---------- RFC 8291 encryption (aes128gcm, single record) ----------

def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:length]


def encrypt(payload: bytes, p256dh: str, auth: str, as_key=None, salt: bytes | None = None) -> bytes:
    ua_pub = unb64u(p256dh)
    as_key = as_key or ec.generate_private_key(ec.SECP256R1())
    salt = salt or os.urandom(16)
    as_pub = _point(as_key)
    shared = as_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub))
    ikm = _hkdf(unb64u(auth), shared, b"WebPush: info\x00" + ua_pub + as_pub, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + struct.pack("!IB", 4096, len(as_pub)) + as_pub + body


# ---------- subscriptions ----------

def valid(sub: dict) -> dict:
    """Checked PushSubscription.toJSON() subscription, reduced to the useful fields; ValueError otherwise."""
    try:
        endpoint, keys = str(sub["endpoint"]), sub["keys"]
        p256dh, auth = str(keys["p256dh"]), str(keys["auth"])
        ok = (len(endpoint) <= 1000 and len(unb64u(p256dh)) == 65 and unb64u(p256dh)[0] == 4
              and len(unb64u(auth)) == 16)
    except (KeyError, TypeError, ValueError):
        ok = False
    u = urllib.parse.urlsplit(endpoint) if ok else None
    if not ok or u.scheme != "https" or not any(u.hostname == h or (u.hostname or "").endswith("." + h)
                                                 for h in PUSH_HOSTS):
        raise ValueError(i18n.t("push.abonnement_invalide_ou_service_de_push"))
    return {"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}}


def load() -> list[dict]:
    try:
        subs = json.loads(SUBS.read_text(encoding="utf-8"))
        return subs if isinstance(subs, list) else []
    except (OSError, ValueError):
        return []


def _save(subs: list[dict]) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = SUBS.with_suffix(".tmp")
    tmp.write_text(json.dumps(subs, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(SUBS)


def add(sub: dict, label: str = "") -> dict:
    sub = valid(sub)
    subs = [s for s in load() if s.get("endpoint") != sub["endpoint"]]
    subs.append({**sub, "label": label[:80], "added": time.strftime("%Y-%m-%d %H:%M")})
    _save(subs[-MAX_SUBS:])
    return sub


def remove(endpoint: str) -> None:
    subs = load()
    keep = [s for s in subs if s.get("endpoint") != endpoint]
    if len(keep) != len(subs):
        _save(keep)


# ---------- sending ----------

def send(sub: dict, message: dict, ttl: int = 12 * 3600, urgency: str = "normal", topic: str | None = None) -> int:
    """Send `message` (JSON: title, body, tag, url; lang added: language of the texts, read by sw.js) to one
    subscription. Returns the HTTP code (0 = network)."""
    sub = valid(sub)
    message = {**message, "lang": message.get("lang") or i18n.lang()}
    body = encrypt(json.dumps(message, ensure_ascii=False).encode(), sub["keys"]["p256dh"], sub["keys"]["auth"])
    headers = {"Authorization": vapid_header(sub["endpoint"]), "Content-Encoding": "aes128gcm",
               "Content-Type": "application/octet-stream", "TTL": str(ttl), "Urgency": urgency}
    if topic:
        headers["Topic"] = b64u(hashlib.sha256(topic.encode()).digest())[:32]  # replaces an undelivered message
    req = urllib.request.Request(sub["endpoint"], data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (urllib.error.URLError, OSError):
        return 0


def send_all(message: dict, **kw) -> tuple[int, list[str]]:
    """Send to every subscribed device. Expired subscription (404/410) -> removed.
    Returns (number of devices reached, readable errors)."""
    ok, errors = 0, []
    if not subject():
        return 0, [PUSH_OFF]
    for s in load():
        code = send(s, message, **kw)
        if 200 <= code < 300:
            ok += 1
        elif code in (404, 410):
            remove(s["endpoint"])
            errors.append(i18n.t("push.abonnement_expire_retire", s.get('label') or i18n.t("push.appareil")))
        else:
            errors.append(i18n.t("push.echec_http", s.get('label') or i18n.t("push.appareil"), code or i18n.t("push.reseau")))
    return ok, errors
