# Isolation of the test suite from a MaestroDesk installed on the same machine (sourced by tests/run.sh and
# tests/isolated.sh). Without it, a host that runs MaestroDesk leaks its live state into the tests:
# ~/maestro-instance (web_auth cloudflare-access: every test app.py answers 401), ~/dispatch (production code
# put first on sys.path), ~/.dispatch (dictation corrections, quota, health), journald (startups, health,
# hygiene), and MAESTRO_* / DISPATCH_* variables of the shell.
#
#   isolate_tests <engine root> <scratch folder>   HOME = a new folder under the real ~/.cache (outside /tmp, which
#                                                  the isolated units of discussions make private; <scratch>/home
#                                                  without ~/.cache) holding only dispatch/.venv (link to the real
#                                                  venv), .local/bin and .cache, so no instance (default ~/maestro-instance absent; an
#                                                  inherited MAESTRO_INSTANCE is removed), DISPATCH_CODE = the
#                                                  engine, journald off,
#                                                  inherited MAESTRO_* / DISPATCH_* removed (MAESTRO_TEST*,
#                                                  MAESTRO_TESTS, MAESTRO_ENGINE, MAESTRO_SHOTS kept), UNIT_STOPS_ALL
#                                                  removed (set in a task's unit on the host), XDG_* moved
#   tests_scratch                                  creates and prints the scratch folder (maestro-tests-XXXXXX) under
#                                                  $TMPDIR, or under /tmp when $TMPDIR is too long for Unix sockets
#   reap_tests                                     stops every process still carrying this run's marker
#                                                  (MAESTRO_TEST_RUN in its environment): test app.py, Chromium, fakes
#   end_tests                                      reap_tests, then removes the temporary HOME

isolate_tests() {
  local root=$1 scratch=$2 v
  local home venv=$HOME/dispatch/.venv
  if [[ -d $HOME/.cache && -w $HOME/.cache ]]; then home=$(mktemp -d "$HOME/.cache/maestro-tests-home-XXXXXX")
  else home=$scratch/home; fi
  TESTS_HOME=$home
  mkdir -p "$home/dispatch" "$home/.local/bin" "$home/.cache"
  [[ -e $venv ]] && ln -s "$venv" "$home/dispatch/.venv" # tests and run.sh find the interpreter at ~/dispatch/.venv
  for v in $(compgen -e); do
    case $v in
      MAESTRO_TEST_* | MAESTRO_TESTS | MAESTRO_TESTS_* | MAESTRO_ENGINE | MAESTRO_SHOTS) ;;
      MAESTRO_* | DISPATCH_*) unset "$v" ;;
    esac
  done
  unset UNIT_STOPS_ALL                           # suite run from a task: the wrapper under test is not in that unit
  export MAESTRO_REAL_HOME=$HOME
  export HOME=$home
  export XDG_CONFIG_HOME=$home/.config XDG_CACHE_HOME=$home/.cache XDG_DATA_HOME=$home/.local/share XDG_STATE_HOME=$home/.local/state
  export DISPATCH_CODE=$root/dispatch            # never the installed ~/dispatch
  export MAESTRO_JOURNALD=off                    # never the journal of the installed services
  export MAESTRO_TEST_RUN=${MAESTRO_TEST_RUN:-$$-$RANDOM$RANDOM}
}

# Scratch folder of a run; the tests then export TMPDIR=<scratch>/tmp. Unix socket paths are limited to 107 bytes
# (sun_path): Chromium puts <TMPDIR>/org.chromium.Chromium.XXXXXX/SingletonSocket there (+46) and dies at start
# ("Socket path too long", the tests see "Chromium fermé"), tmux its socket under TMUX_TMPDIR=<test folder>. A base
# longer than 32 characters (a task's outputs folder, say) is replaced by /tmp, with a warning.
TESTS_TMP_MAX=32
tests_scratch() {
  local base=${TMPDIR:-/tmp}
  base=${base%/}
  [[ -n $base ]] || base=/tmp
  if ((${#base} > TESTS_TMP_MAX)); then
    echo "tests: TMPDIR too long for Unix sockets (${#base} > $TESTS_TMP_MAX characters: $base), using /tmp" >&2
    base=/tmp
  fi
  mktemp -d "$base/maestro-tests-XXXXXX"
}

# PIDs whose environment carries MAESTRO_TEST_RUN=<this run> (Linux /proc), except this shell and its parents
marked_pids() {
  # bash builtins only: an external command (tr, grep) would itself carry the marker and be listed
  local e p x mark="MAESTRO_TEST_RUN=$MAESTRO_TEST_RUN" env=()
  for e in /proc/[0-9]*/environ; do
    p=${e#/proc/}; p=${p%/environ}
    [[ $p == "$$" || $p == "$BASHPID" || $p == "$PPID" ]] && continue
    [[ -O $e ]] || continue                  # other users' processes: never ours, and unreadable
    { mapfile -d '' env <"$e"; } 2>/dev/null || continue
    for x in "${env[@]}"; do [[ $x == "$mark" ]] && { echo "$p"; break; }; done
  done
}

reap_tests() {
  [[ -n ${MAESTRO_TEST_RUN:-} && -d /proc ]] || return 0
  local pids i
  pids=$(marked_pids)
  [[ -z $pids ]] && return 0
  echo "tests: $(wc -w <<<"$pids") process(es) left by the tests, stopped" >&2
  kill -TERM $pids 2>/dev/null
  for ((i = 0; i < 20; i++)); do
    sleep 0.1
    pids=$(marked_pids)
    [[ -z $pids ]] && return 0
  done
  kill -KILL $pids 2>/dev/null
  return 0
}

end_tests() {
  reap_tests
  [[ -n ${TESTS_HOME:-} && $TESTS_HOME == */maestro-tests-home-* ]] && rm -rf "$TESTS_HOME"
  return 0
}
