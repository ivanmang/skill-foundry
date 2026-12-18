# A5 VF Latency Extraction (Pop/Retired Method)

How to measure **accurate VF (Vector Function) execution latency** on the A5 CA model using instruction pop and retired logs, instead of `simd_busy_cycle` from `core0_summary_log`.

## When to Use

- You need the per-VF-block cycle cost of a compute kernel.
- You want to exclude **icache prefetch time** from your VF latency measurement.
- You need per-VF granularity (multiple VF blocks in one kernel, each with different latency).
- You are comparing predicted vs actual VF cycle counts for a performance model.

## Why Not `simd_busy_cycle`?

`rvec_veccore0_simd_busy_cycle` from `core0_summary_log` counts the total cycles the rvec SIMD unit was active. However, it **includes icache prefetch time**: when a VF block is dispatched, the rvec engine must fetch the VF instruction stream from icache before executing. This prefetch overhead is counted as "busy" in the PMU counter.

| Metric | Includes icache prefetch? | Granularity | Source |
|--------|:------------------------:|-------------|--------|
| `rvec_veccore0_simd_busy_cycle` | **Yes** | Whole kernel (sum of all VFs) | `core0_summary_log` |
| `vf_execute_time` | **Yes** | Per VF block | `instr_log.dump` (retired log) |
| `vf_real_execute_time` | **No** | Per VF block | `instr_log.dump` (retired log) |

**Prefer `vf_real_execute_time`** for accurate per-VF compute latency.

### Quantitative example (FlashAttention kernel)

| Metric | Value |
|--------|-------|
| Number of VF blocks | 26 |
| Sum of `vf_execute_time` | 18,244 cycles |
| Sum of `vf_real_execute_time` | 17,149 cycles |
| **icache prefetch overhead** | **1,095 cycles (6.0%)** |

For small single-VF kernels (simple ST testcases), `vf_execute_time` ≈ `vf_real_execute_time` because the icache is warm. The difference grows with larger kernels or cold icache.

---

## Log Files

| File | Content | Key field |
|------|---------|-----------|
| `core0.veccore0.instr_popped_log.dump` | Instruction pop (dispatch) timestamps | `[CYCLE]` on VF PUSHQ line |
| `core0.veccore0.instr_log.dump` | Instruction retire timestamps | `[CYCLE]`, `vf_execute_time`, `vf_real_execute_time` on VF PUSHQ line |

Both files use the same format:
```
[info] [CYCLE] (PC: 0xADDR) PUSHQ : (Binary: 0xBINARY) (ID: NNNNNN) VF  addr: 0xVF_ADDR,instr_num: 0xN,
```

The **retired log** (`instr_log.dump`) appends two extra fields:
```
, vf_execute_time: <cycles>, vf_real_execute_time: <cycles>
```

---

## Step 1 — Find VF Pop and Retire Timestamps

### Pop (dispatch) timestamps

```bash
grep "VF" core0.veccore0.instr_popped_log.dump
```

Sample output:
```
[info] [00001546] (PC: 0x13b3e98c) PUSHQ : (Binary: 0x15420000) (ID: 000048) VF  addr: 0x13b56f00,instr_num: 0xf,
```

- **Cycle 1546**: VF block popped (dispatched to rvec engine)
- `addr: 0x13b56f00`: VF instruction address in memory
- `instr_num: 0xf`: 15 rvec instructions in this VF block

### Retire timestamps + VF latency

```bash
grep "VF" core0.veccore0.instr_log.dump
```

Sample output:
```
[info] [00001671] (PC: 0x13b3e98c) PUSHQ : (Binary: 0x15420000) (ID: 000048) VF  addr: 0x13b56f00,instr_num: 0xf,, vf_execute_time: 125, vf_real_execute_time: 125
```

- **Cycle 1671**: VF block retired
- `vf_execute_time: 125`: total cycles from pop to retire (retire_cycle - pop_cycle = 1671 - 1546 = 125)
- `vf_real_execute_time: 125`: actual rvec execution time (excl. icache prefetch)

### Verify the formula

```
vf_execute_time     = retire_cycle - pop_cycle           # includes icache prefetch
vf_real_execute_time = vf_execute_time - icache_prefetch  # pure compute
icache_prefetch_time = vf_execute_time - vf_real_execute_time
```

---

## Step 2 — Extract VF Latency for All VF Blocks

### One-liner: list all VF blocks with timing

```bash
grep "vf_execute_time" core0.veccore0.instr_log.dump
```

### Parse into CSV

```bash
grep "vf_execute_time" core0.veccore0.instr_log.dump | \
  perl -ne '/\[(\d+)\].*ID: (\d+)\) VF\s+addr: (0x[0-9a-f]+),instr_num: (0x[0-9a-f]+),,\s*vf_execute_time: (\d+), vf_real_execute_time: (\d+)/ && 
    print "$2,$1,$3,$4,$5,$6\n"' | \
  (echo "id,retire_cycle,vf_addr,instr_num,vf_exec_time,vf_real_exec_time"; cat)
```

### Python extraction

```python
import re
from pathlib import Path

def extract_vf_latencies(build_dir: str) -> list[dict]:
    """Extract per-VF latency from instr_log.dump (retired log)."""
    log = Path(build_dir) / "core0.veccore0.instr_log.dump"
    text = log.read_text(errors="replace")
    
    pat = re.compile(
        r'\[(\d+)\].*\(ID: (\d+)\) VF\s+addr: (0x[0-9a-f]+),'
        r'instr_num: (0x[0-9a-f]+),,'
        r'\s*vf_execute_time: (\d+), vf_real_execute_time: (\d+)'
    )
    
    results = []
    for m in pat.finditer(text):
        results.append({
            "retire_cycle": int(m.group(1)),
            "id": int(m.group(2)),
            "vf_addr": m.group(3),
            "instr_num": int(m.group(4), 16),
            "vf_execute_time": int(m.group(5)),
            "vf_real_execute_time": int(m.group(6)),
            "icache_overhead": int(m.group(5)) - int(m.group(6)),
        })
    return results
```

### Aggregate VF metrics for a test case

```python
def aggregate_vf_metrics(vf_list: list[dict]) -> dict:
    """Summarise per-VF latencies into kernel-level metrics."""
    n = len(vf_list)
    total_exec = sum(v["vf_execute_time"] for v in vf_list)
    total_real = sum(v["vf_real_execute_time"] for v in vf_list)
    return {
        "num_vf_blocks": n,
        "total_vf_execute_time": total_exec,
        "total_vf_real_execute_time": total_real,
        "total_icache_overhead": total_exec - total_real,
        "icache_overhead_pct": (total_exec - total_real) / max(total_exec, 1) * 100,
    }
```

---

## Step 3 — Compute Elements-per-Cycle from VF Latency

For a single-VF ST testcase (e.g. tadd, tcvt with one tile), use `vf_real_execute_time` directly:

```
eff_compute_epc = total_elements / vf_real_execute_time
```

This replaces the old formula:
```
eff_compute_epc = total_elements / rvec_veccore0_simd_busy_cycle   # ← includes icache prefetch
```

| Formula | Metric source | Accuracy |
|---------|--------------|----------|
| `total_elems / simd_busy_cycle` | `core0_summary_log` | Approximate (includes icache) |
| `total_elems / vf_execute_time` | `instr_log.dump` VF line | Per-VF, includes icache |
| `total_elems / vf_real_execute_time` | `instr_log.dump` VF line | **Per-VF, excludes icache** (most accurate) |

---

## Step 4 — Match Pop and Retire Logs by Instruction ID

For deeper analysis (e.g. correlating with other pipeline events), match VF entries across both logs by `(ID)`:

```bash
# Popped (dispatch) times
grep "VF" core0.veccore0.instr_popped_log.dump | \
  sed 's/.*\[\([0-9]*\)\].*ID: \([0-9]*\).*/pop \2 \1/'

# Retired (complete) times
grep "VF" core0.veccore0.instr_log.dump | \
  sed 's/.*\[\([0-9]*\)\].*ID: \([0-9]*\).*/ret \2 \1/'
```

Then join by ID:
```bash
join -j 2 \
  <(grep "VF" core0.veccore0.instr_popped_log.dump | sed 's/.*\[\([0-9]*\)\].*ID: 0*\([0-9]*\).*/\2 \1/' | sort -k1,1n) \
  <(grep "VF" core0.veccore0.instr_log.dump | sed 's/.*\[\([0-9]*\)\].*ID: 0*\([0-9]*\).*/\2 \1/' | sort -k1,1n) | \
  awk '{printf "ID=%s pop=%s ret=%s latency=%d\n", $1, $2, $3, $3-$2}'
```

---

## Worked Example: `TCVTTest.case_fp4_e1m2x2_bf16_1x256_1x129`

| Property | Value | Source |
|----------|-------|--------|
| VF pop cycle | 1546 | `instr_popped_log.dump` |
| VF retire cycle | 1671 | `instr_log.dump` |
| `vf_execute_time` | 125 | `instr_log.dump` (= 1671 − 1546) |
| `vf_real_execute_time` | 125 | `instr_log.dump` (icache warm, no prefetch overhead) |
| `rvec_veccore0_simd_busy_cycle` | 125 | `core0_summary_log` (matches for single VF, warm icache) |
| Kernel ticks | 2042 | `core0_summary_log` |
| System ticks | 2250 | `core0_summary_log` |

## Worked Example: FlashAttention (multi-VF kernel)

| VF addr | instr_num | pop cycle | vf_execute_time | vf_real_execute_time | icache delta |
|---------|-----------|-----------|-----------------|---------------------|-------------|
| 0x13e11f00 | 0x14 (20) | 32710 | 452 | 452 | 0 |
| 0x13e12300 | 0x12 (18) | 33119 | 437 | 394 | **43** |
| 0x13e12000 | 0x34 (52) | 33518 | 1075 | 1037 | **38** |
| 0x13e11c00 | 0x34 (52) | 38956 | 533 | 533 | 0 |
| 0x13e12300 | 0x12 (18) | 39393 | 490 | 394 | **96** |
| 0x13e11d00 | 0x5c (92) | 39845 | 1196 | 1158 | **38** |

**Aggregate**: 26 VF blocks, total `vf_execute_time` = 18,244, total `vf_real_execute_time` = 17,149, **icache overhead = 6.0%**.

---

## Key Takeaways

1. **Always use `vf_real_execute_time`** from `instr_log.dump` for accurate per-VF compute latency.
2. **`simd_busy_cycle`** from `core0_summary_log` is still useful as a quick kernel-level aggregate, but understand it includes icache prefetch.
3. For **single-VF testcases with warm icache**, `simd_busy_cycle` ≈ `vf_real_execute_time` (no meaningful difference).
4. For **multi-VF kernels or cold icache**, `vf_real_execute_time` can be **5–10% lower** than `vf_execute_time`.
5. The icache overhead tends to be larger on the **first invocation** of a VF address (cold) and zero on subsequent invocations (warm).

## Enabling Dump Output

To get `instr_log.dump` and `instr_popped_log.dump` files, the simulator must have `file_print_level ≤ 1` (debug level) in `1982_cloud_config.toml`. For standalone binaries (not using `run_st.py`), set:

```bash
export CAMODEL_LOG_PATH="/path/to/output/dir"
```

This produces 275+ dump files per run, including per-VF PMU breakdowns (`perf_pmu_per_vf.log`).

## Related

- → [A5 Instruction-Level Throughput](../measurement/a5-throughput.md) — tile-level elements-per-cycle computation
- → [Throughput Sweep](../measurement/throughput-sweep.md) — multi-tile CSV collection, now with VF metrics
- → [CA Model ISA Verification](../measurement/camodel-verification.md) — UB hex verification, instruction log format
- → [A5 Core Architecture](../architecture/a5-core.md) — full AIC/AIV architecture
- → [Vector Pipeline Model](../architecture/a5-vector-pipeline.md) — EXU busy cycle semantics, pipeline stages (SFU is a separate unit)
- → [Flash Attention Analysis](case-studies/fa-pipeline-bottleneck.md) — cross-core pipeline analysis with debug dumps
- → [Softmax Fusion Analysis](case-studies/fa-softmax-fusion.md) — fused vs unfused performance comparison
- → [Log Analysis](log-analysis.md) — general A5 simulator log reference (275+ file types)
