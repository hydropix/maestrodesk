#!/usr/bin/env python3
"""Reads the Anthropic quota (5 h and 7 day windows) of each Claude account in use.

One minimal call per account (Haiku, no tools or settings, ~600 tokens): the
stream-json output contains a rate_limit_event. Maestro's account: local claude (host);
other accounts: the first reachable machine of that account.
Writes ~/.dispatch/quota.json, read by the web desk (maestro-quota.timer, every 15 min),
and appends one line per account to ~/.dispatch/quota-history.jsonl (30 days).
"""
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import server  # noqa: E402

ARGS = ["-p", "--model", "haiku", "--output-format", "stream-json", "--verbose", "--no-session-persistence",
        "--system-prompt", "Reponds OK.", "--tools", "", "--strict-mcp-config", "--setting-sources", ""]


def quota_from(stdout: str) -> dict | None:
    for line in stdout.splitlines():
        if '"rate_limit_event"' in line:
            try:
                ev = json.loads(line)
                q = server.quota_of(ev)
                if q:  # `_raw`: raw rate_limit_info, for the history only (removed before quota.json)
                    q["_raw"] = ev.get("rate_limit_info")
                return q
            except json.JSONDecodeError:
                pass
    return None


def probe(cmd: list[str], cwd: str | None = None) -> dict | None:
    try:
        r = subprocess.run(cmd, input="OK?", capture_output=True, text=True, timeout=120, cwd=cwd)
    except (OSError, subprocess.TimeoutExpired):  # OSError: Claude Code not installed yet
        return None
    return quota_from(r.stdout)


cfg = server.load_config()
maestro_account = server.producer_account(cfg)
accounts = {}

q = probe(["claude", *ARGS], cwd=str(Path.home()))
if q:
    accounts[maestro_account] = {**q, "at": time.time(), "via": "homelab"}

for name, m in cfg["machines"].items():
    acc = m.get("account") or name
    if acc in accounts or m.get("transport") == "local":
        continue
    q = probe(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", m["host"],
               server.remote_command(m, "%USERPROFILE%" if m.get("shell", "cmd") == "cmd" else "~", ARGS)])
    if q:
        accounts[acc] = {**q, "at": time.time(), "via": name}

HISTORY_DAYS = 30


def append_history(accs: dict, now: float) -> None:
    """One JSON line per account read in quota-history.jsonl; purge beyond 30 days."""
    path = server.HOME / "quota-history.jsonl"
    keep = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                if now - json.loads(line)["at"] <= HISTORY_DAYS * 86400:
                    keep.append(line)
            except (json.JSONDecodeError, KeyError, TypeError):
                pass
    except OSError:
        pass
    for acc, v in accs.items():
        raw = v.get("_raw")
        wins = ((raw or {}).get("unifiedWindows") or {})
        row = {"at": v["at"], "account": acc, "via": v["via"],
               **{k: {"used": w.get("utilization"), "resetsAt": w.get("resetsAt")}
                  for k, w in wins.items() if k in ("five_hour", "seven_day") and isinstance(w, dict)},
               "rate_limit_info": raw}
        keep.append(json.dumps(row, ensure_ascii=False))
    path.write_text("\n".join(keep) + "\n" if keep else "", encoding="utf-8")


try:
    append_history(accounts, time.time())
except Exception as e:  # the history must never prevent writing quota.json
    print(f"history not written: {e}", file=sys.stderr)
for v in accounts.values():
    v.pop("_raw", None)

path = server.HOME / "quota.json"
old = {}
try:
    old = json.loads(path.read_text(encoding="utf-8")).get("accounts", {})
except (OSError, json.JSONDecodeError):
    pass
path.write_text(json.dumps({"accounts": {**old, **accounts}}, indent=2), encoding="utf-8")
print(", ".join(f"{a}: 5 h {round(v['five_hour']['used'] * 100)} %" for a, v in accounts.items() if "five_hour" in v)
      or "no account read")
