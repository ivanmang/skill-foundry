# How to Run the 30-Kernel CA Instruction Report

## Prerequisites

On ecs (115.175.35.144, reached via `ssh ecs`):

| Component | Version | Path |
|---|---|---|
| CANN | 9.1.0 | `/usr/local/CANN/cann-9.1.0` |
| A5 simulator | Ascend950PR_9599 | `…/tools/simulator/Ascend950PR_9599/` |
| ptoas-vmi | 0.1.6 (cp312) | `~/.venv-ptoas312/bin/ptoas` |
| ptodsl | 0.1.0 | (in the ptoas venv) |
| Python | 3.12 | `/usr/bin/python3.12` |
| numpy | 1.26.4 | `/usr/lib/python3/dist-packages` (system) |
| ml_dtypes | 0.6.0 | `~/.venv-ptoas312` + `~/.local` |
| bisheng (CCE compiler) | (in CANN) | `CANN/tools/bisheng_compiler/` |
| pto-vmi repo | latest | `~/pto-vmi` |
| npu_skills repo | — | `~/npu_skills/pto-as/ca-instruction-breakdown` |

## One-Command Full Run (30 kernels, ~15 min CCE + ~40 min VMI)

```bash
ssh ecs "nohup bash ~/run_30k_cce.sh > /tmp/run_30k_cce.log 2>&1 &"
ssh ecs "nohup bash ~/run_30k_vmi.sh > /tmp/run_30k_vmi.log 2>&1 &"
```

These scripts (`run_30k_cce.sh`, `run_30k_vmi.sh`) are in `~/` on 144 and:
- Source `/usr/local/CANN/cann-9.1.0/set_env.sh`
- Activate `~/.venv-ptoas312` (ptoas-vmi 0.1.6, Python 3.12)
- Set `LD_PRELOAD` with camodel libs (libruntime_camodel.so + libnpu_drv_camodel.so)
- Set `PYTHONPATH` with system numpy + venv site-packages
- Run 31 selected kernels (case0 only) → `logs/run_cce_30k/` and `logs/run_vmi_30k/`

### Monitor progress

```bash
ssh ecs "grep -E '^\[run_30k_cce\]|SUMMARY' /tmp/run_30k_cce.log | tail -5"
ssh ecs "grep -E '^\[run_30k_vmi\]|SUMMARY' /tmp/run_30k_vmi.log | tail -5"
```

## Extract + Report + Dashboard (after sims complete, ~2 min)

```bash
ssh ecs "cd ~/pto-vmi && \
  export ASCEND_HOME_PATH=/usr/local/CANN/cann-9.1.0 && \
  rm -rf ~/npu_skills/pto-as/ca-instruction-breakdown/scripts/__pycache__/ && \
  python3 ~/npu_skills/pto-as/ca-instruction-breakdown/scripts/ca_instr_analysis.py \
    --log-root logs/run_cce_30k --json docs/cce_ca_instr_analysis_30k.json && \
  python3 ~/npu_skills/pto-as/ca-instruction-breakdown/scripts/ca_instr_analysis.py \
    --log-root logs/run_vmi_30k --json docs/vmi_ca_instr_analysis_30k.json && \
  CCE_CA_JSON=docs/cce_ca_instr_analysis_30k.json \
  VMI_CA_JSON=docs/vmi_ca_instr_analysis_30k.json \
  CCE_VMI_REPORT_JSON=docs/cce_vmi_ca_report_30k.json \
  CCE_VMI_REPORT_MD=docs/cce_vmi_ca_report_30k.md \
  python3 ~/npu_skills/pto-as/ca-instruction-breakdown/scripts/cce_vmi_ca_report.py && \
  cp docs/cce_vmi_ca_report_30k.json ~/vmi-dashboard/data/cce_vmi_ca_report.json && \
  cp docs/cce_ca_instr_analysis_30k.json ~/vmi-dashboard/data/cce_ca_instr_analysis.json && \
  cp docs/vmi_ca_instr_analysis_30k.json ~/vmi-dashboard/data/vmi_ca_instr_analysis.json && \
  cp docs/cce_vmi_ca_report_30k.json ~/vmi-dashboard/data/versions/v0.1.6_ptodsl0.1.0/cce_vmi_ca_report_real.json && \
  cp docs/cce_ca_instr_analysis_30k.json ~/vmi-dashboard/data/versions/v0.1.6_ptodsl0.1.0/ && \
  cp docs/vmi_ca_instr_analysis_30k.json ~/vmi-dashboard/data/versions/v0.1.6_ptodsl0.1.0/ && \
  cd ~/vmi-dashboard && python3 scripts/build_data.py"
```

## Individual Steps

### CCE only (31 kernels, ~15 min)

```bash
ssh ecs "cd ~/pto-vmi/cce/<Kernel> && \
  source /usr/local/CANN/cann-9.1.0/set_env.sh && \
  export ASCEND_HOME_PATH=/usr/local/CANN/cann-9.1.0 && \
  export PATH=\$ASCEND_HOME_PATH/tools/bisheng_compiler/bin:\$PATH && \
  export LD_LIBRARY_PATH=\$ASCEND_HOME_PATH/x86_64-linux/lib64:\$ASCEND_HOME_PATH/tools/simulator/Ascend950PR_9599/lib:\$LD_LIBRARY_PATH && \
  bash run.sh -r sim -v Ascend950PR_9599 -c case0_<spec>"
```

### VMI only (31 kernels, ~40 min)

```bash
ssh ecs "cd /tmp/<workdir> && \
  source /usr/local/CANN/cann-9.1.0/set_env.sh && \
  export ASCEND_HOME_PATH=/usr/local/CANN/cann-9.1.0 && \
  SIM_DIR=/usr/local/CANN/cann-9.1.0/tools/simulator/Ascend950PR_9599/lib && \
  CANN_LIB=/usr/local/CANN/cann-9.1.0/x86_64-linux/lib64 && \
  export LD_LIBRARY_PATH=\$SIM_DIR:\$CANN_LIB:\$LD_LIBRARY_PATH && \
  export LD_PRELOAD=\$SIM_DIR/libruntime_camodel.so:\$SIM_DIR/libnpu_drv_camodel.so && \
  source ~/.venv-ptoas312/bin/activate && \
  export PYTHONPATH=/usr/lib/python3/dist-packages:\$PYTHONPATH && \
  timeout 600 python3 ~/pto-vmi/dsl/<Kernel>/<Kernel>_case0_<spec>.py"
```

## Environment Setup (one-time)

### Install ptoas-vmi v0.1.6 (cp312)

```bash
# On 144 (download may timeout in yellow zone — transfer from local if needed)
python3.12 -m venv ~/.venv-ptoas312
source ~/.venv-ptoas312/bin/activate
pip install --no-deps ptoas-0.59-cp312-cp312-manylinux_2_34_x86_64.whl
# Verify
ptoas --version  # → ptoas 0.59
python3 -c "from ptodsl import pto; print('OK')"
```

### Install ml_dtypes (needed by gen_data.py for bf16/fp8)

```bash
# System python (for CCE gen_data.py)
pip3 install --user --break-system-packages ml_dtypes-0.6.0-cp312-cp312-*.whl
# Venv (for VMI DSL scripts)
source ~/.venv-ptoas312/bin/activate
pip install --no-deps ml_dtypes-0.6.0-cp312-cp312-*.whl
```

### Sync pto-vmi to latest

144 can't pull from gitcode (SSH key). Transfer via git bundle from local:
```bash
# Local
cd ~/pto-vmi
git bundle create /tmp/pto-vmi-latest.bundle <old_commit>..HEAD
scp /tmp/pto-vmi-latest.bundle ecs:/tmp/

# On 144
cd ~/pto-vmi
git pull /tmp/pto-vmi-latest.bundle HEAD
```

## Key Configuration

- **CANN 9.1.0** uses `set_env.sh` (not `setenv.bash` from 9.1.0)
- **Simulator path**: `tools/simulator/Ascend950PR_9599/lib` (not `x86_64-linux/simulator/`)
- **LD_PRELOAD**: Required for camodel sim — `libruntime_camodel.so` + `libnpu_drv_camodel.so`
- **PYTHONPATH**: System numpy (`/usr/lib/python3/dist-packages`) + venv site-packages
- **Correctness checking**: CCE uses GTest `ResultCmp(golden, devFinal, 0.01f)`, VMI uses `np.allclose(atol=0.01, rtol=0.01)` + "PASS" print

Override via env if needed:
```bash
CANN_ROOT=/usr/local/CANN/cann-9.1.0    # CANN root
PTO_VENV=$HOME/.venv-ptoas312            # ptoas venv (0.59, py3.12)
SIM_SOC=Ascend950PR_9599                 # A5 simulator SoC
PER_CASE_TIMEOUT=600                     # per-case timeout (sec)
```

## Dashboard Features

- **Commit-snapshot source links**: Source/explore links in the dashboard point to the specific pto-vmi commit (not `main`). The commit is captured automatically by `build_data.py`.
- **Analyst conclusions**: Each kernel detail modal has an editable conclusion text area. Saved per-kernel via `/conclusion/<caseId>` endpoints to `data/conclusions.json`.
- **Version comparison**: Upload whl files to compare ptoas versions. The Compare tab shows A vs B scatter charts, detail modals, and a live simulation log with progress bar.
- **Whl management**: List, upload, and delete whl files from the Compare tab. Upload is disabled during simulation runs.

## Output Files (on ecs: `~/pto-vmi/docs/`)

| File | Content |
|---|---|
| `cce_vmi_ca_report_30k.md` | Merged report (30 kernels, 29 matched, 1 excluded) |
| `cce_vmi_ca_report_30k.json` | Machine-readable report data (with correctness status) |
| `cce_ca_instr_analysis_30k.json` | CCE per-case instruction analyses (31) |
| `vmi_ca_instr_analysis_30k.json` | VMI per-case instruction analyses (31) |

## Expected Results

- **CCE**: 31 cases, all PASS (with ml_dtypes installed)
- **VMI**: 31 cases, all PASS (with ml_dtypes + camodel LD_PRELOAD)
- **Matched pairs**: 29 (1 excluded — clippedSwigluKernel semantic divergence)
- **Correctness failures**: 0 (all matched pairs verified PASS on both sides)

## Correctness Auditing

The dashboard includes a correctness audit system:
- `ca_instr_analysis.py` reads `status` files from each case's log dir
- `cce_vmi_ca_report.py` excludes any case where CCE or VMI status ≠ PASS
- Excluded tab shows §0a (correctness-failed), §0b (semantic divergence), §0c (LICM outliers)
- All matched pairs in charts are verified PASS on both CCE and VMI

## Known Issues

- **clippedSwigluKernel**: semantic divergence — CCE uses scalar row loop (128 separate VF launches) vs VMI's hw vector loop. Excluded from comparison.
- **pip install** times out in yellow zone — use system packages or transfer whl from local
- **camodel double-free**: sim may abort at cleanup AFTER test passes — trust the "PASS" log line over exit code
