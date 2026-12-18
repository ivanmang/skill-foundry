# TPU Pallas → LLO Compilation Pipeline

Pre-captured IR dumps from Patrick Toulme's justabyte repo, showing the full
compilation pipeline for **Splash Attention** (Flash Attention on TPU).

Source: https://github.com/patrick-toulme/justabyte/tree/main/tpu_pallas_post

## Compilation Pipeline

```
Pallas Python DSL
       ↓
    Mosaic IR (MLIR dialect with #tpu.memory_space)
       ↓
    LLO (Low-Level Optimizer) - ~80 passes
       ↓
    Final Bundles (scheduled instructions)
       ↓
    TPU Binary
```

## Files in This Directory

| File | Stage | Description |
|------|-------|-------------|
| `01_mosaic_original.txt` | Mosaic | MLIR with `tpu.matmul`, `vector.load/store`, memory spaces |
| `02_llo_original.txt` | LLO-02 | Initial LLO with DMA, allocations, loops |
| `03_llo_post_mxu_assigner.txt` | LLO-13 | **Key stage**: MXU ops assigned (`vmatpush3.bf16.xpose.mxu0`) |
| `04_llo_final_bundles.txt` | LLO-79 | Final scheduled bundles with cycle annotations |

## Key Instructions to Look For

### MXU (Matrix Unit) Operations
```llo
%7002 = vmatpush3.bf16.xpose.msra.mxu0 %v6611    // Push matrix with TRANSPOSE flag
%7017 = vmatprep.mubr.bf16.mxu0 %v6572          // Prepare accumulator
%7018 = vmatmul.mubr.bf16.vlgmr.msra.gmra.mxu0  // Execute matmul
%v1587 = vpop.f32.mrf.mxu0                       // Pop result from MRF
```

**Key insight**: `vmatpush3.bf16.xpose` has the `.xpose` flag - this fuses the
transpose into the matmul push, avoiding a separate XLU transpose!

### XLU (Transpose Unit) Operations
```llo
%22 = vrot.lane.b32.xlu0 %v21, 1     // Rotate lanes
%v23 = vpop.permute.xlu0 %22         // Pop permuted result
```

XLU is only used for non-matmul transposes. For Q@K^T attention, the transpose
is fused into MXU via `.xpose` flag.

### DMA Operations
```llo
%16 = dma.hbm_to_smem %s0, 16, [#allocation3], [#allocation2]
%7193 = dma.hbm_to_vmem %s393, 4096, %s8692, %s8752
```

### Memory Spaces
- `hbm` - High Bandwidth Memory (off-chip)
- `vmem` - Vector Memory (on-chip SRAM)
- `smem` - Scalar Memory
- `sflag` - Sync flags for DMA coordination
- `mrf` - Matrix Register File (MXU accumulators)

## LLO Pass Pipeline (80 passes)

```
00-fingerprints
01-pre-auto-mxu-assigner
02-original                    ← Initial LLO
03-post-invert-loops
04-post-CP                     ← Copy propagation
05-post-rematerialize-allocations
06-post-simplifier-1
07-post-bf16-coalescing
08-post-mem-to-reg
09-post-allocation-offset-shuffling
10-post-GVN                    ← Global value numbering
11-post-DCE                    ← Dead code elimination
12-post-simplifier-2
13-post-MXU-assigner           ← KEY: MXU instruction assignment
14-post-GVN-2
15-post-DCE-2
16-post-decomposer
17-post-if-conversion
18-post-cssa
19-post-constant-materializer
20-pre-cssa
21-post-cssa
22-critical-path
23-DGO-post-critical-path-scheduler
...
79-final_bundles               ← Final scheduled code
```

## Mosaic IR Example (MLIR)

```mlir
// Memory spaces
%arg5: memref<1x512x128xbf16, #tpu.memory_space<vmem>>

// MatMul with dimension semantics
%25 = tpu.matmul %21, %24, %cst {
  dimension_numbers = #tpu.dot_dimension_numbers<[1], [1], [0], [0], [0, 0, 1, 0], [], []>
} : vector<512x128xbf16>, vector<512x128xbf16>, vector<512x512xf32> -> vector<512x512xf32>

// Online softmax pattern
%37 = vector.multi_reduction <maximumf>, %36, %cst_20 [1]  // max across dim 1
%42 = arith.subf %36, %41 : vector<512x512xf32>            // x - max
%43 = math.exp %42 : vector<512x512xf32>                   // exp(x - max)
%44 = vector.multi_reduction <add>, %43, %cst_21 [1]       // sum(exp)
```

## Dump Flags (for reference)

To generate these dumps on actual TPU hardware:

```python
import os
os.environ["XLA_FLAGS"] = (
    f"--xla_dump_hlo_as_text "
    f"--xla_dump_to={HLO_PATH} "
    f"--xla_dump_hlo_pass_re=.* "
)
os.environ["LIBTPU_INIT_ARGS"] = (
    f"--xla_jf_dump_to={LLO_PATH} "
    f"--xla_jf_dump_hlo_text=true "
    f"--xla_jf_dump_llo_text=true "
    f"--xla_jf_dump_llo_static_gaps=true "
    f"--xla_jf_emit_annotations=true "
    f"--xla_jf_debug_level=2 "
    f"--xla_mosaic_dump_to={MOSAIC_PATH} "
    f"--xla_mosaic_enable_dump_debug_info=true "
)
```

**Note**: These flags only work on actual TPU hardware. The dumps in this
directory were pre-captured from TPU V6e (Trillium).
