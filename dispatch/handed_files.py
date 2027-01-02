"""Part of core.py (loaded by `_part`, docs/architecture.md#parts-of-corepy); it never imports core.
Attachments of run_task / follow_up: the Director's uploads (pushfiles.upload_items) and the files delivered by a finished
task of the host, from its own output folder only. docs/attachments.md#file-delivered-by-a-task-of-the-host

A delivered file is opened without following any link, checked on the open file, then copied from it into a private folder:
what goes to the PC is what was checked, even if the path is replaced meanwhile. Its SHA-256, taken when the Producer
asks, is compared again when the task starts."""
import errno
import hashlib
import os
import re
import stat
from pathlib import Path

import filepaths
import guard
import i18n
import pushfiles
from runner import _on_host
from stream_out import read_output
from task_state import state_of
from task_store import OUTPUTS, load_config, read_meta, task_dir

ENDED = ("done", "needs_input")  # states of a task that ended with a real report (not failed, interrupted nor cancelled)
TMP_DIR = "tmp"  # drafts of a task, never delivered (docs/tasks.md#hygiene)
NAME_BAD = re.compile(r"[^\w .,()+=@#-]")  # replaced in the name on the PC (`:`, `%`… mean something else on Windows)
CHUNK = 1 << 20


def _refused(path, why) -> ValueError:
    return ValueError(i18n.t("core.pj_tache_refusee", path, why))


def _text(raw) -> str:
    """Path as given by the Producer, or the entry of a queued task ({path, sha256})."""
    return str((raw.get("path") if isinstance(raw, dict) else raw) or "").strip().strip("`\"'")


def _under_outputs(path: str) -> tuple | None:
    """Parts of an absolute path below the host's output folder, read as written (no link followed); None elsewhere."""
    if path.startswith("/"):
        for root in (OUTPUTS, OUTPUTS.resolve()):
            try:
                return Path(path).relative_to(root).parts
            except ValueError:
                pass
    return None


def _check_task(path: str, parts: tuple) -> None:
    """ValueError unless the task that owns the folder ran on the host, is over, and declares this very file."""
    if ".." in path.split("/") or len(parts) < 2 or not pushfiles.TASK_ID.fullmatch(parts[0]):
        raise _refused(path, i18n.t("core.pj_tache_dossier"))
    if parts[1] == TMP_DIR:
        raise _refused(path, i18n.t("core.pj_tache_brouillon"))
    try:
        d = task_dir(parts[0])
        state = state_of(d)
        meta = read_meta(d)
    except (ValueError, OSError):
        raise _refused(path, i18n.t("core.pj_tache_inconnue", parts[0])) from None
    if not _on_host(meta):
        raise _refused(path, i18n.t("core.pj_tache_ailleurs", parts[0]))
    if state not in ENDED:
        raise _refused(path, i18n.t("core.pj_tache_pas_finie", parts[0], state))
    base = (load_config()["projects"].get(meta.get("project")) or {}).get("path")
    for line in filepaths.lines((read_output(d) or {}).get("result") or ""):
        declared = filepaths.check(line.raw, base, "posix")[0]
        if declared and _under_outputs(declared) == parts:
            return
    raise _refused(path, i18n.t("core.pj_tache_non_declaree", parts[0]))


def _open(parts: tuple) -> int:
    """Descriptor of the file, each folder opened from the one above and no link followed: nothing outside the output
    folder can be reached, whatever is replaced meanwhile. O_NONBLOCK: a named pipe does not block. OSError."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    fd = os.open(OUTPUTS.resolve(), flags | os.O_DIRECTORY)
    for i, name in enumerate(parts):
        try:
            below = os.open(name, flags | (os.O_DIRECTORY if i < len(parts) - 1 else 0), dir_fd=fd)
        finally:
            os.close(fd)
        fd = below
    return fd


def _too_large() -> ValueError:
    return ValueError(i18n.t("srv.fichier_trop_gros_max_mo", pushfiles.UPLOAD_MAX // 1024 // 1024))


def _read(path: str, parts: tuple, dest: Path | None = None) -> str:
    """SHA-256 of the checked file, copied to dest in the same reading. ValueError if it changes while it is read."""
    if guard.local_sensitive(OUTPUTS.resolve().joinpath(*parts), load_config()):
        raise _refused(path, i18n.t("core.pj_tache_secret"))
    try:
        fd = _open(parts)
    except OSError as e:
        if e.errno == errno.ENOENT:
            raise _refused(path, i18n.t("core.pj_tache_absente")) from None
        if e.errno in (errno.ELOOP, errno.ENOTDIR, errno.ENXIO):
            raise _refused(path, i18n.t("core.pj_tache_ordinaire")) from None
        raise _refused(path, e.strerror or e) from None
    digest, size = hashlib.sha256(), 0
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:  # a hard link may be a file of elsewhere
            raise _refused(path, i18n.t("core.pj_tache_ordinaire"))
        if before.st_size > pushfiles.UPLOAD_MAX:
            raise _too_large()
        with open(dest or os.devnull, "xb" if dest else "wb") as out:
            while chunk := os.read(fd, CHUNK):
                size += len(chunk)
                if size > pushfiles.UPLOAD_MAX:
                    raise _too_large()
                digest.update(chunk)
                out.write(chunk)
        after = os.fstat(fd)
    except OSError as e:
        raise _refused(path, e.strerror or e) from None
    finally:
        os.close(fd)
    if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (size, after.st_mtime_ns, after.st_ctime_ns):
        raise _refused(path, i18n.t("core.pj_tache_changee"))
    return digest.hexdigest()


def attachment_list(attachments, uploads) -> list:
    """What the Producer gives, checked when it asks: host path of each upload, {path, sha256} of each file of a task.
    The same list is checked again by attachment_files at the start. ValueError: nothing may be launched."""
    res = []
    for raw in pushfiles.path_list(attachments):
        path = _text(raw)
        parts = _under_outputs(path)
        if parts is None:
            new = [str(p) for p, _, _ in pushfiles.upload_items([path], uploads)]
        else:
            _check_task(path, parts)
            new = [{"path": path, "sha256": _read(path, parts)}]
        res += [x for x in new if x not in res]
    return res


def attachment_files(attachments, uploads, private: Path) -> tuple[list, list[dict]]:
    """(items of pushfiles.push_files, their `meta.json` entries without the path on the PC). Each file of a task is
    checked again and copied into `private`, a folder of ours: that copy is what leaves."""
    items, about, names = [], [], set()
    for raw in pushfiles.path_list(attachments):
        path = _text(raw)
        parts = _under_outputs(path)
        if parts is None:
            for item in pushfiles.upload_items([path], uploads):
                if item not in items:
                    items.append(item)
                    about.append({"host": str(item[0])})
            continue
        _check_task(path, parts)
        task = parts[0]
        name = NAME_BAD.sub("_", "_".join(parts[1:])).rstrip(" .") or "file"
        if (task, name.lower()) in names:  # Windows ignores the case: one would replace the other
            raise _refused(path, i18n.t("core.pj_tache_doublon", name))
        names.add((task, name.lower()))
        copy = private / task / name
        copy.parent.mkdir(exist_ok=True)
        sha = _read(path, parts, copy)
        if isinstance(raw, dict) and raw.get("sha256") != sha:
            raise _refused(path, i18n.t("core.pj_tache_changee"))
        items.append((copy, task, name))
        about.append({"host": path, "task": task, "sha256": sha})
    return items, about
