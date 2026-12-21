"""Director attachments (pasted or dropped into the desk's input area): saved
on the host in ~/.dispatch/uploads/YYYY-MM-DD/, then cited in the message to Maestro by a
line "[pièce jointe : <absolute path>]" (Maestro reads the file by its path).

Security: the browser chooses neither the folder nor the final name (sanitized name, never overwritten),
only types readable by Maestro (images, PDF, text and code), MAX_SIZE per file.
Re-reading goes through a validated "date/name", never a free path; the Producer's run_task / follow_up
`attachments` name host paths, accepted only once resolved under this folder (dispatch/pushfiles.py upload_items).
"""
import datetime as dt
import os
import re
import shutil
import time
import unicodedata
from pathlib import Path
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "dispatch")  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

MAX_SIZE = 20 * 1024 * 1024
KEEP_DAYS = 30
QUOTA = 1024 * 1024 * 1024
IMAGES = {"png", "jpg", "jpeg", "gif", "webp", "bmp"}
ALLOWED = IMAGES | {
    "pdf", "txt", "md", "markdown", "log", "csv", "tsv", "json", "jsonl", "xml", "yaml", "yml", "toml", "ini",
    "cfg", "conf", "py", "js", "ts", "html", "css", "rs", "cs", "cpp", "c", "h", "hpp", "java", "go", "sh",
    "ps1", "bat", "sql", "diff", "patch", "shader", "hlsl", "glsl", "wgsl"}
NAME_MAX = 80
# Uninteresting clipboard name (Chrome: "image.png") -> "capture.png"
GENERIC = {"image", "blob", "clipboard", "paste", "pasted"}
REL = re.compile(r"(\d{4}-\d{2}-\d{2})/([\w][\w.-]{0,%d})" % (NAME_MAX + 8))
LINE = re.compile(r"^" + i18n.alt("attachment") + r"(\S.*?)\]$", re.M)  # "[pièce jointe : ...]" / "[attachment: ...]"


class UploadError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def clean_name(raw):
    """(safe name, extension); UploadError if the type is not accepted."""
    raw = unicodedata.normalize("NFKC", os.path.basename(str(raw).replace("\\", "/")))
    stem, dot, ext = raw.rpartition(".")
    if not dot:
        stem, ext = raw, ""
    ext = ext.lower()
    if ext == "jpe":
        ext = "jpg"
    if ext not in ALLOWED:
        raise UploadError(415, i18n.t("srv.type_de_fichier_refuse_images_pdf", ext or '?'))
    stem = re.sub(r"[^\w-]+", "-", stem, flags=re.U).strip("-._")[:NAME_MAX] or "file"
    if stem.lower() in GENERIC:
        stem = "capture"
    return f"{stem}.{ext}", ext


def kind_of(ext):
    return "image" if ext in IMAGES else "pdf" if ext == "pdf" else "other"


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.last_clean = 0

    def save(self, name, data):
        """Saves the bytes; returns the public entry (absolute path included)."""
        if not data:
            raise UploadError(400, i18n.t("srv.fichier_vide"))
        if len(data) > MAX_SIZE:
            raise UploadError(413, i18n.t("srv.fichier_trop_gros_max_mo", MAX_SIZE // 1024 // 1024))
        name, ext = clean_name(name)
        self.clean()
        day = dt.date.today().isoformat()
        folder = self.root / day
        try:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as e:
            raise UploadError(503, i18n.t("srv.dossier_des_pieces_jointes_inaccessible", e))
        stem = name[: -len(ext) - 1]
        for i in range(1, 1000):
            final = name if i == 1 else f"{stem}-{i}.{ext}"
            try:
                fd = os.open(folder / final, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                continue
            except OSError as e:
                raise UploadError(503, i18n.t("srv.ecriture_impossible", e))
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            return self.entry(f"{day}/{final}")
        raise UploadError(409, i18n.t("srv.trop_de_fichiers_du_meme_nom"))

    def entry(self, rel):
        day, name = rel.split("/", 1)
        ext = name.rpartition(".")[2].lower()
        return {"rel": rel, "path": (self.root / day / name).as_posix(), "name": name, "ext": ext, "kind": kind_of(ext)}

    def local(self, rel):
        """File designated by "date/name" (validated), or UploadError."""
        m = REL.fullmatch(rel or "")
        if not m or ".." in rel:
            raise UploadError(400, i18n.t("srv.nom_de_piece_jointe_invalide"))
        p = self.root / m.group(1) / m.group(2)
        if not p.is_file():
            raise UploadError(404, i18n.t("srv.piece_jointe_introuvable_supprimee_apres"))
        return p, self.entry(rel)

    def cited(self, text):
        """Attachments cited in a Director message ("[pièce jointe : ...]" lines)."""
        res = []
        prefix = self.root.as_posix().rstrip("/") + "/"
        for m in LINE.finditer(text or ""):
            p = m.group(1)
            if p.startswith(prefix) and REL.fullmatch(p[len(prefix):]):
                res.append(self.entry(p[len(prefix):]))
        return res

    def clean(self, force=False):
        """Deletes the days older than KEEP_DAYS, then the oldest beyond the quota."""
        now = time.time()
        if not force and now - self.last_clean < 600 or not self.root.is_dir():
            return
        self.last_clean = now
        limit = (dt.date.today() - dt.timedelta(days=KEEP_DAYS)).isoformat()
        days = sorted(d for d in self.root.iterdir() if d.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d.name))
        for d in days:
            if d.name < limit:
                shutil.rmtree(d, ignore_errors=True)
        files = sorted((f.stat().st_mtime, f.stat().st_size, f) for f in self.root.glob("*/*") if f.is_file())
        total = sum(s for _, s, _ in files)
        for _, size, f in files:
            if total <= QUOTA:
                break
            f.unlink(missing_ok=True)
            total -= size
