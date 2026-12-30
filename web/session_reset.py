"""Session cleanup: handoff note asked to the Producer, /clear, name given back; its automatic rule, its settings, its recovery after a
restart (docs/session-cleanup.md). web/app.py imports every name of this file again, holds the one RESET (SessionReset) and gives it
TRANSCRIPT, TRANSCRIPTS, ANSWERS and TYPING."""
import contextlib
import datetime as dt
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import server as dispatch  # registry, task reading
import i18n
from producer_tmux import (InputBusy, NotSent, STOPPING, Unsettled, erase_input, input_busy, is_text, latest_transcript,
                           pane_input, pane_menu, press, send_to_maestro, submit, tmux_alive, tmux_lock, wait_input,
                           withdraw)
from transcript import iso_age, iso_epoch
from transcript_text import HANDOFF_TAG, derived_from

HOME = Path.home()
TRANSCRIPT = TRANSCRIPTS = ANSWERS = TYPING = None  # set by app.py: conversation read, its folder, answers waiting, last keystroke

AUTO_IDLE2 = int(os.environ.get("MAESTRO_RESET_IDLE2", "3000"))          # s without a Director message (before the cache expires, 1 h)
AUTO_FACTOR = float(os.environ.get("MAESTRO_RESET_FACTOR", "40"))        # 10 min threshold = B + sqrt(factor*B*g): rewriting B costs about 2x, re-reading from cache about 0.1x
AUTO_MARGIN = int(os.environ.get("MAESTRO_RESET_MARGIN", "10000"))       # seuil 50 min = B + marge
BASE_DEFAULT = int(os.environ.get("MAESTRO_RESET_BASE", "45000"))        # B inconnu
GROWTH_DEFAULT = int(os.environ.get("MAESTRO_RESET_GROWTH", "600"))      # g inconnu
GROWTH_MIN, GROWTH_MAX = 300, 1500                                       # bounds of g


def auto_thresholds(base, context, calls):
    """(B, g, 10 min threshold, 50 min threshold): B = context of the session's 1st call, g = average growth per call
    ((context - B) / calls, bounded), 10 min threshold = B + sqrt(factor*B*g), 50 min threshold = B + margin."""
    b = base or BASE_DEFAULT
    g = (context - b) / calls if base and calls > 1 and context and context > b else GROWTH_DEFAULT
    g = min(GROWTH_MAX, max(GROWTH_MIN, g))
    return b, g, round(b + (AUTO_FACTOR * b * g) ** 0.5), b + AUTO_MARGIN


# ---------- session cleanup ----------
# Reset of Maestro's conversation (/clear in tmux: same process, same dispatch MCP server, same
# scheduled tasks, same Remote Control address), preceded by a handoff note
# written by Maestro. The SessionStart hook (source "clear") reinjects it with the latest messages
# of the Director. MAESTRO_SESSION_RESET setting: off (default: greyed-out "soon" button), manual (button),
# auto (button + automatic rule).

RESET_MODE = os.environ.get("MAESTRO_SESSION_RESET", "off").strip().lower()
if RESET_MODE not in ("off", "manual", "auto"):
    RESET_MODE = "off"
CONTEXT_WINDOW = int(os.environ.get("MAESTRO_CONTEXT_WINDOW", "400000"))  # jauge (≈ autocompact)
HANDOFF = Path(os.environ.get("MAESTRO_HANDOFF", HOME / "maestro/handoff.md"))
SESSION_TITLE = os.environ.get("MAESTRO_SESSION_TITLE", "Maestro")  # /rename after /clear (title of the notifications)
AUTO_IDLE = int(os.environ.get("MAESTRO_RESET_IDLE", "600"))            # s without a Director message (low threshold)
AUTO_HIGH = int(os.environ.get("MAESTRO_RESET_CONTEXT_HIGH", "200000"))  # tokens: cleanup even with the Director present
AUTO_GAP = 600          # s between two automatic triggers (a failed cleanup does not loop)
RESET_QUIET = 10        # s of Maestro inactivity before sending the instruction or /clear
RESET_AFTER_USER = 60  # s after a Director message: nothing goes out (his reply first)
RESET_TYPING = 60       # s since the last keystroke (or dictation in progress): the Director is writing, nothing goes out
HANDOFF_TIMEOUT = 900   # s to write the note; beyond that, cleanup abandoned
def handoff_prompt(why, path):
    """Handoff instruction sent to Maestro before a session cleanup (HANDOFF_TAG tag at the top)."""
    return i18n.tp("srv.consigne_de_passation", HANDOFF_TAG, why, path)


# State of the request kept on disk (resumed at startup: a desk restart no longer loses
# the Director's click). Dedicated folder ~/.dispatch/web (ReadWritePaths of the service); as long as the
# installed service does not allow it, fall back to ~/.dispatch/files (already writable, root never purged).
RESET_STATE = [Path(p) for p in os.environ.get(
    "MAESTRO_RESET_STATE", f"{dispatch.HOME / 'web/session-reset.json'}:{dispatch.HOME / 'files/session-reset.json'}").split(":") if p]
RESET_KEYS = ("step", "by", "since", "sent", "last", "auto_at", "rule", "phase", "phase_at", "session", "text")
CLEAR = "/clear"
CLEAR_POLL = 0.5   # s between two looks for the new transcript, 40 looks (Enter pressed again at the 20th)
RECOVER_SETTLE = 3   # s after startup before looking at an interrupted cleanup (keys and transcript still arriving)
RECOVER_WAIT = 20    # s for the trace of an Enter that may have gone (new transcript, instruction received)
RECOVER_MAX = 120    # s for a readable input area, then the cleanup is abandoned and nothing is touched


class SessionReset:
    """"As soon as possible" cleanup request: waits for Maestro to be at rest (dispatch tasks
    do not block: they survive /clear) and for the Director not to be writing, sends the handoff instruction, waits for the note then the end of the turn, and sends /clear.
    State kept in RESET_STATE at each change and resumed at startup (load)."""

    def __init__(self, paths=RESET_STATE):
        self.lock = threading.Lock()
        self.paths = paths
        self.step = None  # None | pending | handoff | clearing
        self.by = self.since = self.sent = None
        self.quiet_since = None
        self.last = None  # {"at", "ok", "by", "error"?}
        self.auto_at = 0.0
        self.wait = None  # why the request is still waiting (shown on the button)
        self.thr_log = 0
        # What the keys of the cleanup had reached, saved BEFORE each of them (recovery after a restart, _recover):
        # ask (instruction being pasted) | typed (/clear being typed, Enter not pressed) | entered (Enter pressed or
        # about to be) | rename (session reset, title being given back)
        self.phase = self.phase_at = None
        self.session = None  # name of the transcript that /clear leaves
        self.text = None  # instruction being pasted (phase ask)
        self.recovering = None  # time.monotonic() since when an interrupted cleanup is being settled (startup, Unsettled)
        self.active = False  # keys being sent: stop() waits for the end
        self.rule = None  # automatic rule that triggered: idle (Director absent 10 min) | idle2 (absent 50 min, before the cache expires) | high (large context)

    def public(self):
        with self.lock:
            return {"mode": RESET_MODE, "step": self.step, "by": self.by, "since": self.since, "last": self.last,
                    "wait": self.wait if self.step else None}

    def _save(self):
        """Writes the state (called under self.lock): first writable path; the copies further
        down the list are removed so that an old state does not come back at startup."""
        data = json.dumps({k: getattr(self, k) for k in RESET_KEYS})
        for i, path in enumerate(self.paths):
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name(path.name + ".tmp")
                tmp.write_text(data)
                tmp.replace(path)
            except OSError:
                continue
            for other in self.paths[i + 1:]:
                try:
                    other.unlink(missing_ok=True)
                except OSError:
                    pass
            return True
        print(i18n.t("srv.nettoyage_de_session_etat_non_enregistre"), flush=True)
        return False

    def load(self):
        """At startup: resumes the kept request. pending -> resumed; handoff -> resumed (the instruction has
        already gone, we wait for the note, delay counted from the send); interrupted while keys were being sent
        (clearing, or pending in phase `ask`) -> finished or abandoned by _recover, whatever RESET_MODE says."""
        for path in self.paths:
            try:
                data = json.loads(path.read_text())
                break
            except (OSError, ValueError):
                continue
        else:
            return
        with self.lock:
            for k in RESET_KEYS:
                if k in data:
                    setattr(self, k, data[k])
            self.auto_at = float(self.auto_at or 0)
            if self.step not in (None, "pending", "handoff", "clearing") or (self.step == "handoff" and not self.sent):
                self._finish(False, i18n.t("srv.etat_de_nettoyage_illisible_au_redemarra", repr(self.step)))
            elif self.step == "clearing" or (self.step == "pending" and self.phase == "ask"):
                self.recovering = time.monotonic()
                print(f"session cleanup: interrupted by a restart ({self.step}, {self.phase}), checking", flush=True)
            elif self.step and RESET_MODE == "off":
                self._finish(False, i18n.t("srv.nettoyage_desactive_au_redemarrage_du_bu"))
            elif self.step:
                print(f"session cleanup: request resumed ({self.step}, {self.by})", flush=True)

    def request(self, by="user"):
        if RESET_MODE == "off":
            raise RuntimeError(i18n.t("srv.nettoyage_de_session_desactive_maestro_s"))
        with self.lock:
            if not self.step:
                self.step, self.by, self.since, self.quiet_since, self.wait, self.rule = "pending", by, time.time(), None, None, None
                self._save()

    def cancel(self):
        with self.lock:
            if self.step == "clearing" or self.recovering:
                raise RuntimeError(i18n.t("srv.trop_tard_la_session_est_en"))
            self.step = None
            self._save()

    def _finish(self, ok, error=None):
        self.last = {"at": time.time(), "ok": ok, "by": self.by, **({"error": error} if error else {})}
        self._to(None)
        if error:
            print(f"session cleanup: {error}", flush=True)

    def _to(self, step):
        """New step, no key in progress (under self.lock)."""
        self.step, self.phase, self.phase_at, self.session, self.text, self.recovering = step, None, None, None, None, None
        self._save()

    def _mark(self, phase, session=None):
        """Called just before the keys of `phase`: what a restart must know."""
        with self.lock:
            self.phase, self.phase_at, self.session = phase, time.time(), session or self.session
            self._save()

    @contextlib.contextmanager
    def _keys(self):
        """Around everything that types in the terminal: stop() waits for the end. Yields False if the desk is
        stopping: nothing must start. (Flag raised first, STOPPING read next: the reverse of stop().)"""
        self.active = True
        try:
            yield not STOPPING.is_set()
        finally:
            self.active = False

    def _recover(self):
        """Cleanup interrupted while keys were being sent (desk restarted or killed): finish or abandon it, without
        ever submitting /clear a second time nor touching a text that is not exactly ours. Until then the step is
        kept: maestro-events does not write."""
        waited = time.monotonic() - self.recovering
        if waited < RECOVER_SETTLE:
            return
        with self._keys() as go:
            if not go:
                return
            if not tmux_alive():
                if waited > RECOVER_MAX:
                    with self.lock:
                        self._finish(False, i18n.t("srv.bureau_redemarre_pendant_le_clear_nettoy"))
                return
            with tmux_lock():
                step, ok, error = self._recovered(waited)
            if step == "wait":
                return
            with self.lock:
                if step and RESET_MODE == "off":
                    step, ok, error = None, False, i18n.t("srv.nettoyage_desactive_au_redemarrage_du_bu")
                if not step:
                    self._finish(ok, error)
                    return
                if step == "handoff" and self.phase == "ask":
                    self.sent = self.phase_at
                self._to(step)
                print(f"session cleanup: request resumed ({step}, {self.by})", flush=True)

    def _recovered(self, waited):
        """(step, ok, error) for _recover, under tmux_lock: step "wait" = look again later, "pending" / "handoff" =
        resumed there (every check is made again before any key), None = over (ok, error)."""
        late = waited > RECOVER_WAIT
        asking = self.phase == "ask"
        if asking:
            got = TRANSCRIPT.snapshot()["handoff_at"]
            if got and got >= utc_iso(self.phase_at - 2):
                return "handoff", None, None
            done = False
        else:
            # phase `rename`: the new transcript was seen before it
            done = self.phase == "rename" or (self.session and cleared_from(self.session, self.phase_at))
        line = pane_input()
        if line is None and waited <= RECOVER_MAX:
            return "wait", None, None
        if done:
            if line in (CLEAR, rename_command()):
                erase_input(line)
            try:
                rename_session()
            except Unsettled:
                if waited <= RECOVER_MAX:
                    return "wait", None, None
            return None, True, None
        if line is None:
            return None, False, i18n.t("srv.nettoyage_ecran_illisible")
        if line == "":
            if not late:
                return "wait", None, None
            if asking:
                return "pending", None, None
            if self.phase == "typed":  # Enter was never pressed
                return "handoff", None, None
            return None, False, i18n.t("srv.bureau_redemarre_pendant_le_clear_nettoy")
        if is_text(line, self.text or "") if asking else line == CLEAR:
            if not erase_input(line):
                return None, False, i18n.t("srv.nettoyage_ligne_non_effacee", line[:40])
            if asking:
                return "pending", None, None
            if self.phase == "typed":
                return "handoff", None, None
            return None, False, i18n.t("srv.nettoyage_interrompu_ligne_effacee")
        return None, False, i18n.t("srv.nettoyage_texte_laisse_dans_le_terminal")

    def _back(self, why):
        """A Director message arrived during the handoff: it goes first. Back to `pending`
        (same request); a new instruction will go out after his reply, the note must include it."""
        self.sent, self.quiet_since, self.wait = None, None, why
        self._to("pending")
        print(f"session cleanup: {why}", flush=True)

    def tick(self):
        if STOPPING.is_set():
            return
        if self.recovering:
            self._recover()
            return
        chat = TRANSCRIPT.snapshot()
        alive = tmux_alive()
        # Dispatch tasks no longer block: they survive /clear (the note lists them)
        idle = alive and not chat["busy"] and not chat["queued"]
        now = time.time()
        context = chat["context"] or 0
        user_age = iso_age(chat["last_human"])
        recent = user_age is not None and user_age < RESET_AFTER_USER
        typing_age = None if not TYPING["at"] else now - TYPING["at"]
        typing = typing_age is not None and typing_age < RESET_TYPING
        with self.lock:
            self.quiet_since = (self.quiet_since or now) if idle else None
            quiet = idle and now - self.quiet_since >= RESET_QUIET
            calm = quiet and not recent and not typing  # nothing goes out while the Director is writing or waiting
            free = calm and not ANSWERS.waiting()  # a cleanup starts after the answers; once started, they wait for its end
            if not self.step and RESET_MODE == "auto" and free and now - self.auto_at > AUTO_GAP:
                age = user_age if user_age is not None else 1e9
                thr = auto_thresholds(chat.get("base"), context, chat.get("calls") or 0)
                if context >= min(thr[2], thr[3]) and now - self.thr_log > 300:
                    self.thr_log = now
                    print(f"auto cleanup: B={thr[0]} g={thr[1]:.0f} threshold 10 min={thr[2]} threshold 50 min={thr[3]} context={context} silence={age:.0f}s",
                          file=sys.stderr, flush=True)
                rule = "high" if context >= AUTO_HIGH else \
                    "idle" if context >= thr[2] and age >= AUTO_IDLE else \
                    "idle2" if context >= thr[3] and age >= AUTO_IDLE2 else None
                if rule:
                    self.auto_at = now
                    self.step, self.by, self.since = "pending", "auto", now
                    self.rule = rule
                    self._save()
            step = self.step
            if step == "handoff":
                # A Director message received after the instruction (or still queued): it goes before /clear
                after = chat["handoff_at"] or dt.datetime.fromtimestamp(self.sent - 2, dt.timezone.utc).isoformat()
                if chat["last_human"] and chat["last_human"] >= after:
                    self._back(i18n.t("srv.message_du_director_pendant_la_passation"))
                    return
            self.wait = (i18n.t("srv.producer_arrete") if not alive else i18n.t("srv.le_director_ecrit") if typing
                         else i18n.t("srv.le_producer_travaille") if chat["busy"] or chat["queued"]
                         else i18n.t("srv.le_director_vient_d_ecrire") if recent else i18n.t("srv.quelques_secondes_de_calme")) if step == "pending" \
                else i18n.t("srv.note_de_passation") if step == "handoff" else None
        if step == "pending" and free:
            why = i18n.t("srv.demande_du_director") if self.by == "user" else \
                i18n.t("srv.regle_automatique_contexte_k", round(context / 1000)) + (
                    "" if getattr(self, "rule", "idle") == "high" else i18n.t("srv.le_director_absent_depuis_plus_de", round((AUTO_IDLE2 if getattr(self, "rule", "idle") == "idle2" else AUTO_IDLE) / 60)))
            if busy := input_busy():
                with self.lock:
                    self.wait = busy
                return
            with self._keys() as go:
                if go:
                    self._ask(why)
        elif step == "handoff":
            try:
                written = HANDOFF.stat().st_mtime >= self.sent - 2
            except OSError:
                written = False
            ended = (iso_epoch(chat["turn_end"]) or 0) > self.sent
            if written and ended and note_stale(chat):
                with self.lock:
                    if self.step == "handoff":
                        self._back(i18n.t("srv.note_de_passation_depassee"))
                return
            blocked = None
            # a Claude Code menu left open would swallow /clear: wait in `handoff` until it is closed
            if written and ended and calm and not pane_menu():
                blocked = input_busy()
                if not blocked:
                    with self._keys() as go:
                        blocked = self._clear() if go else None
                if not blocked:
                    return
                with self.lock:
                    self.wait = blocked
            if now - self.sent > HANDOFF_TIMEOUT:
                with self.lock:
                    if self.step == "handoff":
                        self._finish(False, blocked or i18n.t("srv.note_de_passation_non_ecrite_a"))

    def _ask(self, why):
        """Sends the handoff instruction. Nothing pasted (text in the terminal, desk stopping): still pending."""
        sent = time.time()
        self.text = handoff_prompt(why, HANDOFF)
        self._mark("ask")
        try:
            send_to_maestro(self.text, keep_typed=True)
        except Unsettled:
            with self.lock:
                self.recovering = time.monotonic()
            return
        except (RuntimeError, OSError, subprocess.CalledProcessError) as e:
            with self.lock:
                if isinstance(e, InputBusy) or (isinstance(e, NotSent) and STOPPING.is_set()):
                    self._to(self.step)
                    self.wait = str(e)
                else:
                    self._finish(False, i18n.t("srv.consigne_non_envoyee", e))
            return
        with self.lock:
            if self.step == "pending":  # not cancelled in the meantime
                self.sent, self.quiet_since = sent, None
                self._to("handoff")
            else:
                self._to(self.step)

    def _clear(self):
        """/clear. Returns why it had to wait (nothing typed, still in `handoff`), otherwise None."""
        with self.lock:
            if self.step != "handoff":
                return None
            self.step = "clearing"
            self._save()
        try:
            clear_maestro(self.sent, self._mark)
            with self.lock:
                self._finish(True)
        except InputBusy as e:
            with self.lock:
                self._to("handoff")
            return str(e)
        except Unsettled:
            with self.lock:
                self.recovering = time.monotonic()
        except UserFirst as e:
            with self.lock:
                self._back(str(e))
        except (RuntimeError, OSError, subprocess.CalledProcessError) as e:
            with self.lock:
                self._finish(False, str(e))
        return None


class UserFirst(RuntimeError):
    """Last check before /clear: a Director message (or a turn) arrived, /clear has not gone out."""


def user_first(sent):
    """Under tmux_lock (no Director send can slip in): reason not to send /clear, or None."""
    chat = TRANSCRIPT.snapshot()
    after = chat["handoff_at"] or dt.datetime.fromtimestamp(sent - 2, dt.timezone.utc).isoformat()
    if chat["last_human"] and chat["last_human"] >= after:
        return i18n.t("srv.message_du_director_pendant_la_passation")
    if chat["busy"] or chat["queued"]:
        return i18n.t("srv.le_producer_a_repris_la_main")
    if note_stale(chat):
        return i18n.t("srv.note_de_passation_depassee")
    return None


def utc_iso(t):
    """Epoch -> ISO timestamp comparable with those of the transcript."""
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()


def note_stale(chat):
    """Did the Producer receive anything after writing its note ([event], end of a background wait…)? The note no
    longer says everything: another one is asked before /clear."""
    at = iso_epoch(chat["last_prompt"])
    try:
        return at is not None and at > HANDOFF.stat().st_mtime
    except OSError:
        return True


def cleared_from(session, since):
    """Has a /clear left the transcript `session` (name) after `since`? The new one names it (`derived-from`)."""
    old = TRANSCRIPTS / session
    try:
        return any(p.stat().st_mtime >= since - 2 and derived_from(p) == old for p in TRANSCRIPTS.glob("*.jsonl"))
    except OSError:
        return False


def rename_command():
    return f"/rename {SESSION_TITLE}"


def rename_session(mark=lambda *a: None):
    """Gives the conversation its name back after /clear. The session is reset: a failure here is only logged."""
    if not SESSION_TITLE:
        return
    try:
        submit(rename_command(), mark, "rename", "rename")
        if wait_input("") == rename_command():  # Enter got lost
            press("Enter")
        if wait_input("") in (rename_command(), None):
            withdraw(rename_command())
    except Unsettled:
        raise
    except (RuntimeError, OSError, subprocess.CalledProcessError) as e:
        print(f"session cleanup: title not given back: {e}", flush=True)


def clear_maestro(sent=None, mark=lambda *a: None):
    """/clear in tmux, waits for the new transcript, then gives the conversation its name back.
    `sent` (instruction sent): last check under the lock, UserFirst if a message arrived. `mark(phase, session)`:
    called before the keys of each phase (SessionReset._mark). InputBusy: nothing was typed."""
    with tmux_lock():
        if STOPPING.is_set():
            raise InputBusy(i18n.t("srv.bureau_en_redemarrage_reessaie_dans_quel"))
        if not tmux_alive():
            raise RuntimeError(i18n.t("srv.le_producer_ne_tourne_pas"))
        if hint := pane_menu(fresh=True):  # /clear would be typed into the menu
            raise InputBusy(i18n.t("srv.menu_ouvert", hint))
        why = sent is not None and user_first(sent)
        if why:
            raise UserFirst(why)
        before = set(TRANSCRIPTS.glob("*.jsonl"))
        session = latest_transcript()
        submit(CLEAR, lambda phase: mark(phase, session and session.name), "typed", "entered")
        for i in range(40):
            time.sleep(CLEAR_POLL)
            if set(TRANSCRIPTS.glob("*.jsonl")) - before:
                break
            if i == 19 and pane_input() == CLEAR:  # Enter got lost: the command is still there, not submitted
                press("Enter")
        else:
            withdraw(CLEAR)
            raise RuntimeError(i18n.t("srv.clear_sans_effet_pas_de_nouveau"))
        time.sleep(2 * CLEAR_POLL)
        rename_session(mark)
