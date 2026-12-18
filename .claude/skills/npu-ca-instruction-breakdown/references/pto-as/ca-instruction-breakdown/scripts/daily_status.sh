#!/usr/bin/env bash
# daily_status.sh — emit a JSON status of the daily refresh for the dashboard.
# Polled by serve_b10.py's /daily/status endpoint (SSH to ecs).
set -uo pipefail

LOG_DIR="$HOME/pto-vmi/logs"
SUMMARY="$LOG_DIR/daily_refresh_summary.json"
PER_KERNEL="$LOG_DIR/per_kernel.tsv"

RUNNING=0
pgrep -f 'daily_refresh[.]sh' >/dev/null 2>&1 && RUNNING=1

DONE=0
[[ -f "$PER_KERNEL" ]] && DONE=$(wc -l < "$PER_KERNEL" 2>/dev/null || echo 0)

STATUS="idle"
COMMIT=""
if [[ "$RUNNING" == "1" ]]; then STATUS="running"; fi
if [[ -f "$SUMMARY" ]]; then
  STATUS=$(python3 -c "import json;print(json.load(open('$SUMMARY')).get('status','running'))" 2>/dev/null || echo running)
  COMMIT=$(python3 -c "import json;print(json.load(open('$SUMMARY')).get('pto_vmi_commit',''))" 2>/dev/null || echo "")
fi

TAIL=$(tail -6 "$LOG_DIR/daily_refresh.log" 2>/dev/null | sed 's/"/\\"/g' | tr '\n' ' ')

python3 - "$RUNNING" "$DONE" "$STATUS" "$COMMIT" "$TAIL" <<'PYEOF'
import json, sys
print(json.dumps({
    "running": bool(int(sys.argv[1])),
    "done_kernels": int(sys.argv[2]),
    "status": sys.argv[3],
    "pto_vmi_commit": sys.argv[4],
    "log_tail": sys.argv[5],
}))
PYEOF