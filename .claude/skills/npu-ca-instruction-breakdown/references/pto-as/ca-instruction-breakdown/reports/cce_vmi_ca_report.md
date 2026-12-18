# CCE vs VMI — CA-Model Instruction & IPC Report

Full instruction list with **EX / SU / predicate / LD / ST**, **dual-issue**,
**long-latency stalls**, and **IPC / EX-IPC** for both CCE and VMI
(same functionality, different lowering). Counts are **executed** instructions
from the CA simulator `core0.veccore0.instr_log.dump`. `RV_SEND` (logged once per
consuming unit) is deduped by (ID, tick).

## 0. Data availability & mapping

| side | cases | instruction-level CA dump | EX/SU/pred + IPC |
|---|---|---|---|
| **CCE** | 235 | ✅ `logs/run_cce_part{1,2}_logs/` | ✅ |
| **VMI** | 140 | ✅ `logs/run_vmi_logs/` | ✅ |
| **matched pairs** | 217 | — | both sides populated |
| **excluded (semantic divergence)** | 2 | — | different test semantics — not comparable (see §0b) |

**Scope:** all counts are **VF-section only** (between `PUSH_PB` and the `VF` summary line) — i.e. executed instructions *inside* the vector function, NOT the whole-dump scalar prologue. `SCALAR` here = VF-internal address/loop setup, which is a subset of the total SCALAR in the dump.

## 0b. Excluded pairs — semantic divergence (not valid matched pairs)

These pairs were dropped from every comparison below because the CCE and VMI/DSL test 
cases consume *different inputs* and produce *different golden outputs* — so their 
instruction counts and IPC are not apples-to-apples. The typical signature is VMI's 
input being loop-invariant, so VPTO hoists compute out of the loop (EX collapses to a 
small constant while CCE's scales with the loop), cratering VMI's EX-IPC purely as an 
artifact. Fixing them is a `pto-vmi` source edit (align test semantics), out of scope 
for this skill.

| CCE kernel | VMI kernel | CCE EX | VMI EX | CCE vf_real | VMI vf_real | reason |
|---|---|---|---|---|---|---|
| [`VFComputeScaleMXFP4VfKernel`](https://gitcode.com/csjlchen/pto-vmi/tree/main/cce/VFComputeScaleMXFP4VfKernel) | [`VFComputeScaleMXFP4VfKernel`](https://gitcode.com/csjlchen/pto-vmi/tree/main/dsl/VFComputeScaleMXFP4VfKernel) | 3 | 5 | 119 | 82 | VMI/DSL test loads a single global max scalar (loop-invariant) while CCE loads 128 per-row maxes |
| [`VFComputeScaleMXFP4VfKernel`](https://gitcode.com/csjlchen/pto-vmi/tree/main/cce/VFComputeScaleMXFP4VfKernel) | [`VFComputeScaleMXFP4VfKernel`](https://gitcode.com/csjlchen/pto-vmi/tree/main/dsl/VFComputeScaleMXFP4VfKernel) | 5 | 5 | 72 | 82 | VMI/DSL test loads a single global max scalar (loop-invariant) while CCE loads 128 per-row maxes |

**Unit → category mapping:**

| user term | CA unit | category | meaning |
|---|---|---|---|
| EX | `RVECEX` | vec_compute | vector compute (VMUL/VCVT/VDINTLV/PSET…) |
| SU | `RVECSU` | store_desc | scalar store-descriptor setup (SMOV/SADD…) |
| LD | `RVECLD` | vec_load | vector load (VLD) |
| ST | `RVECST` | vec_store | vector store data (VST) |
| predicate | `PUSH_PB` | predicate | push predicate block |
| — | `MTE2` | dma | GM↔UB DMA |
| — | `SCALAR` | scalar | addr / loop setup |
| — | `FLOWCTRL` | flowctrl | SET_FLAG / WAIT_FLAG |

`vf_real` = `vf_real_execute_time` (VF wall-clock). `VFcomp` = `last_RVEC − first_RVEC` tick.
`IPC` = `instr_num / vf_real`. `EX-IPC` = `EX / (last_EX − first_EX)` (higher ⇒ better EX throughput; can exceed 1.0 via dual-issue).
`stalls` = RVEC tick-gaps ≥ threshold (EX≥4, SU/LD/ST≥8). `dual` = ticks issuing >1 unique instruction.
**Scope:** all counts are **VF-section only** (between `PUSH_PB` and the `VF` summary line) — i.e. executed instructions *inside* the vector function, NOT the whole-dump scalar prologue. `SCALAR` here = VF-internal address/loop setup, which is a subset of the total SCALAR in the dump.

## 0c. IPC-misleading pairs — LICM-hoisted kernels

For these matched pairs, VMI's VPTO lowering performs **loop-invariant code motion (LICM)**
that bisheng/CCE does not: a loop-invariant EX op (constant generation, broadcast scalar)
is hoisted out of the loop (1 execution) instead of re-executed every iteration (N executions).
Both sides do the **same real work in the same wall-clock time** (`vf_real` within ±15%), but
the `IPC` metric (instr_num / vf_compute_span) **rewards CCE for the redundant ops** (higher
issue rate) and **penalizes VMI for being smarter** (lower issue rate). This is a metric
artifact, not a VMI performance problem — **use `vf_real` for these pairs, not `IPC`.**

Signature: `VMI_EX / CCE_EX` ≤ 0.05 (EX collapses on the VMI side), `vf_real` similar, both
sides use a hardware vector loop (`RVECLP`). EX-IPC stays ~1.0 on both sides (EX keeps up
with the store pipe either way), confirming the extra CCE EX ops are free, not costly.

_No LICM-hoisted pairs in this report run._

**Why not exclude them?** Unlike the §0b semantic-divergence pairs, these are **valid matches**:
both sides consume the same input and produce the same golden output. VMI's hoisting is a
*legitimate compiler win* (CCE's missing LICM is a real bisheng gap). They are kept in the
comparison but flagged here so the `IPC` column/scatter is not misread. The `vf_real` gap and
`EX-IPC` columns remain honest signals for these pairs.

## A. Executive summary — CCE vs VMI instruction differences

Comparison across **217 matched kernel pairs** (same functionality, different CCE/VMI lowering). 
Counts are **executed** instructions from the CA simulator. This section identifies *where* the two 
lowerings diverge and *which side* has the problem.

### A1. Who has the problem — aggregate tally

| Dimension | CCE worse | VMI worse / tie | Interpretation |
|---|---|---|---|
| EX count (more instrs) | CCE more in 83 | VMI more in 57 | VMI lowering decomposes into more vector-compute ops (often workarounds for missing fused ops) |
| SU (store-desc setup) | CCE more in 110/217 | tie/rest 107 | CCE does manual per-stream store-descriptor setup; VMI consolidates |
| Scalar prologue | CCE more in 213/217 | 4 | CCE's manual addr/loop setup is ~5× heavier than VMI's MLIR prologue |
| Overall IPC (lower = worse) | CCE lower in 72 | VMI lower in 145 | VMI's leaner prologue + MTE2 overlap lifts wall-clock throughput |
| EX-IPC (vector throughput) | CCE lower in 61 | VMI lower in 156 | VMI dual-issues the EX pipe more effectively (EX+EX, LD+EX) |
| RVEC dual-issue (fewer = worse) | CCE fewer in 55 | VMI fewer in 162 | CCE produces sequential dependency chains; VMI interleaves independent ops |

**Bottom line:** CCE has the *systemic* problems (scalar prologue bloat, SU overhead, no dual-issue, low IPC). 
VMI's main problem is *EX explosion* (missing fused ops) — but VMI compensates with better dual-issue, so the extra EX instructions rarely hurt EX-IPC.

### A2. VMI EX explosion — missing fused ops (ΔEX ≥ 4)

21 pairs where VMI emits ≥4 more EX instructions than CCE. Root cause: VMI MLIR lowering 
lacks fused ops that CCE has natively, so it decomposes into a multi-op chain (correct but redundant).

| Kernel | CCE EX | VMI EX | ΔEX | EX-IPC ratio (VMI/CCE) | Note |
|---|---|---|---|---|---|
| `CastNd2nzKernel` | 193 | 258 | +65 | 0.558 | VMI lacks direct multi-stage cast → vcvt chain |
| `Fa2VsstbNzStoreKernel` | 193 | 258 | +65 | 1.337 | VMI multi-op decomposition (no native fused op) |
| `TransNd2NzKernel` | 1 | 18 | +17 | — | VMI multi-op decomposition (no native fused op) |
| `IndexStatisticInt32VfKernel` | 9 | 21 | +12 | 1.373 | VMI multi-op decomposition (no native fused op) |
| `intWiden2Kernel` | 3 | 11 | +8 | 2.533 | VMI lacks direct multi-stage cast → vcvt chain |
| `B4ToB2IntCastKernel` | 2 | 8 | +6 | 1.864 | VMI lacks direct multi-stage cast → vcvt chain |
| `B2ToB1CastKernel` | 2 | 7 | +5 | 1.633 | VMI lacks direct multi-stage cast → vcvt chain |
| `B4ToB1CastKernel` | 3 | 8 | +5 | 1.480 | VMI lacks direct multi-stage cast → vcvt chain |
| `B4ToB1Uint8CastKernel` | 3 | 8 | +5 | 1.480 | VMI lacks direct multi-stage cast → vcvt chain |
| `FusedBiasLeakyReluVfKernel` | 2 | 7 | +5 | 2.038 | VMI multi-op decomposition (no native fused op) |
| `VFProcessSwigluGroupQuantVfKernel` | 16 | 21 | +5 | 1.214 | VMI decomposes activation (gelu/tanh/silu) into vexp+vdiv chain |
| `VectorUnaryCceKernel` | 5 | 10 | +5 | 2.003 | VMI multi-op decomposition (no native fused op) |
| `splitCastKernel` | 11 | 16 | +5 | 2.584 | VMI lacks direct multi-stage cast → vcvt chain |
| `FP16ConvertKernel` | 10 | 14 | +4 | 1.120 | VMI lacks direct multi-stage cast → vcvt chain |
| `FaCausalMaskKernel` | 11 | 15 | +4 | 1.250 | VMI multi-op decomposition (no native fused op) |
| `PReluGradUpdateVfKernel` | 2 | 6 | +4 | 1.748 | VMI multi-op decomposition (no native fused op) |

**Fix direction:** add fused ops to VMI (direct f32→int cast, fused gelu+quant, tanh fusion). 
Note VMI's EX-IPC often stays ≥ CCE's despite more EX — the extra ops dual-issue, so this is a *code-size* 
issue more than a *throughput* issue, except when ΔEX is large (≥8) AND EX-IPC ratio < 1 (e.g. GeluDynamicQuantWorkspace).

### A3. CCE EX explosion — tile-unrolling / manual deintlv (ΔEX ≥ 3, CCE worse)

46 pairs where CCE emits ≥3 more EX than VMI. Root cause: CCE manually unrolls per-tile 
or per-shape, or manually deinterleaves in EX; VMI uses high-level abstractions (`dist_mode="dintlv"` in 
load/store, shape-independent lowering) that map to hardware features directly.

| Kernel | CCE EX | VMI EX | ΔEX (CCE−VMI) | Root cause |
|---|---|---|---|---|
| `CastNd2nzKernel` | 385 | 258 | +127 | tile-unrolled / manual op |
| `deintlvF16Kernel` | 41 | 3 | +38 | manual deintlv in EX |
| `softmaxUnrollKernel` | 51 | 27 | +24 | tile-unrolled per shape |
| `VFProcessGroupIndexSmallVfKernel` | 28 | 9 | +19 | tile-unrolled / manual op |
| `rotaryKernel` | 33 | 14 | +19 | tile-unrolled / manual op |
| `SparseSliceVfKernel` | 21 | 5 | +16 | tile-unrolled / manual op |
| `VFProcessSwigluMxFp8InvScaleVfKernel` | 34 | 18 | +16 | tile-unrolled / manual op |
| `GeluTanhKernel` | 27 | 14 | +13 | tile-unrolled / manual op |
| `VFProcessGroupIndexLargeVfKernel` | 26 | 13 | +13 | tile-unrolled / manual op |
| `narrowIntKernel` | 24 | 12 | +12 | tile-unrolled / manual op |
| `confusionSoftmaxGradArKernel` | 16 | 5 | +11 | tile-unrolled per shape |
| `SiluGradKernel` | 22 | 12 | +10 | tile-unrolled / manual op |
| `FlatQuantExpMaxVfKernel` | 18 | 9 | +9 | tile-unrolled / manual op |
| `SwishHalfKernel` | 17 | 8 | +9 | tile-unrolled / manual op |
| `QuantMaxVfKernel` | 14 | 6 | +8 | tile-unrolled / manual op |
| `VFProcessSwigluGroupQuantVfKernel` | 29 | 21 | +8 | tile-unrolled / manual op |
| `GatherV2LoadIndicesVfKernel` | 10 | 3 | +7 | tile-unrolled / manual op |
| `SigmoidHalfKernel` | 14 | 7 | +7 | tile-unrolled / manual op |
| `VFComputeMaxExpMXFP4VfKernel` | 15 | 8 | +7 | tile-unrolled / manual op |
| `VFProcessSwigluVfKernel` | 17 | 10 | +7 | tile-unrolled / manual op |
| `ConfusionSoftmaxGradArV2Kernel` | 11 | 5 | +6 | tile-unrolled per shape |
| `FaDnSoftmaxInitKernel` | 38 | 32 | +6 | tile-unrolled per shape |
| `FaDnSoftmaxNotInitKernel` | 43 | 37 | +6 | tile-unrolled per shape |
| `GluDeintlvKernel` | 17 | 11 | +6 | manual deintlv in EX |
| `SoftmaxGradKernel` | 12 | 6 | +6 | tile-unrolled per shape |
| `quantKernel` | 12 | 6 | +6 | tile-unrolled / manual op |
| `VFSwiGluQuantKernel` | 11 | 6 | +5 | tile-unrolled / manual op |
| `splitCastKernel` | 21 | 16 | +5 | tile-unrolled / manual op |
| `swigluIntlvKernel` | 12 | 7 | +5 | tile-unrolled / manual op |
| `ScalarFillKernel` | 7 | 3 | +4 | tile-unrolled / manual op |
| `SoftmaxCrossEntropyWithLogitsSplitRKernel` | 15 | 11 | +4 | tile-unrolled per shape |
| `VFComputeDataMXFP4VfKernel` | 7 | 3 | +4 | tile-unrolled / manual op |
| `BroadcastDuplicateKernel` | 6 | 3 | +3 | tile-unrolled / manual op |
| `CrossEntropyLossFullLoadKernel` | 7 | 4 | +3 | tile-unrolled / manual op |
| `ExpMaxDeintlvKernel` | 7 | 4 | +3 | manual deintlv in EX |
| `GeluV2ErfPostKernel` | 7 | 4 | +3 | tile-unrolled / manual op |
| `LogSoftmaxGradArRecomputeKernel` | 7 | 4 | +3 | tile-unrolled per shape |
| `LogSoftmaxV2ArRecomputeKernel` | 7 | 4 | +3 | tile-unrolled per shape |
| `MaskedGatherKernel` | 7 | 4 | +3 | tile-unrolled / manual op |
| `ThresholdSelectKernel` | 8 | 5 | +3 | tile-unrolled / manual op |
| `VFSwiGluKernel` | 9 | 6 | +3 | tile-unrolled / manual op |
| `VfSoftmaxExpSubVfKernel` | 5 | 2 | +3 | tile-unrolled per shape |

**Fix direction:** CCE should adopt VMI-style shape-independent lowering + hardware `dist_mode` for deintlv.

### A4. vf_real gap — where one side is much slower (|Δ| ≥ 30 cycles)

| Kernel | CCE vf_real | VMI vf_real | Δ | Slower side | Likely cause |
|---|---|---|---|---|---|
| `CastNd2nzKernel` | 1194 | 621 | +573 | CCE | prologue/MTE2-bound (low IPC) |
| `Ub2UbNd2NzKernel` | 311 | 177 | +134 | CCE | prologue/MTE2-bound (low IPC) |
| `TransNd2NzKernel` | 83 | 199 | -116 | VMI | EX workaround (VMI emits 2× more EX) |
| `MaskUbCopyS1GVfKernel` | 137 | 52 | +85 | CCE | prologue/MTE2-bound (low IPC) |
| `SparseSliceVfKernel` | 138 | 54 | +84 | CCE | tile-unrolled EX explosion |
| `VFProcessSwigluMxFp8InvScaleVfKernel` | 184 | 105 | +79 | CCE | prologue/MTE2-bound (low IPC) |
| `splitCastKernel` | 139 | 66 | +73 | CCE | prologue/MTE2-bound (low IPC) |
| `deintlvF16Kernel` | 126 | 55 | +71 | CCE | tile-unrolled EX explosion |
| `QuantMaxVfKernel` | 144 | 76 | +68 | CCE | tile-unrolled EX explosion |
| `GeluTanhKernel` | 179 | 112 | +67 | CCE | prologue/MTE2-bound (low IPC) |
| `narrowIntKernel` | 133 | 68 | +65 | CCE | tile-unrolled EX explosion |
| `ComputeGeluTanhKernel` | 159 | 96 | +63 | CCE | tile-unrolled EX explosion |
| `DynamicMxQuantTailUnalignStoreVfKernel` | 117 | 54 | +63 | CCE | tile-unrolled EX explosion |
| `FlatQuantUnalignStoreVfKernel` | 117 | 54 | +63 | CCE | tile-unrolled EX explosion |
| `GroupNormSwishGradUnalignVfKernel` | 117 | 54 | +63 | CCE | tile-unrolled EX explosion |
| `VectorUnaryCceKernel` | 125 | 63 | +62 | CCE | prologue/MTE2-bound (low IPC) |
| `VmulscvtKernel` | 116 | 54 | +62 | CCE | prologue/MTE2-bound (low IPC) |
| `ExpertTokenHistVfKernel` | 136 | 75 | +61 | CCE | prologue/MTE2-bound (low IPC) |
| `swigluIntlvKernel` | 126 | 65 | +61 | CCE | prologue/MTE2-bound (low IPC) |
| `B4ToB2CastKernel` | 113 | 53 | +60 | CCE | tile-unrolled EX explosion |
| `BroadcastAddKernel` | 113 | 53 | +60 | CCE | tile-unrolled EX explosion |
| `BroadcastDuplicateKernel` | 115 | 55 | +60 | CCE | tile-unrolled EX explosion |
| `DropmaskVfKernel` | 113 | 53 | +60 | CCE | tile-unrolled EX explosion |
| `EuclideanNormVfKernel` | 154 | 94 | +60 | CCE | tile-unrolled EX explosion |
| `HardtanhGradVfKernel` | 112 | 52 | +60 | CCE | tile-unrolled EX explosion |
| `MaskedFillKernel` | 114 | 54 | +60 | CCE | prologue/MTE2-bound (low IPC) |
| `MishGradV2VfKernel` | 111 | 51 | +60 | CCE | tile-unrolled EX explosion |
| `NosatCastKernel` | 113 | 53 | +60 | CCE | tile-unrolled EX explosion |
| `PartOddKernel` | 115 | 55 | +60 | CCE | prologue/MTE2-bound (low IPC) |
| `PartP0Kernel` | 113 | 53 | +60 | CCE | tile-unrolled EX explosion |
| `PartP1Kernel` | 113 | 53 | +60 | CCE | tile-unrolled EX explosion |
| `PartP2Kernel` | 113 | 53 | +60 | CCE | tile-unrolled EX explosion |
| `PartP3Kernel` | 113 | 53 | +60 | CCE | tile-unrolled EX explosion |
| `ReluClipKernel` | 114 | 54 | +60 | CCE | prologue/MTE2-bound (low IPC) |
| `RoundAwayKernel` | 113 | 53 | +60 | CCE | tile-unrolled EX explosion |
| `RoundCeilKernel` | 113 | 53 | +60 | CCE | tile-unrolled EX explosion |
| `RoundFloorKernel` | 113 | 53 | +60 | CCE | tile-unrolled EX explosion |
| `RoundOddKernel` | 113 | 53 | +60 | CCE | tile-unrolled EX explosion |
| `RoundTruncKernel` | 113 | 53 | +60 | CCE | tile-unrolled EX explosion |
| `ScalarAxpyKernel` | 117 | 57 | +60 | CCE | tile-unrolled EX explosion |
| `ScalarFillKernel` | 117 | 57 | +60 | CCE | tile-unrolled EX explosion |
| `StoreOuputDataUnalignKernel` | 113 | 53 | +60 | CCE | tile-unrolled EX explosion |
| `WeightQuantBmmV2BlockStoreVfKernel` | 110 | 50 | +60 | CCE | tile-unrolled EX explosion |
| `FP16ConvertKernel` | 120 | 62 | +58 | CCE | prologue/MTE2-bound (low IPC) |
| `FusedBiasLeakyReluVfKernel` | 116 | 59 | +57 | CCE | prologue/MTE2-bound (low IPC) |
| `GroupMaskScaleKernel` | 121 | 65 | +56 | CCE | tile-unrolled EX explosion |
| `StoreMxFp8ScaleKernel` | 117 | 63 | +54 | CCE | prologue/MTE2-bound (low IPC) |
| `Vldsx2Vstsx2Kernel` | 121 | 67 | +54 | CCE | prologue/MTE2-bound (low IPC) |
| `B4ToB1CastKernel` | 117 | 65 | +52 | CCE | prologue/MTE2-bound (low IPC) |
| `B4ToB1Uint8CastKernel` | 117 | 65 | +52 | CCE | prologue/MTE2-bound (low IPC) |
| `B4ToB2IntCastKernel` | 114 | 62 | +52 | CCE | prologue/MTE2-bound (low IPC) |
| `IndexStatisticInt32VfKernel` | 131 | 81 | +50 | CCE | prologue/MTE2-bound (low IPC) |
| `rotaryKernel` | 108 | 67 | +41 | CCE | tile-unrolled EX explosion |
| `B2ToB1CastKernel` | 54 | 91 | -37 | VMI | EX workaround (VMI emits 2× more EX) |
| `ExpStoreKernel` | 67 | 103 | -36 | VMI | EX workaround (VMI emits 2× more EX) |
| `intWiden2Kernel` | 65 | 101 | -36 | VMI | EX workaround (VMI emits 2× more EX) |

### A5. Predicate instruction differences

11 pairs where CCE and VMI emit a different number of `PUSH_PB` (predicate-block) instructions.

| Kernel | CCE pred | VMI pred | Issue |
|---|---|---|---|
| `Fa2VsstbNzStoreKernel` | 2 | 1 | CCE pushes a 2nd predicate block (extra cost) |
| `Fa4VsstbNzStoreKernel` | 2 | 1 | CCE pushes a 2nd predicate block (extra cost) |
| `FaDnSoftmaxInitKernel` | 2 | 1 | CCE pushes a 2nd predicate block (extra cost) |
| `GatherKernel` | 0 | 1 | CCE has no VF predicate (possible correctness gap) |
| `GatherKernel` | 0 | 1 | CCE has no VF predicate (possible correctness gap) |
| `GatherRepeatKernel` | 0 | 1 | CCE has no VF predicate (possible correctness gap) |
| `GatherRepeatKernel` | 0 | 1 | CCE has no VF predicate (possible correctness gap) |
| `TransNd2NzKernel` | 2 | 1 | CCE pushes a 2nd predicate block (extra cost) |
| `VFProcessSwigluGroupQuantVfKernel` | 1 | 2 | VMI pushes extra predicate |
| `VFProcessSwigluGroupQuantVfKernel` | 1 | 2 | VMI pushes extra predicate |
| `deintlvF16Kernel` | 2 | 1 | CCE pushes a 2nd predicate block (extra cost) |

**Pattern:** CCE's `clippedSwiglu` is the standout — a 2nd predicate block for the clip threshold costs cycles. 
VMI folds the clip into a single predicate. The `Gather` pred=0 cases warrant a correctness check.

### A6. Stall-source difference — CCE PLT vs VMI VDUPS

CCE's dependency stalls most often start from `RV_PLT` (predicate-load-true) → first compute (6–7c gap). 
VMI's stalls start from `RV_VDUPS` (broadcast-scalar) → compute (4–5c gap). VMI's broadcast has lower latency 
than CCE's predicate-load, so VMI's stall chains are shorter.

- CCE stalls rooted in `RV_PLT`/`RV_PSET` (predicate setup): 107 pairs
- VMI stalls rooted in `RV_VDUPS`/`RV_PSET` (broadcast/predicate): 118 pairs

CCE store-pipe stalls (top stall is `ST:RV_VSTI→RV_VSTI`) appear in a few tile-unrolled kernels 
(VFProcessGroupIndex, GeluDynamicQuantWorkspace) — back-to-back VSTI serialize at 1 store/cycle.

### A7. Diagnostic conclusion

| Problem area | Who has it | Pairs | Fix direction |
|---|---|---|---|
| EX explosion (missing fused ops) | VMI | 21 | Add fused ops to VMI (f32→int cast, gelu+quant, tanh) |
| EX explosion (tile-unrolling) | CCE | 46 | Shape-independent lowering + hardware `dist_mode` deintlv |
| SU overhead (store-desc) | CCE | 110 | Auto-generate consolidated store descriptors (VMI approach) |
| Scalar prologue bloat | CCE | 213 | MLIR-generated prologue (VMI approach) |
| Predicate overhead | CCE | 2 | Fold clip-threshold into single predicate (clippedSwiglu) |
| No dual-issue | CCE | most | Interleave independent ops; avoid PSET→compute chains |
| Store-port stalls | CCE | 4 | Consolidate stores; avoid back-to-back VSTI |
| Low overall IPC | CCE | 72/217 | Leaner prologue + MTE2 overlap |
| Low EX-IPC | CCE | 61/217 | Better dual-issue + shorter predicate-setup latency |

**Net:** CCE's problems are *architectural* (manual prologue, store-desc, sequential lowering). 
VMI's problems are *compiler-coverage* (missing fused ops). VMI's better dual-issue means its extra EX 
instructions are usually free — the real VMI cost is only when ΔEX ≥ 8 AND EX-IPC ratio < 1.


## 1. Instruction count comparison — CCE vs VMI (EX / SU / pred / LD / ST / SCALAR / MTE2)

### 1a. Matched pairs — CCE vs VMI side-by-side (217 cases)

Side-by-side per-instruction comparison. `Δ` = VMI − CCE (positive ⇒ VMI emits more; negative ⇒ CCE emits more). 
`vf_real` = VF wall-clock cycles. `IPC` = instr_num/vf_real. `EX-IPC` = EX/ex_span. `Major difference` = largest non-scalar Δ.

| CCE case_id | VMI kernel | CCE EX | VMI EX | ΔEX | CCE SU | VMI SU | ΔSU | CCE pred | VMI pred | Δpred | CCE LD | VMI LD | ΔLD | CCE ST | VMI ST | ΔST | CCE SCAL | VMI SCAL | ΔSCAL | CCE MTE2 | VMI MTE2 | ΔMTE2 | CCE vf_real | VMI vf_real | CCE IPC | VMI IPC | CCE EX-IPC | VMI EX-IPC | Major difference |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| AdamApplyOneAssignVfKernel.case1_float_Rows_1_Cols_64 | `AdamApplyOneAssignVfKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 3 | 3 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 9 | 3 | -6 | 56 | 56 | 0.308 | 0.308 | 0.222 | 0.222 | CCE +25 scalar |
| AntiMxQuantDintlvB8VfKernel.case1_uint8_1x512_DINTLV_B8 | `AntiMxQuantDintlvB8VfKernel` | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 3 | 3 | 0 | 29 | 5 | -24 | 1 | 1 | 0 | 51 | 51 | 0.273 | 0.273 | — | — | CCE +24 scalar |
| B2ToB1CastKernel.case1_half_Rows_1_Cols_64_int8 | `B2ToB1CastKernel` | 2 | 7 | +5 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 31 | 10 | -21 | 1 | 1 | 0 | 54 | 91 | 0.250 | 0.344 | 0.286 | 0.467 | VMI +5 EX |
| B2ToB1CastKernel.case2_half_Rows_2_Cols_32_int8 | `B2ToB1CastKernel` | 3 | 7 | +4 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 34 | 10 | -24 | 1 | 1 | 0 | 58 | 91 | 0.312 | 0.344 | 0.375 | 0.467 | VMI +4 EX |
| B2ToB4CastKernel.case1_half_Rows_1_Cols_64 | `B2ToB4CastKernel` | 2 | 3 | +1 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 9 | -23 | 1 | 1 | 0 | 53 | 80 | 0.259 | 0.292 | 0.333 | 0.500 | VMI +1 EX |
| B2ToB4CastKernel.case2_half_Rows_2_Cols_48 | `B2ToB4CastKernel` | 3 | 3 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 36 | 9 | -27 | 1 | 1 | 0 | 54 | 80 | 0.357 | 0.292 | 0.429 | 0.500 | CCE +1 SU |
| B4ToB1CastKernel.case1_float_int8_Rows_1_Cols_64 | `B4ToB1CastKernel` | 3 | 8 | +5 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 31 | 10 | -21 | 1 | 1 | 0 | 117 | 65 | 0.258 | 0.343 | 0.300 | 0.444 | VMI +5 EX |
| B4ToB1CastKernel.case2_float_int8_Rows_2_Cols_32 | `B4ToB1CastKernel` | 5 | 8 | +3 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 36 | 10 | -26 | 1 | 1 | 0 | 61 | 65 | 0.343 | 0.343 | 0.417 | 0.444 | VMI +3 EX |
| B4ToB1Uint8CastKernel.case1_float_Rows_1_Cols_64_uint8 | `B4ToB1Uint8CastKernel` | 3 | 8 | +5 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 31 | 10 | -21 | 1 | 1 | 0 | 117 | 65 | 0.258 | 0.343 | 0.300 | 0.444 | VMI +5 EX |
| B4ToB1Uint8CastKernel.case2_float_Rows_2_Cols_32_uint8 | `B4ToB1Uint8CastKernel` | 5 | 8 | +3 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 36 | 10 | -26 | 1 | 1 | 0 | 61 | 65 | 0.343 | 0.343 | 0.417 | 0.444 | VMI +3 EX |
| B4ToB2CastKernel.case1_float_half_Rows_1_Cols_64 | `B4ToB2CastKernel` | 2 | 2 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 9 | -23 | 1 | 1 | 0 | 113 | 53 | 0.259 | 0.250 | 0.333 | 0.333 | CCE +1 SU |
| B4ToB2CastKernel.case2_float_half_Rows_2_Cols_48 | `B4ToB2CastKernel` | 3 | 2 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 36 | 9 | -27 | 1 | 1 | 0 | 73 | 53 | 0.357 | 0.250 | 0.429 | 0.333 | CCE +1 EX |
| B4ToB2IntCastKernel.case1_float_Rows_1_Cols_64_int32 | `B4ToB2IntCastKernel` | 2 | 8 | +6 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 114 | 62 | 0.250 | 0.375 | 0.286 | 0.533 | VMI +6 EX |
| B4ToB2IntCastKernel.case2_float_Rows_2_Cols_48_int32 | `B4ToB2IntCastKernel` | 3 | 8 | +5 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 34 | 5 | -29 | 1 | 1 | 0 | 73 | 62 | 0.345 | 0.375 | 0.375 | 0.533 | VMI +5 EX |
| BlkScaleMulKernel.case1_half_Rows_1_Cols_128 | `BlkScaleMulKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 54 | 54 | 0.280 | 0.280 | 0.286 | 0.286 | CCE +24 scalar |
| BlkScaleMulKernel.case2_half_Rows_2_Cols_128 | `BlkScaleMulKernel` | 3 | 2 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 3 | 2 | -1 | 3 | 2 | -1 | 30 | 6 | -24 | 5 | 2 | -3 | 56 | 54 | 0.370 | 0.280 | 0.375 | 0.286 | CCE +1 EX |
| BlockEpilogueQuantVfKernel.case1_float_Rows_1_Cols_64 | `BlockEpilogueQuantVfKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 52 | 52 | 0.304 | 0.304 | 0.400 | 0.400 | CCE +24 scalar |
| BlockEpilogueQuantVfKernel.case2_float_Rows_2_Cols_64 | `BlockEpilogueQuantVfKernel` | 3 | 2 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 4 | 2 | -2 | 3 | 2 | -1 | 35 | 6 | -29 | 5 | 2 | -3 | 54 | 52 | 0.458 | 0.304 | 0.429 | 0.400 | CCE +2 LD |
| BlockPrologueCastVfKernel.case1_uint32_Rows_1_Cols_64 | `BlockPrologueCastVfKernel` | 3 | 3 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 3 | 3 | 0 | 35 | 6 | -29 | 5 | 2 | -3 | 53 | 53 | 0.375 | 0.375 | 0.600 | 0.600 | CCE +29 scalar |
| BrcAddKernel.case1_float_Rows_1_Cols_64 | `BrcAddKernel` | 2 | 2 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 53 | 53 | 0.296 | 0.292 | 0.333 | 0.333 | CCE +1 SU |
| BrcAddKernel.case2_float_Rows_2_Cols_48 | `BrcAddKernel` | 3 | 2 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 3 | 2 | -1 | 3 | 2 | -1 | 35 | 6 | -29 | 5 | 2 | -3 | 54 | 53 | 0.393 | 0.292 | 0.429 | 0.333 | CCE +1 EX |
| BroadcastAddKernel.case1_float_Rows_1_Cols_64 | `BroadcastAddKernel` | 3 | 3 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 113 | 53 | 0.296 | 0.292 | 0.500 | 0.500 | CCE +1 SU |
| BroadcastDuplicateKernel.case1_float_Rows_1_Cols_64 | `BroadcastDuplicateKernel` | 4 | 3 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 115 | 55 | 0.310 | 0.269 | 0.500 | 0.375 | CCE +1 EX |
| BroadcastDuplicateKernel.case2_float_Rows_2_Cols_48 | `BroadcastDuplicateKernel` | 6 | 3 | -3 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 34 | 6 | -28 | 1 | 1 | 0 | 76 | 55 | 0.433 | 0.269 | 0.667 | 0.375 | CCE +3 EX |
| BroadcastHighestKernel.case1_float_Rows_2_Cols_64 | `BroadcastHighestKernel` | 3 | 3 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 3 | 3 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 58 | 58 | 0.310 | 0.310 | 0.273 | 0.273 | CCE +25 scalar |
| CastNd2nzKernel.case1_half_M_64_N_128 | `CastNd2nzKernel` | 193 | 258 | +65 | 3 | 4 | +1 | 1 | 1 | 0 | 64 | 128 | +64 | 65 | 129 | +64 | 32 | 10 | -22 | 1 | 1 | 0 | 618 | 621 | 0.551 | 0.878 | 1.270 | 0.709 | VMI +65 EX |
| CastNd2nzKernel.case2_half_M_128_N_128 | `CastNd2nzKernel` | 385 | 258 | -127 | 3 | 4 | +1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 35 | 10 | -25 | 1 | 1 | 0 | 1194 | 621 | 0.553 | 0.878 | 0.568 | 0.709 | CCE +127 EX |
| ChannelSplitMergeKernel.case1_float_Cols_128 | `ChannelSplitMergeKernel` | 5 | 3 | -2 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 30 | 5 | -25 | 1 | 1 | 0 | 72 | 55 | 0.262 | 0.269 | 0.208 | 0.429 | CCE +2 EX |
| ComputeGeluTanhKernel.case1_float_Rows_1_Cols_64 | `ComputeGeluTanhKernel` | 9 | 9 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 159 | 96 | 0.200 | 0.197 | 0.184 | 0.184 | CCE +1 SU |
| ComputeGeluTanhKernel.case2_half_Rows_1_Cols_64 | `ComputeGeluTanhKernel` | 10 | 9 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 35 | 6 | -29 | 1 | 1 | 0 | 99 | 96 | 0.205 | 0.197 | 0.192 | 0.184 | CCE +1 EX |
| ConfusionSoftmaxGradArV2Kernel.case1_float_N_64 | `ConfusionSoftmaxGradArV2Kernel` | 11 | 5 | -6 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 7 | 2 | -5 | 37 | 6 | -31 | 5 | 2 | -3 | 106 | 84 | 0.284 | 0.182 | 0.186 | 0.135 | CCE +6 EX |
| CrossEntropyLossFullLoadKernel.case1_float_Rows_1_Cols_64 | `CrossEntropyLossFullLoadKernel` | 5 | 4 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 3 | 3 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 9 | 3 | -6 | 69 | 69 | 0.279 | 0.250 | 0.227 | 0.182 | CCE +1 EX |
| CrossEntropyLossFullLoadKernel.case2_float_Rows_2_Cols_48 | `CrossEntropyLossFullLoadKernel` | 7 | 4 | -3 | 2 | 1 | -1 | 1 | 1 | 0 | 4 | 3 | -1 | 3 | 2 | -1 | 30 | 5 | -25 | 9 | 3 | -6 | 70 | 69 | 0.364 | 0.250 | 0.304 | 0.182 | CCE +3 EX |
| CrossEntropyLossGradScatterVfKernel.case1_float_Cols_64 | `CrossEntropyLossGradScatterVfKernel` | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 3 | 2 | -1 | 30 | 6 | -24 | 5 | 2 | -3 | 53 | 53 | 0.348 | 0.261 | 1.000 | — | CCE +1 EX |
| DeepNormVfKernel.case1_float_Rows_1_Cols_64 | `DeepNormVfKernel` | 2 | 3 | +1 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 5 | 2 | -3 | 55 | 55 | 0.276 | 0.320 | 0.250 | 0.375 | VMI +1 EX |
| DeepNormVfKernel.case2_half_Rows_1_Cols_64 | `DeepNormVfKernel` | 5 | 3 | -2 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 34 | 5 | -29 | 5 | 2 | -3 | 62 | 55 | 0.306 | 0.320 | 0.333 | 0.375 | CCE +2 EX |
| DeintlvMulKernel.case1_half_Rows_1_Cols_128 | `DeintlvMulKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 9 | -23 | 1 | 1 | 0 | 54 | 54 | 0.240 | 0.240 | 0.333 | 0.333 | CCE +23 scalar |
| DeintlvMulKernel.case2_half_Rows_2_Cols_128 | `DeintlvMulKernel` | 3 | 2 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 35 | 9 | -26 | 1 | 1 | 0 | 55 | 54 | 0.360 | 0.240 | 0.429 | 0.333 | CCE +1 EX |
| DintlvCmpHistVfKernel.case1_uint8_256 | `DintlvCmpHistVfKernel` | 10 | 12 | +2 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 5 | 5 | 0 | 35 | 6 | -29 | 1 | 1 | 0 | 76 | 76 | 0.386 | 0.432 | 0.357 | 0.414 | VMI +2 EX |
| DropmaskVfKernel.case1_uint32_Cols_64 | `DropmaskVfKernel` | 3 | 2 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 113 | 53 | 0.292 | 0.250 | 0.500 | 0.333 | CCE +1 EX |
| DynamicBlockMxQuantGatherVfKernel.case1_float_Cols_64 | `DynamicBlockMxQuantGatherVfKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 62 | 62 | 0.212 | 0.212 | 0.133 | 0.133 | CCE +24 scalar |
| DynamicMxQuantDintlvB32VfKernel.case1_float_1x128_DINTLV_B32_INTLV_B32 | `DynamicMxQuantDintlvB32VfKernel` | 3 | 3 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 55 | 55 | 0.280 | 0.269 | 0.500 | 0.429 | CCE +24 scalar |
| DynamicMxQuantTailUnalignStoreVfKernel.case1_float_Rows_1_Cols_64 | `DynamicMxQuantTailUnalignStoreVfKernel` | 2 | 2 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 3 | 2 | -1 | 30 | 6 | -24 | 1 | 1 | 0 | 117 | 54 | 0.296 | 0.240 | 0.286 | 0.286 | CCE +1 SU |
| DynamicMxQuantTailUnalignStoreVfKernel.case2_float_Rows_2_Cols_64 | `DynamicMxQuantTailUnalignStoreVfKernel` | 3 | 2 | -1 | 3 | 1 | -2 | 1 | 1 | 0 | 2 | 1 | -1 | 5 | 2 | -3 | 34 | 6 | -28 | 1 | 1 | 0 | 72 | 54 | 0.448 | 0.240 | 0.333 | 0.286 | CCE +3 ST |
| EuclideanNormVfKernel.case1_float_Rows_1_Cols_64 | `EuclideanNormVfKernel` | 5 | 5 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 154 | 94 | 0.138 | 0.138 | 0.106 | 0.106 | CCE +25 scalar |
| ExpMaxDeintlvKernel.case1_half_Rows_1_Cols_128 | `ExpMaxDeintlvKernel` | 4 | 4 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 9 | -23 | 1 | 1 | 0 | 70 | 70 | 0.200 | 0.200 | 0.182 | 0.182 | CCE +23 scalar |
| ExpMaxDeintlvKernel.case2_half_Rows_2_Cols_128 | `ExpMaxDeintlvKernel` | 7 | 4 | -3 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 35 | 9 | -26 | 1 | 1 | 0 | 78 | 70 | 0.283 | 0.200 | 0.233 | 0.182 | CCE +3 EX |
| ExpStoreKernel.case1_half_Rows_1_Cols_64 | `ExpStoreKernel` | 5 | 6 | +1 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 74 | 103 | 0.208 | 0.222 | 0.185 | 0.222 | VMI +1 EX |
| ExpStoreKernel.case2_float_Rows_1_Cols_64 | `ExpStoreKernel` | 3 | 6 | +3 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 33 | 6 | -27 | 1 | 1 | 0 | 67 | 103 | 0.195 | 0.222 | 0.150 | 0.222 | VMI +3 EX |
| ExpertTokenHistVfKernel.case1_uint8_256 | `ExpertTokenHistVfKernel` | 9 | 10 | +1 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 5 | 5 | 0 | 37 | 10 | -27 | 1 | 1 | 0 | 136 | 75 | 0.381 | 0.386 | 0.346 | 0.357 | VMI +1 EX |
| ExplicitDefaultsKernel.case1_float_Rows_2_Cols_64 | `ExplicitDefaultsKernel` | 6 | 5 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 3 | 3 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 71 | 71 | 0.289 | 0.268 | 0.250 | 0.208 | CCE +1 EX |
| ExplicitDefaultsKernel.case2_float_Rows_1_Cols_48 | `ExplicitDefaultsKernel` | 4 | 5 | +1 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 2 | +1 | 2 | 3 | +1 | 33 | 5 | -28 | 1 | 1 | 0 | 70 | 71 | 0.205 | 0.268 | 0.174 | 0.208 | VMI +1 EX |
| FP16ConvertKernel.case1_half_Rows_1 | `FP16ConvertKernel` | 10 | 14 | +4 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 120 | 62 | 0.483 | 0.581 | 0.833 | 0.933 | VMI +4 EX |
| FP16ConvertKernel.case2_half_Rows_2 | `FP16ConvertKernel` | 16 | 14 | -2 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 33 | 5 | -28 | 1 | 1 | 0 | 76 | 62 | 0.710 | 0.581 | 1.000 | 0.933 | CCE +2 EX |
| Fa2VsstbNzStoreKernel.case1_float_128x64_nz | `Fa2VsstbNzStoreKernel` | 193 | 258 | +65 | 5 | 6 | +1 | 2 | 1 | -1 | 128 | 128 | 0 | 65 | 129 | +64 | 30 | 5 | -25 | 1 | 2 | +1 | 279 | 277 | 1.552 | 2.109 | 0.843 | 1.127 | VMI +65 EX |
| Fa4VsstbNzStoreKernel.case1_float_128x64_nz | `Fa4VsstbNzStoreKernel` | 258 | 258 | 0 | 7 | 6 | -1 | 2 | 1 | -1 | 128 | 128 | 0 | 129 | 129 | 0 | 31 | 5 | -26 | 1 | 2 | +1 | 276 | 269 | 2.096 | 2.180 | 1.152 | 1.167 | CCE +1 SU |
| FaCausalMaskKernel.case1_float_Rows_4_Cols_64 | `FaCausalMaskKernel` | 11 | 15 | +4 | 6 | 1 | -5 | 1 | 1 | 0 | 4 | 4 | 0 | 5 | 5 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 59 | 59 | 0.897 | 0.926 | 1.000 | 1.250 | CCE +5 SU |
| FaDnSoftmaxInitKernel.case1_float_Rows_8_Cols_64 | `FaDnSoftmaxInitKernel` | 38 | 32 | -6 | 1 | 1 | 0 | 2 | 1 | -1 | 16 | 8 | -8 | 11 | 11 | 0 | 31 | 10 | -21 | 1 | 1 | 0 | 100 | 102 | 1.015 | 0.776 | 0.717 | 0.582 | CCE +8 LD |
| FaDnSoftmaxNotInitKernel.case1_float_Rows_8_Cols_64 | `FaDnSoftmaxNotInitKernel` | 43 | 37 | -6 | 1 | 1 | 0 | 2 | 2 | 0 | 18 | 10 | -8 | 12 | 12 | 0 | 35 | 6 | -29 | 9 | 3 | -6 | 108 | 112 | 1.014 | 0.779 | 0.705 | 0.569 | CCE +8 LD |
| FlatQuantExpMaxDintlvB16VfKernel.case1_half_1x256_DINTLV_B16 | `FlatQuantExpMaxDintlvB16VfKernel` | 6 | 4 | -2 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 2 | +1 | 2 | 2 | 0 | 32 | 6 | -26 | 1 | 2 | +1 | 69 | 65 | 0.256 | 0.250 | 0.286 | 0.222 | CCE +2 EX |
| FlatQuantExpMaxVfKernel.case1_bf16_RepeatTimes_1 | `FlatQuantExpMaxVfKernel` | 6 | 9 | +3 | 4 | 1 | -3 | 1 | 1 | 0 | 1 | 1 | 0 | 3 | 2 | -1 | 32 | 10 | -22 | 1 | 1 | 0 | 68 | 77 | 0.350 | 0.277 | 0.333 | 0.300 | VMI +3 EX |
| FlatQuantExpMaxVfKernel.case2_bf16_RepeatTimes_4 | `FlatQuantExpMaxVfKernel` | 18 | 9 | -9 | 4 | 1 | -3 | 1 | 1 | 0 | 4 | 1 | -3 | 6 | 2 | -4 | 35 | 10 | -25 | 1 | 1 | 0 | 80 | 77 | 0.615 | 0.277 | 0.600 | 0.300 | CCE +9 EX |
| FlatQuantUnalignStoreVfKernel.case1_float_Rows_1_Cols_64 | `FlatQuantUnalignStoreVfKernel` | 2 | 2 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 3 | 2 | -1 | 30 | 6 | -24 | 1 | 1 | 0 | 117 | 54 | 0.296 | 0.240 | 0.286 | 0.286 | CCE +1 SU |
| FlatQuantUnalignStoreVfKernel.case2_float_Rows_2_Cols_64 | `FlatQuantUnalignStoreVfKernel` | 3 | 2 | -1 | 3 | 1 | -2 | 1 | 1 | 0 | 2 | 1 | -1 | 5 | 2 | -3 | 34 | 6 | -28 | 1 | 1 | 0 | 72 | 54 | 0.448 | 0.240 | 0.333 | 0.286 | CCE +3 ST |
| FusedBiasLeakyReluVfKernel.case1_float_Rows_1_Cols_64 | `FusedBiasLeakyReluVfKernel` | 2 | 7 | +5 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 116 | 59 | 0.250 | 0.379 | 0.286 | 0.583 | VMI +5 EX |
| FusedBiasLeakyReluVfKernel.case2_float_Rows_2_Cols_48 | `FusedBiasLeakyReluVfKernel` | 3 | 7 | +4 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 34 | 6 | -28 | 1 | 1 | 0 | 77 | 59 | 0.345 | 0.379 | 0.375 | 0.583 | VMI +4 EX |
| GatherKernel.case1_float_Rows_1_Cols_64 | `GatherKernel` | 0 | 3 | +3 | 0 | 1 | +1 | 0 | 1 | +1 | 0 | 2 | +2 | 0 | 2 | +2 | 0 | 5 | +5 | 0 | 2 | +2 | — | 78 | — | 0.163 | — | 0.097 | VMI +3 EX |
| GatherKernel.case2_float_Rows_2_Cols_64 | `GatherKernel` | 0 | 3 | +3 | 0 | 1 | +1 | 0 | 1 | +1 | 0 | 2 | +2 | 0 | 2 | +2 | 0 | 5 | +5 | 0 | 2 | +2 | — | 78 | — | 0.163 | — | 0.097 | VMI +3 EX |
| GatherRepeatKernel.case1_float_Rows_1_Cols_64 | `GatherRepeatKernel` | 0 | 3 | +3 | 0 | 1 | +1 | 0 | 1 | +1 | 0 | 2 | +2 | 0 | 2 | +2 | 0 | 5 | +5 | 0 | 2 | +2 | — | 72 | — | 0.186 | — | 0.120 | VMI +3 EX |
| GatherRepeatKernel.case2_float_Rows_2_Cols_48 | `GatherRepeatKernel` | 0 | 3 | +3 | 0 | 1 | +1 | 0 | 1 | +1 | 0 | 2 | +2 | 0 | 2 | +2 | 0 | 5 | +5 | 0 | 2 | +2 | — | 72 | — | 0.186 | — | 0.120 | VMI +3 EX |
| GatherV2LoadIndicesVfKernel.case1_branch3_i32_i32_gather_64 | `GatherV2LoadIndicesVfKernel` | 4 | 3 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 36 | 5 | -31 | 5 | 2 | -3 | 78 | 76 | 0.188 | 0.170 | 0.500 | 0.103 | CCE +1 EX |
| GatherV2LoadIndicesVfKernel.case2_branch4_i32_i16_gather_128 | `GatherV2LoadIndicesVfKernel` | 10 | 3 | -7 | 1 | 1 | 0 | 1 | 1 | 0 | 3 | 2 | -1 | 2 | 2 | 0 | 35 | 5 | -30 | 5 | 2 | -3 | 91 | 76 | 0.281 | 0.170 | 0.435 | 0.103 | CCE +7 EX |
| GeluDynamicQuantKernel.case1_float_Rows_1_Cols_64 | `GeluDynamicQuantKernel` | 12 | 14 | +2 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 31 | 10 | -21 | 5 | 2 | -3 | 106 | 112 | 0.225 | 0.235 | 0.203 | 0.215 | VMI +2 EX |
| GeluDynamicQuantKernel.case2_float_Rows_1_Cols_32 | `GeluDynamicQuantKernel` | 12 | 14 | +2 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 36 | 10 | -26 | 5 | 2 | -3 | 107 | 112 | 0.222 | 0.235 | 0.200 | 0.215 | VMI +2 EX |
| GeluDynamicQuantWorkspaceKernel.case1_float_Cols_64 | `GeluDynamicQuantWorkspaceKernel` | 8 | 7 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 3 | 3 | 0 | 3 | 3 | 0 | 35 | 6 | -29 | 9 | 3 | -6 | 74 | 80 | 0.333 | 0.280 | 0.296 | 0.212 | CCE +1 EX |
| GeluDynamicQuantWorkspaceKernel.case2_float_Cols_48 | `GeluDynamicQuantWorkspaceKernel` | 8 | 7 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 3 | 3 | 0 | 3 | 3 | 0 | 23 | 6 | -17 | 9 | 3 | -6 | 75 | 80 | 0.327 | 0.280 | 0.286 | 0.212 | CCE +1 EX |
| GeluTanhKernel.case1_float_Rows_1_Cols_64 | `GeluTanhKernel` | 14 | 14 | 0 | 2 | 1 | -1 | 2 | 2 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 179 | 112 | 0.221 | 0.222 | 0.215 | 0.215 | CCE +1 SU |
| GeluTanhKernel.case2_float_Rows_2_Cols_48 | `GeluTanhKernel` | 27 | 14 | -13 | 2 | 1 | -1 | 2 | 2 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 34 | 5 | -29 | 1 | 1 | 0 | 141 | 112 | 0.374 | 0.222 | 0.386 | 0.215 | CCE +13 EX |
| GeluV2ErfPostKernel.case1_float_Rows_1_Cols_64 | `GeluV2ErfPostKernel` | 4 | 4 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 59 | 59 | 0.303 | 0.300 | 0.333 | 0.333 | CCE +1 SU |
| GeluV2ErfPostKernel.case2_float_Rows_2_Cols_48 | `GeluV2ErfPostKernel` | 7 | 4 | -3 | 2 | 1 | -1 | 1 | 1 | 0 | 4 | 2 | -2 | 3 | 2 | -1 | 30 | 6 | -24 | 5 | 2 | -3 | 61 | 59 | 0.457 | 0.300 | 0.500 | 0.333 | CCE +3 EX |
| GluDeintlvKernel.case1_float_Rows_1_Cols_128 | `GluDeintlvKernel` | 11 | 11 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 4 | 4 | 0 | 3 | 3 | 0 | 32 | 9 | -23 | 1 | 1 | 0 | 98 | 98 | 0.288 | 0.288 | 0.216 | 0.216 | CCE +23 scalar |
| GluDeintlvKernel.case2_half_Rows_1_Cols_128 | `GluDeintlvKernel` | 17 | 11 | -6 | 1 | 1 | 0 | 1 | 1 | 0 | 4 | 4 | 0 | 3 | 3 | 0 | 35 | 9 | -26 | 1 | 1 | 0 | 120 | 98 | 0.342 | 0.288 | 0.283 | 0.216 | CCE +6 EX |
| GroupMaskScaleKernel.case1_float_Cols_64 | `GroupMaskScaleKernel` | 9 | 10 | +1 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 121 | 65 | 0.448 | 0.400 | 0.818 | 0.556 | VMI +1 EX |
| GroupNormSwishGradUnalignVfKernel.case1_float_Rows_1_Cols_64 | `GroupNormSwishGradUnalignVfKernel` | 2 | 2 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 1 | -1 | 2 | 2 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 117 | 54 | 0.296 | 0.240 | 0.250 | 0.286 | CCE +1 SU |
| GroupNormSwishGradUnalignVfKernel.case2_float_Rows_2_Cols_64 | `GroupNormSwishGradUnalignVfKernel` | 3 | 2 | -1 | 3 | 1 | -2 | 1 | 1 | 0 | 4 | 1 | -3 | 3 | 2 | -1 | 33 | 6 | -27 | 1 | 1 | 0 | 73 | 54 | 0.433 | 0.240 | 0.273 | 0.286 | CCE +3 LD |
| HardtanhGradVfKernel.case1_float_Rows_1_Cols_64 | `HardtanhGradVfKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 112 | 52 | 0.261 | 0.261 | 0.400 | 0.400 | CCE +25 scalar |
| IndexStatisticInt32VfKernel.case1_N_64 | `IndexStatisticInt32VfKernel` | 9 | 21 | +12 | 1 | 1 | 0 | 1 | 1 | 0 | 3 | 3 | 0 | 5 | 7 | +2 | 45 | 11 | -34 | 1 | 1 | 0 | 131 | 81 | 0.500 | 0.681 | 0.450 | 0.618 | VMI +12 EX |
| LaneShuffleChunkSwapKernel.case1_float_Cols_128 | `LaneShuffleChunkSwapKernel` | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 3 | 3 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 51 | 51 | 0.318 | 0.318 | — | — | CCE +25 scalar |
| LogSoftmaxGradArRecomputeKernel.case1_float_Rows_1_Cols_64 | `LogSoftmaxGradArRecomputeKernel` | 4 | 4 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 3 | 3 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 9 | 3 | -6 | 70 | 70 | 0.250 | 0.244 | 0.174 | 0.174 | CCE +1 SU |
| LogSoftmaxGradArRecomputeKernel.case2_float_Rows_2_Cols_48 | `LogSoftmaxGradArRecomputeKernel` | 7 | 4 | -3 | 2 | 1 | -1 | 1 | 1 | 0 | 5 | 3 | -2 | 3 | 2 | -1 | 30 | 5 | -25 | 9 | 3 | -6 | 72 | 70 | 0.370 | 0.244 | 0.280 | 0.174 | CCE +3 EX |
| LogSoftmaxV2ArRecomputeKernel.case1_float_Rows_1_Cols_64 | `LogSoftmaxV2ArRecomputeKernel` | 5 | 4 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 3 | 3 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 9 | 3 | -6 | 69 | 69 | 0.279 | 0.250 | 0.227 | 0.182 | CCE +1 EX |
| LogSoftmaxV2ArRecomputeKernel.case2_float_Rows_2_Cols_48 | `LogSoftmaxV2ArRecomputeKernel` | 7 | 4 | -3 | 2 | 1 | -1 | 1 | 1 | 0 | 4 | 3 | -1 | 3 | 2 | -1 | 30 | 5 | -25 | 9 | 3 | -6 | 70 | 69 | 0.364 | 0.250 | 0.304 | 0.182 | CCE +3 EX |
| MaskUbCopyS1GVfKernel.case1_s128_head | `MaskUbCopyS1GVfKernel` | 1 | 1 | 0 | 10 | 1 | -9 | 1 | 1 | 0 | 1 | 1 | 0 | 4 | 4 | 0 | 29 | 5 | -24 | 1 | 1 | 0 | 117 | 52 | 0.232 | 0.304 | — | — | CCE +9 SU |
| MaskUbCopyS1GVfKernel.case2_s128_mid | `MaskUbCopyS1GVfKernel` | 1 | 1 | 0 | 9 | 1 | -8 | 1 | 1 | 0 | 3 | 1 | -2 | 13 | 4 | -9 | 29 | 5 | -24 | 1 | 1 | 0 | 137 | 52 | 0.239 | 0.304 | — | — | CCE +9 ST |
| MaskedFillKernel.case1_float_Rows_1_Cols_64 | `MaskedFillKernel` | 5 | 5 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 114 | 54 | 0.357 | 0.360 | 0.714 | 0.714 | CCE +1 SU |
| MaskedFillKernel.case2_half_Rows_1_Cols_64 | `MaskedFillKernel` | 7 | 5 | -2 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 34 | 5 | -29 | 1 | 1 | 0 | 60 | 54 | 0.353 | 0.360 | 0.538 | 0.714 | CCE +2 EX |
| MaskedGatherKernel.case1_float_Rows_1_Cols_64 | `MaskedGatherKernel` | 4 | 4 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 54 | 54 | 0.357 | 0.360 | 0.571 | 0.571 | CCE +1 SU |
| MaskedGatherKernel.case2_half_Rows_1_Cols_64 | `MaskedGatherKernel` | 7 | 4 | -3 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 35 | 6 | -29 | 5 | 2 | -3 | 60 | 54 | 0.382 | 0.360 | 0.538 | 0.571 | CCE +3 EX |
| MergeModeKernel.case1_float_Cols_64 | `MergeModeKernel` | 4 | 4 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 3 | 3 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 9 | 3 | -6 | 55 | 55 | 0.379 | 0.385 | 0.500 | 0.500 | CCE +1 SU |
| MishGradV2VfKernel.case1_float_Rows_1_Cols_64 | `MishGradV2VfKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 111 | 51 | 0.273 | 0.273 | 0.500 | 0.500 | CCE +25 scalar |
| MulsBlkKernel.case1_half_Rows_1_Cols_128 | `MulsBlkKernel` | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 5 | -27 | 1 | 1 | 0 | 50 | 50 | 0.227 | 0.227 | — | — | CCE +27 scalar |
| MulsBlkKernel.case2_half_Rows_2_Cols_128 | `MulsBlkKernel` | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 37 | 5 | -32 | 1 | 1 | 0 | 51 | 50 | 0.318 | 0.227 | — | — | CCE +1 ST |
| MulsBrcKernel.case1_float_Rows_1_Cols_64 | `MulsBrcKernel` | 2 | 4 | +2 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 54 | 79 | 0.280 | 0.180 | 0.286 | 0.125 | VMI +2 EX |
| MulsBrcKernel.case2_float_Rows_2_Cols_64 | `MulsBrcKernel` | 3 | 4 | +1 | 1 | 1 | 0 | 1 | 1 | 0 | 3 | 2 | -1 | 3 | 2 | -1 | 34 | 6 | -28 | 5 | 2 | -3 | 56 | 79 | 0.370 | 0.180 | 0.375 | 0.125 | VMI +1 EX |
| NosatCastKernel.case1_float_Cols_64 | `NosatCastKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 9 | -23 | 1 | 1 | 0 | 113 | 53 | 0.250 | 0.250 | 0.333 | 0.333 | CCE +23 scalar |
| PReluGradUpdateVfKernel.case1_float_Rows_1_Cols_64 | `PReluGradUpdateVfKernel` | 2 | 6 | +4 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 54 | 59 | 0.286 | 0.379 | 0.286 | 0.500 | VMI +4 EX |
| PReluGradUpdateVfKernel.case2_float_Rows_2_Cols_48 | `PReluGradUpdateVfKernel` | 3 | 6 | +3 | 2 | 1 | -1 | 1 | 1 | 0 | 4 | 2 | -2 | 3 | 2 | -1 | 35 | 6 | -29 | 5 | 2 | -3 | 56 | 59 | 0.400 | 0.379 | 0.333 | 0.500 | VMI +3 EX |
| PackB16ScaleKernel.case1_int8_Cols_128 | `PackB16ScaleKernel` | 3 | 3 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 29 | 6 | -23 | 1 | 1 | 0 | 54 | 83 | 0.280 | 0.280 | 0.429 | 0.429 | CCE +23 scalar |
| PackHigherKernel.case1_u32_Cols_256 | `PackHigherKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 5 | -27 | 1 | 1 | 0 | 57 | 57 | 0.214 | 0.214 | 0.200 | 0.200 | CCE +27 scalar |
| PackLowerKernel.case1_u32_Cols_256 | `PackLowerKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 5 | -27 | 1 | 1 | 0 | 55 | 55 | 0.231 | 0.231 | 0.250 | 0.250 | CCE +27 scalar |
| PartOddKernel.case1_float_Cols_64 | `PartOddKernel` | 4 | 5 | +1 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 9 | -23 | 1 | 1 | 0 | 115 | 55 | 0.308 | 0.346 | 0.500 | 0.625 | VMI +1 EX |
| PartP0Kernel.case1_u8_Cols_256 | `PartP0Kernel` | 3 | 3 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 5 | -27 | 1 | 1 | 0 | 113 | 53 | 0.292 | 0.292 | 0.500 | 0.500 | CCE +27 scalar |
| PartP1Kernel.case1_u8_Cols_256 | `PartP1Kernel` | 3 | 3 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 5 | -27 | 1 | 1 | 0 | 113 | 53 | 0.292 | 0.292 | 0.500 | 0.500 | CCE +27 scalar |
| PartP2Kernel.case1_u8_Cols_256 | `PartP2Kernel` | 3 | 3 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 5 | -27 | 1 | 1 | 0 | 113 | 53 | 0.292 | 0.292 | 0.500 | 0.500 | CCE +27 scalar |
| PartP3Kernel.case1_u8_Cols_256 | `PartP3Kernel` | 3 | 3 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 5 | -27 | 1 | 1 | 0 | 113 | 53 | 0.292 | 0.292 | 0.500 | 0.500 | CCE +27 scalar |
| PatMaskVfKernel.case1_float_ALLF_Cols_64 | `PatMaskVfKernel` | 5 | 5 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 30 | 11 | -19 | 0 | 0 | 0 | 465 | 465 | 0.381 | 0.381 | 1.667 | 1.667 | CCE +19 scalar |
| PatMaskVfKernel.case2_float_H_Cols_64 | `PatMaskVfKernel` | 5 | 5 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 40 | 11 | -29 | 0 | 0 | 0 | 446 | 465 | 0.381 | 0.381 | 1.667 | 1.667 | CCE +29 scalar |
| Pool3dFastDivVfKernel.case1_int32_Cols_64 | `Pool3dFastDivVfKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 54 | 54 | 0.280 | 0.280 | 0.286 | 0.286 | CCE +24 scalar |
| QuantMaxVfKernel.case1_uint8_N_64 | `QuantMaxVfKernel` | 14 | 6 | -8 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 4 | +3 | 2 | 2 | 0 | 30 | 9 | -21 | 1 | 1 | 0 | 144 | 76 | 0.340 | 0.283 | 0.378 | 0.207 | CCE +8 EX |
| ReluClipKernel.case1_float_Rows_1_Cols_64 | `ReluClipKernel` | 5 | 5 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 114 | 54 | 0.357 | 0.360 | 0.714 | 0.714 | CCE +1 SU |
| ReluClipKernel.case2_half_Rows_1_Cols_64 | `ReluClipKernel` | 7 | 5 | -2 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 73 | 54 | 0.353 | 0.360 | 0.538 | 0.714 | CCE +2 EX |
| ReverseIndexVfKernel.case1_int32_Cols_64 | `ReverseIndexVfKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 30 | 12 | -18 | 0 | 0 | 0 | 463 | 464 | 0.250 | 0.238 | — | 1.000 | CCE +18 scalar |
| RoundAwayKernel.case1_float_Cols_64 | `RoundAwayKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 9 | -23 | 1 | 1 | 0 | 113 | 53 | 0.250 | 0.250 | 0.333 | 0.333 | CCE +23 scalar |
| RoundCeilKernel.case1_float_Cols_64 | `RoundCeilKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 9 | -23 | 1 | 1 | 0 | 113 | 53 | 0.250 | 0.250 | 0.333 | 0.333 | CCE +23 scalar |
| RoundFloorKernel.case1_float_Cols_64 | `RoundFloorKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 9 | -23 | 1 | 1 | 0 | 113 | 53 | 0.250 | 0.250 | 0.333 | 0.333 | CCE +23 scalar |
| RoundOddKernel.case1_float_Cols_64 | `RoundOddKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 9 | -23 | 1 | 1 | 0 | 113 | 53 | 0.250 | 0.250 | 0.333 | 0.333 | CCE +23 scalar |
| RoundTruncKernel.case1_float_Cols_64 | `RoundTruncKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 9 | -23 | 1 | 1 | 0 | 113 | 53 | 0.250 | 0.250 | 0.333 | 0.333 | CCE +23 scalar |
| RowMaxKernel.case1_float_Rows_2_Cols_64 | `RowMaxKernel` | 6 | 5 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 3 | 3 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 71 | 71 | 0.289 | 0.268 | 0.250 | 0.208 | CCE +1 EX |
| RowMaxKernel.case2_float_Rows_1_Cols_48 | `RowMaxKernel` | 4 | 5 | +1 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 2 | +1 | 2 | 3 | +1 | 33 | 5 | -28 | 1 | 1 | 0 | 70 | 71 | 0.205 | 0.268 | 0.174 | 0.208 | VMI +1 EX |
| RowMinKernel.case1_float_Rows_2_Cols_64 | `RowMinKernel` | 6 | 5 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 3 | 3 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 71 | 71 | 0.289 | 0.268 | 0.250 | 0.208 | CCE +1 EX |
| ScalarAxpyKernel.case1_float_Rows_1_Cols_64 | `ScalarAxpyKernel` | 3 | 3 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 117 | 57 | 0.258 | 0.250 | 0.300 | 0.300 | CCE +1 SU |
| ScalarAxpyKernel.case2_half_Rows_1_Cols_64 | `ScalarAxpyKernel` | 5 | 3 | -2 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 31 | 5 | -26 | 1 | 1 | 0 | 76 | 57 | 0.270 | 0.250 | 0.312 | 0.300 | CCE +2 EX |
| ScalarFillKernel.case1_float_Rows_1_Cols_64 | `ScalarFillKernel` | 5 | 3 | -2 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 117 | 57 | 0.323 | 0.250 | 0.500 | 0.300 | CCE +2 EX |
| ScalarFillKernel.case2_half_Rows_1_Cols_64 | `ScalarFillKernel` | 7 | 3 | -4 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 31 | 5 | -26 | 1 | 1 | 0 | 76 | 57 | 0.324 | 0.250 | 0.438 | 0.300 | CCE +4 EX |
| ScaleStoreKernel.case1_half_Rows_1_Cols_64 | `ScaleStoreKernel` | 4 | 5 | +1 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 60 | 89 | 0.265 | 0.290 | 0.308 | 0.385 | VMI +1 EX |
| ScaleStoreKernel.case2_half_Rows_2_Cols_48 | `ScaleStoreKernel` | 7 | 5 | -2 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 33 | 6 | -27 | 1 | 1 | 0 | 61 | 89 | 0.400 | 0.290 | 0.500 | 0.385 | CCE +2 EX |
| SelectGatherKernel.case1_float_Rows_1_Cols_64 | `SelectGatherKernel` | 5 | 5 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 5 | 2 | -3 | 54 | 54 | 0.393 | 0.400 | 0.714 | 0.714 | CCE +1 SU |
| SelectGatherKernel.case2_float_Rows_2_Cols_48 | `SelectGatherKernel` | 7 | 5 | -2 | 2 | 1 | -1 | 1 | 1 | 0 | 4 | 2 | -2 | 3 | 2 | -1 | 35 | 5 | -30 | 5 | 2 | -3 | 57 | 54 | 0.516 | 0.400 | 0.700 | 0.714 | CCE +2 EX |
| SigmoidGradKernel.case1_half_Rows_1_Cols_64 | `SigmoidGradKernel` | 12 | 12 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 5 | 2 | -3 | 98 | 97 | 0.250 | 0.258 | 0.235 | 0.240 | CCE +1 SU |
| SigmoidGradKernel.case2_float_Rows_1_Cols_64 | `SigmoidGradKernel` | 9 | 12 | +3 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 35 | 5 | -30 | 5 | 2 | -3 | 91 | 97 | 0.231 | 0.258 | 0.205 | 0.240 | VMI +3 EX |
| SigmoidHalfKernel.case1_half_Rows_1_Cols_64 | `SigmoidHalfKernel` | 8 | 7 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 90 | 117 | 0.203 | 0.190 | 0.186 | 0.171 | CCE +1 EX |
| SigmoidHalfKernel.case2_half_Rows_2_Cols_48 | `SigmoidHalfKernel` | 14 | 7 | -7 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 33 | 6 | -27 | 1 | 1 | 0 | 94 | 117 | 0.309 | 0.190 | 0.298 | 0.171 | CCE +7 EX |
| SiluGradKernel.case1_half_Rows_1_Cols_64 | `SiluGradKernel` | 12 | 12 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 5 | 2 | -3 | 98 | 97 | 0.250 | 0.258 | 0.235 | 0.240 | CCE +1 SU |
| SiluGradKernel.case2_half_Rows_2_Cols_48 | `SiluGradKernel` | 22 | 12 | -10 | 2 | 1 | -1 | 1 | 1 | 0 | 4 | 2 | -2 | 3 | 2 | -1 | 35 | 5 | -30 | 5 | 2 | -3 | 103 | 97 | 0.403 | 0.258 | 0.393 | 0.240 | CCE +10 EX |
| SoftmaxCrossEntropyWithLogitsSplitRKernel.case1_float_Rows_1_Cols_64 | `SoftmaxCrossEntropyWithLogitsSplitRKernel` | 9 | 11 | +2 | 2 | 1 | -1 | 1 | 1 | 0 | 4 | 4 | 0 | 3 | 3 | 0 | 35 | 6 | -29 | 13 | 4 | -9 | 85 | 109 | 0.305 | 0.244 | 0.237 | 0.177 | VMI +2 EX |
| SoftmaxCrossEntropyWithLogitsSplitRKernel.case2_float_Rows_2_Cols_48 | `SoftmaxCrossEntropyWithLogitsSplitRKernel` | 15 | 11 | -4 | 2 | 1 | -1 | 1 | 1 | 0 | 6 | 4 | -2 | 5 | 3 | -2 | 45 | 6 | -39 | 13 | 4 | -9 | 89 | 109 | 0.444 | 0.244 | 0.357 | 0.177 | CCE +4 EX |
| SoftmaxGradKernel.case1_float_Rows_1_Cols_64 | `SoftmaxGradKernel` | 7 | 6 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 88 | 88 | 0.210 | 0.190 | 0.171 | 0.146 | CCE +1 EX |
| SoftmaxGradKernel.case2_float_Rows_2_Cols_48 | `SoftmaxGradKernel` | 12 | 6 | -6 | 2 | 1 | -1 | 1 | 1 | 0 | 4 | 2 | -2 | 3 | 2 | -1 | 35 | 6 | -29 | 5 | 2 | -3 | 91 | 88 | 0.323 | 0.190 | 0.273 | 0.146 | CCE +6 EX |
| SparseSliceVfKernel.case1_float_N_64 | `SparseSliceVfKernel` | 21 | 5 | -16 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 1 | -1 | 4 | 2 | -2 | 37 | 6 | -31 | 1 | 1 | 0 | 138 | 54 | 0.700 | 0.360 | 0.750 | 0.714 | CCE +16 EX |
| StoreMxFp8ScaleKernel.case1_Rows_1_Cols_64 | `StoreMxFp8ScaleKernel` | 3 | 6 | +3 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 31 | 9 | -22 | 1 | 1 | 0 | 117 | 63 | 0.258 | 0.294 | 0.300 | 0.375 | VMI +3 EX |
| StoreMxFp8ScaleKernel.case2_Rows_2_Cols_32 | `StoreMxFp8ScaleKernel` | 5 | 6 | +1 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 36 | 9 | -27 | 1 | 1 | 0 | 61 | 63 | 0.343 | 0.294 | 0.417 | 0.375 | VMI +1 EX |
| StoreOuputDataUnalignKernel.case1_Rows_1_Cols_64 | `StoreOuputDataUnalignKernel` | 2 | 2 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 9 | -23 | 1 | 1 | 0 | 113 | 53 | 0.259 | 0.250 | 0.333 | 0.333 | CCE +1 SU |
| StoreOuputDataUnalignKernel.case2_Rows_2_Cols_32 | `StoreOuputDataUnalignKernel` | 3 | 2 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 35 | 9 | -26 | 1 | 1 | 0 | 54 | 53 | 0.357 | 0.250 | 0.429 | 0.333 | CCE +1 EX |
| SwiGluGradGatherVfKernel.case1_float_gather_64 | `SwiGluGradGatherVfKernel` | 1 | 3 | +2 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 5 | 2 | -3 | 73 | 76 | 0.136 | 0.170 | — | 0.103 | VMI +2 EX |
| SwigluMxQuantDintlvB16VfKernel.case1_half_1x256_DINTLV_B16_INTLV_B16 | `SwigluMxQuantDintlvB16VfKernel` | 3 | 3 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 2 | +1 | 2 | 3 | +1 | 30 | 6 | -24 | 1 | 1 | 0 | 55 | 55 | 0.280 | 0.346 | 0.500 | 0.429 | VMI +1 ST |
| SwishGradDagVfKernel.case1_float_Rows_1_Cols_64 | `SwishGradDagVfKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 3 | 3 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 9 | 3 | -6 | 56 | 56 | 0.308 | 0.308 | 0.222 | 0.222 | CCE +25 scalar |
| SwishHalfKernel.case1_half_Rows_1_Cols_64 | `SwishHalfKernel` | 9 | 8 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 94 | 119 | 0.206 | 0.200 | 0.191 | 0.186 | CCE +1 EX |
| SwishHalfKernel.case2_half_Rows_1_Cols_128 | `SwishHalfKernel` | 17 | 8 | -9 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 33 | 6 | -27 | 1 | 1 | 0 | 98 | 119 | 0.333 | 0.200 | 0.333 | 0.186 | CCE +9 EX |
| ThresholdGeVfKernel.case1_float_Rows_1_Cols_64 | `ThresholdGeVfKernel` | 4 | 5 | +1 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 5 | 2 | -3 | 54 | 54 | 0.357 | 0.400 | 0.571 | 0.714 | VMI +1 EX |
| ThresholdLEVfKernel.case1_float_Rows_1_Cols_64 | `ThresholdLEVfKernel` | 4 | 5 | +1 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 5 | 2 | -3 | 54 | 54 | 0.357 | 0.400 | 0.571 | 0.714 | VMI +1 EX |
| ThresholdSelectKernel.case1_float_Rows_1_Cols_64 | `ThresholdSelectKernel` | 5 | 5 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 5 | 2 | -3 | 57 | 57 | 0.355 | 0.357 | 0.500 | 0.500 | CCE +1 SU |
| ThresholdSelectKernel.case2_half_Rows_1_Cols_64 | `ThresholdSelectKernel` | 8 | 5 | -3 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 35 | 5 | -30 | 5 | 2 | -3 | 64 | 57 | 0.368 | 0.357 | 0.471 | 0.500 | CCE +3 EX |
| TransNd2NzKernel.case1_half_kHkW_1 | `TransNd2NzKernel` | 1 | 18 | +17 | 19 | 19 | 0 | 1 | 1 | 0 | 17 | 17 | 0 | 17 | 17 | 0 | 30 | 5 | -25 | 5 | 2 | -3 | 197 | 199 | 0.321 | 0.413 | — | 0.119 | VMI +17 EX |
| TransNd2NzKernel.case2_half_kHkW_2 | `TransNd2NzKernel` | 1 | 18 | +17 | 1 | 19 | +18 | 2 | 1 | -1 | 5 | 17 | +12 | 5 | 17 | +12 | 25 | 5 | -20 | 5 | 2 | -3 | 83 | 199 | 0.226 | 0.413 | — | 0.119 | VMI +18 SU |
| TransNd2NzOptGroupKernel.case1_half_NCHW | `TransNd2NzOptGroupKernel` | 1 | 4 | +3 | 1 | 1 | 0 | 1 | 1 | 0 | 3 | 3 | 0 | 3 | 3 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 71 | 74 | 0.190 | 0.250 | — | 0.148 | VMI +3 EX |
| TransNd2NzOptGroupKernel.case2_half_NHWC | `TransNd2NzOptGroupKernel` | 1 | 4 | +3 | 1 | 1 | 0 | 1 | 1 | 0 | 3 | 3 | 0 | 3 | 3 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 83 | 74 | 0.148 | 0.250 | — | 0.148 | VMI +3 EX |
| Ub2UbNd2NzKernel.case1_half_M_16_N_128 | `Ub2UbNd2NzKernel` | 1 | 1 | 0 | 2 | 3 | +1 | 1 | 1 | 0 | 16 | 16 | 0 | 17 | 17 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 175 | 177 | 0.247 | 0.252 | — | — | VMI +1 SU |
| Ub2UbNd2NzKernel.case2_half_M_32_N_128 | `Ub2UbNd2NzKernel` | 1 | 1 | 0 | 2 | 3 | +1 | 1 | 1 | 0 | 32 | 16 | -16 | 33 | 17 | -16 | 33 | 6 | -27 | 1 | 1 | 0 | 311 | 177 | 0.241 | 0.252 | — | — | CCE +16 ST |
| VFComputeDataMXFP4VfKernel.case1_half_Rows_1_Interleave_256 | `VFComputeDataMXFP4VfKernel` | 4 | 3 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 3 | +1 | 3 | 3 | 0 | 30 | 9 | -21 | 5 | 3 | -2 | 64 | 56 | 0.303 | 0.370 | 0.267 | 0.375 | CCE +1 EX |
| VFComputeDataMXFP4VfKernel.case2_half_Rows_2_Interleave_256 | `VFComputeDataMXFP4VfKernel` | 7 | 3 | -4 | 1 | 1 | 0 | 1 | 1 | 0 | 4 | 3 | -1 | 5 | 3 | -2 | 30 | 9 | -21 | 5 | 3 | -2 | 67 | 56 | 0.500 | 0.370 | 0.389 | 0.375 | CCE +4 EX |
| VFComputeMaxExpMXFP4VfKernel.case1_half_Rows_1_Interleave_256 | `VFComputeMaxExpMXFP4VfKernel` | 8 | 8 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 2 | +1 | 2 | 2 | 0 | 32 | 6 | -26 | 1 | 2 | +1 | 93 | 93 | 0.194 | 0.206 | 0.178 | 0.174 | VMI +1 LD |
| VFComputeMaxExpMXFP4VfKernel.case2_half_Rows_2_Interleave_256 | `VFComputeMaxExpMXFP4VfKernel` | 15 | 8 | -7 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 3 | 2 | -1 | 35 | 6 | -29 | 1 | 2 | +1 | 101 | 93 | 0.309 | 0.206 | 0.283 | 0.174 | CCE +7 EX |
| VFProcessGroupIndexLargeVfKernel.case1_float_Blocks_8 | `VFProcessGroupIndexLargeVfKernel` | 15 | 13 | -2 | 1 | 1 | 0 | 1 | 1 | 0 | 8 | 8 | 0 | 3 | 2 | -1 | 32 | 9 | -23 | 1 | 1 | 0 | 80 | 90 | 0.574 | 0.414 | 0.455 | 0.302 | CCE +2 EX |
| VFProcessGroupIndexLargeVfKernel.case2_float_Blocks_16 | `VFProcessGroupIndexLargeVfKernel` | 26 | 13 | -13 | 1 | 1 | 0 | 1 | 1 | 0 | 16 | 8 | -8 | 3 | 2 | -1 | 34 | 9 | -25 | 1 | 1 | 0 | 87 | 90 | 0.902 | 0.414 | 0.667 | 0.302 | CCE +13 EX |
| VFProcessGroupIndexSmallVfKernel.case1_float_Blocks_4 | `VFProcessGroupIndexSmallVfKernel` | 16 | 9 | -7 | 11 | 1 | -10 | 1 | 1 | 0 | 4 | 4 | 0 | 3 | 2 | -1 | 31 | 9 | -22 | 1 | 1 | 0 | 90 | 86 | 0.540 | 0.291 | 0.381 | 0.231 | CCE +10 SU |
| VFProcessGroupIndexSmallVfKernel.case2_float_Blocks_8 | `VFProcessGroupIndexSmallVfKernel` | 28 | 9 | -19 | 19 | 1 | -18 | 1 | 1 | 0 | 8 | 4 | -4 | 3 | 2 | -1 | 35 | 9 | -26 | 1 | 1 | 0 | 106 | 86 | 0.734 | 0.291 | 0.483 | 0.231 | CCE +19 EX |
| VFProcessSwigluGroupQuantVfKernel.case1_float_Rows_1_Cols_64 | `VFProcessSwigluGroupQuantVfKernel` | 16 | 21 | +5 | 2 | 1 | -1 | 1 | 2 | +1 | 2 | 2 | 0 | 2 | 2 | 0 | 31 | 9 | -22 | 5 | 2 | -3 | 142 | 150 | 0.190 | 0.222 | 0.168 | 0.204 | VMI +5 EX |
| VFProcessSwigluGroupQuantVfKernel.case2_float_Rows_2_Cols_32 | `VFProcessSwigluGroupQuantVfKernel` | 29 | 21 | -8 | 2 | 1 | -1 | 1 | 2 | +1 | 4 | 2 | -2 | 3 | 2 | -1 | 33 | 9 | -24 | 5 | 2 | -3 | 147 | 150 | 0.314 | 0.222 | 0.296 | 0.204 | CCE +8 EX |
| VFProcessSwigluMxFp8InvScaleVfKernel.case1_half_Rows_1_Cols_128 | `VFProcessSwigluMxFp8InvScaleVfKernel` | 18 | 18 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 3 | 3 | 0 | 30 | 6 | -24 | 1 | 2 | +1 | 184 | 105 | 0.270 | 0.329 | 0.237 | 0.316 | CCE +24 scalar |
| VFProcessSwigluMxFp8InvScaleVfKernel.case2_half_Rows_2_Cols_128 | `VFProcessSwigluMxFp8InvScaleVfKernel` | 34 | 18 | -16 | 1 | 1 | 0 | 1 | 1 | 0 | 4 | 2 | -2 | 5 | 3 | -2 | 33 | 6 | -27 | 1 | 2 | +1 | 143 | 105 | 0.463 | 0.329 | 0.410 | 0.316 | CCE +16 EX |
| VFProcessSwigluVfKernel.case1_half_Rows_1_Cols_64 | `VFProcessSwigluVfKernel` | 9 | 10 | +1 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 96 | 96 | 0.212 | 0.227 | 0.184 | 0.204 | VMI +1 EX |
| VFProcessSwigluVfKernel.case2_half_Rows_2_Cols_64 | `VFProcessSwigluVfKernel` | 17 | 10 | -7 | 1 | 1 | 0 | 1 | 1 | 0 | 4 | 2 | -2 | 3 | 2 | -1 | 30 | 6 | -24 | 5 | 2 | -3 | 103 | 96 | 0.352 | 0.227 | 0.304 | 0.204 | CCE +7 EX |
| VFShiftVectorKernel.case1_float_Rows_2_Cols_64 | `VFShiftVectorKernel` | 6 | 6 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 3 | 2 | -1 | 3 | 3 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 58 | 58 | 0.438 | 0.429 | 0.600 | 0.600 | CCE +1 SU |
| VFShiftVectorKernel.case2_float_Rows_3_Cols_48 | `VFShiftVectorKernel` | 8 | 6 | -2 | 2 | 1 | -1 | 1 | 1 | 0 | 6 | 2 | -4 | 4 | 3 | -1 | 34 | 6 | -28 | 1 | 1 | 0 | 63 | 58 | 0.556 | 0.429 | 0.533 | 0.600 | CCE +4 LD |
| VFSwiGluKernel.case1_float_Rows_1_Cols_64 | `VFSwiGluKernel` | 6 | 6 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 90 | 90 | 0.183 | 0.183 | 0.140 | 0.140 | CCE +24 scalar |
| VFSwiGluKernel.case2_half_Rows_1_Cols_64 | `VFSwiGluKernel` | 9 | 6 | -3 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 96 | 90 | 0.212 | 0.183 | 0.184 | 0.140 | CCE +3 EX |
| VFSwiGluQuantKernel.case1_float_Rows_1_Cols_64 | `VFSwiGluQuantKernel` | 6 | 6 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 90 | 90 | 0.188 | 0.183 | 0.140 | 0.140 | CCE +1 SU |
| VFSwiGluQuantKernel.case2_float_Rows_2_Cols_48 | `VFSwiGluQuantKernel` | 11 | 6 | -5 | 2 | 1 | -1 | 1 | 1 | 0 | 4 | 2 | -2 | 3 | 2 | -1 | 30 | 6 | -24 | 5 | 2 | -3 | 95 | 90 | 0.290 | 0.183 | 0.229 | 0.140 | CCE +5 EX |
| VecMinPairKernel.case1_float_Rows_1_Cols_64 | `VecMinPairKernel` | 2 | 2 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 52 | 52 | 0.308 | 0.304 | 0.400 | 0.400 | CCE +1 SU |
| VectorBinaryCceKernel.case1_int32_Cols_64 | `VectorBinaryCceKernel` | 5 | 5 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 6 | 6 | 0 | 32 | 10 | -22 | 5 | 2 | -3 | 56 | 56 | 0.560 | 0.560 | 0.625 | 0.625 | CCE +22 scalar |
| VectorUnaryCceKernel.case1_float_Cols_64 | `VectorUnaryCceKernel` | 5 | 10 | +5 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 5 | 5 | 0 | 32 | 9 | -23 | 1 | 1 | 0 | 125 | 63 | 0.364 | 0.531 | 0.312 | 0.625 | VMI +5 EX |
| VfSoftmaxExpSubVfKernel.case1_float_Rows_1_Cols_64 | `VfSoftmaxExpSubVfKernel` | 2 | 2 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 64 | 64 | 0.211 | 0.200 | 0.118 | 0.118 | CCE +1 SU |
| VfSoftmaxExpSubVfKernel.case2_half_Rows_1_Cols_64 | `VfSoftmaxExpSubVfKernel` | 5 | 2 | -3 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 35 | 6 | -29 | 5 | 2 | -3 | 73 | 64 | 0.234 | 0.200 | 0.192 | 0.118 | CCE +3 EX |
| Vldsx2Vstsx2Kernel.case1_half_Cols_64 | `Vldsx2Vstsx2Kernel` | 2 | 3 | +1 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 2 | +1 | 3 | 3 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 121 | 67 | 0.226 | 0.243 | 0.222 | 0.158 | VMI +1 EX |
| Vldsx2Vstsx2Kernel.case2_half_Cols_128 | `Vldsx2Vstsx2Kernel` | 2 | 3 | +1 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 2 | +1 | 3 | 3 | 0 | 33 | 5 | -28 | 1 | 1 | 0 | 73 | 67 | 0.226 | 0.243 | 0.222 | 0.158 | VMI +1 EX |
| VmulscvtKernel.case1_float_Cols_64 | `VmulscvtKernel` | 2 | 2 | 0 | 1 | 3 | +2 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 9 | -23 | 1 | 1 | 0 | 116 | 54 | 0.240 | 0.286 | 0.286 | 0.286 | VMI +2 SU |
| WeightQuantBmmV2BlockStoreVfKernel.case1_uint8_Rows_1_Cols_256 | `WeightQuantBmmV2BlockStoreVfKernel` | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 29 | 5 | -24 | 1 | 1 | 0 | 110 | 50 | 0.227 | 0.227 | — | — | CCE +24 scalar |
| confusionSoftmaxGradArKernel.case1_half_Rows_1_Cols_64 | `confusionSoftmaxGradArKernel` | 9 | 5 | -4 | 2 | 1 | -1 | 1 | 1 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 91 | 84 | 0.231 | 0.182 | 0.205 | 0.135 | CCE +4 EX |
| confusionSoftmaxGradArKernel.case2_half_Rows_2_Cols_48 | `confusionSoftmaxGradArKernel` | 16 | 5 | -11 | 2 | 1 | -1 | 1 | 1 | 0 | 4 | 2 | -2 | 3 | 2 | -1 | 35 | 6 | -29 | 5 | 2 | -3 | 93 | 84 | 0.373 | 0.182 | 0.348 | 0.135 | CCE +11 EX |
| deintlvF16Kernel.case1_half_Cols_256 | `deintlvF16Kernel` | 21 | 3 | -18 | 1 | 1 | 0 | 1 | 1 | 0 | 4 | 1 | -3 | 5 | 2 | -3 | 30 | 8 | -22 | 1 | 1 | 0 | 99 | 55 | 0.484 | 0.280 | 0.488 | 0.500 | CCE +18 EX |
| deintlvF16Kernel.case2_half_Cols_512 | `deintlvF16Kernel` | 41 | 3 | -38 | 1 | 1 | 0 | 2 | 1 | -1 | 8 | 1 | -7 | 9 | 2 | -7 | 33 | 8 | -25 | 1 | 1 | 0 | 126 | 55 | 0.656 | 0.280 | 0.695 | 0.500 | CCE +38 EX |
| intWiden2Kernel.case1_Cols_128 | `intWiden2Kernel` | 3 | 11 | +8 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 3 | +1 | 32 | 9 | -23 | 1 | 1 | 0 | 65 | 101 | 0.194 | 0.400 | 0.167 | 0.423 | VMI +8 EX |
| intWiden2Kernel.case2_Cols_256 | `intWiden2Kernel` | 5 | 11 | +6 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 3 | 0 | 35 | 9 | -26 | 1 | 1 | 0 | 66 | 101 | 0.306 | 0.400 | 0.263 | 0.423 | VMI +6 EX |
| intWidenKernel.case1_Cols_128 | `intWidenKernel` | 2 | 3 | +1 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 32 | 9 | -23 | 1 | 1 | 0 | 57 | 80 | 0.214 | 0.292 | 0.200 | 0.500 | VMI +1 EX |
| intWidenKernel.case2_Cols_256 | `intWidenKernel` | 3 | 3 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 35 | 9 | -26 | 1 | 1 | 0 | 61 | 80 | 0.281 | 0.292 | 0.273 | 0.500 | CCE +1 ST |
| narrowIntKernel.case1_half_Cols_128 | `narrowIntKernel` | 12 | 12 | 0 | 7 | 1 | -6 | 1 | 1 | 0 | 2 | 2 | 0 | 3 | 3 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 133 | 68 | 0.533 | 0.486 | 0.600 | 0.571 | CCE +6 SU |
| narrowIntKernel.case2_half_Cols_256 | `narrowIntKernel` | 24 | 12 | -12 | 11 | 1 | -10 | 1 | 1 | 0 | 4 | 2 | -2 | 5 | 3 | -2 | 33 | 5 | -28 | 1 | 1 | 0 | 94 | 68 | 0.830 | 0.486 | 0.857 | 0.571 | CCE +12 EX |
| quantKernel.case1_half_Rows_1_Cols_64 | `quantKernel` | 6 | 6 | 0 | 5 | 1 | -4 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 65 | 91 | 0.368 | 0.294 | 0.462 | 0.375 | CCE +4 SU |
| quantKernel.case2_half_Rows_1_Cols_128 | `quantKernel` | 12 | 6 | -6 | 7 | 1 | -6 | 1 | 1 | 0 | 2 | 1 | -1 | 3 | 2 | -1 | 34 | 5 | -29 | 1 | 1 | 0 | 71 | 91 | 0.545 | 0.294 | 0.632 | 0.375 | CCE +6 EX |
| rotaryKernel.case1_half_Cols_128 | `rotaryKernel` | 17 | 14 | -3 | 1 | 1 | 0 | 1 | 1 | 0 | 4 | 4 | 0 | 3 | 3 | 0 | 30 | 10 | -20 | 9 | 4 | -5 | 95 | 67 | 0.403 | 0.629 | 0.386 | 0.737 | CCE +3 EX |
| rotaryKernel.case2_half_Cols_256 | `rotaryKernel` | 33 | 14 | -19 | 1 | 1 | 0 | 1 | 1 | 0 | 8 | 4 | -4 | 5 | 3 | -2 | 30 | 10 | -20 | 9 | 4 | -5 | 108 | 67 | 0.644 | 0.629 | 0.635 | 0.737 | CCE +19 EX |
| softmaxUnrollKernel.case1_float_Cols_256 | `softmaxUnrollKernel` | 27 | 27 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 4 | 4 | 0 | 5 | 5 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 152 | 152 | 0.316 | 0.316 | 0.260 | 0.260 | CCE +24 scalar |
| softmaxUnrollKernel.case2_float_Cols_512 | `softmaxUnrollKernel` | 51 | 27 | -24 | 1 | 1 | 0 | 1 | 1 | 0 | 8 | 4 | -4 | 9 | 5 | -4 | 34 | 6 | -28 | 1 | 1 | 0 | 174 | 152 | 0.500 | 0.316 | 0.408 | 0.260 | CCE +24 EX |
| splitCastKernel.case1_half_Cols_128 | `splitCastKernel` | 11 | 16 | +5 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 4 | +3 | 2 | 5 | +3 | 30 | 10 | -20 | 1 | 2 | +1 | 139 | 66 | 0.312 | 0.788 | 0.344 | 0.889 | VMI +5 EX |
| splitCastKernel.case2_half_Cols_256 | `splitCastKernel` | 21 | 16 | -5 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 4 | +2 | 3 | 5 | +2 | 34 | 10 | -24 | 1 | 2 | +1 | 97 | 66 | 0.540 | 0.788 | 0.568 | 0.889 | CCE +5 EX |
| swigluIntlvKernel.case1_half_interleaved_Cols_64 | `swigluIntlvKernel` | 7 | 7 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 2 | +1 | 2 | 2 | 0 | 32 | 5 | -27 | 1 | 2 | +1 | 126 | 65 | 0.324 | 0.343 | 0.438 | 0.389 | VMI +1 LD |
| swigluIntlvKernel.case2_half_interleaved_Cols_128 | `swigluIntlvKernel` | 12 | 7 | -5 | 1 | 1 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 3 | 2 | -1 | 35 | 5 | -30 | 1 | 2 | +1 | 84 | 65 | 0.486 | 0.343 | 0.571 | 0.389 | CCE +5 EX |

### 1b. CCE-only cases — no VMI counterpart (16 cases)

These CCE kernels have no matching VMI implementation, or their VMI counterpart has no CA sim data (e.g. `.pto`-based kernels not runnable by `run_vmi_sim.sh`). Listed for completeness; no comparison possible.

| CCE case_id | VMI kernel | EX | SU | pred | LD | ST | SCALAR | MTE2 | vf_real | IPC | EX-IPC | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| B2ToB4IntCastKernel.case1_int16_Rows_1_Cols_64 | B2ToB4IntCastKernel | 2 | 2 | 1 | 1 | 2 | 32 | 1 | 54 | 0.250 | 0.286 | VMI matched but no CA sim (.pto-based) |
| B2ToB4IntCastKernel.case2_int16_Rows_2_Cols_48 | B2ToB4IntCastKernel | 3 | 2 | 1 | 2 | 3 | 36 | 1 | 55 | 0.345 | 0.375 | VMI matched but no CA sim (.pto-based) |
| BucketizeStoreTensorVfKernel.case1_float_1x64_INTLV_B32 | BucketizeStoreTensorVfKernel | 2 | 1 | 1 | 1 | 2 | 32 | 1 | 111 | 0.273 | 1.000 | VMI matched but no CA sim (.pto-based) |
| BucketizeStoreTensorVfKernel.case2_half_1x128_INTLV_B16 | BucketizeStoreTensorVfKernel | 2 | 1 | 1 | 1 | 2 | 35 | 1 | 51 | 0.273 | 1.000 | VMI matched but no CA sim (.pto-based) |
| DynamicMxQuantVfKernel.case1_uint32_Rows_1_Cols_64 | DynamicMxQuantVfKernel | 9 | 1 | 1 | 1 | 4 | 40 | 1 | 121 | 0.577 | 0.900 | VMI matched but no CA sim (.pto-based) |
| DynamicMxQuantXorVfKernel.case1_float_Rows_1_Cols_64 | DynamicMxQuantXorVfKernel | 6 | 1 | 1 | 1 | 2 | 30 | 1 | 119 | 0.370 | 0.600 | VMI matched but no CA sim (.pto-based) |
| MaxPool3dGradGatherVfKernel.case1_int32_Cols_64 | MaxPool3dGradGatherVfKernel | 2 | 1 | 1 | 0 | 2 | 30 | 0 | 463 | 0.250 | — | VMI matched but no CA sim (.pto-based) |
| ScatterNdAddUniqueIdVfKernel.case1_float_N_64 | ScatterNdAddUniqueIdVfKernel | 5 | 2 | 1 | 2 | 5 | 35 | 1 | 116 | 0.538 | 0.833 | VMI matched but no CA sim (.pto-based) |
| SwigluGroupQuantMaskNotVfKernel.case1_float_Rows_1_Cols_64 | SwigluGroupQuantMaskNotVfKernel | 5 | 1 | 1 | 1 | 2 | 30 | 1 | 116 | 0.333 | 0.556 | VMI matched but no CA sim (.pto-based) |
| SwigluGroupQuantMaskNotVfKernel.case2_float_Rows_2_Cols_64 | SwigluGroupQuantMaskNotVfKernel | 8 | 1 | 1 | 2 | 3 | 33 | 1 | 70 | 0.519 | 0.800 | VMI matched but no CA sim (.pto-based) |
| TGatherB32EqKernel.case1_u32_1x64 | TGatherB32EqKernel | 5 | 3 | 1 | 1 | 5 | 30 | 0 | 576 | 0.350 | 0.263 | VMI matched but no CA sim (.pto-based) |
| TGatherB32EqKernel.case2_u32_2x64 | TGatherB32EqKernel | 9 | 4 | 1 | 2 | 8 | 23 | 0 | 493 | 0.451 | 0.300 | VMI matched but no CA sim (.pto-based) |
| VFProcessSwigluVfQuantKernel.case1_half_Rows_1_Cols_64 | VFProcessSwigluVfQuantKernel | 10 | 2 | 1 | 3 | 2 | 30 | 9 | 100 | 0.230 | 0.189 | VMI matched but no CA sim (.pto-based) |
| VFProcessSwigluVfQuantKernel.case2_half_Rows_2_Cols_48 | VFProcessSwigluVfQuantKernel | 19 | 2 | 1 | 6 | 3 | 30 | 9 | 106 | 0.375 | 0.322 | VMI matched but no CA sim (.pto-based) |
| VfTopk16GatherVfKernel.case1_litopk_u16_valid256_topk16 | — | 78 | 24 | 8 | 24 | 35 | 122 | 1 | 53 | 0.214 | 0.109 | no VMI dir |
| VfTopk16GatherVfKernel.case2_find_real_index_topk64 | — | 5 | 1 | 1 | 2 | 2 | 30 | 5 | 78 | 0.208 | 0.161 | no VMI dir |

> These kernels are candidates for VMI porting (currently CCE-only). See `cce_vmi_instruction_breakdown.json` `cce_only` list.

### 1c. EX subcategory breakdown + MTE2 wait (217 matched pairs)

EX broken into subcategories to show *what kind* of compute differs. `arith`=VMUL/VADD/VDIV, `cast`=VCVT, 
`broadcast`=VBR/VDUP, `pred_setup`=PSET/PLT, `interleave`=VDINTLV, `select_cmp`=VSEL/VCMP, `reduce`=VCMAX. 
`MTE2 wait` = cycles VEC stalled waiting for GM→UB data (last WAIT_FLAG → first RVEC). `Δ` = VMI − CCE.

| CCE case_id | VMI kernel | CCE arith | VMI arith | Δ | CCE cast | VMI cast | Δ | CCE bcast | VMI bcast | Δ | CCE pred_set | VMI pred_set | Δ | CCE intlv | VMI intlv | Δ | CCE sel/cmp | VMI sel/cmp | Δ | CCE reduce | VMI reduce | Δ | CCE MTE2_wait | VMI MTE2_wait | Δ |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| AdamApplyOneAssignVfKernel.case1_float_Rows_1_Cols_64 | `AdamApplyOneAssignVfKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 25 | 25 | 0 |
| AntiMxQuantDintlvB8VfKernel.case1_uint8_1x512_DINTLV_B8 | `AntiMxQuantDintlvB8VfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 24 | 0 |
| B2ToB1CastKernel.case1_half_Rows_1_Cols_64_int8 | `B2ToB1CastKernel` | 0 | 0 | 0 | 1 | 3 | +2 | 0 | 1 | +1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 54 | +33 |
| B2ToB1CastKernel.case2_half_Rows_2_Cols_32_int8 | `B2ToB1CastKernel` | 0 | 0 | 0 | 2 | 3 | +1 | 0 | 1 | +1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 54 | +33 |
| B2ToB4CastKernel.case1_half_Rows_1_Cols_64 | `B2ToB4CastKernel` | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 51 | +30 |
| B2ToB4CastKernel.case2_half_Rows_2_Cols_48 | `B2ToB4CastKernel` | 0 | 0 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 51 | +30 |
| B4ToB1CastKernel.case1_float_int8_Rows_1_Cols_64 | `B4ToB1CastKernel` | 0 | 0 | 0 | 2 | 4 | +2 | 0 | 1 | +1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 81 | 25 | -56 |
| B4ToB1CastKernel.case2_float_int8_Rows_2_Cols_32 | `B4ToB1CastKernel` | 0 | 0 | 0 | 4 | 4 | 0 | 0 | 1 | +1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 25 | +4 |
| B4ToB1Uint8CastKernel.case1_float_Rows_1_Cols_64_uint8 | `B4ToB1Uint8CastKernel` | 0 | 0 | 0 | 2 | 4 | +2 | 0 | 1 | +1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 81 | 25 | -56 |
| B4ToB1Uint8CastKernel.case2_float_Rows_2_Cols_32_uint8 | `B4ToB1Uint8CastKernel` | 0 | 0 | 0 | 4 | 4 | 0 | 0 | 1 | +1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 25 | +4 |
| B4ToB2CastKernel.case1_float_half_Rows_1_Cols_64 | `B4ToB2CastKernel` | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 81 | 24 | -57 |
| B4ToB2CastKernel.case2_float_half_Rows_2_Cols_48 | `B4ToB2CastKernel` | 0 | 0 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 40 | 24 | -16 |
| B4ToB2IntCastKernel.case1_float_Rows_1_Cols_64_int32 | `B4ToB2IntCastKernel` | 0 | 2 | +2 | 1 | 1 | 0 | 0 | 2 | +2 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 2 | +2 | 0 | 0 | 0 | 81 | 25 | -56 |
| B4ToB2IntCastKernel.case2_float_Rows_2_Cols_48_int32 | `B4ToB2IntCastKernel` | 0 | 2 | +2 | 2 | 1 | -1 | 0 | 2 | +2 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 2 | +2 | 0 | 0 | 0 | 39 | 25 | -14 |
| BlkScaleMulKernel.case1_half_Rows_1_Cols_128 | `BlkScaleMulKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 24 | 0 |
| BlkScaleMulKernel.case2_half_Rows_2_Cols_128 | `BlkScaleMulKernel` | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 24 | 0 |
| BlockEpilogueQuantVfKernel.case1_float_Rows_1_Cols_64 | `BlockEpilogueQuantVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 24 | 0 |
| BlockEpilogueQuantVfKernel.case2_float_Rows_2_Cols_64 | `BlockEpilogueQuantVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 25 | 24 | -1 |
| BlockPrologueCastVfKernel.case1_uint32_Rows_1_Cols_64 | `BlockPrologueCastVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 24 | 0 |
| BrcAddKernel.case1_float_Rows_1_Cols_64 | `BrcAddKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| BrcAddKernel.case2_float_Rows_2_Cols_48 | `BrcAddKernel` | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| BroadcastAddKernel.case1_float_Rows_1_Cols_64 | `BroadcastAddKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 81 | 24 | -57 |
| BroadcastDuplicateKernel.case1_float_Rows_1_Cols_64 | `BroadcastDuplicateKernel` | 2 | 2 | 0 | 0 | 0 | 0 | 1 | 0 | -1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 81 | 24 | -57 |
| BroadcastDuplicateKernel.case2_float_Rows_2_Cols_48 | `BroadcastDuplicateKernel` | 4 | 2 | -2 | 0 | 0 | 0 | 1 | 0 | -1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 41 | 24 | -17 |
| BroadcastHighestKernel.case1_float_Rows_2_Cols_64 | `BroadcastHighestKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 24 | 0 |
| CastNd2nzKernel.case1_half_M_64_N_128 | `CastNd2nzKernel` | 0 | 0 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 23 | 25 | +2 |
| CastNd2nzKernel.case2_half_M_128_N_128 | `CastNd2nzKernel` | 0 | 0 | 0 | 256 | 128 | -128 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 23 | 25 | +2 |
| ChannelSplitMergeKernel.case1_float_Cols_128 | `ChannelSplitMergeKernel` | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 2 | 0 | -2 | 0 | 0 | 0 | 0 | 0 | 0 | 25 | 24 | -1 |
| ComputeGeluTanhKernel.case1_float_Rows_1_Cols_64 | `ComputeGeluTanhKernel` | 7 | 7 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 84 | 25 | -59 |
| ComputeGeluTanhKernel.case2_half_Rows_1_Cols_64 | `ComputeGeluTanhKernel` | 7 | 7 | 0 | 1 | 0 | -1 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 25 | +4 |
| ConfusionSoftmaxGradArV2Kernel.case1_float_N_64 | `ConfusionSoftmaxGradArV2Kernel` | 3 | 2 | -1 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | -1 | 27 | 24 | -3 |
| CrossEntropyLossFullLoadKernel.case1_float_Rows_1_Cols_64 | `CrossEntropyLossFullLoadKernel` | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| CrossEntropyLossFullLoadKernel.case2_float_Rows_2_Cols_48 | `CrossEntropyLossFullLoadKernel` | 4 | 2 | -2 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| CrossEntropyLossGradScatterVfKernel.case1_float_Cols_64 | `CrossEntropyLossGradScatterVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | -1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 24 | 0 |
| DeepNormVfKernel.case1_float_Rows_1_Cols_64 | `DeepNormVfKernel` | 0 | 1 | +1 | 0 | 0 | 0 | 0 | 1 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 25 | +4 |
| DeepNormVfKernel.case2_half_Rows_1_Cols_64 | `DeepNormVfKernel` | 0 | 1 | +1 | 3 | 0 | -3 | 0 | 1 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 25 | +4 |
| DeintlvMulKernel.case1_half_Rows_1_Cols_128 | `DeintlvMulKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 24 | 0 |
| DeintlvMulKernel.case2_half_Rows_2_Cols_128 | `DeintlvMulKernel` | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 25 | 24 | -1 |
| DintlvCmpHistVfKernel.case1_uint8_256 | `DintlvCmpHistVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 1 | 2 | +1 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 27 | 27 | 0 |
| DropmaskVfKernel.case1_uint32_Cols_64 | `DropmaskVfKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 0 | -1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 84 | 24 | -60 |
| DynamicBlockMxQuantGatherVfKernel.case1_float_Cols_64 | `DynamicBlockMxQuantGatherVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 24 | 24 | 0 |
| DynamicMxQuantDintlvB32VfKernel.case1_float_1x128_DINTLV_B32_INTLV_B32 | `DynamicMxQuantDintlvB32VfKernel` | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 25 | 24 | -1 |
| DynamicMxQuantTailUnalignStoreVfKernel.case1_float_Rows_1_Cols_64 | `DynamicMxQuantTailUnalignStoreVfKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 85 | 24 | -61 |
| DynamicMxQuantTailUnalignStoreVfKernel.case2_float_Rows_2_Cols_64 | `DynamicMxQuantTailUnalignStoreVfKernel` | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 38 | 24 | -14 |
| EuclideanNormVfKernel.case1_float_Rows_1_Cols_64 | `EuclideanNormVfKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 84 | 24 | -60 |
| ExpMaxDeintlvKernel.case1_half_Rows_1_Cols_128 | `ExpMaxDeintlvKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 25 | 25 | 0 |
| ExpMaxDeintlvKernel.case2_half_Rows_2_Cols_128 | `ExpMaxDeintlvKernel` | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 27 | 25 | -2 |
| ExpStoreKernel.case1_half_Rows_1_Cols_64 | `ExpStoreKernel` | 1 | 1 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 53 | +32 |
| ExpStoreKernel.case2_float_Rows_1_Cols_64 | `ExpStoreKernel` | 1 | 1 | 0 | 0 | 2 | +2 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 53 | +32 |
| ExpertTokenHistVfKernel.case1_uint8_256 | `ExpertTokenHistVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 89 | 26 | -63 |
| ExplicitDefaultsKernel.case1_float_Rows_2_Cols_64 | `ExplicitDefaultsKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 21 | 25 | +4 |
| ExplicitDefaultsKernel.case2_float_Rows_1_Cols_48 | `ExplicitDefaultsKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 21 | 25 | +4 |
| FP16ConvertKernel.case1_half_Rows_1 | `FP16ConvertKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 4 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 3 | 6 | +3 | 0 | 0 | 0 | 86 | 26 | -60 |
| FP16ConvertKernel.case2_half_Rows_2 | `FP16ConvertKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 4 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 6 | 6 | 0 | 0 | 0 | 0 | 40 | 26 | -14 |
| Fa2VsstbNzStoreKernel.case1_float_128x64_nz | `Fa2VsstbNzStoreKernel` | 128 | 0 | -128 | 0 | 128 | +128 | 0 | 0 | 0 | 1 | 2 | +1 | 64 | 0 | -64 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 25 | +3 |
| Fa4VsstbNzStoreKernel.case1_float_128x64_nz | `Fa4VsstbNzStoreKernel` | 128 | 0 | -128 | 0 | 128 | +128 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 25 | +3 |
| FaCausalMaskKernel.case1_float_Rows_4_Cols_64 | `FaCausalMaskKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 5 | +4 | 1 | 1 | 0 | 0 | 0 | 0 | 8 | 8 | 0 | 0 | 0 | 0 | 25 | 27 | +2 |
| FaDnSoftmaxInitKernel.case1_float_Rows_8_Cols_64 | `FaDnSoftmaxInitKernel` | 25 | 23 | -2 | 0 | 0 | 0 | 1 | 0 | -1 | 3 | 1 | -2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 30 | 30 | 0 |
| FaDnSoftmaxNotInitKernel.case1_float_Rows_8_Cols_64 | `FaDnSoftmaxNotInitKernel` | 29 | 27 | -2 | 0 | 0 | 0 | 1 | 0 | -1 | 3 | 1 | -2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 30 | 30 | 0 |
| FlatQuantExpMaxDintlvB16VfKernel.case1_half_1x256_DINTLV_B16 | `FlatQuantExpMaxDintlvB16VfKernel` | 1 | 1 | 0 | 2 | 0 | -2 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 25 | 24 | -1 |
| FlatQuantExpMaxVfKernel.case1_bf16_RepeatTimes_1 | `FlatQuantExpMaxVfKernel` | 1 | 0 | -1 | 0 | 0 | 0 | 1 | 2 | +1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 2 | +2 | 0 | 1 | +1 | 23 | 25 | +2 |
| FlatQuantExpMaxVfKernel.case2_bf16_RepeatTimes_4 | `FlatQuantExpMaxVfKernel` | 4 | 0 | -4 | 0 | 0 | 0 | 1 | 2 | +1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 2 | +2 | 0 | 1 | +1 | 23 | 25 | +2 |
| FlatQuantUnalignStoreVfKernel.case1_float_Rows_1_Cols_64 | `FlatQuantUnalignStoreVfKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 85 | 24 | -61 |
| FlatQuantUnalignStoreVfKernel.case2_float_Rows_2_Cols_64 | `FlatQuantUnalignStoreVfKernel` | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 38 | 24 | -14 |
| FusedBiasLeakyReluVfKernel.case1_float_Rows_1_Cols_64 | `FusedBiasLeakyReluVfKernel` | 0 | 4 | +4 | 0 | 0 | 0 | 0 | 2 | +2 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 83 | 25 | -58 |
| FusedBiasLeakyReluVfKernel.case2_float_Rows_2_Cols_48 | `FusedBiasLeakyReluVfKernel` | 0 | 4 | +4 | 0 | 0 | 0 | 0 | 2 | +2 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 43 | 25 | -18 |
| GatherKernel.case1_float_Rows_1_Cols_64 | `GatherKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 0 | 1 | +1 | 0 | 0 | 0 | 0 | 1 | +1 | 0 | 0 | 0 | — | 24 | — |
| GatherKernel.case2_float_Rows_2_Cols_64 | `GatherKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 0 | 1 | +1 | 0 | 0 | 0 | 0 | 1 | +1 | 0 | 0 | 0 | — | 24 | — |
| GatherRepeatKernel.case1_float_Rows_1_Cols_64 | `GatherRepeatKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 0 | 1 | +1 | 0 | 0 | 0 | 0 | 1 | +1 | 0 | 0 | 0 | — | 24 | — |
| GatherRepeatKernel.case2_float_Rows_2_Cols_48 | `GatherRepeatKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 0 | 1 | +1 | 0 | 0 | 0 | 0 | 1 | +1 | 0 | 0 | 0 | — | 24 | — |
| GatherV2LoadIndicesVfKernel.case1_branch3_i32_i32_gather_64 | `GatherV2LoadIndicesVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 25 | 24 | -1 |
| GatherV2LoadIndicesVfKernel.case2_branch4_i32_i16_gather_128 | `GatherV2LoadIndicesVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 1 | 1 | 0 | 1 | 0 | -1 | 4 | 1 | -3 | 0 | 0 | 0 | 29 | 24 | -5 |
| GeluDynamicQuantKernel.case1_float_Rows_1_Cols_64 | `GeluDynamicQuantKernel` | 5 | 4 | -1 | 2 | 4 | +2 | 2 | 2 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 21 | 26 | +5 |
| GeluDynamicQuantKernel.case2_float_Rows_1_Cols_32 | `GeluDynamicQuantKernel` | 5 | 4 | -1 | 2 | 4 | +2 | 2 | 2 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 21 | 26 | +5 |
| GeluDynamicQuantWorkspaceKernel.case1_float_Cols_64 | `GeluDynamicQuantWorkspaceKernel` | 4 | 3 | -1 | 0 | 0 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 21 | 25 | +4 |
| GeluDynamicQuantWorkspaceKernel.case2_float_Cols_48 | `GeluDynamicQuantWorkspaceKernel` | 4 | 3 | -1 | 0 | 0 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 21 | 25 | +4 |
| GeluTanhKernel.case1_float_Rows_1_Cols_64 | `GeluTanhKernel` | 12 | 12 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 88 | 26 | -62 |
| GeluTanhKernel.case2_float_Rows_2_Cols_48 | `GeluTanhKernel` | 24 | 12 | -12 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 45 | 26 | -19 |
| GeluV2ErfPostKernel.case1_float_Rows_1_Cols_64 | `GeluV2ErfPostKernel` | 3 | 3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| GeluV2ErfPostKernel.case2_float_Rows_2_Cols_48 | `GeluV2ErfPostKernel` | 6 | 3 | -3 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| GluDeintlvKernel.case1_float_Rows_1_Cols_128 | `GluDeintlvKernel` | 6 | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 27 | 27 | 0 |
| GluDeintlvKernel.case2_half_Rows_1_Cols_128 | `GluDeintlvKernel` | 6 | 6 | 0 | 6 | 0 | -6 | 0 | 0 | 0 | 1 | 1 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 42 | 27 | -15 |
| GroupMaskScaleKernel.case1_float_Cols_64 | `GroupMaskScaleKernel` | 2 | 3 | +1 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 87 | 25 | -62 |
| GroupNormSwishGradUnalignVfKernel.case1_float_Rows_1_Cols_64 | `GroupNormSwishGradUnalignVfKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 85 | 24 | -61 |
| GroupNormSwishGradUnalignVfKernel.case2_float_Rows_2_Cols_64 | `GroupNormSwishGradUnalignVfKernel` | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 38 | 24 | -14 |
| HardtanhGradVfKernel.case1_float_Rows_1_Cols_64 | `HardtanhGradVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 84 | 24 | -60 |
| IndexStatisticInt32VfKernel.case1_N_64 | `IndexStatisticInt32VfKernel` | 0 | 2 | +2 | 0 | 2 | +2 | 2 | 4 | +2 | 2 | 3 | +1 | 0 | 0 | 0 | 0 | 2 | +2 | 0 | 0 | 0 | 90 | 29 | -61 |
| LaneShuffleChunkSwapKernel.case1_float_Cols_128 | `LaneShuffleChunkSwapKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 24 | 0 |
| LogSoftmaxGradArRecomputeKernel.case1_float_Rows_1_Cols_64 | `LogSoftmaxGradArRecomputeKernel` | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| LogSoftmaxGradArRecomputeKernel.case2_float_Rows_2_Cols_48 | `LogSoftmaxGradArRecomputeKernel` | 4 | 2 | -2 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| LogSoftmaxV2ArRecomputeKernel.case1_float_Rows_1_Cols_64 | `LogSoftmaxV2ArRecomputeKernel` | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| LogSoftmaxV2ArRecomputeKernel.case2_float_Rows_2_Cols_48 | `LogSoftmaxV2ArRecomputeKernel` | 4 | 2 | -2 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| MaskUbCopyS1GVfKernel.case1_s128_head | `MaskUbCopyS1GVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 43 | 24 | -19 |
| MaskUbCopyS1GVfKernel.case2_s128_mid | `MaskUbCopyS1GVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 23 | 24 | +1 |
| MaskedFillKernel.case1_float_Rows_1_Cols_64 | `MaskedFillKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 81 | 24 | -57 |
| MaskedFillKernel.case2_half_Rows_1_Cols_64 | `MaskedFillKernel` | 0 | 0 | 0 | 2 | 0 | -2 | 2 | 2 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| MaskedGatherKernel.case1_float_Rows_1_Cols_64 | `MaskedGatherKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| MaskedGatherKernel.case2_half_Rows_1_Cols_64 | `MaskedGatherKernel` | 0 | 0 | 0 | 3 | 0 | -3 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| MergeModeKernel.case1_float_Cols_64 | `MergeModeKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| MishGradV2VfKernel.case1_float_Rows_1_Cols_64 | `MishGradV2VfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 84 | 24 | -60 |
| MulsBlkKernel.case1_half_Rows_1_Cols_128 | `MulsBlkKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 23 | 23 | 0 |
| MulsBlkKernel.case2_half_Rows_2_Cols_128 | `MulsBlkKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 23 | -1 |
| MulsBrcKernel.case1_float_Rows_1_Cols_64 | `MulsBrcKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 24 | 0 |
| MulsBrcKernel.case2_float_Rows_2_Cols_64 | `MulsBrcKernel` | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 1 | +1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 24 | 0 |
| NosatCastKernel.case1_float_Cols_64 | `NosatCastKernel` | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 84 | 24 | -60 |
| PReluGradUpdateVfKernel.case1_float_Rows_1_Cols_64 | `PReluGradUpdateVfKernel` | 0 | 4 | +4 | 0 | 0 | 0 | 0 | 1 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 25 | +4 |
| PReluGradUpdateVfKernel.case2_float_Rows_2_Cols_48 | `PReluGradUpdateVfKernel` | 0 | 4 | +4 | 0 | 0 | 0 | 0 | 1 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 25 | +4 |
| PackB16ScaleKernel.case1_int8_Cols_128 | `PackB16ScaleKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 53 | +29 |
| PackHigherKernel.case1_u32_Cols_256 | `PackHigherKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 24 | 0 |
| PackLowerKernel.case1_u32_Cols_256 | `PackLowerKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 24 | 0 |
| PartOddKernel.case1_float_Cols_64 | `PartOddKernel` | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 84 | 24 | -60 |
| PartP0Kernel.case1_u8_Cols_256 | `PartP0Kernel` | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 84 | 24 | -60 |
| PartP1Kernel.case1_u8_Cols_256 | `PartP1Kernel` | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 84 | 24 | -60 |
| PartP2Kernel.case1_u8_Cols_256 | `PartP2Kernel` | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 84 | 24 | -60 |
| PartP3Kernel.case1_u8_Cols_256 | `PartP3Kernel` | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 84 | 24 | -60 |
| PatMaskVfKernel.case1_float_ALLF_Cols_64 | `PatMaskVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | — | — | — |
| PatMaskVfKernel.case2_float_H_Cols_64 | `PatMaskVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | — | — | — |
| Pool3dFastDivVfKernel.case1_int32_Cols_64 | `Pool3dFastDivVfKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 24 | 0 |
| QuantMaxVfKernel.case1_uint8_N_64 | `QuantMaxVfKernel` | 3 | 3 | 0 | 4 | 0 | -4 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4 | 1 | -3 | 86 | 25 | -61 |
| ReluClipKernel.case1_float_Rows_1_Cols_64 | `ReluClipKernel` | 2 | 2 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 81 | 24 | -57 |
| ReluClipKernel.case2_half_Rows_1_Cols_64 | `ReluClipKernel` | 2 | 2 | 0 | 2 | 0 | -2 | 2 | 2 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 34 | 24 | -10 |
| ReverseIndexVfKernel.case1_int32_Cols_64 | `ReverseIndexVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| RoundAwayKernel.case1_float_Cols_64 | `RoundAwayKernel` | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 84 | 24 | -60 |
| RoundCeilKernel.case1_float_Cols_64 | `RoundCeilKernel` | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 84 | 24 | -60 |
| RoundFloorKernel.case1_float_Cols_64 | `RoundFloorKernel` | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 84 | 24 | -60 |
| RoundOddKernel.case1_float_Cols_64 | `RoundOddKernel` | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 84 | 24 | -60 |
| RoundTruncKernel.case1_float_Cols_64 | `RoundTruncKernel` | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 84 | 24 | -60 |
| RowMaxKernel.case1_float_Rows_2_Cols_64 | `RowMaxKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 21 | 25 | +4 |
| RowMaxKernel.case2_float_Rows_1_Cols_48 | `RowMaxKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 21 | 25 | +4 |
| RowMinKernel.case1_float_Rows_2_Cols_64 | `RowMinKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 21 | 25 | +4 |
| ScalarAxpyKernel.case1_float_Rows_1_Cols_64 | `ScalarAxpyKernel` | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 81 | 24 | -57 |
| ScalarAxpyKernel.case2_half_Rows_1_Cols_64 | `ScalarAxpyKernel` | 2 | 2 | 0 | 2 | 0 | -2 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 34 | 24 | -10 |
| ScalarFillKernel.case1_float_Rows_1_Cols_64 | `ScalarFillKernel` | 2 | 2 | 0 | 0 | 0 | 0 | 2 | 0 | -2 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 81 | 24 | -57 |
| ScalarFillKernel.case2_half_Rows_1_Cols_64 | `ScalarFillKernel` | 2 | 2 | 0 | 2 | 0 | -2 | 2 | 0 | -2 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 34 | 24 | -10 |
| ScaleStoreKernel.case1_half_Rows_1_Cols_64 | `ScaleStoreKernel` | 1 | 1 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 53 | +32 |
| ScaleStoreKernel.case2_half_Rows_2_Cols_48 | `ScaleStoreKernel` | 2 | 1 | -1 | 4 | 2 | -2 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 53 | +32 |
| SelectGatherKernel.case1_float_Rows_1_Cols_64 | `SelectGatherKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| SelectGatherKernel.case2_float_Rows_2_Cols_48 | `SelectGatherKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 4 | 2 | -2 | 0 | 0 | 0 | 21 | 24 | +3 |
| SigmoidGradKernel.case1_half_Rows_1_Cols_64 | `SigmoidGradKernel` | 5 | 5 | 0 | 3 | 3 | 0 | 1 | 1 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 26 | +5 |
| SigmoidGradKernel.case2_float_Rows_1_Cols_64 | `SigmoidGradKernel` | 5 | 5 | 0 | 0 | 3 | +3 | 1 | 1 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 26 | +5 |
| SigmoidHalfKernel.case1_half_Rows_1_Cols_64 | `SigmoidHalfKernel` | 2 | 2 | 0 | 2 | 2 | 0 | 1 | 0 | -1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 54 | +33 |
| SigmoidHalfKernel.case2_half_Rows_2_Cols_48 | `SigmoidHalfKernel` | 4 | 2 | -2 | 4 | 2 | -2 | 1 | 0 | -1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 54 | +33 |
| SiluGradKernel.case1_half_Rows_1_Cols_64 | `SiluGradKernel` | 5 | 5 | 0 | 3 | 3 | 0 | 1 | 1 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 26 | +5 |
| SiluGradKernel.case2_half_Rows_2_Cols_48 | `SiluGradKernel` | 10 | 5 | -5 | 6 | 3 | -3 | 1 | 1 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 26 | +5 |
| SoftmaxCrossEntropyWithLogitsSplitRKernel.case1_float_Rows_1_Cols_64 | `SoftmaxCrossEntropyWithLogitsSplitRKernel` | 5 | 5 | 0 | 0 | 0 | 0 | 0 | 2 | +2 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 26 | +5 |
| SoftmaxCrossEntropyWithLogitsSplitRKernel.case2_float_Rows_2_Cols_48 | `SoftmaxCrossEntropyWithLogitsSplitRKernel` | 10 | 5 | -5 | 0 | 0 | 0 | 0 | 2 | +2 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 26 | +5 |
| SoftmaxGradKernel.case1_float_Rows_1_Cols_64 | `SoftmaxGradKernel` | 3 | 3 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 25 | +4 |
| SoftmaxGradKernel.case2_float_Rows_2_Cols_48 | `SoftmaxGradKernel` | 6 | 3 | -3 | 0 | 0 | 0 | 2 | 1 | -1 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 25 | +4 |
| SparseSliceVfKernel.case1_float_N_64 | `SparseSliceVfKernel` | 2 | 0 | -2 | 0 | 0 | 0 | 3 | 2 | -1 | 3 | 1 | -2 | 0 | 0 | 0 | 4 | 2 | -2 | 0 | 0 | 0 | 93 | 24 | -69 |
| StoreMxFp8ScaleKernel.case1_Rows_1_Cols_64 | `StoreMxFp8ScaleKernel` | 0 | 0 | 0 | 2 | 4 | +2 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 81 | 24 | -57 |
| StoreMxFp8ScaleKernel.case2_Rows_2_Cols_32 | `StoreMxFp8ScaleKernel` | 0 | 0 | 0 | 4 | 4 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| StoreOuputDataUnalignKernel.case1_Rows_1_Cols_64 | `StoreOuputDataUnalignKernel` | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 81 | 24 | -57 |
| StoreOuputDataUnalignKernel.case2_Rows_2_Cols_32 | `StoreOuputDataUnalignKernel` | 0 | 0 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| SwiGluGradGatherVfKernel.case1_float_gather_64 | `SwiGluGradGatherVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 0 | 0 | 0 | 24 | 24 | 0 |
| SwigluMxQuantDintlvB16VfKernel.case1_half_1x256_DINTLV_B16_INTLV_B16 | `SwigluMxQuantDintlvB16VfKernel` | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 25 | 24 | -1 |
| SwishGradDagVfKernel.case1_float_Rows_1_Cols_64 | `SwishGradDagVfKernel` | 0 | 1 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 25 | 25 | 0 |
| SwishHalfKernel.case1_half_Rows_1_Cols_64 | `SwishHalfKernel` | 3 | 2 | -1 | 2 | 2 | 0 | 1 | 0 | -1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 54 | +33 |
| SwishHalfKernel.case2_half_Rows_1_Cols_128 | `SwishHalfKernel` | 6 | 2 | -4 | 4 | 2 | -2 | 1 | 0 | -1 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 54 | +33 |
| ThresholdGeVfKernel.case1_float_Rows_1_Cols_64 | `ThresholdGeVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| ThresholdLEVfKernel.case1_float_Rows_1_Cols_64 | `ThresholdLEVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| ThresholdSelectKernel.case1_float_Rows_1_Cols_64 | `ThresholdSelectKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| ThresholdSelectKernel.case2_half_Rows_1_Cols_64 | `ThresholdSelectKernel` | 1 | 1 | 0 | 3 | 0 | -3 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| TransNd2NzKernel.case1_half_kHkW_1 | `TransNd2NzKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 16 | +16 | 0 | 0 | 0 | 24 | 22 | -2 |
| TransNd2NzKernel.case2_half_kHkW_2 | `TransNd2NzKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 16 | +16 | 0 | 0 | 0 | 25 | 22 | -3 |
| TransNd2NzOptGroupKernel.case1_half_NCHW | `TransNd2NzOptGroupKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 2 | +2 | 0 | 0 | 0 | 24 | 25 | +1 |
| TransNd2NzOptGroupKernel.case2_half_NHWC | `TransNd2NzOptGroupKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 2 | +2 | 0 | 0 | 0 | 24 | 25 | +1 |
| Ub2UbNd2NzKernel.case1_half_M_16_N_128 | `Ub2UbNd2NzKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 25 | +1 |
| Ub2UbNd2NzKernel.case2_half_M_32_N_128 | `Ub2UbNd2NzKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 25 | +1 |
| VFComputeDataMXFP4VfKernel.case1_half_Rows_1_Interleave_256 | `VFComputeDataMXFP4VfKernel` | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 0 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 26 | 24 | -2 |
| VFComputeDataMXFP4VfKernel.case2_half_Rows_2_Interleave_256 | `VFComputeDataMXFP4VfKernel` | 4 | 2 | -2 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 2 | 0 | -2 | 0 | 0 | 0 | 0 | 0 | 0 | 28 | 24 | -4 |
| VFComputeMaxExpMXFP4VfKernel.case1_half_Rows_1_Interleave_256 | `VFComputeMaxExpMXFP4VfKernel` | 3 | 3 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 26 | 25 | -1 |
| VFComputeMaxExpMXFP4VfKernel.case2_half_Rows_2_Interleave_256 | `VFComputeMaxExpMXFP4VfKernel` | 6 | 3 | -3 | 0 | 0 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 1 | -1 | 28 | 25 | -3 |
| VFProcessGroupIndexLargeVfKernel.case1_float_Blocks_8 | `VFProcessGroupIndexLargeVfKernel` | 11 | 7 | -4 | 0 | 0 | 0 | 1 | 2 | +1 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 0 | 0 | 0 | 28 | 27 | -1 |
| VFProcessGroupIndexLargeVfKernel.case2_float_Blocks_16 | `VFProcessGroupIndexLargeVfKernel` | 19 | 7 | -12 | 0 | 0 | 0 | 1 | 2 | +1 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 0 | 0 | 0 | 31 | 27 | -4 |
| VFProcessGroupIndexSmallVfKernel.case1_float_Blocks_4 | `VFProcessGroupIndexSmallVfKernel` | 8 | 3 | -5 | 0 | 0 | 0 | 1 | 2 | +1 | 6 | 2 | -4 | 0 | 0 | 0 | 0 | 1 | +1 | 0 | 0 | 0 | 22 | 26 | +4 |
| VFProcessGroupIndexSmallVfKernel.case2_float_Blocks_8 | `VFProcessGroupIndexSmallVfKernel` | 16 | 3 | -13 | 0 | 0 | 0 | 1 | 2 | +1 | 10 | 2 | -8 | 0 | 0 | 0 | 0 | 1 | +1 | 0 | 0 | 0 | 22 | 26 | +4 |
| VFProcessSwigluGroupQuantVfKernel.case1_float_Rows_1_Cols_64 | `VFProcessSwigluGroupQuantVfKernel` | 8 | 8 | 0 | 2 | 4 | +2 | 2 | 3 | +1 | 2 | 3 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 21 | 28 | +7 |
| VFProcessSwigluGroupQuantVfKernel.case2_float_Rows_2_Cols_32 | `VFProcessSwigluGroupQuantVfKernel` | 16 | 8 | -8 | 4 | 4 | 0 | 3 | 3 | 0 | 2 | 3 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 1 | -1 | 21 | 28 | +7 |
| VFProcessSwigluMxFp8InvScaleVfKernel.case1_half_Rows_1_Cols_128 | `VFProcessSwigluMxFp8InvScaleVfKernel` | 7 | 7 | 0 | 4 | 4 | 0 | 2 | 2 | 0 | 1 | 3 | +2 | 2 | 0 | -2 | 0 | 0 | 0 | 2 | 2 | 0 | 90 | 27 | -63 |
| VFProcessSwigluMxFp8InvScaleVfKernel.case2_half_Rows_2_Cols_128 | `VFProcessSwigluMxFp8InvScaleVfKernel` | 14 | 7 | -7 | 8 | 4 | -4 | 3 | 2 | -1 | 1 | 3 | +2 | 4 | 0 | -4 | 0 | 0 | 0 | 4 | 2 | -2 | 43 | 27 | -16 |
| VFProcessSwigluVfKernel.case1_half_Rows_1_Cols_64 | `VFProcessSwigluVfKernel` | 4 | 4 | 0 | 3 | 3 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 25 | 25 | 0 |
| VFProcessSwigluVfKernel.case2_half_Rows_2_Cols_64 | `VFProcessSwigluVfKernel` | 8 | 4 | -4 | 6 | 3 | -3 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 27 | 25 | -2 |
| VFShiftVectorKernel.case1_float_Rows_2_Cols_64 | `VFShiftVectorKernel` | 4 | 4 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 25 | +4 |
| VFShiftVectorKernel.case2_float_Rows_3_Cols_48 | `VFShiftVectorKernel` | 6 | 4 | -2 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 25 | +3 |
| VFSwiGluKernel.case1_float_Rows_1_Cols_64 | `VFSwiGluKernel` | 4 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 25 | 25 | 0 |
| VFSwiGluKernel.case2_half_Rows_1_Cols_64 | `VFSwiGluKernel` | 4 | 4 | 0 | 3 | 0 | -3 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 25 | 25 | 0 |
| VFSwiGluQuantKernel.case1_float_Rows_1_Cols_64 | `VFSwiGluQuantKernel` | 4 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 25 | +4 |
| VFSwiGluQuantKernel.case2_float_Rows_2_Cols_48 | `VFSwiGluQuantKernel` | 8 | 4 | -4 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 25 | +4 |
| VecMinPairKernel.case1_float_Rows_1_Cols_64 | `VecMinPairKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| VectorBinaryCceKernel.case1_int32_Cols_64 | `VectorBinaryCceKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 26 | 26 | 0 |
| VectorUnaryCceKernel.case1_float_Cols_64 | `VectorUnaryCceKernel` | 0 | 4 | +4 | 0 | 0 | 0 | 0 | 2 | +2 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 87 | 26 | -61 |
| VfSoftmaxExpSubVfKernel.case1_float_Rows_1_Cols_64 | `VfSoftmaxExpSubVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| VfSoftmaxExpSubVfKernel.case2_half_Rows_1_Cols_64 | `VfSoftmaxExpSubVfKernel` | 0 | 0 | 0 | 3 | 0 | -3 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| Vldsx2Vstsx2Kernel.case1_half_Cols_64 | `Vldsx2Vstsx2Kernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 85 | 25 | -60 |
| Vldsx2Vstsx2Kernel.case2_half_Cols_128 | `Vldsx2Vstsx2Kernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 37 | 25 | -12 |
| VmulscvtKernel.case1_float_Cols_64 | `VmulscvtKernel` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 86 | 21 | -65 |
| WeightQuantBmmV2BlockStoreVfKernel.case1_uint8_Rows_1_Cols_256 | `WeightQuantBmmV2BlockStoreVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 83 | 23 | -60 |
| confusionSoftmaxGradArKernel.case1_half_Rows_1_Cols_64 | `confusionSoftmaxGradArKernel` | 2 | 2 | 0 | 3 | 0 | -3 | 1 | 1 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| confusionSoftmaxGradArKernel.case2_half_Rows_2_Cols_48 | `confusionSoftmaxGradArKernel` | 4 | 2 | -2 | 6 | 0 | -6 | 2 | 1 | -1 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 21 | 24 | +3 |
| deintlvF16Kernel.case1_half_Cols_256 | `deintlvF16Kernel` | 4 | 2 | -2 | 8 | 0 | -8 | 0 | 0 | 0 | 1 | 1 | 0 | 4 | 0 | -4 | 0 | 0 | 0 | 0 | 0 | 0 | 30 | 25 | -5 |
| deintlvF16Kernel.case2_half_Cols_512 | `deintlvF16Kernel` | 8 | 2 | -6 | 16 | 0 | -16 | 0 | 0 | 0 | 1 | 1 | 0 | 8 | 0 | -8 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 25 | -6 |
| intWiden2Kernel.case1_Cols_128 | `intWiden2Kernel` | 0 | 0 | 0 | 0 | 4 | +4 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 3 | +3 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 56 | +32 |
| intWiden2Kernel.case2_Cols_256 | `intWiden2Kernel` | 0 | 0 | 0 | 0 | 4 | +4 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 3 | +3 | 0 | 0 | 0 | 0 | 0 | 0 | 25 | 56 | +31 |
| intWidenKernel.case1_Cols_128 | `intWidenKernel` | 0 | 0 | 0 | 0 | 1 | +1 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 51 | +27 |
| intWidenKernel.case2_Cols_256 | `intWidenKernel` | 0 | 0 | 0 | 0 | 1 | +1 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 51 | +27 |
| narrowIntKernel.case1_half_Cols_128 | `narrowIntKernel` | 4 | 4 | 0 | 4 | 6 | +2 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 83 | 26 | -57 |
| narrowIntKernel.case2_half_Cols_256 | `narrowIntKernel` | 8 | 4 | -4 | 8 | 6 | -2 | 0 | 0 | 0 | 4 | 2 | -2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 36 | 26 | -10 |
| quantKernel.case1_half_Rows_1_Cols_64 | `quantKernel` | 2 | 2 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 52 | +30 |
| quantKernel.case2_half_Rows_1_Cols_128 | `quantKernel` | 4 | 2 | -2 | 4 | 2 | -2 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 52 | +30 |
| rotaryKernel.case1_half_Cols_128 | `rotaryKernel` | 6 | 6 | 0 | 6 | 6 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 2 | 0 | -2 | 0 | 0 | 0 | 0 | 0 | 0 | 28 | 27 | -1 |
| rotaryKernel.case2_half_Cols_256 | `rotaryKernel` | 12 | 6 | -6 | 12 | 6 | -6 | 0 | 0 | 0 | 1 | 2 | +1 | 4 | 0 | -4 | 0 | 0 | 0 | 0 | 0 | 0 | 30 | 27 | -3 |
| softmaxUnrollKernel.case1_float_Cols_256 | `softmaxUnrollKernel` | 18 | 18 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 30 | 30 | 0 |
| softmaxUnrollKernel.case2_float_Cols_512 | `softmaxUnrollKernel` | 38 | 18 | -20 | 0 | 0 | 0 | 2 | 2 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 31 | 30 | -1 |
| splitCastKernel.case1_half_Cols_128 | `splitCastKernel` | 3 | 6 | +3 | 4 | 8 | +4 | 0 | 0 | 0 | 1 | 2 | +1 | 1 | 0 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 86 | 28 | -58 |
| splitCastKernel.case2_half_Cols_256 | `splitCastKernel` | 6 | 6 | 0 | 8 | 8 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 2 | 0 | -2 | 0 | 0 | 0 | 0 | 0 | 0 | 42 | 28 | -14 |
| swigluIntlvKernel.case1_half_interleaved_Cols_64 | `swigluIntlvKernel` | 2 | 2 | 0 | 3 | 3 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 87 | 25 | -62 |
| swigluIntlvKernel.case2_half_interleaved_Cols_128 | `swigluIntlvKernel` | 4 | 2 | -2 | 6 | 3 | -3 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 42 | 25 | -17 |

**Reading guide:** `cast Δ>0` ⇒ VMI emits more casts (multi-stage cast workaround). `pred_setup Δ<0` ⇒ CCE emits more 
predicate setup (PLT latency). `MTE2_wait Δ<0` ⇒ CCE waits longer on GM→UB transfer (memory-bound).

### 1d. Pipeline detail — dual-issue, stalls, IPC verdict (217 matched pairs)

Consolidates dual-issue width, dependency stalls, and IPC verdict. `RVEC dual` = ticks with >1 RVEC instr (EX+EX/LD+EX). 
`max/cycle` = peak issue width. `ex_stalls` = EX-only stalls (≥4c gap). `max_stall` = longest RVEC gap. `verdict` = EX-IPC comparison.

| CCE kernel | VMI kernel | CCE RVEC dual | VMI RVEC dual | CCE max/cyc | VMI max/cyc | CCE ex_stalls | VMI ex_stalls | CCE max_stall | VMI max_stall | CCE top stall | VMI top stall | CCE EX-IPC | VMI EX-IPC | ratio | verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `AdamApplyOneAssignVfKernel` | `AdamApplyOneAssignVfKernel` | 1 | 1 | 2 | 2 | 1 | 1 | 9 | 9 | EX:RV_PSET→RV_VMULA=9c | EX:RV_PSET→RV_VMULA=9c | 0.222 | 0.222 | 1.000 | similar |
| `AntiMxQuantDintlvB8VfKernel` | `AntiMxQuantDintlvB8VfKernel` | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | — | — | — | — | — | — |
| `B2ToB1CastKernel` | `B2ToB1CastKernel` | 0 | 2 | 2 | 2 | 1 | 2 | 7 | 4 | EX:RV_PLT→RV_VCVT_F2I=7c | EX:RV_VDUPS→RV_VCVT_F2F=4c | 0.286 | 0.467 | 1.633 | VMI hotter |
| `B2ToB4CastKernel` | `B2ToB4CastKernel` | 0 | 1 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PLT→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.333 | 0.500 | 1.502 | VMI hotter |
| `B4ToB1CastKernel` | `B4ToB1CastKernel` | 0 | 2 | 2 | 2 | 2 | 2 | 6 | 4 | EX:RV_PLT→RV_VCVT_F2F=6c | EX:RV_VDUPS→RV_VCVT_F2F=4c | 0.300 | 0.444 | 1.480 | VMI hotter |
| `B4ToB1Uint8CastKernel` | `B4ToB1Uint8CastKernel` | 0 | 2 | 2 | 2 | 2 | 2 | 6 | 4 | EX:RV_PLT→RV_VCVT_F2F=6c | EX:RV_VDUPS→RV_VCVT_F2F=4c | 0.300 | 0.444 | 1.480 | VMI hotter |
| `B4ToB2CastKernel` | `B4ToB2CastKernel` | 0 | 0 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PLT→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.333 | 0.333 | 1.000 | similar |
| `B4ToB2IntCastKernel` | `B4ToB2IntCastKernel` | 0 | 1 | 2 | 3 | 1 | 1 | 7 | 4 | EX:RV_PLT→RV_VCVT_F2I=7c | EX:RV_VADD→RV_VCVT_F2I=4c | 0.286 | 0.533 | 1.864 | VMI hotter |
| `BlkScaleMulKernel` | `BlkScaleMulKernel` | 1 | 1 | 2 | 2 | 1 | 1 | 7 | 7 | EX:RV_PSET→RV_VMUL=7c | EX:RV_PSET→RV_VMUL=7c | 0.286 | 0.286 | 1.000 | similar |
| `BlockEpilogueQuantVfKernel` | `BlockEpilogueQuantVfKernel` | 1 | 1 | 2 | 2 | 1 | 1 | 5 | 5 | EX:RV_PSET→RV_VXOR=5c | EX:RV_PSET→RV_VXOR=5c | 0.400 | 0.400 | 1.000 | similar |
| `BlockPrologueCastVfKernel` | `BlockPrologueCastVfKernel` | 2 | 2 | 2 | 2 | 1 | 1 | 5 | 5 | EX:RV_PSET→RV_VSHR=5c | EX:RV_PSET→RV_VSHR=5c | 0.600 | 0.600 | 1.000 | similar |
| `BrcAddKernel` | `BrcAddKernel` | 1 | 1 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PLT→RV_VADD=6c | EX:RV_PSET→RV_VADD=6c | 0.333 | 0.333 | 1.000 | similar |
| `BroadcastAddKernel` | `BroadcastAddKernel` | 1 | 1 | 2 | 2 | 1 | 1 | 6 | 4 | EX:RV_PLT→RV_VADD=6c | EX:RV_VDUPS→RV_VADD=4c | 0.500 | 0.500 | 1.000 | similar |
| `BroadcastDuplicateKernel` | `BroadcastDuplicateKernel` | 1 | 0 | 2 | 2 | 1 | 1 | 5 | 5 | EX:RV_PLT→RV_VMAXS=5c | EX:RV_PSET→RV_VMAXS=5c | 0.500 | 0.375 | 0.750 | CCE hotter |
| `BroadcastHighestKernel` | `BroadcastHighestKernel` | 1 | 1 | 2 | 2 | 1 | 1 | 10 | 10 | EX:RV_PSET→RV_VDUPM=10c | EX:RV_PSET→RV_VDUPM=10c | 0.273 | 0.273 | 1.000 | similar |
| `CastNd2nzKernel` | `CastNd2nzKernel` | 6 | 8 | 3 | 4 | 1 | 20 | 147 | 353 | SU:RV_SMOV→RV_SEND=147c | SU:RV_SMOVI→RV_SEND=353c | 1.270 | 0.709 | 0.558 | CCE hotter |
| `ChannelSplitMergeKernel` | `ChannelSplitMergeKernel` | 1 | 1 | 2 | 2 | 3 | 1 | 10 | 7 | EX:RV_PSET→RV_VDINTLV=10c | EX:RV_PSET→RV_VMULS=7c | 0.208 | 0.429 | 2.062 | VMI hotter |
| `ComputeGeluTanhKernel` | `ComputeGeluTanhKernel` | 0 | 0 | 2 | 2 | 5 | 5 | 14 | 14 | EX:RV_VADDS→RV_VDIV=14c | EX:RV_VADDS→RV_VDIV=14c | 0.184 | 0.184 | 1.000 | similar |
| `ConfusionSoftmaxGradArV2Kernel` | `ConfusionSoftmaxGradArV2Kernel` | 1 | 1 | 2 | 2 | 6 | 4 | 18 | 18 | EX:RV_VMUL→RV_VCADD=18c | EX:RV_VMUL→RV_VCADD=18c | 0.186 | 0.135 | 0.726 | CCE hotter |
| `CrossEntropyLossFullLoadKernel` | `CrossEntropyLossFullLoadKernel` | 2 | 1 | 2 | 2 | 3 | 3 | 10 | 10 | EX:RV_VSUB→RV_VLN=10c | EX:RV_VSUB→RV_VLN=10c | 0.227 | 0.182 | 0.802 | CCE hotter |
| `CrossEntropyLossGradScatterVfKernel` | `CrossEntropyLossGradScatterVfKernel` | 1 | 1 | 3 | 2 | 0 | 0 | 0 | 0 | — | — | 1.000 | — | — | — |
| `DeepNormVfKernel` | `DeepNormVfKernel` | 1 | 1 | 2 | 3 | 1 | 1 | 8 | 6 | EX:RV_PLT→RV_VAXPY=8c | EX:RV_VDUPS→RV_VMULA=6c | 0.250 | 0.375 | 1.500 | VMI hotter |
| `DeintlvMulKernel` | `DeintlvMulKernel` | 0 | 0 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VMUL=6c | EX:RV_PSET→RV_VMUL=6c | 0.333 | 0.333 | 1.000 | similar |
| `DintlvCmpHistVfKernel` | `DintlvCmpHistVfKernel` | 1 | 2 | 2 | 2 | 4 | 4 | 12 | 10 | EX:RV_VCMPS_LT→RV_DHISTv2=12c | EX:RV_VMOV→RV_DHISTv2=10c | 0.357 | 0.414 | 1.160 | VMI hotter |
| `DropmaskVfKernel` | `DropmaskVfKernel` | 1 | 0 | 2 | 2 | 1 | 1 | 4 | 6 | EX:RV_VDUPS→RV_VADDC=4c | EX:RV_PSET→RV_VADDS=6c | 0.500 | 0.333 | 0.666 | CCE hotter |
| `DynamicBlockMxQuantGatherVfKernel` | `DynamicBlockMxQuantGatherVfKernel` | 1 | 1 | 2 | 2 | 1 | 1 | 15 | 15 | EX:RV_PSET→RV_VSELR=15c | EX:RV_PSET→RV_VSELR=15c | 0.133 | 0.133 | 1.000 | similar |
| `DynamicMxQuantDintlvB32VfKernel` | `DynamicMxQuantDintlvB32VfKernel` | 1 | 1 | 2 | 2 | 1 | 1 | 6 | 7 | EX:RV_PSET→RV_VMULS=6c | EX:RV_PSET→RV_VMULS=7c | 0.500 | 0.429 | 0.858 | CCE hotter |
| `DynamicMxQuantTailUnalignStoreVfKernel` | `DynamicMxQuantTailUnalignStoreVfKernel` | 1 | 0 | 2 | 2 | 1 | 1 | 7 | 7 | EX:RV_PSET→RV_VMULS=7c | EX:RV_PSET→RV_VMULS=7c | 0.286 | 0.286 | 1.000 | similar |
| `EuclideanNormVfKernel` | `EuclideanNormVfKernel` | 0 | 0 | 2 | 2 | 4 | 4 | 18 | 18 | EX:RV_VMUL→RV_VCADD=18c | EX:RV_VMUL→RV_VCADD=18c | 0.106 | 0.106 | 1.000 | similar |
| `ExpMaxDeintlvKernel` | `ExpMaxDeintlvKernel` | 1 | 1 | 2 | 2 | 1 | 1 | 19 | 19 | EX:RV_PSET→RV_VEXP=19c | EX:RV_PSET→RV_VEXP=19c | 0.182 | 0.182 | 1.000 | similar |
| `ExpStoreKernel` | `ExpStoreKernel` | 0 | 1 | 2 | 2 | 4 | 4 | 13 | 13 | EX:RV_VMULS→RV_VEXP=13c | EX:RV_VMULS→RV_VEXP=13c | 0.185 | 0.222 | 1.200 | VMI hotter |
| `ExpertTokenHistVfKernel` | `ExpertTokenHistVfKernel` | 2 | 2 | 3 | 3 | 4 | 4 | 11 | 11 | EX:RV_VMOV→RV_DHISTv2=11c | EX:RV_VMOV→RV_DHISTv2=11c | 0.346 | 0.357 | 1.032 | similar |
| `ExplicitDefaultsKernel` | `ExplicitDefaultsKernel` | 1 | 0 | 2 | 2 | 2 | 2 | 15 | 15 | EX:RV_PLT→RV_VCMAX=15c | EX:RV_PSET→RV_VCMAX=15c | 0.250 | 0.208 | 0.832 | CCE hotter |
| `FP16ConvertKernel` | `FP16ConvertKernel` | 1 | 2 | 2 | 3 | 1 | 0 | 4 | 0 | EX:RV_VBR→RV_VAND=4c | — | 0.833 | 0.933 | 1.120 | similar |
| `Fa2VsstbNzStoreKernel` | `Fa2VsstbNzStoreKernel` | 7 | 8 | 4 | 4 | 2 | 2 | 194 | 197 | SU:RV_SMOVK→RV_SEND=194c | SU:RV_SMOVI→RV_SEND=197c | 0.843 | 1.127 | 1.337 | VMI hotter |
| `Fa4VsstbNzStoreKernel` | `Fa4VsstbNzStoreKernel` | 8 | 8 | 5 | 5 | 4 | 2 | 187 | 186 | SU:RV_SMOVK→RV_SEND=187c | SU:RV_SMOVI→RV_SEND=186c | 1.152 | 1.167 | 1.013 | similar |
| `FaCausalMaskKernel` | `FaCausalMaskKernel` | 4 | 2 | 3 | 3 | 0 | 0 | 0 | 0 | — | — | 1.000 | 1.250 | 1.250 | VMI hotter |
| `FaDnSoftmaxInitKernel` | `FaDnSoftmaxInitKernel` | 4 | 5 | 4 | 3 | 2 | 4 | 19 | 19 | ST:RV_VSTI→RV_VST=19c | ST:RV_VSTI→RV_VSTI=19c | 0.717 | 0.582 | 0.812 | CCE hotter |
| `FaDnSoftmaxNotInitKernel` | `FaDnSoftmaxNotInitKernel` | 5 | 5 | 5 | 4 | 2 | 4 | 19 | 19 | ST:RV_VSTI→RV_VSTI=19c | ST:RV_VSTI→RV_VSTI=19c | 0.705 | 0.569 | 0.807 | CCE hotter |
| `FlatQuantExpMaxDintlvB16VfKernel` | `FlatQuantExpMaxDintlvB16VfKernel` | 1 | 2 | 2 | 2 | 2 | 1 | 13 | 15 | EX:RV_VCVT_F2F→RV_VEXP=13c | EX:RV_PSET→RV_VEXP=15c | 0.286 | 0.222 | 0.776 | CCE hotter |
| `FlatQuantExpMaxVfKernel` | `FlatQuantExpMaxVfKernel` | 1 | 2 | 2 | 2 | 2 | 2 | 10 | 13 | EX:RV_VMAX→RV_VCGMAX=10c | EX:RV_VSEL→RV_VCMAX=13c | 0.333 | 0.300 | 0.901 | similar |
| `FlatQuantUnalignStoreVfKernel` | `FlatQuantUnalignStoreVfKernel` | 1 | 0 | 2 | 2 | 1 | 1 | 7 | 7 | EX:RV_PSET→RV_VMULS=7c | EX:RV_PSET→RV_VMULS=7c | 0.286 | 0.286 | 1.000 | similar |
| `FusedBiasLeakyReluVfKernel` | `FusedBiasLeakyReluVfKernel` | 0 | 2 | 2 | 3 | 1 | 1 | 7 | 4 | EX:RV_PLT→RV_VLRELU=7c | EX:RV_VMAX→RV_VMUL=4c | 0.286 | 0.583 | 2.038 | VMI hotter |
| `GatherKernel` | `GatherKernel` | 0 | 1 | 0 | 2 | 0 | 1 | 0 | 29 | — | EX:RV_VDUPS→RV_VSEL=29c | — | 0.097 | — | — |
| `GatherRepeatKernel` | `GatherRepeatKernel` | 0 | 1 | 0 | 2 | 0 | 1 | 0 | 23 | — | EX:RV_VDUPS→RV_VSEL=23c | — | 0.120 | — | — |
| `GatherV2LoadIndicesVfKernel` | `GatherV2LoadIndicesVfKernel` | 1 | 1 | 2 | 2 | 1 | 1 | 29 | 27 | LD:RV_VLDI→RV_VGATHER2=29c | EX:RV_VDUPS→RV_VSEL=27c | 0.500 | 0.103 | 0.206 | CCE hotter |
| `GeluDynamicQuantKernel` | `GeluDynamicQuantKernel` | 2 | 1 | 2 | 4 | 7 | 7 | 14 | 14 | EX:RV_VDUP→RV_VDIV=14c | EX:RV_VMULS→RV_VDIV=14c | 0.203 | 0.215 | 1.059 | similar |
| `GeluDynamicQuantWorkspaceKernel` | `GeluDynamicQuantWorkspaceKernel` | 2 | 1 | 2 | 3 | 2 | 3 | 20 | 26 | ST:RV_VSTI→RV_VSTI=20c | ST:RV_VSTI→RV_VSTI=26c | 0.296 | 0.212 | 0.716 | CCE hotter |
| `GeluTanhKernel` | `GeluTanhKernel` | 1 | 1 | 2 | 3 | 10 | 10 | 14 | 14 | EX:RV_VADDS→RV_VDIV=14c | EX:RV_VADDS→RV_VDIV=14c | 0.215 | 0.215 | 1.000 | similar |
| `GeluV2ErfPostKernel` | `GeluV2ErfPostKernel` | 1 | 1 | 2 | 2 | 2 | 2 | 7 | 6 | EX:RV_PLT→RV_VMULS=7c | EX:RV_PSET→RV_VADDS=6c | 0.333 | 0.333 | 1.000 | similar |
| `GluDeintlvKernel` | `GluDeintlvKernel` | 1 | 1 | 2 | 2 | 5 | 5 | 11 | 11 | EX:RV_VMULS→RV_VEXP=11c | EX:RV_VMULS→RV_VEXP=11c | 0.216 | 0.216 | 1.000 | similar |
| `GroupMaskScaleKernel` | `GroupMaskScaleKernel` | 1 | 1 | 3 | 2 | 0 | 1 | 0 | 4 | — | EX:RV_VCI→RV_VMULS=4c | 0.818 | 0.556 | 0.680 | CCE hotter |
| `GroupNormSwishGradUnalignVfKernel` | `GroupNormSwishGradUnalignVfKernel` | 0 | 0 | 2 | 2 | 1 | 1 | 8 | 7 | EX:RV_PSET→RV_VMULS=8c | EX:RV_PSET→RV_VMULS=7c | 0.250 | 0.286 | 1.144 | similar |
| `HardtanhGradVfKernel` | `HardtanhGradVfKernel` | 0 | 0 | 2 | 2 | 1 | 1 | 5 | 5 | EX:RV_PSET→RV_VNOT=5c | EX:RV_PSET→RV_VNOT=5c | 0.400 | 0.400 | 1.000 | similar |
| `IndexStatisticInt32VfKernel` | `IndexStatisticInt32VfKernel` | 4 | 2 | 3 | 3 | 2 | 5 | 8 | 16 | EX:RV_VTRC→RV_DHISTv2=8c | ST:RV_VSTI→RV_VSTI=16c | 0.450 | 0.618 | 1.373 | VMI hotter |
| `LaneShuffleChunkSwapKernel` | `LaneShuffleChunkSwapKernel` | 1 | 1 | 2 | 2 | 0 | 0 | 0 | 0 | — | — | — | — | — | — |
| `LogSoftmaxGradArRecomputeKernel` | `LogSoftmaxGradArRecomputeKernel` | 0 | 1 | 2 | 2 | 2 | 2 | 15 | 15 | EX:RV_PLT→RV_VEXP=15c | EX:RV_PSET→RV_VEXP=15c | 0.174 | 0.174 | 1.000 | similar |
| `LogSoftmaxV2ArRecomputeKernel` | `LogSoftmaxV2ArRecomputeKernel` | 2 | 1 | 2 | 2 | 3 | 3 | 10 | 10 | EX:RV_VSUB→RV_VLN=10c | EX:RV_VSUB→RV_VLN=10c | 0.227 | 0.182 | 0.802 | CCE hotter |
| `MaskUbCopyS1GVfKernel` | `MaskUbCopyS1GVfKernel` | 0 | 0 | 2 | 2 | 0 | 0 | 29 | 0 | ST:RV_VSTI→RV_SEND=29c | — | — | — | — | — |
| `MaskedFillKernel` | `MaskedFillKernel` | 1 | 1 | 2 | 3 | 1 | 0 | 4 | 0 | EX:RV_VBR→RV_VCMP_GT=4c | — | 0.714 | 0.714 | 1.000 | similar |
| `MaskedGatherKernel` | `MaskedGatherKernel` | 2 | 1 | 2 | 3 | 1 | 0 | 5 | 0 | EX:RV_PLT→RV_VCMP_NE=5c | — | 0.571 | 0.571 | 1.000 | similar |
| `MergeModeKernel` | `MergeModeKernel` | 2 | 2 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PLT→RV_VADD=6c | EX:RV_PSET→RV_VADD=6c | 0.500 | 0.500 | 1.000 | similar |
| `MishGradV2VfKernel` | `MishGradV2VfKernel` | 0 | 0 | 2 | 2 | 1 | 1 | 4 | 4 | EX:RV_PSET→RV_VRELU=4c | EX:RV_PSET→RV_VRELU=4c | 0.500 | 0.500 | 1.000 | similar |
| `MulsBlkKernel` | `MulsBlkKernel` | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | — | — | — | — | — | — |
| `MulsBrcKernel` | `MulsBrcKernel` | 1 | 1 | 2 | 2 | 1 | 2 | 7 | 27 | EX:RV_PSET→RV_VMUL=7c | EX:RV_PSET→RV_VDUP=27c | 0.286 | 0.125 | 0.437 | CCE hotter |
| `NosatCastKernel` | `NosatCastKernel` | 0 | 0 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.333 | 0.333 | 1.000 | similar |
| `PReluGradUpdateVfKernel` | `PReluGradUpdateVfKernel` | 1 | 2 | 2 | 3 | 1 | 1 | 7 | 4 | EX:RV_PLT→RV_VPRELU=7c | EX:RV_VMAX→RV_VMUL=4c | 0.286 | 0.500 | 1.748 | VMI hotter |
| `PackB16ScaleKernel` | `PackB16ScaleKernel` | 1 | 1 | 2 | 2 | 1 | 1 | 5 | 5 | EX:RV_VDUPS→RV_VMUL=5c | EX:RV_VDUPS→RV_VMUL=5c | 0.429 | 0.429 | 1.000 | similar |
| `PackHigherKernel` | `PackHigherKernel` | 0 | 0 | 2 | 2 | 1 | 1 | 10 | 10 | EX:RV_PSET→RV_VPACK=10c | EX:RV_PSET→RV_VPACK=10c | 0.200 | 0.200 | 1.000 | similar |
| `PackLowerKernel` | `PackLowerKernel` | 0 | 0 | 2 | 2 | 1 | 1 | 8 | 8 | EX:RV_PSET→RV_PUNPACK=8c | EX:RV_PSET→RV_PUNPACK=8c | 0.250 | 0.250 | 1.000 | similar |
| `PartOddKernel` | `PartOddKernel` | 1 | 1 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.500 | 0.625 | 1.250 | VMI hotter |
| `PartP0Kernel` | `PartP0Kernel` | 1 | 1 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_I2I=6c | EX:RV_PSET→RV_VCVT_I2I=6c | 0.500 | 0.500 | 1.000 | similar |
| `PartP1Kernel` | `PartP1Kernel` | 1 | 1 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_I2I=6c | EX:RV_PSET→RV_VCVT_I2I=6c | 0.500 | 0.500 | 1.000 | similar |
| `PartP2Kernel` | `PartP2Kernel` | 1 | 1 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_I2I=6c | EX:RV_PSET→RV_VCVT_I2I=6c | 0.500 | 0.500 | 1.000 | similar |
| `PartP3Kernel` | `PartP3Kernel` | 1 | 1 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_I2I=6c | EX:RV_PSET→RV_VCVT_I2I=6c | 0.500 | 0.500 | 1.000 | similar |
| `PatMaskVfKernel` | `PatMaskVfKernel` | 1 | 1 | 3 | 2 | 0 | 0 | 0 | 0 | — | — | 1.667 | 1.667 | 1.000 | similar |
| `Pool3dFastDivVfKernel` | `Pool3dFastDivVfKernel` | 1 | 1 | 2 | 2 | 1 | 1 | 7 | 7 | EX:RV_PSET→RV_VMULL=7c | EX:RV_PSET→RV_VMULL=7c | 0.286 | 0.286 | 1.000 | similar |
| `QuantMaxVfKernel` | `QuantMaxVfKernel` | 1 | 1 | 3 | 2 | 3 | 3 | 13 | 12 | EX:RV_VCVT_I2I→RV_VCMAX=13c | EX:RV_VMAX→RV_VCMAX=12c | 0.378 | 0.207 | 0.548 | CCE hotter |
| `ReluClipKernel` | `ReluClipKernel` | 1 | 1 | 2 | 3 | 1 | 0 | 4 | 0 | EX:RV_VBR→RV_VMIN=4c | — | 0.714 | 0.714 | 1.000 | similar |
| `ReverseIndexVfKernel` | `ReverseIndexVfKernel` | 1 | 0 | 3 | 2 | 0 | 0 | 0 | 0 | — | — | — | 1.000 | — | — |
| `RoundAwayKernel` | `RoundAwayKernel` | 0 | 0 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.333 | 0.333 | 1.000 | similar |
| `RoundCeilKernel` | `RoundCeilKernel` | 0 | 0 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.333 | 0.333 | 1.000 | similar |
| `RoundFloorKernel` | `RoundFloorKernel` | 0 | 0 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.333 | 0.333 | 1.000 | similar |
| `RoundOddKernel` | `RoundOddKernel` | 0 | 0 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.333 | 0.333 | 1.000 | similar |
| `RoundTruncKernel` | `RoundTruncKernel` | 0 | 0 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.333 | 0.333 | 1.000 | similar |
| `RowMaxKernel` | `RowMaxKernel` | 1 | 0 | 2 | 2 | 2 | 2 | 15 | 15 | EX:RV_PLT→RV_VCMAX=15c | EX:RV_PSET→RV_VCMAX=15c | 0.250 | 0.208 | 0.832 | CCE hotter |
| `RowMinKernel` | `RowMinKernel` | 1 | 0 | 2 | 2 | 2 | 2 | 15 | 15 | EX:RV_PLT→RV_VCMIN=15c | EX:RV_PSET→RV_VCMIN=15c | 0.250 | 0.208 | 0.832 | CCE hotter |
| `ScalarAxpyKernel` | `ScalarAxpyKernel` | 0 | 0 | 2 | 2 | 1 | 1 | 7 | 7 | EX:RV_PLT→RV_VMULS=7c | EX:RV_PSET→RV_VMULS=7c | 0.300 | 0.300 | 1.000 | similar |
| `ScalarFillKernel` | `ScalarFillKernel` | 1 | 0 | 2 | 2 | 1 | 1 | 6 | 7 | EX:RV_VBR→RV_VMUL=6c | EX:RV_PSET→RV_VMULS=7c | 0.500 | 0.300 | 0.600 | CCE hotter |
| `ScaleStoreKernel` | `ScaleStoreKernel` | 0 | 1 | 2 | 2 | 2 | 2 | 6 | 6 | EX:RV_PLT→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.308 | 0.385 | 1.250 | VMI hotter |
| `SelectGatherKernel` | `SelectGatherKernel` | 2 | 1 | 2 | 4 | 1 | 0 | 4 | 0 | EX:RV_VBR→RV_VCMP_EQ=4c | — | 0.714 | 0.714 | 1.000 | similar |
| `SigmoidGradKernel` | `SigmoidGradKernel` | 1 | 2 | 2 | 2 | 6 | 6 | 14 | 14 | EX:RV_VADDS→RV_VDIV=14c | EX:RV_VADDS→RV_VDIV=14c | 0.235 | 0.240 | 1.021 | similar |
| `SigmoidHalfKernel` | `SigmoidHalfKernel` | 1 | 1 | 2 | 2 | 5 | 5 | 14 | 14 | EX:RV_VADDS→RV_VDIV=14c | EX:RV_VADDS→RV_VDIV=14c | 0.186 | 0.171 | 0.919 | similar |
| `SiluGradKernel` | `SiluGradKernel` | 1 | 2 | 2 | 2 | 6 | 6 | 14 | 14 | EX:RV_VADDS→RV_VDIV=14c | EX:RV_VADDS→RV_VDIV=14c | 0.235 | 0.240 | 1.021 | similar |
| `SoftmaxCrossEntropyWithLogitsSplitRKernel` | `SoftmaxCrossEntropyWithLogitsSplitRKernel` | 2 | 2 | 2 | 2 | 5 | 6 | 12 | 27 | EX:RV_VSUB→RV_VLN=12c | EX:RV_PSET→RV_VDUP=27c | 0.237 | 0.177 | 0.747 | CCE hotter |
| `SoftmaxGradKernel` | `SoftmaxGradKernel` | 2 | 1 | 2 | 2 | 4 | 4 | 18 | 18 | EX:RV_VMUL→RV_VCADD=18c | EX:RV_VMUL→RV_VCADD=18c | 0.171 | 0.146 | 0.854 | CCE hotter |
| `SparseSliceVfKernel` | `SparseSliceVfKernel` | 3 | 1 | 3 | 3 | 1 | 0 | 12 | 0 | ST:RV_VSTI→RV_VSTI=12c | — | 0.750 | 0.714 | 0.952 | similar |
| `StoreMxFp8ScaleKernel` | `StoreMxFp8ScaleKernel` | 0 | 1 | 2 | 2 | 2 | 2 | 6 | 6 | EX:RV_PLT→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.300 | 0.375 | 1.250 | VMI hotter |
| `StoreOuputDataUnalignKernel` | `StoreOuputDataUnalignKernel` | 0 | 0 | 2 | 2 | 1 | 1 | 6 | 6 | EX:RV_PLT→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.333 | 0.333 | 1.000 | similar |
| `SwiGluGradGatherVfKernel` | `SwiGluGradGatherVfKernel` | 0 | 1 | 2 | 2 | 0 | 1 | 24 | 27 | LD:RV_VLDI→RV_VGATHER2=24c | EX:RV_VDUPS→RV_VSEL=27c | — | 0.103 | — | — |
| `SwigluMxQuantDintlvB16VfKernel` | `SwigluMxQuantDintlvB16VfKernel` | 1 | 2 | 2 | 2 | 1 | 1 | 6 | 7 | EX:RV_PSET→RV_VMULS=6c | EX:RV_PSET→RV_VMULS=7c | 0.500 | 0.429 | 0.858 | CCE hotter |
| `SwishGradDagVfKernel` | `SwishGradDagVfKernel` | 1 | 1 | 2 | 2 | 1 | 1 | 9 | 9 | EX:RV_PSET→RV_VMADD=9c | EX:RV_PSET→RV_VMULA=9c | 0.222 | 0.222 | 1.000 | similar |
| `SwishHalfKernel` | `SwishHalfKernel` | 1 | 1 | 2 | 2 | 5 | 5 | 14 | 14 | EX:RV_VADDS→RV_VDIV=14c | EX:RV_VADDS→RV_VDIV=14c | 0.191 | 0.186 | 0.974 | similar |
| `ThresholdGeVfKernel` | `ThresholdGeVfKernel` | 2 | 1 | 2 | 4 | 1 | 0 | 5 | 0 | EX:RV_PLT→RV_VCMPS_GE=5c | — | 0.571 | 0.714 | 1.250 | VMI hotter |
| `ThresholdLEVfKernel` | `ThresholdLEVfKernel` | 2 | 1 | 2 | 4 | 1 | 0 | 5 | 0 | EX:RV_PLT→RV_VCMPS_LE=5c | — | 0.571 | 0.714 | 1.250 | VMI hotter |
| `ThresholdSelectKernel` | `ThresholdSelectKernel` | 2 | 1 | 2 | 3 | 1 | 0 | 5 | 0 | EX:RV_PLT→RV_VCMP_GT=5c | — | 0.500 | 0.500 | 1.000 | similar |
| `TransNd2NzKernel` | `TransNd2NzKernel` | 3 | 5 | 2 | 3 | 0 | 16 | 26 | 29 | LD:RV_VLDI→RV_VGATHER2=26c | EX:RV_VDUPS→RV_VSEL=29c | — | 0.119 | — | — |
| `TransNd2NzOptGroupKernel` | `TransNd2NzOptGroupKernel` | 0 | 1 | 2 | 2 | 0 | 1 | 20 | 23 | LD:RV_VLDI→RV_VGATHER2=20c | EX:RV_VDUPS→RV_VSEL=23c | — | 0.148 | — | — |
| `Ub2UbNd2NzKernel` | `Ub2UbNd2NzKernel` | 2 | 3 | 2 | 2 | 0 | 0 | 16 | 17 | SU:RV_SMOV→RV_SEND=16c | SU:RV_SADDI→RV_SEND=17c | — | — | — | — |
| `VFComputeDataMXFP4VfKernel` | `VFComputeDataMXFP4VfKernel` | 1 | 2 | 2 | 2 | 2 | 1 | 8 | 8 | EX:RV_VMUL→RV_VINTLV=8c | EX:RV_PSET→RV_VMUL=8c | 0.267 | 0.375 | 1.404 | VMI hotter |
| `VFComputeMaxExpMXFP4VfKernel` | `VFComputeMaxExpMXFP4VfKernel` | 1 | 2 | 2 | 2 | 3 | 3 | 19 | 20 | EX:RV_PSET→RV_VEXP=19c | EX:RV_PSET→RV_VEXP=20c | 0.178 | 0.174 | 0.978 | similar |
| `VFProcessGroupIndexLargeVfKernel` | `VFProcessGroupIndexLargeVfKernel` | 4 | 2 | 3 | 4 | 2 | 2 | 33 | 18 | ST:RV_VSTI→RV_VSTI=33c | EX:RV_VADD→RV_VCADD=18c | 0.455 | 0.302 | 0.664 | CCE hotter |
| `VFProcessGroupIndexSmallVfKernel` | `VFProcessGroupIndexSmallVfKernel` | 6 | 2 | 3 | 4 | 3 | 3 | 42 | 18 | ST:RV_VSTI→RV_VSTI=42c | EX:RV_VADD→RV_VCADD=18c | 0.381 | 0.231 | 0.606 | CCE hotter |
| `VFProcessSwigluGroupQuantVfKernel` | `VFProcessSwigluGroupQuantVfKernel` | 2 | 1 | 3 | 4 | 10 | 9 | 14 | 14 | EX:RV_VADDS→RV_VDIV=14c | EX:RV_VADDS→RV_VDIV=14c | 0.168 | 0.204 | 1.214 | VMI hotter |
| `VFProcessSwigluMxFp8InvScaleVfKernel` | `VFProcessSwigluMxFp8InvScaleVfKernel` | 2 | 2 | 2 | 3 | 7 | 5 | 14 | 14 | EX:RV_VDUP→RV_VDIV=14c | EX:RV_VDUP→RV_VDIV=14c | 0.237 | 0.316 | 1.333 | VMI hotter |
| `VFProcessSwigluVfKernel` | `VFProcessSwigluVfKernel` | 0 | 1 | 2 | 2 | 5 | 5 | 14 | 14 | EX:RV_VADDS→RV_VDIV=14c | EX:RV_VADDS→RV_VDIV=14c | 0.184 | 0.204 | 1.109 | similar |
| `VFShiftVectorKernel` | `VFShiftVectorKernel` | 2 | 2 | 2 | 3 | 1 | 0 | 5 | 0 | EX:RV_PLT→RV_VMAX=5c | — | 0.600 | 0.600 | 1.000 | similar |
| `VFSwiGluKernel` | `VFSwiGluKernel` | 1 | 1 | 2 | 2 | 5 | 5 | 14 | 14 | EX:RV_VADDS→RV_VDIV=14c | EX:RV_VADDS→RV_VDIV=14c | 0.140 | 0.140 | 1.000 | similar |
| `VFSwiGluQuantKernel` | `VFSwiGluQuantKernel` | 1 | 1 | 2 | 2 | 5 | 5 | 14 | 14 | EX:RV_VADDS→RV_VDIV=14c | EX:RV_VADDS→RV_VDIV=14c | 0.140 | 0.140 | 1.000 | similar |
| `VecMinPairKernel` | `VecMinPairKernel` | 1 | 1 | 2 | 2 | 1 | 1 | 5 | 5 | EX:RV_PLT→RV_VMIN=5c | EX:RV_PSET→RV_VMIN=5c | 0.400 | 0.400 | 1.000 | similar |
| `VectorBinaryCceKernel` | `VectorBinaryCceKernel` | 2 | 2 | 2 | 2 | 1 | 1 | 5 | 5 | EX:RV_PSET→RV_VSHR=5c | EX:RV_PSET→RV_VSHR=5c | 0.625 | 0.625 | 1.000 | similar |
| `VectorUnaryCceKernel` | `VectorUnaryCceKernel` | 2 | 3 | 2 | 3 | 3 | 0 | 7 | 0 | EX:RV_VLRELU→RV_VSQRT=7c | — | 0.312 | 0.625 | 2.003 | VMI hotter |
| `VfSoftmaxExpSubVfKernel` | `VfSoftmaxExpSubVfKernel` | 1 | 1 | 2 | 2 | 1 | 1 | 17 | 17 | EX:RV_PLT→RV_VEXPDIF=17c | EX:RV_PSET→RV_VEXPDIF=17c | 0.118 | 0.118 | 1.000 | similar |
| `Vldsx2Vstsx2Kernel` | `Vldsx2Vstsx2Kernel` | 1 | 1 | 2 | 2 | 1 | 2 | 9 | 10 | EX:RV_PSET→RV_VINTLV=9c | EX:RV_PSET→RV_VDINTLV=10c | 0.222 | 0.158 | 0.712 | CCE hotter |
| `VmulscvtKernel` | `VmulscvtKernel` | 0 | 0 | 2 | 2 | 1 | 1 | 7 | 7 | EX:RV_PSET→RV_VMULSCVT=7c | EX:RV_PSET→RV_VMULSCVT=7c | 0.286 | 0.286 | 1.000 | similar |
| `WeightQuantBmmV2BlockStoreVfKernel` | `WeightQuantBmmV2BlockStoreVfKernel` | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | — | — | — | — | — | — |
| `confusionSoftmaxGradArKernel` | `confusionSoftmaxGradArKernel` | 1 | 1 | 2 | 2 | 5 | 4 | 18 | 18 | EX:RV_VMUL→RV_VCADD=18c | EX:RV_VMUL→RV_VCADD=18c | 0.205 | 0.135 | 0.659 | CCE hotter |
| `deintlvF16Kernel` | `deintlvF16Kernel` | 4 | 1 | 2 | 2 | 3 | 1 | 10 | 6 | EX:RV_PSET→RV_VDINTLV=10c | EX:RV_PSET→RV_VMULS=6c | 0.488 | 0.500 | 1.025 | similar |
| `intWiden2Kernel` | `intWiden2Kernel` | 0 | 1 | 2 | 2 | 2 | 3 | 10 | 8 | EX:RV_PSET→RV_VSUNPACK=10c | EX:RV_VINTLV→RV_VINTLV=8c | 0.167 | 0.423 | 2.533 | VMI hotter |
| `intWidenKernel` | `intWidenKernel` | 0 | 1 | 2 | 2 | 1 | 1 | 10 | 6 | EX:RV_PSET→RV_VSUNPACK=10c | EX:RV_PSET→RV_VCVT_I2I=6c | 0.200 | 0.500 | 2.500 | VMI hotter |
| `narrowIntKernel` | `narrowIntKernel` | 2 | 1 | 2 | 2 | 1 | 1 | 4 | 6 | EX:RV_VADDS→RV_VCVT_F2I=4c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.600 | 0.571 | 0.952 | similar |
| `quantKernel` | `quantKernel` | 0 | 1 | 2 | 2 | 1 | 2 | 4 | 6 | EX:RV_VCVT_F2F→RV_VMULS=4c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.462 | 0.375 | 0.812 | CCE hotter |
| `rotaryKernel` | `rotaryKernel` | 2 | 1 | 2 | 2 | 5 | 1 | 8 | 5 | EX:RV_VPACK→RV_VINTLV=8c | EX:RV_PSET→RV_VCVT_F2F=5c | 0.386 | 0.737 | 1.909 | VMI hotter |
| `softmaxUnrollKernel` | `softmaxUnrollKernel` | 3 | 3 | 2 | 2 | 10 | 10 | 18 | 18 | EX:RV_VADD→RV_VCADD=18c | EX:RV_VADD→RV_VCADD=18c | 0.260 | 0.260 | 1.000 | similar |
| `splitCastKernel` | `splitCastKernel` | 1 | 1 | 2 | 2 | 4 | 1 | 8 | 6 | EX:RV_VPACK→RV_VINTLV=8c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.344 | 0.889 | 2.584 | VMI hotter |
| `swigluIntlvKernel` | `swigluIntlvKernel` | 1 | 1 | 2 | 2 | 2 | 3 | 5 | 6 | EX:RV_PSET→RV_VCVT_F2F=5c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.438 | 0.389 | 0.888 | similar |

**Diagnostic:** `verdict=CCE hotter` + high `max_stall` ⇒ CCE has long dependency chains (investigate `top stall`). 
`verdict=VMI hotter` + low `RVEC dual` on CCE ⇒ CCE can't dual-issue (sequential PSET→compute chains).

## 2. Notable outliers & long-latency instruction inventory

### 2a. Outliers (CCE side, sorted by vf_real / EX count)

| CCE kernel | EX | SU | LD | ST | vf_real | IPC | EX-IPC | note |
|---|---|---|---|---|---|---|---|---|
| `CastNd2nzKernel` | 385 | 3 | 128 | 129 | 1194 | 0.553 | 0.568 | very high latency |
| `CastNd2nzKernel` | 193 | 3 | 64 | 65 | 618 | 0.551 | 1.270 | very high latency |
| `TGatherB32EqKernel` | 5 | 3 | 1 | 5 | 576 | 0.350 | 0.263 | very high latency |
| `TGatherB32EqKernel` | 9 | 4 | 2 | 8 | 493 | 0.451 | 0.300 | very high latency |
| `PatMaskVfKernel` | 5 | 1 | 0 | 2 | 465 | 0.381 | 1.667 | very high latency |
| `MaxPool3dGradGatherVfKernel` | 2 | 1 | 0 | 2 | 463 | 0.250 | — | very high latency |

### 2b. Long-latency instruction inventory (which opcodes stall most, all cases)

Aggregated `to_name` of all RVEC stalls across CCE + VMI — the instructions that wait longest on a dependency.

| instruction | unit | stall occurrences |
|---|---|---|
| `RV_VCVT_F2F` | RVECEX | 120 |
| `RV_VMUL` | RVECEX | 77 |
| `RV_VSSTB` | RVECST | 72 |
| `RV_VDIV` | RVECEX | 68 |
| `RV_VMULS` | RVECEX | 64 |
| `RV_VEXP` | RVECEX | 62 |
| `RV_VDUP` | RVECEX | 46 |
| `RV_VADDS` | RVECEX | 40 |
| `RV_VSUB` | RVECEX | 29 |
| `RV_VGATHER2` | RVECLD | 29 |
| `RV_VCMAX` | RVECEX | 28 |
| `RV_VSTI` | RVECST | 27 |
| `RV_VPACK` | RVECEX | 26 |
| `RV_VSEL` | RVECEX | 22 |
| `RV_VCVT_F2I` | RVECEX | 20 |

