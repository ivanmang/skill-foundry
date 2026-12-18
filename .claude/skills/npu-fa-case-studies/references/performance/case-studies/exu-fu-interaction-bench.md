# EXU Functional-Unit Interaction Benchmark

Handwritten single-VF softmax exercising every EXU sub-unit + SLIDE simultaneously.
Reveals which resource hits the wall first (latency chains, throughput, register pressure)
and validates the per-FU EXQ round-robin allocation model.

**Testcase location**: `pto-isa-worktree/tests/npu/a5/src/st/testcase/exu_softmax_bench/`
**Saved logs**: `pto-isa/verification/logs/bench_exu_softmax_case_{16,32,64}x128/`
**Reference**: Based on `csjlchen/pto-isa fa_a5_opt` fused softmax (`pto_macro_fa_softmax.hpp`)

---

## 1. Benchmark Design

All instructions run inside a **single `__VEC_SCOPE__`** (one VF), not separate high-level PTO ops.
The kernel computes row-wise softmax: `out_f16 = cvt( exp(scale*x - scale*rowmax(x)) )`.

### Instruction mix per loop iteration (processes 2 rows)

| Stage | Instructions | FU Group | EXQ |
|-------|-------------|----------|-----|
| Load 2 rows (deinterleaved) | `vlds DINTLV_B32` ×2 | LSU | — |
| Pairwise max | `vmax` ×2 | ADD | round-robin |
| Cross-lane reduce max | `vcmax` ×2 | **SLIDE** | **EXQ0 only** |
| Store row maxima | `vstus` ×2 | LSU | — |
| **mem_bar** | | | |
| Load broadcast max | `vlds BRC_B32` ×2 | LSU | — |
| Scale max | `vmuls` ×2 | MUL | round-robin |
| Load 2 rows (deinterleaved) | `vlds DINTLV_B32` ×2 | LSU | — |
| Scale all 4 halves | `vmuls` ×4 | MUL | round-robin |
| Fused exp-diff | `vexpdif` ×4 | **LNEXP** | round-robin |
| Pairwise add for sum | `vadd` ×2 | ADD | round-robin |
| Cross-lane reduce sum | `vcadd` ×2 | **SLIDE** | **EXQ0 only** |
| Store row sums | `vstus` ×2 | LSU | — |
| Convert f32→f16 | `vcvt` ×4 | ADD | round-robin |
| Merge even/odd halves | `vor` ×2 | ADD | round-robin |
| Store f16 result | `vsts NORM_B16` ×2 | LSU | — |

**~34 instructions per iteration**, exercising all 5 EXU sub-units in a single VF.

### Swept parameter: row count

| Case | Rows | Cols | Loop iters | Total EXU instrs |
|------|------|------|-----------|-------------------|
| 16×128 | 16 | 128 | 8 | 226 |
| 32×128 | 32 | 128 | 16 | 454 |
| 64×128 | 64 | 128 | 32 | 898 |

---

## 2. Round-Robin Allocation Validation

The logs confirm the per-FU round-robin described in [architecture/a5-vector-pipeline.md](../../architecture/a5-vector-pipeline.md):

### Instruction distribution (from `c_instr_exqN_fu_*` PMU counters)

| FU Group | EXQ0 | EXQ1 | Split | Notes |
|----------|:----:|:----:|:-----:|-------|
| ADD_CONV | 128 | 128 | 50/50 | `vmax`, `vadd`, `vcvt`, `vor` |
| MUL | 96 | 96 | 50/50 | `vmuls` (6 per iter × 32 iters / 2 queues) |
| LNEXP | 64 | 64 | 50/50 | `vexpdif` (4 per iter) |
| **SLIDE** | **128** | **0** | **100/0** | `vcmax` + `vcadd` (4 per iter, all EXQ0) |

*(Values from 64×128 run; 16× and 32× scale proportionally.)*

### Observed ISU_RECV flag pattern (from `rvec.ISU.dump`)

```
RV_VEXPDIF id=496 -> EXU1    ← LNEXP toggle starts EXU1
RV_VEXPDIF id=497 -> EXU0    ← flips
RV_VEXPDIF id=498 -> EXU1    ← flips
RV_VEXPDIF id=499 -> EXU0    ← flips
...
RV_VCMAX   id=109 -> EXU0    ← SLIDE always EXQ0
RV_VCMAX   id=112 -> EXU0
RV_VCADD   id=xxx -> EXU0    ← SLIDE always EXQ0
```

**Key finding:** SLIDE instructions do NOT perturb any other FU's toggle.
The LNEXP toggle and the ADD toggle and the MUL toggle each maintain their own state.

---

## 3. How EXU Execution Actually Works (Pipeline Anatomy)

Before analyzing bottlenecks, here's exactly what happens inside the EXU, traced from
real log entries of 4 consecutive `vexpdif` instructions (id=496–499 in the 64×128 run).

### 3.0a The lifecycle of an instruction

```
OOO (rename) → SHQ (wait for sources) → EXQ0 or EXQ1 (wait for sub-unit) → EXU (execute) → retire
```

**Concrete trace (vexpdif id=496, allocated to EXU1):**

| Tick | Stage | Log file | What happens |
|------|-------|----------|-------------|
| 2820 | SHQ `ISU_RECV` | `rvec.ISU.dump` | Instruction enters the **Shared Queue** (SHQ), tagged `EXU1`. Sources NOT ready yet → sits in SHQ. |
| 2875 | SHQ `ISU_ISSUE` | `rvec.ISU.dump` | Sources finally become ready (`src_rdy 2875`). Instruction moves from SHQ → EXQ1. **55 cycles spent waiting in SHQ.** |
| 2876 | EXQ1 `ISU_RECV` | `rvec.ISU.dump` | Arrives at EXQ1. Immediately blocked: `SRC_NOT_READY_VREG` (bypassed result not visible yet for 1 more cycle). |
| 2877 | EXQ1 `ISU_ISSUE` | `rvec.ISU.dump` | Wakeup → ready → issued from EXQ1 to the LNEXP sub-unit. |
| 2878 | EXU start | `rvec.EXU.dump` | **Execution begins** on EXU1's LNEXP pipeline. |
| 2895 | EXU retire | `rvec.EXU.dump` | Result written back. **Execution time = 2895 − 2878 = 17 cycles.** |

**Total time in pipeline: 2895 − 2820 = 75 cycles**, but only 17 are actual execution.
The other 58 cycles are **waiting** — mostly in SHQ for source operands.

### 3.0b What is "busy" time?

There are three different "busy" counters. They mean very different things:

| Counter | What it measures | For our 64×128 run (VF only) |
|---------|-----------------|------------------------------|
| `c_stat_exq0_busy` | Cycles where EXQ0 has **at least one instruction sitting in it** (waiting or executing). This is *queue occupancy*, not execution time. | 257 |
| `c_busy_exu0_fu_slide` | Cycles where the SLIDE sub-unit **pipeline is occupied** on EXU0. An instruction is actively being processed — this is the **throughput cost**, not latency. | 581 |
| `c_fly_exu0_fu_slide` | Total "in-flight" cycles = sum of (retire − start) for every SLIDE instruction on EXU0. This is the **latency cost** — how long each result takes to become available. | 2432 |

**The relationship:** `busy` ≤ `fly` always, because `busy` counts pipeline stages occupied (throughput), while `fly` counts total time the result is in-flight (latency). A `vexpdif` with throughput=4 and latency=18 contributes 4 to `busy` but 18 to `fly`.

### 3.0c Do different sub-units run in parallel on the SAME EXU?

**Yes, absolutely.** Proof from the logs:

```
[2899] EXU RV_VCADD  id=504  retire 2920  exu_id:0   ← SLIDE sub-unit, starts tick 2899
[2900] EXU RV_VADD   id=502  retire 2906  exu_id:0   ← ADD   sub-unit, starts tick 2900
```

VCADD (SLIDE) started executing on EXU0 at tick 2899 and won't retire until tick 2920.
Yet VADD (ADD) starts on **the same EXU0** just 1 cycle later at tick 2900 and retires at 2906.
They overlap for 6 cycles. This works because ADD and SLIDE are **independent sub-unit pipelines**
within the same EXU — like separate assembly lines in the same factory.

**What CAN'T overlap:** Two instructions on the **same sub-unit** on the same EXU. If `vcadd id=504`
is using the SLIDE pipeline on EXU0, then `vcadd id=507` must wait until the SLIDE pipeline
has room (throughput interval). This is the `VALU_THRPUT_CFLT` stall.

Here's a real example of that:
```
[2879] [EXQ0] WAKEUP_BLOCK RV_VEXPDIF id=499  REASON:VALU_THRPUT_CFLT
[2879] [EXQ1] WAKEUP_BLOCK RV_VEXPDIF id=498  REASON:VALU_THRPUT_CFLT
```
Both EXQ0 and EXQ1 have a `vexpdif` waiting, but the LNEXP sub-unit on each EXU is still busy
from the previous `vexpdif` (throughput = 4 cycles). They have to wait 2 more cycles before issuing.

### 3.0d Where do instructions wait? And for how long?

Instructions wait in **two queues**, not one:

**1. SHQ (Shared Queue) — depth 58:** This is where the instruction sits after renaming (OOO)
and before being dispatched to its assigned EXQ. It waits here for **source operands** to be ready.
This is the big wait — 55 cycles for our `vexpdif` example, because the vmuls producing the
source hadn't retired yet.

**2. EXQ (Execution Queue) — depth 13 per EXU:** After sources are ready, the instruction moves to
its assigned EXQ0 or EXQ1. Here it waits for:
- `SRC_NOT_READY_VREG` — source register bypass not yet visible (typically 1-2 cycles)
- `VALU_THRPUT_CFLT` — same sub-unit on this EXU is busy (throughput conflict)
- `VALU_RESC_CFLT` — sub-unit resource conflict
- `DST_PORT_LIMIT` — writeback port is occupied by another retiring instruction

Typical EXQ wait is 1–4 cycles. The SHQ wait is the dominant one.

### 3.0e Impact of the SLIDE→EXQ0 pinning on wait times

Because SLIDE instructions are pinned to EXQ0, EXQ0 sees more traffic:

| Metric | EXQ0 | EXQ1 |
|--------|:----:|:----:|
| Total ISU_ISSUE count | 936 | 548 |
| Queue empty cycles | 102 | **229** |
| `c_stat_exq0/1_used` (cumulative occupancy) | 1231 | 426 |

EXQ0's average occupancy = 1231/677 = **1.82 instructions** queued.
EXQ1's average occupancy = 426/677 = **0.63 instructions** queued.

So EXQ0 instructions do wait longer on average — not because of execution time, but because
the queue is ~3× more loaded. The extra wait is in the EXQ itself (before execution starts).
EXQ1 is often empty (229 of 677 cycles = 34%) — starving for work.

However, this doesn't mean EXQ0 instructions take longer to *execute*. Once an instruction
enters the EXU, its execution time is fixed by the sub-unit latency, regardless of queue depth.
A `vadd` takes 6 cycles whether it was queued for 0 or 50 cycles beforehand.

---

## 4. Bottleneck Analysis

### 4.1 What limits each case?

| Case | VEC busy | vreg_stall | SRC_VREG stalls | DST_PORT stalls | Dominant bottleneck |
|------|:--------:|:----------:|:---------------:|:---------------:|:-------------------:|
| 16×128 | 256 | 84 | 116 | 33 | Latency chains (SRC_NOT_READY_VREG) |
| 32×128 | 396 | 195 | 143 | 60 | Latency + register pressure |
| 64×128 | 677 | **419** | 196 | **132** | **Register pressure (phy_vreg_stall)** |

### 4.2 Scaling behavior

| Case | VEC busy | VEC/row | Scaling factor |
|------|:--------:|:-------:|:--------------:|
| 16×128 | 256 | 16.0 | 1.00× (baseline) |
| 32×128 | 396 | 12.4 | 1.55× |
| 64×128 | 677 | 10.6 | 2.64× |

Sub-linear scaling: going from 16→64 rows (4× data) only costs 2.64× VEC cycles.
The **per-row cost drops** from 16.0 to 10.6 cycles because the pipeline fills up — more instructions in-flight means better overlap.

### 4.3 The three bottleneck regimes

**1. Latency chains (dominant at 16×128)**

`SRC_NOT_READY_VREG` = 116 stall events. The `vexpdif` has 17-cycle EXU latency; the dependent `vadd` must wait until the result is available. With only 8 loop iterations, the hardware cannot hide this latency behind other work.

**2. Register pressure (dominant at 64×128)**

`c_cycle_phy_vreg_stall` = 419 cycles (out of 677 VEC busy). The VF has many live registers across the long `vexpdif` latency window. With 32 loop iterations, the OOO engine tries to keep many iterations in flight but runs out of the 68 physical vregs.

`vreg_used` (cumulative) rises from 11,320 → 20,631 → 39,781 across the three sizes.

**3. EXQ0 imbalance from SLIDE**

| Metric | EXQ0 | EXQ1 |
|--------|:----:|:----:|
| Total ISU_ISSUE (64×128) | 936 | 548 |
| EXQ empty cycles | 102 | **229** |
| c_exq0_busy | 257 | 224 |

EXQ1 is empty 2.2× more often than EXQ0, because SLIDE pins 128 instructions exclusively to EXQ0.
EXQ1 runs dry whenever the pipeline can't supply enough ADD/MUL/LNEXP instructions fast enough.

### 4.4 LNEXP throughput impact

`VALU_THRPUT_CFLT` stalls = 16 → 23 → 33 across sizes. These occur when two consecutive `vexpdif` (throughput = 4 cycles) are issued to the same EXQ with < 4 cycles gap. The round-robin helps — by alternating EXQ0/EXQ1, back-to-back `vexpdif` only block the same EXU every other instruction. Without round-robin, throughput conflicts would double.

`VALU_RESC_CFLT` = 8 → 14 → 35. These occur when a SLIDE instruction (EXQ0) overlaps with an LNEXP instruction (also queued to EXQ0 by the toggle). Since SLIDE is always EXQ0, half the LNEXP instructions compete with SLIDE for EXQ0 resources.

---

## 5. EXU Sub-Unit Interaction Model

Each EXU contains independent sub-unit pipelines that execute **in parallel**. The key
insight: `c_busy_exuN_fu_X` counts the cycles that sub-unit X's pipeline is occupied,
and these overlap freely within the same EXU.

From the `c_busy_exuN_fu_*` and `c_fly_exuN_fu_*` counters (64×128 run, VF only):

| Sub-Unit | EXU0 busy | EXU0 fly | EXU1 busy | EXU1 fly | Per-instr throughput | Per-instr latency |
|----------|:---------:|:--------:|:---------:|:--------:|:-------------------:|:-----------------:|
| ADD_CONV | 468 | 864 | 499 | 864 | ~3.7 cyc | ~6.8 cyc |
| MUL | 359 | 768 | 354 | 768 | ~5.6 cyc | ~12 cyc |
| LNEXP | 432 | 1,152 | 428 | 1,152 | ~6.8 cyc | ~18 cyc |
| SLIDE | **581** | **2,432** | **0** | **0** | ~4.5 cyc | ~19 cyc |
| MOV | 198 | 198 | 190 | 198 | ~1.5 cyc | ~1.5 cyc |
| **Total** | **2,038** | **5,414** | **1,471** | **2,982** | | |

**Critical numbers:**
- `c_stat_exq0_busy` = **257** cycles, but Sum(c_busy_exu0_fu_*) = **2,038**
- That means **2,038 / 257 = 7.9 sub-unit-pipeline-stages** are active per busy cycle on average
- The EXU is NOT a single-issue unit — it's a cluster of independent pipelines

**`busy` vs `fly`:** LNEXP busy=432 vs fly=1152 means each `vexpdif` occupies the LNEXP pipeline
for ~6.8 cycles (throughput) but its result isn't available for ~18 cycles (latency). A new
`vexpdif` can start every ~7 cycles, but dependent instructions must wait ~18 cycles.

**SLIDE imbalance:** 581 busy-cycles (28.5% of EXU0's total) and 2,432 fly-cycles are on EXU0 only.
EXU1 has zero SLIDE activity. This is the single biggest contributor to the EXQ imbalance.

---

## 6. Practical Takeaways

1. **Register pressure is the wall for large tiles.** At 64×128, `vreg_stall` accounts for 62% of VEC busy time. Solution: reduce tile rows or split into smaller VFs (but this adds VF overhead).

2. **LNEXP latency dominates small tiles.** At 16×128, the pipeline can't hide the 17-cycle `vexpdif` EXU latency (plus SHQ→EXQ pipeline overhead, total source-to-result ~55+ cycles in a congested pipeline). Solution: interleave independent work between `vexpdif` and its consumer (the fused softmax already does this with `vmuls` and `vlds` between `vexpdif` and `vadd`).

3. **SLIDE pins to EXQ0 — design around it.** Since `vcmax`, `vcadd`, `vdintlv` always go to EXQ0, schedule ADD/MUL/LNEXP instructions around them to keep EXQ1 fed. The round-robin helps automatically, but the mem_bar between Phase 1 and Phase 2 creates a bubble.

4. **Round-robin is per-FU, not global.** A burst of 4 `vexpdif` alternates EXU1→EXU0→EXU1→EXU0 within the LNEXP group, while a preceding burst of 4 `vmuls` alternates within the MUL group independently. The toggles don't interact.

5. **DST_PORT_LIMIT grows super-linearly with tile size** (33→60→132). This is the register writeback port conflict — more in-flight instructions means more instructions trying to write results simultaneously.

---

## 7. Tracing a Single Instruction's Full Lifecycle

To trace any instruction (e.g. `vexpdif id=496`) through the entire pipeline:

```bash
LOGDIR="pto-isa/verification/logs/bench_exu_softmax_case_64x128"
ID=496

# 1. SHQ arrival (shows EXQ tag, source physical regs)
grep "\\[SHQ\\] \\[ISU_RECV\\].*instr_id $ID " "$LOGDIR/core0.veccore0.rvec.ISU.dump"

# 2. SHQ issue (shows when sources became ready: src_rdy field)
grep "\\[SHQ\\] \\[ISU_ISSUE\\].*instr_id $ID " "$LOGDIR/core0.veccore0.rvec.ISU.dump"

# 3. EXQ stages (recv, wakeup/block reasons, issue, retire)
grep "\\[EXQ[01]\\].*instr_id $ID " "$LOGDIR/core0.veccore0.rvec.ISU.dump"

# 4. EXU execution (start tick = [PERF] timestamp, retire tick = retire field)
grep "instr_id $ID " "$LOGDIR/core0.veccore0.rvec.EXU.dump"

# 5. Stall reasons for this instruction
grep "id=$ID " "$LOGDIR/core0.veccore0.rvec.simd.isu.STALL.dump"
```

**Reading the output:**
- `SHQ ISU_RECV tick` → `SHQ ISU_ISSUE tick` = time waiting for sources (SHQ wait)
- `EXQ ISU_RECV tick` → `EXQ ISU_ISSUE tick` = time waiting in EXQ (sub-unit/bypass wait)
- `EXU [PERF] tick` → `retire tick` = actual execution time (fixed by instruction type)
- `WAKEUP_BLOCK REASON:X` = what specifically is blocking it in the EXQ

---

## 8. Reproduction

```bash
cd pto-isa-worktree

# Run one case
python3 tests/script/run_st.py -r sim -v a5 -t exu_softmax_bench \
  -g "EXUSoftmaxBench.case_64x128"

# Save logs
bash run_one_case.sh exu_softmax_bench "EXUSoftmaxBench.case_64x128" \
  bench_exu_softmax_case_64x128

# Key analysis commands
LOGDIR="pto-isa/verification/logs/bench_exu_softmax_case_64x128"

# Per-FU instruction counts
grep 'c_instr_exq[01]_fu_' "$LOGDIR/0.core0.veccore0.perf_pmu_per_vf.log"

# EXQ allocation sequence
grep -E '\[SHQ\] \[ISU_RECV\].*RV_VEXPDIF' "$LOGDIR/core0.veccore0.rvec.ISU.dump" \
  | sed -E 's/.*instr_name (\S+) instr_id (\S+).* (EXU[01]).*/\1 id=\2 -> \3/'

# Stall distribution
grep -oE 'r=[A-Z_0-9]+' "$LOGDIR/core0.veccore0.rvec.simd.isu.STALL.dump" \
  | sort | uniq -c | sort -rn

# Register pressure
grep 'c_cycle_phy_vreg_stall' "$LOGDIR/0.core0.veccore0.perf_pmu_per_vf.log"
```

---

## Cross-References

- [EXQ Round-Robin mechanism](../../architecture/a5-vector-pipeline.md) §1 "EXQ Allocation: Per-FU Round-Robin"
- [Instruction throughput/latency table](../../architecture/a5-vector-pipeline.md) §2.3
- [Performance prediction patterns](../prediction.md) Pattern D (SLIDE bottleneck)
- [FA softmax fusion case study](fa-softmax-fusion.md)
- [Log analysis guide](../log-analysis.md)
