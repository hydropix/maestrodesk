"""Director's attachments copied to a worker's PC: one mechanism for the desk (web/app.py worker_attachments: message
to the lead, meetings) and for dispatch (core.run_task / follow_up `attachments=`). Files of the host's
~/.dispatch/uploads/<YYYY-MM-DD>/<name> (web/uploads.py) go to <.dispatch/outputs>/pj-<day>/<name> on the PC; a file
delivered by a task of the host (handed_files.py, dispatch only) to pj-<task_id>/<name>.
docs/attachments.md"""
import base64
import gzip
import logging
import re
import shutil
import subprocess
from pathlib import Path

import i18n

SSH_OPTS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "UpdateHostKeys=no",
            "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2"]
PUSH_TIMEOUT = 60  # push of the Director's attachments: synchronous request, a reverse proxy cuts at about 100 s
PJ_DIR = "pj-{day}"  # under the PC's .dispatch/outputs: purged like a task's deliverables (hygiene_win.ps1)
MAX_ATTACH = 10  # files per message or task (like app.js PIECES_MAX)
UPLOAD_MAX = 20 * 1024 * 1024  # like web/uploads.py MAX_SIZE
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
TASK_ID = re.compile(r"\d{4}-\d{6}-[0-9a-f]{4}")  # quota_routing.new_task_id
log = logging.getLogger("maestro.files")


class FileError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def _ps_encoded(script):
    return base64.b64encode(script.encode("utf-16-le")).decode()


def _ps_packed(script):
    """_ps_encoded for a long script: gzip behind a short bootstrap (cmd.exe stops at 8191 characters)."""
    z = base64.b64encode(gzip.compress(script.encode("utf-8"), mtime=0)).decode()
    return _ps_encoded("$z=New-Object IO.Compression.GZipStream((New-Object IO.MemoryStream(,[Convert]::FromBase64String("
                       f"'{z}'))),[IO.Compression.CompressionMode]::Decompress);"
                       "iex (New-Object IO.StreamReader($z,[Text.Encoding]::UTF8)).ReadToEnd()")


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


def path_list(paths):
    """`attachments` as a list; ValueError: not a list, or more than MAX_ATTACH files."""
    if paths is None:
        return []
    if isinstance(paths, str):
        paths = [paths]
    if not isinstance(paths, (list, tuple)):
        raise ValueError(i18n.t("srv.liste_attendue", "attachments"))
    if len(paths) > MAX_ATTACH:
        raise ValueError(i18n.t("srv.trop_de_pieces_jointes", MAX_ATTACH))
    return list(paths)


def upload_items(paths, root):
    """Paths given by the Producer (run_task / follow_up `attachments`) -> [(Path, day, name)] for push_files.
    Only an existing file of `root` (the host's ~/.dispatch/uploads) at <YYYY-MM-DD>/<name>: absolute path, or the
    "date/name" of the desk. Refused (ValueError, nothing copied): anything else, `..`, a link that leads out of
    `root`, a missing file, more than MAX_ATTACH files."""
    paths = path_list(paths)
    base = Path(root)
    real_root = base.resolve()
    items = []
    for raw in paths:
        s = str(raw or "").strip().strip("`\"'")
        if not s:
            continue
        if ".." in s.replace("\\", "/").split("/"):
            raise ValueError(i18n.t("core.pj_hors_uploads", s, base.as_posix()))
        p = Path(s) if s.startswith("/") else base / s
        try:
            rel = p.resolve().relative_to(real_root)
        except (ValueError, OSError):
            raise ValueError(i18n.t("core.pj_hors_uploads", s, base.as_posix())) from None
        if len(rel.parts) != 2 or not DAY.fullmatch(rel.parts[0]) or rel.parts[1].startswith("."):
            raise ValueError(i18n.t("core.pj_hors_uploads", s, base.as_posix()))
        real = real_root / rel
        if not real.is_file():
            raise ValueError(i18n.t("core.pj_introuvable", s))
        if real.stat().st_size > UPLOAD_MAX:
            raise ValueError(i18n.t("srv.fichier_trop_gros_max_mo", UPLOAD_MAX // 1024 // 1024))
        item = (real, rel.parts[0], rel.parts[1])
        if item not in items:
            items.append(item)
    return items


def push_files(machine, items, local_root, run=_run):
    """Director's attachments (host files of uploads/<day>/<name>, already validated) copied to a worker's PC, in
    <.dispatch/outputs>/pj-<day>/<name> (docs/attachments.md). items = [(Path, day, name)]; for a file delivered by a
    task of the host, its task id takes the place of the day. The file must already bear its name (scp keeps it).
    Returns [(path on the PC, its folder)] in the order of items. Local machine: plain copy under local_root.
    Remote: one ssh that creates the folders and prints their absolute path (PowerShell -EncodedCommand on
    Windows), then one scp -s (SFTP, no remote shell) per folder. Raises FileError."""
    days = list(dict.fromkeys(day for _, day, _ in items))
    if not days:
        return []
    if any(not (DAY.fullmatch(d) or TASK_ID.fullmatch(d)) for d in days):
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


def attach(machine, items, local_root, run=None):
    """Copies items to the machine; returns (one attachment line per file, the folders on the PC, the PC paths).
    Error of the copy -> ValueError with its text (nothing launched by the caller)."""
    if not items:
        return "", [], []
    try:
        pushed = push_files(machine, items, local_root, run=run or _run)
    except FileError as e:
        raise ValueError(i18n.t("core.pj_copie_impossible", e)) from None
    lines = "\n".join(i18n.marker("attachment", pc) for pc, _ in pushed)
    return lines, list(dict.fromkeys(d for _, d in pushed)), [pc for pc, _ in pushed]

