"""The questions of the desk as a spoken answer needs them (converse.py `port`): found from the ids of a sentence, read again
before anything is sent, answered like a click on the card (docs/answer-queue.md) with the words really heard beside it."""
import re

import converse
import decision_card
import i18n
import understand
import voice_lang

SEVERAL = re.compile(r"(?:^|\s)\(?[1-9]\s?[):]\s")  # "1) … ? 2) … ?": several questions in one
HOW = {"direct": "m_speak.note_direct", "confirmed": "m_speak.note_confirmed"}


class Cards:
    def __init__(self, app, tasks, say, lines):
        """app: web/app.py; tasks() -> rows of web.py Reader; say, lines: see converse.py."""
        self.app, self.tasks, self.say, self.lines = app, tasks, say, lines

    # ---------- reading ----------
    def _task(self, tid):
        """Task still waiting for its answer, with nothing launched after it."""
        rows = self.tasks()
        t = next((x for x in rows if x["id"] == tid), None)
        if not t or t["state"] != "needs_input" or t["dismissed"] or t["resumed"] or any(x["parent"] == tid for x in rows):
            return None
        return t

    def find(self, ids):
        """Key of the one question these ids name (registry item, or task: the item that stands for it first), else None."""
        items = [x for x in self.app.open_loops.open_items() if x.get("id") and not x.get("kind")]
        keys = set()
        for i in ids:
            by_task = [x["id"] for x in items if x.get("task_id") == i]
            if any(x["id"] == i for x in items):
                keys.add("l:" + i)
            elif by_task:
                keys.update("l:" + x for x in by_task)
            else:
                keys.add("t:" + i)
        key = keys.pop() if len(keys) == 1 else None
        return key if key and self.card(key) else None

    def _row(self, key):
        kind, i = key[0], key[2:]
        if kind == "t":
            return self._task(i)
        return next((x for x in self.app.open_loops.open_items() if x.get("id") == i and not x.get("kind")), None)

    def card(self, key):
        row = self._row(key)
        if not row:
            return None
        sig = self._sig(key, row)
        if key[0] == "l" and row.get("options"):
            opts, ref = decision_card.options_of_registry(row["options"]), None
        else:
            opts, ref = decision_card.options_of_text(row.get("question"))
        built = decision_card.build(opts, [], recommended=row.get("recommended"), ref=ref or decision_card.rec_key(row.get("recommendation")))
        letters = [o["key"] for o in built["options"]]
        best = letters.index(built["recommended"]) if built["recommended"] in letters else None
        question = str(row.get("question") or "")
        texts = [question, row.get("label"), row.get("title"), row.get("recommendation"), *(f"{o['label']} {o['description']}" for o in built["options"])]
        return converse.Card(key, sig, [(o["key"], o["label"]) for o in built["options"]], best,
                             click=self._marked(key) or understand.needs_click(*texts, lang=voice_lang.language()),
                             whole=len(built["options"]) != 1 and (bool(built["options"]) or len(SEVERAL.findall(question)) < 2))

    def _sig(self, key, row):
        return (self.app.answered.task_sig if key[0] == "t" else self.app.answered.loop_sig)(row)

    def _marked(self, key):
        """Field `irreversible` of the registry item; registry unreadable: as if it were there."""
        if key[0] == "t":
            return False
        items = self.app.open_loops.load_items()
        return items is None or any(bool(x.get("irreversible")) for x in items if str(x.get("id")) == key[2:])

    # ---------- sending ----------
    def answered(self, key, sig):
        """Marked as answered, or an answer to it still waiting for the Producer (a click queues first, marks after)."""
        if self.app.ANSWERED.status(key, sig)[0]:
            return True
        head = i18n.t("ui.decision_en_attente", key[2:], "", "") if key[0] == "l" else i18n.t("ui.reponse_a_la_question_de_la", key[2:], "")
        named = re.compile(re.escape(head[:head.index(key[2:])] + key[2:]) + r"(?![\w.#-])")
        return self.app.ANSWERS.holds(lambda text: bool(named.search(text)))

    def deliver(self, key, sig, kind, index, asked, heard, how, fixes, handler):
        """Sent as a click would send it, or converse.Refused; one answer only, whatever the screens."""
        app = self.app
        with app.inflight(), app.ANSWER_LOCK:  # a stop of the service waits for the mark on the card
            app.refuse_if_stopping()
            card, row = self.card(key), self._row(key)
            converse.check(card, sig)
            if self.answered(key, sig):
                raise converse.Refused("answered")
            option = " — ".join(card.options[index]) if index is not None else ""  # as on the button (ansOf, decision-parse.js)
            answer = option or {"yes": i18n.t("ui.oui"), "no": i18n.t("ui.non")}.get(kind) or heard
            project = row.get("project") or ""
            line = i18n.t("ui.decision_en_attente", key[2:], f" ({project})" if project else "", answer) if key[0] == "l" \
                else f"{i18n.t('ui.reponse_a_la_question_de_la', key[2:], project)} : {answer}"
            note = i18n.marker("spoken", i18n.t(HOW[how], *(re.sub(r"[\[\]]", "", x) for x in (asked, heard))))
            app.send_post({"text": f"[voice] {line}\n{note}", "answer": True, "external": [option] if option else [], "fixes": fixes}, handler)
            # words of one's own: the card stays with them, like "Other…" (docs/registry-desk.md)
            app.decision_answered({"key": key, "sig": sig, **({} if option or kind in ("yes", "no") else {"free": heard})})
            linked = key[0] == "l" and row.get("task_id") and self._task(row["task_id"])
            if linked:
                app.decision_answered({"key": "t:" + linked["id"], "sig": self._sig("t:", linked)})
