#!/bin/sh
# SessionStart (startup/resume/compact/clear): gives the Producer what it must know before acting.
# Order: active constraints (account freezes, prohibitions, armed `when` promises), to do now,
# registry summed up at one line per item, memory, (after /clear) handoff.
# Claude Code only shows the model a 2 KB preview of a hook output over 10,000 characters
# ("Output too large… saved to file", incident of 2026-12-08): the output stays under BUDGET bytes;
# the full text, never cut, goes to ~/maestro/session-context.md.
IN=$(cat)  # hook JSON: session_id, transcript_path, source
D="${CLAUDE_PROJECT_DIR:-$HOME/maestro}"
HOOK_INPUT="$IN" exec python3 - "$D" <<'PY'
import datetime as dt, json, os, re, sys, time
from pathlib import Path

BUDGET = int(os.environ.get("MAESTRO_HOOK_BUDGET", "7600"))  # UTF-8 bytes; Claude Code limit: 10,000 chars
d = Path(sys.argv[1])
try:
    hook = json.loads(os.environ.get("HOOK_INPUT") or "{}")
except json.JSONDecodeError:
    hook = {}
source = hook.get("source") or "?"
HOME = Path.home()
DISPATCH = Path(os.environ.get("MAESTRO_DISPATCH_DIR", HOME / "dispatch"))
DHOME = Path(os.environ.get("DISPATCH_HOME", HOME / ".dispatch"))
LOOPS = d / "open-loops.json"
FULL = d / "session-context.md"
HANDOFF = d / "handoff.md"
MEM = Path(os.environ.get("MAESTRO_MEMORY_DIR", HOME / ".claude/projects/-home-maestro-maestro/memory"))
try:  # same freeze logic as dispatch (refusal of run_task / follow_up)
    sys.path.insert(0, str(DISPATCH))
    import open_loops
except Exception:  # noqa: BLE001
    open_loops = None
try:  # promises without a trigger (docs/registry.md), same rule as the daily upkeep
    import registry_upkeep
except Exception:  # noqa: BLE001
    registry_upkeep = None
try:  # typed settings of the engine (maestro_account: registry > env > instance > default)
    import settings
except Exception:  # noqa: BLE001
    settings = None
try:  # protocol markers in every language (dispatch/i18n.py MARKERS)
    import i18n
except Exception:  # noqa: BLE001
    i18n = None
USER = str((settings.get("user_title") if settings else "") or "Director")  # persona (setting user_title)


def tags(name, *fallback):
    """Every form of a protocol tag (i18n.MARKERS), or the given ones when the engine cannot be imported."""
    try:
        return tuple(i18n.forms(name))
    except Exception:  # noqa: BLE001
        return fallback


def size(s):
    return len(s.encode())


def clip(s, n):
    """s cut to n UTF-8 bytes, with a mark."""
    return s if size(s) <= n else s.encode()[:max(0, n - 12)].decode(errors="ignore").rstrip() + " … [cut]"


def cut(s, n):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[:n].rstrip() + "…"


def load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# ---------- registry ----------
reg = load(LOOPS, None)
reg_ok = isinstance(reg, dict) and isinstance(reg.get("items"), list)
items = [i for i in (reg["items"] if reg_ok else []) if isinstance(i, dict) and i.get("status") in ("open", "todo")]
cfg = load(DHOME / "config.json", {}) or {}


def at_start(c):
    """The `when` condition holds the atom "session start" (docs/events.md)."""
    if isinstance(c, str):
        return re.fullmatch(r"\s*session\s+start\s*", c, re.I) is not None
    if isinstance(c, dict):
        return any(at_start(v) for k, v in c.items() if k in ("all", "any", "not"))
    if isinstance(c, list):
        return any(at_start(v) for v in c)
    return False


def when_text(c):
    if isinstance(c, str):
        return c
    if isinstance(c, dict):
        for k in ("all", "any"):
            if k in c:
                s = f" {'AND' if k == 'all' else 'OR'} ".join(when_text(x) for x in c[k] or [])
                return f"({s})" + (f" for {c['for']}" if c.get("for") else "")
        if "not" in c:
            return f"NOT {when_text(c['not'])}"
    return json.dumps(c, ensure_ascii=False)


def machines_of(acc):
    def account(m):  # as dispatch (core.account_of): local machine = Maestro's account
        return m.get("account") or ((settings.get("maestro_account", cfg) if settings else cfg.get("maestro_account", "main"))
                                if m.get("transport") == "local" else None)
    ms = [n for n, m in (cfg.get("machines") or {}).items()
          if isinstance(m, dict) and open_loops and open_loops.account_matches(acc, account(m))]
    return f" ({', '.join(ms)})" if ms else ""


def full_line(i):
    bits = [f"- [{i.get('id')}] {i.get('status')} · {i.get('project', '?')} · {i.get('date') or i.get('asked_at') or '?'}"
            f" · reminded {i.get('last_reminded') or 'never'}"]
    if i.get("when"):
        bits.append(f"  when: {when_text(i['when'])}")
    if i.get("freeze"):
        bits.append(f"  freeze: {json.dumps(i['freeze'], ensure_ascii=False)}")
    bits.append(f"  {i.get('question', '')}")
    for k, lab in (("recommendation", "reco"), ("note", "note"), ("answer", "answer"), ("resolution", "resolution")):
        if i.get(k):
            bits.append(f"  {lab}: {i[k]}")
    if i.get("options"):
        bits.append("  options: " + " | ".join(str(o.get("label") if isinstance(o, dict) else o) for o in i["options"]))
    return "\n".join(bits)


shown = set()
fz_lines, rule_lines, problems = [], [], []
if open_loops and reg_ok:
    for f in open_loops.freezes(items):
        it = next(i for i in items if i.get("id") == f["id"])
        shown.add(f["id"])
        if f["problem"]:
            problems.append(f"- [{f['id']}] freeze badly declared: {f['problem']}")
        if f["active"]:
            fz_lines.append(f"- FREEZE [{f['id']}] account \"{f['account']}\"{machines_of(f['account'])}, ends: {f['until']}: "
                            f"no task nor follow_up on this account (dispatch refuses). {cut(it.get('question'), 220)}")
        elif not f["problem"]:
            fz_lines.append(f"- Freeze [{f['id']}] \"{f['account']}\" {f['why']} → set the item to done.")
elif any(i.get("freeze") for i in items):
    problems.append(f"- freezes not evaluated ({DISPATCH}/open_loops.py not found): read the registry's \"freeze\" items")
for i in items:
    if i.get("constraint") and i.get("id") not in shown:
        shown.add(i.get("id"))
        rule_lines.append(f"- FORBIDDEN [{i.get('id')}] {cut(i.get('question'), 260)}")

now_items = [i for i in items if at_start(i.get("when")) and i.get("id") not in shown]
shown |= {i.get("id") for i in now_items}
armed = [i for i in items if i.get("when") and i.get("id") not in shown]
shown |= {i.get("id") for i in armed}
rest = [i for i in items if i.get("id") not in shown]
others = [i for i in rest if i.get("status") == "open"] + [i for i in rest if i.get("status") == "todo"]

try:
    stale = registry_upkeep.stale(items)
    stale_line, stale_full = registry_upkeep.stale_text(stale), registry_upkeep.stale_text(stale, room=None)
except Exception:  # noqa: BLE001  (dispatch missing or older: the rest of the output matters more)
    stale_line = stale_full = ""

# ---------- handoff (after /clear) ----------
clear = source == "clear"
note, note_h, msgs, old = "", "", [], None
handoff_top = []  # "Constraints …" / "Next …" sections of the note, moved to the top
if clear:
    sid, tp = hook.get("session_id", ""), Path(hook.get("transcript_path") or "")

    def derived_from(path):
        """Previous transcript of a session born from a /clear (`derived-from` entry)."""
        try:
            with path.open("rb") as fh:
                for _, line in zip(range(40), fh):
                    if b'"derived-from"' in line:
                        for s in json.loads(line).get("sessions") or []:
                            p = path.parent / f"{s.get('id')}.jsonl"
                            if s.get("via") == "clear" and p.is_file():
                                return p
        except (OSError, json.JSONDecodeError):
            pass
        return None

    olds = sorted((p for p in tp.parent.glob("*.jsonl") if p.stem != sid), key=lambda p: p.stat().st_mtime) if tp.name else []
    old = olds[-1] if olds else None
    PASTED = re.compile(r'\n?<pasted_content id="[^"]*">\n?|\n?</pasted_content id="[^"]*">\n?')
    SKIP = ("<local-command", "<task-notification", "<command-", "<system-reminder", "<bash-", "<user-prompt-submit-hook",
            *tags("handoff", "[nettoyage de session]", "[session cleanup]"), *tags("event", "[événement]", "[event]"),
            *tags("meeting", "[réunion conclue]", "[meeting concluded]"), "[Request interrupted by user", "This session is being continued",
            "Caveat: The messages below were generated", "The user sent a new message while you were working")

    def user_messages(path):
        out = []
        for line in path.open("rb"):
            try:
                e = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            texts, msg, a = [], e.get("message"), e.get("attachment")
            if e.get("type") == "user" and isinstance(msg, dict) and not e.get("isMeta") and not e.get("isCompactSummary") \
                    and not e.get("isSidechain") and (e.get("origin") or {}).get("kind", "human") == "human":
                c = msg.get("content")
                texts = [c] if isinstance(c, str) else [b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text"]
            elif e.get("type") == "attachment" and isinstance(a, dict) and a.get("type") == "queued_command" \
                    and a.get("commandMode") == "prompt" and (a.get("origin") or {}).get("kind", "human") == "human" \
                    and isinstance(a.get("prompt"), str):
                texts = [a["prompt"]]
            for t in texts:
                t = PASTED.sub("\n", t).strip()
                if t and not t.startswith(SKIP):
                    out.append((e.get("timestamp", "")[:16].replace("T", " "), t))
        return out

    p, seen = old, set()
    while p and len(msgs) < 10 and p not in seen and len(seen) < 4:  # going back through successive cleanups
        seen.add(p)
        msgs = user_messages(p) + msgs
        p = derived_from(p)
    msgs = msgs[-10:]
    if HANDOFF.is_file():
        age = (time.time() - HANDOFF.stat().st_mtime) / 3600
        when = dt.datetime.fromtimestamp(HANDOFF.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
        note_h = f"## Handoff note ({HANDOFF}, written {when}{' — OLD, take with care' if age > 6 else ''})"
        note = HANDOFF.read_text(errors="replace").strip()
        # Sections of the note whose title is about constraints or what comes next: moved to the top of the output (titles in both languages)
        TOP = re.compile(r"contrainte|interdit|\bgel|ensuite|prochaine|à faire|a faire|\bnext\b|constraint|forbidden|"
                         r"\bfreeze|\bto do\b", re.I)
        parts = re.split(r"(?m)^(?=#{1,4} )", note)
        handoff_top = [x.strip() for x in parts if x.startswith("#") and TOP.search(x.splitlines()[0])]
    else:
        note_h = f"## Handoff note: none ({HANDOFF} missing)"

# ---------- memory ----------
mem_lines = []
if MEM.is_dir():
    try:
        n = len((MEM / "MEMORY.md").read_text(errors="replace").splitlines())
    except OSError:
        n = 0
    if n > 100:
        mem_lines.append(f"Memory: MEMORY.md has {n} lines (> 100) — group by theme.")
    for f in sorted(MEM.glob("*.md")):
        if f.name != "MEMORY.md":
            try:
                ln = len(f.read_text(errors="replace").splitlines())
            except OSError:
                continue
            if ln > 150:
                mem_lines.append(f"Memory: {f.name} has {ln} lines (> 150) — archive the old history.")
    try:
        last = (MEM / ".last-consolidation").read_text().strip() or "never"
    except OSError:
        last = "never"
    try:
        age = (dt.date.today() - dt.date.fromisoformat(last[:10])).days
    except ValueError:
        age = 999
    mem_lines.append(f"Memory: last consolidation {last} ({age} d ago)."
                     + (" → Over 7 days: start the consolidation (subagent on the host, CLAUDE.md § 6)." if age >= 7 else ""))
    mem_lines.append("If the consolidation cron (Tuesday 21:43) is not scheduled in this session (CronList), create it again.")
mem_lines = [clip(x, 300) for x in mem_lines[:6]]

# ---------- dispatch tasks (after a restart) ----------
# The wait-any.sh wake-up runs in the background inside the claude process: it dies with it (restart of maestro.service,
# --continue). After /clear or compaction the same process goes on: the old wait-any is still alive (do not double it).
TASK_ID = re.compile(r"^\d{4}-\d{6}-\w+$")
running, unread = [], []
if source in ("startup", "resume"):
    try:
        recent = time.time() - 3 * 86400
        rows = []  # by start date: the name (MMDD-HHMMSS-xxxx) has no year
        for td in (DHOME / "tasks").iterdir():
            if not TASK_ID.match(td.name) or not (td / "meta.json").is_file() or td.stat().st_mtime < recent:
                continue
            meta = load(td / "meta.json", {}) or {}
            at = str(meta.get("started"))
            if not re.match(r"\d{4}-\d\d-\d\d \d\d:", at):
                at = f"{dt.datetime.fromtimestamp((td / 'meta.json').stat().st_mtime):%Y-%m-%d %H:%M:%S}"
            rows.append((at, td.name, td, meta))
        for _, name, td, meta in sorted(rows, key=lambda r: r[:2], reverse=True):
            label = f"{name} ({meta.get('project', '?')})"
            if not (td / "exit").exists():
                running.append(label)
            elif not (td / "notified").exists() and not meta.get("seen"):
                unread.append(label)
    except OSError:
        pass
task_lines = []
if running or unread:
    task_lines.append(f"## DISPATCH TASKS: {len(running)} running, {len(unread)} finished unread. The wake-up "
                      "(wait-any) died with the old session: call `tasks`, then start ONE `~/dispatch/wait-any.sh` again "
                      "in the background (never with `&`).")
    task_lines += [f"- running: {x}" for x in running[:8]] + [f"- unread: {x}" for x in unread[:8]]
    if len(running) > 8 or len(unread) > 8:
        task_lines.append(f"- … + {max(0, len(running) - 8) + max(0, len(unread) - 8)} more: see `tasks`")

# ---------- full text (never cut) ----------
if reg_ok:
    reg_head = f"Registry ~/maestro/open-loops.json: {len(items)} open/todo item(s)"
else:
    reg_head = f"Registry {LOOPS}: " + ("missing" if not LOOPS.exists() else "UNREADABLE (invalid JSON?) — fix it before any action")
full = [f"# Full context of the session start ({source}, {dt.datetime.now():%Y-%m-%d %H:%M})", "",
        "## Active constraints"] + (fz_lines + rule_lines + problems or ["none in the registry"])
full += [""] + task_lines if task_lines else []
full += ["", f"## Armed promises (when): {len(armed)}"] + [full_line(i) for i in armed]
full += ["", f"## To do now (when: session start): {len(now_items)}"] + [full_line(i) for i in now_items]
if clear:
    full += ["", note_h, note, "", f"## The {USER}'s last {len(msgs)} messages, word for word (UTC time)"]
    full += [f"[{ts}] {t}" for ts, t in msgs]
    if old:
        full += ["", f"Old transcript (JSONL; grep rather than a full read): {old}"]
full += ["", stale_full] if stale_full else []
full += ["", f"## Other items ({len(others)})"] + [full_line(i) for i in others] + ([""] + mem_lines if mem_lines else [])
full_ok = True
try:
    FULL.write_text("\n".join(full) + "\n", encoding="utf-8")
    legacy = d / "handoff-context.md"  # old name (before 2026-12-08): do not leave a stale version
    if legacy.is_file():
        legacy.unlink()
except OSError:
    full_ok = False

# ---------- bounded output ----------
# Priorities: header, constraints, (note: constraints / next), to do now, armed promises, registry,
# memory, handoff. Each section has a ceiling; what does not fit is counted ("+ n more") and points
# to session-context.md. The handoff (/clear) and the memory keep their reserved room.
REF = str(FULL) if full_ok else str(LOOPS)
out, used = [], 0
TAIL = 160  # reserve: "+ n more" line of a section, safety margin


def emit(s):
    global used
    out.append(s)
    used += size(s) + 1


def put(s, room=None, reserve=0):
    """Adds s, cut to `room` bytes and to the room left (minus `reserve`); False if no room left."""
    left = BUDGET - used - TAIL - reserve
    if room is not None:
        left = min(left, room)
    if left < 60:
        return False
    emit(clip(s, left - 1))
    return True


def section(title, lines, cap, line_cap, reserve):
    """Title + lines, at most `cap` bytes for the section; the rest is counted and points to the full file."""
    if not lines:
        return
    start = used
    if not put(title, 400, reserve):
        emit(f"{title.split(' (')[0]}: {len(lines)} line(s) left out for lack of room, see {REF}")
        return
    for k, ln in enumerate(lines):
        if not put(ln, min(line_cap, cap - (used - start)), reserve):
            emit(f"- … + {len(lines) - k} more: see {REF}")
            return


mem_size = sum(size(x) + 1 for x in mem_lines)
keep = mem_size + (2600 if clear else 0)  # reserved: memory, handoff (note + last messages)
stale_room = size(stale_line) + 200 if stale_line else 0  # the sections above it leave its room
keep += stale_room

put(f"Session start ({source}). Before any action: respect the CONSTRAINTS below. "
    f"Everything cut here (\"…\") is in full in {REF}: read it with Read before deciding on a cut subject.")
if clear:
    put("Session cleaned (/clear): minimal context. Resume from the handoff below; "
        f"say nothing to the {USER} until they write to you.")
if not reg_ok:
    put(reg_head)
put("")
if fz_lines or rule_lines or problems or handoff_top:
    section("## ACTIVE CONSTRAINTS", fz_lines + rule_lines + problems, 2200, 480, keep)
    for sec in handoff_top:
        put(f"(handoff note) {sec}", 1000, keep)
else:
    put("## Active constraints: none in the registry.")
for ln in task_lines:
    put(ln, 400, keep)
section(f"## TO DO NOW ({len(now_items)}, when: session start): do them first (or ask the "
        f"{USER}), then set them to done or change their when.",
        [f"- [{i.get('id')}] {i.get('project', '?')}: {cut(i.get('question'), 300)}"
         + (f" → reco: {cut(i.get('recommendation'), 120)}" if i.get("recommendation") else "") for i in now_items],
        1600, 520, keep)
section(f"## Armed promises ({len(armed)}, when: maestro-events will wake you; do not start them before)",
        [f"- [{i.get('id')}] {cut(when_text(i['when']), 75)} → {cut(i.get('question'), 75)}" for i in armed],
        1800, 200, keep)
keep -= stale_room
if stale_line:
    put(stale_line, reserve=keep)
if reg_ok:
    put("")
    section(f"## Other registry items ({len(others)}: the {USER}'s decisions `open`, then your actions `todo`), "
            f"one line each, details in {REF}. Keep the registry up to date; sum them up for the {USER} on their return.",
            [f"- [{i.get('id')}] {i.get('status')} · {i.get('project', '?')}: {cut(i.get('question'), 85)}" for i in others],
            BUDGET, 200, keep)
for ln in mem_lines:
    put(ln)
if clear:
    put("")
    body = note
    for sec in handoff_top:  # already at the top
        body = body.replace(sec, "")
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    put(note_h)
    if body:
        put(body, max(800, (BUDGET - used - TAIL) * 6 // 10))
    if msgs:
        put(f"## The {USER}'s last messages, word for word (UTC time; all {len(msgs)} in full in {REF})")
        kept, room = [], BUDGET - used - TAIL - (size(str(old)) + 80 if old else 0)
        for ts, t in reversed(msgs):  # most recent first
            if room < 150:
                break
            s = clip(f"[{ts}] {t}", min(room - 1, 1500))
            kept.insert(0, s)
            room -= size(s) + 1
        for s in kept:
            emit(s)
    if old:
        put(f"Old transcript (JSONL; grep rather than a full read): {old}")
text = "\n".join(out)
if size(text) > BUDGET:  # safety net: should not happen
    text = clip(text, BUDGET - 120) + f"\n… [continued in {REF}]"
print(text)
PY
