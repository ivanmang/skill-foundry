# Generic Kernel-Writing Rules (A5/A6 Vector Core)

Distilled, proven rules for writing optimal vector kernels. Each rule is stated first
(read the rule, apply it); proofs/derivation live in the referenced pattern docs so this
file stays a fast lookup. The overarching goal: **minimize the bottleneck resource**
(SLIDE for compute-bound, LSU for load-bound) and **maximize independent issue**.

> ⚠️ **A5 vs A6 EXU model — read this first.** The EXU/pipeline facts below were derived and
> validated on **A5**. **A6 (DavidV121) has a different EXU model** and several rules change.
>
> | Aspect | A5 (validated below) | A6 (DavidV121) |
> |--------|----------------------|----------------|
> | Vec subcores / core | 2 | **1** |
> | EXUs | **2** (EXU0, EXU1) | **3** (EXU0, EXU1, **EXU2=LNQ**) |
> | SLIDE routing | EXQ0 only (1/cyc, no dual-issue) | **LNQ / EXU2** (separate unit) |
> | LNEXP routing | EXQ0/EXQ1 alternate | **LNQ / EXU2** (separate unit) |
> | ADD_CONV / MUL / MOV | EXQ0⇄EXQ1 round-robin | EXQ0⇄EXQ1 round-robin (same) |
> | Reduce v2 (VCPADDv2 etc.) | SLIDE/VEC, lat ~9-15 | **ADD_CONV/EXQ, lat ~4-6** (much faster) |
> | UB | 256 KB | **384 KB** |
> | LUT FU | exists | **eliminated** (VABS_FP/VNEG_FP/VRELU → MOV) |
> | Latencies | vmax/vadd 5, vmul 7, vcmax/vcgmax 15 | vmax/vadd ~4, vmul 5, vcmaxv2 10 |
> | ICache (vec) | 16 KB / 4-way | **8 KB / 2-way** (smaller — split large VFs) |
> | Sync | cross-core FFTS (flag_id+16) | **intra-block** (`set_intra_block`) |
>
> **Rules most affected by A6**: R2 (SLIDE is no longer EXQ0-only in A6 — it has its own unit
> EXU2/LNQ, so the "serialize on EXQ0" cost is partly gone, but SLIDE+LNEXP now share EXU2);
> R5 (the "does it force EXQ0 serialization?" question becomes "does it force EXU2/LNQ
> serialization?"); R6 (LNEXP throughput roughly halved on A6, latencies lower); R8 (UB 384 KB
> → ~1.5× more rows/core). See [a5-vs-a6.md](../architecture/a5-vs-a6.md) §11 Migration Guide
> and [a6-case-writing-notes.md](a6-case-writing-notes.md) for the full per-rule update.
>
> **A5 architecture (the basis of the rules below)**: A5 (72 vec cores, UB 256 KB), 2 EXUs:
> EXQ0 (SLIDE/reduce, 1/cyc, no dual-issue) + EXQ1 (ADD/MUL/LNEXP, 2/cyc dual-issue); LSU
> separate (2 loads/cyc, 1 store/cyc). Latencies: vmax/vadd 5, vmul 7, vcmax/vcgmax 15.
> → [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) for full A5 tables.
> → [a6-vector-pipeline.md](../architecture/a6-vector-pipeline.md) for full A6 tables.

---

## R1. Eliminate inter-loop dependencies (latency ≫ throughput)

A *direct* dependency (`acc = f(acc, x)`) makes each iteration wait the producer's
**latency** (5–15 cyc), not its throughput (1 cyc). Across many iterations this multiplies
cost by the latency. Prefer emitting per-iteration partial results (stored to UB) and
reducing them in a separate, independent pass. **Never** carry a running scalar across
loop iters via BRC+vmax.
→ Proof: [reduce-patterns.md](reduce-patterns.md) §Proofs P-A1-3.

## R2. Minimize SLIDE/EXQ0 ops; push reduction to ADD (dual-issue)

`vcmax`/`vcgmax`/`vdintlv`/`vintlv` are SLIDE → EXQ0-only, 1/cyc, no dual-issue, 15-cyc
latency — the bottleneck on compute-bound kernels. `vmax`/`vadd` are ADD → round-robin
EXQ0/EXQ1, 2/cyc, 5-cyc latency. Collapse reduction trees with as few SLIDE ops as possible:
use vmax-trees (free, ADD) and a *single* vcmax at the very end, not vcmax-per-VL.
→ [reduce-patterns.md](reduce-patterns.md) §4-5.

## R3. Offload data rearrangement to the LSU (DINTLV / INTLV / PK dist-modes)

`vlds DINTLV_*`, `BDINTLV`, `vsts INTLV/PK_*`, `SSTB` execute on the **LSU** (load/store
unit), NOT the EXU — they are free of EXQ0 cost. **Always prefer an LSU dist-mode over the
corresponding EXU instruction** (`vdintlv`/`vintlv`/manual reorder): the LSU path is always
cheaper because it does the rearrangement during the load/store that you have to do anyway,
consuming zero EXU cycles. DINTLV loads 2 VL and de-interleaves on the LSU (≈2 loads cost);
1-dst PK is 1 store cost; 2-dst INTLV is ≈2 stores.
→ **Validated on A5 sim** (`case_bf16_64x128`): the bf16 DN reduce path uses **0 `vdintlv`
EXU instructions** and only **1 `vintlv`** — all other deinterleave is via `vlds DINTLV`
load modes (LSU). The load instructions (VLDS/VLDI) don't even appear in the EXU dump,
confirming they run on the separate LSU path.
→ [reduce-patterns.md](reduce-patterns.md) §4 "offload rearrangement to the LSU";
[load-dist-modes.md](load-dist-modes.md), [store-dist-modes.md](store-dist-modes.md).

## R4. Unroll for independent dual-issue, capped by register pressure

Independent ops (separate input VLs, no accumulator link) dual-issue at 2/cyc on EXQ0/EXQ1.
Unroll 2/4/8-wide so independent vmax/vmax pairs issue together. **But** unroll width is
capped by physical vreg/preg: each live VL + accumulator costs registers; 4-wide is a
common sweet spot, 8 risks spill when other values are live. Choose the unroll factor by
the reduction length AND the surrounding loop's live-register pressure.
→ [reduce-patterns.md](reduce-patterns.md) §5 R-A0-2, R-A1-3/4; Proof P-A1-5.

## R5. Choose the ISA that maximizes parallel issue (least-dependency bodies)

Pick the instruction family that solves the problem with the fewest dependent steps and the
most independent ones. For reductions: vmax-tree (ADD, dual-issue) + 1 vcmax (SLIDE) beats
vcmax-per-VL (all SLIDE) and beats a dependent vmax-chain (latency-bound). For type
narrowing: DINTLV + 2× vcvt + vor (parallel) beats sequential. The question to ask per
op: *"can this run on EXQ1 in parallel with its neighbor, or does it force EXQ0
serialization?"*
→ [reduce-patterns.md](reduce-patterns.md) §5; [vf-fusion-guide.md](vf-fusion-guide.md).

## R6. Check the roofline: identify the true bottleneck before micro-optimizing

Estimate cost on each resource: `EXU_cyc` (from instruction thpt/latency + dependency
analysis), `LSU_load_cyc` (bytes / 512B/cyc), `LSU_store_cyc` (bytes / 256B/cyc),
`MTE2/MTE3_cyc` (GM↔UB). The kernel time ≈ `max(...)` of these (double-buffered steady
state). If the kernel is **LSU-load-bound** (common for large reductions: V ≥ ~48 VLs),
no EXU instruction choice will help — the lever is **double-buffering to hide loads under
other work**. Don't optimize the wrong unit.
→ [performance/prediction.md](../performance/prediction.md) §8;
[reduce-patterns.md](reduce-patterns.md) Proof P-A1-4.

## R7. Branch-free tail handling: tail-counter loop, no runtime `if`

Do not branch on tail size (disrupts the hardware pipeline). Keep a `tail_count` and run a
tail `for` loop the compiler can see runs ≤1 time. Use `CreatePredicate<T>(elem_count)` to
mask the excess lanes in the partial VL — this is generic (works for vmax, vcmax, vcvt,
vsts). The pattern: full-VL loop with static predicate, then a tail loop (0 or 1 iter) with
the dynamic predicate.
→ [reduce-patterns.md](reduce-patterns.md) §5 "Tail handling";
[predicate-patterns.md](predicate-patterns.md).

## R8. Tile by UB and core count; recipe depends only on the per-core reduction length

UB (A5 256 KB, A6 384 KB) sets rows/core under double-buffering: `rows ≈ (UB/2)/(N·sizeof)`.
The reduction-axis length (V for axis-1, M for axis-0) is **independent of UB** — it's set
by N, the reduction dimension. So the *recipe* (which ISA pattern) depends only on V/M,
while rows/core (parallelism) depends on UB. More cores (A5 72 vs A6 36) process more rows
in parallel but don't change the per-row recipe.
→ [reduce-patterns.md](reduce-patterns.md) §5 "A5 vs A6 tiling".

## R9. Never emit ≥2 PK4_B32 stores per loop iteration — merge in registers first

> **Validated anti-pattern (tconvert_bench, A5 sim).** The store unit (STU) issues
> **1 store/cycle** with ~9-cycle latency. Multiple `PK4_B32` stores in one iteration
> serialize on the STU and create queue backpressure that inflates `simd_busy` far
> beyond the EXU instruction count.

| recipe | stores/iter | measured simd | vs vor-merge |
|--------|:-----------:|:-------------:|:------------:|
| D6 (4× `P0+PK4_B32`) | **4** | **3649** | **5.2× worse** than D1 |
| D2 (2× `P0P1+vor+PK_B32`) | 2 | 697 | 1.0× (parity) |
| D1 (`P0-P3+3vor+NORM_B8`) | **1** | **699** | baseline |
| G3 (4× `P0+PK4_B32` per tile) | **4** | **1402** | **2.36× worse** than G1 |
| G1 (`P0-P3+3vor+NORM_B8`) | **1** | **595** | baseline |

**The `vor` tree (3 ADD, dual-issuable at ~0.5 cyc each ≈ 1.5 cyc/tile) is ~11× cheaper
than the 3 extra PK4 stores it replaces (~5.5 cyc each ≈ 16.5 cyc/tile).** Always merge
PART channels in registers (`vor` with `preg8`) before a single `NORM_B8` or `PK_B32`
store, rather than storing each PART separately via `PK4_B32`.

**Why the prediction model misses this:** `per_iter = max(EXU_cyc, LSU_cyc)` assumes
stores overlap cleanly with EXU. In reality, high store count saturates the STU queue
(depth 6), creating backpressure that stalls the EXU. The measured cost per extra store
is ~5-6 simd cycles, not the 1 cycle the throughput model predicts. Corrected model:
`per_iter ≈ max(EXU_cyc, ST_count × 5.5)` when `ST_count > 2`.
→ [convert-patterns.md](convert-patterns.md) §"D-leaf store matrix" + Appendix.

## R10. Decide VF/VLOOP split-vs-fusion E2E, per adjacent op-pair

For each adjacent operation pair, choose the **lowest structural level that does not trip a
stop-condition**: (1) loop-fuse into one VLOOP body (intermediate stays in register);
(2) VF-fuse — separate VLOOPs in one `__VEC_SCOPE__` connected by `mem_bar(VST_VLD)`
(intermediate spills to UB); (3) separate VFs (multiple `__VEC_SCOPE__`, ~32 ticks
launch each). Fusion collapses down the hierarchy to kill VF-launch and UB-roundtrip
overhead; split pushes up the hierarchy to break dependency chains, relieve register/AGS
pressure, and restore dual-issue. Stop-conditions that force a higher level: a data-dependent
summary (max/sum) needed by the next pass; live registers past ~32–40; a dependency chain
deep enough (~execution-queue depth, 64) that the OOO engine cannot overlap iterations.
**Always measure E2E**, never VF-local — VF-local wins can shift downstream events and lose.
→ **Validated (Ascend950PR_9599 sim)**: VfFusionOptKernel (shallow −24.4%, deep +1% compute-bound),
VfLoopSplitKernel (+5.9% net despite +64 LSU ops; dual-issue 75.8%→90.7%).
→ [vloop-steady-state-patterns.md](vloop-steady-state-patterns.md) §4;
   [vf-fusion-guide.md](vf-fusion-guide.md) §6; [post-update-and-fusion-tradeoffs.md](post-update-and-fusion-tradeoffs.md) §3.

## R11. Unroll for dual-issue, but 2× usually saturates EXU

Unrolling helps **only when** the EXU is underutilized **and** loop time is set by a
dependency chain (high `c_exq{0,1}_empty` + high `c_cycle_shq_ex_src_bound_by_ld`), not by
EXU/store throughput. It does **not** reduce instruction count — the gain is pure ILP.
**2× unroll usually saturates EXU dual-issue** (~98.5%, IPC ~1.98); increase to 4× only if
load-throughput is the confirmed bottleneck and registers allow. A deeper chain (≈ the
64-instr execution-queue depth) needs 4-way or more to overlap iterations. **Stop
increasing** when `c_cycle_phy_vreg_stall` exceeds ~30% of VF cycles or E2E ticks stop
improving; if `icache_miss > 0`, reduce unroll. Note: software unrolling (widening
`instr_num`) is distinct from the IFU's hardware-loop hard-unroll (replaying the same body).
→ **Validated (Ascend950PR_9599 sim)**: DualIssueOptKernel (2× = 4× at IPC 1.98),
   DualIssueUnrollKernel (4-way on 68-instr chain → IPC 1.16→2.00, 1.59×).
→ [vloop-steady-state-patterns.md](vloop-steady-state-patterns.md) §2, §3;
   [post-update-and-fusion-tradeoffs.md](post-update-and-fusion-tradeoffs.md) §9;
   [vf-fusion-guide.md](vf-fusion-guide.md) Steps 10, 13.

## R12. Minimize scalar density in vloops; keep predicates static and pointers independent

The Auxiliary Scalar Unit (ASU) dispatches at 1 instr/cyc, latency 1, on its **own IDU
slot** — it does **not** ride the EXQ0/EXQ1 dual-issue path, so scalar instructions cannot
overlap each other like ADD/MUL pairs. Ordinary per-iteration address/index updates are
harmless (fully hidden under VEC); the ASU only hurts when scalar density is high. The three
pathological patterns: (a) chained `POST_UPDATE` on the same pointer (AGS RAW — split into
one independent pointer per unrolled lane); (b) per-iteration `plt` counter management (use a
static predicate for the main loop, dynamic only for the ≤1-iter tail — and let `plt`'s own
`POST_UPDATE` decrement the counter, see R13); (c) scalar `if`/branch inside
`__VEC_SCOPE__` (unroll so every iteration touches every stream). **Distilled rule:** the
only per-iteration scalars should be the hidden address/index updates that overlap VEC.
→ **Validated**: fa-softmax-fusion (165→8 scalar/VF, 132→4 cyc `idu_ports_stall.asu`),
   post-update §5 (AGS RAW).
→ [vloop-steady-state-patterns.md](vloop-steady-state-patterns.md) §7;
   [post-update-and-fusion-tradeoffs.md](post-update-and-fusion-tradeoffs.md) §5, §8;
   [predicate-patterns.md](predicate-patterns.md) §3.

## R13. NEVER emit a scalar instruction to track a `plt` predicate count — let `POST_UPDATE` own the decrement

> **Non-negotiable. Absolute basics.** A dynamic predicate (`plt_bX` / `CreatePredicate<T>`)
> issued in a loop is necessary and correct. A *redundant scalar instruction* alongside it
> that tracks the same element count is a pure bug-pattern — it pays ASU cycles for work the
> instruction already does.

`plt_bX(scalar, POST_UPDATE)` does two things in **one** instruction: it generates the
predicate AND writes `scalar -= VL_elems` back to the lvalue. The countdown is part of the
instruction. Therefore:

- **NEVER** keep a parallel host-side counter (`remaining -= thisElems`,
  `thisElems = min(remaining, VL_elems)`, `if (remaining < VL) ...`) and feed it back into
  `plt`/`CreatePredicate` each iteration. That duplicates the `POST_UPDATE` decrement with
  ASU arithmetic (compare + subtract + branch), each of which consumes an ASU slot that does
  not ride the EXQ dual-issue path (R12).
- **DO** issue `plt`/`CreatePredicate` per iteration when the active-lane count genuinely
  changes across iterations (e.g. the tail run-down) — the per-iter `plt` itself is correct
  and expected. The bug is the *extra* scalar bookkeeping, not the `plt`.
- **For a run of full-VL iterations**, do not use `plt` at all — use one static
  `pset(PAT_ALL)` (set once, 0 per-iter cost) and reserve the single dynamic predicate for
  the ≤1 tail iteration (R7).

**Mechanism of the cost:** scalar instructions dispatch on the ASU at 1/cyc, latency 1, on
their own IDU slot; they do not overlap each other or vector compute the way ADD/MUL pairs
dual-issue. A redundant counter update per iteration shows up as `idu_ports_stall.asu` and
`fe_bound` cycles in the PMU log.
→ **Validated**: fa-softmax-fusion — the unfused path paid **165 scalar instructions per VF**
   managing the PLT counter (4,730 SU total, 132 cyc `idu_ports_stall.asu`); the static-
   predicate path dropped it to **8 scalar/VF** (95% reduction, 97% fewer ASU stall cycles).
→ [predicate-patterns.md](predicate-patterns.md) §3 (PLT + POST_UPDATE counter semantics);
   [vloop-steady-state-patterns.md](vloop-steady-state-patterns.md) §6, §7.

---



## Quick decision flow

1. **What's the reduction axis?** axis-0 (fold rows → 1 row) → vmax-tree, 0 SLIDE (R2).
   axis-1 (fold columns → 1 scalar/row) → vmax-tree + 1 vcmax, by V (§5).
2. **What's V (or M)?** → pick recipe from §5 table.
3. **Is it LSU-bound?** (V ≥ ~48) → recipe is secondary; double-buffer loads (R6).
4. **Unroll width?** 4 default, 8 for large V, cap by live registers (R4).
5. **Any rearrangement needed?** → DINTLV/PK on LSU, not vdintlv instr (R3).
6. **Tail?** → tail-counter loop + dynamic predicate, no `if` (R7).

## Related Documents

→ [reduce-patterns.md](reduce-patterns.md) — full reduce recipes (§4 group, §5 row) + proofs
→ [a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) — A5 EXQ/LSU/SFU, latency table
→ [a6-vector-pipeline.md](../architecture/a6-vector-pipeline.md) — A6 **3-EXU** (EXU0/EXU1/EXU2=LNQ) model, routing, latency table
→ [a5-vs-a6.md](../architecture/a5-vs-a6.md) — super-detailed A5↔A6 diff + migration guide (§11)
→ [a6-case-writing-notes.md](a6-case-writing-notes.md) — A6-specific updates to each rule below
→ [performance/prediction.md](../performance/prediction.md) — roofline + bottleneck methodology
→ [vf-fusion-guide.md](vf-fusion-guide.md) — fused-kernel patterns (softmax, etc.)
→ [load-dist-modes.md](load-dist-modes.md) / [store-dist-modes.md](store-dist-modes.md) — LSU dist-modes
→ [predicate-patterns.md](predicate-patterns.md) — CreatePredicate / tail handling
