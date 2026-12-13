#!/usr/bin/env python3
"""Daily watch of the Producer's "always-read memory", no tokens — docs/registry.md#always-read-memory.

  memory_watch.py                   today's snapshot (appended to snapshots.jsonl) + B recomputed (b.jsonl) + curve.html
  memory_watch.py --families        B by trigger / entry point / model (to explain families of values), writes nothing
  memory_watch.py --png F.png       curve as PNG too (matplotlib required; otherwise the standalone HTML page is enough)
  memory_watch.py --no-snapshot     recompute B and the curve without adding a snapshot

Snapshot (`snapshots.jsonl`, one line per run; the day's last one counts): bytes and estimated tokens
(characters / 3.5) of CLAUDE.md, MEMORY.md, the output of the SessionStart hook (run in a temporary folder with a
copy of the registry: nothing is written in the Producer's folder), open-loops.json; active items (open + todo),
dormant items.

B (`b.jsonl`, recomputed in full from the transcripts): context at the model's 1st call after a start-up, a /clear
or a compaction = input_tokens + cache_read_input_tokens + cache_creation_input_tokens of the 1st assistant message
after the start of the file, a `compact_boundary` line or a /clear command. A message already seen in another
transcript (copied history: resume, fork) does not count; the 1st new one = `resume`.
Texts of the curve (desk tab and curve.html) come from the catalogues (mem.*); command-line output is plain English.
"""
import argparse
import datetime as dt
import html
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i18n  # noqa: E402

HOME = Path.home()
DHOME = Path(os.environ.get("DISPATCH_HOME", HOME / ".dispatch"))
OUT = Path(os.environ.get("MAESTRO_MEMWATCH_DIR", DHOME / "memwatch"))
MAESTRO = Path(os.environ.get("MAESTRO_DIR", HOME / "maestro"))
LOOPS = Path(os.environ.get("MAESTRO_OPEN_LOOPS", MAESTRO / "open-loops.json"))
TRANSCRIPTS = Path(os.environ.get("MAESTRO_TRANSCRIPTS", HOME / ".claude/projects/-home-maestro-maestro"))
MEM = Path(os.environ.get("MAESTRO_MEMORY", TRANSCRIPTS / "memory"))  # same default as web/app.py MEMORY_DIR
HOOK = Path(os.environ.get("MAESTRO_HOOK", MAESTRO / ".claude/hooks/open-loops.sh"))
SINCE = os.environ.get("MAESTRO_MEMWATCH_SINCE", "")  # first date kept for B (YYYY-MM-DD); empty = all transcripts
CHARS_PER_TOKEN = 3.5
KINDS = ("start", "clear", "compact", "resume")  # triggers of a B point, fixed order = fixed colours
PARTS = ("claude_md", "memory_md", "hook", "registry")
INJECTED = PARTS[:3]  # injected as is at start-up; the registry only enters summarised by the hook (separate panel)
FILE_LABELS = {"claude_md": "CLAUDE.md", "memory_md": "MEMORY.md", "registry": "open-loops.json"}


def kind_label(k):
    if k == "start":
        return i18n.t("mem.kind_start")
    if k == "clear":
        return i18n.t("mem.kind_clear")
    if k == "compact":
        return i18n.t("mem.kind_compact")
    return i18n.t("mem.kind_resume")


def part_label(k):
    return i18n.t("mem.part_hook") if k == "hook" else FILE_LABELS[k]


def tok(text: str) -> int:
    return round(len(text) / CHARS_PER_TOKEN)


def measure(text: str | None):
    return None if text is None else {"bytes": len(text.encode()), "tokens": tok(text)}


def read(path: Path):
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def hook_output():
    """Output of the SessionStart hook (source startup), run on a copy: text or None.
    The hook reads and writes in $CLAUDE_PROJECT_DIR: a temporary folder here, so session-context.md is never rewritten."""
    if not HOOK.is_file():
        return None
    with tempfile.TemporaryDirectory(prefix="memwatch-") as d:
        if LOOPS.is_file():
            shutil.copy2(LOOPS, Path(d) / "open-loops.json")
        env = {**os.environ, "CLAUDE_PROJECT_DIR": d}
        try:
            r = subprocess.run(["sh", str(HOOK)], input='{"source":"startup"}', env=env, capture_output=True,
                               text=True, timeout=60, cwd=d)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return r.stdout if r.returncode == 0 else None


def snapshot(now=None):
    now = now or dt.datetime.now().astimezone()
    reg = read(LOOPS)
    try:
        items = json.loads(reg).get("items") or [] if reg else []
    except (ValueError, AttributeError):
        items = []
    st = [i.get("status") for i in items if isinstance(i, dict)]
    return {"date": now.date().isoformat(), "at": now.isoformat(timespec="seconds"),
            "claude_md": measure(read(MAESTRO / "CLAUDE.md")), "memory_md": measure(read(MEM / "MEMORY.md")),
            "hook": measure(hook_output()), "registry": measure(reg),
            "active": sum(s in ("open", "todo") for s in st), "dormant": st.count("dormant"), "items": len(st)}


# ---------- B ----------

def _is_clear(e):
    if e.get("type") != "user":
        return False
    c = (e.get("message") or {}).get("content")
    if isinstance(c, list):
        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict))
    return isinstance(c, str) and "<command-name>/clear</command-name>" in c


def _derived_clear(e):
    """`derived-from` entry of a transcript born from a /clear (same reading as the open-loops.sh hook)."""
    return any(isinstance(x, dict) and x.get("via") == "clear" for x in e.get("sessions") or [])


def scan(path: Path, seen: set):
    """B points of one transcript. `seen`: message ids of the transcripts already read (extended here).
    A message already seen in another file = copied history (resume, fork): the pending marker (start, /clear,
    compaction) was copied too -> the 1st new message counts as `resume`. Same id within this file = one message
    split over several entries (or a segment kept by the compaction): ignored."""
    pts, armed, copied, hook_len, meta, local = [], "start", False, None, {}, set()
    try:
        fh = path.open("rb")
    except OSError:
        return pts
    with fh:
        for raw in fh:
            if not (b'"assistant"' in raw or b"compact_boundary" in raw or b"/clear" in raw or b"SessionStart" in raw
                    or b"derived-from" in raw):
                continue
            try:
                e = json.loads(raw)
            except (ValueError, UnicodeDecodeError):
                continue
            if not isinstance(e, dict) or e.get("isSidechain"):
                continue
            t = e.get("type")
            if b'"derived-from"' in raw and _derived_clear(e) and armed == "start":
                armed = "clear"
                continue
            if t == "system" and e.get("subtype") == "compact_boundary":
                cm = e.get("compactMetadata") or {}
                armed, hook_len = "compact", None
                meta = {"post_tokens": cm.get("postTokens"), "n_tools": len(cm.get("preCompactDiscoveredTools") or []) or None}
                continue
            if _is_clear(e):
                armed, hook_len, meta = "clear", None, {}
                continue
            a = e.get("attachment")
            if t == "attachment" and isinstance(a, dict) and a.get("hookEvent") == "SessionStart":
                c = a.get("content")
                hook_len = (hook_len or 0) + len("".join(map(str, c)) if isinstance(c, list) else str(c or ""))
                if not armed:
                    armed, meta = "resume", {}  # resumed in the same file (--resume / --continue)
                continue
            if t != "assistant":
                continue
            m = e.get("message") or {}
            mid, u = m.get("id"), m.get("usage") or {}
            if mid and mid in local:
                continue
            if mid and mid in seen:
                copied = copied or bool(armed)
                continue
            if mid:
                local.add(mid)
            if not armed or not u:
                continue
            b = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            pts.append({"at": e.get("timestamp"), "session": e.get("sessionId") or path.stem,
                        "kind": "resume" if copied else armed, "B": b,
                        "input": int(u.get("input_tokens") or 0), "cache_read": int(u.get("cache_read_input_tokens") or 0),
                        "cache_creation": int(u.get("cache_creation_input_tokens") or 0), "model": m.get("model"),
                        "entrypoint": e.get("entrypoint"), "version": e.get("version"),
                        "hook_tokens": round(hook_len / CHARS_PER_TOKEN) if hook_len else None, **meta})
            armed, copied, meta = None, False, {}
    seen |= local
    return pts


def first_ts(path: Path):
    try:
        with path.open("rb") as fh:
            for raw in fh:
                if b'"timestamp"' in raw:
                    try:
                        return json.loads(raw).get("timestamp") or ""
                    except ValueError:
                        continue
    except OSError:
        pass
    return ""


def last_ts(path: Path, tail=256 * 1024):
    try:
        with path.open("rb") as fh:
            fh.seek(max(0, path.stat().st_size - tail))
            lines = fh.read().splitlines()
    except OSError:
        return ""
    for raw in reversed(lines):
        if b'"timestamp"' in raw:
            try:
                return json.loads(raw).get("timestamp") or ""
            except ValueError:
                continue
    return ""


def b_points(since=None):
    since = SINCE if since is None else since
    # by start date; on a tie (copy that keeps the dates), oldest last activity first: the original stops when the
    # copy (resume) takes over
    files = sorted(TRANSCRIPTS.glob("*.jsonl"), key=lambda p: (first_ts(p), last_ts(p), p.name))
    seen, pts = set(), []
    for p in files:
        pts += scan(p, seen)
    return sorted((x for x in pts if str(x["at"] or "")[:10] >= since), key=lambda x: x["at"] or "")


# ---------- files ----------

def append_jsonl(path: Path, row):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def write_jsonl(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    os.replace(tmp, path)


def load_jsonl(path: Path):
    rows = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
    except OSError:
        pass
    return rows


def daily(snaps):
    """Last snapshot of each day."""
    by = {}
    for r in snaps:
        if r.get("date"):
            by[r["date"]] = r
    return [by[k] for k in sorted(by)]


# ---------- curve (standalone SVG, no dependency) ----------
# Reference palette (dataviz): categorical 1-4 in fixed order. The desk sets the same colours in app.css (.mem-curve).
COLORS = {"light": ["#257de0", "#f47230", "#00b894", "#f2a600"], "dark": ["#338ced", "#e76624", "#00a888", "#d28e05"]}


def _ts(s):
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _nice(x):
    """"Round" step (1, 2, 2.5, 5 x 10^n) at least equal to x."""
    mag = 10 ** math.floor(math.log10(max(x, 1e-9)))
    return next(mag * m for m in (1, 2, 2.5, 5, 10) if mag * m >= x)


def panel(title, series, t0, t1, w=860, h=280, unit="k"):
    """series: [(key, label, [(epoch, value)], 'points'|'line')] -> SVG (one y scale)."""
    L, R, T, B = 56, 16, 34, 30
    vals = [v for _, _, pts, _ in series for _, v in pts] or [0, 1]
    lo0, hi0 = min(vals), max(vals)
    pad = (hi0 - lo0) * 0.15 or hi0 * 0.05 or 1
    step = _nice((hi0 - lo0 + 2 * pad) / 4)
    lo, hi = max(0, math.floor((lo0 - pad) / step) * step), math.ceil((hi0 + pad) / step) * step
    ticks = [lo + i * step for i in range(round((hi - lo) / step) + 1)]
    X = lambda t: L + (t - t0) / ((t1 - t0) or 1) * (w - L - R)  # noqa: E731
    Y = lambda v: T + (1 - (v - lo) / ((hi - lo) or 1)) * (h - T - B)  # noqa: E731
    fmt = (lambda v: f"{v / 1000:.1f}k".replace(".0k", "k")) if unit == "k" else (lambda v: f"{v:g}")
    o = [f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="{html.escape(title)}" class="mc-pan">',
         f'<text x="{L}" y="18" class="mc-t1">{html.escape(title)}</text>']
    for v in ticks:
        o.append(f'<line x1="{L}" x2="{w - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" class="mc-grid"/>'
                 f'<text x="{L - 6}" y="{Y(v) + 4:.1f}" class="mc-ax" text-anchor="end">{fmt(v)}</text>')
    d0 = dt.date.fromtimestamp(t0)
    days = (dt.date.fromtimestamp(t1) - d0).days
    every = max(1, round(days / 8))
    for k in range(0, days + 1, every):
        d = d0 + dt.timedelta(days=k)
        x = X(dt.datetime(d.year, d.month, d.day, 12).timestamp())
        o.append(f'<text x="{x:.1f}" y="{h - 10}" class="mc-ax" text-anchor="middle">{d.strftime("%d/%m")}</text>')
    for key, label, pts, style in series:
        if not pts:
            continue
        cls = f"mc-s{key}"
        if style == "line":
            path = " ".join(f"{'M' if i == 0 else 'L'}{X(t):.1f},{Y(v):.1f}" for i, (t, v) in enumerate(pts))
            o.append(f'<path d="{path}" class="mc-ln {cls}"/>')
            t, v = pts[-1]
            o.append(f'<text x="{min(X(t) + 6, w - R - 4):.1f}" y="{Y(v) - 6:.1f}" class="mc-lab" '
                     f'text-anchor="{"end" if X(t) > w - 140 else "start"}">{html.escape(label)}</text>')
        for t, v in pts:
            when = dt.datetime.fromtimestamp(t).strftime("%d/%m %H:%M")
            r = 4.5 if style == "points" else 3
            o.append(f'<circle cx="{X(t):.1f}" cy="{Y(v):.1f}" r="{r}" class="mc-pt {cls}">'
                     f'<title>{html.escape(label)} · {when} · {fmt(v)}</title></circle>')
    o.append("</svg>")
    return "\n".join(o)


def chart_body(bpts, snaps, now=None):
    """(summary text, HTML: legends, SVG panels, table) — shared by curve.html and the desk."""
    now = now or time.time()
    days = daily(snaps)
    ts = [_ts(p["at"]) for p in bpts] + [_ts(r["at"]) for r in days]
    ts = [t for t in ts if t]
    t1 = max(ts + [now]) if ts else now
    t0 = min(ts) if ts else t1 - 7 * 86400
    t0 -= 3600 * 6
    t1 += 3600 * 6
    kinds = [k for k in KINDS if any(p["kind"] == k for p in bpts)]
    ki = {k: i for i, k in enumerate(KINDS)}
    bser = [(f"k{ki[k]}", kind_label(k), [(_ts(p["at"]), p["B"]) for p in bpts if p["kind"] == k and _ts(p["at"])], "points")
            for k in kinds]
    pser = [(f"k{i}", part_label(key), [(_ts(r["at"]), r[key]["tokens"]) for r in days if r.get(key) and _ts(r["at"])], "line")
            for i, key in enumerate(INJECTED)]
    rser = [("k3", part_label("registry"),
             [(_ts(r["at"]), r["registry"]["tokens"]) for r in days if r.get("registry") and _ts(r["at"])], "line")]
    legend = "".join(f'<span class="mc-lg"><i class="mc-sw mc-sk{ki[k]}"></i>{html.escape(kind_label(k))}</span>' for k in kinds)
    legend2 = "".join(f'<span class="mc-lg"><i class="mc-sw mc-sk{i}"></i>{html.escape(part_label(k))}</span>'
                      for i, k in enumerate(INJECTED))
    last = days[-1] if days else {}
    rows = "".join(f"<tr><td>{html.escape(part_label(k))}</td><td>{(last.get(k) or {}).get('bytes', '—')}</td>"
                   f"<td>{(last.get(k) or {}).get('tokens', '—')}</td></tr>" for k in PARTS)
    recent = {k: [p["B"] for p in bpts if p["kind"] == k][-5:] for k in kinds}
    summary = " · ".join(i18n.t("mem.summary_item", kind_label(k), round(sum(v) / len(v) / 100) / 10, len(v))
                         for k, v in recent.items() if v)

    def block(title, ser, h, empty):
        if any(pts for _, _, pts, _ in ser):
            return panel(title, ser, t0, t1, h=h)
        return f'<p class="mc-empty">{html.escape(title)}: {html.escape(empty)}</p>'
    no_snap = i18n.t("mem.no_snapshot")
    inner = (f'<div class="mc-legend">{legend}</div>'
             + block(i18n.t("mem.b_title"), bser, 280, i18n.t("mem.no_points"))
             + f'<div class="mc-legend">{legend2}</div>'
             + block(i18n.t("mem.injected_title"), pser, 240, no_snap)
             + block(i18n.t("mem.registry_title"), rser, 200, no_snap)
             + f'<table class="mc-tab"><tr><td>{html.escape(i18n.t("mem.last_snapshot", last.get("date", "—")))}</td>'
             f'<td>{html.escape(i18n.t("mem.bytes"))}</td><td>{html.escape(i18n.t("mem.tokens"))}</td></tr>{rows}\n'
             f'<tr><td>{html.escape(i18n.t("mem.active_dormant"))}</td><td>{last.get("active", "—")}</td>'
             f'<td>{last.get("dormant", "—")}</td></tr></table>')
    return summary, inner


def chart_html(bpts, snaps, now=None, note=""):
    now = now or time.time()
    summary, inner = chart_body(bpts, snaps, now)
    css = []
    for mode, sel in (("light", ":root"), ("dark", ":root.dk")):
        c = COLORS[mode]
        css.append(sel + " {" + "".join(f"--k{i}:{c[i]};" for i in range(4)) +
                   ("--bg:#ffffff;--tx:#1f1f1f;--tx2:#6b6b6b;--gr:#e6e6e6;}" if mode == "light" else "--bg:#191919;--tx:#efefef;--tx2:#9c9c9c;--gr:#333;}"))
    css.append("@media (prefers-color-scheme: dark){:root{" + "".join(f"--k{i}:{COLORS['dark'][i]};" for i in range(4)) +
               "--bg:#191919;--tx:#efefef;--tx2:#9c9c9c;--gr:#333;}}")
    css.append("".join(f".mc-sk{i}{{background:var(--k{i})}}.mc-pt.mc-sk{i}{{fill:var(--k{i})}}.mc-ln.mc-sk{i}{{stroke:var(--k{i})}}" for i in range(4)))
    css.append("body{margin:0;padding:16px;background:var(--bg);color:var(--tx);font:14px system-ui,sans-serif;max-width:900px}"
               "h1{font-size:17px;margin:0 0 4px}.sub,.mc-empty{color:var(--tx2);margin:0 0 12px}.mc-pan{display:block;margin:4px 0 2px}"
               ".mc-t1{fill:var(--tx);font-size:13px;font-weight:600}.mc-ax{fill:var(--tx2);font-size:11px}.mc-lab{fill:var(--tx);font-size:11px}"
               ".mc-grid{stroke:var(--gr);stroke-width:1}.mc-ln{fill:none;stroke-width:2}.mc-pt{stroke:var(--bg);stroke-width:2}"
               ".mc-legend{margin-top:14px}.mc-lg{display:inline-flex;align-items:center;gap:6px;margin-right:16px;color:var(--tx2)}"
               ".mc-sw{display:inline-block;width:10px;height:10px;border-radius:50%}"
               ".mc-tab{border-collapse:collapse;margin-top:10px;color:var(--tx2)}.mc-tab td{padding:2px 12px 2px 0}.mc-tab td+td{text-align:right}")
    upd = dt.datetime.fromtimestamp(now).strftime("%d/%m/%Y %H:%M")
    h1 = i18n.t("mem.page_h1") + (" — " + note if note else "")
    return f"""<!doctype html><html lang="{html.escape(i18n.lang())}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(i18n.t("mem.page_title"))}</title><style>{''.join(css)}</style></head><body>
<h1>{html.escape(h1)}</h1>
<p class="sub">{html.escape(i18n.t("mem.b_definition"))} {html.escape(summary)}</p>
{inner}
<p class="sub">{html.escape(i18n.t("mem.updated", upd))}</p></body></html>
"""


def curve(out_dir=None):
    """"Curve" tab of the desk's Memory window (web/app.py): None without any data, otherwise
    {summary, html (SVG + legends + table, classes mc-*), points, snapshots, last}. Read only."""
    out_dir = Path(out_dir or OUT)
    bpts, snaps = load_jsonl(out_dir / "b.jsonl"), load_jsonl(out_dir / "snapshots.jsonl")
    if not bpts and not snaps:
        return None
    summary, inner = chart_body(bpts, snaps)
    days = daily(snaps)
    return {"summary": summary, "html": inner, "points": len(bpts), "snapshots": len(days),
            "last": days[-1].get("at") if days else None}


def png(path, bpts, snaps, note=""):
    """Same curve as PNG (matplotlib, optional)."""
    import matplotlib  # noqa: PLC0415
    matplotlib.use("Agg")
    import matplotlib.dates as mdates  # noqa: PLC0415
    import matplotlib.pyplot as plt  # noqa: PLC0415
    c = COLORS["light"]
    fig, (a1, a2, a3) = plt.subplots(3, 1, figsize=(10, 9.4), height_ratios=[1.3, 1, 0.75], sharex=True)
    for ax in (a1, a2, a3):
        ax.grid(axis="y", color="#e6e6e6", lw=1)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        ax.spines["bottom"].set_color("#bdbdbd")
        ax.tick_params(colors="#6b6b6b", labelsize=9, length=0)
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v / 1000:g}k"))

    def head(ax, title):
        ax.set_title(title, loc="left", fontsize=11, color="#1f1f1f", pad=24)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(frameon=False, fontsize=9, loc="lower left", bbox_to_anchor=(0, 1.0), ncols=4, borderaxespad=0.1)
    for i, k in enumerate(KINDS):
        pts = [(dt.datetime.fromtimestamp(_ts(p["at"])), p["B"]) for p in bpts if p["kind"] == k and _ts(p["at"])]
        if pts:
            a1.scatter(*zip(*pts), s=36, color=c[i], edgecolor="white", lw=1.2, label=kind_label(k), zorder=3)
    head(a1, i18n.t("mem.b_title"))
    days = daily(snaps)
    for i, k in enumerate(INJECTED):
        pts = [(dt.datetime.fromtimestamp(_ts(r["at"])), r[k]["tokens"]) for r in days if r.get(k)]
        if pts:
            a2.plot(*zip(*pts), color=c[i], lw=2, marker="o", ms=4, label=part_label(k))
    a2.set_ylim(bottom=0)
    head(a2, i18n.t("mem.injected_title"))
    pts = [(dt.datetime.fromtimestamp(_ts(r["at"])), r["registry"]["tokens"]) for r in days if r.get("registry")]
    if pts:
        a3.plot(*zip(*pts), color=c[3], lw=2, marker="o", ms=4)
    a3.set_ylim(bottom=0)
    head(a3, i18n.t("mem.registry_title"))
    a3.xaxis.set_major_formatter(mdates.DateFormatter("%d/%m"))
    if note:
        fig.suptitle(note, x=0.01, ha="left", fontsize=12, fontweight="bold", color="#1f1f1f")
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def families(bpts, out=print):
    """B grouped by trigger, entry point, model: mean, min, max, count."""
    groups = {}
    for p in bpts:
        groups.setdefault((p["kind"], p.get("entrypoint") or "?", p.get("model") or "?"), []).append(p)
    out(f"{'trigger':<10} {'entry':<14} {'model':<22} {'n':>4} {'mean':>7} {'min':>7} {'max':>7} {'hook':>6} {'post':>7} {'tools':>6}")
    for (k, e, m), ps in sorted(groups.items()):
        bs = [p["B"] for p in ps]
        hk = [p["hook_tokens"] for p in ps if p.get("hook_tokens")]
        avg = lambda xs: str(round(sum(xs) / len(xs))) if xs else "—"  # noqa: E731
        out(f"{k:<10} {e:<14} {m:<22} {len(bs):>4} {sum(bs) / len(bs):>7.0f} {min(bs):>7} {max(bs):>7} "
            f"{avg(hk):>6} {avg([p['post_tokens'] for p in ps if p.get('post_tokens')]):>7} "
            f"{avg([p['n_tools'] for p in ps if p.get('n_tools')]):>6}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Watch of the Producer's always-read memory (docs/registry.md).")
    ap.add_argument("--no-snapshot", action="store_true", help="add no snapshot (B and curve only)")
    ap.add_argument("--families", action="store_true", help="B by trigger / entry point / model, write nothing")
    ap.add_argument("--png", metavar="FILE", help="also write the curve as PNG (matplotlib)")
    ap.add_argument("--note", default="", help="text added to the curve's title (e.g. 'fake data')")
    a = ap.parse_args(argv)
    bpts = b_points()
    if a.families:
        families(bpts)
        return 0
    if not a.no_snapshot:
        row = snapshot()
        append_jsonl(OUT / "snapshots.jsonl", row)
        print("Snapshot: " + ", ".join(f"{FILE_LABELS.get(k, 'hook')} {row[k]['tokens'] if row[k] else '—'}" for k in PARTS)
              + f" (≈ tokens); active {row['active']}, dormant {row['dormant']}.")
    write_jsonl(OUT / "b.jsonl", bpts)
    snaps = load_jsonl(OUT / "snapshots.jsonl")
    (OUT / "curve.html").write_text(chart_html(bpts, snaps, note=a.note), encoding="utf-8")
    print(f"B: {len(bpts)} point(s){' since ' + SINCE if SINCE else ''} -> {OUT / 'b.jsonl'}; curve {OUT / 'curve.html'}")
    if a.png:
        png(a.png, bpts, snaps, a.note)
        print(f"PNG: {a.png}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
