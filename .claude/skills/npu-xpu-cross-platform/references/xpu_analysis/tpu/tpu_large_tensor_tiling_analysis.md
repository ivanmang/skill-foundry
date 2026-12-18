# TPU Tiling & Scheduling: Pass-by-Pass Analysis

## Test Case: 128×8192 Softmax (4MB tensor)

This document traces how XLA compiles a large softmax through TPU HLO passes, showing exactly where **tiling** and **scheduling** decisions happen.

```python
# Input: f32[128, 8192] = 4MB (too large for VMEM!)
# Must be tiled to fit T(8,128) = 4KB tiles
def softmax(x):  # x: [128, 8192]
    row_max = jnp.max(x, axis=-1)      # [128]
    x_shifted = x - row_max            # [128, 8192]
    exp_x = jnp.exp(x_shifted)         # [128, 8192]
    row_sum = jnp.sum(exp_x, axis=-1)  # [128]
    return exp_x / row_sum             # [128, 8192]
```

---

## Pass Summary

| Pass # | Pass Name | What It Does |
|--------|-----------|--------------|
| 0018 | Layout_assignment (before) | No tiling annotations yet |
| **0019-0021** | **tpu-tiling-rewriter** | **Adds T(8,128) tile annotations** |
| **0030-0031** | **tpu_fusion** | **Fuses sub+exp+div into kernels** |
| 0044-0046 | final_scheduler | Reorders ops (HLO level) |
| 0050-0052 | Pre_memory_space_assignment | Adds S(1) VMEM annotations |
| after_optimizations | Final HLO | Has copy-start/copy-done for async DMA |

---

## Pass 0018: Before Tiling (No Annotations)

```
ENTRY %main.25 (Arg_0.1: f32[128,8192]) -> f32[128,8192] {
  %Arg_0.1 = f32[128,8192]{1,0} parameter(0)          ; ← No tiling!
  %reduce.8 = f32[128]{0} reduce(%Arg_0.1, -inf)
  %broadcast.12 = f32[128,8192]{1,0} broadcast(%reduce.8)
  %subtract.13 = f32[128,8192]{1,0} subtract(%Arg_0.1, %broadcast.12)
  %exponential.14 = f32[128,8192]{1,0} exponential(%subtract.13)
  %reduce.19 = f32[128]{0} reduce(%exponential.14, 0)
  %broadcast.23 = f32[128,8192]{1,0} broadcast(%reduce.19)
  ROOT %divide.24 = f32[128,8192]{1,0} divide(%exponential.14, %broadcast.23)
}
```

**Observations:**
- Shape annotations are `{1,0}` (row-major layout)
- No `T(8,128)` tiling yet
- No fusion yet — all ops are separate

---

## Pass 0019-0021: tpu-tiling-rewriter ← TILING HAPPENS HERE!

The `tpu-tiling-rewriter` pass adds tile shape annotations:

```
ENTRY %main.25 (Arg_0.1: f32[128,8192]) -> f32[128,8192] {
  %Arg_0.1 = f32[128,8192]{1,0:T(8,128)} parameter(0)  ; ← T(8,128) added!
  %constant.3 = f32[]{:T(128)} constant(-inf)
  %reduce.8 = f32[128]{0:T(128)} reduce(%Arg_0.1, %constant.3)
  %broadcast.12 = f32[128,8192]{1,0:T(8,128)} broadcast(%reduce.8)
  %subtract.13 = f32[128,8192]{1,0:T(8,128)} subtract(...)
  %exponential.14 = f32[128,8192]{1,0:T(8,128)} exponential(...)
  ...
}
```

### What T(8,128) Means

```
Tensor shape: [128, 8192]
Tile shape:   T(8, 128)

Number of tiles: (128/8) × (8192/128) = 16 × 64 = 1024 tiles
Tile size:       8 × 128 × 4 bytes = 4KB per tile

Memory access pattern:
  for row_tile in range(16):      # 128 rows / 8 per tile
    for col_tile in range(64):    # 8192 cols / 128 per tile
      process tile[row_tile, col_tile]  # 4KB fits in VMEM
```

### Why T(8,128)?

- **8 sublanes** × **128 lanes** = TPU v5e's native tile shape
- 8 rows processed in parallel across sublanes
- 128 elements per row processed in parallel across lanes
- Matches the systolic array / vector unit geometry

---

## Pass 0030-0031: tpu_fusion ← FUSION HAPPENS HERE!

After tiling, the fusion pass creates fused computations:

```
; Fusion 1: sub + exp → reduce_sum (exp recomputed!)
%fused_computation.2 (param_0.9: f32[128,8192], param_1.11: f32[128]) -> f32[128] {
  %broadcast.4 = f32[128,8192]{1,0:T(8,128)} broadcast(%param_1.11)
  %subtract.4 = f32[128,8192]{1,0:T(8,128)} subtract(%param_0.9, %broadcast.4)
  %exponential.4 = f32[128,8192]{1,0:T(8,128)} exponential(%subtract.4)  ; ← exp computed
  %constant.4 = f32[]{:T(128)} constant(0)
  ROOT %reduce.0 = f32[128]{0:T(128)} reduce(%exponential.4, %constant.4)
}

; Fusion 2: sub + exp + div (exp recomputed again!)
%fused_computation.1 (param_0.8: f32[128,8192], param_1.10: f32[128], param_2.3: f32[128]) -> f32[128,8192] {
  %broadcast.3 = f32[128,8192]{1,0:T(8,128)} broadcast(%param_2.3)  ; row_max
  %subtract.2 = f32[128,8192]{1,0:T(8,128)} subtract(%param_0.8, %broadcast.3)
  %exponential.2 = f32[128,8192]{1,0:T(8,128)} exponential(%subtract.2)  ; ← exp computed AGAIN
  %broadcast.2 = f32[128,8192]{1,0:T(8,128)} broadcast(%param_1.10)  ; row_sum
  ROOT %divide.0 = f32[128,8192]{1,0:T(8,128)} divide(%exponential.2, %broadcast.2)
}

ENTRY %main.25 {
  %reduce.8 = reduce_max(input)                        ; Stage 1: row_max
  %fusion.1 = fusion(input, reduce.8) → reduce_sum     ; Stage 2: exp + sum (exp computed)
  ROOT %fusion = fusion(input, fusion.1, reduce.8)     ; Stage 3: exp + div (exp REcomputed!)
}
```

### Key Insight: exp() Recomputation Strategy

TPU chooses to **recompute exp() twice** rather than materializing the 4MB intermediate:
- `fusion.1`: computes exp(x - row_max) to get row_sum
- `fusion`: computes exp(x - row_max) AGAIN to get final output

**Why?** Memory traffic vs compute tradeoff:
- Materializing exp_x would cost: 4MB write + 4MB read = 8MB HBM traffic
- Recomputing exp() costs: ~1024 tiles × trivial FLOPs ≈ negligible
- **Compute is cheap, memory is expensive!**

---

## Pass 0044-0046: final_scheduler

Reorders ops at HLO level. Main change: `constant.3` moved to top.

```
ENTRY %main.25 {
  %constant.3 = f32[]{:T(128)} constant(-inf)    ; ← Moved up
  %Arg_0.1 = f32[128,8192]{1,0:T(8,128)} parameter(0)
  %reduce.8 = f32[128]{0:T(128)} reduce(...)
  %fusion.1 = ...
  ROOT %fusion = ...
}
```

This is HLO-level scheduling, not the inner loop scheduling.

---

## Pass 0052+: Memory Space Assignment

Adds `S(1)` annotations for VMEM (on-chip SRAM):

```
%fused_computation.1 (
  param_0.8: f32[128,8192]{1,0:T(8,128)S(1)},  ; ← S(1) = VMEM
  param_1.10: f32[128]{0:T(128)S(1)},
  param_2.3: f32[128]{0:T(128)S(1)}
) -> f32[128,8192]
```

### Memory Spaces

| Annotation | Meaning |
|------------|---------|
| (none) | HBM (off-chip DRAM) |
| `S(1)` | VMEM (on-chip SRAM, ~16MB on v5e) |
| `S(2)` | Scalar memory / control |

---

## Final HLO: Async DMA

The final pass adds async copy operations:

```
ENTRY %main.25 {
  %copy-start = copy-start(%Arg_0.1)           ; ← Start HBM→VMEM DMA
  %reduce.8 = reduce(%Arg_0.1, ...)            ; Overlap with DMA
  %copy-done = copy-done(%copy-start)          ; ← Wait for DMA
  %fusion.1 = fusion(%copy-done, %reduce.8)    ; Use VMEM data
  ROOT %fusion = fusion(%copy-done, ...)
}
```

This enables **double buffering**: while processing tile N, prefetch tile N+1.

---

## What About Inner Loop Scheduling?

**This happens in LLO (Low-Level Optimizer) — closed source!**

The HLO passes we can see only decide:
- ✅ Tile shapes (T(8,128))
- ✅ Op fusion (what goes in each kernel)
- ✅ Memory space assignment (HBM vs VMEM)
- ✅ Async DMA insertion (copy-start/copy-done)

What we CAN'T see (LLO):
- ❌ Inner loop iteration order
- ❌ VPU vs MXU instruction selection
- ❌ VLIW bundle packing
- ❌ Software pipelining schedule

### But We Get Hints!

The `backend_config` contains scheduling hints:

```json
"output_chunk_bound_config": {
  "output_chunk_bound": ["8"]
}
```

This suggests **8 rows per chunk** — the inner loop processes 8 rows at a time, matching the T(8,128) tile's row dimension.

---

## Summary: HLO vs LLO Responsibilities

```
                    HLO Passes (Visible)
┌─────────────────────────────────────────────────────────┐
│  tpu-tiling-rewriter: Tile shape T(8,128)               │
│  tpu_fusion: Op fusion (sub+exp+div)                    │
│  memory_space_assignment: VMEM placement S(1)           │
│  final_scheduler: Op ordering + async DMA               │
│                                                         │
│  output_chunk_bound_config: hints inner loop = 8 rows   │
└─────────────────────────────────────────────────────────┘
                           ↓
                    LLO Passes (Closed)
┌─────────────────────────────────────────────────────────┐
│  Inner loop code generation                             │
│  VPU instruction selection                              │
│  VLIW bundle packing                                    │
│  Software pipelining                                    │
│  Register allocation                                    │
└─────────────────────────────────────────────────────────┘
```

---

## Appendix: Full Pass List (Softmax Module)

```
0018  Layout_assignment.before_layout-assignment     ; No tiling yet
0019  tpu-tiling-rewriter.before_tiling_rewriter     ; Start tiling
0020  tpu-tiling-rewriter.after_tiling_propagation   ; T(8,128) added
0021  tpu-tiling-rewriter.after_tiling_conversion_copy_insertion
0030  Main_fusion.before_tpu_fusion                  ; Before fusion
0031  Main_fusion.after_tpu_fusion                   ; Fused computations created
0035  tpu-loop-fusion-enhancer                       ; Additional fusion opts
0044  final_scheduler.before                         ; Before scheduling
0045  final_scheduler.after_hlo-memory-scheduler     ; After scheduling
0050  Pre_memory_space_assignment                    ; Before VMEM assignment
0052  Pre_memory_space_assignment.after_plumb-vmem-info  ; S(1) annotations
      after_optimizations                            ; Final HLO with async DMA
```

---

## Key Takeaways

1. **tpu-tiling-rewriter** (Pass 0019-0021): Adds `T(8,128)` annotations
2. **tpu_fusion** (Pass 0030-0031): Creates fused kernels, decides recomputation
3. **Memory space assignment** (Pass 0050-0052): Assigns VMEM `S(1)`
4. **LLO** (closed): Inner loop scheduling, VLIW packing

**For custom NPU**: You need equivalents of passes 1-3. LLO-equivalent (inner loop scheduling) can use TPC-style LLVM passes or custom codegen.
