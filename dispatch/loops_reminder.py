#!/usr/bin/env python3
"""Reminder of the "open loops" (maestro-loops.timer, twice a day). No Claude token.

Reads Maestro's registry (~/maestro/open-loops.json, never written here) and flags the `open` decisions
(not the things to do, `kind: "action"`)
asked for at least 1 day ago and not reminded for more than 24 h, neither by Maestro
(`last_reminded`) nor by this reminder. Flagging = Web Push notification on the devices subscribed
to the desk (bell at the top right), end-to-end encrypted. Nothing during quiet hours
(MAESTRO_QUIET_HOURS, "22-8" by default): the next run outside quiet hours catches up.
An item is marked reminded only if at least one device received the notification.
Always a success (except a crash, reported by OnFailure): the report goes to the journal.
Reminder memory (send dates per item): ~/.dispatch/loops-reminder.json, read by the desk.
"""
import datetime as dt
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import open_loops  # noqa: E402
import webpush  # noqa: E402
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.dirname(_os.path.abspath(__file__))  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

STATE = Path(os.environ.get("DISPATCH_HOME", Path.home() / ".dispatch")) / "loops-reminder.json"
MIN_GAP = dt.timedelta(hours=23)  # 24 h minus the timer margin (RandomizedDelaySec)
MAX_SEPARATE = 3  # beyond that, a single summary notification


def quiet(hour: int, spec: str) -> bool:
    start, end = (int(x) for x in spec.split("-"))
    return start <= hour or hour < end if start > end else start <= hour < end


def short(s, n):
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[:n - 1] + "…"


def messages(due: list[dict]) -> list[dict]:
    if len(due) > MAX_SEPARATE:
        oldest = max(it["age_days"] for it in due)
        return [{"title": i18n.t("loops.producer_decisions_t_attendent", len(due)), "tag": "loops",
                 "body": (i18n.t("loops.la_plus_ancienne_depuis_j", oldest) + " ") + " · ".join(short(it["question"], 60) for it in due[:4]),
                 "url": "/#loops"}]
    return [{"title": i18n.t("loops.producer_depuis_j", it['project'] or i18n.t("loops.decision"), it['age_days']), "tag": f"loop-{it['id']}",
             "body": short(it["question"], 180) + (("\n" + i18n.t("loops.reco", short(it['recommendation'], 120))) if it["recommendation"] else ""),
             "url": "/#loops"} for it in due]


def main(now: dt.datetime | None = None, send=webpush.send_all) -> int:
    now = now or dt.datetime.now().astimezone()
    spec = os.environ.get("MAESTRO_QUIET_HOURS", "22-8")
    if quiet(now.hour, spec):
        print(i18n.t("loops.heures_calmes_h_pas_de_rappel", spec))
        return 0
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    sent = state.get("reminded") or {}
    items = [it for it in open_loops.open_items(now.date()) if not it.get("kind")]  # decisions only: things to do (kind "action") are not reminded
    due = []
    for it in items:
        if it["age_days"] is None or it["age_days"] < 1:
            continue
        lr = open_loops.parse_date(it["last_reminded"])
        if lr and (now.date() - lr).days < 1:
            continue  # Maestro reminded it today
        try:
            if now - dt.datetime.fromisoformat(sent[it["id"]]) < MIN_GAP:
                continue
        except (KeyError, TypeError, ValueError):
            pass
        due.append(it)
    print(i18n.t("loops.element_s_en_attente_d_une", len(items), len(due)))
    delivered = 0
    for msg in messages(due):
        ok, errors = send(msg, topic=msg["tag"])
        delivered = max(delivered, ok)
        print(f"- {msg['title']}: {ok} device(s)" + "".join(f"\n  {e}" for e in errors))
    if due and not delivered:
        print(i18n.t("loops.aucun_appareil_n_a_recu_le"))
    reminded = {it["id"]: sent[it["id"]] for it in items if it["id"] in sent}  # forget closed items
    if delivered:
        for it in due:
            if it["id"]:
                reminded[it["id"]] = now.isoformat(timespec="seconds")
    STATE.write_text(json.dumps({"checked": now.isoformat(timespec="seconds"), "reminded": reminded},
                                indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
