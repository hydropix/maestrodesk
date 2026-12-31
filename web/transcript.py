"""Reading of the Producer's conversation (Claude Code transcript), line after line, for the desk. The texts of its messages:
web/transcript_text.py. web/app.py imports every name of this file again and gives it TRANSCRIPTS."""
import datetime as dt
import json
import sys
import threading
import time

import i18n
import lines
from transcript_text import (COMPACT_PREFIX, EVENT_TAGS, HANDOFF_TAGS, LAUNCHED, MEETING_ID, MEETING_TAGS, QUEUED, RC_URL,
                             REFUSAL_WRAP, SLIPPED, derived_from, mid_turn_prompt, model_set, say_asks, split_say, split_suggestion,
                             tech_kind, unpaste, _flatten)

TRANSCRIPTS = None  # folder of the transcripts, set by app.py (MAESTRO_TRANSCRIPTS)
CHAT_LIMIT = 120
COMPACT_DROP = 0.6                                                       # context < 60 % of the previous one = compaction: new B


def iso_epoch(ts):
    """Epoch of an ISO timestamp of the transcript (None if absent): two dates are compared with this one, never with an age,
    which moves between two readings of the clock."""
    try:
        return dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None


def iso_age(ts):
    """Seconds elapsed since an ISO timestamp of the transcript (None if absent)."""
    t = iso_epoch(ts)
    return None if t is None else time.time() - t


class Transcript:
    """Incremental reading of the most recent transcript (appends only). After a /clear,
    Claude Code writes to a new file: we follow it keeping the messages already read,
    separated by a "new session" line."""

    def __init__(self):
        self.lock = threading.Lock()
        self.path, self.offset = None, 0
        self.items, self.tasks_by_tool = [], {}
        self.busy, self.model, self.last_ts = False, None, None
        self.model_ts = None  # ISO timestamp of the line that gave self.model (reply or /model)
        self.rc_url = None  # Remote Control address of the conversation (claude.ai/code/session_...)
        self.known = set()  # transcripts already seen: only a new file makes us switch session
        self.last_user = None  # like last_human, but kept from one session to the next (/clear): `absent` atom
        self._session_state()

    def _session_state(self):
        self.context = None     # tokens of the context at Maestro's last message
        self.base = None        # B: context at the 1st call after startup / cleanup / compaction
        self.calls = 0          # appels (messages d'API) depuis B, B compris
        self._mid = None        # id of the last counted message (one line per block: a single call)
        self.last_human = None  # ISO timestamp of the Director's last message
        self.turn_end = None    # ISO timestamp of the last turn end
        self.handoff_turn = False
        self.handoff_at = None  # ISO timestamp of the last [session cleanup] instruction received
        self.last_prompt = None  # ISO timestamp of the last prompt of any origin but that instruction (note_stale)
        self.queued = 0         # messages queued at Claude Code (enqueue - dequeue/remove), instruction included
        self.queue_ts = None    # last operation on the queue (a skewed count does not block for more than 10 min)

    def _reset(self, path):
        self.path, self.offset = path, 0
        self.items, self.tasks_by_tool = [], {}
        self.busy, self.model, self.model_ts, self.rc_url = False, None, None, None
        self._session_state()

    def _ingest(self, path, offset=0):
        """Reads the complete lines of `path` from `offset`; returns the new position. A damaged line never stops the reading:
        skipped, and reported in the journal of the service (place and kind of fault, never its content)."""
        new, bad = lines.Lines(path, offset), []
        for line in new:
            try:
                if line.strip():
                    self._add(json.loads(line))
            except (ValueError, OverflowError) as e:  # not JSON, not UTF-8, number that is not one
                bad.append((new.offset - len(line) - 1, type(e).__name__))
            except (AttributeError, TypeError):
                continue
        if bad:
            print(i18n.t("srv.conversation_lignes_abimees", len(bad), path, *bad[0]), file=sys.stderr, flush=True)
        return new.offset

    def _new_session(self, ts):
        if self.items and self.items[-1]["k"] == "session":
            self.items.pop()  # session left empty: a single line
        self.items.append({"id": f"session-{ts}", "k": "session", "ts": ts})
        self.busy = False
        self._session_state()

    def refresh(self):
        with self.lock:
            files = sorted(TRANSCRIPTS.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
            if not files:
                return
            fresh = [p for p in files if p not in self.known]
            self.known.update(files)
            if self.path is None or not self.path.exists():
                # Startup: the history from before a cleanup stays viewable
                path = files[-1]
                chain, prev = [], derived_from(path)
                while prev and len(chain) < 3 and prev not in chain:
                    chain.append(prev)
                    prev = derived_from(prev)
                self._reset(path)
                for old in reversed(chain):
                    self._ingest(old)
                    self._new_session(dt.datetime.fromtimestamp(old.stat().st_mtime, dt.timezone.utc).isoformat())
            elif fresh:
                # /clear (or new conversation): new file. The old one may still be written
                # afterwards (cost): we only look at files that appeared since.
                # Remote Control keeps the same address (same bridge): rc_url kept.
                self._ingest(self.path, self.offset)  # end of the old session not yet read
                self.path, self.offset = fresh[-1], 0
                self._new_session(dt.datetime.now(dt.timezone.utc).isoformat())
            path = self.path
            size = path.stat().st_size
            if size < self.offset:
                self._reset(path)
            if size == self.offset:
                return
            self.offset = self._ingest(path, self.offset)
            del self.items[:-CHAT_LIMIT * 2]

    def _add(self, d):
        """One line of the transcript. What was read before a fault stays; _ingest skips the line on AttributeError,
        TypeError, ValueError and OverflowError only."""
        t, msg = d.get("type"), d.get("message")
        ts = d.get("timestamp")
        if ts:
            self.last_ts = ts
        a = d.get("attachment")
        if t == "attachment" and isinstance(a, dict) and a.get("type") == "queued_command" \
                and not _flatten(a.get("prompt")).startswith(HANDOFF_TAGS):
            self.last_prompt = ts  # absorbed during a turn, whatever its origin
        if t in ("user", "system"):
            chosen = model_set(d.get("content") if t == "system" else _flatten((msg or {}).get("content")))
            if chosen is not None:
                self.model, self.model_ts = chosen or None, ts
        if t == "user" and isinstance(msg, dict) and (d.get("isCompactSummary")
                                                      or _flatten(msg.get("content")).startswith(COMPACT_PREFIX)):
            # Summary unreadable for the Director: a discreet line, without the content
            self.items.append({"id": d.get("uuid"), "k": "compact", "ts": ts})
        elif t == "user" and isinstance(msg, dict) and not d.get("isMeta"):
            self._add_user(d, msg.get("content"), ts)
        elif t == "queue-operation":
            op = d.get("operation")
            self.queued = self.queued + 1 if op == "enqueue" else max(0, self.queued - 1) if op in ("dequeue", "remove") else self.queued
            self.queue_ts = ts
        elif t == "attachment":
            self._add_absorbed(d, ts)
        elif t == "assistant" and isinstance(msg, dict):
            self._add_reply(d, msg, ts)
        elif t == "system" and d.get("subtype") == "turn_duration":
            self.busy, self.turn_end = False, ts
        elif t == "system" and d.get("subtype") == "bridge_status":
            url = d.get("url") or ""
            if RC_URL.fullmatch(url):
                self.rc_url = url

    def _add_user(self, d, content, ts):
        """`user` line: results of tools, then texts."""
        if isinstance(content, str):
            texts = [content]
        else:
            texts = [b.get("text", "") for b in content if b.get("type") == "text"]
            for b in content:
                if b.get("type") == "tool_result" and b.get("tool_use_id") in self.tasks_by_tool:
                    res = _flatten(b.get("content"))
                    self._add_result(self.tasks_by_tool[b["tool_use_id"]], res)
            if any(b.get("type") == "tool_result" for b in content):
                self.busy = True
        for text in texts:
            self._add_text(d, text, ts)

    @staticmethod
    def _add_result(it, res):
        """Answer `res` of run_task / follow_up, on the card `it` of the call."""
        if (m := SLIPPED.search(res)) and it.get("msg"):
            it["slip"] = next(g for g in m.groups() if g)
        elif m := LAUNCHED.search(res) or QUEUED.search(res):
            it["task_id"] = m.group(1)
        else:  # nothing started (cost_guard, validation error, denied call…): card "refused"
            why = next((ln.strip() for ln in REFUSAL_WRAP.sub("", res).splitlines() if ln.strip()), "")
            it["refused"] = why[:300] or "?"

    def _add_text(self, d, text, ts):
        """One text of a `user` line: message of the Director, or a line of the desk, of the observer, of Claude Code."""
        text = unpaste(text)
        origin = (d.get("origin") or {}).get("kind")
        tech = tech_kind(text, origin) if text else "hide"
        if tech == "hide":
            if text.startswith("<task-notification") or origin == "task-notification":
                self.busy, self.last_prompt = True, ts  # Maestro takes over again (end of wait-any.sh...)
            return
        if tech:
            # Discreet grey line, does not count as a Director message
            self.items.append({"id": d.get("uuid"), "k": tech, "text": text[:400], "ts": ts})
            if tech == "interrupt":
                self.busy = False
                return
        elif text.startswith(HANDOFF_TAGS):
            # Desk instruction before a cleanup: a discreet line; the reply ("ready") is silenced
            self.items.append({"id": d.get("uuid"), "k": "handoff", "ts": ts})
            self.handoff_turn, self.handoff_at = True, ts
        elif tag := i18n.starts("event", text):
            # Wake-up by the observer: discreet line, does not count as a Director message
            self.items.append({"id": d.get("uuid"), "k": "event", "text": text[len(tag):].strip(), "ts": ts})
        elif tag := i18n.starts("meeting", text):
            # Plan of a meeting handed over by the desk: discreet line (opens the meeting), not the Director
            m = MEETING_ID.search(text)
            self.items.append({"id": d.get("uuid"), "k": "meeting", "text": text[len(tag):].strip()[:400],
                               "meeting": m.group(0) if m else None, "ts": ts})
        else:
            self.items.append({"id": d.get("uuid"), "k": "user", "text": text, "ts": ts})
            self.last_human, self.handoff_turn = ts, False
            self.last_user = ts
        if not text.startswith(HANDOFF_TAGS):
            self.last_prompt = ts
        self.busy = True

    def _add_absorbed(self, d, ts):
        """`attachment` line: message absorbed during a turn."""
        if (mid_turn_prompt(d) or "").startswith(HANDOFF_TAGS):
            # Instruction absorbed during a turn: never counted as a Director message
            self.items.append({"id": d.get("uuid"), "k": "handoff", "ts": ts})
            self.handoff_turn, self.handoff_at = True, ts
        elif mid_turn_prompt(d) and not mid_turn_prompt(d).startswith((*EVENT_TAGS, *MEETING_TAGS)) \
                and not tech_kind(unpaste(mid_turn_prompt(d))):
            # Director message that arrived during a turn: never written as a "user" line
            self.items.append({"id": d.get("uuid"), "k": "user", "text": unpaste(mid_turn_prompt(d)), "ts": ts})
            self.last_human, self.handoff_turn = ts, False
            self.last_user = ts

    def _add_reply(self, d, msg, ts):
        """`assistant` line: model, context, then texts and calls of run_task / follow_up."""
        m = msg.get("model") or ""
        if m.startswith("claude-") and not d.get("isSidechain"):  # not "<synthetic>" (API error), not a sub-agent
            self.model, self.model_ts = m, ts
        u = msg.get("usage")
        if isinstance(u, dict) and not d.get("isSidechain"):
            self._count_context(msg, u)
        for i, b in enumerate(msg.get("content") or []):
            if b.get("type") == "text" and b.get("text", "").strip() and self.handoff_turn:
                continue
            if b.get("type") == "text" and b.get("text", "").strip():
                self._add_said(f"{d.get('uuid')}-{i}", b["text"].strip(), ts)
            elif b.get("type") == "tool_use" and b.get("name", "").endswith(("__run_task", "__follow_up")):
                self._add_call(b, ts)
        self.busy = msg.get("stop_reason") != "end_turn"
        if not self.busy:
            self.turn_end = ts

    def _count_context(self, msg, u):
        """Context of the call from its `usage`: B, number of calls."""
        ctx = sum(int(u.get(k) or 0) for k in
                  ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        if ctx and (msg.get("id") is None or msg.get("id") != self._mid):
            self._mid = msg.get("id")
            if self.base is None or (self.context and ctx < self.context * COMPACT_DROP):  # start or compaction
                self.base, self.calls = ctx, 1
                print(i18n.t("srv.nettoyage_auto_b_premier_appel_apres", ctx), file=sys.stderr, flush=True)
            else:
                self.calls += 1
        self.context = ctx or self.context

    def _add_said(self, iid, text, ts):
        """Text of the Producer, without its hidden comments (suggestion, sentence to say)."""
        ask = say_asks(text)
        text, say, about = split_say(text)
        text, sugg = split_suggestion(text)
        extra = {**({"suggest": sugg} if sugg else {}), **({"say": {"text": say, "at": ts, "about": about, **({"ask": True} if ask else {})}} if say else {})}
        if text:
            item = {"id": iid, "k": "maestro", "text": text, "ts": ts, **extra}
            self.items.append(item)
        elif extra:  # block reduced to hidden comments: they go to the preceding Maestro message
            prev = next((x for x in reversed(self.items) if x["k"] == "maestro"), None)
            if prev is not None:
                prev.update(extra)

    def _add_call(self, b, ts):
        """Call of run_task / follow_up: its card, completed by the answer (_add_result)."""
        inp = b.get("input") or {}
        item = {"id": b.get("id"), "k": "task", "ts": ts, "task_id": None,
                "project": inp.get("project"), "parent": inp.get("task_id"),
                "text": (inp.get("prompt") or inp.get("message") or "")[:400]}
        if inp.get("message"):  # follow_up: full text kept in case the message is injected (chat card)
            item["msg"] = str(inp["message"]).replace("\r\n", "\n").strip()[:4000]  # normalized like dispatch.slip
        self.tasks_by_tool[b.get("id")] = item
        self.items.append(item)

    def snapshot(self):
        self.refresh()
        with self.lock:
            busy = self.busy
            if busy and self.path and time.time() - self.path.stat().st_mtime > 600:
                busy = False  # nothing written for 10 min: turn interrupted
            return {"items": self.items[-CHAT_LIMIT:], "busy": busy, "model": self.model, "model_ts": self.model_ts, "rc_url": self.rc_url,
                    "context": self.context, "base": self.base, "calls": self.calls, "last_human": self.last_human, "last_user": self.last_user,
                    "turn_end": self.turn_end, "handoff_at": self.handoff_at, "last_prompt": self.last_prompt,
                    "queued": self.queued if (iso_age(self.queue_ts) or 1e9) < 600 else 0}
