"""Update indicator of the desk (docs/update-check.md): is a newer engine published on GitHub?

`maestro engine --install` (install.sh, `maestro update`) writes ~/.dispatch/engine.json = {commit, describe, branch,
repo, at}. When repo, commit and branch are known and the setting `update_check_hours` is above 0, at most once per
that many hours this module asks GitHub `GET <api>/repos/<repo>/compare/<commit>...<branch>` (no authentication,
timeout 10 s) and keeps `ahead_by` (upstream commits not installed) and the newest commits. The result is cached in
memory and in update.json (next to layout.json, ~/.dispatch/web), keyed on (repo, commit, branch): a restart does not
fetch again, a new installed commit does. Any failure (network, 404 because the installed commit is not on GitHub,
rate limit) gives "nothing available" with the error kept for the API; never an exception for the desk.

Base URL: MAESTRO_UPDATE_API (tests: a local fake server), default https://api.github.com.
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.github.com"
TIMEOUT = 10  # s
MAX_COMMITS = 20
MAX_BODY = 32 * 1024 * 1024  # bytes read from GitHub at most
REFRESH_MIN = 300  # s: ?refresh=1 forces a check at most this often
ERROR_RETRY = 3600  # s: after a failure, next try after min(interval, ERROR_RETRY)
COMMAND = "maestro update"
REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100}$")
SHA_RE = re.compile(r"^[0-9a-f]{40,64}$")
BRANCH_RE = re.compile(r"^(?!.*\.\.)[A-Za-z0-9._/-]{1,200}$")


def read_engine(path) -> dict:
    """engine.json, cleaned: only valid fields are kept ({} if absent or unreadable)."""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict):
        return {}
    out = {}
    if isinstance(d.get("commit"), str) and SHA_RE.match(d["commit"]):
        out["commit"] = d["commit"]
    if isinstance(d.get("repo"), str) and REPO_RE.match(d["repo"]):
        out["repo"] = d["repo"]
    if isinstance(d.get("branch"), str) and BRANCH_RE.match(d["branch"]):
        out["branch"] = d["branch"]
    if isinstance(d.get("describe"), str):
        out["describe"] = d["describe"][:80]
    return out


def first_line(msg) -> str:
    return str(msg or "").strip().split("\n", 1)[0].strip()[:200]


class Checker:
    """hours(): effective `update_check_hours` (read on every call); engine: path of engine.json; cache_paths: candidate
    update.json files, the first writable one is used."""

    def __init__(self, engine, cache_paths, hours, api=None, clock=time.time, timeout=TIMEOUT):
        self.engine = Path(engine)
        self.cache_paths = [Path(p) for p in cache_paths]
        self.hours = hours
        self.api = (api or os.environ.get("MAESTRO_UPDATE_API") or API).rstrip("/")
        self.clock = clock
        self.timeout = timeout
        self.lock = threading.Lock()
        self.cache = None  # {key, checked_at, behind, latest, commits, error}

    # ---------- cache ----------
    def _load(self):
        if self.cache is not None:
            return self.cache
        self.cache = {}
        for p in self.cache_paths:
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(d, dict) and isinstance(d.get("key"), list):
                self.cache = d
                break
        return self.cache

    def _save(self):
        body = json.dumps(self.cache, ensure_ascii=False, indent=1) + "\n"
        for p in self.cache_paths:
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                tmp = p.with_name(p.name + ".tmp")
                tmp.write_text(body, encoding="utf-8")
                tmp.chmod(0o600)
                tmp.replace(p)
                return
            except OSError:
                continue

    # ---------- GitHub ----------
    def _fetch(self, repo, commit, branch) -> dict:
        url = f"{self.api}/repos/{repo}/compare/{commit}...{urllib.parse.quote(branch, safe='/')}"
        req = urllib.request.Request(url, headers={"User-Agent": "MaestroDesk", "Accept": "application/vnd.github+json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                body = r.read(MAX_BODY)  # the answer also lists up to 300 changed files with their patches
        except urllib.error.HTTPError as e:
            reason = "rate limited" if e.code in (403, 429) else "installed commit or branch not found on GitHub" \
                if e.code == 404 else e.reason
            return {"error": f"GitHub {e.code}: {reason}"}
        except (OSError, ValueError) as e:  # URLError, timeout
            return {"error": f"GitHub unreachable: {getattr(e, 'reason', None) or e}"}
        try:
            d = json.loads(body)
        except ValueError:  # invalid, or cut at MAX_BODY
            d = None
        if not isinstance(d, dict) or not isinstance(d.get("ahead_by"), int):
            return {"error": "GitHub: unexpected answer"}
        commits = [c for c in d.get("commits") or [] if isinstance(c, dict) and isinstance(c.get("sha"), str)]
        rows = []
        for c in reversed(commits[-MAX_COMMITS:]):  # GitHub lists them oldest first: newest first here
            info = c.get("commit") if isinstance(c.get("commit"), dict) else {}
            who = next((w for w in (info.get("committer"), info.get("author")) if isinstance(w, dict)), {})
            rows.append({"sha": c["sha"][:7], "title": first_line(info.get("message")), "date": str(who.get("date") or "")[:25]})
        return {"behind": max(0, d["ahead_by"]), "latest": commits[-1]["sha"] if commits else None, "commits": rows,
                "error": None}

    # ---------- API ----------
    def _hours(self):
        try:
            return max(0, int(self.hours()))
        except (TypeError, ValueError):
            return 0

    def status(self, refresh=False) -> dict:
        """GET /api/update: {enabled, available, behind, installed, latest, commits, changelog_url, compare_url, command,
        checked_at, error}. Checks GitHub when due (or forced, rate-limited), never raises."""
        try:
            return self._status(refresh)
        except Exception as e:  # noqa: BLE001  (the desk never fails because of this indicator)
            return {"enabled": False, "available": False, "behind": 0, "commits": [], "compare_url": None, "command": COMMAND,
                    "error": f"update check failed: {e!r}"}

    def _status(self, refresh):
        eng = read_engine(self.engine)
        hours = self._hours()
        repo, commit, branch = eng.get("repo"), eng.get("commit"), eng.get("branch")
        out = {"enabled": bool(hours and repo and commit and branch), "available": False, "behind": 0,
               "installed": eng.get("describe") or (commit or "")[:12] or None, "commit": (commit or "")[:12] or None,
               "latest": None, "commits": [], "compare_url": None, "command": COMMAND, "checked_at": None, "error": None,
               "changelog_url": f"https://github.com/{repo}/blob/{urllib.parse.quote(branch, safe='/')}/CHANGELOG.md"
               if repo and branch else None}
        if not out["enabled"]:
            if hours and not self.engine.exists():
                out["error"] = "engine.json missing (written by maestro engine --install)"
            elif hours:
                out["error"] = "installed version unknown: engine.json has no GitHub repository, commit or branch"
            return out
        key = [repo, commit, branch]
        with self.lock:
            c = self._load()
            now = self.clock()
            age = now - c["checked_at"] if c.get("key") == key and isinstance(c.get("checked_at"), (int, float)) else None
            wait = min(hours * 3600, ERROR_RETRY) if c.get("error") else hours * 3600
            if age is None or age < 0 or age >= wait or (refresh and age >= REFRESH_MIN):
                self.cache = c = {"key": key, "checked_at": now, **self._fetch(repo, commit, branch)}
                self._save()
        out.update(checked_at=c.get("checked_at"), error=c.get("error"), behind=c.get("behind") or 0,
                   latest=c.get("latest"), commits=c.get("commits") or [])
        out["available"] = not out["error"] and out["behind"] > 0
        if out["available"]:  # CHANGELOG.md holds the releases only: this page also shows the pending changelog.d/ entries
            out["compare_url"] = f"https://github.com/{repo}/compare/{commit}...{urllib.parse.quote(branch, safe='/')}"
        return out
