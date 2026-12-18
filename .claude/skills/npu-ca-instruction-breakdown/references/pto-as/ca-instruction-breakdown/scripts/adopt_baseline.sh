#!/usr/bin/env bash
# adopt_baseline.sh --whl <file> — install a ptoas whl into the BASELINE venv
# (~/.venv-ptoas312), which the daily refresh uses. Non-destructive to the
# dashboard; the prior ptoas version is recorded to .ptoas_previous_version so
# the upgrade is reversible (reinstall the old whl to roll back).
#
# Invoked by serve_b10.py when a user clicks "Adopt as baseline" in the
# Version Comparison tab.
set -uo pipefail

WHL=""
REFRESH=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --whl) WHL="$2"; shift 2 ;;
    --refresh) REFRESH=1; shift ;;
    *) shift ;;
  esac
done

BASE_VENV="${BASE_VENV:-$HOME/.venv-ptoas312}"
LOG="$HOME/pto-vmi/logs/adopt_baseline.log"
mkdir -p "$(dirname "$LOG")"
log(){ echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

log "=== adopt_baseline.sh START ==="
if [[ -z "$WHL" || ! -f "$WHL" ]]; then
  log "ERROR: no whl provided (--whl <path>)"
  exit 1
fi

PREV=$("$BASE_VENV/bin/python3" -c "
import importlib.metadata as m
for n in ('ptoas-vmi','ptoas','pto_as'):
    try:
        print(m.version(n)); break
    except Exception:
        pass
" 2>/dev/null || true)
[ -z "$PREV" ] && PREV="unknown"
echo "$PREV" > "$BASE_VENV/.ptoas_previous_version"
log "adopting $(basename "$WHL")  (previous ptoas=$PREV)"

"$BASE_VENV/bin/pip" install --force-reinstall --no-deps "$WHL" >>"$LOG" 2>&1 \
  || { log "ERROR: pip install failed"; exit 1; }

# Re-apply the VMI-namespace monkey-patch (pto.vmi.mask_and/constant_mask +
# vload/vstore repeat_stride) so this ptoas version's bundled ptodsl gets the
# patched DSL surface too. Idempotent; also (re)installs the sitecustomize hook.
bash "$HOME/npu_skills/pto-as/ca-instruction-breakdown/scripts/install_pto_vmi_patch.sh" "$BASE_VENV" >>"$LOG" 2>&1 \
  || log "WARN: pto_vmi_patch install failed"

NEW=$("$BASE_VENV/bin/python3" -c "
import importlib.metadata as m
for n in ('ptoas-vmi','ptoas','pto_as'):
    try:
        print(m.version(n)); break
    except Exception:
        pass
" 2>/dev/null || true)
[ -z "$NEW" ] && NEW="unknown"
log "baseline ptoas now $NEW (was $PREV). The next daily refresh will use it."

mkdir -p ~/whl_incoming/processed
mv "$WHL" ~/whl_incoming/processed/ 2>/dev/null
echo "ADOPTED $NEW (was $PREV)"
log "=== adopt_baseline.sh DONE ($NEW) ==="

if [[ "$REFRESH" == "1" ]]; then
  log "refresh requested — triggering daily_refresh.sh with the new baseline"
  nohup bash "$HOME/npu_skills/pto-as/ca-instruction-breakdown/scripts/daily_refresh.sh" \
    >/dev/null 2>&1 &
  echo "REFRESH_STARTED"
else
  # no refresh → this run is DONE here. Signal it so /run/status clears the
  # b10 'starting' marker (otherwise the panel would stick for the 2h TTL).
  printf '{"phase":"done","detail":"baseline %s adopted","progress":100,"timestamp":%s}\n' "$NEW" "$(date +%s)" \
    > "$HOME/pto-vmi/logs/sim_progress.json"
fi