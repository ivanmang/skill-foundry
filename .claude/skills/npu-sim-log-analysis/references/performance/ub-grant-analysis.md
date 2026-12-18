# UB Dump Grant Analysis Skill

Analyze Vector Core UB utilization from `*.ub.dump` using `[UB_GRANT_STATS]` lines.

## When to Use

- You need to know whether UB is a bandwidth bottleneck.
- You want cycle-level RD/WR traffic attribution by source (`VEC_LSU_R`, `MTE_W`, etc.).
- You need to explain "barrier-heavy vs data-move-heavy" behavior.

## Input

- `coreX.veccoreY.ub.dump`
- Optional correlation logs:
  - `coreX.veccoreY.instr_popped_log.dump`
  - `coreX.veccoreY.rvec.LSU.dump`

## Key Record

Parse only lines containing `[UB_GRANT_STATS]`, for example:

```text
[info] [0000001798] [UB_GRANT_STATS]     WR     MTE_W      MTE_W      req_id 1       , uop_size 32  , uop_cnt 4   , total 128
[info] [0000060743] [UB_GRANT_STATS]     RD     VEC_LSU_R  VEC_LSU_R  req_id 8965    , uop_size 32  , uop_cnt 7   , total 224
```

Fields:

- `cycle`: bracket after `[info]`
- `direction`: `RD` or `WR`
- `source`: first token after direction (`MTE_W`, `VEC_LSU_R`, etc.)
- `req_id`: request id for cross-log correlation
- `uop_size`, `uop_cnt`, `total`: transfer bytes for this grant

## Core Metrics

For one dump file, compute:

1. **Cycle span**
   - `span = max_cycle - min_cycle + 1`
2. **UB active cycles**
   - Number of unique cycles that have at least one `UB_GRANT_STATS` line
3. **UB active ratio**
   - `active_ratio = active_cycles / span`
4. **Total UB bytes**
   - Sum of `total`
5. **RD/WR byte split**
   - `sum(total where direction==RD)` and `sum(total where direction==WR)`
6. **Source attribution**
   - Sum bytes by source, e.g. `VEC_LSU_R`, `VEC_LSU_W`, `MTE_R`, `MTE_W`
7. **Per-cycle intensity**
   - `avg_bytes_per_active_cycle = total_bytes / active_cycles`
   - `avg_bytes_per_span_cycle = total_bytes / span`

## VF-Specific Rule (Mandatory)

When computing **VF UB utilization** (UB metrics inside VF cycle windows), count only grants whose source starts with `VEC_`:

- Include: `VEC_LSU_R`, `VEC_LSU_W`, `VEC_SU_R`, `VEC_GSU`, ...
- Exclude: `MTE_R`, `MTE_W`, and other non-`VEC_` sources

Rationale: VF runtime reflects vector-side execution; MTE traffic is not VF-local compute utilization.

## Quick Parser (Python)

```python
import re
from collections import defaultdict

pat = re.compile(
    r"\[info\]\s+\[(\d+)\]\s+\[UB_GRANT_STATS\]\s+"
    r"(RD|WR)\s+([^\s]+)\s+[^\s]+\s+req_id\s+(\d+)\s*,\s*"
    r"uop_size\s+(\d+)\s*,\s*uop_cnt\s+(\d+)\s*,\s*total\s+(\d+)"
)

bytes_by_dir = defaultdict(int)
bytes_by_src = defaultdict(int)
active_cycles = set()
min_cycle = None
max_cycle = None

with open("core0.veccore0.ub.dump", "r", errors="ignore") as f:
    for line in f:
        m = pat.search(line)
        if not m:
            continue
        cyc = int(m.group(1))
        rw = m.group(2)
        src = m.group(3)
        total = int(m.group(7))
        active_cycles.add(cyc)
        bytes_by_dir[rw] += total
        bytes_by_src[src] += total
        min_cycle = cyc if min_cycle is None else min(min_cycle, cyc)
        max_cycle = cyc if max_cycle is None else max(max_cycle, cyc)
```

VF-window variant (VEC-only):

```python
if not src.startswith("VEC_"):
    continue
```

## Interpretation Rules

Use these as default heuristics:

- **Low active ratio + high `SMEM_BAR` cycles**
  - Usually sync/dependency limited, not UB bandwidth saturation.
- **High active ratio + high RD/WR bytes + LSU/MTE busy**
  - UB/memory system is likely a real bottleneck.
- **`VEC_LSU_R/W` dominates**
  - Vector-side UB traffic dominates.
- **`MTE_R/W` dominates**
  - DMA-like staging dominates.

## Correlation with Instruction Logs

When root cause is unclear, correlate by `req_id` and cycle window:

1. From `ub.dump`, pick top-byte `req_id` ranges.
2. In `rvec.LSU.dump`, map the same `req_id` to load/store micro-ops.
3. In `instr_popped_log.dump`, map nearby cycles to source-stage loops.
4. Report per-stage UB traffic share.

This is required for "which phase is overusing UB" questions.

## Reporting Template

Use this output format:

```text
UB grant summary:
- cycle span: [a, b], span = N
- active cycles: M, active ratio = R%
- total bytes: T
- RD: X (x%)
- WR: Y (y%)
- top sources:
  - SRC0: B0 (p0%)
  - SRC1: B1 (p1%)
  - SRC2: B2 (p2%)

Interpretation:
- UB is / is not saturated because ...
- Likely bottleneck: sync/dependency or UB bandwidth
- Next check: req_id correlation in rvec.LSU + instr_popped
```

## Common Pitfalls

- Do not use raw line count as utilization; use **unique active cycles**.
- Do not conclude "UB bottleneck" from bytes alone; combine with active ratio and PMU/instruction stall data.
- Keep `veccore0` and `veccore1` separate first; merge only in final summary.
- For **VF UB utilization**, never include `MTE_*`; use `VEC_*` sources only.
