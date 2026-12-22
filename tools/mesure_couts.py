#!/usr/bin/env python3
"""Maestro cost baseline (read-only): dispatch tasks (via /api/journal) and Producer (transcripts).

Usage: python3 tools/mesure_couts.py --since 2026-12-06 --until "2026-12-10 17:30" [--json file]
Used to compare before / after a change of the instructions.
Task cost = `c` of the journal (API equivalent, parent of same session deducted); Producer cost = tokens
of the transcripts x Opus 5.6 rate (same as 5.5) (API equivalent, Max plan: not a bill).
Desk in `token` mode: the secret is read like the engine does (core.desk_headers: MAESTRO_WEB_TOKEN, else the plain
`web-token` file of the instance) and only sent as a request header, never printed or written.
"""
import argparse
import datetime as dt
import json
import os
import statistics
import sys
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

API = os.environ.get("MAESTRO_JOURNAL_URL", "http://127.0.0.1:8740/api/journal")  # desk URL, e.g. over Tailscale
TRANSCRIPTS = Path.home() / ".claude/projects/-home-maestro-maestro"
# $ per million tokens (Opus 5.5 and 5.6): input, output, cache read, 5 min cache write, 1 h cache write
PRIX = {"in": 4.0, "out": 20.0, "read": 0.20, "w5m": 5.0, "w1h": 8.0}


def ts(s: str) -> float:
    return dt.datetime.fromisoformat(s).timestamp()


def journal_day(day: str) -> dict:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "dispatch"))
    from core import desk_headers  # Linux only (fcntl), like the host
    req = urllib.request.Request(f"{API}?day={day}", headers=desk_headers(urlsplit(API).netloc))
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code != 401:
            raise
        sys.exit("The desk refused the request (401): set MAESTRO_WEB_TOKEN to the desk secret in the environment "
                 "(a hashed `web-token` file cannot be sent).")


def taches(t0: float, t1: float) -> dict:
    d = t0
    evs = []
    while d < t1:
        day = dt.date.fromtimestamp(d).isoformat()
        evs += [e for e in journal_day(day)["events"] if e.get("k") == "task" and t0 <= e["at"] < t1]
        d += 86400
    par = defaultdict(list)
    for e in evs:
        if e.get("st") in ("run", "queued"):
            continue  # not finished: incomplete cost
        par[e.get("model") or "default"].append(e)
    out = {}
    for model, es in sorted(par.items()):
        cost = [e["c"] for e in es if isinstance(e.get("c"), (int, float))]
        ok = [e for e in es if e.get("st") == "ok"]
        dur = [e["dur"] for e in es if isinstance(e.get("dur"), (int, float))]
        out[model] = {"tasks": len(es), "succeeded": len(ok), "total_cost": round(sum(cost), 2),
                      "median_cost": round(statistics.median(cost), 3) if cost else None,
                      "cost_per_successful_task": round(sum(cost) / len(ok), 3) if ok else None,
                      "median_duration_s": round(statistics.median(dur)) if dur else None}
    allc = [e["c"] for es in par.values() for e in es if isinstance(e.get("c"), (int, float))]
    allok = sum(1 for es in par.values() for e in es if e.get("st") == "ok")
    out["total"] = {"tasks": sum(len(v) for v in par.values()), "succeeded": allok, "total_cost": round(sum(allc), 2),
                    "cost_per_successful_task": round(sum(allc) / allok, 3) if allok else None}
    return out


def producer(t0: float, t1: float) -> dict:
    seen, tok, tours = set(), defaultdict(int), 0
    for f in TRANSCRIPTS.glob("*.jsonl"):
        if f.stat().st_mtime < t0:
            continue
        for line in f.open("rb"):
            try:
                e = json.loads(line)
            except (ValueError, UnicodeDecodeError):
                continue
            m = e.get("message")
            if e.get("type") != "assistant" or not isinstance(m, dict) or not m.get("usage") or not e.get("timestamp"):
                continue
            at = ts(e["timestamp"].replace("Z", "+00:00"))
            if not (t0 <= at < t1) or m.get("id") in seen:
                continue
            seen.add(m.get("id"))
            u = m["usage"]
            cc = u.get("cache_creation") or {}
            tok["in"] += u.get("input_tokens", 0)
            tok["out"] += u.get("output_tokens", 0)
            tok["read"] += u.get("cache_read_input_tokens", 0)
            if cc:
                tok["w1h"] += cc.get("ephemeral_1h_input_tokens", 0)
                tok["w5m"] += cc.get("ephemeral_5m_input_tokens", 0)
            else:
                tok["w5m"] += u.get("cache_creation_input_tokens", 0)
            tours += 1
    cost = sum(tok[k] * PRIX[k] / 1e6 for k in PRIX)
    jours = max((t1 - t0) / 86400, 1e-9)
    return {"model_calls": tours, "tokens": dict(tok), "total_cost": round(cost, 2),
            "cost_per_day": round(cost / jours, 2), "cost_per_call": round(cost / tours, 4) if tours else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", "--depuis", dest="since", required=True)
    ap.add_argument("--until", "--jusqua", dest="until", default=dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
    ap.add_argument("--json")
    a = ap.parse_args()
    t0, t1 = ts(a.since), ts(a.until)
    res = {"period": [a.since, a.until], "tasks": taches(t0, t1), "producer": producer(t0, t1)}
    txt = json.dumps(res, ensure_ascii=False, indent=2)
    print(txt)
    if a.json:
        Path(a.json).write_text(txt + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
