# CCE vs VMI — CA-Model Instruction & IPC Report

Full instruction list with **EX / SU / predicate / LD / ST**, **dual-issue**,
**long-latency stalls**, and **IPC / EX-IPC** for both CCE and VMI
(same functionality, different lowering). Counts are **executed** instructions
from the CA simulator `core0.veccore0.instr_log.dump`. `RV_SEND` (logged once per
consuming unit) is deduped by (ID, tick).

## 0. Data availability & mapping

| side | cases | instruction-level CA dump | EX/SU/pred + IPC |
|---|---|---|---|
| **CCE** | 132 | ✅ `logs/run_cce_real_logs/` | ✅ |
| **VMI** | 125 | ✅ `logs/run_vmi_real_logs/` | ✅ |
| **matched pairs** | 125 | — | both sides populated |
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
| [`VFComputeScaleMXFP4VfKernel`](https://gitcode.com/csjlchen/pto-vmi/tree/main/cce/VFComputeScaleMXFP4VfKernel) | [`VFComputeScaleMXFP4VfKernel`](https://gitcode.com/csjlchen/pto-vmi/tree/main/dsl/VFComputeScaleMXFP4VfKernel) | 257 | 3 | 219 | 216 | VMI/DSL test loads a single global max scalar (loop-invariant) while CCE loads 128 per-row maxes |
| [`clippedSwigluKernel`](https://gitcode.com/csjlchen/pto-vmi/tree/main/cce/clippedSwigluKernel) | [`clippedSwigluKernel`](https://gitcode.com/csjlchen/pto-vmi/tree/main/dsl/clippedSwigluKernel) | 28 | 3074 | 118 | 1940 | CCE uses a SCALAR row loop OUTSIDE __VEC_SCOPE__ (128 separate VF launches, no RVECLP), while VMI uses a hw vector loop (RVECLP) that processes all 128 rows in ONE VF. The camodel sim captures only the FIRST CCE VF (1 row: vf_real=118c, EX=28) vs VMI's full 128-row VF (vf_real=1940c, EX=3074). The totals are NOT comparable (CCE sim = 1/128 of VMI's work). Per-row costs are similar (CCE 12.4c/row vs VMI 15.2c/row) but the aggregate metrics are meaningless. Fix: refactor CCE to use a hw vector loop inside __VEC_SCOPE__ (pto-vmi source edit, out of scope). |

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

| CCE kernel | CCE EX | VMI EX | EX ratio (VMI/CCE) | CCE vf_real | VMI vf_real | CCE IPC | VMI IPC |
|---|---|---|---|---|---|---|---|
| [`ReverseIndexVfKernel`](https://gitcode.com/csjlchen/pto-vmi/tree/main/cce/ReverseIndexVfKernel) | 129 | 2 | 0.016 | 602 | 592 | 1.837 | 0.936 |

**Example (`ReverseIndexVfKernel`):** generates a pure constant tensor (`[63..0]` tiled 128×),
no input. The `vci` (vector-constant-immediate) is loop-invariant; VMI hoists it (1 exec),
CCE re-executes it 128× — but `vf_real` is 602 vs 592 (VMI *slightly faster*). IPC reads as
CCE 1.84 vs VMI 0.94, which is backwards as a performance signal.

**Why not exclude them?** Unlike the §0b semantic-divergence pairs, these are **valid matches**:
both sides consume the same input and produce the same golden output. VMI's hoisting is a
*legitimate compiler win* (CCE's missing LICM is a real bisheng gap). They are kept in the
comparison but flagged here so the `IPC` column/scatter is not misread. The `vf_real` gap and
`EX-IPC` columns remain honest signals for these pairs.

## A. Executive summary — CCE vs VMI instruction differences

Comparison across **125 matched kernel pairs** (same functionality, different CCE/VMI lowering). 
Counts are **executed** instructions from the CA simulator. This section identifies *where* the two 
lowerings diverge and *which side* has the problem.

### A1. Who has the problem — aggregate tally

| Dimension | CCE worse | VMI worse / tie | Interpretation |
|---|---|---|---|
| EX count (more instrs) | CCE more in 28 | VMI more in 36 | VMI lowering decomposes into more vector-compute ops (often workarounds for missing fused ops) |
| SU (store-desc setup) | CCE more in 56/125 | tie/rest 69 | CCE does manual per-stream store-descriptor setup; VMI consolidates |
| Scalar prologue | CCE more in 125/125 | 0 | CCE's manual addr/loop setup is ~5× heavier than VMI's MLIR prologue |
| Overall IPC (lower = worse) | CCE lower in 64 | VMI lower in 61 | VMI's leaner prologue + MTE2 overlap lifts wall-clock throughput |
| EX-IPC (vector throughput) | CCE lower in 35 | VMI lower in 90 | VMI dual-issues the EX pipe more effectively (EX+EX, LD+EX) |
| RVEC dual-issue (fewer = worse) | CCE fewer in 16 | VMI fewer in 109 | CCE produces sequential dependency chains; VMI interleaves independent ops |

**Bottom line:** CCE has the *systemic* problems (scalar prologue bloat, SU overhead, no dual-issue, low IPC). 
VMI's main problem is *EX explosion* (missing fused ops) — but VMI compensates with better dual-issue, so the extra EX instructions rarely hurt EX-IPC.

### A2. VMI EX explosion — missing fused ops (ΔEX ≥ 4)

24 pairs where VMI emits ≥4 more EX instructions than CCE. Root cause: VMI MLIR lowering 
lacks fused ops that CCE has natively, so it decomposes into a multi-op chain (correct but redundant).

| Kernel | CCE EX | VMI EX | ΔEX | EX-IPC ratio (VMI/CCE) | Note |
|---|---|---|---|---|---|
| `IndexStatisticInt32VfKernel` | 772 | 1544 | +772 | 1.338 | VMI multi-op decomposition (no native fused op) |
| `B4ToB2IntCastKernel` | 129 | 516 | +387 | 1.573 | VMI lacks direct multi-stage cast → vcvt chain |
| `DynamicMxQuantXorVfKernel` | 514 | 901 | +387 | 1.497 | VMI unfused quant (separate scale + clip + cast) |
| `FusedBiasLeakyReluVfKernel` | 385 | 772 | +387 | 1.121 | VMI multi-op decomposition (no native fused op) |
| `B2ToB1CastKernel` | 129 | 515 | +386 | 3.897 | VMI lacks direct multi-stage cast → vcvt chain |
| `B4ToB1CastKernel` | 257 | 643 | +386 | 2.213 | VMI lacks direct multi-stage cast → vcvt chain |
| `B4ToB1Uint8CastKernel` | 257 | 643 | +386 | 2.213 | VMI lacks direct multi-stage cast → vcvt chain |
| `PReluGradUpdateVfKernel` | 513 | 899 | +386 | 1.140 | VMI multi-op decomposition (no native fused op) |
| `VFProcessSwigluGroupQuantVfKernel` | 1667 | 2053 | +386 | 0.950 | VMI decomposes activation (gelu/tanh/silu) into vexp+vdiv chain |
| `FP16ConvertKernel` | 772 | 1157 | +385 | 1.328 | VMI lacks direct multi-stage cast → vcvt chain |
| `QuantMaxVfKernel` | 1538 | 1922 | +384 | 1.774 | VMI unfused quant (separate scale + clip + cast) |
| `ScatterNdAddUniqueIdVfKernel` | 0 | 259 | +259 | — | VMI multi-op decomposition (no native fused op) |
| `intWiden2Kernel` | 257 | 515 | +258 | 0.879 | VMI lacks direct multi-stage cast → vcvt chain |
| `FlatQuantExpMaxVfKernel` | 514 | 771 | +257 | 1.933 | VMI unfused quant (separate scale + clip + cast) |
| `StoreMxFp8ScaleKernel` | 257 | 514 | +257 | 1.915 | VMI unfused quant (separate scale + clip + cast) |
| `SwiGluGradGatherVfKernel` | 1 | 258 | +257 | — | VMI decomposes activation (gelu/tanh/silu) into vexp+vdiv chain |
| `GeluDynamicQuantKernel` | 1155 | 1411 | +256 | 0.931 | VMI decomposes activation (gelu/tanh/silu) into vexp+vdiv chain |
| `DynamicMxQuantVfKernel` | 771 | 901 | +130 | 1.007 | VMI unfused quant (separate scale + clip + cast) |
| `VFProcessSwigluVfQuantKernel` | 1153 | 1283 | +130 | 1.032 | VMI decomposes activation (gelu/tanh/silu) into vexp+vdiv chain |
| `B2ToB4IntCastKernel` | 129 | 258 | +129 | 1.120 | VMI lacks direct multi-stage cast → vcvt chain |
| `LogSoftmaxGradArRecomputeKernel` | 385 | 514 | +129 | 0.797 | VMI decomposes reduce-max (vcmax + vbrc) |
| `FaCausalMaskKernel` | 259 | 387 | +128 | 1.488 | VMI multi-op decomposition (no native fused op) |
| `CrossEntropyLossGradScatterVfKernel` | 2 | 129 | +127 | 0.160 | VMI multi-op decomposition (no native fused op) |
| `SparseSliceVfKernel` | 159 | 259 | +100 | 1.460 | VMI multi-op decomposition (no native fused op) |

**Fix direction:** add fused ops to VMI (direct f32→int cast, fused gelu+quant, tanh fusion). 
Note VMI's EX-IPC often stays ≥ CCE's despite more EX — the extra ops dual-issue, so this is a *code-size* 
issue more than a *throughput* issue, except when ΔEX is large (≥8) AND EX-IPC ratio < 1 (e.g. GeluDynamicQuantWorkspace).

### A3. CCE EX explosion — tile-unrolling / manual deintlv (ΔEX ≥ 3, CCE worse)

17 pairs where CCE emits ≥3 more EX than VMI. Root cause: CCE manually unrolls per-tile 
or per-shape, or manually deinterleaves in EX; VMI uses high-level abstractions (`dist_mode="dintlv"` in 
load/store, shape-independent lowering) that map to hardware features directly.

| Kernel | CCE EX | VMI EX | ΔEX (CCE−VMI) | Root cause |
|---|---|---|---|---|
| `quantKernel` | 2306 | 514 | +1792 | tile-unrolled / manual op |
| `ConfusionSoftmaxGradArV2Kernel` | 1281 | 513 | +768 | tile-unrolled per shape |
| `rotaryKernel` | 2049 | 1284 | +765 | tile-unrolled / manual op |
| `confusionSoftmaxGradArKernel` | 898 | 513 | +385 | tile-unrolled per shape |
| `VFSwiGluKernel` | 1025 | 641 | +384 | tile-unrolled / manual op |
| `splitCastKernel` | 1281 | 898 | +383 | tile-unrolled / manual op |
| `SigmoidHalfKernel` | 1539 | 1282 | +257 | tile-unrolled / manual op |
| `SwishHalfKernel` | 1795 | 1538 | +257 | tile-unrolled / manual op |
| `FlatQuantExpMaxDintlvB16VfKernel` | 641 | 385 | +256 | tile-unrolled / manual op |
| `VFProcessGroupIndexLargeVfKernel` | 1027 | 771 | +256 | tile-unrolled / manual op |
| `VFProcessSwigluMxFp8InvScaleVfKernel` | 2050 | 1796 | +254 | tile-unrolled / manual op |
| `SwigluGroupQuantMaskNotVfKernel` | 386 | 258 | +128 | tile-unrolled / manual op |
| `VFComputeDataMXFP4VfKernel` | 385 | 257 | +128 | tile-unrolled / manual op |
| `ReverseIndexVfKernel` | 129 | 2 | +127 | tile-unrolled / manual op |
| `SigmoidGradKernel` | 1282 | 1155 | +127 | tile-unrolled / manual op |
| `SiluGradKernel` | 1282 | 1155 | +127 | tile-unrolled / manual op |
| `narrowIntKernel` | 768 | 642 | +126 | tile-unrolled / manual op |

**Fix direction:** CCE should adopt VMI-style shape-independent lowering + hardware `dist_mode` for deintlv.

### A4. vf_real gap — where one side is much slower (|Δ| ≥ 30 cycles)

| Kernel | CCE vf_real | VMI vf_real | Δ | Slower side | Likely cause |
|---|---|---|---|---|---|
| `quantKernel` | 1820 | 364 | +1456 | CCE | prologue/MTE2-bound (low IPC) |
| `ConfusionSoftmaxGradArV2Kernel` | 1911 | 553 | +1358 | CCE | prologue/MTE2-bound (low IPC) |
| `rotaryKernel` | 1795 | 764 | +1031 | CCE | prologue/MTE2-bound (low IPC) |
| `VFProcessSwigluMxFp8InvScaleVfKernel` | 2345 | 1626 | +719 | CCE | prologue/MTE2-bound (low IPC) |
| `VFProcessSwigluGroupQuantVfKernel` | 2066 | 2665 | -599 | VMI | EX workaround (VMI emits 2× more EX) |
| `intWidenKernel` | 776 | 234 | +542 | CCE | prologue/MTE2-bound (low IPC) |
| `IndexStatisticInt32VfKernel` | 1086 | 1601 | -515 | VMI | EX workaround (VMI emits 2× more EX) |
| `QuantMaxVfKernel` | 1774 | 1264 | +510 | CCE | prologue/MTE2-bound (low IPC) |
| `PackHigherKernel` | 792 | 294 | +498 | CCE | prologue/MTE2-bound (low IPC) |
| `splitCastKernel` | 1128 | 630 | +498 | CCE | prologue/MTE2-bound (low IPC) |
| `narrowIntKernel` | 958 | 525 | +433 | CCE | prologue/MTE2-bound (low IPC) |
| `DynamicMxQuantTailUnalignStoreVfKernel` | 565 | 183 | +382 | CCE | prologue/MTE2-bound (low IPC) |
| `FlatQuantUnalignStoreVfKernel` | 565 | 183 | +382 | CCE | prologue/MTE2-bound (low IPC) |
| `intWiden2Kernel` | 314 | 652 | -338 | VMI | EX workaround (VMI emits 2× more EX) |
| `GeluDynamicQuantKernel` | 1060 | 1376 | -316 | VMI | EX workaround (VMI emits 2× more EX) |
| `confusionSoftmaxGradArKernel` | 834 | 553 | +281 | CCE | prologue/MTE2-bound (low IPC) |
| `GroupNormSwishGradUnalignVfKernel` | 440 | 183 | +257 | CCE | prologue/MTE2-bound (low IPC) |
| `VFSwiGluKernel` | 856 | 640 | +216 | CCE | tile-unrolled EX explosion |
| `B4ToB2IntCastKernel` | 183 | 391 | -208 | VMI | EX workaround (VMI emits 2× more EX) |
| `LogSoftmaxGradArRecomputeKernel` | 354 | 561 | -207 | VMI | EX workaround (VMI emits 2× more EX) |
| `FusedBiasLeakyReluVfKernel` | 295 | 490 | -195 | VMI | EX workaround (VMI emits 2× more EX) |
| `PReluGradUpdateVfKernel` | 381 | 560 | -179 | VMI | EX workaround (VMI emits 2× more EX) |
| `SwishHalfKernel` | 1410 | 1245 | +165 | CCE | prologue/MTE2-bound (low IPC) |
| `VFProcessGroupIndexLargeVfKernel` | 893 | 736 | +157 | CCE | tile-unrolled EX explosion |
| `MulsBlkKernel` | 308 | 179 | +129 | CCE | prologue/MTE2-bound (low IPC) |
| `Vldsx2Vstsx2Kernel` | 432 | 317 | +115 | CCE | prologue/MTE2-bound (low IPC) |
| `FlatQuantExpMaxVfKernel` | 832 | 738 | +94 | CCE | prologue/MTE2-bound (low IPC) |
| `CrossEntropyLossGradScatterVfKernel` | 896 | 983 | -87 | VMI | EX workaround (VMI emits 2× more EX) |
| `B2ToB4IntCastKernel` | 234 | 313 | -79 | VMI | EX workaround (VMI emits 2× more EX) |
| `VFProcessSwigluVfQuantKernel` | 1054 | 1132 | -78 | VMI | EX workaround (VMI emits 2× more EX) |
| `DynamicMxQuantXorVfKernel` | 440 | 507 | -67 | VMI | EX workaround (VMI emits 2× more EX) |
| `FP16ConvertKernel` | 569 | 636 | -67 | VMI | EX workaround (VMI emits 2× more EX) |
| `BlkScaleMulKernel` | 246 | 183 | +63 | CCE | prologue/MTE2-bound (low IPC) |
| `SwigluGroupQuantMaskNotVfKernel` | 248 | 185 | +63 | CCE | prologue/MTE2-bound (low IPC) |
| `DynamicMxQuantVfKernel` | 442 | 504 | -62 | VMI | EX workaround (VMI emits 2× more EX) |
| `SigmoidHalfKernel` | 1115 | 1170 | -55 | VMI | EX workaround (VMI emits 2× more EX) |
| `PatMaskVfKernel` | 646 | 593 | +53 | CCE | tile-unrolled EX explosion |
| `VFComputeDataMXFP4VfKernel` | 498 | 542 | -44 | VMI | EX workaround (VMI emits 2× more EX) |
| `B2ToB1CastKernel` | 770 | 731 | +39 | CCE | prologue/MTE2-bound (low IPC) |
| `SwiGluGradGatherVfKernel` | 1877 | 1845 | +32 | CCE | prologue/MTE2-bound (low IPC) |
| `SigmoidGradKernel` | 1041 | 1010 | +31 | CCE | tile-unrolled EX explosion |
| `SiluGradKernel` | 1041 | 1010 | +31 | CCE | tile-unrolled EX explosion |

### A5. Predicate instruction differences

8 pairs where CCE and VMI emit a different number of `PUSH_PB` (predicate-block) instructions.

| Kernel | CCE pred | VMI pred | Issue |
|---|---|---|---|
| `ConfusionSoftmaxGradArV2Kernel` | 2 | 1 | CCE pushes a 2nd predicate block (extra cost) |
| `GeluDynamicQuantKernel` | 1 | 2 | VMI pushes extra predicate |
| `ScatterNdAddUniqueIdVfKernel` | 2 | 1 | CCE pushes a 2nd predicate block (extra cost) |
| `SparseSliceVfKernel` | 2 | 1 | CCE pushes a 2nd predicate block (extra cost) |
| `VFComputeDataMXFP4VfKernel` | 1 | 2 | VMI pushes extra predicate |
| `VFProcessSwigluVfQuantKernel` | 2 | 1 | CCE pushes a 2nd predicate block (extra cost) |
| `quantKernel` | 2 | 1 | CCE pushes a 2nd predicate block (extra cost) |
| `splitCastKernel` | 1 | 2 | VMI pushes extra predicate |

**Pattern:** CCE's `clippedSwiglu` is the standout — a 2nd predicate block for the clip threshold costs cycles. 
VMI folds the clip into a single predicate. The `Gather` pred=0 cases warrant a correctness check.

### A6. Stall-source difference — CCE PLT vs VMI VDUPS

CCE's dependency stalls most often start from `RV_PLT` (predicate-load-true) → first compute (6–7c gap). 
VMI's stalls start from `RV_VDUPS` (broadcast-scalar) → compute (4–5c gap). VMI's broadcast has lower latency 
than CCE's predicate-load, so VMI's stall chains are shorter.

- CCE stalls rooted in `RV_PLT`/`RV_PSET` (predicate setup): 38 pairs
- VMI stalls rooted in `RV_VDUPS`/`RV_PSET` (broadcast/predicate): 75 pairs

CCE store-pipe stalls (top stall is `ST:RV_VSTI→RV_VSTI`) appear in a few tile-unrolled kernels 
(VFProcessGroupIndex, GeluDynamicQuantWorkspace) — back-to-back VSTI serialize at 1 store/cycle.

### A7. Diagnostic conclusion

| Problem area | Who has it | Pairs | Fix direction |
|---|---|---|---|
| EX explosion (missing fused ops) | VMI | 24 | Add fused ops to VMI (f32→int cast, gelu+quant, tanh) |
| EX explosion (tile-unrolling) | CCE | 17 | Shape-independent lowering + hardware `dist_mode` deintlv |
| SU overhead (store-desc) | CCE | 56 | Auto-generate consolidated store descriptors (VMI approach) |
| Scalar prologue bloat | CCE | 125 | MLIR-generated prologue (VMI approach) |
| Predicate overhead | CCE | 2 | Fold clip-threshold into single predicate (clippedSwiglu) |
| No dual-issue | CCE | most | Interleave independent ops; avoid PSET→compute chains |
| Store-port stalls | CCE | 4 | Consolidate stores; avoid back-to-back VSTI |
| Low overall IPC | CCE | 64/125 | Leaner prologue + MTE2 overlap |
| Low EX-IPC | CCE | 35/125 | Better dual-issue + shorter predicate-setup latency |

**Net:** CCE's problems are *architectural* (manual prologue, store-desc, sequential lowering). 
VMI's problems are *compiler-coverage* (missing fused ops). VMI's better dual-issue means its extra EX 
instructions are usually free — the real VMI cost is only when ΔEX ≥ 8 AND EX-IPC ratio < 1.


## 1. Instruction count comparison — CCE vs VMI (EX / SU / pred / LD / ST / SCALAR / MTE2)

### 1a. Matched pairs — CCE vs VMI side-by-side (125 cases)

Side-by-side per-instruction comparison. `Δ` = VMI − CCE (positive ⇒ VMI emits more; negative ⇒ CCE emits more). 
`vf_real` = VF wall-clock cycles. `IPC` = instr_num/vf_real. `EX-IPC` = EX/ex_span. `Major difference` = largest non-scalar Δ.

| CCE case_id | VMI kernel | CCE EX | VMI EX | ΔEX | CCE SU | VMI SU | ΔSU | CCE pred | VMI pred | Δpred | CCE LD | VMI LD | ΔLD | CCE ST | VMI ST | ΔST | CCE SCAL | VMI SCAL | ΔSCAL | CCE MTE2 | VMI MTE2 | ΔMTE2 | CCE vf_real | VMI vf_real | CCE IPC | VMI IPC | CCE EX-IPC | VMI EX-IPC | Major difference |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| AdamApplyOneAssignVfKernel.case_real_float_Rows_128_Cols_64 | `AdamApplyOneAssignVfKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 384 | 384 | 0 | 129 | 129 | 0 | 30 | 5 | -25 | 9 | 3 | -6 | 313 | 313 | 2.321 | 2.321 | 0.487 | 0.487 | CCE +25 scalar |
| AntiMxQuantDintlvB8VfKernel.case_real_uint8_Rows_128_Cols_512 | `AntiMxQuantDintlvB8VfKernel` | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 257 | 257 | 0 | 32 | 5 | -27 | 1 | 1 | 0 | 422 | 422 | 1.000 | 1.000 | — | — | CCE +27 scalar |
| B2ToB1CastKernel.case_real_half_Rows_128_Cols_64_int8 | `B2ToB1CastKernel` | 129 | 515 | +386 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 33 | 9 | -24 | 1 | 1 | 0 | 770 | 731 | 0.523 | 1.114 | 0.301 | 1.173 | VMI +386 EX |
| B2ToB4CastKernel.case_real_half_Rows_128_Cols_64 | `B2ToB4CastKernel` | 129 | 130 | +1 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 34 | 10 | -24 | 1 | 1 | 0 | 233 | 233 | 1.893 | 1.980 | 0.884 | 0.890 | VMI +1 EX |
| B2ToB4IntCastKernel.case_real_int16_Rows_128_Cols_64 | `B2ToB4IntCastKernel` | 129 | 258 | +129 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 34 | 10 | -24 | 1 | 1 | 0 | 234 | 313 | 1.883 | 1.870 | 0.872 | 0.977 | VMI +129 EX |
| B4ToB1CastKernel.case_real_float_int8_Rows_128_Cols_64 | `B4ToB1CastKernel` | 257 | 643 | +386 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 33 | 9 | -24 | 1 | 1 | 0 | 751 | 729 | 0.714 | 1.302 | 0.609 | 1.348 | VMI +386 EX |
| B4ToB1Uint8CastKernel.case_real_float_Rows_128_Cols_64_uint8 | `B4ToB1Uint8CastKernel` | 257 | 643 | +386 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 33 | 9 | -24 | 1 | 1 | 0 | 751 | 729 | 0.714 | 1.302 | 0.609 | 1.348 | VMI +386 EX |
| B4ToB2CastKernel.case_real_float_half_Rows_128_Cols_64 | `B4ToB2CastKernel` | 129 | 129 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 34 | 10 | -24 | 1 | 1 | 0 | 220 | 220 | 2.021 | 2.115 | 0.963 | 0.963 | CCE +1 SU |
| B4ToB2IntCastKernel.case_real_float_Rows_128_Cols_64_int32 | `B4ToB2IntCastKernel` | 129 | 516 | +387 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 183 | 391 | 2.487 | 2.180 | 0.956 | 1.504 | VMI +387 EX |
| BlkScaleMulKernel.case_real_half_Rows_128_Cols_128 | `BlkScaleMulKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 129 | 129 | 0 | 129 | 129 | 0 | 30 | 7 | -23 | 5 | 2 | -3 | 246 | 183 | 1.848 | 2.639 | 0.816 | 0.956 | CCE +23 scalar |
| BlockEpilogueQuantVfKernel.case_real_float_Rows_128_Cols_64 | `BlockEpilogueQuantVfKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 34 | 7 | -27 | 5 | 2 | -3 | 279 | 279 | 2.119 | 2.119 | 0.675 | 0.675 | CCE +27 scalar |
| BlockPrologueCastVfKernel.case_real_uint32_Rows_128_Cols_64 | `BlockPrologueCastVfKernel` | 257 | 257 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 256 | 256 | 0 | 257 | 257 | 0 | 35 | 7 | -28 | 5 | 2 | -3 | 375 | 375 | 2.274 | 2.274 | 0.892 | 0.892 | CCE +28 scalar |
| BrcAddKernel.case_real_float_Rows_128_Cols_64 | `BrcAddKernel` | 129 | 129 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 129 | 129 | 0 | 129 | 129 | 0 | 34 | 7 | -27 | 5 | 2 | -3 | 182 | 183 | 2.510 | 2.639 | 0.963 | 0.963 | CCE +1 SU |
| BroadcastAddKernel.case_real_float_Rows_128_Cols_64 | `BroadcastAddKernel` | 130 | 130 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 34 | 6 | -28 | 1 | 1 | 0 | 183 | 183 | 2.494 | 2.639 | 0.970 | 0.970 | CCE +1 SU |
| BroadcastDuplicateKernel.case_real_float_Rows_128_Cols_64 | `BroadcastDuplicateKernel` | 258 | 257 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 185 | 185 | 3.272 | 3.456 | 1.897 | 1.890 | CCE +1 EX |
| BroadcastHighestKernel.case_real_float_Rows_128_Cols_64 | `BroadcastHighestKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 33 | 5 | -28 | 1 | 1 | 0 | 187 | 187 | 2.563 | 2.563 | 0.935 | 0.935 | CCE +28 scalar |
| ComputeGeluTanhKernel.case_real_float_Rows_128_Cols_64 | `ComputeGeluTanhKernel` | 1025 | 1025 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 32 | 6 | -26 | 1 | 1 | 0 | 777 | 777 | 1.712 | 1.731 | 1.406 | 1.406 | CCE +1 SU |
| ConfusionSoftmaxGradArV2Kernel.case_real_float_Rows_128_N_64 | `ConfusionSoftmaxGradArV2Kernel` | 1281 | 513 | -768 | 1 | 1 | 0 | 2 | 1 | -1 | 256 | 256 | 0 | 769 | 129 | -640 | 52 | 7 | -45 | 5 | 2 | -3 | 1911 | 553 | 1.231 | 1.739 | 0.688 | 1.016 | CCE +768 EX |
| CrossEntropyLossFullLoadKernel.case_real_float_Rows_128_Cols_64 | `CrossEntropyLossFullLoadKernel` | 259 | 258 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 130 | 130 | 0 | 129 | 129 | 0 | 30 | 5 | -25 | 9 | 3 | -6 | 197 | 202 | 3.059 | 3.120 | 1.750 | 1.732 | CCE +1 EX |
| CrossEntropyLossGradScatterVfKernel.case_real_float_Rows_128_Cols_64 | `CrossEntropyLossGradScatterVfKernel` | 2 | 129 | +127 | 131 | 130 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 257 | 129 | -128 | 34 | 7 | -27 | 5 | 2 | -3 | 896 | 983 | 0.746 | 0.676 | 1.000 | 0.160 | CCE +128 ST |
| DeepNormVfKernel.case_real_float_Rows_128_Cols_64 | `DeepNormVfKernel` | 129 | 130 | +1 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 34 | 5 | -29 | 5 | 2 | -3 | 279 | 277 | 2.048 | 2.141 | 0.665 | 0.663 | VMI +1 EX |
| DeintlvMulKernel.case_real_half_Rows_128_Cols_128 | `DeintlvMulKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 35 | 11 | -24 | 1 | 1 | 0 | 294 | 294 | 1.506 | 1.506 | 0.626 | 0.626 | CCE +24 scalar |
| DropmaskVfKernel.case_real_uint32_Rows_128_Cols_64 | `DropmaskVfKernel` | 130 | 129 | -1 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 33 | 6 | -27 | 1 | 1 | 0 | 183 | 183 | 2.639 | 2.633 | 0.970 | 0.963 | CCE +1 EX |
| DynamicBlockMxQuantGatherVfKernel.case_real_float_Rows_128_Cols_64 | `DynamicBlockMxQuantGatherVfKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 34 | 7 | -27 | 5 | 2 | -3 | 573 | 573 | 0.959 | 0.959 | 0.246 | 0.246 | CCE +27 scalar |
| DynamicMxQuantDintlvB32VfKernel.case_real_float_128x128_DINTLV_B32_INTLV_B32 | `DynamicMxQuantDintlvB32VfKernel` | 257 | 257 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 34 | 7 | -27 | 1 | 1 | 0 | 469 | 469 | 1.189 | 1.189 | 0.736 | 0.736 | CCE +27 scalar |
| DynamicMxQuantTailUnalignStoreVfKernel.case_real_float_Rows_128_Cols_64 | `DynamicMxQuantTailUnalignStoreVfKernel` | 129 | 129 | 0 | 259 | 1 | -258 | 1 | 1 | 0 | 128 | 128 | 0 | 257 | 129 | -128 | 30 | 6 | -24 | 1 | 1 | 0 | 565 | 183 | 1.442 | 2.633 | 0.250 | 0.956 | CCE +258 SU |
| DynamicMxQuantVfKernel.case_real_uint32_Rows_128_Cols_64 | `DynamicMxQuantVfKernel` | 771 | 901 | +130 | 1 | 1 | 0 | 2 | 2 | 0 | 128 | 128 | 0 | 385 | 385 | 0 | 40 | 13 | -27 | 1 | 1 | 0 | 442 | 504 | 3.165 | 3.024 | 1.962 | 1.976 | VMI +130 EX |
| DynamicMxQuantXorVfKernel.case_real_float_Rows_128_Cols_64 | `DynamicMxQuantXorVfKernel` | 514 | 901 | +387 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 33 | 5 | -28 | 1 | 1 | 0 | 440 | 507 | 1.911 | 2.461 | 1.311 | 1.963 | VMI +387 EX |
| EuclideanNormVfKernel.case_real_float_Rows_128_Cols_64 | `EuclideanNormVfKernel` | 513 | 513 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 33 | 5 | -28 | 1 | 1 | 0 | 523 | 523 | 1.583 | 1.583 | 1.080 | 1.080 | CCE +28 scalar |
| ExpMaxDeintlvKernel.case_real_half_Rows_128_Cols_128 | `ExpMaxDeintlvKernel` | 385 | 385 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 35 | 11 | -24 | 1 | 1 | 0 | 1088 | 1088 | 0.612 | 0.612 | 0.371 | 0.371 | CCE +24 scalar |
| ExpStoreKernel.case_real_half_Rows_128_Cols_64 | `ExpStoreKernel` | 513 | 514 | +1 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 391 | 391 | 2.121 | 2.175 | 1.496 | 1.499 | VMI +1 EX |
| ExplicitDefaultsKernel.case_real_float_Rows_128_Cols_64 | `ExplicitDefaultsKernel` | 258 | 257 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 358 | 358 | 1.562 | 1.599 | 0.832 | 0.829 | CCE +1 EX |
| FP16ConvertKernel.case_real_half_Rows_128 | `FP16ConvertKernel` | 772 | 1157 | +385 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 31 | 6 | -25 | 1 | 1 | 0 | 569 | 636 | 1.932 | 2.358 | 1.482 | 1.968 | VMI +385 EX |
| FaCausalMaskKernel.case_real_float_Rows_128_Cols_64 | `FaCausalMaskKernel` | 259 | 387 | +128 | 130 | 130 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 34 | 6 | -28 | 1 | 1 | 0 | 307 | 308 | 2.332 | 2.774 | 1.000 | 1.488 | VMI +128 EX |
| FlatQuantExpMaxDintlvB16VfKernel.case_real_half_128x256_DINTLV_B16 | `FlatQuantExpMaxDintlvB16VfKernel` | 641 | 385 | -256 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 256 | +128 | 129 | 129 | 0 | 37 | 7 | -30 | 1 | 2 | +1 | 579 | 576 | 1.659 | 1.428 | 1.209 | 0.729 | CCE +256 EX |
| FlatQuantExpMaxVfKernel.case_real_bf16_Rows_128_RepeatTimes_1 | `FlatQuantExpMaxVfKernel` | 514 | 771 | +257 | 261 | 1 | -260 | 1 | 1 | 0 | 128 | 128 | 0 | 130 | 129 | -1 | 35 | 11 | -24 | 1 | 1 | 0 | 832 | 738 | 1.285 | 1.468 | 0.656 | 1.268 | CCE +260 SU |
| FlatQuantUnalignStoreVfKernel.case_real_float_Rows_128_Cols_64 | `FlatQuantUnalignStoreVfKernel` | 129 | 129 | 0 | 259 | 1 | -258 | 1 | 1 | 0 | 128 | 128 | 0 | 257 | 129 | -128 | 30 | 6 | -24 | 1 | 1 | 0 | 565 | 183 | 1.442 | 2.633 | 0.250 | 0.956 | CCE +258 SU |
| FusedBiasLeakyReluVfKernel.case_real_half_Rows_128_Cols_64 | `FusedBiasLeakyReluVfKernel` | 385 | 772 | +387 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 295 | 490 | 2.403 | 2.269 | 1.559 | 1.747 | VMI +387 EX |
| GeluDynamicQuantKernel.case_real_float_Rows_128_Cols_64 | `GeluDynamicQuantKernel` | 1155 | 1411 | +256 | 2 | 1 | -1 | 1 | 2 | +1 | 256 | 256 | 0 | 129 | 129 | 0 | 37 | 10 | -27 | 5 | 2 | -3 | 1060 | 1376 | 1.494 | 1.342 | 1.142 | 1.063 | VMI +256 EX |
| GeluDynamicQuantWorkspaceKernel.case_real_float_Rows_128_Cols_64 | `GeluDynamicQuantWorkspaceKernel` | 389 | 391 | +2 | 2 | 1 | -1 | 1 | 1 | 0 | 257 | 257 | 0 | 130 | 130 | 0 | 36 | 7 | -29 | 9 | 3 | -6 | 349 | 359 | 2.416 | 2.412 | 1.292 | 1.257 | VMI +2 EX |
| GeluTanhKernel.case_real_float_Rows_128_Cols_64 | `GeluTanhKernel` | 1665 | 1665 | 0 | 2 | 1 | -1 | 2 | 2 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 35 | 11 | -24 | 1 | 1 | 0 | 1407 | 1407 | 1.394 | 1.403 | 1.225 | 1.225 | CCE +1 SU |
| GeluV2ErfPostKernel.case_real_float_Rows_128_Cols_64 | `GeluV2ErfPostKernel` | 385 | 385 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 30 | 7 | -23 | 5 | 2 | -3 | 286 | 286 | 2.981 | 3.084 | 1.618 | 1.618 | CCE +1 SU |
| GluDeintlvKernel.case_real_half_Rows_128_Cols_128 | `GluDeintlvKernel` | 2049 | 2050 | +1 | 1 | 1 | 0 | 2 | 2 | 0 | 512 | 512 | 0 | 257 | 257 | 0 | 38 | 16 | -22 | 1 | 1 | 0 | 1781 | 1781 | 1.616 | 1.617 | 1.183 | 1.184 | VMI +1 EX |
| GroupNormSwishGradUnalignVfKernel.case_real_float_Rows_128_Cols_64 | `GroupNormSwishGradUnalignVfKernel` | 129 | 129 | 0 | 259 | 1 | -258 | 1 | 1 | 0 | 256 | 128 | -128 | 129 | 129 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 440 | 183 | 1.881 | 2.633 | 0.329 | 0.956 | CCE +258 SU |
| HardtanhGradVfKernel.case_real_float_Rows_128_Cols_64 | `HardtanhGradVfKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 33 | 5 | -28 | 1 | 1 | 0 | 181 | 181 | 2.669 | 2.669 | 0.970 | 0.970 | CCE +28 scalar |
| IndexStatisticInt32VfKernel.case_real_Rows_128_N_64 | `IndexStatisticInt32VfKernel` | 772 | 1544 | +772 | 1 | 1 | 0 | 2 | 2 | 0 | 384 | 384 | 0 | 513 | 641 | +128 | 48 | 23 | -25 | 1 | 1 | 0 | 1086 | 1601 | 1.589 | 1.641 | 0.743 | 0.994 | VMI +772 EX |
| LogSoftmaxGradArRecomputeKernel.case_real_float_Rows_128_Cols_64 | `LogSoftmaxGradArRecomputeKernel` | 385 | 514 | +129 | 2 | 4 | +2 | 1 | 1 | 0 | 257 | 384 | +127 | 129 | 129 | 0 | 30 | 7 | -23 | 9 | 3 | -6 | 354 | 561 | 2.364 | 1.942 | 1.258 | 1.002 | VMI +129 EX |
| LogSoftmaxV2ArRecomputeKernel.case_real_float_Rows_128_Cols_64 | `LogSoftmaxV2ArRecomputeKernel` | 259 | 258 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 130 | 130 | 0 | 129 | 129 | 0 | 30 | 5 | -25 | 9 | 3 | -6 | 197 | 202 | 3.059 | 3.120 | 1.750 | 1.732 | CCE +1 EX |
| MaskedGatherKernel.case_real_float_Rows_128_Cols_64 | `MaskedGatherKernel` | 258 | 258 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 34 | 7 | -27 | 5 | 2 | -3 | 262 | 268 | 2.745 | 2.776 | 1.425 | 1.372 | CCE +1 SU |
| MergeModeKernel.case_real_float_Rows_128_Cols_64 | `MergeModeKernel` | 258 | 258 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 384 | 384 | 0 | 129 | 129 | 0 | 30 | 5 | -25 | 9 | 3 | -6 | 312 | 312 | 2.712 | 2.797 | 0.977 | 0.977 | CCE +1 SU |
| MishGradV2VfKernel.case_real_float_Rows_128_Cols_64 | `MishGradV2VfKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 33 | 5 | -28 | 1 | 1 | 0 | 181 | 181 | 2.669 | 2.669 | 0.977 | 0.977 | CCE +28 scalar |
| MulsBlkKernel.case_real_half_Rows_128_Cols_128 | `MulsBlkKernel` | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 34 | 5 | -29 | 1 | 1 | 0 | 308 | 179 | 1.008 | 1.811 | — | — | CCE +29 scalar |
| MulsBrcKernel.case_real_float_Rows_128_Cols_64 | `MulsBrcKernel` | 129 | 131 | +2 | 1 | 1 | 0 | 1 | 1 | 0 | 129 | 129 | 0 | 129 | 129 | 0 | 34 | 7 | -27 | 5 | 2 | -3 | 184 | 207 | 2.622 | 2.281 | 0.956 | 0.942 | VMI +2 EX |
| NosatCastKernel.case_real_float_Rows_128_Cols_64 | `NosatCastKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 37 | 10 | -27 | 1 | 1 | 0 | 220 | 220 | 2.115 | 2.115 | 0.963 | 0.963 | CCE +27 scalar |
| PReluGradUpdateVfKernel.case_real_half_Rows_128_Cols_64 | `PReluGradUpdateVfKernel` | 513 | 899 | +386 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 35 | 6 | -29 | 5 | 2 | -3 | 381 | 560 | 2.542 | 2.452 | 1.541 | 1.756 | VMI +386 EX |
| PackB16ScaleKernel.case_real_int8_Rows_128_Cols_128 | `PackB16ScaleKernel` | 130 | 130 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 33 | 5 | -28 | 1 | 1 | 0 | 183 | 183 | 2.639 | 2.639 | 0.963 | 0.963 | CCE +28 scalar |
| PackHigherKernel.case_real_u32_Rows_128_Cols_256 | `PackHigherKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 39 | 12 | -27 | 1 | 1 | 0 | 792 | 294 | 0.513 | 1.506 | 0.285 | 0.626 | CCE +27 scalar |
| PackLowerKernel.case_real_u32_Rows_128_Cols_256 | `PackLowerKernel` | 2 | 2 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 39 | 12 | -27 | 1 | 1 | 0 | 294 | 294 | 1.012 | 1.012 | 0.250 | 0.250 | CCE +27 scalar |
| PartOddKernel.case_real_float_Rows_128_Cols_64 | `PartOddKernel` | 385 | 386 | +1 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 37 | 10 | -27 | 1 | 1 | 0 | 262 | 262 | 2.858 | 2.862 | 1.825 | 1.829 | VMI +1 EX |
| PartP0Kernel.case_real_u8_Rows_128_Cols_256 | `PartP0Kernel` | 130 | 130 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 38 | 11 | -27 | 1 | 1 | 0 | 239 | 239 | 1.902 | 1.902 | 0.850 | 0.850 | CCE +27 scalar |
| PartP1Kernel.case_real_u8_Rows_128_Cols_256 | `PartP1Kernel` | 130 | 130 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 38 | 11 | -27 | 1 | 1 | 0 | 239 | 239 | 1.902 | 1.902 | 0.850 | 0.850 | CCE +27 scalar |
| PartP2Kernel.case_real_u8_Rows_128_Cols_256 | `PartP2Kernel` | 130 | 130 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 38 | 11 | -27 | 1 | 1 | 0 | 239 | 239 | 1.902 | 1.902 | 0.850 | 0.850 | CCE +27 scalar |
| PartP3Kernel.case_real_u8_Rows_128_Cols_256 | `PartP3Kernel` | 130 | 130 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 38 | 11 | -27 | 1 | 1 | 0 | 239 | 239 | 1.902 | 1.902 | 0.850 | 0.850 | CCE +27 scalar |
| PatMaskVfKernel.case_real_float_ALLF_Rows_128_Cols_64 | `PatMaskVfKernel` | 5 | 5 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 129 | 129 | 0 | 41 | 11 | -30 | 0 | 0 | 0 | 646 | 593 | 0.951 | 0.951 | 1.667 | 1.667 | CCE +30 scalar |
| PatMaskVfKernel.case_real_float_H_Rows_128_Cols_64 | `PatMaskVfKernel` | 5 | 5 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 129 | 129 | 0 | 33 | 11 | -22 | 0 | 0 | 0 | 591 | 593 | 0.951 | 0.951 | 1.667 | 1.667 | CCE +22 scalar |
| PatMaskVfKernel.case_real_float_M3_Rows_128_Cols_64 | `PatMaskVfKernel` | 5 | 5 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 129 | 129 | 0 | 33 | 11 | -22 | 0 | 0 | 0 | 593 | 593 | 0.951 | 0.951 | 1.667 | 1.667 | CCE +22 scalar |
| PatMaskVfKernel.case_real_float_M4_Rows_128_Cols_64 | `PatMaskVfKernel` | 5 | 5 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 129 | 129 | 0 | 33 | 11 | -22 | 0 | 0 | 0 | 593 | 593 | 0.951 | 0.951 | 1.667 | 1.667 | CCE +22 scalar |
| PatMaskVfKernel.case_real_float_Q_Rows_128_Cols_64 | `PatMaskVfKernel` | 5 | 5 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 129 | 129 | 0 | 33 | 11 | -22 | 0 | 0 | 0 | 603 | 593 | 0.951 | 0.951 | 1.667 | 1.667 | CCE +22 scalar |
| Pool3dFastDivVfKernel.case_real_int32_Rows_128_Cols_64 | `Pool3dFastDivVfKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 34 | 7 | -27 | 5 | 2 | -3 | 266 | 266 | 2.239 | 2.239 | 0.658 | 0.658 | CCE +27 scalar |
| QuantMaxVfKernel.case_real_uint8_Rows_128_N_256 | `QuantMaxVfKernel` | 1538 | 1922 | +384 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 33 | 6 | -27 | 1 | 1 | 0 | 1774 | 1264 | 1.033 | 1.775 | 0.891 | 1.581 | VMI +384 EX |
| ReluClipKernel.case_real_float_Rows_128_Cols_64 | `ReluClipKernel` | 259 | 259 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 183 | 183 | 3.321 | 3.517 | 1.919 | 1.919 | CCE +1 SU |
| ReverseIndexVfKernel.case_real_int32_Rows_128_Cols_64 | `ReverseIndexVfKernel` | 129 | 2 | -127 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 129 | 129 | 0 | 43 | 11 | -32 | 0 | 0 | 0 | 602 | 592 | 1.837 | 0.936 | 1.000 | 1.000 | CCE +127 EX |
| RoundAwayKernel.case_real_float_Rows_128_Cols_64 | `RoundAwayKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 37 | 10 | -27 | 1 | 1 | 0 | 220 | 220 | 2.115 | 2.115 | 0.963 | 0.963 | CCE +27 scalar |
| RoundCeilKernel.case_real_float_Rows_128_Cols_64 | `RoundCeilKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 37 | 10 | -27 | 1 | 1 | 0 | 220 | 220 | 2.115 | 2.115 | 0.963 | 0.963 | CCE +27 scalar |
| RoundFloorKernel.case_real_float_Rows_128_Cols_64 | `RoundFloorKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 37 | 10 | -27 | 1 | 1 | 0 | 220 | 220 | 2.115 | 2.115 | 0.963 | 0.963 | CCE +27 scalar |
| RoundOddKernel.case_real_float_Rows_128_Cols_64 | `RoundOddKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 37 | 10 | -27 | 1 | 1 | 0 | 220 | 220 | 2.115 | 2.115 | 0.963 | 0.963 | CCE +27 scalar |
| RoundTruncKernel.case_real_float_Rows_128_Cols_64 | `RoundTruncKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 37 | 10 | -27 | 1 | 1 | 0 | 220 | 220 | 2.115 | 2.115 | 0.963 | 0.963 | CCE +27 scalar |
| RowMaxKernel.case_real_float_Rows_128_Cols_64 | `RowMaxKernel` | 258 | 257 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 358 | 358 | 1.562 | 1.599 | 0.832 | 0.829 | CCE +1 EX |
| RowMinKernel.case_real_float_Rows_128_Cols_64 | `RowMinKernel` | 258 | 257 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 33 | 5 | -28 | 1 | 1 | 0 | 358 | 358 | 1.562 | 1.599 | 0.832 | 0.829 | CCE +1 EX |
| ScalarAxpyKernel.case_real_float_Rows_128_Cols_64 | `ScalarAxpyKernel` | 257 | 257 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 34 | 5 | -29 | 1 | 1 | 0 | 202 | 202 | 2.949 | 3.102 | 1.702 | 1.702 | CCE +1 SU |
| ScalarFillKernel.case_real_float_Rows_128_Cols_64 | `ScalarFillKernel` | 259 | 257 | -2 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 34 | 5 | -29 | 1 | 1 | 0 | 203 | 202 | 2.943 | 3.102 | 1.715 | 1.702 | CCE +2 EX |
| ScaleStoreKernel.case_real_half_Rows_128_Cols_64 | `ScaleStoreKernel` | 385 | 386 | +1 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 295 | 295 | 2.403 | 2.486 | 1.559 | 1.563 | VMI +1 EX |
| ScatterNdAddUniqueIdVfKernel.case_real_float_Rows_128_N_64 | `ScatterNdAddUniqueIdVfKernel` | 0 | 259 | +259 | 2 | 1 | -1 | 2 | 1 | -1 | 0 | 128 | +128 | 0 | 129 | +129 | 35 | 6 | -29 | 1 | 1 | 0 | — | 183 | — | 3.517 | — | 1.919 | VMI +259 EX |
| SelectGatherKernel.case_real_float_Rows_128_Cols_64 | `SelectGatherKernel` | 259 | 259 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 35 | 5 | -30 | 5 | 2 | -3 | 259 | 274 | 2.784 | 2.710 | 1.439 | 1.328 | CCE +1 SU |
| SigmoidGradKernel.case_real_half_Rows_128_Cols_64 | `SigmoidGradKernel` | 1282 | 1155 | -127 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 35 | 5 | -30 | 5 | 2 | -3 | 1041 | 1010 | 1.646 | 1.582 | 1.291 | 1.201 | CCE +127 EX |
| SigmoidHalfKernel.case_real_half_Rows_128_Cols_128 | `SigmoidHalfKernel` | 1539 | 1282 | -257 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 257 | 257 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 1115 | 1170 | 1.888 | 1.584 | 1.442 | 1.143 | CCE +257 EX |
| SiluGradKernel.case_real_half_Rows_128_Cols_64 | `SiluGradKernel` | 1282 | 1155 | -127 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 35 | 5 | -30 | 5 | 2 | -3 | 1041 | 1010 | 1.646 | 1.582 | 1.291 | 1.201 | CCE +127 EX |
| SoftmaxCrossEntropyWithLogitsSplitRKernel.case_real_float_Rows_128_Cols_64 | `SoftmaxCrossEntropyWithLogitsSplitRKernel` | 771 | 770 | -1 | 2 | 1 | -1 | 2 | 2 | 0 | 258 | 258 | 0 | 257 | 257 | 0 | 35 | 7 | -28 | 13 | 4 | -9 | 651 | 653 | 2.064 | 2.084 | 1.279 | 1.273 | CCE +1 EX |
| SoftmaxGradKernel.case_real_float_Rows_128_Cols_64 | `SoftmaxGradKernel` | 642 | 641 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 34 | 7 | -27 | 5 | 2 | -3 | 692 | 692 | 1.547 | 1.566 | 0.997 | 0.995 | CCE +1 EX |
| SparseSliceVfKernel.case_real_float_Rows_128_N_64 | `SparseSliceVfKernel` | 159 | 259 | +100 | 0 | 1 | +1 | 2 | 1 | -1 | 46 | 128 | +82 | 44 | 129 | +85 | 45 | 6 | -39 | 1 | 1 | 0 | — | 183 | 1.858 | 3.517 | 1.314 | 1.919 | VMI +100 EX |
| StoreMxFp8ScaleKernel.case_real_Rows_128_Cols_64 | `StoreMxFp8ScaleKernel` | 257 | 514 | +257 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 33 | 10 | -23 | 1 | 1 | 0 | 751 | 726 | 0.714 | 1.120 | 0.609 | 1.166 | VMI +257 EX |
| StoreOuputDataUnalignKernel.case_real_Rows_128_Cols_64 | `StoreOuputDataUnalignKernel` | 129 | 129 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 34 | 10 | -24 | 1 | 1 | 0 | 220 | 220 | 2.021 | 2.115 | 0.963 | 0.963 | CCE +1 SU |
| SwiGluGradGatherVfKernel.case_real_float_Rows_256_SrcSize_128_DstSize_64 | `SwiGluGradGatherVfKernel` | 1 | 258 | +257 | 259 | 259 | 0 | 1 | 1 | 0 | 257 | 257 | 0 | 257 | 257 | 0 | 33 | 10 | -23 | 5 | 2 | -3 | 1877 | 1845 | 0.419 | 0.567 | — | 0.147 | VMI +257 EX |
| SwigluGroupQuantMaskNotVfKernel.case_real_float_Rows_128_Cols_64 | `SwigluGroupQuantMaskNotVfKernel` | 386 | 258 | -128 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 248 | 185 | 3.038 | 3.463 | 1.930 | 1.897 | CCE +128 EX |
| SwigluMxQuantDintlvB16VfKernel.case_real_half_128x256_DINTLV_B16_INTLV_B16 | `SwigluMxQuantDintlvB16VfKernel` | 257 | 257 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 256 | +128 | 129 | 257 | +128 | 34 | 7 | -27 | 1 | 1 | 0 | 438 | 419 | 1.281 | 2.013 | 0.803 | 0.776 | VMI +128 ST |
| SwishGradDagVfKernel.case_real_float_Rows_128_Cols_64 | `SwishGradDagVfKernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 384 | 384 | 0 | 129 | 129 | 0 | 30 | 5 | -25 | 9 | 3 | -6 | 313 | 313 | 2.321 | 2.321 | 0.487 | 0.487 | CCE +25 scalar |
| SwishHalfKernel.case_real_half_Rows_128_Cols_128 | `SwishHalfKernel` | 1795 | 1538 | -257 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 257 | 257 | 0 | 30 | 5 | -25 | 1 | 1 | 0 | 1410 | 1245 | 1.670 | 1.697 | 1.318 | 1.285 | CCE +257 EX |
| ThresholdGeVfKernel.case_real_float_Rows_128_Cols_64 | `ThresholdGeVfKernel` | 258 | 259 | +1 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 35 | 5 | -30 | 5 | 2 | -3 | 262 | 274 | 2.745 | 2.710 | 1.425 | 1.328 | VMI +1 EX |
| ThresholdLEVfKernel.case_real_float_Rows_128_Cols_64 | `ThresholdLEVfKernel` | 258 | 259 | +1 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 35 | 5 | -30 | 5 | 2 | -3 | 262 | 274 | 2.745 | 2.710 | 1.425 | 1.328 | VMI +1 EX |
| ThresholdSelectKernel.case_real_float_Rows_128_Cols_64 | `ThresholdSelectKernel` | 386 | 386 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 35 | 5 | -30 | 5 | 2 | -3 | 259 | 259 | 3.332 | 3.462 | 1.901 | 1.901 | CCE +1 SU |
| VFComputeDataMXFP4VfKernel.case_real_half_Rows_128_Interleave_256 | `VFComputeDataMXFP4VfKernel` | 385 | 257 | -128 | 1 | 1 | 0 | 1 | 2 | +1 | 256 | 384 | +128 | 257 | 257 | 0 | 30 | 12 | -18 | 5 | 3 | -2 | 498 | 542 | 1.950 | 1.780 | 0.859 | 0.570 | CCE +128 EX |
| VFComputeMaxExpMXFP4VfKernel.case_real_half_Rows_128_Interleave_256 | `VFComputeMaxExpMXFP4VfKernel` | 897 | 897 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 256 | +128 | 129 | 129 | 0 | 35 | 7 | -28 | 1 | 2 | +1 | 1112 | 1113 | 1.074 | 1.191 | 0.844 | 0.842 | VMI +128 LD |
| VFProcessGroupIndexLargeVfKernel.case_real_float_Rows_128_Blocks_4 | `VFProcessGroupIndexLargeVfKernel` | 1027 | 771 | -256 | 1 | 1 | 0 | 2 | 2 | 0 | 512 | 512 | 0 | 257 | 129 | -128 | 37 | 11 | -26 | 1 | 1 | 0 | 893 | 736 | 2.099 | 2.021 | 1.217 | 1.122 | CCE +256 EX |
| VFProcessGroupIndexSmallVfKernel.case_real_float_Rows_128_Blocks_1 | `VFProcessGroupIndexSmallVfKernel` | 388 | 387 | -1 | 2 | 1 | -1 | 1 | 1 | 0 | 128 | 128 | 0 | 257 | 129 | -128 | 32 | 5 | -27 | 1 | 1 | 0 | 428 | 444 | 1.933 | 1.581 | 1.021 | 0.977 | CCE +128 ST |
| VFProcessSwigluGroupQuantVfKernel.case_real_float_Rows_128_Cols_64 | `VFProcessSwigluGroupQuantVfKernel` | 1667 | 2053 | +386 | 2 | 1 | -1 | 2 | 2 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 36 | 20 | -16 | 5 | 2 | -3 | 2066 | 2665 | 1.008 | 0.928 | 0.826 | 0.785 | VMI +386 EX |
| VFProcessSwigluMxFp8InvScaleVfKernel.case_real_half_Rows_128_Cols_128 | `VFProcessSwigluMxFp8InvScaleVfKernel` | 2050 | 1796 | -254 | 1 | 1 | 0 | 2 | 2 | 0 | 256 | 256 | 0 | 257 | 257 | 0 | 30 | 11 | -19 | 1 | 2 | +1 | 2345 | 1626 | 1.110 | 1.454 | 0.892 | 1.140 | CCE +254 EX |
| VFProcessSwigluVfKernel.case_real_half_Rows_128_Cols_64 | `VFProcessSwigluVfKernel` | 1025 | 1026 | +1 | 1 | 1 | 0 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 30 | 6 | -24 | 5 | 2 | -3 | 856 | 858 | 1.721 | 1.718 | 1.269 | 1.267 | VMI +1 EX |
| VFProcessSwigluVfQuantKernel.case_real_half_Rows_128_Cols_64 | `VFProcessSwigluVfQuantKernel` | 1153 | 1283 | +130 | 2 | 3 | +1 | 2 | 1 | -1 | 384 | 384 | 0 | 129 | 129 | 0 | 31 | 6 | -25 | 9 | 3 | -6 | 1054 | 1132 | 1.626 | 1.632 | 1.147 | 1.184 | VMI +130 EX |
| VFShiftVectorKernel.case_real_float_Rows_128_Cols_64 | `VFShiftVectorKernel` | 258 | 258 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 30 | 6 | -24 | 1 | 1 | 0 | 439 | 439 | 1.566 | 1.598 | 0.697 | 0.697 | CCE +1 SU |
| VFSwiGluKernel.case_real_float_Rows_128_Cols_64 | `VFSwiGluKernel` | 641 | 641 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 30 | 7 | -23 | 5 | 2 | -3 | 640 | 640 | 1.700 | 1.700 | 1.083 | 1.083 | CCE +23 scalar |
| VFSwiGluKernel.case_real_half_Rows_128_Cols_128 | `VFSwiGluKernel` | 1025 | 641 | -384 | 1 | 1 | 0 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 30 | 7 | -23 | 5 | 2 | -3 | 856 | 640 | 1.721 | 1.700 | 1.269 | 1.083 | CCE +384 EX |
| VFSwiGluQuantKernel.case_real_float_Rows_128_Cols_64 | `VFSwiGluQuantKernel` | 641 | 641 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 34 | 7 | -27 | 5 | 2 | -3 | 640 | 640 | 1.677 | 1.700 | 1.083 | 1.083 | CCE +1 SU |
| VecMinPairKernel.case_real_float_Rows_128_Cols_64 | `VecMinPairKernel` | 129 | 129 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 34 | 7 | -27 | 5 | 2 | -3 | 279 | 279 | 2.048 | 2.119 | 0.675 | 0.675 | CCE +1 SU |
| VfSoftmaxExpSubVfKernel.case_real_float_Rows_128_Cols_64 | `VfSoftmaxExpSubVfKernel` | 129 | 129 | 0 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 34 | 7 | -27 | 5 | 2 | -3 | 320 | 320 | 1.761 | 1.813 | 0.474 | 0.474 | CCE +1 SU |
| Vldsx2Vstsx2Kernel.case_real_float_Rows_128_Cols_64 | `Vldsx2Vstsx2Kernel` | 129 | 129 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 257 | 129 | -128 | 30 | 6 | -24 | 1 | 1 | 0 | 432 | 317 | 1.301 | 1.377 | 0.375 | 0.481 | CCE +128 ST |
| VmulscvtKernel.case_real_float_Rows_128_Cols_64 | `VmulscvtKernel` | 129 | 129 | 0 | 1 | 3 | +2 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 38 | 10 | -28 | 1 | 1 | 0 | 220 | 221 | 2.115 | 2.016 | 0.956 | 0.949 | VMI +2 SU |
| WeightQuantBmmV2BlockStoreVfKernel.case_real_uint8_Rows_128_Cols_256 | `WeightQuantBmmV2BlockStoreVfKernel` | 1 | 1 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 31 | 5 | -26 | 1 | 1 | 0 | 179 | 179 | 1.799 | 1.799 | — | — | CCE +26 scalar |
| confusionSoftmaxGradArKernel.case_real_half_Rows_128_Cols_64 | `confusionSoftmaxGradArKernel` | 898 | 513 | -385 | 2 | 1 | -1 | 1 | 1 | 0 | 256 | 256 | 0 | 129 | 129 | 0 | 30 | 7 | -23 | 5 | 2 | -3 | 834 | 553 | 1.592 | 1.739 | 1.142 | 1.016 | CCE +385 EX |
| intWiden2Kernel.case_real_Rows_128_Cols_128 | `intWiden2Kernel` | 257 | 515 | +258 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 257 | +128 | 35 | 11 | -24 | 1 | 1 | 0 | 314 | 652 | 1.859 | 1.460 | 0.970 | 0.853 | VMI +258 EX |
| intWidenKernel.case_real_Rows_128_Cols_128 | `intWidenKernel` | 129 | 130 | +1 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 34 | 10 | -24 | 1 | 1 | 0 | 776 | 234 | 0.524 | 1.950 | 0.295 | 0.872 | VMI +1 EX |
| narrowIntKernel.case_real_half_Rows_128_Cols_64 | `narrowIntKernel` | 768 | 642 | -126 | 514 | 1 | -513 | 1 | 1 | 0 | 128 | 128 | 0 | 129 | 129 | 0 | 31 | 5 | -26 | 1 | 1 | 0 | 958 | 525 | 1.653 | 1.840 | 0.848 | 1.346 | CCE +513 SU |
| quantKernel.case_real_half_interleaved_Rows_128_Cols_128 | `quantKernel` | 2306 | 514 | -1792 | 1 | 1 | 0 | 2 | 1 | -1 | 256 | 128 | -128 | 257 | 129 | -128 | 34 | 5 | -29 | 1 | 2 | +1 | 1820 | 364 | 1.582 | 2.354 | 1.302 | 1.627 | CCE +1792 EX |
| rotaryKernel.case_real_half_Rows_128_Cols_128 | `rotaryKernel` | 2049 | 1284 | -765 | 1 | 1 | 0 | 2 | 2 | 0 | 512 | 258 | -254 | 257 | 257 | 0 | 30 | 16 | -14 | 9 | 4 | -5 | 1795 | 764 | 1.603 | 2.476 | 1.176 | 1.801 | CCE +765 EX |
| splitCastKernel.case_real_half_Rows_128_Cols_128 | `splitCastKernel` | 1281 | 898 | -383 | 1 | 1 | 0 | 1 | 2 | +1 | 128 | 256 | +128 | 129 | 257 | +128 | 30 | 9 | -21 | 1 | 2 | +1 | 1128 | 630 | 1.409 | 2.381 | 1.195 | 1.546 | CCE +383 EX |
| swigluIntlvKernel.case_real_half_interleaved_Rows_128_Cols_64 | `swigluIntlvKernel` | 642 | 642 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 128 | 256 | +128 | 129 | 129 | 0 | 35 | 5 | -30 | 1 | 2 | +1 | 440 | 448 | 2.233 | 2.495 | 1.642 | 1.605 | VMI +128 LD |

### 1b. CCE-only cases — no VMI counterpart (5 cases)

These CCE kernels have no matching VMI implementation, or their VMI counterpart has no CA sim data (e.g. `.pto`-based kernels not runnable by `run_vmi_sim.sh`). Listed for completeness; no comparison possible.

| CCE case_id | VMI kernel | EX | SU | pred | LD | ST | SCALAR | MTE2 | vf_real | IPC | EX-IPC | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| FaDnSoftmaxInitKernel.case_real_float_Rows_128_Cols_64 | FaDnSoftmaxInitKernel | 518 | 1 | 2 | 256 | 131 | 42 | 1 | 399 | 2.489 | 1.472 | VMI matched but no CA sim (.pto-based) |
| FaDnSoftmaxNotInitKernel.case_real_float_Rows_128_Cols_64 | FaDnSoftmaxNotInitKernel | 523 | 1 | 3 | 258 | 132 | 50 | 9 | 410 | 2.437 | 1.441 | VMI matched but no CA sim (.pto-based) |
| GatherKernel.case_real_float_Rows_256_Cols_64 | GatherKernel | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | VMI matched but no CA sim (.pto-based) |
| GatherRepeatKernel.case_real_float_Rows_256_Cols_64 | GatherRepeatKernel | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — | VMI matched but no CA sim (.pto-based) |
| MaxPool3dGradGatherVfKernel.case_real_int32_Rows_128_Cols_64 | MaxPool3dGradGatherVfKernel | 129 | 1 | 1 | 0 | 129 | 43 | 0 | 602 | 1.837 | 1.000 | VMI matched but no CA sim (.pto-based) |

> These kernels are candidates for VMI porting (currently CCE-only). See `cce_vmi_instruction_breakdown.json` `cce_only` list.

### 1c. EX subcategory breakdown + MTE2 wait (125 matched pairs)

EX broken into subcategories to show *what kind* of compute differs. `arith`=VMUL/VADD/VDIV, `cast`=VCVT, 
`broadcast`=VBR/VDUP, `pred_setup`=PSET/PLT, `interleave`=VDINTLV, `select_cmp`=VSEL/VCMP, `reduce`=VCMAX. 
`MTE2 wait` = cycles VEC stalled waiting for GM→UB data (last WAIT_FLAG → first RVEC). `Δ` = VMI − CCE.

| CCE case_id | VMI kernel | CCE arith | VMI arith | Δ | CCE cast | VMI cast | Δ | CCE bcast | VMI bcast | Δ | CCE pred_set | VMI pred_set | Δ | CCE intlv | VMI intlv | Δ | CCE sel/cmp | VMI sel/cmp | Δ | CCE reduce | VMI reduce | Δ | CCE MTE2_wait | VMI MTE2_wait | Δ |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| AdamApplyOneAssignVfKernel.case_real_float_Rows_128_Cols_64 | `AdamApplyOneAssignVfKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| AntiMxQuantDintlvB8VfKernel.case_real_uint8_Rows_128_Cols_512 | `AntiMxQuantDintlvB8VfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 30 | 30 | 0 |
| B2ToB1CastKernel.case_real_half_Rows_128_Cols_64_int8 | `B2ToB1CastKernel` | 0 | 0 | 0 | 128 | 384 | +256 | 0 | 1 | +1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 23 | 32 | +9 |
| B2ToB4CastKernel.case_real_half_Rows_128_Cols_64 | `B2ToB4CastKernel` | 0 | 0 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 23 | 32 | +9 |
| B2ToB4IntCastKernel.case_real_int16_Rows_128_Cols_64 | `B2ToB4IntCastKernel` | 0 | 0 | 0 | 128 | 256 | +128 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 23 | 32 | +9 |
| B4ToB1CastKernel.case_real_float_int8_Rows_128_Cols_64 | `B4ToB1CastKernel` | 0 | 0 | 0 | 256 | 512 | +256 | 0 | 1 | +1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 23 | 32 | +9 |
| B4ToB1Uint8CastKernel.case_real_float_Rows_128_Cols_64_uint8 | `B4ToB1Uint8CastKernel` | 0 | 0 | 0 | 256 | 512 | +256 | 0 | 1 | +1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 23 | 32 | +9 |
| B4ToB2CastKernel.case_real_float_half_Rows_128_Cols_64 | `B4ToB2CastKernel` | 0 | 0 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 23 | 32 | +9 |
| B4ToB2IntCastKernel.case_real_float_Rows_128_Cols_64_int32 | `B4ToB2IntCastKernel` | 0 | 129 | +129 | 128 | 128 | 0 | 0 | 2 | +2 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 256 | +256 | 0 | 0 | 0 | 22 | 31 | +9 |
| BlkScaleMulKernel.case_real_half_Rows_128_Cols_128 | `BlkScaleMulKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| BlockEpilogueQuantVfKernel.case_real_float_Rows_128_Cols_64 | `BlockEpilogueQuantVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| BlockPrologueCastVfKernel.case_real_uint32_Rows_128_Cols_64 | `BlockPrologueCastVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| BrcAddKernel.case_real_float_Rows_128_Cols_64 | `BrcAddKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| BroadcastAddKernel.case_real_float_Rows_128_Cols_64 | `BroadcastAddKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| BroadcastDuplicateKernel.case_real_float_Rows_128_Cols_64 | `BroadcastDuplicateKernel` | 256 | 256 | 0 | 0 | 0 | 0 | 1 | 0 | -1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| BroadcastHighestKernel.case_real_float_Rows_128_Cols_64 | `BroadcastHighestKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 128 | 128 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| ComputeGeluTanhKernel.case_real_float_Rows_128_Cols_64 | `ComputeGeluTanhKernel` | 896 | 896 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| ConfusionSoftmaxGradArV2Kernel.case_real_float_Rows_128_N_64 | `ConfusionSoftmaxGradArV2Kernel` | 384 | 256 | -128 | 0 | 0 | 0 | 128 | 128 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 128 | 0 | -128 | 32 | 31 | -1 |
| CrossEntropyLossFullLoadKernel.case_real_float_Rows_128_Cols_64 | `CrossEntropyLossFullLoadKernel` | 256 | 256 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| CrossEntropyLossGradScatterVfKernel.case_real_float_Rows_128_Cols_64 | `CrossEntropyLossGradScatterVfKernel` | 0 | 128 | +128 | 0 | 0 | 0 | 1 | 0 | -1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 24 | 0 |
| DeepNormVfKernel.case_real_float_Rows_128_Cols_64 | `DeepNormVfKernel` | 0 | 128 | +128 | 0 | 0 | 0 | 0 | 1 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| DeintlvMulKernel.case_real_half_Rows_128_Cols_128 | `DeintlvMulKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 32 | 0 |
| DropmaskVfKernel.case_real_uint32_Rows_128_Cols_64 | `DropmaskVfKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 1 | 0 | -1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| DynamicBlockMxQuantGatherVfKernel.case_real_float_Rows_128_Cols_64 | `DynamicBlockMxQuantGatherVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| DynamicMxQuantDintlvB32VfKernel.case_real_float_128x128_DINTLV_B32_INTLV_B32 | `DynamicMxQuantDintlvB32VfKernel` | 256 | 256 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| DynamicMxQuantTailUnalignStoreVfKernel.case_real_float_Rows_128_Cols_64 | `DynamicMxQuantTailUnalignStoreVfKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 31 | +7 |
| DynamicMxQuantVfKernel.case_real_uint32_Rows_128_Cols_64 | `DynamicMxQuantVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 4 | +2 | 1 | 1 | 0 | 0 | 0 | 0 | 384 | 512 | +128 | 0 | 0 | 0 | 31 | 31 | 0 |
| DynamicMxQuantXorVfKernel.case_real_float_Rows_128_Cols_64 | `DynamicMxQuantXorVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 4 | +3 | 1 | 1 | 0 | 0 | 0 | 0 | 384 | 768 | +384 | 0 | 0 | 0 | 31 | 31 | 0 |
| EuclideanNormVfKernel.case_real_float_Rows_128_Cols_64 | `EuclideanNormVfKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 128 | 128 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| ExpMaxDeintlvKernel.case_real_half_Rows_128_Cols_128 | `ExpMaxDeintlvKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 32 | 0 |
| ExpStoreKernel.case_real_half_Rows_128_Cols_64 | `ExpStoreKernel` | 128 | 128 | 0 | 256 | 256 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| ExplicitDefaultsKernel.case_real_float_Rows_128_Cols_64 | `ExplicitDefaultsKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 128 | 128 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 128 | 128 | 0 | 22 | 31 | +9 |
| FP16ConvertKernel.case_real_half_Rows_128 | `FP16ConvertKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 4 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 384 | 768 | +384 | 0 | 0 | 0 | 31 | 31 | 0 |
| FaCausalMaskKernel.case_real_float_Rows_128_Cols_64 | `FaCausalMaskKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 129 | +128 | 1 | 1 | 0 | 0 | 0 | 0 | 256 | 256 | 0 | 0 | 0 | 0 | 25 | 24 | -1 |
| FlatQuantExpMaxDintlvB16VfKernel.case_real_half_128x256_DINTLV_B16 | `FlatQuantExpMaxDintlvB16VfKernel` | 128 | 128 | 0 | 256 | 0 | -256 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 31 | -1 |
| FlatQuantExpMaxVfKernel.case_real_bf16_Rows_128_RepeatTimes_1 | `FlatQuantExpMaxVfKernel` | 128 | 0 | -128 | 0 | 0 | 0 | 1 | 129 | +128 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 256 | +256 | 0 | 128 | +128 | 23 | 32 | +9 |
| FlatQuantUnalignStoreVfKernel.case_real_float_Rows_128_Cols_64 | `FlatQuantUnalignStoreVfKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 31 | +7 |
| FusedBiasLeakyReluVfKernel.case_real_half_Rows_128_Cols_64 | `FusedBiasLeakyReluVfKernel` | 0 | 512 | +512 | 256 | 256 | 0 | 0 | 2 | +2 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| GeluDynamicQuantKernel.case_real_float_Rows_128_Cols_64 | `GeluDynamicQuantKernel` | 640 | 512 | -128 | 256 | 512 | +256 | 129 | 129 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 128 | 128 | 0 | 23 | 32 | +9 |
| GeluDynamicQuantWorkspaceKernel.case_real_float_Rows_128_Cols_64 | `GeluDynamicQuantWorkspaceKernel` | 385 | 385 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 22 | 31 | +9 |
| GeluTanhKernel.case_real_float_Rows_128_Cols_64 | `GeluTanhKernel` | 1536 | 1536 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| GeluV2ErfPostKernel.case_real_float_Rows_128_Cols_64 | `GeluV2ErfPostKernel` | 384 | 384 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| GluDeintlvKernel.case_real_half_Rows_128_Cols_128 | `GluDeintlvKernel` | 768 | 768 | 0 | 768 | 768 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 256 | 256 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 32 | 0 |
| GroupNormSwishGradUnalignVfKernel.case_real_float_Rows_128_Cols_64 | `GroupNormSwishGradUnalignVfKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 31 | +7 |
| HardtanhGradVfKernel.case_real_float_Rows_128_Cols_64 | `HardtanhGradVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| IndexStatisticInt32VfKernel.case_real_Rows_128_N_64 | `IndexStatisticInt32VfKernel` | 0 | 129 | +129 | 0 | 256 | +256 | 2 | 4 | +2 | 2 | 3 | +1 | 0 | 0 | 0 | 0 | 256 | +256 | 0 | 0 | 0 | 30 | 30 | 0 |
| LogSoftmaxGradArRecomputeKernel.case_real_float_Rows_128_Cols_64 | `LogSoftmaxGradArRecomputeKernel` | 256 | 256 | 0 | 0 | 0 | 0 | 0 | 128 | +128 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 25 | +3 |
| LogSoftmaxV2ArRecomputeKernel.case_real_float_Rows_128_Cols_64 | `LogSoftmaxV2ArRecomputeKernel` | 256 | 256 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| MaskedGatherKernel.case_real_float_Rows_128_Cols_64 | `MaskedGatherKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 256 | 256 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| MergeModeKernel.case_real_float_Rows_128_Cols_64 | `MergeModeKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| MishGradV2VfKernel.case_real_float_Rows_128_Cols_64 | `MishGradV2VfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| MulsBlkKernel.case_real_half_Rows_128_Cols_128 | `MulsBlkKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 46 | 31 | -15 |
| MulsBrcKernel.case_real_float_Rows_128_Cols_64 | `MulsBrcKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| NosatCastKernel.case_real_float_Rows_128_Cols_64 | `NosatCastKernel` | 0 | 0 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 32 | 0 |
| PReluGradUpdateVfKernel.case_real_half_Rows_128_Cols_64 | `PReluGradUpdateVfKernel` | 0 | 512 | +512 | 384 | 384 | 0 | 0 | 1 | +1 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| PackB16ScaleKernel.case_real_int8_Rows_128_Cols_128 | `PackB16ScaleKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| PackHigherKernel.case_real_u32_Rows_128_Cols_256 | `PackHigherKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 32 | 0 |
| PackLowerKernel.case_real_u32_Rows_128_Cols_256 | `PackLowerKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 32 | 0 |
| PartOddKernel.case_real_float_Rows_128_Cols_64 | `PartOddKernel` | 0 | 0 | 0 | 256 | 256 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 32 | 0 |
| PartP0Kernel.case_real_u8_Rows_128_Cols_256 | `PartP0Kernel` | 0 | 0 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 30 | 30 | 0 |
| PartP1Kernel.case_real_u8_Rows_128_Cols_256 | `PartP1Kernel` | 0 | 0 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 30 | 30 | 0 |
| PartP2Kernel.case_real_u8_Rows_128_Cols_256 | `PartP2Kernel` | 0 | 0 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 30 | 30 | 0 |
| PartP3Kernel.case_real_u8_Rows_128_Cols_256 | `PartP3Kernel` | 0 | 0 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 30 | 30 | 0 |
| PatMaskVfKernel.case_real_float_ALLF_Rows_128_Cols_64 | `PatMaskVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | — | — | — |
| PatMaskVfKernel.case_real_float_H_Rows_128_Cols_64 | `PatMaskVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | — | — | — |
| PatMaskVfKernel.case_real_float_M3_Rows_128_Cols_64 | `PatMaskVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | — | — | — |
| PatMaskVfKernel.case_real_float_M4_Rows_128_Cols_64 | `PatMaskVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | — | — | — |
| PatMaskVfKernel.case_real_float_Q_Rows_128_Cols_64 | `PatMaskVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 2 | 2 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | — | — | — |
| Pool3dFastDivVfKernel.case_real_int32_Rows_128_Cols_64 | `Pool3dFastDivVfKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| QuantMaxVfKernel.case_real_uint8_Rows_128_N_256 | `QuantMaxVfKernel` | 384 | 0 | -384 | 512 | 0 | -512 | 128 | 129 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 768 | +768 | 512 | 128 | -384 | 30 | 31 | +1 |
| ReluClipKernel.case_real_float_Rows_128_Cols_64 | `ReluClipKernel` | 256 | 256 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| ReverseIndexVfKernel.case_real_int32_Rows_128_Cols_64 | `ReverseIndexVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — | — |
| RoundAwayKernel.case_real_float_Rows_128_Cols_64 | `RoundAwayKernel` | 0 | 0 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 32 | 0 |
| RoundCeilKernel.case_real_float_Rows_128_Cols_64 | `RoundCeilKernel` | 0 | 0 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 32 | 0 |
| RoundFloorKernel.case_real_float_Rows_128_Cols_64 | `RoundFloorKernel` | 0 | 0 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 32 | 0 |
| RoundOddKernel.case_real_float_Rows_128_Cols_64 | `RoundOddKernel` | 0 | 0 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 32 | 0 |
| RoundTruncKernel.case_real_float_Rows_128_Cols_64 | `RoundTruncKernel` | 0 | 0 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 32 | 0 |
| RowMaxKernel.case_real_float_Rows_128_Cols_64 | `RowMaxKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 128 | 128 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 128 | 128 | 0 | 22 | 31 | +9 |
| RowMinKernel.case_real_float_Rows_128_Cols_64 | `RowMinKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 128 | 128 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 128 | 128 | 0 | 22 | 31 | +9 |
| ScalarAxpyKernel.case_real_float_Rows_128_Cols_64 | `ScalarAxpyKernel` | 256 | 256 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| ScalarFillKernel.case_real_float_Rows_128_Cols_64 | `ScalarFillKernel` | 256 | 256 | 0 | 0 | 0 | 0 | 2 | 0 | -2 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| ScaleStoreKernel.case_real_half_Rows_128_Cols_64 | `ScaleStoreKernel` | 128 | 128 | 0 | 256 | 256 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| ScatterNdAddUniqueIdVfKernel.case_real_float_Rows_128_N_64 | `ScatterNdAddUniqueIdVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | +2 | 0 | 1 | +1 | 0 | 0 | 0 | 0 | 256 | +256 | 0 | 0 | 0 | 25 | 31 | +6 |
| SelectGatherKernel.case_real_float_Rows_128_Cols_64 | `SelectGatherKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 2 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 256 | 256 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| SigmoidGradKernel.case_real_half_Rows_128_Cols_64 | `SigmoidGradKernel` | 640 | 640 | 0 | 384 | 384 | 0 | 1 | 1 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| SigmoidHalfKernel.case_real_half_Rows_128_Cols_128 | `SigmoidHalfKernel` | 512 | 512 | 0 | 512 | 512 | 0 | 1 | 0 | -1 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| SiluGradKernel.case_real_half_Rows_128_Cols_64 | `SiluGradKernel` | 640 | 640 | 0 | 384 | 384 | 0 | 1 | 1 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| SoftmaxCrossEntropyWithLogitsSplitRKernel.case_real_float_Rows_128_Cols_64 | `SoftmaxCrossEntropyWithLogitsSplitRKernel` | 640 | 640 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| SoftmaxGradKernel.case_real_float_Rows_128_Cols_64 | `SoftmaxGradKernel` | 384 | 384 | 0 | 0 | 0 | 0 | 128 | 128 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| SparseSliceVfKernel.case_real_float_Rows_128_N_64 | `SparseSliceVfKernel` | 40 | 0 | -40 | 0 | 0 | 0 | 3 | 2 | -1 | 3 | 1 | -2 | 0 | 0 | 0 | 80 | 256 | +176 | 0 | 0 | 0 | 30 | 31 | +1 |
| StoreMxFp8ScaleKernel.case_real_Rows_128_Cols_64 | `StoreMxFp8ScaleKernel` | 0 | 0 | 0 | 256 | 512 | +256 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 23 | 32 | +9 |
| StoreOuputDataUnalignKernel.case_real_Rows_128_Cols_64 | `StoreOuputDataUnalignKernel` | 0 | 0 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 23 | 32 | +9 |
| SwiGluGradGatherVfKernel.case_real_float_Rows_256_SrcSize_128_DstSize_64 | `SwiGluGradGatherVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 256 | +256 | 0 | 0 | 0 | 24 | 22 | -2 |
| SwigluGroupQuantMaskNotVfKernel.case_real_float_Rows_128_Cols_64 | `SwigluGroupQuantMaskNotVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 256 | 256 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| SwigluMxQuantDintlvB16VfKernel.case_real_half_128x256_DINTLV_B16_INTLV_B16 | `SwigluMxQuantDintlvB16VfKernel` | 256 | 256 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| SwishGradDagVfKernel.case_real_float_Rows_128_Cols_64 | `SwishGradDagVfKernel` | 0 | 128 | +128 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| SwishHalfKernel.case_real_half_Rows_128_Cols_128 | `SwishHalfKernel` | 768 | 512 | -256 | 512 | 512 | 0 | 1 | 0 | -1 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| ThresholdGeVfKernel.case_real_float_Rows_128_Cols_64 | `ThresholdGeVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 256 | 256 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| ThresholdLEVfKernel.case_real_float_Rows_128_Cols_64 | `ThresholdLEVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 1 | 1 | 0 | 0 | 0 | 0 | 256 | 256 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| ThresholdSelectKernel.case_real_float_Rows_128_Cols_64 | `ThresholdSelectKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 256 | 256 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| VFComputeDataMXFP4VfKernel.case_real_half_Rows_128_Interleave_256 | `VFComputeDataMXFP4VfKernel` | 256 | 256 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 128 | 0 | -128 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 32 | 0 |
| VFComputeMaxExpMXFP4VfKernel.case_real_half_Rows_128_Interleave_256 | `VFComputeMaxExpMXFP4VfKernel` | 384 | 384 | 0 | 0 | 0 | 0 | 128 | 128 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 128 | 128 | 0 | 32 | 31 | -1 |
| VFProcessGroupIndexLargeVfKernel.case_real_float_Rows_128_Blocks_4 | `VFProcessGroupIndexLargeVfKernel` | 896 | 384 | -512 | 0 | 0 | 0 | 1 | 129 | +128 | 2 | 2 | 0 | 0 | 0 | 0 | 0 | 128 | +128 | 0 | 0 | 0 | 32 | 32 | 0 |
| VFProcessGroupIndexSmallVfKernel.case_real_float_Rows_128_Blocks_1 | `VFProcessGroupIndexSmallVfKernel` | 256 | 0 | -256 | 0 | 0 | 0 | 1 | 129 | +128 | 3 | 2 | -1 | 0 | 0 | 0 | 0 | 128 | +128 | 0 | 0 | 0 | 22 | 31 | +9 |
| VFProcessSwigluGroupQuantVfKernel.case_real_float_Rows_128_Cols_64 | `VFProcessSwigluGroupQuantVfKernel` | 1024 | 1024 | 0 | 256 | 512 | +256 | 129 | 130 | +1 | 2 | 3 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 128 | 128 | 0 | 23 | 32 | +9 |
| VFProcessSwigluMxFp8InvScaleVfKernel.case_real_half_Rows_128_Cols_128 | `VFProcessSwigluMxFp8InvScaleVfKernel` | 896 | 896 | 0 | 512 | 512 | 0 | 129 | 129 | 0 | 1 | 3 | +2 | 256 | 0 | -256 | 0 | 0 | 0 | 256 | 256 | 0 | 31 | 32 | +1 |
| VFProcessSwigluVfKernel.case_real_half_Rows_128_Cols_64 | `VFProcessSwigluVfKernel` | 512 | 512 | 0 | 384 | 384 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| VFProcessSwigluVfQuantKernel.case_real_half_Rows_128_Cols_64 | `VFProcessSwigluVfQuantKernel` | 640 | 640 | 0 | 384 | 384 | 0 | 0 | 128 | +128 | 1 | 3 | +2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 23 | 25 | +2 |
| VFShiftVectorKernel.case_real_float_Rows_128_Cols_64 | `VFShiftVectorKernel` | 256 | 256 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| VFSwiGluKernel.case_real_float_Rows_128_Cols_64 | `VFSwiGluKernel` | 512 | 512 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| VFSwiGluKernel.case_real_half_Rows_128_Cols_128 | `VFSwiGluKernel` | 512 | 512 | 0 | 384 | 0 | -384 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| VFSwiGluQuantKernel.case_real_float_Rows_128_Cols_64 | `VFSwiGluQuantKernel` | 512 | 512 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| VecMinPairKernel.case_real_float_Rows_128_Cols_64 | `VecMinPairKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| VfSoftmaxExpSubVfKernel.case_real_float_Rows_128_Cols_64 | `VfSoftmaxExpSubVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| Vldsx2Vstsx2Kernel.case_real_float_Rows_128_Cols_64 | `Vldsx2Vstsx2Kernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 128 | 128 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 31 | 0 |
| VmulscvtKernel.case_real_float_Rows_128_Cols_64 | `VmulscvtKernel` | 128 | 128 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 23 | -9 |
| WeightQuantBmmV2BlockStoreVfKernel.case_real_uint8_Rows_128_Cols_256 | `WeightQuantBmmV2BlockStoreVfKernel` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 30 | 30 | 0 |
| confusionSoftmaxGradArKernel.case_real_half_Rows_128_Cols_64 | `confusionSoftmaxGradArKernel` | 256 | 256 | 0 | 384 | 0 | -384 | 128 | 128 | 0 | 2 | 1 | -1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| intWiden2Kernel.case_real_Rows_128_Cols_128 | `intWiden2Kernel` | 0 | 0 | 0 | 0 | 384 | +384 | 0 | 0 | 0 | 1 | 3 | +2 | 0 | 128 | +128 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 30 | -2 |
| intWidenKernel.case_real_Rows_128_Cols_128 | `intWidenKernel` | 0 | 0 | 0 | 0 | 128 | +128 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 30 | -2 |
| narrowIntKernel.case_real_half_Rows_128_Cols_64 | `narrowIntKernel` | 256 | 256 | 0 | 256 | 384 | +128 | 0 | 0 | 0 | 128 | 2 | -126 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 22 | 31 | +9 |
| quantKernel.case_real_half_interleaved_Rows_128_Cols_128 | `quantKernel` | 1024 | 256 | -768 | 1024 | 256 | -768 | 0 | 0 | 0 | 1 | 2 | +1 | 256 | 0 | -256 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 31 | -1 |
| rotaryKernel.case_real_half_Rows_128_Cols_128 | `rotaryKernel` | 768 | 768 | 0 | 768 | 514 | -254 | 0 | 0 | 0 | 1 | 2 | +1 | 256 | 0 | -256 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 32 | +1 |
| splitCastKernel.case_real_half_Rows_128_Cols_128 | `splitCastKernel` | 384 | 384 | 0 | 512 | 512 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 128 | 0 | -128 | 0 | 0 | 0 | 0 | 0 | 0 | 31 | 32 | +1 |
| swigluIntlvKernel.case_real_half_interleaved_Rows_128_Cols_64 | `swigluIntlvKernel` | 256 | 256 | 0 | 384 | 384 | 0 | 0 | 0 | 0 | 1 | 2 | +1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 32 | 31 | -1 |

**Reading guide:** `cast Δ>0` ⇒ VMI emits more casts (multi-stage cast workaround). `pred_setup Δ<0` ⇒ CCE emits more 
predicate setup (PLT latency). `MTE2_wait Δ<0` ⇒ CCE waits longer on GM→UB transfer (memory-bound).

### 1d. Pipeline detail — dual-issue, stalls, IPC verdict (125 matched pairs)

Consolidates dual-issue width, dependency stalls, and IPC verdict. `RVEC dual` = ticks with >1 RVEC instr (EX+EX/LD+EX). 
`max/cycle` = peak issue width. `ex_stalls` = EX-only stalls (≥4c gap). `max_stall` = longest RVEC gap. `verdict` = EX-IPC comparison.

| CCE kernel | VMI kernel | CCE RVEC dual | VMI RVEC dual | CCE max/cyc | VMI max/cyc | CCE ex_stalls | VMI ex_stalls | CCE max_stall | VMI max_stall | CCE top stall | VMI top stall | CCE EX-IPC | VMI EX-IPC | ratio | verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `AdamApplyOneAssignVfKernel` | `AdamApplyOneAssignVfKernel` | 5 | 5 | 5 | 5 | 1 | 1 | 11 | 11 | EX:RV_PSET→RV_VMULA=11c | EX:RV_PSET→RV_VMULA=11c | 0.487 | 0.487 | 1.000 | similar |
| `AntiMxQuantDintlvB8VfKernel` | `AntiMxQuantDintlvB8VfKernel` | 2 | 2 | 2 | 2 | 0 | 0 | 8 | 8 | LD:RV_VLD→RV_VLD=8c | LD:RV_VLD→RV_VLD=8c | — | — | — | — |
| `B2ToB1CastKernel` | `B2ToB1CastKernel` | 6 | 6 | 3 | 4 | 20 | 1 | 432 | 4 | SU:RV_SMOVI→RV_SEND=432c | EX:RV_VDUPS→RV_VCVT_F2F=4c | 0.301 | 1.173 | 3.897 | VMI hotter |
| `B2ToB4CastKernel` | `B2ToB4CastKernel` | 5 | 6 | 4 | 4 | 1 | 1 | 144 | 6 | SU:RV_SMOVI→RV_SEND=144c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.884 | 0.890 | 1.007 | similar |
| `B2ToB4IntCastKernel` | `B2ToB4IntCastKernel` | 5 | 5 | 4 | 4 | 1 | 1 | 145 | 6 | SU:RV_SMOVI→RV_SEND=145c | EX:RV_PSET→RV_VCVT_I2I=6c | 0.872 | 0.977 | 1.120 | similar |
| `B4ToB1CastKernel` | `B4ToB1CastKernel` | 6 | 6 | 4 | 4 | 20 | 1 | 421 | 4 | SU:RV_SMOVI→RV_SEND=421c | EX:RV_VDUPS→RV_VCVT_F2F=4c | 0.609 | 1.348 | 2.213 | VMI hotter |
| `B4ToB1Uint8CastKernel` | `B4ToB1Uint8CastKernel` | 6 | 6 | 4 | 4 | 20 | 1 | 421 | 4 | SU:RV_SMOVI→RV_SEND=421c | EX:RV_VDUPS→RV_VCVT_F2F=4c | 0.609 | 1.348 | 2.213 | VMI hotter |
| `B4ToB2CastKernel` | `B4ToB2CastKernel` | 4 | 4 | 4 | 4 | 1 | 1 | 132 | 6 | SU:RV_SMOVI→RV_SEND=132c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.963 | 0.963 | 1.000 | similar |
| `B4ToB2IntCastKernel` | `B4ToB2IntCastKernel` | 4 | 6 | 4 | 4 | 1 | 1 | 130 | 12 | SU:RV_SMOVI→RV_SEND=130c | ST:RV_VST→RV_VST=12c | 0.956 | 1.504 | 1.573 | VMI hotter |
| `BlkScaleMulKernel` | `BlkScaleMulKernel` | 4 | 4 | 3 | 4 | 1 | 1 | 8 | 8 | EX:RV_PSET→RV_VMUL=8c | EX:RV_PSET→RV_VMUL=8c | 0.816 | 0.956 | 1.172 | VMI hotter |
| `BlockEpilogueQuantVfKernel` | `BlockEpilogueQuantVfKernel` | 6 | 6 | 4 | 4 | 6 | 6 | 7 | 7 | EX:RV_PSET→RV_VXOR=7c | EX:RV_PSET→RV_VXOR=7c | 0.675 | 0.675 | 1.000 | similar |
| `BlockPrologueCastVfKernel` | `BlockPrologueCastVfKernel` | 6 | 6 | 5 | 5 | 20 | 20 | 7 | 7 | EX:RV_PSET→RV_VSHR=7c | EX:RV_PSET→RV_VSHR=7c | 0.892 | 0.892 | 1.000 | similar |
| `BrcAddKernel` | `BrcAddKernel` | 4 | 4 | 4 | 4 | 1 | 1 | 130 | 7 | SU:RV_SMOVI→RV_SEND=130c | EX:RV_PSET→RV_VADD=7c | 0.963 | 0.963 | 1.000 | similar |
| `BroadcastAddKernel` | `BroadcastAddKernel` | 5 | 4 | 4 | 4 | 1 | 1 | 130 | 5 | SU:RV_SMOVI→RV_SEND=130c | EX:RV_VDUPS→RV_VADD=5c | 0.970 | 0.970 | 1.000 | similar |
| `BroadcastDuplicateKernel` | `BroadcastDuplicateKernel` | 5 | 4 | 5 | 5 | 1 | 1 | 131 | 6 | SU:RV_SMOVI→RV_SEND=131c | EX:RV_PSET→RV_VMAXS=6c | 1.897 | 1.890 | 0.996 | similar |
| `BroadcastHighestKernel` | `BroadcastHighestKernel` | 4 | 4 | 4 | 4 | 1 | 1 | 11 | 11 | EX:RV_PSET→RV_VDUPM=11c | EX:RV_PSET→RV_VDUPM=11c | 0.935 | 0.935 | 1.000 | similar |
| `ComputeGeluTanhKernel` | `ComputeGeluTanhKernel` | 6 | 6 | 4 | 4 | 4 | 4 | 682 | 13 | SU:RV_SMOVI→RV_SEND=682c | ST:RV_VST→RV_VST=13c | 1.406 | 1.406 | 1.000 | similar |
| `ConfusionSoftmaxGradArV2Kernel` | `ConfusionSoftmaxGradArV2Kernel` | 5 | 7 | 3 | 4 | 20 | 5 | 8 | 21 | EX:RV_PSET→RV_VMUL=8c | ST:RV_VST→RV_VST=21c | 0.688 | 1.016 | 1.477 | VMI hotter |
| `CrossEntropyLossFullLoadKernel` | `CrossEntropyLossFullLoadKernel` | 6 | 6 | 5 | 5 | 1 | 1 | 135 | 8 | SU:RV_SMOVI→RV_SEND=135c | EX:RV_PSET→RV_VSUB=8c | 1.750 | 1.732 | 0.990 | similar |
| `CrossEntropyLossGradScatterVfKernel` | `CrossEntropyLossGradScatterVfKernel` | 5 | 9 | 3 | 4 | 0 | 20 | 13 | 12 | SU:RV_SADD→RV_SADD=13c | SU:RV_SADDI→RV_SADDI=12c | 1.000 | 0.160 | 0.160 | CCE hotter |
| `DeepNormVfKernel` | `DeepNormVfKernel` | 6 | 6 | 4 | 4 | 6 | 1 | 189 | 8 | SU:RV_SMOVI→RV_SEND=189c | EX:RV_VDUPS→RV_VMULA=8c | 0.665 | 0.663 | 0.997 | similar |
| `DeintlvMulKernel` | `DeintlvMulKernel` | 5 | 5 | 3 | 3 | 1 | 1 | 7 | 7 | EX:RV_PSET→RV_VMUL=7c | EX:RV_PSET→RV_VMUL=7c | 0.626 | 0.626 | 1.000 | similar |
| `DropmaskVfKernel` | `DropmaskVfKernel` | 4 | 4 | 4 | 4 | 1 | 1 | 5 | 7 | EX:RV_VDUPS→RV_VADDC=5c | EX:RV_PSET→RV_VADDS=7c | 0.970 | 0.963 | 0.993 | similar |
| `DynamicBlockMxQuantGatherVfKernel` | `DynamicBlockMxQuantGatherVfKernel` | 4 | 4 | 3 | 3 | 20 | 20 | 17 | 17 | EX:RV_PSET→RV_VSELR=17c | EX:RV_PSET→RV_VSELR=17c | 0.246 | 0.246 | 1.000 | similar |
| `DynamicMxQuantDintlvB32VfKernel` | `DynamicMxQuantDintlvB32VfKernel` | 6 | 6 | 4 | 4 | 20 | 20 | 8 | 8 | EX:RV_PSET→RV_VMULS=8c | EX:RV_PSET→RV_VMULS=8c | 0.736 | 0.736 | 1.000 | similar |
| `DynamicMxQuantTailUnalignStoreVfKernel` | `DynamicMxQuantTailUnalignStoreVfKernel` | 7 | 4 | 4 | 4 | 20 | 1 | 9 | 8 | EX:RV_PSET→RV_VMULS=9c | EX:RV_PSET→RV_VMULS=8c | 0.250 | 0.956 | 3.824 | VMI hotter |
| `DynamicMxQuantVfKernel` | `DynamicMxQuantVfKernel` | 5 | 5 | 6 | 4 | 1 | 1 | 4 | 4 | EX:RV_VDUPS→RV_VCMPS_GT=4c | EX:RV_VDUPS→RV_VSHRI=4c | 1.962 | 1.976 | 1.007 | similar |
| `DynamicMxQuantXorVfKernel` | `DynamicMxQuantXorVfKernel` | 6 | 4 | 4 | 3 | 1 | 1 | 4 | 4 | EX:RV_VDUPS→RV_VCMPS_LT=4c | EX:RV_VDUPS→RV_VCMP_LT=4c | 1.311 | 1.963 | 1.497 | VMI hotter |
| `EuclideanNormVfKernel` | `EuclideanNormVfKernel` | 6 | 6 | 4 | 4 | 4 | 4 | 16 | 16 | ST:RV_VST→RV_VST=16c | ST:RV_VST→RV_VST=16c | 1.080 | 1.080 | 1.000 | similar |
| `ExpMaxDeintlvKernel` | `ExpMaxDeintlvKernel` | 3 | 3 | 3 | 3 | 20 | 20 | 20 | 20 | EX:RV_PSET→RV_VEXP=20c | EX:RV_PSET→RV_VEXP=20c | 0.371 | 0.371 | 1.000 | similar |
| `ExpStoreKernel` | `ExpStoreKernel` | 5 | 5 | 4 | 4 | 1 | 1 | 313 | 7 | SU:RV_SMOVI→RV_SEND=313c | EX:RV_PSET→RV_VCVT_F2F=7c | 1.496 | 1.499 | 1.002 | similar |
| `ExplicitDefaultsKernel` | `ExplicitDefaultsKernel` | 6 | 5 | 3 | 3 | 9 | 9 | 262 | 20 | SU:RV_SMOVI→RV_SEND=262c | ST:RV_VST→RV_VST=20c | 0.832 | 0.829 | 0.996 | similar |
| `FP16ConvertKernel` | `FP16ConvertKernel` | 6 | 5 | 4 | 4 | 1 | 1 | 11 | 4 | ST:RV_VST→RV_VST=11c | EX:RV_VDUPS→RV_VAND=4c | 1.482 | 1.968 | 1.328 | VMI hotter |
| `FaCausalMaskKernel` | `FaCausalMaskKernel` | 7 | 7 | 4 | 5 | 0 | 0 | 0 | 0 | — | — | 1.000 | 1.488 | 1.488 | VMI hotter |
| `FlatQuantExpMaxDintlvB16VfKernel` | `FlatQuantExpMaxDintlvB16VfKernel` | 4 | 7 | 4 | 3 | 1 | 1 | 6 | 16 | EX:RV_PSET→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VEXP=16c | 1.209 | 0.729 | 0.603 | CCE hotter |
| `FlatQuantExpMaxVfKernel` | `FlatQuantExpMaxVfKernel` | 11 | 7 | 4 | 4 | 20 | 2 | 10 | 8 | EX:RV_VBR→RV_VAND=10c | LD:RV_VLD→RV_VLD=8c | 0.656 | 1.268 | 1.933 | VMI hotter |
| `FlatQuantUnalignStoreVfKernel` | `FlatQuantUnalignStoreVfKernel` | 7 | 4 | 4 | 4 | 20 | 1 | 9 | 8 | EX:RV_PSET→RV_VMULS=9c | EX:RV_PSET→RV_VMULS=8c | 0.250 | 0.956 | 3.824 | VMI hotter |
| `FusedBiasLeakyReluVfKernel` | `FusedBiasLeakyReluVfKernel` | 6 | 6 | 5 | 4 | 1 | 1 | 227 | 10 | SU:RV_SMOVI→RV_SEND=227c | ST:RV_VST→RV_VST=10c | 1.559 | 1.747 | 1.121 | similar |
| `GeluDynamicQuantKernel` | `GeluDynamicQuantKernel` | 7 | 5 | 5 | 4 | 12 | 3 | 947 | 17 | SU:RV_SMOVI→RV_SEND=947c | LD:RV_VLD→RV_VLD=17c | 1.142 | 1.063 | 0.931 | similar |
| `GeluDynamicQuantWorkspaceKernel` | `GeluDynamicQuantWorkspaceKernel` | 7 | 7 | 5 | 5 | 2 | 3 | 257 | 45 | SU:RV_SMOVI→RV_SEND=257c | ST:RV_VST→RV_VSTI=45c | 1.292 | 1.257 | 0.973 | similar |
| `GeluTanhKernel` | `GeluTanhKernel` | 5 | 5 | 4 | 4 | 7 | 7 | 1295 | 14 | SU:RV_SMOVI→RV_SEND=1295c | LD:RV_VLD→RV_VLD=14c | 1.225 | 1.225 | 1.000 | similar |
| `GeluV2ErfPostKernel` | `GeluV2ErfPostKernel` | 7 | 7 | 5 | 5 | 2 | 2 | 222 | 8 | SU:RV_SMOVI→RV_SEND=222c | EX:RV_PSET→RV_VMULS=8c | 1.618 | 1.618 | 1.000 | similar |
| `GluDeintlvKernel` | `GluDeintlvKernel` | 6 | 6 | 4 | 4 | 4 | 4 | 15 | 15 | ST:RV_VST→RV_VST=15c | ST:RV_VST→RV_VST=15c | 1.183 | 1.184 | 1.001 | similar |
| `GroupNormSwishGradUnalignVfKernel` | `GroupNormSwishGradUnalignVfKernel` | 4 | 4 | 2 | 4 | 1 | 1 | 11 | 8 | EX:RV_PSET→RV_VMULS=11c | EX:RV_PSET→RV_VMULS=8c | 0.329 | 0.956 | 2.906 | VMI hotter |
| `HardtanhGradVfKernel` | `HardtanhGradVfKernel` | 4 | 4 | 4 | 4 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VNOT=6c | EX:RV_PSET→RV_VNOT=6c | 0.970 | 0.970 | 1.000 | similar |
| `IndexStatisticInt32VfKernel` | `IndexStatisticInt32VfKernel` | 6 | 6 | 4 | 4 | 20 | 10 | 4 | 9 | EX:RV_VTRC→RV_CHISTv2=4c | ST:RV_VST→RV_VST=9c | 0.743 | 0.994 | 1.338 | VMI hotter |
| `LogSoftmaxGradArRecomputeKernel` | `LogSoftmaxGradArRecomputeKernel` | 7 | 8 | 5 | 5 | 1 | 2 | 284 | 482 | SU:RV_SMOVI→RV_SEND=284c | SU:RV_SMOVK→RV_SEND=482c | 1.258 | 1.002 | 0.797 | CCE hotter |
| `LogSoftmaxV2ArRecomputeKernel` | `LogSoftmaxV2ArRecomputeKernel` | 6 | 6 | 5 | 5 | 1 | 1 | 135 | 8 | SU:RV_SMOVI→RV_SEND=135c | EX:RV_PSET→RV_VSUB=8c | 1.750 | 1.732 | 0.990 | similar |
| `MaskedGatherKernel` | `MaskedGatherKernel` | 7 | 6 | 5 | 5 | 1 | 1 | 178 | 5 | SU:RV_SMOVI→RV_SEND=178c | EX:RV_VDUPS→RV_VCMP_NE=5c | 1.425 | 1.372 | 0.963 | similar |
| `MergeModeKernel` | `MergeModeKernel` | 5 | 5 | 4 | 4 | 1 | 1 | 254 | 8 | SU:RV_SMOVI→RV_SEND=254c | EX:RV_PSET→RV_VADD=8c | 0.977 | 0.977 | 1.000 | similar |
| `MishGradV2VfKernel` | `MishGradV2VfKernel` | 4 | 4 | 4 | 4 | 1 | 1 | 5 | 5 | EX:RV_PSET→RV_VRELU=5c | EX:RV_PSET→RV_VRELU=5c | 0.977 | 0.977 | 1.000 | similar |
| `MulsBlkKernel` | `MulsBlkKernel` | 2 | 2 | 2 | 3 | 0 | 0 | 53 | 0 | ST:RV_VST→RV_VST=53c | — | — | — | — | — |
| `MulsBrcKernel` | `MulsBrcKernel` | 4 | 6 | 4 | 4 | 1 | 2 | 8 | 27 | EX:RV_PSET→RV_VMUL=8c | EX:RV_PSET→RV_VDUP=27c | 0.956 | 0.942 | 0.985 | similar |
| `NosatCastKernel` | `NosatCastKernel` | 4 | 4 | 4 | 4 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.963 | 0.963 | 1.000 | similar |
| `PReluGradUpdateVfKernel` | `PReluGradUpdateVfKernel` | 5 | 5 | 4 | 5 | 1 | 2 | 315 | 17 | SU:RV_SMOVI→RV_SEND=315c | ST:RV_VST→RV_VST=17c | 1.541 | 1.756 | 1.140 | similar |
| `PackB16ScaleKernel` | `PackB16ScaleKernel` | 4 | 4 | 4 | 4 | 1 | 1 | 6 | 6 | EX:RV_VDUPS→RV_VMUL=6c | EX:RV_VDUPS→RV_VMUL=6c | 0.963 | 0.963 | 1.000 | similar |
| `PackHigherKernel` | `PackHigherKernel` | 5 | 5 | 3 | 3 | 20 | 1 | 10 | 10 | EX:RV_PSET→RV_VPACK=10c | EX:RV_PSET→RV_VPACK=10c | 0.285 | 0.626 | 2.196 | VMI hotter |
| `PackLowerKernel` | `PackLowerKernel` | 2 | 2 | 2 | 3 | 1 | 1 | 8 | 8 | EX:RV_PSET→RV_PUNPACK=8c | EX:RV_PSET→RV_PUNPACK=8c | 0.250 | 0.250 | 1.000 | similar |
| `PartOddKernel` | `PartOddKernel` | 5 | 5 | 5 | 5 | 1 | 1 | 10 | 10 | ST:RV_VST→RV_VST=10c | ST:RV_VST→RV_VST=10c | 1.825 | 1.829 | 1.002 | similar |
| `PartP0Kernel` | `PartP0Kernel` | 5 | 5 | 3 | 3 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_I2I=6c | EX:RV_PSET→RV_VCVT_I2I=6c | 0.850 | 0.850 | 1.000 | similar |
| `PartP1Kernel` | `PartP1Kernel` | 5 | 5 | 3 | 3 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_I2I=6c | EX:RV_PSET→RV_VCVT_I2I=6c | 0.850 | 0.850 | 1.000 | similar |
| `PartP2Kernel` | `PartP2Kernel` | 5 | 5 | 3 | 3 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_I2I=6c | EX:RV_PSET→RV_VCVT_I2I=6c | 0.850 | 0.850 | 1.000 | similar |
| `PartP3Kernel` | `PartP3Kernel` | 5 | 5 | 3 | 3 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_I2I=6c | EX:RV_PSET→RV_VCVT_I2I=6c | 0.850 | 0.850 | 1.000 | similar |
| `PatMaskVfKernel` | `PatMaskVfKernel` | 2 | 2 | 2 | 2 | 0 | 0 | 0 | 0 | — | — | 1.667 | 1.667 | 1.000 | similar |
| `Pool3dFastDivVfKernel` | `Pool3dFastDivVfKernel` | 6 | 6 | 4 | 4 | 1 | 1 | 12 | 12 | ST:RV_VST→RV_VST=12c | ST:RV_VST→RV_VST=12c | 0.658 | 0.658 | 1.000 | similar |
| `QuantMaxVfKernel` | `QuantMaxVfKernel` | 5 | 5 | 3 | 4 | 20 | 3 | 9 | 12 | EX:RV_VCMAX→RV_VCMAX=9c | LD:RV_VLD→RV_VLD=12c | 0.891 | 1.581 | 1.774 | VMI hotter |
| `ReluClipKernel` | `ReluClipKernel` | 5 | 5 | 5 | 5 | 1 | 1 | 131 | 4 | SU:RV_SMOVI→RV_SEND=131c | EX:RV_VDUPS→RV_VMIN=4c | 1.919 | 1.919 | 1.000 | similar |
| `ReverseIndexVfKernel` | `ReverseIndexVfKernel` | 2 | 1 | 3 | 2 | 0 | 0 | 0 | 0 | — | — | 1.000 | 1.000 | 1.000 | similar |
| `RoundAwayKernel` | `RoundAwayKernel` | 4 | 4 | 4 | 4 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.963 | 0.963 | 1.000 | similar |
| `RoundCeilKernel` | `RoundCeilKernel` | 4 | 4 | 4 | 4 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.963 | 0.963 | 1.000 | similar |
| `RoundFloorKernel` | `RoundFloorKernel` | 4 | 4 | 4 | 4 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.963 | 0.963 | 1.000 | similar |
| `RoundOddKernel` | `RoundOddKernel` | 4 | 4 | 4 | 4 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.963 | 0.963 | 1.000 | similar |
| `RoundTruncKernel` | `RoundTruncKernel` | 4 | 4 | 4 | 4 | 1 | 1 | 6 | 6 | EX:RV_PSET→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.963 | 0.963 | 1.000 | similar |
| `RowMaxKernel` | `RowMaxKernel` | 6 | 5 | 3 | 3 | 9 | 9 | 262 | 20 | SU:RV_SMOVI→RV_SEND=262c | ST:RV_VST→RV_VST=20c | 0.832 | 0.829 | 0.996 | similar |
| `RowMinKernel` | `RowMinKernel` | 6 | 5 | 3 | 3 | 9 | 9 | 262 | 20 | SU:RV_SMOVI→RV_SEND=262c | ST:RV_VST→RV_VST=20c | 0.832 | 0.829 | 0.996 | similar |
| `ScalarAxpyKernel` | `ScalarAxpyKernel` | 4 | 4 | 4 | 4 | 1 | 1 | 140 | 8 | SU:RV_SMOVI→RV_SEND=140c | EX:RV_PSET→RV_VMULS=8c | 1.702 | 1.702 | 1.000 | similar |
| `ScalarFillKernel` | `ScalarFillKernel` | 5 | 4 | 4 | 4 | 1 | 1 | 141 | 8 | SU:RV_SMOVI→RV_SEND=141c | EX:RV_PSET→RV_VMULS=8c | 1.715 | 1.702 | 0.992 | similar |
| `ScaleStoreKernel` | `ScaleStoreKernel` | 6 | 6 | 5 | 5 | 1 | 1 | 227 | 7 | SU:RV_SMOVI→RV_SEND=227c | EX:RV_PSET→RV_VCVT_F2F=7c | 1.559 | 1.563 | 1.003 | similar |
| `ScatterNdAddUniqueIdVfKernel` | `ScatterNdAddUniqueIdVfKernel` | 1 | 5 | 2 | 5 | 0 | 1 | 0 | 4 | — | EX:RV_VDUPS→RV_VCMP_GT=4c | — | 1.919 | — | — |
| `SelectGatherKernel` | `SelectGatherKernel` | 7 | 7 | 5 | 5 | 1 | 1 | 177 | 5 | SU:RV_SMOVI→RV_SEND=177c | EX:RV_VDUPS→RV_VCMP_EQ=5c | 1.439 | 1.328 | 0.923 | similar |
| `SigmoidGradKernel` | `SigmoidGradKernel` | 6 | 6 | 4 | 4 | 2 | 1 | 943 | 18 | SU:RV_SMOVI→RV_SEND=943c | ST:RV_VST→RV_VST=18c | 1.291 | 1.201 | 0.930 | similar |
| `SigmoidHalfKernel` | `SigmoidHalfKernel` | 5 | 5 | 4 | 4 | 5 | 2 | 1021 | 15 | SU:RV_SMOVI→RV_SEND=1021c | LD:RV_VLD→RV_VLD=15c | 1.442 | 1.143 | 0.793 | CCE hotter |
| `SiluGradKernel` | `SiluGradKernel` | 6 | 6 | 4 | 4 | 2 | 1 | 943 | 18 | SU:RV_SMOVI→RV_SEND=943c | ST:RV_VST→RV_VST=18c | 1.291 | 1.201 | 0.930 | similar |
| `SoftmaxCrossEntropyWithLogitsSplitRKernel` | `SoftmaxCrossEntropyWithLogitsSplitRKernel` | 7 | 7 | 4 | 4 | 4 | 3 | 565 | 12 | SU:RV_SMOVI→RV_SEND=565c | LD:RV_VLD→RV_VLD=12c | 1.279 | 1.273 | 0.995 | similar |
| `SoftmaxGradKernel` | `SoftmaxGradKernel` | 7 | 7 | 4 | 4 | 4 | 4 | 604 | 16 | SU:RV_SMOVI→RV_SEND=604c | ST:RV_VST→RV_VST=16c | 0.997 | 0.995 | 0.998 | similar |
| `SparseSliceVfKernel` | `SparseSliceVfKernel` | 6 | 5 | 5 | 5 | 1 | 1 | 17 | 4 | LD:RV_VLD→RV_VLD=17c | EX:RV_VDUPS→RV_VCMP_GT=4c | 1.314 | 1.919 | 1.460 | VMI hotter |
| `StoreMxFp8ScaleKernel` | `StoreMxFp8ScaleKernel` | 6 | 6 | 4 | 4 | 20 | 1 | 421 | 6 | SU:RV_SMOVI→RV_SEND=421c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.609 | 1.166 | 1.915 | VMI hotter |
| `StoreOuputDataUnalignKernel` | `StoreOuputDataUnalignKernel` | 4 | 4 | 4 | 4 | 1 | 1 | 132 | 6 | SU:RV_SMOVI→RV_SEND=132c | EX:RV_PSET→RV_VCVT_F2F=6c | 0.963 | 0.963 | 1.000 | similar |
| `SwiGluGradGatherVfKernel` | `SwiGluGradGatherVfKernel` | 4 | 8 | 3 | 3 | 0 | 20 | 12 | 9 | SU:RV_SADD→RV_SADD=12c | SU:RV_SADD→RV_SADD=9c | — | 0.147 | — | — |
| `SwigluGroupQuantMaskNotVfKernel` | `SwigluGroupQuantMaskNotVfKernel` | 5 | 4 | 4 | 5 | 1 | 1 | 4 | 4 | EX:RV_VDUPS→RV_VCMP_GT=4c | EX:RV_VDUPS→RV_VCMP_LE=4c | 1.930 | 1.897 | 0.983 | similar |
| `SwigluMxQuantDintlvB16VfKernel` | `SwigluMxQuantDintlvB16VfKernel` | 6 | 7 | 4 | 5 | 1 | 20 | 8 | 8 | EX:RV_PSET→RV_VMULS=8c | EX:RV_PSET→RV_VMULS=8c | 0.803 | 0.776 | 0.966 | CCE IPC low |
| `SwishGradDagVfKernel` | `SwishGradDagVfKernel` | 5 | 5 | 5 | 5 | 1 | 1 | 11 | 11 | EX:RV_PSET→RV_VMADD=11c | EX:RV_PSET→RV_VMULA=11c | 0.487 | 0.487 | 1.000 | similar |
| `SwishHalfKernel` | `SwishHalfKernel` | 5 | 5 | 4 | 4 | 1 | 2 | 1320 | 14 | SU:RV_SMOVI→RV_SEND=1320c | LD:RV_VLD→RV_VLD=14c | 1.318 | 1.285 | 0.975 | similar |
| `ThresholdGeVfKernel` | `ThresholdGeVfKernel` | 7 | 7 | 5 | 5 | 1 | 1 | 178 | 5 | SU:RV_SMOVI→RV_SEND=178c | EX:RV_VDUPS→RV_VCMP_GE=5c | 1.425 | 1.328 | 0.932 | similar |
| `ThresholdLEVfKernel` | `ThresholdLEVfKernel` | 7 | 7 | 5 | 5 | 1 | 1 | 178 | 5 | SU:RV_SMOVI→RV_SEND=178c | EX:RV_VDUPS→RV_VCMP_LE=5c | 1.425 | 1.328 | 0.932 | similar |
| `ThresholdSelectKernel` | `ThresholdSelectKernel` | 6 | 6 | 6 | 6 | 1 | 1 | 194 | 5 | SU:RV_SMOVI→RV_SEND=194c | EX:RV_VDUPS→RV_VCMP_GT=5c | 1.901 | 1.901 | 1.000 | similar |
| `VFComputeDataMXFP4VfKernel` | `VFComputeDataMXFP4VfKernel` | 6 | 7 | 4 | 4 | 2 | 20 | 9 | 9 | ST:RV_VST→RV_VST=9c | EX:RV_PSET→RV_VMUL=9c | 0.859 | 0.570 | 0.664 | CCE hotter |
| `VFComputeMaxExpMXFP4VfKernel` | `VFComputeMaxExpMXFP4VfKernel` | 6 | 6 | 4 | 3 | 5 | 5 | 20 | 21 | EX:RV_PSET→RV_VEXP=20c | EX:RV_PSET→RV_VEXP=21c | 0.844 | 0.842 | 0.998 | similar |
| `VFProcessGroupIndexLargeVfKernel` | `VFProcessGroupIndexLargeVfKernel` | 7 | 7 | 5 | 5 | 12 | 2 | 9 | 13 | LD:RV_VLD→RV_VLD=9c | ST:RV_VST→RV_VST=13c | 1.217 | 1.122 | 0.922 | similar |
| `VFProcessGroupIndexSmallVfKernel` | `VFProcessGroupIndexSmallVfKernel` | 7 | 6 | 4 | 3 | 4 | 3 | 330 | 20 | SU:RV_SMOVI→RV_SEND=330c | EX:RV_VDUPS→RV_VCADD=20c | 1.021 | 0.977 | 0.957 | similar |
| `VFProcessSwigluGroupQuantVfKernel` | `VFProcessSwigluGroupQuantVfKernel` | 6 | 6 | 4 | 3 | 20 | 20 | 1928 | 5 | SU:RV_SMOVI→RV_SEND=1928c | EX:RV_VDUPS→RV_VMULS=5c | 0.826 | 0.785 | 0.950 | similar |
| `VFProcessSwigluMxFp8InvScaleVfKernel` | `VFProcessSwigluMxFp8InvScaleVfKernel` | 6 | 5 | 4 | 4 | 20 | 10 | 7 | 17 | EX:RV_PSET→RV_VCVT_F2F=7c | LD:RV_VLD→RV_VLD=17c | 0.892 | 1.140 | 1.278 | VMI hotter |
| `VFProcessSwigluVfKernel` | `VFProcessSwigluVfKernel` | 6 | 5 | 4 | 4 | 1 | 1 | 15 | 14 | LD:RV_VLD→RV_VLD=15c | LD:RV_VLD→RV_VLD=14c | 1.269 | 1.267 | 0.998 | similar |
| `VFProcessSwigluVfQuantKernel` | `VFProcessSwigluVfQuantKernel` | 6 | 8 | 4 | 5 | 3 | 6 | 959 | 1034 | SU:RV_SMOVI→RV_SEND=959c | SU:RV_SADDI→RV_SEND=1034c | 1.147 | 1.184 | 1.032 | similar |
| `VFShiftVectorKernel` | `VFShiftVectorKernel` | 6 | 6 | 4 | 4 | 1 | 1 | 366 | 4 | SU:RV_SMOVI→RV_SEND=366c | EX:RV_VDUPS→RV_VMAX=4c | 0.697 | 0.697 | 1.000 | similar |
| `VFSwiGluKernel` | `VFSwiGluKernel` | 7 | 7 | 4 | 4 | 4 | 4 | 12 | 12 | LD:RV_VLD→RV_VLD=12c | LD:RV_VLD→RV_VLD=12c | 1.083 | 1.083 | 1.000 | similar |
| `VFSwiGluQuantKernel` | `VFSwiGluQuantKernel` | 7 | 7 | 4 | 4 | 4 | 4 | 550 | 12 | SU:RV_SMOVI→RV_SEND=550c | LD:RV_VLD→RV_VLD=12c | 1.083 | 1.083 | 1.000 | similar |
| `VecMinPairKernel` | `VecMinPairKernel` | 6 | 6 | 4 | 4 | 6 | 6 | 189 | 7 | SU:RV_SMOVI→RV_SEND=189c | EX:RV_PSET→RV_VMIN=7c | 0.675 | 0.675 | 1.000 | similar |
| `VfSoftmaxExpSubVfKernel` | `VfSoftmaxExpSubVfKernel` | 6 | 6 | 5 | 5 | 1 | 1 | 232 | 19 | SU:RV_SMOVI→RV_SEND=232c | EX:RV_PSET→RV_VEXPDIF=19c | 0.474 | 0.474 | 1.000 | similar |
| `Vldsx2Vstsx2Kernel` | `Vldsx2Vstsx2Kernel` | 4 | 6 | 3 | 4 | 20 | 2 | 11 | 11 | EX:RV_PSET→RV_VINTLV=11c | EX:RV_PSET→RV_VDINTLV=11c | 0.375 | 0.481 | 1.283 | VMI hotter |
| `VmulscvtKernel` | `VmulscvtKernel` | 4 | 4 | 4 | 4 | 1 | 1 | 7 | 130 | EX:RV_PSET→RV_VMULSCVT=7c | SU:RV_SMOVK→RV_SEND=130c | 0.956 | 0.949 | 0.993 | similar |
| `WeightQuantBmmV2BlockStoreVfKernel` | `WeightQuantBmmV2BlockStoreVfKernel` | 2 | 2 | 3 | 3 | 0 | 0 | 0 | 0 | — | — | — | — | — | — |
| `confusionSoftmaxGradArKernel` | `confusionSoftmaxGradArKernel` | 5 | 7 | 4 | 4 | 2 | 5 | 738 | 21 | SU:RV_SMOVI→RV_SEND=738c | ST:RV_VST→RV_VST=21c | 1.142 | 1.016 | 0.890 | similar |
| `intWiden2Kernel` | `intWiden2Kernel` | 4 | 6 | 3 | 4 | 1 | 2 | 10 | 11 | EX:RV_PSET→RV_VSUNPACK=10c | ST:RV_VST→RV_VST=11c | 0.970 | 0.853 | 0.879 | similar |
| `intWidenKernel` | `intWidenKernel` | 5 | 5 | 3 | 4 | 20 | 1 | 10 | 6 | EX:RV_PSET→RV_VSUNPACK=10c | EX:RV_PSET→RV_VCVT_I2I=6c | 0.295 | 0.872 | 2.956 | VMI hotter |
| `narrowIntKernel` | `narrowIntKernel` | 7 | 6 | 4 | 5 | 3 | 2 | 8 | 13 | ST:RV_VST→RV_VST=8c | ST:RV_VST→RV_VST=13c | 0.848 | 1.346 | 1.587 | VMI hotter |
| `quantKernel` | `quantKernel` | 6 | 5 | 4 | 4 | 2 | 1 | 9 | 9 | LD:RV_VLD→RV_VLD=9c | ST:RV_VST→RV_VST=9c | 1.302 | 1.627 | 1.250 | VMI hotter |
| `rotaryKernel` | `rotaryKernel` | 7 | 5 | 4 | 4 | 3 | 1 | 13 | 10 | LD:RV_VLDI→RV_VLD=13c | LD:RV_VLD→RV_VLD=10c | 1.176 | 1.801 | 1.531 | VMI hotter |
| `splitCastKernel` | `splitCastKernel` | 7 | 5 | 4 | 4 | 2 | 1 | 11 | 6 | LD:RV_VLD→RV_VLD=11c | EX:RV_PSET→RV_VCVT_F2F=6c | 1.195 | 1.546 | 1.294 | VMI hotter |
| `swigluIntlvKernel` | `swigluIntlvKernel` | 5 | 5 | 5 | 5 | 1 | 1 | 6 | 7 | EX:RV_PSET→RV_VCVT_F2F=6c | EX:RV_PSET→RV_VCVT_F2F=7c | 1.642 | 1.605 | 0.977 | similar |

**Diagnostic:** `verdict=CCE hotter` + high `max_stall` ⇒ CCE has long dependency chains (investigate `top stall`). 
`verdict=VMI hotter` + low `RVEC dual` on CCE ⇒ CCE can't dual-issue (sequential PSET→compute chains).

## 2. Notable outliers & long-latency instruction inventory

### 2a. Outliers (CCE side, sorted by vf_real / EX count)

| CCE kernel | EX | SU | LD | ST | vf_real | IPC | EX-IPC | note |
|---|---|---|---|---|---|---|---|---|
| `VFProcessSwigluMxFp8InvScaleVfKernel` | 2050 | 1 | 256 | 257 | 2345 | 1.110 | 0.892 | very high latency |
| `VFProcessSwigluGroupQuantVfKernel` | 1667 | 2 | 256 | 129 | 2066 | 1.008 | 0.826 | very high latency |
| `ConfusionSoftmaxGradArV2Kernel` | 1281 | 1 | 256 | 769 | 1911 | 1.231 | 0.688 | very high latency |
| `SwiGluGradGatherVfKernel` | 1 | 259 | 257 | 257 | 1877 | 0.419 | — | very high latency |
| `quantKernel` | 2306 | 1 | 256 | 257 | 1820 | 1.582 | 1.302 | very high latency |
| `rotaryKernel` | 2049 | 1 | 512 | 257 | 1795 | 1.603 | 1.176 | very high latency |

### 2b. Long-latency instruction inventory (which opcodes stall most, all cases)

Aggregated `to_name` of all RVEC stalls across CCE + VMI — the instructions that wait longest on a dependency.

| instruction | unit | stall occurrences |
|---|---|---|
| `RV_VST` | RVECST | 407 |
| `RV_VLD` | RVECLD | 401 |
| `RV_VMULS` | RVECEX | 132 |
| `RV_VCVT_F2I` | RVECEX | 80 |
| `RV_VCVT_F2F` | RVECEX | 79 |
| `RV_VMUL` | RVECEX | 79 |
| `RV_SADD` | RVECSU | 60 |
| `RV_SEND` | RVECSU | 54 |
| `RV_VCMAX` | RVECEX | 54 |
| `RV_VEXP` | RVECEX | 53 |
| `RV_VDIV` | RVECEX | 45 |
| `RV_VSHR` | RVECEX | 40 |
| `RV_VSELR` | RVECEX | 40 |
| `RV_VDUP` | RVECEX | 40 |
| `RV_VINTLV` | RVECEX | 32 |

