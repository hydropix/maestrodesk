"""Ctrl+V of an image in the dictation fields that go to the Producer (docs/attachments.md).
Headless Chromium via CDP, fake HOME (test_dictee_trace.Web: send to Maestro captured, /api/upload real, under the
temporary DISPATCH_HOME): a synthetic paste event carrying a PNG file → thumbnail strip under the field, kept across
a re-render, sent through /api/upload and cited by an attachment line after the answer; a text paste is left to the
browser; message to the worker: the image goes as `attachments` (copied to the PC by the desk).
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_coller_images"""
import json
import re
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dictee_trace as dt  # noqa: E402
import test_decisions as td  # noqa: E402
import test_layout as tl  # noqa: E402
from test_saisie_audio import Base, FAKE_MIC  # noqa: E402

# 1 x 1 PNG; paste(sel, kind): synthetic ClipboardEvent ('img': a file, 'txt': text), returns defaultPrevented
PASTE = """window.__paste = (sel, kind) => {
  const dt = new DataTransfer();
  if (kind === 'img') { const b = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='), (c) => c.charCodeAt(0));
    dt.items.add(new File([b], 'image.png', {type: 'image/png'})); }
  else dt.setData('text/plain', 'du texte');
  const el = document.querySelector(sel); el.focus();
  const e = new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true});
  el.dispatchEvent(e); return e.defaultPrevented; };"""


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class Coller(Base):
    def setUp(self):
        self.w = dt.Web()
        (Path(self.w.tmp.name) / "open-loops.json").write_text(json.dumps({"items": [
            td.loop("l1", "On publie la version 2 ?", recommendation="oui")]}), encoding="utf-8")
        self.prof = __import__("tempfile").TemporaryDirectory(prefix="coller-images-cdp-")
        self.b = tl.Cdp(self.prof.name, FAKE_MIC)
        (Path(self.w.tmp.name) / "dispatch" / "uploads").mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self.b.close()
        self.prof.cleanup()
        self.w.close()

    def sent(self, n=1):
        for _ in range(150):
            if len(self.w.sent_texts()) >= n:
                break
            time.sleep(0.1)
        return self.w.sent_texts()

    def test_reponse_decision(self):
        b = self.b
        self.open(self.w.base, 1500, 950, False)
        b.js(PASTE)
        b.wait("!!document.querySelector('.dwin-body [data-other]')", 20)
        b.js("centerOn('ad')")
        time.sleep(0.5)
        self.click(".dwin-body [data-other]")
        f, inp = ".dwin-body .q-reply", ".dwin-body .q-reply input"
        b.wait(f"!document.querySelector('{f}').hidden")
        # Text paste: not intercepted (the browser pastes it), no strip
        self.assertFalse(b.js(f"__paste({json.dumps(inp)}, 'txt')"))
        self.assertFalse(b.js("!!document.querySelector('.fld-pj:not([hidden])')"))
        # Image: intercepted, thumbnail under the field, on its own line
        self.assertTrue(b.js(f"__paste({json.dumps(inp)}, 'img')"))
        b.wait(f"!!document.querySelector('{f} .fld-pj:not([hidden]) .pj-it img')")
        self.assertEqual(b.js(f"document.querySelector('{f} .fld-pj .att-name').textContent"), "capture.png")
        self.assertTrue(b.js(f"document.querySelector('{f} .fld-pj').getBoundingClientRect().top >= document.querySelector('{f} .key').getBoundingClientRect().bottom"))
        self.shot("coller-images-decision.png")
        # A re-render of the card keeps the strip (pieces kept by field id)
        b.js("document.activeElement.blur(); qRender()")
        b.wait(f"!!document.querySelector('{f} .fld-pj .pj-it')")
        b.js(f"document.querySelector('{f}').hidden = false")
        # A second image then × removes it
        b.js(f"__paste({json.dumps(inp)}, 'img')")
        b.wait(f"document.querySelectorAll('{f} .fld-pj .pj-it').length === 2")
        b.js(f"document.querySelectorAll('{f} .fld-pj [data-fpj-x]')[1].click()")
        b.wait(f"document.querySelectorAll('{f} .fld-pj .pj-it').length === 1")
        # Send: the answer, then one attachment line with the uploaded file's path
        b.js(f"document.querySelector({json.dumps(inp)}).value = 'voilà la capture'")
        b.js(f"document.querySelector('{f}').requestSubmit()")
        sent = self.sent()
        self.assertEqual(len(sent), 1, sent)
        self.assertIn("voilà la capture", sent[0])
        m = re.search(r"\[pièce jointe : (\S+)\]", sent[0])
        self.assertTrue(m, sent[0])
        self.assertTrue(Path(m.group(1)).is_file(), m.group(1))
        self.assertTrue(m.group(1).endswith("/capture.png"), m.group(1))
        b.wait("!document.querySelector('.fld-pj .pj-it')")
        self.assertEqual(b.js("fieldPieces.size"), 0)
        self.assertEqual(b.js("window.__errs"), [])

    def test_message_au_lead(self):
        """Message to the worker (follow): image taken, uploaded, its "date/name" sent as `attachments` (the desk
        copies it to the PC: tests/test_pj_worker.py); the request is intercepted in the page, nothing leaves."""
        b = self.b
        self.open(self.w.base, 1500, 950, False)
        b.js(PASTE)
        b.js("""(() => { window.__posts = []; const f = window.fetch; window.fetch = (u, o) => {
          if (u === '/api/task/follow-up') { window.__posts.push(JSON.parse(o.body));
            return Promise.resolve(new Response(JSON.stringify({task: '0101-000000-test', mode: 'slip', via: 'inbox'}), {status: 200, headers: {'Content-Type': 'application/json'}})); }
          return f(u, o); }; })()""")
        b.js("openTaskWin('0101-000000-test'); centerOn('t:0101-000000-test')")
        f = '[data-obj="t:0101-000000-test"] .twin-f'
        b.wait(f"!!document.querySelector({json.dumps(f)})")
        b.js(f"document.querySelector({json.dumps(f)}).hidden = false")
        self.assertTrue(b.js(f"__paste({json.dumps(f + ' textarea')}, 'img')"))
        b.wait(f"!!document.querySelector({json.dumps(f + ' .fld-pj .pj-it img')})")
        b.js(f"document.querySelector({json.dumps(f)}).requestSubmit()")
        b.wait("window.__posts.length === 1", 15)
        body = b.js("window.__posts[0]")
        self.assertEqual(body["text"], "")
        self.assertEqual(len(body["attachments"]), 1)
        self.assertTrue(re.fullmatch(r"\d{4}-\d{2}-\d{2}/capture\.png", body["attachments"][0]), body)
        b.wait(f"!document.querySelector({json.dumps(f + ' .fld-pj .pj-it')})")
        self.assertEqual(b.js("window.__errs"), [])

if __name__ == "__main__":
    unittest.main()
