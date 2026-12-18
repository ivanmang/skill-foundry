# Case Writing Agent

Skill for writing A5 / A6 NPU test cases from scratch — from high-level PTO tile ops to
low-level handwritten VF kernels using CCE vector intrinsics.

> **Architectures covered**: A5 (NPU_ARCH 3101, Ascend910_9599) and **A6 (NPU_ARCH 9201,
> DavidV121)**. The pattern docs below were validated on A5; for A6 read the
> [A6 Case-Writing Notes](a6-case-writing-notes.md) alongside them — A6 has **3 EXUs**
> (EXU0/EXU1/EXU2=LNQ), not 2, and several routing/latency/ISA differences.
>
> **Scope**: This folder covers **how to write** kernels and test cases.
> For **debugging** failing cases → [debugging/INDEX.md](../debugging/INDEX.md).
> For **performance analysis** of written cases → [performance/INDEX.md](../performance/INDEX.md).
> For **measurement** and throughput collection → [measurement/INDEX.md](../measurement/INDEX.md).

---

## Quick Start — Which Guide Do I Need?

| Task | Guide |
|------|-------|
| **Get the A6-specific corrections to any A5 rule below** | **[A6 Case-Writing Notes](a6-case-writing-notes.md)** ⭐ |
| **Understand A6's 3-EXU model (EXU0/EXU1/EXU2=LNQ) + routing** | **[A6 Vector Pipeline](../architecture/a6-vector-pipeline.md)** |
| **See the full A5↔A6 diff + migration guide** | **[A5 vs A6 Comparison](../architecture/a5-vs-a6.md)** |
| Write a simple PTO-level test (TLOAD → TADD → TSTORE) | [Author Workflow](../workflows/author.md) + [TADD Tutorial](../pto-isa/testing/tadd-tutorial.md) |
| Write a handwritten VF kernel with CCE intrinsics | [VF Kernel Guide](vf-kernel-guide.md) |
| Look up a load distribution mode (DINTLV, BRC, E2B, ...) | [Load Dist Modes](load-dist-modes.md) |
| Look up a store distribution mode (PK, INTLV, MRG, ...) | [Store Dist Modes](store-dist-modes.md) |
| Look up all instruction families and their FU/latency | [Instruction Families](instruction-families.md) |
| Write a reduction (per-row, per-group, or per-column) | [Reduce Patterns](reduce-patterns.md) |
| Optimal group-reduce recipe for MX(32)/HiFloat(64) by dtype | [Reduce Patterns §4](reduce-patterns.md#4-optimal-group-reduce-recipes-by-datatype-mx-32-and-hifloat-64) |
| Optimal row-reduce recipe by axis (0/1) and length, with proofs | [Reduce Patterns §5](reduce-patterns.md#5-row-reduce-axis-0-and-axis-1--optimal-recipes-by-reduction-length) |
| Generic optimal kernel-writing rules (R1-R13) | [Kernel Writing Rules](kernel-writing-rules.md) |
| Interleave/deinterleave for type conversion or data reorder | [Intlv/Dintlv Patterns](intlv-dintlv-patterns.md) |
| Choose the register layout a stage computes in — search input-side, output-side AND intermediate layouts | [Intermediate Layouts](intermediate-layouts.md) |
| Handle non-aligned addresses or strided access | [Strided & Unaligned Access](strided-unaligned-access.md) |
| Compare vectors and conditionally select | [Compare & Select Patterns](compare-select-patterns.md) |
| Broadcast a scalar or constant to a vector | [Broadcast & Duplicate Patterns](broadcast-duplicate-patterns.md) |
| Set up static or dynamic predicates | [Predicate Patterns](predicate-patterns.md) |
| Generate index vectors for gather/scatter | [Index Generation Patterns](index-generation-patterns.md) |
| Sort elements (bitonic sort + merge sort) | [Sort Patterns](sort-patterns.md) |
| Type conversion (vcvt families, channeling, rounding) | [Convert Patterns](convert-patterns.md) |
| Use POST_UPDATE and understand fusion tradeoffs | [POST_UPDATE & Fusion Tradeoffs](post-update-and-fusion-tradeoffs.md) |
| Convert ND → NZ format (vsstb, NZ+1 bank-conflict trick) | [ND→NZ Patterns](nd-to-nz-patterns.md) |
| Squeeze/compact elements by predicate (vsqz + vstus) | [Squeeze Patterns](squeeze-patterns.md) |
| TopK / bounded-K stream compaction (vsqz NO_STORED + vscatter) | [Squeeze-Scatter TopK Pattern](squeeze-scatter-topk-pattern.md) |
| Write a fused multi-op kernel from PTO macros | [VF Fusion Guide](vf-fusion-guide.md) |
| Decide whether/how to unroll, split vs fuse VFs/VLOOPs, peel iter-0, split tail with static preg, cut ASU/scalar pressure, reduce register spill | [VLoop Steady-State Patterns](vloop-steady-state-patterns.md) |
| Look up PTO instruction semantics (TLOAD, TASSIGN, ...) | [PTO Instructions](../pto-isa/instructions/INDEX.md) |
| Understand the test infrastructure (CMake, gen_data.py) | [Testing Skill](../pto-isa/testing/skill.md) |
| Run a test case on the simulator | [Runner Workflow](../workflows/runner.md) |
| Debug a golden mismatch after writing | [Debugger Workflow](../workflows/debugger.md) |
| Predict performance before running | [Performance Prediction](../performance/prediction.md) |

---

## Two Authoring Levels

### Level 1: PTO Tile Intrinsics (High-Level)

Uses `TLOAD`, `TADD`, `TMUL`, `TSTORE`, etc. — the compiler handles VF generation,
register allocation, and synchronization.

```cpp
Event<Op::TLOAD, Op::TADD> event0;
Event<Op::TADD, Op::TSTORE_VEC> event1;
TLOAD(src0Tile, src0Global);
event0 = TLOAD(src1Tile, src1Global);
event1 = TADD(dstTile, src0Tile, src1Tile, event0);
TSTORE(dstGlobal, dstTile, event1);
```

**When to use**: Simple element-wise ops, standard tile operations, when you don't need
to control the instruction schedule.

→ Full guide: [Author Workflow](../workflows/author.md)
→ Worked example: [TADD Tutorial](../pto-isa/testing/tadd-tutorial.md)

### Level 2: Handwritten VF with CCE Intrinsics (Low-Level)

Uses `vlds`, `vsts`, `vadd`, `vmul`, `vcvt`, `vexpdif`, etc. inside `__VEC_SCOPE__`
blocks. You control every instruction, register, and memory access.

```cpp
__VEC_SCOPE__ {
    __ubuf__ float *src = (__ubuf__ float *)(srcOff);
    vector_f32 v_even, v_odd;
    vector_bool preg = pset_b32(PAT_ALL);
    vlds(v_even, v_odd, src, cols, DINTLV_B32, POST_UPDATE);
    vmax(v_max, v_even, v_odd, preg);
    vcmax(v_rowmax, v_max, preg, MODE_ZEROING);
}
```

**When to use**: Custom reduction patterns, fused multi-op kernels, benchmarks,
anything requiring explicit pipeline control.

→ Full guide: [VF Kernel Guide](vf-kernel-guide.md)
→ Working example: [exu_softmax_bench_kernel.cpp](../pto-isa-worktree/tests/npu/a5/src/st/testcase/exu_softmax_bench/exu_softmax_bench_kernel.cpp)
→ Complex real-world example: [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) (MXFP8 quantization with all phases)

---

## Files in This Folder

### [Load Distribution Modes](load-dist-modes.md)
**Purpose**: Complete reference for all 21 VLD `Dist` enum values

**Use when**:
- Choosing the right load mode for a data access pattern
- Understanding how DINTLV, BRC, E2B, UNPK, SPLT work
- Looking up alignment requirements and element counts
- Writing reduction, type conversion, or broadcast patterns

**Key content**:
- Detailed semantics and memory diagrams for every mode
- Alignment table (BRC is element-aligned; everything else is 32B)
- Pattern cookbook: pairwise reduce, scalar broadcast, type narrowing/widening, per-group scaling

**Cross-references**:
- → [architecture/isa-reference.md](../architecture/isa-reference.md) for simulator log representation
- → [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) for real-world usage of DINTLV, BRC, E2B
- → Compiler header: `__clang_cce_vector_intrinsics.h` (`enum class Dist`)

---

### [Store Distribution Modes](store-dist-modes.md)
**Purpose**: Complete reference for all 15 VST `DistVST` enum values

**Use when**:
- Choosing the right store mode (NORM, PK, INTLV, MRG)
- Understanding pack ratios (PK_B32 = 2:1, PK4_B32 = 4:1)
- Understanding the vstus/vstas streaming store pattern
- Understanding the load↔store mode duality table

**Key content**:
- Stores require predicates (unlike loads)
- Pack modes for narrowing stores
- INTLV and MRG modes for interleaving/channel-merge
- ECC read-modify-write penalty on partial stores

---

### [Instruction Families](instruction-families.md)
**Purpose**: Comprehensive table of all A5 (NPU_ARCH 3101) instruction families

**Use when**:
- Looking up which sub-unit (ADD/MUL/LNEXP/SLIDE/LSU/GSU/SFU) an instruction uses
- Checking throughput and latency for cycle estimation
- Determining dual-issue compatibility between instructions
- Planning instruction mix for a kernel loop body

**Key content**:
- All 60+ instructions grouped by sub-unit with throughput/latency
- Quick sub-unit→dual-issue map
- Instruction selection cheat sheet for common tasks
- Scalar-vector variants, predicate ops, memory barriers

---

### [Reduce Patterns](reduce-patterns.md)
**Purpose**: Three reduction families and when to use each

**Use when**:
- Implementing per-row reduce (ND): vcmax, vcadd, vcmin → 1 result per VL
- Implementing per-group reduce: vcgmax, vcgadd → 8 results per VL
- Implementing per-column reduce (DN): vadd, vmax across rows
- Understanding SLIDE vs ADD sub-unit tradeoffs for reduce scheduling

**Key content**:
- VL reduce (vcmax/vcadd/vcmin): semantics, predicate tricks, type cast trick
- Group reduce (vcgmax/vcgadd): DINTLV + vdintlv + vmax + vcgmax pipeline
- DN reduce: element-wise across rows, dual-issue advantage over SLIDE
- Decision table: which reduce for which data shape
- **§4 Optimal group-reduce recipes by dtype** (MX-32, HiFloat-64): per-dtype
  minimal-EXU sequences, LSU/SLIDE cost table, the DINTLV-offload principle,
  decision matrix (B8/B16/B32 × 32/64-elem groups)
- **§5 Optimal row-reduce recipes by axis** (axis-0 column-fold, axis-1 per-row):
  latency-aware cost model, D1 (DINTLV-halve) / D2 (block-store) recipes with
  pseudocode, branch-free tail handling, real-LLM workload mapping (DSV4/Qwen3-Next/
  Kimi-K3), A5/A6 tiling. **Appendix: formal proofs** (P-A0-1 … P-A1-5) of optimality
  and crossovers, derived from validated vmax/vcmax latencies.

---

### [Kernel Writing Rules](kernel-writing-rules.md)
**Purpose**: Cross-cutting optimal-kernel rules (R1-R13), proven and referenced

**Use when**:
- Starting any vector kernel: apply R1-R12 as a checklist
- Deciding unroll width, ISA choice, dependency structure, tail handling, VF/VLOOP fusion
- Identifying whether to optimize EXU vs LSU (roofline)

**Key content**:
- R1 eliminate inter-loop deps (latency≫throughput); R2 minimize SLIDE/EXQ0;
  R3 offload to LSU dist-modes; R4 unroll capped by registers; R5 least-dependency ISA;
  R6 roofline check; R7 branch-free tail; R8 UB/core tiling; R9 never ≥2 PK4_B32/loop;
  R10 VF/VLOOP split-vs-fusion per op-pair (E2E); R11 unroll for dual-issue (2× usually
  saturates); R12 minimize scalar density (static pregs, independent pointers);
  R13 never emit a scalar to track a plt count — let POST_UPDATE own the decrement
- Quick decision flow + cross-refs to the pattern docs with full proofs

---

### [VLoop Steady-State Patterns](vloop-steady-state-patterns.md)
**Purpose**: Consolidated steady-state loop-efficiency rules — unroll, VF/VLOOP split-fusion,
peel iter-0, static-preg tail split, ASU/scalar pressure, register-spill reduction

**Use when**:
- Deciding whether unrolling helps (EXU-underutilized + dep-chain-bound) and how much (2× vs 4×)
- Choosing the unroll *technique* (unroll order × ld/st dist mode × vcvt mode × lane layout)
- Structuring a kernel across the VF ⊃ VLOOP ⊃ loop-body hierarchy (fuse vs split)
- Writing a reduce loop (peel iter-0 vs `vbr(0)`-init), handling tails (static preg + dynamic tail)
- Diagnosing ASU/scalar stalls (`idu_ports_stall.asu`) or register spill (`c_cycle_phy_vreg_stall`)

**Key content**:
- §0 hardware-loop coding preconditions (else the compiler emits a software loop)
- §1 resource budget (EXQ0/EXQ1, LSU, ASU, execution-queue depth 64, register caps 32/8/8/4)
- §2 when unrolling helps/hurts; §3 unroll-technique decision space (dependency-depth framework)
- §4 VF/VLOOP split-and-fusion (3-level hierarchy, fusion vs split drivers, per-op-pair decision)
- §5 peel iter-0; §6 static-preg main + dynamic-preg tail; §7 ASU/scalar pressure (nuanced);
  §8 register-spill reduction; §9 steady-state vloop checklist
- All claims cite a source bench + SoC; unvalidated heuristics flagged `TODO: validate on sim`

**Cross-references**:
- → [kernel-writing-rules.md](kernel-writing-rules.md) R4, R6, R7, R9, R10–R12
- → measured templates in `csjlchen/vf-opt`: `VfFusionOptKernel`, `VfLoopSplitKernel`,
  `DualIssueOptKernel`, `DualIssueUnrollKernel`, `RegPressureOptKernel`, `UnalignCopyOptKernel`

---

### [Intlv/Dintlv Patterns](intlv-dintlv-patterns.md)
**Purpose**: Element-level shuffle patterns for type conversion, upsampling, and reduce pre-processing

**Use when**:
- Preparing data for vcvt channeling (B16→B32, B8→B16)
- Upsampling or duplicating elements before store
- Pairwise pre-reduction before vcgmax
- Understanding DINTLV load (LSU) vs vdintlv instruction (SLIDE) tradeoff

**Key content**:
- vdintlv: even/odd separation, 4-channel deinterleave
- vintlv: scaling duplication, upsampling, index packing
- DINTLV load vs vdintlv: when to use which
- Load-convert-store pipeline optimization (zero SLIDE instructions)

---

### [Intermediate Layouts](intermediate-layouts.md)
**Purpose**: Search the working register layouts *between* the inputs and the output (a candidate family of the
lowering search, not a pattern to apply — the winner is per workload and per architecture)

**Use when**:
- A stage brings several streams (data, another operand, per-group scales) together and packs or widens
- The kernel already normalizes one side (inputs to the reference layout, or a conversion at the end)
- Quantize / dequantize / residual+re-quant / round-trip layouts (A5 measured; A6 cells unverified here)

**Key content**:
- Layout algebra on A5: natural, element even/odd, pair streams, PART channels; scale runs; pack leaves
- What each stream reaches for free (LSU dist-modes) and which conversions cost SLIDE ops
- The derivations that find intermediate layouts (stop halfway, intersect the free sets, move the coldest
  stream, shuffle across two tiles, let the store finish)
- Measured: intermediate best in 17 of 25 A5 problems; a one-end move leads in 6, and in 2 of the 6 no
  intermediate has been built yet; A6 differences
- The `UNPK_B8` + `PART_P0` / `PART_P2` layout of the fp8 / fp4 dequantize kernels (4 measured wins, 3 losses)
- Checklist for the framing step; pitfalls met (PART byte slots, POST_UPDATE offset, packing unit,
  `PART_EVEN` / `PART_ODD` are output positions, INTLV store cost, blind case goldens)

---

### [Strided & Unaligned Access](strided-unaligned-access.md)
**Purpose**: Patterns for non-32B-aligned and strided memory access

**Use when**:
- Writing to non-aligned UB addresses (vstus/vstas)
- Reading from non-aligned UB addresses (vldas/vldus)
- Strided block loading (vsldb — the only predicated load)
- ND→NZ layout transformation (strided store or TMOV)

**Key content**:
- vstus/vstas: alignment register mechanics, accumulate-then-flush pattern
- vldas/vldus: unaligned read pattern
- vsldb: predicated strided load (expensive, prefer alternatives)
- Critical pitfall: total < 32B with vstus/vstas
- Efficiency comparison table for all access patterns

---

### [Compare & Select Patterns](compare-select-patterns.md)
**Purpose**: Branch-free conditional selection and register-level gather/rearrange

**Use when**:
- Implementing conditional logic without branching (compare → select)
- Clamping, NaN handling, piecewise functions
- Small intra-register gathers for byte packing (vselr)
- Block-scoped rearrangement (vselrv2 — **A6-only instruction**; B16, and B8 on A6) with A6 use cases:
  within-block transposes, per-block broadcast, in-register upsample, scale broadcast without `E2B` loads

**Key content**:
- vcmp/vcmps: vector-vector and vector-scalar compare generating predicates
- vsel: per-lane conditional select (ADD sub-unit, dual-issue, 5cy latency)
- vselr: VL-scope gather by index vector (byte-lane packing for B32→B8 conversion)
- vselrv2: block-scoped gather (per-32B-block; A6 only; cost LNQ 10/1 vs vselr 13/4; use cases §4A)
- Efficiency guide: when to use vsel vs predicated operations vs vselr vs vgather2

---

### [Broadcast & Duplicate Patterns](broadcast-duplicate-patterns.md)
**Purpose**: Fill vector registers from a single value — constants, scalars, or vector lanes

**Use when**:
- Broadcasting a compile-time constant to all lanes (vbr — most efficient)
- Broadcasting a runtime scalar with lane masking (vdup/vdups)
- Broadcasting from vector position 0 or last lane (vdup POS_LOWEST/POS_HIGHEST)
- Broadcasting a UB element to a vector (BRC_BX load)

**Key content**:
- vbr: immediate broadcast, no predicate, MOV sub-unit, 5cy
- vdup/vdups/vdupm: predicated broadcast with MODE_ZEROING/MODE_MERGING
- BRC_BX load: single-element broadcast from UB (element-aligned)
- When vmuls/vadds is better than broadcast + vmul/vadd
- Decision tree for choosing broadcast method

---

### [Predicate Patterns](predicate-patterns.md)
**Purpose**: Static and dynamic predicate generation, predicate algebra, performance impact

**Use when**:
- Choosing between static (pset) and dynamic (plt) predicates
- Building complex mask patterns with pintlv/pdintlv
- Understanding the PLT performance cost (scalar overhead, per-iteration penalty)
- Managing PLT counter state (POST_UPDATE copy pitfall)

**Key content**:
- All 15 PAT_* patterns (ALL, ALLF, VL1..128, H, Q, M3, M4)
- PTO wrappers: PSetWithType, PSetTyped, CreatePredicate
- pintlv/pdintlv for alternating, periodic, and composite masks
- pand/por/pxor/pnot predicate algebra
- PLT + POST_UPDATE: counter semantics, scalar overhead quantified
- FA softmax fusion case study: 95% scalar reduction by eliminating dynamic predicates
- Decision guide: static vs dynamic for main loop + tail

**Cross-references**:
- → [fa-softmax-fusion.md](../performance/case-studies/fa-softmax-fusion.md) for quantified PLT overhead

---

### [Index Generation Patterns](index-generation-patterns.md)
**Purpose**: Build index vectors for gather, scatter, and layout transformation

**Use when**:
- Creating ascending/descending index sequences (vci)
- Building strided index patterns (vci + vmuls)
- Constructing composite indices for data layout transformation (ND→ZZ)
- Understanding gather throughput and index optimization strategy

**Key content**:
- vci: ascending/descending index generation (INC_ORDER/DEC_ORDER)
- vci + vmuls: strided patterns, vci + vadds: offset patterns
- Two-component index decomposition (base + offset → BLK + E2B)
- Full ND→ZZ case study from TMov.hpp (8× gather reduction)
- Pattern construction cheat sheet
- GSU throughput: 1 gather/~10 cycles → maximize indices per VL

**Cross-references**:
- → [tquant-mxfp8.md](../pto-isa/instructions/tquant-mxfp8.md) for the full ND→ZZ math
- → [compare-select-patterns.md](compare-select-patterns.md) for vselr using vci-based indices

---

### [Sort Patterns](sort-patterns.md)
**Purpose**: Bitonic sort (vbitsort/VBS32) and 4-way merge sort (vmrgsort4/VMS4) on the SFU

**Use when**:
- Sorting 32-element groups within vector registers
- Merging 2–4 pre-sorted lists into a single sorted output
- Understanding SFU pipeline parallelism with EXU

**Key content**:
- `vbitsort`: 32-element bitonic sort, repeat chunking, NaN padding for tails
- `vmrgsort4`: 4-way merge with exhausted-list suspension and `get_vms4_sr()`
- SFU throughput: VBS32=16cyc/repeat, VMS4=~8cyc, parallel with EXU/LSU
- Sort pipeline: vbitsort → vmrgsort4 for full-array sort

---

### [Convert Patterns](convert-patterns.md)
**Purpose**: All VCVT type conversion families, channeling patterns, and efficiency evaluation

**Use when**:
- Converting between float/int types (f32↔f16, f32→fp8, f16→s8, etc.)
- Understanding EVEN/ODD/P0–P3 channel selection and `vor` merge
- Choosing between EVEN/ODD+vor vs P0+vselr for narrowing
- Evaluating conversion overhead in a fused kernel

**Key content**:
- All 4 VCVT families: VCVTFF, VCVTFI, VCVTIF, VCVTII
- CastMode classification (EXPAND, ROUND, ROUND_SAT, ROUND_PART, etc.)
- 7 conversion patterns with evaluated efficiency
- No hardware merge mode on v3101 — use `vcvt + vor` manually

---

### [POST_UPDATE & Fusion Tradeoffs](post-update-and-fusion-tradeoffs.md)
**Purpose**: POST_UPDATE pointer auto-increment and its impact on VF fusion

**Use when**:
- Deciding between POST_UPDATE and explicit offset calculation
- Understanding why POST_UPDATE prevents compiler auto-fusion
- Writing manually fused kernels that need pointer management

**Key content**:
- All instructions supporting POST_UPDATE (loads, stores, PLT, unaligned, predicates)
- 88% scalar instruction reduction measured in softmax fusion
- Pointer reset pattern for multi-pass kernels
- Decision guide: when to use each approach

---

### [VF Fusion Guide](vf-fusion-guide.md)
**Purpose**: Translate PTO tile-macro sequences into optimal fused CCE vector code

**Use when**:
- Converting a PTO-level kernel to handwritten fused CCE for maximum performance
- Writing register-resident loops that eliminate UB round-trips
- Planning instruction interleaving across FUs for maximum IPC
- Evaluating whether an existing kernel is optimally fused

**Key content**:
- Complete PTO→CCE translation methodology (5 steps)
- PTO macro → CCE instruction mapping table
- Full softmax fusion walkthrough (Phase 1 + Phase 2) with annotated code
- Bottleneck estimation formula for fused kernels
- Common fusion patterns: element-wise chain, reduce+transform, convert+scale
- Kernel efficiency evaluation checklist

**Cross-references**:
- → [fa-softmax-fusion.md](../performance/case-studies/fa-softmax-fusion.md) for measured fusion impact
- → [exu_softmax_bench_kernel.cpp](../pto-isa-worktree/tests/npu/a5/src/st/testcase/exu_softmax_bench/exu_softmax_bench_kernel.cpp) for the reference fused kernel

---

### [VF Kernel Guide](vf-kernel-guide.md)
**Purpose**: End-to-end guide for writing handwritten VF kernels

**Use when**:
- Building a fused multi-op kernel (e.g., softmax, quantization)
- Mixing TLOAD/TSTORE with `__VEC_SCOPE__` blocks
- Planning UB layout, register usage, and synchronization
- Estimating instruction mix and pipeline bottlenecks

**Key content**:
- Kernel anatomy: TLOAD → sync → VF → sync → TSTORE
- UB layout planning and alignment rules
- Register types and predicate setup
- Pipeline sync patterns (set_flag/wait_flag, mem_bar)
- Instruction mix planning with FU throughput table
- Complete softmax, type-conversion, and quantization patterns
- Integration with testcase infrastructure

---

## Architecture Prerequisites

Before writing a kernel, ensure you understand:

> **A6 note**: Points 1–3 below describe **A5**. For **A6 (DavidV121)**: 1 AIC + **1 AIV** per
> core, UB is **384 KB**; vector pipeline has **3 EXUs** (EXU0/EXU1/**EXU2=LNQ**); many
> latencies/throughputs differ. See [a6-core.md](../architecture/a6-core.md),
> [a6-vector-pipeline.md](../architecture/a6-vector-pipeline.md), and
> [a6-case-writing-notes.md](a6-case-writing-notes.md).

1. **AI Core structure**: 1 AIC + 2 AIV per core, UB is 256 KB per AIV (A5)
   → [architecture/a5-core.md](../architecture/a5-core.md) · **A6**: [a6-core.md](../architecture/a6-core.md)

2. **Vector pipeline**: IFU → IDU → OOO → ISU → EXU0/EXU1 + LSU + GSU + SFU (A5)
   → [architecture/a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) · **A6 (3 EXUs)**: [a6-vector-pipeline.md](../architecture/a6-vector-pipeline.md)

3. **Instruction throughput/latency**: VLD=9cy, VADD=6cy, VEXP=13cy lat/4cy thpt FP32 (8cy thpt FP16), etc. (A5)
   → [architecture/a5-vector-pipeline.md](../architecture/a5-vector-pipeline.md) §2.3
   → [instruction-families.md](instruction-families.md) for the complete A5 table
   → **A6**: [a6-vector-pipeline.md](../architecture/a6-vector-pipeline.md) §5 (482-entry table)

4. **Memory model**: GM → DDR → L2 → L1 → UB, tile types (Vec/Mat/Left/Right/Acc)
   → [pto-isa/architecture/INDEX.md](../pto-isa/architecture/INDEX.md)

5. **ISA reference**: Decode simulator log mnemonics and distribution modes
   → [architecture/isa-reference.md](../architecture/isa-reference.md)

6. **Compiler intrinsics header**: For exact function signatures and supported types
   → `__clang_cce_vector_intrinsics.h` (under CANN `tools/bisheng_compiler/lib/clang/*/include/`)

---

## Workflow After Writing

1. **Run**: [Runner Workflow](../workflows/runner.md) — execute on A5 simulator
2. **Debug** (if output wrong): [Debugger Workflow](../workflows/debugger.md) → [debugging/INDEX.md](../debugging/INDEX.md)
3. **Analyze performance**: [Performance INDEX](../performance/INDEX.md)
4. **Compare A2A3 vs A5**: [Comparator Workflow](../workflows/comparator.md)
5. **Measure throughput**: [Measurement INDEX](../measurement/INDEX.md)
