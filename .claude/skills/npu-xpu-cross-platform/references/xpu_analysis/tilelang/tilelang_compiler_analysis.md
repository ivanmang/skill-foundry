# TileLang Compiler Stack Analysis

TileLang is a tile-based DSL built on top of TVM, designed for writing GPU kernels with explicit tile/fragment programming. This document analyzes how the online_softmax example gets compiled through the pass pipeline.

## 1. Frontend DSL → TVM TIR

### The Online Softmax Example

```python
@tl.jit(out_idx=[1])
def softmax_kernel(M, N, dtype: T.dtype = T.float16) -> "Callable":
    BN = min(tl.next_power_of_2(N), 8192)  # Block size for N dimension
    NN = tl.cdiv(N, NN)                     # Number of iterations

    @T.prim_func
    def main(X: T.Tensor([M, N], dtype), Y: T.Tensor([M, N], dtype)):
        with T.Kernel(M, threads=128) as (i_m):
            # Fragment allocations (registers)
            x = T.alloc_fragment([BN], dtype)
            max_x = T.alloc_fragment([1], dtype)
            exp_x = T.alloc_fragment([BN], accum_dtype)
            lse = T.alloc_fragment([1], accum_dtype)

            # Pass 1: Compute log-sum-exp
            for i_n in T.Pipelined(0, NN):
                T.copy(X[i_m, i_n * BN : (i_n + 1) * BN], x)  # HBM → fragment
                T.reduce_max(x, max_x, dim=0, clear=True)
                for j in T.Parallel(BN):                       # Parallel loop
                    exp_x[j] = T.exp2(x[j] * scale - max_x[0] * scale)
                T.reduce_sum(exp_x, sum_exp_x, dim=0, clear=True)
                lse[0] = ...  # Online LSE update

            # Pass 2: Normalize
            for i_n in T.Pipelined(0, NN):
                T.copy(X[i_m, ...], x)
                for j in T.Parallel(BN):
                    y[j] = T.exp2(x[j] * scale - lse[0])
                T.copy(y, Y[i_m, ...])                         # fragment → HBM

    return main
```

### DSL Constructs → TVM TIR Mapping

| TileLang Construct | TVM TIR Representation |
|-------------------|------------------------|
| `T.Kernel(M, threads=128)` | `tir.AttrStmt` with `thread_extent` |
| `T.alloc_fragment([BN], dtype)` | `tir.Allocate` with scope `"local.fragment"` |
| `T.alloc_shared(...)` | `tir.Allocate` with scope `"shared"` |
| `T.Parallel(BN)` | Parallel for-loop with `"parallel"` kind |
| `T.Pipelined(0, NN)` | For-loop with pipeline annotations |
| `T.copy(src, dst)` | `tir.call_intrin("tl.tileop.copy", ...)` |
| `T.reduce_max(...)` | `tir.call_intrin("tl.tileop.reduce", ...)` |

---

## 2. Pass Pipeline Overview

TileLang's compilation happens in two major phases:

### Phase 1: LowerAndLegalize

```python
mod = tir.transform.BindTarget(target)(mod)       # Bind CUDA target
mod = tilelang.transform.LegalizeNegativeIndex(mod)
mod = tilelang.transform.InjectAssumes(mod)        # Add shape bounds
mod = tilelang.transform.Simplify(mod)
mod = tilelang.transform.LayoutReducer(mod)        # ← Set reducer layouts
mod = tilelang.transform.LayoutInference(mod)      # ← CRITICAL: Infer fragment layouts
mod = tilelang.transform.LowerTileOp(mod)          # ← CRITICAL: Lower T.copy/T.reduce to loops
mod = tilelang.transform.LowerL2Persistent(mod)
mod = tilelang.transform.DecoupleTypeCast(mod)
mod = tilelang.transform.LegalizeVectorizedLoop(mod)
mod = tilelang.transform.LegalizeSafeMemoryAccess(mod)
mod = tilelang.transform.LowerAccessPtr(mod)
mod = tilelang.transform.Simplify(mod)
```

### Phase 2: OptimizeForTarget

```python
mod = tilelang.transform.LowerSharedTmem(mod)
mod = tilelang.transform.MultiVersionBuffer(mod)
mod = tilelang.transform.LowerSharedBarrier(mod)
mod = tilelang.transform.PipelinePlanning(mod)          # ← Analyze pipeline stages
mod = tilelang.transform.InjectSoftwarePipeline(mod)    # ← Generate pipelined code
mod = tilelang.transform.Simplify(mod)
mod = tir.transform.NarrowDataType(32)(mod)
mod = tilelang.transform.FlattenBuffer(mod)
mod = tilelang.transform.VectorizeLoop(mod)             # ← Vectorize parallel loops
mod = tilelang.transform.StorageRewrite(mod)
mod = tilelang.transform.UnrollLoop(mod)                # ← Unroll inner loops
mod = tir.transform.Simplify(mod)
mod = tir.transform.HoistIfThenElse(mod)
mod = tilelang.transform.LowerThreadAllreduce(mod)      # ← Warp shuffle for reductions
mod = tilelang.transform.LowerLDGSTG(mod)               # ← ldg/stg intrinsics
mod = tilelang.transform.SplitHostDevice(mod)           # ← Split host/device code
mod = tilelang.transform.MergeSharedMemoryAllocations(mod)
mod = tilelang.transform.ThreadSync("shared")(mod)      # ← Insert __syncthreads
```

---

## 3. Key Passes Explained

### 3.1 LayoutInference (layout_inference.cc)

**Purpose**: Infer memory layouts for fragments and shared memory based on access patterns.

**What it does**:
- Analyzes `T.Parallel` loops to determine thread→data mapping
- Creates `Layout` objects that describe how data is distributed across threads
- Propagates layout constraints through copy operations

**Example**:
```python
# Input: T.Parallel(BN) loop accessing x[j]
# Output: Layout annotation showing each thread owns BN/128 elements
```

The layout inference uses a **union-find** based constraint propagation:
- Copy ops create constraints: `layout(src) == layout(dst)`
- Parallel loops create constraints: `layout(buffer) matches thread distribution`

### 3.2 LowerTileOp (lower_tile_op.cc)

**Purpose**: Lower high-level tile operations to explicit loops.

**Transforms**:

```python
# Before:
T.copy(X[i_m, i_n * BN : (i_n + 1) * BN], x)

# After:
for tx in range(128):  # threads
    for vi in range(BN // 128):  # elements per thread
        idx = tx * (BN // 128) + vi
        x[idx] = X[i_m, i_n * BN + idx]
```

```python
# Before:
T.reduce_max(x, max_x, dim=0, clear=True)

# After:
# 1. Local reduction within thread's elements
# 2. Warp shuffle reduction
# 3. Cross-warp reduction via shared memory
```

### 3.3 PipelinePlanning (pipeline_planning.cc)

**Purpose**: Analyze `T.Pipelined` loops and determine stage assignments.

**What it does**:
- Identifies producer (memory loads) and consumer (compute) operations
- Builds dependency graph between operations
- Assigns stage IDs for software pipelining
- Plans barrier synchronization points

**Example pipeline stages**:
```
Stage 0: T.copy(X → x)           # Memory load
Stage 1: T.reduce_max(x, max_x)  # Compute
Stage 2: T.Parallel exp(...)     # Compute
Stage 3: T.reduce_sum(...)       # Compute
```

### 3.4 InjectSoftwarePipeline (inject_software_pipeline.cc)

**Purpose**: Transform loop structure for multi-stage pipelining.

**Before**:
```python
for i_n in range(NN):
    load(i_n)
    compute(i_n)
```

**After** (2-stage pipeline):
```python
# Prologue: prefetch first iteration
load(0)

# Main loop: overlap load(i+1) with compute(i)
for i_n in range(NN - 1):
    load(i_n + 1)  # async prefetch
    compute(i_n)   # process current

# Epilogue: drain last iteration
compute(NN - 1)
```

### 3.5 VectorizeLoop

**Purpose**: Convert parallel loops to vectorized loads/stores.

**Example**:
```python
# Before:
for j in T.Parallel(128):
    y[j] = exp_x[j]

# After (vectorized):
for j in T.Vectorized(128, vec_width=4):
    y[j:j+4] = exp_x[j:j+4]  # float4 load/store
```

### 3.6 LowerThreadAllreduce

**Purpose**: Lower tile-level reductions to GPU warp shuffles.

**For `T.reduce_max`**:
```cuda
// Lower to warp shuffle reduction
max_val = __shfl_xor_sync(0xFFFFFFFF, max_val, 16);
max_val = fmaxf(max_val, __shfl_xor_sync(0xFFFFFFFF, max_val, 8));
max_val = fmaxf(max_val, __shfl_xor_sync(0xFFFFFFFF, max_val, 4));
// ... etc for warp-level reduction
```

---

## 4. Online Softmax IR Evolution

### Stage 1: After Parsing (High-level TileLang IR)

```
PrimFunc main(X[M, N], Y[M, N]):
  AttrStmt [thread_extent = M]:
    Allocate x[BN] scope="local.fragment"
    Allocate max_x[1] scope="local.fragment"
    ...
    For i_n in Pipelined(0, NN):
      CallIntrin("tl.tileop.copy", X[...], x)
      CallIntrin("tl.tileop.reduce", x, max_x, "max", 0, True)
      For j in Parallel(BN):
        exp_x[j] = exp2(x[j] * scale - max_x[0] * scale)
      CallIntrin("tl.tileop.reduce", exp_x, sum_exp_x, "sum", 0, True)
      ...
```

### Stage 2: After LayoutInference

```
PrimFunc main(X[M, N], Y[M, N]):
  # Layout annotations added
  @layout_map = {x: Fragment(BN, thread_stride=BN/128),
                 max_x: Fragment(1, replicated)}
  ...
```

### Stage 3: After LowerTileOp

```
PrimFunc main(X[M, N], Y[M, N]):
  AttrStmt [thread_extent = M]:
    Allocate x_local[BN/128] scope="local"  # Per-thread allocation
    ...
    For i_n in range(NN):
      # T.copy lowered to explicit indexing
      For vi in range(BN/128):
        x_local[vi] = X[i_m, i_n * BN + threadIdx.x * (BN/128) + vi]
      
      # T.reduce_max lowered to local + shuffle reduction
      local_max = -inf
      For vi in range(BN/128):
        local_max = max(local_max, x_local[vi])
      max_val = warp_reduce_max(local_max)
      
      # T.Parallel lowered
      For vi in range(BN/128):
        exp_local[vi] = exp2(x_local[vi] * scale - max_val * scale)
      ...
```

### Stage 4: After InjectSoftwarePipeline

```
# Prologue
async_load(X[0, ...] → x_buf[0])
commit_group()

# Main loop
For i_n in range(NN - 1):
  wait_group(0)
  compute(x_buf[i_n % 2])
  async_load(X[i_n+1, ...] → x_buf[(i_n+1) % 2])
  commit_group()

# Epilogue
wait_group(0)
compute(x_buf[(NN-1) % 2])
```

### Stage 5: After VectorizeLoop + UnrollLoop

```
# Vectorized and unrolled
For i_n in range(NN):
  # float4 loads
  float4 x0_4 = *((float4*)&X[...]);
  float4 x1_4 = *((float4*)&X[...]);
  
  # Unrolled computation
  float max_val = x0_4.x;
  max_val = fmaxf(max_val, x0_4.y);
  max_val = fmaxf(max_val, x0_4.z);
  ...
  
  # Warp shuffle
  max_val = __shfl_xor_sync(0xFFFFFFFF, max_val, 16);
  ...
```

---

## 5. Comparison with Other Tile DSLs

| Feature | TileLang | Triton | TVM TE | MLIR Linalg |
|---------|----------|--------|--------|-------------|
| **IR Base** | TVM TIR | TTIR (custom) | TVM TE | MLIR |
| **Fragment allocation** | `T.alloc_fragment` | Implicit | N/A | `memref.alloc` |
| **Layout inference** | `LayoutInference` pass | Implicit | Explicit schedule | Transform dialect |
| **Pipeline** | `T.Pipelined` + pass | `tl.async_*` | `tensorize` | Async dialect |
| **Warp reduction** | `T.reduce_*` → shuffle | `tl.reduce` | `comm_reducer` | `vector.reduction` |
| **Loop transforms** | Passes (unroll, vectorize) | Autotuner | Schedule primitives | Transform dialect |

---

## 6. Key Design Patterns

### 6.1 Tile Operations as Intrinsics

TileLang represents high-level ops as `tir.call_intrin`:
```python
tir.call_intrin("handle", tir.op.Op.get("tl.tileop.copy"), src, dst)
tir.call_intrin("handle", tir.op.Op.get("tl.tileop.reduce"), buf, out, kind, dim, clear)
```

This allows:
- Clean separation between DSL and lowering
- Multiple lowering strategies per op (e.g., sync vs async copy)
- Easy extensibility

### 6.2 Layout-Driven Lowering

Fragment layouts determine:
- How buffers are allocated (per-thread vs shared)
- How loops are generated (stride patterns)
- How shuffles are inserted for cross-thread ops

### 6.3 Annotation-Based Pipeline Planning

Pipeline annotations flow through passes:
```python
For i_n in Pipelined(0, NN, num_stages=2):
    ...
```
→ Analyzed by `PipelinePlanning`
→ Multi-version buffers created by `MultiVersionBuffer`
→ Transformed by `InjectSoftwarePipeline`

---

## 7. Inner Loop IR Generation

The final inner loop structure for softmax:

```cuda
// Per-thread registers
float x[4];  // BN/128 elements per thread
float max_val, sum_val;

for (int i_n = 0; i_n < NN; i_n++) {
    // Vectorized global load
    float4 tmp = *((float4*)&X[row * N + i_n * BN + tid * 4]);
    x[0] = tmp.x; x[1] = tmp.y; x[2] = tmp.z; x[3] = tmp.w;
    
    // Local max reduction
    max_val = x[0];
    #pragma unroll
    for (int i = 1; i < 4; i++) max_val = fmaxf(max_val, x[i]);
    
    // Warp shuffle max
    max_val = fmaxf(max_val, __shfl_xor_sync(0xFFFFFFFF, max_val, 16));
    max_val = fmaxf(max_val, __shfl_xor_sync(0xFFFFFFFF, max_val, 8));
    max_val = fmaxf(max_val, __shfl_xor_sync(0xFFFFFFFF, max_val, 4));
    max_val = fmaxf(max_val, __shfl_xor_sync(0xFFFFFFFF, max_val, 2));
    max_val = fmaxf(max_val, __shfl_xor_sync(0xFFFFFFFF, max_val, 1));
    
    // Exp and local sum
    sum_val = 0;
    #pragma unroll
    for (int i = 0; i < 4; i++) {
        x[i] = exp2f((x[i] - max_val) * 1.44269504f);
        sum_val += x[i];
    }
    
    // Warp shuffle sum (similar pattern)
    sum_val += __shfl_xor_sync(0xFFFFFFFF, sum_val, 16);
    // ... etc
    
    // Online LSE update
    lse = log2f(exp2f(lse - max_val) + sum_val) + max_val;
}
```

---

## 8. Summary: TileLang Pass Pipeline

```
┌─────────────────────────────────────────────────────────────────┐
│  TileLang DSL (Python)                                          │
│  T.Kernel, T.alloc_fragment, T.copy, T.reduce_*, T.Parallel     │
└───────────────────────────────┬─────────────────────────────────┘
                                ↓
┌─────────────────────────────────────────────────────────────────┐
│  TVM TIR (with TileLang intrinsics)                             │
│  tir.call_intrin("tl.tileop.copy", ...), scope="local.fragment" │
└───────────────────────────────┬─────────────────────────────────┘
                                ↓
┌─────────────────────────────────────────────────────────────────┐
│  LayoutInference                                                 │
│  - Infer fragment/shared layouts from access patterns           │
│  - Constraint propagation via union-find                        │
└───────────────────────────────┬─────────────────────────────────┘
                                ↓
┌─────────────────────────────────────────────────────────────────┐
│  LowerTileOp                                                     │
│  - T.copy → explicit loops with thread indexing                 │
│  - T.reduce_* → local + warp reduction                          │
│  - T.Parallel → vectorizable loops                              │
└───────────────────────────────┬─────────────────────────────────┘
                                ↓
┌─────────────────────────────────────────────────────────────────┐
│  PipelinePlanning + InjectSoftwarePipeline                      │
│  - Analyze T.Pipelined loops                                    │
│  - Multi-version buffers                                        │
│  - Prologue/epilogue generation                                 │
└───────────────────────────────┬─────────────────────────────────┘
                                ↓
┌─────────────────────────────────────────────────────────────────┐
│  Target Optimizations                                            │
│  - VectorizeLoop (float4 loads)                                 │
│  - UnrollLoop                                                   │
│  - LowerThreadAllreduce (warp shuffles)                         │
│  - LowerLDGSTG (ldg/stg intrinsics)                             │
│  - ThreadSync (__syncthreads)                                   │
└───────────────────────────────┬─────────────────────────────────┘
                                ↓
┌─────────────────────────────────────────────────────────────────┐
│  CUDA C++ Code                                                   │
│  nvcc compilation → cubin                                       │
└─────────────────────────────────────────────────────────────────┘
```

---

## References

- TileLang repo: https://github.com/tile-ai/tilelang
- TVM TIR: https://tvm.apache.org/docs/reference/api/python/tir.html
- Key source files:
  - `tilelang/engine/phase.py` - Pass pipeline definition
  - `src/transform/layout_inference.cc` - Layout inference
  - `src/transform/lower_tile_op.cc` - Tile op lowering
  - `src/transform/pipeline_planning.cc` - Pipeline analysis
