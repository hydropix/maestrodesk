"""Bench: the desk with many windows (docs/desk-scale.md). Not a test (run.sh does not run it): a measure.
For each size N (default 50, 100, 200, 500): a fresh desk (fake instance, like the tests) and a fresh headless
Chromium; N windows opened on a grid: 30 % task windows (unknown tasks: reread every 4 s like a running task),
a few PDF (2 to 8), the rest long Markdown documents (uploads). Then:
- idle_near: 15 s at zoom 1 on the first window (most windows out of the view): requests/s;
- idle_all: 15 s with the whole desk in the view (zoom floor 0.15): requests/s;
- pan, pan_map (mini-map open), zoom (1 → 0.15 → 1), pan_far (at 0.15): frames per second, p50 / p95 frame
  time, frames > 50 ms, main-thread time (script, layout, style) from CDP Performance.getMetrics;
- memory: JS heap, DOM nodes, documents (iframes), RSS summed over the Chromium processes.
Headless Chromium without GPU: absolute values are those of software rendering; compare runs on the same host.
Usage (Linux, ~/dispatch/.venv, chromium), from a clone of the engine:
  tests/isolated.sh ~/dispatch/.venv/bin/python tests/bench_fenetres.py --out /tmp/bench-apres.json
  tests/isolated.sh ~/dispatch/.venv/bin/python tests/bench_fenetres.py --root /tmp/md-avant --out /tmp/bench-avant.json
  ~/dispatch/.venv/bin/python tests/bench_fenetres.py --compare /tmp/bench-avant.json /tmp/bench-apres.json
--root: engine whose desk is served (default: this clone); the helpers of the tests come from this clone."""
import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_layout as tl  # noqa: E402
import test_reunions as tr  # noqa: E402

PHASES = ("pan", "pan_map", "zoom", "pan_far")
# zoom_nolod: the zoom gesture with the level-of-detail thresholds at 0 (no change of level): separates the cost
# of the level changes from the rest
EXTRA = ("zoom_nolod",)
METRICS = ("ScriptDuration", "LayoutDuration", "RecalcStyleDuration", "TaskDuration")

# Page side: fetch counter, scripted gestures sampled frame by frame
PAGE = r"""(() => {
  window.__f = []; const of = window.fetch;
  window.fetch = function (u) { __f.push([performance.now(), String(u)]); return of.apply(this, arguments); };
  const frame = () => new Promise((r) => requestAnimationFrame(r));
  window.__bench = async (kind, ms) => {
    stopAnim();
    const W = vp.clientWidth, H = vp.clientHeight, x0 = V.x, y0 = V.y, z0 = V.z, ts = [];
    const cx = (W / 2 - x0) / z0, cy = (H / 2 - y0) / z0; // map point at the centre
    // Level of detail at each frame (absent from an engine without lod.js: -1); zoom_nolod: thresholds at 0
    const lv = () => (typeof lod === 'number' ? lod : -1), lods = [], saved = typeof LOD === 'object' ? JSON.stringify(LOD) : null;
    if (kind === 'zoom_nolod' && saved) { LOD.frame = [0, 0]; LOD.tile = [0, 0]; }
    const t0 = performance.now();
    for (;;) {
      const t = await frame(); ts.push(t); lods.push(lv());
      const p = (t - t0) / ms; if (p >= 1) break;
      if (kind.startsWith('zoom')) {
        const z = Math.exp(Math.log(z0) + (Math.log(0.15) - Math.log(z0)) * (p < 0.5 ? p * 2 : 2 - p * 2));
        V.z = z; V.x = W / 2 - cx * z; V.y = H / 2 - cy * z;
      } else { V.x = x0 - Math.sin(p * Math.PI) * W * 1.5; V.y = y0 - Math.sin(p * Math.PI * 2) * H * 0.5; }
      applyView();
    }
    if (saved) Object.assign(LOD, JSON.parse(saved));
    V.x = x0; V.y = y0; V.z = z0; applyView();
    const raw = ts.slice(1).map((t, i) => t - ts[i]);
    // Frames that follow a change of level (the change is applied during the previous frame)
    const switch_ms = raw.filter((x, i) => lods[i + 1] !== lods[i]).map((x) => +x.toFixed(1));
    const d = raw.slice().sort((a, b) => a - b), q = (k) => d[Math.min(d.length - 1, Math.floor(d.length * k))];
    return { frames: d.length, fps: +(d.length / ((ts.at(-1) - ts[0]) / 1000)).toFixed(1), p50: +q(0.5).toFixed(1), p95: +q(0.95).toFixed(1),
             long: d.filter((x) => x > 50).length, max: +d.at(-1).toFixed(1), switch_ms };
  };
})()"""

# View at zoom 1 on the first window (start of idle_near and of every zoom gesture)
NEAR = "stopAnim(); { const r = rectOf(order.find((id) => id !== 'console' && wins[id])); V.z = 1; V.x = 800 - r.x - r.w / 2; V.y = 500 - r.y - 400; applyView(); }"


def pdf_bytes(pages=3):
    """Small valid PDF: `pages` pages of text."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join(f"{3 + 2 * i} 0 R" for i in range(pages)), pages)]
    for i in range(pages):
        text = " ".join(f"BT /F1 14 Tf 60 {760 - 20 * k} Td (Bench page {i + 1} line {k + 1}) Tj ET" for k in range(30))
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
                    f"/Resources << /Font << /F1 {3 + 2 * pages} 0 R >> >> >>")
        objs.append(f"<< /Length {len(text)} >>\nstream\n{text}\nendstream")
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out, offs = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{n} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


class Desk:
    """Desk of engine `root` on a free port, fake instance (same settings as the tests)."""

    def __init__(self, root):
        self.tmp = tempfile.TemporaryDirectory(prefix="bench-desk-")
        t = Path(self.tmp.name)
        (t / "transcripts").mkdir()
        home = t / "dispatch"
        tr.setup_home(home)
        (home / "uploads").mkdir(mode=0o700)  # created by the installer: absent from the fake home (503 on upload)
        (t / "transcripts" / "sess.jsonl").write_text("")
        port = tl.free_port()
        env = dict(os.environ, MAESTRO_MODULES=os.environ.get("MAESTRO_TEST_MODULES", "presence,voice"), DISPATCH_CODE=str(root / "dispatch"), DISPATCH_HOME=str(home),
                   MAESTRO_TRANSCRIPTS=str(t / "transcripts"), MAESTRO_WEB_BIND="127.0.0.1",
                   MAESTRO_WEB_PORT=str(port), MAESTRO_WEB_HOSTS=f"127.0.0.1:{port}",
                   MAESTRO_LAYOUT_FILE=str(t / "web" / "layout.json"), MAESTRO_RESET_STATE=str(t / "web" / "reset.json"),
                   MAESTRO_PRESENCE_FILE=str(t / "web" / "presence.json"), MAESTRO_LIEUX_FILE=str(t / "lieux.json"),
                   MAESTRO_TAILSCALE_STATUS=str(t / "ts.json"), MAESTRO_OPEN_LOOPS=str(t / "loops.json"),
                   TMUX_TMPDIR=str(t), XDG_RUNTIME_DIR=str(tr.BOGUS_RUN), MAESTRO_STT_URL="http://127.0.0.1:9")
        self.base = f"http://127.0.0.1:{port}"
        self.proc = subprocess.Popen([str(tl.VENV_PY), str(root / "web" / "app.py")], env=env, cwd=str(root / "web"),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        tr.wait_for(lambda: self.ok("/"), timeout=15, step=0.1)

    def ok(self, path):
        try:
            urllib.request.urlopen(self.base + path, timeout=1)
            return True
        except OSError:
            return False

    def upload(self, name, data):
        req = urllib.request.Request(self.base + "/api/upload", data=data, method="POST",
                                     headers={"X-Filename": urllib.parse.quote(name), "X-Maestro": "1",
                                              "Content-Type": "application/octet-stream"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())

    def close(self):
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.tmp.cleanup()


def rss_mb(pid):
    """RSS summed over process pid and its descendants (MB), from /proc."""
    kids, rss = {}, {}
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            st = (p / "status").read_text()
        except OSError:
            continue
        f = dict(line.split(":", 1) for line in st.splitlines() if ":" in line)
        kids.setdefault(int(f.get("PPid", "0").strip() or 0), []).append(int(p.name))
        rss[int(p.name)] = int(f.get("VmRSS", "0 kB").split()[0] or 0)
    todo, tot, n = [pid], 0, 0
    while todo:
        q = todo.pop()
        tot += rss.get(q, 0)
        n += 1
        todo += kids.get(q, [])
    return round(tot / 1024), n


def metrics(b):
    return {m["name"]: m["value"] for m in b.page("Performance.getMetrics")["metrics"]}


def req_rate(b, secs):
    t0 = b.js("performance.now()")
    time.sleep(secs)
    rows = b.js(f"__f.filter((x) => x[0] >= {t0}).map((x) => x[1])")
    kinds = {}
    for u in rows:
        k = urllib.parse.urlparse(u).path
        k = "/api/task/*" if k.startswith("/api/task/") else k
        kinds[k] = kinds.get(k, 0) + 1
    return {"per_s": round(len(rows) / secs, 2), "by_path": kinds}


def run_size(root, n, idle, phases=PHASES):
    desk = Desk(root)
    prof = tempfile.TemporaryDirectory(prefix="bench-cdp-")
    b = tl.Cdp(prof.name)
    try:
        b.screen(1600, 1000)
        b.page("Performance.enable")
        b.goto(desk.base + "/?readonly=1")  # read-only desk (docs/desk-layout.md): a measure never writes its layout
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''", 30)
        b.js("for (const id of Object.keys(wins)) closeWin(id); navOpen(false)")
        n_pdf, n_task = min(8, max(2, n // 25)), round(n * 0.3)
        n_md = n - n_pdf - n_task
        md = "# Bench document\n\n" + "\n\n".join(f"Paragraph {i}: some **text** with a [link](https://example.org) and `code`." for i in range(120))
        files = [desk.upload(f"bench-{i}.md", md.encode()) for i in range(n_md)]
        pdf = pdf_bytes()
        files += [desk.upload(f"bench-{i}.pdf", pdf) for i in range(n_pdf)]
        cols = math.ceil(math.sqrt(n))
        specs = [{"k": "file", "f": {k: f.get(k) for k in ("name", "ext", "kind", "rel", "path", "inline")}} for f in files]
        specs += [{"k": "task", "id": f"bench-{i}"} for i in range(n_task)]
        specs.sort(key=lambda s: s.get("id") or s["f"]["name"])  # mixed on the grid
        t0 = time.time()
        b.js("""((specs, cols) => { specs.forEach((s, i) => {
  const x = (i %% cols) * 1700, y = Math.floor(i / cols) * 1900;
  if (s.k === 'task') { pos['t:' + s.id] = [x, y]; openTaskWin(s.id, true); } else { pos[winId(s.f)] = [x, y]; openWin(s.f, true); }
}); })(%s, %d)""" % (json.dumps(specs), cols))
        opened_ms = round((time.time() - t0) * 1000)
        time.sleep(8)  # documents loaded
        b.js(PAGE)
        b.js(NEAR)
        time.sleep(1)
        res = {"n": n, "pdf": n_pdf, "tasks": n_task, "md": n_md, "open_ms": opened_ms}
        res["idle_near"] = req_rate(b, idle)
        for ph in phases:
            if ph == "pan_map":
                b.js("navOpen(true)")
            if ph.startswith("zoom"):  # every zoom from the same view (zoom 1 on the first window)
                b.js(NEAR)
                time.sleep(1)
            if ph == "pan_far":
                b.js("navOpen(false); stopAnim(); V.z = 0.15; V.x = 40; V.y = 40; applyView()")
                time.sleep(1)
            m0 = metrics(b)
            r = b.js(f"__bench('{ph}', {4000 if ph.startswith('zoom') else 3000})")
            m1 = metrics(b)
            r["main_ms"] = {k: round((m1.get(k, 0) - m0.get(k, 0)) * 1000) for k in METRICS}
            res[ph] = r
            if ph == "pan_map":
                b.js("navOpen(false)")
        b.js("fit(bounds(), 1, true)")
        time.sleep(1)
        res["idle_all"] = req_rate(b, idle)
        m = metrics(b)
        mem, procs = rss_mb(b.proc.pid)
        res["memory"] = {"js_heap_mb": round(m.get("JSHeapUsedSize", 0) / 2 ** 20, 1), "nodes": int(m.get("Nodes", 0)),
                         "documents": int(m.get("Documents", 0)), "frames": int(m.get("Frames", 0)),
                         "rss_mb": mem, "processes": procs}
        res["errors"] = b.js("(window.__pollErrs || []).slice(-5)")
        return res
    finally:
        b.close()
        prof.cleanup()
        desk.close()


def line(r, phases=PHASES):
    def f(p):
        if p not in r:
            return f"{'-':>5} {'-':>6} {'-':>4} {'-':>6}"
        return f"{r[p]['fps']:>5} {r[p]['p95']:>6} {r[p]['long']:>4} {r[p]['main_ms']['TaskDuration']:>6}"
    out = (f"{r['n']:>4} | {r['idle_near']['per_s']:>6} {r['idle_all']['per_s']:>6} | "
           + " | ".join(f(p) for p in phases)
           + f" | {r['memory']['js_heap_mb']:>6} {r['memory']['nodes']:>7} {r['memory']['rss_mb']:>6}")
    # Zoom detail: longest frame, frames after a change of level, main-thread split (ms)
    for p in (x for x in phases if x.startswith("zoom") and x in r):
        m = r[p]["main_ms"]
        out += (f"\n       {p}: max {r[p].get('max', '-')} ms, after a level change {r[p].get('switch_ms', '-')} ms;"
                f" script {m['ScriptDuration']} style {m['RecalcStyleDuration']} layout {m['LayoutDuration']} ms")
    return out


def head(phases=PHASES):
    return ("   N | req/s near / all | " + " | ".join(f"{p:<7} fps p95ms >50 mainms" for p in phases)
            + " | heapMB   nodes  rssMB")


def compare(a, b):
    A, B = json.loads(Path(a).read_text()), json.loads(Path(b).read_text())
    phases = A.get("phases") or PHASES
    print(f"A = {a} ({A.get('root')})\nB = {b} ({B.get('root')})\n{head(phases)}")
    for n in sorted({x["n"] for x in A["runs"]} | {x["n"] for x in B["runs"]}):
        for tag, R in (("A", A), ("B", B)):
            for r in (x for x in R["runs"] if x["n"] == n):
                print(tag + " " + line(r, phases))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, default=HERE.parent, help="engine whose desk is served")
    ap.add_argument("--sizes", default="50,100,200,500")
    ap.add_argument("--idle", type=float, default=15, help="seconds of each idle measure")
    ap.add_argument("--phases", default=",".join(PHASES), help=f"gestures measured, among {', '.join(PHASES + EXTRA)}")
    ap.add_argument("--repeat", type=int, default=1, help="runs per size (fresh desk and browser each)")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--compare", nargs=2, metavar=("A.json", "B.json"))
    a = ap.parse_args()
    if a.compare:
        return compare(*a.compare)
    if not (tl.CHROMIUM and tl.VENV_PY.exists()):
        sys.exit("bench_fenetres: chromium and ~/dispatch/.venv required (and not MAESTRO_TESTS=rapide)")
    phases = tuple(x for x in a.phases.split(",") if x)
    bad = [x for x in phases if x not in PHASES + EXTRA]
    if bad:
        sys.exit(f"bench_fenetres: unknown phase {', '.join(bad)}")
    root = a.root.resolve()
    out = {"root": str(root), "at": time.strftime("%Y-%m-%d %H:%M"), "phases": list(phases), "runs": []}
    print(head(phases), flush=True)
    for n in (int(x) for x in a.sizes.split(",")):
        for _ in range(a.repeat):
            r = run_size(root, n, a.idle, phases)
            out["runs"].append(r)
            print("  " + line(r, phases), flush=True)
        if a.out:
            a.out.write_text(json.dumps(out, indent=1))
    if a.out:
        print(f"→ {a.out}")


if __name__ == "__main__":
    main()
