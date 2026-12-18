# PyPTO IR Compilation Pipeline Report

## Overview

This report documents the PyPTO IR compilation pipeline, focusing on the **loop splitting and interchange** passes that prepare code for PTOAS (PTO Assembler) compilation.

## Compilation Stages

```
Frontend PL DSL
    │
    ▼
00_frontend.py              ← Original PL code with pl.range/pl.parallel/pl.auto_incore
    │
    ▼
01_after_UnrollLoops.py
02_after_CtrlFlowTransform.py
03_after_ConvertToSSA.py    ← SSA form with __ssa_v0, __iter_v1, __rv_v2 naming
04_after_NormalizeStmtStructure.py
05_after_FlattenCallExpr.py
    │
    ▼
06_after_SplitChunkedLoops.py   ← KEY: Splits `chunk=N` loops into nested outer/inner
    │
    ▼
07_after_InterchangeChunkLoops.py  ← KEY: Hoists outers, wraps inners in `with pl.incore()`
    │
    ▼
08-10 OutlineHierarchy/InCore/ClusterScopes
    │
    ▼
11_after_ConvertTensorToTileOps.py  ← Tensor ops → Tile ops with Mem.Vec/Mat/Acc
    │
    ▼
12-17 FlattenTileNdTo2D, InferMemorySpace, ExpandMixedKernel
    │
    ▼
18-22 InitMemRef, MemoryReuse, AllocateMemoryAddr
    │
    ▼
.pto (MLIR PTO IR)  → PTOAS → .cpp (CCE)
```

---

## Key Pass: SplitChunkedLoops

### Original PL Call
```python
with pl.auto_incore():
    for ob in pl.parallel(80, chunk=4):  # 80 iterations, 4 per chunk
        q0 = ob * 64
        # compute q_proj chunk...
        q_proj = pl.tensor.assemble(q_proj, result, [b0, q0])
```

### After SplitChunkedLoops (Pass 06)
```python
# Split into outer (20 chunks) × inner (4 iterations per chunk)
for ob__co_idx_v0, (q_proj__co_iter_v3,) in pl.parallel(20, init_values=(q_proj,)):
    for ob__ci_idx_v0, (q_proj__ci_iter_v3,) in pl.parallel(4, init_values=(q_proj__co_iter_v3,)):
        q0 = (0 + (ob__co_idx_v0 * 4 + ob__ci_idx_v0) * 1) * 64
        # compute...
        q_proj__ci_rv_v3 = pl.yield_(q_proj__ssa_v5)
    q_proj__co_rv_v3 = pl.yield_(q_proj__ci_rv_v3)
```

### Naming Convention
| Suffix | Meaning |
|--------|---------|
| `__co_` | chunk_outer |
| `__ci_` | chunk_inner |
| `__cr_` | chunk_remainder |
| `__idx_v0` | loop index |
| `__iter_v1` | iter_arg (input to loop body) |
| `__rv_v2` | return var (output from yield) |
| `__ssa_v3` | SSA version |

---

## Key Pass: InterchangeChunkLoops

### Before Interchange
```python
# Structure: i_out → i_in → j_out → j_in → body
for i__co_idx_v0 in pl.range(2):        # ChunkOuter
    for i__ci_idx_v0 in pl.parallel(4): # ChunkInner (parallel)
        for j__co_idx_v0 in pl.range(3):        # ChunkOuter
            for j__ci_idx_v0 in pl.parallel(4): # ChunkInner (parallel)
                body
```

### After Interchange (Pass 07)
```python
# Structure: i_out → j_out → InCore{ i_in → j_in → body }
for i__co_idx_v0 in pl.range(2):
    for j__co_idx_v0 in pl.range(3):
        with pl.incore():  # ← InCore scope inserted!
            for i__ci_idx_v0 in pl.parallel(4):
                for j__ci_idx_v0 in pl.parallel(4):
                    body
```

### Key Transformation Rules
1. **All ChunkOuter loops** hoisted to top
2. **All ChunkInner loops** (must be `Parallel`) grouped inside `InCore` scope
3. **Iter_args** renamed with `_lN_` suffix (loop level N)
4. **AutoInCore scope consumed** and replaced with explicit `InCore`

---

## Real Example: Qwen3 Q Projection

### Original PL (Frontend)
```python
with pl.auto_incore():
    for b0 in pl.range(0, 16, 4):  # batch loop, step 4
        inv_rms_tile = pl.tensor.slice(inv_rms, [4, 1], [b0, 0])
        for ob in pl.parallel(80, chunk=4):  # 80 output blocks, 4 per chunk
            q0 = ob * 64
            q_acc = pl.tensor.muls(q_acc, 0.0)
            for kb in pl.range(20):  # 20 K blocks (5120/256)
                k0 = kb * 256
                x_chunk = pl.tensor.slice(hidden_states, [4, 256], [b0, k0])
                gamma = pl.tensor.slice(input_rms_weight, [1, 256], [0, k0])
                normed = pl.tensor.col_expand_mul(
                    pl.tensor.row_expand_mul(x_chunk, inv_rms_tile), gamma
                )
                wq_chunk = pl.tensor.slice(wq, [256, 64], [k0, q0])
                q_acc = pl.tensor.add(q_acc, pl.tensor.matmul(normed, wq_chunk))
            q_proj = pl.tensor.assemble(q_proj, q_acc, [b0, q0])
```

### After SplitChunkedLoops (Pass 06)
```python
for b0__idx_v0, (k_proj__iter_v1, q_proj__iter_v1, v_proj__iter_v1) in pl.range(0, 16, 4, init_values=(k_proj, q_proj, v_proj)):
    inv_rms_tile = pl.tensor.slice(inv_rms, [4, 1], [b0__idx_v0, 0])
    
    # pl.parallel(80, chunk=4) → outer(20) × inner(4)
    for ob__co_idx_v0, (q_proj__co_iter_v3,) in pl.parallel(20, init_values=(q_proj__iter_v1,)):
        for ob__ci_idx_v0, (q_proj__ci_iter_v3,) in pl.parallel(4, init_values=(q_proj__co_iter_v3,)):
            q0 = (0 + (ob__co_idx_v0 * 4 + ob__ci_idx_v0) * 1) * 64  # ← Reconstructed index
            q_acc = pl.tensor.muls(q_acc, 0.0)
            for kb__idx_v0_1, (q_acc__iter_v2,) in pl.range(20, init_values=(q_acc,)):
                # ... inner loop unchanged
                q_acc__rv_v3 = pl.yield_(q_acc__ssa_v4)
            q_proj__ssa_v5 = pl.tensor.assemble(q_proj__ci_iter_v3, q_acc__rv_v3, [b0__idx_v0, q0])
            q_proj__ci_rv_v3 = pl.yield_(q_proj__ssa_v5)
        q_proj__co_rv_v3 = pl.yield_(q_proj__ci_rv_v3)
```

### After InterchangeChunkLoops (Pass 07)
```python
for b0__idx_v0, (...) in pl.range(0, 16, 4, init_values=(...)):
    inv_rms_tile = pl.tensor.slice(inv_rms, [4, 1], [b0__idx_v0, 0])
    
    # Outer loop stays outside InCore
    for ob__co_idx_v0, (q_proj__co_l0_iter_v3,) in pl.parallel(20, init_values=(q_proj__iter_v1,)):
        with pl.incore():  # ← InCore scope wraps inner parallel loop
            for ob__ci_idx_v0, (q_proj__co_l1_iter_v3,) in pl.parallel(4, init_values=(q_proj__co_l0_iter_v3,)):
                q0 = (0 + (ob__co_idx_v0 * 4 + ob__ci_idx_v0) * 1) * 64
                # ... compute
                q_proj__co_l1_rv_v3 = pl.yield_(q_proj__ssa_v5)
        q_proj__co_l0_rv_v3 = pl.yield_(q_proj__co_l1_rv_v3)
```

### After ConvertTensorToTileOps (Pass 11)
```python
@pl.function(type=pl.FunctionType.InCore)
def qwen3_decode_layer_incore_1(self, b0__idx_v0, hidden_states, input_rms_weight, 
                                 inv_rms_tile, ob__co_idx_v0, q_proj__co_l0_iter_v3, wq):
    inv_rms_tile__tile: pl.Tile[[4, 1], pl.FP32, pl.Mem.Vec] = pl.tile.load(inv_rms_tile, ...)
    
    for ob__ci_idx_v0, (q_proj__co_l1_iter_v3,) in pl.parallel(4, ...):
        q_acc__tile: pl.Tile[[4, 64], pl.FP32, pl.Mem.Vec] = pl.tile.create(...)
        q_acc__tile_1 = pl.tile.muls(q_acc__tile, 0.0)
        
        for kb__idx_v0, (q_acc__iter_v2,) in pl.range(20, init_values=(q_acc__tile_1,)):
            x_chunk__tile: pl.Tile[[4, 256], pl.BF16, pl.Mem.Vec] = pl.tile.load(...)
            gamma__tile: pl.Tile[[1, 256], pl.FP32, pl.Mem.Vec] = pl.tile.load(...)
            wq_chunk__tile: pl.Tile[[256, 64], pl.BF16, pl.Mem.Mat] = pl.tile.load(...)
            
            t__tile: pl.Tile[[4, 64], pl.FP32, pl.Mem.Acc] = pl.tile.matmul(...)  # → Acc memory
            q_acc__tile_2: pl.Tile[[4, 64], pl.FP32, pl.Mem.Vec] = pl.tile.add(...)  # → Vec memory
            q_acc__rv_v3 = pl.yield_(q_acc__tile_2)
        
        q_proj__tile = pl.tile.store(q_acc__rv_v3, [b0__idx_v0, q0], q_proj__co_l1_iter_v3)
        q_proj__co_l1_rv_v3 = pl.yield_(q_proj__tile)
    return q_proj__co_l1_rv_v3
```

---

## Memory Space Assignment

After `ConvertTensorToTileOps`, each tile has explicit memory space:

| Memory | Purpose | Size (A5) |
|--------|---------|-----------|
| `pl.Mem.Vec` (UB) | Vector compute buffers | 248 KB |
| `pl.Mem.Mat` (L1) | Matrix weights | 512 KB |
| `pl.Mem.Acc` (L0C) | Accumulator (matmul output) | 256 KB |

---

## Final .pto Output (Simple Add Example)

```mlir
module attributes {pto.target_arch = "a5"} {
  func.func @add_kernel(%arg0: !pto.ptr<f32>, %arg1: !pto.ptr<f32>, %arg2: !pto.ptr<f32>) 
      attributes {pto.kernel_kind = #pto.kernel_kind<vector>} {
    
    // Tile allocations
    %tile_a = pto.alloc_tile addr = %c0i : !pto.tile<64x64xf32, ...>
    %tile_b = pto.alloc_tile addr = %c16384 : !pto.tile<64x64xf32, ...>
    %tile_c = pto.alloc_tile addr = %c0i : !pto.tile<64x64xf32, ...>  // Memory reuse!
    
    // Tensor views
    %view_a = pto.make_tensor_view %arg0, shape<1,1,1,64,64>, stride<4096,4096,4096,64,1>
    %view_b = pto.make_tensor_view %arg1, ...
    %view_c = pto.make_tensor_view %arg2, ...
    
    // Tile operations
    pto.tload %tile_a, %view_a : ...
    pto.tload %tile_b, %view_b : ...
    pto.tadd %tile_c, %tile_a, %tile_b : ...
    pto.tstore %view_c, %tile_c : ...
    
    return
  }
}
```

---

## Key Observations

### 1. Loop Tiling for Memory Hierarchy
The `chunk=N` parameter controls tile size for fitting in on-chip memory:
- Outer loop: Iterates over tiles (orchestration level)
- Inner loop: Parallel iteration within tile (compute level, wrapped in `InCore`)

### 2. SSA with Iter_args Threading
Loop-carried values use `init_values` → `iter_args` → `yield` → `return_vars`:
```python
for i, (x__iter_v1,) in pl.range(N, init_values=(x__ssa_v0,)):
    x__ssa_v2 = compute(x__iter_v1)
    x__rv_v1 = pl.yield_(x__ssa_v2)
# x__rv_v1 available after loop
```

### 3. Memory Reuse Optimization
The `MemoryReuse` pass (Pass 20) allows output tiles to reuse input tile addresses after consumption. This caused incorrect results in CPU sim testing due to potential sync issues.

### 4. InCore Function Outlining
After `InterchangeChunkLoops`, the `OutlineIncoreScopes` pass extracts `InCore` blocks into separate functions (`*_incore_N`), making them compilable as NPU kernels.

---

## References

- PyPTO docs: `~/pypto/docs/en/dev/passes/`
- Pass dumps: `~/pypto/qwen3_a5/passes_dump/` (Qwen3 example)
- Simple add: `~/pypto/test_codegen_a5/passes_dump/` (minimal example)
