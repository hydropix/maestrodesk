"""Optional modules: discovery, manifest, activation, loading.

Pure module (stdlib only, no fcntl): importable on any OS and testable on its own.

A module is a folder holding a `module.json` manifest:
  {"id": "presence", "version": "1.0.0", "name": "...", "description": "...",
   "requires_engine": ">=0.1", "default_enabled": false,
   "web": "web.py",            # optional: register(api) called by the desk (web/modhost.py)
   "events": "events.py",      # optional: register(api) called by maestro-events (dispatch/events.py)
   "routes": [],                         # legacy paths the module may serve besides /api/m/<id>/... (none left)
   "static": ["tickets.css", "tickets.js"],  # optional: desk assets in <module>/static/, loaded in this order
   "events_atoms": ["director at", ...], # condition prefixes owned by the module (false while it is off)
   "docs": "README.md"}

Where modules are found (a later folder overrides an earlier module with the same id):
  1. the engine's `modules/` folder (`MAESTRO_MODULES_DIR`, default: next to `dispatch/`);
  2. `$MAESTRO_INSTANCE/modules` (private modules of one installation);
  3. extra folders in `MAESTRO_MODULES_PATH` (os.pathsep-separated; tests, development).

Which modules run: setting `modules` (settings.py: registry > MAESTRO_MODULES > instance config.json),
a list of tokens applied in order to each manifest's `default_enabled`:
  "id" or "+id" = on, "-id" = off, "all" / "none" = every discovered module on / off.
`MAESTRO_MODULES` takes the same tokens comma-separated, e.g. `presence,voice,-aside`.

`python3 modules.py` prints the discovered modules and their state.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from pathlib import Path
from typing import NamedTuple

ENGINE_VERSION = "0.1.0"
ID_RE = re.compile(r"[a-z][a-z0-9-]{0,39}")
MANIFEST = "module.json"
# Desk assets of a module (manifest `static`): plain file names in <module>/static/, served by the desk under
# /api/m/<id>/static/<name> (web/modhost.py); .js files run in the page, .css files style it
STATIC_RE = re.compile(r"[A-Za-z0-9_][\w.-]{0,79}\.(?:js|css)")
STATIC_TYPES = {"js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8"}


def _settings():
    """dispatch/settings.py, loaded once even when this file is loaded by path."""
    mod = sys.modules.get("settings")
    if mod is None:
        spec = importlib.util.spec_from_file_location("settings", Path(__file__).resolve().parent / "settings.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["settings"] = mod
        spec.loader.exec_module(mod)
    return mod


def instance_dir() -> Path:
    return _settings().instance_dir()


class Module(NamedTuple):
    id: str
    path: Path
    manifest: dict
    source: str      # engine | instance | path
    enabled: bool
    reason: str      # why it is on or off (default, setting, engine too old, invalid manifest)

    @property
    def version(self) -> str:
        return str(self.manifest.get("version") or "0")

    def entry(self, kind: str) -> Path | None:
        """File of an entry point (`web`, `events`), None if the module has none."""
        name = self.manifest.get(kind)
        if not isinstance(name, str) or not name:
            return None
        p = (self.path / name).resolve()
        return p if p.is_file() and self.path.resolve() in p.parents else None

    def assets(self) -> list[str]:
        """Names of the desk assets (manifest `static`) present in <module>/static/, in manifest order."""
        folder = self.path / "static"
        return [n for n in self.manifest.get("static", []) if (folder / n).is_file()]

    def public(self) -> dict:
        m = self.manifest
        return {"id": self.id, "version": self.version, "name": str(m.get("name") or self.id),
                "description": str(m.get("description") or ""), "source": self.source,
                "enabled": self.enabled, "reason": self.reason}


def search_path() -> list[tuple[Path, str]]:
    engine = Path(os.environ.get("MAESTRO_MODULES_DIR") or Path(__file__).resolve().parent.parent / "modules")
    out = [(engine.expanduser(), "engine"), (_settings().instance_dir() / "modules", "instance")]
    out += [(Path(p).expanduser(), "path") for p in os.environ.get("MAESTRO_MODULES_PATH", "").split(os.pathsep) if p]
    return out


def _version(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3]) or (0,)


def engine_ok(spec, engine: str = ENGINE_VERSION) -> bool:
    """`requires_engine`: ">=X.Y" (or a bare "X.Y", same meaning); empty = any engine."""
    spec = str(spec or "").strip()
    if not spec:
        return True
    m = re.fullmatch(r"(>=|>|==)?\s*(\d+(?:\.\d+){0,2})", spec)
    if not m:
        return False
    have, want = _version(engine), _version(m.group(2))
    n = max(len(have), len(want))
    have, want = have + (0,) * (n - len(have)), want + (0,) * (n - len(want))
    return {"==": have == want, ">": have > want}.get(m.group(1), have >= want)


def read_manifest(folder: Path) -> dict:
    """Parsed `module.json`; ValueError with a readable message if it is missing or invalid."""
    try:
        data = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except OSError as e:
        raise ValueError(f"{MANIFEST} unreadable: {e}")
    except ValueError as e:
        raise ValueError(f"{MANIFEST} is not valid JSON: {e}")
    if not isinstance(data, dict):
        raise ValueError(f"{MANIFEST}: object expected")
    mid = data.get("id")
    if not isinstance(mid, str) or not ID_RE.fullmatch(mid):
        raise ValueError(f"{MANIFEST}: id must match {ID_RE.pattern}")
    if mid != folder.name:
        raise ValueError(f"{MANIFEST}: id {mid!r} differs from its folder {folder.name!r}")
    for key in ("routes", "events_atoms"):
        val = data.get(key, [])
        if not isinstance(val, list) or not all(isinstance(x, str) and x for x in val):
            raise ValueError(f"{MANIFEST}: {key} must be a list of strings")
    if not all(r.startswith("/api/") for r in data.get("routes", [])):
        raise ValueError(f"{MANIFEST}: routes must start with /api/")
    assets = data.get("static", [])
    if not isinstance(assets, list) or not all(isinstance(x, str) and STATIC_RE.fullmatch(x) for x in assets):
        raise ValueError(f"{MANIFEST}: static must be a list of .js / .css file names (no folder)")
    return data


def wanted(cfg: dict | None = None) -> list[str]:
    """Tokens of the `modules` setting, normalised (lower case, no blanks)."""
    raw = _settings().get("modules", cfg)
    return [str(t).strip().lower() for t in raw if str(t).strip()]


def decide(mid: str, default: bool, tokens: list[str]) -> tuple[bool, str]:
    on, why = bool(default), "default " + ("on" if default else "off")
    for t in tokens:
        if t in ("all", "none"):
            on, why = t == "all", f"setting: {t}"
        elif t.lstrip("+-") == mid:
            on, why = not t.startswith("-"), f"setting: {t}"
    return on, why


def discover(cfg: dict | None = None) -> list[Module]:
    """Every module found, enabled or not, sorted by id. A broken manifest gives a disabled entry with its reason."""
    found: dict[str, Module] = {}
    tokens = wanted(cfg)
    for root, source in search_path():
        try:
            folders = sorted(p for p in root.iterdir() if p.is_dir() and (p / MANIFEST).exists())
        except OSError:
            continue
        for folder in folders:
            try:
                man = read_manifest(folder)
            except ValueError as e:
                found[folder.name] = Module(folder.name, folder, {}, source, False, str(e))
                continue
            on, why = decide(man["id"], bool(man.get("default_enabled")), tokens)
            if on and not engine_ok(man.get("requires_engine")):
                on, why = False, f"needs engine {man.get('requires_engine')} (this is {ENGINE_VERSION})"
            found[man["id"]] = Module(man["id"], folder, man, source, on, why)
    return [found[k] for k in sorted(found)]


def enabled(cfg: dict | None = None) -> list[Module]:
    return [m for m in discover(cfg) if m.enabled]


def is_enabled(mid: str, cfg: dict | None = None) -> bool:
    return any(m.id == mid for m in enabled(cfg))


def load(module: Module, kind: str):
    """Import the `kind` entry point of a module (fresh module object, named maestro_module_<id>_<kind>).
    The module folder is put on sys.path so the entry can import its own files."""
    path = module.entry(kind)
    if path is None:
        return None
    folder = str(module.path.resolve())
    if folder not in sys.path:
        sys.path.insert(0, folder)
    name = f"maestro_module_{module.id.replace('-', '_')}_{kind}"
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


if __name__ == "__main__":
    print(f"engine {ENGINE_VERSION}; search path:")
    for root, source in search_path():
        print(f"  {source:8} {root}")
    for m in discover():
        print(f"  {'on ' if m.enabled else 'off'} {m.id:24} {m.version:8} {m.source:8} ({m.reason})")
    sys.exit(0)
