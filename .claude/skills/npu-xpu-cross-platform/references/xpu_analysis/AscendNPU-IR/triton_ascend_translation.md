# Triton-Ascend: TTIR → AscendNPU-IR Translation

> **Summary:** Deep-dive into Triton-Ascend's compilation pipeline, major MLIR passes, and A5 (Ascend910_95) specific features including SIMT mode and new DMA operations.

**Source:** [triton-ascend GitHub](https://github.com/Ascend/triton-ascend) | Version 3.2.0

---

## 1. Compilation Pipeline Overview

```
┌────────────────────────────────────────────────────────────────────────┐
│                         TRITON FRONTEND                                 │
│  @triton.jit kernel → Triton Python AST → Triton IR (TTIR)             │
└───────────────────────────────┬────────────────────────────────────────┘
                                │
                    ┌───────────▼───────────┐
                    │      make_ttir()      │
                    │   (common passes)     │
                    │ • inliner             │
                    │ • combine             │
                    │ • canonicalizer       │
                    │ • reorder_broadcast   │
                    │ • cse                 │
                    │ • licm                │
                    │ • loop_unroll         │
                    └───────────┬───────────┘
                                │
┌───────────────────────────────▼───────────────────────────────────────┐
│                    ttir_to_linalg() [triton-adapter]                   │
│                                                                         │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │ Pass 1: auto_blockify (grid expansion)                           │   │
│  │ Pass 2: dag_sync / dag_scope / dag_ssbuffer (auto scheduling)    │   │
│  │ Pass 3: triton_to_structure (linearize ptr/mask expressions)     │   │
│  │ Pass 4: discrete_mask_access_conversion (non-contiguous patterns)│   │
│  │ Pass 5: triton_to_annotation (compile hints → annotation marks)  │   │
│  │ Pass 6: triton_to_unstructure (discrete axis → scalar loops)     │   │
│  │ Pass 7: triton_to_hivm (block sync → HIVM cross-core sync)       │   │
│  │ Pass 8: triton_to_hfusion (histogram → HFusion dialect)          │   │
│  │ Pass 9: triton_to_llvm (inline assembly → LLVM dialect)          │   │
│  │ Pass 10: bubble_up_operation (optimize extract ops)              │   │
│  │ Pass 11: triton_to_linalg (core tensor/memory ops → Linalg)      │   │
│  └─────────────────────────────────────────────────────────────────┘   │
│                                                                         │
│  Output: Linalg IR + HFusion/HIVM/Annotation dialects                   │
└───────────────────────────────┬────────────────────────────────────────┘
                                │
                    ┌───────────▼───────────┐
                    │   bishengir-compile   │
                    │ (HFusion → HIVM → LIR)│
                    │                       │
                    │ • hfusion-compile     │
                    │ • hivm-compile        │
                    │ • triton-kernel-compile│
                    └───────────┬───────────┘
                                │
                    ┌───────────▼───────────┐
                    │   kernel.o (binary)   │
                    └───────────────────────┘
```

---

## 2. Major MLIR Passes

### 2.1 TritonToStructured Pass

**Purpose:** Linearize pointer and mask expressions to eliminate integer division (`//`) and modulo (`%`) operations.

| Converter | Input Pattern | Output Pattern |
|-----------|--------------|----------------|
| `RewriteAddPtrOp` | `ptr + x // 1024 * 4096 + x % 1024 * 4` | `PtrState` object with per-axis offsets |
| `CreateAddPtr` | `PtrState` | Clean `AddPtrOp` without `//` and `%` |
| `RewriteLoadOp` | `mask = x // 1024 < 8 and x % 1024 < 1024` | `MaskState` with per-dim bounds |
| `BuildMask` | `MaskState` | New mask expression without `//` and `%` |
| `RewriteFor/While` | Loop body with ptr overlapping | Cleaned loop body |

**Limitation:** Axis must be exactly divisible by split factor; `XBLOCK` must be integer multiple/divisor of `divisor`.

### 2.2 Discrete Mask Access Conversion

**Purpose:** Handle non-contiguous memory access patterns before lowering to scalar loops.

| Converter | Transformation |
|-----------|---------------|
| `DiscreteMaskLoadConversion` | `load(masked)` → `load(all)` + `select(mask, loaded, other)` |
| `DiscreteMaskStoreConversion` | `store(masked)` → `load(dst)` + `select(mask, value, loaded)` + `store(result)` |
| `DiscreteMaskAtomicAddConversion` | `atomic_add(masked, val)` → `select(mask, val, 0)` + `atomic_add(result)` |

### 2.3 TritonToUnstructured Pass

**Purpose:** Convert tensor ops with discrete indices into explicit scalar loops.

```cpp
// Input: tensor load with discrete mask
x = tl.load(ptr + indices, mask)

// Output: scalar loop
for i in range(N):
    for j in range(M):
        if mask[i][j]:
            out[i][j] = ptr[indices[i][j]]
```

**Converters:**
- `UnstructuredMemAccessConverter<triton::LoadOp>` → multi-loop scalar load
- `UnstructuredMemAccessConverter<triton::StoreOp>` → multi-loop scalar store
- `UnstructuredMemAccessConverter<triton::AtomicRMWOp>` → multi-loop scalar atomic
- `UnstructuredMemAccessConverter<triton::AtomicCASOp>` → multi-loop scalar CAS

### 2.4 TritonToLinalg Pass

**Core tensor operation lowering:**

| Triton Op | Linalg/MLIR IR |
|-----------|---------------|
| `triton::LoadOp` | `memref::copy` + `bufferization::ToTensorOp` |
| `triton::StoreOp` | `memref::copy` |
| `triton::AddPtrOp` | `memref::ReinterpretCastOp` |
| `triton::DotOp` | `linalg::MatmulOp` |
| `triton::ReduceOp` | `linalg::ReduceOp` |
| `triton::BroadcastOp` | `linalg::BroadcastOp` |
| `triton::TransOp` | `linalg::TransposeOp` |
| `triton::SplatOp` | `linalg::FillOp` |
| `triton::ReshapeOp` | `tensor::ReshapeOp` |
| `triton::ExpandDimsOp` | `tensor::ExpandShapeOp` |
| `triton::ScanOp` | `func::CallOp` (external function) |
| `triton::GatherOp` | `func::FuncOp` |
| `triton::SortOp` | `func::FuncOp` |
| `triton::GetProgramIdOp` | Function parameter |
| `triton::GetNumProgramsOp` | Function parameter |

### 2.5 TritonToHIVM Pass

**Purpose:** Convert Triton sync operations to HIVM cross-core sync instructions.

| Triton API | HIVM Instruction |
|------------|-----------------|
| `tl.sync_block_all("all", event_id)` | Global block sync |
| `tl.sync_block_set(sender, receiver, event_id)` | Set sync point |
| `tl.sync_block_wait(sender, receiver, event_id)` | Wait for sync |

### 2.6 TritonToHFusion Pass

**Purpose:** Convert Ascend-specific ops to HFusion dialect.

| Triton Op | HFusion Op |
|-----------|-----------|
| `triton::HistogramOp` | `hfusion::HistogramOp` |

### 2.7 TritonToAnnotation Pass

**Purpose:** Convert compile hints to backend annotations.

```python
# Triton code
value = tl.load(ptr)
al.compile_hint(value, "mayDiscretememaccess")

# Becomes
annotation::MarkOp with "mayDiscretememaccess" attribute
```

---

## 3. A5 (Ascend910_95) Specific Features

### 3.1 SIMT Mode

A5 supports a new **SIMT (Single Instruction Multiple Threads)** execution mode alongside the traditional SIMD mode.

**Compilation modes:**
| Mode | `compile_mode` | Description |
|------|---------------|-------------|
| SIMD | `"simd"` | Default tile-based SIMD execution |
| SIMT Template | `"unstructured_in_simt"` | Hybrid: structured ops as SIMD, discrete ops as SIMT |
| Pure SIMT | `"simt_only"` | GPU-style SIMT execution for complex patterns |

**SIMT compile options:**
```python
@triton.autotune(configs=[
    triton.Config({}, num_warps=4, compile_mode="simt_only"),
])
```

| Option | Description |
|--------|-------------|
| `num_warps` | Number of warps (SIMT threads) |
| `warp_size` | Threads per warp (default 32) |
| `simt_stack_limit` | Stack size per SIMT thread |
| `shared_mem_dynamic_size` | Dynamic shared memory (default 122KB for SIMT) |
| `enable_bishengir_simt_optimization` | Enable SIMT-specific optimizations |
| `enable_simt_reorder_instruction` | Enable SIMT instruction reordering |
| `disable_fma` | Disable FMA for higher precision |

### 3.2 SIMT Custom Ops (New DMA Features)

A5 introduces **SIMT-mode custom ops** for complex memory access patterns:

#### 3.2.1 `index_select` (GM → UB Gather)

```python
# Gather from GM to UB using index tensor
result = al.custom('__builtin_index_select',
    src=src_gm_ptr,        # Source in Global Memory
    index=index_ub,        # Index tensor in UB
    dim=0,                 # Dimension to gather along
    bound=max_index,       # Upper boundary
    end_offset=(Ai, B),    # End offsets per dimension
    start_offset=(0, 0),   # Start offsets for source
    src_stride=(stride0, stride1),
    other=0.0,             # Default value for OOB
    out=out_ub             # Output in UB
)
```

**Formula:**
```
out[i][0:B] = src[index[i]][start:end]
```

**Supported ranks:** 2D-5D source, 1D-2D index

#### 3.2.2 `index_put` (UB → GM Scatter)

```python
# Scatter from UB to GM using index tensor
al.custom('__builtin_index_put',
    dst=dst_gm_ptr,        # Destination in GM
    index=index_ub,        # Index tensor in UB
    value=value_ub,        # Values to scatter
    dim=0,                 # Dimension to scatter along
    bound=max_index,       # Upper boundary
    dst_shape=(M, N),      # Destination shape
    dst_offset=(0, 0),     # Destination offsets
    dst_stride=(stride0, stride1)
)
```

**Supported ranks:** 2D-5D

#### 3.2.3 `gather_load` (Flexible Gather)

```python
# Flexible gather with index shapes
result = al.custom('__builtin_gather_load',
    src=src_ptr,
    index=index_ub,
    bound=max_index,
    dim=gather_dim,
    src_stride=(s0, s1, s2),
    index_shape=(I, J, K),
    offsets=(o0, o1, o2),
    out=out_ub
)
```

**Supported ranks:** 1D-5D

#### 3.2.4 `scatter_store` (Flexible Scatter)

```python
# Flexible scatter to GM
al.custom('__builtin_scatter_store',
    dst=dst_ptr,
    value=value_ub,
    index=index_ub,
    bound=max_index,
    dim=scatter_dim,
    dst_stride=(s0, s1, s2),
    index_shape=(I, J, K),
    offsets=(o0, o1, o2)
)
```

### 3.3 Fixpipe (L0C → UB Direct Store)

**A5-only feature:** Direct data movement from L0C (Cube output buffer) to UB.

```python
import triton.language.extra.cann.extension as al
import triton.extension.buffer.language as bl

# Allocate UB buffer
ub_buf = bl.alloc((M, N), dtype=tl.float16, space=al.ascend_address_space.UB)

# Direct L0C → UB transfer (bypasses GM!)
al.fixpipe(
    src=l0c_tensor,              # Source: L0C tensor
    dst=ub_buf,                  # Destination: UB buffer
    dma_mode=al.FixpipeDMAMode.NZ2ND,  # Layout transformation
    dual_dst_mode=al.FixpipeDualDstMode.NO_DUAL
)
```

**DMA Modes:**
| Mode | Description |
|------|-------------|
| `NZ2ND` | NZ (Cube native) → ND (row-major) |
| `NZ2DN` | NZ → DN (column-major) |
| `NZ2NZ` | Keep NZ layout |

**Alignment requirements (32-bit):**
- Last dim: 8-aligned (NZ2ND) or 16-aligned (others)
- First dim: 8-aligned (NZ2DN only)

**Alignment requirements (16-bit):**
- Last dim: 16-aligned
- First dim: 16-aligned (NZ2DN only)

### 3.4 Pipeline Synchronization

Enhanced sync primitives for A5's multi-pipeline architecture:

```python
# Intra-VF sync (Vector pipeline internal)
al.debug_barrier(al.SYNC_IN_VF.VV_ALL)    # All vector ops
al.debug_barrier(al.SYNC_IN_VF.VST_VLD)   # Vector store → vector load
al.debug_barrier(al.SYNC_IN_VF.VLD_VST)   # Vector load → vector store
al.debug_barrier(al.SYNC_IN_VF.VS_ALL)    # Scalar wait for vector

# Cross-core CV sync
al.sync_block_set("cube", "vector", event_id,
                  sender_pipe=al.PIPE.PIPE_FIX,
                  receiver_pipe=al.PIPE.PIPE_MTE2)
al.sync_block_wait("cube", "vector", event_id, ...)
```

---

## 4. Compiler Options (A2/A3 vs A5)

### 4.1 Common Options

| Option | Description | Default |
|--------|-------------|---------|
| `multibuffer` | Enable ping-pong pipeline | True (A2/A3), False (A5) |
| `enable_auto_bind_sub_block` | Auto sub-block binding | None |
| `enable_hivm_auto_cv_balance` | CV workload balancing | None |
| `sync_solver` | Graph-based sync solver | None |
| `unit_flag` | Cube-out optimization | None |

### 4.2 A5-Only Options

| Option | Description |
|--------|-------------|
| `compile_on_910_95` | Target A5 architecture |
| `force_simt_only` | Pure SIMT mode |
| `force_simt_template` | SIMT for discrete, SIMD for structured |
| `shared_mem_dynamic_size` | SIMT shared memory (122KB default) |
| `simt_stack_limit` | Per-thread stack limit |
| `enable_simt_reorder_instruction` | SIMT instruction reordering |
| `disable_fma` | Disable FMA for precision |

### 4.3 A5 Compilation Flow

```python
# compiler.py flow for A5
if options.compile_on_910_95:
    stages["npubin"] = linalg_to_bin_enable_npu_compile_910_95
else:
    stages["npubin"] = linalg_to_bin_enable_npu_compile_A2_A3

# A5-specific passes
if options.force_simt_only:
    # Direct TTIR → SIMT binary (skip Linalg)
    cmd_list += ["--enable-triton-ir-compile", "--pure-simt"]
    cmd_list += [f"--num-warps={opt.num_warps}"]
```

---

## 5. AscendC Correlation

### 5.1 Memory Hierarchy

| Triton API | AscendC Equivalent | IR Representation |
|------------|-------------------|-------------------|
| `tl.load(gm_ptr)` | `DataCopy(ub, gm)` | `memref<#hivm.address_space<gm>>` |
| `bl.alloc(..., space=UB)` | `LocalTensor<T>` | `memref<#hivm.address_space<ub>>` |
| `bl.alloc(..., space=L1)` | `TBuf<L1>` | `memref<#hivm.address_space<l1>>` |
| `al.fixpipe(l0c, ub)` | `FixPipe()` | L0C→UB direct DMA |

### 5.2 Compute Pipelines

| Triton | AscendC | Description |
|--------|---------|-------------|
| `tl.dot()` | `Mmad()` | Matrix multiply on Cube |
| `tl.exp()` | `Exp()` | Vector unit |
| `al.debug_barrier(VV_ALL)` | `pipe_barrier(PIPE_V)` | Vector sync |
| `al.sync_block_*` | CV sync macros | Cross-core sync |

### 5.3 SIMT vs AscendC

| Aspect | SIMT (A5) | AscendC (A2/A3) |
|--------|-----------|-----------------|
| Programming Model | GPU-like threads | Tile-based SIMD |
| Memory Access | Per-thread indexing | Tile DMA |
| Sync | `__syncthreads()` style | Pipeline barriers |
| Best For | Irregular patterns | Regular tile ops |

---

## 6. Debug & Dump IR

```bash
# Enable IR dump
TRITON_ASCEND_DUMP_IR=1 python your_kernel.py

# Dump specific stages
# kernel.ttir.mlir     - After make_ttir()
# kernel.ttadapter.mlir - After triton-adapter
# kernel.npuir.mlir    - After bishengir passes (with --bishengir-print-ir-after)
```

**Debug compile command:**
```python
@triton.jit
def kernel(...):
    ...

# Access debug info
kernel.debug = True
kernel[grid](...)
# Dumps to ~/.triton/cache/<hash>/
```

---

## 7. Summary: TTIR → AscendNPU-IR Flow

```
TTIR (Triton IR)
    │
    ├──[triton_to_structure]────► Linearize ptr/mask expressions
    │
    ├──[discrete_mask_access]───► Handle non-contiguous patterns
    │
    ├──[triton_to_unstructure]──► Discrete axis → scalar loops
    │
    ├──[triton_to_linalg]───────► Core ops → Linalg/MLIR
    │
    ├──[triton_to_hivm]─────────► Sync ops → HIVM dialect
    │
    ├──[triton_to_hfusion]──────► Histogram → HFusion dialect
    │
    └──[triton_to_annotation]───► Compile hints → Annotations
           │
           ▼
    Linalg IR + HFusion + HIVM + Annotation
           │
           ├──[bishengir-compile]──► HFusion optimizations
           │                         │
           │                         ├── Auto-vectorize
           │                         ├── CV fusion
           │                         ├── Multi-buffer
           │                         └── Tiling
           │
           └──[hivm-compile]───────► HIVM → LIR → Binary
```

---

*Last updated: 2026-03-30*
