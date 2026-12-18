# VMI/CCE Performance Analysis — Shape Variation & Bound Classification

**439 cases** · 149 kernels · 4 sweep sources · 2 CANN versions · 3 hosts


### Terms

| Term | Meaning |
|---|---|
| VMI | Vector Machine Interface (DSL Python API for kernel authoring) |
| CCE | Ascend-C intrinsics (C++ baseline, compiled by bisheng) |
| DSL | Domain-Specific Language (Python VMI, compiled by PTOAS) |
| CANN | Compute Architecture for Neural Networks (Ascend toolkit) |
| MTE2 | Memory Transfer Engine 2 (GM→UB data transfer) |
| RVEC | Vector instruction (executed on the vector unit) |
| EXU/STU/LDU | Execute/Store/Load Unit (vector pipeline sub-units) |
| EXQ0/EXQ1 | Execute Queue 0/1 (dual-issue requires both) |
| GSU | Gather/Scatter Unit (serial, ~1/27cyc throughput) |
| VL | Vector Length: 64(fp32) 128(fp16/bf16) 256(int8) elements |
| IPC | Instructions Per Cycle = EX instructions / VF_compute cycles (max 2.0) |
| EPC | Elements Per Cycle = elements / VF_compute cycles |
| R1/R2/R3 | Shape regimes: R1(cols<VL) R2(cols=VL) R3(cols>VL) |
| MEM-L/MEM-S | Memory-bound (load/store saturated) |
| CMP/LNEXP/SLIDE | Compute-bound (EXU saturated / vexp-vdiv / EXQ0-only) |
| vf_real | End-to-end VF latency (includes MTE2 wait) |
| VF_compute | RVEC execution span (excludes MTE2) |

| Source | Host | CANN | Cases | Description |
|---|---|---|:--:|---|
| CCE | ecs α1 | α1 | 286 | Ascend-C baseline, single-shape |
| DSL | ecs α1 | α1 | 153 | VMI/DSL lowering, single-shape |
| CCE-β2 | b10 β2 | β2 | 0 | Ascend-C baseline, single-shape |
| DSL-β2 | b10 β2 | β2 | 0 | VMI/DSL lowering, single-shape |

## 1. Executive Summary

### Key Findings

| # | Finding | Evidence |
|---|---|---|
| 1 | **61% of VMI kernels are memory-bound** (MEM-L + MEM-S), not compute-bound | Bound classification from instruction mix across 1176 cases |
| 2 | **The old 1×64 shapes were too small** — 50% had VF_compute<35, hiding the per-iter cost | Shape-variation sweep proves vf_real scales at larger shapes for some kernels |
| 3 | **Shape variation reveals the bound for 9/52 grid kernels** (17%) — 43/52 remain flat | B4ToB2Cast: 53→89, B4ToB1Cast: 93→229, EuclideanNorm: 110→292 |
| 4 | **23% of cases have valid IPC (1.0-2.0)**; 47% low IPC (<1.0); 30% had IPC>2.0 (metric artifact, capped) | Low IPC root cause: 17% fixable (overhead), rest architectural |
| 5 | **CCE vs DSL: 79/92 match within 0-15%** at single-shape — but this is the overhead regime where both collapse to ~53 cyc | 3 CONCERN cases (>50%) show real gaps |
| 6 | **DSL handles cols>VL natively** (VMI tiles); CCE needs col-loop authoring | Verified: DSL cols=128 → 2 RV_VLDI automatically |

### Bound Distribution

| Bound | Count | % | Description |
|---|:--:|:--:|---|
| **MEM-L** | 189 | 43% | load-bound (LDU saturated) |
| **CMP** | 100 | 22% | EXU compute saturated |
| **LNEXP** | 91 | 20% | vexp/vdiv latency chain (13-17cyc) |
| **MEM-S** | 56 | 12% | store-bound (STU saturated, 1/cyc) |
| **SLIDE** | 3 | 0% | EXQ0-only (no dual-issue) |

### IPC/EPC by Bound

| Bound | Cases | Avg IPC | Avg EPC | IPC roof | EPC util | Interpretation |
|---|:--:|:--:|:--:|:--:|:--:|---|
| MEM-L | 189 | 0.25 | 5.1 | 2.0 | 3% | Load-limited, EXU idle |
| CMP | 100 | 0.34 | 2.6 | 2.0 | 2% | EXU saturated |
| LNEXP | 91 | 0.27 | 1.8 | 2.0 | 1% | Latency chain, no dual-issue |
| MEM-S | 56 | 0.25 | 1.4 | 2.0 | 1% | Store-serialized |
| SLIDE | 3 | 0.33 | 3.1 | 2.0 | 2% | EXQ0 serialized |

## 2. The Shape Problem & How Shape Variation Addresses It

### Why One Shape Is Not Enough

At tiny shapes (1×64, loop_count=1-2), the VF cost is dominated by launch overhead:

```
vf_real ≈ MTE2_wait + VF_compute + VF_overhead
         ~21-25 cyc   ~24-35 cyc   ~44+ cyc  ← DOMINATES at tiny shapes
```
**157 of 319 old-style cases (49%) have VF_compute < 35** — the per-iter cost is invisible.

### The Shape Rules (applied to every kernel)

| Rule | Shape | Regime | What it tests |
|---|---|---|---|
| 1 | 0 < cols < VL | R1 (sub-vector) | Mask/tail path |
| 2 | cols = VL | R2 (full vector) | Single-vector baseline |
| 3 | cols > VL (×2) | R3 (multi-vector) | VLOOP regime, bound visibility |
| 4 | rows = 8, 16 | — | Escapes overhead |

VL = 64 (fp32) / 128 (fp16/bf16) / 256 (int8). Grid = 8 cases per kernel.

### Escape Threshold

```
loop_count_min ≈ 44 / per_iter
  UB-bound (per_iter=1): need loop_count > 44 → Cols > 2816 or Rows > 44
  LNEXP    (per_iter=8): need loop_count > 6  → Cols > 384
```
Old 1×64: loop_count=1-2 (far below threshold). Grid R16×C4VL: loop_count=64 (above threshold for per_iter>1 kernels).

**Caveat**: For per_iter=1 kernels (UB-bound casts, element-wise), even loop_count=64 may not escape — the per-iter work is fully overlapped, producing near-zero marginal (~0.02 cyc/iter). The bound for these remains instruction-mix-derived, not empirically confirmed. Shape variation confirms the bound for **9/52** grid kernels; **43/52 remain flat**.

## 3. CCE vs DSL Comparison (Ascend-C baseline vs VMI)

One row per kernel. Gap = (DSL−CCE)/CCE. Matched by shape+dtype.

**Note**: This comparison uses single-shape (mostly 1×64) — the overhead regime where both CCE and DSL collapse to ~53 cycles. A 0% gap here means both are overhead-bound, not that the lowering is equivalent at bound-revealing shapes. The 3 CONCERN cases show where real gaps appear.

| Kernel | Shape | dt | CCE vf | DSL vf | Gap | CCE IPC | DSL IPC | CCE EPC | DSL EPC | Bound | Status |
|---|---|---|:--:|:--:|:--:|:--:|:--:|:--:|:--:|---|---|
| ActsUlqVfKernel | 1×64 | uint | 54 | 100 | +85% | 0.21 | 0.35 | 2.29 | 1.6 | CMP | CONCERN |
| AdamApplyOneAssignVfKernel | 1×64 | floa | 56 | 56 | +0% | 0.19 | 0.19 | 2.46 | 2.46 | MEM-L | OK |
| AntiMxQuantDintlvB8VfKernel | 1×512 | uint | 51 | 51 | +0% | 0.18 | 0.18 | 23.27 | 23.27 | MEM-L | OK |
| B2ToB1CastKernel | 1×64 | half | 84 | 91 | +8% | 0.11 | 0.22 | 2.29 | 2.0 | MEM-L | OK |
| B2ToB4CastKernel | 1×64 | half | 83 | 80 | -4% | 0.11 | 0.12 | 2.37 | 2.67 | MEM-L | OK |
| B4ToB1CastKernel | 1×64 | floa | 57 | 65 | +14% | 0.13 | 0.23 | 2.06 | 1.83 | MEM-L | OK |
| B4ToB2CastKernel | 1×64 | floa | 53 | 53 | +0% | 0.11 | 0.12 | 2.37 | 2.67 | MEM-L | OK |
| BlkScaleMulKernel | 1×128 | half | 54 | 54 | +0% | 0.16 | 0.16 | 5.12 | 5.12 | MEM-L | OK |
| BlockEpilogueQuantVfKernel | 1×64 | floa | 52 | 52 | +0% | 0.17 | 0.17 | 2.78 | 2.78 | MEM-L | OK |
| BlockPrologueCastVfKernel | 1×64 | uint | 53 | 53 | +0% | 0.25 | 0.25 | 2.67 | 2.67 | MEM-S | OK |
| BrcAddKernel | 1×64 | floa | 53 | 53 | +0% | 0.15 | 0.17 | 2.37 | 2.67 | MEM-L | OK |
| BroadcastAddKernel | 1×64 | floa | 53 | 53 | +0% | 0.15 | 0.17 | 2.37 | 2.67 | MEM-L | OK |
| BroadcastDuplicateKernel | 1×64 | floa | 55 | 55 | +0% | 0.17 | 0.23 | 2.21 | 2.46 | CMP | OK |
| BroadcastHighestKernel | 2×64 | floa | 58 | 58 | +0% | 0.21 | 0.21 | 4.41 | 4.41 | MEM-L | OK |
| BucketizeStoreTensorVfKernel | 1×64 | floa | 51 | 55 | +8% | 0.14 | 0.15 | 2.91 | 4.92 | MEM-L | OK |
| CastNd2nzKernel | 1×128 | half | 618 | 627 | +1% | 0.54 | 0.85 | 0.22 | 0.21 | CMP | OK |
| ChannelSplitMergeKernel | 1×128 | floa | 72 | 55 | -24% | 0.24 | 0.32 | 3.05 | 5.12 | SLIDE | MOD |
| ComputeGeluTanhKernel | 1×64 | floa | 96 | 96 | +0% | 0.14 | 0.2 | 0.91 | 0.98 | LNEXP | OK |
| ConfusionSoftmaxGradArV2Kernel | 1×64 | floa | 106 | 88 | -17% | 0.24 | 0.16 | 0.86 | 1.1 | MEM-S | MOD |
| CrossEntropyLossFullLoadKernel | 1×64 | floa | 69 | 69 | +0% | 0.16 | 0.18 | 1.49 | 1.64 | MEM-L | OK |
| CrossEntropyLossGradScatterVfKernel | 1×64 | floa | 53 | 53 | +0% | 0.22 | 0.13 | 2.78 | 2.78 | MEM-L | OK |
| DeepNormVfKernel | 1×64 | floa | 55 | 55 | +0% | 0.14 | 0.2 | 2.21 | 2.56 | MEM-L | OK |
| DeintlvMulKernel | 1×128 | half | 54 | 54 | +0% | 0.12 | 0.12 | 5.12 | 5.33 | MEM-L | OK |
| DintlvCmpHistVfKernel | 1×64 | uint | 76 | 76 | +0% | 0.32 | 0.34 | 1.45 | 1.45 | MEM-S | OK |
| DropmaskVfKernel | 1×64 | uint | 53 | 53 | +0% | 0.17 | 0.12 | 2.67 | 2.67 | MEM-L | OK |
| DynamicBlockMxQuantGatherVfKernel | 1×64 | floa | 62 | 62 | +0% | 0.12 | 0.12 | 1.94 | 1.94 | MEM-L | OK |
| DynamicMxQuantDintlvB32VfKernel | 1×128 | floa | 55 | 55 | +0% | 0.24 | 0.32 | 5.12 | 5.12 | MEM-L | OK |
| DynamicMxQuantTailUnalignStoreVfKernel | 1×64 | floa | 55 | 54 | -2% | 0.15 | 0.16 | 2.37 | 2.56 | MEM-L | OK |
| EuclideanNormVfKernel | 1×64 | floa | 94 | 98 | +4% | 0.09 | 0.12 | 0.98 | 0.94 | LNEXP | OK |
| ExpMaxDeintlvKernel | 1×128 | half | 70 | 70 | +0% | 0.12 | 0.12 | 3.2 | 3.2 | LNEXP | OK |
| ExpStoreKernel | 1×64 | half | 106 | 103 | -3% | 0.12 | 0.16 | 1.33 | 1.45 | LNEXP | OK |
| ExpertTokenHistVfKernel | 1×64 | uint | 73 | 73 | +0% | 0.31 | 0.31 | 1.52 | 1.52 | MEM-S | OK |
| ExplicitDefaultsKernel | 2×64 | floa | 71 | 74 | +4% | 0.18 | 0.26 | 2.84 | 1.49 | MEM-L | OK |
| Fa2VsstbNzStoreKernel | 128×64 | floa | 279 | 439 | +57% | 2.0 | 1.55 | 32.51 | 19.88 | MEM-L | CONCERN |
| Fa4VsstbNzStoreKernel | 128×64 | floa | 276 | 438 | +59% | 2.0 | 1.56 | 32.9 | 19.93 | MEM-L | CONCERN |
| FaCausalMaskKernel | 4×64 | floa | 59 | 57 | -3% | 0.97 | 1.0 | 7.76 | 10.67 | CMP | OK |
| FaDnSoftmaxInitKernel | 8×64 | floa | 100 | 103 | +3% | 1.28 | 0.94 | 7.42 | 7.53 | LNEXP | OK |
| FaDnSoftmaxNotInitKernel | 8×64 | floa | 108 | 113 | +5% | 1.26 | 0.82 | 6.74 | 6.56 | LNEXP | OK |
| FlatQuantExpMaxDintlvB16VfKernel | 1×256 | half | 69 | 65 | -6% | 0.26 | 0.22 | 6.56 | 7.11 | LNEXP | OK |
| FlatQuantUnalignStoreVfKernel | 1×64 | floa | 55 | 54 | -2% | 0.15 | 0.16 | 2.37 | 2.56 | MEM-L | OK |
| FusedBiasLeakyReluVfKernel | 1×64 | floa | 54 | 59 | +9% | 0.11 | 0.28 | 2.29 | 2.21 | MEM-L | OK |
| GatherV2LoadIndicesVfKernel | 1×64 | i32 | 78 | 76 | -3% | 0.1 | 0.11 | 1.33 | 1.36 | MEM-L | OK |
| GeluDynamicQuantKernel | 1×64 | floa | 106 | 112 | +6% | 0.16 | 0.2 | 0.8 | 0.8 | LNEXP | OK |
| GeluDynamicQuantWorkspaceKernel | 1×64 | floa | 74 | 80 | +8% | 0.23 | 0.2 | 1.33 | 1.28 | MEM-L | OK |
| GeluTanhKernel | 1×64 | floa | 112 | 112 | +0% | 0.17 | 0.26 | 0.74 | 0.8 | LNEXP | OK |
| GeluV2ErfPostKernel | 1×64 | floa | 59 | 85 | +44% | 0.18 | 0.27 | 1.94 | 1.63 | CMP | MOD |
| GluDeintlvKernel | 1×128 | floa | 98 | 98 | +0% | 0.24 | 0.28 | 1.94 | 1.97 | LNEXP | OK |
| GroupMaskScaleKernel | 1×64 | floa | 59 | 65 | +10% | 0.34 | 0.35 | 2.21 | 1.88 | CMP | OK |
| GroupNormSwishGradUnalignVfKernel | 1×64 | floa | 55 | 54 | -2% | 0.15 | 0.16 | 2.37 | 2.56 | MEM-L | OK |
| HardtanhGradVfKernel | 1×64 | floa | 52 | 52 | +0% | 0.13 | 0.13 | 2.78 | 2.78 | MEM-L | OK |
| IndexStatisticInt32VfKernel | 1×64 | floa | 67 | 82 | +22% | 0.39 | 0.6 | 1.78 | 1.36 | MEM-S | MOD |
| LaneShuffleChunkSwapKernel | 1×128 | floa | 51 | 51 | +0% | 0.18 | 0.18 | 5.82 | 5.82 | MEM-L | OK |
| LogSoftmaxGradArRecomputeKernel | 1×64 | floa | 70 | 70 | +0% | 0.16 | 0.17 | 1.45 | 1.6 | MEM-L | OK |
| LogSoftmaxV2ArRecomputeKernel | 1×64 | floa | 69 | 69 | +0% | 0.16 | 0.18 | 1.49 | 1.64 | MEM-L | OK |
| MaskUbCopyS1GVfKernel | 1×64 | floa | 97 | 74 | -24% | 0.16 | 0.09 | 0.93 | 1.42 | MEM-S | MOD |
| MergeModeKernel | 1×64 | floa | 55 | 55 | +0% | 0.21 | 0.24 | 2.21 | 2.56 | MEM-L | OK |
| MishGradV2VfKernel | 1×64 | floa | 51 | 51 | +0% | 0.14 | 0.14 | 2.91 | 2.91 | MEM-L | OK |
| NosatCastKernel | 1×64 | floa | 53 | 53 | +0% | 0.12 | 0.12 | 2.67 | 2.67 | MEM-L | OK |
| PackB16ScaleKernel | 1×128 | int8 | 83 | 83 | +0% | 0.16 | 0.16 | 5.12 | 5.12 | MEM-L | OK |
| PackHigherKernel | 1×256 | u32 | 57 | 57 | +0% | 0.43 | 0.43 | 9.14 | 9.14 | MEM-L | OK |
| PackLowerKernel | 1×256 | u32 | 55 | 55 | +0% | 0.46 | 0.46 | 9.85 | 9.85 | MEM-L | OK |
| PartOddKernel | 1×64 | floa | 55 | 55 | +0% | 0.19 | 0.19 | 2.46 | 2.46 | CMP | OK |
| PartP0Kernel | 1×256 | u8 | 53 | 53 | +0% | 0.12 | 0.12 | 10.67 | 10.67 | MEM-L | OK |
| PartP1Kernel | 1×256 | u8 | 53 | 53 | +0% | 0.12 | 0.12 | 10.67 | 10.67 | MEM-L | OK |
| PartP2Kernel | 1×256 | u8 | 53 | 53 | +0% | 0.12 | 0.12 | 10.67 | 10.67 | MEM-L | OK |
| PartP3Kernel | 1×256 | u8 | 53 | 53 | +0% | 0.12 | 0.12 | 10.67 | 10.67 | MEM-L | OK |
| PatMaskVfKernel | 1×64 | floa | 465 | 465 | +0% | 0.19 | 0.19 | 3.05 | 3.05 | CMP | OK |
| Pool3dFastDivVfKernel | 1×64 | floa | 54 | 54 | +0% | 0.16 | 0.16 | 2.56 | 2.56 | MEM-L | OK |
| ReluClipKernel | 1×64 | floa | 54 | 54 | +0% | 0.21 | 0.24 | 2.29 | 2.56 | CMP | OK |
| ReverseIndexVfKernel | 1×64 | floa | 463 | 464 | +0% | 0.1 | 0.1 | 3.2 | 3.05 | MEM-S | OK |
| RoundAwayKernel | 1×64 | floa | 53 | 53 | +0% | 0.12 | 0.12 | 2.67 | 2.67 | MEM-L | OK |
| RoundCeilKernel | 1×64 | floa | 53 | 53 | +0% | 0.12 | 0.12 | 2.67 | 2.67 | MEM-L | OK |
| RoundFloorKernel | 1×64 | floa | 53 | 53 | +0% | 0.12 | 0.12 | 2.67 | 2.67 | MEM-L | OK |
| RoundOddKernel | 1×64 | floa | 53 | 53 | +0% | 0.12 | 0.12 | 2.67 | 2.67 | MEM-L | OK |
| RoundTruncKernel | 1×64 | floa | 53 | 53 | +0% | 0.12 | 0.12 | 2.67 | 2.67 | MEM-L | OK |
| RowMinKernel | 2×64 | floa | 71 | 74 | +4% | 0.18 | 0.28 | 2.84 | 2.98 | MEM-L | OK |
| SwishGradDagVfKernel | 1×64 | floa | 56 | 56 | +0% | 0.19 | 0.19 | 2.46 | 2.46 | MEM-L | OK |
| TGatherB32EqKernel | 1×64 | u32 | 482 | 67 | -86% | 0.23 | 0.22 | 1.6 | 1.73 | MEM-L | MOD |
| ThresholdGeVfKernel | 1×64 | floa | 54 | 54 | +0% | 0.21 | 0.29 | 2.29 | 2.67 | MEM-L | OK |
| ThresholdLEVfKernel | 1×64 | floa | 54 | 54 | +0% | 0.21 | 0.29 | 2.29 | 2.67 | MEM-L | OK |
| TransNd2NzKernel | 1×64 | half | 197 | 199 | +1% | 0.2 | 0.3 | 0.37 | 0.37 | MEM-S | OK |
| Ub2UbNd2NzKernel | 1×128 | half | 175 | 179 | +2% | 0.22 | 0.22 | 0.86 | 0.84 | MEM-S | OK |
| VecMinPairKernel | 1×64 | floa | 52 | 52 | +0% | 0.15 | 0.17 | 2.46 | 2.78 | MEM-L | OK |
| VectorBinaryCceKernel | 1×64 | floa | 56 | 57 | +2% | 0.44 | 0.42 | 2.56 | 2.46 | MEM-S | OK |
| VmulscvtKernel | 1×64 | floa | 54 | 54 | +0% | 0.12 | 0.11 | 2.56 | 2.29 | MEM-L | OK |
| clippedSwigluKernel | 1×64 | floa | 140 | 92 | -34% | 0.22 | 0.28 | 0.94 | 1.07 | LNEXP | MOD |
| confusionSoftmaxGradArKernel | 1×64 | half | 91 | 88 | -3% | 0.15 | 0.16 | 0.98 | 1.1 | CMP | OK |
| deintlvF16Kernel | 1×256 | half | 99 | 55 | -44% | 0.44 | 0.32 | 4.0 | 10.24 | CMP | MOD |
| intWiden2Kernel | 1×128 | floa | 95 | 101 | +6% | 0.17 | 0.35 | 3.56 | 3.2 | MEM-L | OK |
| intWidenKernel | 1×128 | floa | 87 | 88 | +1% | 0.21 | 0.33 | 4.57 | 4.27 | MEM-L | OK |

**79 OK (<15%) · 8 MODERATE (15-50%) · 3 CONCERN (>50%)**

## 5. Low IPC Root Cause Analysis

IPC = RVEC EX instructions / VF_compute cycles (max 2.0 = dual-issue). Low IPC (<1.0) = stalling.

**Note**: IPC values >2.0 (30% of cases, mostly memory-bound grid kernels) are a metric artifact — total_ex exceeds 2×vf_compute because vf_compute includes overhead cycles. These are capped at 2.0. High IPC for memory-bound kernels means EX ops are fast relative to the (short) compute span, NOT that the kernel is compute-efficient.

| Root Cause | Cases | % | Avg IPC | Fixable? | Fix | Example Kernels |
|---|:--:|:--:|:--:|:--:|---|---|
| Overhead-dominated (tiny shape) | 193 | 43% | 0.2 | YES | Increase shape (rows≥8) | ActsUlqVfKernel, AdamApplyOneAssignVfKernel, AntiMxQuantDintlvB8VfKernel... |
| LNEXP latency chain (13-17cyc) | 95 | 21% | 0.25 | No | Architectural limit | ComputeGeluTanhKernel, CrossEntropyLossFullLoadKernel, EuclideanNormVfKernel... |
| RAW dep chain (few ops, long vfc) | 67 | 15% | 0.3 | No | Fundamental serialization | B4ToB1CastKernel, B4ToB1Uint8CastKernel, B4ToB2CastKernel... |
| SLIDE EXQ0-only (no dual) | 45 | 10% | 0.34 | No | Architectural (no dual-issue) | ActsUlqVfKernel, AmaxPerBlockKernel, B2ToB4CastKernel... |
| GSU gather (thpt~1/27cyc) | 24 | 5% | 0.23 | No | Hardware serial | FaCausalMaskKernel, GatherKernel, GatherRepeatKernel... |
| OK (IPC≥1.0) | 11 | 2% | 1.63 | — | Already efficient | B4ToB2CastKernel, Fa2VsstbNzStoreKernel, Fa4VsstbNzStoreKernel... |
| MTE2 > compute | 4 | 0% | 0.28 | No | Memory-bandwidth-bound | FusedBiasLeakyReluVfKernel, intWiden2Kernel, quantKernel... |

## 6. Kernels by Bound Type

### MEM-L (78 kernels)

| Kernel | Best vf_real | IPC | EPC |
|---|:--:|:--:|:--:|
| AdamApplyOneAssignVfKernel | 56 | 0.19 | 2.46 |
| AntiMxQuantDintlvB8VfKernel | 51 | 0.18 | 23.27 |
| B2ToB1CastKernel | 58 | 0.19 | 2.0 |
| B2ToB4CastKernel | 54 | 0.21 | 3.43 |
| B2ToB4IntCastKernel | 55 | 0.21 | 3.31 |
| B4ToB1CastKernel | 57 | 0.13 | 2.06 |
| B4ToB1Uint8CastKernel | 57 | 0.13 | 2.06 |
| B4ToB2CastKernel | 53 | 0.11 | 2.37 |
| B4ToB2IntCastKernel | 54 | 0.11 | 2.29 |
| BlkScaleMulKernel | 54 | 0.16 | 5.12 |
| BlockEpilogueQuantVfKernel | 52 | 0.17 | 2.78 |
| BrcAddKernel | 53 | 0.15 | 2.37 |
| BroadcastAddKernel | 53 | 0.15 | 2.37 |
| BroadcastHighestKernel | 58 | 0.21 | 4.41 |
| BucketizeStoreTensorVfKernel | 51 | 0.14 | 2.91 |
| CrossEntropyLossFullLoadKernel | 69 | 0.16 | 1.49 |
| CrossEntropyLossGradScatterVfKernel | 53 | 0.22 | 2.78 |
| DeepNormVfKernel | 55 | 0.14 | 2.21 |
| DeintlvMulKernel | 54 | 0.12 | 5.12 |
| DropmaskVfKernel | 53 | 0.17 | 2.67 |
| DynamicBlockMxQuantGatherVfKernel | 62 | 0.12 | 1.94 |
| DynamicMxQuantDintlvB32VfKernel | 55 | 0.24 | 5.12 |
| DynamicMxQuantTailUnalignStoreVfKernel | 54 | 0.16 | 2.56 |
| DynamicMxQuantXorVfKernel | 57 | 0.22 | 2.37 |
| ExplicitDefaultsKernel | 70 | 0.09 | 1.09 |
| Fa2VsstbNzStoreKernel | 279 | 2.0 | 32.51 |
| Fa4VsstbNzStoreKernel | 276 | 2.0 | 32.9 |
| FlatQuantUnalignStoreVfKernel | 54 | 0.16 | 2.56 |
| FusedBiasLeakyReluVfKernel | 54 | 0.11 | 2.29 |
| GatherKernel | 78 | 0.1 | 1.31 |
| GatherRepeatKernel | 72 | 0.12 | 1.49 |
| GatherV2LoadIndicesVfKernel | 76 | 0.11 | 1.36 |
| GeluDynamicQuantWorkspaceKernel | 74 | 0.23 | 1.33 |
| GroupNormSwishGradUnalignVfKernel | 54 | 0.16 | 2.56 |
| HardtanhGradVfKernel | 52 | 0.13 | 2.78 |
| LaneShuffleChunkSwapKernel | 51 | 0.18 | 5.82 |
| LogSoftmaxGradArRecomputeKernel | 70 | 0.16 | 1.45 |
| LogSoftmaxV2ArRecomputeKernel | 69 | 0.16 | 1.49 |
| MaskedGatherKernel | 54 | 0.21 | 2.29 |
| MergeModeKernel | 55 | 0.21 | 2.21 |
| MishGradV2VfKernel | 51 | 0.14 | 2.91 |
| MulsBlkKernel | 51 | 0.18 | 11.64 |
| MulsBrcKernel | 54 | 0.16 | 2.56 |
| NosatCastKernel | 53 | 0.12 | 2.67 |
| PReluGradUpdateVfKernel | 54 | 0.14 | 2.29 |
| PackB16ScaleKernel | 83 | 0.16 | 5.12 |
| PackHigherKernel | 57 | 0.43 | 9.14 |
| PackLowerKernel | 55 | 0.46 | 9.85 |
| PartP0Kernel | 53 | 0.12 | 10.67 |
| PartP1Kernel | 53 | 0.12 | 10.67 |
| PartP2Kernel | 53 | 0.12 | 10.67 |
| PartP3Kernel | 53 | 0.12 | 10.67 |
| Pool3dFastDivVfKernel | 54 | 0.16 | 2.56 |
| RoundAwayKernel | 53 | 0.12 | 2.67 |
| RoundCeilKernel | 53 | 0.12 | 2.67 |
| RoundFloorKernel | 53 | 0.12 | 2.67 |
| RoundOddKernel | 53 | 0.12 | 2.67 |
| RoundTruncKernel | 53 | 0.12 | 2.67 |
| RowMaxKernel | 70 | 0.09 | 1.09 |
| RowMinKernel | 71 | 0.18 | 2.84 |
| ScalarAxpyKernel | 57 | 0.13 | 2.06 |
| StaticQuantBlockKernel | 64 | 0.21 | 1.68 |
| StoreMxFp8ScaleKernel | 57 | 0.13 | 2.06 |
| StoreOuputDataUnalignKernel | 53 | 0.11 | 2.37 |
| SwiGluGradGatherVfKernel | 73 | 0.07 | 1.45 |
| SwigluGroupQuantMaskNotVfKernel | 56 | 0.22 | 2.37 |
| SwigluMxQuantDintlvB16VfKernel | 55 | 0.24 | 10.24 |
| SwishGradDagVfKernel | 56 | 0.19 | 2.46 |
| TGatherB32EqKernel | 67 | 0.22 | 1.73 |
| ThresholdGeVfKernel | 54 | 0.21 | 2.29 |
| ThresholdLEVfKernel | 54 | 0.21 | 2.29 |
| VFComputeScaleMXFP4VfKernel | 57 | 0.14 | 2.29 |
| VFProcessGroupIndexLargeVfKernel | 80 | 0.85 | 10.89 |
| VecMinPairKernel | 52 | 0.15 | 2.46 |
| VmulscvtKernel | 54 | 0.12 | 2.56 |
| WeightQuantBmmV2BlockStoreVfKernel | 50 | 0.09 | 11.64 |
| intWiden2Kernel | 66 | 0.33 | 7.11 |
| intWidenKernel | 61 | 0.38 | 8.0 |

### CMP (29 kernels)

| Kernel | Best vf_real | IPC | EPC |
|---|:--:|:--:|:--:|
| ActsUlqVfKernel | 54 | 0.21 | 2.29 |
| AmaxPerBlockKernel | 77 | 0.22 | 1.25 |
| BroadcastDuplicateKernel | 55 | 0.17 | 2.21 |
| CastNd2nzKernel | 618 | 0.54 | 0.22 |
| FP16ConvertKernel | 59 | 0.34 | 2.21 |
| FaCausalMaskKernel | 57 | 1.0 | 10.67 |
| GeluV2ErfPostKernel | 59 | 0.18 | 1.94 |
| GroupMaskScaleKernel | 59 | 0.34 | 2.21 |
| MaskedFillKernel | 54 | 0.21 | 2.29 |
| PartOddKernel | 55 | 0.19 | 2.46 |
| PatMaskVfKernel | 463 | 0.19 | 3.05 |
| QuantMaxVfKernel | 84 | 0.28 | 1.21 |
| ReluClipKernel | 54 | 0.21 | 2.29 |
| ScalarFillKernel | 57 | 0.19 | 2.06 |
| ScaleStoreKernel | 61 | 0.29 | 2.74 |
| ScatterNdAddUniqueIdVfKernel | 54 | 0.38 | 2.46 |
| SelectGatherKernel | 54 | 0.25 | 2.29 |
| SoftmaxGradKernel | 88 | 0.13 | 1.03 |
| ThresholdSelectKernel | 57 | 0.23 | 2.06 |
| VFProcessGroupIndexSmallVfKernel | 90 | 0.57 | 4.06 |
| VFShiftVectorKernel | 58 | 0.38 | 4.0 |
| VfTopk16GatherVfKernel | 53 | 0.12 | 2.67 |
| confusionSoftmaxGradArKernel | 84 | 0.12 | 1.1 |
| deintlvF16Kernel | 55 | 0.32 | 10.24 |
| narrowIntKernel | 72 | 0.41 | 2.78 |
| quantKernel | 71 | 0.42 | 2.84 |
| rotaryKernel | 108 | 0.6 | 3.51 |
| splitCastKernel | 79 | 0.25 | 2.67 |
| swigluIntlvKernel | 64 | 0.24 | 1.88 |

### LNEXP (25 kernels)

| Kernel | Best vf_real | IPC | EPC |
|---|:--:|:--:|:--:|
| ComputeGeluTanhKernel | 96 | 0.14 | 0.91 |
| EuclideanNormVfKernel | 94 | 0.09 | 0.98 |
| ExpMaxDeintlvKernel | 70 | 0.12 | 3.2 |
| ExpStoreKernel | 67 | 0.1 | 1.56 |
| FaDnSoftmaxInitKernel | 100 | 1.28 | 7.42 |
| FaDnSoftmaxNotInitKernel | 108 | 1.26 | 6.74 |
| FlatQuantExpMaxDintlvB16VfKernel | 65 | 0.22 | 7.11 |
| GeluDynamicQuantKernel | 106 | 0.16 | 0.8 |
| GeluTanhKernel | 112 | 0.17 | 0.74 |
| GluDeintlvKernel | 98 | 0.24 | 1.94 |
| SigmoidGradKernel | 91 | 0.17 | 0.98 |
| SigmoidHalfKernel | 94 | 0.26 | 1.41 |
| SiluGradKernel | 98 | 0.19 | 0.89 |
| SoftmaxCrossEntropyWithLogitsSplitRKernel | 89 | 0.38 | 1.52 |
| SwishHalfKernel | 98 | 0.26 | 1.78 |
| VFComputeMaxExpMXFP4VfKernel | 93 | 0.15 | 1.03 |
| VFProcessSwigluGroupQuantVfKernel | 142 | 0.15 | 0.55 |
| VFProcessSwigluMxFp8InvScaleVfKernel | 123 | 0.24 | 1.44 |
| VFProcessSwigluVfKernel | 96 | 0.17 | 0.97 |
| VFProcessSwigluVfQuantKernel | 94 | 0.15 | 0.94 |
| VFSwiGluKernel | 90 | 0.13 | 1.07 |
| VFSwiGluQuantKernel | 90 | 0.12 | 1.0 |
| VfSoftmaxExpSubVfKernel | 64 | 0.11 | 1.68 |
| clippedSwigluKernel | 92 | 0.28 | 1.07 |
| softmaxUnrollKernel | 152 | 0.38 | 2.19 |

### MEM-S (16 kernels)

| Kernel | Best vf_real | IPC | EPC |
|---|:--:|:--:|:--:|
| BlockPrologueCastVfKernel | 53 | 0.25 | 2.67 |
| ConfusionSoftmaxGradArV2Kernel | 88 | 0.16 | 1.1 |
| DintlvCmpHistVfKernel | 76 | 0.32 | 1.45 |
| DynamicMxQuantVfKernel | 57 | 0.42 | 2.46 |
| ExpertTokenHistVfKernel | 73 | 0.31 | 1.52 |
| IndexStatisticInt32VfKernel | 67 | 0.39 | 1.78 |
| MaskUbCopyS1GVfKernel | 51 | 0.14 | 2.91 |
| MaxPool3dGradGatherVfKernel | 463 | 0.1 | 3.2 |
| ReverseIndexVfKernel | 463 | 0.1 | 3.2 |
| SparseSliceVfKernel | 74 | 0.54 | 1.64 |
| TransNd2NzKernel | 83 | 0.17 | 1.21 |
| TransNd2NzOptGroupKernel | 74 | 0.18 | 1.45 |
| Ub2UbNd2NzKernel | 175 | 0.22 | 0.86 |
| VFComputeDataMXFP4VfKernel | 64 | 0.21 | 1.94 |
| VectorBinaryCceKernel | 56 | 0.44 | 2.56 |
| VectorUnaryCceKernel | 63 | 0.27 | 1.94 |

### SLIDE (1 kernels)

| Kernel | Best vf_real | IPC | EPC |
|---|:--:|:--:|:--:|
| ChannelSplitMergeKernel | 55 | 0.32 | 5.12 |

## 7. Theory Estimation (Omar's Model)

```
total_vf = VF_overhead + loop_count × per_iter
  VF_overhead = 44 + max_instruction_latency
  loop_count  = ceil(Cols / VF_LEN) × Rows
  per_iter    = max(load_cycles, store_cycles, compute_cycles)
    load       = ceil(normal_loads / 2) + special_loads     # vld 2/cyc; DINTLV/BRC 1/cyc
    store      = num_stores                                 # vst 1/cyc
    compute    = max(ceil(non_slide_ex / 2), num_slide, ceil(lnexp × thpt / 2))
```

**Bound** = which per_iter term dominates: compute→COMPUTE, load→UB-READ, store→UB-WRITE.

### Validation (theory vs measured)

| Kernel | Shape | Theory | Measured vf_real | Gap | Bound |
|---|---|:--:|:--:|:--:|---|
| ActsUlqVfKernel | 1×64 | 56 | 54 | -4% | CMP |
| ActsUlqVfKernel | 1×64 | 56 | 54 | -4% | CMP |
| ActsUlqVfKernel | 1×64 | 58 | 100 | +72% | CMP |
| AdamApplyOneAssignVfKernel | 1×64 | 56 | 56 | +0% | MEM-L |
| AdamApplyOneAssignVfKernel | 1×64 | 56 | 56 | +0% | MEM-L |
| AmaxPerBlockKernel | 1×64 | 63 | 77 | +22% | CMP |
| AntiMxQuantDintlvB8VfKernel | 1×512 | 56 | 51 | -9% | MEM-L |
| AntiMxQuantDintlvB8VfKernel | 1×512 | 56 | 51 | -9% | MEM-L |
| B2ToB1CastKernel | 1×64 | 55 | 84 | +53% | MEM-L |
| B2ToB1CastKernel | 1×64 | 57 | 91 | +60% | CMP |

## 8. Full Data (all cases)

<details><summary>Click to expand — all 439 cases</summary>

| Kernel | Src | R | C | VL | Reg | dt | Th | vf | VFc | MTE2 | IPC | EPC | Bound |
|---|---|:--:|:--:|:--:|:--:|---|:--:|:--:|:--:|:--:|:--:|:--:|---|
| ActsUlqVfKernel | CCE | 1 | 64 | 256 | R1 | uint | 56 | 54 | 28 | 21 | 0.21 | 2.29 | CMP |
| ActsUlqVfKernel | CCE | 1 | 64 | 128 | R1 | int1 | 56 | 54 | 28 | 21 | 0.21 | 2.29 | CMP |
| ActsUlqVfKernel | DSL | 1 | 64 | 256 | R1 | uint | 58 | 100 | 40 | 55 | 0.35 | 1.6 | CMP |
| AdamApplyOneAssignVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 56 | 56 | 26 | 25 | 0.19 | 2.46 | MEM-L |
| AdamApplyOneAssignVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 56 | 56 | 26 | 25 | 0.19 | 2.46 | MEM-L |
| AmaxPerBlockKernel | CCE | 1 | 64 | 128 | R1 | half | 63 | 77 | 51 | 21 | 0.22 | 1.25 | CMP |
| AntiMxQuantDintlvB8VfKernel | CCE | 1 | 512 | 256 | R3 | uint | 56 | 51 | 22 | 24 | 0.18 | 23.27 | MEM-L |
| AntiMxQuantDintlvB8VfKernel | DSL | 1 | 512 | 256 | R3 | uint | 56 | 51 | 22 | 24 | 0.18 | 23.27 | MEM-L |
| B2ToB1CastKernel | CCE | 1 | 64 | 128 | R1 | half | 55 | 84 | 28 | 51 | 0.11 | 2.29 | MEM-L |
| B2ToB1CastKernel | CCE | 2 | 32 | 128 | R1 | half | 56 | 58 | 32 | 21 | 0.19 | 2.0 | MEM-L |
| B2ToB1CastKernel | DSL | 1 | 64 | 128 | R1 | half | 57 | 91 | 32 | 54 | 0.22 | 2.0 | CMP |
| B2ToB4CastKernel | CCE | 1 | 64 | 128 | R1 | half | 55 | 83 | 27 | 51 | 0.11 | 2.37 | MEM-L |
| B2ToB4CastKernel | CCE | 1 | 64 | 128 | R1 | bf16 | 55 | 83 | 27 | 51 | 0.11 | 2.37 | MEM-L |
| B2ToB4CastKernel | CCE | 2 | 48 | 128 | R1 | half | 56 | 54 | 28 | 21 | 0.21 | 3.43 | MEM-L |
| B2ToB4CastKernel | DSL | 1 | 64 | 128 | R1 | half | 55 | 80 | 24 | 51 | 0.12 | 2.67 | MEM-L |
| B2ToB4CastKernel | DSL | 1 | 64 | 128 | R1 | bf16 | 55 | 80 | 24 | 51 | 0.12 | 2.67 | MEM-L |
| B2ToB4CastKernel | DSL | 2 | 48 | 128 | R1 | half | 56 | 91 | 65 | 21 | 0.22 | 1.48 | MEM-L |
| B2ToB4IntCastKernel | CCE | 1 | 64 | 128 | R1 | int1 | 55 | 84 | 28 | 51 | 0.11 | 2.29 | MEM-L |
| B2ToB4IntCastKernel | CCE | 2 | 48 | 128 | R1 | int1 | 56 | 55 | 29 | 21 | 0.21 | 3.31 | MEM-L |
| B4ToB1CastKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 57 | 31 | 21 | 0.13 | 2.06 | MEM-L |
| B4ToB1CastKernel | CCE | 2 | 32 | 64 | R1 | floa | 56 | 61 | 35 | 21 | 0.23 | 1.83 | MEM-L |
| B4ToB1CastKernel | DSL | 1 | 64 | 64 | R2 | floa | 57 | 65 | 35 | 25 | 0.23 | 1.83 | CMP |
| B4ToB1Uint8CastKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 57 | 31 | 21 | 0.13 | 2.06 | MEM-L |
| B4ToB1Uint8CastKernel | CCE | 2 | 32 | 64 | R1 | floa | 56 | 61 | 35 | 21 | 0.23 | 1.83 | MEM-L |
| B4ToB2CastKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 53 | 27 | 21 | 0.11 | 2.37 | MEM-L |
| B4ToB2CastKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 53 | 27 | 21 | 0.11 | 2.37 | MEM-L |
| B4ToB2CastKernel | CCE | 2 | 48 | 64 | R1 | floa | 56 | 72 | 28 | 39 | 0.21 | 3.43 | MEM-L |
| B4ToB2CastKernel | CCE | 4 | 64 | 64 | R2 | floa | 78 | 58 | 32 | 21 | 0.5 | 8.0 | MEM-L |
| B4ToB2CastKernel | CCE | 8 | 64 | 64 | R2 | floa | 102 | 62 | 36 | 21 | 0.89 | 14.22 | MEM-L |
| B4ToB2CastKernel | CCE | 16 | 64 | 64 | R2 | floa | 150 | 70 | 44 | 21 | 1.45 | 23.27 | MEM-L |
| B4ToB2CastKernel | CCE | 32 | 64 | 64 | R2 | floa | 246 | 92 | 66 | 21 | 1.94 | 31.03 | MEM-L |
| B4ToB2CastKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| B4ToB2CastKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| B4ToB2CastKernel | DSL | 1 | 64 | 64 | R2 | floa | 70 | 233 | 198 | 30 | 0.24 | 0.32 | MEM-S |
| B4ToB2CastKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| B4ToB2CastKernel | DSL | 1 | 64 | 64 | R2 | floa | 56 | 65 | 35 | 25 | 0.17 | 1.83 | MEM-S |
| B4ToB2CastKernel | DSL | 1 | 64 | 64 | R2 | floa | 86 | 425 | 390 | 30 | 0.25 | 0.16 | MEM-S |
| B4ToB2CastKernel | DSL | 1 | 64 | 64 | R2 | floa | 58 | 89 | 58 | 26 | 0.21 | 1.1 | MEM-S |
| B4ToB2CastKernel | DSL | 1 | 64 | 64 | R2 | floa | 62 | 137 | 102 | 30 | 0.24 | 0.63 | MEM-S |
| B4ToB2CastKernel | DSL | 2 | 48 | 64 | R1 | floa | 56 | 75 | 49 | 21 | 0.16 | 1.96 | MEM-L |
| B4ToB2IntCastKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 54 | 28 | 21 | 0.11 | 2.29 | MEM-L |
| B4ToB2IntCastKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 54 | 28 | 21 | 0.11 | 2.29 | MEM-L |
| B4ToB2IntCastKernel | CCE | 2 | 48 | 64 | R1 | floa | 56 | 74 | 29 | 40 | 0.21 | 3.31 | MEM-L |
| BlkScaleMulKernel | CCE | 1 | 128 | 128 | R2 | half | 55 | 54 | 25 | 24 | 0.16 | 5.12 | MEM-L |
| BlkScaleMulKernel | CCE | 2 | 128 | 128 | R2 | half | 56 | 56 | 27 | 24 | 0.3 | 9.48 | MEM-L |
| BlkScaleMulKernel | DSL | 1 | 128 | 128 | R2 | half | 55 | 54 | 25 | 24 | 0.16 | 5.12 | MEM-L |
| BlkScaleMulKernel | DSL | 2 | 128 | 128 | R2 | half | 56 | 56 | 26 | 25 | 0.31 | 9.85 | MEM-L |
| BlockEpilogueQuantVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 52 | 23 | 24 | 0.17 | 2.78 | MEM-L |
| BlockEpilogueQuantVfKernel | CCE | 2 | 64 | 64 | R2 | floa | 56 | 54 | 24 | 25 | 0.33 | 5.33 | MEM-L |
| BlockEpilogueQuantVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 52 | 23 | 24 | 0.17 | 2.78 | MEM-L |
| BlockEpilogueQuantVfKernel | DSL | 2 | 64 | 64 | R2 | floa | 56 | 54 | 24 | 25 | 0.33 | 5.33 | MEM-L |
| BlockPrologueCastVfKernel | CCE | 1 | 64 | 64 | R2 | uint | 56 | 53 | 24 | 24 | 0.25 | 2.67 | MEM-S |
| BlockPrologueCastVfKernel | DSL | 1 | 64 | 64 | R2 | uint | 56 | 53 | 24 | 24 | 0.25 | 2.67 | MEM-S |
| BrcAddKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 53 | 27 | 21 | 0.15 | 2.37 | MEM-L |
| BrcAddKernel | CCE | 2 | 48 | 64 | R1 | floa | 56 | 54 | 28 | 21 | 0.29 | 3.43 | MEM-L |
| BrcAddKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.17 | 2.67 | MEM-L |
| BrcAddKernel | DSL | 2 | 48 | 64 | R1 | floa | 56 | 65 | 39 | 21 | 0.21 | 2.46 | MEM-L |
| BroadcastAddKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 53 | 27 | 21 | 0.15 | 2.37 | MEM-L |
| BroadcastAddKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.17 | 2.67 | MEM-L |
| BroadcastDuplicateKernel | CCE | 1 | 64 | 64 | R2 | floa | 56 | 55 | 29 | 21 | 0.17 | 2.21 | CMP |
| BroadcastDuplicateKernel | CCE | 1 | 64 | 128 | R1 | half | 57 | 61 | 35 | 21 | 0.2 | 1.83 | CMP |
| BroadcastDuplicateKernel | CCE | 2 | 48 | 64 | R1 | floa | 58 | 74 | 30 | 39 | 0.33 | 3.2 | CMP |
| BroadcastDuplicateKernel | DSL | 1 | 64 | 64 | R2 | floa | 56 | 55 | 26 | 24 | 0.23 | 2.46 | CMP |
| BroadcastDuplicateKernel | DSL | 1 | 64 | 128 | R1 | half | 57 | 89 | 31 | 53 | 0.26 | 2.06 | CMP |
| BroadcastDuplicateKernel | DSL | 2 | 48 | 64 | R1 | floa | 58 | 79 | 53 | 21 | 0.23 | 1.81 | CMP |
| BroadcastHighestKernel | CCE | 2 | 64 | 64 | R2 | floa | 56 | 58 | 29 | 24 | 0.21 | 4.41 | MEM-L |
| BroadcastHighestKernel | DSL | 2 | 64 | 64 | R2 | floa | 56 | 58 | 29 | 24 | 0.21 | 4.41 | MEM-L |
| BucketizeStoreTensorVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 51 | 22 | 24 | 0.14 | 2.91 | MEM-L |
| BucketizeStoreTensorVfKernel | CCE | 1 | 128 | 128 | R2 | half | 55 | 51 | 22 | 24 | 0.14 | 5.82 | MEM-L |
| BucketizeStoreTensorVfKernel | CCE | 1 | 256 | 256 | R2 | uint | 55 | 51 | 22 | 24 | 0.14 | 11.64 | MEM-L |
| BucketizeStoreTensorVfKernel | DSL | 1 | 128 | 128 | R2 | half | 55 | 55 | 26 | 24 | 0.15 | 4.92 | MEM-L |
| BucketizeStoreTensorVfKernel | DSL | 1 | 256 | 256 | R2 | uint | 55 | 54 | 25 | 24 | 0.12 | 10.24 | MEM-L |
| CastNd2nzKernel | CCE | 1 | 128 | 128 | R2 | half | 150 | 618 | 592 | 21 | 0.54 | 0.22 | CMP |
| CastNd2nzKernel | CCE | 1 | 128 | 128 | R2 | half | 246 | 1194 | 1168 | 21 | 0.55 | 0.11 | CMP |
| CastNd2nzKernel | CCE | 1 | 128 | 128 | R2 | bf16 | 150 | 618 | 592 | 21 | 0.54 | 0.22 | CMP |
| CastNd2nzKernel | CCE | 1 | 128 | 128 | R2 | bf16 | 246 | 1194 | 1168 | 21 | 0.55 | 0.11 | CMP |
| CastNd2nzKernel | DSL | 1 | 128 | 128 | R2 | half | 182 | 627 | 601 | 21 | 0.85 | 0.21 | MEM-S |
| ChannelSplitMergeKernel | CCE | 1 | 128 | 64 | R3 | floa | 58 | 72 | 42 | 25 | 0.24 | 3.05 | SLIDE |
| ChannelSplitMergeKernel | DSL | 1 | 128 | 64 | R3 | floa | 56 | 55 | 25 | 25 | 0.32 | 5.12 | MEM-L |
| ComputeGeluTanhKernel | CCE | 1 | 64 | 64 | R2 | floa | 64 | 96 | 70 | 21 | 0.14 | 0.91 | LNEXP |
| ComputeGeluTanhKernel | CCE | 1 | 64 | 128 | R1 | half | 68 | 99 | 73 | 21 | 0.15 | 0.88 | LNEXP |
| ComputeGeluTanhKernel | CCE | 2 | 48 | 64 | R1 | floa | 68 | 122 | 75 | 42 | 0.27 | 1.28 | LNEXP |
| ComputeGeluTanhKernel | DSL | 1 | 64 | 64 | R2 | floa | 65 | 96 | 65 | 26 | 0.2 | 0.98 | LNEXP |
| ComputeGeluTanhKernel | DSL | 1 | 64 | 128 | R1 | half | 68 | 130 | 68 | 57 | 0.21 | 0.94 | LNEXP |
| ComputeGeluTanhKernel | DSL | 2 | 48 | 64 | R1 | floa | 68 | 161 | 135 | 21 | 0.19 | 0.71 | LNEXP |
| ConfusionSoftmaxGradArV2Kernel | CCE | 1 | 64 | 64 | R2 | floa | 71 | 106 | 74 | 27 | 0.24 | 0.86 | MEM-S |
| ConfusionSoftmaxGradArV2Kernel | DSL | 1 | 64 | 64 | R2 | floa | 68 | 88 | 58 | 25 | 0.16 | 1.1 | CMP |
| CrossEntropyLossFullLoadKernel | CCE | 1 | 64 | 64 | R2 | floa | 63 | 69 | 43 | 21 | 0.16 | 1.49 | MEM-L |
| CrossEntropyLossFullLoadKernel | CCE | 1 | 64 | 128 | R1 | half | 65 | 73 | 47 | 21 | 0.19 | 1.36 | LNEXP |
| CrossEntropyLossFullLoadKernel | CCE | 2 | 48 | 64 | R1 | floa | 65 | 70 | 44 | 21 | 0.27 | 2.18 | LNEXP |
| CrossEntropyLossFullLoadKernel | CCE | 2 | 48 | 128 | R1 | half | 69 | 74 | 48 | 21 | 0.33 | 2.0 | LNEXP |
| CrossEntropyLossFullLoadKernel | DSL | 1 | 64 | 64 | R2 | floa | 63 | 69 | 39 | 25 | 0.18 | 1.64 | MEM-L |
| CrossEntropyLossGradScatterVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 53 | 23 | 24 | 0.22 | 2.78 | MEM-L |
| CrossEntropyLossGradScatterVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 53 | 23 | 24 | 0.13 | 2.78 | MEM-L |
| DeepNormVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 55 | 29 | 21 | 0.14 | 2.21 | MEM-L |
| DeepNormVfKernel | CCE | 1 | 64 | 128 | R1 | half | 56 | 62 | 36 | 21 | 0.19 | 1.78 | CMP |
| DeepNormVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 55 | 25 | 25 | 0.2 | 2.56 | MEM-L |
| DeepNormVfKernel | DSL | 1 | 64 | 128 | R1 | half | 57 | 62 | 32 | 25 | 0.25 | 2.0 | CMP |
| DeintlvMulKernel | CCE | 1 | 128 | 128 | R2 | half | 55 | 54 | 25 | 24 | 0.12 | 5.12 | MEM-L |
| DeintlvMulKernel | CCE | 2 | 128 | 128 | R2 | half | 56 | 55 | 25 | 25 | 0.24 | 10.24 | MEM-L |
| DeintlvMulKernel | DSL | 1 | 128 | 128 | R2 | half | 55 | 54 | 24 | 25 | 0.12 | 5.33 | MEM-L |
| DeintlvMulKernel | DSL | 2 | 128 | 128 | R2 | half | 56 | 56 | 25 | 26 | 0.24 | 10.24 | MEM-L |
| DintlvCmpHistVfKernel | CCE | 1 | 64 | 256 | R1 | uint | 58 | 76 | 44 | 27 | 0.32 | 1.45 | MEM-S |
| DintlvCmpHistVfKernel | DSL | 1 | 64 | 256 | R1 | uint | 58 | 76 | 44 | 27 | 0.34 | 1.45 | MEM-S |
| DropmaskVfKernel | CCE | 1 | 64 | 64 | R2 | uint | 55 | 53 | 24 | 24 | 0.17 | 2.67 | MEM-L |
| DropmaskVfKernel | DSL | 1 | 64 | 64 | R2 | uint | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| DynamicBlockMxQuantGatherVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 62 | 33 | 24 | 0.12 | 1.94 | MEM-L |
| DynamicBlockMxQuantGatherVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 62 | 33 | 24 | 0.12 | 1.94 | MEM-L |
| DynamicMxQuantDintlvB32VfKernel | CCE | 1 | 128 | 64 | R3 | floa | 56 | 55 | 25 | 25 | 0.24 | 5.12 | MEM-L |
| DynamicMxQuantDintlvB32VfKernel | DSL | 1 | 128 | 64 | R3 | floa | 56 | 55 | 25 | 25 | 0.32 | 5.12 | MEM-L |
| DynamicMxQuantTailUnalignStoreVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 55 | 27 | 23 | 0.15 | 2.37 | MEM-L |
| DynamicMxQuantTailUnalignStoreVfKernel | CCE | 2 | 64 | 64 | R2 | floa | 56 | 70 | 29 | 36 | 0.28 | 4.41 | MEM-L |
| DynamicMxQuantTailUnalignStoreVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 54 | 25 | 24 | 0.16 | 2.56 | MEM-L |
| DynamicMxQuantTailUnalignStoreVfKernel | DSL | 2 | 64 | 64 | R2 | floa | 56 | 55 | 25 | 25 | 0.32 | 5.12 | MEM-L |
| DynamicMxQuantVfKernel | CCE | 1 | 64 | 64 | R2 | uint | 57 | 57 | 26 | 26 | 0.42 | 2.46 | MEM-S |
| DynamicMxQuantXorVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 57 | 27 | 25 | 0.22 | 2.37 | MEM-L |
| EuclideanNormVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 67 | 94 | 65 | 24 | 0.09 | 0.98 | LNEXP |
| EuclideanNormVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 67 | 98 | 68 | 25 | 0.12 | 0.94 | LNEXP |
| ExpMaxDeintlvKernel | CCE | 1 | 128 | 128 | R2 | half | 65 | 70 | 40 | 25 | 0.12 | 3.2 | LNEXP |
| ExpMaxDeintlvKernel | CCE | 2 | 128 | 128 | R2 | half | 73 | 78 | 46 | 27 | 0.22 | 5.57 | LNEXP |
| ExpMaxDeintlvKernel | DSL | 1 | 128 | 128 | R2 | half | 65 | 70 | 40 | 25 | 0.12 | 3.2 | LNEXP |
| ExpMaxDeintlvKernel | DSL | 2 | 128 | 128 | R2 | half | 73 | 78 | 46 | 27 | 0.22 | 5.57 | LNEXP |
| ExpStoreKernel | CCE | 1 | 64 | 128 | R1 | half | 61 | 106 | 48 | 53 | 0.12 | 1.33 | LNEXP |
| ExpStoreKernel | CCE | 1 | 64 | 64 | R2 | floa | 59 | 67 | 41 | 21 | 0.1 | 1.56 | LNEXP |
| ExpStoreKernel | DSL | 1 | 64 | 128 | R1 | half | 61 | 103 | 44 | 54 | 0.16 | 1.45 | LNEXP |
| ExpStoreKernel | DSL | 1 | 64 | 64 | R2 | floa | 59 | 67 | 38 | 24 | 0.13 | 1.68 | LNEXP |
| ExpertTokenHistVfKernel | CCE | 1 | 64 | 256 | R1 | uint | 58 | 73 | 42 | 26 | 0.31 | 1.52 | MEM-S |
| ExpertTokenHistVfKernel | DSL | 1 | 64 | 256 | R1 | uint | 58 | 73 | 42 | 26 | 0.31 | 1.52 | MEM-S |
| ExplicitDefaultsKernel | CCE | 1 | 48 | 64 | R1 | floa | 60 | 70 | 44 | 21 | 0.09 | 1.09 | MEM-L |
| ExplicitDefaultsKernel | CCE | 2 | 64 | 64 | R2 | floa | 61 | 71 | 45 | 21 | 0.18 | 2.84 | MEM-L |
| ExplicitDefaultsKernel | DSL | 1 | 64 | 64 | R2 | floa | 62 | 74 | 43 | 26 | 0.26 | 1.49 | CMP |
| ExplicitDefaultsKernel | DSL | 1 | 64 | 64 | R2 | floa | 61 | 71 | 41 | 25 | 0.2 | 1.56 | MEM-S |
| FP16ConvertKernel | CCE | 1 | 64 | 128 | R1 | half | 57 | 59 | 29 | 25 | 0.34 | 2.21 | CMP |
| FP16ConvertKernel | CCE | 1 | 64 | 128 | R1 | half | 59 | 76 | 31 | 40 | 0.55 | 2.06 | CMP |
| Fa2VsstbNzStoreKernel | CCE | 128 | 64 | 64 | R2 | floa | 822 | 279 | 252 | 22 | 2.0 | 32.51 | MEM-L |
| Fa2VsstbNzStoreKernel | DSL | 128 | 64 | 64 | R2 | floa | 822 | 439 | 412 | 22 | 1.55 | 19.88 | MEM-L |
| Fa2VsstbNzStoreKernel | DSL | 128 | 64 | 64 | R2 | floa | 822 | 281 | 254 | 22 | 2.0 | 32.25 | MEM-L |
| Fa4VsstbNzStoreKernel | CCE | 128 | 64 | 64 | R2 | floa | 822 | 276 | 249 | 22 | 2.0 | 32.9 | MEM-L |
| Fa4VsstbNzStoreKernel | DSL | 128 | 64 | 64 | R2 | floa | 822 | 438 | 411 | 22 | 1.56 | 19.93 | MEM-L |
| FaCausalMaskKernel | CCE | 4 | 64 | 64 | R2 | floa | 82 | 59 | 33 | 21 | 0.97 | 7.76 | CMP |
| FaCausalMaskKernel | DSL | 4 | 64 | 64 | R2 | floa | 62 | 57 | 24 | 28 | 1.0 | 10.67 | CMP |
| FaDnSoftmaxInitKernel | CCE | 8 | 64 | 64 | R2 | floa | 124 | 100 | 69 | 26 | 1.28 | 7.42 | LNEXP |
| FaDnSoftmaxInitKernel | DSL | 8 | 64 | 64 | R2 | floa | 81 | 103 | 68 | 30 | 0.94 | 7.53 | LNEXP |
| FaDnSoftmaxNotInitKernel | CCE | 8 | 64 | 64 | R2 | floa | 124 | 108 | 76 | 27 | 1.26 | 6.74 | LNEXP |
| FaDnSoftmaxNotInitKernel | DSL | 8 | 64 | 64 | R2 | floa | 81 | 113 | 78 | 30 | 0.82 | 6.56 | LNEXP |
| FlatQuantExpMaxDintlvB16VfKernel | CCE | 1 | 256 | 128 | R3 | half | 65 | 69 | 39 | 25 | 0.26 | 6.56 | LNEXP |
| FlatQuantExpMaxDintlvB16VfKernel | DSL | 1 | 256 | 128 | R3 | half | 65 | 65 | 36 | 24 | 0.22 | 7.11 | LNEXP |
| FlatQuantUnalignStoreVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 55 | 27 | 23 | 0.15 | 2.37 | MEM-L |
| FlatQuantUnalignStoreVfKernel | CCE | 2 | 64 | 64 | R2 | floa | 56 | 70 | 29 | 36 | 0.28 | 4.41 | MEM-L |
| FlatQuantUnalignStoreVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 54 | 25 | 24 | 0.16 | 2.56 | MEM-L |
| FlatQuantUnalignStoreVfKernel | DSL | 2 | 64 | 64 | R2 | floa | 56 | 55 | 25 | 25 | 0.32 | 5.12 | MEM-L |
| FusedBiasLeakyReluVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 54 | 28 | 21 | 0.11 | 2.29 | MEM-L |
| FusedBiasLeakyReluVfKernel | CCE | 1 | 64 | 128 | R1 | half | 55 | 60 | 34 | 21 | 0.15 | 1.88 | MEM-L |
| FusedBiasLeakyReluVfKernel | CCE | 2 | 48 | 64 | R1 | floa | 56 | 75 | 29 | 41 | 0.21 | 3.31 | MEM-L |
| FusedBiasLeakyReluVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 57 | 59 | 29 | 25 | 0.28 | 2.21 | CMP |
| FusedBiasLeakyReluVfKernel | DSL | 1 | 64 | 128 | R1 | half | 58 | 93 | 35 | 53 | 0.29 | 1.83 | CMP |
| FusedBiasLeakyReluVfKernel | DSL | 2 | 48 | 64 | R1 | floa | 60 | 87 | 61 | 21 | 0.26 | 1.57 | CMP |
| GatherKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 78 | 49 | 24 | 0.1 | 1.31 | MEM-L |
| GatherRepeatKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 72 | 43 | 24 | 0.12 | 1.49 | MEM-L |
| GatherV2LoadIndicesVfKernel | CCE | 1 | 64 | 64 | R2 | i32 | 55 | 78 | 48 | 25 | 0.1 | 1.33 | MEM-L |
| GatherV2LoadIndicesVfKernel | CCE | 1 | 64 | 64 | R2 | i32 | 55 | 85 | 52 | 28 | 0.21 | 1.23 | MEM-L |
| GatherV2LoadIndicesVfKernel | CCE | 1 | 128 | 64 | R3 | i16 | 56 | 91 | 57 | 29 | 0.28 | 2.25 | MEM-L |
| GatherV2LoadIndicesVfKernel | CCE | 1 | 128 | 64 | R3 | i16 | 56 | 544 | 516 | 23 | 0.15 | 0.25 | MEM-L |
| GatherV2LoadIndicesVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 76 | 47 | 24 | 0.11 | 1.36 | MEM-L |
| GeluDynamicQuantKernel | CCE | 1 | 32 | 64 | R1 | floa | 64 | 107 | 81 | 21 | 0.16 | 0.4 | LNEXP |
| GeluDynamicQuantKernel | CCE | 1 | 64 | 64 | R2 | floa | 64 | 106 | 80 | 21 | 0.16 | 0.8 | LNEXP |
| GeluDynamicQuantKernel | DSL | 1 | 64 | 64 | R2 | floa | 65 | 112 | 80 | 27 | 0.2 | 0.8 | LNEXP |
| GeluDynamicQuantWorkspaceKernel | CCE | 1 | 48 | 64 | R1 | floa | 61 | 75 | 49 | 21 | 0.22 | 0.98 | MEM-L |
| GeluDynamicQuantWorkspaceKernel | CCE | 1 | 64 | 64 | R2 | floa | 61 | 74 | 48 | 21 | 0.23 | 1.33 | MEM-L |
| GeluDynamicQuantWorkspaceKernel | DSL | 1 | 64 | 64 | R2 | floa | 61 | 80 | 50 | 25 | 0.2 | 1.28 | MEM-L |
| GeluTanhKernel | CCE | 1 | 64 | 64 | R2 | floa | 66 | 112 | 86 | 21 | 0.17 | 0.74 | LNEXP |
| GeluTanhKernel | CCE | 2 | 48 | 64 | R1 | floa | 72 | 141 | 91 | 45 | 0.33 | 1.05 | LNEXP |
| GeluTanhKernel | DSL | 1 | 64 | 64 | R2 | floa | 69 | 112 | 80 | 27 | 0.26 | 0.8 | LNEXP |
| GeluTanhKernel | DSL | 2 | 48 | 64 | R1 | floa | 74 | 193 | 167 | 21 | 0.23 | 0.57 | LNEXP |
| GeluV2ErfPostKernel | CCE | 1 | 64 | 64 | R2 | floa | 56 | 59 | 33 | 21 | 0.18 | 1.94 | CMP |
| GeluV2ErfPostKernel | CCE | 2 | 48 | 64 | R1 | floa | 58 | 61 | 35 | 21 | 0.34 | 2.74 | CMP |
| GeluV2ErfPostKernel | DSL | 2 | 48 | 64 | R1 | floa | 58 | 85 | 59 | 21 | 0.27 | 1.63 | CMP |
| GluDeintlvKernel | CCE | 1 | 128 | 64 | R3 | floa | 68 | 98 | 66 | 27 | 0.24 | 1.94 | LNEXP |
| GluDeintlvKernel | CCE | 1 | 128 | 128 | R2 | half | 76 | 119 | 73 | 41 | 0.3 | 1.75 | LNEXP |
| GluDeintlvKernel | DSL | 1 | 128 | 64 | R3 | floa | 68 | 98 | 65 | 28 | 0.28 | 1.97 | LNEXP |
| GluDeintlvKernel | DSL | 1 | 128 | 128 | R2 | half | 76 | 172 | 137 | 30 | 0.18 | 0.93 | LNEXP |
| GroupMaskScaleKernel | CCE | 1 | 64 | 64 | R2 | floa | 57 | 59 | 29 | 25 | 0.34 | 2.21 | CMP |
| GroupMaskScaleKernel | DSL | 1 | 64 | 64 | R2 | floa | 58 | 65 | 34 | 26 | 0.35 | 1.88 | CMP |
| GroupNormSwishGradUnalignVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 55 | 27 | 23 | 0.15 | 2.37 | MEM-L |
| GroupNormSwishGradUnalignVfKernel | CCE | 2 | 64 | 64 | R2 | floa | 56 | 73 | 30 | 38 | 0.27 | 4.27 | MEM-L |
| GroupNormSwishGradUnalignVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 54 | 25 | 24 | 0.16 | 2.56 | MEM-L |
| GroupNormSwishGradUnalignVfKernel | DSL | 2 | 64 | 64 | R2 | floa | 56 | 55 | 25 | 25 | 0.32 | 5.12 | MEM-L |
| HardtanhGradVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 52 | 23 | 24 | 0.13 | 2.78 | MEM-L |
| HardtanhGradVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 52 | 23 | 24 | 0.13 | 2.78 | MEM-L |
| IndexStatisticInt32VfKernel | CCE | 1 | 64 | 64 | R2 | floa | 58 | 67 | 36 | 26 | 0.39 | 1.78 | MEM-S |
| IndexStatisticInt32VfKernel | DSL | 1 | 64 | 64 | R2 | floa | 61 | 82 | 47 | 30 | 0.6 | 1.36 | CMP |
| LaneShuffleChunkSwapKernel | CCE | 1 | 128 | 64 | R3 | floa | 56 | 51 | 22 | 24 | 0.18 | 5.82 | MEM-L |
| LaneShuffleChunkSwapKernel | DSL | 1 | 128 | 64 | R3 | floa | 56 | 51 | 22 | 24 | 0.18 | 5.82 | MEM-L |
| LogSoftmaxGradArRecomputeKernel | CCE | 1 | 64 | 64 | R2 | floa | 59 | 70 | 44 | 21 | 0.16 | 1.45 | MEM-L |
| LogSoftmaxGradArRecomputeKernel | CCE | 1 | 64 | 128 | R1 | half | 61 | 102 | 51 | 46 | 0.2 | 1.25 | LNEXP |
| LogSoftmaxGradArRecomputeKernel | CCE | 2 | 48 | 64 | R1 | floa | 61 | 72 | 46 | 21 | 0.26 | 2.09 | LNEXP |
| LogSoftmaxGradArRecomputeKernel | CCE | 2 | 48 | 128 | R1 | half | 65 | 80 | 54 | 21 | 0.33 | 1.78 | LNEXP |
| LogSoftmaxGradArRecomputeKernel | DSL | 1 | 64 | 64 | R2 | floa | 59 | 70 | 40 | 25 | 0.17 | 1.6 | MEM-L |
| LogSoftmaxGradArRecomputeKernel | DSL | 1 | 64 | 128 | R1 | half | 61 | 97 | 48 | 44 | 0.21 | 1.33 | LNEXP |
| LogSoftmaxGradArRecomputeKernel | DSL | 2 | 48 | 64 | R1 | floa | 61 | 93 | 67 | 21 | 0.21 | 1.43 | LNEXP |
| LogSoftmaxGradArRecomputeKernel | DSL | 2 | 48 | 128 | R1 | half | 65 | 106 | 78 | 23 | 0.26 | 1.23 | LNEXP |
| LogSoftmaxV2ArRecomputeKernel | CCE | 1 | 64 | 64 | R2 | floa | 63 | 69 | 43 | 21 | 0.16 | 1.49 | MEM-L |
| LogSoftmaxV2ArRecomputeKernel | CCE | 1 | 64 | 128 | R1 | half | 65 | 73 | 47 | 21 | 0.19 | 1.36 | LNEXP |
| LogSoftmaxV2ArRecomputeKernel | CCE | 2 | 48 | 64 | R1 | floa | 65 | 70 | 44 | 21 | 0.27 | 2.18 | LNEXP |
| LogSoftmaxV2ArRecomputeKernel | CCE | 2 | 48 | 128 | R1 | half | 69 | 74 | 48 | 21 | 0.33 | 2.0 | LNEXP |
| LogSoftmaxV2ArRecomputeKernel | DSL | 1 | 64 | 64 | R2 | floa | 63 | 69 | 39 | 25 | 0.18 | 1.64 | MEM-L |
| LogSoftmaxV2ArRecomputeKernel | DSL | 1 | 64 | 128 | R1 | half | 65 | 72 | 42 | 25 | 0.21 | 1.52 | LNEXP |
| LogSoftmaxV2ArRecomputeKernel | DSL | 2 | 48 | 64 | R1 | floa | 65 | 94 | 68 | 21 | 0.21 | 1.41 | LNEXP |
| LogSoftmaxV2ArRecomputeKernel | DSL | 2 | 48 | 128 | R1 | half | 69 | 103 | 76 | 22 | 0.24 | 1.26 | LNEXP |
| MaskUbCopyS1GVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 57 | 97 | 69 | 23 | 0.16 | 0.93 | MEM-S |
| MaskUbCopyS1GVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 63 | 137 | 109 | 23 | 0.23 | 0.59 | MEM-S |
| MaskUbCopyS1GVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 57 | 97 | 69 | 23 | 0.16 | 0.93 | MEM-S |
| MaskUbCopyS1GVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 57 | 97 | 69 | 23 | 0.16 | 0.93 | MEM-S |
| MaskUbCopyS1GVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 60 | 116 | 88 | 23 | 0.22 | 0.73 | MEM-S |
| MaskUbCopyS1GVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 56 | 97 | 69 | 23 | 0.14 | 0.93 | MEM-S |
| MaskUbCopyS1GVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 61 | 161 | 133 | 23 | 0.21 | 0.48 | MEM-S |
| MaskUbCopyS1GVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 57 | 74 | 45 | 24 | 0.09 | 1.42 | MEM-S |
| MaskUbCopyS1GVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 63 | 160 | 128 | 27 | 0.11 | 0.5 | MEM-S |
| MaskUbCopyS1GVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 57 | 74 | 45 | 24 | 0.09 | 1.42 | MEM-S |
| MaskUbCopyS1GVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 57 | 52 | 23 | 24 | 0.17 | 2.78 | MEM-S |
| MaskUbCopyS1GVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 60 | 55 | 25 | 25 | 0.32 | 2.56 | MEM-S |
| MaskUbCopyS1GVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 56 | 51 | 22 | 24 | 0.14 | 2.91 | MEM-S |
| MaskUbCopyS1GVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 61 | 143 | 112 | 26 | 0.12 | 0.57 | MEM-S |
| MaskedFillKernel | CCE | 1 | 64 | 64 | R2 | floa | 56 | 54 | 28 | 21 | 0.21 | 2.29 | CMP |
| MaskedFillKernel | CCE | 1 | 64 | 128 | R1 | half | 57 | 60 | 34 | 21 | 0.24 | 1.88 | CMP |
| MaskedGatherKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 54 | 28 | 21 | 0.21 | 2.29 | MEM-L |
| MaskedGatherKernel | CCE | 1 | 64 | 128 | R1 | half | 57 | 60 | 34 | 21 | 0.26 | 1.88 | CMP |
| MaxPool3dGradGatherVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 54 | 463 | 20 | 1166 | 0.1 | 3.2 | MEM-S |
| MergeModeKernel | CCE | 1 | 64 | 64 | R2 | floa | 56 | 55 | 29 | 21 | 0.21 | 2.21 | MEM-L |
| MergeModeKernel | DSL | 1 | 64 | 64 | R2 | floa | 56 | 55 | 25 | 25 | 0.24 | 2.56 | MEM-L |
| MishGradV2VfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 51 | 22 | 24 | 0.14 | 2.91 | MEM-L |
| MishGradV2VfKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 51 | 22 | 24 | 0.14 | 2.91 | MEM-L |
| MulsBlkKernel | CCE | 1 | 128 | 128 | R2 | half | 55 | 79 | 22 | 52 | 0.09 | 5.82 | MEM-L |
| MulsBlkKernel | CCE | 2 | 128 | 128 | R2 | half | 56 | 51 | 22 | 24 | 0.18 | 11.64 | MEM-L |
| MulsBrcKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 54 | 25 | 24 | 0.16 | 2.56 | MEM-L |
| MulsBrcKernel | CCE | 2 | 64 | 64 | R2 | floa | 56 | 56 | 27 | 24 | 0.3 | 4.74 | MEM-L |
| NosatCastKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| NosatCastKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| PReluGradUpdateVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 54 | 28 | 21 | 0.14 | 2.29 | MEM-L |
| PReluGradUpdateVfKernel | CCE | 1 | 64 | 128 | R1 | half | 56 | 61 | 35 | 21 | 0.2 | 1.83 | CMP |
| PReluGradUpdateVfKernel | CCE | 2 | 48 | 64 | R1 | floa | 56 | 56 | 30 | 21 | 0.27 | 3.2 | MEM-L |
| PackB16ScaleKernel | CCE | 1 | 128 | 256 | R1 | int8 | 55 | 83 | 25 | 53 | 0.16 | 5.12 | MEM-L |
| PackB16ScaleKernel | DSL | 1 | 128 | 256 | R1 | int8 | 55 | 83 | 25 | 53 | 0.16 | 5.12 | MEM-L |
| PackHigherKernel | CCE | 1 | 256 | 64 | R3 | u32 | 58 | 57 | 28 | 24 | 0.43 | 9.14 | MEM-L |
| PackHigherKernel | DSL | 1 | 256 | 64 | R3 | u32 | 58 | 57 | 28 | 24 | 0.43 | 9.14 | MEM-L |
| PackLowerKernel | CCE | 1 | 256 | 64 | R3 | u32 | 58 | 55 | 26 | 24 | 0.46 | 9.85 | MEM-L |
| PackLowerKernel | DSL | 1 | 256 | 64 | R3 | u32 | 58 | 55 | 26 | 24 | 0.46 | 9.85 | MEM-L |
| PartOddKernel | CCE | 1 | 64 | 64 | R2 | floa | 56 | 55 | 26 | 24 | 0.19 | 2.46 | CMP |
| PartOddKernel | DSL | 1 | 64 | 64 | R2 | floa | 56 | 55 | 26 | 24 | 0.19 | 2.46 | CMP |
| PartP0Kernel | CCE | 1 | 256 | 256 | R2 | u8 | 55 | 53 | 24 | 24 | 0.12 | 10.67 | MEM-L |
| PartP0Kernel | DSL | 1 | 256 | 256 | R2 | u8 | 55 | 53 | 24 | 24 | 0.12 | 10.67 | MEM-L |
| PartP1Kernel | CCE | 1 | 256 | 256 | R2 | u8 | 55 | 53 | 24 | 24 | 0.12 | 10.67 | MEM-L |
| PartP1Kernel | DSL | 1 | 256 | 256 | R2 | u8 | 55 | 53 | 24 | 24 | 0.12 | 10.67 | MEM-L |
| PartP2Kernel | CCE | 1 | 256 | 256 | R2 | u8 | 55 | 53 | 24 | 24 | 0.12 | 10.67 | MEM-L |
| PartP2Kernel | DSL | 1 | 256 | 256 | R2 | u8 | 55 | 53 | 24 | 24 | 0.12 | 10.67 | MEM-L |
| PartP3Kernel | CCE | 1 | 256 | 256 | R2 | u8 | 55 | 53 | 24 | 24 | 0.12 | 10.67 | MEM-L |
| PartP3Kernel | DSL | 1 | 256 | 256 | R2 | u8 | 55 | 53 | 24 | 24 | 0.12 | 10.67 | MEM-L |
| PatMaskVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 465 | 21 | 1169 | 0.19 | 3.05 | CMP |
| PatMaskVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 518 | 21 | 1664 | 0.19 | 3.05 | CMP |
| PatMaskVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 463 | 21 | 1157 | 0.19 | 3.05 | CMP |
| PatMaskVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 465 | 21 | 1144 | 0.19 | 3.05 | CMP |
| PatMaskVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 465 | 21 | 1169 | 0.19 | 3.05 | CMP |
| PatMaskVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 465 | 21 | 1733 | 0.19 | 3.05 | CMP |
| PatMaskVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 465 | 21 | 1795 | 0.19 | 3.05 | CMP |
| PatMaskVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 465 | 21 | 1759 | 0.19 | 3.05 | CMP |
| PatMaskVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 465 | 21 | 1796 | 0.19 | 3.05 | CMP |
| PatMaskVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 465 | 21 | 1833 | 0.19 | 3.05 | CMP |
| Pool3dFastDivVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 54 | 25 | 24 | 0.16 | 2.56 | MEM-L |
| Pool3dFastDivVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 54 | 25 | 24 | 0.16 | 2.56 | MEM-L |
| QuantMaxVfKernel | CCE | 1 | 64 | 256 | R1 | uint | 63 | 84 | 53 | 26 | 0.28 | 1.21 | CMP |
| ReluClipKernel | CCE | 1 | 64 | 64 | R2 | floa | 56 | 54 | 28 | 21 | 0.21 | 2.29 | CMP |
| ReluClipKernel | CCE | 1 | 64 | 128 | R1 | half | 57 | 60 | 34 | 21 | 0.24 | 1.88 | CMP |
| ReluClipKernel | CCE | 2 | 48 | 64 | R1 | floa | 58 | 73 | 29 | 39 | 0.34 | 3.31 | CMP |
| ReluClipKernel | DSL | 1 | 64 | 64 | R2 | floa | 56 | 54 | 25 | 24 | 0.24 | 2.56 | CMP |
| ReverseIndexVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 54 | 463 | 20 | 1166 | 0.1 | 3.2 | MEM-S |
| ReverseIndexVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 54 | 464 | 21 | 1755 | 0.1 | 3.05 | MEM-S |
| RoundAwayKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| RoundAwayKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| RoundCeilKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| RoundCeilKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| RoundFloorKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| RoundFloorKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| RoundOddKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| RoundOddKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| RoundTruncKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| RoundTruncKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| RowMaxKernel | CCE | 1 | 48 | 64 | R1 | floa | 60 | 70 | 44 | 21 | 0.09 | 1.09 | MEM-L |
| RowMaxKernel | CCE | 2 | 64 | 64 | R2 | floa | 61 | 71 | 45 | 21 | 0.18 | 2.84 | MEM-L |
| RowMinKernel | CCE | 2 | 64 | 64 | R2 | floa | 61 | 71 | 45 | 21 | 0.18 | 2.84 | MEM-L |
| RowMinKernel | DSL | 2 | 64 | 64 | R2 | floa | 63 | 74 | 43 | 26 | 0.28 | 2.98 | CMP |
| ScalarAxpyKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 57 | 31 | 21 | 0.13 | 2.06 | MEM-L |
| ScalarAxpyKernel | CCE | 1 | 64 | 128 | R1 | half | 56 | 63 | 37 | 21 | 0.16 | 1.73 | CMP |
| ScalarFillKernel | CCE | 1 | 64 | 64 | R2 | floa | 56 | 57 | 31 | 21 | 0.19 | 2.06 | CMP |
| ScalarFillKernel | CCE | 1 | 64 | 128 | R1 | half | 57 | 63 | 37 | 21 | 0.22 | 1.73 | CMP |
| ScaleStoreKernel | CCE | 1 | 64 | 128 | R1 | half | 56 | 92 | 34 | 53 | 0.15 | 1.88 | CMP |
| ScaleStoreKernel | CCE | 2 | 48 | 128 | R1 | half | 58 | 61 | 35 | 21 | 0.29 | 2.74 | CMP |
| ScatterNdAddUniqueIdVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 56 | 54 | 26 | 23 | 0.38 | 2.46 | CMP |
| SelectGatherKernel | CCE | 1 | 64 | 64 | R2 | floa | 56 | 54 | 28 | 21 | 0.25 | 2.29 | CMP |
| SelectGatherKernel | CCE | 2 | 48 | 64 | R1 | floa | 56 | 57 | 31 | 21 | 0.39 | 3.1 | MEM-L |
| SigmoidGradKernel | CCE | 1 | 64 | 128 | R1 | half | 68 | 98 | 72 | 21 | 0.19 | 0.89 | LNEXP |
| SigmoidGradKernel | CCE | 1 | 64 | 64 | R2 | floa | 64 | 91 | 65 | 21 | 0.17 | 0.98 | LNEXP |
| SigmoidHalfKernel | CCE | 1 | 64 | 128 | R1 | half | 68 | 120 | 64 | 51 | 0.14 | 1.0 | LNEXP |
| SigmoidHalfKernel | CCE | 2 | 48 | 128 | R1 | half | 76 | 94 | 68 | 21 | 0.26 | 1.41 | LNEXP |
| SiluGradKernel | CCE | 1 | 64 | 128 | R1 | half | 68 | 98 | 72 | 21 | 0.19 | 0.89 | LNEXP |
| SiluGradKernel | CCE | 2 | 48 | 128 | R1 | half | 76 | 103 | 77 | 21 | 0.36 | 1.25 | LNEXP |
| SoftmaxCrossEntropyWithLogitsSplitRKernel | CCE | 1 | 64 | 64 | R2 | floa | 67 | 206 | 59 | 142 | 0.22 | 1.08 | LNEXP |
| SoftmaxCrossEntropyWithLogitsSplitRKernel | CCE | 1 | 64 | 128 | R1 | half | 73 | 91 | 65 | 21 | 0.26 | 0.98 | LNEXP |
| SoftmaxCrossEntropyWithLogitsSplitRKernel | CCE | 2 | 48 | 64 | R1 | floa | 73 | 89 | 63 | 21 | 0.38 | 1.52 | LNEXP |
| SoftmaxCrossEntropyWithLogitsSplitRKernel | CCE | 2 | 48 | 128 | R1 | half | 85 | 106 | 69 | 32 | 0.46 | 1.39 | LNEXP |
| SoftmaxGradKernel | CCE | 1 | 64 | 64 | R2 | floa | 67 | 88 | 62 | 21 | 0.13 | 1.03 | CMP |
| SoftmaxGradKernel | CCE | 1 | 64 | 128 | R1 | half | 69 | 95 | 69 | 21 | 0.16 | 0.93 | CMP |
| SoftmaxGradKernel | CCE | 2 | 48 | 64 | R1 | floa | 69 | 91 | 65 | 21 | 0.25 | 1.48 | CMP |
| SparseSliceVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 62 | 74 | 39 | 30 | 0.54 | 1.64 | MEM-S |
| StaticQuantBlockKernel | CCE | 1 | 32 | 64 | R1 | floa | 56 | 65 | 39 | 21 | 0.21 | 0.82 | MEM-L |
| StaticQuantBlockKernel | CCE | 1 | 64 | 64 | R2 | floa | 56 | 64 | 38 | 21 | 0.21 | 1.68 | MEM-L |
| StoreMxFp8ScaleKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 57 | 31 | 21 | 0.13 | 2.06 | MEM-L |
| StoreMxFp8ScaleKernel | CCE | 2 | 32 | 64 | R1 | floa | 56 | 61 | 35 | 21 | 0.23 | 1.83 | MEM-L |
| StoreOuputDataUnalignKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 53 | 27 | 21 | 0.11 | 2.37 | MEM-L |
| StoreOuputDataUnalignKernel | CCE | 2 | 32 | 64 | R1 | floa | 56 | 54 | 28 | 21 | 0.21 | 2.29 | MEM-L |
| SwiGluGradGatherVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 73 | 44 | 24 | 0.07 | 1.45 | MEM-L |
| SwigluGroupQuantMaskNotVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 56 | 27 | 24 | 0.22 | 2.37 | MEM-L |
| SwigluGroupQuantMaskNotVfKernel | CCE | 2 | 64 | 64 | R2 | floa | 56 | 68 | 27 | 36 | 0.44 | 4.74 | MEM-L |
| SwigluMxQuantDintlvB16VfKernel | CCE | 1 | 256 | 128 | R3 | half | 56 | 55 | 25 | 25 | 0.24 | 10.24 | MEM-L |
| SwishGradDagVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 56 | 56 | 26 | 25 | 0.19 | 2.46 | MEM-L |
| SwishGradDagVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 56 | 56 | 26 | 25 | 0.19 | 2.46 | MEM-L |
| SwishHalfKernel | CCE | 1 | 64 | 128 | R1 | half | 68 | 124 | 68 | 51 | 0.15 | 0.94 | LNEXP |
| SwishHalfKernel | CCE | 1 | 128 | 128 | R2 | half | 76 | 98 | 72 | 21 | 0.26 | 1.78 | LNEXP |
| TGatherB32EqKernel | CCE | 1 | 64 | 64 | R2 | u32 | 60 | 482 | 40 | 446 | 0.23 | 1.6 | MEM-L |
| TGatherB32EqKernel | CCE | 2 | 64 | 64 | R2 | u32 | 63 | 498 | 51 | 454 | 0.43 | 2.51 | CMP |
| TGatherB32EqKernel | CCE | 4 | 64 | 64 | R2 | u32 | 87 | 581 | 92 | 497 | 0.48 | 2.78 | CMP |
| TGatherB32EqKernel | DSL | 1 | 64 | 64 | R2 | u32 | 60 | 67 | 37 | 25 | 0.22 | 1.73 | MEM-L |
| ThresholdGeVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 54 | 28 | 21 | 0.21 | 2.29 | MEM-L |
| ThresholdGeVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 56 | 54 | 24 | 25 | 0.29 | 2.67 | CMP |
| ThresholdLEVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 54 | 28 | 21 | 0.21 | 2.29 | MEM-L |
| ThresholdLEVfKernel | DSL | 1 | 64 | 64 | R2 | floa | 56 | 54 | 24 | 25 | 0.29 | 2.67 | CMP |
| ThresholdSelectKernel | CCE | 1 | 64 | 64 | R2 | floa | 56 | 57 | 31 | 21 | 0.23 | 2.06 | CMP |
| ThresholdSelectKernel | CCE | 1 | 64 | 128 | R1 | half | 57 | 64 | 38 | 21 | 0.26 | 1.68 | CMP |
| TransNd2NzKernel | CCE | 1 | 64 | 128 | R1 | half | 70 | 197 | 171 | 21 | 0.2 | 0.37 | MEM-S |
| TransNd2NzKernel | CCE | 1 | 64 | 128 | R1 | half | 58 | 83 | 53 | 25 | 0.17 | 1.21 | MEM-S |
| TransNd2NzKernel | DSL | 1 | 64 | 128 | R1 | half | 70 | 199 | 172 | 22 | 0.3 | 0.37 | MEM-S |
| TransNd2NzKernel | DSL | 1 | 64 | 128 | R1 | half | 58 | 86 | 55 | 26 | 0.25 | 1.16 | MEM-S |
| TransNd2NzOptGroupKernel | DSL | 1 | 64 | 128 | R1 | half | 56 | 74 | 44 | 25 | 0.18 | 1.45 | MEM-S |
| TransNd2NzOptGroupKernel | DSL | 1 | 64 | 128 | R1 | half | 56 | 86 | 56 | 25 | 0.14 | 1.14 | MEM-S |
| TransNd2NzOptGroupKernel | DSL | 1 | 64 | 128 | R1 | half | 58 | 86 | 55 | 26 | 0.25 | 1.16 | MEM-S |
| TransNd2NzOptGroupKernel | DSL | 1 | 64 | 128 | R1 | half | 58 | 102 | 71 | 26 | 0.2 | 0.9 | MEM-S |
| Ub2UbNd2NzKernel | CCE | 1 | 128 | 128 | R2 | half | 70 | 175 | 149 | 21 | 0.22 | 0.86 | MEM-S |
| Ub2UbNd2NzKernel | CCE | 1 | 128 | 128 | R2 | half | 86 | 311 | 285 | 21 | 0.23 | 0.45 | MEM-S |
| Ub2UbNd2NzKernel | CCE | 1 | 512 | 128 | R3 | half | 138 | 579 | 552 | 22 | 0.24 | 0.93 | MEM-S |
| Ub2UbNd2NzKernel | CCE | 1 | 512 | 128 | R3 | half | 202 | 1123 | 1096 | 22 | 0.24 | 0.47 | MEM-S |
| Ub2UbNd2NzKernel | DSL | 1 | 128 | 128 | R2 | half | 70 | 179 | 153 | 21 | 0.22 | 0.84 | MEM-S |
| Ub2UbNd2NzKernel | DSL | 1 | 128 | 128 | R2 | half | 86 | 315 | 289 | 21 | 0.22 | 0.44 | MEM-S |
| Ub2UbNd2NzKernel | DSL | 1 | 512 | 128 | R3 | half | 138 | 590 | 564 | 21 | 0.26 | 0.91 | MEM-S |
| Ub2UbNd2NzKernel | DSL | 1 | 512 | 128 | R3 | half | 202 | 1134 | 1108 | 21 | 0.26 | 0.46 | MEM-S |
| VFComputeDataMXFP4VfKernel | CCE | 1 | 64 | 128 | R1 | half | 56 | 64 | 33 | 26 | 0.21 | 1.94 | MEM-S |
| VFComputeDataMXFP4VfKernel | CCE | 1 | 64 | 128 | R1 | half | 58 | 67 | 34 | 28 | 0.41 | 1.88 | MEM-S |
| VFComputeMaxExpMXFP4VfKernel | CCE | 1 | 64 | 128 | R1 | half | 67 | 93 | 62 | 26 | 0.15 | 1.03 | LNEXP |
| VFComputeMaxExpMXFP4VfKernel | CCE | 1 | 64 | 128 | R1 | half | 75 | 101 | 68 | 28 | 0.26 | 0.94 | LNEXP |
| VFComputeScaleMXFP4VfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 57 | 28 | 24 | 0.14 | 2.29 | MEM-L |
| VFComputeScaleMXFP4VfKernel | CCE | 1 | 64 | 64 | R2 | floa | 56 | 72 | 28 | 39 | 0.29 | 2.29 | MEM-S |
| VFProcessGroupIndexLargeVfKernel | CCE | 8 | 64 | 64 | R2 | floa | 73 | 80 | 47 | 28 | 0.85 | 10.89 | MEM-L |
| VFProcessGroupIndexLargeVfKernel | CCE | 16 | 64 | 64 | R2 | floa | 177 | 87 | 60 | 22 | 1.87 | 17.07 | CMP |
| VFProcessGroupIndexSmallVfKernel | CCE | 4 | 64 | 64 | R2 | floa | 93 | 90 | 63 | 22 | 0.57 | 4.06 | CMP |
| VFProcessGroupIndexSmallVfKernel | CCE | 8 | 64 | 64 | R2 | floa | 121 | 106 | 79 | 22 | 0.91 | 6.48 | CMP |
| VFProcessSwigluGroupQuantVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 66 | 142 | 116 | 21 | 0.15 | 0.55 | LNEXP |
| VFProcessSwigluGroupQuantVfKernel | CCE | 1 | 128 | 64 | R3 | floa | 72 | 149 | 123 | 21 | 0.29 | 1.04 | LNEXP |
| VFProcessSwigluGroupQuantVfKernel | CCE | 2 | 32 | 64 | R1 | floa | 72 | 147 | 121 | 21 | 0.28 | 0.53 | LNEXP |
| VFProcessSwigluMxFp8InvScaleVfKernel | CCE | 1 | 128 | 128 | R2 | half | 65 | 123 | 89 | 29 | 0.24 | 1.44 | LNEXP |
| VFProcessSwigluMxFp8InvScaleVfKernel | CCE | 2 | 128 | 128 | R2 | half | 70 | 143 | 95 | 43 | 0.44 | 2.69 | LNEXP |
| VFProcessSwigluVfKernel | CCE | 1 | 64 | 128 | R1 | half | 68 | 96 | 66 | 25 | 0.17 | 0.97 | LNEXP |
| VFProcessSwigluVfKernel | CCE | 2 | 64 | 128 | R1 | half | 76 | 103 | 71 | 27 | 0.31 | 1.8 | LNEXP |
| VFProcessSwigluVfQuantKernel | CCE | 1 | 64 | 128 | R1 | half | 68 | 126 | 74 | 47 | 0.18 | 0.86 | LNEXP |
| VFProcessSwigluVfQuantKernel | CCE | 1 | 64 | 64 | R2 | floa | 64 | 94 | 68 | 21 | 0.15 | 0.94 | LNEXP |
| VFProcessSwigluVfQuantKernel | CCE | 2 | 48 | 128 | R1 | half | 76 | 106 | 80 | 21 | 0.33 | 1.2 | LNEXP |
| VFShiftVectorKernel | CCE | 2 | 64 | 64 | R2 | floa | 58 | 58 | 32 | 21 | 0.38 | 4.0 | CMP |
| VFShiftVectorKernel | CCE | 3 | 48 | 64 | R1 | floa | 75 | 63 | 37 | 21 | 0.57 | 3.89 | CMP |
| VFShiftVectorKernel | CCE | 4 | 64 | 64 | R2 | floa | 82 | 66 | 40 | 21 | 0.7 | 6.4 | CMP |
| VFSwiGluKernel | CCE | 1 | 64 | 64 | R2 | floa | 64 | 90 | 60 | 25 | 0.13 | 1.07 | LNEXP |
| VFSwiGluKernel | CCE | 1 | 64 | 128 | R1 | half | 68 | 96 | 66 | 25 | 0.17 | 0.97 | LNEXP |
| VFSwiGluQuantKernel | CCE | 1 | 64 | 64 | R2 | floa | 64 | 90 | 64 | 21 | 0.12 | 1.0 | LNEXP |
| VFSwiGluQuantKernel | CCE | 1 | 64 | 128 | R1 | half | 68 | 96 | 70 | 21 | 0.16 | 0.91 | LNEXP |
| VFSwiGluQuantKernel | CCE | 1 | 128 | 64 | R3 | floa | 68 | 95 | 69 | 21 | 0.23 | 1.86 | LNEXP |
| VFSwiGluQuantKernel | CCE | 2 | 48 | 64 | R1 | floa | 68 | 95 | 69 | 21 | 0.23 | 1.39 | LNEXP |
| VFSwiGluQuantKernel | CCE | 2 | 48 | 128 | R1 | half | 76 | 103 | 77 | 21 | 0.29 | 1.25 | LNEXP |
| VecMinPairKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 52 | 26 | 21 | 0.15 | 2.46 | MEM-L |
| VecMinPairKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 52 | 23 | 24 | 0.17 | 2.78 | MEM-L |
| VectorBinaryCceKernel | CCE | 1 | 64 | 64 | R2 | floa | 59 | 56 | 25 | 26 | 0.44 | 2.56 | MEM-S |
| VectorBinaryCceKernel | DSL | 1 | 64 | 64 | R2 | floa | 59 | 57 | 26 | 26 | 0.42 | 2.46 | MEM-S |
| VectorUnaryCceKernel | CCE | 1 | 64 | 64 | R2 | floa | 64 | 63 | 33 | 25 | 0.27 | 1.94 | MEM-S |
| VfSoftmaxExpSubVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 62 | 64 | 38 | 21 | 0.11 | 1.68 | LNEXP |
| VfSoftmaxExpSubVfKernel | CCE | 1 | 64 | 128 | R1 | half | 64 | 73 | 47 | 21 | 0.15 | 1.36 | LNEXP |
| VfTopk16GatherVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 76 | 74 | 786 | 21 | 0.16 | 0.08 | CMP |
| VfTopk16GatherVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 78 | 48 | 25 | 0.12 | 1.33 | MEM-L |
| VfTopk16GatherVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 71 | 42 | 24 | 0.07 | 1.52 | MEM-L |
| VfTopk16GatherVfKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 53 | 24 | 24 | 0.12 | 2.67 | MEM-L |
| VmulscvtKernel | CCE | 1 | 64 | 64 | R2 | floa | 55 | 54 | 25 | 24 | 0.12 | 2.56 | MEM-L |
| VmulscvtKernel | DSL | 1 | 64 | 64 | R2 | floa | 55 | 54 | 28 | 21 | 0.11 | 2.29 | MEM-L |
| WeightQuantBmmV2BlockStoreVfKernel | CCE | 1 | 256 | 256 | R2 | uint | 55 | 50 | 22 | 23 | 0.09 | 11.64 | MEM-L |
| clippedSwigluKernel | CCE | 1 | 64 | 64 | R2 | floa | 64 | 140 | 68 | 67 | 0.22 | 0.94 | LNEXP |
| clippedSwigluKernel | CCE | 1 | 64 | 128 | R1 | half | 68 | 108 | 76 | 27 | 0.22 | 0.84 | LNEXP |
| clippedSwigluKernel | CCE | 1 | 128 | 64 | R3 | floa | 78 | 100 | 74 | 21 | 0.41 | 1.73 | LNEXP |
| clippedSwigluKernel | CCE | 1 | 128 | 128 | R2 | half | 76 | 114 | 79 | 30 | 0.42 | 1.62 | LNEXP |
| clippedSwigluKernel | DSL | 1 | 64 | 64 | R2 | floa | 66 | 92 | 60 | 27 | 0.28 | 1.07 | LNEXP |
| clippedSwigluKernel | DSL | 1 | 64 | 128 | R1 | half | 68 | 98 | 66 | 27 | 0.3 | 0.97 | LNEXP |
| clippedSwigluKernel | DSL | 1 | 128 | 64 | R3 | floa | 70 | 98 | 64 | 29 | 0.44 | 2.0 | LNEXP |
| clippedSwigluKernel | DSL | 1 | 128 | 128 | R2 | half | 76 | 135 | 100 | 30 | 0.36 | 1.28 | LNEXP |
| confusionSoftmaxGradArKernel | CCE | 1 | 64 | 128 | R1 | half | 68 | 91 | 65 | 21 | 0.15 | 0.98 | CMP |
| confusionSoftmaxGradArKernel | CCE | 1 | 64 | 64 | R2 | floa | 67 | 84 | 58 | 21 | 0.12 | 1.1 | CMP |
| confusionSoftmaxGradArKernel | CCE | 1 | 128 | 128 | R2 | half | 72 | 99 | 73 | 21 | 0.27 | 1.75 | CMP |
| confusionSoftmaxGradArKernel | CCE | 1 | 128 | 64 | R3 | floa | 71 | 91 | 65 | 21 | 0.28 | 1.97 | CMP |
| confusionSoftmaxGradArKernel | CCE | 2 | 48 | 128 | R1 | half | 71 | 93 | 67 | 21 | 0.3 | 1.43 | CMP |
| confusionSoftmaxGradArKernel | CCE | 2 | 48 | 64 | R1 | floa | 69 | 86 | 60 | 21 | 0.23 | 1.6 | CMP |
| confusionSoftmaxGradArKernel | CCE | 2 | 96 | 64 | R3 | floa | 77 | 95 | 69 | 21 | 0.52 | 2.78 | CMP |
| confusionSoftmaxGradArKernel | DSL | 1 | 64 | 128 | R1 | half | 68 | 88 | 58 | 25 | 0.16 | 1.1 | CMP |
| deintlvF16Kernel | CCE | 1 | 256 | 128 | R3 | half | 62 | 99 | 64 | 30 | 0.44 | 4.0 | CMP |
| deintlvF16Kernel | CCE | 1 | 512 | 128 | R3 | half | 90 | 126 | 100 | 21 | 0.6 | 5.12 | CMP |
| deintlvF16Kernel | DSL | 1 | 256 | 128 | R3 | half | 56 | 55 | 25 | 25 | 0.32 | 10.24 | MEM-L |
| deintlvF16Kernel | DSL | 1 | 512 | 128 | R3 | half | 58 | 57 | 26 | 26 | 0.62 | 19.69 | MEM-L |
| intWiden2Kernel | CCE | 1 | 128 | 64 | R3 | floa | 56 | 95 | 36 | 54 | 0.17 | 3.56 | MEM-L |
| intWiden2Kernel | CCE | 1 | 256 | 64 | R3 | floa | 58 | 66 | 36 | 25 | 0.33 | 7.11 | MEM-L |
| intWiden2Kernel | DSL | 1 | 128 | 64 | R3 | floa | 58 | 101 | 40 | 56 | 0.35 | 3.2 | SLIDE |
| intWiden2Kernel | DSL | 1 | 256 | 64 | R3 | floa | 62 | 117 | 82 | 30 | 0.39 | 3.12 | SLIDE |
| intWidenKernel | CCE | 1 | 128 | 64 | R3 | floa | 56 | 87 | 28 | 54 | 0.21 | 4.57 | MEM-L |
| intWidenKernel | CCE | 1 | 256 | 64 | R3 | floa | 58 | 61 | 32 | 24 | 0.38 | 8.0 | MEM-L |
| intWidenKernel | DSL | 1 | 128 | 64 | R3 | floa | 56 | 88 | 30 | 53 | 0.33 | 4.27 | MEM-L |
| intWidenKernel | DSL | 1 | 256 | 64 | R3 | floa | 58 | 91 | 58 | 28 | 0.41 | 4.41 | MEM-L |
| narrowIntKernel | CCE | 1 | 128 | 128 | R2 | half | 58 | 72 | 46 | 21 | 0.41 | 2.78 | CMP |
| narrowIntKernel | CCE | 1 | 256 | 128 | R3 | half | 72 | 94 | 54 | 35 | 0.7 | 4.74 | CMP |
| quantKernel | CCE | 1 | 64 | 128 | R1 | half | 56 | 96 | 39 | 52 | 0.26 | 1.64 | CMP |
| quantKernel | CCE | 1 | 64 | 128 | R1 | half | 58 | 71 | 39 | 27 | 0.31 | 1.64 | CMP |
| quantKernel | CCE | 1 | 128 | 128 | R2 | half | 58 | 71 | 45 | 21 | 0.42 | 2.84 | CMP |
| quantKernel | CCE | 1 | 128 | 128 | R2 | half | 62 | 76 | 41 | 30 | 0.56 | 3.12 | CMP |
| rotaryKernel | CCE | 1 | 128 | 128 | R2 | half | 60 | 161 | 62 | 94 | 0.35 | 2.06 | CMP |
| rotaryKernel | CCE | 1 | 256 | 128 | R3 | half | 66 | 108 | 73 | 30 | 0.6 | 3.51 | CMP |
| softmaxUnrollKernel | CCE | 1 | 256 | 64 | R3 | floa | 81 | 152 | 117 | 30 | 0.38 | 2.19 | LNEXP |
| softmaxUnrollKernel | CCE | 1 | 512 | 64 | R3 | floa | 97 | 174 | 138 | 31 | 0.64 | 3.71 | LNEXP |
| splitCastKernel | CCE | 1 | 128 | 128 | R2 | half | 58 | 79 | 48 | 26 | 0.25 | 2.67 | CMP |
| splitCastKernel | CCE | 1 | 256 | 128 | R3 | half | 62 | 96 | 50 | 41 | 0.48 | 5.12 | CMP |
| swigluIntlvKernel | CCE | 1 | 64 | 128 | R1 | half | 57 | 64 | 34 | 25 | 0.24 | 1.88 | CMP |
| swigluIntlvKernel | CCE | 1 | 128 | 128 | R2 | half | 59 | 83 | 37 | 41 | 0.41 | 3.46 | CMP |

</details>

## Methodology

- **Bound**: per-iter = max(load,store,compute) from instruction mix (Omar §4).
- **IPC** = RVEC EX instructions / VF_compute cycles (max 2.0 = dual-issue).
- **EPC** = elements / VF_compute cycles (roof: 128 fp32 / 256 fp16 / 512 int8).
- **Shape rules**: R1(cols<VL) R2(cols=VL) R3(cols>VL); rows=8,16.
- **VL**: 64(fp32) 128(fp16/bf16) 256(int8).
- **Sources**: local α1 (CCE+DSL), b10 β2 (CCE grid), ecs α1 (DSL grid).
- **Col-loop**: CCE kernels got a col-loop variant for cols>VL; DSL handles natively (VMI tiles).
- **Truncated cases** (camodel crash/timeout) excluded from tables.
