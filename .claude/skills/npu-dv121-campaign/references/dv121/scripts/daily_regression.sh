#!/usr/bin/env bash
# DV121 daily benchmark regression — the full "baseline everyday + regression" loop.
#
# Primary corpus: pto-isa (tests/script/run_st.py -r sim -v a5 -t <test>), which
# builds with bisheng and runs the A5 (Ascend910_9599) camodel simulator. This
# is the harness that actually runs locally. pto-vmi is kept as historical
# baseline data only (it can't compile locally — missing pto/pto-inst.hpp).
#
# Procedure (per c2-regression.md):
#   1. (optional) re-run a set of pto-isa A5 tests via run_ptoisa.py -> fresh logs
#   2. capture  -> registry.json (live) + baselines/<today>_ptoisa.json (snapshot)
#   3. regress  -> today vs the previous ptoisa baseline; report + exit code
# Exit code = the regress exit code (0 clean / 1 regressions / 2 no prior baseline
# for this corpus), so this script can gate a cron job or a pull request.
#
# IMPORTANT — RAM: the A5 camodel sim builds a full 32-core die model (~5.6 GB
# RSS per test). On a 7.4 GB box with an editor running it OOM-kills every run
# (confirmed: tcvt and tadd both SIGKILL -9). Run this on a host with enough RAM
# (e.g. the A5 sim host) or with heavy apps closed. SKIP_RUN=1 skips the sim rerun and
# just captures+regresses whatever logs already exist.
#
# Usage:
#   ./daily_regression.sh                            # full run (sim host): RUN_TESTS smoke set
#   RUN_TESTS=all ./daily_regression.sh              # all 161 a5 testcases (multi-hour on sim)
#   RUN_TESTS=tadd,tcvt ./daily_regression.sh        # specific tests
#   SKIP_RUN=1 ./daily_regression.sh                 # skip sim rerun; capture+regress existing logs
#
# Env:
#   DV121_DIR      (default $HOME/skills/npu_skills/dv121)
#   PTO_ISA_DIR    (default $HOME/pto-isa)
#   RUN_TESTS      (default "tadd,tcvt")  — comma-separated, or "all"
#   PER_TEST_TIMEOUT  (default 900)  — seconds per test in run_ptoisa.py
#   SKIP_RUN       (default 0)  — 1 skips the sim rerun

set -uo pipefail

DV121_DIR="${DV121_DIR:-$HOME/skills/npu_skills/dv121}"
PTO_ISA_DIR="${PTO_ISA_DIR:-$HOME/pto-isa}"
RUN_TESTS="${RUN_TESTS:-tadd,tcvt}"
PER_TEST_TIMEOUT="${PER_TEST_TIMEOUT:-900}"
SKIP_RUN="${SKIP_RUN:-0}"

BENCH="$DV121_DIR/bench"
BENCH_PY="$DV121_DIR/scripts/bench_registry.py"
RUN_PTOISA="$DV121_DIR/scripts/run_ptoisa.py"
CORPUS="ptoisa"

log() { printf '[daily_regression] %s\n' "$*"; }
die() { printf '[daily_regression] ERROR: %s\n' "$*" >&2; exit 2; }

[ -f "$BENCH_PY" ] || die "bench_registry.py not found at $BENCH_PY"
[ -f "$RUN_PTOISA" ] || die "run_ptoisa.py not found at $RUN_PTOISA"

TODAY="$(date +%F)"

# --- 1. re-run the corpus on the A5 sim (fresh logs) -----------------------
if [ "$SKIP_RUN" != "1" ]; then
  [ -d "$PTO_ISA_DIR" ] || die "pto-isa not found at $PTO_ISA_DIR"
  args=( -t "$RUN_TESTS" --timeout "$PER_TEST_TIMEOUT" )
  [ "$RUN_TESTS" = "all" ] && args=( --all --timeout "$PER_TEST_TIMEOUT" )
  log "running run_ptoisa.py ${args[*]} ..."
  ( cd "$DV121_DIR" && python3 "$RUN_PTOISA" "${args[@]}" ) \
    && log "run_ptoisa OK" \
    || log "WARN: run_ptoisa exited non-zero (partial failures/OOM are possible; regression step will classify them)"
else
  log "SKIP_RUN=1 — skipping A5 sim rerun (capture+regress over existing logs only)"
fi

# --- 2. capture today's snapshot -------------------------------------------
log "capturing registry + baseline ${TODAY}_${CORPUS} ..."
( cd "$DV121_DIR" && python3 "$BENCH_PY" capture ) || die "capture failed"

# --- 3. regress today vs the previous ptoisa baseline ----------------------
# baselines/<date>_ptoisa.json files: lexical sort of the date prefix == chronological.
mapfile -t BASELINES < <( ls -1 "$BENCH/baselines"/*_"$CORPUS".json 2>/dev/null | sort )
COUNT=${#BASELINES[@]}
if [ "$COUNT" -lt 2 ]; then
  log "only $COUNT $CORPUS baseline(s) exist; no previous baseline to regress against."
  log "today's baseline (${TODAY}) is the first $CORPUS seed. Tomorrow's run will regress against it."
  log "RESULT: first-baseline (exit 0)"
  exit 0
fi

TODAY_FILE="${BASELINES[-1]}"
PREV_FILE="${BASELINES[-2]}"
case "$TODAY_FILE" in *"$TODAY"*) ;; *) log "WARN: latest $CORPUS baseline is not today ($TODAY_FILE)";; esac

REPORT="$BENCH/runs/${TODAY}_${CORPUS}.report.json"
log "regressing: $PREV_FILE  ->  $TODAY_FILE"
( cd "$DV121_DIR" && python3 "$BENCH_PY" regress \
    --baseline "$PREV_FILE" --run "$TODAY_FILE" \
    --out "$REPORT" --markdown )
RC=$?
log "report written to $REPORT"
case "$RC" in
  0) log "RESULT: clean — no regressions vs $(basename "$PREV_FILE") (exit 0)" ;;
  1) log "RESULT: REGRESSIONS FOUND vs $(basename "$PREV_FILE") (exit 1) — investigate before merging" ;;
  *) log "RESULT: regress returned exit $RC" ;;
esac
exit "$RC"
