# PyPTO PA4 (Paged Attention) Pass-by-Pass Analysis

This document analyzes each compilation pass for a Paged Attention kernel, highlighting the key transformations and IR changes.

---

## Pass Pipeline Overview

```
00_frontend.py              ← Original DSL code
01_after_UnrollLoops.py     ← (No change - no static loops to unroll)
02_after_ConvertToSSA.py    ← SSA conversion with iter_args
03_after_FlattenCallExpr.py ← (No change - no nested calls to flatten)
04_after_SplitChunkedLoops.py   ← Split parallel loops by chunk
05_after_InterchangeChunkLoops.py ← Reorder chunk loops
06_after_RunVerifier.py     ← (Verification pass, no IR change)
07_after_OutlineIncoreScopes.py ← Extract InCore kernel + Orchestration
08_after_ExpandMixedKernel.py   ← Split into AIC + AIV + TPUSH/TPOP
09_after_ConvertTensorToBlockOps.py ← (Minimal change this pass)
10_after_InitMemRef.py      ← Add MemRef annotations (DDR, sizes)
11_after_MemoryReuse.py     ← (Memory reuse optimization)
12_after_InsertSync.py      ← (Pipeline sync insertion)
13_after_AllocateMemoryAddr.py ← (Final address allocation)
```

---

## Pass 02: ConvertToSSA ⭐

**Key Transformation:** Convert mutable variables to SSA form using `init_values` and `pl.yield_()`

### Before (00_frontend.py)
```python
for b_idx in pl.parallel(0, 64, 1, chunk=8):
    for q_idx in pl.parallel(0, 4, 1, chunk=2):
        # Mutable variables
        oi = pl.tensor.create(...)
        li_update = pl.tensor.create(...)
        mi_update = pl.tensor.create(...)
        
        for bn in pl.range(0, bn_this_batch, 1):
            # Direct reassignment (mutable)
            mi_update = mi
            li_update = li
            oi = oi_tmp
            out = pl.tensor.assemble(out, dst, ...)
```

### After (02_after_ConvertToSSA.py)
```python
# SSA: Loop carries state via init_values tuple
for b_idx_0, (out_iter_1,) in pl.parallel(0, 64, 1, init_values=(out_0,), chunk=8):
    for q_idx_0, (out_iter_3,) in pl.parallel(0, 4, 1, init_values=(out_iter_1,), chunk=2):
        oi_0 = pl.tensor.create(...)
        li_update_0 = pl.tensor.create(...)
        mi_update_0 = pl.tensor.create(...)
        
        # SSA: iter_args carry loop state
        for bn_0, (li_update_iter_1, mi_update_iter_1, oi_iter_1, out_iter_5) in pl.range(
            0, bn_this_batch_0, 1, 
            init_values=(li_update_0, mi_update_0, oi_0, out_iter_3)
        ):
            # Each branch yields new values
            mi_update_3 = mi_0
            li_update_3 = li_0
            oi_3 = oi_tmp_0
            out_7 = pl.tensor.assemble(out_iter_5, dst_0, ...)
            
            # Explicit yield to update loop-carried values
            li_update_5, mi_update_5, oi_5, out_13 = pl.yield_(li_update_3, mi_update_3, oi_3, out_7)
        
        # Final yield propagates result up
        out_4 = pl.yield_(out_6)
    out_2 = pl.yield_(out_4)
```

### Logic
- **Mutable → SSA:** Each variable reassignment becomes a new SSA variable (`out` → `out_0`, `out_7`, `out_iter_5`, etc.)
- **Loop-carried dependencies:** `init_values=(var1, var2, ...)` + `pl.yield_(new_var1, new_var2, ...)`
- **Phi nodes implicit:** The loop header receives values from init or previous iteration's yield
- Maps to **SCF dialect** `scf.for` with `iter_args` in MLIR

---

## Pass 04: SplitChunkedLoops

**Key Transformation:** Split `pl.parallel(..., chunk=N)` into outer/inner loops

### Before
```python
for b_idx_0 in pl.parallel(0, 64, 1, chunk=8):  # 64 iterations, chunk=8
    for q_idx_0 in pl.parallel(0, 4, 1, chunk=2):  # 4 iterations, chunk=2
```

### After
```python
# Outer loops: iteration count / chunk = 64/8=8, 4/2=2
for b_idx_0_out in pl.range(0, 8, 1, ...):      # 8 outer iterations
    for q_idx_0_out in pl.range(0, 2, 1, ...):  # 2 outer iterations
        # Inner loops: chunk size iterations
        for b_idx_0_in in pl.parallel(0, 8, 1, ...):  # 8 inner (incore)
            for q_idx_0_in in pl.parallel(0, 2, 1, ...):  # 2 inner (incore)
```

### Logic
- **Chunk = InCore tile size:** Each chunk runs on one AI Core
- **Outer loops = Orchestration:** Sequential dispatch across tiles
- **Inner loops = InCore:** Parallel within one tile

---

## Pass 07: OutlineIncoreScopes ⭐⭐

**Key Transformation:** Separate Orchestration (host CPU) from InCore (NPU kernel)

### Before (single function)
```python
def paged_attention(...):
    with pl.auto_incore():
        for b_idx_0_out in pl.range(...):
            for q_idx_0_out in pl.range(...):
                for b_idx_0_in in pl.parallel(...):
                    for q_idx_0_in in pl.parallel(...):
                        # ... actual compute ...
```

### After (two functions)
```python
# Orchestration function (host-side)
@pl.function(type=pl.FunctionType.Orchestration)
def paged_attention(...):
    for b_idx_0_out in pl.range(0, 8, 1, ...):
        for q_idx_0_out in pl.range(0, 2, 1, ...):
            # Call InCore kernel
            result = self.paged_attention_incore_0(
                b_idx_0_out, ..., q_idx_0_out, ...
            )

# InCore function (NPU kernel)
@pl.function(type=pl.FunctionType.InCore)
def paged_attention_incore_0(...):
    for b_idx_0_in in pl.parallel(0, 8, 1, ...):
        for q_idx_0_in in pl.parallel(0, 2, 1, ...):
            # ... actual compute on AI Core ...
```

### Logic
- **FunctionType.Orchestration:** Runs on host, dispatches kernels
- **FunctionType.InCore:** Runs on NPU AI Core
- **Outer loop indices passed as args:** `b_idx_0_out`, `q_idx_0_out`
- **Offset recomputation:** `cur_offset_0 = (b_idx_0_out * 8 + b_idx_0_in) * 64 + ...`

---

## Pass 08: ExpandMixedKernel ⭐⭐⭐

**Key Transformation:** Split InCore kernel into AIC (Cube) + AIV (Vector) with TPUSH/TPOP

### Before (single InCore kernel)
```python
@pl.function(type=pl.FunctionType.InCore)
def paged_attention_incore_0(...):
    qi_0 = pl.tensor.view(query_0, [16, 128], ...)  # Load Q
    sij_0 = pl.tensor.matmul(qi_0, kj_0, ...)       # MatMul (Cube)
    scaled_0 = pl.tensor.mul(sij_valid_0, scale_0) # Scale (Vector)
    mi_0 = pl.tensor.row_max(scaled_0)             # RowMax (Vector)
    # ... more vector ops ...
    oi_tmp_0 = pl.tensor.matmul(pij_f16_1, vj_0, ...) # MatMul (Cube)
```

### After (AIC + AIV + function_group)
```python
# AIC (AI Core - Cube Unit) - MatMul only
@pl.function(type=pl.FunctionType.InCore)
def paged_attention_incore_0_aic(...):
    pl.comm.aic_initialize_pipe()
    
    # Receive data from AIV via TPOP
    qi_0__h0 = pl.comm.tpop_from_aiv(0)  # slot 0
    qi_0__h1 = pl.comm.tpop_from_aiv(1)  # slot 1
    qi_0 = pl.tensor.assemble(..., qi_0__h0, ...).assemble(..., qi_0__h1, ...)
    pl.comm.tfree_to_aiv(0)
    pl.comm.tfree_to_aiv(1)
    
    # MatMul on Cube
    sij_0 = pl.tensor.matmul(qi_0, kj_0, ...)
    
    # Send result to AIV via TPUSH
    __half0__ = pl.tensor.view(sij_0, [8, 128], [0, 0])
    __half1__ = pl.tensor.view(sij_0, [8, 128], [8, 0])
    pl.comm.tpush_to_aiv(__half0__, 0)
    pl.comm.tpush_to_aiv(__half1__, 1)
    
    # ... second matmul similarly ...

# AIV (AI Vector - Vector Unit) - All vector ops
@pl.function(type=pl.FunctionType.InCore)
def paged_attention_incore_0_aiv(..., AIV_IDX: pl.Scalar[pl.INDEX]):
    pl.comm.aiv_initialize_pipe()
    
    # Load data from DDR
    qi_0 = pl.tensor.view(query_0, [8, 128], [cur_offset_0 + AIV_IDX * 8, 0])
    
    # Push to AIC for MatMul
    pl.comm.tpush_to_aic(qi_0, AIV_IDX)
    
    # ... push K, V similarly ...
    
    # Pop MatMul result from AIC
    sij_0 = pl.comm.tpop_from_aic(AIV_IDX)
    pl.comm.tfree_to_aic(AIV_IDX)
    
    # Vector operations (scale, softmax, etc.)
    scaled_0 = pl.tensor.mul(sij_valid_0, scale_0)
    mi_0 = pl.tensor.row_max(scaled_0)
    sij_centered_0 = pl.tensor.sub(scaled_0, mi_0)
    exp_vals_0 = pl.tensor.exp(sij_centered_0)
    # ... etc ...
    
    # Push softmax result to AIC for second MatMul
    pl.comm.tpush_to_aic(pij_f16_1, AIV_IDX)
    
    # Pop final output
    oi_tmp_0 = pl.comm.tpop_from_aic(AIV_IDX)

# Function group binds AIC + AIV together
@pl.function_group(
    aic="paged_attention_incore_0_aic",
    aiv="paged_attention_incore_0_aiv",
    aiv_runtime_params=["AIV_IDX"]
)
class paged_attention_incore_0_group:
    pass
```

### Data Flow
```
┌─────────────────────────────────────────────────────────────────────┐
│                        AIV (Vector Unit)                             │
│  DDR → qi[8,128] ─────────────────────────────────────────────────┐ │
│  DDR → kj[64,128] ────────────────────────────────────────────────┼─│─┐
│  DDR → vj[64,128] ────────────────────────────────────────────────┼─│─┼─┐
└───────────────────────────────────────────────────────────────────┼─┼─┼─┘
                                                                     │ │ │
                         TPUSH_TO_AIC (slot 0,1)                     │ │ │
                                                                     ▼ ▼ ▼
┌─────────────────────────────────────────────────────────────────────┐
│                        AIC (Cube Unit)                               │
│  qi[16,128] ← assemble(tpop[0], tpop[1])                            │
│  kj[128,128] ← assemble(tpop[0], tpop[1])                           │
│  vj[128,128] ← assemble(tpop[0], tpop[1])                           │
│                                                                      │
│  sij[16,128] = matmul(qi, kj^T)  ───────────────────────────────────┼─┐
│  oi_tmp[16,128] = matmul(pij, vj) ──────────────────────────────────┼─┼─┐
└─────────────────────────────────────────────────────────────────────┼─┼─┘
                                                                       │ │
                         TPUSH_TO_AIV (slot 0,1)                       │ │
                                                                       ▼ ▼
┌─────────────────────────────────────────────────────────────────────┐
│                        AIV (Vector Unit)                             │
│  sij[8,128] ← tpop_from_aic(AIV_IDX)                                │
│                                                                      │
│  scaled = mul(sij, scale)                                           │
│  mi = row_max(scaled)                                               │
│  sij_centered = sub(scaled, mi)                                     │
│  exp_vals = exp(sij_centered)                                       │
│  pij = cast(exp_vals, BF16)                                         │
│  li = row_sum(pij)                                                  │
│  ... online softmax update ...                                      │
│  out = div(oi_updated, li_new)                                      │
│                                                                      │
│  assemble(out, dst) → DDR                                           │
└─────────────────────────────────────────────────────────────────────┘
```

### Key Points
1. **AIV_IDX:** Runtime parameter identifying which Vector core (0 or 1)
2. **Tile splitting:** 16×128 → two 8×128 halves for 2 AIV units
3. **TPUSH/TPOP:** Ring buffer communication (8 slots, tag 0-7)
4. **tfree:** Release buffer slot after consumption

---

## Pass 10: InitMemRef ⭐

**Key Transformation:** Add explicit memory descriptors to all tensors

### Before
```python
query_0: pl.Tensor[[4096, 128], pl.BFLOAT16]
qi_0: pl.Tensor[[16, 128], pl.BFLOAT16]
```

### After
```python
query_0: pl.Tensor[[4096, 128], pl.BFLOAT16, pl.MemRef(
    pl.MemorySpace.DDR,  # Memory space
    -1,                   # Offset (TBD)
    1048576,              # Size in bytes (4096*128*2)
    0                     # Buffer ID
)]

qi_0: pl.Tensor[[16, 128], pl.BFLOAT16, pl.MemRef(
    pl.MemorySpace.DDR,
    -1,
    4096,                 # 16*128*2 bytes
    12                    # Unique buffer ID
)]
```

### MemRef Fields
```
pl.MemRef(
    space,    # DDR (global) | UB (on-chip) | L0A/L0B/L0C
    offset,   # Byte offset within space (-1 = unresolved)
    size,     # Total allocation size in bytes
    buffer_id # Unique identifier for buffer management
)
```

### Logic
- Every tensor gets a MemRef annotation
- Sizes computed from shape × dtype
- Buffer IDs assigned sequentially
- Offsets remain -1 until AllocateMemoryAddr pass

---

## Pass 09: ConvertTensorToBlockOps

In this PA4 example, **minimal changes** occur because tensor ops are already at block level after ExpandMixedKernel.

For other kernels, this pass would convert:
```python
# Before
result = pl.tensor.matmul(a, b)

# After  
tile_a = pl.tile.load(a, offsets, shapes, target=Mat)
tile_b = pl.tile.load(b, offsets, shapes, target=Mat)
tile_a_l0 = pl.tile.move(tile_a, target=Left)
tile_b_l0 = pl.tile.move(tile_b, target=Right)
tile_c = pl.tile.matmul(tile_a_l0, tile_b_l0)
pl.tile.store(tile_c, result, offsets)
```

---

## Summary: Pass Responsibility Matrix

| Pass | Input | Output | Key Change |
|------|-------|--------|------------|
| **ConvertToSSA** | Mutable vars | SSA + init_values + yield | Loop-carried state explicit |
| **SplitChunkedLoops** | chunk=N | outer/inner loops | Separate orchestration/incore |
| **OutlineIncoreScopes** | auto_incore | Orch + InCore funcs | Function separation |
| **ExpandMixedKernel** | Mixed InCore | AIC + AIV + TPUSH/TPOP | Cube/Vector split |
| **InitMemRef** | pl.Tensor | pl.Tensor + MemRef | Memory descriptors |
| **InsertSync** | Data deps | set_flag/wait_flag | Pipeline hazard fix |
| **AllocateMemoryAddr** | offset=-1 | offset=N | Final address layout |

---

## Architecture Mapping

```
┌──────────────────────────────────────────────────────────────┐
│                     Ascend NPU (Da Vinci)                    │
├──────────────────────────────────────────────────────────────┤
│  Orchestration (ARM CPU)                                     │
│    └── pl.range loops, kernel dispatch                       │
├──────────────────────────────────────────────────────────────┤
│  AI Core (×N)                                                │
│    ├── AIC (Cube Unit) ──── MatMul, Conv                     │
│    │     └── L0A, L0B, L0C buffers                           │
│    │                                                         │
│    ├── AIV (Vector Unit) ── Element-wise, Reduce, Softmax    │
│    │     └── UB (Unified Buffer)                             │
│    │                                                         │
│    └── TPUSH/TPOP ───────── Ring buffer AIC↔AIV              │
├──────────────────────────────────────────────────────────────┤
│  Global Memory (DDR/HBM)                                     │
│    └── Tensors: query, key_cache, value_cache, out           │
└──────────────────────────────────────────────────────────────┘
```
