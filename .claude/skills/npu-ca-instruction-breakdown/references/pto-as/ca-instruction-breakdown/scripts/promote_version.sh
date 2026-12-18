#!/usr/bin/env bash
# promote_version.sh <tag> — make a snapshot the current daily baseline:
# copy its report into main data, adopt its whl (best-effort), rebuild
# web/data.js, set versions.json current, then commit + push so b10 pulls it.
set -uo pipefail

DASH="${VMI_DASH:-$HOME/vmi-dashboard}"
BASE_VENV="${BASE_VENV:-$HOME/.venv-ptoas312}"
CANN_ROOT="${CANN_ROOT:-/usr/local/CANN/cann-9.1.0}"
REPO="${PTO_VMI_REPO:-$HOME/pto-vmi}"
TAG="${1:-}"

[[ -z "$TAG" ]] && { echo '{"error":"no tag"}'; exit 0; }
cd "$DASH" 2>/dev/null || { echo '{"error":"no dash dir"}'; exit 0; }

SNAP="data/versions/$TAG"
[[ -f "$SNAP/cce_vmi_ca_report_real.json" ]] || { echo '{"error":"snapshot not found"}'; exit 0; }

# sync to latest so the push is fast-forward
git fetch origin main >/dev/null 2>&1 || true
git pull --ff-only origin main >/dev/null 2>&1 || true

# idempotence: already the current baseline → no-op (guards double-click promote
# from creating duplicate "promote" commits).
CUR=$(python3 -c "import json;print(json.load(open('data/versions/versions.json')).get('current') or '')" 2>/dev/null || true)
if [[ "$CUR" == "$TAG" ]]; then
  echo "{\"promoted\":false,\"tag\":\"$TAG\",\"note\":\"already current baseline\"}"
  exit 0
fi

# 1. copy snapshot -> main data
cp "$SNAP/cce_vmi_ca_report_real.json" data/cce_vmi_ca_report.json
cp "$SNAP/cce_vmi_ca_report_real.md"   data/cce_vmi_ca_report.md 2>/dev/null || true
cp "$SNAP/cce_ca_instr_analysis_30k.json" data/cce_ca_instr_analysis.json 2>/dev/null || true
cp "$SNAP/vmi_ca_instr_analysis_30k.json" data/vmi_ca_instr_analysis.json 2>/dev/null || true

# 2. adopt the matching whl into the baseline venv (REQUIRED — not best-effort).
#    If the whl can't be installed, the venv would keep running the OLD version,
#    and the next daily refresh would re-snapshot it and silently revert `current`.
ADOPTED=""
VERSION=$(python3 -c "import json; d=json.load(open('data/versions/versions.json')); print(next((v.get('ptoas','') for v in d['versions'] if v.get('tag')=='$TAG'), ''))" 2>/dev/null || true)
VER_NUM=$(echo "$VERSION" | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1 || true)
if [[ -n "$VER_NUM" ]]; then
  WHL=$(ls "$HOME/whl_incoming/processed/"*"$VER_NUM"*.whl 2>/dev/null | head -1 || true)
  if [[ -z "$WHL" ]]; then
    echo "{\"error\":\"whl for $TAG (v$VER_NUM) not found in ~/whl_incoming/processed/ — promote aborted\"}"
    exit 0
  fi
  "$BASE_VENV/bin/pip" install --force-reinstall --no-deps "$WHL" >/dev/null 2>&1 \
    && ADOPTED="$VER_NUM" \
    || { echo "{\"error\":\"whl install failed for $TAG\"}"; exit 0; }
  # re-apply the VMI-namespace monkey-patch (the pip install replaced the bundled
  # ptodsl, which would otherwise lose pto.vmi.mask_and/constant_mask/repeat_stride).
  bash "$HOME/npu_skills/pto-as/ca-instruction-breakdown/scripts/install_pto_vmi_patch.sh" "$BASE_VENV" >/dev/null 2>&1 \
    || { echo "{\"error\":\"pto_vmi_patch install failed after whl install\"}"; exit 0; }
fi

# 3. rebuild data.js (footer ptoas probe uses the (possibly newly adopted) venv)
PTO_VMI_REPO="$REPO" PTOAS_BIN="$BASE_VENV/bin/ptoas" CANN_ROOT="$CANN_ROOT" \
  python3 scripts/build_data.py >/dev/null 2>&1 \
  || { echo '{"error":"build_data.py failed"}'; exit 0; }

# 4. set versions.json current
python3 - "$TAG" <<'PYEOF'
import json, sys
tag = sys.argv[1]
ip = "data/versions/versions.json"
idx = json.load(open(ip))
idx["current"] = tag
json.dump(idx, open(ip, "w"), indent=2)
PYEOF

# 5. commit + push (best-effort)
PUSHED=""
if git add data/ web/data.js 2>/dev/null && git commit -q -m "promote $TAG to current baseline" 2>/dev/null; then
  git push origin main >/dev/null 2>&1 && PUSHED="1"
fi

echo "{\"promoted\":true,\"tag\":\"$TAG\",\"adopted_whl\":\"$ADOPTED\",\"pushed\":\"$PUSHED\"}"