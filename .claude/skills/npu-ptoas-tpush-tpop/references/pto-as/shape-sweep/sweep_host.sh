#!/usr/bin/env bash
# ============================================================================
# Unified host sweep — CCE (and optionally DSL) on any A5 sim host.
# Merges sweep_ecs.sh + sweep_b10.sh into one parameterized script.
#
# CONFIG (env vars, with $HOME-based defaults):
#   ASCEND_HOME — CANN root (default: ~/Ascend/cann-9.0.0-alpha.1)
#   SOC         — simulator SOC version (default: Ascend910_9599)
#   PTOAS_VENV  — ptoas venv, only needed for DSL (default: ~/miniconda3/envs/ptoas)
#   PTO_INC     — pto-isa include (default: ~/pto-isa/include)
#   CCE_ROOT    — pto-vmi/cce (default: ~/pto-vmi/cce)
#   DSL_ROOT    — pto-vmi/dsl (default: ~/pto-vmi/dsl)
#   OUT_DIR     — results dir (default: ~/shape-sweep/results)
#
# Usage: ./sweep_host.sh [--grid] [--no-dsl] [--no-cce]
#   --grid    : 8-shape variation (cols {VL/2,VL,2VL,4VL} × rows {8,16})
#   --no-dsl  : skip DSL sweep (for aarch64 hosts where DSL truncates)
#   --no-cce  : skip CCE sweep
# Output: <ts>_{cce,dsl}_<host>.jsonl
# ============================================================================
set -uo pipefail
ASCEND="${ASCEND_HOME:-$HOME/Ascend/cann-9.0.0-alpha.1}"
SOC="${SOC:-Ascend910_9599}"
SIMLIB="$ASCEND/tools/simulator/$SOC/lib"
CAMODEL="$ASCEND/tools/simulator/$SOC/camodel"
VENV="${PTOAS_VENV:-$HOME/miniconda3/envs/ptoas}"
PTO_INC="${PTO_INC:-$HOME/pto-isa/include}"
CCE_ROOT="${CCE_ROOT:-$HOME/pto-vmi/cce}"
DSL_ROOT="${DSL_ROOT:-$HOME/pto-vmi/dsl}"
OUT_DIR="${OUT_DIR:-$HOME/shape-sweep/results}"
HOST_TAG="${HOST_TAG:-host}"
TS=$(date +%Y%m%d_%H%M%S)
mkdir -p "$OUT_DIR"

# Parse args
MODE="single"; DO_CCE=1; DO_DSL=1
for arg in "$@"; do
  case "$arg" in
    --grid) MODE="grid" ;; --no-dsl) DO_DSL=0 ;; --no-cce) DO_CCE=0 ;;
  esac
done

CCE_OUT="$OUT_DIR/${TS}_cce_${HOST_TAG}.jsonl"
DSL_OUT="$OUT_DIR/${TS}_dsl_${HOST_TAG}.jsonl"
LOGF="$OUT_DIR/${TS}_${HOST_TAG}.progress"; : > "$LOGF"

source "$ASCEND/bin/setenv.bash" 2>/dev/null || source "$ASCEND/set_env.sh" 2>/dev/null
export LD_LIBRARY_PATH="$SIMLIB:$ASCEND/lib64:${LD_LIBRARY_PATH}"
if [ "$DO_DSL" = "1" ]; then
  export PATH="$VENV/bin:$PATH"; export PTOAS_BIN="$VENV/bin/ptoas"
fi

# --- Shared metric extraction (used by both CCE and DSL) ---
extract_and_emit() {  # $1=dump $2=outfile $3=kernel $4=case $5=caselog
  local D="$1" OUT="$2" K="$3" C="$4" LOG="$5"
  local VFR=$(grep -aoP 'vf_real_execute_time: \K\d+' "$D" 2>/dev/null|head -1)
  local PASS=$(grep -aoE "\[  PASSED  \]|\[  FAILED  \]|^PASS " "$LOG" 2>/dev/null|head -1)
  if [ -n "$VFR" ]; then
    local WAIT=$(grep -a "WAIT_FLAG.*MTE2.*VEC" "$D" 2>/dev/null|tail -1|grep -oP '^\[info\] \[\K\d+'|sed 's/^0*//')
    local FIRST=$(grep -a "RVEC" "$D" 2>/dev/null|head -1|grep -oP '^\[info\] \[\K\d+'|sed 's/^0*//')
    local LAST=$(grep -a "RVEC" "$D" 2>/dev/null|tail -1|grep -oP '^\[info\] \[\K\d+'|sed 's/^0*//')
    local MIX=$(grep -aoP 'RV_\w+' "$D" 2>/dev/null|sort|uniq -c|sort -rn|awk '{printf "%s:%d,",$2,$1}'|sed 's/,$//')
    echo "{\"kernel\":\"$K\",\"case\":\"$C\",\"vf_real\":${VFR},\"vf_compute\":$((${LAST:-0}-${FIRST:-0})),\"mte2_wait\":$((${FIRST:-0}-${WAIT:-0})),\"vloop\":$(grep -ac "VLOOP" "$D" 2>/dev/null),\"mix\":\"$MIX\",\"status\":\"${PASS:-NONE}\"}" >> "$OUT"
  else
    echo "{\"kernel\":\"$K\",\"case\":\"$C\",\"vf_real\":null,\"status\":\"${PASS:-TRUNCATED}\"}" >> "$OUT"
  fi
}

# ==================== CCE SWEEP ====================
if [ "$DO_CCE" = "1" ]; then
  echo "[$(date +%T)] CCE sweep ($HOST_TAG, mode=$MODE)" | tee -a "$LOGF"
  mapfile -t KERNELS < <(ls -d "$CCE_ROOT"/*/ | xargs -n1 basename)
  i=0; n=${#KERNELS[@]}
  for KERNEL in "${KERNELS[@]}"; do
    i=$((i+1)); echo "[$i/$n] CCE: $KERNEL" >> "$LOGF"
    KD="$CCE_ROOT/$KERNEL"; [ -d "$KD" ] || { echo "{\"kernel\":\"$KERNEL\",\"status\":\"NO_DIR\"}" >> "$CCE_OUT"; continue; }
    cd "$KD"
    # bf16 fix (aarch64 bisheng rejects __bf16)
    grep -q "using bfloat16_t = __bf16" main.cpp 2>/dev/null && sed -i 's/using bfloat16_t = __bf16;/using bfloat16_t = uint16_t;/' main.cpp
    rm -rf build; mkdir build; cd build
    if ! { cmake -DRUN_MODE=sim -DSOC_VERSION=$SOC -DCMAKE_CXX_FLAGS="-I$PTO_INC" -DCMAKE_C_FLAGS="-I$PTO_INC" .. >/tmp/sw_cmake.log 2>&1 && make -j16 >/tmp/sw_make.log 2>&1; }; then
      echo "{\"kernel\":\"$KERNEL\",\"status\":\"BUILD_FAIL\"}" >> "$CCE_OUT"; continue
    fi
    BIN=$(find . -maxdepth 1 -type f -executable ! -name "*.so"|head -1)
    [ -n "$BIN" ] || { echo "{\"kernel\":\"$KERNEL\",\"status\":\"NO_BIN\"}" >> "$CCE_OUT"; continue; }
    python3 ../gen_data.py >/dev/null 2>&1 || true
    export CAMODEL_LOG_PATH=camodel_log; mkdir -p camodel_log log/ub_log
    # grid mode: prefer grid_R cases; single: use case*
    if [ "$MODE" = "grid" ]; then
      CASES=$("$BIN" --gtest_list_tests 2>/dev/null | grep -E "grid_R" | sed 's/^\s*//')
    else
      CASES=$("$BIN" --gtest_list_tests 2>/dev/null | grep -E "^\s+case" | sed 's/^\s*//')
    fi
    [ -z "$CASES" ] && CASES=$("$BIN" --gtest_list_tests 2>/dev/null | grep -E "^\s+case" | sed 's/^\s*//' | head -1)
    for C in $CASES; do
      pkill -9 "$(basename "$BIN")" 2>/dev/null; sleep 0.3
      rm -f camodel_log/core0.veccore0.instr_log.dump
      timeout 180 "$BIN" --gtest_filter="*$C*" >/tmp/sw_case.log 2>&1
      extract_and_emit camodel_log/core0.veccore0.instr_log.dump "$CCE_OUT" "$KERNEL" "$C" /tmp/sw_case.log
    done
  done
  cd "$CCE_ROOT" && git checkout -- */main.cpp 2>/dev/null
  echo "[$(date +%T)] CCE done: $(wc -l < "$CCE_OUT") cases" | tee -a "$LOGF"
fi

# ==================== DSL SWEEP ====================
if [ "$DO_DSL" = "1" ]; then
  echo "[$(date +%T)] DSL sweep ($HOST_TAG, mode=$MODE)" | tee -a "$LOGF"
  export CAMODEL_LOG_PATH=/tmp/dsl_camodel; mkdir -p "$CAMODEL_LOG_PATH" "$DSL_ROOT/log/ub_log"
  if [ "$MODE" = "grid" ]; then
    cd "$HOME/shape-sweep" 2>/dev/null && python3 gen_dsl_grid.py >/dev/null 2>&1
    mapfile -t DSL_CASES < <(find "$DSL_ROOT" -name "*_grid_R*_C*.py" | sort)
  else
    mapfile -t DSL_CASES < <(find "$DSL_ROOT" -name "*.py" ! -name "_*" ! -name "*_grid_*" ! -name "*_sweep_*" | sort)
  fi
  i=0; n=${#DSL_CASES[@]}
  for PY in "${DSL_CASES[@]}"; do
    i=$((i+1)); K=$(basename "$(dirname "$PY")"); CN=$(basename "$PY" .py)
    echo "[$i/$n] DSL: $CN" >> "$LOGF"
    # temp-copy pto_level fix (don't mutate tracked repo files)
    RUNCASE="$CAMODEL_LOG_PATH/_fixed_$(basename "$PY")"
    sed '/"pto_level": "level3",/d' "$PY" > "$RUNCASE" 2>/dev/null || cp "$PY" "$RUNCASE"
    pkill -9 -f "_fixed_$(basename "$PY")" 2>/dev/null; sleep 0.2
    rm -f "$CAMODEL_LOG_PATH/core0.veccore0.instr_log.dump"
    timeout 120 "$VENV/bin/python" "$RUNCASE" >/tmp/sw_case.log 2>&1
    extract_and_emit "$CAMODEL_LOG_PATH/core0.veccore0.instr_log.dump" "$DSL_OUT" "$K" "$CN" /tmp/sw_case.log
  done
  echo "[$(date +%T)] DSL done: $(wc -l < "$DSL_OUT") cases" | tee -a "$LOGF"
fi

echo "[$(date +%T)] ALL DONE ($HOST_TAG)" | tee -a "$LOGF"
