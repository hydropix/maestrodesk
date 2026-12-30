#!/usr/bin/env bash
# MaestroDesk installer: from this clone to a running Producer + desk on a Linux host with systemd.
#
#   ./install.sh [options]              install, or update an existing installation (idempotent)
#   ./install.sh --uninstall            stop and remove the units and the MCP declaration; keep code and data
#
# Modes:
#   --user (default)      the current user owns everything; user units (~/.config/systemd/user) + linger
#   --system [--service-user NAME]
#                         run as root: dedicated user (created if absent, default maestro), system units in
#                         /etc/systemd/system, plus the user units of that user (events, hygiene) + linger
# Options:
#   --instance DIR        instance folder (default ~/maestro-instance of the owner)
#   --voice | --no-voice  dictation module (speech service; downloads a ~700 MB model)
#   --speak | --no-speak  voice that reads the replies (module speak; downloads about 250 MB)
#   --on-failure UNIT     unit started when a service fails (e.g. notify-failure@%n.service); "" = none
#   --sandbox auto|on|off namespace sandbox of the user units (auto: probe); system units are always sandboxed
#   --remote-control NAME Remote Control session name ("" = off)
#   --no-start            enable the units without starting them
#   --no-venv             do not create or update the Python venvs (managed elsewhere)
#   -h, --help
# Choices are saved in <instance>/install.conf and reused on the next run. Never writes sudoers rules.
# Test hook: MAESTRO_UNIT_ETC (system unit folder, default /etc/systemd/system).
set -euo pipefail
export LC_ALL=C.UTF-8

ENGINE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
MAESTRO_BIN=$ENGINE/bin/maestro
MODE='' SVC='' INSTANCE='' START=1 VENV=1 UNINSTALL=0 NOT_STARTED=0 PATH_ADDED=0 NO_LINGER=0
CONF=() MODULES=()

say() { printf '%s\n' "$*"; }
step() { printf '\n== %s\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }
die() { printf 'install.sh: %s\n' "$*" >&2; exit 1; }
usage() { sed -n '2,23p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

while (($#)); do
  case $1 in
    --user) MODE=user ;;
    --system) MODE=system ;;
    --service-user) shift; SVC=${1:?}; CONF+=("SERVICE_USER=$SVC") ;;
    --instance) shift; INSTANCE=${1:?} ;;
    --voice) CONF+=(VOICE=on) MODULES+=("voice on") ;;
    --no-voice) CONF+=(VOICE=off) MODULES+=("voice off") ;;
    --speak) CONF+=(SPEAK=on) MODULES+=("speak on") ;;
    --no-speak) CONF+=(SPEAK=off) MODULES+=("speak off") ;;
    --on-failure) shift; CONF+=("ON_FAILURE=${1-}") ;;
    --sandbox) shift; [[ ${1-} =~ ^(auto|on|off)$ ]] || die "--sandbox expects auto, on or off"; CONF+=("SANDBOX=$1") ;;
    --remote-control) shift; CONF+=("REMOTE_CONTROL=${1-}") ;;
    --no-start) START=0 ;;
    --no-venv) VENV=0 ;;
    --uninstall) UNINSTALL=1 ;;
    -h | --help) usage; exit 0 ;;
    *) usage >&2; die "unknown option: $1" ;;
  esac
  shift
done

# ---------- who owns the installation ----------
[[ $(uname -s) == Linux ]] || die "Linux with systemd required"
if ((!UNINSTALL)); then  # everything that is missing, in one go
  command -v systemctl >/dev/null || die "systemctl not found: Linux with systemd required"
  missing=()
  for t in git curl tmux python3; do command -v "$t" >/dev/null || missing+=("$t"); done
  command -v ssh >/dev/null || missing+=(openssh-client)
  if ((VENV)) && ! python3 -c 'import venv, ensurepip' 2>/dev/null; then missing+=(python3-venv); fi
  ((${#missing[@]})) && die "missing: ${missing[*]} (Debian/Ubuntu: sudo apt-get install ${missing[*]})"
fi
command -v python3 >/dev/null || die "python3 not found (3.11+ required)"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || die "python3 3.11+ required ($(python3 -V 2>&1))"

# The mode of an existing installation is kept: no mode option = the saved one; a different one is refused
saved=${INSTANCE:-${MAESTRO_INSTANCE:-$HOME/maestro-instance}}/install.conf
saved_mode=$( { [[ -r $saved ]] && sed -n 's/^MODE=//p' "$saved" | tail -1; } || true)
if [[ -n $saved_mode && -n $MODE && $MODE != "$saved_mode" ]]; then
  die "this installation is in $saved_mode mode ($saved): run ./install.sh --uninstall first to switch to $MODE mode"
fi
MODE=${MODE:-${saved_mode:-user}}
[[ $MODE == system && $saved_mode == system && $EUID -ne 0 ]] &&
  die "this installation is in system mode ($saved): re-run as root (sudo ./install.sh --system)"
if [[ $MODE == system ]]; then
  ((EUID == 0)) || die "--system must run as root (sudo ./install.sh --system)"
  SVC=${SVC:-maestro}
  if ! id "$SVC" >/dev/null 2>&1; then
    ((UNINSTALL)) && die "user $SVC does not exist"
    step "Creating the user $SVC"
    useradd --create-home --shell /bin/bash "$SVC"
  fi
  OWNER_HOME=$(getent passwd "$SVC" | cut -d: -f6)
  # Everything that lands in the owner's home is done as the owner
  as_owner() { runuser -u "$SVC" -- env HOME="$OWNER_HOME" PATH="$OWNER_HOME/.local/bin:/usr/local/bin:/usr/bin:/bin" "$@"; }
  sysctl_user() { systemctl --user -M "$SVC@" "$@"; }
  runuser -u "$SVC" -- test -r "$MAESTRO_BIN" || die "this clone is not readable by $SVC: clone it where $SVC can read it (e.g. $OWNER_HOME/src)"
  CONF+=("SERVICE_USER=$SVC")
else
  ((EUID != 0)) || die "run as the user who will own MaestroDesk (not root), or use --system"
  SVC=$(id -un)
  OWNER_HOME=$HOME
  # Claude Code and the maestro command are there; Debian adds this folder to PATH at the next login only
  if [[ :$PATH: != *":$HOME/.local/bin:"* ]]; then
    export PATH="$HOME/.local/bin:$PATH"
    PATH_ADDED=1
  fi
  as_owner() { "$@"; }
  sysctl_user() { systemctl --user "$@"; }
fi
INSTANCE=${INSTANCE:-${MAESTRO_INSTANCE:-$OWNER_HOME/maestro-instance}}
export MAESTRO_INSTANCE=$INSTANCE
mb() { as_owner env MAESTRO_INSTANCE="$INSTANCE" python3 "$MAESTRO_BIN" "$@"; }
# Unit files: as root in system mode (/etc/systemd/system), as the owner otherwise
mb_units() { if [[ $MODE == system ]]; then python3 "$MAESTRO_BIN" units "$@"; else mb units "$@"; fi; }

# Units: "<scope> <name> enable|-" lines
unit_list() { mb units --list; }
names() { unit_list | awk -v s="$1" -v w="$2" '$1 == s && (w == "all" || $3 == "enable") { print $2 }'; }

# ---------- uninstall ----------
if ((UNINSTALL)); then
  step "Stopping and removing the units"
  sys_units=$(names system all) user_units=$(names user all)
  # shellcheck disable=SC2086
  [[ -n $sys_units ]] && { systemctl disable --now $sys_units 2>/dev/null || true; }
  # shellcheck disable=SC2086
  [[ -n $user_units ]] && { sysctl_user disable --now $user_units 2>/dev/null || true; }
  mb_units --uninstall
  [[ -n $sys_units ]] && systemctl daemon-reload
  sysctl_user daemon-reload 2>/dev/null || true
  step "Removing the MCP declaration"
  if as_owner bash -c 'command -v claude' >/dev/null 2>&1 && (cd "$OWNER_HOME" && as_owner claude mcp get dispatch >/dev/null 2>&1); then
    (cd "$OWNER_HOME" && as_owner claude mcp remove --scope user dispatch) || warn "claude mcp remove failed"
  fi
  link=$OWNER_HOME/.local/bin/maestro
  if [[ -L $link && $(readlink "$link") == "$MAESTRO_BIN" ]]; then rm -f -- "$link"; fi
  say
  say "Uninstalled. Kept, remove by hand if you want:"
  kept() { [[ ! -e $1 ]] || say "  $1   $2"; }
  for d in dispatch web voice modules maestro; do kept "$OWNER_HOME/$d" "(program)"; done
  kept "$OWNER_HOME/.local/share/maestro-speak" "(voice of --speak)"
  kept "$OWNER_HOME/.dispatch" "(data: tasks, registry, files)"
  kept "$INSTANCE" "(settings)"
  kept "$OWNER_HOME/.config/maestrodesk" "(list of installed units)"
  if [[ $(loginctl show-user "$SVC" -p Linger --value 2>/dev/null) == yes ]]; then
    say "  services of $SVC kept running after logout   (undo: sudo loginctl disable-linger $SVC)"
  fi
  say "  Claude Code, its login and the clone $ENGINE"
  exit 0
fi

# ---------- prerequisites ----------
step "Checking prerequisites ($MODE mode, owner $SVC, home $OWNER_HOME)"
HAVE_CLAUDE=1
as_owner bash -c 'command -v claude' >/dev/null 2>&1 || {
  HAVE_CLAUDE=0
  warn "Claude Code not found for $SVC: install it (curl -fsSL https://claude.ai/install.sh | bash), then re-run install.sh"
}

# ---------- instance and choices ----------
step "Instance $INSTANCE"
mb init
CONF+=("MODE=$MODE")
sets=()
for c in "${CONF[@]}"; do sets+=(--set "$c"); done
mb conf "${sets[@]}" >/dev/null
mb conf | sed 's/^/  /'
VOICE_ON=$(mb conf | sed -n 's/^VOICE=//p')
SPEAK_ON=$(mb conf | sed -n 's/^SPEAK=//p')

# ---------- engine files ----------
step "Engine files"
mb engine --install
as_owner mkdir -p "$OWNER_HOME/.local/bin"
as_owner ln -sfn "$MAESTRO_BIN" "$OWNER_HOME/.local/bin/maestro"

# ---------- venvs ----------
if ((VENV)); then
  step "Python venvs"
  V=$OWNER_HOME/dispatch/.venv
  [[ -x $V/bin/python ]] || as_owner python3 -m venv "$V"
  if as_owner "$V/bin/python" -c 'import cryptography, mcp.server.fastmcp, importlib.metadata as m, sys; sys.exit(m.version("mcp").split(".")[0] != "1")' 2>/dev/null; then
    say "dispatch venv: up to date"
  else
    as_owner "$V/bin/pip" install -q "mcp<2" cryptography # mcp 2.x renamed FastMCP
  fi
  if [[ $VOICE_ON == on ]]; then
    as_owner sh -c "cd '$OWNER_HOME/voice' && sh install.sh"
  fi
  if [[ $SPEAK_ON == on ]]; then
    as_owner env MAESTRO_INSTANCE="$INSTANCE" sh "$OWNER_HOME/modules/speak/install.sh"
  fi
fi

# ---------- modules of the desk that go with --voice, --speak (only when the option is given: config.json is the user's) ----------
if ((${#MODULES[@]})); then
  step "Desk modules"
  for m in "${MODULES[@]}"; do
    # shellcheck disable=SC2086
    mb module $m || true
  done
fi

# ---------- MCP server of the Producer (before its first start: a session only sees the servers declared then) ----------
step "MCP server dispatch"
if ((HAVE_CLAUDE)); then
  if (cd "$OWNER_HOME/maestro" && as_owner claude mcp get dispatch >/dev/null 2>&1); then
    say "already declared"
  else
    (cd "$OWNER_HOME/maestro" && as_owner claude mcp add --scope user dispatch -- \
      "$OWNER_HOME/dispatch/.venv/bin/python" "$OWNER_HOME/dispatch/server.py")
  fi
else
  say "skipped (Claude Code missing)"
fi

# ---------- units ----------
step "systemd units"
# dbus-user-session installed since the user's systemd started: its bus, needed to try the isolation, is not there before a new login
if [[ $MODE == user && ! -S ${XDG_RUNTIME_DIR:-/run/user/$EUID}/bus ]]; then
  { systemctl --user daemon-reload && systemctl --user start dbus.socket; } 2>/dev/null || true
fi
mb_units --install
sys_en=$(names system enable) user_en=$(names user enable)
if [[ -n $user_en ]]; then
  # Without linger, user services stop at logout and do not start at boot
  if [[ $(loginctl show-user "$SVC" -p Linger --value 2>/dev/null) != yes ]]; then
    loginctl enable-linger "$SVC" || NO_LINGER=1
  fi
fi
desk() { if [[ $MODE == system ]]; then systemctl "$@"; else sysctl_user "$@"; fi; }
desk_ran=0
((START && ${#MODULES[@]})) && desk is-active --quiet maestro-web.service && desk_ran=1
now=(--now)
((START)) || now=()
# Past failures are forgotten first (systemd refuses more than 5 starts in 15 min). A unit that does not start is reported
# at the end and does not stop the installation: the others must run, with the new code.
if [[ -n $sys_en ]]; then
  systemctl daemon-reload
  # shellcheck disable=SC2086
  { systemctl reset-failed $sys_en 2>/dev/null || true; systemctl enable "${now[@]}" $sys_en || NOT_STARTED=1; }
fi
if [[ -n $user_en ]]; then
  sysctl_user daemon-reload
  # shellcheck disable=SC2086
  { sysctl_user reset-failed $user_en 2>/dev/null || true; sysctl_user enable "${now[@]}" $user_en || NOT_STARTED=1; }
fi
# A desk that was already running only sees a module and its service after a restart
if ((desk_ran)); then
  desk restart maestro-web.service || NOT_STARTED=1
  say "desk restarted: reload its page"
fi

# ---------- check ----------
step "Check"
mb doctor --offline || true
say
say "Next steps:"
waiting=$(mb status | sed -n 's/^ *Producer waiting: //p')
if [[ -n $waiting ]]; then
  say "  1. Start the Producer, as $SVC: $waiting"
else
  running=1  # a Producer that stops does so in the first seconds, after systemd has said "started"
  for _ in 1 2 3 4 5 6; do
    status=$(mb status)  # not through a pipe: grep -q leaves at the first match, and pipefail would call that a failure
    [[ $status == *'Producer session: running'* ]] || { running=0; break; }
    sleep 1
  done
  if ((running)); then say "  1. The Producer is running (maestro status)"
  elif ((START)); then say "  1. The Producer does NOT run: maestro doctor says why and what to do"
  else say "  1. Start the Producer (maestro status): --no-start was given"; fi
fi
say "  2. Edit $INSTANCE/config.json and $INSTANCE/env/*.env (desk address: env/web.env), then re-run install.sh"
say "  3. maestro doctor   (full check: API, desk, worker PCs)"
if ((PATH_ADDED)); then
  say
  say "The commands maestro and claude are in ~/.local/bin, which is not on the PATH of this terminal. Run:"
  say "  echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> ~/.bashrc && . ~/.bashrc"
fi
((NO_LINGER)) && warn "the services stop when $SVC logs out and do not start at boot. To keep them: sudo loginctl enable-linger $SVC"
((NOT_STARTED)) && warn "a service did not start (message above); everything else is installed. maestro doctor says which one and what to do"
exit 0
