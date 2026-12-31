"""Texts of the Producer's conversation (Claude Code transcript): markers and technical messages recognised, what the desk
hides from a message, hidden comments of a reply. web/app.py imports every name of this file again."""
import json
import re

import guard
import i18n

LAUNCHED = re.compile(r"(?:Tâche|Task) (\S+) (?:lancée|started)")  # output of run_task / follow_up, in both languages (i18n)
# run_task / follow_up accepted into the quota or Unity queue (core.tache_acceptee_en_attente_*): a task id, not a refusal
QUEUED = re.compile(r"(?:Tâche|Task) (\S+) (?:acceptée|accepted)")
# Wrappers around a refused tool call (MCP error, validation error): stripped from the reason shown on the card
REFUSAL_WRAP = re.compile(r"</?tool_use_error>|^\s*(?:Error executing tool \S+:|Error:)\s*", re.M)
# follow_up injected into the running task (dispatch.slip_reply, both languages): no new task, the card shows the message
SLIPPED = re.compile(r"Message glissé dans la tâche (\S+) en cours|Tâche (\S+) en cours, lancée avant les messages glissés"
                     r"|Message injected into running task (\S+)|Task (\S+) is running, launched before injected messages")
RC_URL = re.compile(r"https://claude\.ai/code/session_[A-Za-z0-9]+")
NOISE = re.compile(r"^<\d+;\d+;\d+[Mm]")  # stray mouse sequence in the terminal
# Long or multi-line paste: Claude Code shows it as "[Pasted text #n]" but writes it in full
# in the transcript, between these tags
# Compaction summary (auto or /compact): "user" message marked isCompactSummary; the start of the
# text is the fallback if the marker is missing
COMPACT_PREFIX = "This session is being continued from a previous conversation"
# Protocol tags (i18n.MARKERS): read in every language (the *_TAGS tuples), written in the current one (i18n.marker).
# Start of the handoff instruction sent by the desk before a session cleanup
HANDOFF_TAGS = i18n.forms("handoff")
HANDOFF_TAG = i18n.marker("handoff")  # written (language of the lang setting, read at startup)
MEETING_ID = re.compile(r"\br\d{4}-\d{6}-[0-9a-f]{4}\b")
# Start of the messages of the maestro-events observer (dispatch/events.py, docs/events.md): not the Director
EVENT_TAGS = i18n.forms("event")
# Desk message when a meeting concludes: not the Director's, discreet line
MEETING_TAGS = i18n.forms("meeting")
NOT_USER_TAGS = (*HANDOFF_TAGS, *EVENT_TAGS, *MEETING_TAGS)
PASTED = re.compile(r'\n?<pasted_content id="[^"]*">\n?|\n?</pasted_content id="[^"]*">\n?')
# Place mention added by the desk at the end of a Director message (docs/modules.md#shipped-modules): not displayed
WHERE = re.compile(r"\s*" + i18n.alt("where") + r"([^()\n]{1,80})\)\s*$")  # « (depuis : …) » / « (from: …) »
# Dictation note « [corrections : « a » → « b »] » added for Maestro (voice module, dictee.FIX_NOTE): stripped from
# display even when the voice module is off (older messages keep it)
FIX_NOTE = re.compile(r"\s*" + i18n.alt("corrections") + r"[^\[\]\n]{1,4000}\]\s*$")
# Technical messages that Claude Code writes on the user side (never the Director): hidden from the desk.
# <task-notification> = end of a background command (wait-any.sh) or of a sub-agent; the Director gets the information
# through Maestro's replies and the task reports
HIDDEN = ("<task-notification", "<system-reminder", "<local-command", "<command-", "<bash-", "<user-prompt-submit-hook",
          "Caveat: The messages below were generated", "The user sent a new message while you were working")
# Escape during a turn: grey line "Maestro interrupted"
INTERRUPTED = "[Request interrupted by user"


# `/model` typed in the Producer's session: "Set model to `Opus 5.6` for this session only" (claude 2.1.354, a
# `system` / `local_command` line; a `user` line with the full name in older versions)
MODEL_SET = re.compile(r"\s*<local-command-stdout>\s*Set model to (.{1,200})", re.S)


def model_set(text):
    """None when `text` is not the output of `/model`; otherwise the full name of the model it sets, "" if unreadable."""
    m = MODEL_SET.match(text if isinstance(text, str) else "")
    if not m:
        return None
    name = re.sub(r"\x1b\[[0-9;]*m", "", m.group(1)).lower()
    if full := re.search(r"claude-[a-z]+-\d+(?:-\d+)*", name):
        return full.group(0)
    v = re.search(r"\b(opus|sonnet|haiku|fable)\s+(\d+)(?:\.(\d+))?", name)
    return "claude-" + "-".join(x for x in v.groups() if x) if v else ""


def tech_kind(text, origin=None):
    """Technical message: "hide" (hidden), "interrupt" or "auto" (grey line), otherwise None (real message).
    `origin` = `origin.kind` of the entry (absent for the Director)."""
    if text.startswith(HIDDEN) or NOISE.match(text) or origin == "task-notification":
        return "hide"
    if text.startswith(INTERRUPTED):
        return "interrupt"
    if origin not in (None, "human"):
        return "auto"  # sender other than the Director (scheduled task, other session...)
    return None


# Suggested reply: hidden last line of a Maestro message, `<!-- suggestion: <text> -->`
# Removed from the displayed text; the last one becomes the item's `suggest`.
SUGGEST = re.compile(r"<!--\s*suggestion\s*:(.*?)-->", re.S | re.I)
SUGGEST_MAX = 1000


def split_suggestion(text):
    """(text without the suggestion comments, last suggestion or "")."""
    found = SUGGEST.findall(text)
    if not found:
        return text, ""
    return SUGGEST.sub("", text).strip(), " ".join(found[-1].split())[:SUGGEST_MAX]


# Sentence to say aloud (module speak): hidden `<!-- say: <sentence> -->`, removed from the displayed text; the last one
# becomes the item's `say` {text, at, about}. `<!-- say <id> <id>: ... -->`: tasks or registry items it is about.
# `<!-- say? <id>: ... -->`: question to answer out loud (`say.ask`); nothing else opens the microphone.
SAY = re.compile(r"<!--\s*say(?:\s?\?)?((?:[\s,]+[\w-]{1,64}){0,10})\s*:(.*?)-->", re.S | re.I)
SAY_MAX = 300


def split_say(text):
    """(text without the "say" comments, last sentence or "", ids it is about)."""
    found = SAY.findall(text)
    if not found:
        return text, "", []
    ids, said = found[-1]
    return SAY.sub("", text).strip(), " ".join(said.split())[:SAY_MAX], re.findall(r"[\w-]+", ids)


def say_asks(text):
    """Is the sentence kept by split_say a question to answer out loud (`say?`)?"""
    last = None
    for last in SAY.finditer(text):
        pass
    return bool(last) and bool(re.match(r"<!--\s*say\s?\?", last[0], re.I))


def unpaste(text):
    """Director's text as displayed: without paste tags, location mention or dictation corrections
    note (added by the desk for Maestro, in this order at the end of the message), nor frames of external texts."""
    return guard.unmark(FIX_NOTE.sub("", WHERE.sub("", PASTED.sub("\n", text)))).strip()


def mid_turn_prompt(d):
    """Text of a Director message absorbed during a turn (attachment `queued_command`, mode
    `prompt`, human origin; `task-notification`s have the same shape), otherwise ""."""
    a = d.get("attachment")
    if not isinstance(a, dict) or a.get("type") != "queued_command" or a.get("commandMode") != "prompt" \
            or (a.get("origin") or {}).get("kind", "human") != "human":
        return ""
    p = a.get("prompt")
    return p if isinstance(p, str) else _flatten(p)


def same_message(a, b):
    """Same message, give or take the paste tags and whitespace."""
    return " ".join(unpaste(a).split()) == " ".join(unpaste(b).split())


def derived_from(path):
    """Previous transcript of a session born from a /clear (`derived-from` entry, `via: clear`), otherwise None."""
    try:
        with path.open("rb") as f:
            for _, line in zip(range(40), f):
                if b'"derived-from"' in line:
                    for s in json.loads(line).get("sessions") or []:
                        if s.get("via") == "clear" and re.fullmatch(r"[\w-]{8,64}", str(s.get("id", ""))):
                            prev = path.parent / f"{s['id']}.jsonl"
                            return prev if prev.is_file() else None
    except (OSError, ValueError):  # ValueError: not JSON, or not UTF-8
        pass
    return None


def _flatten(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(c.get("text", "") for c in content if isinstance(c, dict))
    return ""
