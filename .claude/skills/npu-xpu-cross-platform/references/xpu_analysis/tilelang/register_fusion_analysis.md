# TileLang Register Fusion Analysis

This document analyzes how TileLang achieves **register fusion** for inner loops through its compilation passes.

## What is Register Fusion?

Register fusion means keeping intermediate values in registers throughout the compute loop instead of spilling to shared memory or global memory. This is critical for:

1. **Reducing memory traffic** — Intermediate tensors stay in registers
2. **Enabling instruction-level parallelism** — Independent register ops can overlap
3. **Avoiding synchronization** — No barriers needed between fused ops

## Key Passes for Register Fusion

### 1. LowerTileOp (Pass 009)

**Before:**
```python
x = T.alloc_fragment([1024], T.float16)  # Logical: 1024 elements
```

**After:**
```python
x = T.Buffer((8,), "float16", scope="local")  # Physical: 8 elements per thread
# 1024 / 128 threads = 8 elements each
```

**Key insight:** Fragment → local buffer conversion. The `scope="local"` means these will become registers in CUDA.

---

### 2. VectorizeLoop (Pass 029)

**Before:**
```python
for j in T.Parallel(1024):
    exp_x[j] = T.exp2(...)
```

**After:**
```python
for i in T.unroll(2):
    for vec in T.vectorized(4):
        exp_x[i * 4 + vec] = T.exp2(...)
```

**Key insight:** Parallel loops → unrolled + vectorized. This enables:
- 4-wide vector operations (`float32x4`)
- Unrolled outer loop for instruction-level parallelism

---

### 3. UnrollLoop (Pass 032) — THE KEY PASS

This is where register fusion happens:

```python
# Allocations (all in registers!)
x = T.allocate([8], "float16", "local")
max_x = T.allocate([1], "float16", "local")
exp_x = T.allocate([8], "float32", "local")
sum_exp_x = T.allocate([1], "float32", "local")
y = T.allocate([8], "float16", "local")

# Load (8-wide vector load into registers)
x_1[0:8] = X_1[bx * 1024 + tx * 8 : bx * 1024 + tx * 8 + 8]

# Reduce max (fully unrolled in registers)
max_x_1[0] = T.float16("-inf")
for rv in T.unroll(8):  # ← FULLY UNROLLED
    max_x_1[0] = T.max(max_x_1[0], x_1[rv])

# Cross-thread reduction (only sync point!)
max_x_1[0] = T.call_extern("tl::AllReduce<tl::MaxOp, 128>", ...)

# Exp computation (vectorized, stays in registers)
for i in T.unroll(2):  # ← UNROLLED
    exp_x_1[i*4 : i*4+4] = T.exp2(
        T.Cast("float32x4", x_1[i*4 : i*4+4]) * T.Broadcast(scale, 4) 
        - T.Broadcast(max_x_1[0] * scale, 4)
    )

# Sum reduction (fully unrolled in registers)
sum_exp_x_1[0] = T.float32(0.0)
for rv in T.unroll(8):  # ← FULLY UNROLLED
    sum_exp_x_1[0] = sum_exp_x_1[0] + exp_x_1[rv]

# Cross-thread reduction
sum_exp_x_1[0] = T.call_extern("tl::AllReduce<tl::SumOp, 128>", ...)

# Normalize (vectorized, stays in registers)
for i in T.unroll(2):  # ← UNROLLED
    y_1[i*4 : i*4+4] = T.Cast("float16x4", 
        exp_x_1[i*4 : i*4+4] / T.Broadcast(sum_exp_x_1[0], 4)
    )

# Store (8-wide vector store)
Y_1[bx * 1024 + tx * 8 : bx * 1024 + tx * 8 + 8] = y_1[0:8]
```

**Register Fusion Achieved:**
- `x`, `exp_x`, `y` all stay in registers
- No shared memory for intermediates
- Only shared memory for cross-thread reductions

---

### 4. MergeSharedMemoryAllocations (Pass 045)

**Before:**
```python
workspace = T.allocate([128], "float16", "shared.dyn")   # For max reduction
workspace_1 = T.allocate([128], "float32", "shared.dyn") # For sum reduction
```

**After:**
```python
buf_dyn_shmem = T.allocate([768], "uint8", "shared.dyn")  # Single shared buffer
# max uses bytes 0-255, sum uses bytes 256-767
```

**Key insight:** Multiple shared memory allocations merged into one, with offset addressing.

---

## Final Inner Loop Structure

The generated CUDA kernel has this structure:

```cuda
__global__ void softmax_kernel(half* X, half* Y) {
    // Per-thread registers
    half x[8];           // Input fragment
    half max_x;          // Local max
    float exp_x[8];      // Exp values
    float sum_exp_x;     // Local sum
    half y[8];           // Output fragment
    
    // Single shared memory allocation for reductions
    extern __shared__ char shmem[];
    
    int idx = blockIdx.x * 1024 + threadIdx.x * 8;
    
    // Load (vectorized)
    *((float4*)x) = *((float4*)&X[idx]);
    *((float4*)(x+4)) = *((float4*)&X[idx+4]);
    
    // Local max (unrolled, all in registers)
    max_x = -INFINITY;
    #pragma unroll
    for (int i = 0; i < 8; i++) max_x = fmaxf(max_x, x[i]);
    
    // Cross-thread max (only sync point 1)
    max_x = AllReduce<MaxOp, 128>::run(max_x, shmem);
    
    // Exp (vectorized, stays in registers)
    #pragma unroll
    for (int i = 0; i < 2; i++) {
        float4 tmp = __half42float4(*((half4*)(x + i*4)));
        tmp = exp2f(tmp * scale - max_x * scale);
        *((float4*)(exp_x + i*4)) = tmp;
    }
    
    // Local sum (unrolled, all in registers)
    sum_exp_x = 0;
    #pragma unroll
    for (int i = 0; i < 8; i++) sum_exp_x += exp_x[i];
    
    // Cross-thread sum (only sync point 2)
    sum_exp_x = AllReduce<SumOp, 128>::run(sum_exp_x, shmem + 256);
    
    // Normalize (vectorized, stays in registers)
    #pragma unroll
    for (int i = 0; i < 2; i++) {
        float4 tmp = *((float4*)(exp_x + i*4)) / sum_exp_x;
        *((half4*)(y + i*4)) = __float42half4(tmp);
    }
    
    // Store (vectorized)
    *((float4*)&Y[idx]) = *((float4*)y);
    *((float4*)&Y[idx+4]) = *((float4*)(y+4));
}
```

---

## Memory Hierarchy Usage

| Buffer | Size per Thread | Storage | Why? |
|--------|----------------|---------|------|
| `x` | 8 × fp16 = 16B | Registers | Input fragment |
| `max_x` | 1 × fp16 = 2B | Register | Scalar accumulator |
| `exp_x` | 8 × fp32 = 32B | Registers | Intermediate (fused!) |
| `sum_exp_x` | 1 × fp32 = 4B | Register | Scalar accumulator |
| `y` | 8 × fp16 = 16B | Registers | Output fragment |
| `shmem` | 768B / block | Shared | Cross-thread reductions only |

**Total registers per thread:** ~70 bytes = ~18 registers (well within limit)

---

## Why This Works for NPU Design

The TileLang pass sequence demonstrates the key transformations needed for tile-based NPU compilers:

1. **Fragment → Per-element allocation**: Logical tiles → physical per-lane buffers
2. **Parallel → Unroll + Vectorize**: Enable register allocation for intermediates
3. **Staged reduction**: Local (register) → cross-lane (shared/sync)
4. **Memory merging**: Minimize shared memory footprint

**For NPU (A2A3/CANN):**
- `scope="local"` → VF/UB allocation
- `scope="shared"` → L1/GM allocation
- `T.unroll` → VLIW inner loop with register locality
- `AllReduce` → VSET/VWAIT synchronization points

---

## Files

Pass dumps in `passes/` directory:
- `009_LowerTileOp.txt` - Fragment → per-thread buffers
- `026_FlattenBuffer.txt` - Prepare for register allocation
- `029_VectorizeLoop.txt` - Parallel → vectorized
- `030_StorageRewrite.txt` - Storage assignment
- `032_UnrollLoop.txt` - **Key pass: register fusion**
- `040_LowerThreadAllreduce.txt` - Warp shuffle intrinsics
- `045_MergeSharedMemoryAllocations.txt` - Shared memory merging
- `final_tir.txt` - Final IR before CUDA codegen
