# Hardware Architecture Reference (A5 + A6)

Hardware deep-dive for the Ascend NPU.
Covers the physical AI Core, vector pipeline micro-architecture, and low-level ISA as seen in simulator logs.

**Architectures covered:**
- **A5** (Ascend910, codename 1982/David V100) — `__NPU_ARCH__==3101`, 1 AIC + 2 AIV, 256 KB UB, 2 EXUs
- **A6** (DavidV121, release `DavidV121_tag_isa11.9.8_20260811`) — `__NPU_ARCH__==9201`, 1 AIC + 1 AIV, 384 KB UB, **3 EXUs (EXU0/EXU1/EXU2=LNQ)**

> **Scope note**: This folder covers **hardware internals** — what the silicon does.
> For the PTO compiler-to-hardware mapping (MDPT, PTO-IR lowering, tile types), see [pto-isa/architecture/](../pto-isa/architecture/INDEX.md).
> For how to **use** this knowledge to predict/debug performance, see [performance/](../performance/INDEX.md).

---

## ⚡ Quick Start: Which Architecture Am I Working With?

| Question | Look here |
|----------|-----------|
| How does the A6 differ from A5? | [A5 vs A6 Comparison](a5-vs-a6.md) — the canonical diff document |
| A6 has how many EXUs? | **3** — EXU0, EXU1, **EXU2=LNQ** (see [A6 Vector Pipeline](a6-vector-pipeline.md)) |
| A5 has how many EXUs? | **2** — EXU0, EXU1 (see [A5 Vector Pipeline](a5-vector-pipeline.md)) |
| What's the UB size on A6? | **384 KB** (A5: 256 KB) |
| Which instructions are new in A6? | v2 family (VINTLVv2, VCADDv2, VCPADDv2...), FMA family (VFMA, VFMS...) — see [a5-vs-a6.md §5](a5-vs-a6.md) |
| Which instructions were dropped in A6? | All W* (wide), non-v2 interleave/slide/reduce — see [a5-vs-a6.md §5.2](a5-vs-a6.md) |
| How do I port an A5 kernel to A6? | [a5-vs-a6.md §11](a5-vs-a6.md) — Migration Guide |
| What is SIMT / `__simt_vf__`? | The vector core's second engine (CUDA-style warps) — [SIMT Execution Model](simt-model.md) |
| SIMT vs SIMD — which engine for my kernel? | [SIMT vs SIMD](simt-vs-simd.md) — win conditions with the measured record |
| How do I optimize a SIMT kernel? | [SIMT Kernel Optimization Guide](simt-kernel-optimization.md) — launch, GM/UB, swizzling, warp-level, recipes, checklist |
| Why does SIMT win/lose a family? | [SIMT Scheduling Analysis](simt-scheduling-analysis.md) — computing graph → scheduling trace → measured number, with the optimal mapping per family |
| Predict SIMT kernel cost before writing it? | [SIMT Latency Model](simt-latency-model.md) — term-by-term estimator + validation table |
| Measured SIMT vs SIMD per case? | [SIMT Performance Casebook](simt-perf-cases.md) — 78+77 case suites, 3-way transpose, A6 extension per family |
| What is the MRF? | SIMT's per-thread register file (128 KB, 2 banks, parity-mapped) — [simt-model.md §3](simt-model.md) |
| Why is my SIMT kernel slow despite 98% busy? | The Utilization Paradox + 14-condition stall gate — [simt-model.md §4](simt-model.md) |

---

## Quick Start by Agent Type

### Architecture Agent — "How does the hardware work?"

**For A6 (DavidV121):**
1. [A6 Core](a6-core.md) — AI Core structure (1 AIC + 1 AIV), memory hierarchy (384 KB UB), intra-block sync
2. [A6 Vector Pipeline](a6-vector-pipeline.md) — **3-EXU architecture** (EXU0/EXU1/EXU2=LNQ), instruction routing, FU modeling
3. [A5 vs A6 Comparison](a5-vs-a6.md) — Detailed diff of ISA, EXU allocation, instruction-to-EXU mapping

**For A5 (Ascend910/DavidV100):**
1. [A5 Core](a5-core.md) — AI Core structure (1 AIC + 2 AIV), memory hierarchy, MTE/FIXP bandwidths
2. [Vector Pipeline](a5-vector-pipeline.md) — Pipeline stages (IFU→IDU→OOO→ISU→EXU), dual-issue rules
3. [ISA Reference](isa-reference.md) — Decode simulator log mnemonics, distribution modes, hex-to-float

**SIMT (both archs — the vector-thread engine):**
1. [SIMT Execution Model](simt-model.md) — warps/threads/blocks, MRF vs VRF, 4 warp schedulers, VALU FUs/latencies, divergence, sync, complete A5→A6 delta
2. [SIMT D-Cache](simt-dcache.md) — the UB-carve-out data cache, coalescing rules, miss path, hazards
3. [SIMT vs SIMD](simt-vs-simd.md) — why/when each engine wins, with the measured record

### Performance Agent — "I need hardware specs for my model"

**For A6:**
1. [A6 Core](a6-core.md) §1 — Memory sizes (384 KB UB), bandwidths, L0C vec read latency (9 cyc)
2. [A6 Vector Pipeline](a6-vector-pipeline.md) §5 — Instruction throughput/latency table (482 entries)
3. [A6 Vector Pipeline](a6-vector-pipeline.md) §3 — Instruction routing (which EXU each instruction goes to)
4. Then → [performance/prediction.md](../performance/prediction.md) for cycle estimation methodology

**For A5:**
1. [A5 Core](a5-core.md) §0–§2 — Memory bandwidths, MTE throughputs, FIXP asymmetry
2. [Vector Pipeline](a5-vector-pipeline.md) §2.3 — Instruction throughput/latency table (30+ entries)
3. Then → [performance/prediction.md](../performance/prediction.md) for cycle estimation methodology

**For SIMT kernels:**
1. [SIMT Execution Model](simt-model.md) §5 — SIMT VALU latency/throughput tables (ADD_CONV/MUL/MOV/LNEXP/SLIDE/DVG)
2. [SIMT Execution Model](simt-model.md) §2.4 — occupancy table (regs/thread → resident warps, launch bounds)
3. [SIMT D-Cache](simt-dcache.md) §7 — hit ~19–23 cy / miss ~360–550 cy latency budgets; §13 optimal-access checklist
4. [SIMT vs SIMD](simt-vs-simd.md) §2 — the structural cost model (what each engine charges per region)
5. [SIMT Kernel Optimization Guide](simt-kernel-optimization.md) — the how-to layer: launch/grid, coalescing, UB swizzle, warp collectives, code recipes (PTO/CCE, VMI/ptodsl, TileLang), the ordered checklist, inferred optimizations
6. [SIMT Scheduling Analysis](simt-scheduling-analysis.md) — the why layer: per-family computing graphs traced through the scheduling machinery (floor anatomy, the ~85 cyc/step chain law, four loss pathologies, the vector mirror), ending in the M1–M10 optimal-mapping catalog for case writing
7. [SIMT Latency Model](simt-latency-model.md) — predict-before-measure: launch/icache/floor terms + per-phase UB/GM/ALU rooflines, conflict/divergence/spill, A6 parameter table, validation vs every benchmark family
8. [SIMT Performance Casebook](simt-perf-cases.md) — the measured per-case record: 3-way transpose by dtype×shape, sorts/topk, 78-case SIMT suite, 77-case tilelang suite, A6 quant suite, top-10 conversion candidates

### Debug Agent — "I need to understand what the hardware is doing"

**For A6:**
1. [A6 Vector Pipeline](a6-vector-pipeline.md) §3 — Instruction routing: which EXU (EXU0/EXU1/EXU2) and why
2. [A6 Vector Pipeline](a6-vector-pipeline.md) §4 — Pipeline stages and conflict detection
3. [A5 vs A6 Comparison](a5-vs-a6.md) §5 — ISA differences (which instructions exist, which were dropped)
4. [A6 Core](a6-core.md) §3 — Intra-block sync (replaces A5's cross-core FFTS)

**For A5:**
1. [ISA Reference](isa-reference.md) — Decode `rvec_pv.dump` instruction entries
2. [Vector Pipeline](a5-vector-pipeline.md) §3 — ISU stall taxonomy (why is instruction X not issuing?)
3. [Vector Pipeline](a5-vector-pipeline.md) §1 "EXQ Allocation: Per-FU Round-Robin" — which EXU a given instruction went to and why (ADD/MUL/LNEXP alternate, SLIDE is pinned to EXQ0)
4. [A5 Core](a5-core.md) §1 — Data flow paths (where is data stuck?)

**For SIMT:**
1. [SIMT Execution Model](simt-model.md) §4.4 — the 14-condition CheckBitMask issue gate (the SIMT stall taxonomy, in `rvec.simt.ts{0-3}_log.dump`)
2. [SIMT Execution Model](simt-model.md) §3.2 — MRF bank-parity + read-split stalls (why `SIMT_IMAD+imm` always stalls the scheduler 1 cycle)
3. [SIMT D-Cache](simt-dcache.md) §8–§9 — `dcache_entry_full` / eviction storms / set thrash / coalescer behavior
4. [SIMT Execution Model](simt-model.md) §10 — dump inventory, extraction formulas, PMU counters (mind the Utilization Paradox §4.8)

---

## Files

### [A6 Core Architecture](a6-core.md) ⭐ NEW
**Purpose**: Full A6 AI Core structure (1 AIC + 1 AIV), 384 KB UB, intra-block sync, build system

**Use when**:
- Understanding the A6 (DavidV121) AI Core structure
- Looking up A6 memory hierarchy (UB=384 KB, L0C vec read latency=9)
- Understanding intra-block synchronization (replaces A5's cross-core FFTS)
- Building A6 kernels (split vec/cube arches, include path requirements)
- Detecting A6 architecture (`__NPU_ARCH__==9201`, `PTO_NPU_ARCH_A6`)

**Key content**:
- AI Core = 1 AIC + 1 AIV (A5 had 2 AIV) + shared memory + intra-block sync
- Memory: UB=384 KB (+50% vs A5), L1=512 KB, L0C=256 KB, L0A/B=64 KB
- 3 EXUs: EXU0, EXU1, **EXU2=LNQ** (the critical architectural change)
- Intra-block sync: `set_intra_block`/`wait_intra_block` (SSBuf 2 KB)
- Build: split-arch `dav-920r1-vec` + `dav-920r1-cube`, repo `pto-isa/include` MUST be first
- Config: `davidV121_cloud_config.toml` (1,598 lines)

**Cross-references**:
- → [A6 Vector Pipeline](a6-vector-pipeline.md) for 3-EXU pipeline details
- → [A5 vs A6 Comparison](a5-vs-a6.md) for the full diff
- → [A5 Core](a5-core.md) for the predecessor architecture

---

### [A6 Vector Pipeline Model](a6-vector-pipeline.md) ⭐ NEW
**Purpose**: Micro-architecture of the A6 3-EXU vector pipeline (EXU0/EXU1/EXU2=LNQ)

**Use when**:
- Understanding the **3-EXU architecture** (the most critical A6 fact)
- Looking up instruction→FU→EXU routing (which EXU does instruction X go to?)
- Understanding the `exq_fu_type_issue=[2,2,2,2,2,0,0]` allocation config
- Understanding LNQ diversion (`slide_enter_lnq`, `lnexp_enter_lnq`)
- Looking up A6 instruction latency/throughput (482 entries from CA model)
- Understanding new A6 instructions (v2 family, FMA family)
- Understanding dropped A5 instructions (W*, non-v2 interleave/slide/reduce)

**Key content**:

| FU Type | EXU | Latency Range | Key Instructions |
|---------|-----|---------------|------------------|
| ADD_CONV | EXU0/EXU1 (alt) | 3-10 | VADD, VSUB, VMAX, VCPADDv2, VCGADDv2 |
| MUL | EXU0/EXU1 (alt) | 5-6 | VMUL, VMULA, VFMA, VFMS, VAXPY |
| MOV | EXU0/EXU1 (alt) | 3-4 | VAND, VOR, VMOV, VSHL, VSHR, VABS_FP |
| LNEXP | **EXU2 (LNQ)** | 11-16 | VDIV, VSQRT, VLN, VEXP |
| SLIDE | **EXU2 (LNQ)** | 8-15 | VCADDv2, VINTLVv2, VSELR, VPACK |
| SFU | EXU0 (forced) | 12 | DHISTv2, CHISTv2 |

**Cross-references**:
- → [A6 Core](a6-core.md) for AI Core structure
- → [A5 vs A6 Comparison](a5-vs-a6.md) for latency/throughput diff tables
- → [A5 Vector Pipeline](a5-vector-pipeline.md) for the predecessor 2-EXU model

---

### [A5 vs A6 Comparison](a5-vs-a6.md) ⭐ NEW
**Purpose**: Super-detailed side-by-side diff of A5 and A6 architectures

**Use when**:
- Porting a kernel from A5 to A6 (see §11 Migration Guide)
- Understanding what changed between A5 and A6 (ISA, EXU, memory, sync, build)
- Looking up which instructions are new/dropped/renamed in A6
- Comparing latency/throughput between A5 and A6 for specific instructions
- Understanding the FU assignment changes (LUT eliminated, VSHL MUL→MOV, reduce v2 SLIDE→ADD_CONV)

**Key content**:
- §1 Identity & Detection (`__NPU_ARCH__`, SoC strings, bisheng arches)
- §3 EXU Architecture (2→3 EXUs, queue reorganization VEC→LNQ)
- §5 ISA Differences (new v2/FMA instructions, dropped W*/non-v2, FU changes)
- §6 Latency/Throughput Comparison (per-instruction tables)
- §11 Migration Guide (must-fix, should-optimize, watch-out-for)

**Cross-references**:
- → [A6 Core](a6-core.md) and [A6 Vector Pipeline](a6-vector-pipeline.md) for A6 details
- → [A5 Core](a5-core.md) and [A5 Vector Pipeline](a5-vector-pipeline.md) for A5 details

---

### [SIMT Execution Model](simt-model.md) ⭐ NEW
**Purpose**: The complete SIMT (vector-thread) engine — warps, threads, MRF, warp schedulers, VALU pipeline, divergence, sync, and the full A5→A6 SIMT delta. The SIMT counterpart of the vector-pipeline docs.

**Use when**:
- Writing or analyzing `__simt_vf__` kernels (CCE `async_invoke`/`dim3`, `LAUNCH_BOUND`, occupancy)
- Looking up the MRF (SIMT register file): geometry, parity bank mapping, read-split stalls, vs the SIMD VRF
- Understanding warp scheduling: 4 schedulers, greedy-RR arbitration, L1/L2 preemption, the 14-condition issue gate
- Looking up SIMT VALU latencies/throughputs (FADD 7/1 … SHFL 21/8, REDUX, DVG control flow, S2R)
- Understanding divergence (DVG stack, START/END_DVG, reconvergence) and predication (EXEC MASK)
- Understanding barriers (`BAR.THREAD_BLOCK`, MEMBAR), atomics (hardware vs soft CAS loops), and the software scheduling contract (`stall_cyc`/`wait_bitmask`/`yield`)
- Porting SIMT kernels A5↔A6 (complete delta table: cores 2→1, ISA v11.7.6→v11.9.7, F2FV2, L0 pre-filter…)
- Parsing SIMT sim logs (`rvec.simt.*.dump`, CheckBitMask stall taxonomy, extraction formulas)

**Key content**:
- Engines are time-multiplexed: SIMD and SIMT never run concurrently (`RV_FORK`/`VF_SIMT` enter, `SIMT_JOIN` exits)
- Geometry: 32-lane warps, 64 warps/core, 2048 threads, 4 schedulers; occupancy = 256/regs-per-thread warps
- MRF: 128 KB/core (32 KB/scheduler), 2 parity banks, NO rename — per-warp 4×3-bit scoreboard
- 14-condition issue gate = the definitive SIMT stall taxonomy (bits: scoreboard, MRF/PRF conflicts, dcache_entry_full, read-split…)

**Cross-references**:
- → [SIMT D-Cache](simt-dcache.md) for the memory hierarchy
- → [SIMT vs SIMD](simt-vs-simd.md) for engine selection
- → [A6 Vector Pipeline](a6-vector-pipeline.md) / [A5 Vector Pipeline](a5-vector-pipeline.md) for the SIMD side

---

### [SIMT D-Cache](simt-dcache.md) ⭐ NEW
**Purpose**: The SIMT engine's private data cache — whose data array is a UB carve-out — coalescing, tag/line state, miss path to DDR, reclaim, back-pressure, hazards, optimal patterns.

**Use when**:
- Understanding SIMT memory behavior (LDG/STG/LDK/STK paths, hit ~19–23 cy vs miss ~360–550 cy)
- Reasoning about warp coalescing (same-bank + same-128B-line merge rule, 1 coReq/bank/cycle)
- Debugging `dcache_entry_full` stalls, eviction storms, set thrash, refCnt saturation
- Tuning access patterns (the §13 checklist: warp-contiguous aligned loads, ≤128 KB working set, full-sector stores)
- Comparing A5/A6 cache behavior (miss fifo 256→384, DRCU thresholds, DDR bandwidth 30→76)

**Key content**:
- Geometry: 128 B lines × 4 ways × 64 sets × 4 banks = 128 KB — **data array lives at UB [shmemSz, +128 KB)**; UB is not an L2
- XOR-hashed bank/set indices (power-of-2 strides collide)
- STK = write-back; STG = write-through+allocate; full-sector stores skip the GM fetch
- `dcache_entry_full` = global free-line count 0 → LSU warp-issue stall (eviction storms / refCnt saturation)

**Cross-references**:
- → [SIMT Execution Model](simt-model.md) for the execution model and the memory-map decode
- → [SIMT vs SIMD](simt-vs-simd.md) for when the per-thread D-cache path beats MTE staging

---

### [SIMT vs SIMD](simt-vs-simd.md) ⭐ NEW
**Purpose**: Why the same region runs faster or slower in SIMT vs SIMD mode — structural cost model, win conditions for each engine, and the consolidated measured record.

**Use when**:
- Deciding the engine for a region (gather/scatter vs bulk DMA; branchy logic vs uniform math)
- Estimating SIMT launch overhead (~1,100 cycles) and crossover batch sizes (B≈3–4)
- Understanding warp-collective advantages (REDUX one-instruction reductions, SHFL cross-lane exchange vs SLIDE serialization)
- Reviewing the measured evidence: sort/merge matrix, embedding-lookup sweep, tiled-kernel stall findings
- Choosing sorting/merging strategies per arch (A6 SFU is histogram-only → SIMT rank sort becomes the best software path)

**Key content**:
- Per-region decision procedure (7 steps, §6) and first-principles synthesis (§7)
- SIMT wins: irregular access, GM→register fusion (1.4–4.5×), predication, cross-lane exchange (1.65× same-algorithm), tail-native shapes
- SIMD wins: uniform math, fixed-function ops (A5 SFU sorts 2.4–3.4×), small batches, bus-bound regions, narrow-dtype packing
- Scheduling findings from real logs: SLIDE serialization, ASU-bound, MTE2 wait (SIMD) vs phase starvation, stack spill, lowering quality (SIMT)

**Cross-references**:
- → [SIMT Execution Model](simt-model.md) and [SIMT D-Cache](simt-dcache.md) for the hardware background
- → [A5 Vector Pipeline](a5-vector-pipeline.md) / [A6 Vector Pipeline](a6-vector-pipeline.md) for the SIMD pipeline

---

### [SIMT Kernel Optimization Guide](simt-kernel-optimization.md) ⭐ NEW
**Purpose**: The how-to layer for writing optimized SIMT kernels on A5/A6 — every rule backed by a measured number, every number labeled with its stack ([chip] / [A5-sim] / [A6-sim]).

**Use when**:
- Choosing grid/thread shape (block-count vs physical cores, the 2048-thread register cliff, warp-major dims, the 2 KB icache window)
- Optimizing GM access (coalesced transpose, ldcg/ldca hints, 32-bit address math, the 27× sector-padding rule)
- Writing warp-collective code (divergence control, REDUX/SHFL/VOTE recipes, warp-cooperative hash tables, sort/rank/topk patterns, merge-mode predication with the A5/A6 strategy flip)
- Writing kernels in any of the three flavors: PTO/CCE C++, VMI/ptodsl (persistent SoftPipeline, SIMT mode), TileLang
- Following the ordered optimization checklist, the case-writing rules for comparable/verifiable benchmarks, and the 12 architecture-derived *inferred* optimizations (warp-scan, ballot compaction, redux histograms, producer/consumer warp split, …)

**Key content**:
- §2 the cost model on one page; §12 the ordered checklist (grid shape → spills → icache → UB/GM → math → collectives)
- §8 case-writing rules (golden verification, three-way honesty labeling, per-instruction attribution)
- §9 inferred optimizations — the generative layer: architecture-derived, ranked by confidence, each with its measured basis

**Cross-references**:
- → [SIMT Latency Model](simt-latency-model.md) to predict before writing; [SIMT Performance Casebook](simt-perf-cases.md) for the per-case evidence
- → [SIMT Execution Model](simt-model.md) / [SIMT D-Cache](simt-dcache.md) for the hardware background

---

### [SIMT Scheduling Analysis](simt-scheduling-analysis.md) ⭐ NEW
**Purpose**: The causal layer — why each kernel family wins or loses on the SIMT engine. Every family's computing graph (from the actual kernel sources) traced through the scheduling machinery (launch envelope, warp dispatch, issue gate, LSU/UB ports, dependency chains) to its measured number, ending in the optimal mapping to write.

**Use when**:
- You need to *explain* a SIMT-vs-vector result, not just quote it (the why-chain: graph → scheduling → number)
- Deciding the mapping for a new case before writing it (the M1–M10 catalog: elementwise batching, partition+REDUX reduces, gather+reduce, ballot+popc compaction, histograms, select chains, serial-semantics, scatter, hash, transpose)
- Understanding the floor anatomy (~3.1k envelope = rvec 1.5–1.75k + scalar 1.04k + launch/drain ~0.5k) and the amortization law (≥8–16 KB per launch)
- The ~85 cyc/step chain law: a loop-carried per-thread chain costs ~85±6 cycles per step regardless of warp count (measured across 4 losers) — the quantified reason naive reduces lose 14–325×
- The four loss pathologies (redundant O(N²) scans, serial chains, loop-carried divergence, special-ops-in-chain) and how the optimal mapping removes all four at once
- The vector mirror: what the twins' graphs reveal (4-op RowMax, 30-op softmax at 152 ticks, the TGather 576 = 92% launch-path / 7% compaction lesson) about each engine's structural territory
- The machinery as the PMU sees it: parked-SIMT evidence, scalar busy = stalls (icache/ld-miss/DCCI tail), vector SRC_NOT_READY_VREG operand chains, the Fa2 in-VF-loop amortization winner (0.063 t/e), the A6 scalar-tax warning
- Writing the boundary-sweep cases (reduce N=256/4K/64K/256K; compaction at 25/50/75% match density) that the corpus is missing

**Key content**:
- §2 the chain-step law table (78.7–90.7 cyc/step measured on all four reduce losers)
- §4 the engine asymmetry table (reduce/broadcast/compaction/branching per engine)
- §5 the corrected reduce crossover: vector keeps register/UB-resident reduces up to N≈64K; SIMT+collectives takes gather-input and multi-pass scale
- §6 M1–M10 mapping catalog with per-family anchors and the case-writing protocol additions (§7)

**Cross-references**:
- → [SIMT Kernel Optimization Guide](simt-kernel-optimization.md) for techniques; [SIMT Performance Casebook](simt-perf-cases.md) for the full measured record
- → [SIMT Latency Model](simt-latency-model.md) for the estimator that prices each mapping
- → [SIMT vs SIMD](simt-vs-simd.md) for the structural cost model

---

### [SIMT Latency Model](simt-latency-model.md) ⭐ NEW
**Purpose**: A first-principles estimator for SIMT VF kernel latency — the SIMT counterpart of the validated SIMD-VF theory model. Term-by-term decomposition (launch, icache, scalar/rvec floors, per-phase UB/GM/ALU rooflines, bank-conflict multiplier, divergence, spill, barrier) with every constant measured and every formula validated against ≥1 benchmark family.

**Use when**:
- Deciding whether SIMT can win *before* writing code (the §5 worked example: fused swiglu+quant predicted 10× loss vs SIMD, flips to the only viable engine when the input becomes an indexed gather)
- Attributing measured time to hardware causes (which term is dominant?)
- Sanity-checking measurements (a >2× deviation from the model is a measurement or compiler bug until explained)
- Porting A5→A6 (§3 the parameter table: which constants move — icache 16→8 KB, DDR ×2.5, S2R 9/2→6/1, MSHR 256→384, REDUX→2-instr cascade)

**Key content**:
- The phase-roofline rule (resource max within a phase, sum across barriers, overlap via double-buffering)
- §4 validation table: 19 predicted-vs-measured rows (launch ±2–11%, rank merge 0.2% error, transpose/scan/softmax bands, conflict ×3.4, block overhead linear)
- Known model gaps: dependency-chained kernels need the in-flight correction (N≈10); OOO can beat phase-sums; the scalar floor is empirical

**Cross-references**:
- → [SIMT Kernel Optimization Guide](simt-kernel-optimization.md) for the techniques; [SIMT Performance Casebook](simt-perf-cases.md) §5 for the micro-benchmark constants

---

### [SIMT Performance Casebook](simt-perf-cases.md) ⭐ NEW
**Purpose**: The per-case measured record behind the optimization guide and latency model — every SIMT-vs-SIMD/SFU comparison in the source corpora, organized by kernel family, with the A6 extension for each family.

**Use when**:
- Looking up a family's engine boundary (transpose by dtype×shape, sorts/topk, gather, hash, quant)
- Quoting a specific case's numbers (the full 77-row tilelang table with CCE/DSL ticks and t/e; the 78-case SIMT suite bands; the A6 quant suite)
- Deciding what to port to A6 (§11: what is optimal per family on A6 and why — SIMD strengthens on regular data, SFU retreats to histogram-only, SIMT territory widens)
- Reviewing the top-10 vector-emulation cases that SIMT mode should absorb (§10)
- Applying the metric honesty rules (cross-stack numbers are protocol-valid, not cycle-identical)

**Key content**:
- §1 the 3-way transpose boundary (f32/f16/i8 × shape, A5 + A6, with the 6 A6 edge-FAIL hazards)
- §4 the complete 77-case tilelang table; §3 the 78-case SIMT suite class bands (floor ~3.1k, scan premium, coverage wins)
- §9 the A6 measured quant suite (10 of 14 wins, FP4 −45%); §11 the per-family A6 verdicts

**Cross-references**:
- → [SIMT Kernel Optimization Guide](simt-kernel-optimization.md) techniques keyed to these numbers; [SIMT Latency Model](simt-latency-model.md) for prediction
- → [SIMT vs SIMD](simt-vs-simd.md) for the structural cost model

---

### [A5 Core Architecture](a5-core.md)
**Purpose**: Full AI Core structure, memory hierarchy, data flow paths, MTE/FIXP bandwidths

**Use when**:
- Understanding how AIC (Cube) and AIV (Vector) sub-cores interact within one AI Core
- Tracing data movement: GM → DDR → L2 → L1 → L0A/L0B (Cube) / UB (Vector)
- Understanding MTE1/MTE2/MTE3 bandwidth limits
- Understanding FIXP pipe and its 4× bandwidth asymmetry (512 B/cyc read, 128 B/cyc write)
- Looking up CUBE fractal size (16×16, 512 B), L0A/L0B/L0C sizing
- Understanding VF (Vector Function) lifecycle and `VEC_SCOPE`

**Key content**:
- AI Core = 1 AIC + 2 AIV + shared memory + transfer engines (36 cores total, 72 AIV, 36 AIC)
- Memory hierarchy: L0A/L0B (64 KB each, Cube-only), L0C (256 KB), L1 (1 MB shared), UB (256 KB per AIV), L2 (64 MB shared)
- MTE2: GM→L1/UB, MTE1: L1→L0A/L0B (AIC only), MTE3: L1/UB→GM
- FIXP: L0C → {OUT, L1, UB} format conversion, NZ→ND reshape
- Config reference: `cann/tools/simulator/Ascend910_9599/lib/1982_cloud_config.toml`

**Cross-references**:
- → [Vector Pipeline](a5-vector-pipeline.md) for pipeline stage details
- → [performance/prediction.md](../performance/prediction.md) for roofline model using these bandwidths
- → [performance/case-studies/fa-pipeline-bottleneck.md](../performance/case-studies/fa-pipeline-bottleneck.md) for real AIC/AIV interaction analysis

---

### [A5 Vector Pipeline Model](a5-vector-pipeline.md)
**Purpose**: Micro-architecture of the A5 out-of-order vector pipeline

**Use when**:
- Understanding pipeline stages: IFU → IDU → OOO → ISU → EXU0/EXU1, LSU, GSU (+ SFU as separate parallel unit)
- Looking up instruction throughput and latency (30+ validated entries)
- Analyzing ISU stall reasons (`SRC_NOT_READY_VREG`, `phy_vreg_stall`, etc.)
- Understanding dual-issue rules (which instructions can co-issue on EXU0+EXU1?)
- Analyzing UB bank conflict impact (18-bit address decoding model)
- Understanding EXU sub-units: ADD, MUL, LNEXP, SLIDE (EXQ0-only), MOV, LUT
- Understanding SFU as a **completely separate unit** (VBS32, VNCHWCONV, VMS4) — does NOT affect EXU/LSU/GSU performance; only shares dispatch path
- Understanding GSU (Gather/Scatter Unit) for indexed memory access

**Key content**:

| Stage | Log File | Key Signals |
|-------|----------|-------------|
| IFU | `rvec.IFU.dump` | icache_miss, instruction fetch |
| IDU | `rvec.IDU.dump` | Decode, dispatch width |
| OOO | `rvec.OOO.dump` | Register renaming, reorder buffer |
| ISU | `rvec.simd.isu.STALL.dump` | Stall reasons per cycle |
| EXU | `rvec.EXU.dump` | exu_id:0/1, sub-unit, latency |
| LSU | `ub.rd_log.dump`, `ub.wr_log.dump` | UB load/store addresses |
| GSU | – | Gather/scatter indexed ops |

**Instruction throughput/latency highlights** (full table in file):

| Instruction | Throughput | Latency | Unit |
|------------|-----------|---------|------|
| VADD F32 | 1 cyc | 6 cyc | EXU-ADD |
| VMUL F32 | 1 cyc | 7 cyc | EXU-MUL |
| VLD NORM | 2/cyc | 9-10 cyc | LSU |
| VST NORM_B32 | 1/cyc | 9 cyc | LSU |
| VEXP/VLOG/VDIV/VEXPDIF | **4 cyc** (FP32) / **8 cyc** (FP16) | 13-17 cyc | EXU-LNEXP (thpt=4 FP32, thpt=8 FP16, dual-issue across EXQ0/EXQ1) |
| vcmax/vcadd | ~1 cyc | 15-21 cyc | EXU-SLIDE (EXQ0 only) |
| VGATHER2 B32 | ~1/27 | 18-50 cyc | GSU (bank-conflict dependent) |

**Cross-references**:
- → [A5 Core](a5-core.md) for memory hierarchy context
- → [ISA Reference](isa-reference.md) for decoding log entries
- → [performance/prediction.md](../performance/prediction.md) for using these values in cycle estimation
- → Companion tool: [performance/predictor.py](../performance/predictor.py) for automated lookup

---

### [ISA Reference](isa-reference.md)
**Purpose**: Quick reference for NPU instructions as they appear in simulator logs (not the full ISA spec)

**Use when**:
- Reading `rvec_pv.dump` and need to decode instruction mnemonics and operands
- Debugging register values and predicate masks in log output
- Understanding distribution modes (NORM, PK4, E2B, DINTLV, BRC) and their packing ratios
- Decoding hex float values in register dumps (e.g., `0x3F800000` = 1.0f)
- Reading `cube_log.dump` for Cube/AIC instruction traces
- Understanding `instr_log.dump` vs `instr_popped_log.dump` (completion vs dispatch)

**Key content**:

| Category | Instructions | Covered |
|----------|-------------|---------|
| Vector Loads | NORM, DINTLV_B32, E2B_B32, BRC_B32 | Yes |
| Vector Stores | NORM_B32, PK4_B32, PK_B32, NORM_B8 | Yes |
| Predicates | PLT (POST_UPDATE tracking), PSET, PXOR | Yes |
| Compute | VADD, VMUL, VSHRS, VCMPS, VSEL, VCVT, VINTLV, VBR | Yes |
| Loop Control | VLOOP with address register stride | Yes |
| Memory Barrier | SMEM_BAR | Yes |
| Cube | MMAD, MTE instructions | Yes |

**Cross-references**:
- → [Vector Pipeline](a5-vector-pipeline.md) §2.3 for throughput/latency of each instruction
- → [case-writing/instruction-families.md](../case-writing/instruction-families.md) for comprehensive instruction table with sub-unit, throughput, latency
- → [case-writing/load-dist-modes.md](../case-writing/load-dist-modes.md) for complete load distribution mode semantics and usage patterns
- → [case-writing/store-dist-modes.md](../case-writing/store-dist-modes.md) for complete store distribution mode semantics
- → [case-writing/reduce-patterns.md](../case-writing/reduce-patterns.md) for SLIDE reduce instructions (vcmax, vcgmax, etc.)
- → [case-writing/intlv-dintlv-patterns.md](../case-writing/intlv-dintlv-patterns.md) for shuffle ops (vintlv, vdintlv)
- → [case-writing/strided-unaligned-access.md](../case-writing/strided-unaligned-access.md) for vsldb, vstus/vstas, vldas/vldus
- → [case-writing/compare-select-patterns.md](../case-writing/compare-select-patterns.md) for vcmp/vsel/vselr/vselrv2
- → [case-writing/broadcast-duplicate-patterns.md](../case-writing/broadcast-duplicate-patterns.md) for vbr/vdup/BRC broadcast
- → [case-writing/predicate-patterns.md](../case-writing/predicate-patterns.md) for pset/plt/pintlv/pdintlv patterns
- → [case-writing/index-generation-patterns.md](../case-writing/index-generation-patterns.md) for vci + vadds/vmuls index construction
- → [case-writing/sort-patterns.md](../case-writing/sort-patterns.md) for SFU sort (vbitsort + vmrgsort4)
- → [case-writing/convert-patterns.md](../case-writing/convert-patterns.md) for VCVT families and channeling patterns
- → [case-writing/vf-fusion-guide.md](../case-writing/vf-fusion-guide.md) for PTO→CCE fused kernel translation
- → [debugging/ub-predicate-debugging.md](../debugging/ub-predicate-debugging.md) for DINTLV_B16 predicate bug pattern
- → [debugging/a2a3-mask-controlled-ops.md](../debugging/a2a3-mask-controlled-ops.md) for mask-controlled op quirks

---

## Key A5 Constants

| Constant | Value | Context |
|----------|-------|---------|
| AI Cores per chip | 36 | Each with 1 AIC + 2 AIV |
| UB size per AIV | 256 KB | Unified Buffer |
| L0A / L0B | 64 KB each | Cube input caches |
| L0C | 256 KB | Cube output cache |
| L1 | 1 MB | Shared within AI Core |
| L2 | 64 MB | Shared across chip |
| VEC datapath width | 256 B/cycle | Per EXU (dual EXU = 512 B/cyc peak) |
| CUBE fractal | 16×16 FP16 | 512 bytes per fractal |
| FIXP read BW | 512 B/cyc | L0C → FIXP |
| FIXP write BW | 128 B/cyc | FIXP → UB/OUT/L1 |
| UB banks | 32 | 18-bit address decoding |
| EXUs | 2 (EXU0, EXU1) | SLIDE pinned to EXQ0 |
| `__NPU_ARCH__` | 3101 | `PTO_NPU_ARCH_A5` |
| bisheng arch | `dav-c310` | Single .so per kernel |

## Key A6 Constants

| Constant | Value | Context |
|----------|-------|---------|
| AI Cores per chip | 36 | Each with 1 AIC + 1 AIV (A5 had 2 AIV) |
| **UB size** | **384 KB** | `total_size = 393216`, full range 0x0–0x60000 |
| L0A / L0B | 64 KB each | Cube input caches (same as A5) |
| L0C | 256 KB | Cube output cache (same as A5) |
| L1 | 512 KB | Shared within AI Core (same as A5) |
| **EXUs** | **3 (EXU0, EXU1, EXU2=LNQ)** | **Critical: EXU2 = LNQ for SLIDE/LNEXP** |
| EXQ depth | 16 | EXQ0 and EXQ1 |
| LNQ depth | 13 | EXU2 (=LNQ) issue queue |
| `l0c_vec_read_dat_latency` | 9 cyc | A5 was 6 (A6 is 3 cyc slower) |
| `tde_sreg_latency` | 10 cyc | A5 was 11 (A6 is 1 cyc faster) |
| `valu_option` | 51270 | Dv121 Valu 0.8.6 ISA 11.9.6 |
| ISA version | 11.9.8 | `DavidV121_tag_isa11.9.8_20260811` |
| `__NPU_ARCH__` | **9201** | `PTO_NPU_ARCH_A6` |
| SoC string | `dav_9201` | Camodel simulator |
| bisheng arch | `dav-920r1-vec` + `dav-920r1-cube` | **Split** .so per kernel (2 or 3 files) |
| Sync model | Intra-block | `set_intra_block`/`wait_intra_block` (replaces A5 cross-core FFTS) |
| `exq_fu_type_issue` | [2,2,2,2,2,0,0] | [ADD_CONV, MUL, MOV, LUT, LNEXP, SLIDE, SFU] |
| `slide_enter_lnq` | true | SLIDE instructions → LNQ (EXU2) |
| `lnexp_enter_lnq` | true | LNEXP instructions → LNQ (EXU2) |
| ICache (vec) | 8 KB / 2-way | A5 was 16 KB / 4-way (reduced) |
| UB subbank line | 16 B | A5 was 8 B (wider) |
| Comm support | `PTO_COMM_NOT_SUPPORTED` | No collective communication |

## Key SIMT Constants (both archs unless noted)

| Constant | Value | Context |
|----------|-------|---------|
| Warp width | **32 threads** | `LANEID = TID % 32`; constant across implementations |
| Warps per SIMT core | 64 | 16 bundles × 4 schedulers; 2048 threads/core |
| SIMT cores per AI Core | A5: **2** / A6: **1** | 4096 (A5) / 2048 (A6) SIMT threads per AI Core |
| Issue rate | 4 IPC (1/scheduler/cycle) | no dual issue |
| MRF | 128 KB/core = 32 KB/scheduler | 2 parity banks (even→bank0); **no rename** |
| Occupancy | `min(256/regs_per_thread, 64)` warps | `LAUNCH_BOUND` trade-off |
| D-cache | 128 KB, 1024×128 B, 4-way, 4 banks | **data array = UB carve-out** (UB is not an L2) |
| Load hit / cold miss | ~19–23 cy / ~360–550 cy | DDR 330–510 dominates the miss |
| MROB (MSHR) | A6: 384 / A5: 256 entries | single miss fifo |
| UB SIMT port latencies | read 7 / write 3 (`SIMT_R`/`SIMT_W`) | unchanged A5→A6 |
| SIMT launch overhead | ~1,100 cycles | warp config + first barrier + cold start |
| Warp collectives | SHFL 21/8, REDUX.ADD 21/2, VOTE 10/1 | FULL_LAT/TP — one-instruction warp reductions |
| ISA | A5: v11.7.6 / A6: **v11.9.7** | A6 adds F2FV2 (MX-FP8), linear VTHREADID SPR |
| Entry / exit | `VF_SIMT` or `RV_FORK` / `SIMT_JOIN` (per warp, joinPc=pc+8) | engines are mutually exclusive in time |

## Data Flow Paths

```
GM (DDR)
  │
  ├── MTE2 ──→ L1 (1 MB shared)
  │              │
  │              ├── MTE1 ──→ L0A/L0B (Cube inputs)
  │              │              │
  │              │              └── CUBE (16×16 MAC)
  │              │                   │
  │              │                   └── L0C (256 KB)
  │              │                         │
  │              │                         └── FIXP (format convert, NZ→ND)
  │              │                               │
  │              │                               ├──→ UB (Vector access)
  │              │                               ├──→ L1
  │              │                               └──→ OUT
  │              │
  │              └── MTE3 ──→ GM
  │
  └── MTE2 ──→ UB (256 KB per AIV, direct GM→UB path)
                 │
                 ├── LSU (VLD/VST) ──→ EXU0/EXU1 (compute)
                 │
                 └── MTE3 ──→ GM
```
