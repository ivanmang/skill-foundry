# Dynamic Shapes, Schedules, and Runtime Adaptation

Representing and compiling dynamic behavior in tile-based AI compilers.

---

## 1. Three Kinds of Dynamism

| Type | Example | When Resolved | Challenge |
|------|---------|---------------|-----------|
| **Dynamic Shape** | Variable seq_len, batch_size | Runtime (input) | Buffer allocation, tiling |
| **Dynamic Schedule** | FA4 tile-selection, MoE routing | Runtime (data-dependent) | Control flow in kernel |
| **Dynamic Precision** | FP8 scaling, outlier handling | Runtime (value-dependent) | Per-tile decisions |

---

## 2. Dynamic Shapes

### 2.1 The Problem

```python
# Shape unknown at compile time
def attention(Q, K, V):  # Q: [batch, heads, seq_len, head_dim]
    # seq_len varies per input!
    return softmax(Q @ K.T / sqrt(d)) @ V
```

**Compile-time issues:**
- Can't unroll loops with symbolic bounds
- Can't allocate fixed-size buffers
- Can't generate specialized tile schedules

### 2.2 IR Representation

**MLIR with symbolic shapes:**
```mlir
func.func @attention(%Q: tensor<?x?x?x64xf16>,   // ? = dynamic
                      %K: tensor<?x?x?x64xf16>,
                      %V: tensor<?x?x?x64xf16>) 
    -> tensor<?x?x?x64xf16> {
  
  // Extract dynamic dims
  %batch = tensor.dim %Q, %c0 : tensor<?x?x?x64xf16>
  %heads = tensor.dim %Q, %c1 : tensor<?x?x?x64xf16>
  %seq_len = tensor.dim %Q, %c2 : tensor<?x?x?x64xf16>
  
  // Tile with dynamic bounds
  scf.for %i = %c0 to %seq_len step %tile_m {
    // Guard for partial tile
    %actual_m = arith.minsi %tile_m, arith.subi %seq_len, %i
    ...
  }
}
```

**Triton with constexpr + masking:**
```python
@triton.jit
def kernel(Q, K, V, seq_len,
           BLOCK_M: tl.constexpr,  # Tile size is STATIC
           BLOCK_N: tl.constexpr):
    
    pid = tl.program_id(0)
    offs_m = pid * BLOCK_M + tl.arange(0, BLOCK_M)
    
    # Mask for out-of-bounds (dynamic seq_len)
    mask_m = offs_m < seq_len
    
    # Masked load
    q = tl.load(Q + offs_m[:, None] * head_dim, mask=mask_m[:, None])
```

### 2.3 Compilation Strategies

| Strategy | Pros | Cons |
|----------|------|------|
| **JIT specialization** | Optimal code per shape | Compile latency |
| **Multi-version** | No JIT, pre-compiled | Binary size, coverage |
| **Masked operations** | Single kernel | Performance overhead |
| **Symbolic tiling** | General solution | Complex analysis |

---

## 3. Dynamic Schedules (FlashAttention-4 Style)

### 3.1 The Problem

FlashAttention-4 introduces **runtime tile scheduling**:
- Tiles processed in data-dependent order
- Scheduler decides at runtime which tile to process next
- Goal: Better load balancing, memory access patterns

**Traditional (static):**
```python
# Fixed tile order, decided at compile time
for tile_row in range(0, seq_len, BLOCK_M):
    for tile_col in range(0, seq_len, BLOCK_N):
        process_tile(tile_row, tile_col)
```

**FA4 (dynamic):**
```python
# Runtime scheduler decides tile order
work_queue = initialize_tiles(seq_len)
while not work_queue.empty():
    tile = scheduler.get_next_tile()  # Data-dependent decision!
    process_tile(tile)
    scheduler.update_state(tile)
```

### 3.2 Why Dynamic Scheduling?

1. **Causal attention** — Upper triangular tiles are empty, skip them
2. **Variable sparsity** — Some tiles have more non-zeros
3. **Load balancing** — Different tiles have different costs
4. **Persistent kernels** — CTAs stay alive, pull work dynamically

### 3.3 IR Representation

**Approach A: Tile queue abstraction**
```mlir
// Work queue as first-class IR concept
%queue = tile_queue.create [%num_tiles] : !tile_queue<index>

// Populate with valid tiles
scf.for %i = %c0 to %num_row_tiles step %c1 {
  scf.for %j = %c0 to %num_col_tiles step %c1 {
    %is_valid = arith.cmpi sle, %j, %i  // Causal: j <= i
    scf.if %is_valid {
      %tile_id = arith.addi (arith.muli %i, %num_col_tiles), %j
      tile_queue.push %queue, %tile_id
    }
  }
}

// Dynamic dispatch loop
scf.while : () -> () {
  %tile_id = tile_queue.pop %queue  // Runtime decision
  %has_work = arith.cmpi ne, %tile_id, %sentinel
  scf.condition(%has_work)
} do {
  %row = arith.divui %tile_id, %num_col_tiles
  %col = arith.remui %tile_id, %num_col_tiles
  call @process_tile(%row, %col)
  scf.yield
}
```

**Approach B: Persistent kernel with atomics**
```cuda
// CUDA-style persistent kernel
__global__ void fa4_kernel(float* Q, float* K, float* V, 
                           int* tile_counter, int num_tiles) {
    __shared__ int local_tile;
    
    while (true) {
        // Atomically claim next tile
        if (threadIdx.x == 0) {
            local_tile = atomicAdd(tile_counter, 1);
        }
        __syncthreads();
        
        if (local_tile >= num_tiles) break;
        
        // Decode tile coordinates
        int tile_row = local_tile / num_col_tiles;
        int tile_col = local_tile % num_col_tiles;
        
        // Process tile
        process_tile(tile_row, tile_col);
    }
}
```

**Approach C: Warp specialization (FA3 style)**
```
┌─────────────────────────────────────────┐
│ Persistent Thread Block                 │
├─────────────┬─────────────┬─────────────┤
│ Producer    │ Producer    │ Consumer    │
│ Warps (TMA) │ Warps (TMA) │ Warps (MMA) │
│             │             │             │
│ Load Q,K,V  │ Load Q,K,V  │ Compute     │
│ tiles async │ tiles async │ attention   │
└─────────────┴─────────────┴─────────────┘
         ↓ Ring buffer ↓
    Shared memory tiles
```

### 3.4 Compiler Challenges

| Challenge | Solution |
|-----------|----------|
| **Synchronization** | Barriers, atomics in IR |
| **Memory ordering** | Explicit fence operations |
| **Occupancy** | Persistent kernel launch config |
| **Debugging** | Non-deterministic execution order |

---

## 4. Data-Dependent Control Flow

### 4.1 MoE Routing

```python
# Expert selection is data-dependent
def moe_forward(x, router, experts):
    # Router outputs vary per token
    routing_weights = router(x)  # [batch, seq, num_experts]
    top_k_experts = topk(routing_weights, k=2)
    
    # Each token goes to different experts
    for expert_id in range(num_experts):
        tokens_for_expert = x[top_k_experts == expert_id]  # Variable size!
        output[tokens_for_expert] = experts[expert_id](tokens_for_expert)
```

**IR representation:**
```mlir
// Routing decision
%routing = call @router(%x) : (tensor<?x?xf32>) -> tensor<?x?xf32>
%indices, %weights = "moe.topk"(%routing) {k = 2} : ... -> (tensor<?x2xi32>, tensor<?x2xf32>)

// Scatter to experts (data-dependent sizes)
%expert_inputs = "moe.scatter"(%x, %indices) : ... -> tensor<?x?xf32>[NUM_EXPERTS]

// Parallel expert computation
scf.forall (%expert_id) in (%num_experts) {
  %expert_in = tensor.extract %expert_inputs[%expert_id]
  %expert_out = call @expert[%expert_id](%expert_in)
  tensor.parallel_insert %expert_out
}

// Gather and combine
%output = "moe.gather"(%expert_outputs, %indices, %weights)
```

### 4.2 Early Exit / Speculative Decoding

```python
# Exit early if confident
def speculative_decode(draft_model, target_model, x):
    draft_tokens = draft_model(x, num_tokens=K)
    
    # Verify in parallel
    target_logits = target_model(x + draft_tokens)
    
    # Accept prefix of matching tokens (data-dependent!)
    num_accepted = find_first_mismatch(draft_tokens, target_logits)
    
    if num_accepted == K:
        return draft_tokens  # Early exit!
    else:
        return draft_tokens[:num_accepted] + sample(target_logits[num_accepted])
```

---

## 5. Unified IR Design

### 5.1 Dynamic Tile Descriptor

```mlir
// Tile descriptor carries runtime info
!tile_desc = !tile.descriptor<
  shape: [?x?xf16],           // May be dynamic
  schedule: "runtime",         // Static or runtime
  valid_mask: tensor<?x?xi1>,  // Optional sparsity mask
  priority: i32                // Scheduling hint
>

func.func @dynamic_gemm(%A: tensor<?x?xf16>, %B: tensor<?x?xf16>) {
  // Create tile descriptors
  %tiles = tile.partition %A, %B {
    tile_shape = [128, 128],
    schedule = "work_stealing"  // Runtime load balancing
  } : !tile_desc_list
  
  // Dynamic dispatch
  tile.parallel_for %tile in %tiles {
    %a_tile = tile.load %A, %tile.coords
    %b_tile = tile.load %B, %tile.coords
    %c_tile = tile.mma %a_tile, %b_tile
    tile.store %C, %tile.coords, %c_tile
  }
}
```

### 5.2 Schedule Annotations

```mlir
// Scheduling hints in IR
#static_schedule = #tile.schedule<kind = "static", order = "row_major">
#dynamic_schedule = #tile.schedule<kind = "work_stealing", granularity = 4>
#causal_schedule = #tile.schedule<kind = "lower_triangular", skip_empty = true>

func.func @attention(%Q, %K, %V) {
  // Compiler uses schedule hint
  tile.gemm %Q, %K {schedule = #causal_schedule}
}
```

---

## 6. Compilation Strategies

### 6.1 Static → Dynamic Transformation

```
Input: Static loop nest
scf.for %i = 0 to N step TILE_M {
  scf.for %j = 0 to M step TILE_N {
    process(%i, %j)
  }
}

Transform: Work-queue pattern
%total_tiles = (N / TILE_M) * (M / TILE_N)
%counter = memref.alloc() : memref<i32>
scf.while {
  %tile_id = atomic_fetch_add(%counter, 1)
  %has_work = arith.cmpi slt, %tile_id, %total_tiles
  scf.condition(%has_work)
} do {
  %i = (%tile_id / num_col_tiles) * TILE_M
  %j = (%tile_id % num_col_tiles) * TILE_N
  process(%i, %j)
}
```

### 6.2 Persistent Kernel Lowering

```
High-level:
tile.parallel_for %tile in %tiles { ... }

CUDA lowering:
__global__ void kernel() {
  while (true) {
    tile = atomicAdd(&counter, 1);
    if (tile >= num_tiles) return;
    // ... process tile ...
  }
}

TPC lowering:
Loop with runtime bound check
Explicit yield points for scheduler
```

### 6.3 Hybrid Static-Dynamic

```python
# Outer loop static, inner loop dynamic
for static_chunk in range(0, N, CHUNK_SIZE):  # Static: known at compile
    tiles_in_chunk = filter_valid_tiles(static_chunk)  # Dynamic: data-dependent
    for tile in tiles_in_chunk:  # Dynamic iteration
        process(tile)
```

---

## 7. Hardware Mapping

| Dynamic Pattern | GPU | TPU | VLIW |
|-----------------|-----|-----|------|
| **Work queue** | Atomic counter | Host-managed | Loop with break |
| **Persistent kernel** | Cooperative groups | Not typical | Long-running kernel |
| **Dynamic routing** | Warp shuffle | Permute unit | Gather/scatter |
| **Variable tiles** | Masked ops | Padding | Predicated ops |

---

## 8. Best Practices

### 8.1 When to Use Dynamic Scheduling

✅ **Use when:**
- Significant tile-to-tile variation (sparsity, causal mask)
- Load imbalance across SMs/cores
- Unpredictable memory access patterns

❌ **Avoid when:**
- Regular dense computation (overhead > benefit)
- Small problem sizes (not enough tiles)
- Simple parallelism (static schedule sufficient)

### 8.2 Minimize Dynamic Decisions

```python
# Bad: Per-element dynamic decision
for i in range(N):
    if condition(data[i]):  # N decisions
        process(data[i])

# Better: Per-tile dynamic decision
for tile_id in range(N // TILE):
    if any(condition(tile_data)):  # N/TILE decisions
        process_tile(tile_data)

# Best: Precompute valid tiles
valid_tiles = precompute_valid_tiles(data)  # 1 decision phase
for tile_id in valid_tiles:  # Direct iteration
    process_tile(tile_id)
```

### 8.3 FA4-Style Patterns

```python
# Pattern 1: Tile filtering
valid_tiles = [(i, j) for i in rows for j in cols if is_valid(i, j)]
parallel_for(valid_tiles, process_tile)

# Pattern 2: Priority scheduling
tile_queue = PriorityQueue()
for tile in all_tiles:
    tile_queue.push(tile, priority=estimate_cost(tile))
while not empty(tile_queue):
    process(tile_queue.pop())

# Pattern 3: Work stealing
local_queue = partition_tiles(worker_id)
while True:
    if not local_queue.empty():
        process(local_queue.pop())
    else:
        stolen = try_steal_from_neighbor()
        if stolen: process(stolen)
        else: break
```

---

## Summary

| Dynamism Type | IR Representation | Compilation | Runtime Cost |
|---------------|-------------------|-------------|--------------|
| **Shape** | `tensor<?x?xf32>` | JIT / multi-version / mask | Low-medium |
| **Schedule** | `tile.schedule<work_stealing>` | Persistent kernel / atomics | Medium |
| **Routing** | `moe.scatter/gather` | Permute / shuffle | Medium-high |
| **Early exit** | `scf.while` with break | Conditional branch | Low |
