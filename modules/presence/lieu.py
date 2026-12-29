"""Where the Director is writing from: place (home, studio, outside), machine and device (PC, phone), from each
active desk request — docs/modules.md#shipped-modules.

  - Access via Tailscale (IP 100.64/10): IP -> machine (`tailscale status --json`, name = alias in the registry
    ~/.dispatch/config.json); the machine's place (`lieux.json` -> `machines`, otherwise its `place`); machine
    with no fixed place (phone, laptop): its direct address as seen by Tailscale (`CurAddr`) — private
    address = same network as the homelab, hence its place; public address -> IP table.
  - Access via Cloudflare (request coming from the tunnel bridge, setting `cf_proxy`): `CF-Connecting-IP` ->
    public IP table; absent = "outside".
  - Device: phone if the Tailscale machine is Android / iOS or the User-Agent is mobile, otherwise PC.

Public IP table = learned IPs, kept with their date (they take priority) + `lieux.json` (fixed, extensible):
  - public address of the homelab (`Self.Addrs`) -> the homelab's place;
  - direct address (`CurAddr`) of PCs with a known place (e.g. the studio PC) -> their place; follows an IP change;
  - Cloudflare IP unknown to a PC active <= 5 min after Tailscale activity from a PC with a known place -> that place.
Move from a known place (home, studio) to the other one: believed only once seen there for `presence_move_minutes`
(_settle); until then the place shown is the previous one. A VPN that goes out through the other place looks like a move.
IPv6: compared by /64 prefix. Learned entry not seen for 30 days: forgotten.

Current state and learned table: ~/.dispatch/web/presence.json, fallback ~/.dispatch/files/presence.json
(same rule as the layout: write to the first writable one, read the most recent)."""
import ipaddress
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

LIEUX = {"maison": lambda: i18n.t("m_presence.lieu_maison"), "studio": lambda: i18n.t("m_presence.lieu_studio"),
         "exterieur": lambda: i18n.t("m_presence.lieu_exterieur")}  # identifier -> label (engine language)
TAILNET = ipaddress.ip_network("100.64.0.0/10")
try:
    import settings as _settings  # dispatch/settings.py (on sys.path when loaded by app.py)
    _CF = _settings.get("cf_proxy")
except ImportError:
    _CF = os.environ.get("MAESTRO_CF_PROXY", "")
CF_PROXY = ipaddress.ip_network(_CF) if _CF else None  # Cloudflare tunnel bridge (setting `cf_proxy`); None = no tunnel
KNOWN = ("maison", "studio")  # places a move is checked between; "exterieur" = no known place
MOVE_MINUTES = 15     # default of the setting `presence_move_minutes`
MOVE_SILENCE = 3600   # s: longer than that without being seen at the new place (or than the delay), its count starts again
ACTIVE = 120          # s since the last interaction with the page (X-Maestro-Active): "active" request
TS_CACHE = 60         # s of `tailscale status` cache
LEARN_WINDOW = 300    # s: a PC's Cloudflare IP is tied to the place of Tailscale activity that recent
LEARN_KEEP = 30 * 86400
MENTION_EVERY = 3600  # mention repeated at least once an hour, even without change
SAVE_EVERY = 60       # s between two writes when only the timestamp changes
MOBILE_UA = re.compile(r"Mobi|Android|iPhone|iPad|iPod", re.I)
PHONE_OS = ("android", "ios")


def move_delay():
    """Setting `presence_move_minutes`, in s (0 = a move is believed at once)."""
    try:
        return max(0.0, float(_settings.get("presence_move_minutes"))) * 60
    except (NameError, KeyError, TypeError, ValueError):  # settings.py absent, or older than this module
        return MOVE_MINUTES * 60


def _ip(s):
    try:
        return ipaddress.ip_address(str(s or "").strip().strip("[]"))
    except ValueError:
        return None


def ip_key(ip):
    """Table key: IPv4 as is, IPv6 reduced to its /64 prefix."""
    ip = _ip(ip) if not isinstance(ip, (ipaddress.IPv4Address, ipaddress.IPv6Address)) else ip
    if ip is None:
        return None
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def _host(endpoint):
    """"203.0.113.7:41641" / "[2001:db8::1]:41641" -> IP (or None)."""
    s = str(endpoint or "")
    m = re.fullmatch(r"\[([^\]]+)\]:\d+", s) or re.fullmatch(r"([^:]+):\d+", s)
    return _ip(m.group(1) if m else s)


def _public(ip):
    return ip is not None and ip.is_global and ip not in TAILNET


def lieu_of_place(place):
    p = str(place or "").lower()
    return next((k for k in KNOWN if k in p), None)


def tailscale_status():
    fake = os.environ.get("MAESTRO_TAILSCALE_STATUS")  # tests: JSON file in place of the command
    if fake:
        return json.loads(Path(fake).read_text())
    r = subprocess.run(["tailscale", "status", "--json"], capture_output=True, timeout=5)
    return json.loads(r.stdout) if r.returncode == 0 else {}


class Locator:
    def __init__(self, paths, conf_path, machines=None, ts_status=tailscale_status, clock=time.time, delay=move_delay):
        """paths: "primary:fallback" or list; conf_path: lieux.json; machines: function -> dispatch registry
        {name: {place...}}; ts_status: function -> `tailscale status --json` (dict); delay: function -> s before a move is believed."""
        if isinstance(paths, (str, os.PathLike)):
            paths = str(paths).split(":")
        self.paths = [Path(p) for p in paths if str(p)]
        self.conf_path = Path(conf_path)
        self.machines = machines or (lambda: {})
        self.ts_status, self.clock, self.delay = ts_status, clock, delay
        self.lock = threading.Lock()
        self._ts = (0, {})
        self.state = self._load()
        self._saved = 0

    # ---------- files ----------
    def _load(self):
        best = {}
        for p in self.paths:
            try:
                d = json.loads(p.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(d, dict) and (d.get("saved") or 0) > (best.get("saved") or 0):
                best = d
        best.setdefault("learned", {})
        return best

    def _save(self, force=False):
        now = self.clock()
        if not force and now - self._saved < SAVE_EVERY:
            return
        self.state["saved"] = now
        body = json.dumps(self.state, ensure_ascii=False, indent=1)
        for p in self.paths:
            tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(body)
                tmp.replace(p)
                self._saved = now
                return
            except OSError:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
        # no writable folder: the state stays in memory (lost on restart)

    def conf(self):
        try:
            d = json.loads(self.conf_path.read_text())
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    # ---------- Tailscale ----------
    def tailnet(self):
        """{ip 100.x: {name, os, cur}} + learning of public IPs; cached for TS_CACHE s."""
        now = self.clock()
        if now - self._ts[0] < TS_CACHE:
            return self._ts[1]
        try:
            st = self.ts_status() or {}
        except (OSError, ValueError, subprocess.SubprocessError):
            st = {}
        known = {n.lower() for n in (self.machines() or {})}
        peers = {}
        for p in (st.get("Peer") or {}).values():
            label = str(p.get("DNSName") or "").split(".")[0].lower() or str(p.get("HostName") or "").lower()
            host = str(p.get("HostName") or "").lower()
            name = label if label in known or host not in known else host
            for ip in p.get("TailscaleIPs") or []:
                peers[ip] = {"name": name, "os": str(p.get("OS") or "").lower(), "cur": p.get("CurAddr") or ""}
        conf = self.conf()
        home = conf.get("homelab")
        with self.lock:
            for ep in (st.get("Self") or {}).get("Addrs") or []:
                ip = _host(ep)
                if home in LIEUX and _public(ip):
                    self._learn(ip, home, "homelab")
            for info in {i["name"]: i for i in peers.values()}.values():
                lieu = self.machine_lieu(info["name"], conf)
                ip = _host(info["cur"])
                if lieu and _public(ip):
                    self._learn(ip, lieu, info["name"])
        self._ts = (now, peers)
        return peers

    def _learn(self, ip, lieu, src):
        k = ip_key(ip)
        cur = self.state["learned"].get(k)
        if not cur or cur.get("lieu") != lieu or self.clock() - cur.get("at", 0) > 3600:
            self.state["learned"][k] = {"lieu": lieu, "at": self.clock(), "from": src}
            self._save(force=not cur or cur.get("lieu") != lieu)

    def machine_lieu(self, name, conf=None):
        conf = self.conf() if conf is None else conf
        fixed = (conf.get("machines") or {}).get(name)
        if fixed in LIEUX:
            return fixed
        return lieu_of_place(((self.machines() or {}).get(name) or {}).get("place"))

    def ip_lieu(self, ip, conf=None):
        """Place of a public IP: learned (<= 30 days), then fixed table (IP or CIDR network); None if unknown."""
        ip = _ip(ip)
        if ip is None:
            return None
        e = self.state["learned"].get(ip_key(ip))
        if e and self.clock() - e.get("at", 0) <= LEARN_KEEP:
            return e["lieu"]  # learned and recently seen: more reliable than the fixed table (IP reassigned)
        conf = self.conf() if conf is None else conf
        for k, lieu in (conf.get("ips") or {}).items():
            try:
                if lieu in LIEUX and ip in ipaddress.ip_network(k, strict=False):
                    return lieu
            except ValueError:
                continue
        return None

    # ---------- classification ----------
    def classify(self, client_ip, headers, learn=True):
        """-> {via, lieu, machine, appareil, ip?} or None (local request, not classified). learn=False: a request that is
        not a sign of activity; an unknown Cloudflare IP is not tied to a place (_correlate)."""
        ip = _ip(client_ip)
        if ip is None:
            return None
        ua = str(headers.get("User-Agent") or "")
        appareil = "telephone" if MOBILE_UA.search(ua) else "pc"
        conf = self.conf()
        if ip in TAILNET:
            peer = self.tailnet().get(str(ip))
            if not peer:
                return None  # the homelab itself (maestro-events...) or unknown machine
            if peer["os"] in PHONE_OS:
                appareil = "telephone"
            lieu = self.machine_lieu(peer["name"], conf) if appareil == "pc" else None
            if not lieu:
                cur = _host(peer["cur"])
                if cur is not None and cur.is_private:
                    lieu = conf.get("homelab") if conf.get("homelab") in LIEUX else None  # same network as the homelab
                elif _public(cur):
                    lieu = self.ip_lieu(cur, conf)
                lieu = lieu or "exterieur"
            return {"via": "tailscale", "lieu": lieu, "machine": peer["name"], "appareil": appareil}
        if CF_PROXY is not None and ip in CF_PROXY:
            pub = _ip(headers.get("CF-Connecting-IP"))
            if pub is None:
                return None
            lieu = self.ip_lieu(pub, conf)
            if learn and not lieu and appareil == "pc":
                lieu = self._correlate(pub)
            return {"via": "cloudflare", "lieu": lieu or "exterieur", "machine": None, "appareil": appareil,
                    "ip": str(pub)}
        return None

    def _correlate(self, pub):
        """Cloudflare IP unknown for a PC: if a PC with a known place was active via Tailscale
        <= LEARN_WINDOW s ago, we are on site (the Director does not change place within 5 min) -> IP learned."""
        cur = self.state.get("current") or {}
        # Place of that PC as classified: during a move not believed yet, `current` still says the previous one
        lieu = (self.state.get("place") or {}).get("raw") or cur.get("lieu")
        if cur.get("via") == "tailscale" and cur.get("appareil") == "pc" and lieu in KNOWN \
                and self.clock() - cur.get("at", 0) <= LEARN_WINDOW:
            with self.lock:
                self._learn(pub, lieu, i18n.t("m_presence.correlation", cur.get('machine')))
            return lieu
        return None

    def _settle(self, lieu, now):
        """Place to show for a request classified at `lieu` (lock held); state["place"] = {known, raw, to, since, last}.
        First known place, same place, outside: at once. The other known place: the place shown does not change until it has
        been seen for `delay` s, without the known place in between nor a silence longer than MOVE_SILENCE; being seen at the
        known place cancels the move. Seen outside: shown, but neither confirms nor cancels a move."""
        shown = (self.state.get("current") or {}).get("lieu")
        place = dict(self.state.get("place") or {"known": shown if shown in KNOWN else None})  # state of before this delay
        known, delay = place.get("known"), self.delay()
        place["raw"] = lieu
        if lieu in KNOWN and (known not in KNOWN or known == lieu or delay <= 0):
            place = {"known": lieu, "raw": lieu}
        elif lieu in KNOWN:
            since, last = place.get("since"), place.get("last")
            if place.get("to") != lieu or since is None or last is None or not 0 <= now - last <= max(MOVE_SILENCE, delay):
                since = now
            if now - since >= delay:
                place = {"known": lieu, "raw": lieu}
            else:
                place.update(to=lieu, since=since, last=now)
                lieu = shown or known
        self.state["place"] = place
        return lieu

    def observe(self, client_ip, headers, active=True):
        """Classify the request and update the current state if it is active. -> classification, with the place believed
        (_settle), or None."""
        if not active:
            return None
        where = self.classify(client_ip, headers)
        if not where:
            return None
        now = self.clock()
        with self.lock:
            prev = self.state.get("current") or {}
            was = self.state.get("place") or {}
            where = {**where, "lieu": self._settle(where["lieu"], now)}
            place = self.state["place"]
            changed = any(prev.get(k) != where.get(k) for k in ("lieu", "machine", "appareil", "via")) \
                or any(was.get(k) != place.get(k) for k in ("known", "to", "since"))
            self.state["current"] = {**{k: v for k, v in where.items() if k != "ip"}, "at": now}
            self._save(force=changed)
        return where

    def mention(self, where):
        """Mention to add to the Director's message ("(depuis : PC pc-home)"), or "" if nothing has changed
        since the last mention and it is less than an hour old."""
        if not where:
            return ""
        key = [where.get("lieu"), where.get("machine"), where.get("appareil")]
        now = self.clock()
        with self.lock:
            last = self.state.get("mentioned") or {}
            if last.get("key") == key and now - last.get("at", 0) < MENTION_EVERY:
                return ""
            self.state["mentioned"] = {"key": key, "at": now}
            self._save(force=True)
        return i18n.marker("where", describe(where, self.conf()))  # « (depuis : …) » / « (from: …) »

    def unmention(self):
        with self.lock:
            self.state.pop("mentioned", None)

    def current(self):
        """Current state for /api/presence: {lieu, machine, appareil, via, at, age} or None."""
        cur = self.state.get("current")
        if not cur:
            return None
        return {**cur, "age": round(self.clock() - cur.get("at", 0), 1)}


def describe(where, conf=None):
    """Examples: "PC studio", "pc-home, studio", "téléphone, extérieur", "PC, maison"."""
    lieu = LIEUX[where["lieu"]]() if where.get("lieu") in LIEUX else where.get("lieu") or "?"
    label = ((conf or {}).get("labels") or {}).get(where.get("machine") or "")
    if where.get("appareil") == "pc" and label:
        return label if lieu in label.lower() or str(where.get("lieu")) in label.lower() else f"{label}, {lieu}"
    return f"{i18n.t('m_presence.telephone') if where.get('appareil') == 'telephone' else 'PC'}, {lieu}"
