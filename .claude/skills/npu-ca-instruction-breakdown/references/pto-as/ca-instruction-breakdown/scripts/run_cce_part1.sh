#!/usr/bin/env bash
# Copyright (c) 2026 Huawei Technologies Co., Ltd.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.

# Run every small-shape raw-CCE case on the CA simulator.
#
# Auto-discovers all TEST_F(<Suite>, case1_*/case2_*) macros in cce/*/main.cpp
# and runs each via the kernel's own run.sh:
#   bash <KernelDir>/run.sh -r sim -v <soc> -c <case_name>
# into logs/run_cce_part1_logs/<Kernel>.<case>/.
#
# Each case's full stdout/stderr dump is saved under:
#   <LOG_ROOT>/<Kernel>.<case_name>/run.log
# together with a `status` file (PASS/FAIL) and core0.veccore0.instr_log.dump.
#
# NOTE: this runner previously held a hardcoded "workaround testcase list"
# sourced from docs/pto_dsl_coverage.md. pto-vmi commit 69be765 removed most
# small-shape `case1_*`/`case2_*` tests, rotting 94/103 of those entries.
# Auto-discovery is robust to future renames/additions/removals. The historical
# workaround commentary is preserved in docs/pto_dsl_coverage.md.
#
# Usage:
#   ./run_cce_part1.sh                       # run all small-shape CCE cases
#   ./run_cce_part1.sh -c B2ToB1CastKernel   # run only cases of one kernel
#   ./run_cce_part1.sh --list                # list cases and exit
#   ./run_cce_part1.sh --keep-build          # keep per-case build/ dirs
#   SOC_VERSION=Ascend950PR_9599 ./run_cce_part1.sh

set -uo pipefail

SOC_VERSION="${SOC_VERSION:-Ascend950PR_9599}"
RUN_MODE="${RUN_MODE:-sim}"
NPU_ID="${NPU_ID:-0}"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${PTO_VMI_REPO:-$HOME/pto-vmi}"
CCE_DIR="${REPO_ROOT}/cce"
LOG_ROOT="${LOG_ROOT:-${REPO_ROOT}/logs/run_cce_part1_logs}"
KEEP_BUILD=0

# ---------------------------------------------------------------------------
# ASCEND_HOME_PATH discovery (same fallbacks as dsl/run_st.sh).
# run.sh / CMakeLists.txt require this to be set.
# ---------------------------------------------------------------------------
if [[ -z "${ASCEND_HOME_PATH:-}" ]]; then
  for cann in \
      /usr/local/CANN/cann-9.1.0 \
      /usr/local/CANN/cann-9.1.0 \
      /usr/local/CANN/cann \
      "${HOME}/cann"
  do
    if [[ -d "${cann}" ]]; then
      export ASCEND_HOME_PATH="${cann}"
      break
    fi
  done
fi

if [[ -z "${ASCEND_HOME_PATH:-}" ]]; then
  echo "[run_part1] ERROR: ASCEND_HOME_PATH is not set and no CANN install was found." >&2
  exit 1
fi
export ASCEND_HOME_PATH
export PATH="${ASCEND_HOME_PATH}/tools/bisheng_compiler/bin:${PATH}"
# Sim runtime libs (libascend_watchdog.so, libascendcl.so, ...) live in CANN lib64 +
# the simulator dir. run.sh only adds the simulator lib; add CANN lib64 too so the
# gtest binary loads cleanly when run standalone.
SIMDIR="${ASCEND_HOME_PATH}/x86_64-linux/simulator"
export LD_LIBRARY_PATH="${SIMDIR}/${SOC_VERSION}/lib:${ASCEND_HOME_PATH}/x86_64-linux/lib64:${LD_LIBRARY_PATH:-}"

# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------
KERNEL_FILTER=""
LIST_ONLY=0

usage() {
  cat <<EOF
Usage: $(basename "$0") [options]

Run every small-shape raw-CCE case (TEST_F case1_*/case2_*) via each kernel's
run.sh. Cases are auto-discovered from cce/*/main.cpp.

Options:
  -c, --case <kernel>   Only run cases whose KernelDir/case matches <kernel>
                        (e.g. -c B2ToB1CastKernel). Accepts substring match.
  -l, --list            List the discovered cases and exit
  --keep-build          Keep per-case build/ dirs (default: cleaned)
  -h, --help            Show this help

Environment:
  SOC_VERSION           Simulator SoC version (default: Ascend950PR_9599)
  RUN_MODE              run.sh run-mode: sim | npu (default: sim)
  NPU_ID                NPU device id for sim mode (default: 0)
  ASCEND_HOME_PATH      CANN install root (auto-detected if unset)
  LOG_ROOT              Where to save per-case dump logs
                        (default: <repo>/logs/run_cce_part1_logs)
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -c|--case)
      [[ $# -ge 2 ]] || { echo "error: $1 requires a value" >&2; exit 1; }
      KERNEL_FILTER="$2"
      shift 2
      ;;
    -l|--list)
      LIST_ONLY=1
      shift
      ;;
    --keep-build)
      KEEP_BUILD=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "error: unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

# ---------------------------------------------------------------------------
# Auto-discover all small-shape CCE cases: TEST_F(<Suite>, case[12]_<name>)
# in cce/*/main.cpp. Each entry: <KernelDir>|<gtest_case_name>.
# ---------------------------------------------------------------------------
declare -a CASES=()
while IFS= read -r f; do
  kdir="$(dirname "${f}")"
  while IFS= read -r m; do
    cn="$(printf '%s' "${m}" | grep -oE 'case[12]_[A-Za-z0-9_]+')"
    [[ -n "${cn}" ]] && CASES+=("$(basename "${kdir}")|${cn}")
  done < <(grep -oE 'TEST_F\([A-Za-z0-9_]+, *case[12]_[A-Za-z0-9_]+\)' "${f}" 2>/dev/null)
done < <(find "${CCE_DIR}" -maxdepth 2 -name main.cpp 2>/dev/null)
# dedup + sort
if [[ ${#CASES[@]} -gt 0 ]]; then
  mapfile -t CASES < <(printf '%s\n' "${CASES[@]}" | sort -u)
fi

if [[ ${LIST_ONLY} -eq 1 ]]; then
  echo "Small-shape CCE cases (${#CASES[@]} total):"
  for entry in "${CASES[@]}"; do
    kernel="${entry%%|*}"
    case_name="${entry##*|}"
    printf '  %s.%s\n' "${kernel}" "${case_name}"
  done
  exit 0
fi

mkdir -p "${LOG_ROOT}"

echo "[run_part1] ASCEND_HOME_PATH=${ASCEND_HOME_PATH}"
echo "[run_part1] SOC_VERSION=${SOC_VERSION}"
echo "[run_part1] RUN_MODE=${RUN_MODE}"
echo "[run_part1] NPU_ID=${NPU_ID}"
echo "[run_part1] CCE_DIR=${CCE_DIR}"
echo "[run_part1] LOG_ROOT=${LOG_ROOT}"
echo "[run_part1] discovered ${#CASES[@]} small-shape cases"

# ---------------------------------------------------------------------------
# Run loop
# ---------------------------------------------------------------------------
PASS=0
FAIL=0
FAILED_CASES=()
TOTAL=0

for entry in "${CASES[@]}"; do
  kernel="${entry%%|*}"
  case_name="${entry##*|}"
  case_id="${kernel}.${case_name}"

  # Optional filter (substring match on case id, kernel, or case name).
  # Supports: -c B2ToB1CastKernel
  #           -c B2ToB1CastKernel.case1_half_Rows_1_Cols_64_int8
  #           -c case1_half_Rows_1_Cols_64_int8
  if [[ -n "${KERNEL_FILTER}" ]]; then
    if [[ "${case_id}" != *"${KERNEL_FILTER}"* \
       && "${kernel}" != *"${KERNEL_FILTER}"* \
       && "${case_name}" != *"${KERNEL_FILTER}"* ]]; then
      continue
    fi
  fi

  TOTAL=$((TOTAL + 1))
  kernel_dir="${CCE_DIR}/${kernel}"
  run_sh="${kernel_dir}/run.sh"
  case_log_dir="${LOG_ROOT}/${case_id}"
  mkdir -p "${case_log_dir}"
  case_log="${case_log_dir}/run.log"

  if [[ ! -f "${run_sh}" ]]; then
    echo "[run_part1] SKIP (no run.sh): ${case_id} -> ${run_sh}" >&2
    echo "SKIP (no run.sh at ${run_sh})" > "${case_log_dir}/status"
    FAIL=$((FAIL + 1))
    FAILED_CASES+=("${case_id} (no run.sh)")
    continue
  fi

  echo ""
  echo "========================================================"
  echo "[run_part1] (${TOTAL}) CCE case: ${case_id}"
  echo "[run_part1] log: ${case_log}"
  echo "========================================================"

  # run.sh creates `build/` in its CWD and runs `cmake ..`, so it must be
  # launched from inside the kernel directory. Tee full output to per-case log.
  rc=0
  (cd "${kernel_dir}" && bash "${run_sh}" -r "${RUN_MODE}" -v "${SOC_VERSION}" -n "${NPU_ID}" -c "${case_name}") \
      2>&1 | tee "${case_log}" || rc=${PIPESTATUS[0]}

  # Copy simulator dump logs from build/ into the per-case folder.
  # core0.veccore0.instr_log.dump contains the VF Ticks (vf_real_execute_time).
  build_dir="${kernel_dir}/build"
  shopt -s nullglob
  if [[ -d "${build_dir}" ]]; then
    # Only these three dump files are saved per case:
    #   - instr_log.dump     : VF Ticks (vf_real_execute_time)
    #   - instr_popped_log   : popped instruction trace
    #   - rvec.dump          : rvec register dump
    #   - instr.bin          : binary trace (npusim/camodel record; IPC timeline source)
    for d in \
        "${build_dir}/core0.veccore0.instr_log.dump" \
        "${build_dir}/core0.veccore0.instr_popped_log.dump" \
        "${build_dir}/core0.veccore0.rvec.dump" \
        "${build_dir}/instr.bin"
    do
      [[ -f "${d}" ]] && cp -f "${d}" "${case_log_dir}/" 2>/dev/null || true
    done
    # gen_data.py output bins (golden.bin / input.bin / output.bin).
    for bin in "${kernel_dir}"/*.bin "${build_dir}"/*.bin; do
      cp -f "${bin}" "${case_log_dir}/" 2>/dev/null || true
    done
  fi
  shopt -u nullglob

  # Extract VF Ticks (vf_real_execute_time) from the saved instr_log.dump.
  instr_dump="${case_log_dir}/core0.veccore0.instr_log.dump"
  vf_ticks_file="${case_log_dir}/vf_ticks.txt"
  if [[ -f "${instr_dump}" ]]; then
    # Each PUSHQ line has "vf_real_execute_time: <N>". Sum across all matches
    # (single-block kernels have exactly one VF push, multi-block may have more).
    vf_sum=$(grep -oE "vf_real_execute_time: [0-9]+" "${instr_dump}" \
             | awk '{sum += $2} END {print sum+0}')
    echo "${vf_sum}" > "${vf_ticks_file}"
    echo "[run_part1] VF Ticks: ${vf_sum}  ->  ${vf_ticks_file}"
  else
    echo "0" > "${vf_ticks_file}"
    echo "[run_part1] WARNING: no core0.veccore0.instr_log.dump found for ${case_id}"
  fi

  if [[ ${rc} -eq 0 ]]; then
    echo "PASS" > "${case_log_dir}/status"
    echo "[run_part1] PASS: ${case_id}"
    PASS=$((PASS + 1))
  else
    echo "FAIL (exit=${rc})" > "${case_log_dir}/status"
    echo "[run_part1] FAIL (exit=${rc}): ${case_id}"
    FAIL=$((FAIL + 1))
    FAILED_CASES+=("${case_id}")
  fi

  # Clean up the kernel's build/ dir to save disk unless --keep-build.
  if [[ ${KEEP_BUILD} -eq 0 ]]; then
    rm -rf "${kernel_dir}/build"
  fi
done

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
echo ""
echo "========================================================"
echo "[run_part1] SUMMARY"
echo "  total:   ${TOTAL}"
echo "  passed:  ${PASS}"
echo "  failed:  ${FAIL}"
if [[ ${#FAILED_CASES[@]} -gt 0 ]]; then
  echo "  failed cases:"
  for fc in "${FAILED_CASES[@]}"; do
    echo "    - ${fc}"
  done
fi
echo ""
echo "  VF Ticks per case (from core0.veccore0.instr_log.dump):"
printf '    %-60s %s\n' "CASE" "VF_TICKS"
for entry in "${CASES[@]}"; do
  kernel="${entry%%|*}"
  case_name="${entry##*|}"
  case_id="${kernel}.${case_name}"
  if [[ -n "${KERNEL_FILTER}" && "${kernel}" != *"${KERNEL_FILTER}"* ]]; then
    continue
  fi
  vf=""
  if [[ -f "${LOG_ROOT}/${case_id}/vf_ticks.txt" ]]; then
    vf=$(cat "${LOG_ROOT}/${case_id}/vf_ticks.txt")
  fi
  status=""
  if [[ -f "${LOG_ROOT}/${case_id}/status" ]]; then
    status=$(cat "${LOG_ROOT}/${case_id}/status")
  fi
  printf '    %-60s %s  %s\n' "${case_id}" "${vf:-N/A}" "${status}"
done
echo "========================================================"
echo "[run_part1] Per-case dump logs saved under: ${LOG_ROOT}/<Kernel>.<case>/"

[[ ${FAIL} -eq 0 ]]
