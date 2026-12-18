# AscendNPU-IR Analysis Report

> **Summary:** AscendNPU-IR is Huawei's MLIR-based IR for Ascend NPU operator compilation. This report correlates its programmer interfaces with AscendC hardware features.

**Source:** [GitHub Mirror](https://github.com/Ascend/AscendNPU-IR) | [Official Docs](https://ascendnpu-ir.gitcode.com)

---

## 1. Architecture Overview

AscendNPU-IR provides **multi-level abstraction** over Ascend hardware:

```
┌─────────────────────────────────────────────────────────────┐
│   Torch-MLIR / Triton / TileLang   (Framework/DSL layer)    │
├─────────────────────────────────────────────────────────────┤
│         Linalg / Tensor    (General tensor algebra)         │
├─────────────────────────────────────────────────────────────┤
│      HFusion Dialect    (Hardware-aware fusion/scheduling)  │
├─────────────────────────────────────────────────────────────┤
│       HIVM Dialect    (NPU instruction layer)               │
├─────────────────────────────────────────────────────────────┤
│          LIR → Binary    (Machine code generation)          │
└─────────────────────────────────────────────────────────────┘
```

### Key In-House Dialects

| Dialect | Purpose |
|---------|---------|
| **HFusion** | Hardware-relatively-independent optimization, fusion, tiling, scheduling |
| **HIVM** | Fine-grained NPU hardware awareness (memory, pipelines, instructions) |
| **HACC** | Heterogeneous hardware abstraction |
| **Annotation/Scope** | Compiler hints for specific ops/operands |

---

## 2. Hardware Feature → IR Mapping

### 2.1 Memory Hierarchy (AscendC Correlation)

AscendNPU-IR exposes the Ascend memory hierarchy through HIVM dialect:

| Memory | AscendC API | HIVM IR Representation |
|--------|-------------|------------------------|
| **GM (Global Memory)** | `GlobalTensor<T>` | `memref<?xT, #hivm.address_space<gm>>` |
| **UB (Unified Buffer)** | `LocalTensor<T>` | `memref<NxT, #hivm.address_space<ub>>` |
| **L1 Buffer** | `TBuf<TPosition::L1>` | `memref<NxT, #hivm.address_space<l1>>` |
| **L0A/L0B/L0C** | `TBuf<TPosition::L0A/B/C>` | `memref<NxT, #hivm.address_space<l0a/l0b/l0c>>` |

**Example UB allocation in HIVM:**
```mlir
%ub_buf = hivm.hir.pointer_cast(%offset) : memref<256x32x11x1xi8, #hivm.address_space<ub>>
```

### 2.2 Compute Pipelines

| Pipeline | AscendC | HIVM/HFusion |
|----------|---------|--------------|
| **Cube (Matrix)** | `Mmad`, `MatMul` | `linalg.MatmulOp` → cube core |
| **Vector** | `Add`, `Mul`, `Exp` | Vector ops in HIVM |
| **Scalar** | Scalar ALU | Scalar fallback |
| **MTE1/MTE2/MTE3** | `DataCopy` | `hivm.hir.load/store` |

**Core mode scope in Triton-Ascend:**
```python
with al.scope(core_mode="vector"):
    x = tl.load(x_ptr + i)
    result = x + y
    tl.store(out_ptr + i, result)
```

### 2.3 CV Core Separation (Cube-Vector Split)

The 910B architecture has separate Cube (AIC) and Vector (AIV) cores:

**HFusion automatic CV fusion:**
- Analyzes data dependencies between cube and vector ops
- Auto-inserts store/load for CV core data exchange
- Derives workspace GM size for intermediate exchange
- Inserts inter-core sync at CV data dependencies
- Splits MixKernel into separate AIC and AIV kernel functions

```python
# CV sync in Triton-Ascend
extension.sync_block_set("cube", "vector", 5, pipe.PIPE_MTE1, pipe.PIPE_MTE3)
extension.sync_block_wait("cube", "vector", 5, pipe.PIPE_MTE1, pipe.PIPE_MTE3)
```

---

## 3. Programmer Interface Layers

### 3.1 High-Level: HFusion Dialect

HFusion extends MLIR Linalg with Ascend-specific named ops:

| HFusion Op | Description |
|------------|-------------|
| `hfusion.elemwise_unary` | Element-wise unary ops |
| `hfusion.cast` | Type conversion |
| `hfusion.select` | Conditional selection |
| `hfusion.reduce_with_index` | Reduction with index tracking |
| `hfusion.SortOp` | Tensor sorting |
| `hfusion.GatherOp` | Index-based gathering |
| `hfusion.PrintOp` | Debug printing |

**Automatic optimizations in HFusion:**
- Tensor expression simplification
- BF16/Bool data type legalization
- Composite OP implementation
- Automatic Device Kernel + Host Tiling function generation

### 3.2 Low-Level: HIVM Dialect

HIVM (Hybrid ISA Virtual Machine) provides direct hardware control:

**Compute ops:**
```mlir
hivm.hir.vor ins(%a, %b) outs(%c)     // Vector OR
hivm.hir.vand ins(%a, %b) outs(%c)    // Vector AND
hivm.hir.vnot ins(%a) outs(%a)        // Vector NOT
hivm.hir.vreduce <max> ins(%src) outs(%dst) reduce_dims=[0]  // Reduction
hivm.hir.vbrc ins(%scalar) outs(%vec) // Broadcast scalar
```

**Memory ops:**
```mlir
hivm.hir.load ins(%gm_view) outs(%ub_view)   // GM→UB transfer
hivm.hir.store ins(%ub_view) outs(%gm_view)  // UB→GM transfer
hivm.hir.pointer_cast(%offset)               // Memory addressing
```

### 3.3 Triton Integration

Triton-Ascend converts Triton ops to AscendNPU IR:

| Triton Op | Target IR |
|-----------|-----------|
| `tl.load` | `memref.copy + bufferization.ToTensorOp` |
| `tl.store` | `memref.copy` |
| `tl.dot` | `linalg.MatmulOp` |
| `tl.reduce` | `linalg.ReduceOp` |
| `tl.trans` | `linalg.TransposeOp` |
| `tl.broadcast` | `linalg.BroadcastOp` |
| `tl.atomic_add` | `hivm.StoreOp` or `hfusion.AtomicXchgOp` |

---

## 4. Ascend-Specific Extensions (Triton-Ascend)

### 4.1 Hardware Query

```python
import triton.language.extra.cann.extension as al

# Get vector core info
sub_vec_id = al.sub_vec_id()       # Current vector core index
num_cores = al.sub_vec_num()       # Total vector cores per AI core
```

### 4.2 Synchronization Primitives

| API | Purpose |
|-----|---------|
| `al.debug_barrier(al.SYNC_IN_VF.VV_ALL)` | Vector pipeline sync |
| `al.sync_block_set/wait("cube", "vector", event_id, ...)` | CV inter-core sync |
| `al.sync_block_all("all", event_id)` | Global block sync |

**SYNC_IN_VF modes:**
- `VV_ALL` — Block until all vector load/store complete
- `VST_VLD` — Block vector load until vector store complete
- `VLD_VST` — Block vector store until vector load complete
- `VS_ALL` — Block scalar ops until vector ops complete

### 4.3 Compilation Hints

```python
# Discrete memory access (avoid UB overflow)
value = tl.load(ptr)
al.compile_hint(value, "mayDiscretememaccess")

# Bitmask optimization
mask = tl.where(cond, value1, value2)
al.compile_hint(cond, "bitwise_mask")

# Double buffering
al.multibuffer(tensor, 2)
```

### 4.4 Index Operations (SIMT)

```python
# Gather from GM to UB
result = al.gather_out_to_ub(
    src=src_ptr,
    index=index_tensor,
    dim=0,
    src_stride=(stride0, stride1),
    index_boundary=max_idx
)

# Scatter from UB to GM
al.scatter_ub_to_out(
    ptr=dst_ptr,
    value=value_tensor,
    index=index_tensor,
    dim=0,
    dst_stride=(stride0, stride1)
)

# SIMD parallel index select
result = al.index_select_simd(
    src=src_ptr,
    dim=1,
    index=indices,
    src_shape=(M, N),
    read_shape=(block_m, -1)  # -1 = indexed dim
)
```

### 4.5 Parallel Iterator

```python
# Parallel loop (like tl.range but with parallelism hints)
for _ in al.parallel(0, 10, num_stages=3, loop_unroll_factor=4):
    # ops executed in parallel across vector cores
```

---

## 5. AscendC ↔ AscendNPU-IR Correlation Table

| AscendC Concept | AscendNPU-IR Equivalent |
|-----------------|-------------------------|
| `GlobalTensor<T>` | `memref<?xT, #hivm.address_space<gm>>` |
| `LocalTensor<T>` | `memref<NxT, #hivm.address_space<ub>>` |
| `DataCopy(dst, src)` | `hivm.hir.load/store` |
| `Mmad(C, A, B)` | `linalg.MatmulOp` + cube core lowering |
| `Add(dst, src0, src1)` | `hivm.hir.vadd` or `arith.addf` |
| `SetMask(pattern)` | HIVM predication / mask handling |
| `pipe_barrier(PIPE_V)` | `al.debug_barrier(SYNC_IN_VF.*)` |
| `SetAtomicAdd()` | `hfusion.AtomicXchgOp` |
| `GetBlockIdx()` | `tl.program_id()` → function arg |
| `GetBlockNum()` | `tl.num_programs()` → function arg |
| `TQue<TPosition::L1>` | L1 buffer ops in HIVM |
| Multi-core sync | `al.sync_block_all/set/wait` |

---

## 6. Compilation Flow

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│ Triton/Torch │────▶│ HFusion      │────▶│ HIVM         │
│ DSL          │     │ (Fusion,Tile)│     │ (NPU instrs) │
└──────────────┘     └──────────────┘     └──────────────┘
                                                  │
                                                  ▼
                                          ┌──────────────┐
                                          │ hivmc (LLVM) │
                                          │ → Binary     │
                                          └──────────────┘
```

**Toolchain:**
- `bishengir-compile` — MLIR → HIVM optimization
- `hivmc` — HIVM → LLVM IR → NPU binary

**Key compile options:**
| Option | Description |
|--------|-------------|
| `-target Ascend910B3` | Target device |
| `-block-dim N` | Number of blocks |
| `-enable-hfusion-compile` | Enable HFusion pipeline |
| `-enable-hivm-compile` | Enable HIVM pipeline |

---

## 7. Performance Optimization Patterns

### 7.1 Tiling Strategy (GPU→NPU Migration)

**Problem:** NPU has fewer physical cores than GPU logical cores

**Solution:** Adjust tiling to reduce core count, add inner loops

```python
# GPU: 2D grid
grid = (B, triton.cdiv(K, BLOCK_K))

# NPU: 1D grid + inner loop
grid = (triton.cdiv(B, BLOCK_B),)
for k_start in range(0, K, BLOCK_K):
    # process k tiles in loop
```

### 7.2 Vectorized Compare

**Problem:** i64/i32 compare falls back to scalar

**Solution:** Convert to fp32 for vector compare

```python
# Before (scalar fallback)
xbar = tl.where(cols < N, x - mean, 0.0)

# After (vectorized)
cols_cmp = cols.to(tl.float32)
xbar = tl.where(cols_cmp < N, x - mean, 0.0)
```

### 7.3 UB Overflow Avoidance

**Causes:**
- 32B alignment expansion (1xf32 → 8xf32)
- Axis fusion after alignment
- Unreasonable op lowering (NOT → VOR+VAND+VNOT+VAND)

**Solution:** Use `mayDiscretememaccess` to degrade to scalar ops

```python
value = tl.load(ptr)
al.compile_hint(value, "mayDiscretememaccess")
```

### 7.4 Implicit Transpose in Load

Use `tl.make_block_ptr` with swapped strides for zero-copy transpose:

```python
x_ptr_transposed = tl.make_block_ptr(
    base=x_ptr,
    shape=(N, M),
    strides=(stride_col, stride_row),  # swapped!
    offsets=(bn, bm),
    block_shape=(BLOCK_N, BLOCK_M),
    order=(1, 0)
)
```

---

## 8. Custom Ops (A5 Architecture)

For operations not covered by built-in ops:

```python
@al.register_custom_op
class my_custom_op:
    name = 'my_custom_op'
    core = al.CORE.VECTOR
    pipe = al.PIPE.PIPE_V
    mode = al.MODE.SIMT
    
    def __init__(self, src, index, dim, out=None):
        self.symbol = f"my_func_{len(index.shape)}d_{src.dtype.element_ty.cname}"

# Usage
result = al.custom('my_custom_op', src, index, dim=0, out=dst)
```

---

## 9. Key Differences from GPU Programming

| Aspect | GPU (CUDA/Triton) | Ascend NPU |
|--------|-------------------|------------|
| Core model | Many identical SMs | Cube+Vector separation |
| Memory | Shared mem per block | UB per core, L1 shared |
| Sync | `__syncthreads()` | CV sync, pipe barriers |
| Tiling | Grid-level only | Grid + manual inner loops |
| Data types | Native i64 compare | Cast to f32 for vector |
| Atomics | Wide support | Limited, prefer reductions |

---

## 10. References

- [AscendNPU-IR GitHub](https://github.com/Ascend/AscendNPU-IR)
- [Official Documentation](https://ascendnpu-ir.gitcode.com)
- [Triton-Ascend](https://gitcode.com/Ascend/triton-ascend/)
- [TileLang-Ascend](https://gitcode.com/Ascend/tilelang-ascend/)

---

*Last updated: 2026-03-30*
