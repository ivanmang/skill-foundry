#!/usr/bin/env bash
# run_explorer_build.sh — build CCE-VMI Explorer bundles for all matched pairs.
#
# Reads matched pairs from cce_vmi_ca_report_real.json (rows where vmi.ex != null
# && !excluded), loops build_bundle.py for each. Produces bundles/*.json + manifest.json.
#
# Run detached on 144 via setsid. Touches explorer_build.DONE on completion.
set -uo pipefail
REPO="${PTO_VMI_REPO:-$HOME/pto-vmi}"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
EXPLORER_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"
BUNDLES_DIR="${EXPLORER_DIR}/bundles"
PTO_VENV="${PTO_VENV:-$HOME/.venv-ptoas312}"
PTO_PY="${PTO_VENV}/bin/python3"
REPORT_JSON="${REPO}/docs/cce_vmi_ca_report_real.json"
DONE_MARKER="${EXPLORER_DIR}/explorer_build.DONE"
LOG="${EXPLORER_DIR}/explorer_build.log"
SKIPS="${EXPLORER_DIR}/skips.log"

mkdir -p "${BUNDLES_DIR}"
rm -f "${DONE_MARKER}"

log(){ echo "[$(date '+%F %T')] $*" | tee -a "${LOG}"; }
log "=== explorer build START ==="
log "repo=${REPO}  bundles=${BUNDLES_DIR}  pairs from ${REPORT_JSON}"

if [[ ! -f "${REPORT_JSON}" ]]; then
  log "ERROR: report JSON not found: ${REPORT_JSON}"
  exit 1
fi

# extract matched pairs (kernel, case_id) — skip excluded
mapfile -t PAIRS < <("${PTO_PY}" -c "
import json, sys
d=json.load(open('${REPORT_JSON}'))
for r in d['rows']:
    if r.get('vmi') and r['vmi'].get('ex') is not None and not r.get('excluded'):
        print(r['kernel']+'|'+r['case_id'])
" 2>>"${LOG}")

n=${#PAIRS[@]}
log "matched pairs to build: ${n}"
pass=0; fail=0; skip=0
> "${SKIPS}"

for entry in "${PAIRS[@]}"; do
  kernel="${entry%%|*}"
  case_id="${entry##*|}"
  # check dumps exist
  vmi_dump="${REPO}/logs/run_vmi_30k/${kernel}/core0.veccore0.instr_log.dump"
  cce_dump="${REPO}/logs/run_cce_30k/${case_id}/core0.veccore0.instr_log.dump"
  if [[ ! -f "${vmi_dump}" && ! -f "${cce_dump}" ]]; then
    log "SKIP ${kernel}: no dump (vmi=${vmi_dump##*/logs/} cce=${cce_dump##*/logs/})"
    echo "${kernel}|${case_id}|no dump" >> "${SKIPS}"
    skip=$((skip+1)); continue
  fi
  log "(${pass}/${n}) building ${kernel}..."
  if "${PTO_PY}" "${SCRIPT_DIR}/build_bundle.py" \
       --kernel "${kernel}" --case "${case_id}" --side both \
       --repo "${REPO}" --pto-venv "${PTO_VENV}" --out "${BUNDLES_DIR}" >> "${LOG}" 2>&1; then
    pass=$((pass+1))
  else
    log "FAIL ${kernel} (build_bundle.py exit=$?)"
    echo "${kernel}|${case_id}|build failed" >> "${SKIPS}"
    fail=$((fail+1))
  fi
done

# build coverage_taxonomy.json (single source of truth for the Feature Coverage
# tab) + retag every bundle from docs/pto_vmi_features.md + rebuild manifest.json
"${PTO_PY}" "${SCRIPT_DIR}/parse_features.py" \
  --md "${REPO}/docs/pto_vmi_features.md" \
  --out-taxonomy "${BUNDLES_DIR}/coverage_taxonomy.json" >>"${LOG}" 2>&1
"${PTO_PY}" "${SCRIPT_DIR}/parse_features.py" \
  --md "${REPO}/docs/pto_vmi_features.md" \
  --retag "${BUNDLES_DIR}" >>"${LOG}" 2>&1

log "=== explorer build DONE ===  pass=${pass} fail=${fail} skip=${skip} / ${n}"
touch "${DONE_MARKER}"; echo "DONE" > "${DONE_MARKER}"
