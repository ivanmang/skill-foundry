# EXU IPC Analysis Skill

Analyze Vector Core EXU behavior from `rvec.EXU.dump` and compute per-VF IPC.

## When to Use

- You need to judge whether a VF is compute-dense or sync/control-heavy.
- You want per-VF IPC using EXU instruction events.
- You need one table that combines VF runtime, EXU stats, and UB stats.

## Inputs

- `coreX.veccoreY.rvec.EXU.dump`
- `coreX.veccoreY.instr_log.dump` (for `VF PUSHQ` windows and `vf_real_execute_time`)
- Optional:
  - `coreX.veccoreY.ub.dump` (for UB utilization merged view)

## EXU Record Format

Example:

```text
[info] [PERF] [0000026239] EXU instr_name RV_VRELU type.F32 instr_id 3212 PC 10d1231c retire 26243 vloop_id 2 vloop_pc 10d12310 ele_cnt 64 exu_id:1
```

Interpretation:

- `cycle=26239`
- `instr_name=RV_VRELU`
- `exu_id=1` (instruction issued on EXU1)

## VF Window Definition

From `instr_log.dump` `PUSHQ VF` line:

```text
[info] [00026823] ... PUSHQ ... VF ... vf_execute_time: 624, vf_real_execute_time: 624
```

Use:

- `vf_end_cycle = pushq_cycle`
- `vf_real_cycles = vf_real_execute_time`
- `vf_start_cycle = vf_end_cycle - vf_real_cycles + 1`

All EXU events with cycle in `[vf_start_cycle, vf_end_cycle]` belong to this VF.

## IPC Definition

For each VF instance:

- `exu_instr_count = number of EXU PERF lines in VF window`
- `IPC = exu_instr_count / vf_real_cycles`

This IPC is an EXU-event IPC (not architectural retired-instruction IPC).

## Per-VF Metrics

Compute at least:

- `vf_real_cycles`
- `exu_instr_count`
- `ipc`
- `exu_active_cycles` (unique cycles with >=1 EXU event)
- `exu_active_ratio = exu_active_cycles / vf_real_cycles`
- `exu0_count`, `exu1_count`, and percentages
- `top_exu_instr_names` (top-N by count)

Optional UB merge in same VF window:

- `ub_bytes`, `ub_rd_bytes`, `ub_wr_bytes`
- `ub_active_cycles`, `ub_active_ratio`
- `ub_bytes_per_cycle = ub_bytes / vf_real_cycles`
- **VF UB rule**: for VF-window UB metrics, count only `UB_GRANT_STATS` with source prefix `VEC_`; exclude `MTE_*`.

## Quick Parser (Python)

```python
import re
from bisect import bisect_right

vf_pat = re.compile(
    r"\[info\]\s+\[(\d+)\].*PUSHQ\s+:.*VF\s+addr:\s*(0x[0-9a-fA-F]+),"
    r"instr_num:\s*(0x[0-9a-fA-F]+),,\s*vf_execute_time:\s*(\d+),\s*vf_real_execute_time:\s*(\d+)"
)
exu_pat = re.compile(
    r"\[info\]\s+\[PERF\]\s+\[(\d+)\]\s+EXU\s+instr_name\s+([^\s]+).*?exu_id:(\d+)"
)

# Build VF windows
vfs = []
for line in open("core0.veccore0.instr_log.dump", "r", errors="ignore"):
    m = vf_pat.search(line)
    if not m:
        continue
    end_c = int(m.group(1))
    real = int(m.group(5))
    vfs.append({"start": end_c - real + 1, "end": end_c, "real": real, "exu_cnt": 0})

vfs.sort(key=lambda x: x["start"])
starts = [v["start"] for v in vfs]

def locate_vf(cycle):
    i = bisect_right(starts, cycle) - 1
    if i < 0:
        return None
    v = vfs[i]
    return v if cycle <= v["end"] else None

# Assign EXU events to VF
for line in open("core0.veccore0.rvec.EXU.dump", "r", errors="ignore"):
    m = exu_pat.search(line)
    if not m:
        continue
    cyc = int(m.group(1))
    v = locate_vf(cyc)
    if v is not None:
        v["exu_cnt"] += 1

for v in vfs:
    v["ipc"] = v["exu_cnt"] / v["real"] if v["real"] else 0.0
```

## Interpretation Guide

- **High IPC + high EXU active ratio**
  - Compute-dense VF, good EXU utilization.
- **Low IPC + low EXU active ratio**
  - Usually sync/control/wait-dominant VF.
- **Low IPC + high UB active ratio**
  - Data movement dominates; memory-side optimization likely needed.
- **Very unbalanced EXU0/EXU1**
  - Potential instruction mix imbalance or mapping skew.

## Reporting Template

```text
VF IPC summary:
- VF count: N
- IPC mean/p50/p90/max: ...
- Lowest IPC VF signatures: ...
- Highest IPC VF signatures: ...

Per-VF table columns:
vf_id | addr | instr_num | vf_real_cycles | exu_instr_count | IPC |
exu_active_ratio | exu0% | exu1% | top_exu_instr

If UB merged:
+ ub_active_ratio | ub_bytes | ub_bytes_per_cycle | ub_rd% | ub_wr%
```

## Common Pitfalls

- Use `vf_real_execute_time`, not `vf_execute_time`, for IPC denominator.
- Count EXU events inside VF windows; do not use kernel-global EXU totals.
- Keep `veccore0` and `veccore1` separate before final aggregation.
- Distinguish this event IPC from architectural IPC definitions.
- If UB is merged into VF table, include only `VEC_*` UB grants; do not mix `MTE_*` traffic into VF UB utilization.
