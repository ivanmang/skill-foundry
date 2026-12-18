#!/usr/bin/env bash
# run_status.sh — report whether a full-kernel run (daily refresh or snapshot)
# is currently active on this host. Polled by serve_b10.py /run/status.
set -uo pipefail

LOCK_DIR="$HOME/pto-vmi/logs/full_run.lock"

if [[ -d "$LOCK_DIR" ]]; then
  PID=$(cat "$LOCK_DIR/pid" 2>/dev/null || echo "")
  INFO=$(cat "$LOCK_DIR/info" 2>/dev/null | tr '\n' ' ')
  if [[ -n "$PID" ]] && kill -0 "$PID" 2>/dev/null; then
    echo "BUSY ${INFO:-pid=$PID}"
  else
    echo "FREE"   # stale lock (owner process is dead)
  fi
else
  echo "FREE"
fi