#!/usr/bin/env bash
# run_cce_real.sh — run every CCE real-shape case (case_real_*) on the CA sim.
#
# Auto-discovers all TEST_F(<Suite>, case_real_*) macros in cce/*/main.cpp and
# runs each via the kernel's own run.sh into logs/run_cce_real_logs/<Kernel>.<case>/.
# Produces per-case: core0.veccore0.instr_log.dump, rvec.dump, vf_ticks.txt, status.
#
# Modeled on the former run_cce_extra.sh (removed; was a deprecated stub). The case_real_* TEST_F macros were registered by
# commit 62b5f30 ("add real use case shape for CCE and DSL kernels").
#
# Usage:
#   scripts/run_cce_real.sh                 # run all real-shape CCE cases
#   scripts/run_cce_real.sh -c BrcAddKernel # run one kernel (substring)
#   scripts/run_cce_real.sh --list          # list discovered cases and exit
#   SOC_VERSION=Ascend950PR_9599 scripts/run_cce_real.sh
set -uo pipefail

SOC_VERSION="${SOC_VERSION:-Ascend950PR_9599}"
RUN_MODE="${RUN_MODE:-sim}"
NPU_ID="${NPU_ID:-0}"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${PTO_VMI_REPO:-$HOME/pto-vmi}"
CCE_DIR="${REPO_ROOT}/cce"

if [[ -z "${ASCEND_HOME_PATH:-}" ]]; then
  for cann in /usr/local/CANN/cann-9.1.0 /usr/local/CANN/cann-9.1.0 /usr/local/CANN/cann \
              "${HOME}/Ascend/cann-9.1.0" "${HOME}/cann"; do
    [[ -d "${cann}" ]] && { export ASCEND_HOME_PATH="${cann}"; break; }
  done
fi
[[ -n "${ASCEND_HOME_PATH:-}" ]] || { echo "[run_cce_real] ERROR: ASCEND_HOME_PATH not set" >&2; exit 1; }
export ASCEND_HOME_PATH
export PATH="${ASCEND_HOME_PATH}/tools/bisheng_compiler/bin:${PATH}"
# Sim runtime libs (libascend_watchdog.so, libascendcl.so, ...) live in CANN lib64 +
# the simulator dir. run.sh only adds the simulator lib; add CANN lib64 too so the
# gtest binary loads cleanly when run standalone (run_ca.sh sets this in its preamble).
export LD_LIBRARY_PATH="${ASCEND_HOME_PATH}/x86_64-linux/lib64:${ASCEND_HOME_PATH}/tools/simulator/${SOC_VERSION}/lib:${LD_LIBRARY_PATH:-}"

LOG_ROOT="${LOG_ROOT:-${REPO_ROOT}/logs/run_cce_real_logs}"

PER_CASE_TIMEOUT="${PER_CASE_TIMEOUT:-1800}"  # seconds per CCE case. GatherKernel real ~18min (1080s);
  # 1800s (30min) permits known-slow outliers but catches true hangs (no self-recovery otherwise).
  # Override: PER_CASE_TIMEOUT=3600 bash run_cce_real.sh  for unlimited patience.

# --- arg parsing ---
KERNEL_FILTER=""
LIST_ONLY=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    -c|--case) KERNEL_FILTER="$2"; shift 2;;
    -l|--list) LIST_ONLY=1; shift;;
    -h|--help) echo "Usage: $0 [-c KERNEL] [--list]"; exit 0;;
    *) echo "error: unknown option: $1" >&2; exit 1;;
  esac
done

# --- auto-discover case_real_* or case0_*/case1_* from cce/*/main.cpp ---
# Old naming: TEST_F(<Suite>, case_real_<name>)
# New naming: TEST_F(<Suite>, case0_<name>), case1_<name>, etc.
declare -a CASES=()
while IFS= read -r f; do
  kdir="$(dirname "${f}")"
  while IFS= read -r m; do
    cn="$(printf '%s' "${m}" | grep -oE 'case_real_[A-Za-z0-9_]+|case[0-9]+_[A-Za-z0-9_]+')"
    [[ -n "${cn}" ]] && CASES+=("${kdir}|${cn}")
  done < <(grep -oE 'TEST_F\([A-Za-z0-9_]+, *(case_real_[A-Za-z0-9_]+|case[0-9]+_[A-Za-z0-9_]+)\)' "${f}" 2>/dev/null)
done < <(find "${CCE_DIR}" -maxdepth 2 -name main.cpp 2>/dev/null)

# dedup + sort
mapfile -t CASES < <(printf '%s\n' "${CASES[@]}" | sort -u)

if [[ ${LIST_ONLY} -eq 1 ]]; then
  echo "CCE real-shape cases (${#CASES[@]} total):"
  for entry in "${CASES[@]}"; do printf '  %s.%s\n' "$(basename "${entry%%|*}")" "${entry##*|}"; done
  exit 0
fi

mkdir -p "${LOG_ROOT}"
echo "[run_cce_real] ${#CASES[@]} cases  SOC=${SOC_VERSION}  LOG_ROOT=${LOG_ROOT}"

PASS=0; FAIL=0; TOTAL=0; FAILED_CASES=()
for entry in "${CASES[@]}"; do
  kernel="${entry%%|*}"; kernel_name="$(basename "${kernel}")"; case_name="${entry##*|}"
  case_id="${kernel_name}.${case_name}"
  if [[ -n "${KERNEL_FILTER}" && "${case_id}" != *"${KERNEL_FILTER}"* && "${kernel_name}" != *"${KERNEL_FILTER}"* ]]; then continue; fi
  TOTAL=$((TOTAL + 1))
  run_sh="${kernel}/run.sh"
  case_log_dir="${LOG_ROOT}/${case_id}"; mkdir -p "${case_log_dir}"; case_log="${case_log_dir}/run.log"
  echo ""; echo "========================================================"
  echo "[run_cce_real] (${TOTAL}/${#CASES[@]}) CCE: ${case_id}"
  echo "========================================================"
  rc=0
  if [[ ! -f "${run_sh}" ]]; then
    echo "SKIP (no run.sh)" > "${case_log_dir}/status"; FAIL=$((FAIL+1)); FAILED_CASES+=("${case_id} (no run.sh)"); continue
  fi
  (cd "${kernel}" && timeout "${PER_CASE_TIMEOUT}" bash "${run_sh}" -r "${RUN_MODE}" -v "${SOC_VERSION}" -n "${NPU_ID}" -c "${case_name}") \
      2>&1 | tee "${case_log}" || rc=${PIPESTATUS[0]}
  build_dir="${kernel}/build"
  shopt -s nullglob
  if [[ -d "${build_dir}" ]]; then
    for d in "${build_dir}/core0.veccore0.instr_log.dump" "${build_dir}/core0.veccore0.instr_popped_log.dump" "${build_dir}/core0.veccore0.rvec.dump" "${build_dir}/instr.bin"; do
      [[ -f "${d}" ]] && cp -f "${d}" "${case_log_dir}/" 2>/dev/null || true
    done
  fi
  shopt -u nullglob
  instr_dump="${case_log_dir}/core0.veccore0.instr_log.dump"
  if [[ -f "${instr_dump}" ]]; then
    vf_sum=$(grep -oE "vf_real_execute_time: [0-9]+" "${instr_dump}" | awk '{sum += $2} END {print sum+0}')
    echo "${vf_sum}" > "${case_log_dir}/vf_ticks.txt"
  else
    echo "0" > "${case_log_dir}/vf_ticks.txt"
  fi
  if [[ ${rc} -eq 0 ]]; then echo "PASS" > "${case_log_dir}/status"; PASS=$((PASS+1))
  else echo "FAIL (exit=${rc})" > "${case_log_dir}/status"; FAIL=$((FAIL+1)); FAILED_CASES+=("${case_id}"); fi
  rm -rf "${kernel}/build"
done

echo ""; echo "========================================================"
echo "[run_cce_real] SUMMARY  total=${TOTAL} passed=${PASS} failed=${FAIL}"
[[ ${#FAILED_CASES[@]} -gt 0 ]] && { echo "Failed:"; for fc in "${FAILED_CASES[@]}"; do echo "  - ${fc}"; done; }
echo "========================================================"
[[ ${FAIL} -eq 0 ]]
