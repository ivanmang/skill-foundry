# VLoop Steady-State Optimization Patterns (A5/A6 Vector Core)

> ⚠️ **A6 EXU model differs from A5.** The pipeline facts and cycle numbers in this doc were
> **validated on A5**. A6 (DavidV121, NPU_ARCH 9201) has **3 EXUs** (EXU0, EXU1, **EXU2=LNQ**),
> not 2: SLIDE and LNEXP instructions go to the dedicated **LNQ/EXU2** unit instead of
> EXQ0/EXQ1. See [a6-vector-pipeline.md](../architecture/a6-vector-pipeline.md) §3 and
> [a5-vs-a6.md](../architecture/a5-vs-a6.md) for the full diff; apply the A6 corrections from
> [a6-case-writing-notes.md](a6-case-writing-notes.md) when targeting A6.
>
> **Architecture (A5, validated below)**: A5 (NPU_ARCH 3101, Ascend910_9599), A6 (NPU_ARCH 9201,
> DavidV121). A5 AIV vector pipeline: EXQ0 (SLIDE/reduce, 1/cyc, no dual-issue) + EXQ1
> (ADD/MUL/LNEXP, 2/cyc dual-issue); LSU (2 loads/cyc, 1 store/cyc); ASU (auxiliary scalar,
> 1/cyc); 68 physical VREG / 32 architectural. **A6**: SLIDE+LNEXP → LNQ/EXU2 (separate),
> ADD_CONV/MUL/MOV → EXQ0⇄EXQ1 (same round-robin), UB 384 KB, ICache 8 KB/2-way.
> → [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) §1–§2 for the full A5 model.
> → [a6-vector-pipeline.md](../architecture/a6-vector-pipeline.md) §1–§5 for the full A6 model.
>
> **Scope**: Level-2 handwriting — `__VEC_SCOPE__` blocks with CCE intrinsics. The innermost
> loop is normally compiled to a hardware loop (`RV_VLOOPv2`); this doc is about making that
> loop's **steady state** optimal.

This document consolidates the steady-state loop-efficiency rules that decide *whether and
how* to unroll, split, fuse, peel, and manage registers inside a vloop. The rules were
previously fragmented across [kernel-writing-rules.md](kernel-writing-rules.md) (R4/R6/R7/R9),
[post-update-and-fusion-tradeoffs.md](post-update-and-fusion-tradeoffs.md) (§5–§9),
[vf-fusion-guide.md](vf-fusion-guide.md) (Steps 10–13), [predicate-patterns.md](predicate-patterns.md) §3,
and [reduce-patterns.md](reduce-patterns.md) §5, plus the measured microbenchmarks in the
`csjlchen/vf-opt` repo. **Every validated claim carries its source bench and SoC**; claims
without a measured source are flagged `TODO: validate on sim` and must not be asserted as fact.

**Conventions**: `validated (<bench>, <SoC>)` = a measurement backs this; `predicted (cost
model)` = derived from the validated bubble-weight/IPC model, not yet measured;
`TODO: validate` = proposed heuristic, no source yet.

---

## §0. Precondition — Coding Rules for a Hardware Loop

Before any of the optimizations below apply, the compiler must recognize the loop as a
hardware loop (`RV_VLOOPv2`). If it emits a *software* loop instead, the IFU hard-unroll
([a5-core.md](../architecture/a5-core.md) §0.6) is lost and the rest of this doc is moot.

These rules are consolidated from the devkit `VF循环优化.md` reference (mirrored in
`csjlchen/vf-opt/docs/`):

- **Loop variable is `uint16_t`, starts at 0, steps by +1.** Non-zero start or `step != 1`
  (e.g. `for (i = 2; i < N*3; i += 2)`) falls back to a software loop.
- **No control-flow jumps inside the loop body** — no `if`/`else`, no ternary `?:`, no
  `switch`, no `while`/`do-while`. Use `if constexpr` for compile-time selection, or a
  `for (uint16_t i = 0; i < hasTail; ++i)` 0-or-1-iteration hardware loop to replace a
  runtime `if (hasTail)` tail block. *Theory rule; `TODO: validate` the SW-vs-HW-loop cost.*
- **Don't mutate the loop bound mid-loop.** If you need an outer-loop counter as an inner
  bound, copy it to another register first.
- **Don't access struct/class members inside a VF.** Direct member access forces a
  stack→Tensor-register transfer that kills fusion and adds scalar traffic. Copy members
  into locals before the loop. *Theory rule; `TODO: validate`.*
- **Hoist loop-invariant scalar work** out of the loop. The measured analogue for the LSU
  case is the unaligned-copy hoist: hoisting `LoadUnAlignPre` before the loop and
  `StoreUnAlignPost` after it removes 14 LSU instructions and saves 14.3% of
  `vf_real_execute_time` — `validated (UnalignCopyOptKernel, Ascend950PR_9599)`; see §5.
- **A loop nest is one hardware loop per outer trip — flatten it when the inner trip count is small.**
  `for (row < Rows) { for (j < 2) { 6 ops } }` lowered to 128 two-trip hardware loops for 128×128 and cost
  957 SIMD cycles; one loop over `Rows × (Cols / 64)` windows with the address `it * 64` costs 671 (−29.9 %)
  with the same body. The sibling path whose nest the compiler had flattened was already at 660. Count the
  `RV_VLOOP` instructions of a run: one per hardware loop. `validated (pto-vmi quantKernel, plain case,
  Ascend950PR_9599 fast model, 2026-11-26)`.
- **Use the 4-level `CreateAddrReg` address pattern** for nested-strided loads instead of
  re-deriving offsets each iteration. For *unaligned* copies, prefer a `uint32_t` offset +
  post-update mode over `AddrReg` (hand-rolled `AddrReg` defeats compiler pattern matching).
  *Theory rule; `TODO: validate`.*

The `for(uint16_t i=0; i<hasTail; ++i)` trick is this doc's tail-block primitive; the
predicate-based version (§6) is preferred when masking is needed.

---

## §1. Resource Budget of a VLoop Body

A loop body consumes a fixed set of resources. Knowing the budget tells you which
optimization is even possible.

| Resource | Capacity | Notes / source |
|----------|----------|----------------|
| EXQ0 (SLIDE/reduce) | 1 instr/cyc, no dual-issue | `vcmax`/`vcgmax`/`vdintlv`/`vintlv` — the compute-bound bottleneck ([a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) §1.4) |
| EXQ1 (ADD/MUL/LNEXP) | 2 instrs/cyc, dual-issue | `vadd`/`vmax`/`vmul`/`vcvt`/`vexp` round-robin EXQ0⇄EXQ1 |
| LSU | 2 loads/cyc, **1 store/cyc**, lat 9 | stores are usually the memory-side bottleneck |
| ASU (auxiliary scalar) | 1 instr/cyc, lat 1, **own IDU dispatch slot** | does NOT ride the EXQ0/EXQ1 dual-issue path — see §7 |
| Execution queue depth | **64 instructions** | `validated (DualIssueUnrollKernel, Ascend950PR_9599)` |
| EXQ depth | 13 per queue | [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) §1.2 |
| RegTensor per VF | **32 (live at once)** | exceeding forces compiler spill + sync; `vf-opt/docs/指令双发优化.md` |
| MaskReg per VF | 8 | over 8 ⇒ perf degradation |
| AddrReg per VF | 8 | over 8 ⇒ perf degradation |
| UnalignReg (load/store) | 4 each | over 4 ⇒ **compile failure** |
| Physical VREG (rename pool) | 68 (for 32 architected) | `vreg_avail==0` ⇒ `c_cycle_phy_vreg_stall`; §8 |

**Note on the three register numbers.** The "32" above is the live-at-once cap per VF the
compiler respects. The practical threshold at which rename stalls start to dominate is ~40
live vector registers ([vf-fusion-guide.md](vf-fusion-guide.md) §6). The 68 is the physical
rename pool. These are three different measurements — do not conflate them.

**Canonical cost model** (validated for convert kernels; reused throughout this doc):
bubble weights on the critical path are **store 5.5 cyc, load 4.5 cyc, SLIDE 1.0 cyc,
ADD/MUL 0.5 cyc** — *a store is 11× more expensive than a `vor`* —
`validated (tconvert_bench, A5 sim)`, [convert-patterns.md](convert-patterns.md) Part II.
Per-output-VL EXU cost:

```
EXU_cyc = ceil(SLIDE_count) + ceil((ADD_count + MUL_count) / 2)
per_iter = max(EXU_cyc, ST_count × 5.5)   when ST_count > 2   (R9 correction)
```

For dependent chains, the EXU bypass/forwarding network lets a consumer issue **2 cycles**
after the producer, not the full retire latency (`validated (treduce_bench, A5 sim)`,
[reduce-patterns.md](reduce-patterns.md) §5).

---

## §2. When Does Unrolling Help? (Pattern #1)

> **Rule of thumb** (consolidated from R4/R6, post-update §9, vf-fusion Steps 10–13):
> Unrolling helps **iff** the EXU is underutilized **and** loop time is set by a dependency
> chain — not by EXU or LSU throughput. When the bottleneck is store-throughput or memory,
> unroll cannot help.

### When to unroll (the decision inputs)

`validated (TADD analysis, prediction.md §10.2)`: unroll when both hold —

- `c_exq{0,1}_empty` is high (TADD: EXQs idle 85% of the time), and
- `c_cycle_shq_ex_src_bound_by_ld` is high (TADD: 256/435 busy cycles were LD-bound).

In this regime, unrolling exposes independent instructions so the OOO engine can dual-issue
across iterations. The canonical case: a `VLD→VADD` dependency chain leaves the EXU idle
while waiting on load data; processing 2 rows in parallel hides the dependency
(`prediction.md §10.2`).

### vf-opt validated refinements

- **2× unroll usually saturates EXU dual-issue.** On `y=(x+2)*x` (4096 fp32), 2× unroll
  raises the EXU dual-issue ratio 63.3%→**98.5%** and IPC 1.63→**1.98** (99% of the
  theoretical max 2.0), saving 3.0% of `vf_real_execute_time`. 4× unroll is **no better**
  (same 98.5% / IPC 1.98 / 934 ticks) — 2 independent chains already fill EXQ0 and EXQ1.
  `validated (DualIssueOptKernel, Ascend950PR_9599)`.
- **4× (or deeper) only helps when the chain is deep.** On a 68-instruction dependency
  chain (the chain fills the entire 64-instruction execution queue, blocking iteration
  overlap), 4-way manual unroll raises IPC 1.16→**2.00** and saves **37.2%** (1.59×
  speedup). The gain is **pure ILP** — total instruction count is unchanged.
  `validated (DualIssueUnrollKernel, Ascend950PR_9599)`.
- **Use the smallest unroll that saturates.** 2× uses 6 vregs vs 12 for 4×; the extra
  register headroom matters for complex kernels. Increase to 4× only if (a) load
  throughput is the confirmed bottleneck (not store or compute) and (b) registers allow
  (≤32 RegTensor total).

### When unroll does NOT help, or hurts

- **Store-bound:** the store unit is hard-capped at 1 store/cyc (R9). No EXU instruction
  choice helps; the levers are double-buffering and reducing store count (merge PART
  channels with `vor` before one `NORM`/`PK` store — R9). `validated (R9, tconvert_bench)`.
- **Register-capped:** each live VL + accumulator costs registers; 4-wide is a common sweet
  spot, 8 risks spill (R4). Once `c_cycle_phy_vreg_stall` exceeds ~60–70% of the VF, further
  unroll trades issue pressure for worse rename pressure
  (`vf-fusion-guide.md` Step 10). **Stop increasing** when `c_cycle_phy_vreg_stall` > 30%
  of VF cycles or E2E ticks stop improving (`vf-fusion-guide.md` Step 13).
- **I-cache pressure:** if `icache_miss > 0` appears, the fused body is too large for the
  16 KB ICache — reduce the unroll factor or split into smaller VFs
  ([log-analysis.md](../performance/log-analysis.md)).

### Methodology: sweep E2E, never VF-local

For each candidate U ∈ {1, 2, 4, 8, 16}: build, run, capture in-VF and **whole-program**
ticks; pick the U that minimizes **E2E** ticks. A larger unroll typically shaves 10–30 in-VF
cycles but shifts downstream events (MTE3 publish, cube wake, inter-tile sync) by tens to
hundreds of cycles, regressing the whole program even when the VF "won"
(`vf-fusion-guide.md` Step 9; FA4-FP16 softmax iter1→iter2 regressed +200 ticks this way).

> **Hardware-loop hard-unroll ≠ software unrolling.** `RV_VLOOPv2` replays the same
> `instr_num` body N times from an internal IFU buffer ([a5-core.md](../architecture/a5-core.md)
> §0.6). *Software unrolling* widens `instr_num` so more independent instructions are
> visible to dual-issue within one body — these are distinct mechanisms; the rules above are
> about software unrolling.

→ Cross-ref: R4, R6; [post-update-and-fusion-tradeoffs.md](post-update-and-fusion-tradeoffs.md) §9;
[vf-fusion-guide.md](vf-fusion-guide.md) Steps 10, 13.

---

## §3. Choosing the Unroll *Technique* (Pattern #6)

When you decide to unroll (§2), *how* you unroll matters as much as *whether*. The decision
space has multiple axes, each tied to an existing instruction/distribution-mode menu. This
section reuses the **dependency-depth framework** from [convert-patterns.md](convert-patterns.md)
Part II (the bubble-weight table in §1, the `EXU_cyc` formula).

### Axes to sweep

1. **Unroll order** — interleave the bodies (`vld+vadd+vld+vadd+...`) so producer/consumer
   of adjacent iterations alternate, vs group them (`2×vld → 2×vadd → ...`). Interleaving
   shortens the per-iteration critical path when loads are the long-latency producer.
2. **Load dist mode** — `NORM` (1 VL/load) vs `DINTLV_BX`/`BDINTLV` (2 VL/load, deinterleave
   done on the LSU, free of EXQ0 cost — [load-dist-modes.md](load-dist-modes.md)). A 2-dst
   load mode halves the load-instruction count for a given data volume.
3. **Store dist mode** — `NORM` vs `INTLV`/`PK` ([store-dist-modes.md](store-dist-modes.md)
   duality table). Choose the store that matches the VREG layout you want to keep.
4. **vcvt channel mode** — PART-held (`PART_P0..P3`) vs natural byte order. The strongest
   existing precedent: switching load dist mode from `DINTLV_B16` to `DINTLV_B32`
   orientation (E1→E2 in convert-patterns Part II) **eliminated 128 `vintlv` SLIDE ops**.
5. **VREG lane layout via dintlv-load** — use the LSU `DINTLV_BX` load to set the lane
   layout for free instead of issuing a SLIDE `vdintlv` instruction
   ([intlv-dintlv-patterns.md](intlv-dintlv-patterns.md) §3: "Prefer DINTLV load when the
   data is coming from UB anyway — it avoids occupying the SLIDE sub-unit").

### Worked generic example — `vld + vadd + 2·vcvt + vst`

Candidates A and B below are **validated (CAmodel, Ascend950PR_9599)** by the
`UnrollTechniqueSweepKernel` microbench (`csjlchen/vf-opt`); C and D remain `predicted`.

| candidate (U=2) | ld mode | vcvt mode | st mode | measured / predicted |
|---|---|---|---|---|
| A: grouped, 2×NORM | `NORM` ×2 | EVEN/ODD + `vor` | `NORM_B16` ×1 | **validated**: 256 loads, `vf_real_execute_time` 396 cyc, IPC 1.89, `phy_vreg_stall` 316 |
| B: 1×DINTLV (R3 win) | `DINTLV_B32` ×1 | even/odd from deinterleaved lanes | `NORM_B16` ×1 | **validated**: **128 loads (halved)**, vf 396 cyc (tie — EXU-bound), `phy_vreg_stall` 159 (halved) |
| C: PART-held, 2×NORM | `NORM` ×2 | `PART_P0`/`PART_P1` + `vor` | `PK_B16` ×1 | `predicted`: ceil(...) ≈ 2 EXU_cyc, 1 store |
| D: ⚠ FORBIDDEN | any | `PART_P0` | `PK4_B32` ×2 | **violates R9** — never ≥2 `PK4_B32`/loop |

**Measured lesson (A vs B):** DINTLV (R3) **halves the load count and halves register-rename
pressure for free** (zero EXU cost) — but in this kernel it does **not** move
`vf_real_execute_time` (396 cyc tie), because the kernel is **EXU-throughput-bound** (IPC 1.89,
loads hidden behind compute). The DINTLV win converts to cycles only when the kernel is
load-bound, register-bound, or when DINTLV-load replaces a `vdintlv` SLIDE instruction
(freeing an EXQ0 slot). **Actionable rule: apply R3 (DINTLV over 2×NORM) always — it is never
more expensive — but expect the cycle win only for load/register/SLIDE-bound regimes. Check
the roofline first (R6).** Full numbers in
[`csjlchen/vf-opt/UnrollTechniqueSweepKernel/performance_comparison.md`](../../csjlchen/vf-opt/UnrollTechniqueSweepKernel/performance_comparison.md).

The hard constraint carried in verbatim from R9: **never emit ≥2 `PK4_B32` stores per loop
iteration** — merge PART channels in registers (`vor`) before a single store.

→ Cross-ref: R3, R6, R9; [convert-patterns.md](convert-patterns.md) Part II (validated store matrix);
[load-dist-modes.md](load-dist-modes.md), [store-dist-modes.md](store-dist-modes.md);
[intlv-dintlv-patterns.md](intlv-dintlv-patterns.md) §3–§4.

---

## §4. VF / VLOOP Split-and-Fusion (the critical structural decision)

> **The frame.** VF/VLOOP split-and-fusion is **one design axis with two directions and a
> three-level hierarchy**. For each adjacent operation pair, choose the **lowest level that
> does not trip a stop-condition**:
> 1. **Loop-fuse** into one VLOOP body (intermediate stays in register).
> 2. **VF-fuse**: separate VLOOPs in one `__VEC_SCOPE__`, connected by `mem_bar(VST_VLD)`
>    (intermediate spills to UB between passes).
> 3. **Separate VFs** (multiple `__VEC_SCOPE__` blocks; pay ~32 ticks VF-launch each).
>
> **Fusion** collapses work down the hierarchy (fewer VFs → fewer VLOOPs → one fused loop
> body) to kill VF-launch and UB-roundtrip overhead. **Split** pushes work up the hierarchy
> (more VLOOPs within a VF, occasionally unroll) to break dependency chains, relieve
> register/AGS pressure, and restore dual-issue. Decide **per adjacent op-pair**, measured **E2E**.

This was previously scattered across [vf-fusion-guide.md](vf-fusion-guide.md) §1/§6,
[post-update-and-fusion-tradeoffs.md](post-update-and-fusion-tradeoffs.md) §3, and the
devkit `VF融合优化.md` / `指令双发优化.md`. The two measured templates are
`VfFusionOptKernel` (the fusion direction) and `VfLoopSplitKernel` (the split direction).

### 4a. Anatomy and nesting

- **One `__VEC_SCOPE__` = one VF** ([vf-kernel-guide.md](vf-kernel-guide.md) "Anatomy";
  [a5-core.md](../architecture/a5-core.md) §0.2). A VF has ~30–50 cycles of entry/exit
  overhead (TDE dispatch + SREG copy + IFU prefetch + pipeline drain).
- A VF may contain **up to 4 nested hardware loops**, plus serial loops and non-loop
  vector/scalar ops (devkit `VF循环优化.md`). Only the innermost layer is hard-unrolled by
  the IFU.
- Two passes inside one VF that share data are connected by `mem_bar(VST_VLD)` (a
  store→load fence), **not** by `set_flag/wait_flag` (those are cross-pipe/cross-VF).

### 4b. Fusion drivers — when collapsing down the hierarchy wins

- **Kill VF-launch overhead.** Each eliminated VF launch saves ~32 ticks. On
  `y=(1/x)+1` (1024 fp32), going from 2 `__VEC_SCOPE__` to 1 saved **24.4%** of
  `vf_real_execute_time` (131→99 ticks). `validated (VfFusionOptKernel, Ascend950PR_9599)`.
- **Kill redundant UB roundtrips.** Unfused softmax (5 tile macros → 5 VFs) reads/writes
  ~640 KB through UB; fused (1 `__VEC_SCOPE__`) reads/writes ~128 KB — **66% fewer SIMD
  cycles, 69–74% less UB traffic**. `validated (fa-softmax-fusion, A5 sim)`.
- **Deep fusion (one fused loop, register-resident intermediate) helps most when
  memory-bound.** On the compute-bound `y=(1/x)+1` kernel, deep fusion saved only **1 tick**
  beyond shallow (the LSU traffic was already hidden behind VDIV latency); on a memory-bound
  Add/Mul kernel the saving would be larger. `validated (VfFusionOptKernel)`.

### 4c. Split drivers — when pushing up the hierarchy wins

- **Break a deep dependency chain.** Splitting a single loop with an 8-instruction serial
  chain into two loops (5+4-instr chains, intermediate roundtripped through UB) raised the
  EXU dual-issue ratio 75.8%→**90.7%** and saved **5.9%** of `vf_real_execute_time`, **even
  though** it added 32 extra loads + 32 extra stores for the UB roundtrip. The −10 EXU issue
  ticks beat the +64 LSU ops. `validated (VfLoopSplitKernel, Ascend950PR_9599)`.
- **Get back under the register caps.** If fusing would push live RegTensor > 32 / MaskReg
  > 8 / AddrReg > 8 / UnalignReg > 4 (§1), the compiler inserts spill + sync; splitting the
  loop is the relief valve. Practical heuristic: if fusing would push live vector registers
  past ~40, split into separate VLOOPs in one VF ([vf-fusion-guide.md](vf-fusion-guide.md) §6).
- **Kill an AGS RAW chain.** Chained `POST_UPDATE` on the same pointer serializes on the
  scalar pointer at the AGS. The fix is one independent pointer per unrolled lane — a
  *split* within an otherwise-fused loop. `validated (post-update §5; FA4-FP16 softmax
  iter1/iter2, A5 sim)`.

### 4d. The per-op-pair decision (MANDATORY before writing)

For each adjacent op pair, ask ([vf-fusion-guide.md](vf-fusion-guide.md) §6 four-question
table):

| Question | If YES → |
|----------|----------|
| Does Pass 2 need a *data-dependent summary* (max/sum) from Pass 1? | **Cannot loop-fuse.** 2-pass with `mem_bar(VST_VLD)`; summary stored and reloaded. |
| Would fusing push live registers past ~32–40? | **VF-fuse only** (separate VLOOPs, intermediate in UB), or split. |
| Is the intermediate's store+reload cheap vs keeping it live? | Loop-fuse wins. |
| Is the dependency chain so deep (≈ execution-queue depth, 64) that OOO can't overlap iterations? | **Split** the loop to shorten the chain, accepting the UB roundtrip. |

### 4e. Compiler fusion model (three stages)

The compiler's own fusion pass (devkit `VF融合优化.md`) runs in order: (1) **shallow** —
merge VFs, harden outer software loops to hardware loops; (2) **deep** — fuse inner hardware
loops, drop redundant Load/Store, reuse registers; (3) **auto-sync** — insert only necessary
syncs, delete redundant ones, free OOO capacity. A hand-written `__VEC_SCOPE__` with
`POST_UPDATE` takes manual control of (1)/(2) and prevents auto-fusion of neighboring PTO
macros — the correct tradeoff for complex kernels
([post-update-and-fusion-tradeoffs.md](post-update-and-fusion-tradeoffs.md) §3).

**Fusion's negative-gain stop conditions** (devkit `VF融合优化.md`): fusion is **rejected**
when (a) registers exceed limits, forcing UB writeback; (b) too many dependent instructions
in the loop lower the dual-issue rate, cause queue eviction, and lower I-cache hit rate.
These are the same factors as §4c, viewed from the compiler's side.

### 4f. E2E, not VF-local

A common failure: a deeper fusion shrinks the VF window by a few percent while shifting
downstream events (MTE3 publish, cube wake, inter-tile sync) by tens to hundreds of cycles,
regressing the whole program even though the VF "won" (FA4-FP16 softmax iter1→iter2,
+200 ticks). **Always measure E2E** ([vf-fusion-guide.md](vf-fusion-guide.md) Step 9).

→ Cross-ref: R10; [vf-fusion-guide.md](vf-fusion-guide.md) §6 (full softmax walkthroughs);
[post-update-and-fusion-tradeoffs.md](post-update-and-fusion-tradeoffs.md) §3, §5.

---

## §5. Peel Iteration 0 Instead of `vbr(0)`-Init (Pattern #2)

In a reduce (`vmax`/`vadd`) loop, do not initialize the accumulator with `vbr(acc, 0)` (or
`-Inf`) and then run the reduce against that zero from iteration 0. Instead **peel iteration
0**: load `src[0]` directly into the accumulator, then loop from iteration 1.

```cpp
// Anti-pattern
vbr(v_max, 0xFF800000);          // -Inf, costs 1 MOV instr (thpt 1, lat 5)
for (uint16_t i = 0; i < N; ++i) {
    vlds(v_x, src + i*VL, ...);
    vmax(v_max, v_max, v_x, preg);   // iter 0 computes max(-Inf, x) — dead work
}

// Correct pattern — peel iter 0
vlds(v_max, src + 0*VL, ...);    // accumulator seeded with first real element
for (uint16_t i = 1; i < N; ++i) {
    vlds(v_x, src + i*VL, ...);
    vmax(v_max, v_max, v_x, preg);
}
```

This is **always strictly cheaper** for N ≥ 2: it removes the `vbr`/`vdups` instruction
(`validated`: vbr/vdups(scalar) are MOV sub-unit, thpt 1, lat 5/3 —
[broadcast-duplicate-patterns.md](broadcast-duplicate-patterns.md)) and the dead
`max(0,x)`/`max(-Inf,x)` of the first iteration. For an 8-way unroll it saved 16 cycles of
overhead (8 vbr + 8 dead vmax) in FA4-FP16 softmax Phase 1
(`validated (post-update §7, A5 sim)`).

**Silent correctness bug it also fixes:** for `vmax` with a `0` init, any input containing a
negative entry gives `max(0, x) ≠ x`, producing a wrong result if the true row-max is
negative. Peeling iter 0 makes the result correct by construction.

→ Cross-ref: [post-update-and-fusion-tradeoffs.md](post-update-and-fusion-tradeoffs.md) §7
(full treatment); [vf-fusion-guide.md](vf-fusion-guide.md) Step 12b.
**Validated (CAmodel, Ascend950PR_9599)** by `PeelIter0Kernel` (`csjlchen/vf-opt`): on a
16384-element row reduce-max, peel-iter-0 saved **2 cycles** (576→574 `vf_real_execute_time`)
by removing the `RV_VBR` + the dead iter-0 `RV_VMAX` — small here because the loop is a
latency-bound `vmax` chain (IPC 1.0); the savings scale with the unroll factor (K `vbr`+K dead
`vmax` removed for a K-way unroll). Full report:
[`csjlchen/vf-opt/PeelIter0Kernel/performance_comparison.md`](../../csjlchen/vf-opt/PeelIter0Kernel/performance_comparison.md).

---

## §6. Main Loop + Tail Split with a Static Predicate (Pattern #3)

Process a full-VL main loop with a **single static predicate** set once before the loop, and
handle the partial-VL remainder in a **separate tail loop** (≤1 iteration) that uses one
**dynamic** predicate. For the full-VL run, do not use `plt` at all — use one static
`pset(PAT_ALL)`.

> **R13 (non-negotiable):** `plt_bX(scalar, POST_UPDATE)` auto-decrements `scalar` by
> `VL_elems` in the same instruction. **Never** keep a parallel host-side counter
> (`remaining -= thisElems; thisElems = min(remaining, VL_elems)`) and feed it back into
> `plt`/`CreatePredicate` each iteration. Issuing `plt` per iteration when the active-lane
> count genuinely changes is correct; the bug is the *extra scalar bookkeeping* that
> duplicates the `POST_UPDATE` decrement. For a run of full-VL iterations there is no
> countdown at all — use a static `pset`.

```cpp
// Anti-pattern (R13 violation) — manual count tracking fed back into plt each iter
uint32_t remaining = total;
for (uint16_t i = 0; i < iters; ++i) {
    uint32_t thisElems = (remaining >= VL_elems) ? VL_elems : remaining;  // SCALAR: compare+min
    MaskReg p = CreatePredicate<T>(thisElems);                            // plt (fine) BUT fed a
                                                                          //  recomputed scalar (R13 bug)
    vcvt(..., p);
    remaining -= thisElems;                                               // SCALAR: duplicates POST_UPDATE
}

// Correct pattern — static main loop + single dynamic-predicate tail
MaskReg p_full = PSetWithType<T>(PAT_ALL);      // static, set once; full-VL iters need no plt
uint16_t fullIters = total / VL_elems;
for (uint16_t i = 0; i < fullIters; ++i) { /* use p_full */ }
uint16_t tailElems = total % VL_elems;
for (uint16_t t = 0; t < (tailElems > 0); ++t) {
    MaskReg p_tail = CreatePredicate<T>(tailElems);  // dynamic, ONCE; plt's POST_UPDATE owns it
    /* tail body */
}
```

**Why static for the main loop:** a static `pset`/`PAT_ALL` is generated once before the
loop (0 per-iteration cost). A dynamic `plt` in the main loop is doubly wasteful: the `plt`
itself (fine in isolation) is unnecessary for full-VL iterations, *and* the moment it is
paired with manual counter bookkeeping it piles scalar instructions (compare, subtract,
branch) onto the ASU port — each on its own non-dual-issue slot (R12).
`validated (fa-softmax-fusion, A5 sim)`: the unfused softmax paid **165 scalar instructions
per VF** (4,730 SU instructions total) and **132 cycles of `idu_ports_stall.asu`**; the
fused version using a static predicate for the main loop dropped this to **8 scalar/VF**
(95% reduction) and **4 cycles ASU** (97% reduction).

The `for (t = 0; t < (tailElems > 0); ++t)` form (not `if (tailElems)`) keeps the tail a
0-or-1 hardware loop (§0), so no branch disrupts the pipeline.

→ Cross-ref: R7, **R13**; [predicate-patterns.md](predicate-patterns.md) §3 (PLT + POST_UPDATE
counter semantics, canonical GOOD/BAD block); [reduce-patterns.md](reduce-patterns.md) §5
"Tail handling".
**Validated (CAmodel, Ascend950PR_9599)** by `StaticPregTailKernel` (`csjlchen/vf-opt`): on a
16424-element `y=x+1` (256 full VLs + 40-elem tail), the static-predicate-main + single-
dynamic-predicate-tail pattern is **2.29× faster** than the R13 antipattern (manual count
tracking fed back into a per-iter `plt`): `vf_real_execute_time` **1079→471 cyc**, `RV_PLT`
count **257→1**. Full report:
[`csjlchen/vf-opt/StaticPregTailKernel/performance_comparison.md`](../../csjlchen/vf-opt/StaticPregTailKernel/performance_comparison.md).

---

## §7. ASU / Scalar Pressure in Vloops (Pattern #5)

> ⚠ **Nuanced rule, not a blanket prohibition.** The ASU is a small scalar unit *inside* the
> vector core, distinct from the main scalar unit (SU) that orchestrates MTE/VF launches. It
> handles per-VF scalar work: address updates (`SADD`/`SMOV`), loop-index updates, flag ops.
> It dispatches at **1 instr/cyc, latency 1**, consumes **1 IDU dispatch slot** per scalar
> instruction, and — critically — **does not ride the EXQ0/EXQ1 dual-issue path**. So scalar
> instructions cannot overlap *each other* the way ADD/MUL pairs do. `validated
> (a5-vector-pipeline.md §1.2)`.

**Harmless — keep them.** Ordinary per-iteration address/index updates are fully hidden
under vector compute. The canonical TADD hardware-loop body contains `RV_SMOV` + `RV_SNOP`
per iteration and pays nothing for them (`validated (prediction.md §10.2)`). The stated
rule: *"the ASU becomes a bottleneck only if the loop body has many scalar instructions
relative to VEC"* (`prediction.md §10.4`).

**Pathological — eliminate them.** The three patterns that make scalar density hurt, each
with a quoted PMU signature:

1. **AGS RAW from chained `POST_UPDATE` on the same pointer** — `c_cycle_idu_not_disp.vec_stall`
   and `idu_ports_stall.asu` rise to hundreds of cycles, while LSU busy% stays *low*. Fix:
   one independent pointer per unrolled lane (§4c). `validated (post-update §5)`.
2. **Per-iteration `plt` counter management** — 165 scalar/VF, 132 cyc `idu_ports_stall.asu`
   in unfused softmax. Fix: static predicate for the main loop (§6). `validated
> (fa-softmax-fusion)`.
3. **Scalar `if`/branch inside `__VEC_SCOPE__`** — `fe_bound` + `idu_ports_stall.asu`, plus
   unpredictable spill/register allocation. Fix: unroll so every iteration touches every
   stream (no round-robin via `if`). `validated (post-update §8)`.

**Distilled rule:** *minimize scalar density; hoist predicate setup out of the loop and use
one-pointer-per-lane so the only per-iteration scalars are the hidden address/index updates
that overlap with VEC.*

→ Cross-ref: R12; [post-update-and-fusion-tradeoffs.md](post-update-and-fusion-tradeoffs.md)
§5, §8; [predicate-patterns.md](predicate-patterns.md) §3; [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) §1.2.

---

## §8. Register-Spill Reduction While Keeping the Optimal Result (Pattern #7)

### Detection (all `validated`)

- `c_cycle_phy_vreg_stall > 500` cycles → register-pressure problem
  ([log-analysis.md](../performance/log-analysis.md)).
- `PHY_VREG_EXHAUST` ISU stalls → no physical VREG available for renaming; reduce live
  registers or split the loop body.
- `vreg_avail == 0` in the OOO dump (starts at 68, decreases as instructions allocate).
- `DST_PORT_LIMIT` (only 1 VREG write port in dual-issue mode).
- Case study: TMOV_ZZ with 16+ live VREGs → 105 cycles `phy_vreg_stall`
  (`prediction.md §10.3`).
- Predicate analogue: `PREG_EXHAUST` / `preg_avail == 0` (32 physical PREG).

### Validated mitigations

- **Reduce unroll factor / split the loop body** so fewer registers are live per iteration
  (`prediction.md §10.3`; `vf-fusion-guide.md` Step 10). This is the default first move.
- **Boolean algebra + governing mask to cut MaskReg.** Applying De Morgan (`!(a&&b)` →
  `!a||!b`) and the governing-mask trick (use one compare's result as the input mask of the
  next) dropped MaskReg 5→4, removed 3 instructions, and saved 2.7% of `vf_real_execute_time`.
  `validated (RegPressureOptKernel, Ascend950PR_9599)`.
- **Respect the hard caps** (§1): RegTensor 32 / MaskReg 8 / AddrReg 8 / UnalignReg 4. Over
  the first three degrades performance; over UnalignReg fails to compile.

### Candidate techniques (each `TODO: validate on sim`)

- **Shorten register lifetime** by consuming results sooner — reorder producer→consumer
  distance to free the rename slot earlier (tied to the `SRC_NOT_READY_VREG` reorder guidance
  in [log-analysis.md](../performance/log-analysis.md)).
- **Re-materialize cheap constants** via `vbr` instead of keeping them live across a long gap.
- **`vor`-merge PART channels before the store** to free vregs earlier (reuses R9: merge in
  registers, not in memory).
- **Strategic UB round-trip** for values live across a long gap — accept one spill/reload to
  free several registers for the hot path (the `VfLoopSplitKernel` tradeoff in §4c is the
  validated precedent: +64 LSU ops bought −10 EXU issue ticks).
- **Predicate reuse** to stay under the 32-PREG rename pool.

→ Cross-ref: R4; [reduce-patterns.md](reduce-patterns.md) §5 A0-2/A1-5;
[vf-fusion-guide.md](vf-fusion-guide.md) Steps 10, 13; [log-analysis.md](../performance/log-analysis.md).

---

## §9. Putting It Together — Steady-State VLoop Checklist

1. **Satisfy the hardware-loop preconditions** (§0) — else nothing else applies. Then count the `RV_VLOOP`
   instructions of the run: a nest of short inner loops is one hardware loop per outer trip — flatten it (§0).
2. **Identify the bottleneck** (R6): is the kernel EXU-bound (and which sub-unit?),
   load-bound, store-bound, or register-bound? Read `c_exq{0,1}_empty`,
   `c_cycle_shq_ex_src_bound_by_ld`, `c_cycle_phy_vreg_stall`, LSU busy%, store issue span.
3. **Decide VF/VLOOP split-or-fuse per adjacent op-pair** (§4 / R10): pick the lowest level
   that doesn't trip a stop-condition. Measure E2E.
4. **Decide unroll** (§2 / R11): unroll only if EXU-underutilized-and-dep-chain-bound; start
   with 2× (usually saturates EXU dual-issue); stop when `phy_vreg_stall` > 30% of VF or E2E
   stops improving. Choose the *technique* (§3) — ld/st dist modes, vcvt mode, lane layout.
5. **Peel iteration 0** for any reduce accumulator (§5) — never `vbr(0)`-init.
6. **Static predicate main loop + dynamic-predicate tail** (§6 / R7 / **R13**) — no per-iter
   `plt` in the full-VL run, no manual counter bookkeeping (let `plt`'s `POST_UPDATE` own the
   decrement), no runtime `if`.
7. **Check spill** (§8): if `c_cycle_phy_vreg_stall > 500` or `PHY_VREG_EXHAUST`, reduce
   unroll / split the body / apply a §8 technique. **Minimize scalar density** (§7 / R12)
   throughout.

---

## Related Documents

→ [kernel-writing-rules.md](kernel-writing-rules.md) — R1, R4, R6, R7, R9 and the new R10–R13
→ [post-update-and-fusion-tradeoffs.md](post-update-and-fusion-tradeoffs.md) — §3 (fusion tradeoff), §5 (AGS RAW), §6 (static pregs), §7 (peel iter 0), §8 (no `if`), §9 (unroll sweet-spot)
→ [vf-fusion-guide.md](vf-fusion-guide.md) — §6 (loop-fuse vs VF-fuse analysis), Steps 9–13 (E2E, unroll, peel)
→ [predicate-patterns.md](predicate-patterns.md) — §3 (static main + dynamic tail, PLT cost)
→ [reduce-patterns.md](reduce-patterns.md) — §5 (tail handling, 4-way accumulator fold, spill)
→ [convert-patterns.md](convert-patterns.md) — Part II (dependency-depth framework, bubble weights, D-leaf store matrix)
→ [intlv-dintlv-patterns.md](intlv-dintlv-patterns.md) — §3 (DINTLV load vs `vdintlv` instruction), §4 (zero-SLIDE pipeline)
→ [load-dist-modes.md](load-dist-modes.md) / [store-dist-modes.md](store-dist-modes.md) — dist-mode menus for §3
→ [broadcast-duplicate-patterns.md](broadcast-duplicate-patterns.md) — vbr/vdup cost for §5
→ [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) — §1.2 (ASU), §1.3 (VREG/PREG), §1.4 (EXQ0/EXQ1), §2 (throughput/latency)
→ [a5-core.md](../architecture/a5-core.md) — §0.2 (VF anatomy), §0.6 (hardware loops)
→ [performance/prediction.md](../performance/prediction.md) — §8.3 (roofline decision tree), §10.2 (TADD unroll case), §10.3 (TMOV_ZZ spill)
→ [performance/log-analysis.md](../performance/log-analysis.md) — `phy_vreg_stall`, `icache_miss`, `idu_ports_stall.asu`
→ **`csjlchen/vf-opt` repo** — `docs/VF循环优化.md`, `docs/VF融合优化.md`, `docs/指令双发优化.md`, `docs/连续非对齐场景优化.md`; measured reports under `DualIssueOptKernel/`, `DualIssueUnrollKernel/`, `VfFusionOptKernel/`, `VfLoopSplitKernel/`, `RegPressureOptKernel/`, `UnalignCopyOptKernel/` (all Ascend950PR_9599). Validating microbenches for §5/§6/§3: `PeelIter0Kernel`, `StaticPregTailKernel`, `UnrollTechniqueSweepKernel`.
