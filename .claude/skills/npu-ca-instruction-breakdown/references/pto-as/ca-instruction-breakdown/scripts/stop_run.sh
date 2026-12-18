#!/usr/bin/env bash
# stop_run.sh — stop the currently running full run (daily refresh / snapshot)
# on this host: kill its process tree, release the lock, reset sim progress.
# Invoked by serve_b10.py POST /run/stop (SSH to ecs).
set -uo pipefail

LOCK="$HOME/pto-vmi/logs/full_run.lock"
SIM_PROGRESS="$HOME/pto-vmi/logs/sim_progress.json"

killtree(){
  local p="$1" kids k
  kids=$(pgrep -P "$p" 2>/dev/null || true)
  for k in $kids; do killtree "$k"; done
  kill "$p" 2>/dev/null || true
}

PID=""
[[ -f "$LOCK/pid" ]] && PID=$(cat "$LOCK/pid" 2>/dev/null || true)

if [[ -n "$PID" && "$PID" != "0" ]]; then
  killtree "$PID"
fi

# backstop: any full-run / runner scripts still alive (patterns use [.] to avoid
# pkill matching its own command line)
pkill -f 'run_dashboard_refresh[.]sh' 2>/dev/null || true
pkill -f 'daily_refresh[.]sh' 2>/dev/null || true
pkill -f 'trigger_run[.]sh' 2>/dev/null || true
pkill -f 'run_explorer_build[.]sh' 2>/dev/null || true

sleep 2
# force-kill any stragglers that ignored TERM
pkill -9 -f 'run_dashboard_refresh[.]sh' 2>/dev/null || true
pkill -9 -f 'daily_refresh[.]sh' 2>/dev/null || true
pkill -9 -f 'trigger_run[.]sh' 2>/dev/null || true

rm -rf "$LOCK" 2>/dev/null || true
printf '{"phase":"idle","detail":"stopped by user","progress":0,"timestamp":%s}\n' "$(date +%s)" > "$SIM_PROGRESS"
echo "STOPPED"