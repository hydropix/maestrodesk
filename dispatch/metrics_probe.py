#!/usr/bin/env python3
"""Reads CPU, memory, GPU (nvidia-smi) and disks of each PC, in parallel, over SSH + PowerShell;
the host itself (machine `transport: "local"`) through /proc and statvfs.

Run every minute by maestro-metrics.timer. No Claude token consumed.
Writes ~/.dispatch/metrics.json, read by the web desk:
  {machines: {nom: {at, cpu, ram:{used,total}, commit?:{used,total}, gpus:[{name,util,mem_used,mem_total,temp}],
                    disks:[{id,free,size}], boot, hist:[[at,cpu,ram%,gpu%,vram%]…], offline?}}}
commit = memory the system can still promise to programs (docs/memory.md); absent = unknown, never 0.
Tracked disks: C: and the drives of the machine's projects (not virtual / RAM drives);
host: / and the mount points of its projects' folders.
"""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import server  # noqa: E402

HIST = 30  # samples kept (30 min)
PS = r"""$ProgressPreference='SilentlyContinue'
$os=Get-CimInstance Win32_OperatingSystem
$cpu=(Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average
$g=@(); $smi=Get-Command nvidia-smi -ErrorAction SilentlyContinue
if($smi){ $g=@(& $smi.Source --query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu --format=csv,noheader,nounits) }
$d=@(Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | ForEach-Object { @{id=$_.DeviceID; size=$_.Size; free=$_.FreeSpace} })
[pscustomobject]@{cpu=$cpu; ram_total=$os.TotalVisibleMemorySize; ram_free=$os.FreePhysicalMemory; commit_total=$os.TotalVirtualMemorySize; commit_free=$os.FreeVirtualMemory; gpu=$g; disks=$d; up=$os.LastBootUpTime} | ConvertTo-Json -Compress -Depth 4
"""
ENC = base64.b64encode(PS.encode("utf-16-le")).decode()


def num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def gpu_rows(rows) -> list[dict]:
    """CSV lines of nvidia-smi --query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu."""
    gpus = []
    for row in rows or []:
        p = [x.strip() for x in row.split(",")]
        if len(p) == 5:
            gpus.append({"name": p[0], "util": num(p[1]), "mem_used": num(p[2]), "mem_total": num(p[3]), "temp": num(p[4])})
    return gpus


def cpu_times() -> tuple[int, int]:
    """(total, idle) cumulated since boot, "cpu" line of /proc/stat."""
    v = [int(x) for x in Path("/proc/stat").read_text().splitlines()[0].split()[1:]]
    return sum(v[:8]), v[3] + v[4]  # without guest (already counted in user); idle + iowait


def mount_of(path: str) -> str:
    p = Path(path)
    while not p.exists():
        p = p.parent
    dev = p.stat().st_dev
    while p != p.parent and p.parent.stat().st_dev == dev:
        p = p.parent
    return str(p)


def commit_of(total, free) -> dict:
    """{"commit": {used, total}} from bytes, or {} when a value is missing: unknown is never "0 free"."""
    if not total or free is None:
        return {}
    return {"commit": {"used": max(0, total - free), "total": total}}


def commit_local(mem: dict) -> dict:
    """Linux: CommitLimit binds only with vm.overcommit_memory=2; in the other modes it says nothing (unknown)."""
    try:
        strict = Path("/proc/sys/vm/overcommit_memory").read_text().strip() == "2"
    except OSError:
        return {}
    limit, used = mem.get("CommitLimit"), mem.get("Committed_AS")
    if not strict or limit is None or used is None:
        return {}
    return commit_of(limit, limit - used)


def probe_local(paths: set[str]) -> dict:
    """The host itself: CPU over 1 s, memory (MemAvailable), disks of the given folders."""
    t0, i0 = cpu_times()
    time.sleep(1)
    t1, i1 = cpu_times()
    mem = {k: int(v.split()[0]) * 1024 for k, v in
           (l.split(":", 1) for l in Path("/proc/meminfo").read_text().splitlines())}
    disks = {}
    for mnt in sorted({mount_of(p) for p in paths}):
        st = os.statvfs(mnt)
        if st.f_blocks * st.f_frsize > 2**30:
            disks.setdefault(os.stat(mnt).st_dev, {"id": mnt, "free": st.f_bavail * st.f_frsize,
                                                   "size": st.f_blocks * st.f_frsize})
    gpus = []
    if shutil.which("nvidia-smi"):
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=20)
        gpus = gpu_rows(r.stdout.splitlines())
    boot = next((int(l.split()[1]) for l in Path("/proc/stat").read_text().splitlines() if l.startswith("btime")), None)
    return {
        "at": time.time(), "cpu": round(100 * (1 - (i1 - i0) / ((t1 - t0) or 1)), 1),
        "ram": {"used": mem["MemTotal"] - mem.get("MemAvailable", 0), "total": mem["MemTotal"]},
        **commit_local(mem),
        "gpus": gpus, "disks": list(disks.values()), "boot": boot,
    }


def probe(machine: dict, drives: set[str]) -> dict | None:
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", machine["host"],
                            f"powershell -NoProfile -NonInteractive -EncodedCommand {ENC}"],
                           capture_output=True, text=True, timeout=40)
    except subprocess.TimeoutExpired:
        return None
    line = next((l for l in r.stdout.splitlines() if l.startswith("{")), None)
    if not line:
        return None
    raw = json.loads(line)
    gpus = gpu_rows(raw.get("gpu"))
    total, free = num(raw.get("ram_total")) or 0, num(raw.get("ram_free")) or 0
    ctotal, cfree = num(raw.get("commit_total")), num(raw.get("commit_free"))
    boot = re.search(r"\d{10,}", str(raw.get("up") or ""))
    return {
        "at": time.time(), "cpu": num(raw.get("cpu")),
        "ram": {"used": (total - free) * 1024, "total": total * 1024},
        **commit_of(ctotal and ctotal * 1024, None if cfree is None else cfree * 1024),
        "gpus": gpus,
        "disks": [{"id": d["id"], "free": d["free"], "size": d["size"]} for d in raw.get("disks") or []
                  if d.get("id") in drives and (d.get("size") or 0) > 2**30],
        "boot": int(boot.group()) / 1000 if boot else None,
    }


def pct(a, b):
    return round(100 * a / b, 1) if a is not None and b else None


cfg = server.load_config()
path = server.HOME / "metrics.json"
try:
    prev = json.loads(path.read_text(encoding="utf-8")).get("machines", {})
except (OSError, json.JSONDecodeError):
    prev = {}

targets = {}
for name, m in cfg["machines"].items():
    paths = [p.get("path", "") for p in cfg["projects"].values() if p["machine"] == name]
    if m.get("transport") == "local":
        targets[name] = (probe_local, ({"/"} | {p for p in paths if p.startswith("/")},))
    elif m.get("shell", "cmd") in ("cmd", "powershell"):
        drives = {"C:"} | {p[:2].upper() for p in paths if re.match(r"^[A-Za-z]:", p)}
        targets[name] = (probe, (m, drives))


def run(target):
    fn, args = target
    try:
        return fn(*args)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return None


with ThreadPoolExecutor(max_workers=8) as ex:
    results = dict(zip(targets, ex.map(run, targets.values())))

out = {}
for name, res in results.items():
    old = prev.get(name, {})
    if res is None:  # off / unreachable: keep the last reading
        out[name] = {**old, "offline": True} if old else {"offline": True}
        continue
    g = res["gpus"][0] if res["gpus"] else {}
    sample = [round(res["at"]), res["cpu"], pct(res["ram"]["used"], res["ram"]["total"]),
              g.get("util"), pct(g.get("mem_used"), g.get("mem_total"))]
    res["hist"] = (old.get("hist") or [])[-(HIST - 1):] + [sample]
    out[name] = res

path.write_text(json.dumps({"machines": out}), encoding="utf-8")
