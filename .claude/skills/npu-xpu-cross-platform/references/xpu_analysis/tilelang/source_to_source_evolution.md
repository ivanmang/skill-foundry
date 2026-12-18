# TileLang Softmax: Source-to-Source Pass Evolution

This document shows the IR transformation at each key compilation pass for a softmax kernel.

---

## Quick Reference: blockIdx.x → Load Offset Transformation

The key question: How does `T.copy(X[bx, 0:N], x)` become `X[bx * N + tx * 8 + i]`?

### Transformation Summary

| Pass | IR Representation | Load Expression |
|------|-------------------|-----------------|
| **0 (Initial)** | `T.copy(T.region(X[bx, 0], 1, 1, 1024), T.region(x[0], 2, 1024))` | High-level tile copy |
| **8 (LayoutInference)** | Same + `layout_map` metadata | Adds thread distribution info |
| **9 (LowerTileOp)** | `x[(tx * 8 + i) % 8] = X[bx, tx * 8 + i]` | Explicit thread indexing |
| **29 (VectorizeLoop)** | `x[0:8] = X[bx * 1024 + tx * 8 : bx * 1024 + tx * 8 + 8]` | Flattened + vectorized |
| **CUDA Output** | `*(float4*)(X + bx * 1024 + tx * 8)` | Final pointer arithmetic |

### The Key Formula

For a 2D buffer `X[M, N]` accessed as `X[bx, 0:N]` with `threads` threads:
```
elements_per_thread = N / threads
global_offset = bx * N + tx * elements_per_thread + local_i

// Example: X[128, 1024], threads=128
elements_per_thread = 1024 / 128 = 8
X[bx, tx * 8 + i]  →  X[bx * 1024 + tx * 8 + i]  →  *(X + bx * 1024 + tx * 8)
```

### Pass-by-Pass Breakdown

**Pass 0 (Initial):** `bx` is just a symbolic block index
```python
bx = T.launch_thread("blockIdx.x", 128)
T.copy(T.region(X[bx, 0], 1, 1, 1024), ...)  # X[bx, 0:1024] as a tile region
```

**Pass 9 (LowerTileOp):** Thread distribution applied
```python
# Fragment shrinks: x[1024] → x[8] (per-thread)
# T.copy becomes explicit loop:
for i in T.vectorized(8):
    x[(tx * 8 + i) % 8] = X[bx, tx * 8 + i]
    # ↑ Local index       ↑ Global index with bx and tx
```

**Pass 29 (VectorizeLoop):** Indices flattened for row-major access
```python
x[0:8] = X[bx * 1024 + tx * 8 : bx * 1024 + tx * 8 + 8]
#         ↑ Row offset   ↑ Thread offset within row
```

**CUDA Output:** Final pointer arithmetic
```cpp
*(float4*)(X + ((int)blockIdx.x) * 1024 + ((int)threadIdx.x) * 8)
```

---

## Pass 0: Initial (TileLang DSL → TVM TIR)

**Input: TileLang Python DSL**
```python
@T.prim_func
def softmax_kernel(X: T.Tensor([M, N], T.float16), Y: T.Tensor([M, N], T.float16)):
    with T.Kernel(M, threads=128) as (i_m,):
        x = T.alloc_fragment([BN], T.float16)
        max_x = T.alloc_fragment([1], T.float16)
        exp_x = T.alloc_fragment([BN], T.float32)
        sum_exp_x = T.alloc_fragment([1], T.float32)
        y = T.alloc_fragment([BN], T.float16)
        
        T.copy(X[i_m, 0:BN], x)
        T.reduce_max(x, max_x, dim=0, clear=True)
        for j in T.Parallel(BN):
            exp_x[j] = T.exp2(T.cast(x[j], T.float32) * scale - T.cast(max_x[0], T.float32) * scale)
        T.reduce_sum(exp_x, sum_exp_x, dim=0, clear=True)
        for j in T.Parallel(BN):
            y[j] = T.cast(exp_x[j] / sum_exp_x[0], T.float16)
        T.copy(y, Y[i_m, 0:BN])
```

**Output: TVM TIR (Pass 0)**
```python
@T.prim_func
def main(X_handle: T.handle, Y_handle: T.handle):
    X = T.match_buffer(X_handle, (128, 1024), "float16")
    Y = T.match_buffer(Y_handle, (128, 1024), "float16")
    
    bx = T.launch_thread("blockIdx.x", 128)
    tx = T.launch_thread("threadIdx.x", 128)
    
    with T.block("tilelang_root"):
        # Fragment allocations - LOGICAL size (1024 elements)
        x = T.alloc_buffer((1024,), "float16", scope="local.fragment")
        y = T.alloc_buffer((1024,), "float16", scope="local.fragment")
        max_x = T.alloc_buffer((1,), "float16", scope="local.fragment")
        exp_x = T.alloc_buffer((1024,), scope="local.fragment")
        sum_exp_x = T.alloc_buffer((1,), scope="local.fragment")
        
        # High-level tile operations
        T.copy(T.region(X[bx, 0], 1, 1, 1024), T.region(x[0], 2, 1024))
        T.reduce(x[0:1024], max_x[0], "max", 0, T.bool(True))
        
        for j in T.parallel(1024):
            exp_x[j] = T.exp2(T.Cast("float32", x[j]) * 1.44269504 - T.Cast("float32", max_x[0]) * 1.44269504)
        
        T.reduce(exp_x[0:1024], sum_exp_x[0], "sum", 0, T.bool(True))
        
        for j in T.parallel(1024):
            y[j] = T.Cast("float16", exp_x[j] / sum_exp_x[0])
        
        T.copy(T.region(y[0], 1, 1024), T.region(Y[bx, 0], 2, 1, 1024))
```

**Key observations:**
- `scope="local.fragment"` indicates tile-level buffers
- `T.copy`, `T.reduce` are high-level tile ops
- `T.parallel(1024)` is a parallel loop over all elements
- Buffer sizes are LOGICAL (1024), not physical

---

## Pass 8: LayoutInference

**Changes:** Adds layout metadata annotations

```python
# Layout annotations added to blocks
T.block_attr({"layout_map": {
    x: metadata["tl.Fragment"][0],      # x layout
    max_x: metadata["tl.Fragment"][1],  # max_x layout
    exp_x: metadata["tl.Fragment"][2],  # exp_x layout
    ...
}})

# Parallel loops get layout annotations
for j in T.parallel(1024, annotations={"parallel_loop_layout": metadata["tl.Fragment"][2]}):
    exp_x[j] = ...
```

**Purpose:** Links buffers to thread distribution for later lowering.

---

## Pass 9: LowerTileOp (THE KEY TRANSFORMATION)

**Before:** Logical 1024-element fragments + high-level ops
**After:** Physical 8-element per-thread buffers + explicit loops

```python
@T.prim_func
def main(X_handle: T.handle, Y_handle: T.handle):
    X = T.match_buffer(X_handle, (128, 1024), "float16")
    Y = T.match_buffer(Y_handle, (128, 1024), "float16")
    
    with T.block("root"):
        # PHYSICAL size: 8 elements per thread (1024 / 128 threads)
        x = T.Buffer((8,), "float16", scope="local")
        max_x = T.Buffer((1,), "float16", scope="local")
        exp_x = T.Buffer((8,), scope="local")
        sum_exp_x = T.Buffer((1,), scope="local")
        y = T.Buffer((8,), "float16", scope="local")
        
        bx = T.launch_thread("blockIdx.x", 128)
        tx = T.launch_thread("threadIdx.x", 128)
        
        # Shared memory for cross-thread reductions
        workspace = T.alloc_buffer((128,), "float16", scope="shared.dyn")
        workspace_1 = T.alloc_buffer((128,), scope="shared.dyn")
        
        # T.copy → explicit vectorized load with thread indexing
        if tx < 128 and tx >= 0:
            for i in T.vectorized(8):
                x[(tx * 8 + i) % 8] = X[bx, tx * 8 + i]
        
        # T.reduce(max) → local reduction + AllReduce extern
        for i in T.unroll(1):
            max_x[0] = T.float16("-inf")
            for rv in T.unroll(8):
                max_x[0] = T.max(max_x[0], x[rv])
            max_x[0] = T.call_extern("float16", 
                "tl::AllReduce<tl::MaxOp, 128, 1, 0, tl::NamedBarrier<128>>::run",
                max_x[0], T.tvm_access_ptr(..., workspace.data, ...))
        
        # T.parallel → unrolled + vectorized compute
        for i in T.unroll(2):
            for vec in T.vectorized(4):
                exp_x[i * 4 + vec] = T.exp2(
                    T.Cast("float32", x[i * 4 + vec]) * 1.44269504 
                    - T.Cast("float32", max_x[0]) * 1.44269504)
        
        # T.reduce(sum) → local reduction + AllReduce extern
        for i in T.unroll(1):
            sum_exp_x[0] = T.float32(0.0)
            for rv in T.unroll(8):
                sum_exp_x[0] = sum_exp_x[0] + exp_x[rv]
            sum_exp_x[0] = T.call_extern("float32",
                "tl::AllReduce<tl::SumOp, 128, 1, 0, tl::NamedBarrier<128>>::run",
                sum_exp_x[0], T.tvm_access_ptr(..., workspace_1.data, ...))
        
        # Normalize
        for i in T.unroll(2):
            for vec in T.vectorized(4):
                y[i * 4 + vec] = T.Cast("float16", exp_x[i * 4 + vec] / sum_exp_x[0])
        
        # T.copy → explicit vectorized store
        if tx < 128 and tx >= 0:
            for i in T.vectorized(8):
                Y[bx, tx * 8 + i] = y[(tx * 8 + i) % 8]
```

**Key transformations:**
| Before | After |
|--------|-------|
| `T.alloc_buffer((1024,), scope="local.fragment")` | `T.Buffer((8,), scope="local")` |
| `T.copy(X[...], x)` | `for i in T.vectorized(8): x[i] = X[bx, tx*8+i]` |
| `T.reduce(x, max_x, "max")` | `for rv in T.unroll(8): max_x = max(...)` + `AllReduce` |
| `for j in T.parallel(1024)` | `for i in T.unroll(2): for vec in T.vectorized(4)` |

---

## Pass 29: VectorizeLoop

**Changes:** Converts vectorized accesses to vector types

```python
# Vector load (8 elements at once)
x_1[0:8] = X_1[bx * 1024 + tx * 8 : bx * 1024 + tx * 8 + 8]

# Vector compute with broadcast
exp_x_1[i * 4 : i * 4 + 4] = T.exp2(
    T.Cast("float32x4", x_1[i * 4 : i * 4 + 4])           # half4 → float4
    * T.Broadcast(T.float32(1.44269504), 4)               # scalar → float4
    - T.Broadcast(T.Cast("float32", max_x_1[0]) * 1.44269504, 4)
)

# Vector normalize
y_1[i * 4 : i * 4 + 4] = T.Cast("float16x4",             # float4 → half4
    exp_x_1[i * 4 : i * 4 + 4] 
    / T.Broadcast(sum_exp_x_1[0], 4)                      # scalar → float4
)

# Vector store
Y_1[bx * 1024 + tx * 8 : bx * 1024 + tx * 8 + 8] = y_1[0:8]
```

**Key observations:**
- `float32x4` and `float16x4` vector types
- `T.Broadcast(scalar, 4)` for scalar→vector expansion
- Slice notation `[i*4 : i*4+4]` represents 4-wide vector ops

---

## Pass 32: UnrollLoop

**Changes:** Fully unrolls inner loops, explicit register allocation

```python
@T.prim_func
def main(X_handle: T.handle, Y_handle: T.handle):
    X = T.match_buffer(X_handle, (128, 1024), "float16")
    Y = T.match_buffer(Y_handle, (128, 1024), "float16")
    
    bx = T.launch_thread("blockIdx.x", 128)
    
    # All allocations are REGISTERS (scope="local")
    x = T.allocate([8], "float16", "local")
    max_x = T.allocate([1], "float16", "local")
    workspace = T.allocate([128], "float16", "shared.dyn")
    exp_x = T.allocate([8], "float32", "local")
    sum_exp_x = T.allocate([1], "float32", "local")
    workspace_1 = T.allocate([128], "float32", "shared.dyn")
    y = T.allocate([8], "float16", "local")
    
    tx = T.launch_thread("threadIdx.x", 128)
    
    # Vector load (stays as slice)
    x_1[0:8] = X_1[bx * 1024 + tx * 8 : bx * 1024 + tx * 8 + 8]
    
    # Local max (unrolled loop)
    max_x_1[0] = T.float16("-inf")
    for rv in T.unroll(8):
        max_x_1[0] = T.max(max_x_1[0], x_1[rv])
    
    # Cross-thread max
    max_x_1[0] = T.call_extern("float16", 
        "tl::AllReduce<tl::MaxOp, 128, 1, 0, tl::NamedBarrier<128>>::run", 
        max_x_1[0], ...)
    
    # Exp (unrolled + vectorized)
    for i in T.unroll(2):
        exp_x_1[i*4 : i*4+4] = T.exp2(
            T.Cast("float32x4", x_1[i*4 : i*4+4]) * T.Broadcast(1.44269504, 4) 
            - T.Broadcast(T.Cast("float32", max_x_1[0]) * 1.44269504, 4))
    
    # Local sum (unrolled loop)
    sum_exp_x_1[0] = T.float32(0.0)
    for rv in T.unroll(8):
        sum_exp_x_1[0] = sum_exp_x_1[0] + exp_x_1[rv]
    
    # Cross-thread sum
    sum_exp_x_1[0] = T.call_extern("float32",
        "tl::AllReduce<tl::SumOp, 128, 1, 0, tl::NamedBarrier<128>>::run",
        sum_exp_x_1[0], ...)
    
    # Normalize (unrolled + vectorized)
    for i in T.unroll(2):
        y_1[i*4 : i*4+4] = T.Cast("float16x4", 
            exp_x_1[i*4 : i*4+4] / T.Broadcast(sum_exp_x_1[0], 4))
    
    # Vector store
    Y_1[bx * 1024 + tx * 8 : bx * 1024 + tx * 8 + 8] = y_1[0:8]
```

---

## Pass 45: MergeSharedMemoryAllocations

**Before:**
```python
workspace = T.allocate([128], "float16", "shared.dyn")   # 256 bytes
workspace_1 = T.allocate([128], "float32", "shared.dyn") # 512 bytes
```

**After:**
```python
buf_dyn_shmem = T.allocate([768], "uint8", "shared.dyn")  # Single allocation

# Max reduction uses offset 0
max_x_1[0] = T.call_extern(..., 
    T.tvm_access_ptr(..., buf_dyn_shmem, 0, 128, 2))

# Sum reduction uses offset 256 (after sync)
T.tvm_storage_sync("shared.dyn")
sum_exp_x_1[0] = T.call_extern(...,
    T.tvm_access_ptr(..., buf_dyn_shmem, 64, 128, 2))  # offset=64 words = 256 bytes
```

---

## Pass 50: Final TIR (Before CUDA Codegen)

```python
@T.prim_func(private=True)
def softmax_kernel_kernel(X: T.handle("float16", "global"), Y: T.handle("float16", "global")):
    T.func_attr({
        "target": T.target({"arch": "sm_90", "kind": "cuda"}),
        "tir.is_global_func": True,
        "tl.readonly_param_indices": [0]
    })
    
    bx = T.launch_thread("blockIdx.x", 128)
    
    # Single shared memory allocation
    buf_dyn_shmem = T.allocate([768], "uint8", "shared.dyn")
    
    # Register allocations
    x = T.allocate([8], "float16", "local")
    max_x = T.allocate([1], "float16", "local")
    exp_x = T.allocate([8], "float32", "local")
    sum_exp_x = T.allocate([1], "float32", "local")
    y = T.allocate([8], "float16", "local")
    
    tx = T.launch_thread("threadIdx.x", 128)
    
    # Load
    x_2[0:8] = X_2[bx * 1024 + tx * 8 : bx * 1024 + tx * 8 + 8]
    
    # Local max
    max_x_2[0] = T.float16("-inf")
    for rv in T.unroll(8):
        max_x_2[0] = T.max(max_x_2[0], x_2[rv])
    
    # Cross-thread max
    max_x_2[0] = T.call_extern("float16", 
        "tl::AllReduce<tl::MaxOp, 128, 1, 0, tl::NamedBarrier<128>>::run",
        max_x_2[0], T.tvm_access_ptr(..., buf_dyn_shmem, 0, 128, 2))
    
    # Exp
    for i in T.unroll(2):
        exp_x_2[i*4 : i*4+4] = T.exp2(
            T.Cast("float32x4", x_2[i*4 : i*4+4]) * T.Broadcast(1.44269504, 4)
            - T.Broadcast(T.Cast("float32", max_x_2[0]) * 1.44269504, 4))
    
    # Local sum
    sum_exp_x_2[0] = T.float32(0.0)
    for rv in T.unroll(8):
        sum_exp_x_2[0] = sum_exp_x_2[0] + exp_x_2[rv]
    
    # Barrier before reusing shared memory
    T.tvm_storage_sync("shared.dyn")
    
    # Cross-thread sum
    sum_exp_x_2[0] = T.call_extern("float32",
        "tl::AllReduce<tl::SumOp, 128, 1, 0, tl::NamedBarrier<128>>::run",
        sum_exp_x_2[0], T.tvm_access_ptr(..., buf_dyn_shmem, 64, 128, 2))
    
    # Normalize
    for i in T.unroll(2):
        y_2[i*4 : i*4+4] = T.Cast("float16x4",
            exp_x_2[i*4 : i*4+4] / T.Broadcast(sum_exp_x_2[0], 4))
    
    # Store
    Y_2[bx * 1024 + tx * 8 : bx * 1024 + tx * 8 + 8] = y_2[0:8]
```

---

## Expected CUDA C++ Output

The final TIR translates to approximately:

```cuda
#include <cuda_fp16.h>

template<typename Op, int N, int Dim, int Clear, typename Barrier>
struct AllReduce {
    __device__ static __half run(__half val, __half* workspace);
    __device__ static float run(float val, float* workspace);
};

extern "C" __global__ void softmax_kernel_kernel(
    const __half* __restrict__ X,
    __half* __restrict__ Y
) {
    extern __shared__ char buf_dyn_shmem[];
    
    // Register allocations
    __half x[8];
    __half max_x;
    float exp_x[8];
    float sum_exp_x;
    __half y[8];
    
    int bx = blockIdx.x;
    int tx = threadIdx.x;
    int idx = bx * 1024 + tx * 8;
    
    // Vector load (8 x fp16 = 16 bytes = 4 x int32)
    *((int4*)x) = *((int4*)&X[idx]);
    
    // Local max reduction
    max_x = __float2half(-INFINITY);
    #pragma unroll
    for (int i = 0; i < 8; i++) {
        max_x = __hmax(max_x, x[i]);
    }
    
    // Cross-thread max reduction
    max_x = AllReduce<MaxOp, 128, 1, 0, NamedBarrier<128>>::run(
        max_x, (__half*)buf_dyn_shmem);
    
    // Exp computation (vectorized)
    float scale = 1.44269504f;
    float max_scaled = __half2float(max_x) * scale;
    #pragma unroll
    for (int i = 0; i < 2; i++) {
        float4 tmp;
        tmp.x = exp2f(__half2float(x[i*4+0]) * scale - max_scaled);
        tmp.y = exp2f(__half2float(x[i*4+1]) * scale - max_scaled);
        tmp.z = exp2f(__half2float(x[i*4+2]) * scale - max_scaled);
        tmp.w = exp2f(__half2float(x[i*4+3]) * scale - max_scaled);
        *((float4*)&exp_x[i*4]) = tmp;
    }
    
    // Local sum reduction
    sum_exp_x = 0.0f;
    #pragma unroll
    for (int i = 0; i < 8; i++) {
        sum_exp_x += exp_x[i];
    }
    
    // Barrier before reusing shared memory
    __syncthreads();
    
    // Cross-thread sum reduction
    sum_exp_x = AllReduce<SumOp, 128, 1, 0, NamedBarrier<128>>::run(
        sum_exp_x, (float*)(buf_dyn_shmem + 256));
    
    // Normalize (vectorized)
    #pragma unroll
    for (int i = 0; i < 2; i++) {
        float4 tmp = *((float4*)&exp_x[i*4]);
        tmp.x /= sum_exp_x;
        tmp.y /= sum_exp_x;
        tmp.z /= sum_exp_x;
        tmp.w /= sum_exp_x;
        y[i*4+0] = __float2half(tmp.x);
        y[i*4+1] = __float2half(tmp.y);
        y[i*4+2] = __float2half(tmp.z);
        y[i*4+3] = __float2half(tmp.w);
    }
    
    // Vector store
    *((int4*)&Y[idx]) = *((int4*)y);
}
```

---

## Summary: Pass Pipeline

```
┌────────────────────────────────────────────────────────────────┐
│ Pass 0: Initial                                                 │
│   T.alloc_fragment([1024])  →  scope="local.fragment"          │
│   T.copy(), T.reduce()      →  High-level tile ops             │
│   T.parallel(1024)          →  Parallel loop                   │
└────────────────────────────────┬───────────────────────────────┘
                                 ↓
┌────────────────────────────────────────────────────────────────┐
│ Pass 8: LayoutInference                                         │
│   + layout_map annotations linking buffers to threads          │
│   + parallel_loop_layout annotations                           │
└────────────────────────────────┬───────────────────────────────┘
                                 ↓
┌────────────────────────────────────────────────────────────────┐
│ Pass 9: LowerTileOp ★ KEY TRANSFORMATION                        │
│   (1024,) → (8,)           Buffer per-thread sizing            │
│   T.copy → vectorized loop  Explicit thread indexing           │
│   T.reduce → local + AllReduce                                 │
│   T.parallel → unroll + vectorize                              │
│   + shared.dyn workspace allocations                           │
└────────────────────────────────┬───────────────────────────────┘
                                 ↓
┌────────────────────────────────────────────────────────────────┐
│ Pass 29: VectorizeLoop                                          │
│   x[i*4:i*4+4]             →  float32x4 vector type            │
│   scalar * vec             →  T.Broadcast(scalar, 4)           │
└────────────────────────────────┬───────────────────────────────┘
                                 ↓
┌────────────────────────────────────────────────────────────────┐
│ Pass 32: UnrollLoop ★ REGISTER FUSION                           │
│   T.unroll(8) fully expanded                                   │
│   All intermediates in scope="local" (registers)               │
└────────────────────────────────┬───────────────────────────────┘
                                 ↓
┌────────────────────────────────────────────────────────────────┐
│ Pass 45: MergeSharedMemoryAllocations                           │
│   workspace + workspace_1  →  buf_dyn_shmem[768]               │
│   + offset addressing for different uses                       │
└────────────────────────────────┬───────────────────────────────┘
                                 ↓
┌────────────────────────────────────────────────────────────────┐
│ Pass 50: Final TIR                                              │
│   + T.tvm_storage_sync("shared.dyn") barriers                  │
│   Ready for CUDA C++ codegen                                   │
└────────────────────────────────┬───────────────────────────────┘
                                 ↓
┌────────────────────────────────────────────────────────────────┐
│ CUDA C++ Code                                                   │
│   __half x[8], exp_x[8], y[8]  →  Registers                    │
│   extern __shared__ char[]     →  Shared memory                │
│   #pragma unroll               →  Loop unrolling               │
│   int4 loads/stores            →  Vectorized memory access     │
└────────────────────────────────────────────────────────────────┘
```

---

## Memory Allocation Summary

| Variable | Pass 0 Size | Pass 9+ Size | Storage | Purpose |
|----------|-------------|--------------|---------|---------|
| `x` | 1024 × fp16 | 8 × fp16 | Register | Input fragment |
| `max_x` | 1 × fp16 | 1 × fp16 | Register | Local max |
| `exp_x` | 1024 × fp32 | 8 × fp32 | Register | Intermediate (fused!) |
| `sum_exp_x` | 1 × fp32 | 1 × fp32 | Register | Local sum |
| `y` | 1024 × fp16 | 8 × fp16 | Register | Output fragment |
| `workspace` | - | 128 × fp16 | Shared | Max reduction scratch |
| `workspace_1` | - | 128 × fp32 | Shared | Sum reduction scratch |
| `buf_dyn_shmem` | - | 768 bytes | Shared | Merged allocation |

**Per-thread register usage:** 8+1+8+1+8 = 26 scalars ≈ 70 bytes ≈ 18 registers
