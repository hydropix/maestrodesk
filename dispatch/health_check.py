#!/usr/bin/env python3
"""Daily check of the Claude logins of Maestro and of the worker PCs.

Non-zero exit (=> failure alert via OnFailure) if:
  - Maestro's login has expired or cannot be read;
  - a reachable PC answers with an error, or its login has expired;
  - a PC signed in with a one-year token (docs/worker-token.md) is past its declared end;
  - a reminder (below) reached no device.
Reminder = a login that expires in less than WARN_DAYS days (one-year token: TOKEN_WARN_DAYS): Web Push notification,
at most one per day and per login (~/.dispatch/health-reminder.json), exit 0.
A token without a declared end is only noted.
A PC that is off or unreachable is only noted (no alert: it may legitimately be off).
"""
import base64
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import server  # noqa: E402  (machine registry, remote command construction)
import os as _os  # noqa: E402
import sys as _sys  # noqa: E402
_DISPATCH = _os.environ.get("DISPATCH_CODE") or _os.path.dirname(_os.path.abspath(__file__))  # dispatch/i18n.py: texts of the engine (lot 10a-py)
if _DISPATCH not in _sys.path:
    _sys.path.insert(0, _DISPATCH)
import i18n  # noqa: E402

WARN_DAYS = 5
TOKEN_WARN_DAYS = 14  # one-year token: also the threshold of the badge of the desk (`warn_days` of health.json)
now = dt.datetime.now(dt.timezone.utc)
problems, lines = [], []
reminders = []  # logins that expire soon: {key, text (line of the journal), message (notification)}
REMINDED = server.HOME / "health-reminder.json"  # {key of the login: day of its last notification}
# Read by the web interface. DAILY reading (8 am) of the logins: never the "reachable" state of the moment
# (incident of 2026-12-09: home PC believed offline at 11 am from the 8 am reading) → metrics.json.
status = {"checked": now.isoformat(timespec="seconds"),
          "note": ("Daily check of the Claude logins (8 am) — stale after 10 min for telling whether a machine "
                   "answers: live reachability = ~/.dispatch/metrics.json "
                   "(machines.<name>.offline / at, read every minute, stale after 180 s)"),
          "maestro": {}, "machines": {}}


def days_left(when: dt.datetime) -> float:
    return (when - now).total_seconds() / 86400


# Only the expiry date leaves the PC (never the token): field refreshTokenExpiresAt. A one-year token
# (CLAUDE_CODE_OAUTH_TOKEN) wins over that login: only its presence is tested, its value is never expanded.
TOKEN_MARK = "one-year-token"
EXPIRY_PS = ("$ProgressPreference='SilentlyContinue'; "
             f"if(Test-Path Env:CLAUDE_CODE_OAUTH_TOKEN){{'{TOKEN_MARK}'; exit}}; "
             "$p=Join-Path $env:USERPROFILE '.claude\\.credentials.json'; "
             "if(Test-Path $p){(Get-Content $p -Raw|ConvertFrom-Json).claudeAiOauth.refreshTokenExpiresAt}")


def pc_login(machine: dict) -> tuple[bool, dt.datetime | None]:
    """(signed in with a one-year token, expiry of the classic login). (False, None) = unknown."""
    if machine.get("shell", "cmd") not in ("cmd", "powershell"):
        return False, None
    enc = base64.b64encode(EXPIRY_PS.encode("utf-16-le")).decode()
    try:
        r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", machine["host"],
                            f"powershell -NoProfile -EncodedCommand {enc}"], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return False, None
    if re.search(rf"^\s*{TOKEN_MARK}\s*$", r.stdout, re.M):
        return True, None
    m = re.search(r"^\s*(\d{12,14})\s*$", r.stdout, re.M)
    return False, dt.datetime.fromtimestamp(int(m.group(1)) / 1000, dt.timezone.utc) if m else None


def token_end(machine: dict) -> dt.datetime | None:
    """Declared end of the token: `token_until` (YYYY-MM-DD) of the machine in config.json; None = absent or not a
    date. Noon UTC: the same day in the browser whatever its time zone."""
    try:
        return dt.datetime.strptime(machine.get("token_until"), "%Y-%m-%d").replace(hour=12, tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def token_status(machine: dict) -> dict:
    """What health.json says of a machine signed in with a one-year token."""
    end = token_end(machine)
    return {"login": "token", "warn_days": TOKEN_WARN_DAYS, **({"expires": end.isoformat()} if end else {})}


def expiring(key: str, where: str, account: str | None, exp: dt.datetime, text: str, todo: str) -> None:
    """A login close to its end is a reminder; past its end, it is a failure like any other."""
    if exp <= now:
        problems.append(text)
        return
    n = (exp.astimezone().date() - now.astimezone().date()).days
    when = i18n.t("health.push_aujourdhui") if n < 1 else i18n.t("health.push_demain") if n == 1 else i18n.t("health.push_dans_jours", n)
    who = i18n.t("health.push_compte_machine", account, where) if account else where
    reminders.append({"key": key, "text": text, "message": {
        "title": i18n.t("health.push_titre", when), "body": f"{who}\n{todo}", "tag": f"login-{key}", "url": "/"}})


def notify(message: dict) -> str:
    """Send one reminder to the subscribed devices. Returns why nobody got it, "" if at least one device did."""
    try:
        import webpush
        ok, errors = webpush.send_all(message, ttl=24 * 3600, topic=message["tag"])  # until the next check
    except Exception as e:  # whatever the cause, the reminder must come out another way
        return f"{type(e).__name__}: {e}"
    return "" if ok else " ; ".join(errors) or i18n.t("health.aucun_appareil")


def remind() -> list[str]:
    """Notify each login of `reminders` not notified today. What reached nobody goes to `problems`: the check fails, so
    the failure alert carries it. Returns the lines of the others, for the journal."""
    today = now.astimezone().date().isoformat()
    try:
        saved = json.loads(REMINDED.read_text(encoding="utf-8"))
        sent = {k: d for k, d in saved.items() if d == today}
    except (OSError, ValueError, AttributeError):
        sent = {}
    told = []
    for r in reminders:
        why = "" if r["key"] in sent else notify(r["message"])
        if why:
            problems.append(i18n.t("health.rappel_non_recu", r["text"], why))
            continue
        told.append(i18n.t("health.deja_notifie", r["text"]) if r["key"] in sent else i18n.t("health.notifie", r["text"]))
        sent[r["key"]] = today
    if reminders:
        tmp = REMINDED.with_name(REMINDED.name + ".tmp")
        tmp.write_text(json.dumps(sent, indent=2), encoding="utf-8")
        tmp.replace(REMINDED)
    return told


config = server.load_config()

# 1. Maestro's login (host)
try:
    oauth = json.loads((Path.home() / ".claude/.credentials.json").read_text())["claudeAiOauth"]
    exp = dt.datetime.fromtimestamp(oauth["refreshTokenExpiresAt"] / 1000, dt.timezone.utc)
    left = days_left(exp)
    status["maestro"] = {"state": "ok", "expires": exp.isoformat()}
    lines.append(i18n.t("health.maestro_homelab_connexion_valable_jusqu_", format(exp, '%Y-%m-%d'), format(left, '.0f')))
    if left < WARN_DAYS:
        expiring("maestro", i18n.t("health.push_hote"), server.producer_account(config), exp,
                 i18n.t("health.maestro_homelab_reconnecter_ssh_t_homela", format(exp, '%Y-%m-%d')),
                 i18n.t("health.push_faire_hote"))
except Exception as e:  # file missing or unknown format
    status["maestro"] = {"state": "error"}
    problems.append(i18n.t("health.maestro_homelab_connexion_illisible", e))

# 2. Each PC: mini claude -p
args = ["-p", "--output-format", "stream-json", "--verbose", "--model", "haiku", "--no-session-persistence"]
for name, machine in config["machines"].items():
    local = machine.get("transport") == "local"  # the host: claude and Maestro's login
    cmd = [machine.get("claude", "claude"), *args] if local else \
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", machine["host"],
         server.remote_command(machine, "%USERPROFILE%", args)]
    try:
        r = subprocess.run(cmd, input="Reply with just OK", capture_output=True, text=True, timeout=180,
                           cwd=str(Path.home()) if local else None, env=server.clean_env({}) if local else None)
    except subprocess.TimeoutExpired:
        lines.append(i18n.t("health.pas_de_reponse_en_3_min", name))
        status["machines"][name] = {"state": "timeout"}
        continue
    if r.returncode == 255:  # SSH error: PC off, asleep or off the tailnet
        lines.append(i18n.t("health.injoignable_eteint_non_verifie", name))
        status["machines"][name] = {"state": "offline"}
        continue
    out, quota = None, None
    for line in r.stdout.splitlines():
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if obj.get("type") == "result":
            out = obj
        elif obj.get("type") == "rate_limit_event":
            quota = server.quota_of(obj)
    # Also after an error: `claude auth login` does not repair a PC that uses a token
    token, exp = (False, None) if local else pc_login(machine)
    signed = token_status(machine) if token else {}
    if out is None:
        status["machines"][name] = {"state": "error", **signed}
        problems.append(i18n.t("health.reponse_illisible_de_claude", name, (r.stderr or r.stdout)[-200:].strip()))
        continue
    if out.get("is_error"):
        status["machines"][name] = {"state": "error", **signed}
        problems.append(i18n.t("health.erreur_jeton", name, out.get('result')) if token else
                        i18n.t("health.erreur_lancer_claude_auth_login_sur", name, out.get('result')))
        continue
    msg = f"{name} : OK"
    status["machines"][name] = {"state": "ok", **signed}
    if quota:
        status["machines"][name]["quota"] = {**quota, "at": now.timestamp()}
    if local:  # same login as Maestro, already checked (and reported) at step 1
        if status["maestro"].get("expires"):
            status["machines"][name]["expires"] = status["maestro"]["expires"]
        lines.append(msg + " (" + i18n.t("health.connexion_de_maestro") + ")")
        continue
    if token:
        exp = token_end(machine)
        if exp:
            left = days_left(exp)
            msg += i18n.t("health.jeton_valable", format(exp, '%Y-%m-%d'), format(left, '.0f'))
            if left < TOKEN_WARN_DAYS:
                expiring(f"pc-{name}", name, machine.get("account"), exp,
                         i18n.t("health.jeton_a_renouveler", name, format(exp, '%Y-%m-%d')), i18n.t("health.push_faire_jeton"))
        elif machine.get("token_until"):
            msg += i18n.t("health.jeton_date_illisible", machine["token_until"])
        else:
            msg += i18n.t("health.jeton_sans_date")
    elif exp:
        left = days_left(exp)
        status["machines"][name]["expires"] = exp.isoformat()
        msg += i18n.t("health.connexion_valable_jusqu_au_j", format(exp, '%Y-%m-%d'), format(left, '.0f'))
        if left < WARN_DAYS:
            expiring(f"pc-{name}", name, machine.get("account"), exp,
                     i18n.t("health.connexion_expire_le_lancer_claude_auth", name, format(exp, '%Y-%m-%d')),
                     i18n.t("health.push_faire_pc"))
    lines.append(msg)

(server.HOME / "health.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
told = remind()
print("\n".join(lines))
if told:
    print("\n" + i18n.t("health.rappel") + "\n- " + "\n- ".join(told))
if problems:
    print("\n" + i18n.t("health.a_faire") + "\n- " + "\n- ".join(problems))
    sys.exit(1)
if not told:
    print(("\n" + i18n.t("health.tout_est_en_ordre")))
