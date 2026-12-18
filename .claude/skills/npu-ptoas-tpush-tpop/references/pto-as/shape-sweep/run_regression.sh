#!/usr/bin/env bash
# ============================================================================
# VMI/CCE Regular Regression Suite — 2-host model (ecs + b10)
# Runs on LOCAL, orchestrates sweeps on remote hosts via SSH.
#
# CONFIG: Set these env vars (or export from ~/.vmi-regression.env):
#   ECS_HOST   — SSH alias for ecs/x86_64 host (default: ecs)
#   B10_HOST   — SSH alias for b10/aarch64 host (default: b10)
#   ECS_WORKDIR — working dir on ecs (default: ~/shape-sweep)
#   B10_WORKDIR — working dir on b10 (default: ~/b10_sweep)
#
# Usage: ./run_regression.sh [--grid]   # --grid adds 8-shape variation sweep
# ============================================================================
set -uo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
TS=$(date +%Y%m%d_%H%M%S)
RESULTS_DIR="$SCRIPT_DIR/results"
mkdir -p "$RESULTS_DIR"
GRID="${1:---single}"

ECS_HOST="${ECS_HOST:-ecs}"
B10_HOST="${B10_HOST:-b10}"
ECS_WORKDIR="${ECS_WORKDIR:-\$HOME/shape-sweep}"
B10_WORKDIR="${B10_WORKDIR:-\$HOME/b10_sweep}"

echo "[$(date +%T)] VMI/CCE Regression Suite — $GRID mode"
echo "  $ECS_HOST: x86_64 — CCE + DSL"
echo "  $B10_HOST: aarch64 — CCE only"

# --- 1. Sync scripts to both hosts ---
echo "[$(date +%T)] Syncing scripts..."
rsync -az -e ssh "$SCRIPT_DIR"/{theory_predict.py,gen_final_report.py,gen_dsl_grid.py,sweep_host.sh,update_skills.py} "$ECS_HOST":"$ECS_WORKDIR"/ 2>/dev/null
rsync -az -e ssh "$SCRIPT_DIR"/{theory_predict.py,gen_final_report.py,sweep_host.sh} "$B10_HOST":"$B10_WORKDIR"/ 2>/dev/null

# --- 2. Launch parallel sweeps (unified sweep_host.sh with flags) ---
echo "[$(date +%T)] Launching sweeps in parallel..."
GRID_FLAG=""; [ "$GRID" = "--grid" ] && GRID_FLAG="--grid"

# ecs: CCE + DSL (x86_64, no truncation)
ssh "$ECS_HOST" "cd $ECS_WORKDIR && HOST_TAG=ecs nohup bash sweep_host.sh $GRID_FLAG > /tmp/ecs_sweep.log 2>&1 & echo \$!" > /tmp/ecs_pid
# b10: CCE only (aarch64, --no-dsl because msprof truncates)
ssh "$B10_HOST" "cd $B10_WORKDIR && HOST_TAG=b10 ASCEND_HOME=/usr/local/Ascend/cann_9b2/cann-9.0.0-beta.2 SOC=Ascend950PR_9599 nohup bash sweep_host.sh $GRID_FLAG --no-dsl > /tmp/b10_sweep.log 2>&1 & echo \$!" > /tmp/b10_pid

ECS_PID=$(cat /tmp/ecs_pid); B10_PID=$(cat /tmp/b10_pid)
echo "  $ECS_HOST PID: $ECS_PID  |  $B10_HOST PID: $B10_PID"

# --- 3. Wait for both ---
echo "[$(date +%T)] Waiting for both sweeps..."
ssh "$ECS_HOST" "while kill -0 $ECS_PID 2>/dev/null; do sleep 60; done" &
ssh "$B10_HOST" "while kill -0 $B10_PID 2>/dev/null; do sleep 60; done" &
wait
echo "[$(date +%T)] Both sweeps complete."

# --- 4. Collect results ---
ECS_CCE=$(ssh "$ECS_HOST" "ls -t $ECS_WORKDIR/results/*_cce_ecs.jsonl 2>/dev/null | head -1")
ECS_DSL=$(ssh "$ECS_HOST" "ls -t $ECS_WORKDIR/results/*_dsl_ecs.jsonl 2>/dev/null | head -1")
B10_CCE=$(ssh "$B10_HOST" "ls -t $B10_WORKDIR/results/*_cce_b10.jsonl 2>/dev/null | head -1")

echo "[$(date +%T)] Collecting results..."
mkdir -p /tmp/regression_data
scp "$ECS_CCE" /tmp/regression_data/cce_ecs.jsonl 2>/dev/null
scp "$ECS_DSL" /tmp/regression_data/dsl_ecs.jsonl 2>/dev/null
scp "$B10_CCE" /tmp/regression_data/cce_b10.jsonl 2>/dev/null

echo "  $ECS_HOST CCE: $(wc -l < /tmp/regression_data/cce_ecs.jsonl 2>/dev/null) cases"
echo "  $ECS_HOST DSL: $(wc -l < /tmp/regression_data/dsl_ecs.jsonl 2>/dev/null) cases"
echo "  $B10_HOST CCE: $(wc -l < /tmp/regression_data/cce_b10.jsonl 2>/dev/null) cases"

# --- 5. Generate report ---
echo "[$(date +%T)] Generating report..."
cd "$SCRIPT_DIR"
python3 gen_final_report.py > "$RESULTS_DIR/regression-report-$TS.md" 2>/tmp/regression.err
[ -s /tmp/regression.err ] && { echo "[WARN] report errors:"; tail -3 /tmp/regression.err; }
REPORT="$RESULTS_DIR/regression-report-$TS.md"
echo "[$(date +%T)] Report: $REPORT ($(wc -l < "$REPORT") lines)"

# --- 6. Auto-update skill docs ---
echo "[$(date +%T)] Updating skill docs..."
python3 "$SCRIPT_DIR/update_skills.py" "$REPORT" 2>/tmp/skills_update.err
[ -s /tmp/skills_update.err ] && { echo "[WARN] skill update errors:"; tail -3 /tmp/skills_update.err; }

# --- 7. Regression diff ---
LAST=$(ls -t "$RESULTS_DIR"/regression-report-*.md 2>/dev/null | sed -n 2p)
if [ -n "$LAST" ]; then
  OLD=$(grep "MEM-L" "$LAST" | head -1 | grep -oP '\d+' | head -1)
  NEW=$(grep "MEM-L" "$REPORT" | head -1 | grep -oP '\d+' | head -1)
  echo "[$(date +%T)] Regression check: MEM-L was=$OLD now=$NEW"
  [ "$OLD" != "$NEW" ] && [ -n "$OLD" ] && [ -n "$NEW" ] && echo "  ⚠️ Bound distribution changed by $((NEW-OLD))" || echo "  ✓ stable"
fi
echo "ALL_DONE"
