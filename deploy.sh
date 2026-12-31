#!/usr/bin/env bash
# Maestro deployment: repository -> running installation (homelab, user maestro).
# Doc: docs/deploy.md
#
#   ./deploy.sh [status]                          state of the installation (read-only, default)
#   ./deploy.sh <group>... [options]              groups: web voice dispatch hook units modules
#       --dry-run       run the checks and list the copies, copy and restart nothing
#       --root DIR      installation root (= DEPLOY_ROOT), e.g. a temporary folder for a trial run
#       --restart       (web group) restart maestro-web and check the pending session-cleanup request; waits for a
#                       cleanup that is resetting the session, not restarted (exit 1) if it does not end
#       --accord        required for dispatch and hook (the Director's approval)
#       --ecraser       allow overwriting an installed file that is "off main" or not recognised
#       --ecarter       set aside (into the backup) the legacy files of the chosen groups unknown to main
#       --force-branch  allow a clone that is not a clean main = origin/main
#       --sans-dispatch (web group) deploy web although the installed dispatch differs from the clone
#   ./deploy.sh rollback <backup> [--accord] [--dry-run] [--restart]
#
# Variables (tests): DEPLOY_ROOT (installation root, default $HOME), DEPLOY_REPO (clone),
# DEPLOY_ETC (system units), DEPLOY_BACKUPS, DEPLOY_PYTHON, DEPLOY_STATE_URL (default: desk_state_url), DEPLOY_RESTART_WEB,
# DEPLOY_USER_SYSTEMCTL, DEPLOY_NO_FETCH=1 (no git fetch), DEPLOY_WAIT (s, wait for the desk),
# DEPLOY_CLEAR_WAIT (s, --restart: wait for a session cleanup in progress, then refuse),
# DEPLOY_INSTANCE (instance folder: install.conf, web-token; default $MAESTRO_INSTANCE or $ROOT/maestro-instance),
# DEPLOY_UNITS_HOME (HOME written into the rendered units, default $ROOT), DEPLOY_TOKEN (desk secret in token mode),
# DEPLOY_BRANCH (reference branch, default: the remote's default branch, else main), DEPLOY_LEGACY_BEFORE (date:
# installed files older than it and unknown to the clone are "legacy"; default: the repository's first commit).
# "main" below = that reference branch.
#
# Units are no longer files of the repository: they are rendered from units/*.in by `bin/maestro units`
# (install.conf of the instance). Paths "rendered/user/<name>" (deployed, units group) and
# "rendered/system/<name>" (system units: never copied here, as before).
set -euo pipefail
export LC_ALL=C.UTF-8

# --root DIR (parsed first: every path derives from it), removed from the arguments
ARGS=()
while (($#)); do
  case $1 in
    --root) (($# >= 2)) || { printf 'Refused: --root needs a folder\n' >&2; exit 1; }; DEPLOY_ROOT=$2; shift 2 ;;
    --root=*) DEPLOY_ROOT=${1#--root=}; shift ;;
    *) ARGS+=("$1"); shift ;;
  esac
done
set -- ${ARGS[@]+"${ARGS[@]}"}

ROOT=${DEPLOY_ROOT:-$HOME}
REPO=${DEPLOY_REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && git rev-parse --show-toplevel)}
ETC=${DEPLOY_ETC:-/etc/systemd/system}
BACKUPS=${DEPLOY_BACKUPS:-$ROOT/deploy-backup}
STATE_FILE=$ROOT/.deployed.json
PY=${DEPLOY_PYTHON:-$HOME/dispatch/.venv/bin/python}
INSTANCE=${DEPLOY_INSTANCE:-${MAESTRO_INSTANCE:-$ROOT/maestro-instance}}
UNITS_HOME=${DEPLOY_UNITS_HOME:-$ROOT}
RESTART_WEB=${DEPLOY_RESTART_WEB:-sudo -n /usr/bin/systemctl restart maestro-web.service}
USER_SYSTEMCTL=${DEPLOY_USER_SYSTEMCTL:-systemctl --user}
WAIT=${DEPLOY_WAIT:-60}
CLEAR_WAIT=${DEPLOY_CLEAR_WAIT:-150}  # longer than the recovery of an interrupted cleanup (RECOVER_MAX of web/session_reset.py)
HELD=0  # 1 = restart not done because of a session cleanup: exit 1
KEEP=10
GROUPS_ALL="web voice dispatch hook units modules"
# dispatch/*.py that act on import (scheduled probes): py_compile only
NO_IMPORT="health_check quota_probe metrics_probe"

# Desk secret for internal calls in token mode (web_auth): DEPLOY_TOKEN, MAESTRO_WEB_TOKEN, else the
# instance's web-token file (plain text; a pbkdf2 hash cannot serve as a token). TOKEN_SRC = where it came from.
TOKEN='' TOKEN_SRC=''
load_token() {
  local t=''
  if [[ -n ${DEPLOY_TOKEN:-} ]]; then t=$DEPLOY_TOKEN TOKEN_SRC='$DEPLOY_TOKEN'
  elif [[ -n ${MAESTRO_WEB_TOKEN:-} ]]; then t=$MAESTRO_WEB_TOKEN TOKEN_SRC='$MAESTRO_WEB_TOKEN'
  elif [[ -r $INSTANCE/web-token ]]; then t=$(<"$INSTANCE/web-token") TOKEN_SRC="\$(cat $INSTANCE/web-token)"
  fi
  t=${t#"${t%%[![:space:]]*}"}; t=${t%"${t##*[![:space:]]}"}
  if [[ $t == pbkdf2_sha256\$* ]]; then t='' TOKEN_SRC=''; fi
  TOKEN=$t
}
load_token

# /api/state of the desk, where the desk really listens: DEPLOY_STATE_URL, else the setting desk_url (registry
# $ROOT/.dispatch/config.json, MAESTRO_DESK_URL, instance config.json), else the first address of MAESTRO_WEB_BIND
# and MAESTRO_WEB_PORT (environment, then $INSTANCE/env/web.env, the unit's EnvironmentFile), else 127.0.0.1:8740.
# A wildcard bind (0.0.0.0, ::) is reached on loopback.
desk_state_url() {
  if [[ -n ${DEPLOY_STATE_URL:-} ]]; then printf '%s' "$DEPLOY_STATE_URL"; return; fi
  MAESTRO_INSTANCE=$INSTANCE python3 - "$REPO/dispatch/settings.py" "$ROOT/.dispatch/config.json" "$INSTANCE/env/web.env" <<'EOF' 2>/dev/null || printf 'http://127.0.0.1:8740/api/state'
import importlib.util, json, os, shlex, sys
url = ""
try:
    spec = importlib.util.spec_from_file_location("maestro_settings", sys.argv[1])
    st = importlib.util.module_from_spec(spec); spec.loader.exec_module(st)
    try:
        cfg = json.load(open(sys.argv[2], encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    url = str(st.get("desk_url", cfg if isinstance(cfg, dict) else {}) or "").strip().rstrip("/")
except Exception:
    pass
if not url:
    env = {}
    try:
        for line in open(sys.argv[3], encoding="utf-8"):
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                v = shlex.split(v)[0] if v.strip() else ""
                env[k.strip()] = v
    except (OSError, ValueError):
        pass
    get = lambda k, d: os.environ.get(k) or env.get(k) or d
    binds = [b.strip() for b in get("MAESTRO_WEB_BIND", "127.0.0.1").split(",") if b.strip()] or ["127.0.0.1"]
    host = binds[0]
    if host in ("0.0.0.0", "::", "[::]", "*"):
        host = "127.0.0.1"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    url = f"http://{host}:{get('MAESTRO_WEB_PORT', '8740')}"
print(url + "/api/state", end="")
EOF
}
STATE_URL=$(desk_state_url)

# curl to the desk; the Authorization header goes through an anonymous config file (not visible in `ps`)
curl_desk() {
  local esc=${TOKEN//\\/\\\\}; esc=${esc//\"/\\\"}
  if [[ -n $TOKEN ]]; then curl -K <(printf 'header = "Authorization: Bearer %s"\n' "$esc") "$@"; else curl "$@"; fi
}

# Recovery command shown to the Director (the secret is never written: it is read again when the command runs)
reset_cmd() {
  local auth=''
  [[ -n $TOKEN_SRC ]] && auth=" -H \"Authorization: Bearer $TOKEN_SRC\""
  printf "curl -s -X POST -H 'X-Maestro: 1'%s -H 'Content-Type: application/json' -d '{\"action\":\"request\"}' %s/session/reset" "$auth" "${STATE_URL%/state}"
}

say() { printf '%s\n' "$*"; }
die() { printf 'Refused: %s\n' "$*" >&2; exit 1; }
g() { git -C "$REPO" "$@"; }
short() { local p=$1; [[ $ROOT == "$HOME" ]] && p=${p/#$HOME/\~}; printf '%s' "$p"; }

# Repository path (or "rendered/...", a rendered unit) -> G (group, "director" = never deployed here, empty = ignored), DEST, MODE
classify() {
  local f=$1
  G='' DEST='' MODE=644
  case $f in
    web/static/*/*) ;;
    web/static/*) G=web DEST=$ROOT/$f ;;
    web/*/*) ;;
    web/*.py|web/*.json) G=web DEST=$ROOT/$f ;;
    voice/*/*) ;;
    voice/*) G=voice DEST=$ROOT/$f ;;
    dispatch/config.example.json|dispatch/*/*) ;;
    prompts/*/*/*|i18n/*/*) ;;
    prompts/*.md|prompts/*/*.md) G=dispatch DEST=$ROOT/dispatch/$f ;;  # instruction templates: ~/dispatch/prompts/ (lot 4)
    i18n/*.json) G=dispatch DEST=$ROOT/dispatch/$f ;;  # engine text catalogues: ~/dispatch/i18n/ (dispatch/i18n.py, lot 10a-py)
    dispatch/*) G=dispatch DEST=$ROOT/$f; [[ $f == *.sh ]] && MODE=755 ;;
    maestro/.claude/hooks/*/*) ;;
    maestro/.claude/hooks/*) G=hook DEST=$ROOT/$f MODE=755 ;;
    maestro/.claude/settings.json) G=director DEST=$ROOT/$f ;;
    rendered/producer/CLAUDE.md) G=director DEST=$ROOT/maestro/CLAUDE.md ;;  # Producer prompt = prompts/producer.md + instance overlay (dispatch/prompts.py)
    modules/*/static/*/*) ;;
    modules/*/static/*) G=modules DEST=$ROOT/$f ;;  # desk assets of a module (manifest `static`, served by web/modhost.py)
    modules/*/*/*) ;;
    modules/*/*) G=modules DEST=$ROOT/$f ;;
    rendered/user/*) G=units DEST=$ROOT/.config/systemd/user/${f#rendered/user/} ;;
    rendered/system/*) G=director DEST=$ETC/${f#rendered/system/} ;;
  esac
  return 0
}

# Path relative to the installation root -> repository path
repo_path() { case $1 in .config/systemd/user/*) printf 'rendered/user/%s' "${1#.config/systemd/user/}" ;; dispatch/prompts/*|dispatch/i18n/*) printf '%s' "${1#dispatch/}" ;; *) printf '%s' "$1" ;; esac; }

# Parts of core.py (docs/architecture.md#parts-of-corepy): repository paths, read in the _part("...") calls of the files given
core_parts() { { cat -- "$@" 2>/dev/null || true; } | sed -nE 's|^([A-Za-z_]+ = )?_part\("([A-Za-z0-9_]+)"\).*|dispatch/\2.py|p' | sort -u; }

# Array named $1 (repository paths): core.py moved to the end. The MCP server only watches core.py and remembers a failed
# load until it changes again: when it changes, its parts and siblings must be in place.
core_last() {
  local -n paths=$1
  local f rest=() last=()
  for f in ${paths[@]+"${paths[@]}"}; do if [[ $f == dispatch/core.py ]]; then last+=("$f"); else rest+=("$f"); fi; done
  paths=(${rest[@]+"${rest[@]}"} ${last[@]+"${last[@]}"})
}

# Paths copied (or to copy, dry=1), dispatch group only: the installed core.py is dated now if one of its parts is among them
# or newer than it (copy cut before this step), or itself (a rollback keeps the dates: the MCP server may have loaded that
# date with other parts). TOUCHED=1: dated because of a part.
core_touch() {
  TOUCHED=0
  local f core=$ROOT/dispatch/core.py parts
  parts=$(core_parts "$core")
  [[ -n $parts ]] || return 0
  if [[ " $* " == *" dispatch/core.py "* ]]; then ((dry)) || touch -- "$core"; return 0; fi
  for f in $parts; do
    [[ " $* " == *" $f "* || $ROOT/$f -nt $core ]] || continue
    TOUCHED=1
    ((dry)) || touch -- "$core"
    say "dispatch/core.py: date refreshed, one of its parts changes$( ((dry)) && printf ' (dry run)')"; return 0
  done
}

# Source file of a path: rendered units in $RENDER, everything else in the clone
srcfile() { if [[ $1 == rendered/* ]]; then printf '%s/%s' "$RENDER" "$1"; else printf '%s/%s' "$REPO" "$1"; fi; }

# Units: templates units/*.in rendered by `bin/maestro units` (install.conf of the instance) into $RENDER/rendered/<scope>/<name>.
# RENDERED = their "rendered/..." paths. Rendering starts from the clone's working tree (= clean main, else --force-branch).
RENDER='' RENDERED=()
render_units() {
  [[ -n $RENDER ]] && return 0
  [[ -f $REPO/bin/maestro && -d $REPO/units ]] || die "bin/maestro or units/ missing from the clone: units cannot be rendered"
  RENDER=$(mktemp -d -t maestro-render.XXXXXX)
  local out
  if ! out=$(MAESTRO_ENGINE=$REPO MAESTRO_INSTANCE=$INSTANCE python3 "$REPO/bin/maestro" units \
               --out "$RENDER/rendered" --home "$UNITS_HOME" --etc "$ETC" 2>&1); then
    die "rendering of the units failed (bin/maestro units): $out"
  fi
  # Producer prompt, assembled like on the host: engine template + $INSTANCE/producer.md (never copied by this script)
  mkdir -p "$RENDER/rendered/producer"
  if ! out=$(MAESTRO_INSTANCE=$INSTANCE python3 "$REPO/dispatch/prompts.py" producer -o "$RENDER/rendered/producer/CLAUDE.md" 2>&1); then
    die "rendering of the Producer prompt failed (dispatch/prompts.py producer): $out"
  fi
  mapfile -t RENDERED < <(cd "$RENDER" && find rendered -type f | LC_ALL=C sort)
}

# Reference branch: DEPLOY_BRANCH, else the remote's default branch (origin/HEAD), else main
BRANCH=''
ref_branch() {
  if [[ -n ${DEPLOY_BRANCH:-} ]]; then BRANCH=$DEPLOY_BRANCH; return; fi
  local h; h=$(g symbolic-ref -q --short refs/remotes/origin/HEAD 2>/dev/null || true)
  BRANCH=${h#origin/}; BRANCH=${BRANCH:-main}
}

main_ref() {
  if g rev-parse --verify -q "origin/$BRANCH" >/dev/null; then echo "origin/$BRANCH"; else echo "$BRANCH"; fi
}

fetch() {
  ref_branch
  [[ -n ${DEPLOY_NO_FETCH:-} ]] && return 0
  g remote get-url origin >/dev/null 2>&1 || return 0
  timeout 30 git -C "$REPO" fetch -q origin "$BRANCH" 2>/dev/null || say "Warning: git fetch failed, origin/$BRANCH may be old."
}

# Legacy cutoff (epoch): DEPLOY_LEGACY_BEFORE (any `date -d` value), else the first commit of $REF. Nothing deployed
# from this repository can be older (install -D stamps the copy time): an older file unknown to the clone comes from
# a previous installation (other repository, separate history).
CUTOFF=''
legacy_cutoff() {
  [[ -n $CUTOFF ]] && return 0
  if [[ -n ${DEPLOY_LEGACY_BEFORE:-} ]]; then
    CUTOFF=$(date -d "$DEPLOY_LEGACY_BEFORE" +%s 2>/dev/null) || die "DEPLOY_LEGACY_BEFORE: date not understood: $DEPLOY_LEGACY_BEFORE"
  else
    CUTOFF=$(g log --max-parents=0 --format=%ct "$REF" | sort -n | head -1)
  fi
  CUTOFF=${CUTOFF:-0}
}

# Last recorded deployment of a repository path ($ROOT/.dispatch/deploys.jsonl): "<commit> (<branch>) on <at>", or nothing
deployed_from() {
  local log=$ROOT/.dispatch/deploys.jsonl
  [[ -f $log ]] || return 0
  python3 - "$log" "$1" <<'EOF' 2>/dev/null || true
import json, sys
last = None
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    try:
        d = json.loads(line)
    except ValueError:
        continue
    if isinstance(d, dict) and sys.argv[2] in (d.get("fichiers") or []):
        last = d
if last:
    print(f"{last.get('commit')} ({last.get('branche', '?')}) on {last.get('at')}", end="")
EOF
}

# A file unknown to the clone: ORIGIN = "herite" (older than the cutoff) or "inconnu"; ORIGIN_INFO = what is known
legacy_of() {
  local f=$1 dest=$2 mt from
  legacy_cutoff
  mt=$(stat -c %Y "$dest")
  from=$(deployed_from "$f")
  ORIGIN_INFO="dated $(date -d "@$mt" '+%Y-%m-%d %H:%M')${from:+, last deployed from $from}"
  if ((mt < CUTOFF)); then ORIGIN=herite; else ORIGIN=inconnu; fi
}

# Installed file $2 (repository path $1) against the history of $REF:
# ORIGIN = "main" (identical), "ancienne : <h> <n>" (version of a commit of main), "hors" (a version this clone knows,
# not on main: unmerged branch), "herite" (previous installation: a version from a history separate from main, or
# unknown to the clone and older than the cutoff),
# "inconnu" (unknown to the clone: local edit, or deployed from a commit this clone does not have)
origin_of() {
  local f=$1 dest=$2 h line c='' n=0 tip
  if [[ $f == rendered/* ]]; then  # rendered unit: no git history, only identical to the rendering or not
    if cmp -s "$(srcfile "$f")" "$dest"; then ORIGIN=main; else ORIGIN=rendu; fi
    return
  fi
  h=$(git -C "$REPO" hash-object --path="$f" "$dest")
  tip=$(g rev-parse -q --verify "$REF:$f" 2>/dev/null || true)
  if [[ $h == "$tip" ]]; then ORIGIN=main; return; fi
  while IFS= read -r line; do
    # -m: a merge is listed once per parent, with its diff against each (a version born in the merge itself:
    # two branches that changed the same file, a conflict resolution); counted once
    if [[ $line =~ ^[0-9a-f]{40}$ ]]; then [[ ${line:0:7} == "$c" ]] || n=$((n + 1)); c=${line:0:7}
    elif [[ $line == :* ]]; then
      read -r _ _ _ blob _ <<<"$line"
      if [[ $blob == "$h" ]]; then ORIGIN="ancienne : $c $((n - 1))"; return; fi
    fi
  done < <(g log -n 200 -m --format=%H --raw --no-abbrev "$REF" -- "$f")
  if g cat-file -e "$h" 2>/dev/null; then  # known to the clone: from a branch that shares history with $REF?
    local c2 first='' shared=0
    while IFS= read -r c2; do
      [[ -n $first ]] || first=$c2
      if g merge-base "$c2" "$REF" >/dev/null 2>&1; then shared=1; break; fi
    done < <(g log --all --format=%H --find-object="$h" 2>/dev/null)
    if ((shared)); then ORIGIN=hors; return; fi
    if [[ -n $first ]]; then ORIGIN=herite ORIGIN_INFO="separate history, commit ${first:0:7}"; return; fi
  fi
  legacy_of "$f" "$dest"
}

origin_text() {
  case $ORIGIN in
    main) printf 'same as main' ;;
    ancienne*) set -- $ORIGIN; printf 'old version of main (%s, %s newer commit(s) on this file)' "$3" "$4" ;;
    hors) printf 'OFF MAIN (version of another branch of this clone: unmerged work?)' ;;
    herite) printf 'legacy (previous installation; %s): replaced without --ecraser' "$ORIGIN_INFO" ;;
    inconnu) printf 'NOT RECOGNISED (unknown to this clone: local edit, or deployed from elsewhere; %s)' "$ORIGIN_INFO" ;;
    rendu) printf 'differs from the rendered templates (unit edited by hand, or template / install.conf changed)' ;;
  esac
}

last_deploy() {  # group -> "last deployment ..." or nothing
  [[ -f $STATE_FILE ]] || return 0
  python3 - "$STATE_FILE" "$1" <<'EOF' 2>/dev/null || true
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8")).get(sys.argv[2])
if d:
    print(f"last deployment: {d.get('commit')} ({d.get('branche', '?')}) on {d.get('at')}, {len(d.get('fichiers') or [])} file(s)")
EOF
}

# ---------- status ----------

status() {
  fetch
  REF=$(main_ref)
  render_units
  local tip branch f grp files
  tip=$(g rev-parse --short "$REF")
  branch=$(g symbolic-ref -q --short HEAD || echo "detached")
  say "Reference: $REF $tip — clone $REPO ($branch) — installation $(short "$ROOT")"
  mapfile -t files < <(g ls-tree -r --name-only "$REF"; printf '%s\n' ${RENDERED[@]+"${RENDERED[@]}"})
  for grp in $GROUPS_ALL director; do
    local same=0 diff=() absent=() line
    for f in "${files[@]}"; do
      classify "$f"; [[ $G == "$grp" ]] || continue
      if [[ ! -e $DEST ]]; then absent+=("$f → $(short "$DEST")"); continue; fi
      origin_of "$f" "$DEST"
      if [[ $ORIGIN == main ]]; then same=$((same + 1)); else diff+=("$f: $(origin_text)"); fi
    done
    if [[ $grp == director ]]; then
      say "To be done by the Director (never deployed by this script; restart maestro = conversation interrupted):"
      if [[ -f $INSTANCE/producer.md ]]; then
        say "  (Producer prompt: MAESTRO_INSTANCE=$INSTANCE python3 ~/dispatch/prompts.py producer -o ~/maestro/CLAUDE.md, after the dispatch group)"
      else  # without the overlay, the generic template would replace the Director's prompt
        say "  (Producer prompt: $INSTANCE/producer.md missing, do not regenerate ~/maestro/CLAUDE.md: the generic template would replace the prompt in place)"
      fi
      ((${#diff[@]} + ${#absent[@]})) || say "  nothing: $same identical"
    else
      line="$grp: $same identical, ${#diff[@]} different, ${#absent[@]} missing"
      local last; last=$(last_deploy "$grp"); [[ -n $last ]] && line+=" — $last"
      say "$line"
    fi
    for line in "${diff[@]}"; do say "  different: $line"; done
    for line in "${absent[@]}"; do say "  missing: $line"; done
  done
  leftovers
  local p
  if ((${#LEGACY[@]})); then
    say "Installed, unknown to $REF, legacy (older than $(date -d "@$CUTOFF" '+%Y-%m-%d %H:%M'): previous installation; unused by this version, set aside into a backup by ./deploy.sh <group> --ecarter):"
    for p in "${LEGACY[@]}"; do say "  $p"; done
  fi
  if ((${#UNKNOWN[@]})); then
    say "Installed, unknown to $REF, NOT RECOGNISED (unmerged branch, file added by hand?): check before anything"
    for p in "${UNKNOWN[@]}"; do say "  $p"; done
  fi
  return 0
}

# Installed files that $REF does not know: LEGACY (older than the cutoff) and UNKNOWN (module of an unmerged
# branch, file added by hand...). Nothing is ever deleted here.
LEGACY=() UNKNOWN=()
leftovers() {
  local p rel
  LEGACY=() UNKNOWN=()
  legacy_cutoff
  for p in "$ROOT"/web/*.py "$ROOT"/web/static/* "$ROOT"/dispatch/*.py "$ROOT"/dispatch/*.sh \
           "$ROOT"/voice/*.py "$ROOT"/modules/*/*; do
    [[ -f $p && $p != *.bak* ]] || continue
    rel=${p#"$ROOT"/}
    g cat-file -e "$REF:$rel" 2>/dev/null && continue
    if (($(stat -c %Y "$p") < CUTOFF)); then LEGACY+=("$rel"); else UNKNOWN+=("$rel"); fi
  done
}

# ---------- checks ----------

STAGE=''
cleanup() {
  [[ -n $STAGE && -d $STAGE ]] && rm -rf "$STAGE"
  [[ -n $RENDER && -d $RENDER ]] && rm -rf "$RENDER"
  return 0
}
trap cleanup EXIT

# Tree of what will run after the copy: chosen groups = source, other web/dispatch files = installed
stage() {
  local f
  STAGE=$(mktemp -d -t maestro-deploy.XXXXXX)
  mkdir -p "$STAGE/tree" "$STAGE/home" "$STAGE/pyc"
  for f in $(g ls-files web dispatch prompts i18n); do
    classify "$f"; [[ $G == web || $G == dispatch ]] || continue
    if [[ -e $DEST ]]; then install -D -m 644 "$DEST" "$STAGE/tree/$f"; else install -D -m 644 "$REPO/$f" "$STAGE/tree/$f"; fi
  done
  for f in "$@"; do install -D -m 644 "$(srcfile "$f")" "$STAGE/tree/$f"; done
}

# Checks on the prepared tree; $1 = full (+ STATIC_FILES and import) or basic, then the repository paths
check() {
  local mode=$1; shift
  local f py=() js=() sh=() fail=0 out web=0 dis=0
  for f in "$@"; do
    case $f in
      *.py) py+=("$STAGE/tree/$f") ;;
      *.json|*.webmanifest) js+=("$f") ;;
      *.sh) sh+=("$f") ;;
    esac
    [[ $f == web/* ]] && web=1
    [[ $f == dispatch/* || $f == prompts/* || $f == i18n/* ]] && dis=1
  done
  if [[ ! -x $PY ]]; then say "venv python not found: $PY"; return 1; fi
  if ((${#py[@]})); then
    if ! out=$(cd "$STAGE/home" && PYTHONPYCACHEPREFIX="$STAGE/pyc" "$PY" -m py_compile "${py[@]}" 2>&1); then
      say "py_compile failed:"; say "${out//$STAGE\/tree\//}"; fail=1
    fi
  fi
  for f in "${js[@]}"; do
    if ! out=$("$PY" -m json.tool "$STAGE/tree/$f" 2>&1 >/dev/null); then say "invalid JSON: $f: $out"; fail=1; fi
  done
  for f in "${sh[@]}"; do
    local shell=sh; head -1 "$STAGE/tree/$f" | grep -q bash && shell=bash
    if ! out=$($shell -n "$STAGE/tree/$f" 2>&1); then say "invalid shell script: $f: $out"; fail=1; fi
  done
  [[ $mode == full ]] || return $fail
  ((web)) && { static_check || fail=1; }
  if ((fail == 0)); then
    ((dis || web)) && { import_check "$dis" "$web" || fail=1; }
  fi
  return $fail
}

# web/static/* <=> STATIC_FILES of web/app.py, and "/x.js" paths cited by the static files
static_check() {
  local list=()
  mapfile -t list < <(cd "$STAGE/tree/web/static" 2>/dev/null && ls -1A)
  python3 - "$STAGE/tree/web/app.py" "$STAGE/tree/web/static" "${list[@]}" <<'EOF'
import ast, re, sys
from pathlib import Path
app, static, present = sys.argv[1], Path(sys.argv[2]), set(sys.argv[3:])
val = None
for n in ast.parse(Path(app).read_text(encoding="utf-8")).body:
    if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "STATIC_FILES" for t in n.targets):
        val = ast.literal_eval(n.value)
if not isinstance(val, dict):
    sys.exit(print("STATIC_FILES not found in web/app.py") or 1)
listed = {v[0] for v in val.values()}
errors = [f"web/static/{n} missing from STATIC_FILES (served as 404)" for n in sorted(present - listed)]
errors += [f"STATIC_FILES lists {n}, missing from web/static" for n in sorted(listed - present)]
ref = re.compile(r"""["'(](/[A-Za-z0-9_.-]+\.(?:js|css|svg|png|webmanifest|ico))[?#"')]""")
for name in sorted(present):
    if name.rsplit(".", 1)[-1] in ("html", "js", "css", "webmanifest"):
        for path in sorted(set(ref.findall((static / name).read_text(encoding="utf-8", errors="replace")))):
            if path not in val:
                errors.append(f"web/static/{name} cites {path}, missing from STATIC_FILES")
for e in errors:
    print(e)
sys.exit(1 if errors else 0)
EOF
}

# Import in a separate process, temporary HOME, cleared environment: no effect on the real state
import_check() {
  local dis=$1 web=$2 mods=() f m out fail=0
  local envs=(env -i "HOME=$STAGE/home" "PATH=/usr/bin:/bin" "LANG=C.UTF-8" "PYTHONDONTWRITEBYTECODE=1"
              "DISPATCH_HOME=$STAGE/home/.dispatch" "DISPATCH_CODE=$STAGE/tree/dispatch")
  if ((dis)); then
    for f in "$STAGE"/tree/dispatch/*.py; do
      m=$(basename "$f" .py); [[ " $NO_IMPORT " == *" $m "* ]] || mods+=("$m")
    done
    if ! out=$(cd "$STAGE/home" && timeout 60 "${envs[@]}" "$PY" -I -c '
import importlib, sys
sys.path.insert(0, sys.argv[1])
for m in sys.argv[2:]:
    importlib.import_module(m)
' "$STAGE/tree/dispatch" "${mods[@]}" 2>&1); then
      say "Import of dispatch failed (${mods[*]}):"; say "$(tail -n 15 <<<"${out//$STAGE\/tree\//}")"; fail=1
    fi
  fi
  if ((web)); then
    if ! out=$(cd "$STAGE/home" && timeout 60 "${envs[@]}" "$PY" -I -c '
import sys
sys.path.insert(0, sys.argv[1])
import app
' "$STAGE/tree/web" 2>&1); then
      say "Import of web/app.py failed:"; say "$(tail -n 15 <<<"${out//$STAGE\/tree\//}")"; fail=1
    fi
  fi
  return $fail
}

# ---------- copy ----------

new_backup() {
  local b n=1
  mkdir -p "$BACKUPS"
  b=$BACKUPS/$(date +%Y%m%d-%H%M%S)
  while [[ -e $b ]]; do n=$((n + 1)); b=$BACKUPS/$(date +%Y%m%d-%H%M%S)-$n; done
  mkdir -p "$b"; printf '%s' "$b"
}

prune_backups() {
  local all=() i
  mapfile -t all < <(find "$BACKUPS" -mindepth 1 -maxdepth 1 -type d -regextype posix-extended \
                       -regex '.*/[0-9]{8}-[0-9]{6}[^/]*' -printf '%f\n' | sort)
  for ((i = 0; i < ${#all[@]} - KEEP; i++)); do rm -rf "${BACKUPS:?}/${all[i]}"; done
}

# Backup then copy; $1 = commit label, then repository paths (or rendered/...). ASIDE = installed legacy files to
# move into the backup (--ecarter; a rollback puts them back). Sets COPIED (repository paths), BACKUP.
ASIDE=()
PARTS=''
install_files() {
  local label=$1; shift
  local f rel new=() old
  BACKUP=$(new_backup)
  for f in ${ASIDE[@]+"${ASIDE[@]}"}; do install -D -p -m "$(stat -c %a "$ROOT/$f")" "$ROOT/$f" "$BACKUP/$f"; done
  for f in "$@"; do
    classify "$f"; rel=${DEST#"$ROOT"/}
    if [[ -e $DEST ]]; then old=$(stat -c %a "$DEST"); install -D -p -m "$old" "$DEST" "$BACKUP/$rel"
    else new+=("$rel"); fi
  done
  ASIDE_LIST=$(printf '%s\n' ${ASIDE[@]+"${ASIDE[@]}"}) python3 - "$BACKUP/DEPLOY-INFO.json" "$label" ${new[@]+"${new[@]}"} <<'EOF'
import json, os, sys
aside = [x for x in os.environ.get("ASIDE_LIST", "").split("\n") if x]
json.dump({"source": sys.argv[2], "nouveaux": sys.argv[3:], **({"ecartes": aside} if aside else {})},
          open(sys.argv[1], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
EOF
  COPIED=()
  for f in "$@"; do
    classify "$f"
    if ! install -D -m "$MODE" "$(srcfile "$f")" "$DEST"; then
      say "Copy interrupted on $f. Roll back: $0 rollback $(basename "$BACKUP")"; exit 1
    fi
    COPIED+=("$f")
  done
  for f in ${ASIDE[@]+"${ASIDE[@]}"}; do rm -f -- "${ROOT:?}/$f"; done
  prune_backups
}

# Hooks of the Producer put in place by this script: reference of the watch updated, no alert (docs/guards.md)
watch_accept() {
  local f list=()
  for f in "$@"; do classify "$f"; [[ $G == hook ]] && list+=("$DEST"); done
  ((${#list[@]})) || return 0
  HOME=$ROOT DISPATCH_HOME=$ROOT/.dispatch python3 "$REPO/dispatch/producer_watch.py" --accept "${list[@]}" ||
    say "Warning: reference of the Producer's watch not updated (one alert will follow)"
  return 0
}

record() {  # commit branch files... -> .deployed.json, per group
  local commit=$1 branch=$2; shift 2
  local f pairs=()
  for f in "$@"; do classify "$f"; pairs+=("$G" "$f"); done
  ASIDE_LIST=$(printf '%s\n' ${ASIDE[@]+"${ASIDE[@]}"}) python3 - "$STATE_FILE" "$commit" "$branch" "$BACKUP" ${pairs[@]+"${pairs[@]}"} <<'EOF'
import datetime as dt, json, os, sys
path, commit, branch, backup, rest = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]
try:
    state = json.load(open(path, encoding="utf-8"))
except (OSError, ValueError):
    state = {}
at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
aside = [x for x in os.environ.get("ASIDE_LIST", "").split("\n") if x]
groups = {}
for g, f in zip(rest[::2], rest[1::2]):
    groups.setdefault(g, []).append(f)
for g, files in groups.items():
    state[g] = {"commit": commit, "branche": branch, "at": at, "fichiers": files, "sauvegarde": os.path.basename(backup)}
tmp = path + ".tmp"
with open(tmp, "w", encoding="utf-8") as fh:
    json.dump(state, fh, ensure_ascii=False, indent=1)
os.replace(tmp, path)
# History for the desk journal: one line per deployment or rollback, never rewritten
log = os.path.join(os.path.dirname(path), ".dispatch", "deploys.jsonl")
os.makedirs(os.path.dirname(log), exist_ok=True)
with open(log, "a", encoding="utf-8") as fh:
    fh.write(json.dumps({"at": at, "groupes": list(groups), "commit": commit, "branche": branch,
                         "fichiers": rest[1::2], "sauvegarde": os.path.basename(backup),
                         **({"ecartes": aside} if aside else {})}, ensure_ascii=False) + "\n")
EOF
}

# ---------- after the copy ----------

session_of() {  # "step mode" of the cleanup request, or nothing if /api/state does not answer
  curl_desk -s -m 5 "$STATE_URL" 2>/dev/null | python3 -c '
import json, sys
s = json.load(sys.stdin).get("session") or {}
print(json.dumps(s.get("step")), s.get("mode"))' 2>/dev/null || true
}

restart_web() {
  local before after i
  before=$(session_of)
  [[ -n $before ]] || say "Warning: /api/state does not answer ($STATE_URL$([[ -n $TOKEN ]] || printf ', no token: token mode?')), cleanup request cannot be checked."
  if [[ ${before%% *} == '"clearing"' ]]; then
    say "Session cleanup in progress: waiting for its end (${CLEAR_WAIT} s at most)"
    local end=$((SECONDS + CLEAR_WAIT))
    while ((SECONDS < end)); do
      sleep 1; after=$(session_of)
      # no answer: not a proof that it is over
      if [[ -n $after ]]; then before=$after; [[ ${before%% *} == '"clearing"' ]] || break; fi
    done
    if [[ ${before%% *} == '"clearing"' ]]; then
      HELD=1
      say "Restart NOT done: the session cleanup is still in progress after ${CLEAR_WAIT} s. The files are in place: once it is over, ./deploy.sh web --restart"
      return 1
    fi
    after=''
  fi
  say "Restart: $RESTART_WEB"
  if ! $RESTART_WEB; then
    say "Restart refused (sudo?): to be done by an administrator (sudo): sudo systemctl restart maestro-web"
    return 1
  fi
  for ((i = 0; i < WAIT; i++)); do after=$(session_of); [[ -n $after ]] && break; sleep 1; done
  if [[ -z $after ]]; then say "maestro-web does not answer after ${WAIT} s: check (journalctl -u maestro-web)."; return 1; fi
  say "maestro-web answers. session before: ${before:-?}; after: $after"
  if [[ -n $before && ${before%% *} != null && ${after%% *} == null ]]; then
    say "Cleanup request lost: make it again: $(reset_cmd)"
  fi
  return 0
}

after_steps() {  # repository paths copied; $PARTS = parts of core.py; $RESTARTED = 1 if maestro-web has just been restarted
  local f web=0 voice=0 ev=0 rc=0 hot=0 inst=0 units=() hook=0
  for f in "$@"; do
    [[ " $PARTS " == *" $f "* ]] && f=dispatch/core.py  # a part: same steps as core.py
    case $f in
      web/*) web=1 ;;
      voice/install.sh|voice/requirements.txt) voice=1 inst=1 ;;
      voice/*) voice=1 ;;
      dispatch/core.py|dispatch/settings.py|dispatch/prompts.py|dispatch/i18n.py|dispatch/filepaths.py|dispatch/pushfiles.py|dispatch/guard.py|dispatch/decision_card.py) hot=1 web=1 ev=1 ;;
      dispatch/server.py) rc=1 web=1 ;;
      dispatch/open_loops.py) web=1 ev=1 ;;
      dispatch/tmuxscreen.py) web=1 ev=1 ;;
      dispatch/webpush.py) web=1 ;;
      dispatch/events.py|dispatch/producer_watch.py|dispatch/ci_watch.py) ev=1 ;;
      maestro/.claude/hooks/*) hook=1 ;;
      modules/*) web=1 ev=1 ;;
      rendered/user/*) units+=("${f#rendered/user/}") ;;
    esac
  done
  say "Next:"
  if ((web)); then
    if [[ ${RESTARTED:-0} == 1 ]]; then say "  maestro-web: restarted"
    else say "  maestro-web: sudo -n /usr/bin/systemctl restart maestro-web.service (or --restart with the web group)"; fi
  fi
  ((inst)) && say "  voice: run the installation again: cd ~/voice && sh install.sh"
  ((voice)) && say "  maestro-voice: sudo -n /usr/bin/systemctl restart maestro-voice.service"
  ((hot)) && say "  core.py${PARTS:+ (and its parts: ${PARTS//dispatch\//})}, settings.py, prompts.py, i18n.py, filepaths.py, pushfiles.py, guard.py, decision_card.py: hot-reloaded at the next tool call; check there is no \"new version in error\" warning"
  ((ev)) && say "  maestro-events: systemctl --user restart maestro-events (check: ~/dispatch/.venv/bin/python ~/dispatch/events.py --check)"
  ((rc)) && say "  server.py: Reconnect dispatch (/mcp in tmux) — tell the Producer / the Director"
  ((hook)) && say "  hook: nothing, read again at the next SessionStart"
  for f in "${units[@]}"; do say "  $f: reloaded (daemon-reload); apply: systemctl --user restart $f (first time: enable --now)"; done
  if ((web + voice + hot + ev + rc + hook + ${#units[@]} == 0)); then say "  nothing (read again at the next start)"; fi
}

daemon_reload() {
  export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
  $USER_SYSTEMCTL daemon-reload || say "daemon-reload failed: systemctl --user daemon-reload"
}

# Installed version for the desk's « Update » indicator (docs/update-check.md): $ROOT/.dispatch/engine.json, the same
# record as `maestro engine --install`, written by the clone's `bin/maestro engine --record`
write_engine() {
  local out
  if ! out=$(HOME=$ROOT MAESTRO_ENGINE=$REPO python3 "$REPO/bin/maestro" engine --record 2>&1); then
    say "Warning: $(short "$ROOT/.dispatch/engine.json") not written (the Update button stays hidden): $out"
  fi
  return 0
}

# ---------- deploy ----------

deploy() {
  local groups=() dry=0 restart=0 accord=0 ecraser=0 ecarter=0 force=0 alone=0 a
  for a in "$@"; do
    case $a in
      --dry-run) dry=1 ;; --restart) restart=1 ;; --accord) accord=1 ;;
      --ecraser) ecraser=1 ;; --ecarter) ecarter=1 ;; --force-branch) force=1 ;; --sans-dispatch) alone=1 ;;
      -*) die "unknown option: $a" ;;
      *) [[ " $GROUPS_ALL " == *" $a "* ]] || die "unknown group: $a (groups: $GROUPS_ALL)"
         [[ " ${groups[*]} " == *" $a "* ]] || groups+=("$a") ;;
    esac
  done
  ((${#groups[@]})) || die "no group (groups: $GROUPS_ALL)"
  local sel=" ${groups[*]} "
  if ((restart)) && [[ $sel != *" web "* ]]; then die "--restart only applies to the web group"; fi
  if ((alone)) && [[ $sel != *" web "* || $sel == *" dispatch "* ]]; then die "--sans-dispatch only applies to the web group without dispatch"; fi
  if ((!accord)) && [[ $sel == *" dispatch "* ]]; then
    die "dispatch touches the MCP in service (Producer, desk, maestro-events): Director's agreement required (--accord)"
  fi
  if ((!accord)) && [[ $sel == *" hook "* ]]; then
    die "the hook touches the Producer's session: Director's agreement required (--accord)"
  fi

  fetch
  REF=$(main_ref)
  local branch head tip dirty
  branch=$(g symbolic-ref -q --short HEAD || echo "detached")
  head=$(g rev-parse HEAD); tip=$(g rev-parse "$REF")
  dirty=$(g status --porcelain --untracked-files=no)
  if [[ $branch != "$BRANCH" || -n $dirty || $head != "$tip" ]]; then
    local why="clone on \"$branch\""
    [[ -n $dirty ]] && why+=", uncommitted changes"
    [[ $head != "$tip" ]] && why+=", HEAD $(g rev-parse --short HEAD) ≠ $REF $(g rev-parse --short "$REF")"
    ((force)) || die "$why. Deploy a clean $BRANCH = $REF (git pull --ff-only), or --force-branch."
    say "Warning: $why (--force-branch): the installation will be \"off $BRANCH\"."
  fi
  if ! g merge-base --is-ancestor "$REF" HEAD && ((!ecraser)); then
    die "HEAD does not include $REF: would put old versions back over main (git rebase $REF), or --ecraser"
  fi

  [[ $sel == *" units "* ]] && render_units
  PARTS=$(core_parts "$REPO/dispatch/core.py" | paste -sd ' ')
  local f todo=() hors=() legacy=() aside=() all_files=() dis_diff=() dis_inst=0
  mapfile -t all_files < <(g ls-files; printf '%s\n' ${RENDERED[@]+"${RENDERED[@]}"})
  for f in "${all_files[@]}"; do
    classify "$f"
    # what the desk loads from dispatch (modules, text catalogues): web of this commit needs them from the same commit
    if [[ $G == dispatch && ($f == dispatch/*.py || $f == i18n/*.json) && $sel == *" web "* && $sel != *" dispatch "* ]]; then
      if [[ -e $DEST ]]; then dis_inst=1; cmp -s "$REPO/$f" "$DEST" || dis_diff+=("$f"); else dis_diff+=("$f"); fi
      continue
    fi
    [[ " ${groups[*]} " == *" $G "* ]] || continue
    [[ -f $(srcfile "$f") ]] || continue
    if [[ -e $DEST ]] && cmp -s "$(srcfile "$f")" "$DEST"; then continue; fi
    if [[ -e $DEST ]]; then
      origin_of "$f" "$DEST"
      [[ $ORIGIN == hors || $ORIGIN == inconnu ]] && hors+=("$f: $(origin_text)")
      [[ $ORIGIN == herite ]] && legacy+=("$f")
    fi
    todo+=("$f")
  done
  core_last todo
  if ((${#hors[@]})) && ((!ecraser)); then
    say "Installed versions this script cannot place on $REF:"
    for f in "${hors[@]}"; do say "  $f"; done
    die "risk of overwriting the work of another task: check (./deploy.sh status), then --ecraser"
  fi
  ((${#legacy[@]})) && say "Legacy files of the previous installation, replaced (backed up): ${legacy[*]}"
  if ((ecarter)); then  # legacy files unknown to $REF, of the chosen groups: moved into the backup
    leftovers
    for f in ${LEGACY[@]+"${LEGACY[@]}"}; do classify "$f"; [[ " ${groups[*]} " == *" $G "* ]] && aside+=("$f"); done
    ((${#aside[@]})) || say "Nothing to set aside (--ecarter): no legacy file in ${groups[*]}."
  fi
  ASIDE=(${aside[@]+"${aside[@]}"})
  # web imports dispatch (settings, core, i18n catalogues…): a desk of this commit over another dispatch can break
  # (e.g. a new setting read by web/app.py). Checked only when web/ files are to be copied (nothing copied: the
  # mismatch is already there, a restart is still allowed). No dispatch installed at all (trial root): not checked.
  if ((dis_inst && ${#dis_diff[@]})); then
    local list="${dis_diff[*]:0:5}" web_todo=0; ((${#dis_diff[@]} > 5)) && list+=" … (${#dis_diff[@]} files)"
    for f in ${todo[@]+"${todo[@]}"}; do [[ $f == web/* ]] && web_todo=1; done
    if ((alone || !web_todo)); then
      say "Warning: installed dispatch differs from this clone ($list)$( ((alone)) && printf ': web deployed alone (--sans-dispatch)')."
    else
      die "web goes with the dispatch of the same commit, and the installed dispatch differs ($list). Deploy them together: ./deploy.sh web dispatch --accord$( ((restart)) && printf ' --restart'), or --sans-dispatch if the desk does not need them."
    fi
  fi
  if ((${#todo[@]} == 0 && ${#aside[@]} == 0 && !dry)); then
    say "Already up to date (${groups[*]}): nothing to copy."
    TOUCHED=0 RESTARTED=0
    if [[ $sel == *" dispatch "* ]]; then core_touch; fi
    write_engine
    if ((restart)); then restart_web && RESTARTED=1; fi
    if ((TOUCHED)); then after_steps dispatch/core.py; fi  # the copy that was cut did not print them
    return 0
  fi

  local tocheck=()
  for f in "${all_files[@]}"; do classify "$f"; [[ " ${groups[*]} " == *" $G "* && -f $(srcfile "$f") ]] && tocheck+=("$f"); done
  stage "${tocheck[@]}"
  if ! check full "${tocheck[@]}"; then die "checks failed: nothing was copied."; fi
  local done_checks="py_compile, JSON, shell"
  [[ $sel == *" web "* ]] && done_checks+=", STATIC_FILES"
  [[ $sel == *" web "* || $sel == *" dispatch "* ]] && done_checks+=", isolated import"
  say "Checks: OK ($done_checks)"

  local label
  label=$(g rev-parse --short HEAD)
  if ((dry)) && ((${#todo[@]} + ${#aside[@]} == 0)); then
    say "Dry run: already up to date (${groups[*]}), nothing to copy."
    if [[ $sel == *" dispatch "* ]]; then core_touch; fi
    return 0
  fi
  if ((dry)); then
    say "Dry run: would copy ${#todo[@]} file(s):"
    for f in ${todo[@]+"${todo[@]}"}; do classify "$f"; say "  $f → $(short "$DEST") ($MODE)"; done
    if [[ $sel == *" dispatch "* ]]; then core_touch ${todo[@]+"${todo[@]}"}; fi
    for f in ${aside[@]+"${aside[@]}"}; do say "  would set aside $f (legacy) into the backup"; done
    after_steps ${todo[@]+"${todo[@]}"} ${aside[@]+"${aside[@]}"}
    return 0
  fi
  install_files "$label" ${todo[@]+"${todo[@]}"}
  if [[ $sel == *" dispatch "* ]]; then core_touch ${COPIED[@]+"${COPIED[@]}"}; fi
  record "$label" "$branch" ${COPIED[@]+"${COPIED[@]}"}
  watch_accept ${COPIED[@]+"${COPIED[@]}"}
  write_engine
  say "Copied ${#COPIED[@]} file(s) from $label ($branch); backup: $(short "$BACKUP")"
  for f in ${COPIED[@]+"${COPIED[@]}"}; do say "  $f"; done
  for f in ${ASIDE[@]+"${ASIDE[@]}"}; do say "  set aside (legacy): $f → $(short "$BACKUP")/$f"; done
  [[ $sel == *" units "* ]] && printf '%s\n' "${COPIED[@]}" | grep -q '^rendered/user/' && daemon_reload
  RESTARTED=0
  if ((restart)); then restart_web && RESTARTED=1; fi
  after_steps ${COPIED[@]+"${COPIED[@]}"} ${ASIDE[@]+"${ASIDE[@]}"}
  say "Roll back: ./deploy.sh rollback $(basename "$BACKUP")$( [[ $sel == *" dispatch "* || $sel == *" hook "* ]] && printf ' --accord')"
}

# ---------- rollback ----------

rollback() {
  local dir='' dry=0 restart=0 accord=0 a
  for a in "$@"; do
    case $a in
      --dry-run) dry=1 ;; --restart) restart=1 ;; --accord) accord=1 ;;
      -*) die "unknown option: $a" ;;
      *) dir=$a ;;
    esac
  done
  [[ -n $dir ]] || die "backup to give (folders in $(short "$BACKUPS"))"
  [[ -d $dir ]] || dir=$BACKUPS/$dir
  [[ -d $dir ]] || die "backup not found: $dir"
  local rel f files=() groups=" " gone=()
  while IFS= read -r rel; do
    f=$(repo_path "$rel"); classify "$f"
    [[ -n $G && $G != director && $DEST == "$ROOT/$rel" ]] || die "$rel: outside the deployable groups"
    files+=("$f"); [[ $groups == *" $G "* ]] || groups+="$G "
  done < <(cd "$dir" && find . -type f ! -path ./DEPLOY-INFO.json | sed 's|^\./||' | sort)
  if [[ -f $dir/DEPLOY-INFO.json ]]; then
    mapfile -t gone < <(python3 -c 'import json,sys; print("\n".join(json.load(open(sys.argv[1])).get("nouveaux", [])))' "$dir/DEPLOY-INFO.json" | sed '/^$/d')
  fi
  for rel in "${gone[@]}"; do
    f=$(repo_path "$rel"); classify "$f"; [[ -n $G && $G != director ]] || die "$rel: outside the deployable groups"
    [[ $groups == *" $G "* ]] || groups+="$G "
  done
  ((${#files[@]} + ${#gone[@]})) || die "empty backup: $dir"
  if ((!accord)) && [[ $groups == *" dispatch "* || $groups == *" hook "* ]]; then
    die "rollback of dispatch / hook: Director's agreement required (--accord)"
  fi
  if ((restart)) && [[ $groups != *" web "* ]]; then die "--restart only applies to the web group"; fi

  # The backup is laid out like the installation: source tree in the repository format
  STAGE=$(mktemp -d -t maestro-deploy.XXXXXX)
  mkdir -p "$STAGE/tree" "$STAGE/home" "$STAGE/pyc" "$STAGE/src"
  for f in "${files[@]}"; do
    classify "$f"; rel=${DEST#"$ROOT"/}
    install -D -p -m 644 "$dir/$rel" "$STAGE/src/$f"; install -D -m 644 "$dir/$rel" "$STAGE/tree/$f"
  done
  if ((${#files[@]})) && ! check basic "${files[@]}"; then die "invalid backup: nothing was reinstalled."; fi

  core_last files
  PARTS=$(core_parts "$ROOT/dispatch/core.py" "$STAGE/src/dispatch/core.py" | paste -sd ' ')
  local name; name=$(basename "$dir")
  if ((dry)); then
    say "Dry run: would reinstall from $name:"
    for f in "${files[@]}"; do classify "$f"; say "  $f → $(short "$DEST") ($MODE)"; done
    if [[ $groups == *" dispatch "* ]]; then core_touch "${files[@]}"; fi
    for rel in "${gone[@]}"; do say "  would delete $(short "$ROOT/$rel") (missing before this deployment)"; done
    return 0
  fi
  local all=("${files[@]}")
  for rel in "${gone[@]}"; do all+=("$(repo_path "$rel")"); done
  # Back up the current state (a rollback can itself be undone), then reinstall
  local b; b=$(new_backup); BACKUP=$b
  for f in "${all[@]}"; do
    classify "$f"; rel=${DEST#"$ROOT"/}
    [[ -e $DEST ]] && install -D -p -m "$(stat -c %a "$DEST")" "$DEST" "$b/$rel"
  done
  printf '{"source": "retour %s", "nouveaux": []}\n' "$name" >"$b/DEPLOY-INFO.json"
  for f in "${files[@]}"; do classify "$f"; install -D -p -m "$MODE" "$STAGE/src/$f" "$DEST"; done  # -p: dates kept (legacy cutoff)
  if [[ $groups == *" dispatch "* ]]; then core_touch "${files[@]}"; fi
  for rel in "${gone[@]}"; do rm -f -- "${ROOT:?}/$rel"; done
  prune_backups
  record "retour $name" "-" "${all[@]}"
  watch_accept "${all[@]}"
  say "Reinstalled from $name: ${#files[@]} file(s), ${#gone[@]} deleted; replaced state backed up in $(short "$b")"
  [[ $groups == *" units "* ]] && daemon_reload
  RESTARTED=0
  if ((restart)); then restart_web && RESTARTED=1; fi
  after_steps "${all[@]}"
}

lock() {  # one deployment at a time
  mkdir -p "$BACKUPS"
  exec 9>"$BACKUPS/.lock"
  flock -n 9 || die "another deployment is in progress"
}

cmd=${1:-status}
case $cmd in
  status) [[ $# -le 1 ]] || die "status takes no argument"; status ;;
  rollback) shift; lock; rollback "$@" ;;
  -h|--help|help) sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//' ;;
  *) lock; deploy "$@" ;;
esac
exit "$HELD"
