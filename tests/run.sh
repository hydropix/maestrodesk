#!/usr/bin/env bash
# Maestro test launcher (CONTRIBUTING.md): each tests/test_*.py module in its own process,
# in parallel, longest first; module / duration / result table; exit code ≠ 0 if a module fails.
#   tests/run.sh                    full suite (requires Chromium and ~/dispatch/.venv, otherwise stops with a failure)
#   tests/run.sh rapide             MAESTRO_TESTS=rapide: browser tests deliberately skipped (also --rapide)
#   tests/run.sh -j 8 cadrer plan   8 modules at a time (default 6, or MAESTRO_TESTS_JOBS); chosen modules
# Isolated from a MaestroDesk installed on the same machine (tests/isolation.sh); tests/isolated.sh <command>
# gives the same isolation to tests launched outside this script (private modules of an instance).
# A failed module is rerun once, alone, and reported as FLAKY if it then passes.
# The modules stay independent: free ports (free_port), one Chromium per pipe, temporary folders.
set -u
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
JOBS=${MAESTRO_TESTS_JOBS:-6}
MODE=normal
[[ ${MAESTRO_TESTS:-} == rapide ]] && MODE=rapide
SEL=()

usage() { sed -n '2,9p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

while (($#)); do
  case $1 in
    rapide | --rapide) MODE=rapide ;;
    -j | --jobs) shift; JOBS=${1:-} ;;
    -j*) JOBS=${1#-j} ;;
    --jobs=*) JOBS=${1#--jobs=} ;;
    -h | --help) usage; exit 0 ;;
    -*) echo "tests/run.sh: unknown option: $1" >&2; usage >&2; exit 2 ;;
    *) SEL+=("$1") ;;
  esac
  shift
done
[[ $JOBS =~ ^[1-9][0-9]*$ ]] || { echo "tests/run.sh: -j expects an integer ≥ 1 (got: \"$JOBS\")" >&2; exit 2; }

# Longest to shortest: the longest start first so that everything finishes together. The durations come from two
# measures (module alone with a browser, 2026-12-08: reunions 121 s; tests/run.sh rapide -j 6, 2026-12-30: the modules
# without a browser, install 92 s down to video 6 s). To reorder from the final table.
# A module missing from this list starts first (unknown duration: do not discover it last). Those skipped here for
# lack of PowerShell are not measured: test_plastic_checkin is the longest module in CI.
KNOWN=(reunions install deploy_copy deploy_guards deploy_services fiches_utiles glisser speak_module marqueurs
  speak_watch repli boite decisions boites cf_expire dictee_champs zoom_trajectoire placement cadrer classer layout
  openproject dispatch_bg screen_module arret_propre quota_route_table power_module update run_module saisie_aide
  pc_injoignable answer_queue plan suggestion discussions saisie_audio quota historique_pc update_check journal
  nettoyage_interrompu memory core_parts auth nettoyage routes lancement_unique gros_fichiers speak_speed video lieu
  hud ui_echelle dictee_trace arret_distant read_output dictee_corrections director events joignable maestro_settings
  model_effort seuils reprise unity postits)

ALL=()
for f in "$ROOT"/tests/test_*.py; do ALL+=("$(basename "$f" .py)"); done

if ((${#SEL[@]})); then
  WANT=()
  for s in "${SEL[@]}"; do
    m=${s##*/}; m=${m%.py}; m=${m#tests.}; [[ $m == test_* ]] || m=test_$m
    [[ -f $ROOT/tests/$m.py ]] || { echo "tests/run.sh: module not found: $s (tests/$m.py)" >&2; exit 2; }
    WANT+=("$m")
  done
else
  WANT=("${ALL[@]}")
fi
wanted() { local x; for x in "${WANT[@]}"; do [[ $x == "$1" ]] && return 0; done; return 1; }
known() { local x; for x in "${KNOWN[@]}"; do [[ test_$x == "$1" ]] && return 0; done; return 1; }
ORDER=()
for m in "${ALL[@]}"; do wanted "$m" && ! known "$m" && ORDER+=("$m"); done
for k in "${KNOWN[@]}"; do wanted "test_$k" && ORDER+=("test_$k"); done

VENV=$HOME/dispatch/.venv/bin/python
CHROME=$(command -v chromium || command -v chromium-browser || true)
if [[ $MODE == rapide ]]; then
  export MAESTRO_TESTS=rapide
  [[ -x $VENV ]] || echo "tests/run.sh: warning, $VENV missing: API tests (app.py) skipped too" >&2
else
  unset MAESTRO_TESTS
  miss=()
  [[ -n $CHROME ]] || miss+=("Chromium (neither chromium nor chromium-browser in the PATH)")
  [[ -x $VENV ]] || miss+=("the dispatch venv ($VENV)")
  if ((${#miss[@]})); then
    {
      echo "tests/run.sh: cannot run the full suite, missing:"
      printf '  - %s\n' "${miss[@]}"
      echo "Without them, ~90 tests (browser, API) would be skipped silently and unittest would print \"OK\"."
      echo "Tests without a browser only: tests/run.sh rapide"
    } >&2
    exit 2
  fi
fi
PY=$VENV
[[ -x $PY ]] || PY=python3
# Director's instance overlay (tests/producer_prompt.py): without it the Producer-prompt checks skip and the suite
# still says OK (friction 2026-12-18). Said here and again under the total, with the count.
INSTANCE_DIR=${MAESTRO_TEST_INSTANCE:-$ROOT/../maestrodesk-instance}
NO_INSTANCE=0
if [[ ! -f $INSTANCE_DIR/producer.md ]]; then
  NO_INSTANCE=1
  echo "tests/run.sh: warning, no instance overlay ($INSTANCE_DIR/producer.md missing; set MAESTRO_TEST_INSTANCE):" \
    "the Producer-prompt checks (test_prompts.DirectorEquivalence and others) are skipped" >&2
fi

# Isolation from a MaestroDesk installed on this machine (tests/isolation.sh): temporary HOME, no instance,
# DISPATCH_CODE = this checkout, journald off, inherited MAESTRO_* / DISPATCH_* removed; processes marked
. "$ROOT/tests/isolation.sh"
TMP=$(tests_scratch) # under $TMPDIR, or /tmp when $TMPDIR is too long for Chromium's socket
mkdir "$TMP/tmp"
isolate_tests "$ROOT" "$TMP"
trap 'end_tests; rm -rf "$TMP"' EXIT
export MAESTRO_I18N_STRICT=1 # dispatch/i18n.py: an unknown catalogue key raises KeyError instead of returning the key
export PYTHONDONTWRITEBYTECODE=1 # no __pycache__ left in tests/, web/, dispatch/ (subprocesses included)

export TMPDIR=$TMP/tmp # temporary folders of the tests and Chromium profiles: removed with $TMP, even after a hard stop
# Job control: each module in its own process group (python, test app.py, Chromium);
# Ctrl+C or stop → the whole group of each running module is stopped, nothing stays in the background.
set -m
stop() {
  echo >&2; echo "tests/run.sh : interrompu" >&2
  local p i
  for p in $(jobs -p); do kill -INT -- "-$p" 2>/dev/null; done # KeyboardInterrupt: the tests tidy up what they can
  for ((i = 0; i < 50; i++)); do [[ -z $(jobs -pr) ]] && break; sleep 0.2; done
  for p in $(jobs -pr); do kill -KILL -- "-$p" 2>/dev/null; done
  wait
  exit 130
}
trap stop INT TERM

now_ms() { local t; read -r t _ </proc/uptime; echo $((10#${t/./} * 10)); } # never goes back, unlike the time of day (WSL)
fmt() { printf '%d,%d s' $(($1 / 1000)) $(($1 % 1000 / 100)); } # ms → 12,3 s

run_one() {
  local m=$1 t0 rc
  t0=$(now_ms)
  (cd "$ROOT" && exec "$PY" -m unittest "tests.$m") >"$TMP/$m.log" 2>&1
  rc=$?
  echo "$rc $(($(now_ms) - t0))" >"$TMP/$m.res"
  return $rc
}

# Result of a module from the end of its unittest output → "state|tests|skipped|text"
verdict() {
  local m=$1 rc ran line n f e s
  read -r rc _ <"$TMP/$m.res"
  ran=$(grep -Eo '^Ran [0-9]+ tests?' "$TMP/$m.log" | tail -1 | grep -Eo '[0-9]+')
  line=$(grep -E '^(OK|FAILED)( \(.*\))?$' "$TMP/$m.log" | tail -1)
  num() { grep -Eo "$1=[0-9]+" <<<"$line" | grep -Eo '[0-9]+' || echo 0; }
  f=$(num failures); e=$(num errors); s=$(num skipped); n=${ran:-0}
  if [[ -z $ran ]]; then
    echo "FAIL|0|0|FAILED (code $rc, no unittest summary)"
  elif ((rc != 0)) || [[ $line != OK* ]]; then
    local t="FAILED: $f failure(s), $e error(s)"
    ((s)) && t+=", $s skipped"
    echo "FAIL|$n|$s|$t"
  elif ((s)); then
    echo "ok|$n|$s|ok, $s skipped"
  else
    echo "ok|$n|0|ok"
  fi
}

PY_V=$("$PY" -c 'import sys; print(sys.version.split()[0])' 2>/dev/null)
echo "Maestro tests: ${#ORDER[@]} module(s), $JOBS in parallel, mode $MODE, $PY ($PY_V)"
T0=$(now_ms)
declare -A PID_MOD=()
running=0 done_n=0
progress() {
  local pid=$1 m st
  m=${PID_MOD[$pid]:-}
  [[ -n $m ]] || return
  unset 'PID_MOD[$pid]'
  kill -KILL -- "-$pid" 2>/dev/null # what the module left in its process group (app.py whose start failed...)
  done_n=$((done_n + 1))
  IFS='|' read -r st _ _ _ < <(verdict "$m")
  printf '  [%2d/%d] %-6s %-26s %s\n' "$done_n" "${#ORDER[@]}" "$st" "$m" "$(fmt "$(cut -d' ' -f2 "$TMP/$m.res")")"
}
for m in "${ORDER[@]}"; do
  while ((running >= JOBS)); do
    wait -n -p fin
    running=$((running - 1))
    progress "$fin"
  done
  run_one "$m" &
  PID_MOD[$!]=$m
  running=$((running + 1))
done
while ((running > 0)); do
  wait -n -p fin
  running=$((running - 1))
  progress "$fin"
done

# One retry, alone, of each failed module (parallel load makes browser tests fail wrongly). Never silent:
# the retry is announced, the first failure's output is printed, and the table flags the module.
RETRIED=() FLAKY=()
for m in "${ORDER[@]}"; do
  IFS='|' read -r st _ _ _ < <(verdict "$m")
  [[ $st == ok ]] && continue
  RETRIED+=("$m")
  cp "$TMP/$m.log" "$TMP/$m.first.log"
  echo "  RETRY  $m failed in the parallel run: rerunning it once, alone"
  run_one "$m"
  IFS='|' read -r st _ _ _ < <(verdict "$m")
  printf '  RETRY  %-26s %s\n' "$m" "$([[ $st == ok ]] && echo 'ok alone: FLAKY under load (first failure below)' || echo 'FAILED again alone')"
  if [[ $st == ok ]]; then
    FLAKY+=("$m")
    echo "======================================== $m (output of the failed first run)"
    cat "$TMP/$m.first.log"
    echo "========================================"
  fi
done
WALL=$(($(now_ms) - T0))

# Full outputs of the failed modules, then the table (longest to shortest)
FAILED=() TOTAL_T=0 TOTAL_S=0 SUM=0 ROWS=()
for m in "${ORDER[@]}"; do
  IFS='|' read -r st n s txt < <(verdict "$m")
  read -r _ ms <"$TMP/$m.res"
  TOTAL_T=$((TOTAL_T + n)); TOTAL_S=$((TOTAL_S + s)); SUM=$((SUM + ms))
  [[ " ${FLAKY[*]:-} " == *" $m "* ]] && txt+=" (FLAKY: failed in parallel, ok on the retry alone)"
  ROWS+=("$ms|$m|$txt")
  [[ $st == ok ]] || FAILED+=("$m")
done
for m in "${FAILED[@]}"; do
  echo
  echo "======================================== $m (full output)"
  cat "$TMP/$m.log"
done
echo
printf '%-28s %10s  %s\n' "Module" "Duration" "Result"
printf '%s\n' "${ROWS[@]}" | sort -t'|' -k1,1nr | while IFS='|' read -r ms m txt; do
  printf '%-28s %10s  %s\n' "$m" "$(fmt "$ms")" "$txt"
done
echo
echo "Total: ${#ORDER[@]} module(s), $TOTAL_T tests, $TOTAL_S skipped; duration $(fmt "$WALL") (sum of the modules $(fmt "$SUM"), -j $JOBS, mode $MODE)"
((${#FLAKY[@]})) && echo "FLAKY (passed only on the retry alone): ${FLAKY[*]}"
if ((NO_INSTANCE)); then
  INST_SKIP=$(for m in "${ORDER[@]}"; do cat "$TMP/$m.log"; done 2>/dev/null |
    grep -E '^maestro-tests: instance absent, skipped: [0-9]+ ' | awk '{n += $5} END {print n + 0}')
  echo "WARNING: $INST_SKIP test(s) skipped or cut short for lack of the instance overlay ($INSTANCE_DIR): \"OK\" does not cover" \
    "the Producer's prompt. Set MAESTRO_TEST_INSTANCE to the instance checkout to run them."
fi
if ((${#FAILED[@]})); then
  echo "FAILED: ${FAILED[*]}"
  exit 1
fi
echo "OK"
