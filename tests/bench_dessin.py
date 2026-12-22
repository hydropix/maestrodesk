"""Bench: graphics memory of the desk after a zoom out (docs/desk-scale.md#drawing-load). Not a test (run.sh does not
run it). N documents on a grid, zoom 1 → --zoom in 0.9 s, headless Chromium with an emulated GPU (SwiftShader): memory
of the drawn tiles, and frames of the trace with pieces not drawn (`missing tiles`).
  tests/isolated.sh ~/dispatch/.venv/bin/python tests/bench_dessin.py --sizes 10,40 --rendu a   # as before
  tests/isolated.sh ~/dispatch/.venv/bin/python tests/bench_dessin.py --sizes 10,40             # current
At most 4 at the same time (4K drawn by the processor)."""
import argparse
import base64
import json
import math
import tempfile
import time

import bench_fenetres as bf
import test_layout as tl

GPU = ("--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--enable-gpu-rasterization")
CATS = ["cc", "viz", "benchmark", "disabled-by-default-memory-infra"]
ZOOM = """(async () => { const t0 = performance.now(), z1 = %f; for (;;) { const t = await new Promise((r) => requestAnimationFrame(r));
  const p = Math.min(1, Math.max(0, (t - t0) / 900)); V.z = Math.exp(Math.log(z1) * p); V.x = -1900 * V.z; V.y = 20 - 150 * V.z; applyView();
  if (p >= 1) break; } })()"""


class GpuCdp(tl.Cdp):
    """Cdp with an emulated GPU (without --disable-gpu) that keeps the events, for the trace."""

    def __init__(self, profile, extra=()):
        popen = tl.subprocess.Popen
        tl.subprocess.Popen = lambda a, **k: popen([x for x in a if x != "--disable-gpu"], **k)
        try:
            self.events = []
            super().__init__(profile, (*GPU, *extra))
        finally:
            tl.subprocess.Popen = popen

    def read(self):
        while b"\0" not in self.buf:
            chunk = self.r.read(1 << 20)
            if not chunk:
                raise RuntimeError("Chromium fermé")
            self.buf += chunk
        raw, self.buf = self.buf.split(b"\0", 1)
        return json.loads(raw)

    def send(self, method, session=None, **params):
        self.n += 1
        n = self.n
        self.w.write(json.dumps({"id": n, "method": method, "params": params, **({"sessionId": session} if session else {})}).encode() + b"\0")
        while True:
            d = self.read()
            if d.get("id") == n:
                if "error" in d:
                    raise RuntimeError(d["error"])
                return d.get("result", {})
            if d.get("method") == "Tracing.tracingComplete":
                self.events.append(d)

    def trace(self, fn):
        self.events.clear()
        self.send("Tracing.start", transferMode="ReturnAsStream", traceConfig={"includedCategories": CATS, "excludedCategories": ["*"]})
        fn()
        self.send("Tracing.end")
        while not self.events:
            d = self.read()
            if d.get("method") == "Tracing.tracingComplete":
                self.events.append(d)
        out, handle = [], self.events[0]["params"]["stream"]
        while True:
            c = self.send("IO.read", handle=handle, size=1 << 22)
            out.append(base64.b64decode(c["data"]) if c.get("base64Encoded") else c["data"].encode())
            if c.get("eof"):
                return json.loads(b"".join(out))["traceEvents"]


def summary(ev):
    mem = 0
    for e in (x for x in ev if x["ph"] == "v"):
        for name, a in (e["args"].get("dumps", {}).get("allocators") or {}).items():
            if name.startswith("cc/tile_memory/") and name.count("/") == 3:
                mem += int(a.get("attrs", {}).get("size", {}).get("value", "0"), 16)
    miss = [e["args"]["missing tiles"] for e in ev if "missing tiles" in e.get("args", {})]
    short = sum(e.get("args", {}).get("had_enough_memory_to_schedule_tiles_needed_now") is False for e in ev)
    return {"tiles_mb": round(mem / 2 ** 20), "frames": len(miss), "frames_with_holes": sum(m > 0 for m in miss),
            "max_missing": max(miss, default=0), "over_budget": short}


def run(n, a):
    desk, prof = bf.Desk(bf.HERE.parent), tempfile.TemporaryDirectory(prefix="dessin-cdp-")
    b = GpuCdp(prof.name)
    try:
        w, h = (int(x) for x in a.view.split("x"))
        b.page("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=a.dpr, mobile=False)
        b.goto(desk.base + "/?readonly=1" + (f"&rendu={a.rendu}" if a.rendu else ""))
        b.wait("typeof MaestroLayout === 'object' && !!MaestroLayout.boot && document.getElementById('o-console').style.left !== ''", 30)
        b.js("for (const id of Object.keys(wins)) closeWin(id); navOpen(false)")
        md = ("# Bench\n\n" + "\n\n".join(f"Paragraph {i}: some **text** with `code`." for i in range(120))).encode()
        files = [{k: f.get(k) for k in ("name", "ext", "kind", "rel", "path", "inline")} for f in (desk.upload(f"b-{i}.md", md) for i in range(n))]
        b.js("((fs, c) => fs.forEach((f, i) => { pos[winId(f)] = [2100 + (i %% c) * 1000, 200 + Math.floor(i / c) * 1150]; openWin(f, true); }))(%s, %d)"
             % (json.dumps(files), math.ceil(math.sqrt(n * 2))))
        time.sleep(2)
        b.js("stopAnim(); V.z = 1; V.x = -2100; V.y = -150; applyView()")
        time.sleep(1)

        def gesture():
            b.js(ZOOM % a.zoom)
            time.sleep(2)
            b.send("Tracing.requestMemoryDump", levelOfDetail="detailed")
        return summary(b.trace(gesture))
    finally:
        b.close()
        prof.cleanup()
        desk.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sizes", default="10,40")
    ap.add_argument("--rendu", default="", choices=["", "a", "b", "c"])
    ap.add_argument("--view", default="2560x1300", help="CSS size of the window")
    ap.add_argument("--dpr", type=float, default=1.5)
    ap.add_argument("--zoom", type=float, default=0.15)
    a = ap.parse_args()
    for n in (int(x) for x in a.sizes.split(",")):
        print(json.dumps({"rendu": a.rendu or "-", "n": n, **run(n, a)}), flush=True)


if __name__ == "__main__":
    main()
