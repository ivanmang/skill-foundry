# PyPTO vs Triton vs CUDA Tile IR (cuTile): Memory Allocation & Pipeline Scheduling Comparison

This document analyzes the fundamental design differences between PyPTO, Triton, and NVIDIA's CUDA Tile IR / cuTile Python, focusing on memory allocation control, buffer reuse, and pipeline scheduling at the IR/DSL level.

**Note:** This comparison focuses on **Tile IR / cuTile** (NVIDIA's tile-level abstraction, released CUDA 13.1+), not CuTe (the lower-level C++ template library).

---

## Executive Summary

| Aspect | **PyPTO (Current)** | **Triton (Gluon)** | **CUDA Tile IR / cuTile** |
|--------|---------------------|-------------------|---------------------------|
| Memory Allocation | **Implicit** (compiler-decided) | **Explicit** (`allocate_shared_memory`) | **Implicit** (compiler-decided) |
| Buffer Reuse | **Compiler-only** (Pass 11) | **User-controlled** (same descriptor) | **Compiler-only** (tileiras) |
| Pipeline Schedule | **Implicit** (InsertSync pass) | **Explicit** (mbarrier, async_copy) | **Hints** (`latency=1..10`) |
| Memory Space | TileType carries MemRef | Layout encodes space | **Hidden** (no user control) |
| Abstraction Level | High (tensor→tile automatic) | Medium (block program) | High (tile-centric) |
| Target Hardware | Ascend NPU | NVIDIA GPU (SM80+) | NVIDIA GPU (SM100+/Blackwell) |

**Key Finding:** CUDA Tile IR and PyPTO share similar design philosophy (implicit allocation, compiler-driven optimization), but Tile IR provides **latency hints** for pipeline tuning while PyPTO currently doesn't.

---

## 1. Memory Allocation Model

### 1.1 PyPTO: Implicit Allocation via Compiler Passes

**Current State:** Users write tensor operations; compiler decides allocation.

```python
# User writes (frontend):
qi = pl.tensor.slice(query, [b_idx * 16, 0], [16, 128])
sij = pl.tensor.matmul(qi, kj, b_trans=True)

# After Pass 10 (InitMemRef), compiler adds:
qi_0: pl.Tensor[[16, 128], pl.BFLOAT16, pl.MemRef(
    pl.MemorySpace.DDR,  # Memory space (compiler-decided)
    -1,                   # Offset (compiler-decided in Pass 13)
    4096,                 # Size (computed)
    12                    # Buffer ID (compiler-decided)
)]
```

**What's Missing in DSL:**
1. No `pl.alloc(shape, space=UB)` for user-controlled allocation
2. No `pl.reuse(buf1, buf2)` for explicit buffer sharing
3. No `pl.pipeline_stage(N)` for explicit pipelining depth

**IR Capability vs DSL Exposure:**

| Feature | IR Has It? | DSL Exposes It? |
|---------|-----------|-----------------|
| MemRef annotations | ✅ Yes | ❌ No |
| Memory space enum | ✅ Yes (DDR, UB, L0A/B/C, Acc, Vec) | ⚠️ Partial (tile ops only) |
| Buffer IDs | ✅ Yes | ❌ No |
| Reuse hints | ❌ No (Pass 11 does analysis) | ❌ No |

### 1.2 Triton Gluon: Explicit Shared Memory Allocation

**Triton's experimental Gluon API** exposes explicit control:

```python
import triton.experimental.gluon.language as ttgl

# Explicit shared memory allocation with layout
smem_a = ttgl.allocate_shared_memory(
    element_ty=ttgl.bfloat16,
    shape=[BLK_M, BLK_K],
    layout=SharedLayout(swizzle=Swizzle(128, 3, 4)),
    value=None  # or initial tensor for implicit copy
)

# Explicit store/load with layout conversion
smem_a.store(reg_tile)           # Register → Shared
reg_tile = smem_a.load(layout)   # Shared → Register

# Explicit barrier for async operations
bar = ttgl.allocate_shared_memory(ttgl.int64, [1], MBarrierLayout())
mbarrier.init(bar, count)
async_copy(smem_a, gmem_ptr, bar)
mbarrier.wait(bar)
```

**Key Design Choices:**
1. `shared_memory_descriptor` is a first-class type
2. Layout is part of the type (`SharedLayout` with swizzle params)
3. Async operations use explicit barriers (`mbarrier`)
4. Buffer reuse = reuse the same descriptor

### 1.3 CUDA Tile IR / cuTile Python: Implicit with Hints

**CUDA Tile IR** (released CUDA 13.1, Dec 2025) provides a tile-level abstraction similar to PyPTO:

```python
import cuda.tile as ct

@ct.kernel
def rms_norm_kernel(x, w, out, N: ct.Constant[int], TILE_SIZE: ct.Constant[int]):
    row = ct.bid(0)
    
    # Load with latency hint (1-10, compiler uses for scheduling)
    xj = ct.load(
        x, index=(row, 0), shape=(1, TILE_SIZE),
        latency=1,        # Low DRAM traffic hint
        allow_tma=False,  # Disable Tensor Memory Accelerator
        padding_mode=ct.PaddingMode.ZERO
    )
    
    # Compute (compiler handles register allocation)
    rms = ct.rsqrt(ct.sum(xj * xj) / N + eps)
    
    # Store with latency hint
    ct.store(out, index=(row, 0), tile=yj, latency=3)
```

**Key Design Choices:**
1. **No explicit shared memory allocation** — compiler decides
2. **No explicit barriers** — compiler inserts synchronization
3. **Latency hints** (`latency=1..10`) guide pipeline scheduling
4. **`allow_tma=False`** can disable TMA for manual control
5. **Token-based ordering** in IR for memory operations

**CUDA Tile IR (MLIR-based):**
```mlir
// Token-ordered memory operations
%tile0, %res_token0 = load_view_tko weak %view[%c0, %c0]
    : partition_view<...> -> tile<64x64xf32>, token

// Explicit token join for ordering
%joined = join_tokens %token0, %token1 : token

// Memory ordering semantics (weak/relaxed/etc.)
%result, %token = atomic_rmw_tko relaxed device %ptrs, addf, %vals token=%token0
```

**vs PyPTO:**
| Feature | CUDA Tile IR | PyPTO |
|---------|--------------|-------|
| Latency hints | ✅ `latency=1..10` | ❌ None |
| Memory space control | ❌ Hidden | ⚠️ IR has MemRef, DSL doesn't expose |
| Token ordering | ✅ `token=` kwarg | ❌ Implicit |
| TMA control | ✅ `allow_tma=` | N/A (Ascend has MTE) |

---

**(Keeping CuTe section for reference as lower-level alternative)**

### 1.4 CuTe: Raw Control via C++ Templates (Reference)

**CuTe** provides the lowest-level control:

```cpp
// Explicit shared memory with static size
__shared__ TA smemA[cosize_v<ASmemLayout>];
__shared__ TB smemB[cosize_v<BSmemLayout>];

// Wrap raw pointer with layout
Tensor sA = make_tensor(make_smem_ptr(smemA), sA_layout);
Tensor sB = make_tensor(make_smem_ptr(smemB), sB_layout);

// Explicit partitioning per thread
ThrCopy thr_copy_a = copy_a.get_slice(threadIdx.x);
Tensor tAsA = thr_copy_a.partition_D(sA);  // Thread's view of shared mem

// Register allocation is implicit (compiler)
Tensor tCrC = thr_mma.make_fragment_C(tCgC);  // Allocates registers
```

**Key Design Choices:**
1. `__shared__` keyword = user controls allocation
2. Layout is a separate concept from storage
3. Partitioning is explicit (user decides thread mapping)
4. Buffer reuse = reuse raw pointer / union

---

## 2. Pipeline Scheduling Model

### 2.1 PyPTO: Implicit via TPUSH/TPOP + InsertSync

**After Pass 08 (ExpandMixedKernel):**

```python
# AIC function (Cube unit)
def paged_attention_incore_0_aic(...):
    # Implicit sync: TPOP waits for TPUSH
    qi_aic_0 = pl.comm.tpop_from_aiv(slot=0)
    qi_aic_1 = pl.comm.tpop_from_aiv(slot=1)
    
    # Tile assembly (implicit barrier between pops)
    qi = pl.tile.assemble(qi_aic_0, qi_aic_1)
    
    # MatMul on Cube unit
    sij = pl.tile.matmul(qi, kj_transposed)
    
    # Push result back (implicit barrier before next iteration)
    pl.comm.tpush_to_aiv(sij_0, slot=0)
    pl.comm.tpush_to_aiv(sij_1, slot=1)
```

**Sync Insertion (Pass 12):**
- Compiler analyzes data dependencies
- Inserts `set_flag`/`wait_flag` between pipeline stages
- User has NO control over pipeline depth or staging

**What's Missing:**
```python
# Hypothetical user-controlled pipelining (NOT in PyPTO):
with pl.pipeline(stages=3):
    for k in pl.range(0, K, BLK_K):
        with pl.stage(0):
            load_async(smem_a[k], gmem_a[k])
        with pl.stage(1):
            compute(smem_a[k-1], smem_b[k-1])
        with pl.stage(2):
            store(gmem_c[k-2], reg_c[k-2])
```

### 2.2 Triton Gluon: Explicit Async + Barriers

```python
# Hopper-style TMA with explicit barriers
@triton.gluon.jit
def matmul_kernel(a_ptr, b_ptr, c_ptr, ...):
    # Double buffering with explicit barriers
    bar_a = [ttgl.allocate_shared_memory(ttgl.int64, [1], MBarrierLayout()) 
             for _ in range(2)]
    smem_a = [ttgl.allocate_shared_memory(dtype, [BLK_M, BLK_K], layout)
              for _ in range(2)]
    
    # Prefetch first tile
    mbarrier.init(bar_a[0], 1)
    async_copy(smem_a[0], a_ptr, bar_a[0])
    
    for k in range(num_k_tiles):
        curr = k % 2
        next = (k + 1) % 2
        
        # Wait for current tile
        mbarrier.wait(bar_a[curr])
        
        # Prefetch next tile (overlapped with compute)
        if k + 1 < num_k_tiles:
            mbarrier.init(bar_a[next], 1)
            async_copy(smem_a[next], a_ptr + offset, bar_a[next])
        
        # Compute with current tile
        tl.dot(smem_a[curr].load(layout), ...)
```

**Key Features:**
1. `async_copy` + `mbarrier` = explicit async memory transfers
2. Double/multi-buffering is user-controlled
3. Pipeline depth = number of smem buffers allocated

### 2.3 CUDA Tile IR: Latency Hints + Token Ordering

**cuTile Python** uses hints rather than explicit pipeline control:

```python
@ct.kernel
def gemm_kernel(A, B, C, TILE_M: ct.Constant[int], TILE_K: ct.Constant[int]):
    bid_m, bid_n = ct.bid(0), ct.bid(1)
    acc = ct.full((TILE_M, TILE_N), 0.0, dtype=np.float32)
    
    for k in range(0, K // TILE_K):
        # Latency hint tells compiler about expected DRAM traffic
        # Higher values (10) = more compute to hide latency
        a_tile = ct.load(A, index=(bid_m, k), shape=(TILE_M, TILE_K),
                         latency=10)  # Heavy traffic hint
        b_tile = ct.load(B, index=(k, bid_n), shape=(TILE_K, TILE_N),
                         latency=10)
        
        # Compiler schedules async prefetch based on latency hints
        acc = ct.dot(a_tile, b_tile, acc)
    
    ct.store(C, index=(bid_m, bid_n), tile=acc, latency=3)
```

**CUDA Tile IR Token System:**
```mlir
// Token-ordered loads (compiler can reorder within token constraints)
%a, %tok_a = load_view_tko weak %view_a[%i, %k] : ... -> tile<64x64xf32>, token
%b, %tok_b = load_view_tko weak %view_b[%k, %j] : ... -> tile<64x64xf32>, token

// Join tokens to create ordering constraint
%tok_ab = join_tokens %tok_a, %tok_b : token

// Compute must wait for both loads
%c = mma %a, %b, %acc : ... -> tile<64x64xf32>

// Store with token dependency
store_view_tko weak %view_c[%i, %j], %c token=%tok_ab
```

**Key Design:**
1. **No explicit barriers** — tokens create implicit dependencies
2. **Latency hints** (1-10) guide compiler scheduling
3. **`tileiras` compiler** handles actual pipeline optimization
4. **User controls**: tile shapes, data flow, latency expectations
5. **Compiler controls**: thread mapping, memory placement, sync insertion

**Comparison:**
| Aspect | PyPTO | CUDA Tile IR |
|--------|-------|--------------|
| Pipeline hints | ❌ None | ✅ `latency=1..10` |
| Ordering control | Implicit (SSA) | Semi-explicit (tokens) |
| Buffer staging | Compiler-only | Compiler with hints |

### 2.4 CuTe: Manual Pipeline via cp.async + syncthreads (Reference)

```cpp
// Pipelined mainloop (simplified from sgemm_sm70.cu)
constexpr int K_PIPE_MAX = 2;  // User chooses depth

for (int k_tile = 0; k_tile < k_tile_count; ++k_tile) {
    int k_pipe = k_tile % K_PIPE_MAX;
    
    // Issue async copies for next iteration
    copy(copy_a, tAgA(_,_,_,k_tile+1), tAsA(_,_,_,(k_tile+1) % K_PIPE_MAX));
    cp_async_fence();
    
    // Wait for current iteration's data
    cp_async_wait<K_PIPE_MAX-1>();
    __syncthreads();
    
    // Compute with current data
    gemm(mma, tCrC, tCsA(_,_,_,k_pipe), tCsB(_,_,_,k_pipe), tCrC);
}
```

**Key Features:**
1. `cp_async_fence()` / `cp_async_wait<N>()` = explicit async fence
2. Pipeline depth is a template parameter
3. User manages buffer rotation (`k_tile % K_PIPE_MAX`)

---

## 3. Proposal: Extending PyPTO IR for User-Controlled Memory

### 3.1 Current IR Capability Gap

The PTO-IR already has `MemRef` with these fields:
```python
class MemRef:
    memory_space: MemorySpace  # DDR, UB, L0A, L0B, L0C, Acc, Vec
    offset: int                 # Address offset
    size: int                   # Allocation size
    buffer_id: int              # For grouping/reuse
```

**But no DSL primitives expose them.**

### 3.2 Proposed DSL Extensions

```python
# === Memory Allocation ===
# Option A: Explicit alloc (like Triton Gluon)
buf_a = pl.alloc(shape=[BLK_M, BLK_K], dtype=pl.BF16, space=pl.UB)
buf_b = pl.alloc(shape=[BLK_N, BLK_K], dtype=pl.BF16, space=pl.UB)

# Option B: Annotated tensor (like MLIR memref)
buf_a = pl.tensor.create([BLK_M, BLK_K], dtype=pl.BF16, 
                          memref=pl.MemRef(space=pl.UB, buffer_id=0))

# === Buffer Reuse ===
# Option A: Explicit reuse directive
pl.reuse(buf_a, buf_c)  # buf_c reuses buf_a's storage after buf_a's last use

# Option B: Same buffer_id implies reuse
buf_c = pl.tensor.create([BLK_M, BLK_N], dtype=pl.BF16,
                          memref=pl.MemRef(space=pl.UB, buffer_id=0))  # Same as buf_a

# === Pipeline Control ===
# Option A: Explicit pipeline scope
with pl.pipeline(depth=3, space=pl.UB):
    for k in pl.range(0, K, BLK_K):
        with pl.stage(0, "load"):
            a_tile = pl.tile.load(A, [0, k], [BLK_M, BLK_K])
        with pl.stage(1, "compute"):
            c_tile = pl.tile.matmul(a_prev, b_prev)
        with pl.stage(2, "store"):
            pl.tile.store(c_prev, C, [0, 0])

# Option B: Async primitives (like Triton)
barrier = pl.barrier.create()
pl.async_copy(smem_a, gmem_ptr, barrier)
pl.barrier.wait(barrier)
```

### 3.3 IR Changes Required

| Change | Effort | Description |
|--------|--------|-------------|
| Expose `MemRef` in DSL | Low | Add kwargs to `tensor.create` / `tile.create` |
| Add `pl.alloc` primitive | Medium | New IR op: `AllocOp` with space/size |
| Add `pl.reuse` directive | Medium | New IR op: `ReuseHintOp` (compiler can override) |
| Add `pl.pipeline` scope | High | New IR region: `PipelineRegion` with stages |
| Add `pl.barrier` primitives | High | New ops: `BarrierCreateOp`, `BarrierWaitOp` |

### 3.4 Benefits vs Current Design

| Approach | Ease of Use | Performance Control | Portability |
|----------|-------------|---------------------|-------------|
| **Current (implicit)** | ✅✅ | ❌ | ✅✅ |
| **Explicit alloc only** | ✅ | ⚠️ Partial | ✅ |
| **Full pipeline control** | ⚠️ Learning curve | ✅✅ | ⚠️ HW-specific |

---

## 4. Comparison Summary

### 4.1 Design Philosophy

| Framework | Philosophy | Memory Model |
|-----------|-----------|--------------|
| **PyPTO** | "Write tensor ops, compiler handles the rest" | Implicit allocation, compiler-driven reuse |
| **CUDA Tile IR** | "Write tile ops with hints, compiler optimizes" | Implicit allocation, latency hints |
| **Triton Gluon** | "Block-level programming, explicit when needed" | Explicit allocation, explicit barriers |
| **CuTe** | "Expert control, maximum performance" | Manual allocation, manual sync |

### 4.2 CUDA Tile IR vs PyPTO: Closest Comparison

Both CUDA Tile IR and PyPTO share the **"tile-centric implicit"** design:

| Aspect | CUDA Tile IR | PyPTO | Gap Analysis |
|--------|--------------|-------|--------------|
| **Tile abstraction** | `ct.load/store` | `pl.tile.load/store` | ✅ Similar |
| **Memory space** | Hidden | MemRef in IR, not DSL | PyPTO has it but doesn't expose |
| **Latency hints** | `latency=1..10` | ❌ None | **PyPTO should add** |
| **Token ordering** | `token=` kwarg | SSA implicit | PyPTO is simpler but less flexible |
| **TMA/MTE control** | `allow_tma=` | ❌ None | **PyPTO should add `allow_mte=`** |
| **Compiler target** | tileiras → SASS | PyPTO → PTOAS | Different backends |

### 4.3 Key Lessons from CUDA Tile IR for PyPTO

1. **Latency hints work well** — cuTile's `latency=1..10` gives users pipeline control without exposing complexity
2. **Token ordering is optional** — cuTile defaults to implicit ordering, tokens are opt-in
3. **Hardware escape hatches** — `allow_tma=False` lets experts tune specific ops

### 4.4 Why PyPTO Chose Implicit Control

From `design_goal.md`:
> "define all tensor functions as opaque functions (without specifying the boundary between orchestration and incore function)"

**Goals:**
1. Portability across Ascend generations (Atlas 200/300/800, NPU)
2. Lower barrier to entry (ML researchers, not CUDA experts)
3. Compiler can optimize for target hardware

**Trade-off:** Expert users can't squeeze maximum performance.

### 4.5 When Each Approach Wins

| Use Case | Best Choice |
|----------|-------------|
| Quick prototyping | PyPTO / cuTile (high abstraction) |
| Attention variants (FA2/3) | Triton Gluon (explicit pipeline) |
| Maximum throughput GEMM | CuTe (full control) |
| Multi-hardware deployment | PyPTO (portable IR) |
| Blackwell optimization | CUDA Tile IR (SM100+) |

---

## 5. Recommendations for PyPTO Evolution

### 5.1 Short-term: Follow CUDA Tile IR's Lead (Low Effort)

1. **Add `latency` hint (like cuTile):**
   ```python
   # cuTile style:
   xj = ct.load(x, index=(row, j), shape=(1, TILE_SIZE), latency=10)
   
   # Proposed PyPTO:
   xj = pl.tile.load(x, offsets, shapes, latency=10)  # 1-10 scale
   ```

2. **Add `allow_mte` kwarg (like cuTile's `allow_tma`):**
   ```python
   # Disable MTE (Memory Transfer Engine) for specific ops
   xj = pl.tile.load(x, offsets, shapes, allow_mte=False)
   ```

3. **Expose `target_memory` kwarg in more ops:**
   ```python
   t = pl.tensor.create(..., target_memory=pl.UB)
   ```

### 5.2 Medium-term: Add Buffer Hints (Moderate Effort)

4. **Add `buffer_id` kwarg for reuse hints:**
   ```python
   buf_a = pl.tensor.create([M, K], buffer_id=0)
   buf_b = pl.tensor.create([M, K], buffer_id=0)  # Hint: reuse buf_a
   ```

5. **Add `pl.async_load` with implicit barrier:**
   ```python
   future = pl.async_load(tensor, offsets, shapes)
   # ... other work ...
   tile = pl.await(future)  # Blocks until load completes
   ```

### 5.3 Long-term: Optional Explicit Control (High Effort, Optional)

6. **Token-based ordering (like CUDA Tile IR):**
   ```python
   a, tok_a = pl.tile.load_with_token(A, offsets, shapes)
   b, tok_b = pl.tile.load_with_token(B, offsets, shapes)
   tok_ab = pl.join_tokens(tok_a, tok_b)
   c = pl.tile.matmul(a, b, token=tok_ab)
   ```

7. **Full pipeline control (optional, expert-only):**
   ```python
   with pl.pipelined_for(0, K, BLK_K, stages=3) as k:
       with pl.stage[0]: load()
       with pl.stage[1]: compute()
       with pl.stage[2]: store()
   ```

---

## 6. Updated IR Changes Required

| Change | Effort | CUDA Tile IR Has It? | Priority |
|--------|--------|---------------------|----------|
| Add `latency` hint | Low | ✅ Yes | **High** |
| Add `allow_mte` kwarg | Low | ✅ Yes (`allow_tma`) | **High** |
| Expose `target_memory` | Low | ❌ Hidden | Medium |
| Add `buffer_id` hint | Medium | ❌ No | Medium |
| Token ordering | High | ✅ Yes | Low |
| Pipeline regions | High | ❌ No | Low |

---

## 7. Conclusion

### Key Insight: CUDA Tile IR Validates PyPTO's Approach

CUDA Tile IR (CUDA 13.1+) proves that **implicit allocation + hint-based scheduling** is a viable design for high-performance tile compilers. Both PyPTO and CUDA Tile IR chose similar philosophies:

- **Implicit memory allocation** — compiler handles placement
- **Implicit synchronization** — compiler inserts barriers
- **High-level tile abstractions** — `ct.load/store` ≈ `pl.tile.load/store`

### What PyPTO Should Adopt from CUDA Tile IR

| Feature | Benefit | Implementation Effort |
|---------|---------|----------------------|
| `latency=1..10` hint | Pipeline scheduling guidance | Low (add kwarg) |
| `allow_mte=False` | Disable MTE for specific ops | Low (add kwarg) |
| Token ordering (optional) | Fine-grained dependency control | Medium |

### What PyPTO Has That CUDA Tile IR Doesn't

| Feature | PyPTO Advantage |
|---------|-----------------|
| **MemRef in IR** | Already tracks memory space, buffer_id — just needs DSL exposure |
| **Multi-core split (AIC/AIV)** | Explicit Cube/Vector separation via TPUSH/TPOP |
| **Ascend portability** | Works across Atlas 200/300/800 series |

### Recommended Path Forward

1. **Short-term**: Add `latency` and `allow_mte` hints (follow CUDA Tile IR)
2. **Medium-term**: Expose `MemRef` fields in DSL for buffer control
3. **Long-term (optional)**: Token ordering for expert users

This approach maintains PyPTO's ease-of-use while giving experts the same level of control that CUDA Tile IR provides.

---

## References

1. [CUDA Tile IR Documentation](https://docs.nvidia.com/cuda/tile-ir/latest/)
2. [cuTile Python](https://github.com/NVIDIA/cutile-python)
3. [CUDA Tile GitHub](https://github.com/NVIDIA/cuda-tile)
4. [Triton Gluon API](https://github.com/triton-lang/triton/tree/main/python/triton/experimental/gluon)
5. [CuTe Tutorial](https://github.com/NVIDIA/cutlass/tree/main/examples/cute/tutorial)
6. [PyPTO Frontend Coding Style](https://github.com/hengliao1972/pypto-lib/blob/main/pypto-frontend-coding-style.md)
7. [NVIDIA Blog: Focus on Your Algorithm—CUDA Tile Handles the Hardware](https://developer.nvidia.com/blog/focus-on-your-algorithm-nvidia-cuda-tile-handles-the-hardware/)
