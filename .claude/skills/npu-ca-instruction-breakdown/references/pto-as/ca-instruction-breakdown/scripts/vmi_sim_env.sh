#!/usr/bin/env bash
# Environment setup to run VMI/DSL kernels on the CANN CA simulator.
# Sources CANN set_env + configures camodel sim runtime + ptodsl/ptoas toolchain.
#
# Defaults to CANN 9.1.0 + ptoas-vmi (cp312 venv) + system numpy.
# Override via env: CANN_ROOT, PTO_VENV, SIM_SOC.
#
# Usage: source scripts/vmi_sim_env.sh
set -eo pipefail

# --- CANN version (9.1.0 has the A5 simulator: Ascend950PR_9599) ---
CANN_ROOT="${CANN_ROOT:-/usr/local/CANN/cann-9.1.0}"
SIM_SOC="${SIM_SOC:-Ascend950PR_9599}"

# --- PTOAS venv (ptoas-vmi + ptodsl). Prefer the py3.12 venv on ecs; fall
#     back to ~/.venv-ptoas (py3.10, also ptoas-vmi) on hosts without it so the
#     same script works on ecs and local dev boxes. Override via $PTO_VENV.
PTO_VENV="${PTO_VENV:-$HOME/.venv-ptoas312}"
[ -d "$PTO_VENV" ] || PTO_VENV="$HOME/.venv-ptoas"

# --- Derived paths ---
SIM_DIR="${CANN_ROOT}/tools/simulator/${SIM_SOC}/lib"
CANN_LIB="${CANN_ROOT}/x86_64-linux/lib64"
BISHENG="${CANN_ROOT}/tools/bisheng_compiler/bin"

# CANN environment (sets ASCEND_OPP_PATH, PYTHONPATH, lib paths, etc.)
# CANN 9.1.0 uses set_env.sh (9.0.0-beta.1 used setenv.bash)
# shellcheck disable=SC1091
source "${CANN_ROOT}/set_env.sh" 2>/dev/null || true

export ASCEND_HOME_PATH="${CANN_ROOT}"
export PTOAS_BIN="${PTO_VENV}/bin/ptoas"
export PATH="${PTO_VENV}/bin:${BISHENG}:${PATH}"

# System numpy (pip install times out in yellow zone; system python3 has numpy 1.26.4)
# Also add venv site-packages for ptodsl/ptoas
export PYTHONPATH="/usr/lib/python3/dist-packages:${PTO_VENV}/lib/python3.12/site-packages:${PYTHONPATH:-}"

# Simulator libs first (so libruntime.so resolves to camodel variant),
# then CANN lib64 (libascendcl, libplatform, libc_sec, ...).
export LD_LIBRARY_PATH="${SIM_DIR}:${CANN_LIB}:${LD_LIBRARY_PATH:-}"

# Preload camodel runtime so ACL's aclrtSetDevice(0) runs on the stars simulator
# instead of looking for real NPU hardware.
export LD_PRELOAD="${SIM_DIR}/libruntime_camodel.so:${SIM_DIR}/libnpu_drv_camodel.so"

echo "[vmi_sim_env] CANN=${CANN_ROOT} (9.1.0)"
echo "[vmi_sim_env] SIM_SOC=${SIM_SOC} (A5)"
echo "[vmi_sim_env] ptoas=$(${PTO_VENV}/bin/ptoas --version 2>&1 | head -1)"
echo "[vmi_sim_env] python=$(python3 --version 2>&1)"
echo "[vmi_sim_env] LD_PRELOAD=camodel"
