"""Files produced by the tasks (screenshots, PDFs, exports...): spotted in the report,
copied from the task's PC (local machine: read in place, no copy), local cache on the host.

Security: only paths cited in the task report are copied, designated by their
index (never a path coming from the browser), from the task's machine, below MAX_SIZE.
Remote commands never receive the path in clear: PowerShell encoded in base64
(-EncodedCommand) for the examination, SFTP protocol (scp -s, no remote shell) for the copy.
A file in a folder of keys or credentials is refused, by the path cited and by its real path once the links are
resolved (dispatch/guard.py, docs/guards.md); the real path is the one copied or served.
"""
import base64
import binascii
import logging
import os
import re
import shlex
import shutil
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
import guard  # noqa: E402  (dispatch/guard.py: secret places, never served)
import filepaths  # noqa: E402  (dispatch/filepaths.py: FILE: lines, rule shared with task_result)
import pushfiles  # noqa: E402  (dispatch/pushfiles.py: attachments copied to a PC, shared with run_task)

MAX_SIZE = filepaths.MAX_SIZE
MAX_FILES = filepaths.MAX_FILES
CACHE_DAYS = 7
CACHE_QUOTA = 3 * 1024 * 1024 * 1024
KEEP_DIR = "boxfiles"  # subfolder of the Director's box copies (web/boxes.py Keep): never served
MODULES_DIR = "modules"  # data of the optional modules (files/modules/<id>, web/modhost.py): never served
TASK_DIR = re.compile(r"\d{4}-\d{6}-[0-9a-f]{4}")  # core.new_task_id: the only folders that are a cache, purged by clean()
KEEP_DIRS = {KEEP_DIR, MODULES_DIR}  # a module adds its own legacy folder with api.keep_dir
COPY_TIMEOUT = 1800  # scp of a file up to MAX_SIZE (500 MB at ~1 MB/s over a relayed tailnet: ~8 min)
COPY_TRIES = 2  # a failed scp is tried once more
COPY_RETRY_DELAY = 1  # seconds
MAX_COPIES = 3  # simultaneous scp per machine
FAIL_TTL = 60  # a failed copy is not retried before 60 s (thumbnails shown again)
SSH_OPTS = pushfiles.SSH_OPTS

IMAGES = {"png", "jpg", "jpeg", "gif", "webp", "bmp"}
# Shown in the browser; everything else (HTML, SVG included) is downloaded
INLINE = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
          "gif": "image/gif", "webp": "image/webp", "bmp": "image/bmp", "txt": "text/plain; charset=utf-8",
          "log": "text/plain; charset=utf-8", "mp4": "video/mp4", "webm": "video/webm",
          "mov": "video/quicktime", "wav": "audio/wav", "mp3": "audio/mpeg", "ogg": "audio/ogg", "oga": "audio/ogg",
          "opus": "audio/ogg", "flac": "audio/flac", "m4a": "audio/mp4"}
# Sounds: inline player in the attachment (shared player, desk-media.js AUDIO_EXT) and in the window, served by ranges (byte_range)
AUDIOS = {"wav", "mp3", "ogg", "oga", "opus", "flac", "m4a"}
# Videos: thumbnail in the thread (thumb), player in the viewer and the window (desk-media.js VIDEO_EXT), served by ranges (byte_range)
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

DECLARED = filepaths.DECLARED  # FICHIER: / FILE: lines
# "OUVRIR: <path>" / "OPEN: <path>" (capitals only) in a Producer message: same file as a FICHIER: line, and the
# desk opens it once by itself, whatever its format (app.js autoDocs; docs/desk-tools.md#showing-a-file)
OPENED = re.compile(r"^[ \t>*•-]*\**" + i18n.alt("open", word=True) + r"\**[ \t]*:\**[ \t]*(.+?)[ \t]*$", re.M)
# Screenshots and PDFs already cited: between backticks (spaces allowed) or bare (no space)
CITED_EXT = r"(?:png|jpe?g|gif|webp|bmp|pdf)"
CITED = re.compile(r"`([A-Za-z]:[\\/][^`\n]*?\." + CITED_EXT + r")`"
                   r"|(?<![\w`])([A-Za-z]:[\\/][^\s`'\"<>|*?]*?\." + CITED_EXT + r")(?![\w.])", re.I)
SIZE_SUFFIX = filepaths.SIZE_SUFFIX
log = logging.getLogger("maestro.files")
BAD_CHARS = filepaths.BAD_CHARS
clean_path = filepaths.clean_path  # normalized absolute path, or None if it is not acceptable


def extract(text, opens=False, fixed=None):
    """Files cited in a report: [{n, path, name, ext, kind}]. Stable order. opens=True (Producer messages only): the
    OUVRIR: / OPEN: lines count too, their entries with open: True (worker reports: ignored, indexes unchanged).
    fixed = {raw path: absolute path} of the relative FILE: paths completed by dispatch (core.file_check, kept in
    meta["file_check"]): added after the others, so the indexes of a report read before the completion do not move.
    Lines of a decision card (filepaths.lines, docs/decision-card.md): after the plain FILE: and OPEN: lines."""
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
    lines = filepaths.declared(text)
    for x in lines:
        if x.new:
            add(x.raw)
    for m in CITED.finditer(text):
        add(m.group(1) or m.group(2))
    if isinstance(fixed, dict) and fixed:
        for x in lines:
            if isinstance(fixed.get(x.raw), str):
                add(fixed[x.raw])
    res = []
    for n, p in enumerate(found):
        name = re.split(r"[\\/]", p)[-1]
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        kind = "image" if ext in IMAGES else "pdf" if ext == "pdf" else "other"
        res.append({"n": n, "path": p, "name": name, "ext": ext, "kind": kind, **({"open": True} if p.lower() in opened else {})})
    return res


def task_extract(out, meta):
    """extract() of a task's report, with the relative FILE: paths dispatch completed (docs/tasks.md#delivered-files)."""
    fc = (meta or {}).get("file_check")
    return extract((out or {}).get("result"), fixed=fc.get("fixed") if isinstance(fc, dict) else None)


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

FileError = pushfiles.FileError  # same class: app.py catches files.FileError
_ps_encoded = pushfiles._ps_encoded
_run = pushfiles._run
_unreachable = pushfiles._unreachable


# Real path of a file on Windows: GetFinalPathNameByHandle resolves symbolic links, junctions (parent folders included),
# subst drives and 8.3 names. Not available (blocked Add-Type, exotic disk): the plain path, only if nothing in it can
# hide another place (no reparse point, no `~1`); otherwise nothing, and the file is refused.
REAL_PS = r"""$ErrorActionPreference='Stop'
function Out-Text($k,$s){$k+' '+[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes([string]$s))}
$api=$null
try{$api=Add-Type -PassThru -Name Final -Namespace MaestroFs -MemberDefinition '
[DllImport("kernel32",CharSet=CharSet.Unicode,SetLastError=true)]public static extern Microsoft.Win32.SafeHandles.SafeFileHandle CreateFile(string n,uint a,uint s,IntPtr p,uint d,uint f,IntPtr t);
[DllImport("kernel32",CharSet=CharSet.Unicode,SetLastError=true)]public static extern uint GetFinalPathNameByHandle(Microsoft.Win32.SafeHandles.SafeFileHandle h,System.Text.StringBuilder b,uint l,uint f);'}catch{}
function Get-RealPath($p){
 $i=Get-Item -LiteralPath $p -Force
 if($api){$h=$null;try{$h=$api::CreateFile($p,0,7,[IntPtr]::Zero,3,0x02000000,[IntPtr]::Zero)
  if(-not $h.IsInvalid){$b=New-Object Text.StringBuilder 4096
   $n=$api::GetFinalPathNameByHandle($h,$b,4096,0);if($n -gt 0 -and $n -lt 4096){return $b.ToString()}}}catch{}finally{if($h){$h.Dispose()}}}
 $w=$i;while($w){if(($w.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $w.Name -match '~\d'){return ''}
  if($w -is [IO.FileInfo]){$w=$w.Directory}else{$w=$w.Parent}}
 return $i.FullName}
try{$i=Get-Item -LiteralPath $f -Force}catch{'MISSING';exit}
if($i.PSIsContainer){'DIR';exit}
Out-Text 'HOME' $env:USERPROFILE
foreach($r in $places){if($r.StartsWith('~/')){$r=Join-Path $env:USERPROFILE $r.Substring(2)}
 try{$x=Get-RealPath $r;if($x){Out-Text 'ROOT' $x}}catch{}}
try{$x=Get-RealPath $f;if($x){Out-Text 'REAL' $x}}catch{}
'SIZE '+$i.Length"""
REAL_SH = """b() { printf %s "$2" | base64 | tr -d '\\n' | sed "s/^/$1 /"; echo; }
if [ -d "$f" ]; then echo DIR; elif [ -f "$f" ]; then b HOME "$HOME"
for r in "$@"; do case $r in '~/'*) r=$HOME/${r#??} ;; esac
if [ -e "$r" ]; then b ROOT "$(readlink -f -- "$r")"; fi; done
b REAL "$(readlink -f -- "$f")"; echo SIZE $(stat -c %s -- "$f"); else echo MISSING; fi"""


def probe_command(machine, path):
    """ssh command that writes "DIR", "MISSING", or the lines HOME, ROOT (secret places, links resolved), REAL (real path
    of the file), each in base64 of UTF-8, then "SIZE <bytes>"."""
    shell = machine.get("shell", "posix")
    if shell in ("cmd", "powershell"):
        lit = lambda s: "'" + s.replace("'", "''") + "'"  # noqa: E731
        script = f"$f={lit(path)}\n$places=@({','.join(map(lit, guard.places(True)))})\n{REAL_PS}"
        remote = "powershell -NoProfile -NonInteractive -EncodedCommand " + pushfiles._ps_packed(script)
    else:
        remote = "sh -c " + " ".join(map(shlex.quote, [f"f={shlex.quote(path)}\n{REAL_SH}", "sh", *guard.places(False)]))
    return ["ssh", *SSH_OPTS, machine["host"], remote]


def copy_command(machine, path, dest):
    """scp in SFTP mode: the path is interpreted by no remote shell.
    Windows: /C:/... (a path without a leading / would be attached to the current folder)."""
    remote = "/" + path.replace("\\", "/") if machine.get("shell") in ("cmd", "powershell") else path
    return ["scp", "-s", "-q", *SSH_OPTS, "--", f"{machine['host']}:{remote}", str(dest)]


def refuse_sensitive(path, homes=(), roots=()):
    if guard.sensitive(path, homes, roots):
        log.warning("file refused, folder of keys or credentials: %s", path)
        raise FileError(403, i18n.t("srv.fichier_sensible"))


def real_path(lines, path):
    """Path to copy, from the lines of probe_command: the real one (the cited one for a network share, which scp cannot
    name). FileError if it is in a secret place, or unknown."""
    got = {"HOME": [], "ROOT": [], "REAL": []}
    for line in lines:
        k, _, v = line.strip().partition(" ")
        if k in got:
            try:
                got[k].append(base64.b64decode(v, validate=True).decode("utf-8"))
            except (binascii.Error, UnicodeDecodeError):
                continue
    if not got["REAL"] or not got["REAL"][-1]:
        raise FileError(403, i18n.t("srv.fichier_non_verifiable"))
    real = re.sub(r"^\\\\\?\\(?!UNC\\)", "", got["REAL"][-1])
    refuse_sensitive(real, got["HOME"], got["ROOT"])
    refuse_sensitive(path, got["HOME"], got["ROOT"])
    return real if real.startswith("/") or re.match(r"[A-Za-z]:\\", real) else path


PARTS = {}  # str(dest) -> (temporary file, bytes expected): copies being made by scp, read by Cache.copied


def fetch_remote(machine, path, dest, run=_run, name=""):
    """Copies a PC's file (SSH) into dest (via dest.part). Raises FileError."""
    if machine.get("shell", "posix") == "posix" and not path.startswith("/"):
        raise FileError(400, i18n.t("srv.chemin_windows_cite_pour_une_machine"))
    if machine.get("shell") in ("cmd", "powershell") and path.startswith("/"):
        raise FileError(400, i18n.t("srv.chemin_linux_cite_pour_une_machine"))
    refuse_sensitive(path)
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
    size = int(m.group(1))
    if size > MAX_SIZE:
        raise FileError(413, i18n.t("srv.fichier_trop_gros_mo_max_mo", format(size / 2**20, '.0f'), MAX_SIZE // 2**20))
    path = real_path(out, path)
    # One temporary file per copy, renamed atomically; a failure removes only this file, never the shared folder.
    part = dest.with_name(f"{dest.name}.{uuid.uuid4().hex[:8]}.part")
    PARTS[str(dest)] = (part, size)
    try:
        _copy(machine, path, part, run)
        os.replace(part, dest)
    finally:
        PARTS.pop(str(dest), None)


def _copy(machine, path, part, run):
    """scp of path into the temporary file part, tried COPY_TRIES times. Raises FileError, part removed."""
    for attempt in range(COPY_TRIES):
        part.parent.mkdir(parents=True, exist_ok=True)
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


PUSH_TIMEOUT = pushfiles.PUSH_TIMEOUT
PJ_DIR = pushfiles.PJ_DIR
push_files = pushfiles.push_files  # docs/attachments.md


def local_file(path, cached, name=""):
    """File of a task of the local machine (host), read in place, without a copy.
    Fallback: copy made before this change (cache), if the file has disappeared since."""
    name = name or "homelab"
    src = Path(path)
    if not path.startswith("/"):
        raise FileError(400, i18n.t("srv.chemin_windows_cite_pour_une_machine"))
    if guard.local_sensitive(path):
        log.warning("file refused, folder of keys or credentials: %s", path)
        raise FileError(403, i18n.t("srv.fichier_sensible"))
    src = Path(os.path.realpath(src))  # the file checked is the file served, even if a link changes meanwhile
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

    def dest(self, task_id, n, entry):
        """Place of the copy of the task's file n, present or not."""
        safe = re.sub(r"[^\w.-]", "_", entry["name"])[-120:] or "file"
        return self.root / task_id / f"{n}-{safe}"

    def get(self, task_id, n, entry, machine, run=_run, name=""):
        """Local path of the task's file n: read in place (local machine) or copied (PC)."""
        key = (task_id, n)
        with self._key_lock(key):
            dest = self.dest(task_id, n, entry)
            refuse_sensitive(entry["path"])  # also a copy already in the cache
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

    def copied(self, task_id, n):
        """Copy of file n being made: {"done": bytes here, "total": bytes expected}; {} = none, or not begun (probe, queue)."""
        for dest, (part, total) in list(PARTS.items()):
            p = Path(dest)
            if p.parent == self.root / task_id and p.name.startswith(f"{int(n)}-"):
                try:
                    return {"done": part.stat().st_size, "total": total}
                except OSError:  # scp has not created it yet
                    return {"done": 0, "total": total}
        return {}

    def forget(self, task_id, n):
        """« Retry » of the desk: a copy that failed less than FAIL_TTL ago is tried again at once."""
        if re.fullmatch(r"\d{1,3}", n or ""):
            self.fails.pop((task_id, int(n)), None)

    def clean(self, force=False):
        """Copies of the tasks' files (folders TASK_DIR): deletes what has not been used for CACHE_DAYS, then the oldest
        beyond the quota. Everything else under root (Producer's documents, modules, box copies) is never touched.
        Never raises: a failed deletion must not prevent opening a file."""
        now = time.time()
        if not force and now - self.last_clean < 600 or not self.root.is_dir():
            return
        self.last_clean = now
        dirs = [d for d in self.root.iterdir() if TASK_DIR.fullmatch(d.name) and d.is_dir() and not d.is_symlink()]
        files = []
        for f in (f for d in dirs for f in d.glob("*")):
            try:
                if not f.is_file():
                    continue
                st = f.stat()
                if now - st.st_mtime > CACHE_DAYS * 86400 or (f.name.endswith(".part") and now - st.st_mtime > 3600):
                    f.unlink(missing_ok=True)
                else:
                    files.append((st.st_mtime, st.st_size, f))
            except OSError:
                continue
        total = sum(s for _, s, _ in files)
        for _, size, f in sorted(files):
            if total <= CACHE_QUOTA:
                break
            try:
                f.unlink(missing_ok=True)
                total -= size
            except OSError:
                continue
        for d in dirs:
            try:
                d.rmdir()  # refused by the system when not empty
            except OSError:
                continue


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

