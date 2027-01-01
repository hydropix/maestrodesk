"""Large file opened from the desk while its copy from the PC runs (docs/architecture.md#flow): the address of the file answers
no 2xx before the end (a browser would save the JSON under the name of the file), the check gives the progress, the window
and the viewer wait for the end before they read the file or offer "Download".
1) the desk with fake ssh / scp: scp writes half of the file, then waits; 2) fileReady (desk-media.js) in node; 3) the page
in headless Chromium, a real download included.
Run: ~/dispatch/.venv/bin/python -m unittest tests.test_gros_fichiers_bureau"""
import os, sys  # noqa: E401
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import json
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import test_layout as tl  # noqa: E402
import test_decisions as td  # noqa: E402
import test_boites as tb  # noqa: E402
from test_gros_fichiers import get  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MEDIA = (ROOT / "web" / "static" / "desk-media.js").read_text(encoding="utf-8")
NODE = shutil.which("node")
ZIP = b"PK\x03\x04" + bytes(range(256)) * 400
TEXT = b"# Notes\n\nLast line."
# Same desk, answers "copy in progress" after 0.3 s instead of 50 s
BOOT = ("import os, runpy, sys; p = sys.argv[1]; sys.path[:0] = [p.rsplit('/', 1)[0], os.environ['DISPATCH_CODE']]; sys.argv = [p];"
        " import task_talk; assert task_talk.COPY_WAIT == 50; task_talk.COPY_WAIT = 0.3; runpy.run_path(p, run_name='__main__')")
SSH = 'for x; do :; done; exec sh -c "$x"'
# half of the file, then the rest once `go` exists; `ko` = the copy fails
SCP = """for x; do p=$q; q=$x; done
f="{out}/$(basename "$p" | tr -d "'")"; n=$(($(stat -c %s "$f") / 2))
head -c $n "$f" > "$q"
while [ ! -e "{root}/go" ]; do [ -e "{root}/ko" ] && exit 1; sleep 0.05; done
tail -c +$((n + 1)) "$f" >> "$q\""""


class SlowPc:
    """Desk whose machine is a PC reached by the fake ssh / scp; one task that delivers a zip and a Markdown file."""
    def __init__(self):
        self.f = tb.Fixture()
        self.root = Path(self.f.s.tmp.name)
        (self.f.out / "build.zip").write_bytes(ZIP)
        (self.f.out / "notes.md").write_bytes(TEXT)
        self.tid = self.f.task("Large build", f"Done.\n\nFILE: {self.f.out / 'build.zip'}\nFILE: {self.f.out / 'notes.md'}")
        (self.root / "bin").mkdir()
        for name, body in (("ssh", SSH), ("scp", SCP.format(out=self.f.out, root=self.root))):
            (self.root / "bin" / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
            (self.root / "bin" / name).chmod(0o755)
        cfg = json.loads((self.f.s.home / "config.json").read_text(encoding="utf-8"))
        cfg["machines"]["labo"] = {"host": "labo", "shell": "posix", "claude": "true", "place": "Labo"}
        (self.f.s.home / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        self.f.s.proc = subprocess.Popen([str(tl.VENV_PY), "-c", BOOT, str(ROOT / "web" / "app.py")], stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL,
                                         env={**self.f.s.env, "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}"})
        if not td.wait_desk(self.f.s.base):
            self.close()
            raise RuntimeError("app.py does not answer")

    def url(self, n=0):
        return f"{self.f.s.base}/api/file?task={self.tid}&n={n}"

    def file(self, n=0):
        names = ("build.zip", "notes.md")
        return json.dumps({"task": self.tid, "n": n, "name": names[n], "ext": names[n].split(".")[1], "kind": "other",
                           "inline": n == 1, "machine": "labo", "path": f"/x/{names[n]}"})

    def close(self):
        (self.root / "ko").touch()  # no scp left waiting
        self.f.s.close()


@unittest.skipUnless(tl.VENV_PY.exists(), "venv de dispatch absent")
class ServerTest(unittest.TestCase):
    def setUp(self):
        self.pc = SlowPc()
        self.addCleanup(self.pc.close)

    def half(self):
        """Progress of the copy, once scp has written its half."""
        end = time.time() + 15
        while time.time() < end:
            st, _, body = get(self.pc.url() + "&check=1")
            d = json.loads(body)
            if d.get("done"):
                break
            time.sleep(0.1)
        return st, d

    def test_no_success_before_the_end(self):
        st, d = self.half()
        self.assertEqual((st, d["copying"], d["done"], d["total"]), (202, True, len(ZIP) // 2, len(ZIP)))
        st, h, body = get(self.pc.url())  # what a click on "Download" asks
        self.assertEqual((st, json.loads(body)["copying"]), (503, True))
        self.assertNotIn("Content-Disposition", h)
        t = time.monotonic()  # the clock of WSL steps back
        self.assertEqual(get(self.pc.url() + "&check=1&poll=1")[0], 202)
        self.assertGreater(time.monotonic() - t, 1.5)  # its own short wait, not COPY_WAIT
        (self.pc.root / "go").touch()
        end = time.time() + 15
        while time.time() < end and get(self.pc.url() + "&check=1&poll=1")[0] == 202:
            pass
        st, h, body = get(self.pc.url())
        self.assertEqual((st, body), (200, ZIP))
        self.assertIn("build.zip", h["Content-Disposition"])

    def test_copy_that_fails(self):
        self.half()
        (self.pc.root / "ko").touch()
        end, st = time.time() + 30, 202
        while time.time() < end and st == 202:
            st = get(self.pc.url() + "&check=1&poll=1")[0]
        self.assertGreaterEqual(st, 500)
        self.assertGreaterEqual(get(self.pc.url())[0], 500)


class ProgressTest(unittest.TestCase):
    def test_forgotten_after_the_copy(self):
        """Progress known during scp only, for this file only; nothing kept after a success nor a failure."""
        import files as F
        from test_gros_fichiers import real
        self.addCleanup(setattr, F, "COPY_RETRY_DELAY", F.COPY_RETRY_DELAY)
        F.COPY_RETRY_DELAY = 0
        with tempfile.TemporaryDirectory() as t:
            cache, seen = F.Cache(t), []

            def run(cmd, timeout, code=0):
                class R:
                    returncode, stderr, stdout = 0, b"", real("C:\\x.zip") + b"SIZE 8\n"
                if cmd[0] == "scp":
                    seen.append(cache.copied("t1", "1"))
                    Path(cmd[-1]).write_bytes(b"abcd")
                    seen.append([cache.copied("t1", "1"), cache.copied("t1", "0"), cache.copied("t2", "1")])
                    R.returncode = code
                return R()
            pc, entry = {"host": "pc", "shell": "powershell"}, {"name": "x.zip", "path": "C:/x.zip"}
            cache.get("t1", 1, entry, pc, run)
            self.assertEqual(seen, [{"done": 0, "total": 8}, [{"done": 4, "total": 8}, {}, {}]])
            self.assertEqual((cache.copied("t1", "1"), F.PARTS), ({}, {}))
            with self.assertRaises(F.FileError):
                cache.get("t1", 2, entry, pc, lambda cmd, timeout: run(cmd, timeout, 1))
            self.assertEqual(F.PARTS, {})


@unittest.skipUnless(NODE, "node missing")
class WaitTest(unittest.TestCase):
    def run_js(self, answers, stop=99):
        """fileReady with these answers of the server: [result, texts shown, questions asked]. "net" = no answer."""
        src = re.search(r"^const COPY_POLL_MS[\s\S]*?(?=^let lbTurn)", MEDIA, re.M).group(0)
        code = f"""const i18n = {{ t: (k, ...a) => [k, ...a].join(' ') }}; const asked = [], told = [], answers = {json.dumps(answers)};
globalThis.setTimeout = (f) => queueMicrotask(f);
globalThis.fetch = async (u) => {{ asked.push(u); const a = answers.shift(); if (a === 'net') throw new Error('net');
  return {{ status: a[0], ok: a[0] < 300, json: async () => a[1] }}; }};
{src}
fileReady('/f?x=1', {{ machine: 'pc1' }}, (t) => told.push(t), () => asked.length < {stop})
  .catch((e) => 'error ' + e.message).then((r) => console.log(JSON.stringify([r, told, asked])));"""
        r = subprocess.run([NODE, "-"], input=code, capture_output=True, text=True, encoding="utf-8", timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_waits_for_the_end(self):
        got = self.run_js([[202, {}], [202, {"done": 50, "total": 200}], "net", [202, {"done": 200, "total": 200}], [200, {"size": 200}]])
        self.assertEqual(got, [{"size": 200}, ["ui.copie_depuis pc1", "ui.copie_depuis_pct pc1 25", "ui.copie_depuis_pct pc1 99"],
                               ["/f?x=1&check=1&poll=1"] * 5])

    def test_reason_and_stop(self):
        self.assertEqual(self.run_js([[202, {}], [502, {"error": "PC off"}]])[0], "error PC off")
        self.assertEqual(self.run_js(["net"])[0], "error net")  # no copy known to run: said at once
        self.assertEqual(self.run_js([[202, {}], *["net"] * 9])[0], "error net")
        got = self.run_js([[202, {}], [200, {"size": 1}]], stop=2)  # window closed meanwhile
        self.assertEqual((got[0], len(got[2])), (None, 2))


@unittest.skipUnless(tl.CHROMIUM and tl.VENV_PY.exists(), "Chromium ou venv de dispatch absent")
class PageTest(unittest.TestCase):
    def setUp(self):
        self.pc = SlowPc()
        self.addCleanup(self.pc.close)
        prof = tempfile.TemporaryDirectory(prefix="gros-cdp-")
        self.addCleanup(prof.cleanup)
        self.b = b = tl.Cdp(prof.name)
        self.addCleanup(b.close)
        b.screen(1500, 950)
        b.goto(self.pc.f.s.base + "/")
        b.wait("typeof MaestroLayout === 'object' && typeof openWin === 'function' && !!D", 20)
        b.js("window.__errs = []; addEventListener('error', (e) => window.__errs.push(String(e.message)))")

    def test_window_then_download(self):
        b, got = self.b, self.pc.root / "downloads"
        got.mkdir()
        b.send("Browser.setDownloadBehavior", behavior="allow", downloadPath=str(got))
        b.js(f"openWin({self.pc.file()})")
        w = f"document.querySelector(\"[data-obj='f:{self.pc.tid}:0']\")"
        b.wait(f"/ 50 %$/.test({w}?.querySelector('.win-body').textContent)", 20)
        self.assertEqual(b.js(f"[getComputedStyle({w}.querySelector('.win-open')).display, {w}.querySelectorAll('.win-dl').length]"), ["none", 0])
        # the address itself, as a link would ask for it: nothing is saved
        b.js(f"(() => {{ const a = document.createElement('a'); a.href = fileUrl({json.dumps(self.pc.tid)}, 0); a.download = 'build.zip'; document.body.append(a); a.click(); a.remove(); }})()")
        time.sleep(2)
        self.assertEqual([p.name for p in got.iterdir()], [])
        (self.pc.root / "go").touch()
        b.wait(f"!!{w}.querySelector('.win-dl') && getComputedStyle({w}.querySelector('.win-open')).display !== 'none'", 20)
        b.js(f"{w}.querySelector('.win-open').click()")
        end = time.time() + 15
        while time.time() < end and not (got / "build.zip").is_file():
            time.sleep(0.1)
        self.assertEqual((got / "build.zip").read_bytes(), ZIP)
        self.assertEqual(b.js("window.__errs"), [])

    def test_text_and_viewer(self):
        """Markdown: its text comes at the end of the copy, in the window and in the viewer; closed meanwhile = nothing more asked."""
        b = self.b
        b.js(f"openWin({self.pc.file(1)}); lbOpen([{self.pc.file(1)}], 0)")
        w = f"document.querySelector(\"[data-obj='f:{self.pc.tid}:1']\")"
        b.wait(f"/ 47 %$|50 %$/.test({w}?.querySelector('.win-body').textContent) && / \\d+ %$/.test(lb.msg.textContent)", 20)
        self.assertEqual(b.js(f"[{w}.querySelectorAll('.win-dl, .win-md').length, lb.doc.childElementCount]"), [0, 0])
        (self.pc.root / "go").touch()
        b.wait(f"{w}.querySelector('.win-md')?.textContent.includes('Last line.') && lb.doc.textContent.includes('Last line.')", 20)
        self.assertEqual(b.js("window.__errs"), [])


if __name__ == "__main__":
    unittest.main()
