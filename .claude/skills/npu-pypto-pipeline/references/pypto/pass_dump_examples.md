# PyPTO → PTO-IR Compilation Pipeline (with Pass Dump Examples)

## Overview

This document shows the PyPTO compilation pipeline with **concrete examples** from pass dumps, demonstrating how code transforms at each stage.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              PyPTO (Frontend)                               │
│  Python DSL → Tensor IR → Tile IR → PTO IR (MLIR text)                      │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼ .pto file
┌─────────────────────────────────────────────────────────────────────────────┐
│                              PTOAS (Backend)                                 │
│  PTO IR → Passes → EmitC → C++ Code (pto-isa calls)                         │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Part 1: Pass Pipeline Overview

The PyPTO compiler executes passes in this order:

| # | Pass Name | Description |
|---|-----------|-------------|
| 00 | Frontend | Parse Python DSL to Tensor IR |
| 01 | UnrollLoops | Unroll small compile-time loops |
| 02 | ConvertToSSA | Convert to SSA form |
| 03 | FlattenCallExpr | Flatten nested calls |
| 04 | SplitChunkedLoops | Split parallel loops with chunks |
| 05 | InterchangeChunkLoops | Reorder chunk loops |
| 06 | RunVerifier | Verify IR correctness |
| 07 | **OutlineIncoreScopes** | Extract `auto_incore` regions to InCore functions |
| 08 | **ExpandMixedKernel** | Split mixed Cube/Vector into AIC/AIV kernels |
| 09 | ConvertTensorToBlockOps | Convert tensor ops to block (tile) ops |
| 10 | InitMemRef | Initialize memory references |
| 11 | MemoryReuse | Optimize buffer reuse |
| 12 | InsertSync | Insert pipeline sync (set_flag/wait_flag) |
| 13 | AllocateMemoryAddr | Assign physical addresses |

---

## Part 2: Frontend (00_frontend.py)

The frontend parses Python DSL into high-level Tensor IR.

### Example: PagedAttention

```python
@pl.program
class PagedAttentionProgram:
    @pl.function
    def paged_attention(self, query, key_cache, value_cache, ...):
        with pl.auto_incore():
            for b_idx in pl.parallel(0, 64, 1, chunk=8):
                for q_idx in pl.parallel(0, 4, 1, chunk=2):
                    # Load query tile
                    qi = pl.tensor.view(query, [16, 128], [cur_offset, 0])
                    
                    # Load K/V tiles
                    kj = pl.tensor.view(key_cache, [128, 128], [kv_block_row, 0])
                    vj = pl.tensor.view(value_cache, [128, 128], [kv_block_row, 0])
                    
                    # MatMul: Q @ K^T
                    sij = pl.tensor.matmul(qi, kj, b_trans=True)
                    
                    # Softmax
                    mi = pl.tensor.row_max(scaled)
                    exp_vals = pl.tensor.exp(sij_centered)
                    li = pl.tensor.row_sum(pij)
                    
                    # MatMul: P @ V
                    oi_tmp = pl.tensor.matmul(pij_f16, vj)
```

**Key observations:**
- `pl.parallel` with `chunk` creates hierarchical loops
- `pl.tensor.*` operations work on DDR tensors
- `auto_incore()` marks region for on-chip execution

---

## Part 3: OutlineIncoreScopes (07_after_OutlineIncoreScopes.py)

This pass extracts `auto_incore` regions into separate InCore functions.

### Before (embedded in main function):
```python
@pl.function
def paged_attention(...):
    with pl.auto_incore():
        for b_idx in pl.parallel(...):
            # all the compute
```

### After (separated Orchestration + InCore):
```python
# NEW: Orchestration function (runs on host, launches kernels)
@pl.function(type=pl.FunctionType.Orchestration)
def paged_attention(...):
    for b_idx_0_out in pl.range(0, 8, 1):           # outer loop on host
        for q_idx_0_out in pl.range(0, 2, 1):
            out = self.paged_attention_incore_0(    # kernel call
                b_idx_0_out, ..., q_idx_0_out, ...
            )

# NEW: InCore function (runs on NPU)
@pl.function(type=pl.FunctionType.InCore)
def paged_attention_incore_0(...):
    for b_idx_0_in in pl.parallel(0, 8, 1):         # inner loop on NPU
        for q_idx_0_in in pl.parallel(0, 2, 1):
            # matmul, softmax, etc.
```

**Key transformation:**
- `pl.parallel(0, 64, chunk=8)` splits into:
  - Outer `pl.range(0, 8)` in Orchestration
  - Inner `pl.parallel(0, 8)` in InCore

---

## Part 4: ExpandMixedKernel (08_after_ExpandMixedKernel.py)

This is the **most important pass** for understanding Cube/Vector separation.

### Before (single InCore function):
```python
@pl.function(type=pl.FunctionType.InCore)
def paged_attention_incore_0(...):
    qi = pl.tensor.view(query, [16, 128], [...])      # needs GM load
    kj = pl.tensor.view(key_cache, [128, 128], [...]) # needs GM load
    sij = pl.tensor.matmul(qi, kj, b_trans=True)      # Cube compute
    mi = pl.tensor.row_max(scaled)                     # Vector compute
    exp_vals = pl.tensor.exp(sij_centered)            # Vector compute
    oi_tmp = pl.tensor.matmul(pij_f16, vj)            # Cube compute
```

### After (split into AIC + AIV with TPUSH/TPOP):
```python
# Orchestration calls a "group" containing both kernels
@pl.function(type=pl.FunctionType.Orchestration)
def paged_attention(...):
    out = self.call_group(paged_attention_incore_0_group, ...)

# AIC (Cube) kernel - handles MatMul
@pl.function(type=pl.FunctionType.InCore)
def paged_attention_incore_0_aic(...):
    pl.comm.aic_initialize_pipe()
    
    for bn_0 in pl.range(...):
        # Receive data from Vector cores (they did the GM load)
        qi_0__h0 = pl.comm.tpop_from_aiv(0)  # from AIV0
        qi_0__h1 = pl.comm.tpop_from_aiv(1)  # from AIV1
        
        # Assemble halves into full tile
        qi_0 = pl.tensor.assemble(qi_0__tmp, qi_0__h0, [0, 0])
        qi_0 = pl.tensor.assemble(qi_0, qi_0__h1, [8, 0])
        pl.comm.tfree_to_aiv(0)
        pl.comm.tfree_to_aiv(1)
        
        # Similarly for kj, vj...
        
        # Cube compute: MatMul
        sij = pl.tensor.matmul(qi_0, kj_0, b_trans=True)
        
        # Push result halves to Vector cores for softmax
        __half0__ = pl.tensor.view(sij_0, [8, 128], [0, 0])
        __half1__ = pl.tensor.view(sij_0, [8, 128], [8, 0])
        pl.comm.tpush_to_aiv(__half0__, 0)
        pl.comm.tpush_to_aiv(__half1__, 1)

# AIV (Vector) kernel - handles data movement + elementwise
@pl.function(type=pl.FunctionType.InCore)
def paged_attention_incore_0_aiv(..., AIV_IDX):
    pl.comm.aiv_initialize_pipe()
    
    for bn_0 in pl.range(...):
        # Load from GM (Vector handles data movement)
        qi_0 = pl.tensor.view(query_0, [8, 128], [cur_offset_0 + AIV_IDX * 8, 0])
        pl.comm.tpush_to_aic(qi_0, AIV_IDX)  # send to Cube
        
        # Similarly for kj, vj...
        
        # Receive matmul result from Cube
        sij_0 = pl.comm.tpop_from_aic(AIV_IDX)
        pl.comm.tfree_to_aic(AIV_IDX)
        
        # Vector compute: softmax
        mi_0 = pl.tensor.row_max(scaled_0)
        exp_vals_0 = pl.tensor.exp(sij_centered_0)
        li_0 = pl.tensor.row_sum(pij_0)
        
        # Send softmax result to Cube for next MatMul
        pl.comm.tpush_to_aic(pij_f16_1, AIV_IDX)
```

### Key Observations:

1. **Data Movement on Vector**: Vector cores load from GM, Cube just computes
2. **1:2 Tile Split**: 
   - Original tile `[16, 128]` splits to `[8, 128]` per AIV
   - AIV0 handles rows 0-7, AIV1 handles rows 8-15
3. **TPUSH/TPOP for Communication**:
   - `tpush_to_aic(tile, AIV_IDX)` — Vector pushes to Cube
   - `tpop_from_aiv(AIV_IDX)` — Cube pops from Vector
   - `tfree_to_aiv(AIV_IDX)` — Cube signals slot free

### Data Flow Diagram:

```
Vector AIV0                  Cube AIC                  Vector AIV1
─────────────────────────────────────────────────────────────────────
load qi[0:8,:]               │                        load qi[8:16,:]
    │                        │                             │
    └──── tpush_to_aic(0) ───┼─── tpop_from_aiv(0) ◄──────┘
                             │   tpop_from_aiv(1)
                             │
                             │   assemble → qi_full[16,128]
                             │
                             │   matmul(qi, kj) → sij
                             │
    ┌─── tpop_from_aic(0) ◄──┼─── view(sij[0:8,:]) ───────┐
    │                        │   view(sij[8:16,:])        │
    │                        │   tpush_to_aiv(0)          │
    │                        │   tpush_to_aiv(1) ─────────┤
    │                        │                             │
 softmax on                  │                         softmax on
 sij[0:8,:]                  │                         sij[8:16,:]
    │                        │                             │
    └──── tpush_to_aic(0) ───┼─── tpop_from_aiv(0) ◄──────┘
                             │   tpop_from_aiv(1)
                             │
                             │   assemble → pij_full
                             │
                             │   matmul(pij, vj) → oi
```

---

## Part 5: ConvertTensorToBlockOps (09)

Converts `tensor.*` operations to `block.*` (tile-level) operations:

```python
# Before (tensor-level)
qi = pl.tensor.view(query, [8, 128], [offset, 0])

# After (block-level with explicit memory)
qi_block = pl.block.load(query, offsets=[offset, 0], sizes=[8, 128], 
                          target_memory=UB)
```

---

## Part 6: InsertSync (12)

Inserts pipeline synchronization between different hardware pipes:

```python
# Before
sij = pl.tensor.matmul(qi, kj)  # Cube pipe
mi = pl.tensor.row_max(sij)      # Vector pipe

# After (with sync)
sij = pl.tensor.matmul(qi, kj)
pl.sync.set_flag(PIPE_M, PIPE_V, EVENT_0)     # Cube signals
pl.sync.wait_flag(PIPE_M, PIPE_V, EVENT_0)    # Vector waits
mi = pl.tensor.row_max(sij)
```

---

## Part 7: AllocateMemoryAddr (13)

Assigns physical addresses to all buffers:

```python
# Before
qi_block = pl.block.alloc([8, 128], dtype=BF16, memory=UB)

# After (with physical address)
qi_block = pl.block.alloc([8, 128], dtype=BF16, memory=UB, 
                          addr=0x1000, size=2048)
```

---

## Summary: Key Transformations

| Pass | Input | Output | Key Change |
|------|-------|--------|------------|
| Frontend | Python DSL | Tensor IR | Parse to IR |
| OutlineIncoreScopes | Single function | Orch + InCore | Separate host/device |
| **ExpandMixedKernel** | Mixed InCore | AIC + AIV kernels | Split Cube/Vector, insert TPUSH/TPOP |
| ConvertTensorToBlockOps | Tensor ops | Block ops | Explicit memory |
| InsertSync | Block ops | Block ops + sync | Pipeline barriers |
| AllocateMemoryAddr | Block ops | Block ops + addrs | Physical layout |

The most critical pass is **ExpandMixedKernel** — it creates the separate Cube/Vector kernels and inserts the TPUSH/TPOP communication that the TPUSH/TPOP ISA design document describes.
