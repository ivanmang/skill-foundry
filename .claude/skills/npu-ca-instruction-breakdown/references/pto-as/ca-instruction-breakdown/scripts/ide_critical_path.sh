#!/usr/bin/env bash
# ide_critical_path.sh <session> <kernel> <case_id> — compute the critical path
# of the EDITED CCE source inside an Explorer sandbox, reusing critical_path.py.
# Outputs one JSON line (critical_path / depth / chain, or {"error": ...}).
set -uo pipefail

SESSION="${1:-}"; KERNEL="${2:-}"; CASE="${3:-}"
SB="$HOME/ide_sandbox/$SESSION/cce/$KERNEL"
CPP=""
if [[ -d "$SB" ]]; then
  CPP=$(ls "$SB"/*.cpp 2>/dev/null | grep -v main.cpp | head -1 || true)
  [[ -z "$CPP" ]] && CPP=$(ls "$SB"/*.cpp 2>/dev/null | head -1 || true)
fi
if [[ -z "$CPP" || ! -f "$CPP" ]]; then
  echo '{"error":"no edited CCE source in sandbox"}'
  exit 0
fi

python3 - "$KERNEL" "$CASE" "$CPP" <<'PYEOF'
import json, sys, os
kernel, case_id, cpp = sys.argv[1:4]
sys.path.insert(0, os.path.expanduser("~/vmi-dashboard/scripts"))
import critical_path as cp
dag = cp.build_source_dag(kernel, case_id, cpp)
if not dag or not dag.get("nodes"):
    print(json.dumps({"error": "could not parse __VEC_SCOPE__ from edited source"}))
else:
    chain = [dag["nodes"][i] for i in dag["critical"]]
    print(json.dumps({
        "critical_path": dag["critical_path"],
        "depth": len(dag["nodes"]),
        "critical_depth": len(chain),
        "chain": chain,
    }))
PYEOF