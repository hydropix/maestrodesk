"""Desk authentication (web/auth.py) and its wiring in web/app.py.

Pure part (auth.py loaded alone, no fcntl, also runs on Windows): modes, secrets and hashes, attempt
limiter, session cookie, Cloudflare Access JWT (test RSA key), tailscale whois (fake runner), startup check.
Server part (dispatch venv, Linux): app.py refuses a non-local bind without authentication; token mode
(401, login page, cookie, Bearer); tailscale mode with a fake `tailscale`; embedded fonts and CSP.
"""
import base64
import http.client
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("auth_under_test", ROOT / "web" / "auth.py")
auth = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(auth)
VENV_PY = Path.home() / "dispatch" / ".venv" / "bin" / "python"

try:
    from cryptography.hazmat.primitives import hashes, serialization  # noqa: F401
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    HAVE_CRYPTO = True
except ImportError:
    HAVE_CRYPTO = False


def b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


class Pure(unittest.TestCase):
    def test_modes(self):
        self.assertEqual(auth.parse_modes(""), ["none"])
        self.assertEqual(auth.parse_modes("Token, tailscale,token"), ["token", "tailscale"])
        with self.assertRaises(auth.AuthConfigError):
            auth.parse_modes("password")
        with self.assertRaises(auth.AuthConfigError):
            auth.parse_modes("none,token")

    def test_loopback(self):
        for b in ("127.0.0.1", "127.1.2.3", "::1", "[::1]", "localhost"):
            self.assertTrue(auth.is_loopback(b), b)
        for b in ("0.0.0.0", "::", "100.64.0.5", "192.168.1.2", "example.org"):
            self.assertFalse(auth.is_loopback(b), b)

    def test_secret_plain_and_hash(self):
        self.assertTrue(auth.verify_secret("s3cret", "s3cret"))
        self.assertFalse(auth.verify_secret("s3cre", "s3cret"))
        self.assertFalse(auth.verify_secret("", ""))
        h = auth.hash_secret("s3cret", iterations=1000)
        self.assertTrue(h.startswith("pbkdf2_sha256$1000$"))
        self.assertTrue(auth.verify_secret("s3cret", h))
        self.assertFalse(auth.verify_secret("other", h))
        self.assertFalse(auth.verify_secret("x", "pbkdf2_sha256$broken"))

    def test_limiter(self):
        now = [1000.0]
        lim = auth.Limiter(per_client=3, total=5, window=60, clock=lambda: now[0])
        for _ in range(3):
            self.assertFalse(lim.blocked("a"))
            lim.fail("a")
        self.assertTrue(lim.blocked("a"))
        self.assertFalse(lim.blocked("b"))
        lim.fail("b"), lim.fail("c")
        self.assertTrue(lim.blocked("d"), "global cap reached")
        now[0] += 61
        self.assertFalse(lim.blocked("a"), "window slid")

    def test_session_cookie(self):
        now = [1_000_000.0]
        s = auth.Sessions(b"k" * 32, b"fp", days=1, clock=lambda: now[0])
        v = s.issue()
        self.assertTrue(s.valid(v))
        self.assertFalse(s.valid(v[:-2] + "xx"))
        self.assertFalse(s.valid("v1.99999999999.n.sig"))
        self.assertFalse(auth.Sessions(b"k" * 32, b"other-secret").valid(v), "new secret = new sessions")
        c = s.cookie(v)
        for attr in ("HttpOnly", "Secure", "SameSite=Strict", "Path=/"):
            self.assertIn(attr, c)
        now[0] += 86401
        self.assertFalse(s.valid(v), "expired")

    def test_server_key_kept(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sub" / "session.key"
            k1 = auth.load_server_key([p])
            self.assertEqual(len(k1), 32)
            self.assertEqual(auth.load_server_key([p]), k1)
            if os.name == "posix":
                self.assertEqual(p.stat().st_mode & 0o777, 0o600)

    def test_cookie_value(self):
        self.assertEqual(auth.cookie_value("a=1; maestro_session=xyz; b=2", "maestro_session"), "xyz")
        self.assertIsNone(auth.cookie_value(None, "maestro_session"))

    def test_startup(self):
        with self.assertRaisesRegex(auth.AuthConfigError, "refusing"):
            auth.Auth("none", ["127.0.0.1", "0.0.0.0"]).check_startup()
        auth.Auth("none", ["127.0.0.1", "::1"]).check_startup()
        auth.Auth("none", ["0.0.0.0"], allow_open=True).check_startup()
        with self.assertRaisesRegex(auth.AuthConfigError, "MAESTRO_WEB_TOKEN"):
            auth.Auth("token", ["0.0.0.0"])
        with self.assertRaisesRegex(auth.AuthConfigError, "cf_access"):
            auth.Auth("cloudflare-access", ["0.0.0.0"], cf_team="team")
        with tempfile.TemporaryDirectory() as d:
            a = auth.Auth("token", ["0.0.0.0"], token="t", key_paths=[Path(d) / "k"])
            a.check_startup()
            ts = auth.Tailscale(binary=str(Path(d) / "absent-tailscale"))
            with self.assertRaisesRegex(auth.AuthConfigError, "not found"):
                auth.Auth("tailscale", ["0.0.0.0"], tailscale=ts).check_startup()

    def test_token_identify_and_login(self):
        with tempfile.TemporaryDirectory() as d:
            a = auth.Auth("token", ["0.0.0.0"], token=auth.hash_secret("pw", 1000), key_paths=[Path(d) / "k"])
            self.assertIsNone(a.identify("1.2.3.4", {}))
            self.assertEqual(a.identify("1.2.3.4", {"Authorization": "Bearer pw"}), "token")
            self.assertIsNone(a.identify("1.2.3.4", {"Authorization": "Bearer nope"}))
            code, _ = a.login("9.9.9.9", "bad")
            self.assertEqual(code, 401)
            code, value = a.login("9.9.9.9", "pw")
            self.assertEqual(code, 200)
            self.assertEqual(a.identify("5.5.5.5", {"Cookie": f"x=1; maestro_session={value}"}), "token")
            for _ in range(auth.FAIL_PER_CLIENT):
                a.login("6.6.6.6", "bad")
            self.assertEqual(a.login("6.6.6.6", "pw")[0], 429, "limited even with the right secret")

    def test_none_mode(self):
        self.assertEqual(auth.Auth("none", ["127.0.0.1"]).identify("127.0.0.1", {}), "none")

    def test_tailscale(self):
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            ip = argv[-1]
            if ip == "100.64.0.2":
                out = {"UserProfile": {"LoginName": "alice@example.com"}, "Node": {"Name": "pc"}}
                return subprocess.CompletedProcess(argv, 0, json.dumps(out), "")
            if ip == "100.64.0.3":
                return subprocess.CompletedProcess(argv, 0, json.dumps({"UserProfile": {"LoginName": "eve@example.com"}}), "")
            return subprocess.CompletedProcess(argv, 1, "", "no match")

        ts = auth.Tailscale(["Alice@example.com"], binary="ts", run=run)
        self.assertEqual(ts.allows("100.64.0.2"), "alice@example.com")
        self.assertIsNone(ts.allows("100.64.0.3"), "not in the allow-list")
        self.assertIsNone(ts.allows("172.17.0.1"), "unknown peer")
        n = len(calls)
        ts.allows("100.64.0.2")
        self.assertEqual(len(calls), n, "cached")
        self.assertEqual(auth.Tailscale([], binary="ts", run=run).allows("100.64.0.3"), "eve@example.com")
        a = auth.Auth("tailscale", ["0.0.0.0"], tailscale=ts)
        self.assertEqual(a.identify("100.64.0.2", {}), "tailscale:alice@example.com")


@unittest.skipUnless(HAVE_CRYPTO, "cryptography absent")
class CloudflareJWT(unittest.TestCase):
    TEAM, AUD = "myteam", "aud-tag-123"

    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pub = cls.key.public_key().public_numbers()
        cls.jwks = {"keys": [{"kty": "RSA", "kid": "k1", "alg": "RS256",
                              "n": b64url(pub.n.to_bytes((pub.n.bit_length() + 7) // 8, "big")),
                              "e": b64url(pub.e.to_bytes(3, "big"))}]}

    def make(self, key=None, kid="k1", alg="RS256", **claims):
        now = time.time()
        body = {"aud": [self.AUD], "iss": f"https://{self.TEAM}.cloudflareaccess.com", "email": "alice@example.com",
                "exp": now + 600, "iat": now, "nbf": now - 5, **claims}
        h = b64url(json.dumps({"alg": alg, "kid": kid}).encode())
        p = b64url(json.dumps(body).encode())
        sig = (key or self.key).sign(f"{h}.{p}".encode(), padding.PKCS1v15(), hashes.SHA256())
        return f"{h}.{p}.{b64url(sig)}"

    def cf(self):
        self.fetches = 0

        def fetch():
            self.fetches += 1
            return self.jwks
        return auth.CloudflareAccess(self.TEAM, self.AUD, fetch=fetch)

    def test_valid(self):
        c = self.cf()
        self.assertEqual(c.verify(self.make())["email"], "alice@example.com")
        self.assertEqual(c.verify(self.make(aud=self.AUD))["email"], "alice@example.com", "aud as a string")
        self.assertEqual(self.fetches, 1, "keys cached")

    def test_invalid(self):
        c = self.cf()
        bad = {
            "wrong key": self.make(key=self.other),
            "expired": self.make(exp=time.time() - 3600),
            "not yet": self.make(nbf=time.time() + 3600),
            "audience": self.make(aud=["someone-else"]),
            "issuer": self.make(iss="https://evil.cloudflareaccess.com"),
            "unknown kid": self.make(kid="k9"),
            "alg none": self.make(alg="none"),
            "garbage": "a.b.c",
            "empty": "",
        }
        for name, tok in bad.items():
            self.assertIsNone(c.verify(tok), name)
        t = self.make()
        h, p, s = t.split(".")
        claims = json.loads(base64.urlsafe_b64decode(p + "=="))
        claims["email"] = "eve@example.com"
        self.assertIsNone(c.verify(f"{h}.{b64url(json.dumps(claims).encode())}.{s}"), "tampered payload")

    def test_fetch_failure_throttled(self):
        now = [1_000_000.0]
        calls = []

        def down():
            calls.append(1)
            raise OSError("certs endpoint unreachable")
        c = auth.CloudflareAccess(self.TEAM, self.AUD, fetch=down, clock=lambda: now[0])
        self.assertIsNone(c.verify(self.make()))
        self.assertIsNone(c.verify(self.make()))
        self.assertEqual(len(calls), 1, "no refetch within CERTS_RETRY")
        now[0] += auth.CERTS_RETRY + 1
        c.verify(self.make())
        self.assertEqual(len(calls), 2)

    def test_identify(self):
        a = auth.Auth("cloudflare-access", ["0.0.0.0"], cloudflare=self.cf())
        self.assertEqual(a.identify("172.17.0.1", {"Cf-Access-Jwt-Assertion": self.make()}), "cloudflare:alice@example.com")
        self.assertEqual(a.identify("172.17.0.1", {"Cookie": f"CF_Authorization={self.make()}"}), "cloudflare:alice@example.com")
        self.assertIsNone(a.identify("172.17.0.1", {"Cf-Access-Jwt-Assertion": "x"}))
        self.assertIsNone(a.identify("172.17.0.1", {}), "header absent")


# ---------- server part ----------

def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@unittest.skipUnless(VENV_PY.exists() and os.name == "posix", "dispatch venv absent")
class Server(unittest.TestCase):
    def start(self, bind="127.0.0.1", wait=True, **env_extra):
        self.tmp = tempfile.TemporaryDirectory(prefix="auth-web-")
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        (t / "transcripts").mkdir()
        self.port = _free_port()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("MAESTRO_WEB_", "MAESTRO_CF_ACCESS", "MAESTRO_TAILSCALE"))}
        env.update(DISPATCH_CODE=str(ROOT / "dispatch"), DISPATCH_HOME=str(t / "dispatch"),
                   MAESTRO_INSTANCE=str(t / "instance"), MAESTRO_TRANSCRIPTS=str(t / "transcripts"),
                   MAESTRO_WEB_BIND=bind, MAESTRO_WEB_PORT=str(self.port), MAESTRO_WEB_HOSTS=f"127.0.0.1:{self.port}",
                   MAESTRO_LAYOUT_FILE=str(t / "web" / "layout.json"), MAESTRO_RESET_STATE=str(t / "web" / "reset.json"),
                   TMUX_TMPDIR=str(t), MAESTRO_TICKETS="off", **env_extra)
        self.proc = subprocess.Popen([str(VENV_PY), "-c", "import app; app.main()"], env=env, cwd=str(ROOT / "web"),
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.stop)
        if not wait:
            return
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.5).close()
                return
            except OSError:
                if self.proc.poll() is not None:
                    self.fail(f"app.py stopped: {self.proc.stderr.read()}")
                time.sleep(0.1)
        self.fail("app.py does not answer")

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        for s in (self.proc.stdout, self.proc.stderr):
            s.close()

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = {"Host": f"127.0.0.1:{self.port}", **(headers or {})}
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, dict(r.getheaders()), data

    def test_refuses_open_bind(self):
        self.start(bind="0.0.0.0", wait=False)
        self.proc.wait(30)
        self.assertNotEqual(self.proc.returncode, 0)
        self.assertIn("refusing to listen on 0.0.0.0", self.proc.stderr.read())

    def test_bad_setting_refused(self):
        self.start(wait=False, MAESTRO_WEB_AUTH="token")  # no secret anywhere
        self.proc.wait(30)
        self.assertNotEqual(self.proc.returncode, 0)
        self.assertIn("MAESTRO_WEB_TOKEN", self.proc.stderr.read())

    def test_open_on_loopback_fonts_csp(self):
        self.start()
        code, h, body = self.req("GET", "/")
        self.assertEqual(code, 200)
        csp = h["Content-Security-Policy"]
        self.assertNotIn("googleapis", csp)
        self.assertNotIn("gstatic", csp)
        self.assertIn("font-src 'self'", csp)
        self.assertNotIn(b"fonts.googleapis", body)
        self.assertIn(b"/fonts.css", body)
        code, h, css = self.req("GET", "/fonts.css")
        self.assertEqual(code, 200)
        for font in ("/inter.woff2", "/jetbrains-mono.woff2", "/space-grotesk.woff2"):
            self.assertIn(font.encode(), css)
            code, h, data = self.req("GET", font)
            self.assertEqual((code, h["Content-Type"], data[:4]), (200, "font/woff2", b"wOF2"), font)
        self.assertEqual(self.req("GET", "/api/presence")[0], 200)

    def test_token_mode(self):
        self.start(MAESTRO_WEB_AUTH="token", MAESTRO_WEB_TOKEN="correct horse")
        code, _, body = self.req("GET", "/api/state")
        self.assertEqual((code, json.loads(body)), (401, {"error": "authentication required"}))
        code, h, _ = self.req("GET", "/")
        self.assertEqual((code, h.get("Location")), (303, "/login"))
        self.assertEqual(self.req("GET", "/manifest.webmanifest")[0], 200, "public asset")
        code, h, page = self.req("GET", "/login")
        self.assertEqual(code, 200)
        self.assertIn(b'name="token"', page)
        self.assertIn("form-action 'self'", h["Content-Security-Policy"])
        form = {"Content-Type": "application/x-www-form-urlencoded"}
        code, h, _ = self.req("POST", "/login", urllib.parse.urlencode({"token": "wrong"}), form)
        self.assertEqual(code, 401)
        self.assertNotIn("Set-Cookie", h)
        code, h, _ = self.req("POST", "/login", urllib.parse.urlencode({"token": "x"}),
                              {**form, "Origin": "https://evil.example"})
        self.assertEqual(code, 403, "cross-site login refused")
        code, h, _ = self.req("POST", "/login", urllib.parse.urlencode({"token": "correct horse"}),
                              {**form, "Origin": f"http://127.0.0.1:{self.port}"})
        self.assertEqual((code, h.get("Location")), (303, "/"))
        cookie = h["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        jar = cookie.split(";", 1)[0]
        self.assertEqual(self.req("GET", "/api/state", headers={"Cookie": jar})[0], 200)
        self.assertEqual(self.req("GET", "/", headers={"Cookie": jar})[0], 200)
        self.assertEqual(self.req("GET", "/api/presence", headers={"Authorization": "Bearer correct horse"})[0], 200)
        self.assertEqual(self.req("POST", "/api/send", b"{}", {"X-Maestro": "1"})[0], 401, "POST guarded too")
        code, h, _ = self.req("GET", "/logout")
        self.assertIn("Max-Age=0", h["Set-Cookie"])

    def test_login_page_language(self):
        """The sign-in page, its errors and its `lang` attribute follow the language of the desk."""
        form = {"Content-Type": "application/x-www-form-urlencoded"}
        wrong = urllib.parse.urlencode({"token": "wrong"})
        for lang, title, heading, field, button, origin, invalid, bad, many in (
                ("fr", "Connexion", "Bureau", "Mot de passe ou jeton", "Se connecter", "Demande refusée (origine).",
                 "Demande invalide.", "Mot de passe ou jeton incorrect.", "Trop de tentatives, réessaie dans quelques minutes."),
                ("en", "Sign in", "Desk", "Password or token", "Sign in", "Request refused (origin).",
                 "Invalid request.", "Wrong password or token.", "Too many attempts, try again in a few minutes.")):
            with self.subTest(lang):
                self.start(MAESTRO_WEB_AUTH="token", MAESTRO_WEB_TOKEN="correct horse", MAESTRO_LANG=lang)
                page = self.req("GET", "/login")[2].decode()
                for part in (f'<html lang="{lang}">', f"<title>{title}</title>", f"<h1>{heading}</h1>",
                             f'placeholder="{field}"', f'<button type="submit">{button}</button>'):
                    self.assertIn(part, page)
                self.assertNotIn('class="err"', page)
                code, _, page = self.req("POST", "/login", wrong, {**form, "Origin": "https://evil.example"})
                self.assertEqual((code, f'<p class="err">{origin}</p>' in page.decode()), (403, True))
                code, _, page = self.req("POST", "/login", "token=" + "x" * 5000, form)
                self.assertEqual((code, f'<p class="err">{invalid}</p>' in page.decode()), (400, True))
                for _ in range(auth.FAIL_PER_CLIENT):
                    code, _, page = self.req("POST", "/login", wrong, form)
                    self.assertEqual((code, f'<p class="err">{bad}</p>' in page.decode()), (401, True))
                code, _, page = self.req("POST", "/login", wrong, form)
                self.assertEqual((code, f'<p class="err">{many}</p>' in page.decode()), (429, True))
                self.stop()

    def test_manifest_language(self):
        """Readable before sign-in, in the language of the desk; what identifies an installed app never changes."""
        for lang in ("fr", "en"):
            with self.subTest(lang):
                self.start(MAESTRO_WEB_AUTH="token", MAESTRO_WEB_TOKEN="correct horse", MAESTRO_LANG=lang)
                code, h, body = self.req("GET", "/manifest.webmanifest")
                self.assertEqual((code, h["Content-Type"], h["Cache-Control"]), (200, "application/manifest+json", "no-store"))
                self.assertNotIn(b"{{", body)
                man = json.loads(body)
                self.assertEqual((man["lang"], man["name"], man["short_name"]), (lang, "Maestro", "Maestro"))
                self.assertNotIn("id", man)  # = start_url for the browser: adding another one would install a second app
                self.assertEqual((man["start_url"], man["scope"], man["display"]), ("/", "/", "standalone"))
                self.assertEqual([(i["src"], i["sizes"]) for i in man["icons"]],
                                 [("/icon-192.png", "192x192"), ("/icon-512.png", "512x512"), ("/icon.svg", "any")])
                self.stop()

    def test_tailscale_mode(self):
        fake = Path(tempfile.mkdtemp(prefix="auth-ts-"))
        self.addCleanup(shutil.rmtree, fake, True)
        ts = fake / "tailscale"
        ts.write_text("#!/bin/sh\n"
                      "case \"$3\" in 127.0.0.1) echo '{\"UserProfile\":{\"LoginName\":\"alice@example.com\"}}';;"
                      " *) exit 1;; esac\n")
        ts.chmod(0o755)
        self.start(MAESTRO_WEB_AUTH="tailscale", MAESTRO_TAILSCALE=str(ts),
                   MAESTRO_TAILSCALE_USERS='["alice@example.com"]')
        self.assertEqual(self.req("GET", "/api/presence")[0], 200)
        self.stop()
        self.start(MAESTRO_WEB_AUTH="tailscale", MAESTRO_TAILSCALE=str(ts),
                   MAESTRO_TAILSCALE_USERS='["bob@example.com"]')
        self.assertEqual(self.req("GET", "/api/presence")[0], 401)


if __name__ == "__main__":
    unittest.main()
