# TPU LLO Push/Pop Instruction Insertion Analysis

## Summary

The `vmatpush`/`vpop` instructions are the **native LLO assembly** representation of matrix operations for the TPU's MXU (Matrix eXecution Unit). This document traces which compiler pass introduces them.

## Key Finding

**Pass: `finalize-llo`** (Mosaic Pass 12)

The transformation happens in **two stages**:

### Stage 1: Mosaic `tpu.matmul` → LLO MLIR ops (Pass 10: `lower-to-llo`)

```
tpu.matmul %A, %B, %C → 
  llo.vmatprep.subr  (prepare right operand)
  llo.vlatchi        (latch input to MXU)
  llo.vmatmul.mubr   (matrix multiply)
  llo.vmatres        (get result from MRF)
```

### Stage 2: LLO MLIR ops → Native LLO assembly (Pass 12: `finalize-llo` → LLO backend)

```
llo.vmatprep.subr  → implicit (folded)
llo.vlatchi        → vmatpush1/vmatpush2 (push to MSRA input buffer)
llo.vmatmul.mubr   → vmatmul.mubr        (execute on MXU)
llo.vmatres        → vpop.f32.mrf        (pop from MRF output register file)
```

## Evidence from Splash Attention LLO Dumps

### Mosaic Pass 10 (`post-lower-to-llo`) — 896 matmul ops

```mlir
"llo.vmatprep.mubr"(%3) <{data_format = #llo.matmul_data_format<bf16>, ...}> : (vector<8x128x2xbf16>) -> ()
"llo.vmatmul.mubr"(%2051) <{data_format = #llo.matmul_data_format<bf16>, ...}> : (vector<8x128x2xbf16>) -> ()
%2244 = "llo.vmatres"() <{data_format = #llo.matmul_data_format<bf16>, ...}> : () -> vector<8x128xf32>
```

### Native LLO Pass 01 (`pre-auto-mxu-assigner`) — Same ops as native instructions

```asm
%1238 = vmatpush1.bf16.xpose.msra.mxu0 %v1164   ; Push LHS to MXU0 MSRA
%1254 = vmatpush2.bf16.xpose.msra.mxu0 %v1188   ; Push RHS to MXU0 MSRA
%1270 = vmatmul.mubr.bf16.gmra.mxu0 %v1047      ; Execute matmul
%v1271 = vpop.f32.mrf.mxu0                       ; Pop result from MRF
```

## Instruction Semantics

| Native LLO | MLIR LLO | Description |
|------------|----------|-------------|
| `vmatpush1` | `llo.vlatchi variant=1` | Push left operand to MXU MSRA buffer |
| `vmatpush2` | `llo.vlatchi variant=2` | Push right operand to MXU MSRA buffer |
| `vmatmul.mubr` | `llo.vmatmul.mubr` | Execute matrix multiply (128×128 tiles) |
| `vpop.f32.mrf` | `llo.vmatres` | Pop f32 result from MRF (Matrix Result File) |

## TPU MXU Architecture Context

```
                    ┌─────────────┐
   VMEM ──vmatpush1→│ MSRA        │ (Matrix Staging Register Array - input buffer)
   VMEM ──vmatpush2→│   128×128   │
                    └──────┬──────┘
                           │
                    ┌──────▼──────┐
                    │   MXU Core  │ (Systolic array)
                    │   128×128   │
                    └──────┬──────┘
                           │
                    ┌──────▼──────┐
   VMEM ←───vpop────│ MRF         │ (Matrix Result File - output buffer)
                    │   128×128   │
                    └─────────────┘
```

## Full Pass Pipeline

### Mosaic Passes (MLIR)
1. `original` — High-level Pallas ops
2. `infer-memref-layout` — Layout inference
3. `infer-memref-space` — Memory space assignment
4. `canonicalize-mosaic` — Canonicalization
5. `infer-vector-layout` — T(8,128) tile annotation
6. `relayout-insertion` — Insert relayout ops
7. `apply-vector-layout` — Apply layouts, still `tpu.matmul`
8. **`lower-to-llo`** — `tpu.matmul` → `llo.vmatprep/vmatmul/vmatres`
9. `eliminate-llo-extensions` — Cleanup
10. **`finalize-llo`** — MLIR → Native LLO (handoff to backend)

### Native LLO Passes (Closed-source backend)
1. `pre-auto-mxu-assigner` — **First native LLO with vmatpush/vpop**
2. `original` → `invert-loops` → `CP` → ...
3. `MXU-assigner` — Assign ops to MXU0/MXU1
4. `decomposer` → `if-conversion` → `cssa`
5. ... (many optimization passes)
6. `bundle-packing-post-ra` — VLIW scheduling
7. `code-generation` — Final binary

## Key Files

Source: `justabyte/tpu_pallas_post/compiler_dump/`
- `kernel_mosaic/...-0010-...-post-lower-to-llo.txt` — MLIR LLO ops
- `kernel_llo/...-01-pre-auto-mxu-assigner.txt` — Native vmatpush/vpop

## Instruction Count Evolution

| Pass | vmatpush/vpop count |
|------|---------------------|
| Mosaic pass 08 (apply-vector-layout) | 4 (tpu.matmul) |
| Mosaic pass 10 (lower-to-llo) | 896 (llo.vmat* ops) |
| Native LLO pass 01 | 896 (vmatpush/vpop) |

The 4→896 expansion happens because each `tpu.matmul(512×256, 256×256)` becomes multiple 128×128 tile operations.

## Conclusion

**vmatpush/vpop are inserted by the `finalize-llo` pass** (Mosaic pass 12), which converts MLIR LLO dialect ops to native LLO assembly format. The closed-source LLO backend then takes over from pass 01 onward.

The actual instruction selection happens in `lower-to-llo` (pass 10), but the native assembly naming (`vmatpush` instead of `llo.vlatchi`) is only visible after `finalize-llo`.

## Sync/Barrier Instructions in Final VLIW Bundles

The MXU interface is remarkably clean — **no explicit sync between push and pop for MXU operations**!

### Sync Instructions Present

| Instruction | Purpose |
|------------|---------|
| `dma.done.wait` | Wait for DMA transfer completion (HBM↔VMEM) |
| `vsyncadd` | Add to sync flag (release semaphore) |
| `vsyncpa` | Put-await sync flag (acquire semaphore) |
| `sfence` | Scalar fence |

### Key Observation: MXU Operations are Fire-and-Forget

The MXU operations follow a **pipelined, latency-hiding** model:
1. `vmatpush` streams data into MSRA — **no wait**
2. `vmatprep` prepares right operand — **no wait**  
3. `vmatmul` triggers computation — **no wait**
4. `vpop` reads result from MRF — **implicit sync via pipeline**

The hardware handles synchronization internally through:
- **MSRA** (Matrix Staging Register Array) input buffers
- **MRF** (Matrix Result File) output registers
- **Pipeline interlocks** between stages

### VLIW Bundle Examples



### DMA Synchronization

DMA operations are the **only** explicit sync points:


### Architecture Insight

This is fundamentally different from CPU SIMD or even GPU:
- **No barriers between MXU ops** — hardware handles data hazards
- **Sync flags only for DMA** — HBM bandwidth is the bottleneck
- **Two MXUs run independently** — mxu0 and mxu1 in parallel

The compiler (LLO) schedules everything assuming:
- Push-to-matmul latency is fixed and known
- Matmul-to-pop latency is fixed and known
- DMA latency is variable and needs explicit waits

This enables the **incredibly dense VLIW packing** seen in the final bundles.

## Sync/Barrier Instructions in Final VLIW Bundles

The MXU interface is remarkably clean — **no explicit sync between push and pop for MXU operations**!

### Sync Instructions Present

| Instruction | Purpose |
|------------|---------|
| `dma.done.wait` | Wait for DMA transfer completion (HBM↔VMEM) |
| `vsyncadd` | Add to sync flag (release semaphore) |
| `vsyncpa` | Put-await sync flag (acquire semaphore) |
| `sfence` | Scalar fence |

### Key Observation: MXU Operations are Fire-and-Forget

The MXU operations follow a **pipelined, latency-hiding** model:
1. `vmatpush` streams data into MSRA — **no wait**
2. `vmatprep` prepares right operand — **no wait**  
3. `vmatmul` triggers computation — **no wait**
4. `vpop` reads result from MRF — **implicit sync via pipeline**

The hardware handles synchronization internally through:
- **MSRA** (Matrix Staging Register Array) input buffers
- **MRF** (Matrix Result File) output registers
- **Pipeline interlocks** between stages

### VLIW Bundle Examples

```
Bundle 0x17b: Push LHS, prep RHS, load from VMEM — all parallel!
{ %7099 = vmatprep.mubr.bf16.mxu1 %v6573
  %4579 = vmatpush1.msra.mxu0 %v6682  
  %v6939 = vld [vmem:[%s8883 + $0x8]]
}

Bundle 0x203: Pop result AND start next matmul in same cycle!
{ %v1271 = vpop.f32.mrf.mxu0
  %7066 = vmatmul.mubr.bf16.gmra.mxu0 %v6596
}
```

### DMA Synchronization

DMA operations are the **only** explicit sync points:
```
0xb9: { dma.done.wait %s454, 4096 }   -- Wait for HBM→VMEM
0xba: { vsyncadd %s454, 4294963200 }  -- Release sync flag
```

### Architecture Insight

This is fundamentally different from CPU SIMD or even GPU:
- **No barriers between MXU ops** — hardware handles data hazards
- **Sync flags only for DMA** — HBM bandwidth is the bottleneck
- **Two MXUs run independently** — mxu0 and mxu1 in parallel

The compiler (LLO) schedules everything assuming:
- Push-to-matmul latency is fixed and known
- Matmul-to-pop latency is fixed and known
- DMA latency is variable and needs explicit waits

This enables the **incredibly dense VLIW packing** seen in the final bundles.
