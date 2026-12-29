"""Part of core.py (loaded by `_part`, docs/architecture.md#parts-of-corepy); it never imports core.
Reading of a worker's report and messages: the QUESTION: line and its options, the report cut for `task_result`, the
ATTENTE: / REPRISE: lines of a blocked task."""
import json
import os
import re
import time
from pathlib import Path

import filepaths
import i18n

QUESTION_LINE = re.compile(r"^[ \t>*•-]*\**" + i18n.alt("question", word=True) + r"\**[ \t]*:\**[ \t]*(.*)$")
FILE_START = re.compile(r"^[ \t>*•-]*\**" + i18n.alt("file", word=True))  # FICHIER (any case) / FILE line: ends a question
OPTION_LINE = re.compile(r"^\s*(?:[-*•]\s+)?\**([A-H]|[1-9])\**\s?[):]\**\s+\S")  # same as OPT_LINE of app.js
FENCE = re.compile(r"^[ \t]*(```|~~~)")


def question_of(text) -> str:
    """Text of the last line starting with QUESTION: (outside a code block), followed by the
    lines of its paragraph (options A / B…; "FILE A:" lines written between the options are skipped). A mention "`QUESTION:`" in a sentence does not
    count. Empty if there is no question."""
    found, fence = None, False
    lines = (text or "").splitlines()
    for i, line in enumerate(lines):
        if FENCE.match(line):
            fence = not fence
        elif not fence and (m := QUESTION_LINE.match(line)):
            found = (i, m.group(1))
    if not found:
        return ""
    i, first = found
    parts, tagged = [first.strip()], False
    for line in lines[i + 1:]:
        if filepaths.TAGGED.match(line):
            tagged = True
            continue
        if not line.strip() or FENCE.match(line) or FILE_START.match(line) or (tagged and not OPTION_LINE.match(line)):
            break
        parts.append(line.rstrip())
    return "\n".join(p for p in parts if p).strip() or i18n.t("ui.question_sans_texte_voir_le_compte")


RESULT_MAX = 4000  # characters of a report returned by task_result without full=True


def question_start(text) -> int:
    """Offset of the last QUESTION: line (outside a code block) in text, -1 if none (same rule as question_of)."""
    found, fence, pos = -1, False, 0
    for line in (text or "").splitlines(keepends=True):
        if FENCE.match(line):
            fence = not fence
        elif not fence and QUESTION_LINE.match(line.rstrip("\r\n")):
            found = pos
        pos += len(line)
    return found


def cut_report(text: str, limit: int = RESULT_MAX) -> str:
    """Report shortened for task_result: the end that starts at the QUESTION: line (question, options A / B…, FILE:
    lines after it) is always kept whole; the cut falls in the body before it (frictions 2026-12-08: options read
    truncated, wrong label relayed). An end longer than limit: the QUESTION: line and its options only."""
    if len(text) <= limit:
        return text
    note = i18n.t("core.tronque_full_true_pour_tout_lire")
    q = question_start(text)
    if q < 0:
        return text[:limit] + "\n" + note
    tail = text[q:]
    if len(tail) > limit:
        tail = text[q:].splitlines()[0] + "\n" + "\n".join(question_of(text).splitlines()[1:])
    head = text[:max(0, min(q, limit - len(tail)))].rstrip()
    return (head + "\n" if head else "") + note + "\n\n" + tail.strip()


# ---------- blocked task: the worker waits for an action from the Director (docs/tasks.md#blocked-tasks) ----------

# ATTENTE: / WAIT:, REPRISE: / RESUME: in either language, whatever `lang` (i18n.MARKERS)
BLOCK_LINE = re.compile(r"^[ \t>*•-]*\**" + i18n.alt("wait", word=True) + r"\**[ \t]*:\**[ \t]*(.*)$")
RESUME_LINE = re.compile(r"^[ \t>*•-]*\**" + i18n.alt("resume", word=True) + r"\**[ \t]*:")
_BLOCK_BYTES = tuple(w.encode() for n in ("wait", "resume") for w in i18n.words(n))  # quick filter of out.json lines
DONE_TAG = i18n.marker("done", lg="fr")  # injected message "C'est fait" of the desk (any form: i18n.contains("done", …))
BLOCK_ACTION_MAX = 200


def _block_marks(text: str, cur: dict | None, now: float) -> dict | None:
    """Applies the ATTENTE: / REPRISE: lines of a worker text (outside code blocks) to the current state.
    Same action repeated (the worker says it again while waiting): start time kept."""
    fence = False
    for line in (text or "").splitlines():
        if FENCE.match(line):
            fence = not fence
        elif not fence and (m := BLOCK_LINE.match(line)):
            action = re.sub(r"[`*]+", "", m.group(1)).strip()[:BLOCK_ACTION_MAX] or i18n.t("core.action_du_director_voir_la_tache")
            cur = cur if cur and cur.get("action") == action else {"action": action, "since": now}
        elif not fence and RESUME_LINE.match(line):
            cur = None
    return cur


def _scan_block(d: Path) -> dict | None:
    """Last ATTENTE: not followed by a REPRISE: or a `result`, in the worker's text messages (out.json).
    Incremental read, state cached in blocked.json (shared by dispatch, maestro-web and maestro-events:
    the `since` time = first read of the line, to within the maestro-events interval)."""
    out, cache_f = d / "out.json", d / "blocked.json"
    try:
        f = out.open("rb")
    except OSError:
        return None
    with f:
        st = os.fstat(f.fileno())
        try:
            c = json.loads(cache_f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            c = {}
        if not isinstance(c, dict) or c.get("ino") != st.st_ino or not isinstance(c.get("pos"), int) or c["pos"] > st.st_size:
            c = {"ino": st.st_ino, "pos": 0, "cur": None}
        if c["pos"] == st.st_size:
            return c.get("cur")
        f.seek(c["pos"])
        data = f.read(st.st_size - c["pos"])
    end = data.rfind(b"\n") + 1  # only complete lines; the last one, being written, on the next call
    cur, now = c.get("cur"), time.time()
    for raw in data[:end].splitlines():
        if b'"type":"result"' in raw or b'"type": "result"' in raw:  # `type` sometimes at the end of the line
            try:
                if json.loads(raw).get("type") == "result":
                    cur = None
                    continue
            except (ValueError, AttributeError):
                pass
        if b'"assistant"' not in raw[:60] or not any(w in raw for w in _BLOCK_BYTES):
            continue
        try:
            ev = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(ev, dict) or ev.get("type") != "assistant":
            continue
        for part in (ev.get("message") or {}).get("content") or []:
            if isinstance(part, dict) and part.get("type") == "text":
                cur = _block_marks(part.get("text"), cur, now)
    if end:
        c.update(pos=c["pos"] + end, cur=cur)
        tmp = cache_f.with_name(f"blocked.json.{os.getpid()}")
        try:
            tmp.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
            tmp.replace(cache_f)
        except OSError:
            tmp.unlink(missing_ok=True)
    return cur


def blocked_of(d: Path, st: str | None = None) -> dict | None:
    """{"action", "since"} if the running task waits for an action from the Director (ATTENTE: line), otherwise None.
    Lifted by REPRISE:, the turn's `result`, the end of the task, or an injected message containing DONE_TAG
    (desk "C'est fait" button) written after the blocking started. `st`: state already known (avoids state_of)."""
    if (d / "exit").exists() or (st or "running") != "running":
        return None
    try:
        cur = _scan_block(d)
    except OSError:
        return None
    if not cur:
        return None
    for s in _jsonl(d / "slips.jsonl"):
        if i18n.contains("done", str(s.get("text", ""))) and (s.get("at") or 0) >= cur.get("since", 0):
            return None
    return cur


def blocked_text(b: dict, now: float | None = None) -> str:
    mins = max(0, round(((now or time.time()) - (b.get("since") or 0)) / 60))
    return i18n.t("core.attend_le_director_depuis_min", mins, b.get('action'))


def _jsonl(path: Path) -> list[dict]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    res = []
    for line in lines:
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            res.append(obj)
    return res
