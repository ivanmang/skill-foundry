# VF to PTO-ISA Mapping with IPC and UB Skill

Build a per-VF performance table that links:

1. VF signature (`addr`, `instr_num`, cycle window)
2. Estimated PTO-ISA stage
3. VF IPC (`EXU events / vf_real_execute_time`)
4. VF-local UB utilization (VEC-only)

## When to Use

- You need to explain performance by VF stage, not only kernel-global totals.
- You need a single table for "VF ↔ PTO-ISA ↔ IPC ↔ UB".
- You need to rank optimization priority by stage-level evidence.

## Inputs

- `coreX.veccoreY.instr_log.dump` (VF windows from `PUSHQ VF`)
- `coreX.veccoreY.rvec.EXU.dump` (EXU event stream)
- `coreX.veccoreY.ub.dump` (UB grants)
- Kernel source using PTO-ISA (for stage mapping), e.g. `indexer_mxfp8_kernel.cpp`

## Required Rules

### VF Window

From each `PUSHQ VF` line:

- `vf_end_cycle = pushq_cycle`
- `vf_real_cycles = vf_real_execute_time`
- `vf_start_cycle = vf_end_cycle - vf_real_cycles + 1`

### IPC

- `ipc = exu_event_count_in_window / vf_real_cycles`

### VF UB Utilization (Mandatory)

When computing UB metrics inside VF window, only count `UB_GRANT_STATS` records with source prefix `VEC_`.

- Include: `VEC_LSU_R`, `VEC_LSU_W`, `VEC_SU_R`, `VEC_GSU`, ...
- Exclude: `MTE_*` and other non-`VEC_*` sources

This is mandatory for VF-local UB interpretation.

## Stage Mapping Strategy (VF -> PTO-ISA)

Use this priority order:

1. **Implementation-first mapping (required)**  
   Map EXU mnemonics to PTO-ISA by checking real implementations in `include/pto/npu/a5/*.hpp`.
2. **VF signature**: `VF addr` + `instr_num`
3. **PC/vloop anchors**: top `PC` / `vloop_pc` in EXU log
4. **Fallback heuristic** only if implementation evidence is insufficient

Current implementation-backed EXU -> PTO-ISA mapping:

- `RV_VRELU` -> `TRELU` (`TUnaryOp::vrelu`)
- `RV_VMUL` + `RV_VDUP` -> `TROWEXPANDMUL` (`TRowExpandMul::vmul` + broadcast path)
- `RV_VADD` (reduce pattern) -> `TCOLSUM` (`TColSum::vadd`)
- `RV_CHISTv2` -> `THISTOGRAM` (`THistogram`)
- `RV_VCVT_*` -> `TCVT` (`TCvt::vcvt`)
- `RV_VNOT` + `RV_VXOR` -> `TNOT/TXORS` (`TUnaryOp::vnot`, `TXorS`)
- `RV_VSEL` -> `TSEL/TSELS`
- `RV_VCMP*` -> `TCMP/TCMPS`
- `RV_VSHLI` -> `TSHLS`
- `RV_VOR` -> `TOR`
- `RV_VCI` -> `TCI`

Report mapping confidence:

- `high`: implementation-backed mapping and runtime evidence are consistent
- `medium`: implementation-backed family match, but stage context is ambiguous
- `low`: fallback heuristic only

## Output Table Schema

Use one row per VF signature (or per VF instance if needed):

```text
vf_addr | instr_num | count | vf_real_cycles_sum | pto_isa_stage | map_confidence |
ipc | exu_active_ratio | exu_top_instr |
ub_active_ratio_vec_only | ub_bytes_per_cycle_vec_only | ub_rd_pct_vec_only
```

## Quick Workflow

1. Parse VF windows from `instr_log.dump`.
2. Assign EXU events (`rvec.EXU.dump`) to VF windows.
3. Assign UB grants (`ub.dump`) to VF windows, filter `source.startswith("VEC_")`.
4. Aggregate by VF signature (`addr`, `instr_num`).
5. Compute IPC and UB metrics.
6. Map each VF signature to PTO-ISA stage using EXU fingerprint + source code context.
7. Rank by optimization priority:
   - low IPC + high UB active ratio
   - low IPC + high sync markers (if available)
   - high runtime share regardless of IPC

## Utility Script

Use:

`scripts/vf_pto_isa_ipc_ub_mapping.py`

The script already applies implementation-first EXU->PTO-ISA mapping and uses heuristic fallback only when needed.

Example:

```bash
python3 performance/scripts/vf_pto_isa_ipc_ub_mapping.py \
  --instr-log /path/to/core0.veccore0.instr_log.dump \
  --exu-log /path/to/core0.veccore0.rvec.EXU.dump \
  --ub-log /path/to/core0.veccore0.ub.dump \
  --out-csv vf_pto_isa_ipc_ub.csv
```

Optional manual mapping override:

```bash
python3 performance/scripts/vf_pto_isa_ipc_ub_mapping.py \
  --instr-log ... \
  --exu-log ... \
  --ub-log ... \
  --map-csv vf_manual_map.csv \
  --out-csv vf_pto_isa_ipc_ub.csv
```

`vf_manual_map.csv` columns:

`vf_addr,instr_num,pto_isa_stage,map_confidence`

## Python Skeleton

```python
# per VF instance:
vf["ipc"] = vf["exu_cnt"] / vf["real_cycles"]
vf["ub_active_ratio"] = len(vf["ub_active_cycles_vec_only"]) / vf["real_cycles"]
vf["ub_bytes_per_cycle"] = vf["ub_bytes_vec_only"] / vf["real_cycles"]
```

For UB filtering:

```python
if not source.startswith("VEC_"):
    continue
```

## Interpretation Checklist

- High IPC + high EXU active ratio: compute-dense stage.
- Low IPC + low EXU active ratio: likely control/sync dominated.
- Low IPC + high VEC-UB ratio: likely memory-side pressure in VF stage.
- High UB bytes/cycle but low active ratio: bursty traffic pattern.
- Always interpret with stage runtime share (long stages matter more).

## Common Pitfalls

- Using `vf_execute_time` instead of `vf_real_execute_time`.
- Mixing `MTE_*` into VF UB utilization.
- Reporting only global averages without VF-stage split.
- Mapping PTO-ISA stage using instruction names only (without source context).
