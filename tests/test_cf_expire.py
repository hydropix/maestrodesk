"""Expired Cloudflare Access session: end to end in headless Chromium.
A fake Cloudflare (proxy in front of the test desk) imitates Access: expired cookie -> 302 to a login page
of another origin (without CORS), or 401 if the request carries X-Requested-With. Checks: bare fetch = TypeError (cause
of 2026-12-08), "Session expirée" banner + Reload, send refused without losing anything (text restored, nothing
received),
dictation / upload / layout in clear error, drafts (console, phone replay, To decide field) restored
after the reload, banner removed if the session comes back by itself.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_cf_expire"""
import http.client
import http.server
import json
import sys
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_layout as tl  # noqa: E402
import test_reunions as tr  # noqa: E402


class FakeAccess:
    """"Cloudflare" proxy + login page on another port (other origin). mode: ok | expired | expired302
    (302 even with X-Requested-With). The login page renews the session and redirects to redirect_url."""

    def __init__(self, backend_port):
        self.mode, self.seen = "ok", []
        fa = self

        class Login(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                if self.path.startswith("/cdn-cgi/access/login") and fa.mode != "ok" and q.get("renew"):
                    fa.mode = "ok"
                    self.send_response(302)
                    self.send_header("Location", fa.base + q.get("redirect_url", ["/"])[0])
                    self.end_headers()
                    return
                body = b"<html><body>Connexion Cloudflare Access</body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=UTF-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        class Proxy(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def handle_one(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else None
                fa.seen.append((fa.mode, self.command, self.path.split("?")[0]))
                if fa.mode != "ok":
                    if fa.mode == "expired" and self.headers.get("X-Requested-With") == "XMLHttpRequest":
                        page = b"<html><head><title>401 Unauthorized</title></head><body>cloudflare</body></html>"
                        self.send_response(401)
                    else:
                        page = b""
                        self.send_response(302)
                        top = self.headers.get("Sec-Fetch-Mode") == "navigate"
                        self.send_header("Location", f"{fa.login}/cdn-cgi/access/login/x?{'renew=1&' if top else ''}redirect_url="
                                         + urllib.parse.quote(self.path))
                    self.send_header("Content-Type", "text/html; charset=UTF-8")
                    self.send_header("Content-Length", str(len(page)))
                    self.end_headers()
                    self.wfile.write(page)
                    return
                h = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "origin", "connection", "content-length")}
                h["Host"] = f"127.0.0.1:{backend_port}"
                if self.headers.get("Origin"):
                    h["Origin"] = f"http://127.0.0.1:{backend_port}"
                c = http.client.HTTPConnection("127.0.0.1", backend_port, timeout=30)
                c.request(self.command, self.path, body=body, headers=h)
                r = c.getresponse()
                data = r.read()
                self.send_response(r.status)
                for k, v in r.getheaders():
                    if k.lower() not in ("connection", "transfer-encoding", "content-length", "date", "server"):
                        self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                c.close()

            do_GET = do_POST = handle_one

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", tl.free_port()), Proxy)
        self.lsrv = http.server.ThreadingHTTPServer(("127.0.0.1", tl.free_port()), Login)
        self.base = f"http://127.0.0.1:{self.srv.server_port}"
        self.login = f"http://localhost:{self.lsrv.server_port}"  # other origin
        for s in (self.srv, self.lsrv):
            threading.Thread(target=s.serve_forever, daemon=True).start()

    def posts(self, path):
        return [x for x in self.seen if x[1] == "POST" and x[2] == path]

    def close(self):
        for s in (self.srv, self.lsrv):
            s.shutdown()
            s.server_close()


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestCfExpire(unittest.TestCase):
    def setUp(self):
        self.w = tr.Web()
        Path(self.w.env["MAESTRO_OPEN_LOOPS"]).write_text(json.dumps({"items": [
            {"id": "sauvegarde", "project": "proj", "question": "Garder la sauvegarde ?", "status": "open", "asked_at": "2026-12-07T10:00:00"}]}))
        self.fa = FakeAccess(self.w.port)
        self.prof = tempfile.TemporaryDirectory(prefix="cf-cdp-")
        self.b = tl.Cdp(self.prof.name)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.fa.close()
        self.w.close()

    def load(self, w=1600, h=1000, mobile=False):
        self.b.screen(w, h, mobile)
        self.b.goto(self.fa.base + "/")
        self.b.wait("typeof poll === 'function' && document.getElementById('net-led').className.includes('led-t')", 20)

    def banner(self):
        return self.b.js("!document.getElementById('cf-exp').hidden")

    def expire_and_wait(self, mode="expired"):
        self.fa.mode = mode
        self.b.wait("!document.getElementById('cf-exp').hidden", 20)

    def test_cause_fetch_nu(self):
        """Without the countermeasure: an ordinary fetch on an expired session fails with TypeError (redirect off
            origin,
        without CORS), indistinguishable from a network cut; with X-Requested-With, 401."""
        self.load()
        self.fa.mode = "expired"
        r = self.b.js("rawFetch('/api/state').then((r) => 'réponse ' + r.status, (e) => e.name)")
        self.assertEqual(r, "TypeError")
        r = self.b.js("rawFetch('/api/state', {headers: {'X-Requested-With': 'XMLHttpRequest'}}).then((r) => r.status, (e) => e.name)")
        self.assertEqual(r, 401)

    def check_desktop(self, mode):
        self.load()
        self.assertFalse(self.banner())
        self.expire_and_wait(mode)
        self.b.wait("document.getElementById('net-led').title.includes('expirée')", 10)
        self.assertEqual(self.b.js("getComputedStyle(document.getElementById('cf-exp')).position"), "fixed")
        # Send: nothing leaves, the text stays in the field, clear message
        self.b.js("msgEl.value = 'Bonjour Producer'; document.getElementById('composer').requestSubmit()")
        self.b.wait("document.getElementById('toast').textContent.includes('session expirée')", 5)
        self.assertEqual(self.b.js("msgEl.value"), "Bonjour Producer")
        self.assertFalse([x for x in self.fa.posts("/api/send") if x[0] == "ok"])
        # Dictation, upload, layout: "expired" error, nothing swallowed silently
        for path in ("/api/m/voice/dictate", "/api/upload", "/api/layout", "/api/send/check"):
            r = self.b.js(f"fetch('{path}', {{method: 'POST', headers: {{'X-Maestro': '1'}}, body: 'x'}}).then(() => 'ok', (e) => !!e.expired && e.sent === false && e.message)")
            self.assertEqual(r, "session expirée — recharge la page", path)
        # Draft kept (localStorage) then Reload: detour through the login, back, text restored
        self.b.wait("JSON.parse(localStorage.getItem('maestro.cf-drafts') || '{}').main === 'Bonjour Producer'", 5)
        self.b.js("window.oldPage = 1; document.getElementById('cf-reload').click()")  # wait for the new page, not the old one
        self.b.wait("!window.oldPage && location.href.startsWith('http://127.0.0.1') && typeof poll === 'function' && document.getElementById('net-led').className.includes('led-t')", 20)
        self.assertEqual(self.fa.mode, "ok")
        self.assertFalse(self.banner())
        self.assertEqual(self.b.js("msgEl.value"), "Bonjour Producer")
        self.assertIsNone(self.b.js("localStorage.getItem('maestro.cf-drafts')"))
        self.assertIn("Session renouvelée", self.b.js("document.getElementById('toast').textContent"))

    def test_bureau_401(self):
        self.check_desktop("expired")

    def test_bureau_302_seul(self):
        """Safety net: Cloudflare redirects even with X-Requested-With -> redirect: 'manual' (opaqueredirect)."""
        self.check_desktop("expired302")

    def test_retour_sans_recharger(self):
        """Session renewed elsewhere (other tab): the banner disappears at the next poll, draft forgotten."""
        self.load()
        self.b.js("msgEl.value = 'brouillon'")
        self.expire_and_wait()
        self.b.js("msgEl.dispatchEvent(new Event('input', {bubbles: true}))")
        self.b.wait("!!localStorage.getItem('maestro.cf-drafts')", 5)
        self.fa.mode = "ok"
        self.b.wait("document.getElementById('cf-exp').hidden && document.getElementById('net-led').className.includes('led-t')", 20)
        self.assertIsNone(self.b.js("localStorage.getItem('maestro.cf-drafts')"))

    def test_champ_a_decider(self):
        """Answer typed in a To decide window: restored in its field (form reopened) after reload."""
        self.load()
        sel = "[data-obj='ad']"  # the "To decide" window, open at this decision
        self.b.wait("!!document.querySelector(\"[data-ad-sel='l:sauvegarde']\")", 20)
        self.b.js("openDecWin('l:sauvegarde')")
        self.b.wait(f"!!document.querySelector(\"{sel} [data-other]\")", 20)
        self.b.js(f"document.querySelector(\"{sel} [data-other]\").click()")
        self.b.js(f"document.querySelector(\"{sel} .q-reply input\").value = 'Oui, trois ans'")
        self.expire_and_wait()
        self.b.js(f"document.querySelector(\"{sel} .q-reply\").requestSubmit()")
        self.b.wait("document.getElementById('toast').textContent.includes('session expirée')", 5)
        self.assertEqual(self.b.js(f"document.querySelector(\"{sel} .q-reply input\").value"), "Oui, trois ans")
        self.b.js("window.oldPage = 1; document.getElementById('cf-reload').click()")  # wait for the new page, not the old one
        self.b.wait(f"!window.oldPage && location.href.startsWith('http://127.0.0.1') && !!document.querySelector(\"{sel} .q-reply input\")"
                    f" && document.querySelector(\"{sel} .q-reply input\").value === 'Oui, trois ans'", 20)
        self.assertFalse(self.b.js(f"document.querySelector(\"{sel} .q-reply\").hidden"))

    def test_telephone_relecture(self):
        """Phone: the dictation replay (text restored after a failure) comes back after the reload."""
        self.load(390, 800, mobile=True)
        self.assertTrue(self.b.js("isPhone()"))
        self.expire_and_wait()
        self.b.js("dpOpen(); dpFill('rappelle-moi la sauvegarde', '[voice] ', [])")
        self.b.js("window.oldPage = 1; document.getElementById('cf-reload').click()")  # wait for the new page, not the old one
        self.b.wait("!window.oldPage && location.href.startsWith('http://127.0.0.1') && typeof dp === 'object' && !document.getElementById('dict-pop').hidden", 20)
        self.assertEqual(self.b.js("dp.text"), "rappelle-moi la sauvegarde")
        self.assertEqual(self.b.js("dp.prefix"), "[voice] ")
        r = self.b.js("(() => { const a = document.getElementById('cf-reload').getBoundingClientRect(); return a.top >= 0 && a.right <= innerWidth; })()")
        self.assertTrue(r)


if __name__ == "__main__":
    unittest.main()
