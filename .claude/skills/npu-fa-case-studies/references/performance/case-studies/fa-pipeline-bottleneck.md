# Flash Attention Pipeline Bottleneck Analysis

Full pipeline bottleneck analysis of Flash Attention on A5 (Ascend910_9599), based on
debug-level simulator dumps (275 files, 1.6 GB). Covers AIC/AIV cross-core pipeline,
CUBE→FIXP→UB backpressure, MTE2 bandwidth limits, and VEC instruction distribution.

**Related documents:**
- [Softmax Fusion Analysis](fa-softmax-fusion.md) — Fused vs unfused softmax performance comparison
- [A5 Core Architecture](../../architecture/a5-core.md) — Memory hierarchy, FIXP pipe, MTE bandwidths
- [Vector Pipeline Model](../../architecture/a5-vector-pipeline.md) — Pipeline stages, EXU sub-units
- [Log Analysis](../log-analysis.md) — PMU counter reference and dump enablement

---

## 13. Flash Attention Kernel Analysis

> **This document contains the full deep dive** with per-instruction pipeline data from 275 dump files (1.6 GB of debug data).

### 13.1 Overview

The Flash Attention (FA) kernel is a complex multi-core kernel that uses **1 AIC (Cube)** + **2 AIV (Vector)** sub-cores within a single AI Core. It demonstrates full ping-pong double-buffering and cross-core pipeline orchestration.

**Measured performance** (H=128, S0=128, S1=1024, 1 core, simulator):
- Total ticks: 37,325 (34.85 µs at 1 GHz)
- 67.1 GOps, **1.925 TFLOPS** achieved
- AIC (cubecore0) finishes at tick 36,267 (kernel ticks)
- AIV0 (veccore0) finishes at tick 37,102 — **vector is the critical path**
- AIV1 (veccore1) finishes at tick 37,099 (near-identical to AIV0)

### 13.2 Pipeline Structure

The FA kernel has 4 stages running as a cross-core pipeline:

```
Loop over S1 tiles (S1/CUBE_S1 = 8 iterations):

  ┌── AIC (cubecore0) ──────────────────────────────────────────────┐
  │  GM ──MTE2──→ L1 ──MTE1──→ L0A/L0B ──CUBE──→ L0C ──FIXP──→ UB │
  │                                                                  │
  │  ┌───────────────┐    ┌───────────────┐                         │
  │  │ compute_qk    │───→│ compute_pv    │                         │
  │  │ Q·Kᵀ matmul   │    │ P·V matmul    │                         │
  │  └───────────────┘    └───────────────┘                         │
  │        │ qk_tile (UB→GM FIFO)  │ pv_tile (UB→GM FIFO)          │
  └────────│───────────────────────│────────────────────────────────┘
           ▼                       ▼
  ┌── AIV0 + AIV1 (veccore0 + veccore1) ───────────────────────────┐
  │  GM FIFO ──MTE2──→ UB ──VEC/RVEC──→ UB ──MTE3──→ GM           │
  │                                                                  │
  │  ┌───────────────┐    ┌───────────────┐                         │
  │  │ compute_p     │───→│ compute_gu    │                         │
  │  │ softmax       │    │ GU accumulate │                         │
  │  └───────────────┘    └───────────────┘                         │
  │  AIV0: rows [0, S0/2)    AIV1: rows [S0/2, S0)                 │
  └─────────────────────────────────────────────────────────────────┘
```

Each inter-stage connection uses a **FIFO** with configurable depth (`qkp_tile_fifo_size = 1 + qkPreloadNum`). With `qkPreloadNum=4`, the cube can run 4 tiles ahead of the vector, hiding latency through deep pipelining.

### 13.3 Ping-Pong and Double Buffering

The FA kernel demonstrates **comprehensive double buffering at every level**:

1. **Intra-stage (within cube/vector):**
   - Left/right matmul tiles: ping-pong via `assign_running_acc_tile()`
   - K tiles and V tiles: double-buffered for MTE2 overlap with compute
   - `AccTile` accumulators alternate between compute_qk and compute_pv calls

2. **Inter-stage (cube → vector):**
   - QK result tiles: FIFO depth = `qkp_tile_fifo_size` (default 5)
   - P tiles (softmax output): double-buffered between compute_p and compute_pv
   - PV result tiles: FIFO depth = `pv_tile_fifo_size` for GU overlap

3. **Inter-core (Cube ↔ Vector):**
   - `set_flag`/`wait_flag` between PIPE_MTE1/MTE2/V for data synchronization
   - Each vector core uses `get_subblockid()` for SPMD-style work partition

Because **any unit can hide under any other**, the steady-state throughput is:
```
per_tile_time = max(cube_qk_time, vec_softmax_time, cube_pv_time, vec_gu_time)
```

### 13.4 Bottleneck Analysis (Updated from Debug Dumps)

> Previous analysis incorrectly identified "TSTORE" as the bottleneck. Full debug-level dumps (275 files) reveal the actual bottleneck structure. See the detailed per-instruction analysis below.

**AIC (Cube) — kernel_ticks: 36,267:**

| Unit | Busy cycles | % | Bottleneck? |
|------|:-----------:|:-:|:-----------:|
| **MTE2 (GM→L1)** | **20,160** | **55.6%** | **Primary** — loading K/V tiles from DDR |
| CUBE MAC | 8,466 | 23.3% | Low utilization — starved by MTE2 |
| FIXP (L0C→UB) | 6,566 | 18.1% | Secondary — 4× BW asymmetry (512→128 B/cyc) |
| MTE1 (L1→L0) | 4,798 | 13.2% | Not bottleneck |
| Scalar SU | 6,438 | 17.8% | Control overhead |

Key stalls: `cube_payloadQ_stall=11,742` (CUBE queue full), `bar_all_stall=10,383` (sync), `fixp_payloadQ_stall=5,190` (FIXP backed up).

**AIV0 (Vector) — kernel_ticks: 37,102 (CRITICAL PATH):**

| Unit | Busy cycles | % | Bottleneck? |
|------|:-----------:|:-:|:-----------:|
| **SIMD (EXU)** | **28,022** | **75.5%** | **Primary** — softmax + GU compute |
| MTE3 (UB→GM) | 5,374 | 14.5% | Writing O output |
| MTE2 (GM→UB) | 5 | ~0% | Data comes from AIC via FIFO, not GM |
| Scalar SU | 3,742 | 10.1% | Loop control |

Key stalls: `vec_payloadQ_stall=17,415` (VEC queue full), `bar_all_stall=12,273` (waiting for CUBE).

**VEC instruction distribution** (8,145 PLT + 1,927 VADD + 1,031 VEXP + 1,031 VMAX + ...): 40.7% of all VEC instructions are predicate logic (PLT), driven by conditional rescaling in online softmax.

### 13.5 Optimization Recommendations

1. **Reduce MTE2 pressure on AIC** (55.6% of AIC time): Use quantized K/V (fp8/int8) to halve MTE2 time. Alternatively, exploit L2 cache sharing across cores for K/V tiles.

2. **Reduce PLT overhead on VEC** (40.7% of VEC instructions): Restructure softmax to minimize per-row conditional rescaling. A two-pass approach (compute global max first) could eliminate conditional predicates entirely.

3. **Increase S1 for better pipeline utilization**: With S1=4096 (32 tiles vs 8), pipeline warmup/drain overhead is amortized.

4. **Increase FIFO depth** (`qkPreloadNum`): Deeper pipeline allows more CUBE↔VEC overlap, reducing `bar_all_stall`.

5. **Enable FIXP merge** (`fixp_to_ub_merge = true`): Could double FIXP→UB bandwidth from 128 to 256 B/cyc, reducing FIXP backpressure.

---

---

## Detailed Per-Instruction Analysis

The following detailed analysis was performed on the pto-isa-worktree version
with FIFO_MODE=1 (ALL_UB_PATH), H=128, S0=128, S1=1024.


Detailed bottleneck analysis of the Flash Attention (FA) kernel on A5 (Ascend910_9599), based on full debug-level simulator dumps (275 files, 1.6 GB).

**Test case**: `case_float_H_128_S0_128_S1_1024` (H=128, S0=128, S1=1024, CUBE_S1=128, TILE_S1=256)
**Logs**: `pto-isa/verification/logs/fa_h128_s128_s1024_debug/`

---

## 1. Architecture Recap: How FA Maps to Hardware

Each AI Core has **1 AIC (Cube)** + **2 AIV (Vector)** sub-cores. FA uses all three:

```
AIC (cubecore0):  compute_qk (Q·Kᵀ) + compute_pv (P·V)
                  ↓ QK results via FIXP → L0C → OUT/UB → GM FIFO
AIV0 (veccore0):  compute_p (softmax on S0/2 rows) + compute_gu (GU accumulation)
AIV1 (veccore1):  compute_p (softmax on S0/2 rows) + compute_gu (GU accumulation)
```

**Key data paths:**
- **MTE2 (AIC)**: GM → L1 (loads K tiles, V tiles). 256 B/cyc bandwidth.
- **MTE1 (AIC)**: L1 → L0A/L0B (feeds cube inputs). 256 B/cyc per L0.
- **CUBE**: L0A × L0B → L0C (16×16 fractal matmul, 26-stage pipeline).
- **FIXP**: L0C → OUT (NZ→ND conversion). Reads L0C at 512 B/cyc, writes OUT at 128 B/cyc.
- **MTE3 (AIC)**: OUT/L1 → GM (writes QK/PV results to FIFO buffers in GM).
- **MTE2 (AIV)**: GM → UB (loads QK/PV results from FIFO). 128 B/cyc.
- **VEC (AIV)**: UB → RVEC (softmax, reduction). Both AIVs process S0/2 rows each.
- **MTE3 (AIV)**: UB → GM (writes final O output). 128 B/cyc.

---

## 2. Measured Performance Summary

| Sub-core | kernel_ticks | Unit | Busy cycles | % of kernel |
|----------|:-----------:|------|:-----------:|:-----------:|
| **AIC (cubecore0)** | **36,267** | CUBE MAC | 8,466 | 23.3% |
| | | MTE2 (GM→L1) | 20,160 | **55.6%** |
| | | MTE1 (L1→L0) | 4,798 | 13.2% |
| | | FIXP (L0C→OUT) | 6,566 | 18.1% |
| | | Scalar SU | 6,438 | 17.8% |
| **AIV0 (veccore0)** | **37,102** | SIMD (EXU) | 28,022 | **75.5%** |
| | | MTE3 (UB→GM) | 5,374 | 14.5% |
| | | MTE2 (GM→UB) | 5 | ~0% |
| | | Scalar SU | 3,742 | 10.1% |
| **AIV1 (veccore1)** | **37,099** | SIMD (EXU) | 28,019 | 75.5% |
| | | MTE3 (UB→GM) | 5,393 | 14.5% |
| | | Scalar SU | 3,744 | 10.1% |

**Overall: 37,325 total ticks** (wall clock). AIV cores are the critical path (37,102 > 36,267).

**TFLOPS**: 1.925 (67.1 GOps / 34.85 µs)

---

## 3. Bottleneck Dependency Chain

### 3.1 AIC (Cube Core) Stall Analysis

| Stall Type | Cycles | % of kernel | Root Cause |
|------------|:------:|:-----------:|------------|
| `cube_payloadQ_stall` | 11,742 | 32.4% | Cube command queue full — CUBE is busy processing, can't accept new MMAD |
| `bar_all_stall` | 10,383 | 28.6% | Barrier sync — waiting for event flags from VEC (consumer) |
| `fixp_payloadQ_stall` | 5,190 | 14.3% | FIXP pipe backed up — L0C→OUT conversion can't keep up with CUBE output rate |
| `end_dcci_busy` | 2,946 | 8.1% | Data cache coherency at block end |
| `icache_miss` | 2,683 | 7.4% | Cold icache for mixed kernel |
| `ld_hazard` | 2,259 | 6.2% | Scalar load data hazards |

**The real bottleneck chain on AIC:**

```
GM ──MTE2──→ L1 ──MTE1──→ L0A/L0B ──CUBE──→ L0C ──FIXP──→ OUT ──MTE3──→ GM
     20160      4798        8466        6566         ???
     (55.6%)   (13.2%)    (23.3%)     (18.1%)

Critical path:  MTE2 dominates at 55.6% of AIC time.
                ↓
Why MTE2 is so slow: loading K tiles (128×128×2 = 32KB per tile) from GM.
For S1=1024 with CUBE_S1=128, that's 8 K-tile loads + Q load = 9 DMA transfers.
Each K tile: ~32KB @ 30 B/cyc DDR BW ≈ 1067 cycles. Plus 330+ cyc DDR startup.
Total MTE2 ≈ 9 × (330 + 1067) ≈ 12,573 + pipeline/overlap = 20,160 observed.
```

**Why FIXP creates backpressure:**
- FIXP reads L0C at 512 B/cyc but writes to **UB** at only **128 B/cyc** (4× bandwidth mismatch!)
- All 16 FIXP operations in this kernel use `FIX_L0C_TO_DST Src:L0C32, Dst:UB` — writing directly to UB, not to OUT
- Each QK/PV output tile: 128×128×4 = 64KB in fp32 (L0C accumulates in fp32)
- At 128 B/cyc write bandwidth: 64KB / 128 = 512 cycles per tile, plus head latency (3 cyc) + UB increment latency (7 cyc)
- FIXP backs up L0C, which stalls CUBE from writing new MMAD results → `cube_payloadQ_stall`
- **16 FIXP operations × ~512 cyc each ≈ 8,192 cycles** but only 6,566 busy (overlap with CUBE pipeline drain)

### 3.2 AIV (Vector Core) Stall Analysis

| Stall Type | Cycles | % of kernel | Root Cause |
|------------|:------:|:-----------:|------------|
| `vec_payloadQ_stall` | 17,415 | 46.9% | VEC pipe full — RVEC SIMD is busy, can't accept new VF dispatches |
| `bar_all_stall` | 12,273 | 33.1% | Barrier sync — waiting for CUBE to produce QK/PV results |
| `icache_miss` | 3,835 | 10.3% | Cold icache (26 VFs in FA kernel) |
| `end_dcci_busy` | 1,105 | 3.0% | Data cache coherency |

**The real bottleneck chain on AIV:**

```
                                    ┌──────────────────────────┐
                                    │ Wait for CUBE QK result  │
                                    │ via GM FIFO (bar_all)    │
                                    │       12,273 cycles      │
                                    └──────────┬───────────────┘
                                               ↓
GM ──MTE2──→ UB ──VEC──→ UB ──MTE3──→ GM     (VEC side)
      5       28,022      5,374
     (0%)    (75.5%)     (14.5%)

VEC dominates at 75.5% — but 33% is barrier stall waiting for CUBE.
Effective VEC compute = 28,022 - bar_overlap ≈ 15,700 real compute cycles.
```

**Why VEC takes so long (28,022 SIMD cycles):**

VEC instruction distribution (veccore0, from `instr_log.dump`):

| Instruction | Count | Purpose |
|-------------|:-----:|---------|
| **RV_PLT** | 8,145 | Predicate logic — conditional masking for softmax |
| RV_VADD | 1,927 | Accumulation (GU update, running sum) |
| RV_VMULS | 1,038 | Scalar multiply (rescaling, normalization) |
| RV_VSUB | 1,031 | Row subtract (subtract max for numerical stability) |
| RV_VMAX | 1,031 | Row max (softmax numerator) |
| RV_VEXP | 1,031 | Exponential (softmax core) |
| RV_VMOV | 1,024 | Data movement |
| RV_VDUP | 1,024 | Broadcast scalar to vector |
| RV_VCVT_F2F | 1,024 | Format conversion (fp16↔fp32) |
| RV_VCMAX | 1,024 | Conditional max |
| RV_VCADD | 1,024 | Conditional add |
| RV_VMUL | 903 | Element-wise multiply |
| RV_VDIV | 128 | Division (softmax normalization) |
| **Total EXU** | **~20,000** | |

The dominant cost is **PLT (predicate logic)** — 8,145 instructions. The softmax conditional rescaling path generates massive predicate operations because it must handle the "is new max > old max" conditional for every row × every S1 iteration.

Additionally, both VCMAX and VCADD (conditional max/add) suggest the rescaling path generates 1,024 conditional operations per softmax block.

---

## 4. What Can Be Optimized vs. What Cannot

### 4.1 Can Optimize (Software Changes)

| Optimization | Expected Benefit | Difficulty |
|--------------|:----------------:|:----------:|
| **Increase S1** (more tiles per kernel launch) | Amortize startup/teardown; pipeline efficiency scales with tile count | Easy |
| **Use UB-path FIFO** (FIFO_MODE=1 instead of GM) | Eliminates GM round-trip for QK/PV. Saves ~20K MTE2 cycles on AIC | Medium |
| **Reduce FIXP pressure**: batch FIXP output, or use L1 instead of OUT | Reduces `fixp_payloadQ_stall` by 5K cycles | Medium |
| **Reduce VF count on VEC**: fuse softmax sub-operations into fewer VFs | Saves ~1K icache miss cycles + VF overhead | Medium |
| **Increase qkPreloadNum** (deeper pipeline) | More overlap, less barrier stall | Easy (if UB/L1 space allows) |

### 4.2 Cannot Easily Optimize (Hardware Limits)

| Constraint | Why | Impact |
|------------|-----|:------:|
| **DDR bandwidth** (30 B/cyc) | Fixed hardware; each K/V tile load takes ~1400 cyc | 55% of AIC time |
| **FIXP write BW** (128 B/cyc) | 4× slower than FIXP read (512 B/cyc); fixed hardware | 14% stall |
| **CUBE 26-stage pipeline** | Deep pipeline = high latency per MMAD; can't reduce | 23% utilization |
| **L2 cache hit rate** (60% random) | Config-dependent; real HW may differ | Affects MTE2 latency |

### 4.3 MTE2 Breakdown and Why It Dominates

MTE2 on AIC (GM→L1) is 20,160 cycles = **55.6% of AIC kernel time**. Breakdown:

106 total MTE2 instructions issued on AIC. Key data loads:
- **Q tile**: 128×128×2 (fp16) = 32KB, loaded once (leftTile stationary)
- **K tiles**: 128×128×2 = 32KB each × 8 S1 iterations = 256KB total
- **V tiles**: 128×128×2 = 32KB each × 8 S1 iterations = 256KB total

At DDR bandwidth of 30 B/cyc + 330 cycle minimum read latency:
- Each 32KB tile: 330 + 32768/30 ≈ **1,422 cycles**
- 17 major tiles (1Q + 8K + 8V) × 1,422 ≈ **24,174 cycles** (theoretical)
- Observed 20,160 → some overlap from MTE2 pipeline depth and L2 cache hits

**Key insight**: MTE2 is fundamentally limited by DDR bandwidth. The only way to reduce it is:
1. **L2 cache reuse** across cores (multiple cores accessing same K/V)
2. **Smaller tile sizes** (reduces per-tile load but increases iteration count)
3. **Quantized inputs** (fp8/int8 K/V would halve MTE2 time)

### 4.4 FIXP→UB Path Bottleneck

All FIXP operations write L0C → UB (not L0C → OUT). The read/write asymmetry (512 B/cyc read vs 128 B/cyc write) creates a 4× bottleneck:
- If FIXP could write at full L0C read rate (512 B/cyc), 64KB would take 128 cycles
- At 128 B/cyc, it takes **512 cycles** — 4× slower
- This is a hardware limitation of the `fixp_wr_ub_bandwidth = 128` parameter

The `fixp_to_ub_merge = false` setting means 128B requests are not merged into 256B — enabling merge could theoretically double effective bandwidth to 256 B/cyc.

### 4.5 PLT Instruction Dominance on VEC

8,145 PLT (predicate logic) instructions out of ~20,000 total EXU instructions = **40.7%** of all VEC compute is predicate operations. This is driven by the conditional rescaling in FlashAttention's online softmax:

```
for each S1 tile:
    new_max = max(old_max, rowmax(QK))       # generates VCMAX predicates
    if new_max > old_max:                    # generates PLT compare + branch
        scale = exp(old_max - new_max)       # conditional rescale
        GU *= scale                          # conditional VMULS
        running_sum *= scale                 # conditional VMULS
```

Each conditional generates ~8 PLT instructions per row × 128 rows × 8 iterations = 8,192, matching the observed 8,145.

**Optimization opportunity**: If the implementation could avoid per-row conditional rescaling (e.g., two-pass softmax, or tracking max across entire S1 without per-iteration rescaling), this could cut VEC compute by ~40%.

---

## 5. Detailed Timeline Reconstruction

From the stars_log0.dump:

```
Tick 0:     Task dispatch
Tick 16:    block_start AIC_MIX (both AIC and AIV start)
Tick 215:   AIC cubecore0 starts (tick offset for sub-block 0)
Tick 216:   AIV veccore0 starts (sub-block 0)
Tick 217:   AIV veccore1 starts (sub-block 1)

...pipeline runs for ~37K cycles...

Tick 36,484: AIC block_end (cube finishes first)
Tick 37,318: AIV1 block_end
Tick 37,320: AIV0 block_end (vector finishes last — critical path)
```

**AIC finishes 836 ticks before AIV.** The vector cores are the overall bottleneck because they must process ALL softmax+GU operations on the QK/PV results after the cube produces them.

---

## 6. Key Architectural Insights for FA

1. **MTE2 on AIC (GM→L1) is the single largest cycle consumer** at 55.6% of AIC time. This is dominated by K-tile loading from DDR.

2. **FIXP creates a secondary bottleneck** due to the 4:1 read/write bandwidth asymmetry (reads L0C at 512 B/cyc but writes OUT at 128 B/cyc). This backs up L0C, which stalls the CUBE.

3. **Vector cores are the critical path** (37,102 vs 36,267 ticks) because softmax+GU involves complex row-reduce operations (TROWMAX, TROWSUM) with SLIDE instructions that serialize on EXQ0.

4. **barrier stalls dominate on both sides** — AIC waits 10,383 cycles for VEC to consume results; VEC waits 12,273 cycles for CUBE to produce results. This is the cost of the cross-core FIFO pipeline.

5. **MTE2 on AIV is essentially zero** (5 cycles) — vector cores get their data from CUBE via the QK/PV FIFO (through UB in FIFO_MODE=1), not from GM directly. This confirms the ping-pong pipeline is working.

6. **Both AIV cores are near-perfectly balanced** (28,022 vs 28,019 SIMD busy cycles) — the SPMD work split by `get_subblockid()` is effective.

---

## 7. Log File Guide for FA Analysis

### Key files for pipeline analysis:

| File | What it shows |
|------|--------------|
| `core0_summary_log` | Per-unit busy cycles, kernel ticks |
| `core0.cubecore0_su_perf_summary_log` | AIC stall breakdown (cube_payloadQ, fixp_payloadQ, bar_all) |
| `core0.veccore0_su_perf_summary_log` | AIV stall breakdown (vec_payloadQ, bar_all) |
| `core0.cubecore0.instr_popped_log.dump` | AIC instruction dispatch timestamps |
| `core0.cubecore0.instr_log.dump` | AIC instruction retirement timestamps |
| `core0.veccore0.instr_popped_log.dump` | AIV0 instruction dispatch timestamps |
| `core0.veccore0.instr_log.dump` | AIV0 instruction retirement timestamps |
| `core0.cubecore0.cube_log.dump` | CUBE matmul operation details |
| `core0.mte.cubecore0_cmdsch.pv_fixp_log.dump` | FIXP scheduling on AIC |
| `core0.cubecore0.ccu.cube_issque.dump` | Cube command queue occupancy |
| `core0.cubecore0.ccu.fixp_issque.dump` | FIXP command queue occupancy |
| `stars_log0.dump` | Coarse AIC/AIV block start/end timeline |
| `device_addrs.toml` | GM memory layout for Q/K/V/FIFO buffers |

### How to enable these dumps:

```bash
export CAMODEL_LOG_PATH="/path/to/output/dir"
# Then run the FA binary (via run.sh or directly)
bash run.sh -r sim -v Ascend910_9599 -c case_float_H_128_S0_128_S1_1024
```

### How to run the pipeline timeline analysis:

```bash
cd kernels/manual/a5/flash_atten
bash scripts/run_timeline.sh  # requires dumps in build/
# Produces: timeline.csv, timeline.json, timeline_agg.csv, timeline.svg
```
