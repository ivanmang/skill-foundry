#!/usr/bin/env bash
# trigger_run.sh — whl-upload → install → full-kernel sim → version snapshot.
#
# Called by vmi-dashboard's serve_b10.py when a user uploads a .whl in the
# Compare tab. Installs the uploaded ptoas whl into a SEPARATE directory
# (pip install --target, NON-destructive — the baseline ~/.venv-ptoas312 stays
# on 0.1.6), runs the full-kernel dashboard sim with the new ptoas shadowed via
# PYTHONPATH (PTOAS_OVERRIDE_DIR) + CANN 9.1.0 + the A5 camodel sim, writes
# progress to sim_progress.json (polled by the frontend), freezes a version
# snapshot into ~/vmi-dashboard/data/versions/<tag>/, updates versions.json,
# and syncs the snapshot to b10.
#
# Usage (invoked by serve_b10.py over SSH):
#   nohup bash ~/npu_skills/pto-as/ca-instruction-breakdown/scripts/trigger_run.sh \
#       --whl ~/whl_incoming/<file>.whl > ~/pto-vmi/logs/trigger_run.log 2>&1 &
set -uo pipefail

REPO="${PTO_VMI_REPO:-$HOME/pto-vmi}"
DASH="${VMI_DASH:-$HOME/vmi-dashboard}"
SKILL="${NPU_SKILLS:-$HOME/npu_skills/pto-as/ca-instruction-breakdown}"
CANN_ROOT="${CANN_ROOT:-/usr/local/CANN/cann-9.1.0}"     # release 9.1.0 has the A5 (950PR) sim
BASE_VENV="${BASE_VENV:-$HOME/.venv-ptoas312}"            # baseline 0.1.6 venv (NEVER modified)
OVERRIDE_DIR="${PTOAS_OVERRIDE_DIR:-$HOME/.venv-ptoas-override}"  # per-upload ptoas dir (non-destructive)
SOC="${SOC_VERSION:-Ascend950PR_9599}"
DASH_HOST="${DASH_HOST:-b10}"
LOG="$REPO/logs/trigger_run.log"
PROGRESS_FILE="$REPO/logs/sim_progress.json"
RUNNER="$HOME/run_dashboard_refresh.sh"

WHL=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --whl) WHL="$2"; shift 2 ;;
    *) shift ;;
  esac
done

mkdir -p "$REPO/logs"
log(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }
progress(){  # → sim_progress.json (polled by frontend /sim/progress)
  local phase="$1" detail="$2" pct="$3"
  printf '{"phase":"%s","detail":"%s","progress":%s,"timestamp":%s}\n' \
    "$phase" "$detail" "$pct" "$(date +%s)" > "$PROGRESS_FILE"
}

log "=== trigger_run.sh START ==="
progress "initializing" "Starting whl compare run..." 0

# ---- single full-run lock: only one full-kernel run at a time on this host ----
LOCK_DIR="$HOME/pto-vmi/logs/full_run.lock"
if [[ -d "$LOCK_DIR" ]]; then
  LOCK_PID=$(cat "$LOCK_DIR/pid" 2>/dev/null || echo "")
  if [[ -n "$LOCK_PID" ]] && kill -0 "$LOCK_PID" 2>/dev/null; then
    log "ABORT: another full run is already in progress — $(cat "$LOCK_DIR/info" 2>/dev/null | tr '\n' ' ')"
    progress "error" "Another full run is already in progress" 0
    exit 2
  fi
  rm -rf "$LOCK_DIR"   # stale lock from a dead process
fi
mkdir -p "$LOCK_DIR"
echo "$$" > "$LOCK_DIR/pid"
printf 'type=snapshot version=%s started=%s\n' "$(basename "$WHL")" "$(date -Iseconds)" > "$LOCK_DIR/info"
trap 'rm -rf "$LOCK_DIR"' EXIT

# 1. validate whl
if [[ -z "$WHL" || ! -f "$WHL" ]]; then
  log "ERROR: no whl provided (--whl <path>)"; progress "error" "No whl provided" 0; exit 1
fi
log "whl: $WHL ($(basename "$WHL"))"

# 2. install the uploaded ptoas whl into OVERRIDE_DIR (NON-destructive: uses the
#    baseline venv's pip with --target, so ptoas lands in OVERRIDE_DIR only;
#    the baseline ~/.venv-ptoas312 is never touched). ptodsl/numpy/ml_dtypes
#    are NOT installed here — they come from the baseline venv at run time.
#    (The VMI-namespace patch is applied at runtime by the baseline venv's
#    sitecustomize, so the shadowed version gets the same pto.vmi surface.)
progress "whl_install" "Installing $(basename "$WHL") (non-destructive)..." 10
rm -rf "$OVERRIDE_DIR"; mkdir -p "$OVERRIDE_DIR"
"$BASE_VENV/bin/pip" install --no-deps --target "$OVERRIDE_DIR" "$WHL" >>"$LOG" 2>&1 \
  || { log "ERROR: whl install failed"; progress "error" "whl install failed" 10; exit 1; }
# self-heal: ensure the baseline venv still has the VMI-namespace patch installed
# (it auto-applies to whichever ptodsl is active, incl. the shadowed OVERRIDE_DIR).
bash "$SKILL/scripts/install_pto_vmi_patch.sh" "$BASE_VENV" >>"$LOG" 2>&1 \
  || log "WARN: pto_vmi_patch install failed"

# 3. determine version tag + sanity-check the shadowed import. Try several
#    dist names (ptoas-vmi / ptoas / pto_as) so an uploaded wheel with any
#    packaging name still resolves its version.
PTOAS_V="$("$BASE_VENV/bin/python3" -c "
import sys
sys.path.insert(0, '$OVERRIDE_DIR')
import importlib.metadata as m
for n in ('ptoas-vmi', 'ptoas', 'pto_as'):
    try:
        print(m.version(n)); break
    except Exception:
        pass
" 2>/dev/null)"
if [[ -z "$PTOAS_V" ]]; then
  log "ERROR: could not read shadowed ptoas version"; progress "error" "ptoas version unreadable" 12; exit 1
fi
# ptodsl version from the shared probe. NOTE: pto_version.sh also emits PTOAS_V
# (read from the BASELINE venv, which does NOT see OVERRIDE_DIR) — so preserve
# the SHADOWED ptoas above and build VERSION_TAG from THAT. Without this the
# snapshot tag silently reverts to the baseline (e.g. 0.1.6 instead of 0.1.9)
# and the report lands in data/versions/<baseline>/, clobbering the daily
# baseline snapshot while versions.json points at a dir that was never written.
SHADOWED_PTOAS_V="$PTOAS_V"
eval "$(bash "$SKILL/scripts/pto_version.sh" "$BASE_VENV")"
PTODSL_V="$PTODSL_V"
VERSION_TAG="v${SHADOWED_PTOAS_V}_ptodsl${PTODSL_V}"
log "version: ptoas=$SHADOWED_PTOAS_V (shadowed from $OVERRIDE_DIR) ptodsl=$PTODSL_V tag=$VERSION_TAG"
progress "whl_install" "ptoas=$SHADOWED_PTOAS_V ptodsl=$PTODSL_V → $VERSION_TAG" 15

# move whl to processed (so it's not re-picked by the pipeline)
mkdir -p ~/whl_incoming/processed
mv "$WHL" ~/whl_incoming/processed/ 2>/dev/null

# 4. run the full-kernel sim in SNAPSHOT mode (VERSION_TAG set → writes to
#    data/versions/<tag>/, does NOT touch the main dashboard data). The runner
#    uses the BASELINE venv (for ptodsl/numpy/ml_dtypes + the camodel env) with
#    PTOAS_OVERRIDE_DIR shadowing ptoas to the uploaded version.
#    Kernel count is read from demo_kernels.md (same as the runner), not hardcoded.
TOTAL=$(grep -P '^\s+[A-Z]' "$REPO/docs/demo_kernels.md" 2>/dev/null \
  | sed 's/[[:space:]]*$//;s/^[[:space:]]*//' \
  | grep -P '^[A-Za-z][A-Za-z0-9]+(Kernel|Cast|In|Nz)$' | sort -u | wc -l)
TOTAL=${TOTAL// /}; [[ "$TOTAL" =~ ^[0-9]+$ ]] && [[ "$TOTAL" -gt 0 ]] || TOTAL=43

progress "sim" "Running $TOTAL-kernel sim (0/$TOTAL)..." 20
[[ -f "$RUNNER" ]] || { log "ERROR: runner not found at $RUNNER"; progress "error" "Runner missing" 20; exit 1; }

rm -f "$REPO/logs/run_dashboard_refresh.DONE"
CANN_ROOT="$CANN_ROOT" PTO_VENV="$BASE_VENV" PTOAS_OVERRIDE_DIR="$OVERRIDE_DIR" \
JOBS=3 PER_CASE_TIMEOUT=1200 VERSION_TAG="$VERSION_TAG" \
  nohup bash "$RUNNER" >>"$LOG" 2>&1 &
RUNNER_PID=$!
log "runner launched PID=$RUNNER_PID (snapshot mode, ptoas=$SHADOWED_PTOAS_V shadowed, tag=$VERSION_TAG)"

# 5. poll per_kernel.tsv for progress until the runner's DONE marker appears
while kill -0 "$RUNNER_PID" 2>/dev/null; do
  if [[ -f "$REPO/logs/run_dashboard_refresh.DONE" ]]; then break; fi
  done_n=$(awk 'END{print NR}' "$REPO/logs/per_kernel.tsv" 2>/dev/null || echo 0)
  pct=$((20 + done_n * 65 / TOTAL))
  progress "sim" "Running sim ($done_n/$TOTAL kernels)..." "$pct"
  sleep 8
done
wait "$RUNNER_PID" 2>/dev/null
progress "sim" "Sim + analysis complete" 88

# 6. verify the snapshot was written
VER_DIR="$DASH/data/versions/$VERSION_TAG"
if [[ ! -f "$VER_DIR/cce_vmi_ca_report_real.json" ]]; then
  log "ERROR: version snapshot not produced ($VER_DIR/cce_vmi_ca_report_real.json missing)"
  progress "error" "Snapshot not produced — see logs" 88; exit 1
fi
log "snapshot: $VER_DIR/cce_vmi_ca_report_real.json"
progress "deploy" "Syncing version snapshot to dashboard host ($DASH_HOST)..." 92

# 7. sync the version snapshot + versions.json to the dashboard host (b10)
ssh -o ConnectTimeout=10 "$DASH_HOST" "mkdir -p '$VER_DIR'" 2>>"$LOG"
scp -q -o ConnectTimeout=10 "$VER_DIR/cce_vmi_ca_report_real.json" "$DASH_HOST:$VER_DIR/" 2>>"$LOG"
scp -q -o ConnectTimeout=10 "$VER_DIR/cce_vmi_ca_report_real.md"   "$DASH_HOST:$VER_DIR/" 2>>"$LOG"
scp -q -o ConnectTimeout=10 "$VER_DIR/cce_ca_instr_analysis_30k.json" "$DASH_HOST:$VER_DIR/" 2>>"$LOG"
scp -q -o ConnectTimeout=10 "$VER_DIR/vmi_ca_instr_analysis_30k.json" "$DASH_HOST:$VER_DIR/" 2>>"$LOG"
scp -q -o ConnectTimeout=10 "$DASH/data/versions/versions.json" "$DASH_HOST:$DASH/data/versions/versions.json" 2>>"$LOG"

log "synced $VERSION_TAG snapshot to $DASH_HOST"
progress "done" "$VERSION_TAG ready in the Compare tab (ptoas $SHADOWED_PTOAS_V)" 100
log "=== trigger_run.sh DONE ($VERSION_TAG) ==="
