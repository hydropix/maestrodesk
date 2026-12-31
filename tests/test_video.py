"""Videos in the desk: byte ranges (Range -> 206) of /api/file; thumbnail in the thread and
the task detail (middle frame: server ffmpeg, otherwise pulled by the browser and sent to the cache), play icon,
click -> viewer with the player, "On the map" -> window, reason shown if the file is missing, focus never taken.
The test video (MP4 H.264) is recorded by Chromium itself (MediaRecorder on a canvas), without ffmpeg.
Screenshots: MAESTRO_SHOTS=<folder>. Run: ~/dispatch/.venv/bin/python -m unittest tests.test_video"""
import base64
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "web"))
import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402
import test_boites as tb  # noqa: E402
import test_suggestion as ts  # noqa: E402
import files as F  # noqa: E402

SHOTS = os.environ.get("MAESTRO_SHOTS")
GEN = """(async (mt) => { const c = document.createElement('canvas'); c.width = 320; c.height = 180; const g = c.getContext('2d');
  const st = c.captureStream(30), rec = new MediaRecorder(st, { mimeType: mt, videoBitsPerSecond: 400000 }), parts = [];
  rec.ondataavailable = (e) => parts.push(e.data); let i = 0;
  const draw = () => { g.fillStyle = `hsl(${i * 4} 60% 40%)`; g.fillRect(0, 0, 320, 180); g.fillStyle = '#fff'; g.font = 'bold 40px sans-serif';
    g.fillText('Alpha ' + (i / 30).toFixed(1) + ' s', 24, 105); i++; };
  draw(); const t = setInterval(draw, 33); rec.start(); await new Promise((r) => setTimeout(r, 3000)); rec.stop(); clearInterval(t);
  await new Promise((r) => { rec.onstop = r; });
  const buf = new Uint8Array(await new Blob(parts).arrayBuffer()); let s = ''; for (const x of buf) s += String.fromCharCode(x); return btoa(s); })"""


class TestByteRange(unittest.TestCase):
    def test_plages(self):
        r = F.byte_range
        self.assertIsNone(r(None, 100))
        self.assertIsNone(r("", 100))
        self.assertEqual(r("bytes=0-", 100), (0, 99))
        self.assertEqual(r("bytes=10-19", 100), (10, 19))
        self.assertEqual(r("bytes=90-500", 100), (90, 99))  # end beyond: brought back to the last byte
        self.assertEqual(r("bytes=-5", 100), (95, 99))
        self.assertEqual(r("bytes=-500", 100), (0, 99))
        self.assertEqual(r("bytes=100-", 100), "bad")
        self.assertEqual(r("bytes=20-10", 100), "bad")
        self.assertEqual(r("bytes=-0", 100), "bad")
        self.assertIsNone(r("bytes=0-1,5-6", 100))  # plusieurs plages : fichier entier
        self.assertIsNone(r("items=0-1", 100))
        self.assertIsNone(r("bytes=-", 100))
        # range reduced to RANGE_MAX: a paused player does not block a connection on a half-read send
        big = 10 * F.RANGE_MAX
        self.assertEqual(r("bytes=0-", big), (0, F.RANGE_MAX - 1))
        self.assertEqual(r(f"bytes={big - 10}-", big), (big - 10, big - 1))
        self.assertEqual(r(f"bytes=-{big}", big), (big - F.RANGE_MAX, big - 1))


def get(url, rng=None, **hdr):
    req = urllib.request.Request(url, headers={**({"Range": rng} if rng else {}), **{k.replace("_", "-"): v for k, v in hdr.items()}})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


class TestRoutes(unittest.TestCase):
    def setUp(self):
        self.f = tb.Fixture()
        self.data = bytes(range(256)) * 40  # 10 240 octets
        (self.f.out / "clip.mp4").write_bytes(self.data)
        self.tid = self.f.task("Vidéo du alpha", f"Fait.\n\nFICHIER: {self.f.out / 'clip.mp4'}")
        self.f.s.start()

    def tearDown(self):
        self.f.s.close()

    def test_range(self):
        url = f"{self.f.s.base}/api/file?task={self.tid}&n=0"
        st, h, body = get(url)
        self.assertEqual((st, h["Accept-Ranges"], h["Content-Type"], body), (200, "bytes", "video/mp4", self.data))
        self.assertTrue(h["Content-Disposition"].startswith("inline"))
        st, h, body = get(url, "bytes=100-199")
        self.assertEqual((st, h["Content-Range"], h["Content-Length"], body), (206, "bytes 100-199/10240", "100", self.data[100:200]))
        st, h, body = get(url, "bytes=10000-")
        self.assertEqual((st, h["Content-Range"], body), (206, "bytes 10000-10239/10240", self.data[10000:]))
        st, h, body = get(url, "bytes=-16")
        self.assertEqual((st, body), (206, self.data[-16:]))
        st, h, _ = get(url, "bytes=20000-")
        self.assertEqual((st, h["Content-Range"]), (416, "bytes */10240"))
        # the other files
        self.assertEqual(F.INLINE["mov"], "video/quicktime")

    def test_revalidation(self):
        """File replaced under the same name (re-encoded video): never served again from the browser cache."""
        url = f"{self.f.s.base}/api/file?task={self.tid}&n=0"
        st, h, _ = get(url, "bytes=0-")
        tag = h["ETag"]
        self.assertEqual((st, h["Cache-Control"]), (206, "private, no-cache"))
        self.assertTrue(h["Last-Modified"].endswith("GMT"))
        self.assertEqual(get(url, If_None_Match=tag)[0], 304)
        self.assertEqual(get(url, "bytes=0-9", If_Range=tag)[:1], (206,))
        new = bytes(range(255, -1, -1)) * 41
        (self.f.out / "clip.mp4").write_bytes(new)
        st, h, body = get(url, If_None_Match=tag)
        self.assertEqual((st, body), (200, new))
        self.assertNotEqual(h["ETag"], tag)
        st, h, body = get(url, "bytes=0-9", If_Range=tag)  # morceau en cache périmé : fichier entier
        self.assertEqual((st, body), (200, new))


JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 200 + b"\xff\xd9"
FAKE_FFMPEG = """#!/bin/sh
echo "$@" >> "$(dirname "$0")/calls"
case "$*" in
  *-frames:v*) for a; do last=$a; done; printf '\\377\\330\\377\\340vignette\\377\\331' > "$last" ;;
  *) echo "  Duration: 00:00:04.00, start: 0.000000, bitrate: 1 kb/s" >&2; exit 1 ;;
esac
"""


def post(url, data, maestro=True):
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "image/jpeg", **({"X-Maestro": "1"} if maestro else {})})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


class TestVignette(unittest.TestCase):
    """Thumbnail: ffmpeg (fake, script) at the middle of the duration; without ffmpeg 404 then browser send (POST)."""
    def setUp(self):
        self.f = tb.Fixture()
        (self.f.out / "clip.mp4").write_bytes(b"\0" * 1000)
        self.tid = self.f.task("Vidéo du alpha", f"Fait.\n\nFICHIER: {self.f.out / 'clip.mp4'}\nFICHIER: {self.f.out / 'carte.png'}")
        self.bin = Path(self.f.s.tmp.name) / "bin"
        self.bin.mkdir()

    def tearDown(self):
        self.f.s.close()

    def url(self, n=0):
        return f"{self.f.s.base}/api/file?task={self.tid}&n={n}&thumb=1"

    def test_ffmpeg(self):
        ff = self.bin / "ffmpeg"
        ff.write_text(FAKE_FFMPEG)
        ff.chmod(0o755)
        self.f.s.env["MAESTRO_FFMPEG"] = str(ff)
        self.f.s.start()
        st, h, body = get(self.url())
        self.assertEqual((st, h["Content-Type"], body), (200, "image/jpeg", b"\xff\xd8\xff\xe0vignette\xff\xd9"))
        calls = (self.bin / "calls").read_text().splitlines()
        self.assertEqual(len(calls), 2)
        self.assertIn("-ss 2.000 ", calls[1])  # milieu de 4 s
        self.assertTrue((self.f.s.home / "files" / self.tid / "thumb-0.jpg").is_file())
        get(self.url())  # in cache: ffmpeg not relaunched
        self.assertEqual(len((self.bin / "calls").read_text().splitlines()), 2)
        st, _, body = get(self.url(1))  # PNG: not a video
        self.assertEqual(st, 404)

    def test_sans_ffmpeg(self):
        self.f.s.env["MAESTRO_FFMPEG"] = str(self.bin / "absent")
        self.f.s.start()
        st, _, body = get(self.url())
        self.assertEqual(st, 404)
        self.assertIn("ffmpeg", json.loads(body)["error"])
        put = f"{self.f.s.base}/api/file/thumb?task={self.tid}&n=0"
        self.assertEqual(post(put, JPEG, maestro=False)[0], 403)  # other page: refused
        self.assertEqual(post(put, b"<svg/>")[0], 400)  # not a JPEG
        self.assertEqual(post(put, JPEG[:3] + b"\0" * (F.THUMB_MAX + 1))[0], 413)
        self.assertEqual(post(f"{self.f.s.base}/api/file/thumb?task={self.tid}&n=1", JPEG)[0], 404)  # PNG
        self.assertEqual(post(f"{self.f.s.base}/api/file/thumb?task=../x&n=0", JPEG)[0], 400)
        self.assertEqual(post(put, JPEG), (200, {"ok": True}))
        st, h, body = get(self.url())
        self.assertEqual((st, h["Content-Type"], h["X-Content-Type-Options"], body), (200, "image/jpeg", "nosniff", JPEG))
        self.assertEqual(post(put, JPEG[:-2] + b"\0\xff\xd9"), (200, {"ok": True}))  # already there: kept
        self.assertEqual(get(self.url())[2], JPEG)


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class TestNavigateur(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.prof = tempfile.TemporaryDirectory(prefix="video-cdp-")
        cls.b = tl.Cdp(cls.prof.name, ("--autoplay-policy=no-user-gesture-required",))

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.prof.cleanup()

    def setUp(self):
        self.f = tb.Fixture()
        out, s = self.f.out, self.f.s
        s.env["MAESTRO_FFMPEG"] = str(Path(s.tmp.name) / "pas-de-ffmpeg")  # browser path (canvas)
        s.start()  # same-origin page to record the test video
        self.b.goto(s.base + "/api/presence")
        (out / "alpha.mp4").write_bytes(base64.b64decode(self.b.js(GEN + "('video/mp4;codecs=avc1')")))
        s.proc.terminate()
        s.proc.wait(10)
        self.tid = self.f.task("Animation du alpha", f"Fait.\n\nFICHIER: {out / 'alpha.mp4'}\nFICHIER: {out / 'absente.webm'}")
        self.tr = Path(s.env["MAESTRO_TRANSCRIPTS"]) / "sess.jsonl"
        ts_ = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 60))
        with self.tr.open("w", encoding="utf-8") as fh:
            fh.write(json.dumps(ts.line("user", "u1", "Montre-moi l'animation", ts_)) + "\n")
            fh.write(json.dumps(ts.line("maestro", "u2", f"Voici l'animation.\n\nFICHIER: {out / 'alpha.mp4'}", ts_)) + "\n")
        s.start()

    def tearDown(self):
        self.f.s.close()

    def shot(self, name):
        if SHOTS:
            time.sleep(0.5)
            Path(SHOTS, name).write_bytes(base64.b64decode(self.b.page("Page.captureScreenshot", format="png")["data"]))

    # color of the left-center of the thumbnail: the test video goes from red (0 s) to cyan (1.5 s, hsl 180)
    PIX = """((im) => { const c = document.createElement('canvas'); c.width = im.naturalWidth; c.height = im.naturalHeight;
      const g = c.getContext('2d'); g.drawImage(im, 0, 0); return [...g.getImageData(4, 4, 1, 1).data].slice(0, 3); })"""

    def test_vignette(self):
        b = self.b
        b.screen(1500, 950)
        b.goto(self.f.s.base + "/")
        T = "document.querySelector('#chat .b-mae ~ .atts .att-vthumb')"
        b.wait(f"typeof MaestroLayout === 'object' && !!{T}", 20)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")
        # the Director writes: nothing takes the focus while the thumbnail is made
        b.js("document.getElementById('msg').focus()")
        self.assertEqual(b.js("document.querySelectorAll('#chat video').length"), 0)  # no more player in the thread
        r = b.js(f"(() => {{ const t = {T}; return {{ name: t.querySelector('.att-name').textContent, play: !!t.querySelector('.vt-play svg'),"
                 f" lbl: t.getAttribute('aria-label') }}; }})()")
        self.assertEqual((r["name"], r["play"], r["lbl"]), ("alpha.mp4", True, "Lire alpha.mp4 en grand"))
        # no ffmpeg: image pulled by the browser (blob), at the middle of the video
        I = f"{T}.querySelector('img.vt-img')"
        b.wait(f"{I} && {I}.src.startsWith('blob:') && {I}.complete && {I}.naturalWidth > 0", 30)
        self.assertEqual(b.js(f"{I}.naturalWidth"), 320)
        px = b.js(f"{self.PIX}({I})")
        self.assertTrue(px[1] > px[0] + 40 and px[2] > px[0] + 40, px)  # cyan, not the red of the start
        self.assertEqual(b.js("document.activeElement.id"), "msg")
        # sent to the server: served by it after reload
        tp = self.f.s.home / "files" / self.tid / "thumb-0.jpg"
        for _ in range(50):
            if tp.is_file():
                break
            time.sleep(0.2)
        self.assertTrue(tp.is_file())
        self.assertEqual(tp.read_bytes()[:3], b"\xff\xd8\xff")
        b.js("renderChat(true)")
        self.assertTrue(b.js(f"{I}.src.startsWith('blob:')"))  # thread rewritten: same image, no new pull
        self.assertEqual(b.js("window.__errs"), [])
        b.goto(self.f.s.base + "/")
        b.wait(f"typeof MaestroLayout === 'object' && !!{T} && {I}.complete && {I}.naturalWidth > 0", 20)
        self.assertIn("&thumb=1", b.js(f"{I}.getAttribute('src')"))
        self.assertEqual(b.js("window.__errs"), None)  # page neuve
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")
        b.js("document.getElementById('msg').focus()")
        b.js(f"{T}.scrollIntoView({{block: 'center'}})")
        self.shot("video-vignette-fil.png")
        # click -> viewer, player started, focus on the player (the Director's click)
        b.js(f"{T}.click()")
        b.wait("!lb.el.hidden && lb.el.classList.contains('lb-video') && lb.vid.readyState >= 2", 20)
        r = b.js("""({ src: lb.vid.getAttribute('src'), paused: lb.vid.paused, ctl: lb.vid.controls, img: getComputedStyle(lb.img).display,
          name: document.getElementById('lb-name').textContent, foc: document.activeElement === lb.vid,
          w: lb.vid.getBoundingClientRect().width })""")
        self.assertTrue(b.js("lb.vid.loop"))  # lue en boucle
        self.assertIn(f"/api/file?task={self.tid}&n=0", r["src"])
        self.assertEqual((r["paused"], r["ctl"], r["img"], r["name"], r["foc"]), (False, True, "none", "alpha.mp4", True))
        self.assertGreater(r["w"], 900)  # en grand
        b.js("lb.vid.pause(); lb.vid.currentTime = 1.5")
        self.shot("video-visionneuse.png")
        # Esc: closed, playback stopped, focus given back to the previous field
        b.js("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))")
        r = b.js("({ hid: lb.el.hidden, src: lb.vid.getAttribute('src') })")
        self.assertEqual((r["hid"], r["src"]), (True, None))
        # "On the map" -> window with the player
        b.js(f"{T}.click()")
        b.wait("!lb.el.hidden && lb.el.classList.contains('lb-video')", 10)
        b.js("document.getElementById('lb-plan').click()")
        b.wait(f"!!document.querySelector('[data-obj=\"f:{self.tid}:0\"] video.win-video')", 10)
        self.assertTrue(b.js("lb.el.hidden"))
        self.assertTrue(b.js(f"document.querySelector('[data-obj=\"f:{self.tid}:0\"] video.win-video').loop"))
        # task detail: thumbnail too; missing file -> dark tile + reason
        b.js(f"openTaskWin('{self.tid}')")
        W = f"document.querySelector('[data-obj=\"t:{self.tid}\"]')"
        b.wait(f"!!{W} && {W}.querySelectorAll('.att-vthumb').length === 2", 15)
        b.wait(f"!!{W}.querySelector('.att-vthumb.vt-none') && !!{W}.querySelector('.att-vmsg:not([hidden])')", 30)
        msg = b.js(f"{W}.querySelector('.att-vmsg:not([hidden])').textContent")
        self.assertIn("fichier non récupéré", msg)
        self.assertIn("introuvable", msg)
        self.assertEqual(b.js(f"{W}.querySelectorAll('video').length"), 0)
        self.assertEqual(b.js("window.__errs"), [])

    def test_illisible(self):
        """Video present but refused by the player: precise reason (MediaError) in the viewer and the window."""
        b = self.b
        (self.f.out / "casse.webm").write_bytes(b"\x1aE\xdf\xa3" + os.urandom(4000))
        tid = self.f.task("Vidéo cassée", f"Fait.\n\nFICHIER: {self.f.out / 'casse.webm'}")
        b.screen(1500, 950)
        b.goto(self.f.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''", 20)  # app.js run
        f = f"{{ task: '{tid}', n: 0, name: 'casse.webm', ext: 'webm', kind: 'file', machine: 'labo' }}"
        b.js(f"lbOpen([{f}], 0)")
        b.wait("!lb.msg.hidden && lb.msg.textContent.startsWith('vidéo illisible')", 20)
        self.assertRegex(b.js("lb.msg.textContent"), r"vidéo illisible dans ce navigateur \((format non pris en charge|décodage)")
        self.assertEqual(b.js("lb.msg.querySelector('a.win-dl')?.download"), "casse.webm")
        b.js("lbClose()")
        b.js(f"openWin({f}, false, false, true)")
        W = f"document.querySelector('[data-obj=\"f:{tid}:0\"] .win-msg')"
        b.wait(f"!!{W} && {W}.textContent.startsWith('vidéo illisible')", 20)
        self.assertEqual(b.js(f"[{W}.querySelector('a.win-dl')?.download, {W}.textContent.includes('nglet')]"), ["casse.webm", False])

    def test_telephone(self):
        b = self.b
        b.screen(390, 844, True)
        b.goto(self.f.s.base + "/")
        T = "document.querySelector('#chat .b-mae ~ .atts .att-vthumb')"
        b.wait(f"typeof MaestroLayout === 'object' && !!{T} && {T}.querySelector('img.vt-img')?.naturalWidth > 0", 30)
        r = b.js(f"(() => {{ const r = {T}.getBoundingClientRect(); return {{ l: r.left, r: r.right, vw: innerWidth }}; }})()")
        self.assertGreaterEqual(r["l"], 0, r)
        self.assertLessEqual(r["r"], r["vw"], r)
        self.shot("video-telephone.png")


if __name__ == "__main__":
    unittest.main()
