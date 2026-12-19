"""Files produced by the tasks (screenshots, PDFs, exports...): spotted in the report,
copied from the task's PC (local machine: read in place, no copy), local cache on the host.

Security: only paths cited in the task report are copied, designated by their
index (never a path coming from the browser), from the task's machine, below MAX_SIZE.
Remote commands never receive the path in clear: PowerShell encoded in base64
(-EncodedCommand) for the examination, SFTP protocol (scp -s, no remote shell) for the copy.
"""
import base64
import logging
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
import uuid
import urllib.parse
from pathlib import Path
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

MAX_SIZE = 500 * 1024 * 1024
MAX_FILES = 20
CACHE_DAYS = 7
CACHE_QUOTA = 3 * 1024 * 1024 * 1024
KEEP_DIR = "boxfiles"  # subfolder of the Director's box copies (web/boxes.py Keep): never purged by clean()
MODULES_DIR = "modules"  # data of the optional modules (files/modules/<id>, web/modhost.py): never purged nor served
KEEP_DIRS = {KEEP_DIR, MODULES_DIR}  # a module adds its own legacy folder with api.keep_dir
COPY_TIMEOUT = 1800  # scp of a file up to MAX_SIZE (500 MB at ~1 MB/s over a relayed tailnet: ~8 min)
COPY_TRIES = 2  # a failed scp is tried once more
COPY_RETRY_DELAY = 1  # seconds
MAX_COPIES = 3  # simultaneous scp per machine
FAIL_TTL = 60  # a failed copy is not retried before 60 s (thumbnails shown again)
SSH_OPTS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "UpdateHostKeys=no",
            "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2"]

IMAGES = {"png", "jpg", "jpeg", "gif", "webp", "bmp"}
# Shown in the browser; everything else (HTML, SVG included) is downloaded
INLINE = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
          "gif": "image/gif", "webp": "image/webp", "bmp": "image/bmp", "txt": "text/plain; charset=utf-8",
          "log": "text/plain; charset=utf-8", "mp4": "video/mp4", "webm": "video/webm",
          "mov": "video/quicktime", "wav": "audio/wav", "mp3": "audio/mpeg", "ogg": "audio/ogg", "oga": "audio/ogg",
          "opus": "audio/ogg", "flac": "audio/flac", "m4a": "audio/mp4"}
# Sounds: inline player in the attachment (shared player, app.js AUDIO_EXT) and in the window, served by ranges (byte_range)
AUDIOS = {"wav", "mp3", "ogg", "oga", "opus", "flac", "m4a"}
# Videos: thumbnail in the thread (thumb), player in the viewer and the window (app.js VIDEO_EXT), served by ranges (byte_range)
VIDEOS = {"mp4", "webm", "mov"}
FILE_CSP = "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'self'"
# PDF: Chrome's built-in viewer does not display under "default-src 'none'" (inherited
# object-src); we only keep the ban on being displayed in a page of another site.
PDF_CSP = "frame-ancestors 'self'"
# HTML boards previewed in the desk (GET /api/file?...&view=1, "To decide" visuals): rendered only inside a CSP sandbox
# without allow-scripts / allow-same-origin = opaque origin, no script, no cookie, no request but images/fonts inline
HTML_VIEW = {"html", "htm"}
HTML_VIEW_CSP = ("sandbox; default-src 'none'; img-src 'self' data: blob:; media-src 'self' data:; "
                 "style-src 'unsafe-inline'; font-src data:; frame-ancestors 'self'")

# "FICHIER: C:\...\x.pdf" / "FILE: ..." (i18n.MARKERS: FICHIER in any case, FILE in capitals), possibly as a
# bullet, in bold or between backticks
DECLARED = re.compile(r"^[ \t>*•-]*\**" + i18n.alt("file", word=True) + r"\**[ \t]*:\**[ \t]*(.+?)[ \t]*$", re.M)
# "OUVRIR: <path>" / "OPEN: <path>" (capitals only) in a Producer message: same file as a FICHIER: line, and the
# desk opens it once by itself, whatever its format (app.js autoDocs; docs/desk-tools.md#showing-a-file)
OPENED = re.compile(r"^[ \t>*•-]*\**" + i18n.alt("open", word=True) + r"\**[ \t]*:\**[ \t]*(.+?)[ \t]*$", re.M)
# Screenshots and PDFs already cited: between backticks (spaces allowed) or bare (no space)
CITED_EXT = r"(?:png|jpe?g|gif|webp|bmp|pdf)"
CITED = re.compile(r"`([A-Za-z]:[\\/][^`\n]*?\." + CITED_EXT + r")`"
                   r"|(?<![\w`])([A-Za-z]:[\\/][^\s`'\"<>|*?]*?\." + CITED_EXT + r")(?![\w.])", re.I)
# size suffix "(23,7 Mo)" / "(1.2 GB)" written after the path of a FILE: line (not part of a real file name)
SIZE_SUFFIX = re.compile(r"\s+\(\s*\d+(?:[.,]\d+)?\s*(?:[KMGT]i?[oB]|[oB])\s*\)\s*$", re.I)
log = logging.getLogger("maestro.files")
BAD_CHARS = re.compile(r"[\x00-\x1f\"*?<>|\[\]‘’‚‛`]")


def clean_path(raw):
    """Normalized absolute path, or None if it is not acceptable."""
    p = raw.strip().strip("`'\"").strip()
    p = SIZE_SUFFIX.sub("", p).strip().strip("`'\"").strip()
    p = re.sub(r"[.,;)]+$", "", p)
    if not p or len(p) > 400 or BAD_CHARS.search(p):
        return None
    if re.fullmatch(r"[A-Za-z]:[\\/].*", p):
        p = p.replace("/", "\\")
        parts = p.split("\\")
        if any(part in ("", ".", "..") for part in parts[1:]) or ":" in p[2:]:
            return None
        return p
    if p.startswith("/") and not p.startswith("//"):
        if "\\" in p or any(part in (".", "..") for part in p.split("/")[1:]):
            return None
        return p
    return None


def extract(text, opens=False):
    """Files cited in a report: [{n, path, name, ext, kind}]. Stable order. opens=True (Producer messages only): the
    OUVRIR: / OPEN: lines count too, their entries with open: True (worker reports: ignored, indexes unchanged)."""
    found, seen, opened = [], set(), set()

    def add(raw):
        p = clean_path(raw)
        if p and p.lower() not in seen and len(found) < MAX_FILES:
            seen.add(p.lower())
            found.append(p)

    text = text or ""
    for m in DECLARED.finditer(text):
        add(m.group(1))
    for m in OPENED.finditer(text) if opens else ():
        if p := clean_path(m.group(1)):
            opened.add(p.lower())
        add(m.group(1))
    for m in CITED.finditer(text):
        add(m.group(1) or m.group(2))
    res = []
    for n, p in enumerate(found):
        name = re.split(r"[\\/]", p)[-1]
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        kind = "image" if ext in IMAGES else "pdf" if ext == "pdf" else "other"
        res.append({"n": n, "path": p, "name": name, "ext": ext, "kind": kind, **({"open": True} if p.lower() in opened else {})})
    return res


# ---------- files written by Maestro on the homelab ----------
# FICHIER: line of a Maestro message to ~/.dispatch/files/...: read in place, read-only, designated by
# "h:<relative path>" (never by free path); document types only, never KEEP_DIRS (OpenProject session...)
HOME_EXT = IMAGES | {"md", "markdown", "txt", "log", "csv", "tsv", "pdf", "mp4", "webm", "mov", "diff", "patch"} | AUDIOS
HOME_REL = re.compile(r"[\w][\w.-]{0,120}(?:/[\w][\w.-]{0,120}){0,4}")


def home_rel(path, root):
    """Cited absolute path -> "h:<relative>" if it designates a document under root, otherwise None (no disk access)."""
    prefix = Path(root).as_posix().rstrip("/") + "/"
    p = str(path or "")
    if not p.startswith(prefix):
        return None
    rel = p[len(prefix):]
    parts = rel.split("/")
    if not HOME_REL.fullmatch(rel) or ".." in rel or parts[0] in KEEP_DIRS:
        return None
    ext = rel.rsplit(".", 1)[-1].lower() if "." in parts[-1] else ""
    return "h:" + rel if ext in HOME_EXT else None


def home_entry(rel, root):
    name = rel[2:].rsplit("/", 1)[-1]
    ext = name.rsplit(".", 1)[-1].lower()
    return {"rel": rel, "path": (Path(root) / rel[2:]).as_posix(), "name": name, "ext": ext,
            "kind": "image" if ext in IMAGES else "pdf" if ext == "pdf" else "other", "inline": ext in INLINE}


def home_local(rel, root):
    """(Path, entry) of the file "h:<relative>" under root, or FileError (outgoing symbolic link included)."""
    root = Path(root)
    if not rel.startswith("h:") or home_rel(root.as_posix().rstrip("/") + "/" + rel[2:], root) != rel:
        raise FileError(400, i18n.t("srv.nom_de_fichier_invalide"))
    p = root / rel[2:]
    try:
        real, base = p.resolve(strict=True), root.resolve(strict=True)
    except OSError:
        raise FileError(404, i18n.t("srv.fichier_introuvable_sur_le_homelab_suppr"))
    if not real.is_relative_to(base) or not real.is_file():
        raise FileError(404, i18n.t("srv.fichier_introuvable_sur_le_homelab_suppr"))
    if real.stat().st_size > MAX_SIZE:
        raise FileError(413, i18n.t("srv.fichier_trop_gros_max_mo", MAX_SIZE // 1024 // 1024))
    return real, home_entry(rel, root)


# ---------- copie ----------

class FileError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def _ps_encoded(script):
    return base64.b64encode(script.encode("utf-16-le")).decode()


def probe_command(machine, path):
    """ssh command that writes "SIZE <bytes>", "DIR" or "MISSING"."""
    shell = machine.get("shell", "posix")
    if shell in ("cmd", "powershell"):
        lit = "'" + path.replace("'", "''") + "'"
        script = ("$ErrorActionPreference='Stop'; try { $i = Get-Item -LiteralPath " + lit + " -Force; "
                  "if ($i.PSIsContainer) { 'DIR' } else { 'SIZE ' + $i.Length } } catch { 'MISSING' }")
        remote = "powershell -NoProfile -NonInteractive -EncodedCommand " + _ps_encoded(script)
    else:
        q = shlex.quote(path)
        remote = f"if [ -d {q} ]; then echo DIR; elif [ -f {q} ]; then echo SIZE $(stat -c %s -- {q}); else echo MISSING; fi"
    return ["ssh", *SSH_OPTS, machine["host"], remote]


def copy_command(machine, path, dest):
    """scp in SFTP mode: the path is interpreted by no remote shell.
    Windows: /C:/... (a path without a leading / would be attached to the current folder)."""
    remote = "/" + path.replace("\\", "/") if machine.get("shell") in ("cmd", "powershell") else path
    return ["scp", "-s", "-q", *SSH_OPTS, "--", f"{machine['host']}:{remote}", str(dest)]


def _run(cmd, timeout):
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise FileError(504, i18n.t("srv.delai_depasse_la_machine_ne_repond"))
    except OSError as e:
        raise FileError(500, i18n.t("srv.commande_impossible", e))


def _unreachable(stderr):
    s = stderr.decode("utf-8", "replace")
    log.warning("ssh/scp failed, stderr: %s", s.strip()[-1000:] or "(empty)")
    if re.search(r"timed out|No route|Connection refused|Could not resolve|unreachable|Connection closed", s, re.I):
        return FileError(503, i18n.t("srv.machine_injoignable_eteinte_ou_en_veille"))
    return FileError(502, (i18n.t("srv.echec_ssh") + " ") + s.strip()[-300:])


def fetch_remote(machine, path, dest, run=_run, name=""):
    """Copies a PC's file (SSH) into dest (via dest.part). Raises FileError."""
    if machine.get("shell", "posix") == "posix" and not path.startswith("/"):
        raise FileError(400, i18n.t("srv.chemin_windows_cite_pour_une_machine"))
    if machine.get("shell") in ("cmd", "powershell") and path.startswith("/"):
        raise FileError(400, i18n.t("srv.chemin_linux_cite_pour_une_machine"))
    r = run(probe_command(machine, path), 40)
    if r.returncode != 0:  # one more attempt before failing
        log.warning("ssh probe failed (code %s), trying again: %s", r.returncode,
                    r.stderr.decode("utf-8", "replace").strip()[-500:])
        r = run(probe_command(machine, path), 40)
    if r.returncode != 0:
        raise _unreachable(r.stderr)
    out = r.stdout.decode("utf-8", "replace").strip().splitlines()
    last = out[-1].strip() if out else ""
    if last == "MISSING":
        raise FileError(404, i18n.t("srv.fichier_introuvable_sur_supprime_ou_depl", name or i18n.t("ui.la_machine")))
    if last == "DIR":
        raise FileError(400, i18n.t("srv.c_est_un_dossier_pas_un"))
    m = re.fullmatch(r"SIZE (\d+)", last)
    if not m:
        raise FileError(502, i18n.t("srv.reponse_inattendue_de_la_machine"))
    if int(m.group(1)) > MAX_SIZE:
        raise FileError(413, i18n.t("srv.fichier_trop_gros_mo_max_mo", format(int(m.group(1)) / 2**20, '.0f'), MAX_SIZE // 2**20))
    # One temporary file per copy, renamed atomically; a failure removes only this file, never the shared folder.
    part = dest.with_name(f"{dest.name}.{uuid.uuid4().hex[:8]}.part")
    for attempt in range(COPY_TRIES):
        dest.parent.mkdir(parents=True, exist_ok=True)
        r = run(copy_command(machine, path, part), COPY_TIMEOUT)
        if r.returncode == 0:
            break
        part.unlink(missing_ok=True)
        if attempt + 1 == COPY_TRIES:
            raise _unreachable(r.stderr)
        log.warning("scp failed (code %s), trying again", r.returncode)
        time.sleep(COPY_RETRY_DELAY)
    if not part.exists():
        raise FileError(502, i18n.t("srv.copie_incomplete"))
    if part.stat().st_size > MAX_SIZE:
        part.unlink(missing_ok=True)
        raise FileError(413, i18n.t("srv.fichier_trop_gros"))
    os.replace(part, dest)


PUSH_TIMEOUT = 60  # push of the Director's attachments: synchronous request, a reverse proxy cuts at about 100 s
PJ_DIR = "pj-{day}"  # under the PC's .dispatch/outputs: purged like a task's deliverables (hygiene_win.ps1)


def push_files(machine, items, local_root, run=_run):
    """Director's attachments (host files of uploads/<day>/<name>, already validated) copied to a worker's PC, in
    <.dispatch/outputs>/pj-<day>/<name> (docs/attachments.md). items = [(Path, day, name)].
    Returns [(path on the PC, its folder)] in the order of items. Local machine: plain copy under local_root.
    Remote: one ssh that creates the folders and prints their absolute path (PowerShell -EncodedCommand on
    Windows), then one scp -s (SFTP, no remote shell) per folder. Raises FileError."""
    days = list(dict.fromkeys(day for _, day, _ in items))
    if not days:
        return []
    if any(not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) for d in days):
        raise FileError(400, i18n.t("srv.nom_de_piece_jointe_invalide"))
    if machine.get("transport") == "local":
        res = []
        for src, day, name in items:
            folder = Path(local_root) / PJ_DIR.format(day=day)
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, folder / name)
            res.append(((folder / name).as_posix(), folder.as_posix()))
        return res
    win = machine.get("shell", "posix") in ("cmd", "powershell")
    names = [PJ_DIR.format(day=d) for d in days]
    if win:
        script = ("$ErrorActionPreference='Stop'; foreach ($n in @(" + ",".join(f"'{n}'" for n in names) + ")) { "
                  "(New-Item -ItemType Directory -Force -Path (Join-Path $env:USERPROFILE ('.dispatch\\outputs\\' + $n))).FullName }")
        remote = "powershell -NoProfile -NonInteractive -EncodedCommand " + _ps_encoded(script)
    else:
        remote = "".join(f'mkdir -p "$HOME/.dispatch/outputs/{n}" && (cd "$HOME/.dispatch/outputs/{n}" && pwd) && ' for n in names) + "true"
    r = run(["ssh", *SSH_OPTS, machine["host"], remote], 30)
    if r.returncode != 0:
        raise _unreachable(r.stderr)
    out = [x.strip() for x in r.stdout.decode("utf-8", "replace").splitlines() if x.strip()][-len(names):]
    if len(out) != len(names) or any(not x.endswith(n) for x, n in zip(out, names)):
        raise FileError(502, i18n.t("srv.reponse_inattendue_de_la_machine"))
    folders = dict(zip(days, out))
    for day in days:
        srcs = [str(src) for src, d, _ in items if d == day]
        dest = ("/" + folders[day].replace("\\", "/") if win else folders[day]) + "/"
        r = run(["scp", "-s", "-q", *SSH_OPTS, "--", *srcs, f"{machine['host']}:{dest}"], PUSH_TIMEOUT)
        if r.returncode != 0:
            raise _unreachable(r.stderr)
    sep = "\\" if win else "/"
    return [(folders[day] + sep + name, folders[day]) for _, day, name in items]


def local_file(path, cached, name=""):
    """File of a task of the local machine (host), read in place, without a copy.
    Fallback: copy made before this change (cache), if the file has disappeared since."""
    name = name or "homelab"
    src = Path(path)
    if not path.startswith("/"):
        raise FileError(400, i18n.t("srv.chemin_windows_cite_pour_une_machine"))
    try:
        if src.is_dir():
            raise FileError(400, i18n.t("srv.c_est_un_dossier_pas_un"))
        if src.is_file():
            if src.stat().st_size > MAX_SIZE:
                raise FileError(413, i18n.t("srv.fichier_trop_gros_mo", MAX_SIZE // 2**20))
            with src.open("rb"):  # lisible ? (ProtectHome, droits)
                pass
            return src
    except PermissionError:
        raise FileError(403, i18n.t("srv.fichier_illisible_par_le_bureau_sur", name))
    if cached.is_file():
        return cached
    if path == "/tmp" or path.startswith(("/tmp/", "/var/tmp/")):
        # maestro-web runs with PrivateTmp=yes: its /tmp is not the tasks' one
        raise FileError(404, i18n.t("srv.fichier_introuvable_sur_il_est_dans", name))
    raise FileError(404, i18n.t("srv.fichier_introuvable_sur_supprime_ou_depl", name))


class Cache:
    def __init__(self, root):
        self.root = Path(root)
        self.lock = threading.Lock()
        self.locks = {}
        self.fails = {}  # (task, n) -> (temps, FileError)
        self.last_clean = 0
        self.slots = {}  # host -> Semaphore(MAX_COPIES)

    def _key_lock(self, key):
        with self.lock:
            return self.locks.setdefault(key, threading.Lock())

    def get(self, task_id, n, entry, machine, run=_run, name=""):
        """Local path of the task's file n: read in place (local machine) or copied (PC)."""
        key = (task_id, n)
        with self._key_lock(key):
            safe = re.sub(r"[^\w.-]", "_", entry["name"])[-120:] or "file"
            dest = self.root / task_id / f"{n}-{safe}"
            if machine.get("transport") == "local":
                return local_file(entry["path"], dest, name)
            if dest.is_file():
                os.utime(dest)
                return dest
            fail = self.fails.get(key)
            if fail and time.time() - fail[0] < FAIL_TTL:
                raise fail[1]
            self.clean()
            dest.parent.mkdir(parents=True, exist_ok=True)
            with self.lock:
                slot = self.slots.setdefault(machine.get("host"), threading.Semaphore(MAX_COPIES))
            try:
                with slot:
                    fetch_remote(machine, entry["path"], dest, run, name)
            except FileError as e:
                self.fails[key] = (time.time(), e)  # the shared folder is never removed here
                raise
            except OSError as e:
                err = FileError(500, f"cache inaccessible : {e}")
                self.fails[key] = (time.time(), err)
                raise err
            self.fails.pop(key, None)
            return dest

    def clean(self, force=False):  # KEEP_DIRS (box copies, ticket state) never purged
        """Deletes what has not been used for CACHE_DAYS, then the oldest beyond the quota."""
        now = time.time()
        if not force and now - self.last_clean < 600 or not self.root.is_dir():
            return
        self.last_clean = now
        files = []
        for f in self.root.glob("*/*"):
            if f.parent.name in KEEP_DIRS:
                continue
            try:
                st = f.stat()
            except OSError:
                continue
            if now - st.st_mtime > CACHE_DAYS * 86400 or (f.name.endswith(".part") and now - st.st_mtime > 3600):
                f.unlink(missing_ok=True)
            else:
                files.append((st.st_mtime, st.st_size, f))
        total = sum(s for _, s, _ in files)
        for _, size, f in sorted(files):
            if total <= CACHE_QUOTA:
                break
            f.unlink(missing_ok=True)
            total -= size
        for d in self.root.iterdir():
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()


# ---------- video thumbnails ----------
# Middle image of the video, JPEG ~480 px, stored next to the copies: <cache>/<task>/thumb-<n>.jpg (purged with them).
# ffmpeg (MAESTRO_FFMPEG, otherwise PATH) if present; otherwise the browser extracts it itself (canvas) and sends it (put_thumb).
THUMB_MAX = 512 * 1024
THUMB_W = 480
DURATION = re.compile(r"Duration:\s*(\d+):(\d\d):(\d\d(?:\.\d+)?)")


def thumb_path(root, task_id, n):
    return Path(root) / task_id / f"thumb-{int(n)}.jpg"


def ffmpeg_bin():
    exe = os.environ.get("MAESTRO_FFMPEG") or shutil.which("ffmpeg")
    return exe if exe and os.access(exe, os.X_OK) else None


def make_thumb(src, dest, run=_run):
    """Middle image of src -> dest (JPEG). FileError(404) without ffmpeg, (422) if the video is unreadable."""
    exe = ffmpeg_bin()
    if not exe:
        raise FileError(404, i18n.t("srv.pas_de_ffmpeg_sur_le_homelab"))
    probe = run([exe, "-hide_banner", "-nostdin", "-i", str(src)], 20)
    m = DURATION.search((probe.stderr or b"").decode("utf-8", "replace"))
    mid = (int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))) / 2 if m else 0
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part.jpg")
    # middle, otherwise first image (unknown duration or truncated end), otherwise without -ss: a still image (screenshot of a
    # ticket) outputs nothing with -ss, even 0
    for at in dict.fromkeys((mid, 0, None)):
        seek = ["-ss", f"{at:.3f}"] if at is not None else []
        r = run([exe, "-hide_banner", "-nostdin", "-loglevel", "error", *seek, "-i", str(src), "-frames:v", "1",
                 "-vf", f"scale='min({THUMB_W},iw)':-2", "-q:v", "4", "-y", str(part)], 30)
        if r.returncode == 0 and part.is_file() and part.stat().st_size > 0:
            part.replace(dest)
            return dest
    part.unlink(missing_ok=True)
    raise FileError(422, i18n.t("srv.vignette_impossible_video_illisible_par_"))


def put_thumb(dest, data):
    """Thumbnail extracted by the browser: JPEG only, <= THUMB_MAX."""
    if not data or len(data) > THUMB_MAX or not data.startswith(b"\xff\xd8\xff"):
        raise FileError(400, i18n.t("srv.vignette_invalide_jpeg_ko_attendu"))
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part.jpg")
    part.write_bytes(data)
    part.replace(dest)
    return dest


RANGE_MAX = 2 * 1024 * 1024


def etag(st):
    """ETag of a served file (size + date in ns, strong: usable in If-Range): changes when it is replaced."""
    return f'"{st.st_size:x}-{st.st_mtime_ns:x}"'


def byte_range(header, size, cap=RANGE_MAX):
    """Range header -> (start, end) inclusive, None (whole file) or "bad" (416).
    A single range "bytes=a-b", "a-" or "-n"; several ranges or unknown syntax: whole file.
    Range reduced to cap bytes (the browser asks for the rest): a paused player (preload metadata) does not keep
    a connection blocked on a half-read send, which would exhaust the page's 6 HTTP/1.1 connections."""
    m = re.fullmatch(r"\s*bytes=(\d*)-(\d*)\s*", header or "")
    if not m or not (m.group(1) or m.group(2)):
        return None
    if not m.group(1):  # n derniers octets
        n = int(m.group(2))
        if n == 0 or size == 0:
            return "bad"
        return max(0, size - n, size - cap), size - 1
    start = int(m.group(1))
    end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
    if start >= size or (m.group(2) and int(m.group(2)) < start):
        return "bad"
    return start, min(end, start + cap - 1)


def headers_for(entry, view=False):
    """Safe (Content-Type, Content-Disposition): HTML, SVG and unknown types are downloaded.
    view=True: an HTML board shown inline (the caller sends HTML_VIEW_CSP, never the desk's origin rights)."""
    name = entry["name"]
    ctype = "text/html; charset=utf-8" if view and entry["ext"] in HTML_VIEW else INLINE.get(entry["ext"])
    disp = "inline" if ctype else "attachment"
    if not ctype:
        ctype = "application/octet-stream"
    ascii_name = re.sub(r"[^\w.-]", "_", name.encode("ascii", "replace").decode())[:150] or "file"
    disp += f'; filename="{ascii_name}"; filename*=UTF-8\'\'{urllib.parse.quote(name, safe="")}'
    return ctype, disp


def public(entries):
    """What the browser receives (the path is shown, never sent back to the server)."""
    return [{**e, "inline": e["ext"] in INLINE} for e in entries]

