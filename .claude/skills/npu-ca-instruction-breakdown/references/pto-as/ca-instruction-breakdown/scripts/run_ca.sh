#!/usr/bin/env bash
# =============================================================================
# run_ca.sh — the single CA-model orchestrator (merged from run_all_ca.sh +
# rerun_fails.sh + run_part3_report.sh).
#
# Modes:
#   full   — small-shape: VMI (dsl/*_case*.py) + CCE (TEST_F case1_*/case2_*) + extract + report
#   real   — REAL production shapes (Rows=128): CCE case_real_* + VMI dsl/*_real_*.py
#            into logs/run_cce_real_logs + logs/run_vmi_real_logs, then extract + report to
#            docs/cce_vmi_ca_report_real.{md,json} (small-shape report preserved).
#   fails  — re-run every case whose status=FAIL in logs/run_vmi_logs + logs/run_cce_part1_logs,
#            then extract + report. Generic retry (replaces the old hardcoded fail list).
#
# Obsolete: `part3` (the part1/part2/part3 CCE split no longer exists after
# pto-vmi commit 69be765 + run_cce_part1.sh auto-discovery; run_cce_extra.sh (removed) was
# a deprecated stub).
#
# Runs DETACHED on 144 (x86_64 sim host, reached via direct `ssh ecs`).
# Touches logs/run_ca.DONE on completion.
#
# Usage (detached):
#   ssh ecs "PTO_VMI_REPO=~/pto-vmi cd ~/npu_skills/pto-as/ca-instruction-breakdown/scripts \
#     && nohup bash run_ca.sh full > ~/pto-vmi/logs/run_ca.log 2>&1 &"
# =============================================================================
set -uo pipefail
MODE="${1:-full}"
REPO_ROOT="${PTO_VMI_REPO:-$HOME/pto-vmi}"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "${REPO_ROOT}"

CANN="${ASCEND_HOME_PATH:-/usr/local/CANN/cann-9.1.0}"
PTO_VENV="${PTO_VENV:-$HOME/.venv-ptoas312}"
SOC="${SOC_VERSION:-Ascend950PR_9599}"
DONE_MARKER="${REPO_ROOT}/logs/run_ca.DONE"
RUN_LOG="${REPO_ROOT}/logs/run_ca.log"

mkdir -p logs docs
log(){ echo "[$(date '+%F %T')] $*" | tee -a "${RUN_LOG}"; }
log "=== run_ca.sh START (mode=${MODE}) ==="
log "repo=${REPO_ROOT}  cann=${CANN}  pto_venv=${PTO_VENV}  soc=${SOC}"

# --- shared env setup (idempotent): paths + sim camodel preload ---
# CANN 9.1.0: source set_env.sh (9.0.0-beta.1 used setenv.bash)
source "${CANN}/set_env.sh" 2>/dev/null || true
export ASCEND_HOME_PATH="${CANN}"
export PATH="${CANN}/tools/bisheng_compiler/bin:${PTO_VENV}/bin:${PATH}"
# 9.1.0 simulator: Ascend950PR_9599 at tools/simulator/
SIMDIR="${CANN}/tools/simulator"
export LD_LIBRARY_PATH="${SIMDIR}/${SOC}/lib:${CANN}/x86_64-linux/lib64:${LD_LIBRARY_PATH:-}"
# System numpy + venv site-packages for ptodsl/ptoas (Python 3.12)
export PYTHONPATH="/usr/lib/python3/dist-packages:${PTO_VENV}/lib/python3.12/site-packages:${PYTHONPATH:-}"
# Preload camodel runtime so ACL runs on the simulator instead of real hardware
export LD_PRELOAD="${SIMDIR}/${SOC}/lib/libruntime_camodel.so:${SIMDIR}/${SOC}/lib/libnpu_drv_camodel.so"
rm -f "${DONE_MARKER}"

# --- shared: extract analysis + build merged report ---
extract_and_report() {
  log "--- extract CA instruction analysis ---"
  "${PTO_VENV}/bin/python3" "${SCRIPT_DIR}/ca_instr_analysis.py" \
    --log-root logs/run_cce_part1_logs \
    --json docs/cce_ca_instr_analysis.json --markdown docs/cce_ca_instr_analysis.md >> "${RUN_LOG}" 2>&1
  "${PTO_VENV}/bin/python3" "${SCRIPT_DIR}/ca_instr_analysis.py" \
    --log-root logs/run_vmi_logs \
    --json docs/vmi_ca_instr_analysis.json --markdown docs/vmi_ca_instr_analysis.md >> "${RUN_LOG}" 2>&1
  log "cce cases: $(python3 -c 'import json;print(len(json.load(open("docs/cce_ca_instr_analysis.json"))))' 2>/dev/null)"
  log "--- build merged report ---"
  "${PTO_VENV}/bin/python3" "${SCRIPT_DIR}/cce_vmi_ca_report.py" >> "${RUN_LOG}" 2>&1
}

# --- shared: extract + report for REAL-SHAPE runs (logs/run_cce_real_logs, run_vmi_real_logs) ---
# Writes separate *_real.{json,md} outputs so the small-shape report is preserved.
extract_and_report_real() {
  log "--- extract CA instruction analysis (REAL shape) ---"
  "${PTO_VENV}/bin/python3" "${SCRIPT_DIR}/ca_instr_analysis.py" \
    --log-root logs/run_cce_real_logs \
    --json docs/cce_ca_instr_analysis_real.json --markdown docs/cce_ca_instr_analysis_real.md >> "${RUN_LOG}" 2>&1
  "${PTO_VENV}/bin/python3" "${SCRIPT_DIR}/ca_instr_analysis.py" \
    --log-root logs/run_vmi_real_logs \
    --json docs/vmi_ca_instr_analysis_real.json --markdown docs/vmi_ca_instr_analysis_real.md >> "${RUN_LOG}" 2>&1
  log "cce real cases: $(python3 -c 'import json;print(len(json.load(open("docs/cce_ca_instr_analysis_real.json"))))' 2>/dev/null)"
  log "--- build merged report (REAL shape) ---"
  CCE_CA_JSON=docs/cce_ca_instr_analysis_real.json \
  VMI_CA_JSON=docs/vmi_ca_instr_analysis_real.json \
  CCE_VMI_MATCH_JSON=docs/cce_vmi_instruction_breakdown.json \
  CCE_VMI_REPORT_MD=docs/cce_vmi_ca_report_real.md \
  CCE_VMI_REPORT_JSON=docs/cce_vmi_ca_report_real.json \
  CCE_LOG_LABEL="logs/run_cce_real_logs/" VMI_LOG_LABEL="logs/run_vmi_real_logs/" \
    "${PTO_VENV}/bin/python3" "${SCRIPT_DIR}/cce_vmi_ca_report.py" >> "${RUN_LOG}" 2>&1
}

case "${MODE}" in
  full)
    # 1. VMI small-shape (dsl/*_case*.py; run_vmi_sim.sh auto-generates /tmp/vmi_cases.txt)
    log "--- STEP 1: VMI small-shape sims (logs/run_vmi_logs) ---"
    CASES_FILE="${CASES_FILE:-/tmp/vmi_cases.txt}" LOG_ROOT="${REPO_ROOT}/logs/run_vmi_logs" \
    PER_CASE_TIMEOUT="${PER_CASE_TIMEOUT:-240}" \
      bash "${SCRIPT_DIR}/run_vmi_sim.sh" >> "${RUN_LOG}" 2>&1 || true
    vmi_pass=$(find logs/run_vmi_logs -name status -exec grep -l '^PASS' {} \; 2>/dev/null | wc -l)
    log "VMI done: ${vmi_pass} PASS"
    # 2. CCE small-shape (auto-discovered TEST_F case1_*/case2_*; former part2/part3
    #    split is obsolete — run_cce_extra.sh was removed as deprecated)
    log "--- STEP 2: CCE small-shape sims (logs/run_cce_part1_logs) ---"
    LOG_ROOT="${REPO_ROOT}/logs/run_cce_part1_logs" bash "${SCRIPT_DIR}/run_cce_part1.sh" >> "${RUN_LOG}" 2>&1 || true
    p1_pass=$(find logs/run_cce_part1_logs -name status -exec grep -l '^PASS' {} \; 2>/dev/null | wc -l)
    log "CCE done: ${p1_pass} PASS"
    extract_and_report
    log "=== run_ca.sh DONE (full) ===  VMI=${vmi_pass}  CCE=${p1_pass}"
    ;;

  part3)
    echo "error: 'part3' mode is obsolete (the part1/part2/part3 CCE split no longer" >&2
    echo "       exists after pto-vmi commit 69be765 + run_cce_part1.sh auto-discovery)." >&2
    echo "       Use: bash run_ca.sh full   (small-shape)  or  bash run_ca.sh real" >&2
    exit 1
    ;;

  fails)
    # Generic retry: re-run every case whose status file says FAIL in the
    # existing small-shape log dirs. Robust to renames (replaces the old
    # hardcoded 15-kebab-VMI + 2-CCE list, which rotted after 0125c26/69be765).
    log "--- re-run VMI fails (status=FAIL in logs/run_vmi_logs) ---"
    python3 "${SCRIPT_DIR}/gen_vmi_cases.py" --out /tmp/vmi_cases.txt >> "${RUN_LOG}" 2>&1 || true
    mapfile -t VMI_FAILS < <(find logs/run_vmi_logs -maxdepth 2 -name status -exec grep -l '^FAIL' {} \; 2>/dev/null \
        | xargs -n1 dirname 2>/dev/null | xargs -n1 basename 2>/dev/null | sort -u)
    vmi_pass=0
    if [[ ${#VMI_FAILS[@]} -gt 0 ]]; then
      CASES_FILE=/tmp/vmi_cases.txt LOG_ROOT="${REPO_ROOT}/logs/run_vmi_logs" PER_CASE_TIMEOUT=240 \
        bash "${SCRIPT_DIR}/run_vmi_sim.sh" "${VMI_FAILS[@]}" >> "${RUN_LOG}" 2>&1 || true
      vmi_pass=$(for k in "${VMI_FAILS[@]}"; do grep -q '^PASS' "logs/run_vmi_logs/$k/status" 2>/dev/null && echo 1; done | wc -l)
      log "VMI re-run: ${vmi_pass}/${#VMI_FAILS[@]} PASS"
    else
      log "VMI: no FAILed cases to re-run"
    fi
    log "--- re-run CCE fails (status=FAIL in logs/run_cce_part1_logs) ---"
    mapfile -t CCE_FAILS < <(find logs/run_cce_part1_logs -maxdepth 2 -name status -exec grep -l '^FAIL' {} \; 2>/dev/null \
        | xargs -n1 dirname 2>/dev/null | xargs -n1 basename 2>/dev/null | sort -u)
    cce_pass=0
    if [[ ${#CCE_FAILS[@]} -gt 0 ]]; then
      for cf in "${CCE_FAILS[@]}"; do
        # cf is "<Kernel>.<case_name>"; run_cce_part1.sh -c does substring match.
        LOG_ROOT="${REPO_ROOT}/logs/run_cce_part1_logs" bash "${SCRIPT_DIR}/run_cce_part1.sh" -c "${cf}" >> "${RUN_LOG}" 2>&1 || true
      done
      cce_pass=$(for k in "${CCE_FAILS[@]}"; do grep -q '^PASS' "logs/run_cce_part1_logs/$k/status" 2>/dev/null && echo 1; done | wc -l)
      log "CCE re-run: ${cce_pass}/${#CCE_FAILS[@]} PASS"
    else
      log "CCE: no FAILed cases to re-run"
    fi
    extract_and_report
    log "=== run_ca.sh DONE (fails) ===  VMI=${vmi_pass}  CCE=${cce_pass}"
    ;;

  real)
    # Real production shapes (Rows=128). CCE case_real_* (135) + VMI dsl/*_real_*.py (68).
    # Produces docs/cce_vmi_ca_report_real.{md,json} + per-side *_real.{md,json}.
    # VMI uses vmi_sim_env.sh (defaults to CANN 9.1.0 + ptoas-vmi 0.1.6 + 9599 camodel).
    log "--- STEP 1: VMI real-shape sims (logs/run_vmi_real_logs) ---"
    CASES_FILE=/tmp/vmi_real_cases.txt LOG_ROOT="${REPO_ROOT}/logs/run_vmi_real_logs" \
    PER_CASE_TIMEOUT="${PER_CASE_TIMEOUT:-600}" \
      bash "${SCRIPT_DIR}/run_vmi_real.sh" >> "${RUN_LOG}" 2>&1 || true
    vmi_real_pass=$(find logs/run_vmi_real_logs -name status -exec grep -l '^PASS' {} \; 2>/dev/null | wc -l)
    log "VMI real done: ${vmi_real_pass} PASS"
    log "--- STEP 2: CCE real-shape sims (logs/run_cce_real_logs) ---"
    LOG_ROOT="${REPO_ROOT}/logs/run_cce_real_logs" \
      bash "${SCRIPT_DIR}/run_cce_real.sh" >> "${RUN_LOG}" 2>&1 || true
    cce_real_pass=$(find logs/run_cce_real_logs -name status -exec grep -l '^PASS' {} \; 2>/dev/null | wc -l)
    log "CCE real done: ${cce_real_pass} PASS (of 135)"
    extract_and_report_real
    log "=== run_ca.sh DONE (real) ===  VMI_real=${vmi_real_pass}  CCE_real=${cce_real_pass}/135"
    ;;

  *) echo "error: unknown mode '${MODE}' (use: full | fails | real)" >&2; exit 1;;
esac

log "report: docs/cce_vmi_ca_report$([[ "${MODE}" == "real" ]] && echo _real).md"
touch "${DONE_MARKER}"; echo "DONE" > "${DONE_MARKER}"
